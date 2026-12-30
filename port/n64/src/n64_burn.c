/*
N64_BURN.C

The orange edge of a player who burns: whoever is hurt by fire (damage of
Halo's category "flame": the Xbox maps' explosion at a flame's end, the PC
version's flame) sees it round their own view, under the HUD, though the fire is
beside or behind them. The game says which player was hurt (n64_burn_hit, from
source/objects/damage.c); the edge comes in 0.07 s, or up to half a second
later where another such picture has just come, stays as it is while the hits
go on (n64_burn.h: they never make it pulse), and is normally gone 0.4 s after
the last; its fade pauses where another such picture comes meanwhile, and one
that came late fades then. The Xbox maps' flame never sticks to anybody; the
PC version's does, for some seconds, and hurts now and then: the edge stays
until the last one on the player is out (n64_burn_keep). Halo's data asks for
a flash of the whole screen at each hit, 15 a second: that is not drawn here,
and must not be: a danger for people with photosensitive epilepsy.

Each side is a strip that is whole at the view's edge and clear towards its
middle, from one 16x16 picture of a corner. The RDP's time goes by the pixels
it blends, so the strip is 10 pixels wide in a whole view of the 320x240
display, 7 in a split one, and in a display with more pixels a band that hides
what is under it (its pixels are written, not blended: a fraction of the time)
takes the outer half.
*/

#include <libdragon.h>
#include <math.h>
#include <string.h>

#include "n64.h"
#include "n64_burn.h"

#define PLAYERS 4
/* the picture: I4, a corner of the view, its first row and column the view's
edge; its last row and column the strips' (their strength from the edge to
nothing) */
#define SIDE 16

static struct
{
	struct n64_burn burn;
	uint8_t live;
} players[PLAYERS];
/* (any of them live) */
static int burning;
static uint8_t corner[SIDE * SIDE / 2] __attribute__((aligned(16)));

void n64_burn_hit(int local_player)
{
	if (local_player < 0 || local_player >= PLAYERS)
		return;
	n64_burn_strike(&players[local_player].burn, &n64_burn_gate);
	players[local_player].live = 1;
	burning = 1;
}

/* they still burn: only what shows already goes on */
void n64_burn_keep(int local_player)
{
	if (local_player >= 0 && local_player < PLAYERS)
		n64_burn_keep_on(&players[local_player].burn);
}

void n64_burn_reset(void)
{
	memset(players, 0, sizeof(players));
	burning = 0;
}

void n64_burn_update(float dt)
{
	if (!burning)
		return;
	burning = 0;
	for (int i = 0; i < PLAYERS; i++)
	{
		if (!players[i].live)
			continue;
		players[i].live = (uint8_t)n64_burn_step(&players[i].burn, &n64_burn_gate, dt);
		burning |= players[i].live;
	}
}

/* the corner's picture, at its first use: round, as strong as far from its
inner corner */
static __attribute__((cold, noinline)) void make_corner(void)
{
	for (int t = 0; t < SIDE; t++)
		for (int s = 0; s < SIDE; s++)
		{
			float x = SIDE - 1 - s, y = SIDE - 1 - t, r = sqrtf(x * x + y * y) * (1.f / (SIDE - 1));

			corner[(t * SIDE + s) / 2] |= (int)(n64_min_f(r * sqrtf(r), 1.f) * 15.f + 0.5f) << (s & 1 ? 0 : 4);
		}
	data_cache_hit_writeback(corner, sizeof(corner));
}

