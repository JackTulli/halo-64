"""Host test of the game's sounds on objects, without retail data: the port's own n64_sound_game.c, compiled with the
host's C compiler against small stand-ins for the engine's calls. A sound that starts on an object follows it. When the
object is deleted while the sound plays, the sound must play on at the last place, as in Halo's own sound manager
(sound_manager.c, refresh_sound); only speech stops. Which classes are speech is read from Halo's table (sound_classes.c).

Run from the repository root: python -m unittest discover -s tests -p test_n64_sound_last_place.py
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / 'port' / 'n64' / 'game' / 'n64_sound_game.c'
CLASSES = ROOT / 'source' / 'sound'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

STAND_IN = r'''
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
/* (the N64's long has 4 bytes) */
#define long int

/* ---------- the engine's, as far as n64_sound_game.c uses it */
typedef float real;
typedef unsigned char boolean, byte;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real scale; real_vector3d forward, left, up; real_point3d position; } real_matrix4x3;
#define TRUE 1
#define FALSE 0
#define NONE (-1)
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define PIN(value, low, high) ((value) < (low) ? (low) : (value) > (high) ? (high) : (value))
#define MAXIMUM_LOCAL_PLAYERS 4
#define SOUND_DEFINITION_TAG 1
#define LOOPING_SOUND_DEFINITION_TAG 2
struct location { short cluster_index; };
struct sound_location { real_point3d position; };
struct object_marker { short node_index; real_matrix4x3 node_matrix; };
struct observer_result { real_point3d position; real_vector3d forward, up; };
struct block { long count; };
struct structure_bsp { struct block clusters, background_sound_palette; };
struct structure_cluster { short background_sound_palette_index; };
struct structure_background_sound_palette_entry { struct { long index; } background_sound; };
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((void)(block), (type *)NULL)
static struct structure_bsp *global_structure_bsp_get(void) { return NULL; }
static void scenario_location_from_point(struct location *location, real_point3d const *point) { (void)point; location->cluster_index = NONE; }

/* objects: there or gone, one node each */
#define OBJECTS 32
static struct { int there; real_matrix4x3 node; } objects[OBJECTS];
static void *object_try_and_get(long index) { return index >= 0 && index < OBJECTS && objects[index].there ? &objects[index] : NULL; }
static real_matrix4x3 const *object_get_node_matrix(long index, short node) { (void)node; if (!object_try_and_get(index)) abort(); return &objects[index].node; }
static boolean object_get_function_value(long index, short function, real *scale) { (void)index, (void)function; *scale = 1.f; return TRUE; }
static short object_get_marker_by_name(long index, char const *name, struct object_marker *marker, short count) { (void)index, (void)name, (void)marker, (void)count; return 0; }
static real_point3d *matrix4x3_transform_point(real_matrix4x3 const *m, real_point3d const *p, real_point3d *out)
{
	real x = p->x * m->scale, y = p->y * m->scale, z = p->z * m->scale;

	out->x = m->forward.i * x + m->left.i * y + m->up.i * z + m->position.x;
	out->y = m->forward.j * x + m->left.j * y + m->up.j * z + m->position.y;
	out->z = m->forward.k * x + m->left.k * y + m->up.k * z + m->position.z;
	return out;
}

/* the players' cameras */
static struct observer_result cameras[MAXIMUM_LOCAL_PLAYERS];
static short players;
static short local_player_count(void) { return players; }
static long local_player_get_player_index(short i) { return i < players ? i : NONE; }
static struct observer_result const *observer_get_camera(short i) { return &cameras[i]; }

/* the sounds' records: one a class (and its distances) */
static void *tag_get(long group, long index);
static long tag_get_group_tag(long index) { (void)index; return SOUND_DEFINITION_TAG; }
static char const *tag_get_name(long index) { (void)index; return "a sound"; }

/* the voices: the volume and the side they were given last */
#define VOICES 64
static struct { int playing; float volume, pan; } voices[VOICES];
static long next_voice;
static long n64_voice_play(int file, float volume, float pan, float rate, int priority, int loop)
{
	(void)file, (void)rate, (void)priority, (void)loop;
	next_voice = (next_voice + 1) % VOICES;
	voices[next_voice].playing = 1, voices[next_voice].volume = volume, voices[next_voice].pan = pan;
	return next_voice;
}
static void n64_voice_set(long voice, float volume, float pan, float rate) { (void)rate; voices[voice].volume = volume, voices[voice].pan = pan; }
static int n64_voice_playing(long voice) { return voices[voice].playing; }
static void n64_voice_stop(long voice) { voices[voice].playing = 0; }
static int n64_sound_load_map(char const *name) { (void)name; return 1; }
static void n64_sound_unload_map(void) { }
static void n64_sound_statistics(unsigned long *a, unsigned long *b, unsigned long *c) { *a = *b = *c = 0; }
static int n64_debug_flag(char const *name) { (void)name; return 0; }
static void n64_log(char const *line) { (void)line; }
static unsigned long n64_heap_free(void) { return 0; }
static unsigned long n64_ticks(void) { return 1; }
'''

MAIN = r'''
/* ---------- the test */
char const *n64_loaded_map_name(void) { return "a map"; }

static struct { struct n64_sound_definition definition; struct n64_sound_pitch_range range; struct n64_sound_permutation permutation; } records[NUMBER_OF_N64_SOUND_CLASSES];
static void *tag_get(long group, long index) { (void)group; return &records[index]; }
static int const speech[NUMBER_OF_N64_SOUND_CLASSES] = { SPEECH };
static int failed;
static void check(int right, char const *what, int a) { if (!right && failed++ < 10) printf("%s (%d)\n", what, a); }
static float chance(float low, float high) { return low + (high - low) * (float)rand() / (float)RAND_MAX; }

/* how a sound is heard at a place, worked out by the test itself: the nearest player, minimum / distance, silent past
the maximum; the side: how far to the camera's right, less within the minimum distance */
static void expected(real_point3d const *place, int sound, float *volume, float *pan)
{
	double least = 1e30, right = 0, minimum = records[sound].definition.minimum_distance;

	for (int i = 0; i < players; i++)
	{
		struct observer_result const *c = &cameras[i];
		double x = place->x - c->position.x, y = place->y - c->position.y, z = place->z - c->position.z;
		double distance = sqrt(x * x + y * y + z * z);

		if (distance < least)
		{
			least = distance;
			/* forward x up */
			right = x * (c->forward.j * c->up.k - c->forward.k * c->up.j) + y * (c->forward.k * c->up.i - c->forward.i * c->up.k) +
				z * (c->forward.i * c->up.j - c->forward.j * c->up.i);
			right /= distance;
		}
	}
	*volume = least > records[sound].definition.maximum_distance ? 0.f : 0.7f * (float)(least < minimum ? 1. : minimum / least);
	*pan = *volume == 0.f ? 0.f : (float)(least < minimum ? right * least / minimum : right);
}

static void look(int i, float x, float y, float z)
{
	float turn = chance(0.f, 6.2831f);

	cameras[i].position = (real_point3d){ x, y, z };
	cameras[i].forward = (real_vector3d){ cosf(turn), sinf(turn), 0.f };
	cameras[i].up = (real_vector3d){ 0.f, 0.f, 1.f };
}

static void put(int object, float x, float y, float z)
{
	float turn = chance(0.f, 6.2831f), c = cosf(turn), s = sinf(turn);

	objects[object].there = 1;
	objects[object].node = (real_matrix4x3){ 1.f, { c, s, 0.f }, { -s, c, 0.f }, { 0.f, 0.f, 1.f }, { x, y, z } };
}

static void heard_at(real_point3d const *place, int sound, long voice, char const *what, int a)
{
	float volume, pan;

	expected(place, sound, &volume, &pan);
	check(voices[voice].playing && fabsf(voices[voice].volume - volume) < 0.002f, what, a);
	check(volume == 0.f || fabsf(voices[voice].pan - pan) < 0.01f, "the side is wrong", a);
}

int main(void)
{
	real_point3d offset, place;
	real_vector3d forward = { 1.f, 0.f, 0.f };
	int stopped = 0, went_on = 0;

	for (int i = 0; i < NUMBER_OF_N64_SOUND_CLASSES; i++)
	{
		records[i].definition = (struct n64_sound_definition){ .sound_class = i, .pitch_range_count = 1, .minimum_distance = 2.f, .maximum_distance = 40.f,
			.random_pitch_lower = 1.f, .random_pitch_upper = 1.f, .gain_modifier = 1.f, .zero_gain_modifier = 4096, .one_gain_modifier = 4096,
			.zero_pitch_modifier = 4096, .one_pitch_modifier = 4096 };
		records[i].range = (struct n64_sound_pitch_range){ .bend_lower = 0.f, .bend_upper = 9.f, .playback_rate = 1.f, .permutation_count = 1, .previous_permutation = NONE };
		records[i].permutation = (struct n64_sound_permutation){ .file = 1, .gain = 255 };
	}
	game_sound_initialize_for_new_map();

	/* any class of sound on an object that turns and moves, 1 to 4 players who move; the object is deleted at any time,
	also in the tick of the sound's start */
	for (int round = 0; round < 20000; round++)
	{
		int sound = round % NUMBER_OF_N64_SOUND_CLASSES, object = rand() % OBJECTS, frames = rand() % 4;
		float x = chance(-100.f, 100.f), y = chance(-100.f, 100.f), z = chance(-10.f, 10.f);
		long index, voice;

		players = 1 + rand() % 4;
		for (int i = 0; i < players; i++)
			look(i, x + chance(-15.f, 15.f), y + chance(-15.f, 15.f), z + chance(-3.f, 3.f));
		/* (one time in four a player is at the map's origin) */
		if (players > 1 && rand() % 4 == 0)
			look(players - 1, 0.5f, 0.5f, 0.5f);
		put(object, x, y, z);
		offset = (real_point3d){ chance(-1.f, 1.f), chance(-1.f, 1.f), chance(0.f, 1.f) };
		game_sound_update(0.f);
		index = object_impulse_sound_new(object, sound, 0, &offset, &forward, 1.f);
		check(index != NONE, "no sound", round);
		if (index == NONE)
			continue;
		voice = playing_get(index)->voice;
		matrix4x3_transform_point(&objects[object].node, &offset, &place);
		heard_at(&place, sound, voice, "the start is wrong", round);
		for (int i = 0; i < frames; i++)
		{
			put(object, x += chance(-1.f, 1.f), y += chance(-1.f, 1.f), z);
			matrix4x3_transform_point(&objects[object].node, &offset, &place);
			game_sound_update(0.f);
			heard_at(&place, sound, voice, "it does not follow its object", round);
		}
		objects[object].there = 0;
		for (int i = 0; i < 4; i++)
		{
			for (int j = 0; j < players; j++)
				look(j, cameras[j].position.x + chance(-1.f, 1.f), cameras[j].position.y + chance(-1.f, 1.f), cameras[j].position.z);
			game_sound_update(0.f);
			if (speech[sound])
				check(!voices[voice].playing, "speech goes on without its speaker", sound);
			else
				heard_at(&place, sound, voice, "it is not at the last place", round);
		}
		speech[sound] ? stopped++ : went_on++;
		game_sound_dispose_from_old_map();
		game_sound_initialize_for_new_map();
	}
	printf("%d went on, %d stopped, %d checks failed\n", went_on, stopped, failed);
	return failed || !stopped || !went_on;
}
'''


@unittest.skipUnless(CC, 'no C compiler')
class SoundLastPlace(unittest.TestCase):
    def test_deleted_objects_sound_stays(self):
        # Halo's table: a class a line, whether it is speech the fourth value
        rows = re.findall(r'^\tSOUND_CLASS_DEFINITION\(([^)]*)\),', (CLASSES / 'sound_classes.c').read_text(), re.M)
        self.assertEqual(len(rows), 51)
        speech = [row.split(',')[3].strip() for row in rows]
        self.assertIn('1', speech)
        names = re.search(r'enum sound_class\n\{.*?\n\};\n', (CLASSES / 'sound_classes.h').read_text(), re.S).group(0)
        source = re.sub(r'^#include .*$', '', SOURCE.read_text(), flags=re.M)
        with tempfile.TemporaryDirectory() as folder:
            program, code = Path(folder) / 'last_place', Path(folder) / 'last_place.c'
            code.write_text(STAND_IN + names + source + MAIN.replace('SPEECH', ', '.join(speech)))
            subprocess.run([CC, '-std=gnu11', '-O1', '-w', '-o', str(program), str(code), '-lm'], check=True)
            result = subprocess.run([str(program)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
