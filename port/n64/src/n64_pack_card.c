/*
N64_PACK_CARD.C

Map packs, the module's side (rom:/pack.dso, n64_pack.h): which maps have a
pack on the flash cart's SD card, and a pack from there into the cart's free
memory, checked. In memory only at boot and at the start of a game on a
pack's map.

The card is only ever read (FatFs is built read-only, port/third_party/
fatfs), through libcart (port/third_party/libcart), which knows the flash
carts that can do this, all by the same calls (cart.c). The cart copies from
its card into its own memory; one function here asks it to, card_to_cart, and
only into the room behind the ROM.

No wait is without an end: a call of libcart's gives up after 3 seconds
(cart.c), and after the first error the card is not asked again; reading the
card's file table has CARD_SECONDS in all.
*/

#include <libdragon.h>
#include <malloc.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "n64.h"
#include "n64_pack.h"

/* (FatFs and libcart: this module's own, whatever the program has of its
library's) */
#include "../../third_party/fatfs/ff.c"
#include "../../third_party/fatfs/ffunicode.c"
#include "../../third_party/libcart/cart.c"

#define CARD_SECTOR 512u
#define CARD_SECONDS 15
/* the last 128 KB of 64 MB: a flash cart's save area, the debug output */
#define ROOM_LIMIT 0x13FE0000u
/* a pack's data is read in pieces of this many blocks: the cart's bus is
held for a piece (about 12 ms), the sound is fed between two */
#define PIECE_BLOCKS 4
#define NONE 0xFFFFFFFFu
#define MAXIMUM_PARTS 256
/* the front's bytes with something in them: the header and the CRC-32s, in
whole sectors */
#define FRONT_BYTES ((N64_PACK_CRCS + N64_PACK_BLOCKS * 4 + CARD_SECTOR - 1) & ~(CARD_SECTOR - 1))

extern pi_addr_t rompak_search_ext(const char *ext, size_t *size);

static struct n64_packs *packs;
/* the cart's memory behind the ROM, bus addresses, and this ROM's name */
static uint32_t room, room_end;
static char base[1024]; /* maps/pack.base */
/* the last load, in microseconds: the card, the check; the longest time
between two feeds of the sound; feeds that found the audio run dry (a
click); pieces read again; blocks summed */
static uint32_t read_us, check_us, gap_us, dry, again, summed;

/* ---------- a CRC-32 (zlib's), four bytes at a time */

static uint32_t crc_table[4][256];

static void crc_start(void)
{
	for (uint32_t i = 0; i < 256; i++)
	{
		uint32_t c = i;

		for (int k = 0; k < 8; k++)
			c = c >> 1 ^ (0xEDB88320u & -(c & 1));
		crc_table[0][i] = c;
	}
	for (int t = 1; t < 4; t++)
		for (int i = 0; i < 256; i++)
			crc_table[t][i] = crc_table[t - 1][i] >> 8 ^ crc_table[0][crc_table[t - 1][i] & 255];
}

/* (bytes a multiple of 4, data aligned) */
static __attribute__((optimize("O2"))) uint32_t crc_of(const void *data, uint32_t bytes)
{
	const uint32_t *p = data;
	uint32_t crc = 0xFFFFFFFFu;

	for (; bytes; bytes -= 4)
	{
		uint32_t w = *p++ ^ __builtin_bswap32(crc);

		crc = crc_table[3][w >> 24] ^ crc_table[2][w >> 16 & 255] ^ crc_table[1][w >> 8 & 255] ^ crc_table[0][w & 255];
	}
	return ~crc;
}

/* ---------- the card */

static FATFS volume;
static struct { uint32_t first, sector, count; } parts[MAXIMUM_PARTS];
static int part_count;
/* the file's size and its place on the card, in one number (not 0) */
static uint32_t part_mark;
static DWORD links[2 * MAXIMUM_PARTS + 2];
static uint64_t card_opened;

DSTATUS disk_initialize(BYTE drive) { return 0; }
DSTATUS disk_status(BYTE drive) { return 0; }

DRESULT disk_read(BYTE drive, BYTE *to, LBA_t sector, UINT count)
{
	/* (a damaged folder can be a ring without an end) */
	if (sector + count > 0xFFFFFFFFu || get_ticks() - card_opened > (uint64_t)CARD_SECONDS * TICKS_PER_SECOND)
		return RES_ERROR;
	dma_wait();
	return cart_card_rd_dram(to, sector, count) ? RES_ERROR : RES_OK;
}

