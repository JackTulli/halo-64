"""A map's walls as bright as Halo has them (tools/n64/level.py, DETAIL_LIGHT)"""

import struct
import types
import unittest
from unittest import mock

from PIL import Image

from tools.n64 import level
from tools.n64.ce_prepare import PC_ORDER, XBOX_ORDER
from tools.n64.level import DETAIL_LIGHT, LevelBuilder


class DetailLightTests(unittest.TestCase):
    def factor(self, light, primary=(1.0, 0.0), secondary=(1.0, 0.0), micro=(1.0, 0.0), kind=0, colour=(100, 50, 200, 255)):
        """detail_factor of a base map in one colour and detail maps (multiplier, addend)"""
        builder = types.SimpleNamespace(
            detail_light=light, defs=None, fields=lambda name: {"shader environment type": 0},
            map=types.SimpleNamespace(read=lambda address, size: bytes((kind, 0)), tag=lambda datum: datum),
            detail_tint=lambda tag, blended: tuple(([m] * 3, [a] * 3) for m, a in (primary, secondary, micro)))
        with mock.patch.object(level, "bitmap_images", lambda *a: [None]), \
                mock.patch.object(level, "decode", lambda *a: Image.new("RGBA", (4, 4), colour)):
            return LevelBuilder.detail_factor(builder, types.SimpleNamespace(address=0), "base")

    def same(self, factor, values):
        for a, b in zip(factor, values, strict=True):
            self.assertAlmostEqual(a, b, places=5)

    def test_without_a_detail_map(self):
        # (the N64's level is twice texture x light; Halo's is texture x light)
        self.same(self.factor(1.0), [0.5] * 3)
        self.same(self.factor(0.5), [0.5 ** 0.5] * 3)

    def test_a_detail_map(self):
        # (one whose mean is a half: as it is; darker or brighter ones say so)
        self.same(self.factor(1.0, primary=(2.0, 0.0), secondary=(2.0, 0.0)), [1.0] * 3)
        self.same(self.factor(1.0, primary=(1.5, 0.0), secondary=(1.5, 0.0), micro=(0.8, 0.0)), [0.6] * 3)

    def builder(self, factors, name="bloodgulch", option=None, mist=None, custom=False):
        """a level's builder with an environment shader for each factor, all of
        one base map; made has the brightness that each texture was made with"""
        shader = struct.pack("<I2HIf", 1, 0, 0, 0xFFFFFFFF, 1.0)
        tags = [types.SimpleNamespace(group_name="senv", name="wall", address=0, factor=k) for k in factors]
        b = LevelBuilder(types.SimpleNamespace(name=name, tag=lambda datum: tags[datum], read=lambda at, size: shader[at:at + size]),
                         None, name, "")
        b.fields = lambda group: {"base map": -12, "shader environment flags": 4, "bump map": -4, "bump map scale": 12}
        b.custom, b.mist, b.made = custom, mist, []
        b.texture_choice = lambda base: option and types.SimpleNamespace(option=option, tint=(1.0, 0.8, 0.5), dither=False)
        b.base_needs_colour = lambda base: True
        b.detail_factor = lambda tag, base: [tag.factor] * 3
        b.texture = lambda *a, **k: b.made.append(b.texture_brightness) or 0
        b.grey_texture = lambda *a, **k: (0, 1.0)
        b.overlay_material = lambda tag, base: None
        for datum in range(len(factors)):
            b.material(datum)
        self.assertEqual(b.texture_brightness, 2.0)
        return b

    def test_a_material_is_darker(self):
        """what a light of 1 shows is the base map's colour, doubled, times the
        factor: in the texture as far as it is not clipped, the rest in the light"""
        for factor, brightness, tint in ((0.8, 1.6, 1.0), (0.5, 1.0, 1.0), (0.25, 1.0, 0.5), (1.2, 2.0, 1.2)):
            b = self.builder([factor])
            self.same(b.made, [brightness])
            self.same(b.material_tint[0], [tint] * 3)
            self.same(b.shader_doubling[0], [2.0 * factor] * 3)

    def test_a_grey_material_is_darker(self):
        self.same(self.builder([0.5], option="grey-128x64").material_tint[0], [0.5] * 3)
        self.same(self.builder([0.5], option="grey-128x64-tint").material_tint[0], [0.5, 0.4, 0.25])

    def test_a_base_map_of_two_shaders(self):
        """it is one texture, made for the first"""
        b = self.builder([0.8, 0.4])
        self.same(b.made, [1.6, 1.6])
        self.same([tint[0] for tint in b.material_tint], [1.0, 0.5])

    def test_a_mist_in_the_light(self):
        """its textures stay doubled: the mist can be brighter than they are"""
        for pit, brightness, tint in ((False, 2.0, 0.5), (True, 1.0, 1.0)):
            b = self.builder([0.5], mist=types.SimpleNamespace(fills_pit=pit))
            self.same(b.made, [brightness])
            self.same(b.material_tint[0], [tint] * 3)

    def test_other_maps(self):
        """the campaign's and Custom Edition's as before"""
        for name, custom in (("a10", False), ("bloodgulch", True)):
            b = self.builder([0.5], name, custom=custom)
            self.same(b.made, [2.0])
            self.same(b.material_tint[0], [1.0] * 3)
            self.assertEqual(b.shader_doubling, {})

    def test_every_map(self):
        """each multiplayer map of the two cartridges has its value"""
        maps = [name for name in XBOX_ORDER[:XBOX_ORDER.index("ui")] + PC_ORDER if name != "ui"]
        self.assertEqual(sorted(DETAIL_LIGHT), sorted(maps))
        self.assertEqual({name for name, light in DETAIL_LIGHT.items() if light != 1.0},
                         {"beavercreek", "boardingaction", "sidewinder", "wizard"})


if __name__ == "__main__":
    unittest.main()
