"""The postgame carnage report and what goes with it at a game's end, built for this computer from the port's own
source, without retail data: the report's layout (every text inside the screen's HUD INSET, the headings kept for 2 to
16 players, no cell over the next, the rows, the rule and the prompt apart, the header over the first row's ink); its
module, which loads before the report records its HUD and leaves nothing behind game after game; the one recording of all
that it shows, kept as long as that rests; the objects, which rest behind it; the sound's fade to
Halo's gains and back; the header pictures that the converter writes."""
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from tests import test_n64_hud_program as program
from tests import test_n64_sound_last_place as last_place
from tools.n64 import rombuilder, ui

ROOT = Path(__file__).resolve().parents[1]
REPORT, GAME, TABLE, RENDER = ((ROOT / "port/n64" / name).read_text(encoding="utf-8")
                       for name in ("game/n64_report.c", "game/n64_hud_game.c", "src/n64_score_table.h", "game/n64_render_game.c"))

ENGINE, OBJECTS = ((ROOT / "source" / name).read_text(encoding="latin-1") for name in ("game/game_engine.c", "objects/objects.c"))
MATCH = (ROOT / "port/n64/game/n64_game.c").read_text(encoding="utf-8")


def without_includes(source):
    return re.sub(r"^#include .*$", "", source, flags=re.M)


# the program's part that the report calls: the display, a font of invented widths (in Halo's 640 units, as wide as its
# large font's) at the sizes of the cartridge's faces, and a list of all that is drawn
SCREEN = r"""
#define long int
typedef float real;
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define PIN(value, low, high) MAX(low, MIN(high, value))
typedef struct { short y0, x0, y1, x1; } rectangle2d;
static struct { struct { rectangle2d window_bounds, viewport_bounds; } camera; long local_player_index; } render;
static int width, height, inset, squeezed, asc, desc, cap, drawn, fills;
static float across, before = 1.f, squeeze;
static struct drawn { float x0, x1; int top, bottom; unsigned int color; char text[40]; } list[256];
static struct { float x0, y0, x1, y1; } fill[16];
static struct { float x, y, scale; int kind, there; } header = { .there = 1 };

static int n64_render_screen_width(void) { return width; }
static int n64_render_screen_height(void) { return height; }
static float n64_render_layout_scale_x(void) { return width / 640.f; }
static float n64_render_layout_scale_y(void) { return height / 480.f; }
static float n64_render_hud_squeeze(void) { return squeeze; }
static int n64_hud_inset(void) { return inset; }
static int n64_hud_text_height(void) { return asc + desc; }
static void n64_hud_text(int x, int y, unsigned int color, const char *text) { }
static int n64_hud_text_metrics(int *ascent, int *descent, int *top) { *ascent = asc, *descent = desc, *top = cap; return 1; }

/* the face for this display, as n64_hud.c's */
static float n64_hud_report_font(int on)
{
	if (!on)
		return 1.f;
	before = 1.f;
	if (width < 640 && on > 1)
		across = squeeze < 1.f ? .4f : .54f, asc = 9, desc = 3, cap = 9, before = squeeze;
	else if (width < 640 || height >= 480)
		across = .75f, asc = 14, desc = 3, cap = 11;
	else
		across = squeeze < 1.f ? .72f : 1.f, asc = 9, desc = 2, cap = 8, before = squeeze;
	return before;
}

static float letters(const char *text)
{
	float sum = 0.f;

	for (; *text; text++)
		sum += floorf((strchr("1ijl.:' ", *text) ? 6 : strchr("MWmw", *text) ? 16 : *text >= 'a' ? 10 : 13) * across + .5f);
	return sum;
}

static float n64_hud_text_width(const char *text) { return letters(text) * squeeze; }
static float n64_hud_text_ink(const char *text) { return text[0] ? squeeze : 0.f; }
static void draw(float x0, float x1, int top, int bottom, unsigned int color, const char *text)
{
	EXPECT(drawn < 256);
	list[drawn].x0 = x0, list[drawn].x1 = x1, list[drawn].top = top, list[drawn].bottom = bottom, list[drawn].color = color;
	snprintf(list[drawn++].text, 40, "%s", text);
}
static void n64_hud_text_squeezed(int x, int y, unsigned int color, const char *text, float more)
{
	draw(x, x + n64_hud_text_width(text) * more, y + asc - cap, y + asc + desc, color, text);
}
static float n64_hud_button(float x, int baseline, int y0, int y1, const char *name, float alpha, int draws)
{
	if (draws)
		draw(x, x + 14 * across, baseline - cap, baseline, 0, name);
	return 14 * across;
}
static void n64_hud_fill(float x0, float y0, float x1, float y1, unsigned int color)
{
	fill[fills].x0 = x0, fill[fills].y0 = y0, fill[fills].x1 = x1, fill[fills++].y1 = y1;
}
static void n64_hud_gradient(float x0, float y0, float x1, float y1, unsigned int top, unsigned int bottom) { n64_hud_fill(x0, y0, x1, y1, 0); }
static int n64_hud_report_header_draw(int kind, float x, float y, float scale)
{
	header.kind = kind, header.x = x, header.y = y, header.scale = scale;
	return header.there;
}
"""

