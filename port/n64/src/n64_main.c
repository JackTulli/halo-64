/*
N64_MAIN.C

The N64 build's entry point and system services (port/n64/src/n64.h):
libdragon's start-up, the debug log, time, and the jump into the game's own
main (source/shell/shell_xbox.c, compiled as halo_shell_main).
*/

#include <libdragon.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <malloc.h>

#include "n64.h"
#ifdef HALO_N64_MAP_PACKS
#include "n64_pack.h"
#endif

int halo_shell_main(void);
void n64_profile_start(void);
void n64_exceptions_install(void);

void n64_log(const char *text)
{
	size_t length = strlen(text);

	while (length && (text[length - 1] == '\n' || text[length - 1] == '\r'))
		length--;
	debugf("%.*s\n", (int)length, text);
}

void n64_fatal(const char *text)
{
	debugf("FATAL: %s\n", text);
	assertf(0, "%s", text);
	abort();
}

void n64_backtrace(void)
{
	debug_backtrace();
}

unsigned long n64_ticks(void)
{
	return TICKS_READ();
}

unsigned long long n64_ticks64(void)
{
	return get_ticks();
}

unsigned long long n64_microseconds(void)
{
	return get_ticks_us();
}

void n64_wait_microseconds(unsigned long microseconds)
{
	wait_ticks(TICKS_FROM_US(microseconds));
}

/* The bytes malloc counts as used, kept as it goes: the link wraps newlib's
_malloc_r, _free_r and _realloc_r (port.json), which every other way to the heap
goes through (memalign and calloc too). libdragon's sys_get_heap_stats walks all
of malloc's bins and free chunks for the same total, about 0.4 ms on a heap cut
up by models loaded and dropped, and a model's load asks for it three times for
each texture it reads. Interrupts wait for each of the calls: libdragon
allocates in one too (a timer, for an accessory plugged into a controller) */
static unsigned long heap_used;
static int heap_counted;	/* 0: n64_heap_free takes heap_used from the walk */

void *__real__malloc_r(struct _reent *reent, size_t size);
void __real__free_r(struct _reent *reent, void *block);
void *__real__realloc_r(struct _reent *reent, void *block, size_t size);
void *__wrap__malloc_r(struct _reent *reent, size_t size) __attribute__((used));
void __wrap__free_r(struct _reent *reent, void *block) __attribute__((used));
void *__wrap__realloc_r(struct _reent *reent, void *block, size_t size) __attribute__((used));

/* (a chunk's size, just before its block; the low bits are flags) */
static inline unsigned long heap_chunk_bytes(void const *block)
{
	return ((unsigned long const *)block)[-1] & ~3UL;
}

void *__wrap__malloc_r(struct _reent *reent, size_t size)
{
	extern struct mallinfo __malloc_current_mallinfo;
	extern char *__heap_end;
	char *end;
	long apart;
	unsigned long used;
	void *block;

	disable_interrupts();
	end = __heap_end, apart = (long)end - __malloc_current_mallinfo.arena, used = heap_used;
	block = __real__malloc_r(reent, size);
	/* (where the heap grows in one piece from a page's start, malloc only
	makes its last chunk longer. Anywhere else, at a seam, it may count a few
	bytes of its own as used) */
	if (__heap_end != end &&
		(((unsigned long)end & 4095) || (long)__heap_end - __malloc_current_mallinfo.arena != apart))
	{
		heap_counted = 0;
	}
	/* (whatever malloc freed itself, the old end at a seam, does not count) */
	heap_used = block ? used + heap_chunk_bytes(block) : used;
	enable_interrupts();
	return block;
}

void __wrap__free_r(struct _reent *reent, void *block)
{
	disable_interrupts();
	if (block)
		heap_used -= heap_chunk_bytes(block);
	__real__free_r(reent, block);
	enable_interrupts();
}

void *__wrap__realloc_r(struct _reent *reent, void *block, size_t size)
{
	unsigned long used;
	void *resized;

	disable_interrupts();
	used = heap_used - (block ? heap_chunk_bytes(block) : 0);
	resized = __real__realloc_r(reent, block, size);
	/* (in place, or moved with a malloc and a free of its own) */
	if (resized)
		heap_used = used + heap_chunk_bytes(resized);
	enable_interrupts();
	return resized;
}

/* the heap's free total, as sys_get_heap_stats has it (noipa: the compiler
knows malloc and free as functions that change no variable of ours, and in a
caller's own code would take an earlier answer for this one) */
__attribute__((noipa)) unsigned long n64_heap_free(void)
{
	extern int __heap_total_size, __heap_top_allocated_size;
	unsigned long spare;

	disable_interrupts();
	if (!heap_counted)
	{
		heap_stats_t heap;

		sys_get_heap_stats(&heap);
		heap_used = (unsigned long)(heap.used - __heap_top_allocated_size);
		heap_counted = 1;
	}
	spare = (unsigned long)(__heap_total_size - __heap_top_allocated_size) - heap_used;
	enable_interrupts();
	return spare;
}

/* whether size bytes can be had in one piece now. A malloc freed unused is
dropped by the compiler, which then takes it for a success (the HUD's
sprite check never looked): the block goes through a volatile first */
static void *volatile heap_probe;

int n64_heap_has(unsigned long size)
{
	heap_probe = malloc(size);
	if (!heap_probe)
		return 0;
	free(heap_probe);
	heap_probe = NULL;
	return 1;
}

/* whether the heap has a piece of first bytes and, besides it, count pieces
of each bytes, all at once (each probe made and freed through the volatile
probes, as n64_heap_has) */
static void *volatile heap_pieces[8];

int n64_heap_has_pieces(unsigned long first, int count, unsigned long each)
{
	int ok = (heap_pieces[0] = malloc(first)) != NULL;

	for (int i = 1; ok && i <= count && i < 8; i++)
		ok = (heap_pieces[i] = malloc(each)) != NULL;
	for (int i = 0; i < 8; i++)
	{
		free(heap_pieces[i]);
		heap_pieces[i] = NULL;
	}
	return ok;
}

/* ---------- the heap's map

newlib's malloc (dlmalloc 2.6) lays its chunks end to end from its first
sbrk: each with its size four bytes in (the low bit: the chunk before is in
use), the top chunk last, and libdragon's sbrk room above that. A map's
image wants one piece: the free pieces of HEAP_PIECE and more are listed
("<KB>K@<KB from the heap's start>") with what is in use between them (how
many blocks, their KB, the first one's bytes), so that a "no memory" screen
says what stood in the way. Returns the largest piece. */
extern char *__malloc_sbrk_base;
extern void *__malloc_av_[];
extern char *__heap_end, *__heap_top;

#define HEAP_PIECE (64 * 1024)

