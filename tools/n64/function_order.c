/* The offline half of tools/n64/function_order.py, which compiles and runs it: which place in the VR4300's instruction
cache suits each function best.

The cache is direct mapped: 16 KB, 512 lines of 32 bytes. Two functions a frame calls in turn, a multiple of 16 KB
apart, push each other out at every call, 48 cycles a line.

1. replay(): runs the program on this computer from a snapshot (the registers and the 8 MB of an emulator stopped at a
   frame's start) for some frames, and records which line of which function runs, in order. An interpreter of the
   VR4300 with what the game needs around it: the cartridge's DMA, read from the ROM file, and its interrupt; the RSP,
   the RDP and the video answer "done" and draw nothing.
2. search(): moves the functions in the cache, one at a time, and counts the misses of the recorded lines (simulated
   annealing). The misses of a line of the cache depend on the functions' lines that share it alone, so a move counts
   only the lines it touches again.

	function_order <pieces> <result> <search seconds> <frames> <ROM> <symbols> <snapshot> ...
pieces: "<address> <size> <movable 0|1>" a line, hexadecimal, in the order of the addresses
symbols: "<name> <address>" a line
result: "<address of the piece> <its place in the cache, bytes> <its size> <lines entered>" a line, of the pieces that ran
The last line on stdout: "RESULT <ms a frame with today's places> <ms a frame with the result's>". */
#include <math.h>
#include <setjmp.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
typedef int8_t s8;
typedef int16_t s16;
typedef int32_t s32;
typedef int64_t s64;

enum
{
	RAM_SIZE = 8 << 20,
	LINE = 32,          /* bytes a line of the instruction cache */
	SETS = 512,         /* lines the cache holds */
	MISS_CYCLES = 48,
	LINE_BITS = 13,     /* an id: piece << LINE_BITS | line of the piece */
	SNAPSHOT_WORDS = 72 /* 64-bit words before the RAM: r0-r31, status, lo, hi, badvaddr, cause, pc, f0-f31, fcsr, MI mask */
};
#define CPU_HZ 93750000.0

static void fail(const char *what, const char *which)
{
	fprintf(stderr, "function_order: %s %s\n", what, which);
	exit(1);
}

static void *room(void *old, size_t size)
{
	void *memory = realloc(old, size ? size : 1);

	if (!memory)
		fail("no memory", "");
	return memory;
}

/* ---------- the program's pieces (a function each) and what ran of them */

typedef struct
{
	u32 address, size;
	int movable;
	int place;     /* its first line's place in the cache */
	int lines;
	u32 *count;    /* a line: how many times the program came to it */
	u32 **times;   /* and when */
	u64 entered;
} piece;

static piece *pieces;
static int piece_count;
static int *piece_at; /* a word of RAM: its piece, or -1 */

/* the lines in the order the program came to them */
static u32 *visits;
static size_t visit_count, visit_room;

static void visit(u32 address)
{
	int index = piece_at[address / 4];
	piece *p;
	u32 base, id;

	if (index < 0)
		return;
	p = &pieces[index];
	base = p->movable ? p->address : p->address & ~(u32)(LINE - 1);
	id = (u32)index << LINE_BITS | (address - base) / LINE;
	if (visit_count && visits[visit_count - 1] == id)
		return;
	if (visit_count == visit_room)
	{
		visit_room = visit_room ? visit_room * 2 : 1 << 20;
		visits = room(visits, visit_room * sizeof *visits);
	}
	visits[visit_count++] = id;
}

/* ---------- the machine */

static u8 *ram, *rom;
static u32 rom_size;
static u64 r[32], f[32], hi, lo, epc;
static u32 pc, next_pc, fcsr, cause, status, compare;
static int in_delay_slot;
static u64 instructions;
static u32 mi_interrupts, mi_mask;
static u32 pi_ram, pi_cart;
static u64 pi_done; /* the instruction the cartridge's DMA ends at, 0: none runs */
static u8 rsp_memory[8192];

/* addresses of the program's symbols, 0: the program has none of that name */
static u32 display_get, drawing_mask, ready_mask, syncpoints_made, syncpoints_done, pi_state;

/* the replay cannot go on: the snapshot is left out (the RSP and the RDP do not run here: a program that waits for them in
a way replay() does not know ends in its own time-out) */
static jmp_buf unfit;

static void stop(const char *what, u32 value)
{
	printf("%s %08x at pc %08x, ra %08x, after %llu instructions\n", what, value, pc, (u32)r[31],
		(unsigned long long)instructions);
	longjmp(unfit, 1);
}

/* (this computer is little endian, the N64 big endian) */
#define BE16(at) __builtin_bswap16(*(u16 *)(at))
#define BE32(at) __builtin_bswap32(*(u32 *)(at))
#define BE64(at) __builtin_bswap64(*(u64 *)(at))

