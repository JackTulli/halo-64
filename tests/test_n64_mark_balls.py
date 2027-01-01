"""The marks on the level (n64_paint.c): a mark whose ball lies wholly outside one side of the view is left out before its vertices are
worked out, and one wholly inside is not clipped. The file itself is compiled for this machine with stand-ins for the N64's libraries
that write down every call. Marks and views by chance are drawn twice, with the balls and with every mark asked vertex by vertex, and
with the triangles sent by the file's own draw_fan and by the library's rdpq_triangle: each call and each number that the RSP holds
when it draws a triangle must be the same. Faults put in on purpose must be found."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAINT = ROOT / 'port/n64/src/n64_paint.c'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

LIBRARY = r'''
#pragma once
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef struct { void *buffer; int format; } surface_t;
typedef struct { unsigned char r, g, b, a; } color_t;
enum { TILE0, FMT_IA8, FMT_I4, ZMODE_STANDARD, FILTER_BILINEAR, RDPQ_BLENDER_MULTIPLY };
enum { RDPQ_OVL_ID = 0xC, RDPQ_CMD_TRI_TEX_ZBUF = 0xB, RDPQ_CMD_TRIANGLE = 0x1E, RDPQ_CMD_TRIANGLE_DATA = 0x1F };
#define AUTOSYNC_TILE(n) (1 << (0 + (n)))
#define AUTOSYNC_TMEM(n) (1 << (8 + (n)))
#define AUTOSYNC_PIPE (1 << 16)
#define RGBA32(r, g, b, a) ((color_t){ (unsigned char)(r), (unsigned char)(g), (unsigned char)(b), (unsigned char)(a) })
#define TEXES(...) 0
#define RDPQ_COMBINER1(rgb, alpha) COMBINER_##rgb
#define surface_make_linear(texels, kind, w, h) ((surface_t){ (void *)(texels), kind })
/* every call, written down: what it is and its bytes */
static unsigned char *written; static size_t written_size, written_room;
static void write_down(int kind, const void *bytes, size_t size)
{
	if (written_size + size + 1 > written_room) { written_room = 2 * (written_size + size + 1); written = realloc(written, written_room); }
	written[written_size++] = (unsigned char)kind;
	__builtin_memcpy(written + written_size, bytes, size); written_size += size;
}
static long triangles;
/* the RSP's three corners, as its commands fill them and draw with them (rsp_rdpq.S: RDPQCmd_TriangleData, RDPQCmd_Triangle); what
of the RDP the library knows to be in use, which a change of it waits for */
static uint32_t corner_slots[3][6], in_use;
void __rdpq_autosync_use(uint32_t what) { in_use |= what; }
static void changed(void) { write_down('s', &in_use, 4); in_use = 0; }
static void rspq_write(int overlay, int command, uint32_t slot, uint32_t xy, uint32_t z, uint32_t rgba, uint32_t st, uint32_t w, uint32_t inverse)
{
	uint32_t words[6] = { xy, z, rgba, st, w, inverse };

	if (overlay != RDPQ_OVL_ID || command != RDPQ_CMD_TRIANGLE_DATA || slot % 32 || slot > 64) abort();
	memcpy(corner_slots[slot / 32], words, sizeof(words));
}
static void rdpq_write(int room, int overlay, int command, uint32_t what)
{
	if (overlay != RDPQ_OVL_ID || command != RDPQ_CMD_TRIANGLE) abort();
	write_down('r', &room, sizeof(room)); write_down('t', &what, sizeof(what)); write_down('v', corner_slots, sizeof(corner_slots));
	write_down('s', &in_use, 4); triangles++;
}
/* the library's own triangle (rdpq_tri.c: rdpq_triangle_rsp with TRIFMT_ZBUF_TEX) */
static int32_t fixed(float f) { return f >= 32768.f ? 0x7FFFFFFF : f < -32768.f ? (int32_t)0x80000000 : (int32_t)floor(f * 65536.f); }
static void rdpq_triangle(const float *a, const float *b, const float *c)
{
	const float *corners[3] = { a, b, c };

	__rdpq_autosync_use(AUTOSYNC_PIPE | AUTOSYNC_TILE(0) | AUTOSYNC_TMEM(0));
	for (int i = 0; i < 3; i++)
	{
		const float *v = corners[i];
		int16_t x = (int)floorf(v[0] * 4.0f), y = (int)floorf(v[1] * 4.0f), z = (int)(v[2] * 0x7FFF), s = (int)(v[3] * 32.0f), t = (int)(v[4] * 32.0f);

		rspq_write(RDPQ_OVL_ID, RDPQ_CMD_TRIANGLE_DATA, 32 * i, (uint32_t)x << 16 | (y & 0xFFFF), (uint32_t)z << 16, 0, (uint32_t)s << 16 | (t & 0xFFFF),
			fixed(1.0f / v[5]), fixed(v[5]));
	}
	rdpq_write(4 + 8 + 2, RDPQ_OVL_ID, RDPQ_CMD_TRIANGLE, 0xC000 | 0xB << 8);
}
static void rdpq_set_prim_color(color_t color) { write_down('p', &color, 4); }
static void rdpq_tex_upload(int tile, const surface_t *surface, const void *how) { (void)tile; (void)how; changed(); write_down('u', &surface->buffer, sizeof(void *)); }
static void rdpq_mode_combiner(int kind) { changed(); write_down('c', &kind, sizeof(kind)); }
static void rdpq_sync_pipe(void) {} static void rdpq_mode_begin(void) {} static void rdpq_mode_end(void) {} static void rdpq_set_mode_standard(void) {}
static void rdpq_mode_zbuf(int a, int b) { (void)a; (void)b; } static void rdpq_mode_zmode(int a) { (void)a; } static void rdpq_mode_persp(int a) { (void)a; }
static void rdpq_mode_filter(int a) { (void)a; } static void rdpq_mode_blender(int a) { (void)a; }
static void rspq_wait(void) {} static void data_cache_hit_writeback_invalidate(const void *a, unsigned long b) { (void)a; (void)b; }
'''

PROGRAM = r'''
#include <assert.h>
int n64_paint_enabled(void) { return 1; }
int n64_debug_flag(const char *name) { (void)name; return 0; }
void n64_paint_budget_reset(void) {}
static int next_steps;
int n64_render_level_nearer_steps(const float centre[3], const float normal[3]) { (void)centre; (void)normal; return next_steps; }

static unsigned long long seed = 88172645463325252ULL;
static unsigned chance(unsigned most) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return (unsigned)(seed >> 20) % most; }
static float between(float low, float high) { return low + (high - low) * (chance(1 << 24) / 16777216.f); }
static float length3(const float *v) { return sqrtf(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]); }

static void directions(float a[3], float b[3], float c[3])
{
	/* (three directions square to each other, as a camera's) */
	float l;

	do for (int k = 0; k < 3; k++) a[k] = between(-1, 1); while ((l = length3(a)) < .1f);
	for (int k = 0; k < 3; k++) a[k] /= l;
	do { for (int k = 0; k < 3; k++) c[k] = between(-1, 1);
		b[0] = a[1] * c[2] - a[2] * c[1]; b[1] = a[2] * c[0] - a[0] * c[2]; b[2] = a[0] * c[1] - a[1] * c[0]; } while ((l = length3(b)) < .1f);
	for (int k = 0; k < 3; k++) b[k] /= l;
	c[0] = a[1] * b[2] - a[2] * b[1]; c[1] = a[2] * b[0] - a[0] * b[2]; c[2] = a[0] * b[1] - a[1] * b[0];
}

/* a mark by chance: a bullet hole, a scorch mark, or the paint's large ones; at a place of its own, or on the edge of the view before */
static void make_mark(const struct n64_particle_view *view)
{
	struct n64_paint_vertex v[N64_PAINT_VERTICES] = { 0 };
	float centre[3], across[3], along[3], normal[3], size = chance(3) ? between(.02f, .4f) : between(.4f, 6.f);
	int count = 3 + chance(N64_PAINT_VERTICES - 2);

	directions(normal, across, along);
	for (int k = 0; k < 3; k++) centre[k] = between(-60, 60);
	if (view && chance(4))
	{
		/* (about one of the view's corners, edges or its middle, from just before the eye to far away) */
		float z = powf(10.f, between(-1.5f, 2.f)), x = (chance(5) - 2) * .5f, y = (chance(5) - 2) * .5f;

		/* (and small ones just before and just behind the near side, where the pull takes them through it) */
		if (!chance(3)) z = view->z_near * between(.5f, 2.5f), size = between(.001f, .02f), x *= .5f, y *= .5f;
		x = (view->center_x - view->x0) * x + between(-3, 3); y = (view->center_y - view->y0) * y + between(-3, 3);
		for (int k = 0; k < 3; k++) centre[k] = view->eye[k] + view->forward[k] * z + view->right[k] * x / (view->pixels_per_unit * view->x_scale) * z -
			view->up[k] * y / view->pixels_per_unit * z;
	}
	for (int i = 0; i < count; i++)
	{
		float turn = 6.2831853f * (i + between(0, .8f)) / count;

		for (int k = 0; k < 3; k++) v[i].position[k] = centre[k] + (across[k] * cosf(turn) + along[k] * sinf(turn)) * size;
		v[i].uv[0] = between(0, 1); v[i].uv[1] = between(0, 1);
	}
	if (!chance(400)) v[chance(count)].position[chance(3)] = chance(2) ? NAN : INFINITY;
	next_steps = chance(3) ? 0 : 2 * chance(8);
	if (chance(3))
	{
		unsigned char color[4] = { chance(256), chance(256), chance(256), chance(256) };

		n64_decal_submit(v, count, "mark", between(0, 30), between(0, 6), color);
	}
	else n64_paint_submit(v, count, chance(3));
}

static void make_view(struct n64_particle_view *view)
{
	static const float places[6][4] = { {0, 0, 320, 240}, {0, 120, 320, 240}, {160, 0, 320, 120}, {0, 0, 640, 480}, {320, 240, 640, 480}, {0, 0, 512, 240} };
	const float *place = places[chance(6)];

	memset(view, 0, sizeof(*view));
	directions(view->forward, view->right, view->up);
	for (int k = 0; k < 3; k++) view->eye[k] = between(-60, 60);
	view->x0 = place[0]; view->y0 = place[1]; view->x1 = place[2]; view->y1 = place[3];
	view->center_x = (view->x0 + view->x1) * .5f; view->center_y = (view->y0 + view->y1) * .5f;
	view->pixels_per_unit = (view->y1 - view->y0) * (chance(3) ? between(.7f, 1.4f) : between(2.f, 12.f));
	view->x_scale = chance(2) ? 1.f : between(.5f, 2.f);
	view->z_near = chance(3) ? .0625f : between(.0625f, 3.f);
	view->z_far = 1e6f; view->z_least = n64_min_f(view->z_near, .0625f) * 2.f;
	if (chance(2)) view->fog_end = between(10, 90), view->fog_start = view->fog_end * between(.2f, .9f);
	view->chunky = chance(3) == 0; view->chunky_scale = view->chunky ? .5f : 1.f;
}

int main(int count, char **arguments)
{
	int pictures = count > 1 ? atoi(arguments[1]) : 1000;
	long ways[3] = { 0 }, drawn = 0;
	struct n64_particle_view view, before;

	masks_loaded = 1;
	decals[0].offset = 1; decals[0].keys[0] = hash_text(map_hash, "mark");
	make_view(&before);
	for (int p = 0; p < pictures; p++)
	{
		unsigned char *first; size_t first_size; unsigned int seen[DECAL_SLOTS];

		decals[0].tint[3] = chance(2); decals[0].tint[0] = chance(256);
		for (int i = chance(p < 9 ? 9 : 4); i; i--) make_mark(&before);
		/* (a mark as the level's panels change: more or fewer steps of pull) */
		if (!chance(5)) mark_nearer_steps[chance(PAINT_MARKS)] = 2 * chance(20);
		n64_paint_update(between(0, .2f));
		if (chance(3)) view = before, view.eye[chance(3)] += between(-.5f, .5f); else make_view(&view);
		for (int i = 0; i < PAINT_MARKS; i++)
			if (marks[i].count) { struct paint_side sides[5]; paint_sides(&view, sides); ways[1 + ball_in_view(sides, view.eye, i)]++; }
		every_vertex = 0; written_size = 0; triangles = 0; in_use = 0; memset(corner_slots, 0xAA, sizeof(corner_slots));
		n64_paint_draw(&view);
		drawn += triangles; first_size = written_size; first = malloc(first_size + 1); memcpy(first, written, first_size); memcpy(seen, decal_seen, sizeof(seen));
		every_vertex = 1; written_size = 0; in_use = 0;
		n64_paint_draw(&view);
		if (first_size != written_size || memcmp(first, written, first_size) || memcmp(seen, decal_seen, sizeof(seen)))
		{ printf("picture %d differs: %zu bytes of calls, %zu\n", p, first_size, written_size); return 1; }
		free(first);
		before = view;
	}
	printf("outside %ld not sure %ld inside %ld triangles %ld\n", ways[0], ways[1], ways[2], drawn);
	return 0;
}
'''


@unittest.skipIf(CC is None, 'no C compiler')
class MarkBallTests(unittest.TestCase):
    def setUp(self):
        self.source = PAINT.read_text(encoding='utf-8').replace('\r\n', '\n')

    def run_c(self, source, pictures):
        header = (ROOT / 'port/n64/src/n64.h').read_text(encoding='utf-8').replace('\r\n', '\n')
        view = header[header.index('struct n64_particle_view\n'):]
        vertex = header[header.index('struct n64_paint_vertex'):]
        own = '\n'.join(['#pragma once', *re.findall(r'^#define N64_PAINT_VERTICES .*$', header, re.M), vertex[:vertex.index('};') + 2],
                         view[:view.index('\n};') + 3],
                         'static inline float n64_min_f(float a, float b) { return a < b ? a : b; }',
                         'static inline float n64_max_f(float a, float b) { return a > b ? a : b; }',
                         'int n64_paint_enabled(void); int n64_debug_flag(const char *name);',
                         'int n64_render_level_nearer_steps(const float centre[3], const float normal[3]);'])
        # the second way: no ball is asked, and the library sends the triangles
        call = 'draw_fan(projected, count);'
        self.assertEqual(source.count(call), 1)
        source = source.replace(call, 'if (!every_vertex) draw_fan(projected, count); '
                                'else for (int v = 1; v < count - 1; v++) rdpq_triangle(projected[0], projected[v], projected[v + 1]);')
        call = 'where = ball_in_view(sides, view->eye, index);'
        self.assertEqual(source.count(call), 1)
        source = source.replace(call, 'where = every_vertex ? 0 : ball_in_view(sides, view->eye, index);')
        source = source.replace('#include "n64.h"\n', '#include "n64.h"\nstatic int every_vertex;\n')
        # (the combiners by their first input: paint (0, ...), decals (TEX0, ...))
        source = re.sub(r'RDPQ_COMBINER1\(\((\w+),.*?\)\)\)', lambda m: '%d)' % (m[1] == 'TEX0'), source)
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'libdragon.h').write_text(LIBRARY)
            (Path(folder) / 'n64.h').write_text(own)
            (Path(folder) / 'program.c').write_text(source + PROGRAM)
            program = Path(folder) / 'program'
            # (the N64's CPU has no fused multiply-add)
            made = subprocess.run([CC, '-std=gnu11', '-O2', '-ffp-contract=off', '-I', folder, str(Path(folder) / 'program.c'), '-o', str(program), '-lm'],
                                  text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:4000])
            ran = subprocess.run([str(program), str(pictures)], text=True, capture_output=True, timeout=600)
            return ran.returncode, ran.stdout[-2000:] + ran.stderr[-2000:]

    def test_every_call_is_the_same(self):
        code, text = self.run_c(self.source, 60000)
        self.assertEqual(code, 0, text)
        outside, unsure, inside, triangles = map(int, re.findall(r'\d+', text))
        # (each way was gone often, and marks were drawn)
        self.assertGreater(outside, 300000, text)
        self.assertGreater(unsure, 30000, text)
        self.assertGreater(inside, 30000, text)
        self.assertGreater(triangles, 200000, text)

    def test_the_library_is_the_one_compared(self):
        """(draw_fan sends what this version's rdpq_triangle sends, and rdpq_triangle above is a copy of it)"""
        pinned = re.search(r'^LIBDRAGON_COMMIT = "(\w+)"', (ROOT / 'tools/n64/rombuilder_unix.py').read_text(encoding='utf-8'), re.M)[1]
        self.assertEqual(pinned, '39d0d6096130836a65710da6730290701d060272',
                         "libdragon changed: compare n64_paint.c's pack_corner and draw_fan, and rdpq_triangle here, with its rdpq_tri.c again")

    def test_faults_are_found(self):
        for right, wrong in (
                ('\tx -= x > x4;\n', ''),                                                              # to the right of 0 instead of down
                ('\ty -= y > y4;\n', ''),
                ('send_corner(0, &corners[0]);', ';'),                                                 # the fan's first corner not sent
                ('send_corner(32, &corners[i]);', 'if (i == 1) send_corner(32, &corners[i]);'),        # nor the one that two triangles share
                ('__rdpq_autosync_use(AUTOSYNC_PIPE', '(void)(AUTOSYNC_PIPE'),                         # the library not told
                ('sqrtf(most) * 1.001f + PAINT_BALL_SLACK', 'sqrtf(most) * 0.9f'),                     # a ball too small
                ('sides[0].inside = view->z_near * 2.02f;', 'sides[0].inside = view->z_near * 1.01f;'), # the pull forgotten
                ('view->x1 - view->center_x}', 'view->center_x - view->x1}'),                          # a side the wrong way round
                ('isfinite(square) ? n64_max_f(most, square) : INFINITY', 'n64_max_f(most, square)'),  # a place that is no number forgotten
                ('return -1;', 'return 1;'),                                                           # outside taken for inside
                ('if (distance + reach < side->outside)', 'if (distance - reach < side->outside)'),    # partly outside taken for outside
                ('if (!(distance - reach >= side->inside))', 'if (!(distance + reach >= side->inside))'), # partly inside taken for inside
                ('\tkeep_ball(next_mark);\n\tnext_mark = (next_mark + 1) % PAINT_MARKS;\n}\n\nstatic unsigned int read_be32',
                 '\tnext_mark = (next_mark + 1) % PAINT_MARKS;\n}\n\nstatic unsigned int read_be32')):  # the ball of the mark before it
            with self.subTest(wrong):
                # (the last in the file: paint_sides' own, not clip_view's)
                self.assertGreater(self.source.count(right), 0, right)
                code, text = self.run_c(wrong.join(self.source.rsplit(right, 1)), 20000)
                self.assertEqual(code, 1, text)


if __name__ == '__main__':
    unittest.main()
