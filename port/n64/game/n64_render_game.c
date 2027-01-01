/*
N64_RENDER_GAME.C

The renderer as the game sees it (render/ and rasterizer/ are left out of
the N64 build): the globals other subsystems read, with the Xbox build's
defaults, the lifecycle calls, and the frame entry points main.c calls
(render_frame, render_frame_present). The drawing itself is the N64
renderer's (port/n64/src/n64_render.c).
*/

#include "cseries.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>

#include "camera/director.h"
#include "game/game.h"
#include "game/players.h"
#include "game/player_control.h"
#include "game/local_players.h"
#include "interface/hud.h"
#include "interface/first_person_weapons.h"
#include "interface/interface.h"
#include "main/main.h"
#include "rasterizer/rasterizer.h"
#include "rasterizer/rasterizer_debug_options.h"
#include "render/render.h"
#include "objects/objects.h"
#include "objects/object_definitions.h"
#include "shaders/shader_definitions.h"
#include "units/units.h"
#include "models/model_definitions.h"
#include "items/weapon_definitions.h"
#include "items/projectiles.h"
#include "items/projectile_definitions.h"
#include "tag_files/tag_groups.h"
#include "cache/cache_files.h"
#include "memory/memory_pool.h"
#include "scenario/scenario.h"
#include "game/game_globals.h"
#include "scenario/scenario_definitions.h"
#include "items/item_definitions.h"
#include "game/game_engine.h"
#include "game/game_engine_king.h"
#include "structures/structures.h"
#include "structures/structure_bsp_definitions.h"
#include "physics/bsp3d.h"
#include "physics/collisions.h"
#include "physics/collision_bsp_definitions.h"
#include "scenario/sky_definitions.h"
#include "objects/widgets/light_volumes.h"
#include "objects/widgets/widgets.h"
#include "shaders/shaders.h"

#include "../src/n64.h"
#include "../src/n64_score_table.h"
#include "../src/n64_projectiles_module.h"
#include "n64_screen_cheat_module.h"
#include "n64_vehicle_smooth.h"

/* game_engine.c's: 0 while a game is played, 1 to 3 at its end; n64_firefight.c's */
extern long n64_game_engine_postgame_state(void);
extern int n64_firefight_active(void);


typedef char verify_render_globals_used_size[
	offsetof(struct render_globals, environment_surface_flags) == 0x430 ? 1 : -1];

/* ---------- globals (rasterizer.c) */

struct rasterizer_globals_definition rasterizer_globals =
{
	FALSE,
	0,
	0,
	{ 0 },
	0,
	0,
	{ 0 },
	{ 0 },
	{ 0 },
	{ 0, 3, 0, 0 },
	FALSE,
	FALSE, /* framerate_throttle: the N64 never outruns the display */
	FALSE,
	0,
	0,
	{ 0 },
	0.0625f,
	1024.f,
	0.01171875f,
	1024.f,
	{ 0 }
};

struct rasterizer_debug_options_definition rasterizer_debug_options =
{
	FALSE, 0, 0, 0, FALSE, FALSE,
	NONE, /* debug_model_lod */
	FALSE, FALSE,
	TRUE, TRUE, TRUE, TRUE, /* models, model_transparents, draw_first_person_weapon_first, stencil_mask */
	2,
	TRUE, TRUE, TRUE, TRUE, TRUE, TRUE, TRUE, TRUE, TRUE, TRUE, TRUE, TRUE, TRUE, TRUE, TRUE,
	TRUE, TRUE, TRUE,
	TRUE, /* dynamic_screen_geometry */
	TRUE, TRUE, TRUE, FALSE, TRUE, TRUE, TRUE,
	{ 0 },
	1.0f,
	{ 0 },
	0,
	TRUE, TRUE,
	{ 0 },
	0.0f,
	TRUE, TRUE, TRUE, FALSE, FALSE, TRUE, TRUE, TRUE, TRUE, FALSE, TRUE,
	TRUE, TRUE, FALSE, FALSE, FALSE, FALSE,
	{ 0 },
	0.4f,
	8,
	1.0f / 256.0f, /* zoffset */
	FALSE, FALSE, 0, TRUE, TRUE, TRUE, FALSE, FALSE,
	{ 0 },
	0.0f,
	1.0f,
	{ 0 },
	FALSE, FALSE,
	{ 0 },
};

real_argb_color *global_rasterizer_model_ambient_reflection_tint;

static void (*vertical_blank_callback)(unsigned long context);

/* ---------- lifecycle */

boolean rasterizer_initialize(
	void)
{
	n64_render_initialize();
	/* the logical screen the game lays its views and HUD out on; the N64
	renderer scales it to its 320x240 frame */
	rasterizer_globals.reserved04.screen_bounds.x0 = 0;
	rasterizer_globals.reserved04.screen_bounds.y0 = 0;
	rasterizer_globals.reserved04.screen_bounds.x1 = 640;
	rasterizer_globals.reserved04.screen_bounds.y1 = 480;
	rasterizer_globals.reserved04.frame_bounds.x0 = 16;
	rasterizer_globals.reserved04.frame_bounds.y0 = 12;
	rasterizer_globals.reserved04.frame_bounds.x1 = 624;
	rasterizer_globals.reserved04.frame_bounds.y1 = 468;
	rasterizer_globals.initialized = TRUE;
	return TRUE;
}

void rasterizer_dispose(void) { return; }
void rasterizer_preinitialize__fill_you_up_with_the_devils_cock(void) { return; }

void rasterizer_set_vblank_callback(
	void (*callback)(unsigned long context))
{
	vertical_blank_callback = callback;
	return;
}

/* ---------- maps */

char const *n64_loaded_map_name(void);

void render_initialize(void) { return; }
void render_dispose(void) { return; }
/* (a map changed while a game goes on, main.c main_change_map_name: the
projectiles' module given back before the next map's load, which grows the
maps' home in place) */
void render_dispose_from_old_map(void) { n64_projectiles_give_back(); }

/* debugging (port.json flag "debug_weapon=<weapon tag name>"): players
spawn with that weapon first (game_engine.c's starting equipment) */
static long debug_weapon = NONE;

static void n64_debug_starting_weapon(
	void)
{
	char name[128];

	debug_weapon = NONE;
	if (n64_debug_text("debug_weapon", name, sizeof(name)))
		debug_weapon = tag_loaded(WEAPON_DEFINITION_TAG, name);
	return;
}

long n64_debug_spawn_weapon(
	long definition_index,
	boolean first_weapon)
{
	return first_weapon && debug_weapon != NONE ? debug_weapon : definition_index;
}

/* ---------- how far the views see

The N64 draws the world to a distance that shrinks with the number of
views, into fog of the map's own colour (its first sky's outdoor fog;
nearer where Halo's own fog is opaque nearer); past it, nothing. */

#define N64_DRAW_DISTANCE_1 55.f
#define N64_DRAW_DISTANCE_2 45.f
#define N64_DRAW_DISTANCE_4 32.f
/* the fog starts at this share of the distance */
#define N64_FOG_START 0.5f

/* Maps whose sky the N64 draws (n64_render_set_sky), as Halo's looks from
the horizon up, the fog the sky's colour at the horizon. Halo's own fog is
a light haze (Blood Gulch's: pale peach, at most 40% dense, 3 to 100 units:
a fifth at the N64's 55); the N64's must be opaque at its draw distance,
where the level ends, and in that peach over a peach frame Blood Gulch
looked like a dust storm under a peach sky. Blood Gulch's sky, "clear
afternoon": a dome whose colour is a radial gradient seen from above -- deep
blue overhead, (0, 0, 143), to pale blue at the rim, (180, 202, 224), the
radius the cosine of the height -- under light grey puffy clouds; here each
stop is a third of the way to the clouds' colour. The fog starts later than
elsewhere: the valley's middle distance clear, as in Halo */
static const struct n64_sky
{
	const char *map;
	unsigned long colors[N64_SKY_STOPS];
	real fog_start;
} n64_skies[] = {
	{"bloodgulch", {0xBBCCDD, 0xADC1DA, 0x90AAD3, 0x778CC6, 0x474AB1}, 0.6f},
};

static struct
{
	unsigned long color;
	real opaque_distance;
	real start;
	/* Halo's own, for a level with its far hills: its colour, where it starts
	and where it would be opaque, as dense as it grows */
	unsigned long halo_color;
	real halo_start, halo_end;
} n64_fog;

static void n64_fog_for_new_map(
	void)
{
	struct sky *sky = global_scenario_get() ? scenario_get_sky(0) : NULL;
	char line[128];
	int i;

	n64_fog.color = 0x60708C;
	n64_fog.opaque_distance = 0.f;
	n64_fog.start = N64_FOG_START;
	n64_fog.halo_color = n64_fog.color;
	n64_fog.halo_start = 1000.f;
	n64_fog.halo_end = 2000.f;
	n64_render_set_sky(NULL);
	if (sky)
	{
		real_rgb_color const *color = &sky->outdoor_fog.color;
		unsigned long r = (unsigned long)(PIN(color->red, 0.f, 1.f) * 255.f);
		unsigned long g = (unsigned long)(PIN(color->green, 0.f, 1.f) * 255.f);
		unsigned long b = (unsigned long)(PIN(color->blue, 0.f, 1.f) * 255.f);

		/* (a black one too: a sky whose fog is black or near black is
		space -- Derelict's, with no fog at all, and Boarding Action's --
		whose open sky and windows the default grey filled; the distance
		fades to it too. Custom Edition keeps v0.8.0's rule: such a sky
		the default grey, Rainbow Road black by name below) */
#ifdef HALO_N64_CUSTOM_MAPS
		if (r + g + b > 48)
#endif
			n64_fog.color = (r << 16) | (g << 8) | b;
		n64_fog.halo_color = (r << 16) | (g << 8) | b;
		if (sky->outdoor_fog.maximum_density > 0.f && sky->outdoor_fog.opaque_distance > sky->outdoor_fog.start_distance)
		{
			n64_fog.halo_start = sky->outdoor_fog.start_distance;
			n64_fog.halo_end = n64_fog.halo_start +
				(sky->outdoor_fog.opaque_distance - n64_fog.halo_start) / PIN(sky->outdoor_fog.maximum_density, 0.01f, 1.f);
		}
		if (sky->outdoor_fog.maximum_density >= 1.f && sky->outdoor_fog.opaque_distance > 1.f)
			n64_fog.opaque_distance = sky->outdoor_fog.opaque_distance;
		snprintf(line, sizeof(line), "n64: fog %06lx (Halo's: density %.2f, %.1f to %.1f)", n64_fog.color,
			sky->outdoor_fog.maximum_density, sky->outdoor_fog.start_distance, sky->outdoor_fog.opaque_distance);
		n64_log(line);
	}
	for (i = 0; i < (int)NUMBEROF(n64_skies); i++)
	{
		if (!strcmp(n64_loaded_map_name(), n64_skies[i].map))
		{
			n64_fog.color = n64_skies[i].colors[0];
			n64_fog.start = n64_skies[i].fog_start;
			n64_render_set_sky(n64_skies[i].colors);
		}
	}
#ifdef HALO_N64_PC_EXPANSION
	/* (Gephyrophobia's walls are near black in Halo, whose haze there is at
	most a tenth of its colour: that colour whole, a night blue, was a bright
	edge over the mist in its pit) */
	if (!strcmp(n64_loaded_map_name(), "gephyrophobia"))
		n64_fog.color = 0x07070C;
#endif
#ifdef HALO_N64_CUSTOM_MAPS
	/* (a map named rainbow_road, Custom Edition's Rainbow Road, in space:
	its sky is a model of stars on black, which the N64 does not draw, and
	it has no fog, which gave it the default grey: black fog instead, and
	so a black clear colour, with no sky drawn over it. Not The Pillar of
	Autumn (Space): its hull is nearly black as converted, and only the
	grey outlines it) */
	if (!strcmp(n64_loaded_map_name(), "rainbow_road"))
		n64_fog.color = 0x000000;
#endif
}

static void n64_fog_for_views(
	short view_count)
{
	real distance = view_count <= 1 ? N64_DRAW_DISTANCE_1 : view_count == 2 ? N64_DRAW_DISTANCE_2 :
		N64_DRAW_DISTANCE_4;

	if (n64_fog.opaque_distance > 0.f && n64_fog.opaque_distance < distance)
		distance = n64_fog.opaque_distance;
	n64_render_set_fog(n64_fog.color, distance * n64_fog.start, distance);
	n64_render_set_horizon_fog(n64_fog.halo_color, n64_fog.halo_start, n64_fog.halo_end);
}

/* the dots' colours found, by projectile definition (n64_projectile_dot_color;
cleared at each map's load: a definition's index is its map's) */
#define N64_DOT_COLORS 16
static struct
{
	long definition;
	unsigned long color;
} n64_dot_colors[N64_DOT_COLORS];

/* the light of a charged plasma pistol in this map (charge_glow), or NONE */
static long n64_charge_light = NONE;
/* its charged shot (n64_projectiles_module.h) */
long n64_charged_shot = NONE;
/* this map's plasma grenades (projectiles), and the colours of their stars
(find_grenades) */
#define MAXIMUM_GRENADES 4
static struct { long definition_index; unsigned long color; } n64_grenades[MAXIMUM_GRENADES];
static short n64_grenade_count;
static __attribute__((noinline)) void find_grenades(void);

