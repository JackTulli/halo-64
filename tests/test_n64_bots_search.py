"""Bots share one path search at a time (port/n64/game/n64_bots.c): a driver and a walker that both ask take turns, and a driver with no
ground under its way asks once and leaves the search to the others. And a driver: no evasion over an edge, a door is low, round boulders
and between them, slower before a crest, back from a wall a few times and then out, and what its road keeps of a search. The game's own
functions, cut from their file, are compiled for this machine, in a small world of slopes, edges, walls and roofs; no map is needed."""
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
#include <string.h>
#define BOT_OBJECTIVES 1
#define TICKS_PER_SECOND 30
#define TICKS_BETWEEN_PATHS 3
#define DIRECT_TESTS_PER_TICK 2
#define DIRECT_PATH_RETRY_TICKS 30
#define SEARCH_TICKS 4
typedef float real;
typedef unsigned char boolean, byte;
typedef struct { real x, y, z; } real_point3d;
enum { FALSE, TRUE, NONE = -1, BOTS = 4 };
enum { _bot_link_none, _bot_link_line_up };
struct path_input { real_point3d start; boolean attractor_nearest, whole_search; };
struct path_state { byte *closed_surfaces; void *entry_cost; };
struct path_result { short step_count, step_index; };
struct bot
{
	long unit_index;
	short drive_way, drive_way_wait, link, link_chosen, link_phase, link_tries, link_avoid, path_floor, approach_state, direct_wait, avoid_ticks;
	long link_start, link_last, link_avoid_until, path_age;
	boolean path_valid;
	real_point3d drive_end, path_goal, avoid;
	struct path_result path;
	/* (the test's: no ground under it, the searches it got) */
	boolean no_ground;
	int searches;
};
static struct
{
	struct bot bots[BOTS];
	short paths_this_tick, path_cooldown, search_owner, search_link, direct_tests_this_tick;
	long search_unit;
	real_point3d search_start, search_goal, search_final;
	boolean search_point, search_backward, search_driver;
	long search_wanted[2];
	real drive_room;
} bots;
static struct { struct { long parent_object_index; } object; } unit;
#define object_get(index) (&unit)
static real bot_drive_room(long vehicle) { return 1.f; }
static real bot_drive_cost(long surface, real_point3d const *entry, real distance) { return 0.f; }
static struct { boolean floors; struct { short from_floor; long surface; } links[1]; } bot_links;
static struct { short count; } bot_gates;
static struct { struct path_state state; byte closed[8]; } memory;
static struct path_state *bots_path_state = &memory.state;
static long now, bot_direct_limit;
static long game_time_get(void) { return now; }
static long ground(struct bot const *bot) { return bot->no_ground ? NONE : 1; }
static long bot_ground(real_point3d const *point, real_point3d *on) { *on = *point; return ground(&bots.bots[(int)point->x]); }
static long biped_find_pathfinding_surface_index(long unit, real_point3d *on) { *on = bots.bots[unit].drive_end; return ground(&bots.bots[unit]); }
static short bot_choose_link(struct bot *bot, real_point3d const *a, long sa, real_point3d const *b, long sb) { return 0; }
static real distance3d(real_point3d const *a, real_point3d const *b) { return 50.f; }
static short bot_crouch_out(struct bot *bot) { return 0; }
/* (a search takes a few ticks, one part a tick) */
static int parts;
static void bots_search_step(void) { if (bots.search_owner && ++parts >= SEARCH_TICKS) { parts = 0; bots.search_owner = 0; bots.path_cooldown = TICKS_BETWEEN_PATHS; } }
static char order[400];
static boolean path_state_find_begin(struct path_state *state) { return TRUE; }
#define bot_link_place(...) ((void)0)
#define bot_profile_start() 0
#define bot_behind_gate(...) FALSE
#define bot_passes_avoided(...) FALSE
#define bot_direct_path(...) clear
#define bot_road_wide(...) wide
#define bot_drive_room(...) 1.f
/* (a straight way there, and as wide as a vehicle) */
static boolean clear, wide;
#define surface_floor(...) 0
#define path_input_new(...) ((void)0)
#define path_input_set_start(...) ((void)0)
#define path_input_set_search_bounds(...) ((void)0)
#define path_input_set_attractor(...) ((void)0)
#define path_state_new(...) ((void)0)
#define path_state_destination(...) ((void)0)
'''

GAME = r'''
/* six seconds of bots that ask at every tick, in their order: D a driver, w a walker, v a walker that thinks at every eighth tick only (the
longest between two thoughts), N a driver with no ground under it, d and s a driver and a walker that ask for the first second only, - none.
Prints the searches of each, and who got them (D or w). Or "claims": whether a claim ends with its search, and with a driver's that finds no
ground. Or "straight" <a driver> <there is a straight way> <a wide one>: whether it takes that */
int main(int count, char **arguments)
{
	char const *who = arguments[1];
	real_point3d goal = {0.f, 0.f, 0.f};
	int i;

	if (!strcmp(who, "straight"))
	{
		struct bot *bot = &bots.bots[0];

		bot->drive_way = atoi(arguments[2]) ? _bot_drive_way_search : _bot_drive_way_over;
		clear = atoi(arguments[3]);
		wide = atoi(arguments[4]);
		plan_path(bot, NONE, &goal, 1);
		printf("%d\n", bot->path_valid);
		return 0;
	}
	if (!strcmp(who, "claims"))
	{
		struct bot *driver = &bots.bots[0], *walker = &bots.bots[1];

		driver->drive_way = _bot_drive_way_search;
		walker->drive_way = _bot_drive_way_over;
		now = 10;
		bot_search_turn(driver, FALSE);
		bot_search_taken(driver);
		bots.search_driver = FALSE;
		printf("%d ", bot_search_turn(walker, TRUE));
		bot_search_turn(driver, FALSE);
		driver->no_ground = TRUE;
		driver->drive_way_wait = 90;
		plan_path(driver, NONE, &goal, 1);
		bots.search_driver = FALSE;
		printf("%d %d\n", bot_search_turn(walker, TRUE), driver->drive_way_wait);
		return 0;
	}
	for (i = 0; i < BOTS; i++)
	{
		bots.bots[i].unit_index = i;
		bots.bots[i].drive_end.x = i;
		bots.bots[i].no_ground = who[i] == 'N';
		bots.bots[i].drive_way = who[i] == 'w' || who[i] == 'v' || who[i] == 's' ? _bot_drive_way_over : _bot_drive_way_search;
		bots.bots[i].drive_way_wait = 90;
	}
	for (now = 1; now <= 6 * TICKS_PER_SECOND; now++)
	{
		/* (as at the start of each of the game's ticks) */
		bots.paths_this_tick = bots.direct_tests_this_tick = 0;
		if (bots.path_cooldown > 0)
			bots.path_cooldown--;
		bots_search_step();
		for (i = 0; i < BOTS; i++)
		{
			short owner = bots.search_owner;

			if (who[i] == '-' || (who[i] == 'v' && now % 8) || ((who[i] == 'd' || who[i] == 's') && now > TICKS_PER_SECOND) || bots.bots[i].drive_way_wait <= 0)
				continue;
			plan_path(&bots.bots[i], NONE, &goal, 1);
			if (bots.search_owner != owner)
			{
				bots.bots[i].searches++;
				strcat(order, who[i] == 'D' || who[i] == 'd' || who[i] == 'N' ? "D" : "w");
			}
		}
	}
	for (i = 0; i < BOTS; i++)
		printf("%d ", bots.bots[i].searches);
	printf("%s\n", order);
	return 0;
}
'''


WORLD = r'''
#include <limits.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define BOT_OBJECTIVES 1
#define TICKS_PER_SECOND 30
#define TICKS_BETWEEN_PATHS 3
#define OBJECTIVE_PROGRESS_TICKS 90
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define PIN(n, a, b) ((n) < (a) ? (a) : MIN(n, b))
#define FLAG(bit) (1UL << (bit))
#define square_root sqrtf
typedef float real;
typedef unsigned char boolean, byte;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
enum { FALSE, TRUE, NONE = -1 };
enum { _bot_vehicle_jeep, _bot_vehicle_tank };
enum { _collision_test_front_facing_surfaces_bit, _collision_test_structure_bit, _collision_test_objects_bit, _collision_test_objects_scenery_bit,
	_collision_test_objects_machines_bit, _collision_test_objects_vehicles_bit };
