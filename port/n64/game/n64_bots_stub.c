/*
N64_BOTS_STUB.C

The bots' resident part. Their code and state are a module, rom:/bots.dso
for Slayer, rom:/bots_objectives.dso for objectives and SCREEN CHEAT
(port/n64/game/n64_bots.c, built by tools/n64_build.py): loaded for a game
with bots once its map is in (n64_bots_create_players, as the path search's
memory is: after the map, so that it splits none of the memory the map
wants; where the map leaves the heap short, both in the maps' home,
held_module), given back with the map (n64_game.c: n64_bots_module_end) or at
the next game's start. A game without bots -- BOTS 0, Firefight -- keeps none of
it. The campaign and online cartridges carry no module: their games have no
bots (a campaign level; online Slayer, n64_game.c).

Here: the lobby's names and teams (the menu's, before a game; the bots
pass over the names the players hold, which are the same list's); what the
program keeps for the bots from game to game (the lobby's seeds, the gates
found on the map); the AI's two helpers that n64_campaign.c and
n64_firefight.c use too; and each entry point the game calls, passed on to
the module while it is loaded. Without it each gives what it gives in a
game without bots.
*/

#include "cseries.h"

#include "math/real_math.h"
#include "objects/objects.h"
#include "game/game_engine.h"
#include "ai/path.h"
#include "ai/path_structure_bsp.h"
#include "ai/ai_debug.h"
#include "scenario/scenario.h"
#include "structures/structure_bsp_definitions.h"

#include "../src/n64.h"
#include "n64_bots_module.h"
#include "n64_screen_cheat_module.h"

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#include "n64_bot_names.h"
#include "n64_bot_ghosts.h"

/* the module's file (n64_module.c finds it room): Slayer's, and the one
with the objectives' code (n64_bots_objectives.c) */
#define BOTS_MODULE "rom:/bots.dso"
#define BOTS_OBJECTIVES_MODULE "rom:/bots_objectives.dso"
#define MAXIMUM_BOTS N64_MAXIMUM_BOTS

/* (the module's, kept here from game to game) */
struct n64_bot_gates n64_bot_gates;
uint32_t n64_bot_ghost_spawn_seed;
void *n64_bots_path_room;

/* the module while it is loaded (NULL where it is in the maps' home), and its
entry points; the game's bots */
static void *module;
static const struct n64_bots_entries *entry;
static short bots_count, bots_skill;
static boolean bots_teams;
/* the game was to have bots, and there was no room for them: told once its
picture is there (n64_bots_actions) */
static boolean bots_left_out;

/* ---------- the lobby */

/* A lobby plan survives bots' per-map reset. Moving between teams never
rerolls names. The same seed and count produce the preview and real roster. */
static uint32_t bot_lobby_seed, bot_lobby_serial;
static boolean bot_lobby_prepared;

void n64_bots_prepare_lobby(void)
{
	char value[32];
	bot_lobby_seed = (uint32_t)n64_ticks() ^ (++bot_lobby_serial * UINT32_C(0x9e3779b9));
	/* Explicit private fixture; ordinary flags[] never pins the roster. */
	if (n64_debug_text("debug_bot_seed", value, sizeof(value)))
		bot_lobby_seed = (uint32_t)strtoul(value, NULL, 0);
	n64_bot_ghost_spawn_seed = bot_lobby_seed ^ UINT32_C(0xa341316c);
	bot_lobby_prepared = TRUE;
}

const char *n64_bot_lobby_name(int index, int bot_count)
{
	int profile, at, k;
	const char *name;
	if (index < 0 || index >= bot_count || bot_count > MAXIMUM_BOTS) return "";
	if (!bot_lobby_prepared) n64_bots_prepare_lobby();
	profile = n64_ghost_profile(bot_lobby_seed ^ UINT32_C(0xc8013ea4), index, bot_count);
	name = n64_ghost_name(profile);
	if (name)
		return name;
	/* (a name a player holds: the plan's at a place past the bots', which
	no other bot of the game has -- each bot's MAXIMUM_BOTS apart, so that
	two never meet; of five names the four players leave one) */
	k = 0;
	do
		at = n64_bot_profile_name_index(bot_lobby_seed, index + k * MAXIMUM_BOTS);
	while (N64_PLAYER_NAMES && n64_game_name_held(at) && ++k <= 4);
	return n64_bot_profile_names[at];
}

int n64_bot_lobby_team(int index, const int *human_teams, int human_count)
{
	return n64_ghost_lobby_team(index, human_teams, human_count);
}

int n64_bot_lobby_profile(int index, int count)
{
	if (!bot_lobby_prepared) n64_bots_prepare_lobby();
	return n64_ghost_profile(bot_lobby_seed ^ UINT32_C(0xc8013ea4), index, count);
}

