/* A painted sky's file (levels/<map>.sky, version 5: tools/n64/sky.py) and
the boxes of the picture its windows show it in, or an open map's skyline: no
drawing here (n64_render.c, draw_painted_sky), so that a host test compiles it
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
	/* from the file's start, multiples of 16, in this order */
	uint32_t pieces, textures, windows, corners, numbers, vertices, indices, texels;
	uint16_t corner_count, number_count;
	uint32_t vertex_bytes, index_bytes;
	/* a cone (axis, cosine of its half angle) with nothing of the dome in
	sight: a box inside it leaves the dome out */
	float cover[4];
	/* 1: with three and four players only on a machine that draws faster than
	the N64 (painted_sky_shown) */
	uint32_t few_players;
};

/* a part of the sky: one load of the vertex cache, one list of strips */
struct painted_piece
{
	/* the cone about the eye that holds it */
	float cone[4];
	/* its texture (-1: its corners' colours alone) */
	int16_t texture;
	/* its first corners are its outline: seen from the eye the piece lies
	inside them */
	uint8_t is_dome, outline_count;
	uint16_t vertex_count, index_count;
	/* bytes from the file's vertices and indices; its indices lie past those
	of the piece before */
	uint32_t vertices, indices;
};

/* a 4-bit intensity texture, or a part of one's columns */
struct painted_texture
{
	uint32_t texels;
	/* the colour of its full texels (its corners' colours: of its empty) */
	uint8_t red, green, blue;
	/* 0: the stars, a tile that repeats, added to its corners' colours by
	their alpha, unfiltered */
	uint8_t picture;
	/* bytes a row; rows; the first column and the columns to load */
	uint16_t stride, height, first, width;
};

/* an opening that shows the sky, or several side by side: a plane with all its
corners on it or before it (x . n = d, n into the level), how far before it
they go, these corners (in no order), and the clusters in front of it (none:
always looked at). Both are places in the file's numbers: a corner's number
(windows side by side share theirs), a cluster's */
struct painted_window
{
	float plane[4], bent;
	uint16_t corner, corner_count, owner, owner_count;
};

/* what tiny3d's vertex cache holds, and a corner's bytes there: a piece's
indices are read into the places its corners leave (and 8 bytes that their
alignment may take) */
#define PAINTED_CACHE 70
#define PAINTED_CACHED_CORNER 36
#define PAINTED_TMEM 4096
/* the columns of a texture that a tile of the RDP can reach */
#define PAINTED_TILE 1024
/* the most corners a file's windows may have together */
#define PAINTED_CORNERS 64
/* a window whose corners go no farther before its plane is flat: an eye
behind the plane sees none of it (world units) */
#define PAINTED_BENT 0.2f

