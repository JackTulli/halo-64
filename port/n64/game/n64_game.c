/*
N64_GAME.C

The game-side half of the N64 platform layer, compiled like the game's own
units (it sees the game's headers):

- the menu's games (n64_game_menu, from main.c's main_menu_load: the
  N64's own menu, port/n64/src/n64_menu.c) and, for testing, the start of
  a game without it (n64_game_setup, called from main.c),
- the memory map: the game state and the loaded map are ordinary
  allocations (physical_memory_map.c is left out),
- the cache files: maps are converted ahead of time (tools/n64/convert.py)
  and read from the cartridge whole; the Xbox's copy-to-hard-disk cache
  (cache_files_windows.c) is left out,
- the game state's buffer and its (absent) persistent storage,
- the hooks the Linux port added to the game (interpolation, screen width).
*/

#include "cseries.h"

#include "ai/ai_debug.h"
#include "cache/cache_files.h"
#include "cache/physical_memory_map.h"
#include "game/game.h"
#include "main/main.h"
#include "saved games/game_state.h"
#include "game/players.h"
#include "objects/objects.h"
#include "objects/object_types.h"
#include "scenario/scenario.h"
#include "scenario/scenario_definitions.h"
#include "memory/data.h"
#include "units/units.h"
#include "items/weapons.h"
#include "game/game_engine.h"
#include "text/unicode.h"
#include "tag_files/tag_groups.h"

#include "../src/n64.h"
#include "n64_screen_cheat_module.h"
#include "errors.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void *memalign(size_t alignment, size_t size);

extern short player_spawn_count;

/* ---------- Firefight (n64_firefight.c) */

void n64_firefight_begin(int difficulty, int player_count);
void n64_bots_begin(int count, int skill, int teams);
void n64_bots_stop(void);
void n64_bots_module_end(void);
int n64_bot_number(long player_index);
void n64_firefight_stop(void);
int n64_firefight_active(void);
void n64_firefight_tick(void);
int n64_firefight_results(char lines[][64], int maximum);
int n64_firefight_status(char *text, int size);
long n64_game_engine_postgame_state(void);

#ifdef HALO_N64_CAMPAIGN
/* ---------- a campaign level (n64_campaign.c) */

void n64_campaign_begin(int difficulty);
void n64_campaign_stop(void);
int n64_campaign_active(void);
void n64_campaign_tick(void);
int n64_campaign_status(char *text, int size);
void main_set_difficulty(short difficulty);
#endif

/* ---------- a game straight from the start, for testing */

#define N64_TEST_GAME_VARIANT "slayer"
#define N64_TEST_PLAYER_COUNT 2

/* what the menu chose (or the test game) */
static struct n64_menu_choice n64_choice = { .bot_skill = 1, .enhanced_fx = N64_IMPACT_FX_ENHANCED };
/* (the players' shades: n64_game_player_shade) */
static int n64_game_colour_earlier(struct player_datum const *player);
/* a Pro variant: everyone starts with a pistol and an assault rifle */
static int n64_pro_weapons;

/* the game's variant, players and map from the choice */
static void n64_game_start(
	void)
{
	static char map_name[96];
	struct game_variant variant, temporary_variant;
	char const *folder = n64_menu_map_folder(n64_choice.map);
	char line[96];
	/* (SCREEN CHEAT and TEAM SCREEN CHEAT: Slayer and Team Slayer in which
	no player sees another -- n64_screen_cheat_stub.c) */
	int screen_cheat = FALSE;

	n64_screen_cheat_begin(FALSE);
#ifdef HALO_N64_ONLINE
	/* an online game (port/n64/game/n64_online_game.c): the Link's map, a
	game of slayer (team slayer if the Link's has teams) for the player
	alone -- no bots, no vehicles, none of the map's weapons (the Link's are
	drawn), no score that ends it (the Link's game ends it) */
	if (n64_choice.online)
	{
		extern int n64_gamepad_ports[4];
		extern void n64_online_game_reset(void);
		int port, used = 1;

		n64_pro_weapons = FALSE;
		variant = *game_engine_get_variant_by_name(&temporary_variant,
			n64_choice.online_teams ? "team_slayer" : "slayer");
		variant.universal_variant.score_to_win = N64_SCORE_TO_WIN_NONE;
		variant.universal_variant.vehicle_set = 1;
		variant.universal_variant.lives = 0;
		game_set_game_variant(&variant);
		n64_particles_set_enhanced(n64_choice.enhanced_fx == N64_IMPACT_FX_ENHANCED);
		n64_modifiers_set(FALSE, FALSE);
		n64_golden_reset();
		n64_firefight_stop();
		n64_bots_stop();
		player_spawn_count = 1;
		snprintf(map_name, sizeof(map_name), "levels\\test\\%s\\%s", folder, folder);
		main_set_map_name(map_name);
		main_disallow_persistent_storage();
		n64_gamepad_ports[0] = n64_choice.ports[0];
		n64_gamepad_players = 1;
		for (port = 0; port < 4 && used < 4; port++)
		{
			if (port != n64_choice.ports[0])
				n64_gamepad_ports[used++] = port;
		}
		n64_online_game_reset();
		n64_online_begin(n64_choice.ports[0]);
		snprintf(line, sizeof(line), "n64: online game on %s (%s), team %d", map_name,
			n64_choice.online_teams ? "team slayer" : "slayer", n64_choice.online_team);
		n64_log(line);
		return;
	}
#endif

#ifdef HALO_N64_CAMPAIGN
	/* a campaign level: no game engine (Halo's campaign), the difficulty,
	one player; its squads and checkpoints are n64_campaign.c's */
	if (n64_choice.campaign)
	{
		extern int n64_gamepad_ports[4];
		int port;

		n64_pro_weapons = FALSE;
		game_set_game_variant(NULL);
		main_set_difficulty((short)PIN(n64_choice.difficulty, 0, 3));
		n64_firefight_stop();
		n64_bots_stop();
		n64_campaign_begin(n64_choice.difficulty);
		player_spawn_count = (short)PIN(n64_choice.player_count, 1, 2);
		snprintf(map_name, sizeof(map_name), "levels\\%s\\%s", folder, folder);
		main_set_map_name(map_name);
		main_disallow_persistent_storage();
		n64_gamepad_ports[0] = n64_choice.ports[0];
		n64_gamepad_players = player_spawn_count;
		for (port = 0; port < 4; port++)
		{
			if (port != n64_choice.ports[0])
			{
				n64_gamepad_ports[1] = port;
				break;
			}
		}
		snprintf(line, sizeof(line), "n64: campaign %s, difficulty %d", map_name, n64_choice.difficulty);
		n64_log(line);
		return;
	}
	n64_campaign_stop();
#endif

	/* Firefight: team slayer, every player on the red team, no score to
	reach; the waves are n64_firefight.c's */
	{
		/* (a Pro variant: its plain one, everyone starting with a pistol
		and an assault rifle -- n64_game_pro_weapons) */
		char variant_name[32];
		char const *name = n64_choice.firefight ? "team_slayer" : n64_menu_game_variant(n64_choice.game_type);
		int length;

		screen_cheat = strstr(name, "screen_cheat") != NULL;
		if (screen_cheat)
			name = n64_menu_game_teams(n64_choice.game_type) ? "team_slayer" : "slayer";
		length = (int)strlen(name);
		n64_pro_weapons = length > 4 && !strcmp(name + length - 4, "_pro");
		snprintf(variant_name, sizeof(variant_name), "%.*s", n64_pro_weapons ? length - 4 : length, name);
		variant = *game_engine_get_variant_by_name(&temporary_variant, variant_name);
	}
	/* SHIELDS OFF: Halo's own NO SHIELDS game option, for every game type
	(game_engine.c holds each player's shield at 0; Halo's HUD shows no
	shield meter). Firefight keeps its shields */
	if (!n64_choice.firefight && n64_choice.no_shields)
		SET_FLAG(variant.universal_variant.flags, _game_variant_no_shields_bit, TRUE);
	/* FRIENDLY FIRE OFF: the N64's own bit (damage.c: a teammate's hits take
	nothing; nothing to do in a game without teams). Firefight, whose setup has
	no such row, stays as it was. Always written: Team Oddball's variant leaves
	the flags past Halo's undefined (game_engine.c) */
	SET_FLAG(variant.universal_variant.flags, _game_variant_n64_no_friendly_fire_bit,
		!n64_choice.firefight && n64_choice.no_friendly_fire);
	/* MOTION TRACKER OFF: Halo's OTHER PLAYERS ON RADAR off (game_engine.c:
	no player or bot on any tracker; the menu's game types then draw no
	tracker at all; the bots sense none, n64_bots.c).
	Firefight keeps its tracker */
	if (!n64_choice.firefight && n64_choice.no_tracker)
		variant.universal_variant.flags &= ~FLAG(_game_variant_draw_object_in_motion_sensor_bit);

	if (n64_choice.firefight)
		variant.universal_variant.score_to_win = N64_SCORE_TO_WIN_NONE;
	else if (n64_choice.score > 0)
		variant.universal_variant.score_to_win = n64_choice.score;
	/* Native set zero admits every vehicle in the map palette. Defaults and
	the original Rocket Hogs mode retain the game type's existing filter. */
	if (!n64_choice.firefight &&
		(n64_choice.vehicle_set == N64_VEHICLES_ALL_MAP || n64_choice.vehicle_set == N64_VEHICLES_ALL_ROCKET))
		variant.universal_variant.vehicle_set = 0;
	/* NONE: Halo's own vehicle set 1 (game_engine.c's filter makes every map
	vehicle NONE; Race's set "none"). Firefight keeps its own */
	if (!n64_choice.firefight && n64_choice.vehicle_set == N64_VEHICLES_NONE)
		variant.universal_variant.vehicle_set = 1;
	/* Screen Cheat: Halo's OTHER PLAYERS ON RADAR and FRIEND INDICATORS ON
	SCREEN off -- no motion sensor (in Slayer, without its blips, none at
	all: game_engine.c) and no teammates' markers; the bodies are the
	program's (n64_render_game.c), the shadows and the bots' notice its
	module's */
	if (screen_cheat)
	{
		variant.universal_variant.flags &= ~(FLAG(_game_variant_draw_object_in_motion_sensor_bit) |
			FLAG(_game_variant_unknown1_bit));
		n64_screen_cheat_begin(TRUE);
	}
	game_set_game_variant(&variant);
	n64_particles_set_enhanced(n64_choice.enhanced_fx == N64_IMPACT_FX_ENHANCED);
	n64_modifiers_set(!n64_choice.firefight && n64_choice.big_head, !n64_choice.firefight && n64_choice.paintball);
	n64_golden_reset();
	if (n64_choice.firefight)
	{
		n64_firefight_begin(n64_choice.difficulty, n64_choice.player_count);
		n64_bots_stop();
	}
	else
	{
		n64_firefight_stop();
		/* (as many as the menu offers: from 9 on, slow, each biped ~2.7 ms
		of a tick) */
		n64_bots_begin(PIN(n64_choice.bots, 0, n64_most_bots(n64_choice.player_count)), n64_choice.bot_skill,
			n64_menu_game_teams(n64_choice.game_type));
	}
	player_spawn_count = (short)n64_choice.player_count;
	snprintf(map_name, sizeof(map_name), "levels\\test\\%s\\%s", folder, folder);
	main_set_map_name(map_name);
	main_disallow_persistent_storage();
	{
		/* the game's controllers 0 to n-1 are the players' ports */
		extern int n64_gamepad_ports[4];
		int used = 0, i, port;

		for (i = 0; i < n64_choice.player_count; i++)
		{
			n64_gamepad_ports[i] = n64_choice.ports[i];
			used |= 1 << n64_choice.ports[i];
		}
		n64_gamepad_players = n64_choice.player_count;
		for (port = 0; port < 4 && i < 4; port++)
		{
			if (!(used & (1 << port)))
				n64_gamepad_ports[i++] = port;
		}
	}
	snprintf(line, sizeof(line), "n64: %s on %s, %d players, %d bots, score %d",
		n64_choice.firefight ? "firefight" : n64_menu_game_variant(n64_choice.game_type),
		map_name, n64_choice.player_count, n64_choice.firefight ? 0 : n64_choice.bots, n64_choice.score);
	n64_log(line);
}