/* the players' names (n64.h): the bots' list */
int n64_player_name_count(void)
{
	return (int)N64_BOT_PROFILE_NAME_COUNT;
}

const char *n64_player_name(int index)
{
	return index >= 0 && index < (int)N64_BOT_PROFILE_NAME_COUNT ? n64_bot_profile_names[index] : "";
}

/* ---------- the AI's helpers */

struct structure_bsp *global_structure_bsp_get(void);

/* whether the level's potentially visible set lets the clusters of two
objects (their ultimate parents') see each other: it only over-reports, so
a pair it rules out has no line of sight and needs no ray (Halo's own AI
asks it first too; also n64_firefight.c's) */
boolean n64_ai_clusters_may_see(
	long object_a,
	long object_b)
{
	struct structure_bsp *bsp = global_structure_bsp_get();
	short a = object_get(object_get_ultimate_parent(object_a))->object.location.cluster_index;
	short b = object_get(object_get_ultimate_parent(object_b))->object.location.cluster_index;

	if (!bsp || bsp->cluster_data.size <= 0 || a == NONE || b == NONE ||
		a < 0 || b < 0 || a >= bsp->clusters.count || b >= bsp->clusters.count)
	{
		return TRUE;
	}
	return scenario_test_pvs(a, b);
}

/* a straight walk from one point to another over the level's surfaces --
the pathfinder's own pill test, as its smoothing makes it -- as a path of
one step, with no search; FALSE where the way is blocked (also
n64_firefight.c's) */
boolean n64_ai_direct_path(
	real_point3d const *start,
	long start_surface,
	real_point3d const *goal,
	long goal_surface,
	struct path_result *path)
{
	struct path_collision_result collision;
	boolean blocked = structure_test_pill2d(global_structure_bsp_get(), FALSE,
		(real_point2d const *)start, start_surface, (real_point2d const *)goal, goal_surface,
		0.3f, 1 /* the end near a wall is all right */, &collision);

	if (blocked)
	{
		return FALSE;
	}
	csmemset(path, 0, sizeof(*path));
	path->valid = TRUE;
	path->endpoint.point = *goal;
	path->endpoint.surface_index = goal_surface;
	path->endpoint.target_radius = 0.f;
	path->steps_finish_path = TRUE;
	path->step_count = 1;
	path->step_index = 0;
	path->steps[0].surface_index = goal_surface;
	path->steps[0].point = *goal;
	return TRUE;
}

/* ---------- the game's side */

/* the module given back, its path search's memory first; its code no
longer called */
void n64_bots_module_end(
	void)
{
	if (entry)
		entry->stop();
	entry = NULL;
	n64_module_free(module);
	module = NULL;
	n64_bots_path_room = NULL;
	bots_left_out = FALSE;
}

/* the module, and room for the path search's memory behind it, in the end of
the maps' home that the map's image leaves (n64_map_held_bots), which nothing
else asks for by now: only what the link needs for a moment comes from the
heap. NULL where that end is not for them (last: it is, whatever the HUD's
display wanted), or is too small */
static void *held_module(
	char const *file,
	void **address,
	unsigned long *resident,
	int last)
{
	unsigned long size, path = path_state_long_size();
	byte *home = n64_map_held_bots(&size, last);
	void *found;

	if (!home || size < path)
		return NULL;
	found = n64_module_load_into(file, N64_BOTS_ENTRIES, 0, address, home, (size - path) & ~63UL, resident);
	if (found != home)
	{
		/* (too large for it: on the heap, as without it, but after the path
		search's memory) */
		n64_module_free(found);
		return NULL;
	}
	/* (the home is the map's: nothing for n64_module_free) */
	n64_module_forget(found);
	size = (*resident + 63) & ~63UL;
	n64_bots_path_room = home + size;
	n64_map_held_bots_keep(size + path);
	return found;
}

/* n64_game.c's, as it sets a game up (before its map): the menu's bots */
void n64_bots_begin(
	int count,
	int skill,
	int teams)
{
	/* (the last game's module and its memory given back before the map
	arena grows) */
	n64_bots_module_end();
	bots_count = (short)PIN(count, 0, MAXIMUM_BOTS);
	bots_skill = (short)PIN(skill, 0, 3);
	bots_teams = teams != 0;
	if (!bot_lobby_prepared) n64_bots_prepare_lobby();
	if (bots_count > 0)
	{
		/* (the paths' last stage steers around nearby objects from the
		AI's own records of them, which the N64 has not got) */
		ai_debug.path_disable_obstacle_avoidance = TRUE;
	}
}

/* (a game with no bots: online, a campaign level, Firefight) */
void n64_bots_stop(
	void)
{
	n64_bots_module_end();
	bots_count = 0;
}

