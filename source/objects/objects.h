/*
OBJECTS.H

file has inline function assertions.
*/

#ifndef __OBJECTS_H
#define __OBJECTS_H
#pragma once

/* ---------- headers */

#include "object_definitions.h"
#include "object_types.h"

#include "math/real_math.h"
#include "memory/data.h"
#include "structures/cluster_partitions.h"

/* ---------- constants */

enum
{
	OBJECT_ITERATOR_SIGNATURE = 0x86868686,
	MAXIMUM_CLUSTERS_PER_OBJECT = 32,
#ifdef HALO_LINUX
	/* the native builds' larger object pool (halo_port_capacity.h). The
	garbage limits keep January's proportions: 5/10/20 % of the pool (the pool
	only allocates at its end, so these are also the bytes one tick may
	allocate before a compaction), 2.5/5/10 % of the object headers, and
	75/50/30 active garbage objects per 16 players in the game
	(objects.c: active_garbage_limit), so campaign and games of up to 16
	players keep the Xbox's */
	OBJECT_MEMORY_POOL_SIZE = HALO_PORT_OBJECT_MEMORY_POOL_SIZE,
#ifdef HALO_PORT_OBJECT_MEMORY_RESERVE
	/* (the N64: of the pool less its reserve, which stays free but for what
	cannot be collected, halo_n64_limits.h) */
	OBJECT_MEMORY_RESERVE = HALO_PORT_OBJECT_MEMORY_RESERVE,
#else
	OBJECT_MEMORY_RESERVE = 0,
#endif
	GARBAGE_LIMIT_FREE_MEMORY_CRITICAL = OBJECT_MEMORY_RESERVE + (HALO_PORT_OBJECT_MEMORY_POOL_SIZE-OBJECT_MEMORY_RESERVE)/20,
	GARBAGE_LIMIT_FREE_MEMORY_TRIGGER = OBJECT_MEMORY_RESERVE + (HALO_PORT_OBJECT_MEMORY_POOL_SIZE-OBJECT_MEMORY_RESERVE)/10,
	GARBAGE_LIMIT_FREE_MEMORY_TARGET = OBJECT_MEMORY_RESERVE + (HALO_PORT_OBJECT_MEMORY_POOL_SIZE-OBJECT_MEMORY_RESERVE)/5,
	GARBAGE_LIMIT_FREE_OBJECTS_CRITICAL = HALO_PORT_MAXIMUM_OBJECTS_PER_MAP/40,
	GARBAGE_LIMIT_FREE_OBJECTS_TRIGGER = HALO_PORT_MAXIMUM_OBJECTS_PER_MAP/20,
	GARBAGE_LIMIT_FREE_OBJECTS_TARGET = HALO_PORT_MAXIMUM_OBJECTS_PER_MAP/10,
	GARBAGE_LIMIT_ACTIVE_GARBAGE_CRITICAL = 75,
	GARBAGE_LIMIT_ACTIVE_GARBAGE_TRIGGER = 50,
	GARBAGE_LIMIT_ACTIVE_GARBAGE_TARGET = 30,
#else
	OBJECT_MEMORY_POOL_SIZE = 0x100000,
	GARBAGE_LIMIT_FREE_MEMORY_CRITICAL = 52428,
	GARBAGE_LIMIT_FREE_MEMORY_TRIGGER = 104857,
	GARBAGE_LIMIT_FREE_MEMORY_TARGET = 209715,
	GARBAGE_LIMIT_FREE_OBJECTS_CRITICAL = 51,
	GARBAGE_LIMIT_FREE_OBJECTS_TRIGGER = 102,
	GARBAGE_LIMIT_FREE_OBJECTS_TARGET = 204,
	GARBAGE_LIMIT_ACTIVE_GARBAGE_CRITICAL = 75,
	GARBAGE_LIMIT_ACTIVE_GARBAGE_TRIGGER = 50,
	GARBAGE_LIMIT_ACTIVE_GARBAGE_TARGET = 30,
#endif
};

