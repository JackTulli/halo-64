"""The program's search of a DragonFS image's table (port/n64/src/n64_romfs.c),
run on this computer with the cartridge played by a file:

    python3 -m unittest tools.n64.test_romfs
    python3 -m tools.n64.test_romfs <halo.dfs>...    (real images, read counts)
"""

import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPILER = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")

LIBDRAGON = """
#pragma once
#include <assert.h>
#include <stdint.h>
#include <stddef.h>
typedef uint32_t pi_addr_t;
#define assertf(c, ...) assert(c)
#define DFS_ESUCCESS 0
#define IODFS_GET_ROM_BASE 1
#define PhysicalAddr(p) ((uintptr_t)(p))
#define VirtualCachedAddr(p) (p)
#define data_cache_hit_writeback_invalidate(p, n) assert(!((uintptr_t)(p) & 15))
#define data_cache_hit_invalidate(p, n) assert(!(((uintptr_t)(p) | (n)) & 15))
void dma_read(void *to, uint32_t from, unsigned long bytes);
uint64_t dma_read_raw_async(void *to, uint32_t from, unsigned long bytes);
void dma_wait_finished(uint64_t ticket), dma_wait(void);
uint32_t io_read(uint32_t from);
/* (a handle is an address, and this computer's has 64 bits: run()) */
int dfs_seek(uintptr_t, int, int), dfs_tell(uintptr_t), dfs_size(uintptr_t), dfs_close(uintptr_t);
int dfs_read(void *, int, int, uintptr_t);
"""

SYSTEM = """
#pragma once
#include <stdint.h>
struct stat;
typedef struct { void *(*open)(char *, int); int (*fstat)(void *, struct stat *); int (*lseek)(void *, int, int);
    int (*read)(void *, uint8_t *, int); int (*close)(void *); int (*ioctl)(void *, unsigned long, void *); } filesystem_t;
int attach_filesystem(const char *, filesystem_t *);
"""