/* main.c's create_local_players, after the players on the controllers:
the module, once (its load timed in the log), then the bots */
void n64_bots_create_players(
	void)
{
	if (!bots_count)
		return;
	if (!entry)
	{
		unsigned long long start = n64_microseconds();
		unsigned long resident = 0;
		void *address, *room = NULL, *found;
		int records;
		char line[96];
		/* (SCREEN CHEAT's bots have a role too, whatever the game) */
		const char *file = game_engine_get_variant()->game_engine_index != game_engine_slayer || n64_screen_cheat ?
			BOTS_OBJECTIVES_MODULE : BOTS_MODULE;

		/* (the maps' home first, where the heap is short. Else the heap: the
		path search's memory is one piece of 27 to 32 KB, taken after these:
		its room is held while the module and the bots' records find theirs,
		which else can break up the only piece left for it and leave the bots
		without paths. Where there is none, the HUD's text face and scope go
		first. By malloc, as the search's: its header and trailer are part
		of the room) */
		found = held_module(file, &address, &resident, FALSE);
		if (!found)
		{
			room = malloc(path_state_long_size());
			if (!room && n64_hud_give_back_spare())
				room = malloc(path_state_long_size());
			if (room)
				found = module = n64_module_load_into(file, N64_BOTS_ENTRIES, 0, &address, NULL, 0, &resident);
			if (!found)
			{
				/* (not both: the maps' home after all, else the bots without
				paths) */
				if (room)
					free(room);
				room = NULL;
				found = held_module(file, &address, &resident, TRUE);
				if (!found)
					found = module = n64_module_load_into(file, N64_BOTS_ENTRIES, 0, &address, NULL, 0, &resident);
			}
		}
		/* (no room for it: no bots this game; n64_module.c's line says how
		much there was) */
		if (!found)
		{
			n64_log("n64: the bots' module did not load: no bots");
			bots_count = 0;
			bots_left_out = TRUE;
			return;
		}
		entry = (const struct n64_bots_entries *)address;
		snprintf(line, sizeof(line), "n64: %s loaded, %lu bytes%s, in %lu us", file, resident,
			module ? "" : " in the maps' home", (unsigned long)(n64_microseconds() - start));
		n64_log(line);
		records = entry->begin(bots_count, bots_skill, bots_teams);
		if (room)
		{
			free(room);
			if (!records)
				records = entry->begin(bots_count, bots_skill, bots_teams);
		}
		/* (no room for the bots' records: no bots this game either, the
		module given back) */
		if (!records)
		{
			n64_log("n64: no room for the bots' records: no bots");
			n64_bots_module_end();
			bots_count = 0;
			bots_left_out = TRUE;
			return;
		}
	}
	entry->create_players();
}

/* the round's first tick after its first picture, in a game that was to have
bots and has none: a line of Halo's messages in each view, once */
static __attribute__((cold, noinline)) void tell_left_out(
	void)
{
	static wchar_t const text[] = L"No bots: not enough memory";
	short i;

	bots_left_out = FALSE;
	for (i = 0; i < 4; i++)
	{
		if (local_player_get_player_index(i) != NONE)
			hud_print_message(i, text);
	}
}

/* update_client_dequeue's (player_queues_new.c, HALO_N64): a tick's
actions, the bots' written over */
void n64_bots_actions(
	struct player_action *actions)
{
	if (entry)
		entry->actions(actions);
	else if (bots_left_out)
		tell_left_out();
}

/* objects.c's (n64_far_ai_biped): a bot's pose interval; with three or
four views every other tick */
int n64_bot_pose_interval(
	long unit_index)
{
	extern int n64_view_total;

	if (entry)
		return entry->pose_interval(unit_index);
	return n64_view_total >= 3 ? 2 : 1;
}

/* bipeds.c's (biped_update): a bot's movement interval; a campaign's
actors' (n64_campaign.c) */
int n64_bot_move_interval(
	long unit_index)
{
	if (entry)
		return entry->move_interval(unit_index);
#ifdef HALO_N64_CAMPAIGN
	{
		extern int n64_campaign_move_interval(long unit_index);

		return n64_campaign_move_interval(unit_index);
	}
#else
	return 1;
#endif
}

/* the bot a player is (its number, 0 on), or -1 */
int n64_bot_number(
	long player_index)
{
	return entry ? entry->number(player_index) : -1;
}

/* players_update_after_game's (players.c, HALO_N64): whether a player's
nearby objects are looked over this tick */
boolean n64_bots_examine_turn(
	long player_index)
{
	return entry ? entry->examine_turn(player_index) : TRUE;
}

/* the scoreboard's (n64_game.c): a bot's full name, or NULL */
const char *n64_bots_display_name(
	long player_index)
{
	return entry ? entry->display_name(player_index) : NULL;
}
