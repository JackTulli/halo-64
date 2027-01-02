/*
PHYSICS.C

symbols in this file:
0013FF60 0080:
	_pin_fraction (0000)
0013FFE0 00b0:
	_physics_get_features_in_sphere (0000)
00140090 0070:
	_code_00140090 (0000)
00140100 0110:
	_render_debug_physics (0000)
00140210 0100:
	_physics_instance_new (0000)
00140310 00a0:
	_physics_test_point (0000)
001403B0 0120:
	_physics_test_vector (0000)
001404D0 0150:
	_code_001404d0 (0000)
00140620 0100:
	_code_00140620 (0000)
00140720 0b80:
	_physics_compute_new (0000)
001412A0 0470:
	_code_001412a0 (0000)
00141710 0490:
	_code_00141710 (0000)
00141BA0 0180:
	_code_00141ba0 (0000)
00141D20 01b0:
	_code_00141d20 (0000)
00141ED0 07c0:
	_physics_update_new (0000)
00142690 1430:
	_code_00142690 (0000)
00143AC0 0260:
	_physics_update (0000)
0028BC20 008d:
	??_C@_0IN@ODNFDOFI@mass_point?9?$DOground_material_type@ (0000)
0028BCB0 0021:
	??_C@_0CB@OHGIJBLL@c?3?2halo?2SOURCE?2physics?2physics?4c@ (0000)
0028BCD4 0004:
	__real@45ea6000 (0000)
0028BCD8 0057:
	??_C@_0FH@DDOACPI@unit_definition?9?$DOunit?4blip_type?$DO@ (0000)
0028BD30 0015:
	??_C@_0BF@GMDJIBPD@model_instance_valid?$AA@ (0000)
0028BD48 0010:
	??_C@_0BA@LNKGLGKJ@rotated_forward?$AA@ (0000)
0028BD58 000b:
	??_C@_0L@GBBDLPMF@rotated_up?$AA@ (0000)
0028BD64 000f:
	??_C@_0P@OGJNHPDG@up?$CB?$DNrotated_up?$AA@ (0000)
0028BD74 0019:
	??_C@_0BJ@GEGCJHGH@forward?$CB?$DNrotated_forward?$AA@ (0000)
0028BD90 0004:
	__real@364c6ce0 (0000)
0028BD94 0004:
	__real@34a5b36e (0000)
0028BD98 0004:
	__real@3b33abb1 (0000)
0028BDA0 0008:
	__real@3f80000000000000 (0000)
0028BDA8 0012:
	??_C@_0BC@MDPNAJDL@?$CGangular_velocity?$AA@ (0000)
0028BDBC 0016:
	??_C@_0BG@NPNNHCFI@?$CGangular_acceleration?$AA@ (0000)
0028BDD4 0011:
	??_C@_0BB@IHCLBKLO@?$CGlinear_velocity?$AA@ (0000)
0028BDE8 0015:
	??_C@_0BF@LNOJMOGI@?$CGlinear_acceleration?$AA@ (0000)
0028BE00 001d:
	??_C@_0BN@FOPAIIBD@instance?9?$DOphysics?9?$DOmass?$DO0?40f?$AA@ (0000)
0028BE20 0018:
	??_C@_0BI@HOJEHDKE@?$CGobject?9?$DOobject?4forward?$AA@ (0000)
0028BE38 0013:
	??_C@_0BD@JHPMDDBM@?$CGobject?9?$DOobject?4up?$AA@ (0000)
0028BE4C 001c:
	??_C@_0BM@EKBNDJOG@?$CGtranslational_acceleration?$AA@ (0000)
0028BE68 000d:
	??_C@_0N@EMPCNLII@magic_torque?$AA@ (0000)
0028BE78 000c:
	??_C@_0M@LNGNIFCJ@magic_force?$AA@ (0000)
0030CEB4 002c:
	_global_gravity (0000)
	_global_water_density (0004)
	_global_air_density (0008)
	_global_physics_collision_depth (000c)
	_depths_of_hell (0010)
0045E01A 0001:
	_debug_physics_disable_penetration_freeze (0000)
*/

/* ---------- headers */

#include "cseries.h"
#include "physics.h"

#include "collision_bsp.h"
#include "collision_features.h"
#include "collision_models.h"
#include "collisions.h"
#include "effects/material_effect_definitions.h"
#include "game/game.h"
#include "game/game_globals.h"
#include "math/matrix_math.h"
#include "objects/damage.h"
#include "objects/object_definitions.h"
#include "objects/object_types.h"
#include "objects/objects.h"
#include "collision_model_definitions.h"
#include "physics_definitions.h"
#include "render/render_debug.h"
#include "scenario/scenario.h"
#include "structures/cluster_partitions.h"
#include "structures/structure_bsp_definitions.h"
#include "units/bipeds.h"
#include "units/unit_definitions.h"
#include "units/vehicles.h"

/* ---------- constants */

enum
{
	_collision_surface_two_sided_bit = 0,
	_collision_surface_invisible_bit,
	_collision_surface_climbable_bit,
	_collision_surface_breakable_bit,
};

enum
{
	_friction_type_point = 0,
	_friction_type_forward,
	_friction_type_left,
	_friction_type_up,
	NUMBER_OF_FRICTION_TYPES
};

enum
{
	_point_at_rest_bit = 0,
	_point_on_ground_bit,
	_point_on_volatile_surface_bit,
	_point_in_water_bit,
	_point_antigraving_bit,
	NUMBER_OF_MASS_POINT_FLAGS
};

enum
{
	_powered_mass_point_ground_friction_bit = 0,
	_powered_mass_point_water_friction_bit,
	_powered_mass_point_air_friction_bit,
	_powered_mass_point_water_lift_bit,
	_powered_mass_point_air_lift_bit,
	_powered_mass_point_thrust_bit,
	_powered_mass_point_antigrav_bit,
	NUMBER_OF_POWERED_MASS_POINT_FLAGS
};

/* ---------- macros */

/* January's physics.c expands point_from_line3d in place for points and
 * vectors alike; this scalar expansion preserves that inline schedule without
 * selecting the external point_from_line3d COMDAT for this object (the same
 * emitted-symbol invariant as COLLISION_POINT_FROM_LINE3D in collisions.c). */
#define PHYSICS_POINT_FROM_LINE3D(point, vector, distance, result) \
	do \
	{ \
		real *line_result = (result)->n; \
		real line_distance = (distance); \
		real const *line_vector = (vector)->n; \
		real const *line_point = (point)->n; \
		line_result[0] = line_vector[0] * line_distance + line_point[0]; \
		line_result[1] = line_vector[1] * line_distance + line_point[1]; \
		line_result[2] = line_vector[2] * line_distance + line_point[2]; \
	} while (0)

/* ---------- structures */

struct powered_mass_point_definition
{
	char name[32];
	unsigned long flags;
	real antigrav_strength;
	real antigrav_offset;
	real antigrav_height;
	real antigrav_damp_fraction;
	real antigrav_normal_k1;
	real antigrav_normal_k0;
	real unused[17];
};

#include "friction_datum.h"

#include "powered_mass_point_datum.h"

#include "mass_point_datum.h"

#include "units/vehicle_datum.h"

/* TU-local copy: no shared header declares the game globals falling-damage
 * block yet; identical complete copies live in objects/damage.c and
 * units/bipeds.c. */
struct game_globals_falling_damage
{
	long unused0[2];
	real falling_distance_lower_bound;
	real falling_distance_upper_bound;
	struct tag_reference falling_damage;
	long terminal_velocity_unused[2];
	real maximum_distance;
	struct tag_reference maximum_distance_damage;
	struct tag_reference vehicle_hit_environment_damage_effect;
	struct tag_reference vehicle_killed_unit_damage_effect;
	struct tag_reference vehicle_collision_damage;
	struct tag_reference flaming_death_damage;
	long unused7c[4];
	real runtime_maximum_falling_velocity;
	real runtime_minimum_damage_velocity;
	real runtime_maximum_damage_velocity;
};

typedef char game_globals_falling_damage_size_assert[
	sizeof(struct game_globals_falling_damage) == 0x98 ? 1 : -1];

typedef char powered_mass_point_definition_size_assert[
	sizeof(struct powered_mass_point_definition) == 0x80 ? 1 : -1];
typedef char powered_mass_point_datum_size_assert[
	sizeof(struct powered_mass_point_datum) == 0x60 ? 1 : -1];
typedef char mass_point_datum_size_assert[
	sizeof(struct mass_point_datum) == 0x130 ? 1 : -1];

/* ---------- prototypes */

static short get_material_type(
	long object_index,
	short material_index);
static void compute_ground_plane(
	long object_index,
	struct mass_point_datum *mass_point,
	struct mass_point_definition const *mass_point_definition);
static void friction_evaluate(
	short friction_type,
	real parallel_scale,
	real perpendicular_scale,
	struct friction_datum *friction,
	real_vector3d const *forward,
	real_vector3d const *up);
static boolean physics_compute_biped_collision(
	struct collision_model_instance *instance,
	long biped_index);
static boolean physics_compute_vehicle_collision(
	struct physics_instance const *instance0,
	struct physics_instance const *instance1);
static void physics_compute_unit_collisions(
	long vehicle_index);
void physics_update_new(
	struct physics_instance const *instance,
	struct powered_mass_point_datum const *powered_mass_points,
	struct mass_point_datum const *mass_points,
	real_vector3d const *total_force,
	real_vector3d const *total_torque);
static void physics_update_old(
	long object_index,
	struct powered_mass_point_datum *powered_mass_points,
	struct mass_point_datum *mass_points,
	real_vector3d const *magic_force,
	real_vector3d const *magic_torque);
static void rotate_vectors3d_by_angular_velocity(
	real_vector3d const *forward,
	real_vector3d const *up,
	real_vector3d const *angular_velocity,
	real_vector3d *rotated_forward,
	real_vector3d *rotated_up);

/* ---------- globals */

#ifdef HALO_N64
/* The vehicle step that is worked out now (n64_vehicle_physics_turn). It
covers the ticks since the vehicle's last one, and vehicle_update works them
out one after the other: each has its own forces, speed and way, as Halo's.
Only the first one asks the level for the ground, and only the last one tests
the way against it and moves the object */
static struct
{
	short ticks; /* that it covers */
	short tick; /* the one of them that is worked out now, from 0 */
	real reach; /* how much farther than Halo the first tick may look for ground (physics_step_reach) */
	real sink, sink_x, sink_y; /* a mass point's speed along the vehicle's up: sink + x*sink_x + y*sink_y */
	real_point3d position; /* where the step began */
	real_vector3d forward, up;
	real_vector3d turn; /* its ticks' angular speeds together */
	real_vector3d force, torque; /* the mass points' together, in the last tick */
	real_vector3d push, twist; /* the other vehicles', a tick */
	struct n64_near_list *near_list; /* the scenery and the machines around its way (vehicle_update's) */
} n64_step = { 1 };

/* (of _collision_test_for_vehicles_flags: what its queries ask for) */
#define N64_VEHICLE_QUERY_TYPES (FLAG(_object_type_scenery) | FLAG(_object_type_machine))

/* what the step's first tick found under each mass point (vehicles.c has 32) */
static struct
{
	real ground_depth;
	real antigrav_height;
	real_vector3d antigrav_normal;
	boolean ground_volatile;
	boolean antigrav_hit;
} n64_step_points[32];

/* How far from its physics origin (the world matrix of
physics_instance_new, not the center of mass) a vehicle's step reaches, for
its near list (collisions.c, n64_near_list_objects): without "mass_points",
the ground planes' spheres and antigravity rays of the mass points where
physics_compute_new puts them; with them, the mass points as they are (the
penetration rays' starts). The reach only decides which queries take the
list; each query tests itself against the list's sphere. */
static real n64_physics_reach(
	struct physics_instance const *instance,
	struct mass_point_datum const *mass_points)
{
	struct physics_definition const *physics = instance->physics;
	real reach = 0.0f;
	short mass_point_index;

	for (mass_point_index = 0;
		mass_point_index < physics->mass_points.count;
		mass_point_index++)
	{
		struct mass_point_definition const *mass_point = TAG_BLOCK_GET_ELEMENT(
			&physics->mass_points,
			mass_point_index,
			struct mass_point_definition);
		real point_reach;

		if (mass_points)
		{
			point_reach = distance3d(
				&mass_points[mass_point_index].position,
				&instance->world_matrix.position);
		}
		else
		{
			/* (the ground plane's sphere: its radius and the feature
			query's 1/16; an antigravity ray: its radius and height) */
			real_point3d position;
			real extra = 0.0625f;

			matrix4x3_transform_point(&instance->world_matrix, &mass_point->position, &position);
			if (mass_point->powered_mass_point_index != NONE)
			{
				struct powered_mass_point_definition const *powered = TAG_BLOCK_GET_ELEMENT(
					&physics->powered_mass_points,
					mass_point->powered_mass_point_index,
					struct powered_mass_point_definition);

				if (TEST_FLAG(powered->flags, _powered_mass_point_antigrav_bit) &&
					powered->antigrav_height > extra)
					extra = powered->antigrav_height;
			}
			point_reach = distance3d(&position, &instance->world_matrix.position) +
				mass_point->radius + extra;
		}
		if (point_reach > reach)
			reach = point_reach;
	}

	/* (rounding room) */
	return reach + 0.0625f;
}
#endif

real global_gravity = 0.0035651792f;
real global_water_density = 1.0f;
real global_air_density = 0.0011f;
real global_physics_collision_depth = 0.2f;
real_plane3d depths_of_hell =
{
	{ 0.0f, 0.0f, 1.0f },
	-256.0f
};

boolean debug_physics_disable_penetration_freeze = FALSE;

/* ---------- public code */

real pin_fraction(
	real value,
	real begin,
	real end)
{
	if (begin < end)
	{
		if (value <= begin)
			return 0.0f;
		else if (value >= end)
			return 1.0f;
		else
			return (value - begin) / (end - begin);
	}
	else
	{
		if (value <= end)
			return 1.0f;
		else if (value >= begin)
			return 0.0f;
		else
			return (begin - value) / (begin - end);
	}
}