static u64 bytes_read(const u8 *at, int size)
{
	return size == 1 ? *at : size == 2 ? BE16(at) : size == 4 ? BE32(at) : BE64(at);
}

static void bytes_write(u8 *at, int size, u64 value)
{
	switch (size)
	{
	case 1: *at = (u8)value; break;
	case 2: *(u16 *)at = __builtin_bswap16((u16)value); break;
	case 4: *(u32 *)at = __builtin_bswap32((u32)value); break;
	default: *(u64 *)at = __builtin_bswap64(value);
	}
}

static u32 register_read(u32 address)
{
	switch (address)
	{
	case 0x04040010: return 0x00003001;                    /* the RSP: halted, both of rspq's buffers done */
	case 0x04040014: case 0x04040018: case 0x0404001C: return 0;
	case 0x0410000C: return 0x80;                          /* the RDP: idle, ready for commands */
	case 0x04300000: return 0x02020102;
	case 0x04300008: return mi_interrupts;
	case 0x0430000C: return mi_mask;
	case 0x04400000: return 0x3202;                        /* the video: on (libdragon runs its interrupt itself when it is off) */
	case 0x04400010: return instructions / 5000 % 525 * 2; /* the video's line */
	case 0x0450000C: return 0;                             /* the sound: idle */
	case 0x04600010: return pi_done ? 1 : mi_interrupts & 16 ? 8 : 0;
	case 0x04800018: return 0;
	}
	if (address >= 0x04000000 && address < 0x04002000)
		return BE32(rsp_memory + (address & 0x1FFC));
	if (address >= 0x10000000 && address < 0x10000000 + rom_size)
		return BE32(rom + (address - 0x10000000));
	return 0;
}

static void register_write(u32 address, u32 value)
{
	switch (address)
	{
	case 0x0430000C:
		for (int i = 0; i < 6; i++)
		{
			if (value >> (2 * i) & 1)
				mi_mask &= ~(1u << i);
			if (value >> (2 * i) & 2)
				mi_mask |= 1u << i;
		}
		return;
	case 0x04600000: pi_ram = value & 0xFFFFFE; return;
	case 0x04600004: pi_cart = value; return;
	case 0x04600008: pi_done = instructions + 2000; return;
	case 0x0460000C:
	{
		u32 size = (value & 0xFFFFFF) + 1, from = pi_cart - 0x10000000;

		pi_done = instructions + 2000 + size * 10;
		if (from < rom_size && size > rom_size - from)
			size = rom_size - from;
		if (from < rom_size && pi_ram + size <= RAM_SIZE)
			memcpy(ram + pi_ram, rom + from, size);
		return;
	}
	case 0x04600010: if (value & 2) mi_interrupts &= ~16u; return;
	case 0x04040010: if (value & 8) mi_interrupts &= ~1u; return;
	case 0x04400010: mi_interrupts &= ~8u; return;
	case 0x0450000C: mi_interrupts &= ~4u; return;
	case 0x04300000: if (value & 0x800) mi_interrupts &= ~32u; return;
	case 0x04800018: mi_interrupts &= ~2u; return;
	}
	if (address >= 0x04000000 && address < 0x04002000)
		bytes_write(rsp_memory + (address & 0x1FFC), 4, value);
}

static u32 physical(u32 address, int size)
{
	/* (the low half of a 64-bit uncached address, 0x9000000010000000 and up: libdragon reads the cartridge so) */
	if (address >= 0x04000000 && address < 0x20000000)
		address |= 0xA0000000;
	if (address >> 30 != 2 || address & (size - 1))
		stop("a load or store outside the memory or misaligned:", address);
	return address & 0x1FFFFFFF;
}

static u64 load(u32 address, int size)
{
	u32 at = physical(address, size), word;

	if (at < RAM_SIZE)
		return bytes_read(ram + at, size);
	if (size == 8)
		return (u64)register_read(at) << 32 | register_read(at + 4);
	word = register_read(at & ~3u);
	return size == 4 ? word : size == 2 ? word >> 8 * (2 - (at & 2)) & 0xFFFF : word >> 8 * (3 - (at & 3)) & 0xFF;
}

static void store(u32 address, int size, u64 value)
{
	u32 at = physical(address, size);

	if (at < RAM_SIZE)
		bytes_write(ram + at, size, value);
	else if (size == 8)
	{
		register_write(at, value >> 32);
		register_write(at + 4, (u32)value);
	}
	else
		register_write(at & ~3u, (u32)value << 8 * (4 - size - (at & 3)));
}