LAYOUT = r"""
static struct drawn *find(const char *text)
{
	for (int i = 0; i < drawn; i++)
		if (!strcmp(list[i].text, text))
			return &list[i];
	return NULL;
}

static int tests;
static void one(int count, int teams, int longest)
{
	static const char *const headings[] = { "Place", "Name", "Score", "Kills", "Assists", "Deaths" };
	struct n64_table *t = calloc(1, sizeof(*t));
	struct n64_table_layout *l = &t->layouts[N64_TABLE_VIEWS - 1];
	float sx = width / 640.f, sy = height / 480.f, left = inset * 2 * sx, right = width - left;
	struct drawn *first, *quit, *again;
	int cells = 0, last = 0;

	t->count = count, t->teams = teams, t->generation = ++tests;
	for (int i = 0; i < 6; i++)
		strcpy(t->headings[i], headings[i]);
	strcpy(t->team_name[0], "Blue Team"), strcpy(t->team_name[1], "Red Team");
	strcpy(t->team_score[0], longest ? "166:40" : "25"), strcpy(t->team_score[1], "0");
	for (int k = 0; k < count; k++)
	{
		struct n64_table_row *r = &t->rows[k];

		sprintf(r->cell[0], "%d%s", k + 1, k > 2 ? "th" : k == 2 ? "rd" : k ? "nd" : "st");
		strcpy(r->cell[1], longest ? "WWWWWWWWWWW" : "Bot");
		strcpy(r->cell[2], longest ? "166:40" : "3");
		for (int i = 3; i < 6; i++)
			strcpy(r->cell[i], longest ? "128" : "7");
		r->team = teams ? k & 1 : -1, r->local = !k;
	}
	render.camera.window_bounds = (rectangle2d){ 0, 0, height, width };
	drawn = fills = 0;
	n64_report_entries.draw(t, 1.f);

	/* all inside the inset, the text under the header's words, over the screen's end */
	for (int i = 0; i < drawn; i++)
	{
		EXPECT(list[i].x0 >= left - 1.f && list[i].x1 <= right + 1.f);
		EXPECT(list[i].top >= floorf(70 * sy) && list[i].bottom <= height - inset * 2 * sy + .01f);
	}
	/* the headings always, a cell for each player in each column, 3 pixels or more between the cells of a row, a row's
	letters at most 3 lines into the row under it; short names at 640 across are not squeezed (the face for the wide
	picture is narrow of itself) */
	EXPECT(longest || width < 640 || fabsf(l->squeeze * before - 1.f) < .001f);
	EXPECT(l->headings);
	EXPECT(l->pitch >= cap + desc - 3);
	for (int i = 0; i < 6; i++)
		EXPECT(i == 1 ? list[(teams ? 4 : 0) + 1].top == l->head_y + l->toff + asc - cap : find(headings[i]) != NULL);
	for (int i = teams ? 4 : 0; i < (teams ? 4 : 0) + 6 * (count + 1); i++)
	{
		int column = (i - (teams ? 4 : 0)) % 6;

		EXPECT(list[i].text[0] && !strchr(list[i].text, ' '));
		if (column)
			EXPECT(list[i].top == list[i - 1].top && list[i].x0 >= list[i - 1].x1 + 3.f);
		last = MAX(last, list[i].bottom);
	}
	/* the panel, the band and the rule under the rows (their letters' feet may meet the band, not the rule), the prompt
	under the rule */
	EXPECT(fills == 4 && fill[1].y1 == fill[2].y0 && fill[2].y1 == fill[3].y0 && fill[3].x1 == width);
	EXPECT(l->head_y + l->pitch * (count + 1) <= fill[2].y0 && last <= fill[3].y0 + 1);
	quit = find(" QUIT"), again = find(" NEW GAME");
	EXPECT(quit && again && quit->x1 < again->x0 && quit->top > fill[3].y0 && again->top == quit->top);
	/* the header's letters begin where the first row's do: at most a pixel apart */
	first = &list[0];
	EXPECT(fabsf(header.x + (66 - 36) * sx * squeeze - (first->x0 + squeeze * l->squeeze)) < 1.f);
	EXPECT(header.kind == (height == 480 ? 2 : width == 640));
	free(t);
}

int main(void)
{
	static const int sizes[3][2] = { { 320, 240 }, { 640, 240 }, { 640, 480 } };

	for (int s = 0; s < 3; s++)
		for (int wide = 0; wide < 2; wide++)
			for (inset = 0; inset <= 20; inset++)
				for (int count = 2; count <= 16; count++)
					for (int k = 0; k < 4; k++)
					{
						width = sizes[s][0], height = sizes[s][1], squeeze = wide ? .75f : 1.f;
						one(count, k & 1, k >> 1);
					}
	EXPECT(tests == 3 * 2 * 21 * 15 * 4);
	/* (without the picture the words, inside the inset, over the panel) */
	header.there = 0, inset = 20, width = 320, height = 240, squeeze = 1.f;
	{
		struct n64_table t = { .count = 0 };

		drawn = fills = 0;
		n64_report_entries.draw(&t, 0.f);
		EXPECT(find("POSTGAME CARNAGE REPORT") && find("POSTGAME CARNAGE REPORT")->bottom <= 35 + 4 && !find(" QUIT"));
	}
	return 0;
}
"""

