"""Oddball: a bot that goes for the ball reaches it where the ground ends beside its way (port/n64/game/n64_bots.c). 1. It looks for no better
weapon near the ball (bot_weapon_range): it walks straight to a weapon it sees, off the walkway or the roof that the ball lies on (Prisoner,
Hang 'Em High). 2. It does not take itself for stopped where its way bends back (bot_stopped): the jump of a stopped bot led over the edge of
Prisoner's roof. The game's own lines, cut from their file, are compiled for this machine; the faults planted in them are found."""
import re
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
enum { TICKS_PER_SECOND = 30 };
#define MIN(a, b) ((a) < (b) ? (a) : (b))
struct object_datum { struct { real_point3d position, bounding_sphere_center; } object; };
struct bot
{
	short role, role_rank, role_pause, role_still, side_timer, side_turn, side_tries;
	long unit_index, goal_weapon, weapon_timer;
	boolean target_visible;
	real role_best;
	real_point3d role_from;
};
static struct { long flag[2]; } objectives;
static struct { real_point3d hill_center; } king_globals;

/* the bot (object 0) and the ball (object 1) */
static struct object_datum objects[2];
static boolean living = TRUE;
#define object_get(index) (&objects[index])
static boolean unit_alive(long unit_index) { return living; }
static boolean bot_in_hill(real_point3d const *point, real *edge) { return FALSE; }
static long unit_inventory_get_weapon(long unit_index, short i) { return i == 0 ? 10 : NONE; }
static boolean weapon_can_be_fired(long weapon) { return TRUE; }
static boolean bot_holds_objective(long weapon) { return FALSE; }
static void item_get_position_even_if_in_inventory(long item, real_point3d *point) { *point = objects[item].object.position; }
static real horizontal_distance(real_point3d const *a, real_point3d const *b)
{
	return sqrtf((a->x - b->x) * (a->x - b->x) + (a->y - b->y) * (a->y - b->y));
}
'''

MAIN = r'''
/* <role> <rank> <ball there: 1> <alive: 1> <the ball's distance across, its height> <its pause>: the range, and the weapon it walks to (5 before) after
its next thought */
int main(int count, char **arguments)
{
	struct bot values = { .role = (short)atoi(arguments[1]), .role_rank = (short)atoi(arguments[2]), .goal_weapon = 5, .weapon_timer = 30 },
		*bot = &values;
	long vehicle_index = NONE, current_weapon = 10, step = 1;
	real distance = 1e9f;

	bot->role_pause = (short)atoi(arguments[7]);
	objectives.flag[0] = atoi(arguments[3]) ? 1 : NONE;
	living = (boolean)atoi(arguments[4]);
	/* (the hill: far off) */
	king_globals.hill_center.x = 100.f;
	objects[1].object.position.x = (real)atof(arguments[5]) * 0.6f;
	objects[1].object.position.y = (real)atof(arguments[5]) * -0.8f;
	objects[1].object.position.z = (real)atof(arguments[6]);
	printf("%g ", bot_weapon_range(bot));
	THOUGHT
	printf("%ld\n", bot->goal_weapon);
	return 0;
}
'''

# a walk: <role> <units a tick> <1: on its path> <the goal> then the way's points: the tick in which it takes itself for stopped, -1 for never
WALK = r'''
int main(int count, char **arguments)
{
	struct bot values = { .role = (short)atoi(arguments[1]), .role_best = 1e9f }, *bot = &values;
	real pace = (real)atof(arguments[2]);
	boolean pathed = (boolean)atoi(arguments[3]);
	real_point3d goal = { (real)atof(arguments[4]), (real)atof(arguments[5]) }, at = { (real)atof(arguments[6]), (real)atof(arguments[7]) };
	real_point3d const *position = &at;
	int tick, next = 8;

	for (tick = 0; tick < 90; tick++)
	{
		real d = horizontal_distance(position, &goal);

		if (d < 0.35f)
			break;
		PROGRESS
		else
			bot->role_still++;
		if (bot_stopped(bot, position, pathed))
		{
			printf("%d\n", tick);
			return 0;
		}
		if (next + 1 < count)
		{
			real_point3d to = { (real)atof(arguments[next]), (real)atof(arguments[next + 1]) };
			real left = horizontal_distance(position, &to);

			if (left <= pace)
				at = to, next += 2;
			else
				at.x += (to.x - at.x) * pace / left, at.y += (to.y - at.y) * pace / left;
		}
	}
	printf("-1\n");
	return 0;
}
'''


def cut(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first) + len(end)]


def built(folder, name, code, change):
    if change:
        assert code.count(change[0]) == 1, change[0]
        code = code.replace(*change)
    path = Path(folder) / name
    made = subprocess.run([CC, '-std=gnu11', '-O1', '-w', '-x', 'c', '-', '-o', str(path), '-lm'], input=code, text=True, capture_output=True)
    assert made.returncode == 0, made.stderr[:3000]
    return path


def roles_of(text):
    return re.sub(r'/\*.*?\*/', '', cut(text, 'enum\n{\n\t_bot_role_none = 0,', '};\n'), flags=re.S)


def walk_program(folder, name, change=None):
    text = BOTS.read_text(encoding='latin-1').replace('\r\n', '\n')
    # (what counts as progress, as the walk to an objective has it)
    progress = cut(text, '\tif (d < bot->role_best - 1.f ||\n', '\n\t}\n')
    return built(folder, name, '\n'.join((STUBS, roles_of(text), cut(text, 'static boolean bot_stopped(\n', '\n}\n'),
                                          WALK.replace('\t\tPROGRESS\n', progress))), change)


def program(folder, name, change=None):
    text = BOTS.read_text(encoding='latin-1').replace('\r\n', '\n')
    defines = [line for line in text.splitlines() if line.startswith(('#define BALL_NEAR', '#define WEAPON_SEARCH_RANGE'))]
    code = '\n'.join((*defines, cut(text, 'static real bot_weapon_range(\n', '\n}\n')))
    # (the walk to a weapon chosen before: dropped where the range is none)
    thought = cut(text, '\tif ((bot->target_visible && distance < 12.f) || vehicle_index != NONE ||', 'bot->goal_weapon = NONE;\n')
    return built(folder, name, '\n'.join((STUBS, roles_of(text), code, MAIN.replace('\tTHOUGHT\n', thought))), change)


def asks(path, role, distance, height=0, rank=0, ball=1, alive=1, pause=0):
    """how far it looks, the weapon it walks to (5: the one chosen before)"""
    answer = subprocess.run([str(path), *map(str, (role, rank, ball, alive, distance, height, pause))], text=True, capture_output=True, check=True)
    far, weapon = answer.stdout.split()
    return float(far), int(weapon)


NONE, ATTACK, CARRY, RETURN, CHASE, ESCORT, DEFEND, HILL, BALL, HUNT, RACE = -1, *range(1, 11)


@unittest.skipUnless(CC, 'no C compiler on this machine')
class BotsBallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.path = program(cls.folder.name, 'program')
        cls.walk = walk_program(cls.folder.name, 'walk')

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_none_near_the_ball(self):
        """and the one it walks to is dropped; at the ladder's foot under the ball too"""
        for distance, height in (0, 0), (1.8, 0), (2.8, 2.5), (6.9, 1):
            with self.subTest(distance=distance, height=height):
                self.assertEqual(asks(self.path, BALL, distance, height), (0, NONE))

    def test_farther_off_as_before(self):
        for distance in 7.1, 30:
            self.assertEqual(asks(self.path, BALL, distance), (6, 5))

    def test_on_a_floor_far_below_or_with_its_way_given_up_as_before(self):
        self.assertEqual(asks(self.path, BALL, 3, 6), (6, 5))
        self.assertEqual(asks(self.path, BALL, 3, -3.1), (6, 5))
        self.assertEqual(asks(self.path, BALL, 3, pause=1), (6, 5))

    def test_teammates_that_wait_near_it_as_before(self):
        self.assertEqual(asks(self.path, BALL, 3, rank=1), (6, 5))

    def test_no_ball_or_a_dead_bot(self):
        self.assertEqual(asks(self.path, BALL, 3, ball=0), (6, 5))
        self.assertEqual(asks(self.path, BALL, 3, alive=0), (6, 5))

    def test_other_roles_as_before(self):
        for role in ATTACK, ESCORT, RACE, HILL:
            self.assertEqual(asks(self.path, role, 3), (6, 5))
        for role in 0, RETURN, CHASE, DEFEND, HUNT:
            self.assertEqual(asks(self.path, role, 3), (14, 5))
        self.assertEqual(asks(self.path, CARRY, 3), (0, NONE))

    # Prisoner's roof: from the ladder south, back north-west round a corner, south to the ball (seen in a match: after a second 0.92 units from
    # its start, at 7.68 5.59)
    ROOF = (0.043, 1, 7.05, 3.98, 8.59, 5.72, 8.3, 5.2, 7.5, 5.6, 7.05, 3.98)

    def walks(self, *arguments, change=None):
        """the tick in which a bot takes itself for stopped, -1 for never"""
        path = self.walk if change is None else walk_program(self.folder.name, 'walk-fault', change)
        return int(subprocess.run([str(path), *map(str, arguments)], text=True, capture_output=True, check=True).stdout)

    def test_not_stopped_on_a_way_that_bends_back(self):
        self.assertEqual(self.walks(BALL, *self.ROOF), -1)

    def test_one_that_moves_nowhere_is_stopped_after_a_second(self):
        """held where it stands, or let go 0.4 units on; without a path from up to 2 units on"""
        for role in BALL, HILL, ATTACK, CARRY:
            with self.subTest(role=role):
                self.assertEqual(self.walks(role, 0.05, 1, 20, 0, 0, 0), 30)
                self.assertEqual(self.walks(role, 0.05, 1, 20, 0, 0, 0, 0, 0.4), 30)
                self.assertEqual(self.walks(role, 0.05, 0, 20, 0, 0, 0, 0, 1.6), 30)

    def test_other_roles_stop_as_before(self):
        """less than a unit on, on their path"""
        for role in HILL, ATTACK, CARRY:
            self.assertEqual(self.walks(role, 0.05, 1, 20, 0, 0, 0, 0, 0.8), 30)
        self.assertEqual(self.walks(BALL, 0.05, 1, 20, 0, 0, 0, 0, 0.8), -1)

    def test_faults_planted_in_the_stop_are_found(self):
        rule = '(bot->role == _bot_role_ball ? 0.5f : 1.f)'
        self.assertGreaterEqual(self.walks(BALL, *self.ROOF, change=(rule, '1.f')), 30)
        self.assertEqual(self.walks(HILL, 0.05, 1, 20, 0, 0, 0, 0, 0.8, change=(rule, '0.5f')), -1)
        self.assertEqual(self.walks(BALL, 0.05, 1, 20, 0, 0, 0, change=('!pathed || horizontal', '!pathed && horizontal')), -1)

    def test_planted_faults_are_found(self):
        near = 'if (horizontal_distance(position, &ball) < BALL_NEAR && fabsf(ball.z - position->z) < BALL_NEAR_HEIGHT)'
        for name, change, case, right in (
                ('never', (near, 'if (0)'), (BALL, 3), (0, NONE)),
                ('always', (near, 'if (1)'), (BALL, 30), (6, 5)),
                ('floors far below too', (' && fabsf(ball.z - position->z) < BALL_NEAR_HEIGHT', ''), (BALL, 3, 6), (6, 5)),
                ('its waiting teammates too', ('bot->role_rank == 0 && ', ''), (BALL, 3, 0, 1), (6, 5)),
                ('the one chosen before kept', ('bot_weapon_range(bot) <= 0.f ||', ''), (BALL, 3), (0, NONE))):
            with self.subTest(name):
                self.assertNotEqual(asks(program(self.folder.name, 'fault', change), *case), right)


if __name__ == '__main__':
    unittest.main()
