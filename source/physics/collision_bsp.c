/*
COLLISION_BSP.C

symbols in this file:
00136C00 0060:
	_collision_surface_edge_count (0000)
00136C60 00e0:
	_collision_surface_polygon (0000)
00136D40 0030:
	_add_feature (0000)
00136D70 0050:
	_render_debug_collision_vertex (0000)
00136DC0 0080:
	_render_debug_collision_edge (0000)
00136E40 0070:
	_render_debug_collision_surface (0000)
00136EB0 0040:
	_render_debug_collision_bsp (0000)
00136EF0 0070:
	_collision_edge_length (0000)
00136F60 00e0:
	_collision_surface_perimeter (0000)
00137040 01a0:
	_collision_surface_area (0000)
001371E0 0050:
	_collision_surface_project_point2d (0000)
00137230 0100:
	_collision_surface_test_point2d (0000)
00137330 0230:
	_collision_surface_find_closest_point2d (0000)
00137560 01c0:
	_collision_surface_test_line2d (0000)
00137720 0370:
	_collision_surface_test_sphere (0000)
00137A90 0130:
	_code_00137a90 (0000)
00137BC0 00d0:
	_code_00137bc0 (0000)
00137C90 02a0:
	_code_00137c90 (0000)
00137F30 00a0:
	_bsp2d_test_sphere_recursive (0000)
00137FD0 0190:
	_code_00137fd0 (0000)
00138160 0210:
	_code_00138160 (0000)
00138370 0070:
	_collision_bsp_test_pill_new (0000)
001383E0 0320:
	_bsp3d_test_sphere_recursive (0000)
00138700 0320:
	_code_00138700 (0000)
00138A20 01e0:
	_code_00138a20 (0000)
00138C00 00d0:
	_collision_bsp_test_sphere (0000)
00138CD0 00f0:
	_collision_bsp_test_vector (0000)
00138DC0 0110:
	_code_00138dc0 (0000)
00138ED0 05e0:
	_code_00138ed0 (0000)
001394B0 0080:
	_collision_bsp_test_pill (0000)
0028AFF8 0033:
	??_C@_0DD@MEMDNOLF@point_count?$DMMAXIMUM_VERTICES_PER@ (0000)
0028B02C 0027:
	??_C@_0CH@BOKFNJDK@c?3?2halo?2SOURCE?2physics?2collision@ (0000)
0028B054 003e:
	??_C@_0DO@KILIPDDJ@data?9?$DOstack_depth?$DO?$DN0?5?$CG?$CG?5data?9?$DOst@ (0000)
0028B094 0004:
	__real@39000000 (0000)
00456EB0 0010:
	_collision_bsp_usage_times (0000)
*/

/* ---------- headers */

#include "cseries/cseries.h"
#include "collision_bsp.h"
#include "collision_bsp_definitions.h"
#include "collision_usage.h"
#include "collisions.h"
#include "render/render_debug.h"
#include "scenario/scenario.h"
#include "tag_files/tag_groups.h"

/* ---------- constants */

enum
{
	MAXIMUM_BSP3D_DEPTH = 128,
};

enum collision_surface_flags
{
	_collision_surface_two_sided_bit,
	_collision_surface_invisible_bit,
	_collision_surface_climbable_bit,
	_collision_surface_breakable_bit,
};

enum collision_leaf_flags
{
	_collision_leaf_contains_two_sided_bit,
};

enum contents
{
	_contents_unknown,
	_contents_empty,
	_contents_semi_empty,
	_contents_solid,
};

/* ---------- macros */

#define BSP3D_TEST_PILL_EPSILON (1.f/4096.f)
#define BSP2D_TEST_PILL_EPSILON (1.f/8192.f)

#ifdef HALO_N64
/* The walks down the BSPs work out a plane's distance at every node they
pass, and real_math.h's plane3d_distance_to_point, plane2d_distance_to_point
and dot_product3d are calls on the N64 (two for a 3D plane's distance): these
are the same operations in the same order, in place. */
#define COLLISION_BSP_PLANE3D_DISTANCE(plane, point) \
	((point)->x*(plane)->n.i + (point)->y*(plane)->n.j + (point)->z*(plane)->n.k - (plane)->d)
#define COLLISION_BSP_PLANE2D_DISTANCE(plane, point) \
	(((plane)->n.i*(point)->x + (plane)->n.j*(point)->y) - (plane)->d)
#define COLLISION_BSP_DOT_PRODUCT3D(a, b) \
	((a)->i*(b)->i + (a)->j*(b)->j + (a)->k*(b)->k)
#else
#define COLLISION_BSP_PLANE3D_DISTANCE(plane, point) plane3d_distance_to_point(plane, point)
#define COLLISION_BSP_PLANE2D_DISTANCE(plane, point) plane2d_distance_to_point(plane, point)
#define COLLISION_BSP_DOT_PRODUCT3D(a, b) dot_product3d(a, b)
#endif

/* ---------- structures */

struct collision_bsp_test_pill_new_context
{
	struct collision_bsp const *bsp;
	short breakable_surface_count;
	short pad;
	byte const *breakable_surface_flags;
	real_point3d const *point;
	real_vector3d const *vector;
	real radius;
	real *t;
	real_vector3d *normal;
	long last_leaf_index;
	byte last_contents;
	byte pad2[3];
	long last_plane_designator;
};

typedef char collision_bsp_test_pill_new_context_size_assert[
	sizeof(struct collision_bsp_test_pill_new_context) == 0x2C ? 1 : -1];

struct collision_bsp_test_pill_context
{
	struct collision_bsp const *bsp;
	real_point3d const *point;
	real_vector3d const *vector;
	real radius;
	struct collision_bsp_test_pill_result *result;
	long stack_depth;
	long plane_stack[MAXIMUM_BSP3D_DEPTH];
	short projection_axis;
	boolean projection_sign;
	byte pad;
	real_point2d point2d;
	real_vector2d vector2d;
};

typedef char collision_bsp_test_pill_context_size_assert[
	sizeof(struct collision_bsp_test_pill_context) == 0x22C ? 1 : -1];

#ifdef HALO_N64
/* The surfaces that a sphere test met and does not touch. The walk meets a
surface from each leaf along it and from each leaf that a plane near it has
cut off. Through 2D references of the surface's own plane the answer is the same
each time. Nearly all are; but one plane can stand for surfaces that are only
almost in it, or be named from its other side (482 and 125 times in a30). Seen
from there the center can be above a surface that it isn't above in its own. */
enum
{
	MAXIMUM_N64_MISSED_SURFACES = 128,
};

struct n64_missed_surfaces
{
	long count;
	long indices[MAXIMUM_N64_MISSED_SURFACES];
};
#endif

struct collision_bsp_test_sphere_context
{
	struct collision_bsp const *bsp;
	short breakable_surface_count;
	short pad;
	byte const *breakable_surface_flags;
	real_point3d const *center;
	real radius;
	struct collision_bsp_test_sphere_result *result;
	long stack_depth;
	long plane_stack[MAXIMUM_BSP3D_DEPTH];
	short projection_axis;
	boolean projection_sign;
	byte pad2;
	real_point2d center2d;
#ifdef HALO_N64
	/* the plane that the walk's reference has, and its side */
	long reference_plane;
#endif
};

#ifndef HALO_N64
typedef char collision_bsp_test_sphere_context_size_assert[
	sizeof(struct collision_bsp_test_sphere_context) == 0x228 ? 1 : -1];
#endif
typedef char collision_bsp_test_sphere_context_plane_stack_offset_assert[
	offsetof(struct collision_bsp_test_sphere_context, plane_stack) == 0x1C ? 1 : -1];
typedef char collision_bsp_test_sphere_context_projection_axis_offset_assert[
	offsetof(struct collision_bsp_test_sphere_context, projection_axis) == 0x21C ? 1 : -1];
typedef char collision_bsp_test_sphere_context_center2d_offset_assert[
	offsetof(struct collision_bsp_test_sphere_context, center2d) == 0x220 ? 1 : -1];

#ifdef HALO_N64
/* (4 bytes each: bsp3d.h) */
struct collision_leaf
{
	byte flags;
	byte bsp2d_reference_count;
	unsigned short first_bsp2d_reference_index;
};

struct bsp2d_reference
{
	bsp_flagged_index plane_designator;
	bsp_flagged_index root_index;
};

typedef char collision_leaf_size_assert[
	sizeof(struct collision_leaf) == 0x04 ? 1 : -1];
typedef char bsp2d_reference_size_assert[
	sizeof(struct bsp2d_reference) == 0x04 ? 1 : -1];
#else
struct collision_leaf
{
	word flags;
	short bsp2d_reference_count;
	long first_bsp2d_reference_index;
};

struct bsp2d_reference
{
	long plane_designator;
	long root_index;
};

typedef char collision_leaf_size_assert[
	sizeof(struct collision_leaf) == 0x08 ? 1 : -1];
typedef char bsp2d_reference_size_assert[
	sizeof(struct bsp2d_reference) == 0x08 ? 1 : -1];
#endif

struct collision_bsp_test_vector_context
{
	unsigned long flags;
	struct collision_bsp const *bsp;
	short breakable_surface_count;
	short pad;
	byte const *breakable_surface_flags;
	real_point3d const *point;
	real_vector3d const *vector;
	struct collision_bsp_test_vector_result *result;
	long last_leaf_index;
	byte last_contents;
	byte pad2[3];
	long last_plane_index;
};

typedef char collision_bsp_test_vector_context_size_assert[
	sizeof(struct collision_bsp_test_vector_context) == 0x28 ? 1 : -1];

struct collision_bsp_usage_times
{
	LARGE_INTEGER vector;
	LARGE_INTEGER sphere;
};

/* ---------- prototypes */

static boolean collision_surface_test_point(
	struct collision_bsp const *bsp,
	short breakable_surface_count,
	byte const *breakable_surface_flags,
	long surface_index,
	short projection,
	boolean sign,
	real_point2d const *point);
static boolean collision_bsp_test_pill_new_recursive(
	struct collision_bsp_test_pill_new_context *data,
	long node_index,
	real t0,
	real t1);
static long collision_leaf_test_vector(
	struct collision_bsp const *bsp,
	short breakable_surface_count,
	byte const *breakable_surface_flags,
	real_point3d const *point,
	real_vector3d const *vector,
	long leaf_index,
	long plane_index,
	real t,
	boolean test_surface);
static boolean collision_bsp_test_vector_recursive(
	struct collision_bsp_test_vector_context *data,
	long node_index,
	real t0,
	real t1);
static boolean sphere_test_vector(
	real_point3d const *center,
	real radius,
	real_point3d const *point,
	real_vector3d const *vector,
	real *t);
static boolean pill_test_vector(
	real_point3d const *base,
	real_vector3d const *edge,
	real radius,
	real_point3d const *point,
	real_vector3d const *vector,
	real *t,
	real *edge_t);
static boolean collision_surface_test_pill(
	struct collision_bsp_test_pill_context *data,
	long surface_index);
static boolean bsp2d_test_pill_recursive(
	struct collision_bsp_test_pill_context *data,
	long child_index);
static boolean bsp3d_test_pill_recursive(
	struct collision_bsp_test_pill_context *data,
	long node_index);
#ifdef HALO_N64
/* the vertices, edges and surfaces of a small BSP a sphere test has listed
(n64_feature_hash_begin) */
enum
{
	_n64_piece_vertex = 0,
	_n64_piece_edge,
	_n64_piece_surface,
	NUMBER_OF_N64_PIECE_TYPES,
	MAXIMUM_N64_MARKED_PIECES = 1024, /* of each type */
};

typedef long n64_piece_marks_t[BIT_VECTOR_SIZE_IN_LONGS(MAXIMUM_N64_MARKED_PIECES)];

static void n64_feature_hash_begin(
	struct collision_bsp const *bsp,
	n64_piece_marks_t *marks,
	struct n64_missed_surfaces *missed);
static void n64_surface_test_sphere(
	struct collision_bsp_test_sphere_context *data,
	long surface_index,
	long plane_designator);
#else
static void add_feature(
	long *count,
	long *indices,
	long index);
static void collision_surface_test_sphere(
	struct collision_bsp_test_sphere_context *data,
	long surface_index);
#endif
static void bsp2d_test_sphere_recursive(
	struct collision_bsp_test_sphere_context *data,
	long child_index);
static void bsp3d_test_sphere_recursive(
	struct collision_bsp_test_sphere_context *data,
	long node_index);
void render_debug_collision_edge(
	struct collision_bsp *bsp,
	long edge_index,
	real_matrix4x3 const *matrix,
	real_argb_color const *color);

/* ---------- globals */

static struct collision_bsp_usage_times collision_bsp_usage_times = { 0 };
#ifdef HALO_N64
void (*n64_sphere_test_more_leaves)(long leaf_index);
#endif

/* ---------- public code */

short collision_surface_edge_count(
	struct collision_bsp const *bsp,
	long surface_index)
{
	short edge_count = 0;
	struct collision_surface const *surface;
	long first_edge_index;
	long edge_index;

	surface = TAG_BLOCK_GET_ELEMENT(
		&bsp->surfaces,
		surface_index,
		struct collision_surface);
	first_edge_index = surface->first_edge_index;
	edge_index = first_edge_index;

	do
	{
		struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(
			&bsp->edges,
			edge_index,
			struct collision_edge);
		boolean const reverse = edge->surface_indices[1] == surface_index;

		edge_count++;
		edge_index = edge->edge_indices[reverse];
	}
	while (edge_index != first_edge_index);

	return edge_count;
}

short collision_surface_polygon(
	struct collision_bsp const *bsp,
	long surface_index,
	real_point3d *points)
{
	short point_count = 0;
	struct collision_surface const *surface;
	long first_edge_index;
	long edge_index;

	surface = TAG_BLOCK_GET_ELEMENT(
		&bsp->surfaces,
		surface_index,
		struct collision_surface);
	first_edge_index = surface->first_edge_index;
	edge_index = first_edge_index;

	do
	{
		struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(
			&bsp->edges,
			edge_index,
			struct collision_edge);
		boolean const reverse = edge->surface_indices[1] == surface_index;
		struct collision_vertex const *vertex = TAG_BLOCK_GET_ELEMENT(
			&bsp->vertices,
			edge->vertex_indices[reverse],
			struct collision_vertex);

		match_assert(
			"c:\\halo\\SOURCE\\physics\\collision_bsp.c",
			0xe1,
			point_count<MAXIMUM_VERTICES_PER_COLLISION_SURFACE);

		points[point_count++] = vertex->point;
		edge_index = edge->edge_indices[reverse];
	}
	while (edge_index != first_edge_index);

	return point_count;
}

