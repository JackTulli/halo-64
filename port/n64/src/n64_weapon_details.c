/*
N64_WEAPON_DETAILS.C

The displays that Halo draws on some weapons apart from their models: a module,
rom:/weapons.dso (tools/n64_build.py), loaded by the program where the heap has
the room (n64_weapon_details_stub.c); it reads what a view shows.

The displays of the assault rifle (its rounds and compass) and the sniper
rifle (a moving trace and a dial): in Halo parts of the model whose shaders
pick a bitmap's frame from the weapon's function values, or mix several maps
that move with the time. The converter leaves them out of the model and
writes them apart (tools/n64/displays.py: fx/<map>.dsp, the layout there):
the places on the weapon, the pictures and what each part shows. Drawn after
the weapon, tested against its depth, its few quads projected here as the
particles are. Of a display one set of pictures is read, at 480 lines the
large ones. Where a digit has only a few pixels (two views and more at 240
lines), digits made for that size are set upright on whole pixels, so that
each frame shows the same strokes: filtered, they lost one here and there as
the weapon moved. While the weapon turns (a reload, a melee attack, a grenade,
a change of weapon: its animation's state) they lie on it there too.

The gauges of the plasma rifle (its heat), the plasma pistol (its charge) and the
Xbox maps' flamethrower (heat, firing, fuel): in Halo a part whose shader lights
what of its map is under one of the weapon's function values. Here a mesh, drawn
as the model's own under its node's matrix, with one picture of 16 colours and,
for each of 32 values, a palette with those that are lit: a gauge costs the same
at every value, one pass over its pixels. The PC maps' flamethrower has a bar of
heat, made so too, and three digits of its fuel, whose ten values are palettes
as well; small, they stand upright as the rifle's do.
*/

#include <libdragon.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include <t3d/t3d.h>

#include "n64.h"
#include "n64_weapon_details_module.h"

extern float periodic_function_evaluate(short function_type, float time);

/* (the module is compiled for size, -Os, as the others: its per-draw work for
speed) */
#define HOT __attribute__((optimize("O2")))

/* a point on the screen: its place (pixels), depth (0 to 1) and one over its
distance; and as the RSP takes it, but for its place in the texture */
struct corner { float x, y, z, inverse; };
struct vertex { uint32_t xy, z, w, inverse; };

static HOT void pack(const struct corner *corner, struct vertex *out)
{
	/* (quarters of a pixel, down) */
	float x4 = corner->x * 4.f, y4 = corner->y * 4.f;
	int x = (int)x4, y = (int)y4;

	x -= x > x4;
	y -= y > y4;
	out->xy = (uint32_t)x << 16 | (y & 0xFFFF);
	out->z = (uint32_t)(int)(corner->z * 0x7FFF) << 16;
	out->w = (int)(65536.f / corner->inverse);
	out->inverse = (int)(corner->inverse * 65536.f);
}

/* a place in a texture, in 32nds of a texel */
#define TEXEL(s, t) ((uint32_t)(int)(s) << 16 | ((int)(t) & 0xFFFF))

/* vertices as a fan of triangles around the first, texels: their places in the
tile's picture. As rdpq_triangle sends them; but each triangle shares two
vertices with the one before it, and the RSP keeps the last three it was given
(their slots 0 to 2, 32 bytes each): only the third is sent. rdpq is not told
that the tile is in use: done() */
static HOT void triangles(const struct vertex *vertices, const uint32_t *texels, int count, int tile)
{
	for (int k = 0; k < count; k++)
	{
		const struct vertex *v = &vertices[k];
		int slot = !k ? 0 : k & 1 ? 32 : 64;

		rspq_write(RDPQ_OVL_ID, RDPQ_CMD_TRIANGLE_DATA, slot, v->xy, v->z, 0, texels[k], v->w,
			v->inverse);
		/* (28 words of the RDP: its edges, texture and depth) */
		if (k > 1)
			rdpq_write(14, RDPQ_OVL_ID, RDPQ_CMD_TRIANGLE, 0xC000 | RDPQ_CMD_TRI_TEX_ZBUF << 8 | tile);
	}
}

/* after the last triangles: what comes may change the mode, the tiles and the
texture memory */
static void done(void)
{
	rdpq_sync_pipe();
	rdpq_sync_tile();
	rdpq_sync_load();
}

/* from a node's space to the view's: right and down (in pixels at a distance
of 1) and ahead of the eye; and the view's middle and depths */
struct lens { float to[3][4], x, y, near, depth, scale; };

