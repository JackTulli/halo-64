"""LIVE SCORE: its letters (tools/n64/score_face.py) from a made-up font, as its module reads them, and what the module
draws of a score (port/n64/src/n64_live_score.c, built for this computer): the bars' lengths, the columns of the
numbers and words, the words' absence beside Halo's motion tracker, and a recording made again only when something
changed. And its other half and the program's stub (port/n64/game): whose scores it shows, when it is in memory, and its
bit in the settings kept (n64_menu_store.c)."""
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from tools.n64 import rombuilder, score_face

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "port/n64/src"
COMPILER = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
CELLS = (*score_face.CELLS, *score_face.WORDS)
# a file's number -> the display: width, height, WIDESCREEN's squeeze
DISPLAYS = ((320, 240, 1.0), (320, 240, 0.75), (640, 240, 1.0), (640, 240, 0.75), (640, 480, 1.0), (640, 480, 0.75))

def made_up_font():
    """an atlas (PIL "L") and its glyphs {code: (x, y, w, h, ox, oy, adv)}: each
    printable character a filled box, capitals 13 lines tall, 'g' with 4 lines
    under the baseline"""
    atlas = Image.new("L", (2048, 32), 0)
    glyphs, x = {}, 0
    for code in range(32, 127):
        if code == 32:
            glyphs[code] = (0, 0, 0, 0, 0, 0, 6)
            continue
        w = 3 + code % 6
        h, oy = (17, 13) if chr(code) == "g" else (13, 13) if not chr(code).islower() else (9, 9)
        for j in range(h):
            for i in range(w):
                atlas.putpixel((x + i, j), 255)
        glyphs[code] = (x, 0, w, h, 0, oy, w + 2)
        x += w + 1
    return atlas, glyphs


# what the module takes from libdragon and the program: a rectangle is a line of the output
LIBDRAGON = """
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef enum { FMT_IA4 } tex_format_t;
typedef struct { int width, height, stride; } surface_t;
#define surface_make(buffer, format, w, h, s) ((surface_t){w, h, s})
typedef uint32_t color_t;
#define color_from_packed32(c) ((uint32_t)(c))
typedef struct { int number; } rspq_block_t;
enum { TILE0 };
#define RDPQ_COMBINER_FLAT 0
#define RDPQ_COMBINER1(...) 0
#define RDPQ_BLENDER_MULTIPLY 0
#define rdpq_mode_push()
#define rdpq_mode_pop()
#define rdpq_mode_begin()
#define rdpq_mode_end()
#define rdpq_sync_pipe()
#define rdpq_set_mode_standard()
#define rdpq_mode_combiner(c)
#define rdpq_mode_blender(b)
#define rdpq_mode_alphacompare(a)
#define rdpq_set_scissor(a, b, c, d)
#define rdpq_set_env_color(c)
#define rdpq_tex_upload(tile, surface, parms)
#define rspq_wait()
#define data_cache_hit_writeback(p, n)
#define memalign(a, n) malloc(n)
#define rdpq_call_deferred(function, argument) (function)(argument)
static uint32_t prim;
static int recordings;
static unsigned long taken;
#define rdpq_set_prim_color(c) (prim = (c))
#define rdpq_fill_rectangle(x0, y0, x1, y1) printf("bar %06X %d %d %d %d\\n", prim >> 8, x0, y0, x1, y1)
#define rdpq_texture_rectangle(t, x0, y0, x1, y1, s, u) printf("cell %d %d %d %d %d\\n", s, x0, y0, x1, y1)
/* (each recording takes 64 bytes more than the last) */
static void rspq_block_begin(void) { taken += 64 * (recordings + 1); }
static rspq_block_t *rspq_block_end(void) { recordings++; return malloc(sizeof(rspq_block_t)); }
static void rspq_block_run(rspq_block_t *block) {}
static void rspq_block_free(rspq_block_t *block) { free(block); }
static FILE *test_open(const char *path, const char *mode);
#define fopen test_open
"""
PROGRAM = """
#include "n64_live_score.c"
#undef fopen
static int width, height, rect[4], inset;
static float squeeze;
static FILE *test_open(const char *path, const char *mode)
{
	char name[1024];

	snprintf(name, sizeof(name), "%s/%s", FOLDER, strrchr(path, '/') + 1);
	return fopen(name, mode);
}
void n64_render_hud_size(int *w, int *h) { *w = width; *h = height; }
float n64_render_hud_squeeze(void) { return squeeze; }
void n64_hud_view_rect(int r[4]) { memcpy(r, rect, sizeof(rect)); }
int n64_hud_inset(void) { return inset; }
int n64_heap_has(unsigned long bytes) { return 1; }
unsigned long n64_uncached_taken(void) { return taken; }
unsigned long n64_heap_free(void) { return 1 << 20; }
void n64_render_park_rdp_output(void) {}
int main(int count, char **args)
{
	for (int i = 1; i + 11 < count; i += 12)
	{
		int v[12];
		struct n64_live_score score;

		for (int k = 0; k < 12; k++)
			v[k] = atoi(args[i + k]);
		width = v[0], height = v[1], squeeze = v[2] / 100.f, inset = v[3];
		score = (struct n64_live_score){v[4], v[5], v[6], v[7], v[8], v[9], v[10], v[11]};
		/* (3 and 4 players: the view at the lower right) */
		rect[0] = score.players > 2 ? width / 2 : 0, rect[1] = score.players > 1 ? height / 2 : 0;
		rect[2] = width, rect[3] = height;
		printf("prepare %d\\n", n64_live_score_prepare_face(0));
		n64_live_score_record(0, &score);
		n64_live_score_show(0);
		printf("recordings %d\\nheld %lu\\n", recordings, n64_live_score_recordings());
	}
	n64_live_score_release_face();
	return 0;
}
"""


