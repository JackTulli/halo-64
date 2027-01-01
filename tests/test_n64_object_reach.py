"""Where each object is, in four bytes (source/objects/objects.h): an object that a ray, a pill or a place leaves out by them is one
that its bounding sphere's own test leaves out. The game's own functions, cut from its files, are compiled for this machine; no map
is needed."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

PRELUDE = r'''
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef unsigned char boolean;
typedef float real;
enum { FALSE, TRUE, NONE = -1, MAXIMUM_OBJECTS_PER_MAP = 512 };
#define ABS(x) ((x>=0) ? (x) : -(x))
#define MIN(a,b) ((a)>(b)?(b):(a))
#define MAX(a,b) ((a)>(b)?(a):(b))
typedef union { real n[3]; struct { real x, y, z; }; } real_point3d;
typedef union { real n[3]; struct { real i, j, k; }; } real_vector3d;
struct object_datum { struct { real_point3d bounding_sphere_center; real bounding_sphere_radius; } object; };
static void set_real_point3d(real_point3d *p, real x, real y, real z) { p->x = x; p->y = y; p->z = z; }
static real distance_squared3d(real_point3d const *a, real_point3d const *b)
{
	real x = b->x - a->x, y = b->y - a->y, z = b->z - a->z;
	return x*x + y*y + z*z;
}
'''

MAIN = r'''
static uint64_t seed = 88172645463325252ull;
static unsigned rnd(void) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return seed >> 32; }
static double fr(double a, double b) { return a + (b - a)*(rnd() / 4294967296.); }
static double some(double least, double most) { return least*pow(most/least, fr(0, 1)); }
static void any_way(double *d) { double l; do { int k; for (k = 0; k < 3; k++) d[k] = fr(-1, 1); l = sqrt(d[0]*d[0] + d[1]*d[1] + d[2]*d[2]); } while (l > 1 || l < 0.05); d[0] /= l; d[1] /= l; d[2] /= l; }
static long asked, reached, left;
static int ask(int ray, real_point3d const *point, real_vector3d const *vector, real radius, struct object_datum const *object, struct n64_reach_box const *box)
{
	boolean hit = ray ? fast_vector_intersects_sphere(point, vector, &object->object.bounding_sphere_center, object->object.bounding_sphere_radius) :
		point_in_sphere(point, &object->object.bounding_sphere_center, object->object.bounding_sphere_radius + radius);
	boolean out;

	n64_object_reach_set(77, object);
	out = n64_object_out_of_box(0x12340000 | 77, box);
	asked++; reached += hit; left += out;
	if (hit && out)
		return printf("%s from %g %g %g by %g %g %g, radius %g: the object at %g %g %g, radius %g, is left out\n", ray ? "ray" : "place", point->x, point->y, point->z,
			vector->i, vector->j, vector->k, radius, object->object.bounding_sphere_center.x, object->object.bounding_sphere_center.y, object->object.bounding_sphere_center.z, object->object.bounding_sphere_radius), 1;
	return 0;
}
int main(void)
{
	static double const size[] = {1, 30, 200, 490, 6000};
	real const strange[] = {NAN, INFINITY, -INFINITY, 1e30f, -1e30f, 499.9f, -500.f, 3999.f, 1e6f};
	long n; int k, m, i;

	n64_object_reaches_forget();
	for (n = 0; n < TRIES; n++)
	{
		double where = size[n % 5], d[3], e[3], length = some(0.01, 7000), along, l;
		real_point3d point; real_vector3d vector; real radius = n % 7 ? some(0.01, 60) : -some(0.01, 3);
		struct n64_reach_box ray, place; struct object_datum object;

		any_way(d);
		for (k = 0; k < 3; k++) { point.n[k] = fr(-where, where); vector.n[k] = d[k]*length; }
		n64_reach_box_from_vector(&ray, &point, &vector);
		n64_reach_box_from_sphere(&place, &point, radius);
		for (m = 0; m < 8; m++)
		{
			/* beside the ray, or before or after it, just about as far off as the sphere reaches */
			any_way(e);
			l = e[0]*d[0] + e[1]*d[1] + e[2]*d[2];
			along = m % 4 == 0 ? 0 : m % 4 == 1 ? length : fr(0, length);
			if (m % 4 > 1) { for (k = 0; k < 3; k++) e[k] -= l*d[k]; l = sqrt(e[0]*e[0] + e[1]*e[1] + e[2]*e[2]); for (k = 0; k < 3; k++) e[k] /= l; }
			object.object.bounding_sphere_radius = m % 3 ? some(0.001, 20) : 0;
			l = object.object.bounding_sphere_radius*(1 + fr(-1e-3, 1e-3)) + (rnd() % 2 ? 0 : fr(0, length/400));
			for (k = 0; k < 3; k++) object.object.bounding_sphere_center.n[k] = point.n[k] + d[k]*along + e[k]*l;
			if (ask(1, &point, &vector, 0, &object, &ray)) return 1;
			/* and about the place */
			l = fabs(object.object.bounding_sphere_radius + radius)*(1 + fr(-1e-6, 1e-6));
			for (k = 0; k < 3; k++) object.object.bounding_sphere_center.n[k] = point.n[k] + e[k]*l;
			if (ask(0, &point, &vector, radius, &object, &place)) return 1;
			/* (numbers that are none, or too large) */
			if (n % 50 == 0)
			{
				i = rnd() % 4;
				if (i < 3) object.object.bounding_sphere_center.n[i] = strange[rnd() % 9]; else object.object.bounding_sphere_radius = strange[rnd() % 9];
				if (ask(1, &point, &vector, 0, &object, &ray) || ask(0, &point, &vector, radius, &object, &place)) return 1;
				{
					real_point3d p = point; real_vector3d v = vector; struct n64_reach_box box;
					p.n[rnd() % 3] = strange[rnd() % 9]; v.n[rnd() % 3] = strange[rnd() % 9];
					n64_reach_box_from_vector(&box, &p, &v); if (ask(1, &p, &v, 0, &object, &box)) return 1;
					n64_reach_box_from_sphere(&box, &p, radius); if (ask(0, &p, &v, radius, &object, &box)) return 1;
				}
			}
		}
	}
	/* an entry that is not known is in every box */
	n64_object_reaches_forget();
	for (n = 0; n < 20000; n++)
	{
		real_point3d point; struct n64_reach_box box;
		for (k = 0; k < 3; k++) point.n[k] = n % 9 ? fr(-4100, 4100) : strange[rnd() % 9];
		n64_reach_box_from_sphere(&box, &point, some(0.01, 2000));
		if (n64_object_out_of_box(78, &box)) return printf("an unknown object is left out\n"), 1;
	}
	n = asked; k = reached;
	/* what it is for: in a level 200 units wide, the objects that are far from a pill or a short ray */
	for (left = asked = m = 0; m < 20000; m++)
	{
		real_point3d point = {{fr(-100, 100), fr(-100, 100), fr(-10, 10)}}; real_vector3d vector = {{fr(-3, 3), fr(-3, 3), fr(-1, 1)}};
		struct object_datum object = {{{{fr(-100, 100), fr(-100, 100), fr(-10, 10)}}, some(0.2, 4)}}; struct n64_reach_box box;
		n64_reach_box_from_vector(&box, &point, &vector); if (ask(1, &point, &vector, 0, &object, &box)) return 1;
		n64_reach_box_from_sphere(&box, &point, 1.f); if (ask(0, &point, &vector, 1.f, &object, &box)) return 1;
	}
	return printf("%ld asked, %d in reach; of %ld far ones %ld left out\n", n, k, asked, left), left < asked*0.95 || k < n/10;
}
'''


def text_of(path):
    return (ROOT / path).read_text(encoding='latin-1').replace('\r\n', '\n')


def cut(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first + len(start)) + len(end)]


def whole_words(text):
    """(the N64's long is 32 bits)"""
    return re.sub(r'\b(\d+)UL\b', r'\1U', re.sub(r'\b(\d+)L\b', r'\1', re.sub(r'\blong\b', 'int', text)))


@unittest.skipUnless(CC, 'no C compiler on this machine')
class ObjectReachTests(unittest.TestCase):
    def run_c(self, change=lambda text: text, tries=300000):
        header, code = text_of('source/objects/objects.h'), text_of('source/objects/objects.c')
        text = cut(header, '#define N64_OBJECT_REACH_UNKNOWN', '\n}\n#endif\n')[:-len('#endif\n')]
        text += cut(code, 'unsigned long n64_object_reaches[', ';\n') + cut(code, 'unsigned long n64_objects_listed[', ';\n') + cut(code, '#define N64_OBJECT_REACH(', '\n')
        text += ''.join(cut(code, start, '\n}\n') for start in (
            'void n64_object_reaches_forget(\n', 'static void n64_object_reach_set(\n',
            'static void n64_reach_box_make(\n', 'void n64_reach_box_from_sphere(\n', 'void n64_reach_box_from_vector(\n'))
        math = text_of('source/math/real_math.c')
        tests = cut(math, 'boolean fast_vector_intersects_sphere(\n', '\n}\n') + cut(text_of('source/math/real_math.h'), '__inline boolean point_in_sphere(\n', '\n}\n').replace('__inline', 'static')
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'reach'
            # (the N64's CPU has no fused multiply-add)
            made = subprocess.run([CC, '-std=gnu11', '-O2', '-w', '-ffp-contract=off', '-x', 'c', '-', '-o', str(program), '-lm'],
                                  input=PRELUDE + tests + whole_words(change(text)) + MAIN.replace('TRIES', str(tries)), text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:3000])
            return subprocess.run([str(program)], text=True, capture_output=True)

    def test_left_out_is_out_of_reach(self):
        ran = self.run_c()
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)

    def test_the_room_is_needed(self):
        """without the room for the float sums, or with a square that is too small, an object in reach is lost, and the test finds it"""
        for rule, fault in (('(1.f / 256.f)', '0.f'), ('(unsigned long)(long)(radius * 4.f) + 1', '(unsigned long)(long)(radius * 4.f) - 1'), ('ABS(radius)', 'radius')):
            def change(text):
                self.assertEqual(text.count(rule), 1, rule)
                return text.replace(rule, fault)
            with self.subTest(rule=rule):
                self.assertIn('is left out', self.run_c(change).stdout)

    def test_who_writes_a_sphere_writes_the_entry(self):
        """every place in the game that writes an object's bounding sphere calls n64_object_reach_set after it"""
        writes = re.compile(r'object\.bounding_sphere_(?:center|radius)(?:\.\w+|\.n\[\w+\])?\s*[-+*/]?=(?!=)|'
                            r'(?:transform_point|set_real_point3d|memcpy|memset)\([^;]*&?\w+->object\.bounding_sphere_center\);')
        found = []
        for folder in ('source', 'port/n64'):
            for path in sorted((ROOT / folder).rglob('*.[ch]')):
                text = path.read_text(encoding='latin-1').replace('\r\n', '\n')
                if 'bounding_sphere_' not in text:
                    continue
                for write in writes.finditer(text):
                    after = text[write.end():text.index('\n}\n', write.end())]
                    found.append(path.name)
                    self.assertIn('n64_object_reach_set(', after, f'{path.name}: {write[0]}')
        self.assertEqual(set(found), {'objects.c'})
        self.assertGreaterEqual(len(found), 6)


if __name__ == '__main__':
    unittest.main()
