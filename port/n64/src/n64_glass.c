/*
N64_GLASS.C

A level's panes of glass, in their module (rom:/glass.dso, n64_glass.h).

Halo's glass is a see-through shader with a reflection; without it a pane was
a wall that nothing showed. A level's file (tools/n64/glass.py) has one of two
kinds:

- with pictures: Halo's tint and its reflection, which moves with the eye;
- without: thin panes, all in one colour. What is seen through two of them
  does not depend on which was drawn first, so many panes that face any way
  are drawn at once, and the RSP leaves out those seen from behind.

Either is one pass of one cycle over a view, after its bodies, its items, its
shots and its particles, before the weapon in the hand and the HUD: what is
behind a pane is seen through it. The depth is tested and not written, the
farthest pane is drawn first. A pane is seen from its own side only, as
Halo's (the other side has a pane of its own, or none), and a broken one no
longer (breakable_surfaces.c): then its pieces fly (n64_glass_pieces.c).
*/

#include <libdragon.h>
#include <malloc.h>
#include <string.h>

#include "n64.h"
#include "n64_glass.h"

/* (what runs in every view compiled for speed in the module's -Os) */
#define HOT __attribute__((optimize("O2")))

#define GLASS_VERSION 1
#define GLASS_SEGMENT T3D_SEGMENT_3
/* a reflection's picture (I4): its texels a side, how far it goes to each side
at a distance of 1 (glass.py TEXELS, SPAN) */
#define GLASS_TEXELS 64
#define GLASS_SPAN 2.f
#define GLASS_PICTURE_BYTES (GLASS_TEXELS * GLASS_TEXELS / 2)
/* the panes that a view draws, the nearest; the vertices, in pairs, that the
reflections have for a frame's views */
#define GLASS_DRAWN 32
#define GLASS_PAIRS 256

/* the file, big endian as the N64 reads it: the head, the panes, their looks
(only with pictures), the owners, the pictures, the vertices; then, not kept,
the shapes; then the pieces' (n64_glass_pieces.c). glass.py HEAD, PANE, LOOK */
struct glass_head
{
	char magic[4];
	/* (pairs: the vertices of the panes that one view can see) */
	uint16_t version, panes, pictures, owners, shapes, pairs;
	/* from the file's start: the pictures, the vertices, the shapes */
	uint32_t texels, vertices, size;
	/* the thin panes', and that of a pane without room for its reflection */
	uint32_t colour;
};
struct glass_pane
{
	/* (many panes at once: a normal of 0, a distance of -1) */
	float normal[3], distance, center[3], radius;
	int16_t breakable; /* -1: none */
	uint16_t vertices, shape, first_owner, owners;
	uint8_t pairs, picture;
};
struct glass_look
{
	float across[3], up[3];
	uint32_t dark, bright;
};
_Static_assert(sizeof(struct glass_head) == 32, "glass.py HEAD");
_Static_assert(sizeof(struct glass_pane) == 44, "glass.py PANE");
_Static_assert(sizeof(struct glass_look) == 32, "glass.py LOOK");
_Static_assert(sizeof(T3DVertPacked) == 32, "glass.py PAIR");

static struct
{
	uint8_t *data;
	const struct glass_head *head;
	const struct glass_pane *panes;
	const struct glass_look *looks;
	const uint16_t *owners;
	const T3DVertPacked *vertices;
	/* the reflections' vertices, whose places in the picture follow the eye:
	the room for a frame, what its views have used */
	T3DVertPacked *moving;
	int pairs, used;
	unsigned long frame;
	/* the shapes (panes of one shape share it), then the pictures' loads, then
	the mode */
	rspq_block_t **blocks, **loads, *mode;
} glass;

unsigned char breakable_surface_extant(short breakable_surface_index);

static void glass_unload(void)
{
	for (int i = 0; glass.blocks && i < glass.head->shapes + glass.head->pictures; i++)
		if (glass.blocks[i])
			rspq_block_free(glass.blocks[i]);
	if (glass.mode)
		rspq_block_free(glass.mode);
	n64_glass_pieces_unload();
	free(glass.blocks);
	free(glass.moving);
	free(glass.data);
	memset(&glass, 0, sizeof(glass));
}

static rspq_block_t *record_mode(int pictures)
{
	rspq_block_begin();
	rdpq_sync_pipe();
	rdpq_mode_begin();
	rdpq_set_mode_standard();
	rdpq_mode_persp(pictures);
	rdpq_mode_filter(pictures ? FILTER_BILINEAR : FILTER_POINT);
	/* (with a blender, the depth test of see-through things: only what is
	nearer passes) */
	rdpq_mode_zbuf(true, false);
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_mode_dithering(DITHER_SQUARE_SQUARE);
	/* (the shade's alpha is the view's fog, 1 before it and 0 at its end: a
	pane goes with the walls about it, and past the level's end there is none) */
	if (pictures)
		rdpq_mode_combiner(RDPQ_COMBINER1((PRIM, ENV, TEX0, ENV), (PRIM, 0, SHADE, 0)));
	else
		rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, PRIM), (PRIM, 0, SHADE, 0)));
	rdpq_mode_end();
	t3d_state_set_drawflags(T3D_FLAG_DEPTH | T3D_FLAG_CULL_BACK | T3D_FLAG_SHADED | (pictures ? T3D_FLAG_TEXTURED : 0));
	return rspq_block_end();
}

