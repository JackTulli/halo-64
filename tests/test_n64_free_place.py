"""A body's free place beside a vehicle (source/physics/collisions.c, collision_fix_pill) and the short copy of the level's tree around
a body that falls dead (source/physics/collision_bsp.c, n64_near_bsp), against the original code. For the place the same file still
holds it, for other machines: the list of all features near the place. On random boxes, models (with and without the converter's ball),
bodies and pills both must find the same place, to the last bit, also when the list is full. For the tree: the same leaf for every point in reach. The game's own
functions, cut from its files, are compiled for this machine; no map is needed. Faults put into the new code on purpose must be found."""
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_n64_collision_steps as steps  # noqa: E402
from test_n64_collision_steps import CC, cut, small_math, text_of, whole_words  # noqa: E402

MORE = r"""
#include <stdlib.h>
#define REAL_MIN (-FLT_MAX)
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define ABS(a) ((a) < 0 ? -(a) : (a))
#define NUMBEROF(a) ((int)(sizeof(a)/sizeof(*(a))))
#define csmemset memset
#define csmemcpy memcpy
#undef LONG_MIN
"""

# the pieces that a sphere reaches, found plainly; the level and the objects
WORLD = r"""
/* the level's and an object's walk, plainly: the pieces of a BSP that a sphere reaches */
static uint64_t seed = 88172645463325252ull;
static unsigned rnd(void) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return seed >> 32; }
static int grid;
static real fr0(real a, real b) { return a + (b - a) * (rnd() / 4294967296.f); }
static real fr(real a, real b) { real v = fr0(a, b); if (grid) { v = floorf(v*8.f + .5f)/8.f; if (a > 0 && v < .125f) v = .125f; } return v; }
static void add_unique(int *count, int *indices, int index)
{ int i; for (i = 0; i < *count; i++) if (indices[i] == index) return; if (*count < 256) indices[(*count)++] = index; }
static int edge_hits(real_point3d const *a, real_point3d const *b, real_point3d const *center, real r)
{
	real px = a->x-center->x, py = a->y-center->y, pz = a->z-center->z, c = px*px+py*py+pz*pz - r*r, i, j, k, B, A, D, n;
	if (c < 0.f) return 1;
	i = b->x-a->x; j = b->y-a->y; k = b->z-a->z; B = i*px+j*py+k*pz; if (B >= 0.f) return 0;
	A = i*i+j*j+k*k; D = B*B - A*c; if (D <= 0.f) return 0; n = -A - B; return n < 0.f || n*n < D;
}
static int collision_bsp_test_sphere(struct collision_bsp const *bsp, short count, byte const *flags, real_point3d const *center, real radius, struct collision_bsp_test_sphere_result *result)
{
	int s;
	result->surface_count = result->edge_count = result->vertex_count = result->leaf_count = 0;
	for (s = 0; s < bsp->surfaces.count; s++)
	{
		struct collision_surface const *surface = (struct collision_surface *)bsp->surfaces.address + s;
		real_plane3d plane; int e = surface->first_edge_index, hit = 0, inside = 1; real d;
		bsp3d_get_plane_from_designator(&bsp->bsp3d, surface->plane_designator, &plane);
		d = center->x*plane.n.i + center->y*plane.n.j + center->z*plane.n.k - plane.d;
		do {
			struct collision_edge const *edge = (struct collision_edge *)bsp->edges.address + e;
			int rv = edge->surface_indices[1] == s;
			struct collision_vertex const *v0 = (struct collision_vertex *)bsp->vertices.address + edge->vertex_indices[rv];
			struct collision_vertex const *v1 = (struct collision_vertex *)bsp->vertices.address + edge->vertex_indices[!rv];
			real x = v0->point.x-center->x, y = v0->point.y-center->y, z = v0->point.z-center->z;
			real ei = v1->point.x-v0->point.x, ej = v1->point.y-v0->point.y, ek = v1->point.z-v0->point.z;
			if (x*x+y*y+z*z <= radius*radius) { add_unique(&result->vertex_count, result->vertex_indices, edge->vertex_indices[rv]); hit = 1; }
			if (edge_hits(&v0->point, &v1->point, center, radius)) { add_unique(&result->edge_count, result->edge_indices, e); hit = 1; }
			if ((ej*(-z) - ek*(-y))*plane.n.i + (ek*(-x) - ei*(-z))*plane.n.j + (ei*(-y) - ej*(-x))*plane.n.k < 0.f) inside = 0;
			e = edge->edge_indices[rv];
		} while (e != surface->first_edge_index);
		if (hit || (inside && d < radius && d > -radius)) add_unique(&result->surface_count, result->surface_indices, s);
	}
	return result->surface_count > 0 || result->edge_count > 0;
}
static real floor_z;
static boolean collision_test_point(unsigned int flags, real_point3d const *point, int ignore)
{
	unsigned a, b, c; memcpy(&a, &point->x, 4); memcpy(&b, &point->y, 4); memcpy(&c, &point->z, 4);
	return point->z < floor_z || (((a * 2654435761u) ^ (b * 40503u) ^ c * 2246822519u) >> 28) == 0;
}
enum { MAX_BOXES = 48, MAX_OBJECTS = 6 };
struct mesh { struct collision_bsp bsp; struct collision_vertex v[8*MAX_BOXES + 9]; struct collision_edge e[12*MAX_BOXES + MAX_BOXES*6 + 9]; struct collision_surface s[6*MAX_BOXES + 6*MAX_BOXES + 6]; real_plane3d p[12*MAX_BOXES + 3]; int nv, ne, ns, np; };
struct thing { int body, nodes; struct mesh mesh[3]; real_matrix4x3 m[3]; real_point3d base; real height, width; };
static struct mesh level; static struct thing things[MAX_OBJECTS]; static int thing_count;
static real_matrix4x3 identity_matrix; static real_matrix4x3 const *global_identity4x3 = &identity_matrix;
static void biped_get_physics_pill(int index, real_point3d *base, real *height, real *width) { *base = things[index].base; *height = things[index].height; *width = things[index].width; }
"""