enum
{
	MAXIMUM_MARKERS_PER_OBJECT = 64,
#ifdef HALO_LINUX
	/* the native builds' larger object limits (halo_port_capacity.h) */
	MAXIMUM_OBJECTS_PER_MAP = HALO_PORT_MAXIMUM_OBJECTS_PER_MAP,
	MAXIMUM_RENDERED_OBJECTS = HALO_PORT_MAXIMUM_RENDERED_OBJECTS,
#else
	MAXIMUM_OBJECTS_PER_MAP = 2048,
	MAXIMUM_RENDERED_OBJECTS = 256,
#endif
};

enum
{
	_object_header_active_bit = 0,
	_object_header_visible_bit,
	_object_header_being_created_bit,
	_object_header_being_deleted_bit,
	_object_header_do_not_update_bit,
	_object_header_connected_to_map_bit,
	_object_header_automatically_deactivate_bit,
	_object_header_child_bit,
	NUMBER_OF_OBJECT_HEADER_FLAGS,
};

enum
{
	_object_invisible_bit = 0,
	_object_on_ground_bit,
	_object_on_media_bit,
	_object_partially_under_media_bit,
	_object_wholly_under_media_bit,
	_object_at_rest_bit,
	_object_child_locations_invalid_bit,
	_object_animates_automatically_bit,
	_object_has_attached_lights_bit,
	_object_has_attached_shader_bit,
	_object_has_attached_looping_sounds_bit,
	_object_connected_to_map_bit,
	_object_mirrored_bit,
	_object_dynamic_lighting_recompute_bit,
	_object_static_lighting_recompute_bit,
	_object_static_lighting_raycast_sideways_bit,
	_object_garbage_bit,
	_object_cannot_be_garbage_bit,
	_object_shadowless_bit,
	_object_deleted_when_deactivated_bit,
	_object_cannot_be_activated_bit,
	_object_outside_of_map_bit,
	_object_movie_star_bit,
	_object_do_not_recompute_node_matrices_bit,
	_object_no_collisions_bit,
	_object_has_collision_model_bit,
	_object_force_baseline_update_bit,
	_object_has_been_updated_from_network_bit,
	NUMBER_OF_OBJECT_DATA_FLAGS,
};

enum
{
	_new_object_mirrored_bit = 0,
	_new_object_never_automatically_delete_bit,
	NUMBER_OF_NEW_OBJECT_DATA_FLAGS,
};


enum
{
	_object_passed_body_damage_threshold_bit = 0,
	_object_passed_shield_damage_threshold_bit,
	_object_dead_bit,
	_object_shield_depleted_bit,
	_object_shield_over_charging_bit,
	_object_die_act_of_god_bit,
	_object_die_act_of_god_silent_bit,
	_object_melee_attack_inhibited_bit,
	_object_ranged_attack_inhibited_bit,
	_object_walking_inhibited_bit,
	_object_cannot_hold_weapon_bit,
	_object_cannot_take_damage_bit,
	_object_shield_charging_bit,
	_object_die_act_of_god_no_statistics_bit,
	NUMBER_OF_OBJECT_DAMAGE_FLAGS,
};

enum
{
	_object_attachment_type_light = 0,
	_object_attachment_type_looping_sound,
	_object_attachment_type_effect,
	_object_attachment_type_contrail,
	_object_attachment_type_particle_system,
	NUMBER_OF_OBJECT_ATTACHMENT_TYPES,
};

enum
{
	_object_function_reference_none = 0,
	_object_function_reference_a,
	_object_function_reference_b,
	_object_function_reference_c,
	_object_function_reference_d,
	NUMBER_OF_OBJECT_FUNCTION_REFERENCES,
};

enum
{
	_object_function_none = 0,
	_object_function_body_vitality,
	_object_function_shield_vitality,
	_object_function_recent_body_damage,
	_object_function_recent_shield_damage,
	_object_function_random_constant,
	_object_function_umbrella_shield_vitality,
	_object_function_shield_stun,
	_object_function_recent_umbrella_shield_vitality,
	_object_function_umbrella_shield_stun,
	_object_function_first_region_damage,
	_object_function_last_region_damage = 17,
	_object_function_alive,
	_object_function_compass,
	NUMBER_OF_OBJECT_FUNCTION_MODES,
};

enum
{
	_object_change_color_a = 0,
	_object_change_color_b,
	_object_change_color_c,
	_object_change_color_d,
	NUMBER_OF_OBJECT_CHANGE_COLORS,
};

