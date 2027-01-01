"""The collision's quicker steps (source/physics) against the code that they stand for, on random shapes: a ray's walk, what a
pill's move cannot reach, the features' tests, the objects near a pill or in a sphere, an object's BSP out of reach. The game's own
functions, cut from its files, are compiled for this machine; no map is needed."""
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
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define ABS(a) ((a) < 0 ? -(a) : (a))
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
	long tree, ray, hits = 0, many = 0, lower = 0;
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
			struct collision_bsp_test_vector_result result[3]; struct collision_bsp_test_vector_context data; int answer[3], count[3], start; uint64_t told[3];
			real_point3d point = {fr(-4, 4), fr(-4, 4), fr(-4, 4)}; real_vector3d vector = way(); real length = rnd() % 3 ? fr(0, 1) : fr(0, 12), t = rnd() % 4 ? 1.f : fr(0, 2), hit = 1.f;
			unsigned flags = rnd() % 32;
			vector.i *= length; vector.j *= length; vector.k *= length; if (rnd() % 3 == 0) hit = fr(0, 1); /* (something nearer is known) */
			if (tree % 5 == 0) point.x = tree % 2 ? 4 : -4, vector.i = tree % 2 ? -8 : 8, t = 1.f;
			/* (the third time from the first node that divides a ball around the ray) */
			real size = rnd() % 2 ? 0 : fr(0, 1), half = (t > 1.f ? t : 1.f)/2; real_vector3d aside = way();
			real_point3d middle = {point.x + vector.i*half + aside.i*size, point.y + vector.j*half + aside.j*size, point.z + vector.k*half + aside.k*size};
			global_collision_bsp = &bsp; start = n64_level_node_around(&middle, sqrtf(vector.i*vector.i + vector.j*vector.j + vector.k*vector.k)*half + size); lower += start != 0;
			for (k = 0; k < 3; k++)
			{
				memset(&data, 0, sizeof(data)); memset(&result[k], 0, sizeof(result[k])); result[k].t = t*hit;
				data.flags = flags; data.bsp = &bsp; data.point = &point; data.vector = &vector; data.result = &result[k];
				data.last_leaf_index = data.last_plane_index = NONE; data.last_contents = 255; asked = 14695981039346656037ull; asked_count = 0;
				answer[k] = (k ? walk_new : walk_old)(&data, k == 2 ? start : 0, 0.f, t); told[k] = asked; count[k] = asked_count;
			}
			if (answer[0] != answer[1] || told[0] != told[1] || memcmp(&result[0], &result[1], sizeof(result[0])))
				return printf("tree %ld ray %ld differs: %d %d, t %g %g, leaves %d %d\n", tree, ray, answer[0], answer[1], result[0].t, result[1].t, result[0].leaf_count, result[1].leaf_count), 1;
			if (answer[1] != answer[2] || told[1] != told[2] || memcmp(&result[1], &result[2], sizeof(result[1])))
				return printf("tree %ld ray %ld differs from node %d\n", tree, ray, start), 2;
			hits += answer[0]; many += count[0] > 2;
		}
	}
	return printf("%ld hits, %ld with surfaces asked more than twice, %ld from a lower node\n", hits, many, lower), hits < 1000 || many < 1000 || lower < 20000;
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

