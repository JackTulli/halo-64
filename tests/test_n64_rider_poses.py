"""The pose of a bot in a seat that waits until something asks for it (source/objects/objects.c, n64_rider_poses) against
the pose that its tick would have made. The game's own functions, cut from objects.c, are compiled for this machine; what they
call is a stand-in whose matrices are numbers mixed from all that a pose is made from. No map is needed."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'source' / 'objects' / 'objects.c'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

PRELUDE = r'''
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned char byte;
typedef unsigned char boolean;
typedef float real;
enum { FALSE, TRUE, NONE = -1 };
#define FLAG(bit) (1UL << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define NUMBEROF(array) ((int)(sizeof(array) / sizeof((array)[0])))
#define csmemcpy memcpy
#define csmemset memset
enum { MAXIMUM_NODES_PER_MODEL = 64, NODES = 40, RIDERS = 12, CARS = 4, OBJECTS = RIDERS + CARS };
enum { _object_type_biped, _object_type_vehicle };
enum { _object_animates_automatically_bit, _object_mirrored_bit };
struct tag_block { int count; void *address; };
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)(block)->address + (index))
/* (a matrix is one number here: every step mixes it, none loses the order) */
typedef struct { uint64_t n; } real_matrix4x3;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real i, j, k, w; } real_quaternion;
struct object_animation_state { short index, frame; };
struct unit_animation { int state[6]; };
struct object_marker { short node_index; real_matrix4x3 node_matrix, matrix; };
struct model_node { short parent_node_index; };
struct model_marker_instance { byte region_index, permutation_index; short node_index; real_point3d translation; real_quaternion rotation; };
struct model_marker { struct tag_block instances; };
struct model { struct tag_block nodes, markers; };
struct animation_graph { struct tag_block object_overlays; };
struct object_definition { struct { struct { long index; } model, animation_graph; } object; };
struct object_fields { short type; long definition_index, parent_object_index, first_child_object_index; short parent_node_index; unsigned long flags;
	real_point3d position; real_vector3d forward, up; real scale; struct object_animation_state animation; byte region_permutations[8];
	real_point3d bounding_sphere_center; real bounding_sphere_radius; };
struct unit_fields { long player_index; short current_weapon_index, override_emotion_animation_index; real_vector3d aiming_vector, looking_vector, seat_acceleration;
	real mouth_aperture; struct unit_animation animation; };
struct object_datum { struct object_fields object; };
struct unit_datum { struct object_fields object; struct unit_fields unit; };
struct player_datum { short local_player_index; };
static void n64_object_reach_set(long object_index, struct object_datum const *object) { (void)object_index; (void)object; }
static struct unit_datum units[OBJECTS]; static long names[OBJECTS]; static real_matrix4x3 nodes[OBJECTS][NODES];
static struct player_datum players[OBJECTS];
static struct model_node model_nodes[NODES]; static struct model_marker_instance places[9]; static struct model_marker markers[8];
static struct model the_model = {{NODES, model_nodes}, {8, markers}};
static struct animation_graph the_graph; static struct object_definition the_definition;
static int n64_object_poses_wait, made, made_whole, bad;
static void check(int right, char const *what, int round) { if (!right && bad++ < 10) printf("%s (round %d)\n", what, round); }
static int slot(long index) { return (int)(index & 0xffff); }
static struct object_datum *object_try_and_get(long index) { return index != NONE && names[slot(index)] == index ? (struct object_datum *)&units[slot(index)] : NULL; }
static struct object_datum *object_get(long index) { struct object_datum *object = object_try_and_get(index); if (!object) { printf("an object that is gone\n"); exit(1); } return object; }
#define object_definition_get(index) (&the_definition)
#define model_definition_get(index) (&the_model)
#define animation_graph_definition_get(index) (&the_graph)
#define player_get(index) (&players[index])
#define N64_OBJECT_BLOCK(object, block) nodes[(struct unit_datum *)(object) - units]
static uint64_t mix(uint64_t a, uint64_t b) { a ^= b + 0x9e3779b97f4a7c15ull + (a << 6) + (a >> 2); a *= 0xff51afd7ed558ccdull; return a ^ a >> 33; }
static uint64_t mix_of(uint64_t a, void const *data, size_t size) { byte const *d = data; while (size--) a = mix(a, *d++); return a; }
static void matrix4x3_multiply(real_matrix4x3 const *a, real_matrix4x3 const *b, real_matrix4x3 *out) { out->n = mix(a->n, b->n); }
static void matrix4x3_from_point_and_quaternion(real_matrix4x3 *out, real_point3d const *p, real_quaternion const *q) { out->n = mix_of(mix_of(1, p, sizeof(*p)), q, sizeof(*q)); }
static short model_find_marker(long model_index, char const *name) { (void)model_index; return name[0] ? (short)(name[0] - 'a') : NONE; }
/* (three nodes: the hand, and the two that it hangs on) */
static void object_hand_to_grip(long index, struct object_marker const *hand, real_matrix4x3 const *grip, real_matrix4x3 *m)
{
	int node = hand->node_index;

	(void)index;
	for (int k = 0; k < 3; k++, node = model_nodes[node].parent_node_index)
		m[node].n = mix(mix(m[node].n, hand->node_matrix.n), grip->n + k);
}
static void object_compute_node_matrices(long object_index);
static real_matrix4x3 *object_get_node_matrix(long object_index, short node_index);
#define N64_POSE_ASKED(index, datum) if ((datum)->object.type == _object_type_biped) n64_rider_pose_asked((index), (struct object_datum *)(datum))
static void n64_rider_pose_asked(long object_index, struct object_datum *object);
static boolean n64_rider_hand_later(long hand_object_index, char *hand_marker_name, long grip_object_index, char *grip_marker_name);
static boolean object_get_marker_by_name(long index, char const *name, struct object_marker *out, int count)
{
	/* (an empty name: the root node) */
	struct model_marker_instance const *place = &places[name[0] ? name[0] - 'a' : 8];

	(void)count;
	N64_POSE_ASKED(index, object_get(index));
	out->node_index = place->node_index;
	matrix4x3_from_point_and_quaternion(&out->node_matrix, &place->translation, &place->rotation);
	matrix4x3_multiply(&nodes[slot(index)][place->node_index], &out->node_matrix, &out->matrix);
	return TRUE;
}
'''

CHECKS = r'''
static uint64_t seed = 88172645463325252ull;
static unsigned rnd(void) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return (unsigned)(seed >> 32); }

/* (objects.c's: a new pose drops the one that waits; it makes the first nodes, or those of the chain) */
static void object_compute_node_matrices(long object_index)
{
	struct unit_datum *unit = (struct unit_datum *)object_get(object_index);
	real_matrix4x3 *m = nodes[slot(object_index)];
	uint64_t all;

	if (unit->object.type == _object_type_biped && !n64_rider_pose_late)
		n64_rider_pose_drop(object_index);
	made++;
	made_whole += n64_pose_nodes >= NODES;
	all = mix_of(2, &unit->object.position, offsetof(struct object_fields, region_permutations) - offsetof(struct object_fields, position));
	all = mix_of(all, &unit->unit, sizeof(unit->unit));
	for (int n = 0; n < NODES && n < n64_pose_nodes; n++)
	{
		if (n && n64_pose_nodes < NODES && !(n64_pose_chain & FLAG(n)))
			continue;
		m[n].n = mix(n ? m[model_nodes[n].parent_node_index].n :
			unit->object.parent_object_index == NONE ? 7 : object_get_node_matrix(unit->object.parent_object_index, unit->object.parent_node_index)->n, all + n);
	}
	unit->object.bounding_sphere_radius = (real)(m[0].n & 0xffff);
}

static real_matrix4x3 *object_get_node_matrix(long object_index, short node_index)
{
	struct object_datum *object = object_get(object_index);

	if (node_index)
		N64_POSE_ASKED(object_index, object);
	return &nodes[slot(object_index)][node_index];
}

static real_matrix4x3 kept[OBJECTS][NODES];
static int waits(int i) { return n64_rider_pose_get(names[i]) != NULL; }

static void moved(struct unit_datum *unit)
{
	unsigned r = rnd();

	unit->object.position.x = (real)(r % 100);
	if (r & 256) unit->object.forward.i = unit->object.up.k = (real)(rnd() % 100);
	if (r & 512) unit->object.scale = (real)(rnd() % 3), unit->object.animation.frame++;
	if (r & 1024) unit->unit.aiming_vector.j = unit->unit.looking_vector.k = (real)(rnd() % 100);
	if (r & 2048) unit->object.bounding_sphere_radius += 1;
	unit->unit.seat_acceleration.i = (real)(rnd() % 100);
	unit->unit.mouth_aperture = (real)(rnd() % 5);
	unit->unit.animation.state[rnd() % 6]++;
	unit->unit.current_weapon_index = unit->unit.override_emotion_animation_index = (short)(rnd() % 4);
	unit->unit.player_index = rnd() % OBJECTS; /* (none of them plays at this console) */
}

/* a rider's tick: its pose now, or later; the hands; and in `kept` what its tick makes when nothing waits */
static int tick(int i, int hands, int ask_between, int round)
{
	static char *hand[] = {"a", "b", "c", "a"}, *grips[] = {"e", "f", "g", "h"}, *grip[4];
	struct unit_datum *unit = &units[i];
	long car = unit->object.parent_object_index;
	int later, nameless = 0;

	/* (now and then a grip without a name: the vehicle's root node) */
	for (int h = 0; h < 4; h++)
	{
		int const empty = rnd() % 16 == 0;

		grip[h] = empty ? "" : grips[h];
		nameless += empty && h < hands;
	}
	moved(unit);
	later = n64_rider_pose_later(names[i], (struct object_datum *)unit, &the_definition);
	if (!later)
		object_compute_node_matrices(names[i]);
	if (ask_between)
		n64_object_node_asked(names[i], (short)ask_between);
	for (int h = 0; h < hands; h++)
		object_inverse_kinematics(names[i], hand[h], car, grip[h], nodes[i]);
	check(!later || waits(i) == (hands <= NUMBER_OF_N64_RIDER_HANDS && !nameless), "hands that are not kept, and the pose waits all the same (or the reverse)", round);
	/* the same at once, on a copy */
	{
		struct unit_datum was = *unit;
		static struct n64_rider_pose poses[NUMBER_OF_N64_RIDER_POSES]; unsigned long wait = n64_rider_poses_wait;
		real_matrix4x3 mine[NODES];

		memcpy(poses, n64_rider_poses, sizeof(poses));
		memcpy(mine, nodes[i], sizeof(mine));
		object_compute_node_matrices(names[i]);
		check(nodes[i][0].n == mine[0].n, "the root is not the tick's", round);
		check(unit->object.bounding_sphere_radius == was.object.bounding_sphere_radius, "the sphere is not the tick's", round);
		n64_rider_poses_wait = 0;
		for (int h = 0; h < hands; h++)
			object_inverse_kinematics(names[i], hand[h], car, grip[h], nodes[i]);
		memcpy(kept[i], nodes[i], sizeof(kept[i]));
		memcpy(nodes[i], mine, sizeof(mine));
		*unit = was;
		memcpy(n64_rider_poses, poses, sizeof(poses));
		n64_rider_poses_wait = wait;
	}
	return later;
}

static void read_whole(int i, int round)
{
	struct unit_datum before = units[i];
	int waited = waits(i), count = made_whole;
	real_matrix4x3 car = nodes[slot(units[i].object.parent_object_index)][units[i].object.parent_node_index];

	N64_POSE_ASKED(names[i], object_get(names[i]));
	check(!memcmp(nodes[i], kept[i], sizeof(kept[i])), "a pose that was asked for is not the tick's", round);
	check(!memcmp(&before, &units[i], sizeof(before)), "the rider is not as it was before the question", round);
	check(car.n == nodes[slot(units[i].object.parent_object_index)][units[i].object.parent_node_index].n, "the vehicle's node is not as it was", round);
	check(made_whole - count == waited && !waits(i), "a pose made twice, or not once", round);
}

int main(void)
{
	int rounds = 60000, full = 0, laters = 0, refused = 0, single = 0, reused = 0, dropped = 0;

	for (int n = 0; n < NODES; n++)
		model_nodes[n].parent_node_index = (short)(n ? rnd() % n : NONE);
	/* (a hand on a node past the 32nd; one whose arm holds nodes of the first eight) */
	for (int n = 1; n < 7; n++)
		model_nodes[n].parent_node_index = (short)(n - 1);
	model_nodes[36].parent_node_index = 35; model_nodes[35].parent_node_index = 34;
	for (int k = 0; k < 8; k++)
	{
		places[k].node_index = (short)(k == 0 ? 6 : k == 1 ? 36 : k == 2 ? 6 : 1 + rnd() % (NODES - 1));
		places[k].translation.x = (real)k; places[k].rotation.w = 1;
		markers[k].instances.count = 1; markers[k].instances.address = &places[k];
	}
	for (int i = 0; i < OBJECTS; i++)
		names[i] = 0x10000 + i;
	for (int i = 0; i < OBJECTS; i++)
	{
		units[i].object.type = i < RIDERS ? _object_type_biped : _object_type_vehicle;
		units[i].object.first_child_object_index = NONE;
		units[i].object.parent_object_index = i < RIDERS ? names[RIDERS + i % CARS] : NONE;
		units[i].object.parent_node_index = (short)(i % 5);
		units[i].unit.player_index = i;
		players[i].local_player_index = NONE;
		for (int n = 0; n < NODES; n++)
			nodes[i][n].n = rnd();
	}
	for (int i = 0; i < RIDERS; i++)
		tick(i, 0, 0, NONE);
	for (int round = 0; round < rounds; round++)
	{
		int i = rnd() % RIDERS, what = rnd() % 16;

		if (names[i] == NONE)
		{
			names[i] = 0x10000 * (1 + rnd() % 1000) + i;
			tick(i, 0, 0, round);
			continue;
		}
		if (what < 7)
		{
			int waited = waits(i), used = 0, ask = rnd() % 3 ? 0 : 1 + rnd() % 7, hands = rnd() % 5 ? rnd() % 3 : 3 + rnd() % 2, later;

			for (int k = 0; k < NUMBER_OF_N64_RIDER_POSES; k++)
				used += (n64_rider_poses_wait & FLAG(k)) != 0 && object_try_and_get(n64_rider_poses[k].object_index) != NULL;
			later = tick(i, hands, ask, round);
			check(later == (waited || used < NUMBER_OF_N64_RIDER_POSES), "a place that is free is not taken, or one that is not", round);
			laters += later; refused += !later; full += used == NUMBER_OF_N64_RIDER_POSES; dropped += waited;
		}
		else if (what < 9)
			read_whole(i, round), read_whole(i, round);
		else if (what < 12)
		{
			int node = 1 + rnd() % 9, whole = made_whole;

			n64_object_node_asked(names[i], (short)node);
			check(nodes[i][node].n == kept[i][node].n, "a node that was asked for is not the tick's", round);
			single += whole == made_whole;
			whole = made;
			n64_object_node_asked(names[i], (short)node);
			check(made == whole, "a node made twice", round);
		}
		else if (what < 14)
		{
			/* the vehicle moves on, and the rider's own values change before anybody asks */
			moved(&units[RIDERS + rnd() % CARS]);
			object_compute_node_matrices(names[RIDERS + rnd() % CARS]);
			moved(&units[i]);
		}
		else if (what == 14 && rnd() % 4 == 0)
			reused += waits(i), names[i] = NONE;
		else if (rnd() % 8 == 0)
		{
			n64_rider_poses_make();
			for (int k = 0; k < RIDERS; k++)
				if (names[k] != NONE)
					check(!waits(k) && !memcmp(nodes[k], kept[k], sizeof(kept[k])), "a pose that a save finds not made", round);
		}
	}
	printf("%d later, %d at once (%d with all places taken), %d never asked for, %d single nodes, %d gone while they waited, %d checks failed\n",
		laters, refused, full, dropped, single, reused, bad);
	return bad || !laters || !refused || !full || !dropped || !single || !reused;
}
'''


def cut(text, start, end):
    at = text.index(start)
    return text[at:text.index(end, at)]


def code():
    text = SOURCE.read_text(encoding='latin-1').replace('\r\n', '\n')
    places = re.search(r'#else\n(#define N64_RIDER_POSES_WAIT .*?\n#define NUMBER_OF_N64_RIDER_POSES .*?\n)', text)
    parts = ['static unsigned long n64_rider_poses_wait, n64_pose_chain;\nstatic short n64_pose_nodes = MAXIMUM_NODES_PER_MODEL;\n', places.group(1),
             cut(text, 'void object_inverse_kinematics(', '\n}\n') + '\n}\n',
             cut(text, '#define NUMBER_OF_N64_RIDER_HANDS', 'static boolean n64_rider_pose_later('),
             cut(text, '#define N64_POSE_INPUT(noted, input)', '/* what the pose is made from: noted'),
             cut(text, "/* what a rider's pose is made from, its own", '/* whether a part of it moves with the time alone */')]
    return '#define HALO_N64\n' + '\n'.join(parts)


@unittest.skipIf(CC is None, 'no C compiler on this machine')
class RiderPoseTests(unittest.TestCase):
    def run_of(self, text):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'riders.c', Path(folder) / 'riders'
            source.write_text(PRELUDE + text + CHECKS)
            subprocess.run([CC, '-std=gnu11', '-O1', '-w', '-o', str(program), str(source)], check=True)
            return subprocess.run([str(program)], capture_output=True, text=True)

    def test_a_pose_that_waited_is_the_ticks(self):
        run = self.run_of(code())
        self.assertEqual(run.returncode, 0, run.stdout)

    def test_each_input_left_out_is_found(self):
        text = code()
        inputs = [line for line in text.splitlines(True) if line.startswith('\tN64_POSE_') and '(pose->' in line]
        self.assertEqual(len(inputs), 13)
        for line in inputs:
            with self.subTest(line.strip()):
                self.assertEqual(text.count(line), 1)
                self.assertEqual(self.run_of(text.replace(line, '')).returncode, 1)


if __name__ == '__main__':
    unittest.main()
