/*
N64_PARTICLES.C

Halo's particles, simply: what an effect would have made (a muzzle flash,
sparks, dust, blood, an explosion's fireball) as a small pool of sprites
that fly in straight lines (gravity and drag their only physics), grow,
fade in and out and are drawn as rectangles facing the camera.

The effects' particle lists are not in the map: tools/n64/effects.py
writes each map's as records of its own in rom:/fx/<map>.fx, with a 128x64
I4 atlas of the particles' pictures (16x16 each, tinted by the particle's
colour). The index of the records and the atlas stay in RAM; a record is
read from the cartridge when its effect plays, into a small cache
(n64_fx_event, asked for by source/effects/effects.c, HALO_N64).

Drawing (n64_particles_draw, from n64_render.c): each particle is placed
on the screen by the view's camera and drawn as a textured rectangle with
the depth tiny3d's triangles would have there (rdpq's Z-override: tested,
not written), far ones first; the first-person ones (a muzzle flash on the
player's own gun) are kept in the camera's space and drawn after the
first-person weapon.

Explosions (grenades', rockets', tank shells', the needler's -- the effects
the converter lists in the file) are the N64's own: n64_explosion, from the
effect code where the effect begins, makes a flash, a fireball of puffs
that swell, rise and cool from white through orange to dark red, and a
little smoke that rises after it, each puff a billowy blob (made here, 32x32
I8) coloured hot in its middle and cooler at its edge (the combiner mixes
the two colours by the texel), all drawn like the particles.

The Xbox maps' flamethrower has a fire at its flame's end, where Halo's
explosion hurts (n64_flame_end).
*/

#include <libdragon.h>
#include <malloc.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "n64.h"
#include "n64_burn.h"
#include "n64_sniper_ribbon.h"
#include "n64_fx_format.h"
#include "n64_projectiles_module.h"

#define MAXIMUM_PARTICLES 128
#define CELL 16
#define CELLS 32
#define ATLAS_COLUMNS 8
#define ATLAS_BYTES 4096
#define CACHE_ENTRIES 12
#define SPAWNS_PER_SECOND 300.f
/* a particle's largest half-size in pixels, in a full-screen view */
#define MAXIMUM_PIXELS 20.f
/* the fires at flames' ends (n64_flame_end), drawn with the particles: this
flag of struct drawn's */
#define FLAME_END_FLAG 128
/* the flame's picture is fire to FLAME_END_SEEN texels from its middle, and
clear past FLAME_END_TEXELS (not drawn: a third of the pixels) */
#define FLAME_END_SEEN 5.4f
#define FLAME_END_TEXELS 6.5f
/* (their MAXIMUM_PIXELS: a fire at the eye takes no more of the RDP's time) */
#define FLAME_END_PIXELS 56.f
#define SPAWN_BURST 64.f

/* ---------- a shield's pop (SHIELD FLARE): its particles' own pictures

The converter writes, for each map, the pictures of its bipeds' shield
depleted effects' particles (tools/n64/effects.py PopPictures):
fx/<map>.pop gives each of those emitters one of the map's pictures, each
in fx/pop-<CRC-32>.pic (a bitmap's frames, I4; once a cartridge). The
table and the pictures' headers read at the map's load with SHIELD FLARE
on and kept with the map; the frames read at a pop (a DMA) and given back
when its last particle is gone, once the RDP has drawn it (the heap is the
model cache's); with it OFF nothing is read. */
#define POP_PICTURES 4
#define POP_FRAMES 8
#define POP_ENTRIES 32
#define POP_HEADER 48
#define POP_TEXELS 4096
struct pop_picture
{
	uint8_t frames, along, flags, fps_low, fps_high, minimum;
	uint16_t width, height, size; /* a frame's texels; the texels twice the radius spans */
	int8_t anchor[POP_FRAMES][2]; /* each frame's registration point */
	uint32_t rom; /* the frames' place on the cartridge */
	uint8_t *pixels; /* the frames one after another, width / 2 x height bytes each (in the table's frames) */
};
/* (room for the record of the deferred call that frees a pop's frames:
libdragon's rspq_deferred_call_t, 16 bytes, made by malloc) */
#define POP_CALL_ROOM 32
struct pop_table
{
	int entry_count, picture_count, loaded;
	uint8_t *frames; /* every picture's frames, one block, while a pop plays */
	void *room; /* held with them, given up for the deferred call that frees them */
	struct { uint16_t effect; uint8_t event, emitter, picture; } entries[POP_ENTRIES];
	uint32_t crc[POP_PICTURES];
	struct pop_picture pictures[POP_PICTURES];
};
/* the map's pops: its table, then its pictures (NULL: none) */
static struct pop_table *pops;
static void pop_free(void);
static void pop_find(const char *map_name);
static void pop_pictures_release(void);
#define MAXIMUM_EXPLOSIONS 8
#define MAXIMUM_EXPLOSION_EFFECTS 16
#define FIREBALL 32
/* an explosion's parts: the flash, the fireball's puffs, the smoke's */
#define FIRE_PUFFS 7
#define SMOKE_PUFFS 5
#define EXPLOSION_PUFFS (1 + FIRE_PUFFS + SMOKE_PUFFS)
/* seconds: the flash, the fireball, the smoke's start and its life */
#define FLASH_TIME 0.12f
#define FIRE_TIME 0.75f
#define SMOKE_START 0.3f
#define SMOKE_TIME 1.3f

/* how each kind of explosion looks: the fireball's radius (world units),
the colours from the flash to the coolest fire, the smoke's, and how much
smoke (0-1) */
static const struct explosion_look
{
	float radius;
	uint8_t flash[3], hot[3], warm[3], cool[3], smoke[3];
	float smoke_amount;
} explosion_looks[N64_EXPLOSION_KINDS] = {
	/* frag grenade */
	{1.1f, {255, 250, 225}, {255, 214, 120}, {250, 128, 40}, {140, 40, 18}, {64, 60, 56}, 1.f},
	/* plasma grenade: blue */
	{1.0f, {235, 245, 255}, {150, 210, 255}, {70, 130, 255}, {36, 46, 170}, {72, 82, 112}, 0.25f},
	/* rocket */
	{1.35f, {255, 250, 225}, {255, 210, 110}, {250, 120, 36}, {130, 36, 16}, {60, 56, 52}, 1.f},
	/* tank shell */
	{1.6f, {255, 250, 225}, {255, 205, 100}, {245, 112, 32}, {120, 32, 14}, {58, 54, 50}, 1.f},
	/* the needler's: pink */
	{0.6f, {255, 235, 250}, {255, 160, 235}, {230, 80, 205}, {110, 28, 100}, {80, 62, 80}, 0.15f},
	/* PC Fuel Rod: green plasma, distinct from a rocket or plasma grenade. */
	{1.15f, {245, 255, 210}, {210, 255, 110}, {100, 230, 36}, {38, 100, 20}, {58, 78, 45}, 0.3f},
};

struct explosion
{
	float position[3];
	float age;
	uint8_t kind, seed, live, paint;
};
/* Paint uses the old padding byte; both pools keep their original size. */
typedef char explosion_pool_size_check[sizeof(struct explosion) == 20 ? 1 : -1];

struct particle
{
	float position[3], velocity[3];
	float age, life, fade_in, fade_out;
	float radius, end_scale;
	float gravity, drag;
	uint32_t color; /* RGBA */
	uint8_t cell, flags;
	int8_t local_player;
};

struct fx_index
{
	uint16_t tag_index, size;
	uint32_t offset;
};

static struct
{
	struct particle particles[MAXIMUM_PARTICLES];
	/* which of them live, a bit each (next_living) */
	uint32_t living[MAXIMUM_PARTICLES / 32];
	int next;
	int live;
	/* the map's records: the index, the file's cartridge address, the atlas */
	struct fx_index *index;
	int index_count;
	uint32_t rom;
	/* Inclusive lower / exclusive upper record-file bounds; no bank heap copy. */
	uint32_t record_min, record_max;
	surface_t atlas;
	uint8_t cell_colours[CELLS][4];
	struct
	{
		int tag_index;
		uint8_t *data;
		unsigned long used;
	} cache[CACHE_ENTRIES];
	unsigned long clock;
	/* the spawn budget, and its share (half with three or four views: each
	particle is drawn in every view) */
	float tokens, budget;
	/* the menu's setting */
	int disabled;
	/* statistics */
	unsigned long spawned, drawn, reads, refused;
	/* explosions: the map's explosion effects (tag index, kind), those
	going on, the fireball's blob */
	struct { uint16_t tag_index; uint8_t kind, pad; } explosion_effects[MAXIMUM_EXPLOSION_EFFECTS];
	int explosion_effect_count;
	struct explosion explosions[MAXIMUM_EXPLOSIONS];
	int next_explosion;
	uint8_t explosion_seed, paint_splash_budget;
	surface_t fireball;
} fx;

static void particles_forget(void)
{
	memset(fx.particles, 0, sizeof(fx.particles));
	memset(fx.living, 0, sizeof(fx.living));
	fx.live = 0;
}

/* the first particle that lives, from i on; MAXIMUM_PARTICLES: none. (To ask
each particle itself took a line of the data cache for each of the 128, twice a
view) */
static inline int next_living(int i)
{
	for (; i < MAXIMUM_PARTICLES; i = (i | 31) + 1)
	{
		uint32_t living = fx.living[i >> 5] >> (i & 31);

		if (!living)
			continue;
		for (; !(living & 1); living >>= 1)
			i++;
		return i;
	}
	return MAXIMUM_PARTICLES;
}

/* Eight fading shot ribbons, each a bullet's joined moves from the muzzle:
224 bytes, no heap. */
static struct { float start[3], end[3], age; } sniper_ribbons[N64_SNIPER_RIBBONS];
static int next_sniper_ribbon;
/* I4: soft across the ribbon, even along it (a bullet's moves join into one
line from the muzzle), no opaque card. */
unsigned char n64_sniper_mask[32] __attribute__((aligned(16))) = {
    0,0,0,0,0,0,0,0,
    0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,
    0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,0xFF,
    0,0,0,0,0,0,0,0
};
static void reset_sniper_ribbons(void)
{
    for (int i = 0; i < N64_SNIPER_RIBBONS; i++) sniper_ribbons[i].age = N64_SNIPER_LIFE;
    next_sniper_ribbon = 0;
}
void n64_sniper_ribbon(const float *start, const float *end)
{
    if (fx.disabled) return;
    int index = next_sniper_ribbon;
    /* (a bullet's next tick joins its ribbon: one that ends where it starts
    and is still new -- two rounds in flight keep a ribbon each) */
    for (int i = 0; i < N64_SNIPER_RIBBONS; i++)
        if (sniper_ribbons[i].age < N64_SNIPER_HOLD && !memcmp(start, sniper_ribbons[i].end, sizeof(sniper_ribbons[i].end)))
        {
            memcpy(sniper_ribbons[i].end, end, sizeof(sniper_ribbons[i].end));
            return;
        }
    if (!sniper_ribbon_segment(start, end, sniper_ribbons[index].start, sniper_ribbons[index].end)) return;
    sniper_ribbons[index].age = 0.f;
    next_sniper_ribbon = (index + 1) & (N64_SNIPER_RIBBONS - 1);
}

/* ---------- projectiles: the setting, the module, the dots. The tracers,
trails and glows are a module, rom:/projectiles.dso (n64_projectiles.c),
loaded here only while PROJECTILES (Settings, n64_projectiles_set_mode) is
LIGHT, HEAVY or FULL: after the map's first frame where the heap holds it
beside every model of the map, the memory of the HUD's spare parts counted as
free (projectiles_module_first), else no earlier than
PROJECTILE_HOLD_FRAMES after the map's load; and as long after
the module's last give-back (twice as long after each give-back in the
map, up to 16 times: it does not come and go), and only into room the heap
has with PROJECTILE_HEAP_FREE besides -- the model cache's own margin, so
that its load never leaves a model short -- dropping nothing for it; asked again
PROJECTILE_REFUSED_FRAMES after a refusal. It is the first memory given
back: when another model, or a HUD image, finds the heap short
(n64_projectiles_give_back, from n64_render.c and n64_hud.c). Where memory is
short, tracers and glows are not drawn. The dots of projectiles whose model
had no room (n64_projectile_dot_next) are the program's, whatever the module
and the setting. */
#define PROJECTILES_MODULE "rom:/projectiles.dso"
#define PROJECTILES_FULL_MODULE "rom:/projectiles_full.dso"
/* (n64_render.c MODEL_HEAP_MARGIN) */
#define PROJECTILE_HEAP_FREE (96 * 1024)
#define PROJECTILE_HOLD_FRAMES 120
/* after the heap had not the module's room: asked again 60 frames later
(the room test walks the heap, ~0.1 ms), not in the next frame */
#define PROJECTILE_REFUSED_FRAMES 60
/* what the module and the FULL part take, the links' temporaries besides
(23.7 and 9.5 KB stay) */
#define PROJECTILE_MODULE_ROOM (48 * 1024)

