"""A vehicle's physics step (source/physics/physics.c) that covers two or four ticks against the same ticks made one by one, as
Halo makes them: random vehicles (wheels, hover, thrust, lift, springs) over a flat ground at any slope, against a wall, and two
vehicles that push each other. The game's own functions are cut from its files and compiled for this machine; the level is a
plane or two; no map is needed. Faults put into the code on purpose must be found."""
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
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define HALO_N64
typedef float real; typedef int boolean; typedef unsigned char byte;
enum { FALSE, TRUE, NONE = -1 };
#define REAL_MAX 3.4028235e38f
#define _real_epsilon 0.0001f
#define FLAG(bit) (1U << (bit))
#define TEST_FLAG(flags, bit) (((flags) & (1U << (bit))) != 0)
#define SET_FLAG(flags, bit, value) ((value) ? ((flags) |= FLAG(bit)) : ((flags) &= ~FLAG(bit)))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define ABS(a) ((a) < 0 ? -(a) : (a))
#define PIN(a, low, high) ((a) < (low) ? (low) : (a) > (high) ? (high) : (a))
#define match_assert(file, line, test) ((void)0)
#define match_vassert(file, line, test, text) ((void)0)
#define match_assert_valid_real_vector3d(file, line, vector) ((void)0)
#define match_assert_valid_real_vector3d_axes2(file, line, forward, up) ((void)0)
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(index) ((index) & 0xFFFF)
static real square_root(real x) { return sqrtf(x); }
static real n64_sinf(real x) { return sinf(x); }
static real n64_cosf(real x) { return cosf(x); }
struct tag_block { int count; void *address; };
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)(block)->address + (index))
'''

TYPES = r'''
struct location { int leaf_index; short cluster_index; };
enum { _collision_surface_breakable_bit = 3 };
enum { _object_at_rest_bit, _object_on_ground_bit, _object_on_media_bit, _object_partially_under_media_bit, _object_wholly_under_media_bit };
enum { _collision_test_front_facing_surfaces_bit, _collision_test_for_vehicles_flags = 0, _collision_test_for_bipeds_dead_flags = 0, _object_mask_scenery = 0, _object_type_scenery = 6, _object_type_machine, NUMBER_OF_MATERIAL_TYPES = 99, MAXIMUM_N64_BATCH_SPHERES = 32 };
struct vehicle_datum
{
	struct
	{
		unsigned flags; real_point3d position; real_vector3d translational_velocity, angular_velocity, forward, up; real bounding_sphere_radius;
	} object;
	int definition_index;
	struct { real_vector3d collision_force, collision_torque; unsigned stuck_mass_point_flags; } vehicle;
};
#define object_datum vehicle_datum
struct object_definition { struct { struct { int index; } physics; } object; };
struct material_definition { real physics_ground_friction_scale, physics_ground_friction_normal_k1_scale, physics_ground_friction_normal_k0_scale, physics_ground_depth_scale, physics_ground_damp_fraction_scale; };
struct collision_feature_list { real reach; };
struct collision_plane { real_plane3d plane; real t; unsigned flags; int object_index; short material_index; };
struct collision_result { real_plane3d plane; real t; };
struct n64_near_list { real_point3d center; real radius; unsigned partition_changes; };
struct n64_batch_sphere { real_point3d center; real radius; };
struct n64_sphere_batch { struct n64_batch_sphere spheres[MAXIMUM_N64_BATCH_SPHERES]; };
'''

WORLD = r'''
static struct vehicle_datum vehicles[2]; static struct object_definition definitions[2] = { { { { 0 } } }, { { { 1 } } } }; static struct physics_definition designs[2];
/* (the second one: 1, or 1 << 20 and any place in the table) */
static struct vehicle_datum *vehicle_datum_get(int index) { return &vehicles[(index >> 20 | index) & 1]; }
#define object_get vehicle_datum_get
#define object_definition_get(index) (&definitions[index])
#define physics_definition_get(index) (&designs[index])
static real_plane3d ground, wall; static int walled; static struct material_definition material = { 0.9f, 0.f, 0.f, 1.1f, 0.8f }, default_material; static short ground_material = 3;
static int batch_open, updates, together, now;
static real global_gravity = 0.0035651792f; static real global_physics_collision_depth = 0.2f; static boolean debug_physics_disable_penetration_freeze;
static real_plane3d depths_of_hell = { { 0.f, 0.f, 1.f }, -256.f }; static real_vector3d const down = { 0.f, 0.f, -1.f }, *const global_down3d = &down;
static int n64_half_animation_rate;
static int game_time_get(void) { return now; }
static struct material_definition *scenario_material_definition_get(short type) { return type == NONE ? &default_material : &material; }
static void scenario_location_from_point(struct location *location, real_point3d const *point) { (void)location; (void)point; }
static real scenario_location_water_depth(struct location const *location, real_point3d const *point) { (void)location; (void)point; return 0.f; }
static short get_material_type(int object_index, short material_index) { (void)object_index; return material_index; }
static int object_get_type(int index) { (void)index; return 0; }
static void object_deplete_shield(int index) { (void)index; }
static real plane_height(real_plane3d const *plane, real_point3d const *point) { return dot_product3d((real_vector3d const *)point, &plane->n) - plane->d; }
static boolean collision_get_features_in_sphere(unsigned flags, real_point3d const *point, real radius, real height, real width, int object_index, struct collision_feature_list *features)
{ (void)flags; (void)height; (void)width; (void)object_index; features->reach = radius; return plane_height(&ground, point) < radius; }
static boolean collision_features_test_point(struct collision_feature_list const *features, real_point3d const *point, struct collision_plane *collision)
{ memset(collision, 0, sizeof(*collision)); collision->plane = ground; collision->t = features->reach - plane_height(&ground, point); collision->object_index = NONE; collision->material_index = ground_material; return collision->t > 0.f; }
static boolean collision_test_vector(unsigned flags, real_point3d const *point, real_vector3d const *vector, int object_index, struct collision_result *result)
{
	int which; boolean hit = FALSE;
	(void)flags; (void)object_index; result->t = 1.f;
	for (which = 0; which <= walled; which++)
	{
		real_plane3d const *plane = which ? &wall : &ground; real from = plane_height(plane, point), way = dot_product3d(vector, &plane->n);
		if (from >= 0.f && from + way < 0.f && -from / way < result->t) result->t = -from / way, result->plane = *plane, hit = TRUE;
	}
	return hit;
}
static struct n64_near_list near_list, *held; static unsigned n64_cluster_partition_changes;
static void n64_collision_near_list_begin_types(struct n64_near_list *list, real_point3d const *center, real radius, unsigned types) { (void)types; list->center = *center; list->radius = radius; list->partition_changes = n64_cluster_partition_changes; held = list; }
static boolean n64_collision_near_list_resume(struct n64_near_list *list, real_point3d const *center, real radius)
{ if (!(distance3d(center, &list->center) + radius <= list->radius)) return FALSE; held = list; return TRUE; }
static void n64_collision_near_list_end(void) { held = NULL; }
static struct n64_sphere_batch *notes, noted;
static void n64_sphere_batch_begin(struct n64_sphere_batch *batch, short count) { (void)count; notes = batch; memcpy(&noted, batch, sizeof(noted)); batch_open = 1; }
/* (writes over the stack that a tick has left) */
static __attribute__((noinline)) void other_calls(void) { volatile char stack[16384]; size_t at; for (at = 0; at < sizeof(stack); at++) stack[at] = (char)0xA5; }
static void n64_sphere_batch_end(void) { batch_open = 0; }
static void n64_vehicle_moved_by_vehicle(int index, int other) { (void)index; (void)other; }
static void object_set_position(int index, real_point3d const *position, real_vector3d const *forward, real_vector3d const *up)
{ struct vehicle_datum *v = vehicle_datum_get(index); v->object.position = *position; v->object.forward = *forward; v->object.up = *up; }
#define n64_vehicle_set_position object_set_position
static void object_get_origin(int index, real_point3d *position) { *position = vehicle_datum_get(index)->object.position; }
static void object_get_orientation(int index, real_vector3d *forward, real_vector3d *up) { *forward = vehicle_datum_get(index)->object.forward; *up = vehicle_datum_get(index)->object.up; }
static void physics_compute_unit_collisions(int index) { (void)index; together++; }
static void physics_update_old(int index, struct powered_mass_point_datum *powered, struct mass_point_datum *points, real_vector3d const *force, real_vector3d const *torque)
{ (void)index; (void)powered; (void)points; (void)force; (void)torque; }
'''

CASES = r'''
static uint64_t seed = 88172645463325252ull;
static unsigned rnd(unsigned count) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return (unsigned)(seed >> 32) % count; }
static real between(real low, real high) { return low + (high - low) * (rnd(1000001) / 1000000.f); }
static struct mass_point_definition points[2][8]; static struct powered_mass_point_definition powers[2][8]; static real_matrix3x3 inertia[2][2];
static struct powered_mass_point_datum powered[8], fresh[8]; static struct mass_point_datum masses[32];
static real_vector3d a_way(real size) { real_vector3d v; set_real_vector3d(&v, between(-size, size), between(-size, size), between(-size, size)); return v; }