boolean physics_get_features_in_sphere(
	struct physics_instance const *instance,
	real_point3d const *center,
	real radius,
	real height,
	real width,
	struct collision_feature_list *features)
{
	short mass_point_index;
	real scaled_radius;

	for (mass_point_index = 0;
		mass_point_index < instance->physics->mass_points.count;
		mass_point_index++)
	{
		struct mass_point_definition const *mass_point = TAG_BLOCK_GET_ELEMENT(
			&instance->physics->mass_points,
			mass_point_index,
			struct mass_point_definition);
		real_point3d point;

		matrix4x3_transform_point(&instance->world_matrix, &mass_point->position, &point);

		scaled_radius = mass_point->radius * instance->world_matrix.scale;

		collision_features_from_point(
			&point,
			height,
			scaled_radius + width,
			instance->object_index,
			NONE,
			0,
			NONE,
			NONE,
			features);
	}

	return features->count[_collision_feature_sphere] ||
		features->count[_collision_feature_cylinder] ||
		features->count[_collision_feature_prism];
}

static short get_material_type(
	long object_index,
	short material_index)
{
	if (material_index != NONE)
	{
		if (object_index != NONE)
		{
			struct object_datum *object = object_get(object_index);
			struct object_definition *definition = object_definition_get(object->definition_index);
			struct collision_model *collision_model = collision_model_definition_get(
				definition->object.collision_model.index);

			return TAG_BLOCK_GET_ELEMENT(
				&collision_model->resistance.materials,
				material_index,
				struct damage_resistance_material)->material_type;
		}
		else
		{
			return TAG_BLOCK_GET_ELEMENT(
				&global_structure_bsp_get()->collision_materials,
				material_index,
				struct structure_collision_material)->runtime_physics_material_type;
		}
	}

	return NONE;
}

void render_debug_physics(
	struct physics_instance *instance)
{
	struct object_datum *object = object_get(instance->object_index);
	struct object_definition *definition = object_definition_get(object->definition_index);
	real_point3d center_of_mass;
	short mass_point_index;

	matrix4x3_transform_point(
		&instance->world_matrix,
		&instance->physics->center_of_mass,
		&center_of_mass);

	render_debug_vectors(
		TRUE,
		&center_of_mass,
		&instance->world_matrix.forward,
		&instance->world_matrix.up,
		definition->object.bounding_radius);

	for (mass_point_index = 0;
		mass_point_index < instance->physics->mass_points.count;
		mass_point_index++)
	{
		struct mass_point_definition const *mass_point = TAG_BLOCK_GET_ELEMENT(
			&instance->physics->mass_points,
			mass_point_index,
			struct mass_point_definition);
		real_point3d position;
		real_vector3d forward;
		real_vector3d up;

		matrix4x3_transform_point(
			&instance->world_matrix,
			&mass_point->position,
			&position);
		matrix4x3_transform_normal(
			&instance->world_matrix,
			&mass_point->forward,
			&forward);
		matrix4x3_transform_normal(
			&instance->world_matrix,
			&mass_point->up,
			&up);

		render_debug_sphere(
			TRUE,
			&position,
			mass_point->radius,
			global_real_argb_white);
		render_debug_vectors(
			TRUE,
			&position,
			&forward,
			&up,
			mass_point->radius * 0.5f);
	}
}

boolean physics_instance_new(
	struct physics_instance *instance,
	long object_index)
{
	struct object_datum *object = object_get(object_index);
	struct object_definition *definition = object_definition_get(object->definition_index);
	real_point3d center_of_mass;

	if (definition->object.physics.index != NONE)
	{
		instance->object_index = object_index;
		instance->physics = physics_definition_get(definition->object.physics.index);

		instance->world_matrix.scale = 1.0f;
		object_get_origin(object_index, &instance->world_matrix.position);
		object_get_orientation(object_index, &instance->world_matrix.forward, &instance->world_matrix.up);
		cross_product3d(&instance->world_matrix.up, &instance->world_matrix.forward, &instance->world_matrix.left);

		set_real_point3d(&center_of_mass,
			-instance->physics->center_of_mass.x,
			-instance->physics->center_of_mass.y,
			-instance->physics->center_of_mass.z);
		matrix4x3_transform_point(&instance->world_matrix, &center_of_mass, &center_of_mass);
		instance->world_matrix.position = center_of_mass;

		return TRUE;
	}

	return FALSE;
}

boolean physics_test_point(
	struct physics_instance const *instance,
	real_point3d const *point)
{
	real_point3d local_point;
	struct physics_definition const *physics;
	short mass_point_index;

	matrix4x3_inverse_transform_point(&instance->world_matrix, point, &local_point);
	physics = instance->physics;

	for (mass_point_index = 0;
		mass_point_index < physics->mass_points.count;
		mass_point_index++)
	{
		struct mass_point_definition const *mass_point = TAG_BLOCK_GET_ELEMENT(
			&physics->mass_points,
			mass_point_index,
			struct mass_point_definition);

		if (point_in_sphere(&local_point, &mass_point->position, mass_point->radius))
			return TRUE;

		physics = instance->physics;
	}

	return FALSE;
}

boolean physics_test_vector(
	struct physics_instance const *instance,
	real_point3d const *point,
	real_vector3d const *vector,
	struct physics_test_vector_result *result)
{
	boolean hit = FALSE;
	real_point3d local_point;
	real_vector3d local_vector;
	real_vector3d normal;
	short mass_point_index;

	result->t = REAL_MAX;

	matrix4x3_inverse_transform_point(&instance->world_matrix, point, &local_point);
	matrix4x3_inverse_transform_vector(&instance->world_matrix, vector, &local_vector);

	for (mass_point_index = 0;
		mass_point_index < instance->physics->mass_points.count;
		mass_point_index++)
	{
		struct mass_point_definition const *mass_point = TAG_BLOCK_GET_ELEMENT(
			&instance->physics->mass_points,
			mass_point_index,
			struct mass_point_definition);
		real t;

		if (sphere_test_vector3d(
				&mass_point->position,
				mass_point->radius,
				&local_point,
				&local_vector,
				&t,
				&normal) &&
			result->t > t)
		{
			real_point3d intersection;

			result->t = t;
			// Preserve the January inline schedule without emitting a point_from_line3d COMDAT.
			intersection.x = local_vector.i*t + local_point.x;
			intersection.y = local_vector.j*t + local_point.y;
			intersection.z = local_vector.k*t + local_point.z;
			plane3d_from_point_and_normal(
				&result->plane,
				&intersection,
				&normal);
			hit = TRUE;
		}
	}

	if (hit)
		matrix4x3_transform_plane(&instance->world_matrix, &result->plane, &result->plane);

	return hit;
}

#ifdef HALO_N64
/* How much farther than Halo a vehicle's step looks for the ground under a
mass point: as far as the point comes toward it in the ticks after the first,
and a little for what the forces add. The other ticks may touch ground that
the first one does not */
static real physics_step_reach(
	struct mass_point_definition const *mass_point)
{
	real sink = n64_step.sink + mass_point->position.x*n64_step.sink_x + mass_point->position.y*n64_step.sink_y;
	real reach = (real)fabs(sink)*(n64_step.ticks - 1) + 0.005f;

	return MIN(reach, n64_step.reach);
}
#endif

static void compute_ground_plane(
	long object_index,
	struct mass_point_datum *mass_point,
	struct mass_point_definition const *mass_point_definition)
{
#ifndef HALO_N64
	struct collision_feature_list features;
#endif
	struct collision_plane collision;
#ifdef HALO_N64
	real reach = physics_step_reach(mass_point_definition);
	real radius = mass_point_definition->radius + reach;
#else
	real radius = mass_point_definition->radius;
#endif

	mass_point->ground_plane = depths_of_hell;
	mass_point->ground_material_type = NONE;
	mass_point->ground_depth = mass_point_definition->radius -
		plane3d_distance_to_point(&mass_point->ground_plane, &mass_point->position);

#ifdef HALO_N64
	/* (without a list on the stack) */
	if (n64_collision_test_near(
			_collision_test_for_bipeds_dead_flags,
			&mass_point->position,
			radius,
			0.0f,
			radius,
			object_index,
			&mass_point->position,
			NULL,
			&collision))
#else
	if (collision_get_features_in_sphere(
			_collision_test_for_bipeds_dead_flags,
			&mass_point->position,
			radius,
			0.0f,
			radius,
			object_index,
			&features) &&
		collision_features_test_point(&features, &mass_point->position, &collision))
#endif
	{
		mass_point->ground_plane = collision.plane;
#ifdef HALO_N64
		mass_point->ground_depth = collision.t - reach;
#else
		mass_point->ground_depth = collision.t;
#endif
		mass_point->ground_material_type = get_material_type(
			collision.object_index,
			collision.material_index);

		SET_FLAG(
			mass_point->flags,
			_point_on_volatile_surface_bit,
			TEST_FLAG(collision.flags, _collision_surface_breakable_bit) ||
				(collision.object_index != NONE &&
					!TEST_FLAG(_object_mask_scenery, object_get_type(collision.object_index))));

#ifdef HALO_N64
		if (collision.object_index != NONE && mass_point->ground_depth > 0.0f)
#else
		if (collision.object_index != NONE)
#endif
			object_deplete_shield(collision.object_index);
	}

	match_assert(
		"c:\\halo\\SOURCE\\physics\\physics.c",
		338,
		mass_point->ground_material_type==NONE || (mass_point->ground_material_type>=0 && mass_point->ground_material_type<NUMBER_OF_MATERIAL_TYPES));

	return;
}

static void friction_evaluate(
	short friction_type,
	real parallel_scale,
	real perpendicular_scale,
	struct friction_datum *friction,
	real_vector3d const *forward,
	real_vector3d const *up)
{
	real_vector3d left;

	if (friction_type == _friction_type_point)
	{
		friction->parallel = friction->friction;
		set_real_vector3d(&friction->perpendicular, 0.0f, 0.0f, 0.0f);
		return;
	}

	switch (friction_type)
	{
	case _friction_type_forward:
		component_vectors_from_normal3d(
			&friction->friction,
			forward,
			&friction->parallel,
			&friction->perpendicular);
		break;

	case _friction_type_left:
		cross_product3d(up, forward, &left);
		component_vectors_from_normal3d(
			&friction->friction,
			&left,
			&friction->parallel,
			&friction->perpendicular);
		break;

	case _friction_type_up:
		component_vectors_from_normal3d(
			&friction->friction,
			up,
			&friction->parallel,
			&friction->perpendicular);
		break;

	default:
		match_vassert("c:\\halo\\SOURCE\\physics\\physics.c", 383, FALSE, NULL);
#ifdef HALO_N64
		/* (physics_compute_new no longer clears them) */
		set_real_vector3d(&friction->parallel, 0.0f, 0.0f, 0.0f);
		set_real_vector3d(&friction->perpendicular, 0.0f, 0.0f, 0.0f);
#endif
		break;
	}

	scale_vector3d(&friction->parallel, parallel_scale, &friction->parallel);
	scale_vector3d(&friction->perpendicular, perpendicular_scale, &friction->perpendicular);
	add_vectors3d(&friction->parallel, &friction->perpendicular, &friction->friction);

	return;
}

#ifdef HALO_N64
/* the ground that a mass point's antigrav probe found: kept for the step's
later ticks. Whether it is near enough for this one */
static boolean physics_step_antigrav(
	short mass_point_index,
	struct collision_result const *collision,
	real height,
	real antigrav_height)
{
	n64_step_points[mass_point_index].antigrav_hit = TRUE;
	n64_step_points[mass_point_index].antigrav_normal = collision->plane.n;
	n64_step_points[mass_point_index].antigrav_height = height;

	return height <= antigrav_height;
}
#endif

