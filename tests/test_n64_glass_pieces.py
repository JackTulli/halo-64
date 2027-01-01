"""The pieces of a pane of glass that breaks: port/n64/src/n64_glass_pieces.c compiled for this machine with a made-up game about it
(its time, a floor, its heap, its RSP), tools/n64/glass_pieces.py with made-up tags, and the place in Halo's code that makes the
pieces. No map is needed. Faults put into the C code on purpose must be found."""
import math
import random
import re
import struct
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.test_n64_glass import BREAK, CC, HEAP, PRELUDE, Compiled, source
from tools.n64 import glass, glass_pieces

ROOT = Path(__file__).resolve().parents[1]
# (n64_glass_pieces.c PIECE_FOLD)
FOLD = 0.35
FALL, LIFE, FADE, LEAST, GONE = 3.2, (1.75, 2.0), 0.15, 30 / 480, 5 / 480
HALVES, COLOURS = (0.9, 1.0, 1.1, 0.8), (0x10203FFF, 0x40506FFF)
PICTURE = bytes(k * 7 & 255 for k in range(2048))
TICK = 1 / 30

GAME = r'''
#define fm_sincosf(a, s, c) (*(s) = sinf(a), *(c) = cosf(a))
#define fm_floorf(v) floorf(v)
#define realloc(p, n) shrunk(p, n)
#define N64_HUD_SPARE_MARGIN 1000
#undef t3d_vert_load
#undef t3d_tri_sync
#define t3d_tri_sync() printf("sync\n")
#undef rdpq_mode_zbuf
#define rdpq_mode_zbuf(test, write) SAY(" test %d write %d", (int)(test), (int)(write))
/* (the RDP loads the picture from the memory too) */
#define rdpq_tex_upload(tile, s, none) (queued((s)->data, (s)->width * (s)->height / 2), rdpq_tex_upload(tile, s, none))
static long now; static float ground = -1e9f; static int ways; static unsigned long room = 1 << 30; static unsigned last;
static long n64_glass_time(void) { return now; }
static float n64_glass_way(const float from[3], const float step[3])
{
	ways++; return from[2] > ground && from[2] + step[2] <= ground ? (from[2] - ground) / -step[2] : 1.f;
}
static unsigned long n64_heap_free(void) { return room; }
static void *shrunk(void *p, size_t n)
{
	size_t *size = (size_t *)((uint8_t *)p - 16);
	if (asked++ == refused) return NULL;
	if (n > *size) stop("it grows");
	*size = n; memset((uint8_t *)p + n, 0xA5, GUARD); return p;
}
static const T3DVertPacked *loaded; static int together;
static void t3d_vert_load(const T3DVertPacked *v, int first, int n)
{
	if (first || n > 64 || n % 4) stop("too many vertices");
	loaded = v; together = n; queued(v, n / 2 * sizeof(*v));
}
static void t3d_quad_draw_unindexed(int first, int n)
{
	if (first || n * 4 != together) stop("not what was loaded");
	for (int k = 0; k < n; k++)
	{
		const T3DVertPacked *p = &loaded[2 * k];
		printf("piece");
		for (int j = 0; j < 2; j++) printf(" %d %d %d %d %d %d %d %d %d %d", p[j].posA[0], p[j].posA[1], p[j].posA[2], p[j].stA[0], p[j].stA[1], p[j].posB[0], p[j].posB[1], p[j].posB[2], p[j].stB[0], p[j].stB[1]);
		if (p->rgbaA != p->rgbaB || p->rgbaA != p[1].rgbaA || p->rgbaA != p[1].rgbaB) stop("four colours");
		printf(" %08x\n", p->rgbaA);
	}
}
'''
MAIN = r'''
int main(int count, char **words)
{
	T3DFrustum frustum; struct n64_glass_view v = {&frustum}; char line[300]; int open = 0;
	FILE *file = fopen(words[1], "rb"); refused = atoi(words[2]);
	n64_glass_pieces_load(file); fclose(file);
	while (fgets(line, sizeof(line), stdin))
	{
		float p[3], s[3], n[3], turned, spin, radius; int surface, mode;
		if (sscanf(line, "break %d", &surface) == 1) { open = n64_glass_pieces_begin(surface); printf("breaks %d\n", open); }
		else if (sscanf(line, "piece %f %f %f %f %f %f %f %f %f %f %f %f", p, p + 1, p + 2, s, s + 1, s + 2, n, n + 1, n + 2, &turned, &spin, &radius) == 12)
		{ if (open) n64_glass_pieces_add(p, s, n, turned, spin, radius); }
		else if (!strcmp(line, "end\n")) { if (open) n64_glass_pieces_end(); }
		else if (sscanf(line, "ground %f", &ground) == 1 || sscanf(line, "room %lu", &room) == 1) ;
		else if (sscanf(line, "view %lu %ld %d %d %f %f %f %f %f", &v.frame, &now, &v.view, &v.views, &v.eye[0], &v.eye[1], &v.eye[2], &v.fov, &hidden_radius) == 9)
		{
			frame = v.frame; read_late(frame - N64_GLASS_FRAMES); ways = 0;
			n64_glass_pieces_draw(&v); printf("done %d %d\n", ways, given);
		}
		else return 4;
	}
	read_late(frame); n64_glass_pieces_unload(); printf("left %d %d\n", given, blocks); return 0;
}
'''


