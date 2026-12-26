"""Host test of the looping sounds on objects, without retail data: the port's own n64_sound_game.c, compiled with the host's
C compiler against small stand-ins for the engine's calls. A looping sound whose object's function says "silent" must not ask
where the object's node is; one that sounds is heard at that node, stops when its function or the distance silences it, and
then plays its end sound there.

Run from the repository root: python -m unittest discover -s tests -p test_n64_silent_loops.py
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / 'port' / 'n64' / 'game' / 'n64_sound_game.c'
CLASSES = ROOT / 'source' / 'sound' / 'sound_classes.h'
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

/* objects: there or gone, one node each, whose askers are counted; a function that lets their sound be heard, or not */
#define OBJECTS 32
static struct { int there, sounds; real_matrix4x3 node; } objects[OBJECTS];
static int asked;
static void *object_try_and_get(long index) { return index >= 0 && index < OBJECTS && objects[index].there ? &objects[index] : NULL; }
static real_matrix4x3 const *object_get_node_matrix(long index, short node) { (void)node; if (!object_try_and_get(index)) abort(); asked++; return &objects[index].node; }
static boolean object_get_function_value(long index, short function, real *scale) { (void)function; *scale = 1.f; return (boolean)objects[index].sounds; }
static real_point3d const marker_offset = { 0.5f, -0.25f, 0.75f };
static short object_get_marker_by_name(long index, char const *name, struct object_marker *marker, short count)
{
	(void)index, (void)name, (void)count;
	marker->node_index = 0;
	marker->node_matrix.position = marker_offset;
	return 1;
}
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

/* the sounds' records: START, LOOP and END, and the looping sound of the three */
enum { START, LOOP, END, LOOPING };
static void *tag_get(long group, long index);
static long tag_get_group_tag(long index) { return index == LOOPING ? LOOPING_SOUND_DEFINITION_TAG : SOUND_DEFINITION_TAG; }
static char const *tag_get_name(long index) { (void)index; return "a sound"; }

/* the voices: what they play, and the volume they were given last */
#define VOICES 64
static struct { int playing, file; float volume; } voices[VOICES];
static int ends;
static long n64_voice_play(int file, float volume, float pan, float rate, int priority, int loop)
{
	(void)pan, (void)rate, (void)priority, (void)loop;
	ends += file == END;
	for (int i = 0; i < VOICES; i++)
		if (!voices[i].playing)
		{
			voices[i].playing = 1, voices[i].file = file, voices[i].volume = volume;
			return i;
		}
	return -1;
}
static void n64_voice_set(long voice, float volume, float pan, float rate) { (void)pan, (void)rate; voices[voice].volume = volume; }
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

static struct { struct n64_sound_definition definition; struct n64_sound_pitch_range range; struct n64_sound_permutation permutation; } records[LOOPING];
static struct n64_looping_sound_definition looping_record;
static void *tag_get(long group, long index) { (void)group; return index == LOOPING ? (void *)&looping_record : (void *)&records[index]; }
static int failed;
static void check(int right, char const *what, int round) { if (!right && failed++ < 10) printf("%s (round %d)\n", what, round); }
static float chance(float low, float high) { return low + (high - low) * (float)rand() / (float)RAND_MAX; }

static void put(int object, float x, float y, float z)
{
	float turn = chance(0.f, 6.2831f), c = cosf(turn), s = sinf(turn);

	objects[object].there = 1;
	objects[object].node = (real_matrix4x3){ 1.f, { c, s, 0.f }, { -s, c, 0.f }, { 0.f, 0.f, 1.f }, { x, y, z } };
}

/* the distance from the sound's place to the nearest player, worked out by the test itself */
static double nearest(int object)
{
	real_matrix4x3 const *m = &objects[object].node;
	double x = m->position.x + m->forward.i * marker_offset.x + m->left.i * marker_offset.y;
	double y = m->position.y + m->forward.j * marker_offset.x + m->left.j * marker_offset.y;
	double z = m->position.z + marker_offset.z, least = 1e30;

	for (int i = 0; i < players; i++)
		least = fmin(least, sqrt(pow(x - cameras[i].position.x, 2) + pow(y - cameras[i].position.y, 2) + pow(z - cameras[i].position.z, 2)));
	return least;
}

int main(void)
{
	double const minimum = 2., maximum = 30.;
	int silent = 0, heard = 0, far = 0, ended = 0;

	for (int i = 0; i < LOOPING; i++)
	{
		records[i].definition = (struct n64_sound_definition){ .sound_class = 0, .pitch_range_count = 1, .minimum_distance = minimum, .maximum_distance = 200.f,
			.random_pitch_lower = 1.f, .random_pitch_upper = 1.f, .gain_modifier = 1.f, .zero_gain_modifier = 4096, .one_gain_modifier = 4096,
			.zero_pitch_modifier = 4096, .one_pitch_modifier = 4096 };
		records[i].range = (struct n64_sound_pitch_range){ .bend_lower = 0.f, .bend_upper = 9.f, .playback_rate = 1.f, .permutation_count = 1, .previous_permutation = NONE };
		records[i].permutation = (struct n64_sound_permutation){ .file = i, .gain = 255 };
	}
	looping_record = (struct n64_looping_sound_definition){ .track_count = 1, .maximum_distance = maximum, .tracks = { { START, LOOP, END, 1.f } } };

	for (int round = 0; round < 4000; round++)
	{
		int object = rand() % OBJECTS, was_heard = 0;
		float x = chance(-100.f, 100.f), y = chance(-100.f, 100.f), z = chance(-10.f, 10.f);
		long index;

		game_sound_initialize_for_new_map();
		memset(voices, 0, sizeof(voices));
		players = 1 + rand() % 4;
		for (int i = 0; i < players; i++)
			cameras[i] = (struct observer_result){ { x + chance(-40.f, 40.f), y + chance(-40.f, 40.f), z }, { 1.f, 0.f, 0.f }, { 0.f, 0.f, 1.f } };
		put(object, x, y, z);
		index = game_looping_sound_new(object, LOOPING, "a marker", 0);
		check(index != NONE, "no looping sound", round);
		for (int step = 0; step < 24; step++)
		{
			double distance;
			int sounds = 0;

			if (rand() % 4 == 0)
				objects[object].sounds = rand() % 2;
			put(object, x += chance(-3.f, 3.f), y += chance(-3.f, 3.f), z);
			distance = nearest(object);
			if (fabs(distance - maximum) < 0.01)
				continue;
			asked = ends = 0;
			game_sound_update(0.f);
			for (int i = 0; i < VOICES; i++)
			{
				if (voices[i].playing && voices[i].file == END)
					check(fabs(voices[i].volume - 0.7 * (distance < minimum ? 1. : minimum / distance)) < 0.002, "the end sound is not at its place", round);
				if (!voices[i].playing || voices[i].file == END)
					continue;
				sounds++;
				check(objects[object].sounds && distance < maximum, "a silent one is heard", round);
				/* (its start sound keeps the volume it began with) */
				if (voices[i].file == LOOP)
					check(fabs(voices[i].volume - 0.7 * (distance < minimum ? 1. : minimum / distance)) < 0.002, "the volume is not its place's", round);
				else if (rand() % 3 == 0)
					voices[i].playing = 0;
			}
			if (!objects[object].sounds)
			{
				silent++;
				/* (its end sound asks: as it starts, and as it plays) */
				check(asked <= 2 * ends, "a silent one asked for its place", round);
			}
			else
			{
				distance < maximum ? heard++ : far++;
				check(sounds == (distance < maximum), "it is not heard", round);
			}
			check(ends == (was_heard && !sounds), "its end sound", round);
			for (int i = 0; i < VOICES; i++)
				voices[i].playing &= voices[i].file != END;
			ended += ends;
			was_heard = sounds != 0;
		}
		objects[object].there = 0;
		game_sound_update(0.f);
		check(looping_get(index) == NULL, "it outlives its object", round);
		game_sound_dispose_from_old_map();
	}
	printf("%d silent, %d heard, %d too far, %d ended, %d checks failed\n", silent, heard, far, ended, failed);
	return failed || !silent || !heard || !far || !ended;
}
'''


@unittest.skipUnless(CC, 'no C compiler')
class SilentLoops(unittest.TestCase):
    def test_silent_loops_ask_for_no_place(self):
        names = re.search(r'enum sound_class\n\{.*?\n\};\n', CLASSES.read_text(), re.S).group(0)
        source = re.sub(r'^#include .*$', '', SOURCE.read_text(), flags=re.M)
        with tempfile.TemporaryDirectory() as folder:
            program, code = Path(folder) / 'silent_loops', Path(folder) / 'silent_loops.c'
            code.write_text(STAND_IN + names + source + MAIN)
            subprocess.run([CC, '-std=gnu11', '-O1', '-w', '-o', str(program), str(code), '-lm'], check=True)
            result = subprocess.run([str(program)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
