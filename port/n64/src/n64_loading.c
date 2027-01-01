/*
N64_LOADING.C

The loading screen's resident part (n64_loading_module.h): the hooks a map's
load calls and the screen's state. The module (rom:/loading.dso) and the image
(rom:/ui/loading.bin) are in memory only while a map loads, and never where
the heap is:

- while the map is read (n64_map_load: the game's display closed, the maps'
  home grown for the image and the uncached blocks' reserve taken again), in
  a block of their own with the screen's two pictures, freed before the
  game's display is made again: the display, the level and the round find
  the heap as without the screen;
- from then until the round's first frame, in the game's new z-buffer, which
  that frame clears.

Where there is no room for one of these (no z-buffer; under READ_ROOM_LEFT
free besides the read's block) the screen is black there, as before; a
cartridge without the image shows the menu's loading screen, as before.
*/

#include <libdragon.h>
#include <malloc.h>
#include <string.h>

#include "n64.h"
#include "n64_loading_module.h"

#define LOADING_MODULE "rom:/loading.dso"

/* at most 20 drawings a second from the loader's steps; in the round's held
ticks one a tick, but not two within 25 ms (they come in pairs) */
#define STEP_GAP_MS 50
#define HELD_GAP_MS 25

/* the read's block: the two pictures, then the module (its image, about 5 KB,
and behind it while it is linked its symbols, 1 KB: n64_module.c) and the
picture's file */
#define PICTURE_BYTES (320UL * 240 * 2)
#define PICTURES_BYTES (2 * PICTURE_BYTES + 64)
#define MODULE_ROOM (8 * 1024UL)
#define READ_BLOCK_BYTES (PICTURES_BYTES + MODULE_ROOM + N64_LOADING_FILE_BYTES + N64_LOADING_PALETTE_BYTES + 64)
/* the heap left free besides it while the map is read: the read's own blocks
(the relocations' 4 KB, the files' buffers) with room to spare */
#define READ_ROOM_LEFT (64 * 1024UL)

static struct n64_loading_state state;
/* the module's entry points and its home (the read's block or the
z-buffer), the home's bytes in use, while it is loaded */
static const struct n64_loading_entries *entry;
static uint8_t *home;
static unsigned long home_used;
/* the read's block, while the map is read */
static void *read_block;
/* the screen is up: from the menu's end (or the map's read) until the
round's first frame */
static int active;
#ifdef HALO_N64_MAP_PACKS
/* the part of the progress a map pack's read has before the map's load
(n64_loading_pack), 0 without one */
static float pack_part;
#define WITH_PACK(progress) (pack_part + (1.f - pack_part) * (progress))
#else
#define WITH_PACK(progress) (progress)
#endif
/* the cartridge has the image: 1, 0, or -1 not yet asked */
static int image = -1;

/* the module and the image out of their home: the RDP done with them, no
line of theirs left in the data cache to be written over what comes there
next */
static void drop(void)
{
	if (!home)
		return;
	rspq_wait();
	data_cache_hit_writeback_invalidate(home, home_used);
	n64_module_forget(home);
	entry = NULL;
	home = NULL;
}

/* the module and the image into a home (aligned 64, size bytes) */
static int load(uint8_t *where, unsigned long size)
{
	unsigned long resident = 0, at;
	void *address = NULL;

	drop();
	if (!where || !n64_module_load_into(LOADING_MODULE, N64_LOADING_ENTRIES, 0, &address, where, size, &resident) ||
		!address)
		return 0;
	home = where;
	at = (resident + 15) & ~15UL;
	home_used = size;
	if (!((const struct n64_loading_entries *)address)->prepare(&state, where + at, size - at))
	{
		drop();
		return 0;
	}
	home_used = at + N64_LOADING_FILE_BYTES + N64_LOADING_PALETTE_BYTES + 16;
	entry = address;
	return 1;
}

static int have_image(void)
{
	if (image < 0)
	{
		long file = n64_file_open(N64_LOADING_IMAGE);

		image = file >= 0;
		n64_file_close(file);
	}
	return image;
}

/* the screen up, its state new */
static int start(int widescreen)
{
	n64_loading_end();
	if (!have_image())
		return 0;
	memset(&state, 0, sizeof(state));
	state.widescreen = widescreen;
#ifdef HALO_N64_MAP_PACKS
	pack_part = 0.f;
#endif
	active = 1;
	return 1;
}

int n64_loading_begin(int widescreen)
{
	/* (drawn from the map's read: until then -- some 30 ms -- the menu's
	loading picture shows) */
	return start(widescreen != 0);
}

#ifdef HALO_N64_MAP_PACKS
int n64_loading_pack(float part)
{
	/* (in the game's z-buffer, once the menu's last picture is drawn; the
	map's load closes it) */
	rspq_wait();
	n64_loading_map_open();
	pack_part = part;
	return entry != NULL;
}

void n64_loading_pack_step(float progress)
{
	if (entry)
		entry->step(&state, progress * pack_part, STEP_GAP_MS);
}
#endif

void n64_loading_map_close(void)
{
	drop();
}

void n64_loading_read_begin(void)
{
	/* (a map's load that no menu began -- a test flag's first map: from
	here) */
	if ((!active && !start(0)) || read_block)
		return;
	if (n64_heap_free() < READ_BLOCK_BYTES + READ_ROOM_LEFT || !n64_heap_has(READ_BLOCK_BYTES) ||
		!(read_block = memalign(64, READ_BLOCK_BYTES)))
	{
		n64_log("n64: no room for the loading screen while the map is read");
		return;
	}
	n64_render_loading_display(read_block, PICTURES_BYTES);
	if (load((uint8_t *)read_block + PICTURES_BYTES, READ_BLOCK_BYTES - PICTURES_BYTES))
		entry->step(&state, WITH_PACK(0.f), 0);
}

void n64_loading_read_end(void)
{
	if (!read_block)
		return;
	drop();
	n64_render_loading_display(NULL, 0);
	free(read_block);
	read_block = NULL;
}

void n64_loading_map_open(void)
{
	unsigned long size;
	uint8_t *zbuf;

	if (!active || entry)
		return;
	zbuf = n64_render_zbuf_home(&size);
	if (load(zbuf, size))
		entry->step(&state, WITH_PACK(0.f), 0);
}

int n64_loading_shown(void)
{
	return entry != NULL;
}

void n64_loading_step(float progress)
{
	if (entry)
		entry->step(&state, WITH_PACK(progress), STEP_GAP_MS);
}

void n64_loading_held_tick(float progress)
{
	if (entry)
		entry->step(&state, WITH_PACK(progress), HELD_GAP_MS);
}

void n64_loading_end(void)
{
	n64_loading_read_end();
	drop();
	active = 0;
}