__attribute__((cold)) unsigned long n64_heap_describe(char *text, unsigned long size)
{
	char *base = __malloc_sbrk_base, *top = __malloc_av_[2], *chunk;
	unsigned long largest = 0, length = 0, between = 0, between_bytes = 0, first_used = 0;
	int pieces = 0;

	if (size)
		text[0] = 0;
	if (base == (char *)-1 || !top)
		return (unsigned long)(__heap_top - __heap_end);
	/* (the first chunk: its memory 8-byte aligned) */
	chunk = base + ((8 - ((unsigned long)base & 7)) & 7);
	while (chunk <= top)
	{
		unsigned long chunk_size = *(unsigned long *)(chunk + 4) & ~3UL, free_size;
		int used;

		if (chunk == top)
		{
			free_size = chunk_size + (unsigned long)(__heap_top - __heap_end);
			used = 0;
		}
		else
		{
			if (chunk_size < 16 || chunk + chunk_size > top)
				break;
			used = *(unsigned long *)(chunk + chunk_size + 4) & 1;
			free_size = used ? 0 : chunk_size;
		}
		if (!used && free_size >= HEAP_PIECE)
		{
			if (free_size > largest)
				largest = free_size;
			if (length < size)
			{
				if (pieces)
					length += snprintf(text + length, size - length, " | %lu used %lu KB (first %lu B) | ", between,
						between_bytes / 1024, first_used);
				if (length < size)
					length += snprintf(text + length, size - length, "%luK@%lu", free_size / 1024,
						(unsigned long)(chunk - base) / 1024);
			}
			pieces++;
			between = between_bytes = first_used = 0;
		}
		else if (used)
		{
			if (!between)
				first_used = chunk_size;
			between++;
			between_bytes += chunk_size;
		}
		if (chunk == top)
			break;
		chunk += chunk_size;
	}
	return largest;
}

/* The sizes of the heap's free chunks of least bytes or more, the smallest
max of them, the smallest first: a request of a chunk's size less malloc's
8 bytes gets that chunk (or one as big). The top chunk is not one of them
(n64_render.c's game_room_top_block takes it, with the room above it). -1
when the walk does not add up to malloc's own count of free memory
(mallinfo, the top chunk included): the chunks are then not laid out as
this expects. */
__attribute__((cold)) int n64_heap_pieces(unsigned long *sizes, int max, unsigned long least)
{
	char *base = __malloc_sbrk_base, *top = __malloc_av_[2], *chunk;
	unsigned long total = 0;
	int count = 0;

	if (base == (char *)-1 || !top)
		return -1;
	chunk = base + ((8 - ((unsigned long)base & 7)) & 7);
	while (chunk < top)
	{
		unsigned long chunk_size = *(unsigned long *)(chunk + 4) & ~3UL, free_size;

		if (chunk_size < 16 || chunk + chunk_size > top)
			return -1;
		free_size = *(unsigned long *)(chunk + chunk_size + 4) & 1 ? 0 : chunk_size;
		total += free_size;
		if (free_size >= least && (count < max || free_size < sizes[max - 1]))
		{
			int i = count < max ? count++ : max - 1;

			for (; i > 0 && sizes[i - 1] > free_size; i--)
				sizes[i] = sizes[i - 1];
			sizes[i] = free_size;
		}
		chunk += chunk_size;
	}
	total += *(unsigned long *)(top + 4) & ~3UL;
	return chunk == top && total == (unsigned long)mallinfo().fordblks ? count : -1;
}

/* newlib's malloc (dlmalloc 2.6.4): a chunk is 16 bytes at least (MINSIZE);
the top chunk grows by an sbrk of whole 4,096-byte pages for the WHOLE
request (nb + __malloc_top_pad + MINSIZE, not only what the top lacks); a
free that leaves the top chunk at __malloc_trim_threshold or more gives the
whole pages above __malloc_top_pad + MINSIZE back to sbrk (the trim) */
extern unsigned long __malloc_trim_threshold, __malloc_top_pad;
#define MALLOC_PAGE 4096UL
#define MALLOC_MINSIZE 16UL

/* The heap as it would be with block (a pointer malloc gave) freed, or as it
is (block NULL). Returns the free total, which n64_heap_free would then
give. *largest is the largest chunk malloc could then give in one piece: a
free chunk (the freed one merged with its free neighbours), the top chunk
less MINSIZE, or what an sbrk of whole pages into the room above the top
gives. A freed block next to the top joins it and is trimmed as free trims
it. Returns 0 when the chunks do not add up or block is not one in use */
__attribute__((cold)) unsigned long n64_heap_if_freed(void *block, unsigned long *largest)
{
	char *base = __malloc_sbrk_base, *top = __malloc_av_[2], *chunk, *own = block ? (char *)block - 8 : NULL;
	unsigned long total = 0, run = 0, best = 0, top_size, room;
	int found = !block;

	*largest = 0;
	if (base == (char *)-1 || !top)
		return 0;
	chunk = base + ((8 - ((unsigned long)base & 7)) & 7);
	while (chunk < top)
	{
		unsigned long chunk_size = *(unsigned long *)(chunk + 4) & ~3UL;
		int used;

		if (chunk_size < 16 || chunk + chunk_size > top)
			return 0;
		used = *(unsigned long *)(chunk + chunk_size + 4) & 1;
		if (chunk == own && used)
			used = 0, found = 1;
		if (used)
		{
			if (run > best)
				best = run;
			run = 0;
		}
		else
			run += chunk_size, total += chunk_size;
		chunk += chunk_size;
	}
	if (chunk != top || !found)
		return 0;
	top_size = *(unsigned long *)(top + 4) & ~3UL;
	room = (unsigned long)(__heap_top - __heap_end);
	total += top_size + room;
	/* (free chunks before the top: only the freed block's run -- malloc
	merges any other into the top), then the trim */
	if (run)
	{
		top_size += run;
		if (top_size >= __malloc_trim_threshold)
		{
			unsigned long extra = ((top_size - __malloc_top_pad - MALLOC_MINSIZE + MALLOC_PAGE - 1) / MALLOC_PAGE - 1) *
				MALLOC_PAGE;

			if ((long)extra >= (long)MALLOC_PAGE)
				top_size -= extra, room += extra;
		}
	}
	if (top_size > MALLOC_MINSIZE && top_size - MALLOC_MINSIZE > best)
		best = top_size - MALLOC_MINSIZE;
	room &= ~(MALLOC_PAGE - 1);
	if (room > __malloc_top_pad + MALLOC_MINSIZE && room - __malloc_top_pad - MALLOC_MINSIZE > best)
		best = room - __malloc_top_pad - MALLOC_MINSIZE;
	*largest = best;
	return total;
}

