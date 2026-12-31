/*
N64_PROJECTILES.C

The projectiles' tracers, trails and glows: a module, rom:/projectiles.dso
(tools/n64_build.py), loaded by the program (n64_particles.c) only while the
setting is LIGHT, HEAVY or FULL and the heap has its room, and given back first when
anything else needs memory. Its code, its looks and its segments are memory only
while it is in; the program keeps the setting, the per-tick hook
(source/items/projectiles.c) and the dots, with their own drawing.

A bullet or a bolt has no model, and Halo draws it with what it attaches: a
contrail (the tracer) and a light volume (the glowing head of a plasma bolt,
a needle, a rocket's exhaust). The N64 makes neither, so nothing showed
where fire went. Each tick's move of a projectile with such a look comes
here (the entry segment): one segment a projectile a frame, the moves of the
frame's ticks joined, drawn in the world pass with the RDP's rectangles (fill
rectangles for the trails, soft textured ones for the glows; triangles only
for the charged plasma shot's contrail): a tracer's trail, its move since the
last frame as Halo's tracer contrail (PROJECTILE_TRACER_FRAMES), thin; a
HEAVY (and FULL) bolt trail kept for 0.125 s (bolt_life) and fading as it
ages; a light volume's glow, in the frame after the tick that made it, wide
and its length behind the projectile. Visual only: no game state, no random
numbers.
*/

#include <libdragon.h>
#include <math.h>
#include <string.h>

#include "n64.h"
#include "n64_projectiles_module.h"

/* (compiled for size, -Os, as a module; the per-bar work for speed) */
#define HOT __attribute__((optimize("O2")))

#define PROJECTILE_SEGMENTS 64
#define PROJECTILE_SLOTS 64
/* a trail's life, in frames. A tracer's: Halo's, one frame. Each point of
Halo's tracer contrail is drawn in one frame (the assault rifle's tracer
contrail tag goes from yellow to black in 0.010-0.0125 s, under a frame,
and its additive blend draws no black; contrails.c,
contrail_update_points), so its tracer on the screen is the round's move
since the last frame: solid over its newer half (the frame's newer
points) and fading to nothing over its older half. (4 keeps each move for
4 frames, fading with age: a round's whole path at its end; a
compile-time option.) A HEAVY (and FULL) bolt trail's: as long as Halo's, 0.125 s
(the stock tag weapons\plasma rifle\plasma's contrail: its points fade
from white to nothing in 0.125 s; the contrail tags are not on the
cartridge), in frames of the measured frame time: 4 frames at 30 a
second, 2 at 15, 1 at 10 and below (projectile_bolt_life), at most
PROJECTILE_BOLT_FRAMES */
#define PROJECTILE_TRACER_FRAMES 1
#define PROJECTILE_BOLT_FRAMES 4
#define PROJECTILE_BOLT_SECONDS 0.125f
/* The ring's order: segments are made at block->next, one after another,
with frames 0, and every frame ages them all alike (at most PROJECTILE_OLD,
an unused segment's). So from the newest (next - 1) to the oldest, frames never
falls: past a segment older than a life, every one is; past one at
PROJECTILE_OLD, every one is. The draw and the ageing stop there, and a trail's search
for its older moves stops past the frame it looks for. */
#define PROJECTILE_LIFE_MOST (PROJECTILE_BOLT_FRAMES > PROJECTILE_TRACER_FRAMES ? \
	PROJECTILE_BOLT_FRAMES : PROJECTILE_TRACER_FRAMES)
/* a trail's bars on the screen: as many for a whole fade (fewer for less:
one a frame of age), at most as many for its cost */
#define PROJECTILE_FADE_BARS 4
#define PROJECTILE_LINE_BARS 48
/* the tracers' and trails' bars a frame, all views (each view its share):
past it a trail's oldest bars are dropped, its head kept -- a tracer keeps
at least PROJECTILE_HEAD_BARS of its newest, a bolt's trail none (its glow
stays). Far above a fight's (bar case 4 players ~25 a frame, plasma HEAVY
~50): it caps a storm's cost, ~7 ms of bars at LIGHT and ~14 at HEAVY
without it */
#define PROJECTILE_BAR_BUDGET 256
#define PROJECTILE_HEAD_BARS 4

struct projectile_segment
{
	float start[3], end[3];
	/* RGB; the top byte its parts (bit 0 the trail, bit 1 the glow), the
	glow's length in 1/8 world units (bits 2-4), bit 5 its model only a
	glow (a needle's: a bright glow), bit 6 its glow drawn for its model (not
	under the view's limit), and bit 7 a light attached (a bright glow) */
	uint32_t color;
	/* the projectile's absolute object index + 1 (bits 0-12); a solid
	glow's owner, its local player + 1 (bits 13-15; 0: none) */
	uint16_t key;
	/* the glow's radius, 1/256 world units */
	uint8_t radius;
	/* frames since the tick that made it (a glow drawn at 1, a trail's
	piece from 1 to its life; at most PROJECTILE_OLD), whether it is a charged
	plasma shot's, and the glow's opacity, the light volume's far alpha in 1/20
	(at most 14; 15: solid, alpha 1) */
	uint8_t frames : 3, charged : 1, opacity : 4;
};
/* (never drawn) */
#define PROJECTILE_OLD 7

/* the segments: the module's own memory, given back with it */
static struct projectile_block
{
	struct projectile_segment segments[PROJECTILE_SEGMENTS];
	/* a projectile's segment of this frame + 1, by its key */
	uint8_t slot[PROJECTILE_SLOTS];
	uint8_t next;
} block;
/* a HEAVY (and FULL) bolt trail's life in frames, from the frame time smoothed over
about 8 frames (n64_particles_update's): it moves by one only where 0.125 s
in frames is 0.75 past it, so it does not flicker between two */
static uint8_t bolt_life;
/* the map's mode: 1 LIGHT, 2 HEAVY, 3 FULL (HEAVY where the FULL part had no room) */
int n64_projectiles_map_mode;
typedef char projectile_segment_size_check[sizeof(struct projectile_segment) == 32 ? 1 : -1];
/* (a trail's older moves are marked in 64 bits, one a segment) */
typedef char projectile_segments_check[PROJECTILE_SEGMENTS <= 64 ? 1 : -1];
typedef char projectile_old_check[PROJECTILE_LIFE_MOST < PROJECTILE_OLD ? 1 : -1];
/* ---------- the charged plasma shot's trail

Halo's contrail (weapons\plasma rifle\plasma charged bolt), which it adds to
the picture: 0.5 world units wide at the shot, 0.2 after 0.125 s, 0.05 when it
is gone, 1.1 to 1.3 s; its light falls with the square of what is left of that
time, and where it is seen along its length it fades. It tells a charged shot
from a bolt to all who do not stand behind it. Here one ribbon a shot, from the
places the shot was at: one kept each 0.3 s (it turns toward its target). */
#define CHARGED_TRAILS 8
#define CHARGED_KNOTS 5
#define CHARGED_SPAN 0.3f
#define CHARGED_HEAD 0.125f
#define CHARGED_LIFE 1.05f
/* (a shot in flight moves in each tick: one that did not for so long is gone) */
#define CHARGED_GONE 0.25f

static struct charged_trail
{
	/* the places kept, the newest first, and the seconds since */
	float knot[CHARGED_KNOTS][3], age[CHARGED_KNOTS];
	/* the shot's place, and the seconds since it moved (gone: they grow) */
	float head[3], since;
	/* the projectile's (as a segment's); the places kept (0: no trail) */
	uint16_t key;
	uint8_t count;
} charged[CHARGED_TRAILS];
/* (the picture runs along the trails: three a second) */
static float charged_clock;

