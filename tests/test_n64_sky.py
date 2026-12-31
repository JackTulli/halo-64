"""A planet's sky (tools/n64/sky.py): made from a synthetic sky model, read
back from its file and compared with it; its windows. No retail data."""
import math
import random
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

from tools.n64 import sky
from tools.n64.collision import NONE


def picture(width, height, colour):
    img = Image.new("RGBA", (width, height))
    img.putdata([colour(x, y) for y in range(height) for x in range(width)])
    return img


def layer(positions, uvs, triangles, img):
    return sky.Layer(positions, uvs, triangles, [(img.width, img.height, img.tobytes(), 1.0)])


def dome(img):
    """a half ball about the eye, the picture once round it"""
    rows, columns = (0, 15, 30, 50, 70, 90), 24
    positions = [sky.direction(360 / columns * i, e) for e in rows for i in range(columns + 1)]
    # (the picture's rows inside its edges: it repeats)
    uvs = [(i / columns, 0.99 - e / 92) for e in rows for i in range(columns + 1)]
    triangles = []
    for r in range(len(rows) - 1):
        for i in range(columns):
            a = r * (columns + 1) + i
            triangles += [(a, a + 1, a + columns + 1), (a + 1, a + columns + 2, a + columns + 1)]
    return layer(positions, uvs, triangles, img)


def quad(azimuth, height, half, img):
    """a quad across a direction, half a side its half: the layer, and its
    plane as SpaceSky.plane gives it"""
    middle = sky.direction(azimuth, height)
    across = sky.unit(sky.cross(middle, (0, 0, 1)))
    down = sky.cross(middle, across)
    o = tuple(middle[k] - half * (across[k] + down[k]) for k in range(3))
    u, v = tuple(2 * half * c for c in across), tuple(2 * half * c for c in down)
    corners = [tuple(o[k] + s * u[k] + t * v[k] for k in range(3)) for s, t in ((0, 0), (1, 0), (0, 1), (1, 1))]
    return (layer(corners, [(0, 0), (1, 0), (0, 1), (1, 1)], [(0, 1, 2), (1, 3, 2)], img), (o, u, v, img))


