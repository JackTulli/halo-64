"""The three flags that only the PC version's flame has (source/items/projectiles.c, HALO_N64): the shooter's whole velocity, the
shortest time until the flame sticks, a random time once it sticks. The game's own functions are cut from its files and compiled for
this machine, and projectiles are shot with them: without the flags every tick and every random number must be the ones of the
original code (the same functions without HALO_N64), with them the flame must do what the flags say. No map is needed. Faults put
into the N64's code on purpose must be found."""
import math
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'source'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

PRELUDE = r'''
#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define long int /* (the N64's: 32 bits) */
typedef int boolean; typedef float real; typedef unsigned char byte; typedef unsigned short word;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real yaw, pitch; } real_euler_angles2d;
enum { FALSE, TRUE, NONE = -1, TICKS_PER_SECOND = 30, UNSIGNED_SHORT_MAX = 65535, MAXIMUM_LOCAL_PLAYERS = 4 };
#define FLAG(bit) (1U << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define SET_FLAG(flags, bit, value) ((value) ? ((flags) |= FLAG(bit)) : ((flags) &= ~FLAG(bit)))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define PIN(value, low, high) ((value) < (low) ? (low) : (value) > (high) ? (high) : (value))
#define NUMBEROF(a) ((int)(sizeof(a) / sizeof((a)[0])))
#define VALID_INDEX(index, count) ((index) >= 0 && (index) < (count))
#define DATUM_INDEX_TO_IDENTIFIER(index) (index)
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(index) ((index) & 0xFFFF)
#define _real_epsilon 0.0001f
#define _pi 3.1415927f
#define match_assert(file, line, what) ((what) ? (void)0 : (printf("assertion: %s\n", #what), exit(3)))
#define match_vassert(file, line, what, text) match_assert(file, line, what)
#define match_assert_valid_real_vector3d(file, line, v) match_assert(file, line, valid_real_vector3d(v))
#define match_assert_valid_real_point3d(file, line, p) match_assert(file, line, valid_real_vector3d((real_vector3d const *)(p)))
#define match_assert_valid_real_vector3d_axes2(file, line, a, b) ((void)0)
#define display_assert(what, file, line, fatal) ((void)0)
#define system_exit(code) exit(3)

/* ---------- what happened, as one number, and the game's random numbers */
static uint64_t trace = 1469598103934665603ULL;
static void mix(real value) { uint32_t bits; memcpy(&bits, &value, 4); trace = (trace ^ bits) * 1099511628211ULL; }
static unsigned seed; static int draws;
static real real_random(void) { draws++; seed = seed * 1664525U + 1013904223U; return (seed >> 16) / 65536.f; }
static real real_random_range(real low, real high) { mix(low); mix(high); return low + (high - low) * real_random(); }

static real_vector3d const the_axes[] = { { 0, 0, 0 }, { 0, 0, 1 }, { 0, 0, -1 }, { 0, 1, 0 } };
static real_vector3d const *global_zero_vector3d = &the_axes[0], *global_up3d = &the_axes[1], *global_down3d = &the_axes[2], *global_left3d = &the_axes[3];
#define sine sinf
#define cosine cosf
static boolean valid_real_vector3d(real_vector3d const *v) { return v->i - v->i == 0.f && v->j - v->j == 0.f && v->k - v->k == 0.f; } /* (finite) */
static real dot_product3d(real_vector3d const *a, real_vector3d const *b) { return a->i * b->i + a->j * b->j + a->k * b->k; }
static real magnitude_squared3d(real_vector3d const *v) { return dot_product3d(v, v); }
static real magnitude3d(real_vector3d const *v) { return sqrtf(magnitude_squared3d(v)); }
static real_vector3d *scale_vector3d(real_vector3d const *v, real s, real_vector3d *result) { result->i = v->i * s; result->j = v->j * s; result->k = v->k * s; return result; }
static real normalize3d(real_vector3d *v) { real m = magnitude3d(v); if (m < 0.0001f) return 0.f; scale_vector3d(v, 1.f / m, v); return m; }
static real_vector3d *cross_product3d(real_vector3d const *a, real_vector3d const *b, real_vector3d *result)
{
	real_vector3d const c = { a->j * b->k - a->k * b->j, a->k * b->i - a->i * b->k, a->i * b->j - a->j * b->i };
	*result = c; return result;
}
static real_vector3d *perpendicular3d(real_vector3d const *a, real_vector3d *result) { real_vector3d const x = { 1, 0, 0 }; return cross_product3d(a, fabsf(a->i) < 0.7f ? &x : global_up3d, result); }
static real_vector3d *vector_from_points3d(real_point3d const *a, real_point3d const *b, real_vector3d *result) { result->i = b->x - a->x; result->j = b->y - a->y; result->k = b->z - a->z; return result; }
static real_point3d *point_from_line3d(real_point3d const *p, real_vector3d const *v, real t, real_point3d *result) { result->x = p->x + v->i * t; result->y = p->y + v->j * t; result->z = p->z + v->k * t; return result; }
static real distance3d(real_point3d const *a, real_point3d const *b) { real_vector3d v; return magnitude3d(vector_from_points3d(a, b, &v)); }
static real angle_between_vectors3d(real_vector3d const *a, real_vector3d const *b) { real m = magnitude3d(a) * magnitude3d(b); return m > 0.f ? acosf(PIN(dot_product3d(a, b) / m, -1.f, 1.f)) : 0.f; }
static real_vector3d *rotate_vector_about_axis(real_vector3d *v, real_vector3d const *n, real s, real c)
{
	real_vector3d across; real along = dot_product3d(v, n) * (1.f - c);
	cross_product3d(n, v, &across);
	v->i = v->i * c + across.i * s + n->i * along; v->j = v->j * c + across.j * s + n->j * along; v->k = v->k * c + across.k * s + n->k * along;
	return v;
}
static void component_vectors_from_direction3d(real_vector3d const *v, real_vector3d const *d, real_vector3d *parallel, real_vector3d *perpendicular)
{
	scale_vector3d(d, dot_product3d(v, d) / magnitude_squared3d(d), parallel);
	perpendicular->i = v->i - parallel->i; perpendicular->j = v->j - parallel->j; perpendicular->k = v->k - parallel->k;
}
static real_vector3d *reflect_vector3d(real_vector3d const *v, real_vector3d const *n, real_vector3d *result)
{
	real const twice = -2.f * dot_product3d(v, n);
	result->i = v->i + n->i * twice; result->j = v->j + n->j * twice; result->k = v->k + n->k * twice; return result;
}
static real_vector3d *random_vector_in_cone3d(real_vector3d const *axis, real inner, real outer, real_vector3d *result)
{
	real const angle = real_random_range(inner, outer);
	*result = *axis; return rotate_vector_about_axis(result, global_up3d, sinf(angle), cosf(angle));
}
static void set_real_euler_angles2d(real_euler_angles2d *angles, real yaw, real pitch) { angles->yaw = yaw; angles->pitch = pitch; }
static void vector3d_from_euler_angles2d(real_vector3d *v, real_euler_angles2d const *angles) { v->i = cosf(angles->yaw); v->j = sinf(angles->yaw); v->k = 0.f; }
#define periodic_function_evaluate(function, time) sinf(time)

/* ---------- the tags */
struct tag_reference { int group_tag, name, length, index; };
struct tag_block { int count; void *address; };
#define TAG_BLOCK_GET_ELEMENT(block, index, type) (&((type *)(block)->address)[index])
#define CONTRAIL_DEFINITION_TAG 0x636F6E74
struct object_attachment_definition { struct tag_reference type; };
struct _object_definition { struct tag_block attachments; };
'''