void n64_projectiles_charged_moved(const float *from, const float *to, int key)
{
	struct charged_trail *trail = NULL, *take = NULL;

	for (int i = 0; i < CHARGED_TRAILS && !trail; i++)
	{
		struct charged_trail *at = &charged[i];

		if (at->count && at->key == (uint16_t)key && !memcmp(from, at->head, sizeof(at->head)))
			trail = at;
		/* (a free one, else the one whose shot is gone longest) */
		else if ((!at->count || at->since > CHARGED_GONE) &&
			(!take || (take->count && (!at->count || at->since > take->since))))
			take = at;
	}
	if (!trail)
	{
		/* (all of them follow shots in flight: it has none until one is free) */
		if (!take)
			return;
		trail = take;
		trail->count = 0;
		trail->since = 0.f;
		trail->key = (uint16_t)key;
		memcpy(trail->head, from, sizeof(trail->head));
	}
	if (!trail->count || trail->age[0] >= CHARGED_SPAN)
	{
		int keep = trail->count < CHARGED_KNOTS ? trail->count : CHARGED_KNOTS - 1;

		memmove(trail->knot[1], trail->knot[0], keep * sizeof(trail->knot[0]));
		memmove(&trail->age[1], &trail->age[0], keep * sizeof(trail->age[0]));
		memcpy(trail->knot[0], trail->head, sizeof(trail->head));
		trail->age[0] = trail->since;
		trail->count = (uint8_t)(keep + 1);
	}
	memcpy(trail->head, to, sizeof(trail->head));
	trail->since = 0.f;
}

/* a frame of dt seconds */
static void charged_update(float dt)
{
	charged_clock += dt * 3.f;
	charged_clock -= (float)(int)charged_clock;
	for (int i = 0; i < CHARGED_TRAILS; i++)
	{
		struct charged_trail *trail = &charged[i];

		trail->since += dt;
		for (int k = 0; k < trail->count; k++)
			trail->age[k] += dt;
		if (trail->since >= CHARGED_LIFE)
			trail->count = 0;
	}
}

/* where the shot was age seconds ago, in the view's frame (right, up,
forward), and that age: the trail's end where it is not so long */
HOT static void charged_place(const struct n64_particle_view *view, const struct charged_trail *trail, float age, float out[4])
{
	const float *a = trail->head, *b = a;
	float t = 0.f, d[3];

	out[3] = trail->since;
	for (int k = 0; k < trail->count && out[3] < age; k++)
	{
		float gap = trail->age[k] - out[3];

		a = b;
		b = trail->knot[k];
		t = gap > age - out[3] ? (age - out[3]) / gap : 1.f;
		/* (exactly: a sum a little under it would go on to the next piece) */
		out[3] = t < 1.f ? age : trail->age[k];
	}
	for (int c = 0; c < 3; c++)
		d[c] = a[c] + (b[c] - a[c]) * t - view->eye[c];
	out[0] = d[0] * view->right[0] + d[1] * view->right[1] + d[2] * view->right[2];
	out[1] = d[0] * view->up[0] + d[1] * view->up[1] + d[2] * view->up[2];
	out[2] = d[0] * view->forward[0] + d[1] * view->forward[1] + d[2] * view->forward[2];
}

/* the segments new, after the module's load (an unused segment is
PROJECTILE_OLD: never drawn) */
static void begin(int mode, float frame_time)
{
	/* (FULL: its long trails are the FULL part's, rom:/projectiles_full.dso,
	loaded by the program with this module where the heap has its room; else
	HEAVY) */
	if (mode == 3 && !n64_projectiles_full_entry)
		mode = 2;
	n64_projectiles_map_mode = mode;
	n64_projectiles_looks_clear();
	memset(block.segments, 0xFF, sizeof(block.segments));
	memset(block.slot, 0, sizeof(block.slot));
	memset(charged, 0, sizeof(charged));
	block.next = 0;
	/* (the life nearest 0.125 s in frames) */
	for (bolt_life = 1; bolt_life < PROJECTILE_BOLT_FRAMES && PROJECTILE_BOLT_SECONDS / frame_time > bolt_life + 0.5f;)
		bolt_life++;
}

/* the slots a key may use, from its own: PROJECTILE_PROBES (keys 64
apart, objects' indices 64 apart, share a slot) */
#define PROJECTILE_PROBES 4

/* whether a move of the key's from from goes on from the segment: made in this
frame, and ended there */
static int joins(const struct projectile_segment *segment, const float *from, int key)
{
	float gap = 0.f;

	if (segment->frames || segment->key != (uint16_t)key)
		return 0;
	for (int k = 0; k < 3; k++)
		gap += (from[k] - segment->end[k]) * (from[k] - segment->end[k]);
	return gap <= 0.0001f;
}

static struct projectile_segment *record(const float *from, const float *to, unsigned long color, int radius, int opacity,
	int key, int charged)
{
	struct projectile_block *block_ = &block;
	struct projectile_segment *segment = NULL;
	int index, free_slot = -1;

	/* (a later tick's move in the same frame joins its segment -- the
	trail's piece from where it was at the last frame, the glow where it is
	now -- only where the move starts where the segment ends: an object's
	index is used again at once, in the next tick of the same frame, by
	another projectile, which starts a segment of its own) */
	for (int j = 0; j < PROJECTILE_PROBES; j++)
	{
		int slot = (key + j) & (PROJECTILE_SLOTS - 1);
		struct projectile_segment *at;

		index = block_->slot[slot] - 1;
		at = &block_->segments[index < 0 ? 0 : index];
		if (index >= 0 && joins(at, from, key))
		{
			segment = at;
			break;
		}
		/* (a slot to take: free, or its segment from an earlier frame) */
		if (free_slot < 0 && (index < 0 || at->frames))
			free_slot = slot;
	}
	/* (more projectiles than slots: a charged shot's is looked for one by one,
	else the shot would be two balls) */
	for (int j = 0; charged && !segment && j < PROJECTILE_SEGMENTS; j++)
		if (block_->segments[j].charged && joins(&block_->segments[j], from, key))
			segment = &block_->segments[j];
	if (!segment)
	{
		index = block_->next;
		/* (more than the ring's segments in a frame take the oldest's place:
		not a charged shot's of this frame, nothing else shows it. Where all 64
		are such ones, more than 16 players can have in the air: none) */
		for (int j = 0; block_->segments[index].charged && !block_->segments[index].frames; j++)
		{
			if (j == PROJECTILE_SEGMENTS)
				return NULL;
			index = (index + 1) % PROJECTILE_SEGMENTS;
		}
		block_->next = (uint8_t)((index + 1) % PROJECTILE_SEGMENTS);
		block_->slot[free_slot >= 0 ? free_slot : key & (PROJECTILE_SLOTS - 1)] = (uint8_t)(index + 1);
		segment = &block_->segments[index];
		memcpy(segment->start, from, sizeof(segment->start));
		segment->key = (uint16_t)key;
		segment->frames = 0;
	}
	memcpy(segment->end, to, sizeof(segment->end));
	segment->color = (uint32_t)color;
	segment->charged = (uint8_t)charged;
	segment->radius = (uint8_t)radius;
	segment->opacity = (uint8_t)(opacity < 0 ? 0 : opacity > 15 ? 15 : opacity);
	return segment;
}

void n64_projectiles_segment_record(const float *from, const float *to, unsigned long color, int radius, int opacity, int key,
	int charged)
{
	record(from, to, color, radius, opacity, key, charged);
}