static float single(int i) { u32 bits = (u32)f[i]; float value; memcpy(&value, &bits, 4); return value; }
static double real(int i) { double value; memcpy(&value, &f[i], 8); return value; }
static void set_single(int i, float value) { u32 bits; memcpy(&bits, &value, 4); f[i] = bits; }
static void set_real(int i, double value) { memcpy(&f[i], &value, 8); }
static double rounded(double x, int mode) { return mode == 0 ? rint(x) : mode == 1 ? trunc(x) : mode == 2 ? ceil(x) : floor(x); }
static void set_result(int is_double, int i, double value) { if (is_double) set_real(i, value); else set_single(i, (float)value); }

static u32 to_word(double x, int mode)
{
	x = rounded(x, mode);
	return x >= -2147483648.0 && x <= 2147483647.0 ? (u32)(s32)x : 0x7FFFFFFF;
}

static void branch(int taken, u32 target, int likely)
{
	if (taken || !likely)
	{
		if (taken)
			next_pc = target;
		in_delay_slot = 1;
	}
	else /* (a branch likely not taken skips its delay slot) */
	{
		pc = next_pc;
		next_pc = pc + 4;
	}
}

static void interrupt(void)
{
	epc = (s64)(s32)(in_delay_slot ? pc - 4 : pc);
	cause = (cause & ~0x8000007Cu) | (in_delay_slot ? 0x80000000u : 0);
	status |= 2;
	pc = 0x80000180;
	next_pc = pc + 4;
	in_delay_slot = 0;
}

#define WORD(x) ((u64)(s64)(s32)(x))
#define RS r[op >> 21 & 31]
#define RT r[op >> 16 & 31]
#define RD r[op >> 11 & 31]
#define SHIFT (op >> 6 & 31)
#define IMMEDIATE ((s64)(s16)op)
#define TARGET (here + 4 + ((u32)(s32)(s16)op << 2))
#define ADDRESS ((u32)(RS + IMMEDIATE))

static void float_operation(u32 op, u32 here)
{
	int format = op >> 21 & 31, t = op >> 16 & 31, s = op >> 11 & 31, d = op >> 6 & 31, function = op & 63;
	int is_double = format == 17;
	double a, b;

	switch (format)
	{
	case 0: RT = WORD(f[s]); return;
	case 1: RT = f[s]; return;
	case 2: RT = WORD(s == 31 ? fcsr : 0xA00); return;
	case 4: f[s] = (f[s] & 0xFFFFFFFF00000000) | (u32)RT; return;
	case 5: f[s] = RT; return;
	case 6: if (s == 31) fcsr = (u32)RT; return;
	case 8: branch((fcsr >> 23 & 1) == (u32)(t & 1), TARGET, t >> 1 & 1); return;
	case 20: case 21:
		if (function != 32 && function != 33)
			break;
		if (function == 32)
			set_single(d, format == 20 ? (float)(s32)f[s] : (float)(s64)f[s]);
		else
			set_real(d, format == 20 ? (double)(s32)f[s] : (double)(s64)f[s]);
		return;
	case 16: case 17:
		a = is_double ? real(s) : single(s);
		b = is_double ? real(t) : single(t);
		if (function >= 48)
		{
			int unordered = isnan(a) || isnan(b);
			int holds = ((function & 1) && unordered) || ((function & 2) && a == b) || ((function & 4) && a < b);

			fcsr = (fcsr & ~(1u << 23)) | (u32)holds << 23;
			return;
		}
		switch (function)
		{
		/* (a single's result is rounded once, from its operands: in float arithmetic) */
		case 0: if (is_double) set_real(d, a + b); else set_single(d, (float)a + (float)b); return;
		case 1: if (is_double) set_real(d, a - b); else set_single(d, (float)a - (float)b); return;
		case 2: if (is_double) set_real(d, a * b); else set_single(d, (float)a * (float)b); return;
		case 3: if (is_double) set_real(d, a / b); else set_single(d, (float)a / (float)b); return;
		case 4: if (is_double) set_real(d, sqrt(a)); else set_single(d, sqrtf((float)a)); return;
		case 5: set_result(is_double, d, fabs(a)); return;
		case 6: f[d] = f[s]; return;
		case 7: set_result(is_double, d, -a); return;
		case 8: case 9: case 10: case 11: f[d] = (u64)(s64)rounded(a, function & 3); return;
		case 12: case 13: case 14: case 15: f[d] = to_word(a, function & 3); return;
		case 32: set_single(d, (float)a); return;
		case 33: set_real(d, a); return;
		case 36: f[d] = to_word(a, fcsr & 3); return;
		case 37: f[d] = (u64)(s64)rounded(a, fcsr & 3); return;
		}
	}
	stop("an unknown float instruction", op);
}

