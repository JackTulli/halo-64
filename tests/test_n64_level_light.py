"""A map's walls as bright as Halo has them (tools/n64/level.py, DETAIL_LIGHT)"""

import struct
import types
import unittest
from unittest import mock

from PIL import Image

from tools.n64 import level, level_light
from tools.n64.ce_prepare import PC_ORDER, XBOX_ORDER
from tools.n64.level import DETAIL_LIGHT, LevelBuilder


class DetailLightTests(unittest.TestCase):
    def factor(self, light, primary=(1.0, 0.0), secondary=(1.0, 0.0), micro=(1.0, 0.0), kind=0, colour=(100, 50, 200, 255)):
        """detail_factor of a base map in one colour and detail maps (multiplier, addend)"""
        builder = types.SimpleNamespace(
            detail_light=light, defs=None, fields=lambda name: {"shader environment type": 0},
            map=types.SimpleNamespace(read=lambda address, size: bytes((kind, 0)), tag=lambda datum: datum),
            detail_tint=lambda tag, blended: tuple(([m] * 3, [a] * 3) for m, a in (primary, secondary, micro)))
        builder.wall_colours = types.MethodType(LevelBuilder.wall_colours, builder)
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
                         {"boardingaction", "sidewinder", "wizard"})


class RendererLightTests(unittest.TestCase):
    """the light as Halo's renderer comes to it (tools/n64/level_light.py)"""
    GREY = [([0.5] * 3, [0.5 ** 8] * 3)] * 6
    UP, NORTH = (0.0, 0.0, 1.0), (0.0, 1.0, 0.0)

    def reflection(self, faces=GREY, brightness=(1.0, 1.0), colours=((1.0,) * 3, (1.0,) * 3), scale=0.0, mask=1.0):
        return level_light.Reflection(faces, brightness, colours, scale, mask)

    def same(self, a, b, places=5):
        for x, y in zip(a, b, strict=True):
            self.assertAlmostEqual(x, y, places=places)

    def test_direction(self):
        """light x (1 - a + a x cosine), a the vector's length twice"""
        for towards, directed, facing, share in (((0.0, 0.0, 1.0), 1.0, 1.0, 1.0), ((1.0, 0.0, 0.0), 1.0, 0.0, 0.0),
                                                 ((0.0, 0.0, -1.0), 1.0, -1.0, 0.0), ((0.5, 0.0, 0.0), 0.25, 0.0, 0.75),
                                                 ((0.6, 0.0, 0.8), 1.0, 0.8, 0.8), ((0.0, 0.0, 0.0), 0.0, 0.0, 1.0)):
            found = level_light.direction(self.UP, towards)
            self.same(found, (directed, facing))
            self.assertAlmostEqual(level_light.share(*found, 1.0), share)
        # (a bump map's normals lean: less of it)
        self.assertAlmostEqual(level_light.share(1.0, 1.0, 0.9), 0.9)
        with mock.patch.object(level_light, "DIRECTION", False):
            self.assertEqual(level_light.share(1.0, 0.0, 1.0), 1.0)

    def test_reflection_light(self):
        self.assertAlmostEqual(level_light.reflection_light((0.2,) * 3, 0.0), 0.2 * (0x80 + 0xB0 + 0x50) / 255)
        self.assertAlmostEqual(level_light.reflection_light((0.0,) * 3, 0.25), 0.25)
        self.assertAlmostEqual(level_light.reflection_light((0.9,) * 3, 0.0), 1.0)

    def test_reflection(self):
        # (one grey all round: the same whatever the view)
        self.same(self.reflection(brightness=(0.4, 0.4), mask=0.5).added(self.NORTH), [0.5 * 0.4 * 0.5] * 3)
        # (without a tint its eighth power is left)
        self.same(self.reflection(colours=((0.0,) * 3, (0.0,) * 3)).added(self.UP), [0.5 ** 8] * 3)
        # a level view never looks along a floor's normal, often along a wall's
        steep = self.reflection(brightness=(1.0, 0.0))
        self.same(steep.added(self.UP), [0.0] * 3)
        self.assertTrue(0.25 < steep.added(self.NORTH)[0] < 0.4)
        # a floor shows what is above it, a wall what is before it
        sky = self.reflection([([0.0] * 3, [0.0] * 3)] * 4 + [([1.0] * 3, [1.0] * 3), ([0.0] * 3, [0.0] * 3)])
        self.assertGreater(sky.added(self.UP)[0], 0.0)
        self.same(sky.added((0.0, 0.0, -1.0)), [0.0] * 3)
        north = self.reflection([([0.0] * 3, [0.0] * 3)] * 2 + [([1.0] * 3, [1.0] * 3), ([0.0] * 3, [0.0] * 3)] + [([0.0] * 3, [0.0] * 3)] * 2)
        self.assertGreater(north.added(self.NORTH)[0], 0.5)
        self.same(north.added((0.0, -1.0, 0.0)), [0.0] * 3)

    def test_shown(self):
        """a light that shows the shader's colour as Halo's sum does"""
        shader = level_light.Look([0.5, 0.25, 0.1], 1.0, self.reflection(brightness=(0.4, 0.4)))
        light = (0.3, 0.3, 0.3)
        left = level_light.reflection_light(light, 0.0)
        out = shader.shown(light, self.UP, (1.0, 0.8))
        self.same([o * c for o, c in zip(out, shader.colour)], [0.3 * 0.8 * c + 0.2 * left for c in shader.colour])
        # half way: the middle of the two as factors
        self.same(shader.shown(light, self.UP, (1.0, 0.8), 0.5), [(0.3 * o) ** 0.5 for o in out])
        # no lightmap: nothing is dimmed
        self.same([o * c for o, c in zip(shader.shown(light, self.UP, None), shader.colour)], [0.3 * c + 0.2 for c in shader.colour])
        # neither part: the lightmap
        self.assertEqual(level_light.Look([0.5] * 3, 1.0, None).shown(light, self.UP, (0.0, 0.0)), light)

    def test_on_the_level(self):
        """the triangles stay, a vertex that two of them share stays one"""
        a, b, c, d = [((float(k), 0.0, 0.0), self.UP, (0.0, 0.0), (0.5, 0.5, 0.5), ("page", 0.0, 0.0)) for k in range(4)]
        glass = (1, a, b, c)
        surfaces = [[(0, a, b, c), (0, b, d, c)], None, [glass]]
        tags = {7: types.SimpleNamespace(group_name="senv", address=0), 8: types.SimpleNamespace(group_name="schi")}
        builder = types.SimpleNamespace(
            fields=lambda name: {"base map": 0}, material_by_shader={7: 0, 8: 1}, material_terrain=[None, None], detail_light=1.0, defs=None,
            map=types.SimpleNamespace(tag=tags.get, read=lambda at, size: bytes(size)), wall_colours=lambda tag, base: ([1.0] * 3, [1.0] * 3),
            directions={id(v): (1.0, 0.6) for v in (a, b, c, d)})
        with mock.patch.object(level_light, "look", lambda *a: level_light.Look([1.0] * 3, 1.0, None)):
            looks = level_light.light_walls(builder, surfaces)
        (_, a1, b1, c1), (_, b2, d2, c2) = surfaces[0]
        self.assertIs(b1, b2)
        self.assertIs(c1, c2)
        self.assertIs(surfaces[2][0], glass)
        self.same(a1[3], [0.3] * 3)
        self.assertEqual(a1[:3] + a1[4:], a[:3] + a[4:])
        self.assertEqual(builder.directions[id(d2)], (1.0, 0.6))
        # (kept: a corner made later does not get the number of one that is gone)
        self.assertEqual(set(builder.directions), {id(v) for v in builder.lit})
        self.assertEqual(sorted(looks), [0])


if __name__ == "__main__":
    unittest.main()