/* the glows that stand for a model this frame (n64_projectiles_hides_model),
at most PROJECTILE_MODEL_GLOWS: every view has room for them all, its other
glows besides (draw), so a model is never left out while its glow is not
drawn */
#define PROJECTILE_MODEL_GLOWS 16
static uint8_t model_glows;
/* this frame's still glows: a stuck or resting needle's (Halo draws its
light volume, a widget on the object, moving or not), drawn in every view of
the frame. Their own room, not the ring's: the gather never writes the ring,
so it neither takes a marked glow's segment nor shortens the trails */
static struct { float at[3]; uint32_t color; uint16_t key; uint8_t radius, opacity; } stills[PROJECTILE_MODEL_GLOWS];
/* (and the views drawn of this frame: the stills go after its last) */
static uint8_t still_count, still_views;

int n64_projectiles_model_glow(void)
{
	if (model_glows >= PROJECTILE_MODEL_GLOWS)
		return 0;
	model_glows++;
	return 1;
}

/* a still glow at at, drawn this frame (n64_projectiles_hides_model, after
n64_projectiles_model_glow: at most PROJECTILE_MODEL_GLOWS) */
void n64_projectiles_segment_still(const float *at, unsigned long color, int radius, int opacity, int key)
{
	if (still_count >= PROJECTILE_MODEL_GLOWS)
		return;
	memcpy(stills[still_count].at, at, sizeof(stills[still_count].at));
	stills[still_count].color = (uint32_t)color | 0x40UL << 24;
	stills[still_count].key = (uint16_t)key;
	stills[still_count].radius = (uint8_t)radius;
	stills[still_count].opacity = (uint8_t)(opacity < 0 ? 0 : opacity > 15 ? 15 : opacity);
	still_count++;
}

/* whether the projectile with the key (its absolute index + 1) has a glow
that this frame draws: a segment its moves made in the last tick (a stuck or
resting projectile makes none, nor does a frame without a tick). A model
that is only a glow is left out only then (n64_projectiles_hides_model):
no needle goes undrawn */
int n64_projectiles_segment_fresh(int key)
{
	for (int j = 0; j < PROJECTILE_PROBES; j++)
	{
		int index = block.slot[(key + j) & (PROJECTILE_SLOTS - 1)] - 1;
		struct projectile_segment *at = &block.segments[index < 0 ? 0 : index];

		if (index >= 0 && at->frames == 1 && (at->key & 0x1FFF) == key && ((at->color >> 24) & 2))
		{
			/* (it stands for the model now: drawn past the view's limit, in
			the room kept for such glows -- at most PROJECTILE_MODEL_GLOWS
			a frame, the caller's count) */
			at->color |= 0x40UL << 24;
			return 1;
		}
	}
	return 0;
}

/* a frame of dt seconds: the trails' life from the smoothed frame time, the
segments a frame older, if it had a tick (else what the last tick moved would
be gone before the next one moves it) */
static void update(float dt, float frame_time, int ticked)
{
	if (!(isfinite(dt) && dt > 0.f))
		return;
	if (n64_projectiles_full_entry)
		n64_projectiles_full_entry->update(dt);
	charged_update(dt);
	float frames = PROJECTILE_BOLT_SECONDS / frame_time;

	if (frames > bolt_life + 0.75f && bolt_life < PROJECTILE_BOLT_FRAMES)
		bolt_life++;
	else if (frames < bolt_life - 0.75f && bolt_life > 1)
		bolt_life--;
	/* (newest first, to the first at PROJECTILE_OLD: the ring's order, below) */
	for (int k = 1; ticked && k <= PROJECTILE_SEGMENTS; k++)
	{
		struct projectile_segment *segment =
			&block.segments[(block.next + PROJECTILE_SEGMENTS - k) % PROJECTILE_SEGMENTS];

		if (segment->frames == PROJECTILE_OLD)
			break;
		segment->frames++;
	}
}

/* ---------- the drawing (the program's dots draw their own) */

static struct { float depth_a, depth_b, fog_start, fog_per; } projectile_view;

/* a point on the view's screen, its distance and its inverse; 0 behind the
near plane */
HOT static int projectile_point(const struct n64_particle_view *view, const float point[3], float out[2],
	float *z, float *per_z)
{
	float d[3], s;

	for (int k = 0; k < 3; k++)
		d[k] = point[k] - view->eye[k];
	*z = d[0] * view->forward[0] + d[1] * view->forward[1] + d[2] * view->forward[2];
	if (!(*z > view->z_least))
		return 0;
	*per_z = 1.f / *z;
	s = view->pixels_per_unit * *per_z;
	out[0] = view->center_x + (d[0] * view->right[0] + d[1] * view->right[1] + d[2] * view->right[2]) * view->x_scale * s;
	out[1] = view->center_y - (d[0] * view->up[0] + d[1] * view->up[1] + d[2] * view->up[2]) * s;
	return isfinite(out[0] + out[1]);
}

/* the prim colour last set for the projectiles, its alpha's top 5 bits
(projectile_begin: none), and the prim depth last set (draw: none) */
static uint32_t projectile_prim;
static int projectile_prim_set;
static uint32_t projectile_z;

/* the RDP's colour set: rgb with alpha a (0-255), prim its key (not HOT:
libdragon's inline colour packing, color_to_packed32, inlines only into a
function of the file's own optimisation, not into the O2 ones) */
static __attribute__((noinline)) void projectile_color_set(uint32_t rgb, int a, uint32_t prim)
{
	rdpq_set_prim_color(RGBA32(rgb >> 16, (rgb >> 8) & 0xFF, rgb & 0xFF, a));
	projectile_prim = prim;
	projectile_prim_set = 1;
}

/* the RDP's colour rgb with alpha a (0-255), set again only where it changes */
HOT static inline void projectile_color(uint32_t rgb, int a)
{
	/* (the RDP's blender reads an alpha's top 5 bits: alphas that share
	them draw alike, so the colour is set again only where they change) */
	uint32_t prim = (rgb & 0xFFFFFF) << 5 | ((uint32_t)a >> 3 & 0x1F);

	if (!projectile_prim_set || prim != projectile_prim)
		projectile_color_set(rgb, a, prim);
}

/* the RDP's prim depth, set again only where it changes */
HOT static void projectile_set_depth(uint16_t z)
{
	if (z != projectile_z)
	{
		rdpq_set_prim_depth_raw(z, 0);
		projectile_z = z;
	}
}

/* a trail's bars laid out (trail), sent to the RDP a chunk at a time: their
values first, then the commands, so no bar's values are kept across a call */
#define PROJECTILE_CHUNK 32
struct projectile_bar { float x0, y0, x1, y1; uint16_t z; int16_t a; };

HOT static __attribute__((noinline)) void projectile_send(const struct projectile_bar *bars, int count, uint32_t rgb)
{
	for (int i = 0; i < count; i++)
	{
		projectile_set_depth(bars[i].z);
		projectile_color(rgb, bars[i].a);
		rdpq_fill_rectangle(bars[i].x0, bars[i].y0, bars[i].x1, bars[i].y1);
	}
}

