/*
N64_MENU_STORE.C

What the program keeps of the menu while a game runs: the maps and the game
types (the game asks for their names), the settings and their record in the
EEPROM (the pause menu changes some of them), and the menu's state for its
next time. The menu itself, its pages and its texts, is a module
(rom:/menu.dso: n64_menu.c, n64_menu_pages.c), loaded here as the menu opens
and given back before the chosen map loads, so that a game keeps none of it.
*/

#include <libdragon.h>
#include <malloc.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "n64.h"
#ifdef HALO_N64_MAP_PACKS
#include "n64_pack.h"
#endif
#include "n64_menu_store.h"

#define maps n64_menu_maps
#define game_types n64_menu_game_types
#define menu n64_menu_state

/* Settings: ANIMATIONS HALF RATE, read by the game's object updates
(source/objects/objects.c n64_object_unmoved) */
int n64_half_animation_rate;
/* Settings: FIELD OF VIEW, the first person's degrees across a 4:3 view
(source/main/main.c set_window_camera_values) */
int n64_field_of_view = 70;

/* ---------- what can be played */

#ifdef HALO_N64_CUSTOM_MAPS
/* the custom cartridge's maps (Custom Edition maps the ROM Builder made Xbox
maps of: tools/n64/ce_prepare.py), named by its file maps/custom.list, a
line a map: "<folder>|<NAME>|<game types>" (tools/n64/rombuilder.py). The
third part names those of placed_types that the map has the places for; a
line without it, an earlier ROM Builder's, allows them all */
#define CUSTOM_MAP_LIMIT 24
struct n64_menu_map n64_menu_maps[CUSTOM_MAP_LIMIT];
static int custom_map_count = -1;

static int custom_maps(void)
{
	char line[96];
	FILE *file;

	if (custom_map_count >= 0)
		return custom_map_count;
	custom_map_count = 0;
	if (!(file = fopen("rom:/maps/custom.list", "rb")))
		n64_fatal("this cartridge has no list of its maps (maps/custom.list)");
	while (custom_map_count < CUSTOM_MAP_LIMIT && fgets(line, sizeof(line), file))
	{
		char *name = strchr(line, '|'), *types;

		if (!name)
			continue;
		*name++ = 0;
		name[strcspn(name, "\r\n")] = 0;
		if ((types = strchr(name, '|')))
			*types++ = 0;
		if (!line[0] || strlen(line) >= sizeof(maps[0].folder))
			continue;
		snprintf(maps[custom_map_count].folder, sizeof(maps[0].folder), "%.*s", (int)sizeof(maps[0].folder) - 1, line);
		snprintf(maps[custom_map_count].name, sizeof(maps[0].name), "%.*s", (int)sizeof(maps[0].name) - 1,
			name[0] ? name : line);
		maps[custom_map_count].picture = -1;
		for (int i = 0; types && i < PLACED_TYPE_COUNT; i++)
			maps[custom_map_count].unsupported |= !strstr(types, placed_types[i]) << i;
		custom_map_count++;
	}
	fclose(file);
	if (!custom_map_count)
		n64_fatal("this cartridge's list of maps is empty (maps/custom.list)");
	return custom_map_count;
}
#define MAP_COUNT custom_maps()
/* (Firefight's Covenant are imported into each of them: convert.py) */
#define FIREFIGHT_MAP_COUNT MAP_COUNT
#else
#ifndef HALO_N64_PC_EXPANSION
const
#endif
/* (the PC maps' cartridge: closed up over the maps it has not, cartridge_maps) */
struct n64_menu_map n64_menu_maps[] = {
#ifdef HALO_N64_CAMPAIGN
	/* (the campaign cartridge's levels: port/n64/game/n64_campaign.c) */
	{"a30", "HALO", -1},
#else
	{"beavercreek", "BATTLE CREEK", 0},
	{"sidewinder", "SIDEWINDER", 1},
	{"damnation", "DAMNATION", 2},
	{"ratrace", "RAT RACE", 3},
	{"prisoner", "PRISONER", 4},
	{"hangemhigh", "HANG 'EM HIGH", 5},
	{"chillout", "CHILL OUT", 6},
	{"carousel", "DERELICT", 7},
	{"boardingaction", "BOARDING ACTION", 8},
	{"bloodgulch", "BLOOD GULCH", 9},
	{"wizard", "WIZARD", 10},
	{"putput", "CHIRON TL-34", 11},
	{"longest", "LONGEST", 12},
	/* PC-only maps require the matching converted PC map bank. */
#ifdef HALO_N64_PC_EXPANSION
	{"dangercanyon", "DANGER CANYON", 15},
	{"deathisland", "DEATH ISLAND", 14},
	{"gephyrophobia", "GEPHYROPHOBIA", 18},
	{"icefields", "ICE FIELDS", 13},
	{"infinity", "INFINITY", 16},
	{"timberland", "TIMBERLAND", 17},
#endif
#endif
};
#define LISTED_MAP_COUNT ((int)(sizeof(maps) / sizeof(maps[0])))
#define LISTED_XBOX_MAPS 13
#ifdef HALO_N64_PC_EXPANSION
/* the maps this cartridge has, and those of the Xbox game among them (the
list's first; Firefight's Covenant are only in these). All 19 do not fit in
a ROM's 64 MB: the ROM Builder leaves some of the Xbox game's out
(tools/n64/rombuilder.py). First asked for at boot (n64_map_home_reserve) */
static int map_count, xbox_map_count;

