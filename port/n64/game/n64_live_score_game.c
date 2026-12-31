/*
N64_LIVE_SCORE_GAME.C

LIVE SCORE's module (n64_live_score_module.h), the half that asks the game:
a view's two scores, looked at anew every LOOK_FRAMES frames, and when.
*/

#include "cseries.h"

#include "game/game.h"
#include "game/game_engine.h"
#include "game/player_control.h"
#include "game/players.h"
#include "memory/data.h"
#include "render/render.h"

#include "../src/n64.h"
#include "n64_live_score_module.h"

/* (a power of two) */
#define LOOK_FRAMES 4

extern struct game_variant global_variant;

/* a score in the unit the game counts to its score to win: King of the Hill
and Oddball keep ticks, shown in whole seconds as their own messages show
them; a free-for-all Race player's score is a ranking key (laps and the
lap's flags), shown as the laps Halo's own score shows
(race_get_score_string); the others (kills, flags, Team Race's laps) as
they are */
static long shown(
	long score,
	long player_index,
	boolean time,
	boolean laps)
{
	if (time)
		return score / TICKS_PER_SECOND;
	if (laps)
		return player_get(player_index)->statistics.multiplayer_statistics.race_statistics.laps;
	return score;
}

/* the view's player's score and the best other's (team games: the teams'),
below 0 too (Slayer's suicides); 0 for the other without another player */
static void look(
	struct n64_live_score *score,
	long player_index)
{
	long engine = global_variant.game_engine_index;
	boolean teams = game_engine_has_teams();
	/* (Oddball's ball type 2, "terminator", counts kills) */
	boolean time = engine == game_engine_king ||
		(engine == game_engine_oddball && global_variant.game_engine_variant.oddball.oddball_ball_type != 2);
	boolean laps = engine == game_engine_race && !teams;
	short whose = teams ? _get_score_team : _get_score_individual;
	long mine = game_engine->get_player_score(player_index, whose), other = 0, other_index = NONE;
	struct data_iterator iterator;
	struct player_datum *player;

	data_iterator_new(&iterator, player_data);
	while ((player = data_iterator_next(&iterator)) != NULL)
	{
		long theirs;

		if (iterator.datum_index == player_index ||
			(teams && player->team_index == player_get(player_index)->team_index))
			continue;
		theirs = game_engine->get_player_score(iterator.datum_index, whose);
		if (other_index == NONE || theirs > other)
			other = theirs, other_index = iterator.datum_index;
	}
	score->mine = shown(mine, player_index, time, laps);
	score->other = other_index == NONE ? 0 : shown(other, other_index, time, laps);
	score->leads = other_index != NONE && other > mine;
	score->limit = PIN(global_variant.universal_variant.score_to_win, 1, 1000000) * (time ? 60 : 1);
	score->time = time;
	score->open = global_variant.universal_variant.score_to_win == N64_SCORE_TO_WIN_NONE;
	score->players = local_player_count();
	score->zoomed = player_control_get_zoom_level(render.local_player_index) != NONE;
	return;
}

static void draw(
	int view)
{
	static unsigned char frames[MAXIMUM_LOCAL_PLAYERS];
	long player_index = local_player_get_player_index(render.local_player_index);
	struct n64_live_score score;

	if (view < 0 || view >= MAXIMUM_LOCAL_PLAYERS || player_index == NONE || !game_engine->get_player_score)
		return;
	/* (the views' turns apart: one of four looks in a frame) */
	if (!(frames[view]++ + view & LOOK_FRAMES - 1) || !n64_live_score_recorded(view))
	{
		look(&score, player_index);
		n64_live_score_record(view, &score);
	}
	n64_live_score_show(view);
	return;
}

/* the module's one export */
const struct n64_live_score_entries n64_live_score_entries =
{
	n64_live_score_prepare_face,
	draw,
	n64_live_score_release_face,
	n64_live_score_recordings
};