# the report's stand-in without its module: the standings of a whole game, and the prompt in words under them
STAND_IN = r"""
#define NONE -1
#define REPORT_TRIES 8
static const struct n64_report_entries *report_entries;
static int report_tries = REPORT_TRIES;
static float hud_x(float x) { return (x - 320.f) * n64_render_layout_scale_x() * squeeze + width * .5f; }
static float hud_y(float y) { return y * n64_render_layout_scale_y(); }
static void n64_hud_table_drawn(void) { }
TABLE_CODE
int main(void)
{
	static const int sizes[3][2] = { { 320, 240 }, { 640, 240 }, { 640, 480 } };
	static struct n64_table t;

	n64_hud_report_font(2);
	for (int k = 0; k < 3 * 21 * 15 * 2; k++)
	{
		int count = 2 + k / 2 % 15, last = 0, limit;

		width = sizes[k / 630][0], height = sizes[k / 630][1], inset = k / 30 % 21, squeeze = k & 1 ? .75f : 1.f;
		across = width / 640.f, asc = 14, desc = 3, cap = 11;
		limit = height - MAX(inset * 2, 32) * height / 480;
		render.camera.window_bounds = render.camera.viewport_bounds = (rectangle2d){ 0, 0, 480, 640 };
		t.count = count, t.generation = k + 1;
		for (int i = 0; i < 6; i++)
			strcpy(t.headings[i], "Kills");
		for (int i = 0; i < count; i++)
			strcpy(t.rows[i].cell[0], "16th"), strcpy(t.rows[i].cell[1], "WWWWWWWWWWW"), strcpy(t.rows[i].cell[2], "166:40"), t.rows[i].team = -1;
		drawn = fills = 0;
		n64_hud_carnage_report(&t, 1.f);
		EXPECT(drawn >= 3 * count + 1 && !strcmp(list[drawn - 1].text, "B QUIT    A NEW GAME") && !table_end);
		for (int i = 0; i < drawn - 1; i++)
		{
			EXPECT(list[i].top >= inset * height / 240 && list[i].x0 >= inset * across && list[i].x1 <= width - inset * across + 1.f);
			last = MAX(last, list[i].bottom);
		}
		EXPECT(fill[0].y1 <= list[drawn - 1].top && last <= list[drawn - 1].top + 3 && list[drawn - 1].bottom <= limit + desc);
		EXPECT(list[drawn - 1].x0 >= inset * across && list[drawn - 1].x1 <= width - inset * across);
		EXPECT(list[drawn - 2].top - list[drawn - 5].top >= 9);
	}
	return 0;
}
"""


