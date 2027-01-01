"""Split screen's shield bar with the health's cells nested under it (tools/n64/hud_shield.py). Pictures with the
outlines of Halo's own, line by line, go through the converter; the program's whole HUD file, built for this computer,
places them as Halo's HUD tag does, for 2, 3 and 4 views at both widths, in 4:3 and WIDESCREEN, at every HUD INSET. On
the pixels: the bar's tail ends on the cells' last row, no cell is outside the bar, a row and a column stay clear, the
fill reaches the new row, and the shield is clear of the grenades' card. The same checks find each fault put in on purpose."""
import itertools
import re
import struct
import subprocess
import tempfile
import unittest
from math import ceil, floor
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from tests.test_n64_hud_cards import SETS, program, windows
from tests.test_n64_hud_split import COMPILER, SOURCE
from tools.n64 import hud, hud_cards, hud_shield

# the left and right columns of Halo's pictures, a line of 480 each: the bar's lines, then the tail's
FRAME = ((12, 99), (11, 101), (11, 102), (11, 102), (11, 103), (12, 103), (12, 104), (12, 104), (13, 105),
         (89, 105), (89, 106), (90, 106), (90, 106), (91, 107), (91, 107), (92, 107))
FILL = ((13, 100), (13, 102), (13, 103), (13, 103), (13, 104), (14, 104), (14, 105),
        (89, 105), (90, 105), (91, 106), (91, 106), (92, 107), (92, 107), (93, 107))
SCREENS = ("-wide", 1.0, 1.0, 1), ("-ws-wide", 1.0, 0.75, 1), ("", 0.5, 1.0, 0), ("-ws", 0.5, 0.75, 0)
BOXES = (0, 34, 122, 65), hud_shield.FILL, hud_shield.CELLS


def frame_picture():
    img = Image.new("RGBA", (128, 32), (255, 255, 255, 0))
    for y, (left, right) in enumerate(FRAME):
        for x in range(left, right + 1):
            line = y in (0, 15) or y == 8 and x <= 90 or x in (left, right)
            img.putpixel((x, y), (255, 255, 255, 255 if line else 34))
    return img