/* eye: the view's, or as far from it as the node is drawn from its place;
node: a matrix as Halo has it (its scale, three axes, its place) */
static HOT void lens_make(const struct n64_particle_view *view, const float *eye, const float *node, struct lens *lens)
{
	float across = view->pixels_per_unit * view->x_scale, range = 1.f / (view->z_far - view->z_near);
	const float *axes[3] = {view->right, view->up, view->forward};
	float scales[3] = {across, -view->pixels_per_unit, 1.f};

	lens->x = view->center_x;
	lens->y = view->center_y;
	if (view->chunky)
	{
		scales[0] *= view->chunky_scale;
		lens->x = view->x0 + (lens->x - view->x0) * view->chunky_scale;
	}
	for (int a = 0; a < 3; a++)
	{
		const float *axis = axes[a], *row = node + 1;
		float *to = lens->to[a], scale = scales[a] * node[0];

		for (int i = 0; i < 3; i++, row += 3)
			to[i] = scale * (axis[0] * row[0] + axis[1] * row[1] + axis[2] * row[2]);
		to[3] = scales[a] * (axis[0] * (row[0] - eye[0]) + axis[1] * (row[1] - eye[1]) + axis[2] * (row[2] - eye[2]));
	}
	lens->near = view->z_near * 1.05f;
	lens->depth = view->z_far * range;
	lens->scale = view->z_near * view->z_far * range;
}

/* a point's place on the view's screen and its depth, as if it were that much
nearer (world units); 0: not in front of the near plane */
static HOT int project(const struct lens *lens, const float *point, float nearer, struct corner *out)
{
	const float (*to)[4] = lens->to;
	float ahead = to[2][0] * point[0] + to[2][1] * point[1] + to[2][2] * point[2] + to[2][3], inverse, z;

	if (ahead < lens->near)
		return 0;
	out->inverse = inverse = 1.f / ahead;
	out->x = lens->x + (to[0][0] * point[0] + to[0][1] * point[1] + to[0][2] * point[2] + to[0][3]) * inverse;
	out->y = lens->y + (to[1][0] * point[0] + to[1][1] * point[1] + to[1][2] * point[2] + to[1][3]) * inverse;
	/* (tiny3d's depth, as the particles have it) */
	z = lens->depth - lens->scale / (ahead - nearer);
	out->z = z < 0.f ? 0.f : z > 1.f ? 1.f : z;
	return 1;
}

/* a point in the lens as a vertex; 0: not in front of the near plane */
static HOT int vertex(const struct lens *lens, const float *point, float nearer, struct vertex *out)
{
	struct corner corner;

	if (!project(lens, point, nearer, &corner))
		return 0;
	pack(&corner, out);
	return 1;
}

/* a function value of the weapon, 0 to 1: Halo's numeric shaders count to their
limit and no farther, and a map's own weapon may have more (or no number) */
static float weapon_value(int function)
{
	float value = n64_weapon_display.functions[function];

	return value > 0.f ? value < 1.f ? value : 1.f : 0.f;
}

/* the lens of one of the weapon's nodes (n64_weapon_display) */
static void lens_node(const struct n64_particle_view *view, int node, struct lens *lens)
{
	float eye[3];

	for (int k = 0; k < 3; k++)
		eye[k] = view->eye[k] - n64_weapon_display.moved[k];
	lens_make(view, eye, n64_weapon_display.node_matrices + n64_weapon_display.node_remap[node] * 13, lens);
}

/* the file (big endian, as the N64): its header, and a map's displays */
/* (4: the data in files that the maps share, rom:/fx/dsp-<at>.bin, a CRC-32;
3: in the map's own, at a place in it) */
#define FILE_VERSION 4
struct display_file
{
	char magic[4];
	uint16_t version, count;
	uint32_t pad[2];
	struct display_entry
	{
		uint16_t model;
		uint8_t kind, pad;
		/* the small and the large pictures' data: its file or its place */
		uint32_t at[2], size[2];
	} entries[5];
};
enum { RIFLE, SNIPER, GAUGE };
#define DISPLAYS ((int)(sizeof(((struct display_file *)0)->entries) / sizeof(struct display_entry)))
/* (more than any display's data has) */
#define DATA_MOST (16 * 1024)