void n64_game_setup(
	void)
{
	char name[32];
	char difficulty[8];
	int i;

	/* ai_debug_initialize's defaults (the AI is left out) */
	ai_debug.selected_actor_index = NONE;
	ai_debug.selected_squad_index = NONE;

	/* testing (port.json flag "debug_map=<map>", or "autotest"): straight
	into a two-player game; else main.c starts at the menu */
	name[0] = 0;
	if (!n64_debug_text("debug_map", name, sizeof(name)) && !n64_debug_flag("autotest"))
		return;
	n64_choice.map = n64_menu_map_from_folder(name[0] ? name : "wizard");
	if (n64_choice.map < 0)
		n64_choice.map = n64_menu_map_from_folder("wizard");
	/* (a map pack's, without the menu that loads it) */
	if (!n64_pack_load(n64_choice.map, NULL))
		return;
	n64_choice.game_type = 0;
	n64_choice.score = 0;
	/* (port.json flag "debug_firefight=<difficulty>": a Firefight game) */
	n64_choice.firefight = n64_debug_text("debug_firefight", difficulty, sizeof(difficulty)) != 0;
	n64_choice.difficulty = n64_choice.firefight ? atoi(difficulty) : 0;
	/* (port.json flag "debug_players=<1-4>": another count) */
	n64_choice.player_count = n64_debug_text("debug_players", name, sizeof(name)) ? PIN(atoi(name), 1, 4) :
		N64_TEST_PLAYER_COUNT;
	/* (port.json flags "debug_bots=<n>", "debug_bot_skill=<0-3>") */
	n64_choice.bots = n64_debug_text("debug_bots", name, sizeof(name)) ? PIN(atoi(name), 0, N64_MAXIMUM_BOTS) : 0;
	n64_choice.bot_skill = n64_debug_text("debug_bot_skill", name, sizeof(name)) ? PIN(atoi(name), 0, 3) : 1;
	/* (port.json flag "debug_game_type=<n>": the menu's game type) */
	if (n64_debug_text("debug_game_type", name, sizeof(name)))
		n64_choice.game_type = atoi(name);
	if (n64_debug_text("debug_weapons", name, sizeof(name)))
#ifdef HALO_N64_PC_EXPANSION
		n64_choice.weapon_set = PIN(atoi(name), 0, N64_WEAPONS_PC_ADDITIVE);
#else
		n64_choice.weapon_set = PIN(atoi(name), 0, 3);
#endif
	if (n64_debug_text("debug_vehicles", name, sizeof(name)))
		n64_choice.vehicle_set = PIN(atoi(name), 0, N64_VEHICLES_COUNT - 1);
#ifdef HALO_N64_CAMPAIGN
	/* (the campaign cartridge: its level for one player, as the menu starts
	it; port.json flag "debug_campaign=<difficulty 0-3>", normal without) */
	n64_choice.campaign = TRUE;
	n64_choice.firefight = FALSE;
	n64_choice.player_count = 1;
	n64_choice.difficulty = n64_debug_text("debug_campaign", difficulty, sizeof(difficulty)) ?
		PIN(atoi(difficulty), 0, 3) : 1;
#endif
	n64_choice.big_head = n64_debug_flag("debug_big_head");
	n64_choice.paintball = n64_debug_flag("debug_paintball");
	/* (port.json flag "debug_no_shields": SHIELDS OFF) */
	n64_choice.no_shields = n64_debug_flag("debug_no_shields");
	/* (port.json flag "debug_no_friendly_fire": FRIENDLY FIRE OFF) */
	n64_choice.no_friendly_fire = n64_debug_flag("debug_no_friendly_fire");
	/* (port.json flag "debug_no_tracker": MOTION TRACKER OFF) */
	n64_choice.no_tracker = n64_debug_flag("debug_no_tracker");
	if (n64_debug_flag("debug_golden_style"))
		for (i = 0; i < 4; i++) n64_controls[i].scheme = N64_SCHEME_GOLDEN_STYLE;
	/* (port.json flags "debug_high_detail", "debug_ultra_detail": the 3D in
	high detail, 640x240, or ultra, 480i) */
	n64_render_set_high_detail(n64_debug_flag("debug_ultra_detail") ? N64_DETAIL_ULTRA :
		n64_debug_flag("debug_high_detail") ? N64_DETAIL_HIGH : 0);
	/* (port.json flag "debug_hud_detail": HUD RESOLUTION high detail, the HUD
	at 640x240) */
	n64_render_set_hud_detail(n64_debug_flag("debug_hud_detail"));
	/* (port.json flag "debug_no_counter": no frames-a-second counter, as
	the menu's setting off leaves it: for pictures) */
	if (n64_debug_flag("debug_no_counter"))
		n64_render_show_counter(0);
	for (i = 0; i < 4; i++)
	{
		static short const colors[4] = {2, 3, 6, 5};

		n64_choice.ports[i] = i;
		n64_choice.teams[i] = i & 1;
		n64_choice.colors[i] = colors[i];
	}
	n64_game_start();
}

/* testing (port.json flag "debug_cycle=<seconds>"): after so many seconds
of a game, back to the menu, which starts the next map by itself
(n64_menu_run): every map in turn, through the menu as a player goes, the
maps' memory used and given back each time */
void n64_game_cycle_frame(
	void)
{
	static int seconds = -1;
	static unsigned long long start;
	char text[16];

	if (seconds < 0)
		seconds = n64_debug_text("debug_cycle", text, sizeof(text)) ? atoi(text) : 0;
	if (!seconds)
		return;
	if (!start)
		start = n64_microseconds();
	if (n64_microseconds() - start > (unsigned long long)seconds * 1000000ULL)
	{
		start = 0;
		main_goto_main_menu();
	}
}

/* ---------- the menu's games (main.c's main_menu_load, HALO_N64) */

/* A game's end, three steps (n64_score_table.h names the table and the
report):
1. the ending table, each view's own (postgame state 1, 7 seconds; the
   sound fades from its fifth second, n64_sound_game.c);
2. the carnage report, one view with no world (states 2 and 3), until a
   player's A or START (the menu's setup screen with the game's choices:
   no results of its own -- the report showed them) or B (the menu's
   title), taken once its prompt is up, 13 seconds after the end
   (game_engine.c; no time-out, as Halo's);
3. the menu.
Firefight shows neither: its results (the wave reached, the score, each
player's Covenant) are the menu's results page, then setup. The pause
menu's MAIN MENU goes to the menu's title, no table. */
/* (Firefight's lines: the wave, the score, then 4 players) */
#define N64_RESULT_LINES 6

static char n64_result_text[N64_RESULT_LINES][64];
static char const *n64_result_lines[N64_RESULT_LINES];
static int n64_result_count;

/* the pause menu's MAIN MENU chosen (or the report's B): no results, the
menu's title */
static boolean n64_quit_to_title;

/* the carnage report's presses (n64_pause_input_step, which takes the
pads' presses each frame): A or START 1, B 2 */
static int n64_report_pressed;

/* whether the report stands: its view shows no world (n64_render_game.c
render_frame), so the objects rest (objects.c objects_update). As it begins
game_engine.c kills every player's unit, but who had not died in the match is
born again at once (game_engine_should_spawn_player), and the bots among them
would play on there. An online game goes on as it does for its other players */
int n64_game_report_stands(
	void)
{
#ifdef HALO_N64_ONLINE
	return 0;
#else
	return n64_game_engine_postgame_state() >= 2 && !n64_firefight_active();
#endif
}

/* game_engine.c's: the report's presses since the last call (0 none) */
int n64_game_report_take(
	void)
{
	int pressed = n64_report_pressed;

	n64_report_pressed = 0;
	return pressed;
}

/* game_engine.c's: the report's B, to the menu's title (an online game's
end goes back to ONLINE all the same: n64_game_results) */
void n64_game_quit_to_title(
	void)
{
#ifdef HALO_N64_ONLINE
	if (n64_choice.online)
		return;
#endif
	n64_quit_to_title = TRUE;
}

static void n64_ascii(
	char *out,
	int size,
	wchar_t const *text)
{
	int i;

	for (i = 0; i + 1 < size && text && text[i]; i++)
		out[i] = text[i] < 128 ? (char)(text[i] >= 'a' && text[i] <= 'z' ? text[i] - 32 : text[i]) : '?';
	out[i] = 0;
}

/* ---------- the scoreboard (the pause menu's) */

/* a row ahead of another: in a team game the leading team's first (red
when tied), then by score, kills and fewest deaths */
static boolean n64_score_ahead(
	struct n64_score_row const *row,
	long score,
	struct n64_score_row const *other,
	long other_score,
	short first_team)
{
	if (row->team >= 0 && other->team >= 0 && row->team != other->team)
		return row->team == first_team;
	if (score != other_score)
		return score > other_score;
	if (row->kills != other->kills)
		return row->kills > other->kills;
	return row->deaths < other->deaths;
}

/* every player and bot of the game as the scoreboard's rows, sorted */
static int n64_score_rows(
	struct n64_score_row *rows,
	int maximum)
{
	struct data_iterator iterator;
	struct player_datum *player;
	long scores[N64_SCORE_ROWS];
	boolean teams;
	short first_team;
	int count = 0;

	if (!game_engine)
		return 0;
	teams = game_engine_has_teams();
	first_team = teams && game_engine->get_player_score &&
		game_engine_get_team_score(1) > game_engine_get_team_score(0) ? 1 : 0;
	if (maximum > N64_SCORE_ROWS)
		maximum = N64_SCORE_ROWS;
	data_iterator_new(&iterator, player_data);
	while ((player = data_iterator_next(&iterator)) != NULL && count < maximum)
	{
		long player_index = iterator.datum_index;
		struct n64_score_row row;
		wchar_t score_text[32];
		long score;
		int at;

		csmemset(&row, 0, sizeof(row));
		/* the players on the controllers by the names they chose (their
		Halo names, in capitals as the bots' here), else their port, as the
		menu names them; the bots by their names (n64_bots.c) */
		row.human = player->local_player_index >= 0 && player->local_player_index < 4;
		if (row.human && n64_game_player_name(player->local_player_index))
			n64_ascii(row.name, sizeof(row.name), player->name);
		else if (row.human)
			snprintf(row.name, sizeof(row.name), "PLAYER %d", n64_choice.ports[player->local_player_index] + 1);
		else
		{
			const char *full_name = n64_bots_display_name(player_index);
			if (full_name)
				snprintf(row.name, sizeof(row.name), "%s", full_name);
			else
				n64_ascii(row.name, sizeof(row.name), player->name);
		}
		csmemset(score_text, 0, sizeof(score_text));
		if (game_engine->format_player_score)
			game_engine->format_player_score(player_index, score_text);
		n64_ascii(row.score, sizeof(row.score), score_text);
		row.kills = player->statistics.kills[0];
		row.deaths = player->statistics.deaths;
		row.team = teams ? (signed char)(player->team_index & 1) : -1;
		/* (the Spartan's colour without teams, and its shade) */
		if (N64_PLAYER_COLOURS && !teams)
		{
			row.colour = (unsigned char)(PIN(player->network_player_data.primary_color_index, 0, N64_COLOURS - 1) + 1);
			row.shade = (unsigned char)n64_game_colour_earlier(player);
		}
		score = game_engine->get_player_score ?
			game_engine->get_player_score(player_index, _get_score_individual) : row.kills;
		for (at = count; at > 0 && n64_score_ahead(&row, score, &rows[at - 1], scores[at - 1], first_team); at--)
		{
			rows[at] = rows[at - 1];
			scores[at] = scores[at - 1];
		}
		rows[at] = row;
		scores[at] = score;
		count++;
	}
	return count;
}

/* the game that just ended, for the menu: Firefight's results page; after
any other game none (the carnage report showed the scores: the menu opens
on its setup screen) */
void n64_game_results(
	void)
{
	int count;

	n64_result_count = 0;
	if (n64_quit_to_title)
	{
		/* (left from the pause menu: straight to the menu's title) */
		n64_quit_to_title = FALSE;
		n64_choice.to_title = TRUE;
		return;
	}
#ifdef HALO_N64_ONLINE
	if (n64_choice.online)
	{
		/* (an online game: back to ONLINE, the Link's game list; its scores
		were the Link's game's) */
		n64_online_end();
		n64_choice.online = FALSE;
		n64_choice.to_online = TRUE;
		return;
	}
#endif
	if (n64_firefight_active())
	{
		n64_result_count = n64_firefight_results(n64_result_text, N64_RESULT_LINES);
		for (count = 0; count < n64_result_count; count++)
			n64_result_lines[count] = n64_result_text[count];
	}
}

/* ---------- the pause menu: START during a game stops its clock and shows
the scoreboard over it (n64_hud_pause), every player and bot; START (or B)
goes back to the game. Controls is selected first; left/right selects it,
Color (where the players choose their colours) or Main Menu, A opens it.
Every joined pad edits only its own Controls panel, or its own colour on the
Color page (n64_pause_colour_step); B returns to the scoreboard, START
resumes. Meanwhile the
game's gamepads read as untouched, its sounds are silent and the Rumble
Paks still; the frames go on being drawn (main_loop draws a paused game) */

static boolean n64_paused;
/* (n64_pause_controls: the page open, 0 none, 1 Controls, 2 Color) */
static int n64_pause_controls, n64_pause_selected;
static int n64_pause_control_rows[4];
/* (the scoreboard's scroll (n64_pause_screen's row_scroll), and the rows
it could not show at the last frame: while there are some, up and down
scroll the rows, left and right alone step the options) */
static int n64_pause_row_scroll, n64_pause_rows_hidden;
static signed char n64_pause_stick[4];
static unsigned long long n64_pause_repeat[4];

/* Identity is a physical controller port, never a combined button mask.
Only joined players can pause or edit their own saved controls. */
static int n64_pause_player(int port)
{
	int i;
	for (i = 0; i < n64_choice.player_count; i++)
		if (n64_choice.ports[i] == port) return i;
	return -1;
}