# (after the tag's and the projectile's own structures, which are cut from their files)
WORLD = r'''
struct projectile_definition { struct _object_definition object; struct _projectile_definition projectile; };
struct projectile_material_response_definition default_projectile_material_response = { .default_response = _projectile_material_response_detonate };
static struct projectile_definition the_definition;
#define projectile_definition_get(index) (&the_definition)
enum { _object_wholly_under_media_bit, _object_at_rest_bit, _object_dynamic_lighting_recompute_bit, _object_shadowless_bit, _object_deleted_when_deactivated_bit, _object_has_collision_model_bit };
enum { _object_type_biped = 0, _object_mask_unit = 3, _damage_from_weapon_bit = 0, _game_difficulty_value_guidance_vs_player = 0 };
enum { _collision_result_structure, _collision_result_object, _collision_result_media };
enum { _collision_test_for_projectiles_flags = 1, _collision_test_for_projectiles_fat_flags, _collision_user_projectiles = 1, MAXIMUM_COLLISION_USER_STACK_DEPTH = 8 };
struct location { int leaf_index; short cluster_index; };
struct _object_datum
{
	unsigned flags; int type, owner_object_index, owner_player_index, owner_team_index, parent_object_index, first_child_object_index, next_object_index, attachment_indices[8];
	real_point3d position, bounding_sphere_center; real_vector3d translational_velocity, angular_velocity, forward, up; struct location location; real incoming_function_values[4];
};
struct object_datum { int alive, definition_index; struct _object_datum object; struct _projectile_runtime_datum projectile; struct { int player_index; real_vector3d aiming_vector; } unit; };
#define projectile_runtime_datum object_datum
#define unit_datum object_datum
/* (the shooter, the vehicle that it can sit in, the one who is hit, the projectile) */
enum { SHOOTER, VEHICLE, VICTIM, SHOT, OBJECTS };
static struct object_datum objects[OBJECTS];
static struct object_datum *object_get(int index)
{
	if (!VALID_INDEX(index, OBJECTS) || !objects[index].alive) printf("no object %d\n", index), exit(2);
	return &objects[index];
}
#define object_try_and_get_and_verify_type(index, mask) (object_get(index))
#define projectile_runtime_get object_get
#define unit_get object_get
#define biped_get object_get
static int stuck_to = NONE;
static void object_attach_to_node(int parent, int child, int node)
{
	stuck_to = parent; objects[child].object.parent_object_index = parent;
	objects[child].object.next_object_index = objects[parent].object.first_child_object_index; objects[parent].object.first_child_object_index = child;
}
static void object_detach(int index) { objects[objects[index].object.parent_object_index].object.first_child_object_index = NONE; objects[index].object.parent_object_index = NONE; }
static void object_translate(int index, real_point3d const *to, struct location const *location) { objects[index].object.position = *to; }
static void object_delete(int index) { object_get(index)->alive = 0; }
static void object_get_origin(int index, real_point3d *origin) { *origin = objects[index].object.position; }
static void object_get_orientation(int index, real_vector3d *forward, real_vector3d *up) { *forward = objects[index].object.forward; if (up) *up = objects[index].object.up; }
#define object_compute_node_matrices(index) ((void)0)
#define object_compute_node_matrices_recursive(index) ((void)0)
#define object_force_inside_bsp(index, point) ((void)0)
#define scenario_location_underwater(location, point, where) FALSE

/* the walls: a side, its distance, what it is made of (an object, a victim, when it is not the level) */
struct collision_result { int type, object_index, node_index, region_index, material_index, breakable_surface_index, surface_index; short material_type; unsigned flags; real t; struct { real_vector3d n; } plane; real_point3d point; struct location location; };
static struct wall { real_vector3d n; real at; int type; short material_type; } walls[3]; static int wall_count;
static short global_current_collision_users[MAXIMUM_COLLISION_USER_STACK_DEPTH], global_current_collision_user_depth = 1;
static boolean collision_test_line(int flags, real_point3d const *from, real_point3d const *to, int ignore, struct collision_result *result)
{
	int k; boolean hit = FALSE; real_vector3d move;
	vector_from_points3d(from, to, &move); memset(result, 0, sizeof(*result)); result->t = 1.f;
	for (k = 0; k < wall_count; k++)
	{
		struct wall const *w = &walls[k]; real const a = dot_product3d(&w->n, (real_vector3d const *)from) - w->at, b = dot_product3d(&w->n, (real_vector3d const *)to) - w->at;
		if (a < 0.f || b >= 0.f || a / (a - b) >= result->t || (w->type == _collision_result_object && ignore == VICTIM)) continue;
		hit = TRUE; result->t = a / (a - b); result->type = w->type; result->object_index = w->type == _collision_result_object ? VICTIM : NONE;
		result->material_type = w->material_type; result->plane.n = w->n; point_from_line3d(from, &move, result->t, &result->point);
	}
	return hit;
}

/* what a projectile sets off */
static int effects, hurt;
static void event(int index, real a, real b) { if (index != NONE) effects++; mix((real)index); mix(a); mix(b); }
#define effect_new_attached_from_markers(effect, object, to, node, count, names, points, forwards, a, b, ...) event(effect, a, b)
#define effect_new_unattached_from_markers(effect, object, to, count, names, points, forwards, a, b, ...) event(effect, a, b)
#define ai_handle_spatial_effect(index, point, effect, noise, one) event(effect, (point)->x, (point)->y)
struct damage_data { unsigned flags; int definition_index, owner_object_index, owner_player_index, owner_team_index; short material_type; real scale, material_effect_scale; real_point3d epicenter, origin; real_vector3d direction;
	struct location location; struct projectile_material_response_definition const *material_response; };
static void damage_data_new(struct damage_data *damage, int index) { memset(damage, 0, sizeof(*damage)); damage->definition_index = index; damage->material_type = NONE; damage->scale = 1.f; }
#define object_cause_damage(damage, object, node, region, material, normal) (hurt++, event((damage)->definition_index, (damage)->scale, (damage)->direction.i))
#define breakable_surface_damage(index, damage, surface) ((void)0)
#define contrail_delete(index) ((void)0)
#define contrail_owner_collision(index, a, b) ((void)0)
struct profile_section { char const *name; int a, b; };
#define profile_enter(section) ((void)0)
#define profile_exit(section) ((void)0)
#define game_time_get() 0
#define game_engine_running() TRUE
#define game_difficulty_get_value(value) 1.f
#define unit_get_center_of_mass(index, point) (*(point) = objects[index].object.position)
#define local_player_get_player_index(index) NONE
struct player { int unit_index; };
static struct player *player_get(int index) { (void)index; exit(2); }
struct sound_location { real_point3d position; real_vector3d forward, translational_velocity; struct location game_location; };
#define sound_definition_get_maximum_distance(index) 1.f
#define unattached_impulse_sound_new(index, location, scale) ((void)0)
#define unit_get_camera_position(index, point) (*(point) = objects[index].object.position)
/* (the N64's look of a projectile: not here) */
static int n64_projectile_kind(int index) { return index % 3 + 1; }
enum { N64_FLAME_OBJECTS = 512, N64_PC_FLAMES = 1 };
static unsigned short n64_flame_of[N64_FLAME_OBJECTS];
void n64_flame(long projectile, float const *position, long shooter, long tick) { (void)projectile, (void)position, (void)shooter, (void)tick; }
void n64_flame_stops(long projectile, float const *position, float const *velocity, long tick, float part, int stuck) { (void)projectile, (void)position, (void)velocity, (void)tick, (void)part, (void)stuck; }
void n64_flame_trail(float const *position, float const *velocity) { (void)position, (void)velocity; }
void n64_flame_end(long stream, float const *position) { (void)stream, (void)position; }
void n64_unit_burns(long unit, int hurt) { (void)unit, (void)hurt; }
int n64_shot_is_teammates(long shot, long unit) { (void)shot, (void)unit; return 0; }
long n64_damage_shooter = -1;
void n64_sniper_ribbon(float const *from, float const *to) { (void)from, (void)to; }
#define n64_projectile_moved(index, projectile, to) ((void)0)
/* (the lists of objects near a ray: none here) */
#define n64_collision_item_list_drop() ((void)0)
#define n64_collision_projectile_list_take(from, to) ((void)0)
#define n64_collision_near_list_end() ((void)0)
'''

