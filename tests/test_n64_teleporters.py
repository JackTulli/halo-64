"""The search for a game type's flags (source/game/game_engine.c, find_netgame_flags): the N64's lists, and the places of the
teleporters that it keeps, give the answer of the plain search that the same function holds for other machines. The game's own
functions, cut from its files, are compiled for this machine; no map is needed."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'source'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

PRELUDE = r'''
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef float real;
enum { NONE = -1, _netgame_flag_teleporter_source = 6, FLAGS = 60 };
#define NUMBEROF(array) ((int)(sizeof(array)/sizeof((array)[0])))
typedef union { real n[3]; struct { real x, y, z; }; } real_point3d;
struct tag_block { int count; void *address; void *definition; };
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)(block)->address + (index))
struct scenario_netgame_flag { real_point3d position; real facing; short type; short team_index; int unused[32]; };
static struct scenario { struct tag_block netgame_flags; } level;
static struct scenario *global_scenario_get(void) { return &level; }
int n64_map_generation;
/* (real_math.h: its order of the sums) */
static real distance_squared3d(real_point3d const *a, real_point3d const *b) { real i = b->x - a->x, j = b->y - a->y, k = b->z - a->z; return SUM; }
'''

MAIN = r'''
static uint64_t seed = 88172645463325252ull;
static unsigned rnd(void) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return seed >> 32; }
static real fr(double a, double b) { return a + (b - a)*(rnd() / 4294967296.); }
int main(void)
{
	static struct scenario_netgame_flag flags[FLAGS];
	long n, asked = 0, hits = 0; int map, k;

	level.netgame_flags.address = flags;
	for (map = 0; map < 3000; map++)
	{
		real const wide = map % 3 ? 4 : 100; int teleporters = rnd() % 70;

		n64_map_generation++;
		level.netgame_flags.count = rnd() % (FLAGS + 1);
		for (k = 0; k < level.netgame_flags.count; k++)
		{
			for (n = 0; n < 3; n++) flags[k].position.n[n] = rnd() % 3 ? fr(-wide, wide) : (int)fr(-3, 3);
			flags[k].type = (int)(rnd() % 100) < teleporters ? _netgame_flag_teleporter_source : rnd() % 12; flags[k].team_index = rnd() % 4;
		}
		for (n = 0; n < 300; n++)
		{
			int old[8], new[8], a, b, most = rnd() % 3 ? 1 : rnd() % 8; short type = rnd() % 4 ? _netgame_flag_teleporter_source : rnd() % 12, team = rnd() % 4 ? NONE : rnd() % 4;
			real_point3d place, *where; real radius = rnd() % 4 ? .5f : rnd() % 4 ? fr(0, 8) : -1, height = rnd() % 4 ? 0 : fr(-1, 4);

			if (level.netgame_flags.count && rnd() % 2)
			{
				/* (about as far from a flag as the radius) */
				struct scenario_netgame_flag const *flag = &flags[rnd() % level.netgame_flags.count];
				real d = radius*(rnd() % 2 ? 1 : fr(0, 1.01)); int axis = rnd() % 3;
				place = flag->position; place.n[axis] += rnd() % 2 ? d : -d; if (rnd() % 2) place.n[(axis + 1) % 3] += fr(-.3, .3);
			}
			else for (k = 0; k < 3; k++) place.n[k] = fr(-wide, wide);
			where = rnd() % 9 ? &place : NULL;
			for (k = 0; k < 8; k++) old[k] = new[k] = -7;
			a = find_old(where, radius, height, type, team, most, old);
			b = find_new(where, radius, height, type, team, most, new);
			if (a != b || memcmp(old, new, sizeof(old)))
				return printf("map %d, type %d, radius %g: %d flags, not %d\n", map, type, radius, b, a), 1;
			asked++; hits += a > 0;
		}
	}
	return printf("%ld asked, %ld found some\n", asked, hits), hits < asked/20;
}
'''


def text_of(path):
    return (SOURCE / path).read_text(encoding='latin-1').replace('\r\n', '\n')


def cut(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first + len(start)) + len(end)]


@unittest.skipUnless(CC, 'no C compiler on this machine')
class TeleporterTests(unittest.TestCase):
    def run_c(self, change=lambda text: text):
        search = cut(text_of('game/game_engine.c'), 'long find_netgame_flags(\n\treal_point3d const *position,\n\treal radius,\n\treal height,\n\tshort type,\n\tshort team_index,\n\tlong maximum_count,\n\tlong *flag_indices)\n{', '\n}\n')
        total = re.search(r'magnitude_squared3d\([^)]*\)\s*\{\s*return ([^;]+);', text_of('math/real_math.h'))[1].replace('v->', '')
        plain = search.replace('#ifdef HALO_N64', '#if 0').replace('find_netgame_flags(', 'find_old(')
        listed = change(search.replace('#ifdef HALO_N64', '#if 1').replace('find_netgame_flags(', 'find_new('))
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'flags'
            made = subprocess.run([CC, '-std=gnu11', '-O2', '-w', '-ffp-contract=off', '-x', 'c', '-', '-o', str(program), '-lm'],
                                  input=PRELUDE.replace('SUM', total) + re.sub(r'\blong\b', 'int', plain + listed) + MAIN, text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:3000])
            return subprocess.run([str(program)], text=True, capture_output=True)

    def test_same_flags(self):
        ran = self.run_c()
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)

    def test_faults_are_found(self):
        for rule, fault in (('x * x > radius_squared', 'x * x >= radius_squared'), ('\t\t\tfirst[type + 1] - first[type] <= NUMBEROF(sources))', '\t\t\t1)'),
                            (' && !(height > 0.0f)', ''), (' && team_index == NONE', '')):
            def change(text):
                self.assertEqual(text.count(rule), 1, rule)
                return text.replace(rule, fault)
            with self.subTest(rule=rule):
                self.assertNotEqual(self.run_c(change).returncode, 0)


if __name__ == '__main__':
    unittest.main()
