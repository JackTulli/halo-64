/*
N64_SCREEN_CHEAT.C

SCREEN CHEAT's module (rom:/screencheat.dso, n64_screen_cheat_module.h),
the game's side: loaded by the program (n64_screen_cheat_stub.c) for a
Screen Cheat game only.

A player's shadow. No view draws a living player's body (n64_render_game.c),
and the N64 draws no shadow of a body; a player who fires casts one, as long
as Halo's own shot makes it known: from the shot (weapons.c sets the weapon's
game_time_last_fired; the latest of the player's weapons is kept here, so
that a switch to another weapon does not cut it short), full for
SHADOW_HOLD_TICKS, then fading out over SHADOW_FADE_TICKS. On foot only (a
rider's vehicle is seen), on the ground the body stands on (bipeds.c keeps
that plane while it stands; the last one is kept here for a jump, which
replaces it), weaker the higher a jump takes it. Drawn by
n64_screen_cheat_draw.c.

What the bots notice (port/n64/game/n64_bots.c, bot_camouflaged): Halo's AI
hears a shot as unmistakable and feels a bump (actor_perception.c), and does
not see a cloaked unit; so a bot knows of an unseen enemy only within
NOTICE_CLOSE units, or for NOTICE_FIRED_TICKS after it fired (its gun or, in
a seat, its vehicle's) where the bot can hear the shot (NOTICE_HEAR_RANGE)
or see its flash (within NOTICE_SIGHT_RANGE, the bots' sight, and the level's
potentially visible set lets their clusters see each other), or while it
rides a vehicle that moves within that sight (a vehicle is seen).
Each bot keeps the place it last noticed an enemy: with no enemy it knows of
it goes there for SEARCH_TICKS, then to a player's spawn point now and then
(PATROL_TICKS), as a person who sees no one goes looking.
*/

#include "cseries.h"

#include "game/game.h"
#include "game/players.h"
#include "game/players_runtime.h"
#include "items/weapons.h"
#include "math/real_math.h"
#include "memory/data.h"
#include "objects/objects.h"
#include "scenario/scenario_definitions.h"
#include "units/units.h"
#include "units/bipeds.h"

#include "../src/n64.h"
#include "../src/n64_screen_cheat_draw.h"
#include "n64_bots_module.h"
#include "n64_screen_cheat_module.h"

#include <math.h>
#include <string.h>

/* the shadow: full this long after a shot, then fading out over this long
(game ticks); its opacity; none this far above the ground (world units) */
#define SHADOW_HOLD_TICKS 15
#define SHADOW_FADE_TICKS 10
#define SHADOW_OPACITY 0.55f
#define SHADOW_HEIGHT 1.5f
/* the bots: an enemy noticed within this (world units, horizontally), for
this long after it fired (ticks) where its shot is heard (world units) or
its flash may be seen; a vehicle moving this fast (world units a tick) is
seen; the place noticed gone to for this long; a spawn point gone to for
this long and up to this much more */
#define NOTICE_CLOSE 2.f
#define NOTICE_FIRED_TICKS TICKS_PER_SECOND
#define NOTICE_HEAR_RANGE 20.f
#define NOTICE_SIGHT_RANGE 50.f
#define NOTICE_VEHICLE_SPEED 0.05f
#define SEARCH_TICKS (3 * TICKS_PER_SECOND)
#define PATROL_TICKS (10 * TICKS_PER_SECOND)
#define PATROL_MORE_TICKS (10 * TICKS_PER_SECOND)
#define MAXIMUM_PLAYERS 16

/* each player's (by its absolute index) last shot, of any of its weapons
while it held it, the weapons it held when last looked at and their last
shots then (a weapon picked up brings no shot of its own), and the last
ground it stood on */
static struct player_record
{
	long fired;
	long weapons[MAXIMUM_WEAPONS_PER_UNIT], weapon_fired[MAXIMUM_WEAPONS_PER_UNIT];
	real_plane3d ground;
} players[MAXIMUM_PLAYERS];

