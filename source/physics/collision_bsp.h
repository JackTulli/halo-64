/*
COLLISION_BSP.H

header included in hcex build.
*/

#ifndef __COLLISION_BSP_H
#define __COLLISION_BSP_H
#pragma once

#include "bsp2d.h"
#include "bsp3d.h"

/* ---------- constants */

/* ---------- macros */

/* ---------- structures */

struct collision_bsp_test_vector_result
{
	real t;
	const real_plane3d *plane;
	long surface_index;
	long plane_designator;
	byte flags;
	byte breakable_surface_index;
	short material_index;
	long leaf_count;
	long leaf_indices[256];
};

struct collision_model_test_vector_result
{
	short node_index;
	short region_index;
	short bsp_index;
	struct collision_bsp_test_vector_result bsp_result;
};

struct collision_bsp_test_pill_result
{
	real t;
	real_plane3d plane;
	long surface_index;
	byte flags;
	byte breakable_surface_index;
	short material_index;
	long leaf_count;
	long leaf_indices[256];
};

struct collision_model_test_pill_result
{
	short node_index;
	short region_index;
	short bsp_index;
	struct collision_bsp_test_pill_result bsp_result;
};

struct collision_surface_test_line2d_result
{
	real enter_t;
	long enter_edge_index;
	long enter_surface_index;
	real exit_t;
	long exit_edge_index;
	long exit_surface_index;
};

typedef char collision_surface_test_line2d_result_size_assert[
	sizeof(struct collision_surface_test_line2d_result) == 0x18 ? 1 : -1];
typedef char collision_surface_test_line2d_result_exit_t_offset_assert[
	offsetof(struct collision_surface_test_line2d_result, exit_t) == 0x0C ? 1 : -1];

struct collision_bsp_test_sphere_result
{
	long surface_count;
	long surface_indices[256];
	long edge_count;
	long edge_indices[256];
	long vertex_count;
	long vertex_indices[256];
	long leaf_count;
	long leaf_indices[256];
};

#ifdef HALO_N64
/* The spheres around a vehicle's mass points, tested against the level's BSP in
one walk (collision_bsp.c, n64_sphere_batch_begin). The vehicle's physics step
keeps it until its last tick (physics_update). */
enum
{
	MAXIMUM_N64_BATCH_SPHERES = 32, /* a bit each */
	MAXIMUM_N64_BATCH_LEAVES = 96,
	MAXIMUM_N64_BATCH_SURFACES = 96,
};

struct n64_batch_sphere
{
	real_point3d center;
	real radius;
	long leaf_index; /* the center's */
	real clearance; /* from the center to the nearest plane on the way to its leaf */
};

struct n64_batch_leaf
{
	unsigned long spheres;
	long leaf_index;
};

struct n64_batch_surface
{
	unsigned long asked; /* the spheres tested against it */
	unsigned long spheres; /* those that may hit it */
	long plane_designator;
	long root_index;
};

struct n64_sphere_batch
{
	short sphere_count;
	short current; /* the sphere asked for last */
	short leaf_count;
	short surface_count;
	boolean full;
	/* a ball around them all */
	real_point3d center;
	real reach; /* (with room for rounding) */
	real spread; /* the centers' (with the same room) */
	struct n64_batch_sphere spheres[MAXIMUM_N64_BATCH_SPHERES];
	struct n64_batch_leaf leaves[MAXIMUM_N64_BATCH_LEAVES];
	struct n64_batch_surface surfaces[MAXIMUM_N64_BATCH_SURFACES];
};
#endif

/* ---------- prototypes/COLLISION_BSP.C */

short collision_surface_edge_count(
	struct collision_bsp const *bsp,
	long surface_index);
short collision_surface_polygon(
	struct collision_bsp const *bsp,
	long surface_index,
	real_point3d *points);
real collision_edge_length(
	struct collision_bsp const *bsp,
	long edge_index);
real collision_surface_perimeter(
	struct collision_bsp const *bsp,
	long surface_index);
