"""A map pack read from an SD card (port/n64/src/n64_pack_card.c, with FatFs
and libcart as they are), run on this computer with a SummerCart64 and its
card played by a few lines of C and an image of a FAT32 card:

    python3 -m unittest tools.n64.test_pack_card
"""

import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

from . import map_pack
from .test_map_pack import dfs_image

ROOT = Path(__file__).resolve().parents[2]
COMPILER = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
BLOCK = map_pack.BLOCK

LIBDRAGON = r"""
#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <assert.h>
typedef uint32_t pi_addr_t;
typedef uint64_t u_uint64_t;
#define TICKS_PER_SECOND 46875000
#define TICKS_READ() ((uint32_t)now)
#define TICKS_TO_US(t) ((t) * 8 / 375)
#define TICKS_TO_MS(t) ((t) / 46875)
#define get_ticks() (now)
#define debugf(...) ((void)0)
#define data_cache_hit_writeback_invalidate(p, n) ((void)0)
#define data_cache_hit_writeback(p, n) ((void)0)
#define dma_wait() ((void)0)
#define dma_read(to, from, n) dma_read_raw_async(to, from, n)
#define dma_write_raw_async(from, to, n) assert(!"nothing here writes")
extern uint64_t now;
extern uint32_t registers[16], ai_status;
void dma_read_raw_async(void *to, uint32_t from, uint32_t bytes);
uint32_t io_read(uint32_t at);
void io_write(uint32_t at, uint32_t value);
FILE *rom_open(const char *path, const char *how);
enum { CART_NULL = -1, CART_CI, CART_EDX, CART_ED, CART_SC, CART_MAX };
#define CALLS(c) int c##_init(void), c##_exit(void), c##_card_init(void), \
    c##_card_rd_dram(void *, uint32_t, uint32_t), c##_card_rd_cart(uint32_t, uint32_t, uint32_t), \
    c##_card_wr_dram(const void *, uint32_t, uint32_t), c##_card_wr_cart(uint32_t, uint32_t, uint32_t);
CALLS(ci) CALLS(edx) CALLS(ed) CALLS(sc)
"""

N64 = r"""
#pragma once
const char *n64_menu_map_folder(int map);
int n64_menu_map_count(void);
void n64_sound_poll(void);
#define fopen rom_open
"""

