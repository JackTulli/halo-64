"""A Covenant shield's picture (tools/n64/level.py shield_texture): its texels
from the shader's light, and no colour of its own."""

import struct
import unittest
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from tools.n64 import level, stages


class ShieldTexture(unittest.TestCase):
    def picture(self, name, light):
        """the picture written for a shield whose shader adds this light (r, g, b, a) everywhere, its shape's
        colour blue"""
        written = []
        builder = object.__new__(level.LevelBuilder)
        builder.map = builder.defs = None
        builder.texture_by_bitmap, builder.texture_brightness = {}, 0.5

        def write_texture(img, tag_name, fmt):
            written.append((img, fmt, builder.texture_brightness))
            return 3

        builder.write_texture = write_texture
        tag = SimpleNamespace(name=name, index=9, group_name="sotr")
        with mock.patch.object(stages, "evaluate", return_value=Image.new("RGBA", (64, 64), light)):
            self.assertEqual(builder.shield_texture(tag), 3)
            self.assertEqual(builder.shield_texture(tag), 3)
        self.assertEqual(len(written), 1)
        img, fmt, brightness = written[0]
        self.assertEqual((img.size, fmt, brightness), ((32, 32), "IA16", 1.0))
        self.assertEqual(builder.texture_brightness, 0.5)
        colours = {texel for _, texel in img.getcolors()}
        self.assertEqual(len(colours), 1)
        r, g, b, a = colours.pop()
        self.assertTrue(r == g == b)
        return r / 255, a / 255

    def test_the_light_blended_is_the_light_added(self):
        """over the brightness it is made for, a Jackal's shield gives Halo's sum (its pale parts paler)"""
        white, opacity = self.picture("jackal shield", (51, 51, 153, 255))
        behind = level.SHIELD_BEHIND
        self.assertAlmostEqual(behind * (1 - opacity) + opacity, behind + 153 / 255, delta=0.01)
        pale = level.SHIELD_PALE["sotr"]
        self.assertAlmostEqual(behind * (1 - opacity) + opacity * white / pale, behind + 51 / 255, delta=0.01)

    def test_a_pc_maps_shield_takes_its_masks_light(self):
        """the PC maps' shader (chicago) has no stages: its last map's, the mask's, least part is white, its greatest
        the opacity"""
        builder = object.__new__(level.LevelBuilder)
        builder.map = mock.Mock()
        builder.map.read.side_effect = [struct.pack("<iI", 4, 0x1000), struct.pack("<I", 7)]
        builder.defs = mock.Mock(**{"size.return_value": 100})
        builder.fields = lambda name: {"maps": 40, "map": 8}
        mask = Image.new("RGBA", (128, 128), (20, 60, 100, 0))
        with mock.patch.object(level, "bitmap_images", return_value=["mask"]), \
                mock.patch.object(level, "decode", return_value=mask):
            light = builder.mask_light(SimpleNamespace(address=0x500))
        self.assertEqual(builder.map.read.call_args_list[1], mock.call(0x1000 + 3 * 100 + 8 + 12, 4))
        self.assertEqual(light.getcolors(), [(64 * 64, (20, 20, 100))])

    def test_the_shaders_alpha_leaves_no_holes(self):
        opaque = self.picture("jackal shield", (20, 20, 120, 255))
        self.assertEqual(opaque, self.picture("jackal shield", (20, 20, 120, 0)))
        self.assertGreater(opaque[1], 0.4)

    def test_the_stands_middle_stays_easy_to_see(self):
        """an obstacle: faint light inside its shape still gives the least opacity; outside it, none"""
        least = level.SHIELD_LEAST["generator shield"]
        self.assertGreaterEqual(self.picture("generator shield", (10, 10, 40, 255))[1], least)
        self.assertEqual(self.picture("generator shield", (0, 0, 0, 255))[1], 0.0)


if __name__ == "__main__":
    unittest.main()
