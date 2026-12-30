"""The permanent decals laid in a level (tools/n64/level_decals.py): the team
symbols, the stripes and the numbers on a map's walls."""

import unittest
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from tools.n64 import level, level_decals
from tools.n64.level import POSITION_SCALE, LevelBuilder
from tools.n64.level_decals import (ADD_BLEND, NO_RANDOM_ROTATION, PRESERVE_ASPECT, SNAP_TO_AXIS, Decal, add_gain,
                                    lay_decal, lift_decal)
from tools.n64.level_panels import MATERIAL_NEARER

WALL, PLATE, POST = range(3)
FLAGS = NO_RANDOM_ROTATION | SNAP_TO_AXIS | PRESERVE_ASPECT
SIGN, ALPHA_BLEND = 3, 0


def square(material, y, z, size, out=0.0):
    """two triangles that look along +x: a square, its corner at (y, z), out
    from the wall"""
    corners = [(out, y + i * size, z + j * size) for i, j in ((0, 0), (1, 0), (1, 1), (0, 1))]
    v = [(c, (1.0, 0.0, 0.0), (c[1], c[2]), (0.5, 0.5, 0.5), None) for c in corners]
    return [(material, v[0], v[1], v[2]), (material, v[0], v[2], v[3])]


def triangles(*surfaces):
    """as lay_decal takes them"""
    return [(tuple(v[0] for v in t[1:4]), (1.0, 0.0, 0.0), 0) for s in surfaces for t in s]


def decal(radius=0.5, blend=ADD_BLEND, aspect=1.0):
    d = Decal(None, FLAGS, SIGN, radius, blend, SimpleNamespace(index=7), (1.0, 0.0, 0.0), 1.0)
    d.aspect = aspect
    return d


def baked(surfaces, decals):
    """the surfaces after bake_decals, the counts, the builder"""
    b = LevelBuilder.__new__(LevelBuilder)
    b.map = b.defs = None
    b.custom, b.map_name = False, "test"
    b.materials, b.material_shade, b.material_tint, b.material_terrain, b.material_uv_scale = [], [], [], [], []
    b.textures = [SimpleNamespace(colour=(0.6, 0.6, 0.6))] * 3
    b.made = []

    def texture(image, tint, fmt="IA8"):
        b.made.append((image, fmt))
        b.textures = b.textures + [SimpleNamespace(colour=tint)]
        return len(b.textures) - 1, tint
    b.decal_texture = texture
    for m in (WALL, PLATE, POST):
        b.add_material(m, 0)
    # (the plate a panel, drawn a layer nearer)
    b.materials[PLATE] = (PLATE, MATERIAL_NEARER)
    b.add_material(PLATE, 0)
    info = [list(s) for s in surfaces]
    image = Image.new("RGBA", (64, 64), (255, 255, 255, 255))
    tags = [SimpleNamespace(index=i, group_name="deca") for i in range(len(decals))]
    with mock.patch.object(level_decals, "runtime_decals", lambda *a: [
            (t, at, (-1.0, 0.0, 0.0)) for t, (d, at) in zip(tags, decals)]), \
            mock.patch.object(level_decals, "read_definition", lambda x, f, t: (decals[t.index][0], None)), \
            mock.patch.object(level_decals, "decal_image", lambda *a: (image, 1.0)):
        stats = b.bake_decals(info, None)
    return info, stats, b