static unsigned short n64_pause_directions(int port)
{
	struct n64_pad pad;
	unsigned long long now = n64_microseconds();
	int direction;
	n64_input_get(port, &pad);
	direction = pad.stick_y > 50 ? 1 : pad.stick_y < -50 ? 2 :
		pad.stick_x < -50 ? 3 : pad.stick_x > 50 ? 4 : 0;
	if (!direction) { n64_pause_stick[port] = 0; return 0; }
	if (direction == n64_pause_stick[port] && now < n64_pause_repeat[port]) return 0;
	n64_pause_repeat[port] = now + (direction != n64_pause_stick[port] ? 330000 : 130000);
	n64_pause_stick[port] = direction;
	return direction == 1 ? N64_BUTTON_D_UP : direction == 2 ? N64_BUTTON_D_DOWN :
		direction == 3 ? N64_BUTTON_D_LEFT : N64_BUTTON_D_RIGHT;
}

/* whether the scoreboard offers COLOR, between CONTROLS and MAIN MENU: not
in an online game (the N64 sends the Link no colour) nor a campaign, nor in
a team game (Firefight's too), where Halo's armour is the team's whatever
the player's (game_engine_player_get_change_color) */
static int n64_pause_colours(void)
{
	return N64_PLAYER_COLOURS && !n64_choice.online && !n64_choice.campaign &&
		!(game_engine && game_engine_has_teams());
}

/* the index-th player on a controller (NULL: none) */
static struct player_datum *n64_pause_local_player(int index)
{
	struct data_iterator iterator;
	struct player_datum *player;

	data_iterator_new(&iterator, player_data);
	while ((player = data_iterator_next(&iterator)) != NULL)
		if (player->local_player_index == index) return player;
	return NULL;
}

/* the player's next or last colour (any of Halo's, as its colour picker
offers them: another player's too), at once: the player's own, which its
next unit takes (game_engine_player_get_change_color), its unit's now
(base_change_colors[0]: the colour its model and first-person arms are
drawn in), the game's start's, and the port's saved choice
(n64_controls_save). The other players' units too: their shades
(n64_game_player_shade) follow who shares a colour */
static void n64_pause_colour_step(int index, int port, int step)
{
	struct player_datum *player = n64_pause_local_player(index);
	struct data_iterator iterator;
	struct unit_datum *unit;
	int colour;

	if (!player) return;
	colour = (PIN(player->network_player_data.primary_color_index, 0, N64_COLOURS - 1) + step + N64_COLOURS) %
		N64_COLOURS;
	player->network_player_data.primary_color_index = (short)colour;
	n64_choice.colors[index] = colour;
	n64_controls[port].colour = (unsigned char)(colour + 1);
	data_iterator_new(&iterator, player_data);
	while ((player = data_iterator_next(&iterator)) != NULL)
	{
		unit = player->local_player_index >= 0 && player->local_player_index < 4 && player->unit_index != NONE ?
			unit_try_and_get(player->unit_index) : NULL;
		if (unit)
			game_engine_player_get_change_color(&unit->object.base_change_colors[0], iterator.datum_index);
	}
}

static void n64_pause_controls_input(int port, unsigned short pressed)
{
	int *row, step;
	if (n64_pause_player(port) < 0) return;
	row = &n64_pause_control_rows[port];
	if (pressed & N64_BUTTON_D_UP) *row = (*row + CONTROL_COUNT - 1) % CONTROL_COUNT;
	else if (pressed & N64_BUTTON_D_DOWN) *row = (*row + 1) % CONTROL_COUNT;
	step = pressed & N64_BUTTON_D_LEFT ? -1 : pressed & (N64_BUTTON_D_RIGHT | N64_BUTTON_A) ? 1 : 0;
	if (step) n64_controls_step(port, *row, step,
		!!(pressed & N64_BUTTON_A) && !(pressed & (N64_BUTTON_D_LEFT | N64_BUTTON_D_RIGHT)));
}

static void n64_pause_end(
	void)
{
	n64_paused = FALSE;
	n64_pause_controls = 0;
	n64_controls_save();
	/* (the pause screens' font, only while paused: freed once the RDP has
	drawn the last pause frame, the CPU not waiting for it) */
	n64_hud_pause_font_release(1);
	/* Aim is transient, but other players' crouch toggles survive a pause. */
	n64_golden_reset();
	{
		int p;
		for (p = 0; p < 4; p++)
		{
			struct n64_pad pad;
			n64_input_get(p, &pad);
			n64_controls[p].last_buttons = pad.held;
		}
	}
	/* (nor is a press made in the pause the game's) */
	n64_input_clear_pressed();
	game_time_set_paused(FALSE);
	n64_sound_pause(0);
}

/* the pause's input: START begins or ends the pause, the pads step the
menu. Each frame before its views are drawn (n64_game_pause_input), so that
their HUD knows whether a pause screen covers the frame (Halo's messages are
left out under it: n64_render_set_pause_covered) */
static void n64_pause_input_step(
	void)
{
	unsigned short pressed = 0, presses[4], report = 0;
	int port;

	n64_input_poll();
	for (port = 0; port < 4; port++)
	{
		presses[port] = n64_input_take_pressed(port);
		if (n64_pause_player(port) >= 0) pressed |= presses[port];
		/* (a two-controller player's other START too) */
		else if (n64_input_partner_of(port) >= 0) pressed |= presses[port] & N64_BUTTON_START;
		/* (the carnage report: A, B or START from any player's controller, a
		two-controller player's other one too) */
		if (n64_pause_player(port) >= 0 || n64_input_partner_of(port) >= 0)
			report |= presses[port] & (N64_BUTTON_A | N64_BUTTON_B | N64_BUTTON_START);
	}
	if (!n64_paused)
	{
		/* (a game being played: not its end, the results coming) */
		boolean playing = game_engine_running() && n64_game_engine_postgame_state() == 0;

		/* (the carnage report's A or START, B: game_engine.c takes them) */
		if (game_engine_running() && n64_game_engine_postgame_state() >= 2)
			n64_report_pressed = report & (N64_BUTTON_A | N64_BUTTON_START) ? 1 :
				report & N64_BUTTON_B ? 2 : n64_report_pressed;

#ifdef HALO_N64_CAMPAIGN
		playing = playing || n64_campaign_active();
#endif
		if (!(pressed & N64_BUTTON_START) || n64_input_blocked || !game_in_progress() || !playing ||
			game_time_get() < 3)
		{
			return;
		}
		n64_paused = TRUE;
		n64_input_blocked = 1;
#ifdef HALO_N64_ONLINE
		/* (an online game's clock is the Link's game's: it goes on, the
		player standing meanwhile; the scoreboard is the Link's game's) */
		if (!n64_choice.online)
#endif
		{
			game_time_set_paused(TRUE);
			n64_sound_pause(1);
		}
		n64_pause_controls = 0;
		n64_pause_selected = 0;
		n64_pause_row_scroll = N64_PAUSE_ROW_START;
		n64_pause_rows_hidden = 0;
		memset(n64_pause_stick, 0, sizeof(n64_pause_stick));
		pressed = 0;
		memset(presses, 0, sizeof(presses));
	}
	else if ((pressed & N64_BUTTON_START) || (!n64_pause_controls && (pressed & N64_BUTTON_B)))
	{
		n64_pause_end();
		n64_input_blocked = 0;
		return;
	}
	else if (n64_pause_controls)
	{
		if (pressed & N64_BUTTON_B)
		{
			n64_controls_save();
			n64_pause_controls = 0;
		}
		else
			for (port = 0; port < 4; port++)
			{
				unsigned short buttons = presses[port] | n64_pause_directions(port);
				int index = n64_pause_player(port);

				/* (the Color page: left, right or A steps the pad's own
				player's colour) */
				if (N64_PLAYER_COLOURS && n64_pause_controls == 2 && index >= 0 &&
					(buttons & (N64_BUTTON_D_LEFT | N64_BUTTON_D_RIGHT | N64_BUTTON_A)))
					n64_pause_colour_step(index, port, buttons & N64_BUTTON_D_LEFT ? -1 : 1);
				else if (n64_pause_controls == 1)
					n64_pause_controls_input(port, buttons);
			}
	}
	else
	{
		for (port = 0; port < 4; port++)
		{
			unsigned short buttons;
			if (n64_pause_player(port) < 0) continue;
			buttons = presses[port] | n64_pause_directions(port);
			/* (a step left or right, stopping at either end; the last
			option is Main Menu. Up and down the same, unless the rows
			scroll: then a row up or down, n64_hud_pause keeping it in range) */
			if (n64_pause_rows_hidden && (buttons & N64_BUTTON_D_UP))
				n64_pause_row_scroll--;
			else if (n64_pause_rows_hidden && (buttons & N64_BUTTON_D_DOWN))
				n64_pause_row_scroll++;
			else if (buttons & (N64_BUTTON_D_LEFT | N64_BUTTON_D_UP)) n64_pause_selected = MAX(n64_pause_selected - 1, 0);
			else if (buttons & (N64_BUTTON_D_RIGHT | N64_BUTTON_D_DOWN))
				n64_pause_selected = MIN(n64_pause_selected + 1, 1 + n64_pause_colours());
			if (!(buttons & N64_BUTTON_A)) continue;
			if (n64_pause_selected < 1 + n64_pause_colours()) n64_pause_controls = n64_pause_selected + 1;
			else
			{
				n64_pause_end();
#ifdef HALO_N64_ONLINE
				/* (an online game: the Link leaves it too; back to ONLINE) */
				if (n64_choice.online)
				{
					extern void n64_link_leave(void);

					n64_input_blocked = 0;
					n64_link_leave();
					n64_online_end();
					main_goto_main_menu();
					return;
				}
#endif
				n64_quit_to_title = TRUE;
				main_goto_main_menu();
				return;
			}
			break;
		}
	}
}

/* (the input taken this frame: n64_game_pause_frame then draws) */
static boolean n64_pause_input_taken;

/* render_frame's (n64_render_game.c), each frame before its views */
void n64_game_pause_input(
	void)
{
	n64_pause_input_step();
	n64_pause_input_taken = TRUE;
	n64_render_set_pause_covered(n64_paused);
}

/* render_frame_present's (n64_render_game.c), each frame before it is shown:
the pause screen (its input taken first where render_frame did not) */
void n64_game_pause_frame(
	void)
{
	struct n64_score_row rows[N64_SCORE_ROWS];
	struct n64_pause_screen screen;
	char note[64];
	int port;

	if (!n64_pause_input_taken)
		n64_game_pause_input();
	n64_pause_input_taken = FALSE;
	if (!n64_paused)
		return;
	for (port = 0; port < 4; port++)
		n64_input_rumble(port, 0.f, 0.f);
	if (N64_PLAYER_COLOURS && n64_pause_controls == 2)
	{
		signed char colours[4];
		int i;

		for (i = 0; i < n64_choice.player_count && i < 4; i++)
			colours[i] = (signed char)PIN(n64_choice.colors[i], 0, N64_COLOURS - 1);
		n64_hud_pause_colours(n64_choice.ports, n64_choice.player_count, colours);
		return;
	}
	if (n64_pause_controls)
	{
		n64_hud_pause_controls(n64_choice.ports, n64_choice.player_count, n64_pause_control_rows);
		return;
	}

#ifdef HALO_N64_ONLINE
	if (n64_choice.online)
	{
		/* (the Link's game's players and scores, n64_link.c's SCORES) */
		const struct n64_online_scores *scores = n64_online_scores();
		static char title[32];

		snprintf(title, sizeof(title), "%s", scores->valid && scores->game[0] ? scores->game : "ONLINE");
		screen.title = title;
		if (scores->valid && scores->teams)
			snprintf(note, sizeof(note), "RED %ld   BLUE %ld   (%d PLAYERS)", scores->red, scores->blue, scores->total);
		else
			snprintf(note, sizeof(note), "%s   %d PLAYERS", n64_menu_map_name(n64_choice.map), scores->valid ? scores->total : 1);
		screen.note = note;
		screen.rows = scores->rows;
		screen.row_count = scores->valid ? scores->count : 0;
		screen.selected = n64_pause_selected;
		screen.options = 2;
		screen.row_scroll = &n64_pause_row_scroll;
		n64_pause_rows_hidden = n64_hud_pause(&screen);
		return;
	}
#endif
	screen.title = "PAUSED";
	screen.note = NULL;
	if (n64_firefight_status(note, sizeof(note)))
		screen.note = note;
#ifdef HALO_N64_CAMPAIGN
	else if (n64_campaign_status(note, sizeof(note)))
		screen.note = note;
#endif
	else if (game_engine && game_engine_has_teams() && game_engine->get_player_score)
	{
		long red = game_engine_get_team_score(0), blue = game_engine_get_team_score(1);
		long engine = game_engine_get_variant()->game_engine_index;

		/* (kills and flags as numbers; times and laps only who leads) */
		if (engine == game_engine_slayer || engine == game_engine_ctf)
			snprintf(note, sizeof(note), "RED %ld   BLUE %ld", red, blue);
		else
			snprintf(note, sizeof(note), "%s", red == blue ? "TEAMS TIED" : red > blue ? "RED TEAM LEADS" : "BLUE TEAM LEADS");
		screen.note = note;
	}
	else
	{
		snprintf(note, sizeof(note), "%s", n64_menu_map_name(n64_choice.map));
		screen.note = note;
	}
	screen.rows = rows;
	screen.row_count = n64_score_rows(rows, N64_SCORE_ROWS);
	screen.selected = n64_pause_selected;
	screen.options = 2 + n64_pause_colours();
	screen.row_scroll = &n64_pause_row_scroll;
	n64_pause_rows_hidden = n64_hud_pause(&screen);
}

