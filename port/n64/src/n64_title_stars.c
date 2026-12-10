/*
N64_TITLE_STARS.C

The title's stars (ui/stars.bin, tools/n64/ui.py export_stars): a module,
rom:/titlestars.dso (tools/n64_build.py), loaded by the menu (n64_menu.c)
with the title's scene and given back with it, before a map loads. Its code
and the stars are memory only while the title shows.

Halo's title sky adds a star field to its nebula: a star mask times a star
map tiled 16 x 10 times round the sphere, about 1.9 of its texels a pixel.
Here the brightest of those stars (about 300 a screen) are points: each a
3x4-pixel rectangle of a tiny texture, one texel wide and two tall (a star in
both fields of the interlaced picture), filtered, so that a star between
pixels spreads its light over two columns and three rows and slides with the
sky without stepping. Its brightness is the blend's alpha (white x alpha +
the sky x (1 - alpha): it cannot overflow, as the RDP's adding blend would),
one of a few levels: the texture holds a star for each level, four texels
apart, and a rectangle starts at its level's. Each rectangle goes to the RDP
as one command written straight to the queue (the syncs rdpq would add are
made around them), which keeps the CPU's cost a star small.
The file holds the stars by cell of a cube about the eye, then by level. A
frame tests the cells against the view; for each cell in view it projects
the cell's middle exactly and takes the stars' places from there with an
affine map in 16.16 pixels (two multiply-adds a coordinate, no divide: the
CPU's cost per star). The view and the renderer's state come from the
program's calls for its drawn geometry (n64_render_dynamic_view and
n64_render_dynamic_begin, n64_render.c).
*/

/* (a module is compiled for size, -Os; this one for speed, all of it and
the headers' inline functions with it: a function of its own at -O2 could
not inline them, and its stars took about 0.16 ms more a frame in the
emulator (ares) with 342 in view) */
#pragma GCC optimize("O2")

#include <libdragon.h>
#include <malloc.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "n64.h"

#define STAR_GRID_MAXIMUM 16

static struct
{
	uint8_t *data;
	int count, levels, grid, cells;
	const uint8_t *alphas, *counts, *places;
	/* each cell's first star (its index); the largest angle from a cell's
	middle to its corners */
	uint16_t *starts;
	float cell_reach;
	/* (the view's widened tangents, kept while its scale and shape stay:
	the title's do) */
	float view_scale, view_x_scale, view_width, view_height, tangents[4];
	surface_t dots;
	rspq_block_t *block;
} title_stars;

static void stars_free(void)
{
	if (title_stars.block)
	{
		rspq_wait();
		rspq_block_free(title_stars.block);
	}
	if (title_stars.dots.buffer)
		surface_free(&title_stars.dots);
	free(title_stars.data);
	free(title_stars.starts);
	memset(&title_stars, 0, sizeof(title_stars));
}

/* a direction from a cell and a place in it (0-1 a side); (a cube face:
axis = cell / (grid x grid x 2), sign +1 for even faces) */
static void title_star_direction(int cell, float a, float b, float d[3])
{
	int g = title_stars.grid, face = cell / (g * g), j = (cell / g) % g, i = cell % g;
	int axis = face / 2;

	d[axis] = face % 2 ? -1.f : 1.f;
	d[(axis + 1) % 3] = (i + a) * 2.f / g - 1.f;
	d[(axis + 2) % 3] = (j + b) * 2.f / g - 1.f;
}