void render_debug_collision_vertex(
	struct collision_bsp *bsp,
	long vertex_index,
	real_matrix4x3 const *matrix,
	real scale,
	real_argb_color const *color)
{
	struct collision_vertex const *vertex;
	real_point3d const *point;
	real_point3d transformed_point;

	vertex = TAG_BLOCK_GET_ELEMENT(
		&bsp->vertices,
		vertex_index,
		struct collision_vertex);
	point = &vertex->point;

	if (matrix)
	{
		point = matrix4x3_transform_point(
			matrix,
			point,
			&transformed_point);
	}

	render_debug_point(TRUE, point, scale, color);

	return;
}

void render_debug_collision_edge(
	struct collision_bsp *bsp,
	long edge_index,
	real_matrix4x3 const *matrix,
	real_argb_color const *color)
{
	struct collision_edge const *edge;
	struct collision_vertex const *vertex0;
	struct collision_vertex const *vertex1;
	real_point3d const *point0;
	real_point3d const *point1;
	real_point3d transformed_point0;
	real_point3d transformed_point1;

	edge = TAG_BLOCK_GET_ELEMENT(
		&bsp->edges,
		edge_index,
		struct collision_edge);
	vertex0 = TAG_BLOCK_GET_ELEMENT(
		&bsp->vertices,
		edge->vertex_indices[0],
		struct collision_vertex);
	vertex1 = TAG_BLOCK_GET_ELEMENT(
		&bsp->vertices,
		edge->vertex_indices[1],
		struct collision_vertex);
	point0 = &vertex0->point;
	point1 = &vertex1->point;

	if (matrix)
	{
		point0 = matrix4x3_transform_point(
			matrix,
			point0,
			&transformed_point0);
		point1 = matrix4x3_transform_point(
			matrix,
			point1,
			&transformed_point1);
	}

	render_debug_line(TRUE, point0, point1, color);

	return;
}

void render_debug_collision_surface(
	struct collision_bsp *bsp,
	long surface_index,
	real_matrix4x3 const *matrix,
	real_argb_color const *color)
{
	struct collision_surface const *surface;
	long first_edge_index;
	long edge_index;

	surface = TAG_BLOCK_GET_ELEMENT(
		&bsp->surfaces,
		surface_index,
		struct collision_surface);
	first_edge_index = surface->first_edge_index;
	edge_index = first_edge_index;

	do
	{
		struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(
			&bsp->edges,
			edge_index,
			struct collision_edge);
		boolean const reverse = edge->surface_indices[1] == surface_index;

		render_debug_collision_edge(
			bsp,
			edge_index,
			matrix,
			color);
		edge_index = edge->edge_indices[reverse];
	}
	while (edge_index != first_edge_index);

	return;
}

void render_debug_collision_bsp(
	struct collision_bsp *bsp,
	real_matrix4x3 const *matrix)
{
	long edge_index;

	for (edge_index = 0; edge_index < bsp->edges.count; edge_index++)
	{
		render_debug_collision_edge(
			bsp,
			edge_index,
			matrix,
			global_real_argb_green);
	}

	return;
}

real collision_edge_length(
	struct collision_bsp const *bsp,
	long edge_index)
{
	struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(
		&bsp->edges,
		edge_index,
		struct collision_edge);
	struct collision_vertex const *vertex0 = TAG_BLOCK_GET_ELEMENT(
		&bsp->vertices,
		edge->vertex_indices[0],
		struct collision_vertex);
	struct collision_vertex const *vertex1 = TAG_BLOCK_GET_ELEMENT(
		&bsp->vertices,
		edge->vertex_indices[1],
		struct collision_vertex);

	return distance3d(&vertex0->point, &vertex1->point);
}

real collision_surface_perimeter(
	struct collision_bsp const *bsp,
	long surface_index)
{
	real perimeter = 0.f;
	struct collision_surface const *surface = TAG_BLOCK_GET_ELEMENT(
		&bsp->surfaces,
		surface_index,
		struct collision_surface);
	long const first_edge_index = surface->first_edge_index;
	long edge_index = first_edge_index;

	do
	{
		struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(
			&bsp->edges,
			edge_index,
			struct collision_edge);
		boolean const reverse = edge->surface_indices[1] == surface_index;
		struct collision_vertex const *vertex0 = TAG_BLOCK_GET_ELEMENT(
			&bsp->vertices,
			edge->vertex_indices[reverse],
			struct collision_vertex);
		struct collision_vertex const *vertex1 = TAG_BLOCK_GET_ELEMENT(
			&bsp->vertices,
			edge->vertex_indices[!reverse],
			struct collision_vertex);

		perimeter += distance3d(&vertex0->point, &vertex1->point);
		edge_index = edge->edge_indices[reverse];
	}
	while (edge_index != first_edge_index);

	return perimeter;
}

real collision_surface_area(
	struct collision_bsp const *bsp,
	long surface_index)
{
	real_plane3d plane;
	real_vector3d p_vector;
	real_vector3d q_vector;
	real_vector3d cross;
	struct collision_vertex const *anchor;
	struct collision_vertex const *p;
	struct collision_vertex const *q;
	struct collision_surface const *surface;
	struct collision_edge const *edge;
	boolean reverse;
	boolean owner;
	real area = 0.f;

	surface = TAG_BLOCK_GET_ELEMENT(
		&bsp->surfaces,
		surface_index,
		struct collision_surface);
	edge = TAG_BLOCK_GET_ELEMENT(
		&bsp->edges,
		surface->first_edge_index,
		struct collision_edge);
	reverse = edge->surface_indices[1] == surface_index;
	anchor = TAG_BLOCK_GET_ELEMENT(
		&bsp->vertices,
		edge->vertex_indices[reverse],
		struct collision_vertex);
	bsp3d_get_plane_from_designator(
		&bsp->bsp3d,
		surface->plane_designator,
		&plane);
	edge = TAG_BLOCK_GET_ELEMENT(
		&bsp->edges,
		edge->edge_indices[reverse],
		struct collision_edge);
	owner = edge->surface_indices[1] == surface_index;
	reverse = owner;

	if (edge->edge_indices[reverse] != surface->first_edge_index)
	{
		do
		{
			p = TAG_BLOCK_GET_ELEMENT(
				&bsp->vertices,
				edge->vertex_indices[reverse],
				struct collision_vertex);
			q = TAG_BLOCK_GET_ELEMENT(
				&bsp->vertices,
				edge->vertex_indices[!owner],
				struct collision_vertex);
			vector_from_points3d(&anchor->point, &p->point, &p_vector);
			vector_from_points3d(&anchor->point, &q->point, &q_vector);
			cross_product3d(&p_vector, &q_vector, &cross);
			area += dot_product3d(&cross, &plane.n);

			edge = TAG_BLOCK_GET_ELEMENT(
				&bsp->edges,
				edge->edge_indices[reverse],
				struct collision_edge);
			owner = edge->surface_indices[1] == surface_index;
			reverse = owner;
		}
		while (edge->edge_indices[reverse] != surface->first_edge_index);

		if (area > 0.f)
		{
			return area;
		}
	}

	return 0.f;
}

real_point3d *collision_surface_project_point2d(
	struct collision_bsp const *bsp,
	long surface_index,
	short projection,
	boolean sign,
	real_point2d const *point,
	real_point3d *result)
{
	struct collision_surface const *surface = TAG_BLOCK_GET_ELEMENT(
		&bsp->surfaces,
		surface_index,
		struct collision_surface);
	real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(
		&bsp->bsp3d.planes,
		surface->plane_designator & LONG_MAX,
		real_plane3d);

	project_point2d(point, plane, projection, sign, result);
	return result;
}

boolean collision_surface_test_point2d(
	struct collision_bsp const *bsp,
	long surface_index,
	short projection,
	boolean sign,
	real_point2d const *point)
{
	struct collision_surface const *surface = TAG_BLOCK_GET_ELEMENT(
		&bsp->surfaces,
		surface_index,
		struct collision_surface);
	long const first_edge_index = surface->first_edge_index;
	long edge_index = first_edge_index;

	do
	{
		struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(
			&bsp->edges,
			edge_index,
			struct collision_edge);
		boolean const reverse = edge->surface_indices[1] == surface_index;
		struct collision_vertex const *vertex0 = TAG_BLOCK_GET_ELEMENT(
			&bsp->vertices,
			edge->vertex_indices[reverse],
			struct collision_vertex);
		struct collision_vertex const *vertex1 = TAG_BLOCK_GET_ELEMENT(
			&bsp->vertices,
			edge->vertex_indices[!reverse],
			struct collision_vertex);
		real_point2d point0;
		real_point2d point1;
		real_vector2d vector0;
		real_vector2d vector1;

		project_point3d(&vertex0->point, projection, sign, &point0);
		project_point3d(&vertex1->point, projection, sign, &point1);
		vector_from_points2d(&point0, point, &vector0);
		vector_from_points2d(&point1, point, &vector1);

		if (cross_product2d(&vector0, &vector1) > 0.f)
		{
			return FALSE;
		}

		edge_index = edge->edge_indices[reverse];
	}
	while (edge_index != first_edge_index);

	return TRUE;
}

boolean collision_surface_find_closest_point2d(
	struct collision_bsp const *bsp,
	long surface_index,
	short projection,
	boolean sign,
	real_point2d const *point,
	real_point2d *result)
{
	struct collision_surface const *surface = TAG_BLOCK_GET_ELEMENT(
		&bsp->surfaces,
		surface_index,
		struct collision_surface);
	long first_edge_index = surface->first_edge_index;
	long edge_index = first_edge_index;
	boolean previous_before;
	boolean previous_after;
	boolean first_before;
	boolean first_after;
	boolean before;
	boolean after;

	do
	{
		struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(
			&bsp->edges,
			edge_index,
			struct collision_edge);
		boolean reverse = edge->surface_indices[1] == surface_index;
		struct collision_vertex const *origin = TAG_BLOCK_GET_ELEMENT(
			&bsp->vertices,
			edge->vertex_indices[reverse],
			struct collision_vertex);
		struct collision_vertex const *target = TAG_BLOCK_GET_ELEMENT(
			&bsp->vertices,
			edge->vertex_indices[!reverse],
			struct collision_vertex);
		real_point2d origin2d;
		real_point2d target2d;
		real_vector2d edge_vector;
		real_vector2d point_vector;
		real dot;

		before = FALSE;
		after = FALSE;
		project_point3d(&origin->point, projection, sign, &origin2d);
		project_point3d(&target->point, projection, sign, &target2d);
		vector_from_points2d(&origin2d, point, &point_vector);
		vector_from_points2d(&origin2d, &target2d, &edge_vector);

		if (cross_product2d(&point_vector, &edge_vector) > 0.f)
		{
			dot = dot_product2d(&point_vector, &edge_vector);
			if (dot < 0.f)
			{
				before = TRUE;
			}
			else
			{
				real length_squared = magnitude_squared2d(&edge_vector);

				if (dot > length_squared)
				{
					after = TRUE;
				}
				else
				{
					point_from_line2d(
						&origin2d,
						&edge_vector,
						dot/length_squared,
						result);
					return FALSE;
				}
			}
		}

		if (edge_index != first_edge_index)
		{
			if ((previous_after && (before || !after)) ||
				(before && (previous_after || !previous_before)))
			{
				*result = origin2d;
				return FALSE;
			}
		}
		else
		{
			first_before = before;
			first_after = after;
		}

		previous_before = before;
		previous_after = after;
		edge_index = edge->edge_indices[reverse];
	}
	while (edge_index != first_edge_index);

	if ((after && (first_before || !first_after)) ||
		(first_before && (after || !before)))
	{
		struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(
			&bsp->edges,
			edge_index,
			struct collision_edge);
		boolean reverse = edge->surface_indices[1] == surface_index;
		struct collision_vertex const *origin = TAG_BLOCK_GET_ELEMENT(
			&bsp->vertices,
			edge->vertex_indices[reverse],
			struct collision_vertex);

		project_point3d(&origin->point, projection, sign, result);
		return FALSE;
	}

	*result = *point;
	return TRUE;
}

boolean collision_surface_test_line2d(
	struct collision_bsp const *bsp,
	long surface_index,
	short projection,
	boolean sign,
	real_point2d const *point,
	real_vector2d const *direction,
	struct collision_surface_test_line2d_result *result)
{
	struct collision_surface const *surface = TAG_BLOCK_GET_ELEMENT(
		&bsp->surfaces,
		surface_index,
		struct collision_surface);
	long const first_edge_index = surface->first_edge_index;
	long edge_index = first_edge_index;

	result->enter_t = REAL_MIN;
	result->enter_edge_index = NONE;
	result->enter_surface_index = NONE;
	result->exit_t = REAL_MAX;
	result->exit_edge_index = NONE;
	result->exit_surface_index = NONE;

	do
	{
		struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(
			&bsp->edges,
			edge_index,
			struct collision_edge);
		boolean const reverse = edge->surface_indices[1] == surface_index;
		struct collision_vertex const *vertex0 = TAG_BLOCK_GET_ELEMENT(
			&bsp->vertices,
			edge->vertex_indices[0],
			struct collision_vertex);
		struct collision_vertex const *vertex1 = TAG_BLOCK_GET_ELEMENT(
			&bsp->vertices,
			edge->vertex_indices[1],
			struct collision_vertex);
		real_vector2d edge_vector;
		real_vector2d point_vector;
		volatile real edge_cross;
		real point_cross;

		edge_vector.i = vertex1->point.x-vertex0->point.x;
		edge_vector.j = vertex1->point.y-vertex0->point.y;
		point_vector.i = point->x-vertex0->point.x;
		point_vector.j = point->y-vertex0->point.y;
		edge_cross = cross_product2d(direction, &edge_vector);
		point_cross = cross_product2d(&edge_vector, &point_vector);

		if (edge_cross != 0.f)
		{
			point_cross /= edge_cross;
			if ((edge_cross < 0.f) != reverse)
			{
				if (point_cross > result->enter_t)
				{
					result->enter_t = point_cross;
					result->enter_edge_index = edge_index;
					result->enter_surface_index = edge->surface_indices[!reverse];
				}
			}
			else if (point_cross < result->exit_t)
			{
				result->exit_t = point_cross;
				result->exit_edge_index = edge_index;
				result->exit_surface_index = edge->surface_indices[!reverse];
			}
		}
		else if ((point_cross < 0.f) != reverse)
		{
			result->enter_t = REAL_MAX;
			result->enter_edge_index = edge_index;
			result->enter_surface_index = edge->surface_indices[!reverse];
			result->exit_t = REAL_MIN;
			result->exit_edge_index = edge_index;
			result->exit_surface_index = edge->surface_indices[!reverse];
		}

		edge_index = edge->edge_indices[reverse];
	}
	while (edge_index != first_edge_index);

