"""The reticles for the HUD's finer pixels (tools/n64/hudzoom/hud_fine_art.py, hud_reticles.py fine_sprites,
port/n64/src/n64_hud.c fine_quad), without a console or game data: the drawings are even, on their middle, no heavier than
those of 320x240, each in one TMEM load; and the program's whole HUD file, built for this computer as each cartridge
builds it, draws the reticle that one player sees from its sprite, about the pixel where its image's quad has its middle,
from the list that the converter writes. That sprite is spare: one is held, from spare room alone, its image's stays under
it, and it goes first. 320 across and split screen have none of it."""
import importlib.util
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.test_n64_hud_split import BUILDS, CHECKS, COMPILER, LIBDRAGON, PROGRAM as SPLIT, ROOT, SOURCE
from tools.n64 import hud_reticles
from tools.n64.hud_reticle_art import ART
from tools.n64.hud_reticle_fine import FINE

# a grid: pixels a unit across, units a row, and the middle of a drawing, in pixels right of the aim point
GRIDS = {"640x240": (1.0, 2, 0.0), "640x240-ws": (0.75, 2, 0.0), "640x480": (1.0, 1, 0.5), "640x480-ws": (0.75, 1, 0.5)}
CELLS = {row[3]: row for sheet in hud_reticles.SHEETS.values() for row in sheet}
# not mirrored left to right: the Warthog gunner's faint quarters
LOPSIDED = {"warthog_gunner"}
# mirrored top to bottom as well
BOTH = {"assault_rifle", "sniper_rifle", "shotgun", "rocket_launcher", "plasma_rifle", "needler", "scorpion", "unarmed",
        "fuel_rod", "rocket_warthog"}


def ink(name, grid):
    """{(column, row) from the aim point: alpha 0..15}"""
    picture, left, top = hud_reticles.fine(name, grid)
    alpha = picture.getchannel("A").load()
    return {(left + x, top + y): alpha[x, y] // 17 for y in range(picture.height) for x in range(picture.width) if alpha[x, y]}


class DrawingTest(unittest.TestCase):
    def test_each_is_even_and_fits(self):
        self.assertEqual(set(FINE), set(ART))
        for name, grids in FINE.items():
            self.assertEqual(set(grids), set(GRIDS))
            left, top, right, bottom = CELLS[name][2]
            for grid, (across, down, middle) in GRIDS.items():
                with self.subTest(name, grid=grid):
                    pixels = ink(name, grid)
                    # (column x is mirrored to 2 * middle - 1 - x: a line down the middle is as wide as the others)
                    turned = {(int(2 * middle) - 1 - x, y): a for (x, y), a in pixels.items()}
                    if name in LOPSIDED:
                        pixels = {at: a for at, a in pixels.items() if a > 3}
                        turned = {at: a for at, a in turned.items() if a > 3 and pixels.get(at, 0) > 3}
                        self.assertGreater(len(turned), 0.97 * len(pixels))
                    else:
                        self.assertEqual(pixels, turned)
                    if name in BOTH:
                        self.assertEqual(pixels, {(x, -y): a for (x, y), a in pixels.items()})
                    rows = CELLS[name][4] * 2 // down
                    for x, y in pixels:
                        self.assertTrue(-(right - left) * across / 2 <= x < (right - left) * across / 2, x)
                        self.assertTrue(-(bottom - top) / down / 2 <= y + rows < (bottom - top) / down / 2, y)
                    picture = hud_reticles.fine(name, grid)[0]
                    self.assertLessEqual((picture.width + 7 & ~7) * picture.height, 4096)

    def test_none_is_heavier_than_at_320(self):
        """the ink, in square units, beside the 320x240 drawing of the same picture's shape"""
        for name in FINE:
            for grid, (across, down, _) in GRIDS.items():
                old = sum(bin(int(row, 16)).count("1") * alpha / 255 * 4 / across
                          for alpha, rows in ART[name][across / 2][2] for row in rows.split())
                with self.subTest(name, grid=grid):
                    self.assertLessEqual(sum(ink(name, grid).values()) / 15 * down / across, old * 1.1)

    def test_no_level_line_is_in_every_second_picture_alone(self):
        """480 lines are interlaced: five full pixels side by side have a part of their strength above or below them"""
        for name in FINE:
            for grid in ("640x480", "640x480-ws"):
                pixels = ink(name, grid)
                for (x, y), alpha in pixels.items():
                    if all(pixels.get((x + k, y), 0) == 15 for k in range(5)):
                        with self.subTest(name, grid=grid, x=x, y=y):
                            self.assertGreaterEqual(pixels.get((x + 2, y - 1), 0) + pixels.get((x + 2, y + 1), 0), 6)

    def test_the_gunners_faint_quarters(self):
        """between the rings, the upper left and the lower right one, as strong as Halo's (36 of 255) in sixteenths"""
        for grid, (across, down, middle) in GRIDS.items():
            with self.subTest(grid=grid):
                pixels, found = ink("warthog_gunner", grid), {}
                for x in range(-30, 30):
                    for y in range(-30, 30):
                        u, v = (x + 0.5 - middle) / across, y * down
                        if 19 <= (u * u + v * v) ** 0.5 <= 23.5 and min(abs(u), abs(v)) > 2.7:
                            found.setdefault((u > 0, v > 0), set()).add(pixels.get((x, y), 0))
                self.assertEqual(found, {(False, False): {2}, (True, True): {2}, (True, False): {0}, (False, True): {0}})

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "no numpy")
    def test_the_table_is_what_the_script_draws(self):
        with tempfile.TemporaryDirectory() as out:
            subprocess.run([sys.executable, "-B", ROOT / "tools/n64/hudzoom/hud_zoom_gen.py", "--fine", f"{out}/fine.py"],
                           check=True, capture_output=True)
            self.assertEqual(Path(out, "fine.py").read_text(encoding="utf-8"),
                             (ROOT / "tools/n64/hud_reticle_fine.py").read_text(encoding="utf-8"))