static const char *card_open(void)
{
	card_opened = get_ticks();
	/* (libcart changes the bus's timing: nothing may be on it) */
	dma_wait();
	if (cart_init() < 0)
		return "NO FLASH CART WITH AN SD CARD";
	if (cart_card_init())
		return "NO SD CARD";
	if (cart_size && 0x10000000 + cart_size < room_end)
		room_end = 0x10000000 + cart_size;
	switch (f_mount(&volume, "", 1))
	{
	case FR_OK:
		return NULL;
	case FR_NO_FILESYSTEM:
		return "THE SD CARD MUST BE FAT32 OR EXFAT";
	default:
		return "THE SD CARD CANNOT BE READ";
	}
}

/* the cart as it was: its registers shut again, its ROM read-only. (Not
cart_exit on CART_SC: that would stop the card, and the cart could no longer
copy a save to it) */
static void card_close(void)
{
	f_mount(NULL, "", 0);
	dma_wait();
	if (cart_type != CART_SC)
	{
		cart_exit();
		return;
	}
	__cart_begin();
	if (__sc_sync())
		return;
	io_write(SC_DATA0_REG, SC_CFG_ROM_WRITE);
	io_write(SC_DATA1_REG, 0);
	io_write(SC_COMMAND_REG, SC_CONFIG_SET);
	__sc_sync();
	io_write(SC_KEY_REG, SC_KEY_RESET);
	io_write(SC_KEY_REG, SC_KEY_LOCK);
}

/* a map's pack opened, its first bytes read (whole sectors, to aligned to
16) */
static FRESULT card_front(FIL *file, int map, void *to, uint32_t bytes)
{
	char path[48];
	UINT got;
	FRESULT result;

	snprintf(path, sizeof(path), "HALO64/%s.h64", n64_menu_map_folder(map));
	result = f_open(file, path, FA_READ);
	if (!result)
		result = f_read(file, to, bytes, &got);
	if (!result && got != bytes)
		memset(to, 0, bytes);
	return result;
}

/* where a file's parts are on the card */
static const char *card_parts(FIL *file)
{
	uint32_t at = 0;

	part_count = 0;
	part_mark = 1;
	links[0] = sizeof(links) / sizeof(links[0]);
	file->cltbl = links;
	switch (f_lseek(file, CREATE_LINKMAP))
	{
	case FR_OK:
		break;
	case FR_NOT_ENOUGH_CORE:
		return "THE MAP'S FILE IS IN TOO MANY PIECES: COPY IT AGAIN";
	case FR_DISK_ERR:
		return "THE SD CARD CANNOT BE READ";
	default:
		return "THE SD CARD'S FILE TABLE IS DAMAGED";
	}
	for (DWORD *l = links + 1; l[0]; l += 2)
	{
		uint64_t sector = volume.database + (uint64_t)volume.csize * (l[1] - 2), count = (uint64_t)volume.csize * l[0];

		if (l[1] < 2 || l[1] - 2 + l[0] > volume.n_fatent - 2 || sector + count > 0xFFFFFFFFu || part_count == MAXIMUM_PARTS)
			return "THE SD CARD'S FILE TABLE IS DAMAGED";
		parts[part_count].first = at;
		parts[part_count].sector = sector;
		parts[part_count++].count = count;
		part_mark = (part_mark * 31 + (uint32_t)sector) * 31 + (uint32_t)count;
		at += count;
	}
	part_mark = (part_mark * 31 + (uint32_t)f_size(file)) | 1;
	return at >= (f_size(file) + CARD_SECTOR - 1) / CARD_SECTOR ? NULL : "THE MAP'S FILE IS NOT COMPLETE: COPY IT AGAIN";
}