OBJECTS = r'''
struct object_datum { struct { unsigned flags; int magic_number; real_point3d bounding_sphere_center; real bounding_sphere_radius; short type; unsigned short damage_flags; int next_object_index; } object; };
struct object_header_datum { short identifier; byte flags, type; struct object_datum *datum; };
enum { MAXIMUM_OBJECTS_PER_MAP = 512, MAXIMUM_CLUSTERS_PER_STRUCTURE = 512, CLUSTERS = 24, _object_invisible_bit = 3, _object_no_collisions_bit = 7, _object_dead_bit = 2, _collision_test_objects_first_type_bit = 8 };
struct cluster_partition { int count[CLUSTERS], list[CLUSTERS][MAXIMUM_OBJECTS_PER_MAP]; };
struct location { short cluster_index; };
/* one game for the code as it was and one for the quicker one: each has its own marks */
static struct game { struct object_header_datum headers[MAXIMUM_OBJECTS_PER_MAP]; struct object_datum objects[MAXIMUM_OBJECTS_PER_MAP]; int marker, inside; } games[2], *game;
#define global_object_marker (game->marker)
#define object_header_get(index) (&game->headers[(index) & 0xFFFF])
#define n64_object_header_lookup object_header_get
#define object_get(index) (object_header_get(index)->datum)
#define NUMBEROF(a) (int)(sizeof(a)/sizeof((a)[0]))
static struct cluster_partition collideable_object_cluster_partition, noncollideable_object_cluster_partition;
static short near_clusters[CLUSTERS]; static int near_count;
static short structure_clusters_in_sphere(short cluster, real_point3d const *center, real radius, short most, short *found) { memcpy(found, near_clusters, near_count*sizeof(short)); return near_count; }
static int cluster_partition_get_next_datum(struct cluster_partition *p, int *at) { int c = *at >> 16, n = (*at)++ & 0xFFFF; return n < p->count[c] ? p->list[c][n] : NONE; }
static int cluster_partition_get_first_datum(struct cluster_partition *p, int *at, short cluster) { *at = cluster << 16; return cluster_partition_get_next_datum(p, at); }
static int n64_cluster_partition_first_reference(struct cluster_partition *p, short cluster) { return cluster << 16; }
#define n64_cluster_partition_next_datum cluster_partition_get_next_datum
#define cluster_get_first_collideable_object(at, c) cluster_partition_get_first_datum(&collideable_object_cluster_partition, at, c)
#define cluster_get_next_collideable_object(at) cluster_partition_get_next_datum(&collideable_object_cluster_partition, at)
#define cluster_get_first_noncollideable_object(at, c) cluster_partition_get_first_datum(&noncollideable_object_cluster_partition, at, c)
#define cluster_get_next_noncollideable_object(at) cluster_partition_get_next_datum(&noncollideable_object_cluster_partition, at)
static void object_marker_begin(void) { if (game->inside) puts("a search in a search"), exit(1); game->inside = TRUE; ++game->marker; }
static void object_marker_end(void) { game->inside = FALSE; }
struct collision_feature_list { int count, objects[4096]; };
/* the game's own first tests; what passes them makes pieces, in this order */
static void object_get_features_in_sphere(unsigned flags, int index, real_point3d const *center, real radius, real height, real width, int ignore, struct collision_feature_list *features)
{
	struct object_datum *object = object_get(index);
	if (index != ignore && !TEST_FLAG(object->object.flags, _object_invisible_bit) && !TEST_FLAG(object->object.flags, _object_no_collisions_bit) &&
		(!TEST_FLAG(object->object.damage_flags, _object_dead_bit) || object->object.type != _object_type_biped) &&
		point_in_sphere(center, &object->object.bounding_sphere_center, object->object.bounding_sphere_radius + radius) &&
		TEST_FLAG(flags, object->object.type + _collision_test_objects_first_type_bit))
		features->objects[features->count++] = index;
}
struct n64_pill_cache { short cluster_count; short *cluster_indices; };
'''

PILL_AS_IT_WAS = r'''
static void pill_old(struct n64_pill_cache *cache, unsigned flags, real_point3d const *center, real radius, real height, real width, int ignore_object_index, struct collision_feature_list *features)
{
	int index, at, object_index;
	object_marker_begin();
	for (index = 0; index < cache->cluster_count; index++)
		for (object_index = cluster_get_first_collideable_object(&at, cache->cluster_indices[index]); object_index != NONE; object_index = cluster_get_next_collideable_object(&at))
			if (n64_object_mark(object_get(object_index)))
				object_get_features_in_sphere(flags, object_index, center, radius, height, width, ignore_object_index, features);
	object_marker_end();
}
'''