	return result->enter_t > result->exit_t;
}

boolean collision_bsp_test_pill_new(
	struct collision_bsp const *bsp,
	short breakable_surface_count,
	byte const *breakable_surface_flags,
	real_point3d const *point,
	real_vector3d const *vector,
	real radius,
	real *t,
	real_vector3d *normal)
{
	struct collision_bsp_test_pill_new_context context;

	context.bsp = bsp;
	context.breakable_surface_count = breakable_surface_count;
	context.breakable_surface_flags = breakable_surface_flags;
	context.point = point;
	context.vector = vector;
	context.radius = radius;
	context.t = t;
	context.normal = normal;
	context.last_leaf_index = NONE;
	context.last_contents = _contents_unknown;
	context.last_plane_designator = NONE;
	*t = REAL_MAX;

	return collision_bsp_test_pill_new_recursive(&context, 0, 0.f, 1.f);
}

boolean collision_bsp_test_pill(
	struct collision_bsp const *bsp,
	real_point3d const *point,
	real_vector3d const *vector,
	real radius,
	real maximum_t,
	struct collision_bsp_test_pill_result *result)
{
	struct collision_bsp_test_pill_context context;

	context.bsp = bsp;
	context.point = point;
	context.vector = vector;
	context.radius = radius;
	context.result = result;
	context.stack_depth = 0;
	result->t = maximum_t < 0.f ? 0.f : maximum_t;
	result->leaf_count = 0;

	return bsp3d_test_pill_recursive(&context, 0);
}

#ifdef HALO_N64
/* A vehicle's physics step asks the level for the surfaces in a sphere around
each of its mass points, up to 18 of them, side by side. Walked one by one, each
sphere came down the level's BSP again, over the same nodes, planes and
references as its neighbours.

Here one walk takes them all. At each node it goes on with the spheres that
reach a child, the first child before the second, so each sphere meets its
leaves and surfaces in the order of a walk of its own. The walk notes the leaves
with the spheres that reach them, and the surfaces, each sphere's first meeting
with one, with the spheres that may hit them. When the step then asks for one of the spheres, collision_bsp_test_sphere
takes the leaves from the notes and makes the full test of the noted surfaces
only: a surface not noted for a sphere is one the full test does not list.

The walk also finds each center's leaf (n64_level_test_point), and how near the
way down to it comes to a plane. A ray from the center that is shorter than that
crosses no plane: it ends in the leaf it starts in and hits nothing
(collision_bsp_test_vector).

The notes are taken only for a query of the very same point (and radius); every
other one walks the BSP as before, and so do all when the notes have no room. */
static struct n64_sphere_batch *n64_sphere_batch;

/* the nodes above that some spheres reach both children of */
struct n64_batch_path
{
	struct n64_batch_path const *above;
	long plane_designator; /* flagged as on the plane stack of a sphere's own walk */
	unsigned long spheres;
};

/* The spheres that may hit the surface: those that reach an edge, with a little
room for rounding, and those with the center inside, as the full test asks it.
All of them for a surface that can break or has more than 4 edges. */
static unsigned long n64_sphere_batch_test_surface(
	struct n64_sphere_batch const *batch,
	long plane_designator,
	long surface_index,
	unsigned long spheres)
{
	struct collision_bsp const *bsp = global_collision_bsp;
	struct collision_surface const *surface = TAG_BLOCK_GET_ELEMENT(
		&bsp->surfaces,
		surface_index,
		struct collision_surface);
	real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(
		&bsp->bsp3d.planes,
		plane_designator & LONG_MAX,
		real_plane3d);
	real_point3d corners[4];
	real_point3d ends[4];
	real_vector3d edges[4];
	real lengths_squared[4];
	/* (under another plane than its own the corners can turn the other way) */
	real side_room = surface->plane_designator == plane_designator ? 0.015625f : REAL_MAX;
	real room = 0.f;
	long edge_index = surface->first_edge_index;
	struct n64_batch_sphere const *sphere;
	unsigned long hits = 0;
	unsigned long bit;
	short projection;
	short axis0;
	short axis1;
	short count = 0;
	short index;

	if (TEST_FLAG(surface->flags, _collision_surface_breakable_bit))
		return spheres;
	do
	{
		struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(
			&bsp->edges,
			edge_index,
			struct collision_edge);
		boolean reverse = edge->surface_indices[1] == surface_index;

		if (count == NUMBEROF(corners))
			return spheres;
		corners[count] = TAG_BLOCK_GET_ELEMENT(
			&bsp->vertices,
			edge->vertex_indices[reverse],
			struct collision_vertex)->point;
		ends[count] = TAG_BLOCK_GET_ELEMENT(
			&bsp->vertices,
			edge->vertex_indices[!reverse],
			struct collision_vertex)->point;
		vector_from_points3d(&corners[count], &ends[count], &edges[count]);
		lengths_squared[count] = COLLISION_BSP_DOT_PRODUCT3D(&edges[count], &edges[count]);
		if (lengths_squared[count] > room)
			room = lengths_squared[count];
		count++;
		edge_index = edge->edge_indices[reverse];
	}
	while (edge_index != surface->first_edge_index);
	/* (a long edge's distance rounds more) */
	room *= 1.0f/(1 << 20);

	projection = projection_from_vector3d(&plane->n);
	{
		boolean sign =
			projection_sign_from_vector3d(&plane->n, projection) !=
			(plane_designator & LONG_MIN ? TRUE : FALSE);

		axis0 = global_projection3d_mappings[projection][sign][0];
		axis1 = global_projection3d_mappings[projection][sign][1];
	}

	for (sphere = batch->spheres, bit = 1; spheres; spheres >>= 1, bit <<= 1, sphere++)
	{
		if (spheres & 1)
		{
			real radius_squared = sphere->radius * sphere->radius * 1.001f + room;
			/* (the center on the surface's plane) */
			real plane_distance = -COLLISION_BSP_PLANE3D_DISTANCE(plane, &sphere->center);
			real center0 = plane->n.n[axis0] * plane_distance + sphere->center.n[axis0];
			real center1 = plane->n.n[axis1] * plane_distance + sphere->center.n[axis1];
			boolean inside = TRUE;
			unsigned long outer_edges = 0;

			/* (the center inside is a hit; outside, the surface's nearest
			place is on an edge that has the center on its outer side: the
			surface is convex. The room is for a center on an edge's line) */
			for (index = 0; index < count; index++)
			{
				real_point3d const *corner = &corners[index];
				real_point3d const *end = &ends[index];
				real side =
					(corner->n[axis0] - center0) * (end->n[axis1] - center1) -
					(corner->n[axis1] - center1) * (end->n[axis0] - center0);

				if (side < side_room)
				{
					outer_edges |= 1UL << index;
					if (side < 0.f)
						inside = FALSE;
				}
			}
			if (inside)
			{
				hits |= bit;
				continue;
			}
			for (index = 0; index < count; index++)
			{
				real_point3d const *corner = &corners[index];
				real_vector3d const *edge = &edges[index];
				real_vector3d delta;
				real b;
				real c;

				if (!(outer_edges & (1UL << index)))
					continue;
				/* (as in fast_vector_intersects_sphere) */
				delta.i = corner->x - sphere->center.x;
				delta.j = corner->y - sphere->center.y;
				delta.k = corner->z - sphere->center.z;
				c = COLLISION_BSP_DOT_PRODUCT3D(&delta, &delta) - radius_squared;
				if (c <= 0.f)
					break;
				b = COLLISION_BSP_DOT_PRODUCT3D(edge, &delta);
				if (b < 0.f)
				{
					real a = lengths_squared[index];
					real discriminant = b * b - a * c;

					if (discriminant > 0.f &&
						(a + b > 0.f || (a + b) * (a + b) < discriminant))
					{
						break;
					}
				}
			}
			if (index < count)
				hits |= bit;
		}
	}

	return hits;
}

static void n64_sphere_batch_walk(
	struct n64_sphere_batch *batch,
	long node_index,
	unsigned long spheres,
	unsigned long centers, /* the spheres with the center on this side of every plane above */
	real clearance, /* no center is nearer to the planes above that the ball decided */
	struct n64_batch_path const *path)
{
	struct collision_bsp const *bsp = global_collision_bsp;
	struct n64_batch_sphere *sphere;
	unsigned long bit;
	unsigned long left;

	while (!(node_index & LONG_MIN))
	{
		struct bsp3d_node const *node = TAG_BLOCK_GET_ELEMENT(
			&bsp->bsp3d.nodes,
			node_index,
			struct bsp3d_node);
		real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(
			&bsp->bsp3d.planes,
			node->plane_designator,
			real_plane3d);
		unsigned long first = 0;
		unsigned long second = 0;
		unsigned long second_centers = 0;
		/* (most planes on the way down pass the whole vehicle on one side) */
		real ball_distance = COLLISION_BSP_PLANE3D_DISTANCE(plane, &batch->center);
		boolean ball_second = ball_distance > 0.f;

		if (!ball_second)
			ball_distance = -ball_distance;
		if (ball_distance > batch->reach)
		{
			if (ball_distance - batch->spread < clearance)
				clearance = ball_distance - batch->spread;
			node_index = BSP_FLAGGED_INDEX(node->children[ball_second]);
			continue;
		}

		for (sphere = batch->spheres, bit = 1, left = spheres; left; left >>= 1, bit <<= 1, sphere++)
		{
			if (left & 1)
			{
				real distance = COLLISION_BSP_PLANE3D_DISTANCE(plane, &sphere->center);

				if (distance > -sphere->radius)
				{
					second |= bit;
					if (distance < sphere->radius)
						first |= bit;
				}
				else
				{
					first |= bit;
				}
				if (centers & bit)
				{
					if (distance >= 0.f)
						second_centers |= bit;
					else
						distance = -distance;
					if (distance < sphere->clearance)
						sphere->clearance = distance;
				}
			}
		}

		if (first && second)
		{
			struct n64_batch_path here;

			here.above = path;
			here.spheres = first & second;
			here.plane_designator = node->plane_designator | LONG_MIN;
			n64_sphere_batch_walk(
				batch,
				BSP_FLAGGED_INDEX(node->children[0]),
				first,
				centers & ~second_centers,
				clearance,
				&here);
			if (batch->full)
				return;
			here.plane_designator = node->plane_designator & LONG_MAX;
			n64_sphere_batch_walk(
				batch,
				BSP_FLAGGED_INDEX(node->children[1]),
				second,
				second_centers,
				clearance,
				&here);

			return;
		}

		node_index = BSP_FLAGGED_INDEX(node->children[second != 0]);
	}

	for (sphere = batch->spheres; centers; centers >>= 1, sphere++)
	{
		if (centers & 1)
		{
			sphere->leaf_index = node_index == NONE ? NONE : node_index & LONG_MAX;
			if (clearance < sphere->clearance)
				sphere->clearance = clearance;
		}
	}

	if (node_index != NONE)
	{
		struct collision_leaf const *leaf = TAG_BLOCK_GET_ELEMENT(
			&bsp->leaves,
			node_index & LONG_MAX,
			struct collision_leaf);
		long reference_index;

		if (batch->leaf_count == MAXIMUM_N64_BATCH_LEAVES)
		{
			batch->full = TRUE;
			return;
		}
		batch->leaves[batch->leaf_count].spheres = spheres;
		batch->leaves[batch->leaf_count].leaf_index = node_index & LONG_MAX;
		batch->leaf_count++;

		for (
			reference_index = leaf->first_bsp2d_reference_index;
			reference_index <
				leaf->first_bsp2d_reference_index + leaf->bsp2d_reference_count;
			reference_index++)
		{
			struct bsp2d_reference const *reference = TAG_BLOCK_GET_ELEMENT(
				&bsp->bsp2d_references,
				reference_index,
				struct bsp2d_reference);
			long plane_designator = BSP_FLAGGED_INDEX(reference->plane_designator);
			long root_index = BSP_FLAGGED_INDEX(reference->root_index);
			struct n64_batch_path const *step;
			unsigned long hits = 0;

			for (step = path; step; step = step->above)
			{
				if (step->plane_designator == plane_designator)
					hits |= step->spheres;
			}
			hits &= spheres;
			if (hits)
			{
				struct n64_batch_surface *surface = batch->surfaces;
				struct n64_batch_surface *end = surface + batch->surface_count;

				/* (a sphere that met it in another leaf has its answer) */
				for (; surface < end; surface++)
				{
					if (surface->root_index == root_index &&
						surface->plane_designator == plane_designator)
					{
						hits &= ~surface->asked;
					}
				}
				if (hits)
				{
					if (batch->surface_count == MAXIMUM_N64_BATCH_SURFACES)
					{
						batch->full = TRUE;
						return;
					}
					surface->asked = hits;
					surface->plane_designator = plane_designator;
					surface->root_index = root_index;
					if (root_index & LONG_MIN)
					{
						hits = n64_sphere_batch_test_surface(
							batch,
							plane_designator,
							root_index & LONG_MAX,
							hits);
					}
					surface->spheres = hits;
					batch->surface_count++;
				}
			}
		}
	}

	return;
}

