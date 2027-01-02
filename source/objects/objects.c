#ifdef HALO_N64_PC_EXPANSION
#include "../../port/n64/src/n64_pc_content.h"
#endif
/*
OBJECTS.C
*/

/* ---------- headers */

#include "cseries.h"
#ifdef HALO_N64
#include "n64_debug_flags.h"
#endif
#include "objects.h"

#include "damage.h"
#include "light_definitions.h"
#include "object_lights.h"
#include "object_types.h"

#include "ai/ai_debug.h"
#include "bitmaps/bitmaps.h"
#include "cache/predicted_resources.h"
#include "cseries/errors.h"
#include "cseries/profile.h"
#include "devices/device_definitions.h"
#include "devices/devices.h"
#include "editor/editor_stubs.h"
#include "effects/contrail_definitions.h"
#include "effects/contrails.h"
#include "effects/effect_definitions.h"
#include "effects/effects.h"
#include "effects/particle_system_definitions.h"
#include "effects/particle_systems.h"
#include "game/game.h"
#include "game/game_engine.h"
#include "game/players.h"
#include "items/weapons.h"
#include "main/console.h"
#include "math/periodic_functions.h"
#include "memory/memory_pool.h"
#include "models/model_animation_definitions.h"
#include "models/model_definitions.h"
#include "models/models.h"
#include "objects/scenery.h"
#include "objects/widgets/widgets.h"
#include "physics/collision_bsp.h"
#include "physics/collision_model_definitions.h"
#include "physics/collision_models.h"
#include "physics/collision_usage.h"
#include "physics/collisions.h"
#include "physics/physics.h"
#include "physics/physics_definitions.h"
#include "render/render_debug.h"
#include "saved games/game_state.h"
#include "scenario/scenario.h"
#include "scenario/scenario_definitions.h"
#include "sound/sound_definitions.h"
#include "sound/game_sound.h"
#include "structures/structure_bsp_definitions.h"
#ifdef HALO_N64
#include "structures/structures.h"
#endif
#include "units/units.h"
#include "units/bipeds.h"
#ifdef HALO_N64
#include "units/vehicle_datum.h"
#endif

/* ---------- constants */


/* ---------- macros */

#define MAXIMUM_DUMPS 1024


// This is dangerous, bungie returns the same value regardless of whether the index is valid
#define OBJECT_INCOMING_FUNCTION_GET_VALUE(object, index)	\
((index)>=NUMBER_OF_INCOMING_OBJECT_FUNCTIONS+1 ?			\
(object)->object.incoming_function_values[(index)-1] :		\
(object)->object.incoming_function_values[(index)-1])

#define OBJECT_FRAME_INDEX_GET(object_index) ((object_index) + game_time_get())

#ifdef HALO_N64
/* object_header_block_get on a datum in hand: it looks the object up again
for the same datum, then adds the block's offset (its asserts are out) */
#define N64_OBJECT_BLOCK(object, reference) \
	((void *)((byte *)(object) + (object)->object.reference.offset))
#endif

/* ---------- structures */

struct object_globals
{
	boolean initial_placement;
	boolean object_marker_initialized;
	boolean force_garbage_collection;
	short active_garbage_object_count;
	long first_garbage_object_index;
	unsigned long last_active_cluster_bits[16];
	unsigned long active_cluster_bits[16];
	long last_garbage_warn_time;
	short pvs_activation_type;
	union
	{
		long object_index;
		short cluster_index;
	} pvs_activation;
};

struct object_memory_release_function
{
	void(*init_function)(unsigned char *, short);
	boolean(*function)(char *, unsigned char *, unsigned char *, short);
};

struct dump_datum
{
	long definition_index;
	short object_type;
	short maximum_size;
	long total_size;
	short count;
	short active_count;
	short garbage_count;
	short dead_count;
	short outside_map_count;
	short at_rest_count;
};

/* ---------- prototypes */

#ifdef HALO_LINUX
/* port/linux/game/network_objects.c's: a client of the distributed netcode
makes the host's objects at the host's datum indices, and deletes them only
on the host's word */
long network_objects_new_object_index(void);
boolean network_objects_creating_host_object(void);
boolean network_objects_may_delete(long object_index);
#endif

static void object_connect_lights(long object_index, boolean disconnect, boolean reconnect);
static void object_name_list_allocate(void);
static void object_name_list_free(void);
static void object_name_list_clear(void);
static void object_name_list_new(long object_index, short name_index);
static void object_name_list_delete(long object_index);
static long object_name_list_lookup(short name_index);
static long recursive_object_adder(
	long object_index,
	boolean(*add_object_function)(long, void *),
	void *custom_data,
	long object_count,
	long maximum_count,
	long *object_indices);
static long sort_dumps(struct dump_datum const *dump1, struct dump_datum const *dump2);
static void object_add_to_dump(long object_index, struct dump_datum *dump);
static void object_dump_write(FILE *stream, struct dump_datum *dump);
static short object_find_region_permutations_available_with_variant(struct model_region *region, short variant_number, short *available_indices);
static boolean object_select_random_region_permutations_by_variant(long object_index, struct model *model, short variant_number);
static short object_determine_variant_number(long object_index, struct model *model);
static void object_choose_random_region_permutations(long object_index);
static void object_add_to_list(long *first_object_reference, long object_index);
static void object_remove_from_list(long *first_object_reference, long object_index);
static void attachments_delete(long object_index);
static void object_create_attachments(long object_index);
static void object_delete_attachments(long object_index);
static void object_delete_recursive(long object_index, boolean delete_siblings);
static void object_compute_function_values(long object_index);
static void object_compute_change_colors(long object_index);
#ifdef HALO_N64
static void n64_change_colors_forget(void);
static void n64_vehicle_pose_made(long object_index, struct object_datum const *object);
static void n64_vehicle_pose_make(long object_index, struct object_datum *object);
static void n64_rider_pose_asked(long object_index, struct object_datum *object);
#endif

/* ---------- globals */

static const struct object_memory_release_function object_memory_release_procs[3] =
{
	{ NULL, ai_release_inactive_swarms },
	{ ai_find_inactive_encounters, ai_release_inactive_encounters },
	{ NULL, NULL }
};
static long *object_name_list = NULL;
static struct memory_pool *object_memory_pool = NULL;
#ifdef HALO_PORT_OBJECT_MEMORY_BY_MAP
/* what this map's object memory has less than OBJECT_MEMORY_POOL_SIZE
(n64_object_memory_new); counted as free where garbage collection asks, so
that it starts and ends at the same used size with either */
static long n64_object_memory_left_out = 0;
#define OBJECT_MEMORY_LEFT_OUT n64_object_memory_left_out
#else
#define OBJECT_MEMORY_LEFT_OUT 0
#endif
static struct object_globals *object_globals = NULL;

boolean debug_objects_names;
boolean debug_objects_pathfinding_spheres;
boolean debug_objects_physics;
boolean debug_objects_root_node;

long global_object_marker;

struct cluster_partition noncollideable_object_cluster_partition;
struct cluster_partition collideable_object_cluster_partition;
#ifdef HALO_N64
/* whether any device of this map ever left its pose for later
(_device_n64_pose_waits_bit), or a rider (n64_rider_pose_later) */
int n64_object_poses_wait;
/* the vehicle whose pose waits for the end of its update
(n64_vehicle_set_position); NONE: no vehicle's does */
static long n64_vehicle_pose_waits = NONE;
/* the riders whose pose waits: a bit for each of n64_rider_poses */
static unsigned long n64_rider_poses_wait;
#ifdef HALO_N64_CAMPAIGN
/* (no bots there: no pose of theirs waits, one empty place is left) */
#define N64_RIDER_POSES_WAIT 0
#define NUMBER_OF_N64_RIDER_POSES 1
#else
#define N64_RIDER_POSES_WAIT n64_rider_poses_wait
#define NUMBER_OF_N64_RIDER_POSES 6
#endif
short n64_pose_nodes = MAXIMUM_NODES_PER_MODEL;
/* (a pose of the first nodes: those that it makes the matrices of) */
static unsigned long n64_pose_chain;
#endif

boolean debug_object_garbage_collection;

struct data_array *object_header_data;

boolean debug_objects_position_velocity = FALSE;

/* ---------- public code */

long cluster_get_first_noncollideable_object(
	long *reference_index,
	short cluster_index)
{
#ifdef HALO_N64
	n64_projectile_links_make();
#endif
	return cluster_partition_get_first_datum(
		&noncollideable_object_cluster_partition,
		reference_index,
		cluster_index);
}

long cluster_get_next_noncollideable_object(
	long *reference_index)
{
	return cluster_partition_get_next_datum(
		&noncollideable_object_cluster_partition,
		reference_index);
}

long cluster_get_first_collideable_object(
	long *reference_index,
	short cluster_index)
{
	return cluster_partition_get_first_datum(
		&collideable_object_cluster_partition,
		reference_index,
		cluster_index);
}

long cluster_get_next_collideable_object(
	long *reference_index)
{
	return cluster_partition_get_next_datum(
		&collideable_object_cluster_partition,
		reference_index);
}

short object_get_next_cluster(
	struct object_cluster_iterator *iterator,
	long object_index)
{
	match_assert(
		"c:\\halo\\SOURCE\\objects\\objects.c",
		1049,
		iterator->cluster_partition==&collideable_object_cluster_partition || iterator->cluster_partition==&noncollideable_object_cluster_partition);

	return cluster_partition_get_next_cluster(iterator->cluster_partition, &iterator->reference_index);
}

void *object_try_and_get_and_verify_type(
	long object_index,
	unsigned long valid_type_flags)
{
#ifdef HALO_N64
	/* (the header's lookup in here, not called from here: object_try_and_get,
	unit_try_and_get and the rest are one call that makes no frame) */
	struct object_header_datum* header = n64_object_header_try_lookup(object_index);
#else
	struct object_header_datum* header = object_header_try_and_get(object_index);
#endif
	void *result = NULL;

	if (header)
	{
		if (TEST_FLAG(valid_type_flags, header->type))
		{
			result = header->datum;
		}
	}

	return result;
}

void *object_get_and_verify_type(
	long object_index,
	unsigned long valid_type_flags)
{
#ifdef HALO_N64
	/* (the header's lookup in here: object_get, unit_get and the rest -- most
	object lookups, ~640 places -- are one call that returns the datum, not a
	call to the header's lookup and a load after it at each place. Like
	before, an index that is not an object's reads through NULL.) */
	struct object_datum *result = n64_object_header_lookup(object_index)->datum;
#else
	struct object_datum *result = object_header_get(object_index)->datum;
#endif

	match_vassert(
		"c:\\halo\\SOURCE\\objects\\objects.c",
		1690,
		TEST_FLAG(valid_type_flags, result->object.type),
		csprintf(
			temporary,
			"got an object type we didn't expect (expected one of 0x%08x but got #%d).",
			valid_type_flags,
			result->object.type));

	return result;
}

void object_iterator_new(
	struct object_iterator *iterator,
	unsigned long type_flags,
	byte flags)
{
	data_verify(object_header_data);
	iterator->signature = OBJECT_ITERATOR_SIGNATURE;
	iterator->type_flags = type_flags;
	iterator->flags = flags;
	iterator->absolute_index = 0;
	iterator->index = NONE;

	return;
}

#ifdef HALO_N64
/* (objects.h) */
unsigned long n64_object_reaches[MAXIMUM_OBJECTS_PER_MAP];
unsigned long n64_objects_listed[MAXIMUM_OBJECTS_PER_MAP / 32];

#define N64_OBJECT_REACH(object_index) n64_object_reaches[(object_index) & (MAXIMUM_OBJECTS_PER_MAP - 1)]

void n64_object_reaches_forget(
	void)
{
	long absolute_index;

	for (absolute_index = 0; absolute_index<MAXIMUM_OBJECTS_PER_MAP; absolute_index++)
		N64_OBJECT_REACH(absolute_index) = N64_OBJECT_REACH_UNKNOWN;

	return;
}

/* the object's entry from its bounding sphere, which has just been written */
static void n64_object_reach_set(
	long object_index,
	struct object_datum const *object)
{
	real_point3d const *center = &object->object.bounding_sphere_center;
	real const radius = object->object.bounding_sphere_radius;
	unsigned long reach = N64_OBJECT_REACH_UNKNOWN;

	/* (so written that what is no number is out of it) */
	if (ABS(center->x) < 500.f && ABS(center->y) < 500.f && radius >= 0.f && radius < 60.f)
	{
		/* (what the cuts to whole quarters lose, here and in the box, is made
		up by the one that the box has at each side; the one here is for the
		sphere tests' own rounding) */
		reach = (unsigned long)(long)(center->x * 4.f) << 20 |
			((unsigned long)(long)(center->y * 4.f) & 0xFFF) << 8 |
			((unsigned long)(long)(radius * 4.f) + 1);
	}
	N64_OBJECT_REACH(object_index) = reach;
	n64_object_unlist(object_index);

	return;
}

/* the box between two corners, in quarters; an axis far beyond the entries'
limit, or one that is no number, takes in every entry */
static void n64_reach_box_make(
	struct n64_reach_box *box,
	real_point3d const *low,
	real_point3d const *high)
{
	short axis;

	for (axis = 0; axis<2; axis++)
	{
		if (low->n[axis] > -4000.f && high->n[axis] < 4000.f)
		{
			box->low[axis] = (long)(low->n[axis] * 4.f) - 1;
			box->size[axis] = (unsigned long)((long)(high->n[axis] * 4.f) + 1 - box->low[axis]);
		}
		else
		{
			box->low[axis] = -(1L << 20);
			box->size[axis] = 1UL << 21;
		}
	}

	return;
}

void n64_reach_box_from_sphere(
	struct n64_reach_box *box,
	real_point3d const *center,
	real radius)
{
	/* (the sphere tests square the sum of the radii: a negative one reaches too) */
	real const reach = ABS(radius);
	real_point3d low, high;
	short axis;

	for (axis = 0; axis<2; axis++)
	{
		low.n[axis] = center->n[axis] - reach;
		high.n[axis] = center->n[axis] + reach;
	}
	n64_reach_box_make(box, &low, &high);

	return;
}

/* (a ray's sphere test, fast_vector_intersects_sphere, subtracts products of the
ray's length and its distance from the sphere: for a long ray it can find a
sphere that the ray misses by a little, at most about a 500th of the ray's
length. The room is twice that, and an eighth) */
void n64_reach_box_from_vector(
	struct n64_reach_box *box,
	real_point3d const *point,
	real_vector3d const *vector)
{
	real const room = 0.125f + (ABS(vector->i) + ABS(vector->j) + ABS(vector->k)) * (1.f / 256.f);
	real_point3d low, high;
	short axis;

	for (axis = 0; axis<2; axis++)
	{
		real const from = point->n[axis];
		real const to = from + vector->n[axis];

		low.n[axis] = MIN(from, to) - room;
		high.n[axis] = MAX(from, to) + room;
	}
	n64_reach_box_make(box, &low, &high);

	return;
}

/* The objects of each type, a bit for each slot of the header table (the
lowest for the first): set when object_new gives a header its type, cleared
when the header is deleted, and made again from the headers for a new map and
when a saved game is loaded. Who looks for the bodies, or the items, passes 32
slots a word; it read each header of the map, and that is a cache miss for most
of them. */
static unsigned long n64_objects_of_type[NUMBER_OF_OBJECT_TYPES][BIT_VECTOR_SIZE_IN_LONGS(MAXIMUM_OBJECTS_PER_MAP)];

/* Two more bits for each slot, for objects_update. It looks at every object of
the map in each tick, and at most of them only to learn that there is nothing to
do: a cache miss for the header and two for the object.

n64_objects_still: scenery for which n64_object_idle says yes, and will as long as
the object is there. It has no animation (object_new) and no shield
(object_initialize_vitality, as it is made), and whoever attaches it to another
object or gives it an animation (scenery.c) clears its bit. objects_update passes over it in the three ticks of four
that are not its turn. Set when it is found so; not set for a new object.

n64_objects_marked: one of the three flags of the header that the end of
objects_update looks for is set (being created, being deleted, do not update).
Each has one place that sets it.

For a new map, and when a saved game is loaded, no object is still and all are
marked: each is then looked at once. */
static unsigned long n64_objects_still[BIT_VECTOR_SIZE_IN_LONGS(MAXIMUM_OBJECTS_PER_MAP)];
static unsigned long n64_objects_marked[BIT_VECTOR_SIZE_IN_LONGS(MAXIMUM_OBJECTS_PER_MAP)];

void n64_object_mark_header(
	long object_index)
{
	short const absolute_index = DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index);

	n64_objects_marked[absolute_index >> 5] |= 1UL << (absolute_index & 31);
	n64_objects_still[absolute_index >> 5] &= ~(1UL << (absolute_index & 31));

	return;
}

void n64_objects_of_type_make(
	void)
{
	struct object_header_datum const *header = (struct object_header_datum const *)object_header_data->data;
	short absolute_index;

	csmemset(n64_objects_of_type, 0, sizeof(n64_objects_of_type));
	csmemset(n64_objects_still, 0, sizeof(n64_objects_still));
	csmemset(n64_objects_marked, 0xFF, sizeof(n64_objects_marked));
	for (absolute_index = 0; absolute_index<object_header_data->count; absolute_index++, header++)
	{
		if (header->identifier)
			n64_objects_of_type[header->type][absolute_index >> 5] |= 1UL << (absolute_index & 31);
	}

	return;
}

/* the first object of these types from this slot on; when there is none, the
table's count, or the slot itself when it lies beyond */
static short n64_object_of_types(
	unsigned long type_flags,
	short absolute_index)
{
	long const count = object_header_data->count;
	long slot = absolute_index;

	type_flags &= FLAG(NUMBER_OF_OBJECT_TYPES) - 1;
	while (slot<count)
	{
		unsigned long const *word = &n64_objects_of_type[0][slot >> 5];
		unsigned long types;
		unsigned long slots = 0;

		for (types = type_flags; types; types >>= 1, word += NUMBEROF(n64_objects_of_type[0]))
		{
			if (types & 1)
				slots |= *word;
		}
		slots >>= slot & 31;
		if (slots)
		{
			for (; !(slots & 0xFF); slots >>= 8)
				slot += 8;
			for (; !(slots & 1); slots >>= 1)
				slot++;
			break;
		}
		slot = (slot | 31) + 1;
	}

	return (short)(slot<count ? slot : MAX(count, absolute_index));
}
#endif

void *object_iterator_next(
	struct object_iterator *iterator)
{
	short abs_index;
	struct object_header_datum *header;
	void *result = NULL;

	match_vassert(
		"c:\\halo\\SOURCE\\objects\\objects.c",
		1720,
		iterator->signature==OBJECT_ITERATOR_SIGNATURE,
		"uninitialized iterator passed to object_iterator_next()");

	data_verify(object_header_data);
	
	abs_index = iterator->absolute_index;

#ifndef HALO_N64
	// The operation to get this header is inlined in the original code?
	header = (struct object_header_datum *)((char*)object_header_data->data + sizeof(struct object_header_datum) * abs_index);
#endif

#ifdef HALO_N64
	while ((abs_index = n64_object_of_types(iterator->type_flags, abs_index))<object_header_data->count)
	{
		header = (struct object_header_datum *)object_header_data->data + abs_index;
		if ((iterator->flags&header->flags)==iterator->flags)
		{
			iterator->index = DATUM_INDEX_NEW(abs_index, header->identifier);
			result = header->datum;
			++abs_index;
			break;
		}
		++abs_index;
	}
	iterator->absolute_index = abs_index;

	return result;
#else
	while (abs_index<object_header_data->count)
	{
		long index = DATUM_INDEX_NEW(abs_index++, header->identifier);
		if (header->identifier)
		{
			if ((iterator->flags&header->flags)==iterator->flags &&
				TEST_FLAG(iterator->type_flags, header->type))
			{
				iterator->index = index;
				result = header->datum;
				break;
			}
		}
		++header;
	}
	iterator->absolute_index = abs_index;

	return result;
#endif
}

long object_get_ultimate_parent(
	long object_index)
{
	long result = NONE;
	struct object_datum *object;
	for (;object_index!=NONE; object_index = object->object.parent_object_index)
	{
		result = object_index;
		object = object_get(object_index);
	}

	return result;
}

void object_add_scenario_permutation(
	long object_index,
	struct scenario_object_permutation *permutation)
{
	return;
}

void object_set_object_index_for_name_index(
	short name_index,
	long object_index)
{
	if (VALID_INDEX(name_index, global_scenario_get()->object_names.count))
	{
		object_name_list[name_index] = object_index;
	}

	return;
}

#ifdef HALO_N64_CUSTOM_MAPS
/* (the custom cartridge: whether the last object_new to return failed for
want of room: no object slot or no memory in object_header_new, or no memory
in object_header_block_allocate -- not for a NONE definition or a type's own
creation; each call keeps its own reason and records it as it returns, so an
object made inside it, such as a unit's initial weapon, does not leave its
own; players.c, game_engine.c and units.c make room only then) */
static boolean object_new_lacked_room = FALSE;

boolean objects_last_new_lacked_room(
	void)
{
	return object_new_lacked_room;
}

/* (the custom cartridge: game_engine.c game_engine_make_room_for_spawn: the
object memory compacted at once, as garbage collection does in
objects_garbage_collection, so that its free space is one block after the
last object) */
void objects_compact_memory(
	void)
{
	memory_pool_compact(object_memory_pool);
}
#endif

#ifdef HALO_N64
/* (n64_objects_delete_items: every unit was asked about this one) */
static long n64_item_units_asked = NONE;
#endif

void objects_fix_for_deleted_object(
	long deleted_object_index)
{
#ifdef HALO_N64
	/* (only a unit and a projectile look for the deleted one: object_types.c,
	handle_deleted_object; and no object is ever given an umbrella shield. The
	others are passed by their types' bits: each deletion read every object of the
	map, and a shotgun's shot deletes 15 pellets. A projectile's target is
	always a unit -- weapons.c: player_aim_projectile, actor_aim_projectile --
	so the pellets in flight are read only when a unit goes) */
	extern void unit_handle_deleted_object(long unit_index, long deleted_object_index);
	struct object_header_datum const *header = (struct object_header_datum const *)object_header_data->data;
	unsigned long const type_flags = TEST_FLAG(_object_mask_unit, object_get(deleted_object_index)->object.type) ?
		_object_mask_unit | _object_mask_projectile :
		_object_mask_unit;
	short absolute_index;

	if (deleted_object_index == n64_item_units_asked)
		return;
	for (absolute_index = n64_object_of_types(type_flags, 0);
		absolute_index < object_header_data->count;
		absolute_index = n64_object_of_types(type_flags, absolute_index + 1))
	{
		long const object_index = DATUM_INDEX_NEW(absolute_index, header[absolute_index].identifier);

		if (header[absolute_index].type == _object_type_projectile)
			object_type_handle_deleted_object(object_index, deleted_object_index);
		else
			unit_handle_deleted_object(object_index, deleted_object_index);
	}
#else
	struct object_datum *object;

	struct object_iterator iterator;
	object_iterator_new(&iterator, _object_mask_all, 0);

	for (object = (struct object_datum *)object_iterator_next(&iterator);
		object;
		object = (struct object_datum *)object_iterator_next(&iterator))
	{
		if (object->object.umbrella_shield_object_index==deleted_object_index)
		{
			object->object.umbrella_shield_object_index = NONE;
		}
		object_type_handle_deleted_object(iterator.index, deleted_object_index);
	}
#endif

	return;
}

void object_set_garbage(
	long object_index,
	boolean garbage)
{
#ifndef HALO_N64
	/* (this walk and the one at the end only check, and the checks are out) */
	struct object_datum *garbage_object;
#endif
	struct object_datum* object = object_get(object_index);
	
#ifndef HALO_N64
	long garbage_object_index;
	for (garbage_object_index = object_globals->first_garbage_object_index;
		garbage_object_index!=NONE;
		garbage_object_index = garbage_object->object.next_garbage_object_index)
	{
		garbage_object = object_get(garbage_object_index);
		match_assert(
			"c:\\halo\\SOURCE\\objects\\objects.c",
			1952,
			TEST_FLAG(garbage_object->object.flags, _object_garbage_bit));
	}
#endif

	if (garbage)
	{
		if (!TEST_FLAG(object->object.flags, _object_garbage_bit))
		{
			if (!TEST_FLAG(object->object.flags, _object_cannot_be_garbage_bit))
			{
				object->object.next_garbage_object_index = object_globals->first_garbage_object_index;
				object_globals->first_garbage_object_index = object_index;
				SET_FLAG(object->object.flags, _object_garbage_bit, TRUE);
			}
		}
	}
	else
	{
		if (TEST_FLAG(object->object.flags, _object_garbage_bit))
		{
			long *garbage_object_index;
			for (garbage_object_index = &object_globals->first_garbage_object_index;
				*garbage_object_index!=object_index;
				garbage_object_index = &object_get(*garbage_object_index)->object.next_garbage_object_index)
			{
			}

			*garbage_object_index = object->object.next_garbage_object_index;
			object->object.next_garbage_object_index = NONE;
			SET_FLAG(object->object.flags, _object_garbage_bit, FALSE);
		}
	}

#ifndef HALO_N64
	for (garbage_object_index = object_globals->first_garbage_object_index;
		garbage_object_index!=NONE;
		garbage_object_index = garbage_object->object.next_garbage_object_index)
	{
		garbage_object = object_get(garbage_object_index);
		match_assert(
			"c:\\halo\\SOURCE\\objects\\objects.c",
			2006,
			TEST_FLAG(garbage_object->object.flags, _object_garbage_bit));
	}
#endif

	return;
}

void garbage_collect_now(
	void)
{
	object_globals->force_garbage_collection = TRUE;

	return;
}

void objects_information_get(
	struct objects_information *information)
{
	short i;
	struct object_header_datum *header;

	memset(information, 0, sizeof(*information));
	
	header = (struct object_header_datum *)object_header_data->data;
	for (i = 0; i<object_header_data->count; header++)
	{
		if (header->identifier)
		{
			information->object_count++;
			if (TEST_FLAG(header->flags, _object_header_active_bit))
			{
				information->active_object_count++;
			}
		}

		i++;
	}
	
	information->used_memory = 1.f - (real)(memory_pool_get_contiguous_free_size(object_memory_pool)+OBJECT_MEMORY_LEFT_OUT) / (real)OBJECT_MEMORY_POOL_SIZE;
	
	return;
}

void object_pvs_set_object(
	long object_index)
{
	if (object_index == NONE)
	{
		object_globals->pvs_activation_type = _pvs_activation_normal;
	}
	else
	{
		object_globals->pvs_activation_type = _pvs_activation_object;
		object_globals->pvs_activation.object_index = object_index;
	}

	return;
}

void object_pvs_set_camera_point(
	short camera_point_index)
{
	if (camera_point_index == NONE)
	{
		object_globals->pvs_activation_type = _pvs_activation_normal;
	}
	else
	{
		struct location location;
		struct scenario_cutscene_camera_point *point = (struct scenario_cutscene_camera_point *)TAG_BLOCK_GET_ELEMENT(
			&global_scenario_get()->cutscene_camera_points,
			camera_point_index,
			struct scenario_cutscene_camera_point);

		scenario_location_from_point(&location, &point->position);
		if (location.cluster_index==NONE)
		{
			error(
				_error_silent,
				"object_pvs_set_camera_point: camera point %s is outside the map",
				point->name);
			object_globals->pvs_activation_type = FALSE;
		}
		else
		{
			object_globals->pvs_activation_type = _pvs_activation_cluster;
			object_globals->pvs_activation.cluster_index = location.cluster_index;
		}
	}

	return;
}

void object_pvs_clear(void)
{
	object_globals->pvs_activation_type = _pvs_activation_normal;

	return;
}

short objects_get_activating_cluster_index(
	void)
{
	struct object_header_datum *header;
	short result = NONE;

	switch (object_globals->pvs_activation_type)
	{
	case _pvs_activation_cluster:
		result = object_globals->pvs_activation.cluster_index;
		break;
	case _pvs_activation_object:
	{
		long index = object_globals->pvs_activation.object_index;

		header = object_header_try_and_get(index);
		if (header && FLAG(header->type) && header->datum)
		{
			struct object_datum *parent_object = object_get(object_get_ultimate_parent(object_globals->pvs_activation.object_index));

			if (TEST_FLAG(parent_object->object.flags, _object_connected_to_map_bit))
			{
				if (parent_object->object.location.cluster_index!=NONE)
				{
					match_assert(
						"c:\\halo\\SOURCE\\objects\\objects.c",
						2279,
						parent_object->object.location.cluster_index>=0 &&
						parent_object->object.location.cluster_index<global_structure_bsp_get()->clusters.count);
					result = parent_object->object.location.cluster_index;
				}
			}
		}
		else
		{
			object_globals->pvs_activation_type = _pvs_activation_normal;
		}
		break;
	}
	default:
		break;
	}

	return result;
}

void object_definition_predict(
	long definition_index)
{
	if (definition_index!=NONE)
	{
		struct object_definition *object_definition = object_definition_get(definition_index);
		predicted_resources_precache(&object_definition->object.predicted_resources);
	}

	return;
}

void object_predict(
	long object_index)
{
	while (object_index!=NONE)
	{
		struct object_datum *object = object_get(object_index);

		object_definition_predict(object->definition_index);
		object_predict(object->object.first_child_object_index);
		
		object_index = object->object.next_object_index;
	}

	return;
}

void object_beautify(
	long object_index,
	boolean beautiful)
{
	if (object_index!=NONE)
	{
		SET_FLAG(object_get(object_index)->object.flags, _object_movie_star_bit, beautiful);
	}

	return;
}

void *object_header_block_get(
	long object_index,
	struct object_header_block_reference *reference)
{
#ifdef HALO_N64
	/* (with the asserts out, the header's lookup and the datum's were one,
	called from a frame of its own: now inline, in a function with none) */
	return (byte *)n64_object_header_lookup(object_index)->datum + reference->offset;
#else
	struct object_header_datum *object_header = object_header_get(object_index);
	struct object_datum *object = object_get(object_index);

	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 2443, reference->offset>0);
	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 2444, reference->offset+reference->size<=object_header->data_size);

	return (byte *)object + reference->offset;
#endif
}

static long object_header_new(
	struct data_array *data, 
	long index,
	short size)
{
	index = (index==NONE ? datum_new(data) : datum_new_at_index(data, index));
	
	if (index!=NONE)
	{
		struct object_header_datum *header = (struct object_header_datum *)datum_get(data, index);
		if (memory_pool_block_allocate(object_memory_pool, (void**)&header->datum, size))
		{
			header->data_size = size;
			memset(header->datum, 0, size);
		}
		else
		{
			datum_delete(data, index);
			index = NONE;
		}
	}

	return index;
}

static void object_header_delete(
	struct data_array *data,
	long object_index)
{
	struct object_header_datum *object_header = (struct object_header_datum *)datum_get(data, object_index);

	if (object_header->datum)
	{
		memory_pool_block_free(object_memory_pool, (void**)&object_header->datum);
	}

#ifdef HALO_N64
	n64_objects_of_type[object_header->type][DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) >> 5] &=
		~(1UL << (DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) & 31));
	n64_object_unlist(object_index);
#endif
	datum_delete(data, object_index);
	object_header->datum = NULL;
	object_header->flags = 0;

	return;
}

boolean object_header_block_allocate(
	long object_index,
	short block_reference_offset,
	short size)
{
	boolean result;
	struct object_header_datum *object_header = object_header_get(object_index);

	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 2459, size>=0);
	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 2460, object_header->data_size+size<=SHORT_MAX);

	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 2462, block_reference_offset>=0);
	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 2463, block_reference_offset+sizeof(struct object_header_block_reference)<=object_header->data_size);

	if (memory_pool_block_reallocate(
		object_memory_pool,
		(void **)&object_header->datum,
		size + object_header->data_size))
	{
		struct object_header_block_reference *block;
		short original_size = object_header->data_size;

		object_header->data_size+= size;
		block = (struct object_header_block_reference *)((byte *)object_get(object_index) + block_reference_offset);
		
		block->offset = original_size;
		block->size = size;

		memset(((byte *)object_header->datum) + block->offset, 0, size);
		result = TRUE;
	}
	else
	{
		result = FALSE;
	}

	return result;
}

void object_scripting_set_collideable(
	long object_index,
	boolean collideable)
{
	if (object_index!=NONE)
	{
		struct object_datum *object = object_get(object_index);
		SET_FLAG(object->object.flags, _object_no_collisions_bit, !collideable);
	}

	return;
}

void object_marker_begin(
	void)
{
	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 3503, !object_globals->object_marker_initialized);

	++global_object_marker;
	object_globals->object_marker_initialized = TRUE;

	return;
}

void object_marker_end(
	void)
{
	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 3514, object_globals->object_marker_initialized);

	object_globals->object_marker_initialized = FALSE;

	return;
}

boolean object_unmarked_function(
	long object_index)
{
#ifdef HALO_N64
	/* (the lookup inline: no frame, no call -- once for each object of
	each cluster a collision query walks, here and below) */
	struct object_datum *object = n64_object_header_lookup(object_index)->datum;
#else
	struct object_datum *object = object_get(object_index);
#endif
	boolean result;

	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 3526, object_globals->object_marker_initialized);

	result = object->object.magic_number!=global_object_marker;
	
	return result;
}

boolean object_mark_function(
	long object_index)
{
	boolean result;
#ifdef HALO_N64
	struct object_datum *object = n64_object_header_lookup(object_index)->datum;
#else
	struct object_datum *object = object_get(object_index);
#endif

	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 3543, object_globals->object_marker_initialized);

	if (object->object.magic_number!=global_object_marker)
	{
		object->object.magic_number = global_object_marker;
		result = TRUE;
	}
	else
	{
		result = FALSE;
	}

	return result;
}

