/*
COLLISION_FEATURES.H

header included in hcex build.
*/

#ifndef __COLLISION_FEATURES_H
#define __COLLISION_FEATURES_H
#pragma once

/* ---------- headers */

#include "cseries.h"
#include "math/real_math.h"

/* ---------- constants */

enum
{
	MAXIMUM_COLLISION_FEATURES_PER_TEST = 256,
	MAXIMUM_POINTS_PER_COLLISION_PRISM = 8,
};

enum
{
	_collision_feature_sphere = 0,
	_collision_feature_cylinder,
	_collision_feature_prism,
	NUMBER_OF_COLLISION_FEATURE_TYPES,
};

/* ---------- macros */

/* ---------- structures */

struct collision_feature
{
	long object_index;
	long surface_index;
	byte flags;
	byte breakable_surface_index;
	short material_index;
};

struct collision_sphere
{
	long object_index;
	long surface_index;
	byte flags;
	byte breakable_surface_index;
	short material_index;
	real_point3d center;
	real radius;
};

struct collision_cylinder
{
	long object_index;
	long surface_index;
	byte flags;
	byte breakable_surface_index;
	short material_index;
	real_point3d base;
	real_vector3d height;
	real width;
};

struct collision_prism
{
	long object_index;
	long surface_index;
	byte flags;
	byte breakable_surface_index;
	short material_index;
	real_plane3d plane;
	real height;
	short projection_axis;
	boolean projection_sign;
	byte pad;
	long point_count;
	real_point2d points[MAXIMUM_POINTS_PER_COLLISION_PRISM];
};

struct collision_feature_list
{
	short count[NUMBER_OF_COLLISION_FEATURE_TYPES];
	struct collision_sphere spheres[MAXIMUM_COLLISION_FEATURES_PER_TEST];
	struct collision_cylinder cylinders[MAXIMUM_COLLISION_FEATURES_PER_TEST];
	struct collision_prism prisms[MAXIMUM_COLLISION_FEATURES_PER_TEST];
};

struct collision_plane
{
	real t;
	real_point3d point;
	real_plane3d plane;
	long object_index;
	long surface_index;
	byte flags;
	byte breakable_surface_index;
	short material_index;
};

typedef char collision_feature_size_assert[
	sizeof(struct collision_feature) == 0x0C ? 1 : -1];
typedef char collision_sphere_size_assert[
	sizeof(struct collision_sphere) == 0x1C ? 1 : -1];
typedef char collision_cylinder_size_assert[
	sizeof(struct collision_cylinder) == 0x28 ? 1 : -1];
typedef char collision_prism_size_assert[
	sizeof(struct collision_prism) == 0x68 ? 1 : -1];
typedef char collision_feature_list_spheres_offset_assert[
	offsetof(struct collision_feature_list, spheres) == 0x08 ? 1 : -1];
typedef char collision_feature_list_cylinders_offset_assert[
	offsetof(struct collision_feature_list, cylinders) == 0x1C08 ? 1 : -1];
typedef char collision_feature_list_prisms_offset_assert[
	offsetof(struct collision_feature_list, prisms) == 0x4408 ? 1 : -1];

#ifdef HALO_N64
/* (on the N64: a feature list is 43 KB, and one serves all: collision_fix_pill,
collision_move_pill and n64_collision_test_near (collisions.c), a vehicle
against a biped (physics.c) and the limp body's relaxation
(biped_limp_noodle.c). Each fills it, reads it and gives it back before it
calls anything that could ask for it again: no list stands on the game's
stack, whose size counts on that (n64_main.c, GAME_STACK_SIZE). A take while
it is in use, which would spoil the first one's answer, stops the game with a
text) */
extern struct collision_feature_list collision_shared_features;
struct collision_feature_list *n64_shared_features_take(
	void);
void n64_shared_features_give(
	void);

/* The move that a pill's features are made for (collision_move_pill). A feature
that the move cannot reach is counted, not made: most of those around a pill.
distance: how far from the point the move can come, 0: every feature is made */
struct n64_feature_reach
{
	real_point3d point;
	real distance;
	short left_out[NUMBER_OF_COLLISION_FEATURE_TYPES];
};
extern struct n64_feature_reach n64_feature_reach;