/* malloc's top chunk: where it starts (NULL if malloc has none yet) and its
size */
unsigned long n64_heap_top(char **start)
{
	char *top = __malloc_av_[2];

	*start = __malloc_sbrk_base == (char *)-1 ? NULL : top;
	return *start ? *(unsigned long *)(top + 4) & ~3UL : 0;
}

/* What is loaded in the middle of a game and given back in it (the weapons'
details, n64_weapon_details_stub.c) lies at the heap's end, under the game's
stack or its z-buffer: libdragon's sbrk_top lowers the end by it. In a free
piece of the heap it would leave two, and what was loaded around it meanwhile
would keep them apart: a model that needs one piece could then find none. The
room above malloc's top chunk is where it comes from; where that is too small
the top chunk's whole pages go back to it first. What is left of the room
then joins the top chunk, and so does what is given back: malloc extends the
top by a request's whole size, whatever the top holds, so a top chunk and a
room of 20 KB each would not hold a model of 30 KB. Whatever else calls
sbrk_top finds this given back and the room apart again: n64_render.c
game_display_close */
int _malloc_trim_r(struct _reent *, size_t);
void *sbrk(int incr);
void *sbrk_top(int incr);
extern struct mallinfo __malloc_current_mallinfo;

static unsigned long end_taken;
static int end_joined;

static __attribute__((cold)) void heap_end_join(void)
{
	char *top;
	/* (whole pages: from an end that is not at a page's, malloc's next
	extension would start a new top chunk and close the old one off) */
	unsigned long size = n64_heap_top(&top), room = (__heap_top - __heap_end) & ~(MALLOC_PAGE - 1);

	if (!top || top + size != __heap_end || (unsigned long)__heap_end & (MALLOC_PAGE - 1) || !room ||
		sbrk((int)room) == (void *)-1)
		return;
	/* (as malloc_extend_top's own end) */
	*(unsigned long *)(top + 4) += room;
	__malloc_current_mallinfo.arena += room;
	end_joined = 1;
}

/* the most that can be taken there */
__attribute__((cold)) unsigned long n64_heap_end_room(void)
{
	char *top;
	unsigned long size = n64_heap_top(&top);

	/* (malloc_trim keeps a chunk of the least size) */
	if (!top || top + size != __heap_end || size <= MALLOC_MINSIZE)
		size = MALLOC_MINSIZE + 1;
	return __heap_top - __heap_end + ((size - MALLOC_MINSIZE - 1) & ~(MALLOC_PAGE - 1));
}

__attribute__((cold)) void *n64_heap_end_take(unsigned long bytes)
{
	void *place;

	bytes = (bytes + 63) & ~63UL;
	if ((unsigned long)(__heap_top - __heap_end) < bytes)
		_malloc_trim_r(_REENT, 0);
	if ((place = sbrk_top((int)bytes)) == (void *)-1)
		place = NULL;
	else
		end_taken += bytes;
	heap_end_join();
	return place;
}

__attribute__((cold)) void n64_heap_end_give(void)
{
	if (end_taken)
	{
		sbrk_top(-(int)end_taken);
		heap_end_join();
	}
	end_taken = 0;
}

__attribute__((cold)) unsigned long n64_heap_end_taken(void)
{
	return end_taken;
}

__attribute__((cold)) void n64_heap_end_part(void)
{
	if (end_joined)
		_malloc_trim_r(_REENT, 0);
	end_joined = 0;
}

/* the heap's free total less the bytes the map's image left out, the heap's
since the map's display was made (n64_map_given): as if they were still
held */
unsigned long n64_heap_free_held(void)
{
	unsigned long given, free = n64_heap_free();

	n64_map_given(&given);
	return free > given ? free - given : 0;
}

/* whether size bytes can be had in one piece without the bytes the map's image
left out, the heap's since the map's display was made (n64_map_given,
n64_map_give_back): n64_heap_has as if they were still held, the room the
map had before the converter's savings (n64_hud.c). Held, they would not be
free, and what the heap put in them since would lie elsewhere: so the free
total less those bytes must cover size, and a free piece outside them must
hold it. malloc(size) takes a chunk of request2size(size) bytes (size + 4
rounded up to a multiple of 8, at least MINSIZE, 16): a free chunk at least
that long, the top chunk where it is that and MINSIZE longer, or libdragon's
sbrk room above the top chunk where that room alone holds it and MINSIZE
rounded up to its 4 KB page (malloc_extend_top asks sbrk for all of it). Of
each free chunk only its part before or after the given bytes counts */
int n64_heap_has_held(unsigned long size)
{
	unsigned long given, need = (size + 11) & ~7UL;
	char *start = n64_map_given(&given), *end = start + given;
	char *base = __malloc_sbrk_base, *top = __malloc_av_[2], *chunk;

	if (!n64_heap_has(size))
		return 0;
	if (!given || base == (char *)-1 || !top)
		return 1;
	if (n64_heap_free_held() < size)
		return 0;
	if (need < 16)
		need = 16;
	if ((unsigned long)(__heap_top - __heap_end) >= ((need + 16 + 4095) & ~4095UL))
		return 1;
	chunk = base + ((8 - ((unsigned long)base & 7)) & 7);
	while (chunk <= top)
	{
		unsigned long chunk_size = *(unsigned long *)(chunk + 4) & ~3UL;
		char *to = chunk + chunk_size;
		int unused = 1;

		if (chunk == top)
			to = chunk_size > 16 ? to - 16 : chunk;
		else
		{
			if (chunk_size < 16 || to > top)
				break;
			unused = !(*(unsigned long *)(to + 4) & 1);
		}
		if (unused && ((to < start ? to : start) >= chunk + need || to >= (chunk > end ? chunk : end) + need))
			return 1;
		if (chunk == top)
			break;
		chunk += chunk_size;
	}
	return 0;
}

/* whether realloc(block, size) grows the block where it is: newlib's
realloc first tries the chunk after it ("Try expanding forward", _mallocr.c),
which must be free and, with the block's chunk, hold request2size(size) bytes
(size + 4 rounded up to a multiple of 8, at least MINSIZE, 16) -- the top
chunk MINSIZE more, as realloc leaves that much of it (it asks sbrk for no
more there). Otherwise realloc would move the block: into the free chunk
before it with the one after, or into a new one, copied (the maps' home,
n64_map_take_back) */
int n64_heap_grows_in_place(void *block, unsigned long size)
{
	char *top = __malloc_av_[2], *chunk = (char *)block - 8, *next;
	unsigned long chunk_size, next_size, need = (size + 11) & ~7UL;

	if (!block || __malloc_sbrk_base == (char *)-1 || !top)
		return 0;
	if (need < 16)
		need = 16;
	chunk_size = *(unsigned long *)(chunk + 4) & ~3UL;
	if (chunk_size >= need)
		return 1;
	next = chunk + chunk_size;
	if (next > top)
		return 0;
	next_size = *(unsigned long *)(next + 4) & ~3UL;
	if (next == top)
		return chunk_size + next_size >= need + 16;
	if (next_size < 16 || next + next_size > top || (*(unsigned long *)(next + next_size + 4) & 1))
		return 0;
	return chunk_size + next_size >= need;
}