static void special(u32 op, u32 here)
{
	switch (op & 63)
	{
	case 0: RD = WORD((u32)RT << SHIFT); break;
	case 2: RD = WORD((u32)RT >> SHIFT); break;
	case 3: RD = WORD((s64)RT >> SHIFT); break;
	case 4: RD = WORD((u32)RT << (RS & 31)); break;
	case 6: RD = WORD((u32)RT >> (RS & 31)); break;
	case 7: RD = WORD((s64)RT >> (RS & 31)); break;
	case 8: next_pc = (u32)RS; in_delay_slot = 1; break;
	case 9: { u32 target = (u32)RS; RD = WORD(here + 8); next_pc = target; in_delay_slot = 1; break; }
	case 15: break;
	case 16: RD = hi; break;
	case 17: hi = RS; break;
	case 18: RD = lo; break;
	case 19: lo = RS; break;
	case 20: RD = RT << (RS & 63); break;
	case 22: RD = RT >> (RS & 63); break;
	case 23: RD = (u64)((s64)RT >> (RS & 63)); break;
	case 24: { s64 x = (s64)(s32)RS * (s32)RT; lo = WORD(x); hi = WORD(x >> 32); break; }
	case 25: { u64 x = (u64)(u32)RS * (u32)RT; lo = WORD(x); hi = WORD(x >> 32); break; }
	case 26:
	{
		s64 a = (s32)RS, b = (s32)RT;

		lo = b ? WORD(a / b) : a < 0 ? 1 : ~(u64)0;
		hi = b ? WORD(a % b) : WORD(a);
		break;
	}
	case 27:
	{
		u32 a = (u32)RS, b = (u32)RT;

		lo = b ? WORD(a / b) : ~(u64)0;
		hi = b ? WORD(a % b) : WORD(a);
		break;
	}
	case 28: { __int128 x = (__int128)(s64)RS * (s64)RT; lo = (u64)x; hi = (u64)(x >> 64); break; }
	case 29: { unsigned __int128 x = (unsigned __int128)RS * RT; lo = (u64)x; hi = (u64)(x >> 64); break; }
	case 30: { s64 a = RS, b = RT; if (b && b != -1) { lo = a / b; hi = a % b; } else if (b) { lo = 0 - (u64)a; hi = 0; } break; }
	case 31: { u64 a = RS, b = RT; if (b) { lo = a / b; hi = a % b; } break; }
	case 32: case 33: RD = WORD(RS + RT); break;
	case 34: case 35: RD = WORD(RS - RT); break;
	case 36: RD = RS & RT; break;
	case 37: RD = RS | RT; break;
	case 38: RD = RS ^ RT; break;
	case 39: RD = ~(RS | RT); break;
	case 42: RD = (s64)RS < (s64)RT; break;
	case 43: RD = RS < RT; break;
	case 44: case 45: RD = RS + RT; break;
	case 46: case 47: RD = RS - RT; break;
	case 48: if ((s64)RS >= (s64)RT) stop("a trap", op); break;
	case 49: if (RS >= RT) stop("a trap", op); break;
	case 50: if ((s64)RS < (s64)RT) stop("a trap", op); break;
	case 51: if (RS < RT) stop("a trap", op); break;
	case 52: if (RS == RT) stop("a trap", op); break;
	case 54: if (RS != RT) stop("a trap", op); break;
	case 56: RD = RT << SHIFT; break;
	case 58: RD = RT >> SHIFT; break;
	case 59: RD = (u64)((s64)RT >> SHIFT); break;
	case 60: RD = RT << (SHIFT + 32); break;
	case 62: RD = RT >> (SHIFT + 32); break;
	case 63: RD = (u64)((s64)RT >> (SHIFT + 32)); break;
	default: stop("an unknown instruction", op);
	}
}

static void register_immediate(u32 op, u32 here)
{
	int kind = op >> 16 & 31;
	s64 a = (s64)RS;

	if (kind & 12) /* traps: the game's have never fired in a frame that was drawn */
		return;
	if (kind & 16)
		r[31] = WORD(here + 8);
	branch(kind & 1 ? a >= 0 : a < 0, TARGET, kind >> 1 & 1);
}

static void system_operation(u32 op)
{
	int kind = op >> 21 & 31, d = op >> 11 & 31;

	if (kind == 0 || kind == 1)
		switch (d)
		{
		/* (the counter, half the CPU's clock: a frame takes 1.7 to 1.8 cycles an instruction on the N64, the caches' misses
		included. The game counts its ticks by it: a faster clock here would show it more frames without a tick) */
		case 9: RT = WORD((u32)(instructions * 7 / 8)); break;
		case 11: RT = WORD(compare); break;
		case 12: RT = WORD(status); break;
		case 13: RT = WORD(cause); break;
		case 14: RT = epc; break;
		case 15: RT = 0xB22; break;
		default: RT = 0;
		}
	else if (kind == 4 || kind == 5)
		switch (d)
		{
		case 11: compare = (u32)RT; cause &= ~0x8000u; break;
		case 12: status = (u32)RT; break;
		case 13: cause = (cause & ~0x300u) | ((u32)RT & 0x300); break;
		case 14: epc = RT; break;
		}
	else if ((op & 63) == 0x18) /* eret */
	{
		status &= ~2u;
		pc = (u32)epc;
		next_pc = pc + 4;
	}
}