/* The caller has set the centers and radii of the spheres, and holds the batch
until n64_sphere_batch_end. */
void n64_sphere_batch_begin(
	struct n64_sphere_batch *batch,
	short sphere_count)
{
	batch->sphere_count = sphere_count;
	batch->current = 0;
	batch->leaf_count = 0;
	batch->surface_count = 0;
	batch->full = FALSE;
	if (sphere_count > 0 && sphere_count <= MAXIMUM_N64_BATCH_SPHERES)
	{
		unsigned long spheres = 0xFFFFFFFFUL >> (MAXIMUM_N64_BATCH_SPHERES - sphere_count);
		short sphere_index;
		real room;

		set_real_point3d(&batch->center, 0.f, 0.f, 0.f);
		for (sphere_index = 0; sphere_index < sphere_count; sphere_index++)
		{
			batch->center.x += batch->spheres[sphere_index].center.x;
			batch->center.y += batch->spheres[sphere_index].center.y;
			batch->center.z += batch->spheres[sphere_index].center.z;
		}
		batch->center.x /= sphere_count;
		batch->center.y /= sphere_count;
		batch->center.z /= sphere_count;
		batch->reach = 0.f;
		batch->spread = 0.f;
		for (sphere_index = 0; sphere_index < sphere_count; sphere_index++)
		{
			struct n64_batch_sphere *sphere = &batch->spheres[sphere_index];
			real distance = distance3d(&batch->center, &sphere->center);

			sphere->clearance = REAL_MAX;
			if (distance > batch->spread)
				batch->spread = distance;
			if (distance + sphere->radius > batch->reach)
				batch->reach = distance + sphere->radius;
		}
		/* (a normal can be a little longer than 1, and the distances round
		with the size of the coordinates) */
		room = 0.015625f + batch->reach*0.03125f +
			(ABS(batch->center.x) + ABS(batch->center.y) + ABS(batch->center.z))*(1.0f/8192.0f);
		batch->reach += room;
		batch->spread += room;
		n64_sphere_batch_walk(batch, 0, spheres, spheres, REAL_MAX, NULL);
		if (!batch->full)
			n64_sphere_batch = batch;
	}

	return;
}

void n64_sphere_batch_end(
	void)
{
	n64_sphere_batch = NULL;

	return;
}

/* the batch's sphere around this very point, or NULL (the step asks for them in
turn: it is the last one or the next) */
static struct n64_batch_sphere const *n64_sphere_batch_get(
	real_point3d const *center)
{
	struct n64_sphere_batch *batch = n64_sphere_batch;

	if (batch)
	{
		short turn;

		for (turn = 0; turn < 2; turn++)
		{
			struct n64_batch_sphere const *sphere = &batch->spheres[batch->current];

			if (sphere->center.x == center->x &&
				sphere->center.y == center->y &&
				sphere->center.z == center->z)
			{
				return sphere;
			}
			if (++batch->current == batch->sphere_count)
				batch->current = 0;
		}
	}

	return NULL;
}

/* the last answers of n64_level_test_point: a third of the points that the game
asks for, or more, are the same as a moment before, to the bit (a body that
stands, an eye, an object's center asked for by two askers), and each goes down
15 nodes of the level. They are the level's: n64_level_points_forget, when it
changes (scenario.c) */
enum
{
	N64_LEVEL_POINT_BITS = 6
};

static struct
{
	unsigned long x, y, z; /* (the point's bits) */
	long leaf_index;
} n64_level_points[1 << N64_LEVEL_POINT_BITS] __attribute__((aligned(16)));

void n64_level_points_forget(
	void)
{
	real_point3d const origin = {{0.f, 0.f, 0.f}};
	long const leaf_index = bsp3d_test_point(global_bsp3d_get(), 0, &origin);
	short point_index;

	/* (so each entry is true from the start) */
	csmemset(n64_level_points, 0, sizeof(n64_level_points));
	for (point_index = 0; point_index < NUMBEROF(n64_level_points); point_index++)
		n64_level_points[point_index].leaf_index = leaf_index;

	return;
}

/* bsp3d_test_point of the level's BSP */
long n64_level_test_point(
	real_point3d const *point)
{
	struct n64_batch_sphere const *sphere = n64_sphere_batch_get(point);
	unsigned long const *bits = (unsigned long const *)point->n;
	unsigned long slot;

	if (sphere)
		return sphere->leaf_index;

	/* (the top bits of a product take in all the bits below) */
	slot = (bits[0] + bits[1] * 3 + bits[2] * 5) * 2654435761UL >> (32 - N64_LEVEL_POINT_BITS);
	if (n64_level_points[slot].x != bits[0] || n64_level_points[slot].y != bits[1] || n64_level_points[slot].z != bits[2])
	{
		n64_level_points[slot].leaf_index = bsp3d_test_point(global_bsp3d_get(), 0, point);
		n64_level_points[slot].x = bits[0];
		n64_level_points[slot].y = bits[1];
		n64_level_points[slot].z = bits[2];
	}

	return n64_level_points[slot].leaf_index;
}

/* collision_bsp_test_sphere from the batch's notes; FALSE: it has none */
static boolean n64_sphere_batch_test_sphere(
	struct collision_bsp_test_sphere_context *data)
{
	struct n64_batch_sphere const *sphere = n64_sphere_batch_get(data->center);
	struct n64_sphere_batch const *batch = n64_sphere_batch;
	unsigned long bit;
	short index;

	if (!sphere || sphere->radius != data->radius)
		return FALSE;
	bit = 1UL << (sphere - batch->spheres);
	for (index = 0; index < batch->leaf_count; index++)
	{
		if (batch->leaves[index].spheres & bit)
			data->result->leaf_indices[data->result->leaf_count++] = batch->leaves[index].leaf_index;
	}
	for (index = 0; index < batch->surface_count; index++)
	{
		struct n64_batch_surface const *surface = &batch->surfaces[index];

		if (surface->spheres & bit)
		{
			/* (as in bsp3d_test_sphere_recursive) */
			real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(
				&data->bsp->bsp3d.planes,
				surface->plane_designator & LONG_MAX,
				real_plane3d);
			real_point3d projected_center;

			point_from_line3d(
				data->center,
				&plane->n,
				-COLLISION_BSP_PLANE3D_DISTANCE(plane, data->center),
				&projected_center);
			data->projection_axis = projection_from_vector3d(&plane->n);
			data->projection_sign =
				projection_sign_from_vector3d(&plane->n, data->projection_axis) !=
				(surface->plane_designator & LONG_MIN ? TRUE : FALSE);
			project_point3d(
				&projected_center,
				data->projection_axis,
				data->projection_sign,
				&data->center2d);
			data->reference_plane = surface->plane_designator;
			bsp2d_test_sphere_recursive(data, surface->root_index);
		}
	}

	return TRUE;
}

/* collision_bsp_test_vector for a ray too short to cross a plane of the BSP,
which hits nothing; FALSE: it may cross one. (The room is for a normal a little
longer than 1.) */
static boolean n64_sphere_batch_test_vector(
	struct collision_bsp_test_vector_context *data)
{
	struct n64_batch_sphere const *sphere = n64_sphere_batch_get(data->point);

	if (!sphere ||
		!(COLLISION_BSP_DOT_PRODUCT3D(data->vector, data->vector) * 1.0625f <
			sphere->clearance * sphere->clearance))
	{
		return FALSE;
	}
	if (sphere->leaf_index != NONE)
		data->result->leaf_indices[data->result->leaf_count++] = sphere->leaf_index;

	return TRUE;
}
#endif

boolean collision_bsp_test_sphere(
	struct collision_bsp const *bsp,
	short breakable_surface_count,
	byte const *breakable_surface_flags,
	real_point3d const *center,
	real radius,
	struct collision_bsp_test_sphere_result *result)
{
	struct collision_bsp_test_sphere_context context;
#ifdef HALO_N64
	struct n64_missed_surfaces missed;
	n64_piece_marks_t marks[NUMBER_OF_N64_PIECE_TYPES];
#endif
	short collision_function = 6 + (bsp == global_collision_bsp);

	collision_log_usage(collision_function);
	collision_log_start_time(&collision_bsp_usage_times.sphere);

	context.bsp = bsp;
	context.breakable_surface_count = breakable_surface_count;
	context.breakable_surface_flags = breakable_surface_flags;
	context.center = center;
	context.radius = radius;
	context.result = result;
	context.stack_depth = 0;
	result->leaf_count = 0;
	result->surface_count = 0;
	result->edge_count = 0;
	result->vertex_count = 0;
#ifdef HALO_N64
	context.reference_plane = NONE;
	n64_feature_hash_begin(bsp, marks, &missed);
#endif

#ifdef HALO_N64
	if (bsp != global_collision_bsp || !n64_sphere_batch_test_sphere(&context))
#endif
	bsp3d_test_sphere_recursive(&context, 0);
	collision_log_end_time(
		collision_function,
		collision_bsp_usage_times.sphere.QuadPart);

	return result->surface_count > 0 || result->edge_count > 0;
}

#ifdef HALO_N64
/* (the walk down to where the level first divides the ball: at each plane above,
every query inside the ball takes the same child and does nothing else) */
long n64_level_node_around(
	real_point3d const *center,
	real radius)
{
	struct collision_bsp const *bsp = global_collision_bsp;
	real const reach = radius*1.03125f + 0.015625f +
		(ABS(center->x) + ABS(center->y) + ABS(center->z))*(1.0f/8192.0f);
	long node_index = 0;

	for (;;)
	{
		struct bsp3d_node const *node = TAG_BLOCK_GET_ELEMENT(
			&bsp->bsp3d.nodes,
			node_index,
			struct bsp3d_node);
		real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(
			&bsp->bsp3d.planes,
			node->plane_designator,
			real_plane3d);
		real distance = COLLISION_BSP_PLANE3D_DISTANCE(plane, center);
		long child_index;

		if (!(distance > reach || distance < -reach))
			return node_index;
		child_index = BSP_FLAGGED_INDEX(node->children[distance > 0.f]);
		/* (wholly in one leaf) */
		if (child_index & LONG_MIN)
			return node_index;
		node_index = child_index;
	}
}

boolean collision_bsp_test_vector(
	unsigned long flags,
	struct collision_bsp const *bsp,
	short breakable_surface_count,
	byte const *breakable_surface_flags,
	real_point3d const *point,
	real_vector3d const *vector,
	real maximum_t,
	struct collision_bsp_test_vector_result *result)
{
	return n64_collision_bsp_test_vector_under(
		0,
		flags,
		bsp,
		breakable_surface_count,
		breakable_surface_flags,
		point,
		vector,
		maximum_t,
		result);
}

boolean n64_collision_bsp_test_vector_under(
	long node_index,
	unsigned long flags,
	struct collision_bsp const *bsp,
	short breakable_surface_count,
	byte const *breakable_surface_flags,
	real_point3d const *point,
	real_vector3d const *vector,
	real maximum_t,
	struct collision_bsp_test_vector_result *result)
#else
boolean collision_bsp_test_vector(
	unsigned long flags,
	struct collision_bsp const *bsp,
	short breakable_surface_count,
	byte const *breakable_surface_flags,
	real_point3d const *point,
	real_vector3d const *vector,
	real maximum_t,
	struct collision_bsp_test_vector_result *result)
#endif
{
	struct collision_bsp_test_vector_context context;
	short collision_function = 4 + (bsp == global_collision_bsp);
	boolean return_value;
	real t;

	collision_log_usage(collision_function);
	collision_log_start_time(&collision_bsp_usage_times.vector);

	context.flags = flags;
	context.bsp = bsp;
	context.breakable_surface_count = breakable_surface_count;
	context.breakable_surface_flags = breakable_surface_flags;
	context.point = point;
	context.vector = vector;
	context.result = result;
	result->t = maximum_t < 0.f ? 0.f : maximum_t;
	context.last_leaf_index = NONE;
	context.last_plane_index = NONE;
	result->leaf_count = 0;
	context.last_contents = _contents_unknown;

	t = PIN(maximum_t, 0.f, 1.f);
#ifdef HALO_N64
	if (bsp == global_collision_bsp && n64_sphere_batch_test_vector(&context))
		return_value = FALSE;
	else
		return_value = collision_bsp_test_vector_recursive(
			&context,
			bsp == global_collision_bsp ? node_index : 0,
			0.f,
			t);
#else
	return_value = collision_bsp_test_vector_recursive(&context, 0, 0.f, t);
#endif
	collision_log_end_time(
		collision_function,
		collision_bsp_usage_times.vector.QuadPart);

	return return_value;
}

/* ---------- private code */

#ifdef HALO_N64
/* A sphere test lists each vertex, edge and surface once, and add_feature
read the whole list to find out whether one was there already: thousands of
compares for a biped's pill every tick, as each surface is reached from
several leaves and each vertex and edge from several surfaces. A hash of the
entries answers instead (stamped with the test, so it seldom needs clearing),
and a surface already listed is not walked again: its vertices and edges were
listed with it, as the same sphere hits them again. The lists come out the
same, in the same order.

An object's collision model has few enough of each to mark them with a bit
(n64_piece_marks): the marks stay in the data cache, where the hash and the
lists it points into do not. */
enum
{
	N64_FEATURE_HASH_BITS = 10, /* the three lists hold 768 at most, the missed surfaces 128 */
	N64_FEATURE_HASH_SIZE = 1 << N64_FEATURE_HASH_BITS,
};

static unsigned short n64_feature_hash[N64_FEATURE_HASH_SIZE]; /* stamp << 9 | position + 1 */
static unsigned short n64_feature_stamp;
static n64_piece_marks_t *n64_piece_marks; /* this test's (collision_bsp_test_sphere's); NULL: it uses the hash */

static struct n64_missed_surfaces *n64_missed_surfaces; /* this test's; their entries have positions from 256 */

static void n64_feature_hash_begin(
	struct collision_bsp const *bsp,
	n64_piece_marks_t *marks,
	struct n64_missed_surfaces *missed)
{
	n64_missed_surfaces = missed;
	missed->count = 0;
	n64_piece_marks = NULL;
	if (bsp->vertices.count <= MAXIMUM_N64_MARKED_PIECES &&
		bsp->edges.count <= MAXIMUM_N64_MARKED_PIECES &&
		bsp->surfaces.count <= MAXIMUM_N64_MARKED_PIECES)
	{
		csmemset(marks, 0, NUMBER_OF_N64_PIECE_TYPES * sizeof(*marks));
		n64_piece_marks = marks;
		return;
	}
	n64_feature_stamp += 1 << 9;
	if (!n64_feature_stamp)
	{
		csmemset(n64_feature_hash, 0, sizeof(n64_feature_hash));
		n64_feature_stamp = 1 << 9;
	}

	return;
}

