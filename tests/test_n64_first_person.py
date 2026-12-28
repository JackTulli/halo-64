"""The first-person models' simplifier on made-up models, without retail data."""
import math
import struct
import types
import unittest
from unittest import mock
from tools.n64 import dither, first_person as fp, models

IDENTITY = (1.0, (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (0.0, 0.0, 0.0))
AROUND, ALONG = 24, 24


def finger():
    """a closed tube of two bones along x, 0.2 long, its joint in the middle,
    with a dot of a strong colour on its side: (vertices, triangles, solid,
    marks)"""
    vertices, triangles, marks = [], [], []

    def corner(i, j):
        x, a = 0.2 * i / ALONG, 2.0 * math.pi * j / AROUND
        normal = (0.0, math.cos(a), math.sin(a))
        return int(2 * i > ALONG), (x, 0.02 * normal[1], 0.02 * normal[2]), (i / ALONG, j / AROUND), 1.0, normal

    for i in range(ALONG + 1):
        vertices += [corner(i, j) for j in range(AROUND + 1)]
    for i in range(ALONG):
        for j in range(AROUND):
            a, b = i * (AROUND + 1) + j, (i + 1) * (AROUND + 1) + j
            for tri in ((a, a + 1, b), (b, a + 1, b + 1)):
                triangles.append(tri)
                marks.append((float(i == 5 and j in (1, 2)), 0.0))
    for i, turn in ((0, 1), (ALONG, -1)):
        middle = len(vertices)
        vertices.append((int(i > 0), (0.2 * i / ALONG, 0.0, 0.0), (0.5, 0.5), 1.0, (-float(turn), 0.0, 0.0)))
        for j in range(AROUND):
            a = i * (AROUND + 1) + j
            triangles.append((middle, a + 1, a) if turn > 0 else (middle, a, a + 1))
            marks.append((0.0, 0.0))
    return vertices, triangles, True, marks


def pose(bend):
    """the tube before the eye across the view, its second bone bent"""
    first = (0.0, -1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.4, -0.1, 0.0)
    c, s = math.cos(bend), math.sin(bend)
    joint = (c, -s, 0.0, s, c, 0.0, 0.0, 0.0, 1.0, 0.1 - 0.1 * c, -0.1 * s, 0.0)
    return [first, fp.matrix_product(first, joint)]


POSES = [pose(b) for b in (0.0, 0.3, 0.6, 0.9, 1.2)]


def shown(vertices, triangles, matrices):
    """pixels the model covers"""
    places = [fp.matrix_point(matrices[v[0]], v[1]) for v in vertices]
    return sum(fp.shown_pixels(places, triangles, [False] * len(triangles), [True] * len(triangles)).values())


def simplified(most, least=0, error=0.0):
    shape = fp.Shape([finger()], [False], POSES, [IDENTITY, IDENTITY])
    return shape.simplify(most, least, error).parts(1)[0]


class FirstPersonTests(unittest.TestCase):
    def test_reaches_the_number_across_a_joint_and_keeps_the_outline(self):
        vertices, triangles, _, _ = finger()
        less, fewer = simplified(160)
        self.assertLessEqual(len(fewer), 160)
        for matrices in POSES:
            whole, now = shown(vertices, triangles, matrices), shown(less, fewer, matrices)
            self.assertGreater(now, 0.95 * whole)
            self.assertLess(now, 1.05 * whole)

    def test_stays_closed(self):
        less, fewer = simplified(160)
        place = [(v[0],) + tuple(round(c, 6) for c in v[1]) for v in less]
        edges = {}
        for a, b, c in fewer:
            for p, q in ((a, b), (b, c), (c, a)):
                edges[place[p], place[q]] = edges.get((place[p], place[q]), 0) + 1
        self.assertTrue(all(n == 1 and edges.get((q, p)) == 1 for (p, q), n in edges.items()))

    def test_a_small_strong_spot_stays_as_it_is(self):
        vertices, triangles, _, marks = finger()
        spot = {vertices[i][:2] for t, m in zip(triangles, marks) if m[0] for i in t}
        less, _ = simplified(160)
        self.assertEqual(len(spot), 6)
        self.assertLessEqual(spot, {v[:2] for v in less})

    def test_the_error_stops_it(self):
        none, some = simplified(2000, 0, 0.0)[1], simplified(2000, 0, 1.0)[1]
        self.assertGreater(len(none), len(some))
        self.assertGreater(len(some), 60)

    def test_same_again(self):
        self.assertEqual(simplified(200), simplified(200))

    def test_what_is_held_stays_as_it_is(self):
        vertices, triangles, _, _ = finger()
        held = {vertices[i][:2] for t in triangles[300:304] for i in t}
        whole = fp.Shape([finger()], [False], POSES, [IDENTITY, IDENTITY])
        shape = whole.copy()
        shape.hold(held)
        less, fewer = shape.simplify(160, 0, 0.0).parts(1)[0]
        self.assertLessEqual(held, {v[:2] for v in less})
        self.assertLessEqual(len(fewer), 160)
        # (the one it is a copy of holds nothing)
        self.assertEqual(whole.copy().simplify(160, 0, 0.0).parts(1)[0], simplified(160))
        self.assertFalse(held <= {v[:2] for v in simplified(160)[0]})

    def test_shown_pixels_hides_what_is_behind(self):
        near = [(1.0, 0.2, -0.2), (1.0, -0.2, -0.2), (1.0, 0.0, 0.2)]
        far = [(2.0 * x, 2.0 * y, 2.0 * z) for x, y, z in near]
        triangles = [(0, 1, 2), (3, 4, 5)]
        for turned in (False, True):
            tris = [t[::-1] for t in triangles] if turned else triangles
            seen = fp.shown_pixels(near + far, tris, [True, True], [True, True])
            self.assertEqual(set(seen), {0})
        one = [len(fp.shown_pixels(near, [t], [False], [True])) for t in ((0, 1, 2), (2, 1, 0))]
        self.assertEqual(sorted(one), [0, 1])

    def test_matrix_inverse(self):
        m = fp.matrix_product(POSES[2][1], (0.0, 2.0, 0.0, -2.0, 0.0, 0.0, 0.0, 0.0, 2.0, 1.0, 2.0, 3.0))
        for a, b in zip(fp.matrix_product(m, fp.matrix_inverse(m)), (1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)):
            self.assertAlmostEqual(a, b)

    def test_packed_places_every_triangle_once(self):
        boxes = [(x, y, x + 9.5, y + 7.25) for x in range(0, 120, 15) for y in range(0, 120, 30)]
        corners = [(3 * i, 3 * i + 1, 3 * i + 2) for i in range(len(boxes))]
        for shapes in (((64, 64),), ((128, 64), (64, 128))):
            textures = fp.packed(boxes, corners, shapes)
            self.assertEqual(sorted(i for _, _, pieces in textures for m, _, _ in pieces for i in m),
                             list(range(len(boxes))))
            for width, height, pieces in textures:
                self.assertTrue(any(width <= w and height <= h for w, h in shapes))
                taken = set()
                for members, (x0, y0, x1, y1), (x, y) in pieces:
                    self.assertTrue(x + x1 - x0 <= width and y + y1 - y0 <= height)
                    texels = {(x + i, y + j) for i in range(x1 - x0) for j in range(y1 - y0)}
                    self.assertFalse(taken & texels)
                    taken |= texels
                    for i in members:
                        a, b, c, d = boxes[i]
                        self.assertTrue(x0 <= a and y0 <= b and c <= x1 and d <= y1)

    def test_packed_keeps_the_filter_texels_of_a_wide_piece(self):
        (_, _, [(_, (x0, _, x1, _), _)]), = fp.packed([(0.9, 0.9, 62.8, 3.8)], [(0, 1, 2)], ((64, 64),))
        self.assertTrue(x0 <= 0 and x1 >= 64 and x1 - x0 <= 64)

    def test_what_hides_nothing_takes_no_pixels(self):
        near = [(1.0, 0.2, -0.2), (1.0, -0.2, -0.2), (1.0, 0.0, 0.2)]
        places = near + [(2.0 * x, 2.0 * y, 2.0 * z) for x, y, z in near]
        for hides in ([True, True], [False, True], [True, False]):
            seen = fp.shown_pixels(places, [(0, 1, 2), (3, 4, 5)], [True, True], hides)
            self.assertEqual(set(seen), {0, 1} if hides[1] and not hides[0] else {0})

    def test_backing_is_what_lies_along_a_panel(self):
        def square(x, z=0.0):
            return [(x, -1.0, z - 1.0), (x, 1.0, z - 1.0), (x, 1.0, z + 1.0), (x, -1.0, z + 1.0)]

        small = [(a, b / 2, c / 2) for a, b, c in square(1.0)]
        upright = [(1.0, 0.0, 0.0), (2.0, 0.0, 0.0), (2.0, 0.5, 0.0)]
        places = small + square(1.0001) + square(1.1) + square(1.0001, 5.0) + upright
        under = [(k + 0, k + 1, k + 2) for k in (4, 8, 12)] + [(k + 0, k + 2, k + 3) for k in (4, 8, 12)] + [(16, 17, 18)]
        self.assertEqual(fp.backing(places, [(0, 1, 2), (0, 2, 3)], under), [0, 3])
        self.assertEqual(fp.backing(places, under[:1], [(0, 1, 2)]), [0])

    def test_a_triangle_around_the_eye(self):
        still = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0)
        places = [(-0.1, -0.1, 0.0), (0.1, -0.1, 0.0), (0.0, 0.2, 0.0)]
        part = [(0, p, (0.0, 0.0), 1.0, p) for p in places], [(0, 1, 2)], True, [(0.0, 0.0)]
        self.assertEqual(fp.Shape([part], [True], [[still]], [IDENTITY]).count, 1)

    def test_no_worse_finds_a_number_or_takes_the_other_way(self):
        def made(open_at, size_at=lambda n: 10 * n, batches=5):
            tried = []

            def measure(n):
                tried.append(n)
                return [open_at(n)], size_at(n), batches
            return measure, tried

        def left(n):
            return 100000.0 / n

        # clearly better at once; more until it is; fewer until it fits
        self.assertEqual(fp.no_worse(made(left)[0], ([500.0], 9000, 5), 400), 400)
        self.assertEqual(fp.no_worse(made(left)[0], ([250.0], 9000, 5), 400), 506)
        self.assertEqual(fp.no_worse(made(left)[0], ([500.0], 3800, 5), 400), 355)
        # between the two: the best that fits, though not by much
        most = fp.no_worse(made(left)[0], ([240.0], 4400, 5), 400)
        self.assertTrue(left(most) <= 240.0 and 10 * most <= 4400)
        # worse in the holes, the bytes or the batches whatever the number
        for before in (([90.0], 4400, 5), ([240.0], 3000, 5), ([500.0], 9000, 3)):
            measure, tried = made(left)
            self.assertEqual(fp.no_worse(measure, before, 400), 0)
            self.assertLessEqual(len(tried), fp.TRIES)
        # worse with one weapon, or on one screen, is worse
        self.assertEqual(fp.no_worse(lambda n: ([left(n), 10.0], 10 * n, 5), ([500.0, 9.0], 9000, 5), 400), 0)
        # (the same model for another number: no more tries)
        measure, tried = made(lambda n: 100.0, lambda n: 10)
        self.assertEqual(fp.no_worse(measure, ([110.0], 20, 5), 400), 400)
        self.assertEqual(tried, [400, 450])
        # (one batch more, or an eighth, is not worse)
        self.assertEqual(fp.no_worse(made(left)[0], ([500.0], 9000, 4), 400), 400)

    def test_covered_pixels_show_a_hole(self):
        def outline(vertices, triangles):
            return [fp.covered([([vertices[i][:2] for i in t], False) for t in triangles], pose) for pose in POSES[:3]]

        def ring(first, last):
            return [t for k, t in enumerate(triangles) if first <= k // (2 * AROUND) <= last]

        vertices, triangles, _, _ = finger()
        whole = outline(vertices, triangles)
        area, wide = fp.open_pixels(whole[2:], [[0] * len(whole[2])])
        self.assertAlmostEqual(area / shown(vertices, triangles, POSES[2]), 1.0, delta=0.05)
        self.assertEqual(area, wide)
        cut = outline(vertices, ring(0, 7) + ring(9, 99))
        self.assertGreater(fp.open_pixels(whole, cut)[0], 10)
        self.assertEqual(fp.open_pixels(cut, whole), [0, 0])
        # a hole that the other model hides is none
        self.assertEqual(fp.open_pixels(whole, fp.together(cut, outline(vertices, ring(8, 8)))), [0, 0])
        # at the side of a wide screen: not on a 4:3 one
        row = [[1 << 5]]
        self.assertEqual([n > 0 for n in fp.open_pixels(row, [[0]])], [False, True])

    def test_gaps_are_closed_round(self):
        def rows(*squares):
            return fp.covered([t for s in squares for t in s], [EYE], fp.SCREEN)
        whole = rows(square(-0.3, -0.3, 0.6))
        # (a frame around 0.2 x 0.2; its right side open; that at the screen's
        # own right side: 0.7 on a 4:3 screen, y to the left)
        up, down, left, right = ([(corners, True, False) for corners in (
            [(0, (1.0, x, y)) for x, y in ((x0, y0), (x1, y0), (x1, y1))],
            [(0, (1.0, x, y)) for x, y in ((x0, y0), (x1, y1), (x0, y1))])]
            for x0, x1, y0, y1 in ((-0.3, 0.3, 0.1, 0.3), (-0.3, 0.3, -0.3, -0.1), (0.1, 0.3, -0.3, 0.3),
                                   (-0.3, -0.1, -0.3, 0.3)))
        size = (0.2 * fp.SCREEN) ** 2
        for number, *_ in fp.gaps(whole, rows(up, down, left, right)):
            self.assertAlmostEqual(number, size, delta=0.05 * size)
        self.assertEqual([number for number, _ in fp.gaps(whole, rows(up, down, left))], [0] * 4)

        def aside(triangles):
            return [([(n, (x, y - 0.55, z)) for n, (x, y, z) in corners], *seen) for corners, *seen in triangles]
        numbers = [number for number, _ in fp.gaps(rows(aside(square(-0.3, -0.3, 0.6))),
                                                   rows(aside(up), aside(down), aside(left)))]
        self.assertEqual([number > 0 for number in numbers], [False, True, False, False])

    def test_gap_corners_are_the_nearest(self):
        near, far = square(0.0, 0.0), square(-0.2, -0.2, 0.6, away=2.0)
        gap = fp.covered(near, [EYE], fp.SCREEN)
        self.assertEqual(fp.gap_corners(gap, far + near, [EYE]), {c for corners, *_ in near for c in corners})

    def test_a_light_shows_where_nothing_is_before_it(self):
        light, cover = square(0.0, 0.0, away=1.5, glows=True), square(-0.1, -0.1, 0.4)
        rows = fp.covered(light, [EYE], fp.SCREEN)
        for order in (1, -1):
            self.assertFalse(any(fp.lights((light + cover)[::order], [EYE])))
            # (a cover behind it, and one it lies on; one close before it)
            for away, seen in (2.0, rows), (1.4995, rows), (1.495, [0] * len(rows)):
                self.assertEqual(fp.lights((light + square(-0.1, -0.1, 0.4, away))[::order], [EYE]), seen)
        # (half of the cover gone: that much of the light, unless the original
        # has it there or close by)
        whole, none = fp.covered(cover, [EYE], fp.SCREEN), [0] * len(rows)
        shown = fp.lights(light + cover[:1], [EYE])
        size = (0.2 * fp.SCREEN) ** 2 / 2
        self.assertAlmostEqual(fp.light_spot(whole, none, shown)[0], size, delta=0.05 * size)
        self.assertEqual(fp.light_spot(whole, [row << 1 for row in shown], shown)[0], 0)
        self.assertEqual(fp.light_spot(none, none, shown)[0], 0)

    def test_a_lump_is_thick(self):
        def rows(*squares):
            return fp.covered([t for s in squares for t in s], [EYE], fp.SCREEN)
        whole = rows(square(0.0, 0.0), square(0.4, 0.0))
        pixels, piece = fp.lump(whole, rows(square(0.0, 0.0)))
        self.assertEqual(piece, rows(square(0.4, 0.0)))
        self.assertEqual(pixels, sum(bin(row).count("1") for row in piece))
        thin = (fp.LUMP_THICK - 2) / fp.SCREEN
        self.assertEqual(fp.lump(whole, rows(square(0.0, thin), square(0.4, 0.0)))[0], 0)

    def test_outline_poses_are_a_maps_own(self):
        class Graph:
            def __init__(self, xmap, tag, defs):
                self.names, self.map = ["a"], xmap

            def seen(self):
                return [(0, f) for f in range(16)]

            def pose(self, animation, frame):
                return self.map.name, frame

        graph = types.SimpleNamespace(index=3)
        with mock.patch.object(fp, "AnimationGraph", Graph):
            for name in "one", "two", "three":  # (each may get the freed one's address)
                xmap = type("Map", (), {})()
                xmap.name = name
                self.assertEqual(fp.outline_poses(xmap, None, graph), ({"a": 0}, [(name, 4), (name, 12)]))
                del xmap
        self.assertEqual(len(fp.OUTLINE_POSES), 0)

    def test_batch_order_keeps_every_triangle(self):
        triangles = [(i, i + 1, i + 2) for i in range(0, 90, 2)]
        order = fp.batch_order([i // 30 for i in range(100)], triangles, 40)
        self.assertEqual(sorted(order), triangles)

    def test_fitted_palette_keeps_a_small_light(self):
        counts = {(v, v, v): 100 for v in range(0, 250, 4)}
        counts[200, 120, 40] = 40
        palette = dither.fitted_palette(counts, 16)
        self.assertLessEqual(len(palette), 16)
        self.assertLess(min(sum((p - q) ** 2 for p, q in zip(c, (200, 120, 40))) for c in palette), 300)


EYE = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0)


def square(x, y, size=0.2, away=1.0, glows=False):
    """two triangles before the eye, so far `away`, that cover a square of the
    view (corner: the least y and z), as made_triangles gives them"""
    a, b, c, d = ((0, (away, away * (x + i * size), away * (y + j * size))) for i, j in ((0, 0), (1, 0), (1, 1), (0, 1)))
    return [([a, b, c], True, glows), ([a, c, d], True, glows)]


class TrialConverter(models.ModelConverter):
    """a converter of made-up first-person models: by tag index, its regions
    of geometries, its source triangles and, by number of triangles, each
    geometry's (triangles, batches, bytes of data)"""
    first_person_budget, first_person_texture_scale = 100, 1.0

    def __init__(self, made, hands):
        self.map, self.defs = types.SimpleNamespace, None
        self.textures = types.SimpleNamespace(textures=[], map_name="")
        self.of, self.hands = made, {hands}
        graph = types.SimpleNamespace(index=0)
        self.first_person_graphs = {index: [graph] for index in made}
        self.held = {}

    def trial(self, sprites):
        return self

    def first_person_setup(self, tag):
        return ()

    def hands_most(self, tag):
        return 100

    def geometry_sources(self, tag):
        return self.of[tag.index][0]

    def first_person_source(self, tag, setup, drawn):
        return ["a"], self.of[tag.index][1]

    def convert_geometry(self, tag, gi, setup, most, least, batches, vertex_data, index_data):
        triangles, count, size = self.of[tag.index][2](gi, most)
        at = len(index_data)
        for i, (corners, two_sided, glows) in enumerate(triangles):
            pair = len(vertex_data) // 32
            places = [[round(c * models.MODEL_SCALE) for c in place] for _, place in (*corners, corners[0])]
            for k in 0, 2:
                vertex_data += struct.pack(">3h2x3h18x", *places[k], *places[k + 1])
            index_data += bytes((0, 1, 2))
            flags = (models.MATERIAL_TWO_SIDED if two_sided else 0) | (models.MATERIAL_GLOW if glows else 0)
            batches.append((-1, flags, [(0, 0, 4, pair)], 1, at + 3 * i))
        batches += [(-1, 0, [], 0, len(index_data))] * (count - len(triangles))
        vertex_data += bytes(size)

    def first_person_shown(self, tag, gi, setup, most):
        return self.of[tag.index][2](gi, most)[0]

    def choices(self, custom=True):
        tags = [types.SimpleNamespace(index=index, name=str(index)) for index in self.of]
        poses = {"a": 0}, [[EYE]]
        with mock.patch.object(fp, "outline_poses", lambda *a: poses), \
                mock.patch.object(fp, "idle_poses", lambda *a: poses):
            return self.first_person_choices(tags) if custom else self.first_person_checked(tags)


class ChoiceTests(unittest.TestCase):
    WEAPON, HANDS = 1, 2

    def choices(self, hands_size, weapon=square(0.0, 0.0)):
        """a weapon whose old way also covers a hole of the old hands: the
        new one of its own shape leaves that open, unless the new hands (of
        this many bytes more, the old 160) fill it"""
        hole = square(-0.4, 0.0)
        return TrialConverter({
            self.WEAPON: ([[0]], weapon, lambda gi, most: (weapon if most else weapon + hole, 4, 0)),
            self.HANDS: ([[0]], square(0.3, 0.0) + hole,
                         lambda gi, most: (square(0.3, 0.0) + (hole if most else []), 4, hands_size if most else 160)),
        }, self.HANDS).choices()

    def test_a_weapon_goes_back_with_the_hands(self):
        self.assertEqual(self.choices(0), {self.WEAPON: 100, self.HANDS: 100})
        # (hands too large at every number: the weapon as before hides the
        # hole again)
        self.assertEqual(self.choices(9999), {self.WEAPON: 0, self.HANDS: 0})

    def test_the_batches_commands_are_memory(self):
        # (one batch more, its data smaller by less than its commands)
        def made(data):
            return TrialConverter({self.WEAPON: ([[0]], square(0.0, 0.0), lambda gi, most: (
                square(0.0, 0.0), 3 if most else 2, 0 if most else data))}, self.HANDS).choices()
        self.assertEqual(made(models.BATCH_BYTES - 32), {self.WEAPON: 0})
        self.assertEqual(made(models.BATCH_BYTES), {self.WEAPON: 100})

    def test_no_more_memory_where_textures_are_smaller(self):
        # (simplified whole: one model needs more, one the same, one less)
        def model(size):
            return [[0]], square(0.0, 0.0), lambda gi, most: (square(0.0, 0.0), 2, 320 if most == 0 else size)
        converter = TrialConverter({1: model(352), 2: model(320), 3: model(64)}, 3)
        for scale, chosen in (1.0, {1: None, 2: None}), (0.5, {1: 0, 2: None, 3: None}):
            converter.first_person_texture_scale = scale
            self.assertEqual(converter.choices(custom=False), chosen)

    def test_a_gap_is_closed_by_what_covers_it(self):
        # (a weapon of nine squares, the middle one lost unless its corners are
        # held -- where that is of use -- or made part by part, which leaves
        # as much open at the outline)
        middle = square(0.0, 0.0)
        around = [t for x in (-0.2, 0.0, 0.2) for y in (-0.2, 0.0, 0.2) if x or y for t in square(x, y)]

        def made(helps, old=middle):
            def model(gi, most):
                held = helps and set(middle[0][0]) <= set(converter.held.get(self.WEAPON, ()))
                return (around[2:] + old, 20, 512) if most == 0 else (around + (middle if held else []), 20, 0)
            converter = TrialConverter({self.WEAPON: ([[0]], around + middle, model)}, self.HANDS)
            return converter
        corners = {corner for triangle in middle for corner in triangle[0]}
        for custom, most in (False, None), (True, 100):
            converter = made(True)
            self.assertEqual(converter.choices(custom), {self.WEAPON: most})
            self.assertEqual(set(converter.held[self.WEAPON]), corners)
            self.assertEqual(made(False).choices(custom), {self.WEAPON: 0})
        # (no larger than part by part: as it is)
        converter = made(True, old=[])
        self.assertEqual(converter.choices(False), {self.WEAPON: None})
        self.assertFalse(converter.held[self.WEAPON])

    def test_a_light_and_a_lost_piece_are_gaps_too(self):
        # (a cover before a light, and a piece aside from the rest: lost
        # unless held; part by part both stay, or are lost as well)
        cover, light, piece = square(0.0, 0.0), square(0.05, 0.05, 0.1, 1.5, True), square(0.4, 0.0)
        back = square(-0.1, -0.1, 0.4, 2.0)
        for part, rest in (cover, back + light + piece), (piece, back + light + cover):
            corners = {corner for triangle in part for corner in triangle[0]}
            for old, most, holds in (rest + part, None, corners), (rest, None, set()):
                def model(gi, most):
                    held = corners <= set(converter.held.get(self.WEAPON, ()))
                    return (old if most == 0 else rest + (part if held else [])), 20, 0
                converter = TrialConverter({self.WEAPON: ([[0]], rest + part, model)}, self.HANDS)
                self.assertEqual(converter.choices(False), {self.WEAPON: most})
                self.assertEqual(set(converter.held[self.WEAPON]), holds)

    def test_a_gap_may_close_at_the_last_try(self):
        # (each time it is made again with more held; the last time closes it)
        def model(tries):
            made = []
            converter = TrialConverter({self.WEAPON: ([[0]], square(0.0, 0.0), lambda gi, most: ([], 1, 0))}, self.HANDS)
            tried = models.TriedModel(converter, types.SimpleNamespace(index=self.WEAPON, name=""))

            def again():
                made.append(len(made))
            with mock.patch.object(tried, "larger_gaps", lambda: {(0, (len(made), 0, 0))} if len(made) < tries else ()):
                tried.close_gaps(again)
            return tried.most, len(converter.held[self.WEAPON])
        self.assertEqual(model(fp.GAP_TRIES), (None, fp.GAP_TRIES))
        self.assertEqual(model(fp.GAP_TRIES + 1), (0, fp.GAP_TRIES))

    def test_the_places_looked_at_are_the_packed_ones(self):
        converter = models.ModelConverter.__new__(models.ModelConverter)
        vertices = [(0, (0.5004, 0.0, 0.0)), (0, (0.0, 0.33333, 0.0)), (1, (99.0, 0.0, -99.0))]
        with mock.patch.object(converter, "geometry_parts", lambda *a: [], create=True), \
                mock.patch.object(converter, "simplified_first_person", create=True, new=lambda *a: (
                    [(None, None, 0, models.MATERIAL_TWO_SIDED, None)], [False], [(vertices, [(0, 1, 2)])])):
            (corners, both, glows), = converter.first_person_shown(None, 0, (), None)
        self.assertEqual((both, glows), (True, False))
        self.assertEqual(corners, [(0, (512 / 1024, 0.0, 0.0)), (0, (0.0, 341 / 1024, 0.0)),
                                   (1, (32767 / 1024, 0.0, -32.0))])

    def test_a_painted_panel_is_looked_at_split(self):
        # (as texture_windows splits it: each new corner packed too)
        converter = models.ModelConverter.__new__(models.ModelConverter)
        converter.map = None
        vertices = [(0, (1.0, y * 0.1504, z * 0.1504), (y, z), 1.0, (1.0, 0.0, 0.0)) for y, z in ((0, 0), (1, 0), (1, 1))]
        split = list(vertices)
        triangles = models.split_painted_faces(split, [(0, 1, 2)], (256, 128), span=62)
        self.assertGreater(len(triangles), 1)
        for name, count in (models.PAINTED_ATLAS, len(triangles)), ("other", 1):
            plan = types.SimpleNamespace(name=name), "image", None, None, None, None, 256, (), 64
            with mock.patch.object(converter, "geometry_parts", lambda *a: [], create=True), \
                    mock.patch.object(converter, "window_plan", lambda bitmap: plan, create=True), \
                    mock.patch.object(models, "decode", lambda *a: types.SimpleNamespace(size=(512, 256))), \
                    mock.patch.object(converter, "simplified_first_person", create=True, new=lambda *a: (
                        [(None, None, 0, 0, None)], [True], [(vertices, [(0, 1, 2)])])):
                shown = converter.first_person_shown(None, 0, (), None)
            self.assertEqual(len(shown), count)
        self.assertEqual(len(vertices), 3)

    def test_texture_bytes(self):
        textures = [types.SimpleNamespace(width=64, height=64, fmt="CI4"),
                    types.SimpleNamespace(width=64, height=64, fmt="I4"),
                    types.SimpleNamespace(width=32, height=32, fmt="RGBA16")]
        batches = [(0, 0, [], 0, 0), (0, 0, [], 0, 0), (1, 0, [], 0, 0), (2, 0, [], 0, 0), (-1, 0, [], 0, 0)]
        self.assertEqual(models.first_person_bytes(batches, bytes(32), bytes(3), textures),
                         35 + 5 * 768 + 3 * (2048 + 136 + 64) + 32)

    def test_geometries_made_the_same_count_once(self):
        # (two permutations' geometries, the same part by part alone)
        def made(gi, most):
            return square(0.0, 0.0) + (square(0.3, 0.0, 0.01 * gi) if most and gi else []), 4, 0
        converter = TrialConverter({self.WEAPON: ([[0, 1]], square(0.0, 0.0), made)}, self.HANDS)
        model = models.TriedModel(converter, types.SimpleNamespace(index=self.WEAPON, name=""))
        self.assertEqual((model.make(0).batches, model.make(100).batches), (4, 8))
        self.assertEqual(model.make(100).size, 2 * model.make(0).size + 2 * (64 + 3))
        self.assertEqual(converter.choices(), {self.WEAPON: 0})

    def test_only_what_is_drawn_is_seen(self):
        def made(gi, most):
            return square(0.0, 0.0) if gi == 0 else square(0.3, 0.0), 2, 0
        model = models.TriedModel(TrialConverter({self.WEAPON: ([[0, 1]], [], made)}, self.HANDS),
                                  types.SimpleNamespace(index=self.WEAPON, name=""))
        self.assertEqual(len(model.make(0).triangles), 2)


if __name__ == "__main__":
    unittest.main()
