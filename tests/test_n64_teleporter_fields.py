"""The teleporters' fields cut to their frames' openings, without retail data."""
import unittest
from unittest import mock

from tools.n64 import teleporter_fields as fields
from tools.n64.models import ModelConverter

# Halo's sheet: five upright lines, 1.2 high; (x, y) of each
LINES = ((0.15, -0.457), (0.044, -0.323), (0.0, 0.0), (0.044, 0.323), (0.15, 0.457))
HEIGHT = 1.202


def sheet():
    points = [(x, y, z) for x, y in LINES for z in (0.0, HEIGHT)]
    triangles = [t for i in range(0, 8, 2) for t in ((i, i + 2, i + 1), (i + 1, i + 2, i + 3))]
    return points, triangles


def across(y):
    """how far the whole sheet is bent at a place across it"""
    for (x0, y0), (x1, y1) in zip(LINES, LINES[1:]):
        if y0 <= y <= y1:
            return x0 + (x1 - x0) * (y - y0) / (y1 - y0)


def moved(points, shares):
    return [p if s is None else tuple(sum(points[i][k] * share for i, share in s) for k in range(3))
            for p, s in zip(points, shares)]


def area(points, triangles):
    total = 0
    for a, b, c in triangles:
        u, v = ([points[q][k] - points[a][k] for k in (1, 2)] for q in (b, c))
        total += abs(u[0] * v[1] - u[1] * v[0]) / 2
    return total


class FieldTests(unittest.TestCase):
    def opening(self, *box):
        points, triangles = sheet()
        return fields.Sheet(points, triangles).opening(lambda p: box[0] <= p[1] <= box[2] and box[1] <= p[2] <= box[3])

    def test_the_opening_is_found_to_a_step(self):
        box = (-0.36, 0.0, 0.35, 0.94)
        for found, true in zip(self.opening(*box), box):
            self.assertAlmostEqual(found, true, delta=fields.FIELD_STEP)

    def test_what_comes_out_behind_the_stone_is_no_opening(self):
        # (Sidewinder: open to 0.94, the lintel, and open again over 1.18)
        points, triangles = sheet()
        found = fields.Sheet(points, triangles).opening(lambda p: abs(p[1]) < 0.36 and not 0.94 < p[2] < 1.18)
        self.assertLess(found[3], 0.94 + fields.FIELD_STEP)

    def test_a_field_whose_middle_is_in_stone_has_none(self):
        self.assertIsNone(self.opening(-0.36, 0.0, -0.1, 0.94))

    def bounds(self, points, triangles, *places):
        """teleporter_fields.opening of a model that stands at the places, in a
        level that is open from y -0.36 to 0.36 and up to 0.94"""
        class Solid:
            def test_point(self, p):
                return 0 if abs(p[1]) < 0.36 and 0.0 < p[2] < 0.94 else -1
        axes = (1, 0, 0), (0, 1, 0), (0, 0, 1)
        with mock.patch.object(fields, "placements", lambda *_: [(p, *axes) for p in places]), \
                mock.patch.object(fields, "read_solid", lambda _: Solid()):
            return fields.opening(None, None, 0, points, triangles)

    def test_the_bounds_hold_every_frame_s_opening(self):
        found = self.bounds(*sheet(), (0, 0, 0), (0, 0.05, -0.1))
        for value, true in zip(found, (-0.41, 0.0, 0.36, 1.04)):
            margin = fields.FIELD_MARGIN if true > 0 else -fields.FIELD_MARGIN
            self.assertAlmostEqual(value, true + margin, delta=fields.FIELD_STEP)
        self.assertIsNone(self.bounds(*sheet()))
        self.assertIsNone(self.bounds(*sheet(), (0, 0, 0), (5, 5, 0)))

    def test_a_disc_that_lies_flat_stays_whole(self):
        # (a teleporter's exit: its plate has the field's shader too)
        disc = [(0.2, 0.0, 0.015), (0.1, 0.17, 0.015), (-0.1, 0.17, 0.015), (-0.2, 0.0, 0.015)]
        for lift in (0.0, 0.03):
            points = [(x, y, z + lift * x) for x, y, z in disc]
            self.assertIsNone(self.bounds(points, [(0, 1, 2), (0, 2, 3)], (0, 0, 0)))

    def test_the_cut_sheet_ends_at_the_bounds_and_lies_in_the_whole_one(self):
        points, triangles = sheet()
        for bounds in ((-0.39, -0.03, 0.4, 0.97), (-0.2, -0.03, 0.25, 0.97), (-0.47, -0.03, 0.4, 1.24)):
            with self.subTest(bounds=bounds):
                shares, left = fields.cut(points, triangles, bounds)
                new = moved(points, shares)
                used = [new[i] for t in left for i in t]
                least, most = ([side(p[k] for p in used) for k in (1, 2)] for side in (min, max))
                whole = (-0.457, 0.0), (0.457, HEIGHT)
                for k in (0, 1):
                    self.assertAlmostEqual(least[k], max(bounds[k], whole[0][k]))
                    self.assertAlmostEqual(most[k], min(bounds[2 + k], whole[1][k]))
                for x, y, _ in used:
                    self.assertAlmostEqual(x, across(y))
                self.assertAlmostEqual(area(new, left), (most[0] - least[0]) * (most[1] - least[1]))
                self.assertLessEqual(len(left), len(triangles))

    def test_the_texture_stays_where_it_is(self):
        """ModelConverter.cut_field: a texture that is laid evenly on the sheet
        (u = 3y + 1, v = 2 - z) is laid so on the cut one, to its new edges"""
        points, triangles = sheet()
        vertices = [(0, (0.0, 0.0, 1.0), (3 * y + 1, 2 - z), None, None) for _, y, z in points]
        converter = mock.Mock(spec=["map", "defs", "current_tag"])
        with mock.patch("tools.n64.models.teleporter_fields.opening", return_value=(-0.39, -0.03, 0.4, 0.97)):
            new, left = ModelConverter.cut_field(converter, vertices, points, triangles)
        used = [new[i][2] for i in sorted({i for t in left for i in t})]
        for found, true in ((min(u for u, _ in used), -0.17), (max(u for u, _ in used), 2.2),
                            (min(v for _, v in used), 1.03), (max(v for _, v in used), 2.0)):
            self.assertAlmostEqual(found, true)

    def test_a_corner_that_stays_keeps_its_own_data(self):
        points, triangles = sheet()
        shares, _ = fields.cut(points, triangles, (-0.39, -0.03, 0.4, 0.97))
        stay = [i for i, s in enumerate(shares) if s is None]
        self.assertEqual(stay, [i for i, p in enumerate(points) if -0.39 <= p[1] <= 0.4 and p[2] <= 0.97])


if __name__ == "__main__":
    unittest.main()