enum
{
	_pvs_activation_normal = 0,
	_pvs_activation_object,
	_pvs_activation_cluster,
	NUMBER_OF_OBJECT_PVS_ACTIVATION_TYPES,
};

enum
{
	_garbage_collect_everything = 0,
	_garbage_collect_active_objects,
	_garbage_collect_for_space,
	NUMBER_OF_GARBAGE_COLLECTION_MODES,
};


/* ---------- macros */

#define object_header_get(index)			((struct object_header_datum*)datum_get(object_header_data, (index)))
#define object_header_try_and_get(index)	((struct object_header_datum*)datum_try_and_get(object_header_data, (index)))

#define object_get(index)			((struct object_datum*)object_get_and_verify_type(index, _object_mask_all))
#define object_try_and_get(index)	((struct object_datum*)object_try_and_get_and_verify_type(index, _object_mask_all))

/* the inline assertions below report January's __FILE__ for this header, and January spelled it
   two ways: its string census has "..\objects\objects.h" defined by action_vehicle (and
   referenced by render_objects) and "c:\halo\source\objects\objects.h" defined by
   object_lights; a unit that needs the absolute spelling defines OBJECTS_H_FILE first */
#ifndef OBJECTS_H_FILE
#define OBJECTS_H_FILE "..\\objects\\objects.h"
#endif

/* ---------- structures */

typedef void (*object_deleted_proc)(long);


struct object_cluster_iterator
{
	struct cluster_partition *cluster_partition;
	long reference_index;
};

struct object_header_datum
{
	short identifier;
	byte flags;
	byte type;
	short cluster_index;
	short data_size;
	struct object_datum *datum;
};

struct location
{
	long leaf_index;
	short cluster_index;
	word bonus;
};

struct animation_state
{
	short index;
	short frame_index;
};

struct object_animation_state
{
	long animation_graph_index;
	struct animation_state state;
	short interpolation_frame_index;
	short interpolation_frame_count;
};

struct object_header_block_reference
{
	short size;
	short offset;
};

struct _object_datum
{
	unsigned long flags;
	long magic_number;
	real_point3d position;
	real_vector3d translational_velocity;
	real_vector3d forward;
	real_vector3d up;
	real_vector3d angular_velocity;
	struct location location;
	real_point3d bounding_sphere_center;
	real bounding_sphere_radius;
	real scale;
	short type;
	word render_flags;
	short owner_team_index;
	short name_index;
	short idle_ticks;
	short variant_number;
	long owner_player_index;
	long owner_object_index;
	long owner_object_definition_index;
	struct object_animation_state animation;
	real maximum_body_vitality;
	real maximum_shield_vitality;
	real body_vitality;
	real shield_vitality;
	real current_shield_damage;
	real current_body_damage;
	long umbrella_shield_object_index;
	real recent_shield_damage;
	real recent_body_damage;
	long shield_damage_decay_timer;
	long body_damage_decay_timer;
	short shield_stun_ticks;
	word damage_flags;
	long scenery_idx;
	long first_cluster_reference_index;
	long next_garbage_object_index;
	long next_object_index;
	long first_child_object_index;
	long parent_object_index;
	char parent_node_index;
	byte pad[1];
	boolean force_shield_update;
	byte functions_active_flags;
	real incoming_function_values[NUMBER_OF_INCOMING_OBJECT_FUNCTIONS];
	real outgoing_function_values[NUMBER_OF_OUTGOING_OBJECT_FUNCTIONS];
	char attachment_types[MAXIMUM_NUMBER_OF_ATTACHMENTS_PER_OBJECT];
	long attachment_indices[MAXIMUM_NUMBER_OF_ATTACHMENTS_PER_OBJECT];
	long first_widget_index;
	long cached_render_state_index;
	word regions_destroyed_flags;
	short forced_shader_permutation_index;
	byte region_damage[MAXIMUM_REGIONS_PER_OBJECT];
	byte region_permutations[MAXIMUM_REGIONS_PER_OBJECT];
	real_rgb_color base_change_colors[NUMBER_OF_OBJECT_CHANGE_COLORS];
	real_rgb_color outgoing_change_colors[NUMBER_OF_OBJECT_CHANGE_COLORS];
	struct object_header_block_reference original_node_orientations;
	struct object_header_block_reference node_orientations;
	struct object_header_block_reference node_matrices;
};