/* A view's eye in the level. Halo's search for its cluster goes down the BSP from
the top, and whether the eye stands free goes down again: some 10 to 20 nodes and
planes, few of them in the cache. Here a walk keeps its room: how near it came to
a plane, or to NEAR_REACH from one. As long as the eye has gone less than that
from there, each step of the walk is the same, and so is the answer */
static struct eye_place
{
	float eye[3], room; /* (0: not known) */
	short bsp_index, cluster;
	boolean inside; /* not in the solid */
	boolean open; /* eye_open, with a place and room of its own */
	float open_eye[3], open_room;
} eye_places[MAXIMUM_WINDOWS];

void render_initialize_for_new_map(
	void)
{
	extern short player_spawn_count;
	short i;

	/* (nobody acts before the map's first frame is shown) */
	n64_input_blocked = N64_INPUT_LOADING;
	for (i = 0; i < N64_DOT_COLORS; i++)
		n64_dot_colors[i].definition = NONE;
	/* (the round's start, its first ticks before its first picture:
	n64_game.c) */
	{
		extern void n64_game_round_begin(void);

		n64_game_round_begin();
	}
	/* (the loading screen between the level's setup steps: n64_loading.c) */
	n64_loading_step(0.58f);
	/* (SCREEN CHEAT's module, with the map and before the level's models:
	n64_screen_cheat_stub.c) */
	n64_screen_cheat_map_begin();
	n64_vehicle_smooth_new_map();
	memset(eye_places, 0, sizeof(eye_places));
	n64_fog_for_new_map();
	/* Keep room for the held weapon and player models on the largest maps,
	using the existing lighter geometry/model set under the 8 MiB ceiling. */
	n64_render_set_players(player_spawn_count);
	n64_render_load_level(n64_loaded_map_name(), player_spawn_count > 2 || n64_heap_free() < 1024 * 1024);
	n64_loading_step(0.64f);
	n64_hud_set_map(n64_loaded_map_name());
	n64_loading_step(0.67f);
	n64_particles_load(n64_loaded_map_name());
	n64_debug_starting_weapon();
	n64_charge_light = tag_loaded('ligh', "weapons\\plasma rifle\\overcharge");
	n64_charged_shot = tag_loaded('proj', "weapons\\plasma rifle\\charged bolt");
	find_grenades();
	n64_loading_step(N64_LOAD_SETUP_PROGRESS);
	return;
}

/* ---------- objects */

/* the eye's potentially visible set, for the objects in a view */
static unsigned long const *n64_view_clusters;
static short n64_view_cluster_count;

/* every visible object but the viewer's own body (the view is first person) */
/* the frame's drawable objects, gathered once for all its views (each view
walked every object and looked up its definition, model and owner again).
The most that a match has had: 279 (Ice Fields, 4 players, 8 bots), of the 512
that a map can have */
#define MAXIMUM_FRAME_OBJECTS 320

/* the shield's flare (SHIELD FLARE): a biped whose object modifier shader
is a plasma one glows through it, as Halo draws its shield after a hit --
its strength one of the biped's own functions (the cyborg's B out: recent
shield damage, mapped by x^0.25), its colour the shader's perpendicular
colour times its brightness. None once the shield empties (damage.c zeroes
the recent damage at once; the function may follow a tick later). The
shader's fields, after its 0x28-byte header (Halo's
shader_transparent_plasma): intensity source (0 none, 1 to 4 A to D out),
perpendicular brightness, perpendicular colour */
#define PLASMA_INTENSITY_SOURCE 0x2C
#define PLASMA_PERPENDICULAR_BRIGHTNESS 0x60
#define PLASMA_PERPENDICULAR_COLOR 0x64

static unsigned char shield_flare_of(struct object_datum const *object, struct object_definition const *definition)
{
	struct tag_reference const *shader = &definition->object.modifier_shader;
	char const *plasma;
	real value;
	short source;

	if (shader->index == NONE || shader->group_tag != 'spla' || !(object->object.current_shield_damage > 0.f))
		return 0;
	plasma = (char const *)tag_get(SHADER_DEFINITION_TAG, shader->index);
	source = *(short const *)(plasma + PLASMA_INTENSITY_SOURCE);
	if (source < 1 || source > 4)
		return 0;
	value = object->object.outgoing_function_values[source - 1];
	return value > 0.f ? (unsigned char)PIN(value * 255.f + 0.5f, 1.f, 255.f) : 0;
}

/* 0xRRGGBB of a colour whose parts run from 0 to 1 */
static unsigned long packed_color(real red, real green, real blue)
{
	return ((unsigned long)PIN(red * 255.f + 0.5f, 0.f, 255.f) << 16) |
		((unsigned long)PIN(green * 255.f + 0.5f, 0.f, 255.f) << 8) |
		(unsigned long)PIN(blue * 255.f + 0.5f, 0.f, 255.f);
}

/* (its colour, 0xRRGGBB, looked up where a view draws it: only a flaring
body's, nothing kept) */
static unsigned long shield_flare_color(long object_index)
{
	struct object_definition const *definition = object_definition_get(object_get(object_index)->definition_index);
	struct tag_reference const *shader = &definition->object.modifier_shader;
	char const *plasma;
	real_rgb_color const *rgb;
	real brightness;

	if (shader->index == NONE || shader->group_tag != 'spla')
		return 0xFF8B3E;
	plasma = (char const *)tag_get(SHADER_DEFINITION_TAG, shader->index);
	brightness = *(real const *)(plasma + PLASMA_PERPENDICULAR_BRIGHTNESS);
	rgb = (real_rgb_color const *)(plasma + PLASMA_PERPENDICULAR_COLOR);
	/* (a value that is not a number: none of it) */
	if (!isfinite(brightness) || !isfinite(rgb->red) || !isfinite(rgb->green) || !isfinite(rgb->blue))
		return 0xFF8B3E;
	brightness = PIN(brightness, 0.f, 1.f);
	return packed_color(rgb->red * brightness, rgb->green * brightness, rgb->blue * brightness);
}

/* A Covenant shield's colour now (a shield stand's, a Jackal's), 0xRRGGBB, as
their shader mixes it in Halo: the object's third change colour -- the
stand's, or the Jackal's by its rank -- toward red by the object's first
function, its recent shield damage: full at a hit, gone in 2 seconds. The
renderer asks for it as it queues the shield's batches, so an object
without one costs nothing (n64_render.c, MATERIAL_SHIELD). Not an object of
this game's (0, or an online game's key, n64_online.c): the stand's */
unsigned long n64_shield_color(unsigned long object_index)
{
	struct object_datum const *object = object_index ? object_try_and_get((long)object_index) : NULL;
	real_rgb_color const *color;
	real hit;

	if (!object)
		return 0x7547FE;
	color = &object->object.outgoing_change_colors[_object_change_color_c];
	hit = object->object.outgoing_function_values[0];
	/* (a value that is not a number: no hit) */
	hit = isfinite(hit) ? PIN(hit, 0.f, 1.f) : 0.f;
	return packed_color(color->red + (1.f - color->red) * hit, color->green * (1.f - hit), color->blue * (1.f - hit));
}

/* (each in lines of the data cache of its own, 16 bytes each: its center and
radius, all that a view's first look reads, are one: n64_render_sift) */
static struct __attribute__((aligned(16))) frame_object
{
	long object_index;
	long ultimate_parent;
	short cluster;
	/* SCREEN CHEAT (n64_screen_cheat_stub.c): a living player's body or what
	it holds, which no view draws (only its cluster kept, to count it seen
	where a view would have shown it) */
	short hidden;
	/* (it has widgets: a flag's cloth, widgets.c) */
	signed char widgets;
	/* a weapon's attachment that glows with its charge (charge_glow), a plasma
	grenade's star (0), or NONE */
	signed char glow;
	/* drawn moved: its vehicle's motion this frame (n64_vehicle_smooth.c;
	0: none) and its rule -- kept here, beside the n64_object, in room the
	struct had spare */
	signed char motion, motion_group;
	struct n64_object n64;
} frame_objects[MAXIMUM_FRAME_OBJECTS];
static short frame_object_count;
/* a bit for each slot of the object table that had an entry in the last list,
and whether an object found that list full: then entries have changed places */
static unsigned long frame_objects_had[MAXIMUM_OBJECTS_PER_MAP / 32];
static boolean frame_objects_full;
/* whose marks are taken away next (gather_frame_objects) */
static unsigned long frame_objects_turn;
/* the frame's objects (a bit each) that are projectiles whose model had no
room in the view drawn last: their dots (n64_projectile_dot_next) */
static unsigned long frame_object_dots[MAXIMUM_FRAME_OBJECTS / 32];
/* those of them that a star stands for, if its module is still in when they are
drawn (grenade_star) */
static unsigned long frame_object_lit[MAXIMUM_FRAME_OBJECTS / 32];
/* this frame's plasma grenades, as bits too: a view's first look
(n64_render_sift) goes by the models, and a grenade's star shows where its
model is too far to be drawn */
static unsigned long frame_object_stars[MAXIMUM_FRAME_OBJECTS / 32];
static long frame_objects_frame = -1;
/* (the frame's objects to gather again for its later views: the projectiles'
module was given back while the frame's objects were drawn, so the models it
left out for their glows are drawn) */
static unsigned char frame_objects_stale;

void n64_render_gather_again(void)
{
	frame_objects_stale = 1;
}

/* Match the translucent camouflage fallback without inventing refraction.
The native unit property already fades in/out and responds to damage. */
static unsigned char camouflage_opacity(float camouflage)
{
	if (!isfinite(camouflage) || camouflage <= 0.f) return 255;
	if (camouflage > 1.f) camouflage = 1.f;
	return (unsigned char)((1.f - 0.92f * camouflage) * 255.f + 0.5f);
}

static struct unit_datum *object_tint_unit(struct object_datum *object)
{
	/* A rider keeps its own armour colour and camouflage. A held weapon
	inherits both from the rider, even when the vehicle is its root. */
	for (int depth = 0; object && depth < 16; depth++)
	{
		if (TEST_FLAG(_object_mask_unit, object->object.type))
			return (struct unit_datum *)object;
		if (object->object.parent_object_index == NONE) break;
		object = object_try_and_get(object->object.parent_object_index);
	}
	return NULL;
}

/* (a model tag added to the list once, if there is room) */
static int world_model_add(
	short *tags,
	int count,
	int most,
	long definition_index)
{
	struct object_definition *definition;
	short tag;
	int k;

	if (definition_index == NONE)
		return count;
	definition = object_definition_get(definition_index);
	if (definition->object.model.index == NONE)
		return count;
	tag = (short)DATUM_INDEX_TO_ABSOLUTE_INDEX(definition->object.model.index);
	for (k = 0; k < count && tags[k] != tag; k++)
		;
	if (k == count && count < most)
		tags[count++] = tag;
	return count;
}

/* the model tags of the map at its start, each tag once, at most most of
them; how many (n64_render.c, the display's choices): every object in the
world now (the map's scenery, machines, vehicles, weapons and equipment
placed, and the players' and the bots' units and what they carry, which
exist at the map's first frame, where the display is chosen), and every
item of each item collection the game type spawns from (the netgame
equipment), not only the one it drew: the game picks a collection's item
at random, so the objects alive at the first frame differ from start to
start (on Danger Canyon a spawn point gave the overshield on some starts
and the active camouflage on others, 25 KB of models apart), and the
choice must not */
int n64_render_game_world_models(
	short *tags,
	int most)
{
	struct object_iterator iterator;
	struct object_datum *object;
	struct scenario *scenario = global_scenario_try_and_get();
	int count = 0;

	object_iterator_new(&iterator, _object_mask_all, 0);
	while ((object = object_iterator_next(&iterator)) != NULL)
		count = world_model_add(tags, count, most, object->definition_index);
	for (short e = 0; scenario && game_engine && e < scenario->netgame_equipment.count; e++)
	{
		struct scenario_netgame_equipment *equipment =
			TAG_BLOCK_GET_ELEMENT(&scenario->netgame_equipment, e, struct scenario_netgame_equipment);
		struct item_collection_definition *collection;

		if (equipment->item_collection.index == NONE ||
			!match_game_type(game_engine->type, NUMBEROF(equipment->game_type), equipment->game_type))
			continue;
#ifdef HALO_N64_PC_EXPANSION
		if ((equipment->flags & N64_PC_EQUIPMENT_FLAG) && !n64_game_pc_equipment_enabled())
			continue;
#endif
		collection = tag_get(ITEM_COLLECTION_DEFINITION_TAG, equipment->item_collection.index);
		for (long p = 0; p < collection->permutations.count; p++)
			count = world_model_add(tags, count, most,
				TAG_BLOCK_GET_ELEMENT(&collection->permutations, p, struct item_permutation_definition)->item.index);
	}
	return count;
}

/* (n64_render.c mist_feet_record: a body's shins and feet and what is up in them
at rest, from the model's pose at rest; -1: it has none. key: its
n64_object.key. Asked for once a level) */
void n64_render_body_feet(
	unsigned long key,
	struct n64_foot_node nodes[2][2])
{
	struct model *model = model_definition_get(object_definition_get(object_get((long)key)->definition_index)->object.model.index);
	short n, side, part;