/* a display's data: what is below, then its pictures in one column 8 bytes
wide */
struct rifle
{
	/* the colours (none, full) of each form: on the weapon, 4x6 digits, 3x5
	digits */
	uint32_t colors[3][2];
	/* the tens, the ones, the needle, the cross and round: their nodes and
	corners */
	uint8_t node[4];
	/* the two upright forms: the parts' places from the middle of the digits */
	int8_t places[2][4][2];
	/* a form's pictures: ten digits, eight needles, the cross and round */
	struct cell
	{
		/* texels across, rows down in twos */
		uint8_t s, t;
		/* (under 0: mirrored) */
		int8_t width, height;
	} cells[3][19];
	float corners[4][4][3];
};
#define TRACE 6
#define DIAL 4
struct sniper
{
	/* the trace's band, the trace, the ring, the spot: their tiles */
	struct tile { uint16_t at; uint8_t pitch, mask, width, height, pad[2]; } tiles[4];
	/* the places across of the band and the trace twice; the angles of the
	dial's four layers */
	struct { uint32_t function; float period, phase, scale, base; } motions[7];
	/* the trace (a strip of two mirrored halves, its corners a fan), the
	dial: their nodes, their corners, those' places in the pictures from the
	middle */
	uint8_t node[2], pad[2];
	float corners[TRACE + DIAL][3], uv[TRACE + DIAL][2];
};
#define GAUGE_STEPS 32
struct gauge
{
	/* the weapon's functions that its parts show: the meters', then the
	digits' (the ones, the tens, the hundreds); the node of its mesh */
	uint8_t functions[4], parts, digits, node;
	/* the digits' are the last triangles, two each */
	uint8_t points, triangles;
	/* the picture: CI4 of one part, CI8 of more */
	uint8_t width, height;
	/* in it, the digit farthest to the left (the others beside it) */
	uint8_t cell_s, cell_t, cell_width, cell_height, cell_pitch;
	/* where the triangles' points, the picture and the palettes are: a
	meter's of 16 colours for each step of its value, then the digits' ten of
	32; what the digits count to */
	uint16_t indices, picture, palettes, limit;
	/* the digits' height at a distance of 1 with the weapon at rest, their
	middle */
	float high, middle[3];
	/* tiny3d's steps nearer than the weapon */
	uint8_t nearer, pad[7];
	T3DVertPacked pairs[];
};
typedef char verify_display_data[sizeof(struct display_file) == 116 && sizeof(struct rifle) == 464 &&
	sizeof(struct sniper) == 376 && sizeof(struct gauge) == 48 ? 1 : -1];

static struct display_file file;
static struct shown
{
	/* its data (with the large pictures, or the small ones), its end; where
	either goes, at the heap's end until the module goes (n64_heap_end_take) */
	void *data, *place;
	const char *end;
	int large;
} displays[DISPLAYS];

/* the map's file read at a place, or a display's own, shared; 0: not as wanted */
static int file_read(void *to, uint32_t at, uint32_t size, int shared)
{
	char path[48];
	FILE *in;
	int whole;

	if (shared)
	{
		snprintf(path, sizeof(path), "rom:/fx/dsp-%08lx.bin", (unsigned long)at);
		at = 0;
	}
	else
		snprintf(path, sizeof(path), "rom:/fx/%s.dsp", n64_loaded_map_name());
	if (!(in = fopen(path, "rb")))
		return 0;
	whole = !fseek(in, at, SEEK_SET) && fread(to, 1, size, in) == size;
	fclose(in);
	return whole;
}

/* the row of the pictures from which a second tile shows them (no picture is
higher than 64 rows, no sheet than 448) */
#define SECOND_ROW 192

/* ---------- the set-ups */

/* the ways the RDP draws. The colour is the picture's own from PRIM (none) to ENV
(full), its opacity the picture's, less ENV's, times PRIM's; the sniper's is
PRIM; a gauge's edges are in its colours (no pixel is read back for it), but a
camouflaged weapon's is blended */
enum { ON_WEAPON, TRACE_AND_DIAL, TRACE_SQUARED, PALETTES, PALETTES_FADED };
#define MODE_ANY (SOM_CYCLE_1 | SOM_TF0_RGB | SOM_TF1_RGB | SOM_COVERAGE_DEST_ZAP | SOM_Z_COMPARE)
#define MODE_EVEN (SOM_RGBDITHER_NONE | SOM_ALPHADITHER_NONE)
#define MODE_FILTERED (SOM_SAMPLE_BILINEAR | SOM_TEXTURE_PERSP)
#define MODE_BLENDED (RDPQ_BLENDER_MULTIPLY | SOM_BLENDING | SOM_ZMODE_TRANSPARENT)
static const struct { uint64_t combiner, modes; } ways[] =
{
	[ON_WEAPON] = {RDPQ_COMBINER1((ENV, PRIM, TEX0, PRIM), (TEX0, ENV, PRIM, 0)), MODE_ANY | MODE_EVEN | MODE_FILTERED | MODE_BLENDED},
	[TRACE_AND_DIAL] = {RDPQ_COMBINER1((0, 0, 0, PRIM), (TEX0, 0, PRIM, 0)), MODE_ANY | MODE_EVEN | MODE_FILTERED | MODE_BLENDED},
	[TRACE_SQUARED] = {RDPQ_COMBINER1((0, 0, 0, PRIM), (TEX0, 0, TEX0, 0)), MODE_ANY | MODE_EVEN | MODE_FILTERED | MODE_BLENDED},
	[PALETTES] = {RDPQ_COMBINER1((0, 0, 0, TEX0), (0, 0, 0, TEX0)), MODE_ANY | MODE_EVEN | MODE_FILTERED | SOM_TLUT_RGBA16 | SOM_ALPHACOMPARE_THRESHOLD},
	[PALETTES_FADED] = {RDPQ_COMBINER1((0, 0, 0, TEX0), (TEX0, 0, PRIM, 0)), MODE_ANY | MODE_EVEN | MODE_FILTERED | SOM_TLUT_RGBA16 | MODE_BLENDED},
};