static void a_vehicle(int which)
{
	struct physics_definition *d = &designs[which]; int k;

	memset(d, 0, sizeof(*d)); memset(points[which], 0, sizeof(points[which])); memset(powers[which], 0, sizeof(powers[which])); memset(inertia[which], 0, sizeof(inertia[which]));
	d->mass = between(500.f, 9000.f); d->gravity_scale = between(0.8f, 1.f); d->center_of_mass.x = between(-0.1f, 0.1f); d->center_of_mass.z = between(-0.1f, 0.1f);
	d->ground_friction = between(0.02f, 0.3f); d->ground_depth = between(0.1f, 0.3f); d->ground_damp_fraction = between(0.01f, 0.05f); d->ground_normal_k1 = 0.7f; d->ground_normal_k0 = 0.4f; d->air_friction = between(0.f, 0.01f);
	d->mass_points.count = 8; d->mass_points.address = points[which]; d->powered_mass_points.count = 8; d->powered_mass_points.address = powers[which]; d->inertial_matrix.count = 2; d->inertial_matrix.address = inertia[which];
	for (k = 0; k < 3; k++) inertia[which][1].n[k][k] = 1.f / (d->mass * between(0.3f, 1.2f));
	for (k = 0; k < 8; k++)
	{
		struct mass_point_definition *p = &points[which][k]; real_vector3d side = { 0.f, 0.f, 1.f };
		p->mass = d->mass / 8.f; p->radius = between(0.15f, 0.3f); p->friction_type = (short)rnd(4); p->friction_parallel_scale = between(0.2f, 1.f); p->friction_perpendicular_scale = between(0.2f, 1.f);
		set_real_point3d(&p->position, k & 1 ? 0.8f : -0.8f, k & 2 ? 0.5f : -0.5f, k & 4 ? 0.6f : between(0.f, 0.1f));
		set_real_vector3d(&p->forward, 1.f, 0.f, 0.f); p->up = side; p->powered_mass_point_index = (short)(rnd(3) ? k : NONE);
		powers[which][k].flags = rnd(128) & ~(FLAG(_powered_mass_point_water_friction_bit) | FLAG(_powered_mass_point_water_lift_bit)); powers[which][k].antigrav_strength = between(0.5f, 2.f); powers[which][k].antigrav_height = between(0.3f, 1.f);
		powers[which][k].antigrav_damp_fraction = between(0.01f, 0.05f); powers[which][k].antigrav_normal_k1 = 0.8f; powers[which][k].antigrav_normal_k0 = 0.3f;
	}
}