SEARCHES = r'''
static real grid(int whole, real most) { return whole ? (real)((int)(rnd() % (unsigned)(2*most + 1)) - (int)most) : fr(-most, most); }
static void place(int i) /* (whole numbers often: an object just touches the sphere) */
{
	int whole = rnd() % 3 != 0, k; real_point3d p = {grid(whole, 12), grid(whole, 12), grid(whole, 4)}; real r = whole ? rnd() % 6 : fr(0, 5);
	for (k = 0; k < 2; k++) games[k].objects[i].object.bounding_sphere_center = p, games[k].objects[i].object.bounding_sphere_radius = r;
	n64_object_reach_set(i, &games[1].objects[i]);
}
static void make(int i)
{
	int type = rnd() % NUMBER_OF_OBJECT_TYPES, salt = rnd() | 1, k; unsigned flags = rnd() & rnd() & rnd(), damage = rnd() & rnd();
	for (k = 0; k < 2; k++)
	{
		struct object_datum *o = &games[k].objects[i];
		games[k].headers[i].identifier = salt; games[k].headers[i].type = type; games[k].headers[i].datum = o;
		o->object.type = type; o->object.flags = flags; o->object.damage_flags = damage; o->object.next_object_index = NONE; o->object.magic_number = games[k].marker - 1;
	}
	place(i);
}
int main(void)
{
	static int found[2][600]; static struct collision_feature_list pieces[2]; long world, ask, some = 0, full = 0, twice = 0, touching = 0, near = 0; int k, i, c;
	for (world = 0; world < WORLDS; world++)
	{
		int objects = rnd() % 4 ? 1 + rnd() % 60 : 1 + rnd() % MAXIMUM_OBJECTS_PER_MAP;
		for (k = 0; k < 2; k++) games[k].marker = 0;
		for (i = 0; i < objects; i++) make(i);
		for (ask = 0; ask < 100; ask++)
		{
			int whole = rnd() % 3 != 0; real_point3d center = {grid(whole, 12), grid(whole, 12), grid(whole, 4)}; real radius = whole ? rnd() % 6 : fr(0, 6); struct location location = {0};
			unsigned classes = rnd() % 4, types = rnd() % 3 ? rnd() : 0, flags = (rnd() | rnd()) << 8; short most = rnd() % 3 ? 64 : rnd() % 8; int ignore = rnd() % objects, count[2];
			struct n64_pill_cache cache;
			if (ask % 8 == 0) /* (the objects are listed again, in another order) */
			{
				memset(&collideable_object_cluster_partition, 0, sizeof(struct cluster_partition)); memset(&noncollideable_object_cluster_partition, 0, sizeof(struct cluster_partition));
				for (i = 0; i < objects; i++)
				{
					int at = rnd() % 7 ? (int)(i*7919u % objects) : i, handle; struct cluster_partition *p = at % 4 ? &collideable_object_cluster_partition : &noncollideable_object_cluster_partition;
					handle = games[0].headers[at].identifier << 16 | at;
					for (c = 0; c < CLUSTERS; c++) if (rnd() % 5 == 0 && p->count[c] < MAXIMUM_OBJECTS_PER_MAP) { int n, listed = FALSE; for (n = 0; n < p->count[c]; n++) listed |= (p->list[c][n] & 0xFFFF) == at; if (!listed) p->list[c][p->count[c]++] = handle; }
				}
			}
			else if (rnd() % 2) place(rnd() % objects);
			near_count = 0; for (c = rnd() % 4; c < CLUSTERS; c += 1 + rnd() % 8) near_clusters[near_count++] = c;
			if (rnd() % 8 == 0) near_clusters[near_count++ - (near_count > CLUSTERS - 1)] = near_clusters[0]; /* (a cluster twice) */
			cache.cluster_count = near_count; cache.cluster_indices = near_clusters;
			ignore |= games[0].headers[ignore].identifier << 16;
			for (k = 0; k < 2; k++)
			{
				game = &games[k]; memset(found[k], 0x55, sizeof(found[k])); pieces[k].count = 0;
				if (ask % 3 == 0) (k ? pill_new : pill_old)(&cache, flags, &center, radius, 1, 1, ignore, &pieces[k]);
				count[k] = (k ? objects_in_sphere_new : objects_in_sphere_old)(classes, types, &location, &center, radius, found[k], most);
				if (ask % 5 == 0) count[k] += objects_in_clusters_by_indices_old(classes, near_count, near_clusters, 512, found[k] + 80); /* (the aim's search: every object) */
			}
			if (count[0] != count[1] || memcmp(found[0], found[1], sizeof(found[0]))) return printf("world %ld question %ld: %d objects found, %d before\n", world, ask, count[1], count[0]), 1;
			if (pieces[0].count != pieces[1].count || memcmp(pieces[0].objects, pieces[1].objects, pieces[0].count*sizeof(int))) return printf("world %ld question %ld: %d objects with pieces, %d before\n", world, ask, pieces[1].count, pieces[0].count), 1;
			if (games[0].marker != games[1].marker) return puts("another number of searches"), 1;
			some += found[0][0] != 0x55555555; full += most > 0 && found[0][most - 1] != 0x55555555; near += pieces[0].count;
			for (i = 0; i < objects; i++) { struct object_datum *o = &games[0].objects[i]; real reach = o->object.bounding_sphere_radius + radius; touching += reach > 0 && distance_squared3d(&center, &o->object.bounding_sphere_center) == reach*reach; twice += o->object.magic_number != games[1].objects[i].object.magic_number; }
		}
	}
	return printf("%ld searches found objects, %ld lists full, %ld objects just touched, %ld left unmarked, %ld objects near a pill\n", some, full, touching, twice, near), some < 1000 || full < 100 || touching < 1000 || twice < 1000 || near < 1000;
}
'''


