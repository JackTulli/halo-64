"""A level's horizon (level_horizon.py, level_horizon/horizon.c) on a made-up
level: a valley of ground with a hut and a cliff in it."""
import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from . import level_horizon
from .level import (MATERIAL_COARSE_UV, MATERIAL_DOUBLE, MATERIAL_OVERLAY, MATERIAL_TILED, MAXIMUM_BATCH_VERTICES,
                    strip_chunks)
from .level_horizon import (GROUND, HEADER_SIZE, MESH, PLAIN, SKY_SECTORS, TOOL, VERTEX_LIGHT, Mesh, NoHorizon, Surfaces,
                            batches, c_compiler, can_dim, cell_words, corner_tones, joined_corners, mesh_program,
                            read_skyline, steep_textures, strip_triangles, texture_lights, texture_tints, texture_tops, write_input)
from .toolpaths import tool

SIDE, STEP = 40, 3.0
BLOCK = 8
# places to start at, all on one side of the walls
WEST = ((20.0, 20.0, 0.0), (20.0, 90.0, 0.0))
LOW_SKY = [((-200.0, -200.0, 10.0), (500.0, -200.0, 10.0), (-200.0, 500.0, 10.0))]


def height(x, y):
    return 6 * math.sin(x / 19) * math.cos(y / 23)


def valley():
    """(triangles, the kind and the batch of each): the ground in blocks of
    BLOCK x BLOCK squares, a batch each; a hut of 6 x 6 x 4, a batch; a cliff
    of a texture, the last"""
    triangles, kinds, owners = [], [], []
    blocks = SIDE // BLOCK
    for i in range(SIDE):
        for j in range(SIDE):
            a, b, c, d = [(x * STEP, y * STEP, height(x * STEP, y * STEP))
                          for x, y in ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1))]
            triangles += [(a, b, c), (a, c, d)]
            owners += [i // BLOCK * blocks + j // BLOCK] * 2
    kinds += [GROUND] * len(triangles)
    x, y = 60.0, 60.0
    low, high = height(x, y) - 1, height(x, y) + 4
    corners = [(x + u, y + v) for u, v in ((0, 0), (6, 0), (6, 6), (0, 6))]
    for k in range(4):
        (ax, ay), (bx, by) = corners[k], corners[(k + 1) % 4]
        triangles += [((ax, ay, low), (bx, by, low), (bx, by, high)), ((ax, ay, low), (bx, by, high), (ax, ay, high))]
    roof = [(cx, cy, high) for cx, cy in corners]
    triangles += [(roof[0], roof[1], roof[2]), (roof[0], roof[2], roof[3])]
    kinds += [PLAIN] * 10
    owners += [blocks * blocks] * 10
    for i in range(20):
        for j in range(8):
            a, b, c, d = [(30 + u * STEP, 90 + math.sin(u / 3), v * STEP - 6)
                          for u, v in ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1))]
            triangles += [(a, b, c), (a, c, d)]
            kinds += [0] * 2
            owners += [blocks * blocks + 1] * 2
    return triangles, kinds, owners


def light(point):
    """the light at a place: it changes slowly"""
    return 0.5 + 0.4 * math.sin(point[0] / 9) * math.cos(point[2] / 9)


def corner_of(triangle, point):
    """texture coordinates and light: the cliff's texture has a seam"""
    seam = 0.3 if sum(p[0] for p in triangle) / 3 > 60 else 0.0
    return (point[0] / 8 + seam, point[2] / 8) + (light(point),) * 3


def tone(point):
    """what that light looks like: its bright half is clipped"""
    return min(0.6, light(point) * 0.8)


def pack(triangles, kinds, owners, starts=((20.0, 20.0, height(20, 20)), (90.0, 90.0, height(90, 90))), skies=()):
    """horizon.c's input"""
    count = len(triangles)
    out = struct.pack("<4s4i7d", b"HZN2", count, max(owners) + 1, len(starts), len(skies), *MESH)
    out += struct.pack(f"<{count * 9}d", *(v for t in triangles for p in t for v in p))
    out += struct.pack(f"<{count * 15}d", *(v for t in triangles for p in t for v in corner_of(t, p)))
    out += struct.pack(f"<{count * 9}d", *(tone(p) for t in triangles for p in t for _ in range(3)))
    out += struct.pack(f"<{count}i", *kinds) + struct.pack(f"<{count}i", *(int(k == PLAIN) for k in kinds))
    return out + struct.pack(f"<{count}i", *owners) + struct.pack(f"<{len(starts) * 3}f", *(v for s in starts for v in s)) + \
        struct.pack(f"<{len(skies) * 9}d", *(v for t in skies for p in t for v in p))