/* a range of the file into the cart's memory: the one place that lets
anything write there. 0: refused, or the cart reported an error */
static int card_to_cart(uint32_t offset, uint32_t bytes, uint32_t cart)
{
	uint32_t first = offset / CARD_SECTOR, count = bytes / CARD_SECTOR;

	if (offset % CARD_SECTOR || bytes % CARD_SECTOR || cart % CARD_SECTOR || !bytes)
		return 0;
	if (cart < room || cart >= room_end || bytes > room_end - cart)
		return 0;
	for (int i = 0; i < part_count && count; i++)
	{
		uint32_t in = first - parts[i].first, n;
		uint64_t start;

		if (first < parts[i].first || in >= parts[i].count)
			continue;
		n = parts[i].count - in < count ? parts[i].count - in : count;
		start = get_ticks();
		dma_wait();
		if (cart_card_rd_cart(cart, parts[i].sector + in, n))
			return 0;
		read_us += TICKS_TO_US(get_ticks() - start);
		first += n;
		count -= n;
		cart += n * CARD_SECTOR;
	}
	return !count;
}

/* ---------- the sound, fed between two pieces of work */

static uint64_t fed;

static void feed(void)
{
	uint32_t us = fed ? TICKS_TO_US(get_ticks() - fed) : 0;

	if (us > gap_us)
		gap_us = us;
	/* (AI_STATUS: busy, bit 30) */
	if (fed && !(*(volatile uint32_t *)0xA450000C >> 30 & 1))
		dry++;
	n64_sound_poll();
	fed = get_ticks();
}

/* ---------- a pack's header */

static int summed_at_first(const struct n64_pack_header *header)
{
	int blocks = 0;

	for (uint32_t i = 0; i < header->blocks; i++)
		blocks += !(header->late[i >> 3] >> (i & 7) & 1);
	return blocks;
}

/* whether a pack is the one that the cartridge's list names for this map */
static int key_good(const struct n64_pack_header *header, int map)
{
	const char *key = n64_pack_key(base, n64_menu_map_folder(map));
	size_t length = key ? strcspn(key, "\r\n") : 0;

	return length && length < sizeof(header->key) && !strncmp(header->key, key, length) && !header->key[length];
}

/* what a file with this header and size is (N64_PACK_FOUND...) as a map's
pack */
static int header_state(const struct n64_pack_header *header, int map, uint64_t file_bytes)
{
	if (memcmp(header->magic, "H64PACK1", 8))
		return N64_PACK_BAD;
	if (header->version != N64_PACK_VERSION)
		return N64_PACK_OTHER;
	if (crc_of(header, sizeof(*header) - 4) != header->header_crc)
		return N64_PACK_BAD;
	/* (another map's pack with this one's file name) */
	if (strncmp(header->folder, n64_menu_map_folder(map), sizeof(header->folder)))
		return N64_PACK_BAD;
	if (!key_good(header, map))
		return N64_PACK_OTHER;
	/* (a copy cut short) */
	if (!header->blocks ||
		header->blocks > N64_PACK_BLOCKS || header->file_bytes != N64_PACK_FRONT + header->blocks * N64_PACK_BLOCK ||
		header->file_bytes != file_bytes)
		return N64_PACK_BAD;
	return room > room_end || header->blocks * N64_PACK_BLOCK > room_end - room ? N64_PACK_LARGE : N64_PACK_FOUND;
}

static void note(int map, const struct n64_pack_header *header, uint64_t file_bytes)
{
	struct n64_pack *pack = &packs->map[map];

	pack->state = header_state(header, map, file_bytes);
	if (pack->state != N64_PACK_FOUND)
		return;
	pack->image_bytes = header->image_bytes;
	/* (19 MB a second from the card on CART_SC, 4.3 for the sums) */
	pack->wait = (uint8_t)(header->file_bytes / 1900000 + summed_at_first(header) * N64_PACK_BLOCK / 430000 + 1);
}

/* ---------- the module's entries */

static void start(struct n64_packs *program)
{
	size_t rom_bytes = 0;
	uint32_t rom = rompak_search_ext(".dfs", &rom_bytes);
	FILE *file = fopen("rom:/maps/pack.base", "rb");

	packs = program;
	crc_start();
	if (file)
	{
		base[fread(base, 1, sizeof(base) - 1, file)] = 0;
		fclose(file);
	}
	/* (the files are the last thing in the ROM: the room is behind them) */
	room = (rom + rom_bytes + 0xFFFF) & ~0xFFFFu;
	room_end = ROOM_LIMIT;
}