/* the glows' mode and texture, set once a view before its first glow (*mode
2; the trails' and the dots' flat mode is 1): the program's soft round
falloff (n64_projectile_glow_texels, a quarter of 16x16 I4, mirrored in S
and T; its intensity is the alpha, the colour is the prim colour). Halo
draws a bolt's light volume and lens flare with soft round bitmaps, not
with solid squares. The mode's depth override sets the prim depth (0): the
depth is set again at the first glow. HOT, as the trails' mode: compiled for
size, libdragon's inline mode helpers would not inline, and the program
would keep their copies for the module */
HOT static void projectile_glow_begin(int *mode)
{
	surface_t glow = surface_make_linear((void *)n64_projectile_glow_texels, FMT_I4, 8, 8);

	projectile_prim_set = 0;
	projectile_z = ~0UL;
	rdpq_sync_pipe();
	rdpq_mode_begin();
	rdpq_set_mode_standard();
	rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, PRIM), (TEX0, 0, PRIM, 0)));
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_mode_zbuf(true, false);
	rdpq_mode_zoverride(true, 0.f, 0);
	rdpq_mode_filter(FILTER_BILINEAR);
	rdpq_mode_end();
	rdpq_tex_upload(TILE0, &glow, &(rdpq_texparms_t){ .s = { .repeats = 2, .mirror = true },
		.t = { .repeats = 2, .mirror = true } });
	*mode = 2;
}

/* a soft round glow from x0, y0 to x1, y1 on the view's screen, if on it
and not too faint to show (in CHUNKY and MEDIUM narrower where drawn, at
least a drawn pixel wide), the texture sampled at each pixel's middle (a
glow of a few pixels still has its bright middle); one copy */
HOT static __attribute__((noinline)) void projectile_bar(const struct n64_particle_view *view, float x0, float y0, float x1, float y1, uint32_t rgb,
	float alpha)
{
	if (alpha < 1.f / 32.f || x1 < view->x0 || x0 >= view->x1 || y1 < view->y0 || y0 >= view->y1)
		return;
	if (view->chunky)
	{
		x0 = view->x0 + (x0 - view->x0) * view->chunky_scale;
		x1 = view->x0 + (x1 - view->x0) * view->chunky_scale;
		/* (at least a drawn pixel wide: the RDP draws no narrower
		rectangle -- a small glow's bright middle) */
		if (x1 - x0 < 1.f)
		{
			float middle = (x0 + x1) * 0.5f;

			x0 = middle - 0.5f;
			x1 = middle + 0.5f;
		}
	}
	float ds = 16.f / (x1 - x0), dt = view->chunky ? 16.f / (y1 - y0) : ds, s0 = 0.5f * ds - 0.5f, t0 = 0.5f * dt - 0.5f;

	/* (the RDP takes no negative place: cut at the screen's edge) */
	if (x0 < 0.f)
	{
		s0 -= x0 * ds;
		x0 = 0.f;
	}
	if (y0 < 0.f)
	{
		t0 -= y0 * dt;
		y0 = 0.f;
	}
	projectile_color(rgb, (int)(alpha * 255.f));
	rdpq_texture_rectangle_raw(TILE0, x0, y0, x1, y1, s0, t0, ds, dt);
}

/* a soft glow of half-size half pixels at x, y on the view's screen, if on it */
HOT static void projectile_square(const struct n64_particle_view *view, float x, float y, float half, uint32_t rgb,
	float alpha)
{
	projectile_bar(view, x - half, y - half, x + half, y + half, rgb, alpha);
}

/* the mode, set where it is the first thing drawn */
HOT static void projectile_begin(int *mode)
{
	if (*mode)
		return;
	projectile_prim_set = 0;
	rdpq_sync_pipe();
	rdpq_mode_begin();
	rdpq_set_mode_standard();
	rdpq_mode_combiner(RDPQ_COMBINER_FLAT);
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_mode_zbuf(true, false);
	rdpq_mode_zoverride(true, 0.f, 0);
	rdpq_mode_end();
	*mode = 1;
}

/* a distance's fog (1 none, 0 all), and the prim depth from its inverse */
HOT static float projectile_fog(float z)
{
	return projectile_view.fog_per > 0.f && z > projectile_view.fog_start ?
		1.f - (z - projectile_view.fog_start) * projectile_view.fog_per : 1.f;
}

HOT static float projectile_depth(float per_z)
{
	float depth = projectile_view.depth_a - projectile_view.depth_b * per_z;

	return depth >= 1.f ? 1.f : depth <= 0.f ? 0.f : depth;
}

/* a glow found in a view's first pass, drawn in its second (its segment,
its place, fog, scale and prim depth) */
struct projectile_glow { float head[2], alpha, scale; uint16_t z; uint8_t at; };

/* a point's place in the view, its fog, scale and depth; 0: not drawn
(behind, past the fog, off the view) */
HOT static int projectile_place(const struct n64_particle_view *view, const float point[3], struct projectile_glow *glow)
{
	float z, per_z;

	if (!projectile_point(view, point, glow->head, &z, &per_z) || (view->fog_end > 0.f && z >= view->fog_end) ||
		glow->head[0] < view->x0 - 28.f || glow->head[0] > view->x1 + 28.f || glow->head[1] < view->y0 - 28.f ||
		glow->head[1] > view->y1 + 28.f)
		return 0;
	glow->alpha = projectile_fog(z);
	glow->scale = view->pixels_per_unit * per_z;
	glow->z = (uint16_t)(projectile_depth(per_z) * 0x7FFF);
	return 1;
}

/* a row of soft glows to the head from the point units behind it along the
segment, at most cap pixels: count glows (the head alone where the row is
under 4 pixels), from 0.6 of size pixels across and 0.35 of alpha at the
tail to size and alpha at the head */
HOT static void row(const struct n64_particle_view *view, struct projectile_segment const *segment,
	const float head[2], float units, float cap, int count, float size, uint32_t rgb, float alpha)
{
	float d[3], length2 = 0.f, tail[2], z, per_z, keep;

	for (int k = 0; k < 3; k++)
	{
		d[k] = segment->end[k] - segment->start[k];
		length2 += d[k] * d[k];
	}
	/* (the row's length: the light volume's, or the frame's move where it
	is shorter, a slow or new projectile) */
	float move = sqrtf(length2);

	keep = move > units ? units / move : 1.f;
	for (int k = 0; k < 3; k++)
		d[k] = segment->end[k] - d[k] * keep;
	if (!projectile_point(view, d, tail, &z, &per_z))
		tail[0] = head[0], tail[1] = head[1];
	float lx = head[0] - tail[0], ly = head[1] - tail[1], length = sqrtf(lx * lx + ly * ly);
	if (length > cap)
	{
		lx *= cap / length;
		ly *= cap / length;
	}
	if (length < 4.f)
		count = 1;
	/* (count 3 or 1) */
	for (int n = 1; n <= count; n++)
	{
		float t = count > 1 ? (float)(n - 1) * 0.5f : 1.f;

		projectile_square(view, head[0] - lx * (1.f - t), head[1] - ly * (1.f - t), size * (0.3f + 0.2f * t), rgb,
			alpha * (0.35f + 0.65f * t * t));
	}
}

