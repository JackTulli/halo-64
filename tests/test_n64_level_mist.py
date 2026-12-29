"""A map's ground mist in its level (tools/n64/level_mist.py)."""

import math
import re
import shutil
import struct
import subprocess
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from tools.n64 import level, level_mist
from tools.n64.level import LevelBuilder, Terrain, Texture

RENDERER = Path(__file__).resolve().parents[1] / "port/n64/src/n64_render.c"
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
CURVE = [0.0, 0.25, 0.75, 1.0]


def vertex(x, y, z, light=(0.5, 0.5, 0.5)):
    return ((x, y, z), (0.0, 0.0, 1.0), (x, y), light, None)


def builder(tint=(1.0, 1.0, 1.0), detail=1.0):
    """a level with one grey material (a mean of 0.4, doubled), its shader's
    detail maps brightening by detail"""
    b = LevelBuilder.__new__(LevelBuilder)
    b.map = types.SimpleNamespace(tag=lambda datum: types.SimpleNamespace(group_name="senv"))
    b.texture_brightness = 2.0
    b.textures = [Texture("grey", 64, 64, (0.8, 0.8, 0.8))]
    b.materials, b.material_tint, b.material_terrain = [(0, 0)], [tint], [None]
    b.material_by_shader = {7: 0}
    same = ([1.0] * 3, [0.0] * 3)
    b.detail_tint = lambda tag, blended: (([detail] * 3, [0.0] * 3), same, same)
    b.mist_on_walls = False
    return b


def grain(builder, shader):
    """a floor's texture (level_mist.py grain) of one grey: 0.6"""
    return Image.new("L", (level_mist.GRAIN, level_mist.GRAIN), 153), 0.6


def area(triangles):
    """the area of triangles (their vertices alone)"""
    def one(t):
        a, b = ([t[i][0][k] - t[0][0][k] for k in range(3)] for i in (1, 2))
        return math.hypot(a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]) / 2
    return sum(one(t) for t in triangles)


class MistTests(unittest.TestCase):
    def setUp(self):
        self.mist = level_mist.Mist(1.0, (0.2, 0.6, 1.0), 0.5, 2.0, CURVE)

    def test_the_share_grows_with_the_depth_to_the_tags_density(self):
        shares = [self.mist.share(z) for z in (2.0, 1.0, 0.5, 0.0, -0.5, -1.0, -9.0)]
        self.assertEqual(shares, sorted(shares))
        self.assertEqual(shares[:2], [0.0, 0.0])
        self.assertAlmostEqual(self.mist.share(0.0), 0.25)
        self.assertEqual(shares[-2:], [0.5, 0.5])

    def test_a_slope_is_seen_in_halos_colour(self):
        for tint, detail in (((1.0, 1.0, 1.0), 1.0), ((1.2, 1.0, 0.7), 1.8)):
            b = builder(tint, detail)
            floor = [(0, vertex(0, 0, 0), vertex(1, 0, 0), vertex(0, 1, 0.1))]
            self.assertEqual(level_mist.bake(b, [floor], self.mist), 1)
            here = [0.8 * t * light for t, light in zip(b.material_tint[0], floor[0][1][3])]
            halo = [0.75 * 0.5 * 0.4 * t * detail + 0.25 * m for t, m in zip(tint, self.mist.colour)]
            for a, c in zip(here, halo):
                self.assertAlmostEqual(a, c)

    def test_the_ground_in_the_mist_ends_near_its_plane(self):
        for top, inside in ((1.1, True), (1.2, False)):
            self.assertEqual(self.mist.holds([vertex(0, 0, 0), vertex(9, 0, 0), vertex(0, 9, top)]), inside)
        self.assertFalse(self.mist.holds([vertex(0, 0, 1), vertex(9, 0, 1), vertex(0, 9, 1.1)]))

    def test_a_wall_the_floor_and_what_is_over_the_plane_keep_their_light(self):
        """the level floor has the mist from lay"""
        wall = (0, vertex(5, 0, 0), vertex(6, 0, 0), vertex(5, 0, 4))
        over = (0, vertex(0, 0, 2), vertex(1, 0, 2), vertex(0, 1, 2))
        floor = (0, vertex(0, 0, 0), vertex(1, 0, 0), vertex(0, 1, 0))
        surfaces = [[floor], [wall], None, [over], [(0, vertex(0, 0, 0), vertex(1, 0, 0), vertex(0, 1, 0.1))]]
        self.assertEqual(level_mist.bake(builder(), surfaces, self.mist), 1)
        self.assertEqual(surfaces[0], [floor])
        self.assertEqual(surfaces[1], [wall])
        self.assertEqual(surfaces[3], [over])

    def test_a_slope_has_the_mist_where_it_meets_the_floor_and_a_wall_does_not(self):
        a, b, c, top = vertex(0, 0, 0), vertex(1, 0, 0), vertex(0, 1, 0), vertex(0, -6, 4)
        floor, low = (0, a, b, c), (0, a, b, vertex(0, 0, 1))
        surfaces = [[floor], [(0, a, b, top)], [low]]
        level_mist.bake(builder(), surfaces, self.mist)
        slope = surfaces[1][0]
        self.assertIs(slope[3], top)
        for v, before in zip(slope[1:3], (a, b)):
            self.assertEqual(v[:3], before[:3])
            self.assertNotEqual(v[3], before[3])
        self.assertEqual((surfaces[0], surfaces[2]), ([floor], [low]))

    def test_only_an_environment_shaders_texture_takes_it(self):
        for change in ({"material_terrain": [Terrain(None, [])]}, {"material_by_shader": {}}, {"materials": [(-1, 0)]}):
            for form, height in ((level_mist.bake, 0.1), (lambda *a: level_mist.lay(a[0], [([0], (0,))], *a[1:]), 0)):
                b = builder()
                vars(b).update(change)
                floor = [(0, vertex(0, 0, 0), vertex(1, 0, 0), vertex(0, 1, height))]
                same = list(floor)
                self.assertEqual(form(b, [floor], self.mist), 0)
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
            b.light = lambda page, u, v: (0.65, 0.65, 0.65)
            self.assertEqual(len(b.split_by_lightmap(floor)), pieces)
            self.assertEqual(len(b.split_by_lightmap(wall)), 4)

    def test_the_mists_materials_are_the_levels(self):
        self.assertEqual((level_mist.MATERIAL_MISTY, level_mist.MATERIAL_SLIDE),
                         (level.MATERIAL_FALLS, level.MATERIAL_SLIDE))
        self.assertEqual(level_mist.BLENDED, level.MATERIAL_TRANSPARENT | level.MATERIAL_WATER | level.MATERIAL_BLEND |
                         level.MATERIAL_OVERLAY)


