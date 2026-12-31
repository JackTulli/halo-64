"""Map packs made from a small file tree (tools/n64/map_pack.py):

    python3 -m unittest tools.n64.test_map_pack
"""

import contextlib
import io
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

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
    return struct.pack(">3I20x2I", 8 + 16 * len(files), 0xFFFFFFFF, 32, len(files), paths) + table + names + data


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
        self.write("hud/one-ws-wide.list", b"#gauge 1 2\nee=\nff/30\n")
        for f in ("tex/aa.sprite", "tex/bb.sprite", "tex/cc.sprite", "tex/dd.sprite", "hud/ee.sprite", "hud/ff.sprite", "bots.dso"):
            self.write(f, f.encode())

    def tearDown(self):
        self.temp.cleanup()

    def write(self, path, data):
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_bytes(data)

    def test_what_goes_where(self):
        stays, packs, taken = map_pack.divide(self.root, [])
        self.assertEqual(stays, {"tex/bb.sprite", "tex/dd.sprite", "tex/ui.list", "bots.dso"})
        self.assertEqual(packs["one"], {"maps/one.map", "maps/one.anims", "levels/one-low.lvl", "tex/one.list",
                                        "hud/one-ws-wide.list", "tex/aa.sprite", "hud/ee.sprite", "hud/ff.sprite"})
        self.assertIn("tex/cc.sprite", packs["two"])
        self.assertEqual(taken, {"one": {"tex/bb.sprite"}, "two": {"tex/bb.sprite"}})
        # one map alone: what the other one uses stays, too
        stays, packs, _ = map_pack.divide(self.root, ["one"])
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

    def keys(self):
        """the tree's packs made (mkdfs: a few lines of Python); each map's
        key on the cartridge, which is the one in its pack"""
        for m, offsets in (("one", (0, 300)), ("two", (300, 600))):
            self.write(f"snd/{m}.ofs", struct.pack(">2I", *offsets))
        if not (self.root / "snd/sounds.bank").is_file():
            self.write("snd/sounds.bank", bytes(900))
        out = self.root.parent / (self.root.name + "-out")
        out.mkdir(exist_ok=True)
        self.addCleanup(shutil.rmtree, out, True)

        def mkdfs(command, **_):
            tree = Path(command[2])
            Path(command[1]).write_bytes(dfs_image({f: (tree / f).read_bytes() for f in map_pack.files_of(tree)}))

        with mock.patch.object(map_pack.subprocess, "run", mkdfs), contextlib.redirect_stdout(io.StringIO()):
            map_pack.make_packs(self.root, out, [], "mkdfs", "Games/My Halo")
            named = (out / "fs/maps/pack.base").read_text()
            map_pack.make_packs(self.root, out, [], "mkdfs")
        text = (out / "fs/maps/pack.base").read_text()
        # (another folder is one line more, and the packs are the same)
        self.assertEqual(named, text + "/Games/My Halo\n")
        self.assertEqual(map_pack.read_base(named)[0], "Games/My Halo")
        self.assertEqual(map_pack.read_base(text)[0], "HALO64")
        self.assertEqual(map_pack.read_base(named)[1], map_pack.read_base(text)[1])
        lines = [line.split(" ") for line in text.splitlines()]
        keys = {m: key for m, key, _ in lines}
        # (the room of its image, 1000 bytes and 24 that the converter left out: on the cartridge as in the pack)
        for m, _, room in lines:
            self.assertEqual(room, "1024")
            self.assertEqual(struct.unpack_from(">I", (out / "HALO64" / f"{m}.h64").read_bytes(), 20)[0], 1024)
        for m, key in keys.items():
            self.assertRegex(key, "^MP17-[0-9a-f]{16}$")
            self.assertEqual((out / "HALO64" / f"{m}.h64").read_bytes()[60:92].rstrip(b"\0").decode(), key)
        self.assertFalse(set(map_pack.files_of(out / "fs")) & {"maps/one.map", "tex/aa.sprite"})
        return keys

    def test_what_makes_a_new_pack(self):
        self.write("fx/records.bank", b"records")
        first = self.keys()
        self.assertEqual(list(first), ["one", "two"])
        self.assertEqual(self.keys(), first)

        def changed(path, data):
            before = (self.root / path).read_bytes()
            self.write(path, data)
            now = self.keys()
            self.write(path, before)
            return {m for m in now if now[m] != first[m]}

        # the program's modules, the menu's pictures: none
        self.assertEqual(changed("bots.dso", b"another program's"), set())
        self.assertEqual(changed("tex/dd.sprite", b"another picture"), set())
        # one map's level, a texture or a sound that it alone has: its own
        self.assertEqual(changed("levels/one-low.lvl", b"another level"), {"one"})
        self.assertEqual(changed("tex/cc.sprite", b"another"), {"two"})
        self.assertEqual(changed("snd/sounds.bank", b"x" + bytes(899)), {"one"})
        # what both take from the cartridge: both
        self.assertEqual(changed("tex/bb.sprite", b"another"), {"one", "two"})
        self.assertEqual(changed("snd/sounds.bank", bytes(400) + b"x" + bytes(499)), {"one", "two"})
        self.assertEqual(changed("fx/records.bank", b"other records"), {"one", "two"})

    def test_the_file(self):
        sounds = bytes(range(256)) * 1024
        image = dfs_image({"maps/one.map": b"m" * 100000, map_pack.SOUND_BANK: sounds, "maps/one.anims": b"a" * 70000})
        data = map_pack.pack_file(image, "one", "MP17-0123456789abcdef", 1024)
        blocks = len(data) // 65536 - 1
        self.assertEqual(len(data) % 65536, 0)
        self.assertEqual(data[65536:65536 + len(image)], image)
        self.assertEqual(struct.unpack_from(">I", data, 508)[0], zlib.crc32(data[:508]))
        crcs = data[512:512 + 4 * blocks]
        for i in range(blocks):
            self.assertEqual(struct.unpack_from(">I", crcs, 4 * i)[0], zlib.crc32(data[65536 * (i + 1):65536 * (i + 2)]))

    @unittest.skipUnless(COMPILER, "no C compiler")
    def test_the_programs_header(self):
        fields = {"magic": 0, "version": 8, "file_bytes": 12, "blocks": 16, "image_bytes": 20, "crcs_crc": 24, "folder": 28,
                  "key": 60, "unused": 92, "header_crc": 508}
        work = self.root / "c"
        work.mkdir()
        lines = "\n".join(f'printf("{f} %zu\\n", offsetof(struct n64_pack_header, {f}));' for f in fields)
        (work / "a.c").write_text(f'#include <stddef.h>\n#include <stdio.h>\n#include "n64_pack.h"\nint main(void) {{ {lines}\n'
                                  'printf("version %d\\n", N64_PACK_VERSION); return 0; }\n')
        subprocess.run([COMPILER, "-I", str(ROOT / "port/n64/src"), str(work / "a.c"), "-o", str(work / "a")], check=True)
        found = subprocess.run([str(work / "a")], check=True, capture_output=True, text=True).stdout.split("\n")
        self.assertEqual(found[:-1], [f"{f} {at}" for f, at in fields.items()] + [f"version {map_pack.VERSION}"])

    @unittest.skipUnless(COMPILER, "no C compiler")
    def test_the_programs_look_up_of_a_key(self):
        source = (ROOT / "port/n64/src/n64_pack.c").read_text()
        a = source.index("const char *n64_pack_key(")
        work = self.root / "key"
        work.mkdir()
        (work / "a.c").write_text("#include <stdio.h>\n#include <string.h>\n" + source[a:source.index("\n}\n", a) + 3] + """
int main(int count, char **given)
{
	for (int i = 2; i < count; i++)
	{
		const char *key = n64_pack_key(given[1], given[i]);
		printf("%.*s|", key ? (int)strcspn(key, " \\n") : 2, key ? key : "--");
	}
	return 0;
}
""")
        subprocess.run([COMPILER, str(work / "a.c"), "-o", str(work / "a")], check=True)
        text = "carousel MP17-1 1024\nchillout MP17-2 99\nwizard MP17-3 7\n"
        found = subprocess.run([str(work / "a"), text, "carousel", "wizard", "chill", "chillout", "izard", "MP17-1", ""],
                               check=True, capture_output=True, text=True).stdout
        self.assertEqual(found, "MP17-1|MP17-3|--|MP17-2|--|--|--|")
        self.assertEqual(subprocess.run([str(work / "a"), "", "wizard"], check=True, capture_output=True, text=True).stdout,
                         "--|")


if __name__ == "__main__":
    unittest.main()