# the program's side: the split screen test's heap, files and drawing calls
HEAD = SPLIT[:SPLIT.index("static void quad(")]
for old, new in (
        ("float n64_render_hud_squeeze(void) { return 1.f; }", "static float squeeze = 1.f;\nfloat n64_render_hud_squeeze(void) { return squeeze; }"),
        ("float n64_render_layout_scale_x(void) { return 1.f; }", "static int wide = 640, high = 480;\n"
         "void n64_render_hud_size(int *w, int *h) { *w = wide, *h = high; }\nfloat n64_render_layout_scale_x(void) { return wide / 640.f; }"),
        ("float n64_render_layout_scale_y(void) { return 1.f; }", "float n64_render_layout_scale_y(void) { return high / 480.f; }"),
        ("	drew((int)(s1 - s0), (int)(t1 - t0), (int)(x1 - x0), (int)(y1 - y0));",
         "	drawn = uploaded, at[0] = x0, at[1] = y0, at[2] = x1 - x0, at[3] = y1 - y0, texels = s1 - s0;"),
        ("static int given_back,", "static float at[4], texels;\nstatic int given_back,")):
    assert HEAD.count(old) == 1, old
    HEAD = HEAD.replace(old, new)
MAIN = r"""
static int score_asked;
int n64_live_score_give_way(unsigned long need) { score_asked++; return 0; }
/* a reticle's quad as the game lays it out: its rectangle (in the half-size set's texels) about the view's middle, or
up units above it */
static float stretch[2] = {1, 1};
static void quad(int image, int s0, int t0, int s1, int t1, int up)
{
	float x = wide * .5f, y = high * .5f - up * (high / 480.f), w = (s1 - s0) * (wide / 640.f) * squeeze, h = (t1 - t0) * (high / 480.f);
	struct n64_hud_quad in;

	w *= stretch[0], h *= stretch[1];
	memset(&in, 0, sizeof(in));
	in.sprite = image, in.color = 0xFF2896FF;
	in.x[0] = in.x[3] = x - w, in.x[1] = in.x[2] = x + w, in.y[0] = in.y[1] = y - h, in.y[2] = in.y[3] = y + h;
	in.s[0] = in.s[3] = s0, in.s[1] = in.s[2] = s1, in.t[0] = in.t[1] = t0, in.t[2] = in.t[3] = t1;
	drawn = -1;
	n64_hud_quad(&in);
}
static void reticle(int k)
{
	quad(hud.fine_places[k].image, hud.fine_places[k].s0, hud.fine_places[k].t0, hud.fine_places[k].s1,
		hud.fine_places[k].t1, k == DRIVER ? 40 : 0);
}
static int frame;
/* a frame of one player's view with these reticles; whether its HUD was drawn anew */
static int view(int a, int b, int needed)
{
	int anew;

	frame++;
	n64_hud_set_text_face(-1);
	anew = n64_hud_begin(0, 0, 0, wide, high);
	if (anew)
	{
		if (needed >= 0)
			quad(needed, 0, 0, 60, 60, 0);
		if (b >= 0)
			reticle(b);
		reticle(a);
	}
	n64_hud_end();
	return anew;
}
static void display(int w, int h, float across)
{
	wide = w, high = h, squeeze = across;
	heap_free = heap_piece = 1 << 20;
	n64_hud_set_map("map");
	n64_hud_set_view_count(1);
	n64_hud_set_wide(w == 640 && h == 240, 1 << 20);
}
static long held(void) { return hud.fine ? sizeof(sprite_t) + hud.fine->width * hud.fine->height : 0; }
int main(void)
{
	static const struct { int w, h; float across; } displays[] = {
		{640, 480, 1}, {640, 480, .75f}, {512, 480, 1}, {512, 480, .75f}, {520, 240, 1}, {520, 240, .75f}, {480, 240, 1},
		{480, 240, .75f}, {640, 240, 1}, {640, 240, .75f}, {320, 240, 1}, {320, 240, .75f}, {256, 240, 1}};

	n64_hud_reserve();
	/* every reticle on every display: what is drawn at first and then, where, at how many pixels a texel */
	for (int d = 0; d < sizeof(displays) / sizeof(displays[0]); d++)
	{
		for (int k = 0; k < COUNT; k++)
		{
			int first, now, zoomed;

			display(displays[d].w, displays[d].h, displays[d].across);
			view(k, -1, -1), first = drawn;
			now = view(k, -1, -1);
			zoomed = n64_hud_reticle_is_fine(hud.fine_places[k].image, (hud.fine_places[k].s0 + hud.fine_places[k].s1) * .5f,
				(hud.fine_places[k].t0 + hud.fine_places[k].t1) * .5f);
			printf("draw %dx%d %.2f %d: first %d, then %d anew %d at %g %g %g %g of %g, under it %d, zoomed %d\n", wide, high, squeeze, k,
				first, drawn, now, at[0], at[1], at[2], at[3], texels, hud.sprites[hud.fine_places[k].image] != NULL, zoomed);
		}
	}
	/* beside a reticle in its image: the sniper rifle's zoom label */
	display(640, 480, 1);
	view(SNIPER, -1, -1), view(SNIPER, -1, -1);
	printf("label %d\n", n64_hud_reticle_is_fine(hud.fine_places[SNIPER].image, 6, 3));
	/* a quad that is wider or higher than its image's rectangle, as a map's author may scale it */
	for (int way = 0; way < 3; way++)
	{
		stretch[0] = way == 1 ? 2 : 1, stretch[1] = way == 2 ? 2 : 1;
		display(640, 480, .75f);
		view(0, -1, -1), view(0, -1, -1);
		printf("stretched %d: %d\n", way, drawn);
	}
	stretch[0] = stretch[1] = 1;
	/* one after the other, many times: one is held, the uploads and the heap do not grow */
	display(640, 480, 1);
	for (int k = 0; k < COUNT; k++)
		view(k, -1, -1), view(k, -1, -1);
	long before = heap_free + held();
	int uploads_before = upload_count, most = 0, coarse = 0;
	memset(freed, 0, sizeof(freed));
	for (int i = 0; i < 20 * COUNT; i++)
	{
		int k = i * 7 % COUNT;

		view(k, -1, -1), coarse += drawn < 100;
		view(k, -1, -1), coarse += drawn < 100;
		if (heap_free + held() != before || n64_hud_spare_bytes() != held())
			printf("the heap at %d\n", i);
		most = upload_count > most ? upload_count : most;
	}
	int given = 0;
	for (int i = 0; i < 256; i++)
		given += freed[i];
	printf("changes: %d freed, %d frames with the first, uploads %d\n", given, coarse, most - uploads_before);
	/* the sprite and what was made from it are gone at once with a map's end */
	n64_hud_release();
	printf("released %d %d\n", hud.fine != NULL, (int)n64_hud_spare_bytes());
	/* two reticles in a view: the first asked for, and no change after that */
	display(640, 480, 1);
	view(0, 2, -1), view(0, 2, -1);
	memset(freed, 0, sizeof(freed)), looked = 0;
	for (int i = 0; i < 50; i++)
		view(0, 2, -1);
	given = 0;
	for (int i = 0; i < 256; i++)
		given += freed[i];
	printf("two: holds %d, freed %d\n", hud.fine_is - 1, given);
	/* spare room alone, with the live score's or a scope's beside it: a byte short, no piece, with it */
	const long size = sizeof(sprite_t) + SIZE + 1024, spare = size + N64_HUD_SPARE_MARGIN + BESIDE;
	for (int way = 0; way < 3; way++)
	{
		display(640, 480, 1);
		quad(hud.fine_places[0].image, 0, 0, 1, 1, 0), hud.fine_wanted = 0;
		heap_free = spare - (way == 0), heap_piece = way == 1 ? size - 1 : 1 << 20;
		given_back = pushed_out = score_asked = 0;
		int tries = lists;
		for (int i = 0; i < 80; i++)
			view(0, -1, -1);
		printf("room %d: drawn %d, looked %d times, asked %d %d %d\n", way, drawn, lists - tries, given_back, pushed_out, score_asked);
	}
	/* a needed sprite left out: not beside it */
	display(640, 480, 1);
	view(0, -1, -1), n64_hud_release_spare();
	heap_piece = size;
#if HUD_PACKING
	arena_top = arena_end;
#endif
	view(0, -1, LARGE), view(0, -1, LARGE);
	printf("left out: %d\n", hud.fine != NULL);
	/* a model takes its room; the hold; and it is back */
	display(640, 480, 1);
	view(0, -1, -1), view(0, -1, -1);
	before = heap_free;
	long bytes = n64_hud_spare_bytes();
	printf("model: held %d", bytes == held() && bytes > 0);
	n64_hud_spare_hold = 0;
	printf(", gave %d, the others' hold %d", n64_hud_give_back_spare(), n64_hud_spare_hold);
	printf(", free %d, uploads %d, recording %d", heap_free - before == bytes && !n64_hud_spare_bytes(), upload_count, hud.recordings[0] != NULL);
	for (int i = 0; i < SPARE_GIVEN_BACK_VIEWS - 4; i++)
		view(0, -1, -1);
	printf(", then %d", drawn);
	for (int i = 0; i < 8; i++)
		view(0, -1, -1);
	printf(", after the hold %d\n", drawn);
	/* a second player: none, and the first's goes */
	n64_hud_set_view_count(2);
	printf("two players: held %d, uploads %d", hud.fine != NULL, upload_count);
	for (int i = 0; i < 6; i++)
		n64_hud_reticle_is_fine(hud.fine_places[0].image, 16, 16), view(0, -1, -1);
	printf(", drawn %d, zoomed %d\n", drawn, n64_hud_reticle_is_fine(hud.fine_places[0].image, 16, 16));
	/* a map without the list (an author's reticles, a map of an older converter) */
	display(640, 480, 1);
	n64_hud_set_map("bare"), hud.fine_places[0].image = 0;
	int tries = lists;
	for (int i = 0; i < 6; i++)
	{
		n64_hud_begin(0, 0, 0, wide, high);
		quad(0, 0, 0, 32, 32, 0);
		n64_hud_end();
	}
	printf("bare: %d reticles, drawn %d, looked %d times\n", hud.fine_count, drawn, lists - tries);
	return 0;
}
"""
# the map's images: Halo's sheets as hud_reticles.find gives them, one image each
SHEET, SCOPE = hud_reticles.SHEETS[hud_reticles.RETICLES], hud_reticles.SHEETS[hud_reticles.SCOPE]
RETICLES = [(0, [row[2:5] for row in SHEET if row[1] != hud_reticles.ALONE], False), (1, [row[2:5] for row in SCOPE], True)] + \
    [(k + 2, [row[2:5]], False) for k, row in enumerate(row for row in SHEET if row[1] == hud_reticles.ALONE)]