#ifdef HALO_N64_CUSTOM_MAPS
/* (the custom cartridge: a map's sound scenery is only a place that a looping
sound comes from, and its attachments ask for the sound once, when it is
made. They get none if the cartridge does not have the sound -- sounds.py
leaves out machinery, and loops made only of single sounds, as waves and
birds -- or if the 32 looping sounds that the N64 keeps are taken by then.
Such a piece is silent for the whole game, in object memory that the map's
weapons and the players' bodies need: 94 of the 114 on Area 53. So those go
when the map's objects have been placed. One with a name stays, as a script
may ask for it, and one that can be seen or touched) */
static void delete_silent_sound_scenery(
	void)
{
	struct object_iterator iterator;

	object_iterator_new(&iterator, _object_mask_sound_scenery, 0);
	while (object_iterator_next(&iterator))
	{
		struct object_datum *object = object_get(iterator.index);
		struct object_definition const *definition = object_definition_get(object->definition_index);
		short index;

		for (index = 0; index < definition->object.attachments.count && object->object.attachment_indices[index] == NONE; index++)
			;
		if (index == definition->object.attachments.count && object->object.name_index == NONE &&
			definition->object.model.index == NONE && definition->object.collision_model.index == NONE)
		{
			object_delete_immediately(iterator.index);
		}
	}
	objects_compact_memory();
}

#endif
void objects_place(
	void)
{
	object_globals->initial_placement = TRUE;
	object_types_place_all(global_scenario_get());
	object_globals->initial_placement = FALSE;
#ifdef HALO_N64_CUSTOM_MAPS
	delete_silent_sound_scenery();
#endif

	return;
}

long find_objects_from_point_vector(
	real_point3d const *position,
	real_vector3d const *direction, 
	boolean (*add_object_function)(long, void *),
	void *custom_data,
	long maximum_object_count,
	long *object_indices)
{
	long state = 0;

	if (scenario_leaf_index_from_point(position)!=NONE)
	{
		short cluster_index = TAG_BLOCK_GET_ELEMENT(
			&global_structure_bsp_get()->leaves,
			scenario_leaf_index_from_point(position) & LONG_MAX,
			struct structure_leaf)->cluster_index;

		if (cluster_index!=NONE)
		{
			unsigned long *cluster_pvs;
			short i;
			short bit_vector_size;

			object_marker_begin();

			cluster_pvs = structure_bsp_get_cluster_pvs(global_structure_bsp_get(), cluster_index);
			bit_vector_size = BIT_VECTOR_SIZE_IN_LONGS(global_structure_bsp_get()->clusters.count);

			for (i = 0; i<bit_vector_size; ++i)
			{
				if (cluster_pvs[i])
				{
					short offset = (short)(i << 5);
					short size = MIN(offset + LONG_BITS, global_structure_bsp_get()->clusters.count);
					short j;

					for (j = offset; j<size; ++j)
					{
						if (BIT_VECTOR_TEST_FLAG(cluster_pvs, j))
						{
							long reference;
							long k;
							for (k = cluster_get_first_collideable_object(&reference, j);
								k!=NONE;
								k = cluster_get_next_collideable_object(&reference))
							{
								if (object_mark_function(k))
								{
									state = recursive_object_adder(
										k,
										add_object_function,
										custom_data,
										state,
										maximum_object_count,
										object_indices);
								}
							}
						}
					}
				}
			}

			object_marker_end();
		}
	}

	return state;
}

void objects_dump_memory(
	void)
{
	struct dump_datum dumps[MAXIMUM_DUMPS];
	struct dump_datum dumps_by_type[NUMBER_OF_OBJECT_TYPES];
	struct object_iterator iterator;

	struct object_datum *object;
	struct object_header_datum *header;
	FILE *file;
	short object_type;
	short object_num;

	short dump_count = 0;
	short overflowed_count = 0;

	memset(dumps, 0, sizeof(dumps));
	memset(dumps_by_type, 0, sizeof(dumps_by_type));
	
	for (object_type = 0; object_type<NUMBER_OF_OBJECT_TYPES; ++object_type)
	{
		dumps_by_type[object_type].object_type = object_type;
		dumps_by_type[object_type].definition_index = NONE;
	}
	
	object_iterator_new(&iterator, _object_mask_all, 0);
	
	while (object = (struct object_datum *)object_iterator_next(&iterator))
	{
		short index = NONE;
		
		for (object_num = 0; object_num<dump_count; ++object_num)
		{
			if (dumps[object_num].definition_index==object->definition_index)
			{
				index = object_num;
				break;
			}
		}

		if (index==NONE)
		{
			if (dump_count<(short)NUMBEROF(dumps))
			{
				index = dump_count++;
				dumps[index].object_type = NONE;
				dumps[index].definition_index = object->definition_index;
			}
			else
			{
				++overflowed_count;
			}
		}

		header = object_header_get(iterator.index);

		if (index!=NONE)
		{
			object_add_to_dump(iterator.index, &dumps[index]);
		}

		match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 4905, (header->type >= 0) && (header->type < NUMBER_OF_OBJECT_TYPES));
		object_add_to_dump(iterator.index, &dumps_by_type[header->type]);
	}

	qsort(
		dumps,
		dump_count,
		sizeof(struct dump_datum),
		(int(__cdecl *)(const void *, const void *))sort_dumps);
	qsort(
		dumps_by_type,
		NUMBEROF(dumps_by_type),
		sizeof(struct dump_datum),
		(int(__cdecl *)(const void *, const void *))sort_dumps);

	file = fopen("d:\\object_memory.txt", "a+b");
	if (file)
	{
		{
			struct objects_information information;

			objects_information_get(&information);

			fprintf(
				file,
				"#%d objects (#%d active) using %3.2f%% of available memory\n\n",
				information.object_count,
				information.active_object_count,
				100.f * information.used_memory);
		}
		
		fprintf(file, "OBJECTS BY TYPE\n");
		fprintf(file, "number (active) [garbage/   dead/outside/at-rest] maxsize totsize\n");
		for (object_type = 0; object_type<NUMBER_OF_OBJECT_TYPES; object_type++)
		{
			object_dump_write(file, &dumps_by_type[object_type]);
		}

		fprintf(file, "\n");
		fprintf(file, "OBJECTS BY DEFINITION\n");
		fprintf(file, "number (active) [garbage/   dead/outside/at-rest] maxsize totsize\n");
		for (object_num = 0; object_num<dump_count; object_num++)
		{
			object_dump_write(file, &dumps[object_num]);
		}

		fprintf(file, "\n");

		if (overflowed_count>0)
		{
			fprintf(
				file,
				"WARNING: overflowed MAXIMUM_DUMPS (%d), this dump does not include %d objects that would not fit!\n",
				MAXIMUM_DUMPS,
				overflowed_count);
		}

		fprintf(file, "\n");
		fclose(file);
	}

	return;
}

void objects_initialize(
	void)
{
	damage_initialize();
	widgets_initialize();
	object_types_initialize();
	lights_initialize();

	if (!game_in_editor())
	{
		object_header_data = game_state_data_new("object", MAXIMUM_OBJECTS_PER_MAP, sizeof(struct object_header_datum));
#ifndef HALO_PORT_OBJECT_MEMORY_BY_MAP
		object_memory_pool = game_state_memory_pool_new("objects", OBJECT_MEMORY_POOL_SIZE);
#endif
	}
	else
	{
#ifdef HALO_LINUX
		/* five times the native builds' object limit would not fit a data
		array's short count */
		object_header_data = data_new("object", SHORT_MAX, sizeof(struct object_header_datum));
#else
		object_header_data = data_new("object", MAXIMUM_OBJECTS_PER_MAP*5, sizeof(struct object_header_datum));
#endif
		object_memory_pool = memory_pool_new("objects", OBJECT_MEMORY_POOL_SIZE*5);
	}
#ifndef HALO_PORT_OBJECT_MEMORY_BY_MAP
	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 216, object_header_data && object_memory_pool);
#endif

	object_globals = (struct object_globals *)game_state_malloc("object globals", NULL, sizeof(*object_globals));
	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 219, object_globals);

	object_name_list_allocate();
	cluster_partition_new(&collideable_object_cluster_partition, "collideable object");
	cluster_partition_new(&noncollideable_object_cluster_partition, "noncollideable object");

	return;
}

#ifdef HALO_N64
static void n64_clustered_projectiles_forget(
	void);
#endif

#ifdef HALO_PORT_OBJECT_MEMORY_BY_MAP
/* The objects' memory is a block of the heap, taken at a map's start, before
the level's and the models', and given back as the map is unloaded (game.c):
what a small match does not need goes to the HUD and the models (n64_game.c
has the rule). A map that starts again keeps its block. If there is no room
for the larger, the smaller is taken. */
static void n64_object_memory_new(
	void)
{
	extern long n64_game_object_memory_size(long most, long least);
	extern void n64_fatal(char const *text);

	if (!object_memory_pool)
	{
		long const least = OBJECT_MEMORY_POOL_SIZE - OBJECT_MEMORY_RESERVE;
		long size = n64_game_object_memory_size(OBJECT_MEMORY_POOL_SIZE, least);

		object_memory_pool = memory_pool_new("objects", size);
		if (!object_memory_pool && size > least)
		{
			size = least;
			object_memory_pool = memory_pool_new("objects", size);
			error(_error_silent, "n64: no room for the larger object memory: %ld KB", size / 1024);
		}
		if (!object_memory_pool)
			n64_fatal("no memory for the objects");
		n64_object_memory_left_out = OBJECT_MEMORY_POOL_SIZE - size;
	}

	return;
}

void objects_free_memory(
	void)
{
	if (object_memory_pool)
	{
		memory_pool_delete(object_memory_pool);
		object_memory_pool = NULL;
	}

	return;
}
#endif

#ifdef HALO_N64
/* the objects at rest (n64_object_rests), by their index: a mix of the words of
each (bits 9 to 63), and whether its next update would change nothing (bit 8).
One whose words change on every turn is asked ever more seldom: how many of its
turns are still not asked (bits 0 to 3), and how many there were (bits 4 to 7).
Not 15: every 16th turn would fall on the same tick of four, and a body whose pose
is made on another one would never be found at rest */
enum
{
	N64_RESTING_OBJECTS = 512,
	N64_RESTING_WAIT = 15,
	N64_RESTING_WAIT_MAXIMUM = 14,
	N64_RESTING_PROVEN = 256,
};

#define N64_RESTING_MIX (~511ULL)

static unsigned long long n64_resting_objects[N64_RESTING_OBJECTS];

void n64_resting_objects_forget(
	void)
{
	memset(n64_resting_objects, 0, sizeof(n64_resting_objects));
}

#endif

void objects_initialize_for_new_map(
	void)
{
#ifdef HALO_PORT_OBJECT_MEMORY_BY_MAP
	n64_object_memory_new();
#endif
#ifdef HALO_N64
	{
		/* (a picture counts its views as it is drawn, and a match runs a few
		ticks before its first one. With the last match's count of three or
		four, those ticks made each biped's pose every other tick,
		n64_far_ai_biped; a program's first match made it every tick) */
		extern int n64_view_total;
		extern void n64_objects_seen_reset(void);

		n64_view_total = 0;
		n64_objects_seen_reset();
	}
#endif
	damage_initialize_for_new_map();
	widgets_initialize_for_new_map();
	object_types_initialize_for_new_map();
	lights_initialize_for_new_map();
	
	data_make_valid(object_header_data);
#ifdef HALO_N64
	n64_objects_of_type_make();
#endif
	object_name_list_clear();

	cluster_partition_make_valid(&collideable_object_cluster_partition);
	cluster_partition_make_valid(&noncollideable_object_cluster_partition);
#ifdef HALO_N64
	n64_still_objects_forget();
	n64_object_reaches_forget();
	n64_render_forget_objects();
	n64_resting_objects_forget();
#endif
	memset(object_globals->last_active_cluster_bits, 0, sizeof(object_globals->last_active_cluster_bits));
	memset(object_globals->active_cluster_bits, 0, sizeof(object_globals->active_cluster_bits));
	object_globals->pvs_activation_type = 0;
	object_globals->object_marker_initialized = FALSE;
	global_object_marker = 0;
	object_globals->first_garbage_object_index = NONE;
	object_globals->active_garbage_object_count = 0;
	object_globals->last_garbage_warn_time = 0;
#ifdef HALO_N64
	n64_projectile_links_forget();
	n64_change_colors_forget();
#endif

	return;
}

void objects_dispose_from_old_map(
	void)
{
	damage_dispose_from_old_map();
	widgets_dispose_from_old_map();
	object_types_dispose_from_old_map();
	lights_dispose_from_old_map();
#ifdef HALO_N64
	n64_object_poses_forget();
	n64_object_poses_wait = FALSE;
#endif

	if (object_header_data->valid)
	{
		long i;
		for (i = data_next_index(object_header_data, NONE);
			i!=NONE;
			i = data_next_index(object_header_data, i))
		{
			struct data_array *data = object_header_data;
			struct object_header_datum *header = object_header_get(i);
			
			if (header->datum)
			{
				memory_pool_block_free(object_memory_pool, (void**)&header->datum);
			}

			datum_delete(data, i);
#ifdef HALO_N64
			n64_object_unlist(i);
#endif
			header->datum = NULL;
			header->flags = 0;
		}
		data_make_invalid(object_header_data);
	}

	cluster_partition_make_invalid(&collideable_object_cluster_partition);
	cluster_partition_make_invalid(&noncollideable_object_cluster_partition);

	return;
}

void objects_dispose(
	void)
{
	widgets_dispose();
	object_types_dispose();
	lights_dispose();

	if (!game_in_editor())
	{
		if (object_header_data)
		{
			object_header_data = 0;
		}
	}
	else
	{
		data_dispose(object_header_data);
	}

	if (object_memory_pool)
	{
		object_memory_pool = NULL;
	}

	object_name_list_free();
	cluster_partition_delete(&collideable_object_cluster_partition);
	cluster_partition_delete(&noncollideable_object_cluster_partition);

	return;
}

void object_activate(
	long object_index)
{
	struct object_header_datum *header = object_header_get(object_index);
	struct object_datum *object = object_get(object_index);

	if (!TEST_FLAG(header->flags, _object_header_active_bit) &&
		!TEST_FLAG(object->object.flags, _object_cannot_be_activated_bit) &&
		object->object.parent_object_index==NONE)
	{
		SET_FLAG(header->flags, _object_header_active_bit, TRUE);
	}

	return;
}

void object_deactivate(
	long object_index)
{
	struct object_header_datum *header = object_header_get(object_index);
	struct object_datum *object = object_get(object_index);

	if (TEST_FLAG(header->flags, _object_header_active_bit))
	{
		SET_FLAG(header->flags, _object_header_active_bit, FALSE);
	}

	return;
}

void object_reset(
	long object_index)
{
	struct object_datum *object = object_get(object_index);
	object->object.translational_velocity = *global_zero_vector3d;
	object->object.angular_velocity = *global_zero_vector3d;
	SET_FLAG(object->object.flags, _object_at_rest_bit, FALSE);
	object_type_reset(object_index);

	return;
}

void object_placement_data_new(
	struct object_placement_data *data,
	long definition_index,
	long owner_object_index)
{
	long i;
	struct object_header_datum *header;

	memset(data, 0, sizeof(*data));

	data->definition_index = definition_index;
	data->flags = 0;
	data->forward = *global_forward3d;
	data->up = *global_up3d;
	data->variant_number = 0;

	header = object_header_try_and_get(owner_object_index);
	if (header && FLAG(header->type) && header->datum)
	{
		struct object_datum *object = header->datum;

		data->owner_object_index = owner_object_index;
		data->owner_player_index = object->object.owner_player_index;
		data->owner_team_index = object->object.owner_team_index;
	}
	else
	{
		data->owner_object_index = NONE;
		data->owner_player_index = NONE;
		data->owner_team_index = NONE;
	}

	i = 0;
	do
	{
		data->change_colors[i] = *global_real_rgb_white;
		i++;
	}
	while (i<NUMBEROF(data->change_colors));

	return;
}

#ifdef HALO_N64
/* A projectile with neither a model nor a collision model (bullets,
pellets, plasma bolts) is in no cluster partition: nothing drawn, nothing
to collide with, and its acceleration by area damage is 0 -- but each tick
of its flight unlinked it from its cluster's list (a walk of that list) and
found its clusters again (a portal walk). Its location, activation and
flight are as they were. (By the header in hand: object_get_type looked
the object up again for its type.) */
static boolean n64_object_unpartitioned(
	struct object_header_datum const *header)
{
	struct object_definition *definition;

	if (header->type != _object_type_projectile)
		return FALSE;
	definition = object_definition_get(header->datum->definition_index);
	return definition->object.model.index == NONE && definition->object.collision_model.index == NONE;
}
#endif

#ifdef HALO_N64
unsigned long n64_object_map_connections;

/* object_translate to the object's own position, which a platform machine does
every tick (it may have turned or changed size): its bounding sphere, up to
the whole map wide, was taken from the clusters and put back into the same
ones. While the sphere is bit for bit the one of the object's last connection
here, and that connection still stands (object_disconnect_from_map drops the
entry; a structure BSP switch makes new references), its clusters are the
same. */
enum
{
	NUMBER_OF_N64_STILL_OBJECTS = 16,
};

static struct
{
	long object_index;
	long first_cluster_reference_index;
	real_point3d center;
	real radius;
} n64_still_objects[NUMBER_OF_N64_STILL_OBJECTS];

void n64_still_objects_forget(
	void)
{
	csmemset(n64_still_objects, NONE, sizeof(n64_still_objects));

	return;
}

void n64_object_translate_in_place(
	long object_index)
{
	struct object_header_datum *header = object_header_get(object_index);
	struct object_datum *object = header->datum;
	long still_index = DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) & (NUMBER_OF_N64_STILL_OBJECTS - 1);
	struct cluster_partition *partition = TEST_FLAG(object->object.flags, _object_has_collision_model_bit) ?
		&collideable_object_cluster_partition :
		&noncollideable_object_cluster_partition;

	if (n64_still_objects[still_index].object_index == object_index &&
		n64_still_objects[still_index].first_cluster_reference_index == object->object.first_cluster_reference_index &&
		object->object.parent_object_index == NONE &&
		TEST_FLAG(object->object.flags, _object_connected_to_map_bit) &&
		!csmemcmp(&n64_still_objects[still_index].center, &object->object.bounding_sphere_center, sizeof(real_point3d)) &&
		!csmemcmp(&n64_still_objects[still_index].radius, &object->object.bounding_sphere_radius, sizeof(real)))
	{
		if (partition == &noncollideable_object_cluster_partition)
			n64_projectile_links_make();
		n64_cluster_partition_refresh(partition, object_index, object->object.first_cluster_reference_index);
		/* (as object_disconnect_from_map and object_reconnect_to_map) */
		if (TEST_FLAG(header->flags, _object_header_automatically_deactivate_bit))
		{
			object_deactivate(object_index);
			if (header->cluster_index != NONE && BIT_VECTOR_TEST_FLAG(players_get_combined_pvs(), header->cluster_index))
				object_activate(object_index);
			else if (TEST_FLAG(object->object.flags, _object_deleted_when_deactivated_bit))
				object_delete(object_index);
		}

		return;
	}

	object_translate(object_index, &object->object.position, NULL);
	/* (a full pool leaves clusters out: not kept) */
	if (object->object.parent_object_index == NONE &&
		object->object.first_cluster_reference_index != NONE &&
		partition->cluster_reference_data->actual_count < partition->cluster_reference_data->maximum_count &&
		partition->data_reference_data->actual_count < partition->data_reference_data->maximum_count)
	{
		n64_still_objects[still_index].object_index = object_index;
		n64_still_objects[still_index].first_cluster_reference_index = object->object.first_cluster_reference_index;
		n64_still_objects[still_index].center = object->object.bounding_sphere_center;
		n64_still_objects[still_index].radius = object->object.bounding_sphere_radius;
	}

	return;
}

/* The links of a projectile that has a model, in the clusters' lists of
noncollideable objects: they follow it on every tick of its flight, and few
read them (an explosion near it, a view that does not see its own cluster). So
a move notes only where the projectile was linked, and its links are made when
they are read. The last note of each stays until n64_projectile_links_make makes
the links of all, in the order of the notes: each list is as it would be. */
static struct n64_projectile_link
{
	long object_index; /* NONE: no note */
	short cluster_index;
	unsigned char note;
	boolean made; /* its links are where the note says, their order not */
	real_point3d center;
	real radius;
} n64_projectile_links[64];
static unsigned char n64_projectile_link_notes[250];
static short n64_projectile_link_note_count;
static short n64_projectile_links_waiting; /* the objects that have a note */

/* the note of an object (wanted: the object), or a free place for it (NONE):
one of four places. NULL: there is none */
static struct n64_projectile_link *n64_projectile_link_find(
	long object_index,
	long wanted)
{
	long place = DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index);
	short tries;

	for (tries = 0; tries < 4; tries++, place += 21)
	{
		struct n64_projectile_link *link = &n64_projectile_links[place % NUMBEROF(n64_projectile_links)];

		if (link->object_index == wanted)
			return link;
	}

	return NULL;
}

static void n64_projectile_link_make(struct n64_projectile_link const *link);

void n64_projectile_links_forget(
	void)
{
	csmemset(n64_projectile_links, NONE, sizeof(n64_projectile_links));
	n64_projectile_link_note_count = 0;
	n64_projectile_links_waiting = 0;
	/* (a loaded game may be in another structure BSP) */
	n64_clustered_projectiles_forget();

	return;
}

static void n64_projectile_links_make_in_sphere(real_point3d const *center, real radius);

static void n64_projectile_link_later(
	long object_index,
	struct object_datum const *object)
{
	struct n64_projectile_link *link = n64_projectile_link_find(object_index, object_index);

	struct data_array const *references = noncollideable_object_cluster_partition.cluster_reference_data;

	if (!link)
		link = n64_projectile_link_find(object_index, NONE);
	if (!link || n64_projectile_link_note_count == NUMBEROF(n64_projectile_link_notes))
	{
		n64_projectile_links_make();
		link = n64_projectile_link_find(object_index, NONE);
	}
	if (link->object_index == NONE)
		n64_projectile_links_waiting++;
	link->object_index = object_index;
	link->cluster_index = object->object.location.cluster_index;
	link->center = object->object.bounding_sphere_center;
	link->radius = object->object.bounding_sphere_radius;
	link->note = (unsigned char)n64_projectile_link_note_count;
	link->made = FALSE;
	n64_projectile_link_notes[n64_projectile_link_note_count++] = (unsigned char)(link - n64_projectile_links);
	/* (a full pool leaves clusters out, and which ones depends on when the
	links are made. So links wait only while the pool has room for all of them,
	even if each touched every cluster) */
	if (references->actual_count + n64_projectile_links_waiting * global_structure_bsp_get()->clusters.count > references->maximum_count)
		n64_projectile_links_make();

	return;
}
#endif

void object_disconnect_from_map(
	long object_index)
{
	struct object_header_datum *header = object_header_get(object_index);
	struct object_datum *object = header->datum;

	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 957, DATUM_INDEX_TO_IDENTIFIER(object_index));
	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 958, TEST_FLAG(object->object.flags, _object_connected_to_map_bit));
#ifdef HALO_N64
	n64_object_map_connections++;
	if (n64_still_objects[DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) & (NUMBER_OF_N64_STILL_OBJECTS - 1)].object_index == object_index)
		n64_still_objects[DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) & (NUMBER_OF_N64_STILL_OBJECTS - 1)].object_index = NONE;
#endif

	if (object->object.parent_object_index!=NONE)
	{
		object_remove_from_list(&object_get(object->object.parent_object_index)->object.first_child_object_index, object_index);
	}
	else
	{
#ifdef HALO_N64
		/* (object_get(object_index) is object: not looked up again) */
		if (header->type == _object_type_projectile)
		{
			struct n64_projectile_link *link = n64_projectile_link_find(object_index, object_index);

			if (link)
			{
				link->object_index = NONE;
				n64_projectile_links_waiting--;
			}
		}
		if (!n64_object_unpartitioned(header))
		cluster_partition_disconnect(
			(TEST_FLAG(object->object.flags, _object_has_collision_model_bit) ?
				&collideable_object_cluster_partition :
				&noncollideable_object_cluster_partition
			),
			object_index,
			&object->object.first_cluster_reference_index);
#else
		cluster_partition_disconnect(
			(TEST_FLAG(object_get(object_index)->object.flags, _object_has_collision_model_bit) ?
				&collideable_object_cluster_partition :
				&noncollideable_object_cluster_partition
			),
			object_index,
			&object->object.first_cluster_reference_index);
#endif

		if (TEST_FLAG(header->flags, _object_header_automatically_deactivate_bit))
		{
			object_deactivate(object_index);
		}
	}

	SET_FLAG(object->object.flags, _object_connected_to_map_bit, FALSE);
	SET_FLAG(header->flags, _object_header_connected_to_map_bit, FALSE);

	return;
}

short object_get_first_cluster(
	struct object_cluster_iterator *iterator,
	long object_index)
{
	long ultimate_parent_index = object_get_ultimate_parent(object_index);
	
	iterator->cluster_partition = TEST_FLAG(object_get(ultimate_parent_index)->object.flags, _object_has_collision_model_bit) ?
		&collideable_object_cluster_partition :
		&noncollideable_object_cluster_partition;
#ifdef HALO_N64
	{
		struct n64_projectile_link *link = n64_projectile_link_find(ultimate_parent_index, ultimate_parent_index);

		if (link && !link->made)
		{
			n64_projectile_link_make(link);
			link->made = TRUE;
		}
	}
#endif

	return cluster_partition_get_first_cluster(
		iterator->cluster_partition,
		&iterator->reference_index,
		object_get(ultimate_parent_index)->object.first_cluster_reference_index);
}

#ifdef HALO_N64
/* A device's parts (a door's leaf, a lamp's mirror, a beam emitter's pulse) are
where its position and its power put them, by the animations that
device_preprocess_node_orientations applies, while the device itself stays
where it is. A tick that moves the parts alone leaves their pose for later
(n64_object_unmoved): it is made when a view shows the device
(n64_object_pose_wanted) or when anything asks for its nodes, the functions
below. Nothing reads the nodes in another way, so everything finds the pose
that the tick would have made, and a lamp that nobody sees costs none. */
enum
{
	/* (in a device's flags: devices.c has the low ones) */
	_device_n64_pose_waits_bit = 16,
};

static void n64_device_pose_make(
	long object_index,
	struct device_datum *device);

#define N64_POSE_ASKED(index, datum) \
	if (n64_vehicle_pose_waits == (index)) \
	{ \
		n64_vehicle_pose_make((index), (struct object_datum *)(datum)); \
	} \
	else if (N64_RIDER_POSES_WAIT && (datum)->object.type == _object_type_biped) \
	{ \
		n64_rider_pose_asked((index), (struct object_datum *)(datum)); \
	} \
	else if (n64_object_poses_wait && \
		TEST_FLAG(_object_mask_device, (datum)->object.type) && \
		TEST_FLAG(((struct device_datum *)(datum))->device.flags, _device_n64_pose_waits_bit)) \
	{ \
		n64_device_pose_make((index), (struct device_datum *)(datum)); \
	}

/* (for an object that is in the view, or whose entry in n64_last_poses goes) */
void n64_object_pose_wanted(
	long object_index)
{
	struct object_header_datum *header = object_header_try_and_get(object_index);

	if (header)
		N64_POSE_ASKED(object_index, header->datum);

	return;
}
#endif

real_matrix4x3 *object_get_node_matrices(
	long object_index)
{
#ifdef HALO_LINUX
	/* while a frame is drawn, the pose between the last two ticks
	(port/linux/game/render_interpolation.c) */
	real_matrix4x3 *interpolated = render_interpolation_object_node_matrices(object_index);

	if (interpolated)
		return interpolated;
#endif
#ifdef HALO_N64
	/* (object_get's datum is object_header_block_get's: one lookup, not
	two, for each object the renderer draws) */
	{
		struct object_datum *object = n64_object_header_lookup(object_index)->datum;

		N64_POSE_ASKED(object_index, object);
		return (real_matrix4x3 *)((byte *)object + object->object.node_matrices.offset);
	}
#else
	return (real_matrix4x3 *)object_header_block_get(object_index, &object_get(object_index)->object.node_matrices);
#endif
}

char const *object_get_attachment_marker_name(
	long object_index,
	short attachment_index)
{
	const char *result;

	struct object_datum *object = object_get(object_index);
	struct object_definition *object_definition = object_definition_get(object->definition_index);

	if (VALID_INDEX(attachment_index, object_definition->object.attachments.count))
	{
		result = TAG_BLOCK_GET_ELEMENT(
			&object_definition->object.attachments,
			attachment_index,
			struct object_attachment_definition)->marker_name;
	}
	else
	{
		result = NULL;
	}

	return result;
}

boolean object_has_node(
	long object_index,
	short node_index)
{
	struct object_datum *object = object_get(object_index);
	long model_index = object_definition_get(object->definition_index)->object.model.index;
	boolean result = FALSE;

	if (model_index==NONE)
	{
		if (!node_index)
		{
			result = TRUE;
		}
	}
	else
	{
		struct model *model = model_definition_get(model_index);
		if (VALID_INDEX(node_index, model->nodes.count))
		{
			result = TRUE;
		}
	}

	return result;
}

void object_set_automatic_deactivation(
	long object_index,
	boolean automatic_deactivation)
{
	struct object_header_datum *header = object_header_get(object_index);
	struct object_datum *object = object_get(object_index);

	SET_FLAG(header->flags, _object_header_automatically_deactivate_bit, automatic_deactivation);
	
	if (automatic_deactivation)
	{
		if (object->object.parent_object_index==NONE && object->object.location.cluster_index==NONE)
		{
			object_deactivate(object_index);
		}
	}
	else
	{
		if (!TEST_FLAG(header->flags, _object_header_active_bit))
		{
			object_activate(object_index);
		}
	}

	return;
}

void object_set_visibility(
	long object_index,
	boolean visible_flag)
{
	struct object_datum *object = object_get(object_index);
	struct object_definition *object_definition = object_definition_get(object->definition_index);

	if (object_definition->object.model.index!=NONE)
	{
		if (TEST_FLAG(object->object.flags, _object_invisible_bit) && visible_flag)
		{
			object_connect_lights(object_index, FALSE, TRUE);
		}
		else if (!TEST_FLAG(object->object.flags, _object_invisible_bit) && !visible_flag)
		{
			object_connect_lights(object_index, TRUE, FALSE);
		}
	}

	if (!visible_flag || object_definition->object.model.index!=NONE)
	{
		struct object_header_datum *header = object_header_get(object_index);

		SET_FLAG(object->object.flags, _object_invisible_bit, !visible_flag);
		SET_FLAG(header->flags, _object_header_visible_bit, visible_flag);
#ifdef HALO_N64
		n64_object_unlist(object_index);
#endif
	}

	return;
}

void object_get_velocities(
	long object_index,
	real_vector3d *translational_velocity,
	real_vector3d *angular_velocity)
{
	struct object_datum *ultimate_parent = object_get(object_index);

	while (ultimate_parent->object.parent_object_index!=NONE)
	{
		ultimate_parent = object_get(ultimate_parent->object.parent_object_index);
	}

	if (translational_velocity)
	{
		*translational_velocity = ultimate_parent->object.translational_velocity;
	}

	if (angular_velocity)
	{
		*angular_velocity = ultimate_parent->object.angular_velocity;
	}

	return;
}

struct location *object_get_location(
	long object_index,
	struct location *location)
{
	*location = object_get(object_get_ultimate_parent(object_index))->object.location;

	return location;
}

void object_start_interpolation(
	long object_index,
	short frame_count)
{
	struct object_datum *object = object_get(object_index);
	struct object_definition *object_definition = object_definition_get(object->definition_index);
	short node_count = model_definition_get(object_definition->object.model.index)->nodes.count;

	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 1523, !TEST_FLAG(_object_mask_cannot_interpolate, object->object.type));

#ifdef HALO_N64
	/* (it starts from the orientations of the last pose) */
	N64_POSE_ASKED(object_index, object);
#endif
	memcpy(
		object_header_block_get(object_index, &object->object.original_node_orientations),
		object_header_block_get(object_index, &object->object.node_orientations),
		sizeof(real_orientation)*node_count);
	if (frame_count>=
		object->object.animation.interpolation_frame_count-
		object->object.animation.interpolation_frame_index
	)
	{
		object->object.animation.interpolation_frame_index = 0;
		object->object.animation.interpolation_frame_count = frame_count;
	}

	return;
}

void object_offset_interpolation(
	long object_index,
	real_vector3d *offset)
{
	struct object_datum *object = object_get(object_index);

	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 1546, !TEST_FLAG(_object_mask_cannot_interpolate, object->object.type));

#ifdef HALO_N64
	/* (a rider's pose that waits, from the blend as it is) */
	if (N64_RIDER_POSES_WAIT && object->object.type == _object_type_biped)
		n64_rider_pose_asked(object_index, object);
#endif
	if (object->object.animation.interpolation_frame_count)
	{
		real_orientation* orientation = (real_orientation *)object_header_block_get(
			object_index,
			&object->object.original_node_orientations);
		orientation->translation.x+= offset->i;
		orientation->translation.y+= offset->j;
		orientation->translation.z+= offset->k;
	}

	return;
}

void object_permute_region(
	long object_index,
	char *permutation_name,
	short desired_region_index,
	boolean active_flag)
{
	struct object_datum *object = object_get(object_index);
	struct object_definition *object_definition = object_definition_get(object->definition_index);

	if (object_definition->object.model.index!=NONE)
	{
		short region_index;
		struct model* model = model_definition_get(object_definition->object.model.index);
		
		for (region_index = 0; region_index<model->regions.count; region_index++)
		{
			if (desired_region_index==NONE || desired_region_index==region_index)
			{
				short permutation_index;
				struct model_region *region = TAG_BLOCK_GET_ELEMENT(
					&model->regions,
					region_index,
					struct model_region);

				for (permutation_index = 0; permutation_index<region->permutations.count; permutation_index++)
				{
					struct model_region_permutation *permutation = TAG_BLOCK_GET_ELEMENT(
						&region->permutations,
						permutation_index,
						struct model_region_permutation);
					
					if (!_stricmp(permutation->name, permutation_name))
					{
						object->object.region_permutations[region_index] = active_flag ? permutation_index : 0;
						break;
					}
				}
			}
		}
	}

	return;
}

boolean object_get_function_value(
	long object_index,
	short function_index,
	real *value_reference)
{
	boolean result;
	struct object_datum *object = object_get(object_index);

	
	if (function_index==NONE)
	{
		*value_reference = 1.f;
		result = TRUE;
	}
	else
	{
		match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 1654, function_index>=0 && function_index<NUMBER_OF_OUTGOING_OBJECT_FUNCTIONS);

		*value_reference = object->object.outgoing_function_values[function_index];
		
		result = TEST_FLAG(object->object.functions_active_flags, function_index);
	}
	
	return result;
}

