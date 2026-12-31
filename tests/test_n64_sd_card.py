"""The ROM Builder's SD card (tools/n64/sd_card.py), with a folder played as a
card: each fault planted, a player's own files beside this game's, the card
taken out at every step.

    python3 -m unittest tests.test_n64_sd_card
"""

import argparse
import contextlib
import dataclasses
import errno
import io
import itertools
import os
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from tools.n64 import map_pack
from tools.n64 import rombuilder as rb
from tools.n64 import sd_card as sd
from tools.n64.pc_input import PC_MAPS
from tools.n64.test_map_pack import dfs_image

XBOX = rb.port_config()["maps"]
A, B, C, D = XBOX[:4]
KNOWN = sd.known_maps()


def pack(name, key="new", version=map_pack.VERSION, size=3):
    """a map's file; key and size make its bytes"""
    whole = data = map_pack.pack_file(key.encode() * (size * 65536 // len(key) - 10), name, f"MP17-{key}", 1000)
    if version != map_pack.VERSION:
        data = data[:8] + struct.pack(">I", version) + data[12:508]
        data += struct.pack(">I", zlib.crc32(data)) + whole[512:]
    return data


def rom(keys, folder="HALO64", title="HALO 64 SD", salt=b""):
    """a ROM with a list of its maps' files, as n64tool and mkdfs lay it out (keys: a text: the list itself; {}: a
    ROM without one)"""
    text = keys if isinstance(keys, str) else map_pack.base_text({m: f"MP17-{k}" for m, k in keys.items()},
                                                                 dict.fromkeys(keys, 1000), folder)
    files = dfs_image({"fonts/small.sprite": b"a font", **({"maps/pack.base": text.encode()} if keys else {}), "maps/ui.map": b"menu" + salt})
    start = 0x3000
    parts = struct.pack(">4s2I2H", b"TOC0", 0, 0x400, 64, 2) + struct.pack(">2I56s", 0x2000, 5, b"halo.elf.stripped") + \
        struct.pack(">2I56s", start, len(files), b"halo.dfs")
    head = b"\x80\x37\x12\x40" + bytes(28) + title.encode().ljust(20, b"\0")
    return (head.ljust(0x1930, b"\0") + parts).ljust(start, b"\0") + files


def short(value):
    """a long content as its size and sum: a test that fails says so at once"""
    if isinstance(value, dict):
        return {name: short(one) for name, one in value.items()}
    if type(value) in (tuple, list):
        return type(value)(map(short, value))
    return f"{len(value)} bytes, {zlib.crc32(value):08x}" if isinstance(value, bytes) and len(value) > 40 else value


def in_groups(data, size):
    """a ROM's bytes as a .v64 (2) or a .n64 (4) has them"""
    return b"".join(data[i:i + size][::-1] for i in range(0, len(data), size))


class CardTest(unittest.TestCase):
    def assertEqual(self, first, second, msg=None):
        super().assertEqual(short(first), short(second), msg)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.top, self.made = self.root / "card", self.root / "made"
        self.top.mkdir()
        # (a build: two maps, two ROMs)
        self.write(self.made / "HALO64", {f"{m}.h64": pack(m) for m in (A, B)})
        self.write(self.made, {"halo-sd.z64": rom({A: "new", B: "new"}), "halo-n64.z64": rom({}, title="HALO N64")})
        self.roms = ["halo-n64.z64", "halo-sd.z64"]
        # (the system is asked for this at every look at a card: a quarter of a second)
        number = patch.object(sd, "disk_id", return_value="a disk")
        number.start()
        self.addCleanup(number.stop)
        # what is a player's own, in every folder that this game looks in
        self.own = {"notes.txt": b"mine", "HALO64/notes.txt": b"mine", "HALO64/my map.h64": b"no map's file",
                    f"HALO64/{A}.h64.new": b"mine", f"HALO64/{A}-.tmp": b"mine", f"HALO64/._{A}.h64": b"\0\5\x16\7",
                    f"HALO64/deep/{A}.h64": b"mine", f"HALO64/{A}-abcdefgh.tmp": b"mine", f"{A}.h64": b"mine", "Games/zelda.z64": b"\x80\x37\x12\x40" + bytes(60),
                    "Games/halo-sd-abcdefgh.tmp": b"mine", "halo-sd-abcdefgh.tmp": b"mine", "halo.tmp": b"mine",
                    f"HALO64/{A}-abcdefgh.txt": b"mine"}

    def write(self, folder, files):
        for name, data in files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_bytes(data)

    def there(self):
        return {p.relative_to(self.top).as_posix(): p.read_bytes() for p in self.top.rglob("*") if p.is_file()}

    def card(self, **folders):
        return sd.Card(self.top, **folders)

    def copy(self, roms=None, **more):
        return self.card().copy(self.made, roms or self.roms, log=lambda text: None, **more)

    def new(self):
        """what a copy brings"""
        return {"halo-sd.z64": (self.made / "halo-sd.z64").read_bytes(), "halo-n64.z64": (self.made / "halo-n64.z64").read_bytes(),
                **{f"HALO64/{m}.h64": pack(m) for m in (A, B)}}


class Files(CardTest):
    def state(self, name, data, whole=True):
        self.write(self.root, {name: data})
        found = sd.read_pack(self.root / name, KNOWN, whole)
        return found and (found.state, found.map)

    def test_what_a_file_is(self):
        good = pack(A)
        self.assertEqual(self.state(f"{A}.h64", good), (sd.GOOD, A))
        self.assertEqual(self.state(f"{A.upper()}.H64", good), (sd.GOOD, A))
        # (a map that no list has: its header says so)
        self.assertEqual(self.state("yoyorast_2.0.h64", pack("yoyorast_2.0")), (sd.GOOD, "yoyorast_2.0"))
        self.assertEqual(self.state(f"{A}.h64", pack(A, version=3)), (sd.OTHER, A))
        self.assertEqual(self.state(f"{A}.h64", pack(B)), (sd.DAMAGED, A))
        self.assertEqual(self.state(f"{A} (2).h64", good)[0], sd.RENAMED)
        self.assertEqual(self.state(f"{A}-ab_c1234.tmp", good), (sd.UNFINISHED, A))
        self.assertEqual(self.state(f"{A}-ab_c1234.tmp", b""), (sd.UNFINISHED, A))
        self.assertEqual(self.state(f"{A}-ab_c1234.tmp", good[:70000]), (sd.UNFINISHED, A))
        # (a player's own name, and a header that does not say which map: never a damaged file of ours)
        self.assertEqual(self.state("my copy.h64", pack(A, version=3))[0], sd.RENAMED)
        self.assertEqual(self.state("my copy.h64", good[:300])[0], sd.RENAMED)
        self.assertIsNone(self.state(f"{A}-ab_c1234.tmp", b"a player's own"))
        # (a ROM can read it, or could under its own name; another version's: perhaps)
        for name, data, usable in (("", good, True), ("", pack(A, version=3), True), ("", good[:-1], False), ("", pack(B), False),
                                   ("-ab_c1234", good, True), ("-ab_c1234", pack(A, version=3), True), ("-ab_c1234", pack(B), False),
                                   ("-ab_c1234", good[:70000], False), ("-ab_c1234", b"", False)):
            path = self.root / f"{A}{name}{'.tmp' if name else '.h64'}"
            path.write_bytes(data)
            self.assertEqual(sd.read_pack(path, KNOWN).usable, usable, (name, len(data)))
        for data in (b"", b"H64PACK", bytes(200000)):
            self.assertEqual(self.state(f"{A}.h64", data), (sd.DAMAGED, A))
            for name in ("nobody.h64", f"{A}.h64.new", f"{A}-.tmp", f"{A}-ABC.tmp", f"{A}.txt"):
                self.assertIsNone(self.state(name, data), name)

    def test_a_wrong_bit_anywhere(self):
        """in the header, the sums and every block; the header alone (whole=False) shows less"""
        good = pack(A)
        places = [9, 13, 17, 25, 29, 61, 300, 510, 512, 515, *(65536 * k + j for k in range(1, len(good) // 65536) for j in (0, 40000))]
        for at in places:
            bad = bytearray(good)
            bad[at] ^= 16
            self.assertIn(self.state(f"{A}.h64", bytes(bad))[0], (sd.DAMAGED, sd.OTHER), at)
        for size in (100, 511, 512, 65535, 65536, len(good) - 65536, len(good) - 1):
            self.assertEqual(self.state(f"{A}.h64", good[:size]), (sd.DAMAGED, A), size)
            self.assertEqual(self.state(f"{A}.h64", good[:size], False), (sd.DAMAGED, A), size)
        self.assertEqual(self.state(f"{A}.h64", good + b"x"), (sd.DAMAGED, A))

    def test_a_rom_and_its_list(self):
        path = self.root / "a.z64"
        for folder in ("HALO64", "Games/My Halo", ""):
            path.write_bytes(rom({A: "x", B: "y"}, folder))
            found = sd.sd_rom(path)
            self.assertEqual((found.folder, found.keys), (folder, {A: "MP17-x", B: "MP17-y"}))
        data = path.read_bytes()
        # the first ones: another title, and one key for all maps, without their names
        path.write_bytes(rom("MP17-x\n", title="HALO 64 PC EXPANSION"))
        found = sd.sd_rom(path)
        self.assertEqual((found.folder, found.keys), ("HALO64", {}))
        path.write_bytes(rom({A: "x"}, title="HALO N64").replace(b"maps/pack.base", b"maps/pack.none"))
        self.assertIsNone(sd.sd_rom(path))
        for other in (b"", b"PK", bytes(100), rom({A: "x"}, title="HALOWEEN 64")):
            path.write_bytes(other)
            self.assertIsNone(sd.sd_rom(path))
        # its bytes in another order: the same ROM
        for size in (2, 4):
            path.write_bytes(in_groups(data, size))
            self.assertEqual((sd.sd_rom(path).folder, sd.sd_rom(path).keys), ("", {A: "MP17-x", B: "MP17-y"}))
        # ours, and its list cannot be read: cut short at any place
        for size in (64, 0x1930, 0x1950, 0x3000, 0x3010, 0x3040, len(data) - 100):
            path.write_bytes(data[:size])
            found = sd.sd_rom(path)
            self.assertIsNone(found.keys, size)
        for size in (2, 4):
            path.write_bytes(in_groups(data[:4096], size))
            self.assertIsNone(sd.sd_rom(path).keys)


if __name__ == "__main__":
    unittest.main()
