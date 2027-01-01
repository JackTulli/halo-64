"""The ball around an object's collision BSP, on made up shapes."""
import math
import random
import re
import struct
import unittest
from pathlib import Path
from types import SimpleNamespace

from tools.n64.collision import CHILD_BIAS, CollisionBSP, NONE, compact_rows
from tools.n64.collision_ball import BOX_UNIT, BOX_WORDS, WORDS, bounds, solid_corners, width, write_bounds
from tools.n64.collision_build import Builder
from tools.n64.collision_mesh import surfaces_for
from tools.n64.convert import N64Policy

SOURCE = Path(__file__).resolve().parents[1] / "source"
LEAF = -2 - CHILD_BIAS
SOLID = NONE - CHILD_BIAS


def box(planes):
    """the solid space behind every plane: a node for each"""
    return [(n, n + 1 - CHILD_BIAS if n + 1 < len(planes) else SOLID, LEAF) for n in range(len(planes))]


def planes(x=1.0, y=1.0, z=1.0, top=True):
    out = [(1.0, 0.0, 0.0, x), (-1.0, 0.0, 0.0, x), (0.0, 1.0, 0.0, y), (0.0, -1.0, 0.0, y), (0.0, 0.0, -1.0, z)]
    return out + [(0.0, 0.0, 1.0, z)] if top else out


def corners(x=1.0, y=1.0, z=1.0):
    return [(i, j, k) for i in (-x, x) for j in (-y, y) for k in (-z, z)]


def turned(rng):
    """a random turn, as three rows"""
    a, b, c, d = (rng.gauss(0, 1) for _ in range(4))
    n = math.sqrt(a * a + b * b + c * c + d * d)
    a, b, c, d = a / n, b / n, c / n, d / n
    return ((a * a + b * b - c * c - d * d, 2 * (b * c - a * d), 2 * (b * d + a * c)),
            (2 * (b * c + a * d), a * a - b * b + c * c - d * d, 2 * (c * d - a * b)),
            (2 * (b * d - a * c), 2 * (c * d + a * b), a * a - b * b - c * c + d * d))


def solid(rng):
    """the BSP of one to three boxes, turned and beside each other"""
    positions, polygons = [], []
    for n in range(rng.randint(1, 3)):
        rows, half, first = turned(rng), [rng.uniform(0.05, 0.6) for _ in range(3)], len(positions)
        for corner in range(8):
            v = [h if corner >> k & 1 else -h for k, h in enumerate(half)]
            positions.append(tuple(sum(r * x for r, x in zip(row, v)) + (2.5 * n if k == 0 else 0) for k, row in enumerate(rows)))
        polygons += [([first + c for c in face], 0, 0) for face in ((0, 4, 6, 2), (1, 3, 7, 5), (0, 1, 5, 4), (2, 6, 7, 3), (0, 2, 3, 1), (4, 5, 7, 6))]
    return Builder(*surfaces_for(positions, polygons, [])).run()


def tables(bsp):
    """its blocks as a map has them"""
    data = bytearray(96)
    for n, name in enumerate(name for name, _, _ in CollisionBSP.BLOCKS):
        count, blob = compact_rows(name, getattr(bsp, name))
        struct.pack_into(">iI", data, 12 * n, count, len(data))
        data += blob
    return data


def ball(*shape):
    found = bounds(*shape)
    return found and found[0]


def write_ball(data, offset):
    found = write_bounds(data, offset)
    return found and found[0]


def read_box(data):
    """the low and the high corner, as the game reads them"""
    ends = [struct.unpack_from(">2h", data, w) for w in BOX_WORDS]
    return [low / BOX_UNIT for low, _ in ends], [high / BOX_UNIT for _, high in ends]


def ray_in_box(point, vector, low, high):
    """the part of the ray that is in the box, or None"""
    first, last = 0.0, 1.0
    for p, v, a, b in zip(point, vector, low, high):
        if v == 0:
            if not a <= p <= b:
                return None
            continue
        t, u = sorted(((a - p) / v, (b - p) / v))
        first, last = max(first, t), min(last, u)
    return (first, last) if first <= last else None