/* the loads and stores of a part of a word (left, right) */
static void unaligned(u32 op)
{
	u32 address = ADDRESS, word;
	int k4 = address & 3, k8 = address & 7;
	u64 x;

	switch (op >> 26)
	{
	case 26: x = load(address & ~7u, 8); RT = k8 ? x << 8 * k8 | (RT & ~(u64)0 >> (64 - 8 * k8)) : x; break;
	case 27: x = load(address & ~7u, 8); RT = k8 == 7 ? x : x >> 8 * (7 - k8) | (RT & ~(u64)0 << 8 * (k8 + 1)); break;
	case 34: word = (u32)load(address & ~3u, 4); RT = WORD(k4 ? word << 8 * k4 | ((u32)RT & ~0u >> (32 - 8 * k4)) : word); break;
	case 38: word = (u32)load(address & ~3u, 4); RT = WORD(k4 == 3 ? word : word >> 8 * (3 - k4) | ((u32)RT & ~0u << 8 * (k4 + 1))); break;
	case 42: word = (u32)load(address & ~3u, 4); store(address & ~3u, 4, k4 ? (word & ~0u << (32 - 8 * k4)) | (u32)RT >> 8 * k4 : (u32)RT); break;
	case 46: word = (u32)load(address & ~3u, 4); store(address & ~3u, 4, k4 == 3 ? (u32)RT : (word & ~0u >> 8 * (k4 + 1)) | (u32)RT << 8 * (3 - k4)); break;
	case 44: x = load(address & ~7u, 8); store(address & ~7u, 8, k8 ? (x & ~(u64)0 << (64 - 8 * k8)) | RT >> 8 * k8 : RT); break;
	case 45: x = load(address & ~7u, 8); store(address & ~7u, 8, k8 == 7 ? RT : (x & ~(u64)0 >> 8 * (k8 + 1)) | RT << 8 * (7 - k8)); break;
	}
}

static void execute(u32 op, u32 here)
{
	switch (op >> 26)
	{
	case 0: special(op, here); break;
	case 1: register_immediate(op, here); break;
	case 3: r[31] = WORD(here + 8); /* fallthrough */
	case 2: next_pc = ((here + 4) & 0xF0000000) | (op & 0x3FFFFFF) << 2; in_delay_slot = 1; break;
	case 4: case 20: branch(RS == RT, TARGET, op >> 26 == 20); break;
	case 5: case 21: branch(RS != RT, TARGET, op >> 26 == 21); break;
	case 6: case 22: branch((s64)RS <= 0, TARGET, op >> 26 == 22); break;
	case 7: case 23: branch((s64)RS > 0, TARGET, op >> 26 == 23); break;
	case 8: case 9: RT = WORD(RS + IMMEDIATE); break;
	case 10: RT = (s64)RS < IMMEDIATE; break;
	case 11: RT = RS < (u64)IMMEDIATE; break;
	case 12: RT = RS & (u16)op; break;
	case 13: RT = RS | (u16)op; break;
	case 14: RT = RS ^ (u16)op; break;
	case 15: RT = WORD((u32)op << 16); break;
	case 16: system_operation(op); break;
	case 17: float_operation(op, here); break;
	case 24: case 25: RT = RS + IMMEDIATE; break;
	case 32: RT = (u64)(s64)(s8)load(ADDRESS, 1); break;
	case 33: RT = (u64)(s64)(s16)load(ADDRESS, 2); break;
	case 35: case 48: RT = WORD(load(ADDRESS, 4)); break;
	case 36: RT = load(ADDRESS, 1); break;
	case 37: RT = load(ADDRESS, 2); break;
	case 39: RT = load(ADDRESS, 4); break;
	case 52: case 55: RT = load(ADDRESS, 8); break;
	case 40: store(ADDRESS, 1, RT); break;
	case 41: store(ADDRESS, 2, RT); break;
	case 43: store(ADDRESS, 4, RT); break;
	case 63: store(ADDRESS, 8, RT); break;
	case 56: store(ADDRESS, 4, RT); RT = 1; break;
	case 60: store(ADDRESS, 8, RT); RT = 1; break;
	case 26: case 27: case 34: case 38: case 42: case 44: case 45: case 46: unaligned(op); break;
	case 47: break; /* the caches' own instruction */
	case 49: { int t = op >> 16 & 31; f[t] = (f[t] & 0xFFFFFFFF00000000) | load(ADDRESS, 4); break; }
	case 53: f[op >> 16 & 31] = load(ADDRESS, 8); break;
	case 57: store(ADDRESS, 4, f[op >> 16 & 31]); break;
	case 61: store(ADDRESS, 8, f[op >> 16 & 31]); break;
	default: stop("an unknown instruction", op);
	}
	r[0] = 0;
}

