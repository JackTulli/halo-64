/*
N64_SCORE_TABLE.H

The scores' table at a game's end. source/game/game_engine.c builds it
from Halo's own rows, places and strings (game_engine_rasterize_in_game_score
and game_engine_post_rasterize_post_game's), and
port/n64/game/n64_hud_game.c draws it after the view's HUD, both styles:

- the ending table: while the game ends (postgame state 1, 7 seconds),
  each view's title, place, name and score, its own player's row marked
  (its band, its text brighter as Halo's own row);
- the carnage report: after it (states 2 and 3), the one view with no
  world, as Halo's: its background (the header picture, the shaded panel,
  the rule), the teams' totals, then every player's place, name, score,
  kills, assists and deaths in Halo's colours at Halo's places; its prompt
  (B QUIT, A NEW GAME) fading in over state 3's first second, 12 to 13
  seconds after the end. Then a player's A or START goes to the menu's setup screen, the
  game's choices kept (the menu shows no table of its own after such a
  game: n64_game.c n64_game_results), B to the menu's title; no time-out.

The scores are in the unit the game counts to its score to win: King of
the Hill and Oddball in whole seconds, from 1000 s on as minutes:seconds
("16:40"); a Race player's laps (a Team Race's total, the team's laps);
kills (below 0 too) and flags as they are.

Not in Firefight (a game against the AI, with its own wave, lives and score
line, and its own results page in the menu, n64_menu.c draw_results).

The record is on the heap only while a table shows (game_engine.c), built
again only when a score changes; each view's layout is measured once for
it (n64_hud_game.c). The report's module and header picture are loaded when
the report first shows and freed with the map (n64_hud_game.c, n64_hud.c).
*/

#ifndef N64_SCORE_TABLE_H
#define N64_SCORE_TABLE_H

#define N64_TABLE_PLAYERS 16
/* the views' layouts: the 4 players' views, and the one view after the game */
#define N64_TABLE_VIEWS 5

enum
{
	N64_TABLE_PLACE,
	N64_TABLE_NAME,
	N64_TABLE_SCORE,
	N64_TABLE_KILLS,
	N64_TABLE_ASSISTS,
	N64_TABLE_DEATHS,
	N64_TABLE_COLUMNS
};

struct n64_table_row
{
	long player_index;
	/* the cells' text: Halo's place ("1st" to "16th"; ties share one), the
	name, the score, kills, assists, deaths */
	char cell[N64_TABLE_COLUMNS][12];
	signed char team; /* 0 red, 1 blue; -1 without teams */
	unsigned char best; /* (after the game) bit c: the best of column c, as Halo marks it */
	unsigned char local; /* a player on this N64's controllers */
};

/* a view's layout (n64_hud_game.c), measured for the table and the view
as they are now (key) */
struct n64_table_layout
{
	long key[8];
	float x0, x1, squeeze, gap, pad;
	/* (the report: the teams' totals' x; the headings' row's top, the
	rule's line, Halo's empty rows left in. The ending table: its rows'
	lines over the font's extent, spare) */
	float total_x;
	short y0, height, pitch, toff, padv, rule, head_y, rule_y, spare, extra;
	/* (team_line: the report's teams' totals on one line) */
	unsigned char title, headings, team_line;
	signed char columns[N64_TABLE_COLUMNS + 1];
	float x[N64_TABLE_COLUMNS], width[N64_TABLE_COLUMNS];
};

struct n64_table
{
	int count, teams, postgame;
	/* one more each build (the layouts' key); the scores and counts it was
	built from (built again when they change) */
	long generation, signature;
	char headings[N64_TABLE_COLUMNS][10];
	/* the teams, the winner first: name and total */
	char team_name[2][12], team_score[2][12];
	signed char team_index[2];
	struct n64_table_layout layouts[N64_TABLE_VIEWS];
	/* (the last: on the heap only as many as the game has players) */
	struct n64_table_row rows[N64_TABLE_PLAYERS];
};

/* the view's table, after its HUD (n64_render_game.c): the current view's
(render.local_player_index; NONE: the one view after the game) */
void n64_game_engine_score_table(void);
/* a number for what the carnage report shows, the same as long as that rests;
0 while it changes (n64_hud_rest) */
long n64_game_engine_report_shown(void);
/* the ending table drawn in the current view (n64_hud_game.c): its title
(none: NULL), the view's own player (NONE: none), its opacity; the view's
layout kept in the table */
void n64_hud_score_table(struct n64_table *table, const char *title, long view_player_index, float alpha);
/* the carnage report (n64_hud_game.c: its module's, n64_report.c): its module
in memory before the view records its HUD (n64_render_game.c), and whether
that is settled; drawn, its prompt's opacity, its layout kept in the table; its
module and header picture given back (with the map: game_engine.c) */
void n64_hud_carnage_prepare(void);
int n64_hud_carnage_settled(void);
void n64_hud_carnage_report(struct n64_table *table, float prompt_alpha);
void n64_hud_carnage_release(void);

/* the report's module (rom:/report.dso, n64_report.c) and its one export */
#define N64_REPORT_MODULE "rom:/report.dso"
#define N64_REPORT_ENTRIES "n64_report_entries"
struct n64_report_entries
{
	void (*draw)(struct n64_table *table, float prompt_alpha);
};

#endif