SHOTS = r'''
static void thing(int index, real i, real j, real k)
{
	struct object_datum *object = &objects[index];
	memset(object, 0, sizeof(*object)); object->alive = 1; object->object.type = index == VEHICLE ? 1 : index == SHOT ? 5 : _object_type_biped;
	object->object.owner_object_index = object->object.parent_object_index = object->object.first_child_object_index = object->object.next_object_index = object->unit.player_index = NONE;
	object->object.translational_velocity = (real_vector3d){ i, j, k }; object->object.forward.i = object->object.up.k = 1.f; object->unit.aiming_vector.i = 1.f;
}
static real rnd(real low, real high) { static unsigned s = 1; s = s * 1103515245U + 12345U; return low + (high - low) * ((s >> 16) & 32767) / 32767.f; }

/* the weapon's part (weapons.c, trigger_create_projectiles): the shot's direction, off the aim by the weapon's error, and the
shooter's velocity along the aim; nobody aims a weapon without a shooter, and some weapons are never aimed */
static void shoot(int owner, real error, boolean aimed)
{
	real_point3d origin = { 0, 0, 0 }; real_vector3d forward = { 1, 0, 0 }; real velocity = 0.f; struct object_datum *shot = &objects[SHOT];
	if (owner != NONE && aimed) unit_adjust_projectile_ray(owner, &origin, &forward, &velocity, FALSE, TRUE);
	thing(SHOT, 0, 0, 0);
	shot->object.owner_object_index = owner; shot->object.forward = forward;
	rotate_vector_about_axis(&shot->object.forward, global_up3d, sinf(error), cosf(error));
	scale_vector3d(&shot->object.forward, velocity, &shot->object.translational_velocity);
	projectile_new(SHOT);
}

static void a_look(struct object_datum *shot) { (void)shot; }

/* the PC version's flame, with these flags (its numbers are the tag's) */
static void flames(int flags, char const *who, real hit_at, int count)
{
	static struct projectile_material_response_definition sticks[1]; int n;
	memset(sticks, 0, sizeof(sticks)); sticks[0].default_response = _projectile_material_response_attach; sticks[0].default_effect.index = sticks[0].detonation_effect.index = sticks[0].potential_effect.index = NONE;
	memset(&the_definition, 0, sizeof(the_definition));
	the_definition.projectile.flags = flags; the_definition.projectile.timer_lower_bound = 1.3f; the_definition.projectile.timer_upper_bound = 8.f; the_definition.projectile.maximum_range = 16.f;
	the_definition.projectile.initial_velocity = 0.12f; the_definition.projectile.air_damage_range_lower_bound = the_definition.projectile.air_damage_range_upper_bound = 100.f;
	the_definition.projectile.flyby_sound.index = the_definition.projectile.attached_detonation_damage.index = NONE;
	the_definition.projectile.material_responses.count = 1; the_definition.projectile.material_responses.address = sticks;
	walls[0] = (struct wall){ { -1, 0, 0 }, -hit_at, _collision_result_object, 0 }; wall_count = hit_at > 0.f;
	for (n = 1; n <= count; n++)
	{
		struct object_datum *shot = &objects[SHOT]; int tick, first, hit = 0; real reach = 0.f, ran = 0.f, after = 0.f; int owner = SHOOTER; boolean aimed = TRUE; real error = 0.f; real_vector3d born; real rate;
		seed = n * 2654435761U; draws = 0; thing(SHOOTER, 0, 0, 0); thing(VEHICLE, 0.3f, -0.2f, 0.05f); thing(VICTIM, 0, 0, 0);
		if (!strcmp(who, "runs")) thing(SHOOTER, 0.05f, 0.07f, 0.01f), error = 0.1f;
		if (!strcmp(who, "not aimed")) thing(SHOOTER, 0.05f, 0.07f, 0.01f), aimed = FALSE;
		if (!strcmp(who, "sits")) thing(SHOOTER, 9, 9, 9), objects[SHOOTER].object.parent_object_index = VEHICLE; /* (its own velocity is an old one) */
		if (!strcmp(who, "gone")) objects[SHOOTER].alive = 0, owner = NONE;
		shoot(owner, error, aimed); born = shot->object.translational_velocity; first = draws; rate = shot->projectile.detonation_timer_delta;
		if (!strcmp(who, "gone afterwards")) objects[SHOOTER].alive = 0;
		for (tick = 1; tick < 1000; tick++)
		{
			projectile_update(SHOT); reach = shot->object.position.x;
			a_look(shot);
			if (!hit && TEST_FLAG(shot->projectile.flags, _projectile_attached_bit)) hit = tick, ran = shot->projectile.detonation_timer, after = shot->projectile.detonation_timer_delta;
			if (!shot->alive) break;
		}
		printf("%.6f %.6f %.6f %d %.8f %.6f %d %d %.8f %.8f %d\n", born.i, born.j, born.k, first, rate, reach, tick, hit, ran, after, draws);
	}
}

/* projectiles of all kinds without the three flags: everything that happens to them, each tick */
static int others(int count)
{
	static struct projectile_material_response_definition responses[3]; static struct object_attachment_definition contrail = { { CONTRAIL_DEFINITION_TAG } };
	int n, k, tick, stuck = 0, bounced = 0, burst = 0;
	for (n = 1; n <= count; n++)
	{
		struct _projectile_definition *p = &the_definition.projectile; struct object_datum *shot = &objects[SHOT];
		memset(&the_definition, 0, sizeof(the_definition)); memset(responses, 0, sizeof(responses));
		p->flags = (unsigned)rnd(0, 15.99f); p->detonation_timer_starts = (short)rnd(0, 2.99f); p->function_inputs[0] = _projectile_export_function_time_remaining;
		p->timer_lower_bound = rnd(0, 1) < 0.2f ? 0.f : rnd(0.1f, 3); p->timer_upper_bound = p->timer_lower_bound == 0.f ? 0.f : p->timer_lower_bound + (rnd(0, 1) < 0.3f ? 0.f : rnd(0, 5));
		p->arming_time = rnd(0, 1) < 0.7f ? 0.f : rnd(0, 1); p->collision_radius = rnd(0, 1) < 0.5f ? 0.f : 0.1f; p->minimum_velocity = rnd(0, 0.02f); p->maximum_range = rnd(0, 1) < 0.3f ? 0.f : rnd(1, 40);
		p->air_gravity_scale = rnd(0, 1) < 0.5f ? 0.f : rnd(0, 1); p->initial_velocity = rnd(0.05f, 1); p->final_velocity = rnd(0, 1) < 0.5f ? p->initial_velocity : p->initial_velocity * 0.5f;
		p->air_damage_range_lower_bound = rnd(0, 5); p->air_damage_range_upper_bound = p->air_damage_range_lower_bound + rnd(1, 9); p->water_damage_range_upper_bound = 9.f;
		p->flyby_sound.index = NONE; p->impact_damage.index = 77; p->attached_detonation_damage.index = rnd(0, 1) < 0.5f ? NONE : 78; p->effect.index = 79; p->super_detonation.index = 80; p->detonation_started.index = 81;
		p->material_responses.count = 3; p->material_responses.address = responses;
		the_definition.object.attachments.count = n & 1; the_definition.object.attachments.address = &contrail;
		for (k = 0; k < 3; k++)
		{
			struct projectile_material_response_definition *r = &responses[k];
			r->default_response = (short)rnd(0, 4.99f); r->potential_response = (short)rnd(0, 4.99f); r->potential_skip_fraction = rnd(0, 1); r->default_effect.index = 82; r->potential_effect.index = 83; r->detonation_effect.index = 84;
			r->angular_noise = rnd(0, 1) < 0.5f ? 0.f : 0.1f; r->velocity_noise = rnd(0, 1) < 0.5f ? 0.f : 0.01f; r->initial_friction = 0.3f; r->parallel_friction = rnd(0, 0.9f); r->perpendicular_friction = rnd(0, 0.9f);
		}
		walls[0] = (struct wall){ { 0, 0, 1 }, -rnd(0.1f, 2), _collision_result_structure, 0 }; walls[1] = (struct wall){ { -1, 0, 0 }, -rnd(1, 20), rnd(0, 1) < 0.6f ? _collision_result_object : _collision_result_structure, 1 };
		walls[2] = (struct wall){ { 0, 1, 0 }, -rnd(0.1f, 4), _collision_result_structure, 2 }; wall_count = (int)rnd(0, 3.99f);
		seed = n * 2654435761U; draws = 0; effects = hurt = 0; stuck_to = NONE;
		thing(SHOOTER, rnd(-0.1f, 0.1f), rnd(-0.1f, 0.1f), rnd(-0.1f, 0.1f)); thing(VEHICLE, rnd(-0.4f, 0.4f), rnd(-0.4f, 0.4f), 0); thing(VICTIM, 0, 0, 0);
		if (n % 5 == 0) objects[SHOOTER].object.parent_object_index = VEHICLE;
		shoot(n % 7 ? SHOOTER : NONE, rnd(-0.1f, 0.1f), n % 3); objects[SHOT].definition_index = n;
		for (tick = 1; tick < 600 && shot->alive; tick++)
		{
			real_vector3d const *v = &shot->object.translational_velocity; real const before = v->k + v->j;
			projectile_update(SHOT);
			mix(shot->object.position.x); mix(shot->object.position.y); mix(shot->object.position.z); mix(v->i); mix(v->j); mix(v->k); mix((real)shot->projectile.flags); mix((real)shot->projectile.action); mix((real)draws);
			mix(shot->projectile.detonation_timer); mix(shot->projectile.detonation_timer_delta); mix(shot->projectile.arming_time); mix(shot->projectile.odometer); mix((real)shot->alive);
			bounced += v->k + v->j > before + 0.02f;
		}
		stuck += TEST_FLAG(shot->projectile.flags, _projectile_attached_bit); burst += shot->projectile.action == _projectile_action_detonate;
		printf("%d %016" PRIx64 " %d\n", n, trace, draws);
	}
	return stuck < count / 20 || bounced < count / 20 || burst < count / 5;
}
int main(int count, char **words)
{
	if (count == 2) return others(atoi(words[1]));
	flames(atoi(words[1]), words[2], (real)atof(words[3]), atoi(words[4]));
	return 0;
}
'''