	for (side = 0; side < 2; side++)
	{
		nodes[side][0].node = nodes[side][1].node = -1;
		for (n = 0; n < model->nodes.count; n++)
		{
			struct model_node const *foot = TAG_BLOCK_GET_ELEMENT(&model->nodes, n, struct model_node);

			if (!strcmp(foot->name, side ? "bip01 r foot" : "bip01 l foot") && foot->parent_node_index != NONE)
			{
				nodes[side][0].node = foot->parent_node_index;
				nodes[side][1].node = n;
			}
		}
		for (part = 0; part < 2 && nodes[side][1].node != -1; part++)
		{
			/* (from the model at rest into the node: turned back, up is its
			third axis) */
			real_matrix4x3 const *rest = &TAG_BLOCK_GET_ELEMENT(&model->nodes, nodes[side][part].node, struct model_node)->runtime_default_inverse_matrix;
			float *up = nodes[side][part].up;

			up[0] = rest->up.i, up[1] = rest->up.j, up[2] = rest->up.k;
			up[3] = -(rest->position.x * up[0] + rest->position.y * up[1] + rest->position.z * up[2]);
		}
	}
}

/* this map's plasma grenades, found with it. Known by what makes them --
the fuse runs when it lies still, and it has a light and no contrail (a frag
grenade's fuse runs from its first bounce) -- so a custom map's are found too,
and drawn in their light's colour (its upper bound, 72 bytes into the tag, alpha
first): blue where a map's is */
static __attribute__((noinline)) void find_grenades(
	void)
{
	struct tag_iterator iterator;
	long index;

	n64_grenade_count = 0;
	tag_iterator_new(&iterator, PROJECTILE_DEFINITION_TAG);
	while (n64_grenade_count < MAXIMUM_GRENADES && (index = tag_iterator_next(&iterator)) != NONE)
	{
		struct projectile_definition const *definition = projectile_definition_get(index);
		struct tag_block const *attachments = &definition->object.attachments;
		unsigned long color = 0;
		short i;

		/* (2: when at rest) */
		for (i = 0; definition->projectile.detonation_timer_starts == 2 && i < attachments->count; i++)
		{
			struct tag_reference const *type = &TAG_BLOCK_GET_ELEMENT(attachments, i, struct object_attachment_definition)->type;

			if (type->group_tag == 'cont')
			{
				color = 0;
				break;
			}
			if (type->group_tag == 'ligh' && type->index != NONE)
			{
				real const *bound = (real const *)((char const *)tag_get('ligh', type->index) + 76);

				color = n64_projectile_rgb(bound[0], bound[1], bound[2]);
			}
		}
		if (color)
		{
			n64_grenades[n64_grenade_count].definition_index = index;
			n64_grenades[n64_grenade_count++].color = color;
		}
	}
}

/* the colour of a plasma grenade's star; 0: the projectile is none */
static unsigned long grenade_color(
	long definition_index)
{
	short i;

	for (i = 0; i < n64_grenade_count; i++)
		if (n64_grenades[i].definition_index == definition_index)
			return n64_grenades[i].color;
	return 0;
}

/* the attachment of a weapon that glows with its charge -- the plasma pistol's
overcharge, a light in Halo, whose flare n64_weapon_details.c draws -- while it
charges, else NONE: *charge, the weapon's function it grows with */
static short charge_glow(
	struct object_datum const *weapon,
	real *charge)
{
	struct object_definition const *definition;
	short i;

	if (n64_charge_light == NONE)
		return NONE;
	definition = object_definition_get(weapon->definition_index);
	for (i = 0; i < definition->object.attachments.count; i++)
	{
		struct object_attachment_definition const *attachment = TAG_BLOCK_GET_ELEMENT(
			&definition->object.attachments, i, struct object_attachment_definition);
		short function = attachment->primary_scale_function_reference - 1;

		if (attachment->type.index == n64_charge_light && function >= 0 && function < NUMBER_OF_OUTGOING_OBJECT_FUNCTIONS &&
			(*charge = weapon->object.outgoing_function_values[function]) > 0.f)
			return i;
	}
	return NONE;
}

/* whether a weapon has such an attachment at all */
static __attribute__((noinline)) boolean weapon_can_glow(
	struct object_datum const *weapon)
{
	struct object_definition const *definition;
	short i;

	if (n64_charge_light == NONE)
		return FALSE;
	definition = object_definition_get(weapon->definition_index);
	for (i = 0; i < definition->object.attachments.count; i++)
		if (TAG_BLOCK_GET_ELEMENT(&definition->object.attachments, i, struct object_attachment_definition)->type.index == n64_charge_light)
			return TRUE;
	return FALSE;
}

/* the glow of a weapon or a projectile (frame_object.glow), the frame's next
object. (The glows' functions stand by themselves: what is drawn each frame
stays on its place in the instruction cache, port/n64/order) */
static __attribute__((noinline)) signed char object_glow(
	struct object_datum const *object)
{
	real charge;

	if (object->object.type == _object_type_weapon)
		return (signed char)charge_glow(object, &charge);
	if (!grenade_color(object->definition_index))
		return NONE;
	frame_object_stars[frame_object_count >> 5] |= 1UL << (frame_object_count & 31);
	return 0;
}

/* a full list: the scenery or device last in it goes for anything else (a map's
scenery takes the object table's first places, so what was left out was a body,
a dropped weapon or a shot). FALSE where the object is one itself, or none is
in it */
static __attribute__((cold, noinline)) boolean frame_objects_make_place(
	struct object_datum const *object)
{
	static long said = NONE;
	int i = MAXIMUM_FRAME_OBJECTS, last = MAXIMUM_FRAME_OBJECTS - 1;

	/* (said once in sixty frames) */
	if (said == NONE || render.frame_index - said >= 60)
	{
		said = render.frame_index;
		n64_log("n64: frame objects full: scenery is not drawn");
	}
	if (TEST_FLAG(_object_mask_scenery | _object_mask_device, object->object.type))
		return FALSE;
	do
	{
		if (--i < 0)
			return FALSE;
	} while (!TEST_FLAG(_object_mask_scenery | _object_mask_device, object_get(frame_objects[i].object_index)->object.type));
	/* (the last one into its place, with its star) */
	frame_objects[i] = frame_objects[last];
	if (frame_object_stars[last >> 5] & (1UL << (last & 31)))
		frame_object_stars[i >> 5] |= 1UL << (i & 31);
	frame_object_stars[last >> 5] &= ~(1UL << (last & 31));
	frame_object_count--;
	return TRUE;
}

/* where the object is: its bounding sphere */
static __inline__ __attribute__((always_inline)) void frame_object_place(
	struct n64_object *n64,
	struct object_datum const *object)
{
	n64->center[0] = object->object.bounding_sphere_center.x;
	n64->center[1] = object->object.bounding_sphere_center.y;
	n64->center[2] = object->object.bounding_sphere_center.z;
	n64->radius = object->object.bounding_sphere_radius + (n64->head_node >= 0 ? 0.35f : 0.f);
	/* (a beam emitter's own sphere, 50 units, is its base's: its pulse
	rises 1,089 units, and Halo culls it by its render sphere) */
	if (n64_render_long_models && n64_render_model_long(n64->model_tag_index))
		n64->radius = MAX(n64->radius, object_definition_get(object->definition_index)->object.render_bounding_radius);
}

/* the first slot of the object table, from the given one on, for which the last
list's answer does not stand; entries: how many of those before it have one */
static __attribute__((noinline)) int frame_objects_standing(
	int absolute_index,
	int object_count,
	int *entries)
{
	int count = 0;

	while (absolute_index < object_count)
	{
		unsigned long const stands = n64_objects_listed[absolute_index >> 5];
		unsigned long had = frame_objects_had[absolute_index >> 5];
		unsigned long bit = 1UL << (absolute_index & 31);

		if (stands == 0xFFFFFFFFUL && bit == 1 && absolute_index + 32 <= object_count)
		{
			/* (32 at once: how many bits are set) */
			had -= had >> 1 & 0x55555555UL;
			had = (had & 0x33333333UL) + (had >> 2 & 0x33333333UL);
			had = (had + (had >> 4)) & 0x0F0F0F0FUL;
			had += had >> 8;
			count += (had + (had >> 16)) & 0x3F;
			absolute_index += 32;
			continue;
		}
		for (; bit && absolute_index < object_count; bit <<= 1, absolute_index++)
		{
			if (!(stands & bit))
			{
				*entries = count;
				return absolute_index;
			}
			count += (had & bit) != 0;
		}
	}
	*entries = count;
	return object_count;
}

static __inline__ __attribute__((always_inline)) void frame_objects_had_set(
	short absolute_index,
	boolean had)
{
	unsigned long *bits = &frame_objects_had[absolute_index >> 5];

	*bits = (*bits & ~(1UL << (absolute_index & 31))) | (unsigned long)had << (absolute_index & 31);
}