short objects_in_clusters_by_indices(
	unsigned long class_flags,
	short cluster_count,
	short const *cluster_indices,
	short maximum_object_count,
	long *object_indices)
{
	short cluster_index;

	short object_count = 0;

	if (!class_flags)
	{
		class_flags = NONE;
	}

	object_marker_begin();

	for (cluster_index = 0; cluster_index<cluster_count; ++cluster_index)
	{
		short cluster_num = cluster_indices[cluster_index];
		if (TEST_FLAG(class_flags, 0))
		{
			long reference;
			long object_index;

			for (object_index = cluster_get_first_collideable_object(&reference, cluster_num);
				object_index!=NONE;
				object_index = cluster_get_next_collideable_object(&reference))
			{
				if (object_mark_function(object_index))
				{
					if (object_count>=maximum_object_count)
					{
						object_marker_end();
						return object_count;
					}
					object_indices[object_count++] = object_index;
				}
			}
		}

		if (TEST_FLAG(class_flags, 1))
		{
			long reference;
			long object_index;

			for (object_index = cluster_get_first_noncollideable_object(&reference, cluster_num);
				object_index!=NONE;
				object_index = cluster_get_next_noncollideable_object(&reference))
			{
				if (object_mark_function(object_index))
				{
					if (object_count>=maximum_object_count)
					{
						object_marker_end();
						return object_count;
					}
					object_indices[object_count++] = object_index;
				}
			}
		}
	}

	object_marker_end();

	return object_count;
}

long object_index_from_name_index(
	short name_index)
{
	return name_index>=0 && name_index<MAXIMUM_OBJECT_NAMES_PER_SCENARIO ? object_name_list[name_index] : NONE;
}

void objects_disconnect_from_structure_bsp(
	void)
{
	struct object_datum *object;
	struct object_iterator iterator;

#ifdef HALO_N64
	n64_clustered_projectiles_forget();
#endif
	object_iterator_new(&iterator, _object_mask_all, 0);
	while (object = (struct object_datum *)object_iterator_next(&iterator))
	{
		if (TEST_FLAG(object->object.flags, _object_connected_to_map_bit) &&
			object->object.parent_object_index==NONE)
		{
			object_disconnect_from_map(iterator.index);

			SET_FLAG(object->object.flags, _object_connected_to_map_bit, TRUE);
		}

		object_type_disconnect_from_structure_bsp(iterator.index);
	}

	return;
}

boolean object_visible_to_any_player(
	long object_index)
{
	struct object_header_datum *header = object_header_get(object_index);
	struct object_datum *object = object_get(object_index);
	boolean visible = FALSE;

	if (TEST_FLAG(header->flags, _object_header_active_bit) &&
		TEST_FLAG(object->object.flags, _object_connected_to_map_bit) &&
		!TEST_FLAG(object->object.flags, _object_outside_of_map_bit))
	{
		short cluster_index;
		struct object_cluster_iterator iterator;

		const unsigned long* pvs = players_get_combined_pvs();

		for (cluster_index = object_get_first_cluster(&iterator, object_index);
			cluster_index!=NONE && !BIT_VECTOR_TEST_FLAG(pvs, cluster_index);
			cluster_index = object_get_next_cluster(&iterator, object_index))
		{
			;
		}

		if (cluster_index!=NONE)
		{
			long player_index;
			const real radius_squared = object->object.bounding_sphere_radius*object->object.bounding_sphere_radius;
			
			for (player_index = data_next_index(player_data, NONE);
				player_index!=NONE;
				player_index = data_next_index(player_data, player_index))
			{
				struct player_datum *player = player_get(player_index);
				
				if (player->unit_index!=NONE)
				{
					real player_distance_squared;
					real_point3d player_position;

					unit_get_head_position(player->unit_index, &player_position);
					player_distance_squared = distance_squared3d(&player_position, &object->object.bounding_sphere_center);
					
					if (player_distance_squared<radius_squared)
					{
						visible = TRUE;
						break;
					}
					else
					{
						real_vector3d eye_to_point;
						
						real const sloppy_maximum_field_of_view = DEGREES_TO_RADIANS(45);
						struct unit_datum const *unit = unit_get(player->unit_index);
						real distance = normalize3d(vector_from_points3d(&player_position, &object->object.bounding_sphere_center, &eye_to_point));

						if (dot_product3d(&unit->unit.desired_aiming_vector, &eye_to_point) > cosine(arctangent(object->object.bounding_sphere_radius, distance) + sloppy_maximum_field_of_view))
						{
							visible = TRUE;
							break;
						}
					}					
				}
			}
		}
	}

	return visible;
}

void object_pvs_activate(
	long object_index)
{
	object_pvs_set_object(object_index);

	return;
}

void objects_scripting_set_scale(
	long object_index,
	real scale,
	short interpolation_frame_count)
{
	if (object_index!=NONE)
	{
		struct object_datum *object = object_get(object_index);
		object->object.scale = scale;
#ifdef HALO_N64
		n64_item_scales_stand = FALSE;
#endif
		if (!TEST_FLAG(_object_mask_cannot_interpolate, object->object.type))
		{
			object_start_interpolation(object_index, interpolation_frame_count);
		}
	}

	return;
}

static void object_delete_initial_recursive(
	long object_index,
	boolean delete_siblings)
{
	struct object_header_datum *header = object_header_get(object_index);
	struct object_datum *object = object_get(object_index);

	if (game_engine_running() && object->object.type == _object_type_weapon)
	{
		match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 829, !(weapon_is_flag(object_index)));
	}
	
	if (object->object.first_child_object_index!=NONE)
	{
		object_delete_initial_recursive(object->object.first_child_object_index, TRUE);
	}

	if (delete_siblings)
	{
		if (object->object.next_object_index!=NONE)
		{
			object_delete_initial_recursive(object->object.next_object_index, TRUE);
		}
	}

	SET_FLAG(header->flags, _object_header_being_deleted_bit, TRUE);
#ifdef HALO_N64
	n64_object_mark_header(object_index);
#endif

	object_set_visibility(object_index, FALSE);
	object_name_list_delete(object_index);

	return;
}

void object_delete(
	long object_index)
{
#ifdef HALO_LINUX
	if (!network_objects_may_delete(object_index))
		return;
#endif
	object_delete_initial_recursive(object_index, FALSE);

	return;
}

void object_reconnect_to_map(
	long object_index,
	struct location const *location)
{
	struct object_header_datum *header = object_header_get(object_index);
	struct object_datum *object = header->datum;

	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 879, DATUM_INDEX_TO_IDENTIFIER(object_index));
	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 880, !TEST_FLAG(object->object.flags, _object_connected_to_map_bit));
#ifdef HALO_N64
	n64_object_map_connections++;
	n64_object_unlist(object_index);
#endif

	if (object->object.parent_object_index!=NONE)
	{
		struct object_datum *parent_object = object_get(object->object.parent_object_index);
		object_add_to_list(&parent_object->object.first_child_object_index, object_index);
#ifdef HALO_N64
		n64_object_unlist(object->object.parent_object_index);
#endif

		SET_FLAG(header->flags, _object_header_child_bit, TRUE);
		object->object.location.cluster_index =NONE;
	}
	else
	{
#ifdef HALO_LINUX
		/* location may point here after the if below: declared inside it,
		the location would be read after its lifetime ended, which an
		optimising compiler is free to break (release builds crashed placing
		objects at level start, reading a stack slot reused meanwhile) */
		struct location bounding_sphere_location;

#endif
		if (!location)
		{
#ifndef HALO_LINUX
			struct location bounding_sphere_location;
#endif

			scenario_location_from_point(&bounding_sphere_location, &object->object.bounding_sphere_center);
			location = &bounding_sphere_location;

			if (bounding_sphere_location.cluster_index==NONE)
			{
				scenario_location_from_point(&bounding_sphere_location, &object->object.position);
			}
		}

		if (location->cluster_index!=NONE)
		{
			object->object.location = *location;
			header->cluster_index = object->object.location.cluster_index;

			SET_FLAG(object->object.flags, _object_outside_of_map_bit, FALSE);
		}
		else
		{
			SET_FLAG(object->object.flags, _object_outside_of_map_bit, TRUE);
		}

		SET_FLAG(header->flags, _object_header_child_bit, FALSE);

#ifdef HALO_N64
		/* (object_get(object_index) is object: not looked up again) */
		if (header->type == _object_type_projectile &&
			!TEST_FLAG(object->object.flags, _object_has_collision_model_bit))
		{
			if (!n64_object_unpartitioned(header))
				n64_projectile_link_later(object_index, object);
		}
		else
		{
			if (!TEST_FLAG(object->object.flags, _object_has_collision_model_bit))
				n64_projectile_links_make();
			cluster_partition_reconnect(
				(TEST_FLAG(object->object.flags, _object_has_collision_model_bit) ?
					&collideable_object_cluster_partition :
					&noncollideable_object_cluster_partition
				),
				object_index,
				&object->object.first_cluster_reference_index,
				&object->object.bounding_sphere_center,
				object->object.bounding_sphere_radius,
				&object->object.location);
		}
#else
		cluster_partition_reconnect(
			(TEST_FLAG(object_get(object_index)->object.flags, _object_has_collision_model_bit) ?
				&collideable_object_cluster_partition :
				&noncollideable_object_cluster_partition
			),
			object_index,
			&object->object.first_cluster_reference_index,
			&object->object.bounding_sphere_center,
			object->object.bounding_sphere_radius,
			&object->object.location);
#endif

		if (TEST_FLAG(header->flags, _object_header_automatically_deactivate_bit))
		{
			if (header->cluster_index==NONE || !BIT_VECTOR_TEST_FLAG(players_get_combined_pvs(), header->cluster_index))
			{
				if (TEST_FLAG(object->object.flags, _object_deleted_when_deactivated_bit))
				{
					object_delete(object_index);
				}
			}
			else
			{
				object_activate(object_index);
			}
		}
	}

	SET_FLAG(object->object.flags, _object_connected_to_map_bit, TRUE);
	SET_FLAG(header->flags, _object_header_connected_to_map_bit, TRUE);
	
	return;
}

real_matrix4x3 *object_get_node_matrix(
	long object_index,
	short node_index)
{
	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 1060, object_has_node(object_index, node_index));

#ifdef HALO_LINUX
	{
		real_matrix4x3 *interpolated = render_interpolation_object_node_matrices(object_index);

		if (interpolated)
			return &interpolated[node_index];
	}
#endif
#ifdef HALO_N64
	/* (one lookup, not two: as object_get_node_matrices) */
	{
		struct object_datum *object = n64_object_header_lookup(object_index)->datum;

		/* (the root of a device whose pose waits has not moved) */
		if (node_index != 0)
			N64_POSE_ASKED(object_index, object);
		return &((real_matrix4x3 *)((byte *)object + object->object.node_matrices.offset))[node_index];
	}
#else
	return &((real_matrix4x3 *)object_header_block_get(object_index, &object_get(object_index)->object.node_matrices))[node_index];
#endif
}

short object_get_marker_by_name(
	long object_index,
	char const *name,
	struct object_marker *markers,
	short maximum_marker_count)
{
	short marker;

	struct object_datum const *object = object_get(object_index);
	struct object_definition const *object_definition = object_definition_get(object->definition_index);
#ifdef HALO_N64
	/* (the same datum, its node matrices: one lookup, not three) */
	real_matrix4x3 const *matrices = (real_matrix4x3 *)N64_OBJECT_BLOCK(object, node_matrices);

	N64_POSE_ASKED(object_index, object);
#else
	struct object_datum *matrix_object = object_get(object_index);
	real_matrix4x3 const *matrices = (real_matrix4x3 *)object_header_block_get(object_index,
		&matrix_object->object.node_matrices);
#endif

	marker = model_get_marker_by_name(
		object_definition->object.model.index,
		name,
		object->object.region_permutations,
		FALSE,
		NONE,
		matrices,
		TEST_FLAG(object->object.flags, _object_mirrored_bit),
		markers,
		maximum_marker_count);

	if (marker==0)
	{
		match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 1113, maximum_marker_count>0);
		
		markers[marker].node_index = 0;
		matrix4x3_identity(&markers->node_matrix);
#ifdef HALO_N64
		/* (object_get_node_matrix(object_index, 0): the matrices above) */
		markers[marker].matrix = matrices[0];
#else
		markers[marker].matrix = *object_get_node_matrix(object_index, 0);
#endif

		if (TEST_FLAG(object->object.flags, _object_mirrored_bit))
		{
			negate_vector3d(&markers[0].matrix.left, &markers[0].matrix.left);
		}

		if (name && name[0]=='\0')
		{
			marker = 1;
		}
	}

	return marker;
}

void object_align_marker_to_matrix(
	struct object_datum *object,
	struct object_marker const *child_marker,
	real_matrix4x3 const *destination_matrix)
{
	real_matrix4x3 marker_transform_matrix;
	real_matrix4x3 final_matrix;

	real_vector3d vector;

	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 1173, object);
	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 1174, child_marker);
	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 1175, destination_matrix);

	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 1177, valid_real_matrix4x3(destination_matrix));

	matrix4x3_from_point_and_vectors(&final_matrix, &object->object.position, &object->object.forward, &object->object.up);
	
	matrix4x3_inverse(&final_matrix, &marker_transform_matrix);
	matrix4x3_multiply(&marker_transform_matrix, &child_marker->matrix, &marker_transform_matrix);
	matrix4x3_inverse(&marker_transform_matrix, &marker_transform_matrix);
	matrix4x3_multiply(destination_matrix, &marker_transform_matrix, &final_matrix);

	object->object.position = final_matrix.position;
	object->object.forward = final_matrix.forward;

	cross_product3d(&final_matrix.forward, &final_matrix.up, &vector);
	cross_product3d(&vector, &final_matrix.forward, &object->object.up);

	normalize3d(&object->object.forward);
	normalize3d(&object->object.up);

	return;
}

void object_detach(
	long child_object_index)
{
	real_matrix4x3 object_translation_matrix;
	real_matrix4x3 matrix;
	real_matrix4x3 object_rotation_matrix;

	real_matrix4x3 *node_matrix;

	struct object_datum *child_object = object_get(child_object_index);
	struct object_datum *parent_object = object_get(child_object->object.parent_object_index);

#ifdef HALO_N64
	/* (a rider's pose that waits, while it has its vehicle) */
	if (N64_RIDER_POSES_WAIT && child_object->object.type == _object_type_biped)
		n64_rider_pose_asked(child_object_index, child_object);
#endif
	object_disconnect_from_map(child_object_index);
	node_matrix = object_get_node_matrix(child_object->object.parent_object_index, child_object->object.parent_node_index);

	matrix4x3_translation(&object_translation_matrix, &child_object->object.position);
	matrix4x3_rotation_from_vectors(&object_rotation_matrix, &child_object->object.forward, &child_object->object.up);
	matrix4x3_multiply(node_matrix, &object_translation_matrix, &matrix);
	matrix4x3_multiply(&matrix, &object_rotation_matrix, &matrix);
	matrix4x3_to_point_and_vectors(
		&matrix,
		&child_object->object.position,
		&child_object->object.forward,
		&child_object->object.up);

	child_object->object.translational_velocity = parent_object->object.translational_velocity;
	child_object->object.angular_velocity = parent_object->object.angular_velocity;
	child_object->object.parent_node_index = NONE;
	child_object->object.parent_object_index = NONE;

	object_reconnect_to_map(child_object_index, NULL);
	object_activate(child_object_index);

	return;
}

real_point3d *object_get_origin(
	long object_index,
	real_point3d *origin)
{
	struct object_datum *object = object_get(object_index);

	if (object->object.parent_object_index==NONE)
	{
		*origin = object->object.position;
	}
	else
	{
		real_matrix4x3 *matrix = object_get_node_matrix(object->object.parent_object_index, object->object.parent_node_index);
		matrix4x3_transform_point(matrix, &object->object.position, origin);
	}

	return origin;
}

void object_get_orientation(
	long object_index,
	real_vector3d *forward,
	real_vector3d *up)
{
	struct object_datum *object = object_get(object_index);

	if (object->object.parent_object_index==NONE)
	{
		if (forward)
		{
			*forward = object->object.forward;
		}
		if (up)
		{
			*up = object->object.up;
		}
	}
	else
	{
		real_matrix4x3 *node_matrix = object_get_node_matrix(
			object->object.parent_object_index,
			object->object.parent_node_index);

		if (forward)
		{
			matrix4x3_transform_normal(node_matrix, &object->object.forward, forward);
		}
		if (up)
		{
			matrix4x3_transform_normal(node_matrix, &object->object.up, up);
		}
	}

	if (forward && up)
	{
		match_assert_valid_real_vector3d_axes2("c:\\halo\\SOURCE\\objects\\objects.c", 1462, forward, up);
	}

	return;
}

real_matrix4x3 *object_get_world_matrix(
	long object_index,
	real_matrix4x3 *matrix)
{
	struct object_datum *object = object_get(object_index);
	matrix4x3_from_point_and_vectors(matrix, &object->object.position, &object->object.forward, &object->object.up);

	if (object->object.parent_object_index!=NONE)
	{
		real_matrix4x3* node_matrix = object_get_node_matrix(object->object.parent_object_index, object->object.parent_node_index);
		matrix4x3_multiply(node_matrix, matrix, matrix);
	}

	return matrix;
}

#ifdef HALO_N64
static boolean n64_rider_hand_later(
	long hand_object_index,
	char *hand_marker_name,
	long grip_object_index,
	char *grip_marker_name);
#endif

static void object_hand_to_grip(
	long hand_object_index,
	struct object_marker const *hand_marker,
	real_matrix4x3 const *grip_matrix,
	real_matrix4x3 *node_matrices)
{
	real_matrix4x3 desired_hand_matrix;

	struct object_datum *hand_object = object_get(hand_object_index);
	struct object_definition *hand_object_definition = object_definition_get(hand_object->definition_index);
	struct model *hand_model = model_definition_get(hand_object_definition->object.model.index);
	
	short hand_node_index = hand_marker->node_index;
	short hand_parent_node_index = TAG_BLOCK_GET_ELEMENT(&hand_model->nodes, hand_node_index, struct model_node)->parent_node_index;
	short desired_hand_index = NONE;

	if (hand_parent_node_index!=NONE)
	{
		desired_hand_index = TAG_BLOCK_GET_ELEMENT(&hand_model->nodes, hand_parent_node_index, struct model_node)->parent_node_index;
	}

	if (desired_hand_index!=NONE)
	{
		matrix4x3_inverse(&hand_marker->node_matrix, &desired_hand_matrix);
		matrix4x3_multiply(grip_matrix, &desired_hand_matrix, &desired_hand_matrix);
		inverse_kinematics_adjust_matrices(
			&desired_hand_matrix,
			&node_matrices[desired_hand_index],
			&node_matrices[hand_parent_node_index],
			&node_matrices[hand_node_index]);
	}

	return;
}

void object_inverse_kinematics(
	long hand_object_index,
	char *hand_marker_name,
	long grip_object_index,
	char *grip_marker_name,
	real_matrix4x3 *node_matrices)
{
	struct object_marker hand_marker;
	struct object_marker grip_marker;

#ifdef HALO_N64
	if (N64_RIDER_POSES_WAIT &&
		n64_rider_hand_later(hand_object_index, hand_marker_name, grip_object_index, grip_marker_name))
	{
		return;
	}
#endif
	if (object_get_marker_by_name(hand_object_index, hand_marker_name, &hand_marker, 1) &&
		object_get_marker_by_name(grip_object_index, grip_marker_name, &grip_marker, 1))
	{
		object_hand_to_grip(hand_object_index, &hand_marker, &grip_marker.matrix, node_matrices);
	}

	return;
}

short objects_in_sphere(
	unsigned long class_flags,
	unsigned long type_flags,
	struct location const *location,
	real_point3d const *center,
	real radius,
	long *object_indices,
	short maximum_count)
{
#ifndef HALO_N64
	long temporary_object_indices[MAXIMUM_OBJECTS_PER_MAP];
#endif
	short cluster_indices[MAXIMUM_CLUSTERS_PER_STRUCTURE];

	short cluster_count;
#ifdef HALO_N64
	short cluster_index;
	short class_index;
	struct n64_reach_box box;
#else
	short object_count_in_clusters;
	short object_index;
#endif
	
	short result = 0;

	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 1779, location);
	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 1780, center);
	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 1781, object_indices);

	if (!type_flags)
	{
		type_flags = NONE;
	}

	cluster_count = structure_clusters_in_sphere(
		location->cluster_index,
		center,
		radius,
		NUMBEROF(cluster_indices),
		cluster_indices);
#ifdef HALO_N64
	if (TEST_FLAG(type_flags, _object_type_projectile))
		n64_projectile_links_make_in_sphere(center, radius);

	/* (objects_in_clusters_by_indices and the loop below in one: the same
	objects in the same order. The bounding sphere is asked first: most
	objects of a cluster are out of reach, and their mark and type lie in
	other cache lines. One out of reach is left unmarked: the next cluster
	that lists it finds it out of reach again) */
	if (!class_flags)
	{
		class_flags = NONE;
	}

	n64_reach_box_from_sphere(&box, center, radius);
	object_marker_begin();
	for (cluster_index = 0; cluster_index<cluster_count; ++cluster_index)
	{
		/* (the collideable ones, then the others) */
		for (class_index = 0; class_index<2; ++class_index)
		{
			struct cluster_partition *partition = class_index ?
				&noncollideable_object_cluster_partition :
				&collideable_object_cluster_partition;
			long reference;
			long object_index;

			if (!TEST_FLAG(class_flags, class_index))
			{
				continue;
			}

			for (reference = n64_cluster_partition_first_reference(partition, cluster_indices[cluster_index]);
				result<maximum_count && (object_index = n64_cluster_partition_next_datum(partition, &reference))!=NONE;)
			{
				struct object_header_datum const *header;
				struct object_datum *object;

				if (n64_object_out_of_box(object_index, &box))
				{
					continue;
				}
				header = n64_object_header_lookup(object_index);
				object = header->datum;
				if (TEST_FLAG(type_flags, header->type) &&
					point_in_sphere(center, &object->object.bounding_sphere_center, (object->object.bounding_sphere_radius)+radius) &&
					n64_object_mark(object))
				{
					object_indices[result++] = object_index;
				}
			}
		}
	}
	object_marker_end();
#else
	object_count_in_clusters = objects_in_clusters_by_indices(
		class_flags,
		cluster_count,
		cluster_indices,
		NUMBEROF(temporary_object_indices),
		temporary_object_indices);
	for (object_index = 0; object_index<object_count_in_clusters && result<maximum_count; ++object_index)
	{
		struct object_datum *object = object_get(temporary_object_indices[object_index]);
		if (TEST_FLAG(type_flags, object->object.type) &&
			point_in_sphere(center, &object->object.bounding_sphere_center, (object->object.bounding_sphere_radius)+radius))
		{
			object_indices[result++] = temporary_object_indices[object_index];
		}
		
	}
#endif

	return result;
}

void objects_reconnect_to_structure_bsp(
	void)
{
	struct object_datum *object;

	struct object_iterator iterator;

#ifdef HALO_N64
	n64_still_objects_forget();
	n64_projectile_links_forget();
#endif
	object_iterator_new(&iterator, _object_mask_all, 0);
	
	while(object = (struct object_datum *)object_iterator_next(&iterator))
	{
		if (TEST_FLAG(object->object.flags, _object_connected_to_map_bit) &&
			object->object.parent_object_index==NONE)
		{
			struct location scenario_location;

			SET_FLAG(object->object.flags, _object_connected_to_map_bit, FALSE);
			
			object->object.location.cluster_index = NONE;
			object_header_get(iterator.index)->cluster_index = NONE;
		
			scenario_location_from_point(&scenario_location, &object->object.bounding_sphere_center);
			if (scenario_location.cluster_index==NONE)
			{
				struct collision_bsp_test_sphere_result result;
				collision_bsp_test_sphere(
					global_collision_bsp_get(),
					0,
					NULL,
					&object->object.bounding_sphere_center,
					object->object.bounding_sphere_radius,
					&result);

				if (result.leaf_count)
				{
					scenario_location.leaf_index = result.leaf_indices[0];
					if (result.leaf_indices[0] == -1)
					{
						scenario_location.cluster_index = -1;
					}
					else
					{
						scenario_location.cluster_index = TAG_BLOCK_GET_ELEMENT(
							&global_structure_bsp_get()->leaves,
							result.leaf_indices[0] & LONG_MAX,
							struct structure_leaf)->cluster_index;
					}
				}
				else
				{
					scenario_location_from_point(&scenario_location, &object->object.position);
				}
			}
			object_reconnect_to_map(iterator.index, &scenario_location);
		}
	}
	
	return;
}

void objects_paparazzi(
	void)
{
	struct object_datum *object;
	struct object_iterator iterator;

	object_iterator_new(&iterator, _object_mask_all, 0);

	while (object = (struct object_datum *)object_iterator_next(&iterator))
	{
		if (TEST_FLAG(object->object.flags, _object_movie_star_bit))
		{
			object_delete_initial_recursive(iterator.index, 0);
		}
	}

	return;
}

void object_export_function_values(
	long object_index)
{
	short i;

	struct object_datum *object = object_get(object_index);
	struct object_definition *object_definition = object_definition_get(object->definition_index);

	for (i = 0; i<NUMBEROF(object->object.incoming_function_values); ++i)
	{
		if (object_definition->object.function_modes[i])
		{
			short region_index;
			real_matrix4x3 *node_matrix;

			real value = 0.f;

			switch (object_definition->object.function_modes[i])
			{
			case _object_function_recent_body_damage:
				value = object->object.current_body_damage;
				break;
			case _object_function_recent_shield_damage:
				value = object->object.current_shield_damage;
				break;
			case _object_function_body_vitality:
				value = object->object.body_vitality;
				break;
			case _object_function_shield_vitality:
				value = object->object.shield_vitality;
				value = MIN(value, 1.f);
				break;
		
			case _object_function_random_constant:
				if (object->object.incoming_function_values[i]==1.f)
				{
					value = real_random();
				}
				break;
			case _object_function_alive:
				value = TEST_FLAG(object->object.damage_flags, _object_dead_bit) ? 0.f : 1.f;
				break;
			case _object_function_compass:
				node_matrix = object_get_node_matrix(object_index, 0);
				if (fabs(node_matrix->forward.k) < 0.995f)
				{
					value = signed_angular_difference(global_scenario_get()->local_north, arctangent(node_matrix->forward.i, node_matrix->forward.j));
					value = (0.15915494f * value) + 0.5f;
					value = PIN(value, 0.f, 1.f);
				}
				else
				{
					value = object->object.incoming_function_values[i];
				}
				break;
			default:
				region_index = object_definition->object.function_modes[i]-_object_function_first_region_damage;
				match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 2630, region_index>=0 && region_index<MAXIMUM_REGIONS_PER_OBJECT);
				value = object->object.region_damage[region_index] / 255.f;
				break;
			}
			object->object.incoming_function_values[i] = value;
		}
		
	}

	return;
}

#ifdef HALO_N64
/* The matrix that an object's root node stands on. object_compute_node_matrices
makes it of a translation, a rotation, the origin's offset and the parent's
node, two or three matrix products, and nearly all of them are products with 1
and 0. Here is what is left of them: the same numbers. FALSE: not such an
object, or a zero whose sign is not known; the full way then. */
static boolean n64_object_root_matrix(
	struct object_datum const *object,
	struct object_definition const *object_definition,
	real_matrix4x3 const *parent_node_matrix,
	real_matrix4x3 *result)
{
	real_matrix4x3 pose;
	real_matrix4x3 *root = parent_node_matrix ? &pose : result;
	short element_index;

	if (object_definition->object.origin_offset.x != 0.f ||
		object_definition->object.origin_offset.y != 0.f ||
		object_definition->object.origin_offset.z != 0.f ||
		object_definition->object.physics.index != NONE ||
		TEST_FLAG(object->object.flags, _object_mirrored_bit))
	{
		return FALSE;
	}
	if (parent_node_matrix &&
		(parent_node_matrix->scale != 1.f ||
		TEST_FLAG(object_get(object->object.parent_object_index)->object.flags, _object_mirrored_bit)))
	{
		return FALSE;
	}

	root->scale = 1.f;
	root->forward = object->object.forward;
	cross_product3d(&object->object.up, &object->object.forward, &root->left);
	root->up = object->object.up;
	root->position = object->object.position;
	if (parent_node_matrix)
	{
		real const *element = result->n[0];

		matrix4x3_multiply(parent_node_matrix, &pose, result);
		for (element_index = 0; element_index < 12; element_index++)
		{
			if (element[element_index] == 0.f)
				return FALSE;
		}
	}
	else
	{
		/* (a -0 becomes a 0 when anything is added that is not a -0: the
		other two of its column, times 0) */
		long *bits = (long *)result->n[0];

		for (element_index = 0; element_index < 9; element_index++)
		{
			if (bits[element_index] == (long)0x80000000)
			{
				if (bits[(element_index + 3) % 9] < 0 && bits[(element_index + 6) % 9] < 0)
					return FALSE;
				bits[element_index] = 0;
			}
		}
		for (; element_index < 12; element_index++)
		{
			if (bits[element_index] == (long)0x80000000)
				bits[element_index] = 0;
		}
	}

	return TRUE;
}
#endif

// These local variants preserve the original XDK 3911 operand provenance for
// this large function.  They are semantically identical to the shared matrix
// validation macros, but the typed aliases reproduce the January codegen.
#define ocnm_root_matrix_internal(file, line, matrix, string) \
match_vassert(file, line, valid_real((*matrix).scale), csprintf(temporary, "%s had a bad scale %f", string, (*matrix).scale)); \
match_vassert(file, line, valid_real_normal3d(&(*matrix).forward), csprintf(temporary, "%s had a bad forward (%f,%f,%f)", string, (*matrix).forward.i, (*matrix).forward.j, (*matrix).forward.k)); \
match_vassert(file, line, valid_real_normal3d(&(*matrix).left), csprintf(temporary, "%s had a bad left (%f,%f,%f)", string, (*matrix).left.i, (*matrix).left.j, (*matrix).left.k)); \
match_vassert(file, line, valid_real_normal3d(&(*matrix).up), csprintf(temporary, "%s had a bad up (%f,%f,%f)", string, (*matrix).up.i, (*matrix).up.j, (*matrix).up.k)); \
match_vassert(file, line, valid_real_point3d(&(*matrix).position), csprintf(temporary, "%s had a bad position (%f,%f,%f)", string, (*matrix).position.x, (*matrix).position.y, (*matrix).position.z)); \
match_vassert(file, line, \
	valid_realcmp(dot_product3d(&(*matrix).forward, &(*matrix).left), 0.f), \
	csprintf(temporary, "%s had a forward (%f,%f,%f) not perpendicular to left (%f,%f,%f)", string, (*matrix).forward.i, (*matrix).forward.j, (*matrix).forward.k, (*matrix).left.i, (*matrix).left.j, (*matrix).left.k)); \
match_vassert(file, line, \
	valid_realcmp(dot_product3d(ocnm_left, &(*matrix).up), 0.f), \
	csprintf(temporary, "%s had a up (%f,%f,%f) not perpendicular to left (%f,%f,%f)", string, (*matrix).up.i, (*matrix).up.j, (*matrix).up.k, (*matrix).left.i, (*matrix).left.j, (*matrix).left.k)); \
match_vassert(file, line, \
	valid_realcmp(dot_product3d(ocnm_forward, ocnm_up), 0.f), \
	csprintf(temporary, "%s had a forward (%f,%f,%f) not perpendicular to up (%f,%f,%f)", string, (*matrix).forward.i, (*matrix).forward.j, (*matrix).forward.k, (*matrix).up.i, (*matrix).up.j, (*matrix).up.k)); \
match_vassert(file, line, valid_real_matrix4x3(matrix), csprintf(temporary, "%s: assert_valid_real_matrix4x3", string));

#ifdef HALO_N64
/* the checks' only use is the asserts', compiled out on the N64 (they ran on
every node of every object every tick) */
#define ocnm_root_matrix_custom(file, line, matrix, custom_string) { }
#define ocnm_parent_matrix_custom(file, line, matrix, custom_string) { }
#else
#define ocnm_root_matrix_custom(file, line, matrix, custom_string) \
if (!valid_real_matrix4x3(matrix)) \
{ \
	char const *string = (custom_string); \
	real_vector3d const *ocnm_forward = &(*matrix).forward; \
	real_vector3d const *ocnm_left = &(*matrix).left; \
	real_vector3d const *ocnm_up = &(*matrix).up; \
	ocnm_root_matrix_internal(file, line, matrix, string); \
}

#define ocnm_parent_matrix_internal(file, line, matrix, string) \
match_vassert(file, line, valid_real((*matrix).scale), csprintf(temporary, "%s had a bad scale %f", string, (*matrix).scale)); \
match_vassert(file, line, valid_real_normal3d(&(*matrix).forward), csprintf(temporary, "%s had a bad forward (%f,%f,%f)", string, (*matrix).forward.i, (*matrix).forward.j, (*matrix).forward.k)); \
match_vassert(file, line, valid_real_normal3d(&(*matrix).left), csprintf(temporary, "%s had a bad left (%f,%f,%f)", string, (*matrix).left.i, (*matrix).left.j, (*matrix).left.k)); \
match_vassert(file, line, valid_real_normal3d(&(*matrix).up), csprintf(temporary, "%s had a bad up (%f,%f,%f)", string, (*matrix).up.i, (*matrix).up.j, (*matrix).up.k)); \
match_vassert(file, line, valid_real_point3d(&(*matrix).position), csprintf(temporary, "%s had a bad position (%f,%f,%f)", string, (*matrix).position.x, (*matrix).position.y, (*matrix).position.z)); \
match_vassert(file, line, \
	valid_realcmp(dot_product3d(&(*matrix).forward, &(*matrix).left), 0.f), \
	csprintf(temporary, "%s had a forward (%f,%f,%f) not perpendicular to left (%f,%f,%f)", string, (*matrix).forward.i, (*matrix).forward.j, (*matrix).forward.k, (*matrix).left.i, (*matrix).left.j, (*matrix).left.k)); \
match_vassert(file, line, \
	valid_realcmp(dot_product3d(ocnm_up, ocnm_left), 0.f), \
	csprintf(temporary, "%s had a up (%f,%f,%f) not perpendicular to left (%f,%f,%f)", string, (*matrix).up.i, (*matrix).up.j, (*matrix).up.k, (*matrix).left.i, (*matrix).left.j, (*matrix).left.k)); \
