"""The converter's slow steps that were made faster give what the plain way
gives: the same results on random inputs, ties and edges among them."""
import random
import struct
import types
import unittest

from tools.n64 import collision, first_person as fp, level_horizon, models, stages

# ---------- the plain ways


def plain_batch_order(nodes, triangles, cache):
    left, out, groups, used = list(triangles), [], {}, 0
    while left:
        best = None
        for k, tri in enumerate(left):
            fresh = {}
            for i in tri:
                if i not in groups.get(nodes[i], ()):
                    fresh.setdefault(nodes[i], set()).add(i)
            slots = new = 0
            for node, more in fresh.items():
                have = len(groups.get(node, ()))
                slots += (have + len(more) + 1) // 2 * 2 - (have + 1) // 2 * 2
                new += not have
            cost = (slots + 2 * new, sum(len(m) for m in fresh.values()))
            if best is None or cost < best[0]:
                best = (cost, k, fresh, slots)
        _, k, fresh, slots = best
        if out and used + slots > cache:
            break
        used += slots
        for node, more in fresh.items():
            groups.setdefault(node, set()).update(more)
        out.append(left.pop(k))
    return out + left


def plain_cover(boxes, spans):
    windows = set()
    for w, h in spans:
        for left in {b[0] for b in boxes}:
            for top in {b[1] for b in boxes}:
                windows.add(sum(1 << i for i, b in enumerate(boxes) if b[0] >= left and b[2] - left <= w and
                                b[1] >= top and b[3] - top <= h))
    left, out = (1 << len(boxes)) - 1, []
    while left:
        window = min(windows, key=lambda window: (-(window & left).bit_count(), window))
        out.append([i for i in range(len(boxes)) if (window & left) >> i & 1])
        left &= ~window
    return out


def plain_tight(boxes, spans):
    area = lambda b: (b[2] - b[0] + 3) * (b[3] - b[1] + 3)
    groups, following = {i: (b, [i]) for i, b in enumerate(boxes)}, len(boxes)
    while True:
        best = None
        for i, (a, _) in groups.items():
            for j, (b, _) in groups.items():
                if i >= j or b[0] - a[2] > 3 or a[0] - b[2] > 3 or b[1] - a[3] > 3 or a[1] - b[3] > 3:
                    continue
                both = min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])
                saved = area(a) + area(b) - area(both)
                if saved >= 0 and any(both[2] - both[0] <= w - 2 and both[3] - both[1] <= h - 2 for w, h in spans):
                    best = min(best or (-saved, i, j, both), (-saved, i, j, both))
        if best is None:
            return [sorted(members) for _, members in groups.values()]
        _, i, j, both = best
        groups[following] = both, groups.pop(i)[1] + groups.pop(j)[1]
        following += 1


def plain_gap_corners(gap, triangles, matrices):
    out = set()
    for triangle in sorted(triangles, key=lambda t: sum(fp.matrix_point(matrices[n], place)[0] for n, place in t[0])):
        rows = fp.covered([triangle], matrices, fp.SCREEN)
        if any(a & b for a, b in zip(gap, rows)):
            out.update(triangle[0])
            gap = [a & ~b for a, b in zip(gap, rows)]
    return out


def plain_colour_marks(parts):
    seen = [c for part in parts for colours in part for c in colours or () if not c[3]]
    mean = [sum(c[k] for c in seen) / max(1, len(seen)) for k in range(3)]
    light = max(1.0, sum(mean) / 3)

    def apart(c):
        level = sum(c[:3]) / 3 / light
        d = [c[k] - mean[k] * level for k in range(3)]
        return max(d) - min(d)

    one = 20 * sum(apart(c) > models.STRONG_COLOUR for c in seen) <= len(seen)

    def strong(c):
        least = max(models.STRONG_COLOUR, max(c[:3]) / 2)
        return max(c[:3]) - min(c[:3]) > least and (not one or apart(c) > least)

    def mark(colours):
        if not colours:
            return (0.0, 0.0) if colours is None else (1.0, 0.0)
        return (sum(c[3] > 0 or strong(c) for c in colours) / len(colours),
                max(max(c[k] for c in colours) - min(c[k] for c in colours) for k in range(4)) / 255)

    return [[mark(colours) for colours in part] for part in parts]


