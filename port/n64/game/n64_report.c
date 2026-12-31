/*
N64_REPORT.C

The carnage report (n64_score_table.h): after a multiplayer game, the one
view, its world not drawn (n64_render_game.c), as Halo's
game_engine_post_rasterize_post_game draws it over its black screen, at
Halo's places on its 640x480 screen: the background (Halo's bitmap
ui\shell\bitmaps\postgame_carnage_report: the header picture, the shaded
panel, a dark band and a rule); the teams' totals, the headings and every
player's row in Halo's colours, the six columns at Halo's tab stops where
the text fits between them (else as far apart as fit); the prompt in the
footer, fading in.

A module (rom:/report.dso, tools/n64_build.py): loaded when the report
first shows, given back with the map (n64_hud_game.c n64_hud_carnage_report,
n64_hud_carnage_release), so that a game keeps none of its code. The small
table helpers are copies of n64_hud_game.c's: imported, the program would
keep a standalone copy of each besides its own (n64_module_imports.h).
*/

#include "cseries.h"

#include "render/render.h"

#include "../src/n64.h"
#include "../src/n64_score_table.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

/* Halo's 640x480 layout's lines in the N64's (n64_hud_game.c's) */
static real hud_y(
	real y)
{
	return y * n64_render_layout_scale_y();
}

/* ---------- the table's helpers (n64_hud_game.c's) */

static unsigned long table_fade(
	unsigned long argb,
	real alpha)
{
	real a = (real)(argb >> 24) * PIN(alpha, 0.f, 1.f);

	return ((unsigned long)a << 24) | (argb & 0xFFFFFFu);
}

static real table_width(
	const struct n64_table_layout *l,
	const char *text)
{
	return n64_hud_text_width(text) * l->squeeze;
}

/* a cell's text from x, or ending at x (right); y the row's top; cut to
limit pixels (0: none) */
static void table_text(
	const struct n64_table_layout *l,
	real alpha,
	real x,
	int y,
	int right,
	unsigned long color,
	const char *text,
	real limit)
{
	char cut[16];

	if (!text[0])
		return;
	if (limit > 0.f && table_width(l, text) > limit + 0.01f)
	{
		int n;

		snprintf(cut, sizeof(cut), "%s", text);
		for (n = (int)strlen(cut); n > 0 && table_width(l, cut) > limit + 0.01f; n--)
			cut[n - 1] = 0;
		text = cut;
	}
	if (right)
		x -= table_width(l, text);
	n64_hud_text_squeezed((int)x, y + l->toff, table_fade(color, alpha), text, l->squeeze);
}

/* the columns' widths (the widest text of each); the table's width */
static real table_measure(
	const struct n64_table *t,
	struct n64_table_layout *l)
{
	real total = 0.f;
	int i, k;

	for (i = 0; l->columns[i] >= 0; i++)
	{
		int c = l->columns[i];

		l->width[c] = l->headings ? table_width(l, t->headings[c]) : 0.f;
		for (k = 0; k < t->count; k++)
			l->width[c] = MAX(l->width[c], table_width(l, t->rows[k].cell[c]));
		total += l->width[c] + (i ? l->gap : 0.f);
	}
	return total;
}

static void table_columns(
	struct n64_table_layout *l,
	const signed char *columns)
{
	int i;

	for (i = 0; columns[i] >= 0; i++)
		l->columns[i] = columns[i];
	l->columns[i] = -1;
}

/* the text's offset in a row of the layout's pitch: the tallest glyph's top
to the lowest's bottom centred in it, a spare line below (asc: the font's
ascent, cap: its tallest glyph above the baseline, desc: its lowest
below) */
static short table_text_offset(
	const struct n64_table_layout *l,
	int asc,
	int cap,
	int desc)
{
	return (short)((l->pitch - (cap + desc)) / 2 - (asc - cap));
}