/* the slot holding the index in the list, or the free one ending its run */
static unsigned short *n64_feature_slot(
	long const *count,
	long const *indices,
	long index)
{
	unsigned long slot =
		(((unsigned long)index ^ ((unsigned long)indices >> 4)) * 2654435761UL) >>
		(32 - N64_FEATURE_HASH_BITS);

	for (;;)
	{
		unsigned long entry = n64_feature_hash[slot];
		long position = (long)(entry & 0x1FF) - 1;

		if ((entry & 0xFE00) != n64_feature_stamp ||
			(position < *count && indices[position] == index))
		{
			return &n64_feature_hash[slot];
		}
		slot = (slot + 1) & (N64_FEATURE_HASH_SIZE - 1);
	}
}

/* n64_feature_slot for a surface, listed or missed */
static unsigned short *n64_surface_slot(
	struct collision_bsp_test_sphere_result const *result,
	long surface_index)
{
	unsigned long slot =
		(((unsigned long)surface_index ^ ((unsigned long)result->surface_indices >> 4)) * 2654435761UL) >>
		(32 - N64_FEATURE_HASH_BITS);

	for (;;)
	{
		unsigned long entry = n64_feature_hash[slot];
		long position = (long)(entry & 0x1FF) - 1;

		if ((entry & 0xFE00) != n64_feature_stamp ||
			(position < 256 ?
				position < result->surface_count && result->surface_indices[position] == surface_index :
				n64_missed_surfaces->indices[position - 256] == surface_index))
		{
			return &n64_feature_hash[slot];
		}
		slot = (slot + 1) & (N64_FEATURE_HASH_SIZE - 1);
	}
}

/* whether the walk's reference has the surface's own plane */
static __inline__ __attribute__((always_inline)) boolean n64_own_plane(
	struct collision_bsp_test_sphere_context const *data,
	long surface_index)
{
	struct collision_surface const *surface = TAG_BLOCK_GET_ELEMENT(
		&data->bsp->surfaces,
		surface_index,
		struct collision_surface);

	return surface->plane_designator == data->reference_plane;
}

/* whether this test has the surface's answer already: it is listed, or it was
missed and this reference has its own plane, too */
static boolean n64_surface_known(
	struct collision_bsp_test_sphere_context const *data,
	long surface_index)
{
	long index;

	if (!n64_piece_marks)
	{
		unsigned long const entry = *n64_surface_slot(data->result, surface_index);

		return (entry & 0xFE00) == n64_feature_stamp &&
			((entry & 0x1FF) <= 256 || n64_own_plane(data, surface_index));
	}
	if (!BIT_VECTOR_TEST_FLAG(n64_piece_marks[_n64_piece_surface], surface_index))
		return FALSE;
	if (n64_own_plane(data, surface_index))
		return TRUE;
	/* (one mark for both: listed, or it is asked again as a new one) */
	for (index = 0; index < data->result->surface_count; index++)
	{
		if (data->result->surface_indices[index] == surface_index)
			return TRUE;
	}
	BIT_VECTOR_SET_FLAG(n64_piece_marks[_n64_piece_surface], surface_index, FALSE);

	return FALSE;
}

static void n64_surface_missed(
	struct collision_bsp_test_sphere_context const *data,
	long surface_index)
{
	struct n64_missed_surfaces *missed = n64_missed_surfaces;

	if (!n64_own_plane(data, surface_index))
		return;
	if (n64_piece_marks)
	{
		BIT_VECTOR_SET_FLAG(n64_piece_marks[_n64_piece_surface], surface_index, TRUE);
	}
	else if (missed->count < MAXIMUM_N64_MISSED_SURFACES)
	{
		unsigned short *slot = n64_surface_slot(data->result, surface_index);

		missed->indices[missed->count++] = surface_index;
		*slot = (unsigned short)(n64_feature_stamp | (256 + missed->count));
	}

	return;
}

/* whether the piece is listed already; a marked piece may also be one the
full list had no room for */
static __inline__ __attribute__((always_inline)) boolean n64_piece_listed(
	short type,
	long const *count,
	long const *indices,
	long index)
{
	return n64_piece_marks ?
		BIT_VECTOR_TEST_FLAG(n64_piece_marks[type], index) != 0 :
		(*n64_feature_slot(count, indices, index) & 0xFE00) == n64_feature_stamp;
}

static void n64_add_piece(
	short type,
	long *count,
	long *indices,
	long index)
{
	unsigned short *slot = NULL;
	boolean listed;

	if (n64_piece_marks)
	{
		listed = BIT_VECTOR_TEST_FLAG(n64_piece_marks[type], index) != 0;
		BIT_VECTOR_SET_FLAG(n64_piece_marks[type], index, TRUE);
	}
	else
	{
		slot = n64_feature_slot(count, indices, index);
		listed = (*slot & 0xFE00) == n64_feature_stamp;
	}

	if (!listed && *count < 256)
	{
		indices[(*count)++] = index;
		if (slot)
			*slot = (unsigned short)(n64_feature_stamp | *count);
	}

	return;
}
#else
static void add_feature(
	long *count,
	long *indices,
	long index)
{
	short feature_index;

	for (feature_index = 0; feature_index < *count; feature_index++)
	{
		if (indices[feature_index] == index)
			return;
	}

	if (*count < 256)
	{
		indices[*count] = index;
		(*count)++;
	}

	return;
}
#endif

#ifdef HALO_N64
/* the sphere's center on the reference's plane, for the tests in the plane */
static void n64_project_sphere(
	struct collision_bsp_test_sphere_context *data,
	long plane_designator)
{
	real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(
		&data->bsp->bsp3d.planes,
		plane_designator & LONG_MAX,
		real_plane3d);
	real plane_distance = -COLLISION_BSP_PLANE3D_DISTANCE(plane, data->center);
	real_point3d projected_center;
	short projection = projection_from_vector3d(&plane->n);

	point_from_line3d(data->center, &plane->n, plane_distance, &projected_center);
	data->projection_axis = projection;
	data->projection_sign =
		projection_sign_from_vector3d(&plane->n, projection) !=
		(plane_designator & LONG_MIN ? TRUE : FALSE);
	project_point3d(
		&projected_center,
		data->projection_axis,
		data->projection_sign,
		&data->center2d);

	return;
}

/* The original's test (below) went around the surface once for its vertices
and once more for its edges. Once is enough: they go to lists of their own, so
each list keeps its order. An edge that begins inside the sphere is hit
(fast_vector_intersects_sphere's own first test), and a vertex and an edge
that are both listed were hit by this same sphere: neither needs its points
read again. The center goes on the surface's plane (plane_designator, NONE
when it is there already) only for a surface with no edge in reach. */
static void n64_surface_test_sphere(
	struct collision_bsp_test_sphere_context *data,
	long surface_index,
	long plane_designator)
{
	struct collision_surface const *surface = TAG_BLOCK_GET_ELEMENT(
		&data->bsp->surfaces,
		surface_index,
		struct collision_surface);
	byte breakable_surface_index;
	long edge_index;
	real radius_squared;
	boolean hit_feature = FALSE;

	/* (the walk has asked already for a reference that leads to this surface only) */
	if (plane_designator == NONE && n64_surface_known(data, surface_index))
		return;
	if (TEST_FLAG(surface->flags, _collision_surface_breakable_bit))
	{
		breakable_surface_index = surface->breakable_surface_index;
		if (breakable_surface_index < data->breakable_surface_count &&
			!BIT_VECTOR_TEST_FLAG(
				(long const *)data->breakable_surface_flags,
				breakable_surface_index))
		{
			return;
		}
	}

	radius_squared = data->radius * data->radius;
	edge_index = surface->first_edge_index;
	do
	{
		struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->edges,
			edge_index,
			struct collision_edge);
		boolean reverse = edge->surface_indices[1] == surface_index;
		long vertex_index = edge->vertex_indices[reverse];

		if (n64_piece_marks &&
			BIT_VECTOR_TEST_FLAG(n64_piece_marks[_n64_piece_vertex], vertex_index) &&
			BIT_VECTOR_TEST_FLAG(n64_piece_marks[_n64_piece_edge], edge_index))
		{
			hit_feature = TRUE;
		}
		else
		{
			struct collision_vertex const *vertex0 = TAG_BLOCK_GET_ELEMENT(
				&data->bsp->vertices,
				vertex_index,
				struct collision_vertex);
			real delta_x = vertex0->point.x - data->center->x;
			real delta_y = vertex0->point.y - data->center->y;
			real delta_z = vertex0->point.z - data->center->z;
			real distance_squared =
				delta_x * delta_x +
				delta_y * delta_y +
				delta_z * delta_z;
			real c = distance_squared - radius_squared;
			boolean hit_edge = c < 0.f;

			if (distance_squared <= radius_squared)
			{
				n64_add_piece(
					_n64_piece_vertex,
					&data->result->vertex_count,
					data->result->vertex_indices,
					vertex_index);
				hit_feature = TRUE;
			}

			/* (fast_vector_intersects_sphere, here: the walk asks it of every
			edge, and a call can share the loop's lines in the cache) */
			if (!hit_edge)
			{
				struct collision_vertex const *vertex1 = TAG_BLOCK_GET_ELEMENT(
					&data->bsp->vertices,
					edge->vertex_indices[!reverse],
					struct collision_vertex);
				real edge_i = vertex1->point.x - vertex0->point.x;
				real edge_j = vertex1->point.y - vertex0->point.y;
				real edge_k = vertex1->point.z - vertex0->point.z;
				real b = edge_i * delta_x + edge_j * delta_y + edge_k * delta_z;

				if (!(b >= 0.f))
				{
					real a = edge_i * edge_i + edge_j * edge_j + edge_k * edge_k;
					real discriminant = b * b - a * c;

					if (!(discriminant <= 0.f))
					{
						real a_plus_b = a + b;

						hit_edge = a_plus_b > 0.f || a_plus_b * a_plus_b < discriminant;
					}
				}
			}
			if (hit_edge)
			{
				n64_add_piece(
					_n64_piece_edge,
					&data->result->edge_count,
					data->result->edge_indices,
					edge_index);
				hit_feature = TRUE;
			}
		}

		edge_index = edge->edge_indices[reverse];
	}
	while (edge_index != surface->first_edge_index);

	if (!hit_feature)
	{
		real_point2d center2d;

		/* (whether the center is inside the surface, as the original asked:
		collision_surface_test_point2d asks it from the plane's other side,
		where the two axes change places and the products only their sign) */
		if (plane_designator != NONE)
			n64_project_sphere(data, plane_designator);
		set_real_point2d(&center2d, data->center2d.y, data->center2d.x);
		if (!collision_surface_test_point2d(
			data->bsp,
			surface_index,
			data->projection_axis,
			!data->projection_sign,
			&center2d))
		{
			n64_surface_missed(data, surface_index);
			return;
		}
	}

	n64_add_piece(
		_n64_piece_surface,
		&data->result->surface_count,
		data->result->surface_indices,
		surface_index);

	return;
}

#else
static void collision_surface_test_sphere(
	struct collision_bsp_test_sphere_context *data,
	long surface_index)
{
	struct collision_surface const *surface = TAG_BLOCK_GET_ELEMENT(
		&data->bsp->surfaces,
		surface_index,
		struct collision_surface);
	byte breakable_surface_index;
	long edge_index;
	real radius_squared;
	boolean hit_feature = FALSE;

	if (TEST_FLAG(surface->flags, _collision_surface_breakable_bit))
	{
		breakable_surface_index = surface->breakable_surface_index;
		if (breakable_surface_index < data->breakable_surface_count &&
			!BIT_VECTOR_TEST_FLAG(
				(long const *)data->breakable_surface_flags,
				breakable_surface_index))
		{
			return;
		}
	}

	radius_squared = data->radius * data->radius;
	edge_index = surface->first_edge_index;
	do
	{
		struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->edges,
			edge_index,
			struct collision_edge);
		boolean reverse = edge->surface_indices[1] == surface_index;
		long vertex_index = edge->vertex_indices[reverse];
		struct collision_vertex const *vertex = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->vertices,
			vertex_index,
			struct collision_vertex);
		real delta_x = vertex->point.x - data->center->x;
		real delta_y = vertex->point.y - data->center->y;
		real delta_z = vertex->point.z - data->center->z;
		real distance_squared =
			delta_x * delta_x +
			delta_y * delta_y +
			delta_z * delta_z;

		if (distance_squared <= radius_squared)
		{
			add_feature(
				&data->result->vertex_count,
				data->result->vertex_indices,
				vertex_index);
			hit_feature = TRUE;
		}

		edge_index = edge->edge_indices[reverse];
	}
	while (edge_index != surface->first_edge_index);

	edge_index = surface->first_edge_index;
	do
	{
		struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->edges,
			edge_index,
			struct collision_edge);
		boolean reverse = edge->surface_indices[1] == surface_index;
		struct collision_vertex const *vertex0 = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->vertices,
			edge->vertex_indices[reverse],
			struct collision_vertex);
		struct collision_vertex const *vertex1 = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->vertices,
			edge->vertex_indices[!reverse],
			struct collision_vertex);
		real_vector3d edge_vector;

		vector_from_points3d(&vertex0->point, &vertex1->point, &edge_vector);
		if (fast_vector_intersects_sphere(
			&vertex0->point,
			&edge_vector,
			data->center,
			data->radius))
		{
			add_feature(
				&data->result->edge_count,
				data->result->edge_indices,
				edge_index);
			hit_feature = TRUE;
		}

		edge_index = edge->edge_indices[reverse];
	}
	while (edge_index != surface->first_edge_index);

	if (!hit_feature)
	{
		edge_index = surface->first_edge_index;
		do
		{
			struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(
				&data->bsp->edges,
				edge_index,
				struct collision_edge);
			boolean reverse = edge->surface_indices[1] == surface_index;
			struct collision_vertex const *vertex0 = TAG_BLOCK_GET_ELEMENT(
				&data->bsp->vertices,
				edge->vertex_indices[reverse],
				struct collision_vertex);
			struct collision_vertex const *vertex1 = TAG_BLOCK_GET_ELEMENT(
				&data->bsp->vertices,
				edge->vertex_indices[!reverse],
				struct collision_vertex);
			real_point2d point0;
			real_point2d point1;
			real_vector2d vector0;
			real_vector2d vector1;

			project_point3d(
				&vertex0->point,
				data->projection_axis,
				data->projection_sign,
				&point0);
			project_point3d(
				&vertex1->point,
				data->projection_axis,
				data->projection_sign,
				&point1);
			vector_from_points2d(&data->center2d, &point0, &vector0);
			vector_from_points2d(&data->center2d, &point1, &vector1);
			if (cross_product2d(&vector0, &vector1) < 0.f)
				return;

			edge_index = edge->edge_indices[reverse];
		}
		while (edge_index != surface->first_edge_index);
	}

	add_feature(
		&data->result->surface_count,
		data->result->surface_indices,
		surface_index);

	return;
}
#endif

