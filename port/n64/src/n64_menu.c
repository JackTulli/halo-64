/*
N64_MENU.C

The N64's own menu, split screen multiplayer only, over the scene behind
Halo's main menu (tools/n64/ui.py): the space sky and the ring, seen from
the menu's "multiplayer" camera point, slowly drifting. Halo's fonts and
pictures (the logo, the maps' and the game types'). The menu runs at 640x480
interlaced (n64_render_set_menu_display; the game at 320x240), the size
Halo's menus were made for: text and pictures at their own size.

The title offers MULTIPLAYER, FIREFIGHT, CONTROLS and SETTINGS. Controls:
each controller chooses its own scheme, crouch held or toggled, look
inverted or not, fire and grenades swapped or not, and the stick's and the
C buttons' look speeds, on its own panel (n64_controls, xdk_input.c). Multiplayer is the game's
setup: the players join with A on their controller (B leaves, Z changes
team), any of them chooses the game type, the map and the score to win;
START (or A on "START GAME") plays. Settings: particles on or off, the 3D's
resolution (standard; medium, the game's 3D drawn at four fifths
of the width and widened; chunky, half as wide, its pixels twice as wide:
n64_render_set_chunky; high detail, 640x240 at 240p; ultra detail, 480i
where the map leaves the memory: n64_render_set_high_detail), the
anamorphic widescreen picture (n64_render_set_anamorphic), the view
models' quality (n64_render_set_view_model_quality), the animation rate
(full, or half: n64_half_animation_rate), the HUD's inset from
the screen's edges for a television's overscan (n64_hud_set_inset), the FPS
counter (off unless turned on); the settings and controls are kept in the
cartridge's EEPROM (settings_load, settings_save). After a
game, its results first. n64_menu_run returns the choices; the
game side (port/n64/game/n64_game.c) makes the game.
*/

