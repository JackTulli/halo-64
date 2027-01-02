"""The features that a body's kept list makes from its kept lines and surfaces (source/physics/collision_features.c, n64_kept_line and
n64_kept_surface; collisions.c, n64_pill_features_from_edge and _surface), against the ones made anew for each move, on random surfaces:
the same shapes, to the bit, in the same order, left out and counted alike, also where the list has no room for another piece. The game's
own functions, cut from its files, are compiled for this machine; no map is needed."""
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
#include <stddef.h>
typedef unsigned char byte;
typedef unsigned char boolean;
typedef float real;
enum { FALSE, TRUE, NONE = -1 };
enum { _x, _y, _z };
#define HALO_N64
#define _real_epsilon 0.0001f
#define square_root sqrtf
#define match_assert(file, line, what)
#define csmemcpy memcpy
enum { MAXIMUM_BREAKABLE_SURFACES_PER_MAP = 256 };
struct tag_block { int count; void *address; void *definition; };
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)(block)->address + (index))
'''

BSP = r'''
/* (the level's tables in plain numbers: a cartridge packs them its own way) */
struct bsp3d { struct tag_block nodes, planes; };
struct collision_surface { int plane_designator; int first_edge_index; byte flags; byte breakable_surface_index; short material_index; };
struct collision_edge { int vertex_indices[2]; int edge_indices[2]; int surface_indices[2]; };
struct collision_vertex { real_point3d point; int first_edge_index; };
struct collision_bsp { struct bsp3d bsp3d; struct tag_block surfaces, edges, vertices; };
enum { MAXIMUM_VERTICES_PER_COLLISION_SURFACE = 8, NUMBER_OF_VERTICES_PER_QUADRILATERAL = 4 };
static real_vector3d *matrix4x3_transform_vector(real_matrix4x3 const *m, real_vector3d const *a, real_vector3d *b) { return b; }
static real_point3d *matrix4x3_transform_point(real_matrix4x3 const *m, real_point3d const *a, real_point3d *b) { return b; }
static real_plane3d *matrix4x3_transform_plane(real_matrix4x3 const *m, real_plane3d const *a, real_plane3d *b) { return b; }
static real_plane3d *bsp3d_get_plane_from_designator(struct bsp3d const *bsp, int designator, real_plane3d *plane)
{
	*plane = ((real_plane3d *)bsp->planes.address)[designator & INT_MAX];
	if (designator & INT_MIN) { plane->n.i = -plane->n.i; plane->n.j = -plane->n.j; plane->n.k = -plane->n.k; plane->d = -plane->d; }
	return plane;
}
'''

MAIN = r'''
static uint64_t seed = 88172645463325252ull;
static unsigned rnd(void) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return seed >> 32; }
static real fr(real a, real b) { return a + (b - a) * (rnd() / 4294967296.f); }
static real_vector3d way(void)
{
	real_vector3d v; real l;
	do { v.i = fr(-1, 1); v.j = fr(-1, 1); v.k = fr(-1, 1); l = sqrtf(v.i*v.i + v.j*v.j + v.k*v.k); } while (l < 0.1f);
	if (rnd() % 4 == 0) { v.i = v.j = 0; v.k = rnd() % 2 ? l : -l; if (rnd() % 2) { v.j = l; v.k = 0; } }
	v.i /= l; v.j /= l; v.k /= l;
	return v;
}
static struct collision_feature_list fresh, kept;
int main(void)
{
	static struct collision_surface surfaces[2]; static struct collision_edge edges[8]; static struct collision_vertex vertices[8]; static real_plane3d planes[2];
	static struct { struct n64_pill_cache list; byte behind[256]; } body; struct n64_pill_cache *cache = &body.list; byte *pieces = NULL; struct n64_feature_reach left; struct collision_bsp bsp;
	long n, made = 0, out = 0, none = 0, full = 0, no_room = 0, held = 0; int k, m, c, j;
	memset(&bsp, 0, sizeof(bsp)); bsp.bsp3d.planes.address = planes; bsp.surfaces.address = surfaces; bsp.edges.address = edges; bsp.vertices.address = vertices;
	for (n = 0; n < 200000; n++)
	{
		/* a flat surface with 3 to 8 corners, and the plane of its neighbour: another one, the same one, or its other side */
		real_vector3d w = way(), u, v; real_point3d at = {{fr(-9, 9), fr(-9, 9), fr(-9, 9)}}; int corners = 3 + rnd() % 6, kind = rnd() % 8; real size = rnd() % 3 ? fr(0.1, 2) : fr(2, 40);
		do u = way(); while (fabsf(u.i*w.i + u.j*w.j + u.k*w.k) > 0.9f);
		{ real d = u.i*w.i + u.j*w.j + u.k*w.k, l; u.i -= d*w.i; u.j -= d*w.j; u.k -= d*w.k; l = sqrtf(u.i*u.i + u.j*u.j + u.k*u.k); u.i /= l; u.j /= l; u.k /= l; }
		v.i = w.j*u.k - w.k*u.j; v.j = w.k*u.i - w.i*u.k; v.k = w.i*u.j - w.j*u.i;
		planes[0].n = w; planes[0].d = w.i*at.x + w.j*at.y + w.k*at.z; planes[1].n = way(); planes[1].d = fr(-9, 9);
		for (k = 0; k < 2; k++) { surfaces[k].flags = rnd(); surfaces[k].breakable_surface_index = rnd(); surfaces[k].material_index = rnd() % 300; }
		surfaces[0].plane_designator = rnd() % 2 ? INT_MIN : 0; surfaces[0].first_edge_index = rnd() % corners;
		surfaces[1].plane_designator = kind == 0 ? surfaces[0].plane_designator : kind == 1 ? surfaces[0].plane_designator ^ INT_MIN : 1 | (rnd() % 2 ? INT_MIN : 0);
		for (k = 0; k < corners; k++)
		{
			real a = (k + fr(0.1, 0.9))*6.2831853f / corners, x = cosf(a)*size, y = sinf(a)*size; int side = rnd() % 2;
			vertices[k].point.x = at.x + u.i*x + v.i*y; vertices[k].point.y = at.y + u.j*x + v.j*y; vertices[k].point.z = at.z + u.k*x + v.k*y;
			edges[k].surface_indices[side] = 0; edges[k].surface_indices[!side] = 1; edges[k].vertex_indices[side] = k; edges[k].vertex_indices[!side] = (k + 1) % corners;
			edges[k].edge_indices[side] = (k + 1) % corners; edges[k].edge_indices[!side] = k;
		}
		if (rnd() % 8 == 0) { vertices[1].point = vertices[0].point; vertices[1].point.z += size; } /* (straight up) */
		/* the list as n64_pill_cache_fill leaves it: with few pieces around, or so many that the room is short or gone */
		memset(&body, 0xA5, sizeof(body)); j = rnd() % 3; cache->surface_count = j ? 1 + rnd() % 20 : N64_PILL_CACHE_SURFACES;
		cache->edge_count = j ? corners + rnd() % 20 : N64_PILL_CACHE_EDGES; cache->vertex_count = j ? rnd() % 20 : N64_PILL_CACHE_VERTICES;
		if (!j && rnd() % 2) cache->surface_count -= rnd() % 12; /* (room for some) */
		pieces = N64_PILL_CACHE_PIECES(cache); memset(pieces, N64_PIECE_NEW, cache->edge_count + cache->surface_count);
		cache->room_used = (pieces + cache->edge_count + cache->surface_count - (byte *)cache->room + 7) & ~7;
		if (cache->room_used > N64_PILL_CACHE_ROOM) return printf("the most pieces need %d bytes\n", cache->room_used), 1;
		/* some moves with the same kept pieces: another place, height and width each time, the list empty or almost full */
		for (m = 0; m < 6; m++)
		{
			real height = rnd() % 4 ? fr(0.2, 0.8) : 0.f, width = fr(0.05, 1); int begin[NUMBER_OF_COLLISION_FEATURE_TYPES], pass;
			memset(&n64_feature_reach, 0, sizeof(n64_feature_reach));
			if (rnd() % 5) { real_vector3d o = way(); real far = fr(0, 1.5)*size; n64_feature_reach.point.x = at.x + o.i*far; n64_feature_reach.point.y = at.y + o.j*far; n64_feature_reach.point.z = at.z + o.k*far; n64_feature_reach.distance = fr(0.05, 1); }
			for (k = 0; k < NUMBER_OF_COLLISION_FEATURE_TYPES; k++) begin[k] = rnd() % 4 ? 0 : MAXIMUM_COLLISION_FEATURES_PER_TEST - rnd() % 12;
			left = n64_feature_reach;
			for (pass = 0; pass < 2; pass++)
			{
				struct collision_feature_list *list = pass ? &kept : &fresh; struct n64_feature_reach other = n64_feature_reach;
				n64_feature_reach = left; for (k = 0; k < NUMBER_OF_COLLISION_FEATURE_TYPES; k++) list->count[k] = begin[k];
				for (k = 0; k < corners; k++)
				{
					real_vector3d along; struct collision_vertex *a = &vertices[edges[k].vertex_indices[0]], *b = &vertices[edges[k].vertex_indices[1]];
					vector_from_points3d(&a->point, &b->point, &along);
					if (!pass) collision_features_from_edge(&bsp, k, NULL, height, width, NONE, list);
					else n64_pill_features_from_edge(cache, &bsp, k, &pieces[k], &a->point, &along, height, width, list);
				}
				if (!pass) collision_features_from_surface(&bsp, 0, NULL, height, width, NONE, list); else n64_pill_features_from_surface(cache, &bsp, 0, &pieces[cache->edge_count], height, width, list);
				if (pass && memcmp(&other, &n64_feature_reach, sizeof(other))) return printf("surface %ld, move %d: other pieces left out\n", n, m), 1;
			}
			if (memcmp(fresh.count, kept.count, sizeof(fresh.count))) return printf("surface %ld, move %d: other counts\n", n, m), 1;
			k = _collision_feature_cylinder; c = begin[k];
			if (memcmp(&fresh.cylinders[c], &kept.cylinders[c], (fresh.count[k] - c)*sizeof(fresh.cylinders[0]))) return printf("surface %ld, move %d: another cylinder\n", n, m), 1;
			k = _collision_feature_prism; made += fresh.count[k] - begin[k]; full += fresh.count[k] == MAXIMUM_COLLISION_FEATURES_PER_TEST; out += n64_feature_reach.left_out[k];
			for (c = begin[k]; c < fresh.count[k]; c++)
			{
				struct collision_prism *a = &fresh.prisms[c], *b = &kept.prisms[c];
				if (memcmp(a, b, (byte *)&a->points[a->point_count] - (byte *)a)) return printf("surface %ld, move %d: another prism\n", n, m), 1;
			}
		}
		for (k = 0; k <= corners; k++) { c = pieces[k < corners ? k : cache->edge_count]; none += c == N64_PIECE_NOTHING; no_room += c == N64_PIECE_NO_ROOM; held += c != N64_PIECE_NOTHING && c != N64_PIECE_NO_ROOM && c != N64_PIECE_NEW; }
		for (k = 0; k < 256; k++) if (body.behind[k] != 0xA5) return printf("surface %ld, move %d: written behind the list\n", n, m), 1;
	}
	printf("%ld prisms, %ld left out, %ld lists full, %ld edges without features, %ld pieces kept, %ld without room\n", made, out, full, none, held, no_room);
	return made < n || out < n || full < n/20 || none < n/20 || held < n || no_room < n/4;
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


def small_math():
    """the game's types and small functions for points and vectors"""
    math, code = text_of('math/real_math.h'), text_of('math/real_math.c')
    found = [cut(math, 'union real_point2d\n', 'union real_vector4d\n'), cut(math, 'struct real_matrix4x3\n', 'typedef struct real_matrix4x3 real_matrix4x3;', True),
             cut(math, 'struct real_plane3d\n', 'typedef struct real_plane3d real_plane3d;', True),
             'static ' + cut(code, 'short const global_projection3d_mappings', '};', True), 'static ' + cut(code, 'real_vector2d *perpendicular2d(', '\n}\n', True)]
    for name in ('set_real_point2d scale_vector2d magnitude_squared2d magnitude2d normalize2d dot_product2d projection_from_vector3d projection_sign_from_vector3d '
                 'project_point3d set_real_point3d set_real_vector3d point_from_line3d vector_from_points3d dot_product3d cross_product3d triple_product3d add_vectors3d '
                 'plane3d_distance_to_point').split():
        found.append(re.search(rf'^__inline \w+ \*?{name}\([^;{{]*\{{.*?^\}}\n', math, re.M | re.S)[0].replace('__inline', 'static', 1))
    return '\n'.join(found)


@unittest.skipUnless(CC, 'no C compiler on this machine')
class KeptPieceTests(unittest.TestCase):
    def run_c(self, change=lambda text: text):
        header, code, lists = text_of('physics/collision_features.h'), text_of('physics/collision_features.c'), text_of('physics/collisions.c')
        makers = cut(code, '#ifdef HALO_N64\n/* Which features a pill', '#ifdef HALO_N64\n/* ---------- the features of a biped')
        pieces = change(cut(code, '/* ---------- the features of a biped', '\n/* ', False) + cut(code, '/* FALSE: the line has no features */', 'void n64_features_from_kept_surface(') +
                        cut(code, 'void n64_features_from_kept_surface(', '\n}\n', True) +
                        cut(lists, 'enum\n{\n\tN64_PILL_CACHES = 12,', 'static struct n64_pill_cache n64_pill_caches[') +
                        cut(lists, '/* collision_features_from_edge and collision_features_from_surface, from', '/* collision_get_features_in_sphere for'))
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'kept'
            # (the N64's CPU has no fused multiply-add)
            made = subprocess.run([CC, '-std=gnu11', '-O2', '-w', '-fno-strict-aliasing', '-ffp-contract=off', '-x', 'c', '-', '-o', str(program), '-lm'],
                                  input='\n'.join((PRELUDE, small_math(), BSP, whole_words(cut(header, 'enum\n{\n\tMAXIMUM_COLLISION_FEATURES_PER_TEST', 'typedef char')),
                                                   whole_words(cut(header, 'struct n64_feature_reach\n', '};', True)), 'struct n64_feature_reach n64_feature_reach;',
                                                   whole_words(cut(header, 'struct n64_kept_line\n', 'boolean n64_kept_line_make(')),
                                                   whole_words(cut(text_of('physics/collision_bsp.c'), 'short collision_surface_polygon(\n', '\n}\n', True)),
                                                   whole_words(makers), whole_words(pieces), MAIN)), text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:3000])
            return subprocess.run([str(program)], text=True, capture_output=True)

    def test_kept_pieces_make_the_same_features(self):
        """the same counts, cylinders and prisms, to the bit, for each height and width"""
        ran = self.run_c()
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)

    def test_faults_are_found(self):
        """each of these changes in the kept pieces' code gives another list"""
        for old, new in (('prism->plane.d -= height * prism->plane.n.k;', ''), ('[component] -= height;', '[component] -= 0.f;'), ('(4 - point_index) & 3', 'point_index'),
                         ('back ? !line->projection_sign : line->projection_sign', 'line->projection_sign'), ('base_z = point->z - height;', ''),
                         ('n64_feature_reach.left_out[_collision_feature_prism] += 2;', 'n64_feature_reach.left_out[_collision_feature_prism]++;'),
                         ('distance += height * kept->plane.n.k;', ''), ('!(product > -_real_epsilon)', '!(product > _real_epsilon)'),
                         ('cache->room_used += size;', ''), ('if (cache->room_used + size > N64_PILL_CACHE_ROOM)', 'if (cache->room_used > N64_PILL_CACHE_ROOM)'),
                         ('(byte)(cache->room_used >> 3)', '(byte)(cache->room_used >> 4)')):
            def fault(text):
                self.assertIn(old, text)
                return text.replace(old, new)
            with self.subTest(old):
                self.assertIn(' move ', self.run_c(fault).stdout)


if __name__ == '__main__':
    unittest.main()
