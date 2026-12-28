"""The HUD's turned pictures (port/n64/src/n64_hud.c draw_rotated: the damage
arrows on the left, on the right and at the top, the navigation points past the
view's edge) take texels of their own sprite alone. Halo keeps several sprites
in one image, the split screen's damage arrow a row below the full screen's,
and the filter reads a texel past a sprite's edge. Turned by a quarter, a half
or three quarters at a texel a pixel, each pixel of a sprite of whole texels
shows the texel it covers, as in the upright picture; at an angle between, each
shows the mix of the texels round its centre, the rows where one load ends and
the next begins too. The function runs here, built for this computer, over a
model of the RDP's tile: clamped to what was loaded, the texture coordinates
those of a pixel's top left corner."""
import math
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "port/n64/src/n64_hud.c").read_text(encoding="utf-8")
HEADER = (ROOT / "port/n64/src/n64.h").read_text(encoding="utf-8")
COMPILER = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")

# image width, height, bytes a texel; the sprite's s0, t0, s1, t1, all in the drawn image's texels
PICTURES = {
    "arrow": (128, 128, 1, 0, 0, 115.5, 20), "arrow, split screen": (128, 128, 1, 0, 20, 82.5, 34.5),
    "arrow, full width": (256, 128, 1, 0, 0, 231, 20), "arrow, full width, colour": (256, 128, 2, 0, 0, 231, 20),
    "navigation point": (64, 64, 2, 17, 17, 34, 34),
    "navigation point, an edge a rounding error off": (64, 64, 2, 17.0001, 16.9999, 34.0001, 34.0001),
    "navigation point, edges between texels": (48, 64, 2, 12.75, 0, 25.5, 17),
}

PROGRAM = r"""
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
typedef int tex_format_t;
typedef struct { uint16_t width, height; tex_format_t format; } surface_t;
#define surface_get_format(s) ((s)->format)
#define TEX_FORMAT_PIX2BYTES(f, n) ((f) * (n))
enum { TILE0 };
static int TRIFMT_TEX;
static unsigned char touched[256][256];
static float shown[600][600][2];
static int l, t, r, b, loads;
static void rdpq_tex_upload_sub(int tile, const surface_t *image, const void *parms, int s0, int t0, int s1, int t1)
{
	(void)tile, (void)parms;
	if (s0 < 0 || t0 < 0 || s1 > image->width || t1 > image->height || s1 <= s0 || t1 <= t0 ||
		((image->format * (s1 - s0) + 7) & ~7) * (t1 - t0) > 4096)
		printf("bad load %d %d %d %d\n", s0, t0, s1, t1), exit(1);
	l = s0, t = t0, r = s1, b = t1, loads++;
}
static int hold(int v, int low, int high) { return v < low ? low : v >= high ? high - 1 : v; }
/* the place in the sprite that the filter mixes for one coordinate */
static float mixed(float v, int low, int high)
{
	int whole = (int)floorf(v);

	return hold(whole, low, high) + (hold(whole + 1, low, high) - hold(whole, low, high)) * (v - whole);
}
/* the pixels with their centres in the triangle */
static void cover(const float *u, const float *v, const float *w)
{
	float area = (v[0] - u[0]) * (w[1] - u[1]) - (v[1] - u[1]) * (w[0] - u[0]);

	for (int y = 0; y < 600; y++)
	{
		for (int x = 0; x < 600; x++)
		{
			float at[2][2];

			for (int i = 0; i < 2; i++)
			{
				float dx = x + 0.5f * i - u[0], dy = y + 0.5f * i - u[1];

				at[i][0] = (dx * (w[1] - u[1]) - dy * (w[0] - u[0])) / area;
				at[i][1] = (dy * (v[0] - u[0]) - dx * (v[1] - u[1])) / area;
			}
			if (at[1][0] < 0 || at[1][1] < 0 || at[1][0] + at[1][1] > 1)
				continue;
			for (int i = 0; i < 2; i++)
			{
				float c = u[2 + i] + (v[2 + i] - u[2 + i]) * at[0][0] + (w[2 + i] - u[2 + i]) * at[0][1];

				shown[y][x][i] = 1 + (i ? mixed(c, t, b) : mixed(c, l, r));
			}
		}
	}
}
/* the filter's four texels at many points of the triangle */
static void rdpq_triangle(const void *format, const float *u, const float *v, const float *w)
{
	(void)format;
	cover(u, v, w);
	for (int i = 1; i < 400; i++)
	{
		for (int k = 1; k < 400 - i; k++)
		{
			float p = i / 400.f, q = k / 400.f, o = 1 - p - q;
			int s = (int)floorf(u[2] * p + v[2] * q + w[2] * o), n = (int)floorf(u[3] * p + v[3] * q + w[3] * o);

			for (int j = 0; j < 4; j++)
				touched[hold(n + j / 2, t, b)][hold(s + j % 2, l, r)] = 1;
		}
	}
}
QUAD
HELPERS
FUNCTION
int main(int count, char **a)
{
	surface_t image = {(uint16_t)atoi(a[1]), (uint16_t)atoi(a[2]), atoi(a[3])};
	float s0 = atof(a[4]), t0 = atof(a[5]), s1 = atof(a[6]), t1 = atof(a[7]), turn = atof(a[8]) * 3.14159265f / 180.f;
	struct n64_hud_quad quad;

	memset(&quad, 0, sizeof(quad));
	for (int i = 0; i < 4; i++)
	{
		float x = i == 1 || i == 2 ? s1 - s0 : 0, y = i > 1 ? t1 - t0 : 0;

		quad.x[i] = 300 + x * cosf(turn) - y * sinf(turn);
		quad.y[i] = 300 + x * sinf(turn) + y * cosf(turn);
		quad.s[i] = i == 1 || i == 2 ? s1 : s0;
		quad.t[i] = i > 1 ? t1 : t0;
	}
	draw_rotated(&quad, &image);
	for (int y = 0; count > 9 && y < 600; y++)
		for (int x = 0; x < 600; x++)
			if (shown[y][x][0])
				printf("%d %d %.3f %.3f\n", x, y, shown[y][x][0] - 1, shown[y][x][1] - 1);
	for (int y = 0; count < 10 && y < image.height; y++)
		for (int x = 0; x < image.width; x++)
			if (touched[y][x])
				printf("%d %d\n", x, y);
	return loads ? 0 : 1;
}
"""