real collision_surface_area(
	struct collision_bsp const *bsp,
	long surface_index);
real_point3d *collision_surface_project_point2d(
	struct collision_bsp const *bsp,
	long surface_index,
	short projection,
	boolean sign,
	real_point2d const *point,
	real_point3d *result);
boolean collision_surface_find_closest_point2d(
	struct collision_bsp const *bsp,
	long surface_index,
	short projection,
	boolean sign,
	real_point2d const *point,
	real_point2d *result);
boolean collision_surface_test_point2d(
	struct collision_bsp const *bsp,
	long surface_index,
	short projection,
	boolean sign,
	real_point2d const *point);
boolean collision_surface_test_line2d(
	struct collision_bsp const *bsp,
	long surface_index,
	short projection,
	boolean sign,
	real_point2d const *point,
	real_vector2d const *direction,
	struct collision_surface_test_line2d_result *result);
boolean collision_bsp_test_pill_new(
	struct collision_bsp const *bsp,
	short breakable_surface_count,
	byte const *breakable_surface_flags,
	real_point3d const *point,
	real_vector3d const *vector,
	real radius,
	real *t,
	real_vector3d *normal);
boolean collision_bsp_test_pill(
	struct collision_bsp const *bsp,
	real_point3d const *point,
	real_vector3d const *vector,
	real radius,
	real maximum_t,
	struct collision_bsp_test_pill_result *result);
boolean collision_bsp_test_sphere(
	struct collision_bsp const *bsp,
	short breakable_surface_count,
	byte const *breakable_surface_flags,
	real_point3d const *center,
	real radius,
	struct collision_bsp_test_sphere_result *result);
#ifdef HALO_N64
/* Told each leaf that a sphere test reaches past those that its result lists
(collisions.c, n64_pill_cache_fill); NULL: they are dropped, as in Halo.
Where many nearly level surfaces meet in a corner, a level's BSP can have
hundreds of leaves with next to no room in them, and the walk, which tests
the planes one by one, reaches them all from a few steps away. */
extern void (*n64_sphere_test_more_leaves)(long leaf_index);
/* the node of the level's BSP under which a ball lies wholly, with room for
rounding: a query inside the ball can begin there */
long n64_level_node_around(
	real_point3d const *center,
	real radius);
/* collision_bsp_test_vector from that node on */
boolean n64_collision_bsp_test_vector_under(
	long node_index,
	unsigned long flags,
	struct collision_bsp const *bsp,
	short breakable_surface_count,
	byte const *breakable_surface_flags,
	real_point3d const *point,
	real_vector3d const *vector,
	real maximum_t,
	struct collision_bsp_test_vector_result *result);
#endif
boolean collision_bsp_test_vector(
	unsigned long flags,
	struct collision_bsp const *bsp,
	short breakable_surface_count,
	byte const *breakable_surface_flags,
	real_point3d const *point,
	real_vector3d const *vector,
	real maximum_t,
	struct collision_bsp_test_vector_result *result);
#ifdef HALO_N64
void n64_sphere_batch_begin(
	struct n64_sphere_batch *batch,
	short sphere_count);
void n64_sphere_batch_end(
	void);
long n64_level_test_point(
	real_point3d const *point);
void n64_level_points_forget(
	void);
#endif

void render_debug_collision_surface(
	struct collision_bsp *bsp,
	long surface_index,
	real_matrix4x3 const *matrix,
	real_argb_color const *color);

#ifdef HALO_N64
struct n64_near_bsp;
void n64_near_bsp_begin(
	struct n64_near_bsp *near_bsp,
	real_point3d const *center,
	real radius);
void n64_near_bsp_end(
	void);
struct collision_bsp const *n64_near_bsp_for_sphere(
	real_point3d const *center,
	real radius);
struct collision_bsp const *n64_near_bsp_for_vector(
	real_point3d const *point,
	real_vector3d const *vector);
#endif

/* ---------- globals */

/* ---------- public code */

#endif // __COLLISION_BSP_H