static uint8_t projectile_mode = 1, projectile_map_mode, projectile_views = 1, projectile_map_live;
static unsigned long projectile_frame, projectile_hold;
/* the frame time smoothed over about 8 frames, kept across the module's
loads (the HEAVY trails' life, n64_projectiles.c) */
static float projectile_frame_time = 1.f / 30.f;
/* the module's give-backs in this map (its hold doubles with each) */
static uint8_t projectile_gives;
/* the map's first frame not yet asked whether the module fits */
static uint8_t projectile_first;
/* the module came in after the last tick: it knows of no move yet */
static uint8_t projectile_unmoved;
/* the charged shot's trail's texture (n64_projectiles_module.h; made by hand):
a bright line, and fainter ones that wind round it */
const unsigned char n64_projectiles_charged_texels[256] __attribute__((aligned(16))) =
{
	0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
	0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
	0x00, 0x00, 0x01, 0x01, 0x00, 0x00, 0x00, 0x00, 0x01, 0x02, 0x01, 0x01, 0x01, 0x01, 0x00, 0x00,
	0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x02, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
	0x02, 0x27, 0x3A, 0x3A, 0x3A, 0x27, 0x15, 0x04, 0x04, 0x01, 0x02, 0x15, 0x01, 0x04, 0x02, 0x01,
	0x01, 0x01, 0x01, 0x01, 0x01, 0x15, 0x02, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01,
	0x5C, 0x15, 0x04, 0x04, 0x15, 0x15, 0x15, 0x04, 0x02, 0x01, 0x01, 0x02, 0x27, 0x15, 0x15, 0x27,
	0x02, 0x01, 0x02, 0x15, 0x27, 0x02, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0x01, 0x15,
	0x15, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x3A, 0x5C, 0x3A,
	0x7F, 0x3A, 0x5C, 0x3A, 0x3A, 0x3A, 0x3A, 0x27, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x3A, 0x5C,
	0x27, 0x27, 0x27, 0x27, 0x27, 0x27, 0x27, 0x27, 0x27, 0x27, 0x27, 0x27, 0x27, 0x27, 0x3A, 0x9F,
	0x7F, 0xDF, 0xEF, 0xEF, 0xDF, 0xBF, 0x9F, 0x9F, 0x7F, 0x5C, 0x3A, 0x3A, 0x3A, 0x7F, 0x7F, 0x27,
	0x5C, 0x5C, 0x5C, 0x5C, 0x5C, 0x5C, 0x5C, 0x5C, 0x5C, 0x7F, 0x7F, 0x7F, 0x9F, 0x9F, 0x9F, 0x9F,
	0x9F, 0x9F, 0x9F, 0x9F, 0x9F, 0x7F, 0x7F, 0x7F, 0x7F, 0x9F, 0x9F, 0x9F, 0x9F, 0x7F, 0x5C, 0x5C,
	0xEF, 0xEF, 0xEF, 0xEF, 0xEF, 0xEF, 0xEF, 0xEF, 0xEF, 0xEF, 0xEF, 0xEF, 0xEF, 0xFF, 0xFF, 0xFF,
	0xFF, 0xFF, 0xFF, 0xFF, 0xEF, 0xEF, 0xEF, 0xEF, 0xEF, 0xEF, 0xEF, 0xEF, 0xEF, 0xEF, 0xEF, 0xEF,
};
/* the module's glows' texture (n64_projectiles_module.h): a soft round
falloff, 1 - r^2 squared, the top left quarter of 16x16 I4 */
const unsigned char n64_projectile_glow_texels[32] __attribute__((aligned(16))) = {
	0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x12, 0x00, 0x01, 0x23, 0x44, 0x00, 0x12, 0x45, 0x67,
	0x00, 0x24, 0x68, 0x9A, 0x01, 0x35, 0x8A, 0xBC, 0x01, 0x46, 0x9B, 0xDE, 0x02, 0x47, 0xAC, 0xEF,
};
/* the module's memory, and its entry points while it is in; and the FULL
part's (rom:/projectiles_full.dso: FULL's long contrails, at FULL only) */
static void *projectile_module, *projectile_full_module;
const struct n64_projectiles_entries *n64_projectiles_entry;
const struct n64_projectiles_full_entries *n64_projectiles_full_entry;

void n64_projectiles_set_mode(int mode)
{
	projectile_mode = (uint8_t)(mode >= 0 && mode <= 3 ? mode : 1);
}

int n64_projectiles_give_back(void)
{
	/* (the HUD's text face and scope with it, n64_hud.c) */
	int given = n64_hud_give_back_spare();

	if (!projectile_module)
		return given;
	/* (the FULL part first: the projectiles' module calls it) */
	if (projectile_full_module)
	{
		n64_projectiles_full_entry = NULL;
		n64_module_free(projectile_full_module);
		projectile_full_module = NULL;
	}
	n64_projectiles_entry = NULL;
	n64_module_free(projectile_module);
	projectile_module = NULL;
	/* (the frame's later views gather its objects again: the needles the
	module drew by their glows are drawn by their models) */
	n64_render_gather_again();
	projectile_hold = projectile_frame + ((unsigned long)PROJECTILE_HOLD_FRAMES << projectile_gives);
	if (projectile_gives < 4)
		projectile_gives++;
	return 1;
}

/* the map's: the setting taken, nothing kept (n64_particles_load: live;
n64_particles_release: no map, and no dots) */
static void projectiles_reset(int mode, int live)
{
	n64_projectiles_give_back();
	projectile_map_mode = (uint8_t)mode;
	projectile_map_live = (uint8_t)live;
	projectile_hold = projectile_frame + PROJECTILE_HOLD_FRAMES;
	projectile_gives = 0;
	projectile_first = 1;
}

/* the first frames of a map, until its first drawn one has loaded a model:
whether there is room for the module now. The HUD's spare parts (its text
face, the live score, ...: n64_hud_spare_bytes) count as room, for they rank
below it, and they stay: the sum holds every model that the map can show, and
now they are in nobody's way. When the models do come and the heap is short,
the live score goes first, then the others with the module (model_give_way) */
static __attribute__((cold, noinline)) void projectiles_module_first(void)
{
	int room = n64_render_room_beside_models(PROJECTILE_MODULE_ROOM);

	if (!room)
		room = n64_render_room_beside_models(PROJECTILE_MODULE_ROOM - n64_hud_spare_bytes());
	projectile_first = room < 0;
	if (room > 0)
		projectile_hold = projectile_frame;
}

/* the module in, where the setting wants it, the hold is over and the heap
has its room (a frame's: n64_particles_update) */
static void projectiles_module_start(void)
{
	void *address;

	if (!projectile_map_mode || projectile_module)
		return;
	if (projectile_first)
		projectiles_module_first();
	if (projectile_frame < projectile_hold)
		return;
	/* (the HUD's text face and scope rank below it) */
	projectile_module = n64_hud_spare_module(PROJECTILES_MODULE, N64_PROJECTILES_ENTRIES, PROJECTILE_HEAP_FREE, &address);
	if (!projectile_module)
	{
		projectile_hold = projectile_frame + PROJECTILE_REFUSED_FRAMES;
		return;
	}
	n64_projectiles_entry = (const struct n64_projectiles_entries *)address;
	/* (FULL: its part too, where the heap has its room and the margin besides;
	else the module draws HEAVY) */
	if (projectile_map_mode == 3 && (projectile_full_module = n64_hud_spare_module(PROJECTILES_FULL_MODULE,
		N64_PROJECTILES_FULL_ENTRIES, PROJECTILE_HEAP_FREE, &address)))
		n64_projectiles_full_entry = (const struct n64_projectiles_full_entries *)address;
	n64_projectiles_entry->begin(projectile_map_mode, projectile_frame_time);
}

static void make_fireball(void);
static int enhanced_fx;
static unsigned char flame_cell;

/* ---------- the fire at a flame's end. An Xbox map's flame that hits nothing
explodes 2.5 units from the gun, and hurts whoever is within
FLAME_END_RADIUS of that place; the explosion has no picture of its own
(weapons\flamethrower\effects\flame detonation: only the damage). 15 of
them a second keep one fire a shooter there, that does not pulse with them
(n64_burn.h) and is gone soon after the last. Visual only. */
static struct n64_flame_ends flame_ends;
/* (the players' edges wait for it too: n64_burn.c) */
struct n64_burn_gate n64_burn_gate;

/* a flame ended in the air: stream its shooter */
void n64_flame_end(long stream, const float *position)
{
	n64_flame_ends_strike(&flame_ends, &n64_burn_gate, stream, position);
}

/* a frame of dt seconds of the game's, the gate's first, which goes by the
frame's real ones (source/main/main.c). In a function of its own: every frame
runs its caller, few run this */
static __attribute__((noinline)) void flame_ends_update(float dt)
{
	extern float main_get_seconds_elapsed(void);

	n64_burn_gate_step(&n64_burn_gate, dt, main_get_seconds_elapsed());
	n64_flame_ends_step(&flame_ends, &n64_burn_gate, dt);
}

/* nothing burns, as at a map's start */
static void burns_reset(void)
{
	flame_ends.count = 0;
	n64_burn_gate_clear(&n64_burn_gate);
	n64_burn_reset();
}

/* The fire of the PC version's flamethrower: each of its flames in flight (a
projectile; Halo's own particle system is not drawn here) is a picture where the
flame is, with a trail (place_trails). A shot is two flames, a shot every 2.5
ticks, and a flame flies for 1.3 seconds: some thirty in the air for one gun.
As particles behind each flame they asked for three times the budget that all
effects share: most were refused, the fire broke off at the nozzle, and the
other effects lost their share. (The Xbox maps' flame: n64_flame_trail.)
Here: a list of the flames. A flame enters on its first tick (n64_flame) and
its place is read from the game once a frame; gone, it fades out where it ended
(n64_flame_stops; left, in 64ths of a second as its age) and gives its place to
the list's last. With the list full a new flame takes the place of the one
farthest gone. No heap */
#define FLAMES 160
#define FLAME_FADE 10
/* the 64ths that a flame grows, its radii in world units, and the 64ths until
it has cooled from yellow to orange */
#define FLAME_GROWS 26
#define FLAME_SMALL 0.06f
#define FLAME_LARGE 0.2f
#define FLAME_COOLS 51
/* the most flames in a view: one, two, three or four players; and the most
pictures of them there, with those of their trails (place_trails): 112 a frame */
#define FLAMES_DRAWN 40
#define FLAME_PICTURES 80
static const uint8_t flames_drawn[4] = {FLAMES_DRAWN, 28, 18, 18};
static const uint8_t flame_pictures[4] = {FLAME_PICTURES, 56, 36, 28};
/* a trail's length in ticks (at most), its pictures' distance in radii (what
shows of a flame is about half its picture), and what the longest one's end has
lost of the flame's size and of its strength */
#define FLAME_TRAIL 6
#define TRAIL_STEP 0.75f
#define TRAIL_THINS 0.45f
#define TRAIL_FADES 0.7f
#define TRAIL_NEAR 2.f
static struct flame
{
	float position[3];
	int32_t projectile, shooter;
	uint8_t age, left, in_the_air; /* (2: it sticks to a body, since the last frame) */
	/* the tick it entered, and how many ticks later its shooter's next shot did
	(0: none yet, or more than FLAME_TRAIL, or no shooter) */
	uint8_t tick, next;
	int8_t way[3]; /* its velocity, 512ths of a unit a tick */
} flames[FLAMES];
static int flames_live;
static uint8_t flames_clock; /* 64ths of a second: their swelling */
/* the last flame that each of the game's objects was: its number's high half */
unsigned short n64_flame_of[N64_FLAME_OBJECTS];
void n64_particles_set_enhanced(int on) { enhanced_fx = !!on; }
int n64_particles_enhanced(void) { return enhanced_fx; }

/* the explosions' fireball, made at boot (n64_main.c): made with the first
map it was kept above that map's image (n64_anim.c) */
void n64_particles_reserve(void)
{
	if (!fx.fireball.buffer)
		make_fireball();
}

static void fx_free(void)
{
	for (int i = 0; i < CACHE_ENTRIES; i++)
	{
		free(fx.cache[i].data);
		fx.cache[i].data = NULL;
		fx.cache[i].tag_index = -1;
	}
	free(fx.index);
	fx.index = NULL;
	fx.index_count = 0;
	if (fx.atlas.buffer)
		surface_free(&fx.atlas);
	fx.rom = 0;
	fx.record_min = fx.record_max = 0;
	fx.explosion_effect_count = 0;
	memset(fx.cell_colours, 0, sizeof(fx.cell_colours));
}

/* the map's effects given back (the fireball stays): at the end of a game
(n64_game_free_map), as n64_hud_release; the RSP and the RDP done with the
atlas first */
void n64_particles_release(void)
{
	rspq_wait();
	fx_free();
	pop_free();
	flame_cell = 0;
	reset_sniper_ribbons();
	projectiles_reset(0, 0);
	particles_forget();
	memset(fx.explosions, 0, sizeof(fx.explosions));
	burns_reset();
	if (N64_PC_FLAMES)
	{
		memset(n64_flame_of, 0, sizeof(n64_flame_of));
		flames_live = 0;
	}
}

/* a small hash: 0..1 */
static float hash2(int x, int y, int seed)
{
	unsigned n = (unsigned)x * 374761393u + (unsigned)y * 668265263u + (unsigned)seed * 2147483647u;

	n = (n ^ (n >> 13)) * 1274126177u;
	return (float)((n ^ (n >> 16)) & 0xFFFF) / 65535.f;
}

/* value noise at a scale, bilinear */
static float value_noise(float x, float y, int seed)
{
	int ix = (int)floorf(x), iy = (int)floorf(y);
	float fx_ = x - ix, fy = y - iy;
	float a = hash2(ix, iy, seed), b = hash2(ix + 1, iy, seed);
	float c = hash2(ix, iy + 1, seed), d = hash2(ix + 1, iy + 1, seed);

	fx_ = fx_ * fx_ * (3.f - 2.f * fx_);
	fy = fy * fy * (3.f - 2.f * fy);
	return (a + (b - a) * fx_) + ((c + (d - c) * fx_) - (a + (b - a) * fx_)) * fy;
}

/* the fireball's puff: a few soft lumps, roughened by noise, I8 (its
intensity the alpha and the mix of the puff's colours) */
static void make_fireball(void)
{
	static const float lumps[7][3] = {
		{0.f, 0.f, 0.62f}, {0.30f, 0.12f, 0.38f}, {-0.27f, 0.20f, 0.36f}, {0.06f, -0.32f, 0.38f},
		{-0.24f, -0.24f, 0.32f}, {0.32f, -0.20f, 0.30f}, {-0.04f, 0.34f, 0.32f},
	};

	fx.fireball = surface_alloc(FMT_I8, FIREBALL, FIREBALL);
	if (!fx.fireball.buffer)
		return;
	for (int y = 0; y < FIREBALL; y++)
	{
		uint8_t *row = (uint8_t *)fx.fireball.buffer + y * fx.fireball.stride;

		for (int x = 0; x < FIREBALL; x++)
		{
			float u = (x + 0.5f) / (FIREBALL / 2) - 1.f, v = (y + 0.5f) / (FIREBALL / 2) - 1.f;
			float value = 0.f, noise;

			for (int i = 0; i < 7; i++)
			{
				float du = u - lumps[i][0], dv = v - lumps[i][1];
				float d = (du * du + dv * dv) / (lumps[i][2] * lumps[i][2]);

				if (d < 1.f)
					value += (1.f - d) * (1.f - d);
			}
			noise = value_noise(x * 0.25f, y * 0.25f, 1) * 0.6f + value_noise(x * 0.5f, y * 0.5f, 2) * 0.4f;
			value *= 0.55f + 0.7f * noise;
			/* (nothing at the square's edge) */
			value *= n64_max_f(0.f, 1.f - (u * u + v * v)) * 1.6f;
			row[x] = value >= 1.f ? 255 : value <= 0.f ? 0 : (uint8_t)(value * 255.f);
		}
	}
	data_cache_hit_writeback(fx.fireball.buffer, fx.fireball.stride * FIREBALL);
}

