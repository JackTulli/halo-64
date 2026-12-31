"""The box that a model's low level folds to a spike, taken from the medium level (tools/n64/unfold.py), without
retail data. The layouts are Invader's definitions (INVADER_DEFINITIONS, as the converter reads them); without them
the converter's tests are skipped."""
import contextlib
import io
import struct
import unittest
from types import SimpleNamespace
from unittest import mock

from tools.n64.tagdefs import DEFINITIONS, TagDefinitions
from tools.n64.unfold import corner, folded_pieces

try:
    from tools.n64 import models
except ImportError:
    models = None

# a box without its bottom, as on the Warthog's hood: its back's lower and upper edges, its front edge
BACK, TOP = ((0.0, 0.0, 0.0), (0.0, 0.8, 0.0)), ((0.4, 0.1, 0.6), (0.4, 0.7, 0.6))
FRONT = ((2.0, 0.0, 0.0), (2.0, 0.8, 0.0))
TIP = (2.0, 0.4, 0.0)
HULL = ((-5.0, -5.0, -1.0), (5.0, -5.0, -1.0), (0.0, 5.0, -1.0))


def mesh(*faces, nodes=()):
    """vertices of their own for each face (a seam at every edge), and the triangles; nodes: by place, not 0"""
    vertices, triangles = [], []
    for face in faces:
        first = len(vertices)
        vertices += [(dict(nodes).get(place, 0), place, (0.0, 0.0), 1.0, (0.0, 0.0, 1.0)) for place in face]
        triangles += [(first, first + i, first + i + 1) for i in range(1, len(face) - 1)]
    return vertices, triangles


def box(*more):
    return mesh(HULL, (BACK[0], FRONT[0], TOP[0]), (BACK[1], TOP[1], FRONT[1]), (TOP[0], FRONT[0], FRONT[1], TOP[1]),
                (BACK[0], TOP[0], TOP[1], BACK[1]), *more)


def spike(*more, tip=TIP, nodes=()):
    return mesh(HULL, (BACK[0], tip, TOP[0]), (BACK[1], TOP[1], tip), (TOP[0], tip, TOP[1]), *more, nodes=nodes)


def twice(m):
    """the mesh and the same 3 units beside it"""
    vertices = [(node, (x, y + 3.0, z), *rest) for node, (x, y, z), *rest in m[0]]
    return m[0] + vertices, m[1] + [tuple(len(m[0]) + i for i in t) for t in m[1]]


class FoldedPieceTests(unittest.TestCase):
    def test_the_spike_is_found_with_its_box(self):
        low, medium = spike(), box()
        found = folded_pieces(*low, *medium)
        self.assertEqual(len(found), 1)
        corners, members, piece = found[0]
        self.assertEqual(corners, {(0, *p) for p in (*BACK, *TOP, TIP)})
        self.assertEqual(members, low[1][1:])
        self.assertEqual(piece, medium[1][1:])

    def test_other_differences_are_no_folds(self):
        above, far = (0.4, 0.4, 0.9), (0.0, 1.6, 0.0)
        for name, low, medium in (
                ("the same shape", box(), box()),
                ("a tip that is not in the middle", spike(tip=(2.0, 0.2, 0.0)), box()),
                ("a tip before the edge", spike(tip=(2.3, 0.4, 0.0)), box()),
                ("a tip of another node", spike(nodes={TIP: 1}), box()),
                ("a corner more in the medium level", spike(), box((*TOP, above))),
                ("a corner more in the low level", spike((*TOP, above)), box()),
                # (in the middle of an edge, but the edge's other end stays)
                ("a corner that moved", mesh((*TOP, *BACK)), mesh((*TOP, BACK[0], far))),
                ("no finer part", spike(), ([], []))):
            with self.subTest(name):
                self.assertEqual(folded_pieces(*low, *medium), [])

    def test_a_fold_in_a_larger_piece_is_found_with_all_of_it(self):
        joined = (*BACK, HULL[0])
        found = folded_pieces(*spike(joined), *box(joined))
        self.assertEqual([(len(members), len(piece)) for _, members, piece in found], [(5, 8)])