# the cart: its registers as SummerCart64's, its memory, and the card, a file
HARNESS = r"""
#include <stdlib.h>
#include "libdragon.h"
#include "n64_pack.h"
uint64_t now = 1; uint32_t registers[16], ai_status = 1u << 30;
static uint8_t *memory, buffer[8192];
static const char *folder; static FILE *card; static long card_bytes;
static int open_key, rom_write, no_cart, no_card, stuck, hangs, broken, slips, failed;
static uint32_t data0, data1, sector;
static uint32_t rom_end = 0x10012345;
static const char *const maps[] = {"one", "two", "own"};
const char *n64_menu_map_folder(int map) { return maps[map]; }
int n64_menu_map_count(void) { return 3; }
void n64_sound_poll(void) {}
void *memalign(size_t to, size_t bytes) { void *p; return posix_memalign(&p, to, bytes) ? 0 : p; }
pi_addr_t rompak_search_ext(const char *ext, size_t *size) { *size = 0x345; return rom_end - 0x345; }
FILE *rom_open(const char *path, const char *how)
{
    char real[1024];
    snprintf(real, sizeof(real), "%s/%s", folder, path + 5);
    return fopen(real, how);
}
void dma_read_raw_async(void *to, uint32_t from, uint32_t bytes)
{
    now += bytes / 2;
    if (from >= 0x1FFE0000) memcpy(to, buffer + from - 0x1FFE0000, bytes);
    else { assert(from >= 0x10000000 && from + bytes <= 0x14000000); memcpy(to, memory + from - 0x10000000, bytes); }
}
uint32_t io_read(uint32_t at)
{
    now += 4700;
    if (at == 0x10000000) return 0x80371240;
    if (at < 0x1FFF0000 || !open_key || no_cart) return 0;
    if (at == 0x1FFF000C) return 0x53437632;
    if (at == 0x1FFF0008) return data1;
    return stuck ? 0x80000000 : failed ? 0x40000000 : 0;
}
static void command(uint32_t what)
{
    /* (a command while one runs is lost) */
    if (stuck) return;
    failed = 0;
    if (what == 'C' && data0 == 1) rom_write = data1;
    if (what == 'c') data1 = 0;
    if (what == 'i' && data1 == 1) failed = no_card;
    if (what == 'I') sector = data0;
    if (what == 's')
    {
        long at = sector * 512L, bytes = data1 * 512L;
        uint8_t *to = data0 == 0x1FFE0000 ? buffer : memory + data0 - 0x10000000;
        if (to != buffer)
        {
            /* (into the room behind the ROM, and nowhere else) */
            assert(rom_write && data0 >= rom_end && data0 + bytes <= 0x13FE0000);
            if (broken) { failed = 1; return; }
            if (hangs) { stuck = 1; return; }
        }
        assert(at + bytes <= card_bytes);
        fseek(card, at, SEEK_SET);
        assert(fread(to, 1, bytes, card) == (size_t)bytes);
        if (to != buffer && slips) { slips--; to[bytes / 2] ^= 4; }
    }
}
void io_write(uint32_t at, uint32_t value)
{
    static uint32_t before;
    now += 47;
    if (at == 0x1FFF0010 && !no_cart)
    {
        if (before == 0x5F554E4C && value == 0x4F434B5F) open_key = 1;
        if (value == 0xFFFFFFFF) open_key = 0;
        before = value;
    }
    else if (at >= 0x1FFF0000 && open_key)
    {
        if (at == 0x1FFF0004) data0 = value;
        if (at == 0x1FFF0008) data1 = value;
        if (at == 0x1FFF0000) command(value);
    }
}
extern const struct n64_pack_entries n64_pack_entries;
/* <the card's image> <the cartridge's files> <what to do>... : a line for
each load or find: what came of it | the message | the registers shut, the ROM
read-only */
int main(int count, char **arguments)
{
    static struct n64_packs packs;
    memory = calloc(1, 0x4000000);
    card = fopen(arguments[1], "r+b"); folder = arguments[2];
    fseek(card, 0, SEEK_END); card_bytes = ftell(card);
    for (int i = 3; i < count; i++)
    {
        char what[16]; long a = 0, b = 0;
        sscanf(arguments[i], "%15s %ld %ld", what, &a, &b);
        if (!strcmp(what, "no_cart")) no_cart = a;
        else if (!strcmp(what, "no_card")) no_card = a;
        else if (!strcmp(what, "broken")) broken = a;
        else if (!strcmp(what, "hangs")) hangs = a, stuck = 0;
        else if (!strcmp(what, "slips")) slips = a;
        else if (!strcmp(what, "room")) rom_end = a;
        else if (!strcmp(what, "flip"))
        {
            int byte;
            fseek(card, a, SEEK_SET); byte = fgetc(card);
            fseek(card, a, SEEK_SET); fputc(byte ^ b, card); fflush(card);
        }
        else if (!strcmp(what, "find"))
        {
            memset(&packs, 0, sizeof(packs));
            n64_pack_entries.find(&packs);
            if (strcmp(packs.folder, N64_PACK_FOLDER)) printf("%s: ", packs.folder);
            printf("%d %d %d %u|%s|", packs.map[0].state, packs.map[1].state, packs.map[2].state,
                (unsigned)packs.map[0].image_bytes, packs.status);
        }
        else
        {
            int good = n64_pack_entries.load(&packs, a, 0);
            printf("%d|%s|", good, good ? "" : packs.error);
            /* (what came into the cart's memory, for the test to compare) */
            if (good && b)
            {
                FILE *f = rom_open("rom:/loaded", "wb");
                assert(packs.data % 65536 == 0 && packs.data >= rom_end);
                fwrite(memory + packs.data - 0x10000000, 1, b, f);
                fclose(f);
            }
        }
        if (!strcmp(what, "find") || !strcmp(what, "load")) printf("%s %s\n", open_key ? "OPEN" : "shut", rom_write ? "WRITE" : "read");
    }
    return 0;
}
"""