/* a trail: the line from start (alpha a) to end (alpha b, reached at knee
of the way and kept to the end), cut to the view's depth (in front of the near plane, short of the fog's end), as bars
along its longer axis on the screen, each at most a pixel off the line
across it (more past PROJECTILE_LINE_BARS bars a part: a line over 48
pixels across steps), at least one a frame of its fade (PROJECTILE_FADE_BARS
for a whole fade): a solid line in few of the RDP's rectangles where it is
near level or upright. Each bar has its own alpha, fog and depth (the
depth is linear along the line on the screen). At most *bars bars, the
newest (the oldest dropped first: the head is kept); *bars then the bars
laid out. 0: not drawn */
HOT static int trail(const struct n64_particle_view *view, const float start[3], const float end[3],
	float alpha_a, float alpha_b, float knee, float width, uint32_t rgb, int *mode, int *bars)
{
	int most = *bars;

	*bars = 0;
	float p[2][3], z[2], s[2][2], range[2] = { 0.f, 1.f }, near = view->z_least * 1.01f, far = view->fog_end > 0.f ? view->fog_end : view->z_most;

	for (int i = 0; i < 2; i++)
	{
		const float *q = i ? end : start;

		z[i] = 0.f;
		for (int k = 0; k < 3; k++)
		{
			p[i][k] = q[k];
			z[i] += (q[k] - view->eye[k]) * view->forward[k];
		}
	}
	if (!isfinite(z[0] + z[1]) || (z[0] < near && z[1] < near) || (z[0] >= far && z[1] >= far))
		return 0;
	/* (cut where it leaves the view's depth) */
	for (int i = 0; i < 2; i++)
	{
		float bound = z[i] < near ? near : z[i] >= far ? far * 0.999f : z[i];

		if (bound != z[i])
		{
			float t = (bound - z[1 - i]) / (z[i] - z[1 - i]);

			for (int k = 0; k < 3; k++)
				p[i][k] = p[1 - i][k] + (p[i][k] - p[1 - i][k]) * t;
			range[i] = range[1 - i] + (range[i] - range[1 - i]) * t;
			z[i] = bound;
		}
	}
	float per_z[2];

	if (!projectile_point(view, p[0], s[0], &z[0], &per_z[0]) || !projectile_point(view, p[1], s[1], &z[1], &per_z[1]))
		return 0;
	if ((s[0][0] < view->x0 && s[1][0] < view->x0) || (s[0][0] >= view->x1 && s[1][0] >= view->x1) ||
		(s[0][1] < view->y0 && s[1][1] < view->y0) || (s[0][1] >= view->y1 && s[1][1] >= view->y1))
		return 0;
	/* (CHUNKY and MEDIUM draw the view narrower: the line's ends in drawn
	pixels, so its bars are laid out, and kept at least a pixel wide, in
	the pixels drawn -- the RDP draws no rectangle under a pixel wide) */
	float xs = view->chunky ? view->chunky_scale : 1.f, right = view->x0 + (view->x1 - view->x0) * xs;

	if (view->chunky)
		for (int i = 0; i < 2; i++)
			s[i][0] = view->x0 + (s[i][0] - view->x0) * xs;
	float dx = s[1][0] - s[0][0], dy = s[1][1] - s[0][1], along = fabsf(dx), across = fabsf(dy);
	int level = along >= across;
	float fog[2] = { projectile_fog(z[0]), projectile_fog(z[1]) };
	float depth[2] = { projectile_depth(per_z[0]), projectile_depth(per_z[1]) };
	float size[2] = { n64_min_f(n64_max_f(width * view->pixels_per_unit * per_z[0], 1.f), 2.f),
		n64_min_f(n64_max_f(width * view->pixels_per_unit * per_z[1], 1.f), 2.f) };
	int count;

	if (!level)
	{
		float swap = along;

		along = across;
		across = swap;
	}
	/* (two parts on the screen: the fade, to where the alpha reaches b, and
	the solid rest; each part's bars at most a pixel off the line across it
	and at least a pixel long (the RDP draws no narrower rectangle), the
	fade's at least PROJECTILE_FADE_BARS for a whole fade, the solid part's
	one where it is level or upright) */
	float split = range[1] > range[0] ? (knee - range[0]) / (range[1] - range[0]) : 1.f, per_knee = 1.f / knee;
	float part[3] = { 0.f, split < 0.f ? 0.f : split > 1.f ? 1.f : split, 1.f };
	int counts[2], total;

	for (int k = 0; k < 2; k++)
	{
		float share = part[k + 1] - part[k];
		float a0 = range[0] + (range[1] - range[0]) * part[k], a1 = range[0] + (range[1] - range[0]) * part[k + 1];
		float fade = k ? 0.f : fabsf(alpha_b - alpha_a) * ((a1 < knee ? a1 : knee) - (a0 < knee ? a0 : knee)) * per_knee;

		/* (the fade's bars, rounded up: an integer ceiling, no libm call) */
		float need = fade * PROJECTILE_FADE_BARS - 0.001f;
		int needed = (int)need + ((float)(int)need < need);

		count = share > 0.f ? (int)(across * share) + 1 : 0;
		if (count && count < needed)
			count = needed;
		if (count > (int)(along * share))
			count = (int)(along * share);
		if (count > PROJECTILE_LINE_BARS)
			count = PROJECTILE_LINE_BARS;
		if (share > 0.f && count < 1)
			count = 1;
		counts[k] = count;
	}
	total = counts[0] + counts[1];
	/* (past the budget: the first bars, the line's oldest, left out) */
	int skip = total > most ? total - most : 0;

	*bars = total - skip;
	projectile_begin(mode);
	/* (part by part, each bar's values from the line's, with no division a
	bar; the line's two ends a half width longer, each on its own side,
	along its longer axis) */
	float span = range[1] - range[0], dalpha = alpha_b - alpha_a, dfog = fog[1] - fog[0];
	float dsize = size[1] - size[0], ddepth = depth[1] - depth[0];
	int n = 0, queued = 0;
	struct projectile_bar chunk[PROJECTILE_CHUNK];

	for (int k = 0; k < 2; k++)
	{
		float step = counts[k] ? (part[k + 1] - part[k]) / (float)counts[k] : 0.f;

		for (int m = 0; m < counts[k]; m++, n++)
		{
			float t0 = part[k] + step * (float)m;
			float t1 = part[k] + step * (float)(m + 1), t = (t0 + t1) * 0.5f;
			float along_line = (range[0] + span * t) * per_knee;
			float alpha = (alpha_a + dalpha * (along_line < 1.f ? along_line : 1.f)) * (fog[0] + dfog * t);
			float half = (size[0] + dsize * t) * 0.5f, half_x = half * xs;
			float x0, x1, y0, y1;

			if (n < skip || alpha < 1.f / 32.f)
				continue;
			/* (along the longer axis the bars meet end to end: none drawn
			over another, so a faded line keeps one alpha) */
			if (level)
			{
				float a = s[0][0] + dx * t0, b = s[0][0] + dx * t1, c = s[0][1] + dy * t;

				if (dx >= 0.f)
				{
					x0 = n == 0 ? a - half_x : a;
					x1 = n == total - 1 ? b + half_x : b;
				}
				else
				{
					x0 = n == total - 1 ? b - half_x : b;
					x1 = n == 0 ? a + half_x : a;
				}
				y0 = c - half;
				y1 = c + half;
			}
			else
			{
				float a = s[0][1] + dy * t0, b = s[0][1] + dy * t1, c = s[0][0] + dx * t;

				if (dy >= 0.f)
				{
					y0 = n == 0 ? a - half : a;
					y1 = n == total - 1 ? b + half : b;
				}
				else
				{
					y0 = n == total - 1 ? b - half : b;
					y1 = n == 0 ? a + half : a;
				}
				if (half_x < 0.5f)
					half_x = 0.5f;
				x0 = c - half_x;
				x1 = c + half_x;
			}
			/* (a bar off the view sets nothing) */
			if (x1 < view->x0 || x0 >= right || y1 < view->y0 || y0 >= view->y1)
				continue;
			chunk[queued].x0 = x0;
			chunk[queued].y0 = y0;
			chunk[queued].x1 = x1;
			chunk[queued].y1 = y1;
			chunk[queued].z = (uint16_t)((depth[0] + ddepth * t) * 0x7FFF);
			chunk[queued].a = (int16_t)(int)(alpha * 255.f);
			if (++queued == PROJECTILE_CHUNK)
			{
				projectile_send(chunk, queued, rgb);
				queued = 0;
			}
		}
	}
	projectile_send(chunk, queued, rgb);
	return 1;
}

