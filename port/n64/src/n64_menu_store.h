/*
N64_MENU_STORE.H

What the menu's module (rom:/menu.dso: n64_menu.c, n64_menu_pages.c) shares
with the program, which keeps it while a game runs (n64_menu_store.c): the
maps and the game types, the menu's state and settings, and their record in
the EEPROM.
*/

#ifndef N64_MENU_STORE_H
#define N64_MENU_STORE_H

/* the module's file and its one export. The program loads it as the menu
opens and gives it back once a game is chosen, before its map loads
(n64_menu_run, n64_menu_store.c) */
#define N64_MENU_MODULE "rom:/menu.dso"
#define N64_MENU_ENTRIES "n64_menu_entries"
struct n64_menu_entries
{
	/* n64_menu_run's (n64.h), from the menu's display on until what the menu
	loaded is given back */
	int (*run)(struct n64_menu_choice *choice, const char *const *results, int result_count);
};

/* the cartridge: the campaign's and the online one have no game setup of
their own (port/n64/docs/online), and CAMPAIGN or ONLINE on the title */
#ifdef HALO_N64_CAMPAIGN
#define CAMPAIGN_CARTRIDGE 1
#else
#define CAMPAIGN_CARTRIDGE 0
#endif
#ifdef HALO_N64_ONLINE
#define ONLINE_CARTRIDGE 1
#else
#define ONLINE_CARTRIDGE 0
#endif
/* MOTION TRACKER's row and its saved bit: the cartridges with a game setup
of their own (on the online cartridge the Link's game decides) */
#define TRACKER_ROW (!CAMPAIGN_CARTRIDGE && !ONLINE_CARTRIDGE)
/* FAR HILLS' row and its saved bits: the cartridges with a map that has them
(tools/n64/level_horizon.py LEVELS; the online one has the multiplayer one's) */
#ifdef HALO_N64_CUSTOM_MAPS
#define FAR_HILLS_ROW 0
#else
#define FAR_HILLS_ROW (!CAMPAIGN_CARTRIDGE)
#endif

/* ---------- what can be played */

struct n64_menu_map
{
#ifdef HALO_N64_CUSTOM_MAPS
	char folder[32], name[24];
#else
	const char *folder, *name;
#endif
	int picture; /* in ui/mp_map_grafix's order */
#ifdef HALO_N64_CUSTOM_MAPS
	int unsupported; /* a bit for each of placed_types */
#endif
};
#ifdef HALO_N64_CUSTOM_MAPS
/* the game types that need places in the map: flags, a hill, a ball, a track */
static const char *const placed_types[] = {"ctf", "king", "oddball", "race"};
#define PLACED_TYPE_COUNT ((int)(sizeof(placed_types) / sizeof(placed_types[0])))
#endif

struct n64_menu_game_type
{
	const char *variant, *name;
	int teams;
	int picture; /* in ui/game_type_grafix's order (6: Screen Cheat's own, ui.py --emblem) */
	const char *unit;
	int scores[5];
	int default_score;
};

/* (both lists' counts: n64_menu_map_count, n64_menu_game_type_count; the
maps that Firefight has, the list's first; the maps' pictures) */
#if defined(HALO_N64_CUSTOM_MAPS) || defined(HALO_N64_PC_EXPANSION)
extern struct n64_menu_map n64_menu_maps[];
#else
extern const struct n64_menu_map n64_menu_maps[];
#endif
extern const struct n64_menu_game_type n64_menu_game_types[];
int n64_menu_game_type_count(void);
int n64_menu_firefight_map_count(void);
int n64_menu_map_picture_count(void);

/* ---------- the settings */

#define FOV_DEFAULT 70
#define FOV_MINIMUM 60
#define FOV_MAXIMUM 110
#define FOV_STEP 5

/* the 3D's resolutions from the lowest (menu.chunky's values) */
#define RESOLUTION_HIGH 3
#define RESOLUTION_ULTRA 4
#define RESOLUTION_COUNT 5
#define HUD_INSET_STEP 4
#define HUD_INSET_MAXIMUM 20
/* (the speed measure's answer kept in the record: none yet, fast, slow) */
enum { SOUND_MEASURE_NONE, SOUND_MEASURE_FAST, SOUND_MEASURE_SLOW };
/* ZOOM SHADE's next or previous value (from one that the row has not: AUTO) */
int n64_menu_zoom_shade_step(int shade, int step);
/* whether a SOUND QUALITY makes the sound at 11,025 Hz */
int n64_menu_sound_is_crunchy(int quality);
/* two players' names in the list's order, as strcmp */
int n64_menu_name_order(const char *a, const char *b);
/* (n64_menu_store.c's, the game's while it plays) */
extern int n64_half_animation_rate, n64_field_of_view;
/* the record read (once) and written (if anything changed) */
void n64_menu_settings_load(void);
void n64_menu_settings_save(void);

/* ---------- the state */

#ifdef HALO_N64_ONLINE
#define NAME_LENGTH 11
#endif

/* a controller's input in the menu */
struct n64_menu_pad
{
	joypad_buttons_t pressed;
	int up, down, left, right; /* this frame, from the d-pad or the stick */
	int stick_held, stick_timer;
};