/* A failed load publishes no index, atlas, bank address or explosion list. */
static int fx_file_bytes(FILE *file, uint32_t *bytes)
{
    long end;
    if (fseek(file, 0, SEEK_END) || (end = ftell(file)) < 0 || (uint64_t)end > 0x7fffffffu) return 0;
    *bytes = (uint32_t)end;
    return !fseek(file, 0, SEEK_SET);
}

static int fx_read_at(FILE *file, uint32_t offset, void *out, size_t bytes)
{
    return !fseek(file, (long)offset, SEEK_SET) && fread(out, 1, bytes, file) == bytes;
}

static int fx_rom_span(uint32_t rom, uint32_t offset, uint32_t size)
{
    uint32_t padded = (size + 15u) & ~15u;
    if (!rom || size > 65535u || offset > UINT32_MAX - rom) return 0;
    return padded && padded - 1u <= UINT32_MAX - (rom + offset);
}

static int fx_bank_validate(FILE *file, uint32_t identity, uint32_t *minimum, uint32_t *maximum)
{
    uint8_t header[32], scratch[256];
    uint32_t bytes, crc = 0xffffffffu;
    if (!fx_file_bytes(file, &bytes) || !fx_read_at(file, 0, header, sizeof(header)) ||
        !n64_fx_bank_header(header, bytes, identity, minimum, maximum)) return 0;
    for (uint32_t offset = *minimum, reads = 0; offset < *maximum; reads++) {
        uint32_t count = *maximum - offset;
        if (count > sizeof(scratch)) count = sizeof(scratch);
        /* (the loading screen moves through the bank's check, 64 KB a step:
        half a second on Infinity in the emulator (ares); n64_loading.c) */
        if ((reads & 255) == 255)
            n64_loading_step(0.67f + 0.02f * (float)(offset - *minimum) / (float)(*maximum - *minimum));
        if (fread(scratch, 1, count, file) != count) return 0;
        crc = n64_fx_crc32_update(crc, scratch, count);
        offset += count;
    }
    return (crc ^ 0xffffffffu) == identity;
}

/* Record shape/table checks stream through bounded stack storage. No record
   allocation is added to map loading, even for the largest bank record. */
static int fx_file_record(FILE *file, uint32_t offset, uint32_t bytes)
{
    uint8_t head[4], scratch[256];
    uint32_t events, emitters, first, previous = 0, seen = 0;
    if (!fx_read_at(file, offset, head, sizeof(head))) return 0;
    events = n64_fx_be16(head); emitters = n64_fx_be16(head + 2);
    first = (4u + 2u * (events + 1u) + 3u) & ~3u;
    if (bytes < 8 || first > bytes || bytes - first != emitters * N64_FX_EMITTER_BYTES) return 0;
    for (uint32_t remaining = 2u * (events + 1u); remaining;) {
        uint32_t count = remaining > sizeof(scratch) ? sizeof(scratch) : remaining;
        if (fread(scratch, 1, count, file) != count) return 0;
        for (uint32_t i = 0; i < count; i += 2) {
            uint32_t current = n64_fx_be16(scratch + i);
            if ((!seen && current) || current < previous || current > emitters) return 0;
            previous = current; seen++;
        }
        remaining -= count;
    }
    return previous == emitters;
}

__attribute__((cold)) void n64_particles_load(const char *map_name)
{
    char path[48];
    uint8_t header[32], colours[CELLS][4], explosions[MAXIMUM_EXPLOSION_EFFECTS][4];
    struct n64_fx_layout layout;
    struct fx_index *index = NULL;
    surface_t atlas = {0};
    FILE *file = NULL, *bank = NULL, *records;
    uint32_t map_bytes, rom, record_min, record_max;
    int ok = 0;

    reset_sniper_ribbons();
    projectiles_reset(projectile_mode, 1);
    /* (a shield pop's table, with SHIELD FLARE on: its pictures at the
    first pop) */
    pop_find(map_name);
    n64_paint_reset(map_name);
    fx_free();
    flame_cell = 0;
    particles_forget();
    burns_reset();
    memset(fx.explosions, 0, sizeof(fx.explosions)); fx.paint_splash_budget = 4;
    if (!fx.fireball.buffer) make_fireball();

    if (!map_name || snprintf(path, sizeof(path), "fx/%s.fx", map_name) >= (int)sizeof(path)) goto done;
    rom = dfs_rom_addr(path);
    if (snprintf(path, sizeof(path), "rom:/fx/%s.fx", map_name) >= (int)sizeof(path)) goto done;
    file = fopen(path, "rb");
    if (!file || !rom || !fx_file_bytes(file, &map_bytes) ||
        !fx_read_at(file, 0, header, sizeof(header)) || !n64_fx_map_header(header, map_bytes, &layout)) goto done;

    records = file; record_min = layout.record_min; record_max = layout.record_max;
    if (layout.version == 3) {
        rom = dfs_rom_addr("fx/records.bank");
        bank = fopen("rom:/fx/records.bank", "rb");
        if (!bank || !rom || !fx_bank_validate(bank, layout.identity, &record_min, &record_max)) goto done;
        records = bank;
    }
    index = malloc(sizeof(struct fx_index) * (layout.count ? layout.count : 1));
    if (!index) goto done;
    for (int i = 0; i < layout.count; i++) {
        uint8_t entry[8];
        if (!fx_read_at(file, layout.index_offset + (uint32_t)i * 8, entry, sizeof(entry))) goto done;
        index[i].tag_index = n64_fx_be16(entry); index[i].size = n64_fx_be16(entry + 2);
        index[i].offset = n64_fx_be32(entry + 4);
        if ((i && index[i].tag_index <= index[i - 1].tag_index) ||
            !n64_fx_record_span(record_min, record_max, index[i].offset, index[i].size) ||
            !fx_rom_span(rom, index[i].offset, index[i].size) ||
            !fx_file_record(records, index[i].offset, index[i].size)) goto done;
    }
    atlas = surface_alloc(FMT_I4, ATLAS_COLUMNS * CELL, ATLAS_BYTES * 2 / (ATLAS_COLUMNS * CELL));
    if (!atlas.buffer || !fx_read_at(file, layout.atlas_offset, atlas.buffer, ATLAS_BYTES) ||
        !fx_read_at(file, layout.atlas_offset + ATLAS_BYTES, colours, sizeof(colours))) goto done;
    if (layout.explosions && !fx_read_at(file, layout.explosions_offset, explosions, (size_t)layout.explosions * 4)) goto done;
    for (int i = 0; i < layout.explosions; i++)
        if (explosions[i][2] >= N64_EXPLOSION_KINDS || explosions[i][3] ||
            (i && n64_fx_be16(explosions[i]) <= n64_fx_be16(explosions[i - 1]))) goto done;

    /* No persistent bank allocation and no visible half-loaded map state. */
    data_cache_hit_writeback(atlas.buffer, ATLAS_BYTES);
    fx.index = index; index = NULL;
    fx.atlas = atlas; memset(&atlas, 0, sizeof(atlas));
    memcpy(fx.cell_colours, colours, sizeof(colours));
    for (int i = 0; i < layout.explosions; i++) {
        fx.explosion_effects[i].tag_index = n64_fx_be16(explosions[i]);
        fx.explosion_effects[i].kind = explosions[i][2]; fx.explosion_effects[i].pad = 0;
    }
    fx.explosion_effect_count = layout.explosions;
    fx.record_min = record_min; fx.record_max = record_max;
    flame_cell = layout.flame_cell;
    fx.rom = rom;
    fx.index_count = layout.count;
    ok = 1;
done:
    if (bank) fclose(bank);
    if (file) fclose(file);
    free(index);
    if (atlas.buffer) surface_free(&atlas);
    if (!ok) fx_free();
    debugf("n64: particles for %d effects of %s, %d explosions%s\n", fx.index_count,
        map_name ? map_name : "(invalid)", fx.explosion_effect_count, ok ? "" : " (invalid or missing FX data)");
}

int n64_explosion_kind(int effect_tag_index)
{
	for (int i = 0; i < fx.explosion_effect_count; i++)
	{
		if (fx.explosion_effects[i].tag_index == effect_tag_index)
			return fx.explosion_effects[i].kind < N64_EXPLOSION_KINDS ? fx.explosion_effects[i].kind : -1;
	}
	return -1;
}

void n64_explosion(const float position[3], int kind)
{
	struct explosion *e = &fx.explosions[fx.next_explosion];

	if (fx.disabled || kind < 0 || kind >= N64_EXPLOSION_KINDS)
		return;
	if (n64_paint_enabled())
	{
		n64_paint_splash(position, explosion_looks[kind].radius, -1);
		return;
	}
	/* (full: the oldest goes) */
	fx.next_explosion = (fx.next_explosion + 1) % MAXIMUM_EXPLOSIONS;
	memcpy(e->position, position, sizeof(e->position));
	e->age = 0.f;
	e->kind = (uint8_t)kind;
	e->seed = fx.explosion_seed;
	fx.explosion_seed += 37;
	e->live = 1;
	e->paint = 0;
}

/* Authored impact leaves only: firing, muzzle, Flame jet/pilot and ambient
   effects never enter this path. Called once per effect event, not per drop. */
int n64_paint_effect(const char *name)
{
	const char *leaf;
	if (!name || (strncmp(name, "weapons\\", 8) && strncmp(name, "vehicles\\", 9))) return 0;
	leaf = strrchr(name, '\\');
	if (!leaf) return 0;
	leaf++;
	if (strstr(leaf, "impact")) return 1;
	if (strstr(leaf, "explosion") || (strstr(leaf, "detonat") && strcmp(leaf, "detonation start"))) return 2;
	return 0;
}

void n64_paint_splash(const float position[3], float radius, int color)
{
	struct explosion *e;
	unsigned char size;
	if (fx.disabled || !n64_paint_enabled() || !position || !isfinite(radius) || radius <= 0.f) return;
	for (int k = 0; k < 3; k++) if (!isfinite(position[k])) return;
	/* Paint reuses kind as a quantized size. It is never an explosion index. */
	size = (unsigned char)(n64_min_f(2.5f, n64_max_f(.125f, radius)) * 32.f + .5f);
	/* A surface decal can follow its effect in the same update. Merge that
   pair once here, before any per-view/per-drop work, and adopt its ink hue. */
	for (int i = 0; i < MAXIMUM_EXPLOSIONS; i++)
	{
		float distance = 0.f;
		e = &fx.explosions[i];
		if (!e->live || !e->paint || e->age > .05f) continue;
		for (int k = 0; k < 3; k++) { float d = e->position[k] - position[k]; distance += d * d; }
		if (distance > .0625f) continue;
		if (color >= 0 && color < 6) e->paint = (unsigned char)(color + 1);
		if (size > e->kind) e->kind = size;
		return;
	}
	if (fx.paint_splash_budget <= 0) return;
	fx.paint_splash_budget--;
	e = &fx.explosions[fx.next_explosion];
	fx.next_explosion = (fx.next_explosion + 1) % MAXIMUM_EXPLOSIONS;
	memcpy(e->position, position, sizeof(e->position));
	e->age = 0.f;
	e->kind = size;
	e->seed = fx.explosion_seed;
	fx.explosion_seed += 37;
	e->live = 1;
	e->paint = (unsigned char)((color >= 0 && color < 6 ? color : e->seed % 6) + 1);
}

/* an effect's record (by binary search of the index; read from the
cartridge into the cache), or NULL */
static const uint8_t *fx_record(int tag_index)
{
	int low = 0, high = fx.index_count - 1, slot = 0;

	fx.clock++;
	for (int i = 0; i < CACHE_ENTRIES; i++)
	{
		if (fx.cache[i].data && fx.cache[i].tag_index == tag_index)
		{
			fx.cache[i].used = fx.clock;
			return fx.cache[i].data;
		}
	}
	/* (a free entry, else the least recently used) */
	for (int i = 0; i < CACHE_ENTRIES; i++)
	{
		if (!fx.cache[i].data)
		{
			slot = i;
			break;
		}
		if (fx.cache[i].used < fx.cache[slot].used)
			slot = i;
	}
	while (low <= high)
	{
		int middle = (low + high) / 2;
		struct fx_index const *entry = &fx.index[middle];

		if (entry->tag_index == tag_index)
		{
			int size = (entry->size + 15) & ~15;

			if (!n64_fx_record_span(fx.record_min, fx.record_max, entry->offset, entry->size) ||
				!fx_rom_span(fx.rom, entry->offset, entry->size)) return NULL;
			free(fx.cache[slot].data);
			fx.cache[slot].tag_index = -1;
			fx.cache[slot].data = n64_hud_spare_memalign(16, size);
			if (!fx.cache[slot].data)
				return NULL;
			data_cache_hit_writeback_invalidate(fx.cache[slot].data, size);
			dma_read(fx.cache[slot].data, fx.rom + entry->offset, size);
			if (!n64_fx_record_memory(fx.cache[slot].data, entry->size)) {
				free(fx.cache[slot].data); fx.cache[slot].data = NULL;
				return NULL;
			}
			fx.cache[slot].tag_index = tag_index;
			fx.cache[slot].used = fx.clock;
			fx.reads++;
			return fx.cache[slot].data;
		}
		if (entry->tag_index < tag_index)
			low = middle + 1;
		else
			high = middle - 1;
	}
	return NULL;
}

