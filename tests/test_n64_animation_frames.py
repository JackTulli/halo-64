"""Host test of the animations' frames read from the cartridge, without retail data: the port's own n64_anim.c, compiled
with the host's C compiler against a small stand-in for libdragon's reads. Each frame that is asked for must hold the
file's bytes, whatever is still being read in the background, and the last four must stay as they are.

The stand-in is as slow as a cartridge can be: a read in the background writes nothing until somebody waits for it or
for a later read, and its memory holds garbage meanwhile. The reads are done in the order they were asked for, as
libdragon's queue does them.

Run from the repository root: python -m unittest discover -s tests -p test_n64_animation_frames.py
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parent.parent / 'port' / 'n64' / 'src' / 'n64_anim.c'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

STAND_IN = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <limits.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define debugf(...) ((void)0)
#define GRAPHS 6
#define IMAGE (GRAPHS * 65536)
/* (the cartridge's files lie at its addresses from here on) */
#define CARTRIDGE 0x10000000
static uint8_t image[IMAGE];

/* ---------- libdragon's reads: a queue, done in its order */
static struct { uint8_t *to; long from, bytes; } reads[1 << 16];
static uint64_t asked, done;
static long waits, waited_bytes, later_bytes;
static void read_done(uint64_t ticket)
{
	for (; done < ticket; done++)
		memcpy(reads[done & 0xFFFF].to, image + reads[done & 0xFFFF].from, reads[done & 0xFFFF].bytes);
}
static uint64_t read_begin(void *to, long from, unsigned long bytes)
{
	from -= CARTRIDGE;
	assert(bytes && from >= 0 && from + (long)bytes <= IMAGE && !(from & 1));
	assert(asked - done < 1 << 16 && !((uintptr_t)to & 7));
	memset(to, 0xEE, bytes);
	reads[asked & 0xFFFF].to = to, reads[asked & 0xFFFF].from = from, reads[asked & 0xFFFF].bytes = bytes;
	return ++asked;
}
static uint64_t dma_read_async(void *to, long from, unsigned long bytes) { later_bytes += bytes; return read_begin(to, from, bytes); }
static void dma_read(void *to, long from, unsigned long bytes) { waits++, waited_bytes += bytes; read_done(read_begin(to, from, bytes)); }
static void dma_wait_finished(uint64_t ticket) { assert(ticket && ticket <= asked); read_done(ticket); }
static void data_cache_hit_writeback_invalidate(void *at, unsigned long bytes) { (void)at, (void)bytes; }
static void data_cache_hit_invalidate(void *at, unsigned long bytes) { assert(!((uintptr_t)at & 15) && !(bytes & 15)); }

/* ---------- the cartridge's files: a list of graphs, each graph's size */
static long sizes[GRAPHS];
static uint32_t dfs_rom_addr(const char *path) { return CARTRIDGE + 65536 * (path[strlen("anim/")] - '0'); }
static struct rom_file { int graph, line; } rom_files[4];
static struct rom_file *rom_fopen(const char *path)
{
	struct rom_file *file = strstr(path, "/anim/") ? &rom_files[1] : &rom_files[0];

	file->graph = file == rom_files ? -1 : strstr(path, "/anim/")[6] - '0';
	file->line = 0;
	return file;
}
static char *rom_fgets(char *line, int size, struct rom_file *file)
{
	if (file->line == GRAPHS)
		return NULL;
	snprintf(line, size, "%d00000000000000%d\n", file->line, file->line);
	file->line++;
	return line;
}
#define FILE struct rom_file
#define fopen(path, mode) rom_fopen(path)
#define fgets(line, size, file) rom_fgets(line, size, file)
#define fseek(file, at, from) ((void)0)
#define ftell(file) sizes[(file)->graph]
#define fclose(file) ((void)(file))
#define memalign(alignment, bytes) aligned_alloc(alignment, bytes)
static int n64_debug_flag(const char *name) { (void)name; return 0; }
static void n64_fatal(const char *text) { puts(text); exit(2); }
'''

MAIN = r'''
/* ---------- the test */
#define ANIMATIONS 60
#define BODIES 16
static struct { long offset, bytes; int frames, frame_size; } animations[ANIMATIONS];
static unsigned seed = 2463534242u;
static unsigned any(unsigned count) { seed ^= seed << 13; seed ^= seed >> 17; seed ^= seed << 5; return (seed >> 7) % count; }

/* the last four frames that were asked for */
static struct { const uint8_t *at, *bytes; int size; } held[4];
static long asked_for;

static void frame(int animation, int number)
{
	int size = animations[animation].frame_size;
	const uint8_t *bytes = image + (animations[animation].offset >> 24) * 65536 + (animations[animation].offset & 0xFFFFFF) +
		(long)number * size;
	const uint8_t *at = n64_animation_frame(animations[animation].offset, animations[animation].bytes, number, size);

	held[asked_for % 4].at = at, held[asked_for % 4].bytes = bytes, held[asked_for % 4].size = size;
	asked_for++;
	for (int i = 0; i < 4; i++)
		if (held[i].at && memcmp(held[i].at, held[i].bytes, held[i].size))
		{
			printf("FAILED: request %ld, animation %d of %d frames of %d bytes, frame %d: %s\n", asked_for, animation,
				animations[animation].frames, size, number, held[i].at == at ? "its bytes are not the file's" :
				"a frame that was still held was read over");
			exit(1);
		}
}

int main(int count, char **arguments)
{
	struct { int animation, frame, how; } body[BODIES];

	for (int i = 0; i < IMAGE; i++)
		image[i] = any(256);
	n64_animation_reserve();
	for (int map = 0; map < 60; map++)
	{
		int animation = 0;

		/* each graph's animations, one after another, frames of 6 bytes to 4 KB, some of an odd size */
		for (int graph = 0; graph < GRAPHS; graph++)
		{
			long at = any(3);

			for (int i = 0; i < ANIMATIONS / GRAPHS; i++, animation++)
			{
				int size = any(12) ? 6 + any(150) : any(4) ? 200 + any(900) : 1000 + any(3000), frames = 1 + any(any(2) ? 12 : 90);

				while (frames > 1 && at + (long)size * frames > 65536 - (ANIMATIONS / GRAPHS - i) * 4200)
					frames--;
				animations[animation].offset = (long)graph << 24 | at;
				animations[animation].frame_size = size;
				animations[animation].frames = frames;
				animations[animation].bytes = (long)size * frames;
				at += (long)size * frames;
			}
			sizes[graph] = at;
		}
		n64_animation_open("test");
		memset(held, 0, sizeof(held));
		for (int i = 0; i < BODIES; i++)
			body[i].animation = any(ANIMATIONS), body[i].frame = 0, body[i].how = any(8);
		for (int tick = 0; tick < 1500; tick++, n64_animation_rests())
			for (int i = 0; i < BODIES; i++)
			{
				int a = body[i].animation, last = animations[a].frames - 1;

				/* (some reads arrive on their own) */
				if (done < asked && !any(6))
					read_done(done + 1);
				frame(a, body[i].frame);
				if (body[i].how == 1) /* (between two frames) */
					frame(a, body[i].frame < last ? body[i].frame + 1 : 0);
				if (body[i].how == 2) /* (anywhere: an aiming screen) */
					frame(a, any(last + 1)), frame(a, any(last + 1)), frame(a, any(last + 1));
				if (body[i].how == 3 && !any(20))
					body[i].frame = any(last + 1);
				else if (body[i].frame == last)
				{
					body[i].frame = 0;
					if (any(3))
						body[i].animation = any(ANIMATIONS), body[i].how = any(8);
				}
				else
					body[i].frame += body[i].how == 4 && body[i].frame + 2 <= last ? 2 : 1;
			}
	}
	printf("%ld frames, %ld reads waited for, %ld bytes, %ld bytes read in the background\n", asked_for, waits, waited_bytes, later_bytes);
	return 0;
}
'''


@unittest.skipUnless(CC, 'no C compiler on this machine')
class AnimationFrameTests(unittest.TestCase):
    def run_c(self, source):
        source = re.sub(r'^#include .*$', '', source, flags=re.M)
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'frames'
            made = subprocess.run([CC, '-std=gnu11', '-O1', '-w', '-x', 'c', '-', '-o', str(program)],
                                  input='\n'.join((STAND_IN, source, MAIN)), text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr)
            ran = subprocess.run([str(program)], text=True, capture_output=True, errors='replace', timeout=300)
            return ran.returncode, ran.stdout + ran.stderr

    def test_each_frame_holds_the_files_bytes(self):
        code, text = self.run_c(SOURCE.read_text())
        self.assertEqual(code, 0, text)
        frames, waits, waited, later = map(int, re.findall(r'\d+', text))
        # (or it would show nothing about the reads in the background)
        self.assertGreater(later, waited, text)

    def test_it_finds_faults(self):
        source = SOURCE.read_text()
        for good, bad in (('		dma_wait_finished(anim.rests_read);\n', '		;\n'),
                          ('		chunk->coming = 0;\n', ''),
                          ('		dma_read(data, chunk->end, ', '		dma_read(chunk->data, chunk->end, '),
                          ('dma_read_async(chunk->data + (chunk->end - chunk->start), chunk->end, ',
                           'dma_read_async(chunk->data + (chunk->end - chunk->start), chunk->start, '),
                          ('			if (offset_end > c->end)\n				chunk_fill(c, offset_end);\n', '')):
            self.assertIn(good, source)
            code, text = self.run_c(source.replace(good, bad))
            self.assertNotEqual(code, 0, 'the fault was not found: ' + good + text)


if __name__ == '__main__':
    unittest.main()