/* runs a snapshot's program for that many frames (the rest of the frame it was taken in is not counted) */
static void replay(const char *path, int frames)
{
	static u64 words[SNAPSHOT_WORDS];
	FILE *file = fopen(path, "rb");
	int seen = 0;
	u64 limit = (u64)(frames + 1) * 60000000;

	if (!file || fread(words, 8, SNAPSHOT_WORDS, file) != SNAPSHOT_WORDS || fread(ram, 1, RAM_SIZE, file) != RAM_SIZE)
		fail("cannot read the snapshot", path);
	fclose(file);
	for (int i = 0; i < SNAPSHOT_WORDS; i++)
		words[i] = __builtin_bswap64(words[i]);
	memcpy(r, words, sizeof r);
	memcpy(f, words + 38, sizeof f);
	status = (u32)words[32];
	lo = words[33];
	hi = words[34];
	cause = (u32)words[36];
	pc = (u32)words[37];
	next_pc = pc + 4;
	fcsr = (u32)words[70];
	mi_mask = (u32)words[71];
	mi_interrupts = 0;
	instructions = 0;
	in_delay_slot = 0;
	pi_done = pi_state && BE32(ram + pi_state) ? 1000 : 0; /* (a transfer under way in the snapshot ends now) */
	while (1)
	{
		u32 here, op;

		if (!in_delay_slot)
		{
			/* (a frame: from one display_get to the next) */
			if (pc == display_get && instructions && ++seen > frames)
				return;
			/* (the RSP is always done, and a frame buffer always free: no wait is counted as work) */
			if (syncpoints_made && !(instructions & 1023))
				*(u32 *)(ram + syncpoints_done) = *(u32 *)(ram + syncpoints_made);
			if (pc == display_get && drawing_mask && ready_mask)
				*(u32 *)(ram + drawing_mask) = *(u32 *)(ram + ready_mask) = 0;
			if (pi_done && instructions >= pi_done)
			{
				pi_done = 0;
				mi_interrupts |= 16;
			}
			if (!(mi_interrupts & mi_mask))
				cause &= ~0x400u;
			else if ((status & 0x401) == 0x401 && !(status & 6))
			{
				cause |= 0x400;
				interrupt();
			}
		}
		if (pc >> 30 != 2 || (pc & 0x1FFFFFFF) >= RAM_SIZE || pc & 3)
			stop("the program left the memory:", pc);
		if (++instructions > limit)
			stop("no frame ends: is this the build the snapshot was taken of?", 0);
		here = pc;
		op = BE32(ram + (here & 0x1FFFFFFF));
		if (seen)
			visit(here & 0x1FFFFFFF);
		in_delay_slot = 0;
		pc = next_pc;
		next_pc = pc + 4;
		execute(op, here);
	}
}

/* the same; 0: the snapshot does not serve, nothing of it is kept */
static int replayed(const char *path, int frames)
{
	static size_t start;

	start = visit_count;
	printf("%s: ", path);
	if (setjmp(unfit))
	{
		visit_count = start;
		printf("%s: left out\n", path);
	}
	else
	{
		replay(path, frames);
		printf("%d frames, %llu instructions, %llu lines entered\n", frames, (unsigned long long)instructions,
			(unsigned long long)(visit_count - start));
	}
	fflush(stdout);
	return visit_count > start;
}

/* ---------- the search */

/* a set of the cache: every visit to it, time << 32 | id, in the order of the times */
typedef struct
{
	u64 *events;
	size_t count, room;
	u32 misses;
} cache_set;

static cache_set sets[SETS], moved[SETS];

/* a set's events without a piece's, and with its lines at a new place: the misses */
static u32 set_with(int index, int which, int place, cache_set *out)
{
	const cache_set *from = &sets[index];
	const piece *p = &pieces[which];
	u32 lines[256], at[256], last = ~0u, misses = 0;
	int line_count = 0, first = -1;
	size_t need = from->count, i = 0, n = 0;
	u64 first_event = ~(u64)0;

	for (int line = (index - place) & (SETS - 1); line < p->lines && line_count < 256; line += SETS)
		if (p->count[line])
		{
			lines[line_count] = line;
			at[line_count++] = 0;
			need += p->count[line];
		}
	if (out->room < need + 1)
	{
		out->room = need * 2 + 64;
		out->events = room(out->events, out->room * sizeof *out->events);
	}
	while (1)
	{
		u64 event;

		/* (the piece's next event: of the few of its lines that share a set) */
		if (first < 0)
			for (int k = 0; k < line_count; k++)
				if (at[k] < p->count[lines[k]])
				{
					event = (u64)p->times[lines[k]][at[k]] << 32 | (u32)which << LINE_BITS | lines[k];
					if (event < first_event)
					{
						first_event = event;
						first = k;
					}
				}
		if (i < from->count && from->events[i] < first_event)
		{
			event = from->events[i++];
			if ((u32)event >> LINE_BITS == (u32)which)
				continue;
		}
		else if (first >= 0)
		{
			event = first_event;
			at[first]++;
			first = -1;
			first_event = ~(u64)0;
		}
		else
			break;
		out->events[n++] = event;
		misses += (u32)event != last;
		last = (u32)event;
	}
	out->count = n;
	out->misses = misses;
	return misses;
}

