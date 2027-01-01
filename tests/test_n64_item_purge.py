"""The purge of old items, the spawn of new ones, the search for objects of a type, the deletion of an object and the items' scales
(source/game, source/objects, source/units, source/items): the N64's quicker ways against the plain ones in the same files, on random
matches. The game's own functions are cut from its files and compiled for this machine twice, with HALO_N64 and without; after each
tick both must have the same objects, times, weapon slots, targets and scales. No map is needed. Faults put into the N64's code on
purpose must be found."""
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
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define long int /* (the N64's: 32 bits) */
typedef int boolean; typedef float real; typedef unsigned char byte;
enum { FALSE, TRUE, NONE = -1 };
#define FLAG(bit) (1U << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define SET_FLAG(flags, bit, value) ((value) ? ((flags) |= FLAG(bit)) : ((flags) &= ~FLAG(bit)))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define NUMBEROF(a) ((int)(sizeof(a) / sizeof((a)[0])))
#define csmemset memset
#define n64_resting_objects_forget()
#define match_assert(file, line, what)
#define match_vassert(file, line, what, text)
#define data_verify(data)
#define BIT_VECTOR_SIZE_IN_LONGS(count) (((count) + 31) >> 5)
#define DATUM_INDEX_NEW(absolute, identifier) ((int)((unsigned)(unsigned short)(identifier) << 16 | (unsigned short)(absolute)))
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(index) ((index) & 0xFFFF)
#define TICKS_PER_SECOND 30
enum { MAXIMUM_OBJECTS_PER_MAP = 128, MAXIMUM_WEAPONS_PER_UNIT = 4 };
#define OBJECT_ITERATOR_SIGNATURE 0x86868686U
enum { _object_type_biped, _object_type_vehicle, _object_type_weapon, _object_type_equipment, _object_type_garbage, _object_type_projectile,
	_object_type_scenery, NUMBER_OF_OBJECT_TYPES = 12 };