const struct n64_fx_emitter *n64_fx_event(int effect_tag_index, int event_index, int *count)
{
	const uint8_t *record;
	const uint16_t *head;
	int events, first, last;

	*count = 0;
	if (!fx.index_count || !(record = fx_record(effect_tag_index)))
		return NULL;
	head = (const uint16_t *)record;
	events = head[0];
	if (event_index < 0 || event_index >= events)
		return NULL;
	first = head[2 + event_index];
	last = head[3 + event_index];
	*count = last - first;
	return (const struct n64_fx_emitter *)(record + ((4 + 2 * (events + 1) + 3) & ~3)) + first;
}

void n64_particle_spawn(const struct n64_particle_spawn *spawn)
{
	int const slot = fx.next;
	uint32_t const bit = 1u << (slot & 31);
	struct particle *p = &fx.particles[slot];

	if (fx.disabled)
		return;
	/* (a budget: ~300 a second, bursts of up to 64 -- a muzzle flash or an
	impact gets through, a stream cannot fill the pool) */
	if (fx.tokens < 1.f)
	{
		fx.refused++;
		return;
	}
	fx.tokens -= 1.f;

	/* (full: the oldest goes) */
	fx.next = (fx.next + 1) % MAXIMUM_PARTICLES;
	if (!(fx.living[slot >> 5] & bit))
		fx.live++;
	fx.living[slot >> 5] |= bit;
	memcpy(p->position, spawn->position, sizeof(p->position));
	memcpy(p->velocity, spawn->velocity, sizeof(p->velocity));
	p->age = 0.f;
	/* (a muzzle flash lives ~30 ms, less than a frame: at least 80, so that
	it is drawn at all; a shield pop's picture plays its frames over its own
	life, effects.c) */
	if (spawn->flags & N64_PARTICLE_POP)
		p->life = spawn->life > 0.01f ? spawn->life : 0.01f;
	else
	{
		p->life = spawn->life > 0.08f ? spawn->life : 0.08f;
		if (enhanced_fx && p->life < 0.11f) p->life = 0.11f;
	}
	p->fade_in = spawn->fade_in;
	p->fade_out = spawn->fade_out;
	p->radius = spawn->radius;
	if (enhanced_fx && (spawn->flags & N64_PARTICLE_FIRST_PERSON)) p->radius *= 1.08f;
	p->end_scale = spawn->end_scale;
	p->gravity = spawn->gravity;
	p->drag = spawn->drag;
	p->color = spawn->color;
	p->cell = spawn->cell;
	p->flags = spawn->flags;
	p->local_player = spawn->local_player;
	fx.spawned++;
}

/* The Xbox maps' flame, each tick: it flies almost three times as fast as the
PC version's, and one picture a flame leaves gaps between them. So it keeps an
expanding trail of particles, within the budget that all effects share: eight
ticks in the air, it asks for a third of that at most */
void n64_flame_trail(const float *position, const float *velocity)
{
	struct n64_particle_spawn p = {0};
	for (int k = 0; k < 3; k++)
	{
		p.position[k] = position[k];
		p.velocity[k] = velocity[k] * 3.f;
	}
	p.velocity[2] += 0.12f;
	p.radius = 0.055f;
	p.end_scale = enhanced_fx ? 3.2f : 2.f;
	p.life = enhanced_fx ? 0.32f : 0.2f;
	p.fade_in = 0.025f;
	p.fade_out = 0.18f;
	p.drag = 2.f;
	p.color = 0xFFB040D0;
	p.cell = flame_cell;
	p.flags = N64_PARTICLE_FLAME;
	p.local_player = -1;
	n64_particle_spawn(&p);
}

/* a flame's first tick (projectile_update) */
void n64_flame(long projectile_index, const float *position, long shooter, long tick)
{
	struct flame *f = &flames[flames_live];

	/* (the shot before it has its next one; those of nobody are not one stream) */
	for (int i = 0; i < flames_live && shooter != -1; i++)
	{
		int later = (uint8_t)(tick - flames[i].tick);

		if (flames[i].shooter == (int32_t)shooter && !flames[i].next && later <= FLAME_TRAIL)
			flames[i].next = later;
	}
	if (flames_live < FLAMES)
		flames_live++;
	else
	{
		/* (one that fades, the faintest; or the oldest in the air: it does not
		come back) */
		int most = -1;

		for (int i = 0; i < FLAMES; i++)
		{
			int gone = flames[i].in_the_air ? flames[i].age : 256 + FLAME_FADE - flames[i].left;

			if (gone > most)
				most = gone, f = &flames[i];
		}
	}
	n64_flame_of[projectile_index & (N64_FLAME_OBJECTS - 1)] = (unsigned short)(projectile_index >> 16);
	memcpy(f->position, position, sizeof(f->position));
	f->projectile = (int32_t)projectile_index;
	f->age = 0;
	f->left = FLAME_FADE;
	f->in_the_air = 1;
	f->shooter = (int32_t)shooter;
	f->tick = (uint8_t)tick;
	f->next = 0;
	memset(f->way, 0, sizeof(f->way));
}

/* a flame's way, and its age from the ticks it has flown. (Not from the frame's
time: a slow frame has several ticks, and a flame may be born in the last. Its
trail goes by the age, and must not reach behind the nozzle) */
static void flame_flies(struct flame *f, const float *velocity, float ticks)
{
	for (int k = 0; k < 3; k++)
		f->way[k] = (int8_t)n64_min_f(n64_max_f(velocity[k] * 512.f, -127.f), 127.f);
	if (f->age < 255)
		f->age = (uint8_t)n64_min_f(ticks * (64.f / 30.f), 255.f);
}

void n64_flame_stops(long projectile_index, const float *position, const float *velocity, long tick, float part, int stuck)
{
	for (int i = 0; i < flames_live; i++)
		if (flames[i].projectile == (int32_t)projectile_index && flames[i].in_the_air == 1)
		{
			flames[i].in_the_air += !!stuck;
			memcpy(flames[i].position, position, sizeof(flames[i].position));
			flame_flies(&flames[i], velocity, (uint8_t)(tick - flames[i].tick) + part);
			return;
		}
}

/* (each frame, after its ticks) */
static void flames_update(float dt)
{
	extern long game_time_get(void);
	uint8_t now = (uint8_t)game_time_get();
	int step = (int)(n64_min_f(dt, 1.f) * 64.f + 0.5f);

	flames_clock += step;
	for (int i = 0; i < flames_live;)
	{
		struct flame *f = &flames[i];
		float velocity[3];
		int gone = step;

		if (f->in_the_air == 1 && n64_flame_place(f->projectile, f->position, velocity))
		{
			float back;

			flame_flies(f, velocity, (uint8_t)(now - f->tick));
			/* (the second of a shot's two, by its number, is drawn half the way
			back to the next shot's: so the stream has no beads) */
			back = f->projectile & 0x10000 ? n64_min_f(f->age * (30.f / 64.f), 1.25f) : 0.f;
			for (int k = 0; k < 3; k++)
				f->position[k] -= velocity[k] * back;
			i++;
			continue;
		}
		/* (from its end on, that may be in the frame's last tick; an old one, whose
		age has stopped counting, from the next frame on) */
		if (f->in_the_air)
			gone = f->age == 255 ? 0 : n64_max_f(n64_min_f((uint8_t)(now - f->tick) * (64.f / 30.f) - f->age, step), 0.f);
		f->in_the_air = 0;
		if (f->left > gone)
		{
			f->left -= gone;
			i++;
		}
		else if (i < --flames_live)
			*f = flames[flames_live];
	}
}

/* what burns: the flames, the fires at their ends, the players' edges. (Apart
from its caller, as the flames' drawing is) */
static __attribute__((noinline)) void fires_update(float dt)
{
	if (N64_PC_FLAMES && flames_live && dt > 0.f)
		flames_update(dt);
	if (flame_ends.count || n64_burn_gate.wants || n64_burn_gate.apart > 0.f)
		flame_ends_update(dt);
	n64_burn_update(dt);
}

void n64_particles_update(float dt)
{
	/* At most four new bursts per simulation/render update, shared by views. */
	fx.paint_splash_budget = 4;
	n64_paint_update(dt);
	/* Age even if the sprite pool is empty. No simulation tick/RNG changes. */
	if (isfinite(dt) && dt > 0.f)
	{
		for (int i = 0; i < N64_SNIPER_RIBBONS; i++)
			if (sniper_ribbons[i].age < N64_SNIPER_LIFE) sniper_ribbons[i].age += dt;
		projectile_frame_time += (n64_min_f(n64_max_f(dt, 1.f / 60.f), 0.5f) - projectile_frame_time) * 0.125f;
	}
	extern long game_time_get(void);
	/* (a frame may have no tick: what the last one moved is drawn again) */
	static long tick;
	int ticked = tick != game_time_get();

	tick = game_time_get();
	projectile_unmoved = !n64_projectiles_entry || (projectile_unmoved && !ticked);
	projectile_frame++;
	projectiles_module_start();
	if (n64_projectiles_entry)
		n64_projectiles_entry->update(dt, projectile_frame_time, ticked);
	static float log_time;

	/* (port.json flag "debug_particles": the counts every five seconds) */
	log_time += dt;
	if (log_time >= 5.f)
	{
		log_time = 0.f;
		if (n64_debug_flag("debug_particles"))
			debugf("particles: %lu made, %lu refused, %lu drawn, %lu records read, %d live\n", fx.spawned,
				fx.refused, fx.drawn, fx.reads, fx.live);
	}
	fx.tokens += dt * SPAWNS_PER_SECOND * fx.budget;
	if (fx.tokens > SPAWN_BURST * fx.budget)
		fx.tokens = SPAWN_BURST * fx.budget;
	for (int i = 0; i < MAXIMUM_EXPLOSIONS && dt > 0.f; i++)
	{
		struct explosion *e = &fx.explosions[i];

		if (e->live && (e->age += n64_min_f(dt, 0.25f)) >= (e->paint ? .48f : SMOKE_START + SMOKE_TIME))
			e->live = 0;
	}
	fires_update(dt);
	/* (a shield pop's pictures given back once no pop particle is left: below) */
	if (!fx.live)
		pop_pictures_release();
	if (!fx.live || dt <= 0.f)
		return;
	if (dt > 0.25f)
		dt = 0.25f;
	int popping = 0;
	for (int i = next_living(0); i < MAXIMUM_PARTICLES; i = next_living(i + 1))
	{
		struct particle *p = &fx.particles[i];
		float keep;

		p->age += dt;
		if (p->age >= p->life)
		{
			fx.living[i >> 5] &= ~(1u << (i & 31));
			fx.live--;
			continue;
		}
		popping |= p->flags & N64_PARTICLE_POP;
		if (!(p->flags & N64_PARTICLE_FIRST_PERSON))
			p->velocity[2] -= p->gravity * dt;
		keep = 1.f - p->drag * dt;
		if (keep < 0.f)
			keep = 0.f;
		for (int k = 0; k < 3; k++)
		{
			p->velocity[k] *= keep;
			p->position[k] += p->velocity[k] * dt;
		}
	}
	if (!popping)
		pop_pictures_release();
}

struct drawn
{
	float z;
	float x0, y0, x1, y1;
	uint32_t color;
	uint16_t depth;
	uint8_t cell;
	uint8_t flags;
};

/* a flame in the view: from the eye, its picture's size and strength */
struct placed_flame
{
	struct flame const *flame;
	float at[3], radius, alpha;
};

/* a particle's or a flame's rectangle, its centre (x, y, z) in the camera's
space, and its depth; 0 where it is not in the view (too near, in the fog, too
small, past the edges) */
static inline int place_drawn(struct drawn *d, const struct n64_particle_view *view, float x, float y, float z, float radius,
	float m22, float m32, float largest)
{
	float scale, depth;

	if (z < view->z_least || (view->fog_end > 0.f && z > view->fog_end))
		return 0;
	x *= view->x_scale;
	scale = view->pixels_per_unit / z;
	d->x0 = view->center_x + x * scale;
	d->y0 = view->center_y - y * scale;
	radius *= scale;
	/* (no bigger than MAXIMUM_PIXELS across a half: a flash right at the
	eye filled the view) */
	if (radius > largest)
		radius = largest;
	if (radius < 0.4f || d->x0 + radius < view->x0 || d->x0 - radius > view->x1 ||
		d->y0 + radius < view->y0 || d->y0 - radius > view->y1)
		return 0;
	/* (a hair nearer than the surface it sits on) */
	depth = (-m22 + m32 / (z * 0.995f)) * 0.5f + 0.5f - view->depth_pull;
	if (depth < 0.f)
		depth = 0.f;
	d->depth = depth >= 1.f ? 0x7FFF : (uint16_t)(depth * 0x7FFF);
	d->x1 = d->x0 + radius;
	d->y1 = d->y0 + radius;
	d->x0 -= radius;
	d->y0 -= radius;
	if (view->chunky)
	{
		/* (the view is drawn half as wide, then widened) */
		d->x0 = view->x0 + (d->x0 - view->x0) * view->chunky_scale;
		d->x1 = view->x0 + (d->x1 - view->x0) * view->chunky_scale;
	}
	d->z = z;
	return 1;
}