/* the menu, then the game it chose */
void n64_game_menu(
	void)
{
	int count = n64_result_count;

	n64_result_count = 0;
	/* (a game left while paused: its pause screens' font freed) */
	n64_hud_pause_font_release(0);
	n64_menu_run(&n64_choice, n64_result_lines, count);
	n64_game_start();
	/* (nothing of the last game's pause carried into this one) */
	n64_paused = FALSE;
	n64_quit_to_title = FALSE;
	n64_input_blocked = 0;
	n64_input_clear_pressed();
	n64_sound_pause(0);
}

/* game_engine_postspawn_player_update's (game_engine.c, HALO_N64): in a
Pro variant a new unit gets a pistol (in hand) and an assault rifle instead
of the map's starting weapons; FALSE otherwise */
boolean n64_game_pro_weapons(
    long unit_index)
{
	static char const *const loadouts[3][2] = {
		{ "weapons\\pistol\\pistol", "weapons\\assault rifle\\assault rifle" },
		{ "weapons\\plasma_cannon\\plasma_cannon", "weapons\\pistol\\pistol" },
		{ "weapons\\flamethrower\\flamethrower", "weapons\\pistol\\pistol" }
	};
	/* Optional world pickups use MAP DEFAULT's exact loadout policy,
	including its Pistol + AR override for Pro game variants. */
	int weapon_set =
#ifdef HALO_N64_PC_EXPANSION
		n64_choice.weapon_set == N64_WEAPONS_PC_ADDITIVE ? 0 :
#endif
		n64_choice.weapon_set;
	char const *const *names = loadouts[weapon_set > 1 ? PIN(weapon_set - 1, 0, 2) : 0];
	boolean first = TRUE;
	short i;
	char diagnostic[160];

	if ((!n64_pro_weapons && !weapon_set) || unit_index == NONE || n64_choice.firefight)
		return FALSE;
	/* Refuse a partial loadout: keep the map's starting weapons instead. */
	if (tag_loaded('weap', names[0]) == NONE || tag_loaded('weap', names[1]) == NONE)
	{
		snprintf(diagnostic, sizeof(diagnostic), "n64: loadout %d missing tags %lx %lx", n64_choice.weapon_set, tag_loaded('weap', names[0]), tag_loaded('weap', names[1]));
		n64_log(diagnostic);
		return FALSE;
	}
	for (i = 0; i < 2; i++)
	{
		long definition_index = tag_loaded('weap', names[i]);
		struct object_placement_data placement_data;
		long weapon_index;

		if (definition_index == NONE)
			continue;
		object_placement_data_new(&placement_data, definition_index, NONE);
		weapon_index = object_new(&placement_data);
		if (weapon_index != NONE)
		{
			boolean added = unit_add_weapon_to_inventory(unit_index, weapon_index, first ? 2 : 0);
			if (n64_debug_flag("debug_weapon_showcase"))
			{
				snprintf(diagnostic, sizeof(diagnostic), "n64: loadout %d %s -> %s added %d", n64_choice.weapon_set, names[i], tag_get_name(object_get(weapon_index)->definition_index), added);
				n64_log(diagnostic);
			}
			if (added) first = FALSE;
			else object_delete(weapon_index);
		}
	}
	return !first;
}

long n64_game_vehicle_override(long definition_index)
{
	if (definition_index != NONE && !n64_choice.firefight &&
		(n64_choice.vehicle_set == N64_VEHICLES_ROCKET_HOGS || n64_choice.vehicle_set == N64_VEHICLES_ALL_ROCKET))
	{
		char const *name = tag_get_name(definition_index);
		if (name && !strncmp(name, "vehicles\\warthog\\", 17))
		{
			long rocket = tag_loaded('vehi', "vehicles\\rwarthog\\rwarthog");
			if (rocket != NONE) return rocket;
		}
	}
	return definition_index;
}

/* main.c's create_local_players: the index-th player's controller port,
Halo colour index and team */
void n64_game_local_player(
	long index,
	short *port,
	short *color,
	short *team)
{
	index = PIN(index, 0, 3);
	*port = (short)n64_choice.ports[index];
	*color = (short)n64_choice.colors[index];
	*team = (short)(n64_choice.firefight ? 0 :
		n64_menu_game_teams(n64_choice.game_type) ? n64_choice.teams[index] : index);
#ifdef HALO_N64_ONLINE
	if (n64_choice.online)
		*team = (short)(n64_choice.online_teams ? n64_choice.online_team & 1 : 0);
#endif
#ifdef HALO_N64_CAMPAIGN
	if (n64_choice.campaign)
		*team = 1; /* _game_team_player: n64_campaign.c's Marines */
#endif
}

/* the name the index-th player on the controllers chose on the setup
page, in the list's own case (NULL: none -- PLAYER and the port's number --
or an online game, a campaign) */
__attribute__((cold)) char const *n64_game_player_name(
	long index)
{
	int name, i;

	if (!N64_PLAYER_NAMES || n64_choice.online || n64_choice.campaign || index < 0 || index >= n64_choice.player_count ||
		index >= 4)
		return NULL;
	name = n64_controls[n64_choice.ports[index] & 3].name;
	/* (an earlier player's name: none -- only a test's roster, set up
	without the setup page's joins, can hold one twice) */
	for (i = 0; name && i < index; i++)
		if (n64_controls[n64_choice.ports[i] & 3].name == name)
			name = 0;
	return name ? n64_player_name(name - 1) : NULL;
}

/* main.c's create_local_players: the index-th player's Halo name (up to
11 letters), as n64_game_player_name has it; else left as it is */
__attribute__((cold)) void n64_game_local_player_name(
	long index,
	wchar_t *name)
{
	char const *chosen = n64_game_player_name(index);
	int c;

	for (c = 0; chosen && c < 11 && chosen[c]; c++)
		name[c] = (wchar_t)chosen[c];
	if (chosen)
		name[c] = 0;
}

/* whether a player of the game (or of the menu's setup, which sets
n64_choice up) holds the index-th name of the players' list (n64.h) */
__attribute__((cold)) int n64_game_name_held(
	int index)
{
	int i;

	for (i = 0; i < n64_choice.player_count && i < 4; i++)
		if (n64_controls[n64_choice.ports[i] & 3].name == index + 1)
			return 1;
	return 0;
}

/* how many players on the controllers before this one (in the menu's
order) have its colour, in a game without teams: the shade it is told apart
by (n64_colour_shade). 0 for a bot, and in a team game, Firefight, a
campaign or an online game, where colours are the team's or not the N64's */
static __attribute__((cold)) int n64_game_colour_earlier(
	struct player_datum const *player)
{
	struct data_iterator iterator;
	struct player_datum const *other;
	int earlier = 0;

	if (!N64_PLAYER_COLOURS || n64_choice.firefight || n64_choice.campaign || n64_choice.online ||
		(game_engine && game_engine_has_teams()) || player->local_player_index < 0 || player->local_player_index >= 4)
		return 0;
	data_iterator_new(&iterator, player_data);
	while ((other = data_iterator_next(&iterator)) != NULL)
		earlier += other->local_player_index >= 0 && other->local_player_index < player->local_player_index &&
			other->network_player_data.primary_color_index == player->network_player_data.primary_color_index;
	return earlier;
}

/* game_engine.c's game_engine_player_get_change_color, without teams: the
colour of a player's Spartan (its model and first-person arms) in its shade */
__attribute__((cold)) void n64_game_player_shade(
	long player_index,
	real_rgb_color *color)
{
	int earlier = n64_game_colour_earlier(player_get(player_index));
	unsigned long rgb;

	if (!N64_PLAYER_COLOURS || !earlier)
		return;
	rgb = (unsigned long)(PIN(color->red, 0.f, 1.f) * 255.f + 0.5f) << 16 |
		(unsigned long)(PIN(color->green, 0.f, 1.f) * 255.f + 0.5f) << 8 |
		(unsigned long)(PIN(color->blue, 0.f, 1.f) * 255.f + 0.5f);
	rgb = n64_colour_shade(rgb, earlier);
	color->red = ((rgb >> 16) & 0xFF) / 255.f;
	color->green = ((rgb >> 8) & 0xFF) / 255.f;
	color->blue = (rgb & 0xFF) / 255.f;
}

/* ---------- memory map */

static struct
{
	void *game_state;
	void *tag_cache;
	/* the game state's buffer, its GPU part (n64_game_state_trim) */
	unsigned long game_state_size, game_state_gpu_size;
} n64_memory;

void physical_memory_allocate(
	void)
{
	/* game_state.c allocates its own buffer (game_state_allocate_buffer) */
	return;
}

void physical_memory_verify(
	void)
{
	return;
}

void physical_memory_free(
	void)
{
	return;
}

void *physical_memory_get_game_state_base_address(
	void)
{
	return n64_memory.game_state;
}

void *physical_memory_get_tag_cache_base_address(
	void)
{
	return n64_memory.tag_cache;
}

void *physical_memory_get_texture_cache_base_address(
	void)
{
	return NULL;
}

void *physical_memory_get_sound_cache_base_address(
	void)
{
	return NULL;
}

/* ---------- the game state's buffer */

void *game_state_allocate_buffer(
	unsigned long address,
	unsigned long cpu_size,
	unsigned long gpu_size)
{
	(void)address;
	n64_memory.game_state = memalign(16, cpu_size + gpu_size);
	if (!n64_memory.game_state)
		n64_fatal("no memory for the game state");
	memset(n64_memory.game_state, 0, cpu_size + gpu_size);
	n64_memory.game_state_size = cpu_size + gpu_size;
	n64_memory.game_state_gpu_size = gpu_size;
	return n64_memory.game_state;
}

/* The buffer is HALO_PORT_GAME_STATE_CPU_SIZE, a ceiling; the game's
allocations are all made before the first map locks it (game_state.c,
HALO_N64), and the rest goes back to the heap here, once: the allocations
are made from the buffer's start (the GPU's part, from its end, is none on
the N64), and shrinking a block keeps it where it is. */
#define N64_GAME_STATE_SLACK 256

void n64_game_state_trim(
	unsigned long used)
{
	static boolean trimmed = FALSE;
	unsigned long size, before;
	void *block;
	char line[128];

	if (trimmed || !n64_memory.game_state || n64_memory.game_state_gpu_size)
		return;
	trimmed = TRUE;
	size = (used + N64_GAME_STATE_SLACK + 15) & ~15UL;
	if (size >= n64_memory.game_state_size)
		return;
	before = n64_heap_free();
	/* (libc's: the buffer is memalign's, and in the game's units realloc is
	cseries.h's debug_realloc) */
	block = (realloc)(n64_memory.game_state, size);
	if (block != n64_memory.game_state)
		n64_fatal("the game state moved when it was trimmed");
	snprintf(line, sizeof(line), "n64: game state %lu KB of %lu KB used, %lu KB given back to the heap",
		used / 1024, n64_memory.game_state_size / 1024, (n64_heap_free() - before) / 1024);
	n64_log(line);
	n64_memory.game_state_size = size;
	return;
}

void game_state_free_buffer(
	void)
{
	return;
}

void game_state_create_or_open_file(void) { return; }
void game_state_close_file(void) { return; }
boolean game_state_write_core(char const *name, void *buffer, long size) { (void)name; (void)buffer; (void)size; return FALSE; }
boolean game_state_read_core_header(char const *name, void *header, long size) { (void)name; (void)header; (void)size; return FALSE; }
boolean game_state_write_to_file(void) { return FALSE; }
void game_state_read_core(char const *name, void *buffer, long size) { (void)name; (void)buffer; (void)size; return; }

/* ---------- maps

An N64 map (tools/n64/convert.py): a 64-byte header, the image, then the
image offsets of its pointers. The image is copied into one allocation and
every pointer moved to it. */

struct n64_map_header
{
	char magic[4];
	unsigned long version;
	char name[32];
	unsigned long image_size;
	unsigned long relocation_count;
	unsigned long tag_header_offset;
	unsigned long structure_bsp_header_offset;
	unsigned long reserved[1];
	/* the bytes the converter left out of the image as data the game never
	reads (tools/n64/convert.py): the image was image_size + image_left_out
	before. The maps' home, each map's arena and the part of the home past
	the image are sized for that, so that the display and the level are made
	as they were for it; the bytes are the heap's once they are made
	(n64_map_give_back) */
	unsigned long image_left_out;
};

#define N64_MAP_VERSION 2
#ifdef HALO_N64_CAMPAIGN
#define N64_MAP_FORMAT_KIND 0x43503137UL /* CP17: campaign, 16-bit collision */
#else
#define N64_MAP_FORMAT_KIND 0x4D503137UL /* MP17: multiplayer, 16-bit collision */
#endif

typedef char n64_map_header_size_assert[sizeof(struct n64_map_header) == 64 ? 1 : -1];
typedef char n64_map_header_kind_offset_assert[offsetof(struct n64_map_header, reserved) == 56 ? 1 : -1];

static boolean n64_map_header_compatible(struct n64_map_header const *header)
{
	return !memcmp(header->magic, "H64M", 4) && header->version == N64_MAP_VERSION &&
		header->reserved[0] == N64_MAP_FORMAT_KIND && header->image_left_out < header->image_size;
}

