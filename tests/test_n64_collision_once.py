"""A sphere's walk through the level (source/physics/collision_bsp.c): a surface that it does not touch is asked once, against a walk
that asks each time, on small random trees. In some of them a surface stands under a plane that is only almost its own, or under its
own plane's other side, as in one campaign map: there it must be asked again. The game's own functions, cut from its files, are
compiled for this machine; no map is needed."""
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
#include <stdlib.h>
typedef unsigned char byte;
typedef unsigned char boolean;
typedef float real;
enum { FALSE, TRUE, NONE = -1 };
enum { _x, _y, _z };
#define HALO_N64
#define match_assert(file, line, what)
#define csmemset memset
#define REAL_MAX 3.4e38f
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define square_root sqrtf
#define BIT_VECTOR_SIZE_IN_LONGS(bits) (((bits) + 31) >> 5)
#define BIT_VECTOR_SET_FLAG(vector, bit, on) ((on) ? ((vector)[(bit) >> 5] |= 1U << ((bit) & 31)) : ((vector)[(bit) >> 5] &= ~(1U << ((bit) & 31))))
#define TEST_FLAG(flags, bit) (((flags) & (1U << (bit))) != 0)
#define BIT_VECTOR_TEST_FLAG(vector, bit) (((vector)[(bit) >> 5] >> ((bit) & 31)) & 1)
struct tag_block { int count; void *address; void *definition; };
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)(block)->address + (index))
#define COLLISION_BSP_PLANE3D_DISTANCE(plane, point) ((point)->x*(plane)->n.i + (point)->y*(plane)->n.j + (point)->z*(plane)->n.k - (plane)->d)
#define COLLISION_BSP_PLANE2D_DISTANCE(plane, point) (((plane)->n.i*(point)->x + (plane)->n.j*(point)->y) - (plane)->d)
#define COLLISION_BSP_DOT_PRODUCT3D(a, b) ((a)->i*(b)->i + (a)->j*(b)->j + (a)->k*(b)->k)
enum { _collision_surface_breakable_bit = 3, MAXIMUM_BSP3D_DEPTH = 128 };
#define N64_BSP_BALL_X(bsp) 0.f
#define N64_BSP_BALL_Y(bsp) 0.f
#define N64_BSP_BALL_Z(bsp) 0.f
#define N64_BSP_BALL_RADIUS(bsp) 0.f
#define collision_log_usage(function)
#define collision_log_start_time(time)
#define collision_log_end_time(function, time)
static int once, asked;
'''

TREE = r'''
/* (the level's tree in plain numbers: a cartridge packs them its own way) */
#define BSP_FLAGGED_INDEX(value) (value)
struct bsp3d_node { int plane_designator; int children[2]; };
struct bsp2d_node { real_plane2d plane; int child_indices[2]; };
struct collision_leaf { int bsp2d_reference_count; int first_bsp2d_reference_index; };
struct bsp2d_reference { int plane_designator; int root_index; };
struct collision_surface { int plane_designator; int first_edge_index; byte flags; byte breakable_surface_index; };
struct collision_edge { int vertex_indices[2]; int edge_indices[2]; int surface_indices[2]; };
struct collision_vertex { real_point3d point; int first_edge_index; };
struct collision_bsp { struct { struct tag_block nodes, planes; } bsp3d; struct tag_block leaves, bsp2d_references; struct { struct tag_block nodes; } bsp2d; struct tag_block surfaces, edges, vertices; };
static struct collision_bsp *global_collision_bsp;
'''

MAIN = r'''
static uint64_t seed = 88172645463325252ull;
static unsigned rnd(void) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return seed >> 32; }
static double fr(double a, double b) { return a + (b - a)*(rnd() / 4294967296.); }
enum { PLANES = 5, SURFACES = 4, LEAVES = 64 };
static struct bsp3d_node nodes[LEAVES]; static real_plane3d planes[PLANES]; static struct collision_leaf leaves[LEAVES]; static struct bsp2d_reference references[LEAVES*PLANES];
static struct bsp2d_node nodes2d[LEAVES*PLANES]; static struct collision_surface surfaces[SURFACES]; static struct collision_edge edges[SURFACES*4]; static struct collision_vertex vertices[SURFACES*4];
static int node_count, leaf_count, reference_count, node2d_count, strange;
/* the tree under the planes that are left; stack: the way down, as the walk notes it */
static int grow(int plane, int *stack, int depth)
{
	int here, k;
	if (plane == PLANES || rnd() % 9 == 0)
	{
		struct collision_leaf *leaf = &leaves[leaf_count];
		if (rnd() % 6 == 0) return NONE;
		leaf->first_bsp2d_reference_index = reference_count; leaf->bsp2d_reference_count = 0;
		for (k = 0; k < depth; k++)
		{
			int root = NONE, m;
			for (m = 0; m < SURFACES; m++)
			{
				/* (its own plane and side; at times another one) */
				int own = surfaces[m].plane_designator == stack[k], other = !own && strange && rnd() % 4 == 0;
				if ((!own && !other) || rnd() % 5 == 0) continue;
				if (root == NONE) root = m | INT_MIN;
				else
				{
					struct bsp2d_node *node = &nodes2d[node2d_count];
					node->plane.n.i = cos(k + m); node->plane.n.j = sin(k + m); node->plane.d = 0; node->child_indices[0] = root; node->child_indices[1] = m | INT_MIN; root = node2d_count++;
				}
			}
			if (root == NONE) continue;
			references[reference_count].plane_designator = stack[k]; references[reference_count++].root_index = root; leaf->bsp2d_reference_count++;
		}
		return leaf_count++ | INT_MIN;
	}
	here = node_count++; nodes[here].plane_designator = plane;
	stack[depth] = plane | INT_MIN; k = grow(plane + 1, stack, depth + 1); nodes[here].children[0] = k;
	stack[depth] = plane; k = grow(plane + 1, stack, depth + 1); nodes[here].children[1] = k;
	return here;
}
int main(void)
{
	static struct collision_bsp_test_sphere_result result[2]; static struct collision_bsp bsp;
	long n, balls = 0, found = 0, full[2] = {0, 0};
	for (n = 0; n < 60000; n++)
	{
		int k, m, stack[PLANES]; real_point3d center; double radius;
		node_count = leaf_count = reference_count = node2d_count = 0; strange = n % 4 == 0;
		/* planes that cross near the middle, all almost level or in any direction */
		for (k = 0; k < PLANES; k++)
		{
			double level = n % 3 ? 0.3 : 3, i = fr(-level, level), j = fr(-level, level), c = 1, l = sqrt(i*i + j*j + c*c);
			planes[k].n.i = i / l; planes[k].n.j = j / l; planes[k].n.k = c / l; planes[k].d = fr(-0.1, 0.1);
		}
		for (m = 0; m < SURFACES; m++)
		{
			int plane = rnd() % PLANES, under = rnd() % 2, corners = 3 + rnd() % 2; double x = fr(-1.5, 1.5), y = fr(-1.5, 1.5), size = fr(0.2, 2);
			surfaces[m].plane_designator = under ? plane | INT_MIN : plane; surfaces[m].first_edge_index = m*4 + rnd() % corners; surfaces[m].flags = 0;
			for (k = 0; k < corners; k++)
			{
				struct collision_edge *edge = &edges[m*4 + k]; double turn = (under ? -1 : 1)*(k + fr(0.1, 0.9))*6.283185307179586 / corners, a = x + cos(turn)*size, b = y + sin(turn)*size; int side = rnd() % 2;
				vertices[m*4 + k].point.x = a; vertices[m*4 + k].point.y = b; vertices[m*4 + k].point.z = (planes[plane].d - planes[plane].n.i*a - planes[plane].n.j*b) / planes[plane].n.k;
				edge->surface_indices[side] = m; edge->surface_indices[!side] = NONE; edge->vertex_indices[side] = m*4 + k; edge->vertex_indices[!side] = m*4 + (k + 1) % corners;
				edge->edge_indices[side] = m*4 + (k + 1) % corners; edge->edge_indices[!side] = NONE;
			}
		}
		k = grow(0, stack, 0); if (k < 0) continue;
		bsp.bsp3d.nodes.address = nodes; bsp.bsp3d.planes.address = planes; bsp.leaves.address = leaves; bsp.bsp2d_references.address = references; bsp.bsp2d.nodes.address = nodes2d;
		bsp.surfaces.address = surfaces; bsp.edges.address = edges; bsp.vertices.address = vertices;
		/* (a small BSP has a bit for each piece, a large one the hash) */
		bsp.vertices.count = n % 8 < 4 ? SURFACES*4 : 1 << 20; bsp.edges.count = SURFACES*4; bsp.surfaces.count = SURFACES;
		for (m = 0; m < 12; m++)
		{
			center.x = fr(-2.5, 2.5); center.y = fr(-2.5, 2.5); center.z = fr(-1, 1); radius = fr(0.05, 1.5);
			for (once = 0; once < 2; once++) { asked = 0; memset(&result[once], 0, sizeof(result[once])); collision_bsp_test_sphere(&bsp, 0, NULL, &center, radius, &result[once]); full[once] += asked; }
			if (memcmp(&result[0], &result[1], sizeof(result[0])))
				return printf("tree %ld, radius %g: %d %d %d before, %d %d %d now\n", n, radius, result[0].surface_count, result[0].edge_count, result[0].vertex_count, result[1].surface_count, result[1].edge_count, result[1].vertex_count), 1;
			for (k = 1; k < result[1].surface_count; k++)
				for (int i = 0; i < k; i++)
					if (result[1].surface_indices[i] == result[1].surface_indices[k])
						return printf("tree %ld, radius %g: a surface is listed twice\n", n, radius), 1;
			balls++; found += result[0].surface_count;
		}
	}
	return printf("%ld spheres, %ld surfaces found, %ld asked, %ld when each is asked once\n", balls, found, full[0], full[1]), found < balls / 4 || full[1] > full[0]*0.9;
}
'''

# the spheres of a vehicle's step, all in one walk: what the notes say of each against its own walk
BATCH = MAIN[:MAIN.index('int main(void)')] + r'''
static int leaf_of(struct collision_bsp const *bsp, real_point3d const *point)
{
	int at = 0;
	while (at >= 0) { real_plane3d const *plane = &planes[nodes[at].plane_designator]; at = nodes[at].children[COLLISION_BSP_PLANE3D_DISTANCE(plane, point) >= 0]; }
	return at == NONE ? NONE : at & INT_MAX;
}
static real nearest_plane(real_point3d const *point)
{
	int at = 0; real nearest = 1e9f;
	while (at >= 0) { real distance = COLLISION_BSP_PLANE3D_DISTANCE(&planes[nodes[at].plane_designator], point); if (fabsf(distance) < nearest) nearest = fabsf(distance); at = nodes[at].children[distance >= 0]; }
	return nearest;
}
int main(void)
{
	static struct collision_bsp_test_sphere_result result[2]; static struct collision_bsp bsp; static struct n64_sphere_batch batch;
	long n, balls = 0, found = 0, held = 0, met = 0, decided = 0, clear = 0;
	for (n = 0; n < 40000; n++)
	{
		int k, stack[PLANES], count = 1 + rnd() % 32, tries; double size = fr(0.1, 2), x = fr(-2.5, 2.5), y = fr(-2.5, 2.5), z = fr(-1.5, 1.5);
TREE_MADE_HERE
		global_collision_bsp = &bsp; batch.sphere_count = count;
		for (k = 0; k < count; k++)
		{
			batch.spheres[k].center.x = x + fr(-size, size); batch.spheres[k].center.y = y + fr(-size, size); batch.spheres[k].center.z = z + fr(-size, size)*0.3; batch.spheres[k].radius = rnd() % 4 ? fr(0.05, 0.6) : 0.25;
			if (rnd() % 8 == 0) { batch.spheres[k].center = vertices[rnd() % (SURFACES*3)].point; if (rnd() % 2) batch.spheres[k].center.x += batch.spheres[k].radius; }
		}
		n64_sphere_batch_begin(&batch, count); held += n64_sphere_batch != 0;
		for (k = 0; k < count; k++)
		{
			struct n64_batch_sphere const *ball = &batch.spheres[k];
			if (n64_sphere_batch == 0) break;
			if (ball->leaf_index != leaf_of(&bsp, &ball->center)) return printf("tree %ld: another leaf\n", n), 1;
			/* (the clearance: no plane on the center's way down is nearer) */
			if (ball->clearance > nearest_plane(&ball->center)) return printf("tree %ld: a plane is nearer than the clearance %g\n", n, ball->clearance), 1;
			clear += ball->clearance > 0.1f;
			n64_sphere_batch = &batch; once = 1; collision_bsp_test_sphere(&bsp, 0, NULL, &ball->center, ball->radius, &result[1]); decided += asked_notes; asked_notes = 0;
			n64_sphere_batch = 0; collision_bsp_test_sphere(&bsp, 0, NULL, &ball->center, ball->radius, &result[0]); n64_sphere_batch = &batch;
			if (result[0].leaf_count != result[1].leaf_count || result[0].surface_count != result[1].surface_count || result[0].edge_count != result[1].edge_count || result[0].vertex_count != result[1].vertex_count ||
				memcmp(result[0].leaf_indices, result[1].leaf_indices, 4*result[0].leaf_count) || memcmp(result[0].surface_indices, result[1].surface_indices, 4*result[0].surface_count) ||
				memcmp(result[0].edge_indices, result[1].edge_indices, 4*result[0].edge_count) || memcmp(result[0].vertex_indices, result[1].vertex_indices, 4*result[0].vertex_count))
				return printf("tree %ld, sphere %d: %d %d %d by itself, %d %d %d by the notes\n", n, k, result[0].surface_count, result[0].edge_count, result[0].vertex_count, result[1].surface_count, result[1].edge_count, result[1].vertex_count), 1;
			balls++; met += result[0].surface_count > 0 || result[0].edge_count > 0;
		}
		n64_sphere_batch_end();
	}
	return printf("%ld spheres in %ld batches, %ld by the notes; %ld met a surface, %ld with a clearance\n", balls, held, decided, met, clear), balls < 300000 || decided < balls*0.99 || met < balls / 20 || clear < balls / 20 ? 2 : 0;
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
    return re.sub(r'\b(0x[0-9A-F]+|\d+)UL\b', r'\1U', text)


def small_math():
    """the game's types and small functions for points and vectors"""
    math, code = text_of('math/real_math.h'), text_of('math/real_math.c')
    found = [cut(math, 'union real_point2d\n', 'union real_vector4d\n'), cut(math, 'struct real_plane2d\n', 'typedef struct real_plane2d real_plane2d;', True),
             cut(math, 'struct real_plane3d\n', 'typedef struct real_plane3d real_plane3d;', True), 'static ' + cut(code, 'short const global_projection3d_mappings', '};', True)]
    for name in 'set_real_point2d vector_from_points2d cross_product2d projection_from_vector3d projection_sign_from_vector3d project_point3d set_real_vector3d set_real_point3d point_from_line3d vector_from_points3d magnitude_squared3d distance_squared3d magnitude3d distance3d'.split():
        found.append(re.search(rf'^__inline \w+ \*?{name}\([^;{{]*\{{.*?^\}}\n', math, re.M | re.S)[0].replace('__inline', 'static', 1))
    found.append('static ' + cut(code, 'boolean fast_vector_intersects_sphere(\n', '\n}\n', True))
    return '\n'.join(found)


@unittest.skipUnless(CC, 'no C compiler on this machine')
class CollisionOnceTests(unittest.TestCase):
    def run_c(self, change=lambda text: text, main=MAIN, batch=False):
        header, code = text_of('physics/collision_bsp.h'), text_of('physics/collision_bsp.c')
        structures = [cut(header, 'struct collision_bsp_test_sphere_result\n', '};', True), 'enum { ' + cut(code, 'MAXIMUM_N64_MISSED_SURFACES = ', ',') + ' };',
                      cut(code, 'struct n64_missed_surfaces\n', '};', True), cut(code, 'struct collision_bsp_test_sphere_context\n', '};', True)]
        marks = cut(code, 'enum\n{\n\t_n64_piece_', '\ntypedef long n64_piece_marks_t[', True)
        marks = marks + cut(code, 'typedef long n64_piece_marks_t[', ';', True)[len('typedef long n64_piece_marks_t['):]
        walk = marks + '\n' + cut(code, 'enum\n{\n\tN64_FEATURE_HASH_BITS', '#else\nstatic void add_feature(')
        walk += cut(code, 'boolean collision_surface_test_point2d(\n', '\n}\n', True)
        walk += cut(code, '/* the sphere\'s center on the reference\'s plane', '#else\nstatic void collision_surface_test_sphere(')
        walk += '\n'.join(cut(code, f'static void {name}(\n\tstruct collision_bsp_test_sphere_context *data,\n\tlong {index})\n{{', '\n}\n', True) for name, index in
                          (('bsp2d_test_sphere_recursive', 'child_index'), ('bsp3d_test_sphere_recursive', 'node_index')))
        walk += cut(code, '\nboolean collision_bsp_test_sphere(\n', '\n}\n', True)
        if batch:
            notes = cut(code, 'static struct n64_sphere_batch *n64_sphere_batch;', '/* collision_bsp_test_vector for a ray too short')
            notes = re.sub(r'^(?:long n64_level_test_point|void n64_level_points_forget)\(.*?^}\n', '', notes, flags=re.M | re.S).replace('\tbit = 1UL << (sphere - batch->spheres);\n', '\tbit = 1UL << (sphere - batch->spheres); asked_notes = 1;\n')
            walk = ('static int asked_notes;\n#define ABS(x) fabsf(x)\n#define NUMBEROF(array) (sizeof(array) / sizeof((array)[0]))\nstatic void bsp2d_test_sphere_recursive(struct collision_bsp_test_sphere_context *data, long child_index);\nstatic void bsp3d_test_sphere_recursive(struct collision_bsp_test_sphere_context *data, long node_index);\n'
                    + cut(header, 'enum\n{\n\tMAXIMUM_N64_BATCH_SPHERES', '#endif') + notes + walk)
        else:
            # (the batch: not here)
            walk = 'static int n64_sphere_batch_test_sphere() { return 0; }\n' + walk
        # (nor are the leaves past the list)
        walk = 'static void (*n64_sphere_test_more_leaves)(long);\n' + walk
        # (the walk to compare with notes no missed surface, so it asks each time)
        walk = walk.replace('if (!n64_own_plane(data, surface_index))\n\t\treturn;', 'if (!once || !n64_own_plane(data, surface_index))\n\t\treturn;')
        walk = walk.replace('\tradius_squared = data->radius * data->radius;\n', '\tasked++;\n\tradius_squared = data->radius * data->radius;\n', 1)
        self.assertEqual((walk.count('!once ||'), walk.count('asked++')), (1, 1))
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'once'
            # (the N64's CPU has no fused multiply-add)
            made = subprocess.run([CC, '-std=gnu11', '-O2', '-w', '-fno-strict-aliasing', '-ffp-contract=off', '-x', 'c', '-', '-o', str(program), '-lm'],
                                  input='\n'.join((PRELUDE, small_math(), TREE, whole_words('\n'.join(structures)), whole_words(change(walk)), main)), text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:3000])
            return subprocess.run([str(program)], text=True, capture_output=True)

    def test_a_missed_surface_is_asked_once(self):
        """the same leaves, corners, edges and surfaces, in the same order, with fewer surfaces asked"""
        ran = self.run_c()
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)

    def test_the_spheres_of_a_step(self):
        """one walk for them all: each sphere's leaves, surfaces, edges and corners in the order of its own walk"""
        tree = cut(MAIN, '\t\tnode_count = leaf_count = reference_count', '\t\tfor (m = 0; m < 12; m++)').replace('\t\tnode_count', '\t\t{ int m;\n\t\tnode_count', 1).replace('k = grow(0, stack, 0); if (k < 0) continue;', 'k = grow(0, stack, 0); if (k < 0) continue; }')
        main = BATCH.replace('TREE_MADE_HERE', tree)
        ran = self.run_c(main=main, batch=True)
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        for right, wrong in (('batch->reach += room;', 'batch->reach *= 0.6f;'),  # (the ball around them all too small)
                             ('== plane_designator ? 0.015625f : REAL_MAX;', '== plane_designator ? -0.05f : REAL_MAX;'),  # (an edge that has the center just outside)
                             ('== plane_designator ? 0.015625f : REAL_MAX;', '== plane_designator ? 0.015625f : 0.015625f;'),  # (a surface under another plane)
                             ('sphere->radius * sphere->radius * 1.001f + room;', 'sphere->radius * sphere->radius * 0.9f;'),
                             ('\t\t\t\tclearance = ball_distance - batch->spread;', '\t\t\t\tclearance = ball_distance;'),  # (a ray that is too near to a plane)
                             ('\t\t\tif (clearance < sphere->clearance)\n', '\t\t\tif (FALSE)\n')):
            with self.subTest(fault=wrong):
                def fault(text):
                    self.assertEqual(text.count(right), 1)
                    return text.replace(right, wrong)
                self.assertEqual(self.run_c(fault, main, True).returncode, 1)

    def test_another_plane_asks_again(self):
        """if every reference skips a missed surface, one is lost: the trees above find that"""
        rule = 'surface->plane_designator == data->reference_plane'
        def fault(text):
            self.assertIn(rule, text)
            return text.replace(rule, 'TRUE')
        self.assertIn('before', self.run_c(fault).stdout)

    def test_the_original_walk(self):
        """the walk against the original one, which the same file holds for other machines: the same lists in the same order"""
        code = text_of('physics/collision_bsp.c')
        heads = ['static void add_feature(\n\tlong *count,\n\tlong *indices,\n\tlong index)\n{',
                 'static void collision_surface_test_sphere(\n\tstruct collision_bsp_test_sphere_context *data,\n\tlong surface_index)\n{',
                 'static void bsp2d_test_sphere_recursive(\n\tstruct collision_bsp_test_sphere_context *data,\n\tlong child_index)\n{',
                 'static void bsp3d_test_sphere_recursive(\n\tstruct collision_bsp_test_sphere_context *data,\n\tlong node_index)\n{']
        old = '\n'.join(cut(code, head, '\n}\n', True) for head in heads)
        old = re.sub(r'\b(add_feature|collision_surface_test_sphere|bsp2d_test_sphere_recursive|bsp3d_test_sphere_recursive)\b', r'\1_old', old)
        old = '#undef HALO_N64\n' + whole_words(old) + """
static void old_walk(struct collision_bsp const *bsp, real_point3d const *center, real radius, struct collision_bsp_test_sphere_result *result)
{
	struct collision_bsp_test_sphere_context context;

	memset(&context, 0, sizeof(context));
	context.bsp = bsp; context.center = center; context.radius = radius; context.result = result;
	result->leaf_count = result->surface_count = result->edge_count = result->vertex_count = 0;
	bsp3d_test_sphere_recursive_old(&context, 0);
}
#define HALO_N64
"""
        both = ('for (once = 0; once < 2; once++) { asked = 0; memset(&result[once], 0, sizeof(result[once])); collision_bsp_test_sphere(&bsp, 0, NULL, &center, radius, &result[once]); full[once] += asked; }',
                'memset(result, 0, sizeof(result)); once = 1; old_walk(&bsp, &center, radius, &result[0]); collision_bsp_test_sphere(&bsp, 0, NULL, &center, radius, &result[1]);')
        # (now and then the sphere just touches a corner)
        touch = ('radius = fr(0.05, 1.5);', 'radius = fr(0.05, 1.5);\n\t\t\tif (m % 4 == 3) { center = vertices[rnd() % (SURFACES*3)].point; if (rnd() % 2) center.x += radius; }')
        main = MAIN
        for text, other in (both, touch, (' || full[1] > full[0]*0.9;', ';')):
            self.assertEqual(main.count(text), 1, text)
            main = main.replace(text, other)
        self.assertEqual(self.run_c(main=old + main).returncode, 0)

        def fault(text):
            self.assertIn('radius_squared = data->radius * data->radius;', text)
            return text.replace('radius_squared = data->radius * data->radius;', 'radius_squared = data->radius * data->radius * 0.99f;')
        self.assertIn('before', self.run_c(fault, old + main).stdout)


if __name__ == '__main__':
    unittest.main()
