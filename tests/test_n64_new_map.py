"""A match starts the same whatever match was before it: which of the ticks before the first picture make a biped's pose
(source/objects/objects.c). The game's own functions, cut from their file, are compiled for this machine; no map is needed."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

OBJECTS = Path(__file__).resolve().parents[1] / 'source' / 'objects' / 'objects.c'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

STUBS = r'''
#include <stdio.h>
#include <string.h>
#define HALO_N64
#define N64_FAR_BIPED_DISTANCE 15.f
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(index) ((index) & 0xFFFF)
typedef float real;
typedef unsigned char boolean;
typedef struct { real x, y, z; } real_point3d;
enum { FALSE, TRUE, NONE = -1, MAXIMUM_LOCAL_PLAYERS = 4 };
struct object_datum { struct { long parent_object_index; real_point3d position; } object; };
struct unit_datum { struct { long parent_object_index; real_point3d position; } object; struct { long player_index; } unit; };
struct player_datum { short local_player_index; long unit_index; };
static struct unit_datum units[4];
static struct player_datum players[4];
static struct { struct { int unused; } last_active_cluster_bits[1], active_cluster_bits[1]; int pvs_activation_type, object_marker_initialized,
	first_garbage_object_index, active_garbage_object_count, last_garbage_warn_time; } globals, *object_globals = &globals;
static long global_object_marker, now;
static void *object_header_data; static int collideable_object_cluster_partition, noncollideable_object_cluster_partition;
int n64_view_total, n64_half_animation_rate;
static long game_time_get(void) { return now; }
static struct player_datum *player_get(long index) { return &players[index]; }
static long local_player_get_player_index(short index) { return index; }
static struct object_datum *object_get(long index) { return (struct object_datum *)&units[index]; }
static real distance_squared3d(real_point3d const *a, real_point3d const *b) { return (a->x - b->x) * (a->x - b->x); }
static boolean n64_object_recently_seen(long index) { return TRUE; }
int n64_bot_pose_interval(long index) { return 1; }
'''

MATCH = r'''
/* a match of so many views: for each tick, the bipeds whose pose is made; its first picture after a few ticks counts the views */
static void match(int views, char *made)
{
	int unit;
	objects_initialize_for_new_map();
	for (unit = 0; unit < 4; unit++)
	{
		units[unit].object.parent_object_index = NONE;
		units[unit].unit.player_index = unit;
		players[unit].local_player_index = unit;
		players[unit].unit_index = unit;
	}
	for (now = 0; now < 12; now++)
	{
		if (now == 4)
			n64_view_total = views;
		for (unit = 0; unit < views; unit++)
			*made++ = n64_far_ai_biped(unit, object_get(unit)) ? '-' : 'P';
		*made++ = ' ';
	}
	*made = 0;
}
int main(void)
{
	int views, before, wrong = 0;
	for (views = 1; views <= 4; views++)
	{
		char first[128], later[128], other[128];
		n64_view_total = 0;
		match(views, first);
		for (before = 1; before <= 4; before++)
		{
			match(before, other);
			match(views, later);
			if (strcmp(first, later))
			{
				printf("%d views, first match:       %s\n%d views, after %d views:      %s\n", views, first, views, before, later);
				wrong++;
			}
		}
	}
	return wrong != 0;
}
'''


def function(text, start):
    first = text.index(start)
    return text[first:text.index('\n}\n', first) + 3]


@unittest.skipUnless(CC, 'no C compiler on this machine')
class NewMapTests(unittest.TestCase):
    def test_the_poses_before_the_first_picture(self):
        """with one to four views, a match after one of one to four views makes its poses as a program's first match does"""
        text = OBJECTS.read_text(encoding='latin-1').replace('\r\n', '\n')
        code = [function(text, start) for start in
                ('static long n64_pose_clock(\n', 'static boolean n64_far_ai_biped(\n', 'void objects_initialize_for_new_map(\n')]
        # (what else a new map resets has no part in this)
        calls = sorted(set(re.findall(r'^\t(\w+)\(', code[-1], re.M)) - {'memset'})
        stubs = [f'#define {name}(...) ((void)0)' for name in calls]
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'new_map'
            made = subprocess.run([CC, '-std=gnu11', '-O1', '-w', '-x', 'c', '-', '-o', str(program)],
                                  input='\n'.join((STUBS, code[0], code[1], *stubs, code[2], MATCH)), text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:3000])
            ran = subprocess.run([str(program)], text=True, capture_output=True)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)


if __name__ == '__main__':
    unittest.main()
