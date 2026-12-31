/*
N64_PACK.H

Map packs: a cartridge's maps in files on the flash cart's SD card
(tools/n64/map_pack.py makes both from a cartridge's files). The cartridge
keeps what its maps share and has the file maps/pack.base: a line for each
map with a pack, its folder, its pack's key and the room its image needs in
memory ("bloodgulch MP17-... 2791040"). Each map's pack is

    HALO64/<map>.h64    the front, 64 KB: the header below, the CRC-32 of
                        each 64 KB of the data
                        the data: a DragonFS image with the map's own files

A player who chose another folder for them in the ROM Builder has its path in
the same file, a line of its own with a slash before it ("/Games/HALO64"):
that folder is looked in first, then HALO64 at the card's top.

At boot the packs' headers are read, so that the menu knows which maps can
be played. At a game's start its map's pack is copied into the cart's free
memory, behind the ROM, in large pieces, and its files are "rom:/..." files
as the cartridge's own (n64_romfs.c). It stays there until another map's.

All that was copied is summed there, each time (a CRC-32 of each 64 KB), so
that a bad copy or a bad read is told and never played.

A pack's key is made of what is in it and of what its map takes from the
cartridge (map_pack.py): a pack stays good with a later cartridge as long as
nothing of its map has changed, whatever else has.

The code that reads the card is a module, rom:/pack.dso (n64_pack_card.c), in
memory only at boot and at a game's start. All of this is in the program built
with HALO_N64_MAP_PACKS alone; the other cartridges have nothing of it.
*/

#ifndef N64_PACK_H
#define N64_PACK_H

#include <stdint.h>

/* (as the menu's list of a cartridge's maps/custom.list) */
#define N64_PACK_LIMIT 24
#define N64_PACK_VERSION 4
#define N64_PACK_FRONT 65536
#define N64_PACK_BLOCK 65536
#define N64_PACK_BLOCKS 960
#define N64_PACK_CRCS 512
/* the packs' folder on the card, and the longest path of another */
#define N64_PACK_FOLDER "HALO64"
#define N64_PACK_FOLDER_LENGTH 100

/* 512 bytes, big-endian */
struct n64_pack_header
{
	char magic[8]; /* "H64PACK1" */
	uint32_t version;
	uint32_t file_bytes; /* the front and the data */
	uint32_t blocks; /* the data's */
	uint32_t image_bytes; /* the room the map's image needs in memory: maps/pack.base's */
	uint32_t crcs_crc; /* of the blocks' CRC-32s */
	char folder[32]; /* "bloodgulch" */
	char key[32]; /* the map's in the cartridge's maps/pack.base */
	uint8_t unused[416];
	uint32_t header_crc; /* of the 508 bytes before it */
};
_Static_assert(sizeof(struct n64_pack_header) == 512, "a pack's header is 512 bytes");

/* what a map's files are */
enum
{
	N64_PACK_NONE, /* the cartridge's */
	N64_PACK_FOUND, /* a pack's */
	/* and not to be played: */
	N64_PACK_MISSING, /* no pack */
	N64_PACK_OTHER, /* one made for another cartridge */
	N64_PACK_BAD, /* one that is damaged, or not all of it */
	N64_PACK_LARGE /* one with no room behind the ROM in this cart */
};

/* what the program keeps of the packs, from boot on */
struct n64_packs
{
	/* the cart could read its card */
	int card;
	/* the map whose pack is in the cart's memory, checked; -1: none; and
	where that pack's data is, a bus address */
	int loaded;
	uint32_t data;
	/* by the menu's list of maps */
	struct n64_pack
	{
		uint8_t state;
		/* a load's time, in tenths of a second (an estimate) */
		uint8_t wait;
		uint32_t image_bytes;
#ifndef N64_STRIP_TEST_FLAGS
		/* (testing: a pack in the ROM file itself) */
		uint32_t rom;
#endif
	} map[N64_PACK_LIMIT];
	/* a line for the title page; why the last load failed */
	char status[48], error[56];
	/* where the packs belong on the card, without a slash before it */
	char folder[N64_PACK_FOLDER_LENGTH + 1];
	/* memory lent to the check for a load */
	uint8_t *lent;
};

/* the check's memory: two blocks, and the pack's front */
#define N64_PACK_CHECK_BYTES (2 * N64_PACK_BLOCK + 8192)

/* the module's one export */
#define N64_PACK_ENTRIES "n64_pack_entries"
struct n64_pack_entries
{
	/* looks for the packs of the maps the cartridge has not */
	void (*find)(struct n64_packs *packs);
	/* a map's pack into the cart's memory, checked: 1, or 0 and packs->error;
	progress is called about ten times a second (0 to 1) */
	int (*load)(struct n64_packs *packs, int map, void (*progress)(float));
};

/* ---------- the program's side (n64_pack.c) */

/* where a map's key is in the text of maps/pack.base (behind it a blank and
the image's room), or NULL */
const char *n64_pack_key(const char *base, const char *folder);
/* the packs; NULL on a cartridge that takes none */
extern struct n64_packs *n64_packs;

/* at boot, after n64_romfs_start: the packs looked for, if this cartridge
takes any */
void n64_pack_start(void);
/* N64_PACK_NONE to N64_PACK_LARGE */
int n64_pack_state(int map);
/* (n64_pack_load, n64.h: 0 leaves the reason in n64_packs->error) */

#endif
