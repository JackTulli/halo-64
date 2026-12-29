"""A map's ground mist in its level (tools/n64/level_mist.py)."""

import struct
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from tools.n64 import level, level_light, level_mist
from tools.n64.level import LevelBuilder, Terrain, Texture

CURVE = [0.0, 0.25, 0.75, 1.0]


def vertex(x, y, z, light=(0.5, 0.5, 0.5)):
    return ((x, y, z), (0.0, 0.0, 1.0), (x, y), light, None)


def builder(tint=(1.0, 1.0, 1.0), detail=1.0, doubling=2.0):
    """a level with one grey material (a mean of 0.4, doubled, or by its tint
    only so many times as bright: level.py DETAIL_LIGHT), its shader's detail
    maps brightening by detail"""
    b = LevelBuilder.__new__(LevelBuilder)
    b.map = types.SimpleNamespace(tag=lambda datum: types.SimpleNamespace(group_name="senv"))
    b.texture_brightness = 2.0
    b.textures = [Texture("grey", 64, 64, (0.8, 0.8, 0.8))]
    b.shader_doubling = {7: [doubling] * 3} if doubling != 2.0 else {}
    b.materials, b.material_tint, b.material_terrain = [(0, 0)], [[t * doubling / 2.0 for t in tint]], [None]
    b.material_by_shader = {7: 0}
    same = ([1.0] * 3, [0.0] * 3)
    b.detail_tint = lambda tag, blended: (([detail] * 3, [0.0] * 3), same, same)
    return b


# the box that every eye is in
EVERYWHERE = [-level.EVERYWHERE] * 3 + [level.EVERYWHERE] * 3
# a pit's mist, 20 under the level's zero
PIT = level_mist.Mist(-20.0, (0.2, 0.6, 1.0), 1.0, 20.0, CURVE, True)


def pit():
    """a square pit from 5 to -60 with a pier in it, and a deck over it:
    (surfaces, clusters) without their material"""
    def tube(half, facing):
        ring = [(-half, -half), (half, -half), (half, half), (-half, half)][::facing]
        low, high = ([vertex(*p, z) for p in ring] for z in (-60, 5))
        return [t for i in range(4) for k in [(i + 1) % 4] for t in (
            (low[i], high[k], low[k]), (low[i], high[i], high[k]))]

    ground = [(vertex(-40, -40, -60), vertex(40, -40, -60), vertex(40, 40, -60))]
    deck = [(vertex(-4, -4, 5), vertex(4, -4, 5), vertex(4, 4, 5))]
    return [tube(40, 1), tube(4, -1), ground, deck], [([0, 2], (0,)), ([1], (1, 2)), ([3], (3,))]