static void a_place(int which, real height, real speed, real spin)
{
	struct vehicle_datum *v = &vehicles[which]; real turned = between(-3.1f, 3.1f); real_vector3d lean = a_way(0.05f);

	memset(v, 0, sizeof(*v)); v->definition_index = which; v->object.bounding_sphere_radius = 1.4f;
	set_real_vector3d(&v->object.up, ground.n.i + lean.i, ground.n.j + lean.j, ground.n.k + lean.k); normalize3d(&v->object.up);
	set_real_vector3d(&v->object.forward, cosf(turned), sinf(turned), 0.f);
	point_from_line3d((real_point3d *)&v->object.forward, &v->object.up, -dot_product3d(&v->object.forward, &v->object.up), (real_point3d *)&v->object.forward); normalize3d(&v->object.forward);
	set_real_point3d(&v->object.position, 0.f, 0.f, 0.f); point_from_line3d(&v->object.position, &ground.n, ground.d + height, &v->object.position);
	v->object.translational_velocity = a_way(speed); v->object.angular_velocity = a_way(spin);
}

static __attribute__((noinline)) void a_tick(int which) { physics_update(which, powered, masses, NULL, NULL); updates++; }

static void a_step(int which, int ticks)
{
	n64_step.ticks = (short)ticks; n64_step.tick = 0; n64_step.near_list = &near_list;
	do
	{
		memcpy(powered, fresh, sizeof(powered)); a_tick(which);
		other_calls();
		if (batch_open && memcmp(notes, &noted, sizeof(noted))) { printf("the open sphere batch is written over\n"); updates = -1000000; }
	} while (n64_vehicle_physics_next_tick());
	if (batch_open) { printf("the sphere batch is open after a step\n"); updates = -1000000; }
}

static real apart(struct vehicle_datum const *a, struct vehicle_datum const *b, real *speed, real *turn)
{
	*speed = distance3d((real_point3d const *)&a->object.translational_velocity, (real_point3d const *)&b->object.translational_velocity) + 0.7f * distance3d((real_point3d const *)&a->object.angular_velocity, (real_point3d const *)&b->object.angular_velocity);
	*turn = distance3d((real_point3d const *)&a->object.forward, (real_point3d const *)&b->object.forward) + distance3d((real_point3d const *)&a->object.up, (real_point3d const *)&b->object.up);
	return distance3d(&a->object.position, &b->object.position);
}