def plain_walk(bsp, point, vector, maximum_t, ignore_two_sided):
    """collision.py's test_vector as the game has it, a call a node"""
    state = {"leaf": collision.NONE, "contents": 0, "plane": collision.NONE, "result": None, "t": maximum_t}

    def recurse(node, t0, t1):
        node = collision.signed(node)
        if node >= 0:
            plane, back, front = bsp.nodes[node]
            i, j, k, d = bsp.planes[plane]
            distance = point[0] * i + point[1] * j + point[2] * k - d
            dot = vector[0] * i + vector[1] * j + vector[2] * k
            d0, d1 = dot * t0 + distance, dot * t1 + distance
            if (d0 < 0.0 or d1 < 0.0) and (d0 >= 0.0 or d1 >= 0.0):
                t = -(distance / dot)
                if recurse(back if dot > 0.0 else front, t0, t):
                    return True
                if state["t"] <= t:
                    return False
                state["plane"] = plane
                return recurse(front if dot > 0.0 else back, t, t1)
            return recurse(front if d0 >= 0.0 or d1 >= 0.0 else back, t0, t1)
        leaf = collision.NONE if node == collision.NONE else node & 0x7FFFFFFF
        contents = 3 if leaf < 0 else 2 if bsp.leaves[leaf][0] & collision.LEAF_TWO_SIDED else 1
        last = state["contents"]
        both = not ignore_two_sided and last == 2 and contents == 2
        if state["leaf"] != collision.NONE and (last in (1, 2) and contents == 3 or both):
            s = bsp.leaf_test_vector(point, vector, state["leaf"], state["plane"], t0, both)
            if s != collision.NONE:
                state.update(result=(t0, s), t=t0)
                return True
        state.update(leaf=leaf, contents=contents)
        return False

    recurse(0, 0.0, max(0.0, min(1.0, maximum_t)))
    return state["result"]