match_vassert(file, line, \
	valid_realcmp(dot_product3d(&(*matrix).forward, &(*matrix).up), 0.f), \
	csprintf(temporary, "%s had a forward (%f,%f,%f) not perpendicular to up (%f,%f,%f)", string, (*matrix).forward.i, (*matrix).forward.j, (*matrix).forward.k, (*matrix).up.i, (*matrix).up.j, (*matrix).up.k)); \
match_vassert(file, line, valid_real_matrix4x3(matrix), csprintf(temporary, "%s: assert_valid_real_matrix4x3", string));

#define ocnm_parent_matrix_custom(file, line, matrix, custom_string) \
if (!valid_real_matrix4x3(matrix)) \
{ \
	char const *string = (custom_string); \
	real_vector3d const *ocnm_left = &(*matrix).left; \
	real_vector3d const *ocnm_up = &(*matrix).up; \
	ocnm_parent_matrix_internal(file, line, matrix, string); \
}
#endif

#ifdef HALO_N64
/* The pose of a projectile whose model is one node with no animation
(needles, rockets, grenades): object_compute_node_matrices makes it from a
translation, a rotation, the origin's offset and the node's rest pose, four
matrix products with a parent and three without, and most of them are products
with 1 and 0. Here is what is left of them, in the same order: the same
numbers. FALSE: not such a one, the pose is not made. */
static boolean n64_one_node_pose(
	struct object_datum const *object,
	struct object_definition const *object_definition,
	real_matrix4x3 *result)
{
	struct model const *model;
	struct model_node const *node;
	real_matrix4x3 pose;
	real const *element;
	short element_index;

	if (object_definition->object.origin_offset.x != 0.f ||
		object_definition->object.origin_offset.y != 0.f ||
		object_definition->object.origin_offset.z != 0.f ||
		object_definition->object.animation_graph.index != NONE ||
		object_definition->object.physics.index != NONE ||
		object->object.animation.animation_graph_index != NONE ||
		object->object.animation.interpolation_frame_count > 0 ||
		object->object.scale > 0.f ||
		TEST_FLAG(object->object.flags, _object_mirrored_bit))
	{
		return FALSE;
	}
	model = model_definition_get(object_definition->object.model.index);
	if (model->nodes.count != 1)
		return FALSE;

	pose.scale = 1.f;
	pose.forward = object->object.forward;
	cross_product3d(&object->object.up, &object->object.forward, &pose.left);
	pose.up = object->object.up;
	pose.position = object->object.position;
	if (object->object.parent_object_index == NONE)
	{
		*result = pose;
	}
	else
	{
		real_matrix4x3 const *parent_node_matrix =
			object_get_node_matrix(object->object.parent_object_index, object->object.parent_node_index);

		if (parent_node_matrix->scale != 1.f ||
			TEST_FLAG(object_get(object->object.parent_object_index)->object.flags, _object_mirrored_bit))
		{
			return FALSE;
		}
		matrix4x3_multiply(parent_node_matrix, &pose, result);
		result->scale = 1.f;
	}

	/* (the products with 0 make a -0 a 0, and can turn the sign of any zero of
	one with a parent: those in full) */
	element = &result->forward.i;
	for (element_index = 0; element_index < 12; element_index++)
	{
		if (element[element_index] == 0.f &&
			(object->object.parent_object_index != NONE ||
			*(long const *)&element[element_index] != 0))
		{
			return FALSE;
		}
	}

	node = TAG_BLOCK_GET_ELEMENT(&model->nodes, 0, struct model_node);
	if (node->default_rotation.v.i != 0.f || node->default_rotation.v.j != 0.f ||
		node->default_rotation.v.k != 0.f || node->default_rotation.w != 1.f ||
		node->default_translation.x != 0.f || node->default_translation.y != 0.f ||
		node->default_translation.z != 0.f)
	{
		real_orientation orientation;
		real_matrix4x3 node_matrix;

		model_get_node_orientations(model, &orientation);
		matrix4x3_from_orientation(&node_matrix, &orientation);
		matrix4x3_multiply(result, &node_matrix, result);
	}

	return TRUE;
}
/* The pose of a bot in a seat. It is made of its base animation, up to three
laid over it for the vehicle's acceleration, those of its aim, and its hands
put on the vehicle: the dearest pose of all, and in most ticks nobody asks for
it. Such a tick gives it its root node, which its bounding sphere and all that
the game asks of a body in a seat take, and keeps here what the rest is made
from: whatever asks for its nodes gets the pose that the tick would have made
(N64_POSE_ASKED), and one that nobody asked for before the next is not made. */
#define NUMBER_OF_N64_RIDER_HANDS 2

/* a marker found by its name (n64_marker_find): the next tick asks for the same
one */
struct n64_marker_found
{
	long model_index;
	char const *name;
	struct model_marker_instance const *instance;
};

static struct n64_rider_pose
{
	long object_index;
	unsigned long nodes; /* (those that are made already) */
	short hand_count;
	real_matrix4x3 parent_matrix; /* (the vehicle's node that it sits on) */
	real_point3d position;
	real_vector3d forward, up;
	real scale;
	struct object_animation_state animation;
	long player_index;
	short current_weapon_index, emotion;
	real_vector3d aiming, looking, seat_acceleration;
	real mouth_aperture;
	struct unit_animation unit_animation;
	/* each hand's marker, the vehicle's that it goes to, and that one's node */
	struct
	{
		struct n64_marker_found hand, grip;
		real_matrix4x3 grip_node;
	} hands[NUMBER_OF_N64_RIDER_HANDS];
} n64_rider_poses[NUMBER_OF_N64_RIDER_POSES];

/* TRUE while a pose that waited is made */
static boolean n64_rider_pose_late;

static struct n64_rider_pose *n64_rider_pose_get(
	long object_index)
{
	short index;

	for (index = 0; index < NUMBEROF(n64_rider_poses); index++)
	{
		if ((n64_rider_poses_wait & FLAG(index)) && n64_rider_poses[index].object_index == object_index)
			return &n64_rider_poses[index];
	}

	return NULL;
}

/* (a new pose is made: the one that waited is not wanted) */
static void n64_rider_pose_drop(
	long object_index)
{
	struct n64_rider_pose *pose = n64_rider_pose_get(object_index);

	if (pose)
		n64_rider_poses_wait &= ~FLAG(pose - n64_rider_poses);

	return;
}

static boolean n64_rider_pose_later(
	long object_index,
	struct object_datum *object,
	struct object_definition const *object_definition);
#endif

void object_compute_node_matrices(
	long object_index)
{
	real_orientation cannot_interpolate_node_orientations_storage[MAXIMUM_NODES_PER_MODEL];
	short node_stack[MAXIMUM_NODES_PER_MODEL];
	real_matrix4x3 center_matrix;
	real_matrix4x3 offset_matrix;
	real_matrix4x3 node_matrix;
	real_matrix4x3 object_translation_matrix;
	real_matrix4x3 object_rotation_matrix;
	real_point3d center;
	real_matrix4x3 parent_node_matrix_no_scale_no_mirror;

	struct object_datum *object = object_get(object_index);
	struct object_definition *object_definition = object_definition_get(object->definition_index);

#ifdef HALO_N64
	/* (object_header_block_get's datum is object's: not looked up twice
	more) */
	real_matrix4x3 *object_nodes = (real_matrix4x3 *)N64_OBJECT_BLOCK(object, node_matrices);
	real_orientation *node_orientations =
		TEST_FLAG(_object_mask_cannot_interpolate, object->object.type) ?
		cannot_interpolate_node_orientations_storage :
		(real_orientation *)N64_OBJECT_BLOCK(object, node_orientations);

	/* (a vehicle's or a rider's: this pose waits no longer) */
	if (n64_vehicle_pose_waits == object_index)
		n64_vehicle_pose_waits = NONE;
	if (N64_RIDER_POSES_WAIT && object->object.type == _object_type_biped && !n64_rider_pose_late)
		n64_rider_pose_drop(object_index);
	if (object->object.type == _object_type_biped && !n64_rider_pose_late)
	{
		/* (its last pose's matrices are still there: port/n64/game/n64_body_smooth.c) */
		extern void n64_body_pose_made(long object_index, struct object_datum const *object, real_matrix4x3 const *nodes);

		n64_body_pose_made(object_index, object, object_nodes);
	}

	/* (this pose waits no longer) */
	if (TEST_FLAG(_object_mask_device, object->object.type))
		((struct device_datum *)object)->device.flags &= ~FLAG(_device_n64_pose_waits_bit);
#else
	real_matrix4x3 *object_nodes = (real_matrix4x3 *)object_header_block_get(object_index, &object->object.node_matrices);
	real_orientation *node_orientations =
		TEST_FLAG(_object_mask_cannot_interpolate, object->object.type) ?
		cannot_interpolate_node_orientations_storage :
		(real_orientation *)object_header_block_get(object_index, &object->object.node_orientations);
#endif

#ifdef HALO_N64
	if (object->object.type == _object_type_projectile &&
		object_definition->object.model.index != NONE &&
		n64_one_node_pose(object, object_definition, object_nodes))
	{
		/* (the bounding sphere below) */
	}
	else
#endif
	if (object_definition->object.model.index!=NONE)
	{
		real_matrix4x3 *object_node_matrix;
		boolean world_relative;

		short node_count;
		short node_index;
		long unknown_var;

		struct object_type_definition *object_type_definition = object_type_definition_get(object->object.type);
		
		struct model *model = model_definition_get(object_definition->object.model.index);

		if (object->object.parent_object_index==NONE)
		{
			object_node_matrix = NULL;
		}
		else
		{
			object_node_matrix = object_get_node_matrix(object->object.parent_object_index, object->object.parent_node_index);
		}

		world_relative = FALSE;

		if (object->object.animation.animation_graph_index!=NONE)
		{
			if (object->object.animation.state.index!=NONE)
			{
				short frame_index;

				struct animation_graph *animation_graph = animation_graph_definition_get(
					object->object.animation.animation_graph_index);
				struct animation *animation = TAG_BLOCK_GET_ELEMENT(
					&animation_graph->animations,
					object->object.animation.state.index,
					struct animation);

				if (TEST_FLAG(object->object.flags, _object_animates_automatically_bit) && animation->frame_count>0)
				{

					frame_index = OBJECT_FRAME_INDEX_GET(object_index) % (unsigned long)animation->frame_count;

					match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 2704, frame_index>=0)
				}
				else
				{
					frame_index = object->object.animation.state.frame_index;
				}

				animation_get_node_orientations(model, animation, frame_index, node_orientations);
				world_relative = TEST_FLAG(animation->flags, _animation_world_relative_bit);
			}
			else
			{
				model_get_node_orientations(model, node_orientations);
			}
		}
		else
		{
			model_get_node_orientations(model, node_orientations);
		}

		if (object_definition->object.animation_graph.index!=NONE)
		{
			short overlay_index;

			struct animation_graph *animation_graph= animation_graph_definition_get(object_definition->object.animation_graph.index);
			
			for (overlay_index = 0; overlay_index<animation_graph->object_overlays.count; ++overlay_index)
			{
				struct animation_graph_object_overlay* overlay = TAG_BLOCK_GET_ELEMENT(
					&animation_graph->object_overlays,
					overlay_index,
					struct animation_graph_object_overlay);

				if (overlay->animation_index!=NONE &&
					overlay->function_index<object_definition->object.functions.count)
				{
					struct object_function_definition* function = TAG_BLOCK_GET_ELEMENT(
						&object_definition->object.functions,
						overlay->function_index,
						struct object_function_definition);
					struct animation *animation = TAG_BLOCK_GET_ELEMENT(
						&animation_graph->animations,
						overlay->animation_index,
						struct animation);
					real value= object->object.outgoing_function_values[overlay->function_index];

					if (overlay->mode==_object_overlay_mode_frame)
					{
						real frame_index;
						if (TEST_FLAG(function->flags, _object_function_additive_bit))
						{
							frame_index = animation->frame_count*value;
						}
						else
						{
							frame_index = (animation->frame_count-1) * value;
						}

						overlay_animation_apply_continuous(animation, frame_index, node_orientations);
					}
					else if (overlay->mode==_object_overlay_mode_scale)
					{
						short frame_index = OBJECT_FRAME_INDEX_GET(object_index) % (unsigned long)animation->frame_count;

						overlay_animation_apply_scaled(
							animation,
							frame_index,
							value,
							node_orientations);
					}
				}
			}
		}

		// Scale the object orientations
		if (object->object.scale>0.f)
		{
			node_orientations[0].scale*= object->object.scale;
			node_orientations[0].translation.x*= object->object.scale;
			node_orientations[0].translation.y*= object->object.scale;
			node_orientations[0].translation.z*= object->object.scale;
		}


		if (object_definition->object.animation_graph.index!=NONE)
		{
			object_type_preprocess_node_orientations(object_index, node_orientations);
		}

		if (object->object.animation.interpolation_frame_count>0)
		{
			match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 2777, !TEST_FLAG(_object_mask_cannot_interpolate, object->object.type));

			interpolate_node_orientations(
				N64_POSE_NODES(model->nodes.count),
				(real_orientation *)object_header_block_get(
					object_index,
					&object->object.original_node_orientations
				),
				node_orientations,
				object->object.animation.interpolation_frame_index,
				object->object.animation.interpolation_frame_count);
		}

		if (!world_relative)
		{
			match_vassert(
				"c:\\halo\\SOURCE\\objects\\objects.c",
				2786,
				valid_real_point3d(&object->object.position), 
				csprintf(
					temporary,
					"%s had a bad position before compute_node_matrices (%f,%f,%f)",
					tag_get_name(object->definition_index),
					object->object.position.x,
					object->object.position.y,
					object->object.position.z));
			{
				real_vector3d const *validated_forward = &object->object.forward;

				match_vassert(
					"c:\\halo\\SOURCE\\objects\\objects.c",
					2787,
					valid_real_vector3d_axes2(validated_forward, &object->object.up),
					csprintf(
						temporary,
						"%s had a bad forward and up before compute_node_matrices (%f,%f,%f)x(%f,%f,%f)",
						tag_get_name(object->definition_index),
						object->object.forward.i,
						object->object.forward.j,
						object->object.forward.k,
						object->object.up.i,
						object->object.up.j,
						object->object.up.k));
			}
		}

		node_index = 0;
		node_count = 1;
		unknown_var = 0;
		node_stack[0] = 0;

		while (TRUE)
		{
			short node_stack_index = node_stack[node_index++];
			short next_sibling_node_index;
			struct model_node *node = TAG_BLOCK_GET_ELEMENT(&model->nodes, node_stack_index, struct model_node);
			
#ifdef HALO_N64
			if (node_stack_index==0 && !world_relative &&
				n64_object_root_matrix(object, object_definition, object_node_matrix, object_nodes))
			{
				matrix4x3_multiply_orientation(object_nodes, node_orientations, object_nodes);
			}
			else
#endif
			if (node_stack_index==0)
			{
				matrix4x3_from_orientation(&node_matrix, node_orientations);
				
				if (!world_relative)
				{
					matrix4x3_translation(&object_translation_matrix, &object->object.position);
					matrix4x3_rotation_from_vectors(&object_rotation_matrix, &object->object.forward, &object->object.up);

					if (TEST_FLAG(object->object.flags, _object_mirrored_bit))
					{
						object_rotation_matrix.left.i = -object_rotation_matrix.left.i;
						object_rotation_matrix.left.j = -object_rotation_matrix.left.j;
						object_rotation_matrix.left.k = -object_rotation_matrix.left.k;
					}

					if (object_definition->object.physics.index!=NONE)
					{
						struct physics_definition *physics_definition= physics_definition_get(object_definition->object.physics.index);
						set_real_point3d(&center, -physics_definition->center_of_mass.x, -physics_definition->center_of_mass.y, -physics_definition->center_of_mass.z);
						matrix4x3_translation(&center_matrix, &center);
						matrix4x3_multiply(&object_rotation_matrix, &center_matrix, &object_rotation_matrix);
					}

					matrix4x3_translation(&offset_matrix, &object_definition->object.origin_offset);
					matrix4x3_multiply(&object_rotation_matrix, &offset_matrix, &object_rotation_matrix);

					if (object_node_matrix)
					{
						real_matrix4x3 const *validated_parent_node_matrix;

						if (object_node_matrix->scale!=1.f)
						{
							real scaled_z;

							object_translation_matrix.position.x *= object_node_matrix->scale;
							object_translation_matrix.position.y *= object_node_matrix->scale;
							scaled_z = object_translation_matrix.position.z * object_node_matrix->scale;

							parent_node_matrix_no_scale_no_mirror= *object_node_matrix;
							object_translation_matrix.position.z = scaled_z;
							object_node_matrix= &parent_node_matrix_no_scale_no_mirror;
							parent_node_matrix_no_scale_no_mirror.scale= 1.f;
						}

						if (TEST_FLAG(object_get(object->object.parent_object_index)->object.flags, _object_mirrored_bit))
						{
							if (object_node_matrix!=&parent_node_matrix_no_scale_no_mirror)
							{
								parent_node_matrix_no_scale_no_mirror = *object_node_matrix;
								object_node_matrix = &parent_node_matrix_no_scale_no_mirror;
							}

							negate_vector3d(&object_node_matrix->left, &object_node_matrix->left);
						}

						validated_parent_node_matrix = object_node_matrix;
						ocnm_parent_matrix_custom(
							"c:\\halo\\SOURCE\\objects\\objects.c",
							2871,
							validated_parent_node_matrix,
							csprintf(
								temporary,
								"%s as parent node of %s",
								tag_get_name(object_get(object->object.parent_object_index)->definition_index),
								tag_get_name(object->definition_index)));


						matrix4x3_multiply(object_node_matrix, &object_translation_matrix, &object_nodes[node_stack_index]);
						matrix4x3_multiply(&object_nodes[node_stack_index], &object_rotation_matrix, &object_nodes[node_stack_index]);
						matrix4x3_multiply(&object_nodes[node_stack_index], &node_matrix, &object_nodes[node_stack_index]);
					}
					else
					{
						matrix4x3_multiply(&object_translation_matrix, &object_rotation_matrix, &object_nodes[node_stack_index]);
						matrix4x3_multiply(&object_nodes[node_stack_index], &node_matrix, &object_nodes[node_stack_index]);
					}
				}
				else
				{
					object_nodes[node_stack_index] = node_matrix;
				}

#ifndef HALO_N64
				/* (only a line in the log, for two checks of each pose) */
				if (!valid_real_matrix4x3(&object_nodes[node_stack_index]))
				{
					real_matrix4x3 const *validated_root_node_matrix;

					error(_error_silent, "object_compute_node_matrices FAILURE on root node of %s", tag_get_name(object->definition_index));
					error(
						_error_silent,
						"  object: pos %f %f %f, fwd %f %f %f, up %f %f %f",
						object->object.position.x,
						object->object.position.y,
						object->object.position.z,
						object->object.forward.i,
						object->object.forward.j,
						object->object.forward.k,
						object->object.up.i,
						object->object.up.j,
						object->object.up.k);

					if (object_definition->object.physics.index!=NONE)
					{
						struct physics_definition *physics_definition= physics_definition_get(object_definition->object.physics.index);
						error(
							_error_silent,
							"  center-of-mass translation %f %f %f",
							-physics_definition->center_of_mass.x,
							-physics_definition->center_of_mass.y,
							-physics_definition->center_of_mass.z);
					}
					error(
						_error_silent,
						"  origin-offset %f %f %f",
						object_definition->object.origin_offset.x,
						object_definition->object.origin_offset.y,
						object_definition->object.origin_offset.z);

					if (object_node_matrix)
					{
						error(
							_error_silent,
							"  parent-node matrix fwd  %f %f %f",
							object_node_matrix->forward.i,
							object_node_matrix->forward.j,
							object_node_matrix->forward.k);
						error(
							_error_silent,
							"                     left %f %f %f",
							object_node_matrix->left.i,
							object_node_matrix->left.j,
							object_node_matrix->left.k);
						error(
							_error_silent,
							"                     up   %f %f %f",
							object_node_matrix->up.i,
							object_node_matrix->up.j,
							object_node_matrix->up.k);
						error(
							_error_silent,
							"                     posn %f %f %f",
							object_node_matrix->position.x,
							object_node_matrix->position.y,
							object_node_matrix->position.z);
						error(_error_silent, "                     scale (jason's ugly secret) %f", object_node_matrix->scale);
					}
					else
					{
						error(_error_silent, "  no parent node");
					}

					error(_error_silent, "");
					error(
						_error_silent,
						"computed matrix fwd  %f %f %f",
						object_nodes[node_stack_index].forward.i,
						object_nodes[node_stack_index].forward.j,
						object_nodes[node_stack_index].forward.k);
					error(
						_error_silent,
						"                left %f %f %f",
						object_nodes[node_stack_index].left.i,
						object_nodes[node_stack_index].left.j,
						object_nodes[node_stack_index].left.k);
					error(
						_error_silent,
						"                up   %f %f %f",
						object_nodes[node_stack_index].up.i,
						object_nodes[node_stack_index].up.j,
						object_nodes[node_stack_index].up.k);
					error(_error_silent, "                posn %f %f %f",
						object_nodes[node_stack_index].position.x,
						object_nodes[node_stack_index].position.y,
						object_nodes[node_stack_index].position.z);
					error(_error_silent, "                scale %f", object_nodes[node_stack_index].scale);

					validated_root_node_matrix = &object_nodes[node_stack_index];
					ocnm_root_matrix_custom(
						"c:\\halo\\SOURCE\\objects\\objects.c",
						2921,
						validated_root_node_matrix,
						"object_compute_node_matrices root node matrix");
				}
#endif
			}
			else
			{
				real_orientation *orientation = &node_orientations[node_stack_index];

#ifdef HALO_N64
				/* (the orientation's matrix not stored in the node's place to be
				read back by the multiply: the same numbers, matrix_math.c; the
				parent, posed before its children, is another node) */
				match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 2929, node->parent_node_index!=NONE);
				matrix4x3_multiply_orientation(
					&object_nodes[node->parent_node_index],
					orientation,
					&object_nodes[node_stack_index]);
#else
				matrix4x3_from_orientation(&object_nodes[node_stack_index], orientation);
				match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 2929, node->parent_node_index!=NONE);
				matrix4x3_multiply(
					&object_nodes[node->parent_node_index],
					&object_nodes[node_stack_index],
					&object_nodes[node_stack_index]);
#endif
			}

#ifndef HALO_N64
			if (node_stack_index==0)
			{
				real_matrix4x3 *final_matrix = &object_nodes[node_stack_index];
				if (!valid_real_matrix4x3(final_matrix))
				{
					char *name2 = tag_get_name(object->definition_index);
					char *string = name2;
					match_assert_valid_real_matrix4x3_internal("c:\\halo\\SOURCE\\objects\\objects.c", 2935, final_matrix, string);
				}
			}
#endif

#ifdef HALO_N64
			if (n64_pose_nodes < model->nodes.count)
			{
				/* (the next of the few that are asked for: each comes after its
				parent, n64_object_node_asked) */
				while (node_index < n64_pose_nodes && !(n64_pose_chain & FLAG(node_index)))
					node_index++;
				if (node_index >= n64_pose_nodes)
					break;
				node_stack[node_index] = node_index;
				continue;
			}
#endif

			next_sibling_node_index = node->next_sibling_node_index;

			if (next_sibling_node_index!=NONE)
			{
				node_stack[node_count++] = next_sibling_node_index;
			}
			if (node->first_child_node_index!=NONE)
			{
				node_stack[node_count++] = node->first_child_node_index;
			}

			if (node_index==node_count)
			{
				break;
			}
		}
	}
	else
	{
		object_nodes[0].scale = 1.f;
		object_nodes[0].forward = object->object.forward;
		object_nodes[0].up = object->object.up;
		cross_product3d(&object_nodes[0].up, &object_nodes[0].forward, &object_nodes[0].left);
		object_nodes[0].position = object->object.position;
	}

	matrix4x3_transform_point(object_nodes, &object_definition->object.bounding_offset, &object->object.bounding_sphere_center);
	object->object.bounding_sphere_radius = object_definition->object.bounding_radius;
	
	if (object->object.scale > 0.f)
	{
		object->object.bounding_sphere_radius *= object->object.scale;
	}
#ifdef HALO_N64
	n64_object_reach_set(object_index, object);
	if (object->object.type == _object_type_vehicle)
		n64_vehicle_pose_made(object_index, object);
#endif

	return;
}

#undef ocnm_root_matrix_custom
#undef ocnm_root_matrix_internal
#undef ocnm_parent_matrix_custom
#undef ocnm_parent_matrix_internal

static void object_postprocess_node_matrices(
	long object_index)
{
	struct object_datum *object = object_get(object_index);
	struct object_definition *object_definition = object_definition_get(object->definition_index);

	if (object_definition->object.model.index!=NONE &&
		object_definition->object.animation_graph.index != NONE)
	{
#ifdef HALO_N64
		real_matrix4x3 *matrices = (real_matrix4x3 *)N64_OBJECT_BLOCK(object, node_matrices);
#else
		real_matrix4x3 *matrices = (real_matrix4x3 *)object_header_block_get(
				object_index,
				&object->object.node_matrices);
#endif
		object_type_postprocess_node_matrices(object_index, matrices);
	}

	return;
}

static void object_choose_random_change_colors(
	long object_index,
	real_rgb_color *placement_change_colors)
{
	short cc_index;

	struct object_datum *object = object_get(object_index);
	struct object_definition *object_definition = object_definition_get(object->definition_index);

	for (cc_index =0; cc_index<NUMBEROF(object->object.base_change_colors); cc_index++)
	{
		object->object.base_change_colors[cc_index] = placement_change_colors[cc_index];

		if (cc_index<object_definition->object.change_colors.count)
		{
			short permutation_index;

			struct object_change_color_definition *cc = TAG_BLOCK_GET_ELEMENT(
				&object_definition->object.change_colors,
				cc_index,
				struct object_change_color_definition);
			real weight = fmod(
				fabs(
					object->object.position.x*315.89313f +
					object->object.position.y*587.12946f +
					object->object.position.z*744.12415f +
					(real)cc_index*431.12894f
				), 
				1.f);

			for (permutation_index =0; permutation_index<cc->permutations.count; permutation_index++)
			{
				struct object_change_color_permutation *permutation = TAG_BLOCK_GET_ELEMENT(
					&cc->permutations,
					permutation_index,
					struct object_change_color_permutation);
				if (weight<=permutation->weight)
				{
					rgb_colors_interpolate(
						&object->object.base_change_colors[cc_index],
						1,
						&permutation->color_lower_bound,
						&permutation->color_upper_bound,
						fmod(fabs(object->object.position.y) + cc_index*0.71211f, 1.f));
					break;
				}
			}
		}

		object->object.outgoing_change_colors[cc_index].red = PIN(object->object.base_change_colors[cc_index].red, 0.f, 1.f);
		object->object.outgoing_change_colors[cc_index].green = PIN(object->object.base_change_colors[cc_index].green, 0.f, 1.f);
		object->object.outgoing_change_colors[cc_index].blue = PIN(object->object.base_change_colors[cc_index].blue, 0.f, 1.f);
	}

	return;
}

void objects_scripting_detach(
	long parent_object_index,
	long child_object_index)
{
	if (parent_object_index!=NONE &&
		child_object_index!=NONE &&
		object_get(child_object_index)->object.parent_object_index == parent_object_index)
	{
		object_detach(child_object_index);
	}

	return;
}

void object_render_debug(
	long object_index)
{
	struct object_datum *object = object_get(object_index);
	struct object_definition *object_definition = object_definition_get(object->definition_index);

	if (debug_objects_root_node)
	{
		render_debug_matrix(TRUE, object_get_node_matrix(object_index, 0), 0.3f);
	}

	if (debug_objects_names)
	{
		if (object->object.name_index!=NONE)
		{
			real_point3d origin;

			struct scenario_object_name* object_name = TAG_BLOCK_GET_ELEMENT(
				&global_scenario_get()->object_names,
				object->object.name_index,
				struct scenario_object_name);
			object_get_origin(object_index, &origin);
			render_debug_string_at_point(FALSE, &origin, object_name->name, global_real_argb_purple);
		}
	}

	if (debug_objects_position_velocity)
	{
		real_vector3d velocity;
		real_matrix4x3 world_matrix;
		
		char* model_name = strrchr(object_definition->object.model.name, '\\');
		object_get_world_matrix(object_index, &world_matrix);
		object_get_velocities(object_index, &velocity, NULL);

		model_name = model_name ? &model_name[1] : object_definition->object.model.name;
		
		render_debug_string_at_point(0, &world_matrix.position, model_name, global_real_argb_orange);
		render_debug_matrix(TRUE, &world_matrix, object->object.bounding_sphere_radius);
		render_debug_vector(TRUE, &world_matrix.position, &velocity, 1.f, global_real_argb_yellow);
	}

	if (debug_objects_bounding_spheres &&
		(object_definition->object.model.index!=NONE ||object_definition->object.collision_model.index!=NONE))
	{
		const real_argb_color *draw_color = global_real_argb_black;

		// Bounding sphere is colored differently based on a couple factors:
		// Red: Invalid bounding sphere
		// Yellow: Active object
		// Black: Inactive object
		if (object->object.bounding_sphere_radius<=0.f)
		{
			draw_color = global_real_argb_red;
		}
		else
		{
			if (TEST_FLAG(object_header_get(object_index)->flags, _object_header_active_bit))
			{
				draw_color = global_real_argb_yellow;
			}
		}

		render_debug_sphere(
			TRUE,
			&object->object.bounding_sphere_center,
			object->object.bounding_sphere_radius>0.f ? object->object.bounding_sphere_radius : 1.f,
			draw_color);
	}

	if (debug_objects_collision_models)
	{
		struct collision_model_instance collision_model_instance;
		if (collision_model_instance_new(&collision_model_instance, object_index))
		{
			render_debug_collision_model(&collision_model_instance);
		}
	}

	if (debug_objects_physics)
	{
		struct physics_instance physics_instance;
		if (physics_instance_new(&physics_instance, object_index))
		{
			render_debug_physics(&physics_instance);
		}
	}

	if (debug_objects_pathfinding_spheres)
	{
		if (!TEST_FLAG(object->object.flags, _object_invisible_bit) &&
			!TEST_FLAG(object->object.damage_flags, _object_dead_bit))
		{
			if (
				object->object.type != _object_type_machine ||
				TEST_FLAG(((struct machine_definition *)object_definition)->machine.flags, _machine_is_pathfinding_obstacle_bit) &&
				(
					!TEST_FLAG(
						((struct machine_definition *)object_definition)->machine.flags, 
						_machine_is_not_pathfinding_obstacle_when_open_bit
					) ||
					((struct machine_datum *)object)->device.position!=1.f)
				)
			{
				if (object_definition->object.collision_model.index!=NONE)
				{
					real_matrix4x3 world_matrix;
					short sphere_index;

					struct collision_model* collision_model = collision_model_definition_get(
						object_definition->object.collision_model.index);
					
					object_get_world_matrix(object_index, &world_matrix);

					// Render all pathfinding spheres

					for (sphere_index = 0; sphere_index<collision_model->pathfinding_spheres.count; ++sphere_index)
					{
						real_point3d origin;

						struct pathfinding_sphere *pathfinding_sphere = TAG_BLOCK_GET_ELEMENT(
							&collision_model->pathfinding_spheres,
							sphere_index,
							struct pathfinding_sphere);

						if (pathfinding_sphere->node_index!=NONE)
						{
							real_matrix4x3 *node_matrix = object_get_node_matrix(
								object_index,
								pathfinding_sphere->node_index);
							matrix4x3_transform_point(
								node_matrix,
								&pathfinding_sphere->center,
								&origin);
						}
						else
						{
							matrix4x3_transform_point(
								&world_matrix,
								&pathfinding_sphere->center,
								&origin);
						}
						render_debug_sphere(
							TRUE,
							&origin,
							pathfinding_sphere->radius,
							global_real_argb_blue);
					}


					if (collision_model->pathfinding_box.x0<collision_model->pathfinding_box.x1 &&
						collision_model->pathfinding_box.y0<collision_model->pathfinding_box.y1 &&
						collision_model->pathfinding_box.z0<collision_model->pathfinding_box.z1)
					{
						real_point3d line_points[NUMBER_OF_VERTICES_PER_LINE][NUMBER_OF_VERTICES_PER_LINE][NUMBER_OF_VERTICES_PER_LINE];
						short i;
						short j;
						short k;

						for (i = 0; i<NUMBER_OF_VERTICES_PER_LINE; ++i)
						{
							for (j = 0; j<NUMBER_OF_VERTICES_PER_LINE; ++j)
							{
								for (k = 0; k<NUMBER_OF_VERTICES_PER_LINE; ++k)
								{
									line_points[i][j][k].x = collision_model->pathfinding_box.n[i + 0];	// x0 and x1
									line_points[i][j][k].y = collision_model->pathfinding_box.n[j + 2];	// y0 and y1
									line_points[i][j][k].z = collision_model->pathfinding_box.n[k + 4];	// z0 and z1
									matrix4x3_transform_point(
										&world_matrix,
										&line_points[i][j][k],
										&line_points[i][j][k]);
								}
							}
						}


						for (i = 0; i < NUMBER_OF_VERTICES_PER_LINE; i++)
						{
							for (j = 0; j < NUMBER_OF_VERTICES_PER_LINE; j++)
							{
								for (k = 0; k < NUMBER_OF_VERTICES_PER_LINE; k++)
								{
									if (i==0)
									{
										render_debug_line(
											TRUE,
											&line_points[0][j][k],
											&line_points[1][j][k],
											global_real_argb_blue);
									}
										
									if (j==0)
									{
										render_debug_line(
											TRUE,
											&line_points[i][0][k],
											&line_points[i][1][k],
											global_real_argb_blue);
									}

									if (k==0)
									{
										render_debug_line(
											TRUE,
											&line_points[i][j][0],
											&line_points[i][j][1],
											global_real_argb_blue);
									}
								}
							}
						}
					}
				}
			}
		}
	}

	return;
}