static struct
{
	char name[32];
	byte *image;
	unsigned long image_size;
	struct n64_map_header header;
	/* the images' home (n64_map_home_reserve), and its size as reserved at
	boot (the largest image) */
	byte *home;
	unsigned long home_size, home_reserved;
	/* the end of the home kept for the map's image as it was before the
	converter's savings, until n64_map_give_back */
	unsigned long held;
	/* ... and given to the heap: taken back at the game's end */
	unsigned long given;
	/* ... and its start, taken for the level's geometry (n64_map_held_take):
	level bytes at home_size - held - bots - level, before and after the
	give-back */
	unsigned long level;
	/* ... and the bots' module and path memory after it (n64_map_held_bots) */
	unsigned long bots;
} n64_map;

/* The maps' images have a home of their own, made at boot (n64_main.c) from
the heap's bottom, the size of the largest map the menu offers: each image
goes in it, and nothing else does but display buffers lent while it has
room (n64_map_home_free_part, n64_render.c), so that no block the menu or a
game leaves behind -- whatever made it -- can split the memory an image
wants in one piece. After the menu, Sidewinder and Blood Gulch found none:
the list of libdragon's display buffers (40 bytes, made when the game's
display came back), and 44 small blocks at the top of what the menu had
used, stood in the middle of 3.9 MB free. */
void n64_map_home_reserve(
	void)
{
	unsigned long largest = 0;
	int count = n64_menu_map_count(), i;
	char line[64];

	for (i = 0; i < count; i++)
	{
		struct n64_map_header header;
		char path[64];
		long file;

		/* (a map pack's: its file is not there yet, its size is known; 0
		without its pack) */
		if (n64_pack_state(i))
		{
			if (n64_pack_image_bytes(i) > largest)
				largest = n64_pack_image_bytes(i);
			continue;
		}
		snprintf(path, sizeof(path), "rom:/maps/%s.map", n64_menu_map_folder(i));
		file = n64_file_open(path);
		if (file < 0)
			continue;
		if (n64_file_read(file, &header, sizeof(header)) == (long)sizeof(header) &&
			n64_map_header_compatible(&header) && header.image_size + header.image_left_out > largest)
			largest = header.image_size + header.image_left_out;
		n64_file_close(file);
	}
	if (!largest)
		return;
	largest = (largest + 63) & ~63UL;
	/* (libc's: in the game's units malloc is cseries.h's) */
	n64_map.home = memalign(64, largest);
	if (!n64_map.home)
		return;
	n64_map.home_size = n64_map.home_reserved = largest;
	n64_display_set_home(n64_map.home, largest);
	snprintf(line, sizeof(line), "n64: the maps' home, %lu KB", largest / 1024);
	n64_log(line);
}

/* what of the home no map's image is in (all of it between games), for the
display to borrow (n64_render.c); NULL if there is no home */
void *n64_map_home_free_part(
	unsigned long *size)
{
	unsigned long used, kept = n64_map.level + n64_map.bots + n64_map.held;

	*size = 0;
	if (!n64_map.home)
		return NULL;
	used = n64_map.image == n64_map.home ? (n64_map.image_size + 63) & ~63UL : 0;
	if (used + kept >= n64_map.home_size)
		return NULL;
	*size = n64_map.home_size - kept - used;
	return n64_map.home + used;
}

/* the end of the home held for the map's image as it was before the
converter's savings, given to the heap (the models'): once the map's display
and level are made (n64_render.c, the first frame after them), as they were
made for that image -- its buffers, the HUD's width, the level's detail. The
next map's load grows the arena back, as after a smaller map */
void n64_map_give_back(void)
{
	void *home;

	if (!n64_map.held)
		return;
	home = (realloc)(n64_map.home, n64_map.home_size - n64_map.held);
	if (home != n64_map.home)
		n64_fatal("map arena moved while shrinking");
	n64_map.home_size -= n64_map.held;
	n64_map.given += n64_map.held;
	n64_map.held = 0;
	n64_display_set_home(home, n64_map.home_size);
}

/* size bytes of the held end of the home, for the level's geometry where the
heap has no room to keep it whole (n64_render_load_level): NULL if there are
not so many. They are the end's first, not the first after the map's image:
display buffers can lie there already (n64_map_home_free_part). They are the
level's until the next map's image, and the next load of this map's level
finds them again; the rest is given to the heap as before */
void *n64_map_held_take(unsigned long size)
{
	size = (size + 63) & ~63UL;
	if (!n64_map.home || n64_map.image != n64_map.home || size > n64_map.level + (n64_map.bots ? 0 : n64_map.held))
		return NULL;
	if (size > n64_map.level)
	{
		n64_map.held -= size - n64_map.level;
		n64_map.level = size;
	}
	return n64_map.home + n64_map.home_size - n64_map.held - n64_map.bots - n64_map.level;
}

/* the held end for the bots' module and their path search's memory
(n64_bots_stub.c), after the level's geometry: where that lies there, the
heap is short, and all that the map's level, models, effects, sounds and HUD
take came out of it before the bots are asked for -- on Infinity, Capture the
Flag with 4 players and 8 bots, 49 KB more would have left none, while 774 KB
were held here until the first frame. *size: the bytes there are; NULL where
the level is not there, unless last (the heap had no room for the bots: they
go before a 640 HUD's surfaces, n64_map_held). n64_map_held_bots_keep: size
bytes of them, the bots' until the next map's image, as the level's are */
void *n64_map_held_bots(unsigned long *size, int last)
{
	*size = n64_map.bots + n64_map.held;
	if (!n64_map.home || n64_map.image != n64_map.home || !(n64_map.level || last))
		return NULL;
	return n64_map.home + n64_map.home_size - n64_map.held - n64_map.bots;
}

void n64_map_held_bots_keep(unsigned long size)
{
	size = (size + 63) & ~63UL;
	if (size > n64_map.bots)
	{
		n64_map.held -= size - n64_map.bots;
		n64_map.bots = size;
	}
}

/* the bytes held that a 640 HUD's surfaces may go in (n64_render.c's
try_hud_detail): none where the level's geometry or the bots' memory lies
before them (n64_map_held_take, n64_map_held_bots) */
unsigned long n64_map_held(void)
{
	return n64_map.home && n64_map.image == n64_map.home && !n64_map.level && !n64_map.bots ? n64_map.held : 0;
}

/* size of them, a multiple of 64, the display's: the first ones, so that they
are of the part of the home that no image is in (n64_map_home_free_part). The
rest is given to the heap as before. Negative: held again */
void n64_map_held_lend(long size)
{
	n64_map.held -= size;
}

/* where the bytes given to the heap (n64_map_give_back) lie, and how many
(*size): the HUD's images decide on the room without them
(n64_heap_has_held). NULL and 0 where none are given */
void *n64_map_given(unsigned long *size)
{
	*size = n64_map.given;
	return n64_map.given ? n64_map.home + n64_map.home_size : NULL;
}

/* the home made size bytes where it is, nothing after it in use; 0 if a block
is (last: said in the log). The uncached blocks' reserve is let go for it */
static int map_home_grow(unsigned long size, int last)
{
	void *home = NULL;

	n64_uncached_reserve_release();
	if (n64_heap_grows_in_place(n64_map.home, size))
		home = (realloc)(n64_map.home, size);
	if (home)
	{
		n64_map.home = home;
		n64_map.home_size = size;
		n64_display_set_home(home, size);
	}
	else if (last)
	{
		char line[96];

		snprintf(line, sizeof(line), "n64: %lu KB of the maps' home not taken back (a block after it)",
			(size - n64_map.home_size) / 1024);
		n64_log(line);
	}
	n64_uncached_reserve_take();
	return home != NULL;
}

/* what was given to the heap taken back into the home at the game's end,
the map's level, models and HUD sprites freed: the menu and the next map's
load find the home as they did before the converter's savings (small blocks
of the menu's in a released tail stopped an arena growing back). Tried in
n64_game_free_map, and again as the menu's display is made
(n64_render_set_menu_display: the game's display closed, before the menu's
first block), as display buffers in the home -- a 640 HUD's surfaces -- keep
it from the home until then. The uncached blocks' reserve is let go first:
taken again after the give-back, it can lie in those bytes. last: the menu's
try, which says so in the log where a block after the home (one that
outlived its game) stops it; the next map's load tries again. Only where
the home grows where it is (n64_heap_grows_in_place): realloc would
otherwise move it, copied, to wherever a piece the size of the whole home
was free, and the home must stay where boot made it, below the blocks a
menu or a game leaves (n64_map_home_reserve) */
void n64_map_take_back(int last)
{
	if (n64_map.given && !n64_render_home_in_use() && map_home_grow(n64_map.home_size + n64_map.given, last))
		n64_map.given = 0;
}

/* The maps' home between the games, and the least one of a game (never more
than was reserved at boot, the largest image). The menu's is the larger: a
block that the title leaves behind lies past it, out of the way of the next
map's image. A game's is just over the multiplayer cartridge's largest image
(Sidewinder's, 2,664.8 KB: there it is what was reserved, always): on a
cartridge that has larger maps too, the smaller ones find the room for their
display that they have there */
#define MENU_HOME (3 * 1024 * 1024UL)
#define MAP_HOME (2672 * 1024UL)

void n64_map_boot_complete(void)
{
	/* Persistent pools were allocated above the largest arena. Release its
	unused tail for the title; all transient users leave before it grows.
	Not on the campaign cartridge: its one level is the largest image
	(3145 KB), the tail it would release is 73 KB, and the title left a
	block in it, so the level could not grow the arena back ("no memory to
	resize map arena: 3072 -> 3145 KB" on the user's console) */
	unsigned long size = MENU_HOME < n64_map.home_reserved ? MENU_HOME : n64_map.home_reserved;
#ifdef HALO_N64_CAMPAIGN
	if (0)
#else
	if (n64_map.home && n64_map.home_size > size)
#endif
	{
		void *home = (realloc)(n64_map.home, size);
		if (home != n64_map.home) n64_fatal("map arena moved while shrinking");
		n64_map.home_size = size;
		n64_display_set_home(home, size);
	}
	/* (after a game whose home was smaller, before the menu's first block) */
	else if (n64_map.home && n64_map.home_size < size && !n64_map.given)
		map_home_grow(size, 1);
}

/* the loading screen's progress through a map's load (n64_loading.c): the
image read, then its relocations; the level's setup (n64_render_game.c) to
LOAD_SETUP_PROGRESS, the round's held ticks the rest */
#define LOAD_READ_STEP (64 * 1024UL)
#define LOAD_READ_PROGRESS 0.45f
#define LOAD_RELOCATED_PROGRESS 0.55f

