"""The level's view test (n64_render.c: batch_in_frustum for the far hills; box_in_view, sides_to_ask and batch_in_view for the
clusters, groups and batches) asks one corner of a box at each side of the view. It must answer as the test of all eight
corners does (t3d_frustum_vs_aabb, t3d_frustum_vs_aabb_s16), to the last bit: another order of the same sum, or >= for >,
already changes an answer. A batch in a box is not asked about the sides the box lies wholly inside of, nor about the fog
when the box's farthest place is before its end (batches_within_fog): it must get the same answer as if it were. The game's own
code, cut from its file, is compiled for this machine; no map is needed."""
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
		struct view_side sides[6];
		const struct view_side *ask[7];
		struct level_batch batch;
		/* (the box of a batch, and one about it: of a group or a cluster) */
		int16_t box[6], large[6];
		float corners[6], large_corners[6], farthest = 0.f;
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
		make_view_sides(&frustum, sides);
		wrong_view += box_in_view(sides, corners) != in;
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


@unittest.skipUnless(CC, 'needs a C compiler')
class FrustumCornersTests(unittest.TestCase):
    def setUp(self):
        text = SOURCE.read_text(encoding='latin-1').replace('\r\n', '\n')
        self.functions = text[text.index('struct view_side\n{'):text.index('};', text.index('struct view_side\n{')) + 3] + '\n'.join(
            re.search(r'^static [^\n;]*\b%s\([^;{]*\)\n\{\n.*?\n\}\n' % name, text, re.M | re.S).group()
            for name in ('batch_in_frustum', 'make_view_sides', 'box_in_view', 'sides_to_ask', 'batch_in_view', 'batch_beyond_fog', 'batches_within_fog'))

    def answers(self, functions):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'corners.c', Path(folder) / 'corners'
            source.write_text(TEST.replace('FUNCTIONS', functions), encoding='latin-1')
            # (as the VR4300 does it: no multiply and add in one)
            subprocess.run([CC, '-O2', '-w', '-ffp-contract=off', '-o', str(program), str(source), '-lm'], check=True)
            return subprocess.run([str(program)], check=True, capture_output=True, text=True).stdout

    def test_one_corner_answers_for_all_eight(self):
        self.assertEqual(self.answers(self.functions), 'enough of each 0 0 0')

    def test_faults_are_found(self):
        for right, wrong in (('plane[k] > 0.f ? 3 + k : k;', 'plane[k] > 0.f ? k : 3 + k;'),          # the corner farthest outside
                             ('sides[i].least = -plane[3];', 'sides[i].least = -plane[3] - 1.f;'),    # a side a little too far out
                             ('box[7 - side->inner[2]]', 'box[side->inner[2]]'),                      # inside by one corner of two
                             ('\t\t\t*ask++ = side;\n\t}\n\t*ask = NULL;', '\t\t\t*ask++ = side;\n\t}\n\tif (ask[-1] == sides + 5)\n\t\task--;\n\t*ask = NULL;'),  # the last side not asked
                             ('fabsf((float)fog_eye[k] - box[k])', '0.f'),                            # the fog from one end of the box
                             ('return d[0] * d[0] + d[1] * d[1] + d[2] * d[2] <= fog', 'return d[0] * d[0] + d[1] * d[1] <= fog')):
            with self.subTest(wrong):
                self.assertEqual(self.functions.count(right), 1, right)
                self.assertNotEqual(self.answers(self.functions.replace(right, wrong)), 'enough of each 0 0 0')


if __name__ == '__main__':
    unittest.main()