static float painted_dot(const float *a, const float *b)
{
	return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

/* a file's section, inside it and past the one before, which ends at *end:
count records of size bytes at offset (the renderer changes the indices in
place: nothing else may lie there) */
static int painted_section(uint32_t bytes, uint32_t *end, uint32_t offset, uint32_t count, uint32_t size)
{
	if ((offset & 15) || offset < *end || offset > bytes || count > (bytes - offset) / size)
		return 0;
	*end = offset + count * size;
	return 1;
}

/* whether a sky's file is a painted sky's, of any version (painted_sky_check
knows the one it reads), not a space map's (version 2) */
static int painted_sky_file(const uint8_t *file)
{
	return file[4] || file[5] != 2;
}

/* a space map's sky (version 2): the end of a part's body that is no planet's
(its corners, 20 bytes each, then its triangles, three corner numbers each,
filled up to 4 bytes), or NULL when the file ends before it, tiny3d cannot
hold its corners at once, or a triangle names a corner that is not there */
static __attribute__((cold)) const uint8_t *space_part_end(const uint8_t *body, const uint8_t *file_end,
	int vertex_count, int triangle_count)
{
	const uint8_t *triangles;
	int triangle_bytes = (triangle_count * 3 + 3) & ~3;

	if (vertex_count < 3 || vertex_count > PAINTED_CACHE || file_end - body < vertex_count * 20 + triangle_bytes)
		return NULL;
	triangles = body + vertex_count * 20;
	for (int k = 0; k < triangle_count * 3; k++)
	{
		if (triangles[k] >= vertex_count)
			return NULL;
	}
	return triangles + triangle_bytes;
}

/* whether a game with this many players here shows the sky; slow: on a machine
as slow as the N64 (n64_render_slow). An open map's, the one without windows,
only over the level's far hills: without them it would show where the level is
cut off */
static inline int painted_sky_shown(const struct painted_header *h, int players, int slow, int hills)
{
	return (h->window_count || hills) && (!h->few_players || players < 3 || !slow);
}

/* the file's header when all of it can be drawn as it is, or NULL (cold: once
a map, so small before fast) */
static __attribute__((cold)) const struct painted_header *painted_sky_check(const void *data, uint32_t bytes)
{
	const uint8_t *file = data;
	const struct painted_header *h = data;
	const struct painted_piece *piece;
	const struct painted_texture *texture;
	const struct painted_window *window;
	const uint16_t *numbers;
	const float *corners;
	uint32_t end = sizeof(*h), index_end = 0;

	if (bytes < sizeof(*h) || memcmp(h->magic, "H64K", 4) || h->version != 5 || !h->piece_count ||
		!painted_section(bytes, &end, h->pieces, h->piece_count, sizeof(*piece)) ||
		!painted_section(bytes, &end, h->textures, h->texture_count, sizeof(*texture)) ||
		!painted_section(bytes, &end, h->windows, h->window_count, sizeof(*window)) ||
		!painted_section(bytes, &end, h->corners, h->corner_count, 12) ||
		!painted_section(bytes, &end, h->numbers, h->number_count, 2) ||
		!painted_section(bytes, &end, h->vertices, h->vertex_bytes, 1) ||
		!painted_section(bytes, &end, h->indices, h->index_bytes, 1) ||
		!painted_section(bytes, &end, h->texels, 0, 1) || h->corner_count > PAINTED_CORNERS)
		return NULL;
	piece = (const struct painted_piece *)(file + h->pieces);
	for (int i = 0; i < h->piece_count; i++, piece++)
	{
		const uint16_t *index;
		int strip = 0;

		if (piece->texture < -1 || piece->texture >= h->texture_count || (piece->vertices & 31) ||
			(piece->indices & 7) || piece->vertex_count < 3 || piece->vertex_count > PAINTED_CACHE ||
			piece->outline_count < 3 || piece->outline_count > piece->vertex_count ||
			piece->index_count * 2 + 8 > (PAINTED_CACHE - piece->vertex_count) * PAINTED_CACHED_CORNER ||
			piece->vertices > h->vertex_bytes ||
			(piece->vertex_count + 1) / 2 * 32u > h->vertex_bytes - piece->vertices ||
			piece->indices < index_end || piece->indices > h->index_bytes ||
			piece->index_count * 2u > h->index_bytes - piece->indices)
			return NULL;
		index = (const uint16_t *)(file + h->indices + piece->indices);
		/* (strips: the top bit starts the next one. Each has a triangle:
		tiny3d finds the end of its indices from a strip's last two) */
		for (int k = 0; k < piece->index_count; k++, strip++)
		{
			if (index[k] & 0x8000)
			{
				if (strip < 3)
					return NULL;
				strip = 0;
			}
			if ((index[k] & 0x7FFF) >= piece->vertex_count)
				return NULL;
		}
		if (strip < 3)
			return NULL;
		index_end = piece->indices + piece->index_count * 2u;
	}
	texture = (const struct painted_texture *)(file + h->textures);
	for (int i = 0; i < h->texture_count; i++, texture++)
	{
		/* (whole bytes of a row, whole words of TMEM: that keeps the rows to
		512, its columns have the tile's own limit) */
		uint32_t row = ((texture->width / 2 + 7) & ~7);

		if ((!texture->picture && (texture->first || texture->width != texture->height ||
			(texture->width & (texture->width - 1)))) ||
			(texture->first & 1) || !texture->width || (texture->width & 1) || !texture->height ||
			(texture->stride & 7) || (texture->first + texture->width) / 2 > texture->stride || texture->stride > 1024 ||
			texture->first + texture->width > PAINTED_TILE || row * texture->height > PAINTED_TMEM ||
			(texture->texels & 7) || texture->texels > bytes - h->texels ||
			(uint32_t)texture->stride * texture->height > bytes - h->texels - texture->texels)
			return NULL;
	}
	window = (const struct painted_window *)(file + h->windows);
	numbers = (const uint16_t *)(file + h->numbers);
	corners = (const float *)(file + h->corners);
	for (int i = 0; i < h->window_count; i++, window++)
	{
		if (window->corner_count < 3 || window->corner + window->corner_count > h->number_count ||
			window->owner + window->owner_count > h->number_count)
			return NULL;
		for (int k = 0; k < window->corner_count; k++)
		{
			int c = numbers[window->corner + k];

			if (c >= h->corner_count ||
				!(painted_dot(corners + c * 3, window->plane) - window->plane[3] <= window->bent))
				return NULL;
		}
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
#define PAINTED_JOIN 8192
/* the plane the windows are cut at in front of the eye (world units) */
#define PAINTED_NEAR 0.05f
/* the level's corners are rounded to a 64th of a unit: a window's edge in the
picture may lie half of that an axis from its outline here (sqrt(3) / 128) */
#define PAINTED_GRAIN 0.013532f

/* (fminf and fmaxf are calls into the C library) */
static inline float painted_less(float a, float b)
{
	return a < b ? a : b;
}

static inline float painted_more(float a, float b)
{
	return a > b ? a : b;
}

/* a view's axes for the windows' corners: across and up in pixels at a unit
from the eye, and forward; the last of each brings the eye to 0. Then half
the view's size and a pixel, and how far past it a corner may lie at the
eye and still show by its grain; how far the grain moves an edge at the
view's sides, in pixels at a unit from the eye; and how far from the eye a
ray of the view may meet a window before the near plane. The last two grow
with the field of view: a ray in a wide view's corner goes 4 times as far as
it goes forward (110 degrees, widescreen, the first of three players) */
struct painted_axes
{
	float x[4], y[4], z[4];
	float half_x, half_y, slack_x, slack_y, grain_x, grain_y, reach;
};

static struct painted_axes painted_view_axes(const struct painted_view *v)
{
	struct painted_axes a = {.half_x = (v->x1 - v->x0) * 0.5f + 1.f, .half_y = (v->y1 - v->y0) * 0.5f + 1.f};
	float across = (v->x1 - v->x0) * 0.5f / v->scale_x, upright = (v->y1 - v->y0) * 0.5f / v->scale_y;

	for (int k = 0; k < 3; k++)
	{
		a.x[k] = v->right[k] * v->scale_x;
		a.y[k] = v->up[k] * v->scale_y;
		a.z[k] = v->forward[k];
	}
	a.x[3] = -painted_dot(a.x, v->eye);
	a.y[3] = -painted_dot(a.y, v->eye);
	a.z[3] = -painted_dot(a.z, v->eye);
	a.slack_x = PAINTED_GRAIN * (v->scale_x + a.half_x);
	a.slack_y = PAINTED_GRAIN * (v->scale_y + a.half_y);
	across = 1.f + across * across;
	upright *= upright;
	a.grain_x = PAINTED_GRAIN * v->scale_x * sqrtf(across);
	a.grain_y = PAINTED_GRAIN * v->scale_y * sqrtf(1.f + upright);
	a.reach = PAINTED_NEAR * sqrtf(across + upright) + PAINTED_GRAIN;
	return a;
}

/* a window's corner in a view: its place in the picture from the view's
middle, right and down, one over its distance, and the view's sides it lies
past (a bit each). One behind the near plane: its place by painted_axes as
it is. A line of the data cache each: the caches are cold here */
struct painted_corner
{
	float right, down, near;
	int outside;
};

#define PAINTED_BEHIND 16

static void painted_corner_place(const float *corner, const struct painted_axes *a, struct painted_corner *c)
{
	float x = painted_dot(corner, a->x) + a->x[3], y = painted_dot(corner, a->y) + a->y[3];
	float z = painted_dot(corner, a->z) + a->z[3];
	float edge_x = z * a->half_x + a->slack_x, edge_y = z * a->half_y + a->slack_y;

	c->outside = (x > edge_x) | (-x > edge_x) << 1 | (y > edge_y) << 2 | (-y > edge_y) << 3;
	if (z < PAINTED_NEAR)
	{
		c->outside |= PAINTED_BEHIND;
		c->right = x;
		c->down = -y;
		c->near = z;
	}
	else
	{
		c->near = 1.f / z;
		c->right = x * c->near;
		c->down = -y * c->near;
	}
}

/* an eye near a window's plane (away from it, and the view's reach): 1 when a
ray of the view may meet the window before the near plane, 0 when none does.
Halo's cameras behind a vehicle or a body stop 0.02 units before a surface,
and an opening is one; a wide view meets one 0.1 units off. (cold: seldom
asked) */
static __attribute__((cold, noinline)) int painted_window_close(const struct painted_window *w,
	const uint16_t *numbers, const float *corners, float away, const struct painted_view *v, float reach)
{
	const float *n = w->plane;
	float across, upright;

	/* (the eye beside the window: farther from it along an axis than such a
	ray goes) */
	for (int k = 0; k < 3; k++)
	{
		float low = 1e9f, high = -1e9f;

		for (int i = 0; i < w->corner_count; i++)
		{
			low = painted_less(low, corners[numbers[i] * 3 + k]);
			high = painted_more(high, corners[numbers[i] * 3 + k]);
		}
		if (v->eye[k] < low - reach || v->eye[k] > high + reach)
			return 0;
	}
	/* (how fast the view's steepest ray goes at the plane) */
	across = fabsf(painted_dot(n, v->right)) * (v->x1 - v->x0) / v->scale_x;
	upright = fabsf(painted_dot(n, v->up)) * (v->y1 - v->y0) / v->scale_y;
	return away - w->bent < PAINTED_NEAR * ((across + upright) * 0.5f - painted_dot(n, v->forward)) + PAINTED_GRAIN;
}

/* a window's box in a view, of its corners' places (close: the whole view, if
any of it is there); 0 when it shows nothing */
static int painted_window_box(const struct painted_window *w, const uint16_t *numbers,
	const struct painted_corner *corners, const struct painted_view *v, const struct painted_axes *a, int close,
	struct painted_box *box)
{
	float low_x = 1e9f, low_y = 1e9f, high_x = -1e9f, high_y = -1e9f, closest = 0.f, margin;
	float center_x = (v->x0 + v->x1) * 0.5f, center_y = (v->y0 + v->y1) * 0.5f;
	int x0, y0, x1, y1, outside = 31, behind = 0;

	/* all its corners past one side of the view, or behind the near plane */
	for (int i = 0; i < w->corner_count; i++)
	{
		outside &= corners[numbers[i]].outside;
		behind |= corners[numbers[i]].outside;
	}
	if (outside & (close ? 15 : 31))
		return 0;
	if (close)
	{
		*box = (struct painted_box){(short)v->x0, (short)v->y0, (short)v->x1, (short)v->y1};
		return 1;
	}
	/* its corners in front of the near plane */
	for (int i = 0; i < w->corner_count; i++)
	{
		const struct painted_corner *c = &corners[numbers[i]];

		if (c->outside & PAINTED_BEHIND)
			continue;
		low_x = painted_less(low_x, c->right);
		high_x = painted_more(high_x, c->right);
		low_y = painted_less(low_y, c->down);
		high_y = painted_more(high_y, c->down);
		closest = painted_more(closest, c->near);
	}
	/* and where the lines from these to the ones behind it cross it (its
	edges are among them) */
	if (behind & PAINTED_BEHIND)
		closest = 1.f / PAINTED_NEAR;
	for (int i = 0; i < w->corner_count && (behind & PAINTED_BEHIND); i++)
	{
		const struct painted_corner *b = &corners[numbers[i]];
		float side_x = b->near * a->half_x, side_y = b->near * a->half_y;

		/* (one behind the eye takes the box only toward the sides of the
		view that it lies past: often it is there already) */
		if (!(b->outside & PAINTED_BEHIND) || (b->near <= 0.f &&
			(b->right <= side_x || high_x >= a->half_x) && (-b->right <= side_x || low_x <= -a->half_x) &&
			(b->down <= side_y || high_y >= a->half_y) && (-b->down <= side_y || low_y <= -a->half_y)))
			continue;
		for (int k = 0; k < w->corner_count; k++)
		{
			const struct painted_corner *c = &corners[numbers[k]];
			float z, f, right, down;

			if (c->outside & PAINTED_BEHIND)
				continue;
			z = 1.f / c->near;
			f = (z - PAINTED_NEAR) / (z - b->near);
			right = (c->right * z + (b->right - c->right * z) * f) * closest;
			down = (c->down * z + (b->down - c->down * z) * f) * closest;
			low_x = painted_less(low_x, right);
			high_x = painted_more(high_x, right);
			low_y = painted_less(low_y, down);
			high_y = painted_more(high_y, down);
		}
	}
	/* (cut to the view as floats: a near edge is far outside a short) */
	margin = 1.f + a->grain_x * closest;
	low_x = painted_more(center_x + low_x - margin, (float)v->x0);
	high_x = painted_less(center_x + high_x + margin, (float)v->x1);
	margin = 1.f + a->grain_y * closest;
	low_y = painted_more(center_y + low_y - margin, (float)v->y0);
	high_y = painted_less(center_y + high_y + margin, (float)v->y1);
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

/* ---------- how low an open map's sky is seen (a part of its horizon's file:
tools/n64/level_horizon.py, level_horizon/horizon.c put_skyline)

By block of the places where eyes are, 16 x 16 units and 1 high: in each
sixteenth of the compass, from east to north on, the height that the hills
hide the sky under. So the sky is not painted behind them */
struct painted_skyline
{
	/* the first column of blocks, west and south, and how many there are */
	int16_t low[2];
	uint16_t count[2];
	/* west to east, then south to north: a column's lowest block (from
	height 0), and the first block past it of all columns' together. After
	them 8 bytes a block, 4 bits a sector: its row (painted_heights) */
	struct painted_column
	{
		int16_t low;
		uint16_t end;
	} columns[];
};

#define PAINTED_BLOCK 16.f
#define PAINTED_SECTORS 16
/* sine and cosine of the rows' heights: 0, 1, 2, 3, 4, 5.5, 7, 9, 11, 14, 18,
23, 30, 38 and 48 degrees (0: down to the horizon, where Halo's sky ends; the
last row: no sky is seen) */
static const float painted_heights[15][2] = {
	{0.f, 1.f}, {0.017452f, 0.999848f}, {0.034899f, 0.999391f}, {0.052336f, 0.998630f},
	{0.069756f, 0.997564f}, {0.095846f, 0.995396f}, {0.121869f, 0.992546f}, {0.156434f, 0.987688f},
	{0.190809f, 0.981627f}, {0.241922f, 0.970296f}, {0.309017f, 0.951057f}, {0.390731f, 0.920505f},
	{0.500000f, 0.866025f}, {0.615661f, 0.788011f}, {0.743145f, 0.669131f}
};

/* whether all of a skyline is there */
static __attribute__((cold)) int painted_skyline_check(const struct painted_skyline *s, uint32_t bytes)
{
	uint32_t columns = bytes < sizeof(*s) ? 0 : (uint32_t)s->count[0] * s->count[1], end = 0;

	if (!columns || columns > (bytes - sizeof(*s)) / sizeof(s->columns[0]))
		return 0;
	for (uint32_t i = 0; i < columns; i++)
	{
		if (s->columns[i].end < end)
			return 0;
		end = s->columns[i].end;
	}
	return end * (PAINTED_SECTORS / 2) <= bytes - sizeof(*s) - columns * sizeof(s->columns[0]);
}

/* the rows seen from a place, or NULL (nobody was thought to be there: the
sky down to the horizon) */
static const uint8_t *painted_skyline_rows(const struct painted_skyline *s, const float *eye)
{
	int x = (int)floorf(eye[0] / PAINTED_BLOCK) - s->low[0], y = (int)floorf(eye[1] / PAINTED_BLOCK) - s->low[1];
	int column = x + s->count[0] * y, block;

	if (x < 0 || y < 0 || x >= s->count[0] || y >= s->count[1])
		return NULL;
	block = (int)floorf(eye[2]) - s->columns[column].low;
	if (block < 0 || (block += column ? s->columns[column - 1].end : 0) >= s->columns[column].end)
		return NULL;
	return (const uint8_t *)&s->columns[s->count[0] * s->count[1]] + block * (PAINTED_SECTORS / 2);
}

/* the rows of a view that may show the sky: from its first down to this one */
static int painted_skyline_bottom(const uint8_t *rows, const struct painted_view *v)
{
	float across = (v->x1 - v->x0) * 0.5f / v->scale_x, upright = (v->y1 - v->y0) * 0.5f / v->scale_y;
	float level = v->up[2], rise = v->forward[2];
	/* (the least that a direction in the view goes forward on the level) */
	float least = level - upright * fabsf(rise), low = 1e9f, reach, turn, bottom;
	const float sector = 6.2831853f / PAINTED_SECTORS;

	/* (a view on its side, or one that nears the point overhead) */
	if (fabsf(v->right[2]) > 0.002f || least < 0.15f)
		return v->y1;
	reach = atan2f(across, least);
	turn = atan2f(v->forward[1], v->forward[0]);
	for (int i = (int)floorf((turn - reach) / sector); i * sector <= turn + reach; i++)
	{
		int s = i & (PAINTED_SECTORS - 1), row = !rows ? 0 : s & 1 ? rows[s >> 1] & 15 : rows[s >> 1] >> 4;
		float beside, near, ahead;

		if (row == 15)
			continue;
		/* (of a height all round, what is nearest to straight ahead lies
		lowest in the picture) */
		beside = painted_more(painted_more(i * sector - turn, turn - (i + 1) * sector), 0.f);
		near = painted_heights[row][1] * cosf(beside);
		ahead = near * level + painted_heights[row][0] * rise;
		if (ahead > 0.01f)
			low = painted_less(low, (painted_heights[row][0] * level - near * rise) / ahead);
	}
	bottom = (v->y0 + v->y1) * 0.5f - low * v->scale_y + 1.f;
	return bottom <= v->y0 ? v->y0 : bottom >= v->y1 ? v->y1 : (int)bottom + 1;
}

/* an open map's box: the view down to its skyline, or to the horizon; 0 when
it shows no sky */
static int painted_open_box(const struct painted_skyline *skyline, const struct painted_view *v,
	struct painted_box *box)
{
	*box = (struct painted_box){(short)v->x0, (short)v->y0, (short)v->x1,
		(short)painted_skyline_bottom(skyline ? painted_skyline_rows(skyline, v->eye) : NULL, v)};
	return box->y1 > v->y0;
}

/* the boxes of a view that show the sky, and their count: a window's each,
those that are cheaper as one joined */
static int painted_sky_boxes(const struct painted_header *h, const struct painted_view *v,
	struct painted_box boxes[PAINTED_BOXES])
{
	const uint8_t *file = (const uint8_t *)h;
	const struct painted_window *w = (const struct painted_window *)(file + h->windows);
	const float *corners = (const float *)(file + h->corners);
	const uint16_t *numbers = (const uint16_t *)(file + h->numbers);
	const struct painted_box whole = {(short)v->x0, (short)v->y0, (short)v->x1, (short)v->y1};
	struct painted_axes axes;
	struct painted_corner places[PAINTED_CORNERS] __attribute__((aligned(16)));
	uint8_t placed[PAINTED_CORNERS] = {0};
	int count = 0;

	axes = painted_view_axes(v);
	for (int i = 0; i < h->window_count; i++, w++)
	{
		const uint16_t *outline = numbers + w->corner;
		int seen = !v->clusters || !w->owner_count, close;
		struct painted_box box;
		float away;

		for (int k = 0; k < w->owner_count && !seen; k++)
		{
			int c = numbers[w->owner + k];

			seen = c >= v->cluster_count || (v->clusters[c >> 5] & (1UL << (c & 31)));
		}
		if (!seen)
			continue;
		/* (or seen from its back) */
		away = painted_dot(v->eye, w->plane) - w->plane[3];
		if (away < 0.f && w->bent <= PAINTED_BENT)
			continue;
		/* (each corner once, however many windows share it) */
		for (int k = 0; k < w->corner_count; k++)
		{
			int c = outline[k];

			if (!placed[c])
				painted_corner_place(corners + c * 3, &axes, &places[c]);
			placed[c] = 1;
		}
		close = away < axes.reach + w->bent && painted_window_close(w, outline, corners, away, v, axes.reach);
		if (!painted_window_box(w, outline, places, v, &axes, close, &box))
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
		/* (the rest would join it) */
		if (painted_box_area(&box) == painted_box_area(&whole))
		{
			boxes[0] = box;
			return 1;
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

/* a box's four sides as planes through the eye (n: x . n is not under 0 for a
direction inside; not unit vectors), the box wider by some pixels all round */
static void painted_box_sides(const struct painted_view *v, const struct painted_box *b, float wider,
	float sides[4][4])
{
	float center_x = (v->x0 + v->x1) * 0.5f, center_y = (v->y0 + v->y1) * 0.5f;

	for (int k = 0; k < 3; k++)
	{
		sides[0][k] = v->right[k] * v->scale_x + v->forward[k] * (center_x - b->x0 + wider);
		sides[1][k] = v->forward[k] * (b->x1 - center_x + wider) - v->right[k] * v->scale_x;
		sides[2][k] = v->forward[k] * (center_y - b->y0 + wider) - v->up[k] * v->scale_y;
		sides[3][k] = v->up[k] * v->scale_y + v->forward[k] * (b->y1 - center_y + wider);
	}
}

/* whether a piece lies past one side of a box: all its outline's corners do
(tiny3d's: two in 32 bytes, their places first). The cones leave out most
pieces for less; of those they let through this leaves out four in ten */
static int painted_piece_beside(const int16_t *corners, int count, float sides[4][4])
{
	for (int i = 0; i < 4; i++)
	{
		int k = 0;

		while (k < count)
		{
			const int16_t *c = corners + (k >> 1) * 16 + (k & 1) * 4;

			if (c[0] * sides[i][0] + c[1] * sides[i][1] + c[2] * sides[i][2] >= 0.f)
				break;
			k++;
		}
		if (k == count)
			return 1;
	}
	return 0;
}

/* four planes about the part of the view that holds all of its boxes (n, w:
x . n + w is not under 0 inside; not unit vectors), of positions in world
units x scale */
static void painted_boxes_planes(const struct painted_view *v, const struct painted_box *b, int count, float scale,
	float planes[4][4])
{
	struct painted_box all = b[0];

	for (int i = 1; i < count; i++)
		all = painted_box_both(&all, &b[i]);
	painted_box_sides(v, &all, 0.f, planes);
	for (int i = 0; i < 4; i++)
		planes[i][3] = -painted_dot(planes[i], v->eye) * scale;
}

/* the cone about the eye that holds a box: axis, cosine, and the sine */
static void painted_box_cone(const struct painted_view *v, const struct painted_box *b, float cone[5])
{
	float x0 = (b->x0 - (v->x0 + v->x1) * 0.5f) / v->scale_x, x1 = (b->x1 - (v->x0 + v->x1) * 0.5f) / v->scale_x;
	float y0 = ((v->y0 + v->y1) * 0.5f - b->y0) / v->scale_y, y1 = ((v->y0 + v->y1) * 0.5f - b->y1) / v->scale_y;
	float x = (x0 + x1) * 0.5f, y = (y0 + y1) * 0.5f, n;

	/* (in a wide view a box's middle can lie over 90 degrees from its
	farthest corner, and such a cone does not hold the box: then the cone
	about the view's middle, which is always under 90) */
	if (x * x + y * y + 1.f <= (fabsf(x) * (x1 - x0) + fabsf(y) * (y0 - y1)) * 0.5f)
		x = y = 0.f;
	n = 1.f / sqrtf(x * x + y * y + 1.f);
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
between their axes under their half angles together, and a little (up to half a
pixel in a view without a zoom: painted_piece_beside looks closer) */
static int painted_cones_meet(const float piece[4], const float box[5])
{
	float sine = sqrtf(painted_more(0.f, 1.f - piece[3] * piece[3]));

	return painted_dot(piece, box) >= piece[3] * box[3] - sine * box[4] - 2e-3f;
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