BALLS = r'''
int main(void)
{
	long n, out = 0, near = 0;
	for (n = 0; n < 2000000; n++)
	{
		struct collision_bsp bsp; real_matrix4x3 m; real_vector3d f = way(), s = way(), v = way(); real_point3d point; real r = fr(0.01f, 3), l, ball[3], reach = rnd() % 2 ? fr(0, 1) : 0.f;
		double cx, cy, cz, vv, at, d; int k, ray = rnd() % 3; union n64_ball_word words[4];
		memset(&bsp, 0, sizeof(bsp)); memset(words, 0, sizeof(words));
		for (k = 0; k < 3; k++) words[k].value = ball[k] = fr(-3, 3);
		words[3].value = r + r/64 + 1.f/64 + sqrtf(ball[0]*ball[0] + ball[1]*ball[1] + ball[2]*ball[2])/256;
		bsp.bsp3d.nodes.definition = words[0].definition; bsp.bsp3d.planes.definition = words[1].definition; bsp.leaves.definition = words[2].definition; bsp.bsp2d_references.definition = words[3].definition;
		l = f.i*s.i + f.j*s.j + f.k*s.k; s.i -= l*f.i; s.j -= l*f.j; s.k -= l*f.k; l = sqrtf(s.i*s.i + s.j*s.j + s.k*s.k); if (l < 0.01f) continue;
		s.i /= l; s.j /= l; s.k /= l; m.forward = f; m.left = s; m.scale = rnd() % 3 ? 1.f : fr(0.3f, 3);
		m.up.i = f.j*s.k - f.k*s.j; m.up.j = f.k*s.i - f.i*s.k; m.up.k = f.i*s.j - f.j*s.i; m.position.x = fr(-200, 200); m.position.y = fr(-200, 200); m.position.z = fr(-50, 50);
		cx = m.position.x + (double)m.scale*(ball[0]*(double)f.i + ball[1]*(double)s.i + ball[2]*(double)m.up.i);
		cy = m.position.y + (double)m.scale*(ball[0]*(double)f.j + ball[1]*(double)s.j + ball[2]*(double)m.up.j);
		cz = m.position.z + (double)m.scale*(ball[0]*(double)f.k + ball[1]*(double)s.k + ball[2]*(double)m.up.k);
		l = rnd() % 2 ? r*m.scale + reach : rnd() % 2 ? 3*r*m.scale + reach : 60; point.x = cx + fr(-l, l); point.y = cy + fr(-l, l); point.z = cz + fr(-l, l);
		l = ray ? fr(0.001f, rnd() % 2 ? 1 : 100) : 0; v.i *= l; v.j *= l; v.k *= l;
		cx -= point.x; cy -= point.y; cz -= point.z; vv = (double)v.i*v.i + (double)v.j*v.j + (double)v.k*v.k; at = vv > 0 ? (cx*v.i + cy*v.j + cz*v.k)/vv : 0; at = at < 0 ? 0 : at > 1 ? 1 : at;
		cx -= at*v.i; cy -= at*v.j; cz -= at*v.k; d = sqrt(cx*cx + cy*cy + cz*cz); k = n64_bsp_out_of_reach(&bsp, &m, &point, ray ? &v : 0, reach);
		if (k && d <= r*m.scale + reach) return printf("shape %ld: %g from the middle, the ball %g + %g, said to be out of reach\n", n, d, r*m.scale, reach), 1;
		out += k; near += d <= r*m.scale + reach;
		words[3].value = 0; bsp.bsp2d_references.definition = words[3].definition; if (n64_bsp_out_of_reach(&bsp, &m, &point, ray ? &v : 0, reach)) return puts("without a ball, but passed over"), 1;
	}
	return printf("%ld out of reach, %ld met\n", out, near), out < 400000 || near < 200000;
}
'''