void physics_compute_new(
	struct physics_instance const *instance,
	struct powered_mass_point_datum const *powered_mass_points,
	struct mass_point_datum *mass_points,
	real_vector3d *total_force,
	real_vector3d *total_torque)
{
	struct object_datum *object = object_get(instance->object_index);
	struct physics_definition const *physics = instance->physics;
	real gravity = physics->gravity_scale*global_gravity;
	short mass_point_index;

	set_real_vector3d(total_force, 0.0f, 0.0f, -physics->mass*gravity);
	set_real_vector3d(total_torque, 0.0f, 0.0f, 0.0f);

#ifndef HALO_N64
	memset(mass_points, 0, sizeof(struct mass_point_datum)*physics->mass_points.count);
#endif

	for (mass_point_index = 0;
		mass_point_index < physics->mass_points.count;
		mass_point_index++)
	{
		struct mass_point_definition const *mass_point_definition = TAG_BLOCK_GET_ELEMENT(
			&physics->mass_points,
			mass_point_index,
			struct mass_point_definition);
		struct mass_point_datum *mass_point = mass_points + mass_point_index;
		struct powered_mass_point_definition const *powered_mass_point_definition = NULL;
		struct powered_mass_point_datum const *powered_mass_point = NULL;
		real_vector3d powered_velocity;

		if (mass_point_definition->powered_mass_point_index != NONE && powered_mass_points)
		{
			powered_mass_point_definition = TAG_BLOCK_GET_ELEMENT(
				&physics->powered_mass_points,
				mass_point_definition->powered_mass_point_index,
				struct powered_mass_point_definition);
			powered_mass_point = powered_mass_points + mass_point_definition->powered_mass_point_index;
		}

		mass_point->flags = 0;
		matrix4x3_transform_point(
			&instance->world_matrix,
			&mass_point_definition->position,
			&mass_point->position);
		if (powered_mass_point)
		{
			real_matrix4x3 powered_matrix;

			matrix4x3_multiply(&instance->world_matrix, &powered_mass_point->rotation_matrix, &powered_matrix);
			matrix4x3_transform_normal(&powered_matrix, &mass_point_definition->forward, &mass_point->forward);
			matrix4x3_transform_normal(&powered_matrix, &mass_point_definition->up, &mass_point->up);
		}
		else
		{
			matrix4x3_transform_normal(&instance->world_matrix, &mass_point_definition->forward, &mass_point->forward);
			matrix4x3_transform_normal(&instance->world_matrix, &mass_point_definition->up, &mass_point->up);
		}
		scenario_location_from_point(&mass_point->location, &mass_point->position);

		vector_from_points3d(&object->object.position, &mass_point->position, &mass_point->radius);
		cross_product3d(&object->object.angular_velocity, &mass_point->radius, &mass_point->velocity);
		add_vectors3d(&object->object.translational_velocity, &mass_point->velocity, &mass_point->velocity);

		compute_ground_plane(instance->object_index, mass_point, mass_point_definition);
#ifdef HALO_N64
		/* (not all mass points cleared above, 304 bytes each: only what the
		sum below reads and a mass point without ground, water or power does
		not get. Everything else is written before it is read) */
		set_real_vector3d(&mass_point->normal_force, 0.0f, 0.0f, 0.0f);
		set_real_vector3d(&mass_point->ground_friction.friction, 0.0f, 0.0f, 0.0f);
		set_real_vector3d(&mass_point->water_pressure, 0.0f, 0.0f, 0.0f);
		set_real_vector3d(&mass_point->water_friction.friction, 0.0f, 0.0f, 0.0f);
		set_real_vector3d(&mass_point->powered_force, 0.0f, 0.0f, 0.0f);
		n64_step_points[mass_point_index].ground_depth = mass_point->ground_depth;
		n64_step_points[mass_point_index].ground_volatile = TEST_FLAG(mass_point->flags, _point_on_volatile_surface_bit);
		n64_step_points[mass_point_index].antigrav_hit = FALSE;
		/* (ground that only a later tick may touch) */
		if (mass_point->ground_depth <= 0.0f)
			SET_FLAG(mass_point->flags, _point_on_volatile_surface_bit, FALSE);
#endif
		mass_point->water_depth = scenario_location_water_depth(&mass_point->location, &mass_point->position);

		if (mass_point->ground_depth > 0.0f)
		{
			struct material_definition const *material = scenario_material_definition_get(
				mass_point->ground_material_type);
			real ground_friction = physics->ground_friction;
			real ground_normal_k1 = physics->ground_normal_k1;
			real ground_normal_k0 = physics->ground_normal_k0;
			real ground_depth = physics->ground_depth;
			real ground_damp_fraction = physics->ground_damp_fraction;
			real normal_velocity;
			real ground_scale;

			if (material->physics_ground_friction_scale > 0.0f && physics->mass <= 7500.0f)
				ground_friction *= material->physics_ground_friction_scale;
			if (material->physics_ground_friction_normal_k1_scale > 0.0f)
				ground_normal_k1 *= material->physics_ground_friction_normal_k1_scale;
			if (material->physics_ground_friction_normal_k0_scale > 0.0f)
				ground_normal_k0 *= material->physics_ground_friction_normal_k0_scale;
			if (material->physics_ground_depth_scale > 0.0f)
				ground_depth *= material->physics_ground_depth_scale;
			if (material->physics_ground_damp_fraction_scale > 0.0f)
				ground_damp_fraction *= material->physics_ground_damp_fraction_scale;

			normal_velocity = dot_product3d(&mass_point->velocity, &mass_point->ground_plane.n);
			mass_point->normal_force_magnitude = physics->mass*
				(global_gravity/ground_depth*mass_point->ground_depth - normal_velocity*ground_damp_fraction);
			scale_vector3d(&mass_point->ground_plane.n, mass_point->normal_force_magnitude, &mass_point->normal_force);

			scale_vector3d(&mass_point->ground_plane.n, -normal_velocity, &mass_point->velocity_relative_to_ground);
			add_vectors3d(&mass_point->velocity_relative_to_ground, &mass_point->velocity, &mass_point->velocity_relative_to_ground);

			ground_scale = -mass_point_definition->mass*ground_friction;
			scale_vector3d(&mass_point->velocity_relative_to_ground, ground_scale, &mass_point->ground_friction.friction);

			if (powered_mass_point_definition &&
				TEST_FLAG(powered_mass_point_definition->flags, _powered_mass_point_ground_friction_bit) &&
				powered_mass_point->ground_friction_velocity != 0.0f)
			{
				real fraction = pin_fraction(mass_point->ground_plane.n.k, ground_normal_k0, ground_normal_k1);
				real alignment = PIN(dot_product3d(&mass_point->up, &mass_point->ground_plane.n), 0.0f, 1.0f);
				real weight = alignment*alignment*fraction*fraction*ground_scale;
				real_vector3d projected_velocity;

				scale_vector3d(&mass_point->forward, -powered_mass_point->ground_friction_velocity, &powered_velocity);
				scale_vector3d(
					&mass_point->ground_plane.n,
					-dot_product3d(&powered_velocity, &mass_point->ground_plane.n),
					&projected_velocity);
				add_vectors3d(&projected_velocity, &powered_velocity, &projected_velocity);
				add_vectors3d(&mass_point->velocity_relative_to_ground, &projected_velocity, &mass_point->velocity_relative_to_ground);
				scale_vector3d(&projected_velocity, weight, &projected_velocity);
				add_vectors3d(&mass_point->ground_friction.friction, &projected_velocity, &mass_point->ground_friction.friction);
			}

			friction_evaluate(
				mass_point_definition->friction_type,
				mass_point_definition->friction_parallel_scale,
				mass_point_definition->friction_perpendicular_scale,
				&mass_point->ground_friction,
				&mass_point->forward,
				&mass_point->up);
		}

		if (mass_point->water_depth > 0.0f)
		{
			real depth_fraction = mass_point->water_depth >= physics->water_depth ?
				1.0f : mass_point->water_depth/physics->water_depth;
			real water_scale = -mass_point_definition->mass*physics->water_friction;

			if (mass_point_definition->density > 0.0f && physics->water_depth > 0.0f)
			{
				mass_point->water_pressure_magnitude = mass_point_definition->mass/mass_point_definition->density*
					physics->water_density*depth_fraction*gravity;
				set_real_vector3d(&mass_point->water_pressure, 0.0f, 0.0f, mass_point->water_pressure_magnitude);
			}

			if (powered_mass_point_definition &&
				TEST_FLAG(powered_mass_point_definition->flags, _powered_mass_point_water_friction_bit) &&
				powered_mass_point->water_friction_velocity != 0.0f)
			{
				scale_vector3d(&mass_point->forward, -powered_mass_point->water_friction_velocity, &powered_velocity);
				add_vectors3d(&powered_velocity, &mass_point->velocity, &powered_velocity);
				scale_vector3d(&powered_velocity, water_scale, &mass_point->water_friction.friction);
			}
			else
			{
				scale_vector3d(&mass_point->velocity, water_scale, &mass_point->water_friction.friction);
			}

			friction_evaluate(
				mass_point_definition->friction_type,
				mass_point_definition->friction_parallel_scale,
				mass_point_definition->friction_perpendicular_scale,
				&mass_point->water_friction,
				&mass_point->forward,
				&mass_point->up);

			if (powered_mass_point_definition &&
				TEST_FLAG(powered_mass_point_definition->flags, _powered_mass_point_water_lift_bit) &&
				powered_mass_point->water_lift_ratio != 0.0f)
			{
				real lift = ABS(dot_product3d(&mass_point->forward, &mass_point->velocity))*
					powered_mass_point->water_lift_ratio*physics->mass*depth_fraction;
				real_vector3d lift_force;

				scale_vector3d(&mass_point->up, lift, &lift_force);
				add_vectors3d(&mass_point->powered_force, &lift_force, &mass_point->powered_force);
			}
		}

		{
			real air_scale = -mass_point_definition->mass*physics->air_friction;

			if (powered_mass_point_definition &&
				TEST_FLAG(powered_mass_point_definition->flags, _powered_mass_point_air_friction_bit) &&
				powered_mass_point->air_friction_velocity != 0.0f)
			{
				scale_vector3d(&mass_point->forward, -powered_mass_point->air_friction_velocity, &powered_velocity);
				add_vectors3d(&powered_velocity, &mass_point->velocity, &powered_velocity);
				scale_vector3d(&powered_velocity, air_scale, &mass_point->air_friction.friction);
			}
			else
			{
				scale_vector3d(&mass_point->velocity, air_scale, &mass_point->air_friction.friction);
			}

			friction_evaluate(
				mass_point_definition->friction_type,
				mass_point_definition->friction_parallel_scale,
				mass_point_definition->friction_perpendicular_scale,
				&mass_point->air_friction,
				&mass_point->forward,
				&mass_point->up);

			if (powered_mass_point_definition &&
				TEST_FLAG(powered_mass_point_definition->flags, _powered_mass_point_air_lift_bit) &&
				powered_mass_point->air_lift_ratio != 0.0f)
			{
				real lift = ABS(dot_product3d(&mass_point->forward, &mass_point->velocity))*
					physics->mass*powered_mass_point->air_lift_ratio;
				real_vector3d lift_force;

				scale_vector3d(&mass_point->up, lift, &lift_force);
				add_vectors3d(&mass_point->powered_force, &lift_force, &mass_point->powered_force);
			}
		}

		SET_FLAG(mass_point->flags, _point_at_rest_bit, magnitude_squared3d(&mass_point->velocity) < 0.0011111111f);
		SET_FLAG(mass_point->flags, _point_on_ground_bit, mass_point->ground_depth > 0.0f);
		SET_FLAG(mass_point->flags, _point_in_water_bit, mass_point->water_depth > 0.0f);

		if (powered_mass_point_definition)
		{
			if (TEST_FLAG(powered_mass_point_definition->flags, _powered_mass_point_thrust_bit))
			{
				real_vector3d thrust;

				scale_vector3d(&mass_point->forward, powered_mass_point->thrust_fraction*physics->mass, &thrust);
				add_vectors3d(&mass_point->powered_force, &thrust, &mass_point->powered_force);
			}

			if (TEST_FLAG(powered_mass_point_definition->flags, _powered_mass_point_antigrav_bit))
			{
				real probe_length = mass_point_definition->radius + powered_mass_point_definition->antigrav_height;
				real_point3d probe_point = mass_point->position;
				real_vector3d probe_vector;
				struct collision_result collision;

#ifdef HALO_N64
				/* (a step of more ticks: farther, by the way that the point goes
				until the last one) */
				probe_length += (n64_step.ticks - 1)*magnitude3d(&mass_point->velocity);
#endif
				scale_vector3d(global_down3d, probe_length, &probe_vector);

				if (collision_test_vector(
						_collision_test_for_bipeds_dead_flags,
						&probe_point,
						&probe_vector,
						instance->object_index,
						&collision)
#ifdef HALO_N64
					&& physics_step_antigrav(
						mass_point_index,
						&collision,
						probe_length*collision.t - mass_point_definition->radius,
						powered_mass_point_definition->antigrav_height)
#endif
					)
				{
					real height = probe_length*collision.t - mass_point_definition->radius;
					real alignment = pin_fraction(
						mass_point->up.k,
						powered_mass_point_definition->antigrav_normal_k0,
						powered_mass_point_definition->antigrav_normal_k1);
					real ground_effect = height <= 0.0f ?
						1.0f : 1.0f - height/powered_mass_point_definition->antigrav_height;
					real magnitude = (ground_effect*ground_effect*global_gravity -
						dot_product3d(&collision.plane.n, &mass_point->velocity)*
							powered_mass_point_definition->antigrav_damp_fraction)*
						powered_mass_point->antigrav_fraction*
						powered_mass_point_definition->antigrav_strength*
						physics->mass*alignment;
					real_vector3d antigrav_force;

					scale_vector3d(&collision.plane.n, magnitude, &antigrav_force);
					add_vectors3d(&mass_point->powered_force, &antigrav_force, &mass_point->powered_force);
					SET_FLAG(mass_point->flags, _point_antigraving_bit, TRUE);
				}
			}
		}

		add_vectors3d(&mass_point->normal_force, &mass_point->ground_friction.friction, &mass_point->force);
		add_vectors3d(&mass_point->force, &mass_point->water_pressure, &mass_point->force);
		add_vectors3d(&mass_point->force, &mass_point->water_friction.friction, &mass_point->force);
		add_vectors3d(&mass_point->force, &mass_point->air_friction.friction, &mass_point->force);
		add_vectors3d(&mass_point->force, &mass_point->powered_force, &mass_point->force);
		cross_product3d(&mass_point->radius, &mass_point->force, &mass_point->torque);

		add_vectors3d(total_force, &mass_point->force, total_force);
		add_vectors3d(total_torque, &mass_point->torque, total_torque);
	}

	return;
}

#ifdef HALO_N64
/* whether a biped's pill, whose base is not in the vehicle, touches it: the
vehicle's features around it in the shared list, which is free again before the
biped is pushed, hurt or killed (not in the caller's code for that) */
static __attribute__((noinline)) boolean n64_biped_pill_touches(
	struct collision_model_instance const *instance,
	real_point3d const *base,
	real height,
	real width)
{
	struct collision_feature_list *features = n64_shared_features_take();
	struct collision_plane collision_plane;
	real_point3d center;
	boolean result;

	collision_features_new(features);
	set_real_point3d(&center, base->x, base->y, base->z + height*0.5f);
	collision_model_get_features_in_sphere(
		instance,
		&center,
		height*0.5f + width,
		height,
		MAX(width - 0.015625f, 0.015625f),
		features);
	result = collision_features_test_point(features, base, &collision_plane);
	n64_shared_features_give();

	return result;
}
#endif

