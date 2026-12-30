"""Host test of the pictures that a flamethrower's hits keep alive (port/n64/src/n64_burn.h, the program's own code): the fires
at the flames' ends and the orange edges of the players who burn. No game data. Their strengths together may not grow more
than three times in any second, whatever the hits do: a flashing picture is a danger for people with photosensitive epilepsy.
How much of a view a fire takes changes with the aim and the eye too, as for every lamp in the game: that has a limit of its
own (FLASH).

Run from the repository root: python -m unittest discover -s tests -p test_n64_burn.py
"""
from pathlib import Path
import math
import random
import shutil
import subprocess
import tempfile
import unittest

HEADER = Path(__file__).resolve().parent.parent / "port" / "n64" / "src" / "n64_burn.h"
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

# The game's frame around the header's code, as n64_particles.c and n64_burn.c have it: the gate, the fires, the edges, then
# each view's fires drawn. A line of input is an event: "new"; "fire <stream> <x> <y> <z>", a flame ended there; "hurt" and
# "keep <player>"; "eye <view> <x> <y> <z> <way x> <way y>", where it is and looks; "reset", a game begun again; "frame <the
# game's seconds> <real seconds>"; "colours", which prints them: the edge's red, green, blue and strength, the fire's middle and
# rim (RGBA) and strength, all of 255.
# A line of output a frame: the edges' strengths (4), each view's light (4): the edge's, and each fire's strength times the
# part of the view that it covers (a square of the drawn size, as draw_particles makes it, in a 320x240 view); the same of the
# first view's quarters, without the edge (4); how many fires there are, and each one's strength and place
PROGRAM = r"""
#include <stdio.h>
#include "n64_burn.h"

struct n64_burn_gate n64_burn_gate;
static struct n64_flame_ends ends;
static struct n64_burn edges[4];
static float eyes[4][3], ways[4][2];

static float least(float a, float b) { return a < b ? a : b; }
static float most(float a, float b) { return a > b ? a : b; }

static void clear(void)
{
	ends.count = 0;
	n64_burn_gate_clear(&n64_burn_gate);
	memset(edges, 0, sizeof(edges));
}

static float quarters[4];

static float view_light(int view)
{
	float light = edges[view].level * 0.14f;
	float const *rest = ends.count ? n64_flame_ends_eye(&ends, view, eyes[view]) : NULL;

	for (int i = 0; i < ends.count; i++)
	{
		float const *at = ends.end[i].place, *way = ways[view];
		float dx = at[0] - rest[0], dy = at[1] - rest[1], dz = at[2] - rest[2];
		float z = dx * way[0] + dy * way[1], x = dx * way[1] - dy * way[0], half;
		float strength = n64_flame_end_strength(&ends.end[i], &n64_burn_gate, view, sqrtf(dx * dx + dy * dy + dz * dz), 0.06f);

		if (z < 0.06f)
			continue;
		half = least(0.48f * 207.f / z, 56.f);
		x = 160.f + x * 207.f / z;
		dz = 120.f - dz * 207.f / z;
		for (int q = 0; q < 4; q++)
		{
			float left = q % 2 * 160.f, top = q / 2 * 120.f;
			float wide = most(least(x + half, left + 160.f) - most(x - half, left), 0.f);
			float tall = most(least(dz + half, top + 120.f) - most(dz - half, top), 0.f);

			light += strength * wide * tall / (320.f * 240.f);
			if (view == 0)
				quarters[q] += strength * wide * tall / (160.f * 120.f);
		}
	}
	return light;
}

int main(void)
{
	char line[128];

	while (fgets(line, sizeof(line), stdin))
	{
		float a = 0.f, b = 0.f, c = 0.f, d = 0.f, e = 0.f;
		int n = 0;

		if (line[0] == 'n')
		{
			clear();
			memset(&ends, 0, sizeof(ends));
			memset(&n64_burn_gate, 0, sizeof(n64_burn_gate));
			for (n = 0; n < 4; n++)
				eyes[n][0] = -99.f, eyes[n][1] = eyes[n][2] = 0.f, ways[n][0] = -1.f, ways[n][1] = 0.f;
		}
		else if (sscanf(line, "fire %d %f %f %f", &n, &a, &b, &c) == 4)
		{
			float const at[3] = {a, b, c};

			n64_flame_ends_strike(&ends, &n64_burn_gate, n, at);
		}
		else if (sscanf(line, "hurt %d", &n) == 1)
			n64_burn_strike(&edges[n], &n64_burn_gate);
		else if (sscanf(line, "keep %d", &n) == 1)
			n64_burn_keep_on(&edges[n]);
		else if (sscanf(line, "eye %d %f %f %f %f %f", &n, &a, &b, &c, &d, &e) == 6)
			eyes[n][0] = a, eyes[n][1] = b, eyes[n][2] = c, ways[n][0] = d, ways[n][1] = e;
		else if (line[0] == 'r')
			clear();
		else if (line[0] == 'c')
			printf("%d %d %d %d %u %u %d\n", N64_BURN_RED, N64_BURN_GREEN, N64_BURN_BLUE, N64_BURN_STRENGTH,
				FLAME_END_COLOR, FLAME_END_RIM, (int)(FLAME_END_STRENGTH * 255.f + 0.5f));
		else if (sscanf(line, "frame %f %f", &a, &b) == 2)
		{
			n64_burn_gate_step(&n64_burn_gate, a, b);
			n64_flame_ends_step(&ends, &n64_burn_gate, a);
			for (n = 0; n < 4; n++)
				n64_burn_step(&edges[n], &n64_burn_gate, a);
			for (n = 0; n < 4; n++)
				printf("%.7g ", (double)edges[n].level);
			memset(quarters, 0, sizeof(quarters));
			for (n = 0; n < 4; n++)
				printf("%.7g ", (double)view_light(n));
			for (n = 0; n < 4; n++)
				printf("%.7g ", (double)quarters[n]);
			printf("%d", ends.count);
			for (n = 0; n < ends.count; n++)
				printf(" %.7g %.7g %.7g %.7g", (double)ends.end[n].burn.level, (double)ends.end[n].place[0],
					(double)ends.end[n].place[1], (double)ends.end[n].place[2]);
			printf("\n");
		}
	}
	return 0;
}
"""