/* upright: rectangles at PRIM's depth, not filtered. The whole words: with
rdpq_mode_*, setting by setting, a display took 0.03 ms more, in each view.
libdragon does not know this mode as one of its own, so none of those may change
it: what is drawn next begins with rdpq_set_mode_standard */
static void way(int what, int upright)
{
	rdpq_set_combiner_raw(ways[what].combiner);
	rdpq_set_other_modes_raw(upright ? (ways[what].modes & ~MODE_FILTERED) | SOM_ZSOURCE_PRIM : ways[what].modes);
}

/* what is the same each time a display is drawn: its mode, its pictures in the
RDP's texture memory, their tiles */
static void set_up(int what, int upright, const surface_t *pictures, const struct tile *tiles)
{
	rdpq_sync_pipe();
	way(what, upright);
	if (what == PALETTES)
		rdpq_set_blend_color(RGBA32(0, 0, 0, 128));
	/* (their rows are whole words of the texture memory: all in one piece, as
	rdpq_tex_upload finds out first) */
	rdpq_set_texture_image_raw(0, PhysicalAddr(pictures->buffer), FMT_RGBA16, pictures->stride / 2, pictures->height);
	rdpq_set_tile(TILE7, FMT_RGBA16, 0, 0, NULL);
	rdpq_load_block(TILE7, 0, 0, pictures->stride * pictures->height / 2, pictures->stride);
	rdpq_set_tile(TILE0, surface_get_format(pictures), 0, pictures->stride, NULL);
	rdpq_set_tile_size(TILE0, 0, 0, pictures->width, pictures->height);
	if (what == TRACE_AND_DIAL)
	{
		for (int i = 0; i < 4; i++)
		{
			rdpq_set_tile(i, FMT_I4, tiles[i].at, tiles[i].pitch, &(rdpq_tileparms_t){.s.mask = tiles[i].mask});
			rdpq_set_tile_size(i, 0, 0, tiles[i].width, tiles[i].height);
		}
	}
	/* (a tile shows 256 rows of the texture memory, T's low 8 bits: a second
	one for the large pictures' last) */
	else if (what == ON_WEAPON && !upright && pictures->height > 256)
	{
		rdpq_set_tile(TILE1, FMT_I4, SECOND_ROW * 8, 8, NULL);
		rdpq_set_tile_size(TILE1, 0, 0, 16, 256);
	}
}

/* a display's: its pictures lie in one column after its data (to 8 bytes) */
static void display_set_up(const struct shown *shown, int what, int upright, const void *pictures, const struct tile *tiles)
{
	surface_t column = surface_make_linear((void *)pictures, FMT_I4, 16, (shown->end - (const char *)pictures) / 8);

	set_up(what, upright, &column, tiles);
}

/* ---------- the displays */