#include <libdragon.h>
#include <math.h>
#include <malloc.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "n64.h"
#ifdef HALO_N64_ONLINE
#include "n64_link.h"
#endif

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
line a map: "<folder>|<NAME>" (tools/n64/rombuilder.py) */
#define CUSTOM_MAP_LIMIT 24
static struct
{
	char folder[32], name[24];
	int picture;
} maps[CUSTOM_MAP_LIMIT];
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
		char *name = strchr(line, '|');

		if (!name)
			continue;
		*name++ = 0;
		name[strcspn(name, "\r\n")] = 0;
		if (!line[0] || strlen(line) >= sizeof(maps[0].folder))
			continue;
		snprintf(maps[custom_map_count].folder, sizeof(maps[0].folder), "%s", line);
		snprintf(maps[custom_map_count].name, sizeof(maps[0].name), "%s", name[0] ? name : line);
		maps[custom_map_count].picture = -1;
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
static const struct
{
	const char *folder, *name;
	int picture; /* in ui/mp_map_grafix's order */
} maps[] = {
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
#define MAP_COUNT ((int)(sizeof(maps) / sizeof(maps[0])))
#define FIREFIGHT_MAP_COUNT 13
#endif

static const struct
{
	const char *variant, *name;
	int teams;
	int picture; /* in ui/game_type_grafix's order (6: Screen Cheat's own, ui.py --emblem) */
	const char *unit;
	int scores[5];
	int default_score;
} game_types[] = {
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

/* the players' colours (Halo's colour indices: red, blue, green, yellow)
and how the menu shows them */
static const int player_colors[4] = {2, 3, 6, 5};
static const unsigned long player_rgb[4] = {0xC82020, 0x2050D8, 0x20A040, 0xE0C820};
static const unsigned long team_rgb[2] = {0xC82020, 0x2050D8};

const char *n64_menu_map_folder(int map) { return map >= 0 && map < MAP_COUNT ? maps[map].folder : maps[0].folder; }
int n64_menu_map_count(void) { return MAP_COUNT; }
const char *n64_menu_map_name(int map) { return map >= 0 && map < MAP_COUNT ? maps[map].name : ""; }
const char *n64_menu_game_variant(int type) { return type >= 0 && type < GAME_TYPE_COUNT ? game_types[type].variant : "slayer"; }
int n64_menu_game_teams(int type) { return type >= 0 && type < GAME_TYPE_COUNT && game_types[type].teams; }

/* the index-th player's colour, as before (its place's; the team's with
teams), but in a local multiplayer game without teams the colour its
controller's player chose (the pause menu's COLOR page) */
static int player_colour(const struct n64_menu_choice *c, int index)
{
	int chosen = n64_controls[c->ports[index] & 3].colour;

	if (c->firefight || c->campaign)
		return player_colors[index & 3];
	if (n64_menu_game_teams(c->game_type))
		return c->teams[index] ? 3 : 2;
	if (!N64_PLAYER_COLOURS || c->online || !chosen)
		return player_colors[index & 3];
	return chosen - 1;
}

/* a player card's colour: the menu's own shade of the four colours the
players' places have, chosen or not (so that a chosen RED and a place's red
look alike); Halo's for the others */
static unsigned long card_colour(const struct n64_menu_choice *c, int index)
{
	int colour = player_colour(c, index);

	for (int i = 0; i < 4; i++)
		if (colour == player_colors[i])
			return player_rgb[i];
	return (unsigned long)n64_profile_color_table[colour];
}

int n64_menu_map_from_folder(const char *folder)
{
	for (int i = 0; i < MAP_COUNT; i++)
	{
		if (!strcmp(maps[i].folder, folder))
			return i;
	}
	return -1;
}

/* ---------- the menu's things */

#define TEXT_COLOR 0xFF8CC0FFu
#define TEXT_BRIGHT 0xFFFFFFFFu
#define TEXT_DIM 0xC05880B0u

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

static struct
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
	/* TEAMMATE MARKERS off (n64_render_set_markers) */
	int no_markers;
	/* HIGH DETAIL VIDEO STANDARD; 0, SAFE, the default (a temporary
	workaround: n64_render_set_standard_video) */
	int standard_video;
	/* PROJECTILES: 0 off, 1 light, 2 heavy, 3 full (n64_projectiles_set_mode) */
	int projectiles;
	/* SHIELD FLARE: 0 off, 1 simple, 2 standard
	(n64_render_set_shield_flare) */
	int shield_flare;
	/* HUD STYLE 64: the HUD redrawn for the N64 (n64_hud_set_style) */
	int hud_style;
	/* ZOOM SHADE (HUD STYLE 64's): N64_ZOOM_SHADE_*, one of zoom_shades
	(n64_hud_set_zoom_shade) */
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
	/* the ui scenario's camera points: position, forward, up, horizontal
	field of view */
	char point_names[16][32];
	float points[16][10];
	int point_count;
	float frame;
} menu;

/* the title's camera, as Halo's: the ui scenario's script ring_loop sets
the camera to uicam, then to point_2 ... point_11 in turn, round and round,
each with a 400-tick transition (13 s: whole seconds) and the next one 200
ticks (6.7 s) later, so that the camera never quite arrives; Halo's observer
glides it (camera/observer.c: from where it is, with its velocity and
acceleration, a quintic to rest at the point in the time left, planned again
every frame). In real time, whatever the frame rate */
static const char *const camera_path[] = {
	"uicam", "point_2", "point_3", "point_4", "point_5", "point_6",
	"point_7", "point_8", "point_9", "point_10", "point_11",
};
#define CAMERA_PATH_LENGTH ((int)(sizeof(camera_path) / sizeof(camera_path[0])))
#define CAMERA_INTERVAL (200.f / 30.f)
#define CAMERA_TRANSITION 13.f

static struct
{
	int started;
	unsigned long long last_ticks;
	float time;
	float position[3], velocity[3], acceleration[3];
	float forward[3], up[3], spin_velocity[3], spin_acceleration[3];
	float field_of_view;
} camera;

static sprite_t *picture(struct shown_picture *shown, const char *kind, int number)
{
	char path[48];
	FILE *file;
	int file_size, size, need = 0;

	if (number < 0 || number >= (!strcmp(kind, "map") ? MAP_COUNT : 16))
		return NULL;
	if (shown->shown == number + 1)
		return shown->sprite;
	/* (the RDP may still be drawing the picture before from its place) */
	rspq_wait();
	if (shown->sprite)
		sprite_free(shown->sprite);
	shown->sprite = NULL;
	shown->shown = number + 1;
	snprintf(path, sizeof(path), "rom:/ui/%s%d.sprite", kind, number);
	if (!(file = fopen(path, "rb")))
		return NULL;
	fseek(file, 0, SEEK_END);
	file_size = (int)ftell(file);
	fseek(file, 0, SEEK_SET);
	size = file_size;
	/* (the room it needs, its in-place decompression's included) */
	asset_loadf_into(file, &size, NULL, &need);
	if (need > shown->place_size)
	{
		free(shown->place);
		shown->place_size = 0;
		/* (a little over, for the next picture of the kind) */
		need = (need + 2048 + 15) & ~15;
		if (!n64_heap_has(need + 16 * 1024) || !(shown->place = memalign(16, need)))
		{
			/* no room: no picture rather than a crash */
			shown->place = NULL;
			fclose(file);
			return NULL;
		}
		shown->place_size = need;
	}
	fseek(file, 0, SEEK_SET);
	size = file_size;
	need = shown->place_size;
	if (asset_loadf_into(file, &size, shown->place, &need))
		shown->sprite = sprite_load_buf(shown->place, size);
	fclose(file);
	return shown->sprite;
}

/* a picture's place given back (once the RDP is done with it: the caller
waits for it) */
static void picture_free(struct shown_picture *shown)
{
	if (shown->sprite)
		sprite_free(shown->sprite);
	free(shown->place);
	*shown = (struct shown_picture){0};
}

static void load_scene(void)
{
	FILE *file = fopen("rom:/ui/scene.bin", "rb");
	uint8_t header[8];
	uint32_t count;

	menu.sky_model = menu.ring_model = -1;
	if (!file)
		return;
	if (fread(header, 1, 8, file) == 8 && !memcmp(header, "H64S", 4))
	{
		menu.sky_model = (header[4] << 8) | header[5];
		menu.ring_model = (header[6] << 8) | header[7];
		fread(menu.ring, 4, 13, file);
		fread(&count, 4, 1, file);
		/* the camera points (the title's camera goes from one to the next) */
		menu.point_count = 0;
		for (uint32_t i = 0; i < count && menu.point_count < 16; i++)
		{
			if (fread(menu.point_names[menu.point_count], 1, 32, file) != 32 ||
				fread(menu.points[menu.point_count], 4, 10, file) != 10)
				break;
			menu.point_names[menu.point_count][31] = 0;
			menu.point_count++;
		}
	}
	fclose(file);
}

static void menu_load(void)
{
	if (!menu.loaded)
	{
		n64_menu_memory_begin();
		menu.large = n64_font_load("large");
		menu.small = n64_font_load("small");
		menu.logo = n64_menu_sprite_load("rom:/ui/logo.sprite");
		load_scene();
		menu.loaded = 1;
	}
	/* the title music (going on where it was if the menu is back) */
	n64_music_start();
	/* the game's level and models give way to the scene's */
	n64_render_load_scene("ui");
	n64_render_set_clear_color(0x000000);
	n64_render_set_fog(0, 0.f, 0.f);
}

/* the menu's things give their memory back to the game (once the RSP and
the RDP are done with them) */
static void menu_unload(void)
{
	rspq_wait();
	n64_font_free(menu.large);
	n64_font_free(menu.small);
	menu.large = menu.small = NULL;
	if (menu.logo)
		n64_menu_sprite_free(menu.logo);
	menu.logo = NULL;
	picture_free(&menu.map_picture);
	picture_free(&menu.type_picture);
	menu.loaded = 0;
	n64_render_load_scene(NULL);
	n64_menu_memory_end();
}

/* ---------- drawing */

static const float *camera_point(const char *name)
{
	for (int i = 0; i < menu.point_count; i++)
	{
		if (!strcmp(menu.point_names[i], name))
			return menu.points[i];
	}
	return menu.point_count ? menu.points[0] : NULL;
}

/* one value's step toward its target (observer.c's polynomial): the
displacement to go, the velocity and acceleration (updated), the time left
and the step's; returns how far to move */
static float glide(float displacement, float *velocity, float *acceleration, float remaining, float dt)
{
	float i1, i2, i3, i4, i5, v, a, b, c, r, r2, delta;

	if (remaining <= dt || remaining <= 0.f)
	{
		*velocity = *acceleration = 0.f;
		return displacement;
	}
	i1 = 1.f / remaining;
	i2 = i1 * i1;
	i3 = i2 * i1;
	i4 = i3 * i1;
	i5 = i4 * i1;
	/* (Halo's velocity runs against the time left) */
	v = -*velocity;
	a = *acceleration * i3 * 0.5f - (v * i4 * 3.f + displacement * i5 * 6.f);
	b = v * i3 * 7.f + displacement * i4 * 15.f - *acceleration * i2;
	c = *acceleration * i1 * 0.5f - (v * i2 * 4.f + displacement * i3 * 10.f);
	r = remaining - dt;
	r2 = r * r;
	delta = a * r2 * r2 * r + b * r2 * r2 + c * r2 * r + displacement;
	*velocity = -(5.f * a * r2 * r2 + 4.f * b * r2 * r + 3.f * c * r2);
	*acceleration = 20.f * a * r2 * r + 12.f * b * r2 + 6.f * c * r;
	return delta;
}

static void cross(const float *a, const float *b, float *out)
{
	out[0] = a[1] * b[2] - a[2] * b[1];
	out[1] = a[2] * b[0] - a[0] * b[2];
	out[2] = a[0] * b[1] - a[1] * b[0];
}

static void normalize(float *v)
{
	float length = sqrtf(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);

	if (length > 1e-6f)
	{
		v[0] /= length;
		v[1] /= length;
		v[2] /= length;
	}
}

/* v turned about the unit axis by the angle (Rodrigues) */
static void rotate(float *v, const float *axis, float angle)
{
	float k_v[3], s = sinf(angle), c = cosf(angle), dot = axis[0] * v[0] + axis[1] * v[1] + axis[2] * v[2];

	cross(axis, v, k_v);
	for (int i = 0; i < 3; i++)
		v[i] = v[i] * c + k_v[i] * s + axis[i] * dot * (1.f - c);
}

/* the rotation (axis times angle) from the frame forward, up to the point's */
static void rotation_to(const float *forward, const float *up, const float *point, float *out)
{
	float left[3], target_left[3], m[3][3];
	const float *target_forward = point + 3, *target_up = point + 6;
	float angle, s;

	cross(up, forward, left);
	cross(target_up, target_forward, target_left);
	/* target frame times the current one's transpose (frames as columns:
	forward, left, up) */
	for (int i = 0; i < 3; i++)
	{
		for (int j = 0; j < 3; j++)
			m[i][j] = target_forward[i] * forward[j] + target_left[i] * left[j] + target_up[i] * up[j];
	}
	angle = acosf(fmaxf(-1.f, fminf(1.f, (m[0][0] + m[1][1] + m[2][2] - 1.f) * 0.5f)));
	s = sinf(angle);
	if (angle < 1e-4f || s < 1e-4f)
	{
		out[0] = out[1] = out[2] = 0.f;
		return;
	}
	out[0] = (m[2][1] - m[1][2]) / (2.f * s) * angle;
	out[1] = (m[0][2] - m[2][0]) / (2.f * s) * angle;
	out[2] = (m[1][0] - m[0][1]) / (2.f * s) * angle;
}

static void update_camera(void)
{
	unsigned long long now = get_ticks();
	const float *point;
	float dt, since, remaining, turn[3], step[3], angle;
	int command;

	if (!menu.point_count)
		return;
	if (!camera.started)
	{
		/* (testing, port.json flag "debug_title_time=<seconds>": the path
		from there, the camera at that command's point) */
		char text[16];
		float start = n64_debug_text("debug_title_time", text, sizeof(text)) ? (float)atof(text) : 0.f;

		point = camera_point(camera_path[(int)(start / CAMERA_INTERVAL) % CAMERA_PATH_LENGTH]);
		memset(&camera, 0, sizeof(camera));
		memcpy(camera.position, point, sizeof(camera.position));
		memcpy(camera.forward, point + 3, sizeof(camera.forward));
		memcpy(camera.up, point + 6, sizeof(camera.up));
		camera.field_of_view = point[9];
		camera.time = start;
		camera.last_ticks = now;
		camera.started = 1;
	}
	dt = (float)(now - camera.last_ticks) / (float)TICKS_PER_SECOND;
	camera.last_ticks = now;
	/* (a long stall, a game in between: no leap) */
	dt = fminf(fmaxf(dt, 0.f), 0.1f);
	camera.time += dt;
	command = (int)(camera.time / CAMERA_INTERVAL);
	since = camera.time - command * CAMERA_INTERVAL;
	remaining = CAMERA_TRANSITION - since;
	point = camera_point(camera_path[command % CAMERA_PATH_LENGTH]);
	for (int k = 0; k < 3; k++)
		camera.position[k] += glide(point[k] - camera.position[k], &camera.velocity[k], &camera.acceleration[k],
			remaining, dt);
	/* the orientation: the rotation still to go, glided as a vector */
	rotation_to(camera.forward, camera.up, point, turn);
	for (int k = 0; k < 3; k++)
		step[k] = glide(turn[k], &camera.spin_velocity[k], &camera.spin_acceleration[k], remaining, dt);
	angle = sqrtf(step[0] * step[0] + step[1] * step[1] + step[2] * step[2]);
	if (angle > 1e-6f)
	{
		float axis[3] = {step[0] / angle, step[1] / angle, step[2] / angle};
		float left[3];

		rotate(camera.forward, axis, angle);
		rotate(camera.up, axis, angle);
		/* (kept square) */
		normalize(camera.forward);
		cross(camera.up, camera.forward, left);
		cross(camera.forward, left, camera.up);
		normalize(camera.up);
	}
	if (point[9] > 0.1f)
		camera.field_of_view = point[9];
}

static void draw_scene(void)
{
	struct n64_view view;
	float c[3];

	update_camera();
	memcpy(c, camera.position, sizeof(c));
	memset(&view, 0, sizeof(view));
	for (int k = 0; k < 3; k++)
	{
		view.position[k] = camera.position[k];
		view.forward[k] = camera.forward[k];
		view.up[k] = camera.up[k];
	}
	/* the camera point's field of view is horizontal */
	view.vertical_field_of_view = camera.field_of_view > 0.1f ?
		2.f * atanf(tanf(camera.field_of_view * 0.5f) * 0.75f) : 0.9f;
	view.z_near = 0.02f;
	view.z_far = 200.f;
	/* the whole screen (the menu's 640x480; 320x240 for the loading frame
	once the game's display is back) */
	view.x0 = 0;
	view.y0 = 0;
	view.x1 = (short)n64_render_screen_width();
	view.y1 = (short)n64_render_screen_height();
	view.local_player_index = 0;
	view.visible_clusters = NULL;
	n64_render_view(&view);
	if (menu.sky_model >= 0)
	{
		/* the sky about the eye */
		static const unsigned char permutations[16];
		float matrix[13] = {1.f, 1, 0, 0, 0, 1, 0, 0, 0, 1, c[0], c[1], c[2]};
		struct n64_object sky = {
			.model_tag_index = (short)menu.sky_model, .node_count = 1, .node_matrices = matrix,
			.region_permutations = permutations, .region_count = 0,
			.center = {c[0], c[1], c[2]}, .radius = 1000.f, .tint = {0xFF, 0xFF, 0xFF, 0xFF},
			.tier = N64_TIER_DECORATION,
		};

		n64_render_object(&sky);
	}
	if (menu.ring_model >= 0)
	{
		static const unsigned char permutations[16];
		struct n64_object ring = {
			.model_tag_index = (short)menu.ring_model, .node_count = 1, .node_matrices = menu.ring,
			.region_permutations = permutations, .region_count = 0,
			.center = {menu.ring[10], menu.ring[11], menu.ring[12]}, .radius = 40.f, .tint = {0xFF, 0xFF, 0xFF, 0xFF},
			.tier = N64_TIER_DECORATION,
		};

		n64_render_object(&ring);
	}
	/* the scene before the menu over it */
	n64_render_flush();
}

/* The menu's screens are laid out on its 640x480 interlaced screen
(n64_render_set_menu_display), the size Halo's fonts and pictures were made
for (the Xbox's menus): text at its own size. What matters stays inside
what every television shows, ~5% in from the edges; lines are two pixels
thick (a one-pixel line is in one field of the two and flickers on an
interlaced television). */
#define SCREEN_W 640
#define SCREEN_H 480
#define SAFE_LEFT 32
#define SAFE_RIGHT (SCREEN_W - 32)
#define SAFE_BOTTOM (SCREEN_H - 24)
#define LINE 2
#define FRAME_COLOR 0xFF8CC0FFu
#define CHOSEN_COLOR 0xA0306CB8u

/* With the anamorphic widescreen setting (a 16:9 picture squeezed into the
4:3 one, the television stretching it back) the menu's 2D is squeezed by
3/4 about the screen's middle: it keeps its shape, in a 4:3 area in the
middle of the wide picture, over the scene drawn wide; what spans the whole
screen (the pages' backdrops) still does */
static float squeeze(void)
{
	return menu.widescreen ? 0.75f : 1.f;
}

static float squeezed_x(float x)
{
	float middle = n64_render_screen_width() * 0.5f;

	return middle + (x - middle) * squeeze();
}

static void menu_text(struct n64_font *font, int x, int y, unsigned long color, const char *text)
{
	if (squeeze() == 1.f)
		n64_text_draw(font, x, y, color, text);
	else
		n64_text_draw_scaled(font, squeezed_x(x), y, color, text, squeeze());
}

static void panel(int x0, int y0, int x1, int y1, unsigned long argb)
{
	int whole = x0 <= 0 && x1 >= n64_render_screen_width();

	rdpq_sync_pipe();
	rdpq_set_mode_standard();
	rdpq_mode_combiner(RDPQ_COMBINER_FLAT);
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_set_prim_color(RGBA32((argb >> 16) & 0xFF, (argb >> 8) & 0xFF, argb & 0xFF, argb >> 24));
	if (whole || squeeze() == 1.f)
		rdpq_fill_rectangle(x0, y0, x1, y1);
	else
		rdpq_fill_rectangle(squeezed_x(x0), y0, squeezed_x(x1), y1);
}

/* a frame's four sides (not overlapping: they are blended) */
static void frame_line(int x0, int y0, int x1, int y1, unsigned long argb)
{
	panel(x0, y0, x1, y0 + LINE, argb);
	panel(x0, y1 - LINE, x1, y1, argb);
	panel(x0, y0 + LINE, x0 + LINE, y1 - LINE, argb);
	panel(x1 - LINE, y0 + LINE, x1, y1 - LINE, argb);
}

/* the chosen row's box */
static void chosen(int x0, int y0, int x1, int y1)
{
	panel(x0, y0, x1, y1, CHOSEN_COLOR);
	frame_line(x0, y0, x1, y1, FRAME_COLOR);
}

static void blit(sprite_t *sprite, int x, int y, float scale)
{
	surface_t surface;

	if (!sprite)
		return;
	surface = sprite_get_pixels(sprite);
	rdpq_sync_pipe();
	rdpq_set_mode_standard();
	rdpq_mode_alphacompare(1);
	/* (at its own size texel for pixel: filtering would only blur it) */
	rdpq_mode_filter(scale == 1.f && squeeze() == 1.f ? FILTER_POINT : FILTER_BILINEAR);
	if (sprite_get_format(sprite) == FMT_RGBA16 || sprite_get_format(sprite) == FMT_RGBA32)
		rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_tex_blit(&surface, squeezed_x(x), y, &(rdpq_blitparms_t){ .scale_x = scale * squeeze(), .scale_y = scale });
}

static void text_centered(struct n64_font *font, int center, int y, unsigned long color, const char *text)
{
	menu_text(font, center - n64_text_width(font, text) / 2, y, color, text);
}

static void text_right(struct n64_font *font, int right, int y, unsigned long color, const char *text)
{
	menu_text(font, right - n64_text_width(font, text), y, color, text);
}

/* a line of text with the controller's buttons in it (N64_ICON_*,
n64_icons.c), its words scale times the font's width, its buttons h
lines high, centred on the capitals (ROW_BUTTON in a row, HINT_BUTTON in a
note, a hint or a help line). Its width; with draw, drawn from x, its
baseline at y. (Only on the menu's pages: compiled for size) */
#define ROW_BUTTON(font) (n64_font_cap_height(font) + 2)
#define HINT_BUTTON(font) (n64_font_cap_height(font) + 4)

static __attribute__((cold)) float line(struct n64_font *font, float x, int y, unsigned long color, const char *text,
	float scale, int h, int draw)
{
	char part[64];
	float from = x;
	int top = y - (n64_font_cap_height(font) + h) / 2, n;

	while (*text)
	{
		if (N64_IS_ICON(*text))
		{
			x += n64_icon_draw(font, (unsigned char)*text++, squeezed_x(x), top, h, 1.f, squeeze(), 1.f, draw) /
				squeeze();
			continue;
		}
		for (n = 0; text[n] && !N64_IS_ICON(text[n]) && n < (int)sizeof(part) - 1; n++)
			part[n] = text[n];
		part[n] = 0;
		text += n;
		if (draw && scale == 1.f && squeeze() == 1.f)
			menu_text(font, (int)floorf(x + 0.5f), y, color, part);
		else if (draw)
			n64_text_draw_scaled(font, squeezed_x(x), y, color, part, scale * squeeze());
		x += n64_text_width(font, part) * scale;
	}
	return x - from;
}

/* the line from x, ending at x or centred on it (align: 0, 1, 2), its words
narrower where it would be wider than maximum (its buttons keep their
size) */
static __attribute__((cold)) void line_fit(struct n64_font *font, float x, int y, int align, unsigned long color,
	const char *text, float maximum, int h)
{
	float buttons = line(font, 0.f, y, color, text, 0.f, h, 0), words = line(font, 0.f, y, color, text, 1.f, h, 0) - buttons;
	float scale = buttons + words > maximum && words > 0.f ? fmaxf(0.f, maximum - buttons) / words : 1.f;

	/* (from a whole pixel: the font's own width draws its letters there) */
	if (align)
		x -= (buttons + words * scale) * (align == 1 ? 1.f : 0.5f);
	line(font, floorf(x + 0.5f), y, color, text, scale, h, 1);
}

/* the chosen item's text, pulsing */
static unsigned long pulsing(void)
{
	int pulse = (int)(200 + 55 * sinf(menu.frame * 0.1f));

	return ((unsigned long)pulse << 24) | (TEXT_BRIGHT & 0xFFFFFF);
}

/* a page's darkened backdrop (the scene still seen through it, but no text
on the ring's bright side), its title (and a note on the right) over a
rule */
static void page(const char *title, const char *note)
{
	panel(0, 0, SCREEN_W, SCREEN_H, 0x90000818);
	menu_text(menu.large, SAFE_LEFT + 8, 60, TEXT_BRIGHT, title);
	if (note)
		text_right(menu.small, SAFE_RIGHT - 8, 60, TEXT_COLOR, note);
	panel(SAFE_LEFT, 68, SAFE_RIGHT, 68 + LINE, 0xC08CC0FF);
}

/* a group of things on a page: a dark panel in a frame */
static void box(int x0, int y0, int x1, int y1)
{
	panel(x0, y0, x1, y1, 0xC0081830);
	frame_line(x0, y0, x1, y1, 0x906080A0);
}

/* the page's buttons along its foot, on a band under a rule: groups three
or more spaces apart, each "KEY  WHAT IT DOES" (two spaces between), the
key bright and what it does dimmer; a group without two spaces in it is a
warning, in orange. The keys are drawn as the controller's buttons
(n64_icon_names; LEFT and RIGHT: the D-pad's) */
#define TEXT_WARNING 0xFFFFA040u
#define HINT_Y 454

/* the band the page's foot line sits on */
static void foot_band(void)
{
	panel(0, HINT_Y - 22, SCREEN_W, HINT_Y + 12, 0x90000818);
	panel(SAFE_LEFT, HINT_Y - 22, SAFE_RIGHT, HINT_Y - 22 + LINE, 0x608CC0FF);
}

static void hints(const char *text)
{
	char groups[6][64];
	const char *split[6];
	int count = 0;
	float width = 0.f, x;

	while (*text && count < 6)
	{
		const char *end = strstr(text, "   ");
		int length = end ? (int)(end - text) : (int)strlen(text);

		if (length >= (int)sizeof(groups[0]))
			length = (int)sizeof(groups[0]) - 1;
		memcpy(groups[count], text, length);
		groups[count][length] = 0;
		text += length;
		while (*text == ' ')
			text++;
		if (groups[count][0])
			count++;
	}
	for (int i = 0; i < count; i++)
	{
		char *pair = strstr(groups[i], "  ");

		split[i] = NULL;
		if (pair)
		{
			char key[64];

			*pair = 0;
			split[i] = pair + 2;
			while (*split[i] == ' ')
				split[i]++;
			/* (the key as buttons; split points past it, in the same group) */
			n64_icon_names(!strcmp(groups[i], "LEFT") ? N64_TEXT_DPAD_LEFT : !strcmp(groups[i], "RIGHT") ?
				N64_TEXT_DPAD_RIGHT : groups[i], key, (int)(split[i] - groups[i]));
			strcpy(groups[i], key);
		}
		width += line(menu.small, 0.f, HINT_Y, 0, groups[i], 1.f, HINT_BUTTON(menu.small), 0) +
			(split[i] ? 8 + n64_text_width(menu.small, split[i]) : 0) + (i ? 30 : 0);
	}
	foot_band();
	x = floorf((SCREEN_W - width) * 0.5f);
	for (int i = 0; i < count; i++)
	{
		x += line(menu.small, x, HINT_Y, split[i] ? TEXT_BRIGHT : TEXT_WARNING, groups[i], 1.f, HINT_BUTTON(menu.small),
			1);
		if (split[i] && squeeze() == 1.f)
			menu_text(menu.small, (int)x + 8, HINT_Y, TEXT_COLOR, split[i]);
		else if (split[i])
			n64_text_draw_scaled(menu.small, squeezed_x(x + 8.f), HINT_Y, TEXT_COLOR, split[i], squeeze());
		if (split[i])
			x += 8 + n64_text_width(menu.small, split[i]);
		x += 30;
	}
}

/* ---------- input: any controller, with the stick's repeats */

struct pad
{
	joypad_buttons_t pressed;
	int up, down, left, right; /* this frame, from the d-pad or the stick */
	int stick_held, stick_timer;
};

static struct pad pads[4];

/* testing (port.json flag "debug_menu=<script>"): a press every 20 frames,
one character each: u d l r (d-pad), a b z s (A, B, Z, START) on port 1,
upper case on port 2, '.' none */
static char script[64];
static int script_position = -1;

static void scripted_press(void)
{
	char c;
	struct pad *pad;

	if (script_position < 0)
		script_position = n64_debug_text("debug_menu", script, sizeof(script)) ? 0 : (int)sizeof(script);
	if (script_position >= (int)sizeof(script) || !script[script_position] || (int)menu.frame % 20)
		return;
	c = script[script_position++];
	pad = &pads[c >= 'A' && c <= 'Z' ? 1 : 0];
	switch (c | 0x20)
	{
	case 'u': pad->up = 1; break;
	case 'd': pad->down = 1; break;
	case 'l': pad->left = 1; break;
	case 'r': pad->right = 1; break;
	case 'a': pad->pressed.a = 1; break;
	case 'b': pad->pressed.b = 1; break;
	case 'z': pad->pressed.z = 1; break;
	case 's': pad->pressed.start = 1; break;
	}
}

static void read_pads(void)
{
	joypad_poll();
	/* (every Rumble Pak still in the menu, but for a buzz asked for) */
	n64_input_rumble_menu_frame();
	for (int p = 0; p < 4; p++)
	{
		struct pad *pad = &pads[p];
		joypad_inputs_t inputs = joypad_get_inputs(p);
		int direction = 0;

		pad->pressed = joypad_get_buttons_pressed(p);
		pad->up = pad->pressed.d_up;
		pad->down = pad->pressed.d_down;
		pad->left = pad->pressed.d_left;
		pad->right = pad->pressed.d_right;
		if (inputs.stick_y > 50)
			direction = 1;
		else if (inputs.stick_y < -50)
			direction = 2;
		else if (inputs.stick_x < -50)
			direction = 3;
		else if (inputs.stick_x > 50)
			direction = 4;
		if (!direction)
		{
			pad->stick_held = 0;
			continue;
		}
		/* a step when pushed, then every 8 frames after 20 */
		if (direction != pad->stick_held)
		{
			pad->stick_held = direction;
			pad->stick_timer = 20;
		}
		else if (--pad->stick_timer > 0)
			continue;
		else
			pad->stick_timer = 8;
		pad->up |= direction == 1;
		pad->down |= direction == 2;
		pad->left |= direction == 3;
		pad->right |= direction == 4;
	}
	scripted_press();
}

/* ---------- the screens */

enum { SCREEN_RESULTS, SCREEN_TITLE, SCREEN_SETUP, SCREEN_SETTINGS, SCREEN_CONTROLS, SCREEN_CONTENT, SCREEN_TEAMS,
	SCREEN_ONLINE, SCREEN_LAYOUT };
enum { ROW_GAME_TYPE, ROW_MAP, ROW_SCORE, ROW_BOTS, ROW_OPTIONS, ROW_START, ROW_COUNT };
enum { CONTENT_WEAPONS, CONTENT_VEHICLES, CONTENT_SHIELDS,
	CONTENT_FEEDBACK, CONTENT_BIG_HEAD, CONTENT_PAINTBALL, CONTENT_BACK, CONTENT_COUNT };
static const char *const weapon_sets[] = {"MAP DEFAULT", "PISTOL + AR",
#ifdef HALO_N64_PC_EXPANSION
	"FUEL ROD + PISTOL", "FLAME + PISTOL", "PC PICKUPS",
#endif
};
#define WEAPON_SET_COUNT ((int)(sizeof(weapon_sets) / sizeof(weapon_sets[0])))
static const char *const vehicle_sets[N64_VEHICLES_COUNT] = {"MAP DEFAULT", "ROCKET HOGS", "ALL MAP", "ALL + ROCKET", "NONE"};
static const char *const vehicle_help[N64_VEHICLES_COUNT] = {"ORIGINAL GAME TYPE VEHICLES", "ROCKET WARTHOG AT ORIGINAL WARTHOG SPAWNS", "ALL VEHICLES AT THEIR AUTHORED MAP SPAWNS", "ALL MAP VEHICLES; ROCKET WARTHOG REPLACEMENTS", "NO VEHICLES IN MULTIPLAYER GAMES"};
/* the VEHICLES row's choices on this cartridge, in order */
static const int vehicle_choices[] = {N64_VEHICLES_MAP_DEFAULT,
#ifdef HALO_N64_PC_EXPANSION
	N64_VEHICLES_ROCKET_HOGS, N64_VEHICLES_ALL_MAP, N64_VEHICLES_ALL_ROCKET,
#endif
	N64_VEHICLES_NONE};
#define VEHICLE_CHOICE_COUNT ((int)(sizeof(vehicle_choices) / sizeof(vehicle_choices[0])))

/* a vehicle set's place among this cartridge's choices (0 if it isn't one) */
static int vehicle_choice(int set)
{
	for (int i = 0; i < VEHICLE_CHOICE_COUNT; i++)
	{
		if (vehicle_choices[i] == set)
			return i;
	}
	return 0;
}
/* bots (port/n64/game/n64_bots.c): at most this many, and no more than
the game's sixteen players leave beside the players (each biped costs ~2.7
ms of a tick: many will be slow). Eight are EXPERIMENTAL (measured slow),
from BURNING_BOTS the menu warns that the console will burn */
#define MAXIMUM_BOTS 15
#define GAME_PLAYERS 16
#define EXPERIMENTAL_BOTS 8
#define BURNING_BOTS 9
#ifdef HALO_N64_CAMPAIGN
/* (the campaign cartridge: CAMPAIGN where MULTIPLAYER is, no FIREFIGHT) */
enum { TITLE_MULTIPLAYER, TITLE_CONTROLS, TITLE_SETTINGS, TITLE_COUNT, TITLE_FIREFIGHT = -1 };
#define CAMPAIGN_CARTRIDGE 1
#define ONLINE_CARTRIDGE 0
#elif defined(HALO_N64_ONLINE)
/* (the online cartridge: ONLINE where MULTIPLAYER is, no FIREFIGHT:
port/n64/docs/online) */
enum { TITLE_MULTIPLAYER, TITLE_CONTROLS, TITLE_SETTINGS, TITLE_COUNT, TITLE_FIREFIGHT = -1 };
#define CAMPAIGN_CARTRIDGE 0
#define ONLINE_CARTRIDGE 1
#else
enum { TITLE_MULTIPLAYER, TITLE_FIREFIGHT, TITLE_CONTROLS, TITLE_SETTINGS, TITLE_COUNT };
#define CAMPAIGN_CARTRIDGE 0
#define ONLINE_CARTRIDGE 0
#endif
/* a game played at a difficulty, not to a score: Firefight, a campaign */
#define DIFFICULTY_GAME(c) ((c)->firefight || (c)->campaign)
/* the buzz a controller gives when its rumble is turned on (frames) */
#define RUMBLE_PULSE_FRAMES 12
static const char *const difficulties[4] = {"EASY", "NORMAL", "HEROIC", "LEGENDARY"};
enum { SETTING_CHUNKY, SETTING_HUD, SETTING_VIDEO, SETTING_HUD_STYLE, SETTING_ZOOM_SHADE, SETTING_MARKERS, SETTING_FIELD_OF_VIEW,
	SETTING_WIDESCREEN, SETTING_ANIMATIONS, SETTING_PARTICLES, SETTING_PROJECTILES, SETTING_SHIELD_FLARE, SETTING_DECALS, SETTING_VIEW_MODEL,
	SETTING_ARMS, SETTING_TERRAIN, SETTING_STANDINS, SETTING_ANTIALIAS, SETTING_DEDITHER, SETTING_HUD_INSET,
	SETTING_COUNTER, SETTING_SOUND_QUALITY, SETTING_BACK, SETTING_COUNT };
/* (the speed measure's answer kept in the record: none yet, fast, slow) */
enum { SOUND_MEASURE_NONE, SOUND_MEASURE_FAST, SOUND_MEASURE_SLOW };

/* the Settings rows shown: HUD RESOLUTION is not on the campaign cartridge
(its level leaves no room for a 640x240 HUD after the menu: the row would do
nothing); ZOOM SHADE only with HUD STYLE 64 (it is that style's). setting_place
counts the rows hidden here: change both */
static int setting_shown(int s)
{
	return (!CAMPAIGN_CARTRIDGE || s != SETTING_HUD) && (s != SETTING_ZOOM_SHADE || menu.hud_style);
}

/* a row's place in the list (the rows shown before it: those before it, but
for the hidden ones of setting_shown) */
static int setting_place(int s)
{
	return s - (CAMPAIGN_CARTRIDGE && s > SETTING_HUD) - (s > SETTING_ZOOM_SHADE && !menu.hud_style);
}
#define SETTING_SHOWN(s) setting_shown(s)
#define SETTINGS_SHOWN setting_place(SETTING_COUNT)
#define SETTING_PLACE(s) setting_place(s)

/* ZOOM SHADE's values, in the order the row steps through them, and their
names (n64.h's N64_ZOOM_SHADE_*) */
static const int zoom_shades[] = {N64_ZOOM_SHADE_AUTO, N64_ZOOM_SHADE_DITHER, N64_ZOOM_SHADE_BLEND};
#define ZOOM_SHADE_COUNT ((int)(sizeof(zoom_shades) / sizeof(zoom_shades[0])))
static const char *const zoom_shade_names[3] = {"AUTO", "DITHER", "BLEND"};

/* the next or previous value of zoom_shades (from one not in it: AUTO) */
static int zoom_shade_step(int shade, int step)
{
	int i = 0;

	while (i < ZOOM_SHADE_COUNT && zoom_shades[i] != shade)
		i++;
	if (i == ZOOM_SHADE_COUNT)
		return zoom_shades[0];
	return zoom_shades[(i + step + ZOOM_SHADE_COUNT) % ZOOM_SHADE_COUNT];
}
#define FOV_DEFAULT 70
#define FOV_MINIMUM 60
#define FOV_MAXIMUM 110
#define FOV_STEP 5

/* the 3D's resolutions from the lowest (menu.chunky's values) */
#define RESOLUTION_HIGH 3
#define RESOLUTION_ULTRA 4
#define RESOLUTION_COUNT 5
static const int resolution_order[RESOLUTION_COUNT] = {2, 1, 0, RESOLUTION_HIGH, RESOLUTION_ULTRA};

static int resolution_step(int chunky, int step)
{
	int i = 0;

	while (i < RESOLUTION_COUNT - 1 && resolution_order[i] != chunky)
		i++;
	return resolution_order[(i + step + RESOLUTION_COUNT) % RESOLUTION_COUNT];
}
static const char *const terrain_details[4] = {"FULL", "HIGH", "MEDIUM", "LOW"};
static const char *const projectile_values[4] = {"OFF", "LIGHT", "HEAVY", "FULL"};
static const char *const shield_flare_values[3] = {"OFF", "SIMPLE", "STANDARD"};

static int terrain_step(int value, int step)
{
	return (value + step + 4) % 4;
}
#define HUD_INSET_STEP 4
#define HUD_INSET_MAXIMUM 20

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

static unsigned char saved_checksum(const unsigned char *bytes)
{
	unsigned sum = 0x5A;

	for (int i = 0; i < SAVED_BYTES - 1; i++)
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
	ANTI-ALIASING on, DEDITHER on, HUD RESOLUTION STANDARD, HUD STYLE 64,
	bit 4; OBSTACLE STAND-INS off, bit 5, so that a record from before the
	row reads on; ZOOM SHADE in bits 6 and 7, N64_ZOOM_SHADE_*: 0, AUTO, in
	the records kept before it) */
	bytes[15] = (unsigned char)((menu.no_decals != 0) | (menu.antialias != 0) << 1 | (menu.dedither != 0) << 2 |
		(menu.hud_standard != 0) << 3 | (menu.hud_style != 0) << 4 | (menu.no_standins != 0) << 5 |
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
	bytes[SAVED_BYTES - 1] = saved_checksum(bytes);
}

/* the record's settings taken, each checked (out of range: its default) */
static __attribute__((cold)) int settings_unpack(const unsigned char *bytes)
{
	if (memcmp(bytes, "H64S", 4) || bytes[4] != SAVED_VERSION || bytes[SAVED_BYTES - 1] != saved_checksum(bytes))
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
	menu.no_decals = bytes[15] & 1;
	menu.antialias = (bytes[15] >> 1) & 1;
	menu.dedither = (bytes[15] >> 2) & 1;
	menu.hud_standard = (bytes[15] >> 3) & 1;
	menu.no_standins = (bytes[15] >> 5) & 1;
	menu.hud_style = (bytes[15] >> 4) & 1;
	/* (a value the row does not offer: AUTO) */
	menu.zoom_shade = zoom_shade_step((bytes[15] >> 6) & 3, 0);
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

static __attribute__((cold)) void settings_load(void)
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
}

static __attribute__((cold)) void settings_save(void)
{
	unsigned char now[SAVED_BYTES];

	if (!saved_present)
		return;
	settings_pack(now);
	if (!memcmp(now, saved, SAVED_BYTES))
		return;
	eeprom_write_bytes(now, 0, SAVED_BYTES);
	memcpy(saved, now, SAVED_BYTES);
}

/* SOUND QUALITY's rate at start-up (n64_main.c, before the sound is made):
the record read now, not as the menu first runs; 11,025 Hz for CRUNCHY,
and for AUTO where the last session's measure found the system slow */
static int sound_crunchy(int quality)
{
	return quality == N64_SOUND_QUALITY_CRUNCHY ||
		(quality == N64_SOUND_QUALITY_AUTO && menu.sound_measure == SOUND_MEASURE_SLOW);
}

__attribute__((cold)) int n64_menu_sound_crunchy(void)
{
	settings_load();
	return sound_crunchy(menu.sound_quality);
}

void n64_controls_save(void)
{
	settings_save();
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

/* a choice in a list: brighter, framed and pulsing when chosen (y its
baseline) */
static void list_item(int center, int y, int width, int selected, const char *text)
{
	if (selected)
		chosen(center - width / 2, y - 22, center + width / 2, y + 10);
	text_centered(menu.large, center, y, selected ? pulsing() : TEXT_COLOR, text);
}

/* a setting: its name on the left, its value on the right (between arrows
when chosen) */
static void setting_row(int x0, int x1, int y, int selected, struct n64_font *font, const char *label,
	const char *value)
{
	char arrows[96];

	if (selected)
	{
		chosen(x0, y - 22, x1, y + 10);
		snprintf(arrows, sizeof(arrows), "<  %s  >", value);
		value = arrows;
	}
	menu_text(font, x0 + 14, y, selected ? TEXT_BRIGHT : TEXT_COLOR, label);
	text_right(font, x1 - 14, y, selected ? pulsing() : TEXT_COLOR, value);
}

#ifdef HALO_N64_ONLINE
/* ---------- the player's name in online games: the Link plays under it
(n64_link_set_name). Kept in a record of its own in the EEPROM, after the
settings' ("H64N", the name, a checksum); typed on the ONLINE screen's
keyboard (R) */

#define NAME_RECORD 48
#define NAME_RECORD_BYTES 16
#define NAME_LENGTH 11
/* the keyboard: its rows of keys (the menu's fonts have the capitals) */
#define KEY_ROWS 3
#define KEY_COLUMNS 13

static const char keys[KEY_ROWS][KEY_COLUMNS + 1] = {"ABCDEFGHIJKLM", "NOPQRSTUVWXYZ", "0123456789-._"};

static struct
{
	char name[NAME_LENGTH + 1];
	int read;
	/* the keyboard: open, its text, the key chosen */
	int open;
	char text[NAME_LENGTH + 1];
	int row, column;
} naming;

static int name_character(char c)
{
	return (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '-' || c == '.' || c == '_' || c == ' ';
}

static unsigned char name_checksum(const unsigned char *bytes)
{
	unsigned sum = 0xA5;

	for (int i = 0; i < NAME_RECORD_BYTES - 1; i++)
		sum = sum * 31 + bytes[i];
	return (unsigned char)(sum ^ (sum >> 8));
}

static void name_load(void)
{
	unsigned char record[NAME_RECORD_BYTES];

	if (naming.read)
		return;
	naming.read = 1;
	if (eeprom_present() == EEPROM_NONE)
		return;
	eeprom_read_bytes(record, NAME_RECORD, NAME_RECORD_BYTES);
	if (memcmp(record, "H64N", 4) || record[NAME_RECORD_BYTES - 1] != name_checksum(record))
		return;
	for (int i = 0; i < NAME_LENGTH && record[4 + i] && name_character((char)record[4 + i]); i++)
		naming.name[i] = (char)record[4 + i];
	debugf("n64: online: the player's name is \"%s\"\n", naming.name);
}

static void name_save(void)
{
	unsigned char record[NAME_RECORD_BYTES];

	if (eeprom_present() == EEPROM_NONE)
		return;
	memset(record, 0, sizeof(record));
	memcpy(record, "H64N", 4);
	memcpy(record + 4, naming.name, strlen(naming.name));
	record[NAME_RECORD_BYTES - 1] = name_checksum(record);
	eeprom_write_bytes(record, NAME_RECORD, NAME_RECORD_BYTES);
}

/* the keyboard's buttons: A types the key, B takes the last letter back
(or, with none, closes the keyboard unchanged), Z types a space, START
keeps the name */
static void name_input(const struct pad *pad)
{
	int length = (int)strlen(naming.text);

	if (pad->up)
		naming.row = (naming.row + KEY_ROWS - 1) % KEY_ROWS;
	if (pad->down)
		naming.row = (naming.row + 1) % KEY_ROWS;
	if (pad->left)
		naming.column = (naming.column + KEY_COLUMNS - 1) % KEY_COLUMNS;
	if (pad->right)
		naming.column = (naming.column + 1) % KEY_COLUMNS;
	if (pad->pressed.a && length < NAME_LENGTH)
	{
		naming.text[length] = keys[naming.row][naming.column];
		naming.text[length + 1] = 0;
	}
	if (pad->pressed.z && length > 0 && length < NAME_LENGTH)
	{
		naming.text[length] = ' ';
		naming.text[length + 1] = 0;
	}
	if (pad->pressed.b)
	{
		if (length > 0)
			naming.text[length - 1] = 0;
		else
			naming.open = 0;
	}
	if (pad->pressed.start)
	{
		/* (no spaces at the end) */
		while (length > 0 && naming.text[length - 1] == ' ')
			naming.text[--length] = 0;
		memcpy(naming.name, naming.text, sizeof(naming.name));
		name_save();
		n64_link_set_name(naming.name);
		naming.open = 0;
		debugf("n64: online: the player's name is now \"%s\"\n", naming.name);
	}
}

static void draw_naming(void)
{
	char shown[NAME_LENGTH + 2];
	int x0 = SCREEN_W / 2 - KEY_COLUMNS * 36 / 2;

	page("YOUR NAME", "FOR ONLINE GAMES");
	snprintf(shown, sizeof(shown), "%s%s", naming.text,
		(int)strlen(naming.text) < NAME_LENGTH && (int)menu.frame % 40 < 24 ? "_" : "");
	text_centered(menu.large, SCREEN_W / 2, 150, TEXT_BRIGHT, naming.text[0] || (int)menu.frame % 40 < 24 ? shown : " ");
	for (int row = 0; row < KEY_ROWS; row++)
	{
		for (int column = 0; column < KEY_COLUMNS; column++)
		{
			char key[2] = {keys[row][column], 0};
			int selected = row == naming.row && column == naming.column;

			text_centered(menu.large, x0 + column * 36 + 18, 230 + row * 44, selected ? pulsing() : TEXT_COLOR, key);
		}
	}
	text_centered(menu.small, SCREEN_W / 2, 400, TEXT_DIM, "THE NAME OTHER PLAYERS SEE, FROM THE NEXT GAME YOU JOIN");
	hints("A  TYPE     B  DELETE     Z  SPACE     START  DONE");
}

/* the ONLINE screen: the cable's state (n64_link.c), the Link's game list,
the one chosen joined */
#define ONLINE_ROWS 8

/* text no wider than width, cut with "..." where it is (into out) */
static const char *fit_text(struct n64_font *font, const char *text, int width, char *out, int size)
{
	snprintf(out, size, "%s", text);
	for (int keep = (int)strlen(out) - 1; keep > 0 && n64_text_width(font, out) > width; keep--)
		snprintf(out, size, "%.*s...", keep, text);
	return out;
}

static void draw_online(int chosen)
{
	const struct n64_link_game *games;
	int count = n64_link_games(&games);
	const char *status = n64_link_status();

	{
		char note[40];

		snprintf(note, sizeof(note), "PLAYING AS %s", naming.name[0] ? naming.name : "(THE LINK'S NAME)");
		page("ONLINE", n64_link_state() == N64_LINK_CONNECTED ? note : "");
	}
	if (n64_link_state() == N64_LINK_NO_CART)
	{
		text_centered(menu.large, SCREEN_W / 2, 180, TEXT_BRIGHT, "NO USB PORT FOUND");
		text_centered(menu.small, SCREEN_W / 2, 220, TEXT_COLOR, "HALO 64 ONLINE NEEDS A FLASHCART WITH A USB PORT");
		text_centered(menu.small, SCREEN_W / 2, 244, TEXT_COLOR, "(64DRIVE, EVERDRIVE X7 OR V3, SUMMERCART64)");
		text_centered(menu.small, SCREEN_W / 2, 268, TEXT_COLOR, "WIRED TO A COMPUTER RUNNING HALO 64 LINK,");
		text_centered(menu.small, SCREEN_W / 2, 292, TEXT_COLOR, "OR AN EMULATOR WITH ITS USB PORT ON");
	}
	else if (n64_link_state() == N64_LINK_WAITING)
	{
		text_centered(menu.large, SCREEN_W / 2, 200, TEXT_BRIGHT, "START HALO 64 LINK");
		text_centered(menu.small, SCREEN_W / 2, 240, TEXT_COLOR, "ON THE COMPUTER YOUR CARTRIDGE'S USB PORT IS WIRED TO");
		text_centered(menu.small, SCREEN_W / 2, 270, (int)menu.frame % 60 < 40 ? TEXT_DIM : 0x605880B0u,
			"WAITING FOR THE LINK...");
		if (status[0])
			text_centered(menu.small, SCREEN_W / 2, 320, TEXT_DIM, status);
	}
	else if (n64_online_scores()->valid && !n64_online_scores()->in_game)
	{
		/* a game's lobby, joined: its players until the game begins */
		const struct n64_online_scores *s = n64_online_scores();
		char line[64];

		page("LOBBY", s->game);
		snprintf(line, sizeof(line), "%s   %s   %d PLAYERS", s->map, s->game_type, s->total);
		text_centered(menu.small, SCREEN_W / 2, 92, TEXT_COLOR, line);
		for (int i = 0; i < s->count && i < 12; i++)
		{
			int x = i < 6 ? 120 : 360, y = 132 + (i % 6) * 36;
			unsigned long color = s->rows[i].human ? TEXT_BRIGHT : TEXT_COLOR;

			if (s->teams && s->rows[i].team >= 0)
				snprintf(line, sizeof(line), "%s  (%s)", s->rows[i].name, s->rows[i].team ? "BLUE" : "RED");
			else
				snprintf(line, sizeof(line), "%s", s->rows[i].name);
			menu_text(menu.small, x, y, color, line);
		}
		text_centered(menu.small, SCREEN_W / 2, 380, (int)menu.frame % 60 < 40 ? TEXT_DIM : 0x605880B0u,
			"WAITING FOR THE GAME TO BEGIN");
		if (status[0])
			text_centered(menu.small, SCREEN_W / 2, 412, TEXT_DIM, status);
		hints("B  LEAVE");
		return;
	}
	else if (!count)
	{
		text_centered(menu.large, SCREEN_W / 2, 200, TEXT_BRIGHT, "NO GAMES");
		line_fit(menu.small, SCREEN_W / 2, 240, 2, TEXT_COLOR, N64_TEXT_Z " LOOK AGAIN", SCREEN_W, HINT_BUTTON(menu.small));
		if (status[0])
			text_centered(menu.small, SCREEN_W / 2, 320, TEXT_DIM, status);
	}
	else
	{
		int first = chosen >= ONLINE_ROWS ? chosen - ONLINE_ROWS + 1 : 0;

		for (int i = first; i < count && i < first + ONLINE_ROWS; i++)
		{
			const char *kind = n64_link_game_kind_label(games[i].kind);
			char value[80], shown[40], drawn[96];
			int room;

			/* (whose game it is first: ChupathingyCE's, OpenCE's or the
			local network's, as the Link tells; the name cut to the room
			the value leaves it) */
			snprintf(value, sizeof(value), "%s%s%s  %s  %d/%d", kind, kind[0] ? "  " : "", games[i].map,
				games[i].game_type, games[i].players, games[i].most);
			snprintf(drawn, sizeof(drawn), i == chosen ? "<  %s  >" : "%s", value);
			room = (592 - 14) - (48 + 14) - n64_text_width(menu.small, drawn) - 16;
			setting_row(48, 592, 104 + (i - first) * 36, i == chosen, menu.small,
				fit_text(menu.small, games[i].name, room, shown, sizeof(shown)), value);
		}
		if (status[0])
			text_centered(menu.small, SCREEN_W / 2, 412, TEXT_DIM, status);
	}
	hints(n64_link_state() == N64_LINK_CONNECTED ? "A  JOIN     Z  LOOK AGAIN     R  YOUR NAME     B  BACK" : "B  BACK");
}
#endif

static void draw_title(int item)
{
#ifdef HALO_N64_CAMPAIGN
	static const char *items[TITLE_COUNT] = {"CAMPAIGN", "CONTROLS", "SETTINGS"};
#elif defined(HALO_N64_ONLINE)
	static const char *items[TITLE_COUNT] = {"ONLINE", "CONTROLS", "SETTINGS"};
#else
	static const char *items[TITLE_COUNT] = {"MULTIPLAYER", "FIREFIGHT", "CONTROLS", "SETTINGS"};
#endif

	/* Halo's logo (with its drawing's lines) across the top, centred */
	if (menu.logo)
		blit(menu.logo, (SCREEN_W - menu.logo->width) / 2, 30, 1.f);
	for (int i = 0; i < TITLE_COUNT; i++)
		list_item(SCREEN_W / 2, 306 + i * 36, 280, i == item, items[i]);
	text_centered(menu.small, SCREEN_W / 2, 450, TEXT_DIM,
		CAMPAIGN_CARTRIDGE ? "THE SECOND MISSION" :
#ifdef HALO_N64_PC_EXPANSION
		"PC EXPANSION   -   EXPERIMENTAL BUILD"
#elif defined(HALO_N64_CUSTOM_MAPS)
		"CUSTOM EDITION MAPS   -   UP TO 4 PLAYERS"
#elif defined(HALO_N64_ONLINE)
		"ONLINE   -   WITH HALO 64 LINK ON YOUR COMPUTER"
#else
		"SPLIT SCREEN   -   UP TO 4 PLAYERS"
#endif
	);
#ifdef HALO64_VERSION
	/* (the release this program is from: tools/n64/version.py) */
	text_right(menu.small, SAFE_RIGHT, 450, TEXT_DIM, "V" HALO64_VERSION);
#endif
}

/* what each scheme is, in a line (the CONTROLS page's help, CONTROL
STYLE's), the N64 controller's buttons drawn (a GameCube controller's
named) */
static const char *const scheme_help[N64_SCHEME_GAMECUBE + 1] = {
	N64_TEXT_STICK " LOOKS, " N64_TEXT_C_BUTTONS " MOVE",
	"STANDARD, BUT " N64_TEXT_R " JUMPS AND " N64_TEXT_A " THROWS GRENADES",
	N64_TEXT_STICK " WALKS AND TURNS, " N64_TEXT_C_LEFT_RIGHT " STRAFE",
	N64_TEXT_STICK " WALKS AND STRAFES, " N64_TEXT_C_BUTTONS " LOOK",
	N64_TEXT_R " AIMS; " N64_TEXT_C_UP_DOWN " ZOOM; " N64_TEXT_DPAD_LEFT " THROWS GRENADES",
	N64_TEXT_STICK " LOOKS, " N64_TEXT_DPAD " MOVES",
	"2 CONTROLLERS: THE LEFT " N64_TEXT_STICK " MOVES, THE RIGHT ONE LOOKS",
	"2 CONTROLLERS: THE RIGHT " N64_TEXT_STICK " MOVES, THE LEFT ONE LOOKS",
	"2 CONTROLLERS: LEFT " N64_TEXT_STICK " WALKS AND TURNS, RIGHT STRAFES AND LOOKS",
	"2 CONTROLLERS: RIGHT " N64_TEXT_STICK " WALKS AND TURNS, LEFT STRAFES AND LOOKS",
	"THE MAIN STICK MOVES, THE C-STICK LOOKS, AS ON THE XBOX",
};

/* a port's scheme in a line */
static const char *scheme_line(int port)
{
	return scheme_help[n64_controls_scheme(port)];
}

/* text at most width wide, condensed across to fit: from x, centred on
center, or ending at right */
static void text_fit(struct n64_font *font, int x, int y, unsigned long color, const char *text, int width)
{
	int full = n64_text_width(font, text);

	if (full <= width || full <= 0)
		menu_text(font, x, y, color, text);
	else
		n64_text_draw_scaled(font, squeezed_x(x), y, color, text, (float)width / full * squeeze());
}

static void text_centered_fit(struct n64_font *font, int center, int y, unsigned long color, const char *text, int width)
{
	int full = n64_text_width(font, text);

	text_fit(font, center - (full < width ? full : width) / 2, y, color, text, width);
}

/* the controllers taken as two-controller players' second ones on the
CONTROLS and CONTROL STYLE pages (every controller a player's own but
those): owner[port] = the port of the player it belongs to, or -1 */
static void controls_owners(signed char pairs[4], int owner[4])
{
	n64_input_pairs(-1, pairs);
	for (int p = 0; p < 4; p++)
		owner[p] = -1;
	for (int p = 0; p < 4; p++)
		if (pairs[p] >= 0)
			owner[pairs[p]] = p;
}

/* the CONTROLS page: a panel for each controller (two by two), its own rows
chosen and changed with its own buttons; each row says what it is. A
controller that is a two-controller player's second one says so instead
(its player's panel chooses it, SECOND PAD). Z: CONTROL STYLE, the scheme
drawn. Values that name buttons show them (the N64 controller's; a
GameCube controller's named): FIRE BUTTON its button, LOOK the input that
looks before NORMAL or INVERTED; a look speed that does nothing in the
scheme (n64_look_speed_acts) a dim "-", kept as it is */
static void draw_controls(void)
{
	static const char *const labels[CONTROL_COUNT] = {
		"SCHEME", "CROUCH", "LOOK", "FIRE BUTTON", "STICK SPEED", "C BUTTON SPEED", "RUMBLE",
	};
	const struct n64_controls *chosen_controls = &n64_controls[menu.control_pad & 3];
	int chosen_dual = N64_SCHEME_IS_DUAL(n64_controls_scheme(menu.control_pad));
	int chosen_gamecube = n64_input_gamecube(menu.control_pad & 3);
	const char *help;
	char text[48], help_text[80];
	signed char pairs[4];
	int owner[4];

	controls_owners(pairs, owner);
	page("CONTROLS", NULL);
	line_fit(menu.small, SAFE_RIGHT - 8, 60, 1, TEXT_COLOR, N64_TEXT_Z " SEE LAYOUT   " N64_TEXT_B " BACK", SCREEN_W,
		HINT_BUTTON(menu.small));
	for (int p = 0; p < 4; p++)
	{
		const struct n64_controls *controls = &n64_controls[p];
		int x = SAFE_LEFT + (p & 1) * 292, y = 84 + (p >> 1) * 176, w = 284, h = 166, center = x + w / 2;
		int connected = joypad_is_connected(p), dual = N64_SCHEME_IS_DUAL(n64_controls_scheme(p));
		int gamecube = n64_input_gamecube(p);

		panel(x, y, x + w, y + h, connected ? 0xA0102040 : 0x60000000);
		frame_line(x, y, x + w, y + h, connected ? FRAME_COLOR : 0x806080A0);
		if (connected && owner[p] >= 0)
		{
			/* (a two-controller player's second controller) */
			snprintf(text, sizeof(text), "PLAYER %d", owner[p] + 1);
			text_centered(menu.large, center, y + 28, TEXT_COLOR, text);
			panel(x + 14, y + 38, x + w - 14, y + 38 + LINE, 0x608CC0FF);
			text_centered(menu.small, center, y + 80, TEXT_BRIGHT, "SECOND CONTROLLER");
			text_centered(menu.small, center, y + 102, TEXT_COLOR, p > owner[p] ? "RIGHT HAND" : "LEFT HAND");
			snprintf(help_text, sizeof(help_text), "SET ON PLAYER %d'S PANEL", owner[p] + 1);
			text_centered(menu.small, center, y + 136, TEXT_DIM, help_text);
			continue;
		}
		snprintf(text, sizeof(text), "PLAYER %d", p + 1);
		text_centered(menu.large, center, y + 28, connected ? TEXT_BRIGHT : TEXT_DIM, text);
		if (!connected)
		{
			text_centered(menu.small, center, y + 96, TEXT_DIM, "NO CONTROLLER");
			continue;
		}
		panel(x + 14, y + 38, x + w - 14, y + 38 + LINE, 0x808CC0FF);
		for (int row = 0; row < CONTROL_COUNT; row++)
		{
			/* (seven rows: 17 apart, the last one's frame inside the panel) */
			int row_y = y + 59 + row * 17, selected = menu.control_row[p] == row;
			const char *value = text, *label = labels[row];
			int label_width, fixed = 0, unused = 0;

			switch (row)
			{
			/* (a GameCube controller: its one scheme, fixed; D-PAD MOVE with
			the D-pad drawn) */
			case CONTROL_SCHEME:
				value = n64_icon_names(n64_scheme_name(n64_controls_scheme(p)), text, sizeof(text));
				fixed = gamecube;
				break;
			case CONTROL_CROUCH: value = controls->toggle_crouch ? "TOGGLE" : "HOLD"; break;
			case CONTROL_LOOK:
				value = n64_look_input_text(p);
				snprintf(text, sizeof(text), "%s%s%s", value, *value ? " " : "", controls->inverted ? "INVERTED" : "NORMAL");
				value = text;
				break;
			/* (fire on the grenade's button when swapped) */
			case CONTROL_FIRE:
				value = gamecube ? n64_fire_button_name(p) : n64_icon_names(n64_fire_button_name(p), text, sizeof(text));
				break;
			case CONTROL_STICK_SPEED:
				if (gamecube)
					label = "C-STICK SPEED";
				if (!n64_look_speed_acts(p, 0))
					value = "-", fixed = unused = 1;
				else
					snprintf(text, sizeof(text), "%d", 5 + controls->stick_speed);
				break;
			case CONTROL_C_SPEED:
				/* (two controllers: the C buttons do not look; the row
				chooses the second controller. A GameCube controller has no
				C buttons) */
				if (gamecube)
					value = "-", fixed = 1;
				else if (dual)
				{
					label = "SECOND PAD";
					n64_input_partner_text(p, pairs[p], text, sizeof(text));
				}
				else if (!n64_look_speed_acts(p, 1))
					value = "-", fixed = unused = 1;
				else
					snprintf(text, sizeof(text), "%d", 5 + controls->c_speed);
				break;
			default: value = controls->no_rumble ? "OFF" : "ON"; break;
			}
			label_width = n64_text_width(menu.small, label) + 12;
			if (selected)
			{
				char arrows[56];

				chosen(x + 6, row_y - 15, x + w - 6, row_y + 5);
				snprintf(arrows, sizeof(arrows), fixed ? "%s" : "<  %s  >", value);
				menu_text(menu.small, x + 14, row_y, TEXT_BRIGHT, label);
				line_fit(menu.small, x + w - 14, row_y, 1, unused ? TEXT_DIM : TEXT_BRIGHT, arrows, w - 28 - label_width,
					ROW_BUTTON(menu.small));
			}
			else
			{
				menu_text(menu.small, x + 14, row_y, TEXT_DIM, label);
				line_fit(menu.small, x + w - 14, row_y, 1, unused ? TEXT_DIM : TEXT_COLOR, value, w - 28 - label_width,
					ROW_BUTTON(menu.small));
			}
		}
	}
	/* what the last controller to move chose */
	switch (menu.control_row[menu.control_pad & 3])
	{
	case CONTROL_SCHEME:
		help = scheme_line(menu.control_pad);
		break;
	case CONTROL_CROUCH:
		help = chosen_dual ? (chosen_controls->toggle_crouch ? N64_TEXT_C_DOWN " OR " N64_TEXT_DPAD_DOWN
			" (EITHER PAD) CROUCHES OR STANDS" : "HOLD " N64_TEXT_C_DOWN " OR " N64_TEXT_DPAD_DOWN " (EITHER PAD) TO CROUCH") :
			chosen_gamecube ? (chosen_controls->toggle_crouch ? "D-PAD DOWN CROUCHES OR STANDS" :
			"HOLD D-PAD DOWN TO CROUCH") : chosen_controls->toggle_crouch ? N64_TEXT_DPAD_DOWN " CROUCHES OR STANDS" :
			"HOLD " N64_TEXT_DPAD_DOWN " TO CROUCH";
		break;
	case CONTROL_LOOK:
		/* (the input that looks: pushed up, or C up pressed) */
		if (chosen_gamecube)
			help = chosen_controls->inverted ? "PUSH UP TO LOOK DOWN" : "PUSH UP TO LOOK UP";
		else
		{
			const char *look = n64_look_input_text(menu.control_pad);

			snprintf(help_text, sizeof(help_text), (unsigned char)look[0] & N64_ICON_C ? "%s" N64_TEXT_C_UP " TO LOOK %s" :
				"PUSH %s UP TO LOOK %s", (unsigned char)look[0] & N64_ICON_C ? "PRESS " : look,
				chosen_controls->inverted ? "DOWN" : "UP");
			help = help_text;
		}
		break;
	case CONTROL_FIRE:
		snprintf(help_text, sizeof(help_text), "%s FIRES, %s THROWS GRENADES",
			n64_fire_button_name(menu.control_pad), n64_grenade_button_name(menu.control_pad));
		help = chosen_gamecube ? help_text : n64_icon_names(help_text, help_text, sizeof(help_text));
		break;
	case CONTROL_STICK_SPEED:
		/* (NORTH: the C buttons turn) */
		help = !n64_look_speed_acts(menu.control_pad, 0) ? N64_TEXT_STICK " DOES NOT TURN YOU IN THIS SCHEME" :
			chosen_dual ? "HOW FAST THE STICKS TURN YOU (1-10)" : chosen_gamecube ? "HOW FAST THE STICK TURNS YOU (1-10)" :
			"HOW FAST " N64_TEXT_STICK " TURNS YOU (1-10)";
		break;
	case CONTROL_C_SPEED:
		/* (the C buttons turn in NORTH; in GOLDENEYE and GOLDEN STYLE they
		look up and down; elsewhere they move or do the D-pad's) */
		help = chosen_gamecube ? "A GAMECUBE CONTROLLER HAS NO C BUTTONS" :
			chosen_dual ? "THE CONTROLLER IN YOUR OTHER HAND (AUTO: PORTS 1+3, 2+4)" :
			!n64_look_speed_acts(menu.control_pad, 1) ? N64_TEXT_C_BUTTONS " DO NOT TURN YOU IN THIS SCHEME" :
			n64_controls_scheme(menu.control_pad) == N64_SCHEME_NORTH ? "HOW FAST " N64_TEXT_C_BUTTONS " TURN YOU (1-10)" :
			"HOW FAST " N64_TEXT_C_UP_DOWN " LOOK UP AND DOWN (1-10)";
		break;
	default:
		/* (a GameCube controller's own motor: only with the 5 V a
		passthrough cable may not carry) */
		help = chosen_gamecube ? (chosen_controls->no_rumble ? "THE CONTROLLER STAYS STILL" :
			"IT SHAKES ONLY IF ITS CABLE CARRIES 5 V") :
			!n64_input_rumble_present(menu.control_pad & 3) ? "NO RUMBLE PAK IN THIS CONTROLLER" :
			chosen_controls->no_rumble ? "THE RUMBLE PAK STAYS STILL" : "THE RUMBLE PAK SHAKES WITH SHOTS, HITS AND BLASTS";
		break;
	}
	if (owner[menu.control_pad & 3] >= 0)
	{
		snprintf(help_text, sizeof(help_text), "PLAYER %d'S SECOND CONTROLLER", owner[menu.control_pad & 3] + 1);
		help = help_text;
	}
	snprintf(text, sizeof(text), "PLAYER %d:", (menu.control_pad & 3) + 1);
	{
		int label = n64_text_width(menu.small, text) + 8, room = SAFE_RIGHT - SAFE_LEFT - label;
		float full = line(menu.small, 0.f, HINT_Y, 0, help, 1.f, HINT_BUTTON(menu.small), 0);
		int x = (SCREEN_W - label - (int)fminf(full, room)) / 2;

		foot_band();
		menu_text(menu.small, x, HINT_Y, TEXT_BRIGHT, text);
		line_fit(menu.small, x + label, HINT_Y, 0, TEXT_COLOR, help, room, HINT_BUTTON(menu.small));
	}
}

/* ---------- the CONTROL STYLE page (Z on CONTROLS): a controller's scheme
drawn as GoldenEye's and Perfect Dark's control pages drew theirs -- the
N64 controller (two of them, one in each hand, for a two-controller scheme)
and what each of its buttons does; left and right step through the
schemes */

#define PAD_BODY 0xFF9A9CA6u
#define PAD_GONE 0xFF343846u
#define PAD_SHADOW 0xFF060C1Au
#define PAD_DARK 0xFF4E505Au

/* the flat colour the shapes after it are filled with (opaque: a shape's
triangles share edges) */
static void flat_color(unsigned long argb)
{
	rdpq_sync_pipe();
	rdpq_set_mode_standard();
	rdpq_mode_combiner(RDPQ_COMBINER_FLAT);
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_set_prim_color(RGBA32((argb >> 16) & 0xFF, (argb >> 8) & 0xFF, argb & 0xFF, argb >> 24));
}

/* a convex polygon (count x, y pairs about its own origin, in order),
scaled and placed at x, y */
static void fan(const float *points, int count, float x, float y, float scale)
{
	float first[2] = {squeezed_x(x + points[0] * scale), y + points[1] * scale};

	for (int i = 1; i + 1 < count; i++)
	{
		float b[2] = {squeezed_x(x + points[i * 2] * scale), y + points[i * 2 + 1] * scale};
		float c[2] = {squeezed_x(x + points[i * 2 + 2] * scale), y + points[i * 2 + 3] * scale};

		rdpq_triangle(&TRIFMT_FILL, first, b, c);
	}
}

/* a round button or a prong's end: twelve sides */
static void disc(float x, float y, float radius)
{
	static float unit[24];

	if (unit[0] == 0.f)
		for (int i = 0; i < 12; i++)
		{
			unit[i * 2] = cosf(i * (6.2831853f / 12.f));
			unit[i * 2 + 1] = sinf(i * (6.2831853f / 12.f));
		}
	fan(unit, 12, x, y, radius);
}

static void bar(float x, float y, float scale, float x0, float y0, float x1, float y1)
{
	float points[8] = {x0, y0, x1, y0, x1, y1, x0, y1};

	fan(points, 4, x, y, scale);
}

/* an N64 controller seen from above, its stick at x, y (scale 1: 200
across, 52 over the stick to 91 under it); a controller not there is a dark
shape */
static void draw_pad(float x, float y, float s, int present)
{
	static const float top[] = {-100, 4, -100, -14, -86, -40, -40, -48, 40, -48, 86, -40, 100, -14, 100, 4};
	static const float left[] = {-100, 0, -54, 0, -60, 58, -94, 58};
	static const float middle[] = {-22, 0, 22, 0, 17, 74, -17, 74};
	static const float right[] = {54, 0, 100, 0, 94, 58, 60, 58};

	for (int pass = 0; pass < 2; pass++)
	{
		/* (its shadow, down and to the right; then the shoulder buttons,
		behind it; then the controller) */
		float ox = pass ? x : x + 3.f * s, oy = pass ? y : y + 4.f * s;

		if (pass && present)
		{
			flat_color(PAD_DARK);
			bar(x, y, s, -90, -54, -52, -44);
			bar(x, y, s, 52, -54, 90, -44);
		}
		flat_color(!pass ? PAD_SHADOW : present ? PAD_BODY : PAD_GONE);
		fan(top, 8, ox, oy, s);
		fan(left, 4, ox, oy, s);
		fan(middle, 4, ox, oy, s);
		fan(right, 4, ox, oy, s);
		disc(ox - 77.f * s, oy + 58.f * s, 17.f * s);
		disc(ox, oy + 74.f * s, 17.f * s);
		disc(ox + 77.f * s, oy + 58.f * s, 17.f * s);
	}
	if (!present)
		return;
	flat_color(PAD_DARK);
	/* the D-pad, the trigger under the middle grip (Z), the stick's well */
	bar(x, y, s, -84, -22, -60, -14);
	bar(x, y, s, -76, -30, -68, -6);
	bar(x, y, s, -7, 34, 7, 54);
	disc(x, y - 12.f * s, 15.f * s);
	flat_color(0xFFC4C6D0u);
	disc(x, y - 12.f * s, 9.f * s);
	flat_color(0xFFD83C3Cu);
	disc(x, y - 36.f * s, 5.f * s);
	flat_color(0xFF2EA052u);
	disc(x + 36.f * s, y - 26.f * s, 7.f * s);
	flat_color(0xFF3262DCu);
	disc(x + 48.f * s, y - 12.f * s, 8.5f * s);
	flat_color(0xFFF0C820u);
	disc(x + 74.f * s, y - 36.f * s, 5.f * s);
	disc(x + 74.f * s, y - 16.f * s, 5.f * s);
	disc(x + 64.f * s, y - 26.f * s, 5.f * s);
	disc(x + 84.f * s, y - 26.f * s, 5.f * s);
}

/* a GameCube controller seen from above, as draw_pad draws the N64 one,
from a list of shapes (scale 1: about 240 across, 48 over its middle to 83
under it): each a kind -- 1 a convex polygon (its corner count, then x, y
each), 2 a disc (x, y, twice its radius), 3 a bar (x0, y0, x1, y1) -- and a
colour (gamecube_colors; 0 the body, drawn with its shadow, 1 the shoulder
buttons, behind it), ending in 0: the shoulders, the body (a middle, two
round lobes and short, thick grips angled down and out with round ends),
then Z, the main
stick's gate and top, the D-pad, START, the C-stick's gate and top, A, B,
and X and Y, each a bean around A (three segments of an arc, round ends) */
static const signed char gamecube_shapes[] = {
	3, 1, -86, -46, -46, -34, 3, 1, 46, -46, 86, -34, 1, 0, 8, -42, -38, 42, -38, 50, -28, 48, 24, 33, 36, -33, 36,
	-48, 24, -50, -28, 1, 0, 12, -24, -8, -29, 10, -42, 23, -60, 28, -78, 23, -91, 10, -96, -8, -91, -26, -78, -39,
	-60, -44, -42, -39, -29, -26, 1, 0, 4, -96, -6, -48, 16, -76, 66, -114, 54, 2, 0, -95, 62, 42, 1, 0, 12, 29, -26,
	42, -39, 60, -44, 78, -39, 91, -26, 96, -8, 91, 10, 78, 23, 60, 28, 42, 23, 29, 10, 24, -8, 1, 0, 4, 114, 54, 76,
	66, 48, 16, 96, -6, 2, 0, 95, 62, 42, 3, 5, 52, -43, 84, -36, 1, 3, 8, -41, -3, -51, 7, -65, 7, -75, -3, -75, -17,
	-65, -27, -51, -27, -41, -17, 2, 4, -58, -10, 20, 3, 2, -41, 17, -27, 23, 3, 2, -37, 13, -31, 27, 2, 4, 0, -8, 9,
	1, 3, 8, 43, 29, 37, 35, 27, 35, 21, 29, 21, 19, 27, 13, 37, 13, 43, 19, 2, 6, 32, 24, 15, 2, 7, 56, -8, 25, 2, 8,
	38, 6, 13, 1, 9, 4, 69, -15, 80, -21, 83, -10, 71, -9, 1, 9, 4, 71, -9, 83, -10, 82, 1, 70, -3, 1, 9, 4, 70, -3,
	82, 1, 76, 10, 67, 2, 2, 9, 75, -18, 12, 2, 9, 72, 6, 12, 1, 9, 4, 46, -20, 38, -28, 46, -33, 50, -22, 1, 9, 4, 50,
	-22, 46, -33, 55, -34, 55, -23, 1, 9, 4, 55, -23, 55, -34, 64, -33, 61, -23, 2, 9, 42, -24, 11, 2, 9, 62, -28, 11,
	0
};

static const unsigned long gamecube_colors[] = {PAD_BODY, 0xFFB4B6C0u, PAD_DARK, 0xFF343640u, 0xFFC4C6D0u,
	0xFF8A70D8u, 0xFFF0C820u, 0xFF2EA052u, 0xFFD83C3Cu, 0xFFE4E6EEu};

static void draw_gamecube_pad(float x, float y, float s)
{
	/* (the body's shadow; the shoulders, then the body; then the rest) */
	for (int pass = 0; pass < 3; pass++)
	{
		const signed char *at = gamecube_shapes;
		float ox = pass ? x : x + 3.f * s, oy = pass ? y : y + 4.f * s;
		int last = -1;

		while (*at)
		{
			int kind = at[0], color = at[1], corners = kind == 1 ? at[2] : 0;
			const signed char *v = at + (kind == 1 ? 3 : 2);
			int shown = !pass ? color == 0 : pass == 1 ? color <= 1 : color > 1;

			at = v + (kind == 1 ? 2 * corners : kind == 2 ? 3 : 4);
			if (!shown)
				continue;
			if (color != last)
				flat_color(!pass ? PAD_SHADOW : gamecube_colors[color]);
			last = color;
			if (kind == 1)
			{
				float points[24];

				for (int k = 0; k < 2 * corners && k < 24; k++)
					points[k] = v[k];
				fan(points, corners, ox, oy, s);
			}
			else if (kind == 2)
				disc(ox + v[0] * s, oy + v[1] * s, v[2] * 0.5f * s);
			else
				bar(ox, oy, s, v[0], v[1], v[2], v[3]);
		}
	}
}

struct layout_entry
{
	const char *button, *action;
};

/* a GameCube controller's button's name in its own colour: A green, B red,
C-stick yellow and Z purple (the N64 controller's are drawn: entry_button) */
static unsigned long button_color(const char *button)
{
	return button[0] == 'A' && !button[1] ? 0xFF6CD890u : button[0] == 'B' && !button[1] ? 0xFFFF7C7Cu :
		button[0] == 'C' ? 0xFFF4D24Cu : button[0] == 'Z' ? 0xFFB49CFFu : TEXT_BRIGHT;
}

/* what a controller's buttons do with its scheme (as xdk_input.c's
pad_to_gamepad has it): a two-controller scheme's buttons on both
controllers, its sticks and triggers apart (draw_layout) */
static int layout_entries(int port, struct layout_entry *entries)
{
	const struct n64_controls *controls = &n64_controls[port & 3];
	int scheme = n64_controls_scheme(port), count = 0;
	const char *crouch = controls->toggle_crouch ? "CROUCH (TOGGLE)" : "CROUCH";
	const char *grenades = CAMPAIGN_CARTRIDGE ? "GRENADES; HOLD: SPEED" : "GRENADES; HOLD: LIGHT";

#define ENTRY(b, a) (entries[count].button = (b), entries[count].action = (a), count++)
	/* (a GameCube controller's) */
	if (scheme == N64_SCHEME_GAMECUBE)
	{
		ENTRY("MAIN STICK", "WALK AND STRAFE");
		ENTRY("C-STICK", "LOOK AND TURN");
		ENTRY(controls->swap_fire ? "L" : "R", "FIRE");
		ENTRY(controls->swap_fire ? "R" : "L", "THROW A GRENADE");
		ENTRY("A", "JUMP");
		ENTRY("B", "RELOAD / ACTION");
		ENTRY("X", "MELEE");
		ENTRY("Y / D-UP", "SWITCH WEAPON");
		ENTRY("Z / D-LEFT", "ZOOM");
		ENTRY("D-DOWN", crouch);
		ENTRY("D-RIGHT", grenades);
		ENTRY("START", "PAUSE");
		return count;
	}
	if (N64_SCHEME_IS_DUAL(scheme))
	{
		ENTRY("A", "JUMP");
		ENTRY("B", "RELOAD / ACTION");
		ENTRY("R", "THROW A GRENADE");
		ENTRY("L / C LEFT", "MELEE");
		ENTRY("START", "PAUSE");
		ENTRY("C UP / D-UP", "SWITCH WEAPON");
		ENTRY("C DOWN / D-DOWN", crouch);
		ENTRY("C RIGHT / D-LEFT", "ZOOM");
		ENTRY("D-RIGHT", grenades);
		return count;
	}
	switch (scheme)
	{
	case N64_SCHEME_GOLDENEYE:
		ENTRY("STICK", "WALK AND TURN");
		ENTRY("C UP / DOWN", "LOOK UP AND DOWN");
		ENTRY("C LEFT / RIGHT", "STRAFE");
		break;
	case N64_SCHEME_GOLDEN_STYLE:
		ENTRY("STICK", "WALK AND TURN");
		ENTRY("R (HOLD)", "AIM FREELY");
		ENTRY("C UP / DOWN", "LOOK; AIMING: ZOOM");
		ENTRY("C LEFT / RIGHT", "STRAFE");
		break;
	case N64_SCHEME_NORTH:
		ENTRY("STICK", "WALK AND STRAFE");
		ENTRY("C BUTTONS", "LOOK AND TURN");
		break;
	case N64_SCHEME_DPAD:
		ENTRY("STICK", "LOOK AND TURN");
		ENTRY("D-PAD", "WALK AND STRAFE");
		break;
	default:
		ENTRY("STICK", "LOOK AND TURN");
		ENTRY("C UP / DOWN", "WALK");
		ENTRY("C LEFT / RIGHT", "STRAFE");
		break;
	}
	ENTRY(n64_fire_button_name(port), "FIRE");
	ENTRY(n64_grenade_button_name(port), "THROW A GRENADE");
	ENTRY(scheme == N64_SCHEME_BUMPER_JUMPER ? "R" : "A", "JUMP");
	ENTRY("B", "RELOAD / ACTION");
	ENTRY("L", "MELEE");
	if (scheme == N64_SCHEME_DPAD)
	{
		ENTRY("C UP", "SWITCH WEAPON");
		ENTRY("C DOWN", crouch);
		ENTRY("C LEFT", "ZOOM");
		ENTRY("C RIGHT", grenades);
	}
	else
	{
		ENTRY("D-UP", "SWITCH WEAPON");
		ENTRY("D-DOWN", crouch);
		if (scheme != N64_SCHEME_GOLDEN_STYLE)
			ENTRY("D-LEFT", "ZOOM");
		ENTRY("D-RIGHT", grenades);
	}
	ENTRY("START", "PAUSE");
#undef ENTRY
	return count;
}

/* where the entries go in two columns, rows to a column, inside the box
(SAFE_LEFT to SAFE_RIGHT, 16 in from each side and 16 between the columns):
each column's names as wide as its widest (at most 124), the first column
as wide as its names and widest action (leaving the second 128 or more),
the second in the rest; an action wider than its room condensed. The
names as the N64 controller's buttons (entry_button; a GameCube
controller's named) */
static const char *entry_button(const char *button, int gamecube, char *out, int size)
{
	return gamecube ? button : n64_icon_names(button, out, size);
}

#define ENTRIES_ROOM (SAFE_RIGHT - SAFE_LEFT - 48)

struct entries_columns
{
	int x[2], name[2], action[2];
};

static void entries_place(const struct layout_entry *entries, int count, int rows, int gamecube,
	struct entries_columns *at)
{
	int actions[2] = {0, 0}, first;

	at->name[0] = at->name[1] = 0;
	for (int k = 0; k < count && k < 2 * rows; k++)
	{
		char text[24];
		int c = k / rows, width = (int)ceilf(line(menu.small, 0.f, 0, 0, entry_button(entries[k].button, gamecube, text,
			sizeof(text)), 1.f, HINT_BUTTON(menu.small), 0));

		width = width < 124 ? width : 124;
		at->name[c] = width > at->name[c] ? width : at->name[c];
		width = n64_text_width(menu.small, entries[k].action);
		actions[c] = width > actions[c] ? width : actions[c];
	}
	first = at->name[0] + 10 + actions[0];
	if (first > ENTRIES_ROOM - 128)
		first = ENTRIES_ROOM - 128;
	at->x[0] = SAFE_LEFT + 16;
	at->x[1] = at->x[0] + first + 16;
	for (int c = 0; c < 2; c++)
	{
		at->action[c] = (c ? ENTRIES_ROOM - first : first) - at->name[c] - 10;
		if (at->action[c] < 0)
			at->action[c] = 0;
	}
}

/* the entries in two columns, rows apart from top (a GameCube controller's
buttons in its own colours) */
static void draw_entries(const struct layout_entry *entries, int count, int top, int rows, int spacing, int gamecube)
{
	struct entries_columns at;

	entries_place(entries, count, rows, gamecube, &at);
	for (int i = 0; i < count; i++)
	{
		int c = (i / rows) & 1, y = top + (i % rows) * spacing;
		char text[24];

		line_fit(menu.small, at.x[c], y, 0, gamecube ? button_color(entries[i].button) : TEXT_BRIGHT,
			entry_button(entries[i].button, gamecube, text, sizeof(text)), at.name[c], HINT_BUTTON(menu.small));
		text_fit(menu.small, at.x[c] + at.name[c] + 10, y, TEXT_COLOR, entries[i].action, at.action[c]);
	}
}

/* a button (drawn) and what it does, centred on center */
static void pair_centered(int center, int y, const char *button, const char *action)
{
	char text[24];
	int key = (int)ceilf(line(menu.small, 0.f, y, 0, n64_icon_names(button, text, sizeof(text)), 1.f,
		HINT_BUTTON(menu.small), 0));
	int width = key + 10 + n64_text_width(menu.small, action);
	int x = center - (width < 270 ? width : 270) / 2;

	line(menu.small, x, y, TEXT_BRIGHT, text, 1.f, HINT_BUTTON(menu.small), 1);
	text_fit(menu.small, x + key + 10, y, TEXT_COLOR, action, 270 - key - 10);
}

static void draw_layout(void)
{
	int port = menu.layout_pad & 3;
	const struct n64_controls *controls = &n64_controls[port];
	struct layout_entry entries[16];
	int count = layout_entries(port, entries), scheme = n64_controls_scheme(port), gamecube = scheme == N64_SCHEME_GAMECUBE;
	signed char pairs[4];
	int owner[4];
	char text[48];

	controls_owners(pairs, owner);
	snprintf(text, sizeof(text), "PLAYER %d", port + 1);
	page("CONTROL STYLE", text);
	/* (a GameCube controller: its set's one scheme, no stepping) */
	snprintf(text, sizeof(text), gamecube ? "%s" : "<  %s  >", n64_scheme_name(scheme));
	text_centered(menu.large, SCREEN_W / 2, 100, pulsing(), text);
	line_fit(menu.small, SCREEN_W / 2, 121, 2, TEXT_COLOR, scheme_line(port), SAFE_RIGHT - SAFE_LEFT, HINT_BUTTON(menu.small));
	if (gamecube)
	{
		draw_gamecube_pad(SCREEN_W / 2, 192, 0.95f);
		box(SAFE_LEFT, 286, SAFE_RIGHT, 428);
		draw_entries(entries, count, 307, 7, 18, 1);
		hints("B  BACK");
		return;
	}
	if (!N64_SCHEME_IS_DUAL(scheme))
	{
		draw_pad(SCREEN_W / 2, 186, 0.95f, 1);
		box(SAFE_LEFT, 286, SAFE_RIGHT, 428);
		draw_entries(entries, count, 307, 7, 18, 0);
	}
	else
	{
		/* (the second controller: the one found, else the one wanted --
		chosen, or Perfect Dark's pair -- to say where to plug it in) */
		int partner = pairs[port];
		int wanted = partner >= 0 ? partner : controls->partner ? (controls->partner - 1) & 3 : port ^ 2;
		int own_left = wanted > port;
		int left_aims = N64_SCHEME_DUAL_LEFT_AIMS(scheme), turns = N64_SCHEME_DUAL_TURNS(scheme);

		for (int hand = 0; hand < 2; hand++)
		{
			int own = (hand == 0) == own_left, pad_port = own ? port : wanted;
			int present = own || partner >= 0, aims = hand ? !left_aims : left_aims, center = hand ? 464 : 176;
			const char *stick = aims ? (turns ? "STRAFE AND LOOK" : "LOOK AND TURN") :
				(turns ? "WALK AND TURN" : "WALK AND STRAFE");

			if (present)
			{
				snprintf(text, sizeof(text), "%s HAND  -  PORT %d", hand ? "RIGHT" : "LEFT", pad_port + 1);
				text_centered(menu.small, center, 143, TEXT_BRIGHT, text);
			}
			else
			{
				snprintf(text, sizeof(text), "%s HAND  -  NO CONTROLLER", hand ? "RIGHT" : "LEFT");
				text_centered(menu.small, center, 143, TEXT_WARNING, text);
			}
			draw_pad(center, 194, 0.75f, present);
			if (present)
			{
				pair_centered(center, 282, "STICK", stick);
				pair_centered(center, 300, "Z", aims != !!controls->swap_fire ? "FIRE" : "THROW A GRENADE");
			}
			else
			{
				snprintf(text, sizeof(text), joypad_is_connected(pad_port) ? "PORT %d IS ANOTHER PLAYER'S" :
					"PLUG A CONTROLLER INTO PORT %d", pad_port + 1);
				text_centered_fit(menu.small, center, 282, TEXT_WARNING, text, 270);
				text_centered_fit(menu.small, center, 300, TEXT_DIM, "UNTIL THEN: THE STANDARD SCHEME", 270);
			}
		}
		box(SAFE_LEFT, 310, SAFE_RIGHT, 428);
		text_centered(menu.small, SCREEN_W / 2, 328, TEXT_DIM, "EITHER CONTROLLER");
		draw_entries(entries, count, 347, 5, 18, 0);
	}
	hints("LEFT/RIGHT  CHANGE STYLE   B  BACK");
}

static void draw_settings(int item)
{
	/* what the chosen row does, under the list */
	static const char *const help[SETTING_COUNT][2] = {
		[SETTING_CHUNKY] = {"MEDIUM 256 ACROSS, CHUNKY HALF, HIGH 640X240,", "ULTRA 480I (LESS WHERE THE MAP LEAVES NO ROOM)"},
		[SETTING_VIDEO] = {"SAFE AVOIDS A FREEZE SOME FAST SYSTEMS SHOW AT", "HIGH DETAIL 3D OR HUD (LESS SMOOTHING, NO DEDITHER)"},
		[SETTING_HUD_STYLE] = {"ORIGINAL: HALO'S OWN HUD; 64: HALO'S HUD REDRAWN", "FOR THE N64'S SCREEN (LARGER TEXT AND NUMBERS)"},
		[SETTING_ZOOM_SHADE] = {"OUTSIDE A ZOOMED SCOPE: BLEND SHADES (SLOWER),", "DITHER STIPPLES; AUTO MEASURES THE DRAWING SPEED"},
		[SETTING_FIELD_OF_VIEW] = {"HOW WIDE YOU SEE IN FIRST PERSON, IN DEGREES", "ACROSS (70 AS IN HALO; WIDER DRAWS MORE: SLOWER)"},
		[SETTING_ANIMATIONS] = {"HALF: POSES, YOUR GUN'S TOO, AT HALF THE RATE", "(HALVED AGAIN WITH 3 OR 4 PLAYERS)"},
		[SETTING_PARTICLES] = {"MUZZLE FLASHES, SPARKS, DUST AND BLOOD", ""},
		[SETTING_PROJECTILES] = {"TRACERS AND GLOWING BOLTS; HEAVY: SHORT TRAILS,", "FULL: LONG TRAILS TOO (SLOWER; LESS IF NO ROOM)"},
		[SETTING_SHIELD_FLARE] = {"THE GOLD VEINS AND WISPS OVER A SHIELD THAT IS", "HIT; SIMPLE: A GOLD FLASH (FASTER); OFF: NONE"},
		[SETTING_DECALS] = {"BULLET HOLES, BLOOD AND SCORCH MARKS ON", "WALLS AND FLOORS (OFF: A LITTLE FASTER)"},
		[SETTING_VIEW_MODEL] = {"YOUR GUN AND ARMS: HIGHER HAS MORE TRIANGLES;", "OFF IN SPLIT: LOW, NONE WITH 3-4 PLAYERS (FASTER)"},
		[SETTING_ARMS] = {"THE ARMS THAT HOLD YOUR GUN; OFF: THE GUN ALONE", "(FASTER); AUTO: OFF AT THE N64'S DRAWING SPEED"},
		[SETTING_TERRAIN] = {"FULL: GROUND DETAIL AT EVERY DISTANCE; HIGH: IT", "FADES; MEDIUM: LESS ON ROCK; LOW: NONE (FASTER)"},
		/* (on the PC Expansion cartridge OFF puts the gun first: the local
		player's view model's load may push the obstacles out, n64_render.c) */
#ifdef HALO_N64_PC_EXPANSION
		[SETTING_STANDINS] = {"SIMPLE SHAPES FOR OBSTACLES WHEN MEMORY IS SHORT", "(OFF: OBSTACLES MAY VANISH TO SHOW THE GUN)"},
#else
		[SETTING_STANDINS] = {"SIMPLE SHAPES FOR OBSTACLES WHEN MEMORY IS SHORT", "(OFF: OBSTACLES MAY VANISH WHEN MEMORY IS SHORT)"},
#endif
		[SETTING_WIDESCREEN] = {"ANAMORPHIC: A 16:9 PICTURE, FOR A SCREEN", "THAT STRETCHES THE IMAGE TO 16:9"},
		[SETTING_MARKERS] = {"A GREEN TRIANGLE OVER EACH TEAMMATE IN TEAM GAMES", "(OFF: NONE, AND NO TIME OR MEMORY SPENT ON THEM)"},
		[SETTING_ANTIALIAS] = {"SMOOTHS THE EDGES OF WALLS, GROUND AND OBJECTS", "(SLOWER; LESS AT HIGH DETAIL 3D/HUD WITH SAFE VIDEO)"},
		[SETTING_DEDITHER] = {"THE N64'S FILTER THAT SMOOTHS THE DITHER OUT OF", "COLOURS (OFF AT HIGH DETAIL 3D/HUD WITH SAFE VIDEO)"},
		[SETTING_HUD_INSET] = {"MOVES THE HUD IN FROM THE SCREEN'S EDGES, FOR", "TELEVISIONS THAT CUT THEM OFF"},
		[SETTING_COUNTER] = {"FRAMES A SECOND AND TIMINGS AT THE TOP", ""},
		[SETTING_SOUND_QUALITY] = {"CRUNCHY MIXES AT 11 KHZ: A ROUGHER SOUND; AUTO:", "11 KHZ AT THE N64'S DRAWING SPEED, ELSE 22 KHZ"},
		[SETTING_BACK] = {"BACK TO THE TITLE", ""},
	};
	/* (in a framed list, eight rows at a time, 30 apart, scrolled to keep the
	chosen one in view with the next under it; a bar beside it shows where) */
	enum { VISIBLE = 8, STEP = 30, TOP = 110, X0 = 104, X1 = 524 };
	int first = SETTING_PLACE(item) - (VISIBLE - 2), bottom = TOP + (VISIBLE - 1) * STEP;

	if (first > SETTINGS_SHOWN - VISIBLE)
		first = SETTINGS_SHOWN - VISIBLE;
	if (first < 0)
		first = 0;
	page("SETTINGS", NULL);
	box(X0 - 12, TOP - 30, X1 + 28, bottom + 18);
	for (int s = 0; s < SETTING_COUNT; s++)
	{
		int y = TOP + (SETTING_PLACE(s) - first) * STEP;
		const char *label = "";
		char value[32];

		if (!SETTING_SHOWN(s) || SETTING_PLACE(s) < first || SETTING_PLACE(s) >= first + VISIBLE)
			continue;
		value[0] = 0;
		switch (s)
		{
		case SETTING_CHUNKY:
			label = "3D RESOLUTION";
			snprintf(value, sizeof(value), "%s", menu.chunky == RESOLUTION_ULTRA ? "ULTRA DETAIL" :
				menu.chunky == RESOLUTION_HIGH ? "HIGH DETAIL" : menu.chunky == 2 ? "CHUNKY" :
				menu.chunky == 1 ? "MEDIUM" : "STANDARD");
			break;
		case SETTING_HUD:
			label = "HUD RESOLUTION";
			/* (high and ultra detail draw the HUD at their own resolution:
			nothing to choose) */
			snprintf(value, sizeof(value), "%s", menu.chunky >= RESOLUTION_HIGH ? "SAME AS 3D" :
				menu.hud_standard ? "STANDARD" : "HIGH DETAIL");
			break;
		case SETTING_VIDEO:
			label = "HIGH DETAIL VIDEO";
			snprintf(value, sizeof(value), "%s", menu.standard_video ? "STANDARD" : "SAFE");
			break;
		case SETTING_HUD_STYLE:
			label = "HUD STYLE";
			snprintf(value, sizeof(value), "%s", menu.hud_style ? "64" : "ORIGINAL");
			break;
		case SETTING_ZOOM_SHADE:
			label = "ZOOM SHADE";
			/* (AUTO with the look it chose; AUTO alone until the first
			game, which makes the choice) */
			if (menu.zoom_shade == N64_ZOOM_SHADE_AUTO && !n64_render_speed_known())
				snprintf(value, sizeof(value), "AUTO");
			else if (menu.zoom_shade == N64_ZOOM_SHADE_AUTO)
				snprintf(value, sizeof(value), "AUTO (%s)", zoom_shade_names[n64_hud_zoom_shade_auto()]);
			else
				snprintf(value, sizeof(value), "%s", zoom_shade_names[menu.zoom_shade]);
			break;
		case SETTING_FIELD_OF_VIEW:
			label = "FIELD OF VIEW";
			snprintf(value, sizeof(value), "%d DEGREES", menu.field_of_view);
			break;
		case SETTING_WIDESCREEN:
			label = "WIDESCREEN";
			snprintf(value, sizeof(value), "%s", menu.widescreen ? "ANAMORPHIC" : "OFF");
			break;
		case SETTING_ANIMATIONS:
			label = "ANIMATIONS";
			snprintf(value, sizeof(value), "%s", menu.half_animation ? "HALF RATE" : "FULL RATE");
			break;
		case SETTING_PARTICLES:
			label = "PARTICLES";
			snprintf(value, sizeof(value), "%s", menu.no_particles ? "OFF" : "ON");
			break;
		case SETTING_PROJECTILES:
			label = "PROJECTILES";
			snprintf(value, sizeof(value), "%s", projectile_values[menu.projectiles]);
			break;
		case SETTING_SHIELD_FLARE:
			label = "SHIELD FLARE";
			snprintf(value, sizeof(value), "%s", shield_flare_values[menu.shield_flare <= N64_SHIELD_FLARE_STANDARD ?
				menu.shield_flare : N64_SHIELD_FLARE_STANDARD]);
			break;
		case SETTING_DECALS:
			label = "DECALS";
			snprintf(value, sizeof(value), "%s", menu.no_decals ? "OFF" : "ON");
			break;
		case SETTING_VIEW_MODEL:
			label = "VIEW MODEL";
			snprintf(value, sizeof(value), "%s", menu.view_model == 3 ? "OFF IN SPLIT" : menu.view_model == 2 ? "HIGH" :
				menu.view_model == 1 ? "MEDIUM" : "LOW");
			break;
		case SETTING_ARMS:
			label = "ARMS";
			/* (AUTO with what it chose; AUTO alone until the first game,
			as ZOOM SHADE) */
			if (menu.arms == N64_ARMS_AUTO && !n64_render_speed_known())
				snprintf(value, sizeof(value), "AUTO");
			else if (menu.arms == N64_ARMS_AUTO)
				snprintf(value, sizeof(value), "AUTO (%s)", n64_render_slow() ? "OFF" : "ON");
			else
				snprintf(value, sizeof(value), "%s", menu.arms == N64_ARMS_OFF ? "OFF" : "ON");
			break;
		case SETTING_TERRAIN:
			label = "TERRAIN DETAIL";
			snprintf(value, sizeof(value), "%s",
				terrain_details[menu.terrain_detail >= 0 && menu.terrain_detail <= 3 ? menu.terrain_detail : 0]);
			break;
		case SETTING_MARKERS:
			label = "TEAMMATE MARKERS";
			snprintf(value, sizeof(value), "%s", menu.no_markers ? "OFF" : "ON");
			break;
		case SETTING_STANDINS:
			label = "OBSTACLE STAND-INS";
			snprintf(value, sizeof(value), "%s", menu.no_standins ? "OFF" : "ON");
			break;
		case SETTING_ANTIALIAS:
			label = "ANTI-ALIASING";
			snprintf(value, sizeof(value), "%s", menu.antialias ? "ON" : "OFF");
			break;
		case SETTING_DEDITHER:
			label = "DEDITHER";
			snprintf(value, sizeof(value), "%s", menu.dedither ? "ON" : "OFF");
			break;
		case SETTING_HUD_INSET:
			label = "HUD INSET";
			if (menu.hud_inset)
				snprintf(value, sizeof(value), "%d PIXELS", menu.hud_inset);
			else
				snprintf(value, sizeof(value), "OFF");
			break;
		case SETTING_COUNTER:
			label = "FPS COUNTER";
			snprintf(value, sizeof(value), "%s", menu.fps_counter ? "ON" : "OFF");
			break;
		case SETTING_SOUND_QUALITY:
		{
			/* (AUTO with the rate in force, which start-up set; the rate
			in the help: with it, AUTO's chosen value is wider than the row) */
			static const char *const values[4] = {"AUTO (CLEAN)", "CLEAN (22 KHZ)", "CRUNCHY (11 KHZ)", "AUTO (CRUNCHY)"};

			label = "SOUND QUALITY";
			snprintf(value, sizeof(value), "%s", values[menu.sound_quality ? menu.sound_quality : n64_sound_crunchy() * 3]);
			break;
		}
		default:
			list_item((X0 + X1) / 2, y, 180, item == s, "BACK");
			continue;
		}
		setting_row(X0, X1, y, item == s, menu.large, label, value);
	}
	{
		int top = TOP - 22, end = bottom + 10, span = end - top;

		panel(X1 + 12, top, X1 + 16, end, 0x60608CC0);
		panel(X1 + 12, top + span * first / SETTINGS_SHOWN, X1 + 16, top + span * (first + VISIBLE) / SETTINGS_SHOWN,
			0xE08CC0FF);
	}
	box(X0 - 12, bottom + 32, X1 + 28, bottom + 86);
	{
		const char *lines[2] = {help[item][0], help[item][1]};
		char stays[48];

		/* (HUD RESOLUTION's: what the 3D is drawn at under a 640x240
		HUD, as 3D RESOLUTION has it) */
		if (item == SETTING_HUD && menu.chunky >= RESOLUTION_HIGH)
		{
			lines[0] = "HIGH AND ULTRA 3D ALREADY DRAW THE HUD AT THEIR";
			lines[1] = "OWN RESOLUTION. LOWER THE 3D TO CHOOSE.";
		}
		else if (item == SETTING_HUD)
		{
			snprintf(stays, sizeof(stays), "STAYS %dX240; STANDARD WHERE MEMORY IS SHORT",
				menu.chunky == 2 ? 320 / 2 : menu.chunky == 1 ? 320 * 4 / 5 : 320);
			lines[0] = "HIGH DETAIL: A SHARPER HUD AT 640X240; THE 3D";
			lines[1] = stays;
		}
		/* (SOUND QUALITY's, where the choice asks for another rate than the
		one in force: start-up sets it) */
		else if (item == SETTING_SOUND_QUALITY && sound_crunchy(menu.sound_quality) != n64_sound_crunchy())
		{
			lines[0] = "THE RATE IS SET AT START-UP: THIS CHOICE APPLIES";
			lines[1] = "AFTER RESET OR POWER-ON";
		}
		for (int line = 0; line < 2; line++)
		{
			if (lines[line] && lines[line][0])
				text_centered(menu.small, SCREEN_W / 2, bottom + (lines[1] && lines[1][0] ? 54 : 63) + line * 18,
					TEXT_COLOR, lines[line]);
		}
	}
	hints("A, LEFT, RIGHT  CHANGE        B  BACK");
}

static void draw_content(const struct n64_menu_choice *c, int item)
{
	const char *help;
	int vehicle = vehicle_choices[vehicle_choice(c->vehicle_set)];

	page("CONTENT OPTIONS", "MULTIPLAYER");
	box(68, 92, 572, 360);
	/* (the rows 36 apart, BACK where it was with five: six rows in the same
	frame) */
#define CONTENT_Y(row) (122 + (row) * 36)
	setting_row(80, 560, CONTENT_Y(CONTENT_WEAPONS), item == CONTENT_WEAPONS, menu.large,
		"WEAPONS", weapon_sets[c->weapon_set >= 0 && c->weapon_set < WEAPON_SET_COUNT ? c->weapon_set : 0]);
	setting_row(80, 560, CONTENT_Y(CONTENT_VEHICLES), item == CONTENT_VEHICLES, menu.large, "VEHICLES", vehicle_sets[vehicle]);
	setting_row(80, 560, CONTENT_Y(CONTENT_SHIELDS), item == CONTENT_SHIELDS, menu.large, "SHIELDS",
		c->no_shields ? "OFF" : "ON");
	setting_row(80, 560, CONTENT_Y(CONTENT_FEEDBACK), item == CONTENT_FEEDBACK, menu.large, "IMPACT FX",
		c->enhanced_fx == N64_IMPACT_FX_ENHANCED ? "ENHANCED" : c->enhanced_fx == N64_IMPACT_FX_OFF ? "OFF" : "ORIGINAL");
	setting_row(80, 560, CONTENT_Y(CONTENT_BIG_HEAD), item == CONTENT_BIG_HEAD, menu.large, "BIG HEAD", c->big_head ? "ON" : "OFF");
	setting_row(80, 560, CONTENT_Y(CONTENT_PAINTBALL), item == CONTENT_PAINTBALL, menu.large, "PAINTBALL", c->paintball ? "ON" : "OFF");
	list_item(SCREEN_W / 2, CONTENT_Y(CONTENT_BACK) + 6, 180, item == CONTENT_BACK, "BACK");
#undef CONTENT_Y
	box(68, 372, 572, 424);
	help = item == CONTENT_WEAPONS ?
#ifdef HALO_N64_PC_EXPANSION
        (c->weapon_set == N64_WEAPONS_PC_ADDITIVE ? "PC PICKUPS; MAP STARTING WEAPONS" :
         "STARTING WEAPONS FOR PLAYERS AND BOTS") :
#else
        "STARTING WEAPONS FOR PLAYERS AND BOTS" :
#endif
		item == CONTENT_VEHICLES ? vehicle_help[vehicle] :
		item == CONTENT_SHIELDS ? c->no_shields ? "NO SHIELDS: HITS TAKE HEALTH; HEALTH PACKS HEAL" :
			"ENERGY SHIELDS FOR PLAYERS AND BOTS" :
		item == CONTENT_FEEDBACK ? c->enhanced_fx == N64_IMPACT_FX_OFF ? "NO PARTICLES FROM WEAPONS, GRENADES OR IMPACTS" :
			"WEAPON, GRENADE AND IMPACT FEEDBACK" :
		item == CONTENT_BIG_HEAD ? "LARGER HEADS; ORIGINAL HIT DETECTION" :
		item == CONTENT_PAINTBALL ? "COLORED IMPACTS AT EACH WEAPON'S DECAL SIZE" : "BACK TO GAME SETUP";
	text_centered(menu.small, SCREEN_W / 2, 394, TEXT_COLOR, help);
	text_centered(menu.small, SCREEN_W / 2, 414, TEXT_DIM, "OPTIONAL MODIFIERS; ORIGINAL WEAPON DAMAGE");
	hints("A, LEFT, RIGHT  CHANGE        B  BACK");
}

/* the bots, one at a time from the least to the most there is room for
beside the players (the PC expansion's menu went 4 then 8: 5, 6 and 7 were
gone) */
static int setup_bot_count(int count, int players)
{
	int most = GAME_PLAYERS - (players > 1 ? players : 1);

	if (most > MAXIMUM_BOTS)
		most = MAXIMUM_BOTS;
	return count > most ? most : count < 0 ? 0 : count;
}

static int setup_bot_step(int count, int step, int players)
{
	return setup_bot_count(count + (step > 0) - (step < 0), players);
}

static void setup_normalize_bots(struct n64_menu_choice *c, int automated_roster)
{
	if (!automated_roster)
		c->bots = setup_bot_count(c->bots, c->player_count);
}

/* more bots than any console keeps up with: the menu says so */
static int setup_burning(const struct n64_menu_choice *c)
{
	return !DIFFICULTY_GAME(c) && c->bots >= BURNING_BOTS;
}

static int setup_experimental(const struct n64_menu_choice *c)
{
	const char *map;
	if (DIFFICULTY_GAME(c)) return 0;
	if (c->bots >= EXPERIMENTAL_BOTS) return 1;
	/* Four locals + four bots in native Team Slayer measured below the
	20 FPS target on these maps: Pistol + AR, map-default vehicles, no
	Paintball. Other maps/rosters have no count-only classification. */
	if (c->player_count != 4 || c->bots != 4 ||
		strcmp(n64_menu_game_variant(c->game_type), "team_slayer")) return 0;
	map = n64_menu_map_folder(c->map);
	return !strcmp(map, "wizard") || !strcmp(map, "infinity");
}

static void setup_roster_text(const struct n64_menu_choice *c, char *text, size_t size)
{
	if (c->campaign)
		snprintf(text, size, "ONE PLAYER / CAMPAIGN");
	else if (c->firefight)
		snprintf(text, size, "%d PLAYER%s / CO-OP", c->player_count, c->player_count == 1 ? "" : "S");
	else
		snprintf(text, size, "%d PLAYER%s + %d BOT%s%s", c->player_count,
			c->player_count == 1 ? "" : "S", c->bots, c->bots == 1 ? "" : "S",
			setup_burning(c) ? " - YOUR CONSOLE WILL BURN" : setup_experimental(c) ? " (EXPERIMENTAL)" : "");
}

/* the joined players' second controllers (two-controller schemes,
n64_input_pairs): partner[port] its second controller's port or -1, and
whose second controller a port is (its player's port, or -1) */
static void setup_pairs(const struct n64_menu_choice *c, signed char partner[4])
{
	int players = 0;

	for (int i = 0; i < c->player_count; i++)
		players |= 1 << (c->ports[i] & 3);
	n64_input_pairs(players, partner);
}

static int setup_second_controller(const struct n64_menu_choice *c, int port)
{
	signed char partner[4];

	setup_pairs(c, partner);
	for (int owner = 0; owner < 4; owner++)
		if (partner[owner] == port)
			return owner;
	return -1;
}

static void draw_player_cards(const struct n64_menu_choice *c, int teams, int choosing_team)
{
	char value[48];
	signed char partner[4];

	setup_pairs(c, partner);
	for (int p = 0; p < 4; p++)
	{
		int x = SAFE_LEFT + p * 146, y = 338, w = 138, h = 92, center = x + w / 2;
		int slot = -1, owner = -1;
		for (int i = 0; i < c->player_count; i++)
			if (c->ports[i] == p) slot = i;
		for (int i = 0; i < 4; i++)
			if (partner[i] == p) owner = i;
		panel(x, y, x + w, y + h, slot >= 0 ? 0xA0102040 : owner >= 0 ? 0x80102040 : 0x60000000);
		frame_line(x, y, x + w, y + h, slot >= 0 ? FRAME_COLOR : 0x806080A0);
		if (slot < 0 && owner >= 0)
		{
			/* (a two-controller player's other hand) */
			snprintf(value, sizeof(value), "PLAYER %d", owner + 1);
			text_centered(menu.large, center, y + 30, TEXT_COLOR, value);
			text_centered(menu.small, center, y + 56, TEXT_BRIGHT, "2ND CONTROLLER");
			text_centered(menu.small, center, y + 76, TEXT_DIM, p > owner ? "RIGHT HAND" : "LEFT HAND");
			continue;
		}
		if (slot < 0)
		{
			if (joypad_is_connected(p))
			{
				line_fit(menu.large, center, y + 44, 2, TEXT_COLOR, "PRESS " N64_TEXT_A, SCREEN_W, HINT_BUTTON(menu.large));
				text_centered(menu.small, center, y + 66, TEXT_DIM, "TO JOIN");
			}
			else
				text_centered(menu.small, center, y + 52, TEXT_DIM, "NO CONTROLLER");
			continue;
		}
		snprintf(value, sizeof(value), "PLAYER %d", p + 1);
		text_centered(menu.large, center, y + 26, TEXT_BRIGHT, value);
		/* (the setup's shade: the team's colour, else card_colour's) */
		panel(x + 12, y + 36, x + w - 12, y + 62, 0xFF000000 | (teams ? team_rgb[c->teams[slot]] :
			card_colour(c, slot)));
		if (teams)
			text_centered(menu.small, center, y + 55, TEXT_BRIGHT, c->teams[slot] ? "BLUE TEAM" : "RED TEAM");
		/* (two controllers: the other one's port, or that it is missing) */
		if (N64_SCHEME_IS_DUAL(n64_controls_scheme(p)) && !choosing_team)
		{
			if (partner[p] >= 0)
				snprintf(value, sizeof(value), "+ PORT %d", partner[p] + 1);
			text_centered_fit(menu.small, center, y + 82, partner[p] >= 0 ? TEXT_COLOR : TEXT_WARNING,
				partner[p] >= 0 ? value : "NO 2ND CONTROLLER", w - 12);
		}
		else
			line_fit(menu.small, center, y + 82, 2, TEXT_DIM, choosing_team ? N64_TEXT_DPAD_LEFT_RIGHT " TEAM" : teams ?
				N64_TEXT_Z "/" N64_TEXT_R " TEAMS" : N64_TEXT_B " LEAVE", w - 12, ROW_BUTTON(menu.small));
	}
}

static void draw_teams(const struct n64_menu_choice *c)
{
	char text[64];
	setup_roster_text(c, text, sizeof(text));
	page("TEAM SETUP", text);
	for (int team = 0; team < 2; team++)
	{
		int x0 = SAFE_LEFT + team * 296, x1 = x0 + 280, center = (x0 + x1) / 2;
		int human_count = 0, bot_count = 0, row = 0, spacing;
		for (int i = 0; i < c->player_count; i++)
			if (c->teams[i] == team) human_count++;
		for (int b = 0; b < c->bots; b++)
			if (n64_bot_lobby_team(b, c->teams, c->player_count) == team) bot_count++;
		/* (up to six rows at 25, more closer: fifteen bots and a player
		are eight a team) */
		spacing = human_count + bot_count > 6 ? 150 / (human_count + bot_count) : 25;
		panel(x0, 84, x1, 324, 0xC0102040);
		frame_line(x0, 84, x1, 324, FRAME_COLOR);
		panel(x0 + 2, 86, x1 - 2, 116, 0xFF000000 | team_rgb[team]);
		text_centered(menu.large, center, 108, TEXT_BRIGHT, team ? "BLUE TEAM" : "RED TEAM");
		snprintf(text, sizeof(text), "%d PLAYER%s + %d BOT%s", human_count,
			human_count == 1 ? "" : "S", bot_count, bot_count == 1 ? "" : "S");
		text_centered(menu.small, center, 135, TEXT_COLOR, text);
		/* Humans keep their physical-port labels. Bots use the same stable
		name/profile plan and team allocator as the match's native roster. */
		for (int p = 0; p < 4; p++)
			for (int i = 0; i < c->player_count; i++)
				if (c->ports[i] == p && c->teams[i] == team)
				{
					snprintf(text, sizeof(text), "PLAYER %d", p + 1);
					text_centered(menu.small, center, 164 + row++ * spacing, TEXT_BRIGHT, text);
				}
		for (int b = 0; b < c->bots; b++)
			if (n64_bot_lobby_team(b, c->teams, c->player_count) == team)
			{
				snprintf(text, sizeof(text), "BOT  %s", n64_bot_lobby_name(b, c->bots));
				text_centered(menu.small, center, 164 + row++ * spacing, TEXT_COLOR, text);
			}
		if (!row)
			text_centered(menu.small, center, 189, TEXT_DIM, "NO PLAYERS");
	}
	draw_player_cards(c, 1, 1);
	hints(setup_burning(c) ? "YOUR CONSOLE WILL BURN   LEFT  RED   RIGHT  BLUE   START  PLAY" :
		setup_experimental(c) ? "EXPERIMENTAL   LEFT  RED   RIGHT  BLUE   A/B  BACK   START  PLAY" :
		"LEFT  RED     RIGHT  BLUE     A/B  BACK     START  PLAY");
}

static void draw_setup(const struct n64_menu_choice *c, int row, int score_index)
{
	static const char *labels[ROW_COUNT] = {"GAME TYPE", "MAP", "SCORE TO WIN", "BOTS        A  SKILL", "CONTENT OPTIONS", "START GAME"};
	char value[48], roster[48];
	/* (Firefight: the difficulty in the game type's row, no score; the
	players one team) */
	int teams = !DIFFICULTY_GAME(c) && n64_menu_game_teams(c->game_type);

	setup_roster_text(c, roster, sizeof(roster));
	page(c->campaign ? "CAMPAIGN" : c->firefight ? "FIREFIGHT" : "MULTIPLAYER", roster);
	/* the rows on the left: what it is above, its value below */
	for (int r = 0; r < ROW_COUNT; r++)
	{
		int x0 = SAFE_LEFT, x1 = 336, y = 80 + r * 41;
		int selected = r == row;

		if (DIFFICULTY_GAME(c) && (r == ROW_SCORE || r == ROW_BOTS || r == ROW_OPTIONS))
			continue;
		if (selected)
			chosen(x0, y, x1, y + 38);
		else
		{
			panel(x0, y, x1, y + 38, 0x80102040);
			frame_line(x0, y, x1, y + 38, 0x606080A0);
		}
		if (r == ROW_START || r == ROW_OPTIONS)
		{
			text_centered(menu.large, (x0 + x1) / 2, y + 25,
				c->player_count ? (selected ? pulsing() : TEXT_COLOR) : TEXT_DIM, labels[r]);
			continue;
		}
		menu_text(menu.small, x0 + 14, y + 13, selected ? TEXT_COLOR : TEXT_DIM,
			DIFFICULTY_GAME(c) && r == ROW_GAME_TYPE ? "DIFFICULTY" :
			r == ROW_BOTS && setup_burning(c) ? "BOTS - YOUR CONSOLE WILL BURN" :
			r == ROW_BOTS && setup_experimental(c) ? "BOTS (EXPERIMENTAL)" : labels[r]);
		if (r == ROW_GAME_TYPE && DIFFICULTY_GAME(c))
			snprintf(value, sizeof(value), "%s", difficulties[c->difficulty & 3]);
		else if (r == ROW_GAME_TYPE)
			snprintf(value, sizeof(value), "%s", game_types[c->game_type].name);
		else if (r == ROW_MAP)
			snprintf(value, sizeof(value), "%s", maps[c->map].name);
		else if (r == ROW_BOTS)
		{
			if (c->bots > 0)
				snprintf(value, sizeof(value), "%d  %s", c->bots, difficulties[c->bot_skill & 3]);
			else
				snprintf(value, sizeof(value), "NONE");
		}
		else
			snprintf(value, sizeof(value), "%d %s", game_types[c->game_type].scores[score_index],
				game_types[c->game_type].unit);
		text_centered(menu.large, (x0 + x1) / 2, y + 32, selected ? TEXT_BRIGHT : TEXT_COLOR, value);
		if (selected)
		{
			menu_text(menu.large, x0 + 14, y + 32, pulsing(), "<");
			text_right(menu.large, x1 - 14, y + 32, pulsing(), ">");
		}
	}
	/* (Firefight and the campaign have no score, bots or options: what the
	game is, where those rows are) */
	if (DIFFICULTY_GAME(c))
	{
		box(SAFE_LEFT, 80 + ROW_SCORE * 41, 336, 80 + ROW_OPTIONS * 41 + 38);
		text_centered(menu.large, 184, 80 + ROW_SCORE * 41 + 38, TEXT_BRIGHT,
			c->campaign ? "THE SECOND MISSION" : "COVENANT IN WAVES");
		text_centered(menu.small, 184, 80 + ROW_SCORE * 41 + 66, TEXT_COLOR,
			c->campaign ? "FIND THE SURVIVORS" : "ALL PLAYERS SHARE THEIR LIVES");
		text_centered(menu.small, 184, 80 + ROW_SCORE * 41 + 88, TEXT_COLOR,
			c->campaign ? "CHECKPOINTS AS YOU GO" : "HOLD OUT AS LONG AS YOU CAN");
	}
	/* the map's picture (Halo's 140x114, 256x208 on the cartridge:
	tools/n64/ui.py) across the right column, the game type's (92x75) as an
	emblem in its corner, a line on the game under them */
	{
		int x0 = 352, y0 = 80, x1 = SAFE_RIGHT, y1 = 288;
		sprite_t *map = maps[c->map].picture >= 0 ? picture(&menu.map_picture, "map", maps[c->map].picture) : NULL;
		char line[64];

		panel(x0, y0, x1, y1, 0xFF000000);
		if (map)
		{
			/* (the whole frame filled, keeping the picture's shape) */
			float scale_x = (float)(x1 - x0) / map->width, scale_y = (float)(y1 - y0) / map->height;
			float scale = scale_x < scale_y ? scale_x : scale_y;

			blit(map, x0 + (int)((x1 - x0) - map->width * scale) / 2, y0 + (int)((y1 - y0) - map->height * scale) / 2,
				scale);
		}
		else
			text_centered(menu.large, (x0 + x1) / 2, (y0 + y1) / 2 + 8, TEXT_COLOR, maps[c->map].name);
		if (!DIFFICULTY_GAME(c))
		{
			sprite_t *type = picture(&menu.type_picture, "gametype", game_types[c->game_type].picture);

			if (type)
			{
				int bx = x1 - type->width - 10, by = y1 - type->height - 10;

				panel(bx - 4, by - 4, bx + type->width + 4, by + type->height + 4, 0xFF000000);
				blit(type, bx, by, 1.f);
				frame_line(bx - 4, by - 4, bx + type->width + 4, by + type->height + 4, FRAME_COLOR);
			}
		}
		frame_line(x0 - 2, y0 - 2, x1 + 2, y1 + 2, FRAME_COLOR);
		box(x0 - 2, 296, x1 + 2, 324);
		if (DIFFICULTY_GAME(c))
			snprintf(line, sizeof(line), "%s", maps[c->map].name);
		else
			snprintf(line, sizeof(line), "%s   -   %d %s TO WIN", teams ? "TEAMS" : "FREE FOR ALL",
				game_types[c->game_type].scores[score_index], game_types[c->game_type].unit);
		text_centered(menu.small, (x0 + x1) / 2, 316, TEXT_COLOR, line);
	}
	draw_player_cards(c, teams, 0);
	hints(setup_burning(c) && row == ROW_BOTS ? "YOUR CONSOLE WILL BURN   LEFT/RIGHT  BOTS   START  PLAY" :
		setup_burning(c) ? "YOUR CONSOLE WILL BURN   START  PLAY" :
		setup_experimental(c) && row == ROW_BOTS ? "EXPERIMENTAL   LEFT/RIGHT  BOTS   A  SKILL   START  PLAY" :
		setup_experimental(c) ? teams ? "EXPERIMENTAL   A  JOIN   B  LEAVE   Z/R  TEAMS   START  PLAY" :
			"EXPERIMENTAL   A  JOIN   B  LEAVE   START  PLAY" :
		!DIFFICULTY_GAME(c) && row == ROW_BOTS ? "LEFT/RIGHT  BOTS        A  SKILL        START  PLAY" :
		teams ? "A  JOIN        B  LEAVE        Z/R  TEAMS        START  PLAY" :
		"A  JOIN        B  LEAVE        START  PLAY");
}

/* Lobby membership follows physical ports. Removing one keeps every other
player's team and controller paired; reconnecting joins again with A. */
static void setup_remove_player(struct n64_menu_choice *c, int slot)
{
	for (int i = slot; i + 1 < c->player_count; i++)
	{
		c->ports[i] = c->ports[i + 1];
		c->teams[i] = c->teams[i + 1];
	}
	c->player_count--;
}

static void setup_sync_players(struct n64_menu_choice *c, int automated_roster)
{
	if (automated_roster)
		return;
	for (int i = 0; i < c->player_count;)
	{
		if (!joypad_is_connected(c->ports[i]))
			setup_remove_player(c, i);
		else
			i++;
	}
}

/* On this page Left/Right belongs to each player's card. The ordinary
setup's Left/Right continues to change its selected game/map/bots row. */
static int team_setup_input(struct n64_menu_choice *c, int *screen, int automated_roster)
{
	int start = 0, back = 0;
	setup_sync_players(c, automated_roster);
	if (!c->player_count)
	{
		*screen = SCREEN_TITLE;
		return 0;
	}
	for (int p = 0; p < 4; p++)
	{
		struct pad *pad = &pads[p];
		int slot = -1;
		if (!automated_roster && !joypad_is_connected(p))
			continue;
		for (int i = 0; i < c->player_count; i++)
			if (c->ports[i] == p) slot = i;
		if (slot < 0)
		{
			if (pad->pressed.a && c->player_count < 4 && setup_second_controller(c, p) < 0)
			{
				c->ports[c->player_count] = p;
				c->teams[c->player_count] = c->player_count & 1;
				c->player_count++;
				setup_normalize_bots(c, 0);
			}
			continue;
		}
		if (pad->left) c->teams[slot] = 0;
		else if (pad->right) c->teams[slot] = 1;
		if (pad->pressed.a || pad->pressed.b) back = 1;
		if (pad->pressed.start) start = 1;
	}
	if (back) *screen = SCREEN_SETUP;
	return start;
}

static void draw_results(const char *const *lines, int count)
{
	/* (more than eight players and bots: a taller panel, from higher up) */
	int top = count > 9 ? 52 : 92, bottom = count > 9 ? 440 : 400;

	panel(112, top, 528, bottom, 0xC0001028);
	frame_line(112, top, 528, bottom, FRAME_COLOR);
	text_centered(menu.large, SCREEN_W / 2, top + 44, TEXT_BRIGHT, "GAME OVER");
	panel(152, top + 58, 488, top + 58 + LINE, 0x808CC0FF);
	/* (the winner, then each player and bot: up to twelve) */
	for (int i = 0; i < count && i < 13; i++)
	{
		if (i == 0)
			text_centered(menu.large, SCREEN_W / 2, top + 94, TEXT_BRIGHT, lines[i]);
		else if (count > 9)
			text_centered(menu.small, SCREEN_W / 2, top + 108 + i * 20, TEXT_COLOR, lines[i]);
		else
			text_centered(menu.small, SCREEN_W / 2, 200 + i * (count > 6 ? 20 : 26), TEXT_COLOR, lines[i]);
	}
	line_fit(menu.small, SCREEN_W / 2, bottom - 12, 2, TEXT_DIM, "PRESS " N64_TEXT_A, SCREEN_W, HINT_BUTTON(menu.small));
}

/* the loading screen: on the menu's screen, and once more on the game's
320x240 one (shown while the map loads) */
static void draw_loading(const struct n64_menu_choice *c)
{
	char text[64];
	int width = n64_render_screen_width(), middle = n64_render_screen_height() / 2;
	int high = width >= SCREEN_W;

	if (c->campaign)
		snprintf(text, sizeof(text), "%s, %s", maps[c->map].name, difficulties[c->difficulty & 3]);
	else
		snprintf(text, sizeof(text), "%s ON %s%s", c->firefight ? "FIREFIGHT" : game_types[c->game_type].name, maps[c->map].name, setup_experimental(c) ? " / EXPERIMENTAL" : "");
	panel(0, middle - (high ? 40 : 24), width, middle + (high ? 40 : 24), 0xC0000818);
	text_centered(menu.large, width / 2, middle - (high ? 4 : 2), TEXT_BRIGHT, "LOADING");
	text_centered(menu.small, width / 2, middle + (high ? 24 : 16), TEXT_COLOR, text);
}

/* ---------- the menu */

int n64_menu_run(struct n64_menu_choice *c, const char *const *results, int result_count)
{
	static int score_index = -1;
	int screen = result_count > 0 ? SCREEN_RESULTS : (c->player_count && !c->to_title ? SCREEN_SETUP : SCREEN_TITLE);
	int row = ROW_GAME_TYPE, item = TITLE_MULTIPLAYER, setting = SETTING_CHUNKY, content = CONTENT_WEAPONS;
#ifdef HALO_N64_ONLINE
	int online_chosen = 0;
	/* (the controller that joined the game: the player's) */
	static int online_port;
	/* (testing, port.json flag "debug_online": ONLINE at once, the first
	game the Link lists joined) */
	int online_test = n64_debug_flag("debug_online");

	if (online_test)
		screen = SCREEN_ONLINE;
	/* (the player's name, for the Link) */
	name_load();
	n64_link_set_name(naming.name);
	/* (after an online game: back to ONLINE, the list asked for again) */
	if (c->to_online)
	{
		c->to_online = 0;
		c->online = 0;
		screen = SCREEN_ONLINE;
		online_test = 0;
		n64_link_list();
	}
#endif

	/* (left from the pause menu: the title, the players still joined) */
	if (c->to_title && c->firefight)
		item = TITLE_FIREFIGHT;
	c->to_title = 0;

	/* the menu at 640x480 interlaced (the game's display given back at the
	start of a game) */
	n64_render_set_menu_display(1);
	menu_load();
	settings_load();
	/* One stable name/profile plan for the live lobby and its next match. */
	n64_bots_prepare_lobby();
	/* the menu itself always at full width */
	n64_render_set_chunky(0);
	n64_render_show_counter(0);
	if (c->map < 0 || c->map >= MAP_COUNT)
		c->map = n64_menu_map_from_folder("wizard");
	if (c->map < 0)
		c->map = 0;
	if (c->weapon_set < 0 || c->weapon_set >= WEAPON_SET_COUNT)
		c->weapon_set = 0;
	c->vehicle_set = vehicle_choices[vehicle_choice(c->vehicle_set)];
	if (c->game_type < 0 || c->game_type >= GAME_TYPE_COUNT)
		c->game_type = 0;
	if (score_index < 0)
		score_index = game_types[c->game_type].default_score;
	/* (testing, "debug_cycle": the next map, started by itself after a
	second -- the settings as the test's flags have them) */
	char cycle_text[16];
	int cycle = n64_debug_text("debug_cycle", cycle_text, sizeof(cycle_text)) && c->player_count > 0;
	/* Controlled gameplay/cycle tests may request views without physical
	pads. Presence cleanup belongs only to a manually joined lobby. */
	int automated_roster = cycle || n64_debug_flag("autotest") ||
		n64_debug_text("debug_map", cycle_text, sizeof(cycle_text)) ||
		n64_debug_text("debug_players", cycle_text, sizeof(cycle_text));
	float cycle_frame = menu.frame;
	setup_normalize_bots(c, automated_roster);

	if (cycle)
	{
		c->map = (c->map + 1) % (c->firefight ? FIREFIGHT_MAP_COUNT : MAP_COUNT);
		menu.chunky = n64_debug_flag("debug_ultra_detail") ? RESOLUTION_ULTRA :
			n64_debug_flag("debug_high_detail") ? RESOLUTION_HIGH : 0;
		menu.hud_standard = !n64_debug_flag("debug_hud_detail");
		menu.terrain_detail = 0;
		debugf("n64: cycle: next map %s\n", n64_menu_map_folder(c->map));
	}
	for (;;)
	{
		int start = 0;
		int previous_screen = screen;

		menu.frame += 1.f;
		read_pads();
#ifdef HALO_N64_ONLINE
		{
			static enum n64_link_state was;
			char map[32];
			int teams, team;

			n64_link_update();
			if (n64_link_state() == N64_LINK_CONNECTED && was != N64_LINK_CONNECTED)
				n64_link_list();
			was = n64_link_state();
			/* the game the Link joined has begun: a game of the cartridge's own
			on its map, the player's unit played here and the rest drawn as the
			Link sends it (port/n64/game/n64_online_game.c) */
			if (n64_link_take_load(map, sizeof(map), &teams, &team))
			{
				int chosen = n64_menu_map_from_folder(map);

				if (chosen < 0)
				{
					debugf("n64: online: %s is not on the cartridge: leaving\n", map);
					n64_link_leave();
				}
				else
				{
					debugf("n64: online: the Link's game begins on %s (teams %d, team %d)\n", map, teams, team);
					c->online = 1;
					c->online_teams = teams;
					c->online_team = team;
					c->map = chosen;
					c->game_type = teams ? 1 : 0;
					c->firefight = 0;
					c->campaign = 0;
					c->bots = 0;
					c->weapon_set = 0;
					c->vehicle_set = N64_VEHICLES_NONE;
					c->big_head = c->paintball = 0;
					c->player_count = 1;
					c->ports[0] = online_port;
					c->teams[0] = team & 1;
					start = 1;
				}
			}
		}
#endif
		if (screen == SCREEN_RESULTS)
		{
			for (int p = 0; p < 4; p++)
			{
				if (pads[p].pressed.a || pads[p].pressed.start)
					screen = SCREEN_SETUP;
			}
		}
		else if (screen == SCREEN_TITLE)
		{
			for (int p = 0; p < 4 && screen == SCREEN_TITLE; p++)
			{
				if (pads[p].up)
					item = (item + TITLE_COUNT - 1) % TITLE_COUNT;
				if (pads[p].down)
					item = (item + 1) % TITLE_COUNT;
				if (!pads[p].pressed.start && !pads[p].pressed.a)
					continue;
				if (item == TITLE_SETTINGS)
				{
					screen = SCREEN_SETTINGS;
					setting = SETTING_CHUNKY;
					continue;
				}
				if (item == TITLE_CONTROLS)
				{
					screen = SCREEN_CONTROLS;
					menu.control_pad = p;
					continue;
				}
#ifdef HALO_N64_ONLINE
				if (item == TITLE_MULTIPLAYER)
				{
					screen = SCREEN_ONLINE;
					online_chosen = 0;
					n64_link_list();
					continue;
				}
#endif
				c->firefight = item == TITLE_FIREFIGHT;
				c->campaign = CAMPAIGN_CARTRIDGE && item == TITLE_MULTIPLAYER;
				/* Preserve Firefight on its original map set; PC maps are MP. */
				if (c->firefight && c->map >= FIREFIGHT_MAP_COUNT) c->map = 0;
				{
					/* (normal, the first time) */
					static int difficulty_chosen;

					if (DIFFICULTY_GAME(c) && !difficulty_chosen)
					{
						c->difficulty = 1;
						difficulty_chosen = 1;
					}
				}
				screen = SCREEN_SETUP;
				row = ROW_GAME_TYPE;
				/* the player who pressed is in */
				if (!c->player_count)
				{
					c->ports[0] = p;
					c->teams[0] = 0;
					c->player_count = 1;
				}
			}
		}
#ifdef HALO_N64_ONLINE
		else if (screen == SCREEN_ONLINE)
		{
			const struct n64_link_game *games;
			int count = n64_link_games(&games);

			for (int p = 0; p < 4 && screen == SCREEN_ONLINE; p++)
			{
				/* (the name's keyboard, open: its keys) */
				if (naming.open)
				{
					name_input(&pads[p]);
					continue;
				}
				/* (in a game's lobby: B leaves it) */
				if (n64_online_scores()->valid && !n64_online_scores()->in_game)
				{
					if (pads[p].pressed.b)
						n64_link_leave();
					continue;
				}
				if (pads[p].pressed.b)
				{
					screen = SCREEN_TITLE;
					continue;
				}
				if (pads[p].pressed.z)
					n64_link_list();
				/* (R: the player's name typed) */
				if (pads[p].pressed.r)
				{
					naming.open = 1;
					memcpy(naming.text, naming.name, sizeof(naming.text));
					naming.row = naming.column = 0;
					continue;
				}
				if (count)
				{
					if (pads[p].up)
						online_chosen = (online_chosen + count - 1) % count;
					if (pads[p].down)
						online_chosen = (online_chosen + 1) % count;
					if (pads[p].pressed.a && online_chosen < count)
					{
						online_port = p;
						n64_link_join(games[online_chosen].id);
					}
				}
			}
			if (online_chosen >= count)
				online_chosen = count ? count - 1 : 0;
			if (online_test && count)
			{
				debugf("n64: online test: joining %s\n", games[0].name);
				online_port = 0;
				n64_link_join(games[0].id);
				online_test = 0;
			}
		}
#endif
		else if (screen == SCREEN_TEAMS)
		{
			start = team_setup_input(c, &screen, automated_roster);
		}
		else if (screen == SCREEN_CONTENT)
		{
			for (int p = 0; p < 4 && screen == SCREEN_CONTENT; p++)
			{
				struct pad *pad = &pads[p];
				if (pad->up) content = (content + CONTENT_COUNT - 1) % CONTENT_COUNT;
				if (pad->down) content = (content + 1) % CONTENT_COUNT;
				int step = pad->left ? -1 : (pad->right || pad->pressed.a) ? 1 : 0;
				if (step && content == CONTENT_WEAPONS) c->weapon_set = (c->weapon_set + WEAPON_SET_COUNT + step) % WEAPON_SET_COUNT;
				if (step && content == CONTENT_VEHICLES)
					c->vehicle_set = vehicle_choices[(vehicle_choice(c->vehicle_set) + VEHICLE_CHOICE_COUNT + step) % VEHICLE_CHOICE_COUNT];
				if (step && content == CONTENT_FEEDBACK)
				{
					/* (ENHANCED, ORIGINAL, OFF, round) */
					static const int order[3] = {N64_IMPACT_FX_ENHANCED, N64_IMPACT_FX_ORIGINAL, N64_IMPACT_FX_OFF};
					int at = c->enhanced_fx == N64_IMPACT_FX_ORIGINAL ? 1 : c->enhanced_fx == N64_IMPACT_FX_OFF ? 2 : 0;

					c->enhanced_fx = order[(at + 3 + step) % 3];
				}
				if (step && content == CONTENT_SHIELDS) c->no_shields = !c->no_shields;
				if (step && content == CONTENT_BIG_HEAD) c->big_head = !c->big_head;
				if (step && content == CONTENT_PAINTBALL) c->paintball = !c->paintball;
				if (pad->pressed.b || pad->pressed.start || (pad->pressed.a && content == CONTENT_BACK)) screen = SCREEN_SETUP;
			}
		}
		else if (screen == SCREEN_SETTINGS)
		{
			for (int p = 0; p < 4 && screen == SCREEN_SETTINGS; p++)
			{
				struct pad *pad = &pads[p];

				if (pad->up)
					do
						setting = setting ? setting - 1 : SETTING_COUNT - 1;
					while (!SETTING_SHOWN(setting));
				if (pad->down)
					do
						setting = setting + 1 < SETTING_COUNT ? setting + 1 : 0;
					while (!SETTING_SHOWN(setting));
				/* (chunky, medium, standard, high detail, ultra detail: right
				is higher) */
				if (setting == SETTING_CHUNKY && pad->left)
					menu.chunky = resolution_step(menu.chunky, -1);
				else if (setting == SETTING_CHUNKY && (pad->right || pad->pressed.a))
					menu.chunky = resolution_step(menu.chunky, 1);
				if (setting == SETTING_HUD && menu.chunky < RESOLUTION_HIGH && (pad->left || pad->right || pad->pressed.a))
					menu.hud_standard = !menu.hud_standard;
				if (setting == SETTING_VIDEO && (pad->left || pad->right || pad->pressed.a))
					menu.standard_video = !menu.standard_video;
				if (setting == SETTING_HUD_STYLE && (pad->left || pad->right || pad->pressed.a))
					menu.hud_style = !menu.hud_style;
				if (setting == SETTING_ZOOM_SHADE && pad->left)
					menu.zoom_shade = zoom_shade_step(menu.zoom_shade, -1);
				else if (setting == SETTING_ZOOM_SHADE && (pad->right || pad->pressed.a))
					menu.zoom_shade = zoom_shade_step(menu.zoom_shade, 1);
				if (setting == SETTING_ANIMATIONS && (pad->left || pad->right || pad->pressed.a))
					menu.half_animation = !menu.half_animation;
				if (setting == SETTING_WIDESCREEN && (pad->left || pad->right || pad->pressed.a))
					menu.widescreen = !menu.widescreen;
				if (setting == SETTING_PARTICLES && (pad->left || pad->right || pad->pressed.a))
					menu.no_particles = !menu.no_particles;
				if (setting == SETTING_PROJECTILES && (pad->left || pad->right || pad->pressed.a))
					menu.projectiles = pad->left ? (menu.projectiles ? menu.projectiles - 1 : 3) :
						menu.projectiles < 3 ? menu.projectiles + 1 : 0;
				if (setting == SETTING_SHIELD_FLARE && (pad->left || pad->right || pad->pressed.a))
					menu.shield_flare = pad->left ?
						(menu.shield_flare ? menu.shield_flare - 1 : N64_SHIELD_FLARE_STANDARD) :
						menu.shield_flare < N64_SHIELD_FLARE_STANDARD ? menu.shield_flare + 1 : 0;
				if (setting == SETTING_DECALS && (pad->left || pad->right || pad->pressed.a))
					menu.no_decals = !menu.no_decals;
				if (setting == SETTING_ANTIALIAS && (pad->left || pad->right || pad->pressed.a))
					menu.antialias = !menu.antialias;
				if (setting == SETTING_STANDINS && (pad->left || pad->right || pad->pressed.a))
					menu.no_standins = !menu.no_standins;
				if (setting == SETTING_MARKERS && (pad->left || pad->right || pad->pressed.a))
					menu.no_markers = !menu.no_markers;
				if (setting == SETTING_DEDITHER && (pad->left || pad->right || pad->pressed.a))
				{
					menu.dedither = !menu.dedither;
					/* (from the next display: the game's) */
					n64_render_set_dedither(menu.dedither);
				}
				if (setting == SETTING_VIEW_MODEL && pad->left)
					menu.view_model = (menu.view_model + 3) % 4;
				else if (setting == SETTING_VIEW_MODEL && (pad->right || pad->pressed.a))
					menu.view_model = (menu.view_model + 1) % 4;
				/* (AUTO, ON, OFF) */
				if (setting == SETTING_ARMS && pad->left)
					menu.arms = (menu.arms + 2) % 3;
				else if (setting == SETTING_ARMS && (pad->right || pad->pressed.a))
					menu.arms = (menu.arms + 1) % 3;
				if (setting == SETTING_HUD_INSET && pad->left)
					menu.hud_inset = (menu.hud_inset + HUD_INSET_MAXIMUM) % (HUD_INSET_MAXIMUM + HUD_INSET_STEP);
				else if (setting == SETTING_HUD_INSET && (pad->right || pad->pressed.a))
					menu.hud_inset = (menu.hud_inset + HUD_INSET_STEP) % (HUD_INSET_MAXIMUM + HUD_INSET_STEP);
				if (setting == SETTING_COUNTER && (pad->left || pad->right || pad->pressed.a))
					menu.fps_counter = !menu.fps_counter;
				/* (AUTO, CLEAN, CRUNCHY; saved at once, as the restart note
				says a RESET applies it: libdragon writes the record's blocks
				in the background) */
				if (setting == SETTING_SOUND_QUALITY && (pad->left || pad->right || pad->pressed.a))
				{
					menu.sound_quality = (menu.sound_quality + (pad->left ? 2 : 1)) % 3;
					settings_save();
				}
				if (setting == SETTING_FIELD_OF_VIEW && pad->left)
					menu.field_of_view = menu.field_of_view <= FOV_MINIMUM ? FOV_MAXIMUM : menu.field_of_view - FOV_STEP;
				else if (setting == SETTING_FIELD_OF_VIEW && (pad->right || pad->pressed.a))
					menu.field_of_view = menu.field_of_view >= FOV_MAXIMUM ? FOV_MINIMUM : menu.field_of_view + FOV_STEP;
				if (setting == SETTING_TERRAIN && pad->left)
					menu.terrain_detail = terrain_step(menu.terrain_detail, -1);
				else if (setting == SETTING_TERRAIN && (pad->right || pad->pressed.a))
					menu.terrain_detail = terrain_step(menu.terrain_detail, 1);
				if (pad->pressed.b || pad->pressed.start || (setting == SETTING_BACK && pad->pressed.a))
					screen = SCREEN_TITLE;
			}
		}
		else if (screen == SCREEN_CONTROLS)
		{
			signed char pairs[4];
			int owner[4];

			controls_owners(pairs, owner);
			for (int p = 0; p < 4 && screen == SCREEN_CONTROLS; p++)
			{
				struct pad *pad = &pads[p];
				int *row = &menu.control_row[p];
				int step = pad->left ? -1 : (pad->right || pad->pressed.a) ? 1 : 0;

				if (pad->pressed.b || pad->pressed.start)
				{
					screen = SCREEN_TITLE;
					break;
				}
				/* (a two-controller player's second controller: its player's
				panel has its settings) */
				if (owner[p] >= 0)
					continue;
				/* (Z: the scheme drawn) */
				if (pad->pressed.z)
				{
					menu.control_pad = menu.layout_pad = p;
					screen = SCREEN_LAYOUT;
					break;
				}
				if (pad->up || pad->down || step)
					menu.control_pad = p;
				if (pad->up)
					*row = (*row + CONTROL_COUNT - 1) % CONTROL_COUNT;
				if (pad->down)
					*row = (*row + 1) % CONTROL_COUNT;
				if (step)
					n64_controls_step(p, *row, step, pad->pressed.a && !pad->left && !pad->right);
			}
		}
		else if (screen == SCREEN_LAYOUT)
		{
			/* (CONTROL STYLE: its controller steps the scheme; B, Z or START
			back to CONTROLS) */
			struct pad *pad = &pads[menu.layout_pad & 3];
			int step = pad->left ? -1 : (pad->right || pad->pressed.a) ? 1 : 0;

			if (!joypad_is_connected(menu.layout_pad & 3) || pad->pressed.b || pad->pressed.z || pad->pressed.start)
				screen = SCREEN_CONTROLS;
			else if (step)
				n64_controls_step(menu.layout_pad & 3, CONTROL_SCHEME, step, 0);
		}
		else
		{
			if (!automated_roster)
			{
				int was_joined = c->player_count > 0;
				setup_sync_players(c, automated_roster);
				if (was_joined && !c->player_count)
					screen = SCREEN_TITLE;
			}
			for (int p = 0; p < 4 && screen == SCREEN_SETUP; p++)
			{
				struct pad *pad = &pads[p];
				int slot = -1;

				if (!automated_roster && !joypad_is_connected(p))
					continue;

				for (int i = 0; i < c->player_count; i++)
				{
					if (c->ports[i] == p)
						slot = i;
				}
				if (slot < 0)
				{
					/* An unjoined pad's A always joins, on every row (but a
					two-controller player's second controller's) */
					if (pad->pressed.a && c->player_count < (c->campaign ? 1 : 4) && setup_second_controller(c, p) < 0)
					{
						c->ports[c->player_count] = p;
						c->teams[c->player_count] = c->player_count & 1;
						c->player_count++;
						setup_normalize_bots(c, 0);
						continue;
					}
					if (pad->pressed.b && !c->player_count)
						screen = SCREEN_TITLE;
					/* Join before changing the shared setup or starting. */
					continue;
				}
				else
				{
					if (pad->pressed.b)
					{
						setup_remove_player(c, slot);
						if (!c->player_count)
							screen = SCREEN_TITLE;
						continue;
					}
					if ((pad->pressed.z || pad->pressed.r) && !DIFFICULTY_GAME(c) &&
						n64_menu_game_teams(c->game_type))
					{
						screen = SCREEN_TEAMS;
						break;
					}
					/* (A on the bots' row: their skill) */
					if (pad->pressed.a && row == ROW_BOTS && !DIFFICULTY_GAME(c))
						c->bot_skill = (c->bot_skill + 1) & 3;
					if (pad->pressed.a && row == ROW_OPTIONS && !DIFFICULTY_GAME(c))
					{
						screen = SCREEN_CONTENT;
						break;
					}
				}
				if (pad->up)
					row = (row + ROW_COUNT - 1) % ROW_COUNT;
				if (pad->down)
					row = (row + 1) % ROW_COUNT;
				/* (Firefight has no score or bots rows) */
				while (DIFFICULTY_GAME(c) && (row == ROW_SCORE || row == ROW_BOTS || row == ROW_OPTIONS))
					row = (row + (pad->up ? ROW_COUNT - 1 : 1)) % ROW_COUNT;
				if (pad->left || pad->right)
				{
					int step = pad->right ? 1 : -1;

					if (row == ROW_GAME_TYPE && DIFFICULTY_GAME(c))
						c->difficulty = (c->difficulty + 4 + step) % 4;
					else if (row == ROW_GAME_TYPE)
					{
						c->game_type = (c->game_type + GAME_TYPE_COUNT + step) % GAME_TYPE_COUNT;
						score_index = game_types[c->game_type].default_score;
					}
					else if (row == ROW_MAP)
					{
						int count = c->firefight ? FIREFIGHT_MAP_COUNT : MAP_COUNT;
						c->map = (c->map + count + step) % count;
					}
					else if (row == ROW_SCORE)
						score_index = (score_index + 5 + step) % 5;
					else if (row == ROW_BOTS)
						c->bots = setup_bot_step(c->bots, step, c->player_count);
				}
				if (pad->pressed.start || (pad->pressed.a && row == ROW_START && slot >= 0))
					start = c->player_count > 0;
			}
		}
		c->score = game_types[c->game_type].scores[score_index];
		for (int i = 0; i < c->player_count; i++)
			c->colors[i] = player_colour(c, i);

		/* (the settings kept when their page is left) */
		if (screen != previous_screen && (previous_screen == SCREEN_SETTINGS || previous_screen == SCREEN_CONTROLS ||
			previous_screen == SCREEN_LAYOUT))
			settings_save();
		if (cycle && menu.frame >= cycle_frame + 30.f)
			start = 1;
		n64_render_frame_begin();
		n64_render_set_anamorphic(menu.widescreen);
		draw_scene();
		if (screen == SCREEN_RESULTS)
			draw_results(results, result_count);
		else if (screen == SCREEN_TITLE)
			draw_title(item);
#ifdef HALO_N64_ONLINE
		else if (screen == SCREEN_ONLINE && naming.open)
			draw_naming();
		else if (screen == SCREEN_ONLINE)
			draw_online(online_chosen);
#endif
		else if (start)
			draw_loading(c);
		else if (screen == SCREEN_TEAMS)
			draw_teams(c);
		else if (screen == SCREEN_CONTENT)
			draw_content(c, content);
		else if (screen == SCREEN_SETTINGS)
			draw_settings(setting);
		else if (screen == SCREEN_CONTROLS)
			draw_controls();
		else if (screen == SCREEN_LAYOUT)
			draw_layout();
		else
			draw_setup(c, row, score_index);
		n64_render_frame_end();
		if (start)
		{
			/* the game's 320x240 display back (its buffers where they were
			before the menu), the loading screen on it while the map loads */
			n64_render_set_menu_display(0);
			n64_render_frame_begin();
			n64_render_set_anamorphic(menu.widescreen);
			draw_scene();
			draw_loading(c);
			n64_render_frame_end();
			/* the game in chunky mode or not from its first frame */
			n64_render_set_chunky(menu.chunky >= RESOLUTION_HIGH ? 0 : menu.chunky);
			n64_particles_set_enabled(!menu.no_particles && c->enhanced_fx != N64_IMPACT_FX_OFF);
			n64_particles_set_enhanced(c->enhanced_fx == N64_IMPACT_FX_ENHANCED);
			n64_render_set_view_model_quality(menu.view_model);
			n64_hud_set_inset(menu.hud_inset);
			n64_render_show_counter(menu.fps_counter);
			n64_render_set_terrain_detail(menu.terrain_detail);
			/* (read at the map's load) */
			n64_render_set_standins(!menu.no_standins);
			n64_render_set_markers(!menu.no_markers);
			n64_projectiles_set_mode(menu.projectiles);
			n64_render_set_shield_flare(menu.shield_flare);
			n64_paint_set_decals(!menu.no_decals);
			n64_render_set_antialias(menu.antialias);
			n64_render_set_standard_video(menu.standard_video);
			n64_render_set_high_detail(menu.chunky == RESOLUTION_ULTRA ? N64_DETAIL_ULTRA :
				menu.chunky == RESOLUTION_HIGH ? N64_DETAIL_HIGH : 0);
			n64_render_set_hud_detail(!CAMPAIGN_CARTRIDGE && !menu.hud_standard);
			n64_hud_set_style(menu.hud_style);
			n64_hud_set_zoom_shade(menu.zoom_shade);
			/* (the system's speed, which the AUTO rows follow, measured as
			the first game starts, from the latest second of frames; kept from
			then on) */
			n64_render_slow();
			n64_render_set_arms(menu.arms);
			n64_half_animation_rate = menu.half_animation;
			n64_field_of_view = menu.field_of_view;
			/* (the measure's answer, just made, kept for SOUND QUALITY AUTO's
			rate at the next start: written with the settings if it changed) */
			menu.sound_measure = n64_render_blend_slow ? SOUND_MEASURE_SLOW : SOUND_MEASURE_FAST;
			settings_save();
			n64_render_set_anamorphic(menu.widescreen);
			/* everyone starts standing */
			for (int p = 0; p < 4; p++)
			{
				n64_controls[p].crouched = 0;
				n64_controls[p].last_buttons = 0;
			}
			n64_render_set_clear_color(0x60708C);
			menu_unload();
			n64_music_stop();
			return 1;
		}
	}
}