GATHER = r"""
static int global_current_collision_users[32]; static int global_current_collision_user_depth = 1;
enum { MAXIMUM_COLLISION_USER_STACK_DEPTH = 32, _collision_user_bipeds = 1 };
static real_vector3d down = { { 0.f, 0.f, -1.f } }; static real_vector3d const *global_down3d = &down;
static boolean collision_get_features_in_sphere(unsigned int flags, real_point3d const *center, real radius, real height, real width, int ignore, struct collision_feature_list *features)
{
	static struct collision_bsp_test_sphere_result result;
	int o, n;
	collision_features_new(features);
	radius += 0.0625f;
	if (collision_bsp_test_sphere(&level.bsp, 0, NULL, center, radius, &result))
	{
		if (n64_pill_place) n64_place_note_level(n64_pill_place, &level.bsp, &result);
		else collision_bsp_get_features_in_sphere(&level.bsp, &result, NULL, height, width, NONE, features);
	}
	for (o = 0; o < thing_count; o++)
	{
		struct thing *t = &things[o];
		if (o == ignore) continue;
		if (t->body)
		{
			real_point3d base; real h, w;
			if (n64_pill_place) { n64_place_note_bsp(n64_pill_place, NULL, NULL, o); continue; }
			biped_get_physics_pill(o, &base, &h, &w); base.z += h;
			collision_features_from_point(&base, h + height, w + width, o, NONE, 0, (byte)NONE, NONE, features);
		}
		else for (n = 0; n < t->nodes; n++)
		{
			real_matrix4x3 inverse; real_point3d c;
			if (n64_pill_place) { n64_place_note_bsp(n64_pill_place, &t->mesh[n].bsp, &t->m[n], o); continue; }
			matrix4x3_inverse(&t->m[n], &inverse); matrix4x3_transform_point(&inverse, center, &c);
			if (collision_bsp_test_sphere(&t->mesh[n].bsp, 0, NULL, &c, inverse.scale * radius, &result))
				collision_bsp_get_features_in_sphere(&t->mesh[n].bsp, &result, &t->m[n], height, width, o, features);
		}
	}
	return 1;
}
"""