def laid(surfaces, walls=False, clusters=None, more=(), **changes):
    """surfaces with the mist laid on their floor: (builder, triangles)"""
    b = builder(**changes)
    b.materials += more
    b.material_tint, b.material_terrain = ([v[0]] * len(b.materials) for v in (b.material_tint, b.material_terrain))
    b.material_shade, b.material_uv_scale = [1.0] * len(b.materials), [(1.0, 1.0)] * len(b.materials)
    b.material_size, b.overlay_of, b.mist_on_walls = {}, {}, walls
    b.sprites = []

    def sprite(builder, image, form):
        b.sprites.append((image, form))
        b.textures.append(Texture(f"{len(b.textures)}", *image.size))
        return len(b.textures) - 1
    with mock.patch.object(level_mist, "grain", grain), mock.patch.object(level_mist, "sprite", sprite):
        b.laid = level_mist.lay(b, clusters or [(list(range(len(surfaces))), (0,))], surfaces, MIST)
    return b


# Chill Out's height and colour, on CURVE
MIST = level_mist.Mist(0.25, (0.2, 0.6, 1.0), 0.5, 1.0, CURVE)


class FloorTests(unittest.TestCase):
    """the floor that shows the mist (level_mist.py lay)"""

    def floor(self, height=0.0, light=(0.5, 0.4, 0.3)):
        return (0,) + tuple(vertex(x, y, height, light) for x, y in ((0, 0), (4, 0), (0, 4)))

    def test_the_level_floor_has_a_material_of_its_own(self):
        """not a smaller floor at another height, a slope or a wall; the light
        is Halo's of that texture, over the grain's mean"""
        wall, slope = ((0, vertex(9, 0, 0), vertex(9, 1, 0), vertex(z, 0, 3)) for z in (9, 5))
        step = (0, vertex(8, 0, 0.125), vertex(9, 0, 0.125), vertex(8, 1, 0.125))
        surfaces = [[self.floor()], [wall, slope], None, [step]]
        b = laid(surfaces, detail=1.8)
        self.assertEqual((b.laid, b.mist_floor), (1, 0.0))
        self.assertEqual((surfaces[1], surfaces[3]), ([wall, slope], [step]))
        material, *corners = surfaces[0][0]
        texture, flags = b.materials[material]
        self.assertEqual(flags, level.MATERIAL_FALLS | level.MATERIAL_SLIDE)
        for v, before in zip(corners, self.floor()[1:]):
            self.assertEqual((v[:2], v[4:]), (before[:2], before[4:]))
            for light, was in zip(v[3], before[3]):
                self.assertAlmostEqual(light * 0.6, was * 0.4 * 1.8)
        # the grain and the pattern, in this order
        self.assertEqual([(i.size, f) for i, f in b.sprites], [((64, 64), "I4"), ((32, 64), "I8")])
        self.assertEqual(texture, len(b.textures) - 2)

    def test_its_texture_is_as_large_as_halos(self):
        """a vertex's texture coordinates are its place: the shader's texture
        once a unit is the grain once a unit, both ways"""
        surfaces = [[self.floor()]]
        b = laid(surfaces)
        size = b.material_size[surfaces[0][0][0]]
        # (the coordinates finer than the grain's texels)
        finer = 2 ** level_mist.FINER
        self.assertEqual(size, (256 * finer, 512 * finer))
        for v in surfaces[0][0][1:]:
            self.assertAlmostEqual(v[2][0] * size[0], v[0][0] * 64 * finer)
            self.assertAlmostEqual(v[2][1] * size[1], -v[0][1] * 64 * finer)

    def test_the_pattern_repeats_without_a_seam(self):
        image = level_mist.pattern()
        self.assertEqual(image.tobytes(), level_mist.pattern().tobytes())
        width, height = image.size
        share = [[image.getpixel((x, y)) / 255 for x in range(width)] for y in range(height)]
        every = [s for row in share for s in row]
        self.assertAlmostEqual(sum(every) / len(every), level_mist.SHARE_MEAN, 2)
        self.assertLessEqual(max(abs(s - level_mist.SHARE_MEAN) for s in every), level_mist.SHARE_SWING * 1.25)
        # (more than half of the swing is used)
        self.assertGreater(max(every) - min(every), level_mist.SHARE_SWING)

        def steps(rows):
            return max(abs(a - b) for one, other in zip(rows, rows[1:]) for a, b in zip(one, other))
        for rows in (share, list(zip(*share))):
            self.assertLessEqual(max(abs(a - b) for a, b in zip(rows[0], rows[-1])), steps(rows) * 1.2)


