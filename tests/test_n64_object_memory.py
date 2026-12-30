"""The size of the object memory (port/n64/game/n64_game.c, n64_game_object_memory_size): the vehicles that it counts must be the
vehicles that the match makes at its start, for every game type and every VEHICLES setting. The game's own functions are cut from
its files and compiled for this machine: the ones that place the map's vehicles, and the ones that count them. The maps are random
ones; no map of the game is needed. Faults put into the count on purpose must be found."""
import random
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')
TYPES = ('ctf', 'slayer', 'oddball', 'king', 'race')
SETTINGS = ('MAP DEFAULT', 'ROCKET HOGS', 'ALL MAP', 'ALL + ROCKET', 'NONE')
PC_MAPS = ('dangercanyon', 'deathisland', 'gephyrophobia', 'icefields', 'infinity', 'timberland')

PRELUDE = r'''
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define long int /* (the N64's: 32 bits) */
typedef int boolean; typedef unsigned char byte; typedef unsigned short word;
enum { FALSE, TRUE, NONE = -1 };
#define FLAG(bit) (1U << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define PIN(value, low, high) ((value) < (low) ? (low) : (value) > (high) ? (high) : (value))
struct tag_block { int count; void *address; };
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)(block)->address + (index))
struct tag_reference { int index; };
struct scenario_object_palette_entry { struct tag_reference reference; };
struct game_globals_vehicle { struct tag_reference vehicle; };
struct game_globals_multiplayer_information { struct tag_block vehicles; };
struct game_globals { struct tag_block multiplayer_information; };
struct point { float x, y, z; };
struct scenario_object_datum { short palette_entry_index, name_index; word placement_flags; short variant_number; struct point position, rotation; };
enum { _scenario_object_placement_not_automatic_bit };
struct scenario { struct tag_block vehicles, vehicle_palette, scenery, sound_scenery, netgame_equipment, equipment, weapons, machines, controls, light_fixtures; };
struct object_type_definition { short placement_tag_block_element_size; } vehicle_data_definition = { 120 };
struct object_placement_data { int definition_index; struct point position, forward, up; short variant_number; };
enum { _object_type_biped, _object_type_vehicle, _object_type_weapon, _object_type_equipment };
struct object_definition { struct { short type; } object; };
enum { DEFINITIONS = 64, ROWS = 512 };
static char names[DEFINITIONS][64];
static struct object_definition *object_definition_get(int index)
{
	static struct object_definition vehicle = { { _object_type_vehicle } };
	if (index < 0 || index >= DEFINITIONS) printf("no definition %d\n", index), exit(2);
	return &vehicle;
}
static char const *tag_get_name(int index) { return names[index]; }
static int tag_loaded(unsigned group, char const *name)
{
	for (int i = 0; i < DEFINITIONS; i++)
		if (!strcmp(names[i], name)) return i;
	return NONE;
}
static struct { char name[32]; } n64_map;
static struct { int player_count, bots, firefight, campaign, vehicle_set, weapon_set; } n64_choice;
static struct scenario scenario_data;
static struct scenario *global_scenario_get(void) { return &scenario_data; }
static struct game_globals globals_data;
static struct game_globals *scenario_get_game_globals(void) { return &globals_data; }
struct game_variant { int game_engine_index; struct { int vehicle_set; } universal_variant; };
static struct game_variant global_variant;
static struct game_variant *game_engine_get_variant(void) { return &global_variant; }
static int game_engine = 1;
static boolean game_engine_running(void) { return game_engine != 0; }
static struct { boolean initial_placement; } object_globals_data, *object_globals = &object_globals_data;
static char last_line[256];
static void n64_log(char const *line) { snprintf(last_line, sizeof(last_line), "%s", line); }
static int game_engine_remap_weapon(int index) { return index; }
static int game_engine_remap_equipment(int index) { return index; }
/* the match: only how many vehicles there are, and their names */
static int vehicles_made; static byte placed[1024];
static int object_name_list_lookup(short name) { return placed[name] ? 0 : NONE; }
static void object_name_list_new(int object_index, short name) { placed[name] = TRUE; }
static void object_type_place(int object_index, struct scenario_object_datum *row) { }
static void object_placement_data_new(struct object_placement_data *data, int definition_index, int owner) { data->definition_index = definition_index; }
static void vectors3d_from_euler_angles3d(struct point *forward, struct point *up, struct point *rotation) { }
static int object_new(struct object_placement_data *data);
'''

