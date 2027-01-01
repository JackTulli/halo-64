"""Split screen's ammunition and grenade cards (tools/n64/hud_cards.py, port/n64/src/n64_hud.c n64_hud_card_draw): on
every row that is drawn, at least one column stays clear between two digits, between a digit and a sign (the battery,
the cross, the needles' or shells' round, the grenades), and between either and the card's frame. The program's whole
HUD file, built for this computer as each cartridge builds it, draws every line with every digit from the converter's
own sprite and lists, for 2, 3 and 4 views at both widths, in 4:3 and WIDESCREEN, at the smallest and the largest HUD
INSET; the pixels are looked at here. Any strength of a texel counts as drawn. The widths of the clear columns are
pinned too, so that a digit or a sign moved by one column fails."""
import re
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_n64_hud_split import BUILDS, CHECKS, COMPILER, LIBDRAGON, ROOT, SOURCE
from tools.n64 import hud_cards

SETS = {"-wide": 1.0, "-ws-wide": 0.75, "": 0.5, "-ws": 0.375}
# what each card's line shows: (the part, a count's digits)
LINES = {"rounds": (("loaded", 2), ("times", 0), ("magazines", 2)), "charge": (("charge", 3), ("battery", 0)),
         "fuel": (("charge", 3), ("fuel", 0)), "frags": (("frag", 0), ("count", 1)), "plasmas": (("plasma", 0), ("count", 1))}
GRENADES = "frags", "plasmas"
# the fewest clear columns on any row, whatever the digits, set by set: from the
# frame to the first thing, between each two after it, from the last to the frame
CLEAR = {
    "-wide": {"rounds": (1, 3, 7, 6, 3, 1), "charge": (1, 3, 3, 2, 2), "fuel": (1, 3, 3, 6, 8),
              "frags": (7, 5, 2), "plasmas": (2, 3, 2)},
    "-ws-wide": {"rounds": (1, 2, 4, 5, 2, 1), "charge": (1, 2, 2, 2, 1), "fuel": (1, 2, 2, 4, 6),
                 "frags": (5, 3, 2), "plasmas": (2, 2, 2)},
    "": {"rounds": (1, 1, 2, 3, 1, 1), "charge": (1, 1, 1, 2, 2), "fuel": (1, 1, 1, 3, 3),
         "frags": (3, 2, 1), "plasmas": (2, 2, 1)},
    "-ws": {"rounds": (1, 1, 1, 1, 1, 1), "charge": (1, 1, 1, 1, 1), "fuel": (1, 1, 1, 1, 2),
            "frags": (1, 2, 1), "plasmas": (1, 2, 1)},
}