# (the images in this computer's byte order: main() swaps them)
HARNESS = """
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "n64_romfs.c"
static unsigned char *rom; static long rom_bytes, reads;
void dma_read(void *to, uint32_t from, unsigned long bytes)
{
    assert(((uintptr_t)to & 1) == (from & 1));
    from -= 0x10000000;
    memcpy(to, rom + from, (long)(from + bytes) <= rom_bytes ? bytes : rom_bytes - from);
    reads++;
}
/* (a DMA that writes nothing before somebody waits for it, one after the
other; until then its block holds other bytes) */
static struct { void *to; uint32_t from; unsigned long bytes; } queue[8];
static uint64_t asked, done, waits;
uint64_t dma_read_raw_async(void *to, uint32_t from, unsigned long bytes)
{
    assert(!((uintptr_t)to & 7) && !(from & 1) && !(bytes & 1) && bytes && asked - done < 8);
    queue[asked % 8].to = to; queue[asked % 8].from = from; queue[asked % 8].bytes = bytes;
    memset(to, 0xA5, bytes);
    return ++asked;
}
void dma_wait_finished(uint64_t ticket)
{
    assert(ticket && ticket <= asked);
    for (; done < ticket; done++, waits++)
        dma_read(queue[done % 8].to, queue[done % 8].from, queue[done % 8].bytes);
}
void dma_wait(void) { if (asked) dma_wait_finished(asked); }
uint32_t io_read(uint32_t from) { return 0; }
pi_addr_t rompak_search_ext(const char *ext, size_t *size) { return 0; }
int attach_filesystem(const char *prefix, filesystem_t *files) { return 0; }
/* (libdragon's: a place before the file is its start, one behind it its end) */
int dfs_seek(uintptr_t f, int to, int from)
{
    struct dfs_open_file *file = (void *)f;
    long at = (from == SEEK_CUR ? (long)file->at : from == SEEK_END ? (long)file->size : 0) + to;
    file->at = at < 0 ? 0 : at < (long)file->size ? at : file->size;
    return DFS_ESUCCESS;
}
int dfs_tell(uintptr_t f) { return ((struct dfs_open_file *)f)->at; }
int dfs_size(uintptr_t f) { return ((struct dfs_open_file *)f)->size; }
/* a closed file's memory is another's: no DMA may still be on its way there */
int dfs_close(uintptr_t f)
{
    for (uint64_t i = done; i < asked; i++)
    {
        uintptr_t to = (uintptr_t)queue[i % 8].to;
        if (to >= f && to < f + sizeof(struct ahead_file)) { fprintf(stderr, "a file closed while its DMA runs\\n"); exit(3); }
    }
    free((void *)f);
    return DFS_ESUCCESS;
}
static struct ahead_file *ahead_file(uint32_t size)
{
    struct ahead_file *file;
    assert(!posix_memalign((void **)&file, 16, sizeof(*file)));
    memset(file, 0xEE, sizeof(*file));
    file->open.file = (struct dfs_open_file){ size, 0, 0x10000000 };
    file->open.ahead = 1;
    file->number[0] = file->number[1] = 0;
    return file;
}
/* a map's file read in pieces of all sizes, with jumps, against its bytes,
and closed at any moment, as the C library does it */
static int read_test(void)
{
    static uint8_t bytes[70001], to[5000];
    for (int size = 0; size <= 70001; size = size < 4200 ? size + 131 : size + 21987)
    {
        struct ahead_file *file;
        srand(size);
        rom = bytes; rom_bytes = sizeof(bytes);
        for (int i = 0; i < size; i++) bytes[i] = rand() >> 7;
        file = ahead_file(size);
        for (int i = 0; i < 3000; i++)
        {
            int kind = rand() % 40, want = kind ? 128 : rand() % 5000, at = file->open.file.at;
            int got = file_read(file, to, want);
            assert(got == (want < size - at ? want : size - at) && !memcmp(to, bytes + at, got));
            assert(file->open.file.at == at + got);
            if (got < want || !(rand() % 60))
            {
                int next = rand() % (size + 1), from = rand() % 3;
                at = file->open.file.at;
                assert(file_seek(file, next - (from == SEEK_CUR ? at : from == SEEK_END ? size : 0), from) == next);
            }
            if (!(rand() % 200))
            {
                assert(!file_close(file));
                file = ahead_file(size);
            }
        }
        assert(!file_read(file, to, 0));
        assert(!file_close(file));
    }
    /* closed after its first read: the next block is on its way */
    struct ahead_file *file = ahead_file(65536);
    assert(file_read(file, to, 128) == 128 && asked > done);
    assert(!file_close(file));
    /* once through a file of 64 KB: a DMA for each KB */
    reads = 0;
    file = ahead_file(65536);
    while (file_read(file, to, 128)) ;
    assert(!file_close(file));
    printf("%ld\\n", reads);
    return 0;
}
int dfs_read(void *to, int a, int b, uintptr_t f) { return 0; }
/* the image's file, a file with a path a line: the place and size of each */
void *memalign(size_t to, size_t bytes) { void *p; return posix_memalign(&p, to, bytes) ? 0 : p; }
int main(int count, char **arguments)
{
    if (count == 1) return read_test();
    FILE *f = fopen(arguments[1], "rb"); char path[256];
    fseek(f, 0, SEEK_END); rom_bytes = ftell(f); rewind(f);
    rom = malloc(rom_bytes); fread(rom, 1, rom_bytes, f);
    assert(n64_romfs_mount(0, 0x10000000));
    f = fopen(arguments[2], "r");
    while (fgets(path, sizeof(path), f))
    {
        uint32_t size = 0, place;
        path[strcspn(path, "\\n")] = 0;
        reads = 0;
        place = find_file(path, &size);
        printf("%ld %ld %ld\\n", place ? (long)place - 0x10000000 : -1, (long)size, reads);
    }
    return 0;
}
"""


def name_hash(name):
    value = 0
    for c in name.encode():
        value = (value * 31 + c) & 0xFFFFFFFF
    return value


def image(names):
    """a DragonFS image (its table alone, in this computer's byte order) with
    these files: ({name: (place, size)}, bytes)"""
    rows, text = [], bytearray()
    for i, name in enumerate(names):
        rows.append((name_hash(name), (len(name) + 1) << 20 | len(text), 0x100000 + 32 * i, i + 1))
        text += name.encode() + b"\0"
    rows.sort(key=lambda row: row[0])
    table = 32
    paths = table + 8 + 16 * len(rows)
    data = struct.pack("=3I20x", 8 + 16 * len(rows), 0xFFFFFFFF, table) + struct.pack("=2I", len(rows), paths)
    data += b"".join(struct.pack("=4I", *row) for row in rows) + bytes(text)
    return {name: (0x100000 + 32 * i, i + 1) for i, name in enumerate(names)}, data