static int cartridge_maps(void)
{
#ifdef HALO_N64_MAP_PACKS
	/* (a line for each map that has a pack, and one with a slash for their
	folder when it is not HALO64: tools/n64/map_pack.py) */
	char packs[1024];
	FILE *base;
#endif

	if (map_count)
		return map_count;
#ifdef HALO_N64_MAP_PACKS
	packs[0] = 0;
	if ((base = fopen("rom:/maps/pack.base", "rb")))
	{
		packs[fread(packs, 1, sizeof(packs) - 1, base)] = 0;
		fclose(base);
	}
#endif
	for (int i = 0; i < LISTED_MAP_COUNT; i++)
	{
		char path[32];

		snprintf(path, sizeof(path), "maps/%s.map", maps[i].folder);
#ifdef HALO_N64_MAP_PACKS
		if (!dfs_rom_addr(path) && !n64_pack_key(packs, maps[i].folder))
			continue;
#else
		if (!dfs_rom_addr(path))
			continue;
#endif
		xbox_map_count += i < LISTED_XBOX_MAPS;
		maps[map_count++] = maps[i];
	}
	if (!xbox_map_count)
		n64_fatal("this cartridge has none of the Xbox game's maps");
	return map_count;
}
#define MAP_COUNT cartridge_maps()
#define FIREFIGHT_MAP_COUNT xbox_map_count
#else
#define MAP_COUNT LISTED_MAP_COUNT
#define FIREFIGHT_MAP_COUNT LISTED_XBOX_MAPS
#endif
/* the maps' pictures (ui/map<number>.sprite: the list's numbers, whatever maps there are) */
#define MAP_PICTURE_COUNT LISTED_MAP_COUNT
#endif
#ifndef MAP_PICTURE_COUNT
#define MAP_PICTURE_COUNT MAP_COUNT
#endif