/* where freeing some of the given blocks (heap blocks' addresses, ascending)
would make room for a chunk of size bytes: of the runs of free chunks and
those blocks' chunks, the stretch of whole chunks at least size long with
the fewest of the blocks in it -- all in one run. The top chunk, last, counts
as its size less MINSIZE (16): malloc takes a chunk from it only where that
much is left over. libdragon's sbrk room above it does not add to it: malloc
asks sbrk for the whole chunk and MINSIZE, rounded up to its 4 KB page
(malloc_extend_top), so the room counts only where it holds that by itself.
(free trims the top chunk where it reaches 128 KB (malloc_trim,
DEFAULT_TRIM_THRESHOLD; libdragon's sbrk takes a negative increment): all
but less than a page goes back to sbrk. A stretch that ends in the top
chunk is then sbrk room, which counts only where it holds the whole chunk
alone; with little room past __heap_end, the drops could make no piece. It
takes a stretch of about 120 KB or more to reach the threshold: the largest
model's data on the maps is 45,470 bytes (scenery\c_uplink), well under it)
chosen[i] is set for each block in the stretch; returns how many (0: a free
piece is there already), -1: no run is that long */
int n64_heap_window(void *const *blocks, int count, unsigned long size, unsigned char *chosen)
{
	char *base = __malloc_sbrk_base, *top = __malloc_av_[2], *chunk, *left = NULL, *best_left = NULL, *best_right = NULL;
	unsigned long sum = 0;
	int next = 0, drops = 0, best = -1;

	memset(chosen, 0, count);
	if (base == (char *)-1 || !top)
		return -1;
	chunk = base + ((8 - ((unsigned long)base & 7)) & 7);
	while (chunk <= top)
	{
		unsigned long chunk_size = *(unsigned long *)(chunk + 4) & ~3UL;
		int part, block = 0;

		if (chunk == top)
		{
			chunk_size = chunk_size > 16 ? chunk_size - 16 : 0;
			part = 1;
		}
		else
		{
			if (chunk_size < 16 || chunk + chunk_size > top)
				break;
			while (next < count && (char *)blocks[next] < chunk + 8)
				next++;
			part = !(*(unsigned long *)(chunk + chunk_size + 4) & 1);
			if (next < count && (char *)blocks[next] == chunk + 8)
			{
				part = block = 1;
				next++;
			}
		}
		if (!part)
			left = NULL;
		else
		{
			if (!left)
			{
				left = chunk;
				sum = 0;
				drops = 0;
			}
			sum += chunk_size;
			drops += block;
			/* (the stretch's first chunks left out while the rest is long
			enough: that leaves as many blocks or fewer. A chunk in use in a
			run is one of the blocks: its use bit is in the next chunk) */
			while (left != chunk)
			{
				unsigned long left_size = *(unsigned long *)(left + 4) & ~3UL;

				if (sum - left_size < size)
					break;
				sum -= left_size;
				drops -= (int)(*(unsigned long *)(left + left_size + 4) & 1);
				left += left_size;
			}
			if (sum >= size && (best < 0 || drops < best))
			{
				best = drops;
				best_left = left;
				best_right = chunk;
			}
		}
		if (chunk == top)
			break;
		chunk += chunk_size;
	}
	if (best != 0 && (unsigned long)(__heap_top - __heap_end) >= ((size + 16 + 4095) & ~4095UL))
		best = 0;
	for (int i = 0; best > 0 && i < count; i++)
		chosen[i] = (char *)blocks[i] - 8 >= best_left && (char *)blocks[i] - 8 <= best_right;
	return best;
}

/* testing (port.json flag "debug_heap_dump"): every block in use from
start on, its offset from the heap's start, size and first two words, in
the log -- what a game or the menu left behind */
void n64_heap_dump(const char *tag, const void *start)
{
	char *base = __malloc_sbrk_base, *top = __malloc_av_[2], *chunk;
	int count = 0;

	if (!n64_debug_flag("debug_heap_dump") || base == (char *)-1 || !top)
		return;
	chunk = base + ((8 - ((unsigned long)base & 7)) & 7);
	while (chunk < top)
	{
		unsigned long chunk_size = *(unsigned long *)(chunk + 4) & ~3UL;

		if (chunk_size < 16 || chunk + chunk_size > top)
			break;
		if ((*(unsigned long *)(chunk + chunk_size + 4) & 1) && chunk >= (char *)start)
		{
			unsigned long *w = (unsigned long *)(chunk + 8);

			if (chunk_size <= 128)
				debugf("heap %s: +%lu KB %lu B %08lx %08lx %08lx %08lx %08lx %08lx %08lx %08lx at %08lx\n", tag,
					(unsigned long)(chunk - base) / 1024, chunk_size, w[0], w[1], w[2], w[3], w[4], w[5], w[6], w[7],
					(unsigned long)(chunk + 8));
			else
				debugf("heap %s: +%lu KB %lu B %08lx %08lx\n", tag, (unsigned long)(chunk - base) / 1024, chunk_size,
					w[0], w[1]);
			count++;
		}
		chunk += chunk_size;
	}
	debugf("heap %s: %d blocks in use\n", tag, count);
}

/* testing (port.json flag "debug_dirty_memory", or "debug_dirty_memory=<seed>"):
the RAM nothing has been given yet -- the heap's room above its break --
filled with garbage before anything is made, as a console's RAM is after
power-on or a reset (the last run's data then). Emulators start with it
zeroed, so code that reads memory it never wrote works there and not on a
console: GitHub issues 6, 7 and 11, the consoles' RDP crashes, rarer with
SummerCart64's "Clear RDRAM on boot". A word in four is an address in RAM, as
a run's leftovers hold, the others random */
static void dirty_memory(void)
{
	char text[16];
	uint32_t state = n64_debug_text("debug_dirty_memory", text, sizeof(text)) && atol(text) ?
		(uint32_t)atol(text) : 0x2545F491u;
	uint32_t *start = (uint32_t *)(((unsigned long)__heap_end + 15) & ~15UL);
	uint32_t *end = (uint32_t *)((unsigned long)__heap_top & ~15UL);
	uint32_t ram = (uint32_t)get_memory_size();

	if (end <= start)
		return;
	for (uint32_t *word = start; word < end; word++)
	{
		state ^= state << 13;
		state ^= state >> 17;
		state ^= state << 5;
		*word = (state & 3) ? state : 0x80000000u | ((state >> 2) & (ram - 1) & ~15u);
	}
	data_cache_hit_writeback_invalidate(start, (unsigned long)(end - start) * 4);
	debugf("halo-n64: %lu KB of free RAM filled with garbage (debug_dirty_memory)\n",
		(unsigned long)(end - start) / 256);
}