enum { _collision_result_structure };
struct collision_result { short type; struct { real_vector3d n; } plane; };
struct path_result { short step_count, step_index; };
struct bot
{
	long unit_index;
	short role_still, drive_way, drive_way_wait, reverse_timer, detour_timer, side_timer, side_turn, drive_tries, detour_way, round_side, round_ticks,
		drive_stuck, avoid_ticks, link, link_phase;
	boolean path_valid, drive_point;
	real role_best;
	real_point3d role_point, tries_from, avoid;
	struct path_result path;
};
struct bot_road { short look_ticks, pace_ticks; real pace; long surface; real_point3d ground; };
static long bot_road_ground(struct bot_road *road, real_point3d const *position) { return 0; }
struct bot_rock { short x, y, z; byte radius; };
static struct { struct bot bots[1]; short path_cooldown, search_owner, rock_count, parked_count; struct bot_rock rocks[9], parked[1]; long parked_vehicles[1]; real rock_widest; } bots;
static void *bots_path_state = &bots;
static struct { struct { long parent_object_index; real_vector3d forward; } object; } unit = { { 0, { 1.f, 0.f, 0.f } } };
#define object_get(index) (&unit)
#define bot_vehicle_kind(index) _bot_vehicle_jeep
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(index) (index)
#define NUMBEROF(array) (sizeof(array) / sizeof(array[0]))
#define _pi 3.14159265f
#define bots_find_parked() ((void)0)
static boolean person;
#define bot_vehicle_person_aboard(index) person