def walls(*places):
    """(triangles, kinds, batches): a flat ground and walls across it, each of
    a texture of its own: (x, its top, whether it looks to a lesser x)"""
    triangles, kinds, owners = [], [], []

    def quads(corners, kind, owner):
        for a, b, c, d in corners:
            triangles.extend([(a, b, c), (a, c, d)])
            kinds.extend([kind] * 2)
            owners.extend([owner] * 2)

    steps = [i * STEP for i in range(SIDE)]
    quads([((x, y, 0.0), (x + STEP, y, 0.0), (x + STEP, y + STEP, 0.0), (x, y + STEP, 0.0)) for x in steps for y in steps],
          GROUND, 0)
    for kind, (x, top, lesser) in enumerate(places):
        wall = [((x, y, 0.0), (x, y + STEP, 0.0), (x, y + STEP, top), (x, y, top)) for y in steps]
        quads([corners[::-1] for corners in wall] if lesser else wall, kind, kind + 1)
    return triangles, kinds, owners


def above(faces, x, y):
    """the heights of a mesh over a place"""
    found = []
    for a, b, c in faces:
        area = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
        if abs(area) < 1e-9:
            continue
        u = ((x - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (y - a[1])) / area
        v = ((b[0] - a[0]) * (y - a[1]) - (x - a[0]) * (b[1] - a[1])) / area
        if min(u, v, 1 - u - v) >= -1e-6:
            found.append(a[2] + u * (b[2] - a[2]) + v * (c[2] - a[2]))
    return found


class Painted:
    """a level of one texture (0) of a colour, a batch lit by a light"""

    def __init__(self, colour, light):
        self.colour = colour
        self.records = [(0, 0, [((0, 0, 0), light, (0, 0))] * 3, [(0, 1, 2)])]
        self.batch_count = 1
        self.offsets = {}

    def mean(self, texture):
        return self.colour


class ColourTests(unittest.TestCase):
    def test_kept_texture_keeps_its_colour(self):
        """its levels are grey, so its colour lies on the corners: the light of
        all the channels together is the texture's own mean"""
        level = Painted([0.4, 0.3, 0.2], [0.5, 0.5, 0.5])
        tint = texture_tints(level, [0])[0]
        self.assertAlmostEqual(sum(tint), 3)
        self.assertAlmostEqual(tint[0] / tint[2], 2)
        self.assertEqual(texture_tints(Painted([0.0] * 3, [1.0] * 3), [0])[0], [1.0] * 3)

    def test_no_corner_clips(self):
        """the most lit corner with its colour stays within white"""
        level = Painted([0.8, 0.5, 0.2], [1.0, 0.9, 0.9])
        tints = texture_tints(level, [0])
        top = texture_tops(level, [0], tints, [1.0])[0]
        self.assertLessEqual(max(c * k * top for c, k in zip([1.0, 0.9, 0.9], tints[0])), 1 + 1e-9)

    def test_looks_like_its_level(self):
        """the level clips its light, then draws its overlay, or the overlay
        first: on both its mesh comes to the same mean, and is near it texel by
        texel"""
        for light, dims in (0.4, True), (0.9, False):
            level = Painted([0.8] * 3, [light] * 3)
            level.records = [(0, MATERIAL_DOUBLE) + level.records[0][2:], (1, MATERIAL_OVERLAY) + level.records[0][2:]]
            level.records[0][2][:] = [((x, y, 0), [light] * 3, (0, 0)) for x, y in ((0, 0), (64, 0), (0, 64))]
            level.batch_count = 2
            level.mean = lambda texture: [0.7 if texture else 2 / 3] * 3
            level.greys = lambda texture: [(0.4, 1), (0.8, 2)]
            self.assertEqual(can_dim(level, 0), dims)
            lights = texture_lights(level, [0], [0.7, 1.0])
            corner, off = corner_tones(level, 0, lights, [0.7, 1.0])[0][0], 0
            for grey, texels in level.greys(0):
                lit = light * grey * 2
                seen = min(1, lit * 0.7) if dims else 0.7 * min(1, lit)
                drawn = corner * min(1, grey * 2 / lights[0][0])
                self.assertAlmostEqual(drawn, seen, delta=0.02)
                off += texels * (drawn - seen)
            self.assertAlmostEqual(off, 0)

    def test_a_stretched_grey_within_a_cycle(self):
        """a grey stretched from its darkest texel (level.py stretch_greys)
        times the overlay's mean, texel and offset together: past 1.5 the
        N64's number would wrap round, so such a batch keeps its overlay"""
        for offset, dim, dims in (0.5, 0.9, True), (0.9, 0.7, True), (0.9, 0.8, False), (0.0, 1.0, True):
            level = Painted([0.8] * 3, [0.4] * 3)
            level.records = [(0, MATERIAL_DOUBLE) + level.records[0][2:], (1, MATERIAL_OVERLAY) + level.records[0][2:]]
            level.batch_count, level.offsets = 2, {0: offset}
            level.mean, level.greys = lambda texture: [dim] * 3, lambda texture: [(0.4, 1), (0.8, 2)]
            self.assertEqual(can_dim(level, 0), dims, (offset, dim))


class WallTests(unittest.TestCase):
    def test_a_wall_of_tiles_keeps_its_own_light(self):
        """a cliff has the ground's tiles, but the picture from above shows
        what lies over it: the wall takes its own light, a slope the picture"""
        def batch(texture, light, *places):
            corners = [([64 * c for c in place], [light] * 3, (0, 0)) for place in places]
            return texture, MATERIAL_TILED, corners, [(0, 1, 2)]
        snow = batch(0, 0.9, (0, 0, 10), (10, 0, 10), (0, 10, 10))
        bank = batch(0, 0.9, (10, 0, 10), (10, 1, 9), (10, 0, 9))
        cliff = batch(1, 0.04, (0, 0, 10), (10, 0, 10), (0, 1, -90))
        level = SimpleNamespace(records=[snow, bank, cliff], batch_count=3, walls=steep_textures([snow, bank, cliff]),
                                mean=lambda texture: [0.3] * 3)
        self.assertEqual(level.walls, {1})
        with tempfile.TemporaryDirectory() as folder:
            kinds = write_input(level, [], {}, {}, {}, [1.0] * 3, [], [], Path(folder) / "level")
        self.assertEqual(kinds, [GROUND, GROUND, PLAIN])
        for tone in corner_tones(level, 2, {}, [1.0] * 3):
            for channel in tone:
                self.assertAlmostEqual(channel, 0.04 * 0.8)


@unittest.skipUnless(c_compiler(), "needs a C compiler")
class HorizonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        with mock.patch.dict(os.environ):
            os.environ.pop("N64_TOOLS", None)
            cls.program = mesh_program(cls.folder.name)
        cls.triangles, cls.kinds, cls.owners = valley()
        cls.mesh = cls.run_tool(cls.triangles, cls.kinds, cls.owners)

    @classmethod
    def run_tool(cls, triangles, kinds, owners, **places):
        return cls.run_whole(triangles, kinds, owners, **places)[0]

    @classmethod
    def run_whole(cls, triangles, kinds, owners, **places):
        """the mesh and the skyline"""
        source, made = Path(cls.folder.name) / "in", Path(cls.folder.name) / "out"
        source.write_bytes(pack(triangles, kinds, owners, **places))
        subprocess.run([str(cls.program), str(source), str(made)], check=True, capture_output=True)
        with open(made, "rb") as file:
            made = Mesh(file, kinds), read_skyline(file)
            assert not file.read()
        return made

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_a_failed_mesh(self):
        """the level goes without: no file, an older one neither, and the reason
        in the program's own words"""
        made = {name: mock.DEFAULT for name in ("Surfaces", "kept_textures", "overlay_means", "texture_tints",
                                                "texture_tops", "texture_lights", "start_places", "sky_triangles")}
        with tempfile.TemporaryDirectory() as folder, mock.patch.multiple(level_horizon, **made), \
                mock.patch.object(level_horizon, "mesh_program", lambda work: str(self.program)), \
                mock.patch.object(level_horizon, "write_input", lambda *a: a[-2].write_bytes(b"no level")):
            levels = Path(folder) / "levels"
            levels.mkdir()
            (levels / "valley.lvl").write_bytes(b"")
            (levels / "valley.hzn").write_bytes(b"an older one")
            with self.assertRaisesRegex(NoHorizon, "the input is too short"):
                level_horizon.make(None, None, folder, "valley")
            self.assertEqual([path.name for path in levels.iterdir()], ["valley.lvl"])

    def test_fewer_triangles(self):
        self.assertLess(len(self.mesh.triangles), len(self.triangles) / 3)
        self.assertGreater(len(self.mesh.triangles), 0)

    def test_ground_whole_and_near(self):
        """over every place there is ground, within the mesh's error (upright,
        on slopes of a third: a tenth more), or sunk at a cell's border"""
        faces = [[corner[0] for corner in corners] for kind, _, corners in self.mesh.triangles if kind == GROUND]
        worst = 0
        for i in range(1, 60):
            for j in range(1, 60):
                x, y = i * SIDE * STEP / 60, j * SIDE * STEP / 60
                found = above(faces, x, y)
                self.assertTrue(found, (x, y))
                worst = max(worst, max(found) - height(x, y))
        self.assertLess(worst, MESH.error * 1.1 + STEP * STEP / 8 * 6 / 19 / 19 + 0.05)

    def test_every_batch_has_its_cells(self):
        """a batch lies in each cell whose triangles are the nearest to it"""
        self.assertTrue(all(self.mesh.links))
        for _, cell, _ in self.mesh.triangles:
            self.assertLess(cell, self.mesh.cell_count)
        boxes = self.mesh.boxes
        for owner, cells in enumerate(self.mesh.links):
            points = [p for t, o in zip(self.triangles, self.owners) if o == owner for p in t]
            for p in points[::7]:
                near = [c for c in cells if all(boxes[c][k] - 1 <= p[k] <= boxes[c][3 + k] + 1 for k in range(2))]
                self.assertTrue(near, (owner, p))

    def test_light_of_its_place(self):
        """a corner has the light of where it stands, at a texture's seam too"""
        cliff = [corner for kind, _, corners in self.mesh.triangles if kind == 0 for corner in corners]
        self.assertTrue(cliff)
        self.assertLess(len(cliff), 20 * 8 * 2 * 3 / 2)
        for position, _, colour, _ in cliff:
            self.assertLess(abs(colour[0] - light(position)), 0.02, position)

    def test_looks_like_its_place(self):
        """the corners' light is what the level looks like, over the whole
        surface: twice as near to it as the level's own colour at the corners"""
        own, fitted = [], []
        for kind, _, corners in self.mesh.triangles:
            for weights in ((1 / 3, 1 / 3, 1 / 3), (0.6, 0.2, 0.2), (0.2, 0.6, 0.2), (0.2, 0.2, 0.6)) if kind == 0 else ():
                place = [sum(w * corner[0][k] for w, corner in zip(weights, corners)) for k in range(3)]
                fitted.append((sum(w * corner[3][0] for w, corner in zip(weights, corners)) - tone(place)) ** 2)
                own.append((sum(w * tone(corner[0]) for w, corner in zip(weights, corners)) - tone(place)) ** 2)
        # (squares: twice as near)
        self.assertLess(sum(fitted), sum(own) / 4)

    def test_a_cliff_keeps_its_top(self):
        """a simplified edge stands out over the cliff's face here and there:
        the face is no ground, and the top does not sink to it"""
        edge = [(60 + 1.5 * math.sin(j / 2), j * STEP) for j in range(SIDE + 1)]
        triangles = []
        for (ax, ay), (bx, by) in zip(edge, edge[1:]):
            for corners in ([(0.0, ay, 0.0), (ax, ay, 0.0), (bx, by, 0.0), (0.0, by, 0.0)],
                            [(ax, ay, 0.0), (ax + 2, ay, 10.0), (bx + 2, by, 10.0), (bx, by, 0.0)],
                            [(ax + 2, ay, 10.0), (120.0, ay, 10.0), (120.0, by, 10.0), (bx + 2, by, 10.0)]):
                a, b, c, d = corners
                triangles += [(a, b, c), (a, c, d)]
        count = len(triangles)
        made = self.run_tool(triangles, [GROUND] * count, [0] * count, starts=WEST)
        tops = [corner[0][2] for _, _, corners in made.triangles for corner in corners if corner[0][2] > 5]
        self.assertTrue(tops)
        self.assertGreater(min(tops), 9.5)

    def test_seen_past_a_back(self):
        """a surface has no picture from behind: what stands past it is seen"""
        level = walls((60.0, 12.0, False), (63.0, 12.0, True))
        kinds = {t[0] for t in self.run_tool(*level, starts=WEST, skies=LOW_SKY).triangles}
        self.assertEqual(kinds, {GROUND, 1})

    def test_seen_from_the_air(self):
        """over a wall one sees the lower one behind it, but only as high as
        the sky lets one fly"""
        level = walls((60.0, 12.0, True), (80.0, 6.0, True))
        kinds = {t[0] for t in self.run_tool(*level, starts=WEST).triangles}
        self.assertEqual(kinds, {GROUND, 0, 1})
        kinds = {t[0] for t in self.run_tool(*level, starts=WEST, skies=LOW_SKY).triangles}
        self.assertEqual(kinds, {GROUND, 0})

    def test_skyline(self):
        """how low the sky is seen from the blocks of a place before a wall:
        never lower than the table says, and not much; from behind it other
        blocks; anywhere over the level's open side"""
        skyline = self.run_whole(*walls((60.0, 12.0, True)), starts=WEST)[1]
        low, count = struct.unpack_from(">2h", skyline), struct.unpack_from(">2H", skyline, 4)
        columns = [struct.unpack_from(">hH", skyline, 8 + 4 * i) for i in range(count[0] * count[1])]
        self.assertEqual(len(skyline), 8 + 4 * len(columns) + columns[-1][1] * SKY_SECTORS // 2)

        def rows(x, y, z):
            i = x // 16 - low[0] + count[0] * (y // 16 - low[1])
            block = z - columns[i][0] + (columns[i - 1][1] if i else 0)
            self.assertTrue(0 <= z - columns[i][0] and block < columns[i][1], (x, y, z))
            at = 8 + 4 * len(columns) + block * SKY_SECTORS // 2
            return [n for byte in skyline[at:at + SKY_SECTORS // 2] for n in (byte >> 4, byte & 15)]

        heights = [0, 1, 2, 3, 4, 5.5, 7, 9, 11, 14, 18, 23, 30, 38, 48, 90]
        for x in 0, 16:
            found = rows(x, 60, 0)
            # (the wall's top over the lowest eye at the block's far side)
            for sector in 0, SKY_SECTORS - 1:
                self.assertLess(heights[found[sector]], math.degrees(math.atan2(12, 60 - x)))
                self.assertGreater(heights[found[sector]], math.degrees(math.atan2(10, (60 - x) / math.cos(math.pi / 8))) - 8)
            # (west there is ground to the level's end, then nothing)
            self.assertEqual(found[SKY_SECTORS // 2], 0)

    def test_batches(self):
        seen = set()
        for kind, cell, vertices, faces, numbers in batches(self.mesh):
            self.assertLessEqual(len(vertices), MAXIMUM_BATCH_VERTICES)
            self.assertTrue(all(0 <= v < len(vertices) for face in faces for v in face))
            for i in numbers:
                self.assertEqual(self.mesh.triangles[i][:2], (kind, cell))
            self.assertFalse(seen & set(numbers))
            seen |= set(numbers)
        self.assertEqual(len(seen), len(self.mesh.triangles))

    def test_joined_corners(self):
        """one vertex where the light is almost the same: a corner's changes by
        half a step of the picture at most, and an edge between two stays one"""
        for (_, _, corners), joined in zip(self.mesh.triangles, joined_corners(self.mesh)):
            for before, after in zip(corners, joined):
                self.assertEqual(before[:2], after[:2])
                self.assertLess(max(abs(a - b) for a, b in zip(before[3], after[2])), VERTEX_LIGHT)
        mesh = Mesh.__new__(Mesh)
        corner = lambda x, light: ((x, 0, 0), (0, 0), None, (light,) * 3)
        mesh.triangles = [(PLAIN, 0, [corner(0, a), corner(1, a), corner(2 + i, a)]) for i, a in enumerate((0.5, 0.52, 0.8))]
        (_, _, vertices, faces, _), = batches(mesh)
        self.assertEqual((len(vertices), len(faces)), (3 + 1 + 3, 3))
        self.assertAlmostEqual(vertices[0][2][0], 0.51)

    def test_the_words_of_the_cells(self):
        """what the game reads of them (horizon_open) is every bit of every row"""
        rows = [bytes(12), b"\0" * 5 + b"\x21" + bytes(6), b"\x80" + bytes(10) + b"\1"]
        data = cell_words(rows)
        first = struct.unpack_from(">4H", data)
        self.assertEqual(first, (0, 0, 1, 3))
        words, places = struct.unpack_from(">3I", data, 8), data[20:]
        for r, row in enumerate(rows):
            made = [0] * 3
            for w in range(first[r], first[r + 1]):
                made[places[w]] |= words[w]
            self.assertEqual(struct.pack(">3I", *made), row)


class FileTests(unittest.TestCase):
    def test_reads_what_the_level_has(self):
        """a level of two batches (level.py write): their corners, strips and
        check"""
        faces = [[(0, 1, 2), (2, 1, 3)], [(0, 1, 2)]]
        vertices, strips, records = b"", b"", b""
        for i, count in enumerate((4, 3)):
            records += struct.pack(">HBBII6h", i, count, len(faces[i]), len(vertices) // 32, len(strips), *range(6))
            for v in range(0, count, 2):
                vertices += struct.pack(">3hH3hH", v, i, 0, 0, v + 1, i, 0, 0) + bytes([v, 0, 0, 255, v + 1, 0, 0, 255])
                vertices += struct.pack(">4h", 32 * v, 0, 32 * v + 32, 0)
            strips += strip_chunks(faces[i])
        at = 64 + 28 + 8
        header = struct.pack(">4sIf4H9I", b"H64L", 4, 1 / 64, 1, 2, 0, 2, 64, 92, 100, 100, at + 48, len(vertices),
                             at + 48 + len(vertices), len(strips), 100).ljust(64, b"\0")
        data = header + b"rock".ljust(24, b"\0") + struct.pack(">HH", 32, 16)
        data += struct.pack(">hHhH", 0, MATERIAL_DOUBLE, -1, MATERIAL_OVERLAY) + records + vertices + strips
        level = Surfaces(data, "")
        self.assertEqual(level.textures, [("rock", 32, 16)])
        self.assertEqual([record[:2] for record in level.records], [(0, MATERIAL_DOUBLE), (-1, MATERIAL_OVERLAY)])
        for i, (_, _, corners, found) in enumerate(level.records):
            self.assertEqual([corner[0] for corner in corners], [(v, i, 0) for v in range(len(corners))])
            self.assertEqual([corner[2] for corner in corners], [(32 * v, 0) for v in range(len(corners))])
            self.assertAlmostEqual(corners[2][1][0], 2 / 255)
            turned = lambda face: min(face[k:] + face[:k] for k in range(3))
            self.assertEqual({turned(face) for face in found}, {turned(face) for face in faces[i]})
        # coordinates twice as fine (level.py UV_SHIFT), a coarse copy's not:
        # the same texels
        places = [at + 4 * (k not in (5, 7)) for k, at in enumerate(struct.unpack_from(">9I", header, 20))]
        for coarse in (0, MATERIAL_COARSE_UV):
            finer = bytearray(header + b"\1\0\0\0" + data[64:])
            struct.pack_into(">9I", finer, 20, *places)
            struct.pack_into(">H", finer, places[1] + 2, MATERIAL_DOUBLE | coarse)
            for i, (_, _, corners, _) in enumerate(Surfaces(bytes(finer), "").records):
                step = 32 if coarse and not i else 16
                self.assertEqual([corner[2] for corner in corners], [(step * v, 0) for v in range(len(corners))])
        check = 2166136261
        for word in struct.unpack(">12I", records):
            check = ((check ^ word) * 16777619) & 0xFFFFFFFF
        self.assertEqual(level.check(), check)

    def test_strips(self):
        """what strip_chunks packs comes back, each triangle the way round that
        it was, over more than one chunk"""
        faces = [(i, i + 1, i + 2) if i % 2 == 0 else (i + 1, i, i + 2) for i in range(60)] + [(3, 9, 27)]
        turned = lambda face: min(face[k:] + face[:k] for k in range(3))
        self.assertEqual(sorted(map(turned, strip_triangles(strip_chunks(faces), 0))), sorted(map(turned, faces)))

    def test_the_file_written(self):
        """every block of the file lies whole in it, on 16 bytes, after the one
        before"""
        place = lambda k: ((k & 1, k >> 1, 0.0), (0.0, 0.0), (0.5,) * 3, (0.5,) * 3)
        mesh = SimpleNamespace(cell_count=1, boxes=[(0.0,) * 6], links=[[0]],
                               triangles=[(PLAIN, 0, [place(k) for k in range(3)])])
        level = SimpleNamespace(batch_count=1, materials=[(-1, 0)], records=[(-1, 0, [], [])], check=lambda: 7)
        ground = Image.new("P", (level_horizon.GROUND_SIDE,) * 2)
        ground.putpalette([0] * 768)
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(level_horizon, "ground_map", lambda *a: (ground, [0.0] * 2, [1.0] * 2)):
            made = Path(folder) / "valley.hzn"
            level_horizon.write(level, mesh, b"skyline", [], {}, {}, made, 8)
            data = made.read_bytes()
            others = []
            for corner in ((0, 0, 0), (0.5,) * 3, (0.25,) * 3), ((0, 1, 0), (0.5,) * 3, (0.5,) * 3):
                mesh.triangles[0][2][0] = (corner[0], (0.0, 0.0), *corner[1:])
                level_horizon.write(level, mesh, b"skyline", [], {}, {}, made, 8)
                others.append(made.read_bytes())
        magic, version, count, check, cells, batch_count, textures, _, *offsets = struct.unpack_from(">4sHHI4H9I", data)
        self.assertEqual((magic, version, count, check, cells, batch_count, textures),
                         (b"H64H", level_horizon.VERSION, 1, 7, 1, 1, 0))
        # (two_views_pixels; Blood Gulch as it was)
        self.assertEqual(struct.unpack_from(">H", data, 56), (8,))
        self.assertEqual(set(level_horizon.TWO_VIEWS_PIXELS), level_horizon.LEVELS - {"bloodgulch"})
        self.assertEqual(offsets[0], HEADER_SIZE)
        self.assertEqual(offsets, sorted(offsets))
        self.assertFalse([at for at in offsets + [len(data)] if at % 16])
        self.assertEqual(struct.unpack_from(">HH", data, offsets[0] + 12), (0, 1))
        self.assertEqual(struct.unpack_from(">HHBBBB", data, offsets[1]), (0, 0, 3, 1, 1, 0))
        self.assertEqual(offsets[8], offsets[7] + level_horizon.GROUND_SIDE ** 2 // 2 + 32)
        self.assertEqual(data[offsets[8]:].rstrip(bytes(1)), b"skyline")
        # (the number of the mesh: another light has the same, another place not)
        self.assertNotEqual(others[0], data)
        self.assertEqual([other[60:64] == data[60:64] for other in others], [True, False])
        # (light that is another by more than a corner is joined over makes another
        # vertex and other strips, but the same number; a triangle turned over, or
        # one in another cell, has not)
        far = lambda k, light: ((k & 1, k >> 1, 0.0), (0.0, 0.0), (light,) * 3, (light,) * 3)
        def numbers(cell, *corners, dim=False):
            both = SimpleNamespace(cell_count=2, boxes=[(0.0,) * 6] * 2, links=[[0, 1]], triangles=[
                (PLAIN, 0, [far(k, .5) for k in range(3)]), (PLAIN, cell, [far(*corner) for corner in corners])])
            with tempfile.TemporaryDirectory() as folder, mock.patch.object(level_horizon, "can_dim", lambda *a: dim), \
                    mock.patch.object(level_horizon, "ground_map", lambda *a: (ground, [0.0] * 2, [1.0] * 2)):
                made = Path(folder) / "valley.hzn"
                stats = level_horizon.write(level, both, b"skyline", [], {}, {}, made)
                self.assertEqual(struct.unpack_from(">I", made.read_bytes(), 60)[0], stats["mesh"])
                return stats["mesh"], made.read_bytes()[60 + 4:]
        level.batch_count = 1
        same, bytes_same = numbers(0, (1, .5), (3, .5), (2, .5))
        for light in .56, .57, .9:
            number, rest = numbers(0, (1, light), (3, .5), (2, .5))
            self.assertEqual(number, same)
            self.assertNotEqual(rest, bytes_same)
        # (nor what is only dimmed under the mesh)
        number, rest = numbers(0, (1, .5), (3, .5), (2, .5), dim=True)
        self.assertEqual(number, same)
        self.assertNotEqual(rest, bytes_same)
        self.assertEqual(numbers(0, (3, .5), (2, .5), (1, .5))[0], same)
        self.assertNotEqual(numbers(0, (3, .5), (1, .5), (2, .5))[0], same)
        other = numbers(1, (1, .5), (3, .5), (2, .5))[0]
        self.assertNotEqual(other, same)
        self.assertNotEqual(numbers(1, (3, .5), (1, .5), (2, .5))[0], other)
        # (what level_sight.py proves: the mesh's own triangles and the level's
        # in the cell's box, each side of a two-sided one)
        near, wide = [(0, 0, -9), (64, 0, 9), (0, 64, 9)], [(-90, 0, 0), (90, 90, 0), (90, 0, 0)]
        level.triangles = lambda: [(level_horizon.MATERIAL_TWO_SIDED, None, [near, [(x, y, z + 99) for x, y, z in near]]), (0, None, [wide])]
        check, ((box, faces),) = level_horizon.sight_targets(data, level)
        self.assertEqual(struct.pack(">I", check), data[60:64])
        self.assertEqual((box, faces[1:]), ([0, 0, -9, 64, 64, 9], [near, near[::-1]]))
        self.assertEqual(sorted(faces[0]), [(0, 0, 0), (0, 64, 0), (64, 0, 0)])
        level.batch_count = 2
        with self.assertRaisesRegex(ValueError, "another converter"):
            level_horizon.sight_targets(data, level)

    def test_without_a_compiler(self):
        """a developer's build then leaves the level without one"""
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ), \
                mock.patch.object(shutil, "which", lambda name: None):
            os.environ.pop("N64_TOOLS", None)
            self.assertRaisesRegex(NoHorizon, "needs a C compiler", mesh_program, folder)
            os.environ["N64_TOOLS"] = folder
            self.assertRaisesRegex(NoHorizon, "needs a C compiler", mesh_program, folder)
            brought = Path(tool(TOOL))
            brought.write_bytes(b"")
            self.assertEqual(mesh_program(folder), str(brought))

    def test_the_compiler_named(self):
        """$CC may have more than one word; a path with a space is one"""
        there = {"cc", "ccache", "clang", "/a tool/gcc"}
        for named, words in ((None, ["cc"]), ("", ["cc"]), ("ccache gcc", ["ccache", "gcc"]),
                             ("clang -arch arm64", ["clang", "-arch", "arm64"]), ("/a tool/gcc", ["/a tool/gcc"]),
                             ("'/a tool/gcc' -m64", ["/a tool/gcc", "-m64"]), ("tcc", None), (" ", None)):
            with self.subTest(named), mock.patch.dict(os.environ), \
                    mock.patch.object(shutil, "which", lambda name: name if name in there else None):
                os.environ.pop("CC", None)
                if named is not None:
                    os.environ["CC"] = named
                self.assertEqual(c_compiler(), words)

    def test_a_compiler_that_fails(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ), \
                mock.patch.object(level_horizon, "c_compiler",
                                  lambda: [sys.executable, "-c", "import sys; sys.exit('no such header')"]):
            os.environ.pop("N64_TOOLS", None)
            self.assertRaisesRegex(NoHorizon, "no such header", mesh_program, folder)
        with mock.patch.object(level_horizon, "c_compiler", lambda: [os.path.join(os.sep, "no", "compiler")]), \
                mock.patch.dict(os.environ):
            os.environ.pop("N64_TOOLS", None)
            # (named once, with the system's words)
            self.assertRaisesRegex(NoHorizon, r"^\S*compiler did not start: (?!.*did not start).*compiler", mesh_program, "")


if __name__ == "__main__":
    unittest.main()
