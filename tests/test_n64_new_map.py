"""A match starts the same whatever match was before it: which of the ticks before the first picture make a biped's pose
(source/objects/objects.c). The game's own functions, cut from their files, are compiled for this machine; no map is needed."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OBJECTS = ROOT / 'source' / 'objects' / 'objects.c'
RENDER = ROOT / 'port' / 'n64' / 'game' / 'n64_render_game.c'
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
static struct unit_datum units[12];
static struct player_datum players[12];
static struct { long frame_index; } render;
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
boolean n64_object_recently_seen(long index);
/* (n64_bots.c asks for the distance too: a bot that no view shows is posed less often) */
int n64_bot_pose_interval(long index) { return n64_object_recently_seen(index) ? 1 : 2; }
'''

MATCH = r'''
/* a match of so many views, with 8 bots after the players: for each tick, the bipeds whose pose is made. Its first picture comes after a few
ticks, counts the views and marks the bipeds that it shows (one bit each) */
static void match(int views, unsigned shown, char *made)
{
	int unit;
	objects_initialize_for_new_map();
	for (unit = 0; unit < 12; unit++)
	{
		units[unit].object.parent_object_index = NONE;
		units[unit].unit.player_index = unit;
		players[unit].local_player_index = unit < views ? unit : NONE;
		players[unit].unit_index = unit;
	}
	for (now = 0; now < 12; now++)
	{
		if (now >= 4)
		{
			n64_view_total = views;
			render.frame_index++;
			for (unit = 0; unit < 12; unit++)
				if (shown >> unit & 1)
					n64_object_seen[unit] = (unsigned short)render.frame_index;
		}
		for (unit = 0; unit < BIPEDS; unit++)
			*made++ = n64_far_ai_biped(unit, object_get(unit)) ? '-' : 'P';
		*made++ = ' ';
	}
	*made = 0;
}
int main(void)
{
	static unsigned const shown[] = {0, 0xFFF, 0x0F0, 0x5A5};
	int views, before, i, k, wrong = 0;
	for (views = 1; views <= 4; views++)
		for (i = 0; i < 4; i++)
		{
			char first[256], later[256], other[256];
			/* (as a program starts) */
			memset(n64_object_seen, 0, sizeof(n64_object_seen));
			render.frame_index = 0;
			n64_view_total = 0;
			match(views, shown[i], first);
			for (before = 1; before <= 4; before++)
				for (k = 0; k < 4; k++)
				{
					/* (the pictures' number goes past the marks' 16 bits, too) */
					if (k == 3)
						render.frame_index += 65530;
					match(before, shown[k], other);
					match(views, shown[i], later);
					if (strcmp(first, later) && wrong++ < 4)
						printf("%d views, first match:   %s\n%d views after %d (%03x): %s\n", views, first, views, before, shown[k], later);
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
    def compare(self, bipeds):
        text, marks = (path.read_text(encoding='latin-1').replace('\r\n', '\n') for path in (OBJECTS, RENDER))
        code = [function(text, start) for start in
                ('static long n64_pose_clock(\n', 'static boolean n64_far_ai_biped(\n', 'void objects_initialize_for_new_map(\n')]
        # (what else a new map resets has no part in this)
        calls = sorted(set(re.findall(r'^\t(\w+)\(', code[-1], re.M)) - {'memset'})
        stubs = [f'#define {name}(...) ((void)0)' for name in calls]
        first = marks.index('#define N64_SEEN_SLOTS ')
        seen = marks[first:marks.index('\n}\n', marks.index('void n64_objects_seen_reset(\n', first)) + 3]
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'new_map'
            made = subprocess.run([CC, '-std=gnu11', '-O1', '-w', f'-DBIPEDS={bipeds}', '-x', 'c', '-', '-o', str(program)],
                                  input='\n'.join((STUBS, seen, code[0], code[1], *stubs, code[2], MATCH)), text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:3000])
            ran = subprocess.run([str(program)], text=True, capture_output=True)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)

    def test_the_players_poses_before_the_first_picture(self):
        """with one to four views, a match after one of one to four views makes the players' poses as a program's first match does"""
        self.compare('views')

    def test_the_bots_poses_before_the_first_picture(self):
        """and the bots' poses too, whichever bipeds the last pictures of the match before it showed"""
        self.compare('12')


if __name__ == '__main__':
    unittest.main()