/* testing (port.json flag "debug_poison_free"): the uncached blocks freed
from the heap -- rspq's and rdpq's recordings, among them -- filled with an
invalid RDP command (0x01) as they go, so that the RDP or the RSP still
reading one shows at once (rdpq's validator, "debug_rdpq": "invalid RDP
command 0x01"; the RSP: an unknown overlay) instead of when the heap hands
it out again. The last QUARANTINE of them (up to QUARANTINE_LARGEST bytes)
are kept that way a while before they go back to the heap, and one that was
written meanwhile -- the RSP still sending RDP commands into a freed
recording's room, say -- is logged with what was written */
#define FREED_POISON 0xC1BADC0Du
#define QUARANTINE 16
#define QUARANTINE_LARGEST (16 * 1024)

static int poison_freed;
static struct
{
	uint32_t *words;
	size_t count;
} quarantine[QUARANTINE];
static int quarantine_next, quarantine_written;

static void quarantine_release(int slot)
{
	uint32_t *words = quarantine[slot].words;
	size_t count = quarantine[slot].count, first = count, written = 0;

	if (!words)
		return;
	for (size_t i = 0; i < count; i++)
	{
		if (words[i] != FREED_POISON)
		{
			if (first == count)
				first = i;
			written++;
		}
	}
	if (written)
	{
		quarantine_written++;
		debugf("halo-n64: freed uncached block %p (%u bytes) written after its free (%d so far): "
			"%u words from word %u: %08lx %08lx %08lx %08lx %08lx %08lx\n",
			(void *)words, (unsigned)(count * 4), quarantine_written, (unsigned)written, (unsigned)first,
			(unsigned long)words[first], (unsigned long)(first + 1 < count ? words[first + 1] : 0),
			(unsigned long)(first + 2 < count ? words[first + 2] : 0), (unsigned long)(first + 3 < count ? words[first + 3] : 0),
			(unsigned long)(first + 4 < count ? words[first + 4] : 0), (unsigned long)(first + 5 < count ? words[first + 5] : 0));
	}
	free(CachedAddr(words));
	quarantine[slot].words = NULL;
}

/* ---------- small uncached blocks

libdragon's mixer gives each channel a VADPCM decoder state of its own
(malloc_uncached, a few dozen bytes) and makes it again for each sound it
starts: hundreds over a game, each where malloc found the room. The ones a
game or the menu left behind sat wherever the last ones went -- in the
middle of the memory the next map's image wanted in one piece. Blocks of
SMALL_UNCACHED bytes or fewer come from a pool of their own instead (the
link wraps libdragon's malloc_uncached and free_uncached: port.json's
ldflags), bigger ones from the heap as before. */
#define SMALL_UNCACHED 64
#define SMALL_UNCACHED_COUNT 64

static uint8_t small_uncached[SMALL_UNCACHED_COUNT][SMALL_UNCACHED] __attribute__((aligned(16)));
static uint8_t small_uncached_used[SMALL_UNCACHED_COUNT];

void *__wrap_malloc_uncached(size_t size) __attribute__((used));
void *__wrap_malloc_uncached_aligned(int align, size_t size) __attribute__((used));
void __wrap_free_uncached(void *buffer) __attribute__((used));

/* libdragon's malloc_uncached_aligned (wrapped below): whole cache lines,
none of them in the data cache */
/* (a block this large -- a display's buffers and z-buffer, the HUD's
surfaces -- is asked for so that its chunk ends where the next block of its
alignment can begin: memalign(64, 153,600), a 320x240 buffer, took a chunk
of 153,608 bytes and left the 56 bytes up to the next 64-byte place free
between two buffers made one after the other. A small block made later
(the level's 52-byte tables) took such a gap, and once the display was
closed its buffers' places stayed three 150 KB pieces, not one: whether the
HUD at 640x240 then found its room moved with where those small blocks
happened to go. Asked for 8 bytes short of a multiple of the alignment,
the chunk (the size and malloc's 8 bytes) is that multiple, and the next
block begins right after it) */
#define HEAP_UNCACHED_ABUT (32 * 1024)

/* what heap_uncached asks memalign for, for a block of size bytes at align
(n64_render.c's display_fits asks the same) */
unsigned long n64_heap_uncached_asked(int align, unsigned long size)
{
	if (align < 16)
		align = 16;
	size = (size + 15) & ~15UL;
	return size >= HEAP_UNCACHED_ABUT ? ((size + 8 + (unsigned long)align - 1) & ~((unsigned long)align - 1)) - 8 : size;
}

/* the bytes heap_uncached has given, never taken off (n64_uncached_taken) */
static unsigned long uncached_taken;

static void *heap_uncached(int align, size_t size)
{
	void *block;

	if (align < 16)
		align = 16;
	size = (size + 15) & ~(size_t)15;
	/* (the cache lines invalidated are the block's own: the padding is
	never used) */
	block = memalign(align, n64_heap_uncached_asked(align, size));
	if (!block)
		return NULL;
	uncached_taken += size;
	data_cache_hit_invalidate(block, size);
	return UncachedAddr(block);
}

/* ---------- the uncached blocks' reserve

libdragon asserts when one of its uncached blocks cannot be had -- the
chunks rspq and rdpq record into, up to 32 KB -- and the HUD's recording ran
out on Blood Gulch in high detail (its sprites, loaded while it recorded,
took the room it had begun with). A reserve is kept: when the heap has no
room the reserve is given back and the block tried again, and the renderer
takes room for it again at its next frame (n64_render_frame_begin).

From the first HUD recording on a full heap has N64_UNCACHED_RESERVE_LENT of
the reserve until the map's end (n64_uncached_reserve_lend): it pays for the
views' recordings, then made in small pieces (n64_hud.c's recording_room), so
that the models keep the room they had. The 32 KB left hold the two chunks a
recording may still ask for when the heap has no piece for them, 16 KB and 8
KB (n64_hud_recording_limit). */
static void *uncached_reserve;
static int uncached_reserve_spent, uncached_reserve_lent;

static void *heap_uncached_or_reserve(int align, size_t size)
{
	void *block = heap_uncached(align, size);

	if (!block && poison_freed)
	{
		for (int i = 0; i < QUARANTINE; i++)
			quarantine_release(i);
		block = heap_uncached(align, size);
	}
	if (!block && uncached_reserve)
	{
		free(uncached_reserve);
		uncached_reserve = NULL;
		uncached_reserve_spent++;
		block = heap_uncached(align, size);
	}
	return block;
}

