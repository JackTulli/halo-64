"""A Covenant shield's picture (tools/n64/level.py shield_texture): its texels
from the shader's light (tools/n64/stages.py), and no colour of its own."""

import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from tools.n64 import level, stages


class ShieldTexture(unittest.TestCase):
    def picture(self, name, light):
        """the picture written for a shield whose shader adds this light (r, g, b, a) everywhere, its shape's
        colour blue"""
        builder = object.__new__(level.LevelBuilder)
        builder.map = builder.defs = None
        with mock.patch.object(stages, "evaluate", return_value=Image.new("RGBA", (64, 64), light)):
            return self.written(builder, SimpleNamespace(name=name, index=9, group_name="sotr"))

    def written(self, builder, tag, noise=None, slide=None):
        """the shield's picture, one colour all over: its intensity and its opacity; with a noise that slides, its
        rows after them too"""
        written = []
        builder.texture_by_bitmap, builder.textures, builder.slides, builder.shield_mean = {}, [], {}, {}

        def make_sprite(png, fmt):
            with Image.open(png) as img:
                written.append((img.copy(), fmt))
            return "name"

        builder.make_sprite, builder.first_noise = make_sprite, lambda tag: noise
        builder.map_name, builder.texture_prefix = "map", ""
        with mock.patch.object(level, "map_slide", return_value=slide), tempfile.TemporaryDirectory() as directory:
            builder.out_dir = Path(directory)
            self.assertEqual(builder.shield_texture(tag), 0)
            self.assertEqual(builder.shield_texture(tag), 0)
        self.assertEqual(len(written), 1)
        img, fmt = written[0]
        self.assertEqual((img.mode, img.width, fmt), ("LA", 32, "IA16"))
        self.assertEqual((builder.textures[0].width, builder.textures[0].height), (32, 32))
        texels = list(img.getdata())
        self.assertEqual(len(set(texels[:32 * 32])), 1)
        picture = tuple(c / 255 for c in texels[0])
        return picture if noise is None else (picture, texels[32 * 32:])

    def test_the_light_blended_is_the_light_added(self):
        """over the brightness it is made for, a Jackal's shield gives Halo's sum (its pale parts paler)"""
        white, opacity = self.picture("jackal shield", (51, 51, 153, 255))
        behind = level.SHIELD_BEHIND
        self.assertAlmostEqual(behind * (1 - opacity) + opacity, behind + 153 / 255, delta=0.01)
        pale, rim = level.SHIELD_WHITE["sotr", "jackal shield"]
        self.assertEqual(rim, 0.0)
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
        # (a stand's picture of it: the opacity 100's, the paleness 20's)
        builder.map.read.side_effect = [struct.pack("<iI", 4, 0x1000), struct.pack("<I", 7)]
        with mock.patch.object(level, "bitmap_images", return_value=["mask"]), \
                mock.patch.object(level, "decode", return_value=mask):
            white, opacity = self.written(builder, SimpleNamespace(name="generator shield", index=9, address=0x500,
                                                                   group_name="schi"))
        light, least = 100 / 255 / (1 - level.SHIELD_BEHIND), level.SHIELD_LEAST["generator shield"]
        self.assertAlmostEqual(white, 20 / 255 / light + level.SHIELD_BEHIND, delta=0.01)
        self.assertAlmostEqual(opacity, least + (1 - least) * light, delta=0.01)

    def test_a_noise_slides_over_the_same_picture(self):
        """the first map's noise after the picture's rows, four texels to one of theirs, the first in the high bits;
        its mean for the vertices, its rate the map's: a repeat of 32 texels in 2 s, against Halo's offset"""
        builder = object.__new__(level.LevelBuilder)
        builder.map = builder.defs = None
        tag = SimpleNamespace(name="jackal shield", index=9, group_name="sotr")
        with mock.patch.object(stages, "evaluate", return_value=Image.new("RGBA", (64, 64), (51, 51, 153, 255))):
            still = self.written(builder, tag)
            self.assertEqual((builder.slides, builder.shield_mean), ({}, {}))
            picture, noise = self.written(builder, tag, [0.0, 14 / 15, 13 / 15, 1.0] * 256, ((0.5, -0.25), (1.0, 1.0)))
        self.assertEqual(picture, still)
        self.assertEqual(noise, [(0x0E, 0xDF)] * 256)
        self.assertAlmostEqual(builder.shield_mean[0], 42 / 60)
        self.assertEqual(builder.slides, {0: (-512, 256)})
        # (a noise mostly dark: its white at most half over the mean)
        with mock.patch.object(stages, "evaluate", return_value=Image.new("RGBA", (64, 64), (51, 51, 153, 255))):
            self.written(builder, tag, [0.0, 0.0, 0.0, 1.0] * 256, ((0.5, -0.25), (1.0, 1.0)))
        self.assertAlmostEqual(builder.shield_mean[0], 0.5)

    def test_each_shield_has_its_white_and_its_noise(self):
        """by shader and shield, over the same light: how white, and the noise's strongest, of 15"""
        light = 153 / 255 / (1 - level.SHIELD_BEHIND)
        white = 51 / 255 / light + level.SHIELD_BEHIND
        for group, shield, whiteness, strongest in (("sotr", "generator shield", white + 51 / 255, 15),
                                                    ("schi", "generator shield", white, 6),
                                                    ("sotr", "jackal shield", 1.5 * white, 15),
                                                    ("schi", "jackal shield", white, 15)):
            builder = object.__new__(level.LevelBuilder)
            builder.map = builder.defs = None
            image = Image.new("RGBA", (64, 64), (51, 51, 153, 255))
            builder.mask_light = lambda tag: image
            with self.subTest(group=group, shield=shield), mock.patch.object(stages, "evaluate", return_value=image):
                picture, noise = self.written(builder, SimpleNamespace(name=shield, index=9, group_name=group),
                                              [1.0] * 1024, ((0.5, -0.25), (1.0, 1.0)))
                self.assertAlmostEqual(picture[0], whiteness, delta=0.01)
                self.assertEqual(noise, [(17 * strongest,) * 2] * 256)

    def test_the_shaders_alpha_leaves_no_holes(self):
        opaque = self.picture("jackal shield", (20, 20, 120, 255))
        self.assertEqual(opaque, self.picture("jackal shield", (20, 20, 120, 0)))
        self.assertGreater(opaque[1], 0.4)

    def test_the_stands_middle_is_clear_and_its_rim_pale(self):
        """what is behind the stand's middle shows through it, and the light's own white makes its rim and its veins
        paler; the Jackal's shield does not get either"""
        middle, rim = (4, 4, 40, 255), (90, 90, 160, 255)
        (white, opacity), (rim_white, rim_opacity) = (self.picture("generator shield", c) for c in (middle, rim))
        self.assertLess(opacity, 0.5)
        self.assertLess(white, 0.25)
        self.assertGreater(rim_opacity, opacity + 0.2)
        light = 160 / 255 / (1 - level.SHIELD_BEHIND)
        self.assertAlmostEqual(rim_white, 90 / 255 / light + level.SHIELD_BEHIND + 90 / 255, delta=0.01)
        jackal = self.picture("jackal shield", rim)
        self.assertAlmostEqual(jackal[0], min(1, 1.5 * (90 / 255 / light + level.SHIELD_BEHIND)), delta=0.01)
        self.assertAlmostEqual(jackal[1], light, delta=0.01)

    def test_the_stands_middle_stays_easy_to_see(self):
        """an obstacle: faint light inside its shape still gives the least opacity; outside it, none"""
        least = level.SHIELD_LEAST["generator shield"]
        self.assertGreaterEqual(least, 0.25)
        self.assertGreaterEqual(self.picture("generator shield", (10, 10, 40, 255))[1], least)
        self.assertEqual(self.picture("generator shield", (0, 0, 0, 255))[1], 0.0)