static boolean physics_compute_biped_collision(
	struct collision_model_instance *instance,
	long biped_index)
{
	static real scales[] = { 0.5f, 0.25f, 1.0f };
	boolean collision = FALSE;
	real_point3d base;
	real height;
	real width;

	biped_get_physics_pill(biped_index, &base, &height, &width);

	if (collision_model_test_point(instance, &base))
	{
		collision = TRUE;
	}
#ifdef HALO_N64
	else if (n64_biped_pill_touches(instance, &base, height, width))
	{
		collision = TRUE;
	}
#else
	else
	{
		struct collision_feature_list features;
		struct collision_plane collision_plane;
		real_point3d center;
		real radius;
		real feature_width;

		collision_features_new(&features);
		set_real_point3d(&center, base.x, base.y, base.z + height*0.5f);
		radius = height*0.5f + width;
		feature_width = MAX(width - 0.015625f, 0.015625f);
		collision_model_get_features_in_sphere(
			instance,
			&center,
			radius,
			height,
			feature_width,
			&features);
		if (collision_features_test_point(&features, &base, &collision_plane))
			collision = TRUE;
	}
#endif

	if (collision)
	{
		struct unit_datum *vehicle = vehicle_get(instance->object_index);
		struct biped_datum *biped = biped_get(biped_index);
		real vehicle_speed = magnitude3d(&vehicle->object.translational_velocity);
		real_vector3d acceleration;
		real_point3d new_position;
		boolean cause_damage = TRUE;

		vector_from_points3d(
			&vehicle->object.bounding_sphere_center,
			&biped->object.bounding_sphere_center,
			&acceleration);
		normalize3d(&acceleration);
		acceleration.k += 0.8f;
		normalize3d(&acceleration);
		scale_vector3d(&acceleration, MAX(vehicle_speed, 0.1f), &acceleration);
		add_vectors3d(&acceleration, &vehicle->object.translational_velocity, &acceleration);
		scale_vector3d(&acceleration, 0.5f, &acceleration);
		biped_accelerate(biped_index, &acceleration);

		base.x += acceleration.i*2.0f;
		base.y += acceleration.j*2.0f;
		base.z += acceleration.k*2.0f;

		if (collision_fix_pill(
				_collision_test_for_bipeds_living_flags,
				&base,
				width*2.0f,
				height,
				width,
				biped_index,
				&new_position))
		{
			new_position.z -= width;
			object_translate(biped_index, &new_position, NULL);

			cause_damage =
				(instance->object_index != biped->unit.last_vehicle_index ||
					game_time_get() > biped->unit.game_time_at_last_vehicle_exit + 90) &&
				(vehicle_speed > 0.06666667f ||
					distance_squared3d(
						(real_point3d const *)&vehicle->object.translational_velocity,
						(real_point3d const *)&biped->object.translational_velocity) > 0.0011111111f);
		}

		if (cause_damage)
		{
			struct game_globals_falling_damage *falling_damage = TAG_BLOCK_GET_ELEMENT(
				&scenario_get_game_globals()->falling_damage,
				0,
				struct game_globals_falling_damage);

			if (falling_damage->vehicle_collision_damage.index != NONE)
			{
				long responsible_object_index = instance->object_index;
				struct object_datum *responsible_object = (struct object_datum *)vehicle;
				struct damage_data damage;

				if (vehicle->unit.driver_object_index != NONE)
				{
					responsible_object_index = vehicle->unit.driver_object_index;
					responsible_object = object_get(responsible_object_index);
				}

				damage_data_new(&damage, falling_damage->vehicle_collision_damage.index);
				damage.scale = 1.0f;
				SET_FLAG(damage.flags, _damage_area_of_effect_bit, TRUE);
				damage.owner_player_index = responsible_object->object.owner_player_index;
				damage.owner_object_index = responsible_object->object.owner_object_index != NONE ?
					responsible_object->object.owner_object_index : responsible_object_index;
				damage.owner_team_index = responsible_object->object.owner_team_index;
				damage.origin = biped->object.bounding_sphere_center;
				damage.epicenter = vehicle->object.bounding_sphere_center;
				damage.direction = acceleration;
				normalize3d(&damage.direction);
				object_cause_damage(&damage, biped_index, NONE, NONE, NONE, NULL);
			}

			if (falling_damage->vehicle_killed_unit_damage_effect.index != NONE)
			{
				struct unit_definition *unit_definition = unit_definition_get(biped->definition_index);
				struct damage_data damage;

				damage_data_new(&damage, falling_damage->vehicle_killed_unit_damage_effect.index);
				match_assert(
					"c:\\halo\\SOURCE\\physics\\physics.c",
					830,
					unit_definition->unit.blip_type>=0 && unit_definition->unit.blip_type<NUMBEROF(scales));
				damage.scale = scales[unit_definition->unit.blip_type];
				damage.origin = biped->object.bounding_sphere_center;
				scale_vector3d(&acceleration, -1.0f, &damage.direction);
				object_cause_damage(&damage, instance->object_index, NONE, NONE, NONE, NULL);
			}
		}
	}

	return collision;
}

#ifdef HALO_N64
/* the way that a place of a vehicle goes in a tick */
static void n64_vehicle_point_velocity(
	struct vehicle_datum const *vehicle,
	real_point3d const *point,
	real_vector3d *velocity)
{
	real_vector3d radius;

	/* (one at rest stands still, whatever speed it has left) */
	if (TEST_FLAG(vehicle->object.flags, _object_at_rest_bit))
	{
		set_real_vector3d(velocity, 0.0f, 0.0f, 0.0f);
		return;
	}
	vector_from_points3d(&vehicle->object.position, point, &radius);
	cross_product3d(&vehicle->object.angular_velocity, &radius, velocity);
	add_vectors3d(velocity, &vehicle->object.translational_velocity, velocity);
}

/* how many ticks ago the other vehicle's last step was.  (Halo works a pair out
once a tick, for the one with the higher index, when both have moved) */
static short n64_vehicle_behind(
	long object_index,
	long other_index)
{
	long index = DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index);
	long other = DATUM_INDEX_TO_ABSOLUTE_INDEX(other_index);
	long interval = n64_vehicle_sample_ticks(object_index, game_time_get());

	return (short)((other - index) & (interval - 1));
}
#endif

static boolean physics_compute_vehicle_collision(
	struct physics_instance const *instance0,
	struct physics_instance const *instance1)
{
	boolean collision = FALSE;
	struct vehicle_datum *object0 = vehicle_datum_get(instance0->object_index);
	struct vehicle_datum *object1 = vehicle_datum_get(instance1->object_index);
	real mass_scale = square_root(instance0->physics->mass * instance1->physics->mass);
	real_vector3d force0;
	real_vector3d force1;
	real_vector3d torque0;
	real_vector3d torque1;
	short mass_point0_index;
#ifdef HALO_N64
	/* (the ticks that the other one's place is old) */
	short const behind = TEST_FLAG(object1->object.flags, _object_at_rest_bit) ? 0 :
		n64_vehicle_behind(instance0->object_index, instance1->object_index);
	/* (how much they can come nearer until the step's last tick) */
	real reach =
		(n64_step.ticks - 1)*(magnitude3d(&object0->object.translational_velocity) +
			magnitude3d(&object0->object.angular_velocity)*object0->object.bounding_sphere_radius) +
		(n64_step.ticks - 1 + behind)*(magnitude3d(&object1->object.translational_velocity) +
			magnitude3d(&object1->object.angular_velocity)*object1->object.bounding_sphere_radius);
	/* (in a step of more than two ticks, the pushes of each tick change the
	speed between the two before the next one: that speed, and its way so far) */
	real_vector3d gained, apart, pushed;
	short first, last;
#endif

	set_real_vector3d(&force0, 0.0f, 0.0f, 0.0f);
	set_real_vector3d(&force1, 0.0f, 0.0f, 0.0f);
	set_real_vector3d(&torque0, 0.0f, 0.0f, 0.0f);
	set_real_vector3d(&torque1, 0.0f, 0.0f, 0.0f);

#ifdef HALO_N64
	set_real_vector3d(&gained, 0.0f, 0.0f, 0.0f);
	set_real_vector3d(&apart, 0.0f, 0.0f, 0.0f);
	for (first = 0; first < n64_step.ticks; first = last)
	{
	last = n64_step.ticks > 2 ? first + 1 : n64_step.ticks;
	pushed = force0;
#endif
	for (mass_point0_index = 0;
		mass_point0_index < instance0->physics->mass_points.count;
		mass_point0_index++)
	{
		struct mass_point_definition const *mass_point0 = TAG_BLOCK_GET_ELEMENT(
			&instance0->physics->mass_points,
			mass_point0_index,
			struct mass_point_definition);
		real_point3d point0;
		short mass_point1_index;

		matrix4x3_transform_point(&instance0->world_matrix, &mass_point0->position, &point0);

		for (mass_point1_index = 0;
			mass_point1_index < instance1->physics->mass_points.count;
			mass_point1_index++)
		{
			struct mass_point_definition const *mass_point1 = TAG_BLOCK_GET_ELEMENT(
				&instance1->physics->mass_points,
				mass_point1_index,
				struct mass_point_definition);
			real radius = mass_point0->radius + mass_point1->radius;
			real_point3d point1;
			real_vector3d direction;
			real distance;

			matrix4x3_transform_point(&instance1->world_matrix, &mass_point1->position, &point1);
			vector_from_points3d(&point0, &point1, &direction);
#ifdef HALO_N64
			/* (Halo pushes two vehicles that overlap apart in every tick: here
			come the pushes of all the step's ticks, each one from where the
			two points are then if they go on as they go now) */
			real_vector3d const between = direction;
			real_vector3d velocity0, velocity1, way;
			short tick;

			if (magnitude_squared3d(&between) >= (radius + reach)*(radius + reach))
				continue;
			set_real_vector3d(&way, 0.0f, 0.0f, 0.0f);
			if (n64_step.ticks > 1 || behind)
			{
				n64_vehicle_point_velocity(object0, &point0, &velocity0);
				n64_vehicle_point_velocity(object1, &point1, &velocity1);
				scale_vector3d(&velocity1, -(real)behind, &way);
			}
			for (tick = 0; tick < last; tick++)
			{
			/* (the way of point0 until then, as the other vehicle sees it) */
			if (tick)
			{
				way.i += velocity0.i - velocity1.i;
				way.j += velocity0.j - velocity1.j;
				way.k += velocity0.k - velocity1.k;
			}
			if (tick < first)
				continue;
			if (first)
				add_vectors3d(&way, &apart, &way);
			if (tick || behind)
				subtract_vectors3d(&between, &way, &direction);
#endif
			distance = normalize3d(&direction);

			if (distance < radius && distance > 0.0f)
			{
				real penetration = (radius - distance) * 0.5f;
				real force_magnitude = 2.0f * mass_scale * global_gravity /
					global_physics_collision_depth * penetration;
				real_vector3d collision_force0;
				real_vector3d collision_force1;
				real_point3d collision_point;
				real_vector3d radius0;
				real_vector3d radius1;
				real_vector3d collision_torque0;
				real_vector3d collision_torque1;

				scale_vector3d(&direction, -force_magnitude, &collision_force0);
				scale_vector3d(&direction, force_magnitude, &collision_force1);
				point_from_line3d(&point0, &direction, mass_point0->radius - penetration, &collision_point);
				vector_from_points3d(&object0->object.position, &collision_point, &radius0);
				vector_from_points3d(&object1->object.position, &collision_point, &radius1);
#ifdef HALO_N64
				add_vectors3d(&radius1, &way, &radius1);
#endif
				cross_product3d(&radius0, &collision_force0, &collision_torque0);
				cross_product3d(&radius1, &collision_force1, &collision_torque1);
				add_vectors3d(&force0, &collision_force0, &force0);
				add_vectors3d(&force1, &collision_force1, &force1);
				add_vectors3d(&torque0, &collision_torque0, &torque0);
				add_vectors3d(&torque1, &collision_torque1, &torque1);
				collision = TRUE;
			}
#ifdef HALO_N64
			}
#endif
		}
	}

#ifdef HALO_N64
	subtract_vectors3d(&force0, &pushed, &pushed);
	scale_vector3d(&pushed, 1.0f/instance0->physics->mass + 1.0f/instance1->physics->mass, &pushed);
	add_vectors3d(&gained, &pushed, &gained);
	add_vectors3d(&apart, &gained, &apart);
	}
#endif

	if (collision)
	{
#ifdef HALO_N64
		n64_vehicle_moved_by_vehicle(instance0->object_index, instance1->object_index);
#endif
		add_vectors3d(&object0->vehicle.collision_force, &force0, &object0->vehicle.collision_force);
		add_vectors3d(&object0->vehicle.collision_torque, &torque0, &object0->vehicle.collision_torque);
		SET_FLAG(object0->object.flags, _object_at_rest_bit, FALSE);

		if (!(instance1->physics->radius > 0.0f))
		{
#ifdef HALO_N64
			n64_vehicle_moved_by_vehicle(instance1->object_index, instance0->object_index);
#endif
			add_vectors3d(&object1->vehicle.collision_force, &force1, &object1->vehicle.collision_force);
			add_vectors3d(&object1->vehicle.collision_torque, &torque1, &object1->vehicle.collision_torque);
			SET_FLAG(object1->object.flags, _object_at_rest_bit, FALSE);
		}
	}

	return collision;
}

#ifdef HALO_N64
/* (its list of objects is not in the frame of physics_update, which the rest of
a vehicle's step stands on) */
__attribute__((noinline))
#endif
static void physics_compute_unit_collisions(
	long vehicle_index)
{
	struct collision_model_instance collision_instance;
	struct physics_instance vehicle_physics;
#ifdef HALO_N64
	/* (objects_in_sphere gives each object once: the map's most is enough) */
	long object_indices[MAXIMUM_OBJECTS_PER_MAP];
	/* (the instance takes the vehicle's nodes, whose pose may wait for the end
	of its update, n64_vehicle_set_position: made when a biped is near) */
	boolean const model_instance_valid = object_definition_get(
		object_get(vehicle_index)->definition_index)->object.collision_model.index != NONE;
	boolean model_instance_made = FALSE;
#else
	long object_indices[2048];
	boolean model_instance_valid = collision_model_instance_new(
		&collision_instance,
		vehicle_index);
#endif
	struct unit_datum *vehicle;
	short object_count;
	short object_number;

	if (!physics_instance_new(&vehicle_physics, vehicle_index))
		return;

	vehicle = vehicle_get(vehicle_index);
	object_count = objects_in_sphere(
		_object_mask_biped,
		_object_mask_vehicle + (model_instance_valid ? _object_mask_biped : 0),
		&vehicle->object.location,
		&vehicle->object.bounding_sphere_center,
		vehicle->object.bounding_sphere_radius,
		object_indices,
		NUMBEROF(object_indices));

	for (object_number = 0; object_number < object_count; object_number++)
	{
		long object_index = object_indices[object_number];
		struct object_header_datum *object_header = object_header_get(object_index);

		switch (object_header->type)
		{
		case _object_type_biped:
		{
			struct biped_datum *biped = biped_get(object_index);

			match_assert(
				"c:\\halo\\SOURCE\\physics\\physics.c",
				669,
				model_instance_valid);
#ifdef HALO_N64
			if (!TEST_FLAG(biped->object.damage_flags, _object_dead_bit) && !model_instance_made)
				model_instance_made = collision_model_instance_new(&collision_instance, vehicle_index);
#endif
			if (!TEST_FLAG(biped->object.damage_flags, _object_dead_bit))
				physics_compute_biped_collision(&collision_instance, object_index);
			break;
		}

		case _object_type_vehicle:
		{
			if (object_index != vehicle_index)
			{
				struct physics_instance other_physics;

				if (physics_instance_new(&other_physics, object_index))
				{
					struct unit_datum *other_vehicle = vehicle_get(object_index);

					if (DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) <
						DATUM_INDEX_TO_ABSOLUTE_INDEX(vehicle_index) ||
						TEST_FLAG(other_vehicle->object.flags, _object_at_rest_bit) ||
						other_physics.physics->radius > 0.0f)
					{
						physics_compute_vehicle_collision(&vehicle_physics, &other_physics);
					}
				}
			}
			break;
		}

		default:
			break;
		}
	}

	return;
}