RISES = 3  # in any second


def linear(colour):
    """the light of an sRGB colour of 0 to 255, each part 0 to 1"""
    return [part / 255 / 12.92 if part <= 10 else ((part / 255 + 0.055) / 1.055) ** 2.4 for part in colour]


def luminance(colour):
    """its relative luminance (0 to 1)"""
    red, green, blue = linear(colour)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def redness(colour):
    """the red's share of its light"""
    return linear(colour)[0] / sum(linear(colour))


def between(one, other, part):
    return [a + (b - a) * part for a, b in zip(one, other)]


# A general flash, after the Web Content Accessibility Guidelines 2.x (success criterion 2.3.1): a pair of opposing changes
# of the relative luminance by a tenth of the greatest one or more, the darker state below 0.80; no more than three of them
# in any second. (The darker state is not looked at here: every such pair counts.)
FLASH = 0.1
# WCAG 2.2 counts a flash as a red one from a share of 0.8 of red in the light of one of its two states: these pictures' colours
# stay below that
REDNESS = 0.79


class Frame:
    def __init__(self, line):
        numbers = [float(word) for word in line.split()]
        self.edges, self.lights, self.quarters, count = numbers[:4], numbers[4:8], numbers[8:12], int(numbers[12])
        self.fires = [numbers[13 + 4 * k:17 + 4 * k] for k in range(count)]
        # everything that shows, as strengths: what the screen as a whole gets brighter by
        self.whole = sum(self.edges) + sum(fire[0] for fire in self.fires)


