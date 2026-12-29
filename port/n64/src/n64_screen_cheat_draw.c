/*
N64_SCREEN_CHEAT_DRAW.C

SCREEN CHEAT's shadows, in its module (rom:/screencheat.dso): a player who
fired lately casts a soft round shadow on the ground under it, its body
unseen (port/n64/game/n64_screen_cheat.c says who and where). Each is a
square on the ground's plane, two triangles, with the program's soft round
falloff as its texture (n64_projectile_glow_texels, mirrored: the square's
corners clear) and black as its colour -- the cheapest soft shape the RDP
draws -- placed as the decals are (n64_paint.c): a little toward the eye
along each corner's ray, clipped to the view, tested against the depth
(not written), after the level and before the objects, so that whatever
stands in front of it covers it.
*/

#include <libdragon.h>
#include <math.h>
#include <string.h>

#include "n64.h"
#include "n64_projectiles_module.h"
#include "n64_screen_cheat_draw.h"

/* the square's half side (world units: a body's foot room, a little over) */
#define SHADOW_HALF_SIDE 0.34f
/* (n64_paint.c's pull toward the eye: past the vertices' rounding, and so
many of the depth buffer's steps at the corner's distance) */
#define SHADOW_PULL_MINIMUM 0.012f
#define SHADOW_PULL_STEPS 3.f
/* a square gains at most a corner at each of the five planes it is clipped by */
#define SHADOW_CLIP_VERTICES 9
/* (the drawing compiled for speed in the module's -Os: libdragon's inline
mode helpers then inline, and the program keeps no copies of them for the
module -- n64_projectiles.c's HOT) */
#define HOT __attribute__((optimize("O2")))

static int clip_plane(float in[][5], int count, const float plane[4], float out[][5])
{
	int n = 0;
	float distance[SHADOW_CLIP_VERTICES];

	if (count < 3 || count > SHADOW_CLIP_VERTICES)
		return 0;
	for (int i = 0; i < count; i++)
	{
		distance[i] = in[i][0] * plane[0] + in[i][1] * plane[1] + in[i][2] * plane[2] + plane[3];
		if (!isfinite(distance[i]))
			return 0;
	}
	for (int i = 0; i < count; i++)
	{
		int next = i + 1 == count ? 0 : i + 1;
		float *a = in[i], *b = in[next];
		float da = distance[i], db = distance[next];

		if (da >= 0.f)
		{
			if (n == SHADOW_CLIP_VERTICES)
				return 0;
			memcpy(out[n++], a, 5 * sizeof(float));
		}
		if ((da < 0.f) != (db < 0.f))
		{
			float t = da / (da - db);

			if (n == SHADOW_CLIP_VERTICES)
				return 0;
			for (int k = 0; k < 5; k++)
				out[n][k] = a[k] + (b[k] - a[k]) * t;
			n++;
		}
	}
	return n;
}

/* the view's near plane and its four sides (n64_paint.c clip_view) */
static int clip_view(float in[][5], int count, const struct n64_particle_view *view, float out[][5])
{
	float temporary[SHADOW_CLIP_VERTICES][5];
	float px = view->pixels_per_unit * view->x_scale, py = view->pixels_per_unit;
	const float planes[5][4] = {
		{0.f, 0.f, 1.f, -view->z_near * 1.01f},
		{px, 0.f, view->center_x - view->x0, 0.f},
		{-px, 0.f, view->x1 - view->center_x, 0.f},
		{0.f, -py, view->center_y - view->y0, 0.f},
		{0.f, py, view->y1 - view->center_y, 0.f}
	};
	float (*from)[5] = in, (*to)[5] = out;

	for (int p = 0; p < 5 && count >= 3; p++)
	{
		count = clip_plane(from, count, planes[p], to);
		from = to;
		to = to == out ? temporary : out;
	}
	return count;
}