static boolean collision_surface_test_point(
	struct collision_bsp const *bsp,
	short breakable_surface_count,
	byte const *breakable_surface_flags,
	long surface_index,
	short projection,
	boolean sign,
	real_point2d const *point)
{
	struct collision_surface const *surface = TAG_BLOCK_GET_ELEMENT(
		&bsp->surfaces,
		surface_index,
		struct collision_surface);
	long edge_index;

	if (TEST_FLAG(surface->flags, _collision_surface_breakable_bit))
	{
		byte breakable_surface_index = surface->breakable_surface_index;

		if (breakable_surface_index < breakable_surface_count &&
			!BIT_VECTOR_TEST_FLAG(
				(long const *)breakable_surface_flags,
				breakable_surface_index))
		{
			return FALSE;
		}
	}

	edge_index = surface->first_edge_index;
	do
	{
		struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(
			&bsp->edges,
			edge_index,
			struct collision_edge);
		boolean const reverse = edge->surface_indices[1] == surface_index;
		struct collision_vertex const *vertex0 = TAG_BLOCK_GET_ELEMENT(
			&bsp->vertices,
			edge->vertex_indices[reverse],
			struct collision_vertex);
		struct collision_vertex const *vertex1 = TAG_BLOCK_GET_ELEMENT(
			&bsp->vertices,
			edge->vertex_indices[!reverse],
			struct collision_vertex);
		real_point2d point0;
		real_point2d point1;
		real_vector2d vector0;
		real_vector2d vector1;

		project_point3d(&vertex0->point, projection, sign, &point0);
		project_point3d(&vertex1->point, projection, sign, &point1);
		vector_from_points2d(&point0, point, &vector0);
		vector_from_points2d(&point0, &point1, &vector1);

		if (cross_product2d(&vector0, &vector1) > 0.f)
		{
			return FALSE;
		}

		edge_index = edge->edge_indices[reverse];
	}
	while (edge_index != surface->first_edge_index);

	return TRUE;
}

static boolean sphere_test_vector(
	real_point3d const *center,
	real radius,
	real_point3d const *point,
	real_vector3d const *vector,
	real *t)
{
	real_vector3d delta;
	real outside;
	real projection;
	real length_squared;
	real discriminant;
	real hit_t;

	vector_from_points3d(point, center, &delta);
	outside = magnitude_squared3d(&delta) - radius*radius;
	if (outside <= 0.f)
	{
		*t = 0.f;
		return TRUE;
	}

	projection = dot_product3d(&delta, vector);
	if (projection > 0.f)
	{
		length_squared = magnitude_squared3d(vector);
		discriminant = projection*projection - length_squared*outside;
		if (discriminant >= 0.f)
		{
			hit_t = (projection - square_root(discriminant))/length_squared;
			if (hit_t <= 1.f)
			{
				*t = hit_t;
				return TRUE;
			}
		}
	}

	return FALSE;
}

static boolean collision_bsp_test_pill_new_recursive(
	struct collision_bsp_test_pill_new_context *data,
	long node_index,
	real t0,
	real t1)
{
	while (!(node_index & LONG_MIN))
	{
		struct bsp3d_node const *node = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->bsp3d.nodes,
			node_index,
			struct bsp3d_node);
		real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->bsp3d.planes,
			node->plane_designator,
			real_plane3d);
		real distance = plane3d_distance_to_point(plane, data->point);
		real dot = dot_product3d(data->vector, &plane->n);
		real distance0 = dot*t0 + distance;
		real distance1 = dot*t1 + distance;
		boolean reaches_back =
			distance0 < data->radius || distance1 < data->radius;
		boolean reaches_front =
			distance0 > -data->radius || distance1 > -data->radius;

		if (reaches_back && reaches_front)
		{
			boolean front = dot > 0.f;
			real near_t;
			real far_t;
			boolean near_hit;

			if (dot != 0.f)
			{
				real inverse = 1.f/dot;
				real back_t = -((distance + data->radius)*inverse);
				real front_t = -((distance - data->radius)*inverse);

				near_t = MAX(back_t, front_t);
				far_t = MIN(back_t, front_t);
				near_t = PIN(near_t, t0, t1);
				far_t = PIN(far_t, t0, t1);
			}
			else
			{
				near_t = t1;
				far_t = t0;
			}

			near_hit = collision_bsp_test_pill_new_recursive(
				data,
				BSP_FLAGGED_INDEX(node->children[!front]),
				t0,
				near_t);
			if (near_hit)
			{
				if (far_t >= *data->t)
				{
					return TRUE;
				}
				t1 = *data->t;
			}
			data->last_plane_designator = front ?
				(node->plane_designator | LONG_MIN) :
				(node->plane_designator & LONG_MAX);

			near_hit |= collision_bsp_test_pill_new_recursive(
				data,
				BSP_FLAGGED_INDEX(node->children[front]),
				far_t,
				t1);

			return near_hit;
		}

		node_index = BSP_FLAGGED_INDEX(node->children[reaches_front]);
	}

	if (node_index == NONE && data->last_plane_designator != NONE)
	{
		real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->bsp3d.planes,
			data->last_plane_designator & LONG_MAX,
			real_plane3d);

		*data->t = t0;
		if (data->last_plane_designator & LONG_MIN)
		{
			negate_vector3d(&plane->n, data->normal);
		}
		else
		{
			*data->normal = plane->n;
		}

		return TRUE;
	}

	return FALSE;
}

static void bsp2d_test_sphere_recursive(
	struct collision_bsp_test_sphere_context *data,
	long child_index)
{
	while (!(child_index & LONG_MIN))
	{
		struct bsp2d_node const *node = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->bsp2d.nodes,
			child_index,
			struct bsp2d_node);
		real distance = COLLISION_BSP_PLANE2D_DISTANCE(&node->plane, &data->center2d);
		boolean reaches_first_child = distance <= data->radius;
		boolean reaches_second_child = distance >= -data->radius;

		if (reaches_first_child)
			bsp2d_test_sphere_recursive(data, node->child_indices[0]);
		if (!reaches_second_child)
			return;

		child_index = node->child_indices[1];
	}

#ifdef HALO_N64
	n64_surface_test_sphere(data, child_index & LONG_MAX, NONE);
#else
	collision_surface_test_sphere(data, child_index & LONG_MAX);
#endif

	return;
}

static long collision_leaf_test_vector(
	struct collision_bsp const *bsp,
	short breakable_surface_count,
	byte const *breakable_surface_flags,
	real_point3d const *point,
	real_vector3d const *vector,
	long leaf_index,
	long plane_index,
	real t,
	boolean test_surface)
{
	struct collision_leaf const *leaf = TAG_BLOCK_GET_ELEMENT(
		&bsp->leaves,
		leaf_index,
		struct collision_leaf);
	long reference_index;

	for (
		reference_index = leaf->first_bsp2d_reference_index;
		reference_index <
			leaf->first_bsp2d_reference_index + leaf->bsp2d_reference_count;
		reference_index++)
	{
		struct bsp2d_reference const *reference = TAG_BLOCK_GET_ELEMENT(
			&bsp->bsp2d_references,
			reference_index,
			struct bsp2d_reference);

		if ((BSP_FLAGGED_INDEX(reference->plane_designator) & LONG_MAX) == plane_index)
		{
			real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(
				&bsp->bsp3d.planes,
				plane_index,
				real_plane3d);
			real absolute_i = fabs(plane->n.i);
			real absolute_j = fabs(plane->n.j);
			real absolute_k = fabs(plane->n.k);
			short projection;
			boolean projection_sign;
			real_point3d hit_point;
			real_point2d point2d;
			long surface_index;

			if (absolute_k >= absolute_j && absolute_k >= absolute_i)
				projection = _z;
			else
				projection = absolute_j >= absolute_i ? _y : _x;
			projection_sign =
				projection_sign_from_vector3d(&plane->n, projection) !=
				(BSP_FLAGGED_INDEX(reference->plane_designator) & LONG_MIN ? TRUE : FALSE);
			hit_point.x = vector->i*t + point->x;
			hit_point.y = vector->j*t + point->y;
			hit_point.z = vector->k*t + point->z;
			project_point3d(&hit_point, projection, projection_sign, &point2d);
			surface_index = bsp2d_test_point(
				&bsp->bsp2d.nodes,
				&point2d,
				BSP_FLAGGED_INDEX(reference->root_index));
			if (!test_surface ||
				collision_surface_test_point(
					bsp,
					breakable_surface_count,
					breakable_surface_flags,
					surface_index,
					projection,
					projection_sign,
					&point2d))
			{
				return surface_index;
			}
		}
	}

	return NONE;
}

static boolean pill_test_vector(
	real_point3d const *base,
	real_vector3d const *edge,
	real radius,
	real_point3d const *point,
	real_vector3d const *vector,
	real *t,
	real *edge_t)
{
	real_vector3d delta;
	real edge_length_squared;
	real edge_dot_vector;
	real vector_length_squared;
	real denominator;
	real delta_dot_edge;
	real delta_dot_vector;
	real linear_coefficient;
	real constant_coefficient;
	real discriminant;
	real root;
	real inverse;
	real t0;
	real t1;
	real hit_t;
	real edge_projection;

	vector_from_points3d(base, point, &delta);
	edge_length_squared = magnitude_squared3d(edge);
	edge_dot_vector = dot_product3d(edge, vector);
	vector_length_squared = magnitude_squared3d(vector);
	denominator = vector_length_squared*edge_length_squared -
		edge_dot_vector*edge_dot_vector;
	if (denominator != 0.f)
	{
		delta_dot_edge = dot_product3d(&delta, edge);
		delta_dot_vector = dot_product3d(&delta, vector);
		linear_coefficient = delta_dot_edge*edge_dot_vector -
			delta_dot_vector*edge_length_squared;
		constant_coefficient =
			(magnitude_squared3d(&delta) - radius*radius)*edge_length_squared -
			delta_dot_edge*delta_dot_edge;
		discriminant = linear_coefficient*linear_coefficient -
			constant_coefficient*denominator;
		if (discriminant >= 0.f)
		{
			root = square_root(discriminant);
			inverse = 1.f/denominator;
			t0 = -((root + linear_coefficient)*inverse);
			if (t0 <= 1.f)
			{
				t1 = -((linear_coefficient - root)*inverse);
				if (t1 >= 0.f)
				{
					hit_t = FLOOR(t0, 0.f);
					edge_projection = edge_dot_vector*hit_t + delta_dot_edge;
					if (edge_projection < 0.f)
					{
						if (sphere_test_vector(base, radius, point, vector, t))
						{
							*edge_t = 0.f;
							return TRUE;
						}
					}
					else if (edge_projection > edge_length_squared)
					{
						real_point3d end;

						end.x = base->x + edge->i;
						end.y = base->y + edge->j;
						end.z = base->z + edge->k;
						if (sphere_test_vector(&end, radius, point, vector, t))
						{
							*edge_t = 1.f;
							return TRUE;
						}
					}
					else
					{
						*t = hit_t;
						*edge_t = edge_projection/edge_length_squared;
						return TRUE;
					}
				}
			}
		}
	}

	return FALSE;
}

static void bsp3d_test_sphere_recursive(
	struct collision_bsp_test_sphere_context *data,
	long node_index)
{
	while (!(node_index & LONG_MIN))
	{
		struct bsp3d_node const *node = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->bsp3d.nodes,
			node_index,
			struct bsp3d_node);
		real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->bsp3d.planes,
			node->plane_designator,
			real_plane3d);
		real distance = COLLISION_BSP_PLANE3D_DISTANCE(plane, data->center);
		boolean reaches_second_child = distance < data->radius;
		boolean child_index = distance > -data->radius;

		if (child_index && reaches_second_child)
		{
			match_assert(
				"c:\\halo\\SOURCE\\physics\\collision_bsp.c",
				0x206,
				data->stack_depth>=0 && data->stack_depth<MAXIMUM_BSP3D_DEPTH);
			data->plane_stack[data->stack_depth++] =
				node->plane_designator | LONG_MIN;
			bsp3d_test_sphere_recursive(data, BSP_FLAGGED_INDEX(node->children[0]));

			data->stack_depth--;
			match_assert(
				"c:\\halo\\SOURCE\\physics\\collision_bsp.c",
				0x210,
				data->stack_depth>=0 && data->stack_depth<MAXIMUM_BSP3D_DEPTH);
			data->plane_stack[data->stack_depth++] =
				node->plane_designator & LONG_MAX;
			bsp3d_test_sphere_recursive(data, BSP_FLAGGED_INDEX(node->children[1]));
			data->stack_depth--;

			return;
		}

		node_index = BSP_FLAGGED_INDEX(node->children[child_index]);
	}

	if (node_index != NONE)
	{
		long leaf_index = node_index & LONG_MAX;
		struct collision_leaf const *leaf = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->leaves,
			leaf_index,
			struct collision_leaf);
		long reference_index;

		if (data->result->leaf_count < 256)
		{
			data->result->leaf_indices[data->result->leaf_count] = leaf_index;
			data->result->leaf_count++;
		}
#ifdef HALO_N64
		else if (n64_sphere_test_more_leaves)
		{
			n64_sphere_test_more_leaves(leaf_index);
		}
