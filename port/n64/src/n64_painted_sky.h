/* A painted sky's file (levels/<map>.sky, version 3: tools/n64/sky.py) and
the boxes of the picture its windows show it in: no drawing here
(n64_render.c, draw_painted_sky), so that a host test compiles it
(tests/test_n64_painted_sky.c). */
#ifndef N64_PAINTED_SKY_H
#define N64_PAINTED_SKY_H

#include <math.h>
#include <stdint.h>
#include <string.h>

struct painted_header
{
	char magic[4];
	uint16_t version, piece_count, texture_count, window_count;
	/* from the file's start, multiples of 16 */
	uint32_t pieces, textures, windows, corners, owners, vertices, indices, texels;
	uint16_t corner_count, owner_count;
	uint32_t vertex_bytes, index_bytes;
	/* a cone (axis, cosine of its half angle) with nothing of the dome in
	sight: a box inside it leaves the dome out */
	float cover[4];
};

/* a part of the sky: one load of the vertex cache, one list of strips */
struct painted_piece
{
	/* the cone about the eye that holds it */
	float cone[4];
	/* its texture (-1: its corners' colours alone) */
	int16_t texture;
	uint16_t is_dome, vertex_count, index_count;
	/* bytes from the file's vertices and indices */
	uint32_t vertices, indices;
};

/* a 4-bit intensity texture, or a part of one's columns */
struct painted_texture
{
	uint32_t texels;
	/* the colour of its full texels (its corners' colours: of its empty) */
	uint8_t red, green, blue, alpha;
	/* bytes a row; rows; the first column and the columns to load */
	uint16_t stride, height, first, width;
};

/* an opening that shows the sky: its plane (x . n = d, n into the level),
its outline's corners, and the clusters in front of it (none: always looked
at) */
struct painted_window
{
	float plane[4];
	uint16_t corner, corner_count, owner, owner_count;
};

/* what tiny3d's vertex cache holds, and a corner's bytes there: a piece's
indices are read into the places its corners leave (and 8 bytes that their
alignment may take) */
#define PAINTED_CACHE 70
#define PAINTED_CACHED_CORNER 36
#define PAINTED_TMEM 4096

/* a file's section, inside it: count records of size bytes at offset */
static int painted_span(uint32_t bytes, uint32_t offset, uint32_t count, uint32_t size)
{
	return !(offset & 15) && offset >= sizeof(struct painted_header) && offset <= bytes &&
		count <= (bytes - offset) / size;
}

/* the file's header when all of it can be drawn as it is, or NULL */
static const struct painted_header *painted_sky_check(const void *data, uint32_t bytes)
{
	const uint8_t *file = data;
	const struct painted_header *h = data;
	const struct painted_piece *piece;
	const struct painted_texture *texture;
	const struct painted_window *window;

	if (bytes < sizeof(*h) || memcmp(h->magic, "H64K", 4) || h->version != 3 || !h->piece_count ||
		!painted_span(bytes, h->pieces, h->piece_count, sizeof(*piece)) ||
		!painted_span(bytes, h->textures, h->texture_count, sizeof(*texture)) ||
		!painted_span(bytes, h->windows, h->window_count, sizeof(*window)) ||
		!painted_span(bytes, h->corners, h->corner_count, 12) || !painted_span(bytes, h->owners, h->owner_count, 2) ||
		!painted_span(bytes, h->vertices, h->vertex_bytes, 1) || !painted_span(bytes, h->indices, h->index_bytes, 1) ||
		!painted_span(bytes, h->texels, 0, 1))
		return NULL;
	piece = (const struct painted_piece *)(file + h->pieces);
	for (int i = 0; i < h->piece_count; i++, piece++)
	{
		const uint16_t *index;

		if (piece->texture < -1 || piece->texture >= h->texture_count || (piece->vertices & 31) ||
			(piece->indices & 7) || piece->vertex_count < 3 || piece->vertex_count > PAINTED_CACHE ||
			piece->index_count < 3 ||
			piece->index_count * 2 + 8 > (PAINTED_CACHE - piece->vertex_count) * PAINTED_CACHED_CORNER ||
			piece->vertices > h->vertex_bytes ||
			(piece->vertex_count + 1) / 2 * 32u > h->vertex_bytes - piece->vertices ||
			piece->indices > h->index_bytes || piece->index_count * 2u > h->index_bytes - piece->indices)
			return NULL;
		index = (const uint16_t *)(file + h->indices + piece->indices);
		for (int k = 0; k < piece->index_count; k++)
		{
			if ((index[k] & 0x7FFF) >= piece->vertex_count)
				return NULL;
		}
	}
	texture = (const struct painted_texture *)(file + h->textures);
	for (int i = 0; i < h->texture_count; i++, texture++)
	{
		/* (whole bytes of a row, whole words of TMEM) */
		uint32_t row = ((texture->width / 2 + 7) & ~7);

		if ((texture->first & 1) || !texture->width || (texture->width & 1) || !texture->height ||
			(texture->stride & 7) || (texture->first + texture->width) / 2 > texture->stride || texture->stride > 1024 ||
			row * texture->height > PAINTED_TMEM || (texture->texels & 7) || texture->texels > bytes - h->texels ||
			(uint32_t)texture->stride * texture->height > bytes - h->texels - texture->texels)
			return NULL;
	}
	window = (const struct painted_window *)(file + h->windows);
	for (int i = 0; i < h->window_count; i++, window++)
	{
		if (window->corner_count < 3 || window->corner + window->corner_count > h->corner_count ||
			window->owner + window->owner_count > h->owner_count)
			return NULL;
	}
	return h;
}

