"""The panels drawn nearer (tools/n64/level_panels.py, level.py fix_panels):
thin surfaces in front of a wall, opaque ones and blended pictures."""

import unittest
from unittest import mock

from tools.n64 import level
from tools.n64.level import LevelBuilder
from tools.n64.level_panels import MATERIAL_NEARER, MATERIAL_NEARER_LAYERS, NEARER_STEPS, PICTURE_LAYERS

WALL, PLATE, STRIP, GLASS, LEDGE, GRATING = range(6)


def square(material, x, y, size, out):
    """two triangles that look along +x: a square, its corner at (y, z) =
    (x, y), out from the wall"""
    corners = [(out, x + i * size, y + j * size) for i, j in ((0, 0), (1, 0), (1, 1), (0, 1))]
    v = [(c, (1.0, 0.0, 0.0), (c[1], c[2]), (1.0, 1.0, 1.0), None) for c in corners]
    return [(material, v[0], v[1], v[2]), (material, v[0], v[2], v[3])]


def fixed(*surfaces):
    """the surfaces' materials after fix_panels, as (texture, flags); the
    counts; the builder"""
    b = LevelBuilder.__new__(LevelBuilder)
    b.map = b.defs = None
    b.custom = False
    b.materials, b.material_shade, b.material_tint, b.material_terrain, b.material_uv_scale = [], [], [], [], []
    b.overlay_of = {}
    for texture, flags in ((0, 0), (1, 0), (2, level.MATERIAL_TRANSPARENT),
                           (3, level.MATERIAL_TRANSPARENT | level.MATERIAL_BLEND), (4, 0), (5, level.MATERIAL_ALPHA_TEST)):
        b.add_material(texture, flags)
    info = [list(s) for s in surfaces]
    # (an eye can be anywhere; no wall is cut)
    with mock.patch("tools.n64.level_eyes.PossibleEyes", lambda *a: mock.Mock(return_value=True, stats={})), \
            mock.patch.object(LevelBuilder, "cut_under_panels", lambda *a: {}):
        stats = b.fix_panels(info, None, [])
    return [[b.materials[t[0]] for t in s] for s in info], stats, b


def ground_first(add_material):
    """add_material, the wall's a natural ground"""
    return lambda b, texture, flags, *more, **others: add_material(b, texture, level.MATERIAL_DETAIL if texture == WALL and not flags else flags, *more, **others)


