"""A view's first look at the objects (port/n64/src/n64_render.c, n64_render_sift) against render_object's own tests, which it stands
before: on random views and objects it must keep every object that render_object finds in the view, and few of the others. Half of the views
have far hills (n64_horizon.h). It asks first the side of the view that left out the last object: it must keep the same objects as
it does with the sides in their order. Both are cut from the file and compiled for this machine; no map is needed. Faults put into the code on purpose must be found."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCES = Path(__file__).resolve().parents[1] / 'port/n64/src'
RENDER = SOURCES / 'n64_render.c'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

PRELUDE = r'''
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#define long int /* (the N64's: 32 bits) */
#define WORLD_SCALE 64.0f
#define FAR_PIXELS 24.0f
typedef struct { float v[3]; } T3DVec3; typedef struct { float v[4]; } T3DVec4; typedef struct { T3DVec4 planes[6]; } T3DFrustum;
struct viewport { T3DFrustum viewFrustum; };
/* (the last two: the eye that objects are culled from, when a view is drawn from one moved with a vehicle, and the drawn eye minus it) */
static struct { struct viewport *viewport; float eye[3], pixels_per_unit, fog_end, visible_range; int fog, horizon, view_total, first_person; float cull_eye[3], cull_shift[3]; } renderer;
struct n64_object { float center[3], radius; int tier; unsigned char least_pixels; char rest[40]; };
struct model_record { int far_count, far_cards; };
static int horizon_far_tree(float distance_squared) { return distance_squared > 0.f; }
static float const screen_height = 240.f; static int object_in_view, object_past_range;
static struct horizon_header { unsigned short two_views_pixels; } hills; static struct level_horizon { struct horizon_header *header; } far_hills = {&hills};
static struct { struct level_horizon *horizon; } level = {&far_hills};
/* (tiny3d's) */
static int t3d_frustum_vs_sphere(const T3DFrustum *frustum, const T3DVec3 *center, const float radius)
{
	for (int i = 0; i < 6; ++i)
	{
		const float *plane = frustum->planes[i].v;
		if (plane[0] * center->v[0] + plane[1] * center->v[1] + plane[2] * center->v[2] + plane[3] < -radius) return 0;
	}
	return 1;
}
'''

VIEWS = r'''
static uint64_t seed = 88172645463325252ull;
static float rnd(float from, float to) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return from + (to - from) * (float)((seed >> 32) / 4294967296.0); }
static void unit(float *v) { float l; do { for (int k = 0; k < 3; k++) v[k] = rnd(-1, 1); l = sqrtf(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]); } while (l < 0.1f || l > 1.f); for (int k = 0; k < 3; k++) v[k] /= l; }
static void cross(const float *a, const float *b, float *c) { c[0] = a[1] * b[2] - a[2] * b[1]; c[1] = a[2] * b[0] - a[0] * b[2]; c[2] = a[0] * b[1] - a[1] * b[0]; }
int main(void)
{
	static struct n64_object objects[256]; static struct viewport viewport; uint32_t kept[8], in_order[8]; int64_t drawn = 0, looked = 0, all = 0, past = 0, two[2] = {0, 0}; int near_edge = 0;
	for (int view = 0; view < 20000; view++)
	{
		float forward[3], right[3], up[3], other[3], tall = tanf(rnd(0.1f, 0.6f)), wide = tall * rnd(0.6f, 2.7f), shift = view % 3 ? 0.f : rnd(0.f, 4.f); int const count = (int)rnd(1, 256.99f);
		do { unit(forward); unit(other); cross(forward, other, right); } while (fabsf(right[0]) + fabsf(right[1]) + fabsf(right[2]) < 0.3f);
		{ float l = sqrtf(right[0] * right[0] + right[1] * right[1] + right[2] * right[2]); for (int k = 0; k < 3; k++) right[k] /= l; }
		cross(right, forward, up); unit(other);
		renderer.viewport = &viewport; renderer.fog = rnd(0, 1) < 0.7f; renderer.fog_end = rnd(20, 200); renderer.horizon = renderer.fog && view & 1; hills.two_views_pixels = view & 2 ? 8 : 0; renderer.visible_range = renderer.horizon ? renderer.fog_end * rnd(0.2f, 0.9f) : renderer.fog_end; renderer.view_total = 1 + (int)rnd(0, 3.99f);
		renderer.pixels_per_unit = (renderer.view_total > 1 ? 60.f : 120.f) / tall;
		for (int k = 0; k < 3; k++) renderer.eye[k] = rnd(-150, 150), renderer.cull_shift[k] = other[k] * shift, renderer.cull_eye[k] = renderer.eye[k] - renderer.cull_shift[k];
		for (int p = 0; p < 6; p++) /* the sides, the near and the far plane, their insides positive */
		{
			float *plane = viewport.viewFrustum.planes[p].v, l = 0.f, at = p == 4 ? 0.05f : p == 5 ? (renderer.fog ? renderer.fog_end : 300.f) : 0.f;
			for (int k = 0; k < 3; k++) plane[k] = p < 2 ? forward[k] * wide + right[k] * (p ? 1 : -1) : p < 4 ? forward[k] * tall + up[k] * (p == 3 ? 1 : -1) : p == 4 ? forward[k] : -forward[k], l += plane[k] * plane[k];
			l = sqrtf(l); plane[3] = 0.f;
			for (int k = 0; k < 3; k++) plane[k] /= l, plane[3] -= plane[k] * renderer.eye[k] * WORLD_SCALE;
			plane[3] += (p == 4 ? -at : at) * WORLD_SCALE;
		}
		for (int i = 0; i < count; i++)
		{
			float const away = rnd(0, 1) < 0.5f ? rnd(0, 20) : rnd(0, 260); unit(other);
			for (int k = 0; k < 3; k++) objects[i].center[k] = renderer.eye[k] + other[k] * away;
			objects[i].radius = rnd(0, 1) < 0.5f ? rnd(0.005f, 0.4f) : rnd(0.1f, 6.f); objects[i].tier = (int)rnd(0, 4.99f); objects[i].least_pixels = "\0\5\7\36"[(int)rnd(0, 3.99f)]; /* (Blood Gulch's models') */
			if (rnd(0, 1) < 0.5f) /* at the very edge of one of the tests */
			{
				int const p = (int)rnd(0, 7.99f); float d = 0.f, want = -objects[i].radius + rnd(-0.2f, 0.2f);
				if (p < 6)
				{
					const float *plane = viewport.viewFrustum.planes[p].v;
					for (int k = 0; k < 3; k++) d += plane[k] * objects[i].center[k];
					d += plane[3] / WORLD_SCALE; for (int k = 0; k < 3; k++) objects[i].center[k] += plane[k] * (want - d);
				}
				else for (int k = 0; k < 3; k++)
				{
					float const small = objects[i].radius * 2.f * renderer.pixels_per_unit * (renderer.view_total > 2 ? 0.6f : 1.f) / 1.5f;
					objects[i].center[k] = renderer.eye[k] + (0.8f * forward[k] + 0.2f * other[k]) * (p == 6 ? renderer.fog_end + objects[i].radius : small) * rnd(0.98f, 1.02f);
				}
			}
		}
		memset(kept, 0x55, sizeof(kept)); n64_render_sift(objects[0].center, sizeof(objects[0]), count, (void *)kept);
		memset(in_order, 0x55, sizeof(in_order)); sift_in_order(objects[0].center, sizeof(objects[0]), count, (void *)in_order);
		if (memcmp(kept, in_order, sizeof(kept))) return printf("view %d: the order of the sides changes what is kept\n", view), 1;
		for (int i = 0; i < count; i++)
		{
			int const in = kept[i >> 5] >> (i & 31) & 1;
			object_in_view = object_past_range = 0; tests(&objects[i]); all++, drawn += object_in_view, looked += in, past += object_in_view && object_past_range; if (renderer.view_total == 2) two[!hills.two_views_pixels] += object_in_view && object_past_range; near_edge += in && !object_in_view;
			if (object_in_view && !in) return printf("view %d: object %d is in it and was left out\n", view, i), 1;
		}
	}
	printf("%" PRId64 " objects, %" PRId64 " in the view, %" PRId64 " kept, %" PRId64 " in the view past the range, %" PRId64 " and %" PRId64 " with two views\n", all, drawn, looked, past, two[0], two[1]);
	/* (and of those with two views enough by a file's own pixels, and by none) */
	return drawn < 200000 || past < 20000 || two[0] < 2000 || two[1] < 2000 || looked - drawn > (all - drawn) * 4 / 10 ? 2 : 0;
}
'''


@unittest.skipIf(CC is None, 'no C compiler')
class FirstLookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        code = RENDER.read_text(encoding='latin-1').replace('\r\n', '\n')
        start = code.index('void n64_render_sift(')
        cls.sift = code[start:code.index('\n}\n', start) + 3]
        first = '\t\t\t\torder[p] = order[0];\n\t\t\t\torder[0] = plane;\n'
        assert cls.sift.count(first) == 1
        cls.in_order = cls.sift.replace(first, '').replace('void n64_render_sift(', 'static void sift_in_order(')
        body = code[code.index('\nstatic void render_object(const struct n64_object *object)\n{'):]
        first, last = body.index('\tif (!renderer.first_person)\n\t{\n'), body.index('\tobject_in_view = 1;\n')
        horizon = (SOURCES / 'n64_horizon.h').read_text(encoding='latin-1').replace('\r\n', '\n')
        start = horizon.index('static float horizon_least_pixels(')
        names = r'#define (?:N64_TIER_ACTOR|HORIZON_(?:ACTOR|OBJECT)_PIXELS) .*\n'
        least = ''.join(re.findall(names, (SOURCES / 'n64.h').read_text(encoding='latin-1') + horizon)) + horizon[start:horizon.index('\n}\n', start) + 3]
        cls.tests = (least + 'static void tests(const struct n64_object *object)\n{\n\tstruct model_record record = {1}, *model = &record; T3DVec3 center; int far = 0; float flare_distance_squared = 0.f;\n'
                     + body[first:last] + '\tobject_in_view = 1; (void)far; (void)flare_distance_squared;\n}\n')

    def run_c(self, sift):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'program'
            made = subprocess.run([CC, '-std=gnu11', '-O2', '-w', '-ffp-contract=off', '-x', 'c', '-', '-o', str(program), '-lm'],
                                  input=PRELUDE + sift + self.in_order + self.tests + VIEWS, text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:4000])
            ran = subprocess.run([str(program)], text=True, capture_output=True)
            return ran.returncode, ran.stdout

    def test_keeps_all_that_is_in_the_view(self):
        code, text = self.run_c(self.sift)
        self.assertEqual(code, 0, text)

    def test_faults_are_found(self):
        for right, wrong in (
                ('renderer.cull_eye[0], eye_y = renderer.cull_eye[1], eye_z = renderer.cull_eye[2]', 'renderer.eye[0], eye_y = renderer.eye[1], eye_z = renderer.eye[2]'),
                ('plane[0] * renderer.cull_shift[0] + plane[1] * renderer.cull_shift[1] + plane[2] * renderer.cull_shift[2] +', ''),
                ('/ WORLD_SCALE + 1.f;', '/ WORLD_SCALE - 0.5f;'),
                ('+ plane[3] + radius < 0.f', '+ plane[3] < 0.f'),
                ('\t\t\t\torder[p] = order[0];\n', ''),
                ('renderer.fog_end + 1.f', 'renderer.fog_end - 1.f'),
                ('renderer.fog && !renderer.horizon', 'renderer.fog'),
                ('(range + radius) * (range + radius)', 'range * range'),
                ('/ 1.5f;', '/ 1.6f;'),
                ('? 0.6f : 1.f)', '? 0.5f : 1.f)'),
                ('if ((i & 31) == 31 || i == count - 1)', 'if ((i & 31) == 31)'),
                ('(unsigned long)in << (i & 31)', '1UL << (i & 31)')):
            with self.subTest(fault=wrong):
                self.assertEqual(self.sift.count(right), 1)
                self.assertNotEqual(self.run_c(self.sift.replace(right, wrong))[0], 0)


    def least(self, rule):
        """horizon_least_pixels by kind (a vehicle, scenery, a body with Halo's own least size), for 1, 2 and 3 views, with
        a file that gives 0 and 8 pixels"""
        check = r'''
int main(void)
{
	for (hills.two_views_pixels = 0; hills.two_views_pixels < 9; hills.two_views_pixels += 8)
		for (renderer.view_total = 1; renderer.view_total < 4; renderer.view_total++)
		{
			struct n64_object vehicle = {.tier = N64_TIER_ACTOR}, scenery = {.tier = N64_TIER_ACTOR + 1}, body = {.tier = N64_TIER_ACTOR, .least_pixels = 4};
			printf("%g %g %g\n", horizon_least_pixels(&vehicle), horizon_least_pixels(&scenery), horizon_least_pixels(&body));
		}
	return 0;
}
'''
        code = self.tests[:self.tests.index('static void tests(')]
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'program'
            made = subprocess.run([CC, '-std=gnu11', '-w', '-x', 'c', '-', '-o', str(program), '-lm'],
                                  input=PRELUDE + rule(code) + check, text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:4000])
            return subprocess.run([str(program)], text=True, capture_output=True, check=True).stdout.splitlines()

    def test_least_size_past_the_range(self):
        """a map's file may let two views' vehicles and scenery end sooner; never one view's, nor a body"""
        right = ['2.5 5 1.7', '5 5 2', '5 5 1.7', '2.5 5 1.7', '8 8 2', '5 5 1.7']
        self.assertEqual(self.least(lambda code: code), right)
        for wrong in ('renderer.view_total == 2 && level.', 'level.'), ('horizon->header->two_views_pixels)', 'horizon)'):
            self.assertNotEqual(self.least(lambda code: code.replace(*wrong, 1)), right, wrong)


if __name__ == '__main__':
    unittest.main()
