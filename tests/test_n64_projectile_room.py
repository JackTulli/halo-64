"""Whether a model's load goes on, is refused or drops other models (load_model, n64_render.c), at the model cache's limit and
on a short heap: a projectile's model may go PROJECTILE_CACHE_BYTES past the limit, no other model may, nor one that stands past
the game's range, and its room in the heap is asked for all the same. The game's own lines, cut from its file, are compiled for
this machine."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'port/n64/src/n64_render.c'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
DEFINES
struct model_record { unsigned long bytes; } one_model;
static struct { unsigned long loaded_bytes, texture_bytes, far_bytes; int missing; } models;
static int loading_lowest, loading_far, held;
static unsigned long heap, piece;
static unsigned long n64_heap_free(void) { return heap; }
static int n64_heap_has(unsigned long size) { return piece >= size; }
static unsigned long n64_hud_recordings_room(void) { return 0; }
static int model_give_way(unsigned long size) { return 0; }
static unsigned long model_allocation(const struct model_record *model, unsigned long margin) { return model->bytes + margin; }
static void model_not_tried(int index) { held++; }
static void model_missing(int heap, int tier) { models.missing++; }
/* 0 refused, 1 loads, 2 goes on to drop a model */
static int decide(int index, unsigned long size)
{
	const struct model_record *model = &one_model;
	unsigned long margin = MODEL_HEAP_MARGIN;
	const int tier = 4;

	LOOP
		return 2;
	}
	return 1;
}
int main(int argc, char **argv)
{
	/* (cached models, their textures, those past the range, a model's size, the heap, its largest piece, a projectile's, past the range) */
	models.loaded_bytes = strtoul(argv[1], NULL, 0);
	models.texture_bytes = strtoul(argv[2], NULL, 0);
	models.far_bytes = strtoul(argv[3], NULL, 0);
	unsigned long size = one_model.bytes = strtoul(argv[4], NULL, 0);
	heap = strtoul(argv[5], NULL, 0);
	piece = strtoul(argv[6], NULL, 0);
	loading_lowest = atoi(argv[7]);
	loading_far = atoi(argv[8]);
	int answer = decide(0, size);
	printf("%d %d %d\n", answer, models.missing, held);
	return 0;
}
'''
KB = 1024
LIMIT, PAST = 448 * KB, 32 * KB
REFUSED, LOADS, DROPS = 0, 1, 2


@unittest.skipUnless(CC, 'no C compiler')
class ProjectileRoom(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        text = SOURCE.read_text(encoding='latin-1')
        defines = '\n'.join(re.search(rf'^#define {name} .*$', text, re.M).group(0) for name in (
            'MODEL_CACHE_BYTES', 'PROJECTILE_CACHE_BYTES', 'MODEL_HEAP_MARGIN', 'PROJECTILE_MODEL_MARGIN'))
        start = text.index('\tfor (;;)\n\t{\n\t\t/* Count each shared texture once')
        loop = text[start:text.index('\t\tint oldest = -1, in_flight = -1;', start)]
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        source = Path(cls.folder.name) / 'room.c'
        source.write_text(HARNESS.replace('DEFINES', defines).replace('LOOP', loop), encoding='latin-1')
        cls.program = str(source.with_suffix(''))
        subprocess.run([CC, '-std=gnu11', '-O1', '-w', '-o', cls.program, str(source)], check=True)

    def ask(self, cached, size, projectile, heap=1024 * KB, piece=None, far=0, past_range=0):
        textures = cached // 3
        answer, missing, held = map(int, subprocess.run(
            [self.program, *(str(n) for n in (cached - textures, textures, far, size, heap, heap if piece is None else piece,
                                              projectile, past_range))], check=True, capture_output=True, text=True).stdout.split())
        # (a refusal is counted, and holds the model back)
        self.assertEqual((missing, held), (1, 1) if answer == REFUSED else (0, 0))
        return answer

    def test_the_measured_case(self):
        # (Death Island, 4 players and 8 bots: a grenade in flight, 305 bytes under the limit, 340 KB of heap free)
        self.assertEqual(self.ask(458447, 2696, 1, 348640), LOADS)

    def test_a_projectile_goes_so_far_past_the_limit_and_no_further(self):
        self.assertEqual(self.ask(LIMIT, 2696, 1), LOADS)
        self.assertEqual(self.ask(LIMIT + PAST - 2696, 2696, 1), LOADS)
        self.assertEqual(self.ask(LIMIT + PAST - 2695, 2696, 1), REFUSED)

    def test_no_other_model_goes_past_the_limit(self):
        self.assertEqual(self.ask(LIMIT - 2696, 2696, 0), LOADS)
        self.assertEqual(self.ask(LIMIT - 2695, 2696, 0), DROPS)
        self.assertEqual(self.ask(LIMIT + PAST, 2696, 0), DROPS)

    def test_past_the_games_range_the_limit_is_the_old_one(self):
        # (a projectile there too; the models that stand there count for one of them alone)
        for projectile in (0, 1):
            self.assertEqual(self.ask(LIMIT - 2696, 2696, projectile, past_range=1), LOADS)
            self.assertEqual(self.ask(LIMIT - 2695, 2696, projectile, past_range=1), REFUSED)
            self.assertEqual(self.ask(LIMIT, 2696, projectile, far=5000, past_range=1), REFUSED)
        self.assertEqual(self.ask(LIMIT, 2696, 0, far=5000), LOADS)

    def test_a_projectile_still_asks_for_its_room_in_the_heap(self):
        # (its own size and the two margins, 96 and 32 KB; and one piece it fits)
        for cached in (200 * KB, LIMIT):
            self.assertEqual(self.ask(cached, 2696, 1, 2696 + 128 * KB), LOADS)
            self.assertEqual(self.ask(cached, 2696, 1, 2696 + 128 * KB - 1), REFUSED)
            self.assertEqual(self.ask(cached, 2696, 1, 1024 * KB, 2696 + 39), REFUSED)

    def test_another_model_short_of_heap_drops_models(self):
        self.assertEqual(self.ask(200 * KB, 2696, 0, 2696 + 96 * KB), LOADS)
        self.assertEqual(self.ask(200 * KB, 2696, 0, 2696 + 96 * KB - 1), DROPS)


if __name__ == '__main__':
    unittest.main()