def file_of(surfaces=2, magic=b'H64P', order='='):
    return (struct.pack(order + glass_pieces.HEAD[1:], magic, surfaces, 0, FALL, *LIFE, FADE, LEAST, GONE, *HALVES) +
            struct.pack(f'{order}{surfaces}I', *COLOURS[:surfaces]) + PICTURE)


class Shard:
    """a piece as Halo's code hands it over"""

    def __init__(self, rng, place=None, still=False, radius=None):
        self.at = place or (rng.uniform(-1, 1), 5.0, rng.uniform(2, 3))
        self.speed = (0.0, 0.0, 0.0) if still else tuple(rng.uniform(-4, 4) for _ in range(3))
        self.turned, self.spin, self.radius = rng.uniform(0, 6.28), rng.uniform(1.0, 3.5), radius or rng.uniform(0.05, 0.2)

    def line(self):
        return 'piece ' + ' '.join('%r' % v for v in (*self.at, *self.speed, 0.0, 1.0, 0.0, self.turned, self.spin, self.radius))

    def place(self, age):
        """(Halo's: a tick's fall added to the speed, then the speed to the place)"""
        ticks = round(age / TICK)
        fallen = FALL * TICK * TICK * ticks * (ticks + 1) / 2
        return [p + v * age - (fallen if k == 2 else 0) for k, (p, v) in enumerate(zip(self.at, self.speed))]


class Drawn:
    """four corners: the places in Halo's units, those in the picture"""

    def __init__(self, line):
        *numbers, self.colour = line.split()[1:]
        v = list(map(int, numbers))
        self.corners = [tuple(c / 64 for c in v[k:k + 3]) for k in range(0, 20, 5)]
        self.texels = [tuple(c / 32 for c in v[k + 3:k + 5]) for k in range(0, 20, 5)]
        self.middle = [sum(c[k] for c in self.corners) / 4 for k in range(3)]

    def halves(self):
        """the two triangles' normals, as the RSP draws them: 0 1 2, 3 2 1"""
        c = self.corners
        return [glass.cross(glass.minus(c[b], c[a]), glass.minus(c[d], c[a])) for a, b, d in ((0, 1, 2), (3, 2, 1))]