/* a place collision_fix_pill is asked about (collision_features.c) */
enum
{
	MAXIMUM_N64_PLACE_BSPS = 240,
};

/* a point asked about, and where it and the middle of a pill that stands there
are in the space of the BSP looked at */
struct n64_place_point
{
	real_point3d point;
	real_point3d local;
	real_point3d middle;
	short index;
};

/* a ray from a place's point: straight down, or back to the place */
struct n64_place_ray
{
	real_point3d point;
	real_vector3d vector;
	real t; /* the closest hit */
	real normal_k;
	short feature_type; /* NONE: no hit */
	boolean down;
};

/* a BSP that a place's sphere may reach */
struct n64_place_bsp
{
	struct collision_bsp const *bsp; /* NULL: a body */
	real_matrix4x3 const *matrix; /* NULL: the level */
	long object_index;
	boolean inverted;
	real_matrix4x3 inverse;
};

struct n64_pill_place
{
	struct collision_feature_list *features; /* one piece's at a time; the room behind them has the rest, this too */
	unsigned long flags;
	long ignore_object_index;
	real distance; /* from the place to the points around it */
	real height;
	real width;
	real_point3d center; /* of the sphere around its pill that has all that may block the points */
	real radius;

	/* the BSPs of this place and of those before it (nothing moves between
	them), and this one's, in the order that it meets them */
	struct n64_place_bsp *bsps;
	short bsp_count;
	short noted_count;
	short next_noted; /* looked at when a point needs it */
	boolean full; /* there were more */
	short noted[MAXIMUM_N64_PLACE_BSPS];
	struct collision_bsp_test_sphere_result *result;

	/* the pieces so far, and the room left in the list */
	unsigned long *words;
	unsigned long *word_end;
	boolean counted; /* FALSE: there was room for all they can have */
	long rooms[NUMBER_OF_COLLISION_FEATURE_TYPES];
};

/* set while collision_get_features_in_sphere notes the BSPs for a place and
makes no features */
extern struct n64_pill_place *n64_pill_place;
#endif

/* ---------- prototypes/COLLISION_FEATURES.C */

#ifdef HALO_N64
boolean n64_vertex_out_of_reach(
	real_point3d const *point,
	real height,
	real width);
boolean n64_edge_out_of_reach(
	real_point3d const *point,
	real_vector3d const *vector,
	real height,
	real width);
void n64_place_begin(
	struct n64_pill_place *place);
void n64_place_note_bsp(
	struct n64_pill_place *place,
	struct collision_bsp const *bsp,
	real_matrix4x3 const *matrix,
	long object_index);
void n64_place_note_level(
	struct n64_pill_place *place,
	struct collision_bsp const *bsp,
	struct collision_bsp_test_sphere_result const *result);
short n64_place_ask(
	struct n64_pill_place *place,
	struct n64_place_point *points,
	short point_count,
	boolean *test_point_asked);
void n64_place_cast(
	struct n64_pill_place *place,
	struct n64_place_ray *ray);

/* What a line's and a surface's features are made of, but for the pill's height and
width: a biped's list keeps it from the first move that reaches the piece
(collisions.c, n64_pill_cache). */
struct n64_kept_line
{
	short surface_index;
	byte flags;
	byte breakable_surface_index;
	short material_index;
	byte projection_axis;
	byte projection_sign; /* the front prism's; the back one's is the other */
	boolean sides; /* FALSE: straight up, no prisms */
	real_vector2d normal;
	real distance;
};

struct n64_kept_surface
{
	real_plane3d plane;
	short surface_index;
	byte flags;
	byte breakable_surface_index;
	short material_index;
	byte projection; /* the axis, and the sign in the lowest bit */
	byte point_count;
	real_point2d points[MAXIMUM_POINTS_PER_COLLISION_PRISM]; /* (as many as there are) */
};

boolean n64_kept_line_make(
	struct collision_bsp const *bsp,
	long edge_index,
	struct n64_kept_line *line);
void n64_kept_surface_make(
	struct collision_bsp const *bsp,
	long surface_index,
	struct n64_kept_surface *kept);
void n64_features_from_kept_line(
	struct n64_kept_line const *line,
	real_point3d const *point,
	real_vector3d const *vector,
	real height,
	real width,
	struct collision_feature_list *features);
