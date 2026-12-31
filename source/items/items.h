/*
ITEMS.H

header included in hcex build.
*/

#ifndef __ITEMS_H
#define __ITEMS_H
#pragma once

/* ---------- headers */

#include "objects/objects.h"

/* ---------- constants */

enum
{
	_item_attached_to_unit_bit = 0,
	_item_belongs_to_player_bit,
	_item_has_nonzero_angular_velocity_bit,
	_item_on_structure_bit,
	_item_on_object_bit,
	_item_does_not_accelerate_bit,
	_item_part_of_respawn_system_bit,
	NUMBER_OF_ITEM_DATUM_FLAGS,
};

/* ---------- macros */

#define item_get(index)			((struct item_datum*)object_get_and_verify_type(index, _object_mask_item))
#define item_try_and_get(index)	((struct item_datum*)object_try_and_get_and_verify_type(index, _object_mask_item))

/* ---------- structures */

struct _item_datum
{
	unsigned long flags;
	short detonation_ticks;
	short rested_surface_index;
	short bsp_index;
	short pad;
	long ignore_object_index;
	long last_owned_time;
	long item_on_rest_object_index;
	real_point3d item_rest_object_offset;
	real_vector3d rotation_axis;
	real rotation_sine;
	real rotation_cosine;
};

struct item_datum
{
	long definition_index;
	struct _object_datum object;
	struct _item_datum item;
};

/* ---------- prototypes/ITEMS.C */

void items_initialize(
	void);
void items_initialize_for_new_map(
	void);
void items_dispose_from_old_map(
	void);
void items_dispose(
	void);
void item_delete(
	long item_index);
boolean item_new(
	long item_index);
boolean item_update(
	long item_index);
#ifdef HALO_N64
/* FALSE when an item was made, a unit took or dropped one, or a script set a
scale, since game_engine_update_weapons gave each item its scale */
extern boolean n64_item_scales_stand;
boolean n64_item_stands(
	struct item_datum const *item);
#endif
boolean dangerous_items_near_player(
	void);
void item_in_unit_inventory(
	long item_index,
	long owner_unit_index);
void item_get_position_even_if_in_inventory(
	long item_index,
	real_point3d *position);
void item_detonate(
	long item_index);
void item_accelerate(
	long item_index,
	real_vector3d const *acceleration,
	boolean detonates_explosives);

/* ---------- globals */

/* ---------- public code */

#endif // __ITEMS_H
