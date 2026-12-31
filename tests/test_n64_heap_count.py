"""Host test of the heap's free total (port/n64/src/n64_main.c, n64_heap_free), without a map: the counted total against a walk
over the heap, after each of many random steps. The part of n64_main.c that counts is compiled for this machine against a small
allocator that lays its chunks as newlib's malloc does (each chunk's size just before its block, the last chunk grown by whole
pages from sbrk, a seam with two small marks where sbrk's memory is not the last chunk's end) and against libdragon's sbrk_top.
Interrupts that allocate and free come between any two statements of the count and in the middle of these calls, where they
are not held back.
Faults put into the count on purpose must be found.

Run from the repository root: python -m unittest discover -s tests -p test_n64_heap_count.py
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parent.parent / 'port' / 'n64' / 'src' / 'n64_main.c'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

STAND_IN = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CHECK(x) do { if (!(x)) { printf("line %d, step %d: %s\n", __LINE__, step, #x); exit(1); } } while (0)
#define long int /* (the N64's: 32 bits) */
static int step;
struct _reent { int none; };
struct mallinfo { int arena; };
typedef struct { int total, used, free; } heap_stats_t;

/* the N64's memory: the heap from its start to the end that sbrk moves, sbrk_top's from the top down */
enum { MEMORY = 1 << 18, PAGE = 4096, LEAST = 16 };
static unsigned char memory[MEMORY + PAGE] __attribute__((aligned(4096)));
char *__heap_end = (char *)memory + 8, *__heap_top = (char *)memory + MEMORY;
int __heap_total_size = MEMORY - 8, __heap_top_allocated_size;
struct mallinfo __malloc_current_mallinfo;

static char *sbrk(int bytes)
{
	char *old = __heap_end;

	if (old + bytes > __heap_top)
		return NULL;
	__heap_end += bytes;
	return old;
}
static int sbrk_top(int bytes)
{
	if (__heap_top - bytes < __heap_end)
		return 0;
	__heap_top -= bytes, __heap_top_allocated_size += bytes;
	return 1;
}

/* a chunk begins at 8 bytes; in its second word its bytes, and 1 where it is used, 2 where it is a seam's mark;
then its block, which ends in the next chunk's first word */
#define SIZE(chunk) (((unsigned *)(chunk))[1])
#define BLOCK(chunk) ((chunk) + 8)
#define CHUNK(block) ((char *)(block) - 8)
#define BYTES(chunk) (SIZE(chunk) & ~3u)
#define NEXT(chunk) ((chunk) + BYTES(chunk))
static char *first, *top; /* the chunks one after another, the last one is top (never used) */
static int walks, seams, inside;

void __wrap__free_r(struct _reent *reent, void *block);
void *__wrap__malloc_r(struct _reent *reent, size_t size);

/* an interrupt that is due comes at one of the next of these places, or when the last enable_interrupts lets it; it makes a
block of its own, the next one frees it. (asking: what is free as n64_heap_free lets them come again, before one does) */
static int due, places, held, interrupts, asking, wanted = 28;
static unsigned truth;
static unsigned free_now(void);
static void *interrupts_block;
static void interrupt(void)
{
	if (!due || places-- > 0 || held)
		return;
	due = 0, interrupts++, held++;
	if (interrupts_block)
		__wrap__free_r(NULL, interrupts_block), interrupts_block = NULL;
	else
		interrupts_block = __wrap__malloc_r(NULL, wanted);
	held--;
}
static void disable_interrupts(void) { held++; }
static void enable_interrupts(void)
{
	CHECK(held > 0);
	if (held == 1 && asking)
		truth = free_now(), asking = 0;
	held--;
	interrupt();
}

static void join(void)
{
	for (char *c = first; c != top; )
	{
		char *next = NEXT(c);

		CHECK(BYTES(c) >= 8 && next <= top);
		if ((SIZE(c) & 3) || (SIZE(next) & 3))
			c = next;
		else if (next == top)
		{
			SIZE(c) += BYTES(top);
			top = c;
		}
		else
			SIZE(c) += BYTES(next);
	}
}

/* (as malloc_extend_top: memory for all of the request, whatever top holds) */
static int extend(unsigned need)
{
	unsigned bytes = (need + LEAST + PAGE - 1) & ~(PAGE - 1u);
	char *old_end = top ? NEXT(top) : NULL, *brk = sbrk(bytes);

	if (!brk)
		return 0;
	if (brk == old_end && !((uintptr_t)brk & (PAGE - 1)))
	{
		SIZE(top) += bytes;
		__malloc_current_mallinfo.arena += bytes;
		return 1;
	}
	/* (elsewhere: up to a page's start, and the old top closed with two marks that count as used) */
	{
		unsigned more = (PAGE - ((uintptr_t)(brk + bytes) & (PAGE - 1))) & (PAGE - 1);
		char *at = brk + (-(uintptr_t)brk & 7), *old = top;

		/* (no room for that: it goes on with an end inside a page) */
		if (more)
			sbrk(more);
		__malloc_current_mallinfo.arena = (int)(__heap_end - (first ? first : brk));
		if (!first)
			first = at;
		top = at;
		SIZE(top) = (unsigned)(__heap_end - at) & ~7u;
		if (old)
		{
			unsigned rest = (unsigned)(old_end - old);

			seams++;
			/* (what is between belongs to somebody else) */
			if (at > old_end)
				SIZE(old_end) = (unsigned)(at - old_end) | 2;
			if (rest >= LEAST + 24)
			{
				/* (its rest is freed as a block is) */
				SIZE(old) = (rest - 16) | 1;
				SIZE(NEXT(old)) = 16 | 2;
				__wrap__free_r(NULL, BLOCK(old));
			}
			else
				SIZE(old) = rest | 2;
		}
	}
	return 1;
}

void *__real__malloc_r(struct _reent *reent, size_t size)
{
	unsigned need = ((unsigned)size + 11) & ~7u;

	(void)reent;
	interrupt();
	if (size > MEMORY)
		return NULL;
	if (need < LEAST)
		need = LEAST;
	for (int again = 0; again < 2; again++)
	{
		for (char *c = first; c; c = c == top ? NULL : NEXT(c))
		{
			unsigned bytes = BYTES(c);

			if ((SIZE(c) & 3) || bytes < need + (c == top ? LEAST : 0))
				continue;
			if (c == top || bytes - need >= LEAST)
			{
				SIZE(c + need) = bytes - need;
				if (c == top)
					top = c + need;
				SIZE(c) = need | 1;
			}
			else
				SIZE(c) |= 1;
			memset(BLOCK(c), 0xAA, BYTES(c) - 4);
			return BLOCK(c);
		}
		if (!extend(need))
			return NULL;
	}
	return NULL;
}

void __real__free_r(struct _reent *reent, void *block)
{
	char *c = CHUNK(block);

	(void)reent;
	if (!block)
		return;
	CHECK((SIZE(c) & 3) == 1);
	SIZE(c) &= ~3u;
	join();
	/* (as malloc_trim: whole pages of a long top go back) */
	if (BYTES(top) >= 8 * PAGE && NEXT(top) == __heap_end)
	{
		unsigned pages = (BYTES(top) - LEAST) / PAGE * PAGE;

		SIZE(top) -= pages;
		__heap_end -= pages, __malloc_current_mallinfo.arena -= pages;
	}
}

void *__real__realloc_r(struct _reent *reent, void *block, size_t size)
{
	unsigned need = ((unsigned)size + 11) & ~7u, bytes;
	char *c = CHUNK(block), *next;
	void *moved;

	interrupt();
	if (!block)
		return __wrap__malloc_r(reent, size);
	if (need < LEAST)
		need = LEAST;
	bytes = BYTES(c), next = NEXT(c);
	if (bytes < need && next != top && !(SIZE(next) & 3) && bytes + BYTES(next) >= need)
		bytes += BYTES(next), SIZE(c) = bytes | 1;
	if (bytes >= need)
	{
		/* (what is left over goes back as a block does) */
		if (bytes - need >= LEAST)
		{
			SIZE(c) = need | 1;
			SIZE(c + need) = (bytes - need) | 1;
			__wrap__free_r(reent, BLOCK(c + need));
		}
		return block;
	}
	if (!(moved = __wrap__malloc_r(reent, size)))
		return NULL;
	__wrap__free_r(reent, block);
	return moved;
}

/* (memalign: more is taken, and what lies before and after the aligned block goes back) */
static void *aligned(unsigned align, unsigned size)
{
	unsigned bytes, need = ((size < 5 ? 5 : size) + 11) & ~7u;
	char *block = __wrap__malloc_r(NULL, need + align + LEAST), *at, *c;

	if (!block)
		return NULL;
	c = CHUNK(block), at = c;
	if ((uintptr_t)block & (align - 1))
	{
		at = CHUNK(((uintptr_t)block + LEAST + align - 1) & ~(uintptr_t)(align - 1));
		bytes = BYTES(c);
		SIZE(c) = (unsigned)(at - c) | 1;
		SIZE(at) = (bytes - (unsigned)(at - c)) | 1;
		__wrap__free_r(NULL, BLOCK(c));
	}
	bytes = BYTES(at);
	if (bytes - need >= LEAST)
	{
		SIZE(at) = need | 1;
		SIZE(at + need) = (bytes - need) | 1;
		__wrap__free_r(NULL, BLOCK(at + need));
	}
	return BLOCK(at);
}

/* libdragon's: all but the free chunks counts as used */
static unsigned chunks_free(void)
{
	unsigned bytes = 0;

	for (char *c = first; c; c = c == top ? NULL : NEXT(c))
		if (!(SIZE(c) & 3))
			bytes += BYTES(c);
	return bytes;
}
static unsigned free_now(void)
{
	return __heap_total_size - __heap_top_allocated_size - (__malloc_current_mallinfo.arena - (int)chunks_free());
}
static void sys_get_heap_stats(heap_stats_t *stats)
{
	walks++;
	stats->total = __heap_total_size;
	stats->free = (int)free_now();
	interrupt();
	stats->used = stats->total - stats->free;
}
'''

MAIN = r'''
static int foreign[8], foreign_count;

static unsigned largest(void)
{
	unsigned most = 0;

	for (char *c = first; c; c = c == top ? NULL : NEXT(c))
		if (!(SIZE(c) & 3) && BYTES(c) > most)
			most = BYTES(c);
	return most;
}

/* after somebody else's piece the heap grows up to where no room is left for the rest of the page; then there is room again, and it
grows from there, inside a page */
static void end_inside_a_page(void)
{
	unsigned size = largest() + 100, need = (size + 11) & ~7u, bytes = (need + LEAST + PAGE - 1) & ~(PAGE - 1u);
	int taken;
	void *one, *two;

	if (((uintptr_t)__heap_end & (PAGE - 1)) || __heap_top - __heap_end < (int)(3 * bytes + 4 * PAGE))
		return;
	sbrk(24);
	taken = (int)(__heap_top - __heap_end) - (int)bytes - 8;
	CHECK(sbrk_top(taken));
	one = __wrap__malloc_r(NULL, size);
	CHECK((uintptr_t)__heap_end & (PAGE - 1));
	n64_heap_free();
	sbrk_top(-taken);
	two = __wrap__malloc_r(NULL, largest() + 100);
	inside += one && two;
	__wrap__free_r(NULL, one);
	__wrap__free_r(NULL, two);
}

static void ask(void)
{
	unsigned answer;

	asking = 1;
	answer = n64_heap_free();
	if (asking)
		truth = free_now(), asking = 0;
	due = 0;
	CHECK(answer == truth && !held);
}

/* n64_heap_free while an interrupt's block makes the heap grow past somebody else's piece */
static void seam_in_an_interrupt(int place)
{
	if (__heap_top - __heap_end < (int)largest() + 4 * PAGE || interrupts_block)
		return;
	sbrk(24);
	ask();
	due = 1, places = place, wanted = largest() + 100;
	ask();
	wanted = 28;
	ask();
}

int main(void)
{
	enum { BLOCKS = 60, STEPS = 60000 };
	static void *blocks[BLOCKS];
	unsigned seed = 2463534242u;
	int asked = 0, refused = 0, starts = 0;

	for (step = 0; step < STEPS; step++)
	{
		int kind, i, size;

		seed ^= seed << 13, seed ^= seed >> 17, seed ^= seed << 5;
		kind = (seed >> 3) % 100, i = (seed >> 10) % BLOCKS;
		size = (seed >> 16) % ((seed & 7) ? 900 : 60000);
		/* (another console is switched on) */
		if (!(step % 1500))
		{
			memset(blocks, 0, sizeof(blocks));
			first = top = interrupts_block = NULL, foreign_count = 0;
			__heap_end = (char *)memory + 8, __heap_top = (char *)memory + MEMORY;
			__heap_top_allocated_size = __malloc_current_mallinfo.arena = 0;
			heap_used = heap_counted = 0;
			starts++;
		}
		if (step % 1500 == 40)
			end_inside_a_page();
		if (step % 1500 > 60 && step % 1500 < 65)
			seam_in_an_interrupt(step % 1500 - 61);
		due = !(seed >> 13 & 3), places = (seed >> 20) % 6;
		if (kind < 40)
		{
			if (blocks[i])
				__wrap__free_r(NULL, blocks[i]), blocks[i] = NULL;
			else if (!(blocks[i] = kind < 30 ? __wrap__malloc_r(NULL, size) : aligned(16 << (seed & 3), size)))
				refused++;
		}
		else if (kind < 60)
		{
			void *moved = __wrap__realloc_r(NULL, blocks[i], size);

			if (moved)
				blocks[i] = moved;
			else
				refused++;
		}
		else if (kind == 60 && __malloc_current_mallinfo.arena)
			sbrk(seed >> 25 & 1 ? PAGE : 24 + 4 * (seed >> 20 & 31)); /* (somebody else's piece at the heap's end: the next growth makes a seam) */
		else if (kind == 61 && foreign_count < 8)
		{
			foreign[foreign_count] = 64 * (1 + (seed >> 20 & 255));
			foreign_count += sbrk_top(foreign[foreign_count]);
		}
		else if (kind == 62 && foreign_count)
			sbrk_top(-foreign[--foreign_count]);
		if (seed >> 12 & 1)
			continue; /* (nobody asks after this step) */
		asked++;
		ask();
	}
	/* (and it is counted: a walk only at the start and after a seam) */
	printf("%d asked, %d walks, %d seams (%d inside a page), %d refused, %d interrupts\n", asked, walks, seams, inside, refused, interrupts);
	CHECK(asked > STEPS / 3 && seams > 50 && inside > 10 && refused > 300 && interrupts > STEPS / 20 && walks <= starts + 2 * seams);
	return 0;
}
'''

# faults put into n64_main.c on purpose, each of which the test must find
FAULTS = (
    ("a freed block still counts", "heap_used = before - heap_chunk_bytes(block);", ""),
    ("a block's own size in place of its chunk's", "used + heap_chunk_bytes(block) : used", "used + size : used"),
    ("a resized block counts twice", "heap_used - (block ? heap_chunk_bytes(block) : 0)", "heap_used"),
    ("realloc's own malloc and free count again", "\t\theap_used = used + heap_chunk_bytes(resized);", "\t\theap_used += heap_chunk_bytes(resized);"),
    ("a seam is not noticed", "\t\theap_counted = 0; interrupt();\n", "\t\t;\n"),
    ("a seam at a page's start is not noticed", " || (long)__heap_end - __malloc_current_mallinfo.arena != apart", ""),
    ("a seam inside a page is not noticed", "((unsigned long)end & 4095) || ", ""),
    ("the memory taken from the top is free", "(__heap_total_size - __heap_top_allocated_size) - heap_used", "(__heap_total_size) - heap_used"),
    ("every question walks", "\t\theap_counted = 1; interrupt();\n", "\t\t;\n"),
)


@unittest.skipUnless(CC, "no C compiler on this machine")
class HeapCountTests(unittest.TestCase):
    def setUp(self):
        text = SOURCE.read_text()
        start = text.index("static unsigned long heap_used;")
        end = text.index("\n}\n", text.index("unsigned long n64_heap_free(void)\n{")) + 3
        # (an interrupt may come after each statement)
        self.count, places = re.subn(r"^(\t+(?!extern|char|long|unsigned|void|heap_stats_t|return)\w[^\n]*;)$", r"\1 interrupt();", text[start:end], flags=re.M)
        self.assertGreater(places, 15)
        whole = "heap_used -= heap_chunk_bytes(block);"
        self.assertEqual(self.count.count(whole), 1)
        self.count = self.count.replace(whole, "{ unsigned before = heap_used; interrupt(); heap_used = before - heap_chunk_bytes(block); }")

    def play(self, count):
        """the test's program with this count: its exit code and what it said"""
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / "heap"
            made = subprocess.run([CC, "-std=gnu11", "-O1", "-w", "-x", "c", "-", "-o", str(program)],
                                  input="\n".join((STAND_IN, count, MAIN)), text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr)
            return subprocess.run([str(program)], text=True, capture_output=True, timeout=60)

    def test_the_count_is_the_walks_total(self):
        ran = self.play(self.count)
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)

    def test_faults_are_found(self):
        for name, right, wrong in FAULTS:
            with self.subTest(name):
                self.assertEqual(self.count.count(right), 1)
                self.assertNotEqual(self.play(self.count.replace(right, wrong)).returncode, 0)
        for name in ("__wrap__malloc_r", "__wrap__free_r", "__wrap__realloc_r", "n64_heap_free"):
            with self.subTest("interrupts come into " + name):
                start = self.count.index("\n{", self.count.rindex(name + "("))
                end = self.count.index("\n}\n", start)
                open_one = self.count[start:end].replace("disable_interrupts();", "").replace("enable_interrupts();", "")
                self.assertNotEqual(open_one, self.count[start:end])
                ran = self.play(self.count[:start] + open_one + self.count[end:])
                self.assertIn("answer ==", ran.stdout)
        with self.subTest("the flag is read before interrupts are held back"):
            check = "\tif (!heap_counted)\n"
            late = self.count.replace(check, "\tint counted = heap_counted; interrupt();\n" + check.replace("heap_counted", "counted"))
            hold = "\tdisable_interrupts(); interrupt();\n\tint counted"
            self.assertEqual(late.count(hold), 1)
            ran = self.play(late.replace(hold, "\tint counted").replace("\tif (!counted)\n", "\tdisable_interrupts();\n\tif (!counted)\n"))
            self.assertIn("answer ==", ran.stdout)


if __name__ == "__main__":
    unittest.main()