/* a step of so many ticks, and as many steps of one, from the same place: how far apart they end */
static int drives(int ticks)
{
	int round, k, grounded = 0, hovering = 0; double sums[3] = { 0 }, slow[3] = { 0 }; real most[3] = { 0 };

	for (round = 0; round < 15000; round++)
	{
		struct vehicle_datum start, step; real off[3]; int flying = !rnd(4);

		set_real_vector3d(&ground.n, between(-0.4f, 0.4f), between(-0.4f, 0.4f), 1.f); normalize3d(&ground.n); ground.d = between(-3.f, 3.f); walled = 0;
		ground_material = rnd(4) ? 3 : NONE; /* (ground without a material of its own) */
		a_vehicle(0); a_place(0, flying ? between(0.4f, 1.5f) : between(0.1f, 0.35f), 0.12f, 0.02f);
		for (k = 0; k < 8; k++)
		{
			real_vector3d axis = { 0.f, 0.f, 1.f }; real angle = between(-0.3f, 0.3f);
			memset(&fresh[k], 0, sizeof(fresh[k])); fresh[k].ground_friction_velocity = between(-0.2f, 0.2f); fresh[k].air_friction_velocity = between(-0.2f, 0.2f); fresh[k].air_lift_ratio = between(0.f, 0.02f);
			fresh[k].thrust_fraction = between(0.f, 0.003f); fresh[k].antigrav_fraction = between(0.f, 1.f); fresh[k].rotation.v.i = axis.i; fresh[k].rotation.v.j = axis.j; fresh[k].rotation.v.k = sinf(angle / 2.f); fresh[k].rotation.w = cosf(angle / 2.f);
		}
		vehicles[0].vehicle.collision_force = a_way(designs[0].mass * 0.01f * ticks); vehicles[0].vehicle.collision_torque = a_way(designs[0].mass * 0.002f * ticks);
		start = vehicles[0]; together = 0; a_step(0, ticks); step = vehicles[0];
		if (together != 1) return printf("the units near the vehicle were asked for %d times in a step\n", together), 1;
		vehicles[0] = start;
		for (k = 0; k < ticks; k++)
		{
			/* (the other vehicles' pushes: a part for each tick) */
			scale_vector3d(&start.vehicle.collision_force, 1.f / ticks, &vehicles[0].vehicle.collision_force); scale_vector3d(&start.vehicle.collision_torque, 1.f / ticks, &vehicles[0].vehicle.collision_torque);
			a_step(0, 1);
		}
		for (k = 0; k < 8; k++) grounded += TEST_FLAG(masses[k].flags, _point_on_ground_bit), hovering += TEST_FLAG(masses[k].flags, _point_antigraving_bit);
		off[0] = apart(&step, &vehicles[0], &off[1], &off[2]);
		for (k = 0; k < 3; k++) { sums[k] += off[k]; if (off[k] > most[k]) most[k] = off[k]; }
		/* (what one long tick, with the forces made once, would be off) */
		vehicles[0] = start; a_step(0, 1); slow[1] += (ticks - 1) * distance3d((real_point3d const *)&vehicles[0].object.translational_velocity, (real_point3d const *)&start.object.translational_velocity);
	}
	for (k = 0; k < 3; k++) sums[k] /= round;
	printf("%d ticks: off in place %.6f (most %.5f), speed %.6f (%.5f), turn %.6f (%.5f); a tick changes the speed by %.5f; mass points on the ground %d, hovering %d\n", ticks, sums[0], most[0], sums[1], most[1], sums[2], most[2], slow[1] / round, grounded, hovering);
	if (grounded < 10000 || hovering < 10000) return 2;
	return ticks == 2 ? sums[0] > LIMIT_PLACE2 || sums[1] > LIMIT_SPEED2 || most[0] > LIMIT_MOST2 : sums[0] > LIMIT_PLACE4 || sums[1] > LIMIT_SPEED4 || most[0] > LIMIT_MOST4;
}

/* against a wall, high over the ground: no mass point goes through it, and the way along it is the whole step's */
static int walls(void)
{
	int round, k, hits = 0;

	for (round = 0; round < 15000; round++)
	{
		struct vehicle_datum start; real_vector3d along; real way, whole, nearest = 1000.f, side = between(-3.1f, 3.1f); int ticks = rnd(2) ? 2 : 4;

		set_real_vector3d(&ground.n, 0.f, 0.f, 1.f); ground.d = -50.f; walled = 1; set_real_vector3d(&wall.n, cosf(side), sinf(side), 0.f); wall.d = 0.f;
		a_vehicle(0); designs[0].gravity_scale = 0.f; designs[0].air_friction = 0.f; designs[0].powered_mass_points.count = 0; for (k = 0; k < 8; k++) points[0][k].powered_mass_point_index = NONE;
		a_place(0, 40.f, 0.3f, 0.f); set_real_vector3d(&along, -wall.n.j, wall.n.i, 0.f);
		for (k = 0; k < 8; k++)
		{
			struct physics_instance instance; real_point3d place; physics_instance_new(&instance, 0); matrix4x3_transform_point(&instance.world_matrix, &points[0][k].position, &place); nearest = MIN(nearest, plane_height(&wall, &place));
		}
		point_from_line3d(&vehicles[0].object.position, &wall.n, between(0.02f, 0.3f) - nearest, &vehicles[0].object.position);
		start = vehicles[0]; a_step(0, ticks);
		for (k = 0; k < 8; k++)
		{
			struct physics_instance instance; real_point3d place; physics_instance_new(&instance, 0); matrix4x3_transform_point(&instance.world_matrix, &points[0][k].position, &place);
			if (plane_height(&wall, &place) < -0.0001f) return printf("round %d: a mass point is %.4f behind the wall\n", round, -plane_height(&wall, &place)), 1;
		}
		if (dot_product3d(&start.object.translational_velocity, &wall.n) * ticks > -0.32f) continue;
		hits++; way = dot_product3d((real_vector3d const *)&vehicles[0].object.position, &along) - dot_product3d((real_vector3d const *)&start.object.position, &along); whole = ticks * dot_product3d(&start.object.translational_velocity, &along);
		if (fabsf(way - whole) > 0.002f) return printf("round %d: %.4f along the wall, not %.4f\n", round, way, whole), 1;
		if (dot_product3d(&vehicles[0].object.translational_velocity, &wall.n) < 1.05f * dot_product3d(&start.object.translational_velocity, &wall.n)) return printf("round %d: the speed into the wall grows\n", round), 1;
	}
	printf("%d hits of a wall\n", hits);
	return hits < 2500 ? 2 : 0;
}

