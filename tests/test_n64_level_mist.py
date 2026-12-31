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

from tools.n64 import level, level_eyes, level_light, level_mist, level_sight
from tools.n64.level import LevelBuilder, Terrain, Texture

RENDERER = Path(__file__).resolve().parents[1] / "port/n64/src/n64_render.c"
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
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
    b.mist_on_walls, b.directions = False, {}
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
        for tint, detail, doubling in (((1.0, 1.0, 1.0), 1.0, 2.0), ((1.2, 1.0, 0.7), 1.8, 2.0),
                                       ((1.2, 1.0, 0.7), 1.8, 1.8), ((1.0, 1.0, 1.0), 1.0, 1.5)):
            b = builder(tint, detail, doubling)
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
        b = builder()
        b.directions = {id(foot): (0.0, 1.0), id(near): (1.0, 0.5), id(far): (0.4, 0.2), id(side): None}
        crossings, touched = level_mist.empty(b, surfaces, -34.0)
        # (its light's direction moved with it: 26 of the 65 units up that edge)
        for (_, moved, *_), in surfaces:
            for a, c in zip(b.directions[id(moved)], (0.4, 0.8), strict=True):
                self.assertAlmostEqual(a, c)
        self.assertEqual(touched, {0, 1})
        for ((_, *corners),), kept in zip(surfaces, ((far, near), (side, far))):
            self.assertEqual(tuple(corners[1:]), kept)
            for a, c in zip(corners[0][0], (-14.0, 0.0, -34.0)):
                self.assertAlmostEqual(a, c)
        for a, c in zip(sorted(crossings[0][:2])[0], (-14.0, 0.0)):
            self.assertAlmostEqual(a, c)

    def test_the_mists_materials_are_the_levels(self):
        self.assertEqual((level_mist.MATERIAL_MIST, level_mist.MATERIAL_MISTY, level_mist.MATERIAL_SLIDE),
                         (level.MATERIAL_MIST, level.MATERIAL_FALLS, level.MATERIAL_SLIDE))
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
        # (no scenario: no permanent decals)
        b.build, b.bake_decals = build, lambda surface_info, bsp_tag: {}
        b.make_sprite = lambda png, fmt, mipmaps=False: "sprite"
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(level_mist, "grain", grain), \
                mock.patch.object(level_light, "light_walls", return_value={}), \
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
            # (its textures begin right after a header of 68 bytes, of which the
            # last three are the mist's)
            self.assertEqual([struct.unpack_from(">I", d, 20)[0] for d in (plain, data)], [68, 68])
            self.assertEqual(tuple(plain[65:68]), (0, 0, 0))
            self.assertEqual(list(self.vertices(plain)), [(0, 0)])
            self.assertEqual({c[3] for _, c, _ in self.vertices(plain)[0, 0]}, {255})
            self.assertEqual(tuple(data[65:68]), (51, 153, 255))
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

    def test_a_pits_mist_is_drawn_first_and_from_everywhere(self):
        """its material is the level's first, its clusters' and batches' boxes
        hold every eye; what is over it keeps its own"""
        surfaces, clusters = pit()
        for depth in (None, 0):
            data, stats, _ = self.write(PIT, split_depth=depth, surfaces=surfaces, clusters=list(clusters))
            materials, cluster_count, batches = struct.unpack_from(">3H", data, 14)
            _, material_at, cluster_at, batch_at = struct.unpack_from(">4I", data, 20)
            self.assertEqual([struct.unpack_from(">hH", data, material_at + 4 * i) for i in range(materials)],
                             [(-1, level.MATERIAL_MIST), (0, 0), (0, level.MATERIAL_COARSE_UV)])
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
            # (without depth: it hides nothing behind it, and is no ground)
            seen_through = [bool(flags & level.MATERIAL_TRANSPARENT)
                            for flags, _, _ in level_sight.Level(data).triangles()]
            self.assertEqual(seen_through, [material == 0 for material in order])

    def test_a_custom_edition_map_of_the_same_name_has_none(self):
        data, _, reads = self.write(MIST, custom=True)
        self.assertEqual((data, reads), (self.write(None, custom=True)[0], 0))

    def test_a_pits_mist_hides_no_panel(self):
        """a panel on a wall, its lower half under a floor: a floor of stone
        would show it through itself if it were drawn nearer, so it is not; a
        pit's mist, drawn first and without depth, keeps nothing back"""
        def square(material, corners, normal):
            a, b, c, d = [((float(x), float(y), float(z)), normal, (0.0, 0.0), (0.5,) * 3, None) for x, y, z in corners]
            return [(material, a, b, c), (material, a, c, d)]

        out, up = (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)
        for flags, nearer in ((0, 0), (level.MATERIAL_MIST, 2), (level.MATERIAL_UNTEXTURED, 0)):
            b = builder()
            b.defs, b.custom, b.overlay_of = None, False, {}
            b.material_shade, b.material_uv_scale = [1.0], [(1.0, 1.0)]
            panel, floor = b.add_material(0, 0), b.add_material(-1, flags)
            surfaces = [square(0, ((0, -2, -2), (0, 2, -2), (0, 2, 2), (0, -2, 2)), out),
                        square(panel, ((0.05, -1, -1), (0.05, 1, -1), (0.05, 1, 1), (0.05, -1, 1)), out),
                        square(floor, ((0.05, -2, 0), (4, -2, 0), (4, 2, 0), (0.05, 2, 0)), up)]
            eyes = mock.Mock(return_value=True, stats={})
            with mock.patch.object(level_eyes, "PossibleEyes", return_value=eyes), self.subTest(flags=flags):
                stats = b.fix_panels(surfaces, None, [([0, 1, 2], [0])])
                self.assertEqual((stats["panel triangles"], stats["nearer"]), (2, nearer))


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


