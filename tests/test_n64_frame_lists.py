"""The two lists of a frame that can be full: its node matrices (n64_render.c) and its objects (n64_render_game.c). What finds no
room in them is not drawn, so the scenery and the items must be what is left out: never a view's own weapon or arms, a body, a
vehicle or what a unit carries, as long as those alone fit. The game's own lines, cut from its files, are compiled for this
machine."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PORT = Path(__file__).resolve().parents[1] / "port/n64"
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

MATRICES = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef struct { char bytes[64]; } T3DMat4FP;
enum { FRAMES_IN_FLIGHT = 3, DISPLAY_GAME, DISPLAY_MENU, HORIZON_ROOM = 160 };
#define UncachedAddr(address) (address)
DEFINES
#define debugf(...) (told++)
struct n64_object { unsigned long key; int tier, lowest, model_tag_index, biped; };
struct model_record { int node_count; };
static T3DMat4FP blocks[FRAMES_IN_FLIGHT][MATRICES_MANY], hills[FRAMES_IN_FLIGHT * HORIZON_ROOM];
static struct level_horizon
{
	T3DMat4FP *matrices;
	unsigned long matrix_frame;
	int matrix_count, matrix_room, player_matrices, player_matrices_last;
} far_hills = {.matrices = hills, .matrix_room = HORIZON_ROOM};
static struct { struct level_horizon *horizon; } level = {&far_hills};
static struct
{
	unsigned long frame_index;
	T3DMat4FP *matrices[FRAMES_IN_FLIGHT];
	int matrix_count, matrix_room, body_matrices, body_matrices_last, view_count, first_person;
} renderer = {.matrices = {blocks[0], blocks[1], blocks[2]}, .matrix_room = MATRICES_PER_FRAME};
CONVERTED
static int object_past_range, long_drawing, lowest_refused, display_mode = DISPLAY_GAME, told, asked, person;
static void n64_render_many_players(void) { asked++; }
HILLS
FUNCTIONS
/* 1: drawn, 2: with the matrices of an earlier view, 0: no room */
static int drawn;
static void render_object(const struct n64_object *object, const struct model_record *model)
{
	T3DMat4FP *matrices;

FIRST
SECOND
	drawn = matrices ? 2 : 1;
	if (matrices)
		return;
	matrices = matrices_take(model->node_count, body);
	if (object_past_range && (matrices < hills + renderer.frame_index % FRAMES_IN_FLIGHT * HORIZON_ROOM ||
		matrices + model->node_count > hills + (renderer.frame_index % FRAMES_IN_FLIGHT + 1) * HORIZON_ROOM))
		printf("PAST THE FAR ROOM "), exit(1);
	if (!object_past_range && (matrices < renderer.matrices[renderer.frame_index % FRAMES_IN_FLIGHT] ||
		matrices + model->node_count > renderer.matrices[renderer.frame_index % FRAMES_IN_FLIGHT] + renderer.matrix_room))
		printf("PAST THE ROOM "), exit(1);
KEPT
}
static int draw(unsigned long key, int tier, int nodes, int first_person, int lowest)
{
	struct n64_object object = {key, tier, lowest, 5, person};
	struct model_record model = {nodes};

	renderer.first_person = first_person;
	lowest_refused = drawn = 0;
	render_object(&object, &model);
	return drawn;
}
/* a shield's flare over a body: a second one's matrices */
static int shell(int nodes)
{
	const struct model_record record = {nodes}, *model = &record;
	const int moved = 1;

	if (!SHELL_FITS)
		return 0;
	SHELL_TAKE;
	return 1;
}
static void frame(void)
{
BEGIN
	renderer.frame_index++;
	renderer.view_count = 0;
}
/* four views: each sees the same scenery, items of its own, all the bodies, and its own gun and arms. What was not drawn of
each kind, and the flares that were */
static void match(int scenery, int items, int bodies, int frames, int flares)
{
	int out[4] = {0}, shells = 0;

	for (int f = 0; f < frames; f++)
	{
		frame();
		for (int view = 0; view < 4; view++)
		{
			renderer.view_count++;
			for (int i = 0; i < scenery; i++)
				out[0] += !draw(1 + i, N64_TIER_OBSTACLE, 1, 0, 0);
			for (int i = 0; i < items; i++)
				out[1] += !draw(1000 + 100 * view + i, N64_TIER_ITEM, 3, 0, 0);
			for (int i = 0; i < bodies; i++)
			{
				out[2] += !draw(2000 + i, N64_TIER_ACTOR, 19, 0, 0);
				shells += i < flares && shell(19);
			}
			out[3] += !draw(0, N64_TIER_FIRST_PERSON, 12, 1, 0) + !draw(0, N64_TIER_DECORATION, 20, 1, 0);
		}
	}
	printf("%d %d %d %d ", out[0], out[1], out[2], out[3]);
	if (flares)
		printf("%d ", shells);
}
/* one view past the game's range: scenery, then vehicles, then players. What was not drawn of each kind */
static void far_match(int scenery, int vehicles, int players, int frames)
{
	int out[3] = {0};

	for (int f = 0; f < frames; f++)
	{
		frame(), object_past_range = 1;
		for (int i = 0; i < scenery; i++)
			out[0] += !draw(1 + i, N64_TIER_OBSTACLE, 2, 0, 0);
		for (int i = 0; i < vehicles; i++)
			out[1] += !draw(1000 + i, N64_TIER_ACTOR, 13, 0, 0);
		for (int i = person = 1; i <= players; i++)
			out[2] += !draw(2000 + i, N64_TIER_ACTOR, 20, 0, 0);
		person = object_past_range = 0;
	}
	printf("%d %d %d ", out[0], out[1], out[2]);
}
int main(void)
{
	/* (the first frame, which knows of no bodies yet, and those after it) */
	match(300, 40, 0, 1, 0), match(300, 40, 0, 30, 0), printf("said%d\n", told);
	match(200, 30, 10, 1, 0), match(200, 30, 10, 30, 0);
	/* (room for all of it) */
	match(100, 5, 10, 1, 0), match(100, 5, 10, 30, 0), printf("\n");
	/* (flares on two bodies: in a crowded game, and in one with room) */
	match(170, 0, 15, 1, 0), match(170, 0, 15, 30, 4), match(20, 0, 5, 1, 0), match(20, 0, 5, 30, 4), printf("\n");
	/* an object of an earlier view has its matrices, whatever is free; another has none, and a shot says so for its dot */
	frame(), draw(7, N64_TIER_OBSTACLE, 4, 0, 0), renderer.matrix_count = renderer.matrix_room;
	printf("%d ", draw(7, N64_TIER_OBSTACLE, 4, 0, 0)), printf("%d ", draw(8, N64_TIER_OBSTACLE, 4, 0, 0)), printf("%d ", lowest_refused);
	printf("%d ", draw(9, N64_TIER_DECORATION, 1, 0, 1)), printf("%d ", lowest_refused);
	/* (drawn a second time at the end of its view: with matrices of its own) */
	long_drawing = 1, printf("%d\n", draw(7, N64_TIER_OBSTACLE, 4, 0, 0)), long_drawing = 0;
	/* (past the game's range: the hills' room, of which all but the players leave what those took in the last frame) */
	renderer.frame_index += 3 * 100, frame(), told = 0;
	far_match(60, 4, 0, 1), far_match(60, 4, 5, 2), far_match(60, 4, 5, 30), far_match(10, 1, 5, 30);
	printf("%d %d %d ", renderer.matrix_count, renderer.body_matrices, told);
	/* (more players than the room holds: said, but once in sixty frames) */
	renderer.frame_index += 100, told = 0, far_match(0, 0, 10, 60), printf("%d\n", told);
	/* bigger blocks: after a frame with more than three quarters of the usual ones, not in the menu */
	for (int k = 0; k < 4; k++)
	{
		renderer.matrix_count = MATRICES_PER_FRAME * 3 / 4 + (k & 1), display_mode = k & 2 ? DISPLAY_MENU : DISPLAY_GAME;
		asked = 0, frame(), printf("%d ", asked);
	}
	return 0;
}
"""