static int stars_load(const char *path)
{
	FILE *file;
	long size;

	stars_free();
	if (!(file = fopen(path, "rb")))
		return 0;
	fseek(file, 0, SEEK_END);
	size = ftell(file);
	fseek(file, 0, SEEK_SET);
	title_stars.data = size > 8 ? malloc(size) : NULL;
	if (!title_stars.data || fread(title_stars.data, 1, size, file) != (size_t)size)
	{
		fclose(file);
		stars_free();
		return 0;
	}
	fclose(file);
	{
		uint8_t *p = title_stars.data;
		int count = (p[4] << 8) | p[5], levels = p[6], grid = p[7], cells = 6 * grid * grid;

		if (memcmp(p, "H64T", 4) || grid < 2 || grid > STAR_GRID_MAXIMUM || (grid & 1) ||
			size < 8 + levels + (long)levels * cells + 2L * count)
		{
			stars_free();
			return 0;
		}
		title_stars.count = count;
		title_stars.levels = levels;
		title_stars.grid = grid;
		title_stars.cells = cells;
		title_stars.alphas = p + 8;
		title_stars.counts = p + 8 + levels;
		title_stars.places = p + 8 + levels + levels * cells;
	}
	title_stars.starts = malloc(sizeof(uint16_t) * title_stars.cells);
	title_stars.dots = title_stars.levels <= 8 ? surface_alloc(FMT_I8, 32, 4) : (surface_t){0};
	if (!title_stars.starts || !title_stars.dots.buffer)
	{
		stars_free();
		return 0;
	}
	title_stars.cell_reach = 0.f;
	for (int c = 0, first = 0; c < title_stars.cells; c++)
	{
		float m[3], length;

		title_stars.starts[c] = (uint16_t)first;
		for (int level = 0; level < title_stars.levels; level++)
			first += title_stars.counts[c * title_stars.levels + level];
		title_star_direction(c, 0.5f, 0.5f, m);
		length = sqrtf(m[0] * m[0] + m[1] * m[1] + m[2] * m[2]);
		for (int corner = 0; corner < 4; corner++)
		{
			float d[3], cosine;

			title_star_direction(c, (float)(corner & 1), (float)(corner >> 1), d);
			cosine = (m[0] * d[0] + m[1] * d[1] + m[2] * d[2]) / (length * sqrtf(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]));
			title_stars.cell_reach = fmaxf(title_stars.cell_reach, acosf(fminf(1.f, cosine)));
		}
	}
	/* the stars: a level's at texels (4 x level + 1, 1) and (4 x level + 1,
	2) of a 32x4, its brightness, the rest dark (the filter's neighbours,
	repeating); the surface is uncached memory */
	{
		uint8_t *texel = title_stars.dots.buffer;

		memset(texel, 0, title_stars.dots.stride * 4);
		for (int level = 0; level < title_stars.levels; level++)
		{
			texel[1 * title_stars.dots.stride + 4 * level + 1] = title_stars.alphas[level];
			texel[2 * title_stars.dots.stride + 4 * level + 1] = title_stars.alphas[level];
		}
	}
	rspq_block_begin();
	rdpq_set_mode_standard();
	rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, PRIM), (TEX0, 0, PRIM, 0)));
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_mode_filter(FILTER_BILINEAR);
	rdpq_set_prim_color(RGBA32(0xFF, 0xFF, 0xFF, 0xFF));
	rdpq_tex_upload(TILE0, &title_stars.dots, &(rdpq_texparms_t){.s.repeats = REPEAT_INFINITE,
		.t.repeats = REPEAT_INFINITE});
	title_stars.block = rspq_block_end();
	return title_stars.count;
}