PROGRAM = r"""
#include "libdragon.h"
static unsigned last_prim;
#undef rdpq_set_prim_color
#define rdpq_set_prim_color(c) (last_prim = (c))
#include "n64_hud.c"
#undef fopen
static float squeeze = 1.f, across = 1.f, down = .5f;
static int number_loaded;
unsigned long n64_heap_free(void) { return 1 << 20; }
unsigned long n64_heap_free_held(void) { return 1 << 20; }
int n64_heap_has(unsigned long size) { return 1; }
int n64_heap_has_held(unsigned long size) { return 1; }
int n64_heap_has_pieces(unsigned long first, int count, unsigned long each) { return 1; }
FILE *cartridge_open(const char *path) { return fopen(path + strlen("rom:/"), "rb"); }
void *asset_loadf_into(FILE *file, int *size, void *buffer, int *buffer_size)
{
	int fits = buffer && *buffer_size >= *size;

	*buffer_size = *size;
	return fits && fread(buffer, 1, *size, file) == (size_t)*size ? buffer : NULL;
}
void *memalign(size_t alignment, size_t size) { return malloc(size); }
int n64_render_is_blank(void) { return 0; }
rspq_block_t *rspq_block_end(void) { return calloc(1, sizeof(rspq_block_t)); }
void rspq_block_run(rspq_block_t *block) {}
sprite_t *sprite_load_buf(void *buffer, int size) { return buffer; }
sprite_t *sprite_load(const char *path)
{
	FILE *file = cartridge_open(path);
	sprite_t *sprite = calloc(1, 1 << 16);

	fread(sprite, 1, 1 << 16, file);
	fclose(file);
	return sprite;
}
void sprite_free(sprite_t *sprite) {}
void rdpq_tex_upload_sub(int tile, const surface_t *s, const void *parms, int s0, int t0, int s1, int t1)
{
	number_loaded = ((sprite_t *)((char *)s->buffer - offsetof(sprite_t, texels)))->number;
	printf("load %d %d %d %d %d\n", number_loaded, s0, t0, s1, t1);
}
void rdpq_tex_upload(int tile, const surface_t *s, const void *parms) {}
void rdpq_tex_blit(const surface_t *s, float x, float y, const rdpq_blitparms_t *p)
{
	printf("blit %g %d %g\n", y, p->height, p->scale_y);
}
void rdpq_texture_rectangle_scaled(int tile, float x0, float y0, float x1, float y1, float s0, float t0, float s1, float t1)
{
	printf("draw %g %g %g %g %g %g %g %g\n", x0, y0, x1, y1, s0, t0, s1, t1);
}
float n64_render_hud_squeeze(void) { return squeeze; }
float n64_render_layout_scale_x(void) { return across; }
float n64_render_layout_scale_y(void) { return down; }
volatile int n64_profile_zone;
int n64_read_numbers(const char *text, int *numbers, int max)
{
	return sscanf(text, "%d %d %d %d %d %d", numbers, numbers + 1, numbers + 2, numbers + 3, numbers + 4, numbers + 5);
}
static struct { struct { struct { short y0, x0, y1, x1; } window_bounds; } camera; } render;
static void window(const char *what)
{
	printf("%s %d %d %d %d\n", what, render.camera.window_bounds.x0, render.camera.window_bounds.y0,
		render.camera.window_bounds.x1, render.camera.window_bounds.y1);
}
static void hud_render_unit_interface(int player) { window("unit"); }
/* (hud.c hud_draw_screen: the shield and the health) */
static void unit_interface(int player)
{
	UNIT_INTERFACE
}
/* lines in: "map <name> <views> <squeeze> <pixels across for a unit> <full width>",
"lines <pixels down for a unit>", "at <the anchor's x> <y>",
"part <image> <its place in its tag> <digit's place> <digit>", "color <argb>", "drawn" (the last thing's colour and alpha),
"window <a view's left, top, right, bottom>", "early <image>" (asked for early, then as a nav point's distance is),
"quad <image> <its left, top, right, bottom in pixels> <the same in the half-size set's texels>", "meter" as quad */
int main(void)
{
	char what[16], name[32];
	float left = 0, top = 0;
	unsigned long color = 0xFFFFFFFF;

	n64_hud_reserve();
	while (scanf("%15s", what) == 1)
	{
		int views, full, image, x, y, place, digit, card;

		if (!strcmp(what, "map"))
		{
			scanf("%31s %d %f %f %d", name, &views, &squeeze, &across, &full);
			n64_hud_set_map("none"), n64_hud_set_map(name);
			n64_hud_set_view_count(views);
			n64_hud_set_wide(full, 1 << 20);
			printf("map %d cards %d\n", hud.name_count, n64_hud_cards_width() != 0);
		}
		else if (!strcmp(what, "lines"))
			scanf("%f", &down);
		else if (!strcmp(what, "at"))
			scanf("%f %f", &left, &top);
		else if (!strcmp(what, "window"))
		{
			scanf("%d %d %d %d", &x, &y, &place, &digit);
			render.camera.window_bounds.x0 = x, render.camera.window_bounds.y0 = y;
			render.camera.window_bounds.x1 = place, render.camera.window_bounds.y1 = digit;
			unit_interface(0), window("after");
		}
		else if (!strcmp(what, "early"))
		{
			short sprite;

			scanf("%d", &image);
			n64_hud_ensure_sprite(image);
			printf("early %d %d\n", hud.sprites[image] != NULL, hud.card_sprite > 0 && hud.sprites[hud.card_sprite] != NULL);
			sprite = n64_hud_sprite_at(image, 0, 0, 0);
			n64_hud_ensure_sprites_patient(&sprite, 1);
			printf("distance %d %d\n", sprite, hud.sprites[image] != NULL);
		}
		else if (!strcmp(what, "color"))
			scanf("%lx", &color);
		else if (!strcmp(what, "drawn"))
			printf("drawn %08x\n", last_prim);
		else if (!strcmp(what, "quad") || !strcmp(what, "meter"))
		{
			struct n64_hud_quad in = {0};
			float x[2], y[2], s[2], t[2];

			scanf("%d %f %f %f %f %f %f %f %f", &image, x, y, x + 1, y + 1, s, t, s + 1, t + 1);
			in.sprite = image, in.color = color, in.meter = *what == 'm';
			in.minimum_color = in.maximum_color = in.tint_color = in.background_color = 0xFF2896FF;
			for (int i = 0; i < 4; i++)
				in.x[i] = x[i == 1 || i == 2], in.s[i] = s[i == 1 || i == 2], in.y[i] = y[i > 1], in.t[i] = t[i > 1];
			n64_hud_quad(&in);
		}
		else
		{
			scanf("%d %d %d %d %d", &image, &x, &y, &place, &digit);
			card = n64_hud_card(image, x, y);
			printf("part %d\n", card && n64_hud_card_draw(card, left, top, place, digit, color));
		}
	}
	return 0;
}
"""
IMAGES = {name: number for number, name in enumerate(
    ("panel", "frame", "grenades' panel", "grenades' frame", "times", "battery", "frag", "plasma", "digits"))}