const struct n64_menu_game_type n64_menu_game_types[] = {
	{"slayer", "SLAYER", 0, 2, "KILLS", {5, 10, 15, 25, 50}, 2},
	{"team_slayer", "TEAM SLAYER", 1, 2, "KILLS", {10, 25, 50, 75, 100}, 2},
	/* (slayer with everyone starting with a pistol and an assault rifle:
	port/n64/game/n64_game.c) */
	{"slayer_pro", "SLAYER PRO", 0, 2, "KILLS", {5, 10, 15, 25, 50}, 2},
	{"team_slayer_pro", "TEAM SLAYER PRO", 1, 2, "KILLS", {10, 25, 50, 75, 100}, 2},
	{"ctf", "CAPTURE THE FLAG", 1, 0, "FLAGS", {1, 3, 5, 7, 10}, 1},
	{"king", "KING OF THE HILL", 0, 1, "MINUTES", {1, 2, 3, 5, 10}, 1},
	{"team_king", "TEAM KING", 1, 1, "MINUTES", {1, 2, 3, 5, 10}, 1},
	{"oddball", "ODDBALL", 0, 3, "MINUTES", {1, 2, 3, 5, 10}, 1},
	{"team_oddball", "TEAM ODDBALL", 1, 3, "MINUTES", {1, 2, 3, 5, 10}, 1},
	{"race", "RACE", 0, 4, "LAPS", {1, 3, 5, 7, 10}, 1},
	{"team_race", "TEAM RACE", 1, 4, "LAPS", {1, 3, 5, 7, 10}, 1},
	/* (Slayer and Team Slayer in which no player sees another: port/n64/
	game/n64_screen_cheat_stub.c; their picture assets/gametype, original
	art, tools/n64/ui.py --emblem) */
	{"screen_cheat", "SCREEN CHEAT", 0, 6, "KILLS", {5, 10, 15, 25, 50}, 1},
	{"team_screen_cheat", "TEAM SCREEN CHEAT", 1, 6, "KILLS", {10, 25, 50, 75, 100}, 1},
};
#define GAME_TYPE_COUNT ((int)(sizeof(game_types) / sizeof(game_types[0])))

const char *n64_menu_map_folder(int map) { return map >= 0 && map < MAP_COUNT ? maps[map].folder : maps[0].folder; }
int n64_menu_map_count(void) { return MAP_COUNT; }
const char *n64_menu_map_name(int map) { return map >= 0 && map < MAP_COUNT ? maps[map].name : ""; }
const char *n64_menu_game_variant(int type) { return type >= 0 && type < GAME_TYPE_COUNT ? game_types[type].variant : "slayer"; }
int n64_menu_game_teams(int type) { return type >= 0 && type < GAME_TYPE_COUNT && game_types[type].teams; }
int n64_menu_game_type_count(void) { return GAME_TYPE_COUNT; }
int n64_menu_firefight_map_count(void) { return FIREFIGHT_MAP_COUNT; }
int n64_menu_map_picture_count(void) { return MAP_PICTURE_COUNT; }

int n64_menu_map_from_folder(const char *folder)
{
	for (int i = 0; i < MAP_COUNT; i++)
	{
		if (!strcmp(maps[i].folder, folder))
			return i;
	}
	return -1;
}

/* ---------- the menu's state, its settings */

struct n64_menu_state n64_menu_state = {
	.score_index = -1,
	.script_position = -1,
};

/* ZOOM SHADE's values, in the order the row steps through them (n64.h's
N64_ZOOM_SHADE_*) */
static const int zoom_shades[] = {N64_ZOOM_SHADE_AUTO, N64_ZOOM_SHADE_DITHER, N64_ZOOM_SHADE_BLEND};
#define ZOOM_SHADE_COUNT ((int)(sizeof(zoom_shades) / sizeof(zoom_shades[0])))

/* the next or previous value of zoom_shades (from one not in it: AUTO) */
int n64_menu_zoom_shade_step(int shade, int step)
{
	int i = 0;

	while (i < ZOOM_SHADE_COUNT && zoom_shades[i] != shade)
		i++;
	if (i == ZOOM_SHADE_COUNT)
		return zoom_shades[0];
	return zoom_shades[(i + step + ZOOM_SHADE_COUNT) % ZOOM_SHADE_COUNT];
}

/* the buzz a controller gives when its rumble is turned on (frames) */
#define RUMBLE_PULSE_FRAMES 12

/* ---------- the settings kept: the SETTINGS page and each controller's
CONTROLS, in the cartridge's EEPROM (4 kbit: the ROM's header asks for it,
tools/n64_build.py ed64romconfig --savetype eeprom4k; ares keeps it in a
save file). Read when the menu first runs; written when the SETTINGS or
CONTROLS page is left and when a game starts, if anything changed. A
missing or damaged record leaves the defaults. */

#define SAVED_BYTES 48 /* six of the EEPROM's 8-byte blocks */
#define SAVED_VERSION 1
#define SAVED_CONTROLS 16 /* where the controllers' start, 6 bytes each */

static unsigned char saved[SAVED_BYTES];
static int saved_read, saved_present;

