"""Halo's check of the free memory at each map's load (source/scenario/scenario.c scenario_load, source/cseries/debug_memory.c
check_memory_status): on the N64 it says nothing while no memory is lost, and says so when some is. The game's own functions, cut
from their files, are compiled for this machine; no map is needed.

What is free at each load is this file's, with the numbers of sessions in an emulator: 1,841,056 bytes at the first map, 1,895,744
at each later one, as the first map's load gives the heap the end of the game state's buffer; less by the path search's memory in
Firefight (F) and in a campaign level (C), which their setup takes before the load.
"""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

PROGRAM = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define HALO_N64
#define PATH_SEARCH 28000
typedef unsigned char boolean;
enum { FALSE, TRUE, NONE = -1, _error_silent };
typedef struct { unsigned long dwAvailPhys; } MEMORYSTATUS;
struct memory_status { unsigned long minimum_available_memory, maximum_available_memory; };
static struct memory_status scenario_memory_status = { (unsigned long)-1, 0 };
#define scenario_memory_status_attributed (&scenario_memory_status)
static unsigned long available;
static int messages;
long n64_map_generation;
static char game;
int n64_firefight_active(void) { return game == 'F'; }
int n64_campaign_active(void) { return game == 'C'; }
static void GlobalMemoryStatus(MEMORYSTATUS *status) { status->dwAvailPhys = available; }
#define error(...) (messages++)
@CHECK@
static void scenario_load(const char *name)
{
@LOAD@
	(void)name;
}
/* maps loaded one after the other, so many bytes lost with each, their games the letters again and again (S: any other): the load of
the first message, 0 without one */
int main(int count, char **arguments)
{
	int maps = atoi(arguments[1]), lost = atoi(arguments[2]), map;
	const char *games = arguments[3];

	(void)count;
	for (map = 1; map <= maps; map++)
	{
		game = games[(map - 1) % strlen(games)];
		available = (map == 1 ? 1841056 : 1895744) - (map - 1) * lost - (game == 'S' ? 0 : PATH_SEARCH);
		scenario_load("map");
		if (messages)
			break;
		n64_map_generation++;
	}
	printf("%d\n", messages ? map : 0);
	return 0;
}
'''


def text(path):
    return (ROOT / path).read_text(encoding='latin-1').replace('\r\n', '\n')


@unittest.skipUnless(CC, 'no C compiler on this machine')
class ScenarioMemoryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        check = text('source/cseries/debug_memory.c')
        first = check.index('void check_memory_status(\n')
        self.check = check[first:check.index('\n}\n', first) + 3]
        load = text('source/scenario/scenario.c')
        first = load.index('\tboolean result = FALSE;\n', load.index('\nboolean scenario_load(\n'))
        self.load = load[load.index('\n', first):load.index('\tglobal_scenario_index = scenario_tags_load(name);', first)]

    def first_message(self, maps, lost, load=None, games='S', campaign=False):
        """at which map the message comes, 0: at none"""
        program = self.folder / 'scenario_memory'
        code = PROGRAM.replace('@CHECK@', self.check).replace('@LOAD@', self.load if load is None else load)
        made = subprocess.run([CC, '-std=gnu11', *(['-DHALO_N64_CAMPAIGN'] if campaign else []), '-w', '-x', 'c', '-', '-o', str(program)], input=code, text=True, capture_output=True)
        self.assertEqual(made.returncode, 0, made.stderr[:3000])
        ran = subprocess.run([str(program), str(maps), str(lost), games], text=True, capture_output=True, check=True)
        return int(ran.stdout)

    def test_nothing_lost(self):
        self.assertEqual(self.first_message(100, 0), 0)

    def test_nothing_lost_with_firefight_between(self):
        for games in ('SSFSFS', 'FS', 'SF', 'F', 'SFFS'):
            self.assertEqual(self.first_message(100, 0, games=games), 0, games)
        for games in ('SSCSFS', 'CS', 'C', 'FC'):
            self.assertEqual(self.first_message(100, 0, games=games, campaign=True), 0, games)

    def test_a_loss_is_told(self):
        """once more than Halo's 16 KB are gone since the second map: 1 KB a map, 5 KB a map, 20 KB at once"""
        self.assertEqual(self.first_message(100, 1024), 19)
        self.assertEqual(self.first_message(100, 5000), 6)
        self.assertEqual(self.first_message(100, 20000), 3)
        self.assertEqual(self.first_message(100, 1024, games='F'), 19)
        self.assertEqual(self.first_message(100, 1024, games='SSFSFS'), 19)
        self.assertEqual(self.first_message(100, 1024, games='C', campaign=True), 19)

    def test_the_check_at_every_map(self):
        """as it was (a planted fault): the message at the second map with nothing lost"""
        always = self.load.replace('if (n64_map_generation)', 'if (1)')
        self.assertNotEqual(always, self.load)
        self.assertEqual(self.first_message(100, 0, always), 2)

    def test_one_pair_for_all_games(self):
        """a planted fault: the message at the first Firefight after another game with nothing lost"""
        one = self.load.replace('path_search ? &path_search_status : ', '')
        self.assertNotEqual(one, self.load)
        self.assertEqual(self.first_message(100, 0, one, 'SSFSFS'), 3)

    def test_the_count_of_the_maps(self):
        """what the check asks (game.c): counted once a map, after its load, in the function that trims the game state's buffer"""
        game = text('source/game/game.c')
        start = game.index('\nvoid game_initialize_for_new_map(\n')
        body = game[start:game.index('\n}\n', start)]
        self.assertEqual(game.count('n64_map_generation++;'), 1)
        self.assertLess(body.index('game_state_initialize_for_new_map();'), body.index('n64_map_generation++;'))
        state = text('source/saved games/game_state.c')
        start = state.index('\nvoid game_state_initialize_for_new_map(\n')
        self.assertIn('\t\tn64_game_state_trim((unsigned long)', state[start:state.index('\n}\n', start)])


if __name__ == '__main__':
    unittest.main()
