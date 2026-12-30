import contextlib
import io
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from n64 import ways


class FakeLevel:
    """a flat floor at height 0 along x: its surfaces, each up to an x, and
    how much is free over a stretch of it"""

    def __init__(self, ends, low=(0.4, 0.8), free=0.55):
        self.ends = ends
        self.low = low
        self.free = free
        self.walk = [True] * len(ends)
        self.floor = [0] * len(ends)

    def ground(self, x, y, z, down=1.0):
        for surface, end in enumerate(self.ends):
            if x <= end:
                return 0.0, surface
        return None

    def hit(self, a, b):
        if self.low[0] <= a[0] <= self.low[1]:
            return (self.free - a[2]) / (b[2] - a[2]), 0
        return None


class CrouchWays(unittest.TestCase):
    START, END = (0.0, 0.0, 0.0), (1.2, 0.0, 0.0)

    def ways(self, level):
        with mock.patch.dict(ways.CROUCH_WAYS, {"fake": ((self.START, self.END),)}):
            return ways.crouch_ways(level, "fake")

    def test_ground_up_to_the_low_part_s_end(self):
        found = self.ways(FakeLevel([0.3, 0.7, 2.0]))
        self.assertEqual(found, [({0, 1}, self.START, self.END)])

    def test_ground_that_ends_just_before_the_end_is_left_out(self):
        """the end itself is looked at too, not only a place each 0.02 units"""
        with mock.patch.object(self.__class__, "END", (1.25, 0.0, 0.0)):
            self.assertEqual(self.ways(FakeLevel([0.3, 0.7, 1.245])), [])
            self.assertEqual(len(self.ways(FakeLevel([0.3, 0.7, 1.25]))), 1)

    def test_other_map_has_none(self):
        self.assertEqual(ways.crouch_ways(FakeLevel([0.3, 0.7, 2.0]), "another"), [])

    def test_place_that_does_not_fit_is_left_out(self):
        for name, level in (
            ("nothing low", FakeLevel([0.3, 0.7, 2.0], low=(5.0, 6.0))),
            ("too low for a crouched body", FakeLevel([0.3, 0.7, 2.0], free=0.4)),
            ("no ground at its end", FakeLevel([0.3, 0.7])),
        ):
            with self.subTest(name):
                self.assertEqual(self.ways(level), [])
        apart = FakeLevel([0.3, 0.7, 2.0])
        apart.floor[2] = 1
        self.assertEqual(self.ways(apart), [])

    def test_one_surface_all_along_is_left_out(self):
        self.assertEqual(self.ways(FakeLevel([2.0])), [])

    def test_first_surface_that_goes_on_past_it_is_left_out(self):
        level = FakeLevel([0.3, 0.7, 2.0])
        ground = level.ground
        level.ground = lambda x, y, z, down=1.0: (0.0, 0) if x > 0.7 else ground(x, y, z, down)
        self.assertEqual(self.ways(level), [])


class TwoFloors(FakeLevel):
    """two floors, a jump and a drop between them, and two low parts"""

    def __init__(self):
        super().__init__([0.3, 0.7, 2.0, 2.3, 2.7, 4.0, 9.0])
        self.floor = [0, 0, 0, 0, 0, 0, 1]
        self.floors = [[0, 1, 2, 3, 4, 5], [6]]
        self.graphs = {}

    def hit(self, a, b):
        a, b = ((p[0] % 2.0, *p[1:]) for p in (a, b))
        return super().hit(a, b)

    def links(self):
        low, high = (3.9, 0.0, 0.0), (4.5, 0.0, 0.0)
        return [(0, 1, ways.KIND_JUMP, low, high), (1, 0, ways.KIND_DROP, high, low)]

    def area(self, floor):
        return 100.0 - floor


class Build(unittest.TestCase):
    PLACES = (((0.0, 0.0, 0.0), (1.2, 0.0, 0.0)), ((2.05, 0.0, 0.0), (3.25, 0.0, 0.0)))

    def test_crouched_links_come_last_and_their_floors_too(self):
        level = TwoFloors()
        xmap = mock.Mock()
        xmap.name = "fake"
        with mock.patch.dict(ways.CROUCH_WAYS, {"fake": self.PLACES}), mock.patch.multiple(
            ways,
            Level=lambda bsp, pathfinding: level,
            places=lambda *_: {0, 1},
            teleporters=lambda *_: [],
            ladders=lambda _: [],
            thin=lambda links: links,
            ways=lambda _, links, wanted: ([{0: 1.0, 1: 1.0} for _ in links], set(range(len(links)))),
            distances=lambda _, floor, start, points: [1.0] * len(points),
            line_up=lambda *_: (50, 0),
        ):
            data = ways.build(xmap, None, None, bytes(7))
        magic, surfaces, floors, links, slayer = struct.unpack_from(">4sIBBH", data)
        self.assertEqual((magic, surfaces, floors, links), (b"WAYS", 7, 4, 4))
        rows = [struct.unpack_from(">6fH6B", data, 12 + 32 * k) for k in range(links)]
        kinds = [row[9] for row in rows]
        self.assertEqual(kinds[2:], [ways.KIND_CROUCH] * 2)
        self.assertNotIn(ways.KIND_CROUCH, kinds[:2])
        # (their own floors: the last numbers, in the links' order; they lead to another)
        self.assertEqual([row[7] for row in rows[2:]], [3, 4])
        self.assertTrue(all(row[8] < 3 for row in rows))
        self.assertTrue(all(row[7] < 3 for row in rows[:2]))
        ground = data[12 + 32 * links + links * floors:]
        self.assertEqual(list(ground), [3, 3, 1, 4, 4, 1, 2])


class Write(unittest.TestCase):
    """the file of a map: its links, or an empty one"""

    def write(self, build, read=bytes(8)):
        xmap, defs, tag = mock.Mock(), mock.Mock(), mock.Mock(address=0)
        xmap.name = "fake"
        xmap.read = lambda address, size: read[:size]
        names = ("collision bsp", "pathfinding surfaces")
        fields = []
        for k, name in enumerate(names):
            field = mock.Mock()
            field.name = name
            fields.append((8 * k, field))
        defs.fields = lambda _: fields
        said = io.StringIO()
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "fake.ways"
            output.write_bytes(b"from an earlier build")
            with mock.patch.object(ways, "build", build), mock.patch.object(
                ways.CollisionBSP, "read", lambda *_: None
            ), contextlib.redirect_stdout(said):
                ways.write(xmap, defs, tag, output)
            return output.read_bytes(), said.getvalue()

    def test_links_are_written(self):
        data = struct.pack(">4sIBBH", b"WAYS", 7, 2, 3, 0)
        self.assertEqual(self.write(lambda *_: data), (data, "fake: 3 links between floors\n"))

    def test_no_link_leaves_an_empty_file(self):
        self.assertEqual(self.write(lambda *_: None), (b"", "fake: 0 links between floors\n"))

    def test_a_map_that_fails_leaves_an_empty_file_and_goes_on(self):
        for name, build, read in (
            ("links that fail", mock.Mock(side_effect=IndexError("surface 9")), bytes(8)),
            ("a level that ends too early", lambda *_: b"", bytes(3)),
        ):
            with self.subTest(name):
                data, said = self.write(build, read)
                self.assertEqual(data, b"")
                self.assertIn("fake: links between floors left out (", said)


if __name__ == "__main__":
    unittest.main()