struct object_datum
{
	long definition_index;
	struct _object_datum object;
};

struct object_iterator
{
	unsigned long type_flags;
	byte flags;
	short absolute_index;
	long index;
	unsigned long signature;
};

struct objects_information
{
	short object_count;
	short active_object_count;
	real used_memory;
};

struct object_marker
{
	short node_index;
	real_matrix4x3 node_matrix;
	real_matrix4x3 matrix;
};

struct object_placement_data
{
	long definition_index;
	unsigned long flags;
	long owner_player_index;
	long owner_object_index;
	long owner_object_definition_index;
	short owner_team_index;
	short variant_number;
	real_point3d position;
	real height;
	real_vector3d translational_velocity;
	real_vector3d forward;
	real_vector3d up;
	real_vector3d angular_velocity;
	real_rgb_color change_colors[NUMBER_OF_OBJECT_CHANGE_COLORS];
};

/* ---------- prototypes/OBJECTS.C */

struct scenario_object_permutation;

long cluster_get_first_noncollideable_object(long *reference_index, short cluster_index);
long cluster_get_next_noncollideable_object(long *reference_index);
long cluster_get_first_collideable_object(long *reference_index, short cluster_index);
long cluster_get_next_collideable_object(long *reference_index);
short object_get_next_cluster(struct object_cluster_iterator *iterator, long object_index);
void *object_try_and_get_and_verify_type(long object_index, unsigned long valid_type_flags);
void *object_get_and_verify_type(long object_index, unsigned long valid_type_flags);
void object_iterator_new(struct object_iterator *iterator, unsigned long type_flags, byte flags);
void *object_iterator_next(struct object_iterator *iterator);
#ifdef HALO_N64
/* (the after-load procs: the types' bits from the loaded headers) */
void n64_objects_of_type_make(void);
void n64_object_reaches_forget(void);
/* (port/n64/game/n64_render_game.c: the same for the picture's list of objects) */
void n64_render_forget_objects(void);
#endif
long object_get_ultimate_parent(long object_index);
void object_add_scenario_permutation(long object_index, struct scenario_object_permutation *permutation);
void object_set_object_index_for_name_index(short name_index, long object_index);
void objects_fix_for_deleted_object(long deleted_object_index);
#ifdef HALO_N64
void n64_objects_delete_items(long const *item_indices, short count);
#endif
void object_set_garbage(long object_index, boolean garbage);
void garbage_collect_now(void);
void objects_information_get(struct objects_information *information);
void object_pvs_set_object(long object_index);
void object_pvs_set_camera_point(short camera_point_index);
void object_pvs_clear(void);
short objects_get_activating_cluster_index(void);
void object_definition_predict(long definition_index);
void object_predict(long object_index);
void object_beautify(long object_index, boolean beautiful);
void *object_header_block_get(long object_index, struct object_header_block_reference *reference);
boolean object_header_block_allocate(long object_index, short block_reference_offset, short size);
void object_scripting_set_collideable(long object_index, boolean collideable);
void object_marker_begin(void);
void object_marker_end(void);
boolean object_unmarked_function(long object_index);
boolean object_mark_function(long object_index);
void objects_place(void);
long find_objects_from_point_vector(
	real_point3d const *position,
	real_vector3d const *direction,
	boolean(*add_object_function)(long, void *),
	void *custom_data,
	long maximum_object_count,
	long *object_indices);