static int stars_draw(void)
{
	struct n64_particle_view view;
	unsigned long fog, frame;
	int drawn = 0, x0, y0, width, height, g;
	const float *right, *up, *forward;
	float fh, fv, cx, cy, tx, ty, bx, by, unit;

	if (!title_stars.block || !n64_render_dynamic_view(&view, &fog, &frame))
		return 0;
	right = view.right;
	up = view.up;
	forward = view.forward;
	x0 = (int)view.x0;
	y0 = (int)view.y0;
	width = (int)view.x1 - x0;
	height = (int)view.y1 - y0;
	/* (pixels a unit at a unit's distance: up the view, and across, as wide
	as a pixel shows) */
	fv = view.pixels_per_unit;
	fh = fv * view.x_scale;
	cx = view.center_x;
	cy = view.center_y;
	/* (a cell is in view when its middle is within the view widened on
	each side by the cell's reach: the tangents of those widened angles; the
	same for a block of 2x2 cells, tested first, with twice the reach) */
	if (fv != title_stars.view_scale || view.x_scale != title_stars.view_x_scale ||
		width != title_stars.view_width || height != title_stars.view_height)
	{
		float th = width * 0.5f / fh, tv = height * 0.5f / fv;

		title_stars.view_scale = fv;
		title_stars.view_x_scale = view.x_scale;
		title_stars.view_width = width;
		title_stars.view_height = height;
		title_stars.tangents[0] = tanf(fminf(1.5f, atanf(th) + title_stars.cell_reach));
		title_stars.tangents[1] = tanf(fminf(1.5f, atanf(tv) + title_stars.cell_reach));
		title_stars.tangents[2] = tanf(fminf(1.5f, atanf(th) + 2.f * title_stars.cell_reach));
		title_stars.tangents[3] = tanf(fminf(1.5f, atanf(tv) + 2.f * title_stars.cell_reach));
	}
	tx = title_stars.tangents[0];
	ty = title_stars.tangents[1];
	bx = title_stars.tangents[2];
	by = title_stars.tangents[3];
	g = title_stars.grid;
	unit = 2.f / g;
	/* the sky's batches drawn first (queued), then the stars over it; the
	next model batch sets its mode and texture again */
	n64_render_dynamic_begin();
	rspq_block_run(title_stars.block);
	for (int face = 0; face < 6; face++)
	{
		int axis = face / 2, k1 = (axis + 1) % 3, k2 = (axis + 2) % 3;
		float sign = face % 2 ? -1.f : 1.f;
		/* (the face's middle and its two axes, in the view's axes; a step,
		1 / 256 of a cell, along each) */
		float FX = sign * right[axis], FY = sign * up[axis], FZ = sign * forward[axis];
		float XA = right[k1] * unit, YA = up[k1] * unit, ZA = forward[k1] * unit;
		float XB = right[k2] * unit, YB = up[k2] * unit, ZB = forward[k2] * unit;

		/* (blocks of 2x2 cells first: a block out of view skips its four
		cells; a block's middle is the corner its cells share) */
		for (int block = 0; block < (g / 2) * (g / 2); block++)
		{
			int ib = 2 * (block % (g / 2)), jb = 2 * (block / (g / 2));
			float mu = ib + 1 - g * 0.5f, mv = jb + 1 - g * 0.5f;
			float X = FX + mu * XA + mv * XB, Y = FY + mu * YA + mv * YB, Z = FZ + mu * ZA + mv * ZB;

			if (Z <= 0.f || fabsf(X) > Z * bx || fabsf(Y) > Z * by)
				continue;
			for (int quarter = 0; quarter < 4; quarter++)
			{
				int i = ib + (quarter & 1), j = jb + (quarter >> 1), cell = (face * g + j) * g + i;
				float u = (i + 0.5f) - g * 0.5f, v = (j + 0.5f) - g * 0.5f, iz;
				int32_t px, py, pxa, pxb, pya, pyb;
				const uint8_t *count, *star;

				X = FX + u * XA + v * XB;
				Y = FY + u * YA + v * YB;
				Z = FZ + u * ZA + v * ZB;
				if (Z <= 0.f || fabsf(X) > Z * tx || fabsf(Y) > Z * ty)
					continue;
				count = title_stars.counts + cell * title_stars.levels;
				star = title_stars.places + 2 * title_stars.starts[cell];
				/* the cell as an affine map from a star's steps (from the
				cell's middle) to the screen, in 16.16 pixels: the middle's
				place and the place's change a step, from the exact
				projection at the middle (the perspective's curvature over
				the cell's ~10 degrees: measured offline, a star is off by
				1.2 to 1.6 pixels at the median, about 8 at the most, near
				the screen's corners). sx = cx + X / Z x fh: d(X / Z) = (dX
				- X dZ / Z) / Z */
				iz = 1.f / Z;
				px = (int32_t)((cx + X * iz * fh) * 65536.f);
				py = (int32_t)((cy - Y * iz * fv) * 65536.f);
				pxa = (int32_t)((XA - X * ZA * iz) * iz * fh * (65536.f / 256.f));
				pxb = (int32_t)((XB - X * ZB * iz) * iz * fh * (65536.f / 256.f));
				pya = (int32_t)(-(YA - Y * ZA * iz) * iz * fv * (65536.f / 256.f));
				pyb = (int32_t)(-(YB - Y * ZB * iz) * iz * fv * (65536.f / 256.f));
				/* (a step's middle: a + 0.5 - 128) */
				px += (pxa + pxb) >> 1;
				py += (pya + pyb) >> 1;
				for (int level = 0; level < title_stars.levels; level++)
				{
					for (int n = 0; n < count[level]; n++, star += 2)
					{
						int32_t a = (int32_t)star[0] - 128, b = (int32_t)star[1] - 128;
						int32_t sx = px + a * pxa + b * pxb, sy = py + a * pya + b * pyb;
						/* (pixel centres at +0.5: the rectangle from one
						pixel left of the star's pixel, three across, four
						down) */
						int left = ((sx - 0x8000) >> 16) - 1, top = ((sy - 0x8000) >> 16) - 1;

						if (left < x0 || top < y0 || left + 3 > x0 + width || top + 4 > y0 + height)
							continue;
						/* (pixel left takes texel column 4 x level + 1 - the
						star's offset from its pixel: the bright column on
						the star's middle; rows likewise, between the two
						bright rows; x, y in 10.2, s, t in 10.5, steps 1.0 in
						5.10: rdpq's own encoding of TEXTURE_RECTANGLE in the
						one-cycle mode) */
						rspq_write(RDPQ_OVL_ID, RDPQ_CMD_TEXTURE_RECTANGLE,
							((uint32_t)(left + 3) << 14) | ((uint32_t)(top + 4) << 2),
							(TILE0 << 24) | ((uint32_t)left << 14) | ((uint32_t)top << 2),
							((uint32_t)((4 * level + 1) * 32 - ((sx - 0x8000 - (left << 16)) >> 11)) << 16) |
							((uint32_t)(48 - ((sy - 0x8000 - (top << 16)) >> 11)) & 0xFFFF),
							(1u << 26) | (1u << 10));
						drawn++;
					}
				}
			}
		}
	}
	/* (the syncs rdpq would have made after these rectangles: before the
	next mode, tile or texture load) */
	rdpq_sync_pipe();
	rdpq_sync_tile();
	rdpq_sync_load();
	return drawn;
}

const struct n64_title_stars_entries n64_title_stars_entries = {
	.load = stars_load,
	.free = stars_free,
	.draw = stars_draw,
};