MATCHES = r'''
/* (object_new's own first question, objects.c; then the vehicle is there) */
static int object_new(struct object_placement_data *data)
{
	int definition_index = data->definition_index;
	if (game_engine_running() && definition_index != NONE)
		definition_index = game_engine_remap_object_definition(definition_index);
	return definition_index == NONE ? NONE : vehicles_made++;
}

static byte rows[ROWS][120];
static struct scenario_object_palette_entry palette[ROWS];
static struct game_globals_vehicle allowed[ROWS];
static struct game_globals_multiplayer_information information = { { 0, allowed } };

static int number(void) { int value; if (scanf("%d", &value) != 1) printf("the map's text ends early\n"), exit(2); return value; }

int main(void)
{
	struct tag_block *others[] = { &scenario_data.scenery, &scenario_data.sound_scenery, &scenario_data.netgame_equipment, &scenario_data.equipment,
		&scenario_data.weapons, &scenario_data.machines, &scenario_data.controls, &scenario_data.light_fixtures };
	int i, k;

	globals_data.multiplayer_information.count = 1, globals_data.multiplayer_information.address = &information;
	scenario_data.vehicles.address = rows, scenario_data.vehicle_palette.address = palette;
	while (scanf("%31s", n64_map.name) == 1)
	{
		memset(names, 0, sizeof(names));
		for (i = number(); i > 0; i--) k = number(), scanf("%63s", names[k]);
		information.vehicles.count = number();
		for (i = 0; i < information.vehicles.count; i++) allowed[i].vehicle.index = number();
		scenario_data.vehicle_palette.count = number();
		for (i = 0; i < scenario_data.vehicle_palette.count; i++) palette[i].reference.index = number();
		for (i = 0; i < 8; i++) others[i]->count = number();
		scenario_data.vehicles.count = number();
		memset(rows, 0, sizeof(rows));
		for (i = 0; i < scenario_data.vehicles.count; i++)
		{
			struct scenario_object_datum *row = (void *)rows[i];
			row->palette_entry_index = number(), row->name_index = number(), row->placement_flags = number();
			for (k = 88; k < 92; k++) rows[i][k] = number();
		}
		for (k = 1; k <= 5; k++)
			for (int set = 0; set < 6; set++)
			{
				int counted;
				/* (n64_game_start's rules: ALL MAP and ALL + ROCKET 0, NONE 1, else the game type's own: no vehicles in Oddball,
				Warthogs in the others; the sixth is Firefight's Team Slayer) */
				int const own = k == 3 ? 1 : 2, player_count = 1 + (k + set) % 4;
				n64_choice.firefight = set == 5, n64_choice.vehicle_set = set == 5 ? 0 : set;
				global_variant.game_engine_index = k;
				global_variant.universal_variant.vehicle_set = set == 2 || set == 3 ? 0 : set == 4 ? 1 : own;
				/* what it counts, and the most players and bots that keep the smaller memory */
				n64_choice.player_count = player_count, n64_choice.bots = 0;
				n64_game_object_memory_size(320 * 1024, 256 * 1024);
				if (sscanf(strstr(last_line, "scenery, ") ? strstr(last_line, "scenery, ") + 9 : "", "%d vehicles", &counted) != 1)
					printf("no count in: %s\n", last_line), exit(2);
				vehicles_made = 0, memset(placed, 0, sizeof(placed));
				object_globals->initial_placement = TRUE;
				for (i = 0; i < scenario_data.vehicles.count; i++)
					object_new_from_scenario((struct scenario_object_datum *)rows[i], &scenario_data.vehicle_palette);
				object_globals->initial_placement = FALSE;
				int larger = 0;
				for (i = 1; i <= 16; i++)
				{
					/* (each player and bot counts, with one player on a controller and with up to four) */
					int players = 0;
					long size;
					n64_choice.player_count = i & 1 ? i < 4 ? i : 4 : 1, n64_choice.bots = i - n64_choice.player_count;
					size = n64_game_object_memory_size(320 * 1024, 256 * 1024);
					sscanf(strstr(last_line, " items, ") ? strstr(last_line, " items, ") + 8 : "", "%d", &players);
					if (players != i) printf("%d players and bots, counted: %s\n", i, last_line), exit(2);
					if (size > 256 * 1024 && !larger) larger = i;
					if (larger ? size != 320 * 1024 : size != 256 * 1024) printf("%d players and bots: %ld KB after the larger from %d\n", i, size / 1024, larger), exit(2);
				}
				printf("%s %d %d made %d counted %d larger from %d: %s\n", n64_map.name, k, set, vehicles_made, counted, larger, last_line);
			}
	}
	return 0;
}
'''