/* the charged shots' trails in a view (*mode 4: this mode, once one is
drawn): triangles, hidden by what stands before them. The picture's texel is
how far the colour goes from green to nearly white, and how much of it is laid
on: a white core over a green edge (Halo adds it to the picture, the RDP's add
wraps around) */
static __attribute__((noinline)) void charged_begin(int *mode)
{
	surface_t picture = surface_make_linear((void *)n64_projectiles_charged_texels, FMT_IA8, 32, 8);

	rdpq_sync_pipe();
	rdpq_mode_begin();
	rdpq_set_mode_standard();
	rdpq_mode_combiner(RDPQ_COMBINER1((ENV, PRIM, TEX0, PRIM), (TEX0, 0, SHADE, 0)));
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_mode_zbuf(true, false);
	rdpq_mode_persp(true);
	rdpq_mode_filter(FILTER_BILINEAR);
	rdpq_mode_end();
	rdpq_tex_upload(TILE0, &picture, &(rdpq_texparms_t){ .s = { .repeats = REPEAT_INFINITE }, .t = { .repeats = 2, .mirror = true } });
	rdpq_set_prim_color(RGBA32(0x2E, 0xFF, 0x2E, 0xFF));
	rdpq_set_env_color(RGBA32(0xFF, 0xFF, 0xF0, 0xFF));
	*mode = 4;
}

/* a trail's point on the screen: its middle, half its width, its depth, its
strength, and the picture's place along it */
struct charged_point { float x, y, half, z, alpha, s; };

/* the point p (the view's frame and its age) of a piece that runs along d */
HOT static void charged_look(const struct n64_particle_view *view, const float p[4], const float d[4], float d2,
	struct charged_point *out)
{
	float per_z = 1.f / p[2], late = (p[3] - CHARGED_HEAD) * (1.f / 1.1f), width, alpha;
	float along = p[0] * d[0] + p[1] * d[1] + p[2] * d[2];

	if (late < 0.f)
	{
		width = 0.2f - 2.64f * late;
		alpha = 0.85f - 1.32f * late;
	}
	else
	{
		width = 0.2f - 0.15f * late;
		alpha = 0.85f * (1.f - late) * (1.f - late);
	}
	/* (seen across: the sine of its angle to the sight there) */
	alpha *= sqrtf(n64_max_f(1.f - along * along / (d2 * (p[0] * p[0] + p[1] * p[1] + p[2] * p[2])), 0.f));
	/* (nearer than 2.5 world units it goes, to nothing at 1: in its shooter's
	view it would lie over the weapon) */
	out->alpha = n64_max_f(alpha * projectile_fog(p[2]) * n64_min_f((p[2] - 1.f) * (1.f / 1.5f), 1.f), 0.f);
	out->x = view->center_x + p[0] * view->pixels_per_unit * view->x_scale * per_z;
	out->y = view->center_y - p[1] * view->pixels_per_unit * per_z;
	out->half = n64_max_f(width * 0.5f * view->pixels_per_unit * per_z, 0.8f);
	out->z = projectile_depth(per_z);
	/* (a picture each 0.1 s) */
	out->s = (p[3] * 10.f + charged_clock) * 32.f;
}

/* points as one strip of triangles. As rdpq_triangle sends them; but each
triangle shares two corners with the one before it, and the RSP keeps the last
three it was given (32 bytes each): only the third is sent */
HOT static void charged_strip(const struct n64_particle_view *view, const struct charged_point *points, int count,
	int *mode)
{
	float seen = 0.f;
	int n = 0;

	for (int k = 0; k < count; k++)
		seen = n64_max_f(seen, points[k].alpha);
	if (count < 2 || seen < 1.f / 32.f)
		return;
	if (*mode != 4)
		charged_begin(mode);
	for (int k = 0; k < count; k++)
	{
		const struct charged_point *p = &points[k], *a = k ? p - 1 : p, *b = k + 1 < count ? p + 1 : p;
		float nx = a->y - b->y, ny = b->x - a->x, far = sqrtf(nx * nx + ny * ny), half = far > 0.01f ? p->half / far : 0.f;
		/* (a thin one: the picture's middle rows alone, its line) */
		float rows = p->half >= 5.f ? 8.f : n64_max_f(p->half * 1.6f, 2.56f);
		/* (the texture's weight there: not one over the distance, but how
		many pixels a row of the picture has. Where the ribbon narrows its
		two triangles would else each stretch the rows their own way, and
		its white line would leave the middle) */
		float weight = p->half * (1.f / 16.f) / rows;

		for (int side = 0; side < 2; side++, n++, half = -half, rows = -rows)
		{
			float x = p->x - nx * half;
			int y = (int)((p->y - ny * half) * 4.f);

			if (view->chunky)
				x = view->x0 + (x - view->x0) * view->chunky_scale;
			rspq_write(RDPQ_OVL_ID, RDPQ_CMD_TRIANGLE_DATA, n % 3 * 32, (uint32_t)(int)(x * 4.f) << 16 | (y & 0xFFFF),
				(uint32_t)(int)(p->z * 0x7FFF) << 16, 0xFFFFFF00 | (uint32_t)(int)(p->alpha * 255.f),
				(uint32_t)(int)(p->s * 32.f) << 16 | (uint32_t)(int)((8.f - rows) * 32.f), (int)(65536.f / weight),
				(int)(weight * 65536.f));
			/* (44 words of the RDP: edges, shade, texture, depth) */
			if (n > 1)
				rdpq_write(22, RDPQ_OVL_ID, RDPQ_CMD_TRIANGLE, 0xC000 | RDPQ_CMD_TRI_SHADE_TEX_ZBUF << 8 | TILE0);
		}
	}
}