SEARCH = r"""
static real_vector3d way(void)
{
	real_vector3d v; real l;
	do { v.i = fr(-1, 1); v.j = fr(-1, 1); v.k = fr(-1, 1); l = sqrtf(v.i*v.i + v.j*v.j + v.k*v.k); } while (l < 0.1f || l > 1.f);
	v.i /= l; v.j /= l; v.k /= l; return v;
}
static void basis(real_vector3d *f, real_vector3d *l, real_vector3d *u)
{
	int kind = rnd() % 4;
	if (kind == 0) { f->i=1;f->j=0;f->k=0; l->i=0;l->j=1;l->k=0; u->i=0;u->j=0;u->k=1; return; }
	if (kind == 1) { real a = fr(0, 6.28f); f->i=cosf(a);f->j=sinf(a);f->k=0; l->i=-f->j;l->j=f->i;l->k=0; u->i=0;u->j=0;u->k=1; return; }
	{ real d, n; *f = way(); do { *l = way(); d = f->i*l->i+f->j*l->j+f->k*l->k; l->i-=d*f->i; l->j-=d*f->j; l->k-=d*f->k; n = sqrtf(l->i*l->i+l->j*l->j+l->k*l->k); } while (n < 0.1f); l->i/=n;l->j/=n;l->k/=n;
	  u->i = f->j*l->k - f->k*l->j; u->j = f->k*l->i - f->i*l->k; u->k = f->i*l->j - f->j*l->i; }
}
static void mesh_reset(struct mesh *m) { m->nv = m->ne = m->ns = m->np = 0; }
static void add_loop(struct mesh *m, int surface, int const *loop, int count)
{
	int i, e, mine[8], side[8];
	for (i = 0; i < count; i++)
	{
		int a = loop[i], b = loop[(i+1)%count];
		for (e = 0; e < m->ne; e++) if (m->e[e].vertex_indices[0] == b && m->e[e].vertex_indices[1] == a && m->e[e].surface_indices[1] == -1) break;
		if (e == m->ne) { m->ne++; m->e[e].vertex_indices[0] = a; m->e[e].vertex_indices[1] = b; m->e[e].surface_indices[0] = surface; m->e[e].surface_indices[1] = -1; side[i] = 0; }
		else { m->e[e].surface_indices[1] = surface; side[i] = 1; }
		mine[i] = e; m->v[a].first_edge_index = e;
	}
	for (i = 0; i < count; i++) m->e[mine[i]].edge_indices[side[i]] = mine[(i+1)%count];
	m->s[surface].first_edge_index = mine[0];
}
static int sheets; /* sheets that are almost a line, in every model */
static real_matrix4x3 const *stands; /* (boxes that stand upright once this turns them, but for rounding) */
static void add_box(struct mesh *m, real_point3d o, real a, real b, real c, int aligned)
{
	static const int faces[6][4] = { {0,4,6,2}, {1,3,7,5}, {0,1,5,4}, {2,6,7,3}, {0,2,3,1}, {4,5,7,6} };
	real_vector3d f, l, u; int i, k, base = m->nv;
	if (aligned) { f.i=1;f.j=0;f.k=0; l.i=0;l.j=1;l.k=0; u.i=0;u.j=0;u.k=1; } else basis(&f, &l, &u);
	if (stands)
	{
		f.i = stands->forward.i; f.j = stands->left.i; f.k = stands->up.i; l.i = stands->forward.j; l.j = stands->left.j; l.k = stands->up.j;
		u.i = stands->forward.k; u.j = stands->left.k; u.k = stands->up.k;
	}
	for (i = 0; i < 8; i++)
	{
		real x = (i&1) ? a : -a, y = (i&2) ? b : -b, z = (i&4) ? c : -c;
		m->v[base+i].point.x = o.x + f.i*x + l.i*y + u.i*z;
		m->v[base+i].point.y = o.y + f.j*x + l.j*y + u.j*z;
		m->v[base+i].point.z = o.z + f.k*x + l.k*y + u.k*z;
	}
	m->nv += 8;
	for (k = 0; k < 6; k++)
	{
		/* faces[k] as written winds with its normal outwards or inwards: tell by the middle */
		int loop[4], split = rnd() % 5 == 0, s, pl; real_vector3d e1, e2, n, out_; real len; real_point3d mid = {0};
		for (i = 0; i < 4; i++) loop[i] = base + faces[k][i];
		for (i = 0; i < 4; i++) { mid.x += m->v[loop[i]].point.x/4; mid.y += m->v[loop[i]].point.y/4; mid.z += m->v[loop[i]].point.z/4; }
		e1.i = m->v[loop[1]].point.x - m->v[loop[0]].point.x; e1.j = m->v[loop[1]].point.y - m->v[loop[0]].point.y; e1.k = m->v[loop[1]].point.z - m->v[loop[0]].point.z;
		e2.i = m->v[loop[2]].point.x - m->v[loop[0]].point.x; e2.j = m->v[loop[2]].point.y - m->v[loop[0]].point.y; e2.k = m->v[loop[2]].point.z - m->v[loop[0]].point.z;
		n.i = e1.j*e2.k - e1.k*e2.j; n.j = e1.k*e2.i - e1.i*e2.k; n.k = e1.i*e2.j - e1.j*e2.i;
		out_.i = mid.x - o.x; out_.j = mid.y - o.y; out_.k = mid.z - o.z;
		if (n.i*out_.i + n.j*out_.j + n.k*out_.k < 0) { int t = loop[1]; loop[1] = loop[3]; loop[3] = t; n.i = -n.i; n.j = -n.j; n.k = -n.k; }
		len = sqrtf(n.i*n.i+n.j*n.j+n.k*n.k); n.i/=len; n.j/=len; n.k/=len;
		pl = m->np++;
		s = rnd() % 3 == 0;
		m->p[pl].n.i = s ? -n.i : n.i; m->p[pl].n.j = s ? -n.j : n.j; m->p[pl].n.k = s ? -n.k : n.k;
		m->p[pl].d = n.i*m->v[loop[0]].point.x + n.j*m->v[loop[0]].point.y + n.k*m->v[loop[0]].point.z; if (s) m->p[pl].d = -m->p[pl].d;
		if (!split)
		{
			int surface = m->ns++; m->s[surface].plane_designator = pl | (s ? INT_MIN : 0); m->s[surface].flags = 0; m->s[surface].material_index = 0; m->s[surface].breakable_surface_index = 0;
			add_loop(m, surface, loop, 4);
		}
		else
		{
			int t0[3] = {loop[0], loop[1], loop[2]}, t1[3] = {loop[0], loop[2], loop[3]}, surface;
			surface = m->ns++; m->s[surface].plane_designator = pl | (s ? INT_MIN : 0); m->s[surface].flags = 0; add_loop(m, surface, t0, 3);
			surface = m->ns++; m->s[surface].plane_designator = pl | (s ? INT_MIN : 0); m->s[surface].flags = 0; add_loop(m, surface, t1, 3);
		}
	}
}
/* (the last such sheets: where in the world their line goes on) */
static struct { int thing, node; real_point3d start; real_vector3d along, up; } lines[8]; static int line_count;
/* a three-cornered sheet, both sides, whose corners lie (almost) in a line */
static int add_thin(struct mesh *m)
{
	static const real thin[] = { 0.f, 0.f, 1e-6f, 1e-5f, 1e-4f, 1e-3f, 0.01f };
	real wide = thin[sheets ? 2 + rnd() % 3 : rnd() % (grid ? 2 : 7)], length = fr(0.02f, 0.5f), at = fr0(0.f, 1.f); real_vector3d f, l, u; int base = m->nv, plane = m->np++, side, k;
	basis(&f, &l, &u);
	if (rnd() % 2) { real_vector3d t = f; f = u; u = t; }
	if (grid) at = 0.f;
	m->v[base].point.x = fr(-.4f, .4f); m->v[base].point.y = fr(-.4f, .4f); m->v[base].point.z = fr(-.3f, .3f);
	for (k = 1; k < 3; k++)
	{
		real along = k == 1 ? length : length*at, across = k == 1 ? 0.f : wide;
		m->v[base+k].point.x = m->v[base].point.x + f.i*along + l.i*across; m->v[base+k].point.y = m->v[base].point.y + f.j*along + l.j*across; m->v[base+k].point.z = m->v[base].point.z + f.k*along + l.k*across;
	}
	m->nv += 3; m->p[plane].n = u; m->p[plane].d = u.i*m->v[base].point.x + u.j*m->v[base].point.y + u.k*m->v[base].point.z;
	for (side = 0; side < 2; side++)
	{
		int loop[3] = { base, base + 1 + side, base + 2 - side }, surface = m->ns++;
		m->s[surface].plane_designator = plane | (side ? INT_MIN : 0); m->s[surface].flags = 0; add_loop(m, surface, loop, 3);
	}
	lines[line_count & 7].start = m->v[base].point; lines[line_count & 7].along = f; lines[line_count & 7].up = u;
	return wide < 1.f/512.f;
}
/* the converter's ball and box (tools/n64/collision_ball.py) */
static void mesh_ball(struct mesh *m)
{
	real low[3] = { 1e9f, 1e9f, 1e9f }, high[3] = { -1e9f, -1e9f, -1e9f }, c[3], radius = 0.f; int i, k;
	for (i = 0; i < m->nv; i++) for (k = 0; k < 3; k++) { real v = (&m->v[i].point.x)[k]; if (v < low[k]) low[k] = v; if (v > high[k]) high[k] = v; }
	for (k = 0; k < 3; k++) c[k] = (low[k] + high[k])/2;
	for (i = 0; i < m->nv; i++) { real x = m->v[i].point.x - c[0], y = m->v[i].point.y - c[1], z = m->v[i].point.z - c[2]; radius = fmaxf(radius, sqrtf(x*x + y*y + z*z)); }
	*(real *)&m->bsp.bsp3d.nodes.definition = c[0]; *(real *)&m->bsp.bsp3d.planes.definition = c[1]; *(real *)&m->bsp.leaves.definition = c[2];
	*(real *)&m->bsp.bsp2d_references.definition = radius*(1.f + 1.f/64) + 1.f/64 + sqrtf(c[0]*c[0] + c[1]*c[1] + c[2]*c[2])/256;
	for (k = 0; k < 3; k++)
	{
		short *ends = (short *)(k == 0 ? &m->bsp.bsp2d.nodes.definition : k == 1 ? &m->bsp.surfaces.definition : &m->bsp.edges.definition);
		if (low[k] > -120 && high[k] < 120) ends[0] = floorf((low[k] - 1.f/64)*256), ends[1] = ceilf((high[k] + 1.f/64)*256);
	}
	if (!N64_BSP_BOX_Y(&m->bsp)[1] || !N64_BSP_BOX_Z(&m->bsp)[1]) *(short *)&m->bsp.bsp2d.nodes.definition = N64_BSP_BOX_X(&m->bsp)[1];
}
static void mesh_finish(struct mesh *m)
{
	memset(&m->bsp, 0, sizeof(m->bsp));
	m->bsp.vertices.address = m->v; m->bsp.vertices.count = m->nv; m->bsp.edges.address = m->e; m->bsp.edges.count = m->ne;
	m->bsp.surfaces.address = m->s; m->bsp.surfaces.count = m->ns; m->bsp.bsp3d.planes.address = m->p; m->bsp.bsp3d.planes.count = m->np;
}
static struct collision_feature_list list, shared;
int main(int argc, char **argv)
{
	identity_matrix.scale = 1.f; identity_matrix.forward.i = 1.f; identity_matrix.left.j = 1.f; identity_matrix.up.k = 1.f;
	long scene, scenes = 300, q, point_tests = 0, ray_tests = 0, fixes = 0, found = 0, moved = 0, capped = 0, blocked = 0, hits = 0, bad_points = 0, bad_rays = 0, bad_fix = 0, balls = 0;
	/* (grid: every length a multiple of 1/8, so that many places only touch) */
	grid = argc > 1;
	sheets = argc > 2;
	if (sheets) scenes = 1500;
	for (scene = 0; scene < scenes && bad_points + bad_rays + bad_fix < 20; scene++)
	{
		int i, n, many = rnd() % 6 == 0, aligned = grid || rnd() % 3 == 0;
		real_point3d origin; struct n64_pill_place *place;
		real far_ = rnd() % 4 == 0 ? 200.f : 5.f;
		origin.x = fr(-far_, far_); origin.y = fr(-far_, far_); origin.z = fr(-far_/4, far_/4);
		if (rnd() % 4 == 0) { origin.x = floorf(origin.x); origin.y = floorf(origin.y); origin.z = floorf(origin.z); }
		mesh_reset(&level);
		n = many ? 20 + rnd() % 28 : 1 + rnd() % 5;
		for (i = 0; i < n; i++)
		{
			real_point3d o = origin; real size = many ? 0.15f : 0.8f;
			o.x += fr(-1.2f, 1.2f); o.y += fr(-1.2f, 1.2f); o.z += fr(-1.f, 1.f);
			add_box(&level, o, fr(0.02f, size), fr(0.02f, size), fr(0.02f, size), aligned || rnd() % 4 == 0);
		}
		if (rnd() % 2) { real_point3d o = origin; o.z -= 0.6f; add_box(&level, o, fr(2, 60), fr(2, 60), 0.2f, 1); }
		mesh_finish(&level);
		thing_count = rnd() % MAX_OBJECTS; line_count = 0;
		for (i = 0; i < thing_count; i++)
		{
			struct thing *t = &things[i]; int k;
			t->body = rnd() % 4 == 0;
			t->base = origin; t->base.x += fr(-1, 1); t->base.y += fr(-1, 1); t->base.z += fr(-.6f, .6f); t->height = rnd() % 6 ? fr(0.05f, 0.6f) : 0.f; t->width = fr(0.1f, 0.3f);
			t->nodes = 1 + rnd() % 3;
			for (k = 0; k < t->nodes; k++)
			{
				int b, bn = rnd() % 5 == 0 ? 8 + rnd() % 30 : 1 + rnd() % 3, thin = 0; real_point3d zero = {0};
				mesh_reset(&t->mesh[k]);
				basis(&t->m[k].forward, &t->m[k].left, &t->m[k].up);
				if (grid) { real_matrix4x3 *mm = &t->m[k]; memset(mm, 0, sizeof(*mm)); mm->forward.i = mm->left.j = mm->up.k = 1.f; }
				t->m[k].scale = grid || rnd() % 6 ? 1.f : fr(0.5f, 2.f);
				if (rnd() % 4 == 0) stands = &t->m[k];
				for (b = 0; b < bn; b++) { real_point3d o = zero; o.x = fr(-.4f,.4f); o.y = fr(-.4f,.4f); o.z = fr(-.3f,.3f); add_box(&t->mesh[k], o, fr(0.02f, .5f), fr(0.02f, .5f), fr(0.02f, stands ? 4.f : .4f), grid || rnd() % 2); }
				stands = NULL;
				for (b = sheets ? 3 : rnd() % 4 == 0 ? 1 + rnd() % 3 : 0; b > 0; b--) thin |= add_thin(&t->mesh[k]), lines[line_count & 7].thing = i, lines[line_count++ & 7].node = k;
				mesh_finish(&t->mesh[k]);
				if (!thin && rnd() % 3) mesh_ball(&t->mesh[k]), balls++;
				t->m[k].position = origin; t->m[k].position.x += fr(-1, 1); t->m[k].position.y += fr(-1, 1); t->m[k].position.z += fr(-.6f, .6f);
			}
		}
		memset(&shared, scene & 1 ? 0xFF : 0x3F, sizeof(shared));
		place = n64_pill_place_new(&shared);
		for (q = 0; q < 6; q++)
		{
			real width = fr(0.08f, 0.35f), height = rnd() % 8 ? fr(0.02f, 0.6f) : 0.f, distance = rnd() % 8 ? width*2.f : 0.f;
			real_point3d old_position = origin, a = origin, b = origin; int r0, r1, k;
			old_position.x += fr(-.8f, .8f); old_position.y += fr(-.8f, .8f); old_position.z += fr(-.8f, .8f);
			floor_z = origin.z - fr(0.3f, 3.f);
			/* the whole search */
			a = old_position; b = old_position;
			r0 = collision_fix_pill_with(0, &old_position, distance, height, width, NONE, &a, &list);
			r1 = n64_fix_pill_at(place, 0, &old_position, distance, height, width, NONE, &b);
			fixes++; found += r0; moved += r0 && memcmp(&a, &old_position, sizeof(a));
			if (r0 != r1 || memcmp(&a, &b, sizeof(a)))
			{
				if (bad_fix++ < 8) printf("fix differs: scene %ld q %ld: %d (%.9g %.9g %.9g) / %d (%.9g %.9g %.9g)\n", scene, q, r0, a.x, a.y, a.z, r1, b.x, b.y, b.z);
			}
			/* points and rays, many, against the list */
			{
				real_point3d center; struct collision_plane c;
				real radius = height * 0.5f + distance + width;
				set_real_point3d(&center, old_position.x, old_position.y, height * 0.5f + old_position.z);
				collision_get_features_in_sphere(0, &center, radius, height, width, NONE, &list);
				capped += list.count[0] == 256 || list.count[1] == 256 || list.count[2] == 256;
				for (k = 0; k < 12; k++)
				{
					struct n64_place_point points[8]; int count = 1 + rnd() % 8, j, left, asked = 1;
					real_point3d all[8];
					place->flags = 0; place->distance = distance; place->height = height; place->width = width; place->ignore_object_index = NONE;
					place->center = center; place->radius = radius + 0.0625f;
					n64_place_begin(place); n64_pill_place = place;
					collision_get_features_in_sphere(0, &center, radius, height, width, NONE, place->features);
					n64_pill_place = NULL;
					for (j = 0; j < count; j++)
					{
						real_vector3d v = way(); real len = rnd() % 2 ? distance : fr(0, distance); int m;
						if (grid || rnd() % 2) { static const real tab[17][3] = {{-1,0,0},{1,0,0},{0,-1,0},{0,1,0},{-0.70710677f,-0.70710677f,0},{0.70710677f,0.70710677f,0},{0.70710677f,-0.70710677f,0},{-0.70710677f,0.70710677f,0},{0,0,1},{-0.70710677f,0,0.70710677f},{0.70710677f,0,0.70710677f},{0,-0.70710677f,0.70710677f},{0,0.70710677f,0.70710677f},{-0.57735026f,-0.57735026f,0.57735026f},{0.57735026f,0.57735026f,0.57735026f},{0.57735026f,-0.57735026f,0.57735026f},{-0.57735026f,0.57735026f,0.57735026f}};
							int pick = rnd() % 17; v.i = tab[pick][0]; v.j = tab[pick][1]; v.k = tab[pick][2]; len = distance; }
						all[j].x = v.i*len + old_position.x; all[j].y = v.j*len + old_position.y; all[j].z = v.k*len + old_position.z;
						for (m = 0; line_count && m < 20; m++)
						{
							int line = rnd() % (line_count < 8 ? line_count : 8); struct thing *t = &things[lines[line].thing]; real_point3d p = lines[line].start; real_vector3d f = lines[line].along, u = lines[line].up;
							real far = fr0(-1.f, 1.f), over = fr0(-width, width); real x, y, z;
							if (t->body) break;
							p.x += f.i*far + u.i*over; p.y += f.j*far + u.j*over; p.z += f.k*far + u.k*over; matrix4x3_transform_point(&t->m[lines[line].node], &p, &p);
							x = p.x - old_position.x; y = p.y - old_position.y; z = p.z - old_position.z;
							if (x*x + y*y + z*z < distance*distance) { all[j] = p; break; }
						}
						points[j].point = all[j]; points[j].index = j;
					}
					left = n64_place_ask(place, points, count, &asked);
					for (j = 0; j < count; j++)
					{
						int freeold = !collision_features_test_point(&list, &all[j], &c), freenew = 0, m;
						for (m = 0; m < left; m++) if (points[m].index == j) freenew = 1;
						point_tests++; blocked += !freeold;
						if (freeold != freenew && bad_points++ < 8) printf("point differs: scene %ld q %ld: list %d pieces %d, width %g height %g\n", scene, q, freeold, freenew, width, height);
					}
					/* a ray, down or back */
					{
						struct n64_place_ray ray; real_vector3d v; int hit;
						ray.down = rnd() % 2; ray.point = all[0];
						if (ray.down) { ray.vector.i = global_down3d->i * distance; ray.vector.j = global_down3d->j * distance; ray.vector.k = global_down3d->k * distance; }
						else { ray.vector.i = old_position.x - all[0].x; ray.vector.j = old_position.y - all[0].y; ray.vector.k = old_position.z - all[0].z; }
						v = ray.vector;
						hit = collision_features_test_vector(&list, &ray.point, &v, &c);
						n64_place_cast(place, &ray);
						ray_tests++; hits += hit;
						if ((hit != (ray.feature_type != NONE) || (hit && (memcmp(&c.t, &ray.t, 4) || memcmp(&c.plane.n.k, &ray.normal_k, 4)))) && bad_rays++ < 8)
							printf("ray differs: scene %ld q %ld down %d: list %d t %.9g k %.9g, pieces %d t %.9g k %.9g\n", scene, q, ray.down, hit, c.t, c.plane.n.k, ray.feature_type, ray.t, ray.normal_k);
					}
				}
			}
		}
	}
	printf("balls %ld; fix %ld (found %ld, moved %ld) bad %ld; points %ld (blocked %ld) bad %ld; rays %ld (hit %ld) bad %ld; full lists %ld\n", balls, fixes, found, moved, bad_fix, point_tests, blocked, bad_points, ray_tests, hits, bad_rays, capped);
	return bad_fix || bad_points || bad_rays || found < fixes/2 || moved < fixes/4 || blocked < point_tests/4 || hits < ray_tests/4 || capped < fixes/20 || (!sheets && balls < scenes/2);
}
"""