enum { _object_mask_biped = 1, _object_mask_unit = 3, _object_mask_weapon = 4, _object_mask_item = 4 | 8 | 16, _object_mask_projectile = 32, _object_mask_all = -1 };
enum { _item_attached_to_unit_bit, _item_belongs_to_player_bit, _item_on_structure_bit, _item_does_not_accelerate_bit, _equipment_created_at_rest_bit = 0 };
enum { _object_dead_bit = 2, _object_at_rest_bit = 5, _object_connected_to_map_bit = 11, _object_dynamic_lighting_recompute_bit = 13, _object_static_lighting_recompute_bit, _object_garbage_bit = 16 };
enum { _object_header_being_deleted_bit = 3, _object_mask_cannot_interpolate = 0 };
struct object_datum
{
	int definition_index; int is_flag;
	struct { unsigned flags, damage_flags; short idle_ticks; int type, umbrella_shield_object_index, parent_object_index, first_child_object_index, next_object_index,
		owner_player_index; real scale; struct { int leaf_index; short cluster_index; } location; } object;
	struct { unsigned flags; int last_owned_time, ignore_object_index; } item;
	struct { int target_object_index; } projectile;
	struct { int player_index, grenade_object_index, driver_object_index, gunner_object_index, weapon_object_indices[4], weapon_last_used_at_game_time[4], equipment_object_index,
		delayed_damage_attacker_object_index; short desired_weapon_index, current_weapon_index; } unit;
};
#define item_datum object_datum
#define unit_datum object_datum
#define weapon_datum object_datum
#define projectile_datum object_datum
struct object_header_datum { short identifier; byte flags, type; short data_size; int leaves; struct object_datum *datum; };
struct data_array { short count; void *data; };
struct object_iterator { unsigned signature, type_flags; byte flags; short absolute_index; int index; };
static struct object_header_datum headers[MAXIMUM_OBJECTS_PER_MAP];
static struct data_array table = { 0, headers }, *object_header_data = &table;
static int now;
static int game_time_get(void) { return now; }
static struct object_datum *object_try_and_get(int index)
{
	int at = index & 0xFFFF;
	return index != NONE && at < MAXIMUM_OBJECTS_PER_MAP && headers[at].identifier && DATUM_INDEX_NEW(at, headers[at].identifier) == index ? headers[at].datum : NULL;
}
static struct object_datum *object_get(int index)
{
	struct object_datum *object = object_try_and_get(index);
	if (!object) printf("no object %08x at tick %d\n", index, now), exit(2);
	return object;
}
#define item_get object_get
#define unit_get object_get
#define projectile_get object_get
#define object_header_get(index) (&headers[(index) & 0xFFFF])
static struct object_datum *weapon_try_and_get(int index)
{
	struct object_datum *object = object_try_and_get(index);
	return object && object->object.type == _object_type_weapon ? object : NULL;
}
static boolean weapon_is_flag(int index) { return object_get(index)->is_flag; }
static boolean unit_can_use_weapon(int unit, int weapon) { (void)unit; return object_get(weapon)->definition_index % 5 != 0; }
static boolean weapon_must_be_readied(int weapon) { return object_get(weapon)->definition_index % 7 == 0; }
void unit_handle_deleted_object(int unit_index, int deleted_object_index);
void projectile_handle_deleted_object(int projectile_index, int deleted_object_index);
/* (object_types.c: the units' and the projectiles' definitions have a function for it, the others none) */
static void object_type_handle_deleted_object(int index, int deleted)
{
	if (TEST_FLAG(_object_mask_unit, object_get(index)->object.type)) unit_handle_deleted_object(index, deleted);
	if (object_get(index)->object.type == _object_type_projectile) projectile_handle_deleted_object(index, deleted);
}
void object_delete_immediately(int index);
void objects_fix_for_deleted_object(int deleted_object_index);
/* what the births and the deletions of the game use: the table's and the memory's own functions, the lists of children; the map,
the lights and the sounds have nothing to do here */
static int datum_new(struct data_array *data)
{
	static short next; int at;
	for (at = 0; at < MAXIMUM_OBJECTS_PER_MAP && headers[at].identifier; at++) ;
	if (at == MAXIMUM_OBJECTS_PER_MAP) return NONE;
	if (!++next) next = 1;
	memset(&headers[at], 0, sizeof(headers[at])); headers[at].identifier = next; data->count = (short)MAX(data->count, at + 1);
	return DATUM_INDEX_NEW(at, next);
}
#define datum_new_at_index(data, index) NONE
#define datum_get(data, index) object_header_get(index)
static void datum_delete(struct data_array *data, int index)
{
	headers[index & 0xFFFF].identifier = 0;
	while (data->count > 0 && !headers[data->count - 1].identifier) data->count--;
}
#define memory_pool_block_allocate(pool, block, size) ((*(block) = malloc(size)) != NULL)
#define memory_pool_block_free(pool, block) free(*(block))
/* (what a new match can also clear: kept lists and counts that no function here reads) */
#define n64_change_colors_forget() ((void)0)
#define n64_still_objects_forget() ((void)0)
#define n64_clustered_projectiles_forget() ((void)0)
#define n64_projectile_links_forget() ((void)0)
#define n64_object_reaches_forget() ((void)0)
#define n64_render_forget_objects() ((void)0)
#define n64_object_unlist(object_index) ((void)0)
static long reach;
#define N64_OBJECT_REACH(object_index) reach
#define N64_OBJECT_REACH_UNKNOWN 0
int n64_view_total;
void n64_objects_seen_reset(void) {}
#define game_engine_running() FALSE
#define object_definition_get(index) NULL
static void deleted(int index);
#define object_deleted_procs_call deleted
static void object_disconnect_from_map(int index)
{
	struct object_datum *object = object_get(index); int *link;
	if (object->object.parent_object_index == NONE) return;
	for (link = &object_get(object->object.parent_object_index)->object.first_child_object_index; *link != index; link = &object_get(*link)->object.next_object_index) ;
	*link = object->object.next_object_index; object->object.parent_object_index = object->object.next_object_index = NONE;
}
#define object_set_visibility(index, visible) ((void)0)
#define object_name_list_delete(index) ((void)0)
#define object_deactivate(index) ((void)0)
#define object_delete_attachments(index) ((void)0)
#define object_type_delete(index) ((void)0)
#define object_start_interpolation(index, frames) ((void)0)
#define scenario_location_award_bonus(location) ((void)0)
#define damage_initialize_for_new_map() ((void)0)
#define widgets_initialize_for_new_map() ((void)0)
#define object_types_initialize_for_new_map() ((void)0)
#define lights_initialize_for_new_map() ((void)0)
#define object_name_list_clear() ((void)0)
#define cluster_partition_make_valid(partition) ((void)0)
static void data_make_valid(struct data_array *data)
{
	int at;
	for (at = 0; at < MAXIMUM_OBJECTS_PER_MAP; at++) free(headers[at].datum), memset(&headers[at], 0, sizeof(headers[at]));
	data->count = 0;
}
static struct { int last_active_cluster_bits[1], active_cluster_bits[1], pvs_activation_type, object_marker_initialized, first_garbage_object_index, active_garbage_object_count, last_garbage_warn_time; } the_globals, *object_globals = &the_globals;
static int global_object_marker, global_goal[1], n64_goal_render_types[1];
/* (without HALO_N64 the purge asks for an item's deletion at the end of the tick; the N64 has always deleted it at once) */
static void object_delete(int index)
{
	if (TEST_FLAG(_object_mask_item, object_get(index)->object.type)) object_delete_immediately(index);
	else headers[index & 0xFFFF].leaves = 1;
}
struct scenario_netgame_equipment { unsigned flags; int game_type[4]; short spawn_time; struct { int index; } item_collection; int position; };
struct item_collection_definition { short spawn_time; };
static struct scenario { struct { int count; struct scenario_netgame_equipment e[12]; } netgame_equipment; } the_scenario;
static struct item_collection_definition collections[12];
#define global_scenario_get() (&the_scenario)
#define TAG_BLOCK_GET_ELEMENT(block, index, type) (&(block)->e[index])
#define item_collection_definition_get(index) (&collections[index])
#define match_game_type(type, count, types) 1
#define game_engine_get_type() 0
static unsigned draws;
static int random_item(int collection) { draws = draws * 1664525U + 1013904223U; return (draws >> 16) % 100 + collection; }
struct object_placement_data { int definition_index, position; };
#define object_placement_data_new(placement, definition, owner) ((placement)->definition_index = (definition))
static int object_new(struct object_placement_data *placement);
#define object_set_garbage(index, garbage) ((void)0)
struct item_definition { struct { real scale; } item; };
static struct item_definition *item_definition_get(int index) { static struct item_definition definition; definition.item.scale = index % 3 ? 0.5f + index % 5 * 0.25f : 0.f; return &definition; }
static struct game_engine { void (*objective_weapon_update)(int index, struct object_datum *weapon); } slayer, *game_engine = &slayer;
static void update_weapon_inventory(int index) { (void)index; }
static void n64_objects_delete_items(int const *item_indices, short count);
static boolean n64_item_scales_stand;
'''

MATCHES = r'''
static uint64_t trace = 1469598103934665603ULL;
static void mix(int64_t value) { trace = (trace ^ (uint64_t)value) * 1099511628211ULL; }
static unsigned seed;
static int rnd(int count) { seed = seed * 1103515245U + 12345U; return (seed >> 16) % count; }
static long births, purged, taken, flags_told, most, targets_lost, children_gone;
static int pick(unsigned types)
{
	int list[MAXIMUM_OBJECTS_PER_MAP], count = 0, at;
	for (at = 0; at < table.count; at++) if (headers[at].identifier && TEST_FLAG(types, headers[at].type)) list[count++] = DATUM_INDEX_NEW(at, headers[at].identifier);
	return count ? list[rnd(count)] : NONE;
}
static int make(int type, int definition)
{
	int const index = object_header_new(object_header_data, NONE, sizeof(struct object_datum)); int k; struct object_datum *object;
	if (index == NONE) return NONE;
	header_gets_its_type(index, type);
	object_header_get(index)->flags = (byte)rnd(4), object = object_get(index);
	object->definition_index = definition, object->object.type = type, object->object.scale = 1.f, object->object.umbrella_shield_object_index = NONE;
	object->object.flags = FLAG(_object_connected_to_map_bit), object->object.parent_object_index = object->object.first_child_object_index = object->object.next_object_index = NONE;
	object->projectile.target_object_index = type == _object_type_projectile && rnd(3) ? pick(_object_mask_unit) : NONE; /* (always a unit: weapons.c) */
	object->unit.player_index = rnd(2) ? NONE : rnd(16); object->unit.grenade_object_index = object->unit.driver_object_index = object->unit.gunner_object_index = object->unit.equipment_object_index =
		object->unit.delayed_damage_attacker_object_index = object->unit.desired_weapon_index = object->unit.current_weapon_index = NONE;
	for (k = 0; k < 4; k++) object->unit.weapon_object_indices[k] = NONE;
	if (TEST_FLAG(_object_mask_item, type)) item_new(index);
	births++;
	return index;
}
static int object_new(struct object_placement_data *placement)
{
	int index = make(placement->definition_index & 1 ? _object_type_equipment : _object_type_weapon, placement->definition_index);
	mix(index); return index;
}
static void deleted(int index) /* (object_deleted_procs_call: objects_fix_for_deleted_object is the first of its functions) */
{
	int const target = pick(_object_mask_projectile), before = target == NONE ? NONE : object_get(target)->projectile.target_object_index;
	objects_fix_for_deleted_object(index); mix(index); mix(now);
	purged += TEST_FLAG(_object_mask_item, object_get(index)->object.type); children_gone += object_get(index)->object.parent_object_index != NONE;
	targets_lost += before != NONE && object_get(target)->projectile.target_object_index == NONE;
}
static void hold(int item, int unit) { item_in_unit_inventory(item, unit); taken++; }
static void flag_told(int index, struct object_datum *weapon) /* (its game's rules can take or drop a weapon) */
{
	mix(index); mix((int)(weapon->object.scale * 64)); flags_told++;
	if (!rnd(9)) hold(rnd(2) ? index : pick(_object_mask_weapon), rnd(2) ? pick(_object_mask_unit) : NONE);
}
static void new_map(void)
{
	int at;
	now = 0; objects_initialize_for_new_map(); game_engine_forgets(); slayer.objective_weapon_update = rnd(2) ? flag_told : NULL;
	the_scenario.netgame_equipment.count = 1 + rnd(12);
	for (at = 0; at < 12; at++)
	{
		struct scenario_netgame_equipment *place = &the_scenario.netgame_equipment.e[at];
		place->spawn_time = (short)(rnd(3) ? 0 : 1 + rnd(90)); place->item_collection.index = at; collections[at].spawn_time = (short)(rnd(3) ? 1 + rnd(60) : 0); place->flags = rnd(2);
	}
}
static void something_happens(void)
{
	int unit = pick(_object_mask_unit), item = pick(_object_mask_item), k; struct object_datum *u = unit == NONE ? NULL : object_get(unit), *i = item == NONE ? NULL : object_get(item);
	switch (rnd(13))
	{
	case 0: make(rnd(4) ? _object_type_biped : _object_type_vehicle, rnd(100)); break;
	case 1: for (k = rnd(30) ? 1 : 45; k; k--) if ((item = make(_object_type_weapon + rnd(3), rnd(100))) != NONE) object_get(item)->is_flag = object_get(item)->object.type == _object_type_weapon && !rnd(15); break;
	case 2: if (u && i && !TEST_FLAG(i->item.flags, _item_attached_to_unit_bit) && i->object.parent_object_index == NONE) /* (a unit takes it) */
		{
			k = rnd(5);
			if (k == 4 && u->unit.equipment_object_index == NONE) u->unit.equipment_object_index = item, hold(item, unit);
			if (k < 4 && u->unit.weapon_object_indices[k] == NONE && i->object.type == _object_type_weapon) u->unit.weapon_object_indices[k] = item, u->unit.weapon_last_used_at_game_time[k] = now, u->unit.current_weapon_index = (short)(rnd(3) ? k : NONE), hold(item, unit);
		} break;
	case 3: if (u) /* (and drops one) */
		{
			int *slot = (k = rnd(5)) < 4 ? &u->unit.weapon_object_indices[k] : &u->unit.equipment_object_index;
			if (*slot != NONE) hold(*slot, NONE), *slot = NONE;
		} break;
	case 4: if ((unit = pick(_object_mask_biped)) != NONE) object_get(unit)->object.damage_flags |= FLAG(_object_dead_bit); break;
	case 5: if ((unit = pick(_object_mask_biped)) != NONE) object_get(unit)->object.flags ^= FLAG(_object_at_rest_bit); break;
	case 6: if (u && !rnd(3)) /* (a unit goes, its things stay) */
		{
			for (k = 0; k < 4; k++) if (u->unit.weapon_object_indices[k] != NONE) hold(u->unit.weapon_object_indices[k], NONE);
			if (u->unit.equipment_object_index != NONE) hold(u->unit.equipment_object_index, NONE);
			object_delete_immediately(unit);
		} break;
	case 7: make(rnd(2) ? _object_type_projectile : _object_type_scenery, rnd(100)); break;
	case 8: if (u && i) *(rnd(2) ? &u->unit.grenade_object_index : &u->unit.delayed_damage_attacker_object_index) = item; break;
	case 9: objects_scripting_set_scale(item, 0.25f * (1 + rnd(9)), 0); break;
	case 10: case 11: /* (an item goes with another, as its child) */
		if (i && (k = pick(_object_mask_item)) != NONE && k != item && i->object.parent_object_index == NONE && i->object.first_child_object_index == NONE && !i->is_flag && !TEST_FLAG(i->item.flags, _item_attached_to_unit_bit))
		{
			struct object_datum *parent = object_get(k);
			if (parent->object.parent_object_index == NONE && !TEST_FLAG(parent->item.flags, _item_attached_to_unit_bit)) i->object.parent_object_index = k, i->object.next_object_index = parent->object.first_child_object_index, parent->object.first_child_object_index = item;
		} break;
	default: if ((k = pick(_object_mask_projectile | _object_mask_item)) != NONE && !object_get(k)->is_flag && !TEST_FLAG(object_get(k)->item.flags, _item_attached_to_unit_bit)) object_delete_immediately(k); break;
	}
}
int main(int count, char **words)
{
	int match, tick, at, k, matches = atoi(words[count - 1]);
	for (match = 1; match <= matches; match++)
	{
		int const busy = 1 + rnd(40), quiet_from = rnd(6000);
		seed = match * 2654435761U; draws = match; new_map();
		for (tick = 0; tick < 6000; tick++, now++)
		{
			long const before = purged;
			if (!rnd(5000)) new_map();
			if ((tick < quiet_from || !rnd(200)) && rnd(40) < busy) something_happens();
			game_engine_update_weapons(); game_engine_update_purge(); game_engine_update_item_spawn();
			most = MAX(most, purged - before);
			for (at = 0; at < table.count; at++) if (headers[at].identifier)
			{
				struct object_datum *object = headers[at].datum;
				if (headers[at].type == _object_type_biped) object->object.idle_ticks = TEST_FLAG(object->object.damage_flags, _object_dead_bit) && TEST_FLAG(object->object.flags, _object_at_rest_bit) ? object->object.idle_ticks + 1 : 0;
				if (TEST_FLAG(object->item.flags, _item_attached_to_unit_bit) && TEST_FLAG(_object_mask_item, headers[at].type) && ((tick >> 6) + at) % 3) object->item.last_owned_time = now;
				if (headers[at].leaves) object_delete_immediately(DATUM_INDEX_NEW(at, headers[at].identifier));
			}
			mix(draws); mix(table.count);
			for (at = 0; at < table.count; at++) if (headers[at].identifier)
			{
				struct object_datum *object = headers[at].datum;
				mix(at); mix(headers[at].identifier); mix(object->item.last_owned_time); mix(object->item.flags); mix(object->object.idle_ticks); mix((int)(object->object.scale * 64)); mix(object->projectile.target_object_index);
				for (k = 0; k < 4; k++) mix(object->unit.weapon_object_indices[k]);
				mix(object->unit.equipment_object_index); mix(object->unit.grenade_object_index); mix(object->unit.delayed_damage_attacker_object_index);
				mix(object->unit.current_weapon_index); mix(object->unit.desired_weapon_index);
			}
			if (tick % 17 == 0) /* (the search alone, with births and deletions while it goes) */
			{
				struct object_iterator iterator; object_iterator_new(&iterator, rnd(4096), (byte)rnd(4));
				while (object_iterator_next(&iterator))
				{
					mix(iterator.index); mix(iterator.absolute_index);
					if (!rnd(9)) make(rnd(7), rnd(100));
					if (!rnd(9) && (k = pick(_object_mask_projectile | FLAG(_object_type_scenery))) != NONE) object_delete_immediately(k);
				}
				mix(iterator.absolute_index);
			}
		}
		printf("match %d %016" PRIx64 "\n", match, trace);
	}
	printf("births %d, items gone %d (most in a tick %d), taken or dropped %d, flags told %d, targets lost %d, children gone %d\n", births, purged, most, taken, flags_told, targets_lost, children_gone);
	return births < 30000 || purged < 10000 || most < 33 || taken < 10000 || flags_told < 1000 || targets_lost < 10 || children_gone < 1000;
}
'''


def function(text, head):
    """a function's definition, from its first line to the brace that ends it"""
    for found in re.finditer('^' + re.escape(head), text, re.M):
        brace, end = text.find('\n{', found.start()), text.find(';', found.start())
        if brace != -1 and (end == -1 or brace < end):
            return text[found.start():text.index('\n}\n', brace) + 3]
    raise AssertionError('not found: ' + head)


@unittest.skipIf(CC is None, 'no C compiler')
class ItemPurgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        objects, units, engine, items, projectiles = ((SOURCE / name).read_text(encoding='latin-1').replace('\r\n', '\n')
                                                      for name in ('objects/objects.c', 'units/units.c', 'game/game_engine.c', 'items/items.c', 'items/projectiles.c'))
        bits = objects[objects.index('/* The objects of each type, a bit'):objects.index('void *object_iterator_next(')]
        shared = [function(units, 'static short unit_weapon_next_index('), function(units, 'void unit_handle_deleted_object('),
                  function(projectiles, 'void projectile_handle_deleted_object(')]
        # (a birth: object_new's own lines that give the header its type; a new game: game_engine_initialize_for_new_map's own lines)
        typed = objects[objects.index('\t\t\tobject_header->type = object_definition->object.type;\n'):objects.index('\t\t\tobject->definition_index = definition_index;\n')]
        forgets = engine[engine.index('\t\tcsmemset(global_goal, 0, sizeof(global_goal));\n'):engine.index('\t\tgame_engine_globals.next_team_index = 0;\n')]
        births = ['static void header_gets_its_type(long object_index, int type)\n{\n\tstruct object_header_datum *object_header = object_header_get(object_index);\n'
                  + typed.replace('object_definition->object.type', 'type') + '}\n',
                  *(function(objects, name) for name in ('static long object_header_new(', 'static void object_header_delete(', 'static void object_delete_initial_recursive(',
                                                         'static void object_delete_recursive(', 'void object_delete_immediately(', 'void objects_scripting_set_scale(')),
                  function(items, 'boolean item_new('), function(items, 'void item_in_unit_inventory(')]
        rules = [function(engine, name) for name in ('static boolean can_delete_item(', 'static void game_engine_update_purge(',
                                                     'static void game_engine_update_item_spawn(', 'static void game_engine_update_weapons(')]
        first, search, told = (function(objects, name) for name in ('void object_iterator_new(', 'void *object_iterator_next(', 'void objects_fix_for_deleted_object('))
        fresh = [function(objects, 'void objects_initialize_for_new_map('), 'static void game_engine_forgets(void)\n{\n' + forgets + '}\n']
        plain = '\n'.join([first, search, *shared, told, *births, *rules, *fresh])
        # (the N64 purges an item one tick earlier than the original, and always did)
        assert plain.count('last_owned_time < cutoff_time') == 1
        cls.plain = (PRELUDE + plain.replace('last_owned_time < cutoff_time', 'last_owned_time <= cutoff_time')
                     + MATCHES)
        cls.quick = '\n'.join(['#define HALO_N64', PRELUDE, first, '#if 1\n' + bits, search, *shared, 'static long n64_item_units_asked = NONE;', told, *births,
                               function(objects, 'void n64_objects_delete_items(').replace('void n64', 'static void n64', 1),
                               'static long n64_purge_looked, n64_purge_due;', *rules, *fresh, MATCHES])
        cls.expected = cls.run_c(cls.plain, 60)

    @staticmethod
    def run_c(code, matches):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'program'
            made = subprocess.run([CC, '-std=gnu11', '-O2', '-w', '-fno-strict-aliasing', '-x', 'c', '-', '-o', str(program)], input=code, text=True, capture_output=True)
            if made.returncode:
                raise AssertionError(made.stderr[:4000])
            ran = subprocess.run([str(program), str(matches)], text=True, capture_output=True)
            return ran.returncode, ran.stdout

    def test_the_same_matches(self):
        self.assertEqual(self.expected[0], 0, self.expected[1][-300:])
        self.assertEqual(self.run_c(self.quick, 60), self.expected)

    def test_faults_are_found(self):
        matches = self.expected[1].splitlines()[:15]
        self.assertEqual(self.run_c(self.quick, 15)[1].splitlines()[:15], matches)
        for right, wrong in (
                ('due = MIN(due, item->item.last_owned_time + 900);', ';'),
                ('due = MIN(due, n64_purge_looked + 901 -', 'due = MIN(due, n64_purge_looked + 902 -'),
                ('n64_purge_due = MIN(n64_purge_due, item->item.last_owned_time + 900);', ';'),
                ('for (item = 0; item < count; item++)\n\t\t{\n\t\t\tunit_handle', 'for (item = 1; item < count; item++)\n\t\t{\n\t\t\tunit_handle'),
                ('if (!scales_stand || !n64_item_scales_stand)', 'if (!scales_stand)'),
                ('slots >>= slot & 31;', 'slots >>= (slot & 31) + 1;'),
                ('n64_objects_of_type[object_header->type][DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) >> 5] |=', '0 &'),
                ('n64_objects_of_type[object_header->type][DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) >> 5] &=', '0 &'),
                ('_object_mask_unit | _object_mask_projectile :', '_object_mask_unit :'),
                ('if (deleted_object_index == n64_item_units_asked)', 'if (n64_item_units_asked != NONE)'),
                ('#ifdef HALO_N64\n\tn64_item_scales_stand = FALSE;\n#endif\n\n\treturn TRUE;', '\treturn TRUE;'),
                ('#ifdef HALO_N64\n\tn64_item_scales_stand = FALSE;\n#endif\n\tif (owner_unit_index != NONE)', '\tif (owner_unit_index != NONE)'),
                ('object->object.scale = scale;\n#ifdef HALO_N64\n\t\tn64_item_scales_stand = FALSE;', 'object->object.scale = scale;\n#ifdef HALO_N64'),
                ('#ifdef HALO_N64\n\tn64_objects_of_type_make();\n#endif', '')):
            with self.subTest(fault=right):
                self.assertEqual(self.quick.count(right), 1)
                self.assertNotEqual(self.run_c(self.quick.replace(right, wrong), 15)[1].splitlines()[:15], matches)


if __name__ == '__main__':
    unittest.main()