class SameTests(unittest.TestCase):
    def setUp(self):
        self.random = random.Random(302)

    def boxes(self, count, whole):
        out = []
        for _ in range(count):
            x, y = (self.random.uniform(-10, 100) for _ in range(2))
            box = [x, y, x + self.random.uniform(0, 30) * self.random.random(), y + self.random.uniform(0, 30) * self.random.random()]
            out.append([float(round(c)) for c in box] if whole else box)
        # (triangles on the same texels: ties)
        return out + [list(self.random.choice(out)) for _ in range(count // 3)]

    def test_batch_order(self):
        for number in range(200):
            count = self.random.choice((1, 4, 30, 90))
            nodes = [self.random.randrange(self.random.choice((1, 3, 20))) for _ in range(max(3, count))]
            near = [self.random.randrange(len(nodes)) for _ in range(count)]
            triangles = [tuple(min(len(nodes) - 1, max(0, i + self.random.randrange(-3, 4))) for _ in range(3)) for i in near]
            cache = self.random.choice((6, 20, 70))
            self.assertEqual(fp.batch_order(nodes, triangles, cache), plain_batch_order(nodes, triangles, cache), number)

    def test_cover_and_tight(self):
        for number in range(60):
            boxes = self.boxes(self.random.choice((1, 3, 12, 24)), number % 2)
            for spans in [(62, 62)], [(126, 62), (62, 126)], [(32, 32)]:
                self.assertEqual(fp.cover(boxes, spans), plain_cover(boxes, spans), number)
                self.assertEqual(fp.tight(boxes, spans), plain_tight(boxes, spans), number)
        # (exactly as far apart as their margins: nothing lost, one group)
        near = [[0.0, 0.0, 10.0, 5.0], [13.0, 0.0, 20.0, 5.0]]
        self.assertEqual((fp.tight(near, [(62, 62)]), plain_tight(near, [(62, 62)])), ([[0, 1]], [[0, 1]]))

    def test_gap_corners(self):
        eye = [(1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0)]
        for number in range(20):
            # (some come through the near plane: two pieces in a row)
            triangles = [([(0, (self.random.uniform(-0.1, 1.0), self.random.uniform(-0.4, 0.4), self.random.uniform(-0.3, 0.3)))
                           for _ in range(3)], True, False) for _ in range(30)]
            made = [t for t in triangles if self.random.random() < 0.7]
            gap = [a & ~b for a, b in zip(*(fp.covered(t, eye, fp.SCREEN) for t in (triangles, made)))]
            self.assertEqual(fp.gap_corners(gap, triangles, eye), plain_gap_corners(gap, triangles, eye), number)


    def test_colour_marks(self):
        for number in range(300):
            shades = [tuple(self.random.randrange(256) for _ in range(3)) + (self.random.choice((0, 0, 0, 200)),)
                      for _ in range(self.random.choice((2, 5, 20)))]
            grey = [(level, level, level, 0) for level in (40, 90, 200)]
            # (nearly all of one colour: that share decides what is strong)
            colours = lambda: self.random.choice((None, [], [self.random.choice(shades) if self.random.random() < rare else
                                                             self.random.choice(grey) for _ in range(28)]))
            rare = self.random.choice((0.03, 0.05, 0.07, 0.5, 1.0))
            parts = [[colours() for _ in range(self.random.randrange(8))] for _ in range(3)]
            self.assertEqual(models.colour_marks(parts), plain_colour_marks(parts), number)

    def test_a_shader_s_stages(self):
        # (each texel by itself: equal ones share their result, in their places)
        for number in range(40):
            records = [bytearray(0x70) for _ in range(self.random.choice((1, 2, 4)))]
            for record in records:
                struct.pack_into("<Hh", record, 0, self.random.randrange(4), 0)
                struct.pack_into("<h", record, 4, self.random.randrange(6))
                for at in 0x0C, 0x2C:
                    struct.pack_into("<4f", record, at, *(self.random.random() for _ in range(4)))
                for at in 0x3C, 0x58:
                    struct.pack_into("<8H", record, at, *(self.random.randrange((25, 8)[k % 2]) for k in range(8)))
                struct.pack_into("<6H", record, 0x4C, *(self.random.randrange((9, 2)[k % 2]) for k in range(4)), 1,
                                 self.random.randrange(6))
                struct.pack_into("<4H", record, 0x68, *(self.random.randrange(9) for _ in range(3)), self.random.randrange(6))
            texels = [tuple(self.random.choice((0, 128, 255)) for _ in range(4)) for _ in range(3)]
            maps = [[self.random.choice(texels) for _ in range(30)] for _ in range(self.random.choice((1, 2, 4)))]
            change = self.random.choice((None, (0.9, 0.5, 0.1)))
            self.assertEqual(stages.combined(maps, records, change),
                             b"".join(stages.combined([[texel] for texel in at], records, change) for at in zip(*maps)), number)

    def test_a_vector_s_walk(self):
        # (which leaves are asked, in which order and with what, is all)
        found = 0
        for number in range(1000):
            bsp, count = collision.CollisionBSP(), self.random.choice((1, 20, 300))
            bsp.planes = [(*self.random.choice(((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (0.6, 0.8, 0.0), (0.0, -0.6, 0.8))),
                           self.random.choice((0.0, 0.25, self.random.uniform(-1, 1)))) for _ in range(12)]
            bsp.leaves = [(self.random.randrange(2), 0, 0) for _ in range(6)]
            # (each child a later node: no cycles, some shared)
            child = lambda n: (self.random.randrange(n + 1, min(count, n + 9)) if n + 1 < count and self.random.random() < 0.9 else
                               self.random.choice((collision.NONE, collision.SIGN | self.random.randrange(6))))
            bsp.nodes = [(self.random.randrange(12), child(n), child(n)) for n in range(count)]
            point, vector = ([self.random.choice((0.0, self.random.uniform(-2, 2))) for _ in range(3)] for _ in range(2))
            asked = []

            def leaf_test_vector(*what):
                asked.append(what)
                return 7 if len(asked) % 2 == number % 4 // 2 else collision.NONE

            bsp.leaf_test_vector = leaf_test_vector
            most, ignore = self.random.choice((1.0, 0.4)), number % 2 == 1
            got, mine = bsp.test_vector(point, vector, most, ignore), list(asked)
            asked.clear()
            self.assertEqual((got, mine), (plain_walk(bsp, point, vector, most, ignore), asked), number)
            found += bool(got)
        self.assertGreater(found, 20)

    def test_a_texture_s_mean(self):
        level = level_horizon.Surfaces.__new__(level_horizon.Surfaces)
        level.images = {k: (2, 1, [(0.1 * k, 0.7, 0.3, 1.0), (0.2, 0.1, 0.9, 1.0), (0.3, 0.3, 0.1, 0.0)]) for k in range(3)}
        level.means = {}
        for k in 0, 1, 2, 1:
            texels = level.images[k][2]
            self.assertEqual(list(level.mean(k)), [sum(t[c] for t in texels) / 3 for c in range(3)])

    def test_a_trial_s_displays_are_the_model_s(self):
        converter = models.ModelConverter.__new__(models.ModelConverter)
        converter.displays, converter.other_caches = {}, ()
        converter.textures = types.SimpleNamespace(textures=[])
        trial = converter.trial(False)
        trial.displays[1] = "made"
        self.assertEqual(converter.displays, {1: "made"})


if __name__ == "__main__":
    unittest.main()
