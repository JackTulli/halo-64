/*
N64_PACK.C

Map packs, the program's side (n64_pack.h): what is known of each map's
pack, and the calls into the module that reads the card, rom:/pack.dso.
*/

#include <libdragon.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "n64.h"
#include "n64_pack.h"

struct n64_packs *n64_packs;

const char *n64_pack_key(const char *base, const char *folder)
{
	size_t length = strlen(folder);

	for (const char *line = base; line; line = strchr(line, '\n'))
	{
		line += *line == '\n';
		if (!strncmp(line, folder, length) && line[length] == ' ')
			return line + length + 1;
	}
	return NULL;
}

/* The check's memory lies in the maps' home when a map is loaded from the
menu: the home has no map then, and no display buffer. The menu's first game
after power-on has little else (108 KB of heap in a test program). It takes
the home's start, where the menu's pictures were: the menu's own blocks come
after those (n64_menu_memory.c) */
#define MENU_PICTURES_BYTES (3 * 640 * 480 * 2)

static const struct n64_pack_entries *module_load(void **module)
{
	unsigned long size = 0;
	void *address, *home = n64_render_home_in_use() ? NULL : n64_map_home_free_part(&size);

	n64_packs->lent = home && size >= MENU_PICTURES_BYTES ? home : NULL;
	*module = n64_module_load_spare("rom:/pack.dso", N64_PACK_ENTRIES, n64_packs->lent ? 0 : N64_PACK_CHECK_BYTES,
		&address);
	return *module ? address : NULL;
}

void n64_pack_start(void)
{
	FILE *base = fopen("rom:/maps/pack.base", "rb");
	const struct n64_pack_entries *entries;
	void *module;

	/* (a cartridge without this file takes no packs) */
	if (!base)
		return;
	fclose(base);
	n64_packs = calloc(1, sizeof(*n64_packs));
	if (!n64_packs)
		return;
	n64_packs->loaded = -1;
	entries = module_load(&module);
	if (entries)
		entries->find(n64_packs);
	n64_module_free(module);
}

int n64_pack_state(int map)
{
	return n64_packs && map >= 0 && map < N64_PACK_LIMIT ? n64_packs->map[map].state : N64_PACK_NONE;
}

unsigned long n64_pack_image_bytes(int map)
{
	return n64_pack_state(map) == N64_PACK_FOUND ? n64_packs->map[map].image_bytes : 0;
}

int n64_pack_load(int map, void (*progress)(float))
{
	const struct n64_pack_entries *entries;
	void *module;

	/* (still there from its last game: nothing else writes there) */
	if (n64_pack_state(map) == N64_PACK_NONE || n64_packs->loaded == map)
		return 1;
	if (n64_pack_state(map) != N64_PACK_FOUND)
		return 0;
	/* (the last map's sounds may still have files of its pack open) */
	n64_sound_unload_map();
	n64_packs->loaded = -1;
	n64_romfs_mount(N64_ROMFS_PACK, 0);
	strcpy(n64_packs->error, "NOT ENOUGH MEMORY TO READ THE MAP'S FILE");
	entries = module_load(&module);
	if (entries && entries->load(n64_packs, map, progress) && n64_romfs_mount(N64_ROMFS_PACK, n64_packs->data))
		n64_packs->loaded = map;
	n64_module_free(module);
	return n64_packs->loaded == map;
}