/* in the air: what the other vehicles pushed it with is given once in a step, whole */
static int pushes(void)
{
	int round, k;

	for (round = 0; round < 2000; round++)
	{
		int const count = 1 << rnd(3); real_vector3d speed, off;

		set_real_vector3d(&ground.n, 0.f, 0.f, 1.f); ground.d = 0.f; walled = 0; a_vehicle(0); designs[0].air_friction = 0.f; for (k = 0; k < 8; k++) points[0][k].powered_mass_point_index = NONE;
		a_place(0, 30.f, 0.2f, 0.f); vehicles[0].vehicle.collision_force = a_way(designs[0].mass * 0.1f);
		scale_vector3d(&vehicles[0].vehicle.collision_force, 1.f / designs[0].mass, &speed); add_vectors3d(&speed, &vehicles[0].object.translational_velocity, &speed); speed.k -= count * designs[0].gravity_scale * global_gravity;
		a_step(0, count); subtract_vectors3d(&vehicles[0].object.translational_velocity, &speed, &off);
		if (magnitude3d(&off) > 0.00001f || magnitude_squared3d(&vehicles[0].vehicle.collision_force) > 0.f) return printf("round %d: a push is %.5f off in %d ticks\n", round, magnitude3d(&off), count), 1;
	}
	return 0;
}

/* two vehicles that do not turn: the pushes of a step against those of its ticks one by one */
static int pairs(void)
{
	int round, k, touched = 0, untouched = 0; real most = 0.f;

	for (round = 0; round < 10000; round++)
	{
		struct physics_instance one, two; struct vehicle_datum start[2]; real_vector3d whole, single, off; int behind = rnd(2);

		set_real_vector3d(&ground.n, 0.f, 0.f, 1.f); ground.d = 0.f; a_vehicle(0); a_vehicle(1); a_place(0, 5.f, 0.25f, 0.f); a_place(1, 5.f, 0.25f, 0.f);
		vehicles[1].object.position.x += between(-2.6f, 2.6f); vehicles[1].object.position.y += between(-2.f, 2.f); vehicles[1].object.position.z += between(-0.5f, 0.5f); start[0] = vehicles[0]; start[1] = vehicles[1];
		set_real_vector3d(&single, 0.f, 0.f, 0.f);
		for (k = 0; k < 2; k++)
		{
			point_from_line3d(&start[0].object.position, &start[0].object.translational_velocity, (real)k, &vehicles[0].object.position); point_from_line3d(&start[1].object.position, &start[1].object.translational_velocity, (real)k, &vehicles[1].object.position);
			set_real_vector3d(&vehicles[0].vehicle.collision_force, 0.f, 0.f, 0.f); physics_instance_new(&one, 0); physics_instance_new(&two, 1 << 20); now = 0; n64_step.ticks = 1; physics_compute_vehicle_collision(&one, &two);
			add_vectors3d(&single, &vehicles[0].vehicle.collision_force, &single);
		}
		vehicles[0] = start[0]; vehicles[1] = start[1];
		/* (the other one's place is a tick old) */
		if (behind) point_from_line3d(&start[1].object.position, &start[1].object.translational_velocity, -1.f, &vehicles[1].object.position);
		physics_instance_new(&one, 0); physics_instance_new(&two, 1 << 20 | behind); n64_step.ticks = 2; physics_compute_vehicle_collision(&one, &two); whole = vehicles[0].vehicle.collision_force;
		subtract_vectors3d(&whole, &single, &off); scale_vector3d(&off, 1.f / designs[0].mass, &off);
		if (magnitude3d(&off) > most) most = magnitude3d(&off);
		if (magnitude_squared3d(&single) > 0.f) touched++; else { untouched++; if (magnitude_squared3d(&whole) > 0.f && magnitude3d(&off) > 0.00002f) return printf("round %d: a push without a touch\n", round), 1; }
	}
	printf("pairs: %d touch, %d do not; the pushes are at most %.6f off\n", touched, untouched, most);
	return touched < 2500 || untouched < 2500 ? 2 : most > 0.0004f;
}

