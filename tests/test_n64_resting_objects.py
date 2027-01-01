"""An object at rest whose update would change nothing is not updated (source/objects/objects.c, n64_object_rests): two worlds, one with
the rule and one without, go on for thousands of ticks and stay the same to the word. The game's own functions, cut from its files, are
compiled for this machine; no map is needed. Objects are also deleted and made again in the same place, and a game is saved and loaded."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

PRELUDE = r'''
#include <math.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef unsigned char boolean, byte;
typedef float real;
typedef unsigned short word;
typedef unsigned int u32;
enum { FALSE, TRUE, NONE = -1 };
#define FLAG(bit) (1u << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define SET_FLAG(flags, bit, value) ((value) ? ((flags) |= FLAG(bit)) : ((flags) &= ~FLAG(bit)))
#define MIN(a,b) ((a)>(b)?(b):(a))
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(index) ((index) & 0xffff)
#define DATUM_INDEX_TO_IDENTIFIER(index) ((short)((index) >> 16))
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)(block)->address + (index))
#define _real_epsilon 0.0001f
static uint64_t seed = 88172645463325252ull;
static unsigned rnd(void) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return seed >> 32; }
static real fr(real a, real b) { return a + (b - a)*(rnd() / 4294967296.); }
static int game_time;
static int game_time_get(void) { return game_time; }
struct tag_block { int count; void *address; };
'''

# the records, with the words that the functions name and some more
WORLD = r'''
enum { _object_type_biped, _object_type_vehicle, _object_type_weapon, _object_type_equipment, _object_type_projectile = 5, _object_type_scenery = 6 };
enum { _object_overlay_mode_scale = 1, _object_animates_automatically_bit = 8, _object_at_rest_bit = 5, _object_garbage_bit = 6, _object_dead_bit = 2, _object_header_do_not_update_bit = 3, _object_do_not_recompute_node_matrices_bit = 9, _unit_animation_ignore_translation_bit = 4,
	_item_attached_to_unit_bit = 0, _item_on_structure_bit = 3, _item_on_object_bit = 4, _biped_limp_body_physics_active_bit = 7 };
struct animation_state { short index, frame_index; };
struct object_animation_state { int animation_graph_index; struct animation_state state; };
struct _object_datum { u32 flags; int magic_number; int more[9]; short type, pad; short idle_ticks, variant; word damage_flags, pad2; int first_child_object_index, next_object_index, parent_object_index;
	struct object_animation_state animation; byte functions_active_flags; real incoming_function_values[4], outgoing_function_values[4]; };
struct object_datum { int definition_index; struct _object_datum object; };
struct _unit_datum { u32 flags; short timer, half; int player_index, driver_object_index, gunner_object_index; short current_weapon_index, half2; struct { word flags, half; struct animation_state soft_ping_animation, action_animation, overlay_action_animation; } animation; int more[20]; };
struct unit_datum { int definition_index; struct _object_datum object; struct _unit_datum unit; };
struct biped_datum { int definition_index; struct _object_datum object; struct _unit_datum unit; struct { u32 flags; byte limp_body_current_relaxation_iterations, limp_body_max_relaxation_iterations; short half; int more[6]; } biped; };
struct vehicle_datum { int definition_index; struct _object_datum object; struct _unit_datum unit; int more[9]; };
struct item_datum { int definition_index; struct _object_datum object; struct { u32 flags; short rested_surface_index, bsp_index; int last_owned_time; int more[7]; } item; };
struct weapon_datum { int definition_index; struct _object_datum object; struct { u32 flags; short rested_surface_index, bsp_index; int last_owned_time; int more[7]; } item; struct { int tracked_object_index, game_time_last_fired, more[11]; } weapon; };
union record { struct object_datum object; struct biped_datum biped; struct vehicle_datum vehicle; struct weapon_datum weapon; u32 words[128]; };
struct object_header_datum { short identifier; byte flags, type; struct object_datum *datum; };
enum { GUNS = 32 /* (of the first vehicles) */, STUCK = 42 /* (grenades that stick on something) */, OBJECTS = 52 };
struct world { struct object_header_datum headers[OBJECTS]; union record records[OBJECTS]; /* (the nodes: not in the record) */ real poses[OBJECTS]; struct unit_globals { short next_timer, highest_timer; boolean used_time; } units; u32 seeds[2]; int garbage, updates[4], lain[OBJECTS]; struct n64_vehicle_pose { int object_index, time; } vehicle_poses[3]; /* (for 8 vehicles) */
	/* (the tables of poses: objects whose numbers differ by 256, guns whose numbers differ by 64, share a place) */
	struct { int object_index, from[3]; } last_poses[256]; struct { int object_index, parent_object_index, from, time; } child_poses[64]; };
static struct world worlds[2], *world;
#define n64_vehicle_poses world->vehicle_poses
#define n64_last_poses world->last_poses
#define NUMBEROF(array) ((int)(sizeof(array)/sizeof((array)[0])))
POSE_GET
/* (the objects' numbers: 16 to 31 have those of 0 to 15 and 256 more; of the guns two of one vehicle, and two pairs of two vehicles, are 64 apart) */
static int const gun_numbers[STUCK - GUNS] = { 128, 129, 130, 131, 132, 193, 195, 135, 192, 194 };
static int number_of(int place) { return place < 16 ? place : place < GUNS ? place - 16 + 256 : place < STUCK ? gun_numbers[place - GUNS] : 300 + place; }
static int place_of(int number) { int k; for (k = 0; k < STUCK - GUNS; k++) if (gun_numbers[k] == number) return GUNS + k; return number < 16 ? number : number < 272 ? number - 256 + 16 : number - 300; }
#define INDEX_OF(place) (world->headers[place].identifier << 16 | number_of(place))
static struct object_datum *object_get(int index) { return &world->records[place_of(DATUM_INDEX_TO_ABSOLUTE_INDEX(index))].object; }
static void n64_child_pose_made(int index, struct object_datum *object)
{
	int const slot = DATUM_INDEX_TO_ABSOLUTE_INDEX(index) & 63;

	world->child_poses[slot].object_index = index; world->child_poses[slot].parent_object_index = object->object.parent_object_index; world->child_poses[slot].from = object->object.more[0]; world->child_poses[slot].time = game_time;
}
static struct unit_datum *unit_get(int index) { return (struct unit_datum *)object_get(index); }
#define unit_globals (&world->units)
static struct { int active_garbage_object_count; } globals_[2], *object_globals;
static u32 *get_global_random_seed_address(void) { return &world->seeds[0]; }
static u32 *get_global_local_random_seed_address(void) { return &world->seeds[1]; }
static struct structure { int x; } none_;
static int glass_, level_;
#define global_structure_bsp_index_get() ((short)level_)
/* (items.c: on no unit, on no object and on no glass of this part of the level) */
static boolean n64_item_stands(struct item_datum const *item) { return !TEST_FLAG(item->item.flags, _item_on_object_bit) && !TEST_FLAG(item->item.flags, _item_attached_to_unit_bit) && (!TEST_FLAG(item->item.flags, _item_on_structure_bit) || item->item.rested_surface_index != 1 || item->item.bsp_index != level_); }
struct animation { short sound_index, private_sound_frame_index; };
static struct animation animations_[3] = { { NONE }, { 7, 4 }, { 7, 20 } };
enum { _object_mask_all = -1, _object_mask_unit = 1 << _object_type_biped | 1 << _object_type_vehicle };
/* (a target that dies and comes back) */
static struct object_datum *object_try_and_get_and_verify_type(int index, int mask) { return index == 9 && game_time / 150 % 2 ? &world->records[9].object : 0; }
struct animation_graph_object_overlay { short animation_index, function_index, mode; };
static struct animation_graph_object_overlay overlays_[2] = { { 1, 0, 0 }, { 1, 1, _object_overlay_mode_scale } };
static struct animation_graph { struct tag_block animations, object_overlays; } graphs_[2] = { { { 3, animations_ }, { 2, overlays_ } }, { { 3, animations_ }, { 0, overlays_ } } }; /* (a pistol's has no overlays) */
#define animation_graph_definition_get(index) (&graphs_[index])
#define OBJECT_INCOMING_FUNCTION_GET_VALUE(object, index) ((object)->object.incoming_function_values[(index) - 1])
static boolean n64_last_pose_waits;
static int turn_, sounds_[2], rnd_mark;
static void object_update(int object_index);
'''

# two worlds side by side
MAIN = r'''
/* what the game's update does, in short: the unit's timer, a few things that run down, the functions, and each thing outside the record
that n64_object_same_again names */
static int sound_now(struct animation_state const *state) { return state->index > 0 && animations_[state->index].private_sound_frame_index == state->frame_index; }
static void part(int index, int gun)
{
	union record *record = (union record *)object_get(index); struct object_datum *object = &record->object; int k, at = record - world->records; boolean biped = object->object.type == _object_type_biped;

	if (gun && !TEST_FLAG(object->object.flags, _object_do_not_recompute_node_matrices_bit)) n64_child_pose_made(index, object);
	if (object->object.type == _object_type_projectile)
	{
		/* (it does something to what carries it from time to time) */
		if ((game_time + at) % 24 < 4 && object_get(object->object.parent_object_index)->object.more[6] != game_time / 24) object_get(object->object.parent_object_index)->object.more[6] = game_time / 24;
		return;
	}
	world->updates[object->object.type]++; world->updates[3] += gun && TEST_FLAG(record->weapon.item.flags, _item_attached_to_unit_bit);
	/* (what it lies on takes it away after a while) */
	if (object->object.type == _object_type_weapon && !gun && TEST_FLAG(record->weapon.item.flags, _item_on_object_bit) && ++world->lain[at] > 12 + game_time % 32) { world->lain[at] = 0; world->headers[at].identifier = 0; world->headers[at].datum = NULL; return; }
	/* (it falls back to where it lay) */
	if (object->object.type == _object_type_weapon && record->weapon.item.more[5]) record->weapon.item.more[5] = 0, object->object.flags |= FLAG(_object_at_rest_bit);
	/* (one that is not as n64_object_may_rest wants it does other things) */
	if (!gun && (!TEST_FLAG(object->object.flags, _object_at_rest_bit) || TEST_FLAG(world->headers[at].flags, _object_header_do_not_update_bit) ||
		(biped && (!TEST_FLAG(object->object.damage_flags, _object_dead_bit) || !TEST_FLAG(record->biped.unit.animation.flags, _unit_animation_ignore_translation_bit))) ||
		(object->object.type == _object_type_weapon && TEST_FLAG(record->weapon.item.flags, _item_attached_to_unit_bit))))
		object->object.more[5] = game_time / 60;
	if (TEST_FLAG(object->object.flags, _object_garbage_bit)) globals_[world - worlds].active_garbage_object_count++;
	if (object->object.type != _object_type_weapon)
	{
		struct unit_datum *unit = &record->biped.unit ? (struct unit_datum *)object : 0; boolean used_time = FALSE;
TIMER_HERE
		if (used_time || unit->unit.player_index != NONE) unit->unit.more[3] = (int)(game_time / 50);
		if (unit->unit.driver_object_index != NONE) unit->unit.more[4] = game_time / 60;
		if (unit->unit.gunner_object_index != NONE) unit->unit.more[12] = game_time / 60;
		if (biped && unit->unit.current_weapon_index != NONE) unit->unit.more[13] = game_time / 60;
		sounds_[world - worlds] += sound_now(&unit->unit.animation.soft_ping_animation) + sound_now(&unit->unit.animation.action_animation) + sound_now(&unit->unit.animation.overlay_action_animation);
		for (k = 5; k < 9; k++) if (unit->unit.more[k] > 0) unit->unit.more[k]--;
		if (unit->unit.more[9] > 0 && --unit->unit.more[9] == 0) object->object.flags &= ~FLAG(_object_at_rest_bit);
		if ((unit->unit.more[11] & 7) == 0) world->seeds[index & 1]++;
		if (unit->unit.more[10] > 0) { unit->unit.more[10]--; world->seeds[index & 1]++; }
	}
	if (object->object.type == _object_type_vehicle) { struct n64_vehicle_pose *pose = n64_vehicle_pose_get(index, game_time, TRUE); if (pose) pose->object_index = index, pose->time = game_time; }
	if (object->object.type == _object_type_vehicle) for (k = 0; k < 9; k++) if (record->vehicle.more[k] > 0) record->vehicle.more[k]--;
	if (object->object.type == _object_type_biped)
	{
		if (TEST_FLAG(record->biped.biped.flags, _biped_limp_body_physics_active_bit) &&
			record->biped.biped.limp_body_current_relaxation_iterations < record->biped.biped.limp_body_max_relaxation_iterations && (game_time & 31) == turn_)
			record->biped.biped.limp_body_current_relaxation_iterations++;
		if (TEST_FLAG(object->object.damage_flags, _object_dead_bit) && TEST_FLAG(object->object.flags, _object_at_rest_bit)) ++object->object.idle_ticks; else object->object.idle_ticks = 0;
	}
	if (object->object.type == _object_type_weapon)
	{
		if (record->weapon.weapon.tracked_object_index != NONE && !object_try_and_get_and_verify_type(record->weapon.weapon.tracked_object_index, _object_mask_all)) record->weapon.weapon.tracked_object_index = NONE;
		if (!gun && TEST_FLAG(record->weapon.item.flags, _item_on_object_bit)) record->weapon.item.more[2] = game_time / 40;
		if (!gun && TEST_FLAG(record->weapon.item.flags, _item_on_structure_bit) && record->weapon.item.rested_surface_index == 1 && record->weapon.item.bsp_index == level_ && glass_ > 2) record->weapon.item.rested_surface_index = NONE, object->object.flags &= ~FLAG(_object_at_rest_bit);
		record->weapon.weapon.more[3] = game_time - record->weapon.weapon.game_time_last_fired > 1 ? 0 : 5;
		if (TEST_FLAG(record->weapon.item.flags, _item_attached_to_unit_bit)) record->weapon.item.last_owned_time = game_time;
		for (k = 5; k < 9; k++) if (record->weapon.weapon.more[k] > 0) record->weapon.weapon.more[k]--;
	}
	object->object.magic_number = rnd_mark++;
	sounds_[world - worlds] += sound_now(&object->object.animation.state);
	object_compute_function_values(index);
	/* (the pose: it waits for its turn) */
	if (!gun) n64_last_pose_waits = object->object.type == _object_type_biped && ((game_time + index) & 3) != 0;
	int const graph = definitions_[object->definition_index].object.animation_graph.index; boolean const automatic = graph != NONE && TEST_FLAG(object->object.flags, _object_animates_automatically_bit);
	int const from[3] = { object->object.more[0], object->object.more[1], graph == NONE ? 0 : object->object.animation.state.index << 16 | (word)object->object.animation.state.frame_index };
	real pose = from[0] % 1000*7 + from[1] % 1000 + from[2] % 100*0.5f;

	if (automatic) pose += game_time % 30;
	if (graph == 0 && object->object.outgoing_function_values[1] != 0.f && definitions_[object->definition_index].object.functions.count > 1) pose += game_time % 30*object->object.outgoing_function_values[1];
	if (object->object.type == _object_type_weapon && !gun)
	{
		/* (one that lies still keeps its pose while its place among the 256, n64_last_poses, says that it was made there) */
		int const slot = DATUM_INDEX_TO_ABSOLUTE_INDEX(index) & 255, still = TEST_FLAG(object->object.flags, _object_at_rest_bit) && !automatic && graph != 0, own = world->last_poses[slot].object_index == index;

		if (TEST_FLAG(object->object.flags, _object_do_not_recompute_node_matrices_bit)) {}
		else if (!still || !own || memcmp(world->last_poses[slot].from, from, sizeof(from)))
		{
			if (still) world->last_poses[slot].object_index = index, memcpy(world->last_poses[slot].from, from, sizeof(from)); else if (own) world->last_poses[slot].object_index = NONE;
			world->poses[at] = pose;
		}
	}
	else if (!biped || !n64_last_pose_waits) world->poses[at] = pose;
	for (k = object->object.first_child_object_index; k != NONE; k = object_get(k)->object.next_object_index) part(k, 1);
}
static void object_update(int object_index) { part(object_index, 0); }
static void touch(union record *record, unsigned what, unsigned value)
{
	struct object_datum *object = &record->object; int at = record - world->records; boolean rests = (value >> 5 & 3) != 0; /* (mostly as an object at rest is) */

	/* (a grenade sticks on another object, or falls off) */
	if (at >= STUCK)
	{
		int const index = INDEX_OF(at), to = value % 3 == 0 ? STUCK - 1 - value / 3 % 2 /* (a vehicle's second gun) */ : value % 3 == 1 ? value / 3 % 8*4 + 1 /* (a vehicle) */ : value / 3 % STUCK; int *link;

		if (object->object.parent_object_index != NONE)
		{
			for (link = &object_get(object->object.parent_object_index)->object.first_child_object_index; *link != index; link = &object_get(*link)->object.next_object_index) {}
			*link = object->object.next_object_index; object->object.parent_object_index = object->object.next_object_index = NONE;
		}
		else
		{
			object->object.next_object_index = world->records[to].object.object.first_child_object_index; world->records[to].object.object.first_child_object_index = index; object->object.parent_object_index = INDEX_OF(to);
		}
		return;
	}
	switch (what % 18)
	{
	case 0: object->object.more[0] = value; break;
	case 1: value &= 1; object->object.more[value] ^= 0x80000000; object->object.more[value + 2] ^= 0x80000000; break;
	case 2: if (object->object.type != _object_type_weapon) record->biped.unit.more[5 + value % 5] = value % 90; else record->weapon.weapon.more[5 + value % 4] = value % 90; break;
	case 3: SET_FLAG(object->object.flags, _object_at_rest_bit, rests); break;
	case 4: if (object->object.type == _object_type_weapon) record->weapon.weapon.game_time_last_fired = game_time; else record->biped.unit.player_index = value & 6 ? NONE : 3; break;
	case 5: if (object->object.type == _object_type_weapon) SET_FLAG(record->weapon.item.flags, _item_on_object_bit, !rests); else record->biped.unit.driver_object_index = value & 3 ? NONE : 5; break;
	case 6: if (object->object.type == _object_type_weapon) record->weapon.item.flags |= FLAG(_item_on_structure_bit), record->weapon.item.rested_surface_index = value & 1, object->object.flags |= FLAG(_object_at_rest_bit); break;
	case 7: if (object->object.type == _object_type_weapon) record->weapon.weapon.tracked_object_index = 9; break;
	case 8: object->object.incoming_function_values[value % 4] = value & 16 ? 0 : (value >> 8) / 16777216.f; break;
	case 9: if (object->object.type == _object_type_biped) record->biped.biped.limp_body_current_relaxation_iterations = 0; else if (object->object.type == _object_type_vehicle) record->vehicle.more[value % 9] = value % 5; break;
	case 10: if (object->object.type == _object_type_biped) SET_FLAG(object->object.damage_flags, _object_dead_bit, rests); break;
	case 11: object->object.flags ^= FLAG(_object_garbage_bit); break;
	case 12: if (object->object.type == _object_type_weapon) { if (object->object.parent_object_index == NONE) SET_FLAG(record->weapon.item.flags, _item_attached_to_unit_bit, !rests); } else if (value & 1) record->biped.unit.gunner_object_index = value & 6 ? NONE : 5; else record->biped.unit.current_weapon_index = value & 2 ? NONE : 1; break;
	case 13: if (object->object.type != _object_type_weapon) { struct animation_state *state = (value >> 8) % 3 == 0 ? &record->biped.unit.animation.soft_ping_animation : (value >> 8) % 3 == 1 ? &record->biped.unit.animation.action_animation : &record->biped.unit.animation.overlay_action_animation; state->index = value & 1 ? NONE : 1; state->frame_index = 4; } break;
	case 14: if (object->object.type != _object_type_weapon && value & 1) SET_FLAG(record->biped.unit.animation.flags, _unit_animation_ignore_translation_bit, rests); else SET_FLAG(world->headers[at].flags, _object_header_do_not_update_bit, !rests); break;
	case 15: SET_FLAG(object->object.flags, _object_animates_automatically_bit, !rests); break;
	/* (the game puts a flag back to its stand, a little above it: the pose is made there, without a word to the table, and the flag falls back in its next update) */
	case 17: if (object->object.type == _object_type_weapon) { object->object.flags &= ~FLAG(_object_at_rest_bit); record->weapon.item.more[5] = 1; world->poses[at] = object->object.more[0] % 1000*7 + object->object.more[1] % 1000 + 0.25f; } break;
	/* (deleted, and another one made in its place: the same words, and no pose yet) */
	case 16: if (world->headers[at].identifier) world->headers[at].identifier += 100; else world->headers[at].identifier = 100 + at, world->headers[at].datum = object, record->weapon.item.flags &= ~FLAG(_item_on_object_bit); world->poses[at] = -1; break;
	}
}
static void any_function(struct object_function_definition *f)
{
	memset(f, 0, sizeof(*f));
	f->flags = rnd() % 8; f->period = 1; f->runtime_one_over_period = fr(0.1, 3); f->function_type = rnd() % 3 ? rnd() % 2 : rnd() % 12;
	f->scale_period_by_function_index = rnd() % 4 ? 0 : 1 + rnd() % 4; f->scale_function_by_function_index = rnd() % 2 ? 0 : 1 + rnd() % 4;
	f->wobble_function_type = rnd() % 12; f->wobble_period = fr(0.1, 2); f->wobble_magnitude = rnd() % 4 ? 0 : fr(0, 1);
	f->square_wave_threshold = rnd() % 4 ? 0 : fr(0, 1); f->step_count = rnd() % 4 ? 0 : rnd() % 6; f->runtime_reciprocal_step_count = f->step_count ? 1.f/f->step_count : 0;
	f->runtime_reciprocal_sawtooth_count = rnd() % 4 ? 0 : fr(0.1, 1); f->add_function_index = rnd() % 4 ? 0 : 1 + rnd() % 4; f->scale_result_by_function_index = rnd() % 4 ? 0 : 1 + rnd() % 4;
	f->bounds_mode = rnd() % 3; f->lower_bound = rnd() % 2 ? 0 : fr(0, 0.4); f->upper_bound = fr(0.5, 1); f->runtime_reciprocal_bounds_range = 1/(f->upper_bound - f->lower_bound);
	f->turn_off_with_function_index = rnd() % 4 ? NONE : rnd() % 4; f->scale_by = rnd() % 2 ? 0 : fr(0, 1);
}
/* one other bit, two near each other or the signs of two or three give another mix */
#define MIX(first) (n64_mix_words(n64_mix_words(first, words + start, size*4 - start*4), &index, 4) & N64_RESTING_MIX)
static int mixes(void)
{
	u32 words[161]; int index = 77; int start, size, i, j, k, n; uint64_t mix;

	for (i = 0; i < 161; i++) words[i] = rnd();
	for (start = 0; start < 2; start++) for (size = 159; size < 161; size++)
	{
		mix = MIX(7);
		if (MIX(8) == mix) return 1;
		for (i = start; i < size; i++)
		{
			for (j = 0; j < 32; j++) { words[i] ^= 1u << j; if (MIX(7) == mix) return printf("word %d, bit %d\n", i, j), 1; words[i] ^= 1u << j; }
			for (j = i + 1; j < size && j < i + 9; j++) for (k = 0; k < 32; k++) for (n = 0; n < 32; n++)
			{
				words[i] ^= 1u << k; words[j] ^= 1u << n; if (MIX(7) == mix) return printf("word %d bit %d and word %d bit %d\n", i, k, j, n), 1; words[i] ^= 1u << k; words[j] ^= 1u << n;
			}
			for (j = i + 1; j < size; j++) for (k = j; k < size && k < (j < i + 12 ? j + 12 : j + 1); k++)
			{
				words[i] ^= 1u << 31; words[j] ^= 1u << 31; if (k > j) words[k] ^= 1u << 31;
				if (MIX(7) == mix) return printf("the signs of %d, %d, %d\n", i, j, k), 1;
				words[i] ^= 1u << 31; words[j] ^= 1u << 31; if (k > j) words[k] ^= 1u << 31;
			}
		}
	}
	return 0;
}
/* a flag on its stand (number 2) and a weapon that lies somewhere (number 258) share a place among the poses. The game puts the flag back twice:
the weapon takes the place at each of its turns, so the flag's pose is made again each time, and has to be with the rule */
static int neighbours(void)
{
	static int const places[2] = { 2, 18 }; int tick, k, n, w;

	memset(worlds, 0, sizeof(worlds)); n64_resting_objects_forget(); game_time = 0;
	for (n = 0; n < DEFINITIONS; n++) definitions_[n].object.functions.count = 0, definitions_[n].object.animation_graph.index = NONE;
	for (w = 0; w < 2; w++) for (n = 0; n < 2; n++)
	{
		union record *record = &worlds[w].records[places[n]]; struct _object_datum *object = &record->object.object; struct object_header_datum *header = &worlds[w].headers[places[n]];

		object->type = header->type = _object_type_weapon; header->identifier = 100 + n; header->datum = &record->object; object->flags = FLAG(_object_at_rest_bit); object->more[0] = 77 + n;
		object->first_child_object_index = object->next_object_index = object->parent_object_index = NONE; object->animation.animation_graph_index = object->animation.state.index = NONE; record->weapon.weapon.tracked_object_index = NONE;
	}
	for (tick = 0; tick < 300; tick++)
	{
		game_time++;
		for (w = 0; w < 2; w++)
		{
			world = &worlds[w]; object_globals = &globals_[w];
			for (n = 0; n < 2; n++) if (((game_time + places[n]) & 3) == 0 && (!w || !n64_object_rests(&world->headers[places[n]], INDEX_OF(places[n])))) object_update(INDEX_OF(places[n]));
			if (tick == 100 || tick == 200) touch(&world->records[2], 17, 0);
		}
		for (n = 0; n < 2; n++) if (worlds[0].poses[places[n]] != worlds[1].poses[places[n]])
			return printf("two that share a place, tick %d: the pose of %d is %g, and %g with the rule\n", tick, places[n], worlds[0].poses[places[n]], worlds[1].poses[places[n]]), 1;
	}
	return 0;
}
int main(void)
{
	if (mixes()) return 1;
	if (neighbours()) return 4;
	static int const types[] = { _object_type_biped, _object_type_vehicle, _object_type_weapon, _object_type_weapon };
	long tick, updates[2][4] = { { 0 } }; int held[GUNS]; int match, k, n, w, saved_time = -1, saved_level, saved_glass, loads = 0; static struct world saved[2];

	for (match = 0; match < 400; match++)
	{
		boolean const calm = match % 4 > 1; /* (no functions and no animation of their own: most objects rest) */

		memset(worlds, 0, sizeof(worlds)); memset(globals_, 0, sizeof(globals_)); memset(sounds_, 0, sizeof(sounds_)); n64_resting_objects_forget(); glass_ = 0; turn_ = rnd() % 32; memset(held, 0, sizeof(held));
		for (n = 0; n < DEFINITIONS; n++) { definitions_[n].object.functions.count = calm ? 0 : rnd() % 3; definitions_[n].object.functions.address = functions_[n]; definitions_[n].object.animation_graph.index = (n & 3) < 2 ? n & 3 : NONE; for (k = 0; k < 4; k++) any_function(&functions_[n][k]); }
		for (k = 0; k < OBJECTS; k++)
		{
			union record *record = &worlds[0].records[k]; struct object_datum *object = &record->object; struct unit_datum *unit = (struct unit_datum *)object;

			for (n = 0; n < 128; n++) record->words[n] = rnd();
			object->definition_index = rnd() % DEFINITIONS; object->object.flags = rnd() & FLAG(_object_garbage_bit); if (rnd() % 4) object->object.flags |= FLAG(_object_at_rest_bit);
			object->object.type = k >= STUCK ? _object_type_projectile : k >= GUNS ? _object_type_weapon : types[k & 3]; object->object.first_child_object_index = object->object.next_object_index = object->object.parent_object_index = NONE;
			object->object.damage_flags = FLAG(_object_dead_bit); object->object.idle_ticks = 0; object->object.animation.animation_graph_index = 0; object->object.animation.state.index = calm || rnd() % 2 ? NONE : rnd() % 3; object->object.animation.state.frame_index = 4;
			for (n = 0; n < 4; n++) object->object.incoming_function_values[n] = rnd() % 2 ? 0 : fr(0, 1), object->object.outgoing_function_values[n] = 0;
			if (object->object.type == _object_type_weapon)
			{
				/* (half of them have no animations) */
				if ((object->object.animation.animation_graph_index = definitions_[object->definition_index].object.animation_graph.index) == NONE) object->object.animation.state.index = NONE;
				if (rnd() % 8 == 0) object->object.flags |= FLAG(_object_do_not_recompute_node_matrices_bit);
				record->weapon.item.more[5] = 0; record->weapon.item.flags = k >= GUNS && k % 4; record->weapon.item.bsp_index = rnd() & 1; record->weapon.weapon.tracked_object_index = NONE; record->weapon.weapon.game_time_last_fired = 0;
				for (n = 5; n < 9; n++) record->weapon.weapon.more[n] = rnd() % 100;
			}
			else if (object->object.type != _object_type_projectile)
			{
				object->definition_index &= ~3;
				unit->unit.player_index = unit->unit.driver_object_index = unit->unit.gunner_object_index = NONE; unit->unit.current_weapon_index = NONE; unit->unit.timer = 0;
				unit->unit.animation.flags = FLAG(_unit_animation_ignore_translation_bit);
				unit->unit.animation.soft_ping_animation.index = unit->unit.animation.action_animation.index = unit->unit.animation.overlay_action_animation.index = NONE;
				for (n = 5; n < 11; n++) unit->unit.more[n] = n == 9 ? 0 : rnd() % 100;
				if (object->object.type == _object_type_biped) record->biped.biped.limp_body_current_relaxation_iterations = 0, record->biped.biped.limp_body_max_relaxation_iterations = rnd() % 9;
			}
			worlds[0].headers[k].identifier = 100 + k; worlds[0].headers[k].type = object->object.type;
		}
		/* (the first two vehicles have two guns) */
		for (k = 0; k < GUNS; k++) if (worlds[0].headers[k].type == _object_type_vehicle) memset(worlds[0].records[k].vehicle.more, 0, sizeof(worlds[0].records[k].vehicle.more));
		for (k = STUCK - GUNS - 1; k >= 0; k--)
		{
			int const at = k%8*4 + 1; struct _object_datum *gun = &worlds[0].records[GUNS + k].object.object, *vehicle = &worlds[0].records[at].object.object;

			gun->next_object_index = vehicle->first_child_object_index; vehicle->first_child_object_index = (100 + GUNS + k) << 16 | number_of(GUNS + k); gun->parent_object_index = (100 + at) << 16 | number_of(at);
		}
		worlds[1] = worlds[0];
		for (w = 0; w < 2; w++) for (k = 0; k < OBJECTS; k++) worlds[w].headers[k].datum = &worlds[w].records[k].object;
		saved_time = -1;
		for (tick = 0; tick < 3000; tick++)
		{
			/* (a game that was saved is loaded) */
			if (saved_time >= 0 && game_time > saved_time + 100)
			{
				memcpy(worlds, saved, sizeof(worlds)); for (w = 0; w < 2; w++) memset(worlds[w].vehicle_poses, 0, sizeof(worlds[w].vehicle_poses)), memset(worlds[w].last_poses, NONE, sizeof(worlds[w].last_poses)); game_time = saved_time; level_ = saved_level; glass_ = saved_glass; saved_time = -1; loads++; sounds_[0] = sounds_[1] = 0; memset(held, 0, sizeof(held));
AFTER_LOAD
			}
			unsigned touched = rnd() % (match & 1 ? 120 : 14) ? OBJECTS : rnd() % OBJECTS, what = rnd(), value = rnd();

			/* (for a while somebody puts back what the update counts down) */
			if (rnd() % 60 == 0) held[rnd() % GUNS] = game_time + 120;
			game_time++; if (rnd() % 400 == 0) glass_++; if (rnd() % 400 == 0) level_ ^= 1;
			for (w = 0; w < 2; w++)
			{
				world = &worlds[w]; object_globals = &globals_[w];
				world->units.next_timer = world->units.highest_timer; world->units.highest_timer = 0; world->units.used_time = 0;
				for (k = 0; k < GUNS; k++) if (held[k] > game_time) { if (worlds[w].headers[k].type == _object_type_weapon) world->records[k].weapon.weapon.more[5] = 40; else world->records[k].biped.unit.more[5] = 40; }
				for (k = 0; k < GUNS; k++)
				{
					if (!world->headers[k].identifier) continue;
					int index = INDEX_OF(k);
					if (world->headers[k].type != _object_type_biped && ((game_time + k) & 3)) continue;
					/* (far from every player for a while) */
					if (world->headers[k].type == _object_type_vehicle && (game_time/64 + k/4) % 3 == 0) continue;
					if (!w || !n64_object_rests(&world->headers[k], index)) object_update(index);
				}
				if (touched < OBJECTS && (touched < GUNS || touched >= STUCK || what % 18 != 16)) touch(&world->records[touched], what, value);
			}
			if (touched < OBJECTS && saved_time < 0 && rnd() % 2) memcpy(saved, worlds, sizeof(saved)), saved_time = game_time, saved_level = level_, saved_glass = glass_;
			/* (the marks are not compared, and another search leaves others) */
			for (w = 0; w < 2; w++) for (k = 0; k < OBJECTS; k++) worlds[w].records[k].object.object.magic_number = tick + k;
			for (k = 0; k < OBJECTS; k++)
				if (memcmp(&worlds[0].records[k], &worlds[1].records[k], sizeof(union record)))
				{
					for (n = 0; worlds[0].records[k].words[n] == worlds[1].records[k].words[n]; n++) {}
					return printf("match %d, tick %ld: object %d, type %d, word %d: %x, and %x with the rule\n", match, tick, k, worlds[0].headers[k].type, n, worlds[0].records[k].words[n], worlds[1].records[k].words[n]), 1;
				}
			for (k = 0; k < OBJECTS; k++) if (worlds[0].poses[k] != worlds[1].poses[k]) return printf("match %d, tick %ld: object %d, type %d: its pose %g, and %g with the rule\n", match, tick, k, worlds[0].headers[k].type, worlds[0].poses[k], worlds[1].poses[k]), 1;
			if (memcmp(worlds[0].vehicle_poses, worlds[1].vehicle_poses, sizeof(worlds[0].vehicle_poses))) return printf("match %d, tick %ld: a vehicle's place among the poses\n", match, tick), 1;
			if (memcmp(worlds[0].last_poses, worlds[1].last_poses, sizeof(worlds[0].last_poses)) || memcmp(worlds[0].child_poses, worlds[1].child_poses, sizeof(worlds[0].child_poses))) return printf("match %d, tick %ld: the places that two objects share\n", match, tick), 1;
			if (sounds_[0] != sounds_[1]) return printf("match %d, tick %ld: %d sounds, %d with the rule\n", match, tick, sounds_[0], sounds_[1]), 1;
			if (memcmp(worlds[0].seeds, worlds[1].seeds, 8) || memcmp(&worlds[0].units, &worlds[1].units, sizeof(worlds[0].units)) || memcmp(&globals_[0], &globals_[1], sizeof(globals_[0])))
				return printf("match %d, tick %ld: the random numbers, the units' timers or the garbage\n", match, tick), 1;
		}
		for (w = 0; w < 2; w++) for (k = 0; k < 4; k++) updates[w][k] += worlds[w].updates[k];
	}
	if (loads < 200) return printf("%d games loaded\n", loads), 3;
	/* (of each kind, and of the guns that belong to a vehicle, some are left out: what falls due or is touched here is far more than in the game) */
	for (k = w = 0; k < 4; k++) printf("kind %d: %ld updates, %ld with the rule\n", k, updates[0][k], updates[1][k]), w |= updates[1][k] > updates[0][k]*0.99;
	return w ? 2 : 0;
}
'''


def text_of(path):
    return (ROOT / 'source' / path).read_text(encoding='latin-1').replace('\r\n', '\n')


def cut(text, start, end, keep_end=False):
    at = text.index(start)
    stop = text.index(end, at)
    return text[at:stop + len(end) if keep_end else stop]


def program(change=lambda text: text):
    objects, units = text_of('objects/objects.c'), text_of('units/units.c')
    definitions = text_of('objects/object_definitions.h')
    waves = text_of('math/periodic_functions.c')
    structure = re.sub(r'\bunsigned long\b', 'u32', cut(definitions, 'struct object_function_definition\n', '};', True)).replace('TAG_STRING_LENGTH', '31')
    runs = cut(objects, 'static boolean n64_vehicle_pose_runs(\n\tstruct object_datum const *object)\n{', '\n}\n', True)
    flags = ''.join(part for part in re.findall(r'^enum\n\{.*?^\};\n', definitions, re.M | re.S) if '_object_function_invert_function_bit' in part or '_object_function_scale_to_fit_bounds' in part)
    compute = cut(objects, 'static void object_compute_function_values(\n\tlong object_index)\n{', '\n}\n', True)
    rule = cut(objects, 'enum\n{\n\tN64_RESTING_OBJECTS', '#endif') + cut(objects, 'static __attribute__((hot, optimize("O2"))) unsigned long long n64_mix_words(', '/* The list that objects_update holds lasts')
    count = cut(units, 'boolean n64_unit_count_tick(\n', '\n}\n', True)
    place = cut(objects, 'static struct n64_vehicle_pose *n64_vehicle_pose_get(\n', '\n}\n', True)
    timer = cut(units, '\t++unit->unit.timer;\n', '\tif (TEST_FLAG(unit->unit.flags, _unit_running_blindly_bit))')
    words = lambda text: re.sub(r'\bunsigned long\b(?! long)', 'u32', re.sub(r'(?<!long )\blong\b(?! long)', 'int', re.sub(r'unsigned long long', 'uint64_t', text)))
    return '\n'.join((
        PRELUDE, WORLD.replace('POSE_GET', words(place)), flags, structure,
        'enum { DEFINITIONS = 8 }; static struct object_definition { struct { struct tag_block functions; struct { int index; } animation_graph; } object; } definitions_[DEFINITIONS];',
        'static struct object_function_definition functions_[DEFINITIONS][4];', '#define object_definition_get(index) (&definitions_[index])',
        # (any waves: what counts is that they move with the time)
        'static real periodic_function_evaluate(short type, real time) { return type == 0 ? 1.f : type == 1 ? 0.f : 0.5f + 0.5f*sinf(time*type); }',
        'static real transition_function_evaluate(short type, real value) { return value < 0 ? 0 : value > 1 ? 1 : value; }', '#define n64_floorf floorf',
        'static real n64_fraction(real value) { return fmodf(value, 1.f); }', '#define HALO_N64', words(compute), words(count), words(change(runs)), words(change(rule)),
        words(MAIN.replace('TIMER_HERE', timer).replace('AFTER_LOAD', change('\t\t\t\tn64_resting_objects_forget();'))))), waves


@unittest.skipUnless(CC, 'no C compiler on this machine')
class RestingObjectTests(unittest.TestCase):
    def run_c(self, change=lambda text: text):
        with tempfile.TemporaryDirectory() as folder:
            made = subprocess.run([CC, '-O2', '-std=gnu99', '-w', '-fno-strict-aliasing', '-ffp-contract=off', '-x', 'c', '-', '-lm', '-o', f'{folder}/a'],
                                  input=program(change)[0], text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:3000])
            return subprocess.run([f'{folder}/a'], text=True, capture_output=True)

    def test_the_same_world(self):
        """every word of every record, the random numbers, the units' timers and the garbage's count, after each of 1,200,000 ticks"""
        ran = self.run_c()
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)

    def test_a_fault_is_found(self):
        """(1: the worlds differ; 2: nothing is left out any more; 4: two that share a place among the poses, alone)"""
        for right, wrong, answer in (
                ('weapon->weapon.tracked_object_index != NONE &&\n\t\t\tobject_try_and_get_and_verify_type(weapon->weapon.tracked_object_index, _object_mask_all) != NULL;', '0;', 1),
                ('\t\t\t\tweapon->item.last_owned_time = game_time_get();', ';', 1),
                ('\t\tseed == *get_global_random_seed_address() &&\n', '', 1),
                ('\t\tlocal_seed == *get_global_local_random_seed_address() &&\n', '', 1),
                ('|| n64_item_stands((struct item_datum const *)object)', '|| TRUE', 1),
                ('if (!n64_functions_stand(object) ||', 'if (', 1),
                ('\t\tn64_vehicle_pose_runs(object) ||\n', '', 1),
                ('\t\t!n64_animation_is_silent(object->object.animation.animation_graph_index, &object->object.animation.state) ||\n', '', 1),
                ('\t\t!n64_animation_is_silent(animation_graph_index, &unit->unit.animation.soft_ping_animation) ||\n', '', 1),
                ('\t\t!n64_animation_is_silent(animation_graph_index, &unit->unit.animation.action_animation) ||\n', '', 1),
                (' ||\n\t\t!n64_animation_is_silent(animation_graph_index, &unit->unit.animation.overlay_action_animation)', '', 1),
                ('unit->unit.player_index != NONE ||', '', 1),
                ('\t\tunit->unit.driver_object_index != NONE ||\n', '', 1),
                ('\t\tunit->unit.gunner_object_index != NONE ||\n', '', 1),
                ('biped->unit.current_weapon_index == NONE &&', '', 1),
                ('!n64_last_pose_waits && ', '', 1),
                ('biped->biped.limp_body_current_relaxation_iterations >= biped->biped.limp_body_max_relaxation_iterations', 'TRUE', 1),
                ('!TEST_FLAG(object->object.flags, _object_at_rest_bit) ||', '', 1),
                (' ||\n\t\tTEST_FLAG(header->flags, _object_header_do_not_update_bit)', '', 1),
                ('\t\t\tTEST_FLAG(object->object.damage_flags, _object_dead_bit) &&\n', '', 1),
                (' &&\n\t\t\tTEST_FLAG(((struct unit_datum const *)object)->unit.animation.flags, _unit_animation_ignore_translation_bit)', '', 1),
                ('return object->object.first_child_object_index == NONE &&\n\t\t\tTEST_FLAG(', 'return TEST_FLAG(', 1),
                ('child->object.type != _object_type_weapon || ', '', 1),
                (' || child->object.first_child_object_index != NONE', '', 1),
                ('return object->object.first_child_object_index == NONE &&\n\t\t\t!TEST_FLAG(', 'return !TEST_FLAG(', 1),
                ('NONE)\n\t\t\t\treturn FALSE;\n\t\t\tchild_index = child->object.next_object_index;', 'NONE)\n\t\t\t\treturn FALSE;\n\t\t\tbreak;', 1),
                ('return FALSE;\n\t\tchild_index = child->object.next_object_index;', 'return FALSE;\n\t\tbreak;', 1),
                ('child);\n\t\t\tchild_index = child->object.next_object_index;', 'child);\n\t\t\tbreak;', 1),
                ('child_index = weapon->object.next_object_index;', 'break;', 1),
                ('sizeof(struct vehicle_datum)', 'sizeof(struct unit_datum)', 1),
                ('\tif (pose)\n\t\tpose->time = game_time_get();\n', '', 1),
                ('game_time_get(), TRUE);\n\t\tif (pose && pose->object_index != object_index)\n\t\t\treturn FALSE;', 'game_time_get(), FALSE);', 1),
                ('\t\tif (pose && pose->object_index != object_index)\n\t\t\treturn FALSE;', '', 1),
                (' &&\n\t\tn64_last_poses[DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) & 255].object_index != object_index)', ' && FALSE)', 4),
                ('\t\t\t\tn64_child_pose_made(child_index, (struct object_datum *)weapon);\n', '\t\t\t\t;\n', 1),
                ('\t\t\tif (!TEST_FLAG(weapon->object.flags, _object_do_not_recompute_node_matrices_bit))\n', '', 1),
                (' &&\n\t\t\tn64_resting_mix(object_index, header->datum) == mix)', ')', 1),
                ('header->identifier == DATUM_INDEX_TO_IDENTIFIER(object_index) &&\n', '', None),  # (a place that is empty now: the program stops)
                ('if (state & N64_RESTING_PROVEN)', 'if (TRUE)', 1),
                (' ||\n\t\t(TEST_FLAG(object->object.flags, _object_garbage_bit) && object->object.parent_object_index != NONE)', '', 1),
                ('\t\tif (!n64_object_same_again(child))\n\t\t\treturn FALSE;\n', '', 1),
                ('object->object.parent_object_index != NONE || n64_item_stands', 'n64_item_stands', 2),
                ('++object->object.idle_ticks;', ';', 1),
                ('++object_globals->active_garbage_object_count;', ';', 1),
                ('!n64_unit_count_tick(object_index)', 'FALSE', 1),
                ('\t\t\t\tn64_resting_objects_forget();', '', 1),
                ('\t\tmix = n64_object_mix(global_structure_bsp_index_get(), object);\n\t}\n\n\treturn', '\t\tmix = n64_object_mix(0, object);\n\t}\n\n\treturn', 1),
                ('\t\t\tmix = n64_object_mix(mix, child);\n', '', 1),
                ('return n64_mix_words(mix, &object_index, sizeof(object_index)) & N64_RESTING_MIX;', 'return mix & N64_RESTING_MIX;', 1),
                ('\t\tmix = (mix ^ *(unsigned long long const *)word)*0x9E3779B97F4A7C15ULL;\n', '\t\tmix = mix*0x9E3779B97F4A7C15ULL ^ *(unsigned long long const *)word;\n', 1),
                ('\t\tmix = (mix ^ *(unsigned long long const *)word)*0x9E3779B97F4A7C15ULL;\n\t\tmix ^= mix >> 29;\n', '\t\tmix = (mix ^ *(unsigned long long const *)word)*0x9E3779B97F4A7C15ULL;\n', 1),
                ('\t\tunit->unit.timer = 0;\n', '', 2),
                ('\t\tobject->object.idle_ticks = 0;\n', '', 2)):
            with self.subTest(fault=right):
                found = []
                def fault(text):
                    found.append(text.count(right))
                    return text.replace(right, wrong)
                ran = self.run_c(fault)
                self.assertEqual(sum(found), 1)
                if answer is None:
                    self.assertLess(ran.returncode, 0)
                else:
                    self.assertEqual(ran.returncode, answer, ran.stdout)

    def test_a_loaded_game(self):
        """the game forgets what was at rest when it loads another state, and for a new map"""
        self.assertIn('\tn64_resting_objects_forget,\n', cut(text_of('saved games/game_state.c'), 'after_load_procs[] =', '};'))
        self.assertIn('\tn64_resting_objects_forget();\n', cut(text_of('objects/objects.c'), 'void objects_initialize_for_new_map(\n', '\n}\n'))

    def test_the_waves_of_the_game(self):
        """the two that do not move with the time are the first two, and no wave is below zero: a wave times zero is zero"""
        waves = program()[1]
        names = re.findall(r'"([^"]+)"', cut(waves, 'global_periodic_functions_enum_strings[', '};'))
        self.assertEqual(names[:2], ['one', 'zero'])
        self.assertIn('byte *table;', cut(waves, 'real periodic_function_evaluate(', '\n}\n'))


if __name__ == '__main__':
    unittest.main()