static void rotate_vectors3d_by_angular_velocity(
	real_vector3d const *forward,
	real_vector3d const *up,
	real_vector3d const *angular_velocity,
	real_vector3d *rotated_forward,
	real_vector3d *rotated_up)
{
	real_vector3d axis = *angular_velocity;
	real magnitude = normalize3d(&axis);

	match_assert("c:\\halo\\SOURCE\\physics\\physics.c", 944, forward!=rotated_forward);
	match_assert("c:\\halo\\SOURCE\\physics\\physics.c", 945, up!=rotated_up);

	if (magnitude != 0.0f)
	{
		real_matrix4x3 rotation;
		real dot;

		matrix4x3_rotation_from_axis_and_angle(
			&rotation,
			&axis,
			sine(magnitude),
			cosine(magnitude));
		matrix4x3_transform_vector(&rotation, forward, rotated_forward);
		matrix4x3_transform_vector(&rotation, up, rotated_up);
		normalize3d(rotated_forward);

		dot = -dot_product3d(rotated_up, rotated_forward);
		rotated_up->i += dot*rotated_forward->i;
		rotated_up->j += dot*rotated_forward->j;
		rotated_up->k += dot*rotated_forward->k;
		normalize3d(rotated_up);
	}
	else
	{
		*rotated_forward = *forward;
		*rotated_up = *up;
	}

	match_assert_valid_real_vector3d_axes2(
		"c:\\halo\\SOURCE\\physics\\physics.c",
		965,
		rotated_forward,
		rotated_up);

	return;
}

void physics_update_new(
	struct physics_instance const *instance,
	struct powered_mass_point_datum const *powered_mass_points,
	struct mass_point_datum const *mass_points,
	real_vector3d const *total_force,
	real_vector3d const *total_torque)
{
	struct vehicle_datum *vehicle = vehicle_datum_get(instance->object_index);
	real_vector3d linear_acceleration;
	real_vector3d linear_velocity;
	real_point3d position;
	real_vector3d angular_acceleration;
	real_vector3d angular_velocity;
	real_vector3d forward;
	real_vector3d up;
	short mass_point_index;

	match_assert(
		"c:\\halo\\SOURCE\\physics\\physics.c",
		986,
		instance->physics->mass>0.0f);

	scale_vector3d(total_force, 1.0f/instance->physics->mass, &linear_acceleration);
	match_assert_valid_real_vector3d(
		"c:\\halo\\SOURCE\\physics\\physics.c",
		990,
		&linear_acceleration);

	add_vectors3d(&linear_acceleration, &vehicle->object.translational_velocity, &linear_velocity);
	match_assert_valid_real_vector3d(
		"c:\\halo\\SOURCE\\physics\\physics.c",
		994,
		&linear_velocity);

	position.x = vehicle->object.position.x + linear_velocity.i;
	position.y = vehicle->object.position.y + linear_velocity.j;
	position.z = vehicle->object.position.z + linear_velocity.k;

	{
		real_matrix3x3 frame;
		real_matrix3x3 world_inverse_inertia;

		matrix3x3_from_forward_and_up(
			&frame,
			&vehicle->object.forward,
			&vehicle->object.up);
		matrix3x3_multiply(
			&frame,
			TAG_BLOCK_GET_ELEMENT(
				&instance->physics->inertial_matrix,
				1,
				real_matrix3x3),
			&world_inverse_inertia);
		matrix3x3_multiply(
			&world_inverse_inertia,
			matrix3x3_transpose(&frame, &frame),
			&world_inverse_inertia);
		matrix3x3_transform_vector(
			&world_inverse_inertia,
			total_torque,
			&angular_acceleration);
	}

	match_assert_valid_real_vector3d(
		"c:\\halo\\SOURCE\\physics\\physics.c",
		1008,
		&angular_acceleration);

	add_vectors3d(&angular_acceleration, &vehicle->object.angular_velocity, &angular_velocity);
	match_assert_valid_real_vector3d(
		"c:\\halo\\SOURCE\\physics\\physics.c",
		1012,
		&angular_velocity);

	rotate_vectors3d_by_angular_velocity(
		&vehicle->object.forward,
		&vehicle->object.up,
		&angular_velocity,
		&forward,
		&up);

	vehicle->object.translational_velocity = linear_velocity;
	vehicle->object.angular_velocity = angular_velocity;
#ifdef HALO_N64
	/* (the test below is of the whole step's way) */
	vehicle->object.position = n64_step.position;
	vehicle->object.forward = n64_step.forward;
	vehicle->object.up = n64_step.up;
	add_vectors3d(&n64_step.turn, &angular_velocity, &n64_step.turn);
#endif

	if (debug_physics_disable_penetration_freeze)
	{
		object_set_position(instance->object_index, &position, &forward, &up);
	}
	else
	{
		short passes_remaining = 4;
		unsigned long stuck_mass_point_flags;
#ifdef HALO_N64
		/* (each pass's rays run from the mass points where they are to where
		they would go: about the points' reach from the old physics origin
		and from the pass's: collisions.c, n64_near_list_objects) */
		real points_reach = n64_physics_reach(instance, mass_points);
#endif

		while (passes_remaining-- > 0)
		{
			boolean found_collision = FALSE;
			real_vector3d worst_delta;
			struct collision_result worst_collision;
			real_matrix4x3 world_matrix;
			real_point3d center_of_mass;

			stuck_mass_point_flags = 0;
			matrix4x3_from_point_and_vectors(&world_matrix, &position, &forward, &up);
			set_real_point3d(&center_of_mass,
				-instance->physics->center_of_mass.x,
				-instance->physics->center_of_mass.y,
				-instance->physics->center_of_mass.z);
			matrix4x3_transform_point(&world_matrix, &center_of_mass, &center_of_mass);
			world_matrix.position = center_of_mass;
#ifdef HALO_N64
			{
				real reach = points_reach + distance3d(&instance->world_matrix.position, &center_of_mass);

				/* (the ground planes' list, or one around a way that is
				longer than it has room for) */
				if (!n64_collision_near_list_resume(n64_step.near_list, &instance->world_matrix.position, reach))
				{
					n64_collision_near_list_begin_types(
						n64_step.near_list,
						&instance->world_matrix.position,
						reach,
						N64_VEHICLE_QUERY_TYPES);
				}
			}
#endif

			for (mass_point_index = 0;
				mass_point_index < instance->physics->mass_points.count;
				mass_point_index++)
			{
				struct mass_point_definition const *mass_point_definition = TAG_BLOCK_GET_ELEMENT(
					&instance->physics->mass_points,
					mass_point_index,
					struct mass_point_definition);
				struct mass_point_datum const *mass_point = mass_points + mass_point_index;
				real_point3d swept_position;
				real_vector3d delta;
				struct collision_result collision;

				matrix4x3_transform_point(
					&world_matrix,
					&mass_point_definition->position,
					&swept_position);
				vector_from_points3d(&mass_point->position, &swept_position, &delta);

				if (collision_test_vector(
						_collision_test_for_vehicles_flags |
							FLAG(_collision_test_front_facing_surfaces_bit),
						&mass_point->position,
						&delta,
						instance->object_index,
						&collision))
				{
					SET_FLAG(stuck_mass_point_flags, mass_point_index, TRUE);

					if (!found_collision || worst_collision.t > collision.t)
					{
						found_collision = TRUE;
						worst_delta = delta;
						worst_collision = collision;
					}
				}
			}
#ifdef HALO_N64
			n64_collision_near_list_end();
#endif

			if (!found_collision)
			{
#ifdef HALO_N64
				/* (the list stands: the vehicle, which its queries ignore,
				is all that moves in the clusters' lists) */
				unsigned long const changes = n64_cluster_partition_changes;

				n64_vehicle_set_position(instance->object_index, &position, &forward, &up);
				if (n64_step.near_list->partition_changes == changes)
					n64_step.near_list->partition_changes = n64_cluster_partition_changes;
#else
				object_set_position(instance->object_index, &position, &forward, &up);
#endif
				break;
			}
			else
			{
				real normal_dot_delta = dot_product3d(&worst_delta, &worst_collision.plane.n);
				real epsilon = (real)(normal_dot_delta != 0.0f ?
					0.0078125/fabs(normal_dot_delta) : 0.03125);
				real t = MAX(worst_collision.t - epsilon, 0.0f);
				real normal_dot_velocity = dot_product3d(&worst_collision.plane.n, &linear_velocity);

#ifdef HALO_N64
				/* (Halo's way is its speed; a step's is that of all its ticks,
				which can go into a surface that the last one leaves) */
				real_vector3d way;
				real normal_dot_way;

				vector_from_points3d(&vehicle->object.position, &position, &way);
				normal_dot_way = dot_product3d(&worst_collision.plane.n, &way);
				if (normal_dot_way < 0.0f)
				{
					PHYSICS_POINT_FROM_LINE3D(
						&position,
						&worst_collision.plane.n,
						(t - 1.0f)*normal_dot_way,
						&position);
				}
#endif

				if (normal_dot_velocity < 0.0f)
				{
					PHYSICS_POINT_FROM_LINE3D(
						&linear_velocity,
						&worst_collision.plane.n,
						(t - 1.0f)*normal_dot_velocity,
						&linear_velocity);
					vehicle->object.translational_velocity = linear_velocity;
#ifndef HALO_N64
					position.x = vehicle->object.position.x + linear_velocity.i;
					position.y = vehicle->object.position.y + linear_velocity.j;
					position.z = vehicle->object.position.z + linear_velocity.k;
#endif
				}

				scale_vector3d(&angular_velocity, t, &angular_velocity);
				vehicle->object.angular_velocity = angular_velocity;
#ifdef HALO_N64
				scale_vector3d(&n64_step.turn, t, &n64_step.turn);
				rotate_vectors3d_by_angular_velocity(
					&vehicle->object.forward,
					&vehicle->object.up,
					&n64_step.turn,
					&forward,
					&up);
#else
				rotate_vectors3d_by_angular_velocity(
					&vehicle->object.forward,
					&vehicle->object.up,
					&angular_velocity,
					&forward,
					&up);
#endif
			}
		}

		vehicle->vehicle.stuck_mass_point_flags = stuck_mass_point_flags;
	}

	{
		short at_rest_count = 0;
		short on_ground_count = 0;
		short on_volatile_surface_count = 0;
		short in_water_count = 0;

		for (mass_point_index = 0;
			mass_point_index < instance->physics->mass_points.count;
			mass_point_index++)
		{
			struct mass_point_datum const *mass_point = mass_points + mass_point_index;

			at_rest_count += TEST_FLAG(mass_point->flags, _point_at_rest_bit);
			on_ground_count += TEST_FLAG(mass_point->flags, _point_on_ground_bit);
			on_volatile_surface_count += TEST_FLAG(mass_point->flags, _point_on_volatile_surface_bit);
			in_water_count += TEST_FLAG(mass_point->flags, _point_in_water_bit);
		}

		SET_FLAG(
			vehicle->object.flags,
			_object_at_rest_bit,
			at_rest_count == instance->physics->mass_points.count &&
			on_ground_count >= 3 &&
			on_volatile_surface_count == 0 &&
			magnitude_squared3d(&linear_velocity) <= 0.0011111111f &&
			magnitude_squared3d(&angular_velocity) <= 0.0027415568f &&
			magnitude_squared3d(&linear_acceleration) <= 0.00000030864197f &&
			magnitude_squared3d(&angular_acceleration) <= 0.0000030461742f);
		SET_FLAG(vehicle->object.flags, _object_on_ground_bit, on_ground_count > 0);
		SET_FLAG(vehicle->object.flags, _object_on_media_bit, in_water_count > 0);
		SET_FLAG(vehicle->object.flags, _object_partially_under_media_bit, in_water_count > 0);
		SET_FLAG(
			vehicle->object.flags,
			_object_wholly_under_media_bit,
			in_water_count == instance->physics->mass_points.count);
	}

	return;
}

/* NonMatching: the owner-safe natural reconstruction is 0x14A0 bytes with 114
 * relocations versus the January target's 0x1430 bytes and 115 relocations.
 * Its final axes predicate also falls out of line after the earlier codegen
 * divergence, so this coherent candidate is parked without schedule tuning. */