static void attachments_new(
	long object_index)
{
	short attachment_num;

	struct object_datum *object = object_get(object_index);
	struct object_definition *object_definition = object_definition_get(object->definition_index);

	for (attachment_num = 0; attachment_num<object_definition->object.attachments.count; attachment_num++)
	{
		struct object_attachment_definition* attachment = TAG_BLOCK_GET_ELEMENT(
			&object_definition->object.attachments,
			attachment_num,
			struct object_attachment_definition);
		short attachment_type = NONE;
		long attachment_index = NONE;

		if (attachment->type.index!=NONE)
		{
			switch (attachment->type.group_tag)
			{
			case LIGHT_DEFINITION_TAG:
				attachment_type = _object_attachment_type_light;
				break;
			case LOOPING_SOUND_DEFINITION_TAG:
				attachment_type = _object_attachment_type_looping_sound;
				break;
			case EFFECT_DEFINITION_TAG:
				attachment_type = _object_attachment_type_effect;
				break;
			case CONTRAIL_DEFINITION_TAG:
				attachment_type = _object_attachment_type_contrail;
				break;
			case PARTICLE_SYSTEM_DEFINITION_TAG:
				attachment_type = _object_attachment_type_particle_system;
				break;
			}
		}

		switch (attachment_type)
		{
		case _object_attachment_type_light:
			attachment_index = light_new(
				attachment->type.index,
				object_index,
				attachment_num,
				attachment->primary_scale_function_reference-1,
				attachment->change_color_reference-1);

			if (attachment_index!=NONE)
			{
				SET_FLAG(object->object.flags, _object_has_attached_lights_bit, TRUE);
			}
			break;
		case _object_attachment_type_looping_sound:
			attachment_index = game_looping_sound_new(
				object_index,
				attachment->type.index,
				attachment->marker_name,
				attachment->primary_scale_function_reference-1);

			if (attachment_index!=NONE)
			{
				SET_FLAG(object->object.flags, _object_has_attached_looping_sounds_bit, TRUE);
			}
			break;
		case _object_attachment_type_effect:
			attachment_index = effect_new_looping(
				attachment->type.index,
				object_index,
				attachment->primary_scale_function_reference-1,
				attachment->secondary_scale_function_reference-1,
				attachment->change_color_reference-1);
			break;
		case _object_attachment_type_contrail:
			attachment_index = contrail_new(attachment->type.index, object_index, attachment_num);
			break;
		case _object_attachment_type_particle_system:
			attachment_index = particle_system_new_attached(attachment->type.index, object_index, attachment_num);
			break;
		}

		object->object.attachment_types[attachment_num] = attachment_type;
		object->object.attachment_indices[attachment_num] = attachment_index;
	}

	return;
}

#ifdef HALO_N64
/* object_disconnect_from_map and object_reconnect_to_map of an object that has
moved already (n64_cluster_partition_move). A projectile goes through both: its
links are made later (n64_projectile_link_later), and its last note must not
outlive the move */
static void n64_object_reconnect_moved(
	long object_index,
	struct location const *location)
{
	struct object_header_datum *header = object_header_get(object_index);
	struct object_datum *object = header->datum;
	struct location bounding_sphere_location;

	if (object->object.parent_object_index != NONE || header->type == _object_type_projectile)
	{
		object_disconnect_from_map(object_index);
		object_reconnect_to_map(object_index, location);
		return;
	}
	n64_object_map_connections += 2;
	n64_object_unlist(object_index);
	if (n64_still_objects[DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) & (NUMBER_OF_N64_STILL_OBJECTS - 1)].object_index == object_index)
		n64_still_objects[DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) & (NUMBER_OF_N64_STILL_OBJECTS - 1)].object_index = NONE;

	if (!location)
	{
		scenario_location_from_point(&bounding_sphere_location, &object->object.bounding_sphere_center);
		if (bounding_sphere_location.cluster_index == NONE)
			scenario_location_from_point(&bounding_sphere_location, &object->object.position);
		location = &bounding_sphere_location;
	}
	if (location->cluster_index != NONE)
	{
		object->object.location = *location;
		header->cluster_index = object->object.location.cluster_index;
	}
	SET_FLAG(object->object.flags, _object_outside_of_map_bit, location->cluster_index == NONE);
	SET_FLAG(header->flags, _object_header_child_bit, FALSE);
	/* (the projectiles that moved before it come before it in the lists) */
	if (!TEST_FLAG(object->object.flags, _object_has_collision_model_bit))
		n64_projectile_links_make();
	n64_cluster_partition_move(
		TEST_FLAG(object->object.flags, _object_has_collision_model_bit) ?
			&collideable_object_cluster_partition :
			&noncollideable_object_cluster_partition,
		object_index,
		&object->object.first_cluster_reference_index,
		&object->object.bounding_sphere_center,
		object->object.bounding_sphere_radius,
		&object->object.location);

	if (TEST_FLAG(header->flags, _object_header_automatically_deactivate_bit))
	{
		object_deactivate(object_index);
		if (header->cluster_index != NONE && BIT_VECTOR_TEST_FLAG(players_get_combined_pvs(), header->cluster_index))
			object_activate(object_index);
		else if (TEST_FLAG(object->object.flags, _object_deleted_when_deactivated_bit))
		{
			/* (as the reconnect does it: between its two ends) */
			SET_FLAG(object->object.flags, _object_connected_to_map_bit, FALSE);
			SET_FLAG(header->flags, _object_header_connected_to_map_bit, FALSE);
			object_delete(object_index);
		}
	}
	SET_FLAG(object->object.flags, _object_connected_to_map_bit, TRUE);
	SET_FLAG(header->flags, _object_header_connected_to_map_bit, TRUE);

	return;
}
#endif

void object_set_position(
	long object_index,
	real_point3d const *position,
	real_vector3d const *forward,
	real_vector3d const *up)
{
	struct object_datum *object = object_get(object_index);

#ifndef HALO_N64
	object_disconnect_from_map(object_index);
#endif

	if (position)
	{
		object->object.position = *position;
	}

	if (forward)
	{
		object->object.forward = *forward;
		if (up)
		{
			object->object.up = *up;
		}
		else
		{
			real_vector3d right = {forward->j, -forward->i, 0.f};
			if (normalize3d(&right)==0.f)
			{
				right.i = 1.f;
				right.k = 0.f;
				right.j = 0.f;
			}
			cross_product3d(&right, forward, &object->object.up);
		}
	}

	object_compute_node_matrices(object_index);
#ifdef HALO_N64
	n64_object_reconnect_moved(object_index, NULL);
#else
	object_reconnect_to_map(object_index, NULL);
#endif

	return;
}

#ifdef HALO_N64
/* Projectiles that lie in one cluster, away from its portals: where they
were (object_reconnect_to_map's sphere) when the distance to the portals was
measured. */
static struct n64_clustered_projectile
{
	long object_index;
	long cluster_index;
	real_point3d center;
	real portal_distance;
} n64_clustered_projectiles[32];

static void n64_clustered_projectiles_forget(
	void)
{
	csmemset(n64_clustered_projectiles, NONE, sizeof(n64_clustered_projectiles));

	return;
}

/* the links of a projectile: without the portal walk while it is away from the
portals, and without new references while its clusters stay the same */
static void n64_projectile_link_make(
	struct n64_projectile_link const *link)
{
	long const object_index = link->object_index;
	struct object_datum *object = object_get(object_index);
	struct n64_clustered_projectile *clustered = &n64_clustered_projectiles[
		DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) % NUMBEROF(n64_clustered_projectiles)];
	struct location location;
	short cluster_indices[8];
	short cluster_count = 1;
	boolean away_from_portals = FALSE;

	location.leaf_index = NONE;
	location.cluster_index = link->cluster_index;
	if (object->object.first_cluster_reference_index != NONE && link->cluster_index != NONE && link->radius > 0.f)
	{
		cluster_indices[0] = link->cluster_index;
		if (clustered->object_index == object_index &&
			clustered->cluster_index == link->cluster_index)
		{
			real const reach = clustered->portal_distance - link->radius;

			away_from_portals = reach > 0.f && distance_squared3d(&link->center, &clustered->center) < reach*reach;
		}
		if (!away_from_portals)
		{
			clustered->object_index = object_index;
			clustered->cluster_index = link->cluster_index;
			clustered->center = link->center;
			/* (less a margin for the rounding of the distances) */
			clustered->portal_distance = n64_cluster_portal_distance(link->cluster_index, &link->center, link->radius) - 0.0078125f;
			if (clustered->portal_distance <= link->radius)
			{
				cluster_count = structure_clusters_in_sphere(
					link->cluster_index,
					&link->center,
					link->radius,
					NUMBEROF(cluster_indices),
					cluster_indices);
			}
		}
		if (cluster_count <= NUMBEROF(cluster_indices) &&
			n64_cluster_partition_reconnect_in_place(
				&noncollideable_object_cluster_partition,
				object_index,
				object->object.first_cluster_reference_index,
				cluster_indices,
				cluster_count))
		{
			return;
		}
	}
	cluster_partition_disconnect(
		&noncollideable_object_cluster_partition,
		object_index,
		&object->object.first_cluster_reference_index);
	cluster_partition_reconnect(
		&noncollideable_object_cluster_partition,
		object_index,
		&object->object.first_cluster_reference_index,
		&link->center,
		link->radius,
		&location);

	return;
}

/* the links that objects_in_sphere needs: it leaves out an object whose bounding
sphere this one does not reach, wherever it is linked */
static void n64_projectile_links_make_in_sphere(
	real_point3d const *center,
	real radius)
{
	short note;

	for (note = 0; note < n64_projectile_link_note_count; note++)
	{
		struct n64_projectile_link *link = &n64_projectile_links[n64_projectile_link_notes[note]];

		if (link->object_index != NONE && link->note == note)
		{
			struct object_datum const *object = object_get(link->object_index);

			if (point_in_sphere(center, &object->object.bounding_sphere_center, object->object.bounding_sphere_radius + radius))
			{
				n64_projectile_link_make(link);
				link->made = TRUE;
			}
		}
	}

	return;
}

void n64_projectile_links_make(
	void)
{
	short note;

	for (note = 0; note < n64_projectile_link_note_count; note++)
	{
		struct n64_projectile_link *link = &n64_projectile_links[n64_projectile_link_notes[note]];

		if (link->object_index != NONE && link->note == note)
		{
			n64_projectile_link_make(link);
			link->object_index = NONE;
		}
	}
	n64_projectile_link_note_count = 0;
	n64_projectile_links_waiting = 0;

	return;
}

/* object_translate for a projectile that is in the clusters' lists:
object_disconnect_from_map and object_reconnect_to_map, its links later.
FALSE, and nothing changed: translate it as before. */
static boolean n64_projectile_translate_in_clusters(
	long object_index,
	real_point3d const *new_position,
	struct location const *new_location)
{
	struct object_header_datum *header = object_header_get(object_index);
	struct object_datum *object = header->datum;

	/* (a bullet or a plasma bolt is in no cluster's list:
	n64_object_unpartitioned) */
	if ((object->object.first_cluster_reference_index == NONE &&
			!n64_projectile_link_find(object_index, object_index)) ||
		!new_location ||
		new_location->cluster_index == NONE ||
		object->object.parent_object_index != NONE ||
		TEST_FLAG(object->object.flags, _object_has_collision_model_bit) ||
		!TEST_FLAG(object->object.flags, _object_connected_to_map_bit))
	{
		return FALSE;
	}

	n64_object_map_connections += 2;
	object->object.position = *new_position;
	object->object.location = *new_location;
	header->cluster_index = object->object.location.cluster_index;
	SET_FLAG(object->object.flags, _object_outside_of_map_bit, FALSE);
	n64_projectile_link_later(object_index, object);
	if (TEST_FLAG(header->flags, _object_header_automatically_deactivate_bit))
	{
		object_deactivate(object_index);
		if (BIT_VECTOR_TEST_FLAG(players_get_combined_pvs(), header->cluster_index))
			object_activate(object_index);
		else if (TEST_FLAG(object->object.flags, _object_deleted_when_deactivated_bit))
			object_delete(object_index);
	}

	return TRUE;
}
#endif

void object_translate(
	long object_index,
	real_point3d const *new_position,
	struct location const *new_location)
{
	struct object_datum *object = object_get(object_index);

	match_assert_valid_real_point3d(
		"c:\\halo\\SOURCE\\objects\\objects.c",
		562, 
		new_position);

#ifdef HALO_N64
	if (object->object.type == _object_type_projectile &&
		n64_projectile_translate_in_clusters(object_index, new_position, new_location))
	{
		return;
	}
	object->object.position = *new_position;
	n64_object_reconnect_moved(object_index, new_location);
#else
	object_disconnect_from_map(object_index);
	object->object.position = *new_position;
	object_reconnect_to_map(object_index, new_location);
#endif

	return;
}

long object_new(
	struct object_placement_data *data)
{
	long object_index = NONE;
	long definition_index = data->definition_index;
#ifdef HALO_N64_CUSTOM_MAPS
	boolean lacked_room = FALSE;
#endif

	match_assert_valid_real_point3d("c:\\halo\\SOURCE\\objects\\objects.c", 618, &data->position)
	match_assert_valid_real_vector3d_axes2("c:\\halo\\SOURCE\\objects\\objects.c", 619, &data->forward, &data->up);
	match_assert_valid_real_vector3d("c:\\halo\\SOURCE\\objects\\objects.c", 620, &data->angular_velocity);
	match_assert_valid_real_vector3d("c:\\halo\\SOURCE\\objects\\objects.c", 621, &data->translational_velocity);

	if (game_engine_running() && definition_index!=NONE
#ifdef HALO_LINUX
		/* (the host's object, which the host made as the game type has it) */
		&& !network_objects_creating_host_object()
#endif
		)
	{
		definition_index = game_engine_remap_object_definition(definition_index);
	}

	if (definition_index!=NONE)
	{
		struct object_definition *object_definition = object_definition_get(definition_index);
		struct object_type_definition *type_definition = object_type_definition_get(object_definition->object.type);

#ifdef HALO_LINUX
		object_index = object_header_new(object_header_data, network_objects_new_object_index(),
			type_definition->game_datum_size);
#else
		object_index = object_header_new(object_header_data, NONE, type_definition->game_datum_size);
#endif
#ifdef HALO_N64_CUSTOM_MAPS
		if (object_index == NONE)
			lacked_room = TRUE;
#endif

		if (object_index!=NONE)
		{
			short node_count;

			struct object_header_datum *object_header = object_header_get(object_index);
			struct object_datum *object = object_get(object_index);
			boolean success = TRUE;

			SET_FLAG(object_header->flags, _object_header_being_created_bit, TRUE);
#ifdef HALO_N64
			n64_object_mark_header(object_index);
#endif
			SET_FLAG(object_header->flags, _object_header_automatically_deactivate_bit, TRUE);

			object_header->type = object_definition->object.type;
#ifdef HALO_N64
			n64_objects_of_type[object_header->type][DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) >> 5] |=
				1UL << (DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) & 31);
			N64_OBJECT_REACH(object_index) = N64_OBJECT_REACH_UNKNOWN;
			n64_object_unlist(object_index);
#endif
			object->definition_index = definition_index;
			object->object.type = object_definition->object.type;
			
			object_type_adjust_placement(object_index, data);
			
			object->object.position = data->position;
			object->object.forward = data->forward;
			object->object.up = data->up;
			object->object.translational_velocity = data->translational_velocity;
			object->object.angular_velocity = data->angular_velocity;
			
			// Preserve the January inline schedule without emitting a point_from_line3d COMDAT.
			{
				real_point3d const *p = &object->object.position;
				real_vector3d const *v = &object->object.up;
				real t = data->height;
				real_point3d *result = &object->object.position;
				real height = t;

				result->x = (v->i*height) + p->x;
				result->y = (v->j*height) + p->y;
				result->z = (v->k*height) + p->z;
			}

			SET_FLAG(object->object.flags, _object_mirrored_bit, TEST_FLAG(data->flags, _new_object_mirrored_bit));

			object->object.location.cluster_index = NONE;
			object_header->cluster_index = NONE;

			object->object.magic_number = global_object_marker-1;
			object->object.umbrella_shield_object_index = NONE;
			object->object.first_cluster_reference_index = NONE;
			object->object.animation.state.index = NONE;
			object->object.animation.animation_graph_index = object_definition->object.animation_graph.index;
			object->object.cached_render_state_index = NONE;
			object->object.parent_object_index = NONE;
			object->object.next_object_index = NONE;
			object->object.first_child_object_index = NONE;
			object->object.name_index = NONE;
			object->object.shield_damage_decay_timer = NONE;
			object->object.body_damage_decay_timer = NONE;

			if (TEST_FLAG(object_definition->object.flags, _object_does_not_cast_shadow_bit))
			{
				SET_FLAG(object->object.flags, _object_shadowless_bit, TRUE);
			}

			SET_FLAG(object->object.flags, _object_has_collision_model_bit, object_definition->object.collision_model.index!=NONE);

			object_set_visibility(object_index, object_definition->object.model.index!=NONE);
			object->object.owner_team_index = data->owner_team_index;
			object->object.owner_player_index = data->owner_player_index;
			object->object.owner_object_index = data->owner_object_index;
			object->object.variant_number = data->variant_number;
			object->object.forced_shader_permutation_index = object_definition->object.forced_shader_permutation_index;

			if (object_definition->object.model.index==NONE)
			{
				node_count =1;
			}
			else
			{
				node_count = model_definition_get(object_definition->object.model.index)->nodes.count;
			}

			if (object_header_block_allocate(
				object_index,
				offsetof(struct object_datum, object.node_matrices),
				sizeof(struct real_matrix4x3) * node_count))
			{
				if (!TEST_FLAG(_object_mask_cannot_interpolate, object_definition->object.type) &&
					(
						!object_header_block_allocate(
							object_index,
							offsetof(struct object_datum, object.node_orientations),
							sizeof(struct real_orientation) * node_count
						) ||
						!object_header_block_allocate(
							object_index,
							offsetof(struct object_datum, object.original_node_orientations),
							sizeof(struct real_orientation) * node_count
						)
					)
				)
				{
					success = FALSE;
#ifdef HALO_N64_CUSTOM_MAPS
					lacked_room = TRUE;
#endif
				}
			}
			else	
			{
				success = FALSE;
#ifdef HALO_N64_CUSTOM_MAPS
				lacked_room = TRUE;
#endif
			}

			// Get the object, we do this so we can verify that we're able to retrieve it in the future
			object = object_get(object_index);

			if (success && object_type_new(object_index))
			{
				boolean original_deleted_when_deactivated = TEST_FLAG(object->object.flags, _object_deleted_when_deactivated_bit);

				if (original_deleted_when_deactivated &&
					TEST_FLAG(data->flags, _new_object_never_automatically_delete_bit))
				{
					SET_FLAG(object->object.flags, _object_deleted_when_deactivated_bit, FALSE);
				}

				object_choose_random_change_colors(object_index, data->change_colors);
				object_choose_random_region_permutations(object_index);
				object_initialize_vitality(object_index, NULL, NULL);
				object_compute_node_matrices(object_index);
				object_reconnect_to_map(object_index, NULL);
				object_postprocess_node_matrices(object_index);
				object_type_export_function_values(object_index);
				object_compute_function_values(object_index);
				object_compute_change_colors(object_index);

				object_create_attachments(object_index);

				// Restore value
				SET_FLAG(object->object.flags, _object_deleted_when_deactivated_bit, original_deleted_when_deactivated);

				if (!TEST_FLAG(object_header->flags, _object_header_active_bit) &&
					TEST_FLAG(object->object.flags, _object_deleted_when_deactivated_bit))
				{
					if (TEST_FLAG(data->flags, _new_object_never_automatically_delete_bit))
					{
						if (object->object.location.cluster_index!=NONE)
						{
							object_delete(object_index);
						}
					}
					else
					{
						object_delete(object_index);
					}
				}
			}
			else
			{
				success = FALSE;
			}

			if (!success)
			{
				object_type_delete(object_index);
				object_header_delete(object_header_data, object_index);
				object_index = NONE;
			}
			else
			{
				if (object_definition->object.creation_effect.index!=NONE)
				{
					effect_new_from_object(
						object_definition->object.creation_effect.index,
						object_index,
						object_index,
						NONE,
						0.f,
						0.f,
						NULL,
						NULL);
				}
			}
		}
	}

	if (object_index==NONE && definition_index!=NONE)
	{
		char string[512];
		sprintf(string, "OUT OF OBJECTS: cannot create %s", tag_name_strip_path(tag_get_name(definition_index)));
		console_printf(FALSE, "%s", string);
		error(_error_log, "%s", string);
	}
#ifdef HALO_N64_CUSTOM_MAPS
	object_new_lacked_room = object_index == NONE && lacked_room;
#endif
	
	return object_index;
}


void object_attach_to_node(
	long parent_object_index,
	long child_object_index,
	short parent_node_index)
{
	long object_index;
	struct object_datum *object;
	void *(*get_object)(
		long,
		unsigned long) = object_get_and_verify_type;
	boolean (*has_node)(
		long,
		short) = object_has_node;
	real_matrix4x3 *(*get_node_matrix)(
		long,
		short) = object_get_node_matrix;

	boolean valid = TRUE;

	for (
		object_index = parent_object_index;
		object_index!=NONE;
		object_index = object->object.parent_object_index)
	{
		object = object_get(object_index);

		if (object_index==child_object_index)
		{
			valid = FALSE;
			break;
		}
	}

	match_vassert(
		"c:\\halo\\SOURCE\\objects\\objects.c",
		1225,
		valid,
		"cannot attach an object to one of its children");

	if (valid)
	{
		real_matrix4x3 inverse_node_matrix;

		struct object_datum *child_object = (struct object_datum *)get_object(child_object_index, _object_mask_all);
		struct object_datum *parent_object = (struct object_datum *)get_object(parent_object_index, _object_mask_all);
		boolean connected_to_map = TEST_FLAG(child_object->object.flags, _object_connected_to_map_bit);

		match_vassert(
			"c:\\halo\\SOURCE\\objects\\objects.c",
			1235,
			has_node(parent_object_index, parent_node_index),
			"object_has_node(parent_object_index, parent_node_index)");

		if (connected_to_map)
		{
			object_disconnect_from_map(child_object_index);
		}
		
		matrix4x3_inverse(get_node_matrix(parent_object_index, parent_node_index), &inverse_node_matrix);
		matrix4x3_transform_point(&inverse_node_matrix, &child_object->object.position, &child_object->object.position);
		matrix4x3_transform_normal(&inverse_node_matrix, &child_object->object.forward, &child_object->object.forward);
		matrix4x3_transform_normal(&inverse_node_matrix, &child_object->object.up, &child_object->object.up);

		child_object->object.parent_object_index = parent_object_index;
		child_object->object.parent_node_index = parent_node_index;
#ifdef HALO_N64
		/* (one that is not connected to the map is not connected again below) */
		n64_object_unlist(child_object_index);
#endif

		if (connected_to_map)
		{
			object_reconnect_to_map(child_object_index, NULL);
		}

		{
			struct object_header_datum *header = object_header_get(child_object_index);
			struct object_datum *deactivated_object = (struct object_datum *)get_object(child_object_index, _object_mask_all);

			if (TEST_FLAG(header->flags, _object_header_active_bit))
			{
				SET_FLAG(header->flags, _object_header_active_bit, FALSE);
			}
		}

		{
			struct object_header_datum *header = object_header_get(child_object_index);
			SET_FLAG(header->flags, _object_header_do_not_update_bit, TRUE);
#ifdef HALO_N64
			n64_object_mark_header(child_object_index);
#endif
		}

		object_compute_node_matrices(child_object_index);
	}
	
	return;
}

boolean object_force_inside_bsp(
	long object_index,
	real_point3d const *known_good_point)
{
	struct collision_result collision;

	struct object_datum *object = object_get(object_index);
	boolean result = FALSE;

	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 2365, global_current_collision_user_depth < MAXIMUM_COLLISION_USER_STACK_DEPTH);
	global_current_collision_users[global_current_collision_user_depth++] = 19;
	
	if (collision_test_line(_collision_test_for_projectiles_flags, known_good_point, &object->object.position, NONE, &collision) ||
		object->object.location.cluster_index==NONE)
	{
		if (collision.location.cluster_index!=NONE)
		{
			object_translate(object_index, &collision.point, &collision.location);
			object_compute_node_matrices(object_index);
			result = TRUE;
		}
	}
	else
	{
		result = TRUE;
	}

	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 2387, global_current_collision_user_depth > 1);
	--global_current_collision_user_depth;

	return result;
}

#ifdef HALO_N64
/* object_force_inside_bsp for a player's (or bot's) shot: the eye to the
muzzle, the shooter left out of the test (the ray starts inside its body:
its collision model, a node at a time, was tested on every shot, and could
only pull the shot back onto its own arm), and the pellets after a shot's
first -- the same muzzle, the same eye -- given the first one's answer
instead of a ray each (a shotgun's 15) */
void n64_force_projectile_inside_bsp(
	long object_index,
	real_point3d const *known_good_point,
	long shooter_index,
	boolean first_of_shot)
{
	static boolean known, moved;
	static real_point3d known_eye, known_origin, point;
	static struct location location;
	struct object_datum *object = object_get(object_index);
	struct collision_result collision;

	if (!first_of_shot && known &&
		!csmemcmp(&known_eye, known_good_point, sizeof(real_point3d)) &&
		!csmemcmp(&known_origin, &object->object.position, sizeof(real_point3d)))
	{
		if (moved)
		{
			object_translate(object_index, &point, &location);
			object_compute_node_matrices(object_index);
		}
		return;
	}
	known = TRUE;
	moved = FALSE;
	known_eye = *known_good_point;
	known_origin = object->object.position;
	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 2365, global_current_collision_user_depth < MAXIMUM_COLLISION_USER_STACK_DEPTH);
	global_current_collision_users[global_current_collision_user_depth++] = 19;
	if (collision_test_line(_collision_test_for_projectiles_flags, known_good_point, &object->object.position,
			shooter_index == NONE ? NONE : object_get_ultimate_parent(shooter_index), &collision) ||
		object->object.location.cluster_index==NONE)
	{
		if (collision.location.cluster_index!=NONE)
		{
			moved = TRUE;
			point = collision.point;
			location = collision.location;
			object_translate(object_index, &point, &location);
			object_compute_node_matrices(object_index);
		}
	}
	--global_current_collision_user_depth;
}

/* An object whose node matrices cannot have changed keeps the ones it has:
no parent, not a unit or projectile (their aiming, suspension and flight
change them), its position, orientation and scale as they were, its
animation (if any) on the same frame and not running by itself, and no
overlays driven by its functions. Items must also be at rest. (Blood
Gulch's 46 scenery objects and the netgame items recomputed theirs every
tick: half the tick.) */
static boolean n64_same_words(
	void const *a,
	void const *b,
	int count)
{
	unsigned long const *x = a, *y = b;

	while (count--)
	{
		if (*x++ != *y++)
			return FALSE;
	}
	return TRUE;
}

/* a vehicle's node matrices come from its place, its animations, its
function values (its overlays), its unit's animation state and aiming,
and its own state (suspension, wheels, turning, speed): with none of them
changed since the last tick (a parked, empty vehicle), they are the same
(two parked warthogs were 2 ms of Blood Gulch's tick) */
/* (measuring, for the object type n64_game.c logs apart: why its objects'
node matrices were computed -- not still, overlays, moved -- and how often
they were not) */
unsigned long n64_unmoved_reasons[4];
extern int n64_stage_type;

/* What a vehicle's pose was last made from (object_compute_node_matrices, and
the vehicle's and the unit's parts of it, vehicles.c and units.c), a place each
for 12 vehicles near the players. (It was one of 8 by the object's number: a
vehicle's gun has the number after its own, so all vehicles had even numbers, 4
places served them all, and two that shared one lost each other's pose.) */
static struct n64_vehicle_pose
{
	long object_index;
	long time; /* (the tick it was last made or asked for) */
	real_point3d position;
	real_vector3d forward, up, translational_velocity;
	real scale;
	long animation_graph_index;
	struct animation_state animation;
	real functions[NUMBER_OF_OUTGOING_OBJECT_FUNCTIONS];
	real_vector3d aiming, looking, seat_acceleration;
	real mouth_aperture;
	struct unit_animation unit_animation;
	short emotion;
	boolean looks;
	real turn, speed, wheel;
	byte suspension[8];
	boolean root_stands; /* (nothing but its place moves its root node: n64_vehicle_root_stands) */
	real_orientation root;
} n64_vehicle_poses[12];

static struct n64_vehicle_pose *n64_vehicle_pose_get(
	long object_index,
	long time,
	boolean make)
{
	struct n64_vehicle_pose *free_pose = NULL;
	short index;

	for (index = 0; index < NUMBEROF(n64_vehicle_poses); index++)
	{
		struct n64_vehicle_pose *pose = &n64_vehicle_poses[index];

		if (pose->object_index == object_index)
			return pose;
		/* (none yet, or its vehicle has not asked for a while: it is gone, or
		far from every player) */
		if (!pose->object_index || pose->time + 8 < time || pose->time > time)
			free_pose = pose;
	}

	return make ? free_pose : NULL;
}

#define N64_ANIMATION_MOVES_ROOT(animation) N64_ANIMATION_MOVES(animation, 1)

/* (whether it looks about, unit_preprocess_node_orientations) */
#define N64_VEHICLE_LOOKS(vehicle) \
	((vehicle)->unit.current_weapon_index != NONE || (vehicle)->unit.player_index != NONE)

/* whether the animations of a vehicle leave its root node alone: those laid
over its pose, all of its graph's, and the one that it plays now */
static boolean n64_vehicle_root_stands(
	struct object_datum const *object)
{
	static struct
	{
		long map_generation;
		long graph_index;
		boolean stands;
	} graphs[8];
	extern long n64_map_generation;
	long const graph_index = object_definition_get(object->definition_index)->object.animation_graph.index;
	struct animation_graph const *graph;
	struct animation const *animation;
	short slot, index;

	if (graph_index == NONE)
		return object->object.animation.animation_graph_index == NONE;
	if (object->object.animation.animation_graph_index != graph_index)
		return FALSE;
	graph = animation_graph_definition_get(graph_index);
	slot = DATUM_INDEX_TO_ABSOLUTE_INDEX(graph_index) & (NUMBEROF(graphs) - 1);
	if (graphs[slot].graph_index != graph_index || graphs[slot].map_generation != n64_map_generation + 1)
	{
		graphs[slot].graph_index = graph_index;
		graphs[slot].map_generation = n64_map_generation + 1;
		graphs[slot].stands = TRUE;
		for (index = 0; index < graph->animations.count; index++)
		{
			animation = TAG_BLOCK_GET_ELEMENT(&graph->animations, index, struct animation);
			if (animation->type != _animation_base && N64_ANIMATION_MOVES_ROOT(animation))
				graphs[slot].stands = FALSE;
		}
	}
	if (!graphs[slot].stands)
		return FALSE;
	if (object->object.animation.state.index == NONE)
		return TRUE;
	animation = TAG_BLOCK_GET_ELEMENT(&graph->animations, object->object.animation.state.index, struct animation);

	return !N64_ANIMATION_MOVES_ROOT(animation) && !TEST_FLAG(animation->flags, _animation_world_relative_bit);
}

/* One thing that a pose is made from, noted or given back. It is assigned, for
csmemcpy of two addresses that the compiler does not know to be whole words is a
call to memcpy, also for four bytes, and a step makes more than a hundred of
them. N64_POSE_BYTES: arrays, and what has gaps between its fields. */
#define N64_POSE_INPUT(noted, input) \
	_Static_assert(__builtin_types_compatible_p(__typeof__(noted), __typeof__(input)), "a pose input's type"); \
	if (give_back) \
		(input) = (noted); \
	else \
		(noted) = (input);
#define N64_POSE_BYTES(noted, input) \
	if (give_back) \
		csmemcpy(&(input), &(noted), sizeof(noted)); \
	else \
		csmemcpy(&(noted), &(input), sizeof(noted));

/* what the pose is made from: noted, or given back to the vehicle (one copy
of the code for all its callers) */
static __attribute__((noinline)) void n64_vehicle_pose_inputs(
	struct n64_vehicle_pose *pose,
	struct vehicle_datum *vehicle,
	boolean give_back)
{
	N64_POSE_INPUT(pose->position, vehicle->object.position)
	N64_POSE_INPUT(pose->forward, vehicle->object.forward)
	N64_POSE_INPUT(pose->up, vehicle->object.up)
	N64_POSE_INPUT(pose->translational_velocity, vehicle->object.translational_velocity)
	N64_POSE_INPUT(pose->scale, vehicle->object.scale)
	N64_POSE_INPUT(pose->animation_graph_index, vehicle->object.animation.animation_graph_index)
	N64_POSE_INPUT(pose->animation, vehicle->object.animation.state)
	N64_POSE_BYTES(pose->functions, vehicle->object.outgoing_function_values)
	N64_POSE_INPUT(pose->aiming, vehicle->unit.aiming_vector)
	N64_POSE_INPUT(pose->looking, vehicle->unit.looking_vector)
	N64_POSE_INPUT(pose->seat_acceleration, vehicle->unit.seat_acceleration)
	N64_POSE_INPUT(pose->mouth_aperture, vehicle->unit.mouth_aperture)
	N64_POSE_BYTES(pose->unit_animation, vehicle->unit.animation)
	N64_POSE_INPUT(pose->emotion, vehicle->unit.override_emotion_animation_index)
	N64_POSE_INPUT(pose->turn, vehicle->vehicle.turn)
	N64_POSE_INPUT(pose->speed, vehicle->vehicle.speed)
	N64_POSE_INPUT(pose->wheel, vehicle->vehicle.wheel)
	N64_POSE_BYTES(pose->suspension, vehicle->vehicle.suspension)

	return;
}

static void n64_vehicle_pose_made(
	long object_index,
	struct object_datum const *object)
{
	struct vehicle_datum const *vehicle = (struct vehicle_datum const *)object;
	long time = game_time_get();
	struct n64_vehicle_pose *pose = n64_vehicle_pose_get(object_index, time, TRUE);

	if (!pose)
		return;
	/* (one in another's hold, or between two animations, moves with that) */
	if (object->object.parent_object_index != NONE || object->object.animation.interpolation_frame_count)
	{
		pose->object_index = 0;
		return;
	}
	pose->object_index = object_index;
	pose->time = time;
	n64_vehicle_pose_inputs(pose, (struct vehicle_datum *)object, FALSE);
	pose->looks = N64_VEHICLE_LOOKS(vehicle);
	if (object_definition_get(object->definition_index)->object.model.index == NONE)
		pose->root_stands = FALSE;
	/* (n64_vehicle_set_position's own: what it stands on is known) */
	else if (n64_vehicle_pose_waits != object_index)
	{
		pose->root_stands = n64_vehicle_root_stands(object);
		pose->root = *(real_orientation const *)N64_OBJECT_BLOCK(object, node_orientations);
	}

