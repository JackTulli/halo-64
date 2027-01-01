"""The panes of glass of a level: tools/n64/glass.py with made-up panes and a made-up shader, port/n64/src/n64_glass.c compiled for
this machine, its RSP calls written down, and n64_render.c's part, which loads it. No map is needed. Faults put into the C code on
purpose must be found."""
import math
import random
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
from collections import namedtuple
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools.n64 import glass, glass_pieces

SOURCES = Path(__file__).resolve().parents[1] / 'port/n64/src'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

PRELUDE = r'''
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define T3D_SEGMENT_3 3
typedef struct { float v[3]; } T3DVec3; typedef struct { int none; } T3DFrustum;
typedef struct { int16_t posA[3]; uint16_t normA; int16_t posB[3]; uint16_t normB; uint32_t rgbaA, rgbaB; int16_t stA[2], stB[2]; } T3DVertPacked;
/* (a block: what it does, in words) */
typedef struct block { char text[900]; } rspq_block_t; static rspq_block_t *made; static int blocks;
typedef uint32_t color_t;
#define color_from_packed32(c) (c)
typedef struct { int fmt, width, height; const uint8_t *data; } surface_t;
#define surface_make_linear(d, f, w, h) ((surface_t){(f), (w), (h), (const uint8_t *)(d)})
enum { FMT_I4, FILTER_POINT, FILTER_BILINEAR, DITHER_SQUARE_SQUARE, TILE0, RDPQ_BLENDER_MULTIPLY };
enum { T3D_FLAG_DEPTH = 1, T3D_FLAG_TEXTURED = 2, T3D_FLAG_SHADED = 4, T3D_FLAG_CULL_BACK = 16 };
#define SAY(...) snprintf(made->text + strlen(made->text), sizeof(made->text) - strlen(made->text), __VA_ARGS__)
static void rspq_block_begin(void) { made = calloc(1, sizeof(*made)); blocks++; }
static rspq_block_t *rspq_block_end(void) { rspq_block_t *b = made; made = NULL; return b; }
static void rspq_block_free(rspq_block_t *b) { free(b); blocks--; }
static const T3DVertPacked *segment;
/* (the RSP reads a block's vertices up to three frames later, and from the memory behind the cache: what was written back, and what it must find there) */
static struct { const uint8_t *at; size_t size; uint8_t *copy; } behind[2000]; static int ranges;
static struct { const uint8_t *at; size_t size; uint8_t *copy; long frame; } late[4000]; static int waiting; static long frame;
static void stop(const char *why) { fprintf(stderr, "%s\n", why); exit(5); }
static uint8_t *copy_of(const void *p, size_t n) { return memcpy(malloc(n), p, n); }
static void writeback(const void *p, size_t n)
{
	int k = 0;
	while (k < ranges && (behind[k].at != p || behind[k].size != n)) k++;
	if (k == 2000) stop("too many ranges");
	if (k == ranges) ranges++; else free(behind[k].copy);
	behind[k].at = p, behind[k].size = n, behind[k].copy = copy_of(p, n);
}
static void queued(const void *p, size_t n)
{
	const uint8_t *at = p; int found = 0;
	for (int k = 0; k < ranges && !found; k++) found = behind[k].at <= at && at + n <= behind[k].at + behind[k].size && !memcmp(behind[k].copy + (at - behind[k].at), at, n);
	if (!found) stop("not written back");
	if (waiting == 4000) stop("too many panes");
	late[waiting].at = at, late[waiting].size = n, late[waiting].copy = copy_of(p, n), late[waiting++].frame = frame;
}
static void read_late(long until)
{
	int left = 0;
	for (int k = 0; k < waiting; k++)
		if (late[k].frame > until) late[left++] = late[k];
		else { if (memcmp(late[k].at, late[k].copy, late[k].size)) stop("written over"); free(late[k].copy); }
	waiting = left;
}
static void vertices(int n) { for (int k = 0; k < n; k++) { const T3DVertPacked *p = &segment[k / 2]; const int16_t *a = k & 1 ? p->posB : p->posA, *s = k & 1 ? p->stB : p->stA; printf(" %d,%d,%d,%d,%d", a[0], a[1], a[2], s[0], s[1]); } }
static void rspq_block_run(rspq_block_t *b) { int n; printf("%s", b->text); if (sscanf(b->text, "shape %d", &n) == 1) { printf(" |"); vertices(n); queued(segment, (n + 1) / 2 * sizeof(*segment)); } printf("\n"); }
#define rdpq_sync_pipe() ((void)0)
#define rdpq_sync_tile() ((void)0)
#define rdpq_sync_load() ((void)0)
#define rdpq_mode_begin() ((void)0)
#define rdpq_mode_end() ((void)0)
#define rdpq_set_mode_standard() SAY("mode")
#define rdpq_mode_persp(on) SAY(" persp %d", (int)(on))
#define rdpq_mode_filter(f) ((void)(f))
#define rdpq_mode_zbuf(test, write) SAY(" test %d write %d", (int)(test), (int)(write))
#define rdpq_mode_blender(b) SAY(" blend")
#define rdpq_mode_dithering(d) ((void)0)
#define rdpq_mode_combiner(c) SAY(" %s", c)
#define RDPQ_COMBINER1(rgb, alpha) (#rgb #alpha)
static void rdpq_set_env_color(uint32_t c) { printf("env %08x\n", c); }
static void rdpq_set_prim_color(uint32_t c) { printf("prim %08x\n", c); }
#define t3d_state_set_drawflags(f) SAY(" flags %d", (int)(f))
/* (a picture's name: a sum of its bytes) */
static void rdpq_tex_upload(int tile, const surface_t *s, void *none) { unsigned sum = 0; for (int k = 0; k < s->width * s->height / 2; k++) sum = sum * 31 + s->data[k]; SAY("load %dx%d %d %08x", s->width, s->height, s->fmt, sum); }
#define t3d_segment_placeholder(s) NULL
#define t3d_vert_load(v, first, n) SAY("shape %d", (int)(n))
#define t3d_tri_draw(a, b, c) SAY(" %d.%d.%d", (int)(a), (int)(b), (int)(c))
#define t3d_tri_sync() ((void)0)
#define t3d_segment_set(s, v) (segment = (v))
static float hidden_radius = -1.f;
static int t3d_frustum_vs_sphere(const T3DFrustum *f, const T3DVec3 *c, const float radius) { return fabsf(radius - hidden_radius) > 0.01f; }
#define data_cache_hit_writeback_invalidate(p, n) writeback(p, n)
#define data_cache_hit_writeback(p, n) writeback(p, n)
/* (a piece of the heap, its size before it and a guard behind it) */
enum { GUARD = 4096 };
static int given, refused = -1, asked;
static void *take(size_t n)
{
	uint8_t *p;
	if (asked++ == refused) return NULL;
	given++, p = calloc(1, 16 + n + GUARD); *(size_t *)p = n; memset(p + 16 + n, 0xA5, GUARD); return p + 16;
}
static void give(void *q)
{
	uint8_t *p = q;
	if (!p) return;
	p -= 16; for (int k = 0; k < GUARD; k++) if (p[16 + *(size_t *)p + k] != 0xA5) stop("past its end");
	given--; memset(p, 0xDD, 16 + *(size_t *)p + GUARD); free(p);
}
static void n64_render_forget_modes(void) { printf("forget\n"); }
static unsigned broken; unsigned char breakable_surface_extant(short k) { return !(broken >> k & 1); }
'''
MAIN = r'''
int main(int count, char **words)
{
	unsigned long clusters[1] = {0}; T3DFrustum frustum; struct n64_glass_view v = {&frustum}; char line[200];
	FILE *file = fopen(words[1], "rb"); refused = atoi(words[2]);
	if (!n64_glass_entries.load(file)) { printf("none %d %d\n", given, blocks); return 0; }
	fclose(file);
	while (fgets(line, sizeof(line), stdin))
	{
		int next = line[strlen(line) - 2] == '+'; v.views = 1; v.view = next ? v.view + 1 : 1;
		if (sscanf(line, "%f %f %f %f %x %lx %f %d", &v.eye[0], &v.eye[1], &v.eye[2], &v.fog_end, &broken, &clusters[0], &hidden_radius, &v.views) < 7) return 4;
		v.clusters = clusters[0] ? clusters : NULL; v.cluster_count = 8; v.frame += !next; frame = v.frame; read_late(frame - N64_GLASS_FRAMES);
		n64_glass_entries.draw(&v); printf("done\n");
	}
	read_late(frame); n64_glass_entries.unload(); printf("left %d %d\n", given, blocks); return 0;
}
'''
# (n64.h's part for the glass; the module's other half, test_n64_glass_pieces.py's)
BREAK = re.search(r'struct n64_glass_break\n\{.*?\n\};\n', (SOURCES / 'n64.h').read_text(encoding='latin-1').replace('\r\n', '\n'), re.S)[0]
NO_PIECES = '''
void n64_glass_pieces_load(FILE *file) { if (fgetc(file) != EOF) printf("not at the end of the shapes\\n"); }
void n64_glass_pieces_unload(void) {} void n64_glass_pieces_draw(const struct n64_glass_view *view) { printf("pieces\\n"); }
int n64_glass_pieces_begin(int surface) { return 0; } void n64_glass_pieces_end(void) {}
void n64_glass_pieces_add(const float *position, const float *velocity, const float *normal, float turned, float spin, float radius) {}
'''
HEAP = '#define malloc(n) take(n)\n#define calloc(a, b) take((size_t)(a) * (b))\n#define memalign(a, n) take(n)\n#define free(p) give(p)\n'