def rises(times, values, least=1e-5):
    """the times at which the value began to grow by at least <least>, from its lowest since the last top"""
    found, low, high, since = [], 0.0, None, 0.0
    for time, value in zip(times, values):
        if high is None:
            if value <= low:
                low, since = value, time
            elif value - low >= least:
                found.append(since)
                high = value
        elif value > high:
            high = value
        elif high - value >= least:
            low, high, since = value, None, time
    return found


def most_in_a_second(found):
    return max((sum(1 for other in found if start <= other < start + 1.0) for start in found), default=0)


def fire(stream, x, y=0.0, z=0.0):
    return f"fire {stream} {x:.4f} {y:.4f} {z:.4f}"


def eye(view, x, y=0.0, z=0.0, way=(-1.0, 0.0)):
    return f"eye {view} {x:.4f} {y:.4f} {z:.4f} {way[0]:.4f} {way[1]:.4f}"


def scattered(chance, stream, x=0.0, y=0.0):
    """where Halo's explosions are: up to a quarter of a unit about the aim"""
    return fire(stream, *(centre + chance.uniform(-0.14, 0.14) for centre in (x, y, 0.0)))


@unittest.skipIf(CC is None, "no C compiler")
class BurnTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.program = cls.made("plain", HEADER.read_text())
        # what a pixel's luminance changes by, at most, where a whole fire covers it: before white (0.36), or black (0.34)
        middle, rim, strength = cls.colours(cls.program)[1]
        cls.covered = max(abs(luminance([ground] * 3) - luminance(between([ground] * 3, between(rim, middle, glow / 255),
                                                                           strength * glow / 255)))
                          for ground in (0, 255) for glow in range(256))

    @classmethod
    def made(cls, name, header):
        folder = Path(cls.folder.name) / name
        folder.mkdir()
        (folder / "n64_burn.h").write_text(header)
        (folder / "main.c").write_text(PROGRAM)
        subprocess.run([CC, "-std=gnu99", "-O1", "-Wall", "-Wextra", "-Werror", "-o", str(folder / "burn"),
                        str(folder / "main.c"), "-lm"], check=True, capture_output=True, text=True)
        return folder / "burn"

    @staticmethod
    def colours(program):
        """(the edge's colour, its strength), (the fire's middle, its rim, its strength): colours of 0 to 255"""
        done = subprocess.run([str(program)], input="colours\n", check=True, capture_output=True, text=True)
        red, green, blue, edge, middle, rim, fires = (int(word) for word in done.stdout.split())
        return ([red, green, blue], edge / 255), (list(middle.to_bytes(4, "big")[:3]), list(rim.to_bytes(4, "big")[:3]), fires / 255)

    def reddest(self, program):
        """the greatest share of red of the edge and of the fire, at any strength"""
        (edge, strength), (middle, rim, _) = self.colours(program)
        band = [int(part * strength) for part in edge]  # (n64_burn.c: a display with more pixels, which keeps 5 bits of each)
        return (max(redness(edge), redness(band), redness([part & 0xF8 for part in band])),
                max(redness(between(rim, middle, glow / 255)) for glow in range(256)))

    @staticmethod
    def run_games(program, games, speed=1.0):
        """each game a list of (real seconds, [events before the frame]), at a speed of the game's time (a script's
        game_speed); the frames of each"""
        text = "".join("new\n" + "".join("".join(event + "\n" for event in events) + f"frame {dt * speed!r} {dt!r}\n"
                                         for dt, events in game) for game in games)
        lines = iter(subprocess.run([str(program)], input=text, check=True, capture_output=True, text=True).stdout.split("\n"))
        return [[Frame(next(lines)) for _ in game] for game in games]

    def one(self, game, program=None, speed=1.0):
        return self.run_games(program or self.program, [game], speed)[0]

    @staticmethod
    def times(game):
        times, time = [], 0.0
        for dt, _ in game:
            time += dt
            times.append(time)
        return times

    # ---------- many games by chance: only the strengths change (every fire and every eye stands still)

    @staticmethod
    def games():
        """1,200 of them, 6 seconds each: up to 4 fires and 4 burning players with hits at their own paces, by turns, in
        streams with gaps, or by chance; frames of 60, 30, 20 and 7 a second, mixed, of no time and very long; games begun
        again"""
        chance = random.Random(64)
        made = []
        for rate in (1 / 60, 1 / 30, 1 / 20, 1 / 7, "mixed", "odd"):
            for number in range(200):
                sources = [(kind, k, chance.uniform(0.03, 1.2), chance.uniform(0.02, 0.8), chance.uniform(0.02, 0.8),
                            chance.uniform(0.0, 1.0))
                           for kind in ("fire", "hurt") for k in range(chance.randint(0 if kind == "hurt" else 1, 4))]
                game, time, due = [], 0.0, [phase for *_, phase in sources]
                game.append((1 / 30, [eye(view, 1.5 + view) for view in range(4)]))
                while time < 6.0:
                    dt = rate
                    if rate == "mixed":
                        dt = chance.choice((1 / 60, 1 / 30, 1 / 15, 1 / 10, 1 / 7))
                    elif rate == "odd":
                        dt = chance.choice((0.0, 0.0, 1 / 30, 1 / 30, 1 / 30, 1 / 15, 0.3, 0.7, 1.6))
                    events = []
                    time += dt
                    for k, (kind, who, pace, on, off, phase) in enumerate(sources):
                        if number % 4 == 0:  # one hit each <pace>
                            hit = time >= due[k]
                            if hit:
                                due[k] += pace
                        elif number % 4 == 1:  # a stream for <on>, then none for <off>
                            hit = (time + phase) % (on + off) < on
                        elif number % 4 == 2:  # by chance, one frame in some
                            hit = chance.random() < pace / 4
                        else:  # by turns
                            hit = int(time / 0.27) % len(sources) == k
                        if hit:
                            events.append(fire(who, 0.0, who * 2.0) if kind == "fire" else f"hurt {who}")
                    if number % 5 == 0 and chance.random() < 0.02:
                        events.append("reset")
                    game.append((dt, events))
                made.append(game)
        return made

    def worst(self, program, speed=1.0):
        """the most rises in a real second, of the whole screen's strength and of one view's light"""
        most = [0, 0]
        games = self.games()
        for game, frames in zip(games, self.run_games(program, games, speed)):
            times = self.times(game)
            most[0] = max(most[0], most_in_a_second(rises(times, [frame.whole for frame in frames])))
            for view in range(4):
                most[1] = max(most[1], most_in_a_second(rises(times, [frame.lights[view] for frame in frames])))
        return most

    def test_never_more_than_three_rises_a_second_together(self):
        self.assertLessEqual(max(self.worst(self.program)), RISES)

    def test_a_script_that_changes_the_games_speed(self):
        # (hs: game_speed; the gate goes by real time)
        for speed in (2.0, 0.5, 6.0):
            with self.subTest(speed=speed):
                self.assertLessEqual(max(self.worst(self.program, speed)), RISES)
        # and the game's own time stops all of it: a rise half done waits, with its gate
        game = [(1 / 30, ["hurt 0", fire(0, 0.0)])] + [(1 / 30, [])] * 3
        pause = self.run_games(self.program, [game], 0.0)[0]
        self.assertEqual({(frame.edges[0], frame.fires[0][0]) for frame in pause}, {(0.0, 0.0)})

    def test_two_fires_by_turns(self):
        # (at 30 frames a second, hit eight frames apart by turns: each alone twice a second)
        game = [(1 / 30, [fire(k // 8 % 2, 0.0, 0.1 * (k // 8 % 2))] if k % 8 == 0 else []) for k in range(300)]
        frames = self.one(game)
        self.assertEqual(max(len(frame.fires) for frame in frames), 2)
        self.assertLessEqual(most_in_a_second(rises(self.times(game), [frame.whole for frame in frames])), 2)

    def test_nothing_fades_while_something_rises(self):
        games = self.games()
        for game, frames in zip(games, self.run_games(self.program, games)):
            for (_, events), before, after in zip(game[1:], frames, frames[1:]):
                if "reset" in events or len(before.fires) != len(after.fires):
                    continue
                change = [b - a for a, b in zip(before.edges + [f[0] for f in before.fires],
                                                after.edges + [f[0] for f in after.fires])]
                self.assertFalse(min(change) < 0.0 < max(change), change)

    # ---------- places: the explosions' scatter, an eye in the fire, a hit's shake, a shooter who sweeps

    @staticmethod
    def near_eye(shooters, seconds=12):
        """an eye right before the flames' end, shaken by each hit, while one or two go on firing"""
        chance = random.Random(7 + shooters)
        game = []
        for k in range(seconds * 30):
            events = [scattered(chance, who) for who in range(shooters) if (k + who) % 2 == 0]
            events.append(eye(0, 0.31 + chance.uniform(-0.03, 0.03), chance.uniform(-0.03, 0.03), chance.uniform(-0.03, 0.03)))
            game.append((1 / 30, events))
        return game

    @staticmethod
    def sweep(ticks, reach, scatter=True, seconds=12):
        """a shooter at the middle who turns to and fro (the whole way in <ticks>), a player who looks at the flame's end from
        the side"""
        chance = random.Random(ticks)
        game = []
        for k in range(seconds * 30):
            turn = reach * math.sin(2 * math.pi * k / ticks)
            end = (-2.85 * math.cos(turn), 2.85 * math.sin(turn))
            events = [scattered(chance, 0, *end) if scatter else fire(0, *end)] if k % 2 == 0 else []
            events.append(eye(0, -2.85, -1.5, 0.0, (0.0, 1.0)))
            game.append((1 / 30, events))
        return game

    @staticmethod
    def walk(ticks, reach, seconds=12):
        """an eye that goes in and out of the fire"""
        chance = random.Random(ticks)
        return [(1 / 30, ([scattered(chance, 0)] if k % 2 == 0 else []) + [eye(0, 0.3 + reach * math.sin(2 * math.pi * k / ticks))])
                for k in range(seconds * 30)]

    def of_view(self, game, least, program=None):
        """the most rises of at least <least> of the view in a second, after the first one"""
        frames = self.one(game, program)
        return most_in_a_second(rises(self.times(game)[15:], [frame.lights[0] for frame in frames[15:]], least)[1:])

    def flashes(self, game, program=None):
        """the most general flashes in a second (FLASH) of the first view or a quarter of it, a white ground behind the
        fires; the fires' coming left out"""
        frames = self.one(game, program)[15:]
        parts = [[frame.lights[0] for frame in frames]] + [[frame.quarters[q] for frame in frames] for q in range(4)]
        return max(most_in_a_second(rises(self.times(game)[15:], [self.covered * part for part in values], FLASH))
                   for values in parts)

    def test_the_colours_are_not_too_red(self):
        for share in self.reddest(self.program):
            self.assertLessEqual(share, REDNESS)
        # (the colours of this code's first forms)
        edge = self.fault("edge", ("N64_BURN_GREEN 142", "N64_BURN_GREEN 128"))
        self.assertGreater(self.reddest(edge)[0], 0.8)
        rim = self.fault("rim", ("FLAME_END_RIM 0xC85D3EFF", "FLAME_END_RIM 0xC82000FF"))
        self.assertGreater(self.reddest(rim)[1], 0.8)

    def test_a_steady_fire_before_the_eye(self):
        for shooters in (1, 2):
            self.assertEqual(self.of_view(self.near_eye(shooters), 0.005), 0)

    def test_a_shooter_who_sweeps(self):
        # (sweep(45, 0.8) without the scatter does make the view a little lighter four times in a second: the least of the
        # four by less than 0.014 of the view, a tenth of a flash)
        for ticks in (6, 8, 12, 16, 20, 30, 45, 60, 90):
            for reach in (0.1, 0.2, 0.4, 0.8, 1.5):
                for scatter in (True, False):
                    with self.subTest(ticks=ticks, reach=reach, scatter=scatter):
                        self.assertLessEqual(self.flashes(self.sweep(ticks, reach, scatter)), RISES)

    def test_an_eye_that_goes_in_and_out(self):
        # (as fast as a player runs: 2.25 units a second)
        for reach in (0.1, 0.2, 0.35, 0.6, 1.0):
            ticks = max(int(2 * math.pi * reach / 2.25 * 30), 12)
            with self.subTest(reach=reach):
                self.assertLessEqual(self.flashes(self.walk(ticks, reach)), RISES)

    def test_a_fire_stays_with_a_steady_aim_and_follows_a_slow_one(self):
        chance = random.Random(3)
        frames = self.one([(1 / 30, [scattered(chance, 5, 4.0, 2.0)] if k % 2 == 0 else []) for k in range(300)])
        # (it stands but for a hair now and then)
        moves = [math.dist(a.fires[0][1:], b.fires[0][1:]) for a, b in zip(frames[60:], frames[61:])]
        self.assertLess(sum(1 for move in moves if move > 0.0), len(moves) / 10)
        self.assertLess(max(moves), 0.03)
        self.assertLess(math.dist(frames[-1].fires[0][1:], (4.0, 2.0, 0.0)), 0.2)
        frames = self.one([(1 / 30, [scattered(chance, 5, k * 0.05)] if k % 2 == 0 else []) for k in range(300)])
        self.assertEqual({len(frame.fires) for frame in frames}, {1})
        for k in range(30, 300):
            self.assertLess(math.dist(frames[k].fires[0][1:], (k * 0.05, 0.0, 0.0)), 0.6)

    def test_a_place_left_behind_fades_there(self):
        # (through a teleporter: the old fire goes where it is, the new one comes when the gate opens)
        game = [(1 / 30, [fire(1, 0.0 if k < 60 else 9.0)] if k % 2 == 0 else []) for k in range(120)]
        frames = self.one(game)
        self.assertTrue(all(abs(f[1]) < 0.3 or abs(f[1] - 9.0) < 0.3 for frame in frames for f in frame.fires))
        self.assertEqual([f[1] for f in frames[-1].fires], [9.0])
        self.assertEqual(frames[-1].fires[0][0], 1.0)
        self.assertLessEqual(most_in_a_second(rises(self.times(game), [frame.whole for frame in frames])), 2)

    def test_shooters_that_nobody_named(self):
        # (online: two of them, three units apart, by turns; each has its fire, and it stays one)
        chance = random.Random(5)
        frames = self.one([(1 / 30, [scattered(chance, -1, 3.0 * (k % 2))]) for k in range(150)] + [(1 / 30, [])] * 60)
        self.assertEqual({len(frame.fires) for frame in frames[4:150]}, {2})
        self.assertEqual(len(frames[-1].fires), 0)
        # more than there is room for: no harm
        frames = self.one([(1 / 30, [fire(-1, 3.0 * k) for k in range(40)])] * 30)
        self.assertEqual({len(frame.fires) for frame in frames}, {16})

    # ---------- one picture alone

    def test_a_stream_of_hits_does_not_pulse(self):
        # 15 hits a second for 5 seconds, at 60, 30 and 7 frames a second: one rise, whole within 0.1 s (or a frame), and
        # then nothing changes until the hold after the last hit is over
        for rate in (60, 30, 7):
            with self.subTest(rate=rate):
                game, hits = [], 0
                for frame in range(rate * 5):
                    due = int((frame + 1) / rate * 15)
                    game.append((1 / rate, ["hurt 0"] if due > hits else []))
                    hits = due
                game += [(1 / rate, [])] * rate
                levels = [frame.edges[0] for frame in self.one(game)]
                first = next(k for k, (_, events) in enumerate(game) if events)
                whole = next(k for k, level in enumerate(levels) if level == 1.0)
                self.assertLessEqual((whole - first) / rate, 0.1)
                self.assertEqual(set(levels[whole:rate * 5]), {1.0})
                # gone 0.4 s after the last hit (a frame more: the last began before it), without a step up
                tail = levels[rate * 5:]
                self.assertEqual(tail, sorted(tail, reverse=True))
                self.assertEqual(tail[min(len(tail) - 1, int(0.4 * rate) + 2)], 0.0)

    def test_the_fall_is_smooth(self):
        levels = [frame.edges[0] for frame in self.one([(1 / 30, ["hurt 0"] if k < 10 else []) for k in range(40)])]
        falls = [a - b for a, b in zip(levels[5:], levels[6:]) if a != b]
        self.assertGreaterEqual(len(falls), 7)
        self.assertLessEqual(max(falls), 1 / 30 / 0.25 + 1e-5)

    def test_the_game_stands_still(self):
        # a pause while the pictures show: they stay; a hit in the frame that stands still is not lost
        game = ([(1 / 30, ["hurt 0", fire(0, 0.0), eye(0, 0.3)])] * 6 + [(0.0, [])] * 50 + [(0.0, ["hurt 0", fire(0, 0.0)])] +
                [(1 / 30, [])] * 3)
        frames = self.one(game)
        self.assertEqual({(frame.edges[0], frame.fires[0][0], frame.lights[0]) for frame in frames[5:]},
                         {(1.0, 1.0, frames[5].lights[0])})

    def test_one_hit_shows(self):
        # also one that comes right after the last fire has gone: at most the half second that the gate is shut later, and
        # then no longer than its rise and fall
        for quiet in range(41):
            game = [(1 / 30, ["hurt 0"])] + [(1 / 30, [])] * quiet + [(1 / 30, ["hurt 0"])] + [(1 / 30, [])] * 30
            levels = [frame.edges[0] for frame in self.one(game)][quiet + 1:]
            self.assertEqual(max(levels), 1.0)
            self.assertEqual(levels[int((0.5 + 0.07 + 0.25) * 30) + 3:], [0.0] * len(levels[int((0.5 + 0.07 + 0.25) * 30) + 3:]))

    def test_a_flame_that_sticks_only_keeps_what_shows(self):
        # (the PC version's: a hit, then nothing but the flame on the body)
        levels = [frame.edges[0] for frame in self.one([(1 / 30, ["keep 0"])] * 30 + [(1 / 30, ["hurt 0", "keep 0"])] +
                                                       [(1 / 30, ["keep 0"])] * 90 + [(1 / 30, [])] * 30)]
        self.assertEqual(set(levels[:30]), {0.0})
        self.assertEqual(set(levels[33:121]), {1.0})
        self.assertEqual(levels[121:], sorted(levels[121:], reverse=True))
        self.assertEqual(levels[-1], 0.0)

    def test_a_game_begun_again(self):
        # (all of it gone at once; and the next hit waits as if nothing had been cleared)
        game = [(1 / 30, ["hurt 1", fire(2, 0.0)])] * 3 + [(1 / 30, ["reset"])] + [(1 / 30, ["hurt 1", fire(2, 0.0)])] * 30
        frames = self.one(game)
        self.assertEqual(frames[2].edges[1], 1.0)
        self.assertEqual((frames[3].edges[1], frames[3].fires), (0.0, []))
        since = next(k for k in range(4, 34) if frames[k].edges[1] > 0.0)
        self.assertGreaterEqual(since, 15)
        self.assertEqual(frames[-1].edges[1], 1.0)

    # ---------- each check with a fault that it must find

    def fault(self, name, *changes):
        header = HEADER.read_text()
        for old, new in changes:
            self.assertEqual(header.count(old), 1, old)
            header = header.replace(old, new)
        return self.made("fault-" + name, header)

    def test_planted_faults(self):
        shut = self.fault("open", ("	if (gate->wants && gate->apart <= 0.f)", "	if (gate->wants)"))
        self.assertGreater(max(self.worst(shut)), RISES)
        # (each picture its own half second, as the first form had it: two of them made four rises)
        alone = self.fault("alone", ("	unsigned char hit, waits, rises;\n", "	unsigned char hit, waits, rises;\n	float apart;\n"),
                           ("	if (burn->waits && gate->opens)\n	{\n",
                            "	burn->apart -= dt;\n	if (burn->waits && burn->apart <= 0.f)\n	{\n		burn->apart = 0.5f;\n"),
                           ("		burn->level += gate->part;\n		if (burn->level >= 1.f || gate->shuts)",
                            "		burn->level += dt / 0.07f;\n		if (burn->level >= 1.f)"))
        self.assertGreater(self.worst(alone)[0], RISES)
        # (the gate by the game's time: where a script makes that twice as fast, up to twice as many)
        clock = self.fault("clock", ("	if (seconds > N64_BURN_FRAME)\n", "	seconds = dt;\n	if (seconds > N64_BURN_FRAME)\n"))
        self.assertLessEqual(max(self.worst(clock)), RISES)
        self.assertGreater(max(self.worst(clock, 2.0)), RISES)
        pulse = self.fault("pulse", ("	burn->hit = 1;\n	if (burn->level", "	burn->level *= 0.3f;\n	burn->hit = 1;\n	if (burn->level"),
                           ("	if (gate->wants && gate->apart <= 0.f)", "	if (gate->wants)"))
        self.assertGreater(max(self.worst(pulse)), RISES)

    def test_planted_faults_of_place(self):
        eye_free = ("#define FLAME_END_SHAKE 0.06f", "#define FLAME_END_SHAKE 0.f")
        self.assertGreater(self.of_view(self.near_eye(1), 0.005, self.fault("eye", eye_free)), 0)
        depth_only = ("	return end->burn.level * (wanted < end->near[view].level ? wanted : end->near[view].level);",
                      "	return end->burn.level * wanted;")
        self.assertGreater(self.of_view(self.near_eye(1), 0.01, self.fault("eye-depth", eye_free, depth_only)), RISES)
        jumps = self.fault("jumps", ("#define FLAME_END_REST 0.1f", "#define FLAME_END_REST 0.f"),
                           ("part = dt * 6.f < 1.f ? dt * 6.f : 1.f;", "part = 1.f;"))
        self.assertGreater(self.of_view(self.near_eye(1), 0.01, jumps), RISES)
        depth = self.fault("depth", depth_only)
        fast = [(1 / 30, [fire(0, 0.0), eye(0, 0.12 + 0.36 * (k // 3 % 2))]) for k in range(300)]
        self.assertGreater(self.of_view(fast, 0.01, depth), RISES)
        self.assertLessEqual(self.of_view(fast, 1e-5), RISES)
        fault = self.fault("speed", ("#define FLAME_END_SPEED 4.f", "#define FLAME_END_SPEED 99.f"),
                           ("#define FLAME_END_PARTS 0.8f", "#define FLAME_END_PARTS 99.f"))
        self.assertGreater(max(self.flashes(self.sweep(ticks, reach), fault) for ticks in (8, 12) for reach in (0.8, 1.5)),
                           RISES)

    def test_planted_fault_of_a_reset(self):
        again = self.fault("again", ("	gate->left = gate->part = 0.f;\n	gate->wants", "	gate->apart = gate->left = gate->part = 0.f;\n	gate->wants"))
        game = [(1 / 30, ["hurt 1"])] * 3 + [(1 / 30, ["reset"])] + [(1 / 30, ["hurt 1"])] * 5
        self.assertGreater(self.one(game, again)[-1].edges[1], 0.0)
        self.assertEqual(self.one(game)[-1].edges[1], 0.0)


if __name__ == "__main__":
    unittest.main()