/* the players' names (N64_PLAYER_NAMES), a record of their own from byte
64, past the settings and the online cartridge's name (48-63): seven blocks,
"H64P", its version, each controller's name as its text (11 bytes, 0 after
a shorter one), the checksum last. A name the list has not got, or a
missing or damaged record: none (PLAYER and the port's number) */
#define NAMES_AT 64
#define NAMES_BYTES 56
#define NAMES_VERSION 1
#define NAMES_LENGTH 11 /* each name's bytes */

static unsigned char names_saved[NAMES_BYTES];

/* two names in the list's alphabetical order, case ignored: below 0, 0 or
above 0, as strcmp */
int n64_menu_name_order(const char *a, const char *b)
{
	while (*a && (*a | (*a >= 'A' && *a <= 'Z') << 5) == (*b | (*b >= 'A' && *b <= 'Z') << 5))
		a++, b++;
	return (*a | (*a >= 'A' && *a <= 'Z') << 5) - (*b | (*b >= 'A' && *b <= 'Z') << 5);
}

static unsigned char saved_checksum(const unsigned char *bytes, int size)
{
	unsigned sum = 0x5A;

	for (int i = 0; i < size - 1; i++)
		sum = sum * 31 + bytes[i];
	return (unsigned char)(sum ^ (sum >> 8) ^ (sum >> 16));
}