def macros_from(source):
    """what the renderer asks of a material's flags: the mist's, the nearer
    layers and the permanent decals"""
    return "".join(re.findall(r"#define (?:MATERIAL_MISTY|MATERIAL_NEARER_LAYERS|NEARER_LAYER|MATERIAL_DECAL_\w+|LEVEL_DECAL\w*)\b.*\n", source))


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

    # what record_material says to the RDP and to tiny3d, in the PC Expansion
    # program: depth compared, depth written, fog, anti-aliasing, the light
    # alone; tiny3d's depth and texture
    PIT_MODE = """
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#define HALO_N64_PC_EXPANSION
#define LEVEL_MISTS 1
typedef struct { void *buffer; } surface_t;
struct level_material { int texture, flags; };
static struct { struct level_material *materials; void **sprites; } level;
static struct { struct { int detail_level; } *header; } tiles;
static struct { int fog; } renderer = { 1 };
static int compare, update, fogged, smooth, combiner, drawn, want_antialias = 1;
static int debug_untextured, debug_fog_test, debug_cull_front, terrain_detail;
enum { TERRAIN_FULL, TERRAIN_HIGH, TERRAIN_MEDIUM, TERRAIN_LOW };
#define MIST_FLOOR(m) 0
#define material_tiled(m) 0
#define material_tile_shift(m) 1
#define record_mist_floor(m)
#define record_overlay(m)
#define material_offset(m) 0
#define rdpq_sync_pipe()
#define rdpq_sync_tile()
#define rdpq_mode_begin()
#define rdpq_mode_end()
#define rdpq_set_mode_standard()
#define rdpq_mode_zbuf(a, b) (compare = (a), update = (b))
#define rdpq_mode_persp(a)
#define rdpq_mode_filter(a)
#define rdpq_mode_dithering(a)
#define rdpq_mode_fog(a) (fogged = (a))
#define rdpq_mode_combiner(a) (combiner = (a))
#define rdpq_mode_mipmap(...)
#define __rdpq_mode_change_som(...)
#define rdpq_mode_blender(a)
#define rdpq_mode_alphacompare(a)
#define rdpq_mode_antialias(a) (smooth = 1)
#define rdpq_set_env_color(...)
#define rdpq_set_prim_color(...)
#define rdpq_tex_upload(...)
#define upload_sprite(...)
#define detail_mipmap(...)
#define sprite_get_pixels(s) (surface_t){ 0 }
#define sprite_get_lod_pixels(s, n) (surface_t){ 0 }
#define RDPQ_FOG_STANDARD 1
#define RDPQ_COMBINER1(...) 2
#define RDPQ_COMBINER2(...) 2
#define RDPQ_COMBINER_TEX_SHADE 2
#define RDPQ_COMBINER_SHADE 1
#define T3D_FLAG_SHADED 0
#define T3D_FLAG_CULL_FRONT 0
#define T3D_FLAG_CULL_BACK 0
#define T3D_FLAG_DEPTH 1
#define T3D_FLAG_TEXTURED 2
#define t3d_state_set_drawflags(f) (drawn = (f))
"""

    def mode(self, code, *material):
        """(texture, flags) recorded by code"""
        source = RENDERER.read_text(encoding="latin-1")
        return compiled(self.PIT_MODE + flags_from(source) + macros_from(source) +
                        code + """
int main(int count, char **at)
{
	struct level_material material = { atoi(at[1]), atoi(at[2]) };
	void *sprites[1] = { &level };

	level.materials = &material, level.sprites = sprites;
	record_material(0);
	printf("%d %d %d %d %d %d %d", compare, update, fogged, smooth, combiner == 1, drawn & 1, drawn >> 1);
}
""", *material)

    def test_a_pits_mist_is_drawn_without_depth_and_fog(self):
        """one light colour that everything else covers, the distance's fog
        never on it; an ordinary material, and each of its two flags alone,
        with both. Faults put into the code on purpose are found"""
        code = cut_from(RENDERER.read_text(encoding="latin-1"), "static void record_material(int index)\n{")
        pit = -1, level.MATERIAL_MIST
        self.assertEqual(self.mode(code, *pit), "0 0 0 0 1 0 0")
        for material, mode in (((0, 0), "1 1 1 1 0 1 1"), ((-1, level.MATERIAL_UNTEXTURED), "1 1 1 1 1 1 0"),
                               ((0, level.MATERIAL_DETAIL), "1 1 1 1 0 1 1")):
            self.assertEqual(self.mode(code, *material), mode, material)
        for right, wrong in (("!(~material->flags & (MATERIAL_UNTEXTURED | MATERIAL_DETAIL))", "0"),
                             ("debug_fog_test != 4 && !mist", "debug_fog_test != 4"), ("&& !mist, !mist)", "&& !mist, true)"),
                             ("MATERIAL_MISTY(material->flags)) && !mist;", "MATERIAL_MISTY(material->flags));"),
                             ("want_antialias && !mist", "want_antialias"), ("(mist ? 0 : T3D_FLAG_DEPTH)", "T3D_FLAG_DEPTH")):
            self.assertEqual(code.count(right), 1, right)
            self.assertNotEqual(self.mode(code.replace(right, wrong), *pit), "0 0 0 0 1 0 0", right)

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
""" + macros_from(source) + """
#include <stdint.h>
enum { TERRAIN_LOW = 1, TERRAIN_MEDIUM };
struct level_material { int texture, flags; };
static struct { int mist_material, horizon, decals_baked, order_count, order_opaque; uint16_t *material_starts, *material_order;
	struct { int material_count; } *header; struct level_material *materials; void **sprites; struct { int base, first, next; } *nearer; } level;
