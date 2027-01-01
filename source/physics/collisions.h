/*
COLLISIONS.H

header included in hcex build.
*/

#ifndef __COLLISIONS_H
#define __COLLISIONS_H
#pragma once

/* ---------- headers */

#include "objects.h"

/* ---------- constants */

enum
{
	_collision_result_media = 0,
	_collision_result_mesh,
	_collision_result_structure,
	_collision_result_object,
	NUMBER_OF_COLLISION_RESULT_TYPES,
};

enum
{
	_collision_test_front_facing_surfaces_bit = 0,
	_collision_test_back_facing_surfaces_bit,
	_collision_test_ignore_two_sided_surfaces_bit,
	_collision_test_ignore_invisible_surfaces_bit,
	_collision_test_ignore_breakable_surfaces_bit,
	_collision_test_structure_bit,
	_collision_test_media_bit,
	_collision_test_objects_bit,

	_collision_test_objects_first_type_bit,
	_collision_test_objects_bipeds_bit = _collision_test_objects_first_type_bit,
	_collision_test_objects_vehicles_bit,
	_collision_test_objects_weapons_bit,
	_collision_test_objects_equipment_bit,
	_collision_test_objects_garbage_bit,
	_collision_test_objects_projectiles_bit,
	_collision_test_objects_scenery_bit,
	_collision_test_objects_machines_bit,
	_collision_test_objects_controls_bit,
	_collision_test_objects_light_fixtures_bit,
	_collision_test_objects_placeholders_bit,
	_collision_test_objects_last_type_bit,

	_collision_test_try_to_keep_location_valid_bit,
	_collision_test_skip_passthrough_bipeds_bit,
	_collision_test_use_vehicle_physics_bit,

	NUMBER_OF_COLLISION_TEST_FLAGS,

	_collision_test_objects_sight_blocking_flags = 
		FLAG(_collision_test_objects_vehicles_bit) |
		FLAG(_collision_test_objects_scenery_bit) |
		FLAG(_collision_test_objects_machines_bit),

	_collision_test_objects_all_types_flags =
		FLAG(_collision_test_objects_last_type_bit+1)-FLAG(_collision_test_objects_first_type_bit),
	
	_collision_test_environment_flags = 
		FLAG(_collision_test_structure_bit) |
		FLAG(_collision_test_media_bit) |
		FLAG(_collision_test_objects_bit),
	
	_collision_test_for_projectiles_flags = 0x1000E9,
	_collision_test_for_projectiles_fat_flags = 0x89,
	_collision_test_for_line_of_sight_flags = 0xC2AD,
	_collision_test_for_bipeds_living_flags = 0x20C3A0,
	_collision_test_for_bipeds_passthrough_living_flags = 0xC2A0,
	_collision_test_for_bipeds_dead_flags = 0xC0A0,
	_collision_test_for_vehicles_flags = 0xC0A0,
};

/* ---------- macros */

/* ---------- structures */

struct collision_result
{
	short type;
	struct location start_location;
	struct location location;
	real t;
	real_point3d point;
	real_plane3d plane;
	short material_type;
	word material_type_pad;
	long object_index;
	short region_index;
	short node_index;
	short bsp_index;
	long surface_index;
	long plane_designator;
	byte flags;
	byte breakable_surface_index;
	short material_index;
};

typedef char collision_result_size_assert[
	sizeof(struct collision_result) == 0x50 ? 1 : -1];
typedef char collision_result_location_offset_assert[
	offsetof(struct collision_result, location) == 0x0C ? 1 : -1];
typedef char collision_result_point_offset_assert[
	offsetof(struct collision_result, point) == 0x18 ? 1 : -1];
typedef char collision_result_plane_offset_assert[
	offsetof(struct collision_result, plane) == 0x24 ? 1 : -1];
typedef char collision_result_material_type_offset_assert[
	offsetof(struct collision_result, material_type) == 0x34 ? 1 : -1];

/* ---------- prototypes/COLLISIONS.C */

long collision_model_get_material_type(
	struct collision_model const *model,
	short material_index);
boolean collision_test_point(
	unsigned long flags,
	real_point3d const *point,
	long ignore_object_index);
boolean collision_test_pill(
	unsigned long flags,
	real_point3d const *point,
	real_vector3d const *vector,
	real radius,
	long ignore_object_index,
	struct collision_result *collision);
boolean collision_test_pill_new(
	unsigned long flags,
	real_point3d const *point,
	real_vector3d const *vector,
	real radius,
	long ignore_object_index,
	struct collision_result *collision);