static rspq_block_t *record_load(const uint8_t *texels)
{
	surface_t surface = surface_make_linear((void *)texels, FMT_I4, GLASS_TEXELS, GLASS_TEXELS);

	rspq_block_begin();
	rdpq_sync_tile();
	rdpq_sync_load();
	rdpq_tex_upload(TILE0, &surface, NULL);
	return rspq_block_end();
}

/* the file's next shape: its vertices, its triangles; NULL: cut short */
static rspq_block_t *record_shape(FILE *file)
{
	uint8_t count[2], corners[255][3];

	if (fread(count, 1, 2, file) != 2 || fread(corners, 3, count[1], file) != count[1])
		return NULL;
	rspq_block_begin();
	t3d_vert_load(t3d_segment_placeholder(GLASS_SEGMENT), 0, count[0]);
	for (int i = 0; i < count[1]; i++)
		t3d_tri_draw(corners[i][0], corners[i][1], corners[i][2]);
	t3d_tri_sync();
	return rspq_block_end();
}

static int glass_read(FILE *file)
{
	struct glass_head head;
	int i;

	if (fread(&head, 1, sizeof(head), file) != sizeof(head) || memcmp(head.magic, "H64G", 4) || head.version != GLASS_VERSION)
		return 0;
	glass.data = memalign(16, head.size);
	if (!glass.data || fread(glass.data + sizeof(head), 1, head.size - sizeof(head), file) != head.size - sizeof(head))
		return 0;
	memcpy(glass.data, &head, sizeof(head));
	data_cache_hit_writeback_invalidate(glass.data, head.size);
	glass.head = (const struct glass_head *)glass.data;
	glass.panes = (const struct glass_pane *)(glass.head + 1);
	glass.looks = (const struct glass_look *)(glass.panes + head.panes);
	glass.owners = (const uint16_t *)(glass.looks + (head.pictures ? head.panes : 0));
	glass.vertices = (const T3DVertPacked *)(glass.data + head.vertices);
	glass.blocks = calloc(head.shapes + head.pictures, sizeof(rspq_block_t *));
	if (!glass.blocks)
		return 0;
	glass.loads = glass.blocks + head.shapes;
	for (i = 0; i < head.shapes; i++)
		if (!(glass.blocks[i] = record_shape(file)))
			return 0;
	for (i = 0; i < head.pictures; i++)
		glass.loads[i] = record_load(glass.data + head.texels + i * GLASS_PICTURE_BYTES);
	glass.mode = record_mode(head.pictures != 0);
	n64_glass_pieces_load(file);
	if (!head.pictures)
		return 1;
	/* (for four views) */
	glass.pairs = head.pairs * 4 < GLASS_PAIRS ? head.pairs * 4 : GLASS_PAIRS;
	glass.moving = memalign(16, glass.pairs * sizeof(T3DVertPacked) * N64_GLASS_FRAMES);
	return glass.moving != NULL;
}

static int glass_load(FILE *file)
{
	if (glass_read(file))
		return 1;
	/* (nothing of it was drawn) */
	glass_unload();
	return 0;
}

static HOT int glass_seen(const struct glass_pane *pane, const struct n64_glass_view *view)
{
	if (!view->clusters || !pane->owners)
		return 1;
	for (int k = pane->first_owner; k < pane->first_owner + pane->owners; k++)
	{
		int owner = glass.owners[k];

		if (owner >= view->cluster_count || (view->clusters[owner >> 5] & (1UL << (owner & 31))))
			return 1;
	}
	return 0;
}

