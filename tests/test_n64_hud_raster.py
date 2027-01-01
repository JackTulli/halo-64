"""Halo's HUD art drawn for the N64's pixels (tools/n64/hud_raster.py,
hud.py's sets) without game data, on made-up art: a rifle's three rows of
rounds, a row of health cells, a ring, a font's letters. At each of the four
widths (320 and 640 across, 4:3 and WIDESCREEN): rows of like rounds have one
height and one gap, every round one width and a clear column from the next;
a spent round leaves no pixel, whatever is left; a cell is outlined, its
inside kept; a thin line stays whole and a ring open; a font's letters stand
on one line. The packed crops of the WIDESCREEN sets hold the same quads as
the others', and the prune tool keeps every set's sprites."""
import hashlib
import itertools
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image, ImageDraw

from tools.n64 import hud, hud_raster

ACROSS = {"640": 1.0, "640 WIDESCREEN": 0.75, "320": 0.5, "320 WIDESCREEN": 0.375}


def rifle():
    """an image of 256x32: three rows of 20 rounds, each 4 texels wide of 11,
    leaning a texel, 7, 8 and 7 lines tall; the fill order runs up the rows"""
    img = Image.new("RGBA", (256, 32), (0, 0, 0, 0))
    for row, (top, tall) in enumerate(((1, 7), (11, 8), (22, 7))):
        for k in range(20):
            order = 250 - 4 * (20 * row + k)
            for y in range(tall):
                for x in range(4):
                    img.putpixel((10 + 11 * k + x - y // 4, top + y), (order,) * 3 + (255,))
    return img


def cells():
    """an image of 128x16: 8 cells of 12x10 texels, 13 apart, an outline two
    texels wide, the inside half as strong"""
    img = Image.new("RGBA", (128, 16), (0, 0, 0, 0))
    for k in range(8):
        for y in range(10):
            for x in range(12):
                edge = x in (0, 1, 10, 11) or y in (0, 1, 8, 9)
                img.putpixel((8 + 13 * k + x, 2 + y), (240 - 20 * k,) * 3 + (255 if edge else 127,))
    return img


def frame(x, lean, top, ink=255, fill=45):
    """an image of 64x16, a shape alone: a frame whose left side leans lean
    texels to the right, and a wedge beside it from row top on, its right side
    two empty texels from the frame's"""
    img = Image.new("L", (64, 16), 0)
    draw = ImageDraw.Draw(img)
    draw.polygon([(x, 0), (60, 0), (60, 13), (x + lean, 13)], outline=ink, fill=fill)
    left = [next(i for i in range(64) if img.getpixel((i, y))) for y in range(14)]
    draw.line([(0, top), (left[top] - 3, top)], fill=255)
    draw.line([(0, top), (left[12] - 5, 12), (left[12] - 3, 12)], fill=255)
    for y in range(top, 13):
        img.putpixel((left[y] - 3, y), 255)
    return img


def ink(img):
    """{fill order: its pixels (y, x)} of a drawn meter"""
    out = {}
    for i, (order, _, _, shown) in enumerate(img.getdata()):
        if shown:
            out.setdefault(order, set()).add((i // img.width, i % img.width))
    return out


def box(pixels):
    ys, xs = [p[0] for p in pixels], [p[1] for p in pixels]
    return min(ys), min(xs), max(ys) + 1, max(xs) + 1


class MeterTest(unittest.TestCase):
    def test_rounds(self):
        source = rifle()
        for name, across in ACROSS.items():
            with self.subTest(name):
                made = hud_raster.meter(source, across, [(0, 0, 256, 32)])
                self.assertEqual(made.size, (round(256 * across), 16))
                parts = ink(made)
                self.assertEqual(sorted(parts), [250 - 4 * k for k in reversed(range(60))], "a round lost or mixed")
                boxes = [[box(parts[250 - 4 * (20 * row + k)]) for k in range(20)] for row in range(3)]
                for row in boxes:
                    self.assertEqual({b[:1] + b[2:3] for b in row}, {row[0][:1] + row[0][2:3]}, "a round off its row")
                    self.assertEqual(len({b[3] - b[1] for b in row}), 1, "rounds of two widths")
                heights = {row[0][2] - row[0][0] for row in boxes}
                gaps = {b[0][0] - a[0][2] for a, b in zip(boxes, boxes[1:])}
                self.assertEqual(heights, {3})
                self.assertEqual(len(gaps), 1, "rows with two gaps")
                self.assertGreaterEqual(min(gaps), 1)
                # (each line of a row: a clear pixel between two rounds)
                for row in range(3):
                    for k in range(19):
                        left, right = parts[250 - 4 * (20 * row + k)], parts[250 - 4 * (20 * row + k + 1)]
                        for y in {p[0] for p in left}:
                            self.assertGreater(min(x for yy, x in right if yy == y) -
                                               max(x for yy, x in left if yy == y), 1)

    def test_cells(self):
        source = cells()
        for name, across in ACROSS.items():
            with self.subTest(name):
                made = hud_raster.meter(source, across, [(0, 0, 128, 16)])
                parts = ink(made)
                self.assertEqual(sorted(parts), [240 - 20 * k for k in reversed(range(8))])
                boxes = [box(parts[240 - 20 * k]) for k in range(8)]
                self.assertEqual(len({(b[0], b[2], b[3] - b[1]) for b in boxes}), 1, "cells of two sizes")
                self.assertEqual(len({b[1] - a[3] for a, b in zip(boxes, boxes[1:])}), 1, "uneven gaps")
                for y0, x0, y1, x1 in boxes:
                    for y in range(y0, y1):
                        for x in range(x0, x1):
                            edge = y in (y0, y1 - 1) or x in (x0, x1 - 1)
                            self.assertEqual(made.getpixel((x, y))[3], 255 if edge else round(255 * hud_raster.INSIDE))

    def test_partly_covered_part_keeps_one_order(self):
        """a lone part's pixels all have its own fill order, at its edges
        too: one empty texel beside it would lower a mean"""
        source = Image.new("RGBA", (64, 32), (0, 0, 0, 0))
        for y in range(5, 26):
            for x in range(7, 20):
                source.putpixel((x, y), (200, 200, 200, 255))
        for across in ACROSS.values():
            self.assertEqual(set(ink(hud_raster.meter(source, across, []))), {200})


    def test_bar_has_no_holes(self):
        """a bar whose fill order runs fast at one end (Halo's: 5 to 9 a
        texel) stays one piece"""
        source = Image.new("RGBA", (128, 16), (0, 0, 0, 0))
        order = 250
        for x in range(8, 120):
            for y in range(4, 10):
                source.putpixel((x, y), (order,) * 3 + (180,))
            order -= (6, 5, 6, 9)[x % 4] if x < 24 else x % 2
        for name, across in ACROSS.items():
            with self.subTest(name):
                made = hud_raster.meter(source, across, [(0, 0, 128, 16)])
                shown = [[made.getpixel((x, y))[3] for x in range(made.width)] for y in range(made.height)]
                rows = [row for row in shown if any(row)]
                self.assertEqual(len(rows), 3)
                for row in rows:
                    lit = [x for x, v in enumerate(row) if v]
                    self.assertEqual(lit, list(range(lit[0], lit[-1] + 1)), "a hole in the bar")
                    self.assertGreaterEqual(len(lit), int(112 * across))


class ShapeTest(unittest.TestCase):
    def test_thin_line_and_ring(self):
        source = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        for x in range(4, 60):
            source.putpixel((x, 5), (255, 255, 255, 255))
        for y in range(20, 30):
            for x in range(20, 30):
                if y in (20, 21, 28, 29) or x in (20, 21, 28, 29):
                    source.putpixel((x, y), (255, 255, 255, 255))
        for name, across in ACROSS.items():
            with self.subTest(name):
                wide = across >= 0.75
                averaged = hud.halve(source, True, wide, across in (0.75, 0.375))
                made = hud_raster.shape(source, averaged)
                self.assertEqual(made.size, (round(64 * across), 32))
                alpha = made.getchannel("A")
                line = [alpha.getpixel((x, 2)) for x in range(round(6 * across), round(58 * across))]
                self.assertEqual(set(line), {255}, "a thin line not solid")
                solid = [[alpha.getpixel((x, y)) >= 128 for x in range(made.width)] for y in range(8, 18)]
                mask = [sum(1 << x for x, v in enumerate(row) if v) for row in solid]
                self.assertEqual(len(hud_raster.holes(mask, made.width)), 1, "the ring closed")

    def test_a_frame_stays_closed_beside_a_line(self):
        """two lines two empty texels apart (the shield bar's frame and the arrow on its left) are not on neighbouring
        pixels at 320 across, and the frame is not cut open for it: a pixel moves where none can go"""
        for across, leans in ((0.5, range(7)), (0.375, range(3, 7))):
            width = round(64 * across)
            # (a dim frame and one round a soft area: the pixel that moved is as strong as its line)
            for lean, x, top, look in itertools.product(leans, (10, 11), (2, 3, 4), ({}, {"ink": 140}, {"fill": 120})):
                with self.subTest(across=across, lean=lean, x=x, top=top, **look):
                    img = frame(x, lean, top, **look)
                    art = hud_raster.Art([[img.getpixel((x, y)) / 255 for x in range(64)] for y in range(16)])
                    self.assertEqual((len(art.strokes), len(art.holes)), (2, 2))
                    rows = hud_raster.integrity(art, 8, width, hud_raster.soft_areas(art))
                    on = hud_raster.mask_of(rows, 0.5)
                    self.assertEqual(len(hud_raster.parts(on, width)), 2, "the two touch")
                    two = hud_raster.parts(on, width)
                    self.assertTrue(all(hud_raster.holes(part, width) for part in two), "one is cut open")
                    tones = [{round(rows[y][x] * 255) for y, bits in enumerate(part) for x in hud_raster.columns(bits)}
                             for part in two]
                    self.assertEqual(sorted(tones, key=min), [{look.get("ink", 255)}, {255}])

    def test_a_frame_with_no_room_is_cut_as_before(self):
        """where no pixel can move, the two are still parted, by the least covered pixels and no more of them"""
        cut = 0
        for lean, x, top in itertools.product(range(3), (10, 11), (2, 3, 4)):
            img = frame(x, lean, top)
            art = hud_raster.Art([[img.getpixel((x, y)) / 255 for x in range(64)] for y in range(16)])
            rows = hud_raster.integrity(art, 8, 24)
            on = hud_raster.mask_of(rows, 0.5)
            two = hud_raster.parts(on, 24)
            self.assertEqual(len(two), 2)
            if not all(hud_raster.holes(part, 24) for part in two):
                art.rings = [0, 0]
                self.assertEqual(rows, hud_raster.integrity(art, 8, 24))
                cut += 1
        self.assertTrue(cut)

    def test_soft_areas_keep_their_tone(self):
        """the motion sensor, a disc half as strong as the cone in it: both
        keep their tones. A sight's side bar, half as strong as the line
        beside it, a texel wide: the bar keeps its tone, the line is solid
        and whole. A letter beside them is solid"""
        sensor = Image.new("RGBA", (64, 64), (255, 255, 255, 0))
        draw = ImageDraw.Draw(sensor)
        draw.ellipse((20, 24, 43, 47), fill=(255, 255, 255, 128))
        draw.polygon(((32, 36), (24, 25), (40, 25)), fill=(255, 255, 255, 255))
        draw.rectangle((2, 55, 2, 63), fill=(255, 255, 255, 255))
        sight = Image.new("RGBA", (64, 64), (255, 255, 255, 0))
        draw = ImageDraw.Draw(sight)
        draw.rectangle((0, 0, 20, 63), fill=(255, 255, 255, 128))
        draw.rectangle((21, 0, 21, 63), fill=(255, 255, 255, 255))
        for name, across in ACROSS.items():
            with self.subTest(name):
                def drawn(source):
                    averaged = hud.halve(source, True, across >= 0.75, across in (0.75, 0.375))
                    return hud_raster.shape(source, averaged).getchannel("A")

                alpha = drawn(sensor)
                cone, disc, letter = ((int(x * across), y) for x, y in ((32, 14), (32, 21), (2, 29)))
                self.assertGreaterEqual(alpha.getpixel(cone), 230)
                self.assertAlmostEqual(alpha.getpixel(disc), 128, delta=4)
                self.assertEqual(alpha.getpixel(letter), 255)
                alpha = drawn(sight)
                for y in range(alpha.height):
                    row = [alpha.getpixel((x, y)) for x in range(alpha.width)]
                    self.assertEqual(max(row), 255, "the line broken")
                    self.assertLessEqual(row.count(255), 2)
                    for v in row[:int(20 * across) - 1]:
                        self.assertAlmostEqual(v, 128, delta=4)

    def test_dim_strokes_stay_dim(self):
        """a reticle's ring of ticks half as strong as its wedges: as strong
        as in the art, and none of them lost"""
        source = Image.new("RGBA", (64, 64), (255, 255, 255, 0))
        draw = ImageDraw.Draw(source)
        draw.polygon(((26, 63), (38, 63), (32, 44)), fill=(255, 255, 255, 255))
        for k in range(6):
            draw.rectangle((4 + 10 * k, 8, 5 + 10 * k, 15), fill=(255, 255, 255, 135))
        for name, across in ACROSS.items():
            with self.subTest(name):
                averaged = hud.halve(source, True, across >= 0.75, across in (0.75, 0.375))
                alpha = hud_raster.shape(source, averaged).getchannel("A")
                ticks = [alpha.getpixel((x, 5)) for x in range(alpha.width)]
                self.assertEqual(max(ticks), 135)
                self.assertGreaterEqual(ticks.count(135), 6)
                self.assertEqual(alpha.getpixel((int(32 * across), 30)), 255)

    def test_letters_stand_on_one_line(self):
        """capitals of 13 lines over a baseline: every letter's first and
        last row the same, a clear column after each"""
        def glyph(rows):
            return (len(rows[0]) + 1, len(rows[0]), len(rows), 0, len(rows),
                    bytes(255 if c == "#" else 0 for row in rows for c in row))

        letters = [glyph(["##......"] * 11 + ["########"] * 2), glyph(["########"] * 2 + ["...##..."] * 11),
                   glyph(["########"] * 2 + ["##....##"] * 9 + ["########"] * 2)]
        for name, across in ACROSS.items():
            with self.subTest(name):
                places = set()
                for g in letters:
                    rows, left, above, advance = hud_raster.letter(13, 4, g, across)
                    places.add((above, above - len(rows)))
                    self.assertGreaterEqual(advance, left + len(rows[0]) + 1)
                self.assertEqual(len(places), 1, "letters on different rows")


class SetTest(unittest.TestCase):
    def test_letters_keep_their_openings(self):
        """an e has its hole over its bay, an a the other way round, an i a
        clear line under its dot, at half and at three eighths of the width"""
        drawn = {
            "e": (".#######.", "#########", "###...###", "###...###", "#########", "#########",
                  "###......", "###....#.", "#########", ".#######."),
            "a": (".#######.", "#########", "......###", "......###", "#########", "#########",
                  "###...###", "###...###", "#########", ".########"),
            "i": ("###", "###", "###", "...", "###", "###", "###", "###", "###", "###"),
        }
        for across in (0.5, 0.375):
            made = {}
            for name, rows in drawn.items():
                data = bytes(255 * (c == "#") for row in rows for c in row)
                made[name] = hud_raster.letter(17, 4, (len(rows[0]) + 1, len(rows[0]), 10, 0, 10, data), across)[0]
            with self.subTest(across):
                for name, hole, bay in (("e", 1, 3), ("a", 3, 1)):
                    lit = [[v == 255 for v in row] for row in made[name]]
                    self.assertTrue(lit[hole][0] and lit[hole][-1] and not all(lit[hole]), name)
                    self.assertNotEqual(lit[bay][0], lit[bay][-1], name)
                self.assertEqual([any(v == 255 for v in row) for row in made["i"]].count(False), 1)

    def test_hand_set_letters_differ(self):
        for font, faces in hud_raster.HAND_SET.items():
            for across, letters in faces.items():
                made = [hud_raster.hand_letter(font, c, 8, across) for c in letters]
                self.assertEqual(len({str(rows) for rows, _, _, _ in made}), len(made), (font, across))
                for rows, _, _, advance in made:
                    self.assertEqual({len(row) for row in rows}, {len(rows[0])})
                    self.assertGreater(advance, len(rows[0]))
        self.assertIsNone(hud_raster.hand_letter("large", "e", 8, 0.5))

    def test_single_rounds_alike(self):
        """four cartridges in two rows, on an even and an odd line, one like
        the other at every scale, none with a pixel of its rim alone"""
        source = Image.new("RGBA", (128, 32), (255, 255, 255, 0))
        for k, (x, y) in enumerate(((8, 1), (60, 1), (3, 12), (55, 12))):
            order = (60 + 60 * k,) * 3 + (255,)
            draw = ImageDraw.Draw(source)
            draw.rectangle((x, y, x + 1, y + 8), fill=order)
            draw.rectangle((x + 2, y + 1, x + 23, y + 7), fill=order)
            draw.polygon(((x + 25, y + 2), (x + 25, y + 6), (x + 46, y + 4)), fill=order)
        for across in (0.5, 1.0, 0.375, 0.75):
            made = hud_raster.meter(source, across, [(0, 0, 128, 32)])
            forms = set()
            for k in range(4):
                here = made.getchannel("R").point([255 * (v == 60 + 60 * k) for v in range(256)])
                forms.add((here.crop(here.getbbox()).size, here.crop(here.getbbox()).tobytes()))
                self.assertEqual(here.getbbox()[3] - here.getbbox()[1], 4)
            self.assertEqual(len(forms), 1, across)

    def test_edged_letters(self):
        """a letter keeps its pixels, with a dark pixel beside each of them on
        every side, a lighter one above, nothing at the corners"""
        rows = [[255, 0, 255], [255, 255, 255], [0, 128, 0]]
        made = hud_raster.edged(rows)
        self.assertEqual(["".join(str(p[0]) if p[1] else "." for p in row) for row in made],
                         [".2.2.", "07270", "07770", ".040.", "..0.."])
        self.assertEqual(hud_raster.edged([]), [])

    def test_full_letters(self):
        """at 480 lines a character is the font's own, a texel a pixel, in the
        font's own place (its origin is taken away from the pen); in
        WIDESCREEN its strokes keep their ink and a clear column follows"""
        rows = ["##..##", "##..##", "######"]
        glyph = (6, 6, 3, 1, 3, bytes(255 * (c == "#") for row in rows for c in row))
        made, left, above, advance = hud_raster.full_letter(glyph, 1.0)
        self.assertEqual(["".join(".#"[v == 255] for v in row) for row in made], rows)
        self.assertEqual((left, above, advance), (-1, 3, 6))
        made, left, above, advance = hud_raster.full_letter(glyph, 0.75)
        self.assertAlmostEqual(sum(made[2]) / 255, 6 * 0.75, 1)
        self.assertEqual(max(made[0]), 255)
        self.assertGreaterEqual(advance, left + len(made[0]) + 1)
        self.assertEqual(hud_raster.full_letter((4, 0, 0, 2, -5, b""), 1.0), ([], 0, 0, 4))

    def test_warnings_fit(self):
        """each hand-set warning inside its own rectangle"""
        source = Image.new("RGBA", (128, 128), (255, 255, 255, 255))
        clear = Image.new("RGBA", (64, 64), (255, 255, 255, 0))
        sizes = {(0, 0): (56, 27), (0, 27): (49, 27), (0, 54): (42, 25), (0, 79): (42, 24), (42, 54): (60, 24),
                 (42, 79): (44, 15), (49, 27): (28, 25), (56, 0): (50, 27), (77, 27): (28, 25)}
        self.assertEqual(set(sizes), set(hud_raster.WARNINGS))
        for (x, y), (w, h) in sizes.items():
            box = hud_raster.warnings(source, clear, [(x, y, x + w, y + h)]).getchannel("A").getbbox()
            self.assertGreaterEqual((box[0], box[1]), (x // 2, y // 2))
            self.assertLessEqual(box[2], x // 2 + w // 2)
            self.assertLessEqual(box[3], y // 2 + h // 2 + 1)

    def test_squeezed_boxes(self):
        """a WIDESCREEN crop's box holds the other sets' and starts and ends
        on whole texels of its sprite"""
        width = height = 512
        for left in range(0, 60, 3):
            for right in range(left + 6, left + 90, 7):
                box_, crop = hud.crop_box(left, 10, right, 40, width, height)
                wider, cut = hud.squeezed_box(box_, width)
                self.assertLessEqual(wider[0], box_[0])
                self.assertGreaterEqual(wider[2], box_[2])
                self.assertEqual(wider[0] * 3 % 4, 0)
                self.assertEqual(wider[0] * 3 // 4, cut[0])
                self.assertEqual(cut[2], -(-wider[2] * 3 // 4))
                self.assertEqual((wider[1], wider[3]), (box_[1], box_[3]))

    def test_averaged_image_has_one_sprite(self):
        """an image that is not drawn again: one sprite for both pictures"""
        source = Image.new("RGBA", (64, 32), (80, 80, 80, 120))
        exporter = hud.HudExporter(None, None, "a", "/none")
        for full_width in (False, True):
            plain, squeezed = (exporter.prepare(source, False, full_width, squeezed=ws) for ws in (False, True))
            self.assertEqual((plain.size, plain.tobytes()), (squeezed.size, squeezed.tobytes()))
            drawn = exporter.prepare(source, False, full_width, squeezed=True, art=("shape", ()))
            self.assertEqual(drawn.width, 48 if full_width else 24)

    def test_neighbours_ink_stays_out(self):
        """a sprite that begins inside a texel, its neighbour's ink in the
        same one: drawn without that ink, the neighbour as before"""
        source = Image.new("RGBA", (64, 32), (0, 0, 0, 0))
        ImageDraw.Draw(source).rectangle((4, 4, 32, 27), fill=(255, 255, 255, 255))
        ImageDraw.Draw(source).rectangle((44, 8, 55, 23), fill=(255, 255, 255, 255))
        exporter, boxes = hud.HudExporter(None, None, "a", "/none"), ((0, 0, 33, 32), (33, 0, 64, 32))
        old, new = (exporter.prepare(source, False, art=("shape", b)).getchannel("A") for b in ((), boxes))
        column = (16, 0, 17, 16)
        self.assertGreater(old.crop(column).getextrema()[1], 100)
        self.assertEqual(new.crop(column).getextrema(), (0, 0))
        for rest in ((0, 0, 16, 16), (17, 0, 32, 16)):
            self.assertEqual(new.crop(rest).tobytes(), old.crop(rest).tobytes())

    def test_empty_slots_lie_under_the_rounds(self):
        """a slots' image is cut from the drawing of its own meter: the same
        pixels"""
        exporter, box_ = hud.HudExporter(None, None, "a", "/none"), (0, 0, 256, 32)
        slots = Image.new("RGBA", (256, 32), (255, 255, 255, 0))
        for across, full_width, squeezed in ((1.0, True, False), (0.75, True, True), (0.5, False, False), (0.375, False, True)):
            made = exporter.prepare(slots, False, full_width, squeezed=squeezed, art=("slots", "-", rifle(), (box_,), box_, 200))
            rounds = hud_raster.meter(rifle(), across, (box_,))
            self.assertEqual({p for v in ink(made).values() for p in v}, {p for v in ink(rounds).values() for p in v})
            self.assertEqual(made.getchannel("A").getextrema()[1], 200)

    def test_authors_image_is_averaged(self):
        """on a Custom Edition map only Halo's own images, texel for texel, are
        drawn again: an author's stays averaged, whatever its format"""
        tag = SimpleNamespace(name="ui\\hud\\bitmaps\\combined\\hud_reticles", index=0)
        ring = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        ImageDraw.Draw(ring).ellipse((8, 8, 55, 55), outline=(255, 255, 255, 255), width=2)
        self.assertFalse(hud.halo_image(ring))
        own = f"{zlib.crc32(ring.tobytes()):08x}"
        for custom, known, drawn in ((True, (), False), (True, (own,), True), (False, (), True)):
            exporter = hud.HudExporter(None, None, "a", "/none", custom=custom)
            exporter.rectangles = lambda *a: ()
            with mock.patch.object(hud, "HALO_IMAGES", frozenset(known)):
                self.assertEqual(exporter.redrawn(tag, 0, ring, ()) is not None, drawn)

    def test_the_angle_ticks_are_averaged(self):
        """the sniper's ticks (lines of one texel in colour) are opaque in an
        averaged sprite's one bit of alpha, wherever they lie"""
        ticks = Image.new("RGBA", (8, 64), (0, 0, 0, 0))
        for y in (5, 14, 31, 40):
            ImageDraw.Draw(ticks).line((0, y, 7, y), fill=(33, 150, 255, 255))
        exporter = hud.HudExporter(None, None, "a", "/none")
        exporter.rectangles = lambda *a: ()
        for name, drawn in (("angle_ticks", False), ("angle_ticks2", False), ("angle_ticks_mask", True)):
            tag = SimpleNamespace(name="weapons\\sniper rifle\\bitmaps\\" + name, index=0)
            self.assertEqual(exporter.redrawn(tag, 0, ticks, ()) is not None, drawn)
        made = exporter.prepare(ticks, False)
        self.assertEqual(exporter.format(made, False), "RGBA16")
        self.assertEqual([y for y in range(32) if made.getpixel((1, y))[3] >= 128], [2, 7, 15, 20])

    def test_odd_rectangles_and_empty_outline(self):
        """a rectangle partly or wholly outside its image draws what is inside;
        a clear outline stays clear"""
        source = cells()
        self.assertEqual(hud_raster.whole([(-4.2, -3, 140, 30), (0, 40, 128, 60), (8.4, 2, 20.6, 11)], *source.size),
                         ((0, 0, 128, 16), (8, 2, 21, 11)))
        for draw in hud_raster.meter, hud_raster.digits:
            boxes = hud_raster.whole([(-4, -3, 140, 30), (0, 40, 128, 60)], *source.size)
            self.assertEqual(draw(source, 0.5, boxes).tobytes(), draw(source, 0.5, [(0, 0, 128, 16)]).tobytes())
        clear = Image.new("RGBA", (64, 8), (0, 0, 0, 0))
        self.assertIsNone(hud_raster.hollow_bar(clear, Image.new("RGBA", (32, 4), (0, 0, 0, 0)), 0.5).getbbox())

    def test_a_change_of_the_drawing_has_another_version(self):
        # (an image kept by an earlier conversion is known by the version alone: hud_raster.VERSION one higher where
        # this fails for a new way of drawing, and the new sum here)
        sums, made = {2: "e5d57edd05ea464e"}, hashlib.sha256()
        ring = Image.new("RGBA", (64, 32), (0, 0, 0, 0))
        ImageDraw.Draw(ring).ellipse((3, 3, 28, 28), outline=(255, 255, 255, 255), width=2)
        bar = Image.new("RGBA", (64, 16), (255, 255, 255, 0))
        bar.putalpha(frame(11, 4, 3))
        for picture, art in ((rifle(), ("meter", ((0, 0, 256, 32),))), (cells(), ("meter", ((0, 0, 128, 16),))),
                             (ring, ("shape", ((0, 0, 32, 32),))), (bar, ("shape", ((0, 0, 64, 16),))),
                             (ring, ("digits", ((0, 0, 32, 32),)))):
            for full_width in (False, True):
                for squeezed in (False, True):
                    exporter = hud.HudExporter(None, None, "a", "/none")
                    made.update(exporter.prepare(picture, art[0] == "meter", full_width, squeezed=squeezed, art=art).tobytes())
        self.assertEqual(made.hexdigest()[:16], sums[hud_raster.VERSION])

    def test_drawn_and_kept_without_the_modules_file(self):
        """the ROM Builder's package has the converter's compiled modules in an archive: no module's file is there"""
        with tempfile.TemporaryDirectory() as folder:
            tools, archive = Path(folder, "tools", "n64"), Path(folder, "package.zip")
            shutil.copytree(Path(hud.__file__).parent, tools, ignore=lambda at, names: [n for n in names if not n.endswith(".py")])
            subprocess.run([sys.executable, "-m", "compileall", "-q", "-b", tools], check=True)
            with zipfile.ZipFile(archive, "w") as package:
                package.write(tools.parent, "tools/")
                package.write(tools, "tools/n64/")
                for module in tools.glob("*.pyc"):
                    package.write(module, f"tools/n64/{module.name}")
            shutil.rmtree(tools.parent)
            code = """if True:
                import sys
                sys.path.insert(0, sys.argv[1] + "/package.zip")
                from PIL import Image
                from tools.n64 import hud, hud_raster
                assert "package.zip" in hud_raster.__file__, hud_raster.__file__
                exporter = hud.HudExporter(None, None, "a", sys.argv[1], cache=sys.argv[1] + "/kept")
                for turn in range(2):
                    exporter.prepare(Image.new("RGBA", (16, 16), (255,) * 4), False, art=("shape", ()))
            """
            ran = subprocess.run([sys.executable, "-c", code, folder], cwd=folder, capture_output=True, text=True)
            self.assertEqual(ran.returncode, 0, ran.stderr)
            self.assertEqual(len(list(Path(folder, "kept").iterdir())), 1)

    def test_sets(self):
        self.assertEqual([name for name, *_ in hud.SETS], ["", "-wide", "-ws", "-ws-wide"])

    def test_prune_keeps_every_set(self):
        with tempfile.TemporaryDirectory() as folder:
            sprites = Path(folder) / "hud"
            sprites.mkdir()
            names = [f"{k:016x}" for k in range(10)]
            for name in names:
                (sprites / f"{name}.sprite").write_bytes(b"x")
            for (kind, *_), name in zip(hud.SETS, names):
                (sprites / f"a{kind}.list").write_text(f"#12\n{name}*\n")
            (sprites / "a.list").write_text(f"#<1 -1 -1 0 0 8 8 0 0 0\n#10\n{names[0]}\n{names[4]}*\n{names[5]}+\n{names[6]}/0\n{names[7]}<\n")
            subprocess.run([sys.executable, "-m", "tools.n64.prune", folder, "a"], check=True, capture_output=True,
                           cwd=Path(__file__).resolve().parents[1])
            self.assertEqual(sorted(p.stem for p in sprites.glob("*.sprite")), names[:8])


class RangeLabelTest(unittest.TestCase):
    """the motion tracker's "15m" (range_label)"""

    def test_the_label_replaces_halos_and_nothing_else(self):
        for across, wide, columns in (1.0, 128, 22), (0.75, 96, 18), (0.5, 64, 12), (0.375, 48, 12), (0.5, 32, 12), (0.375, 24, 12):
            with self.subTest(across=across, wide=wide):
                # (Halo's own label: 9 of 32 columns of split screen's picture, 4 rows)
                made = Image.new("RGBA", (wide, 32), (7, 8, 9, 40))
                old = round(18 * across)
                made.paste((0, 0, 0, 255), (0, 28, old, 32))
                kept = made.copy()
                label = hud_raster.range_label(made, across)
                self.assertEqual(made.tobytes(), kept.tobytes())
                far = 2 if across > 0.5 else 1
                rest = (0, 0, wide, 26), (max(old, columns) + far, 0, wide, 32)
                for box in rest:
                    self.assertEqual(label.crop(box).tobytes(), made.crop(box).tobytes(), box)
                light = {(x, y) for y in range(32) for x in range(wide) if label.getpixel((x, y)) == (255, 255, 255, 255)}
                rows = hud_raster.RANGE[max(across, 0.5)].split()
                self.assertEqual(light, {(x, 27 + y) for y, row in enumerate(rows) for x, c in enumerate(row) if c == "#"})
                # a dark or a light texel wherever Halo's was; and a dark one beside every light one
                for y in range(28, 32):
                    for x in range(old):
                        self.assertNotEqual(label.getpixel((x, y)), (0, 0, 0, 255))
                for x, y in light:
                    if x + 1 < wide and (x + 1, y) not in light:
                        self.assertEqual(label.getpixel((x + 1, y)), (0, 0, 0, hud_raster.RANGE_EDGE[0]))

    def test_the_m_has_three_legs_and_the_5_no_corner_of_a_6(self):
        for across, art in hud_raster.RANGE.items():
            rows = art.split()
            self.assertEqual({len(row) for row in rows}, {len(rows[0])})
            self.assertEqual([len(run) > 0 for run in rows[-1].split(".") if run].count(True), 5, across)
            # (the 5: its left stroke above its middle, none below it)
            left = rows[0].index("#", rows[0].index(".", rows[0].index("#")))
            self.assertEqual([row[left] for row in rows], ["#", "#", "#", ".", "#"], across)


if __name__ == "__main__":
    unittest.main()