class MistTests(unittest.TestCase):
    def setUp(self):
        self.mist = level_mist.Mist(1.0, (0.2, 0.6, 1.0), 0.5, 2.0, CURVE)

    def test_the_share_grows_with_the_depth_to_the_tags_density(self):
        shares = [self.mist.share(z) for z in (2.0, 1.0, 0.5, 0.0, -0.5, -1.0, -9.0)]
        self.assertEqual(shares, sorted(shares))
        self.assertEqual(shares[:2], [0.0, 0.0])
        self.assertAlmostEqual(self.mist.share(0.0), 0.25)
        self.assertEqual(shares[-2:], [0.5, 0.5])

    def test_the_floor_is_seen_in_halos_colour(self):
        for tint, detail, doubling in (((1.0, 1.0, 1.0), 1.0, 2.0), ((1.2, 1.0, 0.7), 1.8, 2.0),
                                       ((1.2, 1.0, 0.7), 1.8, 1.8), ((1.0, 1.0, 1.0), 1.0, 1.5)):
            b = builder(tint, detail, doubling)
            floor = [(0, vertex(0, 0, 0), vertex(1, 0, 0), vertex(0, 1, 0))]
            self.assertEqual(level_mist.bake(b, [floor], self.mist), 1)
            here = [0.8 * t * light for t, light in zip(b.material_tint[0], floor[0][1][3])]
            halo = [0.75 * 0.5 * 0.4 * t * detail + 0.25 * m for t, m in zip(tint, self.mist.colour)]
            for a, c in zip(here, halo):
                self.assertAlmostEqual(a, c)

    def test_the_ground_in_the_mist_ends_near_its_plane(self):
        for top, inside in ((1.1, True), (1.2, False)):
            self.assertEqual(self.mist.holds([vertex(0, 0, 0), vertex(9, 0, 0), vertex(0, 9, top)]), inside)
        self.assertFalse(self.mist.holds([vertex(0, 0, 1), vertex(9, 0, 1), vertex(0, 9, 1.1)]))

    def test_a_wall_and_what_is_over_the_plane_keep_their_light(self):
        foot = vertex(0, 0, 0)
        wall = (0, vertex(5, 0, 0), vertex(6, 0, 0), vertex(5, 0, 4))
        over = (0, vertex(0, 0, 2), vertex(1, 0, 2), vertex(0, 1, 2))
        surfaces = [[(0, foot, vertex(1, 0, 0), vertex(0, 1, 0))], [wall], None, [over]]
        self.assertEqual(level_mist.bake(builder(), surfaces, self.mist), 1)
        self.assertEqual(surfaces[1], [wall])
        self.assertEqual(surfaces[3], [over])

    def test_a_slope_shares_the_floors_vertices_and_a_wall_does_not(self):
        a, b, c, top = vertex(0, 0, 0), vertex(1, 0, 0), vertex(0, 1, 0), vertex(0, -6, 4)
        low = (0, a, b, vertex(0, 0, 1))
        surfaces = [[(0, a, b, c)], [(0, a, b, top)], [low]]
        self.assertEqual(level_mist.bake(builder(), surfaces, self.mist), 1)
        floor, slope = surfaces[0][0], surfaces[1][0]
        self.assertIs(floor[1], slope[1])
        self.assertIs(floor[2], slope[2])
        self.assertIs(slope[3], top)
        self.assertNotEqual(floor[1][3], a[3])
        self.assertEqual(surfaces[2], [low])

    def test_only_an_environment_shaders_texture_takes_it(self):
        for change in ({"material_terrain": [Terrain(None, [])]}, {"material_by_shader": {}}, {"materials": [(-1, 0)]}):
            b = builder()
            vars(b).update(change)
            floor = [(0, vertex(0, 0, 0), vertex(1, 0, 0), vertex(0, 1, 0))]
            same = list(floor)
            self.assertEqual(level_mist.bake(b, [floor], self.mist), 0)
            self.assertEqual(floor, same)

    def test_a_weaker_light_needs_fewer_triangles(self):
        b = builder()
        page = (100, 100, None)
        b.light = lambda page, u, v: (0.65, 0.65, 0.65)
        p, q = (vertex(x, 0, 0)[:4] + ((page, x * 0.1, 0.0),) for x in (0, 1))
        self.assertTrue(b.lightmap_wants_split(p, q))
        self.assertFalse(b.lightmap_wants_split(p, q, 0.6))

    def test_the_floor_is_split_less_than_a_wall_in_the_mist(self):
        page = (100, 100, None)

        def triangle(*points):
            return tuple(vertex(*p)[:4] + ((page, i * 0.1, 0.0),) for i, p in enumerate(points))
        floor = triangle((0, 0, -1), (1, 0, -1), (0, 1, -1))
        wall = triangle((5, 0, -1), (6, 0, -1), (5, 0, -0.5))
        for mist, pieces in ((None, 4), (self.mist, 1)):
            b = builder()
            b.mist, b.split_depth, b.split_terrain, b.edge_splits, b.midpoints = mist, 1, None, {}, {}
            b.directions = {id(v): (0.0, 1.0) for v in floor + wall}
            b.light = lambda page, u, v: (0.65, 0.65, 0.65)
            self.assertEqual(len(b.split_by_lightmap(floor)), pieces)
            self.assertEqual(len(b.split_by_lightmap(wall)), 4)

    def test_a_pit_is_emptied_and_its_mist_stands_in_it(self):
        """the level ends a little under the plane, on no more triangles; under
        that a room and a pier of mist"""
        def normal(t):
            a, b = ([t[i][0][k] - t[1][0][k] for k in range(3)] for i in (2, 3))
            return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]

        b = builder()
        b.materials.insert(0, (-1, level_mist.MATERIAL_MIST))
        b.material_tint, b.material_terrain = b.material_tint * 2, b.material_terrain * 2
        surfaces, clusters = pit()
        surfaces = [[(1,) + t for t in s] for s in surfaces] + [None]
        count = level_mist.add(b, clusters, surfaces, PIT)
        top, bottom = (-20 - 20 * share for share in (level_mist.FIRST, level_mist.LAST))
        self.assertEqual([len(s) for s in surfaces[:4]], [8, 8, 0, 1])
        self.assertEqual(min(v[0][2] for s in surfaces[:4] for t in s for v in t[1:]), top)
        self.assertEqual([c[1] for c in clusters[3:]], [[0, 1, 2]] * 2)
        room, pier = (surfaces[c[0][0]] for c in clusters[3:])
        self.assertEqual(len(room) + len(pier), count)
        self.assertEqual({t[0] for t in room + pier}, {0})
        # (more than a picture point at 55 units: level_mist.JOIN)
        self.assertGreater(level_mist.JOIN, 0.2)
        for part, half, facing, over in ((room, 40, -1, 0), (pier, 4, 1, level_mist.JOIN)):
            for t in part:
                middle = [sum(v[0][k] for v in t[1:]) / 3 for k in (0, 1)]
                n = normal(t)
                if n[2]:
                    self.assertGreater(n[2], 0)
                else:
                    self.assertGreater((n[0] * middle[0] + n[1] * middle[1]) * facing, 0)
                for v in t[1:]:
                    self.assertIn(v[0][2], (top + over, bottom))
                    self.assertAlmostEqual(max(abs(v[0][0]), abs(v[0][1])) if v[0][:2] != (0, 0) else half, half, 1)
                    self.assertEqual(v[3], PIT.colour if v[0][2] == bottom else (0.4, 0.4, 0.4))

    def test_a_leaning_wall_is_cut_along_its_steepest_edge(self):
        """and the wall beside it is moved to the same place: no gap"""
        foot, near, far, side = vertex(-10, 0, -60), vertex(-20, 0, 5), vertex(20, 0, 5), vertex(20, 30, 5)
        surfaces = [[(0, foot, far, near)], [(0, foot, side, far)]]
        crossings, touched = level_mist.empty(builder(), surfaces, -34.0)
        self.assertEqual(touched, {0, 1})
        for ((_, *corners),), kept in zip(surfaces, ((far, near), (side, far))):
            self.assertEqual(tuple(corners[1:]), kept)
            for a, c in zip(corners[0][0], (-14.0, 0.0, -34.0)):
                self.assertAlmostEqual(a, c)
        for a, c in zip(sorted(crossings[0][:2])[0], (-14.0, 0.0)):
            self.assertAlmostEqual(a, c)

    def test_the_mists_material_is_the_levels(self):
        self.assertEqual(level_mist.MATERIAL_MIST, level.MATERIAL_MIST)


