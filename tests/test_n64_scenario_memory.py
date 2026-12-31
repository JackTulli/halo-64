"""Halo's check of the free memory at each map's load (source/scenario/scenario.c scenario_load, source/cseries/debug_memory.c
check_memory_status): on the N64 it says nothing while no memory is lost, and says so when some is. The game's own functions, cut
from their files, are compiled for this machine; no map is needed.

The numbers are those of sessions in an emulator: 1,841,056 bytes free at the first map, 1,895,744 at each
later one, as the first map's load gives the heap the end of the game state's buffer.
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
#define HALO_N64
typedef unsigned char boolean;
enum { FALSE, TRUE, NONE = -1, _error_silent };
typedef struct { unsigned long dwAvailPhys; } MEMORYSTATUS;
struct memory_status { unsigned long minimum_available_memory, maximum_available_memory; };
static struct memory_status scenario_memory_status = { (unsigned long)-1, 0 };
#define scenario_memory_status_attributed (&scenario_memory_status)
static unsigned long available;
static int messages;
long n64_map_generation;
static void GlobalMemoryStatus(MEMORYSTATUS *status) { status->dwAvailPhys = available; }
#define error(...) (messages++)
@CHECK@
static void scenario_load(const char *name)
{
@LOAD@
	(void)name;
}
/* maps loaded one after the other, so many bytes lost with each: the load of the first message, 0 without one */
int main(int count, char **arguments)
{
	int maps = atoi(arguments[1]), lost = atoi(arguments[2]), map;

	(void)count;
	for (map = 1; map <= maps; map++)
	{
		available = (map == 1 ? 1841056 : 1895744) - (map - 1) * lost;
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

    def first_message(self, maps, lost, load=None):
        """at which map the message comes, 0: at none"""
        program = self.folder / 'scenario_memory'
        code = PROGRAM.replace('@CHECK@', self.check).replace('@LOAD@', self.load if load is None else load)
        made = subprocess.run([CC, '-std=gnu11', '-w', '-x', 'c', '-', '-o', str(program)], input=code, text=True, capture_output=True)
        self.assertEqual(made.returncode, 0, made.stderr[:3000])
        ran = subprocess.run([str(program), str(maps), str(lost)], text=True, capture_output=True, check=True)
        return int(ran.stdout)

    def test_nothing_lost(self):
        self.assertEqual(self.first_message(100, 0), 0)

    def test_a_loss_is_told(self):
        """once more than Halo's 16 KB are gone since the second map: 1 KB a map, 5 KB a map, 20 KB at once"""
        self.assertEqual(self.first_message(100, 1024), 19)
        self.assertEqual(self.first_message(100, 5000), 6)
        self.assertEqual(self.first_message(100, 20000), 3)

    def test_the_check_at_every_map(self):
        """as it was (a planted fault): the message at the second map with nothing lost"""
        always = self.load.replace('if (n64_map_generation)', 'if (1)')
        self.assertNotEqual(always, self.load)
        self.assertEqual(self.first_message(100, 0, always), 2)


if __name__ == '__main__':
    unittest.main()
