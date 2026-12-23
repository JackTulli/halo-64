"""Map packs made from a small file tree (tools/n64/map_pack.py):

    python3 -m unittest tools.n64.test_map_pack
"""

import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path

from . import displays, map_pack

ROOT = Path(__file__).resolve().parents[2]
COMPILER = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")


def dfs_image(files):
    """a DragonFS image of {path: bytes}, as mkdfs lays the parts dfs_files
    reads"""
    table, names, data = b"", b"", b""
    paths = 32 + 8 + 16 * len(files)
    start = paths + sum(len(f) + 1 for f in files)
    for name, content in files.items():
        table += struct.pack(">4I", 0, (len(name) + 1) << 20 | len(names), start + len(data), len(content))
        names += name.encode() + b"\0"
        data += content
    return struct.pack(">3I20x2I", 0, 0xFFFFFFFF, 32, len(files), paths) + table + names + data


class MapPacks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        header = b"H64M" + bytes(36) + struct.pack(">4I", 1000, 0, 0, 0) + b"MP17" + struct.pack(">I", 24)
        for m in ("one", "two"):
            self.write(f"maps/{m}.map", header)
            self.write(f"maps/{m}.anims", b"")
            self.write(f"levels/{m}-low.lvl", m.encode())
        self.write("tex/one.list", b"#12\naa*\nbb\n")
        self.write("tex/two.list", b"bb+\ncc-\n")
        self.write("tex/ui.list", b"dd\n")
        self.write("hud/one-ws-wide.list", b"ee=\n")
        for f in ("tex/aa.sprite", "tex/bb.sprite", "tex/cc.sprite", "tex/dd.sprite", "hud/ee.sprite", "bots.dso"):
            self.write(f, f.encode())

    def tearDown(self):
        self.temp.cleanup()

    def write(self, path, data):
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_bytes(data)

    def test_what_goes_where(self):
        stays, packs = map_pack.divide(self.root, [])
        self.assertEqual(stays, {"tex/bb.sprite", "tex/dd.sprite", "tex/ui.list", "bots.dso"})
        self.assertEqual(packs["one"], {"maps/one.map", "maps/one.anims", "levels/one-low.lvl", "tex/one.list",
                                        "hud/one-ws-wide.list", "tex/aa.sprite", "hud/ee.sprite"})
        self.assertIn("tex/cc.sprite", packs["two"])
        # one map alone: what the other one uses stays, too
        stays, packs = map_pack.divide(self.root, ["one"])
        self.assertEqual(list(packs), ["one"])
        self.assertLessEqual({"tex/bb.sprite", "tex/cc.sprite", "maps/two.map", "tex/two.list"}, stays)

    def test_the_weapons_displays(self):
        # fx/<map>.dsp names its data's files by their numbers (displays.py)
        for m, of in (("one", (1, 2)), ("two", (2, 3))):
            table = struct.pack(">4s2H8x", displays.MAGIC, displays.VERSION, 1) + displays.DISPLAY.pack(0, 0, *of, 0, 0)
            self.write(f"fx/{m}.dsp", table.ljust(displays.FILE_BYTES, b"\0"))
        for n in (1, 2, 3):
            self.write(f"fx/dsp-{n:08x}.bin", bytes([n]))
        stays, packs, taken = map_pack.divide(self.root, [])
        self.assertLessEqual({"fx/one.dsp", "fx/dsp-00000001.bin"}, packs["one"])
        self.assertLessEqual({"fx/two.dsp", "fx/dsp-00000003.bin"}, packs["two"])
        # (what both use stays, and is a part of both packs' keys)
        self.assertIn("fx/dsp-00000002.bin", stays & taken["one"] & taken["two"])
        (self.root / "fx/dsp-00000003.bin").unlink()
        with self.assertRaises(SystemExit):
            map_pack.divide(self.root, [])

    def test_a_list_that_names_no_file(self):
        (self.root / "tex/aa.sprite").unlink()
        with self.assertRaises(SystemExit):
            map_pack.divide(self.root, [])

    def test_the_trees_name(self):
        name = map_pack.tree_name(self.root)
        self.assertRegex(name, "^MP17-[0-9a-f]{16}$")
        self.write("bots.dso", b"another program's")
        self.assertEqual(map_pack.tree_name(self.root), name)
        self.write("levels/one-low.lvl", b"another level")
        self.assertNotEqual(map_pack.tree_name(self.root), name)

    def test_the_file(self):
        sounds = bytes(range(256)) * 1024
        image = dfs_image({"maps/one.map": b"m" * 100000, map_pack.SOUND_BANK: sounds, "maps/one.anims": b"a" * 70000})
        data, summed = map_pack.pack_file(image, "one", "MP17-0123456789abcdef", 1024)
        blocks = len(data) // 65536 - 1
        self.assertEqual(len(data) % 65536, 0)
        self.assertEqual(data[65536:65536 + len(image)], image)
        self.assertEqual(struct.unpack_from(">I", data, 508)[0], zlib.crc32(data[:508]))
        crcs = data[512:512 + 4 * blocks]
        for i in range(blocks):
            self.assertEqual(struct.unpack_from(">I", crcs, 4 * i)[0], zlib.crc32(data[65536 * (i + 1):65536 * (i + 2)]))
        late = {i for i in range(960) if data[92 + (i >> 3)] >> (i & 7) & 1}
        self.assertEqual(late, {2, 3, 4})
        self.assertEqual(summed, (blocks - 3) * 65536)

    @unittest.skipUnless(COMPILER, "no C compiler")
    def test_the_programs_header(self):
        fields = {"magic": 0, "version": 8, "file_bytes": 12, "blocks": 16, "image_bytes": 20, "crcs_crc": 24, "folder": 28,
                  "base": 60, "late": 92, "header_crc": 508}
        work = self.root / "c"
        work.mkdir()
        lines = "\n".join(f'printf("{f} %zu\\n", offsetof(struct n64_pack_header, {f}));' for f in fields)
        (work / "a.c").write_text(f'#include <stddef.h>\n#include <stdio.h>\n#include "n64_pack.h"\nint main(void) {{ {lines}\n'
                                  'printf("version %d\\n", N64_PACK_VERSION); return 0; }\n')
        subprocess.run([COMPILER, "-I", str(ROOT / "port/n64/src"), str(work / "a.c"), "-o", str(work / "a")], check=True)
        found = subprocess.run([str(work / "a")], check=True, capture_output=True, text=True).stdout.split("\n")
        self.assertEqual(found[:-1], [f"{f} {at}" for f, at in fields.items()] + [f"version {map_pack.VERSION}"])


if __name__ == "__main__":
    unittest.main()