/* ground that rises along x, and ends at an x or a y; a wall across x; a roof over the ground from an x to another; ground that ends to the
other side, a wall there */
static struct { real slope, edge_x, edge_y, wall_x, roof_from, roof_to, roof, low_y, wall_y; } world = { 0.f, 1e9f, 1e9f, 1e9f, 0.f, 0.f, 0.f, -1e9f, -1e9f };
static real ground(real x) { return world.slope * x; }
static boolean collision_test_vector(unsigned long flags, real_point3d const *from, real_vector3d const *ray, long but, struct collision_result *hit)
{
	real_point3d a = *from, b;
	int k;

	for (k = 1; k <= 2000; k++, a = b)
	{
		real t = k / 2000.f;

		b.x = from->x + t * ray->i;
		b.y = from->y + t * ray->j;
		b.z = from->z + t * ray->k;
		hit->type = _collision_result_structure;
		if ((a.x < world.wall_x) != (b.x < world.wall_x) || (a.y < world.wall_y) != (b.y < world.wall_y))
			return hit->plane.n.k = 0.f, TRUE;
		if (b.x < world.edge_x && b.y < world.edge_y && b.y > world.low_y && a.z >= ground(a.x) && b.z < ground(b.x))
			return hit->plane.n.k = 1.f / sqrtf(1.f + world.slope * world.slope), TRUE;
		if (b.x > world.roof_from && b.x < world.roof_to && a.z <= ground(a.x) + world.roof && b.z > ground(b.x) + world.roof)
			return hit->plane.n.k = -1.f, TRUE;
	}
	return FALSE;
}
/* the level's data for bot_drive_pace: strips of ground 3 wide along x, a height at each strip's middle's plane and a fall to one side */
struct tag_block { void *address; };
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)(block)->address + (index))
typedef struct { real x, y; } real_point2d;
typedef struct { real_vector3d n; real d; } real_plane3d;
struct collision_surface { long plane_designator; };
struct collision_bsp { struct { struct tag_block planes; } bsp3d; struct tag_block surfaces; };
struct structure_bsp { struct tag_block collision_bsp; };
static real_plane3d planes[3];
static struct collision_surface surfaces[3] = { { 0 }, { 1 }, { 2 } };
static struct collision_bsp bsp = { { { planes } }, { surfaces } };
static struct structure_bsp level = { { &bsp } };
#define global_structure_bsp_get() (&level)
static long bot_ground(real_point3d const *point, real_point3d *on) { *on = *point; on->z = planes[0].d; return 0; }
static long structure_surface_index_from_point(struct structure_bsp const *structure, boolean broken, real_point2d const *from, long surface, real_point2d *to)
{
	/* (Halo's: moved back to where the ground ends) */
	to->x = MIN(to->x, world.edge_x);
	return surface + 1;
}
'''

DRIVE = r'''
int main(int count, char **arguments)
{
	char const *what = arguments[1];
	real a = count > 2 ? atof(arguments[2]) : 0.f, b = count > 3 ? atof(arguments[3]) : 0.f;
	struct bot *bot = bots.bots;
	real_point3d at = {0.f, 0.f, 0.3f}, goal = {60.f, 0.f, 0.f};

	/* evade <the ground's end to one side>: the side taken before a wall (1 toward the end), and that of an evasion begun toward it */
	if (!strcmp(what, "evade"))
	{
		int k;

		world.edge_y = a;
		world.wall_x = 5.f;
		for (k = 0; k < 2; k++)
		{
			at.x = at.y = 0.f;
			goal.x = 60.f;
			goal.y = 1.f;
			bot->role_best = 1e9f;
			bot->role_still = 0;
			bot->side_turn = k ? 3 : 0;
			bot->side_timer = k ? 30 : 0;
			bot_drive_waypoint(bot, 1, &at, &goal, 1);
			printf("%d ", bot->side_timer > 0 && bot_ways[bot->side_turn - 1][1] > 0.1f);
		}
		printf("\n");
	}
	/* door <height of a roof> */
	else if (!strcmp(what, "door"))
	{
		world.roof_from = -1.f;
		world.roof_to = 1.f;
		world.roof = a;
		at.z = 0.f;
		printf("%d\n", bot_drive_door(&at));
	}
	/* rocks <the ground's end to one side> <the way's offset> <known: 0, 1> <x y radius of a rock> ...: a vehicle that turns 0.1 a unit is
	steered to a point 40 units off: how near its middle comes to a rock's side, and whether it gets there */
	else if (!strcmp(what, "rocks"))
	{
		real angle = 0.f, nearest = 99.f, way;
		int k, known = atoi(arguments[4]), rocks = (count - 5) / 3;

		world.edge_y = a;
		at.y = b;
		goal.x = 40.f;
		bot->role_best = 1e9f;
		bot->drive_way = _bot_drive_way_on;
		for (k = 0; k < rocks; k++)
		{
			bots.rocks[k].x = atof(arguments[5 + 3 * k]) * ROCK_UNIT;
			bots.rocks[k].y = atof(arguments[6 + 3 * k]) * ROCK_UNIT;
			bots.rocks[k].radius = atof(arguments[7 + 3 * k]) * ROCK_RADIUS_UNIT;
		}
		bots.rock_count = known ? rocks : 0;
		for (way = 0.f; way < 80.f && hypotf(goal.x - at.x, goal.y - at.y) > 1.5f; way += 0.25f)
		{
			real_point3d to = goal;
			real turn;

			bot_drive_waypoint(bot, 1, &at, &to, 1);
			turn = remainderf(atan2f(to.y - at.y, to.x - at.x) - angle, 2.f * _pi);
			angle += PIN(turn, -0.1f, 0.1f);
			at.x += 0.25f * cosf(angle);
			at.y += 0.25f * sinf(angle);
			for (k = 0; k < rocks; k++)
				nearest = MIN(nearest, hypotf(at.x - bots.rocks[k].x / ROCK_UNIT, at.y - bots.rocks[k].y / ROCK_UNIT) - bots.rocks[k].radius / ROCK_RADIUS_UNIT);
			if (at.y > a)
				nearest = -9.f;
		}
		printf("%.2f %d\n", nearest, way < 80.f);
	}
	/* sides <the ground's end to one side> <to the other> <a wall there> <y of a rock of 1.5 at 9, 0>: the side that it is steered to */
	else if (!strcmp(what, "sides"))
	{
		world.edge_y = a;
		world.low_y = b;
		world.wall_y = atof(arguments[4]);
		bots.rock_count = 1;
		bots.rocks[0].x = 9 * ROCK_UNIT;
		bots.rocks[0].y = atof(arguments[5]) * ROCK_UNIT;
		bots.rocks[0].radius = 1.5f * ROCK_RADIUS_UNIT;
		bots.rock_widest = 1.5f;
		bot_drive_round(bot, 1, &at, &goal, 1);
		printf("%d\n", goal.y > 0.01f ? 1 : goal.y < -0.01f ? -1 : 0);
	}
	/* parked <x> <its number> <the vehicle's own>: whether a driver at an x goes round a parked vehicle 8 units ahead (there in 16 bits) */
	else if (!strcmp(what, "parked"))
	{
		at.x = a;
		goal.x = a + 60.f;
		bots.parked_count = 1;
		bots.parked[0].x = (short)(long)((a + 8.f) * ROCK_UNIT);
		bots.parked[0].radius = 1.5f * ROCK_RADIUS_UNIT;
		bots.parked_vehicles[0] = (long)b;
		bot_drive_round(bot, atoi(arguments[4]), &at, &goal, 1);
		printf("%d\n", fabsf(goal.y) > 0.01f);
	}
	/* line <x of its start> <x of its end> <y>: whether a rock of 2 at 20, 0 lies in a vehicle's room of a straight line */
	else if (!strcmp(what, "line"))
	{
		real_point3d from = {a, atof(arguments[4]), 0.f}, to = {b, atof(arguments[4]), 0.f};

		bots.rock_count = 1;
		bots.rocks[0].x = 20 * ROCK_UNIT;
		bots.rocks[0].radius = 2 * ROCK_RADIUS_UNIT;
		bots.rock_widest = 2.f;
		printf("%d\n", bot_rock_between(&from, &to, 1.f));
	}
	/* slide <x> <y> <velocity x> <y>: whether it slides at a rock of 2 at 20, 0 */
	else if (!strcmp(what, "slide"))
	{
		real_point3d from = {a, b, 0.f};
		real_vector3d velocity = {atof(arguments[4]), atof(arguments[5]), 0.f};

		bots.rock_count = 1;
		bots.rocks[0].x = 20 * ROCK_UNIT;
		bots.rocks[0].radius = 2 * ROCK_RADIUS_UNIT;
		bots.rock_widest = 2.f;
		printf("%d\n", bot_drive_slides(0, &from, &velocity));
	}
	/* pace <fall ahead at 3 units> <at 6> <fall to its side> <the ground's end>: of its full speed */
	else if (!strcmp(what, "pace"))
	{
		real_vector3d velocity = {0.25f, 0.f, 0.f};
		real aside = atof(arguments[4]);
		int k;

		world.edge_x = atof(arguments[5]);
		for (k = 0; k < 3; k++)
		{
			planes[k].n.j = aside;
			planes[k].n.k = sqrtf(1.f - aside * aside);
			planes[k].d = (k == 1 ? -a : k == 2 ? -b : 0.f) * planes[k].n.k;
		}
		printf("%.2f\n", bot_drive_pace(NULL, &at, &velocity, 1));
	}
	/* again <a person aboard> <how far its goal is>: how often it tries, the ways it takes, whether it backs up */
	else if (!strcmp(what, "again"))
	{
		int ways = 0, fault = 0;

		person = a != 0.f;
		world.wall_x = 1.f;
		bot->drive_point = TRUE;
		bot->role_point.x = b;
		while (bot->drive_tries < 20 && (bot->drive_way = _bot_drive_way_on, bot_drive_again(bot, 1, &at, &goal)))
		{
			ways = 10 * ways + bot->detour_way;
			if (bot->reverse_timer <= 0 || bot->drive_way != _bot_drive_way_new)
				fault = 1;
		}
		printf("%d %d %d\n", bot->drive_tries, ways, fault);
	}
	/* target <vehicle>: a way after a new target */
	else if (!strcmp(what, "target"))
	{
		bot->path_valid = TRUE;
		bot_drop_way(bot, (long)a);
		printf("%d\n", bot->path_valid);
	}
	return 0;
}
'''


def cut(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first) + len(end)]


class Program(unittest.TestCase):
    """the game's functions, cut from their file, between the stubs that they need and a main"""
    stubs = main = ''
    structure = False
    functions = ()

    @classmethod
    def setUpClass(cls):
        text = BOTS.read_text(encoding='latin-1').replace('\r\n', '\n')
        code = [line for line in text.splitlines() if line.startswith(('#define DRIVE_', '#define ROCK_', '#define BOT_ROCK_'))]
        code += [cut(text, '/* a driver\'s road (bot_drive_road) */\nenum\n', '\n};\n')]
        if cls.structure:
            code += [cut(text, 'struct bot_road\n{\n', '\n};\n') + '\nstatic struct bot_road bot_roads[MAXIMUM_BOT_ROADS];']
        code += [cut(text, f'static {start}', ' };\n' if start.endswith('= ') else '\n}\n') for start in cls.functions]
        cls.folder = tempfile.TemporaryDirectory()
        cls.program = Path(cls.folder.name) / 'program'
        made = subprocess.run([CC, '-std=gnu11', '-O1', '-w', '-x', 'c', '-', '-o', str(cls.program), '-lm'],
                              input='\n'.join((cls.stubs, *code, cls.main)), text=True, capture_output=True)
        assert made.returncode == 0, made.stderr[:3000]

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def run_it(self, *arguments):
        ran = subprocess.run([str(self.program), *map(str, arguments)], text=True, capture_output=True)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        return ran.stdout.split()


@unittest.skipUnless(CC, 'no C compiler on this machine')
class BotsSearchTests(Program):
    stubs, main = STUBS, GAME
    functions = ('boolean bot_drive_way_asks(\n', 'boolean bot_search_turn(\n', 'void bot_search_taken(\n', 'void plan_path(\n')

    def searches(self, who):
        *counts, order = self.run_it(who)
        return [int(count) for count in counts], order

    def test_a_driver_with_no_ground_keeps_no_search_from_a_walker(self):
        """the walker gets as many searches beside such a driver as alone, whoever asks first, and the driver none"""
        alone = self.searches('w---')[0][0]
        self.assertGreater(alone, 20)
        self.assertEqual(self.searches('Nw--')[0], [0, alone, 0, 0])
        self.assertEqual(self.searches('wN--')[0], [alone, 0, 0, 0])

    def test_drivers_and_walkers_take_turns(self):
        """two of a kind never search one after the other while the other kind asks too, whoever asks first"""
        for who in ('Dw--', 'wD--', 'DDw-', 'wDD-', 'DwDw', 'wwD-'):
            order = self.searches(who)[1]
            self.assertGreater(len(order), 20, who)
            self.assertNotIn('DD', order[1:], who)
            self.assertNotIn('ww', order[1:], who)

    def test_one_kind_alone_waits_for_nobody(self):
        """without the other kind, drivers and walkers search as often as a walker alone"""
        alone = self.searches('w---')[0][0]
        self.assertEqual(self.searches('D---')[0][0], alone)
        self.assertEqual(sum(self.searches('DD--')[0]), alone)

    def test_one_that_stops_asking_holds_nobody_up(self):
        """once the other kind asks no more, a bot searches as often as alone but for the first second"""
        alone = self.searches('w---')[0][0]
        self.assertGreater(self.searches('Ds--')[0][0], alone * 4 // 5)
        self.assertGreater(self.searches('dw--')[0][1], alone * 4 // 5)

    def test_a_walker_that_thinks_seldom_gets_its_turn(self):
        """one that asks at every eighth tick only searches after each of a driver's, whoever asks first"""
        for who in ('Dv--', 'vD--'):
            order = self.searches(who)[1]
            self.assertGreater(order.count('w'), 8, who)
            self.assertNotIn('DD', order[1:], who)

    def test_a_claim_ends_with_its_search(self):
        """a driver that had its search, or found no ground, holds no walker up"""
        self.assertEqual(self.run_it('claims'), ['1', '1', '0'])

    def test_a_drivers_straight_way_is_wide(self):
        """a gap that a body walks through is no straight way for a vehicle"""
        self.assertEqual(self.run_it('straight', 0, 1, 0), ['1'])
        self.assertEqual(self.run_it('straight', 1, 1, 0), ['0'])
        self.assertEqual(self.run_it('straight', 1, 1, 1), ['1'])
        self.assertEqual(self.run_it('straight', 1, 0, 1), ['0'])


@unittest.skipUnless(CC, 'no C compiler on this machine')
class BotsDriversWayTests(Program):
    stubs, main = WORLD, DRIVE
    functions = ('real horizontal_distance(\n', 'real const bot_ways[8][2] = ', 'boolean bot_way_free(\n', 'boolean bot_way_rim(\n', 'boolean bot_drive_edge(\n',
                 'short bot_free_way(\n', 'boolean bot_place_fits(\n', 'short bot_rock_first(\n', 'real bot_drive_room(\n', 'boolean bot_drive_slides(\n', 'boolean bot_rock_between(\n', 'real bot_turn(\n',
                 'void bot_drive_round(\n', 'boolean bot_drive_again(\n', 'boolean bot_drive_waypoint(\n', 'boolean bot_drive_door(\n', 'real bot_drive_pace(\n',
                 'void bot_drop_way(\n')

    def test_no_evasion_over_an_edge(self):
        """before a wall a driver turns to the side with ground; an evasion that comes to an edge ends"""
        self.assertEqual(self.run_it('evade', 1000), ['1', '1'])
        self.assertEqual(self.run_it('evade', 4), ['0', '0'])

    def test_a_door_is_low(self):
        """a door ends a driver's road, a tunnel or open sky does not"""
        self.assertEqual([self.run_it('door', height)[0] for height in (1.4, 1.9, 2.4, 6, 100)], ['1', '1', '0', '0', '0'])

    def rocks(self, *rocks, known=1, offset=0, edge=1000):
        nearest, there = self.run_it('rocks', edge, offset, known, *(number for rock in rocks for number in rock))
        return float(nearest), there == '1'

    def test_a_driver_goes_round_a_boulder(self):
        """whatever its size and however far aside, a vehicle's middle keeps 0.8 units from its side; unknown it would be hit"""
        for radius in (0.5, 1, 3):
            for aside in (-3, -1, -0.2, 0, 0.7, 2):
                nearest, there = self.rocks((20, aside, radius))
                self.assertTrue(there, (radius, aside))
                self.assertGreater(nearest, 0.8, (radius, aside))
        self.assertLess(self.rocks((20, 0.7, 1), known=0)[0], 0)

    def test_two_boulders_side_by_side(self):
        """too near each other for the vehicle it goes round both; wide apart, between them"""
        for offset in (-1, 0, 1):
            nearest, there = self.rocks((20, -1.7, 1), (20, 1.7, 1), offset=offset)
            self.assertTrue(there, offset)
            self.assertGreater(nearest, 0.8, offset)
            nearest, there = self.rocks((20, -4, 1), (20, 4, 1), offset=offset)
            self.assertTrue(there, offset)
            self.assertGreater(nearest, 1.8, offset)

    def test_round_a_boulder_not_over_an_edge(self):
        """the ground ends beside the boulder: round its other side, though that is longer"""
        nearest, there = self.rocks((12, -0.5, 1), edge=1)
        self.assertTrue(there)
        self.assertGreater(nearest, 0.8)

    def test_no_free_side_of_a_boulder(self):
        """an edge on both sides: to neither; an edge on one, a wall on the other: to the wall, though that is longer"""
        far = 1000
        self.assertEqual(self.run_it('sides', far, -far, -far, 0.5), ['-1'])
        self.assertEqual(self.run_it('sides', far, -far, -far, -0.5), ['1'])
        self.assertEqual(self.run_it('sides', far, -0.5, -far, 0.5), ['1'])
        self.assertEqual(self.run_it('sides', 0.5, -0.5, -far, 0.5), ['0'])
        self.assertEqual(self.run_it('sides', 0.5, -far, -1, -0.5), ['-1'])

    def test_another_parked_vehicle(self):
        """round each but its own, also with numbers 256 apart; far from the level's middle, where 16 bits hold no place, round none"""
        self.assertEqual(self.run_it('parked', 0, 257, 1), ['1'])
        self.assertEqual(self.run_it('parked', 0, 1, 1), ['0'])
        self.assertEqual(self.run_it('parked', 1100, 257, 1), ['0'])

    def test_a_boulder_on_a_straight_line(self):
        """one of 2 units counts within 3 of the line and not past its ends"""
        self.assertEqual(self.run_it('line', 0, 40, 2.8), ['1'])
        self.assertEqual(self.run_it('line', 0, 40, 3.2), ['0'])
        self.assertEqual(self.run_it('line', 40, 0, -2.8), ['1'])
        self.assertEqual(self.run_it('line', 0, 16, 0), ['0'])
        self.assertEqual(self.run_it('line', 0, 18, 0), ['1'])
        self.assertEqual(self.run_it('line', 21, 40, 0), ['0'])

    def test_a_slide_at_a_boulder(self):
        """the brake when it moves at a boulder of 2 units and meets it within 25 ticks: not one beside its line, behind it or far"""
        for x, y, i, j, slides in ((13, 0, .2, 0, 1), (11, 0, .2, 0, 0), (13, 2.5, .2, 0, 1), (13, 3.2, .2, 0, 0), (13, -2.5, .2, 0, 1),
                                   (27, 0, .2, 0, 0), (27, 0, -.2, 0, 1), (20, -7, 0, .2, 1), (13, -7, .14, .14, 0), (15, -5, .14, .14, 1),
                                   (13, 0, 0, .2, 0)):
            self.assertEqual(self.run_it('slide', x, y, i, j), [str(slides)], (x, y, i, j))

    def test_slower_before_a_crest(self):
        """level ground and an even slope: full speed; a crest, ground that falls to its side, and its end ahead: slower"""
        pace = lambda *ground: float(self.run_it('pace', *ground)[0])
        self.assertEqual([pace(0, 0, 0, 1000), pace(1, 2, 0, 1000), pace(-1, -2, 0, 1000)], [1, 1, 1])
        self.assertLess(pace(0, 1.5, 0, 1000), 0.9)
        self.assertLess(pace(0, 0, 0.3, 1000), 0.7)
        self.assertLess(pace(0, 0, 0.45, 1000), 0.5)
        self.assertLess(pace(0, 0, 0, 4), 0.7)

    def test_back_from_a_wall_and_another_way(self):
        """two tries, each another way; five with a person aboard; none near its goal"""
        tries, ways, fault = self.run_it('again', 0, 60)
        self.assertEqual((tries, fault), ('2', '0'))
        self.assertRegex(ways, '^[1-8][1-8]$')
        self.assertNotEqual(ways[0], ways[1])
        self.assertEqual(self.run_it('again', 1, 60)[::2], ['5', '0'])
        self.assertEqual(self.run_it('again', 0, 20)[0], '0')
        self.assertEqual(self.run_it('again', 1, 20)[0], '5')

    def test_a_new_target_leaves_a_drivers_way(self):
        """on foot another target means another way; in a seat it does not"""
        self.assertEqual(self.run_it('target', -1), ['0'])
        self.assertEqual(self.run_it('target', 5), ['1'])



ROADS = r'''
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define csmemset memset
#define csmemcpy memcpy
#define TICKS_PER_SECOND 30
#define MAXIMUM_BOT_ROADS 2
typedef float real;
typedef unsigned char boolean;
typedef unsigned short word;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real x, y; } real_point2d;
#define square_root sqrtf
#define global_structure_bsp_get() NULL
/* (ground between two walls along x) */
static real low = -1e9f, high = 1e9f;
struct path_collision_result { boolean collision; real_point3d point; long surface_index; };
static boolean structure_test_line2d(void *structure, boolean broken, real_point2d const *from, long surface, real_point2d const *to, long to_surface,
	struct path_collision_result *result)
{
	real t = to->y > high ? (high - from->y) / (to->y - from->y) : to->y < low ? (low - from->y) / (to->y - from->y) : 1.f;

