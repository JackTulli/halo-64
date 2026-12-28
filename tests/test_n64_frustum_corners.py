"""The level's view test (batch_in_frustum and frustum_planes_inside, n64_render.c) asks one corner of a box at each side of
the view. It must answer as the test of all eight corners does (t3d_frustum_vs_aabb_s16), to the last bit: another order of
the same sum, or >= for >, already changes an answer. The game's own code, cut from its file, is compiled for
this machine; no map is needed."""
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
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef struct { struct { float v[4]; } planes[6]; } T3DFrustum;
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
	long in_view = 0, out = 0, left_out = 0, wrong_view = 0, wrong_inside = 0;

	for (int n = 0; n < 400000; n++)
	{
		T3DFrustum frustum;
		int16_t box[6];
		float corners[6];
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
		}
		for (int k = 0; k < 6; k++)
			corners[k] = box[k];
		for (int i = 0; i < 6; i++)
		{
			int count;

			side_of(frustum.planes[i].v, box);
			count = passing(frustum.planes[i].v, box);
			in &= count > 0;
			in_left &= count > 0 || left >> i & 1;
			inside |= (unsigned)(count == 8) << i;
		}
		wrong_view += batch_in_frustum(&frustum, box, box + 3, 0) != in;
		wrong_view += batch_in_frustum(&frustum, box, box + 3, left) != in_left;
		wrong_inside += frustum_planes_inside(&frustum, corners, corners + 3) != inside;
		in_view += in;
		out += !in;
		left_out += in != in_left;
	}
	printf("%s %ld %ld", in_view > 20000 && out > 20000 && left_out > 20000 ? "enough of each" : "too few of a kind", wrong_view, wrong_inside);
	return 0;
}
'''


@unittest.skipUnless(CC, 'needs a C compiler')
class FrustumCornersTests(unittest.TestCase):
    def test_one_corner_answers_for_all_eight(self):
        text = SOURCE.read_text(encoding='latin-1')
        functions = [re.search(r'^static [^\n;]*\b%s\([^;{]*\)\n\{\n.*?\n\}\n' % name, text, re.M | re.S).group()
                     for name in ('frustum_planes_inside', 'batch_in_frustum')]
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'corners.c', Path(folder) / 'corners'
            source.write_text(TEST.replace('FUNCTIONS', '\n'.join(functions)), encoding='latin-1')
            # (as the VR4300 does it: no multiply and add in one)
            subprocess.run([CC, '-O2', '-w', '-ffp-contract=off', '-o', str(program), str(source), '-lm'], check=True)
            made = subprocess.run([str(program)], check=True, capture_output=True, text=True)
        self.assertEqual(made.stdout, 'enough of each 0 0')


if __name__ == '__main__':
    unittest.main()