@unittest.skipIf(CC is None, 'no C compiler')
class FlyTests(Compiled):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.code = source('n64_glass_pieces.c')
        Path(cls.folder.name, 'file').write_bytes(file_of())
        cls.program = cls.compiled(cls.whole(cls.code))

    @staticmethod
    def whole(code):
        return PRELUDE + HEAP + BREAK + GAME + source('n64_glass.h').replace('long n64_glass_time(void);', '').replace(
            'float n64_glass_way(const float from[3], const float step[3]);', '') + code + MAIN

    def ran(self, program, lines, refused=-1, name='file'):
        import subprocess
        ran = subprocess.run([str(program), str(Path(self.folder.name) / name), str(refused)], input=''.join(l + '\n' for l in lines), text=True,
                             capture_output=True)
        return ran, [text.splitlines() for text in re.split(r'(?m)(?<=^done )', ran.stdout)]

    @staticmethod
    def breaking(shards, surface=0):
        return [f'break {surface}', *(s.line() for s in shards), 'end']

    @staticmethod
    def view(frame, tick, which=1, views=1, eye=(0.0, 0.0, 2.5), fov=1.0, hidden=-1):
        return f'view {frame} {tick} {which} {views} ' + ' '.join('%r' % (64 * c) for c in eye) + f' {fov!r} {hidden}'

    def shown(self, program, lines, refused=-1):
        """each view's (its words without the pieces, its pieces, the ways looked along, the heap's pieces); or what went wrong"""
        ran, _ = self.ran(program, lines, refused)
        if ran.returncode or not ran.stdout.endswith('left 0 0\n'):
            return 'stopped: ' + ran.stderr[:300] + ran.stdout[-60:]
        out, words, pieces = [], [], []
        for line in ran.stdout.splitlines():
            if line.startswith('piece'):
                pieces.append(Drawn(line))
            elif line.startswith('done'):
                out.append((words, pieces, *map(int, line.split()[1:])))
                words, pieces = [], []
            else:
                words.append(line)
        return out

    # ---------- one pane, a tick a frame

    def paths_problem(self, program):
        rng = random.Random(4)
        # (none so small that it is gone in the distance)
        shards = [Shard(rng, radius=rng.uniform(0.1, 0.2)) for _ in range(40)]
        seen = self.shown(program, self.breaking(shards) + [self.view(1 + k, k) for k in range(75)])
        if isinstance(seen, str):
            return seen
        before, spins, pictures, mirrors, lives, shrunk = None, [], set(), set(), [], 0
        for tick, (words, pieces, ways, heap) in enumerate(seen):
            if tick == 0:
                words = words[1:]  # "breaks 1"
            age = tick * TICK
            if tick <= 52 and len(pieces) != 40:
                return f'{len(pieces)} pieces at {age:.2f}'
            if tick > 60 and pieces:
                return 'they stay'
            if not pieces:
                lives.append(age)
                continue
            if words[:2] != ['mode persp 1 test 1 write 0 blend (0, 0, 0, PRIM)(TEX0, 0, SHADE, 0)load 64x64 0 %08x flags 7' % named(PICTURE), 'prim 10203fff'] or \
                    words[-1] != 'forget' or words[2:-1] != ['sync'] * math.ceil(len(pieces) / 16):
                return f'the mode: {words}'
            for shard, piece in zip(shards, pieces) if len(pieces) == 40 else ():
                if math.dist(piece.middle, shard.place(age)) > 0.02:
                    return f'the place at {age:.2f}'
                far = math.dist(piece.middle, (0.0, 0.0, 2.5)) * 2 * math.tan(0.5) / 2
                radius = max(shard.radius, LEAST * far)
                column, row = (int(min(t[k] for t in piece.texels)) // 32 for k in (0, 1))
                corners = {(t[0] - 32 * column, t[1] - 32 * row) for t in piece.texels}
                if corners != {(0, 0), (31, 0), (0, 31), (31, 31)}:
                    return 'the places in the picture'
                picture = 2 * row + column
                pictures.add(picture)
                mirrors.add((piece.texels[0][0] > piece.texels[1][0], piece.texels[0][1] > piece.texels[2][1]))
                half = radius * HALVES[picture]
                # (Halo's fades in its last moments, this one shrinks; its life is by chance)
                if tick >= 48:
                    if math.dist(piece.corners[0], piece.corners[1]) > half * math.sqrt(4 + 4 * FOLD ** 2) + 0.03:
                        return 'grows at its end'
                    shrunk += math.dist(piece.corners[0], piece.corners[1]) < 0.8 * half * 2
                    continue
                # (a side between two corners of the fold's two heights)
                for a, b in ((0, 1), (0, 2), (3, 1), (3, 2)):
                    if abs(math.dist(piece.corners[a], piece.corners[b]) - half * math.sqrt(4 + 4 * FOLD ** 2)) > 0.03 + 0.02 * half:
                        return f'the size: {math.dist(piece.corners[a], piece.corners[b])} {half}'
                halves = [glass.unit(n) for n in piece.halves()]
                if radius > 0.15 and abs(glass.dot(*halves) - math.cos(2 * math.atan(math.sqrt(2) * FOLD))) > 0.12:
                    return f'the fold: {glass.dot(*halves)}'
                if tick == 0 and abs(glass.unit([a + b for a, b in zip(*halves)])[1]) < 0.93:
                    return 'not in the pane'
            # (ten ticks turn a piece by more than the whole units of its corners)
            if tick in range(0, 51, 10):
                spins += [(k, a, b) for k, (a, b) in enumerate(zip(before or [], pieces))]
                before = pieces
            # (the fog takes the corners' alpha)
            if any(p.colour != 'ffffffff' for p in pieces):
                return 'a colour of its own'
        if pictures != {0, 1, 2, 3} or len(mirrors) != 4:
            return f'the pictures {pictures} {mirrors}'
        if not shrunk:
            return 'none shrinks at its end'
        turned = [0.0] * 40
        for k, a, b in spins:
            if shards[k].radius > 0.15:
                turned[k] += math.acos(max(-1.0, min(1.0, self.turn_cosine(a, b))))
        for k, shard in enumerate(shards):
            # (the first eight pieces' spins are the pane's)
            wanted = shards[k % 8].spin * 50 * TICK
            if shard.radius > 0.15 and not 0.9 < turned[k] / wanted < 1.1:
                return f'the spin: {turned[k]} {wanted}'
        if seen[-1][3] != 1:
            return f'{seen[-1][3]} pieces of the heap are left'
        return None

    @staticmethod
    def turn_cosine(a, b):
        """of the turn between two pieces, from their three directions"""
        def frame(p):
            c = p.corners
            along = glass.unit(tuple(c[1][k] + c[3][k] - c[0][k] - c[2][k] for k in range(3)))
            up = tuple(c[0][k] + c[1][k] - c[2][k] - c[3][k] for k in range(3))
            up = glass.unit(glass.along(up, along, -glass.dot(up, along)))
            return along, up, glass.cross(along, up)
        return (sum(glass.dot(x, y) for x, y in zip(frame(a), frame(b))) - 1) / 2

    def test_a_piece_flies_as_halos(self):
        self.assertIsNone(self.paths_problem(self.program))
        self.faults(self.code, self.paths_problem, self.whole, (
            ('out[2] -= 0.5f * fall', 'out[2] += 0.5f * fall'), ('out[2] -= 0.5f * fall', 'out[2] -= 0.55f * fall'), ('(age + PIECE_TICK)', 'age'),
            ('piece->at[k] + piece->speed[k] * age', 'piece->at[k]'),
            ('(now - pane->born) * PIECE_TICK', '(now - pane->born) * 0.5f * PIECE_TICK'),
            ('pane->turns[i].spin * age', 'pane->turns[i].spin'), ('pane->turns[i].spin * age', 'pane->turns[0].spin * age'),
            ('pane->turns[flying.made].spin = spin;', 'pane->turns[flying.made].spin = 2.f;'),
            ('#define PIECE_FOLD 0.35f', '#define PIECE_FOLD 0.f'),
            ('middle + a + u - bent', 'middle + a + u + bent'), ('+ fine / 2;', ';'),
            ('radius = far * head->least;', 'radius = 2.f * far * head->least;'),
            ('if (radius < far * head->least)', 'if (0)'),
            ('half = head->half[piece->picture % PIECE_PICTURES]', 'half = head->half[0]'),
            ('o = head->half[piece->picture % PIECE_PICTURES]', 'o = 2.f * head->half[0]'),
            ('chance() * (PIECE_PICTURES * 4)', 'chance() * 3'),
            ('int mirrored = i >> (2 + k) & 1', 'int mirrored = 0'),
            ('radius *= (piece->life - age) / head->fade;', ';'), ('radius *= (piece->life - age) / head->fade;', 'radius *= 2.f;'),
            ('first + PIECE_TEXELS - 1', 'first + PIECE_TEXELS'),
            ('cross(pane->up, normal, pane->across);', 'memcpy(pane->up, normal, sizeof(pane->up));'),
            ('if (age >= piece->life)', 'if (0)'),
            ('				pane_free(&flying.panes[i]);\n			continue;', '				;\n			continue;'),
            ('frame - pane->gone > N64_GLASS_FRAMES', '1 || frame - pane->gone > N64_GLASS_FRAMES'),
            ('frame % N64_GLASS_FRAMES)], *to', '0)], *to'),
            ('sizeof(T3DVertPacked) * N64_GLASS_FRAMES);\n	}', 'sizeof(T3DVertPacked));\n	}'),
            ('		data_cache_hit_writeback(first, (to - first) * sizeof(T3DVertPacked));\n', ''),
            ('	data_cache_hit_writeback_invalidate(flying.head, size);\n', ''),
            ('		n64_render_forget_modes();', '		;'),
            ('pane->drawn - k < PIECES_TOGETHER ? pane->drawn - k : PIECES_TOGETHER', 'PIECES_TOGETHER'),
            ('&corners[2 * k]', '&corners[0]')))

    # ---------- what is seen from its edge

    def edges(self, program):
        """how many of a thousand pieces show no half by more than ten degrees"""
        rng = random.Random(8)
        shards = [Shard(rng, still=True, radius=0.2) for _ in range(60)]
        thin = count = 0
        for _, pieces, _, _ in self.shown(program, self.breaking(shards) + [self.view(1 + k, k) for k in range(50)]):
            for piece in pieces:
                toward = glass.unit(glass.minus(piece.middle, (0.0, 0.0, 2.5)))
                thin += max(abs(glass.dot(glass.unit(n), toward)) for n in piece.halves()) < math.sin(math.radians(10))
                count += 1
        return 1000 * thin / count

    def test_a_piece_seldom_shows_only_its_edge(self):
        # (one that turns away would blink: a line of a texel that comes and goes)
        self.assertLess(self.edges(self.program), 40)
        flat = self.compiled(self.whole(self.code.replace('#define PIECE_FOLD 0.35f', '#define PIECE_FOLD 0.f')))
        self.assertGreater(self.edges(flat), 120)

    # ---------- the level

    def ground_problem(self, program):
        # (the larger pane of Prisoner's at its most, and the most at once, in
        # pictures that take two, three steps of the game)
        for count, steps in ((40, 1), (64, 2), (128, 3)):
            problem = self.ground_under(program, count, steps)
            if problem:
                return f'{count} pieces, {steps} steps a picture: {problem}'
        return None

    def ground_under(self, program, count, steps):
        rng = random.Random(5)
        shards = [Shard(rng, radius=0.15) for _ in range(count)]
        seen = self.shown(program, ['ground 0.0'] + self.breaking(shards) + [self.view(1 + k, steps * k) for k in range(75 // steps)])
        if isinstance(seen, str):
            return seen
        for frame, (_, pieces, ways, _) in enumerate(seen):
            if ways > max(8, count * max(0.25, steps * TICK * 1.5 / 0.35) + 1):
                return f'{ways} ways'
            age = frame * steps * TICK
            # (each piece's way is known before it has gone it, from the fourth
            # picture on; until then not every piece was asked for)
            low = [p for p in pieces if p.middle[2] < -0.15]
            if low and (frame > 3 or count == 40):
                return f'a piece under the ground at {age:.2f}'
            # (what meets it does not shrink before)
            if age < LIFE[0] - FADE and any(math.dist(p.corners[0], p.corners[1]) < 0.15 * 1.8 * min(HALVES) for p in pieces):
                return f'a small piece at {age:.2f}'
            above = sum(s.place(age)[2] > 0.1 and age < LIFE[0] for s in shards)
            if len(pieces) < above:
                return f'{len(pieces)} of {above} at {age:.2f}'
        return None

    def test_a_piece_is_gone_where_it_meets_the_level(self):
        self.assertIsNone(self.ground_problem(self.program))
        self.faults(self.code, self.ground_problem, self.whole, (
            ('			piece->life = piece->known + PIECE_WAY * share;\n', '			;\n'),
            ('piece->life = piece->known + PIECE_WAY * share;', 'piece->life = piece->known;'), ('piece->meets = 1;', ';'),
            ('		piece->known += PIECE_WAY;\n', ''), ('ways < most || ways < PIECE_WAYS', 'ways < 1'),
            ('ways < most || ways < PIECE_WAYS', 'ways < PIECE_WAYS'), ('ways < most || ways < PIECE_WAYS', '1'),
            ('soon = age + 4.f * passed', 'soon = age'), ('asked > 0.25f ? asked : 0.25f', '0.25f'), ('	pane->age = age;\n', ''),
            ('			step[k] -= from[k];\n', '			;\n'), ('pane->next + 1 < pane->count ? pane->next + 1 : 0', '0')))

    # ---------- more than one view

    def views_problem(self, program):
        """a piece has its size from the eye that sees it largest; its corners are made once"""
        shards = [Shard(random.Random(k), (0.0, 5.0, 2.0), True, 0.05) for k in range(20)]
        near, far = (0.0, 2.0, 2.0), (0.0, -60.0, 2.0)
        sizes = []
        for eyes in ((near,), (far,), (near, far), (far, near)):
            lines = [self.view(f, 0, k + 1, len(eyes), e) for f in (1, 2) for k, e in enumerate(eyes)]
            lines += self.breaking(shards) + [self.view(3, 1, k + 1, len(eyes), e) for k, e in enumerate(eyes)]
            seen = self.shown(program, lines)
            if isinstance(seen, str):
                return seen
            views = [[p.corners for p in s[1]] for s in seen[-len(eyes):]]
            if any(v != views[0] for v in views):
                return 'the views differ'
            if any(s[2] for s in seen[len(seen) - len(eyes) + 1:]):
                return 'a frame made twice'
            sizes.append(len(views[0]) and sum(math.dist(c[0], c[1]) for c in views[0]))
        if sizes[1]:
            return 'too small a piece is drawn'
        return None if sizes[0] and sizes[2] == sizes[3] == sizes[0] else f'the sizes {sizes}'

    def test_four_views_have_the_same_pieces(self):
        self.assertIsNone(self.views_problem(self.program))
        self.faults(self.code, self.views_problem, self.whole, (
            ('v < flying.views; v++)\n		{\n			const float *eye', 'v < 1; v++)\n		{\n			const float *eye'),
            ('if (radius < far * head->gone)', 'if (0)'), ('flying.eyes[which].fov = view->fov;', 'flying.eyes[0].fov = view->fov;'),
            ('if (flying.frame != view->frame)', 'if (1)')))

    def test_lives_are_shared_by_the_players(self):
        rng, last = random.Random(6), []
        for views in (1, 2, 4):
            lines = [self.view(1, 0, k + 1, views) for k in range(views)] + self.breaking([Shard(rng, still=True) for _ in range(40)])
            seen = self.shown(self.program, lines + [self.view(2 + k, k, 1, views) for k in range(65)])[views:]
            last.append(TICK * max(k for k, s in enumerate(seen) if s[1]))
        for views, end in zip((1, 2, 4), last):
            self.assertAlmostEqual(end, (LIFE[1] - 0.7) / views + 0.7, delta=0.07)

    def test_out_of_view_nothing_is_drawn(self):
        shards = self.breaking([Shard(random.Random(1), still=True)])
        seen = self.shown(self.program, shards + [self.view(1, 1)])
        self.assertEqual(len(seen[0][1]), 1)
        # (its middle's sphere: a unit's worth about one piece)
        seen = self.shown(self.program, shards + [self.view(1, 1, hidden=64)])
        self.assertEqual(seen[0][:2], (['breaks 1'], []))

    # ---------- more panes, more pieces

    def panes_problem(self, program):
        rng = random.Random(7)
        one, two = ([Shard(rng, (x, 5.0, 2.0), True) for _ in range(n)] for x, n in ((-3.0, 64), (3.0, 42)))
        lines = self.breaking(one) + [self.view(1 + k, k) for k in range(20)] + self.breaking(two, 1) + [self.view(21 + k, 20 + k) for k in range(90)]
        # (a game that starts again: its time too)
        lines += self.breaking(one) + [self.view(111, 110)] + [self.view(112 + k, k) for k in range(20)]
        seen = self.shown(program, lines)
        if isinstance(seen, str):
            return seen
        for k, (words, pieces, _, heap) in enumerate(seen):
            left = [p.middle[0] < 0 for p in pieces]
            wanted = (64, 0) if k < 20 else (64, 42) if k < 52 else (0, 42) if 61 < k < 72 else (0, 0) if 82 < k < 110 or k > 110 else None
            if wanted and (sum(left), len(left) - sum(left)) != wanted:
                return f'view {k}: {sum(left)} and {len(left) - sum(left)}'
            if wanted == (64, 42) and sorted(w for w in words if w.startswith('prim')) != ['prim 10203fff', 'prim 40506fff']:
                return 'the colours'
            # (the file; a pane's pieces, their corners)
            if heap != (3 if k < 20 else 5 if k < 52 else heap) or (90 < k < 110 or k > 117) and heap != 1:
                return f'view {k}: the heap {heap}'
        return None

    def test_a_pane_breaks_while_anothers_pieces_fly(self):
        self.assertIsNone(self.panes_problem(self.program))
        self.faults(self.code, self.panes_problem, self.whole, (
            ('flying.colours[surface]', 'flying.colours[0]'), ('flying.slot = slot;', 'flying.slot = 0;'),
            ('age < 0.f || !pane_corners', '!pane_corners'), ('rdpq_set_prim_color(color_from_packed32(pane->colour));', '')))

    def test_a_paused_game_holds_them(self):
        seen = self.shown(self.program, self.breaking([Shard(random.Random(2)) for _ in range(9)]) + [self.view(1 + k, min(k, 10)) for k in range(200)])
        still = [[p.corners for p in s[1]] for s in seen[10:]]
        self.assertEqual(len(still[0]), 9)
        self.assertTrue(all(s == still[0] for s in still))

    def test_more_than_there_is_room_for_is_a_choice_by_chance(self):
        rng = random.Random(9)
        shards = [Shard(rng, (k / 100, 5.0, 2.0), True) for k in range(700)]
        seen = self.shown(self.program, self.breaking(shards) + [self.view(1, 1)] + self.breaking(shards) + [self.view(2, 2)])
        places = sorted(p.middle[0] for p in seen[0][1])
        self.assertEqual(len(places), 128)
        # (no pane of a whole room is left for another)
        self.assertEqual((seen[1][0][0], len(seen[1][1])), ('breaks 0', 128))
        for k in range(4):
            self.assertAlmostEqual(sum(k * 1.75 <= p < k * 1.75 + 1.75 for p in places), 32, delta=12)
        self.assertEqual(len(set(places)), 128)

    def test_no_room_no_pieces(self):
        shards = [Shard(random.Random(k)) for k in range(9)]
        lines = self.breaking(shards) + [self.view(1, 1)]
        self.assertEqual(self.shown(self.program, ['room 20000'] + lines)[0][:2], (['breaks 0'], []))
        # (the file; then the pieces, what is given back of them, their corners: none of it is lost)
        for refused, count in ((0, 0), (1, 0), (2, 9), (3, 0)):
            seen = self.shown(self.program, lines, refused)
            self.assertNotIsInstance(seen, str)
            self.assertEqual(len(seen[0][1]), count, refused)

    def test_a_break_without_pieces(self):
        for lines in (self.breaking([]), ['break 2', 'end'], ['break -1', 'end'], ['break 0']):
            seen = self.shown(self.program, lines + [self.view(1, 1)])
            self.assertEqual(seen[0][1], [])

    def test_another_file_has_no_pieces(self):
        whole = file_of()
        for data in (b'', whole[:20], whole[:50], whole[:-1], file_of(magic=b'H64X')):
            Path(self.folder.name, 'cut').write_bytes(data)
            ran, _ = self.ran(self.program, self.breaking([Shard(random.Random(1))]) + [self.view(1, 1)], name='cut')
            self.assertEqual(ran.stdout, 'breaks 0\ndone 0 0\nleft 0 0\n')


def named(texels):
    out = 0
    for b in texels:
        out = (out * 31 + b) & 0xFFFFFFFF
    return out


class PictureTests(unittest.TestCase):
    """tools/n64/glass_pieces.py"""

    def test_what_is_not_brighter_than_the_wall_is_not_drawn(self):
        for grey, wanted in ((0.0, 0), (glass_pieces.UNSEEN, 0), (1.0, 15 * glass_pieces.STRENGTH)):
            values = glass_pieces.strengths([[grey] * 64 for _ in range(64)])
            self.assertEqual((len(values), len(set(values))), (1024, 1))
            self.assertAlmostEqual(values[0], wanted, delta=0.51)

    def test_a_thin_edge_stays(self):
        # (a line of one texel of 128, a quarter of one of 32)
        rows = [[1.0 if i == 64 else 0.0 for i in range(128)] for _ in range(128)]
        values = glass_pieces.strengths(rows)
        self.assertGreater(values[16], 15 * 0.25 * 1.5)
        self.assertEqual(set(values[:16] + values[17:32]), {0})

    def test_a_picture_is_in_the_middle_of_its_square(self):
        values = glass_pieces.strengths([[1.0] * 64 for _ in range(32)])
        self.assertEqual([values[32 * j] > 0 for j in range(32)], [False] * 8 + [True] * 16 + [False] * 8)

    def test_the_light_is_the_floors_below(self):
        floors = {1.0: 0.25, -2.0: 0.5, 4.0: 1.0}
        points = [struct.pack('<8f', x, y, z, 0, 0, 0, 0, 0) for z in floors for x, y in ((-9, -9), (9, -9), (0, 9))]
        builder = SimpleNamespace(map=SimpleNamespace(read=lambda at, size: (b''.join(points) + bytes(8 * 9))[at:][:size]),
                                  lightmap_pages=lambda *a: [1, 2, 3], fields=lambda name: None)
        materials = [(SimpleNamespace(group_name='senv'), k, None, [k], 9, 0) for k in range(3)]
        with mock.patch.object(glass, 'materials', lambda *a: materials), \
                mock.patch.object(glass, 'corners_of', lambda b, t, numbers: [(3 * numbers[0], 3 * numbers[0] + 1, 3 * numbers[0] + 2)]), \
                mock.patch.object(glass_pieces, 'sample_lightmap', lambda page, s, t: (list(floors.values())[page - 1],) * 3):
            light = glass_pieces.light_below(builder, None, [(0.0, 0.0, 3.0), (0.0, 0.0, 0.0), (0.0, 0.0, 50.0), (99.0, 0.0, 3.0)])
            self.assertEqual(light, [(0.25,) * 3, (0.5,) * 3, None, None])
            panes = [SimpleNamespace(breakable=1, points=[(0.0, 0.0, 3.0)] * 3), SimpleNamespace(breakable=1, points=[(0.0, 0.0, 0.0)] * 3)]
            self.assertEqual(glass_pieces.colours(builder, None, panes, 2), [bytes([128] * 3) + b'\xff', bytes([round(255 * 0.475)] * 3) + b'\xff'])

    def test_a_level_that_cannot_break_has_none(self):
        with mock.patch.object(glass_pieces, 'breakables', lambda *a: None):
            self.assertEqual(glass_pieces.make(None, None, []), b'')
        with mock.patch.object(glass_pieces, 'breakables', lambda *a: (2, 9)), mock.patch.object(glass_pieces, 'particle_of', lambda *a: None):
            self.assertEqual(glass_pieces.make(None, None, []), b'')

    def test_a_particle_without_a_picture_stops_no_conversion(self):
        # (glass.py make catches a ValueError)
        reader = SimpleNamespace(pf={'bitmap': 0, 'secondary bitmap': 16})
        builder = SimpleNamespace(map=SimpleNamespace(read=lambda at, size: b'\xff' * size), defs=SimpleNamespace(size=lambda name: 64))
        with mock.patch.object(glass_pieces, 'EffectParticles', lambda *a: reader), self.assertRaises(ValueError):
            glass_pieces.pictures(builder, SimpleNamespace(address=0))


class GameTests(unittest.TestCase):
    """source/physics/breakable_surfaces.c: the pieces are made where Halo makes its particles, and nothing of the game knows"""

    def test_halos_function_hands_them_over(self):
        code = (ROOT / 'source/physics/breakable_surfaces.c').read_text(encoding='latin-1').replace('\r\n', '\n')
        body = code[code.index('static void breakable_surface_effect(\n', code.index('private code')):]
        places = [body.index(text) for text in (
            'unsigned long local_random_seed = *get_global_local_random_seed_address();', 'n64_glass_breaking();', 'pieces->begin(breakable_surface_index)',
            'while (surface_queue_read_index<surface_queue_write_index)', 'if (pieces)\n#else\n				if (particle_effect->particle.index!=NONE)',
            'real_local_random_range(-0.75f, 0.75f)', 'pieces->piece(particle.position.n, particle.velocity.n, surface_plane.n.n,', 'particle_new(&particle);',
            'pieces->end();', '*get_global_local_random_seed_address() = local_random_seed;', 'unattached_impulse_sound_new(')]
        self.assertEqual(places, sorted(places))
        # (the numbers that the whole game shares are not asked for)
        shared = r'(?<!\w)(real_random\w*|random\w*|get_global_random_seed_address)\('
        self.assertNotRegex(body, shared)
        for call in ('real_random(', 'real_random_range(', 'random_range(', 'random_direction3d(', 'real_random_vector_in_cone3d('):
            self.assertRegex(body.replace('real_local_random_range(', call, 1), shared)


if __name__ == '__main__':
    unittest.main()