/* a texture's place in TMEM: the bytes a row there, the columns to load
(8-bit texels, two of its own each: the RDP loads no 4-bit ones), and the
columns the tile then shows. The corners' texels count from the picture's
first column, not from the loaded part's */
struct painted_tile
{
	uint16_t pitch, load_first, load_end, first, end;
};

static struct painted_tile painted_texture_tile(const struct painted_texture *t)
{
	uint16_t end = (uint16_t)(t->first + t->width);

	return (struct painted_tile){(uint16_t)((t->width / 2 + 7) & ~7), t->first / 2, end / 2, t->first, end};
}

struct painted_view
{
	/* (world units; three unit vectors at right angles) */
	float eye[3], right[3], up[3], forward[3];
	/* the pixels a unit takes across and up, a unit from the eye */
	float scale_x, scale_y;
	/* its rectangle (pixels; x1 and y1 past its last) */
	int x0, y0, x1, y1;
	/* the clusters in view (a bit each), or NULL: all */
	const unsigned long *clusters;
	int cluster_count;
};

struct painted_box
{
	short x0, y0, x1, y1;
};

/* as many boxes as a view may take; more windows widen the last */
#define PAINTED_BOXES 8
/* two boxes are drawn as one when that writes no more pixels than this
above the two: about the time of a box's own textures and corners */
#define PAINTED_JOIN 2048
/* the plane the windows are cut at in front of the eye (world units) */
#define PAINTED_NEAR 0.05f
/* the level's corners are kept to a 64th of a unit: a window's edge in the
picture may lie that far from its outline here */
#define PAINTED_GRAIN (1.f / 64.f)

