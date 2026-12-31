"""A level's grey textures stretched from their darkest texel to their
brightest (tools/n64/level.py stretch_greys): more of the 16 levels, the same
light."""

import random
import struct
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from tests import test_n64_level_mist as mist
from tools.n64 import level, level_light, level_mist
from tools.n64.level import LevelBuilder, Texture, grey_base
from tools.n64.level_horizon import Surfaces

HORIZON = mist.RENDERER.with_name("n64_horizon.h")
# a rock's greys, as Blood Gulch's (43 to 127)
ROCK = Image.new("L", (32, 32))
ROCK.putdata([43 + (x * 7 + y * 13) % 85 for y in range(32) for x in range(32)])


class BaseTests(unittest.TestCase):
    """from which grey a texture is stretched (grey_base)"""

    def test_the_rock_of_blood_gulch(self):
        self.assertEqual(grey_base(43, 127, 1.0), 43)

    def test_only_where_it_gains_two_levels(self):
        self.assertEqual([grey_base(low, 200, 0.2) for low in (0, 13, 20, 21, 40)], [0, 0, 20, 21, 40])

    def test_no_more_than_half_of_the_brightest(self):
        """(the offset is a share of the stretch, of 255)"""
        self.assertEqual(grey_base(180, 200, 0.5), 100)

    def test_not_under_a_light_that_would_be_cut_off(self):
        """a base under a third of the brightest needs a darker light, for the
        vertices carry it doubled. The light over DOUBLE_SHADE_LIMIT is cut
        off with or without the stretch"""
        self.assertEqual([grey_base(40, 200, light) for light in (0.5, 0.62, 0.63, 2.0)], [40, 40, 0, 0])
        chance = random.Random(3)
        taken = 0
        for _ in range(2000):
            top = chance.randint(2, 255)
            low, light = chance.randint(0, top - 1), chance.uniform(0, 1.5)
            base = grey_base(low, top, light)
            if not base:
                continue
            taken += 1
            self.assertLessEqual(base, low)
            self.assertLessEqual(round(255 * base / (top - base)), 255)
            self.assertLessEqual(2 * min(light, level.DOUBLE_SHADE_LIMIT / 255) * (top - base) / top, 1)
        self.assertGreater(taken, 200)

    def test_the_brightest_stays_white(self):
        """the combiner's numbers have 9 bits: from 384 (1.5) they turn into
        black. The brightest texel under the most light that a vertex can have,
        with every offset"""
        times = lambda a, b: (a * (b + (b >> 7)) + 128) >> 8
        most = 0
        for top in range(2, 256):
            for base in range(1, top // 2 + 1):
                light = min(255, int(level.DOUBLE_SHADE_LIMIT * 2 * (top - base) / top))
                most = max(most, times(255, light) + times(light, round(255 * base / (top - base))))
        self.assertEqual(most, 383)


class FileTests(unittest.TestCase):
    """a level's file and its sprites (level.py write)"""

    # by light: a wall's three corners
    LIGHTS = (0.1, 0.35, 0.7), (0.74, 0.5, 0.9)

    def write(self, custom=False, gain=level.GREY_STRETCH_GAIN, base=None, slide=None, picture=ROCK):
        """(the file, its sprites by name, those in use)"""
        b = LevelBuilder(types.SimpleNamespace(name="chillout", tag=mist.builder().map.tag), None, "chillout", "", 0)
        b.custom, b.detail_tint, b.greyscale = custom, mist.builder().detail_tint, True
        top = max(picture.getdata())
        b.textures, b.greys = [Texture("first", 32, 32)], {0: (picture, top, False)}
        b.used_textures.add("first")
        sprites = {"first": level.dithering.grey_steps(picture, top, 15)}
        if slide:
            b.slides[0] = slide

        def build(bsp_tag):
            rock = b.add_material(0, level.MATERIAL_DOUBLE, top / 255)
            # (corners of a triangle each: none shared)
            walls = [[(rock, *(mist.vertex(9 * i + x, y, 0, (light,) * 3) for (x, y), light in
                               zip(((0, 0), (4, 0), (0, 4)), lights)))] for i, lights in enumerate(self.LIGHTS)]
            return [([i], [0]) for i in range(len(walls))], walls

        def make_sprite(png, fmt, mipmaps=False):
            with Image.open(png) as image:
                sprites["second"] = image.copy()
            b.used_textures.add("second")
            return "second"

        b.build, b.bake_decals, b.make_sprite = build, lambda surface_info, bsp_tag: {}, make_sprite
        rule = mock.patch.object(level, "grey_base", (lambda *_: base) if base is not None else grey_base)
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(level_mist, "read", return_value=None), \
                mock.patch.object(level_light, "light_walls", return_value={}), rule, \
                mock.patch.object(level, "GREY_STRETCH_GAIN", gain):
            b.out_dir = Path(folder)
            b.write(Path(folder) / "level.lvl", None)
            return (Path(folder) / "level.lvl").read_bytes(), sprites, b.used_textures

    def drawn(self, data, sprites, forget=False):
        """by corner of the level's triangles: the colour of each texel on it,
        as record_material draws it"""
        batches, = struct.unpack_from(">H", data, 18)
        textures, _, _, batch_at, vertices = struct.unpack_from(">5I", data, 20)
        slides, = struct.unpack_from(">H", data, 58)
        offsets = dict(struct.unpack_from(">h4xB", data, batch_at + 24 * batches + 8 * i) for i in range(slides))
        offset = offsets.get(0, 0) / 255
        texels = [v / 255 for v in sprites[data[textures:textures + 24].split(b"\0")[0].decode()].getdata()]
        found = {}
        for i in range(batches):
            _, count, _, first = struct.unpack_from(">HBBI", data, batch_at + 24 * i)
            for k in range(count):
                at = vertices + (first + k // 2) * 32
                light = data[at + 16 + 4 * (k % 2)] / 255
                found[struct.unpack_from(">2h", data, at + 8 * (k % 2))] = [
                    light * (t + offset * (not forget)) if offset else 2 * light * t for t in texels]
        return found

    def test_the_same_light_and_more_levels(self):
        old = self.write(gain=99)
        new = self.write()
        self.assertEqual((old[2], new[2]), ({"first"}, {"second"}))
        self.assertEqual([len(set(s.getdata())) for s in (old[1]["first"], new[1]["second"])], [11, 16])
        before, after = self.drawn(*old[:2]), self.drawn(*new[:2])
        self.assertEqual(before.keys(), after.keys())
        self.assertEqual(len(after), 6)
        greys = list(ROCK.getdata())
        for place, light in zip(sorted(after), (self.LIGHTS[0][0], self.LIGHTS[0][2], self.LIGHTS[0][1],
                                                self.LIGHTS[1][0], self.LIGHTS[1][2], self.LIGHTS[1][1])):
            # (cut off at DOUBLE_SHADE_LIMIT by the texture's brightest)
            light = min(light * 127 / 255, level.DOUBLE_SHADE_LIMIT / 255) * 255 / 127
            true = [2 * light * g / 255 for g in greys]
            mean = sum(true) / len(true)
            for drawn, half_a_step in ((before[place], 127 / 30), (after[place], 84 / 30)):
                self.assertAlmostEqual(sum(drawn) / len(drawn), mean, delta=0.01)
                self.assertLess(max(abs(a - b) for a, b in zip(drawn, true)), 2 * light * half_a_step / 255 + 0.012)
        # (the texel's part forgotten by a renderer: found)
        dark = self.drawn(*new[:2], forget=True)
        self.assertGreater(max(sum(before[p]) - sum(dark[p]) for p in dark) / len(greys), 0.1)

    def test_a_base_that_the_light_does_not_allow_is_cut_off(self):
        """grey_base's answer matters: with a base of a fifth under a bright
        light the vertices are cut off, the wall darker"""
        picture = ROCK.point(lambda v: 40 + (v - 43) * 160 // 84)
        light = lambda look: [sum(texels) / len(texels) for _, texels in sorted(look.items())]
        old, new, wrong = (light(self.drawn(*self.write(picture=picture, **k)[:2])) for k in ({"gain": 99}, {}, {"base": 40}))
        self.assertEqual(old, new)
        self.assertGreater(max(a - b for a, b in zip(old, wrong)), 0.02)

    def test_the_offset_beside_a_slide(self):
        """one record a texture: its rates and its offset"""
        data, _, _ = self.write(slide=(5, -7))
        batches, batch_at = struct.unpack_from(">H", data, 18)[0], struct.unpack_from(">I", data, 32)[0]
        self.assertEqual(struct.unpack_from(">H", data, 58), (1,))
        self.assertEqual(struct.unpack_from(">3h2B", data, batch_at + 24 * batches),
                         (0, 5, -7, round(255 * 43 / 84), 0))

    def test_a_custom_edition_level_is_as_before(self):
        data, sprites, used = self.write(custom=True)
        self.assertEqual((data, used), (self.write(custom=True, gain=99)[0], {"first"}))
        self.assertEqual(struct.unpack_from(">H", data, 58), (0,))

    def test_the_far_hills_reader(self):
        """level_horizon.py takes light and texels as the renderer draws them:
        their product, twice, is what it was"""
        looks = []
        for data, sprites, _ in (self.write(gain=99), self.write()):
            surfaces = Surfaces(data, "")
            sprite = sprites[surfaces.textures[0][0]]
            with mock.patch("tools.n64.level_horizon.sprite_texels", return_value=(
                    32, 32, [(v / 255,) * 3 + (1,) for v in sprite.getdata()])):
                texels = [t[0] for t in surfaces.image(0)[2]]
            looks.append({place: 2 * colour[0] * sum(texels) / len(texels)
                          for _, _, corners, _ in surfaces.records for place, colour, _ in corners})
            self.assertLessEqual(max(texels), 1)
        for place, light in looks[0].items():
            self.assertAlmostEqual(looks[1][place], light, delta=0.01)


@unittest.skipUnless(mist.CC, "no C compiler")
class DrawTests(unittest.TestCase):
    """the renderer's own lines, compiled for this machine with the RDP's
    colour combiner worked out"""

    HARNESS = (mist.DrawTests.PIT_MODE.replace("#define LEVEL_MISTS 1", "#define LEVEL_MISTS 0")
               .replace("#define material_offset(m) 0\n", "")
               .replace("static int compare, update, fogged, smooth, combiner,", "static int compare, update, fogged, smooth,")
               .replace("#define RDPQ_COMBINER1(...) 2\n#define RDPQ_COMBINER2(...) 2\n", """
#include <stdint.h>
struct texture_slide { int16_t texture, s_rate, t_rate; uint8_t offset, pad; };
static float combiner, texel, shade, prim, env;
/* (a cycle holds up to 1.5: over that it wraps round) */
static float held(float x) { return x >= 1.5f ? x - 2.f : x; }
#define ONE 1.f
#define PART_(a, b, c, d) held(((a) - (b)) * (c) + (d))
#define PART(x) PART_ x
#define INPUTS float TEX0 = texel, TEX1 = 0.f, SHADE = shade, LOD_FRAC = 0.f, PRIM = prim, ENV = env, COMBINED = 0.f
#define RDPQ_COMBINER1(rgb, a) ({ INPUTS; PART(rgb); })
#define RDPQ_COMBINER2(rgb0, a0, rgb1, a1) ({ INPUTS; COMBINED = PART(rgb0); PART(rgb1); })
""").replace("#define RDPQ_COMBINER_SHADE 1", "#define RDPQ_COMBINER_SHADE shade")
               .replace("#define RDPQ_COMBINER_TEX_SHADE 2", "#define RDPQ_COMBINER_TEX_SHADE (texel * shade)")
               .replace("#define rdpq_set_env_color(...)", "#define rdpq_set_env_color(c) (env = (c))")
               .replace("#define rdpq_set_prim_color(...)", "#define rdpq_set_prim_color(c) (prim = (c))\n"
                        "#define RGBA32(r, g, b, a) ((r) / 255.f)\n#define begin_horizon_mode()\n#define RDPQ_BLENDER(...) 0")
               .replace("static struct { struct level_material *materials; void **sprites; } level;",
                        "struct texture_slide;\nstatic struct { struct level_material *materials; void **sprites; struct texture_slide *slides; "
                        "struct { int slide_count; } *header; } level;"))

    def colours(self, fault=("", ""), dim=None):
        """what is drawn of texture 0 (no offset) and texture 1 (offset 130)"""
        source = mist.RENDERER.read_text(encoding="latin-1")
        code = mist.cut_from(source, "static int material_offset(const struct level_material *material)\n{")
        if dim is None:
            code += mist.cut_from(source, "static void record_material(int index)\n{")
        else:
            code += mist.cut_from(HORIZON.read_text(encoding="latin-1"), "static void record_dimmed_material(int index, int dim)\n{")
        self.assertIn(fault[0], code)
        out = mist.compiled(self.HARNESS + mist.flags_from(source) + mist.macros_from(source) + code.replace(*fault) + """
int main(int count, char **at)
{
	struct texture_slide slides[2] = { { 7, 1, 1, 99 }, { 1, 0, 0, 130 } };
	struct level_material materials[3] = { { 0, MATERIAL_DOUBLE }, { 1, MATERIAL_DOUBLE }, { 1, 0 } };
	void *sprites[2] = { &level, &level };
	__typeof__(*level.header) header = { 2 };

	texel = 0.4f, shade = 0.6f;
	level.materials = materials, level.sprites = sprites, level.slides = slides, level.header = &header;
	for (int i = 0; i < 3; i++)
	{
		/* (the constants are set after the mode: the second time round they
		are known) */
		record(i);
		record(i);
		printf("%f ", combiner);
	}
}
""".replace("record(i)", "record_material(i)" if dim is None else f"record_dimmed_material(i, {dim})"))
        return [float(c) for c in out.split()]

    def about(self, found, wanted):
        return all(abs(a - b) < 0.004 for a, b in zip(found, wanted))

    def test_the_offset_is_added(self):
        wanted = 2 * 0.6 * 0.4, 0.6 * (0.4 + 130 / 255), 0.6 * 0.4
        self.assertTrue(self.about(self.colours(), wanted), self.colours())
        for fault in (("(SHADE, 0, PRIM, COMBINED)", "(0, 0, 0, COMBINED)"), ("return level.slides[i].offset;", "return 0;"),
                      ("material->flags & MATERIAL_DOUBLE && level.slides", "level.slides"),
                      ("rdpq_set_prim_color(RGBA32(offset, offset, offset, 255))", "(void)0")):
            self.assertFalse(self.about(self.colours(fault), wanted), fault)

    def test_the_darker_materials_beside_the_far_hills(self):
        """record_dimmed_material: as much darker with the offset as without"""
        for dim in (255, 200, 140):
            wanted = [c * dim / 255 for c in (2 * 0.6 * 0.4, 0.6 * (0.4 + 130 / 255), 0.6 * 0.4)]
            self.assertTrue(self.about(self.colours(dim=dim), wanted), (dim, self.colours(dim=dim)))
            if dim < 255:
                self.assertFalse(self.about(self.colours(("again = dim;", ""), dim), wanted))


if __name__ == "__main__":
    unittest.main()