/* The flames' trails, after their own pictures in drawn: more pictures back
along each flame's way, as far as the next one behind it, or FLAME_TRAIL ticks,
but not behind the nozzle; smaller and fainter towards the end. Their distance
goes by the flame's size in the view: none where the pictures meet anyway (a
stream seen along its way, or wide far from the nozzle). With more of them than
the view has places all trails are shorter. A trail grows from nothing, and its
last picture comes and goes by its strength: nothing jumps */
static int place_trails(struct drawn *drawn, const struct placed_flame *placed, int count, int most,
	const struct n64_particle_view *view, float m22, float m32, float largest)
{
	struct { float way[3], length, old, part; } trails[FLAMES_DRAWN];
	int flames_count = count;
	float wanted = 0.f, share;

	for (int i = 0; i < flames_count; i++)
	{
		struct flame const *f = placed[i].flame;
		float const *at = placed[i].at;
		float ticks = n64_min_f(f->next ? f->next : FLAME_TRAIL, f->age * (30.f / 64.f)), x, y, z, wx = 0.f, wy = 0.f, wz = 0.f, scale, radius;

		/* (a shot is two flames, the second drawn half a shot behind) */
		if (f->projectile & 0x10000)
			ticks -= 1.25f;
		trails[i].length = trails[i].part = 0.f;
		if (ticks <= 0.f)
			continue;
		x = y = z = 0.f;
		for (int k = 0; k < 3; k++)
		{
			float way = trails[i].way[k] = f->way[k] * (-1.f / 512.f) * ticks;

			x += at[k] * view->right[k], y += at[k] * view->up[k], z += at[k] * view->forward[k];
			wx += way * view->right[k], wy += way * view->up[k], wz += way * view->forward[k];
		}
		/* (in the view's pixels, the trail's end no nearer than its least) */
		scale = view->pixels_per_unit / (z * n64_max_f(z + wz, view->z_least));
		wx = (wx * z - x * wz) * view->x_scale * scale;
		wy = (wy * z - y * wz) * scale;
		/* (near the eye, where a flame's picture is at its largest, shorter and
		then none: many pixels, and nothing more to see) */
		radius = placed[i].radius * view->pixels_per_unit / z;
		trails[i].part = n64_max_f(n64_min_f(TRAIL_NEAR - radius / largest, 1.f), 0.f);
		trails[i].length = sqrtf(wx * wx + wy * wy) / n64_min_f(radius, largest) * trails[i].part;
		trails[i].old = ticks * (1.f / FLAME_TRAIL);
		wanted += n64_max_f(trails[i].length - 0.5f, 0.f) * (1.2f / TRAIL_STEP);
	}
	share = wanted > most - count ? (most - count) / wanted : 1.f;
	for (int i = 0; i < flames_count; i++)
	{
		float length = trails[i].length * share, part = trails[i].part * share, radius = 1.f, from = 0.f;

		/* (all in the flame's radii) */
		while (count < most && (from += TRAIL_STEP * radius) < length - 0.5f)
		{
			float along = from / length, strength = n64_min_f((length - 0.5f - from) * 2.f, 1.f), old = along * part * trails[i].old;
			float dx = placed[i].at[0] + trails[i].way[0] * along * part, dy = placed[i].at[1] + trails[i].way[1] * along * part,
				dz = placed[i].at[2] + trails[i].way[2] * along * part;

			radius = 1.f - TRAIL_THINS * old;
			if (!place_drawn(&drawn[count], view, dx * view->right[0] + dy * view->right[1] + dz * view->right[2],
				dx * view->up[0] + dy * view->up[1] + dz * view->up[2],
				dx * view->forward[0] + dy * view->forward[1] + dz * view->forward[2], placed[i].radius * radius, m22, m32, largest))
				continue;
			drawn[count].color = (drawn[i].color & 0xFFFFFF00) | (uint32_t)(placed[i].alpha * strength * (1.f - TRAIL_FADES * old));
			drawn[count].cell = flame_cell;
			drawn[count++].flags = N64_PARTICLE_FLAME;
		}
	}
	return count;
}

/* the flames' pictures in this view, into drawn; how many. Up to the view's
most: the young ones first (the streams from the nozzles; the nearest, where
they are more than that), then of the older ones the same each frame, by their
numbers */
static int place_flames(struct drawn *drawn, const struct n64_particle_view *view, float m22, float m32,
	float largest)
{
	static struct placed_flame placed[FLAMES_DRAWN];
	int count = 0, views = projectile_views > 4 ? 3 : projectile_views - 1, most = flames_drawn[views];

	for (int pass = -1; pass < 4 && count < most; pass++)
	{
		for (int i = 0; i < flames_live; i++)
		{
			struct flame const *f = &flames[i];
			struct drawn d;
			float dx, dy, dz, z, radius, alpha, cool;
			int at = count, swell;

			if ((f->age <= FLAME_GROWS ? -1 : f->projectile >> 17 & 3) != pass)
				continue;
			dx = f->position[0] - view->eye[0];
			dy = f->position[1] - view->eye[1];
			dz = f->position[2] - view->eye[2];
			z = dx * view->forward[0] + dy * view->forward[1] + dz * view->forward[2];
			if (z < view->z_least)
				continue;
			radius = f->age >= FLAME_GROWS ? FLAME_LARGE : FLAME_SMALL + (FLAME_LARGE - FLAME_SMALL) / FLAME_GROWS * f->age;
			/* (it swells and shrinks, each flame at its own time, but all in the
			same half second: together too they grow twice a second at most, and
			a view full of them does not flicker quickly) */
			swell = ((f->projectile >> 16) * 5 + (flames_clock >> 2)) & 7;
			radius *= 0.88f + 0.06f * (swell < 4 ? swell : 8 - swell);
			if (!place_drawn(&d, view, dx * view->right[0] + dy * view->right[1] + dz * view->right[2],
				dx * view->up[0] + dy * view->up[1] + dz * view->up[2], z, radius, m22, m32, largest))
				continue;
			if (count == most)
			{
				if (pass >= 0)
					break;
				at = 0;
				for (int k = 1; k < count; k++)
					if (drawn[k].z > drawn[at].z)
						at = k;
				if (drawn[at].z <= z)
					continue;
			}
			else
				count++;
			alpha = f->left * (208.f / FLAME_FADE);
			if (view->fog_end > 0.f && z > view->fog_start)
				alpha *= 1.f - (z - view->fog_start) / (view->fog_end - view->fog_start);
			cool = f->age >= FLAME_COOLS ? 1.f : f->age * (1.f / FLAME_COOLS);
			d.color = 0xFF000000 | (uint32_t)(242.f - 82.f * cool) << 16 | (uint32_t)(190.f - 150.f * cool) << 8 |
				(uint32_t)alpha;
			d.cell = flame_cell;
			d.flags = N64_PARTICLE_FLAME;
			drawn[at] = d;
			placed[at] = (struct placed_flame){f, {dx, dy, dz}, radius, alpha};
		}
	}
	return place_trails(drawn, placed, count, flame_pictures[views], view, m22, m32, largest);
}

static int compare_drawn(const void *a, const void *b)
{
	float za = ((const struct drawn *)a)->z, zb = ((const struct drawn *)b)->z;

	return za < zb ? 1 : za > zb ? -1 : 0;
}

/* the table and its pictures freed: pictures never drawn (a failed read), or
loaded ones once the RSP and the RDP are done with them (rspq_wait, which
also runs the deferred frees of pop_pictures_release; n64_particles_release
has waited already) */
static void pop_free(void)
{
	if (pops)
	{
		if (pops->loaded)
			rspq_wait();
		free(pops->frames);
		free(pops->room);
	}
	free(pops);
	pops = NULL;
}

/* a pop's pictures given back once no pop particle is left
(n64_particles_update): freed after the RDP has done every draw queued until
now (rdpq_call_deferred, as the model cache's textures: at the frame's full
sync); its record made in the room freed just before, so a full heap cannot
stop it; read again at the next pop */
static void pop_pictures_release(void)
{
	if (!pops || !pops->loaded)
		return;
	free(pops->room);
	pops->room = NULL;
	rdpq_call_deferred(free, pops->frames);
	pops->frames = NULL;
	for (int i = 0; i < POP_PICTURES; i++)
		pops->pictures[i].pixels = NULL;
	pops->loaded = 0;
}

/* a picture's header (fx/pop-<CRC-32>.pic), at the map's load: its frames'
size checked against the file's, their place on the cartridge kept */
static int pop_picture_find(struct pop_picture *picture, uint32_t crc)
{
	uint8_t header[POP_HEADER];
	char path[40];
	uint32_t bytes;
	FILE *file;
	int ok;

	snprintf(path, sizeof(path), "rom:/fx/pop-%08lx.pic", (unsigned long)crc);
	if (!(file = fopen(path, "rb")))
		return 0;
	ok = fx_file_bytes(file, &bytes) && bytes >= POP_HEADER && fx_read_at(file, 0, header, POP_HEADER) &&
		!memcmp(header, "N64Q", 4) && header[4] == 1;
	fclose(file);
	if (!ok)
		return 0;
	picture->frames = header[5];
	picture->along = header[6];
	picture->flags = header[7];
	picture->width = n64_fx_be16(header + 8);
	picture->height = n64_fx_be16(header + 10);
	picture->fps_low = header[12];
	picture->fps_high = header[13];
	picture->size = n64_fx_be16(header + 14);
	picture->minimum = header[16];
	memcpy(picture->anchor, header + 18, sizeof(picture->anchor));
	picture->rom = dfs_rom_addr(path + 5);
	/* (a frame at most a texture load, its sides within a tile's) */
	return picture->rom && picture->frames && picture->frames <= POP_FRAMES && picture->along <= 1 && picture->width &&
		!(picture->width & 15) && picture->width <= 240 && picture->height && !(picture->height & 1) &&
		picture->height <= 254 && (uint32_t)picture->width * picture->height <= POP_TEXELS && picture->size &&
		picture->fps_low <= picture->fps_high && (!(picture->flags & N64_POP_ONCE) || picture->fps_low) &&
		bytes == POP_HEADER + (uint32_t)picture->width / 2 * picture->height * picture->frames &&
		(picture->rom += POP_HEADER) != 0;
}

/* the map's table and its pictures' headers, at its load with SHIELD FLARE on
(fx/<map>.pop and fx/pop-*.pic: a few hundred bytes; each size checked
against its counts) */
static void pop_find(const char *map_name)
{
	char path[48];
	uint8_t table[8 + 8 * POP_ENTRIES + 4 * POP_PICTURES];
	uint32_t bytes;
	FILE *file;

	pop_free();
	if (!map_name || n64_render_shield_flare() == N64_SHIELD_FLARE_OFF ||
		snprintf(path, sizeof(path), "rom:/fx/%s.pop", map_name) >= (int)sizeof(path) || !(file = fopen(path, "rb")))
		return;
	if (fx_file_bytes(file, &bytes) && bytes >= 8 && bytes <= sizeof(table) && fx_read_at(file, 0, table, bytes) &&
		!memcmp(table, "N64P", 4) && table[4] == 1 && table[5] <= POP_ENTRIES && table[6] >= 1 &&
		table[6] <= POP_PICTURES && bytes == 8 + 8u * table[5] + 4u * table[6] && (pops = calloc(1, sizeof(*pops))))
	{
		pops->entry_count = table[5];
		pops->picture_count = table[6];
		for (int i = 0; i < pops->entry_count; i++)
		{
			const uint8_t *e = table + 8 + 8 * i;

			pops->entries[i].effect = n64_fx_be16(e);
			pops->entries[i].event = e[2];
			pops->entries[i].emitter = e[3];
			pops->entries[i].picture = e[4];
		}
		for (int i = 0; i < pops->picture_count; i++)
			pops->crc[i] = n64_fx_be32(table + 8 + 8 * pops->entry_count + 4 * i);
	}
	fclose(file);
	if (!pops)
		return;
	for (int i = 0; i < pops->entry_count; i++)
		if (pops->entries[i].picture >= pops->picture_count)
		{
			pop_free();
			return;
		}
	for (int i = 0; i < pops->picture_count; i++)
		if (!pop_picture_find(&pops->pictures[i], pops->crc[i]))
		{
			pop_free();
			return;
		}
}

/* the pictures' frames, at a pop: straight from the cartridge (their places
and sizes found at the map's load) */
static int pop_pictures_load(void)
{
	uint32_t total = 0, size;

	for (int i = 0; i < pops->picture_count; i++)
		total += (uint32_t)pops->pictures[i].width / 2 * pops->pictures[i].height * pops->pictures[i].frames;
	/* (each picture's size a multiple of 16: its start stays aligned) */
	if (!(pops->frames = n64_hud_spare_memalign(16, total)) || !(pops->room = malloc(POP_CALL_ROOM)))
		return 0;
	/* (the cache's lines dropped first: the RDP reads the frames from memory,
	where the DMA puts them) */
	data_cache_hit_writeback_invalidate(pops->frames, total);
	total = 0;
	for (int i = 0; i < pops->picture_count; i++)
	{
		struct pop_picture *picture = &pops->pictures[i];

		size = (uint32_t)picture->width / 2 * picture->height * picture->frames;
		picture->pixels = pops->frames + total;
		dma_read(picture->pixels, picture->rom, size);
		total += size;
	}
	pops->loaded = 1;
	return 1;
}

int n64_pop_part(int effect_tag_index, int event_index, int emitter_index, struct n64_pop_part *part)
{
	/* (the pictures read at a pop; a map whose pictures failed is not
	asked again) */
	if (!pops || (!pops->loaded && !pop_pictures_load()))
	{
		pop_free();
		return 0;
	}
	for (int i = 0; i < pops->entry_count; i++)
	{
		struct pop_picture const *picture;

		if (pops->entries[i].effect != effect_tag_index || pops->entries[i].event != event_index ||
			pops->entries[i].emitter != emitter_index)
			continue;
		picture = &pops->pictures[pops->entries[i].picture];
		part->picture = pops->entries[i].picture;
		part->frames = picture->frames;
		part->flags = picture->flags;
		part->along = picture->along;
		part->fps_low = picture->fps_low;
		part->fps_high = picture->fps_high;
		return 1;
	}
	return 0;
}

/* the frame a pop's particle shows: from the one it started on, in turn at
its picture's rate (looping), or through those left over its life (once) */
static int pop_frame(struct particle const *p, struct pop_picture const *picture)
{
	int frames = picture->frames, start = p->cell >> 2 & 7, n;

	if (start >= frames)
		start = frames - 1;
	if (picture->flags & N64_POP_ONCE)
	{
		int left = (p->cell & 0x20) ? start + 1 : frames - start;

		n = (int)(p->age / p->life * left);
		if (n >= left)
			n = left - 1;
	}
	else
		n = (int)(p->age * (picture->fps_low + picture->fps_high) * 0.5f) % frames;
	return (p->cell & 0x20) ? (start - n + frames) % frames : (start + n) % frames;
}