def function(text, head):
    """a function's definition, from its first line to the brace that ends it"""
    for found in re.finditer('^' + re.escape(head), text, re.M):
        brace, end = text.find('\n{', found.start()), text.find(';', found.start())
        if brace != -1 and (end == -1 or brace < end):
            return text[found.start():text.index('\n}\n', brace) + 3]
    raise AssertionError('not found: ' + head)


def program(expansion=True):
    """the C text: the game's functions that make the vehicles and that count them"""
    objects, engine, game, content = ((ROOT / name).read_text(encoding='latin-1').replace('\r\n', '\n') for name in (
        'source/objects/objects.c', 'source/game/game_engine.c', 'port/n64/game/n64_game.c', 'port/n64/src/n64_pc_content.h'))
    menu = (ROOT / 'port/n64/src/n64.h').read_text(encoding='latin-1')
    types = (ROOT / 'source/game/game_engine.h').read_text(encoding='latin-1')
    parts = ['#define HALO_N64\n', '#define HALO_N64_PC_EXPANSION\n' if expansion else '', PRELUDE, content,
             re.search(r'^enum n64_vehicle_selection\n\{.*?^\};\n', menu, re.M | re.S).group(),
             re.search(r'^#define N64_MAXIMUM_BOTS .*?^\}\n', menu, re.M | re.S).group(),
             re.search(r'^enum game_engine_type\n\{.*?^\};\n', types, re.M | re.S).group(),
             function(game, 'long n64_game_vehicle_override('), function(engine, 'long game_engine_remap_vehicle('),
             function(engine, 'long game_engine_remap_object_definition(')]
    if expansion:
        parts += [function(game, name) for name in ('int n64_game_pc_vehicle_enabled(', 'static boolean n64_pc_vehicle_map(',
                                                    'static boolean n64_pc_vehicle_spawn_allowed(', 'boolean n64_game_scenario_vehicle_allowed(')]
    count = game[game.index('#define N64_OBJECT_MEMORY_SCENERY'):game.index('long n64_game_object_memory_size(')]
    return ''.join([*parts, count, function(game, 'long n64_game_object_memory_size('),
                    function(objects, 'long object_new_from_scenario('), MATCHES])


def run_c(code, maps):
    with tempfile.TemporaryDirectory() as folder:
        made = subprocess.run([CC, '-std=gnu11', '-O2', '-w', '-fno-strict-aliasing', '-x', 'c', '-', '-o', str(Path(folder) / 'program')],
                              input=code, text=True, capture_output=True)
        if made.returncode:
            raise AssertionError(made.stderr[:4000])
        ran = subprocess.run([str(Path(folder) / 'program')], input='\n'.join(maps), text=True, capture_output=True)
        if ran.returncode:
            raise AssertionError(ran.stdout[-400:] + ran.stderr[-400:])
        return ran.stdout.splitlines()


def map_text(name, vehicles, allowed, palette, others, rows):
    """a map for the program: the vehicles' names by definition, the globals' vehicles, the map's palette, how many of the other
    objects, and a row for each vehicle: palette entry, name, placement flags, the bytes 88 to 91"""
    words = [name, len(vehicles), *(word for item in vehicles.items() for word in item), len(allowed), *allowed, len(palette), *palette,
             *others, len(rows), *(word for row in rows for word in row)]
    return ' '.join(map(str, words))