def computers(data):
    """a pack with its numbers in this computer's byte order"""
    data = bytearray(data)
    for at in (*range(8, 28, 4), *range(512, 512 + 4 * map_pack.MOST_BLOCKS, 4)):
        struct.pack_into("=I", data, at, *struct.unpack_from(">I", data, at))
    return signed(data)


def signed(data):
    """its sums made again after a change of its front"""
    data = bytearray(data)
    blocks, = struct.unpack_from("=I", data, 16)
    struct.pack_into("=I", data, 24, zlib.crc32(data[512:512 + 4 * blocks]))
    struct.pack_into("=I", data, 508, zlib.crc32(data[:508]))
    return bytes(data)


class Card:
    """an image of a FAT32 card, a cluster a sector, with these files, each in
    as many pieces as asked: in the folder HALO64, or, by a path before their
    names ("GAMES/PACKS/one.h64"), in another"""
    FAT, CLUSTERS = 32, 66000

    def __init__(self, files, pieces=1):
        fat_sectors = (self.CLUSTERS + 2) * 4 // 512 + 1
        self.data_at = (self.FAT + fat_sectors) * 512
        self.sectors, self.fat = {}, {0: 0x0FFFFFF8, 1: 0x0FFFFFFF, 2: 0x0FFFFFFF, 3: 0x0FFFFFFF}
        boot = bytearray(512)
        boot[:3] = b"\xEB\x58\x90"
        struct.pack_into("<8sHBHBHHBHHHII", boot, 3, b"TEST    ", 512, 1, self.FAT, 1, 0, 0, 0xF8, 0, 1, 1, 0,
                         self.FAT + fat_sectors + self.CLUSTERS)
        struct.pack_into("<IHHI", boot, 36, fat_sectors, 0, 0, 2)
        boot[66] = 0x29
        boot[82:90] = b"FAT32   "
        boot[510:] = b"\x55\xAA"
        self.boot = bytes(boot)
        self.fat_sectors = fat_sectors
        self.places = {}
        # (a folder: its cluster, its bytes, how many entries it has)
        folders, free = {"": [2, bytearray(512), 0]}, 4

        def put(folder, name, kind, cluster, size):
            self.entry(folders[folder][1], folders[folder][2], name, kind, cluster, size)
            folders[folder][2] += 1

        def folder_of(path):
            nonlocal free
            if path not in folders:
                above, _, name = path.rpartition("/")
                folder_of(above)
                cluster, free = (3, free) if path == "HALO64" else (free, free + 2)
                self.fat[cluster] = 0x0FFFFFFF
                put(above, name, 0x10, cluster, 0)
                folders[path] = [cluster, bytearray(512), 0]
            return path

        folder_of("HALO64")
        for name, data in files.items():
            name = name if "/" in name else "HALO64/" + name
            count = -(-len(data) // 512)
            clusters, each = [], -(-count // pieces)
            for piece in range(0, count, each):
                clusters += range(free, free + min(each, count - piece))
                free = clusters[-1] + 2
            for a, b in zip(clusters, clusters[1:] + [0x0FFFFFFF]):
                self.fat[a] = b
            for k, cluster in enumerate(clusters):
                self.sectors[cluster] = data[k * 512:(k + 1) * 512]
            folder, _, last = name.rpartition("/")
            self.places[last if folder == "HALO64" else name] = clusters
            put(folder_of(folder), last, 0x20, clusters[0], len(data))
        for cluster, data, _ in folders.values():
            self.sectors[cluster] = bytes(data)

    @staticmethod
    def entry(folder, i, name, kind, cluster, size):
        stem, _, end = name.upper().partition(".")
        struct.pack_into("<11sB8xHHHHI", folder, 32 * i, f"{stem:8}{end:3}".encode(), kind, cluster >> 16, 0, 0,
                         cluster & 0xFFFF, size)

    def place(self, name, at):
        """where a file's byte is in the image"""
        return self.data_at + (self.places[name][at // 512] - 2) * 512 + at % 512

    def write(self, path):
        with open(path, "wb") as f:
            f.write(self.boot)
            f.seek(self.FAT * 512)
            f.write(b"".join(struct.pack("<I", self.fat.get(i, 0)) for i in range(self.CLUSTERS + 2)))
            for cluster, data in self.sectors.items():
                f.seek(self.data_at + (cluster - 2) * 512)
                f.write(data)
            f.truncate(self.data_at + self.CLUSTERS * 512)


@unittest.skipUnless(COMPILER, "no C compiler")
class PackCard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        work = Path(cls.temp.name)
        source, third = work / "port/n64/src", work / "port/third_party"
        source.mkdir(parents=True)
        shutil.copytree(ROOT / "port/third_party/fatfs", third / "fatfs")
        (third / "libcart").mkdir()

        def changed(path, changes):
            text = (ROOT / path).read_text()
            for a, b in changes:
                assert text.count(a), a
                text = text.replace(a, b)
            (work / path).write_text(text)

        # (the N64's own registers, by address, are memory here)
        changed("port/third_party/libcart/cart.c", [
            ("(*(volatile uint32_t *)PHYS_TO_K1(addr))", "registers[(addr) >> 2 & 15]"),
            ("(*(volatile uint32_t *)PHYS_TO_K1(addr) = (uint32_t)(data))", "(registers[(addr) >> 2 & 15] = (uint32_t)(data))")])
        # (the sums are of big-endian words)
        changed("port/n64/src/n64_pack_card.c", [("(*(volatile uint32_t *)0xA450000C >> 30 & 1)", "(ai_status >> 30 & 1)"),
                                                 ("= *p++ ^", "= __builtin_bswap32(*p++) ^")])
        changed("port/n64/src/n64_pack.h", [])
        look_up = (ROOT / "port/n64/src/n64_pack.c").read_text()
        a = look_up.index("const char *n64_pack_key(")
        (source / "key.c").write_text("#include <string.h>\n" + look_up[a:look_up.index("\n}\n", a) + 3])
        (source / "libdragon.h").write_text(LIBDRAGON)
        (source / "libcart").mkdir()
        for name in ("n64types.h", "n64sys.h", "dma.h", "libcart/cart.h"):
            (source / name).write_text('#include "libdragon.h"\n')
        (source / "malloc.h").write_text("#include <stdlib.h>\nvoid *memalign(size_t, size_t);\n")
        (source / "n64.h").write_text(N64)
        (source / "harness.c").write_text(HARNESS)
        cls.program = work / "harness"
        subprocess.run([COMPILER, "-O1", "-w", "-DN64_STRIP_TEST_FLAGS", "-I", str(source),
                        *(str(source / f) for f in ("harness.c", "n64_pack_card.c", "key.c")), "-o", str(cls.program)], check=True)
        cls.packs = {}
        for i, m in enumerate(("one", "two")):
            image = dfs_image({f"maps/{m}.map": bytes([i + 1]) * 300000, "snd/pack.bank": bytes(range(256)) * 1500})
            cls.packs[m] = computers(map_pack.pack_file(image, m, f"MP17-{m}", 5000 + i))
        cls.blocks = len(cls.packs["one"]) // BLOCK - 1

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def run_card(self, files, *what, pieces=1, after="shut read", loaded=None, folder=None):
        with tempfile.TemporaryDirectory() as work:
            work = Path(work)
            (work / "rom/maps").mkdir(parents=True)
            (work / "rom/maps/own.map").write_bytes(b"the cartridge's")
            (work / "rom/maps/pack.base").write_text("one MP17-one 5000\ntwo MP17-two 5001\n" +
                                                     (f"/{folder}\n" if folder is not None else ""))
            card = Card({f"{m}.h64": data for m, data in files.items()}, pieces)
            card.write(work / "card")
            what = [w(card) if callable(w) else w for w in what]
            result = subprocess.run([str(self.program), str(work / "card"), str(work / "rom"), *what], capture_output=True,
                                    text=True, timeout=300)
            self.assertEqual(result.returncode, 0, result.stderr)
            lines = [line.split("|") for line in result.stdout.splitlines()]
            if loaded:
                self.assertEqual((work / "rom/loaded").read_bytes(), loaded)
        # (after each time the cart is shut again, whatever came of it)
        self.assertEqual({line[2] for line in lines[:-1]} | {"shut read"}, {"shut read"})
        self.assertEqual(lines[-1][2], after)
        return [line[:2] for line in lines]

    GOOD, DAMAGED = ["1", ""], ["0", "THE MAP'S FILE IS DAMAGED: COPY IT AGAIN"]
    NO_READ = ["0", "THE SD CARD CANNOT BE READ"]

    def test_packs_are_found_and_loaded(self):
        for pieces in (1, 7):
            self.assertEqual(self.run_card(self.packs, "find", "load 0", "load 1", f"load 0 {self.blocks * BLOCK}",
                                           pieces=pieces, loaded=self.packs["one"][BLOCK:]),
                             [["1 1 0 5000", "2 MAPS ON THE SD CARD"], *[self.GOOD] * 3])

    def test_a_bad_byte_is_found_at_every_load(self):
        """in any block, the sounds' too, and however often the pack was good before"""
        for block in range(self.blocks):
            flip = lambda card: f"flip {card.place('one.h64', BLOCK * (block + 1) + 777)} 16"
            for before in (0, 1, 2):
                self.assertEqual(self.run_card(self.packs, "find", *["load 0"] * before, flip, "load 0", "load 1", flip, "load 0"),
                                 [["1 1 0 5000", "2 MAPS ON THE SD CARD"], *[self.GOOD] * before, self.DAMAGED, self.GOOD, self.GOOD],
                                 (block, before))

    def test_a_read_that_slips_once(self):
        self.assertEqual(self.run_card(self.packs, "find", "slips 1", "load 0", "slips 9", "load 0")[1:], [self.GOOD, self.DAMAGED])

    def test_a_front_that_is_not_right(self):
        one = self.packs["one"]

        def changed(at, number):
            data = bytearray(one)
            struct.pack_into("=I", data, at, number)
            return signed(data)

        for name, data, state in (
                ("another version", changed(8, map_pack.VERSION - 1), 3),
                ("a room that is not its map's", changed(20, 0x7FFFFFFF), 4),
                ("a room too small", changed(20, 4999), 4),
                ("more blocks than there are", changed(16, self.blocks + 1), 4),
                ("cut short", one[:-BLOCK], 4),
                ("another map's", self.packs["two"], 4),
                ("a bit of the header", one[:100] + b"\1" + one[101:], 4),
                ("another cartridge's", signed(one[:60] + b"MP17-0ne" + one[68:]), 3)):
            (found,) = self.run_card({"one": data}, "find")
            self.assertEqual(found, [f"{state} 2 0 0", "0 OF 2 MAPS ON THE SD CARD"], name)
        # changed after the boot
        for at in (1, 8, 20, 61, 100, 509, 512, 512 + 4 * self.blocks - 1):
            flip = lambda card: f"flip {card.place('one.h64', at)} 1"
            result = self.run_card(self.packs, "find", flip, "load 0")[1]
            self.assertEqual(result, ["0", "THE MAP'S FILE IS FOR ANOTHER VERSION OF HALO 64"] if at == 8 else self.DAMAGED, at)

    def test_the_folder_that_the_cartridge_names(self):
        """looked in first, then HALO64; a good file there is taken when the first is missing, damaged or another's"""
        one, two = self.packs["one"], self.packs["two"]
        other = signed(one[:60] + b"MP17-0ne" + one[68:])
        all_there = "2 MAPS ON THE SD CARD"
        for folder in ("GAMES/HALO/PACKS", "PACKS", ""):
            at = f"{folder}/"
            first = f"{folder}: "
            self.assertEqual(self.run_card({f"{at}one.h64": one, f"{at}two.h64": two}, "find", "load 0", "load 1", folder=folder),
                             [[first + "1 1 0 5000", all_there], self.GOOD, self.GOOD])
            self.assertEqual(self.run_card({f"{at}one.h64": one, "two.h64": two}, "find", "load 0", "load 1", folder=folder),
                             [[first + "1 1 0 5000", all_there], self.GOOD, self.GOOD])
            for bad in (one[:-BLOCK], other, b"no pack at all", two):
                self.assertEqual(self.run_card({f"{at}one.h64": bad, "one.h64": one}, "find", f"load 0 {self.blocks * BLOCK}",
                                               folder=folder, loaded=one[BLOCK:])[0], [first + "1 2 0 5000", "1 OF 2 MAPS ON THE SD CARD"])
                self.assertEqual(self.run_card({f"{at}one.h64": one, "one.h64": bad}, "find", "load 0", folder=folder)[1], self.GOOD)
            # nothing good: what is wrong with the first that is there
            self.assertEqual(self.run_card({f"{at}one.h64": other, "one.h64": b"no pack"}, "find", folder=folder)[0][0], first + "3 2 0 0")
            self.assertEqual(self.run_card({"one.h64": other}, "find", folder=folder)[0][0], first + "3 2 0 0")
            self.assertEqual(self.run_card({}, "find", folder=folder)[0][0], first + "2 2 0 0")
        # a cartridge that names none (all before this): only HALO64
        self.assertEqual(self.run_card({"PACKS/one.h64": one, "PACKS/two.h64": two}, "find")[0], ["2 2 0 0", "0 OF 2 MAPS ON THE SD CARD"])

    def test_a_cart_or_card_that_gives_up(self):
        """in the middle of a pack: the message, and the cart shut again"""
        self.assertEqual(self.run_card(self.packs, "find", "broken 1", "load 0", "broken 0", "load 0"),
                         [["1 1 0 5000", "2 MAPS ON THE SD CARD"], self.NO_READ, self.GOOD])
        # (a command that never ends: the ROM cannot be made read-only any more, but nothing reaches the registers)
        self.assertEqual(self.run_card(self.packs, "find", "hangs 1", "load 0", after="shut WRITE")[1], self.NO_READ)
        self.assertEqual(self.run_card(self.packs, "find", "no_card 1", "load 0")[1], ["0", "NO SD CARD"])
        self.assertEqual(self.run_card(self.packs, "no_card 1", "find"), [["2 2 0 0", "NO SD CARD"]])
        self.assertEqual(self.run_card(self.packs, "no_cart 1", "find"), [["2 2 0 0", "NO FLASH CART WITH AN SD CARD"]])

    def test_no_room_behind_the_rom(self):
        room = 0x13FE0000 - self.blocks * BLOCK
        self.assertEqual(self.run_card(self.packs, f"room {room}", "find", "load 0")[1], self.GOOD)
        self.assertEqual(self.run_card(self.packs, f"room {room + 1}", "find")[0][0], "5 5 0 0")


if __name__ == "__main__":
    unittest.main()
