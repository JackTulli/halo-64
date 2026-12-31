"""The zoomed views' texture files (assets/hudzoom, written by
tools/n64/hudzoom/hud_zoom_gen.py) and their reader (port/n64/src/n64_hud_zoom.c),
which draws no scope where it cannot read them: its code runs here, built for
this computer, on the files. And they are what the generator writes."""
import importlib.util
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "port/n64/src"
FILES = ROOT / "assets/hudzoom"
COMPILER = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")

# the displays the HUD draws in: width, height, WIDESCREEN's squeeze -> narrow (WIDESCREEN's file): 0 or 1
DISPLAYS = {(320, 240, 1.0): 0, (640, 240, 1.0): 0, (640, 480, 1.0): 0, (320, 240, 0.75): 1,
            (640, 240, 0.75): 1, (424, 240, 1.0): 1, (640, 480, 0.75): 1}

# what the module takes from libdragon and the program: its reads are real, its draws are none
LIBDRAGON = """
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef enum { FMT_I4 = 4, FMT_IA4 = 4, FMT_I8 = 8, FMT_IA8 = 8 } tex_format_t;
typedef struct { uint16_t width, height, stride; void *buffer; } surface_t;
static inline surface_t surface_make(void *buffer, tex_format_t format, int width, int height, int stride)
{ return (surface_t){width, height, stride, buffer}; }
typedef struct { struct { float repeats; } s, t; } rdpq_texparms_t;
enum { TILE0, FILTER_POINT, FILTER_BILINEAR, DITHER_NONE_BAYER };
#define REPEAT_INFINITE 2048
#define SOM_ALPHACOMPARE_MASK 0
#define SOMX_ALPHACOMPARE 0
#define SOM_ALPHACOMPARE_THRESHOLD 0
#define RDPQ_COMBINER_FLAT 0
#define RDPQ_COMBINER1(...) 0
#define RDPQ_BLENDER_MULTIPLY 0
#define RGBA32(r, g, b, a) 0
#define color_from_packed32(c) 0
#define rdpq_sync_pipe()
#define rdpq_mode_begin()
#define rdpq_mode_end()
#define rdpq_set_mode_standard()
#define rdpq_mode_filter(f) ((void)(f))
#define rdpq_mode_combiner(c)
#define rdpq_mode_blender(b)
#define rdpq_mode_alphacompare(a)
#define rdpq_mode_dithering(d)
#define __rdpq_mode_change_som(a, b)
#define rdpq_set_blend_color(c)
#define rdpq_set_prim_color(c)
#define rdpq_tex_upload(tile, surface, parms)
#define rdpq_fill_rectangle(...) ((void)0)
#define rdpq_texture_rectangle_scaled(...) ((void)0)
#define rspq_wait()
#define data_cache_hit_writeback_invalidate(p, n)
#define memalign(a, n) malloc(n)
static FILE *test_open(const char *path, const char *mode);
#define fopen test_open
"""
PROGRAM = """
#include "n64_hud_zoom.c"
#undef fopen
static int width, height;
static float squeeze;
static char opened[64];
static FILE *test_open(const char *path, const char *mode)
{
	char name[1024];

	snprintf(opened, sizeof(opened), "%s", strrchr(path, '/') + 1);
	snprintf(name, sizeof(name), "%s/%s", FOLDER, opened);
	return fopen(name, mode);
}
void n64_render_hud_size(int *w, int *h) { *w = width; *h = height; }
float n64_render_hud_squeeze(void) { return squeeze; }
void n64_hud_forget_recordings(void) {}
void n64_hud_state_lost(void) {}
void n64_hud_view_rect(int rect[4]) { rect[0] = rect[1] = 0; rect[2] = width; rect[3] = height; }
int n64_hud_zoom_shade(void) { return 0; }
int n64_heap_has(unsigned long bytes) { return 1; }
unsigned long n64_heap_free(void) { return 1 << 20; }
int main(int count, char **args)
{
	for (int i = 1; i + 3 < count; i += 4)
	{
		int many = atoi(args[i + 3]), ready;

		width = atoi(args[i]), height = atoi(args[i + 1]), squeeze = (float)atof(args[i + 2]);
		opened[0] = 0;
		ready = n64_hud_zoom_entries.prepare(many, 0);
		printf("%s %d", opened, ready);
		/* what scope() and reticle() draw from: the circle, the window's corner (3 and 4 players have the small one
		alone), its side frames, the reticles */
		for (int split = many; ready && split < 2; split++)
			ready = texture(ZOOM_TEXTURE_CIRCLE) && texture(split ? ZOOM_TEXTURE_CORNER_SPLIT : ZOOM_TEXTURE_CORNER) &&
				texture(ZOOM_TEXTURE_LADDER) && texture(ZOOM_TEXTURE_ATLAS);
		printf(" %d\\n", ready);
		n64_hud_zoom_entries.release();
	}
	return 0;
}
"""