	return;
}

extern int n64_half_animation_rate; /* (below) */

/* object_set_position for a vehicle's step (physics_update_new), whose pose
object_update makes at the end of the vehicle's update, once its wheels, its
suspension and its animations have moved on as well. It was made here too, and
most of the time nothing read that one. Here the vehicle gets its root node,
which is all that its place on the map takes, and what the rest of the pose is
made from is kept (n64_vehicle_poses): whatever asks for its nodes before the
end of the update gets the pose that was made here (N64_POSE_ASKED). */
void n64_vehicle_set_position(
	long object_index,
	real_point3d const *position,
	real_vector3d const *forward,
	real_vector3d const *up)
{
	struct object_datum *object = object_get(object_index);
	struct object_definition const *definition = object_definition_get(object->definition_index);
	struct n64_vehicle_pose const *pose = n64_vehicle_pose_get(object_index, game_time_get(), FALSE);
	struct unit_animation const *animation = &((struct vehicle_datum const *)object)->unit.animation;
	real_matrix4x3 *root = (real_matrix4x3 *)N64_OBJECT_BLOCK(object, node_matrices);
	real_matrix4x3 matrix, turn;
	real_point3d center;

	/* (the seat's animations as in the last pose: a pose also notes how the
	seat aims, unit_preprocess_node_orientations) */
	if (!pose || !pose->root_stands || pose->scale != object->object.scale ||
		pose->animation.index != object->object.animation.state.index ||
		object->object.animation.animation_graph_index != definition->object.animation_graph.index ||
		pose->unit_animation.flags != animation->flags ||
		pose->unit_animation.seat_index != animation->seat_index ||
		pose->unit_animation.weapon_index != animation->weapon_index ||
		pose->unit_animation.aiming_screen_index != animation->aiming_screen_index ||
		pose->unit_animation.looking_screen_index != animation->looking_screen_index ||
		pose->unit_animation.aiming_with_euler_screen != animation->aiming_with_euler_screen ||
		pose->unit_animation.looking_with_euler_screen != animation->looking_with_euler_screen ||
		pose->looks != N64_VEHICLE_LOOKS((struct vehicle_datum const *)object) ||
		object->object.parent_object_index != NONE ||
		object->object.animation.interpolation_frame_count ||
		TEST_FLAG(object->object.flags, _object_do_not_recompute_node_matrices_bit) ||
		n64_half_animation_rate)
	{
		object_set_position(object_index, position, forward, up);
		return;
	}
	object_disconnect_from_map(object_index);
	object->object.position = *position;
	object->object.forward = *forward;
	object->object.up = *up;

	/* (object_compute_node_matrices' own sums, for its first node) */
	matrix4x3_rotation_from_vectors(&turn, &object->object.forward, &object->object.up);
	if (TEST_FLAG(object->object.flags, _object_mirrored_bit))
	{
		turn.left.i = -turn.left.i;
		turn.left.j = -turn.left.j;
		turn.left.k = -turn.left.k;
	}
	if (definition->object.physics.index != NONE)
	{
		struct physics_definition const *physics = physics_definition_get(definition->object.physics.index);

		set_real_point3d(&center, -physics->center_of_mass.x, -physics->center_of_mass.y, -physics->center_of_mass.z);
		matrix4x3_translation(&matrix, &center);
		matrix4x3_multiply(&turn, &matrix, &turn);
	}
	matrix4x3_translation(&matrix, &definition->object.origin_offset);
	matrix4x3_multiply(&turn, &matrix, &turn);
	matrix4x3_translation(&matrix, &object->object.position);
	matrix4x3_multiply(&matrix, &turn, root);
	matrix4x3_from_orientation(&matrix, &pose->root);
	matrix4x3_multiply(root, &matrix, root);
	matrix4x3_transform_point(root, &definition->object.bounding_offset, &object->object.bounding_sphere_center);
	object->object.bounding_sphere_radius = definition->object.bounding_radius;
	if (object->object.scale > 0.f)
		object->object.bounding_sphere_radius *= object->object.scale;
	n64_object_reach_set(object_index, object);

	n64_vehicle_pose_waits = object_index;
	n64_vehicle_pose_made(object_index, object);
	object_reconnect_to_map(object_index, NULL);

	return;
}

/* the pose that n64_vehicle_set_position left: from what the vehicle was then */
static void n64_vehicle_pose_make(
	long object_index,
	struct object_datum *object)
{
	struct vehicle_datum *vehicle = (struct vehicle_datum *)object;
	struct n64_vehicle_pose *pose = n64_vehicle_pose_get(object_index, game_time_get(), FALSE);
	struct n64_vehicle_pose now;
	short const interpolation = object->object.animation.interpolation_frame_count;

	n64_vehicle_pose_waits = NONE;
	if (!pose)
		return;
	n64_vehicle_pose_inputs(&now, vehicle, FALSE);
	n64_vehicle_pose_inputs(pose, vehicle, TRUE);
	object->object.animation.interpolation_frame_count = 0;

	object_compute_node_matrices(object_index);

	n64_vehicle_pose_inputs(&now, vehicle, TRUE);
	object->object.animation.interpolation_frame_count = interpolation;

	return;
}

/* what a rider's pose is made from, its own: noted, or given back to it */
static __attribute__((noinline)) void n64_rider_pose_inputs(
	struct n64_rider_pose *pose,
	struct unit_datum *unit,
	boolean give_back)
{
	N64_POSE_INPUT(pose->position, unit->object.position)
	N64_POSE_INPUT(pose->forward, unit->object.forward)
	N64_POSE_INPUT(pose->up, unit->object.up)
	N64_POSE_INPUT(pose->scale, unit->object.scale)
	N64_POSE_INPUT(pose->animation, unit->object.animation)
	N64_POSE_INPUT(pose->player_index, unit->unit.player_index)
	N64_POSE_INPUT(pose->current_weapon_index, unit->unit.current_weapon_index)
	N64_POSE_INPUT(pose->emotion, unit->unit.override_emotion_animation_index)
	N64_POSE_INPUT(pose->aiming, unit->unit.aiming_vector)
	N64_POSE_INPUT(pose->looking, unit->unit.looking_vector)
	N64_POSE_INPUT(pose->seat_acceleration, unit->unit.seat_acceleration)
	N64_POSE_INPUT(pose->mouth_aperture, unit->unit.mouth_aperture)
	N64_POSE_BYTES(pose->unit_animation, unit->unit.animation)
#undef N64_POSE_BYTES
#undef N64_POSE_INPUT

	return;
}

/* a bot in a seat, with nothing in its hands or on it: its root node now, the
rest when it is asked for. FALSE: another object, or no place; its pose is made
at once then */
static boolean n64_rider_pose_later(
	long object_index,
	struct object_datum *object,
	struct object_definition const *object_definition)
{
	struct unit_datum *unit = (struct unit_datum *)object;
	struct n64_rider_pose *pose = NULL;
	short index;

#ifdef HALO_N64_CAMPAIGN
	return FALSE;
#endif
	if (object->object.type != _object_type_biped ||
		object->object.parent_object_index == NONE ||
		object->object.first_child_object_index != NONE ||
		unit->unit.player_index == NONE ||
		player_get(unit->unit.player_index)->local_player_index != NONE ||
		TEST_FLAG(object->object.flags, _object_animates_automatically_bit) ||
		object_definition->object.model.index == NONE ||
		object_definition->object.animation_graph.index == NONE ||
		/* (these go by the time and by the functions) */
		animation_graph_definition_get(object_definition->object.animation_graph.index)->object_overlays.count)
	{
		return FALSE;
	}
	for (index = 0; index < NUMBEROF(n64_rider_poses); index++)
	{
		if (!(n64_rider_poses_wait & FLAG(index)) || n64_rider_poses[index].object_index == object_index ||
			/* (its rider is gone) */
			!object_try_and_get(n64_rider_poses[index].object_index))
		{
			pose = &n64_rider_poses[index];
			if (pose->object_index == object_index)
				break;
		}
	}
	if (!pose)
		return FALSE;

	/* (the vehicle's node first: its own pose, should that wait, is made whole) */
	pose->object_index = object_index;
	pose->parent_matrix = *object_get_node_matrix(object->object.parent_object_index, object->object.parent_node_index);
	pose->hand_count = 0;
	pose->nodes = FLAG(0);

	n64_pose_nodes = 1;
	object_compute_node_matrices(object_index);
	n64_pose_nodes = MAXIMUM_NODES_PER_MODEL;

	n64_rider_pose_inputs(pose, unit, FALSE);
	n64_rider_poses_wait |= FLAG(pose - n64_rider_poses);
	n64_object_poses_wait = TRUE;

	return TRUE;
}

/* the pose that n64_rider_pose_later left, or its first nodes: from what the
rider and its vehicle were then, but for the vehicle's place, where nothing else
moves */
static void n64_rider_pose_make(
	struct n64_rider_pose *pose,
	struct object_datum *object,
	short node_count)
{
	struct n64_rider_pose now;
	real_matrix4x3 *parent_node = object_get_node_matrix(object->object.parent_object_index, object->object.parent_node_index);
	real_matrix4x3 const parent_matrix = *parent_node;
	real_point3d const center = object->object.bounding_sphere_center;
	real const radius = object->object.bounding_sphere_radius;

	n64_rider_pose_inputs(&now, (struct unit_datum *)object, FALSE);
	n64_rider_pose_inputs(pose, (struct unit_datum *)object, TRUE);
	*parent_node = pose->parent_matrix;

	n64_rider_pose_late = TRUE;
	n64_pose_nodes = node_count;
	object_compute_node_matrices(pose->object_index);
	n64_pose_nodes = MAXIMUM_NODES_PER_MODEL;
	n64_rider_pose_late = FALSE;

	*parent_node = parent_matrix;
	n64_rider_pose_inputs(&now, (struct unit_datum *)object, TRUE);
	object->object.bounding_sphere_center = center;
	object->object.bounding_sphere_radius = radius;
	n64_object_reach_set(pose->object_index, object);

	return;
}

static void n64_rider_pose_asked(
	long object_index,
	struct object_datum *object)
{
	struct n64_rider_pose *pose = n64_rider_pose_get(object_index);
	short index;

	if (!pose)
		return;
	n64_rider_poses_wait &= ~FLAG(pose - n64_rider_poses);
	n64_rider_pose_make(pose, object, MAXIMUM_NODES_PER_MODEL);
	for (index = 0; index < pose->hand_count; index++)
	{
		struct model_marker_instance const *grip = pose->hands[index].grip.instance;
		struct object_marker hand_marker;
		real_matrix4x3 grip_matrix;

		/* (as model_get_marker_by_name has them) */
		hand_marker.node_index = pose->hands[index].hand.instance->node_index;
		matrix4x3_from_point_and_quaternion(&hand_marker.node_matrix,
			&pose->hands[index].hand.instance->translation, &pose->hands[index].hand.instance->rotation);
		matrix4x3_from_point_and_quaternion(&grip_matrix, &grip->translation, &grip->rotation);
		matrix4x3_multiply(&pose->hands[index].grip_node, &grip_matrix, &grip_matrix);
		object_hand_to_grip(object_index, &hand_marker, &grip_matrix,
			(real_matrix4x3 *)N64_OBJECT_BLOCK(object, node_matrices));
	}

	return;
}

/* one node of an object is asked for. Of a rider whose pose waits, only that
one and those that it hangs on are made, where they are among the first few and
no hand's: each of its enemies looks where its body is, and the rest still
waits */
void n64_object_node_asked(
	long object_index,
	short node_index)
{
	struct object_datum *object = object_get(object_index);
	struct n64_rider_pose *pose = N64_RIDER_POSES_WAIT ? n64_rider_pose_get(object_index) : NULL;

	if (pose && node_index < 8)
	{
		struct tag_block const *model_nodes = &model_definition_get(
			object_definition_get(object->definition_index)->object.model.index)->nodes;
		unsigned long chain = FLAG(node_index), hands = 0;
		short node, next, index;

		if (pose->nodes & FLAG(node_index))
			return;
		for (index = 0; index < pose->hand_count; index++)
		{
			for (node = pose->hands[index].hand.instance->node_index, next = 0; next < 3 && node != NONE; next++)
			{
				if (node < 32)
					hands |= FLAG(node);
				node = TAG_BLOCK_GET_ELEMENT(model_nodes, node, struct model_node)->parent_node_index;
			}
		}
		for (node = node_index; node > 0; node = next)
		{
			next = TAG_BLOCK_GET_ELEMENT(model_nodes, node, struct model_node)->parent_node_index;
			if (next >= node || next == NONE)
				break;
			chain |= FLAG(next);
		}
		if (!node && !(chain & hands))
		{
			n64_pose_chain = chain;
			n64_rider_pose_make(pose, object, node_index + 1);
			pose->nodes |= chain;
			return;
		}
	}
	N64_POSE_ASKED(object_index, object);

	return;
}

/* (before the game's state is saved: this table is no part of it) */
void n64_rider_poses_make(
	void)
{
	short index;

	for (index = 0; index < NUMBEROF(n64_rider_poses); index++)
	{
		if ((N64_RIDER_POSES_WAIT & FLAG(index)) && object_try_and_get(n64_rider_poses[index].object_index))
			n64_rider_pose_asked(n64_rider_poses[index].object_index, object_get(n64_rider_poses[index].object_index));
	}

	return;
}

/* the first marker of that name that an object shows (model_get_marker_by_name's
first), or NULL; searched for once */
static struct model_marker_instance const *n64_marker_find(
	struct n64_marker_found *found,
	struct object_datum const *object,
	char const *name)
{
	long const model_index = object_definition_get(object->definition_index)->object.model.index;
	byte const *region_permutations = object->object.region_permutations;
	short marker_index, index;

	if (found->name == name && found->model_index == model_index &&
		region_permutations[found->instance->region_index] == found->instance->permutation_index)
	{
		return found->instance;
	}
	found->name = NULL;
	marker_index = model_find_marker(model_index, name);
	if (marker_index != NONE)
	{
		struct model_marker const *marker = TAG_BLOCK_GET_ELEMENT(
			&model_definition_get(model_index)->markers, marker_index, struct model_marker);

		for (index = 0; index < marker->instances.count; index++)
		{
			struct model_marker_instance const *instance = TAG_BLOCK_GET_ELEMENT(
				&marker->instances, index, struct model_marker_instance);

			if (region_permutations[instance->region_index] == instance->permutation_index)
			{
				/* (a later one is the first only until a region changes) */
				found->name = index == 0 ? name : NULL;
				found->model_index = model_index;
				found->instance = instance;
				return instance;
			}
		}
	}

	return NULL;
}

/* a hand of a rider whose pose waits: where it goes, noted for that pose.
FALSE: no such rider, or a hand that is not kept; its pose is made then */
static boolean n64_rider_hand_later(
	long hand_object_index,
	char *hand_marker_name,
	long grip_object_index,
	char *grip_marker_name)
{
	struct n64_rider_pose *pose = n64_rider_pose_get(hand_object_index);
	struct object_datum const *grip_object = object_get(grip_object_index);
	struct model_marker_instance const *grip;

	if (!pose)
		return FALSE;
	/* (an empty name means the root node: object_get_marker_by_name) */
	if (pose->hand_count == NUMBER_OF_N64_RIDER_HANDS || TEST_FLAG(grip_object->object.flags, _object_mirrored_bit) ||
		!hand_marker_name[0] || !grip_marker_name[0])
	{
		n64_rider_pose_asked(hand_object_index, object_get(hand_object_index));
		return FALSE;
	}
	if (n64_marker_find(&pose->hands[pose->hand_count].hand, object_get(hand_object_index), hand_marker_name) &&
		(grip = n64_marker_find(&pose->hands[pose->hand_count].grip, grip_object, grip_marker_name)) != NULL)
	{
		pose->hands[pose->hand_count].grip_node = *object_get_node_matrix(grip_object_index, grip->node_index);
		pose->hand_count++;
		/* (it may move a node that was asked for before it) */
		pose->nodes = FLAG(0);
	}

	return TRUE;
}

/* whether a part of it moves with the time alone */
static boolean n64_vehicle_pose_runs(
	struct object_datum const *object)
{
	struct object_definition const *definition = object_definition_get(object->definition_index);
	struct animation_graph *graph;
	short index;

	if (object->object.animation.animation_graph_index != NONE &&
		TEST_FLAG(object->object.flags, _object_animates_automatically_bit))
	{
		return TRUE;
	}
	if (definition->object.animation_graph.index == NONE)
		return FALSE;
	graph = animation_graph_definition_get(definition->object.animation_graph.index);
	for (index = 0; index < graph->object_overlays.count; index++)
	{
		struct animation_graph_object_overlay const *overlay = TAG_BLOCK_GET_ELEMENT(
			&graph->object_overlays, index, struct animation_graph_object_overlay);

		if (overlay->animation_index != NONE && overlay->mode == _object_overlay_mode_scale &&
			overlay->function_index < definition->object.functions.count &&
			object->object.outgoing_function_values[overlay->function_index] != 0.f)
		{
			return TRUE;
		}
	}

	return FALSE;
}

/* whether the animation that an object plays looks the same in each of its
frames: it moves no node (a parked vehicle's plays on all the time) */
static boolean n64_animation_stands(
	struct object_datum const *object)
{
	struct animation const *animation;

	if (object->object.animation.animation_graph_index == NONE || object->object.animation.state.index == NONE)
		return TRUE;
	animation = TAG_BLOCK_GET_ELEMENT(
		&animation_graph_definition_get(object->object.animation.animation_graph_index)->animations,
		object->object.animation.state.index,
		struct animation);

	return !(animation->nodes_with_translation_flags[0] | animation->nodes_with_translation_flags[1] |
		animation->nodes_with_rotation_flags[0] | animation->nodes_with_rotation_flags[1] |
		animation->nodes_with_scale_flags[0] | animation->nodes_with_scale_flags[1]);
}

static boolean n64_vehicle_unmoved(
	long object_index,
	struct object_datum *object)
{
	struct vehicle_datum const *vehicle = (struct vehicle_datum const *)object;
	long time = game_time_get();
	struct n64_vehicle_pose *pose = n64_vehicle_pose_get(object_index, time, FALSE);

	/* (or it waits, n64_vehicle_set_position) */
	if (!pose || n64_vehicle_pose_waits == object_index)
		return FALSE;
	pose->time = time;

	return object->object.parent_object_index == NONE && !object->object.animation.interpolation_frame_count &&
		!csmemcmp(&pose->position, &object->object.position, sizeof(real_point3d)) &&
		!csmemcmp(&pose->forward, &object->object.forward, sizeof(real_vector3d)) &&
		!csmemcmp(&pose->up, &object->object.up, sizeof(real_vector3d)) &&
		!csmemcmp(&pose->translational_velocity, &object->object.translational_velocity, sizeof(real_vector3d)) &&
		pose->scale == object->object.scale &&
		pose->animation_graph_index == object->object.animation.animation_graph_index &&
		pose->animation.index == object->object.animation.state.index &&
		(pose->animation.frame_index == object->object.animation.state.frame_index || n64_animation_stands(object)) &&
		!csmemcmp(pose->functions, object->object.outgoing_function_values, sizeof(pose->functions)) &&
		/* (without a screen to aim or to look with, nothing reads these two) */
		(vehicle->unit.animation.aiming_screen_index == NONE ||
			!csmemcmp(&pose->aiming, &vehicle->unit.aiming_vector, sizeof(real_vector3d))) &&
		(vehicle->unit.animation.looking_screen_index == NONE ||
			!csmemcmp(&pose->looking, &vehicle->unit.looking_vector, sizeof(real_vector3d))) &&
		!csmemcmp(&pose->seat_acceleration, &vehicle->unit.seat_acceleration, sizeof(real_vector3d)) &&
		pose->mouth_aperture == vehicle->unit.mouth_aperture &&
		!csmemcmp(&pose->unit_animation, &vehicle->unit.animation, sizeof(struct unit_animation)) &&
		pose->emotion == vehicle->unit.override_emotion_animation_index &&
		pose->looks == N64_VEHICLE_LOOKS(vehicle) &&
		pose->turn == vehicle->vehicle.turn &&
		pose->speed == vehicle->vehicle.speed &&
		pose->wheel == vehicle->vehicle.wheel &&
		!csmemcmp(pose->suspension, vehicle->vehicle.suspension, sizeof(pose->suspension)) &&
		!n64_vehicle_pose_runs(object);
}

/* a biped no player controls (Firefight's Covenant) far from every local
player poses every other tick, staggered: at that distance 15 poses a
second look the same, and its hits are tested against a pose a tick old */
#ifdef HALO_N64_CAMPAIGN
/* (the campaign's: its fights are near, five or six Covenant within 15 units
were all posed every tick, ~5 ms of a fight's tick; 8 to 15 units off, 15
poses a second look the same) */
#define N64_FAR_BIPED_DISTANCE 8.f
#else
#define N64_FAR_BIPED_DISTANCE 15.f
#endif

extern boolean n64_object_recently_seen(long object_index);

/* Settings: ANIMATIONS HALF RATE (n64_half_animation_rate, n64_menu.c).
A parentless biped's, vehicle's, scenery's or device's pose is made on its
every other tick only (staggered), and the rules below count their turns on
a clock that runs at half speed on those ticks: what was every tick is every
other, what was every other (three or four views, unseen AI) every fourth,
a bot's every second or third every fourth or sixth. Attached objects (held
weapons, riders) still follow their parent's pose every tick; projectiles
and items keep the full rate (their pose is their flight) */
extern int n64_half_animation_rate;

#define N64_HALF_RATE_TYPES (_object_mask_unit | _object_mask_scenery | _object_mask_device)

static long n64_pose_clock(
	long object_index)
{
	long time = game_time_get();

	if (n64_half_animation_rate)
	{
		long index = DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index);

		time = ((time + index) >> 1) - index;
	}
	return time;
}

/* an AI's biped far from every player or in no view (the last frames):
its pose (node matrices) and function values every other tick, staggered
-- a jackal's shield functions and longer skeleton made it the dearest */
static boolean n64_far_ai_biped(
	long object_index,
	struct object_datum *object)
{
	struct unit_datum *unit = (struct unit_datum *)object;
	short local_player_index;
	extern int n64_view_total;

	/* a bot's pose at its own rate (port/n64/game/n64_bots.c
	n64_bot_pose_interval: the count's -- every other tick with 4 to 6 bots,
	every third past -- near and in view or firing, less often far or in no
	view), staggered */
	if (unit->unit.player_index != NONE && player_get(unit->unit.player_index)->local_player_index == NONE &&
		object->object.parent_object_index == NONE)
	{
		extern int n64_bot_pose_interval(long unit_index);
		int interval = n64_bot_pose_interval(object_index);

		return interval > 1 &&
			((n64_pose_clock(object_index) + DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index)) % interval) != 0;
	}
	/* with three or four views, every biped's pose (the players' too) every
	other tick, staggered: a quarter-screen view hides it, and the bipeds were
	most of a 4-player tick (a living biped's camera is its sight position,
	not a node's) */
	if (n64_view_total >= 3 && object->object.parent_object_index == NONE)
		return ((n64_pose_clock(object_index) + DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index)) & 1) != 0;
	/* (a player on a controller: always; a bot -- a player with none,
	port/n64/game/n64_bots.c -- as an AI) */
	if ((unit->unit.player_index != NONE && player_get(unit->unit.player_index)->local_player_index != NONE) ||
		object->object.parent_object_index != NONE)
		return FALSE;
	/* An AI's biped seen and near a player: every tick. Unseen or far: on
	its odd ticks (every other). Unseen and twice as far (Firefight's
	waves on their way, those behind the players): one tick in four -- the
	poses were the dearest part of a Firefight tick, and no view shows them */
	{
		long phase = (n64_pose_clock(object_index) + DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index)) & 3;
		boolean seen;
		real nearest = 1.0e30f;

		if (phase == 1)
			return FALSE;
		seen = n64_object_recently_seen(object_index);
		for (local_player_index = 0; local_player_index < MAXIMUM_LOCAL_PLAYERS; local_player_index++)
		{
			long player_index = local_player_get_player_index(local_player_index);
			long unit_index = player_index != NONE ? player_get(player_index)->unit_index : NONE;

			if (unit_index != NONE)
			{
				real distance = distance_squared3d(&object_get(unit_index)->object.position, &object->object.position);

				if (distance < nearest)
					nearest = distance;
			}
		}
		if (seen && nearest < N64_FAR_BIPED_DISTANCE * N64_FAR_BIPED_DISTANCE)
			return FALSE;
		if (!seen && nearest >= 4.f * N64_FAR_BIPED_DISTANCE * N64_FAR_BIPED_DISTANCE)
			return TRUE;
		return (phase & 1) == 0;
	}
}

/* each object's place as its pose was last made, or left for later: by the low
bits of its index */
static struct n64_last_pose
{
	long object_index;
	real_point3d position;
	real_vector3d forward, up;
	real scale;
	real device_position, device_power;
	struct animation_state animation;
} n64_last_poses[256];

/* another map, or a saved game loaded: what is kept here is of the game
before, and a saved game's devices may have a pose that waits */
void n64_object_poses_forget(
	void)
{
	csmemset(n64_last_poses, NONE, sizeof(n64_last_poses));
	csmemset(n64_vehicle_poses, 0, sizeof(n64_vehicle_poses));
	csmemset(n64_rider_poses, 0, sizeof(n64_rider_poses));
	n64_rider_poses_wait = 0;
	n64_object_poses_wait = TRUE;
	n64_vehicle_pose_waits = NONE;

	return;
}

static void n64_device_pose_make(
	long object_index,
	struct device_datum *device)
{
	struct n64_last_pose const *last = &n64_last_poses[DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) & 255];
	real const position = device->device.position;
	real const power = device->device.power;

	/* (the pose of the tick that left it: its own update can ask for it when
	it has moved on already) */
	if (last->object_index == object_index)
	{
		device->device.position = last->device_position;
		device->device.power = last->device_power;
	}
	object_compute_node_matrices(object_index);
	device->device.position = position;
	device->device.power = power;

	return;
}

/* whether an object that n64_object_unmoved finds in its last place is a device
whose animations have moved it on; *wait: only its parts, so their pose can
wait. Not where they move the root node: the bounding sphere goes with it */
static boolean n64_device_parts_moved(
	struct object_datum const *object,
	struct object_definition const *object_definition,
	struct n64_last_pose const *last,
	boolean *wait)
{
	struct device_datum const *device = (struct device_datum const *)object;
	boolean root_moved;

	*wait = FALSE;
	if (!TEST_FLAG(_object_mask_device, object->object.type) ||
		(last->device_position == device->device.position && last->device_power == device->device.power) ||
		object_definition->object.animation_graph.index == NONE ||
		!n64_device_animations_move(object_definition->object.animation_graph.index, &root_moved))
	{
		return FALSE;
	}
	*wait = !root_moved;

	return TRUE;
}

static boolean n64_object_unmoved(
	long object_index,
	struct object_datum *object,
	struct object_definition *object_definition)
{
	/* (half the animation rate: the off ticks) */
	if (n64_half_animation_rate && object->object.parent_object_index == NONE &&
		TEST_FLAG(N64_HALF_RATE_TYPES, object->object.type) &&
		((game_time_get() + DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index)) & 1))
	{
		return TRUE;
	}
	if (object->object.type == _object_type_vehicle)
		return n64_vehicle_unmoved(object_index, object);
	if (object->object.type == _object_type_biped)
		return n64_far_ai_biped(object_index, object);

	struct n64_last_pose *const last = n64_last_poses;
	short slot = (short)(DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) & 255);
	struct object_animation_state const *animation = &object->object.animation;
	struct device_datum *device = TEST_FLAG(_object_mask_device, object->object.type) ?
		(struct device_datum *)object : NULL;
	boolean parts_wait = FALSE;
	boolean still =
		!TEST_FLAG(_object_mask_unit | _object_mask_projectile, object->object.type) &&
		(!TEST_FLAG(_object_mask_item, object->object.type) || TEST_FLAG(object->object.flags, _object_at_rest_bit)) &&
		object->object.parent_object_index == NONE &&
		!animation->interpolation_frame_count &&
		(animation->animation_graph_index == NONE ||
			!TEST_FLAG(object->object.flags, _object_animates_automatically_bit));

	if (still && object_definition->object.animation_graph.index != NONE)
	{
		struct animation_graph *graph = animation_graph_definition_get(object_definition->object.animation_graph.index);

		still = graph->object_overlays.count == 0;
		if (!still)
			n64_unmoved_reasons[1]++;
	}
	else if (!still && object->object.type == n64_stage_type)
		n64_unmoved_reasons[0]++;
	/* scenery that animates by itself (Blood Gulch's plants swaying, a
	quarter of a millisecond each): its pose every other tick, staggered */
	if (!still && object->object.type == _object_type_scenery &&
		object->object.parent_object_index == NONE && !animation->interpolation_frame_count &&
		TEST_FLAG(object->object.flags, _object_animates_automatically_bit) &&
		((n64_pose_clock(object_index) + slot) & 1))
	{
		return TRUE;
	}
	if (!still)
	{
		if (last[slot].object_index == object_index)
			last[slot].object_index = NONE;
		return FALSE;
	}
	/* (compared a word at a time: memcmp calls were 1% of a tick) */
	if (last[slot].object_index == object_index &&
		n64_same_words(&last[slot].position, &object->object.position, sizeof(real_point3d) / 4) &&
		n64_same_words(&last[slot].forward, &object->object.forward, sizeof(real_vector3d) / 4) &&
		n64_same_words(&last[slot].up, &object->object.up, sizeof(real_vector3d) / 4) &&
		last[slot].scale == object->object.scale &&
		(animation->animation_graph_index == NONE ||
			(last[slot].animation.index == animation->state.index &&
				last[slot].animation.frame_index == animation->state.frame_index)) &&
		(!n64_device_parts_moved(object, object_definition, &last[slot], &parts_wait) || parts_wait))
	{
		if (parts_wait)
		{
			last[slot].device_position = device->device.position;
			last[slot].device_power = device->device.power;
			device->device.flags |= FLAG(_device_n64_pose_waits_bit);
			n64_object_poses_wait = TRUE;
		}
		if (object->object.type == n64_stage_type)
			n64_unmoved_reasons[3]++;
		return TRUE;
	}
	if (object->object.type == n64_stage_type)
		n64_unmoved_reasons[2]++;
	/* (another object's entry until now: if its pose waits, made with what
	the entry has) */
	if (last[slot].object_index != object_index && n64_object_poses_wait)
		n64_object_pose_wanted(last[slot].object_index);
	last[slot].object_index = object_index;
	last[slot].position = object->object.position;
	last[slot].forward = object->object.forward;
	last[slot].up = object->object.up;
	last[slot].scale = object->object.scale;
	last[slot].device_position = device ? device->device.position : 0.f;
	last[slot].device_power = device ? device->device.power : 0.f;
	last[slot].animation = animation->state;
	return FALSE;
}

/* A biped whose pose n64_object_unmoved kept this tick (a bot's or far
AI's off tick, 3-4 views, half rate): while its children are updated
(object_update) their poses would come from its hand, unchanged -- so a
child whose own place, node and animation frame are as they were when its
pose was last made keeps it (a held weapon: 3-7 nodes and their
animation, every tick), and the biped's IK (the hand put on the weapon's
markers, by name) is not put on again over matrices that have it already
(it crept, too). NONE: no kept pose being updated. */
static long n64_kept_pose_parent = NONE;

static struct
{
	long object_index;
	long parent_object_index;
	short parent_node_index;
	real_point3d position;
	real_vector3d forward, up;
	real scale;
	struct animation_state animation;
	long time; /* the game time it was made */
} n64_child_poses[64];

/* whether a child's pose is still the one made last (its parent's pose
kept); if not, it is made and noted (n64_child_pose_made) */
static boolean n64_child_unmoved(
	long object_index,
	struct object_datum *object)
{
	short slot = (short)(DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) & 63);
	struct object_animation_state const *animation = &object->object.animation;

	return n64_kept_pose_parent != NONE &&
		object->object.parent_object_index == n64_kept_pose_parent &&
		n64_child_poses[slot].object_index == object_index &&
		/* (made lately, while held: a weapon put away and drawn again is
		made afresh) */
		(unsigned long)(game_time_get() - n64_child_poses[slot].time) <= 8 &&
		n64_child_poses[slot].parent_object_index == object->object.parent_object_index &&
		n64_child_poses[slot].parent_node_index == object->object.parent_node_index &&
		!animation->interpolation_frame_count &&
		(animation->animation_graph_index == NONE ||
			!TEST_FLAG(object->object.flags, _object_animates_automatically_bit)) &&
		n64_same_words(&n64_child_poses[slot].position, &object->object.position, sizeof(real_point3d) / 4) &&
		n64_same_words(&n64_child_poses[slot].forward, &object->object.forward, sizeof(real_vector3d) / 4) &&
		n64_same_words(&n64_child_poses[slot].up, &object->object.up, sizeof(real_vector3d) / 4) &&
		n64_child_poses[slot].scale == object->object.scale &&
		(animation->animation_graph_index == NONE ||
			(n64_child_poses[slot].animation.index == animation->state.index &&
				n64_child_poses[slot].animation.frame_index == animation->state.frame_index));
}

static void n64_child_pose_made(
	long object_index,
	struct object_datum *object)
{
	short slot = (short)(DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) & 63);

	n64_child_poses[slot].object_index = object_index;
	n64_child_poses[slot].parent_object_index = object->object.parent_object_index;
	n64_child_poses[slot].parent_node_index = object->object.parent_node_index;
	n64_child_poses[slot].position = object->object.position;
	n64_child_poses[slot].forward = object->object.forward;
	n64_child_poses[slot].up = object->object.up;
	n64_child_poses[slot].scale = object->object.scale;
	n64_child_poses[slot].animation = object->object.animation.state;
	n64_child_poses[slot].time = game_time_get();
}

/* whether objects' updates are timed by stage and type ("debug_stats") */
static int n64_objects_timed(
	void)
{
	static int timed = -1;

	if (timed < 0)
		timed = n64_debug_flag("debug_stats") != 0;
	return timed;
}