void n64_burn_edge_draw(int local_player, int x0, int y0, int x1, int y1)
{
	float level, scale_x, scale_y, fine, step_x, step_y;
	int inset, whole, wide, tall;

	if (!burning || local_player < 0 || local_player >= PLAYERS || (level = players[local_player].burn.level) <= 0.f)
		return;
	/* (the 3D done, and as wide as it is shown) */
	n64_render_flush();
	if (!corner[0])
		make_corner();
	/* (the display's pixels for one of the 320x240 display's) */
	scale_x = 2.f * n64_render_layout_scale_x();
	scale_y = 2.f * n64_render_layout_scale_y();
	fine = scale_x * scale_y;
	whole = y1 - y0 > 180.f * scale_y;
	inset = n64_hud_inset();
	x0 += (int)(inset * scale_x);
	x1 -= (int)(inset * scale_x);
	y0 += (int)(inset * scale_y);
	y1 -= (int)(inset * scale_y);
	if (fine > 1.5f)
	{
		/* the band, thinner as the edge fades: half the edge's width */
		tall = whole ? 5 : 4;
		wide = (int)(tall * scale_x / scale_y + 0.5f);
		int band_x = (int)(wide * level + 0.5f), band_y = (int)(tall * level + 0.5f);

		if (band_x > 0 && band_y > 0)
		{
			rdpq_sync_pipe();
			rdpq_set_mode_fill(RGBA32(N64_BURN_RED * N64_BURN_STRENGTH / 255,
				N64_BURN_GREEN * N64_BURN_STRENGTH / 255, N64_BURN_BLUE * N64_BURN_STRENGTH / 255, 255));
			rdpq_fill_rectangle(x0, y0, x1, y0 + band_y);
			rdpq_fill_rectangle(x0, y1 - band_y, x1, y1);
			rdpq_fill_rectangle(x0, y0 + band_y, x0 + band_x, y1 - band_y);
			rdpq_fill_rectangle(x1 - band_x, y0 + band_y, x1, y1 - band_y);
			x0 += band_x;
			x1 -= band_x;
			y0 += band_y;
			y1 -= band_y;
		}
	}
	else
		wide = tall = whole ? 10 : 7;
	rdpq_sync_pipe();
	rdpq_mode_begin();
	rdpq_set_mode_standard();
	rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, PRIM), (TEX0, 0, PRIM, 0)));
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_mode_filter(FILTER_BILINEAR);
	rdpq_mode_end();
	/* (as RGBA16, which a block of texels loads as; the general upload took
	longer than the eight strips) */
	rdpq_set_texture_image_raw(0, PhysicalAddr(corner), FMT_RGBA16, SIDE / 4, SIDE);
	rdpq_set_tile(TILE1, FMT_RGBA16, 0, 0, NULL);
	rdpq_load_block(TILE1, 0, 0, SIDE * SIDE / 4, SIDE / 2);
	rdpq_set_tile(TILE0, FMT_I4, 0, SIDE / 2, NULL);
	rdpq_set_tile_size(TILE0, 0, 0, SIDE, SIDE);
	rdpq_set_prim_color(RGBA32(N64_BURN_RED, N64_BURN_GREEN, N64_BURN_BLUE, (int)(level * N64_BURN_STRENGTH)));
	/* (from the first texel at the view's edge to the last at the strip's
	inner side; the strips: the last column or row all along) */
	step_x = (float)(SIDE - 1) / (float)wide;
	step_y = (float)(SIDE - 1) / (float)tall;
	const float last = SIDE - 1, s1 = step_x * (wide - 1), t1 = step_y * (tall - 1);
	const int left = x0 + wide, right = x1 - wide, top = y0 + tall, bottom = y1 - tall;

	rdpq_texture_rectangle_raw(TILE0, x0, y0, left, top, 0.f, 0.f, step_x, step_y);
	rdpq_texture_rectangle_raw(TILE0, left, y0, right, top, last, 0.f, 0.f, step_y);
	rdpq_texture_rectangle_raw(TILE0, right, y0, x1, top, s1, 0.f, -step_x, step_y);
	rdpq_texture_rectangle_raw(TILE0, x0, top, left, bottom, 0.f, last, step_x, 0.f);
	rdpq_texture_rectangle_raw(TILE0, right, top, x1, bottom, s1, last, -step_x, 0.f);
	rdpq_texture_rectangle_raw(TILE0, x0, bottom, left, y1, 0.f, t1, step_x, -step_y);
	rdpq_texture_rectangle_raw(TILE0, left, bottom, right, y1, last, t1, 0.f, -step_y);
	rdpq_texture_rectangle_raw(TILE0, right, bottom, x1, y1, s1, t1, -step_x, -step_y);
	n64_render_forget_modes();
}
