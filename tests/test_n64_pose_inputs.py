"""What a vehicle's kept pose is made from (source/objects/objects.c, n64_vehicle_pose_inputs): every byte that is noted is the
vehicle's, every byte that is given back is the noted one, and nothing else is touched. The game's own function and the kept
pose are cut from objects.c and compiled for this machine; the vehicle is a stand-in with the same fields. Each thing left out on
purpose must be found. (The rider's part: test_n64_rider_poses.py.)"""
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
#include <stdio.h>
#include <string.h>
typedef unsigned char byte; typedef unsigned char boolean; typedef float real; typedef unsigned short word;
enum { FALSE, TRUE, NONE = -1 };
enum { NUMBER_OF_OUTGOING_OBJECT_FUNCTIONS = 4 };
#define csmemcpy memcpy
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
typedef struct { real i, j, k, w; } real_quaternion;
typedef struct { real_quaternion rotation; real_point3d translation; real scale; } real_orientation;
struct animation_state { short index, frame_index; };
struct object_animation_state { long animation_graph_index; struct animation_state state; short interpolation_frame_index, interpolation_frame_count; };
/* (a gap after its ninth letter, as the game's) */
struct unit_animation { word flags; short screens[3]; char letters[9]; struct animation_state states[3]; boolean euler[2]; real bounds[8]; };
struct vehicle_datum
{
	struct { long a; real_point3d position; long b; real_vector3d forward, up; long c; real_vector3d translational_velocity; real scale;
		struct object_animation_state animation; long d; real outgoing_function_values[NUMBER_OF_OUTGOING_OBJECT_FUNCTIONS]; long e; } object;
	struct { real_vector3d aiming_vector, other, looking_vector, seat_acceleration; long a; real mouth_aperture; struct unit_animation animation;
		short b, override_emotion_animation_index; } unit;
	struct { real speed, slide, turn, wheel, tread; byte before[4], suspension[8], after[4]; } vehicle;
};
'''

CHECKS = r'''
static unsigned long long seed = 88172645463325252ull;
static byte rnd(void) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return (byte)(seed >> 40); }
static void fill(void *at, size_t size) { byte *to = at; while (size--) *to++ = rnd(); }
#define BOTH(what, noted, input) {offsetof(struct n64_vehicle_pose, noted), offsetof(struct vehicle_datum, input), sizeof(((struct vehicle_datum *)0)->input)},
static struct { size_t noted, input, size; } const all[] = {
	BOTH(1, position, object.position) BOTH(1, forward, object.forward) BOTH(1, up, object.up) BOTH(1, translational_velocity, object.translational_velocity)
	BOTH(1, scale, object.scale) BOTH(1, animation_graph_index, object.animation.animation_graph_index) BOTH(1, animation, object.animation.state)
	BOTH(1, functions, object.outgoing_function_values) BOTH(1, aiming, unit.aiming_vector) BOTH(1, looking, unit.looking_vector)
	BOTH(1, seat_acceleration, unit.seat_acceleration) BOTH(1, mouth_aperture, unit.mouth_aperture) BOTH(1, unit_animation, unit.animation)
	BOTH(1, emotion, unit.override_emotion_animation_index) BOTH(1, turn, vehicle.turn) BOTH(1, speed, vehicle.speed) BOTH(1, wheel, vehicle.wheel)
	BOTH(1, suspension, vehicle.suspension) };
int main(void)
{
	static struct n64_vehicle_pose pose, pose_right; static struct vehicle_datum vehicle, vehicle_right; int noted = 0, given = 0;

	for (int round = 0; round < 2000; round++)
	{
		fill(&vehicle, sizeof(vehicle)); fill(&pose, sizeof(pose));
		pose_right = pose; vehicle_right = vehicle;
		memcpy(&pose_right, &pose, sizeof(pose)); memcpy(&vehicle_right, &vehicle, sizeof(vehicle));
		for (size_t k = 0; k < sizeof(all) / sizeof(all[0]); k++)
		{
			if (round & 1)
				memcpy((byte *)&vehicle_right + all[k].input, (byte *)&pose + all[k].noted, all[k].size);
			else
				memcpy((byte *)&pose_right + all[k].noted, (byte *)&vehicle + all[k].input, all[k].size);
		}
		n64_vehicle_pose_inputs(&pose, &vehicle, round & 1);
		noted += memcmp(&pose, &pose_right, sizeof(pose)) != 0;
		given += memcmp(&vehicle, &vehicle_right, sizeof(vehicle)) != 0;
	}
	printf("%d poses, %d vehicles are not as they should be\n", noted, given);
	return noted || given;
}
'''


def cut(text, start, end):
    at = text.index(start)
    return text[at:text.index(end, at)] + end


def code():
    text = SOURCE.read_text(encoding='latin-1').replace('\r\n', '\n')
    return (cut(text, 'static struct n64_vehicle_pose\n', '} n64_vehicle_poses[12];\n') + cut(text, '#define N64_POSE_INPUT(noted, input)', 'sizeof(noted));\n\n')
            + cut(text, 'static __attribute__((noinline)) void n64_vehicle_pose_inputs(', '\n}\n'))


@unittest.skipIf(CC is None, 'no C compiler on this machine')
class PoseInputTests(unittest.TestCase):
    def run_of(self, text):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'inputs.c', Path(folder) / 'inputs'
            source.write_text(PRELUDE + text + CHECKS)
            subprocess.run([CC, '-std=gnu11', '-O1', '-fno-strict-aliasing', '-w', '-o', str(program), str(source)], check=True)
            return subprocess.run([str(program)], capture_output=True, text=True)

    def test_a_pose_is_noted_and_given_back_whole(self):
        run = self.run_of(code())
        self.assertEqual(run.returncode, 0, run.stdout)

    def test_each_thing_left_out_is_found(self):
        text = code()
        lines = re.findall(r'\tN64_POSE_(?:INPUT|BYTES)\(pose->.*\n', text)
        self.assertEqual(len(lines), 18)
        for line in lines:
            with self.subTest(line.strip()):
                self.assertEqual(self.run_of(text.replace(line, '')).returncode, 1)


if __name__ == '__main__':
    unittest.main()