BOXES = r'''
static short ends(real low) { return (short)(low*256.f); }
/* how far a place is from the box: 0 inside */
static double away(double const *low, double const *high, double const *p)
{ double sum = 0; int k; for (k = 0; k < 3; k++) { double d = low[k] - p[k] > 0 ? low[k] - p[k] : p[k] - high[k] > 0 ? p[k] - high[k] : 0; sum += d*d; } return sqrt(sum); }
int main(void)
{
	long n, out[2] = {0, 0}, met[2] = {0, 0}, kept[2] = {0, 0};
	for (n = 0; n < 3000000; n++)
	{
		struct collision_bsp bsp; union { void *word; short ends[2]; } words[3]; double low[3], high[3], p[3], v[3], first = 0, last = 1, far; int k, ray = n & 1, miss = 0, said;
		real span = rnd() % 4 ? 3 : 60; real_point3d point; real_vector3d vector = way(); real length = ray ? fr(0.001f, rnd() % 2 ? 2 : 200) : 0, radius = fr(0.01f, 2);
		memset(&bsp, 0, sizeof(bsp));
		for (k = 0; k < 3; k++)
		{
			real a = fr(-span, span), b = a + fr(0.03f, rnd() % 3 ? 1 : span);
			words[k].word = 0; words[k].ends[0] = ends(a); words[k].ends[1] = ends(b) + 1; low[k] = words[k].ends[0]/256.; high[k] = words[k].ends[1]/256.;
		}
		bsp.bsp2d.nodes.definition = words[0].word; bsp.surfaces.definition = words[1].word; bsp.edges.definition = words[2].word;
		vector.i *= length; vector.j *= length; vector.k *= length; if (rnd() % 8 == 0) vector.j = 0; if (rnd() % 8 == 0) vector.i = 0;
		v[0] = vector.i; v[1] = vector.j; v[2] = vector.k;
		for (k = 0; k < 3; k++) p[k] = fr(low[k] - 1.5f*radius, high[k] + 1.5f*radius) - (ray ? v[k]*fr(0, 1) : 0) + (rnd() % 16 ? 0 : fr(-span, span));
		point.x = p[0]; point.y = p[1]; point.z = p[2]; p[0] = point.x; p[1] = point.y; p[2] = point.z;
		if (ray)
		{
			for (k = 0; k < 3; k++)
			{
				double t, u, w;
				if (v[k] == 0) { if (p[k] < low[k] || p[k] > high[k]) miss = 1; continue; }
				t = (low[k] - p[k])/v[k]; u = (high[k] - p[k])/v[k]; if (t > u) w = t, t = u, u = w; if (t > first) first = t; if (u < last) last = u;
			}
			miss |= first > last; said = n64_bsp_box_out_of_ray(&bsp, &point, &vector);
			/* (1/64 of room is in the box: a ray that crosses the box's inner part is never passed over) */
			if (said && !miss && (last - first)*length > 0.002) return printf("ray %ld: in the box for %g, said to miss it\n", n, (last - first)*length), 1;
		}
		else
		{
			far = away(low, high, p); miss = far > radius; said = n64_bsp_box_out_of_sphere(&bsp, &point, radius);
			if (said && far < radius*0.99999 - 0.00002) return printf("sphere %ld: %g from the box, radius %g, said to miss it\n", n, far, radius), 1;
		}
		out[ray] += said; met[ray] += !miss; kept[ray] += miss && !said;
		words[0].word = 0; bsp.bsp2d.nodes.definition = 0; if (ray ? n64_bsp_box_out_of_ray(&bsp, &point, &vector) : n64_bsp_box_out_of_sphere(&bsp, &point, radius)) return puts("without a box, but passed over"), 1;
	}
	return printf("spheres: %ld out, %ld in, %ld kept for nothing; rays: %ld, %ld, %ld\n", out[0], met[0], kept[0], out[1], met[1], kept[1]), out[0] < 200000 || met[0] < 200000 || out[1] < 200000 || met[1] < 50000 || kept[0] > 200 || kept[1] > 200;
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
    found = [cut(math, 'union real_point2d\n', 'union real_vector4d\n'), cut(math, 'struct real_matrix4x3\n', 'typedef struct real_matrix4x3 real_matrix4x3;', True),
             cut(math, 'struct real_plane3d\n', 'typedef struct real_plane3d real_plane3d;', True),
             'static ' + cut(code, 'short const global_projection3d_mappings', '};', True), 'static ' + cut(code, 'real_vector2d *perpendicular2d(', '\n}\n', True)]
    for name in ('set_real_point2d vector_from_points2d scale_vector2d magnitude_squared2d magnitude2d normalize2d dot_product2d cross_product2d projection_from_vector3d '
                 'projection_sign_from_vector3d project_point3d set_real_point3d set_real_vector3d point_from_line3d vector_from_points3d scale_vector3d magnitude_squared3d '
                 'magnitude3d normalize3d dot_product3d add_vectors3d subtract_vectors3d plane3d_distance_to_point distance_squared3d point_in_sphere').split():
        found.append(re.search(rf'^__inline \w+ \*?{name}\([^;{{]*\{{.*?^\}}\n', math, re.M | re.S)[0].replace('__inline', 'static', 1))
    return '\n'.join(found)


@unittest.skipUnless(CC, 'no C compiler on this machine')
class CollisionStepTests(unittest.TestCase):
    def run_c(self, *parts, answer=0):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'steps'
            # (the N64's CPU has no fused multiply-add)
            made = subprocess.run([CC, '-std=gnu11', '-O2', '-w', '-fno-strict-aliasing', '-ffp-contract=off', '-x', 'c', '-', '-o', str(program), '-lm'],
                                  input='\n'.join((PRELUDE, small_math(), RANDOM, *parts)), text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:3000])
            ran = subprocess.run([str(program)], text=True, capture_output=True)
            self.assertEqual(ran.returncode, answer, ran.stdout + ran.stderr)

    def bsp_structures(self):
        """(with 32-bit or with 16-bit indices: as the headers say)"""
        definitions = text_of('physics/collision_bsp_definitions.h')
        return whole_words('\n'.join((
            '#define HALO_N64', cut(text_of('physics/bsp3d.h'), '/* ---------- macros */', '/* ---------- prototypes'), '#undef HALO_N64', 'struct bsp2d { struct tag_block nodes; };',
            cut(definitions, 'struct collision_surface\n', '};', True), cut(definitions, 'struct collision_bsp\n', '};', True))))

    def test_a_rays_walk(self):
        """the loop against the walk that calls itself: each answer, each surface asked, in its order; also from a lower node"""
        code = text_of('physics/collision_bsp.c')
        both = cut(code, '#ifdef HALO_N64\n/* a plane that the ray crosses', 'static boolean collision_surface_test_pill(')
        new, old = both.split('\n#else\n')
        names = re.findall(r'^\s+(_collision_test_\w+),?.*$', cut(text_of('physics/collisions.h'), '_collision_test_front_facing_surfaces_bit', '_collision_test_structure_bit'), re.M)
        around = whole_words(cut(code, 'long n64_level_node_around(\n', '\n}\n', True))
        room = 'real const reach = radius*1.03125f'
        self.assertEqual(around.count(room), 1)
        for start, answer in ((around, 0), (around.replace(room, 'real const reach = radius*0.5f'), 2)):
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
                       'static struct collision_bsp *global_collision_bsp;\n#define ABS(x) fabsf(x)\n', start, '#define walk_new collision_bsp_test_vector_recursive_new\n#define walk_old collision_bsp_test_vector_recursive_old', WALK, answer=answer)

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

    def test_the_objects_in_reach(self):
        """the bounding sphere asked before the mark: the same objects in the same order, also when the list is full"""
        objects, code = text_of('objects/objects.c'), text_of('physics/collisions.c')
        search = whole_words(cut(objects, 'short objects_in_sphere(\n\tunsigned long class_flags,\n\tunsigned long type_flags,\n\tstruct location const *location,\n\treal_point3d const *center,\n\treal radius,\n\tlong *object_indices,\n\tshort maximum_count)\n{', '\n}\n', True))
        names = ['objects_in_sphere', 'objects_in_clusters_by_indices']
        header = text_of('objects/objects.h')
        reach = whole_words(cut(header, '#define N64_OBJECT_REACH_UNKNOWN', '\n}\n#endif\n') + '\n}\n' + cut(objects, '/* (objects.h) */\nunsigned long n64_object_reaches[', 'void n64_reach_box_from_vector('))
        pill = cut(code, 'static boolean n64_pill_features_in_sphere(', 'short collision_move_pill(')
        self.run_c(cut(text_of('objects/object_types.h'), 'enum\n{\n\t_object_type_biped = 0,', '};', True).replace('UNSIGNED_LONG_MAX', '-1'), OBJECTS,
                   whole_words(cut(text_of('objects/objects.h'), 'static __inline__ __attribute__((always_inline)) boolean n64_object_mark(', '\n}\n', True)),
                   'static boolean object_mark_function(int index) { return n64_object_mark(object_get(index)); }',
                   renamed(whole_words(cut(objects, 'short objects_in_clusters_by_indices(', '\n}\n', True)) + search, names, '_old'),
                   '#define HALO_N64\n/* (no projectile here waits for its links) */\n#define n64_projectile_links_make_in_sphere(center, radius) ((void)0)', reach, renamed(search, names, '_new'), PILL_AS_IT_WAS,
                   'static void pill_new(struct n64_pill_cache *cache, unsigned flags, real_point3d const *center, real radius, real height, real width, int ignore_object_index, struct collision_feature_list *features)\n{\n\tstruct n64_reach_box box; int index;',
                   whole_words(cut(pill, '\t\tobject_marker_begin();\n', 'object_marker_end();', True)), '}\n#define WORLDS 1000', SEARCHES)
    def test_an_objects_bsp_out_of_reach(self):
        """nothing that the ball meets is passed over, nor what the box meets"""
        definitions, code = text_of('physics/collision_bsp_definitions.h'), text_of('physics/collision_models.c')
        box = whole_words(cut(code, '__attribute__((hot, optimize("O2"))) boolean n64_bsp_box_out_of_sphere(', '\n}\n', True) +
                          cut(code, 'static __attribute__((hot, optimize("O2"))) boolean n64_bsp_box_out_of_ray(', '\n}\n', True))
        words = cut(definitions, '#define N64_BSP_BOX(', '};', True)
        self.run_c(self.bsp_structures(), words, box, BOXES)
        for right, wrong in (('squared += away*away;\n\tif ((away = z', 'squared = away*away;\n\tif ((away = z'), ('> size_y*along_z + size_z*along_y', '> size_y*along_z')):
            self.assertEqual(box.count(right), 1)
            self.run_c(self.bsp_structures(), words, box.replace(right, wrong), BOXES, answer=1)
        self.run_c(self.bsp_structures(), cut(definitions, '#define N64_BSP_BALL(', '};', True),
                   whole_words(cut(code, 'static __attribute__((hot, optimize("O2"))) boolean n64_bsp_out_of_reach(', '\n}\n', True)), BALLS)


if __name__ == '__main__':
    unittest.main()
