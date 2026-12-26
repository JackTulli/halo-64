"""The object memory (source/memory/memory_pool.c) as the N64 has it against the same file without its short cuts, on random births,
deletions, changes of size and compactions: after each one both must have every block at the same place with the same content. The file
is compiled for this machine; no map is needed. Faults put into it on purpose must be found."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'source/memory'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

PRELUDE = r'''
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define HALO_N64
#define long int /* (the N64's: 32 bits) */
typedef int boolean; typedef float real; typedef unsigned char byte;
enum { FALSE, TRUE, NONE = -1 };
#define csmemset memset
#define csmemcpy memcpy
#define csmemmove memmove
#define csstrncpy strncpy
#define match_malloc(file, line, size) malloc(size)
#define match_free(file, line, block) free(block)
#define match_assert(file, line, what) do { if (!(what)) printf("line %d: %s\n", line, #what), exit(3); } while (0)
#define match_vassert(file, line, what, text) match_assert(file, line, what)
'''

PLAY = r'''
enum { SIZE = 24000, OBJECTS = 90 };
static struct memory_pool *pool; static void *object[OBJECTS]; static int size_of[OBJECTS];
static uint64_t trace = 1469598103934665603ULL;
static void mix(int64_t value) { trace = (trace ^ (uint64_t)value) * 1099511628211ULL; }
static unsigned seed;
static int rnd(int count) { seed = seed * 1103515245U + 12345U; return (int)((seed >> 16) % (unsigned)count); }
static void fill(int k, int from) { int i; for (i = from; i < size_of[k]; i++) ((byte *)object[k])[i] = (byte)(k * 7 + i); }
static int look(void) /* the chain of blocks is whole, and each object has its own content */
{
	struct memory_pool_block *block, *last = NULL; int k, i, used = 0, count = 0;
	for (block = pool->first_block; block; last = block, block = block->next_block)
	{
		if (block->previous_block != last || (last && (byte *)block < (byte *)last + last->size) || *block->reference != block + 1) return 1;
		used += block->size, count++; mix((byte *)block - (byte *)pool->base_address); mix(block->size); mix(block->reference - object);
	}
	if (pool->last_block != last || pool->free_size != pool->size - used) return 2;
	for (k = 0; k < OBJECTS; k++) if (object[k])
	{
		count--; mix(k);
		for (i = 0; i < size_of[k]; i++) if (((byte *)object[k])[i] != (byte)(k * 7 + i)) return 3;
	}
	return count ? 4 : 0;
}
int main(void)
{
	int match, step, k, bad, made = 0, full = 0, holes = 0, moved = 0, still = 0, fits = 0;
	for (match = 1; match <= 80; match++)
	{
		seed = (unsigned)match * 2654435761U; memset(object, 0, sizeof(object)); pool = memory_pool_new("objects", SIZE);
		for (step = 0; step < 1500; step++)
		{
			k = rnd(OBJECTS);
			if (!rnd(60)) for (bad = rnd(3); bad >= 0; bad--) { byte *last = (byte *)pool->last_block; memory_pool_compact(pool); *((byte *)pool->last_block == last ? &still : &moved) += 1; }
			else if (!rnd(40) && object[k]) /* one hole, no room behind the last block, and an object that fits the hole or is a little larger or smaller */
			{
				int const size = size_of[k] + 4 * (rnd(5) - 2), other = (k + 1 + rnd(OBJECTS - 1)) % OBJECTS; int rest;
				memory_pool_compact(pool); memory_pool_block_free(pool, &object[k]); object[k] = NULL;
				rest = memory_pool_get_contiguous_free_size(pool) - (int)sizeof(struct memory_pool_block);
				if (!object[other] && rest > 0 && memory_pool_block_allocate(pool, &object[other], rest)) size_of[other] = rest, fill(other, 0);
				if (size > 0 && memory_pool_block_allocate(pool, &object[k], size)) size_of[k] = size, fill(k, 0), fits += rest <= 0 || object[other]; else object[k] = NULL;
			}
			else if (!object[k])
			{
				int const size = 4 * (1 + rnd(rnd(3) ? 60 : 400)); void *end = pool->last_block;
				if (memory_pool_block_allocate(pool, &object[k], size)) { size_of[k] = size, fill(k, 0), made++; holes += pool->last_block == end; }
				else object[k] = NULL, full++;
			}
			else if (rnd(3)) memory_pool_block_free(pool, &object[k]), object[k] = NULL;
			else
			{
				int const before = size_of[k], size = 4 * (1 + rnd(200));
				if (memory_pool_block_reallocate(pool, &object[k], size)) size_of[k] = size, fill(k, before);
				else full++;
			}
			if ((bad = look())) return printf("match %d, step %d: broken (%d)\n", match, step, bad), 1;
		}
		printf("match %d %016" PRIx64 "\n", match, trace); memory_pool_delete(pool);
	}
	printf("made %d, in a hole %d, no room %d, compactions that moved something %d, nothing %d, holes filled exactly or nearly %d\n", made, holes, full, moved, still, fits);
	return made < 20000 || holes < 2000 || full < 2000 || moved < 500 || still < 500 || fits < 200 ? 2 : 0;
}
'''

GAP = 'if (actual_size > pool->free_size - memory_pool_get_contiguous_free_size(pool))'
NO_HOLE = 'if (memory_pool_get_used_size(pool) == pool->size - pool->free_size)\n'


@unittest.skipIf(CC is None, 'no C compiler')
class MemoryPoolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        header, code = ((SOURCE / name).read_text(encoding='latin-1').replace('\r\n', '\n') for name in ('memory_pool.h', 'memory_pool.c'))
        cls.quick = PRELUDE + header + code[code.index('/* ---------- constants */'):] + PLAY
        assert cls.quick.count(GAP) == 1 and cls.quick.count(NO_HOLE) == 1 and cls.quick.count('#ifndef HALO_N64\n') == 3
        # without the short cuts: every hole looked at, every block passed by a compaction, and the checks in
        cls.plain = cls.quick.replace(GAP, 'if (0)').replace(NO_HOLE, 'if (0)\n').replace('#ifndef HALO_N64\n', '#if 1\n')
        cls.expected = cls.run_c(cls.plain)

    @staticmethod
    def run_c(code):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'program'
            made = subprocess.run([CC, '-std=gnu11', '-O2', '-w', '-fno-strict-aliasing', '-x', 'c', '-', '-o', str(program)], input=code, text=True, capture_output=True)
            if made.returncode:
                raise AssertionError(made.stderr[:4000])
            ran = subprocess.run([str(program)], text=True, capture_output=True)
            return ran.returncode, ran.stdout

    def test_the_same_places(self):
        self.assertEqual(self.expected[0], 0, self.expected[1][-300:])
        self.assertEqual(self.run_c(self.quick), self.expected)

    def test_faults_are_found(self):
        for right, wrong in (
                (GAP, 'if (actual_size >= pool->free_size - memory_pool_get_contiguous_free_size(pool))'),
                (GAP, 'if (actual_size + 64 > pool->free_size - memory_pool_get_contiguous_free_size(pool))'),
                (NO_HOLE, 'if (memory_pool_get_used_size(pool) >= pool->size - pool->free_size)\n'),
                (NO_HOLE, 'if (memory_pool_get_used_size(pool) - 64 <= pool->size - pool->free_size)\n')):
            with self.subTest(fault=wrong):
                self.assertNotEqual(self.run_c(self.quick.replace(right, wrong)), self.expected)


if __name__ == '__main__':
    unittest.main()