static u64 random_state = 88172645463325252u;

static u32 random_number(void)
{
	random_state ^= random_state << 13;
	random_state ^= random_state >> 7;
	random_state ^= random_state << 17;
	return (u32)(random_state >> 16);
}

/* the visits, sorted into the pieces' lines and the cache's sets; the misses with today's places */
static u64 sort_visits(void)
{
	u64 misses = 0;

	for (int pass = 0; pass < 2; pass++)
	{
		for (size_t t = 0; t < visit_count; t++)
		{
			piece *p = &pieces[visits[t] >> LINE_BITS];
			int line = visits[t] & ((1 << LINE_BITS) - 1);

			if (!p->count)
			{
				p->lines = (p->size + (p->movable ? 0 : p->address % LINE) + LINE - 1) / LINE;
				p->count = memset(room(NULL, p->lines * sizeof *p->count), 0, p->lines * sizeof *p->count);
				p->times = memset(room(NULL, p->lines * sizeof *p->times), 0, p->lines * sizeof *p->times);
				p->place = p->address / LINE % SETS;
			}
			if (pass)
			{
				cache_set *set = &sets[(p->place + line) % SETS];

				if (set->count == set->room)
				{
					set->room = set->room ? set->room * 2 : 256;
					set->events = room(set->events, set->room * sizeof *set->events);
				}
				set->misses += !set->count || (u32)set->events[set->count - 1] != visits[t];
				set->events[set->count++] = (u64)t << 32 | visits[t];
				p->times[line][p->count[line]] = (u32)t;
				p->entered++;
			}
			p->count[line]++;
		}
		for (int i = 0; !pass && i < piece_count; i++)
			for (int line = 0; pieces[i].count && line < pieces[i].lines; line++)
			{
				pieces[i].times[line] = room(NULL, pieces[i].count[line] * sizeof(u32));
				pieces[i].count[line] = 0;
			}
	}
	for (int i = 0; i < SETS; i++)
		misses += sets[i].misses;
	return misses;
}

/* moves the pieces that ran until the time is over; places: the best found. The start's misses -> the best's */
static u64 search(u64 start, double seconds, int *places)
{
	int *ran = room(NULL, piece_count * sizeof *ran), count = 0;
	double *weight = room(NULL, (piece_count + 1) * sizeof *weight), heat = 0;
	u64 now = start, best = start;
	time_t begun = time(NULL);

	weight[0] = 0;
	for (int i = 0; i < piece_count; i++)
	{
		places[i] = pieces[i].place;
		if (pieces[i].count && pieces[i].movable)
		{
			ran[count] = i;
			weight[count + 1] = weight[count] + sqrt((double)pieces[i].entered) + 1;
			count++;
		}
	}
	for (u64 move = 0; count; move++)
	{
		unsigned char touched[SETS] = {0};
		int low = 0, high = count, which, old, new;
		double pick = random_number() / 4294967296.0 * weight[count];
		s64 change = 0;
		piece *p;

		if (!(move & 63))
		{
			double left = 1 - difftime(time(NULL), begun) / (seconds > 0 ? seconds : 1);

			if (seconds <= 0 || left <= 0)
				break;
			heat = start * 0.0008 * left * left;
		}
		while (high - low > 1)
		{
			int middle = (low + high) / 2;

			if (weight[middle] <= pick)
				low = middle;
			else
				high = middle;
		}
		which = ran[low];
		p = &pieces[which];
		old = p->place;
		new = random_number() & 1 ? old + (int)(random_number() % 33) - 16 : (int)random_number();
		new &= SETS - 1;
		if (new == old)
			continue;
		for (int line = 0; line < p->lines; line++)
			if (p->count[line])
				touched[(old + line) % SETS] = touched[(new + line) % SETS] = 1;
		for (int i = 0; i < SETS; i++)
			if (touched[i])
				change += (s64)set_with(i, which, new, &moved[i]) - sets[i].misses;
		if (change > 0 && exp(-(double)change / (heat + 1e-9)) * 4294967296.0 <= random_number())
			continue;
		for (int i = 0; i < SETS; i++)
			if (touched[i])
			{
				cache_set swap = sets[i];

				sets[i] = moved[i];
				moved[i] = swap;
			}
		p->place = new;
		now += change;
		if (now < best)
		{
			best = now;
			for (int i = 0; i < count; i++)
				places[ran[i]] = pieces[ran[i]].place;
		}
	}
	free(ran);
	free(weight);
	return best;
}