def real_image(path):
    """an image of mkdfs's as image() makes it"""
    data = Path(path).read_bytes()
    _, flags, table = struct.unpack_from(">3I", data)
    count, paths = struct.unpack_from(">2I", data, table)
    assert flags == 0xFFFFFFFF
    end = table + 8 + 16 * count
    out = bytearray(data)
    for start, stop in ((0, 12), (table, end)):
        for at in range(start, stop, 4):
            struct.pack_into("=I", out, at, *struct.unpack_from(">I", data, at))
    files = {}
    for i in range(count):
        _, name, place, size = struct.unpack_from(">4I", data, table + 8 + 16 * i)
        at = paths + (name & 0xFFFFF)
        files[data[at:at + (name >> 20) - 1].decode()] = (place, size)
    return files, bytes(out)


def run(data=None, names=()):
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        (work / "libdragon.h").write_text(LIBDRAGON)
        (work / "system.h").write_text(SYSTEM)
        (work / "malloc.h").write_text("#include <stdlib.h>\nvoid *memalign(size_t, size_t);\n")
        # (of n64.h only what this file declares)
        header = (ROOT / "port/n64/src/n64.h").read_text()
        (work / "n64.h").write_text("\n".join(line for line in header.splitlines() if "romfs" in line.lower()
                                              and line.startswith(("#define", "int ", "void "))) + "\n")
        # (the C library's functions take a handle of 32 bits)
        source = (ROOT / "port/n64/src/n64_romfs.c").read_text()
        (work / "n64_romfs.c").write_text(source.replace("(uint32_t)file", "(uintptr_t)file"))
        (work / "harness.c").write_text(HARNESS)
        command = [str(work / "harness")]
        if data is not None:
            (work / "image").write_bytes(data)
            (work / "names").write_text("".join(name + "\n" for name in names))
            command += [str(work / "image"), str(work / "names")]
        subprocess.run([COMPILER, "-O1", "-w", "-I", str(work), str(work / "harness.c"),
                        "-o", str(work / "harness")], check=True)
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError(result.stderr[-2000:])
        return [tuple(map(int, line.split())) for line in result.stdout.splitlines()]


def search(data, names):
    return run(data, names)


def check(test, files, data):
    names = list(files)
    absent = [name + "x" for name in names] + ["", "a", "maps/none.map"]
    found = search(data, names + absent)
    for name, (place, size, _) in zip(names, found):
        test.assertEqual((place, size), files[name], name)
    for name, (place, _, _) in zip(absent, found[len(names):]):
        test.assertEqual(place, -1, name)
    return [r[2] for r in found[:len(names)]], [r[2] for r in found[len(names):]]


@unittest.skipUnless(COMPILER, "no C compiler")
class RomFiles(unittest.TestCase):
    def test_many_files(self):
        random.seed(64)
        names = [f"tex/{random.getrandbits(64):016x}.sprite" for _ in range(3000)] + ["maps/wizard.map", "a/b"]
        found, _ = check(self, *image(names))
        self.assertLess(sum(found) / len(found), 6)
        self.assertLess(max(found), 30)

    def test_few_files(self):
        for names in ([], ["one"], ["one", "two"], ["one", "two", "three/four"]):
            check(self, *image(names))

    def test_read_ahead(self):
        self.assertEqual(run(), [(64,)])

    def test_names_with_one_hash(self):
        # ("Aa" and "BB" have one hash, so have all their pairs)
        pairs = ["Aa", "BB"]
        names = [f"x/{a}{b}{c}{d}" for a in pairs for b in pairs for c in pairs for d in pairs]
        self.assertEqual(len({name_hash(n) for n in names}), 1)
        check(self, *image(names + [f"other/{i}" for i in range(40)]))
        self.assertEqual(search(image(names[1:])[1], names[:1])[0][0], -1)


if __name__ == "__main__":
    for path in sys.argv[1:]:
        counted, absent = check(unittest.TestCase(), *real_image(path))
        print(f"{path}: {len(counted)} files, reads to find one: {sum(counted) / len(counted):.1f}, at most {max(counted)}; "
              f"to find that one is not there: {sum(absent) / len(absent):.1f}, at most {max(absent)}")
    if not sys.argv[1:]:
        unittest.main()