	result->collision = t < 1.f;
	result->point.x = from->x + t * (to->x - from->x);
	result->point.y = from->y + t * (to->y - from->y);
	result->point.z = 0.f;
	result->surface_index = 1;
	return result->collision;
}
enum { FALSE, TRUE, NONE = -1, _bot_link_none };
struct path_node { short parent_node_index; long surface_index; real_point3d entry_point; };
struct path_state { struct { long surface_index; } destination; } state, *bots_path_state = &state;
struct bot { long unit_index; boolean path_valid; short link, link_phase; struct { short step_count, step_index; } path; };
static struct { struct bot bots[4]; short created; } bots = { { { 0 } }, 4 };
static boolean seated[4] = { TRUE, TRUE, TRUE, TRUE };
#define unit_alive(index) TRUE
#define bot_in_driver_seat(bot) seated[(bot) - bots.bots]
static real distance_squared3d(real_point3d const *a, real_point3d const *b)
{
	return (a->x - b->x) * (a->x - b->x) + (a->y - b->y) * (a->y - b->y) + (a->z - b->z) * (a->z - b->z);
}
/* (a search's way: a surface each step units along x, from start to its end) */
static struct path_node nodes[200];
static real_point3d end;
static short last;
static struct path_node const *bots_way_end(real_point3d const **place) { *place = &end; return &nodes[last]; }
static struct path_node *path_get_node(struct path_state *of, short index) { return &nodes[index]; }
static short path_node_from_hash_table(struct path_state *of, long surface) { return surface; }
'''

KEEP = r'''
int main(int count, char **arguments)
{
	struct bot *bot = bots.bots;
	struct bot_road *road;
	real x = 0.f;
	int k, i;

	/* seats: a third driver has no road, until one gets out */
	if (count == 1)
	{
		bot_road(&bots.bots[0], TRUE);
		bot_road(&bots.bots[1], TRUE);
		printf("%d ", bot_road(&bots.bots[2], TRUE) != NULL);
		seated[0] = FALSE;
		printf("%d %d\n", bot_road(&bots.bots[2], TRUE) != NULL, bot_road(&bots.bots[1], FALSE) != NULL);
		return 0;
	}
	/* walls <low> <high> <y>: a place between two walls, moved off them */
	if (!strcmp(arguments[1], "walls"))
	{
		low = atof(arguments[2]);
		high = atof(arguments[3]);
		road = bot_road(bot, TRUE);
		road->count = 1;
		road->places[0][1] = atof(arguments[4]) * ROCK_UNIT;
		bot_road_off_walls(road, 0);
		printf("%.2f %.2f\n", road->places[0][0] / ROCK_UNIT, road->places[0][1] / ROCK_UNIT);
		return 0;
	}
	/* off <x>: a way over ten surfaces of 3 units from there on: the places kept, whether there is more to search */
	if (!strcmp(arguments[1], "off"))
	{
		road = bot_road(bot, TRUE);
		for (i = 0; i <= 10; i++)
		{
			nodes[i].parent_node_index = i - 1;
			nodes[i].entry_point.x = atof(arguments[2]) + 3.f * i;
		}
		last = 10;
		end.x = atof(arguments[2]) + 33.f;
		bots_keep_road(bot);
		printf("%d %d\n", road->count, !road->whole);
		return 0;
	}
	/* <surfaces> <units each> <found> ...: searches one after the other; the places kept, their x, whether it is the whole way */
	road = bot_road(bot, TRUE);
	for (k = 1; k + 2 < count; k += 3)
	{
		int surfaces = atoi(arguments[k]);
		real step = atof(arguments[k + 1]);
		boolean back = step < 0.f;

		step = fabsf(step);

		for (i = 0; i <= surfaces; i++)
		{
			nodes[i].parent_node_index = i - 1;
			nodes[i].surface_index = i;
			nodes[i].entry_point.x = x + (back ? -step : step) * i;
			nodes[i].entry_point.y = back && i ? 1.f : 0.f;
		}
		last = surfaces;
		end.x = x + (back ? -step : step) * (surfaces + 1);
		end.y = back;
		state.destination.surface_index = atoi(arguments[k + 2]) ? 1 : NONE;
		bots_keep_road(bot);
		x = road->places[road->count - 1][0] / ROCK_UNIT;
		/* (some of it is driven before the next) */
		if (k + 5 < count)
			road->index = road->count - 3;
	}
	printf("%d %d", road->count, road->whole);
	for (i = 0; i < road->count; i++)
		printf(" %.1f", road->places[i][0] / ROCK_UNIT);
	printf("\n");
	return 0;
}
'''


@unittest.skipUnless(CC, 'no C compiler on this machine')
class BotsRoadTests(Program):
    stubs, main = ROADS, KEEP
    structure = True
    functions = ('struct bot_road *bot_road(\n', 'real const bot_ways[8][2] = ', 'real horizontal_distance(\n', 'boolean bot_place_fits(\n', 'real_point3d *bot_road_place(\n', 'void bot_road_put(\n', 'void bots_keep_road(\n',
                 'void bot_road_off_walls(\n')

    def road(self, *searches):
        count, whole, *places = self.run_it(*searches)
        self.assertEqual(int(count), len(places))
        return whole == '1', [float(place) for place in places]

    def test_a_road_keeps_a_searchs_places_apart(self):
        """in the order of the drive, 2 units apart or more, its end the last"""
        whole, places = self.road(30, 0.7, 1)
        self.assertTrue(whole)
        self.assertAlmostEqual(places[-1], 0.7 * 31, delta=0.1)
        self.assertTrue(all(1.9 < b - a < 3 for a, b in zip(places, places[1:])), places)
        self.assertLess(places[0], 3)

    def test_a_road_goes_on_from_its_end(self):
        """what is not driven yet stays, the next search's places come behind it; never more than its room"""
        whole, places = self.road(20, 3, 0, 10, 3, 1)
        self.assertTrue(whole)
        self.assertEqual(places, [57 + 3 * k for k in range(len(places))])
        self.assertAlmostEqual(places[-1], 63 + 33, delta=0.1)
        whole, places = self.road(100, 3, 1)
        self.assertEqual((whole, len(places), places[-1]), (False, 40, 120))

    def test_a_road_out_of_a_corner_is_cut_short(self):
        """a search that turns back past what is still to drive: from there over to it, not into the corner first"""
        whole, places = self.road(20, 3, 0, 15, -3, 1)
        self.assertTrue(whole)
        self.assertEqual(places[0], 57)
        self.assertTrue(all(a > b for a, b in zip(places, places[1:])), places)
        self.assertEqual(places[-1], 63 - 48)

    def test_a_road_cut_short_and_longer_than_its_room(self):
        """the short cut out of a corner does not make a way whole whose end had no room"""
        whole, places = self.road(20, 3, 0, 38, -3, 1)
        self.assertFalse(whole)
        self.assertGreater(places[-1], 63 - 3 * 39)
        self.assertTrue(self.road(20, 3, 0, 30, -3, 1)[0])

    def test_a_road_with_a_place_too_far_off(self):
        """one place that 16 bits do not hold: none is kept, and no more is searched"""
        self.assertEqual(self.run_it('off', 900)[0], '11')
        self.assertEqual(self.run_it('off', 980), ['0', '0'])
        self.assertEqual(self.run_it('off', -1005), ['0', '0'])

    def test_a_road_keeps_off_walls(self):
        """a place at a wall is moved 1 unit or more off it, one in a narrow way to its middle, one with room stays"""
        self.assertGreater(float(self.run_it('walls', 0, 100, 0.1)[1]), 1)
        self.assertLess(float(self.run_it('walls', -100, 0, -0.1)[1]), -1)
        self.assertAlmostEqual(float(self.run_it('walls', 0, 3, 1.5)[1]), 1.5, delta=0.1)
        self.assertEqual(self.run_it('walls', 0, 100, 5), ['0.00', '5.00'])

    def test_a_road_for_each_driver(self):
        """a third driver finds none free until one leaves its seat"""
        self.assertEqual(self.run_it(), ['0', '1', '1'])


WIDE = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
typedef float real;
typedef unsigned char boolean;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real x, y; } real_point2d;
enum { FALSE, TRUE, NONE = -1 };
#define square_root sqrtf
#define global_structure_bsp_get() NULL
struct path_collision_result { boolean collision; real_point3d point; long surface_index; };
/* (ground between two walls along x, from an x to another) */
static real half, x0, x1;
static boolean structure_test_line2d(void const *structure, boolean broken, real_point2d const *from, long surface, real_point2d const *to, long to_surface,
	struct path_collision_result *result)
{
	int k;

	result->point.x = from->x;
	result->point.y = from->y;
	result->surface_index = 1;
	for (k = 1; k <= 4000; k++)
	{
		real x = from->x + k / 4000.f * (to->x - from->x), y = from->y + k / 4000.f * (to->y - from->y);

		if (x > x0 && x < x1 && fabsf(y) > half)
			return result->collision = TRUE;
		result->point.x = x;
		result->point.y = y;
	}
	return result->collision = FALSE;
}
"""

WIDES = r"""
/* <half its width> <from> <to> <the whole room>: a passage on a way of 60 units with a room of 0.95 on each side */
int main(int count, char **arguments)
{
	real_point3d a = { 0.f, 0.f, 0.f }, b = { 60.f, 0.f, 0.f };

	half = atof(arguments[1]);
	x0 = atof(arguments[2]);
	x1 = atof(arguments[3]);
	printf("%d\n", bot_road_wide(&a, 1, &b, 1, 0.95f, atoi(arguments[4])));
	return 0;
}
"""


@unittest.skipUnless(CC, 'no C compiler on this machine')
class BotsRoadWideTests(Program):
    """with the game's own step to a side point, which moves that back to where the ground ends"""
    stubs = WIDE + cut((BOTS.parents[3] / 'source' / 'ai' / 'path_structure_bsp.c').read_text(encoding='latin-1').replace('\r\n', '\n'),
                       'long structure_surface_index_from_point(\n', '\n}\n').replace('struct structure_bsp const', 'void const')
    main = WIDES
    functions = ('boolean bot_road_wide(\n',)

    def test_a_straight_way_has_a_vehicles_room_all_along(self):
        for place in ((-1, 61), (-1, 5), (28, 32), (55, 61)):
            self.assertEqual(self.run_it(0.75, *place, 1), ['0'], place)
            self.assertEqual(self.run_it(1, *place, 1), ['1'], place)

    def test_a_road_is_narrower_at_its_ends(self):
        """from place to place of a road, that a search has found, less will do beside a wall"""
        self.assertEqual(self.run_it(0.75, -1, 61, 0), ['1'])
        self.assertEqual(self.run_it(0.75, 28, 32, 0), ['0'])


COST = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <limits.h>
typedef float real;
typedef unsigned char byte;
typedef struct { real x, y, z; } real_point3d;
typedef struct { struct { real i, j, k; } n; real d; } real_plane3d;
enum { NONE = -1 };
#define MAXIMUM_EDGES_PER_COLLISION_SURFACE 8
struct tag_block { void *address; };
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)(block)->address + (index))
struct collision_surface { long plane_designator, first_edge_index; };
struct collision_edge { long edge_indices[2], surface_indices[2]; };
struct collision_bsp { struct { struct tag_block planes; } bsp3d; struct tag_block surfaces, edges; };
struct structure_bsp { struct tag_block collision_bsp, pathfinding_surfaces; };
static real_plane3d plane = { { 0.f, 0.f, 1.f }, 0.f };
static struct collision_surface surface = { 0, 0 };
static struct collision_edge edges[4] = { { { 1, 1 }, { 0, 1 } }, { { 2, 2 }, { 0, 1 } }, { { 3, 3 }, { 0, 1 } }, { { 0, 0 }, { 0, 1 } } };
static byte ways[2] = { 0x40, 0x40 };
static struct collision_bsp bsp = { { { &plane } }, { &surface }, { edges } };
static struct structure_bsp level = { { &bsp }, { ways } };
static struct { real drive_room; } bots;
#define global_structure_bsp_get() (&level)
#define bot_rock_between(from, to, room) 0
"""

COSTS = r"""
/* <the edge after the last> <the ground beside is one to walk on>: a surface of four edges */
int main(int count, char **arguments)
{
	real_point3d at = { 0.f, 0.f, 0.f };

	edges[3].edge_indices[0] = atoi(arguments[1]);
	ways[1] = atoi(arguments[2]) ? 0x40 : 0;
	printf("%.1f\n", bot_drive_cost(0, &at, 10.f));
	return 0;
}
"""


@unittest.skipUnless(CC, 'no C compiler on this machine')
class BotsDriveCostTests(Program):
    stubs, main = COST, COSTS
    functions = ('real bot_drive_cost(\n',)

    def test_dearer_beside_a_wall(self):
        self.assertEqual(self.run_it(0, 1), ['0.0'])
        self.assertEqual(self.run_it(0, 0), ['6.0'])

    def test_edges_that_never_come_round_end(self):
        """a level whose surface has edges that lead back to another one than the first: eight are looked at"""
        self.assertEqual(self.run_it(2, 1), ['0.0'])


DRIVE = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define PIN(n, floor, ceiling) ((n) < (floor) ? (floor) : MIN((n), (ceiling)))
#define csmemset memset
#define TICKS_PER_SECOND 30
#define TICKS_BETWEEN_PATHS 10
#define VEHICLE_GIVE_UP_TICKS 180
#define MAXIMUM_BOT_ROADS 2
typedef float real;
typedef unsigned char boolean;
typedef unsigned short word;
typedef unsigned char byte;
#define _pi 3.14159265f
#define NUMBEROF(array) (sizeof(array) / sizeof(array[0]))
typedef struct { real x, y, z; } real_point3d;
typedef struct { real x, y; } real_point2d;
typedef struct { real i, j, k; } real_vector3d;
#define square_root sqrtf
#define global_structure_bsp_get() NULL
#define magnitude_squared3d(v) ((v)->i * (v)->i + (v)->j * (v)->j + (v)->k * (v)->k)
enum { FALSE, TRUE, NONE = -1 };
enum { _bot_drive_goal_none, _bot_drive_goal_point, _bot_drive_goal_wait, _bot_drive_goal_arrived };
struct path_collision_result { boolean collision; };
struct object_datum { struct { real_point3d position; real_vector3d forward, translational_velocity; } object; } car;
struct bot { long unit_index; short drive_tries, drive_way, drive_way_wait, reverse_timer, detour_timer, approach_state, role_still, avoid_ticks, given_up_vehicle_timer, round_side, round_ticks;
	long role_surface, given_up_vehicle; boolean path_valid; struct { short step_count; } path; real role_best; real_point3d role_point, role_ground, drive_end, avoid; };
struct bot_rock { short x, y, z; byte radius; };
static struct { struct bot bots[4]; short created, search_owner, path_cooldown, rock_count, parked_count; struct bot_rock rocks[9], parked[1]; long parked_vehicles[1];
	real rock_widest; } bots = { { { 0 } }, 4 };
#define bots_find_parked() ((void)0)
#define bot_way_free(...) TRUE
#define bot_drive_edge(...) FALSE
static void *bots_path_state = &bots;
/* (what a drive finds: the next place open or not, a wall between, a person aboard, tries without end) */
static boolean open_ground, person;
#define object_get(index) (&car)
#define unit_alive(index) TRUE
#define bot_in_driver_seat(bot) TRUE
#define bot_drive_room(index) 1.f
#define bot_road_ground(road, position) 1
#define bot_road_open(from, a, to, b, room) open_ground
#define bot_road_off_walls(road, i)
#define bot_drive_door(place) FALSE
static boolean nowhere;
#define plan_path(bot, unit, goal, surface) ((bot)->drive_way_wait = nowhere ? 0 : (bot)->drive_way_wait)
#define bot_goal_ground(bot, goal) ((bot)->role_point = *(goal), (bot)->role_surface = 1)
#define bot_drive_waypoint(bot, vehicle, position, goal, step) FALSE
#define bot_drive_again(bot, vehicle, position, goal) TRUE
#define bot_vehicle_person_aboard(vehicle) person
"""

DRIVES = r"""
static struct bot_road *lay(struct bot *bot, int places, real apart)
{
	struct bot_road *road = bot_road(bot, TRUE);
	int k;

	road->used = TRUE;
	road->count = places;
	for (k = 0; k < places; k++)
		road->places[k][0] = apart * (k + 1) * ROCK_UNIT;
	bot->drive_way = _bot_drive_way_on;
	bot->role_surface = 1;
	return road;
}

int main(int count, char **arguments)
{
	struct bot *bot = bots.bots;
	struct bot_road *road;
	real_point3d goal = { 100.f, 0.f, 0.f }, at = { 0.f, 0.f, 0.f };
	char const *what = arguments[1];
	real a = count > 2 ? atof(arguments[2]) : 0.f, b = count > 3 ? atof(arguments[3]) : 0.f, c = count > 4 ? atof(arguments[4]) : 0.f;
	int k;

	/* (its look at the ground is due) */
	car.object.forward.i = 1.f;
	/* goal <how far the goal moves> <places left> <over: straight, waiting for its next try>: is its road to the new one? */
	if (!strcmp(what, "goal"))
	{
		road = lay(bot, 20, 3.f);
		road->whole = road->door = road->ends = TRUE;
		road->goal = goal;
		road->least = 50.f;
		road->late = 500;
		road->index = 20 - (int)b;
		if (c)
			bot->drive_way = _bot_drive_way_over;
		goal.x += a;
		bot_drive_goal(bot, road, &at, &goal);
		printf("%d %d %d %d %d\n", bot->drive_way == _bot_drive_way_new ? 1 : bot->drive_way == _bot_drive_way_on ? 0 : -1,
			road->count - road->index, road->whole || road->door || road->ends, road->rolls, road->late);
	}
	/* role: straight, a wait of 100 ticks before its next road, and another role */
	else if (!strcmp(what, "role"))
	{
		road = lay(bot, 1, 3.f);
		road->index = 1;
		road->goal = goal;
		road->least = 50.f;
		bot->drive_way = _bot_drive_way_over;
		bot->drive_way_wait = 100;
		if (a)
			bot->role_surface = NONE;
		bot_drive_to(bot, 1, &at, &goal, 3);
		printf("%d\n", bot->drive_way == _bot_drive_way_search);
	}
	/* far <x>: is a road searched to a goal 100 units on? */
	else if (!strcmp(what, "far"))
	{
		bot->role_surface = 1;
		at.x = a;
		goal.x = a + 100.f;
		bot_drive_road(bot, 1, &at, &goal, 3);
		printf("%d\n", bot->drive_way == _bot_drive_way_search);
	}
	/* lost <no road from there>: the ticks until its next try */
	else if (!strcmp(what, "lost"))
	{
		nowhere = a != 0.f;
		bot->role_surface = 1;
		for (k = 0; k < 1000 && bot->drive_way != _bot_drive_way_over; k += 3)
			bot_drive_road(bot, 1, &at, &goal, 3);
		printf("%d %d\n", k, bot->drive_way_wait);
	}
	/* fight <open> <how far off its road>: is it on that road after a fight? */
	else if (!strcmp(what, "fight"))
	{
		road = lay(bot, 20, 3.f);
		road->goal = goal;
		road->least = 50.f;
		road->index = 2;
		road->back = TRUE;
		road->whole = TRUE;
		open_ground = a != 0.f;
		at.y = b;
		bot_drive_road(bot, 1, &at, &goal, 3);
		printf("%d %d\n", bot->drive_way == _bot_drive_way_on, road->back);
	}
	/* searched <places left> <open> <how far off where the search began>: a fight while its next piece is searched: is it still at that, is the search? */
	else if (!strcmp(what, "searched"))
	{
		road = lay(bot, (int)a, 3.f);
		road->goal = goal;
		road->least = 50.f;
		bot->drive_way = _bot_drive_way_search;
		bot->drive_way_wait = 60;
		bots.search_owner = 1;
		bot_drive_fights(bot);
		k = road->back;
		open_ground = b != 0.f;
		at.y = c;
		bot_drive_road(bot, 1, &at, &goal, 3);
		printf("%d %d %d\n", k, bots.search_owner == 1, bot->drive_way == _bot_drive_way_search && road->count == (int)a && bot->drive_end.y == 0.f);
	}
	/* checked: the places looked at of a road that is cut for another goal */
	else if (!strcmp(what, "checked"))
	{
		road = lay(bot, 30, 3.f);
		road->goal = goal;
		road->least = 50.f;
		road->index = 2;
		road->checked = (short)a;
		goal.x += 60.f;
		bot_drive_goal(bot, road, &at, &goal);
		printf("%d %d\n", road->checked, road->count);
	}
	/* new: a road after one with a door that ended there */
	else if (!strcmp(what, "new"))
	{
		road = lay(bot, 5, 3.f);
		road->door = road->ends = TRUE;
		bot->drive_way = _bot_drive_way_new;
		bot_drive_road(bot, 1, &at, &goal, 3);
		printf("%d %d\n", road->door, road->ends);
	}
	/* pass <x> <y> <units apart> <the next is open> [<speed> <its last place>]: how many places it leaves behind, from there */
	else if (!strcmp(what, "pass"))
	{
		road = lay(bot, 6, c);
		road->goal = goal;
		road->least = 50.f;
		at.x = a;
		at.y = b;
		open_ground = atoi(arguments[5]);
		car.object.translational_velocity.i = count > 6 ? atof(arguments[6]) : 0.f;
		if (count > 7)
			road->index = 5;
		road->whole = TRUE;
		k = road->index;
		bot_drive_road(bot, 1, &at, &goal, 3);
		printf("%d\n", road->index - k);
	}
	/* rock <x> <y> <radius> <parked: a vehicle of that number>: a vehicle on a road of ten places 3 apart with a rock on it, that finds the straight way
	past the rock closed: how near its middle comes to the rock's side, and whether it gets to the road's end */
	else if (!strcmp(what, "rock"))
	{
		struct bot_rock *rock = count > 5 ? bots.parked : bots.rocks;
		real nose = 0.f, nearest = 99.f, way;

		road = lay(bot, 10, 3.f);
		road->goal = goal;
		road->least = 50.f;
		road->whole = TRUE;
		rock->x = a * ROCK_UNIT;
		rock->y = b * ROCK_UNIT;
		rock->radius = c * ROCK_RADIUS_UNIT;
		bots.rock_widest = c;
		if (count > 5)
			bots.parked_count = 1, bots.parked_vehicles[0] = atoi(arguments[5]);
		else
			bots.rock_count = 1;
		for (way = 0.f; way < 90.f && at.x < 28.f; way += 0.25f)
		{
			real_point3d to = goal;
			real turn;

			car.object.forward.i = cosf(nose);
			car.object.forward.j = sinf(nose);
			open_ground = at.x > a + c + 1.f;
			bot_drive_road(bot, 1, &at, &to, 1);
			bot_drive_round(bot, 1, &at, &to, 1);
			turn = remainderf(atan2f(to.y - at.y, to.x - at.x) - nose, 2 * M_PI);
			nose += MIN(MAX(turn, -0.1f), 0.1f);
			at.x += 0.25f * cosf(nose);
			at.y += 0.25f * sinf(nose);
			nearest = MIN(nearest, hypotf(at.x - a, at.y - b) - c);
		}
		printf("%.2f %d\n", nearest, way < 90.f);
	}
	/* round <x> <y> <units apart>: a vehicle at 5 units a second with a turning circle of 4 that steers to its place: the seconds until it has the next */
	else if (!strcmp(what, "round"))
	{
		real nose = 0.f, v = 5.f / 30.f;

		road = lay(bot, 6, c);
		road->goal = goal;
		road->least = 50.f;
		road->whole = open_ground = TRUE;
		at.x = a;
		at.y = b;
		for (k = 0; k < 900 && !road->index; k++)
		{
			real_point3d to = goal;
			real off;

			car.object.forward.i = cosf(nose);
			car.object.forward.j = sinf(nose);
			car.object.translational_velocity.i = v * cosf(nose);
			car.object.translational_velocity.j = v * sinf(nose);
			if (k % 3 == 0)
				bot_drive_road(bot, 1, &at, &to, 3);
			off = remainderf(atan2f(to.y - at.y, to.x - at.x) - nose, 2 * M_PI);
			nose += MIN(MAX(off, -v / 4.f), v / 4.f);
			at.x += v * cosf(nose);
			at.y += v * sinf(nose);
		}
		printf("%.1f\n", k / 30.f);
	}
	/* late <units a second nearer> <a person aboard> <the goal is so far aside every other 20 seconds>: the seconds until it gives up (200 at most) */
	else if (!strcmp(what, "late"))
	{
		person = b != 0.f;
		goal.x = 400.f;
		for (k = 0; k < 6000; k += 3)
		{
			real_point3d to = goal;

			/* (round and round, as well) */
			at.x = a * k / 30.f + 8.f * sinf(k / 20.f);
			at.y = 8.f * cosf(k / 20.f);
			to.y = c * (k / 600 % 2);
			bot->drive_way = _bot_drive_way_over;
			bot->drive_way_wait = 100;
			if (bot_drive_to(bot, 1, &at, &to, 3) == _bot_drive_goal_arrived)
				break;
		}
		printf("%d %d\n", k / 30, bot->given_up_vehicle == 1);
	}
	return 0;
}
"""


@unittest.skipUnless(CC, 'no C compiler on this machine')
class BotsDriveTests(Program):
    """a driver on its road to a goal: another goal, places that it passed, and a drive without an end"""
    stubs, main = DRIVE, DRIVES
    structure = True
    functions = ('struct bot_road *bot_road(\n', 'real horizontal_distance(\n', 'boolean bot_place_fits(\n', 'real_point3d *bot_road_place(\n', 'boolean bot_road_passed(\n',
                 'short bot_rock_first(\n', 'boolean bot_rock_between(\n', 'real bot_turn(\n', 'void bot_drive_round(\n', 'boolean bot_place_covered(\n',
                 'real bot_road_left(\n', 'short bot_drive_road(\n', 'void bot_drive_fights(\n', 'void bot_drive_goal(\n', 'short bot_drive_to(\n')

    def test_another_goal(self):
        """its road goes on to a goal that moved, from 7 places ahead at most; a new one when none is left or it waits without; the same goal changes nothing"""
        self.assertEqual(self.run_it('goal', 0, 15, 0), ['0', '15', '1', '0', '500'])
        self.assertEqual(self.run_it('goal', 20, 15, 0), ['0', '15', '1', '0', '500'])
        self.assertEqual(self.run_it('goal', 60, 15, 0), ['0', '7', '0', '0', '0'])
        self.assertEqual(self.run_it('goal', 60, 3, 0), ['0', '3', '0', '0', '0'])
        self.assertEqual(self.run_it('goal', 60, 0, 0)[0::3], ['1', '1'])
        self.assertEqual(self.run_it('goal', 60, 0, 1)[0::3], ['1', '1'])

    def test_another_role_ends_the_wait_for_a_road(self):
        self.assertEqual(self.run_it('role', 0), ['0'])
        self.assertEqual(self.run_it('role', 1), ['1'])

    def test_a_rock_on_the_road(self):
        """places of the road in its circle are left out: the driver goes round it to the next one; round a parked vehicle too, but not its own"""
        for rock in ((12, 0, 1), (12, 0.3, 2), (13.5, -0.4, 3), (10, 1, 1.5), *((10 + k / 7, k / 11 - 0.7, 1 + k / 9) for k in range(15))):
            for parked in ((), (257,)):
                nearest, there = self.run_it('rock', *rock, *parked)
                self.assertEqual(there, '1', rock)
                self.assertGreater(float(nearest), 0.7, (rock, parked))
        self.assertLess(float(self.run_it('rock', 12, 0, 1, 1)[0]), 0)

    def test_no_road_far_from_the_levels_middle(self):
        """16 bits hold no place of a road there: straight"""
        self.assertEqual([self.run_it('far', x)[0] for x in (0, 850, 950, 1100, -1100)], ['1', '1', '0', '0', '0'])

    def test_no_road_from_there(self):
        """at a place without a start it tries again in half a second; a search that found nothing in its 3 s, in 6"""
        self.assertEqual(self.run_it('lost', 1), ['3', '15'])
        self.assertEqual(self.run_it('lost', 0), ['90', '180'])

    def test_after_a_fight(self):
        """on along its road when that is near and open, else another"""
        self.assertEqual(self.run_it('fight', 1, 6), ['1', '0'])
        self.assertEqual(self.run_it('fight', 0, 6), ['0', '0'])
        self.assertEqual(self.run_it('fight', 1, 20), ['0', '0'])

    def test_after_a_fight_during_a_search(self):
        """its places left: on along them only when that is open, else another road and no search from the old one's end; without any, on with the search from where it is"""
        self.assertEqual(self.run_it('searched', 5, 1, 6), ['1', '1', '1'])
        self.assertEqual(self.run_it('searched', 5, 0, 6), ['1', '0', '0'])
        self.assertEqual(self.run_it('searched', 0, 1, 1), ['1', '1', '1'])
        self.assertEqual(self.run_it('searched', 0, 1, 6)[1], '0')

    def test_a_road_cut_for_another_goal_looks_at_its_next_places(self):
        """what comes behind the cut was not moved off the walls yet, nor looked at for a door"""
        self.assertEqual(self.run_it('checked', 30), ['9', '9'])
        self.assertEqual(self.run_it('checked', 4), ['4', '9'])

    def test_a_new_road_knows_no_door_of_the_last(self):
        self.assertEqual(self.run_it('new'), ['0', '0'])

    def test_a_place_behind_it(self):
        """over the line through a place across the road: on to the next, 30 units off, if that is open; not before the line or far beside the place"""
        self.assertEqual(self.run_it('pass', 31, 6, 30, 1), ['1'])
        self.assertEqual(self.run_it('pass', 28, 6, 30, 1), ['0'])
        self.assertEqual(self.run_it('pass', 31, 11, 30, 1), ['0'])
        self.assertEqual(self.run_it('pass', 31, 6, 30, 0), ['0'])
        self.assertEqual(self.run_it('pass', 181, 6, 30, 1, 0, 1), ['1'])
        self.assertEqual(self.run_it('pass', 178, 6, 30, 1, 0, 1), ['0'])

    def test_a_place_in_the_turning_circle(self):
        """4 units beside it: slowly it turns there, at 5 units a second it would go round it: to the next, if that is open, else it stays (between two boulders)"""
        self.assertEqual(self.run_it('pass', 30, 4, 30, 1, 0.02), ['0'])
        self.assertEqual(self.run_it('pass', 30, 4, 30, 1, 0.17), ['1'])
        self.assertEqual(self.run_it('pass', 30, 4, 30, 0, 0.17), ['0'])
        for x, y in ((30, 4), (31, -4), (36, 3), (29, 4)):
            self.assertLess(float(self.run_it('round', x, y, 30)[0]), 2, (x, y))
        self.assertLess(float(self.run_it('round', 0, 0, 30)[0]), 7)

    def test_a_drive_has_an_end(self):
        """round and round: out after 40 s, 60 with a person aboard; one that gets nearer, or whose goal moves on, drives on"""
        seconds, given = self.run_it('late', 0, 0, 0)
        self.assertEqual(given, '1')
        self.assertAlmostEqual(int(seconds), 41, delta=6)
        self.assertAlmostEqual(int(self.run_it('late', 0, 1, 0)[0]), 61, delta=6)
        self.assertEqual(self.run_it('late', 1, 0, 0), ['200', '0'])
        self.assertEqual(self.run_it('late', 0, 0, 150), ['200', '0'])
        self.assertEqual(self.run_it('late', 0, 0, 50)[1], '1')


MOVES = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define FLAG(n) (1 << (n))
#define TICKS_BETWEEN_PATHS 10
typedef float real;
typedef unsigned char boolean;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
#define square_root sqrtf
enum { FALSE, TRUE, NONE = -1 };
enum { _bot_role_none, _bot_role_chase, _bot_role_hill };
enum { _collision_test_front_facing_surfaces_bit, _collision_test_structure_bit, _collision_result_structure };
struct bot { long unit_index; short drive_way, role, role_still, fresh_starts, side_timer, side_ticks, approach_state;
	long role_surface; real role_best; real_point3d role_point, role_ground, role_from; };
static struct { struct bot bots[2]; short search_owner, path_cooldown; boolean search_backward, search_driver; real_point3d search_goal; } bots;
static struct { short hill_point_count; real hill_top, hill_bottom; real_point3d hill_points[4]; } king_globals;
/* (ground wherever the ray starts) */
struct collision_result { long type, surface_index; real_point3d point; };
#define collision_test_vector(flags, from, ray, unit, result) ((result)->type = _collision_result_structure, (result)->surface_index = 1, (result)->point = *(from), TRUE)
static real_point3d *object_get_origin(long index, real_point3d *origin) { origin->x = origin->y = origin->z = 0.f; return origin; }
"""

MOVED = r"""
int main(int count, char **arguments)
{
	struct bot *bot = bots.bots;
	real_point3d goal = { 100.f, 0.f, 0.f };
	boolean drives = atoi(arguments[1]);

	/* <driving> <how far the goal moved from the search's, 100 units off>: does its search go on? */
	bot->drive_way = drives ? _bot_drive_way_search : _bot_drive_way_new;
	bots.search_driver = drives;
	bots.search_owner = 1;
	bots.search_goal = bot->role_point = goal;
	goal.x += atof(arguments[2]);
	bot_goal_ground(bot, &goal);
	printf("%d %.1f\n", bots.search_owner == 1, bot->role_ground.z);
	return 0;
}
"""


@unittest.skipUnless(CC, 'no C compiler on this machine')
class BotsMovedGoalTests(Program):
    """a search for a goal that moves meanwhile"""
    stubs, main = MOVES, MOVED
    functions = ('boolean bot_drive_way_asks(\n', 'real const bot_ways[8][2] = ', 'real horizontal_distance(\n', 'void bot_goal_ground(\n')

    def test_a_search_for_a_goal_that_moves(self):
        """a walker's ends when that is over 2 units, a driver's at a quarter of the way there: a carrier's vehicle moves all the time"""
        self.assertEqual(self.run_it(0, 1), ['1', '0.5'])
        self.assertEqual(self.run_it(0, 6)[0], '0')
        self.assertEqual(self.run_it(1, 20), ['1', '0.5'])
        self.assertEqual(self.run_it(1, 60)[0], '0')


@unittest.skipUnless(CC, 'no C compiler on this machine')
class BotsModulesTests(unittest.TestCase):
    def test_both_modules_brake_before_a_rock(self):
        """Slayer's module too: a driver with an edge on both sides of a rock goes on toward it"""
        drive = cut(BOTS.read_text(encoding='latin-1').replace('\r\n', '\n'), 'static short bot_drive(\n', '\n}\n')
        for objectives in (0, 1):
            made = subprocess.run([CC, '-E', '-P', f'-DBOT_OBJECTIVES={objectives}', '-x', 'c', '-'], input=drive, text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:500])
            self.assertIn('bot_drive_slides(', made.stdout, objectives)


if __name__ == '__main__':
    unittest.main()