TREE = r"""
enum { NODES = 400 };
static struct bsp3d_node nodes[NODES]; static real_plane3d planes[NODES]; static struct collision_bsp level; static struct collision_bsp *global_collision_bsp = &level;
static int node_total, leaf_total;
"""

WALKS = r"""
static int make(int depth)
{
	int at = node_total++, side; real_vector3d n = way(); real scale = fr(0.99999f, 1.00001f);

	planes[at].n.i = n.i*scale; planes[at].n.j = n.j*scale; planes[at].n.k = n.k*scale; planes[at].d = fr(-3, 3);
	nodes[at].plane_designator = at;
	for (side = 0; side < 2; side++)
	{
		int child = depth < 24 && node_total < NODES - 40 && rnd() % 16 > 2 ? make(depth + 1) : rnd() % 3 ? (int)(INT_MIN | leaf_total++) : NONE;
		nodes[at].children[side] = BSP_CHILD_FROM_INDEX(child);
	}
	return at;
}
int main(void)
{
	long tree, ball, k, asked = 0, copies = 0, full = 0, outside = 0, saved = 0;
	static struct n64_near_bsp copy;

	for (tree = 0; tree < 1500; tree++)
	{
		node_total = leaf_total = 0; make(0);
		level.bsp3d.nodes.address = nodes; level.bsp3d.nodes.count = node_total; level.bsp3d.planes.address = planes; level.bsp3d.planes.count = node_total;
		for (ball = 0; ball < 8; ball++)
		{
			real_point3d center = { { fr(-3, 3), fr(-3, 3), fr(-3, 3) } }; real radius = fr(0.05f, rnd() % 4 ? 0.8f : 4.f);

			memset(&copy, rnd() & 1 ? 0xFF : 0x3F, sizeof(copy));
			n64_near_bsp_begin(&copy, &center, radius);
			full += copy.full;
			if (n64_near_bsp) copies++, saved += node_total - copy.node_count;
			for (k = 0; k < 40; k++)
			{
				real_vector3d v = way(); real way_ = radius * fr(0, 1.3f), r = rnd() % 2 ? 0.f : fr(0, 0.3f) * radius;
				real_point3d point = { { center.x + v.i*way_, center.y + v.j*way_, center.z + v.k*way_ } };
				struct collision_bsp const *bsp = n64_near_bsp_for_sphere(&point, r);

				if (bsp == &level) { outside++; continue; }
				asked++;
				if (bsp != &copy.bsp || bsp3d_test_point(&bsp->bsp3d, 0, &point) != bsp3d_test_point(&level.bsp3d, 0, &point))
					return printf("tree %ld, ball %ld: another leaf\n", tree, ball), 1;
			}
			n64_near_bsp_end();
			if (n64_near_bsp_for_sphere(&center, 0.f) != &level) return printf("the copy is used after its end\n"), 1;
		}
	}
	printf("%ld points asked, %ld copies, %ld too large, %ld points beyond, %ld nodes left out\n", asked, copies, full, outside, saved);
	return asked < 50000 || copies < 3000 || !full || !outside || saved < copies * 40;
}
"""