static float painted_dot(const float *a, const float *b)
{
	return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

/* (fminf and fmaxf are calls into the C library) */
static inline float painted_less(float a, float b)
{
	return a < b ? a : b;
}

static inline float painted_more(float a, float b)
{
	return a > b ? a : b;
}

/* a window's box in a view; 0 when it shows nothing */
static int painted_window_box(const struct painted_window *w, const float *corner, const struct painted_view *v,
	struct painted_box *box)
{
	float last[3] = {0.f, 0.f, 0.f}, low_x = 1e9f, low_y = 1e9f, high_x = -1e9f, high_y = -1e9f, nearest = 1e9f;
	float center_x = (v->x0 + v->x1) * 0.5f, center_y = (v->y0 + v->y1) * 0.5f, margin;
	int x0, y0, x1, y1;

	/* seen from its back */
	if (painted_dot(v->eye, w->plane) < w->plane[3])
		return 0;
	/* its corners in front of the near plane, and where its edges cross it */
	for (int i = 0; i <= w->corner_count; i++)
	{
		const float *c = corner + (i == w->corner_count ? 0 : i) * 3;
		float d[3] = {c[0] - v->eye[0], c[1] - v->eye[1], c[2] - v->eye[2]};
		float p[2][3] = {{painted_dot(d, v->right), painted_dot(d, v->up), painted_dot(d, v->forward)}};
		int count = p[0][2] >= PAINTED_NEAR && i < w->corner_count, first = !count;

		if (i && (p[0][2] >= PAINTED_NEAR) != (last[2] >= PAINTED_NEAR))
		{
			float f = (PAINTED_NEAR - last[2]) / (p[0][2] - last[2]);

			p[1][0] = last[0] + (p[0][0] - last[0]) * f;
			p[1][1] = last[1] + (p[0][1] - last[1]) * f;
			p[1][2] = PAINTED_NEAR;
			count = 2 - first;
		}
		for (int k = first; k < first + count; k++)
		{
			float x = center_x + p[k][0] / p[k][2] * v->scale_x, y = center_y - p[k][1] / p[k][2] * v->scale_y;

			low_x = painted_less(low_x, x);
			high_x = painted_more(high_x, x);
			low_y = painted_less(low_y, y);
			high_y = painted_more(high_y, y);
			nearest = painted_less(nearest, p[k][2]);
		}
		memcpy(last, p[0], sizeof(last));
	}
	if (low_x > high_x)
		return 0;
	/* (cut to the view as floats: a near edge is far outside a short) */
	margin = 1.f + PAINTED_GRAIN * v->scale_x / nearest;
	low_x = painted_more(low_x - margin, (float)v->x0);
	high_x = painted_less(high_x + margin, (float)v->x1);
	margin = 1.f + PAINTED_GRAIN * v->scale_y / nearest;
	low_y = painted_more(low_y - margin, (float)v->y0);
	high_y = painted_less(high_y + margin, (float)v->y1);
	if (low_x >= high_x || low_y >= high_y)
		return 0;
	/* (none below 0: the casts round down) */
	x0 = (int)low_x;
	y0 = (int)low_y;
	x1 = (int)high_x;
	y1 = (int)high_y;
	x1 += (float)x1 < high_x;
	y1 += (float)y1 < high_y;
	*box = (struct painted_box){(short)x0, (short)y0, (short)x1, (short)y1};
	return 1;
}

static int painted_box_area(const struct painted_box *b)
{
	return (b->x1 - b->x0) * (b->y1 - b->y0);
}

static struct painted_box painted_box_both(const struct painted_box *a, const struct painted_box *b)
{
	return (struct painted_box){a->x0 < b->x0 ? a->x0 : b->x0, a->y0 < b->y0 ? a->y0 : b->y0,
		a->x1 > b->x1 ? a->x1 : b->x1, a->y1 > b->y1 ? a->y1 : b->y1};
}

/* the boxes of a view that show the sky, and their count: a window's each,
those that are cheaper as one joined; without windows (an open map) the
whole view */
static int painted_sky_boxes(const struct painted_header *h, const struct painted_view *v,
	struct painted_box boxes[PAINTED_BOXES])
{
	const uint8_t *file = (const uint8_t *)h;
	const struct painted_window *w = (const struct painted_window *)(file + h->windows);
	const float *corners = (const float *)(file + h->corners);
	const uint16_t *owners = (const uint16_t *)(file + h->owners);
	int count = 0;

	if (!h->window_count)
	{
		boxes[0] = (struct painted_box){(short)v->x0, (short)v->y0, (short)v->x1, (short)v->y1};
		return 1;
	}
	for (int i = 0; i < h->window_count; i++, w++)
	{
		int seen = !v->clusters || !w->owner_count;
		struct painted_box box;

		for (int k = 0; k < w->owner_count && !seen; k++)
		{
			int c = owners[w->owner + k];

			seen = c >= v->cluster_count || (v->clusters[c >> 5] & (1UL << (c & 31)));
		}
		if (!seen || !painted_window_box(w, corners + w->corner * 3, v, &box))
			continue;
		/* (joined with one there, the joined box is tried again with the
		rest) */
		for (int k = 0; k < count; k++)
		{
			struct painted_box both = painted_box_both(&box, &boxes[k]);

			if (painted_box_area(&both) > painted_box_area(&box) + painted_box_area(&boxes[k]) + PAINTED_JOIN)
				continue;
			box = both;
			boxes[k] = boxes[--count];
			k = -1;
		}
		if (count == PAINTED_BOXES)
		{
			count--;
			box = painted_box_both(&box, &boxes[count]);
		}
		boxes[count++] = box;
	}
	return count;
}

/* four planes about the part of the view that holds all of its boxes (n, w:
x . n + w is not under 0 inside; not unit vectors), of positions in world
units x scale */
static void painted_boxes_planes(const struct painted_view *v, const struct painted_box *b, int count, float scale,
	float planes[4][4])
{
	float center_x = (v->x0 + v->x1) * 0.5f, center_y = (v->y0 + v->y1) * 0.5f;
	struct painted_box all = b[0];

	for (int i = 1; i < count; i++)
		all = painted_box_both(&all, &b[i]);
	for (int k = 0; k < 3; k++)
	{
		planes[0][k] = v->right[k] * v->scale_x + v->forward[k] * (center_x - all.x0);
		planes[1][k] = v->forward[k] * (all.x1 - center_x) - v->right[k] * v->scale_x;
		planes[2][k] = v->forward[k] * (center_y - all.y0) - v->up[k] * v->scale_y;
		planes[3][k] = v->up[k] * v->scale_y + v->forward[k] * (all.y1 - center_y);
	}
	for (int i = 0; i < 4; i++)
		planes[i][3] = -painted_dot(planes[i], v->eye) * scale;
}

/* the cone about the eye that holds a box: axis, cosine, and the sine */
static void painted_box_cone(const struct painted_view *v, const struct painted_box *b, float cone[5])
{
	float x0 = (b->x0 - (v->x0 + v->x1) * 0.5f) / v->scale_x, x1 = (b->x1 - (v->x0 + v->x1) * 0.5f) / v->scale_x;
	float y0 = ((v->y0 + v->y1) * 0.5f - b->y0) / v->scale_y, y1 = ((v->y0 + v->y1) * 0.5f - b->y1) / v->scale_y;
	float x = (x0 + x1) * 0.5f, y = (y0 + y1) * 0.5f, n = 1.f / sqrtf(x * x + y * y + 1.f);

	for (int k = 0; k < 3; k++)
		cone[k] = (v->right[k] * x + v->up[k] * y + v->forward[k]) * n;
	cone[3] = 1.f;
	for (int i = 0; i < 4; i++)
	{
		float cx = i & 1 ? x1 : x0, cy = i & 2 ? y1 : y0;

		cone[3] = painted_less(cone[3], (cx * x + cy * y + 1.f) * n / sqrtf(cx * cx + cy * cy + 1.f));
	}
	cone[4] = sqrtf(painted_more(0.f, 1.f - cone[3] * cone[3]));
}

/* whether a piece's cone (axis, cosine) and a box's touch: the angle
between their axes under their half angles together */
static int painted_cones_meet(const float piece[4], const float box[5])
{
	float sine = sqrtf(painted_more(0.f, 1.f - piece[3] * piece[3]));

	return painted_dot(piece, box) >= piece[3] * box[3] - sine * box[4] - 1e-4f;
}

/* whether a box's cone lies inside another: the angle between their axes
under the outer's half angle less the box's */
static int painted_cone_inside(const float outer[4], const float box[5])
{
	float sine;

	if (outer[3] > box[3])
		return 0;
	sine = sqrtf(painted_more(0.f, 1.f - outer[3] * outer[3]));
	return painted_dot(outer, box) >= outer[3] * box[3] + sine * box[4] + 1e-4f;
}

#endif