/* The list of a picture is made where the last one's stands. Nearly all of it
is the same again: a map's scenery and what lies on the ground come in the
order of the object table, so an object finds its entry of the last picture at
its place. What an entry holds by the object's definition, its type and its
place in memory cannot change while it is the same object (object_index, with
its identifier) at the same address (region_permutations, a part of its datum):
that is left as it is, and the definition, the model and the tag table are not
read. All the rest is written anew.

And where an object lies or stands by itself, with nothing on it, all of its
entry is right until one of few things changes it, and so it is where a slot of
the table has no object to draw: then not even the object is looked at
(n64_objects_listed, objects.h, and frame_objects_had). That holds as long as
its entry is at the same place in the list, no object has moved in memory and
the last list was not full. For that an object may have one entry only, so those
past the list's end are given up.

Should a place forget to take the mark away, the answer would stay wrong for as
long as the object stands. So each picture takes the marks of 32 slots away, in
turn: every slot is asked again within MAXIMUM_OBJECTS_PER_MAP / 32 pictures (16,
about half a second at 30 a second).

On a new map and when a saved game is loaded an object can have an old one's
index and address: no entry is kept then (n64_render_forget_objects). */
static void gather_frame_objects(
	void)
{
	short const object_count = object_header_data->count;
	short const last_count = frame_object_count;
	static unsigned long moves;
	/* how many entries the last list had before this object's (after a full list
	or a move in memory: a number that no count is) */
	int last = frame_objects_full || moves != n64_memory_pool_moves ? -2 * MAXIMUM_OBJECTS_PER_MAP : 0;
	short absolute_index, count = 0;

	moves = n64_memory_pool_moves;
	/* (32 slots in turn: no answer is trusted for long) */
	n64_objects_listed[frame_objects_turn++ % NUMBEROF(n64_objects_listed)] = 0;
	frame_object_count = 0;
	frame_objects_full = FALSE;
	frame_objects_frame = render.frame_index;
	frame_objects_stale = 0;
	if (player_data->actual_count > 12)
		n64_render_many_players();
	csmemset(frame_object_stars, 0, sizeof(frame_object_stars));
	/* (OFF: one test, no flare looked up) */
	int shield_flare = n64_render_shield_flare() != N64_SHIELD_FLARE_OFF;
	for (absolute_index = 0; ; frame_objects_had_set(absolute_index, frame_object_count != count), absolute_index++)
	{
		struct object_header_datum const *header;
		unsigned long *listed;
		unsigned long bit;
		int entries;
		struct object_datum *object;
		struct frame_object *entry;
		struct n64_object *n64;
		struct unit_datum *tint_unit;
		long object_index;
		short type;
		boolean kept, alone;

		/* (those whose entry is where it was, and right, or that have none) */
		if (frame_object_count == last)
		{
			absolute_index = frame_objects_standing(absolute_index, object_count, &entries);
			frame_object_count += entries;
			last += entries;
		}
		if (absolute_index >= object_count)
			break;
		header = (struct object_header_datum const *)object_header_data->data + absolute_index;
		listed = &n64_objects_listed[absolute_index >> 5];
		bit = 1UL << (absolute_index & 31);
		last += (frame_objects_had[absolute_index >> 5] & bit) != 0;
		count = frame_object_count;
		/* (shown: the object's own mark, _object_invisible_bit, is the other
		side of this one, object_set_visibility) */
		if (!header->identifier || !TEST_FLAG(header->flags, _object_header_visible_bit))
		{
			*listed |= bit;
			continue;
		}
		object = header->datum;
		object_index = DATUM_INDEX_NEW(absolute_index, header->identifier);
		type = header->type;
		entry = &frame_objects[MIN(frame_object_count, MAXIMUM_FRAME_OBJECTS - 1)];
		n64 = &entry->n64;
		kept = entry->object_index == object_index && n64->region_permutations == object->object.region_permutations;
		if (kept && (*listed & bit))
		{
			frame_object_count++;
			continue;
		}
		if (!kept && object_definition_get(object->definition_index)->object.model.index == NONE)
		{
			*listed |= bit;
			continue;
		}
		/* (a projectile whose model is only a glow -- a needle's, added to
		the picture in Halo, solid and dark here -- is drawn by the
		projectiles' module's glow, moving or stuck, where the frame has
		room for its glow; else its model is drawn) */
		if (type == _object_type_projectile && n64_projectiles_entry &&
			n64_projectiles_entry->hides_model(object_index, object->definition_index))
			continue;
		if (frame_object_count == MAXIMUM_FRAME_OBJECTS)
		{
			frame_objects_full = TRUE;
			if (!frame_objects_make_place(object))
				continue;
			kept = FALSE;
		}
		/* (drawn where the game keeps it unless n64_vehicle_smooth_object says) */
		entry->motion = 0;
		alone = object->object.parent_object_index == NONE;
		/* (what stood or lay by itself in the last picture, too: only this can
		have changed) */
		if (kept && alone && entry->ultimate_parent == object_index && !TEST_FLAG(_object_mask_unit | _object_mask_projectile, type))
		{
			entry->cluster = object->object.location.cluster_index;
			entry->widgets = object->object.first_widget_index != NONE;
			if (type == _object_type_weapon)
				entry->glow = object_glow(object);
			frame_object_place(n64, object);
			if (object->object.first_child_object_index != NONE)
				n64_render_object_tree(n64, (unsigned long)object_index);
			/* (it has no widget and no glow, and can get none: a widget comes
			with its object, a glow with a weapon that has a charge's light) */
			else if (!entry->widgets && (type != _object_type_weapon || !weapon_can_glow(object)))
				*listed |= bit;
			frame_object_count++;
			continue;
		}
		/* (an object without a parent is its own: object_get_ultimate_parent
		would look it up to find that out) */
		entry->ultimate_parent = alone ? object_index : object_get_ultimate_parent(object_index);
		entry->cluster = object->object.location.cluster_index;
		entry->widgets = object->object.first_widget_index != NONE;
		entry->glow = TEST_FLAG(_object_mask_weapon | _object_mask_projectile, type) ? object_glow(object) : NONE;
		entry->hidden = n64_screen_cheat && n64_screen_cheat_hidden_object(object);
		if (!kept)
		{
			struct object_definition const *definition = object_definition_get(object->definition_index);
			struct model const *model = model_definition_get(definition->object.model.index);

			entry->object_index = object_index;
			n64->key = (unsigned long)object_index;
			n64->region_permutations = object->object.region_permutations;
			n64->region_count = MAXIMUM_REGIONS_PER_OBJECT;
			n64->model_tag_index = (short)DATUM_INDEX_TO_ABSOLUTE_INDEX(definition->object.model.index);
			n64->node_count = (short)model->nodes.count;
			n64->least_pixels = (unsigned char)PIN(model->detail_cutoff_pixels[0], 0.f, 255.f);
			/* (not asked for with object_get_node_matrices: a device's pose that
			waits is made only when a view shows it, n64_object_pose_wanted. The
			matrices are made with the object and keep their place in it,
			object_header_block_allocate) */
			n64->node_matrices = (const float *)((byte *)object + object->object.node_matrices.offset);
			n64->obstacle_definition = TEST_FLAG(_object_mask_scenery | _object_mask_device, type) &&
				definition->object.collision_model.index != NONE ?
				(unsigned short)(DATUM_INDEX_TO_ABSOLUTE_INDEX(object->definition_index) + 1) : 0;
			n64->lowest = type == _object_type_projectile;
			n64->biped = type == _object_type_biped;
			/* (of scenery, devices and the rest: below) */
			n64->tier = definition->object.collision_model.index != NONE ? N64_TIER_OBSTACLE : N64_TIER_DECORATION;
		}
		/* (a hidden body whose shield was hit is gathered whole: every view
		draws its flare alone, as Halo shows a camouflaged player's) */
		n64->flare = shield_flare && type == _object_type_biped ?
			shield_flare_of(object, object_definition_get(object->definition_index)) : 0;
		if (entry->hidden && !n64->flare)
		{
			frame_object_count++;
			continue;
		}
		/* the model's tier: bipeds, vehicles and whatever a unit carries (its
		parent is not itself) are actors; weapons, equipment and garbage on the
		ground, items; scenery and devices (machines, controls, light fixtures)
		with a collision model, obstacles, and without one, decoration, with the
		rest and the projectiles (a rocket, a needle, a grenade in flight: their
		models lose to every other, n64_object.lowest) */
		switch (type)
		{
		case _object_type_biped:
		case _object_type_vehicle:
			n64->tier = N64_TIER_ACTOR;
			break;
		case _object_type_projectile:
			n64->tier = N64_TIER_DECORATION;
			break;
		case _object_type_weapon:
		case _object_type_equipment:
		case _object_type_garbage:
			n64->tier = entry->ultimate_parent != object_index ? N64_TIER_ACTOR : N64_TIER_ITEM;
			break;
		default:
			break;
		}
		n64->still = n64->tier == N64_TIER_ITEM ||
			TEST_FLAG(_object_mask_scenery | _object_mask_device, type);
		n64->head_node = -1;
		n64->head_mask[0] = n64->head_mask[1] = 0;
		if (type == _object_type_biped && n64_big_head_enabled())
		{
			struct model *model = model_definition_get(object_definition_get(object->definition_index)->object.model.index);
			for (int n = 0; n < model->nodes.count && n < 64; n++)
			{
				struct model_node *node = TAG_BLOCK_GET_ELEMENT(&model->nodes, n, struct model_node);
				if (!strcmp(node->name, "head") || !strcmp(node->name, "bip01 head")) n64->head_node = n;
			}
			if (n64->head_node >= 0)
				for (int n = 0; n < model->nodes.count && n < 64; n++)
				{
					int parent = n, steps = 0;
					while (parent >= 0 && parent < model->nodes.count && steps++ < 64)
					{
						if (parent == n64->head_node) { n64->head_mask[n >> 5] |= 1UL << (n & 31); break; }
						parent = TAG_BLOCK_GET_ELEMENT(&model->nodes, parent, struct model_node)->parent_node_index;
					}
				}
		}
		frame_object_place(n64, object);
		/* (a vehicle between its physics steps, a body between its poses,
		and what rides or hangs on either: drawn moved on,
		n64_vehicle_smooth.c. Nothing else is, so it is not asked for) */
		if (TEST_FLAG(_object_mask_unit, type) || entry->ultimate_parent != object_index)
			n64_vehicle_smooth_object(object_index, entry->ultimate_parent, &entry->motion, &entry->motion_group);
		n64->tint[0] = n64->tint[1] = n64->tint[2] = n64->tint[3] = 0xFF;
		tint_unit = alone && !TEST_FLAG(_object_mask_unit, type) ? NULL : object_tint_unit(object);
		if (tint_unit)
		{
			/* a player (or what a player holds): the armour colour, where the
			model's textures take it */
			real_rgb_color const *color = &tint_unit->object.base_change_colors[_object_change_color_a];

			n64->tint[3] = camouflage_opacity(tint_unit->unit.active_camouflage);
			n64->tint[0] = (unsigned char)PIN(color->red * 255.f, 0.f, 255.f);
			n64->tint[1] = (unsigned char)PIN(color->green * 255.f, 0.f, 255.f);
			n64->tint[2] = (unsigned char)PIN(color->blue * 255.f, 0.f, 255.f);
		}
		/* (a rider, a gunner, what a unit carries and what they hang on:
		one tree, drawn as near as the nearest of its objects beside a
		panel drawn nearer, n64_render_object_tree) */
		if (!alone || object->object.first_child_object_index != NONE)
			n64_render_object_tree(n64, (unsigned long)entry->ultimate_parent);
		frame_object_count++;
	}
	for (absolute_index = frame_object_count; absolute_index < last_count; absolute_index++)
		frame_objects[absolute_index].object_index = NONE;
}

void n64_render_forget_objects(
	void)
{
	short i;

	frame_object_count = 0;
	for (i = 0; i < MAXIMUM_FRAME_OBJECTS; i++)
		frame_objects[i].object_index = NONE;
	/* (a loaded game's objects come without object_new, and another one can
	have the slot of a marked one) */
	csmemset(n64_objects_listed, 0, sizeof(n64_objects_listed));
}

/* a frame object drawn in the view (or its shield's flare alone): moved, if
it is a vehicle between its physics steps or rides one (n64_vehicle_smooth.c) */
static int draw_frame_object(
	struct frame_object const *entry,
	boolean flare_only)
{
	int drawn;

	if (entry->motion)
		n64_render_find_motion(n64_vehicle_smooth_motion, entry->motion, entry->motion_group);
	drawn = flare_only ? n64_render_object_flare_only(&entry->n64) : n64_render_object(&entry->n64);
	if (entry->motion)
		n64_render_set_motion(NULL, 0);
	return drawn;
}

/* the view's objects with widgets (render_objects_for_view), whose widgets
are drawn after its objects (render_widgets_for_view) */
#define MAXIMUM_VIEW_WIDGET_OBJECTS 4
static long view_widget_objects[MAXIMUM_VIEW_WIDGET_OBJECTS];
/* (each one's frame entry: drawn moved, n64_vehicle_smooth.c, its widgets too) */
static struct frame_object const *view_widget_entries[MAXIMUM_VIEW_WIDGET_OBJECTS];
static short view_widget_object_count;

/* the frame each object was last in a view, by its absolute index (a
collision of two objects in a slot only keeps one's updates at full rate):
objects.c updates a Covenant no view drew every other tick */
#define N64_SEEN_SLOTS 512
static unsigned short n64_object_seen[N64_SEEN_SLOTS];

boolean n64_object_recently_seen(
	long object_index)
{
	return (unsigned short)((unsigned short)render.frame_index -
		n64_object_seen[DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) & (N64_SEEN_SLOTS - 1)]) <= 2;
}

/* (a new map, objects.c: every object counts as seen just now, as in a
program's first match. Its first ticks come before its first picture, and
the marks of the last match's objects told them which of the new ones to
pose less often) */
void n64_objects_seen_reset(
	void)
{
	short slot;

	for (slot = 0; slot < N64_SEEN_SLOTS; slot++)
		n64_object_seen[slot] = (unsigned short)render.frame_index;
}

/* whether any cluster an object's bounding sphere reaches (Halo's cluster
partitions: its ultimate parent's) is in the eye's potentially visible set:
Halo draws an object from every cluster it touches. By its own cluster
alone, players, vehicles and scenery near a portal vanished from places
that see only the cluster beside theirs (Sidewinder's clusters see 7-17 of
its 35) */
static boolean object_reaches_visible_cluster(
	long object_index)
{
	struct object_cluster_iterator iterator;
	short cluster;

	for (cluster = object_get_first_cluster(&iterator, object_index); cluster != NONE;
		cluster = object_get_next_cluster(&iterator, object_index))
	{
		if (cluster < 0 || cluster >= n64_view_cluster_count ||
			(n64_view_clusters[cluster >> 5] & (1UL << (cluster & 31))))
			return TRUE;
	}
	return FALSE;
}

/* whether an object is the unit or hangs under it (its parent chain) */
static boolean object_under_unit(
	long object_index,
	long unit_index)
{
	while (object_index != NONE && object_index != unit_index)
		object_index = object_get(object_index)->object.parent_object_index;
	return object_index != NONE;
}

/* the colour of a projectile's dot (its model had no room in the view:
n64_projectile_dot_next): its light volume's (a rocket's, a needle's), else
its light's (a plasma grenade's cyan; the light's colour, its lower bound,
56 bytes into the tag, alpha first), else orange */
static unsigned long n64_projectile_dot_color_find(
	long definition_index)
{
	struct object_definition const *definition = object_definition_get(definition_index);
	struct light_volume_frame const *frame = n64_projectile_volume(definition_index);
	short i;

	if (frame)
		return n64_projectile_rgb(frame->color_yon.red, frame->color_yon.green, frame->color_yon.blue);
	for (i = 0; i < definition->object.attachments.count; i++)
	{
		struct tag_reference const *light = &TAG_BLOCK_GET_ELEMENT(&definition->object.attachments, i,
			struct object_attachment_definition)->type;

		if (light->group_tag == 'ligh' && light->index != NONE)
		{
			real const *color = (real const *)((char const *)tag_get('ligh', light->index) + 60);

			return n64_projectile_rgb(color[0], color[1], color[2]);
		}
	}
	return 0xFF8020;
}

/* the dot's colour, found once a map for each definition (the tag walk is
the dot's dearest part), and orange where the found one is near black
(its brightest channel under 48 of 255: a light whose lower bound is
black, say) and would not show */
static unsigned long n64_projectile_dot_color(
	long definition_index)
{
	unsigned long color;
	short slot = (short)(DATUM_INDEX_TO_ABSOLUTE_INDEX(definition_index) % N64_DOT_COLORS);

	if (n64_dot_colors[slot].definition == definition_index)
		return n64_dot_colors[slot].color;
	/* (a plasma grenade's is its star's, which it stands in for) */
	color = grenade_color(definition_index);
	color = color ? color | N64_DOT_LARGE : n64_projectile_dot_color_find(definition_index);
	n64_dot_colors[slot].definition = definition_index;
	n64_dot_colors[slot].color = color;
	return color;
}

__attribute__((noinline)) int n64_grenade_starred(
	long object_index)
{
	struct object_datum const *object = object_index != NONE && n64_weapon_details_in() ?
		object_try_and_get(object_index) : NULL;

	return object && object->object.type == _object_type_projectile && grenade_color(object->definition_index);
}

