"""The terrain tiles (tools/n64/terrain_tiles.py) as the renderer addresses them, through the level converter's own
files: with a detail map that is not square a tile must take s in the map's width and t in its height, as the level's
vertices do. A synthetic ground, no game data or external tools."""
import math
import struct
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from tools.n64.level import MATERIAL_DETAIL, MATERIAL_TILED, POSITION_SCALE, LevelBuilder, Terrain, Texture

MAP_SIDE = 256
# the ground: SIDE x SIDE squares of SQUARE units, over a quarter of the colour map a side
SIDE, SQUARE = 6, 4.0
FIRST, SPAN = 0.1, 0.25


def ground_colour(u, v):
    """the colour map's (0..1): red rises with u, green with v, blue with both"""
    return u, v, (u + v) / 2


def place(position):
    """the colour map's (u, v) under a position (world units)"""
    return tuple(FIRST + SPAN * p / (SIDE * SQUARE) for p in position[:2])


class Sampler:
    def sample(self, uv):
        return (*ground_colour(*uv), 1.0)


class Ground(LevelBuilder):
    """a level of one tiled ground, its detail map of a given size"""

    def __init__(self, out_dir, detail, mipmapped):
        super().__init__(None, None, "synthetic", out_dir)
        self.greyscale = self.terrain_detail = self.colour_tiles = True
        image = Image.new("RGBA", (MAP_SIDE, MAP_SIDE))
        image.putdata([tuple(round(c * 255) for c in ground_colour((x + 0.5) / MAP_SIDE, (y + 0.5) / MAP_SIDE)) +
                       (255,) for y in range(MAP_SIDE) for x in range(MAP_SIDE)])
        terrain = Terrain(Sampler(), [0])
        terrain.image = image
        plain = ((1.0,) * 3, (0.0,) * 3)
        terrain.tint = (plain, plain, plain)
        self.textures = [Texture("detail", *detail, mipmapped=mipmapped)]
        self.materials = [(0, MATERIAL_DETAIL | MATERIAL_TILED)]
        self.material_shade, self.material_tint = [1.0], [(1.0, 1.0, 1.0)]
        self.material_terrain, self.material_uv_scale = [terrain], [(16.0, 16.0)]

    def build(self, bsp_tag):
        points = [[((i * SQUARE, j * SQUARE, 0.0), (0.0, 0.0, 1.0), place((i * SQUARE, j * SQUARE)),
                    (1.0, 1.0, 1.0), None) for i in range(SIDE + 1)] for j in range(SIDE + 1)]
        surfaces = []
        for j in range(SIDE):
            for i in range(SIDE):
                a, b, c, d = points[j][i], points[j][i + 1], points[j + 1][i + 1], points[j + 1][i]
                surfaces += [[(0, a, b, c)], [(0, a, c, d)]]
        return [(range(len(surfaces)), [0])], surfaces


def read_batches(path):
    """each batch's vertices: [(position in world units, (s, t) in detail texels)]"""
    data = path.read_bytes()
    count, = struct.unpack_from(">H", data, 18)
    batches, vertices = struct.unpack_from(">II", data, 32)
    out = []
    for b in range(count):
        _, used, _, pair, _ = struct.unpack_from(">HBBII", data, batches + 24 * b)
        found = []
        for k in range((used + 1) // 2):
            v = struct.unpack_from(">3hH3hHII2h2h", data, vertices + (pair + k) * 32)
            for position, st in ((v[0:3], v[10:12]), (v[4:7], v[12:14])):
                found.append(([p / POSITION_SCALE for p in position], [c / 32 for c in st]))
        out.append(found)
    return out


def read_tiles(path):
    """[(batch, [the resident tile, the big one if any])], a tile (shift s, shift t, width, height, texels)"""
    data = path.read_bytes()
    _, _, count, _, entries, resident, _, big, _ = struct.unpack_from(">4sIHHIIIII", data)
    out = []
    for e in range(count):
        batch, *codes, small_at, big_at = struct.unpack_from(">HBBBBBBII", data, entries + 16 * e)
        tiles = []
        for (s, t, size), at in ((codes[:3], resident + small_at), (codes[3:], big + big_at)):
            if size:
                w, h = 1 << (size >> 4), 1 << (size & 15)
                tiles.append((s, t, w, h, struct.unpack_from(f">{w * h}H", data, at)))
        out.append((batch, tiles))
    return out


def drawn(tile, s, t):
    """the colour the RDP draws at a batch's (s, t): shifted, wrapped, the four texels about it"""
    shift_s, shift_t, w, h, texels = tile
    x, y = s / (1 << shift_s), t / (1 << shift_t)
    x0, y0 = math.floor(x), math.floor(y)
    out = [0.0, 0.0, 0.0]
    for dy, wy in ((0, 1 - (y - y0)), (1, y - y0)):
        for dx, wx in ((0, 1 - (x - x0)), (1, x - x0)):
            texel = texels[((y0 + dy) % h) * w + (x0 + dx) % w]
            for k, down in enumerate((11, 6, 1)):
                out[k] += ((texel >> down) & 31) / 31 * wx * wy
    return out


class TerrainTileTests(unittest.TestCase):
    def convert(self, detail, mipmapped):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "levels" / "synthetic.lvl"
            Ground(folder, detail, mipmapped).write(path, None)
            return read_batches(path), read_tiles(path.with_suffix(".tiles"))

    def test_tile_at_each_vertex_has_the_colour_maps_colour(self):
        """square and not, drawn whole and (mipmapped) at a level of its own"""
        for detail, mipmapped in (((64, 64), True), ((64, 64), False), ((32, 64), False), ((64, 32), False),
                                  ((32, 64), True), ((64, 32), True)):
            with self.subTest(detail=detail, mipmapped=mipmapped):
                batches, tiles = self.convert(detail, mipmapped)
                self.assertEqual([b for b, _ in tiles], list(range(len(batches))))
                self.assertTrue(any(len(both) == 2 for _, both in tiles), "no big tile")
                worst = 0.0
                for batch, both in tiles:
                    for position, (s, t) in batches[batch]:
                        want = ground_colour(*place(position))
                        for tile in both:
                            worst = max(worst, *(abs(g - w) for g, w in zip(drawn(tile, s, t), want)))
                # (a tile's colours are 5 bits a channel: up to half of 1/31 off)
                self.assertLess(worst, 0.02)


if __name__ == "__main__":
    unittest.main()