FIELDS = {
    "ScenarioStructureBSP": {"fog planes": 0, "fog palette": 12},
    "ScenarioStructureBSPFogPlane": {"plane": 4},
    "ScenarioStructureBSPFogPalette": {"fog": 32},
    "Fog": {"flags": 0, "maximum density": 4, "opaque depth": 8, "color": 12},
}


def fake_map(name="chillout", planes=1, normal=1.0, flags=0):
    """a map with one fog plane at 0.25, 2 deep, its colour (0.2, 0.6, 1)"""
    memory = bytearray(256)
    struct.pack_into("<iI4xiI", memory, 0, planes, 64, 1, 96)
    struct.pack_into("<4f", memory, 68, 0.0, 0.0, normal, 0.25)
    struct.pack_into("<I", memory, 96 + 32 + 12, 7)
    struct.pack_into("<I5f", memory, 160, flags, 0.5, 2.0, 0.2, 0.6, 1.0)
    tags = {7: types.SimpleNamespace(name="fog", address=160)}
    curve = types.SimpleNamespace(name=level_mist.DENSITY_MAP, address=0)
    return types.SimpleNamespace(name=name, bsps=[(types.SimpleNamespace(address=0),)], tags=[None, curve],
                                 tag=tags.get, read=lambda at, size: bytes(memory[at:at + size]))


class ReadTests(unittest.TestCase):
    def read(self, **changes):
        defs = types.SimpleNamespace(fields=lambda name: [(o, types.SimpleNamespace(name=n))
                                                          for n, o in FIELDS[name].items()])
        image = Image.new("RGBA", (4, 2))
        for i, share in enumerate(CURVE):
            image.putpixel((i, 1), (0, 0, 0, round(share * 255)))
        with mock.patch.object(level_mist, "bitmap_images", return_value=[None]), \
                mock.patch.object(level_mist, "decode", return_value=image):
            return level_mist.read(fake_map(**changes), defs)

    def test_the_plane_and_its_fog(self):
        mist = self.read()
        self.assertEqual((mist.height, mist.density, mist.depth), (0.25, 0.5, 2.0))
        for a, c in zip(mist.colour, (0.2, 0.6, 1.0)):
            self.assertAlmostEqual(a, c, 6)
        self.assertFalse(mist.fills_pit)
        self.assertTrue(self.read(name="gephyrophobia").fills_pit)
        self.assertEqual(mist.curve, [round(share * 255) / 255 for share in CURVE])

    def test_no_mist_for_other_maps_and_planes(self):
        for changes in ({"name": "bloodgulch"}, {"planes": 0}, {"planes": 2}, {"normal": 0.9},
                        {"flags": level_mist.ATMOSPHERE_DOMINANT}):
            self.assertIsNone(self.read(**changes), changes)
        self.assertIsNone(level_mist.read(None, None))