class CutTests(unittest.TestCase):
    """the feet of what stands in the mist (level_mist.py cut)"""

    def quad(self, x0=0, x1=4, z0=0, z1=2, material=0, bright=None):
        """a wall along x of two triangles, its light even (or brighter at
        the corner bright)"""
        def at(x, z):
            light = 0.2 + 0.1 * (x - x0) / (x1 - x0) + 0.3 * (z - z0) / (z1 - z0) + (0.4 if (x, z) == bright else 0)
            return vertex(x, 0, z, (light,) * 3)[:2] + ((x / 2, z / 2), (light,) * 3, None)
        a, b, c, d = at(x0, z0), at(x1, z0), at(x1, z1), at(x0, z1)
        return [(material, a, b, c), (material, a, c, d)]

    def ground(self):
        return [(0, vertex(0, 0, 0), vertex(30, 0, 0), vertex(0, 30, 0))]

    def cut(self, wall, **more):
        surfaces = [self.ground(), list(wall)]
        b = laid(surfaces, walls=True, **more)
        flags = [b.materials[t[0]][1] for t in surfaces[1]]
        feet = [t for t, f in zip(surfaces[1], flags) if f & level.MATERIAL_FALLS]
        return b, feet, [t for t in surfaces[1] if t not in feet]

    def test_the_mists_top_is_halos(self):
        """under the plane, on the file's grid, where the straight line that
        the vertices make of the share has its end"""
        self.assertEqual(MIST.top() * level_mist.GRID, round(MIST.top() * level_mist.GRID))
        self.assertTrue(0 < MIST.top() < MIST.height)
        self.assertEqual((MIST.foot(MIST.top(), 0.0), MIST.foot(9.0, 0.0)), (0.0, 0.0))
        self.assertAlmostEqual(MIST.foot(0.0, 0.0), MIST.share(0.0))
        self.assertAlmostEqual(MIST.foot(MIST.top() / 2, 0.0), MIST.share(0.0) / 2)

    def test_a_wall_is_cut_at_the_top_and_keeps_its_look(self):
        wall = self.quad()
        _, feet, rest = self.cut(wall)
        top = MIST.top()
        # (neighbours cut as one: two triangles over the cut, not three)
        self.assertEqual((len(feet), len(rest)), (2, 2))
        self.assertAlmostEqual(area(t[1:] for t in feet), 4 * top)
        self.assertAlmostEqual(area(t[1:] for t in rest), 4 * (2 - top))
        for triangles, low, high in ((feet, 0, top), (rest, top, 2)):
            for _, *corners in triangles:
                facing = level_mist.normal([v[0] for v in corners])
                self.assertAlmostEqual(facing[1], level_mist.normal([v[0] for v in wall[0][1:]])[1])
                for (x, y, z), _, uv, light, _ in corners:
                    self.assertTrue(low <= z <= high)
                    self.assertAlmostEqual(uv[0], x / 2)
                    self.assertAlmostEqual(uv[1], z / 2)
                    self.assertAlmostEqual(light[0], 0.2 + 0.1 * x / 4 + 0.15 * z)

    def test_the_light_of_an_uneven_wall_stays(self):
        """one corner brighter: at any place the light is as it was, nearly --
        where joining the triangles would change it, each is cut alone"""
        alone = 0
        for bright in ((0, 0), (4, 0), (4, 2), (0, 2)):
            wall = self.quad(z1=0.5, bright=bright)
            _, feet, rest = self.cut(wall)
            alone += len(feet) + len(rest) > 4
            for _, *old in wall:
                for x in range(1, 9):
                    for y in range(1, 10 - x):
                        shares = x / 10, y / 10, 1 - x / 10 - y / 10
                        at = [sum(k * v[0][c] for k, v in zip(shares, old)) for c in range(3)]
                        new = level_mist.inside([t[1:] for t in feet + rest if (t in feet) == (at[2] < MIST.top())],
                                                at, (0, -1, 0))
                        for a, c in zip(level_mist.values(old, at)[1], level_mist.values(new, at)[1]):
                            self.assertAlmostEqual(a, c, delta=level_mist.Cut.LIGHT * 1.1)
        self.assertGreater(alone, 0)

    def test_what_is_under_the_top_is_all_foot(self):
        _, feet, rest = self.cut(self.quad(z1=0.125))
        self.assertEqual((len(feet), len(rest)), (2, 0))
        # (its foot no more than a file's step under the top: not worth a cut)
        wall = self.quad(z0=MIST.top() - 0.5 / level_mist.GRID)
        self.assertEqual(self.cut(wall)[1:], ([], wall))

    def test_a_ramps_neighbours_keep_their_edges(self):
        """a slope of four triangles about a corner that is a little over the
        top, on it or a little under it: the part under the cut and the one over
        it have the same edges, and nothing is open but the slope's outline (a
        line of the background stood on Chill Out's ramp). Also with neighbours
        of another material, whose corners differ by less than the file's step"""
        top, step = MIST.top(), 1 / level_mist.GRID
        outline = [(0, 0, 0), (4, 0, 0), (4, 2, 0.5), (0, 2, 0.5)]

        def places(t):
            return [level_mist.place(v) for v in t[1:]]

        def on_outline(edge):
            return any(all(abs((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) / math.dist(a[:2], b[:2])
                           <= step for p in edge) for a, b in zip(outline, outline[1:] + outline[:1]))
        for tenths in range(-25, 26):
            for nudge in (0, 0.4 * step):
                middle = (2, 1, top + tenths / 10 * step)
                wall = [(k % 2, *(vertex(x + nudge * (k % 2), y, z) for x, y, z in (a, b, middle)))
                        for k, (a, b) in enumerate(zip(outline, outline[1:] + outline[:1]))]
                _, feet, rest = self.cut(wall, more=[(0, 256)])
                self.assertTrue(feet and rest)
                edges = {(a, b) for t in feet + rest for a, b in zip(places(t), places(t)[1:] + places(t)[:1])}
                self.assertEqual([e for e in edges if e[::-1] not in edges and not on_outline(e)], [], tenths)

    def test_a_foots_material_is_a_copy(self):
        """its texture, its flags (a nearer panel stays one), one copy for all"""
        # (the panels' bit, n64_render.c MATERIAL_NEARER)
        flags = level.MATERIAL_DOUBLE | level.MATERIAL_GLOW
        b, feet, _ = self.cut(self.quad(material=1) + self.quad(6, 9, material=1), more=[(0, flags)])
        self.assertEqual({t[0] for t in feet}, {len(b.materials) - 1})
        self.assertEqual(b.materials[feet[0][0]], (0, flags | level.MATERIAL_FALLS))

    def test_a_wall_cut_alone_faces_as_it_did(self):
        """a triangle without a neighbour, its corner over the cut or under it:
        nothing of it turns round, or the renderer would not draw it"""
        for corners in (((0, 0), (4, 0), (4, 2)), ((0, 2), (0, 0), (4, 2)), ((0, 0), (4, 2), (0, 2))):
            wall = [(0, *(vertex(x, 0, z) for x, z in corners))]
            facing = level_mist.normal([v[0] for v in wall[0][1:]])
            _, feet, rest = self.cut(wall)
            self.assertAlmostEqual(area(t[1:] for t in feet + rest), area([wall[0][1:]]))
            self.assertTrue(feet and rest)
            for _, *made in feet + rest:
                self.assertAlmostEqual(level_mist.normal([v[0] for v in made])[1], facing[1])

    def test_glass_water_overlays_and_what_slides_are_not_cut(self):
        for flags in (level.MATERIAL_TRANSPARENT, level.MATERIAL_WATER, level.MATERIAL_BLEND, level.MATERIAL_OVERLAY,
                      level.MATERIAL_SLIDE):
            wall = self.quad(material=1)
            self.assertEqual(self.cut(wall, more=[(0, flags)])[1:], ([], wall))

    def test_every_other_wall_in_the_other_clusters_too(self):
        surfaces = [self.ground(), self.quad(), self.quad(9, 12)]
        b = laid(surfaces, walls=True, clusters=[([0, 1], (0,)), ([2], (1,))])
        self.assertEqual([len(s) for s in surfaces], [1, 4, 4])
        self.assertEqual(b.laid, 5)

    def test_the_lighter_level_keeps_its_walls(self):
        wall = self.quad()
        surfaces = [self.ground(), wall]
        self.assertEqual(laid(surfaces).laid, 1)
        self.assertEqual(surfaces[1], wall)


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
        b.make_sprite = lambda png, fmt, mipmaps=False: "sprite"
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(level_mist, "grain", grain), \
                mock.patch.object(level_mist, "read", return_value=mist) as read:
            b.out_dir = Path(folder)
            path = Path(folder) / "level.lvl"
            stats = b.write(path, None)
            return path.read_bytes(), stats, read.call_count

    def vertices(self, data):
        """by a batch's material: (place, colour with its alpha, texture
        coordinates in texels) of each"""
        scale, = struct.unpack_from(">f", data, 8)
        batch_count, = struct.unpack_from(">H", data, 18)
        material_at, _, batch_at, vertices = struct.unpack_from(">4I", data, 24)
        out = {}
        for i in range(batch_count):
            material, count, _, first = struct.unpack_from(">HBBI", data, batch_at + 24 * i)
            for k in range(count):
                at = vertices + (first + k // 2) * 32
                place = struct.unpack_from(">3h", data, at + 8 * (k % 2))
                out.setdefault(struct.unpack_from(">hH", data, material_at + 4 * material), []).append(
                    ([c * scale for c in place], tuple(data[at + 16 + 4 * (k % 2):at + 20 + 4 * (k % 2)]),
                     [c / 32 for c in struct.unpack_from(">2h", data, at + 24 + 4 * (k % 2))]))
        return out

    def test_both_levels_have_the_mist(self):
        """the floor by its material, in the first one the walls' feet by their
        vertices' alpha; without a mist the file is what it was"""
        wall = [(vertex(1, 0, 0), vertex(1, 1, 0), vertex(1, 0, 2))]
        floor = [(vertex(0, 0, 0), vertex(4, 0, 0), vertex(0, 4, 0))]
        clusters = [([0, 1], [0])]
        for depth in (None, 0):
            plain, without, _ = self.write(None, split_depth=depth, surfaces=[floor, wall], clusters=clusters)
            data, stats, _ = self.write(MIST, split_depth=depth, surfaces=[floor, wall], clusters=clusters)
            self.assertNotIn("triangles in the mist", without)
            # (its textures begin right after a header of 64 bytes)
            self.assertEqual([struct.unpack_from(">I", d, 20)[0] for d in (plain, data)], [64, 68])
            self.assertEqual(list(self.vertices(plain)), [(0, 0)])
            self.assertEqual({c[3] for _, c, _ in self.vertices(plain)[0, 0]}, {255})
            self.assertEqual(tuple(data[64:68]), (0, 51, 153, 255))
            found = self.vertices(data)
            on_floor = found.pop((1, level.MATERIAL_FALLS | level.MATERIAL_SLIDE))
            # (light 0.5 of Halo's 0.4, by the grain's 0.6)
            self.assertEqual({c for _, c, _ in on_floor}, {(85, 85, 85, 255)})
            self.assertEqual({c[3] for _, c, _ in found.pop((0, 0))}, {255})
            if depth == 0:
                self.assertEqual((stats["triangles in the mist"], found), (1, {}))
                continue
            (key, feet), = found.items()
            self.assertEqual((stats["triangles in the mist"], key), (3, (0, level.MATERIAL_FALLS)))
            self.assertEqual({(round(z, 3), 255 - c[3]) for (_, _, z), c, _ in feet},
                             {(0.0, round(255 * MIST.share(0.0))), (round(MIST.top(), 3), 0)})

    def test_a_wide_floor_far_from_the_zero(self):
        """its texture coordinates in the file: the grain's texels, less whole
        patterns (of 256 x 512 of them), so that both textures are right; none
        cut off at the file's range (a batch per triangle here)"""
        floor = [tuple(vertex(x + across, y, 0) for x, y in ((101, -103), (105, -103), (101, -99)))
                 for across in (0, 9, 18)]
        data = self.write(MIST, surfaces=[floor])[0]
        finer = 2 ** level_mist.FINER
        left = [((place[0] * 64 - s / finer) / 256, (-place[1] * 64 - t / finer) / 512) for place, _, (s, t) in
                self.vertices(data)[1, level.MATERIAL_FALLS | level.MATERIAL_SLIDE]]
        self.assertEqual(left, [(round(s), round(t)) for s, t in left])
        self.assertGreater(len(set(left)), 1)

    def test_a_custom_edition_map_of_the_same_name_has_none(self):
        data, _, reads = self.write(MIST, custom=True)
        self.assertEqual((data, reads), (self.write(None, custom=True)[0], 0))


def cut_from(source, start, end="\n}\n"):
    """the renderer's own lines from start to end"""
    at = source.index(start)
    return source[at:source.index(end, at) + len(end)]


def compiled(harness, *arguments):
    """what a C program prints"""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "part.c"
        path.write_text(harness)
        subprocess.run([CC, "-std=gnu11", "-w", "-o", str(path.with_suffix("")), str(path), "-lm"], check=True)
        return subprocess.run([path.with_suffix(""), *map(str, arguments)], check=True, capture_output=True,
                              text=True).stdout


def flags_from(source):
    """the renderer's materials' flags, as numbers for the compiler"""
    return "".join(f"#define MATERIAL_{n} {v}\n" for n, v in re.findall(r"^\tMATERIAL_(\w+) = (\d+),", source, re.M))


@unittest.skipUnless(CC, "no C compiler")
class DrawTests(unittest.TestCase):
    """the renderer's own lines for the mist, compiled for this machine with
    the RDP's calls written down"""

    def test_the_floors_colour(self):
        """record_mist_floor: the grain x the light, then toward the mist's
        colour by the pattern; near the eye (the LOD fraction 0) by one share"""
        source = RENDERER.read_text(encoding="latin-1")
        numbers = dict(re.findall(r"#define (MIST_\w+) (.+)", source))
        # (each texture an even grey, GRAIN or PATTERN; the mode is set before
        # the textures: the second time round the tiles are known)
        harness = """
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
typedef struct { float value; } surface_t;
typedef struct { struct { int scale_log; float repeats; } s, t; } rdpq_texparms_t;
struct level_material { int texture; };
struct { float r, a; } prim;
static struct { uint8_t mist[3]; } header = { { 204, 0, 0 } };
static struct { surface_t *sprites[3]; __typeof__(header) *header; } level;
static float tile[2], shade, fraction, out;
static int scale[2], lods, wants[8], want_antialias, debug_cull_front;
#define sprite_get_pixels(s) (*(s))
#define material_tile_shift(m) 1
#define rdpq_sync_pipe()
#define rdpq_sync_tile()
#define rdpq_mode_begin()
#define rdpq_mode_end()
#define rdpq_set_mode_standard()
#define rdpq_mode_zbuf(a, b) (wants[0] = (a), wants[1] = (b))
#define rdpq_mode_persp(a)
#define rdpq_mode_filter(a)
#define rdpq_mode_dithering(a)
#define rdpq_mode_antialias(a)
#define rdpq_mode_mipmap(a, b)
#define __rdpq_mode_change_som(mask, value) (lods = (value) != 0)
#define SOMX_NUMLODS_SHIFT 0
#define REPEAT_INFINITE 1.f
#define RGBA32(r_, g_, b_, a_) (__typeof__(prim)){ (r_) / 255.f, (a_) / 255.f }
#define rdpq_set_prim_color(c) (prim = (c))
#define rdpq_tex_multi_begin()
#define rdpq_tex_multi_end()
#define rdpq_tex_upload(n, image, parms) (tile[n] = (image)->value, scale[n] = (parms)->s.scale_log)
enum { TILE0, TILE1 };
#define T3D_FLAG_SHADED 0
#define T3D_FLAG_DEPTH 0
#define T3D_FLAG_TEXTURED 0
#define T3D_FLAG_CULL_FRONT 0
#define T3D_FLAG_CULL_BACK 0
#define t3d_state_set_drawflags(f)
/* (what the four parts of the two cycles give) */
#define PART_(a, b, c, d) (((a) - (b)) * (c) + (d))
#define PART(x) PART_ x
#define RDPQ_COMBINER2(rgb0, a0, rgb1, a1) ({ float TEX0 = tile[0], TEX1 = tile[1], SHADE = shade, LOD_FRAC = fraction, \\
	COMBINED = 0.f, COMBINED_ALPHA = 0.f, PRIM = prim.r, first, share; first = PART(rgb0); PRIM = prim.a; share = PART(a0); \\
	PRIM = prim.r; COMBINED = first; COMBINED_ALPHA = share; PART(rgb1); })
#define rdpq_mode_combiner(c) (out = (c))
""" + "".join(f"#define {n} {v}\n" for n, v in numbers.items()) + cut_from(
            source, "static void record_mist_floor(const struct level_material *material)\n{") + """
int main(int count, char **at)
{
	surface_t other = { 0.9f }, grain = { atof(at[1]) }, pattern = { atof(at[2]) };
	struct level_material floor = { 0 };

	shade = atof(at[3]), fraction = atof(at[4]);
	level.header = &header, level.sprites[0] = &grain, level.sprites[1] = &pattern, level.sprites[2] = &other;
	record_mist_floor(&floor);
	record_mist_floor(&floor);
	printf("%f %d %d %d %d %d", out, scale[0], scale[1] - scale[0], lods, wants[0], wants[1]);
}
"""
        near = float(numbers["MIST_NEAR"].rstrip("f"))
        for texel, share, light in ((0.5, 0.3, 0.8), (0.9, 0.7, 0.2), (0.1, 0.0, 1.0)):
            for fraction, mist in ((1, share), (0, near), (0.5, (share + near) / 2)):
                colour, finer, step, *rest = map(float, compiled(harness, texel, share, light, fraction).split())
                self.assertAlmostEqual(colour, texel * light * (1 - mist) + 0.8 * mist, delta=0.004)
                self.assertEqual((finer, 2 ** step, rest), (level_mist.FINER, level_mist.PATTERN_STEP, [1, 1, 1]))

    def test_the_levels_fog_is_put_back(self):
        """draw_level: each material with the blend that it needs, whatever
        comes before it; after the level the distance's again"""
        source = RENDERER.read_text(encoding="latin-1")
        body = source[source.index("static void draw_level("):]
        body = body[body.index("#if LEVEL_MISTS\n\tint misty = 0;"):]
        harness = """
#include <stdio.h>
#include <stdlib.h>
""" + flags_from(source) + """
#define LEVEL_MISTS 1
""" + "".join(re.findall(r"#define MATERIAL_MISTY.*\n", source)) + """
enum { TERRAIN_LOW = 1, TERRAIN_MEDIUM };
struct level_material { int texture, flags; };
static struct { int mist_material; struct level_material *materials; void **sprites; struct { int base, first, next; } *nearer; } level;
static int fog, material_count, tiled, debug_untextured, terrain_detail;
#define material_in_view(m) (level.materials[m].texture >= 0)
#define n64_debug_flag(name) 0
#define material_tiled(m) 0
#define draw_material_batches(m, t)
static void set_mist_fog(int misty) { fog = misty; }
static void set_material(int m) { printf("%d:%d ", level.materials[m].flags, fog); }
static void draw(void)
{
""" + body[:body.index("\n}\n") + 3] + """
int main(int count, char **at)
{
	void *sprites[1] = { &level };
	struct level_material materials[32];

	level.materials = materials, level.sprites = sprites, level.mist_material = atoi(at[1]);
	for (material_count = 0; material_count < count - 2; material_count++)
		materials[material_count].flags = abs(atoi(at[material_count + 2])), materials[material_count].texture = atoi(at[material_count + 2]) < 0 ? -1 : 0;
	draw();
	printf("%d", fog);
}
"""
        foot, floor = level.MATERIAL_FALLS, level.MATERIAL_FALLS | level.MATERIAL_SLIDE
        water = level.MATERIAL_WATER | level.MATERIAL_FALLS
        for flags in ((0, floor, foot, 0), (0, foot), (floor,), (foot, 2, water, floor), (0, -foot, 2), (0, 2)):
            misty = {f for f in flags if f in (foot, floor)}
            *drawn, last = compiled(harness, 0 if misty or -foot in flags else -1, *flags).split()
            self.assertEqual(sorted(int(d.split(":")[0]) for d in drawn), sorted(f for f in flags if f >= 0))
            for flag, fog in (d.split(":") for d in drawn):
                self.assertEqual(fog, str(int(int(flag) in misty)))
            self.assertEqual(last, "0")


@unittest.skipUnless(CC, "no C compiler")
class DriftTests(unittest.TestCase):
    """the pattern's place on the floor (n64_render.c slide_mist), the
    renderer's own lines compiled for this machine"""

    @classmethod
    def setUpClass(cls):
        source = RENDERER.read_text(encoding="latin-1")
        cls.numbers = dict(re.findall(r"#define (MIST_\w+) (.+)", source))
        harness = """
#include <stdio.h>
#include <stdlib.h>
struct level_material { short texture; };
static struct { struct { int width, height; } textures[2]; } level = { { { 64, 64 }, { 32, 64 } } };
static struct { float eye[3]; long tick; } renderer;
enum { TILE1 };
static void rdpq_set_tile_size_fx(int tile, int s, int t, int s1, int t1)
{
	printf("%d %d %d %d\\n", s, t, s1 - s, t1 - t);
}
""" + "".join(f"#define {n} {v}\n" for n, v in cls.numbers.items()) + cut_from(
            source, "static void slide_mist(const struct level_material *material)\n{") + """
int main(int count, char **at)
{
	struct level_material floor = { 0 };

	for (int i = 1; i + 3 < count; i += 4)
	{
		for (int k = 0; k < 3; k++)
			renderer.eye[k] = atof(at[i + k]);
		renderer.tick = atol(at[i + 3]);
		slide_mist(&floor);
	}
}
"""
        cls.folder = tempfile.TemporaryDirectory()
        path = Path(cls.folder.name) / "slide.c"
        path.write_text(harness)
        subprocess.run([CC, "-std=gnu11", "-w", "-o", str(path.with_suffix("")), str(path)], check=True)
        cls.program = path.with_suffix("")
        cls.texels = float(cls.numbers["MIST_TEXELS"].rstrip("f"))

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def places(self, *views):
        """the tile's origin (texels of the pattern) for (x, y, z, tick)s"""
        out = subprocess.run([self.program, *(str(v) for view in views for v in view)], check=True,
                             capture_output=True, text=True).stdout
        rows = [[int(v) for v in line.split()] for line in out.splitlines()]
        self.assertEqual({tuple(r[2:]) for r in rows}, {(128, 256)})
        for s, t, *_ in rows:
            self.assertTrue(0 <= s < 128 and 0 <= t < 256)
        return [(s / 4, t / 4) for s, t, *_ in rows]

    def moved(self, a, b):
        """from one place to the other, the short way round"""
        return tuple((q - p + side / 2) % side - side / 2 for p, q, side in zip(a, b, level_mist.PATTERN))

    def test_it_goes_by_the_games_tick_and_the_eye_alone(self):
        still, again, later = self.places((3, -4, 0.6, 900), (3, -4, 0.6, 900), (3, -4, 0.6, 930))
        self.assertEqual(still, again)
        # (0.2 units in a second, and 0.45 of it across)
        for a, c in zip(self.moved(still, later), (-0.2 * self.texels, 0.09 * self.texels)):
            self.assertAlmostEqual(a, c, delta=0.3)

    def test_the_drift_never_jumps(self):
        """a step a tick, never more than one of the tile's: over the whole
        first hours, and where the tick's bits come round"""
        for first in (0, 3600 * 30 - 500, 2 ** 31 // 12373 - 500, 2 ** 32 // 12373 - 500, 2 ** 32 // 5568 - 500,
                      50 * 3600 * 30):
            row = self.places(*((5, -7, 0.6, first + k) for k in range(1000)))
            for a, b in zip(row, row[1:]):
                self.assertLessEqual(max(map(abs, self.moved(a, b))), 0.25)
            for a, c in zip(self.moved(row[0], row[-1]), (-0.2 * 999 / 30 * self.texels, 0.09 * 999 / 30 * self.texels)):
                a -= c
                self.assertAlmostEqual(min(a % 32, -a % 32), 0, delta=0.3)

    def test_it_moves_with_the_eye_as_a_layer_over_the_floor(self):
        """by a fifth of the eye's way"""
        a, b, c = self.places((0, 0, 0.6, 0), (3, 0, 0.6, 0), (3, 4, 0.6, 0))
        self.assertAlmostEqual(self.moved(a, b)[0], -0.6 * self.texels, delta=0.3)
        self.assertAlmostEqual(self.moved(b, c)[1], 0.8 * self.texels, delta=0.3)

    def test_a_jump_or_a_ramp_does_not_make_it_rush(self):
        """at any place of a map: with the eye going up from 0.6 to 3 units over
        the floor the pattern stays where it is; and up a ramp it moves by no
        more than a quarter of the way walked"""
        for x, y in ((0, 0), (11, -7), (-10, 12), (60, -80)):
            rows = self.places(*((x, y, 0.6 + 0.02 * k, 77) for k in range(121)))
            self.assertEqual(len(set(rows)), 1)
            rows = self.places(*((x + 0.05 * k, y, 0.6 + 0.02 * k, 77) for k in range(121)))
            for a, b in zip(rows, rows[1:]):
                self.assertLessEqual(abs(self.moved(a, b)[0]), 0.05 / 4 * self.texels + 0.25)

    def test_the_renderers_numbers_are_the_converters(self):
        number = lambda name: float(self.numbers[name].strip("()").rstrip("f"))
        self.assertEqual(2 ** int(number("MIST_STEP")), level_mist.PATTERN_STEP)
        self.assertEqual(int(number("MIST_FINER")), level_mist.FINER)
        # (Halo's floor on Chill Out repeats 0.885 times in a unit)
        self.assertAlmostEqual(number("MIST_TEXELS"), 0.885 * level_mist.GRAIN / level_mist.PATTERN_STEP, 2)


if __name__ == "__main__":
    unittest.main()
