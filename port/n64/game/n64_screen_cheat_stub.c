/*
N64_SCREEN_CHEAT_STUB.C

SCREEN CHEAT and TEAM SCREEN CHEAT's resident part (n64_screen_cheat_module.h):
Slayer and Team Slayer (n64_game.c sets the variant up, the motion sensor and
the teammates' markers off: OTHER PLAYERS ON RADAR and FRIEND INDICATORS ON
SCREEN, Halo's own variant options) in which no view draws a living player's
body or what it holds -- not the active camouflage, which leaves a faint
shape (n64_render_game.c). Here: the mode, the test for such a body, and the
module (rom:/screencheat.dso: a shooter's shadow, what the bots noticed),
loaded for a Screen Cheat game once its map is in and given back with the
map. A game of any other type keeps none of the module.
*/

#include "cseries.h"

#include "math/real_math.h"
#include "objects/objects.h"
#include "items/items.h"
#include "items/projectiles.h"
#include "units/units.h"

#include "../src/n64.h"
#include "n64_screen_cheat_module.h"


/* the module's file (n64_module.c finds it room) */
#define SCREEN_CHEAT_MODULE "rom:/screencheat.dso"

unsigned char n64_screen_cheat;
const struct n64_screen_cheat_entries *n64_screen_cheat_entry;
void (*n64_screen_cheat_shadows)(const struct n64_particle_view *view);
static void *module;

void n64_screen_cheat_module_end(
	void)
{
	n64_screen_cheat_entry = NULL;
	n64_screen_cheat_shadows = NULL;
	n64_module_free(module);
	module = NULL;
}

void n64_screen_cheat_begin(
	int on)
{
	n64_screen_cheat_module_end();
	n64_screen_cheat = on != 0;
}

void n64_screen_cheat_map_begin(
	void)
{
	void *address;

	if (!n64_screen_cheat || module)
		return;
	/* (no room for it: no shadows, and the bots notice as they do a
	cloaked player -- the bodies stay hidden, here) */
	module = n64_module_load_into(SCREEN_CHEAT_MODULE, N64_SCREEN_CHEAT_ENTRIES, 0, &address, NULL, 0, NULL);
	if (!module)
	{
		n64_log("n64: the screen cheat module did not load: no shadows");
		return;
	}
	n64_screen_cheat_entry = (const struct n64_screen_cheat_entries *)address;
	n64_screen_cheat_entry->begin();
	n64_screen_cheat_shadows = n64_screen_cheat_entry->draw_shadows;
}

/* (projectiles.c's projectile datum flag: stuck where it hit) */
#define PROJECTILE_ATTACHED_BIT 3

/* a body, or what the nearest unit above it holds where that unit is a
body (its weapon, a rider's too, a grenade in its hand before the throw:
units.c unit_throw_grenade_move_to_hand); not a vehicle and what a vehicle
holds (its gun), nor a projectile stuck in a body (a hit) */
boolean n64_screen_cheat_hidden_object(
	struct object_datum *object)
{
	short depth;

	if (object->object.type == _object_type_projectile &&
		TEST_FLAG(((struct projectile_datum *)object)->projectile.flags, PROJECTILE_ATTACHED_BIT))
		return FALSE;
	for (depth = 0; object && depth < 16; depth++)
	{
		if (TEST_FLAG(_object_mask_unit, object->object.type))
		{
			return object->object.type == _object_type_biped &&
				!TEST_FLAG(object->object.damage_flags, _object_dead_bit) &&
				((struct unit_datum *)object)->unit.player_index != NONE;
		}
		if (object->object.parent_object_index == NONE)
			break;
		object = object_try_and_get(object->object.parent_object_index);
	}
	return FALSE;
}

/* a living player's (or bot's) body */
boolean n64_screen_cheat_hidden_unit(
	long object_index)
{
	struct object_datum *object = object_try_and_get(object_index);

	return object && object->object.type == _object_type_biped && n64_screen_cheat_hidden_object(object);
}