static __attribute__((cold)) void settings_pack(unsigned char *bytes)
{
	memset(bytes, 0, SAVED_BYTES);
	memcpy(bytes, "H64S", 4);
	bytes[4] = SAVED_VERSION;
	bytes[5] = (unsigned char)menu.chunky;
	bytes[6] = (unsigned char)menu.half_animation;
	bytes[7] = (unsigned char)menu.no_particles;
	/* (SHIELD FLARE in bits 6 and 7, kept as 0 STANDARD, 2 OFF, 3 SIMPLE: 0,
	STANDARD, in the records kept before it; 1 is read as STANDARD) */
	bytes[8] = (unsigned char)(menu.view_model | (menu.shield_flare ^ 2) << 6);
	/* (byte 9 was the display's 480i, then high detail when that was 480i:
	set with ultra detail, so a record from then -- 3 with byte 9 -- is read
	as the ultra detail it was) */
	bytes[9] = (unsigned char)(menu.chunky == RESOLUTION_ULTRA);
	bytes[10] = (unsigned char)menu.widescreen;
	bytes[11] = (unsigned char)menu.hud_inset;
	bytes[12] = (unsigned char)menu.fps_counter;
	/* (byte 14: TERRAIN DETAIL in bits 0-5; HIGH DETAIL VIDEO STANDARD in
	bit 6, 0 in the records kept before it, so that they read SAFE; TEAMMATE
	MARKERS off in bit 7, 0, on, in the records kept before the row. A build
	from before the rows reads a record with either set as TERRAIN DETAIL out
	of range: its default) */
	bytes[14] = (unsigned char)(menu.terrain_detail | (menu.standard_video != 0) << 6 | (menu.no_markers != 0) << 7);
	/* (byte 15, a bit each, 0 in the records kept before them: DECALS off,
	ANTI-ALIASING on, DEDITHER on, HUD RESOLUTION STANDARD; bit 4 not used:
	a setting that is gone, HUD STYLE, 1 in some records; OBSTACLE STAND-INS
	off, bit 5, so that a record from before the row reads on; ZOOM SHADE in
	bits 6 and 7, N64_ZOOM_SHADE_*: 0, AUTO, in the records kept before
	it) */
	bytes[15] = (unsigned char)((menu.no_decals != 0) | (menu.antialias != 0) << 1 | (menu.dedither != 0) << 2 |
		(menu.hud_standard != 0) << 3 | (menu.no_standins != 0) << 5 |
		(menu.zoom_shade & 3) << 6);
	/* (FIELD OF VIEW in degrees after the controllers', 0 in the records
	kept before it: the default) */
	bytes[40] = (unsigned char)menu.field_of_view;
	/* (PROJECTILES after it, kept as 0 LIGHT, 1 HEAVY, 2 OFF, 3 FULL: 0,
	LIGHT, in the records kept before it) */
	bytes[41] = (unsigned char)(menu.projectiles == 0 ? 2 : menu.projectiles == 3 ? 3 : menu.projectiles - 1);
	/* (a bit a controller with its Rumble Pak off: 0 in the records kept
	before there was one, so theirs are on) */
	for (int p = 0; p < 4; p++)
		bytes[13] |= (unsigned char)((n64_controls[p].no_rumble != 0) << p);
	/* (SOUND QUALITY in bits 4 and 5 of the same byte, N64_SOUND_QUALITY_*,
	and the speed measure's answer in bits 6 and 7, SOUND_MEASURE_*: 0, AUTO
	and none, in the records kept before them; the player's choice kept as
	made, AUTO's never) */
	bytes[13] |= (unsigned char)((menu.sound_quality & 3) << 4 | (menu.sound_measure & 3) << 6);
	/* (two bits a controller, its SECOND PAD: 0 automatic, else the other
	port as the port's number xor it -- 1 to 3; 0 in the records kept before
	there was one) */
	for (int p = 0; p < 4; p++)
		if (n64_controls[p].partner)
			bytes[42] |= (unsigned char)((((n64_controls[p].partner - 1) ^ p) & 3) << (p * 2));
	/* (ARMS after it, N64_ARMS_*: 0, AUTO, in the records kept before it,
	so that they load with AUTO; the player's choice kept as made) */
	bytes[43] = (unsigned char)menu.arms;
	for (int p = 0; p < 4; p++)
	{
		unsigned char *controls = bytes + SAVED_CONTROLS + p * 6;

		controls[0] = n64_controls[p].scheme;
		controls[1] = n64_controls[p].toggle_crouch;
		controls[2] = n64_controls[p].inverted;
		controls[3] = n64_controls[p].swap_fire;
		controls[4] = (unsigned char)n64_controls[p].stick_speed;
		controls[5] = (unsigned char)n64_controls[p].c_speed;
	}
	/* (bytes 44 to 46, five bits a controller from the lowest: its player's
	colour, 0 none -- its place's -- in the records kept before there was
	one) */
	if (N64_PLAYER_COLOURS)
	{
		unsigned long colours = 0;

		for (int p = 0; p < 4; p++)
			colours |= (unsigned long)(n64_controls[p].colour & 31) << (p * 5);
		bytes[44] = (unsigned char)colours;
		bytes[45] = (unsigned char)(colours >> 8);
		bytes[46] = (unsigned char)(colours >> 16);
	}
	/* (byte 46's bit 4, past the colours' 20 bits: MOTION TRACKER off; 0,
	on, in the records kept before the row. A build from before it reads
	only the colours' bits) */
	if (TRACKER_ROW)
		bytes[46] |= (unsigned char)((menu.no_tracker != 0) << 4);
	/* (and its bit 5: LIVE SCORE off) */
	bytes[46] |= (unsigned char)((menu.no_live_score != 0) << 5);
	/* (and its bits 6 and 7: FAR HILLS, N64_FAR_HILLS_*: 0, AUTO, in the
	records kept before the row) */
	if (FAR_HILLS_ROW)
		bytes[46] |= (unsigned char)((menu.far_hills & 3) << 6);
	bytes[SAVED_BYTES - 1] = saved_checksum(bytes, SAVED_BYTES);
}

static __attribute__((cold)) void names_pack(unsigned char *bytes)
{
	memset(bytes, 0, NAMES_BYTES);
	memcpy(bytes, "H64P", 4);
	bytes[4] = NAMES_VERSION;
	for (int p = 0; p < 4; p++)
		if (n64_controls[p].name)
			strncpy((char *)bytes + 5 + p * NAMES_LENGTH, n64_player_name(n64_controls[p].name - 1), NAMES_LENGTH);
	bytes[NAMES_BYTES - 1] = saved_checksum(bytes, NAMES_BYTES);
}

