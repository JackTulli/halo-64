"""The fire of the PC version's flamethrower (port/n64/src/n64_particles.c n64_flame, n64_flame_stops, flames_update, place_flames), the
program's own code built for this computer: every flame in the air has its picture, from its first frame until it is gone, whatever else
burns; a view draws no more than its number, the stream from the nozzle first; nothing is asked of the particles' budget
(the code is linked without n64_particle_spawn)."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PARTICLES = ROOT / "port/n64/src/n64_particles.c"
COMPILER = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")

HEAD = r"""
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define N64_PARTICLE_FLAME 8
static float n64_min_f(float a, float b) { return a < b ? a : b; }
static float n64_max_f(float a, float b) { return a > b ? a : b; }
static int own; /* (place_flames, see the test) */
static uint8_t projectile_views = 1;
static unsigned char flame_cell = 5;
"""
MAIN = r"""
static struct n64_particle_view view;
static struct drawn drawn[FLAMES];
/* the game's projectiles: each object's number (its salt above its index; 0 none), place and velocity a tick, and the
tick of its birth; a wall, that ends each one's flight (its x) */
static struct { long number; float position[3], velocity[3]; int born; } objects[N64_FLAME_OBJECTS];
static int failed, part_of_test, now; /* the game's tick */
static float wall = 1e9f, struck; /* (when) */
static enum { GONE, BOUNCES, STAYS, STUCK } after; /* what becomes of it there; stays: it sticks to the map */
long game_time_get(void) { return now; }

int n64_flame_place(long projectile_index, float *position, float *velocity)
{
	int i = projectile_index & (N64_FLAME_OBJECTS - 1);

	if (objects[i].number != projectile_index)
		return 0;
	memcpy(position, objects[i].position, 12);
	memcpy(velocity, objects[i].velocity, 12);
	return 1;
}
static long (*shooter_of)(int object);
static long by_object(int object) { return object & 1; }
static long by_shot(int object) { return object % 8; }
static long shooters[8];
static long by_list(int object) { return shooters[object - 20]; }
static void check(int ok, const char *what) { if (!ok) { printf("FAILED: %s\n", what); failed = 1; } }
static void fire(int salt, int index, float x, float speed)
{
	objects[index].number = (long)(int32_t)((uint32_t)(0x8000 | part_of_test << 10 | salt) << 16 | index);
	objects[index].position[0] = x;
	objects[index].velocity[0] = speed;
	objects[index].born = now;
}
/* a frame of so many ticks: each projectile's update (projectiles.c), then the particles' */
static void frame(int ticks)
{
	for (int t = 0; t < ticks; t++, now++)
		for (int i = 0; i < N64_FLAME_OBJECTS; i++)
			if (objects[i].number && now >= objects[i].born)
			{
				float part = (wall - objects[i].position[0]) / objects[i].velocity[0];

				if (n64_flame_of[i] != (unsigned short)(objects[i].number >> 16))
					n64_flame(objects[i].number, objects[i].position, shooter_of ? shooter_of(i) : 0, now);
				if (objects[i].velocity[0] > 0.f && part < 1.f)
				{
					float at[3] = {wall};

					n64_flame_stops(objects[i].number, at, objects[i].velocity, now, part, after == STUCK);
					struck = now + part;
					if (after == GONE)
						objects[i].number = 0;
					else if (after == BOUNCES)
						objects[i].velocity[0] *= -1.f;
					else
						/* (stuck to a body that dies at once: it is free, elsewhere, until its next tick) */
						objects[i].velocity[0] = 0.f, objects[i].position[0] = after == STAYS ? wall : 50.f;
					continue;
				}
				for (int k = 0; k < 3; k++)
					objects[i].position[k] += objects[i].velocity[k];
			}
	flames_update(ticks / 30.f);
	for (int i = 0; i < flames_live; i++)
		for (int k = 0; k < i; k++)
			check(flames[i].projectile != flames[k].projectile, "each once");
}
static void none(void)
{
	memset(objects, 0, sizeof(objects));
	for (int i = 0; i < 20; i++)
		frame(1);
	check(!flames_live, "the flames are gone");
	part_of_test++;
}
/* the flames in the list whose objects are those from first on, before end; the youngest one's age */
static int youngest;
static int held(int first, int end)
{
	int count = 0;

	youngest = 255;
	for (int i = 0; i < flames_live; i++)
	{
		int object = flames[i].projectile & (N64_FLAME_OBJECTS - 1);

		if (object < first || object >= end)
			continue;
		count++;
		if (flames[i].age < youngest)
			youngest = flames[i].age;
	}
	return count;
}
/* the flames' own pictures, the first ones in drawn; placed: with those of their trails */
static int placed;
static int pictures(void) { placed = place_flames(drawn, &view, -1.f, -.2f, 20.f); return own; }
static float width(int i) { return drawn[i].x1 - drawn[i].x0; }