/* an uncached block as libdragon's surfaces get it (malloc_uncached_aligned
from the heap; with reserve, the reserve given back if it must be): for the
renderer to make a display's blocks itself (n64_render.c's game_room_trial) */
void *n64_uncached_block(int align, unsigned long size, int reserve)
{
	return reserve ? heap_uncached_or_reserve(align, size) : heap_uncached(align, size);
}

unsigned long n64_uncached_reserve_bytes(void)
{
	return N64_UNCACHED_RESERVE - (uncached_reserve_lent ? N64_UNCACHED_RESERVE_LENT : 0);
}

unsigned long n64_uncached_taken(void)
{
	return uncached_taken;
}

/* the reserve taken (again); the number of times it was spent, so far */
int n64_uncached_reserve_take(void)
{
	if (!uncached_reserve)
		uncached_reserve = malloc(n64_uncached_reserve_bytes());
	return uncached_reserve != NULL;
}

/* (n64_hud.c's recording_room) the reserve's end given to the heap, until the
reserve is released (a block made smaller stays where it is) */
void n64_uncached_reserve_lend(void)
{
	if (uncached_reserve_lent)
		return;
	uncached_reserve_lent = 1;
	if (uncached_reserve)
		uncached_reserve = (realloc)(uncached_reserve, n64_uncached_reserve_bytes());
}

/* the reserve made again where the heap has room now (the end of a game:
taken again during it, it stayed wherever the heap had room then) */
void n64_uncached_reserve_settle(void)
{
	n64_uncached_reserve_release();
	n64_uncached_reserve_take();
}

void n64_uncached_reserve_release(void)
{
	free(uncached_reserve);
	uncached_reserve = NULL;
	uncached_reserve_lent = 0;
}

int n64_uncached_reserve_missing(void)
{
	return !uncached_reserve;
}

int n64_uncached_reserve_spent(void)
{
	return uncached_reserve_spent;
}

/* ---------- display buffers in the map's home

The map's image has a home of its own (n64_game.c's n64_map_home_reserve,
at boot, the size of the largest map) in which nothing else is made, so
that no block left behind by the menu or a game can split the memory an
image wants in one piece. What the image does not use is lent to the
display (n64_render.c): the menu's 640x480 buffers and z-buffer (no map
then), the game's 480i buffers past the image. While a loan is open the
surfaces libdragon makes (surface_alloc: malloc_uncached_aligned, wrapped
by the link) of LENT_SURFACE bytes or more are taken from it in turn;
freeing anything in the home is nothing (the home's memory stays the
home's). */
#define LENT_SURFACE (16 * 1024)

static uint8_t *home_start, *home_end;
static uint8_t *lent, *lent_end;

void n64_display_set_home(void *start, unsigned long size)
{
	home_start = start;
	home_end = home_start + size;
}

/* the 1 MB RDRAM banks size bytes (one at least) from start lie in, a bit
each: the bits from the first bank's to the last one's */
__attribute__((cold, noinline)) unsigned n64_rdram_banks(const void *start, unsigned long size)
{
	uint32_t first = PhysicalAddr(start);

	return (2u << ((first + size - 1) >> 20)) - (1u << (first >> 20));
}

/* the banks of the surfaces made since it was last set to 0 (each one
libdragon makes -- a display's buffers -- by malloc_uncached_aligned,
wrapped below, whatever room it came from) */
unsigned n64_surface_banks;

/* whether a block lies in the maps' home */
__attribute__((cold)) int n64_display_home_has(const void *block)
{
	const uint8_t *cached = CachedAddr(block);

	return home_start && cached >= home_start && cached < home_end;
}

void n64_display_lend(void *start, unsigned long size)
{
	lent = size ? start : NULL;
	lent_end = lent ? lent + size : NULL;
}

/* The display's room (n64_render.c's game_room): heap blocks the renderer
holds when it makes the game's 320x240 display again. While they are lent,
the surfaces libdragon makes are taken from them in turn, each from the
first block it still fits in. (A loan of its own: the maps' home is one
region that maps take back and is never freed; these are heap blocks.) A
block that is exactly one surface is freed when libdragon frees that
surface, as its own would be; freeing any other is nothing, and the renderer
frees those blocks once the display has closed. */
#define ROOM_BLOCKS 4

static void **room_owner;
static uint8_t *room_starts[ROOM_BLOCKS], *room_ends[ROOM_BLOCKS], *room_next;
static char room_whole[ROOM_BLOCKS];
static int room_count, room_lent = -1;

void n64_display_set_room(void **starts, const unsigned long *sizes, const char *whole, int count)
{
	room_owner = starts;
	room_count = count < ROOM_BLOCKS ? count : ROOM_BLOCKS;
	for (int i = 0; i < room_count; i++)
	{
		room_starts[i] = starts[i];
		room_ends[i] = room_starts[i] + sizes[i];
		room_whole[i] = whole[i];
	}
	room_lent = -1;
}

void n64_display_lend_room(int on)
{
	room_lent = on && room_count ? 0 : -1;
	room_next = room_lent == 0 ? room_starts[0] : NULL;
}

/* a surface of size bytes at a multiple of align (64 at least) cut from a
loan, at *next before end: NULL if it does not fit */
static void *lent_surface(uint8_t **next, uint8_t *end, int align, size_t size)
{
	uintptr_t alignment = align < 64 ? 64 : (uintptr_t)align;
	uint8_t *block = (uint8_t *)(((uintptr_t)*next + alignment - 1) & ~(alignment - 1));
	size_t rounded = (size + 15) & ~(size_t)15;

	if (block + rounded > end)
		return NULL;
	*next = block + rounded;
	data_cache_hit_invalidate(block, rounded);
	return UncachedAddr(block);
}

static __attribute__((cold, noinline)) void *surface_made(void *surface, size_t size)
{
	if (surface)
		n64_surface_banks |= n64_rdram_banks(surface, size);
	return surface;
}

static __attribute__((cold, noinline)) void *surface_block(int align, size_t size)
{
	void *surface;

	if (lent && size >= LENT_SURFACE && (surface = lent_surface(&lent, lent_end, align, size)))
		return surface;
	while (room_lent >= 0 && room_lent < room_count && size >= LENT_SURFACE)
	{
		if ((surface = lent_surface(&room_next, room_ends[room_lent], align, size)))
			return surface;
		if (++room_lent < room_count)
			room_next = room_starts[room_lent];
	}
	return heap_uncached_or_reserve(align, size);
}

void *__wrap_malloc_uncached_aligned(int align, size_t size)
{
	return surface_made(surface_block(align, size), size);
}