static void *n64_map_load(
	char const *name)
{
	char path[64];
	long file;
	unsigned long remaining, offset;
	unsigned long *relocations;
	unsigned long base;

	if (n64_map.image && !strcmp(n64_map.name, name))
		return n64_map.image + n64_map.header.tag_header_offset;
	n64_stack_check();
	/* (the bots' too: it can lie where this image goes, n64_map_held_bots) */
	n64_bots_module_end();
	if (n64_map.image)
	{
		/* (libc's: the image is memalign's, and in the game's units free is
		cseries.h's debug_free; the home stays) */
		if (n64_map.image != n64_map.home)
			(free)(n64_map.image);
		n64_map.image = NULL;
	}

	snprintf(path, sizeof(path), "rom:/maps/%s.map", name);
	file = n64_file_open(path);
	if (file < 0)
	{
		error(_error_silent, "n64: no map %s", path);
		return NULL;
	}
	if (n64_file_read(file, &n64_map.header, sizeof(n64_map.header)) != sizeof(n64_map.header))
		n64_fatal("could not read map header");
	if (!n64_map_header_compatible(&n64_map.header))
		n64_fatal("the map was converted for another build (tools/n64/convert.py)");
	/* Free the decoder and every transient render allocation before growing
	the arena back into its original reserved span. */
	n64_file_close(file);
	/* (the loading screen out of the game's z-buffer, which closes with the
	display: its own display and block once the arena is grown, below) */
	n64_loading_map_close();
	n64_render_prepare_map_image();
	/* The reclaimable RSP reserve may sit in the arena's released tail. */
	n64_uncached_reserve_release();
	/* MAP_HOME, or the image, but never past the span reserved at boot: the
	multiplayer cartridge's largest image is 2.6 MB, and growing past it
	needed whatever lay after the arena to be free ("no memory to resize
	map arena: 2664 -> 3072 KB" at a game's start on the user's console) */
	unsigned long arena_size = MAP_HOME;
	if (arena_size > n64_map.home_reserved)
		arena_size = n64_map.home_reserved;
	if (arena_size < n64_map.header.image_size + n64_map.header.image_left_out)
		arena_size = n64_map.header.image_size + n64_map.header.image_left_out;
	arena_size = (arena_size + 63) & ~63UL;
	if (n64_map.home_size != arena_size)
	{
		/* (grown only where it is (n64_heap_grows_in_place), as the
		take-back: realloc would otherwise copy the home to a piece
		elsewhere) */
		void *home = arena_size > n64_map.home_size && !n64_heap_grows_in_place(n64_map.home, arena_size) ? NULL :
			(realloc)(n64_map.home, arena_size);
		/* (the home short of the image before the converter's savings -- a
		block that outlived its game after it, where the bytes the savings
		left out were the heap's -- while the image itself fits: the image in
		the home as it is, the display and the level made on the room there
		is) */
		if (!home && n64_map.header.image_left_out && arena_size > n64_map.home_size &&
			n64_map.header.image_size <= n64_map.home_size)
		{
			char line[128];

			snprintf(line, sizeof(line), "n64: the maps' home %lu KB short of %s's image before the savings "
				"(a block after it): the image in it as it is", (arena_size - n64_map.home_size) / 1024, name);
			n64_log(line);
			arena_size = n64_map.home_size;
			home = n64_map.home;
		}
		if (!home)
		{
			char pieces[200], message[320];
			unsigned long largest = n64_heap_describe(pieces, sizeof(pieces));
			n64_heap_dump("map resize", n64_map.home + n64_map.home_size);
			snprintf(message, sizeof(message), "no memory to resize map arena: %lu -> %lu KB, %lu KB free, largest %lu KB; %s",
				n64_map.home_size / 1024, arena_size / 1024, n64_heap_free() / 1024, largest / 1024, pieces);
			n64_fatal(message);
		}
		n64_map.home = home; n64_map.home_size = arena_size;
		n64_display_set_home(home, arena_size);
	}
	/* (the arena as the image before the savings wants it: what was given
	to the heap is the home's again) */
	n64_map.given = 0;
	n64_uncached_reserve_take();
	file = n64_file_open(path);
	struct n64_map_header reopened_header;
	if (file < 0 || n64_file_read(file, &reopened_header, sizeof(reopened_header)) != sizeof(reopened_header))
		n64_fatal("could not reopen map stream");
	if (!n64_map_header_compatible(&reopened_header) ||
		memcmp(&reopened_header, &n64_map.header, sizeof(reopened_header)))
		n64_fatal("map header changed while reopening stream");

	/* in the home (if it is not lent to the display), else from the heap */
	n64_map.held = n64_map.level = n64_map.bots = 0;
	if (n64_map.home && n64_map.header.image_size <= n64_map.home_size && !n64_render_home_in_use())
	{
		n64_map.image = n64_map.home;
		/* (what of the home the image takes as it was, less what it takes) */
		n64_map.held = ((n64_map.header.image_size + n64_map.header.image_left_out + 63) & ~63UL) -
			((n64_map.header.image_size + 63) & ~63UL);
		if (n64_map.held > n64_map.home_size - ((n64_map.header.image_size + 63) & ~63UL))
			n64_map.held = n64_map.home_size - ((n64_map.header.image_size + 63) & ~63UL);
	}
	else
		n64_map.image = memalign(16, n64_map.header.image_size);
	if (!n64_map.image)
	{
		/* how much there was, the largest piece, and what split the rest
		(the heap's map: n64_heap_describe). A probe by halving said "in
		one piece" of nearly all of it: the compiler drops a malloc that is
		freed unused, and took every probe for a success */
		static char text[320];
		char pieces[200];
		unsigned long largest = n64_heap_describe(pieces, sizeof(pieces));

		snprintf(text, sizeof(text), "no memory for the map: %lu KB needed, %lu KB free, %lu KB in one piece. "
			"Free pieces: %s", n64_map.header.image_size / 1024, n64_heap_free() / 1024, largest / 1024, pieces);
		n64_fatal(text);
	}
	n64_map.image_size = n64_map.header.image_size;
	/* (the loading screen while the image is read: its own display and
	block, taken now -- after the arena and the image, before the
	relocations' 4 KB, leaving room for them -- and given back before the
	game's display is made again; it moves with the read, 64 KB a step) */
	n64_loading_read_begin();
	{
		unsigned long done = 0, step = n64_loading_shown() ? LOAD_READ_STEP : n64_map.header.image_size;

		while (done < n64_map.header.image_size)
		{
			unsigned long count = n64_map.header.image_size - done < step ? n64_map.header.image_size - done : step;

			if (n64_file_read(file, n64_map.image + done, count) != (long)count)
				n64_fatal("could not read map image");
			done += count;
			n64_loading_step(LOAD_READ_PROGRESS * done / n64_map.header.image_size);
		}
	}

	/* the relocations follow the image, 8-byte aligned */
	offset = (sizeof(n64_map.header) + n64_map.header.image_size + 7) & ~7UL;
	unsigned long padding = offset - sizeof(n64_map.header) - n64_map.header.image_size;
	byte padding_bytes[8];
	if (padding && n64_file_read(file, padding_bytes, padding) != padding)
		n64_fatal("could not read map padding");
	base = (unsigned long)n64_map.image;
	relocations = malloc(4096);
	if (!relocations)
		n64_fatal("no memory for map relocations");
	remaining = n64_map.header.relocation_count;
	while (remaining)
	{
		unsigned long count = remaining < 1024 ? remaining : 1024;
		unsigned long i;

		if (n64_file_read(file, relocations, count * 4) != count * 4)
			n64_fatal("could not read map relocations");
		for (i = 0; i < count; i++)
			*(unsigned long *)(n64_map.image + relocations[i]) += base;
		remaining -= count;
		n64_loading_step(LOAD_READ_PROGRESS + (LOAD_RELOCATED_PROGRESS - LOAD_READ_PROGRESS) *
			(float)(n64_map.header.relocation_count - remaining) / n64_map.header.relocation_count);
	}
	free(relocations);
	n64_file_close(file);
	n64_loading_read_end();
	n64_render_finish_map_image();
	/* (and in the game's new z-buffer until the round's first frame) */
	n64_loading_map_open();

	csstrncpy(n64_map.name, name, sizeof(n64_map.name) - 1);
	n64_animation_open(name);
	n64_memory.tag_cache = n64_map.image;
	{
		char line[128];

		snprintf(line, sizeof(line), "n64: map %s loaded, %lu KB, %lu relocations, %lu KB of heap left",
			name, n64_map.header.image_size / 1024, n64_map.header.relocation_count, n64_heap_free() / 1024);
		n64_log(line);
	}
	return n64_map.image + n64_map.header.tag_header_offset;
}

/* main.c's main_menu_load: the map of the game that ended, once unloaded
(game_unload), gives its memory to the menu */
void n64_game_free_map(
	void)
{
	/* what the HUD and the effects made for the map, with it (else it stays
	until the next map's is made, above where this one was, and splits the
	memory the next image wants in one piece) */
	n64_hud_release();
	/* (the bots' module with it, and their path search's memory) */
	n64_bots_module_end();
	n64_screen_cheat_module_end();
	n64_particles_release();
	/* (the looks of King of the Hill's band and the flags' cloth, when a
	game read them: n64_dynamic.c) */
	n64_dynamic_release();
#ifdef HALO_N64_CAMPAIGN
	n64_campaign_stop();
#endif
	/* and the level and its models: with the image in the maps' home,
	freeing it gives the heap nothing, and the menu (its fonts, its logo:
	menu_load) found the old level still there -- out of memory after
	Sidewinder */
	n64_render_load_scene(NULL);
	if (n64_map.image)
	{
		/* (libc's free: see n64_map_load; the home stays) */
		if (n64_map.image != n64_map.home)
			(free)(n64_map.image);
		n64_map.image = NULL;
	}
	/* (what was given to the heap taken back into the home, the map's
	level, models and HUD sprites freed: n64_map_take_back; the menu's
	display tries again) */
	n64_map.held = n64_map.level = n64_map.bots = 0;
	n64_map_take_back(0);
	n64_map.name[0] = 0;
	n64_memory.tag_cache = NULL;
	n64_uncached_reserve_settle();
	{
		char line[64];

		snprintf(line, sizeof(line), "n64: map freed, %lu KB of heap free", n64_heap_free() / 1024);
		n64_log(line);
	}
}

/* the loaded map's name ("wizard"), for the renderer's level geometry */
char const *n64_loaded_map_name(
	void)
{
	return n64_map.name;
}


#if defined(HALO_N64_PC_EXPANSION) && !defined(HALO_N64_CAMPAIGN)
static boolean n64_pc_vehicle_map(char const *name)
{
    return !strcmp(name, "dangercanyon") || !strcmp(name, "deathisland") ||
        !strcmp(name, "gephyrophobia") || !strcmp(name, "icefields") ||
        !strcmp(name, "infinity") || !strcmp(name, "timberland");
}

/* PC scenario vehicles store per-game-type allowed bits at bytes 90..91.
 * Xbox maps use zero here; keep their existing placement behavior. */
static boolean n64_pc_vehicle_spawn_allowed(
    char const *map_name,
    short engine,
    unsigned int spawn_flags)
{
    unsigned int allowed_bit;
    if (!n64_pc_vehicle_map(map_name))
        return TRUE;

    switch (engine)
    {
    case game_engine_ctf: allowed_bit = 9; break;
    case game_engine_slayer: allowed_bit = 8; break;
    case game_engine_oddball: allowed_bit = 11; break;
    case game_engine_king: allowed_bit = 10; break;
    default: return TRUE; /* No allowed bit is defined for Race. */
    }
    return (spawn_flags & (1u << allowed_bit)) != 0;
}

boolean n64_game_scenario_vehicle_allowed(
    void const *placement)
{
    byte const *row = placement;
    if (!game_engine_running() || n64_choice.firefight)
        return TRUE;
    short engine = game_engine_get_variant()->game_engine_index;
    if (!n64_pc_vehicle_spawn_allowed(n64_map.name, engine,
            ((unsigned int)row[90] << 8) | row[91]))
        return FALSE;
    /* PC maps contain several optional pads for each vehicle at each base.
     * ALL MAP must not instantiate all of them in the N64's small object
     * pool. Keep the first eligible pad per definition/team, without editing
     * scenario rows or relying on live objects (which die and respawn).
     * MAP DEFAULT, Xbox maps, scripted placements and Race retain their policy. */
    if ((n64_choice.vehicle_set == 2 || n64_choice.vehicle_set == 3) &&
        n64_pc_vehicle_map(n64_map.name) &&
        (engine == game_engine_slayer || engine == game_engine_ctf ||
         engine == game_engine_king || engine == game_engine_oddball))
    {
        extern struct object_type_definition vehicle_data_definition;
        struct scenario *scenario = global_scenario_get();
        struct scenario_object_datum const *current = placement;
        long stride = vehicle_data_definition.placement_tag_block_element_size;
        long i, definition;
        if (stride != 120 || scenario->vehicles.count < 0 ||
            scenario->vehicles.count > 512 || !scenario->vehicles.address ||
            current->palette_entry_index < 0 ||
            current->palette_entry_index >= scenario->vehicle_palette.count)
            return FALSE;
        definition = TAG_BLOCK_GET_ELEMENT(&scenario->vehicle_palette,
            current->palette_entry_index, struct scenario_object_palette_entry)->reference.index;
        for (i = 0; i < scenario->vehicles.count; i++)
        {
            byte const *other = (byte const *)scenario->vehicles.address + i * stride;
            struct scenario_object_datum const *prior = (void const *)other;
            if (other == row) return TRUE;
            if (other[88] == row[88] && prior->palette_entry_index >= 0 &&
                prior->palette_entry_index < scenario->vehicle_palette.count &&
                !TEST_FLAG(prior->placement_flags, _scenario_object_placement_not_automatic_bit) &&
                n64_pc_vehicle_spawn_allowed(n64_map.name, engine,
                    ((unsigned int)other[90] << 8) | other[91]) &&
                TAG_BLOCK_GET_ELEMENT(&scenario->vehicle_palette, prior->palette_entry_index,
                    struct scenario_object_palette_entry)->reference.index == definition)
                return FALSE;
        }
        return FALSE; /* The initial-placement row must belong to this block. */
    }
    return TRUE;
}
#endif

#ifdef HALO_PORT_OBJECT_MEMORY_BY_MAP
/* The object memory of the match that starts (objects.c): `least` when what
the match can need fits in it, else `most`. Garbage collection works from the
same used size with either, so the match is the same. A match needs the map's
own objects, all there at once, and for each player and bot a body, the ones
left behind, and the weapons of them all. The sizes are measured (an item: two
weapons of 1,110 bytes to one other of 640); the last is what matches took:
8 to 12 KB a player or bot. (The most that was used, and the count here, with
VEHICLES: ALL MAP: Danger Canyon 235 and 251 KB with 4 players and 4 bots, 275
and 291 with 8 bots; Timberland 228 and 237 KB with 1 player and 5 bots, 258
and 257 with 2 and 6.) */
#define N64_OBJECT_MEMORY_SCENERY 500
#define N64_OBJECT_MEMORY_VEHICLE 2680
#define N64_OBJECT_MEMORY_ITEM 980
#define N64_OBJECT_MEMORY_DEVICE 700
#define N64_OBJECT_MEMORY_PLAYER (10 * 1024)
/* With more players and bots than this a match takes `most`, whatever the count
says. The bodies and weapons that a player sees stay, and they come in bursts:
on Rat Race, with 4 players and 12 bots, the smaller memory was full (2.5 KB
free) after three minutes, and a player's new body came late */
#define N64_OBJECT_MEMORY_MANY_PLAYERS 12