int main(void)
{
	/* the eye looks along x, 160 pixels to each side */
	view.forward[0] = 1.f; view.right[1] = -1.f; view.up[2] = 1.f;
	view.eye[0] = -.5f;
	view.x_scale = 1.f; view.pixels_per_unit = 160.f; view.z_least = .1f; view.z_near = .1f; view.z_far = 100.f;
	view.center_x = 160.f; view.center_y = 120.f; view.x1 = 320.f; view.y1 = 240.f; view.chunky_scale = 1.f;

	/* every one in the air has its picture, from its first frame on */
	for (int i = 0; i < 32; i++)
	{
		fire(2 * i, i * 16 + 15, 0.f, .12f);
		frame(1 + i % 3);
		check(pictures() == i + 1, "a picture for each flame in the air");
	}
	/* some end before others: these fade, the others stay */
	for (int i = 0; i < 32; i++)
		if (i % 3)
			objects[i * 16 + 15].number = 0;
	for (int t = 0; t < 20; t++)
		frame(1);
	check(flames_live == 11 && pictures() == 11, "a third is left");
	none();
	/* a new flame has its picture in its first frame, among old ones past the view's number */
	for (int i = 0; i < 100; i++)
		fire(2 * i, i, 5.f, 0.f);
	for (int t = 0; t < 40; t++)
		frame(1);
	fire(500, 101, 0.f, .12f);
	frame(1);
	check(pictures() == flames_drawn[0], "no more than the view's number");
	{
		int young = 0;

		for (int i = 0; i < flames_drawn[0]; i++)
			young += drawn[i].z < 1.f;
		check(young == 1, "the young one is among them, once");
	}
	projectile_views = 4;
	check(pictures() == flames_drawn[3] && flames_drawn[3] < flames_drawn[0], "four players' views draw fewer");
	projectile_views = 1;
	/* more than the list holds: no more, and all is well after */
	for (int i = 0; i < N64_FLAME_OBJECTS; i++)
		fire(2 * i, i, 5.f, 0.f);
	frame(2);
	check(flames_live == FLAMES, "a full list");
	none();
	/* the list full of flames that burn on, half of them older: each new one at the nozzle has its picture in its first
	frame, in the place of one of the oldest, which does not come back */
	for (int i = 0; i < FLAMES / 2; i++)
		fire(2 * i, i, 5.f, 0.f);
	for (int t = 0; t < 20; t++)
		frame(1);
	for (int i = FLAMES / 2; i < FLAMES; i++)
		fire(2 * i, i, 5.f, 0.f);
	for (int t = 0; t < 20; t++)
		frame(1);
	check(flames_live == FLAMES, "a full list that burns on");
	for (int n = 1; n <= 60; n++)
	{
		int near = 0;

		fire(2 * (FLAMES + n), FLAMES + n, 0.f, 0.f);
		frame(1);
		for (int i = pictures() - 1; i >= 0; i--)
			near += drawn[i].z < 1.f;
		/* (young for 12 frames; the older share what the young ones leave) */
		check(near >= (n < 12 ? n : 12), "fire at the nozzle with a full list");
		check(flames_live == FLAMES && held(FLAMES, N64_FLAME_OBJECTS) == n, "each new one is in the list");
		check(held(0, FLAMES / 2) == FLAMES / 2 - n && youngest > 60, "the oldest go, and stay away");
		check(held(FLAMES / 2, FLAMES) == FLAMES / 2, "the others stay");
	}
	/* one that fades goes before any in the air, the faintest first */
	objects[FLAMES - 1].number = 0;
	frame(1);
	objects[FLAMES - 2].number = 0;
	frame(1);
	check(held(FLAMES - 2, FLAMES) == 2, "two that fade");
	fire(700, 400, 0.f, 0.f);
	frame(1);
	check(held(FLAMES - 1, FLAMES) == 0 && held(FLAMES - 2, FLAMES) == 1, "the faintest one's place");
	check(held(0, FLAMES / 2) == FLAMES / 2 - 60 && held(400, 401) == 1, "none in the air goes for it");
	none();
	/* more young ones in the view than its number: the nearest */
	for (int i = 0; i < 100; i++)
		fire(2 * i, i, (i * 37 % 100) * .1f, 0.f);
	frame(1);
	check(pictures() == flames_drawn[0], "the view's number of young ones");
	for (int i = 0; i < flames_drawn[0]; i++)
		check(drawn[i].z < .5f + flames_drawn[0] * .1f, "the nearest ones");
	none();
	/* a slow frame does not hide the flames that still fly, nor does it take from them */
	fire(2, 7, 0.f, .12f);
	frame(12);
	check(pictures() == 1 && (drawn[0].color & 0xFF) == 208, "whole in a slow frame");
	check(fabsf(flames[0].position[0] - 1.44f) < 1e-4f, "where it is now");
	/* gone: it fades where it was, in a few frames */
	{
		unsigned last = 208;
		int frames = 0;

		objects[7].number = 0;
		while (frame(1), pictures() && frames < 60)
		{
			check((drawn[0].color & 0xFF) < last, "it only fades");
			check(fabsf(flames[0].position[0] - 1.44f) < 1e-4f, "where it was");
			last = drawn[0].color & 0xFF;
			frames++;
		}
		check(last < 60 && frames > 2 && frames < 12, "faded out in a few frames");
	}
	none();
	/* it grows and cools; its object's number is another's: that one is new, the old one fades beside it */
	fire(2, 7, 5.f, 0.f);
	frame(1);
	pictures();
	{
		float small = width(0);
		uint32_t yellow = drawn[0].color >> 16 & 0xFF;

		uint32_t orange;

		for (int t = 0; t < 50; t++)
			frame(1);
		pictures();
		orange = drawn[0].color >> 16 & 0xFF;
		check(width(0) > small * 2.f && orange < yellow, "it grows and cools");
		none();
		fire(2, 7, 5.f, 0.f);
		for (int t = 0; t < 10; t++)
			frame(1);
		pictures();
		check((drawn[0].color >> 16 & 0xFF) < yellow && (drawn[0].color >> 16 & 0xFF) > orange, "bit by bit");
		for (int t = 0; t < 300; t++)
		{
			frame(1);
			pictures();
			check(t < 50 || (width(0) > small * 2.f && (drawn[0].color >> 16 & 0xFF) == orange), "and stays so");
		}
		fire(4, 7, 5.f, 0.f);
		frame(1);
		frame(1);
		check(flames_live == 2 && pictures() == 2 && width(0) < small * 1.5f && width(1) > small * 2.f, "the new and the old");
	}
	none();
	/* a shot's second flame: half the way back to the next shot, never behind the nozzle */
	fire(3, 9, 0.f, .12f);
	fire(2, 10, 0.f, .12f);
	frame(1);
	check(flames[0].position[0] > -1e-4f, "not behind the nozzle");
	for (int t = 0; t < 9; t++)
		frame(1);
	check(fabsf(flames[0].position[0] - (1.2f - .12f * 1.25f)) < 1e-4f, "half a shot behind");
	check(fabsf(flames[1].position[0] - 1.2f) < 1e-4f, "the first flame where it is");
	none();
	/* the trails, from the side: the eye looks along y at streams along x. A shot of two flames each 5 ticks */
	memset(view.forward, 0, 12), memset(view.right, 0, 12);
	view.forward[1] = 1.f; view.right[0] = 1.f;
	view.eye[0] = 1.f; view.eye[1] = -3.f;
	for (int t = 0; t < 30; t++)
	{
		if (t % 5 == 0)
			fire(t / 5 * 2 + 2, 20 + t, 0.f, .12f), fire(t / 5 * 2 + 3, 21 + t, 0.f, .12f);
		frame(1);
		pictures();
		check(own == flames_live && placed <= flame_pictures[0], "each flame, and no more pictures than the view's number");
		for (int i = 0; i < placed; i++)
		{
			float x = (drawn[i].x0 + drawn[i].x1) * .5f, nozzle = view.center_x - view.pixels_per_unit / 3.f;

			check(x > nozzle - .5f, "no trail behind the nozzle");
			check(i < own || ((drawn[i].color & 0xFF) < 208 && width(i) <= width(0) + 40.f), "a trail is fainter");
		}
	}
	{
		/* near the nozzle no hole wider than a picture; without the trails there is */
		float hole[2] = {0.f, 0.f};

		for (int trails = 0; trails < 2; trails++)
			for (float x = .1f; x < .9f; x += .01f)
			{
				float nearest = 1e9f, at = view.center_x + (x - view.eye[0]) * view.pixels_per_unit / 3.f;

				for (int i = 0; i < (trails ? placed : own); i++)
					nearest = n64_min_f(nearest, fabsf((drawn[i].x0 + drawn[i].x1) * .5f - at) / width(i));
				hole[trails] = n64_max_f(hole[trails], nearest);
			}
		check(hole[1] < .6f && hole[0] > 1.f, "the trails close the stream near the nozzle");
	}
	/* frames of several ticks, a flame born in any of them: its trail is no longer than it has flown, nor is it older;
	and the stream is as closed */
	for (int ticks = 2; ticks <= 6; ticks++)
	{
		float hole = 0.f;
		int start;

		none();
		start = now;
		for (int k = 0; k < 12; k++)
			for (int second = 0; second < 2; second++)
				fire(k * 2 + 2 + second, 20 + 2 * k + second, 0.f, .12f), objects[20 + 2 * k + second].born = start + k * 5 / 2;
		while (now < start + 30)
		{
			frame(ticks);
			pictures();
			for (int i = 0; i < placed; i++)
				check((drawn[i].x0 + drawn[i].x1) * .5f > view.center_x - view.pixels_per_unit / 3.f - .5f, "no trail behind the nozzle in a slow frame");
			for (int i = 0; i < flames_live; i++)
				check(flames[i].age <= (now - objects[flames[i].projectile & (N64_FLAME_OBJECTS - 1)].born) * 64 / 30, "no older than its own ticks");
		}
		for (float x = .1f; x < .9f; x += .01f)
		{
			float nearest = 1e9f, at = view.center_x + (x - view.eye[0]) * view.pixels_per_unit / 3.f;

			for (int i = 0; i < placed; i++)
				nearest = n64_min_f(nearest, fabsf((drawn[i].x0 + drawn[i].x1) * .5f - at) / width(i));
			hole = n64_max_f(hole, nearest);
		}
		check(hole < .8f, "the stream is closed in a slow frame");
	}
	/* a wall between two frames: each flame fades at the wall, not at its place of the frame before, nor at its birth; its
	trail does not reach behind the nozzle */
	int shown = 0;
	for (int ticks = 1; ticks <= 6; ticks++)
		for (int from = 0; from < ticks; from++)
		{
			float left;

			none();
			fire(2, 20, 0.f, .12f), fire(3, 21, 0.f, .12f);
			objects[20].born = objects[21].born = now + from;
			wall = ticks & 1 ? .05f : 1.f;
			while (objects[20].number)
				frame(ticks);
			/* (it fades from then on, not from the frame's beginning) */
			left = FLAME_FADE - (now - struck) * (64.f / 30.f);
			if (left < 1.5f)
				continue;
			check(flames_live == 2 && pictures() == 2, "both still show");
			for (int i = 0; i < 2; i++)
				check(fabsf(flames[i].position[0] - wall) < 1e-5f && !flames[i].in_the_air, "it fades where it struck");
			check(fabsf(flames[0].left - left) < 1.5f, "it fades from its end on");
			for (int i = 0; i < placed; i++)
				check((drawn[i].x0 + drawn[i].x1) * .5f > view.center_x - view.pixels_per_unit / 3.f - .5f, "no trail behind the nozzle from the wall");
			check(ticks & 1 || placed > own, "with a trail");
			/* (gone from the list's flight: what happens to the object later does not move it) */
			n64_flame_stops(flames[0].projectile, view.eye, view.eye, now, 0.f, 0);
			check(fabsf(flames[0].position[0] - wall) < 1e-5f, "it stays there");
			shown++;
		}
	/* struck in the second of three ticks: what goes on after it, in that frame and in the next ones */
	for (after = BOUNCES; after <= STUCK; after++)
	{
		none();
		fire(2, 20, 0.f, .12f);
		wall = .18f;
		frame(3);
		if (after == STUCK)
			n64_flame_stops(objects[20].number, objects[20].position, objects[20].velocity, now, 0.f, 0);
		for (int frames = 0; frames < 2; frames++, frame(1))
		{
			check(flames_live == 1, "it still shows");
			if (after == STUCK)
				check(fabsf(flames[0].position[0] - .18f) < 1e-5f && flames[0].left < FLAME_FADE, "it fades on the body, whatever becomes of that");
			else
				check(fabsf(flames[0].position[0] - objects[20].position[0]) < 1e-5f && flames[0].left == FLAME_FADE, "it burns on");
		}
		wall = 1e9f;
		if (after == STAYS)
		{
			for (int t = 0; t < 30; t++)
				frame(1);
			check(flames_live == 1 && pictures() == 1 && placed == 1 && (drawn[0].color & 0xFF) == 208, "on the map until its time is up");
		}
		else if (after == STUCK)
			check((frame(3), !flames_live), "and is gone");
	}
	/* one that burned on the map for a long time ends in the last tick of a slow frame: it fades too */
	none();
	fire(2, 20, 0.f, 0.f);
	for (int t = 0; t < 150; t++)
		frame(1);
	for (int t = 0; t < 5; t++)
		now++;
	n64_flame_stops(objects[20].number, objects[20].position, objects[20].velocity, now++, 0.f, 0);
	objects[20].number = 0;
	flames_update(6 / 30.f);
	check(flames_live == 1 && pictures() == 1, "an old one fades too");
	frame(1);
	check(flames_live == 1 && flames[0].left < FLAME_FADE, "from the next frame on");
	after = GONE;
	wall = 1e9f;
	check(shown > 12, "most of them");
	/* near the eye, where the pictures are at their largest, none */
	none();
	for (int t = 0; t < 30; t++)
	{
		if (t % 5 == 0)
			fire(t / 5 * 2 + 2, 20 + t, 0.f, .12f), fire(t / 5 * 2 + 3, 21 + t, 0.f, .12f);
		frame(1);
	}
	view.eye[1] = -.8f;
	check(pictures() > 0 && placed > own, "nearer, with trails still at the young flames");
	view.eye[1] = -.2f;
	check(pictures() > 0 && placed == own, "at the eye none");
	view.eye[1] = -3.f;
	/* another shooter's shots do not end a trail; a full view: the flames stay, the trails give way */
	none();
	shooter_of = by_object;
	fire(2, 20, 0.f, .12f);
	frame(3);
	fire(4, 21, 0.f, .12f);
	frame(1);
	check(!flames[0].next, "another shooter's");
	fire(6, 23, 0.f, .12f);
	frame(1);
	check(flames[1].next == 1 && !flames[0].next, "its own next shot");
	fire(8, 22, 0.f, .12f);
	frame(1);
	check(flames[0].next == 5, "five ticks later");
	/* the shooter is the whole number: neither another object with the same low bits, nor the next object in the same
	place, nor nobody, twice */
	none();
	shooter_of = by_list;
	memcpy(shooters, (long[8]){0x12340001, 0x12340101, 0x12350001, -1, -1, 0x12340001}, sizeof(shooters));
	for (int k = 0; k < 6; k++)
	{
		fire(2 * k + 2, 20 + k, 0.f, .12f);
		frame(1);
	}
	check(!flames[1].next, "object 257 is not object 1");
	check(!flames[2].next, "the next object in the same place");
	check(!flames[3].next && !flames[4].next, "nobody's are not one stream");
	check(flames[0].next == 5, "its own, five ticks later");
	none();
	shooter_of = by_object;
	projectile_views = 4;
	for (int t = 0; t < 30; t++)
	{
		for (int k = 0; k < 4; k++)
			fire(2 * (t * 4 + k), t * 4 + k, 0.f, .12f);
		frame(1);
		pictures();
		check(own == (flames_live < flames_drawn[3] ? flames_live : flames_drawn[3]) && placed <= flame_pictures[3], "the flames first");
	}
	/* (from the side, the shooters taking turns: more trails than places) */
	none();
	shooter_of = by_shot;
	{
		int most = 0;

		for (int t = 0; t < 30; t++)
		{
			fire(2 * t + 2, 40 + t, 0.f, .12f);
			frame(1);
			pictures();
			check(own == (flames_live < flames_drawn[3] ? flames_live : flames_drawn[3]), "the flames first");
			most = placed > most ? placed : most;
		}
		check(most > flames_drawn[3] && most <= flame_pictures[3], "trails, but no more pictures than places");
	}
	projectile_views = 1;
	/* seen along its way a stream needs none */
	none();
	shooter_of = 0;
	memset(view.forward, 0, 12), memset(view.right, 0, 12);
	view.forward[0] = 1.f; view.right[1] = -1.f;
	view.eye[0] = -.5f; view.eye[1] = 0.f;
	for (int t = 0; t < 20; t++)
	{
		if (t % 5 == 0)
			fire(t / 5 * 2 + 2, 20 + t, 0.f, .12f), fire(t / 5 * 2 + 3, 21 + t, 0.f, .12f);
		frame(1);
		check(pictures() == flames_live && placed == own, "none along the way");
	}
	printf(failed ? "" : "all right\n");
	return failed;
}
"""


def part(text, begin, end):
    start = text.index(begin)
    return text[start:text.index(end, start) + len(end)]


@unittest.skipUnless(COMPILER, "no C compiler")
class FlamesTest(unittest.TestCase):
    def flames(self, *fault):
        """The test's end and words; with a fault (a text, and what takes its place) planted in the program's code."""
        text = PARTICLES.read_text(encoding="utf-8")
        if fault:
            self.assertEqual(text.count(fault[0]), 1)
            text = text.replace(*fault)
        header = (ROOT / "port/n64/src/n64.h").read_text(encoding="utf-8")
        view = part(header, "struct n64_particle_view\n", "\n};\n")
        calls = part(header, "#define N64_FLAME_OBJECTS ", "long tick, float part, int stuck);")
        code = [HEAD, calls, view, part(text, "struct drawn\n", "\n};\n"), part(text, "#define FLAMES ", "unsigned short n64_flame_of[N64_FLAME_OBJECTS];\n"),
                part(text, "struct placed_flame\n", "\n};\n")]
        code += [part(text, name, "\n}\n") for name in (
            "void n64_flame(", "static void flame_flies(", "void n64_flame_stops(", "static void flames_update(", "static inline int place_drawn(", "static int place_trails(", "static int place_flames(")]
        # (how many of the pictures are the flames' own)
        self.assertEqual(code[-1].count("	return place_trails("), 1)
        code[-1] = code[-1].replace("	return place_trails(", "	own = count;\n	return place_trails(")
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / "flames.c", Path(folder) / "flames"
            source.write_text("\n".join(code) + MAIN, encoding="utf-8")
            subprocess.run([COMPILER, "-std=gnu11", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-fsanitize=undefined",
                            "-fno-sanitize-recover=all", str(source), "-o", str(program), "-lm"], check=True)
            done = subprocess.run([str(program)], capture_output=True, text=True)
        return done.returncode, done.stdout, done.stderr

    def test_every_flame_has_its_picture(self):
        self.maxDiff = None
        self.assertEqual(self.flames(), (0, "all right\n", ""))

    def test_planted_faults_show(self):
        for what, words, *fault in (
                ("the frame's time as every flame's age", "no trail behind the nozzle in a slow frame",
                 "flame_flies(f, velocity, (uint8_t)(now - f->tick));", "(void)now, flame_flies(f, velocity, (f->age + step) * (30.f / 64.f));"),
                ("a shooter's low bits", "object 257 is not object 1",
                 "flames[i].shooter == (int32_t)shooter", "(uint8_t)flames[i].shooter == (uint8_t)shooter"),
                ("a shooter's place", "the next object in the same place",
                 "flames[i].shooter == (int32_t)shooter", "(uint16_t)flames[i].shooter == (uint16_t)shooter"),
                ("nobody as a shooter", "nobody's are not one stream", " && shooter != -1", ""),
                ("no end between two frames", "it fades where it struck",
                 "			memcpy(flames[i].position, position, sizeof(flames[i].position));\n			flame_flies(", "			if (0) flame_flies("),
                ("a strike on a body that is not the end", "it fades on the body, whatever becomes of that", "in_the_air += !!stuck", "in_the_air += 0"),
                ("a fade from the frame's beginning", "it fades from its end on", "			gone = f->age == 255 ? 0 : n64_max_f(", "			(void)now, n64_max_f("),
                ("the fade of an old one by its age", "an old one fades too", "f->age == 255 ? 0 : ", ""),
                ("the end's whole tick", "no trail behind the nozzle from the wall", "(uint8_t)(tick - flames[i].tick) + part", "(uint8_t)(tick - flames[i].tick) + 1.f")):
            with self.subTest(what):
                end, said, _ = self.flames(*fault)
                self.assertEqual(end, 1)
                self.assertIn("FAILED: " + words + "\n", said)

    def test_the_game_enters_each_flame_once(self):
        text = re.sub(r"\s+", " ", (ROOT / "source/items/projectiles.c").read_text(encoding="utf-8"))
        self.assertIn("if (n64_flame_of[projectile_index & (N64_FLAME_OBJECTS - 1)] != (unsigned short)(projectile_index >> 16)) "
                      "n64_flame(projectile_index, (const float *)&projectile->object.position, projectile->object.owner_object_index, "
                      "game_time_get());", text)
        # (each tick, before it moves; the Xbox maps' flame, and a flame's end: test_n64_projectile_flags.py)
        self.assertIn("n64_look = FALSE; n64_fire = N64_PC_FLAMES; n64_flame_tick(projectile_index, projectile, definition);", text)


if __name__ == "__main__":
    unittest.main()