OBJECTS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int boolean;
enum { FALSE, TRUE, NONE = -1, BODY = 0, SCENERY, DEVICE, SHOT };
#define _object_mask_scenery (1UL << SCENERY)
#define _object_mask_device (1UL << DEVICE)
#define TEST_FLAG(flags, bit) (((flags) & (1UL << (bit))) != 0)
DEFINES
struct object_datum { struct { int type; } object; };
static struct object_datum objects[512];
static struct { long frame_index; } render = {100};
static struct frame_object { long object_index; } frame_objects[MAXIMUM_FRAME_OBJECTS];
static short frame_object_count;
static int frame_objects_full;
/* (32 bits each, as the N64's) */
static unsigned long frame_object_stars[MAXIMUM_FRAME_OBJECTS / 32];
static int said;
static void n64_log(const char *text) { said++; }
static struct object_datum *object_get(long index) { return &objects[index]; }
FUNCTION
/* a map's objects by their kinds, one after the other ("*": a shot with a star): what is in the list then, a letter each and "+"
after one that has a star; "?" for one that is twice in it */
int main(int argc, char **argv)
{
	int count = (int)strlen(argv[1]), seen[512] = {0};

	for (int i = 0; i < count; i++)
		objects[i].object.type = argv[1][i] == 's' ? SCENERY : argv[1][i] == 'd' ? DEVICE : argv[1][i] == 'b' ? BODY : SHOT;
	for (int i = 0; i < count; i++)
	{
		struct object_datum *object = &objects[i];
		int kept = TRUE;

TEST
		if (frame_object_count >= MAXIMUM_FRAME_OBJECTS)
			return 1;
		/* (what goes to the place of another one is made anew) */
		if (kept && i >= MAXIMUM_FRAME_OBJECTS)
			return 1;
		frame_objects[frame_object_count].object_index = i;
		if (argv[1][i] == '*')
			frame_object_stars[frame_object_count >> 5] |= 1UL << (frame_object_count & 31);
		frame_object_count++;
	}
	for (int i = 0; i < frame_object_count; i++)
	{
		long index = frame_objects[i].object_index;

		printf("%c%s", seen[index]++ ? '?' : argv[1][index], frame_object_stars[i >> 5] >> (i & 31) & 1 ? "+" : "");
	}
	printf(" %d", said);
	return 0;
}
"""


def between(text, first, last):
    start = text.index(first)
    return text[start:text.index(last, start)]


def function(text, name):
    return re.search(rf"^static [^;{{}}#/]*\b{name}\([^;{{]*\)\n\{{.*?\n\}}\n", text, re.S | re.M).group(0)


def fill(program, parts):
    return re.sub(rf"\b({'|'.join(parts)})\b", lambda m: parts[m[1]], program)


def build(program, folder):
    source = Path(folder) / "lists.c"
    source.write_text(program, encoding="latin-1")
    subprocess.run([CC, "-std=gnu11", "-O1", "-w", "-o", str(source.with_suffix("")), str(source)], check=True)
    return lambda *args: subprocess.run([str(source.with_suffix("")), *args], check=True, capture_output=True, text=True).stdout


@unittest.skipUnless(CC, "no C compiler")
class Matrices(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        text = (PORT / "src/n64_render.c").read_text(encoding="latin-1")
        hills = (PORT / "src/n64_horizon.h").read_text(encoding="latin-1")
        names = "horizon_matrices_fit", "horizon_matrices_take", "horizon_matrices_have"
        header = (PORT / "src/n64.h").read_text(encoding="latin-1")
        define = lambda source, name: re.search(rf"^#define {name}\b.*$", source, re.M).group(0) + "\n"
        drawing = function(text, "render_object")
        shell = re.search(r"distance > 0\.001f && (matrices_fit\(.*\))\)\n.*?\bflare->matrices = (matrices_take\(.*?\));", text, re.S)
        program = fill(MATRICES, {
            "DEFINES": "".join(define(text, n) for n in ("MATRICES_PER_FRAME", "MATRICES_MANY", "BODY_MATRICES_SPARE", "CONVERTED_SLOTS", "FLARE_SHELL_SHARE")) +
            "".join(define(header, "N64_TIER_" + n) for n in ("FIRST_PERSON", "ACTOR", "ITEM", "OBSTACLE", "DECORATION")),
            "CONVERTED": between(text, "static struct converted_matrices\n", "/* the frame matrices in other blocks"),
            "FUNCTIONS": "".join(function(text, n) for n in ("matrices_fit", "matrices_take", "matrices_made", "matrices_missing")),
            "HILLS": define(hills, "HORIZON_PLAYER_MATRICES") + "".join(function(hills, n) for n in names),
            "FIRST": between(drawing, "	int body = object_past_range", "	/* (for the game it is in view"),
            "SECOND": between(drawing, "	matrices = long_drawing", "#ifdef HALO_N64_PC_EXPANSION"),
            "SHELL_FITS": shell[1], "SHELL_TAKE": shell[2],
            "KEPT": between(drawing, "	if (object->key && !long_drawing)\n", "	convert_node_matrices("),
            "BEGIN": between(text, "	int crowded = ", "	palette_count = 0;\n")})
        with tempfile.TemporaryDirectory() as folder:
            cls.lines = build(program, folder)().splitlines()

    def test_scenery_and_items_are_left_out_first(self):
        # (scenery, items, bodies, guns and arms that were not drawn, in the first frame of a game and in 30 more;
        # then how often the log said so: of the first frame's arms)
        said = self.lines[0].split()
        self.assertGreater(int(said[4]) + int(said[5]), 0)
        self.assertEqual((said[6:8], said[8]), (["0", "0"], "said1"), said)
        crowded = self.lines[1].split()
        self.assertGreater(int(crowded[4]) + int(crowded[5]), 0)
        self.assertEqual(crowded[6:8], ["0", "0"], crowded)
        self.assertEqual(crowded[12:], ["0"] * 4)

    def test_a_flare_takes_no_bodys_room(self):
        said = self.lines[2].split()
        self.assertEqual(said[6:8], ["0", "0"], said)
        self.assertEqual(said[9:], ["0"] * 8 + ["240"], said)

    def test_an_object_that_has_its_matrices(self):
        self.assertEqual(self.lines[3].split(), ["2", "0", "0", "0", "1", "0"])

    def test_past_the_games_range(self):
        said = [int(k) for k in self.lines[4].split()]
        # (scenery, vehicles, players: no players, then five come, whom the first frame may lack room for)
        # (a player's room stays free: of the four vehicles one fits)
        self.assertEqual(said[:3], [0, 3, 0], said)
        self.assertLess(said[5], 5 * 2)
        self.assertGreater(said[6], 0)
        self.assertEqual(said[8], 0, said)
        # (room for all of it)
        self.assertEqual(said[9:12], [0] * 3)
        # (nothing of the frame's own room; ten players of twenty do not fit in 160)
        self.assertEqual(said[12:15], [0, 0, int(said[5] > 0)], said)
        self.assertEqual(said[17:], [2 * 60, 1], said)

    def test_bigger_blocks_after_a_crowded_frame(self):
        self.assertEqual(self.lines[5].split(), ["0", "1", "0", "0"])


@unittest.skipUnless(CC, "no C compiler")
class Objects(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        text = (PORT / "game/n64_render_game.c").read_text(encoding="latin-1")
        cls.size = int(re.search(r"^#define MAXIMUM_FRAME_OBJECTS (\d+)$", text, re.M)[1])
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.run_list = staticmethod(build(fill(OBJECTS, {
            "DEFINES": f"#define MAXIMUM_FRAME_OBJECTS {cls.size}", "FUNCTION": function(text, "frame_objects_make_place"),
            "TEST": between(function(text, "gather_frame_objects"), "		if (frame_object_count == MAXIMUM",
                            "		/* (drawn where the game keeps it")}), folder.name))

    def kept(self, kinds):
        listed, said = self.run_list(kinds).split(" ")
        self.assertNotIn("?", listed)
        return listed, int(said)

    def test_scenery_gives_its_place(self):
        n = self.size
        self.assertEqual((n % 32, n > 279), (0, True))
        # (what fits stays as it is)
        self.assertEqual(self.kept("s" * (n - 2) + "b*"), ("s" * (n - 2) + "b*+", 0))
        # (two bodies, a shot and a star past the end: four of the scenery go, and nothing else; every star keeps its own)
        listed, said = self.kept("s" * (n - 40) + "b" * 38 + "*b" + "bbp*")
        self.assertEqual((len(listed) - listed.count("+"), listed.count("s"), listed.count("b"), listed.count("p"),
                          listed.count("*+"), listed.count("+"), said), (n, n - 44, 41, 1, 2, 2, 1))
        self.assertEqual(self.kept("s" * (n - 1) + "*b")[0], "s" * (n - 2) + "*+b")
        # (scenery and devices past the end are left out themselves; a device goes as scenery does)
        self.assertEqual(self.kept("s" * (n - 1) + "b" + "sd")[0], "s" * (n - 1) + "b")
        self.assertEqual(self.kept("d" + "b" * n)[0], "b" * n)
        # (none left to go)
        self.assertEqual(self.kept("b" * (n + 3)), ("b" * n, 1))


if __name__ == "__main__":
    unittest.main()