def source(name):
    # (what it includes is above)
    return re.sub(r'(?m)^#include .*\n', '', (SOURCES / name).read_text(encoding='latin-1').replace('\r\n', '\n'))


class Cube:
    """a shader without a map: its cube's faces one colour each, or by the place"""

    def __init__(self, tint=(0.5, 0.6, 0.7), cover=0.0):
        self.tint, self.cover, self.dirt_colour = tint, cover, (0.02, 0.02, 0.02)
        self.straight, self.grazing = (0.5, 1.0, 1.0, 1.0), (1.0, 1.0, 1.0, 1.0)
        self.faces = [(8, [(20 * face + 10 * (k % 8), 20 * (k // 8), 90) for k in range(64)]) for face in range(6)]

    mirrored, reflection = glass.Shader.mirrored, glass.Shader.reflection


def triangles(corners, tag, breakable=-1, first=0, light=(0.5, 0.5, 0.5)):
    """a square that looks to the side from which its corners go round to the left, as two of Halo's triangles, whose go round to the right"""
    a, b, c, d = corners
    normal = glass.unit(glass.cross(glass.minus(b, a), glass.minus(c, a)))
    return [glass.Triangle(tag, breakable, first + k, points, normal, light) for k, points in enumerate(([a, c, b], [a, d, c]))]


def window(x, y, z, wide=2.0, high=1.0):
    """a square in a plane of one x, its side toward -x"""
    return [(x, y + wide, z), (x, y, z), (x, y, z + high), (x, y + wide, z + high)]


TAG, OTHER, SIGN = (SimpleNamespace(address=k) for k in (1, 2, 3))
WALL = triangles(window(20.0, -5.0, -5.0, 20.0, 20.0), TAG)
BACK = window(6.0, 0.0, 0.0)[::-1]
PANES = (triangles(window(5.0, 0.0, 0.0), TAG) + triangles(window(6.0, 0.0, 0.0), TAG, first=2) + triangles(BACK, TAG, first=4) +
         triangles(window(7.0, -1.0, 0.0, 1.5, 1.2), OTHER, 3, first=6) +
         triangles([(0.0, 0.0, 3.0), (0.0, 2.0, 3.0), (2.0, 2.0, 3.0), (2.0, 0.0, 3.0)], TAG, first=8) +
         # (three with an odd number of corners)
         [triangles(window(x, 0.0, 0.0), OTHER, first=x)[1] for x in (10, 11, 12)])
LISTED = {0: {0}, 1: {0}, 2: {1}, 3: {1}, 4: {1}, 5: {1}, 6: {2}, 7: {2}}


LOOK = glass.Look((0.1, 0.2, 0.3), (0.3, 0.3, 0.3))


def made(panes=PANES, look=LOOK, listed=LISTED, pieces=b''):
    looks = {'none': look} if look else {}
    with mock.patch.object(glass, 'glass_triangles', lambda *a: panes), mock.patch.object(glass, 'surface_clusters', lambda *a: listed), \
            mock.patch.object(glass, 'Shader', lambda *a: Cube()), mock.patch.object(glass, 'LOOKS', looks), \
            mock.patch.object(glass, 'reflects', lambda builder, tag: tag is not SIGN), \
            mock.patch.object(glass_pieces, 'make', mock.Mock(side_effect=pieces) if isinstance(pieces, Exception) else lambda *a: pieces):
        return glass.make(SimpleNamespace(map=None, defs=None), None, 'none')


Pane = namedtuple('Pane', 'a b c distance x y z radius breakable vertices shape first_owner owners pairs picture')


def read(data):
    """the file's parts"""
    magic, version, panes, pictures, owners, shapes, pairs, texels, vertices, size, colour = struct.unpack_from(glass.HEAD, data)
    out = SimpleNamespace(magic=magic, version=version, pairs=pairs, colour='%08x' % colour, texels=texels, vertices=vertices, size=size)
    at = 32
    out.parts = [(glass.HEAD, 0, 1)]
    for name, fmt, count in (('panes', glass.PANE, panes), ('looks', glass.LOOK, panes if pictures else 0), ('owners', '>H', owners)):
        out.parts.append((fmt, at, count))
        setattr(out, name, [struct.unpack_from(fmt, data, at + struct.calcsize(fmt) * k) for k in range(count)])
        at += struct.calcsize(fmt) * count
    out.panes = [Pane(*p) for p in out.panes]
    out.gap = texels - at
    out.pictures = [data[texels + 2048 * k:][:2048] for k in range(pictures)]
    out.parts.append((glass.PAIR, vertices, (size - vertices) // 32))
    out.corners = [c for k in range((size - vertices) // 32) for p in [struct.unpack_from(glass.PAIR, data, vertices + 32 * k)] for c in (p[:3], p[4:7])]
    out.shapes, at = [], size
    for _ in range(shapes):
        out.shapes.append((data[at], [tuple(data[at + 2 + 3 * k:][:3]) for k in range(data[at + 1])]))
        at += 2 + 3 * data[at + 1]
    out.whole = at == len(data)
    return out


def here(data):
    """the file in this machine's order of bytes; a colour is one number to the N64"""
    out = bytearray(data)
    for fmt, at, count in read(data).parts:
        size = struct.calcsize(fmt)
        for k in range(count):
            struct.pack_into('=' + fmt[1:].replace('4B4B', 'II'), out, at + k * size, *struct.unpack_from(fmt.replace('4B4B', 'II'), data, at + k * size))
    return bytes(out)


def named(texels):
    out = 0
    for b in texels:
        out = (out * 31 + b) & 0xFFFFFFFF
    return out


class PaneTests(unittest.TestCase):
    def test_a_square_is_one_pane_and_a_side_another(self):
        panes = glass.gather(PANES)
        self.assertEqual([len(p) for p in panes], [2] * 5 + [1] * 3)
        self.assertEqual(sorted(t.surface for p in panes for t in p), [*range(10), 11, 12, 13])

    def test_near_panes_of_one_plane_are_one(self):
        near = triangles(window(5.0, 2.5, 0.0), TAG)
        far = triangles(window(5.0, 9.0, 0.0), TAG)
        self.assertEqual(len(glass.gather(PANES[:2] + near + far)), 2)
        # (what breaks alone is a pane alone; another shader's too)
        self.assertEqual(len(glass.gather(PANES[:2] + triangles(window(5.0, 2.0, 0.0), TAG, 1))), 2)
        self.assertEqual(len(glass.gather(PANES[:2] + triangles(window(5.0, 2.0, 0.0), OTHER))), 2)

    def test_what_is_behind_a_pane(self):
        pane = PANES[:2]
        # (it looks to -x, its middle is at 5, 1, 0.5)
        wall, beside, before = window(9.0, 0.0, 0.0), window(9.0, 3.0, 0.0), window(2.0, 0.0, 0.0)
        for corners, far in ((wall, 4.0), (wall[::-1], 4.0), (beside, None), (before, None)):
            solid = [(corners[0], corners[1], corners[2]), (corners[0], corners[2], corners[3])]
            self.assertEqual(glass.behind(pane, pane[0].normal, solid), far, corners)

    def test_the_sky_behind_has_its_own_colour(self):
        dark = []
        for solid in ([[(9.0, -99.0, -99.0), (9.0, 99.0, -99.0), (9.0, 0.0, 99.0)]], []):
            with mock.patch.object(glass, 'solid_triangles', lambda *a: solid):
                dark.append(read(made(PANES[:2], LOOK._replace(sky=(0.0, 0.0, 0.0)))[0]).looks[0][6:9])
        self.assertGreater(dark[0][2], dark[1][2])

    def test_near_ways_share_a_picture(self):
        def leaning(k):
            a = 2 * math.pi * k / 90
            across, out = (-math.sin(a), math.cos(a), 0.0), (9 * math.cos(a), 9 * math.sin(a), 0.0)
            return triangles([out, glass.along(out, across, 1), (*glass.along(out, across, 1)[:2], 1.0), (*out[:2], 1.0)], TAG, first=2 * k)
        _, stats = made(sum((leaning(k) for k in range(9)), []), listed={})
        self.assertEqual((stats['panes'], stats['pictures']), (9, 3))


class FileTests(unittest.TestCase):
    def test_a_level_without_glass_has_no_file(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(glass, 'glass_triangles', lambda *a: []):
            path = Path(folder) / 'map.glass'
            path.write_bytes(b'old')
            self.assertIsNone(glass.write(None, None, path, 'map'))
            self.assertFalse(path.exists())

    def triangles_of(self, file, pane):
        n, corners = file.shapes[pane.shape]
        self.assertEqual((n, max(map(max, corners)) < n), (2 * pane.pairs, True))
        return [[file.corners[2 * pane.vertices + i] for i in t] for t in corners]

    def test_the_file_holds_what_it_says(self):
        for look in (LOOK, None):
            data, stats = made(look=look)
            file = read(data)
            self.assertTrue(file.whole and 0 <= file.gap < 16)
            self.assertEqual((file.magic, file.version, len(file.panes), len(file.pictures)), (b'H64G', 1, stats['panes'], stats['pictures']))
            self.assertEqual((file.texels % 16, file.vertices % 16), (0, 0))
            found = []
            for p in file.panes:
                for t in self.triangles_of(file, p):
                    for v in t:
                        self.assertLessEqual(math.dist(v, (p.x, p.y, p.z)), p.radius + 0.01)
                    # (counter-clockwise from its side)
                    found.append((p.breakable, frozenset(t), tuple(round(q, 3) for q in glass.unit(glass.cross(glass.minus(t[1], t[0]), glass.minus(t[2], t[0]))))))
                    if look:
                        self.assertLess(math.dist(found[-1][2], p[:3]), 0.01)
                        self.assertAlmostEqual(glass.dot(p[:3], t[0]), p.distance, delta=0.5)
                    else:
                        self.assertEqual(p[:4], (0, 0, 0, -1))
            # (every triangle once, seen from its own side)
            self.assertCountEqual(found, [(t.breakable, frozenset(tuple(round(64 * q) for q in p) for p in t.points), tuple(round(q, 3) for q in t.normal))
                                          for t in PANES])

    def test_many_thin_panes_are_one(self):
        _, stats = made(look=None)
        # (what breaks is alone, the rest is near)
        self.assertEqual((stats['panes'], stats['pictures']), (2, 0))
        rows = sum((triangles(window(5.0, 3.0 * k, 3.0 * j), TAG) for k in range(20) for j in range(4)), [])
        data, stats = made(rows, None, {})
        file = read(data)
        self.assertLess(stats['panes'], 20)
        self.assertEqual(sum(len(file.shapes[p.shape][1]) for p in file.panes), 160)
        for p in file.panes:
            self.assertLessEqual(2 * p.pairs, glass.VERTICES)
            self.assertLessEqual(p.radius, 64 * glass.TOGETHER + 0.01)

    @mock.patch.object(glass, 'solid_triangles', lambda *a: [t.points for t in WALL])
    def test_a_sign_on_a_wall_is_no_pane(self):
        sign, grate = (triangles(window(x, 0.0, 0.0), SIGN) for x in (19.99, 19.0))
        self.assertIsNone(made(sign, None, {}))
        for rows in (grate, triangles(window(19.99, 0.0, 0.0), TAG)):
            self.assertEqual(made(sign + rows, None, {}), made(rows, None, {}))
            self.assertEqual(made(rows, None, {})[1]['triangles'], 2)
        # (from its other side there is no wall behind it)
        self.assertEqual(made(triangles(window(19.99, 0.0, 0.0)[::-1], SIGN), None, {})[1]['triangles'], 2)

    def test_a_shader_reflects_with_a_map(self):
        defs = SimpleNamespace(fields=lambda name: [(8, SimpleNamespace(name='diffuse map')), (24, SimpleNamespace(name='reflection map'))])
        for number, expected in ((0xFFFFFFFF, False), (0xE1740000, True)):
            data = bytes(24 + 12) + struct.pack('<I', number)
            builder = SimpleNamespace(defs=defs, map=SimpleNamespace(read=lambda at, size: data[at - 100:][:size]))
            self.assertEqual(glass.reflects(builder, SimpleNamespace(address=100)), expected)

    def test_glass_that_does_not_fit_costs_no_map(self):
        for error in (ValueError('too many'), struct.error('too much')):
            with tempfile.TemporaryDirectory() as folder, mock.patch.object(glass, 'make', mock.Mock(side_effect=error)), \
                    mock.patch('builtins.print') as told:
                path = Path(folder) / 'map.glass'
                path.write_bytes(b'old')
                self.assertIsNone(glass.write(None, None, path, 'map'))
                self.assertFalse(path.exists())
                self.assertIn('map', told.call_args[0][0])

    def test_the_pieces_are_the_files_end(self):
        whole, stats = made()
        self.assertEqual(made(pieces=b'H64P' + bytes(2044)), (whole + b'H64P' + bytes(2044), dict(stats, **{'KB of pieces': 2.0})))
        # (pieces that cannot be made cost no pane)
        with mock.patch('builtins.print') as told:
            self.assertEqual(made(pieces=ValueError('none')), (whole, stats))
            self.assertEqual(made(pieces=bytes(glass.LARGEST)), (whole, stats))
        self.assertIn('none', told.call_args[0][0])

    def test_a_file_has_a_largest_size(self):
        size = len(made()[0])
        with mock.patch.object(glass, 'LARGEST', size):
            made()
        with mock.patch.object(glass, 'LARGEST', size - 1), self.assertRaises(ValueError):
            made()

    def test_a_pane_of_too_many_corners_is_refused(self):
        with mock.patch.object(glass, 'NEAR', 1000.0), self.assertRaises(ValueError):
            made(sum((triangles(window(5.0, 3.0 * k, 0.0), TAG) for k in range(20)), []), listed={})


class LookTests(unittest.TestCase):
    """the tint and the reflection beside Halo's three passes, on one plain colour of the cube"""

    def test_the_colours_are_halos(self):
        rng = random.Random(1)
        for _ in range(200):
            shader = Cube([rng.uniform(0.3, 1.0)] * 3, rng.uniform(0.0, 0.5))
            light, mirrored, picture = [rng.random()] * 3, rng.uniform(0.0, 0.4), rng.random()
            dark, bright, opacity = glass.tinted(shader, light, (0.3, 0.3, 0.3), (mirrored,) * 3)
            for share, end in ((0.0, dark), (1.0, bright)):
                halo = (picture * shader.tint[0] + mirrored * share) * (1 - shader.cover) + shader.dirt_colour[0] * light[0]
                self.assertAlmostEqual(end[0] * opacity + picture * (1 - opacity), halo, places=6)

    def test_the_reflection_is_laid_flat(self):
        shader, normal = Cube(), glass.unit((-1.0, 0.3, 0.2))
        across, up = glass.axes(normal)
        rows = shader.reflection(normal, 16, 2.0, 1)
        for row, column in ((3, 4), (8, 8), (15, 1)):
            a, b = (column + 0.5) / 4 - 2, 2 - (row + 0.5) / 4
            v = glass.unit(tuple(across[k] * a + up[k] * b - normal[k] for k in range(3)))
            facing = glass.dot(v, normal) ** 2
            seen = [q / 255 for q in shader.mirrored(glass.along(v, normal, -2 * glass.dot(v, normal)))]
            bright = 0.5 * facing + 1 - facing
            for q, r in zip(seen, rows[row][column]):
                self.assertAlmostEqual(q * bright, r, places=6)


class Compiled(unittest.TestCase):
    """C code compiled for this machine"""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.checks, cls.count = [], 0
        for checks in ('address,undefined', 'undefined'):
            # (not every machine has them)
            try:
                if not subprocess.run([str(cls.compiled('#include <stdlib.h>\nint main(void) { free(malloc(9)); return 0; }', [f'-fsanitize={checks}']))], capture_output=True).returncode:
                    cls.checks = [f'-fsanitize={checks}']
                    break
            except AssertionError:
                pass

    @classmethod
    def compiled(cls, code, checks=None):
        cls.count += 1
        program = Path(cls.folder.name) / f'program{cls.count}'
        done = subprocess.run([CC, '-std=gnu11', '-O1', '-w', *(cls.checks if checks is None else checks), '-x', 'c', '-', '-o', str(program), '-lm'],
                              input=code, text=True, capture_output=True)
        if done.returncode:
            raise AssertionError(done.stderr[:3000])
        return program

    def faults(self, code, problems, whole, planted):
        for right, wrong in planted:
            with self.subTest(wrong=wrong):
                self.assertEqual(code.count(right), 1, right)
                self.assertIsNotNone(problems(self.compiled(whole(code.replace(right, wrong)))))


@unittest.skipIf(CC is None, 'no C compiler')
class DrawTests(Compiled):
    """n64_glass.c: which panes are drawn from where, in what order, and where the reflection's corners are"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.code = source('n64_glass.c')
        cls.files = {}
        for name, look, panes in (('look', LOOK, PANES), ('thin', None, PANES),
                                  ('many', LOOK, sum((triangles(window(5.0 + k * 7 % 40, 0.0, 0.0), TAG, first=2 * k) for k in range(40)), []))):
            data = made(panes, look, LISTED if panes is PANES else {})[0]
            cls.files[name] = read(data)
            Path(cls.folder.name, name).write_bytes(here(data))
        cls.program = cls.compiled(cls.whole(cls.code))

    @staticmethod
    def whole(code):
        return PRELUDE + HEAP + BREAK + source('n64_glass.h') + NO_PIECES + code + MAIN

    def ran(self, program, lines=(), refused=-1, name='look'):
        return subprocess.run([str(program), str(Path(self.folder.name) / name), str(refused)], input=''.join(l + '\n' for l in lines), text=True,
                              capture_output=True)

    def views(self, name, seed, count):
        rng, panes = random.Random(seed), self.files[name].panes
        for _ in range(count):
            yield (*(round(64 * rng.uniform(a, b), 2) for a, b in ((-3, 12), (-6, 8), (-2, 5))), rng.choice((0, 0, 64 * rng.uniform(1.5, 9))),
                   rng.choice((0, 1 << 3)), rng.choice((0, rng.randrange(1, 8))), rng.choice((-1.0, -1.0, rng.choice(panes).radius)))

    def wanted(self, file, x, y, z, fog=0, broken=0, clusters=0, hidden=-1.0):
        """the panes that a view must draw, the farthest first"""
        out = []
        for k, p in enumerate(file.panes):
            far = math.dist((x, y, z), (p.x, p.y, p.z))
            owners = [o for o, in file.owners[p.first_owner:p.first_owner + p.owners]]
            if (glass.dot(p[:3], (x, y, z)) - p.distance >= 0.64 and not (p.breakable == 3 and broken) and not (fog and far > fog + p.radius) and
                    abs(p.radius - hidden) > 0.01 and (not clusters or not owners or any(clusters >> o & 1 for o in owners))):
                out.append((-far, k))
        return [k for _, k in sorted(out, key=lambda q: q[0])][-32:]

    def problems(self, program):
        return self.problem_of(program, 'look', 700, 500) or self.problem_of(program, 'thin', 300, 300) or self.problem_of(program, 'many', 60, 500)

    def problem_of(self, program, name, count, least):
        file, views = self.files[name], list(self.views(name, 5, count))
        ran = self.ran(program, [' '.join('%x' % v if k in (4, 5) else str(v) for k, v in enumerate(view)) for view in views], name=name)
        if ran.returncode or not ran.stdout.endswith('left 0 0\n'):
            return 'stopped: ' + ran.stderr[:300] + ran.stdout[-100:]
        drawn = 0
        for view, text in zip(views, ran.stdout.split('done\n')):
            # (the pieces last, and after every view)
            if not text.endswith('pieces\n') or text.count('pieces\n') != 1:
                return 'the pieces'
            text = text[:-len('pieces\n')]
            lines, left = text.splitlines(), self.wanted(file, *view)
            if sum(l.startswith('shape') for l in lines) != len(left) or (lines[-1:] == ['forget']) != bool(left):
                return f'{name} {view}: not {len(left)} panes'
            picture, loaded, prim, env = None, False, None, None
            for line in lines:
                word, _, rest = line.partition(' ')
                if word == 'load':
                    # (a load that another follows, or the same again, is for nothing)
                    if loaded or rest == picture:
                        return 'a load too many'
                    picture, loaded = rest, True
                elif word == 'prim':
                    prim = rest
                elif word == 'env':
                    env = rest
                elif word == 'shape':
                    k, drawn, loaded = left.pop(0), drawn + 1, False
                    p = file.panes[k]
                    n, shape = file.shapes[p.shape]
                    corners = [tuple(map(int, v.split(','))) for v in rest.split('| ')[1].split()]
                    if [c[:3] for c in corners] != file.corners[2 * p.vertices:][:n]:
                        return 'the places'
                    if [tuple(map(int, t.split('.'))) for t in rest.split(' |')[0].split()[1:]] != shape:
                        return 'the triangles'
                    if not file.looks:
                        if (prim, picture) != (file.colour, None):
                            return 'the thin panes'
                        continue
                    across, up, dark, bright = (file.looks[k][a:b] for a, b in ((0, 3), (3, 6), (6, 9), (10, 14)))
                    if (prim, env[:6]) != (bytes(bright).hex(), bytes(dark).hex()):
                        return 'the colours'
                    if picture != f'64x64 0 {named(file.pictures[p.picture]):08x}':
                        return 'the picture'
                    for c in corners:
                        # (the direction that the texel stands for: the one from the eye to the corner)
                        a, b = (c[3] + 16) / 512 - 2, 2 - (c[4] + 16) / 512
                        toward = glass.unit(tuple(across[k] * a + up[k] * b - p[k] for k in range(3)))
                        there = glass.unit([c[k] - view[k] for k in range(3)])
                        if max(map(abs, c[3:])) < 32000 and math.dist(toward, there) > 0.02:
                            return 'the reflection'
        return None if drawn > least else 'too few panes'

    def test_the_panes_of_a_view(self):
        self.assertIsNone(self.problems(self.program))

    def test_faults_are_found(self):
        self.faults(self.code, self.problems, self.whole, (
            ('glass_before(pane, eye) < 0.64f', 'glass_before(pane, eye) < -9999.f'),
            ('view->fog_end + pane->radius', 'view->fog_end'),
            ('drawn[at - 1].far < far; at--', 'drawn[at - 1].far > far; at--'),
            ('count == GLASS_DRAWN && far >= drawn[0].far', 'count == GLASS_DRAWN'),
            ('memmove(&drawn[0], &drawn[1], --count', 'memmove(&drawn[1], &drawn[0], --count'),
            ('&& !breakable_surface_extant(pane->breakable)', '&& 0'),
            ('|| !glass_seen(pane, view) ||', '||'),
            ('1UL << (owner & 31)', '1UL << (owner & 30)'),
            ('look->across[j] * scale', 'look->up[j] * scale'),
            ('look->up[j] * -scale', 'look->up[j] * scale'),
            ('GLASS_TEXELS * 16.f - 16.f, scale', 'GLASS_TEXELS * 16.f + 32.f, scale'),
            ('(2.f * GLASS_SPAN)', 'GLASS_SPAN'),
            ('&glass.vertices[pane->vertices];\n\n', '&glass.vertices[pane->vertices + 1];\n\n'),
            ('i * GLASS_PICTURE_BYTES', '0'),
            ('				picture = pane->picture;\n', '				picture = pane->picture + 1;\n'),
            ('glass.blocks[pane->shape]', 'glass.blocks[0]'),
            ('	free(glass.moving);\n', ''),
            ('	if (glass.mode)\n		rspq_block_free(glass.mode);\n', ''),
            ('i < glass.head->shapes + glass.head->pictures', 'i < glass.head->shapes'),
            ('	panes_draw(view);\n	n64_glass_pieces_draw(view);\n', '	n64_glass_pieces_draw(view);\n	panes_draw(view);\n'),
            ('	n64_glass_pieces_draw(view);\n', ''),
            ('head.pairs * 4 : GLASS_PAIRS', 'head.pairs / 2 : GLASS_PAIRS'),
            ('	rdpq_set_prim_color(plain);\n', ''),
            # (what only the real RSP shows: it reads late, and past the cache)
            ('	glass.used += pane->pairs;\n', ''),
            ('view->frame % N64_GLASS_FRAMES', '0'),
            ('view->frame % N64_GLASS_FRAMES', 'view->frame % 2'),
            ('sizeof(T3DVertPacked) * N64_GLASS_FRAMES', 'sizeof(T3DVertPacked)'),
            ('	data_cache_hit_writeback(to, pane->pairs * sizeof(T3DVertPacked));\n', ''),
            ('	data_cache_hit_writeback_invalidate(glass.data, head.size);\n', '')))

    def test_each_kind_draws_as_it_should(self):
        look, thin = (self.ran(self.program, ['0 32 32 0 0 0 -1'], name=name).stdout.splitlines()[0] for name in ('look', 'thin'))
        self.assertEqual(look, 'mode persp 1 test 1 write 0 blend (PRIM, ENV, TEX0, ENV)(PRIM, 0, SHADE, 0) flags 23')
        self.assertEqual(thin, 'mode persp 0 test 1 write 0 blend (0, 0, 0, PRIM)(PRIM, 0, SHADE, 0) flags 21')

    def room_problems(self, program):
        """four views of the same panes have room for every reflection; of forty each has its part, and the farthest panes are plain"""
        file, mixed = self.files['look'], 0
        for eye in ((0, 32, 32), (1280, 32, 32), (64, 64, -320), (576, 64, 576)):
            wanted = self.wanted(file, *eye)
            for views in (4, 40):
                line = ' '.join(map(str, (*eye, 0, 0, 0, -1, views)))
                frames = self.ran(program, ([line] + [line + ' +'] * (views - 1)) * 9).stdout.split('done\n')[:views * 9]
                flat = 0
                for text in frames:
                    prim, envs, plain = None, [], []
                    for word, _, rest in (l.partition(' ') for l in text.splitlines()):
                        prim, envs = rest if word == 'prim' else prim, envs + [rest] if word == 'env' else envs
                        if word == 'shape':
                            plain.append((prim, envs[-1]) == (file.colour, file.colour))
                    if len(plain) != len(wanted) or len(envs) != len(wanted):
                        return 'a pane is missing'
                    mixed += len(set(plain)) == 2
                    if plain != sorted(plain, reverse=True):
                        return 'not the farthest'
                    flat += sum(plain)
                if bool(flat) != (views == 40 and len(wanted) > 1):
                    return f'{views} views: {flat} without a reflection'
        return None if mixed else 'no view with both'

    def test_the_room_of_a_frame(self):
        self.assertIsNone(self.room_problems(self.program))
        self.faults(self.code, self.room_problems, self.whole, (
            ('glass.pairs * view->view / view->views', 'glass.pairs'), ('			if (pairs <= room)\n', '			if (pairs > room)\n'),
            ('				rdpq_set_env_color(plain);\n', '				continue;\n'), ('			glass.used = 0;\n', '')))

    def test_no_room_in_the_heap(self):
        # (the file, its blocks, the reflections' vertices)
        self.assertEqual([self.ran(self.program, refused=k).stdout for k in range(3)], ['none 0 0\n'] * 3)
        self.assertEqual(self.ran(self.program, refused=3).stdout, 'left 0 0\n')

    def test_another_file_is_no_glass(self):
        whole = Path(self.folder.name, 'look').read_bytes()
        for name, data in (('magic', b'H64X' + whole[4:]), ('version', whole[:4] + struct.pack('=H', 2) + whole[6:]), ('empty', b''),
                           ('head', whole[:10]), ('panes', whole[:100]), ('shapes', whole[:-1])):
            Path(self.folder.name, name).write_bytes(data)
            ran = self.ran(self.program, name=name)
            self.assertEqual((name, ran.returncode, ran.stdout), (name, 0, 'none 0 0\n'))


RENDERER = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef struct { int none; } T3DFrustum;
#define FRAMES_IN_FLIGHT 3
#define WORLD_SCALE 64.0f
static struct { struct { T3DFrustum viewFrustum; } *viewport; float eye[3], fog_end, fov; int fog; unsigned long frame_index; int view_count, view_total; } renderer;
#define rspq_wait() printf("wait ")
#define apply_fog() printf("world's fog ")
#define n64_heap_free() 0ul
#define debugf(...) ((void)0)
static int effects; int n64_particles_enabled(void) { return effects; }
void *n64_module_load_spare(const char *path, const char *name, unsigned long margin, void **address);
static int has_file, has_module, loads; static char memory[8];
#define fopen(path, how) (printf("%s ", path), has_file ? tmpfile() : NULL)
#define n64_module_free(m) printf("%s ", (m) == memory ? "free" : "WRONG")
'''
RENDERER_MAIN = r'''
static int load(FILE *file) { printf("load%s ", file ? "" : " NOTHING"); return loads; }
static void unload(void) { printf("unload "); }
static void draw(const struct n64_glass_view *v) { printf("draw %g,%g,%g fov %g fog %g frame %lu view %d/%d clusters %lx/%d ", v->eye[0], v->eye[1], v->eye[2], v->fov, v->fog_end, v->frame, v->view, v->views, v->clusters[0], v->cluster_count); }
void *n64_module_load_spare(const char *path, const char *name, unsigned long margin, void **address)
{
	static const struct n64_glass_entries entries = {load, unload, draw};
	printf("%s %s %lu ", path, name, margin); *address = has_module ? (void *)&entries : NULL; return has_module ? memory : NULL;
}
int main(void)
{
	static const int cases[][3] = {{0, 1, 1}, {1, 0, 1}, {1, 1, 0}, {1, 1, 1}}; static T3DFrustum frustum; unsigned long clusters[1] = {5};
	for (int k = 0; k < 4; k++)
	{
		has_file = cases[k][0]; has_module = cases[k][1]; loads = cases[k][2];
		glass_load("map"); glass.clusters = clusters; glass.cluster_count = 7;
		for (effects = 0; effects < 2; effects++) printf("%s", n64_glass_breaking() ? "breaks " : "");
		renderer.viewport = NULL; glass_draw(); renderer.viewport = (void *)&frustum;
		renderer.eye[0] = 1; renderer.eye[1] = 2; renderer.eye[2] = 3; renderer.fog_end = 10; renderer.fov = 1.5f; renderer.frame_index = 9;
		renderer.fog = 1; renderer.view_count = 2; renderer.view_total = 4; glass_draw();
		renderer.fog = 0; renderer.view_count = 3; renderer.view_total = 1; glass_draw();
		printf("\n");
	}
	glass_load("next"); printf("\n"); glass_unload(); glass_unload(); printf("\n");
	return 0;
}
'''


@unittest.skipIf(CC is None, 'no C compiler')
class LoadTests(Compiled):
    """n64_render.c's part: the module and the file with the level, or the level as it was"""

    FILE, MODULE = 'rom:/levels/map.glass ', 'rom:/glass.dso n64_glass_entries 262144 '
    WANTED = [FILE, FILE + MODULE, FILE + MODULE + 'load free ',
              FILE + MODULE + "load breaks world's fog draw 64,128,192 fov 1.5 fog 640 frame 9 view 2/4 clusters 5/7 world's fog draw 64,128,192 fov 1.5 fog 0 frame 9 view 3/3 clusters 5/7 ",
              'wait unload free rom:/levels/next.glass ' + MODULE + 'load ', 'wait unload free ']

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        renderer = (SOURCES / 'n64_render.c').read_text(encoding='latin-1').replace('\r\n', '\n')
        start = renderer.index("/* the level's panes of glass (n64_glass.h)")
        cls.code = renderer[start:renderer.index('__attribute__((cold)) void n64_render_unload_level(void)', start)]
        cls.renderer = renderer

    @staticmethod
    def whole(code):
        return RENDERER + BREAK + source('n64_glass.h') + code + RENDERER_MAIN

    def problems(self, program):
        ran = subprocess.run([str(program)], text=True, capture_output=True)
        return None if ran.returncode == 0 and ran.stdout.splitlines() == self.WANTED else ran.stdout + ran.stderr[:300]

    def test_the_level_has_its_glass_or_none(self):
        self.assertIsNone(self.problems(self.compiled(self.whole(self.code))))
        self.faults(self.code, self.problems, self.whole, (
            (' && n64_particles_enabled()', ''), ('glass.module && n64_particles_enabled()', 'n64_particles_enabled()'),
            ('	if (!file)\n		return;\n', ''), ('!glass.module || !renderer.viewport', '!renderer.viewport'),
            ('		n64_module_free(glass.module);\n		glass.module = NULL;\n', ''), ('	rspq_wait();\n', ''),
            ('renderer.eye[k] * WORLD_SCALE', 'renderer.eye[k]'), ('renderer.fog ? ', '1 ? '),
            ('renderer.view_total > renderer.view_count ? ', '1 ? '), ('	glass_unload();\n	snprintf', '	snprintf'), ('	apply_fog();\n', '')))

    def body(self, function):
        body = self.renderer[self.renderer.index('\n' + function + '\n{'):]
        return body[:body.index('\n}\n')]

    def test_a_level_brings_and_takes_its_glass(self):
        cold = '__attribute__((cold)) '
        for function, line in ((cold + 'int n64_render_load_level(const char *map_name, int low)', '\n\tglass_load(map_name);\n'),
                               (cold + 'void n64_render_unload_level(void)', '\n\tglass_unload();\n'),
                               # (the view's own clusters, whatever else is drawn of the level)
                               ('static void draw_level(T3DViewport *viewport, const struct n64_view *view)',
                                '\n\tglass.clusters = view->visible_clusters;\n\tglass.cluster_count = view->cluster_count;\n')):
            self.assertEqual(self.body(function).count(line), 1, function)

    def test_the_panes_come_after_the_world(self):
        # (after the bodies, the shots and the particles; before the first-person view's own projection)
        for function in ('void n64_render_view_particles(void)', 'void n64_render_first_person_begin(void)'):
            body = self.body(function)
            places = [body.index(name) for name in ('flush_draws();', 'long_objects_draw();', 'draw_particles(0);', 'glass_draw();', 'world_particles_drawn = 1;')]
            self.assertEqual(places, sorted(places))
        self.assertLess(body.index('glass_draw();'), body.index('t3d_viewport_set_perspective('))


if __name__ == '__main__':
    unittest.main()