/* a pane's vertices with their places in its reflection's picture; away, the
eye's distance to its plane. The caller has looked for room */
static HOT const T3DVertPacked *glass_reflect(const struct glass_pane *pane, const struct glass_look *look,
	const struct n64_glass_view *view, float away)
{
	const T3DVertPacked *from = &glass.vertices[pane->vertices];
	T3DVertPacked *to = &glass.moving[glass.pairs * (view->frame % N64_GLASS_FRAMES) + glass.used];
	/* (the coordinates are 10.5; a texel's middle is at its half) */
	const float middle = GLASS_TEXELS * 16.f - 16.f, scale = GLASS_TEXELS * 32.f / (2.f * GLASS_SPAN) / away;
	const float *eye = view->eye;
	float across[3], up[3];

	glass.used += pane->pairs;
	for (int j = 0; j < 3; j++)
	{
		across[j] = look->across[j] * scale;
		up[j] = look->up[j] * -scale;
	}
	for (int k = 0; k < pane->pairs; k++)
	{
		to[k] = from[k];
		for (int half = 0; half < 2; half++)
		{
			const int16_t *at = half ? from[k].posB : from[k].posA;
			int16_t *st = half ? to[k].stB : to[k].stA;
			float d[3] = {at[0] - eye[0], at[1] - eye[1], at[2] - eye[2]};
			float s = d[0] * across[0] + d[1] * across[1] + d[2] * across[2] + middle;
			float t = d[0] * up[0] + d[1] * up[1] + d[2] * up[2] + middle;

			st[0] = (int16_t)(s < -32000.f ? -32000.f : s > 32000.f ? 32000.f : s);
			st[1] = (int16_t)(t < -32000.f ? -32000.f : t > 32000.f ? 32000.f : t);
		}
	}
	data_cache_hit_writeback(to, pane->pairs * sizeof(T3DVertPacked));
	return to;
}

/* the eye's distance to a pane's plane, above 0 on the side that shows it */
static inline float glass_before(const struct glass_pane *pane, const float *eye)
{
	return pane->normal[0] * eye[0] + pane->normal[1] * eye[1] + pane->normal[2] * eye[2] - pane->distance;
}

static HOT void panes_draw(const struct n64_glass_view *view)
{
	struct { float far; int pane; } drawn[GLASS_DRAWN];
	const float *eye = view->eye;
	const color_t plain = color_from_packed32(glass.head->colour);
	int count = 0, pairs = 0, room = 0, picture = -1;

	for (int i = 0; i < glass.head->panes; i++)
	{
		const struct glass_pane *pane = &glass.panes[i];
		const float *c = pane->center;
		float d[3] = {c[0] - eye[0], c[1] - eye[1], c[2] - eye[2]}, far, fog;
		int at;

		if (glass_before(pane, eye) < 0.64f)
			continue;
		far = d[0] * d[0] + d[1] * d[1] + d[2] * d[2];
		fog = view->fog_end + pane->radius;
		if ((view->fog_end > 0.f && far > fog * fog) || (count == GLASS_DRAWN && far >= drawn[0].far) ||
			!t3d_frustum_vs_sphere(view->frustum, (const T3DVec3 *)c, pane->radius) || !glass_seen(pane, view) ||
			(pane->breakable >= 0 && !breakable_surface_extant(pane->breakable)))
			continue;
		/* (no more room: the farthest goes) */
		if (count == GLASS_DRAWN)
			memmove(&drawn[0], &drawn[1], --count * sizeof(drawn[0]));
		for (at = count++; at && drawn[at - 1].far < far; at--)
			drawn[at] = drawn[at - 1];
		drawn[at].far = far;
		drawn[at].pane = i;
	}
	if (!count)
		return;
	if (glass.moving)
	{
		/* each view of the frame has its part of the vertices' room, and what
		the views before it left */
		if (glass.frame != view->frame)
		{
			glass.frame = view->frame;
			glass.used = 0;
		}
		room = glass.pairs * view->view / view->views - glass.used;
		for (int k = 0; k < count; k++)
			pairs += glass.panes[drawn[k].pane].pairs;
	}
	rspq_block_run(glass.mode);
	rdpq_set_prim_color(plain);
	for (int k = 0; k < count; k++)
	{
		const struct glass_pane *pane = &glass.panes[drawn[k].pane];
		const T3DVertPacked *vertices = &glass.vertices[pane->vertices];

		if (glass.moving)
		{
			const struct glass_look *look = &glass.looks[drawn[k].pane];

			rdpq_sync_pipe();
			if (pairs <= room)
			{
				if (pane->picture != picture)
				{
					picture = pane->picture;
					rspq_block_run(glass.loads[picture]);
				}
				vertices = glass_reflect(pane, look, view, glass_before(pane, eye));
				rdpq_set_prim_color(color_from_packed32(look->bright));
				rdpq_set_env_color(color_from_packed32(look->dark));
			}
			else /* (no room for all: the farthest have no reflection) */
				rdpq_set_env_color(plain);
			pairs -= pane->pairs;
		}
		t3d_segment_set(GLASS_SEGMENT, (void *)vertices);
		rspq_block_run(glass.blocks[pane->shape]);
	}
	n64_render_forget_modes();
}

static void glass_draw(const struct n64_glass_view *view)
{
	panes_draw(view);
	n64_glass_pieces_draw(view);
}

const struct n64_glass_entries n64_glass_entries = {glass_load, glass_unload, glass_draw,
	{n64_glass_pieces_begin, n64_glass_pieces_add, n64_glass_pieces_end}};