# a heap by its free bytes, the models in it that the last frames drew (dropped only once those frames are over), the
# HUD's spare parts, and the module's loader as n64_module.c's: the margin beside it
HEAP = r"""
#define NONE -1
#define END_CODE
#define MODULE_BYTES 6400
struct n64_table { int count; };
struct n64_report_entries { void (*draw)(struct n64_table *table, float prompt_alpha); };
#define N64_REPORT_MODULE "rom:/report.dso"
#define N64_REPORT_ENTRIES "n64_report_entries"
static long heap;
static int frame, spare, recordings, modules, pictures, reports, tables, file = 1, recording;
static struct { long bytes; int drawn; } models[4];
static void n64_log(const char *line) { }
static unsigned long n64_heap_free(void) { return heap; }
static void n64_hud_release_spare(void) { EXPECT(!recording); heap += spare, spare = 0; }
static void n64_hud_forget_recordings(void) { EXPECT(!recording); recordings = 0; }
static void n64_hud_report_header_release(void) { EXPECT(!pictures || modules); heap += pictures, pictures = 0; }
static void draw(struct n64_table *t, float alpha) { EXPECT(recording); reports++; if (!pictures && heap >= 48 * 1024) heap -= pictures = 9000; }
static const struct n64_report_entries entries = { draw };
static void n64_hud_score_table(struct n64_table *t, const char *title, long player, float alpha) { EXPECT(recording && !title && player == NONE); tables++; }
/* (the table's words for the prompt, on a screen of 320x240) */
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define TABLE_TEXT 0xFF75BAFF
static int prompts;
static float hud_y(float y) { return y / 2; }
static int n64_render_screen_width(void) { return 320; }
static int n64_hud_inset(void) { return 20; }
static float n64_hud_text_width(const char *text) { return 7 * strlen(text); }
static int n64_hud_text_height(void) { return 14; }
static short table_end;
static unsigned table_fade(unsigned color, float alpha) { return (unsigned)(255 * alpha) << 24 | (color & 0xFFFFFF); }
static void n64_hud_text_squeezed(int x, int y, unsigned color, const char *text, float scale)
{
	EXPECT(tables && strstr(text, "B QUIT") && strstr(text, "A NEW GAME") && x >= 20 && x + 7 * strlen(text) <= 300 && y + 14 <= 220);
	prompts += color >> 24 == 255;
}
static void *n64_module_load(const char *path, const char *name, unsigned long margin, void **address)
{
	*address = NULL;
	EXPECT(!recording && !strcmp(path, "rom:/report.dso") && !strcmp(name, "n64_report_entries"));
	if (!file)
		return NULL;
	for (int i = 0; i < 4 && heap < MODULE_BYTES + (long)margin; i++)
		if (frame - models[i].drawn > 3)
			heap += models[i].bytes, models[i].bytes = 0;
	if (heap < MODULE_BYTES + (long)margin)
		return NULL;
	heap -= MODULE_BYTES, modules++;
	*address = (void *)&entries;
	return &modules;
}
static void n64_module_free(void *module) { EXPECT(module == &modules && modules == 1); modules--, heap += MODULE_BYTES; }
"""

ENDS = r"""
/* a report of so many frames on a heap with so much free: how many of them showed neither the report nor the table */
typedef struct { int x0, y0, x1, y1; } view_t;
static struct n64_table table = { 2 };
static float alpha;
/* (what the view is said to show, and as the HUD keeps it: a recording for as long as that stays) */
static long shown, kept;
static int again;
static void n64_hud_rest(long now) { shown = now; }
static long n64_game_engine_report_shown(void) { return n64_hud_carnage_settled() ? 1 + (alpha > 0) : 0; }
static int n64_hud_begin(int view, int x0, int y0, int x1, int y1)
{
	EXPECT(!recording);
	if (shown && shown == kept && recordings)
		return again++, 0;
	kept = shown, recordings = shown != 0;
	return recording = 1;
}
static void n64_hud_end(void)
{
	/* (recorded for good only with the report or the table in it) */
	EXPECT(!recording || !shown || reports + tables);
	recording = 0;
}
static void n64_game_engine_score_table(void) { n64_hud_carnage_report(&table, alpha); }
/* the view's part of the program's frame (n64_render_game.c), up to the world's objects */
static void view_frame(int report_frame)
{
	view_t view = { 0, 0, 320, 240 };

	for (int window_index = 0; window_index < 1; window_index++)
	{
		VIEW_FRAME
		EXPECT(!report_frame);
	}
}
static int end(long free_bytes, int spare_bytes, long model_bytes, int frames)
{
	int black = 0;

	heap = free_bytes, spare = spare_bytes, recordings = 4, reports = tables = prompts = again = kept = 0;
	for (int i = 0; i < 4; i++)
		models[i].bytes = model_bytes, models[i].drawn = frame;
	for (int i = 0; i < frames; i++)
	{
		frame++;
		/* (the prompt is up at the last frame) */
		alpha = i == frames - 1;
		view_frame(1);
		EXPECT(!spare && !recording);
		black += reports + tables == 0;
	}
	/* (drawn twice, without the prompt and with it, and shown again in all other frames) */
	EXPECT(reports + tables == 2 && again == frames - black - 2 && !(reports && tables) && prompts == !!tables);
	return black;
}

int main(void)
{
	/* room: the report from its first frame, its picture too */
	EXPECT(end(400 * 1024, 0, 0, 100) == 0 && reports == 2 && pictures);
	n64_hud_carnage_release();
	EXPECT(heap == 400 * 1024 && !modules && !recordings);
	/* 66 KB free and 12 KB of the HUD's spare: given back first */
	EXPECT(end(66 * 1024, 12 * 1024, 0, 100) == 0 && reports == 2);
	n64_hud_carnage_release();
	EXPECT(heap == 78 * 1024);
	/* a full heap, its models drawn in the frames before: the screen black for three frames, then the report and its
	picture */
	EXPECT(end(10 * 1024, 0, 30 * 1024, 100) == 3 && reports == 2 && pictures);
	n64_hud_carnage_release();
	/* room for the module alone: at the last try, and no picture */
	EXPECT(end(20 * 1024, 0, 0, 100) == 7 && reports == 2 && !pictures);
	n64_hud_carnage_release();
	/* no room at all, or no file: the ending table, soon, and the prompt in words */
	EXPECT(end(5 * 1024, 0, 0, 100) == 7 && tables == 2);
	n64_hud_carnage_release();
	file = 0;
	EXPECT(end(400 * 1024, 0, 0, 100) == 7 && tables == 2);
	n64_hud_carnage_release();
	file = 1;
	/* ten games: each one's report, nothing kept; a map without a report gives back nothing */
	for (int i = 0; i < 10; i++)
	{
		EXPECT(end(200 * 1024, 0, 0, 30) == 0 && reports == 2 && modules == 1);
		n64_hud_carnage_release();
		n64_hud_carnage_release();
		EXPECT(heap == 200 * 1024 && !modules && !pictures && !recordings);
	}
	return 0;
}
"""

