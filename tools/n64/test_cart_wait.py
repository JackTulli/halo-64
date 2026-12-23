"""A flash cart or an SD card that never answers does not stop the program:
port/third_party/libcart/cart.c run on this computer with a cart played by a
few lines of C, its answers stuck, or anything at all.

    python3 -m unittest tools.n64.test_cart_wait
"""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPILER = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")

HARNESS = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint64_t u_uint64_t;
#define TICKS_PER_SECOND 46875000
/* the time: it goes on with each access to the cart, a microsecond each */
static uint64_t now = 0xF0000000u; static int cart, mode; static uint32_t seed = 64;
#define TICKS_READ() ((uint32_t)now)
#define data_cache_hit_writeback_invalidate(p, n) ((void)0)
#define data_cache_hit_writeback(p, n) ((void)0)
#define dma_wait() ((void)0)
#define dma_read_raw_async(to, from, n) (now += 47 * 100, memset(to, (int)(uintptr_t)(from), n))
#define dma_write_raw_async(from, to, n) (now += 47 * 100)
enum { CART_NULL = -1, CART_CI, CART_EDX, CART_ED, CART_SC, CART_MAX };
int ci_init(void), edx_init(void), ed_init(void), sc_init(void), ci_exit(void), edx_exit(void), ed_exit(void), sc_exit(void);
int ci_card_init(void), edx_card_init(void), ed_card_init(void), sc_card_init(void);
#define CALLS(c) int c##_card_rd_dram(void *, uint32_t, uint32_t), c##_card_rd_cart(uint32_t, uint32_t, uint32_t), \
    c##_card_wr_dram(const void *, uint32_t, uint32_t), c##_card_wr_cart(uint32_t, uint32_t, uint32_t)
CALLS(ci); CALLS(edx); CALLS(ed); CALLS(sc);
static uint32_t random_word(void) { seed = seed * 1664525 + 1013904223; return seed ^ seed >> 15; }
static uint32_t io_read(uint32_t at)
{
    now += 47;
    if (at == 0x10000000) return 0x80371240;
    /* (which cart it is: CART_CI, CART_EDX, CART_ED, CART_SC) */
    if (at == 0x180002EC) return cart == 0 ? 0x55444556 : 0;
    if (at == 0x1F800014) return cart == 1 ? 0xED640000 : 0;
    if (at == 0x0804002C || at == 0x1FFF000C) return at == 0x1FFF000C ? (cart == 3 ? 0x53437632 : 0) : cart == 2 ? 0x201 : 0;
    switch (mode)
    {
    case 0: return 0xFFFFFFFF; /* always busy */
    case 1: return 0;          /* always done, and no answer */
    case 2: return random_word();
    case 3: return random_word() & 1 ? 0xFFFFFFFF : 0;
    case 4: return random_word() % 1000 ? 0xFFFFFFFF : 0;
    default: return random_word() % 1000 ? 0 : 0xFFFFFFFF;
    }
}
static void io_write(uint32_t at, uint32_t value) { now += 47; }
static uint32_t registers[16];
#include "cart.c"
static const char *const names[] = {"CART_CI", "CART_EDX", "CART_ED", "CART_SC"};
static double longest;
static void timed(const char *what, uint64_t from, int result)
{
    double seconds = (double)(now - from) / TICKS_PER_SECOND;
    if (seconds > longest) longest = seconds;
    if (seconds > 4.5 || (seconds > 3.01 && !result))
    {
        printf("%s, answers %d: %s took %.2f s and gave %d\n", names[cart], mode, what, seconds, result);
        exit(1);
    }
}
int main(void)
{
    static uint64_t memory[512 * 32 / 8];
    for (cart = 0; cart < 4; cart++)
        for (int round = 0; round < 60; round++)
        {
            uint64_t from;
            int result;
            mode = round % 6;
            cart_type = CART_NULL;
#define TIMED(call) (from = now, result = call, timed(#call, from, result), result)
            TIMED(cart_init());
            /* (the calls after it as the program makes them, and as if the first had been good) */
            cart_type = cart;
            TIMED(cart_card_init());
            TIMED(cart_card_rd_dram(memory, 1000, 1));
            TIMED(cart_card_rd_dram(memory, 1000, 32));
            TIMED(cart_card_rd_cart(0x12000000, 1000, 512));
            TIMED(cart_card_rd_cart(0x12000200, 1000, 512));
            TIMED(cart_exit());
            if (__cart_dom1_rel || __cart_dom2_rel) { printf("%s: the bus's timing was not put back\n", names[cart]); return 1; }
        }
    printf("the longest call: %.2f s\n", longest);
    return 0;
}
"""


def run(text):
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        # (the N64's own registers, by address, are memory here; its headers are the harness's lines)
        text = text.replace("(*(volatile uint32_t *)PHYS_TO_K1(addr))", "registers[(addr) >> 2 & 15]")
        text = text.replace("(*(volatile uint32_t *)PHYS_TO_K1(addr) = (uint32_t)(data))",
                            "(registers[(addr) >> 2 & 15] = (uint32_t)(data))")
        (work / "cart.c").write_text("\n".join(line for line in text.splitlines() if not line.startswith("#include")))
        (work / "harness.c").write_text(HARNESS)
        subprocess.run([COMPILER, "-O1", "-w", str(work / "harness.c"), "-o", str(work / "harness")], check=True)
        return subprocess.run([str(work / "harness")], capture_output=True, text=True, timeout=300)


@unittest.skipUnless(COMPILER, "no C compiler")
class CartWaits(unittest.TestCase):
    def test_every_call_ends(self):
        result = run((ROOT / "port/third_party/libcart/cart.c").read_text())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