/* the upright form, from whole pixels to whole pixels: rectangles at one
depth, that of the display's nearest corner. wide: the pixels across of one of
the pictures' */
static void rifle_upright(const struct n64_particle_view *view, struct shown *shown, int form, int wide, int high, const int cells[4])
{
	const struct rifle *rifle = shown->data;
	struct corner ends[4];
	struct lens lens;
	float depth = 1.f;
	int x, y;

	/* (the tens' first corner, the ones' last, the needle's first and the
	cross's last: the display's ends) */
	for (int i = 0; i < 4; i++)
	{
		if (!i || rifle->node[i] != rifle->node[i - 1])
			lens_node(view, rifle->node[i], &lens);
		if (!project(&lens, rifle->corners[i][i & 1 ? 2 : 0], 0.005f, &ends[i]))
			return;
		if (ends[i].z < depth)
			depth = ends[i].z;
	}
	/* the middle of the two digits: the column of pixels between them */
	x = (int)floorf((ends[0].x + ends[1].x - wide + 1.f) * 0.5f);
	y = (int)floorf((ends[0].y + ends[1].y + 1.f) * 0.5f);
	display_set_up(shown, ON_WEAPON, 1, rifle + 1, NULL);
	rdpq_set_prim_depth_raw((int)(depth * 0x7FFF), 0);
	rdpq_set_prim_color(color_from_packed32(rifle->colors[form][0] | n64_weapon_display.opacity));
	rdpq_set_env_color(color_from_packed32(rifle->colors[form][1]));
	for (int i = 0; i < 4; i++)
	{
		const struct cell *cell = &rifle->cells[form][cells[i]];
		const int8_t *place = rifle->places[form - 1][i];
		int left = x + place[0] * wide, top = y + place[1] * high, width = cell->width, height = cell->height;
		/* (a quarter inside the first texel, whichever way it runs) */
		float s = cell->s + (width < 0 ? -0.25f : 0.25f), t = cell->t * 2 + (height < 0 ? -0.25f : 0.25f);

		rdpq_texture_rectangle_scaled(TILE0, left, top, left + (width < 0 ? -width : width) * wide,
			top + (height < 0 ? -height : height) * high, s, t, s + width, t + height);
	}
}

/* digit: a digit's height on the screen with the weapon at rest, in pixels */
static void rifle_draw(const struct n64_particle_view *view, struct shown *shown, float digit)
{
	const struct rifle *rifle = shown->data;
	/* Halo's numeric shaders: the magazine's rounds of 60 (the weapon's first
	function), the compass's eighths of a turn (its fourth) */
	int rounds = (int)(60.f * weapon_value(0) + 0.5f);
	int needle = (int)(8.f * weapon_value(3) + 0.5f);
	int cells[4] = {rounds / 10 % 10, rounds % 10, 10 + (needle & 7), 18};
	/* a pixel narrower than high: the upright pictures as many pixels wider
	(and higher, where it is wider and the glass is high enough: CHUNKY);
	size: what the glass has room for in them, whichever way it has less (in
	the anamorphic picture it is narrower by a quarter) */
	float across = view->x_scale * (view->chunky ? view->chunky_scale : 1.f);
	int wide = across < 1.5f ? 1 : (int)(across + 0.5f);
	float size = across < wide ? digit * across / wide : digit;
	/* a digit's lesser side drawn on the weapon: under about 8 pixels an 8
	is read as a 9 and a 6 as a 5 */
	float filtered = across < 1.f ? digit * across : digit;
	struct vertex vertices[4][4];
	struct lens lens;

	/* on the weapon, or a few pixels' pictures upright: 4x6 digits, 3x5 ones
	(to where they reach over the glass onto its frame, no farther), and on
	the weapon again */
	if (!n64_weapon_display.turned && filtered < 8.2f && size >= 2.8f)
	{
		int form = size >= 5.2f ? 1 : 2;

		rifle_upright(view, shown, form, wide, digit < (form == 1 ? 11.5f : 9.5f) ? 1 : 2, cells);
		return;
	}
	/* (a hair nearer than the glass the display lies on) */
	for (int i = 0; i < 4; i++)
	{
		if (!i || rifle->node[i] != rifle->node[i - 1])
			lens_node(view, rifle->node[i], &lens);
		for (int k = 0; k < 4; k++)
		{
			if (!vertex(&lens, rifle->corners[i][k], 0.002f, &vertices[i][k]))
				return;
		}
	}
	display_set_up(shown, ON_WEAPON, 0, rifle + 1, NULL);
	rdpq_set_prim_color(color_from_packed32(rifle->colors[0][0] | n64_weapon_display.opacity));
	rdpq_set_env_color(color_from_packed32(rifle->colors[0][1]));
	for (int i = 0; i < 4; i++)
	{
		const struct cell *cell = &rifle->cells[0][cells[i]];
		int s = cell->s * 32, t = cell->t * 2, s1 = s + cell->width * 32, t1, tile = TILE0;

		if (t >= SECOND_ROW)
			t -= SECOND_ROW, tile = TILE1;
		t *= 32, t1 = t + cell->height * 32;
		triangles(vertices[i], (uint32_t[]){TEXEL(s, t), TEXEL(s1, t), TEXEL(s1, t1), TEXEL(s, t1)}, 4, tile);
	}
	done();
}