/* ---------- the files */

static void read_pieces(const char *path)
{
	FILE *file = fopen(path, "r");
	unsigned address, size, movable, room_for = 0;

	if (!file)
		fail("cannot read", path);
	while (fscanf(file, "%x %x %x", &address, &size, &movable) == 3)
	{
		if ((unsigned)piece_count == room_for)
			pieces = room(pieces, (room_for = room_for ? room_for * 2 : 4096) * sizeof *pieces);
		pieces[piece_count++] = (piece){.address = address & 0x1FFFFFFF, .size = size, .movable = movable};
	}
	fclose(file);
	piece_at = room(NULL, RAM_SIZE / 4 * sizeof *piece_at);
	memset(piece_at, 0xFF, RAM_SIZE / 4 * sizeof *piece_at);
	for (int i = 0; i < piece_count; i++)
		for (u32 at = pieces[i].address; at < pieces[i].address + pieces[i].size && at < RAM_SIZE; at += 4)
			piece_at[at / 4] = i;
}

static void read_symbols(const char *path)
{
	static const struct { const char *name; u32 *address; int in_ram; } wanted[] = {
		{"display_get", &display_get, 0}, {"drawing_mask", &drawing_mask, 1}, {"ready_mask", &ready_mask, 1},
		{"rspq_syncpoints_genid", &syncpoints_made, 1},
		{"__rspq_syncpoints_done", &syncpoints_done, 1}, {"pi_state", &pi_state, 1}};
	FILE *file = fopen(path, "r");
	char name[64];
	unsigned address;

	if (!file)
		fail("cannot read", path);
	while (fscanf(file, "%63s %x", name, &address) == 2)
		for (size_t i = 0; i < sizeof wanted / sizeof *wanted; i++)
			if (!strcmp(name, wanted[i].name))
				*wanted[i].address = wanted[i].in_ram ? address & 0x1FFFFFFF : address;
	fclose(file);
	if (!display_get)
		fail("the program has no display_get", "");
	if (!syncpoints_done)
		syncpoints_made = 0;
}

static void read_rom(const char *path)
{
	FILE *file = fopen(path, "rb");
	long size = 0;

	if (!file || fseek(file, 0, SEEK_END) || (size = ftell(file)) <= 0)
		fail("cannot read the ROM", path);
	rewind(file);
	rom_size = (u32)size;
	rom = room(NULL, rom_size + 16);
	if (fread(rom, 1, rom_size, file) != rom_size)
		fail("cannot read the ROM", path);
	fclose(file);
}

/* the VR4300 as libdragon sets it: a denormal result is 0 */
static void flush_denormals(void)
{
#if defined(__aarch64__)
	u64 control;

	__asm__("mrs %0, fpcr" : "=r"(control));
	control |= 1 << 24;
	__asm__("msr fpcr, %0" : : "r"(control));
#elif defined(__SSE2__)
	__builtin_ia32_ldmxcsr(__builtin_ia32_stmxcsr() | 0x8000);
#endif
}

int main(int argc, char **argv)
{
	int frames, used = 0, *places;
	double ms;
	u64 before, after;
	FILE *file;

	if (argc < 8)
		fail("usage: function_order <pieces> <result> <search seconds> <frames> <ROM> <symbols> <snapshot> ...", "");
	read_pieces(argv[1]);
	frames = atoi(argv[4]);
	read_rom(argv[5]);
	read_symbols(argv[6]);
	ram = room(NULL, RAM_SIZE);
	flush_denormals();
	for (int i = 7; i < argc; i++)
		used += replayed(argv[i], frames);
	if (!used)
		fail("no snapshot could be replayed", "");
	before = sort_visits();
	places = room(NULL, piece_count * sizeof *places);
	after = search(before, atof(argv[3]), places);
	file = fopen(argv[2], "w");
	if (!file)
		fail("cannot write", argv[2]);
	for (int i = 0; i < piece_count; i++)
		if (pieces[i].count && pieces[i].movable)
			fprintf(file, "%x %x %x %llu\n", pieces[i].address | 0x80000000, places[i] * LINE, pieces[i].size,
				(unsigned long long)pieces[i].entered);
	fclose(file);
	ms = MISS_CYCLES * 1000 / CPU_HZ / (frames * used);
	printf("RESULT %.3f %.3f\n", before * ms, after * ms);
	return 0;
}
