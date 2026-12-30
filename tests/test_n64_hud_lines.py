"""keep_lines (tools/n64/hud.py): a map author's HUD image keeps its thin strokes in its sprite. Synthetic images; no
game data or tools."""

import random
import unittest
import zlib
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from tools.n64.hud import XBOX_HUD_FORMATS, HudExporter, box_spans, half_scale_only, halve, keep_lines


def image(width, height, texels, value=(200, 200, 200, 255)):
    """an RGBA image, transparent but for the texels given"""
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    for xy in texels:
        img.putpixel(xy, value)
    return img


def alpha_rows(img):
    a = img.getchannel("A")
    return [[a.getpixel((x, y)) for x in range(img.width)] for y in range(img.height)]


class KeepLinesTests(unittest.TestCase):
    def test_a_one_texel_line_stays_opaque_at_half_size(self):
        # (a vertical line one texel wide, on an odd column: halving leaves it half transparent)
        src = image(16, 16, [(5, y) for y in range(2, 14)])
        today = halve(src, True)
        self.assertTrue(all(a <= 128 for row in alpha_rows(today) for a in row))
        kept = keep_lines(src, today, True)
        self.assertEqual(kept.size, today.size)
        self.assertEqual([alpha_rows(kept)[y][2] for y in range(1, 7)], [255] * 6)
        # (and nowhere else)
        self.assertEqual(sum(a > 0 for row in alpha_rows(kept) for a in row), 6)

    def test_fills_and_soft_glows_stay_as_halve_made_them(self):
        fill = [(x, y) for x in range(2, 10) for y in range(2, 10)]
        src = image(16, 16, fill)
        for x in range(12, 16):
            for y in range(12, 16):
                src.putpixel((x, y), (40, 40, 40, 60))   # a glow under half the peak
        today = halve(src, True)
        self.assertEqual(keep_lines(src, today, True).tobytes(), today.tobytes())

    def test_full_width_set_keeps_a_horizontal_line(self):
        src = image(16, 16, [(x, 7) for x in range(2, 14)])
        today = halve(src, True, full_width=True)
        kept = keep_lines(src, today, True, full_width=True)
        self.assertEqual(kept.size, (16, 8))
        self.assertEqual(alpha_rows(kept)[3][2:14], [255] * 12)

    def test_strokes_closer_than_the_sprites_pixels_stay_as_halve_made_them(self):
        # (one-texel ticks two texels apart over a long band: no pixel of the band is boosted, the ticks do not
        # become a solid bar; the band's ends, with an open neighbour, may be)
        src = image(32, 16, [(x, y) for x in range(1, 31, 2) for y in range(2, 14)])
        today = halve(src, True)
        kept = keep_lines(src, today, True)
        inner = [kept.getpixel((x, y)) for x in range(2, 14) for y in range(2, 6)]
        self.assertEqual(inner, [today.getpixel((x, y)) for x in range(2, 14) for y in range(2, 6)])

    def test_a_meter_keeps_its_fill_order(self):
        # (a meter: intensity = fill order, alpha = shape; only the shape takes the stroke's maximum)
        src = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
        for y in range(2, 14):
            src.putpixel((5, y), (100 + y, 100 + y, 100 + y, 255))
        today = halve(src, False)
        kept = keep_lines(src, today, False)
        for y in range(1, 7):
            self.assertEqual(kept.getpixel((2, y))[3], 255)
            self.assertEqual(kept.getpixel((2, y))[:3], today.getpixel((2, y))[:3])

    def test_odd_sizes_take_the_box_filters_texels(self):
        # (a 17x17 image: Pillow's BOX filter gives some sprite pixels three texels; the stroke is kept in the pixel
        # whose mean already holds it)
        for column in range(1, 16):
            src = image(17, 17, [(column, y) for y in range(2, 15)])
            today = halve(src, True)
            kept = keep_lines(src, today, True)
            means = [today.getpixel((x, 4))[3] for x in range(today.width)]
            kept_row = [kept.getpixel((x, 4))[3] for x in range(kept.width)]
            self.assertEqual([x for x, v in enumerate(kept_row) if v == 255], [x for x, v in enumerate(means) if v],
                             column)

    def test_box_spans_are_pillows(self):
        rng = random.Random(4)
        for size in (1, 2, 3, 5, 13, 17, 37, 64, 129, 255):
            for out in {max(1, size // 2), size, max(1, size // 3)}:
                data = bytes(rng.randrange(256) for _ in range(size))
                want = Image.frombytes("L", (size, 1), data).resize((out, 1), Image.BOX).tobytes()
                for x, (a, b) in enumerate(box_spans(size, out)):
                    self.assertLessEqual(abs(sum(data[a:b]) / (b - a) - want[x]), 1, (size, out, x))

    def test_half_scale_only_needs_both_axes_on_every_use(self):
        self.assertTrue(half_scale_only([(0.5, 0.5), (0.5, 0.5)]))
        self.assertFalse(half_scale_only([(0.5, 1.0)]))
        self.assertFalse(half_scale_only([(1.0, 0.5)]))
        self.assertFalse(half_scale_only([(0.5, 0.5), (1.0, 1.0)]))
        self.assertFalse(half_scale_only([]))
        self.assertFalse(half_scale_only(None))

    def test_prepare_takes_lines_only_when_asked(self):
        src = image(16, 16, [(5, y) for y in range(2, 14)])
        # (an averaged image needs nothing of the exporter)
        def made(**lines):
            return HudExporter.prepare(None, src, False, **lines).tobytes()

        self.assertEqual(made(), made(lines=False))
        self.assertNotEqual(made(), made(lines=True))

    def test_only_a_map_authors_image_keeps_its_lines(self):
        # (the stock HUD's formats: Halo's own images, drawn again by hud_raster.py)
        stock, author = SimpleNamespace(format=XBOX_HUD_FORMATS[0]), SimpleNamespace(format="dxt1")
        self.assertNotIn(author.format, XBOX_HUD_FORMATS)
        art = image(16, 16, [(5, y) for y in range(2, 14)])
        custom, other = (HudExporter(None, None, "a", "/none", custom=c) for c in (True, False))
        self.assertTrue(custom.keeps_lines(author, art, None))
        self.assertTrue(custom.keeps_lines(author, art, [(0.5, 0.5), (1.0, 1.0)]))
        self.assertFalse(custom.keeps_lines(author, art, [(0.5, 0.5)]))
        self.assertFalse(custom.keeps_lines(stock, art, None))
        self.assertFalse(other.keeps_lines(author, art, None))
        # (Halo's own image in such a format: the sniper's angle ticks, Halo PC's art)
        with mock.patch("tools.n64.hud.HALO_IMAGES", frozenset((f"{zlib.crc32(art.tobytes()):08x}",))):
            self.assertFalse(custom.keeps_lines(author, art, None))

    def test_an_image_drawn_again_is_never_boosted(self):
        # (Halo's own image: hud_raster.py's drawing, the same with and without the rule; its packed crops too)
        src = image(16, 16, [(5, y) for y in range(2, 14)])
        exporter = HudExporter(None, None, "a", "/none", custom=True)
        for full_width in (False, True):
            for squeezed in (False, True):
                drawn = [exporter.prepare(src, False, full_width, squeezed=squeezed, art=("shape", ()), lines=lines)
                         for lines in (False, True)]
                self.assertEqual(drawn[0].tobytes(), drawn[1].tobytes())
        # (an author's: a packed crop is cut from the sprite the whole image has)
        exporter.lines.add(3)
        self.assertEqual(exporter.draw(3, src, False).tobytes(), exporter.prepare(src, False, lines=True).tobytes())
        self.assertNotEqual(exporter.draw(3, src, False).tobytes(), exporter.draw(4, src, False).tobytes())


if __name__ == "__main__":
    unittest.main()