static struct { int horizon; } renderer;
static int fog, material_count, tiled, debug_untextured, terrain_detail;
#define draw_horizon(horizon, viewport, sight)
#define draw_far_decals()
#define material_in_view(m) (level.materials[m].texture >= 0)
#define n64_debug_flag(name) 0
#define material_tiled(m) 0
#define draw_material_batches(m, t, after)
static void set_mist_fog(int misty) { fog = misty; }
#define ENERGY_FIELD(flags) 0
#define material_before_fog(m) 0
#define rdpq_mode_fog(mode)
static void set_material(int m) { printf("%d:%d ", level.materials[m].flags, fog); }
""" + cut_from(source, "static __attribute__((cold, noinline)) void order_level_materials(void)\n{") + """
static void draw(void)
{
""" + body[:body.index("\n}\n") + 3] + """
int main(int count, char **at)
{
	void *sprites[1] = { &level };
	struct level_material materials[32];
	uint16_t starts[65];
	__typeof__(*level.header) header;

	level.materials = materials, level.sprites = sprites, level.mist_material = atoi(at[1]);
	level.material_starts = starts, level.header = &header;
	for (material_count = 0; material_count < count - 2; material_count++)
		materials[material_count].flags = abs(atoi(at[material_count + 2])), materials[material_count].texture = atoi(at[material_count + 2]) < 0 ? -1 : 0;
	header.material_count = material_count;
	order_level_materials();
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
        # (with permanent decals: a pit's mist, which has no depth, before all;
        # what decals lie on; the decals; the rest; what is see-through)
        ordered = level.MATERIAL_MIST, level.MATERIAL_DECAL_HOST, level.MATERIAL_TRANSPARENT | 16, 0, 1, level.MATERIAL_TRANSPARENT
        *drawn, last = compiled(harness, -1, *(ordered[i] for i in (0, 3, 5, 4, 2, 1))).split()
        self.assertEqual([int(d.split(":")[0]) for d in drawn], list(ordered))


@unittest.skipUnless(CC, "no C compiler")
class FeetTests(unittest.TestCase):
    """the mist on a body's feet: which triangles of its model are drawn
    again, with how much of the mist at which height, and in which pose"""
    # (a model of four nodes: a thigh, a shin that hangs from it, a foot, and
    # the other leg's shin; a place in a node is x down the leg, y ahead; the
    # shin's node is 0.24 over the sole, the foot's 0.07)
    THIGH, SHIN, FOOT, OTHER = range(4)
    CORNERS = [(SHIN, (0, 40, 0)), (SHIN, (0, -40, 0)), (SHIN, (160, 20, 0)), (SHIN, (160, -20, 0)),
               (FOOT, (0, 20, 5)), (FOOT, (72, 110, 0)), (FOOT, (72, -30, 0)), (FOOT, (72, -30, 0)), (THIGH, (100, 0, 0)), (OTHER, (0, 40, 0))]
    TRIANGLES = [(0, 1, 2), (1, 3, 2), (2, 3, 4), (4, 5, 6), (4, 5, 7), (8, 0, 1), (9, 0, 2), (6, 5, 4)]

    def run_c(self, main, fault=("", "")):
        source = RENDERER.read_text(encoding="utf-8")
        start = source.index("static __attribute__((noinline, cold)) void mist_feet_record(")
        numbers = "".join(f"#define {n} {v}\n" for n, v in re.findall(r"#define (FOOT_\w+|LEG_CORNERS|LEG_TRIANGLES|MODEL_SCALE|WORLD_SCALE|NEARER_STEPS) (.+)", source))
        code = (cut_from(source, "static inline int matrices_moved(") + cut_from(source, "static inline T3DMat4FP *matrices_at(") +
                source[start:source.index("\n}\n", start) + 3] + cut_from(source, "static inline float matrix_height(") +
                cut_from(source, "static __attribute__((noinline, cold)) void draw_mist_feet("))
        self.assertIn(fault[0], code)
        corners = ", ".join(f"{{{node}, {{{x}, {y}, {z}}}}}" for node, (x, y, z) in self.CORNERS)
        triangles = ", ".join(str(c) for t in self.TRIANGLES for c in t)
        return compiled(r"""
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef struct { int16_t posA[3]; uint16_t normA; int16_t posB[3]; uint16_t normB; uint32_t rgbaA, rgbaB; int16_t stA[2], stB[2]; } T3DVertPacked;
typedef struct { struct { int16_t i[4]; uint16_t f[4]; } m[4]; } T3DMat4FP;
typedef int rspq_block_t;
struct n64_object { int model_tag_index; unsigned long key; };
struct n64_foot_node { short node; float up[4]; };
struct model_batch { uint8_t segment_count, triangle_count; uint16_t first_segment; uint32_t index_offset; };
struct model_segment { uint8_t node, slot, count, pad; uint32_t vertex_pair_offset; };
struct model_record { uint16_t first_batch, far_first; uint32_t vertex_bytes; };
struct loaded_model { uint8_t *data; };
static struct { struct model_record *models; struct loaded_model *loaded; struct model_batch *batches; struct model_segment *segments; } models;
static struct { short count, room; int model; short nodes[2]; float rest[2]; rspq_block_t *mode, *legs[2]; T3DVertPacked *corners;
	struct mist_body { T3DMat4FP *matrices; float distance_squared; int layer; } at[24]; } feet;
static struct { uint8_t mist[3]; } header = { { 120, 172, 235 } };
static struct { float mist_floor; __typeof__(header) *header; } level = { 1.5f, &header };
static struct { int fog; float z_near; } renderer = { 1, 0.0625f };
#define MATRICES_MOVED 1u
#define SEGMENT_NODE_MATRICES 1
static float n64_min_f(float a, float b) { return a < b ? a : b; }
static float n64_max_f(float a, float b) { return a > b ? a : b; }
#define NOTHING(...) ((void)0)
#define rdpq_mode_begin NOTHING
#define rdpq_set_mode_standard NOTHING
#define rdpq_mode_zbuf NOTHING
#define rdpq_mode_zmode NOTHING
#define rdpq_mode_dithering NOTHING
#define rdpq_mode_combiner(...) ((void)0)
#define rdpq_mode_blender NOTHING
#define rdpq_mode_end NOTHING
#define t3d_state_set_drawflags NOTHING
#define t3d_tri_sync NOTHING
static void *malloc_uncached(size_t size) { return memset(malloc(size), 0xA5, size); }
#define rspq_block_begin NOTHING
static int block;
#define rspq_block_end() (&block)
#define color_from_packed32(c) (uint32_t)(c)
#define t3d_segment_address(segment, node) (int)((uintptr_t)(node) / sizeof(T3DMat4FP))
static int pushed, node, vertices[70][4], alphas[70];
static T3DMat4FP *segment;
#define t3d_fog_set_enabled(on) printf("fog %d\n", on)
#define t3d_matrix_push_pos(count) (pushed += (count))
#define t3d_matrix_pop(count) (pushed -= (count))
#define t3d_segment_set(number, matrices) (segment = (matrices))
#define t3d_state_set_depth_offset(steps) printf("offset %d\n", steps)
#define t3d_matrix_set(matrix, multiplied) (node = (int)(uintptr_t)(matrix))
static void t3d_vert_load(const T3DVertPacked *pairs, int slot, int count)
{
	for (size_t k = 0; k < count / 2 * sizeof(*pairs) / 4; k++)
		if (((const uint32_t *)pairs)[k] == 0xA5A5A5A5)
			printf("unwritten\n");
	for (int k = 0; k < count; k++)
	{
		const T3DVertPacked *pair = pairs + k / 2;

		vertices[slot + k][0] = node;
		for (int c = 0; c < 3; c++)
			vertices[slot + k][1 + c] = k & 1 ? pair->posB[c] : pair->posA[c];
		alphas[slot + k] = (k & 1 ? pair->rgbaB : pair->rgbaA) & 255;
	}
}
static void t3d_tri_draw(int a, int b, int c)
{
	int at[3] = { a, b, c };

	printf("triangle");
	for (int k = 0; k < 3; k++)
		printf(" %d %d %d %d %d", vertices[at[k]][0], vertices[at[k]][1], vertices[at[k]][2], vertices[at[k]][3], alphas[at[k]]);
	printf("\n");
}
static void rdpq_set_prim_color(uint32_t color) { printf("colour %x %d %d\n", color >> 8, color & 255, pushed); }
static void rspq_block_run(rspq_block_t *b) { }
/* the shin of the left leg is node 1, its foot 2; no right leg */
static void n64_render_body_feet(unsigned long key, struct n64_foot_node nodes[2][2])
{
	nodes[0][0] = (struct n64_foot_node){ 1, { -1.f, 0.f, 0.f, 5.24f } };
	nodes[0][1] = (struct n64_foot_node){ 2, { -1.f, 0.f, 0.f, 5.0703125f } };
	nodes[1][0].node = nodes[1][1].node = -1;
}
static const struct { uint8_t node; int16_t at[3]; } corners[] = { """ + corners + r""" };
static const uint8_t triangles[] = { """ + triangles + r""" };
""" + numbers + code.replace(*fault) + r"""
int main(int count, char **values)
{
	/* (each corner a segment of its own: slot 2 k, one of a pair) */
	enum { COUNT = sizeof(corners) / sizeof(corners[0]), INDICES = sizeof(triangles) };
	static struct { T3DVertPacked pairs[COUNT]; uint8_t indices[INDICES]; } data;
	struct model_segment segments[COUNT];
	struct model_batch batch = { COUNT, INDICES / 3, 0, 0 };
	struct model_record record = { 0, 1, sizeof(data.pairs) };
	struct loaded_model loaded = { (uint8_t *)&data };
	struct n64_object object = { 7, 1 };

	for (int k = 0; k < COUNT; k++)
	{
		segments[k] = (struct model_segment){ corners[k].node, k * 2, 2, 0, k };
		memcpy(data.pairs[k].posB, corners[k].at, 6);
		memset(data.pairs[k].posA, 1, 6);
	}
	for (int k = 0; k < INDICES; k++)
		data.indices[k] = triangles[k] * 2 + 1;
	models = (__typeof__(models)){ &record, &loaded, &batch, segments };
	mist_feet_record(&object, &record);
""" + main + "\n	return 0;\n}\n").splitlines()

    def legs(self, fault=("", "")):
        """the triangles drawn: each corner (node, place, alpha)"""
        out = []
        for line in self.run_c("", fault):
            if line.startswith("triangle"):
                w = [int(x) for x in line.split()[1:]]
                out.append([(w[k], tuple(w[k + 1:k + 4]), w[k + 4]) for k in (0, 5, 10)])
        return out

    def test_the_feets_own_triangles_and_no_others(self):
        wanted = [[self.CORNERS[c] for c in t] for t in self.TRIANGLES if all(self.CORNERS[c][0] in (self.SHIN, self.FOOT) for c in t)]
        self.assertEqual(len(wanted), 6)
        self.assertEqual([[(node, at) for node, at, _ in t] for t in self.legs()], wanted)
        # (the check sees a triangle of another part)
        drawn = self.legs(("segment->node != nodes[k][1].node", "segment->node == 9"))
        self.assertNotEqual([[(node, at) for node, at, _ in t] for t in drawn], wanted)

    def test_every_corner_that_is_loaded_is_written(self):
        # (the last pair of an odd number of corners too)
        self.assertNotIn("unwritten", self.run_c(""))
        self.assertIn("unwritten", self.run_c("", ("memset(feet.corners, 0,", "memset(feet.corners, 0, 0 *")))

    def test_less_mist_with_the_height_at_rest(self):
        for triangle in self.legs():
            for node, at, alpha in triangle:
                height = (0.24 if node == self.SHIN else 0.0703125) - at[0] / 1024
                self.assertAlmostEqual(alpha / 255, min(max(1 - height / 0.225, 0), 1), delta=0.006)

    def colours(self, bodies, fault=("", ""), what="colour"):
        """what is drawn for bodies (or their depth offsets): (the foot's height over the floor, the
        matrix under it raises it by or None, distance, layer)"""
        main = "	static T3DMat4FP m[%d][5];\n" % len(bodies)
        for k, (up, moved, distance, layer) in enumerate(bodies):
            fixed = lambda z: int(round(z * 64 * 65536))
            foot, move = fixed(1.5 + up - (moved or 0)), fixed(moved or 0)
            main += f"""	m[{k}][3].m[3].i[2] = {foot} >> 16, m[{k}][3].m[3].f[2] = {foot} & 65535;
	m[{k}][0].m[3].i[2] = {move} >> 16, m[{k}][0].m[3].f[2] = {move} & 65535;
	feet.at[{k}] = (struct mist_body){{ (T3DMat4FP *)((uintptr_t)(m[{k}] + 1) | {int(moved is not None)}), {distance ** 2}f, {layer} }};
"""
        out = self.run_c(main + f"	feet.count = {len(bodies)};\n	printf(\"drawn\\n\");\n	draw_mist_feet();\n	printf(\"stack %d\\n\", pushed);\n", fault)
        out = out[out.index("drawn") + 1:]
        self.assertEqual(out[-2:], ["fog 1", "stack 0"])
        return [x.split() for x in out[:-2] if x.startswith(what)]

    def test_a_foot_that_stands_and_one_in_a_step(self):
        rest = 0.0703125
        colours = [int(c[2]) for c in self.colours([(up, None, 3.0, 0) for up in (rest, 0.05, 0.1, 0.15)])]
        self.assertEqual(colours[0], int(0.5 * 255))
        self.assertEqual(colours[1], colours[0])
        self.assertAlmostEqual(colours[2], 0.5 * 255 * (1 - (0.1 - rest) / 0.225), delta=1.1)
        self.assertAlmostEqual(colours[3], 0.5 * 255 * (1 - (0.15 - rest) / 0.225) * 0.5, delta=1.1)
        # (0.2 over the floor and more: none)
        self.assertEqual(self.colours([(0.2, None, 3.0, 0), (1.0, None, 3.0, 0)]), [])

    def test_a_body_between_its_poses_and_less_near_the_eye(self):
        still, moved, near, nearest = self.colours([(0.08, None, 3.0, 0), (0.08, 0.3, 3.0, 0), (0.08, None, 1.0, 0), (0.08, None, 0.2, 0)])
        self.assertEqual((still[1], still[2], still[3]), ("78aceb", moved[2], "1"))
        self.assertEqual(moved[3], "2")
        self.assertAlmostEqual(int(near[2]) / int(still[2]), 0.5, delta=0.02)
        self.assertAlmostEqual(int(nearest[2]) / int(still[2]), 0.4, delta=0.02)
        # (the check sees the motion left out)
        self.assertEqual(len(self.colours([(0.08, 0.3, 3.0, 0)], ("if (moved)\n				up +=", "if (0)\n				up +="))), 1)
        self.assertNotEqual(self.colours([(0.12, 0.05, 3.0, 0)]), self.colours([(0.12, 0.05, 3.0, 0)], ("if (moved)\n				up +=", "if (0)\n				up +=")))

    def noted(self, *bodies):
        """render_object: by body (a biped, the views of the frame, opacity, its
        flare alone, its far version, the height of its middle, distance): 1
        where it is noted for the mist"""
        source = RENDERER.read_text(encoding="utf-8")
        view = cut_from(source, "\tfeet.count = 0;\n\tfeet.room = ", "MAXIMUM_FEET : 0;\n")
        numbers = "".join(f"#define {n} {v}\n" for n, v in re.findall(r"#define (FOOT_\w+|MAXIMUM_FEET) (.+)", source))
        return [int(x) for x in compiled(r"""
#include <stdio.h>
#include <stdlib.h>
struct n64_object { int biped, model_tag_index; float center[3], radius; unsigned char tint[4]; };
typedef int T3DMat4FP;
static struct { short count, room; int model; struct mist_body { T3DMat4FP *matrices; float distance_squared; int layer; } at[24]; } feet;
static struct { void *data; int mist_material; float mist_floor; } level;
static struct { int first_person, view_total; float pixels_per_unit; } renderer = { 0, 1, 170.f };
static int flare_only, queued_layer;
static void *model;
#define mist_feet_record(object, model) (feet.model = (object)->model_tag_index)
""" + numbers + r"""
int main(int count, char **at)
{
	level.data = &level, level.mist_material = 4, level.mist_floor = 1.f;
	for (int i = 1; i + 6 < count; i += 7)
	{
		struct n64_object body = { atoi(at[i]), 7, { 0, 0, atof(at[i + 5]) }, 0.5f, { 1, 2, 3, atoi(at[i + 2]) } }, *object = &body;
		float flare_distance_squared = atof(at[i + 6]) * atof(at[i + 6]);
		int far = atoi(at[i + 4]);
		T3DMat4FP *matrices = 0;

		renderer.view_total = atoi(at[i + 1]), flare_only = atoi(at[i + 3]), feet.model = -1;
""" + view + cut_from(source, "\tif (object->biped && feet.room", "\t\t}\n\t}\n") + r"""
		printf("%d ", feet.count);
	}
	return 0;
}
""", *(v for body in bodies for v in body)).split()]

    def test_which_bodies_take_it(self):
        """in games of one and two players, on the floor in the mist; not one in
        camouflage or coming out of it, nor one of which only the shield's
        flare is drawn (SCREEN CHEAT), nor one far away"""
        body = (1, 1, 255, 0, 0, 1.35, 3)
        changed = lambda **at: tuple(at.get(f"at{k}", v) for k, v in enumerate(body))
        self.assertEqual(self.noted(body, changed(at1=2), changed(at1=3), changed(at1=4)), [1, 1, 0, 0])
        self.assertEqual(self.noted(changed(at0=0), changed(at2=20), changed(at2=254), changed(at3=1), changed(at4=1)), [0] * 5)
        self.assertEqual(self.noted(changed(at5=1.9), changed(at5=-1), changed(at6=40)), [0] * 3)

    def test_the_depth_steps(self):
        """a step nearer than what the body has drawn: over itself, not over a
        floor before it; near the eye, where the z-buffer is coarser, more;
        for a body near a panel, on top of the panel's own"""
        def offsets(places, fault=("", "")):
            return [int(x[1]) for x in self.colours(places, fault, "offset")]
        far = [(0.05, None, d, 0) for d in (9.0, 3.0, 1.5, 0.7, 0.3, 0.1)]
        self.assertEqual(offsets(far), [-1, -2, -4, -8, 0])
        near = offsets([(0.05, None, 3.0, 2), (0.05, None, 3.0, 0)])
        self.assertEqual(near, [-1 - 2 * 2, -1, 0])
        self.assertNotEqual(offsets(far, ("offset < 8", "offset < 2")), [-1, -2, -4, -8, 0])
        # the stored depth is never more than the offset under the true one
        for at in (9.0, 3.0, 1.5, 0.7, 0.3):
            z = 1 - 0.0625 / (at / 2)      # (a foot, at half its body's distance)
            shift = next((k for k, end in ((6, 0.5), (5, 0.75), (4, 0.875), (3, 0.9375), (2, 0.96875), (1, 0.984375)) if z < end), 0)
            steps = -offsets([(0.05, None, at, 0)])[0]
            self.assertGreaterEqual(steps * 8, 2 ** shift, at)


@unittest.skipUnless(CC, "no C compiler")
class DriftTests(unittest.TestCase):
    """the pattern's place on the floor (n64_render.c slide_mist), the
    renderer's own lines compiled for this machine"""

    @classmethod
    def setUpClass(cls):
        source = RENDERER.read_text(encoding="latin-1")
        cls.numbers = dict(re.findall(r"#define (MIST_\w+) (.+)", source))
        harness = """
#include <stdint.h>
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