static __attribute__((cold)) int names_unpack(const unsigned char *bytes)
{
	if (memcmp(bytes, "H64P", 4) || bytes[4] != NAMES_VERSION ||
		bytes[NAMES_BYTES - 1] != saved_checksum(bytes, NAMES_BYTES))
		return 0;
	for (int p = 0; p < 4; p++)
	{
		char text[NAMES_LENGTH + 1];

		memcpy(text, bytes + 5 + p * NAMES_LENGTH, NAMES_LENGTH);
		text[NAMES_LENGTH] = 0;
		n64_controls[p].name = 0;
		for (int i = 0; text[0] && i < n64_player_name_count(); i++)
			if (!n64_menu_name_order(text, n64_player_name(i)))
				n64_controls[p].name = (unsigned short)(i + 1);
	}
	return 1;
}

/* the record's settings taken, each checked (out of range: its default) */
static __attribute__((cold)) int settings_unpack(const unsigned char *bytes)
{
	if (memcmp(bytes, "H64S", 4) || bytes[4] != SAVED_VERSION ||
		bytes[SAVED_BYTES - 1] != saved_checksum(bytes, SAVED_BYTES))
		return 0;
	menu.chunky = bytes[5] < RESOLUTION_COUNT ? bytes[5] : 0;
	/* (480i asked for in a record from before high detail, or high detail
	when it was 480i: ultra detail) */
	if (bytes[9] && (menu.chunky == 0 || menu.chunky == RESOLUTION_HIGH))
		menu.chunky = RESOLUTION_ULTRA;
	menu.half_animation = bytes[6] != 0;
	menu.no_particles = bytes[7] != 0;
	menu.view_model = (bytes[8] & 0x3F) <= 3 ? bytes[8] & 0x3F : 0;
	menu.shield_flare = (bytes[8] >> 6 & 3) ^ 2;
	if (menu.shield_flare > N64_SHIELD_FLARE_STANDARD)
		menu.shield_flare = N64_SHIELD_FLARE_STANDARD;
	menu.widescreen = bytes[10] != 0;
	menu.hud_inset = bytes[11] <= HUD_INSET_MAXIMUM && !(bytes[11] % HUD_INSET_STEP) ? bytes[11] : 0;
	menu.fps_counter = bytes[12] != 0;
	menu.terrain_detail = (bytes[14] & 0x3F) <= 3 ? bytes[14] & 0x3F : 0;
	menu.standard_video = (bytes[14] >> 6) & 1;
	menu.no_markers = bytes[14] >> 7;
	menu.no_tracker = TRACKER_ROW && ((bytes[46] >> 4) & 1);
	menu.no_live_score = (bytes[46] >> 5) & 1;
	/* (3, which the row does not offer: AUTO) */
	menu.far_hills = FAR_HILLS_ROW ? (bytes[46] >> 6) % 3 : N64_FAR_HILLS_AUTO;
	menu.no_decals = bytes[15] & 1;
	menu.antialias = (bytes[15] >> 1) & 1;
	menu.dedither = (bytes[15] >> 2) & 1;
	menu.hud_standard = (bytes[15] >> 3) & 1;
	menu.no_standins = (bytes[15] >> 5) & 1;
	/* (a value the row does not offer: AUTO) */
	menu.zoom_shade = n64_menu_zoom_shade_step((bytes[15] >> 6) & 3, 0);
	menu.field_of_view = bytes[40] >= FOV_MINIMUM && bytes[40] <= FOV_MAXIMUM && !(bytes[40] % FOV_STEP) ?
		bytes[40] : FOV_DEFAULT;
	menu.projectiles = bytes[41] < 2 ? bytes[41] + 1 : bytes[41] == 2 ? 0 : bytes[41] == 3 ? 3 : 1;
	menu.arms = bytes[43] <= N64_ARMS_OFF ? bytes[43] : N64_ARMS_AUTO;
	/* (3, which neither offers: AUTO, no measure) */
	menu.sound_quality = ((bytes[13] >> 4) & 3) % 3;
	menu.sound_measure = (bytes[13] >> 6) % 3;
	/* (the menu's display made next takes it too) */
	n64_render_set_dedither(menu.dedither);
	for (int p = 0; p < 4; p++)
	{
		const unsigned char *controls = bytes + SAVED_CONTROLS + p * 6;
		signed char stick = (signed char)controls[4], c_speed = (signed char)controls[5];

		n64_controls[p].scheme = controls[0] < N64_SCHEME_COUNT ? controls[0] : 0;
		n64_controls[p].toggle_crouch = controls[1] != 0;
		n64_controls[p].inverted = controls[2] != 0;
		n64_controls[p].swap_fire = controls[3] != 0;
		/* (the 1-10 levels less 5) */
		n64_controls[p].stick_speed = stick >= -4 && stick <= 5 ? stick : 0;
		n64_controls[p].c_speed = c_speed >= -4 && c_speed <= 5 ? c_speed : 0;
		n64_controls[p].no_rumble = (bytes[13] >> p) & 1;
		{
			int other = (bytes[42] >> (p * 2)) & 3;

			n64_controls[p].partner = other ? (unsigned char)((p ^ other) + 1) : 0;
		}
		if (N64_PLAYER_COLOURS)
		{
			/* (its player's colour, bytes 44 to 46; over N64_COLOURS: none) */
			unsigned long colours = bytes[44] | (unsigned long)bytes[45] << 8 | (unsigned long)bytes[46] << 16;
			int colour = (int)(colours >> (p * 5)) & 31;

			n64_controls[p].colour = (unsigned char)(colour <= N64_COLOURS ? colour : 0);
		}
	}
	return 1;
}

