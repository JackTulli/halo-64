"""The displays on the first-person weapons (tools/n64/displays.py), the glass
they lie on (tools/n64/models.py lit_grey) and the glows (port/n64/src/
n64_weapon_details.c)"""

import itertools
import math
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import types
import unittest
import zlib
from pathlib import Path
from unittest import mock

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.n64 import displays, models, prune  # noqa: E402


def texels(data, row, width=16, rows=1):
    """a column's I4 rows as lists"""
    out = []
    for r in range(row, row + rows):
        line = data[r * 8:r * 8 + 8]
        out.append([v for byte in line for v in (byte >> 4, byte & 15)][:width])
    return out


def picture(data, cell):
    """a cell's texels (of an upright form)"""
    s, t, width, height = cell
    return [row[s:s + width] for row in texels(data, 2 * t, rows=height)]


class DisplayTests(unittest.TestCase):
    def setUp(self):
        blank = Image.new("L", (64, 64), 0)
        digits = []
        for d in range(10):
            image = blank.copy()
            image.paste(40 + 20 * d, (16, 8, 48, 56))
            digits.append(image)
        self.small, self.large = displays.rifle_pictures(digits, [blank] * 8, blank)

    def test_records(self):
        self.assertEqual((displays.DISPLAY.size, displays.RIFLE.size, displays.SNIPER.size, displays.CELL.size,
                          displays.TILE.size, displays.MOTION.size), (20, 464, 376, 4, 8, 20))
        self.assertEqual(displays.GAUGE.size, 48)
        source = (ROOT / "port/n64/src/n64_weapon_details.c").read_text()
        self.assertIn("sizeof(struct rifle) == 464", source)
        self.assertIn("sizeof(struct sniper) == 376", source)
        self.assertIn("sizeof(struct gauge) == 48", source)
        self.assertIn(f"sizeof(struct display_file) == {16 + displays.DISPLAYS * displays.DISPLAY.size}", source)
        self.assertIn(f"#define GAUGE_STEPS {displays.STEPS}\n", source)
        # (a file of another version has no displays for the program)
        self.assertIn(f"#define FILE_VERSION {displays.VERSION}\n", source)
        self.assertRegex(source, r"\(file\.version != FILE_VERSION && file\.version != FILE_VERSION - 1\) \|\|[^;]*\)\s*file\.count = 0;")

    def test_a_tile_shows_every_picture(self):
        # (the RDP takes T's low 8 bits: 256 rows of a tile; a second tile
        # from SECOND_ROW on shows the large pictures' last)
        source = (ROOT / "port/n64/src/n64_weapon_details.c").read_text()
        second = int(re.search(r"#define SECOND_ROW (\d+)", source)[1])
        for column, digit, needle in (self.small, 12, 8), (self.large, 24, 16):
            forms = displays.rifle_cells(digit, needle)
            for s, t, width, height in forms[0]:
                # (the second tile is there only for a column that needs it)
                self.assertTrue(2 * t < second or len(column) // 8 > 256)
                self.assertLessEqual(2 * t % second + height, 256)
            if len(column) // 8 <= 256:
                for s, t, width, height in forms[1] + forms[2]:
                    self.assertLessEqual(2 * t + height, 256)

    def test_the_pictures_are_where_their_cells_say(self):
        for column, digit, needle in (self.small, 12, 8), (self.large, 24, 16):
            forms = displays.rifle_cells(digit, needle)
            self.assertEqual([len(f) for f in forms], [19] * 3)
            # (all of it in the RDP's texture memory at once)
            self.assertLessEqual(len(column), 4096)
            for d, (s, t, width, height) in enumerate(forms[0][:10]):
                rows = texels(column, 2 * t, rows=height + 1)
                self.assertEqual((s, width, len(rows)), (0, 15, digit))
                # (its own brightness, of the large ones; the small ones' strokes are all as bright)
                level = min(15, round((40 + 20 * d) / 220 * 15 * (1 / displays.STROKE if digit == 12 else displays.LARGE_GAIN)))
                self.assertTrue(all(abs(row[8] - level) <= 1 for row in rows[1:-1]), d)
        few = displays.rifle_cells(12, 8)[1:]
        self.assertEqual(picture(self.small, few[0][7]),
                         [[15] * 4, [0, 0, 0, 15], [0, 0, 15, 0], [0, 0, 15, 0], [0, 0, 15, 0], [0, 0, 15, 0]])
        self.assertEqual(picture(self.small, few[1][1]), [[0, 15, 0], [15, 15, 0], [0, 15, 0], [0, 15, 0], [15] * 3])
        for form in few:
            for f, drop in enumerate(displays.drops()):
                self.assertEqual([[v // 15 for v in row] for row in picture(self.small, form[10 + f])], drop)
            self.assertEqual([[v // 7 for v in row] for row in picture(self.small, form[18])],
                             [[int(c) for c in row] for row in displays.MARK_7X3.split()])

    def test_the_needles_mirrored(self):
        whole = displays.rifle_cells(12, 8)[0]
        for f in 5, 6, 7:
            self.assertEqual(whole[10 + f], (15, whole[18 - f][1], -15, 7))

    def test_words_as_the_rdp_reads_them(self):
        # (loaded 8 bytes a row, read pitch bytes a row: the halves of every
        # second row's words turned about each time)
        def turned(data, pitch, at=0):
            words = [data[i:i + 8] for i in range(0, len(data), 8)]
            return b"".join(w[4:] + w[:4] if (i + at // 8) // (pitch // 8) & 1 else w for i, w in enumerate(words))
        data = bytes(range(256)) * 2
        for at, pitch in (0, 32), (512, 16), (640, 8), (24, 8):
            memory = turned(displays._column_words(data, at, pitch), 8, at)
            self.assertEqual(turned(memory, pitch), data)

    def test_pixel_digits_differ(self):
        for text in displays.DIGITS_4X6, displays.DIGITS_3X5:
            pictures = displays._pictures(text)
            self.assertEqual(len(pictures), 10)
            for a, b in itertools.combinations(pictures, 2):
                self.assertNotEqual(a, b)

    def test_needles_go_round_counter_clockwise(self):
        def middle(picture):
            on = [(x, y) for y, row in enumerate(picture) for x, v in enumerate(row) if v]
            return sum(x for x, _ in on) / len(on) - 2, 2 - sum(y for _, y in on) / len(on)
        drops = displays.drops()
        self.assertEqual(len({str(d) for d in drops}), 8)
        # (the drop's round end is heavier than its point: opposite to it)
        for frame, (x, y) in {0: (0, 1), 2: (-1, 0), 4: (0, -1), 6: (1, 0)}.items():
            mx, my = middle(drops[frame])
            self.assertLess(mx * x + my * y, 0, frame)
            self.assertAlmostEqual(mx * y + my * x, 0)
        # (the slanting ones' point is in the corner they point to)
        for frame, (x, y) in {1: (0, 0), 3: (0, 4), 5: (4, 4), 7: (4, 0)}.items():
            self.assertEqual((drops[frame][y][x], drops[frame][4 - y][4 - x]), (1, 0), frame)

    def test_a_flat_piece_is_a_quad(self):
        # (its window's corners, past its own)
        place = lambda u, v: (1.0, 2.0 * u - 1.0, 0.5 * v)
        vertices = [(3, place(u, v), (u, v), 1.0, (1.0, 0.0, 0.0)) for u, v in ((0, 0), (1, 0), (1, 1), (0, 1))]
        triangles = [(0, 1, 2), (0, 2, 3)]
        node, corners, uv = displays._quad(vertices, triangles, (0.25, 0.0, 0.75, 1.0))
        self.assertEqual((node, uv), (3, (0.25, 0.0, 0.75, 1.0)))
        for corner, at in zip(corners, ((0.25, 0), (0.75, 0), (0.75, 1), (0.25, 1))):
            for a, b in zip(corner, place(*at)):
                self.assertAlmostEqual(a, b)
        bent = vertices[:3] + [(3, (1.5, -1.0, 0.5), (0, 1), 1.0, (1.0, 0.0, 0.0))]
        self.assertIsNone(displays._quad(bent, triangles))
        two_nodes = vertices[:3] + [(4, *vertices[3][1:])]
        self.assertIsNone(displays._quad(two_nodes, triangles))

    def test_the_file(self):
        tag = types.SimpleNamespace(index=77, name="weapons\\assault rifle\\fp\\fp")
        other = types.SimpleNamespace(index=78, name="weapons\\pistol\\fp\\fp")
        converter = types.SimpleNamespace(displays={77: (0, b"small", b"larger" * 4)}, first_person={77, 78},
                                          map=types.SimpleNamespace(tags=[None, tag, other]))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fx" / "map.dsp"
            self.assertEqual(displays.write(converter, path)["displays"], 1)
            data = path.read_bytes()
            files = {p.name: p.read_bytes() for p in path.parent.iterdir()}
        self.assertEqual(struct.unpack_from(">4sHH", data), (b"N64W", displays.VERSION, 1))
        model, sniper, small, large, small_size, large_size = displays.DISPLAY.unpack_from(data, 16)
        self.assertEqual((model, sniper, small_size, large_size), (77, 0, 5, 24))
        self.assertEqual(files, {"map.dsp": data, f"dsp-{small:08x}.bin": b"small", f"dsp-{large:08x}.bin": b"larger" * 4})
        self.assertEqual(displays.shared(data), {f"dsp-{small:08x}", f"dsp-{large:08x}"})
        self.assertEqual(converter.displays[78], None)

    def test_maps_share_the_data(self):
        """each file once, whatever the model's index in a map; those that no
        map names go before the cartridge is packed"""
        def write(name, index, *data):
            tag = types.SimpleNamespace(index=index, name="weapons\\plasma rifle\\fp\\fp")
            displays.write(types.SimpleNamespace(displays={index: (2, *data)}, first_person={index},
                                                 map=types.SimpleNamespace(tags=[tag])), folder / f"{name}.dsp")

        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "fx"
            write("one", 5, b"same", b"same")
            write("two", 9, b"same", b"other")
            write("gone", 9, b"its own", b"its own")
            self.assertEqual(len(list(folder.glob("dsp-*.bin"))), 3)
            (folder / "old.dsp").write_bytes(b"N64W\0\3" + bytes(200))
            prune.prune_displays(Path(root), ["one", "two", "old"])
            self.assertEqual({p.name for p in folder.iterdir()}, {"one.dsp", "two.dsp", "old.dsp"} |
                             {f"dsp-{zlib.crc32(data):08x}.bin" for data in (b"same", b"other")})

    def test_other_data_of_the_same_number(self):
        """a file once written keeps its bytes, for the maps that name it: the
        next data of its CRC-32 get the next number that is free"""
        with tempfile.TemporaryDirectory() as root, mock.patch.object(displays.zlib, "crc32", return_value=0xFFFFFFFF):
            folder = Path(root)
            self.assertEqual([displays.share(folder, data) for data in (b"one", b"two", b"three", b"two", b"one")],
                             [0xFFFFFFFF, 0, 1, 0, 0xFFFFFFFF])
            self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()},
                             {"dsp-ffffffff.bin": b"one", "dsp-00000000.bin": b"two", "dsp-00000001.bin": b"three"})

    def test_a_gauge_too_large_costs_the_display_alone(self):
        """a map author's mesh of more vertices or triangles than the format
        has, or a picture wider than its field: no display, no error"""
        converter = types.SimpleNamespace(pack_pair=models.ModelConverter.pack_pair)
        point = (0, (0.0, 0.0, 0.0), (0.0, 0.0), 1.0, (1.0, 0.0, 0.0))
        gauge = lambda points, triangles, size=(32, 32): displays._gauge_data(
            converter, 3, [(1, [point] * points, [(i % points, (i + 1) % points, (i + 2) % points) for i in range(triangles)],
                            {}, bytes(displays.STEPS * 32))], size, 2)
        self.assertIsNotNone(gauge(70, 255))
        for points, triangles in ((71, 71), (258, 258), (70, 256)):
            self.assertIsNone(gauge(points, triangles))
        with mock.patch.object(displays, "_maker", lambda tag: lambda converter, parts: gauge(70, 70, (512, 8))), \
                mock.patch.object(displays, "_parts", lambda converter, tag: {}):
            tag = types.SimpleNamespace(index=4, name="weapons\\plasma rifle\\fp\\fp")
            self.assertIsNone(displays.display(types.SimpleNamespace(displays={}, first_person={4}), tag))

    def test_a_rifle_too_many_keeps_its_parts(self):
        # (the file holds six displays, the gauges' last: a rifle past them, a
        # Custom Edition map's, is drawn whole)
        tags = [types.SimpleNamespace(index=i, name=f"weapons\\{i}\\fp", address=0) for i in range(3, 11)]
        shader = types.SimpleNamespace(name="weapons\\assault rifle\\fp\\shaders\\numbers", group_name="schi")
        converter = types.SimpleNamespace(
            displays={tag.index: (2 if tag.index == 3 else 0, b"small", b"large") for tag in tags},
            first_person=set(range(3, 11)),
            f=lambda name: {"shaders": 0}, block=lambda address: (1, 0),
            map=types.SimpleNamespace(tags=tags, tag=lambda datum: shader, read=lambda address, size: b"\0" * size))
        self.assertEqual([displays.left_out(converter, tag) for tag in tags], [frozenset()] + [{0}] * 6 + [frozenset()])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "map.dsp"
            self.assertEqual(displays.write(converter, path), {"displays": 6, "bytes": 136, "data bytes": 10})
            data = path.read_bytes()
            self.assertEqual([displays.DISPLAY.unpack_from(data, 16 + 20 * i)[0] for i in range(6)], [4, 5, 6, 7, 8, 9])
            self.assertEqual(len(displays.shared(data)), 2)
            # (five and fewer: the file has the length it always had, so that a
            # map's pack on an SD card stays good)
            for count in 5, 1:
                converter.first_person = set(range(4, 4 + count))
                self.assertEqual(displays.write(converter, path)["displays"], count)
                self.assertEqual(path.stat().st_size, 116)

    def test_the_program_knows_the_weapons(self):
        """the program asks for a display of each weapon that the converter makes one of"""
        source = (ROOT / "port/n64/src/n64_weapon_details_stub.c").read_text()
        names = re.findall(r'"(.*?)"', re.search(r"names\[\]\[16\] = \{(.*?)\}", source, re.S)[1])
        weapons = ["assault rifle", "sniper rifle", *displays.GAUGES, "plasma_cannon"]
        self.assertEqual(len(weapons), 6)
        for weapon in weapons:
            self.assertTrue(displays._maker(types.SimpleNamespace(name=f"weapons\\{weapon}\\fp\\fp")))
            self.assertEqual(sum(name in f"weapons\\{weapon}\\fp\\fp" for name in names), 1, weapon)
        self.assertTrue(all(len(name) < 16 for name in names))

    def test_a_rifle_that_counts_otherwise_has_none(self):
        # (the program counts to 60 rounds and 8 headings: Halo's numeric
        # shaders' limits)
        source = (ROOT / "port/n64/src/n64_weapon_details.c").read_text()
        self.assertIn(f"(int)({displays.ROUNDS}.f * weapon_value(0)", source)
        self.assertIn(f"(int)({displays.HEADINGS}.f * weapon_value(3)", source)
        limits = {}
        converter = types.SimpleNamespace(f=lambda name: {"numeric counter limit": 40}, map=types.SimpleNamespace(
            read=lambda address, size: bytes([limits[address - 40]])))
        parts = {key: (types.SimpleNamespace(address=i * 100), (), ()) for i, key in enumerate(
            [("compass", 0), ("ar data", 0), ("numbers", 0), ("numbers", 1)])}
        with mock.patch.object(displays, "_maps", side_effect=InterruptedError):
            for rounds, headings, made in (60, 8, True), (32, 8, False), (60, 16, False):
                limits.update({0: headings, 100: 0, 200: rounds, 300: rounds})
                if made:
                    # (it goes on to the pictures)
                    self.assertRaises(InterruptedError, displays._rifle, converter, parts)
                else:
                    self.assertIsNone(displays._rifle(converter, parts))


class GaugeTests(unittest.TestCase):
    """the meters (displays.py _gauge)"""

    def test_classes(self):
        texels = [(i / 99, 1.0, 0.0) for i in range(100)] + [(0.5, 0.1, 0.0), (0.5, 0.0, 0.0)]
        number, found = displays.classes(texels)
        self.assertEqual(number[-2:], [0, 0])
        self.assertEqual(len(found), 15)
        self.assertEqual({n for n in number[:100]}, set(range(1, 16)))
        # (no class wider than two of 15 even parts)
        self.assertLess(max(max(levels) - min(levels) for levels, *_ in found), 2 / 15)
        self.assertEqual(displays.classes([(0.3, 0.0, 0.0)] * 4), ([0] * 4, []))
        # (levels in blocks, as the flamethrower's fuel: each its own class)
        blocks = [(level, 1.0, 0.0) for level in (0.0, 0.2, 0.4, 0.6)] * 9
        self.assertEqual(sorted(levels[0] for levels, *_ in displays.classes(blocks)[1]), [0.0, 0.2, 0.4, 0.6])
        # (what is printed on one of them: its own class)
        self.assertEqual(sorted(share for *_, share in displays.classes(blocks + [(0.2, 1.0, 1.0)] * 9)[1]), [0, 0, 0, 0, 1])

    def test_palettes(self):
        """what is lit at each value: Halo's meter lights the levels under it"""
        found = [([0.0], 1.0, 0.0), ([0.2], 1.0, 0.0), ([0.45, 0.55], 1.0, 0.0), ([0.97], 1.0, 0.0)]
        colours = lambda level, under: ((level, 1.0, under[2]), (0.0, 0.0, 1.0))
        data = displays.gauge_palettes(found, colours, (0.0, 0.0, 0.0))
        self.assertEqual(len(data), displays.STEPS * 32)
        palettes = [struct.unpack_from(">16H", data, step * 32) for step in range(displays.STEPS)]
        green = lambda entry: entry >> 6 & 31
        for step, palette in enumerate(palettes):
            value = step / (displays.STEPS - 1)
            self.assertEqual(palette[0] & 1, 0)
            self.assertTrue(all(entry & 1 for entry in palette[1:5]))
            self.assertEqual([green(entry) for entry in palette[1:5]],
                             [31 * (value > 0), 31 * (value > 0.2), 0 if value < 0.45 else 31 if value > 0.55 else 16,
                              31 * (step == displays.STEPS - 1)], value)
        # (no value: all dark; the whole: all lit)
        self.assertEqual({entry for entry in palettes[0][1:5]}, {31 << 1 | 1})
        # (over what is printed there: the light that Halo lets through)
        data = displays.gauge_palettes([([0.0], 1.0, 0.0), ([0.0], 1.0, 1.0)], colours, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0))
        self.assertEqual([entry >> 1 & 31 for entry in struct.unpack_from(">3H", data, 31 * 32)], [0, 0, 31])

    def test_the_data(self):
        """the picture, its palettes and its mesh"""
        blue, alpha = Image.new("L", (64, 32)), Image.new("L", (64, 32))
        for x in range(64):
            blue.paste(x * 4, (x, 0, x + 1, 32))
        alpha.paste(255, (0, 0, 64, 16))
        vertices = [(5, (u, 0.0, v), (u, v), 1.0, (0.0, 1.0, 0.0)) for v in (0, 0.5, 1) for u in (0, 1)]
        triangles = [(0, 1, 2), (1, 3, 2), (2, 3, 4), (3, 5, 4)]
        colours = lambda level, under: ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
        converter = types.SimpleNamespace(pack_pair=models.ModelConverter.pack_pair)
        for parts in 1, 2:
            # (two parts: the same mesh over one half of the picture each)
            halves = [[(n, p, ((u + k) / parts, v), *rest) for n, p, (u, v), *rest in vertices] for k in range(parts)]
            made = [(k + 1, 5, halves[k], triangles, colours) for k in range(parts)]
            data = displays._meter_data(converter, made, (32, 16), blue, alpha, (0.0, 0.0, 0.0), None, None)
            *functions, count, digits, node, points, full, width, height, _, _, _, _, _, index, picture, palettes, \
                _, _, _, _, _, nearer = displays.GAUGE.unpack_from(data)
            self.assertEqual(nearer, displays.NEARER)
            self.assertEqual((functions, count, digits, node), ([1, 2, 0, 0][:parts] + [0] * (4 - parts), parts, 0, 5))
            self.assertEqual((width, height, points, full), (32, 16, 6 * parts, 4 * parts))
            self.assertEqual((picture % 16, palettes % 16, index), (0, 0, 48 + points * 16))
            self.assertEqual(list(data[index:index + 12 * parts]),
                             [i + 6 * k for k in range(parts) for t in triangles for i in t])
            pitch = (palettes - picture) // height
            self.assertEqual((pitch, len(data)), (32 if parts > 1 else 16, palettes + parts * displays.STEPS * 32))
            texels = data[picture:palettes]
            if parts > 1:
                self.assertEqual([v >> 4 for v in texels[:32]], [0] * 16 + [1] * 16)
                texels = [v & 15 for v in texels]
            # (open: the first of a part's 16)
            self.assertTrue(all(texels[:pitch * 8]) and not any(texels[pitch * 8:]))
            # (two parts on the same texels: not a gauge that is known)
            self.assertIsNone(displays._meter_data(converter, made[:1] * 2, (32, 16), blue, alpha, (0.0, 0.0, 0.0), None, None))

    def test_the_panel(self):
        """the PC maps' flamethrower: the digits of each value, the bar"""
        square = lambda left, right: ([(0, (0.0, y, z), (u, v), 1.0, (1.0, 0.0, 0.0)) for z, v in ((0.0, 0.0), (1.0, 1.0))
                                       for y, u in ((left, 0.0), (right, 1.0))], [(0, 1, 2), (1, 3, 2)])
        parts = {("ft heat_display", 0): (types.SimpleNamespace(address=0), *square(0, 1))}
        for k in range(3):
            parts["ft numbers", k] = types.SimpleNamespace(address=0), *square(4 - k, 5 - k)
        # (a digit's picture: as many of its 16 columns lit as its value)
        frames = [Image.new("L", (16, 16)) for _ in range(10)]
        for d, frame in enumerate(frames):
            frame.paste(255, (0, 0, d, 16))
        heat = Image.new("RGB", (8, 32))
        heat.paste((255, 0, 0), (0, 16, 8, 32))
        fields = {"v animation source": 0, "v animation scale": 4, "maps": 0}
        memory = {2: struct.pack("<H", 3), 4: struct.pack("<f", 0.5)}
        converter = types.SimpleNamespace(
            pack_pair=models.ModelConverter.pack_pair, f=lambda name: fields, defs=None, block=lambda at: (1, 0),
            map=types.SimpleNamespace(read=lambda at, size: memory[size]))
        with mock.patch.multiple(displays, _maps=lambda *_: [(object(), {})], _frames=lambda *_: frames,
                                 _counts_to=lambda *_: 100, bitmap_images=lambda *_: [None],
                                 decode=lambda *_: heat.convert("RGBA")):
            kind, small, large = displays._panel(converter, parts, (0.0, 0.0, 0.0))
            self.assertIsNone(displays._panel(converter, {**parts, ("ft numbers", 2): (None, [], [])}, (0.0, 0.0, 0.0)))
        self.assertEqual(kind, displays.GAUGE_KIND)
        for data, font in (small, displays.DIGITS_4X6.split()), (large, None):
            numbers = displays.GAUGE.unpack_from(data)
            count, digits, node, points, full, width, height, s, t, wide, high, pitch, index, picture, palettes, \
                limit = numbers[4:20]
            middle, nearer = numbers[21:24], numbers[24]
            self.assertEqual(nearer, displays.NEARER_SCREEN)
            self.assertEqual((numbers[:4], count, digits, limit), ((2, 0, 0, 0), 4, 3, 100))
            self.assertEqual((points, full, len(data)), (16, 8, palettes + displays.STEPS * 32 + 10 * 64))
            self.assertEqual([round(m, 3) for m in middle], [0.0, 3.5, 0.5])
            texel = lambda x, y: data[picture + y * width + x]
            for k in range(3):
                for d in range(10):
                    # (the hundreds to the left; each digit's colours are 32)
                    cell = [[texel(s + (2 - k) * pitch + x, t + y) for x in range(wide)] for y in range(high)]
                    self.assertTrue(all(v == 0 or v >> 5 == k + 1 for row in cell for v in row))
                    lit = [[struct.unpack_from(">H", data, palettes + displays.STEPS * 32 + d * 64 + (v & 31) * 2)[0] & 1
                            for v in row] for row in cell]
                    if font:
                        self.assertEqual(["".join(map(str, row)) for row in lit], [font[y * 10 + d] for y in range(high)])
                    else:
                        self.assertTrue(all(abs(sum(row) - d * wide / 16) < 1 for row in lit), d)
            # (the bar: Halo's map moved by the function, half of it red)
            for step in range(displays.STEPS):
                for y in range(height):
                    at = ((y + 0.5) / height + step / (displays.STEPS - 1) / 2) % 1
                    if min(abs(at - edge) for edge in (0.0, 0.5, 1.0)) > 2.5 / height:
                        solid = struct.unpack_from(">H", data, palettes + step * 32 + texel(0, y) * 2)[0] & 1
                        self.assertEqual(solid, at > 0.5, (step, y))

    def bars(self, change=None, windows=((1.0, 1.125, 1.5, 1.875), (1.0, 1.0, 2.0, 1.03125)), nodes=(7, 7), more=(), broken=(), peak=False):
        """the PC maps' fuel rod gun's data from two maps: a bar that ends in the
        middle, and rows that are lit farther and farther to the left; change:
        {(which map, field): value}; windows: u, v from and to of each; more:
        names of further parts; broken: an error that reading a map ends with;
        peak: the battery's upper fifth is a flat triangle"""
        names = ["map u scale", "map v scale", "map u offset", "map v offset", "map rotation", "u animation scale",
                 "v animation scale"]
        words = ["u animation source", "v animation source", "u animation function", "v animation function",
                 "rotation animation function"]
        fields = {name: 4 * i for i, name in enumerate(names + words)} | {"map": 64, "maps": 0}
        # (across, along: 0.8 of the map's height, the lit part's edge goes from the right to the left)
        battery, heat = Image.new("RGB", (256, 16)), Image.new("RGB", (64, 64))
        battery.paste((0, 255, 0), (0, 4, 128, 12))
        for y in range(64):
            heat.paste((0, 0, 255), (64 - y * 64 // 52, y, 64, y + 1))
        raws = []
        for number, own in enumerate(({"u animation source": 2, "u animation scale": 0.5},
                                      {"v animation source": 1, "v animation scale": 0.8})):
            values = {"map u scale": 1.0, "map v scale": 1.0} | own | \
                {field: v for (n, field), v in (change or {}).items() if n == number}
            raw = bytearray(96)
            for name, at in fields.items():
                if name in values:
                    struct.pack_into("<f" if name in names else "<H", raw, at, values[name])
            struct.pack_into("<I", raw, 76, number + 1)
            raws.append(bytes(raw))
        square = lambda top, node, u0, v0, u1, v1: ([(node, (0.0, y, z + top), (u, v), 1.0, (1.0, 0.0, 0.0)) for z, v in ((0.0, v0), (1.0, v1))
                                               for y, u in ((0.0, u0), (1.0, u1))], [(0, 1, 2), (1, 3, 2)])
        parts = {("fp_plasmacannon_ammo_display", 0): (types.SimpleNamespace(address=0), *square(2.0, nodes[0], *windows[0])),
                 ("fp_plasmacannon_heat_display", 0): (types.SimpleNamespace(address=1000), *square(0.0, nodes[1], *windows[1]))}
        parts |= {name: parts["fp_plasmacannon_heat_display", 0] for name in more}
        if peak:
            u0, v0, u1, v1 = windows[0]
            own = [(nodes[0], (0.0, y, z + 2.0), (u0 + y * (u1 - u0), v0 + z * (v1 - v0)), 1.0, (1.0, 0.0, 0.0))
                   for y, z in ((0.0, 0.0), (1.0, 0.0), (0.0, 0.8), (1.0, 0.8), (0.5, 1.0))]
            parts["fp_plasmacannon_ammo_display", 0] = types.SimpleNamespace(address=0), own, [(0, 1, 2), (1, 3, 2), (2, 3, 4)]
        converter = types.SimpleNamespace(
            pack_pair=models.ModelConverter.pack_pair, f=lambda name: fields, defs=types.SimpleNamespace(size=lambda name: 96),
            block=lambda at: (1, at),
            map=types.SimpleNamespace(read=lambda at, size: raws[at // 1000][at % 1000:at % 1000 + size],
                                      tag=lambda datum: {1: battery, 2: heat}.get(datum)))
        with mock.patch.multiple(displays, bitmap_images=lambda _, tag, defs: [tag], decode=mock.Mock(side_effect=broken or (lambda _, image, most: image))):
            return displays._bars(converter, parts)

    def test_the_fuel_rod_guns_bars(self):
        """at each value what Halo's maps show, slid by the weapon's functions:
        the battery's end goes to the left, the heat comes from the right"""
        kind, *made = self.bars()
        self.assertEqual(kind, displays.GAUGE_KIND)
        for data, size in zip(made, ((32, 4), (64, 8))):
            self.assertTrue(self.whole(data))
            numbers = displays.GAUGE.unpack_from(data)
            # (the battery's 30 colours are two parts', the weapon's second function; the heat is its first)
            self.assertEqual(numbers[:11], (1, 1, 0, 0, 3, 0, 7, 8, 4, size[0], 2 * size[1]))
            self.assertEqual(numbers[24], displays.NEARER_BARS)
            width, picture, palettes = size[0], *numbers[17:19]

            def colour(step, x, y):
                at = data[picture + y * width + x]
                return struct.unpack_from(">H", data, palettes + ((at >> 4) * displays.STEPS + step) * 32 + (at & 15) * 2)[0]

            for step in range(displays.STEPS):
                value = step / (displays.STEPS - 1)
                middle = size[1] // 2
                green = [colour(step, x, middle) for x in range(width)]
                blue = [colour(step, x, size[1] + middle) for x in range(width)]
                # (a colour stands for as much as two or three columns)
                lit = lambda row, shift: sum((v >> shift & 31) / 31 for v in row) / width
                self.assertAlmostEqual(lit(green, 6), 1 - value, delta=0.06)
                self.assertAlmostEqual(lit(blue, 1), min(1, value * 0.8 * 64 / 52), delta=0.08)
                # (lit from its left end, from its right end; what has no light is open)
                self.assertTrue(step == 31 or green[0] & 1 or value > 0.9)
                self.assertTrue(all(v & 1 for v in green if v >> 6 & 31) and all(v & 1 for v in blue if v >> 1 & 31))
                self.assertTrue(all(not v & 1 for v in green + blue if not v >> 1))
            self.assertEqual({v & 1 for x in range(width) for v in [colour(31, x, middle)]}, {0})
            self.assertLess(sum(colour(0, x, size[1] + middle) & 1 for x in range(width)), 4)
            self.assertEqual({v & 1 for x in range(width) for v in [colour(31, x, size[1] + middle)]}, {1})
            # (on its place: u goes with y, v with z, each bar in its own rows)
            self.assertEqual(numbers[6], 7)
            points = [struct.unpack_from(">3h", data, displays.GAUGE.size + n // 2 * 32 + n % 2 * 8) +
                      struct.unpack_from(">2h", data, displays.GAUGE.size + n // 2 * 32 + 24 + n % 2 * 4) for n in range(8)]
            self.assertEqual(len(set(points)), 8)
            scale = max(p[1] for p in points)
            for _, y, z, u, v in points:
                top = z >= 2 * scale
                self.assertAlmostEqual((u / 32 + 0.5) / width, y / scale, places=3)
                self.assertAlmostEqual(v / 32, (0 if top else size[1]) + (z / scale - 2 * top) * (size[1] - 1), places=1)

    def test_the_painted_bars_leave_the_gun(self):
        """no bar twice: both parts are in no model of the gun; the gun of a map
        author, whose bars have no display, keeps them; the weapon's other
        glow stays"""
        shaders = [types.SimpleNamespace(name=f"weapons\\plasma_cannon\\fp\\{name}", group_name=group) for name, group in
                   (("fp_plasmacannon", "soso"), ("fp_plasmacannon_electronics", "schi"),
                    ("fp_plasmacannon_ammo_display", "schi"), ("fp_plasmacannon_heat_display", "schi"))]
        gun = types.SimpleNamespace(index=7, name="weapons\\plasma_cannon\\fp\\fp", address=0)
        for made, gone in (((displays.GAUGE_KIND, b"small", b"large"), {2, 3}), (None, set())):
            converter = types.SimpleNamespace(
                displays={7: made}, first_person={7}, f=lambda name: {"shaders": 0}, block=lambda address: (4, 0),
                map=types.SimpleNamespace(tags=[gun], tag=lambda datum: shaders[datum],
                                          read=lambda address, size: struct.pack("<I", address // 32)))
            self.assertEqual(displays.left_out(converter, gun), gone)
        # (another weapon with a part of that name: its gauge does not show it)
        gun.name = "weapons\\plasma rifle\\fp\\fp"
        converter.displays[7] = displays.GAUGE_KIND, b"small", b"large"
        self.assertEqual(displays.left_out(converter, gun), set())

    def test_bars_that_are_not_halos(self):
        """a map author's fuel rod gun whose maps go otherwise has none"""
        for change in ({(0, "u animation source"): 0}, {(0, "u animation source"): 5}, {(0, "v animation source"): 1},
                       {(1, "v animation function"): 2}, {(1, "map v offset"): 0.5}, {(0, "map u scale"): 2.0},
                       {(1, "v animation scale"): 1.5}):
            self.assertIsNone(self.bars(change), change)
        # (slid back, or by no number: it would stand still or be empty)
        for scale in (-0.5, float("nan")):
            for which, field in ((0, "u animation scale"), (1, "v animation scale")):
                self.assertIsNone(self.bars({(which, field): scale}), scale)
        battery, heat = (1.0, 1.125, 1.5, 1.875), (1.0, 1.0, 2.0, 1.03125)
        self.assertIsNotNone(self.bars(windows=(battery, heat)))
        # (more than the map once; no height; on two nodes; twice; a map that cannot be read)
        self.assertIsNone(self.bars(windows=((1.0, 1.0, 1.5, 3.0), heat)))
        self.assertIsNone(self.bars(windows=(battery, (1.0, 1.0, 3.0, 1.03125))))
        self.assertIsNone(self.bars(windows=((1.0, 1.5, 1.5, 1.5), heat)))
        self.assertIsNone(self.bars(windows=((1.0, float("nan"), 1.5, 1.875), heat)))
        self.assertIsNone(self.bars(nodes=(7, 9)))
        self.assertIsNone(self.bars(more=[("fp_plasmacannon_heat_display", 1)]))
        self.assertIsNotNone(self.bars(more=[("fp_plasmacannon_electronics", 0)]))
        self.assertIsNone(self.bars(broken=ValueError))

    def test_a_window_just_before_a_whole_number(self):
        """a bar that begins a little before its map's repeat shows that repeat"""
        exact, before = (self.bars(windows=((1.0, 1.0, 1.5, 1.875), (u, 1.0, 2.0, 1.03125))) for u in (1.0, 0.999))
        for a, b in zip(exact[1:], before[1:]):
            numbers = displays.GAUGE.unpack_from(a)
            self.assertEqual(a[numbers[17]:], b[numbers[17]:])

    def test_the_small_bars_are_as_large(self):
        """a smaller picture, but not less of the weapon: a corner between two of
        its rows stays"""
        def spans(data):
            numbers = displays.GAUGE.unpack_from(data)
            points = [struct.unpack_from(">3h", data, displays.GAUGE.size + n // 2 * 32 + n % 2 * 8) for n in range(numbers[7])]
            return [(min(own), max(own)) for own in zip(*points)]
        for peak in (False, True):
            _, small, large = self.bars(peak=peak)
            self.assertEqual(spans(small), spans(large))
            self.assertEqual(displays.GAUGE.unpack_from(small)[7:9], (8 + peak, 4 + peak))

    def test_a_picture_fits_beside_its_palettes(self):
        """a map's own weapon with more meters has 8 bits a texel: 2 KB still"""
        for *sizes, _ in (gauge[:3] for gauge in displays.GAUGES.values()):
            for size in sizes:
                self.assertEqual(displays._in_memory(size, 1), size)
                for parts in range(2, displays.PARTS + 1):
                    width, height = displays._in_memory(size, parts)
                    self.assertLessEqual(width * height, 2048)
                    self.assertGreaterEqual(width * height, min(2048, size[0] * size[1]))
                    self.assertEqual((size[0] % width, size[1] % height, width % 8), (0, 0, 0))
        # (the whole way, from two meter shaders on a half of the map each)
        names = ("meter brightness source", "flash brightness source", "value source", "gradient source",
                 "flash extension source", "meter flags", "map", "flash color", "gradient min color", "gradient max color",
                 "background color", "meter tint color", "meter transparency", "background transparency")
        fields = {name: 16 * i for i, name in enumerate(names)}
        raw = bytearray(16 * len(names))
        struct.pack_into("<H", raw, fields["value source"], 2)
        square = [(0, (u, 0.0, v), (u, v), 1.0, (0.0, 1.0, 0.0)) for v in (0, 1) for u in (0, 1)]
        halves = [[(n, p, ((u + k) / 2, v), *rest) for n, p, (u, v), *rest in square] for k in range(2)]
        meters = [(types.SimpleNamespace(address=0), half, [(0, 1, 2), (1, 3, 2)]) for half in halves]
        bitmap = object()
        converter = types.SimpleNamespace(
            pack_pair=models.ModelConverter.pack_pair, f=lambda name: fields,
            defs=types.SimpleNamespace(size=lambda name: len(raw)),
            map=types.SimpleNamespace(read=lambda at, size: bytes(raw[at:at + size]), tag=lambda datum: bitmap))
        images = lambda _, tag, defs: [tag] if tag else tag.address
        with mock.patch.multiple(displays, _meters=lambda *_: meters, bitmap_images=images,
                                 decode=lambda *_: Image.new("RGBA", (64, 64), (0, 0, 128, 255))):
            for size in (128, 32), (64, 64):
                _, *made = displays._gauge(converter, None, (size, size), (0.1, 0.1, 0.1))
                for data in made:
                    self.assertTrue(self.whole(data), size)
            # (a weapon whose bitmap is missing stays without)
            bitmap = None
            self.assertIsNone(displays._gauge(converter, None, ((64, 32), (64, 32)), (0.1, 0.1, 0.1)))

    def test_a_missing_picture_costs_the_display_alone(self):
        """the PC maps' flamethrower in a map that lacks its heat's bitmap, or
        whose heat has no maps: the conversion goes on, with a line"""
        shader = types.SimpleNamespace(address=0)
        parts = {name: (shader, [], []) for name in [("ft heat_display", 0)] + [("ft numbers", k) for k in range(3)]}
        tag = types.SimpleNamespace(index=5, address=0, name="weapons\\flamethrower\\fp\\fp")
        fields = {"maps": 0, "map": 0, "numeric counter limit": 0}
        for missing, count in ("its bitmap", 1), ("its maps", 0):
            def read(at, size, count=count):
                # (nothing is read through the pointer of an empty list)
                if at >= 1000 and not count:
                    raise ValueError("read past the map")
                return bytes(size)
            converter = types.SimpleNamespace(
                displays={}, first_person={5}, f=lambda name: dict.fromkeys(names, 0) | fields,
                defs=types.SimpleNamespace(size=lambda name: 64), block=lambda at: (count, 1000),
                map=types.SimpleNamespace(tags=[tag], read=read, tag=lambda datum: None))
            names = ("map u scale", "map v scale", "map u offset", "map v offset", "map rotation", "u animation period",
                     "u animation phase", "u animation scale", "rotation animation period", "rotation animation phase",
                     "rotation animation scale", "u animation function", "rotation animation function", "v animation source",
                     "v animation scale")
            with mock.patch.object(displays, "_parts", lambda *_: parts), tempfile.TemporaryDirectory() as folder, \
                    mock.patch("builtins.print") as said:
                self.assertEqual(displays.write(converter, Path(folder) / "map.dsp")["displays"], 0, missing)
            self.assertEqual([call.args[0] for call in said.call_args_list],
                             ["map: no live display for weapons\\flamethrower\\fp\\fp: it is not made as Halo's"])

    def whole(self, data):
        """whether all that a gauge's data points at is in it, and fits into
        the texture memory: what the program must find (gauge_whole)"""
        if len(data) < displays.GAUGE.size:
            return False
        numbers = displays.GAUGE.unpack_from(data)
        functions = numbers[:4]
        parts, digits, node, points, full, width, height, s, t, wide, high, pitch, index, picture, palettes = numbers[4:19]
        meters, row = parts - digits, width if parts > 1 else width // 2
        at = displays.GAUGE.size + (points + 1) // 2 * 32
        return 1 <= points <= displays.POINTS and digits <= 3 and 1 <= meters <= (2 if digits else 4) and parts <= 4 and \
            node < 64 and full > digits * 2 and max(functions[:parts]) < 4 and \
            (not digits or (wide > 0 < high and s + (digits - 1) * pitch + wide <= width and t + high <= height)) and \
            row > 0 < height and row % 8 == 0 and row * height <= 2048 and picture % 8 == 0 == palettes % 8 and \
            min(index, picture, palettes) >= at and index + full * 3 <= len(data) and picture + row * height <= len(data) and \
            palettes + meters * displays.STEPS * 32 + (640 if digits else 0) <= len(data) and \
            all(i < points for i in data[index:index + full * 3])

    def test_fewer_triangles(self):
        def strip(bend, count=8):
            """a band of quads whose height is bent by that much"""
            vertices = [(0, (x, bend * math.sin(math.pi * x), y), (x, y)) for x in (k / count for k in range(count + 1))
                        for y in (0.0, 1.0)]
            return vertices, [t for k in range(count) for t in ((2 * k, 2 * k + 1, 2 * k + 2), (2 * k + 1, 2 * k + 3, 2 * k + 2))]
        lit = [((x + 0.5) / 32, (y + 0.5) / 8) for y in range(8) for x in range(32)]
        flat, bent = (displays.fewer(*strip(bend), lit) for bend in (0.0, 0.3))
        self.assertEqual(len(flat), 2)
        self.assertGreater(len(bent), 4)
        self.assertLess(len(bent), 16)
        # (what shows nothing lit goes first; none is made that would be missing)
        self.assertEqual(len(displays.fewer(*strip(0.3), [at for at in lit if at[0] < 0.12])), 2)
        self.assertEqual(displays.fewer(*strip(0.0), []), [])


CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")


@unittest.skipUnless(CC, "no C compiler")
class ReaderTests(unittest.TestCase):
    """the program's own lines, compiled here: what it does with a file that is
    old, cut short or wrong, and with a function value that Halo would not have"""

    @classmethod
    def setUpClass(cls):
        source = (ROOT / "port/n64/src/n64_weapon_details.c").read_text()
        cut = lambda first, last: source[source.index(first):source.index(last, source.index(first)) + len(last)]
        count = re.search(r"int count = (.*?);\n", source)[1]
        small = re.search(r"\t\tif \((high < .*?)\)\n\t\t\tdigits = 0;", source)[1]
        program = """
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
typedef struct { uint8_t bytes[32]; } T3DVertPacked;
typedef struct rspq_block_s rspq_block_t;
static struct { const float *functions; } n64_weapon_display;
static uint8_t data[8192];
static uint32_t has;
static int listed;
""" + cut("struct display_file\n", "\n};\n") + "enum { RIFLE, SNIPER, GAUGE };\n" + \
            re.search(r"#define DISPLAYS .*\n", source)[0] + re.search(r"#define DISPLAYS_ROOM .*\n", source)[0] + \
            cut("struct rifle\n", "\n};\n") + "#define TRACE 6\n#define DIAL 4\n" + cut("struct sniper\n", "\n};\n") + \
            "#define GAUGE_STEPS 32\n" + cut("struct gauge\n", "\n};\n") + """
static struct display_file file;
struct shown { void *data, *place; const char *end; };
static int file_read(void *to, uint32_t at, uint32_t size, int shared)
{
	/* (4: a file of its own, by its name; 3: a place in the map's) */
	if (listed)
		shared = shared ? -1 : file.version == 4, at = shared < 0 ? has : at;
	else if (shared != (file.version == 4) || at != (shared ? 0xFEDCBA98 : 48))
		return 0;
	else
		at = 0;
	if (at + size > has)
		return 0;
	memcpy(to, data + at, size);
	return 1;
}
/* (its end is the end of a page, past which nothing may be read) */
static void *n64_weapon_details_take(unsigned long size)
{
	static char *pages;
	const uint32_t room = 65536;

	if (!pages)
	{
		pages = mmap(NULL, room * 2, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
		mprotect(pages + room, room, PROT_NONE);
	}
	return pages + room - size;
}
#define data_cache_hit_writeback(data, size)
""" + re.search(r"#define DATA_MOST .*\n", source)[0] + re.search(r"#define FILE_VERSION .*\n", source)[0] + cut("static float weapon_value(", "\n}\n") + cut("static int gauge_whole(", "\n}\n") + \
            cut("static void list_read(", "\n}\n") + cut("static int display_read(", "\n}\n") + """
struct view { float pixels_per_unit; };
int main(void)
{
	char what;
	uint32_t a, b, c;

	while (scanf(" %c", &what) == 1)
	{
		/* the version, the kind, the size that its entry has, the bytes that the file has, and those */
		if (what == 'd')
		{
			struct shown shown = {NULL, NULL, NULL};
			struct display_entry entry = {1, 0, 0, {0, 0}, {0, 0}};
			int found;

			scanf("%u %u %u %u", &a, &b, &c, &has);
			file.version = a, entry.kind = b, entry.size[0] = c, entry.at[0] = a == 4 ? 0xFEDCBA98 : 48;
			for (uint32_t i = 0; i < has; i++)
				scanf("%2hhx", &data[i]);
			found = display_read(&shown, &entry, 0);
			printf("%d %d\\n", found, found > 0 ? (int)(shown.end - (char *)shown.data) : 0);
		}
		/* the map's list, the bytes that the file has, and those: the displays that it names */
		else if (what == 'l')
		{
			scanf("%u", &has);
			for (uint32_t i = 0; i < has; i++)
				scanf("%2hhx", &data[i]);
			memset(&file, 0, sizeof(file));
			listed = 1, list_read(), listed = 0;
			printf("%d", file.count);
			for (int i = 0; i < file.count; i++)
				printf(" %d", file.entries[i].model);
			printf("\\n");
		}
		/* a function's value: the count of 100, and it as the meters take it */
		else if (what == 'c')
		{
			struct gauge own = {.limit = 100}, *gauge = &own;
			float value;
			int meters = 0;

			scanf("%f", &value);
			n64_weapon_display.functions = &value;
			printf("%d %g\\n", """ + count + """, weapon_value(0));
		}
		/* a view's pixels per unit: whether the digits are left out */
		else
		{
			struct gauge own = {.cell_height = 6, .high = 0.0307f}, *gauge = &own;
			struct view shape = {0}, *view = &shape;
			float high;

			scanf("%f", &view->pixels_per_unit);
			high = view->pixels_per_unit * gauge->high;
			printf("%d\\n", """ + small + """);
		}
	}
	return 0;
}
"""
        cls.folder = tempfile.TemporaryDirectory()
        path = Path(cls.folder.name) / "reader"
        path.with_suffix(".c").write_text(program)
        subprocess.run([CC, "-std=gnu11", "-O1", "-w", "-o", str(path), str(path.with_suffix(".c"))], check=True)
        cls.path = path
        # a gauge of each kind, as the converter writes it
        square = lambda left, right: ([(0, (0.0, y, z), (u, v), 1.0, (1.0, 0.0, 0.0)) for z, v in ((0.0, 0.0), (1.0, 1.0))
                                       for y, u in ((left, 0.0), (right, 1.0))], [(0, 1, 2), (1, 3, 2)])
        converter = types.SimpleNamespace(pack_pair=models.ModelConverter.pack_pair)
        meter = (1, *square(0, 1), {i: i % 16 for i in range(512)}, bytes(displays.STEPS * 32))
        digits = [(0, *square(k, k + 1), {600 + 40 * k: 1}, bytes(640)) for k in range(3)]
        cls.gauges = [displays._gauge_data(converter, 3, [meter], (32, 32), 2),
                      displays._gauge_data(converter, 3, [meter] + digits, (32, 32), 14, 3, (10, 1, 4, 6, 6), 100, 0.03)]

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def ask(self, lines):
        return subprocess.run([str(self.path)], input="\n".join(lines), check=True, capture_output=True, text=True).stdout.splitlines()

    def read(self, cases):
        """what the program finds in each (version, kind, entry's size, data)"""
        swap = lambda data: struct.pack("<16B4H4fB7x", *displays.GAUGE.unpack_from(data)) + data[displays.GAUGE.size:] \
            if len(data) >= displays.GAUGE.size else data
        return [int(line.split()[0]) for line in self.ask(
            f"d {version} {kind} {size} {len(data)} {swap(data).hex()}" for version, kind, size, data in cases)]

    def test_whole_files_are_read(self):
        self.assertEqual(self.read([(displays.VERSION, 2, len(d), d) for d in self.gauges]), [1, 1])
        self.assertEqual(self.read([(displays.VERSION, k, size, bytes(size)) for k, size in
                                    ((0, displays.RIFLE.size), (1, displays.SNIPER.size))]), [1, 1])
        # (an older map pack's, in the map's own file)
        self.assertEqual(self.read([(displays.VERSION - 1, 2, len(d), d) for d in self.gauges]), [1, 1])

    def test_the_list(self):
        """five displays, six, more than the program knows, a list cut short,
        another converter's"""
        def said(count, version=displays.VERSION, size=None, magic=b"N64W"):
            entries = b"".join(struct.pack("<HBx4I", 40 + i, 2, 0, 0, 0, 0) for i in range(count))
            data = (magic + struct.pack("<HH", version, count) + bytes(8) + entries).ljust(displays.FILE_BYTES, b"\0")
            data = data[:size]
            return self.ask([f"l {len(data)} {data.hex()}"])[0]

        named = lambda count: " ".join(map(str, [count, *range(40, 40 + count)]))
        for count in range(displays.DISPLAYS + 1):
            self.assertEqual(said(count), named(count))
            self.assertEqual(said(count, version=displays.VERSION - 1), named(count))
        self.assertEqual({said(displays.DISPLAYS + 1), said(5, size=115), said(6, size=135), said(6, size=116),
                          said(2, version=displays.VERSION + 1), said(2, version=displays.VERSION - 2), said(2, magic=b"N64X")}, {"0"})

    def test_none_as_large_as_that(self):
        self.assertEqual(self.read([(displays.VERSION, 0, size, bytes(8000)) for size in
                                    (16385, 1 << 20, (1 << 31) + 512, (1 << 32) - 1)]), [0] * 4)

    def test_a_short_one_is_none(self):
        """cut at any place, or an entry that says less than there is"""
        for d in self.gauges:
            sizes = [*range(0, displays.GAUGE.size + 200, 3), *range(displays.GAUGE.size + 200, len(d), 61), len(d) - 1]
            self.assertEqual(set(self.read([(displays.VERSION, 2, len(d), d[:n]) for n in sizes])), {0})
            self.assertEqual(set(self.read([(displays.VERSION, 2, n, d) for n in sizes])), {0})
        for kind, size in (0, displays.RIFLE.size), (1, displays.SNIPER.size):
            self.assertEqual(self.read([(displays.VERSION, kind, size, bytes(size - 1)),
                                        (displays.VERSION, kind, size - 1, bytes(size))]), [0, 0])
        self.assertEqual(self.read([(displays.VERSION, 3, 4096, bytes(4096))]), [0])

    def test_nothing_outside_is_pointed_at(self):
        """each number of the header changed: what the program still takes is
        what a second look at it finds whole (GaugeTests.whole)"""
        cases = []
        for d in self.gauges:
            numbers = list(displays.GAUGE.unpack_from(d))
            for i in range(20):
                for value in (0, 1, 2, 3, 4, 7, 8, 31, 64, 71, 127, 255) if i < 16 else \
                        (0, 1, 47, 48, 100, 112, 1000, 1008, len(d) - 640, len(d) - 1, len(d), 40000, 65535):
                    cases.append(displays.GAUGE.pack(*numbers[:i], value, *numbers[i + 1:]) + d[displays.GAUGE.size:])
            at = numbers[16]
            cases += [d[:at + k] + bytes([numbers[7]]) + d[at + k + 1:] for k in range(3)]
        whole = [int(GaugeTests.whole(self, data)) for data in cases]
        self.assertEqual(self.read([(displays.VERSION, 2, len(data), data) for data in cases]), whole)
        self.assertGreater(min(whole.count(0), whole.count(1)), 60)

    def test_halo_counts_to_its_limit(self):
        """shader_transparent_chicago's numeric counter: PIN(floor(limit *
        value + 0.5), 0, limit)"""
        values = (-1e30, -2.0, -0.01, 0.0, 0.004, 0.006, 0.5, 0.994, 0.996, 1.0, 1.5, 300.0, 1e30)
        for value, line in zip(values, self.ask(f"c {value}" for value in values)):
            count, share = line.split()
            self.assertEqual(int(count), min(max(math.floor(100 * value + 0.5), 0), 100), value)
            self.assertAlmostEqual(float(share), min(max(value, 0), 1), 5)
        self.assertEqual(self.ask(["c nan", "c inf"]), ["0 0", "100 1"])

    def test_the_digits_have_their_rows(self):
        """drawn in one view of 240 lines and at 480 lines; none in views of
        two, three and four of 240, where they have three rows"""
        # (a view's pixels per unit are its height's; three players: one view of two, two of four)
        for lines, rows, out in (240, 1, "0"), (240, 2, "1"), (480, 1, "0"), (480, 2, "0"):
            self.assertEqual(self.ask([f"v {lines / rows}"]), [out], (lines, rows))
        # (the edge: their six rows)
        self.assertEqual(self.ask([f"v {5.99 / 0.0307}", f"v {6.01 / 0.0307}"]), ["1", "0"])


class StubTests(unittest.TestCase):
    """the program's part (n64_weapon_details_stub.c), compiled here: when the
    module's memory is taken, and when it is given back"""

    @classmethod
    def setUpClass(cls):
        source = (ROOT / "port/n64/src/n64_weapon_details_stub.c").read_text()
        header = (ROOT / "port/n64/src/n64_weapon_details_module.h").read_text()
        shown = (ROOT / "port/n64/src/n64.h").read_text()
        program = """
#include <stdint.h>
#include <stdio.h>
#include <string.h>
struct n64_particle_view { int first_person; };
""" + shown[shown.index("struct n64_weapon_glow\n"):shown.index("/* 1: taken (a view holds N64_WEAPON_GLOWS)")] + shown[
            shown.index("extern struct n64_weapon_display\n"):shown.index("} n64_weapon_display;\n")] + """} n64_weapon_display;
static unsigned long now, room = 1 << 20;
static unsigned long spare, score, end = 1 << 20, there, piece = 1 << 20;
static int recording, loads, frees, made = 1, whole;
static int memory;
static unsigned long get_ticks_ms(void) { return now; }
static int rspq_block_is_recording(void) { return recording; }
static void n64_heap_end_give(void) { frees++, room += whole; }
static unsigned long n64_heap_end_taken(void) { return whole; }
static unsigned long n64_heap_free(void) { return room; }
static int n64_heap_has(unsigned long bytes) { return bytes <= piece; }
static int n64_heap_has_pieces(unsigned long first, int count, unsigned long each)
{
	return first <= piece ? each <= piece - first || each <= end : first <= end && (each <= piece || each <= end - first);
}
/* (the HUD's text face, scope and split screen's reticles, and the live score, at the heap's end) */
static unsigned long n64_hud_spare_bytes(void) { return spare + score; }
static unsigned long n64_live_score_bytes(void) { return score; }
static int n64_hud_give_back_score(void) { return score ? room += score, end += score, score = 0, 1 : 0; }
static void n64_live_score_return(void) { }
static void *n64_heap_end_take(unsigned long bytes) { return NULL; }
/* (there: how much of them lies at the heap's end) */
static int n64_hud_give_back_spare(void) { n64_hud_give_back_score(), room += spare, end += there, spare = there = 0; return 1; }
static unsigned long n64_heap_end_room(void) { return end; }
static void *load(void **address);
static void *n64_module_load_end(const char *path, const char *name, unsigned long margin, void **address)
{
	return room < whole + margin || end < whole ? NULL : load(address);
}
""" + "".join(line + "\n" for line in header.splitlines()) + "".join(
            line + "\n" for line in source.splitlines() if not line.startswith("#include")) + """
static int fake_display(const struct n64_particle_view *view, int *reads) { return made; }
static int fake_glows(const struct n64_particle_view *view, const struct n64_weapon_glow *glows, int count) { return 1; }
static void fake_end(int wait) { }
static const struct n64_weapon_details_entries fake = {fake_display, fake_glows, fake_end};
static void *load(void **address)
{
	*address = (void *)&fake;
	loads++, room -= whole;
	return &memory;
}
int main(void)
{
	char what;
	unsigned long value, frame = 1000;

	whole = DETAILS_ROOM;
	while (scanf(" %c %lu", &what, &value) == 2)
	{
		struct n64_particle_view world = {0}, own = {1};

		/* so many frames with a display's weapon in the hands (h), with
		another (o), and a grenade's star besides (s) */
		for (; (what == 'h' || what == 'o' || what == 's') && value; value--, frame++, now += 33)
		{
			if (what == 's')
				printf("%d ", n64_weapon_glow(&(struct n64_weapon_glow){.color = 1}));
			n64_weapon_details_draw(&world, frame);
			if (what == 'h' && n64_weapon_has_display(7, "weapons\\\\plasma rifle\\\\fp\\\\fp"))
				n64_weapon_display.model = 7;
			n64_weapon_details_draw(&own, frame);
		}
		if (what == 'r') room = value;
		if (what == 'u') spare = there = value;
		if (what == 'n') end = value;
		if (what == 'l') score = value;
		if (what == 'k') piece = value;
		if (what == 'p') printf("%lu ", score);
		/* a view's grenades (a), its charging weapons (w): how many it takes */
		if (what == 'a' || what == 'w')
		{
			int before = glow_count;

			while (value--)
				n64_weapon_glow(&(struct n64_weapon_glow){.color = what == 'a'});
			printf("%d ", glow_count - before);
		}
		if (what == 't') there = value;
		if (what == 'b') printf("%lu %lu ", n64_weapon_details_bytes(), spare);
		if (what == 'c') recording = value;
		if (what == 'm') made = value;
		if (what == 'e') n64_weapon_details_release();
		if (what == 'i') printf("in %d ", n64_weapon_details_in());
		if (what == 'g') printf("gave %d ", n64_weapon_details_give_back());
		printf("%d %d\\n", loads, frees);
	}
	return 0;
}
"""
        cls.room = 96 * 1024 + int(re.search(r"#define DETAILS_ROOM \((\d+) \* 1024\)", source)[1]) * 1024
        cls.folder = tempfile.TemporaryDirectory()
        path = Path(cls.folder.name) / "stub"
        path.with_suffix(".c").write_text(program)
        subprocess.run([CC, "-std=gnu11", "-O1", "-w", "-o", str(path), str(path.with_suffix(".c"))], check=True)
        cls.path = path

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def run_stub(self, text):
        """after each step how often the module was loaded and given back"""
        return subprocess.run([str(self.path)], input=text, check=True, capture_output=True, text=True).stdout.splitlines()

    def test_memory_only_while_such_a_weapon_is_held(self):
        self.assertEqual(self.run_stub("o 900 h 1 o 200 h 1 o 299 o 3 o 900 h 1"),
                         ["0 0", "1 0", "1 0", "1 0", "1 0", "1 1", "1 1", "2 1"])

    def test_only_into_spare_room(self):
        self.assertEqual(self.run_stub(f"r {self.room - 1} h 600 r {self.room} h 121"), ["0 0"] * 3 + ["1 0"])

    def test_the_huds_spare_is_free_to_it(self):
        """the HUD's text face, its scope and split screen's
        reticles stay where there is room beside them, and where they would
        not make it either"""
        for free, spare, loads, left in ((self.room, 7000, 1, 7000), (self.room - 1, 7000, 1, 0), (self.room - 7000, 7000, 1, 0),
                                         (self.room - 7001, 7000, 0, 7000), (self.room - 1, 0, 0, 0)):
            with self.subTest(free=free, spare=spare):
                self.assertEqual(self.run_stub(f"r {free} u {spare} h 1 b 0")[2:],
                                 [f"{loads} 0", f"{loads * (self.room - 96 * 1024)} {left} {loads} 0"])

    def test_the_live_score_goes_first_and_alone(self):
        """it is the last of the HUD's spare: the others stay where its room is
        enough, in all and at the heap's end; none goes where all would not do,
        but the score, where the end alone is short: what is free beside it may
        join the end with it"""
        need = self.room - 96 * 1024
        for short, loads, left, score in ((0, 1, 7000, 5000), (1, 1, 7000, 0), (5000, 1, 7000, 0), (5001, 1, 0, 0),
                                          (12000, 1, 0, 0), (12001, 0, 7000, 5000)):
            for what, room in (("r", self.room), ("n", need)):
                with self.subTest(short=short, what=what):
                    self.assertEqual(self.run_stub(f"{what} {room - short} u 7000 l 5000 h 1 b 0 p 0")[3:],
                                     [f"{loads} 0", f"{loads * need} {left} {loads} 0",
                                      f"{score if what == 'r' or loads else 0} {loads} 0"])

    def test_the_live_score_stays_where_it_could_not_come_back(self):
        """a try needs a free piece of 16 KB beside it, for its link when it comes back; not where its room is sure to do"""
        need = self.room - 96 * 1024
        for piece, score in ((16 * 1024, 0), (16 * 1024 - 1, 5000)):
            with self.subTest(piece=piece):
                self.assertEqual(self.run_stub(f"k {piece} n {need - 5001} l 5000 h 1 p 0")[-1], f"{score} 0 0")
                self.assertEqual(self.run_stub(f"k {piece} n {need} r {self.room - 1} u 7000 l 5000 h 1 b 0 p 0")[-2:], [f"{need} 7000 1 0", "0 1 0"])

    def test_given_back_at_once_and_away_for_a_while(self):
        # (after 10 seconds, 305 frames here, then 20, 40, 80 and 80)
        steps = "h 5 " + "".join(f"g 0 h {n} h 3 " for n in (302, 605, 1211, 2423, 2423))
        out = self.run_stub(steps)
        self.assertEqual(out[0], "1 0")
        for k in range(5):
            self.assertEqual(out[1 + 3 * k:4 + 3 * k], [f"gave 1 {k + 1} {k + 1}", f"{k + 1} {k + 1}", f"{k + 2} {k + 1}"])

    def test_given_back_unseen(self):
        """nobody saw it go: again 120 frames after the last display"""
        self.assertEqual(self.run_stub("h 5 o 20 g 0 h 99 h 1"), ["1 0", "1 0", "gave 1 1 1", "1 1", "2 1"])

    def test_given_back_with_the_map(self):
        self.assertEqual(self.run_stub("h 5 e 0 o 1 h 1"), ["1 0", "1 1", "1 1", "2 1"])

    def test_the_huds_spare_at_the_heaps_end(self):
        """the heap has the room, but not at its end: they go if the end can be
        long enough with them; if it was not, they stay from then on in that map"""
        need = self.room - 96 * 1024
        for end, there, loads, left in ((need, 0, 1, 7000), (need - 1, 7000, 1, 0), (need - 7000, 7000, 1, 0), (need - 7001, 7000, 0, 7000)):
            with self.subTest(end=end, there=there):
                self.assertEqual(self.run_stub(f"n {end} u 7000 t {there} h 1 b 0")[3:],
                                 [f"{loads} 0", f"{need * loads} {left} {loads} 0"])
        lines = self.run_stub(f"n {need - 1} u 7000 t 0 h 1 b 0 u 7000 h 600 b 0 e 0 h 1 b 0")
        self.assertEqual([lines[4], lines[7], lines[-1]], ["0 0 0 0", "0 7000 0 0", f"{need} 0 1 0"])

    def test_in_a_recording_with_the_next_view(self):
        self.assertEqual(self.run_stub("h 5 c 1 g 0 c 0 h 1 h 200"),
                         ["1 0", "1 0", "gave 0 1 0", "1 0", "1 1", "1 1"])
        # (owed, it stands for no grenade's dot any more: 0 for the star too)
        self.assertEqual(self.run_stub("h 5 i 0 c 1 g 0 i 0 a 1 c 0 s 1 i 0")[1::3], ["in 1 1 0", "in 0 1 0", "0 1 1"])

    def test_a_glow_brings_the_module_too(self):
        """a dot stands in for it while the module is out (0); the memory goes
        300 frames after the last"""
        self.assertEqual(self.run_stub("s 3 o 300 o 1 s 2"), ["0 1 1 1 0", "1 0", "1 1", "0 1 2 1"])

    def test_sixteen_players_and_their_grenades(self):
        """however many grenades a view has, each player's weapon keeps its glow"""
        self.assertEqual([line.split()[0] for line in self.run_stub("a 40 w 16 o 1 w 16 a 40 o 1 a 3")],
                         ["12", "16", "1", "16", "12", "1", "3"])

    def test_a_weapon_without_one_in_this_map(self):
        """not asked for again, so its memory goes; the next map asks anew"""
        self.assertEqual(self.run_stub("m 0 h 1 h 299 h 5 h 900 m 1 h 9 e 0 h 1"),
                         ["0 0", "1 0", "1 0", "1 1", "1 1", "1 1", "1 1", "1 1", "2 1"])


class HeapEndTests(unittest.TestCase):
    """n64_main.c's two functions, compiled here over an end of the heap that
    is a number: the module and its data split no free piece"""

    def run_heap(self, text):
        source = (ROOT / "port/n64/src/n64_main.c").read_text()
        start = source.index("static unsigned long end_taken;")
        program = """
#include <stdio.h>
#include <stddef.h>
#define _REENT NULL
static char memory[1 << 20] __attribute__((aligned(4096))), *__heap_end, *__heap_top = memory + 65536;
struct mallinfo { size_t arena; };
struct mallinfo __malloc_current_mallinfo;
#define MALLOC_PAGE 4096UL
#define MALLOC_MINSIZE 16UL
#define TOP (memory + 8192)
#define top_chunk (*(unsigned long *)(TOP + 4))
static unsigned long n64_heap_top(char **start) { *start = TOP; return top_chunk; }
static int _malloc_trim_r(void *reent, size_t pad)
{
	unsigned long pages = (top_chunk - 16 + 4095) / 4096 * 4096 - 4096;

	__heap_end -= pages, top_chunk -= pages, __malloc_current_mallinfo.arena -= pages;
	return 1;
}
static void *sbrk(int bytes) { __heap_end += bytes; return __heap_end - bytes; }
static void *sbrk_top(int bytes)
{
	if (__heap_top - bytes < __heap_end)
		return (void *)-1;
	return __heap_top -= bytes;
}
""" + source[start:source.index("\n}\n", source.index("void n64_heap_end_part(void)")) + 3] + """
int main(void)
{
	char what;
	unsigned long value;

	top_chunk = 40960, __heap_end = TOP + top_chunk;
	while (scanf(" %c %lu", &what, &value) == 2)
	{
		/* (a top chunk of that size, the heap's end after it) */
		if (what == 's')
			top_chunk = value, __heap_end = TOP + value;
		char *place = what == 't' ? n64_heap_end_take(value) : what == 'r' ? memory + n64_heap_end_room() : NULL;

		if (what == 'g')
			n64_heap_end_give();
		if (what == 'p')
			n64_heap_end_part();
		printf("%d %d %d %d %d\\n", place ? (int)(place - memory) : -1, (int)(__heap_top - memory), (int)top_chunk,
			(int)(__heap_top - __heap_end), (int)__malloc_current_mallinfo.arena);
	}
	return 0;
}
"""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "heap"
            path.with_suffix(".c").write_text(program)
            subprocess.run([CC, "-std=gnu11", "-O1", "-w", "-o", str(path), str(path.with_suffix(".c"))], check=True)
            return subprocess.run([str(path)], input=text, check=True, capture_output=True, text=True).stdout.splitlines()

    def test_from_the_end_and_all_back_at_once(self):
        """(place, end, top chunk, room above it, malloc's own total): what is
        left of the room is the top chunk's, so the two are one piece; by whole
        pages, or malloc's next extension closes the old top chunk off"""
        lines = self.run_heap("t 10000 t 1 t 1300 g 0 g 0 t 64")
        self.assertEqual(lines, ["55488 55488 45056 2240 4096", "55424 55424 45056 2176 4096", "54080 54080 45056 832 4096",
                                 "-1 65536 57344 0 16384", "-1 65536 57344 0 16384", "65472 65472 53248 4032 12288"])
        for line in lines:
            _, end, top, room, _ = map(int, line.split())
            self.assertEqual((8192 + top + room, top % 4096), (end, 0))
            self.assertLess(room, 4096)

    def test_the_top_chunk_makes_room_first(self):
        self.assertEqual(self.run_heap("t 16384 t 1 t 36000 t 40000 g 0"),
                         ["49152 49152 40960 0 0", "49088 49088 36864 4032 -4096", "13056 13056 4096 768 -36864",
                          "-1 13056 4096 768 -36864", "-1 65536 57344 0 16384"])

    def test_the_room_it_tells(self):
        """as much as can be taken, and no more: with the room joined to the
        top chunk and apart, and at a top chunk of each size about a page's"""
        for before in ("", "t 10000 ", "t 10000 g 0 ", "t 30000 "):
            for top in (40960, 12304, 8208, 4112, 4104, 24):
                start = f"s {top} {before}"
                room = int(self.run_heap(start + "r 0")[-1].split()[0])
                with self.subTest(before=before, top=top):
                    self.assertNotEqual(self.run_heap(f"{start}t {room & ~63}")[-1].split()[0], "-1")
                    self.assertEqual(self.run_heap(f"{start}t {(room & ~63) + 1}")[-1].split()[0], "-1")

    def test_the_room_apart_again_for_the_display(self):
        self.assertEqual(self.run_heap("p 0 t 10000 g 0 p 0 p 0"),
                         ["-1 65536 40960 16384 0", "55488 55488 45056 2240 4096", "-1 65536 57344 0 16384",
                          "-1 65536 4096 53248 -36864", "-1 65536 4096 53248 -36864"])

    def test_only_the_details_and_before_the_display(self):
        """two that take from it could not give back apart; and the display's
        own blocks at the end go back in their order"""
        users = sorted(p.name for p in (ROOT / "port/n64").rglob("*.c") if "n64_heap_end_take(" in p.read_text(encoding="latin-1") or
                       "n64_module_load_end(" in p.read_text(encoding="latin-1"))
        self.assertEqual(users, ["n64_main.c", "n64_module.c", "n64_weapon_details_stub.c"])
        source = (ROOT / "port/n64/src/n64_render.c").read_text()
        body = source[source.index("void game_display_close(void)\n{"):]
        self.assertLess(body.index("n64_weapon_details_give_back();"), body.index("n64_heap_end_part();"))
        self.assertLess(body.index("n64_heap_end_part();"), body.index("\tdisplay_close();"))
        module = (ROOT / "port/n64/src/n64_module.c").read_text()
        self.assertRegex(module, r"if \(!linked\)\s*\{\s*if \(at_end\)\s*n64_heap_end_give\(\);")


class GiveWayTests(unittest.TestCase):
    """before any model is refused or pushed out for want of room, the displays
    give theirs back (n64_render.c)"""

    def setUp(self):
        self.source = (ROOT / "port/n64/src/n64_render.c").read_text()

    def body(self, start):
        i = self.source.index(start)
        return self.source[i:self.source.index("\n}\n", i)]

    def test_every_model(self):
        """first and alone, but for the live score alone before them; a model
        that nothing else gives way to is refused after them
        (test_n64_hud_program.py runs it)"""
        give = self.body("static __attribute__((cold, noinline)) int model_give_way(unsigned long size)\n{")
        self.assertRegex(give, r"\{\s*if \(n64_hud_give_back_score\(\) \|\| n64_weapon_details_give_back\(\)\)\s*return 1;\s*if \(loading_lowest")
        body = self.body("static int load_model(int index, int tier, int gun_first)\n{")
        room = body.index("if (short_of_heap && model_give_way(")
        self.assertLess(room, body.index("if (loading_lowest || loading_far)\n", room))
        self.assertLess(room, body.index("drop_model(", room))

    def test_with_the_huds_spare(self):
        """all that asks for those (n64_hud_give_back_spare,
        n64_hud_spare_bytes, n64_hud_release_spare) has the displays' too"""
        hud = (ROOT / "port/n64/src/n64_hud.c").read_text()
        for start, call in (("int n64_hud_give_back_spare(void)\n{", "n64_weapon_details_give_back()"),
                            ("unsigned long n64_hud_spare_bytes(void)\n{", "n64_weapon_details_bytes()"),
                            ("void n64_hud_release_spare(void)\n{", "n64_weapon_details_release();")):
            body = hud[hud.index(start):]
            self.assertIn(call, body[:body.index("\n}\n")])

    def test_the_hands_have_none(self):
        """a gun is drawn without a tint, the hands with their player's"""
        source = (ROOT / "port/n64/game/n64_render_game.c").read_text()
        self.assertEqual(re.findall(r"if \((.*)\)\s+first_person_display\(", source), ["!tint"])
        source = (ROOT / "source/interface/first_person_weapons.c").read_text(encoding="latin-1")
        tints = re.findall(r"n64_first_person_model_draw\((?!long)([^;]*)\);", source)
        self.assertEqual([tint.split(",")[-1].strip() for tint in tints].count("NULL"), 1, tints)


class GlowTests(unittest.TestCase):
    def setUp(self):
        self.source = source = (ROOT / "port/n64/src/n64_weapon_details.c").read_text()
        # (its texels each way, how far it reaches, what is taken off)
        self.pictures = []
        for name, width, part, taken in (("whole", 24, 1, 0.035), ("cut", 40, 0.76, 0.08), ("middle", 32, 11 / 24, 0.3)):
            table = source.split("%s_star[%d * %d]" % (name, width, width))[1].split("};")[0]
            star = [int(v, 16) for v in re.findall(r"0x(\w{2})\b", table)]
            self.assertEqual(len(star), width * width)
            self.pictures.append((star, width, part, taken))

    def test_the_star(self):
        """the program's pictures are what their comment says"""
        for star, width, part, taken in self.pictures:
            self.assertEqual(max(star), 255)
            for at, texel in enumerate(star):
                x, y = (at % width + 0.5) * 2 / width - 1, (at // width + 0.5) * 2 / width - 1
                out = math.hypot(x, y)
                # (nothing at the rim: no line where the picture ends)
                if out > 0.985:
                    self.assertEqual(texel, 0, (width, at % width, at // width))
                    continue
                r = math.hypot(x * part - 0.013, y * part + 0.028)
                round_part = 0.49 * math.exp(-(r / 0.4) ** 4.5) + 0.45 * math.exp(-(r / 0.6) ** 2)
                fade = min((0.985 - out) / 0.185, 1)
                # (the rays only add to it, its rounded foot takes up to 0.08)
                self.assertGreaterEqual(texel / 255 + 0.09, (round_part - taken) / (1 - taken) * fade * fade * (3 - 2 * fade),
                                        (width, at % width, at // width))

    def test_how_it_is_drawn(self):
        """one byte a texel, each picture at its own width, the colour made
        from the strength"""
        self.assertIn("#define STAR_COLOR RDPQ_COMBINER1((TEX0, ENV, TEX0, PRIM), (TEX0, 0, PRIM, 0))\n", self.source)
        self.assertRegex(self.source, r"\[STAR_LIGHT\] = \{STAR_COLOR, .*MODE_BLENDED\},")
        self.assertEqual(re.findall(r"surface_make_linear\(\(void \*\)forms\[form\]\.picture, (\w+), ", self.source), ["FMT_I8"])
        rows = self.source.split("forms[] =\n{")[1].split("};")[0]
        rows = [(float(part) / float(whole or 1), int(width), picture) for part, whole, width, picture in
                re.findall(r"\{([\d.]+)f(?: / ([\d.]+)f)?, (\d+), (\w+)\}", rows)]
        self.assertEqual(rows, [(1, 24, "whole_star"), (0.76, 40, "cut_star"), (11 / 24, 32, "middle_star")])

    def test_a_grenades_middle_is_larger(self):
        """where only the middle is drawn: as much light as with its outer
        part, over dark ground"""
        self.assertIn("#define MIDDLE_LARGER 1.15f\n", self.source)
        self.assertRegex(self.source, r"if \(form == MIDDLE_ALONE\)\s+across \*= MIDDLE_LARGER;")

    def test_no_dark_ring(self):
        """the pistol's colour at each strength, as the RDP counts: over a
        bright ground one below the pale green would be a dark ring"""
        found = re.search(r"less\[k\] = pale\[k\] \+ 255 - full - \(pale\[k\] > 192 \? \(pale\[k\] - 192\) \* (\d+) : "
                          r"!glow->color\);", self.source)
        less = [pale - ((pale - 192) * int(found[1]) if pale > 192 else 1) for pale in (0x59, 0xFF, 0x55)]
        for prim, env in zip((0x59, 0xFF, 0x55), less):
            sums = [((s - env) * s + (prim << 8) + 128) >> 8 for s in range(256)]
            self.assertGreaterEqual(min(sums), prim - 17)
            if prim < 0xFF:
                # (white only where the star is strong: no larger than Halo's)
                self.assertLess(sums[224], 220)
            # (the RDP takes 256 to 383 for 255, and more for 0)
            self.assertLessEqual(max(sums), 383)
            self.assertGreaterEqual(sums[255], 254)

    def test_a_grenades_first_touch(self):
        """the renderer's number for the flag is the projectiles' own"""
        own = (ROOT / "source/items/projectiles.c").read_text()
        ours = (ROOT / "port/n64/game/n64_render_game.c").read_text()
        self.assertEqual(re.search(r"_projectile_collided_once_bit = (\d+)", own)[1],
            re.search(r"#define PROJECTILE_COLLIDED_ONCE_BIT (\d+)", ours)[1])

    def test_a_grenades_light_does_not_flicker(self):
        """what changes with each tick turns the star, and nothing else"""
        self.assertEqual([line.strip() for line in self.source.splitlines() if "->turn" in line],
                         ["fm_sincosf(glow->turn * (6.2831853f / 65536.f), &s, &c);"])

    def test_a_turned_star_has_no_edge(self):
        """a plasma grenade's star is turned with each tick, so any way out of
        its middle may meet the edge of what is drawn: there each picture
        holds no more than a step of the picture's 31"""
        for star, width, part, taken in self.pictures:
            for degree in range(360):
                x = width / 2 - 0.5 + width / 2 * math.cos(math.radians(degree))
                y = width / 2 - 0.5 + width / 2 * math.sin(math.radians(degree))
                left, top = min(max(int(x), 0), width - 2), min(max(int(y), 0), width - 2)
                s, t = min(max(x - left, 0), 1), min(max(y - top, 0), 1)
                found = sum(star[(top + j) * width + left + i] * (s if i else 1 - s) * (t if j else 1 - t)
                            for i in (0, 1) for j in (0, 1))
                self.assertLessEqual(found, 255 / 31, (width, degree))


class GrenadeStarTests(unittest.TestCase):
    def test_a_view_keeps_it(self):
        """a small grenade far away is left out by a view's first look, its
        star is not"""
        source = (ROOT / "port/n64/game/n64_render_game.c").read_text()
        self.assertRegex(source, r"else\s+sift_objects\(kept\);")
        self.assertRegex(source, r"n64_render_sift\(.*\);\s+if \(n64_grenade_count\)\s+for \(.*\)\s+"
                         r"kept\[i\] \|= frame_object_stars\[i\];")

    def test_its_dot_where_the_module_goes_in_the_same_view(self):
        """asked for, a star has its dot all the same: an object drawn after
        the grenade may take the module's memory"""
        source = (ROOT / "port/n64/game/n64_render_game.c").read_text()
        self.assertRegex(source, r"\tframe_object_dots\[i >> 5\] \|= 1UL << \(i & 31\);\s+if \(n64_weapon_glow\(&star\)\)\s+"
                         r"frame_object_lit\[i >> 5\] \|= 1UL << \(i & 31\);")
        self.assertIn("frame_object_dots[i] = frame_object_lit[i] = 0;", source)
        start = source.index("int n64_projectile_dot_next(\n")
        program = """
#include <stdio.h>
struct frame_object { long object_index; int motion; struct { float center[3]; } n64; };
struct object { long definition_index; };
static struct { int frame_index; } render;
static struct frame_object frame_objects[96];
static int frame_objects_frame, frame_object_count = 96, in;
static unsigned long frame_object_dots[3] = {1UL << 3 | 1UL << 4, 0, 1UL << 31}, frame_object_lit[3] = {1UL << 4, 0, 1UL << 31};
static int n64_weapon_details_in(void) { return in; }
static void n64_vehicle_smooth_point(long index, float *at) { }
static struct object *object_get(long index) { static struct object object; return &object; }
static unsigned long n64_projectile_dot_color(long definition) { return 7; }
""" + source[start:source.index("\n}\n", start) + 3] + """
int main(void)
{
	for (in = 0; in < 2; in++)
	{
		int cursor = 0;
		float at[3];
		unsigned long color;

		while (n64_projectile_dot_next(&cursor, at, &color))
			printf("%d ", cursor - 1);
		printf("\\n");
	}
	return 0;
}
"""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "dots"
            path.with_suffix(".c").write_text(program)
            subprocess.run([CC, "-std=gnu11", "-O1", "-w", "-o", str(path), str(path.with_suffix(".c"))], check=True)
            out = subprocess.run([str(path)], check=True, capture_output=True, text=True).stdout.splitlines()
        self.assertEqual([line.split() for line in out], [["3", "4", "95"], ["3"]])

    def test_its_particles_random_numbers_are_drawn(self):
        # (whatever draws the next ones -- a dead player's camera, by which a
        # bot is seen or not, posed often or not -- must get those it got
        # without the star, or the game goes another way: the loop that draws
        # them runs to its end, and only its last step asks for the star)
        body = (ROOT / "source/effects/effects.c").read_text(encoding="latin-1")
        body = body[body.index("static void effect_generate_particles(\n\tstruct effect_datum *effect)\n{"):]
        body = body[:body.index("\n}\n")]
        self.assertEqual([line.strip() for line in body.splitlines() if "starred" in line],
                         ["boolean starred = n64_grenade_starred(effect->object_index);",
                          "if (!starred || first_person)"])
        last = body.index("if (!starred || first_person)")
        self.assertRegex(body[last:], r"\Aif \(.*\)\s+n64_particle_spawn\(&spawn\);\s+}")
        self.assertLess(body.rindex("get_global_local_random_seed_address()"), last)


class GlassTests(unittest.TestCase):
    """an atlas half of which, dark blue, a part uses, the rest white"""

    def setUp(self):
        self.atlas = Image.new("RGBA", (32, 32), (255, 255, 255, 255))
        self.atlas.paste((4, 26, 37, 255), (0, 0, 16, 32))
        self.vertices = [(0, (0.0, 0.0, 0.0), uv, 1.0, (1.0, 0.0, 0.0)) for uv in ((0.0, 0.0), (0.5, 0.0), (0.5, 1.0))]
        self.converter = models.ModelConverter.__new__(models.ModelConverter)

    def lit(self, green, colour=(0.0, 0.5, 1.0)):
        with mock.patch.object(self.converter, "change_mask", create=True,
                               new=lambda multipurpose, size, channel: Image.new("L", size, green)):
            return self.converter.lit_grey(self.atlas, (5, colour), self.vertices, [(0, 1, 2)])

    def test_the_tint_is_the_glasss_own(self):
        grey, colour = self.lit(128)
        shown = [grey.getpixel((3, 3)) * c for c in colour]
        for value, expected in zip(shown, (4, 26 * 1.25, 37 * 1.5)):
            self.assertAlmostEqual(value, expected, delta=1.5)
        self.assertEqual(grey.getpixel((3, 3)), 255)

    def test_a_part_without_its_own_light_stays(self):
        self.assertIsNone(self.lit(10))

    def test_an_empty_map_of_the_light(self):
        # (the PC maps': no light and no alpha; a map that only holds no
        # light has its alpha)
        self.assertEqual(self.lit(0), self.lit(models.OWN_LIGHT_LOST))
        # (a Custom Edition map's weapon stays as its maker made it)
        with mock.patch.object(self.converter, "custom", True):
            self.assertIsNone(self.lit(0))
        with mock.patch.object(self.converter, "change_mask", create=True,
                               new=lambda multipurpose, size, channel: Image.new("L", size, 255 if channel == "A" else 0)):
            self.assertIsNone(self.converter.lit_grey(self.atlas, (5, (0.0, 0.5, 1.0)), self.vertices, [(0, 1, 2)]))


if __name__ == "__main__":
    unittest.main()