/* (the layout's key: the table and the view as they are now) */
static int table_key(
	struct n64_table *t,
	struct n64_table_layout *l,
	long title_width)
{
	rectangle2d w = render.camera.window_bounds;
	long key[8];

	key[0] = t->generation;
	key[1] = ((long)n64_render_screen_width() << 16) | n64_render_screen_height();
	key[2] = ((long)w.x0 << 16) | (w.y0 & 0xFFFF);
	key[3] = ((long)w.x1 << 16) | (w.y1 & 0xFFFF);
	key[4] = (long)(n64_render_hud_squeeze() * 1000.f);
	key[5] = n64_hud_inset();
	key[6] = title_width;
	key[7] = (long)(n64_render_layout_scale_x() * 1000.f);
	if (!memcmp(l->key, key, sizeof(key)))
		return 0;
	memcpy(l->key, key, sizeof(key));
	return 1;
}

/* ---------- the report */

/* Halo's background, blended over black: the panel's top edge (line 70),
its shading (71 to 404), the dark band (404 to 407), the rule (407) */
#define REPORT_EDGE 0xFF082C5Au
#define REPORT_PANEL_TOP 0x072349u
#define REPORT_PANEL_BOTTOM 0x02050Bu
#define REPORT_BAND 0xFF000707u
#define REPORT_RULE 0xFF2483DFu
/* the header picture's place (tools/n64/ui.py CARNAGE_BOX: its left edge,
its top), its letters' first column (the P's, in the bitmap), and its
words' colour without it */
#define REPORT_HEADER_X 36.f
#define REPORT_HEADER_Y 16.f
#define REPORT_HEADER_INK 66.f
#define REPORT_HEADER_TEXT 0xFF2585E1u
/* Halo's colours (get_postgame_hilite_colors): the text, the places of the
players on this N64 (yellow), each column's best, the teams' names */
#define REPORT_TEXT 0xFF75BAFFu
#define REPORT_LOCAL 0xFFFFFF00u
#define REPORT_BEST 0xFFFAF5F5u
static const unsigned long report_team_text[2] = { 0xFFCC6666u, 0xFF6666CCu };
/* Halo's rows (drawline: 18 lines apart from the screen's top): the
teams' totals on rows 4 and 5, the headings on 7, the players from 8; its
tab stops, and the teams' totals' */
#define REPORT_ROW 18.f
static const short report_stops[N64_TABLE_COLUMNS] = { 50, 125, 250, 350, 410, 500 };
#define REPORT_TOTAL_STOP 200
/* the original's smallest space between two columns: Kills' stop to
Assists', less the Kills heading's width, in Halo's large font (the
report's): 21 units, against its six headings' 312 */
#define REPORT_GAP 21.f
#define REPORT_HEADINGS 312.f

/* Halo's 640 units across the whole screen (not squeezed about the
middle with the anamorphic picture: the report's places) */
static real report_x(
	real x)
{
	return x * n64_render_layout_scale_x();
}