/* (projectiles.c's _projectile_collided_once_bit, which is private there; a test
compares them) */
#define PROJECTILE_COLLIDED_ONCE_BIT 2

/* a thrown plasma grenade's star in the view, where the grenade is drawn; while
its module is out, a dot. Its fuse is Halo's detonation timer, from 0 to 1 in the two
seconds after it came to rest or stuck to someone: the glow grows in the first
quarter second and is turned anew each tick. Nothing of the game is changed */
static void grenade_star(
	struct frame_object const *entry)
{
	struct projectile_datum const *grenade = projectile_get(entry->object_index);
	struct n64_weapon_glow star = {{entry->n64.center[0], entry->n64.center[1], entry->n64.center[2]}};
	long parent = grenade->object.parent_object_index;
	short i = (short)(entry - frame_objects);

	star.color = grenade_color(grenade->definition_index);
	if (grenade->projectile.detonation_timer > 0.f)
	{
		star.grown = PIN(grenade->projectile.detonation_timer /
			(0.25f * TICKS_PER_SECOND * grenade->projectile.detonation_timer_delta), 0.f, 1.f);
		/* (a part of a turn: the golden ratio's, so that no two ticks near
		each other look alike) */
		star.turn = (unsigned short)(game_time_get() * 40503 + DATUM_INDEX_TO_ABSOLUTE_INDEX(entry->object_index) * 9973);
	}
	/* (from its first touch of a floor, over which it rolls some ticks before
	the fuse: projectiles.c's _projectile_collided_once_bit. On a body it is
	not brought forward: it would shine through) */
	star.lies = (grenade->projectile.detonation_timer > 0.f || TEST_FLAG(grenade->projectile.flags, PROJECTILE_COLLIDED_ONCE_BIT)) &&
		(parent == NONE || object_get(parent)->object.type != _object_type_biped);
	if (entry->motion)
		n64_vehicle_smooth_point(entry->object_index, star.at);
	/* (the star is there, or this dot: not the one of a model without room.
	Which of the two shows when the dots are drawn: an object after this one may
	need the memory that the star's module holds) */
	n64_render_lowest_refused();
	frame_object_dots[i >> 5] |= 1UL << (i & 31);
	if (n64_weapon_glow(&star))
		frame_object_lit[i >> 5] |= 1UL << (i & 31);
}

/* a charging weapon's glow in the view, at the marker its light hangs on: on
the weapon in the world, or on the first-person one; motion, group: what the
weapon is drawn moved by (n64_render_set_motion), or NULL */
static __attribute__((noinline)) void weapon_glow(
	long weapon_index,
	short (*get_marker)(long, char const *, struct object_marker *, short),
	struct n64_motion const *motion,
	int group)
{
	struct object_datum *weapon = object_get(weapon_index);
	struct object_marker marker;
	real charge;
	short attachment = charge_glow(weapon, &charge);

	if (attachment != NONE && get_marker(weapon_index, TAG_BLOCK_GET_ELEMENT(
		&object_definition_get(weapon->definition_index)->object.attachments, attachment,
		struct object_attachment_definition)->marker_name, &marker, 1) > 0)
	{
		struct n64_weapon_glow glow = {{0}, charge};

		if (motion)
			n64_motion_point(motion, group, marker.matrix.position.n, marker.matrix.position.n);
		memcpy(glow.at, marker.matrix.position.n, sizeof(glow.at));
		n64_weapon_glow(&glow);
	}
}

/* the frame's objects that may be in the view (n64_render_sift), and the
grenades with a star whatever that says of their models (frame_object_stars) */
static __attribute__((noinline)) void sift_objects(
	unsigned long *kept)
{
	short i;

	n64_render_sift(frame_objects[0].n64.center, sizeof(frame_objects[0]), frame_object_count, kept);
	if (n64_grenade_count)
		for (i = 0; i < (frame_object_count + 31) / 32; i++)
			kept[i] |= frame_object_stars[i];
}

/* an object's glow in the view: a weapon's where the weapon was drawn; a
grenade's star, which reaches past its model, also where that is too far to be
drawn */
static __attribute__((noinline)) void object_glow_for_view(
	struct frame_object const *entry,
	int drawn)
{
	if (entry->n64.lowest)
		grenade_star(entry);
	else if (drawn)
		weapon_glow(entry->object_index, object_get_marker_by_name,
			n64_vehicle_smooth_motion(entry->motion), entry->motion_group);
}

static void render_objects_for_view(
	short local_player_index,
	boolean third_person)
{
	long viewer_unit = NONE;
	long viewer_vehicle = NONE;
	long player_index = local_player_get_player_index(local_player_index);
	unsigned long kept[MAXIMUM_FRAME_OBJECTS / 32];
	short i;

	if (player_index != NONE && !third_person)
		viewer_unit = player_get(player_index)->unit_index;
	/* A seated unit hangs under its vehicle (its ultimate parent), so the
	test below kept it: in a seat that looks out in first person (a
	Warthog's passenger) the player's own body and the gun it holds were
	drawn around the eye, beside the first-person gun. Like Halo's renderer
	(render_objects.c, object_is_first_person_camera), a first-person view
	leaves out the unit and what it holds; a seat's third-person camera
	still shows them. */
	if (viewer_unit != NONE && object_get(viewer_unit)->object.parent_object_index != NONE &&
		director_get_perspective(local_player_index) == _director_perspective_first_person)
		viewer_vehicle = object_get_ultimate_parent(viewer_unit);
	if (frame_objects_frame != render.frame_index || frame_objects_stale)
		gather_frame_objects();
	for (i = 0; i < MAXIMUM_FRAME_OBJECTS / 32; i++)
		frame_object_dots[i] = frame_object_lit[i] = 0;
	view_widget_object_count = 0;
	/* (SCREEN CHEAT asks for its hidden bodies from the clusters alone) */
	if (n64_screen_cheat)
		csmemset(kept, 0xFF, sizeof(kept));
	else
		sift_objects(kept);
	for (i = 0; i < frame_object_count; i++)
	{
		struct frame_object const *entry = &frame_objects[i];
		short cluster;
		int drawn;

		if (!(kept[i >> 5] & (1UL << (i & 31))))
		{
			/* (32 of them out: passed at once) */
			if (!(i & 31) && !kept[i >> 5])
				i += 31;
			continue;
		}
		cluster = entry->cluster;
		/* in a cluster the eye cannot see, and reaching into none it can */
		if (n64_view_clusters && cluster >= 0 && cluster < n64_view_cluster_count &&
			!(n64_view_clusters[cluster >> 5] & (1UL << (cluster & 31))) &&
			!object_reaches_visible_cluster(entry->object_index))
			continue;
		if (viewer_unit != NONE && entry->ultimate_parent == viewer_unit)
			continue;
		if (viewer_vehicle != NONE && entry->ultimate_parent == viewer_vehicle &&
			object_under_unit(entry->object_index, viewer_unit))
			continue;
		/* (SCREEN CHEAT: a body no view draws, counted seen where the eye's
		clusters reach it -- the bots' and the bodies' rates go by what a
		view shows: bot_detail, objects.c n64_far_ai_biped -- and its model
		kept loaded, for its death: n64_render_keep_model) */
		if (entry->hidden)
		{
			n64_object_seen[DATUM_INDEX_TO_ABSOLUTE_INDEX(entry->object_index) & (N64_SEEN_SLOTS - 1)] =
				(unsigned short)render.frame_index;
			n64_render_keep_model(entry->n64.model_tag_index);
			if (entry->n64.flare)
			{
				n64_render_set_flare_color(shield_flare_color(entry->object_index));
				draw_frame_object(entry, TRUE);
			}
			continue;
		}
		if (entry->n64.flare)
			n64_render_set_flare_color(shield_flare_color(entry->object_index));
		drawn = draw_frame_object(entry, FALSE);
		if (entry->glow >= 0)
			object_glow_for_view(entry, drawn);
		if (drawn)
		{
			/* (one past the game's own range, before far hills, is drawn and no
			more: the game goes on as without) */
			if (!n64_render_object_far())
				n64_object_seen[DATUM_INDEX_TO_ABSOLUTE_INDEX(entry->object_index) & (N64_SEEN_SLOTS - 1)] =
					(unsigned short)render.frame_index;
			/* (a projectile whose model had no room -- its model ranks
			lowest: a grenade in flight, a rocket where memory is short --
			shown by a dot in its colour, n64_particles.c) */
			if (entry->n64.lowest && n64_render_lowest_refused())
				frame_object_dots[i >> 5] |= 1UL << (i & 31);
			if (entry->widgets && view_widget_object_count < MAXIMUM_VIEW_WIDGET_OBJECTS)
			{
				view_widget_entries[view_widget_object_count] = entry;
				view_widget_objects[view_widget_object_count++] = entry->object_index;
			}
		}
	}
}

/* the view's objects' widgets (on the N64 only Capture the Flag's flags'
cloth is made: widgets.c), after its objects, as render_objects.c draws them
with their object; they light nothing (flags.c's cloth is unlit, its shader
transparent) */
static void render_widgets_for_view(
	void)
{
	static struct render_lighting const lighting = {0};
	static real_rgb_color const colors[4] = {
		{1.f, 1.f, 1.f}, {1.f, 1.f, 1.f}, {1.f, 1.f, 1.f}, {1.f, 1.f, 1.f}};
	static real const values[4] = {0.f, 0.f, 0.f, 0.f};
	struct render_animation animation;
	short i;

	animation.colors = colors;
	animation.values = values;
	for (i = 0; i < view_widget_object_count; i++)
	{
		/* (a flag a rider carries: its cloth moved as its pole is) */
		n64_dynamic_motion(n64_vehicle_smooth_motion(view_widget_entries[i]->motion), view_widget_entries[i]->motion_group);
		widgets_render(view_widget_objects[i], &lighting, &animation);
		n64_dynamic_motion(NULL, 0);
	}
}

/* the dots of the charged plasma shots in flight, as n64_projectile_dot_next: a
shot has no model, so it is none of the frame's objects, and while the
projectiles' module does not draw it nothing else shows it (a map author's with
a model: that, or its dot) */
int n64_charged_shot_next(
	int *cursor,
	float position[3],
	unsigned long *color)
{
	struct object_iterator iterator;
	struct object_datum const *object;

	if (n64_charged_shot == NONE || projectile_definition_get(n64_charged_shot)->object.model.index != NONE)
		return 0;
	object_iterator_new(&iterator, _object_mask_projectile, 0);
	iterator.absolute_index = (short)*cursor;
	while ((object = (struct object_datum const *)object_iterator_next(&iterator)) != NULL)
		if (object->definition_index == n64_charged_shot)
		{
			*cursor = iterator.absolute_index;
			position[0] = object->object.position.x;
			position[1] = object->object.position.y;
			position[2] = object->object.position.z;
			*color = n64_projectile_dot_color(n64_charged_shot) | N64_DOT_LARGE;
			return 1;
		}
	return 0;
}

/* the view's dots, for n64_particles.c (n64.h): every projectile of this
frame's objects whose model had no room in the view drawn last, every plasma
grenade while its star's module is out (32 objects a word: a word with none
is passed at once) */
int n64_projectile_dot_next(
	int *cursor,
	float position[3],
	unsigned long *color)
{
	if (frame_objects_frame != render.frame_index)
		return 0;
	while (*cursor < frame_object_count)
	{
		int i = (*cursor)++;
		struct frame_object const *entry = &frame_objects[i];

		if (!frame_object_dots[i >> 5])
			*cursor = (i | 31) + 1;
		else if (frame_object_dots[i >> 5] & ~(n64_weapon_details_in() ? frame_object_lit[i >> 5] : 0) & (1UL << (i & 31)))
		{
			position[0] = entry->n64.center[0];
			position[1] = entry->n64.center[1];
			position[2] = entry->n64.center[2];
			if (entry->motion)
				n64_vehicle_smooth_point(entry->object_index, position);
			*color = n64_projectile_dot_color(object_get(entry->object_index)->definition_index);
			return 1;
		}
	}
	return 0;
}

/* ---------- the first-person weapon (interface/first_person_weapons.c poses
it; its draw hands each model here: the animation graph's node matrices and
the model's remapping table, the model's node n being the graph's node
node_remap[n]) */

static boolean first_person_begun;
/* the view's first-person models moved as its eye is (a passenger's eye
moved with its vehicle, n64_vehicle_smooth.c), or NULL: the game places
them from its own eye (render.camera, which the flamethrower's nozzle
reads: weapons.c), so they are moved as they are drawn */
static struct n64_motion const *first_person_motion;

/* whether a first-person model is the arms: the game's first-person hands
(the game globals' first-person interface), which hold every weapon */
static boolean first_person_arms(
	long model_index)
{
	struct game_globals *globals = scenario_get_game_globals();
	struct game_globals_first_person_interface *interface = globals && globals->first_person_interface.count ?
		TAG_BLOCK_GET_ELEMENT(&globals->first_person_interface, 0, struct game_globals_first_person_interface) : NULL;

	return interface && interface->hands.index == model_index;
}