def disc(size, colour):
    img = Image.new("RGBA", (size * 4, size * 4), (0, 0, 0, 0))
    ImageDraw.Draw(img).ellipse((size // 2, size // 2, size * 4 - size // 2, size * 4 - size // 2), fill=colour + (255,))
    return img.resize((size, size), Image.BOX)


def painted(name="synthetic"):
    """a sky like Halo's: a dome with a gradient, clouds, two planets and a
    ring"""
    p = sky.PaintedSky(None, None, ".", name)
    p.layers["sky"] = dome(picture(8, 64, lambda x, y: (30 + y, 60 + y, 160 + y, 255)))
    p.layers["clouds"] = dome(picture(128, 64, lambda x, y: (220, 225, 235, max(0, int(
        170 * math.sin(x * math.pi / 32) * math.sin(y * math.pi / 16) * min(1, (y - 44) / 10))) if y > 44 else 0)))
    p.layers["threshold"], p.quads["threshold"] = quad(100, 40, 0.6, disc(128, (110, 90, 190)))
    p.layers["basis"], p.quads["basis"] = quad(-80, 20, 0.06, disc(64, (240, 240, 230)))
    # (a band over the eye, wide at the horizon)
    rows = [(e, 1.5 + 20 / (1 + e / 4)) for e in (0, 2, 4, 6, 9, 12, 16, 20, 26, 33, 45, 60, 75)]
    positions, triangles = [], []
    for foot in (0, 180):
        first = len(positions)
        for e, half in rows:
            positions += [sky.direction(foot + half, e), sky.direction(foot - half, e)]
        for r in range(len(rows) - 1):
            a = first + r * 2
            triangles += [(a, a + 1, a + 2), (a + 1, a + 3, a + 2)]
    # (overhead: from one foot's last two corners to the other's)
    a, b, c, d = first - 2, first - 1, len(positions) - 2, len(positions) - 1
    triangles += [(a, b, d), (b, c, d)]
    p.layers["ring"] = layer(positions, [(0, 0)] * len(positions), triangles,
                             picture(4, 4, lambda x, y: (60, 80, 90, 255)))
    return p


def made(p):
    p.dome()
    p.planet_disc("threshold")
    p.planet_disc("basis")
    p.ring_feet()
    return sky.pack_painted(p.pieces, p.textures, [((0.0, 0.0, -1.0, -4.0), [(0, 0, 4), (1, 0, 4), (0, 1, 4)], [2, 5])],
                            p.cover)


class File:
    """levels/<map>.sky, version 5, as the renderer reads it"""

    def __init__(self, data):
        self.data = data
        (magic, version, pieces, textures, windows, *self.at) = struct.unpack_from(">4s4H8I", data, 0)
        assert (magic, version) == (b"H64K", 5)
        self.pieces = [struct.unpack_from(">4fhBBHHII", data, self.at[0] + i * 32) for i in range(pieces)]
        self.textures = [struct.unpack_from(">I4B4H", data, self.at[1] + i * 16) for i in range(textures)]
        self.windows = [struct.unpack_from(">5f4H", data, self.at[2] + i * 28) for i in range(windows)]
        self.corner_count, self.number_count, self.vertex_bytes, self.index_bytes = struct.unpack_from(">2H2I", data, 44)
        self.cover = struct.unpack_from(">4f", data, 56)
        self.shapes = [self.triangles(p) for p in self.pieces]

    def triangles(self, piece):
        vertices = []
        for i in range(piece[7]):
            pair = self.at[5] + piece[9] + i // 2 * 32
            position = struct.unpack_from(">3h", self.data, pair + i % 2 * 8)
            colour = struct.unpack_from(">3B", self.data, pair + 16 + i % 2 * 4)
            texel = struct.unpack_from(">2h", self.data, pair + 24 + i % 2 * 4)
            vertices.append(([c / sky.SKY_FIXED for c in position], [c / 255 for c in colour], [c / 32 for c in texel]))
        out, run = [], []
        for index in struct.unpack_from(f">{piece[8]}H", self.data, self.at[6] + piece[10]):
            run = [index & 0x7FFF] if index & 0x8000 else run + [index]
            if len(run) >= 3:
                a, b, c = (vertices[i] for i in run[-3:])
                det = sky.dot(a[0], sky.cross(b[0], c[0]))
                if abs(det) > 1e-9:
                    out.append(([sky.cross(b[0], c[0]), sky.cross(c[0], a[0]), sky.cross(a[0], b[0])], det, (a, b, c)))
        return out

    def texel(self, texture, s, t):
        """bilinear, the coordinates from the picture's first column (not
        the loaded part's): n64_painted_sky.h, painted_texture_tile"""
        place, _, _, _, _, stride, rows, first, columns = texture

        def at(x, y):
            x, y = min(max(x, first), first + columns - 1), min(max(y, 0), rows - 1)
            byte = self.data[self.at[7] + place + y * stride + x // 2]
            return (byte & 15 if x & 1 else byte >> 4) / 15

        x, y = math.floor(s), math.floor(t)
        fx, fy = s - x, t - y
        return ((at(x, y) * (1 - fx) + at(x + 1, y) * fx) * (1 - fy) + (at(x, y + 1) * (1 - fx) + at(x + 1, y + 1) * fx) * fy)

    def look(self, d):
        """the colour drawn last in a direction, and by which piece"""
        for i in reversed(range(len(self.pieces))):
            for rows, det, corners in self.shapes[i]:
                w = [sky.dot(r, d) / det for r in rows]
                if min(w) < -1e-6:
                    continue
                n = sum(w)
                shade = [sum(c[1][k] * f for c, f in zip(corners, w)) / n for k in range(3)]
                if self.pieces[i][4] < 0:
                    return shade, i
                texture = self.textures[self.pieces[i][4]]
                s, t = (sum(c[2][k] * f for c, f in zip(corners, w)) / n for k in range(2))
                f = self.texel(texture, s, t)
                return [c + (texture[1 + k] / 255 - c) * f for k, c in enumerate(shade)], i
        return None, -1


class PaintedSkyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sky = painted()
        cls.data = made(cls.sky)
        cls.file = File(cls.data)

    def test_same_bytes_each_time(self):
        self.assertEqual(self.data, made(painted()))

    def test_too_big_a_file_stops_the_conversion(self):
        # (a map's own part of the file is its windows: too many)
        window = ((0.0, 0.0, -1.0, -4.0), [(0, 0, 4), (1, 0, 4), (0, 1, 4)], [2, 5])
        with tempfile.TemporaryDirectory() as folder:
            place = Path(folder) / "levels" / "somewhere.sky"
            for count in (1, 600):
                p = painted("somewhere")
                p.root = Path(folder)
                p.sky_model, p.model_parts, p.read = lambda: 1, lambda model: None, lambda parts: True
                p.windows = lambda: [window] * count
                if count == 1:
                    self.assertEqual(p.write()["file"], place.stat().st_size)
                    continue
                with self.assertRaises(ValueError) as error, mock.patch.object(sky, "gather", lambda windows: windows):
                    p.write()
                self.assertRegex(str(error.exception), "somewhere: its painted sky takes [0-9]+ bytes of memory .*600 windows"
                                 f".* more than the {sky.PAINTED_BYTES} it may")
                # (an earlier build's file does not stay behind either)
                self.assertFalse(place.exists())

    def test_windows_share_their_corners(self):
        a, b, c, d = (0.0, 0.0, 4.0), (1.0, 0.0, 4.0), (1.0, 1.0, 4.0), (0.0, 1.0, 4.0)
        plane = (0.0, 0.0, -1.0, -4.0)
        f = File(sky.pack_painted([], [], [(plane, [a, b, c], [2]), (plane, [c, d, a], [7])], ((0, 0, 1), 2.0)))
        self.assertEqual((f.corner_count, f.number_count), (4, 8))
        numbers = struct.unpack_from(">8H", f.data, f.at[4])
        corners = [struct.unpack_from(">3f", f.data, f.at[3] + i * 12) for i in range(4)]
        for window, shape, own in zip(f.windows, ([a, b, c], [c, d, a]), (2, 7)):
            corner, count, owner, owners = window[5:]
            self.assertEqual([corners[n] for n in numbers[corner:corner + count]], shape)
            self.assertEqual(numbers[owner:owner + owners], (own,))

    def test_too_many_window_corners_are_refused(self):
        # (the renderer has PAINTED_CORNERS places)
        def outline(count):
            angles = [2 * math.pi * k / count for k in range(count)]
            return [(math.cos(a), math.sin(a), 4.0) for a in angles]

        window = ((0.0, 0.0, -1.0, -4.0), outline(sky.WINDOW_CORNERS), [2])
        sky.pack_painted([], [], [window, window], ((0, 0, 1), 2.0))
        more = ((0.0, 0.0, -1.0, -4.0), outline(3), [2])
        with self.assertRaisesRegex(ValueError, f"have {sky.WINDOW_CORNERS + 2} corners"):
            sky.pack_painted([], [], [window, more], ((0, 0, 1), 2.0))

    def test_how_bent_a_window_is(self):
        # (in floats as the renderer reckons: no corner farther than it says)
        for bent in (0.0, 0.19, 0.7):
            window = ((0.0, 0.0, -1.0, -4.0), [(0, 0, 4.0), (1, 0, 4.0), (0, 1, 4.0 - bent)], [2])
            f = File(sky.pack_painted([], [], [window], ((0, 0, 1), 2.0)))
            self.assertTrue(bent < f.windows[0][4] < bent + 0.002)

    def test_size_and_places(self):
        f = self.file
        self.assertLessEqual(len(self.data) + sky.MATRIX_BYTES, sky.PAINTED_BYTES)
        self.assertTrue(all(a % 16 == 0 for a in f.at))
        self.assertEqual(sorted(f.at), f.at)
        self.assertEqual((f.corner_count, f.number_count), (3, 5))
        self.assertEqual(f.windows[0][5:], (0, 3, 3, 2))
        self.assertEqual(struct.unpack_from(">5H", self.data, f.at[4]), (0, 1, 2, 2, 5))
        for piece in f.pieces:
            _, _, _, _, texture, _, outline, vertices, indices, vertex, index = piece
            self.assertTrue(3 <= outline <= vertices)
            self.assertLess(texture, len(f.textures))
            # (a load of the vertex cache, the indices beside it)
            self.assertLessEqual(indices * 2 + 8, (sky.VERTEX_CACHE - vertices) * sky.CACHED_CORNER)
            self.assertFalse(vertex % 32 or index % 8)
            self.assertLessEqual(vertex + (vertices + 1) // 2 * 32, f.vertex_bytes)
            self.assertLessEqual(index + indices * 2, f.index_bytes)
        for place, _, _, _, _, stride, rows, first, columns in f.textures:
            self.assertFalse(place % 8 or stride % 8 or first % 2)
            self.assertLessEqual((first + columns) // 2, stride)
            self.assertLessEqual((columns // 2 + 7) // 8 * 8 * rows, 4096)
            self.assertLessEqual(f.at[7] + place + stride * rows, len(self.data))

    def test_corners_read_the_part_loaded(self):
        for piece, shape in zip(self.file.pieces, self.file.shapes):
            if piece[4] < 0:
                continue
            _, _, _, _, _, _, rows, first, columns = self.file.textures[piece[4]]
            for _, _, corners in shape:
                for _, _, (s, t) in corners:
                    # (the filter reads the texel after s too)
                    self.assertTrue(first <= s <= first + columns - 1, (piece[4], s))
                    # (under the picture's last row, the horizon: that row
                    # repeated, in the dome alone)
                    self.assertTrue(-0.5 <= t and (piece[5] or t <= rows - 0.5), (piece[4], t))

    def test_strips_keep_every_triangle(self):
        for (triangles, _, _), shape in zip(self.sky.pieces, self.file.shapes):
            self.assertEqual(len(triangles), len(shape))

    def test_cones_hold_their_pieces(self):
        for piece, shape in zip(self.file.pieces, self.file.shapes):
            for _, _, corners in shape:
                for position, _, _ in corners:
                    self.assertGreaterEqual(sky.dot(piece[:3], sky.unit(position)), piece[3] - 1e-5)

    def test_outlines_hold_their_pieces(self):
        # (the renderer leaves out a piece whose outline's corners all lie
        # past one side of a box)
        for piece in self.file.pieces:
            places = [struct.unpack_from(">3h", self.data, self.file.at[5] + piece[9] + i // 2 * 32 + i % 2 * 8)
                      for i in range(piece[7])]
            around = places[:piece[6]]
            sides = [sky.cross(a, b) for a, b in zip(around, around[1:] + around[:1])]
            for i, p in enumerate(places):
                # (a unit of the file's off a side: the eye's 1 in 16,384)
                past = min(sky.dot(sky.unit(n), p) for n in sides)
                self.assertGreater(past, -1.0)
                if i < piece[6]:
                    self.assertLess(past, 1e-6)
        # (no more corners than it takes: four of the dome's ten or fifteen)
        self.assertEqual({p[6] for p in self.file.pieces if p[5]}, {4})

    def test_whole_upper_half_drawn(self):
        rng = random.Random(1)
        for _ in range(3000):
            d = sky.unit((rng.gauss(0, 1), rng.gauss(0, 1), abs(rng.gauss(0, 1)) + 0.002))
            self.assertIsNotNone(self.file.look(d)[0], d)

    def test_drawn_under_the_horizon(self):
        # (from above a window's foot: the horizon's colours go on there)
        for azimuth in range(3, 360, 7):
            horizon = self.file.look(sky.direction(azimuth, 0.0))[0]
            for height in (-5, -15, -28):
                colour, piece = self.file.look(sky.direction(azimuth, height))
                self.assertIsNotNone(colour, (azimuth, height))
                if self.file.pieces[piece][5] and self.file.pieces[self.file.look(sky.direction(azimuth, 0.0))[1]][5]:
                    self.assertLess(max(abs(a - b) for a, b in zip(colour, horizon)), 0.08, (azimuth, height))

    def test_picture_near_the_model(self):
        rng = random.Random(2)
        errors = []
        for _ in range(3000):
            d = sky.unit((rng.gauss(0, 1), rng.gauss(0, 1), abs(rng.gauss(0, 1)) * 0.6 + 0.02))
            errors.append(max(abs(a - b) for a, b in zip(self.file.look(d)[0], self.sky.look(d, self.sky.WHOLE))))
        errors.sort()
        self.assertLess(sum(errors) / len(errors), 0.03)
        self.assertLess(errors[len(errors) * 9 // 10], 0.07)

    def test_parts_where_they_are(self):
        f = self.file
        # Threshold's middle, Basis', the ring's feet, and beside them
        for azimuth, height, dome in ((100, 40, 0), (-80, 20, 0), (0, 10, 0), (180, 10, 0), (0, 50, 0),
                                      (50, 10, 1), (-130, 45, 1)):
            piece = f.pieces[f.look(sky.direction(azimuth, height))[1]]
            self.assertEqual(piece[5], dome, (azimuth, height))

    def test_ring_closes_overhead(self):
        # (from one foot over the eye to the other: its colour all along its
        # middle, the sky's beside it)
        f = self.file
        ring = [c / 255 for c in (60, 80, 90)]
        for degrees in range(40, 141, 2):
            d = (math.cos(math.radians(degrees)), 0.0, math.sin(math.radians(degrees)))
            colour, piece = f.look(d)
            self.assertEqual(f.pieces[piece][5], 0, degrees)
            self.assertLess(max(abs(a - b) for a, b in zip(colour, ring)), 0.03, degrees)
            for side in (-0.08, 0.08):
                beside = sky.unit((d[0], side, d[2]))
                self.assertEqual(f.pieces[f.look(beside)[1]][5], 1, (degrees, side))

    def test_dome_closes_behind(self):
        # (the clouds' texture and the corners meet where the round begins)
        for e in (3, 9, 17, 28, 45):
            a, b = (self.file.look(sky.direction(180 + side * 0.01, e))[0] for side in (-1, 1))
            self.assertLess(max(abs(p - q) for p, q in zip(a, b)), 0.02)

    def test_cover_is_inside_threshold(self):
        f = self.file
        rng = random.Random(3)
        axis, cosine = f.cover[:3], f.cover[3]
        self.assertLess(cosine, 1)
        for _ in range(2000):
            d = sky.unit(tuple(a + rng.uniform(-0.6, 0.6) for a in axis))
            if sky.dot(d, axis) > cosine:
                self.assertEqual(f.pieces[f.look(d)[1]][5], 0)

    def test_too_many_corners(self):
        colour = (0.0, 0.0, 0.0)
        triangles = [tuple((sky.direction(i * 4 + k, k), 0.0, 0.0, colour) for k in range(3)) for i in range(30)]
        with self.assertRaises(ValueError):
            sky.pack_painted([(triangles, -1, True)], [], [], ((0, 0, 1), 2.0))


def cube(colours, size=16):
    """a cube map's faces, each of one colour"""
    return [(size, size, bytes(colour + (255,)) * size * size, 1) for colour in colours]


def dusk(name="damnation"):
    """a sky like Halo's dusk: a wide level sea a little under the eye, and
    land on it to one side"""
    p = painted(name)
    corners = [(-40.0, -40.0, -1.0), (40.0, -40.0, -1.0), (40.0, 40.0, -1.0), (-40.0, 40.0, -1.0)]
    p.layers["sea"] = sky.Sea(corners, [(0.0, 0.0)] * 4, [(0, 1, 2), (0, 2, 3)], cube([(70, 75, 105)] * 6))
    land = [sky.direction(a, e) for e in (0.5, -4.5) for a in range(0, 91, 10)]
    faces = [(a, b, c) for i in range(9) for a, b, c in ((i, 10 + i, i + 1), (i + 1, 10 + i, 11 + i))]
    grass, small = picture(4, 4, lambda x, y: (120, 130, 90, 255)), picture(
        8, 8, lambda x, y: (150, 150, 150, 255) if x % 2 else (90, 90, 90, 255))
    p.layers["land"] = sky.Layer(land, [(i % 10 / 9, i // 10) for i in range(20)], faces,
                                 [(4, 4, grass.tobytes(), 1.0), (8, 8, small.tobytes(), 2.0)], 2)
    p.haze = (0.37, 0.40, 0.55), 0.2
    return p


class DuskTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sky = dusk()
        cls.sky.dome()
        cls.sky.shore()
        cls.file = File(sky.pack_painted(cls.sky.pieces, cls.sky.textures, [], cls.sky.cover))

    def test_no_edge_under_the_horizon(self):
        """a window may show what is straight under the eye: the sea goes on
        there, and nowhere stops at a line"""
        for azimuth in range(2, 360, 9):
            before = None
            for k in range(0, 169):
                colour, piece = self.file.look(sky.direction(azimuth, -5.8 - k * 0.5))
                self.assertIsNotNone(colour, (azimuth, k))
                if before:
                    self.assertLess(max(abs(a - b) for a, b in zip(colour, before)), 0.02, (azimuth, k))
                before = colour
            model = self.sky.look(sky.direction(azimuth, -89), self.sky.BEHIND)
            self.assertLess(max(abs(a - b) for a, b in zip(before, model)), 0.015, azimuth)

    def test_drawn_all_round(self):
        rng = random.Random(5)
        for _ in range(3000):
            d = sky.unit(tuple(rng.gauss(0, 1) for _ in range(3)))
            self.assertIsNotNone(self.file.look(d)[0], d)

    def test_land_and_sea_near_the_model(self):
        rng = random.Random(6)
        errors = []
        for _ in range(3000):
            d = sky.direction(rng.uniform(0, 360), rng.uniform(-8, -1.2))
            errors.append(max(abs(a - b) for a, b in zip(self.file.look(d)[0], self.sky.look(d, self.sky.BEHIND))))
        errors.sort()
        self.assertLess(sum(errors) / len(errors), 0.03)
        self.assertLess(errors[len(errors) * 9 // 10], 0.08)

    def test_glow_ends_at_the_horizon(self):
        # (it went on down to 30 degrees under it, and stopped at an edge)
        for azimuth in (140, 220, 300):
            above, below = (self.file.look(sky.direction(azimuth, e))[0] for e in (1.0, -2.0))
            self.assertGreater(sum(above) - sum(below), 0.1, azimuth)

    def test_corners_read_the_part_loaded(self):
        for piece, shape in zip(self.file.pieces, self.file.shapes):
            if piece[4] >= 0:
                _, _, _, _, _, _, rows, first, columns = self.file.textures[piece[4]]
                for _, _, corners in shape:
                    for _, _, (s, t) in corners:
                        self.assertTrue(first <= s <= first + columns - 1 and -0.5 <= t <= rows - 0.5, (piece[4], s, t))

    def written(self, name, made=dusk):
        with tempfile.TemporaryDirectory() as folder:
            p = made(name)
            p.root = Path(folder)
            p.sky_model, p.model_parts, p.read, p.windows = lambda: 1, lambda model: None, lambda parts: True, lambda: []
            p.write()
            return File((p.root / "levels" / f"{name}.sky").read_bytes())

    def test_no_ring_over_a_dusk(self):
        """the dome covers it there (PaintedSky.COVERED); not in the clear
        afternoon"""
        self.assertEqual(self.written("x").data, self.file.data)
        self.assertEqual({p[5] for p in self.file.pieces}, {1})
        self.assertEqual(self.file.cover[3], 2.0)
        self.assertEqual({p[5] for p in self.written("x", painted).pieces}, {0, 1})

    def test_few_players(self):
        """n64_painted_sky.h, painted_header.few_players"""
        for name, few in (("damnation", 1), ("prisoner", 1), ("wizard", 0)):
            self.assertEqual(struct.unpack_from(">I", self.written(name).data, 72)[0], few, name)


class DuskPartsTests(unittest.TestCase):
    def test_the_sea_mirrors_its_map(self):
        # (Direct3D's faces: +x, -x, +y, -y, +z, -z; the sea's plane is level,
        # so that what is under the horizon shows what is as far over it)
        colours = [(40 * i + 20, 0, 255 - 40 * i) for i in range(6)]
        corners = [(-100.0, -100.0, -5.0), (100.0, -100.0, -5.0), (100.0, 100.0, -5.0), (-100.0, 100.0, -5.0)]
        sea = sky.Sea(corners, [(0.0, 0.0)] * 4, [(0, 1, 2), (0, 2, 3)], cube(colours))
        for d, face in (((1, 0, -0.1), 0), ((-1, 0, -0.1), 1), ((0, 1, -0.1), 2), ((0, -1, -0.1), 3), ((0.1, 0, -1), 4)):
            colour = sea.at(sky.unit(d))
            for a, b in zip(colour, colours[face]):
                self.assertAlmostEqual(a, b / 255, 5, d)
            self.assertEqual(colour[3], 1.0)
        self.assertIsNone(sea.at((0.0, 0.0, 1.0)))
        # which way a face lies: its columns and its rows
        rows = picture(16, 16, lambda x, y: (x * 16, y * 16, 0, 255)).tobytes()
        sea.maps = [(16, 16, rows, 1)] * 6
        for d, (s, t) in (((1, 0.5, 0.25), (0.375, 0.25)), ((-1, 0.5, 0.25), (0.625, 0.25)), ((0.5, 1, 0.25), (0.75, 0.625)),
                          ((0.5, -1, 0.25), (0.75, 0.375)), ((0.5, 0.25, 1), (0.75, 0.375)), ((0.5, 0.25, -1), (0.25, 0.375))):
            # (looked at from a mirror that turns nothing)
            colour = sea.reflection(sky.unit(d), (0.0, 0.0, 0.0))
            self.assertAlmostEqual(colour[0], (s * 16 - 0.5) * 16 / 255, 4, d)
            self.assertAlmostEqual(colour[1], (t * 16 - 0.5) * 16 / 255, 4, d)

    def test_a_cube_maps_faces(self):
        """each with its smaller copies, filled up to 128 bytes"""
        image = type("Image", (), {"width": 8, "height": 8, "mipmaps": 2, "format": "rgba", "offset": 1000})()
        places = []

        def decode(m, image, most):
            places.append(image.offset)
            return picture(8, 8, lambda x, y: (len(places), 0, 0, 255))

        p = sky.PaintedSky(None, None, ".", "x")
        with mock.patch.multiple(sky, bitmap_images=lambda m, tag, defs: [image], decode=decode,
                                 _mip_size=lambda format, w, h: w * h * 4):
            faces = p.cube("a map")
        # (256 + 64 + 16 bytes)
        self.assertEqual(places, [1000 + 384 * i for i in range(6)])
        self.assertEqual([f[2][0] for f in faces], [1, 2, 3, 4, 5, 6])

    def test_a_dusks_parts(self):
        """its haze is the map's; a part nobody has looked at, or land without
        its sea, is another sky"""
        img = picture(4, 4, lambda x, y: (90, 80, 70, 255))

        def shader(name):
            return type("Shader", (), {"name": f"sky\\sky dusk\\shaders\\{name}", "group": 0, "address": 0})

        names = ["threshold dusk", "basis dusk", "ring dusk", "water dusk", "horizon land", "sky dusk", "clouds dusk"]
        # (the land from both sides: Halo draws the one that faces the eye)
        front, back = (0, 1, 2), (0, 2, 1)

        def read(names, name="damnation"):
            p = sky.PaintedSky(None, None, ".", name)
            p.defs = type("Defs", (), {"fourcc_struct": staticmethod(lambda group: "a shader")})
            p.shader_maps, p.bitmap, p.map_scale = (lambda shader: ["a map"]), (lambda tag: img), (lambda shader, i: 1.0)
            p.plane, p.cube, p.dependency = lambda *shape: (None,) * 3, lambda tag: cube([(1, 2, 3)] * 6), lambda address: "a map"
            p.first_sky = lambda: type("Sky", (), {"address": 0})
            p.offsets = lambda name: {"outdoor fog color": 0, "reflection map": 0}
            p.m = type("Map", (), {"read": staticmethod(lambda address, size: struct.pack("<3f", 0.5, 0.25, 0.75))})
            corners = [(1.0, 0.0, 0.0), (1.0, 1.0, 0.0), (1.0, 0.0, 1.0)]
            return p.read([(shader(n), corners, [(0.0, 0.0)] * 3, [front, back]) for n in names]), p

        good, p = read(names)
        self.assertTrue(good)
        self.assertEqual(p.haze, ((0.5, 0.25, 0.75), sky.DUSK_HAZE["damnation"]))
        self.assertEqual(len(p.layers["land"].triangles), 1)
        self.assertEqual(len(p.layers["sky"].triangles), 2)
        self.assertEqual(p.layers["land"].times, 2)
        self.assertEqual(read(names, "x")[1].haze, ((0.5, 0.25, 0.75), 0.0))
        # (what the dome covers is left out, whether the model has it or not)
        self.assertEqual(set(p.layers), {"sky", "clouds", "sea", "land"})
        self.assertTrue(read([n for n in names if n != "ring dusk"])[0])
        self.assertFalse(read(names + ["moon dusk"])[0])
        self.assertFalse(read([n for n in names if n != "water dusk"])[0])
        self.assertFalse(read([n for n in names if n != "horizon land"])[0])
        self.assertFalse(read([n for n in names if n not in ("water dusk", "horizon land")])[0])
        # (the clear afternoon: with its ring, and no haze)
        names = ["sky clear blue", "threshold clear afternoon", "basis clear afternoon", "ring clear afternoon",
                 "clouds puffy light"]
        good, p = read(names)
        self.assertTrue(good)
        self.assertEqual(set(p.layers), set(p.WHOLE) - {"haze"})
        self.assertEqual(read(names, "x")[1].haze[1], 0.0)
        self.assertFalse(read([n for n in names if n != "ring clear afternoon"])[0])


class OpenSkyTests(unittest.TestCase):
    """an open map's sky, over its far hills: Halo's order, and its stars"""

    def test_stars_of_a_dusk(self):
        # (a map of 256 x 256: three bright stars, a faint one, two side by
        # side; what they are multiplied by leaves out the last)
        lit = {(8, 8): 255, (100, 40): 255, (200, 200): 255, (60, 180): 20, (41, 9): 255, (45, 9): 250, (240, 16): 255}
        stars = picture(256, 256, lambda x, y: (lit.get((x, y), 0),) * 3 + (255,))
        twinkle = picture(32, 32, lambda x, y: (0 if x > 26 and y < 6 else 255,) * 3 + (255,))
        maps = [(img.width, img.height, img.tobytes(), n) for img, n in ((twinkle, 8.0), (stars, 8.0))]
        p = painted("sidewinder")
        del p.layers["clouds"]
        p.stars = maps
        f = File(made(p))
        tile = f.textures[0]
        # (the byte after the colour: 0, painted_texture.picture)
        self.assertEqual(tile[1:], (0, 0, 0, 0, 32, 64, 0, 64))
        rows = f.data[f.at[7] + tile[0]:][:32 * 64]
        found = {(i * 2 + k, i // 32): v for i, b in enumerate(rows) for k, v in enumerate((b >> 4, b & 15)) if v}
        self.assertEqual({(x % 64, y) for x, y in found}, {(2, 2), (25, 10), (50, 50), (10, 2)})
        self.assertLessEqual(max(found.values()), sky.STAR_MOST)
        # (the dome has them all over, a corner at the same place the same)
        texels = {}
        for piece, shape in zip(f.pieces, f.shapes):
            self.assertEqual(piece[4] == 0, piece[5] == 1)
            for _, _, corners in shape if piece[5] else ():
                for position, _, texel in corners:
                    self.assertEqual(texels.setdefault(tuple(position), texel), texel)
        # (a clouded sky has them over the clouds' picture alone, none at its edge)
        p = painted("bloodgulch")
        p.stars = maps
        self.assertEqual([p.star(10, e, 64)[2] for e in (12, 32, 50)], [0.0, 0.0, 1.0])
        # (every other texture is a picture)
        self.assertEqual({texture[4] for texture in File(made(painted())).textures}, {255})

    def parts(self, names, name):
        img = picture(4, 4, lambda x, y: (90, 80, 70, 255))
        p = sky.PaintedSky(None, None, ".", name)
        p.shader_maps, p.bitmap, p.map_scale = (lambda shader: ["a map"]), (lambda tag: img), (lambda shader, i: 1.0)
        p.plane = lambda *shape: (None,) * 3
        p.first_sky = lambda: type("Sky", (), {"address": 0})
        p.offsets = lambda name: {"outdoor fog color": 0}
        p.m = type("Map", (), {"read": staticmethod(lambda address, size: struct.pack("<3f", 0.5, 0.25, 0.75))})
        corners = [(1.0, 0.0, 0.0), (1.0, 1.0, 0.0), (1.0, 0.0, 1.0)]
        return p.read([(type("Shader", (), {"name": f"sky\\a sky\\shaders\\{n}"}), corners, [(0.0, 0.0)] * 3, [(0, 1, 2)])
                       for n in names]), p

    def test_the_models_order(self):
        """what the model has before its dome is behind it; what comes after it
        is seen: Halo draws the parts in their order, without depth"""
        dusk = ["sky dusk", "threshold dusk", "basis dusk", "ring dusk"]
        good, p = self.parts(dusk, "sidewinder")
        self.assertTrue(good)
        self.assertEqual(set(p.layers), {"sky", "threshold", "basis", "ring"})
        self.assertEqual(p.haze, ((0.5, 0.25, 0.75), sky.DUSK_HAZE["sidewinder"]))
        # (the same parts, the dome last: nothing of them is left, which is no
        # sky that an open map has)
        self.assertEqual(set(self.parts(dusk[1:] + dusk[:1], "sidewinder")[1].layers), {"sky"})
        # (a part that nobody has looked at)
        self.assertFalse(self.parts(dusk + ["moon dusk"], "sidewinder")[0])

    def test_no_windows_and_no_hole(self):
        """an open map's file has no windows, and its sky a colour in every
        direction over the horizon"""
        with tempfile.TemporaryDirectory() as folder:
            p = painted("bloodgulch")
            p.root = Path(folder)
            p.sky_model, p.model_parts, p.read = lambda: 1, lambda model: None, lambda parts: True
            p.write()
            f = File((p.root / "levels" / "bloodgulch.sky").read_bytes())
        self.assertEqual(f.windows, [])
        for height in (0.2, 3, 12, 30, 60, 85):
            for azimuth in range(2, 360, 13):
                self.assertIsNotNone(f.look(sky.direction(azimuth, height))[0], (azimuth, height))


class OtherSkyTests(unittest.TestCase):
    def test_unknown_sky_writes_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            old = Path(folder) / "levels" / "x.sky"
            old.parent.mkdir()
            old.write_bytes(b"old")
            p = sky.PaintedSky(None, None, folder, "x")
            p.sky_model = lambda: None
            p.write()
            self.assertFalse(old.exists())
            shader = type("Shader", (), {"name": "sky\\sky space"})
            p.sky_model = lambda: "a model"
            p.model_parts = lambda model: [(shader, [], [], [])]
            p.shader_maps = lambda shader: ["a map"]
            p.write()
            self.assertFalse(old.exists())


class Opening:
    """a collision BSP of quads: (four corners, normal, material)"""

    def __init__(self, quads, leaf):
        self.vertices, self.surfaces, self.planes, self.leaf = [], [], [], leaf
        self.polygons = []
        for corners, normal, material in quads:
            for c in corners:
                if c not in self.vertices:
                    self.vertices.append(c)
            self.polygons.append([self.vertices.index(c) for c in corners])
            self.surfaces.append((len(self.planes), 0, 0, 0, material))
            self.planes.append(tuple(normal) + (sky.dot(normal, corners[0]),))

    def surface_polygon(self, s):
        return self.polygons[s]

    def plane_of(self, p):
        return self.planes[p]

    def test_point(self, p):
        return self.leaf(p)


class WindowTests(unittest.TestCase):
    def test_material_joining_and_clusters(self):
        down = (0.0, 0.0, -1.0)

        def panel(x0, x1, material=-1, z=4.0):
            return ([(x0, 0.0, z), (x1, 0.0, z), (x1, 1.0, z), (x0, 1.0, z)], down, material)

        # two halves of one opening, a wall, and an opening apart from them
        bsp = Opening([panel(0.0, 1.0), panel(1.0, 2.0), panel(2.0, 3.0, 0), panel(5.0, 6.0)],
                      lambda p: NONE if p[2] >= 4 else 0 if p[0] < 1 else 1 if p[0] < 4 else 2)
        windows = sky.find_windows(bsp, [7, 3, -1])
        self.assertEqual(len(windows), 2)
        plane, corners, clusters = windows[0]
        self.assertEqual(plane, (0.0, 0.0, -1.0, -4.0))
        self.assertEqual(set(corners), {(0.0, 0.0, 4.0), (2.0, 0.0, 4.0), (2.0, 1.0, 4.0), (0.0, 1.0, 4.0)})
        self.assertEqual(clusters, [3, 7])
        # (no cluster found: the renderer always looks at it)
        self.assertEqual(windows[1][2], [])

    def test_bent_openings_stay_apart(self):
        s = math.sqrt(0.5)
        flat = ([(0.0, 0.0, 4.0), (1.0, 0.0, 4.0), (1.0, 1.0, 4.0), (0.0, 1.0, 4.0)], (0.0, 0.0, -1.0), -1)
        bent = ([(1.0, 0.0, 4.0), (2.0, 0.0, 3.0), (2.0, 1.0, 3.0), (1.0, 1.0, 4.0)], (-s, 0.0, -s), -1)
        self.assertEqual(len(sky.find_windows(Opening([flat, bent], lambda p: 0), [0])), 2)

    def test_gathered(self):
        # a strip of openings, each turned 10 degrees from the one before:
        # as many in one as go no farther than GATHER_BENT before its plane
        rows = [(0.0, 0.0)]
        for i in range(8):
            turn = math.radians(10 * i)
            rows.append((rows[-1][0] + 2 * math.cos(turn), rows[-1][1] - 2 * math.sin(turn)))
        strip = []
        for i, ((x0, z0), (x1, z1)) in enumerate(zip(rows, rows[1:])):
            normal = (-math.sin(math.radians(10 * i)), 0.0, -math.cos(math.radians(10 * i)))
            shape = [(x0, 0.0, z0), (x1, 0.0, z1), (x1, 3.0, z1), (x0, 3.0, z0)]
            strip.append((normal + (sky.dot(normal, shape[0]),), shape, [i, 40]))
        apart = ((0.0, 0.0, -1.0, 0.0), [(0.0, 5.0, 0.0), (1.0, 5.0, 0.0), (1.0, 6.0, 0.0)], [3])
        # (it touches the strip's first in one corner)
        corner = ((0.0, 0.0, -1.0, 0.0), [(0.0, 0.0, 0.0), (-1.0, 0.0, 0.0), (0.0, -1.0, 0.0)], [3])
        windows = sky.gather(strip + [apart, corner])
        self.assertIn(apart, windows)
        self.assertIn(corner, windows)
        gathered = [w for w in windows if w not in (apart, corner)]
        self.assertTrue(1 < len(gathered) < 5)
        for plane, corners, clusters in gathered:
            far = [sky.dot(plane, p) - plane[3] for p in corners]
            self.assertAlmostEqual(min(far), 0.0)
            self.assertLessEqual(max(far), sky.GATHER_BENT)
            self.assertEqual(len(set(corners)), len(corners))
            # (all of each of its openings, and their clusters)
            own = [w for w in strip if set(w[1]) <= set(corners)]
            self.assertEqual(clusters, sorted({c for w in own for c in w[2]}))
            self.assertEqual(set(corners), {p for w in own for p in w[1]})
        self.assertEqual(sum(len(c) // 2 - 1 for _, c, _ in gathered), len(strip))
        # (no clusters: always looked at, and so is what it is gathered into)
        lone = sky.gather([strip[0], strip[1][:2] + ([],)])
        self.assertEqual([w[2] for w in lone], [[]])

    def test_outline(self):
        points = [(x, y, 2.0) for x in (0.0, 1.0, 2.0) for y in (0.0, 1.0, 2.0)]
        shape = sky.outline(points, (0.0, 0.0, 1.0))
        self.assertEqual(set(shape), {(0.0, 0.0, 2.0), (2.0, 0.0, 2.0), (2.0, 2.0, 2.0), (0.0, 2.0, 2.0)})
        # (in order round it: each next corner on one side)
        turns = [sky.cross(tuple(b[k] - a[k] for k in range(3)), tuple(c[k] - b[k] for k in range(3)))[2]
                 for a, b, c in zip(shape, shape[1:] + shape[:1], shape[2:] + shape[:2])]
        self.assertTrue(all(t > 0 for t in turns) or all(t < 0 for t in turns))


class LayerTests(unittest.TestCase):
    def test_colour_in_a_direction(self):
        img = picture(2, 1, lambda x, y: (255, 0, 0, 255) if x == 0 else (0, 0, 255, 128))
        part, _ = quad(0, 0, 0.5, img)
        # (a quarter across: the first texel's middle; the middle: half way)
        side = sky.unit(sky.cross((1, 0, 0), (0, 0, 1)))
        at = part.at(sky.unit(tuple(m - 0.25 * a for m, a in zip((1, 0, 0), side))))
        self.assertTrue(all(abs(a - b) < 1e-6 for a, b in zip(at, (1, 0, 0, 1))))
        middle = part.at((1.0, 0.0, 0.0))
        self.assertAlmostEqual(middle[0], 0.5)
        self.assertAlmostEqual(middle[2], 0.5)
        self.assertIsNone(part.at((-1.0, 0.0, 0.0)))
        self.assertIsNone(part.at((0.0, 0.0, 1.0)))


if __name__ == "__main__":
    unittest.main()