def functions(text, *heads):
    return '\n'.join(cut(text, head, '\n}\n', True) for head in heads)


def place_program(change):
    math, matrices = text_of('math/real_math.h'), text_of('math/matrix_math.c')
    definitions, header = text_of('physics/collision_bsp_definitions.h'), text_of('physics/collision_features.h')
    features, collisions = text_of('physics/collision_features.c'), text_of('physics/collisions.c')
    small = '\n'.join(re.search(rf'^__inline \w+ \*?{name}\([^;{{]*\{{.*?^\}}\n', math, re.M | re.S)[0].replace('__inline', 'static', 1)
                      for name in 'cross_product3d triple_product3d negate_vector3d plane3d_negate'.split())
    matrix = functions(matrices, 'void matrix4x3_inverse(\n', 'real_point3d *matrix4x3_transform_point(\n', 'real_vector3d *matrix4x3_transform_vector(\n',
                       'real_vector3d *matrix4x3_transform_normal(', 'real_plane3d *matrix4x3_transform_plane(\n')
    structures = '\n'.join((
        'enum { MAXIMUM_VERTICES_PER_COLLISION_SURFACE = 8, NUMBER_OF_VERTICES_PER_QUADRILATERAL = 4 };', cut(definitions, 'struct collision_surface\n', '};', True),
        cut(definitions, 'struct collision_edge\n{\n\tshort', '};', True), cut(definitions, 'struct collision_vertex\n', '};', True),
        'struct bsp3d { struct tag_block nodes; struct tag_block planes; }; struct bsp2d { struct tag_block nodes; };', cut(definitions, 'struct collision_bsp\n', '};', True), cut(definitions, '#define N64_BSP_BALL(', '};', True), cut(definitions, '#define N64_BSP_BOX(', '};', True),
        functions(text_of('physics/collision_models.c'), '__attribute__((hot, optimize("O2"))) boolean n64_bsp_box_out_of_sphere(\n'),
        cut(text_of('physics/collision_bsp.h'), 'struct collision_bsp_test_sphere_result\n', '};', True), cut(header, 'enum\n{\n\tMAXIMUM_COLLISION_FEATURES_PER_TEST', 'typedef char'),
        cut(header, 'struct n64_feature_reach\n', '};', True), 'struct n64_feature_reach n64_feature_reach;', cut(header, '/* a place collision_fix_pill is asked about', '#endif'),
        '#if 1', cut(header, 'boolean n64_vertex_out_of_reach(', 'void render_debug_collision_sphere(')))
    polygon = '\n'.join((cut(text_of('physics/bsp3d.h'), '__inline real_plane3d *bsp3d_get_plane_from_designator(', '\n}\n', True).replace('__inline', 'static', 1),
                         functions(text_of('physics/collision_bsp.c'), 'short collision_surface_polygon(\n')))
    tests = cut(features, '#ifdef HALO_N64\n/* Which features a pill', 'void render_debug_collision_features(') + cut(features, 'boolean collision_sphere_test_point(\n', 'void render_debug_collision_sphere(')
    nudge = functions(collisions, 'static void collision_fix_pill_nudge_collision(\n\tunsigned long flags,\n\treal_point3d const *point,\n\treal_vector3d const *vector,\n'
                      '\tlong ignore_object_index,\n\tstruct collision_plane *collision)\n{')
    old = functions(collisions, 'static boolean collision_fix_pill_with(\n')
    new = cut(collisions, "/* The place's data in a feature list, of which", '/* (a call that finds the shared list in use')
    return '\n'.join((steps.PRELUDE, MORE, small_math(), *map(whole_words, (small, matrix, change(structures), polygon)), WORLD, '#define HALO_N64', whole_words(change(tests)),
                      GATHER, *map(whole_words, (nudge, old, change(new))), SEARCH))