/* the display on a player's own weapon just drawn, drawn after it
(n64_weapon_details.c) as its shaders read the weapon's function values in
Halo, and its glow. (A function of its own: what is drawn each frame stays on its place in
the instruction cache, port/n64/order) */
static __attribute__((noinline)) void first_person_display(
	struct n64_object const *n64,
	short const *node_remap,
	long model_index)
{
	extern long n64_first_person_weapon_held(short local_player_index, boolean *turned);
	boolean turned;
	long weapon_index = n64_first_person_weapon_held(render.local_player_index, &turned);
	int drawn = n64_render_first_person_model == n64->model_tag_index;
	short k;

	/* (not in the view, or its model had no room) */
	n64_render_first_person_model = -1;
	if (weapon_index != NONE)
		weapon_glow(weapon_index, first_person_weapon_get_marker_by_name, first_person_motion, N64_MOTION_RIDER);
	if (!drawn || weapon_index == NONE || !n64_weapon_has_display(n64->model_tag_index, tag_get_name(model_index)))
		return;
	n64_weapon_display.model = n64->model_tag_index;
	n64_weapon_display.node_matrices = n64->node_matrices;
	n64_weapon_display.node_remap = node_remap;
	n64_weapon_display.matrices = n64_render_first_person_matrices;
	n64_weapon_display.functions = object_get(weapon_index)->object.outgoing_function_values;
	/* (within the hour: the float keeps its fraction) */
	n64_weapon_display.seconds = (real)(game_time_get() % (3600 * TICKS_PER_SECOND)) / TICKS_PER_SECOND +
		render.time_delta_since_tick_sec;
	for (k = 0; k < 3; k++)
		n64_weapon_display.moved[k] = first_person_motion ? first_person_motion->move[k] : 0.f;
	n64_weapon_display.opacity = n64->tint[3];
	n64_weapon_display.turned = turned;
}

void n64_first_person_model_draw(
	long model_index,
	struct real_matrix4x3 const *node_matrices,
	short const *node_remap,
	real_rgb_color const *tint)
{
	static unsigned char const no_permutations[MAXIMUM_REGIONS_PER_OBJECT] = { 0 };
	struct n64_object n64;
	/* (measuring, "debug_fp_nodraw": the first-person weapon posed but not
	drawn -- its animation's cost apart from its drawing's) */
	static int no_draw = -1;

	if (no_draw < 0)
		no_draw = n64_debug_flag("debug_fp_nodraw");
	/* (Settings: VIEW MODEL "off in split", with three or four views; ARMS:
	the arms left out in this game, the weapon drawn) */
	if (model_index == NONE || no_draw || n64_render_view_models_hidden() ||
		(n64_render_arms_hidden() && first_person_arms(model_index)))
		return;
	if (!first_person_begun)
	{
		n64_render_first_person_begin();
		first_person_begun = TRUE;
	}
	n64.model_tag_index = (short)DATUM_INDEX_TO_ABSOLUTE_INDEX(model_index);
	n64.node_count = (short)model_definition_get(model_index)->nodes.count;
	n64.node_matrices = (const float *)node_matrices;
	n64.tier = N64_TIER_FIRST_PERSON;
#if defined(HALO_N64_PC_EXPANSION) || defined(HALO_N64_CUSTOM_MAPS)
	/* the arms rank last, with decoration, and are not kept as the view
	models are: they are the least the player needs to see in a
	first-person view, the weapon is not (n64_render.c load_model). On the
	custom cartridge they are kept and keep the first-person tier, but not
	the weapon's smaller margin */
#ifdef HALO_N64_PC_EXPANSION
	if (first_person_arms(model_index))
		n64.tier = N64_TIER_DECORATION;
#else
	n64_render_view_model_arms(first_person_arms(model_index));
#endif
#endif
	n64.head_node = -1;
	n64.head_mask[0] = n64.head_mask[1] = 0;
	n64.key = 0;
	n64.obstacle_definition = 0;
	n64.lowest = 0;
	n64.biped = 0;
	n64.still = 0;
	n64.flare = 0;
	n64.region_permutations = no_permutations;
	n64.region_count = 0;
	n64.least_pixels = 0;
	n64.center[0] = render.camera.position.x;
	n64.center[1] = render.camera.position.y;
	n64.center[2] = render.camera.position.z;
	n64.radius = 4.f;
	/* the player's colour, where the model's textures take it */
	n64.tint[0] = tint ? (unsigned char)PIN(tint->red * 255.f, 0.f, 255.f) : 0xFF;
	n64.tint[1] = tint ? (unsigned char)PIN(tint->green * 255.f, 0.f, 255.f) : 0xFF;
	n64.tint[2] = tint ? (unsigned char)PIN(tint->blue * 255.f, 0.f, 255.f) : 0xFF;
	n64.tint[3] = 0xFF;
	long player_index = local_player_get_player_index(render.local_player_index);
	if (player_index != NONE)
	{
		long unit_index = player_get(player_index)->unit_index;
		struct unit_datum *unit = unit_index != NONE ? object_tint_unit(object_try_and_get(unit_index)) : NULL;
		if (unit) n64.tint[3] = camouflage_opacity(unit->unit.active_camouflage);
	}
	if (first_person_motion)
		n64_render_set_motion(first_person_motion, N64_MOTION_RIDER);
	n64_render_object_remapped(&n64, node_remap);
	if (first_person_motion)
		n64_render_set_motion(NULL, 0);
	/* (a weapon, not the hands, which have a tint) */
	if (!tint)
		first_person_display(&n64, node_remap, model_index);
}

/* ---------- the view's frustum */

/* The view's frustum (render.frustum), as render.c builds it for each
window: the HUD's projections onto the screen read it -- the objectives' nav
points (hud_nav_points.c); without it every point fell on the eye and no nav
point was drawn. Built the first time a view's HUD reads it (a nav point's
draw), not for every view: a game with no nav point builds none. Over the
whole view (no frustum bounds), as n64_render_view draws the 3D: the vertical
field of view spans the view's height, not the window bounds' */
static struct render_camera frustum_camera;
static unsigned long frustum_view, frustum_built_view = (unsigned long)-1;

/* the part of render_camera_build_frustum (render_cameras.c) that the nav
points read -- world_to_view and render_camera_view_to_screen's four
projection terms -- worked out as it works them out with no frustum bounds
(half extents 1, centre 0): the same values, bit for bit. Its planes, corners,
bounds and their checks, which nothing on the N64 reads, stay as v0.7.0 has
them (zero): they were most of the build's time (0.6 ms a frame on Infinity
with four players, where the HUD is drawn every frame) */
/* tangent(angle) for the views' half field of view, worked out once an angle,
not once a view a frame (the frustum, the teammates' markers' reach): the
field of view changes only with a zoom. The same value, bit for bit */
static real view_tangent(
	real angle)
{
	static real last_angle = -1.0f, last_tangent;

	if (angle != last_angle)
	{
		last_tangent = tangent(angle);
		last_angle = angle;
	}
	return last_tangent;
}

static void build_nav_frustum(
	const struct render_camera *camera,
	struct render_frustum *frustum)
{
	real viewport_width = (real)(camera->viewport_bounds.x1 - camera->viewport_bounds.x0);
	real viewport_height = (real)(camera->viewport_bounds.y1 - camera->viewport_bounds.y0);
	real field_of_view_tangent = view_tangent(camera->vertical_field_of_view * 0.5f);
	real_vector3d view_left;
	real_vector3d view_up;
	real_vector3d view_backward;

	cross_product3d(&camera->forward, &camera->up, &view_left);
	cross_product3d(&view_left, &camera->forward, &view_up);
	negate_vector3d(&camera->forward, &view_backward);
	normalize3d(&view_left);
	normalize3d(&view_up);
	normalize3d(&view_backward);
	frustum->view_to_world.forward = view_left;
	frustum->view_to_world.left = view_up;
	frustum->view_to_world.up = view_backward;
	frustum->view_to_world.position = camera->position;
	frustum->view_to_world.scale = 1.0f;
	matrix4x3_inverse(&frustum->view_to_world, &frustum->world_to_view);
	frustum->projection_matrix[0][0] = 1.0f /
		(1.0f / viewport_height * viewport_width * halo_pixel_aspect() * field_of_view_tangent);
	frustum->projection_matrix[1][1] = 1.0f / (field_of_view_tangent * 1.0f);
	frustum->projection_matrix[2][0] = 0.0f;
	frustum->projection_matrix[2][1] = 0.0f;
	frustum->projection_valid = TRUE;
	/* (the teammates' markers read its near and far planes: a marker is cut
	smaller with its depth between them, hud_draw_friendly_indicator; taken
	from the camera, as render_camera_build_frustum takes them) */
	frustum->z_near = camera->z_near;
	frustum->z_far = camera->z_far;
}

void n64_render_frustum_needed(
	void)
{
	if (frustum_built_view == frustum_view)
		return;
	frustum_built_view = frustum_view;
	build_nav_frustum(&frustum_camera, &render.frustum);
}

/* (hud.c, the teammates' markers) 0 where a sphere is certainly not in the
view as it is drawn: behind the eye, or wholly beyond its left or right edge
-- the reach across of build_nav_frustum's projection, the anamorphic
picture's wider view included (hud_n64_view_to_screen). A teammate's marker
is drawn at his head, inside his bounding sphere, so a sphere wholly
outside has no marker in the view, and no frustum and no head marker are
worked out for it. The view's left and its reach once a view */
int n64_render_view_may_see(
	const real_point3d *center,
	real radius)
{
	static unsigned long seen_view = (unsigned long)-1;
	static real_vector3d left;
	static real reach;
	real to_x, to_y, to_z, ahead, across;

	if (seen_view != frustum_view)
	{
		real viewport_width = (real)(frustum_camera.viewport_bounds.x1 - frustum_camera.viewport_bounds.x0);
		real viewport_height = (real)(frustum_camera.viewport_bounds.y1 - frustum_camera.viewport_bounds.y0);

		cross_product3d(&frustum_camera.forward, &frustum_camera.up, &left);
		normalize3d(&left);
		reach = viewport_width / viewport_height * halo_pixel_aspect() *
			view_tangent(frustum_camera.vertical_field_of_view * 0.5f) / n64_render_hud_squeeze();
		seen_view = frustum_view;
	}
	to_x = center->x - frustum_camera.position.x;
	to_y = center->y - frustum_camera.position.y;
	to_z = center->z - frustum_camera.position.z;
	ahead = to_x * frustum_camera.forward.i + to_y * frustum_camera.forward.j + to_z * frustum_camera.forward.k;
	if (ahead < -radius)
		return 0;
	across = to_x * left.i + to_y * left.j + to_z * left.k;
	if (across < 0.0f)
		across = -across;
	/* (beyond the plane across = reach x ahead by more than the radius: the
	radius times 1 + reach, at least its distance to the plane) */
	return across <= ahead * reach + radius * (1.0f + reach);
}

/* the view's teammates' markers (hud_n64_draw_players: Halo's arrow over
each teammate's head in team games), drawn by n64_hud_end each frame for each
view, in the HUD's display, outside the view's HUD recording -- which is
shown again for up to five frames, while a marker follows a teammate and
the view turns: drawn in it, a marker trailed its teammate by as much as
the view turned meanwhile. Wanted: the game shows them to the view's
player (hud_n64_players_shown); a game without teammates' markers
(Slayer) draws none and builds no frustum */
/* TEAMMATE MARKERS (the menu's CONTENT OPTIONS, the online cartridge's
SETTINGS; at a game's start): off, no marker pass, no teammate table and no
sprite asked for -- nothing spent */
static int markers_on = 1;

void n64_render_set_markers(
	int on)
{
	markers_on = on != 0;
}

int n64_render_hud_markers_wanted(
	void)
{
	return markers_on && hud_n64_players_shown();
}

void n64_render_hud_markers(
	void)
{
	hud_n64_draw_players();
}

/* ---------- frames */

static boolean frame_begun;
/* the frame is the carnage report's (render_frame): no world */
static boolean report_frame;

/* The near plane lies 1/16 of a unit before the eye, its corners up to 1.7
times that (two views' wide picture): what stands nearer than this may be cut
open, and the level's sight table does not hold behind it */
#define NEAR_REACH 0.11f

/* the room of a walk that came so near to where a step changes: less by more than
the rounding of the distances here and there (each within 2^-22 of the
coordinates' sum; and 1 for NEAR_REACH, near the origin) */
static inline float eye_room(
	float const *eye,
	float least)
{
	return least - (fabsf(eye[0]) + fabsf(eye[1]) + fabsf(eye[2]) + least + 1.f) * (1.f / 524288.f);
}

static inline boolean eye_within(
	float const *eye,
	float const *place,
	float room)
{
	float x = eye[0] - place[0], y = eye[1] - place[1], z = eye[2] - place[2];

	return room > 0.f && x * x + y * y + z * z < room * room;
}

