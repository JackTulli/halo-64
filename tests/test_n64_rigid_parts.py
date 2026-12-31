"""A model's parts keep their shape as they move: a vertex on the node Halo
has it on, also where a vertex of another part lies at the same place at rest
(a weapon's magazine in its gun). Without game data: a gun and a magazine that
share an edge, in a memory with a small layout of the tag's fields."""
import math
import struct
import unittest
from collections import Counter
from types import SimpleNamespace
from unittest import mock

from tools.n64 import models

FIELDS = ("shader index", "triangle count", "triangle offset", "vertex count", "vertex offset")
# the nodes at rest: the gun's at the origin, the magazine's below it; what
# takes a place in the model to one in the node (scale, three axes, position)
AXES = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)
REST = (0.0, 0.0, 0.0), (0.0, 0.0, -1.0)
INVERSE = [(1.0, *AXES, tuple(-c for c in place)) for place in REST]
# two quads as strips, their places: the magazine's upper edge is the gun's
# lower one; the second has one corner more there than the first
GUN = (0.0, 0.0, 2.0), (1.0, 0.0, 2.0), (0.0, 0.0, 0.0), (1.0, 0.0, 0.0)
MAGAZINE = (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, -2.0), (1.0, 0.0, -2.0), (1.0, 0.0, 0.0)


def part(rest=0x7FFF, absent=-1):
    """a part's memory: its record at 0; the magazine's vertices with their
    second node absent, or on the gun's with no weight"""
    vertices = b"".join(struct.pack("<3f3I2h2bH", *place, 0, 0, 0, 0, 0, node * 3, absent, rest)
                        for node, places in enumerate((GUN, MAGAZINE)) for place in places)
    strip = struct.pack("<11H", 0, 1, 2, 3, 3, 4, 4, 5, 6, 7, 8)
    record = struct.pack("<5i", 0, 9, 64, 9, 100)
    memory = record.ljust(64, b"\0") + strip
    memory = memory.ljust(100, b"\0") + struct.pack("<2I", 0, 128)
    return memory.ljust(128, b"\0") + vertices


def converter(memory):
    made = models.ModelConverter.__new__(models.ModelConverter)
    made.map = SimpleNamespace(read=lambda address, size: memory[address:address + size])
    made.defs = SimpleNamespace(size=lambda name: 20)
    made.f = lambda name: {field: 4 * k for k, field in enumerate(FIELDS)}
    made.current_scale, made.current_flags, made.unfolded, made.field_textures = 1.0, 0, {}, set()
    return made


def sheet(columns=12, rows=6):
    """a part's memory: a wavy sheet, its left half on the gun's node, its right
    half on the magazine's, each with vertices of its own where they meet"""
    def place(x, y):
        return x + 0.3 * math.sin(1.9 * y), 0.1 * math.sin(x * y), float(y)

    vertices, corners, index = b"", [], {}
    for node, columns_of in enumerate((range(columns // 2 + 1), range(columns // 2, columns + 1))):
        for x in columns_of:
            for y in range(rows + 1):
                index[node, x, y] = len(index)
                vertices += struct.pack("<3f3I2h2bH", *place(x, y), 0, 0, 0, 0, 0, node * 3, -1, 0x7FFF)
        for x in columns_of[:-1]:
            for y in range(rows):
                a, b, c, d = (index[node, x + i, y + j] for i, j in ((0, 0), (1, 0), (0, 1), (1, 1)))
                corners += [(a, b, c), (c, b, d)]
    # (one strip: the triangles between them have no area)
    strip = [i for (a, b, c), (after, *_) in zip(corners, corners[1:] + [corners[-1][2:]]) for i in (a, b, c, c, c, after)]
    strip = struct.pack(f"<{len(strip)}H", *strip)
    record = struct.pack("<5i", 0, len(strip) // 2 - 2, 64, len(index), 28)
    memory = record.ljust(28, b"\0") + struct.pack("<2I", 0, 64 + len(strip))
    return memory.ljust(64, b"\0") + strip + vertices, [place(columns // 2, y) for y in range(rows + 1)]


def moved(vertices, places):
    """the vertices with the nodes at these places"""
    return [tuple(a + b for a, b in zip(v[1], places[v[0]])) for v in vertices]


class RigidParts(unittest.TestCase):
    def check(self, vertices):
        self.assertEqual([v[0] for v in vertices], [0] * len(GUN) + [1] * len(MAGAZINE))
        self.assertEqual(moved(vertices, REST), [*GUN, *MAGAZINE])
        # the magazine taken out: all of it moves, the gun stays
        away = (3.0, -1.0, -5.0)
        self.assertEqual(moved(vertices, (REST[0], tuple(a + b for a, b in zip(REST[1], away)))),
                         [*GUN, *(tuple(a + b for a, b in zip(place, away)) for place in MAGAZINE)])

    def test_first_person_parts(self):
        for kind in ({}, {"absent": 0}):
            vertices, triangles, *_ = converter(part(**kind)).part_mesh(0, INVERSE, 1.0, 1.0, [(0, 0, None)])
            self.check(vertices)
            for triangle in triangles:
                self.assertEqual(len({vertices[i][0] for i in triangle}), 1)

    def test_other_models_parts(self):
        made = converter(part())
        with mock.patch.object(models.ModelConverter, "build_batches") as batches:
            made.convert_part(0, INVERSE, 1.0, 1.0, [(0, 0, None)], [], bytearray(), bytearray())
        self.check(batches.call_args.args[0])

    def test_no_hole_where_two_nodes_meet_in_the_simplifiers_second_try(self):
        """what a shape of open edges is simplified by a second time (decimate's
        open_edges): the edge that two nodes' surfaces share stays shared"""
        memory, seam = sheet()
        made = converter(memory)
        made.reduce_open_shapes = True
        with mock.patch.object(models, "decimate", wraps=models.decimate) as decimate, \
                mock.patch.object(models.ModelConverter, "build_batches") as batches:
            made.convert_part(0, INVERSE, 1.0, 1.0, [(0, 0, None)], [], bytearray(), bytearray(), 0.1)
        self.assertEqual([bool(call.kwargs.get("open_edges")) for call in decimate.call_args_list], [False, True])
        vertices, triangles = batches.call_args.args[:2]
        # (the second try's triangles are the ones taken)
        self.assertLess(len(triangles), len(models.decimate(*decimate.call_args_list[0].args, cross_nodes=True)))
        at = [tuple(round(c, 4) for c in place) for place in moved(vertices, REST)]
        used = Counter(tuple(sorted((at[a], at[b]))) for t in triangles for a, b in zip(t, t[1:] + t[:1]))
        seam = [tuple(round(c, 4) for c in place) for place in seam]
        for edge in zip(seam, seam[1:]):
            self.assertEqual(used[tuple(sorted(edge))], 2)
        # each vertex on its own node: none on the other's side
        for node, place in zip((v[0] for v in vertices), moved(vertices, REST)):
            middle = 6 + 0.3 * math.sin(1.9 * place[2])
            self.assertGreaterEqual((place[0] - middle) * (1 if node else -1), -1e-4)


if __name__ == "__main__":
    unittest.main()