/* an item in a unit's inventory but not in its hands: no parent, out of the
map, hidden (unit_ready_desired_weapon puts it so). Its own update
(weapon_update: heat, charge, ammunition) runs each tick; the rest of
object_update -- its pose, function values, damage -- every fourth, as
nothing draws it (it had all of it every tick: after any weapon change, a
full object's update for each holstered weapon) */
static boolean n64_object_holstered(
	struct object_header_datum *header)
{
	struct object_datum *object = header->datum;

	return TEST_FLAG(_object_mask_item, header->type) &&
		object->object.parent_object_index == NONE &&
		!TEST_FLAG(header->flags, _object_header_connected_to_map_bit) &&
		TEST_FLAG(((struct item_datum *)object)->item.flags, _item_attached_to_unit_bit);
}
/* (the last object's pose was left for a later tick, or needed no new one) */
static boolean n64_last_pose_waits;
#endif

static boolean object_update(
	long object_index)
{
	struct object_header_datum *header = object_header_get(object_index);
#ifdef HALO_N64
	/* (object_get's datum is the header's: one lookup) */
	struct object_datum *object = header->datum;
#else
	struct object_datum *object = object_get(object_index);
#endif
	struct object_definition *object_definition = object_definition_get(object->definition_index);

	boolean result = TRUE;
#ifdef HALO_N64
	/* (this object's pose kept this tick: object_update's N64 block) */
	boolean n64_object_pose_kept = FALSE;
#endif
	if (!TEST_FLAG(header->flags, _object_header_do_not_update_bit))
	{
		if (TEST_FLAG(object->object.flags, _object_garbage_bit))
		{
			++object_globals->active_garbage_object_count;
		}

		if (object->object.animation.interpolation_frame_count)
		{
			match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 2508, !TEST_FLAG(_object_mask_cannot_interpolate, object->object.type));
			if (++object->object.animation.interpolation_frame_index>=
				object->object.animation.interpolation_frame_count)
			{
				object->object.animation.interpolation_frame_count = 0;
			}
		}

#ifdef HALO_N64
		{
			/* each stage timed, with "debug_stats" (port/n64/game/n64_game.c
			logs the sums): five clock reads an object a tick otherwise */
			extern unsigned long n64_ticks(void);
			extern unsigned long n64_object_stage_time[8], n64_equipment_stage_time[8];
			extern int n64_stage_type;
			int const timed = n64_objects_timed();
			unsigned long *n64_equipment = timed && object->object.type == n64_stage_type ? n64_equipment_stage_time : NULL;
			unsigned long t0 = timed ? n64_ticks() : 0, t1;
			boolean n64_skipped = FALSE;
#define N64_STAGE(i) if (timed) { t1 = n64_ticks(); n64_object_stage_time[i] += t1 - t0; if (n64_equipment) n64_equipment[i] += t1 - t0; t0 = t1; }

			object_type_update(object_index);
			N64_STAGE(0)
			if (object_definition->object.collision_model.index!=NONE)
			{
				object_damage_update(object_index);
			}
			object_type_export_function_values(object_index);
			N64_STAGE(1)
			if (!TEST_FLAG(object->object.flags, _object_do_not_recompute_node_matrices_bit))
			{
				if (object->object.parent_object_index == NONE || TEST_FLAG(_object_mask_unit, object->object.type))
					n64_skipped = n64_object_unmoved(object_index, object, object_definition);
				else
				{
					/* (a child of a kept biped pose, unchanged itself; a rider -- a unit -- keeps its own rule above) */
					n64_skipped = n64_child_unmoved(object_index, object);
					if (!n64_skipped)
						n64_child_pose_made(object_index, object);
				}
				if (!n64_skipped && !n64_rider_pose_later(object_index, object, object_definition))
					object_compute_node_matrices(object_index);
			}
			N64_STAGE(2)
			/* (a far or unseen AI's biped: its function values on the ticks
			its pose is made) */
			if (!n64_skipped || object->object.type != _object_type_biped)
				object_compute_function_values(object_index);
			object_compute_change_colors(object_index);
			N64_STAGE(3)
			if (
				TEST_FLAG(object->object.flags, _object_dynamic_lighting_recompute_bit) &&
				(
					!TEST_FLAG(object->object.flags, _object_invisible_bit) ||
					object_definition_get(object->definition_index)->object.model.index==NONE
				)
			)
			{
				object_connect_lights(object_index, TRUE, TRUE);
			}
			N64_STAGE(4)
#undef N64_STAGE
			n64_object_pose_kept = n64_skipped;
		}
#else
		object_type_update(object_index);
		if (object_definition->object.collision_model.index!=NONE)
		{
			object_damage_update(object_index);
		}

		object_type_export_function_values(object_index);

		if (!TEST_FLAG(object->object.flags, _object_do_not_recompute_node_matrices_bit))
		{
			object_compute_node_matrices(object_index);
		}

		object_compute_function_values(object_index);
		object_compute_change_colors(object_index);

		if (
			TEST_FLAG(object->object.flags, _object_dynamic_lighting_recompute_bit) &&
			(
				!TEST_FLAG(object->object.flags, _object_invisible_bit) ||
				object_definition_get(object->definition_index)->object.model.index==NONE
			)
		)
		{
			object_connect_lights(object_index, TRUE, TRUE);
		}

#endif
#ifdef HALO_N64
		{
			/* (a biped's kept pose: its children's poses kept where they are
			unchanged, its IK not put on again -- n64_kept_pose_parent) */
			long const kept_pose_parent = n64_kept_pose_parent;
			boolean const pose_kept = object->object.type == _object_type_biped &&
				object->object.parent_object_index == NONE &&
				!TEST_FLAG(object->object.flags, _object_do_not_recompute_node_matrices_bit) &&
				n64_object_pose_kept;

			if (object->object.first_child_object_index!=NONE)
			{
				n64_kept_pose_parent = pose_kept ? object_index : NONE;
				object_update(object->object.first_child_object_index);
				n64_kept_pose_parent = kept_pose_parent;
			}

			if (object->object.parent_object_index!=NONE)
			{
				if (object->object.next_object_index!=NONE)
				{
					object_update(object->object.next_object_index);
				}
			}

			if (!pose_kept)
				object_postprocess_node_matrices(object_index);
			n64_last_pose_waits = n64_object_pose_kept;
		}
#else
		// Update children (if we have any)
		if (object->object.first_child_object_index!=NONE)
		{
			object_update(object->object.first_child_object_index);
		}

		if (object->object.parent_object_index!=NONE)
		{
			if (object->object.next_object_index!=NONE)
			{
				object_update(object->object.next_object_index);
			}
		}

		object_postprocess_node_matrices(object_index);
#endif
	}

	return result;
}

void object_compute_node_matrices_recursive(
	long object_index)
{
	long child_index;
	struct object_datum *child_object;
	struct object_datum *object = object_get(object_index);
	
	object_compute_node_matrices(object_index);

	for (
		child_index = object->object.first_child_object_index;
		child_index!=NONE;
		child_index = child_object->object.next_object_index)
	{
		child_object = object_get(child_index);
		object_compute_node_matrices_recursive(child_index);
	}
	
	return;
}

long object_new_from_scenario(
	struct scenario_object_datum *scenario_object,
	struct tag_block *palette)
{
	struct object_placement_data placement_data;
	
	long result = NONE;

	if (scenario_object->palette_entry_index!=NONE &&
		(
			!object_globals->initial_placement ||
			!TEST_FLAG(scenario_object->placement_flags, _scenario_object_placement_not_automatic_bit)
		))
	{
		if (scenario_object->name_index==NONE ||
			object_name_list_lookup(scenario_object->name_index)==NONE)
		{
			long definition_index = TAG_BLOCK_GET_ELEMENT(
				palette,
				scenario_object->palette_entry_index,
				struct scenario_object_palette_entry
			)->reference.index;

			if (definition_index!=NONE)
			{
#if defined(HALO_N64_PC_EXPANSION) && !defined(HALO_N64_CAMPAIGN)
                extern boolean n64_game_scenario_vehicle_allowed(void const *placement);
                if (object_globals->initial_placement &&
                    palette == &global_scenario_get()->vehicle_palette &&
                    !n64_game_scenario_vehicle_allowed(scenario_object))
                    return NONE;
#endif

#ifdef HALO_N64_PC_EXPANSION
                /* Only converter-marked vehicle rows are optional additions. */
                if (palette == &global_scenario_get()->vehicle_palette &&
                    (scenario_object->placement_flags & N64_PC_VEHICLE_FLAG) &&
                    !n64_game_pc_vehicle_enabled())
                    return NONE;
#endif
				object_placement_data_new(&placement_data, definition_index, NONE);
				placement_data.position = scenario_object->position;
				vectors3d_from_euler_angles3d(
					&placement_data.forward,
					&placement_data.up,
					&scenario_object->rotation);
				placement_data.variant_number = scenario_object->variant_number;
				
				result = object_new(&placement_data);
				if (result!=NONE)
				{
					object_type_place(result, scenario_object);
					if (scenario_object->name_index!=NONE)
					{
						object_name_list_new(result, scenario_object->name_index);
					}
				}
			}
		}
	}

	return result;
}

void object_attach_to_marker(
	long parent_object_index,
	char const *parent_marker_name,
	long child_object_index,
	char const *child_marker_name)
{
	struct object_marker parent_marker;
	struct object_marker child_marker;
	real_matrix4x3 inverted_matrix;

	struct object_datum *child_object = object_get(child_object_index);

	object_get_marker_by_name(parent_object_index, parent_marker_name, &parent_marker, 1);
	object_get_marker_by_name(child_object_index, child_marker_name, &child_marker, 1);
	object_disconnect_from_map(child_object_index);
	
	if (child_marker_name && *child_marker_name)
	{
		object_align_marker_to_matrix(child_object, &child_marker, &parent_marker.matrix);
	}
	else
	{
		matrix4x3_inverse(&child_marker.node_matrix, &inverted_matrix);
		matrix4x3_transform_point(&inverted_matrix, &parent_marker.matrix.position, &child_object->object.position);
		matrix4x3_transform_normal(&inverted_matrix, &parent_marker.matrix.forward, &child_object->object.forward);
		matrix4x3_transform_normal(&inverted_matrix, &parent_marker.matrix.up, &child_object->object.up);
	}

	object_reconnect_to_map(child_object_index, NULL);
	object_attach_to_node(parent_object_index, child_object_index, parent_marker.node_index);

	return;
}

long object_new_by_name(
	short name_index)
{
	long placement_tag_block_element_size;
	struct scenario *scenario = global_scenario_get();


	struct scenario_object_name* name = TAG_BLOCK_GET_ELEMENT(
		&scenario->object_names,
		name_index,
		struct scenario_object_name);

	struct tag_block* datum = scenario_get_object_type_scenario_datums(
		scenario,
		name->runtime_object_type,
		&placement_tag_block_element_size);

	struct tag_block *palette = scenario_get_object_type_scenario_palette(
		scenario,
		name->runtime_object_type);

	struct scenario_object_datum *object = (struct scenario_object_datum *)tag_block_get_element_with_size(
			datum,
			name->runtime_scenario_datum_index,
			placement_tag_block_element_size);

	return object_new_from_scenario(
		object,
		palette);
}

void objects_scripting_attach(
	long parent_object_index,
	char const *parent_marker_name,
	long child_object_index,
	char const *child_marker_name)
{
	if (parent_object_index!=NONE &&
		child_object_index !=NONE &&
		object_get(child_object_index)->object.parent_object_index==NONE)
	{
		object_attach_to_marker(parent_object_index, parent_marker_name, child_object_index, child_marker_name);
	}

	return;
}

void object_delete_immediately(
	long object_index)
{
#ifdef HALO_LINUX
	if (!network_objects_may_delete(object_index))
		return;
#endif
	object_delete_initial_recursive(object_index, FALSE);
	object_delete_recursive(object_index, FALSE);

	return;
}

#ifdef HALO_N64
/* Deletes items that nobody holds, at once. A deletion asks every unit whether
it knows the deleted object (objects_fix_for_deleted_object), and the purge can
delete dozens of items in a tick: here each unit is asked about up to 32 of
them in turn, while its data is in the cache. A unit's answer changes only the
unit, and reads only the weapons that it holds: the order makes no difference. */
void n64_objects_delete_items(
	long const *item_indices,
	short count)
{
	extern void unit_handle_deleted_object(long unit_index, long deleted_object_index);
	struct object_header_datum const *header = (struct object_header_datum const *)object_header_data->data;
	short absolute_index;
	short item;

	for (absolute_index = count > 0 ? n64_object_of_types(_object_mask_unit, 0) : object_header_data->count;
		absolute_index < object_header_data->count;
		absolute_index = n64_object_of_types(_object_mask_unit, absolute_index + 1))
	{
		for (item = 0; item < count; item++)
		{
			unit_handle_deleted_object(
				DATUM_INDEX_NEW(absolute_index, header[absolute_index].identifier),
				item_indices[item]);
		}
	}
	for (item = 0; item < count; item++)
	{
		/* (one can have gone with another, as its child) */
		if (object_try_and_get(item_indices[item]))
		{
			n64_item_units_asked = item_indices[item];
			object_delete_immediately(item_indices[item]);
			n64_item_units_asked = NONE;
		}
	}

	return;
}
#endif

#ifdef HALO_LINUX
/* the active garbage limits are per 16 players: a session of up to 128
keeps proportionally more garbage around, campaign and smaller games the
Xbox's amount */
static long active_garbage_limit(
	long limit_per_16_players)
{
	long player_count = player_data ? player_data->actual_count : 0;

	return limit_per_16_players * MAX(16, player_count) / 16;
}

#endif
void objects_garbage_collection(
	void)
{
	short garbage_collect_mode = NONE;

	if (object_globals->force_garbage_collection)
	{
		garbage_collect_mode = _garbage_collect_everything;
	}
	else if (memory_pool_get_contiguous_free_size(object_memory_pool)+OBJECT_MEMORY_LEFT_OUT<=GARBAGE_LIMIT_FREE_MEMORY_CRITICAL)
	{
		memory_pool_compact(object_memory_pool);
		
		if (memory_pool_get_contiguous_free_size(object_memory_pool)+OBJECT_MEMORY_LEFT_OUT<=GARBAGE_LIMIT_FREE_MEMORY_TRIGGER)
		{
			garbage_collect_mode = _garbage_collect_for_space;
		}
	}
	else
	{
		if (MAXIMUM_OBJECTS_PER_MAP-object_header_data->actual_count<=GARBAGE_LIMIT_FREE_OBJECTS_TRIGGER)
		{
			garbage_collect_mode = _garbage_collect_for_space;
		}
		else
		{
#ifdef HALO_LINUX
			if (object_globals->active_garbage_object_count>=active_garbage_limit(GARBAGE_LIMIT_ACTIVE_GARBAGE_TRIGGER))
#else
			if (object_globals->active_garbage_object_count>=GARBAGE_LIMIT_ACTIVE_GARBAGE_TRIGGER)
#endif
			{
				garbage_collect_mode = _garbage_collect_active_objects;
			}
		}
	}
	
	if (garbage_collect_mode!=NONE)
	{
		long garbage_collect_mode_wide;
		short garbage_object_count = 0;
		boolean should_collect = FALSE;

		{
			long garbage_object_indices[MAXIMUM_OBJECTS_PER_MAP];

			if (debug_object_garbage_collection)
			{
				console_printf(
					FALSE,
					"#%d objects using 0x%x bytes (0x%x contiguous free)",
					object_header_data->actual_count,
					OBJECT_MEMORY_POOL_SIZE - OBJECT_MEMORY_LEFT_OUT - memory_pool_get_free_size(object_memory_pool),
					memory_pool_get_contiguous_free_size(object_memory_pool));
			}

			{
				long garbage_object_index;
				struct object_datum *object;

				for (
					garbage_object_index = object_globals->first_garbage_object_index;
					garbage_object_index!=NONE;
					garbage_object_index = object->object.next_garbage_object_index)
				{
					object = object_get(garbage_object_index);

					match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 4289, garbage_object_count<MAXIMUM_OBJECTS_PER_MAP);

					garbage_object_indices[garbage_object_count++] = garbage_object_index;
				}
			}

			garbage_collect_mode_wide = garbage_collect_mode;

			while (TRUE)
			{
				long object_index;
				struct object_header_datum *header;
				boolean garbage_collect;

				switch (garbage_collect_mode_wide)
				{
				case _garbage_collect_everything:
					should_collect = FALSE;
					break;
				case _garbage_collect_active_objects:
#ifdef HALO_LINUX
					should_collect = object_globals->active_garbage_object_count<=
						active_garbage_limit(GARBAGE_LIMIT_ACTIVE_GARBAGE_TARGET);
#else
					should_collect = object_globals->active_garbage_object_count<=GARBAGE_LIMIT_ACTIVE_GARBAGE_TARGET;
#endif
					break;
				case _garbage_collect_for_space:
					should_collect =
						memory_pool_get_free_size(object_memory_pool)+OBJECT_MEMORY_LEFT_OUT>=GARBAGE_LIMIT_FREE_MEMORY_TRIGGER &&
						MAXIMUM_OBJECTS_PER_MAP-object_header_data->count>=GARBAGE_LIMIT_FREE_OBJECTS_TARGET;
					break;
				default:
					match_vassert("c:\\halo\\SOURCE\\objects\\objects.c", 4314, FALSE, NULL);
					break;
				}

				if (should_collect || garbage_object_count==0)
				{
					break;
				}


				object_index = garbage_object_indices[--garbage_object_count];
				header = object_header_get(object_index);
				garbage_collect = TRUE;

				if (garbage_collect_mode==_garbage_collect_active_objects)
				{
					garbage_collect = TEST_FLAG(header->flags, _object_header_active_bit);
				}

				if (object_visible_to_any_player(object_index))
				{
					garbage_collect = FALSE;
				}

				if (garbage_collect)
				{
					struct object_datum *garbage_object = object_get(object_index);

					if (TEST_FLAG(_object_mask_unit, garbage_object->object.type) &&
						!TEST_FLAG(garbage_object->object.damage_flags, _object_dead_bit))
					{
						error(
							_error_silent,
							"WARNING: garbage collecting a living unit (%s)",
							ai_debug_describe_actor(NONE, object_index, TRUE, temporary, NUMBEROF(temporary)));
					}


					if (TEST_FLAG(header->flags, _object_header_active_bit))
					{
						--object_globals->active_garbage_object_count;
					}

					object_set_garbage(object_index, FALSE);
					object_delete_immediately(object_index);
				}
			}

			}

		memory_pool_compact(object_memory_pool);
		
		if (debug_object_garbage_collection)
		{
			console_printf(
				FALSE,
				"compacted to #%d with 0x%x contiguous bytes free",
				object_header_data->actual_count,
				memory_pool_get_contiguous_free_size(object_memory_pool));
		}

		if (!should_collect)
		{
			char warningbuf[512];
			unsigned char release_proc_working_memory[4096];
			char released_resultbuf[512];
			const struct object_memory_release_function *current_release_procs = object_memory_release_procs;
			boolean v0 = FALSE;
			boolean garbage_collection_after_first_attempt = FALSE;
			boolean garbage_should_warn = object_globals->last_garbage_warn_time==NONE || object_globals->last_garbage_warn_time+150<game_time_get();
			boolean update_time = FALSE;

			while (TRUE)
			{
				boolean debug_garbage_collection = FALSE;
				boolean status_still_critical = FALSE;

				switch (garbage_collect_mode_wide)
				{
				case _garbage_collect_for_space:
				{
					long free_size = memory_pool_get_contiguous_free_size(object_memory_pool)+OBJECT_MEMORY_LEFT_OUT;
					long free_objects = MAXIMUM_OBJECTS_PER_MAP-object_header_data->count;
					boolean debug_slots_free = FALSE;

					if (free_size<=GARBAGE_LIMIT_FREE_MEMORY_CRITICAL/2)
					{
						status_still_critical = TRUE;
						debug_garbage_collection = TRUE;
					}
					else
					{
						if (free_objects<=GARBAGE_LIMIT_FREE_OBJECTS_CRITICAL)
						{
							status_still_critical = TRUE;
							debug_garbage_collection = TRUE;
							debug_slots_free = TRUE;
						}
						else
						{
							if (free_size<=GARBAGE_LIMIT_FREE_MEMORY_CRITICAL)
							{
								debug_garbage_collection = TRUE;
							}
							else
							{
								if (free_objects<=GARBAGE_LIMIT_FREE_OBJECTS_TRIGGER)
								{
									debug_garbage_collection = TRUE;
									debug_slots_free = TRUE;
								}
							}
						}
					}

#ifdef HALO_N64
					/* (written only when it is printed below: on a full map this
					runs at every tick) */
					if (!garbage_should_warn || (!status_still_critical &&
						!garbage_collection_after_first_attempt && !debug_garbage_collection))
						break;
#endif
					if (debug_slots_free)
					{
						sprintf(warningbuf, "%d slots free", free_objects);
					}
					else
					{
						sprintf(warningbuf, "%4.2f%% memory free", ((free_size * 100.f) / (real)OBJECT_MEMORY_POOL_SIZE));
					}
				}
					break;
				}

#ifdef HALO_N64
				/* (as seldom as the milder warning: on a full map it is critical
				at every tick, and only the debug output shows this text) */
				if (!garbage_should_warn)
					;
				else
#endif
				if (status_still_critical || garbage_collection_after_first_attempt)
				{
					char tempbuffer[512];
					const char *status;
					
					if (garbage_collection_after_first_attempt)
					{
						status = status_still_critical ? "still " : "not ";
					}
					else
					{
						status = "";
					}

					sprintf(tempbuffer, "garbage collection %scritical (%s)", status, warningbuf);
					console_printf(FALSE, "%s", tempbuffer);
					error(_error_log, "%s", tempbuffer);
					update_time = TRUE;
				}
				else if (debug_garbage_collection && garbage_should_warn)
				{
					error(_error_silent, "garbage collection warning (%s)", warningbuf);
					update_time = TRUE;
				}

				if (status_still_critical)
				{
					if (current_release_procs->function)
					{
						boolean result = FALSE;

						while (current_release_procs->function && !result)
						{
							boolean more_to_release = FALSE;

							if (!v0 && current_release_procs->init_function)
							{
								current_release_procs->init_function(
									release_proc_working_memory,
									sizeof(release_proc_working_memory));
								v0 = TRUE;
							}

							result = current_release_procs->function(
								released_resultbuf,
								&more_to_release,
								release_proc_working_memory,
								sizeof(release_proc_working_memory));

							if (result)
							{
								char tempbuffer[512];

								sprintf(tempbuffer, "removing objects: %s", released_resultbuf);
								console_printf(FALSE, "%s", tempbuffer);
								error(_error_log, "%s", tempbuffer);
							}

							if (!more_to_release)
							{
								++current_release_procs;
								v0 = FALSE;
							}
						}

						if (!result)
						{
							break;
						}

						garbage_collection_after_first_attempt = TRUE;
						memory_pool_compact(object_memory_pool);
					}
					else
					{
						break;
					}
				}
				else
				{
					break;
				}
			}

			if (update_time)
			{
				object_globals->last_garbage_warn_time = game_time_get();
			}
		}
	}

	object_globals->force_garbage_collection = FALSE;

	return;
}


#ifdef HALO_N64
extern boolean n64_shield_scenery; /* (damage.c) */

/* an object that waits for something else to change it: an item lying at
rest (its update only keeps it so -- item physics runs while it is not at
rest, and whatever moves it clears that first), an empty vehicle at rest
(its physics waits for the same; anyone getting in becomes its child),
scenery that does not animate. objects_update updates them every fourth
tick: on Blood Gulch they were ~4 ms of a 21 ms tick (15 weapons 1.9,
19 equipment 0.8, 45 scenery 1.8, 2 vehicles 1.2) */
static boolean n64_object_idle(
	struct object_header_datum *header,
	short absolute_index)
{
	struct object_datum *object = header->datum;

	if (object->object.parent_object_index != NONE)
		return FALSE;
	/* (a holstered weapon at rest -- picked up lying at rest -- was idle:
	its heat cooled at a quarter speed; it has its own rule now,
	n64_object_holstered) */
	if (TEST_FLAG(_object_mask_item, header->type))
		return TEST_FLAG(object->object.flags, _object_at_rest_bit) && !n64_object_holstered(header);
	if (header->type == _object_type_scenery)
	{
		/* (a shield stand is not while its hit still shows or its shield is
		down or fills: both ran at a quarter speed, the red for 8 seconds
		and the shield down for 28. No other scenery has a shield: one flag
		tested on a map without a stand) */
		if (n64_shield_scenery && object->object.maximum_shield_vitality > 0.f &&
			(object->object.shield_damage_decay_timer != NONE || object->object.shield_vitality < 1.f))
		{
			return FALSE;
		}
		if (object->object.animation.animation_graph_index != NONE)
			return FALSE;
		if (object->object.maximum_shield_vitality <= 0.f)
			n64_objects_still[absolute_index >> 5] |= 1UL << (absolute_index & 31);
		return TRUE;
	}
	if (header->type == _object_type_vehicle && TEST_FLAG(object->object.flags, _object_at_rest_bit))
	{
		long child_index;

		for (child_index = object->object.first_child_object_index; child_index != NONE;
			child_index = object_get(child_index)->object.next_object_index)
		{
			if (TEST_FLAG(_object_mask_unit, object_get_type(child_index)))
				return FALSE;
		}
		return TRUE;
	}
	return FALSE;
}

/* An object whose whole update (object_update) would change nothing: scenery that
no script animates (scenery_update), equipment -- a grenade, a health pack, a
power-up -- that lies still (n64_item_stands), or a sound of the map (sound
scenery, whose type has no update); no shield, no die flag and no timer that runs
(object_damage_update), no value to export and no function
(object_export_function_values, object_compute_function_values), no scaled
colour, no child, and its pose is the one of its place (n64_object_unmoved, which
stays as it is). Every item asks for its lights to be connected, always
(item_new); the N64 has none (object_connect_lights). Most trees and rocks, all of
the game's equipment and its sounds are such; a weapon has functions, and is not
looked at */
static boolean n64_object_stands(
	struct object_header_datum const *header,
	short absolute_index)
{
	struct object_datum const *object = header->datum;
	struct object_definition const *definition = object_definition_get(object->definition_index);
	struct n64_last_pose const *last = &n64_last_poses[absolute_index & 255];

	if (header->type == _object_type_scenery ?
		((struct scenery_datum const *)object)->flags != 0 :
		header->type != _object_type_sound_scenery &&
			(header->type != _object_type_equipment || !n64_item_stands((struct item_datum const *)object)))
	{
		return FALSE;
	}
	return
		!(object->object.flags &
			(FLAG(_object_garbage_bit) | FLAG(_object_do_not_recompute_node_matrices_bit))) &&
		object->object.maximum_shield_vitality <= 0.f &&
		!(object->object.damage_flags &
			(FLAG(_object_shield_charging_bit) | FLAG(_object_die_act_of_god_bit) |
				FLAG(_object_die_act_of_god_silent_bit) | FLAG(_object_die_act_of_god_no_statistics_bit))) &&
		object->object.body_damage_decay_timer == NONE &&
		object->object.shield_damage_decay_timer == NONE &&
		object->object.first_child_object_index == NONE &&
		object->object.parent_object_index == NONE &&
		!object->object.animation.interpolation_frame_count &&
		object->object.animation.animation_graph_index == NONE &&
		!definition->object.functions.count &&
		!(definition->object.function_modes[0] | definition->object.function_modes[1] |
			definition->object.function_modes[2] | definition->object.function_modes[3]) &&
		!TEST_FLAG(definition->object.runtime_flags, _object_runtime_scaled_change_colors_bit) &&
		definition->object.animation_graph.index == NONE &&
		last->object_index == DATUM_INDEX_NEW(absolute_index, header->identifier) &&
		last->scale == object->object.scale &&
		n64_same_words(&last->position, &object->object.position, sizeof(real_point3d) / 4) &&
		n64_same_words(&last->forward, &object->object.forward, sizeof(real_vector3d) / 4) &&
		n64_same_words(&last->up, &object->object.up, sizeof(real_vector3d) / 4);
}

/* An object at rest is updated again and again, and nothing comes of it: a body
that lies still (0.4 ms a tick, and there are four or five after a fight), an
empty vehicle with its gun (0.8 ms), a weapon on the ground (0.16 ms; for equipment
there is n64_object_stands). Its update reads its own record and those of what it
carries, the definitions, and a few other things that n64_object_same_again names.
So when one left every word as it was and took no random number, the next one would
too: it is not run, only its counters are, as long as the words' mix stays the
same. Whatever touches the object (damage, a push, a driver) changes a word, and
the update runs on that tick */
static __attribute__((hot, optimize("O2"))) unsigned long long n64_mix_words(
	unsigned long long mix,
	void const *words,
	long size)
{
	unsigned long const *word = words;

	/* (each step is one to one: where only these 8 bytes differ, the 64 bits do. The
	table keeps 55 of them, so 1 change in 2^55 would go unseen, by chance) */
	for (; size > 0 && ((unsigned long)word & 7); size -= sizeof(*word), word++)
	{
		mix = (mix ^ *word)*0x9E3779B97F4A7C15ULL;
		mix ^= mix >> 29;
	}
	for (; size >= 8; size -= 8, word += 2)
	{
		mix = (mix ^ *(unsigned long long const *)word)*0x9E3779B97F4A7C15ULL;
		mix ^= mix >> 29;
	}
	for (; size > 0; size -= sizeof(*word), word++)
	{
		mix = (mix ^ *word)*0x9E3779B97F4A7C15ULL;
		mix ^= mix >> 29;
	}

	return mix;
}

/* ... of an object's record but for the mark that the last search for objects left
on it. A weapon: nor the time when it was last owned, which is now for one that a
unit has; but whether its target is still there */
static unsigned long long n64_object_mix(
	unsigned long long mix,
	struct object_datum *object)
{
	long const magic_number = object->object.magic_number;

	object->object.magic_number = 0;
	if (object->object.type == _object_type_weapon)
	{
		struct weapon_datum *weapon = (struct weapon_datum *)object;
		long const last_owned_time = weapon->item.last_owned_time;
		unsigned long const target = weapon->weapon.tracked_object_index != NONE &&
			object_try_and_get_and_verify_type(weapon->weapon.tracked_object_index, _object_mask_all) != NULL;

		if (TEST_FLAG(weapon->item.flags, _item_attached_to_unit_bit))
			weapon->item.last_owned_time = 0;
		mix = n64_mix_words(mix, weapon, sizeof(*weapon));
		mix = n64_mix_words(mix, &target, sizeof(target));
		weapon->item.last_owned_time = last_owned_time;
	}
	else
	{
		mix = n64_mix_words(mix, object,
			object->object.type == _object_type_biped ? sizeof(struct biped_datum) : sizeof(struct vehicle_datum));
	}
	object->object.magic_number = magic_number;

	return mix;
}

/* ... and of what it carries, without a unit's counters; and of the part of the level
that is in, for the ground under an item. (The index comes last: no word is left in
the bits that an entry of the table does not keep) */
static unsigned long long n64_resting_mix(
	long object_index,
	struct object_datum *object)
{
	unsigned long long mix;

	if (TEST_FLAG(_object_mask_unit, object->object.type))
	{
		struct unit_datum *unit = (struct unit_datum *)object;
		short const idle_ticks = object->object.idle_ticks;
		short const timer = unit->unit.timer;
		long child_index;

		unit->unit.timer = 0;
		object->object.idle_ticks = 0;
		mix = n64_object_mix(global_structure_bsp_index_get(), object);
		unit->unit.timer = timer;
		object->object.idle_ticks = idle_ticks;
		for (child_index = object->object.first_child_object_index; child_index != NONE;)
		{
			struct object_datum *child = object_get(child_index);

			mix = n64_object_mix(mix, child);
			child_index = child->object.next_object_index;
		}
	}
	else
	{
		mix = n64_object_mix(global_structure_bsp_index_get(), object);
	}

	return n64_mix_words(mix, &object_index, sizeof(object_index)) & N64_RESTING_MIX;
}

/* one that the rule above is for */
static boolean n64_object_may_rest(
	struct object_header_datum *header)
{
	struct object_datum const *object = header->datum;
	long child_index;

	if (!TEST_FLAG(object->object.flags, _object_at_rest_bit) ||
		object->object.parent_object_index != NONE ||
		TEST_FLAG(header->flags, _object_header_do_not_update_bit))
	{
		return FALSE;
	}
	switch (header->type)
	{
	case _object_type_biped:
		return object->object.first_child_object_index == NONE &&
			TEST_FLAG(object->object.damage_flags, _object_dead_bit) &&
			TEST_FLAG(((struct unit_datum const *)object)->unit.animation.flags, _unit_animation_ignore_translation_bit);

	case _object_type_vehicle:
		for (child_index = object->object.first_child_object_index; child_index != NONE;)
		{
			struct object_datum const *child = object_get(child_index);

			if (child->object.type != _object_type_weapon || child->object.first_child_object_index != NONE)
				return FALSE;
			child_index = child->object.next_object_index;
		}
		return TRUE;

	case _object_type_weapon:
		return object->object.first_child_object_index == NONE &&
			!TEST_FLAG(((struct item_datum const *)object)->item.flags, _item_attached_to_unit_bit);
	}

	return FALSE;
}

/* FALSE when a value of the object's functions depends on the time */
static boolean n64_functions_stand(
	struct object_datum const *object)
{
	struct object_definition const *definition = object_definition_get(object->definition_index);
	short function_index;

	for (function_index = 0; function_index < definition->object.functions.count; function_index++)
	{
		struct object_function_definition const *function = TAG_BLOCK_GET_ELEMENT(
			&definition->object.functions,
			function_index,
			struct object_function_definition);

		if (function->wobble_magnitude != 0.f ||
			(function->function_type > 1 /* (one, zero) */ &&
				!(function->scale_function_by_function_index &&
					OBJECT_INCOMING_FUNCTION_GET_VALUE(object, function->scale_function_by_function_index) == 0.f)))
		{
			return FALSE;
		}
	}

	return TRUE;
}

/* FALSE when the animation brings a sound about now */
static boolean n64_animation_is_silent(
	long animation_graph_index,
	struct animation_state const *state)
{
	struct animation const *animation;