def score(mine, other, limit, time=0, no_limit=0, players=1, zoomed=0):
    """struct n64_live_score's values"""
    return mine, other, limit, time, no_limit, int(other > mine), players, zoomed


def read_face(data):
    """a file's head and its cells: {text: rows of texels}"""
    magic, version, rows, rise, gap, space, words, numbers = struct.unpack_from(">4sBBBBB3xII", data)
    widths, stride = data[20:20 + len(CELLS)], (len(data) - score_face.HEAD) // rows
    assert (magic, version) == (b"H64S", score_face.VERSION) and (len(data) - score_face.HEAD) % rows == 0
    lines = [[t for b in data[score_face.HEAD + y * stride:][:stride] for t in (b >> 4, b & 15)] for y in range(rows)]
    cells, x = {}, 0
    for text, w in zip(CELLS, widths):
        cells[text] = [line[x:x + w + 2] for line in lines]
        x += w + 2
    return dict(rows=rows, rise=rise, gap=gap, space=space, words=words, numbers=numbers, stride=stride, cells=cells,
                rest=[line[x:] for line in lines])


class Letters(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.sizes = score_face.make_score_faces(*made_up_font(), self.out)
        self.faces = [read_face((self.out / f"{n}.bin").read_bytes()) for n in range(6)]

    def test_files(self):
        self.assertEqual(self.sizes, {p.name: p.stat().st_size for p in self.out.iterdir()})
        self.assertEqual(sorted(self.sizes), [f"{n}.bin" for n in range(6)])
        for face in self.faces:
            # (a texture's row is whole 8 bytes, and all of it fits in TMEM)
            self.assertEqual(face["stride"] % 8, 0)
            self.assertLessEqual(face["stride"] * face["rows"], 4096)
            self.assertFalse(any(map(any, face["rest"])))

    def test_cells(self):
        """a cell's ink (opaque, brighter than the edge) keeps a pixel clear at either side and is under the rise"""
        for n, face in enumerate(self.faces):
            for text, rows in face["cells"].items():
                ink = {(x, y) for y, row in enumerate(rows) for x, v in enumerate(row) if v & 1 and v > 1}
                self.assertTrue(ink, (n, text))
                self.assertEqual((min(x for x, _ in ink), max(x for x, _ in ink)), (1, len(rows[0]) - 2), (n, text))
                if text.isdigit():
                    self.assertEqual(max(y for _, y in ink), face["rise"] - 1, (n, text))

    def test_words_are_their_letters(self):
        """a word's cell: its digit's own ink at its start, and a gap"""
        for n, face in enumerate(self.faces[:4]):
            for word in ("1st", "2nd"):
                digit, whole = face["cells"][word[0]], face["cells"][word]
                self.assertEqual([[v if v > 1 else 0 for v in row] for row in digit],
                                 [[v if v > 1 else 0 for v in row[:len(digit[0])]] for row in whole], (n, word))


@unittest.skipUnless(COMPILER, "no C compiler")
class Drawing(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        work = Path(temp.name)
        score_face.make_score_faces(*made_up_font(), work)
        self.faces = [read_face((work / f"{n}.bin").read_bytes()) for n in range(6)]
        # (the N64's byte order in the file's two numbers)
        for n in range(6):
            data = (work / f"{n}.bin").read_bytes()
            (work / f"{n}.bin").write_bytes(data[:12] + data[15:11:-1] + data[19:15:-1] + data[20:])
        (work / "libdragon.h").write_text(LIBDRAGON)
        for name in ("malloc.h", "n64_debug_flags.h"):
            (work / name).write_text("")
        (work / "a.c").write_text(PROGRAM)
        subprocess.run([COMPILER, "-w", f'-DFOLDER="{work}"', "-I", work, "-I", SOURCE, work / "a.c", "-lm", "-o",
                        work / "a"], check=True)
        self.program = work / "a"

    def draw(self, *states):
        """of each (display, inset, score): its bars, its texts [(text, x of its ink, its end, top)] and the recordings
        so far"""
        args = [v for n, inset, s in states for v in (*DISPLAYS[n][:2], round(DISPLAYS[n][2] * 100), inset, *s)]
        out = subprocess.run([self.program, *map(str, args)], check=True, capture_output=True, text=True).stdout
        drawn = []
        for (n, _, _), part in zip(states, out.split("prepare 1\n")[1:], strict=True):
            starts, x = {}, 0
            for text, rows in self.faces[n]["cells"].items():
                starts[x] = text
                x += len(rows[0])
            bars = [(m[0], *map(int, m[1].split())) for m in re.findall(r"^bar (\w+) (.*)$", part, re.M)]
            texts = []
            for line in re.findall(r"^cell (.*)$", part, re.M):
                s, x0, y0, x1, y1 = map(int, line.split())
                text, last = starts[s], texts[-1] if texts else None
                self.assertEqual((x1 - x0, y1 - y0), (len(self.faces[n]["cells"][text][0]), self.faces[n]["rows"]))
                # (the next character of the same number)
                if last and len(text) == 1 and last[3] == y0 and x0 + 1 == last[2] + self.faces[n]["gap"]:
                    texts[-1] = (last[0] + text, last[1], x1 - 1, y0)
                else:
                    texts.append((text, x0 + 1, x1 - 1, y0))
            # (held: this recording's bytes, and those of the one that it took the place of, until the next look)
            # (none after a display's change, which frees them all)
            count = int(re.search(r"^recordings (\d+)$", part, re.M)[1])
            before = drawn[-1][2] if drawn and states[len(drawn) - 1][0] == n else count
            self.assertIn(f"held {64 * (count + (before if count > before else 0))}\n", part)
            drawn.append((bars, texts, int(re.search(r"^recordings (\d+)$", part, re.M)[1])))
        return drawn

    def test_what_it_says(self):
        cases = [(score(7, 12, 25), ["You", "1st", "7", "12"]), (score(12, 7, 25), ["You", "2nd", "12", "7"]),
                 (score(-3, 0, 25), ["You", "1st", "-3", "0"]), (score(3, 3, 9999, no_limit=1), ["You", "2nd", "3", "3"]),
                 (score(999, 1000, 1200, time=1), ["You", "1st", "999", "16:40"]),
                 (score(1000, 1000, 1200), ["You", "2nd", "1000", "1000"])]
        for n in range(6):
            for (_, want), (_, texts, _) in zip(cases, self.draw(*((n, 0, s) for s, _ in cases))):
                self.assertEqual([t[0] for t in texts], want, n)
                # (a word's column ends before the longest number's starts)
                self.assertLess(max(t[2] for t in texts[:2]), min(t[1] for t in texts[2:]))

    def test_bars(self):
        """a bar fills from the left to the score to win: empty below a 255th of it, whole at it and above alone"""
        for n, limit in ((n, limit) for n in range(6) for limit in (7, 25, 600)):
            values = [(-2, 0), (1, 2), (limit // 2, limit // 2 + 1), (limit - 1, limit), (limit, limit + 15)]
            lit = []
            for (bars, _, _), (mine, other) in zip(self.draw(*((n, 0, score(a, b, limit)) for a, b in values)), values):
                slots = [b for b in bars if b[3] - b[1] == max(c[3] - c[1] for c in bars)][:1] + \
                        [b for b in bars if b[2] > bars[0][2]][:1]
                self.assertEqual({b[3] - b[1] for b in slots}, {slots[0][3] - slots[0][1]})
                whole = slots[0][3] - slots[0][1]
                for value, slot in zip((mine, other), slots):
                    over = [b for b in bars if b[2] == slot[2]][1:]
                    self.assertLessEqual(len(over), 1)
                    self.assertTrue(all(b[1] == slot[1] for b in over))
                    lit.append((value, (over[0][3] - over[0][1]) / whole if over else 0))
            lit.sort()
            for value, part in lit:
                self.assertAlmostEqual(part, min(max(value, 0) / limit, 1), delta=0.1, msg=(n, value))
                self.assertEqual(part == 0, value < limit / 255, (n, value, limit))
                self.assertEqual(part == 1, value >= limit, (n, value, limit))
            self.assertEqual([part for _, part in lit], sorted(part for _, part in lit))

    def test_words_beside_the_tracker(self):
        """four players: no word where it would come near Halo's motion tracker, nor in a zoomed view"""
        many = dict(players=4)
        long, without = (1555555554, 1555555555, 1000000), 0
        for n, (w, _, squeeze) in enumerate(DISPLAYS):
            near, zoomed, far, two = self.draw((n, 20, score(*long, **many)),
                                               (n, 0, score(1, 2, 25, zoomed=1, **many)), (n, 20, score(1, 2, 25, **many)),
                                               (n, 20, score(*long, players=2)))
            self.assertEqual([t[0] for t in zoomed[1]], ["1", "2"], n)
            self.assertEqual([t[0] for t in far[1]], ["You", "1st", "1", "2"], n)
            # (clear of the tracker of the view at the lower right: 2 pixels and the inset from its left, 31 wide)
            clear = (160 + 2 + 20 + 31 * squeeze) * w / 320 + 5
            self.assertGreater(min(t[1] for t in far[1]), clear, n)
            self.assertEqual([t[0] for t in two[1]], ["You", "1st", *map(str, long[:2])], n)
            self.assertEqual([t[0] for t in near[1]][-2:], [*map(str, long[:2])], n)
            self.assertTrue(len(near[1]) == 2 or min(t[1] for t in near[1][:2]) > clear, n)
            without += len(near[1]) == 2
        self.assertGreater(without, 0)

    def test_inset(self):
        """HUD INSET moves all of it from the screen's edges"""
        for n, (w, h, _) in enumerate(DISPLAYS):
            (_, a, _), (_, b, _) = self.draw((n, 0, score(1, 2, 25)), (n, 20, score(1, 2, 25)))
            for one, other in zip(a, b):
                self.assertAlmostEqual(one[1] - other[1], 20 * w / 320, delta=2)
                self.assertAlmostEqual(one[3] - other[3], 20 * h / 240, delta=2)

    def test_recorded_once(self):
        """a recording for each change, of the score, the inset or the display, and none without one"""
        first, second = score(1, 2, 25), score(2, 2, 25)
        states = [(0, 0, first), (0, 0, first), (0, 0, second), (0, 4, second), (0, 4, second), (2, 4, second)]
        self.assertEqual([d[2] for d in self.draw(*states)], [1, 1, 2, 3, 3, 4])


# what the module's game half and the stub take from the game: the scores are the test's own
GAME = """
#pragma once
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
/* (the C library of some computers has a wait of its own) */
#define wait score_wait
typedef int boolean;
typedef float real;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define PIN(value, low, high) ((value) < (low) ? (low) : (value) > (high) ? (high) : (value))
#define TICKS_PER_SECOND 30
#define MAXIMUM_LOCAL_PLAYERS 4
enum { game_engine_ctf = 1, game_engine_slayer, game_engine_oddball, game_engine_king, game_engine_race };
enum { _get_score_individual, _get_score_team };
struct game_variant
{
	long game_engine_index;
	struct { long score_to_win; } universal_variant;
	struct { struct { long oddball_ball_type; } oddball; } game_engine_variant;
};
struct player_datum
{
	long team_index, score;
	struct { struct { struct { long laps; } race_statistics; } multiplayer_statistics; } statistics;
};
struct data_iterator { long datum_index; };
extern struct { short local_player_index; } render;
extern struct { long (*get_player_score)(long player_index, short whose); } *game_engine;
extern struct player_datum players[8];
extern int player_count, has_teams;
#define player_data 0
#define player_get(index) (&players[index])
#define data_iterator_new(iterator, data) ((iterator)->datum_index = NONE)
#define data_iterator_next(iterator) (++(iterator)->datum_index < player_count ? &players[(iterator)->datum_index] : NULL)
#define game_engine_has_teams() has_teams
#define local_player_get_player_index(index) ((long)(index))
#define local_player_count() 1
#define player_control_get_zoom_level(index) NONE
"""
GAME_PROGRAM = """
#include "n64_live_score_game.c"
#include "n64_live_score_stub.c"
typeof(render) render;
typeof(game_engine) game_engine;
struct game_variant global_variant;
struct player_datum players[8];
int player_count = 1, has_teams;
static int letters = 1;
static long score_of(long index, short whose)
{
	long sum = 0;

	for (int i = 0; i < player_count; i++)
		if (i == index || (whose == _get_score_team && players[i].team_index == players[index].team_index))
			sum += players[i].score;
	return sum;
}
int n64_firefight_active(void) { return 0; }
/* (a heap by its free bytes: the module takes 6000, its letters 3000) */
static unsigned long heap = 1 << 20;
static int face;
unsigned short n64_hud_spare_hold;
unsigned long n64_heap_free(void) { return heap; }
int n64_heap_has(unsigned long bytes) { return bytes <= heap; }
void *n64_module_load_spare(const char *path, const char *name, unsigned long margin, void **address)
{
	if (heap < 6000 + margin)
		return printf("refused "), NULL;
	printf("load ");
	heap -= 6000;
	*address = (void *)&n64_live_score_entries;
	return &heap;
}
void n64_module_free(void *module) { heap += 6000; printf("free "); }
int n64_live_score_prepare_face(unsigned long margin)
{
	if (!face && letters && heap >= 3000 + margin)
		face = 1, heap -= 3000;
	return face;
}
/* (and a view's recording 2000) */
static int recorded;
unsigned long n64_live_score_recordings(void) { return 2000 * recorded; }
void n64_live_score_release_face(void)
{
	heap += 3000 * face + 2000 * recorded, face = recorded = 0;
	printf("release ");
}
int n64_live_score_recorded(int view) { return 0; }
void n64_live_score_record(int view, const struct n64_live_score *s)
{
	printf("%ld %ld %ld %d %d %d ", s->mine, s->other, s->limit, s->time, s->open, s->leads);
	if (!recorded)
		recorded = 1, heap -= 2000;
}
void n64_live_score_show(int view) { printf("show "); }
int main(int count, char **args)
{
	static typeof(*game_engine) engine = {score_of};

	game_engine = &engine;
	global_variant.game_engine_index = atoi(args[1]);
	has_teams = atoi(args[2]);
	global_variant.universal_variant.score_to_win = strcmp(args[3], "none") ? atoi(args[3]) : N64_SCORE_TO_WIN_NONE;
	global_variant.game_engine_variant.oddball.oddball_ball_type = atoi(args[4]);
	/* the steps: a frame of the view, LIVE SCORE off and on, the heap short by a byte or not, no letters or some, the
	bytes it counts as spare, asked back, the hold after that and its end, the map's end */
	for (const char *step = args[5]; *step; step++)
	{
		switch (*step)
		{
		case 'f': n64_live_score_prepare(); n64_live_score_draw(0); break;
		case '0': case '1': n64_live_score_on = *step - '0'; break;
		case 'm': case 'M': heap = *step == 'M' ? 1 << 20 : 12 * 1024 + N64_HUD_SPARE_MARGIN - 1; break;
		case 'l': case 'L': letters = *step == 'L'; break;
		case 'b': printf("spare%lu ", n64_live_score_bytes()); break;
		case 'g': printf(n64_live_score_give_back() ? "given " : "none "); break;
		case 'h': case 'H': n64_hud_spare_hold = *step == 'h'; break;
		case 'e': n64_live_score_release(); break;
		case 'r': n64_live_score_return(); break;
		/* (another spare part's room: what is there beside it, a byte more, all that the score holds, a byte more than that) */
		case 'x': case 'y': case 'w': case 'z':
			printf(n64_live_score_give_way(heap - N64_HUD_SPARE_MARGIN + (*step == 'x' ? 0 : *step == 'y' ? 1 : 11000 + (*step == 'z'))) ?
				"way " : "stays ");
			break;
		}
	}
	return 0;
}
"""
# the score's stub and that of the displays on the weapons (n64_weapon_details_stub.c), in one heap: what is free below its
# end, in one piece or in small ones, some of it perhaps just below the score (under), and the end, where a display must lie;
# the score's load takes a block of 9600 bytes more for its link, as the program's symbols do (n64_module.c);
# what the HUD has besides the score is a face of 7000 bytes below the end, or none
TURNS = """
#include "cseries.h"
#define module score_module
#define entry score_entry
#include "n64_live_score_stub.c"
#undef module
#undef entry
static unsigned long now;
static unsigned long get_ticks_ms(void) { return now; }
static int rspq_block_is_recording(void) { return 0; }
#include "../src/n64_weapon_details_stub.c"
typeof(render) render;
typeof(game_engine) game_engine;
unsigned short n64_hud_spare_hold;
int n64_firefight_active(void) { return 0; }
static long hole, piece, under, top, face, end_taken;
static int score_at_top, came, went, displays;

unsigned long n64_heap_free(void) { return hole + top; }
unsigned long n64_heap_end_room(void) { return top; }
int n64_heap_has(unsigned long bytes) { return bytes <= piece || bytes <= top; }
/* (malloc: the hole first, where it is long enough, then the end) */
int n64_heap_has_pieces(unsigned long first, int count, unsigned long each)
{
	return first <= piece ? each <= piece - first || each <= top : first <= top && (each <= piece || each <= top - first);
}
static int score_prepare(unsigned long margin) { return 1; }
static void score_draw(int view) {}
static void score_release(void) {}
static unsigned long score_recordings(void) { return 0; }
static const struct n64_live_score_entries score_part = {score_prepare, score_draw, score_release, score_recordings};
void *n64_module_load_spare(const char *path, const char *name, unsigned long margin, void **address)
{
	score_at_top = piece < 10000;
	if (hole + top < 10000 + margin || (score_at_top && top < 10000))
		return NULL;
	*(score_at_top ? &top : &hole) -= 10000, piece -= score_at_top ? 0 : 10000;
	/* (its link's block, given back at once) */
	if (!n64_heap_has(9600))
	{
		*(score_at_top ? &top : &hole) += 10000, piece += score_at_top ? 0 : 10000;
		return NULL;
	}
	came++;
	*address = (void *)&score_part;
	return &hole;
}
void n64_module_free(void *module)
{
	went++;
	if (score_at_top)
		top += 10000 + under, hole -= under, under = 0;
	else
		hole += 10000, piece += 10000;
}
/* (a display's data, one read a frame, kept until the module goes) */
static void *data[8];
static int display(const struct n64_particle_view *view, int *reads)
{
	void **place = &data[n64_weapon_display.model];

	if (!*place && (!*reads || (--*reads, !(*place = n64_weapon_details_take(5392)))))
		return -1;
	return 1;
}
static int glow(const struct n64_particle_view *view, const struct n64_weapon_glow *glows, int count) { return 1; }
static void display_end(int wait) {}
static const struct n64_weapon_details_entries display_part = {display, glow, display_end};
void *n64_module_load_end(const char *path, const char *name, unsigned long margin, void **address)
{
	if (hole + top < 16448 + margin || top < 16448)
		return NULL;
	top -= end_taken = 16448, displays++;
	*address = (void *)&display_part;
	return &top;
}
void *n64_heap_end_take(unsigned long bytes) { return top < bytes ? NULL : (top -= bytes, end_taken += bytes, &top); }
void n64_heap_end_give(void) { top += end_taken, end_taken = 0, memset(data, 0, sizeof(data)); }
unsigned long n64_heap_end_taken(void) { return end_taken; }
unsigned long n64_hud_spare_bytes(void) { return n64_live_score_bytes() + face; }
int n64_hud_give_back_score(void) { return n64_live_score_give_way(0); }
int n64_hud_give_back_spare(void) { hole += face, face = 0; return n64_live_score_give_back(); }
/* the weapon in the hands; no display on it, though the score's room would do for it, and could be had again (elsewhere: the
face went and was no use, once a map) */
static int held = 7;
static int misses(void)
{
	long end = top + score_at_top * (10000 + under);

	return score_module && !data[held] && score_could_return() && (n64_weapon_details_in() ? end >= 5392 :
		!elsewhere && end >= DETAILS_ROOM && hole + top + 10000 >= DETAILS_ROOM + DETAILS_HEAP_FREE);
}
/* a map's heap, and the weapon held for so many frames */
static void begin(long low, long high, int parts)
{
	n64_weapon_details_release(), n64_live_score_release();
	hole = low, piece = parts & 2 ? low % 5000 : low, under = 0, top = high, face = parts % 2 * 7000, came = went = displays = 0, held = 7;
}
static void play(int frames)
{
	static unsigned long frame = 1000;

	for (; frames--; frame++, now += 33)
	{
		struct n64_particle_view world = {0}, own = {.first_person = 1};

		n64_weapon_details_draw(&world, frame);
		if (held >= 0 && n64_weapon_has_display(held, "weapons\\\\plasma rifle\\\\fp\\\\fp"))
			n64_weapon_display.model = held;
		n64_weapon_details_draw(&own, frame);
		n64_live_score_prepare();
		n64_live_score_draw(0);
	}
}
/* another heap in the same map, the score in or out as before */
static void change(int how)
{
	/* the small block between the score and the end is gone */
	if (how == 2 && score_module)
		score_at_top = 1, top += 500;
	/* what lay below it is gone */
	else if (how == 3 && score_module && score_at_top)
		under = 12000, hole += 12000;
	/* the score, given back once, comes back at the longer end, or where it was, with no more free in all */
	else
	{
		n64_live_score_give_back();
		top += 10000;
		if (how != 1 || hole < 20000)
			piece = 5000;
		else
			hole -= 10000, piece = hole;
	}
}
int main(void)
{
	static typeof(*game_engine) engine;
	int most_went = 0, most_later = 0, ends[4] = {0}, missed = 0, lost = 0, with_face = 0, in;

	game_engine = &engine;
	for (int parts = 0; parts < 4; parts++)
	{
		for (long low = 0; low < 140 * 1024; low += 3000)
		{
			for (long high = 0; high < 140 * 1024; high += 3000)
			{
				begin(low, high, parts), play(1001);
				most_went = went > most_went ? went : most_went;
				missed += misses();
				/* (it was in, and went for nothing) */
				lost += came && !score_module && !data[held] && !elsewhere;
				/* (at once where the end is long enough, else a minute later) */
				change(high / 3000 % 4), play(400);
				missed += top >= DETAILS_ROOM && misses(), play(1800);
				most_later = went > most_later ? went : most_later;
				missed += misses();
				/* (another weapon with a display, and nothing given back for it yet) */
				held = 6, play(2200), missed += misses();
				ends[(score_module != NULL) + 2 * n64_weapon_details_in()]++;
				/* (what is free breaks into small pieces, and a third such weapon: the score, in until then, does not go
				for nothing, as it would find no block for its link) */
				in = score_module != NULL, piece = piece < 5000 ? piece : 5000;
				held = 5, play(2200), lost += in && !score_module && !data[held];
			}
		}
	}
	printf("went %d later %d missed %d lost %d both %d display %d score %d none %d ", most_went, most_later, missed, lost, ends[3], ends[2], ends[1], ends[0]);
	/* (the free heap in small pieces before the first weapon with a display, the face in: the score does not go with it) */
	for (long low = 0; low < 140 * 1024; low += 3000)
	{
		for (long high = 0; high < 140 * 1024; high += 3000)
		{
			begin(low, high, 1), held = -1, play(200);
			in = score_module != NULL, piece = piece < 5000 ? piece : 5000;
			held = 5, play(2200), with_face += in && !score_module && !data[held];
		}
	}
	printf("with the face %d ", with_face);
	/* a map in which its room is no use for half an hour, and the next map */
	begin(200000, 15000, 0), play(54545), printf("vain %d ", went);
	begin(200000, 15000, 0), play(1000), printf("next %d\\n", went);
	return 0;
}
"""
CTF, SLAYER, ODDBALL, KING, RACE = range(1, 6)


@unittest.skipUnless(COMPILER, "no C compiler")
class Game(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        (self.work / "cseries.h").write_text(GAME)
        for name in ("n64_debug_flags.h", "game/game.h", "game/game_engine.h", "game/player_control.h", "game/players.h",
                     "memory/data.h", "render/render.h"):
            (self.work / name).parent.mkdir(exist_ok=True)
            (self.work / name).write_text("")

    def play(self, players=((0, 0),), engine=SLAYER, teams=0, limit=25, ball=0, steps="f", flags=()):
        """what the program says of the steps, the first player's view; players: (team, score[, laps])"""
        fill = "".join(f"players[{i}] = (struct player_datum){{{p[0]}, {p[1]}, {{{{{{{(*p, 0)[2]}}}}}}}}};"
                       for i, p in enumerate(players))
        start = "	game_engine = &engine;\n"
        self.assertIn(start, GAME_PROGRAM)
        (self.work / "a.c").write_text(GAME_PROGRAM.replace(start, f"{start}	{fill} player_count = {len(players)};\n"))
        subprocess.run([COMPILER, "-w", *flags, "-I", self.work, "-I", ROOT / "port/n64/game", self.work / "a.c", "-o",
                        self.work / "a"], check=True)
        return subprocess.run([self.work / "a", *map(str, (engine, teams, limit, ball, steps))], check=True,
                              capture_output=True, text=True).stdout.split()

    def scores(self, *players, **game):
        """(mine, the other's, the score to win, time, no score to win, "1st" beside the other's)"""
        said = self.play(players, **game)
        self.assertEqual((said[0], said[-1]), ("load", "show"))
        return tuple(map(int, said[1:-1]))

    def test_the_best_other(self):
        """ "1st" beside a higher score alone: a tie is "2nd" """
        self.assertEqual(self.scores((0, 7), (0, 3), (0, 12), (0, 5)), (7, 12, 25, 0, 0, 1))
        self.assertEqual(self.scores((0, 12), (0, 7), (0, 3)), (12, 7, 25, 0, 0, 0))
        self.assertEqual(self.scores((0, 7), (0, 7)), (7, 7, 25, 0, 0, 0))
        self.assertEqual(self.scores((0, -3), (0, -2), (0, -5)), (-3, -2, 25, 0, 0, 1))
        # (nobody else)
        self.assertEqual(self.scores((0, -3)), (-3, 0, 25, 0, 0, 0))

    def test_teams(self):
        """a team's score, and the other team's: never a teammate's"""
        self.assertEqual(self.scores((0, 1), (0, 4), (1, 2), teams=1), (5, 2, 25, 0, 0, 0))
        self.assertEqual(self.scores((1, 1), (0, 4), (1, 2), teams=1, engine=CTF, limit=3), (3, 4, 3, 0, 0, 1))
        # (all on one team)
        self.assertEqual(self.scores((0, 1), (0, 4), teams=1), (5, 0, 25, 0, 0, 0))

    def test_units(self):
        """whole seconds of the games that count time, laps of a Race without teams, a game without a score to win"""
        self.assertEqual(self.scores((0, 100), (0, 59), engine=KING, limit=2), (3, 1, 120, 1, 0, 0))
        self.assertEqual(self.scores((0, 100), (0, 59), engine=ODDBALL, limit=2), (3, 1, 120, 1, 0, 0))
        self.assertEqual(self.scores((0, 100), (0, 59), engine=ODDBALL, ball=2), (100, 59, 25, 0, 0, 0))
        self.assertEqual(self.scores((0, 2001, 2), (0, 3000, 3), engine=RACE, limit=5), (2, 3, 5, 0, 0, 1))
        self.assertEqual(self.scores((0, 1, 9), (0, 2, 9), engine=RACE, teams=1, limit=5)[:2], (3, 0))
        self.assertEqual(self.scores((0, 3), (0, 2), limit="none")[4], 1)

    def test_off(self):
        """off: never in memory, and given back in a game that had it on"""
        self.assertEqual(self.play(steps="0fff"), [])
        said = self.play(steps="f0ff1fe")
        self.assertEqual([w for w in said if w.isalpha()], ["load", "show", "release", "free", "load", "show", "release",
                                                             "free"])

    def test_no_room(self):
        """only into room that leaves the HUD's margin free, or it is not in memory at all; tried again 120 views later"""
        words = lambda steps: [w for w in self.play(steps=steps) if w.isalpha()]
        self.assertEqual(self.play(steps="l" + "f" * 120), ["load", "release", "free"])
        self.assertEqual(words("l" + "f" * 121 + "L" + "f" * 120), ["load", "release", "free"] * 2 + ["load", "show"])
        self.assertEqual(words("m" + "f" * 120 + "Mf"), ["load", "show"])
        self.assertEqual(words("m" + "f" * 119 + "Mf"), [])

    def test_it_gives_way(self):
        """the heap's bytes that it counts as spare are what giving it back frees; not in again while the hold goes on"""
        said = self.play(steps="bfbghbffbHffge")
        self.assertEqual([w for w in said if not w.lstrip("-").isdigit()],
                         ["spare0", "load", "show", "spare11000", "release", "free", "given", "spare0", "spare0", "load", "show",
                          "show", "release", "free", "given"])
        self.assertEqual(self.play(steps="g"), ["none"])
        # (for another of the HUD's spare parts, where that makes the room; in again 120 views later)
        said = self.play(steps="xyfxzy" + "f" * 120)
        self.assertEqual([w for w in said if not w.lstrip("-").isdigit()],
                         ["stays", "stays", "load", "show", "stays", "stays", "release", "free", "way", "load", "show"])
        self.assertEqual([w for w in self.play(steps="fzw") if w.isalpha()], ["load", "show", "stays", "release", "free", "way"])
        # (that was no use: in again with the next view, once, into less room than a first load needs; not in a next map)
        went = ["load", "show", "release", "free", "way"]
        for steps, then in (("f", []), ("rf", ["load", "show"]), ("rfgm" + "f" * 125, ["load", "show", "release", "free", "given"]),
                            ("remf", [])):
            with self.subTest(steps=steps[:6]):
                self.assertEqual([w for w in self.play(steps="fym" + steps) if w.isalpha()], went + then)

    def test_no_to_and_fro_with_a_display_on_a_weapon(self):
        """the two stubs and one heap, a weapon with a display held for 33 seconds: whatever is free below the heap's end
        and at it, the score goes once at most, and then the display is in for good or the score is. Then the heap changes:
        a minute later no display is out that the score's room would do for. Where it is no use, it goes at once and after
        1, 2, 4 and 8 minutes, and every 8 minutes then"""
        (self.work / "libdragon.h").write_text("")
        (self.work / "a.c").write_text(TURNS)
        subprocess.run([COMPILER, "-w", "-I", self.work, "-I", ROOT / "port/n64/game", self.work / "a.c", "-o",
                        self.work / "a"], check=True)
        worst = subprocess.run([self.work / "a"], check=True, capture_output=True, text=True).stdout.split()
        self.assertEqual(worst[:8], ["went", "1", "later", "3", "missed", "0", "lost", "0"], worst)
        # (both, the display alone, the score alone and neither: all of them were there)
        self.assertNotIn("0", worst[9:16:2], worst)
        self.assertEqual(worst[16:], ["with", "the", "face", "0", "vain", "6", "next", "1"], worst)

    def test_not_on_every_cartridge(self):
        """none on the campaign cartridge, nor on the online one, whose games' scores are the Link's"""
        for cartridge in ("HALO_N64_CAMPAIGN", "HALO_N64_ONLINE"):
            self.assertEqual(self.play(steps="fffe", flags=[f"-D{cartridge}"]), [])


@unittest.skipUnless(COMPILER, "no C compiler")
class Kept(unittest.TestCase):
    """the settings' record: n64_menu_store.c's own code, from ZOOM SHADE's values to the reading of the record"""

    def run_record(self, main, *arguments, hills_row=1, wrong=None):
        """main with n64_menu_store.c's code and the settings it names (wrong: a fault put into it); what it printed, by lines"""
        text = (SOURCE / "n64_menu_store.c").read_text(encoding="utf-8")
        code = text[text.index("static const int zoom_shades[]"):text.index("__attribute__((cold)) void n64_menu_settings_load")]
        if wrong:
            self.assertEqual(code.count(wrong[0]), 1)
            code = code.replace(*wrong)
        shared = (SOURCE / "n64_menu_store.h").read_text(encoding="utf-8")
        numbers = "\n".join(re.findall(r"^#define (?:FOV|RESOLUTION|HUD_INSET)_.*$", shared, re.M))
        fields = sorted(set(re.findall(r"\bmenu\.(\w+)", code)))
        self.assertIn("no_live_score", fields)
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            (work / "n64_debug_flags.h").write_text("")
            (work / "a.c").write_text(f"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "n64.h"
#define TRACKER_ROW 1
#define FAR_HILLS_ROW {hills_row}
#define debugf(...)
{numbers}
static struct {{ int {", ".join(fields)}; }} menu;
static void settings_print(void) {{ {"".join(f'printf("{f} %d ", menu.{f});' for f in fields)} }}
struct n64_controls n64_controls[4];
void n64_render_set_dedither(int on) {{}}
int n64_player_name_count(void) {{ return 0; }}
const char *n64_player_name(int index) {{ return ""; }}
{code}
int main(int count, char **a)
{{
	unsigned char bytes[SAVED_BYTES];
{main}
	return 0;
}}
""")
            subprocess.run([COMPILER, "-w", "-I", work, "-I", SOURCE, work / "a.c", "-o", work / "a"], check=True)
            return subprocess.run([work / "a", *arguments], check=True, capture_output=True, text=True).stdout.splitlines()

    def test_record(self):
        out = self.run_record("""
	/* (each of the two bits past the players' colours alone, with every colour's bit set) */
	for (int k = 0; k < 4; k++)
	{
		memset(&menu, 0, sizeof(menu));
		for (int p = 0; p < 4; p++)
			n64_controls[p].colour = 16;
		menu.no_live_score = k & 1, menu.no_tracker = k >> 1;
		settings_pack(bytes);
		menu.no_live_score = menu.no_tracker = -1;
		printf("%d ", settings_unpack(bytes));
		printf("%d %d %d %d\\n", menu.no_live_score, menu.no_tracker, bytes[46] >> 4, n64_controls[3].colour);
	}
""")
        self.assertEqual(out, ["1 0 0 0 16", "1 1 0 2 16", "1 0 1 1 16", "1 1 1 3 16"])

    def test_far_hills(self):
        """FAR HILLS in the two bits past LIVE SCORE's, with every other bit of that byte: none of them touches another, 3 reads AUTO,
        and a cartridge without the row neither keeps nor reads it"""
        main = """
	for (int k = 0; k < 16; k++)
	{
		memset(&menu, 0, sizeof(menu));
		for (int p = 0; p < 4; p++)
			n64_controls[p].colour = 16;
		menu.far_hills = k & 3, menu.no_live_score = k >> 2 & 1, menu.no_tracker = k >> 3;
		settings_pack(bytes);
		menu.far_hills = menu.no_live_score = menu.no_tracker = -1;
		printf("%d %d ", bytes[46] >> 6, settings_unpack(bytes));
		printf("%d %d %d %d\\n", menu.far_hills, menu.no_live_score, menu.no_tracker, n64_controls[3].colour);
	}
"""
        right = [[f"{k & 3} 1 {(k & 3) % 3} {k >> 2 & 1} {k >> 3} 16" for k in range(16)],
                 [f"0 1 0 {k >> 2 & 1} {k >> 3} 16" for k in range(16)]]
        self.assertEqual(self.run_record(main), right[0])
        self.assertEqual(self.run_record(main, hills_row=0), right[1])
        for wrong in (("(menu.far_hills & 3) << 6", "(menu.far_hills & 3) << 5"), ("(menu.far_hills & 3) << 6", "(menu.far_hills & 1) << 6"),
                      ("(bytes[46] >> 6) % 3", "bytes[46] >> 6"), ("(bytes[46] >> 6) % 3", "(bytes[46] >> 5) % 3")):
            with self.subTest(wrong=wrong):
                self.assertNotEqual(self.run_record(main, wrong=wrong), right[0])

    def test_records_of_older_versions(self):
        """records that versions 0.8.0's and 0.9.0's own code wrote, no setting at its default, HUD STYLE 64 among them (byte
        15's bit 4, a setting that is gone): every other setting reads as it was, and is kept again without that bit"""
        read = """
	for (int i = 0; i < SAVED_BYTES; i++)
	{
		unsigned value;

		sscanf(a[1] + 2 * i, "%2x", &value);
		bytes[i] = (unsigned char)value;
	}
	if (count > 2)
		bytes[15] ^= 16, bytes[SAVED_BYTES - 1] = saved_checksum(bytes, SAVED_BYTES);
	printf("%d\\n", settings_unpack(bytes));
	settings_print();
	for (int p = 0; p < 4; p++)
	{
		const struct n64_controls *c = &n64_controls[p];

		printf("\\n%d %d %d %d %d %d %d %d %d", c->scheme, c->toggle_crouch, c->inverted, c->swap_fire, c->stick_speed, c->c_speed,
			c->no_rumble, c->partner, c->colour);
	}
	memset(bytes, 0xAA, SAVED_BYTES);
	settings_pack(bytes);
	printf("\\n");
	for (int i = 0; i < SAVED_BYTES; i++)
		printf("%02x", bytes[i]);
"""
        start = "4836345301030101810001040151c1"
        for version, end, tracker in (("0.8.0", "03f7", 0), ("0.9.0", "13e7", 1)):
            record = start + "770101010102fe0200010003000001000101ff09000000fc004b010001c890" + end
            for flipped in ((), ("without",)):
                with self.subTest(version=version, flipped=flipped):
                    out = self.run_record(read, record, *flipped)
                    self.assertEqual(out[0], "1")
                    words = out[1].split()
                    self.assertEqual({k: int(v) for k, v in zip(words[::2], words[1::2])}, {
                        "antialias": 1, "arms": 1, "chunky": 3, "dedither": 1, "far_hills": 0, "field_of_view": 75, "fps_counter": 1,
                        "half_animation": 1, "hud_inset": 4, "hud_standard": 0, "no_decals": 1, "no_live_score": 0,
                        "no_markers": 1, "no_particles": 1, "no_standins": 1, "no_tracker": tracker, "projectiles": 2,
                        "shield_flare": 0, "sound_measure": 1, "sound_quality": 1, "standard_video": 1, "terrain_detail": 1,
                        "view_model": 1, "widescreen": 1, "zoom_shade": 1})
                    self.assertEqual(out[2:6], ["1 1 1 1 2 -2 1 0 8", "2 0 1 0 3 0 0 0 6", "0 1 0 1 1 -1 0 0 4", "9 0 0 0 -4 0 0 0 7"])
                    self.assertEqual(out[6][:-2], start + "67" + record[32:-2])


class Builder(unittest.TestCase):
    def test_letters_go_with_the_module(self):
        """the online cartridge's files are the multiplayer one's, but for the modules its program has"""
        with tempfile.TemporaryDirectory() as temp:
            built, tree = Path(temp) / "built", Path(temp) / "tree"
            (tree / "score").mkdir(parents=True)
            built.mkdir()
            for name in ("score.dso", "report.dso"):
                (built / name).write_bytes(b"module")
            (tree / "score/0.bin").write_bytes(b"letters")
            add = lambda names: rombuilder.RomBuilder.add_modules(None, tree, names)
            with mock.patch.object(rombuilder, "module_files", lambda names: ([built / n for n in names], None)):
                self.assertTrue(add(("score.dso", "report.dso")))
                self.assertFalse(add(("score.dso", "report.dso")))
                self.assertTrue((tree / "score/0.bin").is_file())
                self.assertTrue(add(("report.dso",)))
            self.assertEqual([p.name for p in tree.rglob("*") if p.is_file()], ["report.dso"])


if __name__ == "__main__":
    unittest.main()