/* the report's layout. Down: the first of these that fits, the rows from
Halo's row 4: Halo's rows (18 lines apart; at 240 lines, as far apart as
the font's tallest glyph and lowest and a line) with its empty rows (the
headings on row 7, the teams' totals above them) in its panel; then no
empty rows, the rows as close as the font; the panel longer, down to the
footer's room over the screen's bottom (less the HUD inset); the teams'
totals on one line; the rows 2 lines closer than the font's extent (its
tallest glyph and lowest descender rarely meet); 3 lines closer (a g or y
meets a tall letter right under it), which keeps the headings with 12 to 16
players and a large HUD inset; without the headings; at last as close as
the room needs.
Across: the columns at Halo's tab stops if each one's widest text ends two
spaces before the next; else the original's smallest space apart (its
proportion to the text: REPORT_GAP), from Halo's first stop or further
left; where they still do not fit, the text and the spaces squeezed
together (not below 0.7: the spaces keep their proportion); at last the
names cut. (pre: the font's own squeeze, n64_hud_report_font) */
static void report_layout(
	const struct n64_table *t,
	struct n64_table_layout *l,
	real pre)
{
	static const signed char all[] = { N64_TABLE_PLACE, N64_TABLE_NAME, N64_TABLE_SCORE, N64_TABLE_KILLS,
		N64_TABLE_ASSISTS, N64_TABLE_DEATHS, -1 };
	static const struct
	{
		unsigned char spare, team_line, headings, longer;
		signed char closer;
	} steps[] = {
		{ 1, 0, 1, 0, -1 }, { 0, 0, 1, 0, 0 }, { 0, 0, 1, 1, 0 }, { 0, 1, 1, 1, 0 }, { 0, 1, 1, 1, 2 }, { 0, 1, 1, 1, 3 },
		{ 0, 1, 0, 1, 2 },
	};
	int inset = n64_hud_inset() * 2, asc, desc, cap, squeezable, font, rows = 0, s, i, fit = 1, pass;
	real top, bottom = 0.f, band = hud_y(407.f) - hud_y(404.f), halo, left, right, space, sum, gap = 0.f, x = 0.f;

	n64_hud_text(0, 0, 0, "");
	squeezable = n64_hud_text_metrics(&asc, &desc, &cap);
	font = cap + desc;
	l->squeeze = 1.f / pre;
	l->title = 0;
	table_columns(l, all);

	/* down */
	top = hud_y(4.f * REPORT_ROW);
	halo = MAX(hud_y(REPORT_ROW) - hud_y(0.f), (real)(font + 1));
	for (s = 0; s < (int)(sizeof(steps) / sizeof(steps[0])); s++)
	{
		int team_rows = !t->teams ? 0 : steps[s].team_line ? 1 : 2;

		l->headings = steps[s].headings;
		l->team_line = steps[s].team_line;
		/* (Halo's empty rows: the one between the teams' totals and the
		headings; without teams, the totals' rows and that one) */
		l->spare = (short)(steps[s].spare ? (t->teams ? 1 : 3) : 0);
		rows = team_rows + l->spare + l->headings + t->count;
		/* (the rows' end: Halo's panel's, or over the footer's room -- a row
		of the font and its two lines -- the rule and the band) */
		bottom = steps[s].longer ? hud_y(480.f - inset) - (font + 2) - 1.f - band : hud_y(404.f);
		l->pitch = (short)MIN(halo, floorf((bottom - top) / rows));
		if (l->pitch >= font - steps[s].closer)
			break;
	}
	/* (none fits: the last step's rows as close as the room needs -- the
	rule and the prompt stay clear of them) */
	if (s == (int)(sizeof(steps) / sizeof(steps[0])))
		l->pitch = (short)MAX(1.f, floorf((bottom - top) / rows));
	l->y0 = (short)top;
	l->head_y = (short)(top + ((t->teams ? (l->team_line ? 1 : 2) : 0) + l->spare) * l->pitch);
	/* (the rule under the rows' end and the band, not above Halo's) */
	l->rule_y = (short)MAX(floorf(hud_y(407.f)), ceilf(top + rows * l->pitch + band));
	l->toff = table_text_offset(l, asc, cap, desc);

	/* across (on the whole screen, the anamorphic picture's too: the report
	has no world to match; its text squeezed with the HUD's) */
	left = report_x((real)MAX(inset, 32));
	right = report_x(640.f - MAX(inset, 32));
	space = table_width(l, " ");
	l->gap = 0.f;
	sum = table_measure(t, l);
	for (i = 0; i < N64_TABLE_COLUMNS; i++)
	{
		real end = i + 1 < N64_TABLE_COLUMNS ? report_x(report_stops[i + 1]) - 2.f * space : right;

		if (report_x(report_stops[i]) + l->width[i] > end)
			fit = 0;
	}
	if (fit)
	{
		for (i = 0; i < N64_TABLE_COLUMNS; i++)
			l->x[i] = report_x(report_stops[i]);
		l->total_x = report_x(REPORT_TOTAL_STOP);
		return;
	}
	for (pass = 0; pass < 2; pass++)
	{
		real heads = 0.f;

		for (i = 0; i < N64_TABLE_COLUMNS; i++)
			heads += table_width(l, t->headings[i]);
		gap = heads * (REPORT_GAP / REPORT_HEADINGS);
		x = MAX(left, MIN(report_x(report_stops[0]), right - sum - (N64_TABLE_COLUMNS - 1) * gap));
		if (pass || !squeezable || x + sum + (N64_TABLE_COLUMNS - 1) * gap <= right + 0.01f)
			break;
		/* (the text's width and the spaces' are in proportion to the
		squeeze: one step) */
		l->squeeze = MAX(0.7f / pre, l->squeeze * (right - left) / (sum + (N64_TABLE_COLUMNS - 1) * gap));
		sum = table_measure(t, l);
	}
	/* (still wider: the names cut to the room) */
	if (x + sum + (N64_TABLE_COLUMNS - 1) * gap > right)
		l->width[N64_TABLE_NAME] = MAX(0.f, l->width[N64_TABLE_NAME] - (x + sum + (N64_TABLE_COLUMNS - 1) * gap - right));
	for (i = 0; i < N64_TABLE_COLUMNS; i++)
	{
		l->x[i] = x;
		x += l->width[i] + gap;
	}
	l->total_x = l->x[N64_TABLE_SCORE];
}