/* a shield pop's particles (N64_PARTICLE_POP, effects.c), as Halo draws
them (render_particles.c, render_sprite.c): each its picture's frame, a
texel 2 x radius / size world units (the radius growing as Halo's), its
registration point on the particle; facing the screen (a texture
rectangle), or along its motion (two triangles with perspective: the
picture's across along the direction it flies, its head ahead). Colour: the tint, a quarter of the way to white in
the bright texels (Halo adds them to the screen; the RDP's adding
overflows), its alpha the texel's. Depth: the particle's. Drawn by picture
and frame, a texture load each */
static void draw_pops(const struct n64_particle_view *view, float m22, float m32)
{
	uint8_t order[MAXIMUM_PARTICLES], keys[MAXIMUM_PARTICLES];
	float px = view->pixels_per_unit * view->x_scale, py = view->pixels_per_unit;
	float tallest = view->y1 - view->y0;
	int count = 0, started = 0, loaded = -1, persp = 0;

	if (!pops || !pops->loaded)
		return;
	for (int i = next_living(0); i < MAXIMUM_PARTICLES; i = next_living(i + 1))
	{
		struct particle const *p = &fx.particles[i];
		int key, k;

		if (!(p->flags & N64_PARTICLE_POP) ||
			((p->flags & N64_PARTICLE_THIRD_PERSON_ONLY) && p->local_player == view->local_player))
			continue;
		key = (p->cell & 3) * POP_FRAMES + pop_frame(p, &pops->pictures[p->cell & 3]);
		for (k = count; k > 0 && keys[k - 1] > key; k--)
		{
			keys[k] = keys[k - 1];
			order[k] = order[k - 1];
		}
		keys[k] = (uint8_t)key;
		order[k] = (uint8_t)i;
		count++;
	}
	for (int n = 0; n < count; n++)
	{
		struct particle const *p = &fx.particles[order[n]];
		struct pop_picture const *picture = &pops->pictures[p->cell & 3];
		int frame = keys[n] % POP_FRAMES, along = p->flags & N64_PARTICLE_ALONG, rect = !along;
		float w = picture->width, h = picture->height, ax = picture->anchor[frame][0], ay = picture->anchor[frame][1];
		float d[3] = {0.f, 0.f, 0.f}, end[2][3], screen[2][2], alpha, depth, texel, dx, dy, length, quad[4][5], z;
		float s[2] = {0.f, w}, t[2] = {0.f, h};

		if (p->cell & 0x40)
		{
			ax = w - ax;
			s[0] = w;
			s[1] = 0.f;
		}
		if (p->cell & 0x80)
		{
			ay = h - ay;
			t[0] = h;
			t[1] = 0.f;
		}
		if (along)
		{
			float speed = sqrtf(p->velocity[0] * p->velocity[0] + p->velocity[1] * p->velocity[1] +
				p->velocity[2] * p->velocity[2]);

			if (speed < 0.01f)
				continue;
			for (int k = 0; k < 3; k++)
				d[k] = p->velocity[k] / speed;
		}
		/* (world units a texel: Halo's 2 x radius / size, the radius
		growing; at least the tag's least size -- pixels of Halo's 480
		lines, half that here -- at most the view's height) */
		z = (p->position[0] - view->eye[0]) * view->forward[0] + (p->position[1] - view->eye[1]) *
			view->forward[1] + (p->position[2] - view->eye[2]) * view->forward[2];
		{
			float across, least = picture->minimum * 0.5f, radius;

			if (z < view->z_least || (view->fog_end > 0.f && z > view->fog_end))
				continue;
			radius = p->radius * (1.f + (p->end_scale - 1.f) * (p->age / p->life));
			texel = 2.f * radius / picture->size;
			across = 2.f * radius * py / z;
			if (across > 0.f && across < least)
				texel *= least / across;
			/* (neither side longer than the view is tall) */
			if ((w > h ? w : h) * texel * py / z > tallest)
				texel = tallest * z / ((w > h ? w : h) * py);
			/* (a picture that plays once is not faded: Halo fades by a life it
			never reaches) */
			alpha = 1.f;
			if (!(picture->flags & N64_POP_ONCE))
			{
				if (p->fade_in > 0.f && p->age < p->fade_in)
					alpha *= p->age / p->fade_in;
				if (p->fade_out > 0.f && p->life - p->age < p->fade_out)
					alpha *= (p->life - p->age) / p->fade_out;
			}
			if (view->fog_end > 0.f && z > view->fog_start)
				alpha *= 1.f - (z - view->fog_start) / (view->fog_end - view->fog_start);
			if (!(p->flags & N64_PARTICLE_ADDITIVE))
				alpha *= (p->color & 0xFF) * (1.f / 255.f);
			if (alpha < 0.02f)
				continue;
			depth = (-m22 + m32 / (z * 0.995f)) * 0.5f + 0.5f - view->depth_pull;
		}
		if (rect)
		{
			/* (facing the screen: a texture rectangle -- the same pixels as
			two triangles at one depth, without their setup) */
			float rel[3], hx = texel * px / z, hy = texel * py / z;

			for (int k = 0; k < 3; k++)
				rel[k] = p->position[k] - view->eye[k];
			quad[0][0] = view->center_x + (rel[0] * view->right[0] + rel[1] * view->right[1] + rel[2] * view->right[2]) *
				px / z - ax * hx;
			quad[0][1] = view->center_y - (rel[0] * view->up[0] + rel[1] * view->up[1] + rel[2] * view->up[2]) *
				py / z - ay * hy;
			quad[1][0] = quad[0][0] + w * hx;
			quad[1][1] = quad[0][1] + h * hy;
			if (quad[1][0] < view->x0 || quad[0][0] > view->x1 || quad[1][1] < view->y0 || quad[0][1] > view->y1 ||
				fabsf(quad[0][0] - view->center_x) > 1000.f || fabsf(quad[1][0] - view->center_x) > 1000.f ||
				fabsf(quad[0][1] - view->center_y) > 1000.f || fabsf(quad[1][1] - view->center_y) > 1000.f)
				continue;
			if (view->chunky)
				for (int c = 0; c < 2; c++)
					quad[c][0] = view->x0 + (quad[c][0] - view->x0) * view->chunky_scale;
			/* (under 16 texels a pixel either way: a texture rectangle's
			step stops short of 32, where it would wrap -- a small one
			widened on whole pixels, as the RDP's quarter pixels truncate,
			with a pixel to spare) */
			for (int c = 0; c < 2; c++)
			{
				float least = (c ? h : w) * (1.f / 16.f) + 1.f;

				if (quad[1][c] - quad[0][c] < least)
				{
					quad[0][c] = floorf((quad[0][c] + quad[1][c] - least) * 0.5f);
					quad[1][c] = quad[0][c] + ceilf(least);
				}
			}
		}
		else
		{
			/* (the picture's two ends, its first texel column and past its last:
			along its motion in the world, or across the screen) */
			for (int e = 0; e < 2; e++)
			{
				float u = ((e ? w : 0.f) - ax) * texel, rel[3];

				for (int k = 0; k < 3; k++)
					rel[k] = p->position[k] - view->eye[k] + d[k] * u;
				end[e][2] = rel[0] * view->forward[0] + rel[1] * view->forward[1] + rel[2] * view->forward[2];
				if (end[e][2] < view->z_least)
					break;
				end[e][0] = rel[0] * view->right[0] + rel[1] * view->right[1] + rel[2] * view->right[2];
				end[e][1] = rel[0] * view->up[0] + rel[1] * view->up[1] + rel[2] * view->up[2];
				if (!along)
					end[e][0] += u;
				screen[e][0] = view->center_x + end[e][0] * px / end[e][2];
				screen[e][1] = view->center_y - end[e][1] * py / end[e][2];
			}
			if (end[0][2] < view->z_least || end[1][2] < view->z_least ||
				(screen[0][0] < view->x0 - tallest && screen[1][0] < view->x0 - tallest) ||
				(screen[0][0] > view->x1 + tallest && screen[1][0] > view->x1 + tallest) ||
				(screen[0][1] < view->y0 - tallest && screen[1][1] < view->y0 - tallest) ||
				(screen[0][1] > view->y1 + tallest && screen[1][1] > view->y1 + tallest))
				continue;
			/* (the picture's length on the screen, its x widened back: an
			anamorphic view squeezes x) */
			dx = (screen[1][0] - screen[0][0]) / view->x_scale;
			dy = screen[1][1] - screen[0][1];
			length = sqrtf(dx * dx + dy * dy);
			if (length < 0.8f)
			{
				/* (seen end on: a short picture across the screen) */
				screen[1][0] = screen[0][0] + 0.8f;
				screen[1][1] = screen[0][1];
				dx = 0.8f;
				dy = 0.f;
				length = 0.8f;
			}
			/* (the corners: each end's first row and past its last, across the
			picture's length on the screen -- down for one facing it) */
			for (int v = 0; v < 4; v++)
			{
				int e = v == 1 || v == 2, bottom = v >= 2;
				float off = ((bottom ? h : 0.f) - ay) * texel * py / end[e][2];

				quad[v][0] = screen[e][0] - dy / length * off * view->x_scale;
				quad[v][1] = screen[e][1] + dx / length * off;
				quad[v][2] = s[e];
				quad[v][3] = t[bottom];
				quad[v][4] = 1.f / end[e][2];
				if (view->chunky)
					quad[v][0] = view->x0 + (quad[v][0] - view->x0) * view->chunky_scale;
			}
			/* (a corner far off the view -- a large picture close to the eye, at
			an angle -- and the quad is left out: the RDP's coordinates would
			wrap) */
			{
				int far = 0;

				for (int v = 0; v < 4; v++)
					far |= fabsf(quad[v][0] - view->center_x) > 1000.f || fabsf(quad[v][1] - view->center_y) > 1000.f;
				if (far)
					continue;
			}
		}
		if (!started)
		{
			rdpq_sync_pipe();
			rdpq_mode_begin();
			rdpq_set_mode_standard();
			rdpq_mode_combiner(RDPQ_COMBINER1((ENV, PRIM, TEX0, PRIM), (TEX0, 0, PRIM, 0)));
			rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
			rdpq_mode_zbuf(true, false);
			rdpq_mode_zoverride(true, 0.f, 0);
			rdpq_mode_filter(FILTER_BILINEAR);
			rdpq_mode_end();
			started = 1;
		}
		if (keys[n] != loaded)
		{
			surface_t frame_surface = surface_make_linear(picture->pixels +
				(uint32_t)frame * picture->width / 2 * picture->height, FMT_I4, picture->width, picture->height);

			rdpq_tex_upload(TILE0, &frame_surface, NULL);
			loaded = keys[n];
		}
		{
			uint32_t r = p->color >> 24, g = (p->color >> 16) & 0xFF, b = (p->color >> 8) & 0xFF;

			rdpq_set_prim_color(RGBA32(r, g, b, (int)(alpha * 255.f)));
			rdpq_set_env_color(RGBA32((3 * r + 255) / 4, (3 * g + 255) / 4, (3 * b + 255) / 4, 255));
		}
		/* (a hair nearer than the particle, as the glows) */
		rdpq_set_prim_depth_raw(depth >= 1.f ? 0x7FFF : depth <= 0.f ? 0 : (uint16_t)(depth * 0x7FFF), 0);
		/* (perspective for the triangles along a motion: their ends differ in
		depth; none for a rectangle) */
		if ((!rect) != persp)
		{
			rdpq_mode_persp(!rect);
			persp = !rect;
		}
		if (rect)
			rdpq_texture_rectangle_scaled(TILE0, quad[0][0], quad[0][1], quad[1][0], quad[1][1], s[0], t[0], s[1], t[1]);
		else
		{
			rdpq_triangle(&TRIFMT_TEX, quad[0], quad[1], quad[2]);
			rdpq_triangle(&TRIFMT_TEX, quad[0], quad[2], quad[3]);
		}
		fx.drawn++;
	}
	if (started)
	{
		if (persp)
			rdpq_mode_persp(false);
		rdpq_mode_zoverride(false, 0.f, 0);
	}
}

/* a view's fires at the flames' ends, as draw_particles' particles: how many
were put at d */
static __attribute__((noinline)) int flame_ends_drawn(const struct n64_particle_view *view, struct drawn *d, float m22,
	float m32)
{
	const struct drawn *first = d;
	const int player = view->local_player & (FLAME_END_VIEWS - 1);
	const float *eye = n64_flame_ends_eye(&flame_ends, player, view->eye);
	/* (its pixels are a fraction of the picture's: FLAME_END_TEXELS) */
	const float size = FLAME_END_RADIUS * (FLAME_END_TEXELS / FLAME_END_SEEN) * view->pixels_per_unit;
	const float largest = FLAME_END_PIXELS * view->pixels_per_unit / 207.f;

	for (int i = 0; i < flame_ends.count; i++)
	{
		struct n64_flame_end *end = &flame_ends.end[i];
		float dx = end->place[0] - eye[0], dy = end->place[1] - eye[1], dz = end->place[2] - eye[2];
		float x = dx * view->right[0] + dy * view->right[1] + dz * view->right[2];
		float y = dx * view->up[0] + dy * view->up[1] + dz * view->up[2];
		float z = dx * view->forward[0] + dy * view->forward[1] + dz * view->forward[2];
		/* (also of one out of sight: the eye may be in it) */
		float alpha = n64_flame_end_strength(end, &n64_burn_gate, player, sqrtf(dx * dx + dy * dy + dz * dz), view->z_least);
		float scale, radius, depth;

		if (z < view->z_least || (view->fog_end > 0.f && z > view->fog_end))
			continue;
		scale = 1.f / z;
		x = view->center_x + x * view->x_scale * view->pixels_per_unit * scale;
		y = view->center_y - y * view->pixels_per_unit * scale;
		radius = n64_min_f(size * scale, largest);
		if (radius < 0.4f || x + radius < view->x0 || x - radius > view->x1 || y + radius < view->y0 ||
			y - radius > view->y1)
			continue;
		if (view->fog_end > 0.f && z > view->fog_start)
			alpha *= 1.f - (z - view->fog_start) / (view->fog_end - view->fog_start);
		alpha *= FLAME_END_STRENGTH;
		if (alpha < 0.02f)
			continue;
		/* (a ball's front, not its middle: a floor or a wall that it touches
		does not cut it in half) */
		depth = (-m22 + m32 / n64_max_f(z - FLAME_END_RADIUS * 0.6f, view->z_least)) * 0.5f + 0.5f - view->depth_pull;
		d->depth = (uint16_t)(n64_max_f(n64_min_f(depth, 1.f), 0.f) * 0x7FFF);
		d->x0 = x - radius;
		d->x1 = x + radius;
		d->y0 = y - radius;
		d->y1 = y + radius;
		if (view->chunky)
		{
			d->x0 = view->x0 + (d->x0 - view->x0) * view->chunky_scale;
			d->x1 = view->x0 + (d->x1 - view->x0) * view->chunky_scale;
		}
		d->z = z;
		d->color = FLAME_END_COLOR | (uint32_t)(alpha * 255.f);
		d->cell = flame_cell;
		d->flags = N64_PARTICLE_FLAME | FLAME_END_FLAG;
		d++;
	}
	return (int)(d - first);
}