void objects_dump_memory(void);
void objects_initialize(void);
void objects_initialize_for_new_map(void);
void objects_dispose_from_old_map(void);
void objects_dispose(void);
void object_activate(long object_index);
void object_deactivate(long object_index);
void object_reset(long object_index);
void object_placement_data_new(struct object_placement_data *data, long definition_index, long owner_object_index);
void object_disconnect_from_map(long object_index);
short object_get_first_cluster(struct object_cluster_iterator *iterator, long object_index);
real_matrix4x3 *object_get_node_matrices(long object_index);
char const *object_get_attachment_marker_name(long object_index, short attachment_index);
boolean object_has_node(long object_index, short node_index);
void object_set_automatic_deactivation(long object_index, boolean automatic_deactivation);
void object_set_visibility(long object_index, boolean visible_flag);
void object_get_velocities(long object_index, real_vector3d *translational_velocity, real_vector3d *angular_velocity);
struct location *object_get_location(long object_index, struct location *location);
void object_start_interpolation(long object_index, short frame_count);
void object_offset_interpolation(long object_index, real_vector3d *offset);
void object_permute_region(long object_index, char *permutation_name, short desired_region_index, boolean active_flag);
boolean object_get_function_value(long object_index, short function_index, real *value_reference);
short objects_in_clusters_by_indices(unsigned long class_flags, short cluster_count, short const *cluster_indices, short maximum_object_count, long *object_indices);
long object_index_from_name_index(short name_index);
void objects_disconnect_from_structure_bsp(void);
boolean object_visible_to_any_player(long object_index);
void object_pvs_activate(long object_index);
void objects_scripting_set_scale(long object_index, real scale, short interpolation_frame_count);
void object_delete(long object_index);
void object_reconnect_to_map(long object_index, struct location const *location);
real_matrix4x3 *object_get_node_matrix(long object_index, short node_index);
short object_get_marker_by_name(long object_index, char const *name, struct object_marker *markers, short maximum_marker_count);
void object_align_marker_to_matrix(struct object_datum *object, struct object_marker const *child_marker, real_matrix4x3 const *destination_matrix);
void object_detach(long child_object_index);
real_point3d *object_get_origin(long object_index, real_point3d *origin);
void object_get_orientation(long object_index, real_vector3d *forward, real_vector3d *up);
real_matrix4x3 *object_get_world_matrix(long object_index, real_matrix4x3 *matrix);
void object_inverse_kinematics(long hand_object_index, char *hand_marker_name, long grip_object_index, char *grip_marker_name, real_matrix4x3 *node_matrices);
short objects_in_sphere(unsigned long class_flags, unsigned long type_flags, struct location const *location, real_point3d const *center, real radius, long *object_indices, short maximum_count);
void objects_reconnect_to_structure_bsp(void);
void objects_paparazzi(void);
void object_export_function_values(long object_index);
void object_compute_node_matrices(long object_index);
#ifdef HALO_N64
void n64_object_poses_forget(void);
void n64_resting_objects_forget(void);
void n64_rider_poses_make(void);
void n64_object_node_asked(long object_index, short node_index);
#endif
void objects_scripting_detach(long parent_object_index, long child_object_index);
void object_render_debug(long object_index);
void object_set_position(long object_index, real_point3d const *position, real_vector3d const *forward, real_vector3d const *up);
#ifdef HALO_N64
void n64_vehicle_set_position(long object_index, real_point3d const *position, real_vector3d const *forward, real_vector3d const *up);
#endif
void object_translate(long object_index, real_point3d const *new_position, struct location const *new_location);
#ifdef HALO_N64
void n64_object_translate_in_place(long object_index);
void n64_still_objects_forget(void);
/* objects_update looks at this object again: a flag of its header was set, or
scenery was given an animation */
void n64_object_mark_header(long object_index);
/* counts every connect and disconnect of an object (damage.c: has one been
made, removed or moved since) */
extern unsigned long n64_object_map_connections;
/* before a cluster's whole list of noncollideable objects is read */
void n64_projectile_links_make(void);
void n64_projectile_links_forget(void);
#endif
long object_new(struct object_placement_data *data);
void object_attach_to_node(long parent_object_index, long child_object_index, short parent_node_index);
boolean object_force_inside_bsp(long object_index, real_point3d const *known_good_point);
void object_compute_node_matrices_recursive(long object_index);
long object_new_from_scenario(struct scenario_object_datum *scenario_object, struct tag_block *palette);
void object_attach_to_marker(long parent_object_index, char const *parent_marker_name, long child_object_index, char const *child_marker_name);
long object_new_by_name(short name_index);
void objects_scripting_attach(long parent_object_index, char const *parent_marker_name, long child_object_index, char const *child_marker_name);
void object_delete_immediately(long object_index);
void objects_garbage_collection(void);
void objects_update(void);
void objects_memory_compact(void);