/* the map's or the game type's picture on the screen, read into a place of
its own that the next picture of its kind reuses: scrolling through the maps
asks the heap for nothing (it used to load each picture before the one it
replaced was freed, and ran out of memory when scrolled through quickly) */
struct shown_picture
{
	sprite_t *sprite;
	/* the picture's number + 1 (0: none yet; a picture with no room for it
	is not tried again until another one is shown) */
	int shown;
	void *place;
	int place_size;
};

/* the menu's state: it outlives the menu's module, so that the next menu goes
on where this one was */
struct n64_menu_state
{
	int loaded;
	struct n64_font *large, *small;
	sprite_t *logo;
	struct shown_picture map_picture, type_picture;
	/* the settings (particles: on unless turned off); the 3D's resolution:
	0 standard, 1 medium (256 of 320), 2 chunky (half), 3 high detail
	(640x240), 4 ultra detail (480i: n64_render_set_high_detail) */
	int chunky;
	/* the anamorphic picture */
	int widescreen;
	/* the models' poses at half their rate (n64_half_animation_rate) */
	int half_animation;
	int no_particles;
	/* 0 low, 1 medium, 2 high */
	int view_model;
	/* ARMS: N64_ARMS_* (n64_render_set_arms) */
	int arms;
	/* FAR HILLS: N64_FAR_HILLS_* (n64_far_hills) */
	int far_hills;
	/* pixels, HUD_INSET_STEP at a time up to HUD_INSET_MAXIMUM */
	int hud_inset;
	int fps_counter;
	/* SOUND QUALITY: N64_SOUND_QUALITY_*; and the last speed measure's
	answer, kept for AUTO's choice at the next start: SOUND_MEASURE_* */
	int sound_quality, sound_measure;
	/* TERRAIN DETAIL (n64_render_set_terrain_detail): full, high, medium,
	low */
	int terrain_detail;
	/* DECALS off (n64_paint_set_decals), ANTI-ALIASING and DEDITHER on
	(n64_render_set_antialias, n64_render_set_dedither) */
	int no_decals, antialias, dedither;
	/* HUD RESOLUTION STANDARD: the HUD 320 across, not at high detail
	(n64_render_set_hud_detail) */
	int hud_standard;
	/* OBSTACLE STAND-INS off (n64_render_set_standins) */
	int no_standins;
	/* TEAMMATE MARKERS off (n64_render_set_markers; CONTENT OPTIONS, the
	online cartridge's SETTINGS; saved) */
	int no_markers;
	/* MOTION TRACKER off (n64_menu_choice.no_tracker at a game's start;
	CONTENT OPTIONS; saved) */
	int no_tracker;
	/* LIVE SCORE off (n64_live_score_on; CONTENT OPTIONS; saved) */
	int no_live_score;
	/* HIGH DETAIL VIDEO STANDARD; 0, SAFE, the default (a temporary
	workaround: n64_render_set_standard_video) */
	int standard_video;
	/* PROJECTILES: 0 off, 1 light, 2 heavy, 3 full (n64_projectiles_set_mode) */
	int projectiles;
	/* SHIELD FLARE: 0 off, 1 simple, 2 standard
	(n64_render_set_shield_flare) */
	int shield_flare;
	/* ZOOM SHADE (the HUD's zoomed views): N64_ZOOM_SHADE_*, one of
	zoom_shades (n64_hud_set_zoom_shade) */
	int zoom_shade;
	/* FIELD OF VIEW: degrees, FOV_MINIMUM to FOV_MAXIMUM a FOV_STEP at a
	time (n64_field_of_view) */
	int field_of_view;
	/* the CONTROLS page: each controller's chosen row (CONTROL_*), and the
	controller whose row the help line explains */
	int control_row[4];
	int control_pad;
	/* the CONTROL STYLE page (Z on CONTROLS): the controller whose scheme it
	pictures */
	int layout_pad;
	/* the scene */
	int sky_model, ring_model;
	float ring[13];
	/* how many groups of the ring and camera points the scene file gave (their
	tables: n64_menu.c) */
	int ring_groups;
	int point_count;
	float frame;
	/* the title's camera on its path */
	struct
	{
		int started;
		unsigned long long last_ticks;
		float time;
		float position[3], velocity[3], acceleration[3];
		float forward[3], up[3], spin_velocity[3], spin_acceleration[3];
		float field_of_view;
	} camera;
	struct n64_menu_pad pads[4];
	/* the setup's SCORE TO WIN, its place in the game type's list */
	int score_index;
	/* (testing, "debug_menu") */
	char script[64];
	int script_position;
	/* (CAMPAIGN or FIREFIGHT opened before: NORMAL only the first time) */
	int difficulty_chosen;
#ifdef HALO_N64_ONLINE
	/* the player's name in online games and its keyboard; the port online */
	struct
	{
		char name[NAME_LENGTH + 1];
		int read;
		/* the keyboard: open, its text, the key chosen */
		int open;
		char text[NAME_LENGTH + 1];
		int row, column;
	} naming;
	int online_port;
	/* (its n64_link_state at the menu's last frame) */
	int link_was;
#endif
};
extern struct n64_menu_state n64_menu_state;

#endif