@unittest.skipUnless(COMPILER, "no C compiler")
class ZoomedViewsFiles(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def read(self, files):
        """{file name: (it was taken, every picture of a scope is in it)} of the displays, 1 or 2 and 3 or 4 players"""
        (self.work / "libdragon.h").write_text(LIBDRAGON)
        for name in ("malloc.h", "n64_debug_flags.h"):
            (self.work / name).write_text("")
        (self.work / "a.c").write_text(PROGRAM)
        subprocess.run([COMPILER, "-w", f'-DFOLDER="{files}"', "-I", self.work, "-I", SOURCE, self.work / "a.c", "-o",
                        self.work / "a"], check=True)
        modes = [(w, h, squeeze, many) for w, h, squeeze in DISPLAYS for many in (0, 1)]
        out = subprocess.run([self.work / "a", *(str(v) for mode in modes for v in mode)], check=True,
                             capture_output=True, text=True).stdout.splitlines()
        self.assertEqual([line.split()[0] for line in out], [f"zoom{DISPLAYS[mode[:3]]}{mode[3]}.bin" for mode in modes])
        return {name: (int(ready), int(whole)) for name, ready, whole in map(str.split, out)}

    def test_every_file_is_taken(self):
        self.assertEqual(self.read(FILES), {path.name: (1, 1) for path in FILES.glob("*.bin")})
        self.assertEqual(len(list(FILES.glob("*.bin"))), 4)

    def test_a_file_cut_short_or_of_other_tables_is_refused(self):
        for change in (lambda d: d[:-8], lambda d: d[:5] + bytes([d[5] ^ 1]) + d[6:], lambda d: b"H64T" + d[4:]):
            for path in FILES.glob("*.bin"):
                (self.work / path.name).write_bytes(change(path.read_bytes()))
            self.assertEqual(set(self.read(self.work).values()), {(0, 0)})


@unittest.skipUnless(importlib.util.find_spec("numpy"), "no numpy")
class Generator(unittest.TestCase):
    def test_the_tree_holds_what_it_writes(self):
        with tempfile.TemporaryDirectory() as temp:
            header, sheet = Path(temp, "data.h"), Path(temp, "art.py")
            subprocess.run([sys.executable, "-B", ROOT / "tools/n64/hudzoom/hud_zoom_gen.py", "--fs", temp, "--header", header,
                            "--sheet", sheet], check=True, capture_output=True)
            self.assertEqual({path.name: path.read_bytes() for path in Path(temp, "hudzoom").iterdir()},
                             {path.name: path.read_bytes() for path in FILES.iterdir()})
            self.assertEqual(header.read_text(), (SOURCE / "n64_hud_zoom_data.h").read_text())
            self.assertEqual(sheet.read_text(), (ROOT / "tools/n64/hud_reticle_art.py").read_text())


if __name__ == "__main__":
    unittest.main()
