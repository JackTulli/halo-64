"""The level's leaf at a point (source/physics/collision_bsp.c, n64_level_test_point): an answer that is kept is the one that the walk
through the level gives for that point, to the bit, and a new level forgets them all. The game's own functions, cut from its file,
are compiled for this machine with a stand-in for the walk; no map is needed."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'source'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

PRELUDE = r'''
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef float real;
enum { FALSE, TRUE, NONE = -1 };
#define NUMBEROF(array) ((int)(sizeof(array)/sizeof((array)[0])))
#define csmemset memset
typedef union { real n[3]; struct { real x, y, z; }; } real_point3d;
struct n64_batch_sphere { int leaf_index; };
static struct n64_batch_sphere const *n64_sphere_batch_get(real_point3d const *point) { return NULL; }
static int level, walks;
static int global_bsp3d_get(void) { return level; }
static int bsp3d_test_point(int bsp, int node, real_point3d const *point)
{
	unsigned const *w = (unsigned const *)point; unsigned h = bsp*2654435761u;
	int k;
	walks++;
	for (k = 0; k < 3; k++) h = (h ^ w[k])*2654435761u, h ^= h >> 15;
	return h % 5 ? (int)(h >> 1) : NONE;
}
'''

MAIN = r'''
static uint64_t seed = 88172645463325252ull;
static unsigned rnd(void) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return seed >> 32; }
int main(void)
{
	real const strange[] = {0.f, -0.f, NAN, INFINITY, 1.f, -1.f};
	static real_point3d points[300]; long n, asked = 0; int k, old;

	for (level = 1; level < 60; level++)
	{
		if (level % 2) /* (else the same points in another level) */
			for (k = 0; k < 300; k++) for (n = 0; n < 3; n++) points[k].n[n] = rnd() % 5 ? (int)(rnd() % 9) / 4.f : strange[rnd() % 6];
		points[0].x = points[0].y = points[0].z = 0.f;
		n64_level_points_forget();
		for (n = 0; n < 20000; n++)
		{
			real_point3d const *point = &points[rnd() % (n % 3 ? 20 : 300)];
			int leaf;
			old = walks; leaf = n64_level_test_point(point); asked++; n64_walks += walks - old;
			if (leaf != bsp3d_test_point(level, 0, point)) return printf("level %d: another leaf at %g %g %g\n", level, point->x, point->y, point->z), 1;
		}
	}
	return printf("%ld asked, %ld walks\n", asked, n64_walks), n64_walks > asked*0.7;
}
'''


def text_of(path):
    return (SOURCE / path).read_text(encoding='latin-1').replace('\r\n', '\n')


def cut(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first + len(start)) + len(end)]


@unittest.skipUnless(CC, 'no C compiler on this machine')
class LevelPointTests(unittest.TestCase):
    def run_c(self, change=lambda text: text):
        code = text_of('physics/collision_bsp.c')
        text = change(cut(code, 'enum\n{\n\tN64_LEVEL_POINT_BITS = ', 'n64_level_points[1 << N64_LEVEL_POINT_BITS] __attribute__((aligned(16)));\n') +
                      cut(code, 'void n64_level_points_forget(\n', '\n}\n') + cut(code, 'long n64_level_test_point(\n', '\n}\n'))
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'points'
            made = subprocess.run([CC, '-std=gnu11', '-O2', '-w', '-fno-strict-aliasing', '-x', 'c', '-', '-o', str(program), '-lm'],
                                  input=PRELUDE + re.sub(r'\blong\b', 'int', text).replace('2654435761UL', '2654435761U') + 'static long n64_walks;\n' + MAIN, text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:3000])
            return subprocess.run([str(program)], text=True, capture_output=True)

    def test_kept_is_walked(self):
        ran = self.run_c()
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)

    def test_faults_are_found(self):
        """an answer kept for a point that is the same in two of three numbers, for another level, or from the start"""
        for rule, fault in ((' || n64_level_points[slot].z != bits[2]', ''), ('n64_level_points[slot].x != bits[0] || ', ''),
                            ('\tcsmemset(n64_level_points, 0, sizeof(n64_level_points));\n', ''), ('.leaf_index = leaf_index;', '.leaf_index = NONE;')):
            def change(text):
                self.assertEqual(text.count(rule), 1, rule)
                return text.replace(rule, fault)
            with self.subTest(rule=rule):
                self.assertIn('another leaf', self.run_c(change).stdout)

    def test_a_new_level_forgets(self):
        """scenario.c: every place that sets the level's tree forgets the answers before anybody asks"""
        code = text_of('scenario/scenario.c')
        places = [m.end() for m in re.finditer(r'\bglobal_bsp3d = (?!NULL)[^;]*;\n', code)]
        self.assertEqual(len(places), 1)
        self.assertTrue(code[places[0]:].startswith('#ifdef HALO_N64\n\t\t\tn64_level_points_forget();\n#endif\n'))


if __name__ == '__main__':
    unittest.main()