/* Whether a row of the map's vehicles makes a vehicle as the match starts: the
questions of object_new_from_scenario and object_new (objects.c), asked of the
same functions, so that the game type's vehicles and the VEHICLES setting
count (tests/test_n64_object_memory.py). (Race takes the map's away after two
ticks and makes its own, one to a player at most, before anyone has left a
body: the players' count has room for them) */
static boolean n64_game_scenario_vehicle_made(
	struct scenario *scenario,
	long index)
{
	extern struct object_type_definition vehicle_data_definition;
	struct scenario_object_datum const *vehicle = (void const *)((byte const *)scenario->vehicles.address +
		index * vehicle_data_definition.placement_tag_block_element_size);
	long definition_index;

	if (vehicle->palette_entry_index == NONE ||
		TEST_FLAG(vehicle->placement_flags, _scenario_object_placement_not_automatic_bit))
		return FALSE;
	definition_index = TAG_BLOCK_GET_ELEMENT(&scenario->vehicle_palette, vehicle->palette_entry_index,
		struct scenario_object_palette_entry)->reference.index;
#ifdef HALO_N64_PC_EXPANSION
	if (!n64_game_scenario_vehicle_allowed(vehicle) ||
		((vehicle->placement_flags & N64_PC_VEHICLE_FLAG) && !n64_game_pc_vehicle_enabled()))
		return FALSE;
#endif

	return game_engine_remap_object_definition(definition_index) != NONE;
}

long n64_game_object_memory_size(
	long most,
	long least)
{
	struct scenario *scenario = global_scenario_get();
	int const players = n64_choice.player_count + PIN(n64_choice.bots, 0, n64_most_bots(n64_choice.player_count));
	long vehicles = 0, need, size, i;
	char line[160];

	for (i = 0; i < scenario->vehicles.count; i++)
	{
		if (n64_game_scenario_vehicle_made(scenario, i))
			vehicles++;
	}
	need = (scenario->scenery.count + scenario->sound_scenery.count) * N64_OBJECT_MEMORY_SCENERY +
		vehicles * N64_OBJECT_MEMORY_VEHICLE +
		(scenario->netgame_equipment.count + scenario->equipment.count + scenario->weapons.count) * N64_OBJECT_MEMORY_ITEM +
		(scenario->machines.count + scenario->controls.count + scenario->light_fixtures.count) * N64_OBJECT_MEMORY_DEVICE +
		players * N64_OBJECT_MEMORY_PLAYER;
	/* (Firefight's Covenant and what a custom map's objects weigh are not
	known here) */
#ifdef HALO_N64_CUSTOM_MAPS
	size = most;
#else
	size = !game_engine_running() || n64_choice.firefight || players > N64_OBJECT_MEMORY_MANY_PLAYERS || need > least ? most : least;
#endif
	snprintf(line, sizeof(line), "n64: %ld KB of object memory (about %ld KB for %ld scenery, %ld vehicles, %ld items, %d players and bots)",
		size / 1024, need / 1024, (long)(scenario->scenery.count + scenario->sound_scenery.count), vehicles,
		(long)scenario->netgame_equipment.count, players);
	n64_log(line);

	return size;
}
#endif

/* cache_files.c (HALO_N64): the loaded map's tag header */
void *n64_cache_file_tag_header(
	char const *scenario_name)
{
	return n64_map_load(tag_name_strip_path(scenario_name));
}

/* ---------- the cache files' platform half (cache_files_windows.c) */

void cache_files_initialize(void) { return; }
void cache_files_dispose(void) { return; }
void cache_files_precache_set_priority(boolean blocking) { (void)blocking; return; }
boolean cache_files_precache_in_progress(void) { return FALSE; }
boolean cache_files_precache_is_copying_map(const char *map_name) { (void)map_name; return FALSE; }
boolean cache_files_precache_map_loaded(const char *map_name) { (void)map_name; return TRUE; }
boolean cache_files_precache_map_begin(const char *map_name, boolean copy_map) { (void)map_name; (void)copy_map; return TRUE; }
void cache_files_precache_map_end(void) { return; }
void cache_files_precache_map_queue_end(void) { return; }
short cache_files_precache_map_status(real *progress) { if (progress) *progress = 1.f; return 1; }
void cache_file_promote_read(short request) { (void)request; return; }
void cache_file_block_until_not_busy(void) { return; }
void cache_file_close(void) { return; }

boolean cache_file_open(
	char const *map_name,
	struct cache_file_header *header)
{
	(void)map_name;
	(void)header;
	return TRUE;
}

short cache_file_read(
	long tag_index,
	long offset,
	long size,
	void *buffer,
	boolean *completion_flag_reference,
	boolean blocking)
{
	(void)tag_index;
	(void)offset;
	(void)size;
	(void)buffer;
	(void)blocking;
	if (completion_flag_reference)
		*completion_flag_reference = TRUE;
	return NONE;
}

void tags_header_register_vertex_and_index_buffers(struct cache_file_tag_header *header) { (void)header; return; }
void tags_header_deregister_vertex_and_index_buffers(struct cache_file_tag_header *header) { (void)header; return; }
void structure_bsp_header_register_vertex_buffers(struct cache_file_structure_bsp_header *header) { (void)header; return; }
void structure_bsp_header_deregister_vertex_buffers(struct cache_file_structure_bsp_header *header) { (void)header; return; }

/* ---------- the Linux port's hooks into the game */

int halo_interpolation_enabled(void) { return 0; }
long halo_screen_width(void) { return 640; }
int halo_linux_mouse_look(short gamepad_index, float *yaw, float *pitch) { (void)gamepad_index; (void)yaw; (void)pitch; return 0; }
void network_lobby_update(void) { return; }
void render_interpolation_tick(void) { return; }
void render_interpolation_frame_begin(void) { return; }
void render_interpolation_frame_end(void) { return; }
void render_interpolation_dispose_from_old_map(void) { return; }
float render_interpolation_fraction(void) { return 1.f; }
struct real_matrix4x3 *render_interpolation_object_node_matrices(long object_index) { (void)object_index; return NULL; }
struct observer_result const *render_interpolation_camera(short local_player_index, struct observer_result const *observer) { (void)local_player_index; return observer; }
void render_interpolation_first_person(short local_player_index, struct real_matrix4x3 *node_matrices,
	short node_count, struct render_camera const *camera) { (void)local_player_index; (void)node_matrices; (void)node_count; (void)camera; return; }
float render_interpolation_game_time_sec(long ticks) { return (float)ticks / 30.f; }
float halo_pixel_aspect(void) { return 1.f; }
float halo_screen_texture_scale_x(void) { return 1.f; }
int halo_performance_mode(void) { return 1; }
long halo_screen_commit(void) { return 640; }
void halo_screen_ui_offset(unsigned char centered) { (void)centered; return; }
void p2p_lobby_report(const void *data, long size) { (void)data; (void)size; return; }
long p2p_peer_round_trip(unsigned long address) { (void)address; return -1; }
void p2p_accept_remote_connections(int accept) { (void)accept; return; }

/* ---------- the stack walk (cseries/stack_walk_windows.c walks x86 frames) */

void stack_walk(short levels_to_ignore) { (void)levels_to_ignore; n64_backtrace(); }
void stack_walk_initialize(void) { return; }
void stack_walk_dispose(void) { return; }
void stack_walk_disregard_symbol_names(boolean disregard) { (void)disregard; return; }

/* ---------- the tick's cost (game_time.c calls n64_game_tick, HALO_N64)

Every game tick is timed; every 150 ticks (5 s of game time) the log gets
the average and the worst, and how far game time keeps up with real time. */

void game_tick(void);

/* game.c's phases of a tick (HALO_N64), in CPU ticks, summed over the log
window */
unsigned long n64_tick_phases[8];
/* objects.c's objects_update, by object type (HALO_N64) */
unsigned long n64_object_type_time[16], n64_object_type_count[16];
/* objects.c's object_update, by stage */
unsigned long n64_object_stage_time[8], n64_equipment_stage_time[8];
/* the object type whose stages are logged apart (port.json flag
"debug_stage_type=<type>": 0 biped, 1 vehicle, 2 weapon, 3 equipment,
6 scenery, 7 machine) */
int n64_stage_type = 7;
/* (collisions.c, "debug_ray_callers": each caller of collision_test_vector
and how many rays it cast, those while the HUD drew in the top 16 bits) */
unsigned long n64_ray_callers[16][2];
/* (object_types.c, bipeds.c: the logged type's update by part -- object,
unit, biped... -- and bipeds' moving) */
unsigned long n64_part_time[8];
static char const *const n64_object_stage_names[5] =
{
	"type update", "damage/export", "node matrices", "functions/colours", "lights",
};
static char const *const n64_object_type_names[12] =
{
	"biped", "vehicle", "weapon", "equipment", "garbage", "projectile", "scenery", "machine", "control",
	"light fixture", "placeholder", "sound scenery",
};
static char const *const n64_tick_phase_names[8] =
{
	"quit/allegiance", "units", "players before", "effects", "first person", "engine", "objects", "players after/hud",
};

/* one line per player: where, whether alive, kills, deaths, shots */
static void n64_log_players(
	void)
{
	struct data_iterator iterator;
	struct player_datum *player;

	data_iterator_new(&iterator, player_data);
	while ((player = data_iterator_next(&iterator)) != NULL)
	{
		char line[160];

		if (player->unit_index != NONE)
		{
			struct unit_datum *unit = unit_get(player->unit_index);
			long weapon_index = unit->unit.current_weapon_index >= 0 ?
				unit->unit.weapon_object_indices[unit->unit.current_weapon_index] : NONE;
			char const *weapon_name = "none";
			int rounds = -1;

			if (weapon_index != NONE)
			{
				struct weapon_datum *weapon = weapon_get(weapon_index);

				weapon_name = tag_name_strip_path(tag_get_name(object_get(weapon_index)->definition_index));
				rounds = weapon->weapon.magazines[0].rounds_loaded;
			}
			snprintf(line, sizeof(line), "player %d: alive at %.1f %.1f %.1f, %s (%d rounds), kills %d, deaths %d, colour %.2f %.2f %.2f / base %.2f %.2f %.2f",
				(int)iterator.absolute_index,
				unit->object.position.x, unit->object.position.y, unit->object.position.z,
				weapon_name, rounds, player->statistics.kills[0], player->statistics.deaths,
				unit->object.outgoing_change_colors[0].red, unit->object.outgoing_change_colors[0].green,
				unit->object.outgoing_change_colors[0].blue, unit->object.base_change_colors[0].red,
				unit->object.base_change_colors[0].green, unit->object.base_change_colors[0].blue);
		}
		else
		{
			snprintf(line, sizeof(line), "player %d: dead (respawn in %ld), kills %d, deaths %d",
				(int)iterator.absolute_index, player->respawn_timer,
				player->statistics.kills[0], player->statistics.deaths);
		}
		n64_log(line);
	}
}

static struct
{
	unsigned long count;
	unsigned long long total;
	unsigned long worst;
	unsigned long long window_start;
} n64_tick_profile;

/* testing (port.json flag "debug_game_ticks=<n>"): each game ends after n
ticks (its scores, then the menu) */
static long n64_game_end_tick = -1;

/* ---------- a round's start: its first ticks before its first picture

A round's first second ran at a few frames a second, longer on the maps with
vehicles: its first frame read every model and HUD image its views show at
once (0.2-0.5 s on the N64, estimated), and the map's empty vehicles settled
on their wheels, a few ms each a tick until at rest -- the first ~30 ticks
cost 2-3 times the ticks after (Death Island with four views: 47 ms a tick
against 18 in the emulator) -- up to 4 ticks a frame. Now a round's first
ticks run before its first picture (the loading screen shows meanwhile):
they run unseen and nobody acts in them (each player stands as its unit
faces, the bots do not think yet, and the controllers read as untouched),
until the map's empty vehicles are at rest or ROUND_HOLD_TICKS have passed
(the engine marks a vehicle at rest after about a second without motion:
game tick 28-38 on the maps measured); then its first frame is drawn (the
loading screen shows until the frame is done) and the game's
clock starts again from that frame, so that its own time is not played as
4 ticks at once. Not in an online game (the Link's game keeps the
clock) or the campaign; in Firefight only the first frame's part (its
covenant act on their own) */
#define ROUND_HOLD_TICKS 60

/* the round's start: 0 played, 1 its first ticks held, 2 its first frame not
yet shown */
static int n64_round_state;
/* objects.c's objects_update: the vehicles that it updated in the last tick
and that are not at rest (not the items: they rest sooner and cost
little, and one may never rest -- Area 54's overshield falls without end) */
int n64_objects_settling;

/* render_initialize_for_new_map's (n64_render_game.c), as a map's game
begins */
void n64_game_round_begin(
	void)
{
	/* (and its sounds unheard until its first frame is shown: n64_sound.c) */
	n64_sound_hold(0);
	n64_round_state = 0;
#ifndef HALO_N64_ONLINE
	if (n64_choice.campaign)
		return;
	n64_round_state = n64_choice.firefight ? 2 : 1;
	n64_sound_hold(1);
#endif
}

/* main.c's and update_client_dequeue's: the round's first ticks, which no
frame shows and in which nobody acts */
boolean n64_game_round_held(
	void)
{
	return n64_round_state == 1;
}