def tree_program(change):
    code = text_of('physics/collision_bsp.c')
    definitions = text_of('physics/collision_bsp_definitions.h')
    structures = '\n'.join((
        '#define HALO_N64', cut(text_of('physics/bsp3d.h'), '/* ---------- macros */', '/* ---------- prototypes'), 'struct bsp2d { struct tag_block nodes; };',
        cut(definitions, 'struct collision_bsp\n', '};', True), cut(definitions, 'enum\n{\n\tMAXIMUM_N64_NEAR_BSP_NODES', '};', True), cut(definitions, 'struct n64_near_bsp\n', '};', True)))
    return '\n'.join((steps.PRELUDE, MORE, small_math(), whole_words(structures), TREE, whole_words(functions(text_of('physics/bsp3d.c'), 'long bsp3d_test_point(\n')),
                      whole_words(change(cut(code, 'static struct n64_near_bsp *n64_near_bsp;', 'struct collision_bsp const *n64_near_bsp_for_vector('))), steps.RANDOM, WALKS))


@unittest.skipUnless(CC, 'no C compiler on this machine')
class FreePlaceTests(unittest.TestCase):
    def run_c(self, program, ways=((),), *faults):
        """(faults: a text of the new code, and what stands there instead)"""
        found = [0] * len(faults)

        def change(text):
            for n, fault in enumerate(faults):
                found[n] += fault[0] in text
                text = text.replace(*fault)
            return text
        code = program(change)
        self.assertEqual(found, [1] * len(faults), faults)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'place'
            # (the N64's CPU has no fused multiply-add)
            made = subprocess.run([CC, '-std=gnu11', '-O2', '-w', '-fno-strict-aliasing', '-ffp-contract=off', '-x', 'c', '-', '-o', str(path), '-lm'], input=code, text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:3000])
            runs = [subprocess.run([str(path), *way], text=True, capture_output=True, timeout=300) for way in ways]
        return [run.stdout + run.stderr for run in runs if run.returncode]

    def test_the_same_place(self):
        """the whole search, single points and rays: found, blocked and hit as by the list of features"""
        self.assertEqual(self.run_c(place_program, ((), ('grid',), ('grid', 'sheets'))), [])

    def test_more_objects_than_there_is_room_for(self):
        """then the list is taken: the search that asks fewer of them finds another place"""
        few = 'MAXIMUM_N64_PLACE_BSPS = 240,', 'MAXIMUM_N64_PLACE_BSPS = 4,'
        whole = [text for text in self.run_c(place_program, ((), ('grid',)), few) if 'fix differs' in text]
        self.assertEqual(whole, [])
        self.assertTrue([text for text in self.run_c(place_program, ((), ('grid',)), few, ('if (place->full)', 'if (FALSE)')) if 'fix differs' in text], 'not found')

    def test_a_fault_in_the_search_is_found(self):
        for fault in (('sieve->width = place->width * scale + sieve->under;', 'sieve->width = place->width * scale * 0.95f;'),
                      ('	real reach = radius + ball_radius;', '	real reach = radius + ball_radius * 0.8f;'),
                      ('	return squared > radius*radius;', '	return squared > radius*radius*0.25f;'),
                      ('ball_radius != 0.0f &&\n\t\t(x', '(x'),
                      (' + N64_PLACE_TURN * (i * i + j * j + k * k + way_squared)', ''),
                      ('limit * limit + 0.00001f * length_squared', 'limit * limit * 0.0f'),
                      ('real way = ray->down ? t : t * 0.5f;', 'real way = t * 0.5f;'),
                      ('place->rooms[type] = MAXIMUM_COLLISION_FEATURES_PER_TEST;', 'place->rooms[type] = 2 * MAXIMUM_COLLISION_FEATURES_PER_TEST;'),
                      ('taken = MIN(prisms, 2);', 'taken = MIN(prisms, 1);'),
                      ('*test_point_asked = TRUE;', '*test_point_asked = TRUE; break;'),
                      ('(ray.feature_type == NONE || !(ray.normal_k > 0.76604444f))', '(ray.feature_type == NONE)')):
            with self.subTest(fault[0]):
                ways = (('grid', 'sheets'),) if 'N64_PLACE_TURN' in fault[0] else ((), ('grid',))
                self.assertTrue(self.run_c(place_program, ways, fault), 'not found')

    def test_the_level_near_a_body(self):
        self.assertEqual(self.run_c(tree_program), [])

    def test_a_fault_in_the_copy_is_found(self):
        for fault in (('.children[child] = BSP_CHILD_FROM_INDEX(child_index);', '.children[child] = child_index;'),
                      ('real reach = MAX(length_squared, 1.0f)*near_bsp->radius + near_bsp->slop;', 'real reach = near_bsp->radius*0.9f;'),
                      ('if (room >= 0.0f && distance_squared3d(center, &n64_near_bsp->center) <= room*room)', 'if (TRUE)'),
                      ('n64_near_bsp = NULL;\n', ';\n')):
            with self.subTest(fault[0]):
                self.assertTrue(self.run_c(tree_program, ((),), fault), 'not found')


if __name__ == '__main__':
    unittest.main()