void n64_features_from_kept_surface(
	struct n64_kept_surface const *kept,
	real height,
	real width,
	struct collision_feature_list *features);
#endif

void collision_features_new(
	struct collision_feature_list *features);

void collision_features_from_point(
	real_point3d const *point,
	real height,
	real width,
	long object_index,
	long surface_index,
	byte flags,
	byte breakable_surface_index,
	short material_index,
	struct collision_feature_list *features);

void collision_features_from_line(
	real_point3d const *point,
	real_vector3d const *vector,
	real height,
	real width,
	long object_index,
	long surface_index,
	byte flags,
	byte breakable_surface_index,
	short material_index,
	struct collision_feature_list *features);

void collision_features_from_polygon(
	short point_count,
	real_point3d const *points,
	real_plane3d const *plane,
	real height,
	real width,
	long object_index,
	long surface_index,
	byte flags,
	byte breakable_surface_index,
	short material_index,
	struct collision_feature_list *features);

void collision_features_from_vertex(
	struct collision_bsp const *bsp,
	long vertex_index,
	real_matrix4x3 const *matrix,
	real height,
	real width,
	long object_index,
	struct collision_feature_list *features);

void collision_features_from_edge(
	struct collision_bsp const *bsp,
	long edge_index,
	real_matrix4x3 const *matrix,
	real height,
	real width,
	long object_index,
	struct collision_feature_list *features);

void collision_features_from_surface(
	struct collision_bsp const *bsp,
	long surface_index,
	real_matrix4x3 const *matrix,
	real height,
	real width,
	long object_index,
	struct collision_feature_list *features);

void collision_bsp_get_features_in_sphere(
	struct collision_bsp const *bsp,
	struct collision_bsp_test_sphere_result const *result,
	real_matrix4x3 const *matrix,
	real height,
	real width,
	long object_index,
	struct collision_feature_list *features);

boolean collision_features_test_point(
	struct collision_feature_list const *features,
	real_point3d const *point,
	struct collision_plane *collision);

boolean collision_sphere_test_point(
	struct collision_sphere const *sphere,
	real_point3d const *point,
	real *depth,
	real_plane3d *plane);

boolean collision_cylinder_test_point(
	struct collision_cylinder const *cylinder,
	real_point3d const *point,
	real *depth,
	real_plane3d *plane);

boolean collision_prism_test_point(
	struct collision_prism const *prism,
	real_point3d const *point,
	real *depth,
	real_plane3d *plane);

boolean collision_features_test_vector(
	struct collision_feature_list const *features,
	real_point3d const *point,
	real_vector3d const *vector,
	struct collision_plane *collision);

boolean collision_sphere_test_vector(
	struct collision_sphere const *sphere,
	real_point3d const *point,
	real_vector3d const *vector,
	real *t,
	real_plane3d *plane);

boolean collision_cylinder_test_vector(
	struct collision_cylinder const *cylinder,
	real_point3d const *point,
	real_vector3d const *vector,
	real *t,
	real_plane3d *plane);

boolean collision_prism_test_vector(
	struct collision_prism const *prism,
	real_point3d const *point,
	real_vector3d const *vector,
	real *t,
	real_plane3d *plane);

void render_debug_collision_sphere(
	struct collision_sphere const *sphere,
	real_argb_color const *color);

void render_debug_collision_cylinder(
	struct collision_cylinder const *cylinder,
	real_argb_color const *color);

void render_debug_collision_prism(
	struct collision_prism const *prism,
	real_argb_color const *color);

void render_debug_collision_features(
	struct collision_feature_list const *features);

/* ---------- prototypes/COLLISIONS.C */

boolean collision_test_sphere(
	real_point3d const *center,
	real radius,
	long ignore_object_index);
boolean collision_get_features_in_sphere(
	unsigned long flags,
	real_point3d const *center,
	real enclosing_radius,
	real height,
	real radius,
	long ignore_object_index,
	struct collision_feature_list *features);
short collision_move_point(
	real_point3d const *position,
	real_vector3d const *velocity,
	struct collision_feature_list const *features,
	real_point3d *clipped_position,
	real_vector3d *clipped_velocity,
	short maximum_collision_count,
	struct collision_plane *collisions);

/* ---------- globals */

/* ---------- public code */

#endif // __COLLISION_FEATURES_H