static void physics_update_old(
	long object_index,
	struct powered_mass_point_datum *powered_mass_points,
	struct mass_point_datum *mass_points,
	real_vector3d const *magic_force,
	real_vector3d const *magic_torque)
{
	struct object_datum *object = object_get(object_index);
	struct object_definition const *object_definition = object_definition_get(object->definition_index);
	struct physics_definition const *physics = physics_definition_get(
		object_definition->object.physics.index);
	real gravity = physics->gravity_scale*global_gravity;
	real_matrix4x3 world_matrix;
	real_vector3d total_force = { 0.0f, 0.0f, -physics->mass*gravity };
	real_vector3d total_torque = { 0.0f, 0.0f, 0.0f };
	real_vector3d translational_acceleration = { 0.0f, 0.0f, 0.0f };
	real_vector3d angular_acceleration = { 0.0f, 0.0f, 0.0f };
	short stopped_mass_point_count = 0;
	short grounded_mass_point_count = 0;
	short volatile_mass_point_count = 0;
	short submerged_mass_point_count = 0;
	short mass_point_index;

	matrix4x3_from_point_and_vectors(
		&world_matrix,
		&object->object.position,
		&object->object.forward,
		&object->object.up);

	if (powered_mass_points)
	{
		short powered_mass_point_index;

		for (powered_mass_point_index = 0;
			powered_mass_point_index < physics->powered_mass_points.count;
			powered_mass_point_index++)
		{
			struct powered_mass_point_datum *powered_mass_point =
				powered_mass_points + powered_mass_point_index;

			matrix4x3_rotation_from_quaternion(
				&powered_mass_point->rotation_matrix,
				&powered_mass_point->rotation);
			matrix4x3_transpose(&powered_mass_point->rotation_matrix);
		}
	}

	memset(mass_points, 0, sizeof(struct mass_point_datum)*physics->mass_points.count);

	if (magic_force)
	{
		match_assert_valid_real_vector3d(
			"c:\\halo\\SOURCE\\physics\\physics.c",
			1255,
			magic_force);
		add_vectors3d(&total_force, magic_force, &total_force);
	}
	if (magic_torque)
	{
		match_assert_valid_real_vector3d(
			"c:\\halo\\SOURCE\\physics\\physics.c",
			1261,
			magic_torque);
		total_torque = *magic_torque;
	}

	for (mass_point_index = 0;
		mass_point_index < physics->mass_points.count;
		mass_point_index++)
	{
		struct mass_point_definition const *mass_point_definition = TAG_BLOCK_GET_ELEMENT(
			&physics->mass_points,
			mass_point_index,
			struct mass_point_definition);
		struct mass_point_datum *mass_point = mass_points + mass_point_index;
		struct powered_mass_point_definition const *powered_mass_point_definition = NULL;
		struct powered_mass_point_datum *powered_mass_point = NULL;
		real_point3d local_position;

		if (mass_point_definition->powered_mass_point_index != NONE && powered_mass_points)
		{
			powered_mass_point_definition = TAG_BLOCK_GET_ELEMENT(
				&physics->powered_mass_points,
				mass_point_definition->powered_mass_point_index,
				struct powered_mass_point_definition);
			if (powered_mass_point_definition)
			{
				powered_mass_point =
					powered_mass_points + mass_point_definition->powered_mass_point_index;
			}
		}

		mass_point->flags = 0;
		local_position.x = mass_point_definition->position.x - physics->center_of_mass.x;
		local_position.y = mass_point_definition->position.y - physics->center_of_mass.y;
		local_position.z = mass_point_definition->position.z - physics->center_of_mass.z;
		matrix4x3_transform_point(&world_matrix, &local_position, &mass_point->position);

		if (powered_mass_point)
		{
			real_matrix4x3 powered_matrix;

			matrix4x3_multiply(
				&world_matrix,
				&powered_mass_point->rotation_matrix,
				&powered_matrix);
			matrix4x3_transform_normal(
				&powered_matrix,
				&mass_point_definition->forward,
				&mass_point->forward);
			matrix4x3_transform_normal(
				&powered_matrix,
				&mass_point_definition->up,
				&mass_point->up);
		}
		else
		{
			matrix4x3_transform_normal(
				&world_matrix,
				&mass_point_definition->forward,
				&mass_point->forward);
			matrix4x3_transform_normal(
				&world_matrix,
				&mass_point_definition->up,
				&mass_point->up);
		}

		scenario_location_from_point(&mass_point->location, &mass_point->position);
		vector_from_points3d(&object->object.position, &mass_point->position, &mass_point->radius);
		cross_product3d(&object->object.angular_velocity, &mass_point->radius, &mass_point->velocity);
		add_vectors3d(
			&object->object.translational_velocity,
			&mass_point->velocity,
			&mass_point->velocity);

		compute_ground_plane(object_index, mass_point, mass_point_definition);
		mass_point->water_depth = scenario_location_water_depth(
			&mass_point->location,
			&mass_point->position);

		if (mass_point->ground_depth > 0.0f && physics->ground_depth > 0.0f)
		{
			real normal_velocity = dot_product3d(
				&mass_point->velocity,
				&mass_point->ground_plane.n);
			real ground_scale = -mass_point_definition->mass*physics->ground_friction;

			mass_point->normal_force_magnitude = physics->mass*(
				global_gravity/physics->ground_depth*mass_point->ground_depth -
				normal_velocity*physics->ground_damp_fraction);
			scale_vector3d(
				&mass_point->ground_plane.n,
				mass_point->normal_force_magnitude,
				&mass_point->normal_force);
			scale_vector3d(
				&mass_point->ground_plane.n,
				-normal_velocity,
				&mass_point->velocity_relative_to_ground);
			add_vectors3d(
				&mass_point->velocity_relative_to_ground,
				&mass_point->velocity,
				&mass_point->velocity_relative_to_ground);
			scale_vector3d(
				&mass_point->velocity_relative_to_ground,
				ground_scale,
				&mass_point->ground_friction.friction);

			if (powered_mass_point_definition &&
				TEST_FLAG(
					powered_mass_point_definition->flags,
					_powered_mass_point_ground_friction_bit) &&
				powered_mass_point->ground_friction_velocity != 0.0f)
			{
				real fraction = pin_fraction(
					mass_point->ground_plane.n.k,
					physics->ground_normal_k0,
					physics->ground_normal_k1);
				real alignment = PIN(
					dot_product3d(&mass_point->up, &mass_point->ground_plane.n),
					0.0f,
					1.0f);
				real weight = alignment*alignment*fraction*fraction*ground_scale;
				real_vector3d powered_velocity;
				real_vector3d projected_velocity;

				scale_vector3d(
					&mass_point->forward,
					-powered_mass_point->ground_friction_velocity,
					&powered_velocity);
				scale_vector3d(
					&mass_point->ground_plane.n,
					-dot_product3d(&powered_velocity, &mass_point->ground_plane.n),
					&projected_velocity);
				add_vectors3d(&projected_velocity, &powered_velocity, &projected_velocity);
				add_vectors3d(
					&mass_point->velocity_relative_to_ground,
					&projected_velocity,
					&mass_point->velocity_relative_to_ground);
				scale_vector3d(&projected_velocity, weight, &projected_velocity);
				add_vectors3d(
					&mass_point->ground_friction.friction,
					&projected_velocity,
					&mass_point->ground_friction.friction);
			}

			if (mass_point->ground_material_type == _material_ice)
			{
				friction_evaluate(
					mass_point_definition->friction_type,
					mass_point_definition->friction_parallel_scale*0.125f,
					mass_point_definition->friction_perpendicular_scale*0.125f,
					&mass_point->ground_friction,
					&mass_point->forward,
					&mass_point->up);
			}
			else
			{
				friction_evaluate(
					mass_point_definition->friction_type,
					mass_point_definition->friction_parallel_scale,
					mass_point_definition->friction_perpendicular_scale,
					&mass_point->ground_friction,
					&mass_point->forward,
					&mass_point->up);
			}
		}

		if (mass_point->water_depth > 0.0f)
		{
			real depth_fraction = mass_point->water_depth >= physics->water_depth ?
				1.0f : mass_point->water_depth/physics->water_depth;
			real water_scale = -mass_point_definition->mass*physics->water_friction;

			if (mass_point_definition->density > 0.0f && physics->water_depth > 0.0f)
			{
				mass_point->water_pressure_magnitude =
					mass_point_definition->mass/mass_point_definition->density*
					physics->water_density*depth_fraction*gravity;
				set_real_vector3d(
					&mass_point->water_pressure,
					0.0f,
					0.0f,
					mass_point->water_pressure_magnitude);
			}

			if (powered_mass_point_definition &&
				TEST_FLAG(
					powered_mass_point_definition->flags,
					_powered_mass_point_water_friction_bit) &&
				powered_mass_point->water_friction_velocity != 0.0f)
			{
				real_vector3d powered_velocity;

				scale_vector3d(
					&mass_point->forward,
					-powered_mass_point->water_friction_velocity,
					&powered_velocity);
				add_vectors3d(&powered_velocity, &mass_point->velocity, &powered_velocity);
				scale_vector3d(
					&powered_velocity,
					water_scale,
					&mass_point->water_friction.friction);
			}
			else
			{
				scale_vector3d(
					&mass_point->velocity,
					water_scale,
					&mass_point->water_friction.friction);
			}

			friction_evaluate(
				mass_point_definition->friction_type,
				mass_point_definition->friction_parallel_scale,
				mass_point_definition->friction_perpendicular_scale,
				&mass_point->water_friction,
				&mass_point->forward,
				&mass_point->up);

			if (powered_mass_point_definition &&
				TEST_FLAG(
					powered_mass_point_definition->flags,
					_powered_mass_point_water_lift_bit) &&
				powered_mass_point->water_lift_ratio != 0.0f)
			{
				real lift = ABS(dot_product3d(&mass_point->forward, &mass_point->velocity))*
					powered_mass_point->water_lift_ratio*physics->mass*depth_fraction;
				real_vector3d lift_force;

				scale_vector3d(&mass_point->up, lift, &lift_force);
				add_vectors3d(&mass_point->powered_force, &lift_force, &mass_point->powered_force);
			}
		}

		{
			real air_scale = -mass_point_definition->mass*physics->air_friction;

			if (powered_mass_point_definition &&
				TEST_FLAG(
					powered_mass_point_definition->flags,
					_powered_mass_point_air_friction_bit) &&
				powered_mass_point->air_friction_velocity != 0.0f)
			{
				real_vector3d powered_velocity;

				scale_vector3d(
					&mass_point->forward,
					-powered_mass_point->air_friction_velocity,
					&powered_velocity);
				add_vectors3d(&powered_velocity, &mass_point->velocity, &powered_velocity);
				scale_vector3d(
					&powered_velocity,
					air_scale,
					&mass_point->air_friction.friction);
			}
			else
			{
				scale_vector3d(
					&mass_point->velocity,
					air_scale,
					&mass_point->air_friction.friction);
			}

			friction_evaluate(
				mass_point_definition->friction_type,
				mass_point_definition->friction_parallel_scale,
				mass_point_definition->friction_perpendicular_scale,
				&mass_point->air_friction,
				&mass_point->forward,
				&mass_point->up);

			if (powered_mass_point_definition &&
				TEST_FLAG(
					powered_mass_point_definition->flags,
					_powered_mass_point_air_lift_bit) &&
				powered_mass_point->air_lift_ratio != 0.0f)
			{
				real lift = ABS(dot_product3d(&mass_point->forward, &mass_point->velocity))*
					powered_mass_point->air_lift_ratio*physics->mass;
				real_vector3d lift_force;

				scale_vector3d(&mass_point->up, lift, &lift_force);
				add_vectors3d(&mass_point->powered_force, &lift_force, &mass_point->powered_force);
			}
		}

		SET_FLAG(
			mass_point->flags,
			_point_at_rest_bit,
			magnitude_squared3d(&mass_point->velocity) < 0.0011111111f);
		SET_FLAG(mass_point->flags, _point_on_ground_bit, mass_point->ground_depth > 0.0f);
		SET_FLAG(mass_point->flags, _point_in_water_bit, mass_point->water_depth > 0.0f);
		stopped_mass_point_count += TEST_FLAG(mass_point->flags, _point_at_rest_bit);
		grounded_mass_point_count += TEST_FLAG(mass_point->flags, _point_on_ground_bit);
		volatile_mass_point_count += TEST_FLAG(
			mass_point->flags,
			_point_on_volatile_surface_bit);
		submerged_mass_point_count += TEST_FLAG(mass_point->flags, _point_in_water_bit);

		if (powered_mass_point_definition)
		{
			if (TEST_FLAG(
					powered_mass_point_definition->flags,
					_powered_mass_point_thrust_bit))
			{
				real_vector3d thrust;

				scale_vector3d(
					&mass_point->forward,
					powered_mass_point->thrust_fraction*physics->mass,
					&thrust);
				add_vectors3d(&mass_point->powered_force, &thrust, &mass_point->powered_force);
			}

			if (TEST_FLAG(
					powered_mass_point_definition->flags,
					_powered_mass_point_antigrav_bit))
			{
				real probe_length =
					mass_point_definition->radius + powered_mass_point_definition->antigrav_height;
				real_point3d probe_point = mass_point->position;
				real_vector3d probe_vector;
				struct collision_result collision;

				scale_vector3d(global_down3d, probe_length, &probe_vector);
				if (collision_test_vector(
						_collision_test_for_bipeds_dead_flags,
						&probe_point,
						&probe_vector,
						object_index,
						&collision))
				{
					real height = probe_length*collision.t - mass_point_definition->radius;
					real alignment = pin_fraction(
						mass_point->up.k,
						powered_mass_point_definition->antigrav_normal_k0,
						powered_mass_point_definition->antigrav_normal_k1);
					real ground_effect = height <= 0.0f ?
						1.0f : 1.0f - height/powered_mass_point_definition->antigrav_height;
					real magnitude = (ground_effect*ground_effect*global_gravity -
						dot_product3d(&collision.plane.n, &mass_point->velocity)*
							powered_mass_point_definition->antigrav_damp_fraction)*
						powered_mass_point->antigrav_fraction*
						powered_mass_point_definition->antigrav_strength*
						physics->mass*alignment;
					real_vector3d antigrav_force;

					scale_vector3d(&collision.plane.n, magnitude, &antigrav_force);
					add_vectors3d(
						&mass_point->powered_force,
						&antigrav_force,
						&mass_point->powered_force);
				}
			}
		}

		add_vectors3d(&mass_point->normal_force, &mass_point->ground_friction.friction, &mass_point->force);
		add_vectors3d(&mass_point->force, &mass_point->water_pressure, &mass_point->force);
		add_vectors3d(&mass_point->force, &mass_point->water_friction.friction, &mass_point->force);
		add_vectors3d(&mass_point->force, &mass_point->air_friction.friction, &mass_point->force);
		add_vectors3d(&mass_point->force, &mass_point->powered_force, &mass_point->force);
		cross_product3d(&mass_point->radius, &mass_point->force, &mass_point->torque);
		add_vectors3d(&total_force, &mass_point->force, &total_force);
		add_vectors3d(&total_torque, &mass_point->torque, &total_torque);
	}

	if (physics->mass != 0.0f)
		scale_vector3d(&total_force, 1.0f/physics->mass, &translational_acceleration);

	{
		real_vector3d torque_axis = total_torque;
		real torque_magnitude = normalize3d(&torque_axis);

		if (torque_magnitude != 0.0f)
		{
			real moment_of_inertia = 0.0f;

			for (mass_point_index = 0;
				mass_point_index < physics->mass_points.count;
				mass_point_index++)
			{
				struct mass_point_definition const *mass_point_definition = TAG_BLOCK_GET_ELEMENT(
					&physics->mass_points,
					mass_point_index,
					struct mass_point_definition);
				struct mass_point_datum const *mass_point = mass_points + mass_point_index;
				real projection = -dot_product3d(&mass_point->radius, &torque_axis);
				real_vector3d perpendicular_radius;

				scale_vector3d(&torque_axis, projection, &perpendicular_radius);
				add_vectors3d(
					&perpendicular_radius,
					&mass_point->radius,
					&perpendicular_radius);
				moment_of_inertia += (
					magnitude_squared3d(&perpendicular_radius) +
					mass_point_definition->radius*mass_point_definition->radius*0.4f)*
					mass_point_definition->mass*physics->moment;
			}

			if (moment_of_inertia != 0.0f)
			{
				scale_vector3d(
					&total_torque,
					1.0f/moment_of_inertia,
					&angular_acceleration);
			}
		}
	}

	match_assert_valid_real_vector3d(
		"c:\\halo\\SOURCE\\physics\\physics.c",
		1539,
		&translational_acceleration);
	add_vectors3d(
		&object->object.translational_velocity,
		&translational_acceleration,
		&object->object.translational_velocity);
	match_assert_valid_real_vector3d(
		"c:\\halo\\SOURCE\\physics\\physics.c",
		1543,
		&angular_acceleration);
	add_vectors3d(
		&object->object.angular_velocity,
		&angular_acceleration,
		&object->object.angular_velocity);

	{
		real_point3d new_position;
		struct location new_location;
		real_vector3d rotation_axis;
		real angular_speed;

		new_position.x = object->object.position.x + object->object.translational_velocity.i;
		new_position.y = object->object.position.y + object->object.translational_velocity.j;
		new_position.z = object->object.position.z + object->object.translational_velocity.k;
		scenario_location_from_line(
			&new_location,
			&object->object.location,
			&object->object.position,
			&new_position);
		object_translate(object_index, &new_position, &new_location);

		rotation_axis = object->object.angular_velocity;
		angular_speed = normalize3d(&rotation_axis);
		if (angular_speed != 0.0f)
		{
			real sine_value = sine(angular_speed);
			real cosine_value = cosine(angular_speed);
			real orthogonalization;

			rotate_vector_about_axis(
				&object->object.forward,
				&rotation_axis,
				sine_value,
				cosine_value);
			rotate_vector_about_axis(
				&object->object.up,
				&rotation_axis,
				sine_value,
				cosine_value);
			normalize3d(&object->object.forward);
			orthogonalization = -dot_product3d(
				&object->object.up,
				&object->object.forward);
			object->object.up.i += orthogonalization*object->object.forward.i;
			object->object.up.j += orthogonalization*object->object.forward.j;
			object->object.up.k += orthogonalization*object->object.forward.k;
			normalize3d(&object->object.up);
		}
	}

	SET_FLAG(
		object->object.flags,
		_object_at_rest_bit,
		stopped_mass_point_count == physics->mass_points.count &&
		grounded_mass_point_count >= 3 &&
		volatile_mass_point_count == 0 &&
		magnitude_squared3d(&object->object.translational_velocity) <= 0.0011111111f &&
		magnitude_squared3d(&object->object.angular_velocity) <= 0.0027415568f &&
		magnitude_squared3d(&translational_acceleration) <= 0.00000030864197f &&
		magnitude_squared3d(&angular_acceleration) <= 0.0000030461742f);
	SET_FLAG(object->object.flags, _object_on_ground_bit, grounded_mass_point_count > 0);
	SET_FLAG(object->object.flags, _object_on_media_bit, submerged_mass_point_count > 0);
	SET_FLAG(object->object.flags, _object_partially_under_media_bit, submerged_mass_point_count > 0);
	SET_FLAG(
		object->object.flags,
		_object_wholly_under_media_bit,
		submerged_mass_point_count == physics->mass_points.count);
	match_assert_valid_real_vector3d_axes2(
		"c:\\halo\\SOURCE\\physics\\physics.c",
		1595,
		&object->object.forward,
		&object->object.up);

	return;
}

