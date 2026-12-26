"""A ray's way back out of solid ground (collision_test_vector's last loop, 1/4096 unit a step) with the N64's shortcut
(n64_bsp3d_skip_solid) against the loop without it, on made-up trees: the same t, place and leaf, to the bit. The game's own
code, cut from its files, is compiled for this machine; no map is needed."""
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
#include <stdlib.h>
#include <string.h>
#include <limits.h>
typedef float real;
enum { NONE = -1 };
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define NUMBEROF(a) (sizeof(a)/sizeof((a)[0]))
struct tag_block { int count; void *address; void *definition; };
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)(block)->address + (index))
'''

# (two ways out of one text: the loop as it is on other machines, and the N64's)
WAYS_BACK = r'''
static struct bsp3d level;
static long asked;
struct back { real t; real_point3d point; struct { int leaf_index; } location; real_plane3d plane; };
static struct bsp3d *global_bsp3d_get(void) { return &level; }
static void scenario_location_from_point(void *location, real_point3d const *point) { asked++; *(int *)location = bsp3d_test_point(&level, 0, point); }
#undef HALO_N64
static void way_back_old(real_point3d const *point, real_vector3d const *vector, struct back *collision)
{
	LOOP
}
#define HALO_N64
static void way_back_new(real_point3d const *point, real_vector3d const *vector, struct back *collision)
{
	LOOP
}
static uint64_t seed = 88172645463325252ull;
static unsigned rnd(void) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return seed >> 32; }
static real fr(real a, real b) { return a + (b - a)*(rnd()/4294967296.f); }
static real_vector3d way(void)
{
	real_vector3d v; real l;
	do { v.i = fr(-1, 1); v.j = fr(-1, 1); v.k = fr(-1, 1); l = sqrtf(v.i*v.i + v.j*v.j + v.k*v.k); } while (l < 0.1f);
	v.i /= l; v.j /= l; v.k /= l;
	return v;
}
static long rays, long_rays, opened, asked_old, asked_new, most_new, endless; static int counted = 1;
/* 0: the same to the bit */
static int compare(real_point3d const *point, real_vector3d const *vector, real t, real_vector3d const *normal)
{
	struct back a, b; long count; real along = normal->i*vector->i + normal->j*vector->j + normal->k*vector->k, step = along != 0.f ? 0.00024414062f/fabsf(along) : 1.f;
	memset(&a, 0, sizeof(a)); a.t = t; a.plane.n = *normal; a.location.leaf_index = NONE; b = a;
	/* (a step of nothing, by an endless ray: the plain loop never ends in solid ground. The shortcut does) */
	if (t > 0.f && t - step == t) { asked = 0; way_back_new(point, vector, &b); endless++; return asked > 40 && printf("%ld places of an endless ray\n", asked); }
	asked = 0; way_back_old(point, vector, &a); count = asked; asked = 0; way_back_new(point, vector, &b);
	rays++;
	if (counted) long_rays += count > 1000, opened += count > 1000 && a.location.leaf_index != NONE, asked_old += count, asked_new += asked, most_new = MAX(most_new, asked);
	if (!memcmp(&a, &b, sizeof(a))) return 0;
	printf("ray %ld differs: point %.9g %.9g %.9g vector %.9g %.9g %.9g t %.9g normal %.9g %.9g %.9g: t %.9g %.9g, leaf %d %d, %ld and %ld places\n", rays, point->x, point->y, point->z,
		vector->i, vector->j, vector->k, t, normal->i, normal->j, normal->k, a.t, b.t, a.location.leaf_index, b.location.leaf_index, count, asked);
	return 1;
}
'''

STORED = r'''
#ifdef BSP_CHILD_BIAS
#define STORED_CHILD(child) (((child) >= 0 || (child) == NONE ? (child) : -2 - ((child) & INT_MAX)) - BSP_CHILD_BIAS)
#else
#define STORED_CHILD(child) (sizeof(bsp_flagged_index) > 2 || (child) >= 0 || (child) == NONE ? (child) : 0x8000 | ((child) & INT_MAX))
#endif
'''

MADE_UP = STORED + r'''
enum { NODES = 300 };
static struct bsp3d_node nodes[NODES]; static real_plane3d planes[NODES]; static int node_total, leaf_total;
static real size; static int kind, solid;
static real round_place(void) { return size*((int)(rnd() % 65) - 32)/32.f; }
static int make(int depth, int ways)
{
	int at = node_total++, side;
	if (kind == 1) { planes[at].n.i = planes[at].n.j = planes[at].n.k = 0; (&planes[at].n.i)[rnd() % 3] = rnd() % 2 ? 1 : -1; planes[at].d = round_place(); }
	else { planes[at].n = way(); planes[at].d = fr(-size, size)*0.7f; }
	nodes[at].plane_designator = at;
	for (side = 0; side < 2; side++)
	{
		int child = depth < ways && node_total < NODES - ways && rnd() % 16 > 2 ? make(depth + 1, ways) : (int)(rnd() % 100) >= solid ? (int)(INT_MIN | leaf_total++) : NONE;
		nodes[at].children[side] = STORED_CHILD(child);
	}
	return at;
}
int main(void)
{
	int tree, ray, k;
	level.nodes.address = nodes; level.planes.address = planes;
	for (tree = 0; tree < 600; tree++)
	{
		/* (from a room to far more than the largest map, where a float's own step is wider than the walk's) */
		static real const sizes[] = {4, 4, 32, 32, 256, 256, 4096, 65536};
		node_total = leaf_total = 0; size = sizes[rnd() % NUMBEROF(sizes)]; kind = tree % 3; solid = tree % 2 ? 97 : 70;
		if (tree % 50 == 0) size = 1; /* (so that a ray can cross more than 64 of the planes below) */
		make(0, tree % 10 == 9 ? 0 : 1 + rnd() % 14); /* (some of one node) */
		if (tree % 50 == 0) /* (a long way down, all of it crossed: more parts wait than there is room for) */
			for (k = 0, node_total = 100, kind = 1; k < 100; k++)
			{
				planes[k].n.i = 1; planes[k].n.j = planes[k].n.k = 0; planes[k].d = size*(k - 50)/64; nodes[k].plane_designator = k;
				nodes[k].children[0] = k % 9 == 8 ? STORED_CHILD((int)(INT_MIN | k)) : STORED_CHILD(NONE); nodes[k].children[1] = k < 99 ? STORED_CHILD(k + 1) : STORED_CHILD(NONE);
			}
		for (ray = 0; ray < 60; ray++)
		{
			real_point3d point; real_vector3d vector = way(), normal = way(), across = way(); real t = rnd() % 3 ? fr(0, 1) : 1.f, length = rnd() % 8 ? fr(0, 12) : fr(0, 60), l;
			for (k = 0; k < 3; k++) (&point.x)[k] = kind == 1 ? round_place() : fr(-size, size)*0.8f;
			vector.i *= length; vector.j *= length; vector.k *= length;
			if (kind == 1) { for (k = 0; k < 3; k++) (&vector.i)[k] = (int)(rnd() % 2)*((int)(rnd() % 33) - 16)*0.5f; t = (1 + rnd() % 8)/8.f; } /* (places right on the planes) */
			if (kind == 2) /* (planes that hold the ray itself: only the rounding tells the side) */
				for (k = rnd() % 4; k < node_total; k += 1 + rnd() % 8)
				{
					real_plane3d *plane = &planes[k]; across = way();
					plane->n.i = vector.j*across.k - vector.k*across.j; plane->n.j = vector.k*across.i - vector.i*across.k; plane->n.k = vector.i*across.j - vector.j*across.i;
					l = sqrtf(plane->n.i*plane->n.i + plane->n.j*plane->n.j + plane->n.k*plane->n.k); if (!(l > 0.f)) l = 1.f;
					plane->n.i /= l; plane->n.j /= l; plane->n.k /= l; plane->d = point.x*plane->n.i + point.y*plane->n.j + point.z*plane->n.k;
				}
			if (ray == 0) vector.i = vector.j = vector.k = 0.f; /* (no length) */
			if (ray == 1) normal.i = vector.j, normal.j = -vector.i, normal.k = 0.f; /* (along the surface: no way out of it) */
			if (ray == 2) normal.i = normal.j = normal.k = 0.f;
			if (ray == 3) (&vector.i)[rnd() % 3] = rnd() % 2 ? INFINITY : NAN;
			if (ray == 4) normal.i = rnd() % 2 ? INFINITY : NAN;
			if (ray == 5) normal.i *= 1e-3f, normal.j *= 1e-3f, normal.k *= 1e-3f; /* (long steps) */
			if (ray == 6) t = 0.f;
			if (ray == 7 && tree % 4 == 0) normal.i *= 1e6f, normal.j *= 1e6f, normal.k *= 1e6f, vector.i *= 1e3f; /* (steps of nothing) */
			counted = ray != 7 && size < 10000; /* (farther out the shortcut may do nothing) */
			if (compare(&point, &vector, t, &normal)) return 1;
		}
	}
	printf("%ld rays, %ld of more than 1,000 places, %ld of these to a leaf, %ld endless; places asked %ld and %ld, at most %ld for a ray\n", rays, long_rays, opened, endless, asked_old, asked_new, most_new);
	return long_rays < 5000 || opened < 500 || endless < 500 || asked_new > asked_old/20 ? 2 : 0;
}
'''

# one plane, open on one side, that holds the whole ray: the rounding of each place decides, and far from the map's middle
# the doubt's part for the coordinates is needed. (The doubt is far wider than these rays need: a sixteenth would do)
IN_A_PLANE = STORED + r'''
int main(void)
{
	static struct bsp3d_node node; static real_plane3d plane; static real const sizes[] = {256, 4096, 60000}; int n, k;
	level.nodes.address = &node; level.planes.address = &plane;
	for (n = 0; n < 30000; n++)
	{
		real_point3d point; real_vector3d vector = way(), across = way(), normal = way(); real length = fr(1, 128), f = fr(0, 1), l;
		for (k = 0; k < 3; k++) (&point.x)[k] = fr(-1, 1)*sizes[n % 3], (&vector.i)[k] *= length;
		plane.n.i = vector.j*across.k - vector.k*across.j; plane.n.j = vector.k*across.i - vector.i*across.k; plane.n.k = vector.i*across.j - vector.j*across.i;
		l = sqrtf(plane.n.i*plane.n.i + plane.n.j*plane.n.j + plane.n.k*plane.n.k); plane.n.i /= l; plane.n.j /= l; plane.n.k /= l;
		plane.d = (point.x + vector.i*f)*plane.n.i + (point.y + vector.j*f)*plane.n.j + (point.z + vector.k*f)*plane.n.k;
		node.children[0] = STORED_CHILD(NONE); node.children[1] = STORED_CHILD(NONE); node.children[rnd() % 2] = STORED_CHILD((int)INT_MIN);
		if (compare(&point, &vector, fr(0.05f, 1), &normal)) return 1;
	}
	printf("%ld rays, %ld of more than 1,000 places, %ld of these to a leaf\n", rays, long_rays, opened);
	return long_rays < 1000 || opened < 300 ? 2 : 0;
}
'''

# the walk's subtractions alone: any t, step and end, and the steps that lie right between two floats
SUBTRACTIONS = STORED + r'''
int main(void)
{
	static struct bsp3d_node node; static real_plane3d plane = {{{1, 0, 0}}, 0};
	long k, steps = 0, ties = 0;
	level.nodes.address = &node; level.planes.address = &plane;
	for (k = 0; k < 60000; k++)
	{
		/* (one plane, open below it: the walk ends at the plane or at 0) */
		real_point3d point = {0, 0, 0}; real_vector3d vector = {1, 0, 0}; real t = fr(0, 1), step = 0.00024414062f/expf(fr(-3, 4)), old, new; int count;
		if (k % 4 == 0) { int e; frexpf(t, &e); step = ldexpf((rnd() % 4096) + 0.5f, e - 24); ties++; } /* (half a unit over a whole number of t's units) */
		if (k % 4 == 1) t = ldexpf(1.f, -(int)(rnd() % 6)) - (rnd() % 3)*ldexpf(1.f, -24);
		if (step < t/20000) step = t/20000;
		plane.d = rnd() % 8 ? fr(0, t) : -1.f; node.children[0] = plane.d < 0.f ? STORED_CHILD(NONE) : STORED_CHILD((int)INT_MIN); node.children[1] = STORED_CHILD(NONE);
		old = t; do { old = MAX(old - step, 0.0f); steps++; } while (old > 0.f && !(old - plane.d < 0.f));
		for (new = t, count = 0; ; )
		{
			if (++count % 3 == 0) new = n64_bsp3d_skip_solid(&level, &point, &vector, new, step);
			new = MAX(new - step, 0.0f);
			if (!(new > 0.f) || new - plane.d < 0.f) break;
		}
		if (memcmp(&old, &new, 4)) return printf("t %.9g step %.9g down to %.9g: %.9g %.9g\n", t, step, plane.d, old, new), 1;
	}
	return printf("%ld steps, %ld walks with ties\n", steps, ties), 0;
}
'''


def text_of(path):
    return (SOURCE / path).read_text(encoding='latin-1').replace('\r\n', '\n')


def cut(text, start, end, past=False):
    first = text.index(start)
    last = text.index(end, first + len(start))
    return text[first:last + (len(end) if past else 0)]


def whole_words(text):
    """(the N64's long is 32 bits)"""
    for word, here in (('long', 'int'), ('LONG_MIN', 'INT_MIN'), ('LONG_MAX', 'INT_MAX')):
        text = re.sub(rf'\b{word}\b', here, text)
    return text


def game_code(change=lambda text: text):
    """the types, the tree's walk, the shortcut and the two ways back; change: to plant a fault in the shortcut"""
    math, header, code = text_of('math/real_math.h'), text_of('physics/bsp3d.h'), text_of('physics/bsp3d.c')
    loop = cut(text_of('physics/collisions.c'), 'real vector_dot = dot_product3d(vector, &collision->plane.n);', 'while (collision->location.leaf_index == NONE);', True)
    point = cut(text_of('physics/collisions.c'), '#define COLLISION_POINT_FROM_LINE3D(', 'while (0)\n', True)
    dot = re.search(r'^__inline \w+ \*?dot_product3d\([^;{]*\{.*?^\}\n', math, re.M | re.S)[0].replace('__inline', 'static', 1)
    walk = cut(code, 'long bsp3d_test_point(', '\n}\n', True)
    skip = change(cut(code, '#ifdef HALO_N64\n/* A walk back along a ray', '\n#endif\n', True))
    return '\n'.join((PRELUDE, cut(math, 'union real_point2d\n', 'union real_vector4d\n'), cut(math, 'struct real_plane3d\n', 'typedef struct real_plane3d real_plane3d;', True), dot,
                      '#define HALO_N64', whole_words(cut(header, '/* ---------- macros */', '/* ---------- prototypes')), whole_words(walk + skip), point,
                      WAYS_BACK.replace('LOOP', whole_words(loop))))


def build(folder, *parts, form=()):
    program = Path(folder) / 'back'
    # (the N64's CPU has no fused multiply-add)
    made = subprocess.run([CC, '-std=gnu11', '-O2', '-w', '-fno-strict-aliasing', '-ffp-contract=off', *form, '-x', 'c', '-', '-o', str(program), '-lm'],
                          input='\n'.join(parts), text=True, capture_output=True)
    if made.returncode:
        raise AssertionError(made.stderr[:3000])
    return program


@unittest.skipUnless(CC, 'no C compiler on this machine')
class RayBackStepTests(unittest.TestCase):
    def ran(self, *parts, form=()):
        with tempfile.TemporaryDirectory() as folder:
            return subprocess.run([str(build(folder, *parts, form=form))], text=True, capture_output=True, timeout=300) # (a walk without an end is a fault too)

    def test_the_way_back(self):
        """600 trees, 60 rays each: rays without a length, along a surface, not numbers, right on planes, in the planes"""
        for form in ((), ('-DHALO_N64_CAMPAIGN',)): # (the two sizes of a tree's node)
            done = self.ran(game_code(), MADE_UP, form=form)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_ray_in_a_plane(self):
        done = self.ran(game_code(), IN_A_PLANE)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_the_subtractions(self):
        done = self.ran(game_code(), SUBTRACTIONS)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_a_fault_is_seen(self):
        """without the doubt at a plane, or its part for the coordinates; with a full list of waiting parts taken for solid
        ground; and with one product for the many subtractions: the bits differ"""
        for part, there, fault in ((MADE_UP, '1.f/512 + (', '0.f*('), (IN_A_PLANE, '1.f/512 + (', '1.f/512 + 0.f*('),
                                   (MADE_UP, 'NUMBEROF(waiting))\n\t\t\t\treturn t;', 'NUMBEROF(waiting))\n\t\t\t\treturn 0.f;'), (SUBTRACTIONS, 't = from.value;', 't = from.value = t - step*(int)((t - open_t)/step);')):
            text = game_code()
            self.assertEqual(text.count(there), 1)
            self.assertEqual(self.ran(game_code(lambda code: code.replace(there, fault)), part).returncode, 1, there)


if __name__ == '__main__':
    unittest.main()