boolean collision_test_vector(
	unsigned long flags,
	real_point3d const *point,
	real_vector3d const *vector,
	long ignore_object_index,
	struct collision_result *collision);
#ifdef HALO_N64
/* (around calls of collision_fix_pill between which nothing moves) */
void n64_fix_pills_begin(
	void);
void n64_fix_pills_end(
	void);
struct collision_plane;
/* collision_get_features_in_sphere, and its features asked about a point, or a
way from it (vector not NULL) */
boolean n64_collision_test_near(
	unsigned long flags,
	real_point3d const *center,
	real radius,
	real height,
	real width,
	long ignore_object_index,
	real_point3d const *point,
	real_vector3d const *vector,
	struct collision_plane *collision);
#endif
boolean collision_fix_pill(
	unsigned long flags,
	real_point3d const *old_position,
	real distance,
	real height,
	real width,
	long ignore_object_index,
	real_point3d *new_position);
short collision_move_pill(
	unsigned long flags,
	real_point3d const *position,
	real_vector3d const *velocity,
	real height,
	real radius,
	long ignore_object_index,
	real_point3d *clipped_position,
	real_vector3d *clipped_velocity,
	short maximum_collision_count,
	struct collision_plane *collisions);
short collision_move_sphere(
	unsigned long flags,
	real_point3d const *position,
	real_vector3d const *velocity,
	real radius,
	long ignore_object_index,
	real_point3d *clipped_position,
	real_vector3d *clipped_velocity,
	short maximum_collision_count,
	struct collision_plane *collisions);

#ifdef HALO_N64
/* A near list: while a vehicle's physics step holds one, a collision query
inside the list's sphere walks, in each cluster, only the objects listed for
it: those near the sphere, in the cluster's order (physics.c; collisions.c,
n64_near_list_objects) */
enum
{
	N64_NEAR_LIST_CLUSTERS = 4,
	N64_NEAR_LIST_OBJECTS = 32,
};

struct n64_near_list
{
	real_point3d center;
	real radius;
	real slop;
	unsigned long partition_changes;
	boolean for_items; /* an item list: weapons and equipment left out (n64_collision_item_list_take) */
	unsigned long types; /* the types of object it is for, or 0: all (n64_collision_near_list_begin_types) */
	short cluster_count;
	long node_index; /* of the level's BSP, for a ray inside the sphere (n64_level_node_around) */
	struct
	{
		short cluster_index;
		short object_count; /* NONE: too many to list: the cluster is walked in full */
		long object_indices[N64_NEAR_LIST_OBJECTS];
	} clusters[N64_NEAR_LIST_CLUSTERS];
};

void n64_collision_near_list_begin(
	struct n64_near_list *list,
	real_point3d const *center,
	real radius);
/* A list for queries of these types of object alone (_object_mask_...; each
with a collision model), which also leaves out an object whose model has no
surface in the list's sphere */
void n64_collision_near_list_begin_types(
	struct n64_near_list *list,
	real_point3d const *center,
	real radius,
	unsigned long types);
/* holds the list again: FALSE, and it does not, when the sphere does not lie
inside the list's */
boolean n64_collision_near_list_resume(
	struct n64_near_list *list,
	real_point3d const *center,
	real radius);
void n64_collision_near_list_end(
	void);

/* An item list: objects_update holds one on its stack for a tick; a falling
item's ray takes it (collisions.c, n64_collision_item_list_take) while only
weapons and equipment update after it was made, and a projectile's while only
projectiles do (n64_collision_projectile_list_take) */
void n64_collision_item_list_hold(
	struct n64_near_list *list);
void n64_collision_item_list_drop(
	void);
void n64_collision_item_list_take(
	real_point3d const *point,
	real_vector3d const *vector);
void n64_collision_projectile_list_take(
	real_point3d const *point,
	real_point3d const *end);
#endif
/* ---------- globals */

/* ---------- public code */

#ifdef COLLISIONS_EXTERNAL_COLLISION_TEST_LINE
boolean collision_test_line(
	unsigned long flags,
	real_point3d const *point0,
	real_point3d const *point1,
	long ignore_object_index,
	struct collision_result *collision);
#else
__inline boolean collision_test_line(
	unsigned long flags,
	real_point3d const *point0,
	real_point3d const *point1,
	long ignore_object_index,
	struct collision_result *collision)
{
	real_vector3d vector;

	vector_from_points3d(point0, point1, &vector);
	return collision_test_vector(flags, point0, &vector, ignore_object_index, collision);
}
#endif


#endif // __COLLISIONS_H