class Stages(unittest.TestCase):
    """a shader of one map and two stages, made here: the first writes the map times its constant colour, the
    object's third change colour, to vertex colour 1; the second reads that"""

    def light(self, image, slide=(0, 0.0), **options):
        def stage(source, a, b, output):
            raw = bytearray(112)
            struct.pack_into("<h", raw, 4, source)
            struct.pack_into("<4f", raw, 0x0C, 1.0, 1.0, 1.0, 1.0)
            struct.pack_into("<4H", raw, 0x3C, a, 0, b, 0)
            struct.pack_into("<H", raw, 0x4C, output)
            return bytes(raw)

        MAPS, STAGES = 0x1000, 0x2000
        fields = {"ShaderTransparentGeneric": ("maps", "stages"),
                  "ShaderTransparentGenericMap": ("map", "u animation function", "u animation period",
                                                  "u animation scale", "v animation function", "v animation period",
                                                  "v animation scale")}
        memory = {0x500: struct.pack("<iI", 1, MAPS), 0x510: struct.pack("<iI", 2, STAGES),
                  MAPS + 12: struct.pack("<I", 7), MAPS + 0x10: struct.pack("<h", slide[0]),
                  MAPS + 0x20: struct.pack("<f", slide[1]), MAPS + 0x30: struct.pack("<f", 1.0),
                  MAPS + 0x40: struct.pack("<h", 0), MAPS + 0x50: struct.pack("<f", 0.0),
                  MAPS + 0x60: struct.pack("<f", 0.0),
                  # (a tag's numbers: change colour C, constant colour 0, map 0, vertex colour 1; vertex colour 1,
                  # one, scratch 0)
                  STAGES: stage(3, 13, 5, 4), STAGES + 112: stage(0, 10, 1, 1)}
        defs = SimpleNamespace(size=lambda name: 112 if name.endswith("Stage") else 100, fields=lambda name: [
            (16 * i, SimpleNamespace(name=field)) for i, field in enumerate(fields[name])])
        xmap = SimpleNamespace(read=lambda address, size: memory[address], tag=lambda datum: "bitmap")
        with mock.patch.object(stages, "bitmap_images", return_value=["image"]), \
                mock.patch.object(stages, "decode", return_value=image):
            return stages.evaluate(xmap, defs, SimpleNamespace(address=0x500), image.width, **options)

    def test_the_change_colour_goes_from_stage_to_stage(self):
        image = Image.new("RGBA", (4, 4), (51, 102, 204, 255))
        self.assertEqual(self.light(image, change_color=(0.5, 0.0, 1.0)).getpixel((1, 2))[:3], (25, 0, 204))
        self.assertEqual(self.light(image).getpixel((1, 2))[:3], (51, 102, 204))

    def test_a_map_slides_to_its_moment(self):
        """half a second of a slide of a whole image in two: a quarter"""
        image = Image.new("RGBA", (8, 8), (0, 0, 0, 255))
        image.paste((255, 255, 255, 255), (4, 0, 5, 8))
        for seconds, column in ((0.0, 4), (0.5, 2)):
            light = self.light(image, slide=(6, 2.0), seconds=seconds)
            self.assertEqual([x for x in range(8) if light.getpixel((x, 3))[0]], [column])


if __name__ == "__main__":
    unittest.main()