def random_map(dice, name):
    vehicles = dict(enumerate(('vehicles\\warthog\\mp_warthog', 'vehicles\\ghost\\ghost_mp', 'vehicles\\scorpion\\scorpion_mp',
                               'vehicles\\banshee\\banshee_mp', 'vehicles\\c_gun_turret\\c_gun_turret_mp', 'vehicles\\rwarthog\\rwarthog',
                               'vehicles\\pelican\\pelican')))
    allowed = [0, 1, 2, *dice.sample([3, 4, 5], dice.randrange(4))]
    palette = [dice.choice([0, 0, 1, 2, 3, 4, 5, 6, -1]) for _ in range(dice.randrange(1, 9))]
    pc = name in PC_MAPS
    rows = [(dice.randrange(-1, len(palette)), -1 if dice.random() < .7 else index, (dice.random() < .1) | 0x4000 * (dice.random() < .2),
             dice.randrange(2) if pc else 0, 0, dice.randrange(16) if pc else 0, 0) for index in range(dice.randrange(60))]
    return map_text(name, vehicles, allowed, palette, [dice.randrange(60) for _ in range(8)], rows)


def differences(lines):
    return [line for line in lines if re.search(r' made (\d+) counted (?!\1 )', line)]


@unittest.skipIf(CC is None, 'no C compiler')
class ObjectMemoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        dice = random.Random(64)
        cls.maps = [random_map(dice, name) for name in (*PC_MAPS, 'bloodgulch', 'sidewinder') * 25]
        cls.code = program()

    def test_counts_the_vehicles_that_are_made(self):
        for expansion in (True, False):
            lines = run_c(program(expansion), self.maps)
            self.assertEqual(len(lines), len(self.maps) * 5 * 6)
            self.assertEqual(differences(lines), [])
            # (the random maps ask every question: with and without vehicles, in each game type but Oddball at its default)
            made = {tuple(line.split()[1:3]) for line in lines if ' made 0 ' not in line}
            self.assertEqual(made, {(str(kind), str(setting)) for kind in range(1, 6) for setting in (0, 1, 2, 3, 5)} - {('3', '0'), ('3', '1'), ('3', '5')})

    def test_counts_every_player_and_bot(self):
        # (16 are Halo's most; every map has the larger memory with more than 12, some of the random ones not before)
        def first(code):
            return {int(re.search(r' larger from (\d+): ', line)[1]) for line in run_c(code, self.maps)}
        self.assertEqual(max(first(self.code)), 13)
        self.assertGreater(len(first(self.code)), 3)
        many = 'players > N64_OBJECT_MEMORY_MANY_PLAYERS || '
        right = 'PIN(n64_choice.bots, 0, n64_most_bots(n64_choice.player_count))'
        self.assertEqual((self.code.count(many), self.code.count(right)), (1, 1))
        self.assertNotEqual(max(first(self.code.replace(many, ''))), 13)
        with self.assertRaisesRegex(AssertionError, 'players and bots, counted'):
            run_c(self.code.replace(right, 'PIN(n64_choice.bots, 0, 8)'), self.maps)

    def test_faults_are_found(self):
        for right, wrong in (
                ('return game_engine_remap_object_definition(definition_index) != NONE;', 'return definition_index != NONE;'),
                ('if (!n64_game_scenario_vehicle_allowed(vehicle) ||', 'if ('),
                ('((vehicle->placement_flags & N64_PC_VEHICLE_FLAG) && !n64_game_pc_vehicle_enabled())', 'FALSE'),
                ('TEST_FLAG(vehicle->placement_flags, _scenario_object_placement_not_automatic_bit)', 'FALSE'),
                ('\t\tif (n64_game_scenario_vehicle_made(scenario, i))\n', '')):
            self.assertEqual(self.code.count(right), 1, right)
            self.assertNotEqual(differences(run_c(self.code.replace(right, wrong), self.maps)), [], right)


if __name__ == '__main__':
    unittest.main()