/* the display's layers, each over the ones before it by its own alpha: the
trace's band and the trace over it twice, the dial's ring, the spot twice and
the ring again, each turned. Halo weights a layer past the first by itself:
its alpha twice (squared). (All are one green, so their order is free: those
of one combiner together. All in one cycle: the band and the trace, one layer
in Halo, as two are at most 0.06 stronger where both show) */
static const struct { uint8_t tile, motion; } layers[] = {{0, 0}, {2, 3}, {1, 1}, {1, 2}, {3, 4}, {3, 5}, {2, 6}};
#define SQUARED 2
#define LAYERS ((int)(sizeof(layers) / sizeof(layers[0])))

/* the layers' places in their pictures now: the same in every view */
static struct
{
	const struct sniper *of;
	float seconds;
	uint32_t texels[LAYERS][TRACE];
} moved;

static HOT void sniper_move(const struct sniper *sniper)
{
	for (int layer = 0; layer < LAYERS; layer++)
	{
		const struct tile *tile = &sniper->tiles[layers[layer].tile];
		int m = layers[layer].motion, trace = m < 3, count = trace ? TRACE : DIAL;
		const float (*uv)[2] = &sniper->uv[trace ? 0 : TRACE];
		float value = sniper->motions[m].base + sniper->motions[m].scale * periodic_function_evaluate(
			sniper->motions[m].function, (sniper->motions[m].phase + n64_weapon_display.seconds) / sniper->motions[m].period);
		/* (the trace moves across, the dial turns; 32nds of a texel) */
		float c = 1.f, s = 0.f, across = 0.5f, width = tile->width * 32.f, height = tile->height * 32.f;

		if (trace)
			across += value - floorf(value);
		else
			fm_sincosf(value * (3.14159265f / 180.f), &s, &c);
		for (int i = 0; i < count; i++)
		{
			float u = uv[i][0], v = uv[i][1];

			moved.texels[layer][i] = TEXEL((c * u - s * v + across) * width - 16.f, (s * u + c * v + 0.5f) * height - 16.f);
		}
	}
	moved.of = sniper;
	moved.seconds = n64_weapon_display.seconds;
}

static void sniper_draw(const struct n64_particle_view *view, struct shown *shown)
{
	const struct sniper *sniper = shown->data;
	struct vertex vertices[TRACE + DIAL];
	struct lens lens;

	for (int i = 0; i < TRACE + DIAL; i++)
	{
		if (!i || (i == TRACE && sniper->node[1] != sniper->node[0]))
			lens_node(view, sniper->node[i == TRACE], &lens);
		if (!vertex(&lens, sniper->corners[i], 0.002f, &vertices[i]))
			return;
	}
	if (moved.of != sniper || moved.seconds != n64_weapon_display.seconds)
		sniper_move(sniper);
	display_set_up(shown, TRACE_AND_DIAL, 0, sniper + 1, sniper->tiles);
	rdpq_set_prim_color(RGBA32(0, 255, 0, n64_weapon_display.opacity));
	for (int layer = 0; layer < LAYERS; layer++)
	{
		int trace = layers[layer].motion < 3;

		/* (a camouflaged weapon's, faint, are not squared) */
		if (layer == SQUARED && n64_weapon_display.opacity == 255)
		{
			rdpq_sync_pipe();
			way(TRACE_SQUARED, 0);
		}
		triangles(&vertices[trace ? 0 : TRACE], moved.texels[layer], trace ? TRACE : DIAL, layers[layer].tile);
	}
	done();
}

/* the gauge's mesh, under the matrix of its node, as the model's own batches
are drawn (n64_render.c load_model) */
static void gauge_mesh(const struct gauge *gauge, int triangles)
{
	const uint8_t *index = (const uint8_t *)gauge + gauge->indices;

	t3d_state_set_drawflags(T3D_FLAG_DEPTH | T3D_FLAG_TEXTURED | T3D_FLAG_CULL_BACK | T3D_FLAG_NO_LIGHT);
	t3d_state_set_depth_offset(-gauge->nearer);
	t3d_matrix_set(t3d_segment_address(T3D_SEGMENT_1, (void *)(gauge->node * sizeof(T3DMat4FP))), true);
	t3d_vert_load(gauge->pairs, 0, gauge->points);
	for (int i = 0; i < triangles; i++, index += 3)
		t3d_tri_draw(index[0], index[1], index[2]);
	t3d_tri_sync();
	t3d_state_set_depth_offset(0);
}

