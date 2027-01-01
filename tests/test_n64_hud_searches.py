"""Two things that the HUD works out for each view.
The player one looks at (source/game/game_engine.c, find_closest_player_index): if the question before its search finds no player's
body (player_near_aim), the search names nobody either.
The motion tracker (source/interface/motion_sensor.c, render_motion_sensor): a past state's turn and the sizes of the blips are worked
out once, and every blip is drawn with the same bits as with a new turn and a new size for each.
All are the game's own functions, cut from its files and compiled for this machine, with crowds and trackers by chance."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'source'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

COMMON = r'''
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned char boolean, byte;
typedef float real;
enum { FALSE, TRUE, NONE = -1 };
#define HALO_N64
#define FLAG(bit) (1U << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define NUMBEROF(array) ((int)(sizeof(array) / sizeof((array)[0])))
#define PIN(x, low, high) ((x) < (low) ? (low) : (x) > (high) ? (high) : (x))
#define match_assert(file, line, what)
#define match_vassert(file, line, what, text)
typedef struct { real x, y; } real_point2d;
typedef struct { real i, j; } real_vector2d;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
static uint64_t seed = 88172645463325252ull;
static unsigned rnd(void) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return seed >> 32; }
static int chance(int n) { return rnd() % n == 0; }
static real fr(double a, double b) { return a + (b - a)*(rnd() / 4294967296.); }
'''

NAME = COMMON + r'''
static real dot_product3d(real_vector3d const *a, real_vector3d const *b) { return a->i*b->i + a->j*b->j + a->k*b->k; }
static real magnitude_squared3d(real_vector3d const *a) { return dot_product3d(a, a); }
static void cross_product3d(real_vector3d const *a, real_vector3d const *b, real_vector3d *c) { real_vector3d r = {a->j*b->k - a->k*b->j, a->k*b->i - a->i*b->k, a->i*b->j - a->j*b->i}; *c = r; }
static void vector_from_points3d(real_point3d const *a, real_point3d const *b, real_vector3d *v) { v->i = b->x - a->x; v->j = b->y - a->y; v->k = b->z - a->z; }
static real normalize3d(real_vector3d *v) { real m = sqrtf(magnitude_squared3d(v)); if (fabsf(m) < 0.0001f) return 0.f; v->i /= m; v->j /= m; v->k /= m; return m; }
static void limit3d(real_vector3d *v, real most) { real m = sqrtf(magnitude_squared3d(v)); if (m > most) { v->i *= most/m; v->j *= most/m; v->k *= most/m; } }
#define arccosine acosf
enum { _object_type_biped, _object_type_vehicle, _object_dead_bit = 2, _object_invisible_bit = 0, _object_mask_biped = 1, _object_mask_unit = 3, OBJECTS = 24, PLAYERS = 16 };
struct unit_datum { struct { int type, flags, damage_flags; real_point3d position; } object; struct { real active_camouflage; } unit; real_point3d base; real_vector3d height; real width; int gone, seen, clear; };
#define object_datum unit_datum
static struct unit_datum objects[OBJECTS]; static int object_count, order[OBJECTS], searches;
#define object_get(index) (&objects[index])
#define unit_get(index) (&objects[index])
static struct unit_datum *unit_try_and_get(long index) { return objects[index].gone ? NULL : &objects[index]; }
struct player_datum { long unit_index, unknown7c; short local_player_index; int there; };
static struct player_datum players[PLAYERS]; static void *player_data;
#define player_get(index) (&players[index])
struct data_iterator { long at, datum_index; };
static void data_iterator_new(struct data_iterator *iterator, void *data) { iterator->at = 0; iterator->datum_index = NONE; }
static void *data_iterator_next(struct data_iterator *iterator)
{
	while (iterator->at < PLAYERS) { long index = iterator->at++; if (players[index].there) { iterator->datum_index = index; return &players[index]; } }
	return NULL;
}
static long player_index_from_unit_index(long unit_index) { long k, found = NONE; for (k = 0; k < PLAYERS; k++) if (players[k].there && players[k].unit_index == unit_index) found = k; return found; }
static long target = NONE; static real level; static real_point3d eye; static real_vector3d facing; static boolean n64_screen_cheat;
static real player_control_get_autoaim_level(long index) { return level; }
static long player_control_get_target_object_index(long index) { return target; }
static void unit_get_camera_position(long index, real_point3d *position) { *position = eye; }
static void player_control_get_facing_direction(long index, real_vector3d *direction) { *direction = facing; }
static void biped_get_autoaim_pill(long index, real_point3d *base, real_vector3d *height, real *width) { *base = objects[index].base; *height = objects[index].height; *width = objects[index].width; }
static boolean aim_assist_clear_line_of_sight(real_point3d const *a, real_point3d const *b, long unit, long object) { return objects[object].clear; }
static long find_objects_from_point_vector(real_point3d const *position, real_vector3d const *direction, boolean (*wanted)(long, void *), void *data, long most, long *indices)
{
	long k, count = 0; searches++;
	for (k = 0; k < object_count && count < most; k++) { int index = order[k]; if (!objects[index].gone && objects[index].seen && wanted(index, data)) indices[count++] = index; }
	return count;
}
static boolean find_closest_player_callback(long object_index, long const *excluded_player_index);
'''

NAME_MAIN = r'''
int main(int argc, char **argv)
{
	long n, named = 0, nobody = 0, alone = 0, needless = 0, strangers = 0;

	for (n = 0; n < atol(argv[1]); n++)
	{
		int k, self = rnd() % PLAYERS, near; long first, second; real l;

		eye.x = fr(-5, 5); eye.y = fr(-5, 5); eye.z = fr(-2, 2);
		facing.i = fr(-1, 1); facing.j = fr(-1, 1); facing.k = fr(-.3, .3);
		l = sqrtf(magnitude_squared3d(&facing)); if (l < 0.01f) continue;
		facing.i /= l; facing.j /= l; facing.k /= l;
		n64_screen_cheat = chance(30); level = chance(3) ? 0.f : 1.f;
		object_count = 1 + rnd() % OBJECTS; near = chance(2);
		for (k = 0; k < object_count; k++)
		{
			struct unit_datum *object = &objects[k]; real away = near ? fr(0, 24) : fr(10, 60), aside = chance(2) ? 0.1f*away : 30.f;

			memset(object, 0, sizeof(*object));
			object->object.type = chance(5) ? _object_type_vehicle : _object_type_biped;
			object->object.flags = chance(8) ? rnd() : rnd() & ~FLAG(_object_invisible_bit); object->object.damage_flags = chance(8) ? rnd() : 0;
			object->object.position.x = eye.x + facing.i*away + fr(-aside, aside); object->object.position.y = eye.y + facing.j*away + fr(-aside, aside); object->object.position.z = eye.z + facing.k*away + fr(-1, 1);
			object->unit.active_camouflage = chance(4) ? 1.f : fr(0, 1);
			object->base = object->object.position; object->height.k = chance(8) ? 0.f : fr(0.1, 0.7); object->width = fr(0, 0.4);
			/* (aboard: its own place is one inside of its vehicle) */
			if (chance(6)) { object->object.position.x = fr(-1, 1); object->object.position.y = fr(-1, 1); object->object.position.z = fr(0, 1); }
			object->gone = chance(12); object->seen = !chance(5); object->clear = !chance(3);
			order[k] = k;
		}
		for (k = object_count - 1; k > 0; k--) { int other = rnd() % (k + 1), kept = order[k]; order[k] = order[other]; order[other] = kept; }
		for (k = 0; k < PLAYERS; k++)
		{
			players[k].there = k == self || !chance(3); players[k].local_player_index = k == self ? 0 : NONE;
			players[k].unit_index = k < object_count && !chance(5) ? k : NONE; players[k].unknown7c = chance(3) ? (long)(rnd() % PLAYERS) : NONE;
		}
		players[self].unit_index = rnd() % object_count; objects[players[self].unit_index].gone = 0;
		target = chance(20) ? (long)(rnd() % object_count) : NONE;
		always = 1; first = find_closest_player_index(self);
		always = 0; searches = 0; second = find_closest_player_index(self);
		if (first != second) { printf("crowd %ld: the search names %ld, with the question before it %ld\n", n, first, second); return 1; }
		named += first != NONE; nobody += first == NONE; alone += !searches && target == NONE; needless += searches && first == NONE;
	}
	printf("%ld %ld %ld %ld\n", named, nobody, alone, needless);
	return 0;
}
'''

TRACKER = COMMON + r'''
#define sine sinf
#define cosine cosf
#define power powf
static real square_root(real x) { return sqrtf(x); }
static real magnitude_squared2d(real_vector2d const *a) { return a->i*a->i + a->j*a->j; }
static void scale_vector2d(real_vector2d const *a, real s, real_vector2d *b) { b->i = a->i*s; b->j = a->j*s; }
static void rotate_vector2d(real_vector2d const *v, real s, real c, real_vector2d *result) { real j = s*v->i + c*v->j, i = c*v->i - s*v->j; result->i = i; result->j = j; }
typedef struct { short x, y; } point2d; typedef struct { real red, green, blue; } real_rgb_color; typedef int director_perspective;
enum { STACK_BUFFER_LENGTH = 4, _director_perspective_neutral = 1, _director_perspective_scripted, _blip_type_none = 0, _blip_type_custom = 6, _hud_blip_type_medium = 0 };
enum { MAXIMUM_MOTION_SENSOR_BLIPS = 16, MAX_CUSTOM_BLIPS = 16, MOTION_SENSOR_HISTORY_COUNT = 10 };
#define csmemset memset
#define get_return_eip() 0L
static real_rgb_color blip_colors[7];
static int perspective_now; static int director_get_perspective(short index) { return perspective_now; }
static struct { struct { real motion_sensor_scale, motion_sensor_range; } defaults; } hud_globals[1];
static real_point2d center_point; static real sweep_theta; static long now; static int goals;
static long game_time_get(void) { return now; }
static boolean game_engine_get_goal_in_use(short index) { return goals >> (index & 7) & 1; }
static void blip_begin(real_point2d const *reference, long unused, boolean in_multiplayer, short local_player_index) {}
static void rasterizer_hud_motion_sensor_blip_end(real_point2d const *center, real sweep) {}
static real blip_size_get(char size) { return 1.f + size*0.37f; }
static byte drawn[1 << 16]; static int drawn_size; static long blips;
static void note(void const *data, int size) { memcpy(drawn + drawn_size, data, size); drawn_size += size; }
static void rasterizer_hud_motion_sensor_blip_draw(real_point2d const *position, real intensity, real size, real_rgb_color const *color, boolean large)
{ note(position, sizeof(*position)); note(&intensity, 4); note(&size, 4); note(&color, sizeof(color)); note(&large, 1); blips++; }
static int always;
'''

TRACKER_MAIN = r'''
int main(int argc, char **argv)
{
	static byte kept[1 << 16]; static struct motion_sensor_globals_definition all; long n;

	motion_sensor_globals = &all;
	for (n = 0; n < atol(argv[1]); n++)
	{
		int p = rnd() % 4, h, b, size; point2d reference = {0, 0};

		hud_globals->defaults.motion_sensor_scale = fr(10, 60); hud_globals->defaults.motion_sensor_range = chance(5) ? fr(1, 40) : 15.f;
		now = rnd() % 100000; goals = rnd(); all.active_sensor_index = rnd() % MOTION_SENSOR_HISTORY_COUNT; perspective_now = chance(20) ? 1 : 0;
		for (h = 0; h < MOTION_SENSOR_HISTORY_COUNT; h++)
		{
			struct motion_sensor_datum *sensor = &all.players[p].sensor_data[h];

			sensor->yaw = chance(10) ? 0.f : fr(-8, 8); sensor->custom_blip_count = chance(2) ? 0 : rnd() % 17;
			for (b = 0; b < 16; b++)
			{
				sensor->blips[b].type = chance(3) ? 1 + rnd() % 6 : 0; sensor->blips[b].size = rnd() % 3; sensor->blips[b].position.x = rnd(); sensor->blips[b].position.y = rnd();
				sensor->custom_blips[b].x = chance(9) ? 0 : rnd(); sensor->custom_blips[b].y = chance(9) ? 0 : rnd(); sensor->custom_blip_goal_indices[b] = rnd() % 8;
			}
		}
		always = 1; drawn_size = 0; render_motion_sensor(p, 1, &reference); size = drawn_size; memcpy(kept, drawn, size);
		always = 0; drawn_size = 0; render_motion_sensor(p, 1, &reference);
		if (size != drawn_size || memcmp(kept, drawn, size)) { printf("tracker %ld differs\n", n); return 1; }
	}
	printf("%ld\n", blips);
	return 0;
}
'''


def read(name):
    return (SOURCE / name).read_bytes().decode('latin-1').replace('\r\n', '\n')


def function(source, head):
    """a function of the file, from its head (the one with a body) to its closing brace"""
    for found in re.finditer(re.escape(head) + r'\([^;{]*\)\n\{\n.*?\n\}\n', source, re.S):
        return found[0]
    raise AssertionError('no ' + head)


@unittest.skipIf(CC is None, 'no C compiler')
class HudSearchTests(unittest.TestCase):
    def setUp(self):
        engine, aim, sensor = read('game/game_engine.c'), read('game/aim_assist.c'), read('interface/motion_sensor.c')
        start = engine.index('#define FIND_CLOSEST_PLAYER_ANGLE')
        name = '\n'.join((function(aim, 'static void object_compute_autoaim_target'), function(aim, 'boolean n64_autoaim_target_in_angle'),
                          function(aim, 'boolean n64_autoaim_compute_target_within'), 'static int always;',
                          engine[start:engine.index('\n', start) + 1], function(engine, 'static boolean player_near_aim'),
                          function(engine, 'static long find_closest_player_index'), function(engine, 'static boolean find_closest_player_callback')))
        # (the second way: the search without the question)
        question = 'if (!player_near_aim('
        self.assertEqual(name.count(question), 1)
        self.name = NAME + name.replace(question, 'if (!always && !player_near_aim(') + NAME_MAIN
        structures = sensor[sensor.index('struct tiny_point2d\n'):sensor.index('typedef char motion_sensor_blip_size_assert')]
        turn = sensor[sensor.index('struct blip_turn\n'):sensor.index('/* ---------- prototypes */')]
        tracker = '\n'.join((structures, turn, 'static struct motion_sensor_globals_definition *motion_sensor_globals;',
                             function(sensor, 'static void tiny_point2d_get'), function(sensor, 'static struct motion_sensor_player *get_motion_sensor_data'),
                             function(sensor, 'static void render_blip'), function(sensor, 'static void render_motion_sensor')))
        # (the second way: a new turn and a new size each time)
        for known in ('if (!turn->known)', 'if (history_radii[history_index] == 0.0f)'):
            self.assertEqual(tracker.count(known), 1)
            tracker = tracker.replace(known, 'if (always || ' + known[4:])
        self.tracker = TRACKER + tracker + TRACKER_MAIN

    def run_c(self, source, count):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'program'
            (Path(folder) / 'program.c').write_text(source)
            # (the N64's CPU has no fused multiply-add, and its compiler's char has a sign: a blip's place is two of them)
            made = subprocess.run([CC, '-std=gnu11', '-O1', '-w', '-fsigned-char', '-ffp-contract=off', str(Path(folder) / 'program.c'), '-o', str(program), '-lm'],
                                  text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:4000])
            ran = subprocess.run([str(program), str(count)], text=True, capture_output=True, timeout=600)
            return ran.returncode, ran.stdout[-2000:] + ran.stderr[-2000:]

    def faults(self, source, count, faults):
        for right, wrong in faults:
            with self.subTest(wrong):
                self.assertEqual(source.count(right), 1, right)
                code, text = self.run_c(source.replace(right, wrong), count)
                self.assertEqual(code, 1, text)

    def test_nobody_near_is_nobody_named(self):
        code, text = self.run_c(self.name, 400000)
        self.assertEqual(code, 0, text)
        named, nobody, alone, needless = map(int, text.split())
        # (names were found, and most searches for nobody were left out)
        self.assertGreater(named, 20000, text)
        self.assertGreater(alone, 100000, text)
        self.assertGreater(nobody, alone, text)

    def test_faults_of_the_question_are_found(self):
        near = 'if (y * y + (x * x + z * z) < 400.0f &&\n\t\t\tfind_closest'
        self.faults(self.name, 400000, (
            (near, near.replace('400.0f', '300.0f')),                                                            # a shorter reach than the search's
            ('\t\tx = candidate->object.position.x - camera_position->x;', '\t\tx = candidate->base.x - camera_position->x;'),  # another place of one aboard
            ('\t\t\t\tcamera_position,\n\t\t\t\tfacing_direction,\n\t\t\t\tFIND_CLOSEST_PLAYER_ANGLE,', '\t\t\t\tcamera_position,\n\t\t\t\tfacing_direction,\n\t\t\t\tFIND_CLOSEST_PLAYER_ANGLE*0.9f,'),
            ('if (iterator.datum_index == player_index ||', 'if (other->unknown7c != NONE || iterator.datum_index == player_index ||')))   # a player forgotten

    def test_every_blip_is_the_same(self):
        code, text = self.run_c(self.tracker, 5000)
        self.assertEqual(code, 0, text)
        self.assertGreater(int(text), 500000, text)

    def test_faults_of_the_tracker_are_found(self):
        self.faults(self.tracker, 500, (
            ('\t\tturn.known = FALSE;\n', '\t\tturn.known = history_index && turn.known;\n'),                     # the turn of the state before
            ('radius = history_radii[history_index];', 'radius = history_radii[always ? history_index : 0];'),   # one size for all
            ('turn->cosine = cosine(-turn->yaw);', 'turn->cosine = always ? cosine(-turn->yaw) : 1.f - turn->sine*turn->sine;')))


if __name__ == '__main__':
    unittest.main()