/* a view's fire, first in draw_particles' list: the flames, then the fires at
their ends; how many. (Apart from draw_particles, which keeps its size and with
it the functions after it their places: port/n64/order) */
static __attribute__((noinline)) int fires_drawn(struct drawn *drawn, const struct n64_particle_view *view, float m22,
	float m32, float largest)
{
	int count = N64_PC_FLAMES && flames_live ? place_flames(drawn, view, m22, m32, largest) : 0;

	if (flame_ends.count)
		count += flame_ends_drawn(view, drawn + count, m22, m32);
	return count;
}

static void draw_particles(const struct n64_particle_view *view)
{
	int popped = 0;

	static struct drawn drawn[MAXIMUM_PARTICLES + (N64_PC_FLAMES ? FLAME_PICTURES : 0) + FLAME_ENDS];
	int count = 0;
	float m22, m32, largest;

	if ((!fx.live && !(N64_PC_FLAMES && flames_live) && !flame_ends.count) || !fx.atlas.buffer)
		return;
	/* tiny3d's depth: OpenGL's projection, then (ndc / 2 + 1/2) x 0x7FFF */
	m22 = (view->z_far + view->z_near) / (view->z_near - view->z_far);
	m32 = -2.f * view->z_far * view->z_near / (view->z_far - view->z_near);
	/* (the largest half-size below, the view's: a division a particle, the
	compiler not knowing the view is not one of the particles drawn) */
	largest = MAXIMUM_PIXELS * view->pixels_per_unit / 207.f;
	if (!view->first_person)
		count = fires_drawn(drawn, view, m22, m32, largest);
	for (int i = next_living(0); i < MAXIMUM_PARTICLES; i = next_living(i + 1))
	{
		struct particle const *p = &fx.particles[i];
		struct drawn *d = &drawn[count];
		float x, y, z, radius, alpha;
		int first_person = p->flags & N64_PARTICLE_FIRST_PERSON;

		if (first_person != (view->first_person ? N64_PARTICLE_FIRST_PERSON : 0))
			continue;
		if (p->flags & N64_PARTICLE_POP)
		{
			popped = 1;
			continue;
		}
		if (first_person ? p->local_player != view->local_player :
			(p->flags & N64_PARTICLE_THIRD_PERSON_ONLY) && p->local_player == view->local_player)
			continue;
		if (first_person)
		{
			x = p->position[0];
			y = p->position[1];
			z = p->position[2];
		}
		else
		{
			float dx = p->position[0] - view->eye[0];
			float dy = p->position[1] - view->eye[1];
			float dz = p->position[2] - view->eye[2];

			x = dx * view->right[0] + dy * view->right[1] + dz * view->right[2];
			y = dx * view->up[0] + dy * view->up[1] + dz * view->up[2];
			z = dx * view->forward[0] + dy * view->forward[1] + dz * view->forward[2];
		}
		/* (half again Halo's size: fewer, larger particles) */
		radius = p->radius * 1.5f * (1.f + (p->end_scale - 1.f) * (p->age / p->life));
		if (!place_drawn(d, view, x, y, z, radius, m22, m32, largest))
			continue;
		/* fading out over its whole life */
		alpha = 1.f - p->age / p->life;
		/* Use the source's fade-in/out windows for a smooth flame envelope. */
		if (enhanced_fx)
		{
			alpha = 1.f;
			if (p->fade_in > 0.f && p->age < p->fade_in) alpha *= p->age / p->fade_in;
			if (p->fade_out > 0.f && p->life - p->age < p->fade_out)
				alpha *= (p->life - p->age) / p->fade_out;
			if (p->fade_out <= 0.f) alpha *= 1.f - p->age / p->life;
		}
		if (view->fog_end > 0.f && z > view->fog_start)
			alpha *= 1.f - (z - view->fog_start) / (view->fog_end - view->fog_start);
		alpha *= (p->flags & N64_PARTICLE_ADDITIVE) ? 1.f : (p->color & 0xFF) * (1.f / 255.f);
		if (alpha < 0.02f)
			continue;
		{
			/* the tint times the cell's own colour */
			uint8_t const *hue = fx.cell_colours[p->cell & (CELLS - 1)];
			uint32_t r = n64_div255((p->color >> 24) * hue[0]), g = n64_div255(((p->color >> 16) & 0xFF) * hue[1]);
			uint32_t b = n64_div255(((p->color >> 8) & 0xFF) * hue[2]);

			d->color = r << 24 | g << 16 | b << 8 | (uint32_t)(alpha * 255.f);
			if (p->flags & N64_PARTICLE_FLAME)
			{
				float cool = p->age / p->life;
				d->color = 0xFF000000 | (uint32_t)(242.f - 82.f * cool) << 16 |
					(uint32_t)(190.f - 150.f * cool) << 8 | (uint32_t)(alpha * 255.f);
			}
		}
		d->cell = p->cell;
		d->flags = p->flags;
		count++;
	}
	if (!count)
	{
		if (popped)
			draw_pops(view, m22, m32);
		return;
	}
	qsort(drawn, count, sizeof(drawn[0]), compare_drawn);
	rdpq_sync_pipe();
	/* (one batch of mode changes: the RSP works the render mode out once,
	not once a change, every view) */
	rdpq_mode_begin();
	rdpq_set_mode_standard();
	/* (the colour flat, the glow's shape in the alpha: colour times the
	texture as well darkened every edge into a ring) */
	rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, PRIM), (TEX0, 0, PRIM, 0)));
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_mode_zbuf(true, false);
	rdpq_mode_zoverride(true, 0.f, 0);
	rdpq_mode_filter(FILTER_BILINEAR);
	rdpq_mode_end();
	rdpq_tex_upload(TILE0, &fx.atlas, NULL);
	int last_flame = 0;
	for (int i = 0; i < count; i++)
	{
		struct drawn const *d = &drawn[i];
		/* (one clean soft glow for every particle, in its own colour: Halo's
		pictures at 16x16 were noise) */
		int s = 0, t = 0, texels = CELL;
		int flame = d->flags & (N64_PARTICLE_FLAME | FLAME_END_FLAG);
		if (flame != last_flame)
		{
			rdpq_sync_pipe();
			if (flame)
			{
				rdpq_mode_combiner(RDPQ_COMBINER1((PRIM, ENV, TEX0, ENV), (TEX0, 0, PRIM, 0)));
				rdpq_set_env_color(flame & FLAME_END_FLAG ? color_from_packed32(FLAME_END_RIM) : RGBA32(200, 32, 0, 255));
			}
			else rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, PRIM), (TEX0, 0, PRIM, 0)));
			last_flame = flame;
		}
		if (flame)
		{
			s = (d->cell % ATLAS_COLUMNS) * CELL;
			t = (d->cell / ATLAS_COLUMNS) * CELL;
			if (d->flags & FLAME_END_FLAG)
			{
				s++;
				t++;
				texels = (int)(2.f * FLAME_END_TEXELS);
			}
		}

		rdpq_set_prim_color(RGBA32(d->color >> 24, (d->color >> 16) & 0xFF, (d->color >> 8) & 0xFF, d->color & 0xFF));
		rdpq_set_prim_depth_raw(d->depth, 0);
		rdpq_texture_rectangle_scaled(TILE0, d->x0, d->y0, d->x1, d->y1, s, t, s + texels, t + texels);
	}
	rdpq_mode_zoverride(false, 0.f, 0);
	fx.drawn += count;
	if (popped)
		draw_pops(view, m22, m32);
}

struct puff
{
	float z, x0, y0, x1, y1;
	uint8_t prim[4], env[3];
	uint8_t flip;
	uint16_t depth;
	uint8_t paint;
};
typedef char puff_size_check[sizeof(struct puff) == 32 ? 1 : -1];

static int compare_puffs(const void *a, const void *b)
{
	float za = ((const struct puff *)a)->z, zb = ((const struct puff *)b)->z;

	return za < zb ? 1 : za > zb ? -1 : 0;
}

static void mix(const uint8_t *a, const uint8_t *b, float t, uint8_t *out)
{
	for (int k = 0; k < 3; k++)
		out[k] = (uint8_t)(a[k] + (b[k] - a[k]) * t);
}

/* the fire's colour as it cools: 0 the flash's, 1 the coolest */
static void fire_colour(const struct explosion_look *look, float t, uint8_t *out)
{
	if (t < 0.2f)
		mix(look->flash, look->hot, t / 0.2f, out);
	else if (t < 0.5f)
		mix(look->hot, look->warm, (t - 0.2f) / 0.3f, out);
	else
		mix(look->warm, look->cool, n64_min_f(1.f, (t - 0.5f) / 0.5f), out);
}

/* One coherent ink color: a quick irregular splat and six falling drops.
   No smoke, white flash, hot core or color cycling in Paintball impacts. */
static int paint_puff(const struct explosion *e, int part, const float direction[3],
	float size, float offset[3], float *radius, float *alpha, struct puff *p)
{
	float r = e->kind * (1.f / 32.f), t;
	const unsigned char *color;
	if (!e->paint || e->paint > 6 || part < 0 || part > 6 || !isfinite(e->age) || e->age < 0.f) return 0;
	if (part == 0)
	{
		t = e->age / .14f;
		if (t >= 1.f) return 0;
		*radius = r * (.48f + .32f * t);
		*alpha = .95f * (1.f - t);
	}
	else
	{
		t = e->age / .48f;
		if (t >= 1.f) return 0;
		for (int k = 0; k < 3; k++) offset[k] = direction[k] * r * (.12f + 1.8f * t);
		offset[2] += r * (.45f * t - 1.5f * t * t);
		*radius = r * .085f * size * (1.f - .35f * t);
		*alpha = .95f * (1.f - t * t);
	}
	color = n64_paint_color(e->paint - 1);
	memcpy(p->prim, color, 3);
	memcpy(p->env, color, 3);
	return 1;
}