WHOLE_VELOCITY, RANDOM_STUCK, SHORTEST_FREE, LONGEST_STUCK = 16, 32, 64, 4
FLAME = WHOLE_VELOCITY | RANDOM_STUCK | SHORTEST_FREE
SPEED, SHORTEST, LONGEST, RANGE = 0.12, 1.3, 8.0, 16.0  # (the tag's, as in flames())
HIT_DRAWS = 2  # (every hit draws them: the noise of its velocity and of its angle)
RUNS, VEHICLE = (0.05, 0.07, 0.01), (0.3, -0.2, 0.05)
ERROR = (math.cos(0.1), math.sin(0.1), 0.0)

# the N64's code as it is, a fault in its place, its name and the check that must find it
FAULTS = (
    # the shooter's velocity
    ('object_get_velocities(\n\t\t\tprojectile->object.owner_object_index,\n\t\t\t&projectile->object.translational_velocity,\n\t\t\tNULL);',
     'real_vector3d v; object_get_velocities(projectile->object.owner_object_index, &v, NULL); projectile->object.translational_velocity.i += v.i;'
     'projectile->object.translational_velocity.j += v.j; projectile->object.translational_velocity.k += v.k;', 'the velocity along the shot twice', 'velocity'),
    ('object_get_velocities(\n\t\t\tprojectile->object.owner_object_index,\n\t\t\t&projectile->object.translational_velocity,\n\t\t\tNULL);',
     'projectile->object.translational_velocity = object_get(projectile->object.owner_object_index)->object.translational_velocity;', "the passenger's own velocity", 'velocity'),
    (' &&\n\t\tprojectile->object.owner_object_index != NONE)', ')', 'a shooter that is gone is asked', 'velocity'),
    ('if (TEST_FLAG(definition->projectile.flags, _projectile_combine_initial_velocity_with_parent_velocity_bit) &&', 'if (', 'the whole velocity for all', 'same_without_the_flags'),
    # the time until it sticks
    ('|| TEST_FLAG(definition->projectile.flags, _projectile_minimum_unattached_detonation_time)', '', 'a random time in flight', 'time_in_flight'),
    ('|| TEST_FLAG(definition->projectile.flags, _projectile_minimum_unattached_detonation_time)',
     '|| TEST_FLAG(definition->projectile.flags, _projectile_random_detonation_time_when_attached_bit)', "the neighbour's flag", 'time_in_flight'),
    ('|| TEST_FLAG(definition->projectile.flags, _projectile_minimum_unattached_detonation_time)', '|| TRUE', 'the shortest time for all', 'same_without_the_flags'),
    # the time once it sticks
    ('else if (TEST_FLAG(definition->projectile.flags, _projectile_random_detonation_time_when_attached_bit))', 'else if (FALSE)', "the flight's time goes on", 'time_when_stuck'),
    ('else if (TEST_FLAG(definition->projectile.flags, _projectile_random_detonation_time_when_attached_bit))', 'else', 'a random time for all', 'same_without_the_flags'),
    ('else if (TEST_FLAG(definition->projectile.flags, _projectile_random', 'if (TEST_FLAG(definition->projectile.flags, _projectile_random', 'not the longest time', 'time_when_stuck'),
    ('real detonation_ticks = real_random_range(\n\t\t\t\tdefinition->projectile.timer_lower_bound,', 'real detonation_ticks = real_random_range(\n\t\t\t\t0.f,', 'shorter than the shortest', 'time_when_stuck'),
    ('definition->projectile.timer_upper_bound) * TICKS_PER_SECOND;', 'definition->projectile.timer_upper_bound);', 'seconds as ticks', 'time_when_stuck'),
    ('real detonation_ticks = real_random_range(\n', 'real detonation_ticks = (projectile->projectile.detonation_timer = 0.f) + real_random_range(\n', 'the timer starts again', 'time_when_stuck'),
)