/* where the table's first row's ink starts across: its first text (the
winning team's name, the Place heading, or the first player's place) as
table_text draws it from the Place column */
static real report_first_ink(
	const struct n64_table *t,
	const struct n64_table_layout *l)
{
	const char *first = t->teams ? t->team_name[0] : l->headings ? t->headings[N64_TABLE_PLACE] :
		t->count ? t->rows[0].cell[N64_TABLE_PLACE] : "";

	return (real)(int)l->x[N64_TABLE_PLACE] + n64_hud_text_ink(first) * l->squeeze;
}

/* the prompt: the B button, QUIT, the A button, NEW GAME (Halo's order,
the N64's buttons as the pause menu draws them), its right end
at x1, in a row of the font and two lines from y; without the HUD font,
the text alone */
static void report_prompt(
	const struct n64_table_layout *l,
	real alpha,
	real x1,
	int y)
{
	static const char again[] = " NEW GAME", quit[] = " QUIT", between[] = "    ";
	int asc, desc, cap, baseline, height;
	real a, b, x;
	unsigned long color = table_fade(REPORT_TEXT, alpha);

	n64_hud_text_metrics(&asc, &desc, &cap);
	height = cap + desc + 2;
	baseline = y + 1 + cap;
	a = n64_hud_button(0.f, baseline, y, y + height, "A", alpha, 0);
	b = n64_hud_button(0.f, baseline, y, y + height, "B", alpha, 0);
	if (a <= 0.f || b <= 0.f)
	{
		static const char words[] = "B QUIT    A NEW GAME";

		n64_hud_text_squeezed((int)(x1 - table_width(l, words)), baseline - asc, color, words, l->squeeze);
		return;
	}
	x = x1 - (b + table_width(l, quit) + table_width(l, between) + a + table_width(l, again));
	n64_hud_button(x, baseline, y, y + height, "B", alpha, 1);
	x += b;
	n64_hud_text_squeezed((int)x, baseline - asc, color, quit, l->squeeze);
	x += table_width(l, quit) + table_width(l, between);
	n64_hud_button(x, baseline, y, y + height, "A", alpha, 1);
	n64_hud_text_squeezed((int)(x + a), baseline - asc, color, again, l->squeeze);
}