class WriteTests(unittest.TestCase):
    """a level's file with its mist (level.py write)"""

    def write(self, mist, custom=False, split_depth=None, surfaces=None, clusters=None):
        b = LevelBuilder(types.SimpleNamespace(name="chillout", tag=builder().map.tag), None, "chillout", "",
                         split_depth)
        b.custom = custom
        b.detail_tint = builder().detail_tint
        b.textures = [Texture("grey", 64, 64, (0.8, 0.8, 0.8))]

        def build(bsp_tag):
            grey = b.add_material(0, 0)
            b.material_by_shader = {7: grey}
            floor = [(vertex(0, 0, 0), vertex(1, 0, 0), vertex(0, 1, 0))]
            info = [[(grey,) + t for t in s] for s in surfaces or [floor]]
            return clusters or [([0], [0])], info
        b.build = build
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(level_light, "light_walls", return_value=({}, {})), \
                mock.patch.object(level_mist, "read", return_value=mist) as read:
            path = Path(folder) / "level.lvl"
            stats = b.write(path, None)
            return path.read_bytes(), stats, read.call_count

    def colours(self, data):
        vertices, size = struct.unpack_from(">II", data, 36)
        return [data[at + k:at + k + 3] for at in range(vertices, vertices + size, 32) for k in (16, 20)]

    def test_both_levels_have_the_mist(self):
        mist = level_mist.Mist(1.0, (0.2, 0.6, 1.0), 0.5, 2.0, CURVE)
        for depth in (None, 0):
            plain, without, _ = self.write(None, split_depth=depth)
            data, stats, _ = self.write(mist, split_depth=depth)
            self.assertNotIn("triangles in the mist", without)
            self.assertEqual(stats["triangles in the mist"], 1)
            self.assertEqual(len(data), len(plain))
            self.assertEqual(set(self.colours(plain)), {bytes([128] * 3)})
            # (light 0.5 of the grey 0.8, a quarter of it mist)
            light = [((0.75 * 0.5 * 0.4 + 0.25 * m) / 0.8) * 255 for m in mist.colour]
            for colour in self.colours(data):
                for a, c in zip(colour, light):
                    self.assertAlmostEqual(a, c, delta=1)

    def test_a_pits_mist_is_drawn_first_and_from_everywhere(self):
        """its material is the level's first, its clusters' and batches' boxes
        hold every eye; what is over it keeps its own"""
        surfaces, clusters = pit()
        for depth in (None, 0):
            data, stats, _ = self.write(PIT, split_depth=depth, surfaces=surfaces, clusters=list(clusters))
            materials, cluster_count, batches = struct.unpack_from(">3H", data, 14)
            _, material_at, cluster_at, batch_at = struct.unpack_from(">4I", data, 20)
            self.assertEqual([struct.unpack_from(">hH", data, material_at + 4 * i) for i in range(materials)],
                             [(-1, level.MATERIAL_MIST), (0, 0)])
            order = []
            for c in range(cluster_count):
                *box, first, count, _, _ = struct.unpack_from(">6f4H", data, cluster_at + 32 * c)
                for b in range(first, first + count):
                    material, *own = struct.unpack_from(">H10x6h", data, batch_at + 24 * b)
                    order.append(material)
                    for each in (box, [v / 64 for v in own]):
                        self.assertEqual(each == EVERYWHERE, material == 0)
            self.assertEqual(order, sorted(order, reverse=True))
            self.assertEqual(order.count(0), 2)
            self.assertEqual(stats["triangles in the mist"], 3 * level_mist.RING + 2 * level_mist.PIER)

    def test_a_custom_edition_map_of_the_same_name_has_none(self):
        mist = level_mist.Mist(1.0, (0.2, 0.6, 1.0), 0.5, 2.0, CURVE)
        data, _, reads = self.write(mist, custom=True)
        self.assertEqual((data, reads), (self.write(None)[0], 0))


if __name__ == "__main__":
    unittest.main()