SHEET = len(IMAGES)


def image_of(part):
    """the image that a part stands for: Halo draws the cross and the round of a fuel counter as one with the cross"""
    return IMAGES["digits" if part in hud_cards.COUNTS else "times" if part == "fuel" else part]


def cards():
    return {part: image_of(part) for part in (*hud_cards.COUNTS, *hud_cards.SIGNS, *hud_cards.FACES)}


def program(folder, flags):
    """the test program built in folder, its cartridge: Path"""
    (folder / "libdragon.h").write_text(LIBDRAGON)
    (folder / "malloc.h").write_text("#include <stdlib.h>\nvoid *memalign(size_t alignment, size_t size);\n")
    (folder / "n64_debug_flags.h").write_text((ROOT / "port/n64/include/n64_debug_flags.h").read_text(encoding="utf-8"))
    screen = (ROOT / "source/interface/hud.c").read_text(encoding="utf-8")
    unit = re.search(r"\tif \(n64_hud_cards_width\(\)\)\n.*?\n\t+hud_render_unit_interface\(player\);\n(?=\t+hud_render_nav)",
                     screen, re.S)
    (folder / "cards.c").write_text(PROGRAM.replace("UNIT_INTERFACE", unit[0].replace("#endif\n", "")))
    # (the rest of the program: what the HUD's file calls there answers 0, what it reads there is 0)
    hud_file = (SOURCE / "n64_hud.c").read_text(encoding="utf-8")
    (folder / "others.c").write_text("".join(
        f"__attribute__((weak)) long {name}{'() { return 0; }' if f'{name}(' in hud_file else '[64];'}\n"
        for name in sorted(set(re.findall(r"\bn64_\w+", hud_file)))))
    build = [COMPILER, "-std=gnu11", "-O1", "-w", *flags, "-I", folder, "-I", SOURCE, "-o", folder / "cards",
             folder / "cards.c", folder / "others.c", "-lm"]
    if subprocess.run([*build, *CHECKS], capture_output=True).returncode:
        subprocess.run(build, check=True)
    hud = folder / "hud"
    hud.mkdir()
    for number, (name, across) in enumerate(SETS.items()):
        sheet, places = hud_cards.sheet(across)
        files = [f"{number}{image:015d}" for image in range(SHEET + 1)]
        made = hud_cards.lines(cards(), across, places, lambda image: image)
        rest = "#9\n" + "".join(f"{file}\n" for file in files[:-1]) + files[-1] + "<\n"
        (hud / f"map{name}.list").write_text(made + rest)
        # (a map converted before: -1 in a panel's line)
        was = [re.sub(" 0$", " -1", line) if line.split()[0] in (f"#<{IMAGES['panel']}", f"#<{IMAGES["grenades' panel"]}") else line
               for line in made.splitlines()]
        (hud / f"was{name}.list").write_text("\n".join(was) + "\n" + rest)
        (hud / f"old{name}.list").write_text("#9\n" + "".join(f"{file}\n" for file in files))
        for file in files:
            size = sheet.size if file is files[-1] else (8, 8)
            texels = sheet.getchannel("A").tobytes() if file is files[-1] else bytes(64)
            (hud / f"{file}.sprite").write_bytes(struct.pack("=HHHH", *size, 1, SHEET if file is files[-1] else 0) + texels)
    return folder / "cards"


def windows(views, inset=0, squeeze=1.0):
    """the views' HUD windows (left, top, right, bottom) in Halo's units, and the views' middles: main.c
    compute_window_bounds in the frame of n64_render_game.c (16, 12, 624, 468), HUD INSET's pixels in from every side,
    and in WIDESCREEN as much wider as the picture is squeezed (widen_hud_window)"""
    whole, left, right, upper, lower = (16, 620, 320), (16, 316, 160), (324, 624, 480), (12, 236), (244, 468)
    out = []
    for (x0, x1, middle), (y0, y1) in {2: ((whole, upper), (whole, lower)), 3: ((whole, upper), (left, lower), (right, lower)),
                                       4: ((left, upper), (right, upper), (left, lower), (right, lower))}[views]:
        x0, x1 = (int(middle + (x - middle) / squeeze) for x in (x0 + 2 * inset, x1 - 2 * inset))
        out.append((x0, y0 + 2 * inset, x1, y1 - 2 * inset, middle))
    return out


def scene(line, digits):
    """the program's input for a card and what is on it. What is no count comes with a digit too, as in the game: the one
    drawn last, a nav point's distance's in the view before"""
    grenades = line in GRENADES
    faces = ("grenades' panel", "grenades' frame") if grenades else ("panel", "frame")
    out = [f"part {image_of(face)} -1 -1 3 6" for face in faces]
    for part, count in LINES[line]:
        at = (hud_cards.COUNTS.get(part) or hud_cards.SIGNS.get(part))[0]
        for place in range(max(count, 1)):
            out.append(f"part {image_of(part)} {at[0]} {at[1]} " + (f"{place} {digits}" if count else "3 6"))
    return out


def drawn(output, texels):
    """the parts' pixels: for each part of the program's output, {(x, y): strength}"""
    parts = []
    for line in output:
        if not line.startswith("draw"):
            continue
        x0, y0, x1, y1, s0, t0, s1, t1 = map(float, line.split()[1:])
        assert all(v == int(v) for v in (x0, y0, x1, y1)), line
        wide, high = (x1 - x0) / (s1 - s0), (y1 - y0) / (t1 - t0)
        parts.append({(x, y): texels.getpixel((int(s0 + (x - x0) / wide), int(t0 + (y - y0) / high)))
                      for y in range(int(y0), int(y1)) for x in range(int(x0), int(x1))})
    return parts


def clear(parts):
    """the fewest clear columns on a row, (from the frame to the first thing, between each two, from the last to the
    frame); -1 or less: two meet. parts: the panel's, the frame's and the things' pixels, left to right"""
    _, frame, *things = parts
    rows = [{} for _ in things]
    for row, thing in zip(rows, things):
        for (x, y), strength in thing.items():
            if strength:
                left, right = row.get(y, (x, x))
                row[y] = min(left, x), max(right, x)
    ink = {}
    for (x, y), strength in frame.items():
        if strength:
            ink.setdefault(y, []).append(x)
    # (the frame's top and bottom rows are lines from side to side)
    sides = {y: (min(xs), max(xs)) for y, xs in ink.items()}
    # (a slanting line's neighbour on a row: also a side's second, half strong texel)
    inner = {y: (max(x for x in xs if x < sum(sides[y]) / 2), min(x for x in xs if x > sum(sides[y]) / 2))
             for y, xs in ink.items()}
    gaps = [min(row[y][0] - inner[y][0] - 1 for y in row) for row in rows[:1]]
    for before, after in zip(rows, rows[1:]):
        gaps.append(min((after[y][0] - before[y][1] - 1 for y in after if y in before), default=99))
    gaps.append(min(inner[y][1] - right - 1 for row in rows for y, (_, right) in row.items()))
    top, low = min(sides), max(sides)
    ys = [y for row in rows for y in row]
    return tuple(gaps), (min(ys) - top - 1, low - max(ys) - 1)


def fewest(found):
    """the fewest clear columns of several cards (clear)"""
    return tuple(min(gaps) for gaps in zip(*found))


@unittest.skipIf(COMPILER is None, "no C compiler")
class CardsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.programs = {}
        for name, flags in BUILDS.items():
            folder = Path(cls.folder.name) / name.replace(" ", "")
            folder.mkdir()
            cls.programs[name] = program(folder, flags)
        cls.texels = {name: hud_cards.sheet(across)[0].getchannel("A") for name, across in SETS.items()}

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def said(self, lines, build="PC Expansion"):
        run = subprocess.run([self.programs[build]], input="\n".join(lines), cwd=self.programs[build].parent,
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout.splitlines()

    def screens(self):
        """each display: (its set, the pixels across for a unit, the squeeze, whether it has the full width)"""
        return ("-wide", 1.0, 1.0, 1), ("-ws-wide", 1.0, 0.75, 1), ("", 0.5, 1.0, 0), ("-ws", 0.5, 0.75, 0)

    def shown(self, name, scale, squeeze, full, views, inset, build="PC Expansion", texels=None, down=0.5):
        """what the program draws in every view, for every line with every digit: {line: [the parts' pixels]}"""
        lines, order = [f"lines {down}", f"map map {views} {squeeze} {scale} {full}"], []
        for left, top, _, _, middle in windows(views, inset, squeeze):
            lines.append(f"at {(middle + (left + 12 - middle) * squeeze) * scale} {(top + 1) * down}")
            for line in LINES:
                for digit in range(10):
                    lines += scene(line, digit)
                    order.append((line, left, top, middle))
        said = self.said(lines, build)
        self.assertEqual(said[0], f"map {SHEET + 1} cards 1")
        self.assertNotIn("part 0", said)
        parts, out = drawn(said, texels or self.texels[name]), []
        for line, *view in order:
            count = 2 + sum(max(count, 1) for _, count in LINES[line])
            out.append((line, view, parts[:count]))
            parts = parts[count:]
        self.assertEqual(parts, [])
        return out, said

    def test_a_column_stays_clear_on_every_row(self):
        for build in BUILDS:
            for name, scale, squeeze, full in self.screens():
                for views in 2, 3, 4:
                    for inset in 0, 4, 20:
                        found, said = self.shown(name, scale, squeeze, full, views, inset, build)
                        for line in LINES:
                            with self.subTest(build, set=name, views=views, inset=inset, line=line):
                                gaps = [clear(parts) for shown, _, parts in found if shown == line]
                                self.assertGreaterEqual(min(fewest(across for across, _ in gaps)), 1)
                                self.assertEqual(fewest(across for across, _ in gaps), CLEAR[name][line])
                                # (and a row above and below)
                                self.assertEqual(fewest(rows for _, rows in gaps), (1, 1))

    def test_the_displays_between(self):
        """3D RESOLUTION's 512, 520 and 480 across, where a texel is 1.6, 1.625 or 1.5 pixels, and 480 lines"""
        for name, squeeze in ("", 1.0), ("-ws", 0.75):
            for scale in 0.8, 0.8125, 0.75:
                for down in 0.5, 1:
                    found, _ = self.shown(name, scale, squeeze, 0, 4, 0, down=down)
                    for line in LINES:
                        with self.subTest(set=name, scale=scale, down=down, line=line):
                            gaps = [clear(parts) for shown, _, parts in found if shown == line]
                            self.assertGreaterEqual(min(fewest(across for across, _ in gaps)), 1)
                            # (at 480 lines a row is two, the frame's own second one counted)
                            self.assertEqual(fewest(rows for _, rows in gaps), (1, 1) if down == 0.5 else (3, 3))
                            # (as wide as Halo's: test_nothing_leaves_its_view)
                            for shown, (left, _, middle), parts in found:
                                right = max(x for part in parts for x, _ in part)
                                self.assertLess(right, (middle + (left + 122 - middle) * squeeze) * scale + 3)

    def test_two_digits_side_by_side(self):
        """each digit beside each other one: hud_cards.py's own drawings, a count's pitch apart"""
        for name, across in SETS.items():
            pitch = hud_cards.PLACES[across]["pitch"]
            for left in range(10):
                for right in range(10):
                    rows = zip(hud_cards.digit(across, left), hud_cards.digit(across, right))
                    gap = min(pitch + min(x for x, a in enumerate(second) if a) - max(x for x, a in enumerate(first) if a) - 1
                              for first, second in rows)
                    self.assertGreaterEqual(gap, 1, (name, left, right))

    def test_a_part_moved_by_one_column_is_seen(self):
        """the check itself: each digit and each sign a column to the left and to the right"""
        for name, scale, squeeze, full in self.screens():
            found, _ = self.shown(name, scale, squeeze, full, 4, 0)
            for line in LINES:
                cards = [parts for shown, view, parts in found if shown == line][:10]
                for thing in range(2, len(cards[0])):
                    for step in -1, 1:
                        moved = [[{(x + step * (i == thing), y): a for (x, y), a in part.items()}
                                  for i, part in enumerate(parts)] for parts in cards]
                        with self.subTest(set=name, line=line, thing=thing, step=step):
                            self.assertNotEqual(fewest(clear(parts)[0] for parts in moved), CLEAR[name][line])

    def test_nothing_leaves_its_view(self):
        """the cards at the smallest inset, about as wide as Halo's; a clear column between the two"""
        for name, scale, squeeze, full in self.screens():
            for views in 2, 3, 4:
                found, _ = self.shown(name, scale, squeeze, full, views, 0)
                for line, (left, top, middle), parts in found:
                    xs, ys = zip(*(at for part in parts for at, strength in part.items() if strength))
                    self.assertGreaterEqual(min(xs), (middle + (left - middle) * squeeze) * scale)
                    # (Halo's grenades' picture is 40 units wide at 82; the slant of two rows more)
                    self.assertLess(max(xs), (middle + (left + 122 - middle) * squeeze) * scale + 2)
                    self.assertGreaterEqual(min(ys), top * 0.5)
                    self.assertEqual(max(ys) - min(ys) + 1, hud_cards.ROWS)
                guns = next(parts[1] for line, _, parts in found if line == "rounds")
                grenades = next(parts[1] for line, _, parts in found if line == "frags")
                rows = {y for _, y in guns}
                self.assertEqual(rows, {y for _, y in grenades})
                for y in rows:
                    self.assertGreaterEqual(min(x for x, row in grenades if row == y and grenades[x, y]) -
                                            max(x for x, row in guns if row == y and guns[x, y]), 2, (name, y))

    def test_one_load_draws_a_whole_card(self):
        for name, scale, squeeze, full in self.screens():
            _, said = self.shown(name, scale, squeeze, full, 4, 0)
            wide, high = self.texels[name].size
            self.assertEqual([line for line in said if line.startswith("load")], [f"load {SHEET} 0 0 {wide} {high}"])
            self.assertLessEqual(wide * high, 4096)
            self.assertEqual(wide % 8, 0)

    def test_one_view_and_maps_without_the_cards_keep_halos_own(self):
        halos = scene("rounds", 8)
        for build in BUILDS:
            for screen in (["map map 1 1 1 1"], ["map old 4 1 1 1"], ["map old 2 1 .5 0"],
                           ["map map 4 1 1 1", "map old 4 1 1 1"]):
                said = self.said([*screen, "at 60 18", *halos], build)
                self.assertEqual(said[len(screen) - 1:], [f"map {SHEET + 1} cards 0"] + ["part 0"] * len(halos), screen)

    def test_the_distances_digits(self):
        """the counts ask for the cards' sprite alone; the distance under an objective's arrow is drawn from Halo's digits,
        and asks for them early too"""
        digits = IMAGES["digits"]
        said = self.said(["map map 4 1 1 1", f"early {digits}"])
        self.assertEqual(said[1:], ["early 0 1", f"distance {digits} 1"])
        # (one view, a map without the cards: the counts' digits are Halo's)
        for screen in "map map 1 1 1 1", "map old 4 1 1 1":
            self.assertEqual(self.said([screen, f"early {digits}"])[1:], ["early 1 0", f"distance {digits} 1"])
        # (the game's request: the digits after the arrows)
        game = (ROOT / "source/game/game_engine.c").read_text(encoding="utf-8")
        request = game[game.index("void game_engine_n64_load_nav_points_first("):]
        places = [request.index(what) for what in ("= hud_nav_point_n64_sprites(", "= hud_draw_n64_digits_sprite();",
                                                   ".sprites[asks[local_player_index & 3].count++] = digits;",
                                                   "n64_hud_ensure_sprites_patient(asks")]
        self.assertEqual(places, sorted(places))

    def test_other_places_are_not_the_cards(self):
        """the same image at another place in a tag (a third count of an author's) is drawn as Halo draws it"""
        said = self.said(["map map 2 1 1 1", "at 60 18", f"part {IMAGES['digits']} 300 40 0 3",
                          f"part {IMAGES['times']} 36 5 0 0", f"part {SHEET} -1 -1 0 0"])
        self.assertEqual(said[1:], ["part 0"] * 3)

    def test_the_panels_colour(self):
        """a card's panel has the colour of Halo's own (its HUD tags' blue, orange and red, 220 or 200 of 255 strong), as
        the same image drawn as an ordinary quad has; and the strength of Halo's picture (191 to 136 of 255)"""
        for colour in "dc2896ff", "c82896ff", "dcff552b", "c8ff0000":
            for image in IMAGES["panel"], IMAGES["grenades' panel"]:
                said = self.said(["map map 2 1 1 1", "at 60 18", f"color {colour}", f"part {image} -1 -1 0 0", "drawn",
                                  f"quad {image} 0 0 64 16 0 0 64 16", "drawn"])
                card, quad = (line for line in said if line.startswith("drawn"))
                with self.subTest(colour, image=image):
                    self.assertIn("part 1", said)
                    self.assertEqual(card, quad)
                    self.assertEqual(card[-2:], colour[:2])
        for name, across in SETS.items():
            for grenades in range(2):
                rows = hud_cards.face(across, grenades, False)
                inside = [max(row) for row in rows[1:-1]]
                with self.subTest(name, grenades=grenades):
                    self.assertEqual(inside, sorted(inside, reverse=True))
                    self.assertTrue(180 <= inside[0] <= 191 and 136 <= inside[-1] <= 145, inside)

    def test_a_map_converted_before(self):
        """its lists have -1 in the panels' lines: every part at the same place as with 0, whatever digit came before"""
        for _, scale, squeeze, full in self.screens():
            said = [self.said([f"map {name} 4 {squeeze} {scale} {full}", "at 60 18", *scene("rounds", 8), *scene("frags", 3)])
                    for name in ("map", "was")]
            self.assertEqual(*said)
            self.assertNotIn("part 0", said[0])

    def test_the_lists_lines_fit_the_programs(self):
        for across in SETS.values():
            _, places = hud_cards.sheet(across)
            lines = hud_cards.lines(cards(), across, places, lambda image: 255 - image).splitlines()
            self.assertEqual(len(lines), 13)
            most = re.search(r"#define MAXIMUM_CARD_PARTS (\d+)", (SOURCE / "n64_hud.c").read_text(encoding="utf-8"))
            self.assertLessEqual(len(lines), int(most[1]))
            self.assertLess(max(map(len, lines)), 63)
            for line in lines:
                image, x, y, s, t, w, h, left, top, pitch = map(int, line[2:].split())
                self.assertTrue(0 <= s <= 255 and 0 <= t <= 255 and 0 < w <= 255 and 0 < h <= 255 and s + w <= 255, line)
                self.assertTrue(all(-128 <= v <= 127 for v in (left, top, pitch)), line)


class FindTest(unittest.TestCase):
    """which maps have the cards: those whose HUD has in split screen Halo's own counts and signs alone"""
    DIGITS = ("numbers", 0)

    def tags(self):
        def gun(*parts):
            out = [(0, "face", at, hud_cards.SPLIT, 0, own[0], ("backs", name))
                   for name, (at, *own) in hud_cards.FACES.items() if not name.startswith("grenades")]
            for part, state in parts:
                known, kind = (hud_cards.COUNTS, "count") if part in hud_cards.COUNTS else (hud_cards.SIGNS, "sign")
                at, what = known[part]
                image = None if kind == "count" else ("signs", "times" if part == "fuel" else part)
                out.append((0, kind, at, hud_cards.SPLIT, state, what, image))
            # (what one player sees is not looked at)
            return out + [(0, "count", (200, 60), hud_cards.ONE, 9, 4, None)]

        at, what = hud_cards.COUNTS["count"]
        grenade = [(0, "face", own[0], hud_cards.ANY, 0, own[1], ("backs", name))
                   for name, own in hud_cards.FACES.items() if name.startswith("grenades")]
        grenade.append((0, "count", at, hud_cards.ANY, 0, what, None))
        frag, plasma = ([(0, "sign", at, hud_cards.ANY, 0, picture, ("signs", name))] + grenade
                        for name, (at, picture) in hud_cards.SIGNS.items() if name in hud_cards.GRENADES)
        return [gun(("loaded", 1), ("times", 0), ("magazines", 0)), gun(("charge", 1), ("battery", 1)),
                gun(("charge", 0), ("fuel", 0)), frag, plasma, []]

    def test_halos_own(self):
        found = hud_cards.find(self.tags(), self.DIGITS)
        self.assertEqual(set(found), {*hud_cards.COUNTS, *hud_cards.SIGNS, *hud_cards.FACES})
        self.assertEqual({found[part] for part in hud_cards.COUNTS}, {self.DIGITS})
        self.assertEqual(found["times"], found["fuel"])

    def test_a_count_for_one_player_beside_a_sign_for_every_view(self):
        """the PC maps' fuel: split screen shows that count too (hud_weapon.c weapon_hud_element_shown)"""
        at, what = hud_cards.COUNTS["charge"]
        sign = (0, "sign", *hud_cards.SIGNS["fuel"], ("signs", "times"))
        tag = [(0, "sign", sign[2], hud_cards.ANY, 3, sign[3], sign[4]), (0, "count", at, hud_cards.ONE, 3, what, None)]
        tag += [e for e in self.tags()[0] if e[1] == "face"]
        self.assertEqual(set(hud_cards.find([tag], self.DIGITS)), {"charge", "fuel", "panel", "frame"})
        tag[1] = (0, "count", at, hud_cards.ONE, 4, what, None)
        self.assertEqual(set(hud_cards.find([tag], self.DIGITS)), {"fuel", "panel", "frame"})

    def test_an_authors_own_hud_is_left_alone(self):
        own = ("own", 0)
        for name, element in {
                "a count at another place": (0, "count", (30, 3), hud_cards.SPLIT, 0, 2, None),
                "more digits": (0, "count", (25, 3), hud_cards.SPLIT, 0, 3, None),
                "another corner": (1, "count", (25, 3), hud_cards.SPLIT, 0, 2, None),
                "a sign of its own": (0, "sign", (36, 4), hud_cards.ANY, 0, "12345678", own),
                "Halo's battery at another place": (0, "sign", (60, 2), hud_cards.SPLIT, 0, "8fab6dd9", own),
                "Halo's panel at another place": (0, "face", (12, 9), hud_cards.SPLIT, 0, "2ed2b116", own),
                "a second image like Halo's": (0, "sign", (36, 4), hud_cards.SPLIT, 0, "7588d813", own)}.items():
            for tag in range(6):
                tags = self.tags()
                tags[tag].append(element)
                self.assertEqual(hud_cards.find(tags, self.DIGITS), {}, name)
        self.assertEqual(hud_cards.find(self.tags(), None), {})
        # (a card's panel or frame that is the author's, that is drawn small, "" (hud_panels.find picture), or that is gone)
        for name, (at, *pictures) in hud_cards.FACES.items():
            for what in "12345678", "", None:
                tags = [[e if e[1] != "face" or e[2] != at or e[5] not in pictures else what is not None and (*e[:5], what, own)
                         for e in tag] for tag in self.tags()]
                self.assertEqual(hud_cards.find([[e for e in tag if e] for tag in tags], self.DIGITS), {}, (name, what))
        # (a picture that is no panel of Halo's cards does not matter)
        tags = self.tags()
        tags[0].append((0, "face", (0, 0), hud_cards.SPLIT, 0, "12345678", own))
        self.assertTrue(hud_cards.find(tags, self.DIGITS))


if __name__ == "__main__":
    unittest.main()