/* ---------- prototypes/OBJECT_DELETED_PROCS.C */

void object_deleted_procs_call(long deleted_object_index);

/* ---------- globals */

extern boolean debug_objects_names;
extern boolean debug_objects_pathfinding_spheres;
extern boolean debug_objects_physics;
extern boolean debug_objects_root_node;

extern long global_object_marker;

extern struct cluster_partition noncollideable_object_cluster_partition;
extern struct cluster_partition collideable_object_cluster_partition;

extern boolean debug_object_garbage_collection;

extern struct data_array *object_header_data;

#ifdef HALO_N64
/* datum_get and datum_try_and_get on the object headers, inline (the same
tests, asserts aside): object lookups were most of datum_get's calls, 6-7%
of the processor in a game as a function of its own.

The tests are datum_get's, in fewer instructions. The array's elements are
object headers (objects_initialize makes it with
sizeof(struct object_header_datum), and nothing else sets a data array's
size), so a header is found with a shift and adds, not a multiply by
data->size (mult and mflo, five cycles). A data array's count and maximum
count are never negative, so the index's low half taken as unsigned is
below them exactly when, taken as a short, it is neither negative nor at or
past them: a negative short is 0x8000 or more. (NONE's low half is 0xFFFF,
past any count: try_and_get needs no test of its own for it.) And an index
without an identifier names whatever header is in use at its place, one
with an identifier only the header with that identifier (which is then in
use: identifiers in use are never 0) -- one compare in the common case
instead of three. */
typedef char n64_object_header_size_assert[sizeof(struct object_header_datum) == 12 ? 1 : -1];

static __inline__ __attribute__((always_inline)) struct object_header_datum *n64_object_header_in(
	long object_index,
	short limit)
{
	unsigned long absolute_index = (unsigned short)object_index;
	long identifier = object_index >> 16;
	struct object_header_datum *header;

	if (absolute_index >= (unsigned long)(unsigned short)limit)
		return NULL;
	header = (struct object_header_datum *)object_header_data->data + absolute_index;
	if (!identifier)
		return header->identifier ? header : NULL;
	return header->identifier == identifier ? header : NULL;
}

/* datum_try_and_get's tests (in use below the maximum count) and
datum_get's (below the count), always inline: the two functions below, and
the few in objects.c that are object lookups themselves */
#define n64_object_header_try_lookup(object_index) \
	n64_object_header_in((object_index), object_header_data->maximum_count)
#define n64_object_header_lookup(object_index) \
	n64_object_header_in((object_index), object_header_data->count)

static __inline struct object_header_datum *n64_object_header_try_and_get(
	long object_index)
{
	return n64_object_header_try_lookup(object_index);
}

static __inline struct object_header_datum *n64_object_header_get(
	long object_index)
{
	return n64_object_header_lookup(object_index);
}

#undef object_header_get
#undef object_header_try_and_get
#define object_header_get(index)			n64_object_header_get(index)
#define object_header_try_and_get(index)	n64_object_header_try_and_get(index)

/* object_mark_function on the datum, for a caller that has it already (a
walk of a cluster's objects in collisions.c looks each header up first, for
its type: the mark was a second lookup of the same object) */
static __inline__ __attribute__((always_inline)) boolean n64_object_mark(
	struct object_datum *object)
{
	if (object->object.magic_number != global_object_marker)
	{
		object->object.magic_number = global_object_marker;
		return TRUE;
	}
	return FALSE;
}

/* Where each object is, in four bytes: a square around its bounding sphere as
seen from above, in quarters of a world unit, for each slot of the header
table. A ray, a pill or a place asks every object of the clusters it touches,
and on a large level nearly all of them are far away; each cost its header and
its sphere, two or three cache misses. Who walks a cluster makes a box around
the query first (n64_reach_box_from_sphere, n64_reach_box_from_vector) and
looks up only the objects whose square touches it.

Both are rounded outward, by more than the float sums of the sphere tests can
be off, so an object left out is one that its own sphere test leaves out. The
test stays: this one never says that an object is in reach.

An entry: x in the top twelve bits, y in the next twelve, both signed, and the
half side in the low eight, where N64_OBJECT_REACH_UNKNOWN is an object that no
box leaves out. The table is no part of the game's state. An entry is written
with the sphere, always from it (n64_object_reach_set). It is unknown for a new
object until then, for a sphere too far out or too large for it, and for all
objects on a new map and when a saved game is loaded. Whatever writes an
object's bounding sphere must call n64_object_reach_set after it. */
#define N64_OBJECT_REACH_UNKNOWN 0xFF