class Memory:
    """a map with one model: a region with one permutation, a low and a medium level of one part each"""
    name = "test"

    def __init__(self, defs, low, medium):
        self.defs, self.data = defs, bytearray(64)
        f = self.f
        geometries = []
        for vertices, triangles in (low, medium):
            strip = []
            for a, b, c in triangles:
                # (each triangle alone, at an even place of the strip: the converter turns b and c)
                strip += [strip[-1], a] if strip else []
                strip += [a] if len(strip) % 2 else []
                strip += [a, c, b]
            part = bytearray(defs.size("ModelGeometryPart"))
            where = self.add(b"".join(struct.pack("<3fIIIhhbbH", *v[1], 0, 0, 0, 0, 0, 0, -1, 32767) for v in vertices))
            self.put(part, f("ModelGeometryPart"), "vertex count", "<I", len(vertices))
            self.put(part, f("ModelGeometryPart"), "vertex offset", "<I", self.add(struct.pack("<3I", 0, where, 0)))
            self.put(part, f("ModelGeometryPart"), "triangle count", "<I", len(strip) - 2)
            strip = self.add(struct.pack(f"<{len(strip)}H", *strip))
            self.put(part, f("ModelGeometryPart"), "triangle offset", "<I", strip)
            geometry = bytearray(defs.size("ModelGeometry"))
            self.put(geometry, f("ModelGeometry"), "parts", "<iI", 1, self.add(part))
            geometries.append(geometry)
        permutation = bytearray(defs.size("ModelRegionPermutation"))
        for level, index in (("super low", 0), ("low", 0), ("medium", 1), ("high", 1), ("super high", 1)):
            self.put(permutation, f("ModelRegionPermutation"), level, "<h", index)
        region = bytearray(defs.size("ModelRegion"))
        self.put(region, f("ModelRegion"), "permutations", "<iI", 1, self.add(permutation))
        model = bytearray(defs.size("Model"))
        self.put(model, f("Model"), "geometries", "<iI", 2, self.add(b"".join(geometries)))
        self.put(model, f("Model"), "regions", "<iI", 1, self.add(region))
        self.model = self.add(model)

    def f(self, name):
        return {field.name: offset for offset, field in self.defs.fields(name)}

    @staticmethod
    def put(record, fields, name, layout, *values):
        struct.pack_into(layout, record, fields[name], *values)

    def add(self, data):
        self.data += bytes(-len(self.data) % 16)
        where = len(self.data)
        self.data += data
        return where

    def read(self, address, size):
        return bytes(self.data[address:address + size])


@unittest.skipUnless(models is not None and DEFINITIONS.is_dir(), "needs PIL and Invader's definitions")
class FoldedPartTests(unittest.TestCase):
    IDENTITY = models.matrix4x3((1.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0)) if models else None

    def converted(self, low, medium, name="vehicles\\warthog\\warthog", keep=1.0, units=(1,)):
        """(the triangles the converter writes, by their corners' places; what it says)"""
        defs = TagDefinitions()
        converter = models.ModelConverter.__new__(models.ModelConverter)
        converter.map, converter.defs = Memory(defs, low, medium), defs
        converter.units, converter.lod_preferences = set(units), {}
        converter.current_scale, converter.current_flags, converter.field_textures = 1.0, 0, set()
        tag = SimpleNamespace(index=1, name=name, address=converter.map.model)
        setup = [self.IDENTITY], 1.0, 1.0, [(-1, 0, None)]
        said, written = io.StringIO(), []
        converter.build_batches = lambda vertices, triangles, *rest, **more: written.extend(
            frozenset(corner(vertices[i])[1:] for i in t) for t in triangles)
        with contextlib.redirect_stdout(said):
            converter.unfolded = converter.folded_parts(tag, *setup)
        geometries = converter.block(tag.address + converter.f("Model")["geometries"])[1]
        part = converter.block(geometries + converter.f("ModelGeometry")["parts"])[1]
        converter.convert_part(part, *setup, [], bytearray(), bytearray(), keep)
        return written, said.getvalue()

    @staticmethod
    def places(m):
        return [frozenset(m[0][i][1] for i in t) for t in m[1]]

    def assertPlaces(self, written, m):
        rounded = [frozenset(tuple(round(c, 4) for c in p) for p in t) for t in self.places(m)]
        self.assertCountEqual(written, rounded)

    def test_the_box_takes_the_spikes_place(self):
        written, said = self.converted(spike(), box())
        self.assertPlaces(written, box())
        self.assertEqual(said, "")

    def test_the_box_is_whole_in_the_lighter_set_too(self):
        # (a simplifier that keeps one triangle: the box must come after it)
        with mock.patch.object(models, "decimate", lambda vertices, triangles, *rest, **more: triangles[:1]):
            written, _ = self.converted(spike(), box(), keep=0.5)
        self.assertPlaces(written, box())

    def test_a_warthog_without_its_one_fold_stays_and_says_so(self):
        for low, medium in ((box(), box()), (spike(tip=(2.0, 0.2, 0.0)), box()), (twice(spike()), twice(box()))):
            written, said = self.converted(low, medium)
            self.assertPlaces(written, low)
            self.assertIn("WARNING test: vehicles\\warthog\\warthog", said)

    def test_a_box_of_many_triangles_is_not_taken(self):
        more = [(BACK[0], TOP[0], BACK[1])] * (models.UNFOLDED_MOST - 3)
        self.assertPlaces(self.converted(spike(), box(*more))[0], box(*more))
        self.assertPlaces(self.converted(spike(), box(*more, more[0]))[0], spike())

    def test_only_players_and_vehicles_are_looked_at(self):
        written, said = self.converted(spike(), box(), name="weapons\\pistol\\pistol", units=())
        self.assertPlaces(written, spike())
        self.assertEqual(said, "")

    def test_another_vehicle_without_the_fold_says_nothing(self):
        written, said = self.converted(box(), box(), name="vehicles\\ghost\\ghost")
        self.assertPlaces(written, box())
        self.assertEqual(said, "")


if __name__ == "__main__":
    unittest.main()