void *__wrap_malloc_uncached(size_t size)
{
	if (size <= SMALL_UNCACHED)
	{
		disable_interrupts();
		for (int i = 0; i < SMALL_UNCACHED_COUNT; i++)
		{
			if (!small_uncached_used[i])
			{
				small_uncached_used[i] = 1;
				enable_interrupts();
				/* (none of it in the data cache, as libdragon's: only ever
				used through the uncached address) */
				data_cache_hit_invalidate(small_uncached[i], SMALL_UNCACHED);
				return UncachedAddr(small_uncached[i]);
			}
		}
		enable_interrupts();
	}
	return heap_uncached_or_reserve(16, size);
}

void __wrap_free_uncached(void *buffer)
{
	uint8_t *cached = CachedAddr(buffer);

	if (cached >= small_uncached[0] && cached < small_uncached[0] + sizeof(small_uncached))
	{
		small_uncached_used[(cached - small_uncached[0]) / SMALL_UNCACHED] = 0;
		return;
	}
	/* (a display buffer lent from the map's home: nothing; from the
	display's room: nothing, but a block that is exactly this surface is
	freed here, as libdragon's own would be) */
	if (home_start && cached >= home_start && cached < home_end)
		return;
	for (int i = 0; i < room_count; i++)
		if (room_starts[i] && cached >= room_starts[i] && cached < room_ends[i])
		{
			if (!room_whole[i] || cached != room_starts[i])
				return;
			room_starts[i] = NULL;
			room_owner[i] = NULL;
			break;
		}
	if (poison_freed)
	{
		uint32_t *word = (uint32_t *)UncachedAddr(cached);
		/* (whole 16-byte lines: heap_uncached's blocks are; the usable size's
		last word is the next chunk's header word, in that chunk's cache line,
		and its write-backs change it) */
		size_t count = (malloc_usable_size(cached) & ~(size_t)15) / 4;

		for (size_t i = 0; i < count; i++)
			word[i] = FREED_POISON;
		if (count * 4 <= QUARANTINE_LARGEST)
		{
			quarantine_release(quarantine_next);
			quarantine[quarantine_next].words = word;
			quarantine[quarantine_next].count = count;
			quarantine_next = (quarantine_next + 1) % QUARANTINE;
			return;
		}
	}
	free(cached);
}

/* ---------- room for libdragon's RSP crash screen

libdragon's RSP crash screen (__rsp_crash: the CPU waited too long for the
RSP or the RDP -- display_get's frame buffer, rspq_wait -- or an RSP assert)
makes a display of its own, console_init's two 640x240 buffers (600 KB),
when the game has all the memory: the model cache fills the heap and the
display's buffers are lent from the map's home. On the user's console
(2026-10-15) it stopped at "Out of memory" in display_init instead of
showing the crash. The link wraps console_init (port.json's ldflags; the
game never calls it, only the crash screen does): the map's whole home is
lent to the display -- the game is over by then -- and the uncached reserve
given back, before libdragon's console_init. */
void __real_console_init(void);
void __wrap_console_init(void) __attribute__((used));

void __wrap_console_init(void)
{
	if (home_start)
		n64_display_lend(home_start, (unsigned long)(home_end - home_start));
	n64_uncached_reserve_release();
	__real_console_init();
}

/* ---------- after rspq_wait

rspq_wait's fence is a SYNC_FULL, and it returns once the RSP has passed it
-- maybe before the CPU has taken the SYNC_FULL's interrupt, the moment the
next block's buffer switch may let the RDP go on safely. The link wraps it
(port.json's ldflags) to hold the RSP there (n64_render_wait_sync_full) */
void __real_rspq_wait(void);
void __wrap_rspq_wait(void) __attribute__((used));

void __wrap_rspq_wait(void)
{
	__real_rspq_wait();
	n64_render_wait_sync_full();
}

/* Halo's deepest calls (physics and damage under the game tick) need more than
the 64 KB libdragon keeps for main's stack at the top of RAM once an
interrupt and the crash page stand on them, and the heap grows up to it. The
game runs on main's stack made deeper: the heap's top is lowered by
GAME_STACK_EXTRA (libdragon's sbrk_top, the call its display makes for the Z
buffer), right under those 64 KB, so the stack goes on down into it -- 80 KB
of stack for 16 KB of heap (a stack of its own from the heap, as before, cost
all of it and left libdragon's 64 KB idle). Filled with a pattern so that its
deepest use can be reported (n64_stack_used).

The size comes from a count over the compiled programs: every function's frame,
every call, those through pointers too (the tables of the objects, the game
types and the effects, the modules). The deepest chain is 47.5 to 48.3 KB in
the multiplayer, online, PC Expansion and campaign programs and 51.3 KB in
those for maps on a card and of Custom Edition. Two chains are that deep: a
vehicle hurts a seated unit to death (vehicle_update, physics_update,
physics_compute_unit_collisions, object_cause_damage, unit_died,
unit_exit_seat_end, biped_fix_position, down a level's tree of planes, 256
bytes a step: 81 steps in Halo's own maps, 93 in the Custom Edition maps looked
at), and the aim of a shot (weapon_trigger_fire, aim_assist,
collision_test_vector, the poses of an object and of those it is attached to).
An interrupt or the CPU's crash page on top takes up to 8.2 KB. Of the 76 KB in
use (GAME_STACK_PLACE) that leaves 16 KB or more. (The RSP's crash page is 16
KB deep, but it opens where the program waits for the RSP: 64 KB with what is
above it.) The Custom Edition cartridge has 16 KB more, because its maps are
not ours and a tree can be deeper, and the campaign keeps the size it had:
there an explosion can set off the next one, 1.9 KB for each, which the count
does not hold.

It counts on this: no list of collision features (43 KB) stands on the stack
(collision_features.h). With such lists the deepest chain was 93 to 100 KB, of
a stack of 112 KB. */
#if defined(HALO_N64_CAMPAIGN)
#define GAME_STACK_SIZE (112 * 1024)
#elif defined(HALO_N64_CUSTOM_MAPS)
#define GAME_STACK_SIZE (96 * 1024)
#else
#define GAME_STACK_SIZE (80 * 1024)
#endif
#define GAME_STACK_EXTRA (GAME_STACK_SIZE - 64 * 1024)
#define GAME_STACK_FILL 0xA5A5A5A5u
/* The stack's start, modulo 8 KB: the data cache is direct-mapped and holds 8
KB, so this decides which data the frames of a game's calls push out. Fixed
here, it no longer follows from the size of main's frame. Chosen together
with the heap's start (halo64.ld, HEAP_PLACE). Up to 8 KB of the stack stay
unused above it. */
#define GAME_STACK_PLACE 0x1320

void *sbrk_top(int incr);

/* (the size: up to the place where the game's first call begins) */
static uint32_t *game_stack;
static unsigned long game_stack_size = GAME_STACK_SIZE;