/* the pushes of a step of four ticks (ANIMATIONS HALF RATE): each tick's push changes the speeds before the next one's */
static int pairs_of_four(void)
{
	int round, k, touched = 0; real most = 0.f, largest = 0.f;

	n64_half_animation_rate = 1;
	for (round = 0; round < 10000; round++)
	{
		struct physics_instance one, two; struct vehicle_datum start[2]; real_vector3d single, off; int behind = rnd(4);

		set_real_vector3d(&ground.n, 0.f, 0.f, 1.f); ground.d = 0.f; a_vehicle(0); a_vehicle(1); a_place(0, 5.f, 0.25f, 0.f); a_place(1, 5.f, 0.25f, 0.f);
		vehicles[1].object.position.x += between(-2.6f, 2.6f); vehicles[1].object.position.y += between(-2.f, 2.f); vehicles[1].object.position.z += between(-0.5f, 0.5f); start[0] = vehicles[0]; start[1] = vehicles[1];
		set_real_vector3d(&single, 0.f, 0.f, 0.f); now = 0;
		for (k = 0; k < 4; k++)
		{
			int which;

			for (which = 0; which < 2; which++) set_real_vector3d(&vehicles[which].vehicle.collision_force, 0.f, 0.f, 0.f);
			physics_instance_new(&one, 0); physics_instance_new(&two, 1 << 20); n64_step.ticks = 1; physics_compute_vehicle_collision(&one, &two);
			add_vectors3d(&single, &vehicles[0].vehicle.collision_force, &single);
			for (which = 0; which < 2; which++)
			{
				point_from_line3d((real_point3d *)&vehicles[which].object.translational_velocity, &vehicles[which].vehicle.collision_force, 1.f / designs[which].mass, (real_point3d *)&vehicles[which].object.translational_velocity);
				point_from_line3d(&vehicles[which].object.position, &vehicles[which].object.translational_velocity, 1.f, &vehicles[which].object.position);
			}
		}
		vehicles[0] = start[0]; vehicles[1] = start[1];
		point_from_line3d(&start[1].object.position, &start[1].object.translational_velocity, -(real)behind, &vehicles[1].object.position);
		physics_instance_new(&one, 0); physics_instance_new(&two, 1 << 20 | behind); n64_step.ticks = 4; physics_compute_vehicle_collision(&one, &two);
		subtract_vectors3d(&vehicles[0].vehicle.collision_force, &single, &off);
		most = MAX(most, magnitude3d(&off) / designs[0].mass); largest = MAX(largest, magnitude3d(&single) / designs[0].mass);
		if (magnitude_squared3d(&single) > 0.f) touched++;
	}
	n64_half_animation_rate = 0;
	printf("pairs in steps of four ticks: %d touch; the pushes are at most %.6f off, the largest is %.4f\n", touched, most, largest);
	return touched < 2500 ? 2 : most > 0.002f;
}

/* vehicles whose places in the object table are 64 apart, and one beside them: each works out all of its ticks, also when the first one stops */
static int neighbours(void)
{
	static int const places[4] = { 8, 72, 136, 10 }; int worked[4], k, n;

	for (k = 0; k < 2; k++)
	{
		int from = 10000 + 1000 * k, interval = k ? 4 : 2;

		n64_half_animation_rate = k;
		for (now = from; now < from + 80; now++)
			for (n = now >= from + 40; n < 4; n++)
				if (n64_vehicle_physics_turn(places[n] + (3 << 16), &near_list))
				{
					if (now >= from + interval && now - worked[n] != (int)n64_vehicle_physics_step()) return printf("place %d: %.0f ticks at %d, the last step was at %d\n", places[n], (double)n64_vehicle_physics_step(), now, worked[n]), 1;
					worked[n] = now;
				}
	}
	n64_half_animation_rate = 0;
	return 0;
}

/* the schedule: every tick of the game is worked out once, in its order */
static int ticks(void)
{
	int index, k;

	for (k = 0; k < 2; k++)
		for (index = 2; index < 40; index++)
		{
			int worked = 100 + index, from = 100 + index, interval = k ? 4 : 2, steps = 0;

			n64_half_animation_rate = k;
			for (now = from; now < from + 60; now++)
				if (n64_vehicle_physics_turn(index + (k << 16), &near_list))
				{
					int covered = 0;
					do covered++; while (n64_vehicle_physics_next_tick());
					if (!steps++ ? covered != 1 : worked + covered != now) return printf("object %d: %d ticks at %d, the last step was at %d\n", index, covered, now, worked), 1;
					if (covered > interval) return printf("a step of %d ticks\n", covered), 1;
					worked = now;
				}
			if (steps < 60 / interval - 1) return 1;
			/* (ANIMATIONS HALF RATE changes in the game) */
			n64_half_animation_rate = !k;
			for (; now < from + 90; now++)
				if (n64_vehicle_physics_turn(index + (k << 16), &near_list))
				{
					/* (a shorter step than the one that was waited for leaves its first ticks out, once) */
					if (MAX(worked, now - (k ? 2 : 4)) + (int)n64_vehicle_physics_step() != now) return printf("object %d: %.0f ticks at %d, the last step was at %d\n", index, (double)n64_vehicle_physics_step(), now, worked), 1;
					worked = now;
				}
			n64_half_animation_rate = k;
			/* (asleep for long, then awake: no more than a step's ticks) */
			for (now += 200; !n64_vehicle_physics_turn(index + (k << 16), &near_list); now++);
			if (n64_vehicle_physics_step() > interval) return printf("a step of %.0f ticks after a rest\n", (double)n64_vehicle_physics_step()), 1;
		}
	return 0;
}

