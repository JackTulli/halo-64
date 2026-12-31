"""Which cells of the far hills the level hides (port/n64/src/n64_horizon.h, horizon_cell_hidden): by the cell's own bit in the sight
table's row of the objects, where the table has bits for this mesh, else by the batches that it stands for. Cut from the files and compiled
for this machine; no map is needed. Faults put into the code on purpose must be found."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCES = Path(__file__).resolve().parents[1] / 'port/n64/src'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

PRELUDE = r'''
#include <stdint.h>
#include <stdio.h>
#include <string.h>
struct painted_skyline;
@structs@
struct level_horizon { const uint16_t *first_word; const uint32_t *words; const uint8_t *word_place; int own_bits; };
static struct { const uint8_t *objects_seen; } level;
'''

# 40 batches, 3 cells: of batches 1 and 2, of batch 39, and of none; 5 boxes before the cells' bits
MAIN = r'''
int main(void)
{
	static const uint16_t first[4] = {0, 1, 2, 2}; static const uint8_t place[2] = {0, 1};
	uint8_t bytes[8] = {0x60, 0, 0, 0, 0x01}, rows[2][8] = {{0x20, 0, 0, 0, 0xFE}, {0x9F, 0xFF, 0xFF, 0xFF, 0x01}};
	uint32_t words[2];
	struct horizon_header header = {.cell_count = 3, .mesh_check = 77};
	struct sight_objects table[4] = {{4, 1, 9, 1, .hill_count = 3, .hill_check = 77}, {4, 1, 9, 1, .hill_count = 3, .hill_check = 78},
		{4, 1, 9, 1, .hill_count = 2, .hill_check = 77}, {4, 1, 9, 1}};
	struct level_horizon horizon = {first, words, place};
	uint8_t seen[2] = {0xFE, 0x01}; /* all but the third cell; it alone */

	memcpy(words, bytes, 8);
	for (int t = -1; t < 4; t++)
	{
		horizon.own_bits = horizon_own_bits(t < 0 ? NULL : &table[t], &header);
		printf("%d:", horizon.own_bits);
		for (int r = 0; r < 3; r++)
			for (int o = 0; o < 3; o++)
			{
				level.objects_seen = o < 2 ? &seen[o] : NULL;
				printf(" ");
				for (int c = 0; c < 3; c++)
					printf("%d", horizon_cell_hidden(&horizon, c, r < 2 ? rows[r] : NULL));
			}
		printf("\n");
	}
	return 0;
}
'''


def between(name, first, last):
    text = (SOURCES / name).read_text(encoding='latin-1').replace('\r\n', '\n')
    start = text.index(first)
    return text[start:text.index(last, start) + len(last)]


@unittest.skipIf(CC is None, 'no C compiler')
class OwnBitsTests(unittest.TestCase):
    def setUp(self):
        structs = between('n64_render.c', 'struct sight_objects\n{', '\n};') + between('n64_horizon.h', 'struct horizon_header\n{', '\n};')
        self.code = (between('n64_render.c', 'static inline int in_sight(', '\n}\n') + between('n64_horizon.h', 'static int horizon_own_bits(', '\n}\n') +
                     between('n64_horizon.h', 'static int horizon_cell_hidden(', '\n}\n'))
        self.prelude = PRELUDE.replace('@structs@', structs)

    def run_c(self, code):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'program'
            made = subprocess.run([CC, '-std=gnu11', '-w', '-x', 'c', '-', '-o', str(program)], input=self.prelude + code + MAIN,
                                  text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:4000])
            return subprocess.run([str(program)], text=True, capture_output=True, check=True).stdout.splitlines()

    # by table (none; for this mesh; for another; with fewer cells; without any): by row of the batches (batch 2 is seen; batch 39 is
    # seen; no row), by row of the objects (the first two cells are seen; the third is; no row): the cells that are hidden
    BATCHES = '011 011 011 101 101 101 000 000 000'
    RIGHT = [f'-1: {BATCHES}', '5: 011 111 011 101 111 101 000 000 000'] + [f'-1: {BATCHES}'] * 3

    def test_own_bits(self):
        self.assertEqual(self.run_c(self.code), self.RIGHT)

    def test_faults_are_found(self):
        for right, wrong in (('objects->hill_check == header->mesh_check', '1'),
                             ('objects->hill_count == header->cell_count', '1'),
                             ('objects->piece_count + objects->ground_count :', 'objects->piece_count :'),
                             ('horizon->own_bits >= 0 && ', ''),
                             ('!in_sight(level.objects_seen', 'in_sight(level.objects_seen'),
                             ('\tif (!seen)\n\t\treturn 0;\n', '')):
            with self.subTest(fault=wrong):
                self.assertEqual(self.code.count(right), 1)
                try:
                    self.assertNotEqual(self.run_c(self.code.replace(right, wrong)), self.RIGHT)
                except subprocess.CalledProcessError:
                    pass  # (it read from no row)


if __name__ == '__main__':
    unittest.main()
