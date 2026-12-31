"""Two numbers of the test programs: how deep the game's stack was used (n64_main.c, n64_stack_used), counted from the place
where the game's first call begins, and the callers in the profiler's samples (n64_profile.c, "profile_stack"): return addresses,
not the addresses of data. The game's own lines are compiled for this machine."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCES = Path(__file__).resolve().parents[1] / "port/n64/src"
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

STACK = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#define RAM (8 * 1024 * 1024)
#define debugf(...)
#define get_memory_size() RAM
/* (a frame at the top of the RAM, under libdragon's own) */
#define __builtin_frame_address(level) (ram + RAM - 200)
#define KSEG0_START_ADDR ram
static uint8_t *ram;
static uint8_t *block_end;
static int depth, room;
static void *sbrk_top(int bytes) { return room && bytes > 0 ? ram + RAM - 64 * 1024 - bytes : (void *)-1; }
static void game_main(void) {}
static void *memalign(int align, size_t size)
{
	uint8_t *block = aligned_alloc(8192, 128 * 1024);

	block_end = block + size;
	return block;
}
static void n64_call_on_stack(void (*function)(void), void *top);
SIZES
static void n64_call_on_stack(void (*function)(void), void *top)
{
	for (int i = 4; i <= depth; i += 4)
		*(uint32_t *)((uint8_t *)top - i) = 0;
	/* (the area for a called function's arguments, over the top) */
	if (!room && (uint8_t *)top + 64 > block_end)
		printf("too high ");
	printf("%lu ", n64_stack_used());
}
static int start(void)
{
START
}
int main(void)
{
	ram = aligned_alloc(8192, RAM);
	for (room = 1; room >= 0; room--)
		for (depth = 4; depth < 100000; depth = depth * 7 & ~3)
			start();
	return 0;
}
"""

PROFILE = r"""
#include <stdint.h>
#include <stdio.h>
static uint32_t memory[32];
#define __text_start 16
static uint32_t text_end = 80;
IS_CALL
int main(void)
{
	/* jal 0x80001000; jalr t9; jalr t0, v0; then j, jr ra, bal, lui, addiu, lw, nop, sll, syscall, and data: an address, 1.0, text */
	static const uint32_t words[] = {0x0C000400, 0x0320F809, 0x00404009, 0x08000400, 0x03E00008, 0x04110010, 0x3C048000, 0x27BDFFE0,
		0x8FBF0014, 0, 0x000210C0, 0x0000000C, 0x80123456, 0x3F800000, 0x64617461};

	for (int i = 0; i < (int)(sizeof(words) / 4); i++)
		printf("%d", is_call(words[i]));
	/* (code from 16 to 80: a call and its delay slot at 16, calls out of the code at 8 and 76) */
	memory[8 / 4] = memory[16 / 4] = memory[32 / 4] = memory[36 / 4] = memory[76 / 4] = 0x0C000400;
	for (int word = 0; word < 100; word++)
		if (is_return_address(word))
			printf(" %d", word);
	return 0;
}
"""


class DebugNumbers(unittest.TestCase):
    def said(self, program):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "numbers.c"
            source.write_text(program)
            subprocess.run([CC, "-std=gnu11", "-w", "-o", str(source.with_suffix("")), str(source)], check=True)
            return subprocess.run([str(source.with_suffix(""))], check=True, capture_output=True, text=True).stdout

    @unittest.skipUnless(CC, "no C compiler")
    def test_the_stack_s_depth_is_counted_from_its_start(self):
        text = (SOURCES / "n64_main.c").read_text(encoding="latin-1")
        sizes = "".join(re.findall(r"^#define GAME_STACK_\w+ .*\n", text, re.M)) + \
            re.search(r"^static uint32_t \*game_stack;\nstatic .*\n", text, re.M)[0] + \
            re.search(r"^unsigned long n64_stack_used\(void\)\n\{.*?^\}\n", text, re.S | re.M)[0]
        start = re.search(r"^\t\{\n(?:(?!^\t\}\n).)*sbrk_top\(GAME_STACK_EXTRA\);.*?(?=^\}\n)", text, re.S | re.M)[0]
        depths = []
        depth = 4
        while depth < 100000:
            depths.append(depth)
            depth = depth * 7 & ~3
        self.assertEqual([int(n) for n in self.said(STACK.replace("SIZES", sizes).replace("START\n", start)).split()], depths * 2)

    @unittest.skipUnless(CC, "no C compiler")
    def test_only_a_call_has_a_return_address_after_it(self):
        text = (SOURCES / "n64_profile.c").read_text(encoding="latin-1")
        lines = "".join(re.search(rf"^static int {name}\(.*?^\}}\n", text, re.S | re.M)[0] for name in ("is_call", "is_return_address"))
        self.assertEqual(lines.count("(uint32_t *)word"), 1)
        lines = lines.replace("(uint32_t *)word", "memory + word / 4")
        self.assertEqual(self.said(PROFILE.replace("IS_CALL", lines)), "111" + "0" * 12 + " 24 40 44")


if __name__ == "__main__":
    unittest.main()