class PictureTests(unittest.TestCase):
    """a blended picture on a wall (Gephyrophobia's strips of light)"""

    wall = square(WALL, 0.0, 0.0, 8.0, 0.0)
    # (flat on the wall once the writer has rounded both)
    strip = square(STRIP, 2.0, 2.0, 1.0, 1 / 160)

    def test_a_blended_picture_is_drawn_nearer(self):
        (wall, strip), stats, b = fixed(self.wall, self.strip)
        # (its wall is drawn before it, every other opaque surface after it)
        self.assertEqual(wall, [(0, level.MATERIAL_DECAL_HOST)] * 2)
        self.assertEqual(strip, [(2, level.MATERIAL_TRANSPARENT | PICTURE_LAYERS * MATERIAL_NEARER)] * 2)
        # (a vertex's depth is up to two steps off, the wall's and the strip's)
        self.assertGreaterEqual(PICTURE_LAYERS * NEARER_STEPS, 4)
        self.assertEqual((stats["nearer"], stats["pictures nearer"], stats["pictures not nearer"]), (0, 2, 0))

    def test_one_that_stands_out_needs_one_layer(self):
        """(its gap does the rest: a layer more would only show it through
        more of what is in front of it)"""
        for out in (1 / 64, 1 / 32):
            (wall, strip), stats, b = fixed(self.wall, square(STRIP, 2.0, 2.0, 1.0, out))
            self.assertEqual(strip, [(2, level.MATERIAL_TRANSPARENT | MATERIAL_NEARER)] * 2)
            self.assertEqual(stats["pictures nearer"], 2)

    def test_on_a_panel_it_is_nearer_than_the_panel(self):
        (wall, plate, strip), stats, b = fixed(self.wall, square(PLATE, 1.0, 1.0, 4.0, 1 / 64),
                                               square(STRIP, 2.0, 2.0, 1.0, 1 / 64 + 1 / 160))
        self.assertEqual(plate, [(1, MATERIAL_NEARER | level.MATERIAL_DECAL_HOST)] * 2)
        self.assertEqual(strip, [(2, level.MATERIAL_TRANSPARENT | (1 + PICTURE_LAYERS) * MATERIAL_NEARER)] * 2)

    def test_it_moves_no_opaque_panel(self):
        """(the plate beside it and the ledge in front are what they are
        where glass, which stays as it is, is in its place)"""
        plate = square(PLATE, 3.0, 2.0, 1.0, 1 / 32)
        ledge = square(LEDGE, 1.0, 2.0, 1.5, 1 / 8 + 1 / 64)
        glass = fixed(self.wall, square(GLASS, 2.0, 2.0, 1.0, 1 / 32), plate, ledge)
        (wall, strip, beside, front), stats, b = fixed(self.wall, square(STRIP, 2.0, 2.0, 1.0, 1 / 32), plate, ledge)
        self.assertEqual([[(t, f & ~level.MATERIAL_DECAL_HOST) for t, f in s] for s in (beside, front)], glass[0][2:])
        self.assertEqual(stats["nearer"], glass[1]["nearer"])

    def test_a_grating_in_front_is_drawn_after_it(self):
        """(1/25 to 1/10 unit out on Gephyrophobia: less than two layers
        from some distance on); every solid surface before it: a picture
        writes no depth, and what is far behind it would cover it past its
        wall's edge"""
        (wall, strip, grating, far), stats, b = fixed(self.wall, self.strip, square(GRATING, 1.0, 1.0, 4.0, 1 / 10),
                                                      square(LEDGE, 20.0, 0.0, 8.0, -9.0))
        first = lambda surface: {flags & level.MATERIAL_DECAL_HOST for _, flags in surface}
        self.assertEqual((first(wall), first(far)), ({level.MATERIAL_DECAL_HOST},) * 2)
        self.assertEqual(first(grating), {0})
        self.assertEqual(stats["pictures nearer"], 2)

    def test_on_natural_ground_nothing_is_drawn_first(self):
        """(the ground's detail is drawn over it after the opaque materials,
        and so over what lies on it)"""
        with mock.patch.object(LevelBuilder, "add_material", ground_first(LevelBuilder.add_material)):
            (wall, strip), stats, b = fixed(self.wall, square(STRIP, 2.0, 2.0, 1.0, 1 / 32))
        self.assertEqual(wall, [(0, level.MATERIAL_DETAIL)] * 2)
        # (seen from so far that its gap to the ground does not help)
        self.assertEqual(strip, [(2, level.MATERIAL_TRANSPARENT | PICTURE_LAYERS * MATERIAL_NEARER)] * 2)
        self.assertEqual(stats["pictures nearer"], 2)

    def test_only_on_an_opaque_wall(self):
        as_it_was = [(2, level.MATERIAL_TRANSPARENT)] * 2
        # on a blended surface (it writes no depth)
        (wall, sheet), stats, b = fixed(square(GLASS, 0.0, 0.0, 8.0, 0.0), self.strip)
        self.assertEqual(sheet, as_it_was)
        # most of it past the wall's edge
        (wall, sheet), stats, b = fixed(self.wall, square(STRIP, 7.75, 2.0, 1.0, 1 / 32))
        self.assertEqual(sheet, as_it_was)

    def test_glass_stays(self):
        (wall, glass), stats, b = fixed(self.wall, square(GLASS, 2.0, 2.0, 1.0, 1 / 32))
        self.assertEqual(glass, [(3, level.MATERIAL_TRANSPARENT | level.MATERIAL_BLEND)] * 2)


if __name__ == "__main__":
    unittest.main()