#endif

		for (
			reference_index = leaf->first_bsp2d_reference_index;
			reference_index <
				leaf->first_bsp2d_reference_index + leaf->bsp2d_reference_count;
			reference_index++)
		{
			struct bsp2d_reference const *reference = TAG_BLOCK_GET_ELEMENT(
				&data->bsp->bsp2d_references,
				reference_index,
				struct bsp2d_reference);
			/* (read once: compared with every plane on the way here) */
			long const plane_designator = BSP_FLAGGED_INDEX(reference->plane_designator);
			short stack_index;
#ifdef HALO_N64
			long root_index = BSP_FLAGGED_INDEX(reference->root_index);

			data->reference_plane = plane_designator;
			if ((root_index & LONG_MIN) && n64_surface_known(data, root_index & LONG_MAX))
				continue;
#endif

			for (stack_index = 0; stack_index < data->stack_depth; stack_index++)
			{
				if (data->plane_stack[stack_index] == plane_designator)
				{
#ifdef HALO_N64
					/* (a single surface: no walk in its plane, and mostly
					no need of the center there) */
					if (root_index & LONG_MIN)
					{
						n64_surface_test_sphere(data, root_index & LONG_MAX, plane_designator);
						break;
					}
					n64_project_sphere(data, plane_designator);
#else
					real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(
						&data->bsp->bsp3d.planes,
						plane_designator & LONG_MAX,
						real_plane3d);
					real plane_distance = -COLLISION_BSP_PLANE3D_DISTANCE(plane, data->center);
					real_point3d projected_center;
					real absolute_i;
					real absolute_j;
					real absolute_k;
					short projection;

					projected_center.x =
						plane->n.i * plane_distance + data->center->x;
					projected_center.y =
						plane->n.j * plane_distance + data->center->y;
					projected_center.z =
						plane->n.k * plane_distance + data->center->z;
					absolute_i = fabs(plane->n.i);
					absolute_j = fabs(plane->n.j);
					absolute_k = fabs(plane->n.k);
					if (absolute_k >= absolute_j && absolute_k >= absolute_i)
						projection = _z;
					else
						projection = absolute_j >= absolute_i ? _y : _x;
					data->projection_axis = projection;
					data->projection_sign =
						projection_sign_from_vector3d(&plane->n, projection) !=
						(plane_designator & LONG_MIN ? TRUE : FALSE);
					project_point3d(
						&projected_center,
						data->projection_axis,
						data->projection_sign,
						&data->center2d);
#endif
					bsp2d_test_sphere_recursive(data, BSP_FLAGGED_INDEX(reference->root_index));
					break;
				}
			}
		}
	}

	return;
}

#ifdef HALO_N64
/* a plane that the ray crosses: the far side is looked at after the near one */
struct n64_vector_step
{
	long far_index;
	long plane_index;
	real t;
	real t1;
};

enum
{
	N64_VECTOR_STEPS = 32, /* (at most 15 waited in random rays on the deepest maps; a full list calls itself) */
};

/* the leaf's surface that the ray goes through at t, in the last plane crossed */
static __attribute__((noinline)) boolean n64_leaf_test_vector(
	struct collision_bsp_test_vector_context *data,
	long test_leaf_index,
	real t,
	boolean test_surface)
{
	long surface_index = collision_leaf_test_vector(
		data->bsp,
		data->breakable_surface_count,
		data->breakable_surface_flags,
		data->point,
		data->vector,
		test_leaf_index,
		data->last_plane_index,
		t,
		test_surface);

	if (surface_index != NONE)
	{
		struct collision_surface const *surface = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->surfaces,
			surface_index,
			struct collision_surface);

		if ((!TEST_FLAG(surface->flags, _collision_surface_invisible_bit) ||
				!TEST_FLAG(data->flags, _collision_test_ignore_invisible_surfaces_bit)) &&
			(!TEST_FLAG(surface->flags, _collision_surface_breakable_bit) ||
				!TEST_FLAG(data->flags, _collision_test_ignore_breakable_surfaces_bit)))
		{
			data->result->t = t;
			data->result->plane = TAG_BLOCK_GET_ELEMENT(
				&data->bsp->bsp3d.planes,
				data->last_plane_index,
				real_plane3d);
			data->result->surface_index = surface_index;
			data->result->plane_designator = surface->plane_designator;
			data->result->flags = surface->flags;
			data->result->breakable_surface_index =
				surface->breakable_surface_index;
			data->result->material_index = surface->material_index;

			return TRUE;
		}
	}

	return FALSE;
}

/* The walk of a ray, without a call of its own at each plane that it crosses:
the far sides wait in a list. The nodes, planes, leaves and surfaces are those of
the walk below, in its order, with its numbers.

Most planes are farther from the ray's start than the ray is long. Both ends are
then on the start's side (the ray's part along the normal is no longer than the
ray, but for rounding and a normal a little longer than 1: the 1/16), and the
start's distance alone says which. */
static __attribute__((hot, optimize("O2"))) boolean collision_bsp_test_vector_recursive(
	struct collision_bsp_test_vector_context *data,
	long node_index,
	real t0,
	real t1)
{
	struct n64_vector_step steps[N64_VECTOR_STEPS];
	struct n64_vector_step *step = steps;
	struct bsp3d_node const *nodes = data->bsp->bsp3d.nodes.address;
	real_plane3d const *planes = data->bsp->bsp3d.planes.address;
	struct collision_leaf const *leaves = data->bsp->leaves.address;
	struct collision_bsp_test_vector_result *result = data->result;
	unsigned long const flags = data->flags;
	real const x = data->point->x;
	real const y = data->point->y;
	real const z = data->point->z;
	real const i = data->vector->i;
	real const j = data->vector->j;
	real const k = data->vector->k;
	real const reach = square_root(i*i + j*j + k*k)*t1*1.0625f + 1.0e-12f;

	while (TRUE)
	{
		long leaf_index = NONE;
		byte contents = _contents_solid;
		boolean test_surface = FALSE;
		long test_leaf_index = NONE;

		while (!(node_index & LONG_MIN))
		{
			struct bsp3d_node const *node = &nodes[node_index];
			real_plane3d const *plane = &planes[node->plane_designator];
			real distance = x*plane->n.i + y*plane->n.j + z*plane->n.k - plane->d;
			boolean child;

			if (distance > reach)
			{
				child = 1;
			}
			else if (distance < -reach)
			{
				child = 0;
			}
			else
			{
				real dot = i*plane->n.i + j*plane->n.j + k*plane->n.k;
				real distance0 = dot*t0 + distance;
				real distance1 = dot*t1 + distance;
				boolean reaches_back = distance0 < 0.f || distance1 < 0.f;

				child = distance0 >= 0.f || distance1 >= 0.f;
				if (reaches_back && child)
				{
					boolean front = dot > 0.f;
					real t = -(distance/dot);

					if (step == steps + N64_VECTOR_STEPS)
					{
						/* (no room: as the walk below) */
						if (collision_bsp_test_vector_recursive(
							data,
							BSP_FLAGGED_INDEX(node->children[!front]),
							t0,
							t))
						{
							return TRUE;
						}
						if (result->t <= t)
							goto back;
						data->last_plane_index = node->plane_designator;
						t0 = t;
						child = front;
					}
					else
					{
						step->far_index = BSP_FLAGGED_INDEX(node->children[front]);
						step->plane_index = node->plane_designator;
						step->t = t;
						step->t1 = t1;
						step++;
						t1 = t;
						child = !front;
					}
				}
			}
			node_index = BSP_FLAGGED_INDEX(node->children[child]);
		}

		if (node_index != NONE)
		{
			leaf_index = node_index & LONG_MAX;
			contents = TEST_FLAG(leaves[leaf_index].flags, _collision_leaf_contains_two_sided_bit) ?
				_contents_semi_empty : _contents_empty;
		}
		if (TEST_FLAG(flags, _collision_test_front_facing_surfaces_bit) &&
			(data->last_contents == _contents_empty ||
				data->last_contents == _contents_semi_empty) &&
			contents == _contents_solid)
		{
			test_leaf_index = data->last_leaf_index;
		}
		else if (TEST_FLAG(flags, _collision_test_back_facing_surfaces_bit) &&
			data->last_contents == _contents_solid &&
			(contents == _contents_empty || contents == _contents_semi_empty))
		{
			test_leaf_index = leaf_index;
		}
		else if (!TEST_FLAG(flags, _collision_test_ignore_two_sided_surfaces_bit) &&
			data->last_contents == _contents_semi_empty &&
			contents == _contents_semi_empty)
		{
			test_leaf_index =
				TEST_FLAG(flags, _collision_test_front_facing_surfaces_bit) ?
				data->last_leaf_index : leaf_index;
			test_surface = TRUE;
		}
		if (test_leaf_index != NONE &&
			n64_leaf_test_vector(data, test_leaf_index, t0, test_surface))
		{
			return TRUE;
		}

		if (leaf_index != NONE)
		{
			if (result->leaf_count < 256)
			{
				result->leaf_indices[result->leaf_count] = leaf_index;
				result->leaf_count++;
			}
			else
			{
				result->leaf_indices[255] = leaf_index;
			}
		}
		data->last_leaf_index = leaf_index;
		data->last_contents = contents;

back:
		do
		{
			if (step == steps)
				return FALSE;
			step--;
		}
		while (result->t <= step->t);
		data->last_plane_index = step->plane_index;
		node_index = step->far_index;
		t0 = step->t;
		t1 = step->t1;
	}
}
#else
static boolean collision_bsp_test_vector_recursive(
	struct collision_bsp_test_vector_context *data,
	long node_index,
	real t0,
	real t1)
{
	if (!(node_index & LONG_MIN))
	{
		struct bsp3d_node const *node = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->bsp3d.nodes,
			node_index,
			struct bsp3d_node);
		real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->bsp3d.planes,
			node->plane_designator,
			real_plane3d);
		real distance = COLLISION_BSP_PLANE3D_DISTANCE(plane, data->point);
		real dot = COLLISION_BSP_DOT_PRODUCT3D(data->vector, &plane->n);
		real distance0 = dot*t0 + distance;
		real distance1 = dot*t1 + distance;
		boolean reaches_back = distance0 < 0.f || distance1 < 0.f;
		boolean reaches_front = distance0 >= 0.f || distance1 >= 0.f;

		if (reaches_back && reaches_front)
		{
			boolean front = dot > 0.f;
			real t = -(distance/dot);

			if (collision_bsp_test_vector_recursive(
				data,
				BSP_FLAGGED_INDEX(node->children[!front]),
				t0,
				t))
			{
				return TRUE;
			}
			if (data->result->t <= t)
			{
				return FALSE;
			}
			data->last_plane_index = node->plane_designator;
			if (collision_bsp_test_vector_recursive(
				data,
				BSP_FLAGGED_INDEX(node->children[front]),
				t,
				t1))
			{
				return TRUE;
			}
		}
		else if (collision_bsp_test_vector_recursive(
			data,
			BSP_FLAGGED_INDEX(node->children[reaches_front]),
			t0,
			t1))
		{
			return TRUE;
		}
	}
	else
	{
		long leaf_index = NONE;
		byte contents = _contents_solid;
		boolean test_surface = FALSE;
		long test_leaf_index;

		if (node_index != NONE)
		{
			leaf_index = node_index & LONG_MAX;
			contents = TEST_FLAG(
				TAG_BLOCK_GET_ELEMENT(
					&data->bsp->leaves,
					leaf_index,
					struct collision_leaf)->flags,
				_collision_leaf_contains_two_sided_bit) ?
				_contents_semi_empty : _contents_empty;
		}

		if (TEST_FLAG(data->flags, _collision_test_front_facing_surfaces_bit) &&
			(data->last_contents == _contents_empty ||
				data->last_contents == _contents_semi_empty) &&
			contents == _contents_solid)
		{
			test_leaf_index = data->last_leaf_index;
		}
		else if (TEST_FLAG(data->flags, _collision_test_back_facing_surfaces_bit) &&
			data->last_contents == _contents_solid &&
			(contents == _contents_empty || contents == _contents_semi_empty))
		{
			test_leaf_index = leaf_index;
		}
		else if (!TEST_FLAG(data->flags, _collision_test_ignore_two_sided_surfaces_bit) &&
			data->last_contents == _contents_semi_empty &&
			contents == _contents_semi_empty)
		{
			test_leaf_index =
				TEST_FLAG(data->flags, _collision_test_front_facing_surfaces_bit) ?
				data->last_leaf_index : leaf_index;
			test_surface = TRUE;
		}
		else
		{
			test_leaf_index = NONE;
		}

		if (test_leaf_index != NONE)
		{
			long surface_index = collision_leaf_test_vector(
				data->bsp,
				data->breakable_surface_count,
				data->breakable_surface_flags,
				data->point,
				data->vector,
				test_leaf_index,
				data->last_plane_index,
				t0,
				test_surface);

			if (surface_index != NONE)
			{
				struct collision_surface const *surface = TAG_BLOCK_GET_ELEMENT(
					&data->bsp->surfaces,
					surface_index,
					struct collision_surface);

				if ((!TEST_FLAG(surface->flags, _collision_surface_invisible_bit) ||
						!TEST_FLAG(data->flags, _collision_test_ignore_invisible_surfaces_bit)) &&
					(!TEST_FLAG(surface->flags, _collision_surface_breakable_bit) ||
						!TEST_FLAG(data->flags, _collision_test_ignore_breakable_surfaces_bit)))
				{
					data->result->t = t0;
					data->result->plane = TAG_BLOCK_GET_ELEMENT(
						&data->bsp->bsp3d.planes,
						data->last_plane_index,
						real_plane3d);
					data->result->surface_index = surface_index;
					data->result->plane_designator = surface->plane_designator;
					data->result->flags = surface->flags;
					data->result->breakable_surface_index =
						surface->breakable_surface_index;
					data->result->material_index = surface->material_index;

					return TRUE;
				}
			}
		}

		if (leaf_index != NONE)
		{
			if (data->result->leaf_count < 256)
			{
				data->result->leaf_indices[data->result->leaf_count] = leaf_index;
				data->result->leaf_count++;
			}
			else
			{
				data->result->leaf_indices[255] = leaf_index;
			}
		}
		data->last_leaf_index = leaf_index;
		data->last_contents = contents;
	}

	return FALSE;
}
#endif

