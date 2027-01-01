"""King of the Hill: whom a bot fights (port/n64/game/n64_bots.c, bot_hill_target). In the hill first the enemies in it, then the others; outside
it, of the three nearest, the first in sight, whether he is in the hill or not: with a preference for the one in the hill most bots that saw an
open hill (Hang 'Em High) fired at the one in it. The game's own function, cut from its file, is compiled for this machine; the faults planted in it are found."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

BOTS = Path(__file__).resolve().parents[1] / 'port' / 'n64' / 'game' / 'n64_bots.c'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

STUBS = r'''
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
typedef float real;
typedef unsigned char boolean;
typedef struct { real x, y, z; } real_point3d;
enum { FALSE, TRUE, NONE = -1 };
struct object_datum { struct { real_point3d position, bounding_sphere_center; } object; };
struct player_datum { long unit_index; short team_index; };
struct data_iterator { long datum_index, next; };
struct bot { long unit_index, player_index, target_unit; boolean target_visible; };

/* player 0 with body 0 is the bot, the others its enemies; the hill: 2 units round 0; bodies at x = their place, one of them may be hidden */
static struct object_datum objects[8];
static struct player_datum players[8];
static int player_count = 1, hidden[8];
static void *player_data;
#define object_get(index) (&objects[index])
static boolean game_engine_has_teams(void) { return FALSE; }
static short bot_team(struct bot const *bot) { return 0; }
static boolean unit_alive(long unit_index) { return unit_index != NONE; }
static void data_iterator_new(struct data_iterator *iterator, void *data) { iterator->next = 0; }
static struct player_datum *data_iterator_next(struct data_iterator *iterator)
{
	if (iterator->next >= player_count)
		return NULL;
	iterator->datum_index = iterator->next++;
	return &players[iterator->datum_index];
}
static real_point3d const *object_get_origin(long index, real_point3d *at) { *at = objects[index].object.position; return at; }
static void unit_get_camera_position(long index, real_point3d *at) { *at = objects[index].object.position; at->z = (real)index; }
static real horizontal_distance(real_point3d const *a, real_point3d const *b) { return fabsf(a->x - b->x); }
static boolean bot_camouflaged(struct bot *bot, long unit_index, real d) { return FALSE; }
static boolean bot_in_hill(real_point3d const *point, real *edge) { *edge = 2.f - fabsf(point->x); return *edge > 0.f; }
static boolean n64_ai_clusters_may_see(long a, long b) { return TRUE; }
static boolean line_of_sight(real_point3d const *from, real_point3d const *to, long ignore) { return !hidden[(int)to->z]; }
'''

MAIN = r'''
/* <the bot's place> <the one it fights, 0 for none> then each enemy's place, with an h behind it if he is hidden: whom it fights */
int main(int count, char **arguments)
{
	struct bot bot = { 0, 0, atoi(arguments[2]) ? atoi(arguments[2]) : NONE, atoi(arguments[2]) != 0 };
	int i;

	objects[0].object.position.x = objects[0].object.bounding_sphere_center.x = (real)atof(arguments[1]);
	for (i = 3; i < count; i++, player_count++)
	{
		char *end;

		objects[player_count].object.position.x = objects[player_count].object.bounding_sphere_center.x = strtof(arguments[i], &end);
		hidden[player_count] = *end == 'h';
		players[player_count].unit_index = player_count;
	}
	printf("%ld\n", bot_hill_target(&bot, &objects[0].object.position));
	return 0;
}
'''

NONE = -1


def program(folder, name, change=None):
    text = BOTS.read_text(encoding='latin-1').replace('\r\n', '\n')
    first = text.index('static long bot_hill_target(\n')
    code = text[first:text.index('\n}\n', first) + 3]
    if change:
        assert code.count(change[0]) == 1, change[0]
        code = code.replace(*change)
    path = Path(folder) / name
    made = subprocess.run([CC, '-std=gnu11', '-O1', '-w', '-x', 'c', '-', '-o', str(path), '-lm'], input='\n'.join((STUBS, code, MAIN)), text=True,
                          capture_output=True)
    assert made.returncode == 0, made.stderr[:3000]
    return path


def fights(path, *arguments):
    return int(subprocess.run([str(path), *map(str, arguments)], text=True, capture_output=True, check=True).stdout)


@unittest.skipUnless(CC, 'no C compiler on this machine')
class BotsHillTargetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.path = program(cls.folder.name, 'program')

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_outside_the_nearest_in_sight(self):
        """one in the hill 12 units off, one outside 8 units off: the nearer; and the one in the hill when he is the nearer"""
        self.assertEqual(fights(self.path, 12, 0, 0, 20), 2)
        self.assertEqual(fights(self.path, 12, 0, 0, 26), 1)
        self.assertEqual(fights(self.path, 12, 0, 0, '20h'), 1)

    def test_in_the_hill_first_the_enemies_in_it(self):
        self.assertEqual(fights(self.path, -1, 0, 1.5, -3.2), 1)
        self.assertEqual(fights(self.path, -1, 0, '1.5h', -3.2), 2)
        self.assertEqual(fights(self.path, -1, 0, '1.5h'), 1)

    def test_it_stays_with_the_one_it_fights(self):
        """a unit nearer counts for no change, two do"""
        self.assertEqual(fights(self.path, 12, 1, 21, 3.5), 1)
        self.assertEqual(fights(self.path, 12, 1, 21, 5), 2)

    def test_nobody(self):
        self.assertEqual(fights(self.path, 12, 0), NONE)
        self.assertEqual(fights(self.path, 12, 0, 37.5), NONE)
        self.assertEqual(fights(self.path, 12, 0, '0h'), NONE)

    def test_planted_faults_are_found(self):
        rule = 'if (inside && bot_in_hill(&object_get(player->unit_index)->object.bounding_sphere_center, &edge))\n\t\t\td -= 100.f;'
        half = 'if (bot_in_hill(&object_get(player->unit_index)->object.bounding_sphere_center, &edge))\n\t\t\td = inside ? d - 100.f : 0.5f * d;'
        self.assertEqual(fights(program(self.folder.name, 'half', (rule, half)), 12, 0, 0, 20), 1)
        self.assertEqual(fights(program(self.folder.name, 'never', (rule, '')), -1, 0, 1.5, -3.2), 2)
        self.assertEqual(fights(program(self.folder.name, 'always', ('if (inside && ', 'if (')), 12, 0, 0, 20), 1)


if __name__ == '__main__':
    unittest.main()