static struct bot_notice
{
	/* the last place an enemy was noticed, when (0: none) and how far */
	real_point3d point;
	long time;
	real distance;
	/* the spawn point it patrols to, and until when */
	real_point3d patrol;
	long patrol_until;
} notices[MAXIMUM_PLAYERS];
static unsigned long random_state;

static void screen_cheat_begin(
	void)
{
	memset(notices, 0, sizeof(notices));
	memset(players, 0, sizeof(players));
	{
		short i, j;

		for (i = 0; i < MAXIMUM_PLAYERS; i++)
			for (j = 0; j < MAXIMUM_WEAPONS_PER_UNIT; j++)
				players[i].weapons[j] = NONE;
	}
	/* (the same every game: a Screen Cheat game plays the same from the same start) */
	random_state = 0x5C2E1A7Bu;
}

static unsigned long screen_cheat_random(
	void)
{
	random_state = random_state * 1664525u + 1013904223u;
	return random_state >> 8;
}

/* the tick a unit last fired (0: never): the latest shot of a weapon while
its player held it (a weapon's shot since it was last looked at in the same
hands; a weapon switched or dropped since keeps it, one picked up brings
none), kept for its player; in a seat, its vehicle's gun's too */
static long last_fired(
	long unit_index,
	boolean seat)
{
	struct unit_datum *unit = unit_get(unit_index);
	struct player_record *record = unit->unit.player_index != NONE ?
		&players[DATUM_INDEX_TO_ABSOLUTE_INDEX(unit->unit.player_index) & (MAXIMUM_PLAYERS - 1)] : NULL;
	long fired = 0;
	short i;

	if (record)
	{
		for (i = 0; i < MAXIMUM_WEAPONS_PER_UNIT; i++)
		{
			long weapon_index = unit_inventory_get_weapon(unit_index, i);
			long weapon_fired = weapon_index != NONE ? weapon_get(weapon_index)->weapon.game_time_last_fired : 0;

			if (weapon_index == record->weapons[i] && weapon_fired > record->weapon_fired[i] &&
				weapon_fired > record->fired)
			{
				record->fired = weapon_fired;
			}
			record->weapons[i] = weapon_index;
			record->weapon_fired[i] = weapon_fired;
		}
		fired = record->fired;
	}
	if (seat && unit->object.parent_object_index != NONE)
	{
		long vehicle_index = object_get_ultimate_parent(unit_index);
		struct unit_datum *vehicle = (struct unit_datum *)object_try_and_get_and_verify_type(vehicle_index,
			_object_mask_unit);

		if (vehicle)
		{
			long weapon_index = unit_inventory_get_weapon(vehicle_index, vehicle->unit.current_weapon_index);

			if (weapon_index != NONE && weapon_get(weapon_index)->weapon.game_time_last_fired > fired)
				fired = weapon_get(weapon_index)->weapon.game_time_last_fired;
		}
	}
	return fired;
}