class CollisionBallTests(unittest.TestCase):
    def test_what_misses_the_ball_misses_the_bsp(self):
        """points and rays past the ball or the box of a real BSP, asked of the whole BSP as the game asks it"""
        rng = random.Random(6)
        away = past_box = met = 0
        for _ in range(60):
            bsp = solid(rng)
            data = tables(bsp)
            centre, radius = write_ball(data, 0)
            low, high = read_box(data)
            for _ in range(400):
                way = [rng.gauss(0, 1) for _ in range(3)]
                far = radius * rng.uniform(0.2, 3) / math.hypot(*way)
                point = [c + far * w for c, w in zip(centre, way)]
                vector = [rng.gauss(0, 2 * radius) for _ in range(3)]
                along = sum(v * (c - p) for v, c, p in zip(vector, centre, point)) / sum(v * v for v in vector)
                near = [p + min(max(along, 0), 1) * v for p, v in zip(point, vector)]
                inside, hit = bsp.test_point(point) == NONE, bsp.test_vector(point, vector) is not None
                if math.dist(point, centre) > radius:
                    self.assertFalse(inside)
                if math.dist(near, centre) > radius:
                    away += 1
                    self.assertFalse(hit)
                if inside:
                    self.assertTrue(all(a <= p <= b for a, p, b in zip(low, point, high)))
                if ray_in_box(point, vector, low, high) is None:
                    past_box += math.dist(near, centre) <= radius
                    self.assertFalse(hit)
                met += hit
        self.assertGreater(away, 5000)
        self.assertGreater(past_box, 1000)
        self.assertGreater(met, 500)

    def test_solid_space_to_the_cubes_sides_has_no_ball(self):
        """a very large shape without a top: the cube cuts its solid space off"""
        shape = planes(800, 800, 1, top=False)
        self.assertIsNone(ball(box(shape), shape, corners(800, 800, 1)))
        shape = planes(800, 800, 1)
        self.assertIsNotNone(ball(box(shape), shape, corners(800, 800, 1)))

    def test_a_surface_without_width_has_no_ball(self):
        """the game's tests find it anywhere along its line"""
        self.assertAlmostEqual(width([(0, 0, 0), (4, 0, 0), (4, 3, 0), (0, 3, 0)]), 2.4)
        self.assertEqual(width([(1, 1, 1)] * 3), 0.0)
        rng = random.Random(3)
        for corner, has in (((2.0, 0.0, 0.0), False), ((2.0, 0.0, 1 / 1024), False), ((2.0, 0.0, 1 / 64), True)):
            bsp = solid(rng)
            first = len(bsp.vertices), len(bsp.edges)
            bsp.vertices += [(*v, first[1]) for v in ((-1.0, 0.0, 0.0), (0.0, 0.0, 0.0), corner)]
            bsp.edges += [[first[0] + n, first[0] + (n + 1) % 3, first[1] + (n + 1) % 3, first[1], len(bsp.surfaces), 0] for n in range(3)]
            bsp.surfaces.append([0, first[1], 0, 0xFF, 0])
            with self.subTest(corner=corner):
                self.assertEqual(write_ball(tables(bsp), 0) is not None, has)
        for following in (first[1] + 1, len(bsp.edges)):
            bsp.edges[first[1] + 2][2] = following
            with self.subTest("edges that do not come round", following=following):
                self.assertIsNone(write_ball(tables(bsp), 0))

    def test_a_number_past_its_table_gives_no_ball(self):
        """a damaged map is converted as before"""
        rng = random.Random(4)
        for damage in (lambda bsp: bsp.edges[3].__setitem__(1, len(bsp.vertices)), lambda bsp: bsp.nodes.__setitem__(0, (len(bsp.planes), *tuple(bsp.nodes[0])[1:]))):
            bsp = solid(rng)
            damage(bsp)
            self.assertIsNone(write_ball(tables(bsp), 0))

    def test_a_closed_box(self):
        centre, radius = ball(box(planes()), planes(), corners())
        self.assertEqual(centre, [0.0, 0.0, 0.0])
        self.assertGreater(radius, math.sqrt(3) * 1.01)
        self.assertLess(radius, math.sqrt(3) * 1.02 + 0.02)

    def test_the_solid_cells_are_a_little_larger(self):
        far = [max(abs(p[n]) for p in solid_corners(box(planes(2, 3, 4)), planes(2, 3, 4))) for n in range(3)]
        for got, want in zip(far, (2, 3, 4)):
            self.assertGreater(got, want)
            self.assertLess(got, want + 0.001)

    def test_solid_space_left_open_has_no_ball(self):
        self.assertIsNone(ball(box(planes(top=False)), planes(top=False), corners()))

    def test_solid_space_a_little_past_the_surfaces_widens_the_ball(self):
        _, tight = ball(box(planes()), planes(), corners())
        _, wide = ball(box(planes(z=1.4)), planes(z=1.4), corners())
        self.assertGreater(wide, tight + 0.2)

    def test_a_thin_piece_is_not_lost(self):
        """two planes that leave nothing between them but for rounding"""
        shape = [(1.0, 0.0, 0.0, 0.0), (-1.0, 0.0, 0.0, 0.0)]
        self.assertIsNone(ball(box(shape), shape, corners()))

    def test_a_small_or_a_far_shape_has_room_for_rounding(self):
        """a length besides the part of the radius, and a part of the centre's distance"""
        tiny = 1 / 256
        _, radius = ball(box(planes(tiny, tiny, tiny)), planes(tiny, tiny, tiny), corners(tiny, tiny, tiny))
        self.assertGreater(radius, math.sqrt(3) * tiny + 1 / 64)
        away = [(i, j, k, d + 64 * i) for i, j, k, d in planes()]
        centre, far = ball(box(away), away, [(x + 64, y, z) for x, y, z in corners()])
        _, near = ball(box(planes()), planes(), corners())
        self.assertEqual(centre, [64.0, 0.0, 0.0])
        self.assertGreater(far, near + 64 / 256 - 0.001)

    def test_a_node_that_comes_again_stops_the_conversion(self):
        """a broken map: its way down never ends"""
        shape = planes()
        for nodes in ([(0, 0 - CHILD_BIAS, LEAF)], [(0, 1 - CHILD_BIAS, LEAF), (1, LEAF, 0 - CHILD_BIAS)],
                      box(shape)[:-1] + [(5, 2 - CHILD_BIAS, SOLID)], [(0, 9 - CHILD_BIAS, LEAF)]):
            with self.subTest(nodes=nodes), self.assertRaisesRegex(ValueError, "node cycle"):
                solid_corners(nodes, shape)

    def test_a_long_way_down_and_a_shared_node_are_no_cycle(self):
        shape = [(1.0, 0.0, 0.0, 1.0 - n / 64) for n in range(64)]
        self.assertTrue(solid_corners(box(shape), shape))
        shape = planes()[:3]
        self.assertTrue(solid_corners([(0, 1 - CHILD_BIAS, 2 - CHILD_BIAS), (1, 2 - CHILD_BIAS, LEAF), (2, SOLID, LEAF)], shape))

    def test_the_box_holds_every_corner(self):
        """the surfaces' and the solid cells', with the room for rounding and not much more; along each axis"""
        rng = random.Random(9)
        for turn in range(60):
            bsp = solid(rng)
            data = tables(bsp)
            self.assertIsNotNone(write_bounds(data, 0))
            low, high = read_box(data)
            held = [v[:3] for v in self.rows(data, 7, ">3fi")] + solid_corners(self.rows(data, 0, ">3h"), self.rows(data, 1, ">4f"))
            for n in range(3):
                least, most = min(v[n] for v in held), max(v[n] for v in held)
                self.assertTrue(least - 1 / 64 - 1 / 255 <= low[n] <= least - 1 / 64)
                self.assertTrue(most + 1 / 64 <= high[n] <= most + 1 / 64 + 1 / 255)
        # a shape too far out for the words: a ball, but no box
        away = planes(150, 1, 1)
        found, box_ = bounds(box(away), away, corners(150, 1, 1))
        self.assertIsNotNone(found)
        self.assertIsNone(box_)

    @staticmethod
    def rows(data, block, fmt):
        count, address = struct.unpack_from(">iI", data, 12 * block)
        return [struct.unpack_from(fmt, data, address + n * struct.calcsize(fmt)) for n in range(count)]

    def test_no_nodes_or_no_vertices(self):
        self.assertIsNone(ball([], [], corners()))
        self.assertIsNone(ball(box(planes()), planes(), []))

    def image(self):
        """96 bytes of blocks, then the tables of a box"""
        data = bytearray(96)
        rows = {0: compact_rows("nodes", [(n, NONE if n == 5 else n + 1, 0x80000000) for n in range(6)]),
                1: compact_rows("planes", planes(2, 1, 1)), 7: compact_rows("vertices", [(*v, 0) for v in corners(2, 1, 1)])}
        for block, (count, blob) in rows.items():
            struct.pack_into(">iI", data, 12 * block, count, len(data))
            data += blob
        return data

    def test_the_ball_is_written_in_the_unused_words(self):
        data = self.image()
        before = bytes(data)
        centre, radius = write_ball(data, 0)
        self.assertEqual([struct.unpack_from(">f", data, w)[0] for w in WORDS],
                         [struct.unpack(">f", struct.pack(">f", v))[0] for v in (*centre, radius)])
        self.assertEqual([struct.unpack_from(">2h", data, w) for w in BOX_WORDS], [(-517, 517), (-261, 261), (-261, 261)])
        for word in WORDS + BOX_WORDS:
            self.assertEqual(before[word:word + 4], bytes(4))
            data[word:word + 4] = bytes(4)
        self.assertEqual(bytes(data), before)

    def test_the_game_reads_the_words_that_are_written(self):
        """N64_BSP_BALL_X, _Y, _Z and _RADIUS and N64_BSP_BOX_X, _Y and _Z, by the places of the words in the game's structures"""
        def members(path, name):
            text = (SOURCE / path).read_text(encoding="latin-1")
            return re.findall(r"^\s*(?:struct )?(\w+) \*?(\w+);", re.search(rf"^struct {name}\s*\{{(.*?)^\}};", text, re.M | re.S)[1], re.M)
        structs = {"tag_block": members("tag_files/tag_groups.h", "tag_block"), "bsp3d": members("physics/bsp3d.h", "bsp3d"),
                   "bsp2d": members("physics/bsp2d.h", "bsp2d"), "collision_bsp": members("physics/collision_bsp_definitions.h", "collision_bsp")}
        def words(kind, path=""):
            """a structure's words in turn: a number, a pointer or a structure of them"""
            return [w for sub, name in structs[kind] for w in
                    (words(sub, f"{path}{name}.") if sub in structs else [path + name])]
        places = words("collision_bsp")
        self.assertEqual(len(places), 3 * 8)
        text = (SOURCE / "physics/collision_bsp_definitions.h").read_text(encoding="latin-1")
        self.assertRegex(text, r"#define N64_BSP_BALL\(bsp, block\) .*\(bsp\)->block\.definition\b")
        blocks = dict(re.findall(r"^#define N64_BSP_BALL_(\w+)\(bsp\) N64_BSP_BALL\(bsp, ([\w.]+)\)", text, re.M))
        self.assertEqual(tuple(4 * places.index(blocks[name] + ".definition") for name in ("X", "Y", "Z", "RADIUS")), WORDS)
        self.assertRegex(text, r"#define N64_BSP_BOX\(bsp, block\) .*\(bsp\)->block\.definition\)\)?->ends")
        blocks = dict(re.findall(r"^#define N64_BSP_BOX_(\w+)\(bsp\) N64_BSP_BOX\(bsp, ([\w.]+)\)", text, re.M))
        self.assertEqual(tuple(4 * places.index(blocks[name] + ".definition") for name in "XYZ"), BOX_WORDS)
        self.assertRegex(text, rf"#define N64_BSP_BOX_UNIT \(1\.f/{BOX_UNIT}\.f\)")

    def test_only_an_objects_bsp_has_one(self):
        policy = N64Policy(None, SimpleNamespace(fields=lambda name: []))
        struct_name = "ModelCollisionGeometryBSP"
        for group, name, savings, written in (("coll", struct_name, True, True), ("sbsp", struct_name, True, False),
                                              ("coll", "ModelCollisionGeometryNode", True, False), ("coll", struct_name, False, False)):
            with self.subTest(group=group, name=name, savings=savings):
                policy.savings = savings
                image = SimpleNamespace(data=self.image())
                before = bytes(image.data)
                policy.struct_done(SimpleNamespace(group_name=group), name, image, 0)
                self.assertEqual(bytes(image.data) != before, written)


if __name__ == "__main__":
    unittest.main()