def function(text, head):
    """a function's definition, from its first line to the brace that ends it"""
    for found in re.finditer('^' + re.escape(head), text, re.M):
        brace, end = text.find('\n{', found.start()), text.find(';', found.start())
        if brace != -1 and (end == -1 or brace < end):
            return text[found.start():text.index('\n}\n', brace) + 3]
    raise ValueError('not found: ' + head)


def between(text, first, last):
    at = text.index(first)
    return text[at:text.index(last, at)]


class Shot:
    """a line of flames(): the velocity, random numbers and timer's rate at birth, the place and tick of its end, the tick when it
    stuck (0: never), the timer and its new rate then, all random numbers"""
    def __init__(self, line):
        v = line.split()
        self.velocity, self.born_draws, self.rate, self.reach = tuple(map(float, v[:3])), int(v[3]), float(v[4]), float(v[5])
        self.end, self.stuck, self.ran, self.stuck_rate, self.draws = int(v[6]), int(v[7]), float(v[8]), float(v[9]), int(v[10])


@unittest.skipIf(CC is None, 'no C compiler')
class ProjectileFlagsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        projectiles, tag, objects, units, weapons = ((SOURCE / name).read_text(encoding='latin-1').replace('\r\n', '\n') for name in (
            'items/projectiles.c', 'items/projectile_definitions.h', 'objects/objects.c', 'units/units.c', 'items/weapons.c'))
        cls.projectiles = projectiles
        # (shoot() does what this line does: when it changes, the flag's velocity must be looked at again)
        assert weapons.count('scale_vector3d(&data.forward, velocity, &data.translational_velocity);') == 1
        cls.code = '\n'.join([
            PRELUDE, between(tag, 'enum\n{\n\t_projectile_material_response_disappear', '/* ---------- macros */'),
            between(tag, 'struct projectile_material_response_definition\n{', 'struct projectile_definition\n{'),
            between(projectiles, 'enum projectile_datum_flags\n{', '/* ---------- macros */'),
            between(projectiles, 'struct _projectile_runtime_datum\n{', 'struct projectile_runtime_datum\n{'), 'static real const global_gravity = 0.0035651791f;',
            WORLD, '#ifdef HALO_N64', function(projectiles, 'static __attribute__((noinline)) void n64_flame_tick('), '#endif',
            between(projectiles, 'static real projectile_calculate_deceleration_from_distances(', '/* ---------- public code */'),
            *(function(objects, name) for name in ('long object_get_ultimate_parent(', 'void object_get_velocities(')),
            function(units, 'void unit_adjust_projectile_ray('),
            *(function(projectiles, name) for name in (
                'void projectile_export_function_values(', 'boolean projectile_new(', 'boolean projectile_update(',
                'static real projectile_calculate_deceleration_from_distances(', 'static void projectile_adjust_for_angular_velocity_change(',
                'static void projectile_calculate_deceleration(', 'static void projectile_set_action(', 'static void projectile_effect_new(',
                'static boolean projectile_collision_test_line(', 'static void projectile_detonate(', 'static void projectile_collision(')), SHOTS])
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.original, cls.n64 = cls.made(cls.code, 'original'), cls.made('#define HALO_N64\n' + cls.code, 'n64')

    @classmethod
    def made(cls, code, name):
        program = Path(cls.folder.name) / name
        # (-ffp-contract=off: the two programs calculate alike on every machine)
        made = subprocess.run([CC, '-std=gnu11', '-O1', '-w', '-ffp-contract=off', '-fno-strict-aliasing', '-x', 'c', '-', '-o', str(program), '-lm'],
                              input=code, text=True, capture_output=True)
        if made.returncode:
            raise RuntimeError(made.stderr[:4000])
        return program

    def run_c(self, program, *words):
        ran = subprocess.run([str(program), *map(str, words)], text=True, capture_output=True)
        self.assertEqual(ran.returncode, 0, ran.stdout[-300:])
        return ran.stdout

    def flames(self, program, flags, who='stands', hit_at=0, count=1):
        return [Shot(line) for line in self.run_c(program, flags, who, hit_at, count).splitlines()]

    def near(self, found, expected, room=2e-6):
        for a, b in zip(found, expected, strict=True):
            self.assertAlmostEqual(a, b, delta=room)

    # ---------- what must be so (the programs with a fault are given to these checks too)

    def same_without_the_flags(self, program):
        self.assertEqual(self.run_c(program, 3000), self.run_c(self.original, 3000))
        for flags in (0, LONGEST_STUCK):
            for who, hit_at in (('stands', 0), ('runs', 0), ('sits', 0), ('gone', 0), ('stands', 2)):
                self.assertEqual(self.run_c(program, flags, who, hit_at, 40), self.run_c(self.original, flags, who, hit_at, 40))

    def velocity(self, program):
        straight, turned = (SPEED, 0, 0), tuple(SPEED * e for e in ERROR)
        for others in (0, RANDOM_STUCK | SHORTEST_FREE):
            for who, forward, whole, along in (
                    ('stands', straight, (0, 0, 0), (0, 0, 0)), ('runs', turned, RUNS, tuple(RUNS[0] * e for e in ERROR)),
                    ('gone afterwards', straight, (0, 0, 0), (0, 0, 0)), ('not aimed', straight, RUNS, (0, 0, 0)),
                    ('sits', straight, VEHICLE, (VEHICLE[0], 0, 0)), ('gone', straight, (0, 0, 0), (0, 0, 0))):
                shot, = self.flames(program, WHOLE_VELOCITY | others, who)
                self.near(shot.velocity, [a + b for a, b in zip(forward, whole)])
                shot, = self.flames(program, others, who)
                self.near(shot.velocity, [a + b for a, b in zip(forward, along)])

    def time_in_flight(self, program):
        shortest = SHORTEST * 30
        for flags in (SHORTEST_FREE, FLAME):
            for shot in self.flames(program, flags, count=60):
                self.near((shot.rate * shortest,), (1,), 1e-5)
                self.assertEqual((shot.born_draws, shot.draws, shot.stuck), (0, 0, 0))
                self.assertIn(shot.end, (39, 40))
                self.assertTrue(SPEED * (shortest - 1.5) < shot.reach < SPEED * (shortest + 0.5), shot.reach)
        for flags in (0, RANDOM_STUCK, WHOLE_VELOCITY):
            shots = self.flames(program, flags, count=200)
            self.assertEqual({(shot.born_draws, shot.draws) for shot in shots}, {(1, 1)})
            self.assertGreater(max(shot.reach for shot in shots), RANGE - 0.5)

    def time_when_stuck(self, program):
        for hit_at in (0.5, 2, 4):
            for flags, born_draws in ((RANDOM_STUCK, 1), (RANDOM_STUCK | SHORTEST_FREE, 0), (FLAME, 0)):
                times = []
                for shot in self.flames(program, flags, hit_at=hit_at, count=300):
                    self.assertEqual((shot.born_draws, shot.draws), (born_draws, born_draws + HIT_DRAWS + 1))
                    self.assertEqual(shot.stuck, math.ceil(hit_at / SPEED - 1e-6))
                    # what ran in flight stays, the rest goes at the new rate
                    self.near((shot.ran,), (shot.stuck * shot.rate,), 1e-5)
                    self.assertAlmostEqual(shot.end - shot.stuck, (1 - shot.ran) / shot.stuck_rate, delta=1.01)
                    self.near((shot.reach,), (hit_at,), 1e-5)
                    times.append(1 / shot.stuck_rate / 30)
                self.assertTrue(SHORTEST - 1e-4 <= min(times) < SHORTEST + 0.2, min(times))
                self.assertTrue(LONGEST - 0.2 < max(times) <= LONGEST + 1e-4, max(times))
            # without the flag the flight's time goes on; the older flag's longest time comes first
            for shot in self.flames(program, SHORTEST_FREE, hit_at=hit_at, count=20):
                self.assertEqual((shot.draws, shot.stuck_rate), (HIT_DRAWS, shot.rate))
            for shot in self.flames(program, LONGEST_STUCK | RANDOM_STUCK, hit_at=hit_at, count=20):
                self.assertEqual(shot.draws, HIT_DRAWS)
                self.near((shot.stuck_rate * LONGEST * 30,), (1,), 1e-5)

    # ---------- the tests

    def test_other_projectiles_are_the_same(self):
        self.same_without_the_flags(self.n64)

    def test_a_flame_with_a_timer_gets_no_fire_at_its_end(self):
        # (n64_flame_end: the Xbox maps' flame, which has none)
        stand_in = 'void n64_flame_end(long stream, float const *position) { (void)stream, (void)position; }'
        self.assertEqual(self.code.count(stand_in), 1)
        code = '#define HALO_N64\n' + self.code.replace(stand_in, stand_in.replace('{ ', '{ exit(4); '))
        kind = '{ return index % 3 + 1; }'
        self.assertEqual(code.count(kind), 1)
        code = code.replace(kind, '{ return 2; }')  # (every projectile a flame)
        self.flames(self.made(code, 'fire'), FLAME, count=60)
        condition = 'definition->projectile.timer_upper_bound == 0.0f &&\n\t\t\tn64_projectile_kind('
        self.assertEqual(code.count(condition), 1)
        fault = self.made(code.replace(condition, 'n64_projectile_kind('), 'fire-fault')
        self.assertEqual(subprocess.run([str(fault), str(FLAME), 'stands', '0', '60'], capture_output=True).returncode, 4)

    def test_a_flame_that_sticks_burns_whom_it_sticks_to(self):
        # (n64_unit_burns: each tick, without a hurt; never one in flight)
        stand_in = 'void n64_unit_burns(long unit, int hurt) { (void)unit, (void)hurt; }'
        kind = '{ return index % 3 + 1; }'
        condition = ('	if (projectile->object.parent_object_index != NONE &&\n'
                     '		!n64_shot_is_teammates(projectile_index, projectile->object.parent_object_index))\n		n64_unit_burns(')
        code = '#define HALO_N64\n' + self.code
        for text in (stand_in, kind, condition):
            self.assertEqual(code.count(text), 1)
        code = code.replace(kind, '{ return 2; }').replace(stand_in, 'void n64_unit_burns(long unit, int hurt) '
                                                           '{ exit(!hurt && unit != NONE && unit == stuck_to ? 5 : 6); }')

        def ends(program, hit_at):
            return subprocess.run([str(program), str(FLAME), 'stands', str(hit_at), '40'], capture_output=True).returncode
        program, fault = self.made(code, 'sticks'), self.made(code.replace(condition, '		n64_unit_burns('), 'sticks-fault')
        self.assertEqual((ends(program, 0), ends(program, 2)), (0, 5))
        self.assertEqual(ends(fault, 0), 6)

    def test_the_two_flames_have_their_own_fire(self):
        # (n64_flame: the PC version's, which has a timer; n64_flame_trail: the Xbox maps')
        code = '#define HALO_N64\n' + self.code.replace('{ return index % 3 + 1; }', '{ return 2; }')
        code = code.replace('(unsigned short)(projectile_index >> 16)', '0x8003')  # (an object's number is never 0)
        timer = 'the_definition.projectile.timer_lower_bound = 1.3f; the_definition.projectile.timer_upper_bound = 8.f;'
        listed, trail = 'void n64_flame(long projectile, float const *position, long shooter, long tick) { ', 'void n64_flame_trail(float const *position, float const *velocity) { '
        for text in (timer, listed, trail):
            self.assertEqual(code.count(text), 1)

        def ends(name, code):
            program = self.made(code.replace(listed, listed + 'exit(8); ').replace(trail, trail + 'exit(9); '), name)
            return subprocess.run([str(program), str(FLAME), 'stands', '0', '1'], capture_output=True).returncode
        self.assertEqual((ends('pc-flame', code), ends('xbox-flame', code.replace(timer, ''))), (8, 9))

    def test_a_number_that_comes_again_is_a_new_flame(self):
        # (the same object's place and number, three flames one after the other: each enters the list, once)
        code = '#define HALO_N64\n' + self.code.replace('{ return index % 3 + 1; }', '{ return 2; }')
        listed, new = 'void n64_flame(long projectile, float const *position, long shooter, long tick) { ', 'if (N64_PC_FLAMES) n64_flame_of[projectile_index & (N64_FLAME_OBJECTS - 1)] = 0;'
        for text in (listed, new, '(unsigned short)(projectile_index >> 16)'):
            self.assertEqual(code.count(text), 1)
        code = code.replace('(unsigned short)(projectile_index >> 16)', '0x8003').replace(listed, listed + 'n64_flame_of[projectile] = 0x8003; printf("enters\\n"); ')
        for name, one, times in (('again', code, 3), ('again-fault', code.replace(new, ''), 1)):
            self.assertEqual(self.run_c(self.made(one, name), FLAME, 'stands', 0, 3).count('enters'), times)

    def test_the_fire_is_where_the_flame_is_until_it_sticks(self):
        # (n64_flame_place, read once a frame: a flame that sticks has its position in the space of the body's node)
        place = function(self.projectiles, 'int n64_flame_place(')
        condition, stand_in = ' || flame->object.parent_object_index != NONE', 'static void a_look(struct object_datum *shot) { (void)shot; }'
        for text, one in ((place, condition), (self.code, stand_in)):
            self.assertEqual(text.count(one), 1)

        def ends(name, place, hit_at):
            look = place + '''static void a_look(struct object_datum *shot)
{
	float at[3] = { 9, 9, 9 }, velocity[3]; int free = shot->object.parent_object_index == NONE;
	if (!shot->alive) return;
	if (n64_flame_place(SHOT, at, velocity) != free || (free && at[0] != shot->object.position.x)) exit(7);
	if (!free) exit(5);
}'''
            program = self.made('#define HALO_N64\n' + self.code.replace(stand_in, look), name)
            return subprocess.run([str(program), str(FLAME), 'stands', str(hit_at), '40'], capture_output=True).returncode
        self.assertEqual((ends('place', place, 0), ends('place', place, 2)), (0, 5))
        self.assertEqual(ends('place-fault', place.replace(condition, ''), 2), 7)

    def test_the_fire_ends_where_the_flame_does(self):
        # (n64_flame_stops: once a flame, with its place in the world, not in the space of the body that it sticks to; where
        # it strikes a body, or where its time is up. Each line: x, velocity, part of the tick, whether it sticks to a body)
        stand_in = 'void n64_flame_stops(long projectile, float const *position, float const *velocity, long tick, float part, int stuck) { (void)projectile, (void)position, (void)velocity, (void)tick, (void)part, (void)stuck; }'
        told = '''static void n64_flame_stops(long projectile, float const *position, float const *velocity, long tick, float part, int stuck)
{
	(void)tick; if (projectile != SHOT || position[1] || position[2]) exit(7);
	printf("ends %.4f %.4f %.4f %d\\n", position[0], velocity[0], part, stuck);
}'''
        attach, body = 'stuck_to = parent; objects[child].object.parent_object_index = parent;', 'static void a_look(struct object_datum *shot) { (void)shot; }'
        struck, timed = 'if (n64_fire) n64_flame_stops(projectile_index, (const float *)&collision.point, (const float *)&average_velocity,', 'if (n64_fire && collision_count == 0 && projectile->object.parent_object_index == NONE)'
        code = '#define HALO_N64\n' + self.code.replace('{ return index % 3 + 1; }', '{ return 2; }')
        for text in (stand_in, attach, body, struck, timed):
            self.assertEqual(code.count(text), 1)
        # (a body's node: another place)
        code = code.replace(stand_in, told).replace(attach, attach + ' objects[child].object.position.x -= 100.f;')

        def ends(name, code, hit_at, count=1):
            done = subprocess.run([str(self.made(code, name)), str(FLAME), 'stands', str(hit_at), str(count)], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0)
            return [tuple(map(float, line.split()[1:])) for line in done.stdout.splitlines() if line.startswith('ends ')]
        # a body 0.5 away, at 0.12 a tick: struck in the fifth tick, a sixth of it on; each of three flames once
        body_hit = ends('ends-body', code, 0.5, 3)
        self.assertEqual(len(body_hit), 3)
        for end in body_hit:
            self.near(end, (0.5, SPEED, 0.5 / SPEED % 1, 1), 1e-3)
        # nothing in the way: once, where its time is up
        air = ends('ends-air', code, 0, 3)
        self.assertEqual(len(air), 3)
        for x, velocity, part, stuck in air:
            self.near((velocity, part, x / SPEED % 1, stuck), (SPEED, 0, 0, 0), 1e-2)
        # the planted faults: neither call; the flame's own place, which is that of the tick before; the end of one that sticks
        self.assertEqual(ends('ends-fault-1', code.replace(struck, struck.replace('n64_fire', '0')), 0.5), [])
        self.assertEqual(ends('ends-fault-2', code.replace(timed, 'if (0)'), 0), [])
        self.assertLess(ends('ends-fault-3', code.replace(struck, struck.replace('collision.point', 'projectile->object.position')), 0.5)[0][0], 0.49)
        self.assertEqual(ends('ends-fault-4', code.replace(struck, struck.replace('average_velocity', 'projectile->object.translational_velocity')), 0.5)[0][1], 0)
        self.assertEqual(len(ends('ends-fault-5', code.replace(timed, 'if (n64_fire && collision_count == 0)'), 0.5)), 2)

    def test_the_original_code_does_not_read_the_flags(self):
        for who, hit_at in (('runs', 0), ('sits', 0), ('stands', 2)):
            self.assertEqual(self.run_c(self.original, FLAME, who, hit_at, 40), self.run_c(self.n64, 0, who, hit_at, 40))

    def test_the_shooters_whole_velocity_once(self):
        self.velocity(self.n64)

    def test_the_shortest_time_in_flight(self):
        self.time_in_flight(self.n64)

    def test_a_random_time_when_stuck(self):
        self.time_when_stuck(self.n64)

    def test_faults_are_found(self):
        for number, (right, wrong, name, check) in enumerate(FAULTS):
            with self.subTest(fault=name):
                self.assertEqual(self.code.count(right), 1)
                program = self.made('#define HALO_N64\n' + self.code.replace(right, wrong), f'fault{number}')
                with self.assertRaises(AssertionError):
                    getattr(self, check)(program)


if __name__ == '__main__':
    unittest.main()
