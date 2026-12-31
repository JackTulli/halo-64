"""A level's finer texture coordinates (tools/n64/level.py UV_SHIFT): in its
file, and where the renderer takes them back."""

import re
import struct
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from tests.test_n64_level_mist import CC, RENDERER, builder, compiled, cut_from, flags_from, vertex
from tools.n64 import level, level_light, level_mist
from tools.n64.level import LevelBuilder, Texture

HORIZON = RENDERER.with_name("n64_horizon.h")
# texels to a side of the levels' one texture
SIDE = 64


class FileTests(unittest.TestCase):
    """a level's file (level.py write)"""

    def write(self, surfaces, custom=False, overlay=False, width=SIDE):
        b = LevelBuilder(types.SimpleNamespace(name="chillout", tag=builder().map.tag), None, "chillout", "", 0)
        b.custom, b.detail_tint, b.greyscale = custom, builder().detail_tint, True
        b.textures = [Texture("grey", width, SIDE), Texture("detail", SIDE, SIDE)]

        def build(bsp_tag):
            grey = b.add_material(0, level.MATERIAL_DOUBLE)
            if overlay:
                b.overlay_of[grey] = b.add_material(1, level.MATERIAL_OVERLAY)
            return [([i], [0]) for i in range(len(surfaces))], [[(grey,) + t for t in s] for s in surfaces]

        b.build, b.bake_decals = build, lambda surface_info, bsp_tag: {}
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(level_mist, "read", return_value=None), \
                mock.patch.object(level_light, "light_walls", return_value={}):
            b.out_dir = Path(folder)
            stats = b.write(Path(folder) / "level.lvl", None)
            return (Path(folder) / "level.lvl").read_bytes(), stats

    def coordinates(self, data):
        """by a batch's material (texture, flags): each corner's place and its
        coordinates in texels, as the renderer takes them"""
        batches, = struct.unpack_from(">H", data, 18)
        textures, materials, _, batch_at, vertices = struct.unpack_from(">5I", data, 20)
        shift = data[64] if textures >= 68 else 0
        out = {}
        for i in range(batches):
            material, count, _, first = struct.unpack_from(">HBBI", data, batch_at + 24 * i)
            texture, flags = struct.unpack_from(">hH", data, materials + 4 * material)
            steps = 32 << (0 if flags & (level.MATERIAL_TILED | level.MATERIAL_COARSE_UV) else shift)
            for k in range(count):
                at = vertices + (first + k // 2) * 32
                x, y, _ = struct.unpack_from(">3h", data, at + 8 * (k % 2))
                st = struct.unpack_from(">2h", data, at + 24 + 4 * (k % 2))
                out.setdefault((texture, flags), []).append(((x / 64, y / 64), [c / steps for c in st]))
        return out

    def furthest(self, found):
        """how far, in texels, a corner's coordinates are from its place's,
        whole repeats (a batch's are centred on one) left out"""
        return max(abs((c - p * SIDE + SIDE / 2) % SIDE - SIDE / 2) for place, st in found
                   for c, p in zip(st, place))

    # (corners on the file's grid of 1/64 unit, but not their coordinates)
    NEAR = [(vertex(0.25 + 8 * i, 0.125, 0), vertex(3.5 + 8 * i, 0.375, 0), vertex(1 + 8 * i, 2.75, 0)) for i in range(3)]

    def test_twice_as_fine_and_the_same_texels(self):
        data, stats = self.write([self.NEAR])
        self.assertEqual((struct.unpack_from(">I", data, 20)[0], tuple(data[64:68])), (68, (level.UV_SHIFT, 0, 0, 0)))
        (key, found), = self.coordinates(data).items()
        self.assertEqual((key, self.furthest(found)), ((0, level.MATERIAL_DOUBLE), 0.0))
        self.assertNotIn("coarse triangles", stats)
        # (a coordinate between two of the old steps is there now)
        between = [(vertex(0, 0, 0), vertex(1, 0, 0), vertex(0, 1 + 1 / (64 * SIDE), 0))]
        ends = {st[1] for _, st in self.coordinates(self.write([between])[0])[0, level.MATERIAL_DOUBLE]}
        self.assertEqual(max(ends) - min(ends), SIDE + 1 / 64)

    def test_a_custom_edition_level_is_as_before(self):
        data, _ = self.write([self.NEAR], custom=True)
        self.assertEqual(struct.unpack_from(">I", data, 20)[0], 64)
        with mock.patch.object(level, "UV_SHIFT", 0):
            self.assertEqual(self.write([self.NEAR])[0], data)

    def test_a_triangle_too_wide_keeps_the_old_steps(self):
        """its coordinates would be cut off at the end of s10.5's range: a copy
        of its material, and of that one's overlay, says that they are coarser.
        Without that they are found cut off"""
        wide = [tuple(vertex(*c, 0) for c in ((0, 3 * i), (width, 3 * i + 0.5), (0, 3 * i + 1)))
                for i, width in enumerate((4, 14.6875, 15.1875, 25.25))]
        for overlay in (False, True):
            data, stats = self.write([wide], overlay=overlay)
            found = self.coordinates(data)
            self.assertEqual(stats["coarse triangles"], 2)
            layers = [(0, level.MATERIAL_DOUBLE), (1, level.MATERIAL_OVERLAY)][:1 + overlay]
            self.assertEqual({key: {place[0] for place, _ in v} for key, v in found.items()},
                             {(t, f | c): {0.0, *widths} for t, f in layers for c, widths in
                              ((0, (4.0, 14.6875)), (level.MATERIAL_COARSE_UV, (15.1875, 25.25)))})
            for key, corners in found.items():
                self.assertLess(self.furthest(corners), 1 / 16 + 1e-9, key)
        with mock.patch.object(LevelBuilder, "fits_finer", lambda *_: True):
            (_, corners), = self.coordinates(self.write([wide])[0]).items()
            self.assertGreater(self.furthest(corners), 1)

    def test_no_batch_is_cut_off(self):
        """many small triangles in a row: a batch ends before its coordinates
        leave the range. A texture of 256 texels comes to it within the extent
        that a batch may have: not every batch as wide as that fits"""
        row = [(vertex(i / 4, 0, 0), vertex(i / 4 + 0.1875, 0.5, 0), vertex(i / 4, 1, 0)) for i in range(75)]
        ends = lambda **size: max(abs(st[0]) for _, st in self.coordinates(self.write([row], **size)[0])[
            0, level.MATERIAL_DOUBLE])
        end = 32767 / 64
        self.assertLess(ends(), end)
        self.assertLess(ends(width=256), end)
        with mock.patch.object(LevelBuilder, "fits_finer", lambda *_: True):
            self.assertLess(ends(), end)
            self.assertGreaterEqual(ends(width=256), end)


@unittest.skipUnless(CC, "no C compiler")
class DrawTests(unittest.TestCase):
    """the renderer's own lines, compiled for this machine"""

    def setUp(self):
        self.source = RENDERER.read_text(encoding="latin-1")

    def test_a_file_without_the_shift(self):
        """the header's byte counts only where the file has the room for it"""
        line, = re.findall(r"^\tlevel\.uv_shift = .*;$", self.source, re.M)
        harness = """
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
struct level_header { char magic[20]; uint32_t textures_offset; char rest[40]; uint8_t uv_shift, mist[3]; };
static struct { uint8_t uv_shift; struct level_header *header; } level;
int main(int count, char **at)
{
	struct level_header header = { .textures_offset = atoi(at[1]), .uv_shift = atoi(at[2]) };

	level.header = &header;
%s
	printf("%%d %%d", (int)sizeof(header), level.uv_shift);
}
"""
        for offset, byte, shift in ((68, 1, 1), (64, 1, 0), (68, 0, 0)):
            self.assertEqual(compiled(harness % line, offset, byte), f"68 {shift}")

    def test_which_materials_are_coarser(self):
        """the converter's rule (material_shift) and the renderer's agree"""
        code = cut_from(self.source, "static int material_tile_shift(const struct level_material *material)\n{")
        harness = "#include <stdio.h>\n#include <stdlib.h>\n" + flags_from(self.source) + """
#define MATERIAL_COARSE_UV MATERIAL_SKY
struct level_material { int texture, flags; };
static struct { int uv_shift; } level = { 1 };
""" + code + """
int main(int count, char **at)
{
	for (int i = 1; i < count; i++)
		printf("%d ", material_tile_shift(&(struct level_material){ 0, atoi(at[i]) }));
}
"""
        b = builder()
        b.uv_shift, b.material_size = 1, {}
        flags = [0, level.MATERIAL_DOUBLE, level.MATERIAL_DETAIL, level.MATERIAL_DETAIL | level.MATERIAL_TILED,
                 level.MATERIAL_DOUBLE | level.MATERIAL_COARSE_UV, level.MATERIAL_OVERLAY, level.MATERIAL_TRANSPARENT]
        b.materials = [(0, f) for f in flags]
        shifts = [int(s) for s in compiled(harness, *flags).split()]
        self.assertEqual(shifts, [b.material_shift(m) for m in range(len(flags))])
        self.assertEqual(shifts, [1, 1, 1, 0, 0, 1, 1])
        self.assertRegex(self.source, r"#define MATERIAL_COARSE_UV MATERIAL_SKY\n")
        self.assertIn(f"\tMATERIAL_SKY = {level.MATERIAL_COARSE_UV},", self.source)

    def tiles(self, code, sizes, shift, distance):
        """what the RDP draws of a texture with these levels at a distance (the
        texels between two pixels, the level of detail's two times two):
        (its level, texels of that level for each of the first one's)"""
        harness = """
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
typedef int rdpq_tile_t;
typedef struct { void *buffer; int width, height, level; } surface_t;
typedef struct { struct { float repeats; int scale_log; } s, t; } rdpq_texparms_t;
typedef struct { int count, size[8]; } sprite_t;
#define REPEAT_INFINITE 2048
#define DETAIL_SMALLEST 16
enum { TILE0 };
static struct { int level, scale; } tile[8];
static int last;
static surface_t sprite_get_lod_pixels(sprite_t *s, int i)
{ return i < s->count ? (surface_t){ s, s->size[i], s->size[i], i } : (surface_t){ 0 }; }
#define sprite_get_pixels(s) sprite_get_lod_pixels(s, 0)
#define rdpq_sync_load()
#define rdpq_tex_multi_begin()
#define rdpq_tex_multi_end()
static void rdpq_tex_reuse(int t, rdpq_texparms_t *p) { tile[t].level = last, tile[t].scale = p->s.scale_log; }
static void rdpq_tex_upload(int t, surface_t *s, rdpq_texparms_t *p) { last = s->level, rdpq_tex_reuse(t, p); }
""" + code + """
int main(int count, char **at)
{
	sprite_t sprite = { count - 3 };
	int shift = atoi(at[1]), distance = atoi(at[2]), levels, t = 0;

	for (int i = 3; i < count; i++)
		sprite.size[i - 3] = atoi(at[i]);
	levels = detail_upload(&sprite, DETAIL_SMALLEST, shift);
	/* (the level of detail, of the coordinates as they are) */
	for (distance <<= shift; distance > 1; distance >>= 1)
		t++;
	t = t < levels - 1 ? t : levels - 1;
	printf("%d %g", tile[t].level, (double)(1 << shift) / (1 << tile[t].scale));
}
"""
        return compiled(harness, shift, distance, *sizes)

    def test_a_detail_map_keeps_its_levels(self):
        """each level of a detail map at the distance where it was. Without the
        first level's second tile they came nearer by one"""
        code = cut_from(self.source, "static int detail_upload(sprite_t *sprite, int smallest, int shift)\n{")
        fault = code.replace("levels <= shift", "levels < shift")
        self.assertNotEqual(code, fault)
        for sizes in ((64, 32, 16, 8), (32, 16), (64,)):
            same = [self.tiles(code, sizes, 0, d) == self.tiles(code, sizes, 1, d) for d in (1, 2, 4, 8)]
            self.assertEqual(same, [True] * 4, sizes)
        self.assertNotEqual(self.tiles(fault, (64, 32, 16), 1, 2), self.tiles(code, (64, 32, 16), 0, 2))
        self.assertEqual(self.tiles(code, (64, 32, 16), 1, 2), "1 0.5")

    def test_every_place_that_loads_a_level_texture(self):
        """takes its tile by the shift (the ground mist's floor by its own:
        record_mist_floor)"""
        for source, count in ((self.source, 1), (HORIZON.read_text(encoding="latin-1"), 1)):
            uploads = re.findall(r"upload_sprite\(level\.sprites\[.*?\}\);", source, re.S)
            self.assertEqual([u.count(".scale_log = shift") for u in uploads], [2] * count)
        details = re.findall(r"detail_upload\((?!sprite_t).*", self.source)
        self.assertEqual([d.count("material_tile_shift(material)") for d in details], [1, 1])


if __name__ == "__main__":
    unittest.main()
