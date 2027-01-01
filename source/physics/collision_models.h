/*
COLLISION_MODELS.H

header included in hcex build.
*/

#ifndef __COLLISION_MODELS_H
#define __COLLISION_MODELS_H
#pragma once

/* ---------- constants */

/* ---------- macros */

/* ---------- structures */

struct collision_model_instance
{
	long object_index;
	const struct collision_model *model;
	const byte *region_permutation_indices;
	const struct real_matrix4x3 *matrices;
};

/* ---------- prototypes/COLLISION_MODELS.C */

boolean collision_model_instance_new(struct collision_model_instance *instance, long object_index);

#ifdef HALO_N64
struct collision_bsp;
/* TRUE when a sphere in the node's place touches nothing of its BSP */
boolean n64_bsp_box_out_of_sphere(
	struct collision_bsp const *bsp,
	real_point3d const *center,
	real radius);
/* FALSE when no surface of the object's model, in whichever permutations it
shows (damage can change them), can be in the ball */
boolean n64_collision_model_near(
	struct collision_model_instance const *instance,
	real_point3d const *center,
	real radius);
#endif



boolean collision_model_test_sphere(
	struct collision_model_instance const *instance,
	real_point3d const *center,
	real radius);

boolean collision_model_test_point(
	struct collision_model_instance const *instance,
	real_point3d const *point);

boolean collision_model_test_vector(
		struct collision_model_instance const *instance,
		unsigned long flags,
		real_point3d const *point,
		real_vector3d const *vector,
		struct collision_model_test_vector_result *result);

boolean collision_model_test_pill(
		struct collision_model_instance const *instance,
		real_point3d const *point,
		real_vector3d const *vector,
		real radius,
		struct collision_model_test_pill_result *result);

boolean collision_model_get_features_in_sphere(
		const struct collision_model_instance *instance,
		const union real_point3d *center,
		real radius,
		real height,
		real width,
		struct collision_feature_list *features);

void render_debug_collision_model(struct collision_model_instance const *instance);

/* ---------- globals */

/* ---------- public code */

#endif // __COLLISION_MODELS_H