# what the report shows, in one number (game_engine.c), over the end's states: two players, a score each
SHOWN = r"""
#define PIN(value, low, high) ((value) < (low) ? (low) : (value) > (high) ? (high) : (value))
typedef float real;
static struct { long postgame_state; real postgame_progress; } game_engine_globals;
static void *game_engine = &game_engine_globals;
static long scores[2] = { 3, 5 };
static int settled = 1;
static int n64_hud_carnage_settled(void) { return settled; }
static long n64_table_signature(void) { return scores[0] * 31 + scores[1]; }
FUNCTIONS
static long at(long state, real progress)
{
	game_engine_globals.postgame_state = state, game_engine_globals.postgame_progress = progress;
	return n64_game_engine_report_shown();
}
int main(void)
{
	long before = at(2, 0), after = at(3, 1);

	EXPECT(before && after && before != after);
	/* (at rest: the same; state 2 has a progress of its own) */
	EXPECT(at(2, .5f) == before && at(2, 1) == before && at(3, 1) == after && at(3, 40) == after && at(3, 0) == before);
	/* the prompt fades in; the module not in yet */
	EXPECT(!at(3, .01f) && !at(3, .5f) && !at(3, .99f));
	settled = 0;
	EXPECT(!at(2, 0) && !at(3, 1));
	settled = 1, scores[1]++;
	EXPECT(at(2, 0) && at(2, 0) != before && at(3, 1) != after && at(3, 1) != at(2, 0));
	/* (a number of 0 would say that it changes) */
	scores[0] = scores[1] = 0;
	EXPECT(at(2, 0) && at(3, 1) && n64_report_prompt() == 1);
	game_engine = NULL;
	EXPECT(!at(2, 0));
	return 0;
}
"""