HOT static void charged_draw(const struct n64_particle_view *view, int *mode)
{
	/* (the ages where a ribbon's pieces meet) */
	static const float ages[4] = { 0.f, CHARGED_HEAD, 0.5f, CHARGED_LIFE };
	/* (what the view sees of a unit's distance, to all four sides, and 64
	pixels more: half the widest ribbon) */
	float py = 1.f / view->pixels_per_unit, px = py / view->x_scale;
	float sides[4] = { (view->x1 - view->center_x + 64.f) * px, (view->center_x - view->x0 + 64.f) * px,
		(view->center_y - view->y0 + 64.f) * py, (view->y1 - view->center_y + 64.f) * py };
	float near = n64_max_f(view->z_near * 1.05f, 1.f);

	for (int i = 0; i < CHARGED_TRAILS; i++)
	{
		struct charged_point points[4];
		float ends[2][4];
		int count = 0;

		if (!charged[i].count)
			continue;
		charged_place(view, &charged[i], 0.f, ends[1]);
		for (int k = 1; k < 4; k++)
		{
			float d[4], d2 = 0.f, from = 0.f, to = 1.f;
			/* (its two ends take turns: the last piece's end is its start) */
			const float *a = ends[k & 1];
			float *b = ends[~k & 1];

			charged_place(view, &charged[i], ages[k], b);
			for (int c = 0; c < 4; c++)
				d[c] = b[c] - a[c];
			for (int c = 0; c < 3; c++)
				d2 += d[c] * d[c];
			if (d2 < 1e-6f)
				from = 1.f;
			/* the part of the piece that the view may see */
			for (int s = 0; s < 5 && from < to; s++)
			{
				float at = s == 4 ? a[2] - near : a[2] * sides[s] - (s & 1 ? -a[s >> 1] : a[s >> 1]);
				float by = s == 4 ? d[2] : d[2] * sides[s] - (s & 1 ? -d[s >> 1] : d[s >> 1]);

				if (at < 0.f && at + by <= 0.f)
					from = 1.f, to = 0.f;
				else if (at < 0.f)
					from = n64_max_f(from, -at / by);
				else if (at + by < 0.f)
					to = n64_min_f(to, -at / by);
			}
			if (from >= to)
			{
				charged_strip(view, points, count, mode);
				count = 0;
				continue;
			}
			for (int e = count && from == 0.f; e < 2; e++)
			{
				float p[4];

				if (!e)
				{
					charged_strip(view, points, count, mode);
					count = 0;
				}
				for (int c = 0; c < 4; c++)
					p[c] = a[c] + d[c] * (e ? to : from);
				charged_look(view, p, d, d2, &points[count++]);
			}
		}
		charged_strip(view, points, count, mode);
	}
	if (*mode == 4)
	{
		/* (rdpq was not told that the strips use the mode, the tile and the
		texture memory) */
		rdpq_sync_pipe();
		rdpq_sync_tile();
		rdpq_sync_load();
		rdpq_set_env_color(RGBA32(255, 255, 255, 255));
		projectile_prim_set = 0;
	}
}

/* a glow: Halo's light volume (mgs2), sprites along the volume's length behind
the projectile, small at its tail, at its far radius at the head, added to
the picture: a soft streak with a bright head. Here a row of soft round
glows from the length behind the head to the head (up to three: three where
the streak is at least 4 pixels long on the screen, else the head alone),
each 2.8 times its radius at its distance across (the soft texture's visible
middle is about two radii), at least 6 pixels (3 for a faint one), the
tail's 0.6 of the head's, the alpha from 0.35 at the tail to whole at the
head, and a light middle where it is bright: white for a projectile with a
light (the bolts, the charged shot, the fuel rod: bright in Halo, where the
sprites add up), pale pink for a needle (its model only a glow: Halo adds
the model and the volume's 20 sprites to the picture, a round bright pink
glow with a whiter middle). Opacity: a see-through volume's far alpha (0.35:
plasma bolts, needles, rockets) at most 9 pixels across, so a bolt at the
player's own crosshair does not hide the target, its alpha raised to 0.9
where it is bright, kept for a rocket's (faint in Halo); a solid volume
(alpha 1: the charged shot, the fuel rod) whole, at least 100 pixels a
world unit of its radius (Halo's lens flares and wide contrails make them
read big), at most 22 pixels. In its shooter's own view a solid
glow (the fuel rod's) is drawn as a see-through one while it would pass 9
pixels, and past that solid at its own
size, without the floor: it never hides the target at the crosshair, and
only its opacity changes where it turns solid. The charged shot's is solid at its
own size in its shooter's view too, as in Halo: else it looks like a bolt; round
it Halo's lens flare (radius 0.5 world units, brightness 0.5), so faint
that the target shows through it */
#define PROJECTILE_GLOW_ACROSS 2.8f
#define PROJECTILE_GLOW_SEE 9.f
#define PROJECTILE_GLOW_SOLID 22.f
#define CHARGED_FLARE 0.5f
#define CHARGED_FLARE_MOST 30.f

HOT static void glow(const struct n64_particle_view *view, struct projectile_segment const *segment,
	const struct projectile_glow *g)
{
	uint32_t parts = segment->color >> 24, rgb = segment->color & 0xFFFFFF;
	/* (bright: a light attached, or a model that is only a glow, a
	needle's) */
	int shot = segment->charged, lit = parts >> 7, bright = lit | shot | ((parts >> 5) & 1);

	/* (a stuck needle's glow left out of the first-person view of the player
	it is stuck in, as its model is) */
	if ((parts & 0x40) && (segment->key >> 13) == view->local_player + 1 &&
		!memcmp(segment->start, segment->end, sizeof(segment->end)))
		return;
	float radius = segment->radius * (1.f / 256.f), full = radius * PROJECTILE_GLOW_ACROSS * g->scale;
	int own = (segment->key >> 13) == view->local_player + 1;
	int solid = shot || (segment->opacity == 15 && !(full > PROJECTILE_GLOW_SEE && own));
	/* (a solid volume at least 100 pixels a world unit of its radius: Halo
	draws the charged shot's and the fuel rod's lens flares, of radius 0.5
	and 1 world unit, and a wide contrail, so they read big at a distance too) */
	/* (at least 8 pixels for the charged shot, so that it stays the larger
	one far away too, 6 for a bright one, 3 for a faint one: a bolt across
	the view at 20 world units is a 2-3 pixel streak in Halo, bright where
	its 20 sprites add up, with a long contrail, and a needle at 20 to 30 a
	round glow of 4 to 6 pixels; the soft texture shows about two thirds of
	its size, so a far or incoming bolt or needle still reads) */
	float size = n64_min_f(n64_max_f(solid && !own ? n64_max_f(full, radius * 100.f) : full, shot ? 8.f : bright ? 6.f : 3.f),
		solid ? PROJECTILE_GLOW_SOLID : PROJECTILE_GLOW_SEE);
	float alpha = g->alpha * (solid ? 1.f : segment->opacity == 15 ? 0.9f :
		n64_min_f(segment->opacity * (bright ? 0.9f / 7.f : 1.f / 20.f), 1.f));

	/* (Halo adds a light volume to the picture, so it only brightens what
	is behind it; the RDP's add wraps around, so here an alpha blend toward
	the colour lifted toward white, which brightens the desert, the grass
	and the dark alike, and at most tints the sky: halfway for a faint
	glow, a quarter for a bright one, which keeps its hue against a pale
	sky, as bright as the sky there) */
	/* (each channel c: a quarter lift 3c/4 + 64 as c/2 + c/4 + 64, at most
	127 + 63 + 64 = 254, and a half lift c/2 + 128, at most 255: neither
	carries into the next channel) */
	uint32_t lifted = bright ? ((rgb >> 1) & 0x7F7F7F) + ((rgb >> 2) & 0x3F3F3F) + 0x404040 :
		((rgb >> 1) & 0x7F7F7F) + 0x808080;

	if (shot)
		projectile_square(view, g->head[0], g->head[1], n64_min_f(n64_max_f(CHARGED_FLARE * g->scale, PROJECTILE_GLOW_SEE),
			CHARGED_FLARE_MOST), lifted, g->alpha * 0.25f);
	row(view, segment, g->head, ((parts >> 2) & 7) * (1.f / 8.f), 24.f, 3, size, lifted, alpha);
	/* (a light middle where it is bright: white where it has a light --
	Halo's sprites add up to white at the head, and white is brighter than
	any background, so a far bolt still reads over the sky, where its lifted
	colour is close to the sky's -- and a needle's pink lifted halfway again,
	whiter and still pink, as Halo's added sprites and model; else a small
	light one over the model) */
	if (bright)
		projectile_square(view, g->head[0], g->head[1], n64_max_f(size * (shot ? 0.36f : 0.2f), 1.f),
			lit ? 0xFFFFFF : ((lifted >> 1) & 0x7F7F7F) + 0x808080, g->alpha);
	else
		projectile_square(view, g->head[0], g->head[1], n64_max_f(size * 0.25f, 1.25f), lifted, g->alpha * 0.6f);
}