def part(text, pattern):
    found = re.search(pattern, text, re.S | re.M)
    assert found, pattern
    return found.group(0)


@unittest.skipIf(COMPILER is None, "no C compiler")
class Turned(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        helpers = "\n".join(part(SOURCE, rf"^static inline \w+ {name}\([^\n]*\}}$")
                            for name in ("min_f", "max_f", "floor_int", "ceil_int"))
        program = PROGRAM.replace("QUAD", part(HEADER, r"^struct n64_hud_quad\n\{.*?^\};")).replace(
            "HELPERS", helpers).replace("FUNCTION", part(SOURCE, r"^static void draw_rotated\(.*?^\}"))
        source, cls.program = Path(cls.folder.name) / "turned.c", Path(cls.folder.name) / "turned"
        source.write_text(program, encoding="utf-8")
        subprocess.run([COMPILER, "-std=gnu11", "-O2", "-o", str(cls.program), str(source), "-lm"], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_own_texels(self):
        for name, picture in PICTURES.items():
            width, height, _, s0, t0, s1, t1 = picture
            # (every texel the sprite covers by more than a rounding error)
            wanted = {(x, y) for x in range(width) for y in range(height)
                      if x + 1 > s0 + 0.01 and x < s1 - 0.01 and y + 1 > t0 + 0.01 and y < t1 - 0.01}
            for turn in (90, 180, 270, 37):
                with self.subTest(picture=name, turn=turn):
                    run = subprocess.run([str(self.program), *map(str, picture), str(turn)],
                                         capture_output=True, text=True)
                    self.assertEqual(run.returncode, 0, run.stdout[:200])
                    texels = {tuple(map(int, line.split())) for line in run.stdout.splitlines()}
                    self.assertEqual(sorted(texels - wanted), [], "texels beside the sprite")
                    self.assertEqual(sorted(wanted - texels), [], "the sprite's own texels left out")

    def test_each_pixel_its_texel(self):
        for name, picture in PICTURES.items():
            _, _, _, s0, t0, s1, t1 = picture
            if any(v != int(v) for v in (s0, t0, s1, t1)):
                continue
            for turn, cos, sin in ((90, 0, 1), (180, -1, 0), (270, 0, -1)):
                with self.subTest(picture=name, turn=turn):
                    run = subprocess.run([str(self.program), *map(str, picture), str(turn), "pixels"],
                                         capture_output=True, text=True, check=True)
                    shown = {(int(x), int(y)): (float(s), float(t)) for x, y, s, t in map(str.split, run.stdout.splitlines())}
                    # (the texel's centre, turned about the corner at 300, 300)
                    wanted = {}
                    for s in range(s0, s1):
                        for t in range(t0, t1):
                            x, y = s - s0 + 0.5, t - t0 + 0.5
                            wanted[int(300 + x * cos - y * sin), int(300 + x * sin + y * cos)] = (s, t)
                    self.assertEqual(sorted(shown), sorted(wanted), "the pixels drawn")
                    wrong = [(at, shown[at], wanted[at]) for at in wanted
                             if max(abs(shown[at][0] - wanted[at][0]), abs(shown[at][1] - wanted[at][1])) > 0.02]
                    self.assertEqual(wrong[:3], [], f"{len(wrong)} pixels show another texel")

    def test_between_texels(self):
        # (turned by an angle between, a pixel's centre lies between texels: the
        # filter needs the row before a load's first and the one after its last)
        turn = math.radians(37)
        for name, picture in PICTURES.items():
            _, _, _, s0, t0, s1, t1 = picture
            with self.subTest(picture=name):
                run = subprocess.run([str(self.program), *map(str, picture), "37", "pixels"],
                                     capture_output=True, text=True, check=True)
                wrong = []
                for x, y, *shown in (map(float, line.split()) for line in run.stdout.splitlines()):
                    x, y = x + 0.5 - 300, y + 0.5 - 300
                    centre = (s0 + x * math.cos(turn) + y * math.sin(turn), t0 + y * math.cos(turn) - x * math.sin(turn))
                    for at, value, low, high in zip(centre, shown, (s0, t0), (s1, t1)):
                        first, last = math.floor(low + 0.01), math.ceil(high - 0.01) - 1
                        if abs(value - min(max(at - 0.5, first), last)) > 0.02:
                            wrong.append((at, value))
                self.assertGreater(len(run.stdout.splitlines()), 0.9 * (s1 - s0) * (t1 - t0))
                self.assertEqual(wrong[:3], [], f"{len(wrong)} values are not the mix at the pixel's centre")


if __name__ == "__main__":
    unittest.main()