class LayTests(unittest.TestCase):
    wall = triangles(square(WALL, 0.0, 0.0, 8.0))

    def corners(self, polygons):
        return {tuple(round(c, 4) + 0.0 for c in p): tuple(round(c, 4) + 0.0 for c in uv) for _, points in polygons
                for p, uv in points}

    def test_as_large_as_its_tag_says_upright_and_whole(self):
        found = self.corners(lay_decal(decal(), (0.5, 3.0, 3.0), (-1.0, 0.0, 0.0), self.wall))
        for y in (2.5, 3.5):
            for z in (2.5, 3.5):
                self.assertIn((0.0, y, z), found)
        # (each corner of the picture once)
        self.assertEqual({found[0.0, y, z] for y in (2.5, 3.5) for z in (2.5, 3.5)}, {(0, 0), (1, 0), (0, 1), (1, 1)})

    def test_a_stripe_keeps_its_shape(self):
        found = self.corners(lay_decal(decal(aspect=0.25), (0.5, 3.0, 3.0), (-1.0, 0.0, 0.0), self.wall))
        sides = sorted(max(p[k] for p in found) - min(p[k] for p in found) for k in (1, 2))
        self.assertEqual(sides, [0.25, 1.0])

    def test_cut_at_the_wall_s_edge(self):
        found = self.corners(lay_decal(decal(), (0.5, 0.2, 3.0), (-1.0, 0.0, 0.0), self.wall))
        self.assertEqual(min(p[1] for p in found), 0.0)

    def test_no_wall_within_reach(self):
        self.assertEqual(lay_decal(decal(), (1.5, 3.0, 3.0), (-1.0, 0.0, 0.0), self.wall), [])
        # (nor on a wall seen from behind)
        self.assertEqual(lay_decal(decal(), (-0.5, 3.0, 3.0), (1.0, 0.0, 0.0), self.wall), [])

    def test_in_front_of_its_wall_on_the_level_s_grid(self):
        """(a wall between two of the grid's places)"""
        wall = triangles(square(WALL, 0.0, 0.0, 8.0, 0.4 / POSITION_SCALE))
        polygons, lift, closest = lift_decal(lay_decal(decal(), (0.5, 3.0, 3.0), (-1.0, 0.0, 0.0), wall), wall,
                                             POSITION_SCALE)
        self.assertGreater(closest, 0.0)
        self.assertTrue(all(round(p[0] * POSITION_SCALE) >= 1 for _, points in polygons for p, _ in points))


class BakeTests(unittest.TestCase):
    wall = square(WALL, 0.0, 0.0, 8.0)
    post = square(POST, 6.0, 0.0, 1.0, 1.0)

    def test_drawn_nearer_than_its_wall_which_comes_first(self):
        (wall, post), stats, b = baked([self.wall, self.post], [(decal(), (0.5, 3.0, 3.0))])
        self.assertEqual((stats["baked"], stats["missed"]), (1, 0))
        self.assertEqual(wall[:2], self.wall)
        self.assertEqual(post, self.post)
        flags = {b.materials[t[0]][1] for t in wall[2:]}
        self.assertEqual(flags, {level.MATERIAL_TRANSPARENT | level.MATERIAL_DECAL_ADD | MATERIAL_NEARER})
        self.assertEqual(b.materials[WALL][1], level.MATERIAL_DECAL_HOST)
        self.assertEqual(b.materials[POST][1], 0)
        self.assertEqual([fmt for _, fmt in b.made], ["I4"])

    def test_on_a_panel_nearer_than_the_panel(self):
        plate = square(PLATE, 2.0, 2.0, 2.0, 1 / 32)
        (wall, on_plate), stats, b = baked([self.wall, plate], [(decal(), (0.5, 3.0, 3.0))])
        layers = {b.materials[t[0]][1] & 0x30 for t in on_plate[2:]}
        self.assertEqual(layers, {2 * MATERIAL_NEARER})
        # (the panel and the material that it copies are drawn one after the
        # other: both before the decals)
        self.assertEqual([b.materials[m][1] for m in (PLATE, POST + 1)],
                         [level.MATERIAL_DECAL_HOST | MATERIAL_NEARER, level.MATERIAL_DECAL_HOST])

    def test_ink_that_is_not_added(self):
        (wall,), stats, b = baked([self.wall], [(decal(blend=ALPHA_BLEND), (0.5, 3.0, 3.0))])
        self.assertEqual({b.materials[t[0]][1] for t in wall[2:]}, {level.MATERIAL_TRANSPARENT | MATERIAL_NEARER})
        self.assertEqual([fmt for _, fmt in b.made], ["IA8"])

    def test_nothing_changes_without_decals(self):
        (wall,), stats, b = baked([self.wall], [])
        self.assertEqual(wall, self.wall)
        self.assertEqual([m[1] for m in b.materials], [0, MATERIAL_NEARER, 0, 0])

    def test_a_custom_edition_map_keeps_its_marks(self):
        b = LevelBuilder.__new__(LevelBuilder)
        b.custom = True
        self.assertEqual(b.bake_decals([self.wall], None), {})

    def test_the_wall_s_colour_and_the_ink_s_stay_within_white(self):
        for ink in ((1.0, 0.1, 0.1), (0.2, 0.4, 1.0)):
            gain = add_gain(ink, (0.3, 0.3, 0.3))
            self.assertLessEqual(max(c / gain + 0.3 for c in ink), 1.0 + 1e-9)
            self.assertGreaterEqual(gain, 1.0)


if __name__ == "__main__":
    unittest.main()