static boolean collision_surface_test_pill(
	struct collision_bsp_test_pill_context *data,
	long surface_index)
{
	boolean hit = FALSE;
	struct collision_surface const *surface = TAG_BLOCK_GET_ELEMENT(
		&data->bsp->surfaces,
		surface_index,
		struct collision_surface);
	long edge_index = surface->first_edge_index;

	do
	{
		struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->edges,
			edge_index,
			struct collision_edge);
		boolean const reverse = edge->surface_indices[1] == surface_index;
		struct collision_vertex const *vertex0 = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->vertices,
			edge->vertex_indices[reverse],
			struct collision_vertex);
		struct collision_vertex const *vertex1 = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->vertices,
			edge->vertex_indices[!reverse],
			struct collision_vertex);
		real_vector3d edge_vector;
		real t;
		real edge_t;

		vector_from_points3d(&vertex0->point, &vertex1->point, &edge_vector);
		if (pill_test_vector(
				&vertex0->point,
				&edge_vector,
				data->radius,
				data->point,
				data->vector,
				&t,
				&edge_t) &&
			data->result->t > t)
		{
			real_point3d edge_point;
			real_point3d pill_point;

			data->result->t = t;
			edge_point.x = edge_vector.i*edge_t + vertex0->point.x;
			edge_point.y = edge_vector.j*edge_t + vertex0->point.y;
			edge_point.z = edge_vector.k*edge_t + vertex0->point.z;
			pill_point.x = data->vector->i*t + data->point->x;
			pill_point.y = data->vector->j*t + data->point->y;
			pill_point.z = data->vector->k*t + data->point->z;
			vector_from_points3d(&edge_point, &pill_point, &data->result->plane.n);
			{
				real_vector3d *normal = &data->result->plane.n;
				real magnitude = square_root(
					normal->i*normal->i +
					normal->j*normal->j +
					normal->k*normal->k);

				if (!(_real_epsilon > fabs(magnitude)))
				{
					real inverse_magnitude = 1.f/magnitude;

					normal->i = inverse_magnitude*normal->i;
					normal->j = inverse_magnitude*normal->j;
					normal->k = inverse_magnitude*normal->k;
				}
			}
			data->result->plane.d = REAL_MAX;
			data->result->surface_index = surface_index;
			data->result->material_index = surface->material_index;
			hit = TRUE;
		}

		edge_index = edge->edge_indices[reverse];
	}
	while (edge_index != surface->first_edge_index);

	return hit;
}

static boolean bsp2d_test_pill_recursive(
	struct collision_bsp_test_pill_context *data,
	long child_index)
{
	boolean hit = FALSE;

	if (!(child_index & LONG_MIN))
	{
		struct bsp2d_node const *node = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->bsp2d.nodes,
			child_index,
			struct bsp2d_node);
		real distance0 = plane2d_distance_to_point(&node->plane, &data->point2d);
		real distance1 =
			node->plane.n.i*data->vector2d.i +
			node->plane.n.j*data->vector2d.j +
			distance0;
		boolean reaches_back =
			distance0 <= data->radius + BSP2D_TEST_PILL_EPSILON ||
			distance1 <= data->radius + BSP2D_TEST_PILL_EPSILON;
		boolean reaches_front =
			distance0 >= -data->radius - BSP2D_TEST_PILL_EPSILON ||
			distance1 >= -data->radius - BSP2D_TEST_PILL_EPSILON;

		if ((reaches_back &&
				bsp2d_test_pill_recursive(data, node->child_indices[0])) ||
			(reaches_front &&
				bsp2d_test_pill_recursive(data, node->child_indices[1])))
		{
			hit = TRUE;
		}
	}
	else if (collision_surface_test_pill(data, child_index & LONG_MAX))
	{
		hit = TRUE;
	}

	return hit;
}

static boolean bsp3d_test_pill_recursive(
	struct collision_bsp_test_pill_context *data,
	long node_index)
{
	boolean hit = FALSE;

	if (!(node_index & LONG_MIN))
	{
		struct bsp3d_node const *node = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->bsp3d.nodes,
			node_index,
			struct bsp3d_node);
		real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->bsp3d.planes,
			node->plane_designator,
			real_plane3d);
		real distance0 = plane3d_distance_to_point(plane, data->point);
		real dot = dot_product3d(data->vector, &plane->n);
		real distance1 = dot + distance0;
		boolean reaches_back =
			distance0 <= data->radius + BSP3D_TEST_PILL_EPSILON ||
			distance1 <= data->radius + BSP3D_TEST_PILL_EPSILON;
		boolean reaches_front =
			distance0 >= -data->radius - BSP3D_TEST_PILL_EPSILON ||
			distance1 >= -data->radius - BSP3D_TEST_PILL_EPSILON;

		if (reaches_back && reaches_front)
		{
			boolean front = dot > 0.f;

			match_assert(
				"c:\\halo\\SOURCE\\physics\\collision_bsp.c",
				0x498,
				data->stack_depth>=0 && data->stack_depth<MAXIMUM_BSP3D_DEPTH);
			data->plane_stack[data->stack_depth++] = front ?
				(node->plane_designator | LONG_MIN) :
				(node->plane_designator & LONG_MAX);
			if (bsp3d_test_pill_recursive(data, BSP_FLAGGED_INDEX(node->children[!front])))
			{
				hit = TRUE;
			}
			data->stack_depth--;
			if (bsp3d_test_pill_recursive(data, BSP_FLAGGED_INDEX(node->children[front])))
			{
				hit = TRUE;
			}
		}
		else if (bsp3d_test_pill_recursive(data, BSP_FLAGGED_INDEX(node->children[reaches_front])))
		{
			hit = TRUE;
		}
	}
	else if (node_index != NONE)
	{
		long leaf_index = node_index & LONG_MAX;
		struct collision_leaf const *leaf = TAG_BLOCK_GET_ELEMENT(
			&data->bsp->leaves,
			leaf_index,
			struct collision_leaf);
		long reference_index;

		for (
			reference_index = leaf->first_bsp2d_reference_index;
			reference_index <
				leaf->first_bsp2d_reference_index + leaf->bsp2d_reference_count;
			reference_index++)
		{
			struct bsp2d_reference const *reference = TAG_BLOCK_GET_ELEMENT(
				&data->bsp->bsp2d_references,
				reference_index,
				struct bsp2d_reference);
			/* (read once: compared with every plane on the way here) */
			long const plane_designator = BSP_FLAGGED_INDEX(reference->plane_designator);
			short stack_index;

			for (stack_index = 0; stack_index < data->stack_depth; stack_index++)
			{
				if (data->plane_stack[stack_index] == plane_designator)
				{
					real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(
						&data->bsp->bsp3d.planes,
						plane_designator & LONG_MAX,
						real_plane3d);
					real distance0 = plane3d_distance_to_point(plane, data->point);
					real dot = dot_product3d(data->vector, &plane->n);
					real t = 0.f;

					if (dot != 0.f)
					{
						real inverse = 1.f/dot;

						t = -(inverse*distance0) - fabs(inverse)*data->radius;
						t = PIN(t, 0.f, 1.f);
					}

					if (data->result->t > t)
					{
						real absolute_i = fabs(plane->n.i);
						real absolute_j = fabs(plane->n.j);
						real absolute_k = fabs(plane->n.k);
						short projection;
						real_point3d pill_point;
						real plane_distance;
						real_point2d point2d;
						long surface_index;
						real_point3d start_point;
						real_point3d sweep_point;
						real negative_distance;
						real negative_dot;

						if (absolute_k >= absolute_j && absolute_k >= absolute_i)
							projection = _z;
						else
							projection = absolute_j >= absolute_i ? _y : _x;
						data->projection_axis = projection;
						data->projection_sign =
							projection_sign_from_vector3d(&plane->n, projection) !=
							(plane_designator & LONG_MIN ? TRUE : FALSE);
						pill_point.x = data->vector->i*t + data->point->x;
						pill_point.y = data->vector->j*t + data->point->y;
						pill_point.z = data->vector->k*t + data->point->z;
						plane_distance = -plane3d_distance_to_point(plane, &pill_point);
						pill_point.x = plane->n.i*plane_distance + pill_point.x;
						pill_point.y = plane->n.j*plane_distance + pill_point.y;
						pill_point.z = plane->n.k*plane_distance + pill_point.z;
						project_point3d(
							&pill_point,
							data->projection_axis,
							data->projection_sign,
							&point2d);
						surface_index = bsp2d_test_point(
							&data->bsp->bsp2d.nodes,
							&point2d,
							BSP_FLAGGED_INDEX(reference->root_index));
						if (collision_surface_test_point(
							data->bsp,
							0,
							NULL,
							surface_index,
							data->projection_axis,
							data->projection_sign,
							&point2d))
						{
							struct collision_surface const *surface = TAG_BLOCK_GET_ELEMENT(
								&data->bsp->surfaces,
								surface_index,
								struct collision_surface);

							data->result->t = t;
							if (plane_designator & LONG_MIN)
							{
								real_plane3d *result_plane = &data->result->plane;

								result_plane->n.i = -plane->n.i;
								result_plane->n.j = -plane->n.j;
								result_plane->n.k = -plane->n.k;
								result_plane->d = -plane->d;
							}
							else
							{
								data->result->plane = *plane;
							}
							data->result->surface_index = surface_index;
							data->result->material_index = surface->material_index;
							hit = TRUE;
						}

						negative_distance = -distance0;
						start_point.x = plane->n.i*negative_distance + data->point->x;
						start_point.y = plane->n.j*negative_distance + data->point->y;
						start_point.z = plane->n.k*negative_distance + data->point->z;
						project_point3d(
							&start_point,
							data->projection_axis,
							data->projection_sign,
							&data->point2d);
						negative_dot = -dot;
						sweep_point.x = plane->n.i*negative_dot + data->vector->i;
						sweep_point.y = plane->n.j*negative_dot + data->vector->j;
						sweep_point.z = plane->n.k*negative_dot + data->vector->k;
						project_point3d(
							&sweep_point,
							data->projection_axis,
							data->projection_sign,
							(real_point2d *)&data->vector2d);
						if (bsp2d_test_pill_recursive(data, BSP_FLAGGED_INDEX(reference->root_index)))
						{
							hit = TRUE;
						}
					}

					break;
				}
			}
		}

		if (data->result->leaf_count < 256)
		{
			data->result->leaf_indices[data->result->leaf_count] = leaf_index;
			data->result->leaf_count++;
		}
		else
		{
			data->result->leaf_indices[255] = leaf_index;
		}
	}

	return hit;
}

#ifdef HALO_N64
/* The queries of one tick of a falling body's relaxation, about 72 rays and 30
spheres, all stay in a small sphere, and each walked the level's BSP from its
root, over the same nodes.

The near BSP has the part of the level's 3D nodes that such queries can tell
apart. A node with the whole sphere on one side of its plane, by more than a
query's own rounding, is left out: every query inside the sphere takes that one
child and does nothing else there. The other nodes are copied in the same
order. Their planes, and the leaves under them, are the level's own. So the
walks above find the same leaves and surfaces in the same order.

A query not wholly inside the sphere walks the level's BSP as before, and so
do all when the copy has no room. */
static struct n64_near_bsp *n64_near_bsp;

/* copies what is under a node; returns its index in the copy, or the leaf, as
a node's child has it */
static long n64_near_bsp_add(
	struct n64_near_bsp *near_bsp,
	long node_index)
{
	while (!(node_index & LONG_MIN))
	{
		struct bsp3d_node const *node = TAG_BLOCK_GET_ELEMENT(
			&global_collision_bsp->bsp3d.nodes,
			node_index,
			struct bsp3d_node);
		real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(
			&global_collision_bsp->bsp3d.planes,
			node->plane_designator,
			real_plane3d);
		real distance =
			near_bsp->center.x*plane->n.i +
			near_bsp->center.y*plane->n.j +
			near_bsp->center.z*plane->n.k - plane->d;
		/* (a normal can be a little longer than 1) */
		real length_squared =
			plane->n.i*plane->n.i + plane->n.j*plane->n.j + plane->n.k*plane->n.k;
		real reach = MAX(length_squared, 1.0f)*near_bsp->radius + near_bsp->slop;

		if (distance > reach)
		{
			node_index = BSP_FLAGGED_INDEX(node->children[1]);
		}
		else if (distance < -reach)
		{
			node_index = BSP_FLAGGED_INDEX(node->children[0]);
		}
		else
		{
			long near_index = near_bsp->node_count;
			short child;

			if (near_index == MAXIMUM_N64_NEAR_BSP_NODES)
			{
				near_bsp->full = TRUE;
				return NONE;
			}
			near_bsp->node_count++;
			near_bsp->nodes[near_index].plane_designator = node->plane_designator;
			for (child = 0; child < 2; child++)
			{
				long child_index = n64_near_bsp_add(near_bsp, BSP_FLAGGED_INDEX(node->children[child]));

				near_bsp->nodes[near_index].children[child] = BSP_CHILD_FROM_INDEX(child_index);
				if (near_bsp->full)
					return NONE;
			}

			return near_index;
		}
	}

	return node_index;
}

void n64_near_bsp_begin(
	struct n64_near_bsp *near_bsp,
	real_point3d const *center,
	real radius)
{
	real extent = ABS(center->x) + ABS(center->y) + ABS(center->z) + radius;

	near_bsp->center = *center;
	near_bsp->radius = radius;
	/* (a query's rounding grows with the coordinates) */
	near_bsp->slop = 0.015625f + extent*(1.0f/8192.0f);
	near_bsp->node_count = 0;
	near_bsp->full = FALSE;
	/* (a sphere wholly in one leaf has no node to begin at: no copy; and
	none so far out that a query's products might not stay finite) */
	if (extent <= 65536.0f &&
		!(n64_near_bsp_add(near_bsp, 0) & LONG_MIN) &&
		!near_bsp->full)
	{
		near_bsp->bsp = *global_collision_bsp;
		near_bsp->bsp.bsp3d.nodes.address = near_bsp->nodes;
		n64_near_bsp = near_bsp;
	}
}

void n64_near_bsp_end(
	void)
{
	n64_near_bsp = NULL;
}

/* the BSP for a query of a sphere: the near one where the sphere lies wholly
inside its own, or the level's */
struct collision_bsp const *n64_near_bsp_for_sphere(
	real_point3d const *center,
	real radius)
{
	if (n64_near_bsp)
	{
		real room = n64_near_bsp->radius - radius;

		if (room >= 0.0f && distance_squared3d(center, &n64_near_bsp->center) <= room*room)
			return &n64_near_bsp->bsp;
	}

	return global_collision_bsp;
}

/* the BSP for a query of a ray, in the same way */
struct collision_bsp const *n64_near_bsp_for_vector(
	real_point3d const *point,
	real_vector3d const *vector)
{
	struct collision_bsp const *bsp = n64_near_bsp_for_sphere(point, 0.0f);

	if (bsp != global_collision_bsp)
	{
		real_point3d end;

		end.x = point->x + vector->i;
		end.y = point->y + vector->j;
		end.z = point->z + vector->k;
		bsp = n64_near_bsp_for_sphere(&end, 0.0f);
	}

	return bsp;
}
#endif