__attribute__((cold)) void n64_menu_settings_load(void)
{
	if (saved_read)
		return;
	saved_read = 1;
	menu.field_of_view = FOV_DEFAULT;
	menu.projectiles = 1;
	menu.shield_flare = N64_SHIELD_FLARE_STANDARD;
	saved_present = eeprom_present() != EEPROM_NONE;
	if (!saved_present)
	{
		debugf("n64: no EEPROM, the settings are not kept\n");
		return;
	}
	/* (read at start-up, before the sound is made: block by block straight
	from the EEPROM, so that libdragon's EEPROM cache is still made where
	n64_main.c makes it, after the sound. The same command, port and data
	bytes as libdragon's eeprom_read_block_hw: 0x04, the EEPROM's read block
	command (libdragon's constant is in an internal header), 8 data bytes
	back. libdragon marks joybus_exec_cmd experimental: re-check this on a
	libdragon update) */
	for (int block = 0; block < SAVED_BYTES / EEPROM_BLOCK_SIZE; block++)
	{
		const uint8_t read_block[2] = {0x04, (uint8_t)block};

		joybus_exec_cmd(4, sizeof(read_block), EEPROM_BLOCK_SIZE, read_block, saved + block * EEPROM_BLOCK_SIZE);
	}
	debugf("n64: settings %s\n", settings_unpack(saved) ? "read" : "not kept yet (defaults)");
	if (N64_PLAYER_NAMES)
	{
		for (int block = 0; block < NAMES_BYTES / EEPROM_BLOCK_SIZE; block++)
		{
			const uint8_t read_block[2] = {0x04, (uint8_t)(NAMES_AT / EEPROM_BLOCK_SIZE + block)};

			joybus_exec_cmd(4, sizeof(read_block), EEPROM_BLOCK_SIZE, read_block,
				names_saved + block * EEPROM_BLOCK_SIZE);
		}
		/* (none kept: the record as it would be written now, so that it is
		written only once a name is chosen) */
		debugf("n64: names %s\n", names_unpack(names_saved) ? "read" : "not kept yet");
		if (memcmp(names_saved, "H64P", 4))
			names_pack(names_saved);
	}
}

__attribute__((cold)) void n64_menu_settings_save(void)
{
	unsigned char now[NAMES_BYTES > SAVED_BYTES ? NAMES_BYTES : SAVED_BYTES];

	if (!saved_present)
		return;
	if (N64_PLAYER_NAMES)
	{
		names_pack(now);
		if (memcmp(now, names_saved, NAMES_BYTES))
		{
			eeprom_write_bytes(now, NAMES_AT, NAMES_BYTES);
			memcpy(names_saved, now, NAMES_BYTES);
		}
	}
	settings_pack(now);
	if (!memcmp(now, saved, SAVED_BYTES))
		return;
	eeprom_write_bytes(now, 0, SAVED_BYTES);
	memcpy(saved, now, SAVED_BYTES);
}