# the sound's end: a sound of each class that goes on (without a place, on an object), one a game; the game's four calls
FADE = r"""
char const *n64_loaded_map_name(void) { return "a map"; }
static struct { struct n64_sound_definition definition; struct n64_sound_pitch_range range; struct n64_sound_permutation permutation; } records[NUMBER_OF_N64_SOUND_CLASSES];
static void *tag_get(long group, long index) { (void)group; return &records[index]; }
#define EXPECT(condition) ((condition) ? (void)0 : (printf("line %d: %s, class %d\n", __LINE__, #condition, k), exit(1)))
#line 1

static int const ambient[NUMBER_OF_N64_SOUND_CLASSES] = { AMBIENT };

int main(void)
{
	real_vector3d forward = { 1.f, 0.f, 0.f };
	int k = 0;

	for (k = 0; k < NUMBER_OF_N64_SOUND_CLASSES; k++)
	{
		records[k].definition = (struct n64_sound_definition){ .sound_class = k, .pitch_range_count = 1, .minimum_distance = 2.f, .maximum_distance = 40.f,
			.random_pitch_lower = 1.f, .random_pitch_upper = 1.f, .gain_modifier = 1.f, .zero_gain_modifier = 4096, .one_gain_modifier = 4096,
			.zero_pitch_modifier = 4096, .one_pitch_modifier = 4096 };
		records[k].range = (struct n64_sound_pitch_range){ .bend_lower = 0.f, .bend_upper = 9.f, .playback_rate = 1.f, .permutation_count = 1, .previous_permutation = NONE };
		records[k].permutation = (struct n64_sound_permutation){ .file = 1, .gain = 255 };
	}
	players = 1;
	cameras[0].forward = (real_vector3d){ 1.f, 0.f, 0.f }, cameras[0].up = (real_vector3d){ 0.f, 0.f, 1.f };
	objects[1].there = 1;
	objects[1].node = (real_matrix4x3){ 1.f, { 1.f, 0.f, 0.f }, { 0.f, 1.f, 0.f }, { 0.f, 0.f, 1.f }, { 1.f, 0.f, 0.f } };
	game_sound_initialize();
	for (int game = 0; game < 2 * NUMBER_OF_N64_SOUND_CLASSES; game++)
	{
		real_point3d at = { 0.f, 0.f, 0.f };
		long index, voice;

		k = game % NUMBER_OF_N64_SOUND_CLASSES;
		game_sound_initialize_for_new_map();
		index = game == k ? unspatialized_impulse_sound_new(k, 1.f) : object_impulse_sound_new(1, k, 0, &at, &forward, 1.f);
		EXPECT(index != NONE);
		voice = playing_get(index)->voice;
		/* (every game's sound as loud as the first's) */
		EXPECT(fabsf(voices[voice].volume - 0.7f) < 0.001f);
		/* the game's end, as game_engine.c calls it */
		sound_class_set_gain("", 0.f, 30);
		sound_class_set_gain("ambient_nature", 0.2f, 30);
		sound_class_set_gain("ambient_machinery", 0.2f, 30);
		sound_class_set_gain("ambient_computers", 0.2f, 30);
		for (int step = 1; step <= 40; step++)
		{
			float part = step >= 30 ? 1.f : step / 30.f;

			game_sound_update(1.f / 30.f);
			EXPECT(fabsf(voices[voice].volume - 0.7f * (1.f - part * (ambient[k] ? .8f : 1.f))) < 0.002f);
		}
		EXPECT(ambient[k] || voices[voice].volume < 1e-6f);
		game_sound_dispose_from_old_map();
	}
	return 0;
}
"""


