"""The collision's quicker steps (source/physics) against the code that they stand for, on random shapes: a ray's walk, what a
pill's move cannot reach, the features' tests. The game's own functions, cut from its files, are compiled for this machine; no
map is needed."""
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
#include <limits.h>
#include <float.h>
typedef unsigned char byte;
typedef unsigned char boolean;
typedef float real;
enum { FALSE, TRUE, NONE = -1 };
enum { _x, _y, _z };
#define REAL_MAX FLT_MAX
#define _real_epsilon 0.0001f
#define square_root sqrtf
#define FLAG(bit) (1U << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define match_assert(file, line, what)
#define MIN(a, b) ((a) < (b) ? (a) : (b))
struct tag_block { int count; void *address; void *definition; };
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)(block)->address + (index))
'''

RANDOM = r'''
static uint64_t seed = 88172645463325252ull;
static unsigned rnd(void) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return seed >> 32; }
static real fr(real a, real b) { return a + (b - a) * (rnd() / 4294967296.f); }
static real_vector3d way(void)
{
	real_vector3d v; real l;
	do { v.i = fr(-1, 1); v.j = fr(-1, 1); v.k = fr(-1, 1); l = sqrtf(v.i*v.i + v.j*v.j + v.k*v.k); } while (l < 0.1f);
	if (rnd() % 4 == 0) { v.i = v.j = 0; v.k = l; if (rnd() % 2) { v.j = l; v.k = 0; } }
	v.i /= l; v.j /= l; v.k /= l;
	return v;
}
'''

WALK = r'''
#ifdef BSP_CHILD_BIAS
#define STORED_CHILD(child) (((child) >= 0 || (child) == NONE ? (child) : -2 - ((child) & INT_MAX)) - BSP_CHILD_BIAS)
#else
#define STORED_CHILD(child) (child)
#endif
enum { NODES = 400, WAYS = 24 };
static struct bsp3d_node nodes[NODES]; static real_plane3d planes[NODES]; static struct collision_leaf leaves[NODES + 1];
static struct collision_surface surfaces[16]; static int node_total, leaf_total;
static int make(int depth)
{
	int at = node_total++, side; real_vector3d n = way(); real scale = fr(0.99999f, 1.00001f);
	planes[at].n.i = n.i*scale; planes[at].n.j = n.j*scale; planes[at].n.k = n.k*scale; planes[at].d = fr(-3, 3);
	if (rnd() % 8 == 0 && at) planes[at] = planes[at - 1];
	nodes[at].plane_designator = at;
	for (side = 0; side < 2; side++)
	{
		int child = depth < WAYS && node_total < NODES - 40 && rnd() % 16 > 3 ? make(depth + 1) : rnd() % 3 ? (int)(INT_MIN | leaf_total++) : NONE;
		nodes[at].children[side] = STORED_CHILD(child);
	}
	return at;
}
int main(void)
{
	long tree, ray, hits = 0, many = 0;
	for (tree = 0; tree < 400; tree++)
	{
		struct collision_bsp bsp; int k;
		memset(&bsp, 0, sizeof(bsp)); node_total = leaf_total = 0; make(0);
		if (tree % 5 == 0)
			for (k = 0; k < 40; k++) /* (a long way down that a ray crosses at each plane: the waiting list is full) */
			{
				nodes[k].plane_designator = k; planes[k].n.i = 1; planes[k].n.j = planes[k].n.k = 0; planes[k].d = tree % 2 ? k*0.05f : 2 - k*0.05f;
				nodes[k].children[tree % 2] = STORED_CHILD(k < 39 ? k + 1 : NONE);
				nodes[k].children[!(tree % 2)] = STORED_CHILD((int)(INT_MIN | k)); leaf_total = 40; node_total = 40;
			}
		for (k = 0; k < leaf_total; k++) leaves[k].flags = rnd() % 3 == 0;
		for (k = 0; k < 16; k++) surfaces[k].plane_designator = k, surfaces[k].flags = rnd() % 16, surfaces[k].breakable_surface_index = k, surfaces[k].material_index = k*3;
		bsp.bsp3d.nodes.address = nodes; bsp.bsp3d.planes.address = planes; bsp.leaves.address = leaves; bsp.surfaces.address = surfaces;
		for (ray = 0; ray < 500; ray++)
		{
			struct collision_bsp_test_vector_result result[2]; struct collision_bsp_test_vector_context data; int answer[2], count[2]; uint64_t told[2];
			real_point3d point = {fr(-4, 4), fr(-4, 4), fr(-4, 4)}; real_vector3d vector = way(); real length = rnd() % 3 ? fr(0, 1) : fr(0, 12), t = rnd() % 4 ? 1.f : fr(0, 2), hit = 1.f;
			unsigned flags = rnd() % 32;
			vector.i *= length; vector.j *= length; vector.k *= length; if (rnd() % 3 == 0) hit = fr(0, 1); /* (something nearer is known) */
			if (tree % 5 == 0) point.x = tree % 2 ? 4 : -4, vector.i = tree % 2 ? -8 : 8, t = 1.f;
			for (k = 0; k < 2; k++)
			{
				memset(&data, 0, sizeof(data)); memset(&result[k], 0, sizeof(result[k])); result[k].t = t*hit;
				data.flags = flags; data.bsp = &bsp; data.point = &point; data.vector = &vector; data.result = &result[k];
				data.last_leaf_index = data.last_plane_index = NONE; data.last_contents = 255; asked = 14695981039346656037ull; asked_count = 0;
				answer[k] = (k ? walk_new : walk_old)(&data, 0, 0.f, t); told[k] = asked; count[k] = asked_count;
			}
			if (answer[0] != answer[1] || told[0] != told[1] || memcmp(&result[0], &result[1], sizeof(result[0])))
				return printf("tree %ld ray %ld differs: %d %d, t %g %g, leaves %d %d\n", tree, ray, answer[0], answer[1], result[0].t, result[1].t, result[0].leaf_count, result[1].leaf_count), 1;
			hits += answer[0]; many += count[0] > 2;
		}
	}
	return printf("%ld hits, %ld with surfaces asked more than twice\n", hits, many), hits < 1000 || many < 1000;
}
'''

FEATURES = r'''
static struct collision_feature_list all, some;
static void shape(struct collision_feature_list *list, int old, real_point3d const *p, real_vector3d const *v, real_vector3d const *w, real height, real width, int kind, int id)
{
	if (kind == 0) (old ? collision_features_from_point_old : collision_features_from_point)(p, height, width, id, id, 1, 2, 3, list);
	else if (kind == 1) (old ? collision_features_from_line_old : collision_features_from_line)(p, v, height, width, id, id, 1, 2, 3, list);
	else
	{
		real_point3d c[4]; real_plane3d plane; int k; real l;
		plane.n.i = v->j*w->k - v->k*w->j; plane.n.j = v->k*w->i - v->i*w->k; plane.n.k = v->i*w->j - v->j*w->i;
		l = sqrtf(plane.n.i*plane.n.i + plane.n.j*plane.n.j + plane.n.k*plane.n.k); if (l < 0.001f) return;
		plane.n.i /= l; plane.n.j /= l; plane.n.k /= l; plane.d = plane.n.i*p->x + plane.n.j*p->y + plane.n.k*p->z;
		for (k = 0; k < 4; k++)
		{
			real a = k == 1 || k == 2, b = k > 1;
			c[k].x = p->x + a*v->i + b*w->i; c[k].y = p->y + a*v->j + b*w->j; c[k].z = p->z + a*v->k + b*w->k;
		}
		(old ? collision_features_from_polygon_old : collision_features_from_polygon)(4, c, &plane, height, width, id, id, 1, 2, 3, list);
	}
}
int main(void)
{
	long move, hits = 0, left = 0, made = 0, full = 0;
	for (move = 0; move < 60000; move++)
	{
		real_point3d from = {fr(-50, 50), fr(-50, 50), fr(-20, 20)}; real_vector3d vector = way();
		real length = rnd() % 4 ? fr(0.001f, 0.3f) : fr(0.001f, 16.f), room = rnd() % 4 ? 0.7f : length + 1.f, height = rnd() % 5 ? fr(0.2f, 0.8f) : 0.f, width = fr(0.05f, 0.4f);
		int n = move % 500 == 0 ? 600 : 1 + rnd() % 12, k, hit[3]; struct collision_plane c[3]; uint64_t shapes = seed;
		vector.i *= length; vector.j *= length; vector.k *= length; memset(c, 0, sizeof(c));
		for (int pass = 0; pass < 2; pass++)
		{
			struct collision_feature_list *list = pass ? &some : &all;
			memset(list->count, 0, sizeof(list->count)); memset(&n64_feature_reach, 0, sizeof(n64_feature_reach)); seed = shapes;
			if (pass) n64_feature_reach.point = from, n64_feature_reach.distance = length + 1.f/32.f;
			for (k = 0; k < n; k++)
			{
				real_point3d p = {from.x + fr(-room, room), from.y + fr(-room, room), from.z + fr(-room, room)}; real_vector3d v = way(), w = way(); real a = fr(0.01f, 2.f), b = fr(0.01f, 2.f);
				v.i *= a; v.j *= a; v.k *= a; w.i *= b; w.j *= b; w.k *= b;
				shape(list, !pass, &p, &v, &w, height, width, move % 500 == 0 ? move / 500 % 3 : rnd() % 3, k);
			}
		}
		for (k = 0; k < 3; k++)
		{
			if (all.count[k] != some.count[k] + n64_feature_reach.left_out[k] && all.count[k] < 256)
				return printf("move %ld: %d of kind %d made, %d + %d left out\n", move, all.count[k], k, some.count[k], n64_feature_reach.left_out[k]), 1;
			left += n64_feature_reach.left_out[k]; made += some.count[k]; full += all.count[k] == 256;
		}
		hit[0] = collision_features_test_vector_old(&all, &from, &vector, &c[0]);
		hit[1] = collision_features_test_vector(&all, &from, &vector, &c[1]);
		hit[2] = collision_features_test_vector(&some, &from, &vector, &c[2]);
		for (k = 1; k < 3; k++)
			if (hit[k] != hit[0] || memcmp(&c[k], &c[0], sizeof(c[0])))
				return printf("move %ld (%s): hit %d %d, t %.9g %.9g, piece %d %d\n", move, k == 1 ? "the tests" : "pieces left out", hit[0], hit[k], c[0].t, c[k].t, c[0].object_index, c[k].object_index), 1;
		hits += hit[0];
	}
	return printf("%ld hits, %ld pieces made, %ld left out, %ld full lists\n", hits, made, left, full), hits < 10000 || left < made / 4 || full < 40;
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


def renamed(text, names, suffix):
    return re.sub(rf"\b({'|'.join(names)})\b", rf'\1{suffix}', text)


def small_math():
    """the game's types and small functions for points and vectors"""
    math, code = text_of('math/real_math.h'), text_of('math/real_math.c')
    found = [cut(math, 'union real_point2d\n', 'union real_vector4d\n'), cut(math, 'struct real_plane3d\n', 'typedef struct real_plane3d real_plane3d;', True),
             'static ' + cut(code, 'short const global_projection3d_mappings', '};', True), 'static ' + cut(code, 'real_vector2d *perpendicular2d(', '\n}\n', True)]
    for name in ('set_real_point2d vector_from_points2d scale_vector2d magnitude_squared2d magnitude2d normalize2d dot_product2d cross_product2d projection_from_vector3d '
                 'projection_sign_from_vector3d project_point3d set_real_point3d set_real_vector3d point_from_line3d vector_from_points3d scale_vector3d magnitude_squared3d '
                 'magnitude3d normalize3d dot_product3d add_vectors3d subtract_vectors3d plane3d_distance_to_point').split():
        found.append(re.search(rf'^__inline \w+ \*?{name}\([^;{{]*\{{.*?^\}}\n', math, re.M | re.S)[0].replace('__inline', 'static', 1))
    return '\n'.join(found)


@unittest.skipUnless(CC, 'no C compiler on this machine')
class CollisionStepTests(unittest.TestCase):
    def run_c(self, *parts):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'steps'
            # (the N64's CPU has no fused multiply-add)
            made = subprocess.run([CC, '-std=gnu11', '-O2', '-w', '-fno-strict-aliasing', '-ffp-contract=off', '-x', 'c', '-', '-o', str(program), '-lm'],
                                  input='\n'.join((PRELUDE, small_math(), RANDOM, *parts)), text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:3000])
            ran = subprocess.run([str(program)], text=True, capture_output=True)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)

    def bsp_structures(self):
        """(with 32-bit or with 16-bit indices: as the headers say)"""
        definitions = text_of('physics/collision_bsp_definitions.h')
        return whole_words('\n'.join((
            '#define HALO_N64', cut(text_of('physics/bsp3d.h'), '/* ---------- macros */', '/* ---------- prototypes'), '#undef HALO_N64', 'struct bsp2d { struct tag_block nodes; };',
            cut(definitions, 'struct collision_surface\n', '};', True), cut(definitions, 'struct collision_bsp\n', '};', True))))

    def test_a_rays_walk(self):
        """the loop against the walk that calls itself: each answer, each surface asked, in its order"""
        code = text_of('physics/collision_bsp.c')
        both = cut(code, '#ifdef HALO_N64\n/* a plane that the ray crosses', 'static boolean collision_surface_test_pill(')
        new, old = both.split('\n#else\n')
        names = re.findall(r'^\s+(_collision_test_\w+),?.*$', cut(text_of('physics/collisions.h'), '_collision_test_front_facing_surfaces_bit', '_collision_test_structure_bit'), re.M)
        self.run_c(self.bsp_structures(), 'enum { _collision_test_front_facing_surfaces_bit, ' + ', '.join(n for n in names if 'front_facing' not in n) + ' };',
                   'enum { _contents_empty, _contents_semi_empty, _contents_solid, _collision_leaf_contains_two_sided_bit = 0, _collision_surface_invisible_bit = 1, _collision_surface_breakable_bit = 3 };',
                   cut(code, 'struct collision_leaf\n', '};', True),
                   whole_words(cut(text_of('physics/collision_bsp.h'), 'struct collision_bsp_test_vector_result\n', '};', True)),
                   whole_words(cut(code, 'struct collision_bsp_test_vector_context\n', '};', True)), r'''
#define COLLISION_BSP_PLANE3D_DISTANCE(p, a) ((a)->x*(p)->n.i + (a)->y*(p)->n.j + (a)->z*(p)->n.k - (p)->d)
#define COLLISION_BSP_DOT_PRODUCT3D(a, b) ((a)->i*(b)->i + (a)->j*(b)->j + (a)->k*(b)->k)
static uint64_t asked; static int asked_count;
static int collision_leaf_test_vector(struct collision_bsp const *bsp, short count, byte const *broken, real_point3d const *point, real_vector3d const *vector, int leaf, int plane, real t, boolean test)
{
	int all[4] = {leaf, plane, 0, test}, k; memcpy(&all[2], &t, 4); asked_count++;
	for (k = 0; k < 4; k++) asked = (asked ^ (unsigned)all[k])*1099511628211ull;
	return asked >> 40 & 3 ? NONE : (int)(asked >> 44 & 15);
}''', whole_words(renamed(new.replace('#ifdef HALO_N64', ''), ['collision_bsp_test_vector_recursive'], '_new')),
                   whole_words(renamed(old.replace('#endif', ''), ['collision_bsp_test_vector_recursive'], '_old')),
                   '#define walk_new collision_bsp_test_vector_recursive_new\n#define walk_old collision_bsp_test_vector_recursive_old', WALK)

    def test_a_pills_move(self):
        """the hit of a move, with every piece and with those in reach only; and the tests with the small sums in place"""
        header, code = text_of('physics/collision_features.h'), text_of('physics/collision_features.c')
        makers = cut(code, '#ifdef HALO_N64\n/* Which features a pill', 'void collision_features_from_vertex(')
        tests = cut(code, '#ifdef HALO_N64\n/* From here on the small vector', 'void render_debug_collision_features(')
        steps = cut(code, 'N64_FEATURE_TEST boolean collision_sphere_test_vector(', 'void render_debug_collision_sphere(')
        body = whole_words(makers + tests.replace('N64_FEATURE_TEST boolean collision_features_test_vector(', steps + 'N64_FEATURE_TEST boolean collision_features_test_vector(', 1))
        names = sorted(set(re.findall(r'^(?:static )?(?:N64_FEATURE_TEST )?(?:void|boolean) (collision_\w+)\($', body, re.M)))
        self.assertEqual(len(names), 8)
        macros = sorted(set(re.findall(r'^#define (\w+)', body, re.M)))
        self.run_c(whole_words(cut(header, 'enum\n{\n\tMAXIMUM_COLLISION_FEATURES_PER_TEST', 'typedef char')),
                   whole_words(cut(header, 'struct n64_feature_reach\n', '};', True)), 'struct n64_feature_reach n64_feature_reach; enum { NUMBER_OF_VERTICES_PER_QUADRILATERAL = 4 };',
                   renamed(body, names, '_old'), ''.join(f'#undef {m}\n' for m in macros), '#define HALO_N64', body, FEATURES)


if __name__ == '__main__':
    unittest.main()