def meters_picture():
    """the fill in its rectangle, its order from 240 at the left to 60 at the tail's end; eight cells in theirs; and
    one player's fill, a plain bar"""
    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    for y, (left, right) in enumerate(FILL):
        for x in range(left, right + 1):
            order = 240 - 180 * (x - 13 - y // 2) // 95
            img.putpixel((hud_shield.FILL[0] + x, 2 + y), (order, order, order, 190))
    # (the cells: 9.3 texels apart, as Halo's; a texel's strength is the part of it that a cell covers)
    for cell in range(8):
        order = 240 - 30 * cell
        for y in range(6):
            left = 8.9 + 9.3 * cell + 0.4 * y
            for x in range(int(left), int(left) + 10):
                inside = [left <= x + (k + 0.5) / 8 < left + 8.4 for k in range(8)]
                rim = [y in (0, 5) or not left + 1.1 <= x + (k + 0.5) / 8 < left + 7.3 for k in range(8)]
                strength = sum(a * (255 if b else 120) for a, b in zip(inside, rim)) // 8
                if strength:
                    img.putpixel((x, 66 + y), (order, order, order, strength))
    img.paste((99, 99, 99, 190), (10, 40, 110, 48))
    return img


def converted(name, longer=True):
    """a set's two sprites as the converter makes them (longer: with the longer bar)"""
    across = SETS[name]
    how = dict(full_width=across > 0.5, squeezed=across in (0.75, 0.375))
    exporter = SimpleNamespace(cache=None)
    return (hud.HudExporter.prepare(exporter, frame_picture(), False, art=("shield frame" if longer else "shape", ()), **how),
            hud.HudExporter.prepare(exporter, meters_picture(), True, art=("shield fill" if longer else "meter", BOXES), **how))


def quads(window, squeeze, scale):
    """the shield's frame, its fill and the cells as Halo's HUD tag places them from the window's upper right corner, for
    the test program"""
    _, top, right, _, middle = window
    out = []
    for image, ((x, y), _, box) in enumerate(hud_shield.PANELS.values()):
        s0, t0, s1, t1 = box or (0, 0, 128, 32)
        x0, y0 = right - x - (s1 - s0), top + y
        across = [(middle + (v - middle) * squeeze) * scale for v in (x0, x0 + s1 - s0)]
        out.append(f"quad {min(image, 1)} {across[0]} {y0 * 0.5} {across[1]} {(y0 + t1 - t0) * 0.5} "
                   f"{s0 * 0.5} {t0 * 0.5} {s1 * 0.5} {t1 * 0.5}")
    return out


def rows_of(pixels, least=1):
    """{a row: its first and last column of at least that strength}"""
    out = {}
    for (x, y), strength in pixels.items():
        if strength >= least:
            left, right = out.get(y, (x, x))
            out[y] = min(left, x), max(right, x)
    return out


def faults(frame, fill, cells):
    """what is wrong with a shield's pixels on the display"""
    lines, inside, cell = rows_of(frame, 128), rows_of(fill), rows_of(cells)
    out = []
    begin = min(left for left, _ in lines.values())
    tail = [y for y in lines if lines[y][0] > begin + 20]
    bar = max(set(lines) - set(tail))
    if max(lines) != max(cell):
        out.append("the tail's end")
    if min(cell) - bar != 2:
        out.append("the row between bar and cells")
    if min(left for left, _ in cell.values()) < begin:
        out.append("a cell outside the bar")
    if any(y in lines and lines[y][0] - right < 2 for y, (_, right) in cell.items()):
        out.append("no column between the last cell and the tail")
    # (between the frame's lines a column may show the ground, no more)
    for y in range(min(lines) + 1, max(lines)):
        if y == bar:
            continue
        if y not in inside or inside[y][0] - lines[y][0] > 3 or lines[y][1] - inside[y][1] > 3:
            out.append(f"no fill on row {y - min(lines)}")
    if max(inside) > max(lines) or any(left < lines[y][0] - 1 or right > lines[y][1] + 1
                                       for y, (left, right) in inside.items() if y in lines):
        out.append("the fill leaves the frame")
    return out


@unittest.skipIf(COMPILER is None, "no C compiler")
class NestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        folder = Path(cls.folder.name)
        cls.program = program(folder, ("-DHALO_N64_PC_EXPANSION",))
        cls.sprites = {(name, longer): converted(name, longer) for name in SETS for longer in (False, True)}
        for longer in False, True:
            for number, name in enumerate(SETS):
                files = [f"{number}{int(longer)}{image:014d}" for image in range(2)]
                (folder / "hud" / f"shield{int(longer)}{name}.list").write_text("#9\n" + "\n".join(files))
                for image, file in enumerate(files):
                    alpha = cls.sprites[name, longer][image].getchannel("A")
                    (folder / "hud" / f"{file}.sprite").write_bytes(struct.pack("=HHHH", *alpha.size, 1, image) + alpha.tobytes())
                # (the second picture as the empty slots of the first)
                (folder / "hud" / f"slots{name}.list").write_text("#9\n" + "\n".join(files) + "=\n")

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def said(self, lines):
        run = subprocess.run([self.program], input="\n".join(lines), cwd=self.folder.name, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout.splitlines()

    def moved(self, screen, views, inset, name="map"):
        """the views' windows as hud.c has them for the shield, on a map with the cards"""
        _, scale, squeeze, full = screen
        given = windows(views, inset, squeeze)
        bounds = [" ".join(map(str, window[:4])) for window in given]
        out = self.said([f"map {name} {views} {squeeze} {scale} {full}", *(f"window {window}" for window in bounds)])[1:]
        self.assertEqual(out[1::2], [f"after {window}" for window in bounds])
        return [(*map(int, line.split()[1:]), w[4]) for line, w in zip(out[::2], given)]

    def test_the_shields_window(self):
        """a line of the display higher with the cards (one top line), and clear of them in a narrow view"""
        for screen, views, inset in self.everywhere():
            for given, (x0, y0, x1, y1, _) in zip(windows(views, inset, screen[2]), self.moved(screen, views, inset)):
                with self.subTest(set=screen[0], views=views, inset=inset):
                    self.assertEqual((x0, y0, y1), (given[0], given[1] - 2, given[3]))
                    narrow = screen[2] == 1 and inset == 20 and given[2] - given[0] < 300
                    self.assertEqual(x1, given[0] + 236 if narrow else given[2])
            # (a map without the cards; one player)
            self.assertEqual(self.moved(screen, views, inset, "old"), windows(views, inset, screen[2]))
        self.assertEqual(self.said(["map map 1 1 1 1", "window 16 12 620 468"])[1:],
                         ["unit 16 12 620 468", "after 16 12 620 468"])

    def test_the_shield_is_clear_of_the_grenades(self):
        for screen, views, inset in self.everywhere():
            name, scale, squeeze, _ = screen
            _, right, start = hud_cards.EDGES[SETS[name]]
            for window, (frame, _, cells) in zip(windows(views, inset, squeeze), self.shown(screen, views, inset)):
                left, top, _, _, middle = window
                anchor = floor((middle + (left + 12 - middle) * squeeze) * scale + 0.5)
                rows = {(top + 1) // 2 - 1 + k: anchor + start + column for k, column in enumerate(right[1])}
                for part in frame, cells:
                    for y, (first, _) in rows_of(part).items():
                        with self.subTest(set=name, views=views, inset=inset, row=y):
                            self.assertGreaterEqual(first - rows.get(y, -99) - 1, 2)

    def shown(self, screen, views, inset, longer=True):
        """the frame's, the fill's and the cells' pixels in each view"""
        name, scale, squeeze, full = screen
        lines = [f"map shield{int(longer)} {views} {squeeze} {scale} {full}"]
        for window in self.moved(screen, views, inset):
            lines += quads(window, squeeze, scale)
        image, parts = None, []
        for line in self.said(lines):
            word, *numbers = line.split()
            if word == "load":
                image = int(numbers[0])
            elif word == "draw":
                x0, y0, x1, y1, s0, t0, s1, t1 = map(float, numbers)
                wide, high = (x1 - x0) / (s1 - s0), (y1 - y0) / (t1 - t0)
                self.assertEqual((wide, high), (1, 1), line)
                texels = self.sprites[name, longer][image].getchannel("A")
                parts.append({(x, y): texels.getpixel((int(s0 + x - x0), int(t0 + y - y0)))
                              for y in range(int(y0), int(y1)) for x in range(int(x0), int(x1))})
        self.assertEqual(len(parts), 3 * views)
        return [parts[k:k + 3] for k in range(0, len(parts), 3)]

    def everywhere(self):
        for screen in SCREENS:
            for views in 2, 3, 4:
                for inset in range(0, 21, 4):
                    yield screen, views, inset

    def test_the_cells_nest_under_the_bar(self):
        for screen, views, inset in self.everywhere():
            for view, (frame, fill, cells) in enumerate(self.shown(screen, views, inset)):
                with self.subTest(set=screen[0], views=views, view=view, inset=inset):
                    self.assertEqual(faults(frame, fill, cells), [])
                    # (4:3: bar and cells begin on one column; WIDESCREEN: the bar up to two columns earlier)
                    begins = [min(left for left, _ in rows_of(part, 128).values()) for part in (frame, cells)]
                    self.assertIn(begins[1] - begins[0], (0,) if screen[2] == 1 else (0, 1, 2))

    def test_a_meter_takes_no_row_of_the_next(self):
        """the fill and the cells at 3D RESOLUTION's displays: seven rows of cells, as at 640 and 320 across -- an eighth
        is the next meter's first in Halo's sheet, a stray line under the cells. (A meter that a map draws at three
        quarters of its size: at 640 and 320 across as before)"""
        table = re.search(r"\} modes\[\] = \{(.*?)\};", (SOURCE / "n64_render.c").read_text(encoding="utf-8"), re.S)[1]
        displays = {(int(w), int(h)) for w, h in re.findall(r"\{(\d+), (\d+), \d, \d\}", table)} | {(320, 240)}
        self.assertEqual(displays, {(640, 480), (512, 480), (640, 240), (520, 240), (480, 240), (320, 240)})
        for width, height in sorted(displays):
            for squeeze, views, size in itertools.product((1.0, 0.75), (1, 4), (1, 0.75)):
                scale, down = width / 640, height / 480
                lines = [f"map shield1 {views} {squeeze} {scale} {int(width == 640)}", f"lines {down}"]
                for quad in quads((0, 0, 640, 480, 320), squeeze, scale)[1:]:
                    _, image, *numbers = quad.split()
                    x0, y0, x1, y1, *texels = map(float, numbers)
                    lines.append(f"meter {image} {x0} {y0 * 2 * down} {x0 + (x1 - x0) * size} "
                                 f"{(y0 + (y1 - y0) * size) * 2 * down} {' '.join(map(str, texels))}")
                drawn = [line.split()[2:] for line in self.said(lines) if line.startswith("blit")]
                rows = ("16", "8") if size == 0.75 and width in (640, 320) else ("15", "7")
                with self.subTest(display=(width, height), squeeze=squeeze, views=views, size=size):
                    self.assertEqual(drawn, [[row, f"{2 * down * size:g}"] for row in rows])

    def test_every_row_of_a_picture_is_drawn_once(self):
        """the frame, the fill and the cells at 3D RESOLUTION's displays, from a line of 480 that is whole at 240 and from
        one that is not: each row of the picture on a row of its own at 240 lines, on two at 480, the same rows of the
        display at every width. (The RDP leaves out a row that a rectangle begins inside of, and counts the texels from
        it: the picture's first row would be lost)"""
        def texels(top, high, scale):
            rows = range(ceil(top), ceil(top + high * scale))
            return rows[0], [min(floor((row - floor(top)) / scale), high - 1) for row in rows]

        for (height, widths), squeeze, views, top in itertools.product(
                ((240, (640, 520, 480, 320)), (480, (640, 512))), (1.0, 0.75), (1, 4), (10, 11, 12)):
            places = set()
            for width in widths:
                scale, down = width / 640, height / 480
                lines = [f"map shield1 {views} {squeeze} {scale} {int(width == 640)}", f"lines {down}"]
                for quad in quads((0, top, 640, 480, 320), squeeze, scale):
                    _, image, *numbers = quad.split()
                    x0, y0, x1, y1, *rest = map(float, numbers)
                    lines.append(f"{'meter' if image == '1' else 'quad'} {image} {x0} {y0 * 2 * down} {x1} {y1 * 2 * down} "
                                 f"{' '.join(map(str, rest))}")
                drawn = []
                for word, *numbers in map(str.split, self.said(lines)):
                    if word == "draw":
                        _, y0, _, y1, _, t0, _, t1 = map(float, numbers)
                        drawn.append(texels(y0, int(t1 - t0), (y1 - y0) / (t1 - t0)))
                    elif word == "blit":
                        drawn.append(texels(float(numbers[0]), int(numbers[1]), float(numbers[2])))
                with self.subTest(display=(width, height), squeeze=squeeze, views=views, top=top):
                    times = height // 240
                    self.assertEqual([rows for _, rows in drawn],
                                     [[row // times for row in range(high * times)] for high in (16, 15, 7)])
                    places.add(tuple(first for first, _ in drawn))
                    self.assertEqual(len(places), 1, places)

    def test_empty_slots_are_on_the_rows_of_their_rounds(self):
        """the pistol's: Halo places the empty ones a line of 480 under its rounds; at 240 lines both begin on one row"""
        for width, squeeze, line in itertools.product((640, 520, 480, 320), (1.0, 0.75), (30, 31, 32, 33)):
            scale = width / 640
            lines = [f"map slots 1 {squeeze} {scale} {int(width == 640)}", "lines 0.5"]
            lines += [f"quad {image} {20 * scale} {y * 0.5} {80 * scale} {y * 0.5 + 8} 0 0 {30 / squeeze} 8"
                      for image, y in enumerate((line, line + 1))]
            tops = [float(said.split()[2]) for said in self.said(lines) if said.startswith("draw")]
            with self.subTest(width=width, squeeze=squeeze, line=line):
                self.assertEqual(tops, [(line + 1) // 2] * 2)

    def test_the_cells_are_as_from_halos_picture(self):
        """the test's picture gives the cells that Halo's does: the first one's column, the columns from one to the next"""
        for name, first, pitch in ("-wide", 5, 10), ("-ws-wide", 7, 7), ("", 3, 5), ("-ws", 1, 4):
            cells = self.sprites[name, False][1].getchannel("A")
            row = [x for x in range(round(88 * SETS[name])) if cells.getpixel((x, 33)) == 255]
            begins = [x for x in row if x - 1 not in row]
            self.assertEqual(begins, [first + pitch * k for k in range(8)], name)

    def test_halos_own_bar_is_a_row_short(self):
        for screen in SCREENS:
            for frame, fill, cells in self.shown(screen, 4, 0, longer=False):
                self.assertIn("the tail's end", faults(frame, fill, cells))

    def test_faults_put_in_on_purpose_are_found(self):
        def moved(part, right, down=0):
            return {(x + right, y + down): a for (x, y), a in part.items()}

        for screen in SCREENS:
            with self.subTest(set=screen[0]):
                frame, fill, cells = self.shown(screen, 4, 0)[0]
                short, short_fill, _ = self.shown(screen, 4, 0, longer=False)[0]
                self.assertIn("the tail's end", faults(short, short_fill, cells))
                top = min(rows_of(frame))
                last = max(rows_of(frame)) - 1 - top
                self.assertIn(f"no fill on row {last}",
                              faults(frame, {(x, y): a for (x, y), a in fill.items() if y - top < last}, cells))
                begins = [min(left for left, _ in rows_of(part, 128).values()) for part in (frame, cells)]
                self.assertIn("a cell outside the bar", faults(frame, fill, moved(cells, begins[0] - begins[1] - 1)))
                self.assertIn("the row between bar and cells", faults(frame, fill, moved(cells, 0, -1)))
                self.assertTrue(any("no column between the last cell and the tail" in faults(frame, fill, moved(cells, k))
                                    for k in range(1, 5)))
                self.assertIn("the fill leaves the frame", faults(frame, moved(fill, 4), cells))


class LongerTest(unittest.TestCase):
    """the sprites alone"""

    def test_a_level_of_the_shield_is_where_it_was(self):
        """the fill order: the same at both ends, falling along every row, and each level at the same part of the bar"""
        for name, across in SETS.items():
            box = round(130 * across), 0, round(252 * across), 16
            before, after = (converted(name, longer)[1].crop(box) for longer in (False, True))
            orders = []
            for sprite in before, after:
                rows = {}
                for y in range(sprite.height):
                    row = [sprite.getpixel((x, y))[0] for x in range(sprite.width) if sprite.getpixel((x, y))[3]]
                    if row:
                        rows[y] = row
                orders.append(rows)
            self.assertEqual(max(orders[1]), max(orders[0]) + 1, name)
            self.assertEqual({max(map(max, rows.values())) for rows in orders}, {max(map(max, orders[0].values()))})
            self.assertEqual({min(map(min, rows.values())) for rows in orders}, {min(map(min, orders[0].values()))})
            for y, row in orders[1].items():
                self.assertEqual(row, sorted(row, reverse=True), (name, y))
            for y, row in orders[0].items():
                wider = len(orders[1][y]) - len(row)
                if len(row) > 50 * across:
                    self.assertEqual(wider, hud_shield.EARLIER[across], (name, y))
                else:
                    self.assertIn(wider, (-1, 0) if across == hud_shield.TIGHT else (0, 1), (name, y))
                for level in range(60, 241, 9):
                    old, new = (sum(v >= level for v in some) / len(some) for some in (row, orders[1][y]))
                    self.assertLessEqual(abs(old - new) * len(row), 2, (name, y, level))

    def test_nothing_else_on_the_pictures_changes(self):
        for name, across in SETS.items():
            frame, meters = (converted(name, longer) for longer in (False, True)), hud_shield.FILL
            (short, one), (long, two) = frame
            left, right = round(meters[0] * across), round(meters[2] * across)
            if across == hud_shield.TIGHT:
                # (the cells a column further left)
                box = 0, 33, 33, 39
                shifted = two.transform(two.size, Image.AFFINE, (1, 0, -1, 0, 1, 0))
                self.assertEqual(one.crop(box).tobytes(), shifted.crop(box).tobytes())
                for sprite in one, two:
                    sprite.paste((0, 0, 0, 0), box)
            for box in (0, 0, left, 128), (right, 0, one.width, 128), (left, 16, right, 128):
                self.assertEqual(one.crop(box).tobytes(), two.crop(box).tobytes(), (name, box))
            # (the frame's upper rows right of its left end, and its rows under the longer tail)
            box = short.width // 4, 0, short.width, 5
            self.assertEqual(short.crop(box).tobytes(), long.crop(box).tobytes(), name)
            self.assertIsNone(long.getchannel("A").crop((0, 9, long.width, 16)).getbbox())


class FindTest(unittest.TestCase):
    """which maps' bars are Halo's"""

    def found(self, *units):
        """find's answer for HUD tags of units, each {a panel: (its place, (its bitmap's index, its image, its
        rectangle), the CRC-32 seen there, its width scale)}"""
        names = [f"{stem} {field}" for stem in hud_shield.PANELS for field in
                 ("anchor offset", "width scale", "height scale", "sequence index",
                  "meter bitmap" if stem.endswith("meter") else "interface bitmap")]
        fields = [(16 * k, SimpleNamespace(name=name)) for k, name in enumerate(names)]
        crcs = {}

        def read(address, size):
            tag, offset = address // 4096 - 1, address % 4096
            name = names[offset // 16]
            stem, field = next((stem, name[len(stem) + 1:]) for stem in hud_shield.PANELS if name.startswith(stem))
            place, drawn, _, scale = units[tag][stem]
            if field == "anchor offset":
                return struct.pack("<2h", *place)
            if field.endswith("scale"):
                return struct.pack("<f", scale if field.startswith("width") else 1)
            if field == "sequence index":
                return struct.pack("<h", 100 * tag + list(hud_shield.PANELS).index(stem))
            return struct.pack("<4I", 0, 0, 0, drawn[0] if drawn else 0xFFFFFFFF)

        def sequence(index):
            return units[index // 100][list(hud_shield.PANELS)[index % 100]][1]

        for unit in units:
            for _, drawn, crc, _ in unit.values():
                if drawn:
                    crcs[drawn[0], drawn[1]] = crc
        bitmaps = {index: SimpleNamespace(index=index, group_name="bitm") for index, _ in crcs}
        exporter = SimpleNamespace(
            map=SimpleNamespace(read=read, tag=bitmaps.get,
                                tags=[SimpleNamespace(group_name="unhi", address=4096 * (k + 1)) for k in range(len(units))]),
            defs=SimpleNamespace(fields=lambda name: fields),
            sequence_images=lambda tag, index: [] if sequence(index)[2] else [sequence(index)[1]],
            sequence_sprite=lambda tag, index: (sequence(index)[1], tuple(v / 256 for v in sequence(index)[2])))
        images = [SimpleNamespace(width=1, height=1, format="", number=number) for number in range(8)]

        def decode(xmap, image, most):
            return SimpleNamespace(size=(256, 256), number=image.number)

        with mock.patch.object(hud_shield, "bitmap_images", lambda xmap, tag, defs: images), \
                mock.patch.object(hud_shield, "decode", decode):
            return hud_shield.find(exporter, lambda image, form, meter: next(
                crc for (_, number), crc in crcs.items() if number == image.number))

    def halos(self):
        return {"shield panel background": ((-7, 1), (5, 1, None), hud_shield.FRAME, 1),
                "shield panel meter": ((0, 0), (6, 0, hud_shield.FILL), hud_shield.METERS, 1),
                "health panel meter": ((29, 11), (6, 0, hud_shield.CELLS), hud_shield.METERS, 1)}

    def one_player(self):
        return {"shield panel background": ((0, 1), (5, 3, None), "48495570", 1),
                "shield panel meter": ((7, 0), (6, 0, (0, 34, 122, 65)), hud_shield.METERS, 1),
                "health panel meter": ((36, 17), (6, 0, (88, 65, 176, 79)), hud_shield.METERS, 1)}

    def test_halos_own(self):
        self.assertEqual(self.found(self.one_player(), self.halos()), {(5, 1): "frame", (6, 0): "fill"})

    def test_a_hud_without_split_screens_bar(self):
        self.assertEqual(self.found(self.one_player()), {})
        nothing = {stem: ((0, 0), None, "", 1) for stem in hud_shield.PANELS}
        self.assertEqual(self.found(nothing), {})

    def test_no_scale_is_a_scale_of_one(self):
        """as the cards' (hud_panels.py) and the sprites' (hud.py drawn_scales)"""
        own = {stem: (place, drawn, crc, 0) for stem, (place, drawn, crc, _) in self.halos().items()}
        self.assertEqual(self.found(self.one_player(), own), {(5, 1): "frame", (6, 0): "fill"})

    def test_an_authors_own_is_left_alone(self):
        for stem, (place, drawn, crc, scale) in self.halos().items():
            other = (drawn[0], drawn[1], (0, 0, 130, 34)) if drawn[2] else (9, 6, None)
            for change in (((place[0] + 1, place[1]), drawn, crc, scale), (place, drawn, crc, 0.5), (place, None, crc, scale),
                           (place, (drawn[0] + 5, 7, drawn[2]), "12345678", scale), (place, other, crc if drawn[2] else "0", 1)):
                unit = self.halos()
                unit[stem] = change
                with self.subTest(stem, change=change):
                    self.assertEqual(self.found(self.one_player(), unit), {})
                    # (also beside a second unit that has Halo's)
                    self.assertEqual(self.found(self.halos(), unit), {})


if __name__ == "__main__":
    unittest.main()