__asm__(
	".text\n"
	".align 3\n"
	".globl n64_call_on_stack\n"
	".type n64_call_on_stack, @function\n"
	".set push\n"
	".set noreorder\n"
	"n64_call_on_stack:\n"
	"	addiu $sp, $sp, -16\n"
	"	sd $ra, 8($sp)\n"
	"	sd $s0, 0($sp)\n"
	"	move $s0, $sp\n"
	"	jalr $a0\n"
	"	move $sp, $a1\n"
	"	move $sp, $s0\n"
	"	ld $s0, 0($sp)\n"
	"	ld $ra, 8($sp)\n"
	"	jr $ra\n"
	"	addiu $sp, $sp, 16\n"
	".set pop\n"
	".size n64_call_on_stack, .-n64_call_on_stack\n");

/* calls function with the stack pointer at top */
void n64_call_on_stack(void (*function)(void), void *top);

unsigned long n64_stack_used(void)
{
	unsigned long words = game_stack_size / 4, i;

	if (!game_stack)
		return 0;
	for (i = 0; i < words && game_stack[i] == GAME_STACK_FILL; i++)
		;
	return (words - i) * 4;
}

/* The stack's last 4 KB still hold their pattern? Eight words, 512 bytes
apart, after each step of the game and before a map is loaded. Under them is
the heap: a stack that came this far may have written over what lies there, so
the game does not go on. (Not seen: a frame that has written none of the eight,
and what a deep call breaks before the next look, in the menu or a load too) */
void n64_stack_check(void)
{
	for (int i = 0; game_stack && i < 8; i++)
	{
		if (game_stack[i * 128] != GAME_STACK_FILL)
			n64_fatal("the game's stack was too small (n64_main.c, GAME_STACK_SIZE)");
	}
}

static void game_main(void)
{
	halo_shell_main();
	debugf("halo-n64: the game returned\n");
	for (;;)
		;
}

int main(void)
{
	debug_init_isviewer();
	/* (libdragon's own limit: is_memory_expanded) */
	if (get_memory_size() < 0x7C0000)
		n64_expansion_pak_page();
	/* USB debug writes to cartridge SDRAM. This content build has no reserved
	USB scratch region; keep it offline until a bounded transport owns one. */
	n64_exceptions_install();
	n64_romfs_start();
	if (n64_debug_flag("debug_dirty_memory"))
		dirty_memory();
	poison_freed = n64_debug_flag("debug_poison_free");
#ifdef HALO_N64_MAP_PACKS
	/* (before the maps' home is measured, and before anything stays on the
	heap) */
	n64_pack_start();
#endif
	joypad_init();
	debugf("halo-n64: %d KB of RAM\n", (int)(get_memory_size() / 1024));
	/* what the game keeps from its first map on, made now, at the heap's
	bottom: made with the first map they sat above its image, and a later,
	bigger map (Sidewinder's 2.8 MB) found no room in one piece */
	n64_animation_reserve();
	n64_hud_reserve();
	n64_particles_reserve();
	/* the sound's buffers and mixer, made once: made with the title's
	music, after the menu's 640x480 buffers, they were left in the middle of
	the memory the first map's image wanted in one piece (Sidewinder's,
	Blood Gulch's) */
	/* (SOUND QUALITY's rate from the settings record, read now) */
	n64_sound_set_crunchy(n64_menu_sound_crunchy());
	n64_sound_initialize();
	n64_sound_reserve();
	/* newlib's float printing and parsing (dtoa) keeps its big numbers on
	lists of its own for good, made the first time a float is printed (a
	log line, the HUD): made now, a few sizes of them, at the heap's bottom
	(a "debug_heap_dump" cycle found them between games) */
	{
		char text[96];
		/* (parsing, strtod, only in the test programs: their flags read
		numbers with sscanf. A release program parses no float, and its
		strtod would keep newlib's float parsing, about 11 KB, in memory: it
		prints one of the floats above again) */
#ifdef N64_STRIP_TEST_FLAGS
		volatile double parsed = 1234567.875;
#else
		volatile double parsed = strtod("12345.678901", NULL) + strtod("0.000012345", NULL);
#endif

		snprintf(text, sizeof(text), "%f %e %g %f %.3f", 1.5, 1234567.875, 0.000125, 3.0e15, (double)parsed);
		debugf("halo-n64: floats %s\n", text);
	}
	/* libdragon's EEPROM cache (512 bytes, made the first time the EEPROM is
	used: the menu's settings) made now too */
	if (eeprom_present() != EEPROM_NONE)
	{
		uint8_t byte;

		eeprom_read_bytes(&byte, 0, 1);
	}
	/* the maps' images' home, from the heap's bottom (n64_game.c) */
	n64_map_home_reserve();
	n64_uncached_reserve_take();
	{
		/* an "autotest" file on the cartridge: scripted controllers
		(xdk_input.c) for unattended test runs */
		extern int n64_test_input;

		if (n64_debug_flag("autotest"))
		{
			n64_test_input = 1;
			debugf("halo-n64: test mode, scripted controllers\n");
		}
	}
	n64_profile_start();
	{
		/* main's stack (the top 64 KB of RAM) with the heap's top lowered
		under it: one stack, the game on it from here */
		uint8_t *extra = sbrk_top(GAME_STACK_EXTRA);
		uint8_t *top = (uint8_t *)KSEG0_START_ADDR + get_memory_size();
		uint8_t *here = (uint8_t *)__builtin_frame_address(0);

		if (extra != (uint8_t *)-1 && extra + GAME_STACK_EXTRA == top - 64 * 1024 && here > top - 64 * 1024 &&
			here <= top)
		{
			/* (its place, a little under this frame) */
			uint8_t *start = (uint8_t *)((((unsigned long)here - 1024 - GAME_STACK_PLACE) & ~0x1FFFUL) + GAME_STACK_PLACE);

			game_stack = (uint32_t *)extra;
			game_stack_size = (unsigned long)(start - extra);
			for (unsigned long i = 0; i < game_stack_size / 4; i++)
				game_stack[i] = GAME_STACK_FILL;
			debugf("halo-n64: the game's stack is main's, %lu KB deep\n", game_stack_size / 1024);
			n64_call_on_stack(game_main, start);
			return 0;
		}
		if (extra != (uint8_t *)-1)
			sbrk_top(-GAME_STACK_EXTRA);
	}
	/* (as it was: a stack of the game's own from the heap) */
	game_stack = memalign(16, GAME_STACK_SIZE);
	if (!game_stack)
	{
		game_main();
		return 0;
	}
	/* the top, less the argument area the ABI lets a callee use */
	game_stack_size = GAME_STACK_SIZE - 64;
	for (unsigned long i = 0; i < game_stack_size / 4; i++)
		game_stack[i] = GAME_STACK_FILL;
	n64_call_on_stack(game_main, (uint8_t *)game_stack + game_stack_size);
	return 0;
}