HOT void n64_screen_cheat_shadows_draw(
	const struct n64_particle_view *view,
	const struct n64_screen_cheat_shadow *shadows,
	int count)
{
	float m22 = (view->z_far + view->z_near) / (view->z_near - view->z_far);
	float m32 = -2.f * view->z_far * view->z_near / (view->z_far - view->z_near);
	float pull_rate = SHADOW_PULL_STEPS / (n64_max_f(view->z_least * 0.5f, 0.001f) * 32768.f);
	int begun = 0;

	for (int i = 0; i < count; i++)
	{
		const struct n64_screen_cheat_shadow *shadow = &shadows[i];
		const float *n = shadow->normal;
		float camera[4][5], clipped[SHADOW_CLIP_VERTICES][5], projected[SHADOW_CLIP_VERTICES][6];
		float a[3], t1[3], t2[3], length, min_z = view->z_far, alpha = shadow->alpha;
		int clipped_count, behind = view->z_near > 0.f;

		/* the square's sides on the ground's plane: across any line not
		along the normal */
		a[0] = fabsf(n[2]) < 0.9f ? 0.f : 1.f;
		a[1] = 0.f;
		a[2] = fabsf(n[2]) < 0.9f ? 1.f : 0.f;
		t1[0] = a[1] * n[2] - a[2] * n[1];
		t1[1] = a[2] * n[0] - a[0] * n[2];
		t1[2] = a[0] * n[1] - a[1] * n[0];
		length = sqrtf(t1[0] * t1[0] + t1[1] * t1[1] + t1[2] * t1[2]);
		if (!(length > 0.001f))
			continue;
		for (int k = 0; k < 3; k++)
			t1[k] *= SHADOW_HALF_SIDE / length;
		t2[0] = n[1] * t1[2] - n[2] * t1[1];
		t2[1] = n[2] * t1[0] - n[0] * t1[2];
		t2[2] = n[0] * t1[1] - n[1] * t1[0];
		for (int v = 0; v < 4; v++)
		{
			/* (corners in turn round the square; the texture's 16 texels across
			it, the falloff mirrored from its quarter) */
			float u = v == 1 || v == 2 ? 1.f : -1.f, w = v >= 2 ? 1.f : -1.f;
			float d[3], distance, pull;

			for (int k = 0; k < 3; k++)
				d[k] = shadow->centre[k] + u * t1[k] + w * t2[k] - view->eye[k];
			camera[v][0] = d[0] * view->right[0] + d[1] * view->right[1] + d[2] * view->right[2];
			camera[v][1] = d[0] * view->up[0] + d[1] * view->up[1] + d[2] * view->up[2];
			camera[v][2] = d[0] * view->forward[0] + d[1] * view->forward[1] + d[2] * view->forward[2];
			if (camera[v][2] > 0.f)
				behind = 0;
			distance = sqrtf(camera[v][0] * camera[v][0] + camera[v][1] * camera[v][1] + camera[v][2] * camera[v][2]);
			if (distance > 0.f)
			{
				pull = SHADOW_PULL_MINIMUM + distance * distance * pull_rate;
				pull = n64_max_f(0.5f, (distance - pull) / distance);
				for (int k = 0; k < 3; k++)
					camera[v][k] *= pull;
			}
			camera[v][3] = u > 0.f ? 16.f : 0.f;
			camera[v][4] = w > 0.f ? 16.f : 0.f;
			if (camera[v][2] < min_z)
				min_z = camera[v][2];
		}
		if (behind)
			continue;
		if (view->fog_end > 0.f && min_z > view->fog_end)
			continue;
		if (view->fog_end > view->fog_start && min_z > view->fog_start)
			alpha *= 1.f - (min_z - view->fog_start) / (view->fog_end - view->fog_start);
		if (alpha < 1.f / 32.f)
			continue;
		clipped_count = clip_view(camera, 4, view, clipped);
		if (clipped_count < 3)
			continue;
		for (int v = 0; v < clipped_count; v++)
		{
			float inv = 1.f / clipped[v][2];

			projected[v][0] = view->center_x + clipped[v][0] * view->pixels_per_unit * view->x_scale * inv;
			projected[v][1] = view->center_y - clipped[v][1] * view->pixels_per_unit * inv;
			if (view->chunky)
				projected[v][0] = view->x0 + (projected[v][0] - view->x0) * view->chunky_scale;
			projected[v][2] = n64_max_f(0.f, n64_min_f(1.f, (-m22 + m32 * inv) * 0.5f + 0.5f));
			projected[v][3] = clipped[v][3];
			projected[v][4] = clipped[v][4];
			projected[v][5] = inv;
		}
		if (!begun)
		{
			/* black, its opacity the falloff's times the shadow's; depth
			tested, not written */
			surface_t glow = surface_make_linear((void *)n64_projectile_glow_texels, FMT_I4, 8, 8);

			begun = 1;
			rdpq_sync_pipe();
			rdpq_mode_begin();
			rdpq_set_mode_standard();
			rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, PRIM), (TEX0, 0, PRIM, 0)));
			rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
			rdpq_mode_zbuf(true, false);
			rdpq_mode_zmode(ZMODE_STANDARD);
			rdpq_mode_persp(true);
			rdpq_mode_filter(FILTER_BILINEAR);
			rdpq_mode_end();
			rdpq_tex_upload(TILE0, &glow, &(rdpq_texparms_t){ .s = { .repeats = 2, .mirror = true },
				.t = { .repeats = 2, .mirror = true } });
		}
		rdpq_set_prim_color(RGBA32(0, 0, 0, (int)(n64_min_f(alpha, 1.f) * 255.f)));
		for (int v = 1; v < clipped_count - 1; v++)
			rdpq_triangle(&TRIFMT_ZBUF_TEX, projected[0], projected[v], projected[v + 1]);
	}
}