static void find(struct n64_packs *program)
{
	static struct n64_pack_header header __attribute__((aligned(16)));
	int count = n64_menu_map_count(), found = 0, wanted = 0;
	const char *wrong = NULL;
	static FIL pack;

	start(program);
	if (count > N64_PACK_LIMIT)
		count = N64_PACK_LIMIT;
	for (int i = 0; i < count; i++)
	{
		char path[64];
		FILE *file;

		snprintf(path, sizeof(path), "rom:/maps/%s.map", n64_menu_map_folder(i));
		file = fopen(path, "rb");
		if (file)
			fclose(file);
		else
		{
			packs->map[i].state = N64_PACK_MISSING;
			wanted++;
		}
	}
#ifndef N64_STRIP_TEST_FLAGS
	/* (testing without a card, flag "debug_pack_rom=<address> ...": packs
	in the ROM file itself, their data never copied) */
	{
		char text[256];
		char *at = text;
		uint32_t rom;

		if (n64_debug_text("debug_pack_rom", text, sizeof(text)))
		{
			while ((rom = strtoul(at, &at, 16)))
			{
				data_cache_hit_writeback_invalidate(&header, sizeof(header));
				dma_read(&header, rom, sizeof(header));
				for (int i = 0; i < count; i++)
					if (packs->map[i].state && !strncmp(header.folder, n64_menu_map_folder(i), sizeof(header.folder)))
					{
						note(i, &header, header.file_bytes);
						packs->map[i].rom = rom;
						found += packs->map[i].state == N64_PACK_FOUND;
					}
			}
			packs->card = 1;
			snprintf(packs->status, sizeof(packs->status), "%d OF %d MAPS (TEST: IN THE ROM)", found, wanted);
			return;
		}
	}
#endif
	wrong = card_open();
	for (int i = 0; i < count && !wrong; i++)
	{
		if (!packs->map[i].state)
			continue;
		switch (card_front(&pack, i, &header, sizeof(header)))
		{
		case FR_OK:
			note(i, &header, f_size(&pack));
			found += packs->map[i].state == N64_PACK_FOUND;
			break;
		case FR_NO_FILE:
		case FR_NO_PATH:
			break;
		default:
			/* (once is enough: each try can take seconds) */
			wrong = "THE SD CARD CANNOT BE READ";
		}
		debugf("n64: pack %s: %d\n", n64_menu_map_folder(i), packs->map[i].state);
	}
	card_close();
	packs->card = !wrong;
	if (wrong)
		snprintf(packs->status, sizeof(packs->status), "%s", wrong);
	else if (found == wanted)
		snprintf(packs->status, sizeof(packs->status), "%d MAPS ON THE SD CARD", found);
	else
		snprintf(packs->status, sizeof(packs->status), "%d OF %d MAPS ON THE SD CARD", found, wanted);
	debugf("n64: packs: %s; %lu ms\n", packs->status, (unsigned long)TICKS_TO_MS(get_ticks() - card_opened));
}

/* whether a block is summed at this load (n64_pack.h) */
static int due(const struct n64_pack_header *header, uint32_t block, int samples)
{
	if (header->late[block >> 3] >> (block & 7) & 1)
		return 0;
	return !samples || !block || (block + packs->loads) % 8 == 0;
}