static void draw_explosions(const struct n64_particle_view *view)
{
	static struct puff puffs[MAXIMUM_EXPLOSIONS * EXPLOSION_PUFFS];
	int count = 0;
	/* (an explosion at the eye fills most of the view, not more) */
	float limit = (view->y1 - view->y0) * 0.8f;
	float m22 = (view->z_far + view->z_near) / (view->z_near - view->z_far);
	float m32 = -2.f * view->z_far * view->z_near / (view->z_far - view->z_near);

	if (!fx.fireball.buffer)
		return;
	/* (testing, port.json flag "debug_explosions": one every two seconds
	ahead of the first view, each kind in turn) */
	if (view->local_player == 0 && n64_debug_flag("debug_explosions"))
	{
		static unsigned long long last;
		static int kind;
		unsigned long long now = get_ticks();

		if (!last || now - last > 2ull * TICKS_PER_SECOND)
		{
			float at[3];

			for (int k = 0; k < 3; k++)
				at[k] = view->eye[k] + view->forward[k] * 6.f - view->up[k] * 0.5f;
			n64_explosion(at, kind);
			kind = (kind + 1) % N64_EXPLOSION_KINDS;
			last = now;
		}
	}
	for (int i = 0; i < MAXIMUM_EXPLOSIONS; i++)
	{
		struct explosion const *e = &fx.explosions[i];
		const struct explosion_look *look;
		float r;

		if (!e->live)
			continue;
		look = e->paint ? NULL : &explosion_looks[e->kind];
		r = e->paint ? e->kind * (1.f / 32.f) : look->radius;
		for (int part = 0; part < EXPLOSION_PUFFS; part++)
		{
			struct puff *p = &puffs[count];
			/* the puff's own direction, size and turn, from the explosion's seed */
			float d[3] = {hash2(part, 1, e->seed) * 2.f - 1.f, hash2(part, 2, e->seed) * 2.f - 1.f,
				hash2(part, 3, e->seed) * 1.4f - 0.4f};
			float length = sqrtf(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]) + 1e-3f;
			float size = 0.75f + 0.5f * hash2(part, 4, e->seed);
			float offset[3] = {0.f, 0.f, 0.f}, radius, alpha, t;
			float x, y, z, scale, depth, dx, dy, dz;

			for (int k = 0; k < 3; k++)
				d[k] /= length;
			p->paint = e->paint;
			if (e->paint)
			{
				if (!paint_puff(e, part, d, size, offset, &radius, &alpha, p)) continue;
			}
			else if (part == 0)
			{
				/* the flash */
				if (e->age >= FLASH_TIME)
					continue;
				t = e->age / FLASH_TIME;
				radius = r * 1.7f * (0.6f + 0.4f * t);
				alpha = 0.95f * (1.f - t);
				memcpy(p->prim, look->flash, 3);
				memcpy(p->env, look->hot, 3);
			}
			else if (part <= FIRE_PUFFS)
			{
				/* the fireball: puffs swelling outwards and up as they cool */
				t = e->age / FIRE_TIME;
				if (t >= 1.f)
					continue;
				for (int k = 0; k < 3; k++)
					offset[k] = d[k] * r * (0.2f + 0.45f * t);
				offset[2] += r * 0.45f * t;
				radius = r * 0.55f * size * (0.5f + 0.75f * sqrtf(t));
				fire_colour(look, t, p->prim);
				fire_colour(look, n64_min_f(1.f, t + 0.35f), p->env);
				alpha = t < 0.45f ? 1.f : 1.f - (t - 0.45f) / 0.55f;
			}
			else
			{
				/* the smoke: rising and spreading after the fire */
				t = (e->age - SMOKE_START) / SMOKE_TIME;
				if (t <= 0.f || t >= 1.f || look->smoke_amount <= 0.f)
					continue;
				for (int k = 0; k < 3; k++)
					offset[k] = d[k] * r * 0.45f;
				offset[2] += r * (0.4f + 1.4f * t);
				radius = r * 0.6f * size * (0.7f + 0.9f * t);
				for (int k = 0; k < 3; k++)
				{
					p->prim[k] = (uint8_t)n64_min_f(255.f, look->smoke[k] * 1.3f);
					p->env[k] = (uint8_t)(look->smoke[k] * 0.75f);
				}
				alpha = look->smoke_amount * 0.6f * (t < 0.15f ? t / 0.15f : 1.f - (t - 0.15f) / 0.85f);
			}
			/* placed like a particle */
			dx = e->position[0] + offset[0] - view->eye[0];
			dy = e->position[1] + offset[1] - view->eye[1];
			dz = e->position[2] + offset[2] - view->eye[2];
			x = dx * view->right[0] + dy * view->right[1] + dz * view->right[2];
			y = dx * view->up[0] + dy * view->up[1] + dz * view->up[2];
			z = dx * view->forward[0] + dy * view->forward[1] + dz * view->forward[2];
			if (z < view->z_least || (view->fog_end > 0.f && z > view->fog_end))
				continue;
			x *= view->x_scale;
			scale = view->pixels_per_unit / z;
			radius *= scale;
			if (radius > limit)
				radius = limit;
			p->x0 = view->center_x + x * scale - radius;
			p->x1 = view->center_x + x * scale + radius;
			p->y0 = view->center_y - y * scale - radius;
			p->y1 = view->center_y - y * scale + radius;
			if (radius < 0.5f || p->x1 < view->x0 || p->x0 > view->x1 || p->y1 < view->y0 || p->y0 > view->y1)
				continue;
			if (view->fog_end > 0.f && z > view->fog_start)
				alpha *= 1.f - (z - view->fog_start) / (view->fog_end - view->fog_start);
			if (alpha < 0.02f)
				continue;
			p->prim[3] = (uint8_t)(n64_min_f(alpha, 1.f) * 255.f);
			/* (its depth a little nearer than its middle: the ground it sits
			on does not cut it in half) */
			depth = n64_max_f(z - radius / scale * 0.6f, view->z_least);
			depth = (-m22 + m32 / depth) * 0.5f + 0.5f;
			p->depth = depth >= 1.f ? 0x7FFF : depth <= 0.f ? 0 : (uint16_t)(depth * 0x7FFF);
			if (view->chunky)
			{
				p->x0 = view->x0 + (p->x0 - view->x0) * view->chunky_scale;
				p->x1 = view->x0 + (p->x1 - view->x0) * view->chunky_scale;
			}
			p->z = z;
			p->flip = ((uint8_t)(hash2(part, 5, e->seed) * 4.f) & 3) |
				(e->paint ? (e->seed % 3) << 2 : 0);
			count++;
		}
	}
	if (!count)
		return;
	qsort(puffs, count, sizeof(puffs[0]), compare_puffs);
	rdpq_sync_pipe();
	rdpq_mode_begin();
	rdpq_set_mode_standard();
	/* the colour from the edge's (ENV) to the middle's (PRIM) by the texel,
	the texel times the puff's alpha the alpha */
	rdpq_mode_combiner(RDPQ_COMBINER1((PRIM, ENV, TEX0, ENV), (TEX0, 0, PRIM, 0)));
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_mode_zbuf(true, false);
	rdpq_mode_zoverride(true, 0.f, 0);
	rdpq_mode_filter(FILTER_BILINEAR);
	rdpq_mode_end();
	rdpq_tex_upload(TILE0, &fx.fireball, NULL);
	/* The three immutable 32x32 I4 splats share TMEM with the 32x32 I8
	   fireball: 1024 + 3*512 = 2560 bytes, below the RDP's 4096 bytes. */
	int paint_textures = 0;
	for (int i = 0; i < count; i++) if (puffs[i].paint) { paint_textures = 1; break; }
	if (paint_textures)
		for (int pattern = 0; pattern < 3; pattern++)
		{
			const unsigned char *data = n64_paint_mask(pattern);
			if (data)
			{
				surface_t mask = surface_make_linear((void *)data, FMT_I4, 32, 32);
				rdpq_tex_upload(TILE1 + pattern, &mask, &(rdpq_texparms_t){.tmem_addr = 1024 + pattern * 512});
			}
		}
	/* (ENV set again only when it changes: each change waits for the RDP's
	pipeline, a sync before it, and a fireball's puffs share their colours) */
	uint32_t env = 0;
	for (int i = 0; i < count; i++)
	{
		struct puff const *p = &puffs[i];
		int s0 = p->flip & 1 ? FIREBALL : 0, t0 = p->flip & 2 ? FIREBALL : 0;
		int tile = p->paint ? TILE1 + ((p->flip >> 2) % 3) : TILE0;
		uint32_t puff_env = (uint32_t)p->env[0] << 24 | (uint32_t)p->env[1] << 16 | (uint32_t)p->env[2] << 8 | 0xFF;
		if (p->paint && !n64_paint_mask((p->flip >> 2) % 3)) continue;

		rdpq_set_prim_color(RGBA32(p->prim[0], p->prim[1], p->prim[2], p->prim[3]));
		if (puff_env != env)
		{
			rdpq_set_env_color(RGBA32(p->env[0], p->env[1], p->env[2], 0xFF));
			env = puff_env;
		}
		rdpq_set_prim_depth_raw(p->depth, 0);
		rdpq_texture_rectangle_scaled(tile, p->x0, p->y0, p->x1, p->y1, s0, t0, FIREBALL - s0, FIREBALL - t0);
	}
	rdpq_mode_zoverride(false, 0.f, 0);
}

static void draw_sniper_ribbons(const struct n64_particle_view *view)
{
    int started = 0;
    /* (in a scope whose near plane is farther out twice: what is before it, then the rest) */
    int parts = view->z_near > view->z_least * 0.5f ? 2 : 1;
    for (int part = 0; part < parts * N64_SNIPER_RIBBONS; part++)
    {
        float projected[N64_SNIPER_CLIP][6];
        int i = part / parts;
        float age = sniper_ribbons[i].age;
        if (age >= N64_SNIPER_LIFE) continue;
        /* (how far it has faded: 0 held, 1 gone; Halo's width 0.044 world
        units held, 0.0875 gone -- its first 0.025 is under a pixel here) */
        float fade = age < N64_SNIPER_HOLD ? 0.f : (age - N64_SNIPER_HOLD) * (1.f / (N64_SNIPER_LIFE - N64_SNIPER_HOLD));
        int count = sniper_ribbon_geometry(view, sniper_ribbons[i].start, sniper_ribbons[i].end, 0.022f + 0.0215f * fade,
            projected, parts == 2 && !(part & 1));
        if (count < 3) continue;
        if (!started)
        {
            surface_t mask = surface_make_linear(n64_sniper_mask, FMT_I4, 16, 4);
            data_cache_hit_writeback(n64_sniper_mask, sizeof(n64_sniper_mask));
            rdpq_sync_pipe();
            rdpq_mode_begin();
            rdpq_set_mode_standard();
            rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, PRIM), (TEX0, 0, PRIM, 0)));
            rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
            rdpq_mode_zbuf(true, false);
            rdpq_mode_persp(true);
            rdpq_mode_filter(FILTER_BILINEAR);
            rdpq_mode_end();
            rdpq_tex_upload(TILE0, &mask, NULL);
            started = 1;
        }
        float alpha = 1.f - fade;
        if (view->fog_end > view->fog_start)
        {
            /* (the fog at its nearest vertex: a long ribbon that passes the
            view is as clear there as a short one, whatever its far end) */
            float inv = projected[0][5];
            for (int v = 1; v < count; v++) if (projected[v][5] > inv) inv = projected[v][5];
            float z = 1.f / inv;
            if (z > view->fog_end) continue;
            if (z > view->fog_start) alpha *= 1.f - (z - view->fog_start) / (view->fog_end - view->fog_start);
        }
        /* Halo's colours: gold (242, 217, 151) at first, grey (196, 196, 196)
        held, then fading out (its bitmap's alpha at most 0.73) */
        int a = (int)(alpha * 186.f);
        rdpq_set_prim_color(age < N64_SNIPER_GOLD ? RGBA32(242, 217, 151, a) : RGBA32(196, 196, 196, a));
        for (int v = 1; v < count - 1; v++) rdpq_triangle(&TRIFMT_ZBUF_TEX, projected[0], projected[v], projected[v + 1]);
    }
}

/* this view's dots: a square of 2-4 pixels for each projectile whose model
had no room in it (a grenade in flight, a rocket where memory is short), in
its own colour, faded in the fog and depth-tested -- one of 3-6 for a plasma
grenade while its star's module is out -- whatever the module (it is given
back where memory is short) and the setting (OFF too: the model's rule is not
the setting's); one of 3-6 for each charged plasma shot while the module is
out or new, but not at OFF; then (the module's) its segments */
static void draw_projectiles(const struct n64_particle_view *view)
{
	float position[3], depth_a = 0.f, depth_b = 0.f, fog_per = 0.f;
	unsigned long color;
	int mode = 0;

	int shots = projectile_map_mode && (!n64_projectiles_entry || projectile_unmoved);

	for (int cursor = 0, shot = 0; projectile_map_live && (n64_projectile_dot_next(&cursor, position, &color) ||
		(shots && n64_charged_shot_next(&shot, position, &color)));)
	{
		float d[3], z, per_z, s, x, y, half, fog, depth;

		for (int k = 0; k < 3; k++)
			d[k] = position[k] - view->eye[k];
		z = d[0] * view->forward[0] + d[1] * view->forward[1] + d[2] * view->forward[2];
		if (!(z > view->z_least) || (view->fog_end > 0.f && z >= view->fog_end))
			continue;
		per_z = 1.f / z;
		s = view->pixels_per_unit * per_z;
		x = view->center_x + (d[0] * view->right[0] + d[1] * view->right[1] + d[2] * view->right[2]) * view->x_scale * s;
		y = view->center_y - (d[0] * view->up[0] + d[1] * view->up[1] + d[2] * view->up[2]) * s;
		half = n64_min_f(n64_max_f(0.1f * s, 1.f), 2.f);
		if (color & N64_DOT_LARGE)
			half *= 1.5f;
		if (!isfinite(x + y) || x + half < view->x0 || x - half >= view->x1 || y + half < view->y0 || y - half >= view->y1)
			continue;
		/* (the view's constants, at its first dot: tiny3d's depth as a - b / z
		-- the particles' depth -- and the fog's inverse length, 0: none; the
		module's own the same) */
		if (!mode)
		{
			depth_a = (view->z_far + view->z_near) / (view->z_far - view->z_near) * 0.5f + 0.5f - view->depth_pull;
			depth_b = view->z_far * view->z_near / (view->z_far - view->z_near) / 0.995f;
			fog_per = view->fog_end > view->fog_start ? 1.f / (view->fog_end - view->fog_start) : 0.f;
			rdpq_sync_pipe();
			rdpq_mode_begin();
			rdpq_set_mode_standard();
			rdpq_mode_combiner(RDPQ_COMBINER_FLAT);
			rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
			rdpq_mode_zbuf(true, false);
			rdpq_mode_zoverride(true, 0.f, 0);
			rdpq_mode_end();
			mode = 1;
		}
		fog = fog_per > 0.f && z > view->fog_start ? 1.f - (z - view->fog_start) * fog_per : 1.f;
		depth = depth_a - depth_b * per_z;
		rdpq_set_prim_depth_raw((uint16_t)(int)((depth >= 1.f ? 1.f : depth <= 0.f ? 0.f : depth) * 0x7FFF), 0);
		rdpq_set_prim_color(RGBA32(color >> 16, (color >> 8) & 0xFF, color & 0xFF, (int)(fog * 255.f)));
		/* (CHUNKY and MEDIUM: in the pixels drawn, at least one wide) */
		float across = half;

		if (view->chunky)
		{
			x = view->x0 + (x - view->x0) * view->chunky_scale;
			across = n64_max_f(half * view->chunky_scale, 0.5f);
		}
		rdpq_fill_rectangle(x - across, y - half, x + across, y + half);
	}
	if (n64_projectiles_entry)
		n64_projectiles_entry->draw(view, projectile_views, &mode);
	if (mode)
		rdpq_mode_zoverride(false, 0.f, 0);
}

void n64_particles_draw(const struct n64_particle_view *view)
{
	/* (the projectiles' own setting, not PARTICLES') */
	if (!view->first_person)
		draw_projectiles(view);
	if (fx.disabled) return;
	draw_particles(view);
	/* (explosions are the world's: not in the first-person pass) */
	if (!view->first_person)
	{
		draw_explosions(view);
		draw_sniper_ribbons(view);
	}
}

void n64_particles_statistics(unsigned long *spawned, unsigned long *drawn, unsigned long *reads, int *live)
{
	*spawned = fx.spawned;
	*drawn = fx.drawn;
	*reads = fx.reads;
	*live = fx.live;
}

void n64_particles_set_view_count(int views)
{
	projectile_views = (uint8_t)(views > 1 ? views : 1);
	fx.budget = views > 2 ? 0.5f : 1.f;
}

void n64_particles_set_enabled(int on)
{
	fx.disabled = !on;
}

int n64_particles_enabled(void)
{
	return !fx.disabled;
}