# objects_update with eight objects: active ones, a new one, one that goes, and none behind the last two
REST = r"""
#define HALO_N64 1
typedef unsigned char boolean;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define TEST_FLAG(flags, bit) (((flags) >> (bit)) & 1)
#define SET_FLAG(flags, bit, value) ((flags) = (value) ? (flags) | 1 << (bit) : (flags) & ~(1 << (bit)))
#define BIT_VECTOR_SIZE_IN_BYTES(count) (((count) + 7) / 8)
#define BIT_VECTOR_TEST_FLAG(bits, bit) (((bits)[(bit) / 32] >> ((bit) % 32)) & 1)
#define csmemcmp memcmp
#define match_assert(file, line, condition)
#define profile_enter(section)
#define profile_exit(section)
#define DATUM_INDEX_NEW(index, identifier) ((index) | (identifier) << 16)
struct profile_section { char const *name; long index; boolean active; };
enum { _object_header_active_bit, _object_header_being_created_bit, _object_header_being_deleted_bit, _object_header_do_not_update_bit,
	_object_header_automatically_deactivate_bit, _object_header_connected_to_map_bit, _object_header_child_bit };
enum { _object_deleted_when_deactivated_bit, _object_at_rest_bit };
enum { _object_type_biped, _object_type_vehicle, _object_type_weapon, _object_mask_unit = 3 };
struct object_datum { struct { unsigned long flags; long parent_object_index, next_object_index; } object; struct { long player_index; } unit; } data;
struct object_header_datum { short identifier, cluster_index; unsigned flags; unsigned char type; struct object_datum *datum; } headers[8];
struct { struct object_header_datum *data; short count; } pool = {headers, 8}, *object_header_data = &pool;
struct { long active_garbage_object_count; unsigned long last_active_cluster_bits[1], active_cluster_bits[1]; } globals, *object_globals = &globals;
struct { struct { short count; } clusters; } level = {{1}};
struct n64_near_list { int none; };
int n64_objects_settling, state, firefight, time, updates[8], gone, collections;
unsigned long pvs[1], n64_object_type_time[16], n64_object_type_count[16], n64_objects_still[1], n64_objects_marked[1];
unsigned long n64_ticks(void) { return 0; }
#define global_structure_bsp_get() (&level)
#define players_get_combined_pvs() pvs
#define game_time_get() time
#define game_players_are_double_speed() 0
#define object_get(index) (&data)
#define unit_get(index) (&data)
#define object_activate(index)
#define object_deactivate(index)
#define object_delete_initial_recursive(index, siblings)
#define structure_decals_update(last, now, count)
#define objects_garbage_collection() collections++
#define n64_objects_timed() 0
#define n64_object_idle(header, index) 0
#define n64_object_holstered(header) ((header)->type == _object_type_weapon)
#define n64_object_stands(header, index) 0
#define n64_object_rests(header, index) 0
#define n64_collision_item_list_hold(list)
#define n64_object_list_kind(type, kind) (kind)
#define object_update(index) updates[(index) & 7]++
#define object_type_update(index) updates[(index) & 7]++
#define object_delete_recursive(index, siblings) (headers[(index) & 7].identifier = 0, gone++)
#define n64_game_engine_postgame_state() state
#define n64_firefight_active() firefight
STANDS
UPDATE
int main(void)
{
	for (firefight = 0; firefight < 2; firefight++)
		for (int k = 0; k < 4; k++)
		{
			state = k;
			int rests = state >= 2 && !firefight;

			memset(headers, 0, sizeof(headers)), memset(updates, 0, sizeof(updates)), gone = collections = 0;
			for (int i = 0; i < 6; i++)
				headers[i] = (struct object_header_datum){.identifier = 1, .type = i % 3, .flags = 1 << _object_header_active_bit, .datum = &data};
			headers[4].flags |= 1 << _object_header_being_created_bit;
			headers[5].flags |= 1 << _object_header_being_deleted_bit;
			n64_objects_marked[0] = 1 << 4 | 1 << 5;
			for (time = 0; time < 8; time++)
				objects_update();
			/* (once: the players' units, marked to be killed, die) */
			for (int i = 0; i < 4; i++)
				EXPECT(updates[i] == (rests ? 1 : 8));
			EXPECT(updates[4] == (rests ? 1 : 8) && gone == 1 && !headers[5].identifier && collections == 8);
			/* later a new object still has its first update, and one that goes is gone */
			headers[6] = headers[7] = headers[0];
			headers[6].flags |= 1 << _object_header_being_created_bit;
			headers[7].flags |= 1 << _object_header_being_deleted_bit;
			n64_objects_marked[0] = 1 << 6 | 1 << 7;
			objects_update();
			EXPECT(updates[6] == 1 && !(headers[6].flags & 1 << _object_header_being_created_bit));
			EXPECT(gone == 2 && !headers[7].identifier && updates[0] == (rests ? 1 : 9));
			/* the next match */
			state = 0;
			objects_update();
			EXPECT(updates[0] == (rests ? 2 : 10));
		}
	return 0;
}
"""


@unittest.skipUnless(program.COMPILER, "needs a C compiler")
class CarnageReport(unittest.TestCase):
    run_program = program.ProgramTest.run_program

    def test_the_layout_for_every_screen_and_number_of_players(self):
        self.run_program(SCREEN + TABLE + without_includes(REPORT) + LAYOUT)

    def test_the_standings_in_its_place_leave_room_for_the_prompt(self):
        code = program.between(GAME, "#define END_CODE", "/* ---------- the carnage report")
        code += program.between(GAME, "END_CODE void n64_hud_carnage_report(", "/* whether the module, or the ending table")
        self.run_program(SCREEN + TABLE + STAND_IN.replace("TABLE_CODE", code))

    def test_the_module_comes_before_the_recording_and_leaves_nothing(self):
        self.run_program(HEAP + program.between(GAME, "#define REPORT_ROOM", "void rasterizer_text_set_shadow_color") +
                         ENDS.replace("VIEW_FRAME", program.between(RENDER, "\t\tif (report_frame)\n", "\t\trender_objects_for_view(")))

    def test_what_it_shows_is_one_number_while_it_rests(self):
        self.run_program(SHOWN.replace("FUNCTIONS", program.functions(ENGINE, "n64_report_prompt", "n64_game_engine_report_shown")))

    def test_the_objects_rest_behind_it(self):
        code = REST.replace("STANDS", program.functions(MATCH, "n64_game_report_stands")).replace("UPDATE", program.functions(OBJECTS, "objects_update"))
        self.run_program(code)
        # faults: a rest at the ending table, in Firefight, none at all, one before the units are dead, one that also keeps
        # what is to go
        for right, wrong in (("postgame_state() >= 2", "postgame_state() >= 1"), (" && !n64_firefight_active()", ""), ("&& !resting", ""), ("resting = stood && stands", "resting = stands"),
                             ("object_globals->active_garbage_object_count = 0;", "if (resting) return;")):
            self.assertEqual(code.count(right), 1)
            with self.subTest(wrong), self.assertRaises(AssertionError):
                self.run_program(code.replace(right, wrong))

    def test_the_sound_fades_and_the_next_game_is_as_loud(self):
        names = re.search(r"enum sound_class\n\{.*?\n\};\n", (last_place.CLASSES / "sound_classes.h").read_text(), re.S).group(0)
        # Halo's names of the classes, in their order
        classes = re.search(r"sound_class_names\[[^]]*\]\s*=\s*\{(.*?)\};", (last_place.CLASSES / "sound_classes.c").read_text(), re.S).group(1)
        classes = re.findall(r'"([^"]*)"', classes)
        self.assertEqual(len(classes), 51)
        quiet = [str(int(name.startswith("ambient_"))) for name in classes]
        self.assertEqual(quiet.count("1"), 3)
        self.run_program(last_place.STAND_IN + names + without_includes(last_place.SOURCE.read_text()) + FADE.replace("AMBIENT", ", ".join(quiet)))