static void report_draw(
	struct n64_table *t,
	float prompt_alpha)
{
	struct n64_table_layout *l = &t->layouts[N64_TABLE_VIEWS - 1];
	int width = n64_render_screen_width(), inset = n64_hud_inset() * 2, kind, i, k, y, asc, desc, cap;
	real scale_x = n64_render_layout_scale_x(), edge = floorf(hud_y(70.f)), band, foot, ink;
	/* (the text in the pause screens' font: at 640x240 the 240-line one,
	whose rows fit Halo's; the layout kept for the font it measured) */
	real pre = n64_hud_report_font(t->count > 12 ? 2 : 1);

	if (table_key(t, l, -2 - n64_hud_text_height()))
		report_layout(t, l, pre);
	n64_hud_text_metrics(&asc, &desc, &cap);
	band = l->rule_y - (floorf(hud_y(407.f)) - floorf(hud_y(404.f)));

	/* the background, as wide as the screen (the anamorphic picture's too):
	the panel down to the band and the rule (Halo's, or lower for more rows) */
	n64_hud_fill(0.f, edge, (float)width, edge + 1.f, REPORT_EDGE);
	n64_hud_gradient(0.f, edge + 1.f, (float)width, band, REPORT_PANEL_TOP, REPORT_PANEL_BOTTOM);
	n64_hud_fill(0.f, band, (float)width, (float)l->rule_y, REPORT_BAND);
	n64_hud_fill(0.f, (float)l->rule_y, (float)width, (float)l->rule_y + 1.f, REPORT_RULE);
	/* the header: Halo's picture for the display (its rows 1:1; across,
	squeezed with the HUD), or its words in the HUD's font; its letters'
	left edge on the table's first row's (not rounded: squeezed, the
	picture is filtered from where it falls) */
	ink = report_first_ink(t, l);
	kind = n64_render_screen_height() >= 480 ? 2 : scale_x >= 0.75f ? 1 : 0;
	if (!n64_hud_report_header_draw(kind,
		ink - (REPORT_HEADER_INK - REPORT_HEADER_X) * scale_x * n64_render_hud_squeeze(),
		floorf(hud_y(REPORT_HEADER_Y)), scale_x / (kind ? 1.f : 0.5f) * n64_render_hud_squeeze()))
	{
		static const char words[] = "POSTGAME CARNAGE REPORT";
		/* (the words' capitals centred on the header's) */
		int baseline = (int)(hud_y(52.f) + cap * 0.5f);

		n64_hud_text_squeezed((int)floorf(ink - n64_hud_text_ink(words) * l->squeeze + 0.5f), baseline - asc,
			REPORT_HEADER_TEXT, words, l->squeeze);
	}

	/* the teams' totals, the winner first (on one line, or Halo's two) */
	y = l->y0;
	if (t->teams)
	{
		real x = l->x[N64_TABLE_PLACE];

		for (k = 0; k < 2; k++)
		{
			if (!l->team_line)
				x = l->x[N64_TABLE_PLACE];
			table_text(l, 1.f, x, y, 0, REPORT_TEXT, t->team_name[k], 0.f);
			x = MAX(l->team_line ? 0.f : l->total_x, x + table_width(l, t->team_name[k]) + table_width(l, " "));
			table_text(l, 1.f, x, y, 0, REPORT_TEXT, t->team_score[k], 0.f);
			x += table_width(l, t->team_score[k]) + table_width(l, "    ");
			if (!l->team_line)
				y += l->pitch;
		}
	}
	/* the headings, then a row a player: the place yellow for the players
	on this N64, the name in its team's colour, each column's best near
	white */
	y = l->head_y;
	if (l->headings)
	{
		for (i = 0; i < N64_TABLE_COLUMNS; i++)
			table_text(l, 1.f, l->x[i], y, 0, REPORT_TEXT, t->headings[i], i == N64_TABLE_NAME ? l->width[i] : 0.f);
		y += l->pitch;
	}
	for (k = 0; k < t->count; k++, y += l->pitch)
	{
		const struct n64_table_row *r = &t->rows[k];

		for (i = 0; i < N64_TABLE_COLUMNS; i++)
		{
			unsigned long color = i == N64_TABLE_PLACE ? (r->local ? REPORT_LOCAL : REPORT_TEXT) :
				i == N64_TABLE_NAME ? (r->team >= 0 ? report_team_text[r->team & 1] : REPORT_TEXT) :
				(r->best >> i) & 1 ? REPORT_BEST : REPORT_TEXT;

			table_text(l, 1.f, l->x[i], y, 0, color, r->cell[i], i == N64_TABLE_NAME ? l->width[i] : 0.f);
		}
	}
	/* the prompt in the footer under the rule (Halo's: to line 443; lower
	under a longer panel), its right end at Halo's (in from the HUD inset) */
	foot = MIN(MAX(hud_y(443.f), l->rule_y + 1.f + cap + desc + 2), hud_y(480.f - inset));
	if (prompt_alpha > 0.f)
		report_prompt(l, prompt_alpha, report_x(MIN(600.f, 640.f - inset)),
			(int)((l->rule_y + 1.f + foot - (cap + desc + 2)) * 0.5f));
	n64_hud_report_font(0);
}

/* ---------- the module's entry points (n64_score_table.h) */

const struct n64_report_entries n64_report_entries =
{
	report_draw,
};