static void screen_cheat_draw_shadows(
	const struct n64_particle_view *view)
{
	struct n64_screen_cheat_shadow shadows[16];
	struct data_iterator iterator;
	struct player_datum *player;
	long now = game_time_get();
	int count = 0;

	data_iterator_new(&iterator, player_data);
	while ((player = data_iterator_next(&iterator)) != NULL && count < (int)NUMBEROF(shadows))
	{
		struct biped_datum *biped;
		real_plane3d const *ground;
		long fired, age;
		real alpha, height, length;

		if (player->unit_index == NONE ||
			!(biped = biped_try_and_get(player->unit_index)) ||
			TEST_FLAG(biped->object.damage_flags, _object_dead_bit) ||
			biped->object.parent_object_index != NONE)
		{
			continue;
		}
		/* (standing, its ground kept, whether it fired or not; in the air,
		the ground it left: a jump takes the plane away -- bipeds.c) */
		ground = &players[DATUM_INDEX_TO_ABSOLUTE_INDEX(iterator.datum_index) & (MAXIMUM_PLAYERS - 1)].ground;
		if (!TEST_FLAG(biped->biped.flags, _biped_airborne_bit) && magnitude3d(&biped->biped.ground_plane.n) > 0.5f)
			*(real_plane3d *)ground = biped->biped.ground_plane;
		fired = last_fired(player->unit_index, FALSE);
		age = now - fired;
		if (fired <= 0 || age < 0 || age >= SHADOW_HOLD_TICKS + SHADOW_FADE_TICKS)
			continue;
		alpha = age <= SHADOW_HOLD_TICKS ? 1.f : 1.f - (real)(age - SHADOW_HOLD_TICKS) / SHADOW_FADE_TICKS;
		length = magnitude3d(&ground->n);
		if (!(length > 0.5f))
			continue;
		height = (dot_product3d((real_vector3d const *)&biped->object.position, &ground->n) - ground->d) / length;
		if (height > SHADOW_HEIGHT || height < -0.5f)
			continue;
		/* (in the air: weaker as it rises) */
		if (TEST_FLAG(biped->biped.flags, _biped_airborne_bit) && height > 0.f)
			alpha *= 1.f - height / SHADOW_HEIGHT;
		shadows[count].centre[0] = biped->object.position.x - ground->n.i / length * height;
		shadows[count].centre[1] = biped->object.position.y - ground->n.j / length * height;
		shadows[count].centre[2] = biped->object.position.z - ground->n.k / length * height;
		shadows[count].normal[0] = ground->n.i / length;
		shadows[count].normal[1] = ground->n.j / length;
		shadows[count].normal[2] = ground->n.k / length;
		shadows[count].alpha = SHADOW_OPACITY * alpha;
		count++;
	}
	if (count)
		n64_screen_cheat_shadows_draw(view, shadows, count);
}

/* whether a bot is at a point: within this across and of its height */
static boolean at_point(
	real_point3d const *a,
	real_point3d const *b,
	real across)
{
	real dx = a->x - b->x, dy = a->y - b->y;

	return dx * dx + dy * dy < across * across && fabsf(a->z - b->z) < 1.f;
}

/* a bot's record: by its player (its unit's), or NULL */
static struct bot_notice *bot_notice_get(
	long bot_unit)
{
	long player_index = ((struct unit_datum *)object_get(bot_unit))->unit.player_index;

	return player_index == NONE ? NULL : &notices[DATUM_INDEX_TO_ABSOLUTE_INDEX(player_index) & (MAXIMUM_PLAYERS - 1)];
}

static boolean screen_cheat_bot_unseen(
	long bot_unit,
	long unit_index,
	real distance,
	boolean enemy)
{
	struct object_datum *unit = object_get(unit_index);
	long fired = last_fired(unit_index, TRUE);
	long now = game_time_get();
	boolean noticed = distance < NOTICE_CLOSE;

	if (!noticed && fired > 0 && now - fired <= NOTICE_FIRED_TICKS)
		noticed = distance < NOTICE_HEAR_RANGE ||
			(distance < NOTICE_SIGHT_RANGE && n64_ai_clusters_may_see(bot_unit, unit_index));
	if (!noticed && unit->object.parent_object_index != NONE)
	{
		/* (a vehicle seen moving: its riders) */
		real_vector3d velocity;

		object_get_velocities(object_get_ultimate_parent(unit_index), &velocity, NULL);
		noticed = magnitude_squared3d(&velocity) > NOTICE_VEHICLE_SPEED * NOTICE_VEHICLE_SPEED &&
			distance < NOTICE_SIGHT_RANGE && n64_ai_clusters_may_see(bot_unit, unit_index);
	}
	/* (an enemy's place kept, to look for it: not a teammate's) */
	if (noticed && enemy)
	{
		struct bot_notice *notice = bot_notice_get(bot_unit);

		/* (the nearest of a tick's) */
		if (notice && (notice->time != now || distance < notice->distance))
		{
			object_get_origin(unit_index, &notice->point);
			notice->time = now;
			notice->distance = distance;
		}
	}
	return !noticed;
}

