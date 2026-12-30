"""A map's walls as bright as Halo has them (tools/n64/level.py, DETAIL_LIGHT)"""

import struct
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from tools.n64 import level, level_light
from tools.n64.ce_prepare import PC_ORDER, XBOX_ORDER
from tools.n64.level import DETAIL_LIGHT, MATERIAL_DETAIL, MATERIAL_TILED, LevelBuilder, Terrain, Texture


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


class ShaderTests(unittest.TestCase):
    """the light from the shader's own bytes to the level's files"""
    # an environment shader's fields: (their type, their value here); no maps
    # but the base map (tag 5) and the cube map (tag 6), so the mask is whole
    MAP = lambda datum: ("12xI", (datum,))
    SHADER = {"shader environment type": ("H", (0,)), "shader environment flags": ("H", (0,)), "base map": MAP(5),
              "primary detail map": MAP(0xFFFFFFFF), "secondary detail map": MAP(0xFFFFFFFF),
              "micro detail map": MAP(0xFFFFFFFF), "bump map": MAP(0xFFFFFFFF), "reflection cube map": MAP(6),
              "perpendicular brightness": ("f", (0.4,)), "parallel brightness": ("f", (0.4,)),
              "perpendicular color": ("3f", (1.0, 1.0, 1.0)), "parallel color": ("3f", (1.0, 1.0, 1.0)),
              "lightmap brightness scale": ("f", (0.0,))}
    UP, NORTH = (0.0, 0.0, 1.0), (0.0, 1.0, 0.0)
    # the cube map's one grey, the light on the level, how it falls (all of it
    # directed, at 60 degrees), and what a light of 1 shows of the shader
    CUBE, LIGHT, FALLS, COLOUR = 0.6, 0.4, (1.0, 0.5), 0.5

    def shader(self, **changes):
        """(fields, bytes) of the shader, some of its values changed"""
        at, data = {}, b""
        for name, (kind, values) in self.SHADER.items():
            at[name] = len(data)
            data += struct.pack("<" + kind, *changes.get(name.replace(" ", "_"), values))
        return at, data

    def map(self, data):
        tags = {k: types.SimpleNamespace(group_name="senv", name="wall", address=0) for k in (1, 2)}
        tags.update({k: types.SimpleNamespace(group_name="bitm", name="map", datum=k) for k in (5, 6)})
        return types.SimpleNamespace(name="damnation", tag=tags.get, read=lambda at, size: data[at:at + size])

    def images(self):
        """the maps' pictures: white, but for the cube map"""
        grey = (round(self.CUBE * 255),) * 3
        return (mock.patch.object(level_light, "bitmap_images", lambda xmap, tag, defs: [
                    types.SimpleNamespace(cube=tag.datum == 6, size=6, offset=0)]),
                mock.patch.object(level_light, "decode", lambda xmap, image, limit: Image.new(
                    "RGBA", (2, 2), (grey if image.cube else (255,) * 3) + (255,))))

    def test_which_colour_is_which(self):
        """a floor is seen from the side alone (its "parallel" colour and
        brightness), a wall from the front too (its "perpendicular" ones)"""
        at, data = self.shader(perpendicular_brightness=(0.8,), parallel_brightness=(0.2,),
                               perpendicular_color=(1.0, 0.0, 0.0), parallel_color=(0.0, 0.0, 1.0))
        images, decode = self.images()
        with images, decode:
            reflection = level_light.look(self.map(data), None, at, types.SimpleNamespace(address=0), None).reflection
        floor, wall = reflection.added(self.UP), reflection.added(self.NORTH)
        for a, b in zip(floor, (0.2 * self.CUBE ** 8, 0.2 * self.CUBE ** 8, 0.2 * self.CUBE)):
            self.assertAlmostEqual(a, b, 5)
        self.assertGreater(wall[0], 5 * floor[0])
        self.assertGreater(sum(wall), sum(floor))

    def written(self):
        """a wall and a natural ground of one triangle each, through write():
        (the wall's vertices' colours, the ground's tile's colours), 0..1"""
        at, data = self.shader()
        page = (8, 8, [(round(self.LIGHT * 255),) * 3] * 64)
        images, decode = self.images()
        with tempfile.TemporaryDirectory() as folder, images, decode:
            b = LevelBuilder(self.map(data), None, "damnation", folder)
            b.fields = lambda name: at
            b.wall_colours = lambda tag, base: ([1.0] * 3, [self.COLOUR] * 3)
            b.colour_tiles, b.light_tint = True, None
            b.textures = [Texture("grey", 64, 64, (0.8, 0.8, 0.8))]
            ground = Terrain(types.SimpleNamespace(sample=lambda uv: (1.0,) * 4), [1])
            ground.image, ground.tint = Image.new("RGBA", (8, 8), (255,) * 4), (((1.0,) * 3, (0.0,) * 3),) * 3

            def build(bsp_tag):
                b.material_by_shader = {1: b.add_material(0, 0),
                                        2: b.add_material(0, MATERIAL_DETAIL | MATERIAL_TILED, terrain=ground)}
                surfaces = []
                for material, normal, places in ((0, self.NORTH, ((0, 0, 0), (1, 0, 0), (0, 0, 1))),
                                                 (1, self.UP, ((0, 0, 0), (1, 0, 0), (0, 1, 0)))):
                    corners = [(tuple(map(float, place)), normal, uv, (self.LIGHT,) * 3, (page, 0.5, 0.5))
                               for place, uv in zip(places, ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0)))]
                    b.directions.update((id(v), self.FALLS) for v in corners)
                    surfaces.append([(material, *corners)])
                return [([0, 1], [0])], surfaces
            # (no scenario: no permanent decals)
            b.build, b.bake_decals = build, lambda surface_info, bsp_tag: {}
            path = Path(folder) / "level.lvl"
            b.write(path, None)
            level_file, tiles = path.read_bytes(), path.with_suffix(".tiles").read_bytes()
        batch, vertices = struct.unpack_from(">II", level_file, 32)
        # (the wall's material is the first, so its batch is too; vertices in pairs)
        self.assertEqual(struct.unpack_from(">HBBI", level_file, batch), (0, 4, 1, 0))
        wall = [[c / 255 for c in level_file[vertices + at:vertices + at + 3]] for at in (16, 20, 48)]
        *_, count, _, entries, resident, _, _, _ = struct.unpack_from(">4sIHHIIIII", tiles)
        self.assertEqual(count, 1)
        _, _, _, size, _, _, _, first, _ = struct.unpack_from(">HBBBBBBII", tiles, entries)
        texels = struct.unpack_from(f">{1 << (size >> 4) + (size & 15)}H", tiles, resident + first)
        return wall, [[(t >> down & 31) / 31 for down in (11, 6, 1)] for t in texels]

    def test_the_light_arrives_in_the_files(self):
        """on a wall's vertices and in a natural ground's tile: the light's
        direction and the reflection, each of them gone with its switch"""
        left = level_light.reflection_light((self.LIGHT,) * 3, 0.0)
        added = 0.4 * self.CUBE * left / self.COLOUR
        for direction in (True, False):
            for reflection in (True, False):
                light = self.LIGHT * (self.FALLS[1] if direction else 1.0) + (added if reflection else 0.0)
                with self.subTest(direction=direction, reflection=reflection), \
                        mock.patch.object(level_light, "DIRECTION", direction), \
                        mock.patch.object(level_light, "REFLECTION", reflection):
                    wall, tile = self.written()
                    for found, step in [(c, 255) for v in wall for c in v] + [(c, 31) for t in tile for c in t]:
                        self.assertLess(abs(found - light), 1.0 / step)

    def test_halfway_along_an_edge(self):
        """a vertex between two: the mean of their light's directions"""
        b = LevelBuilder(self.map(b""), None, "damnation", "")
        b.midpoints, page = {}, (8, 8, [(102,) * 3] * 64)
        p, q = (((x, 0.0, 0.0), self.UP, (x, 0.0), (0.4,) * 3, (page, x, 0.5)) for x in (0.25, 0.75))
        b.directions = {id(p): (0.2, -0.4), id(q): (0.8, 1.0)}
        middle = b.midpoint(p, q)
        for a, c in zip(b.directions[id(middle)], (0.5, 0.3)):
            self.assertAlmostEqual(a, c)
        self.assertIs(b.midpoint(q, p), middle)


if __name__ == "__main__":
    unittest.main()