/* the cluster that the eye is in, or NONE (scenario_location_from_point's) */
static short eye_cluster(
	struct eye_place *place,
	float const *eye)
{
	struct bsp3d const *bsp;
	long node_index = 0;
	float least = 1000.f;

	if (eye_within(eye, place->eye, place->room) && place->bsp_index == global_structure_bsp_index_get())
		return place->cluster;
	bsp = global_bsp3d_get();
	do
	{
		struct bsp3d_node const *node = TAG_BLOCK_GET_ELEMENT(&bsp->nodes, node_index, struct bsp3d_node);
		real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(&bsp->planes, node->plane_designator, real_plane3d);
		float distance = eye[0] * plane->n.i + eye[1] * plane->n.j + eye[2] * plane->n.k - plane->d;

		if (fabsf(distance) < least)
			least = fabsf(distance);
		node_index = BSP_FLAGGED_INDEX(node->children[distance >= 0.f]);
	}
	while (node_index >= 0);
	for (int k = 0; k < 3; k++)
		place->eye[k] = eye[k];
	place->room = eye_room(eye, least);
	if (place->bsp_index != global_structure_bsp_index_get())
		place->open_room = 0.f;
	place->bsp_index = global_structure_bsp_index_get();
	place->inside = node_index != NONE;
	place->cluster = !place->inside ? NONE : TAG_BLOCK_GET_ELEMENT(&global_structure_bsp_get()->leaves,
		node_index & LONG_MAX, struct structure_leaf)->cluster_index;
	return place->cluster;
}

/* whether every leaf of the collision's tree within NEAR_REACH of the eye is open
air (a side of a plane that the sphere only just meets may be taken for one it
reaches: then "no" where "yes" was true, never the other way); after eye_cluster */
static boolean eye_open(
	struct eye_place *place,
	float const *eye)
{
	struct collision_bsp const *bsp;
	long waiting[24], node_index = 0;
	int count = 0;
	float least = 1000.f;

	/* (no plane of the way to its leaf within reach: that leaf only) */
	if (eye_within(eye, place->eye, place->room - NEAR_REACH))
		return place->inside;
	if (eye_within(eye, place->open_eye, place->open_room))
		return place->open;
	bsp = global_collision_bsp_get();
	for (int k = 0; k < 3; k++)
		place->open_eye[k] = eye[k];
	place->open_room = 0.f;
	for (;;)
	{
		while (node_index >= 0)
		{
			struct bsp3d_node const *node = TAG_BLOCK_GET_ELEMENT(&bsp->bsp3d.nodes, node_index, struct bsp3d_node);
			real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(&bsp->bsp3d.planes, node->plane_designator, real_plane3d);
			float distance = eye[0] * plane->n.i + eye[1] * plane->n.j + eye[2] * plane->n.k - plane->d;
			float room = fabsf(fabsf(distance) - NEAR_REACH);

			if (room < least)
				least = room;
			if (distance < NEAR_REACH && distance > -NEAR_REACH)
			{
				if (count == (int)NUMBEROF(waiting))
					return FALSE;
				waiting[count++] = BSP_FLAGGED_INDEX(node->children[0]);
			}
			node_index = BSP_FLAGGED_INDEX(node->children[distance > -NEAR_REACH]);
		}
		if (node_index == NONE || !count)
		{
			place->open_room = eye_room(eye, least);
			return place->open = node_index != NONE;
		}
		node_index = waiting[--count];
	}
}

static void render_frame_begin(
	void)
{
	if (!frame_begun)
	{
		n64_render_frame_begin();
		frame_begun = TRUE;
	}
}

/* A scope's view: its near plane. tiny3d rounds each corner's depth to a whole
step, distance^2 / (32768 x the near plane's distance): .4 unit at 30 with
Halo's plane, .0625 unit off, so that far off a thin wall and what stands behind
it share a step, and a scope makes it large enough to see (the inside of a
teleporter's frame, lit green, through its back). A scope's view is so narrow
that hardly anything stands in it close by: where nothing does, the plane moves
out to where the view is SCOPE_PICTURE units from its middle to a corner -- 1.15
unit off at 8 times, .28 at 2 times -- or half as far (a wall or a rail beside
the eye) or a quarter, but only where that is still more than twice Halo's
plane: at 2 times no quarter, and with two players (.19) no half.
tiny3d does not cut at its near plane. A corner that is nearer has depth 0, and
a triangle with one gets a wrong depth all over: it is drawn too far off, and
what stands behind it shows through. Corners are drawn as far out as the guard
band, so "nothing" is all of that, not only the picture, from the eye to a tenth
past the plane, and is never answered yes where it is in doubt: the frame's
objects by their spheres, King of the Hill's band, the level as it is drawn
(n64_render_level_clear) */
#define SCOPE_PICTURE .11f

static boolean scope_clear(
	const struct n64_view *view,
	float up,
	float across,
	float far,
	long unit_index)
{
	const float *f = view->forward, *u = view->up;
	float right[3] = { f[1] * u[2] - f[2] * u[1], f[2] * u[0] - f[0] * u[2], f[0] * u[1] - f[1] * u[0] };
	float wide = far * sqrtf(up * up + across * across), corners[4][3];
	real_point3d points[5];

	for (int i = 0; i < 5; i++)
	{
		float x = i & 1 ? across : -across, y = i & 2 ? up : -up, way = i < 4 ? far : 0.f;

		points[i].x = view->position[0] + (f[0] + right[0] * x + u[0] * y) * way;
		points[i].y = view->position[1] + (f[1] + right[1] * x + u[1] * y) * way;
		points[i].z = view->position[2] + (f[2] + right[2] * x + u[2] * y) * way;
	}
	if (game_engine_running() && game_engine_get_variant()->game_engine_index == game_engine_king &&
		!n64_king_band_clear(points, 5))
		return FALSE;
	if (frame_objects_frame != render.frame_index || frame_objects_stale)
		gather_frame_objects();
	/* (a full list: what did not fit is not known) */
	if (frame_object_count == MAXIMUM_FRAME_OBJECTS)
		return FALSE;
	for (int i = 0; i < frame_object_count; i++)
	{
		struct frame_object const *entry = &frame_objects[i];
		float d[3], along, reach = entry->n64.radius + wide;
		struct n64_motion const *motion;

		for (int k = 0; k < 3; k++)
			d[k] = entry->n64.center[k] - view->position[k];
		/* (a vehicle between its physics steps, and what rides it, is drawn
		moved on, a turret held on its aim less: in doubt all of the way) */
		if ((motion = n64_vehicle_smooth_motion(entry->motion)) != NULL)
		{
			float moved[3];

			n64_motion_point(motion, N64_MOTION_RIDER, entry->n64.center, moved);
			for (int k = 0; k < 3; k++)
				moved[k] -= entry->n64.center[k];
			reach += sqrtf(moved[0] * moved[0] + moved[1] * moved[1] + moved[2] * moved[2]);
		}
		/* (nearly all are too far off, whatever they are: no more of them read) */
		if (d[0] * d[0] + d[1] * d[1] + d[2] * d[2] > (reach + far + 1.f) * (reach + far + 1.f))
			continue;
		/* (a model longer than a vertex reaches: its sphere here is the one
		it is drawn by, 1,200 units for Infinity's beams, which holds the
		whole map. It is asked beside its base, by the object's own sphere,
		at every height: a beam rises from its base) */
		if (n64_render_model_long(entry->n64.model_tag_index))
		{
			reach = object_get(entry->object_index)->object.bounding_sphere_radius + wide + far;
			if (d[0] * d[0] + d[1] * d[1] < reach * reach)
				return FALSE;
			continue;
		}
		/* (the player's own body and what it holds: no scope's view has them) */
		if ((entry->hidden && !entry->n64.flare) || (unit_index != NONE && entry->ultimate_parent == unit_index))
			continue;
		/* (a flag's cloth reaches past its sphere) */
		if (entry->widgets)
			reach += 1.f;
		along = n64_min_f(n64_max_f(d[0] * f[0] + d[1] * f[1] + d[2] * f[2], 0.f), far);
		for (int k = 0; k < 3; k++)
			d[k] -= f[k] * along;
		if (d[0] * d[0] + d[1] * d[1] + d[2] * d[2] < reach * reach)
			return FALSE;
	}
	for (int i = 0; i < 4; i++)
	{
		corners[i][0] = points[i].x - points[4].x;
		corners[i][1] = points[i].y - points[4].y;
		corners[i][2] = points[i].z - points[4].z;
	}
	return n64_render_level_clear(view->position, corners);
}

static float scope_near(
	const struct n64_view *view,
	short local_player_index)
{
	long player_index = local_player_get_player_index(local_player_index);
	long unit_index = player_index != NONE ? player_get(player_index)->unit_index : NONE;
	float up = view_tangent(view->vertical_field_of_view * .5f);
	/* (as wide as it is drawn: a pixel's shape at 512x480, and WIDESCREEN) */
	float across = up * (float)(view->x1 - view->x0) / (float)(view->y1 - view->y0) *
		n64_render_layout_scale_y() / n64_render_layout_scale_x() / n64_render_hud_squeeze();
	float near = SCOPE_PICTURE / sqrtf(up * up + across * across);

#ifdef HALO_N64_ONLINE
	/* (an online game: what the Link sends is not among the frame's objects) */
	if (n64_online_active())
		return view->z_near;
#endif
	for (int tries = 0; tries < 3 && near > view->z_near * 2.f; tries++, near *= .5f)
	{
		if (scope_clear(view, up * N64_GUARD_BAND, across * N64_GUARD_BAND, near * 1.1f, unit_index))
			return near;
	}
	return view->z_near;
}

/* WIDESCREEN: Halo's layout is squeezed about the view's middle, so that its
window is as much wider: Halo's corners reach the picture's edges as they do
at 4:3 */
static __attribute__((noinline)) void widen_hud_window(
	void)
{
	real middle = (render.camera.viewport_bounds.x0 + render.camera.viewport_bounds.x1) * 0.5f;
	real wider = 1.f / n64_render_hud_squeeze();

	render.camera.window_bounds.x0 = (short)(middle + (render.camera.window_bounds.x0 - middle) * wider);
	render.camera.window_bounds.x1 = (short)(middle + (render.camera.window_bounds.x1 - middle) * wider);
	return;
}