/* its digits a texel a pixel (more where the pixels are narrow), upright on
whole pixels, as the rifle's (rifle_upright) */
static void gauge_upright(const struct n64_particle_view *view, const struct gauge *gauge, int wide, int what)
{
	struct corner middle;
	struct lens lens;
	int x, y;

	lens_node(view, gauge->node, &lens);
	if (!project(&lens, gauge->middle, 0.005f, &middle))
		return;
	x = (int)floorf(middle.x + 0.5f) - (gauge->digits * (gauge->cell_width + 1) - 1) * wide / 2;
	y = (int)floorf(middle.y + 0.5f) - gauge->cell_height / 2;
	way(what, 1);
	rdpq_set_prim_depth_raw((int)(middle.z * 0x7FFF), 0);
	for (int i = 0; i < gauge->digits; i++, x += (gauge->cell_width + 1) * wide)
	{
		float s = gauge->cell_s + i * gauge->cell_pitch + 0.25f, t = gauge->cell_t + 0.25f;

		rdpq_texture_rectangle_scaled(TILE0, x, y, x + gauge->cell_width * wide, y + gauge->cell_height, s, t,
			s + gauge->cell_width, t + gauge->cell_height);
	}
	rdpq_sync_pipe();
	way(what, 0);
}

static void gauge_draw(const struct n64_particle_view *view, struct shown *shown)
{
	const struct gauge *gauge = shown->data;
	uint16_t *palettes = (uint16_t *)((char *)shown->data + gauge->palettes);
	int meters = gauge->parts - gauge->digits, triangles = gauge->triangles;
	int digits = gauge->digits, upright = 0, wide = 1, what = n64_weapon_display.opacity < 255 ? PALETTES_FADED : PALETTES;
	surface_t picture = surface_make_linear((char *)shown->data + gauge->picture, gauge->parts > 1 ? FMT_CI8 : FMT_CI4,
		gauge->width, gauge->height);
	/* (n64_render.c matrices_moved: a passenger's weapon has the motion's
	matrix before its nodes') */
	T3DMat4FP *matrices = (T3DMat4FP *)(n64_weapon_display.matrices & ~1ul);
	int moved = n64_weapon_display.matrices & 1;

	/* the small pictures' digits stand upright where the screen of the weapon
	has a pixel for each of their texels. Where it has fewer rows of pixels
	than they (views of two and four at 240 lines: three) they cannot be read:
	none there, the HUD has the count */
	if (digits && !shown->large)
	{
		float across = view->x_scale * (view->chunky ? view->chunky_scale : 1.f), high = view->pixels_per_unit * gauge->high;

		wide = across < 1.5f ? 1 : (int)(across + 0.5f);
		upright = !n64_weapon_display.turned && (across < wide ? high * across / wide : high) >= gauge->cell_height;
		if (high < gauge->cell_height)
			digits = 0;
		if (upright || !digits)
			triangles -= gauge->digits * 2;
	}
	set_up(what, 0, &picture, NULL);
	for (int part = 0; part < meters; part++, palettes += GAUGE_STEPS * 16)
	{
		float value = weapon_value(gauge->functions[part]) * (GAUGE_STEPS - 1);
		/* (the first and the last: none and all, no less) */
		int step = value <= 0.f ? 0 : value >= GAUGE_STEPS - 1 ? GAUGE_STEPS - 1 :
			value < 1.5f ? 1 : value > GAUGE_STEPS - 2 ? GAUGE_STEPS - 2 : (int)(value + 0.5f);

		rdpq_tex_upload_tlut(palettes + step * 16, part * 16, 16);
	}
	if (digits)
	{
		/* (as Halo's numeric shaders: rifle_draw) */
		int count = (int)(gauge->limit * weapon_value(gauge->functions[meters]) + 0.5f);

		for (int part = 1; part <= digits; part++, count /= 10)
			rdpq_tex_upload_tlut(palettes + count % 10 * 32, part * 32, 32);
	}
	/* (a palette's load needs it: n64_render.c upload_sprite) */
	rdpq_sync_load();
	if (what == PALETTES_FADED)
		rdpq_set_prim_color(RGBA32(255, 255, 255, n64_weapon_display.opacity));
	if (upright)
		gauge_upright(view, gauge, wide, what);
	t3d_segment_set(T3D_SEGMENT_1, matrices);
	t3d_matrix_push_pos(1);
	if (moved)
	{
		t3d_matrix_set(matrices - 1, true);
		t3d_matrix_push_pos(1);
	}
	gauge_mesh(gauge, triangles);
	t3d_matrix_pop(1 + moved);
	done();
}

/* (the RDP done with them) */
static void display_free(struct shown *shown)
{
	shown->data = NULL;
	moved.of = NULL;
}