static boolean screen_cheat_bot_goal(
	long bot_unit,
	real_point3d const *position,
	real_point3d *goal)
{
	struct bot_notice *notice = bot_notice_get(bot_unit);
	long now = game_time_get();

	if (!notice)
		return FALSE;
	if (notice->time > 0 && now - notice->time <= SEARCH_TICKS)
	{
		if (!at_point(position, &notice->point, 1.5f))
		{
			*goal = notice->point;
			return TRUE;
		}
		/* (there, and no one) */
		notice->time = 0;
	}
	if (notice->patrol_until <= now || at_point(position, &notice->patrol, 2.f))
	{
		short count = player_get_starting_location_count();

		if (count <= 0)
			return FALSE;
		notice->patrol = player_get_starting_location((short)(screen_cheat_random() % (unsigned long)count))->position;
		notice->patrol_until = now + PATROL_TICKS + (long)(screen_cheat_random() % PATROL_MORE_TICKS);
	}
	*goal = notice->patrol;
	return TRUE;
}

/* An effect's particles on a hidden body or what it holds (effects.c,
effect_generate_particles; the program's test, n64_screen_cheat_stub.c):
shown while its shot drives them (SHADOW_HOLD_TICKS after the last shot, as
the shadow is full: a muzzle flash, the trigger's own effects), while its
player holds a trigger (a charge, from the press that begins it: weapons.c
makes the charging effect before the trigger's state changes), while it
throws a grenade, and within HIT_TICKS of damage (the shield's or the
body's damage timer, which damage.c starts before a hit's effects -- a
shield's flare, its depletion -- in Screen Cheat); and made by another
object -- a projectile's impact on it -- always. Any other is not
shown: a pilot light, a shield's recharge, a powerup's, a reload's, a weapon
readied. A dead body's are shown (it is no longer hidden), and a
first-person one in its own player's view (effects.c). */
#define HIT_TICKS 15

static boolean screen_cheat_effect_hidden(
	long object_index,
	long owner_object_index)
{
	struct object_datum *object = object_index != NONE ? object_try_and_get(object_index) : NULL;
	struct object_datum *owner = owner_object_index != NONE && owner_object_index != object_index ?
		object_try_and_get(owner_object_index) : NULL;
	struct unit_datum *unit;
	struct weapon_datum *weapon;
	long unit_index = object_index, fired, weapon_index;
	long now = game_time_get();
	short depth;

	if (!object || !n64_screen_cheat_hidden_object(object) || (owner && !n64_screen_cheat_hidden_object(owner)))
		return FALSE;
	/* (the body: the nearest unit above it, which the program's test found a
	living player's) */
	for (depth = 0; depth < 16 && !TEST_FLAG(_object_mask_unit, object->object.type); depth++)
	{
		unit_index = object->object.parent_object_index;
		object = object_get(unit_index);
	}
	unit = (struct unit_datum *)object;
	fired = last_fired(unit_index, FALSE);
	if ((fired > 0 && now - fired < SHADOW_HOLD_TICKS) || unit->unit.grenade_throw_state != _unit_grenade_throw_idle ||
		TEST_FLAG(unit->unit.control_flags, _unit_control_weapon_primary_trigger_bit) ||
		TEST_FLAG(unit->unit.control_flags, _unit_control_weapon_secondary_trigger_bit) ||
		(unsigned long)unit->object.shield_damage_decay_timer < HIT_TICKS ||
		(unsigned long)unit->object.body_damage_decay_timer < HIT_TICKS)
	{
		return FALSE;
	}
	weapon_index = unit_inventory_get_weapon(unit_index, unit->unit.current_weapon_index);
	weapon = weapon_index != NONE ? weapon_get(weapon_index) : NULL;
	return !weapon ||
		!(weapon->weapon.triggers[0].state == _trigger_charging || weapon->weapon.triggers[0].state == _trigger_charged ||
		weapon->weapon.triggers[1].state == _trigger_charging || weapon->weapon.triggers[1].state == _trigger_charged);
}

const struct n64_screen_cheat_entries n64_screen_cheat_entries =
{
	screen_cheat_begin,
	screen_cheat_draw_shadows,
	screen_cheat_bot_unseen,
	screen_cheat_bot_goal,
	screen_cheat_effect_hidden
};