	if (state->index == NONE)
		return TRUE;
	if (animation_graph_index == NONE)
		return FALSE;
	animation = TAG_BLOCK_GET_ELEMENT(
		&animation_graph_definition_get(animation_graph_index)->animations,
		state->index,
		struct animation);

	return animation->sound_index == NONE || abs(animation->private_sound_frame_index - state->frame_index) > 1;
}

/* ... or when an update reads anything else that is not in the records: glass or
another object under a weapon, a body's turn to settle or to have its pose made, a
pose that moves with the time, the light at a player's place, a sound that comes
with the animation's frame */
static boolean n64_object_same_again(
	struct object_datum const *object)
{
	struct unit_datum const *unit = (struct unit_datum const *)object;
	long const animation_graph_index = object_definition_get(object->definition_index)->object.animation_graph.index;
	long child_index;

	if (!n64_functions_stand(object) ||
		n64_vehicle_pose_runs(object) ||
		!n64_animation_is_silent(object->object.animation.animation_graph_index, &object->object.animation.state) ||
		(TEST_FLAG(object->object.flags, _object_garbage_bit) && object->object.parent_object_index != NONE))
	{
		return FALSE;
	}
	if (!TEST_FLAG(_object_mask_unit, object->object.type))
	{
		return object->object.parent_object_index != NONE || n64_item_stands((struct item_datum const *)object);
	}
	if (unit->unit.player_index != NONE ||
		unit->unit.driver_object_index != NONE ||
		unit->unit.gunner_object_index != NONE ||
		!n64_animation_is_silent(animation_graph_index, &unit->unit.animation.soft_ping_animation) ||
		!n64_animation_is_silent(animation_graph_index, &unit->unit.animation.action_animation) ||
		!n64_animation_is_silent(animation_graph_index, &unit->unit.animation.overlay_action_animation))
	{
		return FALSE;
	}
	if (object->object.type == _object_type_biped)
	{
		struct biped_datum const *biped = (struct biped_datum const *)object;

		return !n64_last_pose_waits && biped->unit.current_weapon_index == NONE &&
			(!TEST_FLAG(biped->biped.flags, _biped_limp_body_physics_active_bit) ||
				biped->biped.limp_body_current_relaxation_iterations >= biped->biped.limp_body_max_relaxation_iterations);
	}
	for (child_index = object->object.first_child_object_index; child_index != NONE;)
	{
		struct object_datum const *child = object_get(child_index);

		if (!n64_object_same_again(child))
			return FALSE;
		child_index = child->object.next_object_index;
	}

	return TRUE;
}

/* what the clock moves for an object at rest, in its record and beside it. And the
tables of poses, where objects share the places by their numbers, hold what they would
after its update: an entry that it would have put out is found by another object, which
then keeps a pose that it would have made again. FALSE, with nothing done: its update
has more to do on this tick */
static boolean n64_resting_object_count_tick(
	struct object_header_datum *header,
	long object_index)
{
	struct object_datum *object = header->datum;
	struct n64_vehicle_pose *pose = NULL;
	long child_index;

	/* (a weapon's place in n64_last_poses: its update takes it back from the object
	that it shares it with) */
	if (header->type == _object_type_weapon &&
		n64_last_poses[DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) & 255].object_index != object_index)
	{
		return FALSE;
	}
	/* (a vehicle's place among the 12 poses, for its next step: its update gives it one
	that is free) */
	if (header->type == _object_type_vehicle)
	{
		pose = n64_vehicle_pose_get(object_index, game_time_get(), TRUE);
		if (pose && pose->object_index != object_index)
			return FALSE;
	}
	if (TEST_FLAG(_object_mask_unit, header->type) && !n64_unit_count_tick(object_index))
		return FALSE;
	if (pose)
		pose->time = game_time_get();
	if (header->type == _object_type_biped)
		++object->object.idle_ticks;
	if (header->type == _object_type_vehicle)
	{
		for (child_index = object->object.first_child_object_index; child_index != NONE;)
		{
			struct weapon_datum *weapon = (struct weapon_datum *)object_get(child_index);

			if (TEST_FLAG(weapon->item.flags, _item_attached_to_unit_bit))
				weapon->item.last_owned_time = game_time_get();
			/* (its pose is always made, whatever was made before: object_update) */
			if (!TEST_FLAG(weapon->object.flags, _object_do_not_recompute_node_matrices_bit))
				n64_child_pose_made(child_index, (struct object_datum *)weapon);
			child_index = weapon->object.next_object_index;
		}
	}
	if (TEST_FLAG(object->object.flags, _object_garbage_bit))
		++object_globals->active_garbage_object_count;

	return TRUE;
}

/* TRUE: the object's turn is done. The mix is asked at the start of a turn; one
like the last says that the object may have come to rest, and an update that
leaves it as it is proves it */
static boolean n64_object_rests(
	struct object_header_datum *header,
	long object_index)
{
	unsigned long long *const entry =
		&n64_resting_objects[DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) & (N64_RESTING_OBJECTS - 1)];
	unsigned long const state = (unsigned long)*entry & (unsigned long)~N64_RESTING_MIX;
	unsigned long long mix;
	boolean result = FALSE;

	if (state & N64_RESTING_WAIT)
	{
		--*entry;
		return FALSE;
	}
	if (!n64_object_may_rest(header))
		return FALSE;
	mix = n64_resting_mix(object_index, header->datum);
	if ((*entry & N64_RESTING_MIX) == mix)
	{
		unsigned long seed;
		unsigned long local_seed;

		if (state & N64_RESTING_PROVEN)
			return n64_resting_object_count_tick(header, object_index);
		seed = *get_global_random_seed_address();
		local_seed = *get_global_local_random_seed_address();
		object_update(object_index);
		if (header->identifier == DATUM_INDEX_TO_IDENTIFIER(object_index) &&
			seed == *get_global_random_seed_address() &&
			local_seed == *get_global_local_random_seed_address() &&
			n64_object_may_rest(header) &&
			n64_object_same_again(header->datum) &&
			n64_resting_mix(object_index, header->datum) == mix)
		{
			*entry = mix | N64_RESTING_PROVEN;
			return TRUE;
		}
		result = TRUE;
	}
	*entry = mix | MIN((state >> 4 & N64_RESTING_WAIT)*2 + 1, N64_RESTING_WAIT_MAXIMUM)*17;

	return result;
}

/* The list that objects_update holds lasts while the objects that share it take
turns one after another, weapons and equipment (1) or projectiles (2): dropped
before an object of another kind is updated. The kind of this one */
static short n64_object_list_kind(
	short type,
	short last_kind)
{
	short kind = TEST_FLAG(FLAG(_object_type_weapon) | FLAG(_object_type_equipment), type) ? 1 :
		type == _object_type_projectile ? 2 :
		0;

	if (kind != last_kind || !kind)
		n64_collision_item_list_drop();
	return kind;
}
#endif

void objects_update(
	void)
{
	static struct profile_section section = {"objects_update", NONE, TRUE};

	unsigned long *last_active_cluster_bits;
	unsigned long *active_cluster_bits;
	short cluster_count;
	short i;
	struct object_header_datum *object_header;

	boolean dont_update_object = ((game_time_get()&1)!=0) && game_players_are_double_speed();
#ifdef HALO_N64
	/* (the falling items' rays share it while they take turns, and so do the
	projectiles': collisions.c, n64_collision_item_list_take) */
	struct n64_near_list item_list;
	short list_kind = 0;
#endif

	profile_enter(section);
#ifdef HALO_N64
	/* (counted below: a round's start waits for them, port/n64/game/n64_game.c) */
	{
		extern int n64_objects_settling;

		n64_objects_settling = 0;
	}
	/* (behind the carnage report nobody sees them: they rest, from its
	second tick on -- in its first the players' units die, which
	game_engine.c only marks to be killed) */
	extern int n64_game_report_stands(void);
	static int stood;
	int const stands = n64_game_report_stands(), resting = stood && stands;

	stood = stands;
	long const now = game_time_get();
#endif

	object_globals->active_garbage_object_count = 0;
	
	last_active_cluster_bits = object_globals->last_active_cluster_bits;
	active_cluster_bits = object_globals->active_cluster_bits;
	cluster_count = global_structure_bsp_get()->clusters.count;

	memcpy(last_active_cluster_bits, active_cluster_bits, BIT_VECTOR_SIZE_IN_BYTES(cluster_count));
	memcpy(active_cluster_bits, players_get_combined_pvs(), BIT_VECTOR_SIZE_IN_BYTES(cluster_count));

	if (csmemcmp(last_active_cluster_bits, active_cluster_bits, BIT_VECTOR_SIZE_IN_BYTES(cluster_count)))
	{
		object_header = (struct object_header_datum *)object_header_data->data;
		for (i = 0; i<object_header_data->count; ++object_header)
		{
			if (object_header->identifier &&
				TEST_FLAG(object_header->flags, _object_header_automatically_deactivate_bit) &&
				TEST_FLAG(object_header->flags, _object_header_connected_to_map_bit))
			{
				if (TEST_FLAG(object_header->flags, _object_header_active_bit))
				{
					match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 369, object_header->cluster_index!=NONE);
					if (!BIT_VECTOR_TEST_FLAG(active_cluster_bits, object_header->cluster_index))
					{
						if (TEST_FLAG(object_header->datum->object.flags, _object_deleted_when_deactivated_bit))
						{
							object_delete_initial_recursive(i, FALSE);
						}
						else
						{
							object_deactivate(i);
						}
					}
				}
				else if (
					!TEST_FLAG(object_header->flags, _object_header_child_bit) &&
					object_header->cluster_index != NONE &&
					BIT_VECTOR_TEST_FLAG(active_cluster_bits, object_header->cluster_index)
				)
				{
					object_activate(i);
				}
			}

			++i;
		}

		structure_decals_update(
			last_active_cluster_bits,
			active_cluster_bits,
			cluster_count);
	}

#ifdef HALO_N64
	n64_collision_item_list_hold(&item_list);
#endif
	object_header = (struct object_header_datum *)object_header_data->data;
	for (i = 0; i<object_header_data->count; ++object_header)
	{
#ifdef HALO_N64
		/* (scenery that only waits, and not its turn: nothing below is for it) */
		if (((now + i) & 3) && (n64_objects_still[i >> 5] >> (i & 31) & 1))
		{
			++i;
			continue;
		}
#endif
		if (object_header->identifier)
		{
			if (TEST_FLAG(object_header->flags, _object_header_active_bit) &&
				!TEST_FLAG(object_header->flags, _object_header_being_created_bit))
			{
				long object_index = DATUM_INDEX_NEW(i, object_header->identifier);
				match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 416, object_get(object_index)->object.parent_object_index==NONE);
				match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 417, object_get(object_index)->object.next_object_index==NONE);
			
				if ((!dont_update_object ||
					TEST_FLAG(_object_mask_unit, object_header->type) &&
					unit_get(object_index)->unit.player_index!=NONE)
#ifdef HALO_N64
					&& !resting
					/* (idle: every fourth tick, staggered) */
					&& (!((now + i) & 3) || !n64_object_idle(object_header, i))
#endif
					)
				{
#ifdef HALO_N64
					/* timed by type, with "debug_stats" (port/n64/game/n64_game.c
					logs the sums) */
					extern unsigned long n64_ticks(void);
					extern unsigned long n64_object_type_time[16], n64_object_type_count[16];
					int const timed = n64_objects_timed();
					unsigned long n64_start = timed ? n64_ticks() : 0;

					list_kind = n64_object_list_kind(object_header->type, list_kind);
					/* a holstered weapon off its turn: its own update only */
					if (((game_time_get() + i) & 3) && n64_object_holstered(object_header) &&
						!TEST_FLAG(object_header->flags, _object_header_do_not_update_bit))
					{
						object_type_update(object_index);
					}
					else if (!n64_object_stands(object_header, i) && !n64_object_rests(object_header, object_index))
						object_update(object_index);
					if (timed)
					{
						n64_object_type_time[object_header->type & 15] += n64_ticks() - n64_start;
						n64_object_type_count[object_header->type & 15]++;
					}
					/* (a vehicle not at rest: a round's start waits for it,
					port/n64/game/n64_game.c) */
					if (object_header->type == _object_type_vehicle &&
						!TEST_FLAG(((struct object_datum *)object_header->datum)->object.flags, _object_at_rest_bit))
					{
						extern int n64_objects_settling;

						n64_objects_settling++;
					}
#else
					object_update(object_index);
#endif
				}
			}
		}
		++i;
	}

	object_header = (struct object_header_datum *)object_header_data->data;
	for (i = 0; i<object_header_data->count; ++object_header)
	{
#ifdef HALO_N64
		/* (none of the three flags is set: of a whole word of objects at once) */
		unsigned long const marked = n64_objects_marked[i >> 5] >> (i & 31);

		if (!(marked & 1))
		{
			short const step = marked ? 1 : 32 - (i & 31);

			i += step;
			object_header += step - 1;
			continue;
		}
		n64_objects_marked[i >> 5] &= ~(1UL << (i & 31));
#endif
		if (object_header->identifier)
		{
#ifdef HALO_N64
			/* (cleared only where it is set -- one object attached this tick,
			if any: a store to every header dirtied each of their cache lines,
			and each was written back to memory later, every tick) */
			if (TEST_FLAG(object_header->flags, _object_header_do_not_update_bit))
#endif
			SET_FLAG(object_header->flags, _object_header_do_not_update_bit, FALSE);

			if (TEST_FLAG(object_header->flags, _object_header_being_created_bit))
			{
				SET_FLAG(
					object_header->flags,
					_object_header_being_created_bit,
					FALSE);
#ifdef HALO_N64
				list_kind = n64_object_list_kind(object_header->type, list_kind);
#endif
				object_update(DATUM_INDEX_NEW(i, object_header->identifier));
			}

			if (TEST_FLAG(object_header->flags, _object_header_being_deleted_bit))
			{
				object_delete_recursive(DATUM_INDEX_NEW(i, object_header->identifier), FALSE);
			}
		}
		++i;
	}
#ifdef HALO_N64
	n64_collision_item_list_hold(NULL);
#endif

	objects_garbage_collection();

	profile_exit(section);

	return;
}

boolean debug_objects_bounding_spheres = TRUE;
boolean debug_objects_collision_models = TRUE;

void objects_memory_compact(
	void)
{
	objects_garbage_collection();
	memory_pool_compact(object_memory_pool);
	return;
}

/* ---------- private code */

static void object_connect_lights(
	long object_index,
	boolean disconnect,
	boolean reconnect)
{
#ifdef HALO_N64
	/* the N64 draws no dynamic lights: an object's lights are never made,
	which saved 40% of every tick (their cluster lists were recomputed for
	every object that carries one) */
	return;
#endif
	struct object_datum *object = object_get(object_index);

	if (TEST_FLAG(object->object.flags, _object_has_attached_lights_bit))
	{
		short i;
		struct object_definition *object_definition = object_definition_get(object->definition_index);
		
		for (i =0; i<object_definition->object.attachments.count; ++i)
		{
			if (!object->object.attachment_types[i] && object->object.attachment_indices[i]!=NONE)
			{
				if (disconnect)
				{
					light_disconnect_from_map(object->object.attachment_indices[i]);
				}
				if (reconnect)
				{
					light_reconnect_to_map(object->object.attachment_indices[i]);
				}
			}
		}
	}

	return;
}

static void object_name_list_allocate(
	void)
{
	object_name_list = (long*)game_state_malloc("object name list", NULL, MAXIMUM_OBJECT_NAMES_PER_SCENARIO * sizeof(*object_name_list));
	match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 4072, object_name_list);

	return;
}

static void object_name_list_free(
	void)
{
	// Bungie never free'd this properly

	return;
}

static void object_name_list_clear(
	void)
{
	memset(object_name_list, NONE, MAXIMUM_OBJECT_NAMES_PER_SCENARIO * sizeof(*object_name_list));

	return;
}

static void object_name_list_new(
	long object_index,
	short name_index)
{
	struct object_datum *object = object_get(object_index);

	match_assert(
		"c:\\halo\\SOURCE\\objects\\objects.c",
		4099,
		name_index>=0 && name_index<MAXIMUM_OBJECT_NAMES_PER_SCENARIO);

	if (object_name_list[name_index]==NONE)
	{
		object_name_list[name_index] = object_index;
		object->object.name_index = name_index;
	}
	else
	{
		error(
			_error_silent,
			"an object with the name '%s' already exists!", 
			TAG_BLOCK_GET_ELEMENT(&global_scenario_get()->object_names, name_index, struct scenario_object_name)->name);
	}

	return;
}

static void object_name_list_delete(
	long object_index)
{
	struct object_datum *object = object_get(object_index);

	if (object->object.name_index!=NONE)
	{
		short i;
		struct scenario *scenario = global_scenario_get();
		object->object.name_index = NONE;

		for (i =0; i<scenario->object_names.count; ++i)
		{
			if (object_name_list[i]==object_index)
			{
				object_name_list[i] = NONE;
			}
		}
	}

	return;
}

static long object_name_list_lookup(
	short name_index)
{
	return VALID_INDEX(name_index, MAXIMUM_OBJECT_NAMES_PER_SCENARIO) ? object_name_list[name_index] : NONE;
}

static long recursive_object_adder(
	long object_index,
	boolean(*add_object_function)(long, void *),
	void *custom_data,
	long object_count,
	long maximum_count,
	long *object_indices)
{
	struct object_datum *object = object_get(object_index);
	
	if (object_count<maximum_count)
	{
		if (!add_object_function || add_object_function(object_index, custom_data))
		{
			object_indices[object_count++] = object_index;
		}
		
		if (object->object.first_child_object_index!=NONE)
		{
			object_count = recursive_object_adder(
				object->object.first_child_object_index,
				add_object_function,
				custom_data,
				object_count,
				maximum_count,
				object_indices);
		}

		if (object->object.next_object_index!=NONE)
		{
			object_count = recursive_object_adder(
				object->object.next_object_index,
				add_object_function,
				custom_data,
				object_count,
				maximum_count,
				object_indices);
		}
	}

	return object_count;
}

static long sort_dumps(
	struct dump_datum const *dump1,
	struct dump_datum const *dump2)
{
	long result;
	if (dump1->total_size < dump2->total_size)
	{
		result = 1;
	}
	else if (dump1->total_size <= dump2->total_size)
	{
		result = 0;
	}
	else
	{
		result = -1;
	}

	return result;
}

static void object_add_to_dump(
	long object_index,
	struct dump_datum *dump)
{
	long parent_index;
	struct object_datum *parent;
	struct object_header_datum *header = object_header_get(object_index);
	struct object_datum *object = object_get(object_index);


	if (header->data_size>dump->maximum_size)
	{
		dump->maximum_size = header->data_size;
	}

	dump->total_size+= header->data_size;
	dump->count++;

	if (TEST_FLAG(header->flags, _object_header_active_bit))
	{
		dump->active_count++;
	}

	if (TEST_FLAG(object->object.flags, _object_garbage_bit))
	{
		dump->garbage_count++;
	}

	if (TEST_FLAG(object->object.damage_flags, _object_dead_bit))
	{
		dump->dead_count++;
	}

	if (TEST_FLAG(object->object.flags, _object_at_rest_bit))
	{
		dump->at_rest_count++;
	}

	parent_index = object_get_ultimate_parent(object_index);
	parent = object_get(parent_index);
	if (TEST_FLAG(parent->object.flags, _object_outside_of_map_bit) || parent->object.location.cluster_index==NONE)
	{
		dump->outside_map_count++;
	}
	return;
}

static void object_dump_write(
	FILE *stream,
	struct dump_datum *dump)
{
	const char *name = "unknown";
	if (dump->definition_index!=NONE)
	{
		name = tag_get_name(dump->definition_index);
	}
	else
	{
		if (dump->object_type!=NONE)
		{
			name = object_type_get_name(dump->object_type);
		}
	}

	fprintf(
		stream,
		"% 6d (% 6d) [% 7d/% 7d/% 7d/% 7d] % 7d % 7d %s\r\n",
		dump->count,
		dump->active_count,
		dump->garbage_count,
		dump->dead_count,
		dump->outside_map_count,
		dump->at_rest_count,
		dump->maximum_size,
		dump->total_size,
		name);

	return;
}

static short object_find_region_permutations_available_with_variant(
	struct model_region *region,
	short variant_number,
	short *available_indices)
{
	short i;
	short result = 0;

	for (i = 0; i<region->permutations.count; i++)
	{
		struct model_region_permutation* permutation = TAG_BLOCK_GET_ELEMENT(
			&region->permutations,
			i,
			struct model_region_permutation);
		if (!TEST_FLAG(permutation->flags, _model_region_permutation_cannot_be_chosen_randomly_bit))
		{
			if (permutation->variant_number==variant_number ||
				variant_number==NONE && permutation->variant_number< 100)
			{
				available_indices[result++] = i;
			}
		}
	}

	return result;
}

static boolean object_select_random_region_permutations_by_variant(
	long object_index,
	struct model *model,
	short variant_number)
{
	short available_permutation_indices[32];
	short region_index;

	struct object_datum *object = object_get(object_index);
	boolean result = TRUE;

	for (region_index =0; region_index<model->regions.count; region_index++)
	{
		struct model_region *region = TAG_BLOCK_GET_ELEMENT(&model->regions, region_index, struct model_region);
		short permutation_index = object_find_region_permutations_available_with_variant(region, variant_number, available_permutation_indices);
		
		if (permutation_index==0 && variant_number!=NONE)
		{
			permutation_index = object_find_region_permutations_available_with_variant(region, 0, available_permutation_indices);
		}

		if (!permutation_index)
		{
			object->object.region_permutations[region_index] = 0;
			result = FALSE;
		}
		else
		{
			short permutation_num = permutation_index==1 ? 0 : random_range(0, permutation_index);
			object->object.region_permutations[region_index] = available_permutation_indices[permutation_num];
		}
	}

	return result;
}

static short object_determine_variant_number(
	long object_index,
	struct model *model)
{
	short region_index;

	struct object_datum *object = object_get(object_index);
	short result = 0;

	for (region_index =0; region_index<model->regions.count&& !result; region_index++)
	{
		struct model_region* region = TAG_BLOCK_GET_ELEMENT(&model->regions, region_index, struct model_region);
		if (object->object.region_permutations[region_index] < region->permutations.count)
		{
			result = TAG_BLOCK_GET_ELEMENT(
				&region->permutations,
				object->object.region_permutations[region_index],
				struct model_region_permutation
			)->variant_number;
		}
	}

	return result;
}

static void object_choose_random_region_permutations(long object_index)
{
	struct object_datum *object = object_get(object_index);
	struct object_definition *object_definition = object_definition_get(object->definition_index);

	if (object_definition->object.model.index!=NONE)
	{
		struct model* model = model_definition_get(object_definition->object.model.index);
		if (object->object.variant_number <= 0 ||
			!object_select_random_region_permutations_by_variant(object_index, model, object->object.variant_number))
		{
			object_select_random_region_permutations_by_variant(object_index, model, NONE);
			object->object.variant_number = object_determine_variant_number(object_index, model);
			if (object->object.variant_number > 0)
			{
				object_select_random_region_permutations_by_variant(object_index, model, object->object.variant_number);
			}
		}
	}

	return;
}

static void object_add_to_list(
	long *first_object_reference,
	long object_index)
{
	struct object_datum *object = object_get(object_index);
	object->object.next_object_index = *first_object_reference;
	*first_object_reference = object_index;

	return;
}

static void object_remove_from_list(
	long *first_object_reference,
	long object_index)
{
	while (*first_object_reference!=NONE)
	{
		struct object_datum *object = object_get(*first_object_reference);

		if (*first_object_reference==object_index)
		{
			*first_object_reference = object->object.next_object_index;
			object->object.next_object_index = NONE;
			break;
		}

		first_object_reference = &object->object.next_object_index;

		match_assert("c:\\halo\\SOURCE\\objects\\objects.c", 3179, *first_object_reference!=NONE);
	}
	
	return;
}

static void attachments_delete(
	long object_index)
{
	short attachment_index;
	struct object_datum *object = object_get(object_index);
	struct object_definition *object_definition = object_definition_get(object->definition_index);

	for (attachment_index =0; attachment_index<object_definition->object.attachments.count; ++attachment_index)
	{
		if (object->object.attachment_types[attachment_index]!=NONE &&
			object->object.attachment_indices[attachment_index]!=NONE)
		{
			switch (object->object.attachment_types[attachment_index])
			{
			case _object_attachment_type_light:
				light_delete(object->object.attachment_indices[attachment_index]);
				break;
			case _object_attachment_type_looping_sound:
				game_looping_sound_delete(object->object.attachment_indices[attachment_index]);
				break;
			case _object_attachment_type_effect:
				effect_delete(object->object.attachment_indices[attachment_index]);
				break;
			case _object_attachment_type_contrail:
				object_compute_node_matrices(object_index);
				contrail_owner_collision(object->object.attachment_indices[attachment_index], TRUE, 0.f);
				break;
			case _object_attachment_type_particle_system:
				particle_system_orphan(object->object.attachment_indices[attachment_index]);
				break;
			default:
				break;
			}
		}
	}

	return;
}

static void object_create_attachments(
	long object_index)
{
	struct object_datum *object = object_get(object_index);
	struct object_definition *object_definition = object_definition_get(object->definition_index);

	widgets_new(object_index);
	attachments_new(object_index);

	return;
}

static void object_delete_attachments(
	long object_index)
{
	struct object_datum *object = object_get(object_index);
	struct object_definition *object_definition = object_definition_get(object->definition_index);

	object_type_definition_get(object->object.type);
	widgets_delete(object_index);
	attachments_delete(object_index);

	return;
}

static void object_delete_recursive(
	long object_index,
	boolean delete_siblings)
{
	struct object_datum *object = object_get(object_index);
	struct object_definition *object_definition = object_definition_get(object->definition_index);

	if (TEST_FLAG(object->object.flags, _object_garbage_bit))
	{
		object_set_garbage(object_index, FALSE);
	}

	object_deleted_procs_call(object_index);
	if (object->object.first_child_object_index!=NONE)
	{
		object_delete_recursive(object->object.first_child_object_index, TRUE);
	}

	if (delete_siblings && object->object.next_object_index!=NONE)
	{
		object_delete_recursive(object->object.next_object_index, TRUE);
	}

	object_deactivate(object_index);
	object_delete_attachments(object_index);

	if (TEST_FLAG(object->object.flags, _object_connected_to_map_bit))
	{
		object_disconnect_from_map(object_index);
	}
	
	object_type_delete(object_index);
	object_header_delete(object_header_data, object_index);

	return;
}

static void object_compute_function_values(
	long object_index)
{
	short function_index;

	struct object_datum *object = object_get(object_index);
	struct object_definition *object_definition = object_definition_get(object->definition_index);
	real huh = (57 * DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) + game_time_get()) * 0.033333335f;

	for (function_index = 0; function_index<object_definition->object.functions.count; ++function_index)
	{
		real value;
		real output;

		struct object_function_definition* function = TAG_BLOCK_GET_ELEMENT(
			&object_definition->object.functions,
			function_index,
			struct object_function_definition);
		boolean function_is_active = TRUE;
		real period = function->runtime_one_over_period;

		if (function->scale_period_by_function_index)
		{
			real function_value = OBJECT_INCOMING_FUNCTION_GET_VALUE(object, function->scale_period_by_function_index);
			if (function_value>0.f)
			{
				period = period/function_value;
			}
		}

		value = periodic_function_evaluate(function->function_type, huh*period);

		if (function->scale_function_by_function_index)
		{
			value*= OBJECT_INCOMING_FUNCTION_GET_VALUE(object, function->scale_function_by_function_index);
		}

		if (TEST_FLAG(function->flags, _object_function_invert_function_bit))
		{
			value = 1.f-value;
		}

		if (function->wobble_magnitude!=0.f)
		{
			real val = periodic_function_evaluate(function->wobble_function_type, huh*function->wobble_period);
			value+= (2.f*function->wobble_magnitude * (val-0.5f));
		}

		if (function->square_wave_threshold!=0.f)
		{
			value = value>function->square_wave_threshold ? 1.f : 0.f ;
		}

		if (function->step_count>1)
		{
#ifdef HALO_N64
			/* (float floor and fmod, to the bit: the double ones were library
			calls for every function of every object each tick) */
			real floor_value = n64_floorf(function->step_count*value);
#else
			real floor_value = floor(function->step_count*value);
#endif
			value = floor_value*function->runtime_reciprocal_step_count;
		}

		if (function->runtime_reciprocal_sawtooth_count>0.f)
		{
#ifdef HALO_N64
			value = fmodf(value, function->runtime_reciprocal_sawtooth_count);
#else
			value = fmod(value, function->runtime_reciprocal_sawtooth_count);
#endif
		}

		if (function->add_function_index)
		{
			value+= OBJECT_INCOMING_FUNCTION_GET_VALUE(object, function->add_function_index);
			value = MIN(value, 1.f);
		}

		if (function->scale_result_by_function_index)
		{
			value*= OBJECT_INCOMING_FUNCTION_GET_VALUE(object, function->scale_result_by_function_index);
		}

		output = transition_function_evaluate(function->map_result_to_transition_function, value);

		if (function->scale_by>0.f)
		{
			output*= function->scale_by;
		}

		if (function->bounds_mode==_object_function_scale_to_fit_bounds)
		{
			output*= (function->upper_bound-function->lower_bound);
			output+= function->lower_bound;

			if (function->lower_bound+_real_epsilon>=output)
			{
				function_is_active = TEST_FLAG(function->flags, _object_function_does_not_deactivate_below_lower_bound_bit);
			}
		}
		else
		{
			if (function->lower_bound+_real_epsilon>=output)
			{
				output = function->lower_bound;
				function_is_active = TEST_FLAG(function->flags, _object_function_does_not_deactivate_below_lower_bound_bit);
			}

			if (output>function->upper_bound)
			{
				output = function->upper_bound;
			}

			if (function->bounds_mode==_object_function_clip_to_bounds_and_normalize)
			{
				output = (output-function->lower_bound)*function->runtime_reciprocal_bounds_range;
			}
		}

		if (function->turn_off_with_function_index!=NONE &&
			!TEST_FLAG(object->object.functions_active_flags, function->turn_off_with_function_index))
		{
			function_is_active = FALSE;
		}

		if (TEST_FLAG(function->flags, _object_function_clip_to_bounds_and_normalize))
		{
#ifdef HALO_N64
			output = n64_fraction(output+object->object.outgoing_function_values[function_index]);
#else
			output = fmod(output+object->object.outgoing_function_values[function_index], 1.f);
#endif
		}

		object->object.outgoing_function_values[function_index] = output;
		SET_FLAG(object->object.functions_active_flags, function_index, function_is_active);
	}

	return;
}

#ifdef HALO_N64
/* The colors that object_compute_change_colors last made from a definition's
two and a function's value. Nearly every time the value is the one that it was
the tick before, 0 or 1 above all, and objects of one kind share it: the same
numbers again, without the way through hue and saturation. A definition is the
map's, which does not change while it plays; a new map forgets them all. */
static struct
{
	struct object_change_color_definition const *definition; /* (NULL: none) */
	unsigned long factor; /* (its bits) */
	union real_rgb_color color;
} n64_change_colors[32];

static void n64_change_colors_forget(
	void)
{
	csmemset(n64_change_colors, 0, sizeof(n64_change_colors));

	return;
}

static void n64_change_color_interpolate(
	union real_rgb_color *result,
	struct object_change_color_definition const *definition,
	real factor)
{
	unsigned long const bits = *(unsigned long const *)&factor;
	long const slot = ((unsigned long)definition >> 2 ^ bits >> 19 ^ bits >> 24) & (NUMBEROF(n64_change_colors) - 1);

	if (n64_change_colors[slot].definition != definition || n64_change_colors[slot].factor != bits)
	{
		union real_rgb_color color;

		/* (for a hue outside the circle rgb_colors_interpolate leaves the
		color as it was: that is no answer to keep) */
		*(unsigned long *)&color.red = 0xFFFFFFFF;
		rgb_colors_interpolate(
			&color,
			definition->scale_flags,
			&definition->color_lower_bound,
			&definition->color_upper_bound,
			factor);
		if (*(unsigned long const *)&color.red == 0xFFFFFFFF)
			return;
		n64_change_colors[slot].definition = definition;
		n64_change_colors[slot].factor = bits;
		n64_change_colors[slot].color = color;
	}
	*result = n64_change_colors[slot].color;

	return;
}
#endif

static void object_compute_change_colors(
	long object_index)
{
	struct object_datum *object = object_get(object_index);
	struct object_definition *object_definition = object_definition_get(object->definition_index);

	if (TEST_FLAG(object_definition->object.runtime_flags, _object_runtime_scaled_change_colors_bit))
	{
		short cc_index;
		for (cc_index = 0; cc_index<object_definition->object.change_colors.count; cc_index++)
		{
			struct object_change_color_definition *change_color = TAG_BLOCK_GET_ELEMENT(
				&object_definition->object.change_colors,
				cc_index,
				struct object_change_color_definition);

			if (change_color->scaled_by)
			{
#ifdef HALO_N64
				n64_change_color_interpolate(
					&object->object.outgoing_change_colors[cc_index],
					change_color,
					OBJECT_INCOMING_FUNCTION_GET_VALUE(object, change_color->scaled_by));
#else
				rgb_colors_interpolate(
					&object->object.outgoing_change_colors[cc_index],
					change_color->scale_flags,
					&change_color->color_lower_bound,
					&change_color->color_upper_bound,
					OBJECT_INCOMING_FUNCTION_GET_VALUE(object, change_color->scaled_by));
#endif
			}

			if (change_color->darken_by)
			{
				const real scale = OBJECT_INCOMING_FUNCTION_GET_VALUE(object, change_color->darken_by);
				object->object.outgoing_change_colors[cc_index].red*= scale;
				object->object.outgoing_change_colors[cc_index].green*= scale;
				object->object.outgoing_change_colors[cc_index].blue*= scale;
			}

			object->object.outgoing_change_colors[cc_index].red = PIN(
				object->object.outgoing_change_colors[cc_index].red, 
				0.f,
				1.f);
			object->object.outgoing_change_colors[cc_index].green = PIN(
				object->object.outgoing_change_colors[cc_index].green,
				0.f,
				1.f);
			object->object.outgoing_change_colors[cc_index].blue = PIN(
				object->object.outgoing_change_colors[cc_index].blue,
				0.f,
				1.f);
		}
	}

	return;
}