/* update_client_dequeue's (player_queues_new.c) while the round's first ticks
are held, instead of the bots' actions: each player with a unit stands,
facing as its unit faces, with the weapon, grenade and zoom it has. One not
spawned yet keeps the action it would have had (it may spawn in this tick,
players_update_before_game, and its unit takes the action's facing then): a
controller's player its own, a bot the one the bots give a player without a
unit (bots_actions: standing, facing 0) */
void n64_game_round_hold_actions(
	struct player_action *actions)
{
	struct data_iterator iterator;
	struct player_datum *player;

	data_iterator_new(&iterator, player_data);
	while ((player = data_iterator_next(&iterator)) != NULL)
	{
		struct player_action *action = &actions[DATUM_INDEX_TO_ABSOLUTE_INDEX(iterator.datum_index)];

		if (player->unit_index == NONE && n64_bot_number(iterator.datum_index) < 0)
			continue;
		csmemset(action, 0, sizeof(*action));
		action->desired_weapon_index = NONE;
		action->desired_grenade_index = NONE;
		action->desired_zoom_level = NONE;
		if (player->unit_index != NONE)
			euler_angles2d_from_vector3d(&action->desired_facing,
				&unit_get(player->unit_index)->unit.desired_facing_vector);
	}
}

/* render_frame_present's (n64_render_game.c), each frame before it is
shown: the round's first frame, done -- the clock started again from it */
void n64_game_round_frame(
	void)
{
	if (n64_round_state != 2)
		return;
	n64_round_state = 0;
	main_start_time();
	n64_sound_hold(0);
}

void n64_game_tick(
	void)
{
	unsigned long start = n64_ticks();
	unsigned long elapsed;

	if (!n64_tick_profile.window_start)
	{
		char setting[8];

		n64_tick_profile.window_start = n64_ticks64();
		if (n64_debug_text("debug_stage_type", setting, sizeof(setting)))
			n64_stage_type = atoi(setting);
		if (n64_debug_text("debug_game_ticks", setting, sizeof(setting)))
			n64_game_end_tick = atol(setting);
	}
	if (n64_game_end_tick > 0 && game_time_get() == n64_game_end_tick)
		game_engine_end_game();
	n64_profile_zone = n64_debug_flag("profile_tick");
	n64_firefight_tick();
#ifdef HALO_N64_CAMPAIGN
	n64_campaign_tick();
#endif
	game_tick();
	n64_stack_check();
#ifdef HALO_N64_ONLINE
	{
		/* (an online game: the unit kept, the Link's state taken) */
		extern void n64_online_game_tick_end(void);

		n64_online_game_tick_end();
	}
#endif
	/* (the loading screen through the round's first ticks: n64_loading.c) */
	if (n64_round_state == 1)
		n64_loading_held_tick(N64_LOAD_SETUP_PROGRESS + (1.f - N64_LOAD_SETUP_PROGRESS) *
			(float)game_time_get() / ROUND_HOLD_TICKS);
	/* (the round's first ticks: until its vehicles are at rest, or for
	ROUND_HOLD_TICKS at most) */
	if (n64_round_state == 1 && game_time_get() >= 3 &&
		(!n64_objects_settling || game_time_get() >= ROUND_HOLD_TICKS))
		n64_round_state = 2;
	n64_profile_zone = 0;
	/* (the audio fed between ticks too: a slow frame runs several) */
	n64_sound_poll();
	n64_animation_rests();
	elapsed = n64_ticks() - start;
	{
		extern unsigned long n64_last_tick_us;

		n64_last_tick_us = (unsigned long)((unsigned long long)elapsed * 1000000 / N64_TICKS_PER_SECOND);
	}
	n64_tick_profile.total += elapsed;
	if (elapsed > n64_tick_profile.worst)
		n64_tick_profile.worst = elapsed;
	if (++n64_tick_profile.count == 150)
	{
		char line[160];
		unsigned long long now = n64_ticks64();
		unsigned long average_us = (unsigned long)(n64_tick_profile.total * 1000000 / N64_TICKS_PER_SECOND / 150);
		unsigned long worst_us = (unsigned long)((unsigned long long)n64_tick_profile.worst * 1000000 / N64_TICKS_PER_SECOND);
		unsigned long window_ms = (unsigned long)((now - n64_tick_profile.window_start) * 1000 / N64_TICKS_PER_SECOND);
		/* (these lines with "debug_stats", as the renderer's statistics:
		formatting them -- every player's nine floats among them -- cost the
		tick they fell in a few milliseconds every 5 s. The sums are emptied
		as before either way) */
		int stats = n64_debug_flag("debug_stats");

		if (stats)
		{
			snprintf(line, sizeof(line), "tick: %lu.%02lu ms average, %lu.%02lu ms worst; 150 ticks (5 s of game) took %lu ms",
				average_us / 1000, (average_us % 1000) / 10, worst_us / 1000, (worst_us % 1000) / 10, window_ms);
			n64_log(line);
		}
		{
			char phases[320];
			int length = 0;
			int i;

			for (i = 0; i < 8; i++)
			{
				if (stats)
					length += snprintf(phases + length, sizeof(phases) - length, "%s %lu.%lu ", n64_tick_phase_names[i],
						(unsigned long)((unsigned long long)n64_tick_phases[i] * 1000 / N64_TICKS_PER_SECOND / 150),
						(unsigned long)((unsigned long long)n64_tick_phases[i] * 10000 / N64_TICKS_PER_SECOND / 150 % 10));
				n64_tick_phases[i] = 0;
			}
			if (stats)
				n64_log(phases);
			if (n64_debug_flag("debug_ray_callers"))
			{
				for (i = 0; i < 16 && n64_ray_callers[i][0]; i++)
				{
					snprintf(phases, sizeof(phases), "rays from %08lx: %lu (%lu in the HUD)", n64_ray_callers[i][0],
						n64_ray_callers[i][1] & 0xFFFF, n64_ray_callers[i][1] >> 16);
					n64_log(phases);
					n64_ray_callers[i][1] = 0;
				}
			}
			length = 0;
			for (i = 0; i < 12 && stats; i++)
			{
				if (!n64_object_type_count[i])
					continue;
				length += snprintf(phases + length, sizeof(phases) - length, "%s %lu.%02lu ms x%lu ", n64_object_type_names[i],
					(unsigned long)((unsigned long long)n64_object_type_time[i] * 1000 / N64_TICKS_PER_SECOND / 150),
					(unsigned long)((unsigned long long)n64_object_type_time[i] * 100000 / N64_TICKS_PER_SECOND / 150 % 100),
					n64_object_type_count[i] / 150);
			}
			for (i = 0; i < 16; i++)
				n64_object_type_time[i] = n64_object_type_count[i] = 0;
			if (stats)
				n64_log(phases);
			length = 0;
			for (i = 0; i < 5; i++)
			{
				if (stats)
					length += snprintf(phases + length, sizeof(phases) - length, "%s %lu.%02lu ", n64_object_stage_names[i],
						(unsigned long)((unsigned long long)n64_object_stage_time[i] * 1000 / N64_TICKS_PER_SECOND / 150),
						(unsigned long)((unsigned long long)n64_object_stage_time[i] * 100000 / N64_TICKS_PER_SECOND / 150 % 100));
				n64_object_stage_time[i] = 0;
			}
			if (stats)
				n64_log(phases);
			{
				extern unsigned long n64_unmoved_reasons[4];

				if (stats)
					length = snprintf(phases, sizeof(phases), "type %d (not still %lu, overlays %lu, moved %lu, skipped %lu): ",
						n64_stage_type, n64_unmoved_reasons[0], n64_unmoved_reasons[1], n64_unmoved_reasons[2],
						n64_unmoved_reasons[3]);
				n64_unmoved_reasons[0] = n64_unmoved_reasons[1] = n64_unmoved_reasons[2] = n64_unmoved_reasons[3] = 0;
			}
			for (i = 0; i < 5; i++)
			{
				if (stats)
					length += snprintf(phases + length, sizeof(phases) - length, "part%d %lu.%02lu ", i,
						(unsigned long)((unsigned long long)n64_part_time[i] * 1000 / N64_TICKS_PER_SECOND / 150),
						(unsigned long)((unsigned long long)n64_part_time[i] * 100000 / N64_TICKS_PER_SECOND / 150 % 100));
				n64_part_time[i] = 0;
			}
			for (i = 0; i < 5; i++)
			{
				if (stats)
					length += snprintf(phases + length, sizeof(phases) - length, "%s %lu.%02lu ", n64_object_stage_names[i],
						(unsigned long)((unsigned long long)n64_equipment_stage_time[i] * 1000 / N64_TICKS_PER_SECOND / 150),
						(unsigned long)((unsigned long long)n64_equipment_stage_time[i] * 100000 / N64_TICKS_PER_SECOND / 150 % 100));
				n64_equipment_stage_time[i] = 0;
			}
			if (stats)
			{
				snprintf(phases + length, sizeof(phases) - length, "\n");
				n64_log(phases);
			}
		}
		if (stats)
			n64_log_players();
		memset(&n64_tick_profile, 0, sizeof(n64_tick_profile));
		n64_tick_profile.window_start = now;
	}
}

/* ---------- player colours (saved games/player_profile.c is left out) */

long const n64_profile_color_table[N64_COLOURS] =
{
	0x00FFFFFF, 0x00000000, 0x00FE0000, 0x000201E3, 0x00707E71, 0x00FFFF01,
	0x0000FF01, 0x00FF56B9, 0x00AB10F4, 0x0001FFFF, 0x006493ED, 0x00FF7F00,
	0x001ECC91, 0x00006401, 0x00603814, 0x00C69C6C, 0x009D0B0E, 0x00F5999E,
};

real_rgb_color player_profile_get_rgb_color(
	long color_index)
{
	real_rgb_color rgb_color;
	long color;

	color_index = PIN(color_index, 0, NUMBEROF(n64_profile_color_table) - 1);
	color = n64_profile_color_table[color_index];
	rgb_color.red = ((color >> 16) & 0xFF) / 255.f;
	rgb_color.green = ((color >> 8) & 0xFF) / 255.f;
	rgb_color.blue = (color & 0xFF) / 255.f;
	return rgb_color;
}

word player_profile_number_of_available_primary_colors(void) { return NUMBEROF(n64_profile_color_table); }

#if N64_PLAYER_COLOURS
/* (their names, as the ui's colour picker shows them: ui.map's
ui\shell\main_menu\settings_select\player_setup\player_profile_edit\
color_edit\colors_list) */
char const n64_colour_names[N64_COLOURS][7] =
{
	"WHITE", "BLACK", "RED", "BLUE", "GRAY", "YELLOW", "GREEN", "PINK", "PURPLE", "CYAN", "COBALT", "ORANGE",
	"TEAL", "SAGE", "BROWN", "TAN", "MAROON", "SALMON",
};

/* (n64.h) a chromatic colour's hue turned with its brightest and darkest
parts kept (so its lightness and saturation, as hue is turned in HLS), in
whole numbers: the hue in 256ths of 60 degrees (20 degrees: 85). A grey --
under a fifth of full saturation, or nearly white or black -- lightness
steps of 20, 35 and 50 percent: darker from white, lighter from black,
lighter, darker, lighter again from a middle grey */
__attribute__((cold)) unsigned long n64_colour_shade(
	unsigned long rgb,
	int k)
{
	static short const turns[4] = {0, 85, -85, 171};
	static unsigned char const steps[4] = {0, 51, 89, 128};
	int c[3] = {(int)((rgb >> 16) & 0xFF), (int)((rgb >> 8) & 0xFF), (int)(rgb & 0xFF)};
	int high = MAX(c[0], MAX(c[1], c[2])), low = MIN(c[0], MIN(c[1], c[2])), sum = high + low, d = high - low, h, i;

	k = PIN(k, 0, 3);
	if (!k)
		return rgb;
	if (sum < 41 || sum > 469 || 5 * d < 255 - abs(sum - 255))
	{
		int step = sum > 433 ? -steps[k] : sum < 77 ? steps[k] : k == 2 ? -steps[1] : k == 3 ? steps[2] : steps[1];

		for (i = 0; i < 3; i++)
			c[i] = PIN(c[i] + step, 0, 255);
	}
	else
	{
		h = high == c[0] ? (c[1] - c[2]) * 256 / d : high == c[1] ? 512 + (c[2] - c[0]) * 256 / d :
			1024 + (c[0] - c[1]) * 256 / d;
		h = (h + turns[k] + 1536) % 1536;
		/* (HSV's rebuild: each channel from the hue's distance to its own) */
		for (i = 0; i < 3; i++)
		{
			int n = ((5 - 2 * i) * 256 + h) % 1536;

			c[i] = high - (d * PIN(MIN(n, 1024 - n), 0, 256) + 128) / 256;
		}
	}
	return (unsigned long)c[0] << 16 | (unsigned long)c[1] << 8 | (unsigned long)c[2];
}
#endif

#ifdef HALO_N64_PC_EXPANSION
int n64_game_pc_equipment_enabled(void)
{
    return n64_pc_equipment_enabled(n64_choice.weapon_set,
        n64_choice.firefight || n64_choice.campaign);
}
int n64_game_pc_vehicle_enabled(void)
{
    return n64_pc_vehicle_enabled(n64_choice.vehicle_set,
        n64_choice.firefight || n64_choice.campaign);
}
#endif