/* whether a gauge of that many bytes is whole: all that it points at is in
it, its picture and palettes fit into the texture memory */
static int gauge_whole(const struct gauge *gauge, uint32_t size)
{
	uint32_t at = sizeof(*gauge) + (gauge->points + 1) / 2 * sizeof(T3DVertPacked), row, colors;
	const uint8_t *index = (const uint8_t *)gauge + gauge->indices;
	int meters = gauge->parts - gauge->digits;

	if (!gauge->points || gauge->points > 70 || gauge->digits > 3 || meters < 1 || meters > (gauge->digits ? 2 : 4) ||
		gauge->parts > 4 || gauge->node >= 64 || gauge->triangles <= gauge->digits * 2)
		return 0;
	for (int i = 0; i < gauge->parts; i++)
	{
		if (gauge->functions[i] >= 4)
			return 0;
	}
	/* (a digit's last texel: the ones', to the right) */
	if (gauge->digits && (!gauge->cell_width || !gauge->cell_height ||
		gauge->cell_s + (gauge->digits - 1) * gauge->cell_pitch + gauge->cell_width > gauge->width ||
		gauge->cell_t + gauge->cell_height > gauge->height))
		return 0;
	row = gauge->parts > 1 ? gauge->width : gauge->width / 2;
	colors = meters * GAUGE_STEPS * 16 * 2 + (gauge->digits ? 10 * 32 * 2 : 0);
	if (!row || row % 8 || !gauge->height || row * gauge->height > 2048 || gauge->picture % 8 || gauge->palettes % 8 ||
		gauge->indices < at || gauge->indices + gauge->triangles * 3u > size || gauge->picture < at ||
		gauge->picture + row * gauge->height > size || gauge->palettes < at || gauge->palettes + colors > size)
		return 0;
	for (int i = 0; i < gauge->triangles * 3; i++)
	{
		if (index[i] >= gauge->points)
			return 0;
	}
	return 1;
}

/* a display's data read; 0: there is none (a file cut short, or gauges of an
older converter), -1: no memory for it now */
static int display_read(struct shown *shown, const struct display_entry *entry, int large)
{
	static const uint16_t least[] = {sizeof(struct rifle), sizeof(struct sniper), sizeof(struct gauge)};
	uint32_t size = entry->size[large];

	if (entry->kind > GAUGE || size < least[entry->kind] || size > DATA_MOST || entry->size[!large] > DATA_MOST)
		return 0;
	if (!shown->place && !(shown->place = n64_heap_end_take(size > entry->size[!large] ? size : entry->size[!large])))
		return -1;
	shown->data = shown->place;
	if (!file_read(shown->data, entry->at[large], size, file.version == FILE_VERSION) || (entry->kind == GAUGE && !gauge_whole(shown->data, size)))
		return 0;
	data_cache_hit_writeback(shown->data, size);
	shown->end = (const char *)shown->data + size;
	return 1;
}

static int display(const struct n64_particle_view *view, int *reads)
{
	/* (looked for once: a map without displays, or whose file is an older
	converter's, has none) */
	static int looked;
	/* a digit of the rifle's is 0.0422 high at a distance of 1, at rest */
	float digit = view->pixels_per_unit * 0.0422f;
	int i = 0, large = digit >= 16.f, found;
	struct display_entry *entry = file.entries;
	struct shown *shown = displays;

	if (!looked)
	{
		if (!*reads)
			return -1;
		--*reads;
		looked = 1;
		/* (a file of another version of the converter: none) */
		if (!file_read(&file, 0, sizeof(file), 0) || memcmp(file.magic, "N64W", 4) ||
			(file.version != FILE_VERSION && file.version != FILE_VERSION - 1) || file.count > DISPLAYS)
			file.count = 0;
	}
	while (i < file.count && entry->model != n64_weapon_display.model)
		i++, entry++, shown++;
	if (i >= file.count)
		return 0;
	if (!shown->data || shown->large != large)
	{
		if (!*reads)
			return -1;
		--*reads;
		/* (the RDP may still read the others) */
		if (shown->data)
			rspq_wait();
		display_free(shown);
		shown->large = large;
		if ((found = display_read(shown, entry, large)) <= 0)
		{
			/* (its entry is no weapon's from now on: not read again) */
			if (!found)
				entry->model = 0xFFFF;
			display_free(shown);
			return found;
		}
	}
	if (entry->kind == GAUGE)
		gauge_draw(view, shown);
	else if (entry->kind == SNIPER)
		sniper_draw(view, shown);
	else
	{
		rifle_draw(view, shown, digit);
		/* (white again, as the views set it) */
		rdpq_set_env_color(RGBA32(255, 255, 255, 255));
	}
	return 1;
}

static void end(int wait)
{
	if (wait)
		rspq_wait();
	for (int i = 0; i < DISPLAYS; i++)
		display_free(&displays[i]);
}

const struct n64_weapon_details_entries n64_weapon_details_entries = {display, end};