#ifdef HALO_N64
/* A vehicle's physics step is made every other tick, staggered, every fourth
with ANIMATIONS HALF RATE (n64_menu.c); the rest of vehicle_update still runs
every tick (its controls, seats, timers and animations keep time). A step
covers the ticks since the vehicle's last (at most the interval), and works
them out one after the other (n64_step, above) */

/* the ticks the last vehicle physics step covered (vehicles.c: its crash
test and airborne counts are per tick) */
real n64_vehicle_physics_step(
	void)
{
	return n64_step.ticks;
}

/* the step's next tick: FALSE after the last one */
boolean n64_vehicle_physics_next_tick(
	void)
{
	return ++n64_step.tick < n64_step.ticks;
}

/* whether the step's last tick is worked out now */
boolean n64_vehicle_physics_last_tick(
	void)
{
	return n64_step.tick + 1 >= n64_step.ticks;
}

/* A vehicle and its riders sample the same ticks, including at rest.
Querying the schedule does not advance the physics step. */
long n64_vehicle_sample_ticks(long object_index, long time)
{
	extern int n64_half_animation_rate;
	long interval = n64_half_animation_rate ? 4 : 2;

	return ((time + DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index)) & (interval - 1)) ? 0 : interval;
}

/* (asked once a tick by vehicle_update, which leaves out the whole physics
block -- the forces, the movement and what reads the mass points the step
fills -- on the vehicle's other ticks) */
boolean n64_vehicle_physics_turn(
	long object_index,
	struct n64_near_list *near_list)
{
	static struct { long object_index; long time; } last[64];
	long index = DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index);
	long now = game_time_get();
	long interval = n64_vehicle_sample_ticks(object_index, now);
	short slot = (short)(index & 63);
	short tried;
	long ticks;

	if (!interval)
		return FALSE;
	/* (its own place, or a new one: not that of another vehicle that is awake
	now, or each would lose the other's time and move one tick a step) */
	for (tried = 0; tried < 64 && last[slot].object_index != object_index; tried++)
		slot = (slot + 1) & 63;
	if (tried == 64)
	{
		for (tried = 0; tried < 63 && last[slot].object_index != 0 &&
			last[slot].time <= now && now - last[slot].time <= interval; tried++)
			slot = (slot + 1) & 63;
	}
	ticks = last[slot].object_index == object_index ? now - last[slot].time : 1;
	n64_step.ticks = (short)PIN(ticks, 1, interval);
	n64_step.tick = 0;
	n64_step.near_list = near_list;
	near_list->radius = -1.0f; /* (none yet) */
	last[slot].object_index = object_index;
	last[slot].time = now;
	return TRUE;
}
#endif

#ifdef HALO_N64
/* the first tick of a vehicle's step: where it begins, how fast its mass
points come toward the ground, and what the other vehicles pushed it with
since its last step, of which each tick gets its part */
static void physics_step_begin(
	struct physics_instance const *instance)
{
	struct vehicle_datum *vehicle = vehicle_datum_get(instance->object_index);
	real_vector3d turn, arm;

	n64_step.position = vehicle->object.position;
	n64_step.forward = vehicle->object.forward;
	n64_step.up = vehicle->object.up;
	set_real_vector3d(&n64_step.turn, 0.0f, 0.0f, 0.0f);
	n64_step.reach = n64_step.ticks > 1 ? 0.125f : 0.0f;
	/* (up.(v + w x r) is up.v + r.(up x w), and r has the mass point's own x
	and y along the vehicle's forward and left; up x w has nothing along up) */
	cross_product3d(&vehicle->object.up, &vehicle->object.angular_velocity, &turn);
	vector_from_points3d(&vehicle->object.position, &instance->world_matrix.position, &arm);
	n64_step.sink = dot_product3d(&vehicle->object.translational_velocity, &vehicle->object.up) +
		dot_product3d(&arm, &turn);
	n64_step.sink_x = dot_product3d(&instance->world_matrix.forward, &turn);
	n64_step.sink_y = dot_product3d(&instance->world_matrix.left, &turn);
	scale_vector3d(&vehicle->vehicle.collision_force, 1.0f/n64_step.ticks, &n64_step.push);
	scale_vector3d(&vehicle->vehicle.collision_torque, 1.0f/n64_step.ticks, &n64_step.twist);
	set_real_vector3d(&vehicle->vehicle.collision_force, 0.0f, 0.0f, 0.0f);
	set_real_vector3d(&vehicle->vehicle.collision_torque, 0.0f, 0.0f, 0.0f);
}