class HeaderPictures(unittest.TestCase):
    def test_the_pictures_go_with_the_module(self):
        """the online cartridge's files are the multiplayer one's, but for the modules its program has, and what is theirs"""
        with tempfile.TemporaryDirectory() as temp:
            built, tree = Path(temp, "built"), Path(temp, "tree")
            (tree / "ui").mkdir(parents=True)
            built.mkdir()
            for name in ("bots.dso", "report.dso"):
                (built / name).write_bytes(b"module")
            for name in ("carnage320", "carnage640", "map1"):
                (tree / f"ui/{name}.sprite").write_bytes(b"picture")
            add = lambda names: rombuilder.RomBuilder.add_modules(None, tree, names)
            with mock.patch.object(rombuilder, "module_files", lambda names: ([built / n for n in names], None)):
                self.assertTrue(add(("bots.dso", "report.dso")))
                self.assertFalse(add(("bots.dso", "report.dso")))
                self.assertTrue((tree / "ui/carnage320.sprite").is_file())
                self.assertTrue(add(("bots.dso",)))
                self.assertFalse(add(("bots.dso",)))
            self.assertEqual(sorted(p.name for p in tree.rglob("*") if p.is_file()), ["bots.dso", "map1.sprite"])

    def test_a_picture_for_each_display(self):
        written = {}

        def sprite(command, **_):
            png = Path(command[-1])
            with Image.open(png) as picture:
                rgb = picture.convert("RGB")
                written[png.stem] = picture.size, rgb.getpixel((0, 0)), rgb.getpixel((picture.width - 1, picture.height - 1))
            Path(command[command.index("-o") + 1], png.stem + ".sprite").touch()

        screen = Image.new("RGBA", (640, 480), (255, 255, 255, 0))
        screen.paste((0, 128, 255, 255), (36, 16, 60, 70))
        tag = mock.Mock(group_name="bitm")
        tag.name = ui.CARNAGE_BITMAP
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(ui, "bitmap_images", return_value=[mock.Mock(width=640, height=480)]), \
                mock.patch.object(ui, "decode", return_value=screen), mock.patch.object(ui.toolpaths, "run", side_effect=sprite):
            names = ui.export_carnage(mock.Mock(tags=[tag]), None, Path(folder, "ui"))
            self.assertEqual(sorted(p.name for p in Path(folder, "ui").iterdir()), sorted(f"{n}.sprite" for n in names))
            self.assertEqual(ui.export_carnage(mock.Mock(tags=[]), None, Path(folder, "none")), [])
            self.assertFalse(Path(folder, "none").exists())
        # (the program's three: 480 lines, 640x240, 320x240, from the bitmap's box alone)
        self.assertEqual({name: size for name, (size, *_) in written.items()},
                         {"carnage480": (552, 54), "carnage640": (552, 27), "carnage320": (276, 27)})
        # (over black, as the report draws it)
        self.assertTrue(all(corner[2] > 200 and corner[0] < 40 and max(last) < 20 for _, corner, last in written.values()), written)
        source = (ROOT / "port/n64/src/n64_hud.c").read_text(encoding="utf-8")
        for name in written:
            self.assertIn(f'"rom:/ui/{name}.sprite"', source)


if __name__ == "__main__":
    unittest.main()