/* a view's segments, newest first, at most the view's share of the
setting's limit (a trail counts as one); none past the fog */
HOT static void draw(const struct n64_particle_view *view, int views, int *mode)
{
	int limit = (n64_projectiles_map_mode >= 2 ? 32 : 16) / views, drawn = 0;
	int budget = PROJECTILE_BAR_BUDGET / views, glow_count = 0;
	/* the view's glows, drawn after its trails (one mode change a view) */
	struct projectile_glow glows[PROJECTILE_SEGMENTS + PROJECTILE_MODEL_GLOWS];
	int others = 0;

	/* (the glows standing for models counted anew: the frame's objects are
	gathered before its views are drawn, also while the game is paused and
	the update does not run) */
	model_glows = 0;
	/* the segments drawn as a trail's older moves, by slot */
	uint64_t used = 0;
	/* (1 / a life of 1 to 4 frames) */
	static const float per_life[PROJECTILE_LIFE_MOST + 1] = { 0.f, 1.f, 0.5f, 1.f / 3.f, 0.25f };

	/* (this view's constants; the RDP's colour set again at the first bar,
	whatever the program's dots set) */
	projectile_view.depth_a = (view->z_far + view->z_near) / (view->z_far - view->z_near) * 0.5f + 0.5f - view->depth_pull;
	projectile_view.depth_b = view->z_far * view->z_near / (view->z_far - view->z_near) / 0.995f;
	projectile_view.fog_start = view->fog_start;
	projectile_view.fog_per = view->fog_end > view->fog_start ? 1.f / (view->fog_end - view->fog_start) : 0.f;
	projectile_prim_set = 0;
	projectile_z = ~0UL;
	for (int k = 1; k <= PROJECTILE_SEGMENTS; k++)
	{
		int at = (block.next + PROJECTILE_SEGMENTS - k) % PROJECTILE_SEGMENTS, shown = 0;
		struct projectile_segment const *segment = &block.segments[at];
		uint32_t parts = segment->color >> 24;
		int frames = segment->frames;

		/* (past the view's limit only a glow that nothing else stands for: a
		needle's, whose model is left out while its glow is drawn, and the
		charged shot's, which has none) */
		if (drawn >= limit && !(parts & 0x40) && !segment->charged)
			continue;

		/* (a glow alone is drawn in the frame after its tick) */
		int life = !(parts & 1) ? 1 : (parts & 2) ? bolt_life : PROJECTILE_TRACER_FRAMES;

		/* (the ring's order: every one after it older still) */
		if (frames > PROJECTILE_LIFE_MOST)
			break;
		if (frames < 1 || frames > life || ((used >> at) & 1))
			continue;
		/* the trail: a round's moves of its last life frames (a tracer's 1,
		a HEAVY bolt's 4), one line (a round flies straight) from the start of
		its oldest kept move to its head. A tracer's one frame: solid over
		its newer half, fading to nothing over its older half, as Halo's
		contrail. Kept moves fade with age (whole at the head, nothing life
		frames behind it): a round's older moves are the segments with its
		key, each a frame older, that end where the newer one starts (an
		object's index is used again). 1-2 pixels wide (Halo's tracer
		contrail is 0.05 world units wide); a tracer in the contrail's
		colour, a lit bolt's white, as Halo's plasma contrails, an unlit
		one's (a needle's, a rocket's) in its own colour (the contrail tags
		are not on the cartridge) */
		if (parts & 1)
		{
			struct projectile_segment const *tail = segment;

			for (int j = k + 1; life > 1 && j <= PROJECTILE_SEGMENTS; j++)
			{
				int older_at = (block.next + PROJECTILE_SEGMENTS - j) % PROJECTILE_SEGMENTS;
				struct projectile_segment const *older = &block.segments[older_at];
				float gap = 0.f;

				/* (the ring's order: none after it a frame older than the tail) */
				if (older->frames > tail->frames + 1 || older->frames > life)
					break;
				if (older->key != segment->key || older->frames != tail->frames + 1 ||
					!((older->color >> 24) & 1))
					continue;
				for (int c = 0; c < 3; c++)
					gap += (older->end[c] - tail->start[c]) * (older->end[c] - tail->start[c]);
				if (gap > 0.01f)
					continue;
				tail = older;
				used |= 1ULL << older_at;
			}
			/* (the view's bar budget: a tracer keeps its newest bars, a
			bolt's trail none past it; a bolt's trail of one frame, at a low
			frame rate, still fades from its tail to its head, not a
			tracer's two halves) */
			int tracer = !(parts & 2), bars = budget > 0 ? budget : tracer ? PROJECTILE_HEAD_BARS : 0;

			if (bars > 0 && tracer && life == 1)
				shown = trail(view, segment->start, segment->end, 0.f, 1.f, 0.5f, 0.05f,
					(parts & 0x82) == 0x82 ? 0xFFFFFF : segment->color & 0xFFFFFF, mode, &bars);
			else if (bars > 0)
				shown = trail(view, tail->start, segment->end, 1.f - (float)tail->frames * per_life[life],
					1.f - (float)(frames - 1) * per_life[life], 1.f, 0.05f,
					(parts & 0x82) == 0x82 ? 0xFFFFFF : segment->color & 0xFFFFFF, mode, &bars);
			else
				bars = 0;
			budget -= bars;
		}
		/* the glow, in the frame after its tick: found here, drawn after
		the view's trails (glow) */
		if ((parts & 2) && frames == 1 && ((parts & 0x40) || segment->charged || others < 32) &&
			projectile_place(view, segment->end, &glows[glow_count]))
		{
			glows[glow_count++].at = (uint8_t)at;
			others += !(parts & 0x40) && !segment->charged;
			shown = 1;
		}
		drawn += shown && !(parts & 0x40) && !segment->charged;
	}
	/* (the frame's still glows, each standing for a model: at 64 + its place) */
	for (int s = 0; s < still_count; s++)
		if (projectile_place(view, stills[s].at, &glows[glow_count]))
			glows[glow_count++].at = (uint8_t)(PROJECTILE_SEGMENTS + s);
	charged_draw(view, mode);
	/* (FULL's long trails, the FULL part's: its mode, then this module's
	colour set again) */
	if (n64_projectiles_full_entry)
	{
		n64_projectiles_full_entry->draw(view, views, mode);
		projectile_prim_set = 0;
	}
	if (glow_count)
		projectile_glow_begin(mode);
	for (int g = 0; g < glow_count; g++)
	{
		int at = glows[g].at;

		projectile_set_depth(glows[g].z);
		if (at < PROJECTILE_SEGMENTS)
			glow(view, &block.segments[at], &glows[g]);
		else
		{
			/* (a still glow as a segment of one frame, its start its end) */
			struct projectile_segment still;

			at -= PROJECTILE_SEGMENTS;
			memcpy(still.start, stills[at].at, sizeof(still.start));
			memcpy(still.end, stills[at].at, sizeof(still.end));
			still.color = stills[at].color;
			still.key = stills[at].key;
			still.radius = stills[at].radius;
			still.opacity = stills[at].opacity;
			still.charged = 0;
			still.frames = 1;
			glow(view, &still, &glows[g]);
		}
	}
	if (++still_views >= views)
	{
		still_views = 0;
		still_count = 0;
	}
}

const struct n64_projectiles_entries n64_projectiles_entries =
{
	n64_projectiles_hides_model,
	begin,
	n64_projectiles_moved,
	update,
	draw,
};