/* The mass points' forces in another tick of the step: physics_compute_new's,
on the ground that the first tick found (its plane, its material and the
height over it, less the way since), and with no query and no matrix of
each mass point's own. Their sums take on what changed since the last tick:
a mass point that touches nothing and that no power drives feels only the
air, whose force stays as it was. */
static void physics_compute_again(
	struct physics_instance const *instance,
	struct powered_mass_point_datum const *powered_mass_points,
	struct mass_point_datum *mass_points,
	real_vector3d *total_force,
	real_vector3d *total_torque)
{
	struct object_datum const *object = object_get(instance->object_index);
	struct physics_definition const *physics = instance->physics;
	real_vector3d const v = object->object.translational_velocity;
	real_vector3d const w = object->object.angular_velocity;
	boolean slow = magnitude_squared3d(&v) < 0.0025f;
	unsigned long const drives = FLAG(_powered_mass_point_air_friction_bit) | FLAG(_powered_mass_point_air_lift_bit) |
		FLAG(_powered_mass_point_water_lift_bit) | FLAG(_powered_mass_point_antigrav_bit);
	/* (of the material below: most vehicles stand on one.  NONE is a material
	too, the default one) */
	short material_type = NONE - 1;
	real ground_friction = 0.0f, ground_spring = 0.0f, ground_damp_fraction = 0.0f;
	real ground_normal_k0 = 0.0f, ground_normal_k1 = 0.0f;
	short mass_point_index;

	*total_force = n64_step.force;
	*total_torque = n64_step.torque;
	for (mass_point_index = 0;
		mass_point_index < physics->mass_points.count;
		mass_point_index++)
	{
		struct mass_point_definition const *mass_point_definition = TAG_BLOCK_GET_ELEMENT(
			&physics->mass_points,
			mass_point_index,
			struct mass_point_definition);
		struct mass_point_datum *mass_point = mass_points + mass_point_index;
		struct powered_mass_point_definition const *powered_definition = NULL;
		struct powered_mass_point_datum const *powered = NULL;
		real air_scale = -mass_point_definition->mass*physics->air_friction;
		boolean wet = mass_point->water_depth > 0.0f;
		boolean driven = FALSE;
		real_point3d position;
		real_vector3d radius, velocity, friction, force, torque, way;

		if (mass_point_definition->powered_mass_point_index != NONE && powered_mass_points)
		{
			powered_definition = TAG_BLOCK_GET_ELEMENT(
				&physics->powered_mass_points,
				mass_point_definition->powered_mass_point_index,
				struct powered_mass_point_definition);
			powered = powered_mass_points + mass_point_definition->powered_mass_point_index;
			driven = (powered_definition->flags & drives) != 0;
		}

		/* (the last tick's force is the air's alone, and there is no ground yet) */
		if (!wet && !driven && !TEST_FLAG(mass_point->flags, _point_on_ground_bit))
		{
			boolean touches = FALSE;

			/* (the ground that the first tick found is at most its reach away,
			and compute_ground_plane's depths of hell are far below) */
			if (n64_step_points[mass_point_index].ground_depth > -1.0f)
			{
				matrix4x3_transform_point(&instance->world_matrix, &mass_point_definition->position, &position);
				vector_from_points3d(&mass_point->position, &position, &way);
				touches = n64_step_points[mass_point_index].ground_depth > dot_product3d(&way, &mass_point->ground_plane.n);
			}
			if (!touches)
			{
				boolean rests = FALSE;

				if (slow)
				{
					cross_product3d(&w, &mass_point->radius, &velocity);
					add_vectors3d(&v, &velocity, &velocity);
					rests = magnitude_squared3d(&velocity) < 0.0011111111f;
				}
				SET_FLAG(mass_point->flags, _point_at_rest_bit, rests);
				continue;
			}
		}

		matrix4x3_transform_point(&instance->world_matrix, &mass_point_definition->position, &position);
		/* (mass_point->position stays the first tick's: the way is tested from it) */
		vector_from_points3d(&mass_point->position, &position, &way);
		vector_from_points3d(&object->object.position, &position, &radius);
		cross_product3d(&w, &radius, &velocity);
		add_vectors3d(&v, &velocity, &velocity);
		if (powered || mass_point_definition->friction_type != _friction_type_point)
		{
			/* (they have turned with the vehicle since the last tick) */
			real_vector3d turn;

			cross_product3d(&w, &mass_point->forward, &turn);
			add_vectors3d(&mass_point->forward, &turn, &mass_point->forward);
			cross_product3d(&w, &mass_point->up, &turn);
			add_vectors3d(&mass_point->up, &turn, &mass_point->up);
		}

		scale_vector3d(&velocity, air_scale, &friction);
		if (powered && TEST_FLAG(powered_definition->flags, _powered_mass_point_air_friction_bit))
		{
			point_from_line3d((real_point3d *)&friction, &mass_point->forward,
				-air_scale*powered->air_friction_velocity, (real_point3d *)&friction);
		}

		mass_point->flags = 0;
		set_real_vector3d(&force, 0.0f, 0.0f, 0.0f);
		mass_point->ground_depth = n64_step_points[mass_point_index].ground_depth - dot_product3d(&way, &mass_point->ground_plane.n);
		if (mass_point->ground_depth > 0.0f)
		{
			real_vector3d const *normal = &mass_point->ground_plane.n;
			real normal_velocity = dot_product3d(&velocity, normal);
			real ground_scale;

			if (mass_point->ground_material_type != material_type)
			{
				struct material_definition const *material = scenario_material_definition_get(
					mass_point->ground_material_type);
				real ground_depth = physics->ground_depth;

				material_type = mass_point->ground_material_type;
				ground_friction = physics->ground_friction;
				ground_damp_fraction = physics->ground_damp_fraction;
				ground_normal_k0 = physics->ground_normal_k0;
				ground_normal_k1 = physics->ground_normal_k1;
				if (material->physics_ground_friction_scale > 0.0f && physics->mass <= 7500.0f)
					ground_friction *= material->physics_ground_friction_scale;
				if (material->physics_ground_friction_normal_k1_scale > 0.0f)
					ground_normal_k1 *= material->physics_ground_friction_normal_k1_scale;
				if (material->physics_ground_friction_normal_k0_scale > 0.0f)
					ground_normal_k0 *= material->physics_ground_friction_normal_k0_scale;
				if (material->physics_ground_depth_scale > 0.0f)
					ground_depth *= material->physics_ground_depth_scale;
				if (material->physics_ground_damp_fraction_scale > 0.0f)
					ground_damp_fraction *= material->physics_ground_damp_fraction_scale;
				ground_spring = global_gravity/ground_depth;
			}
			scale_vector3d(
				normal,
				physics->mass*(ground_spring*mass_point->ground_depth - normal_velocity*ground_damp_fraction),
				&force);

			ground_scale = -mass_point_definition->mass*ground_friction;
			point_from_line3d((real_point3d *)&velocity, normal, -normal_velocity,
				(real_point3d *)&mass_point->velocity_relative_to_ground);
			point_from_line3d((real_point3d *)&friction, &mass_point->velocity_relative_to_ground, ground_scale,
				(real_point3d *)&friction);
			if (powered && TEST_FLAG(powered_definition->flags, _powered_mass_point_ground_friction_bit) &&
				powered->ground_friction_velocity != 0.0f)
			{
				real fraction = pin_fraction(normal->k, ground_normal_k0, ground_normal_k1);
				real alignment = PIN(dot_product3d(&mass_point->up, normal), 0.0f, 1.0f);
				real_vector3d drive;

				point_from_line3d((real_point3d *)&mass_point->forward, normal, -dot_product3d(&mass_point->forward, normal),
					(real_point3d *)&drive);
				scale_vector3d(&drive, -powered->ground_friction_velocity, &drive);
				add_vectors3d(&mass_point->velocity_relative_to_ground, &drive, &mass_point->velocity_relative_to_ground);
				point_from_line3d((real_point3d *)&friction, &drive, alignment*alignment*fraction*fraction*ground_scale,
					(real_point3d *)&friction);
			}
			SET_FLAG(mass_point->flags, _point_on_ground_bit, TRUE);
			SET_FLAG(mass_point->flags, _point_on_volatile_surface_bit, n64_step_points[mass_point_index].ground_volatile);
		}
		if (wet)
		{
			real water_scale = -mass_point_definition->mass*physics->water_friction;

			point_from_line3d((real_point3d *)&friction, &velocity, water_scale, (real_point3d *)&friction);
			if (powered && TEST_FLAG(powered_definition->flags, _powered_mass_point_water_friction_bit))
			{
				point_from_line3d((real_point3d *)&friction, &mass_point->forward,
					-water_scale*powered->water_friction_velocity, (real_point3d *)&friction);
			}
			add_vectors3d(&force, &mass_point->water_pressure, &force);
			SET_FLAG(mass_point->flags, _point_in_water_bit, TRUE);
		}

		/* (friction_evaluate of the ground's, the water's and the air's
		together: it is linear in each) */
		if (mass_point_definition->friction_type != _friction_type_point)
		{
			struct friction_datum all;

			all.friction = friction;
			friction_evaluate(
				mass_point_definition->friction_type,
				mass_point_definition->friction_parallel_scale,
				mass_point_definition->friction_perpendicular_scale,
				&all,
				&mass_point->forward,
				&mass_point->up);
			friction = all.friction;
		}
		add_vectors3d(&force, &friction, &force);

		if (powered)
		{
			real thrust = 0.0f, lift = 0.0f;

			if (TEST_FLAG(powered_definition->flags, _powered_mass_point_thrust_bit))
				thrust = powered->thrust_fraction*physics->mass;
			if (TEST_FLAG(powered_definition->flags, _powered_mass_point_air_lift_bit))
				lift = powered->air_lift_ratio;
			if (wet && TEST_FLAG(powered_definition->flags, _powered_mass_point_water_lift_bit))
				lift += powered->water_lift_ratio*MIN(mass_point->water_depth/physics->water_depth, 1.0f);
			if (lift != 0.0f)
				lift *= ABS(dot_product3d(&mass_point->forward, &velocity))*physics->mass;
			point_from_line3d((real_point3d *)&force, &mass_point->forward, thrust, (real_point3d *)&force);
			point_from_line3d((real_point3d *)&force, &mass_point->up, lift, (real_point3d *)&force);

			if (TEST_FLAG(powered_definition->flags, _powered_mass_point_antigrav_bit) && n64_step_points[mass_point_index].antigrav_hit)
			{
				real_vector3d const *normal = &n64_step_points[mass_point_index].antigrav_normal;
				/* (straight down to the plane, as the probe goes) */
				real height = n64_step_points[mass_point_index].antigrav_height +
					(normal->k > 0.1f ? dot_product3d(&way, normal)/normal->k : way.k);
				real ground_effect = height <= 0.0f ? 1.0f : 1.0f - height/powered_definition->antigrav_height;

				if (ground_effect > 0.0f)
				{
					real magnitude = (ground_effect*ground_effect*global_gravity -
						dot_product3d(normal, &velocity)*powered_definition->antigrav_damp_fraction)*
						powered->antigrav_fraction*powered_definition->antigrav_strength*physics->mass*
						pin_fraction(mass_point->up.k, powered_definition->antigrav_normal_k0, powered_definition->antigrav_normal_k1);

					point_from_line3d((real_point3d *)&force, normal, magnitude, (real_point3d *)&force);
					SET_FLAG(mass_point->flags, _point_antigraving_bit, TRUE);
				}
			}
		}

		SET_FLAG(mass_point->flags, _point_at_rest_bit, magnitude_squared3d(&velocity) < 0.0011111111f);
		cross_product3d(&radius, &force, &torque);
		subtract_vectors3d(total_force, &mass_point->force, total_force);
		add_vectors3d(total_force, &force, total_force);
		subtract_vectors3d(total_torque, &mass_point->torque, total_torque);
		add_vectors3d(total_torque, &torque, total_torque);
		mass_point->force = force;
		mass_point->torque = torque;
	}
}

/* one tick of the step that is not its last: physics_update_new's speed, way
and turn, with no test against the level (the last tick's is of the whole
step's way) */
static void physics_advance(
	struct physics_instance const *instance,
	real_vector3d const *total_force,
	real_vector3d const *total_torque)
{
	struct object_datum *object = object_get(instance->object_index);
	real_vector3d acceleration, forward, up;
	real_matrix3x3 frame, world_inverse_inertia;

	scale_vector3d(total_force, 1.0f/instance->physics->mass, &acceleration);
	add_vectors3d(&acceleration, &object->object.translational_velocity, &object->object.translational_velocity);
	object->object.position.x += object->object.translational_velocity.i;
	object->object.position.y += object->object.translational_velocity.j;
	object->object.position.z += object->object.translational_velocity.k;

	matrix3x3_from_forward_and_up(&frame, &object->object.forward, &object->object.up);
	matrix3x3_multiply(
		&frame,
		TAG_BLOCK_GET_ELEMENT(&instance->physics->inertial_matrix, 1, real_matrix3x3),
		&world_inverse_inertia);
	matrix3x3_multiply(&world_inverse_inertia, matrix3x3_transpose(&frame, &frame), &world_inverse_inertia);
	matrix3x3_transform_vector(&world_inverse_inertia, total_torque, &acceleration);
	add_vectors3d(&acceleration, &object->object.angular_velocity, &object->object.angular_velocity);
	add_vectors3d(&n64_step.turn, &object->object.angular_velocity, &n64_step.turn);
	rotate_vectors3d_by_angular_velocity(
		&object->object.forward,
		&object->object.up,
		&object->object.angular_velocity,
		&forward,
		&up);
	object->object.forward = forward;
	object->object.up = up;
}
#endif

void physics_update(
	long object_index,
	struct powered_mass_point_datum *powered_mass_points,
	struct mass_point_datum *mass_points,
	real_vector3d const *magic_force,
	real_vector3d const *magic_torque)
{
	struct object_datum *object = object_get(object_index);
	struct object_definition *object_definition = object_definition_get(object->definition_index);
	struct physics_definition *physics = physics_definition_get(
		object_definition->object.physics.index);
	struct physics_instance instance;
	real_vector3d total_force;
	real_vector3d total_torque;
	short powered_mass_point_index;
#ifdef HALO_N64
	/* (static: the first tick's notes answer the last one's rays too, which
	start where the step does) */
	static struct n64_sphere_batch batch;
#endif

	if (physics->radius > 0.0f)
	{
		physics_update_old(
			object_index,
			powered_mass_points,
			mass_points,
			magic_force,
			magic_torque);
		return;
	}

	physics_instance_new(&instance, object_index);
#ifdef HALO_N64
	if (n64_step.tick == 0)
		physics_step_begin(&instance);
	/* (the spheres compute_ground_plane asks the level for:
	collision_bsp.c, n64_sphere_batch) */
	if (n64_step.tick == 0 && physics->mass_points.count <= MAXIMUM_N64_BATCH_SPHERES)
	{
		short mass_point_index;

		for (mass_point_index = 0;
			mass_point_index < physics->mass_points.count;
			mass_point_index++)
		{
			struct mass_point_definition const *mass_point = TAG_BLOCK_GET_ELEMENT(
				&physics->mass_points,
				mass_point_index,
				struct mass_point_definition);
			struct n64_batch_sphere *sphere = &batch.spheres[mass_point_index];

			matrix4x3_transform_point(
				&instance.world_matrix,
				&mass_point->position,
				&sphere->center);
			sphere->radius = mass_point->radius + physics_step_reach(mass_point) + 0.0625f;
		}
		n64_sphere_batch_begin(&batch, physics->mass_points.count);
	}
#endif
#ifdef HALO_N64
	if (powered_mass_points && n64_step.tick == 0)
#else
	if (powered_mass_points)
#endif
	{
		for (powered_mass_point_index = 0;
			powered_mass_point_index < physics->powered_mass_points.count;
			powered_mass_point_index++)
		{
			struct powered_mass_point_datum *powered_mass_point =
				powered_mass_points + powered_mass_point_index;

			matrix4x3_rotation_from_quaternion(
				&powered_mass_point->rotation_matrix,
				&powered_mass_point->rotation);
			matrix4x3_transpose(&powered_mass_point->rotation_matrix);
		}
	}

#ifdef HALO_N64
	if (n64_step.tick > 0)
		physics_compute_again(&instance, powered_mass_points, mass_points, &total_force, &total_torque);
	else
	{
		/* (the ground planes' queries walk only the objects near the
		vehicle: collisions.c, n64_near_list_objects. The list has room for
		the step's way and for what the forces may add to it) */
		real_vector3d way;
		real_point3d middle;

		scale_vector3d(&object->object.translational_velocity, n64_step.ticks*0.5f, &way);
		point_from_line3d(&instance.world_matrix.position, &way, 1.0f, &middle);
		n64_collision_near_list_begin_types(
			n64_step.near_list,
			&middle,
			n64_physics_reach(&instance, NULL) + n64_step.reach + magnitude3d(&way) + 0.125f,
			N64_VEHICLE_QUERY_TYPES);
		physics_compute_new(
			&instance,
			powered_mass_points,
			mass_points,
			&total_force,
			&total_torque);
		n64_collision_near_list_end();
	}
#else
	physics_compute_new(
		&instance,
		powered_mass_points,
		mass_points,
		&total_force,
		&total_torque);
#endif
#ifdef HALO_N64
	n64_step.reach = 0.0f;
	n64_step.force = total_force;
	n64_step.torque = total_torque;
	add_vectors3d(&total_force, &n64_step.push, &total_force);
	add_vectors3d(&total_torque, &n64_step.twist, &total_torque);
#else
	{
		struct vehicle_datum *vehicle = vehicle_datum_get(object_index);

		total_force.i += vehicle->vehicle.collision_force.i;
		total_force.j += vehicle->vehicle.collision_force.j;
		total_force.k += vehicle->vehicle.collision_force.k;
		total_torque.i += vehicle->vehicle.collision_torque.i;
		total_torque.j += vehicle->vehicle.collision_torque.j;
		total_torque.k += vehicle->vehicle.collision_torque.k;
		vehicle->vehicle.collision_force.i = 0.0f;
		vehicle->vehicle.collision_force.j = 0.0f;
		vehicle->vehicle.collision_force.k = 0.0f;
		vehicle->vehicle.collision_torque.i = 0.0f;
		vehicle->vehicle.collision_torque.j = 0.0f;
		vehicle->vehicle.collision_torque.k = 0.0f;
	}
#endif

	if (magic_force)
	{
		match_assert_valid_real_vector3d(
			"c:\\halo\\SOURCE\\physics\\physics.c",
			270,
			magic_force);
		total_force.i += magic_force->i;
		total_force.j += magic_force->j;
		total_force.k += magic_force->k;
	}
	if (magic_torque)
	{
		match_assert_valid_real_vector3d(
			"c:\\halo\\SOURCE\\physics\\physics.c",
			276,
			magic_torque);
		total_torque.i += magic_torque->i;
		total_torque.j += magic_torque->j;
		total_torque.k += magic_torque->k;
	}

#ifdef HALO_N64
	if (n64_step.tick + 1 < n64_step.ticks)
	{
		physics_advance(&instance, &total_force, &total_torque);
		return;
	}
#endif
	physics_update_new(
		&instance,
		powered_mass_points,
		mass_points,
		&total_force,
		&total_torque);
#ifdef HALO_N64
	n64_sphere_batch_end();
#endif
	physics_compute_unit_collisions(object_index);

	return;
}

/* ---------- private code */