static const char *load_checked(int map, uint8_t *memory, void (*progress)(float))
{
	static const char *const states[] = { [N64_PACK_OTHER] = "THE MAP'S FILE IS FOR ANOTHER VERSION OF HALO 64",
		[N64_PACK_BAD] = "THE MAP'S FILE IS DAMAGED: COPY IT AGAIN", [N64_PACK_LARGE] = "NO ROOM FOR THE MAP IN THIS CART" };
	static FIL file;
	struct n64_pack *pack = &packs->map[map];
	uint8_t *block[2] = { memory, memory + N64_PACK_BLOCK }, *front = memory + 2 * N64_PACK_BLOCK;
	const struct n64_pack_header *header = (void *)front;
	const uint32_t *crcs = (void *)(front + N64_PACK_CRCS);
	uint32_t data = room, rom = 0;
	const char *wrong;
	int state, samples;

#ifndef N64_STRIP_TEST_FLAGS
	rom = pack->rom;
#endif
	if (rom)
	{
		data_cache_hit_writeback_invalidate(front, FRONT_BYTES);
		dma_read(front, rom, FRONT_BYTES);
		data = rom + N64_PACK_FRONT;
		part_mark = rom | 1;
	}
	else
	{
		if ((wrong = card_open()))
			return wrong;
		feed();
		switch (card_front(&file, map, front, FRONT_BYTES))
		{
		case FR_OK:
			break;
		case FR_NO_FILE:
		case FR_NO_PATH:
			return "THE MAP'S FILE IS NOT ON THE SD CARD ANY MORE";
		default:
			return "THE SD CARD CANNOT BE READ";
		}
	}
	state = header_state(header, map, rom ? header->file_bytes : f_size(&file));
	if (state != N64_PACK_FOUND)
		return states[state];
	/* (the maps' home was made for the pack that was there at boot) */
	if (header->image_bytes != pack->image_bytes)
		return "THE MAP'S FILE HAS CHANGED: SWITCH OFF AND ON";
	if (crc_of(crcs, header->blocks * 4) != header->crcs_crc)
		return states[N64_PACK_BAD];
	if (!rom && (wrong = card_parts(&file)))
		return wrong;
	feed();
	samples = pack->good == part_mark;
	pack->good = 0;
	/* Each block goes into the cart's memory, a piece at a time, and those due
	are summed there. One (coming) comes in while the one before it (there) is
	summed, from a piece to the next too */
	for (uint32_t at = 0, copied = 0, there = NONE, redone = NONE, buffer = 0; at <= header->blocks;)
	{
		uint32_t coming = at++, sum = there;
		uint64_t check;

		if (coming == header->blocks)
			coming = NONE;
		else
		{
			if (coming == copied)
			{
				uint32_t count = header->blocks - copied < PIECE_BLOCKS ? header->blocks - copied : PIECE_BLOCKS;

				if (progress)
					progress((float)copied / header->blocks);
				if (!rom && !card_to_cart(N64_PACK_FRONT + copied * N64_PACK_BLOCK, count * N64_PACK_BLOCK,
					data + copied * N64_PACK_BLOCK))
					return "THE SD CARD CANNOT BE READ";
				copied += count;
				feed();
			}
			if (!due(header, coming, samples))
				continue;
		}
		check = get_ticks();
		dma_wait();
		if (coming != NONE)
		{
			data_cache_hit_writeback_invalidate(block[buffer], N64_PACK_BLOCK);
			dma_read_raw_async(block[buffer], data + coming * N64_PACK_BLOCK, N64_PACK_BLOCK);
		}
		there = coming;
		buffer ^= 1;
		if (sum == NONE)
			continue;
		summed++;
		if (crc_of(block[buffer], N64_PACK_BLOCK) != crcs[sum])
		{
			again++;
			there = NONE;
			/* (a sample wrong: nothing about this pack is known any more) */
			if (samples)
				samples = at = copied = 0;
			/* (wrong once: its piece read again, in case the card or the bus
			slipped; wrong twice: the file is) */
			else if (redone == sum / PIECE_BLOCKS)
			{
				dma_wait();
				return states[N64_PACK_BAD];
			}
			else
			{
				redone = sum / PIECE_BLOCKS;
				at = copied = redone * PIECE_BLOCKS;
			}
		}
		check_us += TICKS_TO_US(get_ticks() - check);
		feed();
	}
	if (progress)
		progress(1);
	pack->good = part_mark;
	packs->data = data;
	return NULL;
}

static int load(struct n64_packs *program, int map, void (*progress)(float))
{
	uint64_t started = get_ticks();
	uint8_t *own = program->lent ? NULL : memalign(16, N64_PACK_CHECK_BYTES);
	const char *wrong;

	start(program);
	packs->loads++;
	if (!packs->lent && !own)
		return 0;
	wrong = load_checked(map, packs->lent ? packs->lent : own, progress);
	if (cart_type >= 0)
		card_close();
	free(own);
	debugf("n64: pack %s: %s; card %lu us, check %lu us, all %lu us, %lu blocks summed, %lu wrong, sound fed every %lu us at most, dry %lu\n",
		n64_menu_map_folder(map), wrong ? wrong : "loaded", (unsigned long)read_us, (unsigned long)check_us,
		(unsigned long)TICKS_TO_US(get_ticks() - started), (unsigned long)summed, (unsigned long)again,
		(unsigned long)gap_us, (unsigned long)dry);
	snprintf(packs->error, sizeof(packs->error), "%s", wrong ? wrong : "THE MAP'S FILE IS DAMAGED: COPY IT AGAIN");
	return !wrong;
}

const struct n64_pack_entries n64_pack_entries = { find, load };