void render_frame(
	struct render_window *windows,
	short window_count,
	point2d const *screenshot_page_index,
	point2d const *screenshot_index,
	struct bitmap_data *screenshot_bitmap,
	real time_delta_since_tick_sec)
{
	short window_index;

	(void)screenshot_page_index;
	(void)screenshot_index;
	(void)screenshot_bitmap;
	{
		extern void n64_game_cycle_frame(void);

		n64_game_cycle_frame();
	}
#ifdef HALO_N64_ONLINE
	{
		/* (an online game: the Link's frames read, n64_online_game.c) */
		extern void n64_online_game_frame(void);

		n64_online_game_frame();
	}
#endif
	{
		/* START: the pause's input, before the views (their HUD leaves
		Halo's messages out under a pause screen: n64_game.c) */
		extern void n64_game_pause_input(void);

		n64_game_pause_input();
	}
	render.frame_index++;
	render.time_delta_since_tick_sec = time_delta_since_tick_sec;
	{
		short views = 0;
		short bounds[4][4];
		/* the game's end after its views (postgame states 2 and 3, the
		carnage report; not Firefight's end, which has none): one window with
		no player, in which Halo draws no world (render.c
		render_nonplayer_frame): the frame black, only the report on it */
		report_frame = n64_game_engine_postgame_state() >= 2 && !n64_firefight_active();

		for (window_index = 0; window_index < window_count; window_index++)
		{
			rectangle2d const *r = &windows[window_index].render_camera.viewport_bounds;

			if (windows[window_index].console_window)
				continue;
			if (windows[window_index].local_player_index != NONE)
				report_frame = FALSE;
			if (views < 4)
			{
				bounds[views][0] = r->x0;
				bounds[views][1] = r->y0;
				bounds[views][2] = r->x1;
				bounds[views][3] = r->y1;
			}
			views++;
		}
		n64_fog_for_views(views);
		n64_hud_set_view_count(views);
		n64_render_set_view_count(views);
		n64_render_set_view_bounds(&bounds[0][0], views <= 4 ? views : 0);
		report_frame = report_frame && views > 0;
		n64_render_set_blank(report_frame);
	}
	render_frame_begin();
	for (window_index = 0; window_index < window_count; window_index++)
	{
		struct render_window *window = &windows[window_index];
		struct render_camera const *camera = &window->render_camera;
		struct n64_view view;
		/* (the view is the Link's, an online game's: no first-person weapon) */
		int online_view = 0;
		/* (the eye moved with the vehicle its player rides, n64_vehicle_smooth.c;
		the game's eye, which the view culls from; the first-person models
		moved as far) */
		float eye_moved[3], smoothed[3], cull_eye[3];
		struct n64_motion eye_motion;

		if (window->console_window)
			continue;
		view.position[0] = camera->position.x;
		view.position[1] = camera->position.y;
		view.position[2] = camera->position.z;
		cull_eye[0] = view.position[0];
		cull_eye[1] = view.position[1];
		cull_eye[2] = view.position[2];
		/* (a player riding a vehicle drawn moved on: the eye moved with it) */
		n64_vehicle_smooth_view(window->local_player_index, view.position);
		for (int k = 0; k < 3; k++)
		{
			smoothed[k] = view.position[k];
			eye_moved[k] = view.position[k] - cull_eye[k];
		}
		view.forward[0] = camera->forward.i;
		view.forward[1] = camera->forward.j;
		view.forward[2] = camera->forward.k;
		view.up[0] = camera->up.i;
		view.up[1] = camera->up.j;
		view.up[2] = camera->up.k;
		view.vertical_field_of_view = camera->vertical_field_of_view;
		view.z_near = camera->z_near;
		view.z_far = 200.f;
		{
			/* (measuring, "debug_far=<units>") */
			static float debug_far = -1.f;
			char text[16];

			if (debug_far < 0.f)
				debug_far = n64_debug_text("debug_far", text, sizeof(text)) ? (float)atof(text) : 0.f;
			if (debug_far > 0.f)
				view.z_far = debug_far;
		}
		/* the game lays the views out on a 640x480 screen */
		{
			/* (half at 320x240; 480i's 640x480 or 512x480) */
			float scale_x = n64_render_layout_scale_x(), scale_y = n64_render_layout_scale_y();

			view.x0 = (short)(camera->viewport_bounds.x0 * scale_x);
			view.y0 = (short)(camera->viewport_bounds.y0 * scale_y);
			view.x1 = (short)(camera->viewport_bounds.x1 * scale_x);
			view.y1 = (short)(camera->viewport_bounds.y1 * scale_y);
		}
		view.local_player_index = window->local_player_index;
		view.tick = game_time_get();
		view.visible_clusters = NULL;
		view.cluster_count = 0;
		if (window_index == 0 && n64_debug_flag("debug_chase"))
		{
			/* debugging: the first view follows its player from behind */
			long player_index = local_player_get_player_index(window->local_player_index);

			if (player_index != NONE && player_get(player_index)->unit_index != NONE)
			{
				struct object_datum *unit = object_get(player_get(player_index)->unit_index);
				real_vector3d forward = unit->object.forward;

				view.position[0] = unit->object.position.x - forward.i * 1.6f;
				view.position[1] = unit->object.position.y - forward.j * 1.6f;
				view.position[2] = unit->object.position.z + 0.9f;
				view.forward[0] = forward.i * 0.94f;
				view.forward[1] = forward.j * 0.94f;
				view.forward[2] = -0.34f;
				view.up[0] = 0.f;
				view.up[1] = 0.f;
				view.up[2] = 1.f;
			}
		}
		{
			/* debugging (port.json flag "debug_spin=x y z [yaw]"): the first
			view stands there, turning once every 16 seconds; with a yaw,
			every view stands there facing yaw degrees (and 180 more for each
			further view) -- the same frames for measurements */
			static int spin = -1;
			static float spin_at[4];
			char text[64];

			if (spin < 0)
			{
				spin = n64_debug_text("debug_spin", text, sizeof(text)) ?
					sscanf(text, "%f %f %f %f", &spin_at[0], &spin_at[1], &spin_at[2], &spin_at[3]) : 0;
				if (spin < 3)
					spin = 0;
			}
			if (spin == 4 || (spin && window_index == 0))
			{
				/* (port.json flag "debug_spin_period=<ticks>": another turning speed) */
				static long period = -1;
				float angle;

				if (period < 0)
					period = n64_debug_text("debug_spin_period", text, sizeof(text)) ? atol(text) : 480;
				if (period <= 0)
					period = 480;
				angle = spin == 4 ? (spin_at[3] + 180.f * window_index) * (6.2831853f / 360.f) :
					(float)(game_time_get() % period) * (6.2831853f / (float)period);

				view.position[0] = spin_at[0];
				view.position[1] = spin_at[1];
				view.position[2] = spin_at[2];
				view.forward[0] = cosf(angle);
				view.forward[1] = sinf(angle);
				view.forward[2] = -0.15f;
				view.up[0] = 0.f;
				view.up[1] = 0.f;
				view.up[2] = 1.f;
			}
		}
#ifdef HALO_N64_ONLINE
		/* (an online game's player in a vehicle: the Link's view of it) */
		online_view = n64_online_view(window->local_player_index, &view);
#endif
		/* (a test's view or an online game's replaced the eye: not moved) */
		if (view.position[0] != smoothed[0] || view.position[1] != smoothed[1] || view.position[2] != smoothed[2])
			for (int k = 0; k < 3; k++)
			{
				cull_eye[k] = view.position[k];
				eye_moved[k] = 0.f;
			}
		{
			/* the clusters the eye can see (Halo's potentially visible set):
			the game's eye's, as the objects are culled from it (a view draws
			what it would draw from there; only the drawing moves) */
			struct eye_place *place = &eye_places[window_index];
			struct structure_bsp *bsp = global_structure_bsp_get();
			short cluster_index = eye_cluster(place, cull_eye);

			if (bsp && cluster_index != NONE && bsp->cluster_data.size > 0 && !n64_debug_flag("debug_no_pvs"))
			{
				view.visible_clusters = structure_bsp_get_cluster_pvs(bsp, cluster_index);
				view.cluster_count = (short)bsp->clusters.count;
			}
			n64_view_clusters = view.visible_clusters;
			n64_view_cluster_count = view.cluster_count;
			/* (the level is drawn from the drawn eye: that one's place) */
			view.eye_open = view.visible_clusters && n64_render_level_has_sight() &&
				eye_open(place, view.position);
		}
		render.local_player_index = window->local_player_index;
		render.window_index = window_index;
		render.camera = *camera;
		/* the view as it is drawn, for its frustum (n64_render_frustum_needed:
		its eye, directions and field of view -- a test's chase or spin view,
		an online game's view in a vehicle replace the camera's) */
		frustum_camera = *camera;
		frustum_camera.position.x = view.position[0];
		frustum_camera.position.y = view.position[1];
		frustum_camera.position.z = view.position[2];
		frustum_camera.forward.i = view.forward[0];
		frustum_camera.forward.j = view.forward[1];
		frustum_camera.forward.k = view.forward[2];
		frustum_camera.up.i = view.up[0];
		frustum_camera.up.j = view.up[1];
		frustum_camera.up.k = view.up[2];
		frustum_camera.vertical_field_of_view = view.vertical_field_of_view;
		frustum_view++;
		view.z_near_game = 0.f;
		if (player_control_get_zoom_level(window->local_player_index) != NONE)
		{
			view.z_near_game = view.z_near;
			view.z_near = scope_near(&view, window->local_player_index);
		}
		n64_render_view(&view);
		n64_render_view_cull_eye(cull_eye);
		if (report_frame)
		{
			/* (no world, no first person, and a view without a player has no
			HUD of the game's: the report alone) */
			n64_hud_carnage_prepare();
			n64_hud_rest(n64_game_engine_report_shown());
			if (n64_hud_begin(window_index, view.x0, view.y0, view.x1, view.y1))
				n64_game_engine_score_table();
			n64_hud_end();
			continue;
		}
		render_objects_for_view(window->local_player_index, window_index == 0 && n64_debug_flag("debug_chase"));
#ifdef HALO_N64_ONLINE
		/* (an online game: everything the Link's game has but the player's
		own unit) */
		n64_online_draw_objects();
#endif
		/* the geometry Halo builds each frame, after the view's objects and
		before its particles, as render.c draws it: the game engine's
		(King of the Hill's band, game_engine_king.c) and the objects'
		widgets (the flags' cloth); n64_dynamic.c */
		game_engine_post_rasterize_objects();
		render_widgets_for_view();
		if (!(window_index == 0 && n64_debug_flag("debug_chase")) && !n64_debug_flag("debug_no_first_person") &&
			!online_view)
		{
			first_person_begun = FALSE;
			first_person_weapon_render_update();
			first_person_motion = NULL;
			if (eye_moved[0] != 0.f || eye_moved[1] != 0.f || eye_moved[2] != 0.f)
			{
				/* (moved only: the eye's offset) */
				for (int k = 0; k < 3; k++)
				{
					eye_motion.pivot[k] = 0.f;
					eye_motion.move[k] = eye_moved[k];
				}
				eye_motion.turns = 0;
				eye_motion.legs = NULL;
				eye_motion.held_count = 0;
				first_person_motion = &eye_motion;
			}
			first_person_weapon_draw();
			first_person_motion = NULL;
		}
		/* the view's particles (the world's, if the first-person weapon did
		not already; then the first-person ones) */
		n64_render_view_particles();
		if (!n64_debug_flag("debug_no_hud"))
		{
			/* (the text's face, zoomed the scope, and the live score in
			memory, not while the HUD is recorded) */
			n64_hud_game_prepare();
#if defined(HALO_N64_PC_EXPANSION) || defined(HALO_N64_CUSTOM_MAPS)
			/* the unit's shield and health meters' sprite asked for before the
			rest of the HUD, and before the view's HUD recording begins (the
			room a recording keeps would leave it out; the PC maps' cartridges:
			n64_hud.c HUD_PACKING; a map whose HUD is packed) */
			if (n64_hud_packed())
				hud_n64_load_critical_first(window->local_player_index);
#endif
			/* the game's own HUD (port/n64/game/n64_hud_game.c) */
			if (n64_hud_begin(window_index, view.x0, view.y0, view.x1, view.y1))
			{
				extern int n64_firefight_status(char *text, int size);
				char status[64];
				/* the HUD's inset (Settings: HUD INSET, for a television's
				overscan): Halo lays its HUD out in the window's bounds (its
				corners, messages, scores, nav points' reach), so they shrink
				by it on every side meanwhile; the game's units are twice
				the N64's pixels */
				rectangle2d window_bounds = render.camera.window_bounds;
				int inset = n64_hud_inset();

				render.camera.window_bounds.x0 += inset * 2;
				render.camera.window_bounds.y0 += inset * 2;
				render.camera.window_bounds.x1 -= inset * 2;
				render.camera.window_bounds.y1 -= inset * 2;
				if (n64_render_hud_squeeze() < 1.f)
					widen_hud_window();
				interface_draw_screen();
				render.camera.window_bounds = window_bounds;
				/* Firefight's wave, lives and score, low in the middle (of
				the view as its HUD is drawn: n64_render_hud_rect) */
				if (n64_firefight_status(status, sizeof(status)))
				{
					int x0 = view.x0, y0 = view.y0, x1 = view.x1, y1 = view.y1;

					n64_render_hud_rect(&x0, &y0, &x1, &y1);
					n64_hud_text((x0 + x1) / 2 - 62, y1 - 16 - inset, 0xFFC0E0FF, status);
				}
				/* the scores' table at a game's end, over all of the view's HUD
				(n64_score_table.h) */
				n64_game_engine_score_table();
			}
			n64_hud_end();
		}
	}
	return;
}

void render_frame_pregame(
	struct render_window const *window,
	struct bitmap_data *bitmap)
{
	(void)window;
	(void)bitmap;
	render.frame_index++;
	render_frame_begin();
	return;
}

long n64_parked_vehicle(
	long object_index,
	float *center,
	float *radius)
{
	long vehicle_index = object_get_ultimate_parent(object_index);
	const struct object_datum *vehicle = object_get(vehicle_index);
	long child;

	if (vehicle->object.type != _object_type_vehicle || !TEST_FLAG(vehicle->object.flags, _object_at_rest_bit))
		return NONE;
	for (child = vehicle->object.first_child_object_index; child != NONE; child = object_get(child)->object.next_object_index)
	{
		if (TEST_FLAG(_object_mask_unit, object_get(child)->object.type))
			return NONE;
	}
	for (int k = 0; k < 3; k++)
		center[k] = vehicle->object.bounding_sphere_center.n[k];
	*radius = vehicle->object.bounding_sphere_radius;
	return vehicle_index;
}

int n64_level_between(
	const float *from,
	const float *to)
{
	extern int n64_collision_any_hit;
	struct collision_result hit;
	real_point3d point = {{from[0], from[1], from[2]}};
	real_vector3d vector = {{to[0] - from[0], to[1] - from[1], to[2] - from[2]}};
	int between;

	n64_collision_any_hit = 1;
	/* (not what Halo's own sight lines leave out: a glass, a wall that nobody
	sees, a fence) */
	between = collision_test_vector(FLAG(_collision_test_front_facing_surfaces_bit) |
		FLAG(_collision_test_ignore_two_sided_surfaces_bit) | FLAG(_collision_test_ignore_invisible_surfaces_bit) |
		FLAG(_collision_test_ignore_breakable_surfaces_bit) | FLAG(_collision_test_structure_bit),
		&point, &vector, NONE, &hit);
	n64_collision_any_hit = 0;
	return between;
}

void render_frame_present(
	const point2d *screenshot_index,
	struct bitmap_data *bitmap)
{
	(void)screenshot_index;
	(void)bitmap;
	render_frame_begin();
	/* (the views' 2D's phase: with the HUD at 640x240, the display) */
	n64_render_hud_phase();
	{
		/* START: the pause menu, over the frame (n64_game.c) */
		extern void n64_game_pause_frame(void);
		/* (a round's first frame: n64_game.c) */
		extern void n64_game_round_frame(void);

		n64_game_round_frame();
		n64_game_pause_frame();
	}
	n64_render_frame_end();
	frame_begun = FALSE;
	/* (a map's first frame: what was pressed while it loaded is forgotten) */
	if (n64_input_blocked == N64_INPUT_LOADING)
	{
		n64_input_blocked = 0;
		n64_input_clear_pressed();
	}
	if (vertical_blank_callback)
		vertical_blank_callback(0);
	return;
}
