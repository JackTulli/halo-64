"""The level's view test (n64_render.c: batch_in_frustum for the far hills; box_in_view, sides_to_ask and batch_in_view for the
clusters, groups and batches) asks one corner of a box at each side of the view. It must answer as the test of all eight
corners does (t3d_frustum_vs_aabb, t3d_frustum_vs_aabb_s16), to the last bit: another order of the same sum, or >= for >,
already changes an answer. A batch in a box is not asked about the sides the box lies wholly inside of, nor about the fog
when the box's farthest place is before its end (batches_within_fog): it must get the same answer as if it were. The boxes of
clusters and groups are in world units: they are asked with the sides' numbers times WORLD_SCALE and must get the answer of the box
in the level's units. The side that left out a batch is asked first for the next one. A box about eight clusters may leave out none that is in the view
(build_cluster_runs), and the search itself (the loop of draw_level) must find on levels by chance what a plain search finds, in its
order. The game's own code, cut from its file, is compiled for this machine; no map is needed."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'port' / 'n64' / 'src' / 'n64_render.c'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

TEST = r'''
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef struct { struct { float v[4]; } planes[6]; } T3DFrustum;
struct level_batch { uint16_t material; uint8_t vertex_count, triangle_count; uint32_t vertex_pair_offset, index_offset; int16_t minimum[3], maximum[3]; };
static struct { int fog; } renderer = { 1 };
static int debug_fog_test, fog_eye[3];
static float fog_end_squared_units;
static inline float n64_max_f(float a, float b) { return a > b ? a : b; }
FUNCTIONS
/* a plane's corners that pass, of all eight, in tiny3d's order of the operations */
static int passing(const float *plane, const int16_t *box)
{
	int count = 0;

	for (int corner = 0; corner < 8; corner++)
	{
		float p0 = plane[0] * box[corner & 1 ? 3 : 0];
		float p1 = plane[1] * box[corner & 2 ? 4 : 1];
		float p2_and_w = -plane[3] - plane[2] * box[corner & 4 ? 5 : 2];

		count += p0 + p1 > p2_and_w;
	}
	return count;
}
static uint64_t seed = 88172645463325252ull;
static uint32_t rnd(void) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return seed >> 32; }
static float unit(void) { return rnd() / 2147483648.f - 1.f; }
/* a side: its numbers 0, -0, very small, 1 or any; through a corner of the box, some float steps off it, or anywhere */
static void side_of(float *plane, const int16_t *box)
{
	int corner = rnd() % 8, steps = (int)(rnd() % 9) - 4;

	for (int k = 0; k < 3; k++)
	{
		int kind = rnd() % 16;

		plane[k] = kind == 0 ? 0.f : kind == 1 ? -0.f : kind == 2 ? unit() * 1e-7f : kind == 3 ? unit() * 1e-38f : kind == 4 ? 1.f : unit();
	}
	plane[3] = -(plane[0] * box[corner & 1 ? 3 : 0] + plane[1] * box[corner & 2 ? 4 : 1] + plane[2] * box[corner & 4 ? 5 : 2]);
	for (int i = 0; i < 4 && steps; i++, steps += steps > 0 ? -1 : 1)
		plane[3] = nextafterf(plane[3], steps > 0 ? INFINITY : -INFINITY);
	if (rnd() % 3 == 0)
		plane[3] = unit() * 80000.f;
}
int main(void)
{
	long in_view = 0, out = 0, left_out = 0, wrong_view = 0, wrong_inside = 0, asked = 0, not_asked = 0, near = 0, far = 0, wrong_fog = 0;

	for (int n = 0; n < 400000; n++)
	{
		T3DFrustum frustum;
		struct view_side sides[6], world_sides[6];
		const struct view_side *ask[7];
		struct level_batch batch;
		/* (the box of a batch, and one about it: of a group or a cluster) */
		int16_t box[6], large[6];
		float corners[6], large_corners[6], world[6], units[6], farthest = 0.f;
		int kind = rnd() % 6, in = 1, in_left = 1;
		unsigned inside = 0, left = rnd() % 64;

		for (int k = 0; k < 3; k++)
		{
			int a = (int16_t)rnd(), b = kind < 3 ? a + rnd() % 2000 : kind == 3 ? a : (int16_t)rnd();

			if (kind == 5)
				a = -32768, b = 32767;
			b = b > 32767 ? 32767 : b;
			box[k] = a < b ? a : b;
			box[3 + k] = a < b ? b : a;
			a = box[k] - (rnd() & 1 ? rnd() % 3000 : 0);
			b = box[3 + k] + (rnd() & 1 ? rnd() % 3000 : 0);
			large[k] = a < -32768 ? -32768 : a;
			large[3 + k] = b > 32767 ? 32767 : b;
		}
		for (int k = 0; k < 6; k++)
			corners[k] = box[k], large_corners[k] = large[k];
		memcpy(batch.minimum, box, 6);
		memcpy(batch.maximum, box + 3, 6);
		for (int i = 0; i < 6; i++)
		{
			int count;

			side_of(frustum.planes[i].v, rnd() & 1 ? box : large);
			count = passing(frustum.planes[i].v, box);
			in &= count > 0;
			in_left &= count > 0 || left >> i & 1;
			inside |= (unsigned)(count == 8) << i;
		}
		wrong_view += batch_in_frustum(&frustum, box, box + 3, 0) != in;
		wrong_view += batch_in_frustum(&frustum, box, box + 3, left) != in_left;
		make_view_sides(&frustum, sides, 1.f);
		wrong_view += box_in_view(sides, corners) != in;
		/* (the same in world units, and one between whole units) */
		make_view_sides(&frustum, world_sides, 64.f);
		for (int k = 0; k < 6; k++)
			world[k] = corners[k] / 64.f;
		wrong_view += box_in_view(world_sides, world) != in;
		for (int k = 0; k < 6; k++)
			world[k] = (corners[k] + unit()) / 64.f, units[k] = world[k] * 64.f;
		wrong_view += box_in_view(world_sides, world) != box_in_view(sides, units);
		/* (the sides to ask: those that a corner of the box does not pass, in their order) */
		for (int about = 0; about < 2; about++)
		{
			const struct view_side **at = ask;

			sides_to_ask(sides, about ? large_corners : corners, ask);
			for (int i = 0; i < 6; i++)
				if (passing(frustum.planes[i].v, about ? large : box) < 8)
					wrong_inside += *at == NULL || *at++ != &sides[i], asked++;
				else
					not_asked++;
			wrong_inside += *at != NULL;
			wrong_view += batch_in_view(ask, &batch) != in;
			/* (more batches of that box with the same list, whose order changes) */
			for (int j = 0; j < 4 && about; j++)
			{
				struct level_batch other = batch;
				int16_t its[6];
				int seen = 1;

				for (int k = 0; k < 3; k++)
				{
					int a = large[k] + rnd() % (large[3 + k] - large[k] + 1), b = large[k] + rnd() % (large[3 + k] - large[k] + 1);

					its[k] = a < b ? a : b;
					its[3 + k] = a < b ? b : a;
				}
				memcpy(other.minimum, its, 6);
				memcpy(other.maximum, its + 3, 6);
				for (int i = 0; i < 6; i++)
					seen &= passing(frustum.planes[i].v, its) > 0;
				wrong_view += batch_in_view(ask, &other) != seen;
			}
		}
		/* the fog's end: some float steps about the large box's farthest place, or anywhere */
		for (int k = 0; k < 3; k++)
		{
			fog_eye[k] = (int)(rnd() % 90000) - 45000;
			if (rnd() & 1)
				fog_eye[k] = large[k] + (int)(rnd() % 4000) - 2000;
			farthest += n64_max_f(fabsf((float)(large[k] - fog_eye[k])), fabsf((float)(large[3 + k] - fog_eye[k]))) *
				n64_max_f(fabsf((float)(large[k] - fog_eye[k])), fabsf((float)(large[3 + k] - fog_eye[k])));
		}
		fog_end_squared_units = farthest;
		for (int i = rnd() % 5; i; i--)
			fog_end_squared_units = nextafterf(fog_end_squared_units, rnd() & 1 ? INFINITY : 0.f);
		if (rnd() % 3 == 0)
			fog_end_squared_units = farthest * (unit() + 1.f);
		if (batches_within_fog(large_corners))
			near++, wrong_fog += batch_beyond_fog(batch.minimum, batch.maximum);
		else
			far++;
		/* (nor is a fog's end that the box reaches past taken for one behind it) */
		wrong_fog += batches_within_fog(large_corners) != (farthest <= fog_end_squared_units);
		in_view += in;
		out += !in;
		left_out += in != in_left;
	}
	printf("%s %ld %ld %ld", in_view > 20000 && out > 20000 && left_out > 20000 && asked > 20000 && not_asked > 20000 && near > 20000 && far > 20000 ?
		"enough of each" : "too few of a kind", wrong_view, wrong_inside, wrong_fog);
	return 0;
}
'''


RUNS = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
typedef struct { struct { float v[4]; } planes[6]; } T3DFrustum;
struct level_cluster { float minimum[3], maximum[3]; uint16_t first_batch, batch_count, first_owner, owner_count; };
static struct { struct { int cluster_count; } *header; struct level_cluster *clusters; float (*cluster_runs)[6]; } level;
static inline float n64_min_f(float a, float b) { return a < b ? a : b; }
static inline float n64_max_f(float a, float b) { return a > b ? a : b; }
FUNCTIONS
static uint64_t seed = 88172645463325252ull;
static uint32_t rnd(void) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return seed >> 32; }
static float unit(void) { return rnd() / 2147483648.f - 1.f; }
int main(void)
{
	static struct level_cluster clusters[400];
	int count;
	long left_out = 0, in_view = 0, wrong = 0, few = 0;

	level.header = (void *)&count;
	level.clusters = clusters;
	for (int n = 0; n < 3000; n++)
	{
		float at[3] = {unit() * 200.f, unit() * 200.f, unit() * 20.f};

		count = rnd() % 400;
		for (int c = 0; c < count; c++)
		{
			clusters[c].batch_count = rnd() % 5;
			for (int k = 0; k < 3; k++)
			{
				at[k] = rnd() % 30 ? at[k] + unit() * 10.f : unit() * 200.f;
				clusters[c].minimum[k] = at[k] - (rnd() % 1000) / 64.f;
				clusters[c].maximum[k] = clusters[c].batch_count ? at[k] + (rnd() % 1000) / 64.f : 1e6f;
			}
		}
		level.cluster_runs = NULL;
		build_cluster_runs();
		few += !level.cluster_runs;
		if (!level.cluster_runs != (count < 128))
			wrong++;
		for (int view = 0; view < 20 && level.cluster_runs; view++)
		{
			T3DFrustum frustum;
			struct view_side sides[6];
			const float *near = clusters[rnd() % count].minimum;

			for (int i = 0; i < 6; i++)
			{
				float *plane = frustum.planes[i].v;

				for (int k = 0; k < 3; k++)
					plane[k] = rnd() % 8 ? unit() : 0.f;
				/* (half of them through a cluster's corner) */
				plane[3] = -(plane[0] * near[0] + plane[1] * near[1] + plane[2] * near[2]) * 64.f + (rnd() & 1 ? 0.f : unit() * 6400.f);
			}
			make_view_sides(&frustum, sides, 64.f);
			for (int c = 0; c < count; c++)
			{
				int in = clusters[c].batch_count && box_in_view(sides, clusters[c].minimum);
				int run = box_in_view(sides, level.cluster_runs[c / CLUSTER_RUN]);

				wrong += in && !run;
				in_view += in;
				left_out += !run;
			}
		}
		free(level.cluster_runs);
	}
	printf("%s %ld", left_out > 100000 && in_view > 100000 && few > 100 ? "enough of each" : "too few of a kind", wrong);
	return 0;
}
'''


SEARCH = r'''
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define WORLD_SCALE 64.f
typedef struct { struct { float v[4]; } planes[6]; } T3DFrustum;
typedef struct { float v[3]; } T3DVec3;
typedef struct { T3DFrustum viewFrustum; } T3DViewport;
struct n64_view { const uint32_t *visible_clusters; int cluster_count; };
struct level_cluster { float minimum[3], maximum[3]; uint16_t first_batch, batch_count, first_owner, owner_count; };
struct level_batch { uint16_t material; uint8_t vertex_count, triangle_count; uint32_t vertex_pair_offset, index_offset; int16_t minimum[3], maximum[3]; };
struct level_group { float minimum[3], maximum[3]; uint16_t first, count; };
struct level_chunk { float minimum[3], maximum[3]; int first_batch, batch_count; };
struct level_cluster_chunks { int first, count; };
static struct
{
	struct { int cluster_count; } *header;
	struct level_cluster *clusters; struct level_batch *batches; struct level_group *groups; struct level_chunk *chunks; struct level_cluster_chunks *cluster_chunks;
	float (*cluster_runs)[6]; int16_t (*cluster_boxes)[6]; uint16_t *owners, *group_batches, *cluster_first_group, *cluster_group_count, *visible;
	void *stream; int stream_waiting;
} level;
static struct { int clusters; } renderer;
static inline float n64_min_f(float a, float b) { return a < b ? a : b; }
static inline float n64_max_f(float a, float b) { return a > b ? a : b; }
/* (no fog and no painted sky: they have tests of their own) */
#define beyond_fog(...) 0
#define within_fog(...) 1
#define batches_within_fog(box) 1
#define batch_beyond_fog(...) 0
#define box_before_sky(...) 0
#define batch_before_sky(batch) 0
static int stream_chunk(int k) { return 0; }
static int t3d_frustum_vs_aabb(const T3DFrustum *frustum, const T3DVec3 *minimum, const T3DVec3 *maximum) { return 0; }
static int t3d_frustum_vs_aabb_s16(const T3DFrustum *frustum, const int16_t *minimum, const int16_t *maximum) { return 0; }
FUNCTIONS
static int search(T3DViewport *viewport, const struct n64_view *view, const uint8_t *sight)
{
	const T3DFrustum *frustum = &viewport->viewFrustum;
	struct view_side sides[6], world_sides[6];
	const struct view_side *ask[7];
	int within, visible_count = 0;

LOOP
	return visible_count;
}
/* tiny3d's test of a box: one of its eight corners passes, at each side of the view */
static int passes(const T3DFrustum *frustum, const float *low, const float *high, float scale)
{
	for (int i = 0; i < 6; i++)
	{
		const float *plane = frustum->planes[i].v;
		int any = 0;

		for (int corner = 0; corner < 8; corner++)
			any |= plane[0] * ((corner & 1 ? high : low)[0] * scale) + plane[1] * ((corner & 2 ? high : low)[1] * scale) >
				-plane[3] - plane[2] * ((corner & 4 ? high : low)[2] * scale);
		if (!any)
			return 0;
	}
	return 1;
}
static int contained(const T3DFrustum *frustum, const float *low, const float *high)
{
	T3DVec3 a, b;

	for (int k = 0; k < 3; k++)
		a.v[k] = low[k] * WORLD_SCALE, b.v[k] = high[k] * WORLD_SCALE;
	return frustum_contains(frustum, &a, &b);
}
/* the same search with nothing kept: each cluster, group and batch by itself */
static int plain(const T3DFrustum *frustum, const struct n64_view *view, const uint8_t *sight, uint16_t *found, int *clusters)
{
	int count = 0;

	for (int c = 0; c < level.header->cluster_count; c++)
	{
		const struct level_cluster *cluster = &level.clusters[c];
		int groups = level.cluster_group_count[c], seen = !view->visible_clusters || !cluster->owner_count;

		for (int k = 0; k < cluster->owner_count && !seen; k++)
		{
			int owner = level.owners[cluster->first_owner + k];

			seen = owner >= view->cluster_count || view->visible_clusters[owner >> 5] >> (owner & 31) & 1;
		}
		if (!seen || !cluster->batch_count || !passes(frustum, cluster->minimum, cluster->maximum, WORLD_SCALE))
			continue;
		++*clusters;
		if (contained(frustum, cluster->minimum, cluster->maximum))
			groups = 0;
		for (int g = 0; g < (groups ? groups : 1); g++)
		{
			const struct level_group *group = groups ? &level.groups[level.cluster_first_group[c] + g] : NULL;
			int whole = group ? contained(frustum, group->minimum, group->maximum) : contained(frustum, cluster->minimum, cluster->maximum);

			if (group && !passes(frustum, group->minimum, group->maximum, WORLD_SCALE))
				continue;
			for (int i = 0; i < (group ? group->count : cluster->batch_count); i++)
			{
				int b = group ? level.group_batches[group->first + i] : cluster->first_batch + i;
				float low[3], high[3];

				for (int k = 0; k < 3; k++)
					low[k] = level.batches[b].minimum[k], high[k] = level.batches[b].maximum[k];
				if ((!sight || sight[b >> 3] >> (7 - (b & 7)) & 1) && (whole || passes(frustum, low, high, 1.f)))
					found[count++] = b;
			}
		}
	}
	return count;
}
static uint64_t seed = 88172645463325252ull;
static uint32_t rnd(void) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return seed >> 32; }
static float unit(void) { return rnd() / 2147483648.f - 1.f; }
static void box_of(int first, int count, const uint16_t *list, int16_t *box)
{
	for (int i = 0; i < count; i++)
		for (int k = 0; k < 3; k++)
		{
			const struct level_batch *batch = &level.batches[list ? list[first + i] : first + i];

			box[k] = !i || batch->minimum[k] < box[k] ? batch->minimum[k] : box[k];
			box[3 + k] = !i || batch->maximum[k] > box[3 + k] ? batch->maximum[k] : box[3 + k];
		}
}
int main(void)
{
	static struct level_cluster clusters[300]; static struct level_batch batches[300 * 24]; static struct level_group groups[300 * 4];
	static uint16_t owners[900], group_batches[300 * 24], first_group[300], group_count[300], visible[300 * 24], found[300 * 24];
	static int16_t boxes[300][6]; static uint8_t sight[300 * 3]; static uint32_t set[8];
	int count; long wrong = 0, kept = 0, left = 0, many = 0;

	level.header = (void *)&count; level.clusters = clusters; level.batches = batches; level.groups = groups; level.owners = owners; level.group_batches = group_batches;
	level.cluster_first_group = first_group; level.cluster_group_count = group_count; level.visible = visible; level.cluster_boxes = boxes;
	for (int n = 0; n < 600; n++)
	{
		int at[3] = {0, 0, 0}, batch = 0, group = 0, owner = 0;

		count = n % 5 == 0 ? 128 : rnd() % 300;
		memset(group_count, 0, sizeof(group_count));
		for (int c = 0; c < count; c++)
		{
			struct level_cluster *cluster = &clusters[c]; int16_t box[6] = {0};

			cluster->first_batch = batch; cluster->batch_count = rnd() % 4 ? rnd() % 24 : 0; cluster->first_owner = owner; cluster->owner_count = rnd() % 4;
			for (int k = 0; k < cluster->owner_count; k++) owners[owner++] = rnd() % 260;
			for (int k = 0; k < 3; k++) at[k] = rnd() % 20 ? at[k] + (int)(unit() * 600.f) : (int)(unit() * 9000.f), at[k] = at[k] > 9000 || at[k] < -9000 ? 0 : at[k];
			for (int i = 0; i < cluster->batch_count; i++, batch++)
				for (int k = 0; k < 3; k++) batches[batch].minimum[k] = at[k] + (int)(unit() * 500.f), batches[batch].maximum[k] = batches[batch].minimum[k] + rnd() % 300;
			box_of(cluster->first_batch, cluster->batch_count, NULL, box); memcpy(boxes[c], box, sizeof(box));
			for (int k = 0; k < 3; k++) cluster->minimum[k] = box[k] / 64.f, cluster->maximum[k] = box[3 + k] / 64.f;
			for (int i = 0; i < cluster->batch_count; i++) group_batches[cluster->first_batch + i] = cluster->first_batch + (i * 5 + 2) % cluster->batch_count;
			first_group[c] = group;
			if (cluster->batch_count > 12 && cluster->batch_count % 5)
				for (int i = 0; i < cluster->batch_count; i += 6, group++, group_count[c]++)
				{
					groups[group].first = cluster->first_batch + i; groups[group].count = cluster->batch_count - i < 6 ? cluster->batch_count - i : 6;
					box_of(groups[group].first, groups[group].count, group_batches, box);
					for (int k = 0; k < 3; k++) groups[group].minimum[k] = box[k] / 64.f, groups[group].maximum[k] = box[3 + k] / 64.f;
				}
		}
		level.cluster_runs = NULL;
		if (n % 7) build_cluster_runs();
		/* (and without the clusters' own boxes: no memory) */
		level.cluster_boxes = n % 11 ? boxes : NULL;
		many += level.cluster_runs != NULL;
		for (int v = 0; v < 40 && count; v++)
		{
			T3DViewport viewport; struct n64_view view = {v % 3 ? set : NULL, 250}; int mine, clusters_seen = 0;
			const float *eye = clusters[rnd() % count].minimum;

			for (int i = 0; i < 8; i++) set[i] = rnd() | rnd();
			for (int i = 0; i < (int)sizeof(sight); i++) sight[i] = rnd() | rnd();
			for (int i = 0; i < 6; i++)
			{
				float *plane = viewport.viewFrustum.planes[i].v;

				for (int k = 0; k < 3; k++) plane[k] = rnd() % 8 ? unit() : 0.f;
				plane[3] = -(plane[0] * eye[0] + plane[1] * eye[1] + plane[2] * eye[2]) * 64.f + (rnd() % 4 ? unit() * 3000.f + 2000.f : 0.f);
			}
			renderer.clusters = 0;
			mine = search(&viewport, &view, v % 2 ? sight : NULL);
			kept += mine; left += batch - mine;
			wrong += mine != plain(&viewport.viewFrustum, &view, v % 2 ? sight : NULL, found, &clusters_seen) || memcmp(visible, found, mine * sizeof(*found)) || clusters_seen != renderer.clusters;
		}
		free(level.cluster_runs);
	}
	printf("%s %ld", kept > 1000000 && left > 1000000 && many > 200 ? "enough of each" : "too few of a kind", wrong);
	return 0;
}
'''


@unittest.skipUnless(CC, 'needs a C compiler')
class FrustumCornersTests(unittest.TestCase):
    def setUp(self):
        text = SOURCE.read_text(encoding='latin-1').replace('\r\n', '\n')
        self.functions = text[text.index('struct view_side\n{'):text.index('};', text.index('struct view_side\n{')) + 3] + '\n'.join(
            re.search(r'^static [^\n;]*\b%s\([^;{]*\)\n\{\n.*?\n\}\n' % name, text, re.M | re.S).group()
            for name in ('batch_in_frustum', 'make_view_sides', 'box_in_view', 'sides_to_ask', 'batch_in_view', 'batch_beyond_fog', 'batches_within_fog'))

        # (the boxes about eight clusters, for a program of their own)
        cut = lambda start, end: text[text.index(start):text.index(end, text.index(start)) + len(end)]
        self.runs = self.functions[:self.functions.index('};') + 3] + ''.join(
            re.search(r'^static [^\n;]*\b%s\([^;{]*\)\n\{\n.*?\n\}\n' % name, text, re.M | re.S).group() for name in ('make_view_sides', 'box_in_view')) + cut(
                '#define CLUSTER_RUN 8\n', '#define CLUSTERS_MANY 128\n') + cut('static __attribute__((cold, noinline)) void build_cluster_runs(void)\n', '\n}\n')
        # (the search of draw_level, with what it calls)
        helper = lambda name: re.search(r'^static [^\n;]*\b%s\([^;{]*\)\n\{\n.*?\n\}\n' % name, text, re.M | re.S).group()
        self.search = self.runs + ''.join(map(helper, ('in_sight', 'frustum_contains', 'sides_to_ask', 'batch_in_view')))
        level = text.index('\tmake_view_sides(frustum, sides, 1.f);\n\tmake_view_sides(frustum, world_sides, WORLD_SCALE);\n\tfor (int c = 0;')
        self.loop = text[level:text.index("\t/* (before the level's far hills", level)]

    def answers(self, functions, test=TEST):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'corners.c', Path(folder) / 'corners'
            source.write_text(test.replace('FUNCTIONS', functions), encoding='latin-1')
            # (as the VR4300 does it: no multiply and add in one)
            subprocess.run([CC, '-O2', '-w', '-ffp-contract=off', '-o', str(program), str(source), '-lm'], check=True)
            return subprocess.run([str(program)], check=True, capture_output=True, text=True).stdout

    def test_one_corner_answers_for_all_eight(self):
        self.assertEqual(self.answers(self.functions), 'enough of each 0 0 0')

    def test_faults_are_found(self):
        for right, wrong in (('plane[k] > 0.f ? 3 + k : k;', 'plane[k] > 0.f ? k : 3 + k;'),          # the corner farthest outside
                             ('sides[i].least = -plane[3];', 'sides[i].least = -plane[3] - 1.f;'),    # a side a little too far out
                             ('= plane[k] * scale;', '= plane[k];'),                                 # a side for boxes of other units
                             ('\t\t\task[i] = ask[0];\n', ''),                                         # a side lost from the list
                             ('box[7 - side->inner[2]]', 'box[side->inner[2]]'),                      # inside by one corner of two
                             ('\t\t\t*ask++ = side;\n\t}\n\t*ask = NULL;', '\t\t\t*ask++ = side;\n\t}\n\tif (ask[-1] == sides + 5)\n\t\task--;\n\t*ask = NULL;'),  # the last side not asked
                             ('fabsf((float)fog_eye[k] - box[k])', '0.f'),                            # the fog from one end of the box
                             ('return d[0] * d[0] + d[1] * d[1] + d[2] * d[2] <= fog', 'return d[0] * d[0] + d[1] * d[1] <= fog')):
            with self.subTest(wrong):
                self.assertEqual(self.functions.count(right), 1, right)
                self.assertNotEqual(self.answers(self.functions.replace(right, wrong)), 'enough of each 0 0 0')

    def test_a_box_about_eight_clusters_leaves_out_none_in_view(self):
        self.assertEqual(self.answers(self.runs, RUNS), 'enough of each 0')
        for right, wrong in (('if (!cluster->batch_count)\n\t\t\tcontinue;', 'if (c % CLUSTER_RUN == 7)\n\t\t\tcontinue;'),   # the last one forgotten
                             ('box[3 + k] = any ? n64_max_f(box[3 + k], cluster->maximum[k]) :', 'box[3 + k] = any ? box[3 + k] :'),
                             ('if (c % CLUSTER_RUN == 0)', 'if (c % 4 == 0)')):                                                # only the last four
            with self.subTest(wrong):
                self.assertEqual(self.runs.count(right), 1, right)
                self.assertNotEqual(self.answers(self.runs.replace(right, wrong), RUNS), 'enough of each 0')

    def test_the_search_finds_what_a_plain_one_finds(self):
        answers = lambda loop: self.answers(self.search, SEARCH.replace('LOOP', loop))
        self.assertEqual(answers(self.loop), 'enough of each 0')
        for right, wrong in (('c += CLUSTER_RUN - 1;', 'c += CLUSTER_RUN;'),                                            # one cluster too many passed over
                             ('box_in_view(world_sides, level.cluster_runs', 'box_in_view(sides, level.cluster_runs'),  # boxes in other units than the sides
                             ('make_view_sides(frustum, sides, 1.f);', 'make_view_sides(frustum, sides, WORLD_SCALE);'),
                             ('\t\t\task[i] = &sides[i];\n', '\t\t\task[i] = &world_sides[i];\n'),
                             ('c % CLUSTER_RUN == 0 && ', 'c % CLUSTER_RUN == 1 && '),                                  # asked at a box's second cluster
                             ('box_in_view(world_sides, (const float *)((const uint8_t *)cluster', 'box_in_view(sides, (const float *)((const uint8_t *)cluster'),
                             ('box_in_view(world_sides, (const float *)((const uint8_t *)group', 'box_in_view(sides, (const float *)((const uint8_t *)group'),
                             ('box.at[k] = level.cluster_boxes[c][k];', 'box.at[k] = level.cluster_boxes[c ? c - 1 : 0][k];')):
            with self.subTest(wrong):
                self.assertEqual(self.loop.count(right), 1, right)
                self.assertNotEqual(answers(self.loop.replace(right, wrong)), 'enough of each 0')


if __name__ == '__main__':
    unittest.main()