/* SOUND QUALITY's rate at start-up (n64_main.c, before the sound is made):
the record read now, not as the menu first runs; 11,025 Hz for CRUNCHY,
and for AUTO where the last session's measure found the system slow */
int n64_menu_sound_is_crunchy(int quality)
{
	return quality == N64_SOUND_QUALITY_CRUNCHY ||
		(quality == N64_SOUND_QUALITY_AUTO && menu.sound_measure == SOUND_MEASURE_SLOW);
}

__attribute__((cold)) int n64_menu_sound_crunchy(void)
{
	n64_menu_settings_load();
	return n64_menu_sound_is_crunchy(menu.sound_quality);
}

void n64_controls_save(void)
{
	n64_menu_settings_save();
}

void n64_controls_step(int port, int row, int step, int cycle)
{
	struct n64_controls *controls;
	if (port < 0 || port >= 4 || row < 0 || row >= CONTROL_COUNT || !step)
		return;
	controls = &n64_controls[port];
	/* (a GameCube controller: one scheme of its own, no C buttons; the port's
	N64 scheme and C button speed kept as they are) */
	if (n64_input_gamecube(port) && (row == CONTROL_SCHEME || row == CONTROL_C_SPEED))
		return;
	if (row == CONTROL_SCHEME)
	{
		controls->scheme = (controls->scheme + N64_SCHEME_COUNT + (step < 0 ? -1 : 1)) % N64_SCHEME_COUNT;
		/* A crouch toggle or prior aim gesture must not cross a preset change. */
		controls->crouched = 0;
		controls->last_buttons = 0;
	}
	else if (row == CONTROL_CROUCH)
		controls->toggle_crouch = !controls->toggle_crouch;
	else if (row == CONTROL_LOOK)
		controls->inverted = !controls->inverted;
	else if (row == CONTROL_FIRE)
		controls->swap_fire = !controls->swap_fire;
	else if (row == CONTROL_RUMBLE)
	{
		controls->no_rumble = !controls->no_rumble;
		if (!controls->no_rumble)
			n64_input_rumble_pulse(port, RUMBLE_PULSE_FRAMES);
	}
	/* (two controllers: the C buttons do not look; the row chooses the
	second controller) */
	else if (row == CONTROL_C_SPEED && N64_SCHEME_IS_DUAL(controls->scheme))
		n64_input_partner_step(port, step);
	/* (a look speed that does nothing in this scheme, shown as -: kept for
	the schemes where it turns the player) */
	else if (!n64_look_speed_acts(port, row == CONTROL_C_SPEED))
		return;
	else
	{
		signed char *speed = row == CONTROL_STICK_SPEED ? &controls->stick_speed : &controls->c_speed;
		int level = 5 + *speed;
		level = cycle ? level % 10 + 1 : level + (step < 0 ? -1 : 1);
		if (level < 1) level = 1;
		if (level > 10) level = 10;
		*speed = (signed char)(level - 5);
	}
}

/* ---------- the menu: its module loaded, run and given back */

int n64_menu_run(struct n64_menu_choice *choice, const char *const *results, int result_count)
{
	unsigned long room, resident = 0;
	void *address = NULL, *home, *module;
	int chosen;

	/* the menu at 640x480 interlaced (the game's display given back at the
	start of a game) */
	n64_render_set_menu_display(1);
	/* (the module first of all in the menu's memory, in the maps' home; from
	the heap on a cartridge whose home has no room past the pictures) */
	home = n64_menu_memory_begin(&room);
	module = n64_module_load_into(N64_MENU_MODULE, N64_MENU_ENTRIES, 0, &address, home, room, &resident);
	if (!module)
		n64_fatal("the menu's file, menu.dso, is not in this ROM, or not this program's, or finds no memory: build the "
			"ROM again");
	if (module == home)
	{
		/* (the menu's memory's: nothing for n64_module_free) */
		n64_module_forget(module);
		n64_menu_alloc(resident);
	}
	chosen = ((const struct n64_menu_entries *)address)->run(choice, results, result_count);
	n64_menu_free(module);
	n64_menu_memory_end();
	return chosen;
}
