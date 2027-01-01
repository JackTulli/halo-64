/*
N64_BOTS.C

Bots in multiplayer games: players of the game like the ones on the
controllers -- made with player_new (each on a machine of its own, as a
network game's remote players are: a machine holds four), spawned by the
game engine in the player biped, scored, respawned, on a team and coloured
by the game's own rules -- whose actions (the stick, the aim, the buttons)
come from here instead of a controller. update_client_dequeue (player_
queues_new.c, HALO_N64) hands each tick's actions to n64_bots_actions, which
writes the bots' own; players_update_before_game then applies them exactly
as it does a person's: the swap button (a person's held X) picks up a
weapon (player_handle_weapon_swap), the action button gets out of a
vehicle; the weapon wanted, triggers, grenades, melee, jump and reload go
to unit_control.
A bot charges the plasma pistol now and then, as Halo's jackals do.

Their way of fighting is the Firefight Covenant's (n64_firefight.c), kept
simple: each picks the nearest enemy (another team's player in a team game,
anyone else otherwise), goes for it along Halo's own paths while it is out
of sight, keeps its weapon's range and strafes when in sight, fires in
bursts (held for the automatic weapons, pressed shot by shot for the rest,
the plasma pistol at the pace of Halo's own) with an aim that misses by
more at an easier skill, throws grenades now and then (never at an enemy
beside a teammate), meleees up close and works its way around whatever
stops it. With no enemy in sight it goes for a better weapon lying near,
and it reloads and swaps to its other weapon when this one is empty. It
drives a vehicle near with no driver, and in a team game rides with a
teammate driver while the vehicle is almost still (vehicles section below). It sees
and fires along a clear line
to the enemy: the level, vehicles, scenery and machines block it; bipeds,
teammates included, do not (Halo's sight-blocking objects).
A cloaked enemy it sees only within 2 units, or for 1 s after it fires.

This code and the bots' state are a module, rom:/bots.dso (tools/n64_build.py;
with the objectives' code rom:/bots_objectives.dso, n64_bots_objectives.c),
which the program loads only for a game with bots, after its map, and gives
back with the map: n64_bots_stub.c (the program's) passes the game's calls
on to it and keeps the lobby, the AI's helpers that the campaign and
Firefight use too, and what lasts from game to game.
*/

#include "cseries.h"

#include "game/game.h"
#include "game/game_engine.h"
#include "game/players.h"
#include "game/local_players.h"
#include "items/weapons.h"
#include "math/real_math.h"
#include "memory/data.h"
#include "objects/objects.h"
#include "physics/collisions.h"
#include "physics/collision_models.h"
#include "physics/collision_model_definitions.h"
#include "physics/collision_bsp_definitions.h"
#include "game/game_globals.h"
#include "tag_files/tag_groups.h"
#include "units/units.h"
#include "units/unit_definitions.h"
#include "units/bipeds.h"
#include "units/vehicles.h"
#include "units/vehicle_definitions.h"
#include "ai/path.h"
#include "ai/path_structure_bsp.h"
#include "ai/ai_debug.h"
#include "scenario/scenario.h"
#include "structures/structure_bsp_definitions.h"
#include "items/items.h"
#include "interface/hud.h"
#include "interface/hud_definitions.h"
#include "scenario/scenario_definitions.h"
#include "game/game_engine_king.h"
#include "math/geometry.h"
#include "game/players_runtime.h"
#include "game/game_engine_race.h"

#include "../src/n64.h"
#include "n64_screen_cheat_module.h"

#include <math.h>
#include <stdio.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>

#include "n64_bot_names.h"
#include "n64_bot_ghosts.h"
#include "n64_bots_module.h"

/* ---------- constants */

/* (compiled twice: rom:/bots.dso, for Slayer, without the objectives section
-- the stand-ins at its end give no role -- and rom:/bots_objectives.dso with
it, n64_bots_objectives.c; the program loads the one its game needs,
n64_bots_stub.c) */
#ifndef BOT_OBJECTIVES
#define BOT_OBJECTIVES 0
#endif

#define MAXIMUM_BOTS N64_MAXIMUM_BOTS
#define MAXIMUM_BOT_GATES N64_BOT_GATES
/* the most pathfinding surfaces one gate takes out (more: no gate, all
given back); the search owner while the look tests one
(bots_find_gates) */
#define MAXIMUM_BOT_GATE_SURFACES 32
#define BOT_GATE_SEARCH (MAXIMUM_BOTS + 1)
/* a path is found again after this long, or when its target has moved */
#define PATH_LIFETIME (5 * TICKS_PER_SECOND)
/* the most places of a way that are kept (bots_cut_way) */
#define LONGEST_WAY 12
/* a step of a path this near is reached (follow_path) */
#define PATH_STEP_REACH 0.6f
/* a straight walk to the target is tested before a search, at most this
many a tick among the bots; a bot whose straight walk was blocked searches
for this long before testing one again */
#define DIRECT_TESTS_PER_TICK 2
#define DIRECT_PATH_RETRY_TICKS 30
/* a search goes on over several ticks, opening at most this many surfaces
a tick (~1 ms) */
#define SEARCH_SURFACES_PER_TICK 40
/* paths found at most every this many ticks, among all the bots (a search
is the dearest thing a bot does) */
#define TICKS_BETWEEN_PATHS 3
/* no line of sight looked for past this (world units): out of sight */
#define SIGHT_RANGE 50.f
/* how far a bot looks for a better weapon (world units), how often */
#define WEAPON_SEARCH_RANGE 14.f
#define WEAPON_SEARCH_TICKS 45
/* a weapon it could not reach is left alone this long */
#define WEAPON_GIVE_UP_TICKS (4 * TICKS_PER_SECOND)
/* a bot's level of detail (bot_detail): near a player within this, far
past that (world units) */
#define BOT_NEAR 15.f
#define BOT_FAR 30.f
/* the longest a bot's thought counts for (its timers' step) */
#define MAXIMUM_THINK_STEP 12
/* vehicles (world units, ticks): how far a bot looks for one to drive, how
far a teammate's it rides may be (Halo's AI: a friendly player driving
within 10 units, actions.c), how often it looks (Halo's 45 ticks), how long
it tries to get in, how long one it gave up on is left alone */
#define VEHICLE_SEARCH_RANGE 20.f
#define VEHICLE_RIDE_RANGE 10.f
#define VEHICLE_SEARCH_TICKS 45
#define VEHICLE_ENTRY_TICKS (12 * TICKS_PER_SECOND)
#define VEHICLE_GIVE_UP_TICKS (6 * TICKS_PER_SECOND)
/* how far off one that lies tipped may be (bot_flip_vehicle) */
#define VEHICLE_FLIP_RANGE 14.f
/* a driver's road (bot_drive_road): the longest wait for a search, the room it
leaves at a corner, how near it comes to a place, a roof how low above its
ground makes a place a door, how far from its goal a road begins and a door is
gone round; its places at most and how far apart, how many left when the next
piece is searched, how far ahead it steers, how near its goal it needs none,
and the room that its places take from walls; how far to its side a place
counts as passed, and the ticks at its speed that make a vehicle's turning
circle (4 units at 5 a second, on every map) */
#define DRIVE_WAY_WAIT (3 * TICKS_PER_SECOND)
#define DRIVE_WAY_RADIUS 0.8f
#define DRIVE_WAY_REACH 2.5f
#define DRIVE_WAY_ROOF 2.f
#define DRIVE_WAY_FAR 35.f
#define DRIVE_ROAD_PLACES 40
#define DRIVE_ROAD_SPACING 2.f
#define DRIVE_ROAD_LEFT 8
#define DRIVE_ROAD_SIGHT 16.f
#define DRIVE_ROAD_NEAR 15.f
#define DRIVE_WALL_ROOM 2.4f
#define DRIVE_PASS_WIDE 10.f
#define DRIVE_TURN_TICKS 25.f
/* round a rock (bot_drive_round): the room a vehicle's middle keeps from its
side, how far ahead one counts */
#define DRIVE_ROCK_ROOM 0.95f
#define DRIVE_ROCK_AHEAD 13.f
/* a driver that gets nowhere backs up and turns so often before it leaves,
so often with a person aboard; so far from there they count afresh; so near
its goal it leaves at once, to walk */
#define DRIVE_TRIES 2
#define DRIVE_TRIES_PERSON 5
#define DRIVE_TRIES_DISTANCE 12.f
#define DRIVE_TRIES_NEAR 25.f
/* the whole drive's end: so long without 5 units less to its goal (longer with
a person aboard); a goal that moved so far, or a quarter of the way there, is
another one */
#define DRIVE_LATE (40 * TICKS_PER_SECOND)
#define DRIVE_LATE_PERSON (60 * TICKS_PER_SECOND)
#define DRIVE_GOAL_MOVED 8.f
#define DRIVE_GOAL_ROOM(position, goal) MAX(DRIVE_GOAL_MOVED, 0.25f * horizontal_distance(position, goal))
/* a Warthog's full speed, units a tick */
#define DRIVE_FULL_SPEED 0.25f
/* an approach that gets no nearer its door (by a unit) this long is given
up; after it, no seat of that goal's kind is chosen this long on foot */
#define VEHICLE_PROGRESS_TICKS (3 * TICKS_PER_SECOND)
#define VEHICLE_RETRY_TICKS (25 * TICKS_PER_SECOND)
/* a sideways stick counts towards a stuck event only under this way driven
in a check (30 ticks of thoughts or more; a Ghost strafing freely drives
some 0.8-1.6 units a second, its net move short when its strafe turns back) */
#define DRIVE_STRAFE_BLOCK 0.75f
/* no new driver goal while this many bots drive or have one: a moving vehicle's
physics and pose are the dearest part of a bot's driving */
#define MAXIMUM_BOT_DRIVERS 2
#define MAXIMUM_BOT_ROADS MAXIMUM_BOT_DRIVERS
/* objectives (the objectives section): a goal that gets no unit nearer
this long (its thoughts) is left for a while */
#define OBJECTIVE_SHARE_TICKS 30
#define OBJECTIVE_PROGRESS_TICKS (3 * TICKS_PER_SECOND)
#define OBJECTIVE_PAUSE_TICKS (10 * TICKS_PER_SECOND)
/* links between a map's floors (the links section; ticks): the longest a
bot lines up for one, the longest one takes (one walked crouched), how long
one that failed is left for others */
#define LINK_LINE_UP_TICKS 45
#define LINK_TICKS (2 * TICKS_PER_SECOND + TICKS_PER_SECOND / 2)
#define LINK_CROUCH_TICKS (4 * TICKS_PER_SECOND)
#define LINK_AVOID_TICKS (15 * TICKS_PER_SECOND)

enum
{
	_style_semi, /* pressed shot by shot */
	_style_auto, /* held */
	_style_explosive, /* pressed, never up close */
	_style_pistol, /* the plasma pistol: pressed at a pace, held to charge */
};

/* the weapons it knows: how much it wants each, how it fires it and the
range it keeps with it */
static struct bot_weapon
{
	char const *name;
	short score;
	short style;
	real near_range, far_range;
} const bot_weapons[] =
{
	{ "weapons\\rocket launcher\\rocket launcher", 9, _style_explosive, 7.f, 18.f },
	{ "weapons\\sniper rifle\\sniper rifle", 8, _style_semi, 10.f, 28.f },
	{ "weapons\\shotgun\\shotgun", 8, _style_semi, 1.5f, 5.f },
	{ "weapons\\pistol\\pistol", 8, _style_semi, 4.f, 16.f },
	{ "weapons\\plasma_cannon\\plasma_cannon", 7, _style_explosive, 7.f, 18.f },
	{ "weapons\\assault rifle\\assault rifle", 6, _style_auto, 2.5f, 10.f },
	{ "weapons\\plasma rifle\\plasma rifle", 6, _style_auto, 3.f, 12.f },
	{ "weapons\\needler\\needler", 5, _style_auto, 4.f, 14.f },
	{ "weapons\\flamethrower\\flamethrower", 4, _style_auto, 1.5f, 5.f },
	{ "weapons\\plasma pistol\\plasma pistol", 3, _style_pistol, 3.f, 12.f },
};
#define NUMBER_OF_BOT_WEAPONS ((short)(sizeof(bot_weapons) / sizeof(bot_weapons[0])))

/* by skill (easy, normal, heroic, legendary) */
static real const aim_error[4] = { 0.16f, 0.09f, 0.055f, 0.03f };
static short const burst_ticks[4] = { 8, 12, 16, 22 };
static short const pause_ticks[4] = { 34, 22, 14, 8 };
/* the plasma pistol as a30's plasma-pistol actors fire it (their actor
variants: grunt minor at easy, jackal minor at normal, grunt major at
heroic, jackal major at legendary): a press each so many ticks (its
trigger has no rate of fire of its own, its bolt going as it is let go:
rate_of_fire 5 a second at easy and normal, 6 at heroic and legendary),
its bursts and the pauses between them (burst_duration and burst_
separation, in ticks) */
static struct bot_pistol
{
	short shot_ticks;
	short burst_least, burst_most;
	short pause_least, pause_most;
} const pistol_fire[4] =
{
	{ 6, 8, 21, 36, 51 }, /* 0.25-0.7 s, 1.2-1.7 s */
	{ 6, 12, 26, 45, 60 }, /* 0.4-0.85 s, 1.5-2 s */
	{ 5, 5, 17, 23, 33 }, /* 0.175-0.55 s, 0.75-1.1 s */
	{ 5, 9, 18, 15, 23 } /* 0.3-0.6 s, 0.5-0.75 s */
};
/* (in 100: the jackals' special_fire_chance, 0.2 minor and 0.3 major, a
roll each special_fire_delay of 5 s, overcharge their special_fire_mode) */
static short const charge_chance[4] = { 10, 20, 30, 30 };
/* (in 100, a roll a second: Halo's marines roll throw_grenade_chance 0.25
each throw_grenade_delay of 1 s, a30's actor variants) */
static short const grenade_chance[4] = { 10, 15, 20, 25 };
#if BOT_OBJECTIVES
/* (holding a place with no enemy in sight, bot_hold: the longest stop
between two walks, in ticks) */
static short const hold_stop[4] = { 50, 30, 18, 10 };
#endif
/* King of the Hill at easy: in the hill all are a step apart, no shot misses
and two blows kill, whatever the bots' aim. So there an easy bot does as
Halo's enemies do at easy (globals' difficulty_information, a30's elite
minor), in ticks: 11.5 s from one blow to the next (melee_delay_scale 2 x
melee_attack_delay 5 s + melee_delay_base 1.5 s), and only at one who has
been in reach for a second; first shots 1.5 s late (first_burst_delay 0.25 to
1.25 s x new_target_delay 1.4); three times the pause between two bursts (for
their enemy_damage of 0.3, as a bot's shots hurt like a player's); a fifth of
the grenades (grenade_chance_scale); and it stops between two walks in a
fight, too */
#define EASY_HILL_BLOW 345
#define EASY_HILL_NEAR 30
#define EASY_HILL_REACTION 45
#define EASY_HILL_PAUSES 3
#define EASY_HILL_GRENADES 5
#define EASY_HILL_STOP 45
#if BOT_OBJECTIVES
#define bot_easy_hill(bot) \
	(bots.skill == 0 && (bot)->role == _bot_role_hill && (bot)->ghost_profile != N64_GHOST_CHAOTIC)
#else
#define bot_easy_hill(bot) FALSE
#endif

/* their armour in free-for-all games (Halo's colour indices: pink, orange,
purple, cyan, cobalt, brown, teal, sage, salmon, tan, maroon, white) */
static short const bot_colors[MAXIMUM_BOTS] = { 7, 11, 8, 9, 10, 14, 12, 13, 17, 15, 16, 0,
	/* (past twelve bots there are three players or fewer: black, grey,
	and the fourth player's green) */
	1, 4, 6 };

/* ---------- state */

struct bot
{
	long player_index;
	long unit_index; /* the unit its state is about (a new one resets it) */
	long target_unit;
	boolean target_visible;
	boolean trigger_down;
	short sight_timer, choose_timer;
	short strafe_direction, strafe_timer;
	short fire_timer; /* > 0 firing, < 0 pausing */
	short stuck_timer, stuck_check, unstick_timer, jump_timer;
	short melee_timer, grenade_timer, action_timer, reload_timer, swap_timer;
	short weapon_timer;
	real_point3d last_seen, last_position;
	real_vector3d aim;
	real_vector2d unstick_throttle;
	/* a better weapon on the ground it is going for, and one it gave up on */
	long goal_weapon;
	short goal_ticks;
	long given_up_weapon;
	short given_up_timer;
	/* its action when it last thought (held between thoughts, its presses
	not repeated) */
	struct player_action last_action;
	/* the way to its target (Halo's pathfinding, source/ai/path.c) */
	boolean path_valid;
	short path_age;
	struct path_result path;
	real_point3d path_goal;
	short direct_wait; /* > 0: no straight walk tested (plan_path) */
	short ghost_profile; /* preserved across native respawns */
	/* when it last thought and thinks next (game ticks: its own rate,
	bot_think_interval) */
	long last_think, next_think;
	/* its level of detail (bot_detail) and the tick it was worked out */
	short detail;
	long detail_time;
	/* its action fires (a trigger, a grenade, a melee): its pose is kept at
	the count's rate (n64_bot_pose_interval) */
	boolean firing;
	/* the plasma pistol (bot_trigger_tick): its next press (a game tick)
	and the ticks between presses while it fires (0: not firing it); the
	time to its next roll to charge it, and whether it holds the trigger
	to charge it */
	long next_shot;
	short shot_ticks;
	short charge_timer;
	boolean charging;
	/* vehicles (the vehicles section): the one it goes for, the seat and
	its role there, how long it has tried; one it gave up on and for how long
	more; its next look for one; one it left flipped, to turn back over */
	long goal_vehicle;
	long given_up_vehicle;
	long flip_vehicle;
	short goal_seat, goal_role;
	short vehicle_ticks, given_up_vehicle_timer, vehicle_timer, flip_timer;
	/* in a seat: its role there; how long the vehicle has been flipped or
	without its driver, how long its target has been out of the vehicle's
	reach; how long it waits for a teammate to ride; its stuck checks (where
	it was, the next check, the ones in a row, the stuck spells lately and
	how long they count), its time backing up, the side it circles on */
	short seat_role;
	short upset_ticks, reach_ticks, wait_ticks;
	short drive_check, drive_stuck, reverse_timer, detour_timer, circle;
	real_point3d drive_position;
	/* the door of the seat it goes for, and when it is worked out again */
	real_point3d goal_door;
	short door_timer;
	/* its approach: the ticks since it last got a unit nearer the door or
	pressed at it, and its nearest distance to the door so far */
	short goal_still_ticks;
	real goal_best_distance;
	/* the vehicle and the seat it was in at its last thought (NONE on
	foot), whether or not it kept that seat: a change of vehicle is a seat
	change (bot_seat_changed); between thoughts, a change of either holds
	its stick and trigger (n64_bots_actions) */
	long seen_parent;
	short seen_seat;
	/* a driver's tries to get on from where it got stuck, that place, the
	free way it takes after backing up (bot_ways' number + 1); the side on
	which it goes round a rock (-1, 1; 0: none), and how long more that side
	stands */
	real_point3d tries_from;
	short drive_tries, detour_way, round_side, round_ticks;
	/* after a give-up: the on-foot ticks left before it chooses that kind
	of seat again (a driver's, a rider's) */
	short driver_pause, rider_pause;
	/* the way its vehicle drove since its last stuck check (its
	horizontal speed over its thoughts) */
	real drive_path;
	/* in a seat: the vehicle's kind and the seat's role, worked out when
	it sat in that seat of that vehicle (seat_vehicle, seat_index); its
	gun's way of firing (vehicle_guns), worked out when its gun
	(seat_weapon) changes */
	short seat_kind, seat_gun, seat_index;
	long seat_vehicle, seat_weapon;
	/* its objective (the objectives section): its role and its rank there
	(an escort's second, a second ball-goer), the unit it goes with, the
	goal point asked for last and the ground under it and the pathfinding surface there (NONE: not
	looked for, -2: none), the nearest it came, where it was and the ticks
	since it came a unit nearer or moved 2 units, a pause after a give-up; CTF: where it last knew its own
	flag (or its carrier) to be, when, and the carrier it saw (NONE: the flag itself), its next look; Oddball: where its
	holder runs to (flag_known) and when it chooses again */
	short role, role_rank;
	long role_unit;
	real_point3d role_point, role_ground;
	long role_surface;
	real role_best;
	real_point3d role_from;
	short role_still, role_pause;
	real_point3d flag_known;
	long flag_known_time, flag_known_unit;
	short flag_look, keep_timer;
	/* walking straight to its goal along a wall: how long more, to which
	side, and how long it has done so */
	short side_timer, side_turn, side_ticks;
	/* a returner: how long it has searched the place it knew */
	short search_ticks;
	/* King: whether it was near its hill's centre (where it never gives
	up) at its last thought */
	short hill_zone;
	/* a way up to a point above it that its search could not reach: 0
	none, 1 a search backward to make, 2 walking to the bend it found, 3
	tried; that bend and its surface */
	short approach_state;
	real_point3d approach;
	long approach_surface;
	/* a driver: whether it drives to a point (its facing steers), and how
	long more it waits for a teammate's carrier to board */
	short drive_point, ferry_ticks;
	/* the place just ahead where it last got stuck on its way, and how
	long more its ways go round it (plan_path) */
	real_point3d avoid;
	short avoid_ticks;
	/* the link between two floors its way ends at (its number + 1; 0:
	none), how far it is with it (_bot_link_...), since when, the tick of
	its last thought about it; the last that failed, and until when it takes
	others for it (only the last: two that fail are tried in turn) */
	short link, link_phase;
	short link_chosen; /* (the one it goes for, over all the ways there) */
	long link_start, link_last;
	short link_avoid;
	byte path_floor; /* (its way's: off that floor, no way any more) */
	byte link_tries; /* (1: a teleporter did not take it, tried again) */
	long link_avoid_until;
#if BOT_OBJECTIVES
	/* holding a place (bot_hold): whether it walks to a point in it or
	stands, that point, and how long more (then another one); the way it
	looks with no enemy in sight, and how long more */
	real_point2d hold_point;
	short hold_walk, hold_timer;
	real_vector2d watch;
	short watch_timer;
	/* the free ways walked on its way to the hill with no progress since */
	short side_tries;
	/* the fresh starts of its ticks without progress (bot_start_afresh), and
	where the first of them was */
	short fresh_starts;
	real_point3d fresh_from;
	/* a driver's road (bot_drive_road): how far it is with it, its time left to
	wait for a search, and where the next piece is searched from */
	short drive_way, drive_way_wait;
	real_point3d drive_end;
#endif
};

/* New LOD fields extend the old prefix; read diagnostic stride from DWARF.
(The vehicles' fields come after the rest: the stride grows, the old offsets
stay.) */
typedef char n64_bot_observer_stride[sizeof(struct bot) == (BOT_OBJECTIVES ? 612 : 556) ? 1 : -1];
typedef char n64_bot_observer_ghost_offset[offsetof(struct bot, ghost_profile) == 246 ? 1 : -1];

static struct
{
	boolean active;
	boolean resolved;
	boolean teams;
	short count;
	short skill;
	short created;
	unsigned long random;
	short paths_this_tick;
	short path_cooldown;
	short direct_tests_this_tick;
	/* the search going on in parts: its bot + 1 (0: none), that bot's
	unit when it began, where it goes */
	short search_owner;
	long search_unit;
	real_point3d search_goal;
	/* (whether the search is to a point, and whether it goes backward:
	from a point above its bot to the bot) */
	boolean search_point, search_backward;
	/* (and where it began: a way that crosses a gate is no way) */
	real_point3d search_start;
	/* (where its bot truly goes, and the link its way ends at: plan_path) */
	real_point3d search_final;
	short search_link;
	long weapon_definitions[NUMBER_OF_BOT_WEAPONS];
	/* (as many as the game's count, allocated as the module begins:
	n64_game.c gives at most 8) */
	struct bot *bots;
	/* the look for gates (bots_find_gates): the iterator over the scenery;
	whether the look has begun and whether it is over; the candidate it tests
	(NONE: none), the way through it (0-3), its stage (0: the ways, 1: its width
	checked, 2: its surfaces taken out), the offset across its width next, and
	whether its gate line has its first end */
	struct object_iterator gate_iterator;
	boolean gates_begun, gates_found;
	long gate_object;
	short gate_way, gate_stage, gate_offset;
	boolean gate_line;
	/* (the surfaces the candidate took out and their bytes, how many (over
	the most: more), and whether its search for a way round goes on) */
	long gate_surfaces[MAXIMUM_BOT_GATE_SURFACES];
	byte gate_values[MAXIMUM_BOT_GATE_SURFACES];
	short gate_surface_count;
	boolean gate_searching;
#if BOT_OBJECTIVES
	/* (whether the last search was for a driver, and when a walker (0) and a
	driver (1) last asked for one in vain: bot_search_turn) */
	boolean search_driver;
	long search_wanted[2];
#endif
	/* the up.k at or under which the game offers a vehicle's flip */
	real tipped;
	/* the map's solid scenery that a vehicle does not drive over, as circles
	on the ground (bots_find_rocks); the vehicles that stand without a
	driver, looked for each second */
	struct bot_rock *rocks;
	real rock_widest, drive_room;
	short rock_count, parked_count;
	long parked_time;
	struct bot_rock
	{
		short x, y, z; /* (ROCK_UNIT to a unit) */
		byte radius; /* (ROCK_RADIUS_UNIT to a unit) */
	} parked[16];
	long parked_vehicles[16];
} bots;
#define ROCK_UNIT 32.f
#define ROCK_RADIUS_UNIT 24.f

#if BOT_OBJECTIVES
/* a driver's road: the way that a search found, up to DRIVE_ROAD_PLACES of
its places (path_result holds four steps, some 13 units); index: the one it
drives to; checked: how many were looked at for a door; whole: it ends at its
goal or as near as a search came; goal: where it leads; least: the shortest
way that was left to there, and late: the ticks since (bot_drive_to) */
struct bot_road
{
	short bot; /* (its number + 1) */
	short count, index, checked;
	boolean whole;
	boolean door, ends; /* (one was found on it: gone round; ends there) */
	boolean used, rolls, back; /* (a road was asked for; the first piece of another one, as it drives; a fight since) */
	short late;
	real least;
	real_point3d goal;
	short look_ticks, pace_ticks; /* (to the next look ahead, bot_drive_road's and bot_drive_pace's) */
	long surface; /* (the ground last found under it, and where: bot_road_ground) */
	real_point3d ground;
	real pace;
	word surfaces[DRIVE_ROAD_PLACES];
	short places[DRIVE_ROAD_PLACES][3]; /* (ROCK_UNIT to a unit) */
};
static struct bot_road bot_roads[MAXIMUM_BOT_ROADS];
#endif

/* the gates found (bots_find_gates), kept from game to game with the map's
image (n64_map_load loads a map again only for another): the program's
(n64_bots_stub.c, n64_bots_module.h), as this module goes with the map */
#define bot_gates n64_bot_gates

/* the pathfinder's working state, its bits behind it (27 to 29 KB on the
maps so far: path_state_long_size; only while there are bots) */
static struct path_state *bots_path_state;

/* the links between the map's floors (the links section): as in its file,
rom:/maps/<map>.ways (tools/n64/ways.py), nothing for a map without one */
struct bot_link
{
	real_point3d from, to; /* (on the ground) */
	word surface; /* (of the place to line up at) */
	byte from_floor, to_floor;
	byte kind;
	byte cost; /* (units of walking it counts for) */
	byte angle; /* (a ladder's: the way into its wall, 256 a turn) */
	byte back; /* (how far back from its start to line up, hundredths) */
};
typedef char bot_link_size[sizeof(struct bot_link) == 32 ? 1 : -1];

enum
{
	_bot_link_drop = 0, /* walked over a rim */
	_bot_link_jump,
	_bot_link_teleporter,
	_bot_link_ladder,
	_bot_link_crouch /* (walked crouched, under something too low to stand) */
};

enum
{
	_bot_link_none = 0, /* on its way there */
	_bot_link_line_up,
	_bot_link_go,
	_bot_link_over /* (in the air; off a ladder's top) */
};

static struct
{
	short count, floors;
	struct bot_link *links;
	byte const *costs; /* (by link, then floor: on from its end; 255: no way) */
} bot_links;

/* the game's objectives, as the bots read them (the objectives section):
the game type's engine if it has objectives the bots play (else none, as
in Slayer); CTF: each team's flag, its carrier, whether it is away from
home, what its team's bots can know of it (home, taken, lying where one
of them knows), its base point, the tick it last changed hands and the tick of the last
announcement about it (taken from home, home again); Oddball: the ball
(flag[0]) and its holder; the next share of roles */
static struct
{
	boolean ready;
	short engine;
	long flag[2], carrier[2];
	boolean away[2];
	short believed[2];
	real_point3d base[2];
	long changed[2], announced[2];
	long next_share;
} objectives;

/* A life identifier is independent of cadence/paused thought-state resets. */
static long bot_ghost_spawn_units[MAXIMUM_BOTS];

static const char *bots_display_name(long player_index)
{
	int i;
	for (i = 0; bots.active && i < bots.created; i++)
		if (bots.bots[i].player_index == player_index)
			return n64_ghost_name(bots.bots[i].ghost_profile);
	return NULL;
}

/* Private diagnostic only. Disabled in production; the A/B distance gate
skips an expensive shortcut attempt, then keeps the native path search. */
static int bot_profile_enabled = -1, bot_direct_limit = 0;
static unsigned long bot_profile_calls[4], bot_profile_worst[4];
static unsigned long long bot_profile_ticks[4];
static unsigned long bot_profile_actions;

static unsigned long bot_profile_start(void)
{
    if (bot_profile_enabled < 0)
    {
        char limit[12];
        bot_profile_enabled = n64_debug_flag("debug_bot_profile");
        if (n64_debug_text("debug_bot_direct_limit", limit, sizeof(limit)))
            bot_direct_limit = atoi(limit);
    }
    return bot_profile_enabled ? n64_ticks() : 0;
}

static void bot_profile_end(int part, unsigned long start)
{
    unsigned long elapsed;
    if (!bot_profile_enabled) return;
    elapsed = n64_ticks() - start;
    bot_profile_calls[part]++;
    bot_profile_ticks[part] += elapsed;
    if (elapsed > bot_profile_worst[part]) bot_profile_worst[part] = elapsed;
}

static void bot_profile_poll(void)
{
    int part;
    char line[160];
    static char const *const names[4] = { "LOS", "direct", "search", "build/smooth" };
    if (!bot_profile_enabled || ++bot_profile_actions < 150) return;
    for (part = 0; part < 4; part++)
    {
        snprintf(line, sizeof(line), "bot profile %s: %lu calls, %llu us total/150 actions, %llu us worst",
            names[part], bot_profile_calls[part],
            bot_profile_ticks[part] * 1000000 / N64_TICKS_PER_SECOND,
            (unsigned long long)bot_profile_worst[part] * 1000000 / N64_TICKS_PER_SECOND);
        n64_log(line);
        bot_profile_calls[part] = bot_profile_worst[part] = 0;
        bot_profile_ticks[part] = 0;
    }
    bot_profile_actions = 0;
}

/* ---------- small things */

static unsigned long bot_random(
	void)
{
	bots.random = bots.random * 1664525UL + 1013904223UL;
	return bots.random >> 8;
}

/* -1 to 1 */
static real bot_random_real(
	void)
{
	return (real)(bot_random() & 0xFFFF) / 32768.f - 1.f;
}

/* least to most, both included */
static short bot_random_range(
	short least,
	short most)
{
	return (short)(least + (short)(bot_random() % (unsigned long)(most - least + 1)));
}

static real horizontal_distance(
	real_point3d const *a,
	real_point3d const *b)
{
	real dx = a->x - b->x, dy = a->y - b->y;

	return square_root(dx * dx + dy * dy);
}

#if BOT_OBJECTIVES
/* the count of its ticks without progress starts afresh, from here: twice
at most while the bot stays within FRESH_REACH of the first place -- further
than a walk aside leads -- and keeps its goal: a goal out of reach is
given up after 9 s of them at the latest, not 3 (a fight does not count,
as before); a give-up that is due stays due */
#define FRESH_STARTS 2
#define FRESH_REACH 6.f

static void bot_start_afresh(
	struct bot *bot,
	real_point3d const *position)
{
	if (bot->role_still >= OBJECTIVE_PROGRESS_TICKS)
		return;
	if (bot->fresh_starts == 0 || horizontal_distance(position, &bot->fresh_from) > FRESH_REACH)
	{
		bot->fresh_from = *position;
		bot->fresh_starts = 0;
	}
	if (bot->fresh_starts >= FRESH_STARTS)
		return;
	bot->fresh_starts++;
	bot->role_from = *position;
	bot->role_still = 0;
}
#endif

static void normalize(
	real_vector3d *v)
{
	real length = square_root(v->i * v->i + v->j * v->j + v->k * v->k);

	if (length > 1e-4f)
	{
		v->i /= length;
		v->j /= length;
		v->k /= length;
	}
	else
	{
		v->i = 1.f;
		v->j = 0.f;
		v->k = 0.f;
	}
}

static boolean unit_alive(
	long unit_index)
{
	struct object_datum *object;

	if (unit_index == NONE)
		return FALSE;
	object = object_try_and_get(unit_index);
	return object && TEST_FLAG(_object_mask_unit, object->object.type) &&
		!TEST_FLAG(object->object.damage_flags, _object_dead_bit);
}

/* ---------- a bot's level of detail

Each biped costs ~2.7 ms of a tick, its pose (node matrices) the dearest
part, and with 8 to 12 bots most of them are at any moment behind a wall
or across the map: a bot drawn in a view lately and near a player is posed
and thinks at the count's rate (n64_bots_pose_interval); one far from every
player or in no view is posed less often; one far and in no view is posed
least and thinks half as often (objects.c's AI rule, n64_far_ai_biped, as
Firefight's Covenant have it). A bot firing is posed at the count's rate
whatever it is: its shots come from its weapon's markers, its pose */
enum
{
	_bot_detail_full,
	_bot_detail_reduced,
	_bot_detail_least
};

boolean n64_object_recently_seen(long object_index);

static short bot_detail(
	struct bot *bot)
{
	long now = game_time_get();
	real nearest = 1e30f;
	real_point3d bot_position;
	short local_player_index;
	boolean seen;

	if (bot->detail_time == now)
		return bot->detail;
	bot->detail_time = now;
	if (!unit_alive(bot->unit_index))
		return bot->detail = _bot_detail_full;
	seen = n64_object_recently_seen(bot->unit_index);
	/* (where it truly is: in a vehicle its own position is its seat's) */
	object_get_origin(bot->unit_index, &bot_position);
	for (local_player_index = 0; local_player_index < MAXIMUM_LOCAL_PLAYERS; local_player_index++)
	{
		long player_index = local_player_get_player_index(local_player_index);
		long unit_index = player_index != NONE ? player_get(player_index)->unit_index : NONE;

		if (unit_index != NONE && object_try_and_get(unit_index))
		{
			real_point3d position;
			real d = distance_squared3d(object_get_origin(unit_index, &position), &bot_position);

			if (d < nearest)
				nearest = d;
		}
	}
	if (seen && nearest < BOT_NEAR * BOT_NEAR)
		bot->detail = _bot_detail_full;
	else if (!seen && nearest >= BOT_FAR * BOT_FAR)
		bot->detail = _bot_detail_least;
	else
		bot->detail = _bot_detail_reduced;
	return bot->detail;
}

static struct bot *bot_of_unit(
	long unit_index)
{
	short i;

	for (i = 0; bots.active && i < bots.created; i++)
	{
		if (bots.bots[i].unit_index == unit_index)
			return &bots.bots[i];
	}
	return NULL;
}

/* a clear line from one point to another: nothing of the level and no
sight-blocking object in between but the one it leaves out and the one it
takes as its end (a rider's vehicle, seen from another vehicle: the ray
leaves out the bot's own) */
static boolean line_of_sight_past(
	real_point3d const *from,
	real_point3d const *to,
	long ignore_object_index,
	long end_object_index)
{
	extern int n64_collision_any_hit;
	struct collision_result collision;
	real_vector3d vector;
	boolean blocked;
	unsigned long profile_start = bot_profile_start();

	vector.i = to->x - from->x;
	vector.j = to->y - from->y;
	vector.k = to->z - from->z;
	/* (only whether anything is in the way: with the level in the way its
	objects aren't tested -- collisions.c; with an end object, the nearest
	hit, which may be that object) */
	n64_collision_any_hit = end_object_index == NONE;
	blocked = collision_test_vector(
		FLAG(_collision_test_front_facing_surfaces_bit) | FLAG(_collision_test_structure_bit) |
			FLAG(_collision_test_objects_bit) | _collision_test_objects_sight_blocking_flags,
		from, &vector, ignore_object_index, &collision);
	n64_collision_any_hit = 0;
	bot_profile_end(0, profile_start);
	return !blocked || (end_object_index != NONE && collision.type == _collision_result_object &&
		collision.object_index == end_object_index);
}

static boolean line_of_sight(
	real_point3d const *from,
	real_point3d const *to,
	long ignore_object_index)
{
	return line_of_sight_past(from, to, ignore_object_index, NONE);
}

struct structure_bsp *global_structure_bsp_get(void);

/* the program's straight-walk test (n64_ai_direct_path, n64_bots_stub.c),
timed with the bots' own */
static boolean bot_direct_path(
	real_point3d const *start,
	long start_surface,
	real_point3d const *goal,
	long goal_surface,
	struct path_result *path)
{
	unsigned long profile_start = bot_profile_start();
	boolean found = n64_ai_direct_path(start, start_surface, goal, goal_surface, path);

	bot_profile_end(1, profile_start);
	return found;
}

/* the bot weapons table's entry for a weapon object's definition, or NONE */
static short weapon_entry(
	long weapon_index)
{
	struct object_datum *object;
	short i;

	if (weapon_index == NONE || !(object = object_try_and_get(weapon_index)))
		return NONE;
	for (i = 0; i < NUMBER_OF_BOT_WEAPONS; i++)
	{
		if (bots.weapon_definitions[i] != NONE && bots.weapon_definitions[i] == object->definition_index)
			return i;
	}
	return NONE;
}

static short weapon_score(
	long weapon_index)
{
	short entry = weapon_entry(weapon_index);

	return entry == NONE ? 0 : bot_weapons[entry].score;
}

/* ---------- the game's side */

/* (the module just loaded: its state is new; the lobby and the path's
obstacle avoidance are the program's, n64_bots_begin. FALSE: no room for
the bots' records) */
static int bots_begin(
	int count,
	int skill,
	int teams)
{
	csmemset(&bots, 0, sizeof(bots));
	bots.teams = teams != 0;
	bots.count = (short)PIN(count, 0, MAXIMUM_BOTS);
	bots.skill = (short)PIN(skill, 0, 3);
	bots.active = bots.count > 0;
	bots.random = n64_ticks() | 1;
	/* (the bots' own records: none without the room for them) */
	if (bots.active && (bots.bots = (struct bot *)malloc(bots.count * sizeof(struct bot))) == NULL)
		bots.active = FALSE;
	return bots.active;
}

static void bots_free_links(
	void)
{
	if (bot_links.links)
		free(bot_links.links);
	csmemset(&bot_links, 0, sizeof(bot_links));
}

static void bots_stop(
	void)
{
	bots.active = FALSE;
	bots.count = 0;
	bots.created = 0;
	bots.search_owner = 0;
	if (bots_path_state && bots_path_state != n64_bots_path_room)
		free(bots_path_state);
	bots_path_state = NULL;
	if (bots.bots)
	{
		free(bots.bots);
		bots.bots = NULL;
	}
	if (bots.rocks)
	{
		free(bots.rocks);
		bots.rocks = NULL;
	}
	bots.rock_count = 0;
	bots_free_links();
}

/* how often a bot's pose is made (objects.c, n64_far_ai_biped), in ticks:
every other with 4 to 6 bots, every third with 7 or 8 (the user's choice:
each biped costs ~2.7 ms of a tick; with ANIMATIONS HALF RATE counted on
its half-speed clock there: every fourth or sixth) */
static int n64_bots_pose_interval(
	void)
{
	short count = bots.active ? bots.created : 0;

	return count >= 7 ? 3 : count >= 4 ? 2 : 1;
}

/* a bot's own (objects.c, n64_far_ai_biped): the count's rate near and in
view, or firing; less often far or out of view, least both (bot_detail).
With three or four views, every other tick at most */
static int bot_pose_interval(
	long unit_index)
{
	extern int n64_view_total;
	struct bot *bot = bot_of_unit(unit_index);
	int interval = n64_bots_pose_interval();

	if (bot && !bot->firing)
	{
		short detail = bot_detail(bot);

		if (detail == _bot_detail_reduced)
			interval = MAX(interval + 1, 2);
		else if (detail == _bot_detail_least)
			interval = MAX(interval * 2, 4);
	}
	if (n64_view_total >= 3 && interval < 2)
		interval = 2;
	return interval;
}

/* how often bots think: as their pose, or every fourth tick with
ANIMATIONS HALF RATE (n64_menu.c; the user's ask) -- its timers, turning
and chances count by the ticks since its last thought, so it plays the
same, slower to react */
static int n64_bots_update_interval(
	void)
{
	extern int n64_half_animation_rate;

	return n64_half_animation_rate ? 4 : n64_bots_pose_interval();
}

/* bipeds.c's (biped_update): a bot's movement and its physics every other
tick, twice as far, with four bots or more (the user's ask: its physics was
the dearest part of a biped's tick after its pose); else every tick */
static int bot_move_interval(
	long unit_index)
{
	if (!bots.active || bots.created < 4)
		return 1;
	return bot_of_unit(unit_index) ? 2 : 1;
}

/* one bot's: twice that far from every player and in no view (it fights
the other bots out there; near or seen it stays as quick) */
static short bot_think_interval(
	struct bot *bot)
{
	short interval = (short)n64_bots_update_interval();

	if (bot_detail(bot) == _bot_detail_least)
		interval = (short)MAX(interval * 2, 4);
	return interval;
}

/* the bot a player is (its number, 0 on), or -1 */
static int bot_number(
	long player_index)
{
	short i;

	for (i = 0; bots.active && i < bots.created; i++)
	{
		if (bots.bots[i].player_index == player_index)
			return i;
	}
	return -1;
}

/* players_update_after_game's (players.c, HALO_N64): whether a player's
nearby objects are looked over this tick (what its action button would
do, the items walked over): a bot's only before a tick it thinks -- it
presses its buttons then -- the rest every tick. A tick's actions come at
its start, so the tick before n64_bots_actions' next thought */
static boolean bots_examine_turn(
	long player_index)
{
	int number;

	if (!bots.active || (number = bot_number(player_index)) < 0)
		return TRUE;
	return game_time_get() + 1 >= bots.bots[number].next_think;
}

/* the look for gates (the gates section), all of it as a bot game starts,
before its first tick: no frame pays for it. It stops after GATE_LOOK_STEPS
calls (the most a map took: 487, Custom Edition's Mystic; 357 on the
Multiplayer and PC maps, Infinity): a map gives the same gates on every
machine. GATE_LOOK_MICROSECONDS is a safety net far above every map's time
(777 ms at most in ares); only if it stops a look can the gates depend on
the machine. At a stop the gates found, each proven, are kept (the one under
test given back); a line gives the gates, steps, time and stopping limit */
#define GATE_LOOK_STEPS 768
#define GATE_LOOK_MICROSECONDS 2000000
static void bots_find_gates(void);
static boolean bots_path_data(void);
static void bot_gate_drop(byte *pathfinding);
static void bots_load_links(void);
static short surface_floor(long surface_index);
static void bots_find_rocks(void);
static void bots_look_for_gates(
	void)
{
	unsigned long long start = n64_microseconds();
	unsigned long elapsed = 0, steps = 0;
	char const *limit = NULL;
	char line[128];

	while (!bots.gates_found)
	{
		bots_find_gates();
		steps++;
		elapsed = (unsigned long)(n64_microseconds() - start);
		if (!bots.gates_found && (steps >= GATE_LOOK_STEPS || elapsed > GATE_LOOK_MICROSECONDS))
		{
			struct structure_bsp *structure = global_structure_bsp_get();

			limit = steps >= GATE_LOOK_STEPS ? "steps" : "time";
			if (structure && bots.gate_object != NONE)
				bot_gate_drop((byte *)structure->pathfinding_surfaces.address);
			bots.gates_found = TRUE;
			bot_gates.complete = TRUE;
		}
	}
	if (limit)
		snprintf(line, sizeof(line), "n64: the bots' look for gates stopped at its %s limit: %d gates kept, %lu steps, %lu ms",
			limit, (int)bot_gates.count, steps, elapsed / 1000);
	else
		snprintf(line, sizeof(line), "n64: the bots' gates: %d, looked for in %lu steps, %lu ms", (int)bot_gates.count,
			steps, elapsed / 1000);
	n64_log(line);
}

/* main.c's create_local_players, after the players on the controllers:
the bots, on the team with fewer players in a team game */
static void bots_create_players(
	void)
{
	struct data_iterator iterator;
	struct player_datum *player;
	int human_teams[4], human_count = 0;
	short i;

	bots.created = 0;
	csmemset(&objectives, 0, sizeof(objectives));
	for (i = 0; i < MAXIMUM_BOTS; i++) bot_ghost_spawn_units[i] = NONE;
	/* The native map has loaded now; keep this scratch (under 32 KiB) outside the
	arena, rather than pinning its released tail before a larger map loads. */
	if (bots.active && !bots_path_state && bots_path_data())
		bots_path_state = (struct path_state *)(n64_bots_path_room ? n64_bots_path_room : malloc(path_state_long_size()));
	if (!bots.active)
		return;
	bots_load_links();
	bots_look_for_gates();
	bots_find_rocks();
	data_iterator_new(&iterator, player_data);
	while ((player = data_iterator_next(&iterator)) != NULL && human_count < 4)
		human_teams[human_count++] = player->network_player_data.team_index & 1;
	for (i = 0; i < bots.count; i++)
	{
		struct network_player network_player;
		struct bot *bot = &bots.bots[bots.created];
		char name[12];
		short c, team = (short)n64_bot_lobby_team(i, human_teams, human_count);
		short ghost_profile = (short)n64_bot_lobby_profile(i, bots.count);
		long player_index;

		csmemset(&network_player, 0, sizeof(network_player));
		/* The native profile is bounded to eleven characters; the scoreboard
		uses the complete Ghost name through n64_bots_display_name. */
		snprintf(name, sizeof(name), "%s", ghost_profile == N64_GHOST_CHAOTIC ? "ChaoticSP1" :
			ghost_profile == N64_GHOST_KODE ? "KodeBrkr16" : n64_bot_lobby_name(i, bots.count));
		for (c = 0; name[c] && c < 11; c++)
			network_player.name[c] = (wchar_t)name[c];
		/* (in a team game the team's colour, as the menu gives the players) */
		network_player.primary_color_index = bots.teams ? (team ? 3 : 2) :
			ghost_profile == N64_GHOST_CHAOTIC ? 6 : ghost_profile == N64_GHOST_KODE ? 12 : bot_colors[i];
		/* (a machine holds four players: the bots on machines 1 to 4) */
		network_player.machine_index = (char)(1 + i / 4);
		network_player.controller_index = (char)(i % 4);
		network_player.team_index = (char)team;
		network_player.player_list_index = (char)(4 + i);
		player_index = player_new(1 + i / 4, NONE, NONE, &network_player);
		if (player_index == NONE)
			break;
		csmemset(bot, 0, sizeof(*bot));
		bot->ghost_profile = ghost_profile;
		bot->player_index = player_index;
		bot->unit_index = NONE;
		bot->target_unit = NONE;
		bot->goal_weapon = NONE;
		bot->given_up_weapon = NONE;
		bot->goal_vehicle = NONE;
		bot->given_up_vehicle = NONE;
		bot->flip_vehicle = NONE;
		bot->role_unit = NONE;
		bot->role_surface = NONE;
		bot->flag_known_unit = NONE;
		bots.created++;
	}
	{
		char line[64];

		/* (and when the path search's memory did not fit: no paths then) */
		snprintf(line, sizeof(line), "n64: %d bots (skill %d)%s", bots.created, bots.skill,
			bots_path_state ? "" : ", no path memory");
		n64_log(line);
	}
}

/* the map's weapons, once its game has started */
static void resolve_weapons(
	void)
{
	short i;

	if (bots.resolved)
		return;
	bots.resolved = TRUE;
	for (i = 0; i < NUMBER_OF_BOT_WEAPONS; i++)
		bots.weapon_definitions[i] = tag_loaded('weap', bot_weapons[i].name);
}

/* ---------- gates

A scenery object can close a passage that the level's path data leaves
open: Sidewinder's grate (door_blast_collision) in the tunnel between the
two bases. The path data holds the level only (Halo leaves objects to its
AI's obstacle avoidance, which the bots go without: n64_bots_begin), so the
straight-walk test and the search lead through such an object, and a bot
walks into it for good, its target or its objective on the other side. At
a game's start, before its first tick, the bots look for each one
(bots_look_for_gates, at most 768 steps): on a way through its middle a body ray meets it at 0.5 and at 1.4
above the ground and the path data allows the straight walk; the straight
walks beside it, just past its bounding sphere, are not allowed; and every
walk allowed across its width meets it. They take the pathfinding surfaces
under it out of the path data, so that ways lead round it (for as long as
the map's image stays: the next game on the same map keeps them), and no
straight walk crosses it; and an enemy behind one (the straight line to it
crosses one) is no target to go for, unless it is the one it fights and sees */

/* whether the level's path data has one entry for each of its surfaces: that
of an odd Custom Edition map may have fewer or none. Its bots plan no ways */
static boolean bots_path_data(
	void)
{
	struct structure_bsp const *structure = global_structure_bsp_get();

	return structure && structure->collision_bsp.count > 0 && structure->pathfinding_surfaces.count ==
		TAG_BLOCK_GET_ELEMENT(&structure->collision_bsp, 0, struct collision_bsp)->surfaces.count;
}

/* the ground under a point (a ray down 3 units from 0.5 above it) and its
surface, or NONE */
static long bot_ground(
	real_point3d const *point,
	real_point3d *ground)
{
	struct collision_result collision;
	real_point3d from = *point;
	real_vector3d down = { 0.f, 0.f, -3.f };

	from.z += 0.5f;
	*ground = *point;
	if (collision_test_vector(FLAG(_collision_test_front_facing_surfaces_bit) | FLAG(_collision_test_structure_bit),
		&from, &down, NONE, &collision) && collision.type == _collision_result_structure)
	{
		*ground = collision.point;
		return collision.surface_index;
	}
	return NONE;
}

/* whether the path data allows a straight walk between the ground under two
points (at nearly one height) */
static boolean bot_walk_allowed(
	real_point3d const *from,
	real_point3d const *to)
{
	struct path_result path;
	real_point3d a, b;
	long sa = bot_ground(from, &a), sb = bot_ground(to, &b);

	return sa != NONE && sb != NONE && fabsf(a.z - b.z) < 1.f && bot_direct_path(&a, sa, &b, sb, &path);
}

/* where a body ray (0.5 above the ground) between two points first meets
a scenery object, if that is the one asked for */
static boolean bot_meets_object(
	real_point3d const *from,
	real_point3d const *to,
	long object_index,
	real_point3d *hit)
{
	struct collision_result collision;
	real_point3d a = *from, b = *to;
	real_vector3d ray;

	a.z += 0.5f;
	b.z += 0.5f;
	vector_from_points3d(&a, &b, &ray);
	if (!collision_test_vector(FLAG(_collision_test_objects_bit) | FLAG(_collision_test_objects_scenery_bit),
		&a, &ray, NONE, &collision) || collision.type != _collision_result_object || collision.object_index != object_index)
	{
		return FALSE;
	}
	*hit = collision.point;
	return TRUE;
}

/* a candidate's geometry for a way through it: across it (u) and along it
(p), the points before and behind it on that way, and its offsets across
its width (both ends and the middle included) */
#define GATE_STEP 0.25f
#define GATE_OFFSETS_PER_TICK 4

static void bot_gate_geometry(
	struct object_datum const *object,
	short way,
	real_vector2d *u,
	real_vector2d *p,
	real_point3d *a,
	real_point3d *b,
	short *offsets)
{
	static real const ways[4][2] = { { 1.f, 0.f }, { 0.7071f, 0.7071f }, { 0.f, 1.f }, { -0.7071f, 0.7071f } };
	real r = object->object.bounding_sphere_radius, reach = r + 0.6f;

	u->i = ways[way][0];
	u->j = ways[way][1];
	p->i = -u->j;
	p->j = u->i;
	*a = *b = object->object.bounding_sphere_center;
	a->x -= u->i * reach; a->y -= u->j * reach;
	b->x += u->i * reach; b->y += u->j * reach;
	*offsets = (short)(2 * (short)ceilf(r / GATE_STEP) + 1);
}

/* the points before and behind a candidate at one of its offsets */
static void bot_gate_offset(
	struct object_datum const *object,
	real_vector2d const *p,
	real_point3d const *a,
	real_point3d const *b,
	short offsets,
	short n,
	real_point3d *ta,
	real_point3d *tb)
{
	real r = object->object.bounding_sphere_radius;
	real t = offsets > 1 ? -r + 2.f * r * n / (offsets - 1) : 0.f;

	*ta = *a;
	*tb = *b;
	ta->x += p->i * t; ta->y += p->j * t;
	tb->x += p->i * t; tb->y += p->j * t;
}

/* whether the straight line between two points crosses gate i's line
(bot_gates; the candidate's while the look tests it), at a height where
the gate stands (its foot to 2.5 above); half-open: a point on a line
counts as on its positive side, so a way that bends on the gate's line
crosses it once */
static boolean bot_crosses_gate(
	real_point3d const *from,
	real_point3d const *to,
	short i)
{
	real_point2d const *a = &bot_gates.gates[i].a, *b = &bot_gates.gates[i].b;
	real ex = b->x - a->x, ey = b->y - a->y, fx = to->x - from->x, fy = to->y - from->y;
	real d1 = ex * (from->y - a->y) - ey * (from->x - a->x), d2 = ex * (to->y - a->y) - ey * (to->x - a->x);
	real d3 = fx * (a->y - from->y) - fy * (a->x - from->x), d4 = fx * (b->y - from->y) - fy * (b->x - from->x);

	if ((d1 < 0.f) != (d2 < 0.f) && (d3 < 0.f) != (d4 < 0.f))
	{
		/* (the height of the line where it crosses; d1 and d2 differ here) */
		real z = from->z + (to->z - from->z) * d1 / (d1 - d2);

		return z > bot_gates.gates[i].z - 1.f && z < bot_gates.gates[i].z + 2.5f;
	}
	return FALSE;
}

/* a candidate given up: the surfaces it took out back, its search for a
way round ended */
static void bot_gate_drop(
	byte *pathfinding)
{
	short i;

	for (i = 0; i < bots.gate_surface_count && i < MAXIMUM_BOT_GATE_SURFACES; i++)
		pathfinding[bots.gate_surfaces[i]] = bots.gate_values[i];
	bots.gate_surface_count = 0;
	if (bots.gate_searching)
	{
		bots.gate_searching = FALSE;
		if (bots.search_owner == BOT_GATE_SEARCH)
			bots.search_owner = 0;
	}
	bots.gate_object = NONE;
}

/* the look, a step a call (bots_look_for_gates calls it until it is over):
the scenery's candidates one by one -- a collision model, a bounding sphere
0.75 to 4 units in radius -- each way through one a call, then its width and
its surfaces a few offsets a call */
static void bots_find_gates(
	void)
{
	struct structure_bsp *structure = global_structure_bsp_get();
	byte *pathfinding = structure ? (byte *)structure->pathfinding_surfaces.address : NULL;
	char const *scenario = global_scenario_index != NONE ? tag_get_name(global_scenario_index) : NULL;
	struct object_datum *object;
	real_vector2d u, p;
	real_point3d a, b;
	short offsets, n;

	if (!bots.gates_begun)
	{
		bots.gates_begun = TRUE;
		bots.gate_object = NONE;
		/* (the same map's image as the last game's, its look over and its
		gates still out of its path data: they stand) */
		if (pathfinding && scenario && bot_gates.complete && bot_gates.structure == structure &&
			!strcmp(bot_gates.scenario, scenario) && (bot_gates.probe == NONE ||
			(bot_gates.probe < structure->pathfinding_surfaces.count && !pathfinding[bot_gates.probe])))
		{
			bots.gates_found = TRUE;
			return;
		}
		csmemset(&bot_gates, 0, sizeof(bot_gates));
		bot_gates.structure = structure;
		bot_gates.probe = NONE;
		if (scenario)
			snprintf(bot_gates.scenario, sizeof(bot_gates.scenario), "%s", scenario);
		object_iterator_new(&bots.gate_iterator, _object_mask_scenery, 0);
	}
	if (!pathfinding || !bots_path_state)
	{
		bots.gates_found = TRUE;
		return;
	}
	if (bots.gate_object == NONE || !(object = object_try_and_get(bots.gate_object)))
	{
		/* (one that is gone: nothing of it kept) */
		if (bots.gate_object != NONE)
			bot_gate_drop(pathfinding);
		/* (the next candidate; none: the look is over) */
		do
		{
			object = bot_gates.count < MAXIMUM_BOT_GATES ? object_iterator_next(&bots.gate_iterator) : NULL;
			if (!object)
			{
				bots.gates_found = TRUE;
				bot_gates.complete = TRUE;
				return;
			}
		} while (object->object.bounding_sphere_radius < 0.75f || object->object.bounding_sphere_radius > 4.f ||
			object_definition_get(object->definition_index)->object.collision_model.index == NONE);
		bots.gate_object = bots.gate_iterator.index;
		bots.gate_way = 0;
		bots.gate_stage = 0;
		bots.gate_offset = 0;
		bots.gate_line = FALSE;
		bots.gate_surface_count = 0;
	}
	bot_gate_geometry(object, bots.gate_way, &u, &p, &a, &b, &offsets);
	switch (bots.gate_stage)
	{
	case 0:
	{
		/* (a way: the ground on both sides, a body ray meets it there, at
		0.5 and at 1.4 above the ground -- no low thing to jump over -- and the
		path data allows the straight walk through it) */
		real_point3d sa, sb, ha, hb, hit;
		real side;

		if (bot_ground(&a, &sa) == NONE || bot_ground(&b, &sb) == NONE ||
			!bot_meets_object(&sa, &sb, bots.gate_object, &hit))
		{
			break;
		}
		ha = sa; hb = sb;
		ha.z += 0.9f; hb.z += 0.9f;
		if (!bot_meets_object(&ha, &hb, bots.gate_object, &hit) || !bot_walk_allowed(&a, &b))
			break;
		/* (no way round it beside it, just past its bounding sphere: one
		walk allowed there, and it is no gate whatever the way) */
		for (side = -1.f; side <= 1.f; side += 2.f)
		{
			real reach = side * (object->object.bounding_sphere_radius + 0.6f);
			real_point3d sa2 = a, sb2 = b;

			sa2.x += p.i * reach; sa2.y += p.j * reach;
			sb2.x += p.i * reach; sb2.y += p.j * reach;
			if (bot_walk_allowed(&sa2, &sb2))
			{
				bots.gate_object = NONE;
				return;
			}
		}
		bots.gate_stage = 1;
		bots.gate_offset = 0;
		return;
	}
	case 1:
		/* (across its width every walk the path data allows meets it: no
		way past it there either) */
		for (n = bots.gate_offset; n < offsets && n < bots.gate_offset + GATE_OFFSETS_PER_TICK; n++)
		{
			real_point3d ta, tb, ga, gb, face;

			bot_gate_offset(object, &p, &a, &b, offsets, n, &ta, &tb);
			if (bot_ground(&ta, &ga) != NONE && bot_ground(&tb, &gb) != NONE &&
				!bot_meets_object(&ga, &gb, bots.gate_object, &face) && bot_walk_allowed(&ta, &tb))
			{
				bots.gate_object = NONE;
				return;
			}
		}
		bots.gate_offset = n;
		if (n >= offsets)
		{
			bots.gate_stage = 2;
			bots.gate_offset = 0;
		}
		return;
	case 2:
		/* a gate: across its width, the surfaces under it (0.1 before and
		behind each face) out of the path data, and its line kept */
		for (n = bots.gate_offset; n < offsets && n < bots.gate_offset + GATE_OFFSETS_PER_TICK; n++)
		{
			real_point3d ta, tb, ga, gb;
			short d;

			bot_gate_offset(object, &p, &a, &b, offsets, n, &ta, &tb);
			if (bot_ground(&ta, &ga) == NONE || bot_ground(&tb, &gb) == NONE)
				continue;
			for (d = 0; d < 2; d++)
			{
				real_point3d face, under, ground;
				short e;

				if (!bot_meets_object(d ? &gb : &ga, d ? &ga : &gb, bots.gate_object, &face))
					continue;
				if (!d)
				{
					if (!bots.gate_line)
					{
						bot_gates.gates[bot_gates.count].a.x = face.x;
						bot_gates.gates[bot_gates.count].a.y = face.y;
						bot_gates.gates[bot_gates.count].z = ga.z;
						bots.gate_line = TRUE;
					}
					bot_gates.gates[bot_gates.count].b.x = face.x;
					bot_gates.gates[bot_gates.count].b.y = face.y;
				}
				for (e = -1; e <= 1; e += 2)
				{
					long surface;

					under = face;
					under.x += 0.1f * u.i * e; under.y += 0.1f * u.j * e;
					under.z -= 0.5f;
					surface = bot_ground(&under, &ground);
					if (surface >= 0 && surface < structure->pathfinding_surfaces.count && pathfinding[surface])
					{
						/* (more than it can give back: no gate) */
						if (bots.gate_surface_count >= MAXIMUM_BOT_GATE_SURFACES)
						{
							bot_gate_drop(pathfinding);
							return;
						}
						bots.gate_surfaces[bots.gate_surface_count] = surface;
						bots.gate_values[bots.gate_surface_count] = pathfinding[surface];
						bots.gate_surface_count++;
						pathfinding[surface] = 0;
					}
				}
			}
		}
		bots.gate_offset = n;
		if (n >= offsets)
			bots.gate_stage = 3;
		return;
	case 3:
	{
		/* (a gate only when proven: a search from one side to the other, in
		the path data with its surfaces out, no longer than 2.5 times the way
		through plus 6 units, in parts, when no bot's search goes on, that
		finds no way round it -- a passage that bends round it, wide enough;
		a way found counts unless a leg Halo builds of it (at most four)
		crosses its line. Its surfaces back, no gate, when the search finds
		one or cannot run: an end with no path data under it, or on a surface
		it took out (Halo's search takes its start as it is: from there it
		could pass through, and the surface reaches past the object)) */
		boolean found = FALSE;
		real_point3d sa, sb;

		if (!bots.gate_searching && bots.gate_line)
		{
			struct path_input input;
			long fa, fb;
			short i;

			if (bots.search_owner)
				return;
			fa = bot_ground(&a, &sa);
			fb = bot_ground(&b, &sb);
			for (i = 0; i < bots.gate_surface_count; i++)
			{
				if (bots.gate_surfaces[i] == fa || bots.gate_surfaces[i] == fb)
					fa = NONE;
			}
			if (fa != NONE && fb != NONE)
			{
				path_input_new(&input, 0.3f, FALSE, NONE);
				path_input_set_start(&input, &sa, fa);
				path_input_set_search_bounds(&input, 2.5f * distance3d(&sa, &sb) + 6.f);
				path_state_new(&input, bots_path_state, NULL);
				path_state_destination(bots_path_state, &sb, fb, 0.5f);
				if (path_state_find_begin(bots_path_state))
				{
					bots.search_owner = BOT_GATE_SEARCH;
					bots.gate_searching = TRUE;
				}
			}
			if (!bots.gate_searching)
			{
				bot_gate_drop(pathfinding);
				return;
			}
		}
		if (bots.gate_searching)
		{
			struct path_result way;

			if (!path_state_find_continue(bots_path_state, SEARCH_SURFACES_PER_TICK, &found))
				return;
			bots.gate_searching = FALSE;
			bots.search_owner = 0;
			if (found && path_state_build_path(bots_path_state, &way))
			{
				real_point3d const *at;
				short k;

				bot_ground(&a, &sa);
				at = &sa;
				for (k = 0; found && k < way.step_count; k++)
				{
					if (bot_crosses_gate(at, &way.steps[k].point, bot_gates.count))
						found = FALSE;
					at = &way.steps[k].point;
				}
			}
		}
		if (found || !bots.gate_line)
		{
			bot_gate_drop(pathfinding);
			return;
		}
		if (bot_gates.probe == NONE && bots.gate_surface_count > 0)
			bot_gates.probe = bots.gate_surfaces[0];
		bot_gates.count++;
		bots.gate_object = NONE;
		return;
	}
	}
	/* (that way failed: the next, or the next candidate) */
	if (++bots.gate_way >= 4)
		bots.gate_object = NONE;
}

/* whether the straight line between two points crosses a gate's line, at a
height where the gate stands (its foot to 2.5 above) */
static boolean bot_behind_gate(
	real_point3d const *from,
	real_point3d const *to)
{
	short i;

	for (i = 0; i < bot_gates.count; i++)
	{
		if (bot_crosses_gate(from, to, i))
			return TRUE;
	}
	return FALSE;
}

/* ---------- thinking */

/* whether a unit is hidden by its active camouflage from a bot so far
away (horizontally): Halo's AI never sees one cloaked over half
(actor_perception.c) but notices it when it fires (weapons.c makes the
shot known, actors.c); a bot sees one within 2 units, or for 1 s after it
fired. In SCREEN CHEAT every living player is hidden so, with what the
module adds (n64_screen_cheat.c: the shot heard or its flash seen, a
moving vehicle's riders, the place noticed kept) */
static boolean bot_unnoticed(
	struct bot const *bot,
	long unit_index,
	real distance,
	boolean enemy)
{
	struct unit_datum *unit = unit_get(unit_index);
	long weapon_index;

	if (n64_screen_cheat && n64_screen_cheat_entry)
		return n64_screen_cheat_entry->bot_unseen(bot->unit_index, unit_index, distance, enemy);
	if ((!n64_screen_cheat && unit->unit.active_camouflage <= 0.5f) || distance < 2.f)
		return FALSE;
	weapon_index = unit_inventory_get_weapon(unit_index, unit->unit.current_weapon_index);
	if (weapon_index != NONE)
	{
		long fired = weapon_get(weapon_index)->weapon.game_time_last_fired;

		if (fired > 0 && game_time_get() - fired <= TICKS_PER_SECOND)
			return FALSE;
	}
	return TRUE;
}

/* (an enemy: SCREEN CHEAT's module keeps the place where it noticed one) */
#define bot_camouflaged(bot, unit_index, distance) bot_unnoticed((bot), (unit_index), (distance), TRUE)

/* SCREEN CHEAT: whether a bot does not notice a player's unit (from where
the bot is), for what the bot would otherwise know of it: a teammate near,
a person by a vehicle, a rider, another bot's plan (one call site each; the
callers test n64_screen_cheat first) */
static __attribute__((noinline)) boolean bot_screen_cheat_unnoticed(
	struct bot const *bot,
	long unit_index,
	boolean enemy)
{
	real_point3d from, at;

	/* (a rider's own position is its seat's, in its vehicle: objects.c,
	object_get_origin) */
	return bot_unnoticed(bot, unit_index, horizontal_distance(object_get_origin(bot->unit_index, &from),
		object_get_origin(unit_index, &at)), enemy);
}

static long bot_hidden_enemy(struct bot const *bot); /* (the objectives section) */

/* the nearest enemy's living unit: another team's player in a team game,
any other player otherwise -- none it cannot see for its camouflage
(bot_camouflaged: it would otherwise go straight for it, its way found
from where it truly is) */
static long nearest_enemy(
	struct bot *bot,
	real_point3d const *from)
{
	struct player_datum *self = player_get(bot->player_index);
	boolean teams = game_engine_has_teams();
	struct data_iterator iterator;
	struct player_datum *player;
	long best = NONE;
	real best_distance = 1e9f;
	/* (CTF: its own flag's carrier only where it knows it) */
	long hidden = bot_hidden_enemy(bot);

	data_iterator_new(&iterator, player_data);
	while ((player = data_iterator_next(&iterator)) != NULL)
	{
		real_point3d position;
		real d;

		if (iterator.datum_index == bot->player_index || !unit_alive(player->unit_index))
			continue;
		if ((teams && player->team_index == self->team_index) || player->unit_index == hidden)
			continue;
		/* (a rider's own position is its seat's, in its vehicle: objects.c,
		object_get_origin) */
		d = horizontal_distance(from, object_get_origin(player->unit_index, &position));
		if (bot_camouflaged(bot, player->unit_index, d))
			continue;
		/* (none behind a gate -- the way to it goes round, far -- but the one it
		fights while it sees it) */
		if (bot_gates.count && !(player->unit_index == bot->target_unit && bot->target_visible) &&
			bot_behind_gate(from, &position))
		{
			continue;
		}
		/* (the one it is fighting stays a little nearer than it is) */
		if (player->unit_index == bot->target_unit)
			d -= 3.f;
		if (d < best_distance)
		{
			best_distance = d;
			best = player->unit_index;
		}
	}
	return best;
}

/* whether a teammate (a player of its team in a team game, not itself)
stands within 3 units of a point: no grenade there */
static boolean teammate_near(
	struct bot *bot,
	real_point3d const *point)
{
	struct player_datum *self = player_get(bot->player_index);
	struct data_iterator iterator;
	struct player_datum *player;

	if (!game_engine_has_teams())
		return FALSE;
	data_iterator_new(&iterator, player_data);
	while ((player = data_iterator_next(&iterator)) != NULL)
	{
		real_point3d position;

		if (iterator.datum_index == bot->player_index || player->team_index != self->team_index ||
			!unit_alive(player->unit_index))
		{
			continue;
		}
		/* (SCREEN CHEAT: a teammate it does not notice, none) */
		if (distance_squared3d(object_get_origin(player->unit_index, &position), point) < 3.f * 3.f &&
			!(n64_screen_cheat && bot_screen_cheat_unnoticed(bot, player->unit_index, FALSE)))
			return TRUE;
	}
	return FALSE;
}

/* whether a straight piece of a bot's way passes within a distance of the
place it goes round (bot->avoid; on that floor) */
static boolean bot_passes_avoided(
	struct bot const *bot,
	real_point3d const *from,
	real_point3d const *to,
	real distance)
{
	real i = to->x - from->x, j = to->y - from->y, length_squared = i * i + j * j;
	real t = 0.f;

	if (bot->avoid_ticks <= 0)
		return FALSE;
	if (length_squared > 0.0001f)
	{
		t = ((bot->avoid.x - from->x) * i + (bot->avoid.y - from->y) * j) / length_squared;
		t = PIN(t, 0.f, 1.f);
	}
	i = from->x + t * i - bot->avoid.x;
	j = from->y + t * j - bot->avoid.y;
	return i * i + j * j < distance * distance && fabsf(from->z + t * (to->z - from->z) - bot->avoid.z) < 1.5f;
}

static boolean bot_in_driver_seat(struct bot const *bot);
static real bot_drive_cost(long surface_index, real_point3d const *entry_point, real distance);
static real bot_drive_room(long vehicle_index);
static boolean bot_road_wide(real_point3d const *from, long from_surface, real_point3d const *to, long to_surface, real room,
	boolean whole);

/* the last node of the way found by the search, and that way's end, as
path_state_build_path takes them */
static struct path_node const *bots_way_end(
	real_point3d const **place)
{
	struct path_state *state = bots_path_state;
	short node_index = path_node_from_hash_table(state, state->destination.surface_index);

	*place = node_index != NONE ? &state->destination.point : &state->closest_point;
	return path_get_node(state, node_index != NONE ? node_index : state->closest_node_index);
}

/* a long way found by the search (each surface's place: where the way
leaves it) is cut at the LONGEST_WAY'th place from the first the bot is
not at already (the smoothing tests every place of a way from each of its
bends, up to 20 ms and more in one tick, and the bot plans again within
PATH_LIFETIME); that first place's depth */
static short bots_cut_way(
	boolean *cut)
{
	struct path_state *state = bots_path_state;
	real_point3d const *place;
	struct path_node const *end = bots_way_end(&place), *node = end;
	short first = end->depth;

	while (node->parent_node_index != NONE)
	{
		place = &node->entry_point;
		node = path_get_node(state, node->parent_node_index);
		if (horizontal_distance(&bots.search_start, place) > PATH_STEP_REACH)
			first = node->depth;
	}
	*cut = end->depth >= first + LONGEST_WAY;
	for (node = end; node->depth >= first + LONGEST_WAY; )
	{
		state->destination.point = node->entry_point;
		node = path_get_node(state, node->parent_node_index);
		state->destination.surface_index = node->surface_index;
	}
	return first;
}

/* the way as the search found it, for one the smoothing spoils: from its
first place the bot is not at already (bots_cut_way), as many as the path
holds */
static void bots_unsmoothed_way(
	struct path_result *path,
	short first)
{
	real_point3d const *place;
	struct path_node const *node = bots_way_end(&place);
	struct path_step way[LONGEST_WAY];
	short count = node->depth - first + 1, i;

	for (i = count - 1; i >= 0; i--)
	{
		way[i].point = *place;
		way[i].surface_index = node->surface_index;
		place = &node->entry_point;
		if (i > 0)
			node = path_get_node(bots_path_state, node->parent_node_index);
	}
	path->steps_finish_path = count <= (short)NUMBEROF(path->steps);
	path->step_count = (char)MIN(count, (short)NUMBEROF(path->steps));
	csmemcpy(path->steps, way, path->step_count * sizeof(way[0]));
}

/* whether Halo's smoothing broke off (path_smoothing.c: a piece blocked with
no edge to go round ends it there, the goal its next step all the same): the
way's last piece is not free -- from the pit straight at a ledge over it */
static boolean bots_way_breaks_off(
	struct path_result const *path)
{
	struct path_step const *steps = path->steps;
	short last = (short)(path->step_count - 1);
	struct path_collision_result collision;

	if (!path->steps_finish_path || last < 0)
		return FALSE;
	return structure_test_line2d(global_structure_bsp_get(), FALSE,
		(real_point2d const *)(last ? &steps[last - 1].point : &bots.search_start),
		last ? steps[last - 1].surface_index : bots_path_state->input.start_surface_index,
		(real_point2d const *)&steps[last].point, steps[last].surface_index, &collision);
}

/* the search's list of places is nearly full and the goal not reached: most
of them are closed ones that lead nowhere any more -- no open one, nor the
closest one, came by them. They are given back, and a bit for each of their
surfaces keeps the search from opening it again. The rest move together, and
the search goes on just as it would with a longer list. Once fewer than
CLEAR_LEAST come free it is of no more use */
#define CLEAR_LEAST 160

static void bots_clear_places(
	void)
{
	struct path_state *state = bots_path_state;
	short moved[PATH_NODE_LIST_SIZE], index, count = 0, k;

	if (!state->cleared)
	{
		csmemset(state->closed_surfaces, 0, (state->structure->pathfinding_surfaces.count + 7) / 8);
		state->cleared = TRUE;
	}
	csmemset(moved, NONE, sizeof(moved));
	/* (heap[0] is none: the closest node in its place) */
	for (k = 0; k < state->heap_count; k++)
	{
		index = k ? state->heap[k].node_index : state->closest_node_index;
		for (; index != NONE && moved[index] == NONE; index = state->node_list[index].parent_node_index)
			moved[index] = 0;
	}
	for (index = 0; index < state->node_count; index++)
	{
		struct path_node const *node = &state->node_list[index];

		if (moved[index] == NONE)
		{
			SET_FLAG(state->closed_surfaces[node->surface_index >> 3], node->surface_index & 7, TRUE);
			continue;
		}
		if (count != index)
			state->node_list[count] = *node;
		moved[index] = count++;
	}
	state->clearing_over = count > PATH_NODE_LIST_SIZE - CLEAR_LEAST;
	state->node_count = count;
	for (k = 1; k < state->heap_count; k++)
		state->heap[k].node_index = moved[state->heap[k].node_index];
	if (state->closest_node_index != NONE)
		state->closest_node_index = moved[state->closest_node_index];
	csmemset(state->hash_table, NONE, sizeof(state->hash_table));
	for (index = 0; index < count; index++)
	{
		struct path_node *node = &state->node_list[index];
		short hash_slot = (short)((node->surface_index & PATH_HASH_KEY_MASK) << 3);

		if (node->parent_node_index != NONE)
			node->parent_node_index = moved[node->parent_node_index];
		while (state->hash_table[hash_slot] != NONE)
			hash_slot = (short)((hash_slot + 1) & PATH_HASH_TABLE_MASK);
		state->hash_table[hash_slot] = index;
	}
}

/* whether a place is one that 16 bits hold in ROCK_UNITs, 1,000 units each
way (an odd Custom Edition map may lie farther off): no road and no circle
there, a driver goes straight */
static boolean bot_place_fits(
	real_point3d const *point)
{
	return fabsf(point->x) < 1000.f && fabsf(point->y) < 1000.f && fabsf(point->z) < 1000.f;
}

#if BOT_OBJECTIVES
/* a bot's road; make: one for it if it has none (NULL: none free) */
static struct bot_road *bot_road(
	struct bot const *bot,
	boolean make)
{
	short number = (short)(bot - bots.bots) + 1, i;
	struct bot_road *none = NULL;

	for (i = 0; i < MAXIMUM_BOT_ROADS; i++)
	{
		struct bot_road *road = &bot_roads[i];

		if (road->bot == number)
			return road;
		if (!none && (!road->bot || road->bot > bots.created || !unit_alive(bots.bots[road->bot - 1].unit_index) ||
			!bot_in_driver_seat(&bots.bots[road->bot - 1])))
		{
			none = road;
		}
	}
	if (!make || !none)
		return NULL;
	csmemset(none, 0, sizeof(*none));
	none->bot = number;
	return none;
}

static real_point3d *bot_road_place(
	struct bot_road const *road,
	short i,
	real_point3d *point)
{
	point->x = road->places[i][0] / ROCK_UNIT;
	point->y = road->places[i][1] / ROCK_UNIT;
	point->z = road->places[i][2] / ROCK_UNIT;
	return point;
}

/* a place that fits kept on a road */
static void bot_road_put(
	struct bot_road *road,
	short i,
	real_point3d const *point,
	long surface_index)
{
	road->surfaces[i] = (word)surface_index;
	road->places[i][0] = (short)(point->x * ROCK_UNIT);
	road->places[i][1] = (short)(point->y * ROCK_UNIT);
	road->places[i][2] = (short)(point->z * ROCK_UNIT);
}

/* a driver's search is over: the places of the way that it found (where the
way leaves each surface: the middle of an edge, not a wall's corner), one
each DRIVE_ROAD_SPACING units or more, behind those that the bot has still to
drive */
static void bots_keep_road(
	struct bot *bot)
{
	struct bot_road *road = bot_road(bot, FALSE);
	short had = (short)(road->count - road->index), count = 0, turn, k, at;
	boolean found, fits = TRUE;

	for (k = 0; k < had; k++)
	{
		road->surfaces[k] = road->surfaces[road->index + k];
		csmemcpy(road->places[k], road->places[road->index + k], sizeof(road->places[k]));
	}
	road->checked = (short)MAX(road->checked - road->index, 0);
	road->index = 0;
	/* (from the way's end back to its start: counted first, then kept) */
	for (turn = 0; turn < 2; turn++)
	{
		real_point3d const *place, *last = NULL;
		struct path_node const *node = bots_way_end(&place);

		at = 0;
		while (TRUE)
		{
			if (!last || distance_squared3d(place, last) >= DRIVE_ROAD_SPACING * DRIVE_ROAD_SPACING)
			{
				k = (short)(had + count - 1 - at);
				if (turn && k < DRIVE_ROAD_PLACES)
				{
					if (bot_place_fits(place))
						bot_road_put(road, k, place, node->surface_index);
					else
						fits = FALSE;
				}
				at++;
				last = place;
			}
			if (node->parent_node_index == NONE)
				break;
			place = &node->entry_point;
			node = path_get_node(bots_path_state, node->parent_node_index);
		}
		count = at;
	}
	found = path_node_from_hash_table(bots_path_state, bots_path_state->destination.surface_index) != NONE;
	road->count = (short)MIN(had + count, DRIVE_ROAD_PLACES);
	/* (no farther than it was: no more searches) */
	road->whole = (found && had + count <= DRIVE_ROAD_PLACES) || count <= 1;
	/* (a place too far off to be kept: no road there) */
	if (!fits)
	{
		road->count = had = 0;
		road->whole = TRUE;
	}
	/* (the new piece turns back past what is still to drive, out of a corner
	that the last one ended in: from there straight over to it) */
	for (k = 0; k < had; k++)
	{
		short on;

		for (on = (short)(road->count - 1); on > k + 2; on--)
		{
			short x = road->places[on][0] - road->places[k][0], y = road->places[on][1] - road->places[k][1];
			real_point3d from, to;
			struct path_collision_result result;

			if (abs(x) > 3 * (short)ROCK_UNIT || abs(y) > 3 * (short)ROCK_UNIT ||
				abs(road->places[on][2] - road->places[k][2]) > 2 * (short)ROCK_UNIT)
			{
				continue;
			}
			bot_road_place(road, k, &from);
			bot_road_place(road, on, &to);
			if (structure_test_line2d(global_structure_bsp_get(), FALSE, (real_point2d const *)&from, road->surfaces[k],
				(real_point2d const *)&to, road->surfaces[on], &result))
			{
				continue;
			}
			for (at = 0; on + at < road->count; at++)
			{
				road->surfaces[k + 1 + at] = road->surfaces[on + at];
				csmemcpy(road->places[k + 1 + at], road->places[on + at], sizeof(road->places[k]));
			}
			road->count = (short)(k + 1 + at);
			road->checked = MIN(road->checked, k + 1);
			had = 0;
			break;
		}
	}
	bot->path_valid = TRUE;
	bot->path.step_count = bot->path.step_index = 0;
	bot->link = 0;
	bot->link_phase = _bot_link_none;
}
#endif

/* the search going on: this tick's part, and once it is over the path to
its bot (a bot that died or changed bodies since gives it up); the next
search may begin TICKS_BETWEEN_PATHS after */
static void bots_search_step(
	void)
{
	struct bot *bot;
	boolean found, complete, built, cut = FALSE;
	short first = 0;
	unsigned long profile_start;

	if (!bots.search_owner || bots.search_owner > MAXIMUM_BOTS || !bots_path_state)
		return;
	bot = &bots.bots[bots.search_owner - 1];
	if (bot->unit_index != bots.search_unit || !unit_alive(bot->unit_index))
	{
		bots.search_owner = 0;
		bots.path_cooldown = TICKS_BETWEEN_PATHS;
		return;
	}
	profile_start = bot_profile_start();
	/* (in a tick of its own: it takes as long as opening so many surfaces) */
	if (path_state_clearing_due(bots_path_state))
	{
		bots_clear_places();
		bot_profile_end(2, profile_start);
		return;
	}
	complete = path_state_find_continue(bots_path_state, SEARCH_SURFACES_PER_TICK, &found);
	bot_profile_end(2, profile_start);
	if (!complete) return;
	bots.search_owner = 0;
	bots.path_cooldown = TICKS_BETWEEN_PATHS;
	/* (on a link by now: over it first) */
	if (bot->link_phase != _bot_link_none && bot->path_valid)
		return;
#if BOT_OBJECTIVES
	if (bots.search_driver && !bots.search_backward && bot_road(bot, FALSE))
	{
		bots_keep_road(bot);
		return;
	}
#endif
	profile_start = bot_profile_start();
	if (!bots.search_backward)
		first = bots_cut_way(&cut);
	built = path_state_build_path(bots_path_state, &bot->path);
	/* (its smoothing cuts back through the place the bot goes round, goes to
	and fro between the two ends of a wall, its steps used up, breaks off
	half way, or finds the end of a cut way right here: the way as the
	search found it) */
	if (built && !bots.search_backward)
	{
		struct path_step const *steps = bot->path.steps;
		real_point3d const *at = &bots.search_start;
		boolean leads_away = !cut;
		short k;

		for (k = 0; k < bot->path.step_count && !bot_passes_avoided(bot, at, &steps[k].point, 0.5f) &&
			!(k > 1 && distance_squared3d(&steps[k].point, &steps[k - 2].point) < 0.5f * 0.5f); k++)
		{
			at = &steps[k].point;
			leads_away |= horizontal_distance(&bots.search_start, at) > PATH_STEP_REACH;
		}
		if (k < bot->path.step_count || !leads_away || bots_way_breaks_off(&bot->path))
			bots_unsmoothed_way(&bot->path, first);
	}
	if (cut)
		bot->path.steps_finish_path = FALSE;
	bot_profile_end(3, profile_start);
	/* (a way across a gate's line is no way: a search that starts on a
	surface taken out under one -- the search takes its start as it is --
	could find one) */
	if (built && bot_gates.count)
	{
		real_point3d const *at = &bots.search_start;
		short k;

		for (k = 0; built && k < bot->path.step_count; k++)
		{
			if (bot_behind_gate(at, &bot->path.steps[k].point))
				built = FALSE;
			at = &bot->path.steps[k].point;
		}
	}
	if (built && bot->path.step_count > 0)
	{
		bot->path_valid = TRUE;
		bot->path.step_index = 0;
		bot->path_age = 0;
		bot->path_goal = bots.search_final;
		bot->path_floor = surface_floor(bots_path_state->input.start_surface_index);
		bot->link = bots.search_link;
		bot->link_phase = _bot_link_none;
#if BOT_OBJECTIVES
		/* (its time without a way does not count against this one; a driver
		drives on meanwhile) */
		if (!bots.search_driver)
		{
			real_point3d position;

			bot_start_afresh(bot, object_get_origin(bot->unit_index, &position));
		}
#endif
	}
	if (bots.search_backward)
	{
		/* (backward, from the point above: the bot walks first to the last
		bend of that way that is not its own place) */
		short k = (short)(bot->path.step_count - (bot->path.steps_finish_path ? 2 : 1));
		real_point3d position;

		bot->path_valid = FALSE;
		bot->approach_state = 3;
		object_get_origin(bot->unit_index, &position);
		if (built && k >= 0 && horizontal_distance(&bot->path.steps[k].point, &position) > 2.f)
		{
			bot->approach = bot->path.steps[k].point;
			bot->approach_surface = bot->path.steps[k].surface_index;
			bot->approach_state = 2;
			bot->role_best = 1e9f;
			bot->role_still = 0;
		}
	}
	else if (built && bots.search_point && !bots.search_link && bot->approach_state == 0 && bot->path.steps_finish_path &&
		bot->path.step_count > 0)
	{
		/* (a whole way to a point that ends short of it, under it -- its
		closest place, over a unit below it and within 6 units across: a
		search backward next; not for a point at its end's height, such as a
		flag room the path data leaves apart, whose way backward leads out) */
		real_point3d const *end = &bot->path.steps[bot->path.step_count - 1].point;

		if (horizontal_distance(end, &bots.search_goal) < 6.f && bots.search_goal.z - end->z > 1.f &&
			distance3d(&bots.search_goal, &bot->role_ground) < 0.5f)
			bot->approach_state = 1;
	}
}

/* the eight ways round a bot (1-8 in bot_free_way's answer) */
static real const bot_ways[8][2] = { { 1.f, 0.f }, { 0.7071f, 0.7071f }, { 0.f, 1.f }, { -0.7071f, 0.7071f },
	{ -1.f, 0.f }, { -0.7071f, -0.7071f }, { 0.f, -1.f }, { 0.7071f, -0.7071f } };

/* whether a ray from a point (raised by a height), along a horizontal way
for a length, is free of the level and of the objects that stop a body
(the bot's own vehicle left out when it sits in one; a walkable slope of
the level, rising ground, is no blockage) */
static boolean bot_way_free(
	struct bot *bot,
	real_point3d const *position,
	real height,
	real i,
	real j,
	real length)
{
	struct collision_result collision;
	real_point3d from = *position;
	real_vector3d ray;
	long vehicle = object_get(bot->unit_index)->object.parent_object_index;

	from.z += height;
	ray.i = length * i;
	ray.j = length * j;
	ray.k = 0.f;
	return !collision_test_vector(FLAG(_collision_test_front_facing_surfaces_bit) | FLAG(_collision_test_structure_bit) |
		FLAG(_collision_test_objects_bit) | FLAG(_collision_test_objects_scenery_bit) |
		FLAG(_collision_test_objects_machines_bit) | FLAG(_collision_test_objects_vehicles_bit),
		&from, &ray, vehicle != NONE ? vehicle : bot->unit_index, &collision) ||
		(collision.type == _collision_result_structure && collision.plane.n.k > 0.7f);
}

#if BOT_OBJECTIVES
/* whether the ground ends a length (a unit at most) along a horizontal way:
none from 1.1 above the point (a slope it can walk up) to 1.5 below it: the
rim of a raised floor */
static boolean bot_way_rim(
	real_point3d const *position,
	real i,
	real j,
	real length)
{
	struct collision_result collision;
	real_point3d from;
	real_vector3d ray;

	from.x = position->x + length * i;
	from.y = position->y + length * j;
	from.z = position->z + 1.1f;
	ray.i = ray.j = 0.f;
	ray.k = -2.6f;
	return !collision_test_vector(FLAG(_collision_test_front_facing_surfaces_bit) | FLAG(_collision_test_structure_bit) |
		FLAG(_collision_test_objects_bit) | FLAG(_collision_test_objects_scenery_bit) |
		FLAG(_collision_test_objects_machines_bit), &from, &ray, NONE, &collision);
}

#endif

/* whether the ground ends within a length along a vehicle's horizontal way:
at one of the places 2.5 units apart there is none from as far above it to as
far below as the place is off, 5 units at most (a slope that it drives) */
static boolean bot_drive_edge(
	real_point3d const *position,
	real i,
	real j,
	real length)
{
	real off;

	for (off = 2.5f; off <= length; off += 2.5f)
	{
		real height = MIN(off, 5.f);
		struct collision_result collision;
		real_point3d from;
		real_vector3d ray;

		from.x = position->x + off * i;
		from.y = position->y + off * j;
		from.z = position->z + height;
		ray.i = ray.j = 0.f;
		ray.k = -2.f * height;
		if (!collision_test_vector(FLAG(_collision_test_front_facing_surfaces_bit) | FLAG(_collision_test_structure_bit) |
			FLAG(_collision_test_objects_bit) | FLAG(_collision_test_objects_scenery_bit) |
			FLAG(_collision_test_objects_machines_bit), &from, &ray, NONE, &collision))
		{
			return TRUE;
		}
	}
	return FALSE;
}

/* a bot stopped or blocked on its way: of the eight ways round it (rays of
a length, at a height above its point), the free one nearest its goal's,
not straight on (it is stopped there); 1-8, or 0 when none is free */
static short bot_free_way(
	struct bot *bot,
	real_point3d const *position,
	real ti,
	real tj,
	real height,
	real length)
{
	real best = -2.f;
	short k, way = 0;

	for (k = 0; k < 8; k++)
	{
		real along = bot_ways[k][0] * ti + bot_ways[k][1] * tj;

		if (along > 0.9f || along <= best || !bot_way_free(bot, position, height, bot_ways[k][0], bot_ways[k][1], length))
			continue;
		/* (not over a rim; a vehicle, no height given: not over an edge) */
#if BOT_OBJECTIVES
		if (height > 0.f && bot_way_rim(position, bot_ways[k][0], bot_ways[k][1], 1.f))
			continue;
#endif
		if (height <= 0.f && bot_drive_edge(position, bot_ways[k][0], bot_ways[k][1], length))
			continue;
		best = along;
		way = (short)(k + 1);
	}
	return way;
}

/* ---------- links between floors

Halo's path data joins two surfaces only over an edge they share: a floor
that a jump, a drop, a teleporter or a ladder leads to is apart from the
rest there, and no search ends on it (Wizard's middle platform, its bases;
Prisoner's top). The converter finds each map's floors and the links between
them, tests each jump with the game's own numbers and works out the
shortest ways over them (tools/n64/ways.py). A way to a goal on another
floor leads to the first link on it, the link itself is the way's last
part, and from its end the bot plans anew. The floor of each surface goes
into the 6 bits of its pathfinding byte that Halo leaves 0: no memory; a map
without a file, or with none that matter, has none of it, nor has Slayer on
a map with nearly all its ground on one floor, but for the links walked
crouched (below). The other way round, a place that the path data joins to
the rest and a standing body hardly ever leaves (the corners beside the
ramps of Infinity's bases) is made a floor of its own, with a link out of it
that is walked crouched: Slayer loads those links on every map, alone where
it needs no others */

#define BOT_FLOOR_MASK 0x3F
#define BOT_SURFACE_WALKABLE 0x40

char const *n64_loaded_map_name(void);

/* whether a place in the file is one in a level (also none that is no number) */
static boolean bot_link_point_sound(
	real_point3d const *point)
{
	return fabsf(point->x) < 1e5f && fabsf(point->y) < 1e5f && fabsf(point->z) < 1e5f;
}

static void bots_load_links(
	void)
{
	struct structure_bsp *structure = global_structure_bsp_get();
	struct
	{
		char magic[4];
		unsigned long surfaces;
		byte floors, count;
		word slayer; /* (of use in Slayer too) */
	} header;
	byte part[256], *pathfinding;
	char line[96];
	long file, size, first = 0, at = 0, n, k;
	boolean sound, all;

	bots_free_links();
	if (!bots_path_data())
		return;
	snprintf(line, sizeof(line), "rom:/maps/%s.ways", n64_loaded_map_name());
	if ((file = n64_file_open(line)) < 0)
		return;
	if (n64_file_read(file, &header, sizeof(header)) == (long)sizeof(header) && !memcmp(header.magic, "WAYS", 4) &&
		header.surfaces == (unsigned long)structure->pathfinding_surfaces.count && header.floors <= BOT_FLOOR_MASK)
	{
		all = BOT_OBJECTIVES || header.slayer;
		size = header.count * (sizeof(struct bot_link) + header.floors);
		if (!all)
		{
			/* (Slayer, nearly all the ground one floor: only the links walked
			crouched, the file's last ones, and no costs) */
			struct bot_link last;

			for (first = header.count; first > 0; first--)
			{
				n64_file_seek(file, sizeof(header) + (first - 1) * sizeof(last));
				if (n64_file_read(file, &last, sizeof(last)) != (long)sizeof(last) || last.kind != _bot_link_crouch)
					break;
			}
			n64_file_seek(file, sizeof(header) + first * sizeof(last));
			header.count = (byte)(header.count - first);
			size = header.count * sizeof(last);
		}
		bot_links.links = size ? (struct bot_link *)malloc(size) : NULL;
		sound = bot_links.links && n64_file_read(file, bot_links.links, size) == size;
		/* (no link to a surface or a floor the map does not have) */
		for (k = 0; sound && k < header.count; k++)
		{
			struct bot_link *link = &bot_links.links[k];

			sound = link->surface < header.surfaces && link->kind <= _bot_link_crouch &&
				bot_link_point_sound(&link->from) && bot_link_point_sound(&link->to) &&
				link->from_floor && link->from_floor <= header.floors && link->to_floor && link->to_floor <= header.floors;
			if (!all)
				link->to_floor = 1;
		}
		if (sound && !all)
			n64_file_seek(file, sizeof(header) + (first + header.count) * (sizeof(struct bot_link) + header.floors));
		if (sound)
		{
			pathfinding = (byte *)structure->pathfinding_surfaces.address;
			for (; at < (long)header.surfaces; at += n)
			{
				if ((n = n64_file_read(file, part, MIN((long)sizeof(part), (long)header.surfaces - at))) <= 0)
					break;
				for (k = 0; k < n; k++)
				{
					byte floor = part[k] & BOT_FLOOR_MASK;

					/* (all but the crouched links' own floors, the last
					ones: one floor) */
					if (!all && floor && floor < bot_links.links[0].from_floor)
						floor = 1;
					/* (a surface a gate took out of the data stays out) */
					if (pathfinding[at + k] & BOT_SURFACE_WALKABLE)
						pathfinding[at + k] = (byte)((pathfinding[at + k] & ~BOT_FLOOR_MASK) | floor);
				}
			}
		}
		if (at == (long)header.surfaces && at > 0)
		{
			bot_links.count = header.count;
			/* (no costs: no way is planned over a link, bot_choose_link) */
			bot_links.floors = all ? header.floors : 0;
			bot_links.costs = (byte const *)&bot_links.links[header.count];
		}
		else if (bot_links.links)
		{
			free(bot_links.links);
			bot_links.links = NULL;
		}
	}
	n64_file_close(file);
	snprintf(line, sizeof(line), "n64: the bots' links between floors: %d, %d floors", (int)bot_links.count,
		(int)bot_links.floors);
	n64_log(line);
}

/* the floor a surface is of (0: of none that a link joins) */
static short surface_floor(
	long surface_index)
{
	if (!bot_links.count || surface_index < 0)
		return 0;
	return ((byte const *)global_structure_bsp_get()->pathfinding_surfaces.address)[surface_index] & BOT_FLOOR_MASK;
}

/* whether a surface is of another floor than the bot's, both known */
static boolean bot_other_floor(
	struct bot const *bot,
	long surface_index)
{
	short to = surface_floor(surface_index), from;
	real_point3d point;

	if (!to)
		return FALSE;
	from = surface_floor(biped_find_pathfinding_surface_index(bot->unit_index, &point));
	return from && from != to;
}

/* the last link of the shortest way to a floor on from a link's end: the
one that ends on that floor (the link itself, where it does), or another
link, given, as soon as the way leads over it */
static short bot_way_last(
	short link_index,
	short other_index,
	short to)
{
	struct bot_link const *links = bot_links.links;
	short hops, k, next;

	/* (each link on it ends nearer: a limit only for a file that is wrong) */
	for (hops = 0; hops < 16 && link_index != other_index && links[link_index].to_floor != to; hops++)
	{
		real least = 1e9f;

		next = -1;
		for (k = 0; k < bot_links.count; k++)
		{
			byte on = bot_links.costs[k * bot_links.floors + to - 1];
			real cost;

			if (links[k].from_floor != links[link_index].to_floor || on == 255)
				continue;
			cost = distance3d(&links[link_index].to, &links[k].from) + links[k].cost + on;
			if (cost < least)
			{
				least = cost;
				next = k;
			}
		}
		if (next < 0)
			break;
		link_index = next;
	}
	return link_index;
}

/* the first link (its number + 1) of the shortest way from a place to one
on another floor; 0: the same floor, or no way known */
static short bot_choose_link(
	struct bot const *bot,
	real_point3d const *start,
	long start_surface,
	real_point3d const *goal,
	long goal_surface)
{
	short from = surface_floor(start_surface), to = surface_floor(goal_surface), best = 0, k;
	short avoid = game_time_get() < bot->link_avoid_until ? bot->link_avoid - 1 : -1;
	real least = 1e9f;

	if (!from || !to || from == to || to > bot_links.floors)
		return 0;
	for (k = 0; k < bot_links.count; k++)
	{
		struct bot_link const *link = &bot_links.links[k];
		byte on = bot_links.costs[k * bot_links.floors + to - 1];
		short last;
		real cost;

		if (link->from_floor != from || on == 255)
			continue;
		cost = distance3d(start, &link->from) + link->cost + on;
		/* (dearer already, even as the one it goes for: no need to look on) */
		if (cost >= least + 20.f)
			continue;
		/* (and from where the way comes onto the goal's floor to the goal,
		for a way over more links too: without that part the way back over
		the link it just came by looks the shorter one, for ever) */
		last = bot_way_last(k, avoid, to);
		cost += distance3d(&bot_links.links[last].to, goal);
		/* (one that failed: a way without it, else -- a jump missed --
		again; a teleporter still blocked: not until then) */
		if (avoid >= 0 && last == avoid)
		{
			if (bot_links.links[avoid].kind == _bot_link_teleporter)
				continue;
			cost += 60.f;
		}
		/* (the one it goes for already: its way there may lead away from it
		at first) */
		else if (k + 1 == bot->link_chosen)
			cost -= 20.f;
		if (cost < least)
		{
			least = cost;
			best = (short)(k + 1);
		}
	}
	return best;
}

/* the link out of a place that a body leaves only crouched, if the bot
stands in one (its number + 1; the converter puts these last) */
static short bot_crouch_out(
	struct bot const *bot)
{
	real_point3d point;
	short floor, k = bot_links.count;

	if (!k || bot_links.links[k - 1].kind != _bot_link_crouch)
		return 0;
	floor = surface_floor(biped_find_pathfinding_surface_index(bot->unit_index, &point));
	for (; k > 0 && bot_links.links[k - 1].kind == _bot_link_crouch; k--)
	{
		if (bot_links.links[k - 1].from_floor == floor)
			return k;
	}
	return 0;
}

/* the way a link goes (horizontal, unit length) */
static void bot_link_way(
	struct bot_link const *link,
	real *i,
	real *j)
{
	real length;

	if (link->kind == _bot_link_ladder)
	{
		real angle = link->angle * (6.2831853f / 256.f);

		*i = cosf(angle);
		*j = sinf(angle);
		return;
	}
	*i = link->to.x - link->from.x;
	*j = link->to.y - link->from.y;
	length = square_root(*i * *i + *j * *j);
	if (length > 0.01f)
	{
		*i /= length;
		*j /= length;
	}
}

/* the place to line up for a link: its path's end */
static void bot_link_place(
	struct bot_link const *link,
	real_point3d *place)
{
	real i, j;

	bot_link_way(link, &i, &j);
	*place = link->from;
	place->x -= 0.01f * link->back * i;
	place->y -= 0.01f * link->back * j;
}


/* the way over the link its path ended at (horizontal, unit length): it
lines up behind its place, runs over it -- a jump is pressed right there,
bot_link_tick -- and on to its end; FALSE: over it, or it failed (another
way for a while) or it is too far from it */
static boolean bot_take_link(
	struct bot *bot,
	real_point3d const *position,
	real_vector2d *direction)
{
	struct bot_link const *link = &bot_links.links[bot->link - 1];
	struct biped_datum const *biped = biped_get(bot->unit_index);
	real x = position->x - link->from.x, y = position->y - link->from.y, i, j, along, side, length;
	long now = game_time_get(), limit = LINK_TICKS;
	real_point3d point, at = link->to;
	boolean jump = FALSE;
	short floor;

	if (link->kind == _bot_link_ladder)
		limit += (long)(fabsf(link->to.z - link->from.z) * 30.f);
	else if (link->kind == _bot_link_crouch)
		limit = LINK_CROUCH_TICKS;
	bot_link_way(link, &i, &j);
	along = x * i + y * j;
	side = y * i - x * j;
	if (bot->link_phase == _bot_link_none)
	{
		if (x * x + y * y > 1.7f * 1.7f || fabsf(position->z - link->from.z) > 1.f)
			return FALSE;
		bot->link_phase = _bot_link_line_up;
		bot->link_start = now;
		bot->link_tries = 0;
	}
	else if (now - bot->link_last > 2 * MAXIMUM_THINK_STEP)
	{
		/* (a fight since: from the start) */
		bot->link_phase = _bot_link_line_up;
		bot->link_start = now;
		if (x * x + y * y > 1.7f * 1.7f)
			return FALSE;
	}
	bot->link_last = now;
	/* (on its floor: over. A crouched walk: only near the link's end, where
	it can stand, or at once for a bot that got out before it set off) */
	floor = surface_floor(biped_find_pathfinding_surface_index(bot->unit_index, &point));
	if (floor == link->to_floor && position->z > link->to.z - 0.3f && position->z < link->to.z + 1.f &&
		(link->kind != _bot_link_crouch || bot->link_phase == _bot_link_line_up ||
		horizontal_distance(position, &link->to) < 0.15f))
	{
		return FALSE;
	}
	if (link->kind == _bot_link_teleporter)
	{
		/* (one it stands in -- it came out of it -- takes it only once it has
		stepped off it: off it, and in again, once. Then it waits in it: a
		body that blocks its other end dies after 3 s of that, players.c) */
		real from = square_root(x * x + y * y);
		short way;

		at = link->from;
		if (bot->link_tries)
			limit = 4 * TICKS_PER_SECOND;
		if (bot->link_phase == _bot_link_line_up && (now == bot->link_start ? from > 0.45f : from > 1.1f))
		{
			bot->link_phase = _bot_link_go;
			bot->link_start = now;
		}
		else if (bot->link_phase == _bot_link_go && from < 0.45f && !bot->link_tries &&
			now - bot->link_start > TICKS_PER_SECOND)
		{
			bot->link_phase = _bot_link_line_up;
			bot->link_start = now - 1;
			bot->link_tries = 1;
		}
		/* (0.9: the way straight off it counts too) */
		if (bot->link_phase == _bot_link_line_up && (way = bot_free_way(bot, position, from > 0.05f ? 0.9f * x / from : 0.9f,
			from > 0.05f ? 0.9f * y / from : 0.f, 0.5f, 1.2f)) != 0)
		{
			at.x = position->x + bot_ways[way - 1][0];
			at.y = position->y + bot_ways[way - 1][1];
		}
	}
	else if (bot->link_phase == _bot_link_line_up)
	{
		/* (a grenade thrown a moment ago leaves its hand first: it goes where
		the bot faces by then) */
		boolean ready = fabsf(side) < 0.25f && along < (link->kind == _bot_link_drop ? 0.1f : 0.25f - 0.01f * link->back) &&
			bot->grenade_timer <= 5 * TICKS_PER_SECOND;

		if (ready || now - bot->link_start > LINK_LINE_UP_TICKS)
		{
			bot->link_phase = _bot_link_go;
			bot->link_start = now;
		}
		else
		{
			bot_link_place(link, &at);
		}
	}
	if (link->kind == _bot_link_ladder && bot->link_phase == _bot_link_go)
	{
		/* (against its wall, looking up: up it to over its end's height;
		an end that is not over its top but beside it or across its shaft: a
		jump off it) */
		boolean beside = (link->to.x - link->from.x) * i + (link->to.y - link->from.y) * j < 0.6f;

		if (position->z > link->to.z + (beside ? 0.2f : -0.1f))
		{
			bot->link_phase = _bot_link_over;
			jump = beside;
		}
		else
		{
			/* (back to its middle, from a little beside it) */
			at.x = link->from.x + (along + 0.6f) * i;
			at.y = link->from.y + (along + 0.6f) * j;
		}
	}
	/* (too long, or down again short of its end) */
	if ((now - bot->link_start > limit && (bot->link_phase != _bot_link_line_up || link->kind == _bot_link_teleporter)) ||
		(link->kind == _bot_link_jump && bot->link_phase == _bot_link_over && now - bot->link_start > 8 &&
		!TEST_FLAG(biped->biped.flags, _biped_airborne_bit) && floor))
	{
		bot->link_avoid = bot->link;
		bot->link_avoid_until = now + LINK_AVOID_TICKS;
		return FALSE;
	}
	bot->unstick_timer = 0;
	bot->jump_timer = jump;
	x = at.x - position->x;
	y = at.y - position->y;
	length = square_root(x * x + y * y);
	if (length > 0.01f)
	{
		direction->i = x / length;
		direction->j = y / length;
	}
	else
	{
		direction->i = i;
		direction->j = j;
	}
	return TRUE;
}

/* each tick, whatever the bot's thinking rate: the jump of a link, as it
runs over its place, and the crouch under a low one -- a thought's held
action has no crouch, so it is set here each tick, and it ends with the way,
the link's time, the bot's life or its walk */
static void bot_link_tick(
	struct bot *bot,
	struct player_action *action,
	long now)
{
	struct bot_link const *link;
	real_point3d position;
	real i, j, along;

	if (!bot->link || bot->link_phase != _bot_link_go || !bot->path_valid || now - bot->link_last > MAXIMUM_THINK_STEP)
		return;
	link = &bot_links.links[bot->link - 1];
	if (link->kind == _bot_link_crouch && now - bot->link_start <= LINK_CROUCH_TICKS &&
		unit_get(bot->unit_index)->object.parent_object_index == NONE)
	{
		action->control_flags |= FLAG(_unit_control_crouch_modifier_bit);
	}
	if (link->kind != _bot_link_jump)
		return;
	object_get_origin(bot->unit_index, &position);
	bot_link_way(link, &i, &j);
	along = (position.x - link->from.x) * i + (position.y - link->from.y) * j;
	/* (half a tick's way before it; something keeps it just off it: there) */
	if (along > -0.04f || (along > -0.4f && now - bot->link_start > 20))
	{
		action->control_flags |= FLAG(_unit_control_jump_bit);
		bot->link_phase = _bot_link_over;
		bot->link_start = now;
	}
}

#if BOT_OBJECTIVES
/* a driver's road (bot_drive_road) */
enum
{
	_bot_drive_way_new = 0, /* none yet, or another wanted */
	_bot_drive_way_search, /* its next piece searched, driving on meanwhile */
	_bot_drive_way_on, /* driven */
	_bot_drive_way_over /* driven, or none: straight at its goal */
};
#endif

#if BOT_OBJECTIVES
/* whether the search a bot asks for is for a driver's way */
static boolean bot_drive_way_asks(
	struct bot const *bot)
{
	return bot->drive_way == _bot_drive_way_search;
}

/* whether a bot may begin a search: one is free, and it is its turn. While
both ask, drivers and walkers take turns: a driver stands still without its
way's next piece, but must not keep the walkers from theirs. One that asked
in vain in the last 8 ticks, the longest between two thoughts, still waits */
static boolean bot_search_turn(
	struct bot const *bot,
	boolean free)
{
	short driver = bot_drive_way_asks(bot) ? 1 : 0;
	long now = game_time_get();

	if (free && (bots.search_driver ? 1 : 0) == driver && bots.search_wanted[1 - driver] &&
		(unsigned long)(now - bots.search_wanted[1 - driver]) <= 8)
		free = FALSE;
	if (!free && bots.search_owner != (short)(bot - bots.bots) + 1)
		bots.search_wanted[driver] = now;
	return free;
}

/* the tick's search is this bot's */
static void bot_search_taken(
	struct bot const *bot)
{
	bots.search_driver = bot_drive_way_asks(bot);
	bots.search_wanted[bots.search_driver ? 1 : 0] = 0;
}
#endif

/* a path to the target, if this tick still has one to find: Halo's own
over the collision BSP's surfaces; partial paths are kept */
static void plan_path(
	struct bot *bot,
	long target_unit,
	real_point3d const *goal_point,
	long goal_point_surface)
{
	struct path_input input;
	real radius = 0.3f;
	real_point3d start, goal, final;
	long start_surface, goal_surface;
	short link;
	boolean search = !bots.paths_this_tick && bots.path_cooldown <= 0 && !bots.search_owner;
	boolean direct = bot->direct_wait <= 0 && bots.direct_tests_this_tick < DIRECT_TESTS_PER_TICK;
	boolean backward = FALSE;

	/* (on a link: once it is over) */
	if (bot->link_phase != _bot_link_none && bot->path_valid)
		return;
	/* (in a place it leaves only crouched: out of it first, wherever it
	goes; the link is right here, no search. After one that failed -- a body
	in the way -- as to any link; at once again where these links are all
	there is: any other way leads against the gap) */
	if ((link = bot_crouch_out(bot)) != 0 &&
		!(bot_links.floors && link == bot->link_avoid && game_time_get() < bot->link_avoid_until))
	{
		bot->path.step_count = bot->path.step_index = 0;
		bot->path_valid = TRUE;
		bot->path_age = 0;
		bot->path_floor = bot_links.links[link - 1].from_floor;
		bot->link = bot->link_chosen = link;
		bot->link_phase = _bot_link_line_up;
		bot->link_start = bot->link_last = game_time_get();
		bot->link_tries = 0;
		return;
	}
#if BOT_OBJECTIVES
	search = bot_search_turn(bot, search);
#endif
	/* (its own search still going on: it waits for that) */
	if (!bots_path_state || (!search && !direct) || bots.search_owner == (short)(bot - bots.bots) + 1)
		return;
#if BOT_OBJECTIVES
	if (bot_drive_way_asks(bot))
	{
		/* (from the ground under its vehicle, or its piece's end: a seated
		body finds none) */
		start_surface = bot_ground(&bot->drive_end, &start);
		radius = DRIVE_WAY_RADIUS;
	}
	else
#endif
		start_surface = biped_find_pathfinding_surface_index(bot->unit_index, &start);
	/* (a unit's own point on its surface, or a point and its surface: an
	objective's) */
	if (target_unit != NONE)
		goal_surface = biped_find_pathfinding_surface_index(target_unit, &goal);
	else
	{
		goal = *goal_point;
		goal_surface = goal_point_surface;
	}
	/* (a goal on another floor: to the first link on the way there) */
	final = goal;
	if ((link = bot_choose_link(bot, &start, start_surface, &goal, goal_surface)) != 0)
	{
		bot_link_place(&bot_links.links[link - 1], &goal);
		goal_surface = bot_links.links[link - 1].surface;
		bot->approach_state = 0;
	}
	bot->link_chosen = link;
	/* (a point above it its search did not reach: a search backward, from
	the point to the bot -- its last bend is on the way up) */
	if (target_unit == NONE && bot->approach_state == 1 && search)
	{
		real_point3d point = start;
		long surface = start_surface;

		start = goal;
		start_surface = goal_surface;
		goal = point;
		goal_surface = surface;
		backward = TRUE;
		direct = FALSE;
	}
	if (start_surface == NONE || goal_surface == NONE)
	{
#if BOT_OBJECTIVES
		/* (a driver's way: none from there, however long it waits, and the
		tick's search stays free) */
		if (bot_drive_way_asks(bot))
		{
			bot->drive_way_wait = 0;
			bots.search_wanted[1] = 0;
			return;
		}
#endif
		if (search)
		{
			bots.paths_this_tick++;
			bots.path_cooldown = TICKS_BETWEEN_PATHS;
			bot->path_age = 0;
			bot->path_valid = FALSE;
#if BOT_OBJECTIVES
			bot_search_taken(bot);
#endif
		}
		return;
	}
	/* Diagnostic A/B gate: keep search fallback, never return a cached
	geometry result. No limit is active unless the private flag is set. */
	(void)bot_profile_start();
	if (direct && bot_direct_limit > 0)
	{
		real dx = goal.x - start.x, dy = goal.y - start.y;
		if (dx * dx + dy * dy > (real)bot_direct_limit * bot_direct_limit)
			direct = FALSE;
	}
	/* (none across a gate: a bot on a surface taken out under one -- the
	search's start is not tested -- would find one) */
	if (direct && bot_gates.count && bot_behind_gate(&start, &goal))
		direct = FALSE;
	/* (nor past the place it goes round) */
	if (direct && bot_passes_avoided(bot, &start, &goal, 0.7f))
		direct = FALSE;
	/* a straight walk there first: one test and no search where it's clear
	(most of the open maps; the search's smoothing would make the same one
	step of it), not counted against the searches */
	if (direct)
	{
		bots.direct_tests_this_tick++;
		if (bot_direct_path(&start, start_surface, &goal, goal_surface, &bot->path)
#if BOT_OBJECTIVES
			/* (a driver's: as wide as its vehicle) */
			&& (!bot_drive_way_asks(bot) || bot_road_wide(&start, start_surface, &goal, goal_surface,
			bot_drive_room(object_get(bot->unit_index)->object.parent_object_index), TRUE))
#endif
			)
		{
			bot->path_valid = TRUE;
			bot->path_age = 0;
			bot->path_goal = final;
			bot->path_floor = surface_floor(start_surface);
			bot->link = link;
			bot->link_phase = _bot_link_none;
			return;
		}
		bot->direct_wait = DIRECT_PATH_RETRY_TICKS;
	}
	if (!search)
		return;
	bots.paths_this_tick++;
	bots.path_cooldown = TICKS_BETWEEN_PATHS;
	bot->path_age = 0;
	bot->path_valid = FALSE;
#if BOT_OBJECTIVES
	bot_search_taken(bot);
#endif
	path_input_new(&input, radius, FALSE, bot->unit_index);
	path_input_set_start(&input, &start, start_surface);
	/* (Halo's own bound for its AI's searches: a way much longer than the
	straight line is not worth the search -- the closest point instead; to
	a point, an objective, a longer way round is: up a ramp, round a ledge;
	between a place and one above or below it, a unit's too, the way may
	start far off: round a hill, by the ramp to a base's other floor) */
	path_input_set_search_bounds(&input, fabsf(goal.z - start.z) > 1.f ? 4.f * distance3d(&start, &goal) + 80.f :
		target_unit != NONE ? 2.5f * distance3d(&start, &goal) + 15.f : 4.f * distance3d(&start, &goal) + 30.f);
	/* (where it got stuck lately -- an opening too low for it, a vehicle
	left in a door: not in the path data -- is dear, as the place of a
	grenade is for Halo's AI: another way if there is one) */
	if (bot->avoid_ticks > 0)
	{
		/* (a door on a driver's road: dearer than a long way round) */
#if BOT_OBJECTIVES
		boolean door = bot_drive_way_asks(bot);
#else
		boolean door = FALSE;
#endif

		path_input_set_attractor(&input, &bot->avoid, door ? 1.5f : 1.f, NONE, door ? 60.f : 20.f);
		input.attractor_nearest = TRUE;
	}
	/* (Halo's own search ends once its ways cost 50 units more than the one
	to the closest place so far: with that place right under or over its
	goal, or before the place to go round, long before it is round) */
	input.whole_search = bot->avoid_ticks > 0 || fabsf(goal.z - start.z) > 1.f;
	path_state_new(&input, bots_path_state, NULL);
	/* (a list of places too short for the way there -- round a canyon's wall
	on a large map -- goes on past its end: bots_clear_places) */
	/* (a bit for each surface of the level that was loaded when the state
	was made: a multiplayer map keeps its one level) */
	bots_path_state->closed_surfaces = (byte *)(bots_path_state + 1);
#if BOT_OBJECTIVES
	if (bot_drive_way_asks(bot))
	{
		bots_path_state->entry_cost = bot_drive_cost;
		bots.drive_room = bot_drive_room(object_get(bot->unit_index)->object.parent_object_index);
	}
#endif
	/* (any way that leads nearer is kept, however far off it ends: over a
	large map the search is over long before the goal) */
	path_state_destination(bots_path_state, &goal, goal_surface, 1000.f);
	/* (in parts, bots_search_step; the next search waits for its end) */
	if (!path_state_find_begin(bots_path_state))
		return;
	bots.search_owner = (short)(bot - bots.bots) + 1;
	bots.search_unit = bot->unit_index;
	bots.search_start = start;
	bots.search_goal = goal;
	bots.search_final = backward ? goal : final;
	bots.search_link = link;
	bots.search_point = target_unit == NONE;
	bots.search_backward = backward;
	bots_search_step();
}

/* the way along the path from here (horizontal, unit length); FALSE when
the path is used up */
static boolean follow_path(
	struct bot *bot,
	real_point3d const *position,
	real_vector2d *direction)
{
	struct path_result *path = &bot->path;
	short floor;
	real_point3d point_on;

	/* (fallen off its way's floor, or through a teleporter: a new way) */
	if (bot->path_valid && bot->path_floor && bot->link_phase < _bot_link_go &&
		(floor = surface_floor(biped_find_pathfinding_surface_index(bot->unit_index, &point_on))) != 0 &&
		floor != bot->path_floor)
	{
		bot->path_valid = FALSE;
	}
	while (bot->path_valid && path->step_index < path->step_count)
	{
		real_point3d const *point = &path->steps[path->step_index].point;
		real dx = point->x - position->x, dy = point->y - position->y;
		real length = square_root(dx * dx + dy * dy);

		if (length > PATH_STEP_REACH)
		{
			direction->i = dx / length;
			direction->j = dy / length;
			return TRUE;
		}
		path->step_index++;
	}
	/* (at the link it leads to: over it) */
	if (bot->path_valid && bot->link && bot_take_link(bot, position, direction))
		return TRUE;
	bot->path_valid = FALSE;
	bot->link = 0;
	bot->link_phase = _bot_link_none;
	return FALSE;
}

/* ---------- objectives

In Capture the Flag, King of the Hill, Oddball and Race (and their team
forms) each bot has a role, shared out by its team (n64_bots_actions, once a
second and at once when a flag or the ball changes hands): a goal (a point,
or a unit to go with) and how far a fight may hold it from that goal. Its
fight is the same as in Slayer; the role chooses where it walks when no
enemy holds it, and which enemy comes first. A bot knows what a player
knows: what the HUD marks (the enemy flag, the hill, the ball, its next
checkpoint), its own base, what it sees itself, and what its motion sensor
would show (motion_sensor.c's rule). With a flag or the ball in hand it
never pulls a trigger or throws -- Halo drops what it carries then
(players.c) -- and it melees only; no bot holds a trigger near an
objective it is to pick up (players.c picks up no flag or ball then). In
the other game types, and on a map without the game type's objectives,
the bots have no role and play as before */

enum
{
	_bot_role_none = 0,
	_bot_role_attack, /* CTF: to the enemy flag */
	_bot_role_carry, /* CTF: the enemy flag home; Oddball: the ball, kept away */
	_bot_role_return, /* CTF: to its own flag, dropped where it was seen */
	_bot_role_chase, /* CTF: after its own flag's carrier */
	_bot_role_escort, /* CTF, Team Oddball: with a teammate who carries */
	_bot_role_defend, /* CTF: at its own base */
	_bot_role_hill, /* King: to the hill and on it */
	_bot_role_ball, /* Oddball: to the ball lying free */
	_bot_role_hunt, /* Oddball: after the ball's holder */
	_bot_role_race, /* Race: to its next checkpoint */
	_bot_role_roam /* SCREEN CHEAT: where it noticed an enemy last, else a spawn point */
};

/* what a team's bots can know of their own flag (CTF): at home (seen, or
announced: a return, a capture), taken (announced as it leaves home), or
lying where one of them knows -- a drop is not announced; a dropped flag
taken again is not either */
enum
{
	_bot_flag_home = 0,
	_bot_flag_taken,
	_bot_flag_lying
};

/* what its role makes of a thought: walk to the goal, stay where it is (a
fight in range strafes there), hold a place by walking about in it
(bot_hold), or fight as in Slayer */
enum
{
	_bot_goal_fight = 0,
	_bot_goal_move,
	_bot_goal_stay,
	_bot_goal_hold
};

#if BOT_OBJECTIVES
/* the bot's unit as its player has it now (a dead bot's: NONE) */
static long bot_player_unit(
	struct bot const *bot)
{
	struct player_datum *player = (struct player_datum *)datum_try_and_get(player_data, bot->player_index);

	return player && unit_alive(player->unit_index) ? player->unit_index : NONE;
}

static short bot_team(
	struct bot const *bot)
{
	return player_get(bot->player_index)->team_index;
}

/* the point under a goal on the level and its pathfinding surface: a ray
down from just above it (once for each new goal point) */
static void bot_goal_ground(
	struct bot *bot,
	real_point3d const *point)
{
	struct collision_result collision;
	real_point3d from = *point;
	real_vector3d down = { 0.f, 0.f, -3.f };
	short k, corners = 0, nearest = 0;
	real_point3d own;
	real room = 2.f;

	/* (the same point as asked for last, within half a unit) */
	if (bot->role_surface != NONE && fabsf(bot->role_point.x - point->x) < 0.5f &&
		fabsf(bot->role_point.y - point->y) < 0.5f && fabsf(bot->role_point.z - point->z) < 0.5f)
	{
		return;
	}
	bot->role_point = *point;
	from.z += 0.5f;
	bot->role_ground = *point;
	bot->role_surface = NONE;
	bot->role_best = 1e9f;
	bot->role_still = 0;
	bot->fresh_starts = 0;
	bot->role_from = *point;
	bot->side_timer = bot->side_ticks = 0;
	bot->approach_state = 0;
	/* (its own path search going on, a search backward or one for a point
	over 2 units from this one: dropped. A driver's goal may move farther, as
	its road does: one after a carrier would never have an end) */
	if (bot_drive_way_asks(bot))
		room = DRIVE_GOAL_ROOM(object_get_origin(bot->unit_index, &own), point);
	if (bots.search_owner == (short)(bot - bots.bots) + 1 &&
		(bots.search_backward || horizontal_distance(point, &bots.search_goal) > room))
	{
		bots.search_owner = 0;
		bots.path_cooldown = TICKS_BETWEEN_PATHS;
	}
	bot->role_surface = -2; /* (none under it: walked to straight) */
	/* (a point inside something solid, such as the post in the middle of
	Wizard's hill: the ground beside it; a hill with none in its middle, such
	as Boarding Action's over the drop between the ships, or with a floor
	under the hill there, such as Blood Gulch's on a base's roof with its
	hole: inside its corner nearest the bot) */
	if (bot->role == _bot_role_hill)
	{
		real_point3d at;

		corners = (short)king_globals.hill_point_count;
		object_get_origin(bot->unit_index, &at);
		for (k = 1; k < corners; k++)
		{
			if (horizontal_distance(&at, &king_globals.hill_points[k]) < horizontal_distance(&at, &king_globals.hill_points[nearest]))
				nearest = k;
		}
	}
	for (k = 0; k <= 8 + corners; k++)
	{
		boolean counts;

		if (k > 8)
		{
			real_point3d const *corner = &king_globals.hill_points[(nearest + k - 9) % corners];
			real length = horizontal_distance(corner, point);

			if (length < 0.75f)
				continue;
			from.x = corner->x + (point->x - corner->x) * 0.75f / length;
			from.y = corner->y + (point->y - corner->y) * 0.75f / length;
		}
		else
		{
			from.x = point->x + (k ? 0.75f * bot_ways[k - 1][0] : 0.f);
			from.y = point->y + (k ? 0.75f * bot_ways[k - 1][1] : 0.f);
		}
		if (collision_test_vector(FLAG(_collision_test_front_facing_surfaces_bit) |
			FLAG(_collision_test_structure_bit), &from, &down, NONE, &collision) &&
			collision.type == _collision_result_structure)
		{
			/* (no ground in the hill at all: the first found, below it) */
			counts = !corners ||
				(collision.point.z + 0.35f > king_globals.hill_bottom && collision.point.z + 0.35f < king_globals.hill_top);
			if (counts || bot->role_surface == -2)
			{
				bot->role_ground = collision.point;
				bot->role_surface = collision.surface_index;
			}
			if (counts)
				break;
		}
	}
}

/* the unit carrying an objective (a flag, the ball), or NONE */
static long objective_carrier(
	long weapon_index)
{
	struct object_datum *object = weapon_index != NONE ? object_try_and_get(weapon_index) : NULL;
	long parent = object ? object->object.parent_object_index : NONE;

	if (parent == NONE || !TEST_FLAG(_object_mask_unit, object_get(parent)->object.type))
		return NONE;
	return parent;
}

/* whether a bot holds a flag or the ball in its hands */
static boolean bot_holds_objective(
	long weapon_index)
{
	return weapon_index != NONE && weapon_is_flag(weapon_index);
}

/* whether the bot's motion sensor would show a unit: within its range and
moving, or firing or throwing (motion_sensor.c, should_draw_object; the
variant can turn the sensor off) */
static boolean bot_senses(
	struct bot const *bot,
	long unit_index,
	real_point3d const *position)
{
	struct unit_datum *unit;
	real_vector3d velocity;
	real range = hud_globals ? hud_globals->defaults.motion_sensor_range : 0.f;
	real_point3d at;

	if (range <= 0.f || !unit_alive(unit_index) || !game_engine_hud_draw_motion_sensor(bot->player_index) ||
		!game_engine_draw_object_in_motion_sensor(unit_index))
	{
		return FALSE;
	}
	object_get_origin(unit_index, &at);
	if (fabsf(at.x - position->x) >= range || fabsf(at.y - position->y) >= range ||
		horizontal_distance(&at, position) >= range)
	{
		return FALSE;
	}
	unit = unit_get(unit_index);
	if (TEST_FLAG(unit->unit.control_flags, _unit_control_weapon_primary_trigger_bit) ||
		(unit->unit.grenade_throw_state != _unit_grenade_throw_idle &&
		unit->unit.grenade_throw_state != _unit_grenade_throw_ending))
	{
		return TRUE;
	}
	object_get_velocities(unit_index, &velocity, NULL);
	return magnitude_squared3d(&velocity) >= hud_globals->defaults.motion_sensor_velocity_sensitivity;
}

/* how long a sight of its own flag or its carrier counts (as in sight now):
more than the longest gap between two looks, 16 ticks (a look each 10
ticks or more, a thought each 8 ticks at most) */
#define OWN_FLAG_SIGHT_TICKS 24

/* CTF: what the bot knows of its own flag, looked at a few times a second
while it is away, and at once when its carrier changed: its carrier where
the bot sees it or its sensor shows it; the flag lying where the bot sees
it */
static void bot_watch_own_flag(
	struct bot *bot,
	real_point3d const *position,
	real_point3d const *eye,
	short step)
{
	short team = bot_team(bot);
	long flag = objectives.flag[team], carrier = objectives.carrier[team];
	/* (as its target's sight test: a seated bot's ray leaves its vehicle
	out; a seated carrier's vehicle may end it) */
	long vehicle = object_get(bot->unit_index)->object.parent_object_index;
	long ignore = vehicle != NONE ? vehicle : bot->unit_index;
	real_point3d at;

	if (flag == NONE)
		return;
	if (!objectives.away[team])
	{
		bot->flag_known = objectives.base[team];
		bot->flag_known_time = game_time_get();
		bot->flag_known_unit = NONE;
		return;
	}
	if (objectives.changed[team] >= bot->last_think)
		bot->flag_look = 0;
	if ((bot->flag_look -= step) > 0)
		return;
	bot->flag_look = 10;
	if (carrier != NONE)
	{
		real_point3d carrier_eye;

		object_get_origin(carrier, &at);
		unit_get_camera_position(carrier, &carrier_eye);
		if (bot_senses(bot, carrier, position) ||
			(horizontal_distance(position, &at) < SIGHT_RANGE && !bot_camouflaged(bot, carrier, horizontal_distance(position, &at)) &&
			n64_ai_clusters_may_see(bot->unit_index, carrier) &&
			line_of_sight_past(eye, &carrier_eye, ignore, object_get(carrier)->object.parent_object_index != NONE ?
				object_get_ultimate_parent(carrier) : NONE)))
		{
			bot->flag_known = at;
			bot->flag_known_time = game_time_get();
			bot->flag_known_unit = carrier;
		}
		return;
	}
	item_get_position_even_if_in_inventory(flag, &at);
	at.z += 0.3f;
	if (horizontal_distance(position, &at) < SIGHT_RANGE && n64_ai_clusters_may_see(bot->unit_index, flag) &&
		line_of_sight(eye, &at, ignore))
	{
		bot->flag_known = at;
		bot->flag_known_time = game_time_get();
		bot->flag_known_unit = NONE;
	}
}

/* whether it knows where its own flag (or its carrier) is since the last
announcement about it (the flag taken from home, returned, captured) */
static boolean bot_knows_own_flag(
	struct bot const *bot)
{
	short team = bot_team(bot);

	return bot->flag_known_time > 0 && bot->flag_known_time >= objectives.announced[team];
}

/* whether the bot saw (or its sensor showed) this very unit carrying its
own flag in the last OWN_FLAG_SIGHT_TICKS */
static boolean bot_sees_own_carrier(
	struct bot const *bot,
	long carrier)
{
	if (carrier != NONE && bot_knows_own_flag(bot) && bot->flag_known_unit == carrier &&
		game_time_get() - bot->flag_known_time <= OWN_FLAG_SIGHT_TICKS)
	{
		return TRUE;
	}
	return FALSE;
}

/* the enemy a bot may not choose as its target now (NONE: any): CTF, its
own flag's carrier, unless it knows where that carrier is (seen or on its
motion sensor within OWN_FLAG_SIGHT_TICKS) -- a player is not told where
it is */
static long bot_hidden_enemy(
	struct bot const *bot)
{
	if (objectives.engine == game_engine_ctf)
	{
		long carrier = objectives.carrier[bot_team(bot)];

		if (carrier != NONE && !bot_sees_own_carrier(bot, carrier))
			return carrier;
	}
	return NONE;
}

/* Oddball: where the holder runs to: of the players' starting points 3-30
units off and within 4 units of its height, the one farthest from the
enemies it knows of (in sight, or on its motion sensor); the point it walks
to kept unless another is 5 units better, and until it is there; knowing
of none, it keeps that point until it is there */
static void bot_choose_keep_away(
	struct bot *bot,
	real_point3d const *position)
{
	short count = player_get_starting_location_count(), i;
	real best = -1.f;
	real_point3d chosen = *position;
	struct data_iterator iterator;
	struct player_datum *player;
	real_point3d enemies[MAXIMUM_BOTS + 4];
	short enemy_count = 0;
	/* (the point it walks to now, if any) */
	boolean current = bot->role_surface != NONE && fabsf(bot->role_point.x - bot->flag_known.x) < 0.5f &&
		fabsf(bot->role_point.y - bot->flag_known.y) < 0.5f && fabsf(bot->role_point.z - bot->flag_known.z) < 0.5f;
	real_point3d const previous = bot->flag_known;
	boolean teams = game_engine_has_teams();

	data_iterator_new(&iterator, player_data);
	while ((player = data_iterator_next(&iterator)) != NULL && enemy_count < (short)NUMBEROF(enemies))
	{
		if (iterator.datum_index == bot->player_index || !unit_alive(player->unit_index) ||
			(teams && player->team_index == bot_team(bot)))
		{
			continue;
		}
		if ((player->unit_index == bot->target_unit && bot->target_visible) ||
			bot_senses(bot, player->unit_index, position))
		{
			object_get_origin(player->unit_index, &enemies[enemy_count++]);
		}
	}
	if (!enemy_count && current &&
		(horizontal_distance(position, &previous) >= 1.5f || fabsf(previous.z - position->z) >= 1.f))
	{
		bot->keep_timer = 3 * TICKS_PER_SECOND;
		return;
	}
	for (i = 0; i < count; i++)
	{
		real_point3d const *at = &player_get_starting_location(i)->position;
		real d = horizontal_distance(position, at), nearest = 1e9f;
		/* (the point it walks to: kept unless another is clearly better,
		and until it is there) */
		boolean kept = current && fabsf(at->x - previous.x) < 0.5f && fabsf(at->y - previous.y) < 0.5f &&
			fabsf(at->z - previous.z) < 0.5f;
		short k;

		if ((kept ? d < 1.5f && fabsf(at->z - position->z) < 1.f : d < 3.f) || d > 30.f ||
			fabsf(at->z - position->z) > 4.f)
		{
			continue;
		}
		for (k = 0; k < enemy_count; k++)
		{
			real e = horizontal_distance(at, &enemies[k]);

			if (e < nearest)
				nearest = e;
		}
		/* (with no enemy known, the nearest such point: it keeps moving) */
		if (!enemy_count)
			nearest = 100.f - d;
		if (kept)
			nearest += 5.f;
		if (nearest > best)
		{
			best = nearest;
			chosen = *at;
		}
	}
	bot->flag_known = chosen;
	bot->keep_timer = 3 * TICKS_PER_SECOND;
}

/* King: whether a point (a unit's centre, as king_engine_player_update
tests it) is in the hill, and how far it is from the hill's edge */
static boolean bot_in_hill(
	real_point3d const *point,
	real *edge)
{
	real_point2d at;
	short i, count = (short)king_globals.hill_point_count;

	*edge = 0.f;
	if (count < 3 || point->z < king_globals.hill_bottom || point->z > king_globals.hill_top)
		return FALSE;
	at.x = point->x;
	at.y = point->y;
	if (!convex_hull2d_test_point(count, king_globals.convex_hull, &at, 0.f))
		return FALSE;
	*edge = 1e9f;
	for (i = 0; i < count; i++)
	{
		real_point2d const *a = &king_globals.convex_hull[i], *b = &king_globals.convex_hull[(i + 1) % count];
		real ex = b->x - a->x, ey = b->y - a->y, length = square_root(ex * ex + ey * ey);

		if (length > 0.01f)
		{
			real d = fabsf((at.x - a->x) * ey - (at.y - a->y) * ex) / length;

			if (d < *edge)
				*edge = d;
		}
	}
	return TRUE;
}

/* Race: a player's next checkpoint (the one the game lets it touch, as the
HUD marks it), or NONE */
real_point3d *game_engine_get_goal_position(real_point3d *position, short index);

static short bot_next_checkpoint(
	long player_index,
	real_point3d *point)
{
	short k;

	for (k = 0; k < 32; k++)
	{
		if (game_engine_get_goal_in_use(k) && race_goal_matches_player(player_index, k))
		{
			game_engine_get_goal_position(point, k);
			return k;
		}
	}
	return NONE;
}

/* the point its role sends it to, if a point (FALSE: none, or a unit) */
static boolean bot_role_point(
	struct bot *bot,
	real_point3d const *position,
	real_point3d *point)
{
	short team = bot_team(bot);
	real_point3d enemy;

	switch (bot->role)
	{
	case _bot_role_attack:
		/* (the enemy flag, as the HUD marks it: at its base, or lying) */
		if (objectives.flag[1 - team] == NONE)
			return FALSE;
		item_get_position_even_if_in_inventory(objectives.flag[1 - team], point);
		return TRUE;
	case _bot_role_carry:
		if (objectives.engine == game_engine_ctf)
		{
			*point = objectives.base[team];
			return TRUE;
		}
		/* (Oddball: where it runs to, chosen again every 3 s or with an
		enemy within 5 units, or there) */
		if (bot->keep_timer <= 0 ||
			(horizontal_distance(position, &bot->flag_known) < 1.5f && fabsf(bot->flag_known.z - position->z) < 1.f) ||
			(bot->keep_timer <= 2 * TICKS_PER_SECOND && bot->target_visible && bot->target_unit != NONE &&
			horizontal_distance(position, object_get_origin(bot->target_unit, &enemy)) < 5.f))
		{
			bot_choose_keep_away(bot, position);
		}
		*point = bot->flag_known;
		return TRUE;
	case _bot_role_return:
		*point = bot->flag_known;
		return TRUE;
	case _bot_role_chase:
		/* (where it last knew the carrier, for 5 s, until it gets within 3
		units with no sight of it in the last OWN_FLAG_SIGHT_TICKS -- then
		that sight counts as old, searched; then the carrier's likely way: to
		the enemy base) */
		if (bot_knows_own_flag(bot) && game_time_get() - bot->flag_known_time < 5 * TICKS_PER_SECOND)
		{
			if (horizontal_distance(position, &bot->flag_known) > 3.f || fabsf(bot->flag_known.z - position->z) > 2.f ||
				game_time_get() - bot->flag_known_time <= OWN_FLAG_SIGHT_TICKS)
			{
				*point = bot->flag_known;
				return TRUE;
			}
			/* (there, and the carrier not seen lately) */
			bot->flag_known_time = game_time_get() - 5 * TICKS_PER_SECOND - 1;
		}
		*point = objectives.base[1 - team];
		return TRUE;
	case _bot_role_defend:
		*point = objectives.base[team];
		return TRUE;
	case _bot_role_hill:
		*point = king_globals.hill_center;
		return king_globals.hill_point_count > 0;
	case _bot_role_ball:
		if (objectives.flag[0] == NONE)
			return FALSE;
		item_get_position_even_if_in_inventory(objectives.flag[0], point);
		return TRUE;
	case _bot_role_race:
		return bot_next_checkpoint(bot->player_index, point) != NONE;
	case _bot_role_roam:
		/* (the module's: n64_screen_cheat.c) */
		return n64_screen_cheat_entry && n64_screen_cheat_entry->bot_goal(bot->unit_index, position, point);
	}
	return FALSE;
}

/* King: whom to fight, of the three first (a ray each at most) the first in
sight: for a bot in the hill, the enemies in it, then the others; for one
outside, by distance alone (an enemy in the hill counted at half his distance
drew most of the bots that saw him: on Hang 'Em High's open pillar nobody held
the hill for long). The nearest alone would not do: in a hill with walls that
is one behind a wall, kept as he never goes far, while others fire. None in
sight: the nearest in the hill, for a bot in it, else NONE */
static long bot_hill_target(
	struct bot *bot,
	real_point3d const *position)
{
	struct data_iterator iterator;
	struct player_datum *player;
	boolean teams = game_engine_has_teams(), inside;
	long units[3] = { NONE, NONE, NONE };
	real values[3] = { 25.f, 25.f, 25.f }, edge;
	real_point3d eye;
	short k;

	inside = bot_in_hill(&object_get(bot->unit_index)->object.bounding_sphere_center, &edge);
	data_iterator_new(&iterator, player_data);
	while ((player = data_iterator_next(&iterator)) != NULL)
	{
		real_point3d at;
		real d;

		if (iterator.datum_index == bot->player_index || !unit_alive(player->unit_index) ||
			(teams && player->team_index == bot_team(bot)))
		{
			continue;
		}
		d = horizontal_distance(position, object_get_origin(player->unit_index, &at));
		if (d >= 25.f || bot_camouflaged(bot, player->unit_index, d))
			continue;
		/* (the one it is fighting stays a little nearer than it is) */
		if (player->unit_index == bot->target_unit && bot->target_visible)
			d -= 1.f;
		if (inside && bot_in_hill(&object_get(player->unit_index)->object.bounding_sphere_center, &edge))
			d -= 100.f;
		for (k = 3; k > 0 && d < values[k - 1]; k--)
		{
			if (k < 3)
			{
				values[k] = values[k - 1];
				units[k] = units[k - 1];
			}
		}
		if (k < 3)
		{
			values[k] = d;
			units[k] = player->unit_index;
		}
	}
	unit_get_camera_position(bot->unit_index, &eye);
	for (k = 0; k < 3 && units[k] != NONE; k++)
	{
		real_point3d head;

		if (units[k] == bot->target_unit && bot->target_visible)
			return units[k];
		unit_get_camera_position(units[k], &head);
		if (n64_ai_clusters_may_see(bot->unit_index, units[k]) && line_of_sight(&eye, &head, bot->unit_index))
			return units[k];
	}
	return inside && values[0] < 0.f ? units[0] : NONE;
}

/* the enemy its role puts first, or NONE (the nearest enemy then):
CTF: its own flag's carrier for a chaser or a defender that knows where it
is now; of the enemies it knows of (its target in sight, or on its motion
sensor), the one nearest a carrier it escorts, within 15 units of it;
Oddball: the holder (the HUD marks the ball) */
static long bot_objective_target(
	struct bot *bot,
	real_point3d const *position)
{
	switch (bot->role)
	{
	case _bot_role_chase:
	case _bot_role_defend:
	{
		long carrier = objectives.carrier[bot_team(bot)];

		if (bot_sees_own_carrier(bot, carrier) &&
			(bot->role == _bot_role_chase || horizontal_distance(&bot->flag_known, &objectives.base[bot_team(bot)]) < 20.f))
		{
			return carrier;
		}
		break;
	}
	case _bot_role_escort:
	{
		struct data_iterator iterator;
		struct player_datum *player;
		real_point3d with;
		long best = NONE;
		real best_distance = 15.f;

		if (!unit_alive(bot->role_unit))
			break;
		object_get_origin(bot->role_unit, &with);
		data_iterator_new(&iterator, player_data);
		while ((player = data_iterator_next(&iterator)) != NULL)
		{
			real_point3d at;
			real d;

			if (!unit_alive(player->unit_index) || player->team_index == bot_team(bot) ||
				!((player->unit_index == bot->target_unit && bot->target_visible) ||
				bot_senses(bot, player->unit_index, position)))
			{
				continue;
			}
			d = horizontal_distance(&with, object_get_origin(player->unit_index, &at));
			if (d < best_distance && !bot_camouflaged(bot, player->unit_index, horizontal_distance(position, &at)))
			{
				best_distance = d;
				best = player->unit_index;
			}
		}
		return best;
	}
	case _bot_role_hunt:
		return objective_carrier(objectives.flag[0]);
	case _bot_role_hill:
		return bot_hill_target(bot, position);
	}
	return NONE;
}

/* King: from outside the hill at one in it, twice as many grenades */
static short bot_grenade_wish(
	struct bot const *bot)
{
	real edge;

	if (bot_easy_hill(bot))
		return bot_random() % EASY_HILL_GRENADES == 0;
	return bot->role == _bot_role_hill && bot_in_hill(&object_get(bot->target_unit)->object.bounding_sphere_center, &edge) &&
		!bot_in_hill(&object_get(bot->unit_index)->object.bounding_sphere_center, &edge) ? 2 : 1;
}

/* a bot that goes for the ball and is this near to it (world units: across,
and in height) looks for no weapon */
#define BALL_NEAR 7.f
#define BALL_NEAR_HEIGHT 3.f

/* how far it may search for a better weapon: near its way while it goes
for an objective; none with a flag or the ball in hand (a swap drops what
is in hand: players.c) */
static real bot_weapon_range(
	struct bot const *bot)
{
	switch (bot->role)
	{
	case _bot_role_attack:
	case _bot_role_escort:
	case _bot_role_race:
		return 6.f;
	case _bot_role_ball:
	{
		/* (one that goes for it, near it: none -- it can fire none with the
		ball in hand, and it walks straight to a weapon, off the walkway or
		the roof that the ball lies on; but not one that gave its way up for
		a while, nor one on a floor far below or above) */
		if (bot->role_rank == 0 && bot->role_pause <= 0 && objectives.flag[0] != NONE && unit_alive(bot->unit_index))
		{
			real_point3d const *position = &object_get(bot->unit_index)->object.position;
			real_point3d ball;

			item_get_position_even_if_in_inventory(objectives.flag[0], &ball);
			if (horizontal_distance(position, &ball) < BALL_NEAR && fabsf(ball.z - position->z) < BALL_NEAR_HEIGHT)
				return 0.f;
		}
		return 6.f;
	}
	case _bot_role_carry:
		return 0.f;
	case _bot_role_hill:
	{
		real edge;

		/* (on the hill and just off it -- 3 units round its centre, 2 of its
		height --: none, unless no weapon it carries can fire; on the way to
		it, near its way) */
		if (unit_alive(bot->unit_index) && (bot_in_hill(&object_get(bot->unit_index)->object.bounding_sphere_center, &edge) ||
			(horizontal_distance(&object_get(bot->unit_index)->object.position, &king_globals.hill_center) < 3.f &&
			fabsf(object_get(bot->unit_index)->object.position.z - king_globals.hill_center.z) < 2.f)))
		{
			short i;

			for (i = 0; i < 4; i++)
			{
				long weapon = unit_inventory_get_weapon(bot->unit_index, i);

				if (weapon != NONE && weapon_can_be_fired(weapon))
					return 0.f;
			}
		}
		return 6.f;
	}
	}
	return WEAPON_SEARCH_RANGE;
}

/* whether its role keeps it on foot (no driver's seat): a carrier (it
rides only as a passenger), a defender, a returner, and a bot within 25
units of its hill */
static boolean bot_role_walks(
	struct bot *bot,
	real_point3d const *position)
{
	switch (bot->role)
	{
	case _bot_role_carry:
	case _bot_role_defend:
	case _bot_role_return:
		return TRUE;
	case _bot_role_hill:
	{
		real_point3d goal;

		return !bot_role_point(bot, position, &goal) || horizontal_distance(position, &goal) < 25.f;
	}
	case _bot_role_race:
	{
		/* (near its checkpoint; within 25 units of one up on something, below
		it or on its path round to it: on foot there, no vehicle to fetch) */
		real_point3d goal;
		real d;

		if (!bot_role_point(bot, position, &goal))
			return FALSE;
		d = horizontal_distance(position, &goal);
		return d < 15.f || (d < 25.f && (goal.z - position->z > 1.f || bot->approach_state == 2 ||
			(bot->path_valid && horizontal_distance(&bot->path_goal, &goal) < 2.f)));
	}
	}
	return FALSE;
}

/* whether there is ground all along a horizontal way from a bot (its end
first, then places no more than 0.4 apart, a body's width: it falls into no
hole between them), no more than 0.8 over or under its own; in the hill,
such that the bot counts as in it there (its unit's centre:
king_engine_player_update) */
static boolean bot_hold_ground(
	struct unit_datum const *unit,
	real_point3d const *position,
	real i,
	real j,
	real length,
	boolean hill)
{
	struct collision_result collision;
	real_point3d from;
	real_vector3d ray = { 0.f, 0.f, -1.6f };
	real z, step = length / (real)((short)(length / 0.4f) + 1);

	from.z = position->z + 0.8f;
	for (; length > 0.1f; length -= step)
	{
		from.x = position->x + length * i;
		from.y = position->y + length * j;
		if (!collision_test_vector(FLAG(_collision_test_front_facing_surfaces_bit) | FLAG(_collision_test_structure_bit) |
			FLAG(_collision_test_objects_bit) | FLAG(_collision_test_objects_scenery_bit) |
			FLAG(_collision_test_objects_machines_bit), &from, &ray, NONE, &collision))
		{
			return FALSE;
		}
		z = from.z - 1.6f * collision.t + unit->object.bounding_sphere_center.z - position->z;
		if (hill && (z <= king_globals.hill_bottom + 0.05f || z >= king_globals.hill_top - 0.05f))
			return FALSE;
	}
	return TRUE;
}

/* where a bot that holds a place looks while it sees no enemy: to the
nearest one its motion sensor shows, else round, each way it can see 5 units
along for a second or so */
static void bot_watch(
	struct bot *bot,
	real_point3d const *position,
	real_point3d const *eye,
	short step)
{
	struct data_iterator iterator;
	struct player_datum *player;
	real best = 1e9f, length;
	real_vector2d way = { 0.f, 0.f };
	boolean teams = game_engine_has_teams();
	short k;

	if ((bot->watch_timer -= step) > 0)
		return;
	data_iterator_new(&iterator, player_data);
	while ((player = data_iterator_next(&iterator)) != NULL)
	{
		real_point3d at;
		real d;

		if (iterator.datum_index == bot->player_index || (teams && player->team_index == bot_team(bot)) ||
			!bot_senses(bot, player->unit_index, position))
		{
			continue;
		}
		d = horizontal_distance(position, object_get_origin(player->unit_index, &at));
		if (d < best && d > 0.01f)
		{
			best = d;
			way.i = (at.x - position->x) / d;
			way.j = (at.y - position->y) / d;
		}
	}
	bot->watch_timer = bot_random_range(12, 24);
	for (k = 0; k < 4 && best >= 1e9f; k++)
	{
		way.i = bot_random_real();
		way.j = bot_random_real();
		length = square_root(way.i * way.i + way.j * way.j);
		if (length < 0.1f)
			continue;
		way.i /= length;
		way.j /= length;
		bot->watch_timer = bot_random_range(20, 45);
		if (bot_way_free(bot, eye, 0.f, way.i, way.j, 5.f))
			break;
	}
	bot->watch = way;
}

/* a bot that holds a place -- the hill (centre NULL), or all within a
distance of a point -- walks about in it, never over its edge or down from
its floor: to a place it picks (none behind something solid), a short stop,
and to the next; with its enemy in sight no stop, sideways to it and at its
weapon's range, or up to it where it stands in the hill too. In King of the
Hill only the time a player is in the hill counts, and the time of all in it
counts at once: an enemy in it is thrown out, and no step out of it pays */
static void bot_hold(
	struct bot *bot,
	struct unit_datum *unit,
	real_point3d const *position,
	real_point3d const *centre,
	real radius,
	struct bot_weapon const *weapon,
	real distance,
	real_vector2d *move,
	boolean *moving,
	short step)
{
	boolean hill = centre == NULL, fight = bot->target_visible && distance < weapon->far_range + 2.f;
	boolean contested = FALSE;
	real room = radius, margin = 0.f, least = 0.f, dx, dy, d, edge;
	real_vector2d enemy = { 0.f, 0.f };

	/* (in the air -- off a link into the hill, thrown by a blast --: down
	first; what is left of its way there is over) */
	if (TEST_FLAG(((struct biped_datum *)unit)->biped.flags, _biped_airborne_bit))
	{
		bot->hold_walk = FALSE;
		bot->hold_timer = 0;
		return;
	}
	bot->path_valid = FALSE;
	bot->link = 0;
	bot->link_phase = _bot_link_none;
	if (hill)
		centre = &king_globals.hill_center;
	if (fight)
	{
		real_point3d const *at = &object_get(bot->target_unit)->object.bounding_sphere_center;
		real length = horizontal_distance(position, at);

		if (length > 0.01f)
		{
			enemy.i = (at->x - position->x) / length;
			enemy.j = (at->y - position->y) / length;
		}
		contested = hill ? bot_in_hill(at, &edge) : distance < 3.f;
	}
	dx = bot->hold_point.x - position->x;
	dy = bot->hold_point.y - position->y;
	d = square_root(dx * dx + dy * dy);
	bot->hold_timer -= step;
	/* (there: a stop, none in a fight) */
	if (bot->hold_walk && d < 0.15f + 0.04f * step)
	{
		bot->hold_walk = FALSE;
		bot->hold_timer = !fight ? bot_random_range(0, hold_stop[bots.skill]) :
			bot_easy_hill(bot) ? bot_random_range(EASY_HILL_STOP / 3, EASY_HILL_STOP) : 0;
	}
	/* (its enemy in sight: no longer stop) */
	else if (!bot->hold_walk && fight && bot->hold_timer > 10 && !bot_easy_hill(bot))
		bot->hold_timer = 10;
	/* (a point far off: from another time) */
	if (bot->hold_timer <= 0 || (bot->hold_walk && d > 3.5f))
	{
		real side = bot_random() & 1 ? 1.f : -1.f, longest;
		short k;

		if (hill)
		{
			/* (its middle's distance from its edge: how wide it is) */
			if (!bot_in_hill(centre, &room))
				room = 1.f;
			margin = MIN(0.45f, 0.4f * room);
			/* (it stands nearer to the edge, as on the strip between a hole
			and the edge: the last three tries may lead along it) */
			least = bot_in_hill(&unit->object.bounding_sphere_center, &edge) && edge < margin ? MIN(margin, 0.1f) : margin;
		}
		longest = MIN(2.3f, 0.3f + 1.2f * room);
		bot->hold_walk = FALSE;
		bot->hold_timer = 10;
		for (k = 0; k < 6 && !bot->hold_walk; k++, side = -side)
		{
			real_vector2d way;
			real_point3d place = unit->object.bounding_sphere_center;
			real length = longest * (0.7f + 0.3f * bot_random_real()), m;
			short part;

			if (k < 3 && (enemy.i != 0.f || enemy.j != 0.f))
			{
				real on = contested && distance > 1.2f ? 1.f : distance < weapon->near_range ? -0.5f :
					distance > weapon->far_range ? 0.6f : 0.f;

				on += 0.5f * bot_random_real();
				way.i = on * enemy.i - side * enemy.j;
				way.j = on * enemy.j + side * enemy.i;
			}
			else
			{
				way.i = bot_random_real();
				way.j = bot_random_real();
			}
			if ((m = square_root(way.i * way.i + way.j * way.j)) < 0.1f)
				continue;
			way.i /= m;
			way.j /= m;
			/* (as far, half as far or a quarter: in the place, a margin from
			its edge, nothing solid before it, and ground all the way) */
			for (part = 0; part < 3; part++, length *= 0.5f)
			{
				place.x = position->x + length * way.i;
				place.y = position->y + length * way.j;
				if ((hill ? !bot_in_hill(&place, &edge) || edge < (k < 3 ? margin : least) : horizontal_distance(&place, centre) >= radius) ||
					!bot_way_free(bot, position, 0.35f, way.i, way.j, length + 0.2f) ||
					!bot_hold_ground(unit, position, way.i, way.j, length, hill))
				{
					continue;
				}
				bot->hold_point.x = place.x;
				bot->hold_point.y = place.y;
				/* (the time it takes, and half as long again: something
				stops it, another place) */
				bot->hold_timer = (short)(20.f * length + 10.f);
				bot->hold_walk = TRUE;
				dx = length * way.i;
				dy = length * way.j;
				d = length;
				break;
			}
		}
	}
	if (bot->hold_walk && d > 0.01f)
	{
		move->i = dx / d;
		move->j = dy / d;
		*moving = TRUE;
	}
}

/* whether it has stopped on its way: 1 s neither a unit nearer nor 2 units
on; on its path, and less than a unit moved too. To the ball half a unit: over
Prisoner's roof the way bends back, there a bot that never stood still came
out at about a unit, and the jump of a stopped one led over the edge */
static boolean bot_stopped(
	struct bot const *bot,
	real_point3d const *position,
	boolean pathed)
{
	return bot->side_timer <= 0 && bot->role_still >= TICKS_PER_SECOND &&
		(!pathed || horizontal_distance(position, &bot->role_from) < (bot->role == _bot_role_ball ? 0.5f : 1.f));
}

/* the walk to its role's goal (a point by a path over the level, or the
unit it goes with), unless a fight within its reach holds it: what it
does this thought (move, hold, or fight as in Slayer) */

static short bot_walk_objective(
	struct bot *bot,
	struct unit_datum *unit,
	real_point3d const *position,
	boolean in_range,
	real distance,
	struct bot_weapon const *weapon,
	real_vector2d *move,
	boolean *moving,
	boolean *along_path,
	short step)
{
	real_point3d goal, enemy;
	real arrive = 0.3f, d;
	long surface;
	boolean point = bot_role_point(bot, position, &goal);
	boolean engage = FALSE;
	short team = bot_team(bot);
	boolean zone, other_floor;
	/* (on its way to a flag, a hill or a ball it stops for an enemy within 10
	units -- but only one much nearer than that goal: on a small map a fight
	would else never end before it; it fires as it goes) */
	real near_way = point ? MIN(10.f, 0.25f * distance3d(position, &goal)) : 10.f;

	if (bot->keep_timer > 0)
		bot->keep_timer -= step;
	/* (on the hill: it walks about in it and fights from there, a pause or
	not; thrown off it, it walks back in) */
	if (bot->role == _bot_role_hill)
	{
		real edge;

		/* (up a ladder into it: to the ladder's end first and off it, while
		it is still on its way over the link) */
		if (!(bot->path_valid && bot->link_phase >= _bot_link_go && bot->link &&
			bot_links.links[bot->link - 1].kind == _bot_link_ladder &&
			game_time_get() - bot->link_last <= 2 * MAXIMUM_THINK_STEP) &&
			bot_in_hill(&unit->object.bounding_sphere_center, &edge))
		{
			/* (and its count of no progress starts afresh: a dodge off
			the hill gets its full 3 s) */
			bot->role_pause = 0;
			bot->role_still = 0;
			bot->role_best = 1e9f;
			bot_hold(bot, unit, position, NULL, 0.f, weapon, distance, move, moving, step);
			return _bot_goal_hold;
		}
	}
	/* (a goal that moved -- a hill that moved, a flag that fell -- is a
	new goal: no pause) */
	if (point && bot->role_pause > 0 && bot->role_surface != NONE && distance3d(&goal, &bot->role_point) > 2.f)
		bot->role_pause = 0;
	/* (near the hill's centre -- 3 units across, 2 of its height -- a pause
	ends: it goes back in) */
	if (bot->role == _bot_role_hill && bot->role_pause > 0 &&
		horizontal_distance(position, &king_globals.hill_center) < 3.f &&
		fabsf(king_globals.hill_center.z - position->z) < 2.f)
	{
		bot->role_pause = 0;
	}
	if (bot->role_pause > 0)
	{
		/* (a goal given up a while ago: it fights as in Slayer) */
		bot->role_pause -= step;
		bot->fresh_starts = 0;
		/* (then to the hill afresh: with its count of no progress from the
		place it gave up at, and the rest of its walk aside there, it took
		itself for stuck again as it walked past) */
		if (bot->role == _bot_role_hill)
		{
			bot->role_from = *position;
			bot->role_best = 1e9f;
			bot->role_still = 0;
			bot->side_timer = 0;
			bot->side_tries = 0;
		}
		return _bot_goal_fight;
	}
	switch (bot->role)
	{
	case _bot_role_attack:
	case _bot_role_return:
		engage = in_range && distance < (bot->role == _bot_role_attack ? near_way : 6.f);
		break;
	case _bot_role_carry:
		arrive = objectives.engine == game_engine_ctf ? 0.3f : 1.f;
		break;
	case _bot_role_chase:
		engage = in_range;
		arrive = 3.f;
		break;
	case _bot_role_defend:
		/* (a fight near its base, within 20 units of it) */
		engage = bot->target_unit != NONE && bot->target_visible &&
			horizontal_distance(object_get_origin(bot->target_unit, &enemy), &objectives.base[team]) < 20.f;
		arrive = 3.f;
		break;
	case _bot_role_escort:
		if (!unit_alive(bot->role_unit))
			return _bot_goal_fight;
		object_get_origin(bot->role_unit, &goal);
		point = FALSE;
		arrive = bot->role_rank ? 9.f : 4.f;
		d = horizontal_distance(position, &goal);
		/* (near it only on its floor: from below or above it, on along the
		path) */
		if (fabsf(goal.z - position->z) < 2.f && bot->link_phase < _bot_link_go)
		{
			if (d <= arrive + 3.f && in_range)
				return _bot_goal_fight;
			if (d <= arrive)
			{
				bot_hold(bot, unit, position, &goal, arrive, weapon, distance, move, moving, step);
				return _bot_goal_hold;
			}
		}
		/* (along a path to the one it goes with, as to a target) */
		bot->path_age += step;
		if (!bot->path_valid || bot->path_age > PATH_LIFETIME || horizontal_distance(&bot->path_goal, &goal) > 4.f)
			plan_path(bot, bot->role_unit, NULL, NONE);
		if (follow_path(bot, &unit->object.position, move))
			*along_path = TRUE;
		else if (d > 0.01f)
		{
			move->i = (goal.x - position->x) / d;
			move->j = (goal.y - position->y) / d;
		}
		*moving = TRUE;
		return _bot_goal_move;
	case _bot_role_hill:
	{
		/* (only the time in it counts: on its way there it stops for an
		enemy within 3 units alone, and fires at the others as it goes; just
		off it -- within 2 units of its widest point -- back in first) */
		{
			real reach = 0.f;
			short i;

			for (i = 0; i < (short)king_globals.hill_point_count; i++)
				reach = MAX(reach, horizontal_distance(&king_globals.hill_center, &king_globals.hill_points[i]));
			engage = in_range && distance < MIN(near_way, 3.f) &&
				horizontal_distance(position, &king_globals.hill_center) > reach + 2.f;
		}
		break;
	}
	case _bot_role_ball:
		engage = in_range && distance < near_way;
		arrive = bot->role_rank ? 8.f : 0.3f;
		break;
	case _bot_role_hunt:
		return _bot_goal_fight;
	case _bot_role_race:
		/* (a racer races: it fires as it goes, and no fight stops it) */
		break;
	case _bot_role_roam:
		/* (an enemy it notices: the fight) */
		engage = bot->target_unit != NONE;
		break;
	}
	if (!point)
		return _bot_goal_fight;
	/* (none in the middle of a link) */
	if (engage && bot->link_phase < _bot_link_go)
		return _bot_goal_fight;
	bot_goal_ground(bot, &goal);
	goal = bot->role_ground;
	d = horizontal_distance(position, &goal);
	/* (a returner at the place it searches: a second there without seeing
	the flag, and it knows no more; the roles are shared again) */
	if (bot->role == _bot_role_return)
	{
		if (d > 1.5f || fabsf(goal.z - position->z) > 1.f || game_time_get() - bot->flag_known_time <= OWN_FLAG_SIGHT_TICKS)
			bot->search_ticks = 0;
		else if ((bot->search_ticks += step) >= TICKS_PER_SECOND)
		{
			short i;

			/* (and its teammates who knew it lying there -- within 2 units
			across and 1 in height, seen no later than this bot saw it --
			forget it too: the team shares what it found) */
			for (i = 0; i < bots.created; i++)
			{
				struct bot *mate = &bots.bots[i];

				if (mate != bot && bot_team(mate) == team && mate->flag_known_unit == NONE &&
					mate->flag_known_time > 0 && mate->flag_known_time <= bot->flag_known_time &&
					horizontal_distance(&mate->flag_known, &bot->flag_known) < 2.f &&
					fabsf(mate->flag_known.z - bot->flag_known.z) < 1.f)
				{
					mate->flag_known_time = 0;
				}
			}
			bot->search_ticks = 0;
			bot->flag_known_time = 0;
			objectives.next_share = 0;
			return _bot_goal_fight;
		}
	}
	/* (not on a link, nor on the floor under it with a link up) */
	other_floor = bot->link_phase >= _bot_link_go || bot_other_floor(bot, bot->role_surface);
	if (!other_floor && d <= arrive && goal.z - position->z < (arrive >= 3.f ? 2.f : 0.4f) &&
		position->z - goal.z < (arrive >= 3.f ? 2.f : 1.f))
	{
		if (bot->role == _bot_role_defend)
		{
			bot_hold(bot, unit, position, &goal, arrive, weapon, distance, move, moving, step);
			return _bot_goal_hold;
		}
		return (bot->role == _bot_role_carry && objectives.engine == game_engine_ctf) || bot->role == _bot_role_return ||
			bot->role == _bot_role_attack || bot->role == _bot_role_race || bot->role == _bot_role_hill ?
			_bot_goal_move : _bot_goal_stay;
	}
	/* (a way up found backward from its point: to that bend first, then
	its search from there) */
	surface = bot->role_surface;
	if (bot->approach_state == 2)
	{
		if (horizontal_distance(position, &bot->approach) < 1.5f && fabsf(bot->approach.z - position->z) < 1.f)
		{
			bot->approach_state = 0;
			bot->role_best = 1e9f;
			bot->role_still = 0;
			bot->path_valid = FALSE;
		}
		else
		{
			goal = bot->approach;
			surface = bot->approach_surface;
			d = horizontal_distance(position, &goal);
		}
	}
	/* (near the hill's centre -- 3 units across, 2 of its height -- it never
	leaves the goal (but on its way to a bend found backward, or on
	another floor: under the hill): there its
	count runs only to just under the give-up, for its 1-s stop below, and
	it starts afresh as the bot steps out: there it gets its full 3 s) */
	zone = bot->role == _bot_role_hill && bot->approach_state != 2 && d < 3.f && fabsf(goal.z - position->z) < 2.f &&
		!other_floor;
	/* (over a link, its own limit counts: up a ladder it moves nowhere
	across; its end is a new start, however near it was on the floor below) */
	if ((bot->hill_zone && !zone) || (bot->path_valid && bot->link_phase >= _bot_link_go))
		bot->role_still = 0;
	if (bot->path_valid && bot->link_phase >= _bot_link_go)
		bot->role_best = 1e9f;
	bot->hill_zone = (short)zone;
	/* (in 3 s of its thoughts neither a unit nearer nor 2 units moved (not
	on a free way: that leads off the path) --
	a way round may lead away at first: given up for 10 s; a carrier finds
	a new way instead) */
	if (d < bot->role_best - 1.f ||
		((bot->side_timer <= 0 || bot->side_turn == 0) && horizontal_distance(position, &bot->role_from) > 2.f))
	{
		bot->role_best = MIN(d, bot->role_best);
		bot->role_from = *position;
		bot->role_still = 0;
		bot->side_tries = 0;
	}
	/* (on a free way, on its way to the hill: these 2 s do not count, for
	three of them) */
	else if (bot->role == _bot_role_hill && bot->side_timer > 0 && bot->side_turn > 0 && (zone || bot->side_tries < 3))
		;
	else if (zone)
	{
		if ((bot->role_still += step) >= OBJECTIVE_PROGRESS_TICKS)
			bot->role_still = OBJECTIVE_PROGRESS_TICKS - 1;
	}
	else if ((bot->role_still += step) >= OBJECTIVE_PROGRESS_TICKS)
	{
		bot->role_still = 0;
		bot->side_tries = 0;
		bot->path_valid = FALSE;
		/* (a bend found backward and not reached: tried; the point itself
		at once, its own search for the bend dropped) */
		if (bot->approach_state == 2)
		{
			bot->approach_state = 3;
			goal = bot->role_ground;
			surface = bot->role_surface;
			d = horizontal_distance(position, &goal);
			bot->role_from = *position;
			if (bots.search_owner == (short)(bot - bots.bots) + 1)
			{
				bots.search_owner = 0;
				bots.path_cooldown = TICKS_BETWEEN_PATHS;
			}
		}
		bot->role_best = d;
		/* (a carrier, a racer or a roamer -- SCREEN CHEAT's, whose pause
		would leave it standing: a real search this time, not the straight
		test that led it here, and no pause; nor for a goal on another floor
		with a way there: by another link, if there is one) */
		bot->direct_wait = DIRECT_PATH_RETRY_TICKS;
		if (other_floor && bot->link_chosen)
		{
			bot->link_avoid = bot->link_chosen;
			bot->link_avoid_until = game_time_get() + LINK_AVOID_TICKS;
		}
		else if (bot->role != _bot_role_carry && bot->role != _bot_role_race && bot->role != _bot_role_roam)
		{
			bot->role_pause = OBJECTIVE_PAUSE_TICKS;
			return _bot_goal_fight;
		}
	}
	bot->path_age += step;
	if (surface >= 0 &&
		(!bot->path_valid || bot->path_age > PATH_LIFETIME || horizontal_distance(&bot->path_goal, &goal) > 2.f))
	{
		plan_path(bot, NONE, &goal, surface);
	}
	/* (a point above it within 2.5 units, a ledge or a rock: a jump up,
	once a second at most -- a person's way onto it; right below it too; not
	with a link to its floor) */
	if (!other_floor && d < 2.5f && goal.z - position->z > 0.4f && goal.z - position->z < 2.f && bot->role != _bot_role_carry &&
		bot->keep_timer <= 0)
	{
		bot->jump_timer = 1;
		bot->keep_timer = TICKS_PER_SECOND;
	}
	/* (stopped, bot_stopped: a jump, as over a sill, and 2 s -- on its
	path, the free way nearest its own of eight (round a rock); walking
	straight, or with no free way, along the wall to one side, leaning in
	(out of a room or past a crate the level's path data does not hold), the
	other side after 10 s of that) */
	{
		real ti = d > 0.01f ? (goal.x - position->x) / d : 0.f, tj = d > 0.01f ? (goal.y - position->y) / d : 0.f;
		boolean pathed = surface >= 0 && (d > 1.f || fabsf(goal.z - position->z) > 0.4f) && bot->path_valid &&
			bot->path.step_index < bot->path.step_count;
		boolean aside, ended = FALSE;

		/* (on a link: only that) */
		if (bot->link_phase != _bot_link_none)
			bot->side_timer = 0;
		else if (d > 0.01f && (bot->unstick_timer > 0 || bot_stopped(bot, position, pathed)))
		{
			bot->unstick_timer = 0;
			bot->jump_timer = 1;
			/* (a free way cut short by the next, wedged on it: a try too) */
			if (bot->role == _bot_role_hill && !zone && bot->side_timer > 0 && bot->side_turn > 0 && ++bot->side_tries >= 3)
				bot->role_still = OBJECTIVE_PROGRESS_TICKS;
			bot->side_timer = 2 * TICKS_PER_SECOND;
			bot->side_turn = pathed ? bot_free_way(bot, position, ti, tj, 0.5f, 3.f) : 0;
			/* (wall walks only: five to one side, 10 s, then five to the
			other) */
			if (bot->side_turn == 0 && (bot->side_ticks += 2 * TICKS_PER_SECOND) > 20 * TICKS_PER_SECOND)
				bot->side_ticks = 2 * TICKS_PER_SECOND;
		}
		/* (right under its point: no way across to walk along a wall) */
		if (d <= 0.01f)
			bot->side_timer = 0;
		aside = bot->side_timer > 0;
		if (aside)
		{
			bot->side_timer -= step;
			ended = bot->side_timer <= 0 && bot->side_turn > 0;
			if (bot->side_turn > 0)
			{
				move->i = bot_ways[bot->side_turn - 1][0];
				move->j = bot_ways[bot->side_turn - 1][1];
			}
			else
			{
				real turn = (bot->side_ticks <= 10 * TICKS_PER_SECOND) == (((bot - bots.bots) & 1) != 0) ? 1.f : -1.f;
				real mi = -tj * turn + 0.4f * ti, mj = ti * turn + 0.4f * tj;
				real m = square_root(mi * mi + mj * mj);

				move->i = mi / m;
				move->j = mj / m;
			}
			/* (at a rim: on along its path; it ends there as well) */
			if (pathed && bot_way_rim(position, move->i, move->j, 0.7f))
			{
				bot->side_timer = 0;
				ended = bot->side_turn > 0;
				aside = FALSE;
			}
		}
		/* (a free way that ends: what it moved is no progress; on its way to
		the hill it tries its own way again first, for a second, up to three
		times and near the hill always: the next free way came at once, and
		it gave up without a second try) */
		if (ended)
		{
			bot->role_from = *position;
			if (bot->role == _bot_role_hill)
				bot->role_still = zone || ++bot->side_tries < 3 ? 0 : OBJECTIVE_PROGRESS_TICKS;
		}
		if (!aside && surface >= 0 && (d > 1.f || fabsf(goal.z - position->z) > 0.4f) &&
			follow_path(bot, &unit->object.position, move))
		{
			*along_path = TRUE;
		}
		else if (!aside && d > 0.01f)
		{
			/* (no path to the point itself -- the last step, a point with no
			surface under it, or one Halo's paths do not reach: straight) */
			move->i = ti;
			move->j = tj;
		}
	}
	*moving = d > 0.05f || *along_path || bot->side_timer > 0;
	return _bot_goal_move;
}

/* whether the bot is about to walk over an objective it is to pick up
(within 2 units of it): no trigger held then */
static boolean bot_near_pickup(
	struct bot *bot,
	real_point3d const *position)
{
	real_point3d goal;

	if (bot->role != _bot_role_attack && bot->role != _bot_role_return && bot->role != _bot_role_ball)
		return FALSE;
	return bot_role_point(bot, position, &goal) && horizontal_distance(position, &goal) < 2.f &&
		fabsf(goal.z - position->z) < 2.f;
}

/* CTF: a carrier riding: out within 6 units of its base (it scores on
foot, with the flag in hand) */
static boolean bot_ride_done(
	struct bot *bot,
	real_point3d const *position)
{
	return objectives.engine == game_engine_ctf && bot->role == _bot_role_carry &&
		horizontal_distance(position, &objectives.base[bot_team(bot)]) < 6.f;
}

/* the share: a role for each living bot of a team (or each bot in
free-for-all), its previous role kept where the case allows (ties: the
lower bot number) */
static void bot_set_role(
	struct bot *bot,
	short role,
	short rank,
	long role_unit)
{
	if (bot->role != role || bot->role_rank != rank || bot->role_unit != role_unit)
	{
		bot->role = role;
		bot->role_rank = rank;
		bot->role_unit = role_unit;
		bot->role_surface = NONE;
		bot->role_pause = 0;
		bot->path_valid = FALSE;
		bot->goal_weapon = NONE;
		bot->keep_timer = 0;
		/* (its own path search going on is for the old goal: dropped) */
		if (bots.search_owner == (short)(bot - bots.bots) + 1)
		{
			bots.search_owner = 0;
			bots.path_cooldown = TICKS_BETWEEN_PATHS;
		}
	}
}

/* the living bot of a team without a role yet nearest a point (one with
that role and rank already first), or NONE */
static short bot_nearest_free(
	short team,
	unsigned long taken,
	short role,
	short rank,
	real_point3d const *point)
{
	short i, best = NONE;
	real best_value = 1e30f;

	for (i = 0; i < bots.created; i++)
	{
		struct bot *bot = &bots.bots[i];
		long unit_index = bot_player_unit(bot);
		real_point3d at;
		real value;

		if ((taken & (1UL << i)) || unit_index == NONE || (team != NONE && bot_team(bot) != team))
			continue;
		value = point ? horizontal_distance(object_get_origin(unit_index, &at), point) : 0.f;
		if (bot->role == role && bot->role_rank == rank)
			value -= 1000.f;
		if (value < best_value)
		{
			best_value = value;
			best = i;
		}
	}
	return best;
}

static short bot_team_members(
	short team)
{
	struct data_iterator iterator;
	struct player_datum *player;
	short count = 0;

	data_iterator_new(&iterator, player_data);
	while ((player = data_iterator_next(&iterator)) != NULL)
	{
		if (player->team_index == team)
			count++;
	}
	return count;
}

/* CTF, for a team: the carrier; a returner (its flag lying where one of
its bots knows); chasers (its flag carried: 1, 2 with 4 bots or more); an
escort (a teammate carries the enemy flag); a defender from 3 members (2
from 6); the rest attack -- or, the enemy flag carried by a teammate, go
with it farther back */
static void bots_share_ctf(
	short team)
{
	unsigned long taken = 0;
	long enemy_carrier = objectives.carrier[1 - team];
	boolean ours = enemy_carrier != NONE && unit_get(enemy_carrier)->unit.player_index != NONE &&
		player_get(unit_get(enemy_carrier)->unit.player_index)->team_index == team;
	short members = bot_team_members(team), living = 0, defenders, chasers, i, b;
	real_point3d carrier_at;

	for (i = 0; i < bots.created; i++)
	{
		struct bot *bot = &bots.bots[i];
		long unit_index = bot_player_unit(bot);

		if (unit_index == NONE || bot_team(bot) != team)
			continue;
		living++;
		if (unit_index == enemy_carrier)
		{
			bot_set_role(bot, _bot_role_carry, 0, NONE);
			taken |= 1UL << i;
		}
	}
	if (objectives.believed[team] == _bot_flag_lying)
	{
		/* (the nearest of those that saw it lying, one returning already
		first) */
		real best_distance = 1e30f;

		b = NONE;
		for (i = 0; i < bots.created; i++)
		{
			struct bot *bot = &bots.bots[i];
			long unit_index = bot_player_unit(bot);
			real_point3d at;
			real d;

			if ((taken & (1UL << i)) || unit_index == NONE || bot_team(bot) != team || !bot_knows_own_flag(bot) ||
				bot->flag_known_unit != NONE)
			{
				continue;
			}
			d = horizontal_distance(object_get_origin(unit_index, &at), &bot->flag_known) -
				(bot->role == _bot_role_return ? 1000.f : 0.f);
			if (d < best_distance)
			{
				best_distance = d;
				b = i;
			}
		}
		if (b != NONE)
		{
			bot_set_role(&bots.bots[b], _bot_role_return, 0, NONE);
			taken |= 1UL << b;
		}
	}
	if (objectives.believed[team] == _bot_flag_taken)
	{
		chasers = living >= 4 ? 2 : 1;
		while (chasers-- > 0 && (b = bot_nearest_free(team, taken, _bot_role_chase, 0, &objectives.base[team])) != NONE)
		{
			bot_set_role(&bots.bots[b], _bot_role_chase, 0, NONE);
			taken |= 1UL << b;
		}
	}
	if (ours)
	{
		object_get_origin(enemy_carrier, &carrier_at);
		if ((b = bot_nearest_free(team, taken, _bot_role_escort, 0, &carrier_at)) != NONE)
		{
			bot_set_role(&bots.bots[b], _bot_role_escort, 0, enemy_carrier);
			taken |= 1UL << b;
		}
	}
	defenders = members >= 6 ? 2 : members >= 3 ? 1 : 0;
	while (defenders-- > 0 && (b = bot_nearest_free(team, taken, _bot_role_defend, 0, &objectives.base[team])) != NONE)
	{
		bot_set_role(&bots.bots[b], _bot_role_defend, 0, NONE);
		taken |= 1UL << b;
	}
	for (i = 0; i < bots.created; i++)
	{
		if ((taken & (1UL << i)) || bot_player_unit(&bots.bots[i]) == NONE || bot_team(&bots.bots[i]) != team)
			continue;
		if (ours)
			bot_set_role(&bots.bots[i], _bot_role_escort, 1, enemy_carrier);
		else
			bot_set_role(&bots.bots[i], _bot_role_attack, 0, NONE);
	}
}

/* Oddball: the holder keeps the ball away; the ball lying free, every bot
goes for it in free-for-all, the 2 nearest of each team in a team game
(the rest near it); the ball held, the holder's teammates go with it and
the others hunt it */
static void bots_share_oddball(
	void)
{
	long holder = objective_carrier(objectives.flag[0]);
	short holder_team = holder != NONE && unit_get(holder)->unit.player_index != NONE ?
		player_get(unit_get(holder)->unit.player_index)->team_index : NONE;
	boolean teams = game_engine_has_teams();
	unsigned long taken = 0;
	short i, team;

	for (i = 0; i < bots.created; i++)
	{
		struct bot *bot = &bots.bots[i];
		long unit_index = bot_player_unit(bot);

		if (unit_index == NONE)
			continue;
		if (unit_index == holder)
			bot_set_role(bot, _bot_role_carry, 0, NONE);
		else if (holder != NONE && teams && bot_team(bot) == holder_team)
			bot_set_role(bot, _bot_role_escort, 0, holder);
		else if (holder != NONE)
			bot_set_role(bot, _bot_role_hunt, 0, NONE);
		else if (objectives.flag[0] == NONE)
			bot_set_role(bot, _bot_role_none, 0, NONE);
		else if (!teams)
			bot_set_role(bot, _bot_role_ball, 0, NONE);
		else
			continue;
		taken |= 1UL << i;
	}
	if (holder != NONE || objectives.flag[0] == NONE || !teams)
		return;
	for (team = 0; team < 2; team++)
	{
		real_point3d ball;
		short n, b;

		item_get_position_even_if_in_inventory(objectives.flag[0], &ball);
		for (n = 0; n < 2 && (b = bot_nearest_free(team, taken, _bot_role_ball, 0, &ball)) != NONE; n++)
		{
			/* (keeping its rank: first those already going for it) */
			bot_set_role(&bots.bots[b], _bot_role_ball, 0, NONE);
			taken |= 1UL << b;
		}
	}
	for (i = 0; i < bots.created; i++)
	{
		if (!(taken & (1UL << i)) && bot_player_unit(&bots.bots[i]) != NONE)
			bot_set_role(&bots.bots[i], _bot_role_ball, 1, NONE);
	}
}

/* the objectives' state, each tick before the bots think: the game type
and its objectives once a game is under way; the flags' or the ball's
hands; the roles shared out once a second, and at once when a flag or the
ball changes hands */
static void objectives_update(
	long now)
{
	boolean changed = FALSE;
	short k, count, i;

	if (!game_engine || !game_in_progress() || !game_engine_running())
		return;
	if (!objectives.ready)
	{
		struct game_variant *variant = game_engine_get_variant();

		objectives.ready = TRUE;
		objectives.engine = game_engine_none;
		objectives.flag[0] = objectives.flag[1] = NONE;
		objectives.carrier[0] = objectives.carrier[1] = NONE;
		switch (variant->game_engine_index)
		{
		case game_engine_ctf:
			/* (both bases on the map, two flags, no flag swapping sides:
			the built-in variant) */
			if (game_engine_has_teams() && variant->game_engine_variant.ctf.single_flag_time <= 0 &&
				!variant->game_engine_variant.ctf.assault)
			{
				short team;

				objectives.engine = game_engine_ctf;
				for (team = 0; team < 2; team++)
				{
					long flag = find_netgame_flag(NULL, 0.f, 0.f, _netgame_flag_ctf_flag, team);

					if (flag == NONE)
						objectives.engine = game_engine_none;
					else
						objectives.base[team] = TAG_BLOCK_GET_ELEMENT(&global_scenario_get()->netgame_flags, flag,
							struct scenario_netgame_flag)->position;
				}
			}
			break;
		case game_engine_king:
			if (king_globals.hill_point_count > 0)
				objectives.engine = game_engine_king;
			break;
		case game_engine_oddball:
			/* (the plain ball: held for time) */
			if (variant->game_engine_variant.oddball.oddball_ball_type == 0)
				objectives.engine = game_engine_oddball;
			break;
		case game_engine_race:
			objectives.engine = game_engine_race;
			break;
		}
	}
	if (objectives.engine == game_engine_none)
		return;
	count = objectives.engine == game_engine_ctf ? 2 : objectives.engine == game_engine_oddball ? 1 : 0;
	for (k = 0; k < count; k++)
	{
		long flag = objectives.flag[k], carrier;
		boolean away;

		/* (a flag or the ball found again when it is gone, a few times a
		second) */
		if (flag == NONE || !object_try_and_get(flag) || !TEST_FLAG(_object_mask_weapon, object_get(flag)->object.type) ||
			!weapon_is_flag(flag))
		{
			struct object_iterator iterator;
			struct object_datum *object;

			objectives.flag[k] = flag = NONE;
			objectives.carrier[k] = NONE;
			objectives.away[k] = FALSE;
			if (now % 15)
				continue;
			object_iterator_new(&iterator, _object_mask_weapon, 0);
			while ((object = object_iterator_next(&iterator)) != NULL && flag == NONE)
			{
				if (weapon_is_flag(iterator.index) && (count == 1 || object->object.owner_team_index == k))
					flag = iterator.index;
			}
			if ((objectives.flag[k] = flag) == NONE)
				continue;
			changed = TRUE;
		}
		carrier = objective_carrier(flag);
		away = TEST_FLAG(weapon_get(flag)->weapon.flags, 6) && objectives.engine == game_engine_ctf;
		if (carrier != objectives.carrier[k] || away != objectives.away[k])
		{
			objectives.carrier[k] = carrier;
			objectives.away[k] = away;
			objectives.changed[k] = now;
			changed = TRUE;
		}
	}
	/* (what each team's bots can know of their own flag: home; taken, as
	the grab from home is announced; lying, or taken again, once one of
	them sees it or its carrier) */
	if (objectives.engine == game_engine_ctf)
	{
		short team;

		for (team = 0; team < 2; team++)
		{
			short was = objectives.believed[team];
			boolean seen_lying = FALSE, seen_carried = FALSE, known_lying = FALSE;

			/* (a bot of the team saw it lying, or saw its carrier, lately; one
		knows where it lies) */
			for (i = 0; i < bots.created; i++)
			{
				struct bot *bot = &bots.bots[i];

				if (bot_team(bot) == team && bot_knows_own_flag(bot) && bot->flag_known_unit == NONE)
					known_lying = TRUE;
				if (bot_team(bot) == team && bot_knows_own_flag(bot) && bot->flag_known_time >= now - OWN_FLAG_SIGHT_TICKS)
				{
					if (bot->flag_known_unit == NONE)
						seen_lying = TRUE;
					else if (bot->flag_known_unit == objectives.carrier[team])
						seen_carried = TRUE;
				}
			}
			if (!objectives.away[team])
				objectives.believed[team] = _bot_flag_home;
			else if (objectives.believed[team] == _bot_flag_home)
			{
				objectives.believed[team] = _bot_flag_taken;
				objectives.announced[team] = now;
			}
			else if (seen_lying)
				objectives.believed[team] = _bot_flag_lying;
			else if (seen_carried)
				objectives.believed[team] = _bot_flag_taken;
			/* (lying, but no bot of the team knows the place any more -- its
			search found nothing: someone picked it up, unseen; the chasers go
			to the enemy base, the carrier's way home) */
			else if (objectives.believed[team] == _bot_flag_lying && !known_lying)
				objectives.believed[team] = _bot_flag_taken;
			if (objectives.believed[team] != was)
			{
				changed = TRUE;
				if (objectives.believed[team] == _bot_flag_home)
					objectives.announced[team] = now;
			}
		}
	}
	if (!changed && now < objectives.next_share)
		return;
	objectives.next_share = now + OBJECTIVE_SHARE_TICKS;
	switch (objectives.engine)
	{
	case game_engine_ctf:
		bots_share_ctf(0);
		bots_share_ctf(1);
		break;
	case game_engine_king:
		for (i = 0; i < bots.created; i++)
			bot_set_role(&bots.bots[i], _bot_role_hill, 0, NONE);
		break;
	case game_engine_oddball:
		bots_share_oddball();
		break;
	case game_engine_race:
		for (i = 0; i < bots.created; i++)
			bot_set_role(&bots.bots[i], _bot_role_race, 0, NONE);
		break;
	}
}

#else
/* (the Slayer module) */
static long bot_hidden_enemy(
	struct bot const *bot)
{
	(void)bot;
	return NONE;
}

#define bot_holds_objective(weapon_index) FALSE
#define bot_objective_target(bot, position) NONE
#define bot_grenade_wish(bot) 1
#define bot_weapon_range(bot) WEAPON_SEARCH_RANGE
#define bot_role_walks(bot, position) FALSE
#define bot_walk_objective(bot, unit, position, in_range, distance, weapon, move, moving, along_path, step) _bot_goal_fight
#define bot_near_pickup(bot, position) FALSE
#define bot_watch_own_flag(bot, position, eye, step) ((void)0)
#define bot_ride_done(bot, position) FALSE
#define objectives_update(now) ((void)0)
#endif
/* a better weapon lying near enough and in sight, or NONE: with two
carried a pickup is a swap that drops the weapon in hand (players.c,
player_handle_weapon_swap), so it must beat that one; with fewer, any
weapon the game would give it (an add, or a fresher copy of its own) */
static long find_better_weapon(
	struct bot *bot,
	struct unit_datum *unit,
	real_point3d const *eye,
	real range)
{
	struct object_iterator iterator;
	struct object_datum *object;
	short carried = 0, worst = 0, i;
	long in_hand = unit_inventory_get_weapon(bot->unit_index, unit->unit.current_weapon_index);
	boolean armed = in_hand != NONE;
	long best = NONE, second = NONE;
	real best_value = 0.f, second_value = 0.f;

	for (i = 0; i < MAXIMUM_WEAPONS_PER_UNIT; i++)
	{
		if (unit_inventory_get_weapon(bot->unit_index, i) != NONE)
			carried++;
	}
	if (carried >= 2 && armed && weapon_can_be_fired(in_hand))
		worst = weapon_score(in_hand);
	object_iterator_new(&iterator, _object_mask_weapon, 0);
	while ((object = object_iterator_next(&iterator)) != NULL)
	{
		long weapon_index = iterator.index;
		short score;
		real distance, value;

		if (object->object.parent_object_index != NONE || weapon_index == bot->given_up_weapon)
			continue;
		score = weapon_score(weapon_index);
		if (score <= worst || !weapon_can_be_fired(weapon_index))
			continue;
		/* (none the game would not give it: a kind it carries, unless the
		one in its hands is older -- units.c, unit_approve_weapon_swap, as
		players.c offers a person a weapon on the ground) */
		if (armed && !unit_approve_weapon_swap(bot->unit_index, weapon_index))
			continue;
		distance = horizontal_distance(&unit->object.position, &object->object.position);
		if (distance > range || fabsf(object->object.position.z - unit->object.position.z) > 2.5f)
			continue;
		value = (real)(score - worst) - distance * 0.25f;
		if (value > best_value)
		{
			second = best;
			second_value = best_value;
			best = weapon_index;
			best_value = value;
		}
		else if (value > second_value)
		{
			second = weapon_index;
			second_value = value;
		}
	}
	/* (a line of sight for the two it wants most, no more) */
	for (i = 0; i < 2; i++)
	{
		long weapon_index = i ? second : best;
		real_point3d point;

		if (weapon_index == NONE)
			break;
		point = object_get(weapon_index)->object.position;
		point.z += 0.15f;
		if (n64_ai_clusters_may_see(bot->unit_index, weapon_index) && line_of_sight(eye, &point, bot->unit_index))
			return weapon_index;
	}
	return NONE;
}

/* ---------- vehicles

A bot drives a vehicle that has no driver. In a team game it also rides
with a teammate (a person or a bot) at the wheel, boarding below 0.5 units a
second, a gunner's seat scored 3.5 more -- as Halo's AI, which joins a friendly
player driving within 10 units (actions.c, action_vehicle.c). In free-for-all
it never rides, it only drives. It never takes a vehicle a person is near or
walking to, nor one an opponent is in (units.c refuses that too). It gets in
as a person does: the action button at the seat the game offers it
(players.c), the vehicle upright and still, as Halo's AI asks (action_
vehicle.c). It drives with a person's stick and facing, which the vehicle
follows (units.c, vehicles.c), steering as Halo's AI does with the vehicle
tag's own fields (actor_moving.c). It gets out when the vehicle is flipped
(then turns it back over, as a person does) or stuck, when its target is out
of the vehicle's reach, or (a rider) when its driver has gone. The kinds it
knows are by the tag's vehicle_type: the Warthogs, the Ghost and the
Scorpion. The Banshee (it flies, and the bots' ways are on the ground) and
turrets it leaves alone */

enum
{
	_bot_vehicle_none = 0,
	_bot_vehicle_jeep, /* a Warthog: a driver, a gunner, a passenger */
	_bot_vehicle_scout, /* the Ghost: its driver fires */
	_bot_vehicle_tank /* the Scorpion: its driver fires, riders on top */
};

enum
{
	_bot_seat_none = 0,
	_bot_seat_driver,
	_bot_seat_gunner,
	_bot_seat_passenger
};

/* the vehicle tag's fields a bot reads: vehicles.c's vehicle_type, and the
AI's steering as actor_moving.c reads it */
struct bot_vehicle_definition
{
	byte __unknown0[0x2F4];
	short vehicle_type;
	byte __unknown2f6[0x3A0 - 0x2F6];
	real ai_steering_max_angle;
	real ai_steering_max_throttle;
};

typedef char n64_bot_vehicle_type_offset[offsetof(struct bot_vehicle_definition, vehicle_type) == 0x2F4 ? 1 : -1];
typedef char n64_bot_vehicle_steering_offset[
	offsetof(struct bot_vehicle_definition, ai_steering_max_angle) == 0x3A0 ? 1 : -1];

/* (units.c's; units.h has not got it, action_vehicle.c declares it too) */
boolean unit_get_seat_entrance_point(
	long unit_index,
	long parent_unit_index,
	short seat_index,
	real_point3d *entrance_point,
	real_point3d *seat_point,
	real_point3d *hint_point);

static struct bot_vehicle_definition *bot_vehicle_definition(
	long vehicle_index)
{
	return (struct bot_vehicle_definition *)tag_get(VEHICLE_DEFINITION_TAG, object_get(vehicle_index)->definition_index);
}

/* the kind of a vehicle, by its tag's vehicle_type (vehicles.c: 0 a tank,
1 a jeep, 4 an alien scout; not the boat, the plane, the alien fighter --
the Banshee -- or a turret) */
static short bot_vehicle_kind(
	long vehicle_index)
{
	struct object_datum *object = vehicle_index != NONE ? object_try_and_get(vehicle_index) : NULL;

	if (!object || object->object.type != _object_type_vehicle)
		return _bot_vehicle_none;
	switch (bot_vehicle_definition(vehicle_index)->vehicle_type)
	{
	case 0:
		return _bot_vehicle_tank;
	case 1:
		return _bot_vehicle_jeep;
	case 4:
		return _bot_vehicle_scout;
	}
	return _bot_vehicle_none;
}

/* a seat's role: the driver's (a Ghost's and a Scorpion's driver fires
too), a gunner's, or a passenger's */
static short bot_seat_role(
	long vehicle_index,
	short seat_index)
{
	struct unit_definition *definition = unit_definition_get(object_get(vehicle_index)->definition_index);
	struct unit_seat *seat;

	if (seat_index < 0 || seat_index >= definition->unit.seats.count)
		return _bot_seat_none;
	seat = TAG_BLOCK_GET_ELEMENT(&definition->unit.seats, seat_index, struct unit_seat);
	if (TEST_FLAG(seat->flags, _unit_seat_driver_bit))
		return _bot_seat_driver;
	return TEST_FLAG(seat->flags, _unit_seat_gunner_bit) ? _bot_seat_gunner : _bot_seat_passenger;
}

/* a unit of a player on the bot's team, in a team game (in free-for-all
everyone else is an opponent) */
static boolean bot_teammate(
	struct bot *bot,
	long unit_index)
{
	struct unit_datum *unit = unit_get(unit_index);

	return game_engine_has_teams() && unit->unit.player_index != NONE &&
		player_get(unit->unit.player_index)->team_index == player_get(bot->player_index)->team_index;
}

/* who is in a vehicle: its driver (NONE without), a bit for each seat
taken, whether an opponent of the bot is in it */
struct bot_riders
{
	long driver;
	unsigned long seats;
	boolean opponent;
};

static void bot_vehicle_riders(
	struct bot *bot,
	long vehicle_index,
	struct bot_riders *riders)
{
	long child = object_get(vehicle_index)->object.first_child_object_index;
	/* (SCREEN CHEAT: the riders of a vehicle the bot is not in, only those it
	notices) */
	boolean unseen = n64_screen_cheat && object_get_ultimate_parent(bot->unit_index) != vehicle_index;

	riders->driver = NONE;
	riders->seats = 0;
	riders->opponent = FALSE;
	while (child != NONE)
	{
		struct object_datum *object = object_get(child);

		if (TEST_FLAG(_object_mask_unit, object->object.type) && child != bot->unit_index &&
			!(unseen && bot_screen_cheat_unnoticed(bot, child, !bot_teammate(bot, child))))
		{
			short seat_index = unit_get(child)->unit.parent_seat_index;

			if (seat_index >= 0 && seat_index < 32)
				riders->seats |= 1UL << seat_index;
			if (bot_seat_role(vehicle_index, seat_index) == _bot_seat_driver)
				riders->driver = child;
			if (!bot_teammate(bot, child))
				riders->opponent = TRUE;
		}
		child = object->object.next_object_index;
	}
}

/* whether a vehicle lies so far over that the game offers its flip in place
of its seats (players.c, player_examine_nearby_vehicle) */
static boolean bot_vehicle_tipped(
	long vehicle_index)
{
	if (bots.tipped == 0.f)
	{
		struct game_globals_player_control const *control = TAG_BLOCK_GET_ELEMENT(
			&scenario_get_game_globals()->player_control, 0, struct game_globals_player_control);

		bots.tipped = cosf(_pi * 0.5f - control->minimum_vehicle_flipping_angle);
	}
	return object_get(vehicle_index)->object.up.k <= bots.tipped;
}

/* a vehicle a bot may get into: one of the kinds it knows, not destroyed,
open to players, standing free, upright (as the game offers its seats) */
static boolean bot_vehicle_usable(
	long vehicle_index)
{
	struct unit_datum *vehicle;

	if (bot_vehicle_kind(vehicle_index) == _bot_vehicle_none)
		return FALSE;
	vehicle = unit_get(vehicle_index);
	return !TEST_FLAG(vehicle->object.damage_flags, _object_dead_bit) &&
		!TEST_FLAG(vehicle->unit.flags, _unit_not_enterable_by_player_bit) &&
		vehicle->object.parent_object_index == NONE &&
		!bot_vehicle_tipped(vehicle_index);
}

/* still: under half a unit a second (Halo's AI: (1/60)^2 a tick,
action_vehicle.c) */
static boolean bot_vehicle_still(
	long vehicle_index)
{
	return magnitude_squared3d(&object_get(vehicle_index)->object.translational_velocity) <
		1.f / (60.f * 60.f);
}

/* whether a vehicle is over with those in it: past 60 degrees, or lying still
where the game offers its flip (it drives over a hill of 45 degrees) */
static boolean bot_vehicle_upset(
	long vehicle_index)
{
	return object_get(vehicle_index)->object.up.k < 0.5f ||
		(bot_vehicle_tipped(vehicle_index) && bot_vehicle_still(vehicle_index));
}

/* whether a person (a player on a controller) on foot is within 4 units of
a vehicle, or within 15 and walking to it: the vehicle is left to them.
walking: only one that walks (out of its own wheel's vehicle, one that was
thrown out with it stands there) */
static boolean bot_vehicle_persons(
	struct bot *bot,
	long vehicle_index,
	boolean walking)
{
	real_point3d const *at = &object_get(vehicle_index)->object.position;
	short local_player_index;

	for (local_player_index = 0; local_player_index < MAXIMUM_LOCAL_PLAYERS; local_player_index++)
	{
		long player_index = local_player_get_player_index(local_player_index);
		long unit_index = player_index != NONE ? player_get(player_index)->unit_index : NONE;
		struct unit_datum *unit;
		real dx, dy, d, vi, vj, speed;

		if (!unit_alive(unit_index))
			continue;
		unit = unit_get(unit_index);
		if (unit->object.parent_object_index != NONE)
			continue;
		/* (SCREEN CHEAT: a person the bot does not notice, none) */
		if (n64_screen_cheat && bot_screen_cheat_unnoticed(bot, unit_index, !bot_teammate(bot, unit_index)))
			continue;
		dx = at->x - unit->object.position.x;
		dy = at->y - unit->object.position.y;
		d = square_root(dx * dx + dy * dy);
		vi = unit->object.translational_velocity.i;
		vj = unit->object.translational_velocity.j;
		speed = square_root(vi * vi + vj * vj);
		if (d < 4.f && (!walking || speed > 1.f / TICKS_PER_SECOND))
			return TRUE;
		/* (over a unit a second -- its velocity is a tick's -- within ~37
		degrees of the way to it) */
		if (d < 15.f && speed > 1.f / TICKS_PER_SECOND && vi * dx + vj * dy > 0.8f * speed * d)
			return TRUE;
	}
	return FALSE;
}

/* whether a bot sits in a vehicle's driver seat now: a seat with the
driver flag, as bot_vehicle_riders reads a vehicle's driver */
static boolean bot_in_driver_seat(
	struct bot const *bot)
{
	long parent = object_get(bot->unit_index)->object.parent_object_index;

	return parent != NONE && object_get(parent)->object.type == _object_type_vehicle &&
		bot_seat_role(parent, unit_get(bot->unit_index)->unit.parent_seat_index) == _bot_seat_driver;
}

/* the bots driving or going to drive, but this one */
static short bot_drivers(
	struct bot *self)
{
	short i, count = 0;

	for (i = 0; i < bots.created; i++)
	{
		struct bot *bot = &bots.bots[i];

		if (bot == self || !unit_alive(bot->unit_index))
			continue;
		/* (one thrown out of a vehicle, or turning one over, keeps its place;
		a defender drives none) */
		if (bot_in_driver_seat(bot) || bot->seat_role == _bot_seat_driver ||
			(bot->flip_vehicle != NONE && bot->role != _bot_role_defend) ||
			(bot->goal_vehicle != NONE && bot->goal_role == _bot_seat_driver))
		{
			count++;
		}
	}
	return count;
}

/* the seat a vehicle's driver sits in, or NONE */
static short bot_driver_seat(
	long vehicle_index)
{
	struct unit_definition *definition = unit_definition_get(object_get(vehicle_index)->definition_index);
	short seat_index;

	for (seat_index = 0; seat_index < definition->unit.seats.count && seat_index < 32; seat_index++)
	{
		if (bot_seat_role(vehicle_index, seat_index) == _bot_seat_driver)
			return seat_index;
	}
	return NONE;
}

/* whether a vehicle has a free seat that is not a driver's */
static boolean bot_rider_seat_free(
	long unit_index,
	long vehicle_index,
	unsigned long taken)
{
	struct unit_definition *definition = unit_definition_get(object_get(vehicle_index)->definition_index);
	short seat_index;

	for (seat_index = 0; seat_index < definition->unit.seats.count && seat_index < 32; seat_index++)
	{
		real_point3d entrance, seat;

		/* (one a biped of the driver's kind could get into: the game's own
		test, as bot_ride_seat makes it) */
		if (!(taken & (1UL << seat_index)) && bot_seat_role(vehicle_index, seat_index) != _bot_seat_driver &&
			unit_get_seat_entrance_point(unit_index, vehicle_index, seat_index, &entrance, &seat, NULL))
		{
			return TRUE;
		}
	}
	return FALSE;
}

/* the seat to ride in a vehicle its teammate drives: a free one that is not
a driver's, by Halo's weight (action_vehicle.c: 10/(d+1), 3.5 more for a
gunner's), or NONE */
static short bot_ride_seat(
	struct bot *bot,
	long vehicle_index,
	unsigned long taken,
	real_point3d const *position)
{
	struct unit_definition *definition = unit_definition_get(object_get(vehicle_index)->definition_index);
	short seat_index, best = NONE;
	real best_weight = 0.f;

	for (seat_index = 0; seat_index < definition->unit.seats.count && seat_index < 32; seat_index++)
	{
		short role = bot_seat_role(vehicle_index, seat_index);
		real_point3d entrance, seat;
		real d, weight;

		if (role == _bot_seat_driver || (taken & (1UL << seat_index)) ||
			!unit_get_seat_entrance_point(bot->unit_index, vehicle_index, seat_index, &entrance, &seat, NULL))
		{
			continue;
		}
		d = MIN(horizontal_distance(position, &entrance), horizontal_distance(position, &seat));
		weight = 10.f / (d + 1.f) + (role == _bot_seat_gunner ? 3.5f : 0.f);
		if (weight > best_weight)
		{
			best_weight = weight;
			best = seat_index;
		}
	}
	return best;
}

/* after a give-up, no seat of that goal's kind (a driver's, or a rider's)
chosen for VEHICLE_RETRY_TICKS of on-foot time: an unreachable seat is not
tried again at once, and a teammate waiting at the wheel can still be ridden
with after a driver goal is given up */
static void bot_pause_vehicle_kind(
	struct bot *bot)
{
	if (bot->goal_role == _bot_seat_driver)
		bot->driver_pause = VEHICLE_RETRY_TICKS;
	else
		bot->rider_pause = VEHICLE_RETRY_TICKS;
}

/* the seats of a vehicle that are not a passenger's (the driver's, a
gunner's): a carrier, which rides only as a passenger, takes none */
static unsigned long bot_unlike_seats(
	long vehicle_index)
{
	struct unit_definition *definition = unit_definition_get(object_get(vehicle_index)->definition_index);
	unsigned long seats = 0;
	short seat_index;

	for (seat_index = 0; seat_index < definition->unit.seats.count && seat_index < 32; seat_index++)
	{
		if (bot_seat_role(vehicle_index, seat_index) != _bot_seat_passenger)
			seats |= 1UL << seat_index;
	}
	return seats;
}

/* whether a vehicle that a bot could drive lies tipped, with nobody at the
wheel */
static boolean bot_vehicle_lies(
	long vehicle_index)
{
	struct unit_datum *vehicle;

	if (bot_vehicle_kind(vehicle_index) == _bot_vehicle_none)
		return FALSE;
	vehicle = unit_get(vehicle_index);
	return !TEST_FLAG(vehicle->object.damage_flags, _object_dead_bit) &&
		!TEST_FLAG(vehicle->unit.flags, _unit_not_enterable_by_player_bit) &&
		vehicle->object.parent_object_index == NONE && vehicle->unit.driver_object_index == NONE &&
		bot_vehicle_tipped(vehicle_index);
}

/* whether another bot is at a vehicle to turn it over */
static boolean bot_flips(
	struct bot *self,
	long vehicle_index)
{
	short i;

	for (i = 0; i < bots.created; i++)
	{
		if (&bots.bots[i] != self && bots.bots[i].flip_vehicle == vehicle_index && unit_alive(bots.bots[i].unit_index))
			return TRUE;
	}
	return FALSE;
}

/* a seat it goes for from now on (none: NONE) */
static void bot_go_for_vehicle(
	struct bot *bot,
	long vehicle_index,
	short seat_index,
	short role)
{
	bot->goal_vehicle = seat_index == NONE ? NONE : vehicle_index;
	bot->goal_seat = seat_index;
	bot->goal_role = role;
	bot->vehicle_ticks = 0;
	bot->door_timer = 0;
	bot->goal_still_ticks = 0;
	bot->goal_best_distance = 1e9f;
}

/* a vehicle to get into, looked for now and then on foot: a teammate's
almost still one first (team games), else the nearest with no driver
(fewer than MAXIMUM_BOT_DRIVERS bots driving) -- in a fight, only a
teammate's (Halo's AI joins a player's vehicle in combat too: actions.c).
One that lies tipped near it is turned over first, by a defender too, which
then stays on foot */
static void find_vehicle(
	struct bot *bot,
	real_point3d const *position,
	boolean fighting)
{
	struct object_iterator iterator;
	struct object_datum *object;
	boolean teams = game_engine_has_teams();
	/* (a kind of seat it gave up a while ago, or a driver's with enough
	bots driving, is not looked for) */
	boolean may_ride = teams && bot->rider_pause <= 0;
	boolean may_drive = bot->driver_pause <= 0 && bot_drivers(bot) < MAXIMUM_BOT_DRIVERS;
	/* (its role's way: a carrier rides only as a passenger; a defender, a
	returner and a bot near its hill walk; a defender and a returner ride
	with nobody) */
	boolean passenger_only = bot->role == _bot_role_carry;
	/* (a defender only turns over a near one that lies tipped) */
	boolean may_turn = bot->role == _bot_role_defend;

	if (bot_role_walks(bot, position))
		may_drive = FALSE;
	if (bot->role == _bot_role_defend || bot->role == _bot_role_return)
		may_ride = FALSE;
	/* (Oddball: the ball's holder keeps away on foot, with no ride) */
	if (bot->role == _bot_role_carry && objectives.engine == game_engine_oddball)
		may_ride = FALSE;
	long best = NONE;
	short best_seat = NONE, best_role = _bot_seat_none;
	real best_value = 1e9f;

	if (fighting || bot->target_visible)
		may_turn = FALSE;
	if (!may_drive && !may_ride && !may_turn)
		return;
	object_iterator_new(&iterator, _object_mask_vehicle, 0);
	while ((object = object_iterator_next(&iterator)) != NULL)
	{
		long vehicle_index = iterator.index;
		struct bot_riders riders;
		short seat_index, role;
		real d, value;

		boolean tipped = (may_drive || may_turn) && !fighting && !bot->target_visible && bot_vehicle_lies(vehicle_index);

		if (vehicle_index == bot->given_up_vehicle || (!tipped && !bot_vehicle_usable(vehicle_index)) ||
			!bot_vehicle_still(vehicle_index))
		{
			continue;
		}
		d = horizontal_distance(position, &object->object.position);
		if (d > VEHICLE_SEARCH_RANGE || fabsf(object->object.position.z - position->z) > 4.f)
			continue;
		bot_vehicle_riders(bot, vehicle_index, &riders);
		/* (one left to a person on foot by it -- its own, turned over just
		now, to one that walks to it -- and not one that lies tipped) */
		if (riders.opponent || (!tipped && bot_vehicle_persons(bot, vehicle_index, vehicle_index == bot->seat_vehicle)))
			continue;
		/* (a seat another bot goes for counts as taken; SCREEN CHEAT: a
		teammate's, as teammates share their plans, or a noticed enemy's) */
		{
			short i;

			for (i = 0; i < bots.created; i++)
			{
				if (&bots.bots[i] != bot && unit_alive(bots.bots[i].unit_index) &&
					bots.bots[i].goal_vehicle == vehicle_index && bots.bots[i].goal_seat >= 0 &&
					bots.bots[i].goal_seat < 32 &&
					!(n64_screen_cheat && !bot_teammate(bot, bots.bots[i].unit_index) &&
					bot_screen_cheat_unnoticed(bot, bots.bots[i].unit_index, TRUE)))
				{
					riders.seats |= 1UL << bots.bots[i].goal_seat;
				}
			}
		}
		if (riders.driver == NONE)
		{
			if (fighting || (!may_drive && !tipped) || (seat_index = bot_driver_seat(vehicle_index)) == NONE ||
				(riders.seats & (1UL << seat_index)))
			{
				continue;
			}
			role = _bot_seat_driver;
			value = d;
			/* (one that lies tipped: turned over first; one bot a vehicle) */
			if (tipped)
			{
				if (d > VEHICLE_FLIP_RANGE || bot_flips(bot, vehicle_index))
					continue;
				value += 8.f;
			}
		}
		else
		{
			/* (a rider only in a team game, with its teammate at the wheel
			and the vehicle almost still, as above) */
			if (!may_ride || d > VEHICLE_RIDE_RANGE ||
				(seat_index = bot_ride_seat(bot, vehicle_index,
					riders.seats | (passenger_only ? bot_unlike_seats(vehicle_index) : 0), position)) == NONE)
			{
				continue;
			}
			role = bot_seat_role(vehicle_index, seat_index);
			value = d - VEHICLE_SEARCH_RANGE;
		}
		if (value < best_value)
		{
			best_value = value;
			best = vehicle_index;
			best_seat = seat_index;
			best_role = role;
		}
	}
	if (best != NONE && best_role == _bot_seat_driver && bot_vehicle_tipped(best))
	{
		bot->flip_vehicle = best;
		bot->flip_timer = VEHICLE_ENTRY_TICKS;
		best = NONE;
	}
	bot_go_for_vehicle(bot, best, best_seat, best_role);
}

/* a vehicle it no longer goes for (or got out of): left alone a while */
static void bot_give_up_vehicle(
	struct bot *bot,
	long vehicle_index)
{
	bot->given_up_vehicle = vehicle_index;
	bot->given_up_vehicle_timer = VEHICLE_GIVE_UP_TICKS;
	if (bot->goal_vehicle == vehicle_index)
		bot->goal_vehicle = NONE;
}

/* on its way to the vehicle it goes for: still to be had (else given up),
the way to its seat's door, and there the action button once the game
offers it that seat (players.c), as it offers it a person: TRUE while it
goes */
static boolean bot_go_to_vehicle(
	struct bot *bot,
	struct player_datum *player,
	real_point3d const *position,
	real_vector2d *move,
	boolean *moving,
	unsigned long *flags,
	short step)
{
	long vehicle_index = bot->goal_vehicle;
	struct bot_riders riders;
	real_point3d entrance, seat;
	real dx, dy, length;
	boolean wanted;

	if (!bot_vehicle_usable(vehicle_index))
	{
		bot->goal_vehicle = NONE;
		return FALSE;
	}
	bot_vehicle_riders(bot, vehicle_index, &riders);
	/* (still to be had: free, with no opponent, nobody's at the wheel to
	drive it -- or its teammate driver's still there and near -- and no
	person coming for it; not tried too long) */
	wanted = !riders.opponent && !(riders.seats & (1UL << bot->goal_seat)) &&
		!bot_vehicle_persons(bot, vehicle_index, vehicle_index == bot->seat_vehicle) &&
		(bot->vehicle_ticks += step) <= VEHICLE_ENTRY_TICKS;
	if (bot->goal_role == _bot_seat_driver)
		wanted = wanted && riders.driver == NONE;
	else
	{
		wanted = wanted && riders.driver != NONE &&
			horizontal_distance(position, &object_get(vehicle_index)->object.position) <= VEHICLE_RIDE_RANGE &&
			magnitude_squared3d(&object_get(vehicle_index)->object.translational_velocity) <
				(2.f / TICKS_PER_SECOND) * (2.f / TICKS_PER_SECOND);
	}
	/* (its door worked out again each half second: a still vehicle's door
	does not move, and the marker search is dear) */
	if (wanted && (bot->door_timer -= step) <= 0)
	{
		wanted = unit_get_seat_entrance_point(bot->unit_index, vehicle_index, bot->goal_seat, &bot->goal_door, &seat, NULL);
		bot->door_timer = 15;
	}
	if (!wanted)
	{
		bot_pause_vehicle_kind(bot);
		bot_give_up_vehicle(bot, vehicle_index);
		return FALSE;
	}
	entrance = bot->goal_door;
	dx = entrance.x - position->x;
	dy = entrance.y - position->y;
	length = square_root(dx * dx + dy * dy);
	/* (no nearer the door by a unit, and no press at it, in VEHICLE_
	PROGRESS_TICKS of its thoughts: given up, and no seat of its kind chosen
	for a while) */
	if (length < bot->goal_best_distance - 1.f)
	{
		bot->goal_best_distance = length;
		bot->goal_still_ticks = 0;
	}
	else if ((bot->goal_still_ticks += step) >= VEHICLE_PROGRESS_TICKS)
	{
		bot_pause_vehicle_kind(bot);
		bot_give_up_vehicle(bot, vehicle_index);
		return FALSE;
	}
	*moving = length > 0.3f;
	{
		/* (from the vehicle's far side, round it first: towards a point off
		its hull between the bot's side and the door's, so that it does not
		walk into the hull) */
		struct object_datum *object = object_get(vehicle_index);
		real_point3d const *center = &object->object.bounding_sphere_center;
		real si = position->x - center->x, sj = position->y - center->y;
		real oi = entrance.x - center->x, oj = entrance.y - center->y;
		real side = square_root(si * si + sj * sj), out = square_root(oi * oi + oj * oj);
		real radius = object->object.bounding_sphere_radius;

		if (side > 0.01f && out > 0.01f && side < radius + 3.f && (si * oi + sj * oj) < 0.5f * side * out)
		{
			real mi = si / side + oi / out, mj = sj / side + oj / out;
			real m = square_root(mi * mi + mj * mj);

			if (m < 0.1f)
			{
				/* (right behind it: round its left) */
				mi = -oj / out;
				mj = oi / out;
				m = 1.f;
			}
			dx = center->x + mi / m * (radius + 0.7f) - position->x;
			dy = center->y + mj / m * (radius + 0.7f) - position->y;
		}
	}
	{
		real way = square_root(dx * dx + dy * dy);

		if (way > 0.01f)
		{
			move->i = dx / way;
			move->j = dy / way;
		}
	}
	if (length < 1.2f)
	{
		if (bot->action_timer > 0)
			bot->action_timer -= step;
		else if (player->action_result == _player_action_result_enter_vehicle &&
			player->action_object_index == vehicle_index && player->action_seat_index == bot->goal_seat &&
			(bot->goal_role == _bot_seat_driver || bot_vehicle_still(vehicle_index)))
		{
			*flags |= FLAG(_unit_control_action_bit);
			bot->action_timer = 20;
			bot->goal_still_ticks = 0;
		}
	}
	return TRUE;
}

/* a vehicle it got out of flipped: turned back over (the action button by
it, as a person does: players.c), a few seconds at most; TRUE while at it */
static boolean bot_flip_vehicle(
	struct bot *bot,
	struct player_datum *player,
	real_point3d const *position,
	real_vector2d *move,
	boolean *moving,
	unsigned long *flags,
	short step)
{
	struct object_datum *object = object_try_and_get(bot->flip_vehicle);
	real dx, dy, length;

	if (!object || object->object.type != _object_type_vehicle ||
		TEST_FLAG(object->object.damage_flags, _object_dead_bit) || (bot->flip_timer -= step) <= 0)
	{
		/* (it does not turn over, caught below a cliff: left alone long) */
		if (object && object->object.type == _object_type_vehicle)
		{
			bot_give_up_vehicle(bot, bot->flip_vehicle);
			bot->given_up_vehicle_timer = 60 * TICKS_PER_SECOND;
		}
		bot->flip_vehicle = NONE;
		return FALSE;
	}
	if (!bot_vehicle_tipped(bot->flip_vehicle))
	{
		/* (over again: its to take once more, at once) */
		if (bot->given_up_vehicle == bot->flip_vehicle)
			bot->given_up_vehicle = NONE;
		bot->vehicle_timer = 0;
		/* (and to its wheel, as long as fewer than MAXIMUM_BOT_DRIVERS drive;
		left to a person who walks to it, and one that it did not drive to a
		person beside it) */
		if (!bot_role_walks(bot, position) && bot_drivers(bot) < MAXIMUM_BOT_DRIVERS &&
			!bot_vehicle_persons(bot, bot->flip_vehicle, bot->seat_vehicle == bot->flip_vehicle))
		{
			bot_go_for_vehicle(bot, bot->flip_vehicle, bot_driver_seat(bot->flip_vehicle), _bot_seat_driver);
		}
		bot->flip_vehicle = NONE;
		return FALSE;
	}
	dx = object->object.position.x - position->x;
	dy = object->object.position.y - position->y;
	length = square_root(dx * dx + dy * dy);
	if (length > 0.01f)
	{
		move->i = dx / length;
		move->j = dy / length;
	}
	*moving = length > 1.5f;
	if (bot->action_timer > 0)
		bot->action_timer -= step;
	else if (player->action_result == _player_action_result_flip_vehicle &&
		player->action_object_index == bot->flip_vehicle)
	{
		*flags |= FLAG(_unit_control_action_bit);
		bot->action_timer = 20;
	}
	return TRUE;
}

/* in a seat: whether it stays (else it gets out). It stays in a driver's
seat, or (in a team game) a rider's, of a kind it knows; it leaves any other
seat it finds itself in (an unknown kind, an invalid seat, a rider's in
free-for-all). The first thought in a seat sets its driving up: a
driver of a Warthog or a Scorpion in a team game waits up to 4 s for a
teammate to ride */
static boolean bot_seat_kept(
	struct bot *bot,
	struct unit_datum *unit,
	long vehicle_index)
{
	/* (the vehicle's kind and the seat's role once, as it sits in that seat
	of that vehicle: neither changes while it sits there) */
	boolean const same_seat = bot->seat_role != _bot_seat_none && vehicle_index == bot->seat_vehicle &&
		unit->unit.parent_seat_index == bot->seat_index;
	short kind = same_seat ? bot->seat_kind : bot_vehicle_kind(vehicle_index);
	short role = same_seat ? bot->seat_role : kind == _bot_vehicle_none ? _bot_seat_none :
		bot_seat_role(vehicle_index, unit->unit.parent_seat_index);
	long gun;

	if (kind == _bot_vehicle_none || role == _bot_seat_none ||
		(role != _bot_seat_driver && !game_engine_has_teams()))
	{
		return FALSE;
	}
	/* (its gun's way of firing, again whenever its gun changes: rockets and
	the Scorpion's cannon pressed, never up close; the Ghost's held, near;
	a chain gun held) */
	gun = unit_inventory_get_weapon(vehicle_index, unit_get(vehicle_index)->unit.current_weapon_index);
	if (!same_seat || gun != bot->seat_weapon)
	{
		bot->seat_weapon = gun;
		bot->seat_gun = (short)(gun == NONE ? NONE : kind == _bot_vehicle_tank ||
			strstr(tag_get_name(object_get(vehicle_index)->definition_index), "rwarthog") ||
			strstr(tag_get_name(object_get(gun)->definition_index), "rocket") ? 2 : kind == _bot_vehicle_scout ? 1 : 0);
	}
	if (!same_seat)
	{
		bot->seat_role = role;
		bot->sight_timer = 0;
		bot->action_timer = 0;
		bot->seat_kind = kind;
		bot->seat_vehicle = vehicle_index;
		bot->seat_index = unit->unit.parent_seat_index;
		bot->goal_vehicle = NONE;
		bot->goal_weapon = NONE;
		bot->upset_ticks = bot->reach_ticks = 0;
		bot->drive_check = TICKS_PER_SECOND;
		bot->drive_path = 0.f;
		bot->drive_stuck = bot->reverse_timer = bot->detour_timer = 0;
		object_get_origin(bot->unit_index, &bot->drive_position);
		bot->circle = (short)(bot_random() & 1 ? 1 : -1);
		bot->wait_ticks = (short)(role == _bot_seat_driver && kind != _bot_vehicle_scout && game_engine_has_teams() ?
			4 * TICKS_PER_SECOND : 0);
		bot->ferry_ticks = 0;
		bot->drive_tries = bot->detour_way = bot->round_side = bot->round_ticks = 0;
		/* (a driver's progress to a point counted from its seat, not from its
		walk to the vehicle) */
		bot->role_best = 1e9f;
		bot->role_still = 0;
	}
	return TRUE;
}

/* a teammate on foot within 10 units, the one a driver waits for */
static boolean bot_teammate_on_foot_near(
	struct bot *bot,
	real_point3d const *position)
{
	struct data_iterator iterator;
	struct player_datum *player;

	data_iterator_new(&iterator, player_data);
	while ((player = data_iterator_next(&iterator)) != NULL)
	{
		if (iterator.datum_index == bot->player_index || !unit_alive(player->unit_index) ||
			!bot_teammate(bot, player->unit_index) ||
			object_get(player->unit_index)->object.parent_object_index != NONE)
		{
			continue;
		}
		/* (SCREEN CHEAT: a teammate it does not notice, none) */
		if (horizontal_distance(position, &object_get(player->unit_index)->object.position) < VEHICLE_RIDE_RANGE &&
			!(n64_screen_cheat && bot_screen_cheat_unnoticed(bot, player->unit_index, FALSE)))
			return TRUE;
	}
	return FALSE;
}

/* a seat change seen on its first thought after it (in, out, or into
another vehicle): nothing carries over from before it -- no walking path or
path search of its own, no walking recovery (a turn, a jump), its movement
measured from here, its sight tested afresh, its action button free */
static void bot_seat_changed(
	struct bot *bot,
	struct unit_datum *unit,
	long vehicle_index)
{
	bot->seen_parent = vehicle_index;
	bot->path_valid = FALSE;
	bot->path_age = 0;
#if BOT_OBJECTIVES
	/* (its progress on a driver's way was to a bend of it) */
	if (bot->drive_way != _bot_drive_way_new && bot->drive_way != _bot_drive_way_over)
	{
		bot->role_best = 1e9f;
		bot->role_still = 0;
	}
	bot->drive_way = _bot_drive_way_new;
	if (bot_road(bot, FALSE))
		bot_road(bot, FALSE)->bot = 0;
#endif
	if (bots.search_owner == (short)(bot - bots.bots) + 1)
	{
		bots.search_owner = 0;
		bots.path_cooldown = TICKS_BETWEEN_PATHS;
	}
	bot->stuck_timer = bot->unstick_timer = bot->jump_timer = 0;
	/* (a side walk or a driver's turn does not go on across a seat change) */
	bot->side_timer = 0;
	bot->stuck_check = 16;
	bot->last_position = unit->object.position;
	bot->sight_timer = 0;
	bot->action_timer = 0;
}

/* ---------- what a driver goes round

Halo's path data and the bots' straight lines know the level alone: a map's
boulders and trees are objects placed on it. Each solid one is read once, as
the game starts, from its collision model where it stands: the circle round
it between the ground and a vehicle's height (a tree's trunk, not its crown).
A driver then goes round these circles and round the vehicles that stand
without a driver, with no ray a tick */

static struct bot_rock bot_circle(
	real x,
	real y,
	real z,
	real radius)
{
	struct bot_rock rock;

	rock.x = (short)(x * ROCK_UNIT);
	rock.y = (short)(y * ROCK_UNIT);
	rock.z = (short)(z * ROCK_UNIT);
	rock.radius = (byte)MIN(radius * ROCK_RADIUS_UNIT + 0.5f, 255.f);
	return rock;
}

/* a solid object's circle on the ground: round the box of its collision
model's edges between 0.1 and 1.2 units above the ground; FALSE for one that a
vehicle drives over (a flag's base) or that stands well above the ground */
static boolean bot_rock_measure(
	long object_index,
	struct bot_rock *rock)
{
	struct collision_model_instance instance;
	struct collision_result collision;
	real_point3d from = object_get(object_index)->object.position;
	real_vector3d down = { 0.f, 0.f, -6.f };
	real low, high, top = -1e9f, x0 = 1e9f, x1 = -1e9f, y0 = 1e9f, y1 = -1e9f;
	real_point3d middle;
	short n;

	if (!collision_model_instance_new(&instance, object_index) || !instance.matrices)
		return FALSE;
	low = from.z;
	from.z += 2.f;
	if (collision_test_vector(FLAG(_collision_test_front_facing_surfaces_bit) | FLAG(_collision_test_structure_bit),
		&from, &down, NONE, &collision))
	{
		low = collision.point.z;
	}
	low += 0.1f;
	high = low + 1.1f;
	for (n = 0; n < instance.model->nodes.count; n++)
	{
		struct collision_node const *node = TAG_BLOCK_GET_ELEMENT(&instance.model->nodes, n, struct collision_node);
		struct collision_bsp const *bsp;
		short shape = node->region_index != NONE ? instance.region_permutation_indices[node->region_index] : NONE;
		long e;

		if (shape == NONE || node->bsps.count <= 0)
			continue;
		bsp = TAG_BLOCK_GET_ELEMENT(&node->bsps, PIN(shape, 0, node->bsps.count - 1), struct collision_bsp);
		for (e = 0; e < bsp->edges.count; e++)
		{
			struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(&bsp->edges, e, struct collision_edge);
			real_point3d p[2];
			short k;

			for (k = 0; k < 2; k++)
			{
				matrix4x3_transform_point(&instance.matrices[n],
					&TAG_BLOCK_GET_ELEMENT(&bsp->vertices, edge->vertex_indices[k], struct collision_vertex)->point, &p[k]);
				top = MAX(top, p[k].z);
			}
			if (MAX(p[0].z, p[1].z) < low || MIN(p[0].z, p[1].z) > high)
				continue;
			for (k = 0; k < 2; k++)
			{
				real z = PIN(p[k].z, low, high);
				real t = z != p[k].z ? (z - p[k].z) / (p[1 - k].z - p[k].z) : 0.f;
				real x = p[k].x + t * (p[1 - k].x - p[k].x), y = p[k].y + t * (p[1 - k].y - p[k].y);

				x0 = MIN(x0, x);
				x1 = MAX(x1, x);
				y0 = MIN(y0, y);
				y1 = MAX(y1, y);
			}
		}
	}
	if (x1 < x0 || top < low + 0.25f)
		return FALSE;
	middle.x = 0.5f * (x0 + x1);
	middle.y = 0.5f * (y0 + y1);
	middle.z = low;
	if (!bot_place_fits(&middle))
		return FALSE;
	*rock = bot_circle(middle.x, middle.y, low, 0.51f * MAX(x1 - x0, y1 - y0));
	return TRUE;
}

/* as the game starts: the circles of the map's scenery */
static void bots_find_rocks(
	void)
{
	struct object_iterator iterator;
	struct bot_rock rock;
	short count = 0;
	unsigned long start = n64_ticks();
	char line[96];

	if (bots.rocks)
		return;
	object_iterator_new(&iterator, _object_mask_scenery, 0);
	while (object_iterator_next(&iterator) != NULL)
		count++;
	if (!count || (bots.rocks = (struct bot_rock *)malloc(count * sizeof(struct bot_rock))) == NULL)
		return;
	count = 0;
	object_iterator_new(&iterator, _object_mask_scenery, 0);
	while (object_iterator_next(&iterator) != NULL)
	{
		short k;

		if (!bot_rock_measure(iterator.index, &rock))
			continue;
		/* (in the order of their places along x: bot_rock_first) */
		for (k = count++; k > 0 && bots.rocks[k - 1].x > rock.x; k--)
			bots.rocks[k] = bots.rocks[k - 1];
		bots.rocks[k] = rock;
		bots.rock_widest = MAX(bots.rock_widest, rock.radius / ROCK_RADIUS_UNIT);
	}
	bots.rock_count = count;
	snprintf(line, sizeof(line), "n64: the bots' rocks: %d, %lu us", bots.rock_count, (n64_ticks() - start) / 375 * 8);
	n64_log(line);
}

/* the first rock whose place along x is not under one */
static short bot_rock_first(
	real x)
{
	short low = 0, high = bots.rock_count, at = (short)PIN(x * ROCK_UNIT, -32000.f, 32000.f);

	while (low < high)
	{
		short middle = (low + high) / 2;

		if (bots.rocks[middle].x < at)
			low = middle + 1;
		else
			high = middle;
	}
	return low;
}

/* the room a vehicle's middle keeps from what it could hit, a Scorpion wider */
static real bot_drive_room(
	long vehicle_index)
{
	return bot_vehicle_kind(vehicle_index) == _bot_vehicle_tank ? DRIVE_ROCK_ROOM + 0.7f : DRIVE_ROCK_ROOM;
}

/* whether a driver slides at a rock: it meets one within 25 ticks on the
line it moves along, which after a sharp turn is not the one its nose is on */
static boolean bot_drive_slides(
	long vehicle_index,
	real_point3d const *position,
	real_vector3d const *velocity)
{
	real speed = square_root(velocity->i * velocity->i + velocity->j * velocity->j);
	real wide = bot_drive_room(vehicle_index), reach = 25.f * speed + wide + bots.rock_widest;
	short i;

	for (i = bot_rock_first(position->x - reach); i < bots.rock_count; i++)
	{
		struct bot_rock const *rock = &bots.rocks[i];
		real dx = rock->x / ROCK_UNIT - position->x, dy = rock->y / ROCK_UNIT - position->y;
		real radius = rock->radius / ROCK_RADIUS_UNIT, along = dx * velocity->i + dy * velocity->j;

		if (dx > reach)
			break;
		if (along > 0.f && along < (25.f * speed + wide + radius) * speed &&
			fabsf(dx * velocity->j - dy * velocity->i) < (radius + 0.7f * wide) * speed &&
			fabsf(rock->z / ROCK_UNIT - position->z) < 4.f)
		{
			return TRUE;
		}
	}
	return FALSE;
}

/* whether a rock lies within a vehicle's room of the straight line between
two places (from itself: a line from a place inside its room out of it) */
static boolean bot_rock_between(
	real_point3d const *from,
	real_point3d const *to,
	real room)
{
	real i = to->x - from->x, j = to->y - from->y, square = i * i + j * j;
	real last = MAX(from->x, to->x) + bots.rock_widest + room;
	short k;

	for (k = bot_rock_first(MIN(from->x, to->x) - bots.rock_widest - room); k < bots.rock_count; k++)
	{
		struct bot_rock const *rock = &bots.rocks[k];
		real dx = rock->x / ROCK_UNIT - from->x, dy = rock->y / ROCK_UNIT - from->y, d, t;

		if (dx + from->x > last)
			break;
		d = rock->radius / ROCK_RADIUS_UNIT + room;
		t = square > 0.0001f ? (dx * i + dy * j) / square : 0.f;
		if (t < 0.f)
		{
			if (square > 0.0001f)
				continue;
			t = 0.f;
		}
		t = MIN(t, 1.f);
		dx -= t * i;
		dy -= t * j;
		if (dx * dx + dy * dy < d * d && fabsf(rock->z / ROCK_UNIT - from->z - t * (to->z - from->z)) < 4.f)
			return TRUE;
	}
	return FALSE;
}

/* the vehicles that stand without a driver, looked for once a second at most */
static void bots_find_parked(
	void)
{
	struct object_iterator iterator;
	struct object_datum *object;
	long now = game_time_get();
	real_point3d drivers[4];
	short count = 0, i;

	if (now - bots.parked_time < TICKS_PER_SECOND && now >= bots.parked_time)
		return;
	bots.parked_time = now;
	bots.parked_count = 0;
	for (i = 0; i < bots.created && count < (short)NUMBEROF(drivers); i++)
	{
		if (unit_alive(bots.bots[i].unit_index) && bot_in_driver_seat(&bots.bots[i]))
			object_get_origin(bots.bots[i].unit_index, &drivers[count++]);
	}
	object_iterator_new(&iterator, _object_mask_vehicle, 0);
	while (bots.parked_count < (short)NUMBEROF(bots.parked) && (object = object_iterator_next(&iterator)) != NULL)
	{
		struct bot_rock *rock = &bots.parked[bots.parked_count];

		if (object->object.parent_object_index != NONE || unit_get(iterator.index)->unit.driver_object_index != NONE ||
			magnitude_squared3d(&object->object.translational_velocity) > 1.f / (30.f * 30.f) ||
			!bot_place_fits(&object->object.bounding_sphere_center))
		{
			continue;
		}
		/* (none is met within the second farther from a driver) */
		for (i = 0; i < count && horizontal_distance(&drivers[i], &object->object.position) > 30.f; i++)
			;
		if (i >= count)
			continue;
		*rock = bot_circle(object->object.bounding_sphere_center.x, object->object.bounding_sphere_center.y,
			object->object.position.z, 0.85f * object->object.bounding_sphere_radius);
		bots.parked_vehicles[bots.parked_count++] = iterator.index;
	}
}

static real bot_turn(
	real angle)
{
	return angle > _pi ? angle - 2.f * _pi : angle < -_pi ? angle + 2.f * _pi : angle;
}

/* a driver's way round what stands before its goal: each circle ahead,
widened by the vehicle's own room, closes the directions that lead into it.
Two rocks side by side with too little room between them close one range
together. It takes the open direction nearest its goal's, on the side it
chose first as long as that is not much longer; rays for a wall and for an
edge beside the rock when it chooses, none on the other ticks. goal: moved to
that direction */
static void bot_drive_round(
	struct bot *bot,
	long vehicle_index,
	real_point3d const *position,
	real_point3d *goal,
	short step)
{
	struct { real x, y, angle, half, near; } closed[8];
	real gi = goal->x - position->x, gj = goal->y - position->y, length = square_root(gi * gi + gj * gj);
	real wanted, turn[2], near = DRIVE_ROCK_AHEAD;
	real wide = bot_drive_room(vehicle_index);
	short px, py, count = 0, i, k, side, last;
	boolean met = FALSE;

	if (bot->round_ticks > 0 && (bot->round_ticks -= step) <= 0)
		bot->round_side = 0;
	if (length < 1.f || !bot_place_fits(position))
		return;
	bots_find_parked();
	px = (short)(position->x * ROCK_UNIT);
	py = (short)(position->y * ROCK_UNIT);
	last = (DRIVE_ROCK_AHEAD + bots.rock_widest + wide) * ROCK_UNIT;
	for (i = bot_rock_first(position->x - last / ROCK_UNIT); i < bots.rock_count + bots.parked_count; i++)
	{
		struct bot_rock const *rock = i < bots.rock_count ? &bots.rocks[i] : &bots.parked[i - bots.rock_count];
		short sx = rock->x - px, sy = rock->y - py;
		real dx, dy, d, room;

		/* (the rocks lie in the order of x: no other is near) */
		if (sx > last && i < bots.rock_count)
		{
			i = bots.rock_count - 1;
			continue;
		}
		if (sx > last || sx < -last || sy > last || sy < -last ||
			(i >= bots.rock_count && bots.parked_vehicles[i - bots.rock_count] == vehicle_index))
		{
			continue;
		}
		dx = sx / ROCK_UNIT;
		dy = sy / ROCK_UNIT;
		d = square_root(dx * dx + dy * dy);
		room = rock->radius / ROCK_RADIUS_UNIT + wide;
		if (d - room > MIN(length, DRIVE_ROCK_AHEAD) || d < 0.01f || fabsf(rock->z / ROCK_UNIT - position->z) > 4.f)
			continue;
		/* (its goal lies in it) */
		if ((gi - dx) * (gi - dx) + (gj - dy) * (gj - dy) < room * room)
			continue;
		/* (whether it lies on the straight line there) */
		met |= dx * gi + dy * gj > 0.f && fabsf(dx * gj - dy * gi) < room * length;
		k = count;
		if (count < (short)NUMBEROF(closed))
			count++;
		else
		{
			/* (the farthest goes) */
			short j;

			for (j = k = 0; j < count; j++)
				if (closed[j].near > closed[k].near)
					k = j;
			if (closed[k].near <= d - room)
				continue;
		}
		closed[k].x = dx;
		closed[k].y = dy;
		closed[k].half = d > room ? room / d : 1.f;
		closed[k].near = d - room;
	}
	if (!met)
		return;
	wanted = atan2f(gj, gi);
	for (k = 0; k < count; k++)
	{
		closed[k].angle = atan2f(closed[k].y, closed[k].x);
		closed[k].half = asinf(closed[k].half);
	}
	for (side = 0; side < 2; side++)
	{
		real sign = side ? 1.f : -1.f, angle = wanted;

		turn[side] = 0.f;
		for (i = 0; i < 2 * count; i++)
		{
			for (k = 0; k < count; k++)
			{
				real off = bot_turn(angle - closed[k].angle);

				if (fabsf(off) < closed[k].half - 0.01f)
				{
					near = MIN(near, closed[k].near);
					turn[side] += closed[k].half - sign * off;
					angle = bot_turn(closed[k].angle + sign * closed[k].half);
					break;
				}
			}
			if (k == count)
				break;
		}
	}
	if (turn[0] == 0.f && turn[1] == 0.f)
		return;
	side = bot->round_side ? bot->round_side > 0 : turn[1] < turn[0];
	if (bot->round_side && turn[side] > turn[1 - side] + 0.7f)
		side = 1 - side;
	/* (a moment ago an edge on both sides) */
	if (!bot->round_side && bot->round_ticks > 0)
		return;
	if (bot->round_side != (side ? 1 : -1))
	{
		short ground = NONE;

		for (i = 0; i < 2; i++, side = 1 - side)
		{
			real angle = wanted + (side ? turn[side] : -turn[side]), reach = MAX(near, 0.f) + 3.f;
			boolean free = turn[side] < 2.2f && bot_way_free(bot, position, 0.f, cosf(angle), sinf(angle), MIN(reach, 8.f));

			if ((free || ground == NONE) && !bot_drive_edge(position, cosf(angle), sinf(angle), reach))
			{
				if (free)
					break;
				ground = side;
			}
		}
		/* (neither is free: the first with ground, a wall there it backs up
		from; an edge on both: straight on, it brakes before the rock) */
		if (i == 2)
		{
			if (ground == NONE)
			{
				bot->round_side = 0;
				bot->round_ticks = 8;
				return;
			}
			side = ground;
		}
	}
	bot->round_side = side ? 1 : -1;
	bot->round_ticks = TICKS_PER_SECOND;
	wanted += side ? turn[side] : -turn[side];
	length = MAX(length, 8.f);
	goal->x = position->x + length * cosf(wanted);
	goal->y = position->y + length * sinf(wanted);
}

#if BOT_OBJECTIVES
/* whether a place of a road lies in a circle that the driver goes round, a
rock's or a parked vehicle's (0.1 more: bot_drive_round counts in ROCK_UNITs) */
static boolean bot_place_covered(
	real_point3d const *place,
	long vehicle_index)
{
	real room = bot_drive_room(vehicle_index) + 0.1f;
	short i;

	for (i = 0; i < bots.parked_count; i++)
	{
		struct bot_rock const *rock = &bots.parked[i];
		real dx = rock->x / ROCK_UNIT - place->x, dy = rock->y / ROCK_UNIT - place->y;
		real d = rock->radius / ROCK_RADIUS_UNIT + room;

		if (bots.parked_vehicles[i] != vehicle_index && dx * dx + dy * dy < d * d && fabsf(rock->z / ROCK_UNIT - place->z) < 4.f)
			return TRUE;
	}
	return bot_rock_between(place, place, room);
}
#endif

/* whether a person (a player on a controller) sits in a vehicle */
static boolean bot_vehicle_person_aboard(
	long vehicle_index)
{
	short local_player_index;

	for (local_player_index = 0; local_player_index < MAXIMUM_LOCAL_PLAYERS; local_player_index++)
	{
		long player_index = local_player_get_player_index(local_player_index);
		long unit_index = player_index != NONE ? player_get(player_index)->unit_index : NONE;

		if (unit_alive(unit_index) && object_get(unit_index)->object.parent_object_index == vehicle_index)
			return TRUE;
	}
	return FALSE;
}

/* a driver that gets nowhere, before a wall: it backs up, its nose turning to
the free way nearest its goal's, goes that way a while and on from there by a
new road; DRIVE_TRIES times from one place, more with a person aboard. FALSE:
tried so often, out */
static boolean bot_drive_again(
	struct bot *bot,
	long vehicle_index,
	real_point3d const *position,
	real_point3d const *goal)
{
	real_vector3d const *nose = &object_get(vehicle_index)->object.forward;
	real i = goal->x - position->x, j = goal->y - position->y, d = square_root(i * i + j * j);
	short last = bot->drive_tries ? bot->detour_way : 0;

	/* (near its goal it walks the rest) */
	if (bot->drive_tries >= (bot_vehicle_person_aboard(vehicle_index) ? DRIVE_TRIES_PERSON : DRIVE_TRIES))
		return FALSE;
#if BOT_OBJECTIVES
	if (bot->drive_point && horizontal_distance(position, &bot->role_point) < DRIVE_TRIES_NEAR &&
		!bot_vehicle_person_aboard(vehicle_index))
	{
		return FALSE;
	}
#endif
	if (!bot->drive_tries++)
		bot->tries_from = *position;
	if (d < 0.01f)
	{
		i = nose->i;
		j = nose->j;
		d = 1.f;
	}
	/* (another one than the last time) */
	bot->detour_way = bot_free_way(bot, position, i / d, j / d, 0.f, 5.f);
	if (last && bot->detour_way == last)
		bot->detour_way = bot_free_way(bot, position, bot_ways[last - 1][0], bot_ways[last - 1][1], 0.f, 5.f);
	/* (something close behind it: hardly back) */
	bot->reverse_timer = bot_way_free(bot, position, 0.f, -nose->i, -nose->j, 3.f) ? 3 * TICKS_PER_SECOND / 2 :
		TICKS_PER_SECOND / 3;
	bot->detour_timer = 0;
	bot->side_timer = 0;
	bot->drive_stuck = 0;
	bot->round_side = bot->round_ticks = 0;
	bot->role_best = 1e9f;
	bot->role_still = 0;
	/* (what stopped it, just ahead: its next road goes round it) */
	bot->avoid = *position;
	bot->avoid.x += 1.5f * nose->i;
	bot->avoid.y += 1.5f * nose->j;
	bot->avoid_ticks = 10 * TICKS_PER_SECOND;
#if BOT_OBJECTIVES
	bot->drive_way = _bot_drive_way_new;
	bot->path_valid = FALSE;
	if (bots.search_owner == (short)(bot - bots.bots) + 1)
	{
		bots.search_owner = 0;
		bots.path_cooldown = TICKS_BETWEEN_PATHS;
	}
#endif
	return TRUE;
}

/* why a driver gets out */
enum
{
	_bot_drive_on = 0,
	_bot_drive_flipped,
	_bot_drive_stuck,
	_bot_drive_out_of_reach,
	_bot_drive_arrived
};

/* a driver's objective (the vehicle step) */
enum
{
	_bot_drive_goal_none = 0, /* its target, as in Slayer */
	_bot_drive_goal_point, /* a point, steered to */
	_bot_drive_goal_wait, /* held still */
	_bot_drive_goal_arrived /* there: out, to walk */
};

#if BOT_OBJECTIVES
/* a driver to a point: straight there, and round what blocks the way (a
ray 8 units ahead at its seat's height; blocked, 1.5 s toward the free way
nearest the point's: round a base, a rock). FALSE when it got no nearer the
point (1 unit) in 3 s of driving: out, to walk */
static boolean bot_drive_waypoint(
	struct bot *bot,
	long vehicle_index,
	real_point3d const *position,
	real_point3d *goal,
	short step)
{
	boolean road = bot->drive_way == _bot_drive_way_on || bot->drive_way == _bot_drive_way_search;
	real d;

	/* (backing up, or on its way off a wall: no count) */
	if (bot->reverse_timer > 0 || bot->detour_timer > 0)
	{
		bot->role_best = 1e9f;
		bot->role_still = 0;
		return TRUE;
	}
	d = horizontal_distance(position, goal);
	if (d < bot->role_best - 1.f)
	{
		bot->role_best = d;
		bot->role_still = 0;
	}
	else if ((bot->role_still += step) >= OBJECTIVE_PROGRESS_TICKS)
	{
		bot->role_still = 0;
		bot->role_best = d;
		return FALSE;
	}
	bot_drive_round(bot, vehicle_index, position, goal, step);
	d = horizontal_distance(position, goal);
	/* (its road leads over free ground) */
	if (road)
	{
		bot->side_timer = 0;
		return TRUE;
	}
	/* (an evasion that comes to an edge ends there) */
	if (bot->side_timer > 0 && bot->side_turn > 0)
	{
		real const *way = bot_ways[bot->side_turn - 1];

		if (bot_way_free(bot, position, 0.f, way[0], way[1], 5.f) && bot_drive_edge(position, way[0], way[1], 5.f))
			bot->side_timer = 0;
	}
	if (bot->side_timer > 0)
		bot->side_timer -= step;
	else if (d > 0.01f && !bot_way_free(bot, position, 0.f, (goal->x - position->x) / d, (goal->y - position->y) / d,
		MIN(d, 8.f)))
	{
		bot->side_turn = bot_free_way(bot, position, (goal->x - position->x) / d, (goal->y - position->y) / d, 0.f, 8.f);
		bot->side_timer = bot->side_turn ? (short)(3 * TICKS_PER_SECOND / 2) : 0;
	}
	if (bot->side_timer > 0 && bot->side_turn > 0)
	{
		goal->x = position->x + 10.f * bot_ways[bot->side_turn - 1][0];
		goal->y = position->y + 10.f * bot_ways[bot->side_turn - 1][1];
	}
	return TRUE;
}

/* whether a place of a way is in a door, a roof less than DRIVE_WAY_ROOF
above its ground: a walker's way leads through doors and the halls behind,
where a vehicle gets caught; a tunnel is higher */
static boolean bot_drive_door(
	real_point3d const *point)
{
	struct collision_result collision;
	real_point3d from = *point;
	real_vector3d up = { 0.f, 0.f, DRIVE_WAY_ROOF - 0.3f };

	from.z += 0.3f;
	return collision_test_vector(FLAG(_collision_test_front_facing_surfaces_bit) | FLAG(_collision_test_structure_bit),
		&from, &up, NONE, &collision);
}

/* what a driver's way over an edge costs besides its length (path.c): dear
where a rock leaves its vehicle no room, over ground so steep that it slides,
and a little on ground beside a wall, so that it keeps to the middle */
static real bot_drive_cost(
	long surface_index,
	real_point3d const *entry_point,
	real distance)
{
	struct structure_bsp const *structure = global_structure_bsp_get();
	struct collision_bsp const *bsp = TAG_BLOCK_GET_ELEMENT(&structure->collision_bsp, 0, struct collision_bsp);
	struct collision_surface const *surface = TAG_BLOCK_GET_ELEMENT(&bsp->surfaces, surface_index, struct collision_surface);
	byte const *pathfinding = (byte const *)structure->pathfinding_surfaces.address;
	real rise = fabsf(TAG_BLOCK_GET_ELEMENT(&bsp->bsp3d.planes, surface->plane_designator & LONG_MAX, real_plane3d)->n.k);
	real cost = rise < 0.75f ? 4.f * distance : rise < 0.84f ? 1.5f * distance : 0.f;
	long e = surface->first_edge_index;
	short n = 0;

	if (bot_rock_between(entry_point, entry_point, bots.drive_room))
		cost += 30.f;
	do
	{
		struct collision_edge const *edge = TAG_BLOCK_GET_ELEMENT(&bsp->edges, e, struct collision_edge);
		short right = edge->surface_indices[1] == surface_index;
		long beside = edge->surface_indices[!right];

		if (beside == NONE || !(pathfinding[beside] & 0x40))
		{
			cost += 0.6f * distance;
			break;
		}
		e = edge->edge_indices[right];
	} while (e != surface->first_edge_index && ++n < MAXIMUM_EDGES_PER_COLLISION_SURFACE);
	return cost;
}

/* the ground under a driver on its road, and its surface or NONE: from where
it was a moment ago over the path data, a ray only when that leads nowhere */
static long bot_road_ground(
	struct bot_road *road,
	real_point3d const *position)
{
	if (road->surface != NONE && horizontal_distance(position, &road->ground) < 6.f)
	{
		struct path_collision_result result;

		if (!structure_test_line2d(global_structure_bsp_get(), FALSE, (real_point2d const *)&road->ground, road->surface,
			(real_point2d const *)position, NONE, &result) && fabsf(result.point.z - position->z) < 3.f)
		{
			road->ground = result.point;
			return road->surface = result.surface_index;
		}
	}
	return road->surface = bot_ground(position, &road->ground);
}

/* a place of a road moved off the walls and edges round it: the walkers' way
leads along them and close round their corners, a cliff's foot is too steep
for wheels. In the middle of a narrow way it stays */
static void bot_road_off_walls(
	struct bot_road *road,
	short k)
{
	struct path_collision_result result;
	real_point3d place;
	real_point2d to;
	real i = 0.f, j = 0.f, d;
	short way;

	bot_road_place(road, k, &place);
	for (way = 0; way < 8; way++)
	{
		to.x = place.x + DRIVE_WALL_ROOM * bot_ways[way][0];
		to.y = place.y + DRIVE_WALL_ROOM * bot_ways[way][1];
		if (structure_test_line2d(global_structure_bsp_get(), FALSE, (real_point2d const *)&place, road->surfaces[k], &to, NONE,
			&result))
		{
			d = DRIVE_WALL_ROOM - horizontal_distance(&place, &result.point);
			i -= d * bot_ways[way][0];
			j -= d * bot_ways[way][1];
		}
	}
	d = square_root(i * i + j * j);
	if (d < 0.2f)
		return;
	d = MIN(d, 1.6f) / d;
	to.x = place.x + d * i;
	to.y = place.y + d * j;
	structure_test_line2d(global_structure_bsp_get(), FALSE, (real_point2d const *)&place, road->surfaces[k], &to, NONE, &result);
	if (result.surface_index == NONE)
		return;
	bot_road_put(road, k, &result.point, result.surface_index);
}

/* how fast the ground ahead of a vehicle lets it drive, of its full speed:
slower before a crest, where it would take off, and on ground that falls to
its side: there it rolls over */
static real bot_drive_pace(
	struct bot_road *road,
	real_point3d const *position,
	real_vector3d const *velocity,
	short step)
{
	struct structure_bsp const *structure = global_structure_bsp_get();
	struct collision_bsp const *bsp = TAG_BLOCK_GET_ELEMENT(&structure->collision_bsp, 0, struct collision_bsp);
	real speed = square_root(velocity->i * velocity->i + velocity->j * velocity->j), i, j, z[3];
	real aside = 0.f, crest, most = DRIVE_FULL_SPEED;
	real_point3d ground;
	real_point2d at;
	long surface;
	short n;

	/* (looked at each 6 ticks: it moves 1.5 units at most) */
	if (road && (road->pace_ticks -= step) > 0)
		return road->pace;
	if (road)
	{
		road->pace_ticks = 6;
		road->pace = 1.f;
	}
	if (speed < 0.08f || !bots_path_state)
		return 1.f;
	surface = road ? bot_road_ground(road, position) : bot_ground(position, &ground);
	if (surface == NONE)
		return 1.f;
	if (road)
		ground = road->ground;
	i = velocity->i / speed;
	j = velocity->j / speed;
	z[0] = ground.z;
	at.x = ground.x;
	at.y = ground.y;
	for (n = 1; n < 3; n++)
	{
		real_point2d next;
		real_plane3d const *plane;
		real side;

		next.x = at.x + 3.f * i;
		next.y = at.y + 3.f * j;
		surface = structure_surface_index_from_point(structure, FALSE, &at, surface, &next);
		/* (a wall or an edge: it stops there) */
		if (surface == NONE || fabsf(next.x - at.x - 3.f * i) + fabsf(next.y - at.y - 3.f * j) > 0.1f)
			break;
		at = next;
		plane = TAG_BLOCK_GET_ELEMENT(&bsp->bsp3d.planes,
			TAG_BLOCK_GET_ELEMENT(&bsp->surfaces, surface, struct collision_surface)->plane_designator & LONG_MAX, real_plane3d);
		if (fabsf(plane->n.k) < 0.1f)
			break;
		z[n] = (plane->d - plane->n.i * at.x - plane->n.j * at.y) / plane->n.k;
		side = fabsf(plane->n.j * i - plane->n.i * j);
		aside = MAX(aside, side);
	}
	/* (it ends there) */
	if (n < 3)
	{
		if (road)
			road->pace = 0.6f;
		return 0.6f;
	}
	/* (a wheel leaves the ground where that bends away faster than the
	vehicle falls: v * v * bend > gravity, 0.0036 a tick) */
	crest = 2.f * z[1] - z[0] - z[2];
	if (crest > 0.3f)
		most = square_root(0.0036f * 9.f / crest) * (aside < 0.15f ? 1.4f : 1.1f);
	if (aside > 0.35f)
		most = MIN(most, 0.12f);
	else if (aside > 0.22f)
		most = MIN(most, 0.17f);
	most = PIN(most / DRIVE_FULL_SPEED, 0.4f, 1.f);
	if (road)
		road->pace = most;
	return most;
}

/* whether the ground of the path data between two places is as wide as a
vehicle: straight over it, with its room on both sides, less at the start,
there where there is ground; whole: all its room, and ground there */
static boolean bot_road_wide(
	real_point3d const *from,
	long from_surface,
	real_point3d const *to,
	long to_surface,
	real room,
	boolean whole)
{
	struct structure_bsp const *structure = global_structure_bsp_get();
	struct path_collision_result result;
	real i = to->x - from->x, j = to->y - from->y, d = square_root(i * i + j * j);
	short side;

	if (d < 0.1f)
		return TRUE;
	if (structure_test_line2d(structure, FALSE, (real_point2d const *)from, from_surface, (real_point2d const *)to, to_surface,
		&result))
	{
		return FALSE;
	}
	for (side = -1; side <= 1; side += 2)
	{
		real near = whole ? room : room - 0.35f, far = whole ? room : room + 0.25f;
		real_point2d a, b, wanted_a, wanted_b;
		long sa, sb;

		a.x = from->x - side * near * j / d;
		a.y = from->y + side * near * i / d;
		b.x = to->x - side * far * j / d;
		b.y = to->y + side * far * i / d;
		wanted_a = a;
		wanted_b = b;
		sa = structure_surface_index_from_point(structure, FALSE, (real_point2d const *)from, from_surface, &a);
		sb = structure_surface_index_from_point(structure, FALSE, (real_point2d const *)to, to_surface, &b);
		/* (moved back to where the ground ends) */
		if (whole && fabsf(a.x - wanted_a.x) + fabsf(a.y - wanted_a.y) + fabsf(b.x - wanted_b.x) + fabsf(b.y - wanted_b.y) > 0.02f)
			return FALSE;
		if (structure_test_line2d(structure, FALSE, sa != NONE ? &a : (real_point2d const *)from,
			sa != NONE ? sa : from_surface, sb != NONE ? &b : (real_point2d const *)to, sb != NONE ? sb : to_surface, &result))
		{
			return FALSE;
		}
	}
	return TRUE;
}

/* whether a vehicle may drive straight from its place to one of its road:
over ground wide enough and past no rock */
static boolean bot_road_open(
	real_point3d const *from,
	long from_surface,
	real_point3d const *to,
	long to_surface,
	real room)
{
	return horizontal_distance(from, to) < 0.1f ||
		(!bot_rock_between(from, to, room) && bot_road_wide(from, from_surface, to, to_surface, room, FALSE));
}

/* whether a vehicle has a place of its road behind it: it is over the line
through it across the road, or has it inside its turning circle at this
speed, where it would go round it */
static boolean bot_road_passed(
	struct bot_road const *road,
	short i,
	real_point3d const *position,
	real_vector3d const *nose,
	real speed)
{
	boolean last = i + 1 >= road->count;
	real circle = DRIVE_TURN_TICKS * speed, x, y, d, ahead, beside;
	real_point3d place, other;

	bot_road_place(road, i, &place);
	x = position->x - place.x;
	y = position->y - place.y;
	/* (the road's direction there: to its next place, at its end from the
	one before) */
	if (!last || i > 0)
	{
		real ti, tj;

		bot_road_place(road, (short)(last ? i - 1 : i + 1), &other);
		ti = last ? place.x - other.x : other.x - place.x;
		tj = last ? place.y - other.y : other.y - place.y;
		if (x * ti + y * tj > 0.f && fabsf(x * tj - y * ti) < DRIVE_PASS_WIDE * square_root(ti * ti + tj * tj))
			return TRUE;
	}
	d = square_root(nose->i * nose->i + nose->j * nose->j);
	if (d < 0.1f)
		return FALSE;
	ahead = (x * nose->i + y * nose->j) / d;
	beside = fabsf(x * nose->j - y * nose->i) / d - circle;
	return ahead * ahead + beside * beside < 0.8f * circle * circle;
}

/* how far a driver still has to its goal: along its road, from there straight */
static real bot_road_left(
	struct bot_road const *road,
	real_point3d const *position,
	real_point3d const *goal)
{
	real_point3d from = *position, to;
	real left = 0.f;
	short i;

	for (i = road->index; i < road->count; i++)
	{
		left += horizontal_distance(&from, bot_road_place(road, i, &to));
		from = to;
	}
	return left + horizontal_distance(&from, goal);
}

/* a driver's road: it follows the walkers' way for the whole drive, through a
map's tunnels too, up to DRIVE_ROAD_NEAR from its goal. One search keeps up to
DRIVE_ROAD_PLACES places, the next goes on from the last while it still has a
few to drive. It steers to the farthest of the next places that it could
drive to in a straight line, past those that it has behind it. A door on the way (a roof under DRIVE_WAY_ROOF)
is gone round if there is another way, else it gets out there.
_bot_drive_goal_point: goal is the next place, or its goal still;
_bot_drive_goal_wait: held still for its first piece; _bot_drive_goal_arrived:
at such a door */
static short bot_drive_road(
	struct bot *bot,
	long vehicle_index,
	real_point3d const *position,
	real_point3d *goal,
	short step)
{
	struct object_datum const *vehicle = object_get(vehicle_index);
	real speed = square_root(magnitude_squared3d(&vehicle->object.translational_velocity));
	struct bot_road *road;
	real_point3d place, next;
	real d;
	long surface;
	short tests;
	boolean lost = FALSE;

	/* (after a fight: on along its road, if the way to it is open; else
	another from here, as for a first piece searched from elsewhere) */
	road = bot_road(bot, FALSE);
	if (road && road->back)
	{
		road->back = FALSE;
		if (road->index >= road->count ? bot->drive_way == _bot_drive_way_on ||
			(bot->drive_way == _bot_drive_way_search && horizontal_distance(position, &bot->drive_end) > DRIVE_WAY_REACH) :
			(bot->drive_way == _bot_drive_way_on || bot->drive_way == _bot_drive_way_search) &&
			(horizontal_distance(position, bot_road_place(road, road->index, &place)) > DRIVE_ROAD_SIGHT ||
			(surface = bot_road_ground(road, position)) == NONE ||
			!bot_road_open(position, surface, &place, road->surfaces[road->index], bot_drive_room(vehicle_index))))
		{
			bot->drive_way = _bot_drive_way_new;
			bot->path_valid = FALSE;
			if (bots.search_owner == (short)(bot - bots.bots) + 1)
			{
				bots.search_owner = 0;
				bots.path_cooldown = TICKS_BETWEEN_PATHS;
			}
		}
	}
	if (bot->drive_way == _bot_drive_way_over)
	{
		/* (now and then another try) */
		if ((bot->drive_way_wait -= step) > 0 || horizontal_distance(position, goal) <= DRIVE_ROAD_NEAR)
			return _bot_drive_goal_point;
		bot->drive_way = _bot_drive_way_new;
	}
	if (bot->drive_way == _bot_drive_way_new)
	{
		if (bot->reverse_timer > 0)
			return _bot_drive_goal_point;
		/* (a goal that near at the start: straight, as between Danger
		Canyon's bases, whose road leads through their halls) */
		road = bot_road(bot, TRUE);
		if (!road || bot->role_surface < 0 || !bots_path_state || !bot_place_fits(position) || !bot_place_fits(goal) ||
			horizontal_distance(position, goal) <= (road->used ? DRIVE_ROAD_NEAR : DRIVE_WAY_FAR))
		{
			bot->drive_way = _bot_drive_way_over;
			bot->drive_way_wait = 3 * TICKS_PER_SECOND;
			return _bot_drive_goal_point;
		}
		road->count = road->index = road->checked = 0;
		road->whole = road->door = road->ends = FALSE;
		road->used = TRUE;
		road->surface = NONE;
		bot->drive_way = _bot_drive_way_search;
		bot->drive_way_wait = DRIVE_WAY_WAIT;
		bot->drive_end = *position;
		bot->path_valid = FALSE;
		if (bot->approach_state == 1)
			bot->approach_state = 0;
	}
	road = bot_road(bot, TRUE);
	if (!road || bot->role_surface < 0)
	{
		bot->drive_way = _bot_drive_way_over;
		return _bot_drive_goal_point;
	}
	/* the next piece, from the road's end on while it drives there */
	if (bot->drive_way == _bot_drive_way_on && !road->whole && road->count - road->index < DRIVE_ROAD_LEFT && road->count > 0)
	{
		bot_road_place(road, road->count - 1, &bot->drive_end);
		bot->drive_way = _bot_drive_way_search;
		bot->drive_way_wait = DRIVE_WAY_WAIT;
		bot->path_valid = FALSE;
	}
	if (bot->drive_way == _bot_drive_way_search)
	{
		if (!bot->path_valid && bot->drive_way_wait > 0)
		{
			plan_path(bot, NONE, &bot->role_ground, bot->role_surface);
			/* (none from where it is: on a base's floor, in the air) */
			lost = bot->drive_way_wait <= 0;
		}
		if (bot->path_valid)
		{
			/* (a straight walk to its goal needs no search) */
			if (bot->path.step_count > 0)
				road->whole = TRUE;
			bot->path_valid = FALSE;
			bot->drive_way = _bot_drive_way_on;
			road->rolls = FALSE;
		}
		else if (bot->drive_way_wait <= 0)
		{
			road->whole = TRUE;
			bot->drive_way = _bot_drive_way_on;
		}
	}
	/* on to the farthest place near that it could drive straight to */
	surface = NONE;
	for (tests = 0; road->index < road->count; )
	{
		bot_road_place(road, road->index, &place);
		d = horizontal_distance(position, &place);
		/* (none that a rock covers, but the last: round that to the next) */
		if (d > DRIVE_WAY_REACH && (road->index + 1 >= road->count || !bot_place_covered(&place, vehicle_index)))
		{
			boolean passed = bot_road_passed(road, road->index, position, &vehicle->object.forward, speed);

			if (tests >= 2 || (road->index + 1 >= road->count && !passed))
				break;
			if (road->index + 1 < road->count)
			{
				bot_road_place(road, road->index + 1, &next);
				if (!passed && horizontal_distance(position, &next) > DRIVE_ROAD_SIGHT)
					break;
				if (!tests++)
				{
					/* (it was not a moment ago) */
					if ((road->look_ticks -= step) > 0)
						break;
					surface = bot_road_ground(road, position);
				}
				if (surface == NONE || !bot_road_open(position, surface, &next, road->surfaces[road->index + 1],
					bot_drive_room(vehicle_index)))
				{
					road->look_ticks = 6;
					break;
				}
			}
		}
		road->index++;
		bot->role_best = 1e9f;
		bot->role_still = 0;
	}
	if (road->index < road->count)
	{
		/* (far off it, as after a fight: afresh from here) */
		if (d > 2.f * DRIVE_ROAD_SIGHT)
		{
			bot->drive_way = _bot_drive_way_new;
			return _bot_drive_goal_point;
		}
		*goal = place;
		/* (its places moved off the walls and looked at for a door, one a
		thought) */
		road->checked = MAX(road->checked, road->index);
		if (road->checked < road->count)
			bot_road_off_walls(road, road->checked);
		if (road->checked < road->count && bot_drive_door(bot_road_place(road, road->checked++, &next)))
		{
			if (!road->door && horizontal_distance(&next, &bot->role_point) > DRIVE_WAY_FAR)
			{
				road->door = TRUE;
				road->count = road->index = road->checked = 0;
				bot->avoid = next;
				bot->avoid_ticks = 20 * TICKS_PER_SECOND;
				bot->drive_end = *position;
				bot->drive_way = _bot_drive_way_search;
				bot->drive_way_wait = DRIVE_WAY_WAIT;
				bot->path_valid = FALSE;
				*goal = bot->role_point;
				return _bot_drive_goal_wait;
			}
			road->count = (short)MAX(road->checked - 1, road->index + 1);
			road->whole = road->ends = TRUE;
		}
		return _bot_drive_goal_point;
	}
	if (bot->drive_way == _bot_drive_way_search && bot->detour_timer <= 0 && (bot->drive_way_wait -= step) > 0)
		return road->rolls ? _bot_drive_goal_point : _bot_drive_goal_wait;
	if (bot->drive_way == _bot_drive_way_search && bot->detour_timer > 0)
		return _bot_drive_goal_point;
	/* (driven, or none found in time) */
	if (road->ends)
		return _bot_drive_goal_arrived;
	bot->drive_way = _bot_drive_way_over;
	bot->drive_way_wait = lost ? TICKS_PER_SECOND / 2 : 6 * TICKS_PER_SECOND;
	bot->role_best = 1e9f;
	bot->role_still = 0;
	return _bot_drive_goal_point;
}

/* a driver in a fight: after it on along its road (bot_drive_road looks at the
way to it, and whether a search still leads from where it is), else a new one
from where it is then */
static void bot_drive_fights(
	struct bot *bot)
{
	struct bot_road *road = bot_road(bot, FALSE);

	if (road && (bot->drive_way == _bot_drive_way_on || bot->drive_way == _bot_drive_way_search))
		road->back = TRUE;
	else if (bot->drive_way == _bot_drive_way_over || bot->drive_way == _bot_drive_way_on)
		bot->drive_way = _bot_drive_way_new;
}

/* a driver's goal, looked at for another one than its road leads to: the next
checkpoint, its base with the carrier aboard, a carrier on its way, a moved
hill. The road goes on to that one from a few places ahead, the wait without a
road is over, and its drive's end is counted afresh */
static void bot_drive_goal(
	struct bot *bot,
	struct bot_road *road,
	real_point3d const *position,
	real_point3d const *goal)
{
	real moved = horizontal_distance(&road->goal, goal);
	short left = (short)(road->count - road->index);

	if (road->least > 0.f && moved <= DRIVE_GOAL_ROOM(position, goal))
		return;
	road->goal = *goal;
	road->least = 1e9f;
	road->late = 0;
	if (bot->drive_way == _bot_drive_way_new)
		return;
	/* (its own search going on: for the old one) */
	if (bot->drive_way == _bot_drive_way_search && bots.search_owner == (short)(bot - bots.bots) + 1)
	{
		bots.search_owner = 0;
		bots.path_cooldown = TICKS_BETWEEN_PATHS;
	}
	bot->path_valid = FALSE;
	if (bot->drive_way != _bot_drive_way_over && left > 0)
	{
		road->count = (short)(road->index + MIN(left, DRIVE_ROAD_LEFT - 1));
		road->checked = MIN(road->checked, road->count);
		road->whole = road->door = road->ends = FALSE;
		bot->drive_way = _bot_drive_way_on;
	}
	else
	{
		road->rolls = TRUE;
		bot->drive_way = _bot_drive_way_new;
	}
}

/* a driver to a point: by its road (bot_drive_road), then straight; no nearer
in 3 s: back and another way (bot_drive_again); when that is of no more use,
or its whole way there got no shorter in DRIVE_LATE, out, and that vehicle
left a while, as #72 leaves a stuck one */
static short bot_drive_to(
	struct bot *bot,
	long vehicle_index,
	real_point3d const *position,
	real_point3d *goal,
	short step)
{
	struct bot_road *road = bot_road(bot, TRUE);
	boolean late = FALSE;
	short way;

	/* (another role: no wait for a road) */
	if (bot->role_surface == NONE && bot->drive_way == _bot_drive_way_over)
		bot->drive_way_wait = 0;
	/* (a new point: its progress counted afresh) */
	bot_goal_ground(bot, goal);
	if (road)
		bot_drive_goal(bot, road, position, goal);
	way = bot_drive_road(bot, vehicle_index, position, goal, step);
	if (way != _bot_drive_goal_point)
		return way;
	/* (the way left, once a second) */
	if (road && (road->late += step) % TICKS_PER_SECOND < step)
	{
		real left = bot_road_left(road, position, &bot->role_point);

		if (left < road->least - 5.f)
		{
			road->least = left;
			road->late = 0;
		}
		else
			late = road->late >= (bot_vehicle_person_aboard(vehicle_index) ? DRIVE_LATE_PERSON : DRIVE_LATE);
	}
	if (!late && (bot_drive_waypoint(bot, vehicle_index, position, goal, step) ||
		bot_drive_again(bot, vehicle_index, position, goal)))
	{
		return _bot_drive_goal_point;
	}
	bot->given_up_vehicle = vehicle_index;
	bot->given_up_vehicle_timer = VEHICLE_GIVE_UP_TICKS;
	return _bot_drive_goal_arrived;
}

/* what a driver drives to in a game with objectives: CTF, a teammate
carrying the enemy flag aboard: to its base, held still there for it to
get out; a teammate carrying it on foot within its ride range (10 units)
with a passenger's seat free: held still up to 5 s for it to board; else,
no target in sight within 18 units: its role's point -- there (within 8
units) out to walk to it, but a racer drives on to its next checkpoint
unless it stands over 1 unit higher within 20 units. An escort drives to
the carrier, waits for it to board (after #72's wait, 5 s in that seat),
then gets out; carriers, defenders and returners leave a driver's seat
(the caller); a hunter, a target in sight within 18 units, or no point:
as in Slayer */
static short bot_drive_objective(
	struct bot *bot,
	long vehicle_index,
	real_point3d const *position,
	real distance,
	real_point3d *goal,
	short step)
{
	short team;

	if (objectives.engine == game_engine_none || bot->role == _bot_role_none)
		return _bot_drive_goal_none;
	team = bot_team(bot);
	if (objectives.engine == game_engine_ctf)
	{
		long child = object_get(vehicle_index)->object.first_child_object_index;
		long carrier = objectives.carrier[1 - team];
		boolean near = FALSE;
		real_point3d at;

		for (; child != NONE; child = object_get(child)->object.next_object_index)
		{
			if (child != bot->unit_index && TEST_FLAG(_object_mask_unit, object_get(child)->object.type) &&
				child == carrier && bot_teammate(bot, child))
			{
				*goal = objectives.base[team];
				return horizontal_distance(position, goal) < 4.f ? _bot_drive_goal_wait :
					bot_drive_to(bot, vehicle_index, position, goal, step);
			}
		}
		if (bot->role != _bot_role_escort && carrier != NONE && bot_teammate(bot, carrier) &&
			object_get(carrier)->object.parent_object_index == NONE &&
			horizontal_distance(position, object_get_origin(carrier, &at)) < VEHICLE_RIDE_RANGE)
		{
			struct bot_riders riders;

			bot_vehicle_riders(bot, vehicle_index, &riders);
			near = bot_rider_seat_free(carrier, vehicle_index, riders.seats | bot_unlike_seats(vehicle_index));
		}
		/* (an escort keeps its own count, below) */
		if (bot->role != _bot_role_escort)
		{
			if (!near)
				bot->ferry_ticks = 0;
			else
			{
				if (bot->ferry_ticks == 0)
					bot->ferry_ticks = 5 * TICKS_PER_SECOND;
				else if (bot->ferry_ticks > 0 && (bot->ferry_ticks -= step) <= 0)
					bot->ferry_ticks = -1;
				if (bot->ferry_ticks > 0)
					return _bot_drive_goal_wait;
			}
		}
	}
	/* (an escort: to the one it goes with; within 8 units, held still for it
	to board, 5 s in this seat after #72's wait, then out, to go with it on
	foot) */
	if (bot->role == _bot_role_escort && unit_alive(bot->role_unit) && !(bot->target_visible && distance < 18.f))
	{
		object_get_origin(bot->role_unit, goal);
		/* (5 s of waiting in all, in this seat: then out, near or not) */
		if (bot->ferry_ticks < 0)
			return _bot_drive_goal_arrived;
		if (horizontal_distance(position, goal) >= 8.f)
			return bot_drive_to(bot, vehicle_index, position, goal, step);
		/* (Oddball: the ball's holder takes no ride, so no wait for it) */
		if (objectives.engine == game_engine_oddball)
			return _bot_drive_goal_arrived;
		if (bot->ferry_ticks == 0)
			bot->ferry_ticks = 5 * TICKS_PER_SECOND;
		else if ((bot->ferry_ticks -= step) <= 0)
			bot->ferry_ticks = -1;
		return bot->ferry_ticks > 0 ? _bot_drive_goal_wait : _bot_drive_goal_arrived;
	}
	if ((bot->target_visible && distance < 18.f && bot->role != _bot_role_race) || !bot_role_point(bot, position, goal))
		return _bot_drive_goal_none;
	switch (bot->role)
	{
	case _bot_role_race:
		/* (a checkpoint up on something, within 20 units: out, to climb to
		it on foot) */
		if (horizontal_distance(position, goal) < 20.f && goal->z - position->z > 1.f)
			return _bot_drive_goal_arrived;
		break;
	case _bot_role_attack:
	case _bot_role_return:
	case _bot_role_chase:
	case _bot_role_ball:
	case _bot_role_hill:
		if (horizontal_distance(position, goal) < 8.f)
			return _bot_drive_goal_arrived;
		break;
	default:
		return _bot_drive_goal_none;
	}
	return bot_drive_to(bot, vehicle_index, position, goal, step);
}
#else
#define bot_drive_objective(bot, vehicle_index, position, distance, goal, step) _bot_drive_goal_none
#endif

/* a driver's stick and facing (the vehicle turns to its driver's facing:
units.c, vehicles.c). Its goal is its target: a Warthog with no gunner
drives at it (to run it over), with a gunner circles it some 10 units off; a
Ghost or a Scorpion turns to its aim (facing, in), closes in until it sees
its target in its gun's range, and there a Ghost strafes and a Scorpion goes
to and fro. Steering as Halo's AI (actor_moving.c): the way
to the goal at most three times as far round, at most the tag's
ai_steering_max_angle off the nose, at the tag's ai_steering_max_throttle.
Stuck (under a unit in a second, twice running): back and another way
(bot_drive_again); its tries used up, flipped a second, or its target out of
reach (beside it with the vehicle stopped, or well above it) a second: out
(the reason) */
static short bot_drive(
	struct bot *bot,
	long vehicle_index,
	short kind,
	real_point3d const *position,
	real distance,
	struct bot_weapon const *weapon,
	real *forward,
	real *strafe,
	real_vector3d *facing,
	boolean *detoured,
	short step)
{
	struct unit_datum *vehicle = unit_get(vehicle_index);
	struct bot_vehicle_definition *definition = bot_vehicle_definition(vehicle_index);
	real throttle = definition->ai_steering_max_throttle > 0.f ? MIN(definition->ai_steering_max_throttle, 1.f) : 1.f;
	real speed_squared = magnitude_squared3d(&vehicle->object.translational_velocity);
	boolean target = bot->target_unit != NONE && unit_alive(bot->target_unit);
	boolean gunner = FALSE, reversing, dodging = FALSE;
	real_point3d goal;

	*forward = *strafe = 0.f;
	*detoured = FALSE;
	/* (a drive to a point after a thought that drove to none -- a fight, a
	wait: its progress counted afresh) */
	if (!bot->drive_point)
	{
		bot->role_best = 1e9f;
		bot->role_still = 0;
	}
	bot->drive_point = FALSE;
	if (bot_vehicle_upset(vehicle_index))
	{
		bot->reach_ticks = bot->drive_stuck = 0;
		if ((bot->upset_ticks += step) >= TICKS_PER_SECOND)
			return _bot_drive_flipped;
		return _bot_drive_on;
	}
	bot->upset_ticks = 0;
	/* (its tries used up: out, until it is) */
	if (bot->drive_tries > DRIVE_TRIES_PERSON)
		return _bot_drive_stuck;
	if (bot->drive_tries && bot->reverse_timer <= 0 &&
		horizontal_distance(position, &bot->tries_from) > DRIVE_TRIES_DISTANCE)
	{
		bot->drive_tries = 0;
	}
	if (kind == _bot_vehicle_jeep)
	{
		struct bot_riders riders;
		short seat_index;

		bot_vehicle_riders(bot, vehicle_index, &riders);
		for (seat_index = 0; seat_index < 32 && !gunner; seat_index++)
			gunner = (riders.seats & (1UL << seat_index)) && bot_seat_role(vehicle_index, seat_index) == _bot_seat_gunner;
	}
	/* waiting for a teammate to ride (team games, a while after getting in) */
	if (bot->wait_ticks > 0)
	{
		struct bot_riders riders;

		bot->wait_ticks -= step;
		bot_vehicle_riders(bot, vehicle_index, &riders);
		if (bot_rider_seat_free(bot->unit_index, vehicle_index, riders.seats) && bot_teammate_on_foot_near(bot, position) &&
			!(bot->target_visible && distance < 10.f))
		{
			if (kind == _bot_vehicle_jeep)
				*facing = vehicle->object.forward;
			bot->reach_ticks = bot->drive_stuck = 0;
			return _bot_drive_on;
		}
		bot->wait_ticks = 0;
	}
	/* an objective of its role to drive to (bot_drive_objective): the
	Warthog's steering, whatever the vehicle, and no reach test */
	switch (bot_drive_objective(bot, vehicle_index, position, distance, &goal, step))
	{
	case _bot_drive_goal_arrived:
		return _bot_drive_arrived;
	case _bot_drive_goal_wait:
		bot->reach_ticks = bot->drive_stuck = 0;
		*facing = vehicle->object.forward;
		return _bot_drive_on;
	case _bot_drive_goal_point:
		bot->drive_point = TRUE;
		break;
	}
	if (!target && !bot->drive_point)
	{
		bot->reach_ticks = bot->drive_stuck = 0;
		if (kind == _bot_vehicle_jeep)
			*facing = vehicle->object.forward;
		return _bot_drive_on;
	}
	if (!bot->drive_point)
	{
		object_get_origin(bot->target_unit, &goal);
#if BOT_OBJECTIVES
		bot_drive_fights(bot);
#endif
		if (kind == _bot_vehicle_jeep && bot->reverse_timer <= 0 && bot->detour_timer <= 0)
			bot_drive_round(bot, vehicle_index, position, &goal, step);
	}
	/* its target out of the vehicle's reach a second: beside it with the
	vehicle stopped (a Warthog that cannot run it over), or above it on a
	ledge (on a base, up a cliff) */
	if (!bot->drive_point &&
		((kind == _bot_vehicle_jeep && !gunner && distance < 4.f && speed_squared < 1.f / (30.f * 30.f)) ||
		(distance < 8.f && goal.z - position->z > 2.5f)))
	{
		if ((bot->reach_ticks += step) >= TICKS_PER_SECOND)
			return _bot_drive_out_of_reach;
	}
	else
		bot->reach_ticks = 0;
	if (kind == _bot_vehicle_jeep || bot->drive_point)
	{
		real gi = goal.x - position->x, gj = goal.y - position->y;
		real ni = vehicle->object.forward.i, nj = vehicle->object.forward.j;
		real goal_length = square_root(gi * gi + gj * gj), nose_length = square_root(ni * ni + nj * nj);
		real angle, steer;

		/* (with a gunner, a point some 10 units to the target's side: it
		goes round it) */
		if (gunner && !bot->drive_point && goal_length > 0.01f && goal_length < 18.f)
		{
			goal.x -= gj / goal_length * 10.f * bot->circle;
			goal.y += gi / goal_length * 10.f * bot->circle;
			gi = goal.x - position->x;
			gj = goal.y - position->y;
			goal_length = square_root(gi * gi + gj * gj);
		}
		if (goal_length < 0.01f || nose_length < 0.01f)
		{
			*facing = vehicle->object.forward;
			return _bot_drive_on;
		}
		gi /= goal_length;
		gj /= goal_length;
		ni /= nose_length;
		nj /= nose_length;
		angle = atan2f(ni * gj - nj * gi, ni * gi + nj * gj);
		steer = fabsf(angle);
		if (definition->ai_steering_max_angle > 0.f)
			steer = MIN(steer * 3.f, definition->ai_steering_max_angle);
		if (angle < 0.f)
			steer = -steer;
		facing->i = ni * cosf(steer) - nj * sinf(steer);
		facing->j = ni * sinf(steer) + nj * cosf(steer);
		facing->k = 0.f;
		*forward = throttle;
		/* (before a turn slower: at its full speed a vehicle slides, and near
		its point it circles it) */
		if (fabsf(angle) > 1.f)
			*forward = 0.5f * throttle;
		else if (fabsf(angle) > 0.5f)
			*forward = 0.75f * throttle;
#if BOT_OBJECTIVES
		if (bot->drive_point && kind != _bot_vehicle_tank)
		{
			real pace = bot_drive_pace(bot_road(bot, FALSE), position, &vehicle->object.translational_velocity, step);

			*forward = MIN(*forward, pace);
			/* (much too fast for the ground ahead: it would roll on for a
			second and more, so the brake) */
			if (pace < 0.99f && speed_squared > 1.7f * pace * pace * DRIVE_FULL_SPEED * DRIVE_FULL_SPEED)
				*forward = -0.5f * throttle;
		}
#endif
		/* (it slides at a rock: the brake) */
		if (*forward > 0.f && speed_squared > 0.1f * 0.1f &&
			bot_drive_slides(vehicle_index, position, &vehicle->object.translational_velocity))
		{
			*forward = -throttle;
		}
#if BOT_OBJECTIVES
		/* (to its goal slowly: a base's wall, a flag's stand) */
		if (bot->drive_point && horizontal_distance(position, &bot->role_point) < 14.f)
			*forward = MIN(*forward, 0.5f);
#endif
	}
	else
	{
		/* (its aim steers it: closer to its gun's range, back when too close,
		a Ghost strafing there, a Scorpion going to and fro; to a target out
		of sight on until it sees it: held at that range behind a hill it
		would stand there for good) */
		if (distance > weapon->far_range || !bot->target_visible)
			*forward = throttle;
		else if (distance < weapon->near_range)
			*forward = -0.6f * throttle;
		else
		{
			if ((bot->strafe_timer -= step) <= 0)
			{
				bot->strafe_timer = (short)(20 + bot_random() % 45);
				bot->strafe_direction = (short)(bot_random() & 1 ? 1 : -1);
				if (kind == _bot_vehicle_tank)
					bot->strafe_timer *= 2;
			}
			dodging = kind == _bot_vehicle_tank;
			if (dodging)
				*forward = 0.8f * throttle * bot->strafe_direction;
			else
				*strafe = 0.8f * bot->strafe_direction;
		}
	}
	/* stuck: backing up a while, its nose to the free way that bot_drive_again
	picked (vehicles.c turns the wheels round when it goes backwards), then
	1.5 s along that way, round what stopped it -- the phase taken once,
	before its timers count down: it decides the stick, the stuck check and
	(bot_drive's caller) the facing */
	reversing = bot->reverse_timer > 0;
	*detoured = !reversing && bot->detour_timer > 0;
	if (reversing)
	{
		if ((bot->reverse_timer -= step) <= 0)
			bot->detour_timer = 45;
		*forward = -throttle;
		*strafe = 0.f;
		/* (its nose to the free way as it backs up) */
		if (bot->detour_way)
		{
			facing->i = bot_ways[bot->detour_way - 1][0];
			facing->j = bot_ways[bot->detour_way - 1][1];
			facing->k = 0.f;
		}
	}
	else if (*detoured)
	{
		bot->detour_timer -= step;
		if (bot->detour_way)
		{
			facing->i = bot_ways[bot->detour_way - 1][0];
			facing->j = bot_ways[bot->detour_way - 1][1];
			facing->k = 0.f;
		}
		*forward = throttle;
		*strafe = 0.f;
		dodging = FALSE;
	}
	/* (rolling over as it climbs what stopped it: back at once) */
	if (bot->drive_point && !reversing && !*detoured && *forward > 0.3f && vehicle->object.up.k < 0.8f &&
		speed_squared < 0.07f * 0.07f && bot_drive_again(bot, vehicle_index, position, &goal))
	{
		return _bot_drive_on;
	}
	bot->drive_path += square_root(vehicle->object.translational_velocity.i * vehicle->object.translational_velocity.i +
		vehicle->object.translational_velocity.j * vehicle->object.translational_velocity.j) * step;
	if ((bot->drive_check -= step) <= 0)
	{
		real moved = horizontal_distance(position, &bot->drive_position);
		real path = bot->drive_path;

		bot->drive_check = TICKS_PER_SECOND;
		bot->drive_position = *position;
		bot->drive_path = 0.f;
		/* (one that picks up speed, slowly on ice, is not) */
		if (!reversing && moved < 1.f && speed_squared < MAX(0.0004f, 0.0019f * moved * moved) &&
			(dodging || fabsf(*strafe) > 0.3f ? path < DRIVE_STRAFE_BLOCK :
			fabsf(*forward) > 0.3f))
		{
			if (++bot->drive_stuck >= 2)
			{
				bot->drive_stuck = 0;
				if (bot_drive_again(bot, vehicle_index, position, &goal))
					return _bot_drive_on;
				bot->drive_tries = DRIVE_TRIES_PERSON + 1;
				return _bot_drive_stuck;
			}
		}
		else
			bot->drive_stuck = 0;
	}
	return _bot_drive_on;
}

/* a bot out of a vehicle that lies tipped: it turns it over. One bot a
vehicle, its driver before the others that sat in it; longer with a person
beside it, thrown out with it */
static void bot_turns_over(
	struct bot *bot,
	long vehicle_index,
	boolean driver)
{
	short i;

	if (bot->flip_vehicle == vehicle_index)
		return;
	for (i = 0; i < bots.created; i++)
	{
		struct bot *other = &bots.bots[i];

		if (other == bot || !unit_alive(other->unit_index))
			continue;
		if (driver && other->flip_vehicle == vehicle_index)
			other->flip_vehicle = NONE;
		else if (!driver && (other->flip_vehicle == vehicle_index ||
			(other->seat_role == _bot_seat_driver && other->seat_vehicle == vehicle_index)))
		{
			return;
		}
	}
	bot->flip_vehicle = vehicle_index;
	bot->flip_timer = (short)(bot_vehicle_person_aboard(vehicle_index) || bot_vehicle_persons(bot, vehicle_index, FALSE) ?
		VEHICLE_ENTRY_TICKS : 4 * TICKS_PER_SECOND);
}

/* out of its vehicle (the action button, once a second until it is out:
its count runs on every thought in a seat, think), which it leaves alone a
while; one flipped it turns back over once out */
static void bot_leave_vehicle(
	struct bot *bot,
	long vehicle_index,
	boolean flipped,
	unsigned long *flags)
{
	if (bot->action_timer <= 0)
	{
		*flags |= FLAG(_unit_control_action_bit);
		bot->action_timer = TICKS_PER_SECOND;
	}
	bot_give_up_vehicle(bot, vehicle_index);
	if (flipped)
		bot_turns_over(bot, vehicle_index, bot->seat_role == _bot_seat_driver);
}

/* another target: a new way; in a seat the way is a driver's, not to it */
static void bot_drop_way(
	struct bot *bot,
	long vehicle_index)
{
	if (vehicle_index == NONE)
		bot->path_valid = FALSE;
}

/* the bot's action for a tick: it thinks every step ticks (its timers
count by it) */
/* Reset exactly once for a new native unit, keeping its match profile. */
static void bot_begin_life(
	struct bot *bot,
	struct player_datum *player,
	struct unit_datum *unit)
{
	/* a new life: a fresh state */
	if (bot->unit_index != player->unit_index)
	{
		long player_index = bot->player_index;
		short ghost_profile = bot->ghost_profile;
		/* (its role, but a carrier's, and what it knew of its own flag;
		SCREEN CHEAT's, to look for an enemy it does not notice) */
		short role = n64_screen_cheat ? _bot_role_roam : bot->role == _bot_role_carry ? _bot_role_none : bot->role;
		short role_rank = bot->role_rank;
		long role_unit = bot->role_unit, flag_known_time = bot->flag_known_time, flag_known_unit = bot->flag_known_unit;
		real_point3d flag_known = bot->flag_known;

		csmemset(bot, 0, sizeof(*bot));
		bot->ghost_profile = ghost_profile;
		bot->role = role;
		bot->role_rank = role_rank;
		bot->role_unit = role_unit;
		bot->role_surface = NONE;
		bot->flag_known = flag_known;
		bot->flag_known_time = flag_known_time;
		bot->flag_known_unit = flag_known_unit;
		objectives.next_share = 0;
		bot->player_index = player_index;
		bot->unit_index = player->unit_index;
		bot->target_unit = NONE;
		bot->goal_weapon = NONE;
		bot->given_up_weapon = NONE;
		bot->goal_vehicle = NONE;
		bot->given_up_vehicle = NONE;
		bot->flip_vehicle = NONE;
		bot->seen_parent = NONE;
		bot->seen_seat = NONE;
		bot->aim = unit->object.forward;
		bot->last_position = unit->object.position;
		/* One independent roll per native unit life. Native powerup expiry,
		firing and damage still control how much camouflage remains. */
		/* The action gate may clear a thought state while a game is paused.
		A remembered native datum prevents that from granting a second roll. */
		int number = (int)(bot - bots.bots);
		if (number >= 0 && number < MAXIMUM_BOTS && bot_ghost_spawn_units[number] != player->unit_index)
		{
			bot_ghost_spawn_units[number] = player->unit_index;
			boolean cloaked = n64_ghost_camo_roll(ghost_profile, &n64_bot_ghost_spawn_seed);
			if (cloaked)
			{
				player_handle_powerup_minor(player_index, _player_powerup_active_camouflage,
					60 * TICKS_PER_SECOND);
				unit->unit.active_camouflage = 1.f;
			}
			if (ghost_profile && n64_debug_flag("debug_bot_ghosts"))
			{
				char line[160];
				snprintf(line, sizeof(line), "n64: ghost %s slot %d unit %08lx camo roll %lu granted %d ticks %d",
					n64_ghost_name(ghost_profile), number, (unsigned long)player->unit_index,
					(unsigned long)(n64_bot_ghost_spawn_seed % 100), cloaked,
					player->powerup_durations[_player_powerup_active_camouflage]);
				n64_log(line);
			}
		}
	}
}

static void think(
	struct bot *bot,
	struct player_datum *player,
	struct player_action *action,
	short step)
{
	struct unit_datum *unit = unit_get(player->unit_index);
	real_point3d eye, target_eye, target_position, position;
	real_vector3d desired;
	real_vector2d move = { 0.f, 0.f }; /* the way to go, in the world */
	real forward = 0.f, strafe = 0.f, trigger = 0.f;
	real distance = 1e9f;
	long current_weapon;
	short entry;
	/* Chaotic's 3DS accuracy advantage uses the N64's native Legendary
	combat parameters, without fake damage, speed or health changes. */
	short combat_skill = bot->ghost_profile == N64_GHOST_CHAOTIC ? 3 : bots.skill;
	boolean moving = FALSE, along_path = FALSE, in_range = FALSE;
	unsigned long flags = 0;
	struct bot_weapon const *weapon;
	static struct bot_weapon const unarmed = { "", 0, _style_semi, 0.f, 1.5f };
	/* a vehicle's gun: held (a Warthog's chain gun; the Ghost's, whose
	driver keeps near), or pressed and never up close (rockets, the
	Scorpion's cannon) */
	static struct bot_weapon const vehicle_guns[3] =
	{
		{ "", 0, _style_auto, 2.f, 25.f },
		{ "", 0, _style_auto, 5.f, 14.f },
		{ "", 0, _style_explosive, 8.f, 30.f }
	};
	/* the vehicle it rides (NONE on foot), its kind, whether it fires the
	vehicle's gun, the way it drives */
	long vehicle_index = unit->object.parent_object_index;
	short kind = _bot_vehicle_none;
	boolean vehicle_gun = FALSE, to_vehicle = FALSE, boarding = FALSE, fighting;
	real_vector3d steering = { 0.f, 0.f, 0.f };
	/* what its role makes of this thought (the objectives section) */
	short objective = _bot_goal_fight;

	bot_begin_life(bot, player, unit);
	/* (where it truly is: a rider's own position is its seat's, in its
	vehicle -- objects.c, object_get_origin) */
	object_get_origin(player->unit_index, &position);
	/* (a seat change since its last thought; in a seat, its action count
	runs on every thought, so an exit press is never late) */
	if (vehicle_index != bot->seen_parent)
		bot_seat_changed(bot, unit, vehicle_index);
	else if (vehicle_index != NONE && bot->action_timer > 0)
		bot->action_timer -= step;
	bot->seen_seat = unit->unit.parent_seat_index;

	/* in a vehicle: a seat it uses (bot_seat_kept), else out (the action
	button); out of a destroyed one too (Halo does not take its riders out:
	units.c, unit_died) */
	if (vehicle_index != NONE &&
		(TEST_FLAG(object_get(vehicle_index)->object.damage_flags, _object_dead_bit) ||
		!bot_seat_kept(bot, unit, vehicle_index)))
	{
		bot->shot_ticks = 0;
		bot->charging = FALSE;
		/* (no vehicle goal in a seat it leaves: no claim on another seat,
		and that vehicle left alone a while, as after any exit; no seat
		kept, so a seat it keeps later is set up afresh) */
		bot->goal_vehicle = NONE;
		bot_give_up_vehicle(bot, vehicle_index);
		bot->seat_role = _bot_seat_none;
		if (bot->action_timer <= 0)
		{
			flags |= FLAG(_unit_control_action_bit);
			bot->action_timer = TICKS_PER_SECOND;
		}
		action->control_flags = flags;
		euler_angles2d_from_vector3d(&action->desired_facing, &bot->aim);
		return;
	}
	/* (its eye after the seat checks: a seat's camera marker is read only
	in a seat it keeps) */
	unit_get_camera_position(player->unit_index, &eye);
	if (vehicle_index == NONE)
	{
		/* (out of one that lies tipped, thrown out by the game too: turned
		over; its driver takes it again) */
		if (bot->seat_role != _bot_seat_none)
		{
			boolean driver = bot->seat_role == _bot_seat_driver;

			if (bot->flip_vehicle == NONE && object_try_and_get(bot->seat_vehicle) && bot_vehicle_tipped(bot->seat_vehicle))
				bot_turns_over(bot, bot->seat_vehicle, driver);
			if (!driver)
				bot->seat_vehicle = NONE;
		}
		bot->seat_role = _bot_seat_none;
	}
	else
		kind = bot->seat_kind;

	/* its gun: a gunner's, a Ghost's or a Scorpion's driver's is the
	vehicle's (units.c gives the vehicle its gunner's aim and trigger); a
	Warthog's driver has none; a passenger fires its own */
	if (vehicle_index != NONE && bot->seat_role != _bot_seat_passenger)
	{
		vehicle_gun = bot->seat_role == _bot_seat_gunner || kind != _bot_vehicle_jeep;
		current_weapon = vehicle_gun ?
			unit_inventory_get_weapon(vehicle_index, unit_get(vehicle_index)->unit.current_weapon_index) : NONE;
		weapon = current_weapon != NONE && bot->seat_gun != NONE ? &vehicle_guns[bot->seat_gun] : &unarmed;
	}
	else
	{
		current_weapon = unit_inventory_get_weapon(player->unit_index, unit->unit.current_weapon_index);
		entry = weapon_entry(current_weapon);
		weapon = entry == NONE ? &unarmed : &bot_weapons[entry];
	}

	/* what it knows of its own flag (CTF), before it chooses whom to fight */
	if (objectives.engine == game_engine_ctf)
		bot_watch_own_flag(bot, &position, &eye, step);
	/* whom to fight (now and then), and can it see them (a few times a
	second) */
	if ((bot->choose_timer -= step) <= 0 || !unit_alive(bot->target_unit))
	{
		/* (its role's first, else the nearest) */
		long target = bot->role != _bot_role_none ? bot_objective_target(bot, &position) : NONE;

		if (target == NONE)
			target = nearest_enemy(bot, &position);

		bot->choose_timer = 20;
		if (target != bot->target_unit)
		{
			bot->target_unit = target;
			/* (a driver's out-of-reach count; a rider counts its driver
			gone in it, which a new target does not restart) */
			if (bot->seat_role != _bot_seat_gunner && bot->seat_role != _bot_seat_passenger)
				bot->reach_ticks = 0;
			bot->sight_timer = 0;
			/* (its way to an objective stays: not one to the target) */
			if (bot->role == _bot_role_none || bot->role == _bot_role_hunt || bot->role_pause > 0)
				bot_drop_way(bot, vehicle_index);
			bot->last_seen.x = bot->last_seen.y = bot->last_seen.z = 0.f;
		}
	}
	/* (SCREEN CHEAT: one it no longer notices, dropped, each thought, in sight
	or not -- it never follows one to where it truly is; its role takes it
	to where it noticed it last) */
	if (n64_screen_cheat && bot->target_unit != NONE && bot_screen_cheat_unnoticed(bot, bot->target_unit, TRUE))
	{
		bot->target_unit = NONE;
		bot->target_visible = FALSE;
		bot_drop_way(bot, vehicle_index);
		bot->last_seen.x = bot->last_seen.y = bot->last_seen.z = 0.f;
	}
	/* (CTF: its own flag's carrier, no longer known: another target, its
	way found afresh) */
	if (bot->target_unit != NONE && bot->target_unit == bot_hidden_enemy(bot))
	{
		bot->target_unit = nearest_enemy(bot, &position);
		bot->sight_timer = 0;
		bot_drop_way(bot, vehicle_index);
		bot->last_seen.x = bot->last_seen.y = bot->last_seen.z = 0.f;
	}
	if (bot->target_unit != NONE)
	{
		/* (the object the ray leaves out: the bot itself, a rider's
		vehicle, or the bot's own vehicle -- and then a rider's vehicle is
		where the ray may end) */
		long sight_ignore = vehicle_index != NONE ? vehicle_index : player->unit_index;
		long sight_end = NONE;

		/* a rider: where it truly is (its own position is its seat's, in
		its vehicle: objects.c, object_get_origin), its body to aim at --
		Halo's AI fires at a target's centre of mass (actor_combat.c) -- and
		no stop at its own vehicle, which Halo's AI leaves out of its sight
		test (actor_perception.c, ai_test_line_of_sight) */
		if (object_get(bot->target_unit)->object.parent_object_index != NONE)
		{
			object_get_origin(bot->target_unit, &target_position);
			unit_get_center_of_mass(bot->target_unit, &target_eye);
			if (vehicle_index == NONE)
				sight_ignore = object_get_ultimate_parent(bot->target_unit);
			else
				sight_end = object_get_ultimate_parent(bot->target_unit);
		}
		else
		{
			unit_get_camera_position(bot->target_unit, &target_eye);
			target_position = object_get(bot->target_unit)->object.position;
		}
		if ((bot->sight_timer -= step) <= 0)
		{
			real range = horizontal_distance(&position, &target_position);
			boolean seen = bot->target_visible;

			/* (one hidden by its camouflage: no ray) */
			bot->sight_timer = 10;
			bot->target_visible = range < SIGHT_RANGE && !bot_camouflaged(bot, bot->target_unit, range) &&
				n64_ai_clusters_may_see(player->unit_index, bot->target_unit) &&
				line_of_sight_past(&eye, &target_eye, sight_ignore, sight_end);
			if (bot_easy_hill(bot) && bot->target_visible && !seen)
				bot->fire_timer = MIN(bot->fire_timer, -EASY_HILL_REACTION);
		}
		if (bot->target_visible || (bot->last_seen.x == 0.f && bot->last_seen.y == 0.f))
			bot->last_seen = target_eye;
		distance = horizontal_distance(&position, &target_position);
		in_range = bot->target_visible && distance <= weapon->far_range + 2.f;
	}
	else
		bot->target_visible = FALSE;

	/* a better weapon lying near, while there is no fight in sight (near
	its way while its role sends it somewhere; none with a flag or the ball
	in hand) */
	if (bot->direct_wait > 0)
		bot->direct_wait -= step;
	if (bot->avoid_ticks > 0)
		bot->avoid_ticks -= step;
	if (bot->given_up_timer > 0 && (bot->given_up_timer -= step) <= 0)
	{
		bot->given_up_timer = 0;
		bot->given_up_weapon = NONE;
	}
	if ((bot->target_visible && distance < 12.f) || vehicle_index != NONE || bot_weapon_range(bot) <= 0.f ||
		bot_holds_objective(current_weapon))
		bot->goal_weapon = NONE;
	else if ((bot->weapon_timer -= step) <= 0)
	{
		bot->weapon_timer = WEAPON_SEARCH_TICKS;
		if (bot->goal_weapon == NONE)
		{
			bot->goal_weapon = find_better_weapon(bot, unit, &eye, bot_weapon_range(bot));
			bot->goal_ticks = 0;
		}
	}
	/* (in a place it leaves only crouched: out of it first -- to a weapon or
	a vehicle it walks straight, there against a wall) */
	if ((bot->goal_weapon != NONE || bot->goal_vehicle != NONE || bot->flip_vehicle != NONE) &&
		vehicle_index == NONE && bot_crouch_out(bot))
		bot->goal_weapon = bot->goal_vehicle = bot->flip_vehicle = NONE;
	if (bot->goal_weapon != NONE)
	{
		struct object_datum *object = object_try_and_get(bot->goal_weapon);

		if (!object || object->object.parent_object_index != NONE ||
			!TEST_FLAG(_object_mask_weapon, object->object.type))
		{
			bot->goal_weapon = NONE;
		}
		else if ((bot->goal_ticks += step) > 6 * TICKS_PER_SECOND)
		{
			/* (out of its reach after all) */
			bot->given_up_weapon = bot->goal_weapon;
			bot->given_up_timer = WEAPON_GIVE_UP_TICKS;
			bot->goal_weapon = NONE;
		}
		else
		{
			real dx = object->object.position.x - unit->object.position.x;
			real dy = object->object.position.y - unit->object.position.y;
			real length = square_root(dx * dx + dy * dy);

			if (length > 0.01f)
			{
				move.i = dx / length;
				move.j = dy / length;
			}
			moving = length > 0.35f;
			/* there: the swap button picks it up (it faces it too) once
			the game offers it, as it offers it a player (players.c sets the
			player's action result as it looks over the objects near) -- a
			player's held X (player_control.c), whose one press is enough
			here; the action button beside a weapon only reloads (players.c,
			player_handle_action) */
			if (length < 1.1f)
			{
				if (bot->action_timer > 0)
					bot->action_timer -= step;
				else if (player->action_object_index == bot->goal_weapon &&
					(player->action_result == _player_action_result_swap_for_weapon ||
					player->action_result == _player_action_result_add_weapon_to_inventory))
				{
					flags |= FLAG(_unit_control_swap_weapons_bit);
					bot->action_timer = 20;
				}
			}
		}
	}

	/* (a role that walks drops a driver's seat it was going for; a carrier
	keeps only a passenger's; a defender or a returner none) */
	if (bot->goal_vehicle != NONE && ((bot->goal_role == _bot_seat_driver && bot_role_walks(bot, &position)) ||
		(bot->role == _bot_role_carry && bot->goal_role != _bot_seat_passenger) ||
		bot->role == _bot_role_defend || bot->role == _bot_role_return))
	{
		bot->goal_vehicle = NONE;
	}
	/* (the ball's holder: none) */
	if (bot->goal_vehicle != NONE && bot->role == _bot_role_carry && objectives.engine == game_engine_oddball)
		bot->goal_vehicle = NONE;
	/* a vehicle near, on foot with no weapon to go for (the vehicles
	section) -- in a fight in sight only a teammate's to ride, which it
	fights from as it goes -- or one it got out of flipped, turned back over */
	if (bot->given_up_vehicle_timer > 0 && (bot->given_up_vehicle_timer -= step) <= 0)
		bot->given_up_vehicle = NONE;
	fighting = bot->target_visible && distance < 12.f;
	if (vehicle_index != NONE || bot->goal_weapon != NONE ||
		(fighting && bot->goal_vehicle != NONE && bot->goal_role == _bot_seat_driver))
	{
		bot->goal_vehicle = NONE;
		if (vehicle_index == NONE)
			bot->flip_vehicle = NONE;
	}
	else
	{
		if (fighting)
			bot->flip_vehicle = NONE;
		if (bot->driver_pause > 0)
			bot->driver_pause -= step;
		if (bot->rider_pause > 0)
			bot->rider_pause -= step;
		if ((bot->vehicle_timer -= step) <= 0)
		{
			bot->vehicle_timer = VEHICLE_SEARCH_TICKS;
			if (bot->goal_vehicle == NONE && bot->flip_vehicle == NONE)
				find_vehicle(bot, &position, fighting);
		}
		if (bot->flip_vehicle != NONE)
			to_vehicle = bot_flip_vehicle(bot, player, &position, &move, &moving, &flags, step);
		else if (bot->goal_vehicle != NONE)
		{
			to_vehicle = bot_go_to_vehicle(bot, player, &position, &move, &moving, &flags, step);
			boarding = (flags & FLAG(_unit_control_action_bit)) != 0;
		}
	}

	/* (its own wheel only while it turns that vehicle over or goes back to
	it) */
	if (vehicle_index == NONE && bot->flip_vehicle != bot->seat_vehicle && bot->goal_vehicle != bot->seat_vehicle)
		bot->seat_vehicle = NONE;

	/* where to go: along a path while the enemy is out of sight or out of
	range; in range, keep the weapon's range and move sideways (on foot) */
	if (bot->role != _bot_role_none && bot->goal_weapon == NONE && !to_vehicle && vehicle_index == NONE)
		objective = bot_walk_objective(bot, unit, &position, in_range, distance, weapon, &move, &moving, &along_path, step);
#if BOT_OBJECTIVES
	/* (off the place it held: the point it walked to there is forgotten --
	from elsewhere the way to it was never tested) */
	if (objective != _bot_goal_hold)
	{
		bot->hold_walk = FALSE;
		bot->hold_timer = 0;
	}
#endif
	if (objective == _bot_goal_fight && bot->goal_weapon == NONE && bot->target_unit != NONE && !to_vehicle &&
		vehicle_index == NONE)
	{
		if (!in_range)
		{
			bot->path_age += step;
			if (!bot->path_valid || bot->path_age > PATH_LIFETIME ||
				horizontal_distance(&bot->path_goal, &target_position) > 7.f)
			{
				plan_path(bot, bot->target_unit, NULL, NONE);
			}
			if (follow_path(bot, &unit->object.position, &move))
				along_path = TRUE;
			else
			{
				real dx = target_position.x - unit->object.position.x;
				real dy = target_position.y - unit->object.position.y;
				real length = square_root(dx * dx + dy * dy);

				if (length > 0.01f)
				{
					move.i = dx / length;
					move.j = dy / length;
				}
			}
			moving = TRUE;
		}
	}

	/* where to look: at the enemy in sight (missing by the skill's error),
	else the way it is going -- a Ghost's or a Scorpion's driver, its aim
	steering it, to where its enemy truly is (as a bot on foot finds its way
	there) */
	if (bot->seat_role == _bot_seat_driver && kind != _bot_vehicle_jeep && bot->target_unit != NONE &&
		!bot->target_visible)
	{
		desired.i = target_position.x - position.x;
		desired.j = target_position.y - position.y;
		desired.k = 0.f;
		normalize(&desired);
	}
	else if (along_path && bot->link_phase >= _bot_link_go)
	{
		/* (over a link: along it, up a ladder) */
		desired.i = move.i;
		desired.j = move.j;
		desired.k = bot->link_phase == _bot_link_go && bot_links.links[bot->link - 1].kind == _bot_link_ladder ? 1.f : 0.f;
		normalize(&desired);
	}
#if BOT_OBJECTIVES
	else if (objective == _bot_goal_hold && !bot->target_visible)
	{
		/* (holding a place with no enemy in sight: round it, the ways in) */
		bot_watch(bot, &position, &eye, step);
		desired.i = bot->watch.i;
		desired.j = bot->watch.j;
		desired.k = 0.f;
	}
#endif
	else if (bot->target_unit != NONE && (bot->target_visible || (!along_path && bot->goal_weapon == NONE)))
	{
		desired.i = bot->last_seen.x - eye.x;
		desired.j = bot->last_seen.y - eye.y;
		desired.k = bot->last_seen.z - eye.z - 0.12f;
		normalize(&desired);
		if (bot->target_visible)
		{
			real error = aim_error[combat_skill];

			desired.i += error * bot_random_real();
			desired.j += error * bot_random_real();
			desired.k += error * 0.6f * bot_random_real();
			normalize(&desired);
		}
	}
	else if (move.i != 0.f || move.j != 0.f)
	{
		desired.i = move.i;
		desired.j = move.j;
		desired.k = bot->goal_weapon != NONE ? -0.35f : 0.f;
		normalize(&desired);
	}
	else
		desired = bot->aim;
	/* turning: quick but not instant (half the way a tick); slower as it
	looks round */
	{
		real turn = step >= 3 ? 0.875f : step == 2 ? 0.75f : 0.5f;

		if (objective == _bot_goal_hold && !bot->target_visible)
			turn *= 0.4f;

		bot->aim.i += (desired.i - bot->aim.i) * turn;
		bot->aim.j += (desired.j - bot->aim.j) * turn;
		bot->aim.k += (desired.k - bot->aim.k) * turn;
	}
	normalize(&bot->aim);

	if (bot->seat_role == _bot_seat_driver)
	{
		/* a driver: its stick and the way it steers (a Warthog's driver
		looks where it steers; a Ghost or a Scorpion goes where it aims) --
		out when the vehicle is flipped or stuck, or its target out of reach */
		short why;
		boolean detoured;

		steering = bot->aim;
		why = bot_drive(bot, vehicle_index, kind, &position, distance, weapon, &forward, &strafe, &steering,
			&detoured, step);
		if (kind == _bot_vehicle_jeep || detoured || bot->drive_point)
			bot->aim = steering;
		if (why != _bot_drive_on)
			bot_leave_vehicle(bot, vehicle_index, why == _bot_drive_flipped, &flags);
		/* (a role that walks -- a carrier, a defender, a returner -- leaves a
		driver's seat) */
		if (why == _bot_drive_on && (bot->role == _bot_role_carry || bot->role == _bot_role_defend ||
			bot->role == _bot_role_return))
		{
			bot_leave_vehicle(bot, vehicle_index, FALSE, &flags);
		}
	}
	else if (vehicle_index != NONE)
	{
		/* a rider: out when its driver has gone a second (Halo's actors
		leave with their driver: action_vehicle.c), or the vehicle is
		flipped */
		struct bot_riders riders;

		bot_vehicle_riders(bot, vehicle_index, &riders);
		/* (each on its own count: its driver gone in reach_ticks, which a
		rider does not use for reach and a new target does not restart; the
		vehicle flipped in upset_ticks) */
		bot->reach_ticks = (short)(riders.driver == NONE ? bot->reach_ticks + step : 0);
		bot->upset_ticks = (short)(bot_vehicle_upset(vehicle_index) ? bot->upset_ticks + step : 0);
		if (bot->reach_ticks >= TICKS_PER_SECOND || bot->upset_ticks >= TICKS_PER_SECOND)
			bot_leave_vehicle(bot, vehicle_index, bot->upset_ticks >= TICKS_PER_SECOND, &flags);
		/* (a carrier riding: out near its base; a defender or a returner: out) */
		if (bot->reach_ticks < TICKS_PER_SECOND && bot->upset_ticks < TICKS_PER_SECOND &&
			(bot_ride_done(bot, &position) || bot->role == _bot_role_defend || bot->role == _bot_role_return))
			bot_leave_vehicle(bot, vehicle_index, FALSE, &flags);
		/* (the ball's holder in a seat: out) */
		if (bot->reach_ticks < TICKS_PER_SECOND && bot->upset_ticks < TICKS_PER_SECOND &&
			bot->role == _bot_role_carry && objectives.engine == game_engine_oddball)
		{
			bot_leave_vehicle(bot, vehicle_index, FALSE, &flags);
		}
	}
	else if (moving)
	{
		/* the way to go, relative to where it faces (the throttle: i
		forward, j left) */
		real fi = bot->aim.i, fj = bot->aim.j;
		real length = square_root(fi * fi + fj * fj);

		if (length > 0.01f)
		{
			fi /= length;
			fj /= length;
		}
		forward = move.i * fi + move.j * fj;
		strafe = move.i * -fj + move.j * fi;
	}
	else if (in_range)
	{
		if (distance < weapon->near_range)
			forward = -0.6f;
		else if (distance > weapon->far_range)
			forward = 0.6f;
		if ((bot->strafe_timer -= step) <= 0)
		{
			bot->strafe_timer = (short)(20 + bot_random() % 45);
			bot->strafe_direction = (short)(bot_random() & 1 ? 1 : -1);
		}
		strafe = 0.8f * bot->strafe_direction;
	}
	/* (a role that stays where it is: a dodge sideways only; one that holds
	a place: bot_hold's walk alone; no walking recovery that would carry
	either off) */
	if (objective == _bot_goal_stay || objective == _bot_goal_hold)
	{
		if (objective == _bot_goal_stay)
			forward = 0.f;
		else if (!moving)
			forward = strafe = 0.f;
		bot->unstick_timer = 0;
	}

	/* stuck (moving and getting nowhere): around for a while, a jump, and
	a new path, round this place for ten seconds (on foot: a driver has its
	own, bot_drive) */
	if (vehicle_index == NONE && bot->unstick_timer > 0)
	{
		bot->unstick_timer -= step;
		forward = bot->unstick_throttle.i;
		strafe = bot->unstick_throttle.j;
	}
	else if ((along_path && bot->link_phase >= _bot_link_go) || objective == _bot_goal_hold)
		bot->stuck_timer = 0; /* (up a ladder it moves nowhere across; bot_hold has its own) */
	else if (vehicle_index == NONE && (bot->stuck_check -= step) <= 0)
	{
		bot->stuck_check = 16;
		real moved = horizontal_distance(&unit->object.position, &bot->last_position);

		bot->last_position = unit->object.position;
		if ((forward != 0.f || strafe != 0.f) && moved < 0.25f)
		{
			if (++bot->stuck_timer >= 2)
			{
				bot->stuck_timer = 0;
				bot->unstick_timer = (short)(16 + bot_random() % 20);
				bot->unstick_throttle.i = bot_random_real() < 0.f ? -0.5f : 0.4f;
				bot->unstick_throttle.j = bot_random() & 1 ? 1.f : -1.f;
				bot->jump_timer = 1;
				bot->path_valid = FALSE;
				/* (move: the way it goes, unit length, none in a fight) */
				if (move.i != 0.f || move.j != 0.f)
				{
					bot->avoid = position;
					bot->avoid.x += 0.6f * move.i;
					bot->avoid.y += 0.6f * move.j;
					bot->avoid_ticks = 10 * TICKS_PER_SECOND;
				}
			}
		}
		else
			bot->stuck_timer = 0;
	}
	if (bot->jump_timer > 0 && vehicle_index == NONE)
	{
		bot->jump_timer -= step;
		flags |= FLAG(_unit_control_jump_bit);
	}

	/* its weapon: reloaded when empty, the other one when this one is
	spent (the weapon wanted, as a person's switch asks for it: player_
	control.c's desired_weapon_index; the swap button takes one from the
	ground) */
	if (bot->reload_timer > 0)
		bot->reload_timer -= step;
	if (bot->swap_timer > 0)
		bot->swap_timer -= step;
	/* (a vehicle's gun has no magazine to load or weapon to swap to) */
	if (current_weapon != NONE && !vehicle_gun)
	{
		struct weapon_datum *weapon_datum = weapon_get(current_weapon);
		short loaded = weapon_datum->weapon.magazines[0].rounds_loaded;
		short total = weapon_datum->weapon.magazines[0].rounds_total;

		if (!weapon_can_be_fired(current_weapon) && bot->swap_timer <= 0)
		{
			short i;

			for (i = 0; i < MAXIMUM_WEAPONS_PER_UNIT; i++)
			{
				long other = unit_inventory_get_weapon(player->unit_index, i);

				if (other != NONE && other != current_weapon && weapon_can_be_fired(other))
				{
					action->desired_weapon_index = i;
					bot->swap_timer = TICKS_PER_SECOND;
					break;
				}
			}
		}
		else if (!loaded && total > 0 && bot->reload_timer <= 0)
		{
			flags |= FLAG(_unit_control_weapon_reload_bit);
			bot->reload_timer = TICKS_PER_SECOND;
		}
	}

	/* firing: bursts and pauses while the enemy is in sight and range (an
	explosive one never up close; the plasma pistol pressed at its pace each
	tick, bot_trigger_tick) */
	bot->shot_ticks = 0;
	/* (a driver steering to its role's point: its gun points that way, not
	at the target -- no fire) */
	if (bot->target_visible && distance < weapon->far_range + 6.f && current_weapon != NONE &&
		!(weapon->style == _style_explosive && distance < 4.f) && bot->swap_timer <= 0 &&
		!(along_path && bot->link_phase >= _bot_link_go) &&
		!(bot->drive_point && bot->seat_role == _bot_seat_driver))
	{
		struct bot_pistol const *pistol = &pistol_fire[combat_skill];

		if (bot->fire_timer > 0)
		{
			bot->fire_timer -= step;
			if (weapon->style == _style_pistol)
				bot->shot_ticks = pistol->shot_ticks;
			else
			{
				bot->trigger_down = weapon->style == _style_auto ? TRUE : !bot->trigger_down;
				if (bot->trigger_down)
				{
					trigger = 1.f;
					flags |= FLAG(_unit_control_weapon_primary_trigger_bit);
				}
			}
			/* (longer pauses with many bots: fewer shots in the air, each one
			an object of its own a tick, its ray every tick -- the count's
			share of a pause: 1 up to 3 bots, 1.5 to 6, 2 to 8, 2.5 to 10, 3
			past; half again for a bot far and in no view, which fights the
			other bots out there. The plasma pistol's are a30's at any count) */
			if (bot->fire_timer <= 0)
			{
				if (weapon->style == _style_pistol)
					bot->fire_timer = -bot_random_range(pistol->pause_least, pistol->pause_most);
				else
				{
					short halves = bots.created <= 3 ? 2 : bots.created <= 6 ? 3 : bots.created <= 8 ? 4 :
						bots.created <= 10 ? 5 : 6;

					if (bot_detail(bot) == _bot_detail_least)
						halves += halves / 2;
					bot->fire_timer = -(short)(bot_random_range(pause_ticks[combat_skill], pause_ticks[combat_skill] + 9) *
						halves / 2);
				}
				if (bot_easy_hill(bot))
					bot->fire_timer *= EASY_HILL_PAUSES;
			}
		}
		else
		{
			bot->fire_timer += step;
			bot->trigger_down = FALSE;
			/* (a quarter shorter with more than eight bots; the plasma
			pistol's a30's at any count) */
			if (bot->fire_timer >= 0)
				bot->fire_timer = weapon->style == _style_pistol ?
					bot_random_range(pistol->burst_least, pistol->burst_most) :
					(short)(bot_random_range(burst_ticks[combat_skill], burst_ticks[combat_skill] + 7) *
						(bots.created > 8 ? 3 : 4) / 4);
		}
	}
	else
		bot->trigger_down = FALSE;

	/* the plasma pistol charged now and then, as Halo's jackals do it (a30's
	jackal actor variants: special_fire_mode overcharge, special_fire_
	situation enemy visible; actor_combat.c holds the trigger between bursts
	and lets go when one begins): a roll at most every 5 s, in a pause, with
	the enemy in sight 4 to 15 units away (the jackals' maximum_firing_
	range); the trigger then held until the bolt is fully charged and let go
	in a burst with the enemy in sight -- or 5 s after the roll whatever */
	if (bot->charge_timer > 0)
		bot->charge_timer -= step;
	if (weapon->style != _style_pistol)
		bot->charging = FALSE;
	else if (bot->charging)
	{
		if (bot->charge_timer <= 0 || (bot->fire_timer > 0 && bot->target_visible &&
			weapon_get(current_weapon)->weapon.triggers[0].state == _trigger_charged))
		{
			/* (let go: the charged bolt; the next press a pace later) */
			bot->charging = FALSE;
			bot->charge_timer = 5 * TICKS_PER_SECOND;
			bot->next_shot = game_time_get() + pistol_fire[combat_skill].shot_ticks;
		}
	}
	else if (bot->fire_timer < 0 && bot->charge_timer <= 0 && bot->target_visible &&
		distance >= 4.f && distance <= 15.f)
	{
		bot->charge_timer = 5 * TICKS_PER_SECOND;
		bot->charging = (short)(bot_random() % 100) < charge_chance[combat_skill];
	}

	/* melee up close (on foot) */
	if (bot_easy_hill(bot) && (!bot->target_visible || distance >= 1.6f))
		bot->melee_timer = MAX(bot->melee_timer, EASY_HILL_NEAR);
	if (bot->melee_timer > 0)
		bot->melee_timer -= step;
	else if (bot->target_visible && distance < 1.6f && vehicle_index == NONE)
	{
		flags |= FLAG(_unit_control_use_equipment_bit);
		bot->melee_timer = bot_easy_hill(bot) ? EASY_HILL_BLOW : 30;
	}
	/* a grenade now and then: of a kind it has (the one wanted, as
	player_control.c picks one: the one in hand, else the next it has some
	of -- a throw takes the kind in hand, units.c); a roll a second with the
	enemy in sight 4 to 14 units away (a30's marines: 3 to 14), 6 s at
	least between throws, and none with a teammate within 3 units of the
	enemy (Halo's AI keeps its friends out of the blast: actor_combat.c), nor
	at a link, from its line-up on: over it the bot faces along it, at a
	ladder's wall (away from it for longer, it lines up again) */
	{
		short grenade = unit->unit.current_grenade_index;

		if (grenade == NONE || !unit_get_grenade_count(player->unit_index, grenade))
			grenade = unit_inventory_next_grenade(player->unit_index, grenade, 1);
		action->desired_grenade_index = grenade;
	}
	/* (the timer counted down before the test: a roll each second, not
	each second and a thought) */
	if (bot->grenade_timer > 0)
		bot->grenade_timer -= step;
	if (bot->grenade_timer <= 0 && bot->target_visible && distance >= 4.f && distance <= 14.f &&
		(bot->link_phase == _bot_link_none || game_time_get() - bot->link_last > 2 * MAXIMUM_THINK_STEP) &&
		vehicle_index == NONE && unit_get_grenade_count(player->unit_index, unit->unit.current_grenade_index) > 0 &&
		!teammate_near(bot, &target_position))
	{
		if ((short)(bot_random() % 100) < grenade_chance[bots.skill] * bot_grenade_wish(bot))
		{
			/* (the grenade button sets both, as player_control.c does) */
			flags |= FLAG(_unit_control_throw_grenade_bit) | FLAG(_unit_control_weapon_secondary_trigger_bit);
			bot->grenade_timer = 6 * TICKS_PER_SECOND;
		}
		else
			bot->grenade_timer = TICKS_PER_SECOND;
	}

	/* the action button to get in: no other press, stick or trigger that
	thought (the weapon and grenade wanted still go) -- the game seats it
	before it reads the stick and the trigger (players.c) */
	/* a flag or the ball in hand: no trigger, grenade, swap or reload (Halo
	drops what is carried at a trigger: players.c), a melee only; near an
	objective to pick up, no trigger held (players.c picks up no flag or ball
	then) */
	if ((vehicle_index == NONE || bot->seat_role == _bot_seat_passenger) &&
		bot_holds_objective(unit_inventory_get_weapon(player->unit_index, unit->unit.current_weapon_index)))
	{
		flags &= ~(FLAG(_unit_control_weapon_primary_trigger_bit) | FLAG(_unit_control_weapon_secondary_trigger_bit) |
			FLAG(_unit_control_throw_grenade_bit) | FLAG(_unit_control_swap_weapons_bit) |
			FLAG(_unit_control_weapon_reload_bit));
		trigger = 0.f;
		bot->trigger_down = FALSE;
		bot->shot_ticks = 0;
		bot->charging = FALSE;
	}
	else if (bot->role != _bot_role_none && vehicle_index == NONE && bot_near_pickup(bot, &position))
	{
		flags &= ~(FLAG(_unit_control_weapon_primary_trigger_bit) | FLAG(_unit_control_weapon_secondary_trigger_bit) |
			FLAG(_unit_control_throw_grenade_bit));
		trigger = 0.f;
		bot->trigger_down = FALSE;
		bot->shot_ticks = 0;
		bot->charging = FALSE;
	}
	if (boarding)
	{
		forward = strafe = trigger = 0.f;
		flags = FLAG(_unit_control_action_bit);
		bot->shot_ticks = 0;
		bot->charging = FALSE;
	}
	if (forward > 1.f) forward = 1.f;
	if (forward < -1.f) forward = -1.f;
	if (strafe > 1.f) strafe = 1.f;
	if (strafe < -1.f) strafe = -1.f;
	action->control_flags = flags;
	euler_angles2d_from_vector3d(&action->desired_facing, &bot->aim);
	action->throttle.i = forward;
	action->throttle.j = strafe;
	action->primary_trigger = trigger;
}

/* the plasma pistol's trigger each tick, whatever the bot's thinking rate
(its bolt goes as the trigger is let go, its tag giving it no rate of fire
of its own): held while it charges; while it fires, pressed for a tick
each shot_ticks, so 5 or 6 bolts a second whether it thinks every tick or
every eighth */
static void bot_trigger_tick(
	struct bot *bot,
	struct player_action *action,
	long now)
{
	boolean down;

	if (bot->charging)
		down = TRUE;
	else if (bot->shot_ticks > 0)
	{
		down = now >= bot->next_shot;
		if (down)
			bot->next_shot = now + bot->shot_ticks;
	}
	else
		return;
	if (down)
	{
		action->control_flags |= FLAG(_unit_control_weapon_primary_trigger_bit);
		action->primary_trigger = 1.f;
	}
	else
	{
		action->control_flags &= ~FLAG(_unit_control_weapon_primary_trigger_bit);
		action->primary_trigger = 0.f;
	}
}

/* update_client_dequeue's (player_queues_new.c, HALO_N64): a tick's
actions, by player datum's absolute index -- the bots' written over */
static void bots_actions(
	struct player_action *actions)
{
	/* (the presses a held action does not repeat between thoughts) */
	unsigned long const pressed =
		FLAG(_unit_control_action_bit) | FLAG(_unit_control_jump_bit) |
		FLAG(_unit_control_use_equipment_bit) | FLAG(_unit_control_throw_grenade_bit) |
		FLAG(_unit_control_weapon_secondary_trigger_bit) | FLAG(_unit_control_weapon_reload_bit) |
		FLAG(_unit_control_swap_weapons_bit);
	long now = game_time_get();
	short i;

	if (!bots.active || !bots.created)
		return;
	(void)bot_profile_start();
	resolve_weapons();
	objectives_update(now);
	bots.paths_this_tick = 0;
	bots.direct_tests_this_tick = 0;
	if (bots.path_cooldown > 0)
		bots.path_cooldown--;
	/* (the search going on: this tick's part) */
	bots_search_step();
	for (i = 0; i < bots.created; i++)
	{
		struct bot *bot = &bots.bots[i];
		struct player_datum *player = (struct player_datum *)datum_try_and_get(player_data, bot->player_index);
		struct player_action *action;
		boolean seat_changed = FALSE;

		if (!player)
			continue;
		action = &actions[DATUM_INDEX_TO_ABSOLUTE_INDEX(bot->player_index)];
		csmemset(action, 0, sizeof(*action));
		action->desired_weapon_index = NONE;
		action->desired_grenade_index = NONE;
		action->desired_zoom_level = NONE;
		action->desired_facing.yaw = 0.f;
		action->desired_facing.pitch = 0.f;
		if (!game_in_progress() || !game_engine_running() || !unit_alive(player->unit_index))
		{
			bot->unit_index = NONE;
			continue;
		}
		/* its own tick to think (bot_think_interval, staggered between
		the bots), or a new life: a thought, its timers counting the ticks
		since the last; else its last action held, presses not again */
		if (bot->unit_index != player->unit_index)
		{
			short interval = (short)n64_bots_update_interval();

			think(bot, player, action, interval);
			bot->last_action = *action;
			bot->last_think = now;
			bot->next_think = now + interval + i % interval;
		}
		else if (now >= bot->next_think)
		{
			think(bot, player, action, (short)PIN(now - bot->last_think, 1, MAXIMUM_THINK_STEP));
			bot->last_action = *action;
			bot->last_think = now;
			bot->next_think = now + bot_think_interval(bot);
		}
		else
		{
			*action = bot->last_action;
			action->control_flags &= ~pressed;
			/* (in or out of a seat, or into another seat, since that
			thought: none of its stick or trigger goes on into the new seat,
			or onto foot) */
			struct unit_datum *seated = unit_get(player->unit_index);

			if (seated->object.parent_object_index != bot->seen_parent ||
				seated->unit.parent_seat_index != bot->seen_seat)
			{
				action->throttle.i = action->throttle.j = 0.f;
				action->primary_trigger = 0.f;
				action->control_flags &= ~FLAG(_unit_control_weapon_primary_trigger_bit);
				seat_changed = TRUE;
			}
		}
		if (!seat_changed)
			bot_trigger_tick(bot, action, now);
		if (bot->link)
			bot_link_tick(bot, action, now);
		/* (a flag or the ball in hand, on foot or as a passenger: no trigger,
		grenade, swap or reload on any tick, a held action or a pistol's
		press between thoughts too) */
		{
			struct unit_datum *carrier = unit_get(player->unit_index);
#if BOT_OBJECTIVES
			short carried = unit_inventory_get_must_be_readied_weapon(player->unit_index);

			/* (one taken up just as the bot changed weapons -- its wish for
			the other one goes on between thoughts -- would go on its back,
			held by no one: into its hand, as player_control.c has it for a
			player) */
			if (carried != NONE)
				action->desired_weapon_index = carried;
#endif

			if ((carrier->object.parent_object_index == NONE || bot->seat_role == _bot_seat_passenger) &&
				bot_holds_objective(unit_inventory_get_weapon(player->unit_index, carrier->unit.current_weapon_index)))
			{
				action->control_flags &= ~(FLAG(_unit_control_weapon_primary_trigger_bit) |
					FLAG(_unit_control_weapon_secondary_trigger_bit) | FLAG(_unit_control_throw_grenade_bit) |
					FLAG(_unit_control_swap_weapons_bit) | FLAG(_unit_control_weapon_reload_bit));
				action->primary_trigger = 0.f;
				bot->shot_ticks = 0;
				bot->charging = FALSE;
			}
			else if ((bot->role == _bot_role_attack || bot->role == _bot_role_return || bot->role == _bot_role_ball) &&
				carrier->object.parent_object_index == NONE)
			{
				real_point3d at;

				/* (near an objective it is to pick up: no trigger on any tick) */
				if (bot_near_pickup(bot, object_get_origin(player->unit_index, &at)))
				{
					action->control_flags &= ~(FLAG(_unit_control_weapon_primary_trigger_bit) |
						FLAG(_unit_control_weapon_secondary_trigger_bit) | FLAG(_unit_control_throw_grenade_bit));
					action->primary_trigger = 0.f;
					bot->shot_ticks = 0;
					bot->charging = FALSE;
				}
			}
		}
		bot->firing = (action->control_flags & (FLAG(_unit_control_weapon_primary_trigger_bit) |
			FLAG(_unit_control_throw_grenade_bit) | FLAG(_unit_control_use_equipment_bit))) != 0 ||
			bot->shot_ticks > 0 || bot->charging;
	}
	bot_profile_poll();
}

/* ---------- the module's entry points (n64_bots_module.h): the game's
calls, passed on by n64_bots_stub.c */

const struct n64_bots_entries n64_bots_entries =
{
	bots_begin,
	bots_stop,
	bots_create_players,
	bots_actions,
	bot_pose_interval,
	bot_move_interval,
	bot_number,
	bots_examine_turn,
	bots_display_name
};