/* A bit for each slot of the object table for which the last answer of the
picture's list stands (port/n64/game/n64_render_game.c gather_frame_objects,
which sets it): its entry is right as it is, for an object that lies or stands by
itself with nothing on it; or it has none, for a slot that is empty, an object
that is not shown and one without a model. Whatever changes what such an answer
is made from takes the bit away: the bounding sphere (n64_object_reach_set), the
cluster, another parent, another object that is hung on it, its visibility, its
birth and its end. (A move in memory: n64_memory_pool_moves, memory_pool.h.)
Nothing of the game reads it. */
extern unsigned long n64_objects_listed[MAXIMUM_OBJECTS_PER_MAP / 32];

#define n64_object_unlist(object_index) \
	((void)(n64_objects_listed[((object_index) & (MAXIMUM_OBJECTS_PER_MAP - 1)) >> 5] &= ~(1UL << ((object_index) & 31))))

extern unsigned long n64_object_reaches[MAXIMUM_OBJECTS_PER_MAP];

typedef char n64_object_reach_slots_assert[(MAXIMUM_OBJECTS_PER_MAP & (MAXIMUM_OBJECTS_PER_MAP - 1)) == 0 ? 1 : -1];

struct n64_reach_box
{
	long low[2];
	unsigned long size[2];
};

void n64_reach_box_from_sphere(
	struct n64_reach_box *box,
	real_point3d const *center,
	real radius);
void n64_reach_box_from_vector(
	struct n64_reach_box *box,
	real_point3d const *point,
	real_vector3d const *vector);

/* TRUE: no query inside the box reaches the object's bounding sphere */
static __inline__ __attribute__((always_inline)) boolean n64_object_out_of_box(
	long object_index,
	struct n64_reach_box const *box)
{
	unsigned long const reach = n64_object_reaches[object_index & (MAXIMUM_OBJECTS_PER_MAP - 1)];
	unsigned long const radius = reach & 0xFF;

	/* (one unsigned compare an axis: below the low side wraps past the high) */
	return
		((unsigned long)(((long)reach >> 20) - box->low[0]) + radius > box->size[0] + radius * 2 ||
		(unsigned long)(((long)(reach << 12) >> 20) - box->low[1]) + radius > box->size[1] + radius * 2) &&
		radius != N64_OBJECT_REACH_UNKNOWN;
}
#endif

extern boolean debug_objects_position_velocity;
extern boolean debug_objects_bounding_spheres;
extern boolean debug_objects_collision_models;

/* ---------- public code */

__inline short object_get_type(
	long object_index)
{
	return object_header_get(object_index)->type;
}

__inline void object_get_bounding_sphere(
	long object_index,
	real_point3d *center,
	real *radius)
{
	struct object_datum *object = object_get(object_index);

	match_assert(OBJECTS_H_FILE, 535, center);
	match_assert(OBJECTS_H_FILE, 536, radius);

	*center = object->object.bounding_sphere_center;
	*radius = object->object.bounding_sphere_radius;

	return;
}

__inline void object_get_render_bounding_sphere(
	long object_index,
	real_point3d *center,
	real *radius)
{
	struct object_datum *object = object_get(object_index);

	match_assert(OBJECTS_H_FILE, 551, center);
	match_assert(OBJECTS_H_FILE, 552, radius);

	*center = object->object.bounding_sphere_center;
	*radius = object_definition_get(object->definition_index)->object.render_bounding_radius;

	return;
}


#ifdef HALO_N64_CUSTOM_MAPS
/* (the custom cartridge: making room for a player's spawn, game_engine.c) */
void objects_compact_memory(void);
boolean objects_last_new_lacked_room(void);
/* (whether a view drew the object in the current frame or the two before
it: port/n64/game/n64_render_game.c) */
boolean n64_object_recently_seen(long object_index);
#endif

#endif // __OBJECTS_H