EVERY = [(image, cell) for image, cells, _ in RETICLES for cell in cells]
NAMES = [cell[1] for _, cell in EVERY]
IMAGES = len(RETICLES)
LARGE = IMAGES


def sprite(width, height, number, data=None):
    return struct.pack("=HHHH", width, height, 0, number) + (data or bytes([1]) * (width * height))


@unittest.skipIf(COMPILER is None, "no C compiler")
class ProgramTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        lines, cls.made = hud_reticles.fine_sprites(RETICLES)
        cls.lines = {}
        for name, flags in BUILDS.items():
            with tempfile.TemporaryDirectory() as folder:
                folder = Path(folder)
                (folder / "libdragon.h").write_text(LIBDRAGON)
                (folder / "malloc.h").write_text("#include <stdlib.h>\nvoid *memalign(size_t alignment, size_t size);\n")
                (folder / "n64_debug_flags.h").write_text((ROOT / "port/n64/include/n64_debug_flags.h").read_text(encoding="utf-8"))
                text = HEAD.replace("	looked += strstr", "	lists += strstr(path, \"-fine.list\") != NULL;\n	looked += strstr") \
                    .replace("static int given_back,", "static int lists;\nstatic int given_back,") + MAIN
                first = cls.made[0][0]
                for word, number in (("DRIVER", NAMES.index("warthog_driver")), ("SNIPER", NAMES.index("sniper_rifle")),
                                     ("COUNT", len(EVERY)), ("LARGE", LARGE), ("SIZE", first.width * first.height),
                                     ("BESIDE", "(12 * 1024)")):
                    text = re.sub(rf"\b{word}\b", str(number), text)
                (folder / "fine.c").write_text(text)
                hud_file = (SOURCE / "n64_hud.c").read_text(encoding="utf-8")
                (folder / "others.c").write_text("".join(
                    f"__attribute__((weak)) long {n}{'() { return 0; }' if f'{n}(' in hud_file else '[64];'}\n"
                    for n in sorted(set(re.findall(r"\bn64_\w+", hud_file)))))
                build = [COMPILER, "-std=gnu11", "-O1", "-w", *flags, "-I", folder, "-I", SOURCE, "-o", folder / "fine",
                         folder / "fine.c", folder / "others.c", "-lm"]
                if subprocess.run([*build, *CHECKS], capture_output=True).returncode:
                    subprocess.run(build, check=True)
                hud = folder / "hud"
                hud.mkdir()
                # (the HUD's own sprites, 0 to 99; those of the list from 100 on)
                for kind, across in (("", 1), ("-wide", 2), ("-ws", 0.75), ("-ws-wide", 1.5)):
                    names = [f"{'w' if 'wide' in kind else 's' if kind else 'n'}{k:015d}" for k in range(IMAGES + 1)]
                    names = [n.replace("w0", "x0") if kind == "-ws-wide" else n for n in names]
                    (hud / f"map{kind}.list").write_text("#9999\n" + "".join(f"{n}\n" for n in names))
                    (hud / f"bare{kind}.list").write_text("#9999\n" + f"{names[0]}\n")
                    for k, n in enumerate(names):
                        size = 64 if k in (0, LARGE) else 32
                        (hud / f"{n}.sprite").write_bytes(sprite(int(size * across), size, k))
                (hud / "map-fine.list").write_text("".join(f"{line}\n" for line in lines) + "".join(
                    f"f{k:015d}{place}\n" for k, (_, place) in enumerate(cls.made)))
                for k, (picture, _) in enumerate(cls.made):
                    (hud / f"f{k:015d}.sprite").write_bytes(sprite(*picture.size, 100 + k))
                run = subprocess.run([folder / "fine"], cwd=folder, capture_output=True, text=True)
                if run.returncode:
                    raise AssertionError(f"{name}: {run.stdout}{run.stderr}")
                cls.lines[name] = run.stdout.splitlines()

    def says(self, line):
        for build, lines in self.lines.items():
            with self.subTest(build):
                self.assertIn(line, lines)

    def test_every_reticle_on_every_display(self):
        """from the first view's end on, its own sprite, a texel a pixel, its middle where Halo's quad has its own (the
        sniper rifle's ring at 640x240 a pixel further right, as its scope's lines); at 320 across, in WIDESCREEN between
        320 and 640 across, and from the full-width sheet that has the drawing, the image's sprite"""
        places = {place.split()[0]: (100 + k, *map(int, place.split()[1:]), *picture.size)
                  for k, (picture, place) in enumerate(self.made)}
        grids = {letter: grid for letter, grid, _ in hud_reticles.FINE_SETS}
        for build, lines in self.lines.items():
            shown = [line for line in lines if line.startswith("draw")]
            self.assertEqual(len(shown), 13 * len(EVERY))
            for line in shown:
                _, display, across, k, rest = line.split(" ", 4)
                k, (width, height), name = int(k[:-1]), map(int, display.split("x")), NAMES[int(k[:-1])]
                image, letter = EVERY[k][0], {
                    "640x480 1.00": "f", "640x480 0.75": "w", "512x480 1.00": "w", "520x240 1.00": "m", "480x240 1.00": "m",
                    "640x240 1.00": "h", "640x240 0.75": "x"}.get(f"{display} {across}", "")
                sheet = letter in ("h", "x") and 0.25 in ART[name]
                with self.subTest(build, display=display, across=across, name=name):
                    if not letter or sheet:
                        self.assertRegex(rest, rf"^first {image}, then {image} .* under it 1, zoomed {int(sheet)}$")
                        continue
                    sprite_number, x, y, w, h = places[f"/{letter}{k}"]
                    # (the drawing's own columns and rows from its middle: hud_reticles.fine)
                    _, left, top = hud_reticles.fine(name, grids[letter])
                    down = 1 if "480" in grids[letter] else 2
                    self.assertEqual((x, y), (left + (letter in ("h", "x") and name == "sniper_rifle"), top + CELLS[name][4] * 2 // down))
                    middle = height // 2 - (40 * height // 480 if name == "warthog_driver" else 0)
                    self.assertEqual(rest, f"first {image}, then {sprite_number} anew 1 at {width // 2 + x} {middle + y} {w} {h} "
                                           f"of {w}, under it 1, zoomed 1")

    def test_another_part_of_a_reticles_image(self):
        self.says("label 0")

    def test_an_authors_scale_stays(self):
        self.says("stretched 0: " + str(100 + len(EVERY)))
        self.says("stretched 1: 0")
        self.says("stretched 2: 0")

    def test_one_is_held(self):
        """a change of weapon: one frame from the image's sprite, the last one's freed, nothing grows"""
        changes = 20 * len(EVERY)
        self.says(f"changes: {changes} freed, {changes} frames with the first, uploads 0")
        self.says("released 0 0")
        self.says("two: holds 2, freed 0")

    def test_from_spare_room_alone(self):
        first = EVERY[0][0]
        self.says(f"room 0: drawn {first}, looked 3 times, asked 0 0 0")
        self.says(f"room 1: drawn {first}, looked 3 times, asked 0 0 0")
        self.says("room 2: drawn 100, looked 1 times, asked 0 0 0")
        self.says("left out: 0")

    def test_a_model_takes_its_room(self):
        self.says(f"model: held 1, gave 1, the others' hold 0, free 1, uploads 0, recording 0, then {EVERY[0][0]}, after the hold 100")

    def test_split_screen_has_none(self):
        self.says(f"two players: held 0, uploads 0, drawn {EVERY[0][0]}, zoomed 0")

    def test_a_map_without_the_list(self):
        self.says("bare: 0 reticles, drawn 0, looked 0 times")


if __name__ == "__main__":
    unittest.main()