int main(void) { int a = drives(2), b = drives(4), c = walls() | pushes(), d = pairs() | pairs_of_four(), e = ticks() | neighbours(); if (a | b | c | d | e) printf("results %d %d %d %d %d\n", a, b, c, d, e); return a == 1 || b == 1 || c == 1 || d == 1 || e == 1 || updates < 0 ? 1 : a | b | c | d | e ? 2 : 0; }
'''


# (the one feature list that the game's calls share, collision_features.c)
SHARED_LIST = r'''
#include <stdlib.h>
static struct collision_feature_list shared_list;
static int shared_list_taken;
static struct collision_feature_list *n64_shared_features_take(void) { if (shared_list_taken++) { printf("the list is in use\n"); exit(9); } return &shared_list; }
static void n64_shared_features_give(void) { shared_list_taken = 0; }
static boolean collision_features_test_vector(struct collision_feature_list const *features, real_point3d const *point, real_vector3d const *vector, struct collision_plane *collision)
{ (void)features; (void)point; (void)vector; (void)collision; printf("a way is not asked here\n"); exit(9); }
'''


def text_of(path):
    return (SOURCE / path).read_text(encoding='latin-1').replace('\r\n', '\n')


def cut(text, start, end, past=False):
    first = text.index(start)
    last = text.index(end, first + len(start))
    return text[first:last + (len(end) if past else 0)]


def function(text, name, kind=''):
    """a function's definition: from its first line to the brace that ends it"""
    found = [m for m in re.finditer(rf'^(?:__inline |static )?[\w ]+?[ \n]\*?{name}\([^;{{]*?\)\n+\{{\n.*?^\}}\n', text, re.M | re.S)]
    assert len(found) == 1, (name, len(found))
    return re.sub(r'^(?:__inline |static )?', 'static ', found[0][0], count=1)


@unittest.skipUnless(CC, 'no C compiler on this machine')
class VehicleStepTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        physics, header, matrices, planes = text_of('physics/physics.c'), text_of('math/real_math.h'), text_of('math/matrix_math.c'), text_of('math/real_math.c')
        types = [cut(header, 'union real_point2d\n', 'typedef struct real_plane3d real_plane3d;', True)]
        small = [function(header, name) for name in ('set_real_point3d', 'set_real_vector3d', 'vector_from_points3d', 'point_from_line3d', 'scale_vector3d', 'magnitude_squared3d', 'magnitude3d', 'normalize3d',
                                                      'distance_squared3d', 'distance3d', 'dot_product3d', 'cross_product3d', 'add_vectors3d', 'subtract_vectors3d', 'negate_vector3d', 'plane3d_distance_to_point', 'sine', 'cosine')]
        small.append(function(planes, 'component_vectors_from_normal3d'))
        products = [function(matrices, name) for name in ('matrix4x3_transpose', 'matrix4x3_rotation_from_quaternion', 'matrix3x3_transpose', 'matrix3x3_multiply', 'matrix3x3_from_forward_and_up', 'matrix4x3_rotation_from_axis_and_angle',
                                                          'matrix4x3_rotation_from_vectors', 'matrix4x3_from_point_and_vectors', 'matrix4x3_transform_point', 'matrix4x3_transform_vector', 'matrix4x3_transform_normal', 'matrix4x3_multiply', 'matrix3x3_transform_vector')]
        structures = [cut(physics, 'enum\n{\n\t_friction_type_point', '/* ---------- macros */'), cut(physics, '#define PHYSICS_POINT_FROM_LINE3D', 'while (0)', True),
                      cut(physics, 'struct powered_mass_point_definition\n', '};\n', True), cut(text_of('physics/physics_definitions.h'), 'struct mass_point_definition\n', 'typedef char'),
                      cut(text_of('physics/friction_datum.h'), 'struct friction_datum\n', '};\n', True), cut(text_of('physics/powered_mass_point_datum.h'), 'struct powered_mass_point_datum\n', '\n};\n', True),
                      TYPES, cut(text_of('physics/mass_point_datum.h'), 'struct mass_point_datum\n', '};\n', True), cut(text_of('physics/physics.h'), 'struct physics_instance\n', '};\n', True)]
        step = [cut(physics, '/* The vehicle step that is worked out now', '/* How far from its physics origin'), function(physics, 'n64_vehicle_sample_ticks'), function(physics, 'n64_physics_reach')]
        step += [function(physics, name) for name in ('pin_fraction', 'physics_instance_new', 'physics_step_reach', 'compute_ground_plane', 'friction_evaluate', 'physics_step_antigrav', 'physics_compute_new', 'n64_vehicle_point_velocity', 'n64_vehicle_behind')]
        step += [function(physics, name) for name in ('physics_compute_vehicle_collision', 'rotate_vectors3d_by_angular_velocity', 'physics_update_new', 'n64_vehicle_physics_step', 'n64_vehicle_physics_next_tick', 'n64_vehicle_physics_last_tick',
                                                      'n64_vehicle_physics_turn', 'physics_step_begin', 'physics_compute_again', 'physics_advance', 'physics_update')]
        near = function(text_of('physics/collisions.c').replace('__attribute__((noinline)) ', ''), 'n64_collision_test_near')
        cls.before = '\n'.join([PRELUDE, *types, *small, *products, *structures, WORLD, SHARED_LIST, near])
        cls.step = '\n'.join(step)

    def run_c(self, step):
        cases = CASES
        for name, value in dict(PLACE2='0.00015f', SPEED2='0.0012f', MOST2='0.1f', PLACE4='0.0025f', SPEED4='0.007f', MOST4='0.3f').items():
            cases = cases.replace('LIMIT_' + name, value)
        code = re.sub(r'\blong\b', 'int', '\n'.join([self.before, step, cases]))  # (the N64's long is 32 bits)
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'program'
            made = subprocess.run([CC, '-std=gnu11', '-O2', '-w', '-fms-extensions', '-fno-strict-aliasing', '-ffp-contract=off', '-x', 'c', '-', '-o', str(program), '-lm'], input=code, text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:4000])
            return subprocess.run([str(program)], text=True, capture_output=True)

    def test_a_step_is_its_ticks(self):
        ran = self.run_c(self.step)
        self.assertEqual(ran.returncode, 0, ran.stdout)

    def test_faults_are_found(self):
        for right, wrong in FAULTS:
            with self.subTest(fault=right):
                self.assertEqual(self.step.count(right), 1)
                ran = self.run_c(self.step.replace(right, wrong))
                self.assertEqual(ran.returncode, 1, ran.stdout)


FAULTS = (
    # the first tick's batch of the ground's spheres is there until the last one, and no longer
    ('\tstatic struct n64_sphere_batch batch;', '\tstruct n64_sphere_batch batch;'),
    ('\tn64_sphere_batch_end();\n', ''),
    # the other vehicles' pushes: each tick its part
    ('add_vectors3d(&total_force, &n64_step.push, &total_force);', ''),
    ('scale_vector3d(&vehicle->vehicle.collision_force, 1.0f/n64_step.ticks, &n64_step.push);', 'n64_step.push = vehicle->vehicle.collision_force;'),
    # the ground in a later tick
    ('mass_point->ground_depth = n64_step_points[mass_point_index].ground_depth - dot_product3d(&way, &mass_point->ground_plane.n);', 'mass_point->ground_depth = n64_step_points[mass_point_index].ground_depth;'),
    ('return MIN(reach, n64_step.reach);', 'return 0.0f;'),
    ('mass_point->ground_depth = collision.t - reach;', 'mass_point->ground_depth = collision.t;'),
    ('(normal->k > 0.1f ? dot_product3d(&way, normal)/normal->k : way.k);', '0.0f;'),
    ('subtract_vectors3d(total_force, &mass_point->force, total_force);', ''),
    # the last tick tests the way of the whole step
    ('\tvehicle->object.position = n64_step.position;\n', ''),
    ('\t\t\t\t\t\t(t - 1.0f)*normal_dot_way,\n', '\t\t\t\t\t\t(t - 1.0f)*normal_dot_velocity,\n'),
    # ground without a material of its own (NONE, the default material)
    ('\tshort material_type = NONE - 1;', '\tshort material_type = NONE;'),
    ('if (n64_step_points[mass_point_index].ground_depth > -1.0f)', 'if (mass_point->ground_material_type != NONE)'),
    # two vehicles
    ('return (short)((other - index) & (interval - 1));', 'return 0;'),
    ('\tadd_vectors3d(&apart, &gained, &apart);\n', ''),
    ('scale_vector3d(&velocity1, -(real)behind, &way);', ''),
    ('way.i += velocity0.i - velocity1.i;', ''),
    # the schedule
    ('\tfor (tried = 0; tried < 64 && last[slot].object_index != object_index; tried++)\n\t\tslot = (slot + 1) & 63;\n\tif (tried == 64)', '\tif (last[slot].object_index != object_index)'),
    ('\t\t\tslot = (slot + 1) & 63;\n', '\t\t\t;\n'),
    ('n64_step.ticks = (short)PIN(ticks, 1, interval);', 'n64_step.ticks = (short)MAX(ticks, 1);'),
    ('last[slot].time = now;', ''),
)


if __name__ == '__main__':
    unittest.main()
