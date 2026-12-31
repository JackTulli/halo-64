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
import shutil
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


class Copies(CardTest):
    def test_an_empty_card(self):
        self.assertEqual(self.copy(), ["4 files copied to the card"])
        self.assertEqual(self.there(), self.new())

    def test_what_is_good_stays_and_what_is_not_is_replaced(self):
        self.copy()
        before = {p: p.stat().st_mtime_ns for p in self.top.rglob("*") if p.is_file()}
        self.assertEqual(self.copy(), ["0 files copied to the card, 4 were there and good"])
        self.assertEqual({p: p.stat().st_mtime_ns for p in before}, before)
        good = pack(A)
        for name, bad in (("a bit", good[:100000] + b"\x55" + good[100001:]), ("cut", good[:-65536]), ("empty", b"H64PACK1"),
                          ("another build", pack(A, "old")), ("another version", pack(A, version=3)), ("another map", pack(B))):
            self.write(self.top / "HALO64", {f"{A}.h64": bad})
            self.assertEqual(self.copy(), ["1 file copied to the card, 3 were there and good"], name)
            self.assertEqual(self.there(), self.new(), name)
        self.write(self.top, {"halo-sd.z64": self.new()["halo-sd.z64"][:-1] + b"?"})
        self.assertEqual(self.copy(), ["1 file copied to the card, 3 were there and good"])
        self.assertEqual(self.there(), self.new())

    def test_a_rom_damaged_with_its_size_and_time_kept(self):
        """a card's fault leaves both as they were; each copy looks again"""
        self.copy()
        path = self.top / "halo-sd.z64"
        for _ in range(2):
            self.assertEqual(self.copy(), ["0 files copied to the card, 4 were there and good"])
            status, data = path.stat(), bytearray(path.read_bytes())
            data[-1] ^= 1
            path.write_bytes(data)
            os.utime(path, ns=(status.st_atime_ns, status.st_mtime_ns))
            self.assertEqual(self.copy(), ["1 file copied to the card, 3 were there and good"])
            self.assertEqual(self.there(), self.new())

    def test_a_players_own_files_stay(self):
        old = {f"HALO64/{A}.h64": pack(A, "old"), f"HALO64/{C}.h64": pack(C, "old"), f"HALO64/{D}.h64": pack(D)[:9000]}
        self.write(self.top, {**self.own, **old})
        card = self.card()
        changes = card.changes(card.look(), self.roms, [A, B])
        self.assertEqual({r.found.map for r in changes.rows}, {C, D})
        self.copy(delete=changes.rows)
        self.assertEqual(self.there(), {**self.own, **self.new()})

    def test_folders_of_ones_choice(self):
        self.write(self.made, {"halo-sd.z64": rom({A: "new", B: "new"}, "Games/My Halo/maps")})
        # (the ROM says where it looks for its maps)
        card = self.card(rom_folder="N64 ROMs")
        card.copy(self.made, self.roms, log=lambda text: None)
        self.assertEqual(set(self.there()), {"N64 ROMs/halo-sd.z64", "N64 ROMs/halo-n64.z64", f"Games/My Halo/maps/{A}.h64",
                                             f"Games/My Halo/maps/{B}.h64"})

    def test_the_card_taken_out_at_every_step(self):
        """the earlier ROM and its files are there with their names, or, once the names change, each is the earlier or
        the new one and none is lost; the next copy puts all of it right"""
        old = {f"HALO64/{A}.h64": pack(A, "old"), f"HALO64/{B}.h64": pack(B, "old"), "halo-sd.z64": rom({A: "old", B: "old"})}
        roms = ["halo-sd.z64"]
        new = {name: data for name, data in self.new().items() if name in old}
        names = ("open", "fsync", "replace", "unlink", "mkdir", "rmdir")
        real = {name: getattr(os, name) for name in names}
        state = {}

        def step(name):
            def one(*args, **how):
                # (the card's own: the computer's disk goes on)
                path = args[0] if name != "fsync" else str(self.top)
                if str(self.top) in str(path):
                    state["steps"] += 1
                    if state["steps"] > state["last"]:
                        state["changing"] = state["changing"] or name == "replace"
                        raise OSError(errno.EIO, "Input/output error")
                    state["renamed"] += name == "replace"
                return real[name](*args, **how)
            return one

        def run(last):
            for p in sorted(self.top.rglob("*"), reverse=True):
                p.unlink() if p.is_file() else p.rmdir()
            self.write(self.top, {**self.own, **old})
            state.update(steps=0, last=last, renamed=0, changing=False)
            with contextlib.ExitStack() as patches:
                for name in names:
                    patches.enter_context(patch.object(os, name, step(name)))
                self.copy(roms)

        run(1 << 30)
        steps, between = state["steps"], 0
        self.assertGreater(steps, 12)
        self.assertEqual(self.there(), {**self.own, **new})
        for last, clean in itertools.product(range(steps), (False, True)):
            try:
                run(last)
                ended = True
            except rb.BuildError:
                ended = False
            there = self.there()
            self.assertEqual({n: there.get(n) for n in self.own}, self.own, last)
            if not state["renamed"]:
                self.assertEqual({n: there.get(n) for n in old}, old, last)
            else:
                between += 1
                for n in old:
                    self.assertIn(there.get(n), (old[n], new[n], None), (last, n))
                    # (its name is free for a moment: then the earlier one is beside it, whole)
                    if there.get(n) is None:
                        self.assertIn(old[n], there.values(), (last, n))
            # (the new ROM has its name only when all its maps' files are there)
            if ended or there.get("halo-sd.z64") == new["halo-sd.z64"]:
                self.assertEqual({n: there[n] for n in new}, new)
            card = self.card()
            if clean:
                # (first the old files' question alone, with a yes: a ROM that has its name loses no file)
                card.copy(self.made, [], [r for r in card.changes(card.look(), []).rows if r.tick], log=lambda text: None)
                there = self.there()
                whole = [name for name, files in (("old", old), ("new", new)) if set(files.values()) <= set(there.values())]
                # (without a name for the ROM, for a moment: one of the two is all there)
                named = {old["halo-sd.z64"]: "old", new["halo-sd.z64"]: "new"}.get(there.get("halo-sd.z64"))
                self.assertTrue(named in whole if named else whole, (last, named, whole))
            # in again: the next copy, and the question about what the first one left
            card.copy(self.made, roms, log=lambda text: None)
            changes = card.changes(card.look(), roms, [A, B])
            left = {n for n in self.there() if n not in {**self.own, **new}}
            self.assertEqual({card.name_on(r.found.path).replace(os.sep, "/") for r in changes.rows}, left, last)
            self.assertEqual({(r.why, r.tick) for r in changes.rows}, {(sd.UNFINISHED, True)} if left else set())
            card.delete([r.found for r in changes.rows], log=lambda text: None)
            self.assertEqual(self.there(), {**self.own, **new}, last)
        self.assertGreater(between, 5)

    def test_a_card_that_writes_something_else(self):
        old = {f"HALO64/{A}.h64": pack(A, "old"), "halo-sd.z64": rom({A: "old"})}
        self.write(self.top, old)
        from_card = sd.open_from_card
        for name, fault in (("a bit", lambda data: data[:-1] + b"?"), ("cut", lambda data: data[:-1]), ("nothing", lambda data: b"")):
            for victim in (f"{B}-", "halo-sd-"):
                def bad(path):
                    if path.name.startswith(victim):
                        path.write_bytes(fault(path.read_bytes()))
                    return from_card(path)
                with patch.object(sd, "open_from_card", bad), self.assertRaisesRegex(sd.CardError, "not the same as what was written"):
                    self.copy()
                self.assertEqual(self.there(), old, (name, victim))

    def test_stopped_by_the_player(self):
        self.write(self.top, {f"HALO64/{A}.h64": pack(A, "old")})
        before = self.there()
        cancel = threading.Event()

        def progress(fraction, text):
            if text.startswith("Checking halo-sd"):
                cancel.set()

        with self.assertRaises(rb.Cancelled):
            self.copy(progress=progress, cancel=cancel)
        self.assertEqual(self.there(), before)

    def test_reasons_not_to_begin(self):
        """no room, a lock, a file in the way, a file system the game cannot read, another card, a build that is not whole"""
        self.write(self.top, self.own)
        def refused(words, **more):
            with self.assertRaisesRegex(sd.CardError, words):
                self.copy(**more)
            self.assertEqual(self.there(), self.own)
        need = sum((self.made / n).stat().st_size for n in ("halo-sd.z64", "halo-n64.z64", f"HALO64/{A}.h64", f"HALO64/{B}.h64"))
        with patch.object(sd, "disk_sizes", return_value=(1 << 30, need)):
            refused("The card has .* free, .* are needed")
        with patch.object(sd, "disk_sizes", return_value=(1 << 30, need + 4 * sd.CLUSTER)):
            self.copy()
        for name in self.new():
            (self.top / name).unlink()
        with patch.object(sd, "new_name", side_effect=OSError(errno.EROFS, "Read-only file system")):
            refused("small lock switch")
        with patch.object(sd, "new_name", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            refused("The card is full")
        with self.assertRaisesRegex(sd.CardError, "is a file: choose another folder"):
            self.card(rom_folder="notes.txt").copy(self.made, self.roms)
        volume = sd.Volume(self.top, "CARD", "ntfs", "1")
        with patch.object(sd, "volume_at", return_value=volume):
            refused("is ntfs. The game reads FAT32 and exFAT cards only")
        volume = sd.Volume(self.top, "CARD", "exfat", "1")
        # (two looks when the card is chosen, then the copy's)
        for later, words in ((sd.Volume(self.top, "CARD", "exfat", "2"), "Another card is in"), (None, "The card is no longer there")):
            with patch.object(sd, "volume_at", side_effect=itertools.chain([volume, volume], itertools.repeat(later))):
                refused(words)
        with self.assertRaisesRegex(sd.CardError, "There is no card at"):
            sd.Card(self.root / "nothing")
        # (the folder of the ROMs: one missing, one damaged, one of another build)
        path = self.made / "HALO64" / f"{A}.h64"
        for data, word in ((None, "missing"), (pack(A)[:-1], "damaged"), (pack(A, "old"), "of another build")):
            path.unlink() if data is None else path.write_bytes(data)
            refused(word)
        refused("There is no halo-campaign.z64", roms=["halo-campaign.z64"])

    def test_a_file_that_is_no_rom_of_ours_under_a_roms_name(self):
        """it is never replaced: before a build and at the copy"""
        for data in (b"a player's own", b"\x80\x37\x12\x40" + bytes(28) + b"ZELDA".ljust(20) + bytes(100), b""):
            self.write(self.top, {"halo-n64.z64": data})
            before, said = self.there(), []
            with self.assertRaisesRegex(sd.CardError, "halo-n64.z64 on the card is not a ROM of Halo 64. Move it away"):
                self.copy(progress=lambda fraction, text: said.append(text))
            self.assertEqual(said, [])
            card = self.card()
            with self.assertRaises(sd.CardError):
                card.check_start(card.look(), self.roms, [A, B])
            # (one that comes while the others are copied)
            (self.top / "halo-n64.z64").unlink()
            with self.assertRaisesRegex(sd.CardError, "is not a ROM of Halo 64"):
                self.copy(progress=lambda f, text: text.startswith("Checking halo-sd") and self.write(self.top, {"halo-n64.z64": data}))
            self.assertEqual(self.there(), before)
            (self.top / "halo-n64.z64").unlink()
        (self.top / "halo-n64.z64").mkdir()
        with self.assertRaisesRegex(sd.CardError, "is not a ROM of Halo 64"):
            self.copy()
        (self.top / "halo-n64.z64").rmdir()
        # (ours: of any version, cut short)
        for data in (rom({}, title="HALO N64")[:500], rom({}, title="HALO 64 CAMPAIGN")):
            self.write(self.top, {"halo-n64.z64": data})
            self.copy()
            self.assertEqual(self.there(), self.new())

    def test_a_link_or_a_folder_with_a_maps_name(self):
        """neither is read as a map's file, so neither is replaced"""
        mine = self.root / "mine.h64"
        mine.write_bytes(b"mine")
        path = self.top / "HALO64" / f"{A}.h64"
        path.parent.mkdir()
        for make, gone in ((path.mkdir, path.rmdir), (lambda: path.symlink_to(mine), path.unlink)):
            try:
                make()
            except OSError:
                continue
            # (Wine makes links that lead nowhere)
            if not path.exists():
                continue
            card = self.card()
            with self.assertRaisesRegex(sd.CardError, f"{A}.h64 on the card is not a map's file of Halo 64"):
                card.check_start(card.look(), self.roms, [A, B])
            with self.assertRaisesRegex(sd.CardError, f"{A}.h64 on the card is not a map's file of Halo 64"):
                self.copy()
            self.assertTrue(os.path.lexists(path))
            self.assertEqual({p.name for p in self.top.rglob("*")}, {"HALO64", path.name})
            gone()
        self.assertEqual(mine.read_bytes(), b"mine")

    def test_a_file_that_comes_during_the_copy(self):
        """what the look has not seen is not replaced"""
        for old in ({}, {f"HALO64/{A}.h64": pack(A, "old")}):
            for foreign in (b"mine", pack(A, "another")):
                for p in sorted(self.top.rglob("*"), reverse=True):
                    p.unlink() if p.is_file() else p.rmdir()
                self.write(self.top, old)
                new = {f"HALO64/{A}.h64": foreign}
                with self.assertRaisesRegex(sd.CardError, f"{A}.h64 on the card has changed since the card was looked at"):
                    self.copy(progress=lambda f, text: text.startswith("Checking halo-sd") and self.write(self.top, new))
                self.assertEqual(self.there(), new)

    def links(self, link, target):
        """can this be made here, and does it lead there? (Wine's do not)"""
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError:
            return False
        return link.is_dir()

    def test_two_names_for_one_folder(self):
        """what the build has just written, or left because it is good, is not an old file under the other name"""
        (self.top / "maps").mkdir()
        if not self.links(self.top / "HALO64", self.top / "maps"):
            self.skipTest("no links here")
        self.write(self.made, {"halo-sd.z64": rom({A: "new", B: "new"}, "maps")})
        old = {f"maps/{C}.h64": pack(C, "old"), f"maps/{A}.h64": pack(A), "Old/halo-sd.z64": rom({C: "old"}, "HALO64")}
        self.write(self.top, old)
        for _ in range(2):
            card = self.card(maps_folder="maps")
            changes = card.changes(card.look(), self.roms, [A, B])
            # (the other ROM finds its file by the link)
            self.assertEqual([(r.found.map, r.tick) for r in changes.rows], [(C, False)])
            card.copy(self.made, self.roms, changes.rows and [], log=lambda text: None)
            there = {p.relative_to(self.top).as_posix() for p in (self.top / "maps").iterdir()}
            self.assertEqual(there, {f"maps/{m}.h64" for m in (A, B, C)})
        # (nor by its own row, had it one)
        found = sd.read_pack(self.top / "HALO64" / f"{A}.h64", KNOWN)
        self.assertEqual(card.delete([found], [self.top / "maps" / f"{A}.h64"], log=lambda text: None)[0], [])

    def test_a_folder_that_leads_away_from_the_card(self):
        away = self.root / "away"
        self.write(away, {f"{C}.h64": pack(C)})
        if not self.links(self.top / "HALO64", away):
            self.skipTest("no links here")
        with self.assertRaisesRegex(sd.CardError, "HALO64 is a link that leads away from the card"):
            self.card()
        with self.assertRaisesRegex(sd.CardError, "HALO64/maps is a link that leads away from the card"):
            self.card(maps_folder="HALO64/maps")
        self.assertEqual(self.card(maps_folder="maps").look().files, [])
        self.assertTrue((away / f"{C}.h64").is_file())

    def test_a_folder_of_the_computer_that_is_on_the_card(self):
        card = self.card()
        for output in (self.top, self.top / "HALO64", self.top / "new" / "folder", self.top.parent / "made" / ".." / self.top.name):
            with self.assertRaisesRegex(sd.CardError, "is on the card"):
                card.check_apart(output)
        for output in (self.root, self.root / "out", self.root / "card2"):
            card.check_apart(output)
        # (by a link too: the build would write through it)
        for link, target in (("linked", self.top), ("half/HALO64", self.top / "HALO64")):
            (self.top / "HALO64").mkdir(exist_ok=True)
            (self.root / link).parent.mkdir(exist_ok=True)
            try:
                (self.root / link).symlink_to(target, target_is_directory=True)
            except OSError:
                continue
            # (Wine makes links that lead nowhere)
            if not (self.root / link).is_dir():
                continue
            with self.assertRaisesRegex(sd.CardError, "is on the card"):
                card.check_apart(self.root / link.split("/")[0])
        (self.root / "out" / "HALO64").mkdir(parents=True)
        with self.assertRaisesRegex(sd.CardError, "is on the card"):
            sd.Card(self.root / "out" / "HALO64").check_apart(self.root / "out")

    def test_a_file_held_by_another_program(self):
        self.write(self.top, {f"HALO64/{A}.h64": pack(A, "old"), "halo-sd.z64": rom({A: "old"})})
        before, replace = self.there(), os.replace

        def busy(source, target):
            if Path(target) == self.top / "halo-sd.z64" and not busy.done:
                busy.done = True
                raise PermissionError(13, "The process cannot access the file")
            replace(source, target)

        busy.done = False
        with patch.object(rb.os, "replace", side_effect=busy):
            with self.assertRaisesRegex(rb.BuildError, "halo-sd.z64 cannot be replaced .*as they were. Close that program and copy again"):
                self.copy()
        self.assertEqual(self.there(), before)


class Questions(CardTest):
    def rows(self, roms=None, maps=(A, B), new=None, card=None, look=None):
        card = card or self.card()
        changes = card.changes(look or card.look(), self.roms if roms is None else roms, maps, new)
        return changes, {card.name_on(r.found.path).replace(os.sep, "/"): (r.why, r.tick) for r in changes.rows}

    def test_what_is_listed(self):
        self.write(self.top, {**self.own, "halo-sd.z64": rom({A: "old", C: "old"}), f"HALO64/{A}.h64": pack(A, "old"),
                              f"HALO64/{B}.h64": pack(B), f"HALO64/{C}.h64": pack(C, "old"), f"HALO64/{D}.h64": pack(D)[:80000],
                              f"HALO64/{PC_MAPS[0]}.h64": b"nothing", f"HALO64/{B}-abcdefgh.tmp": pack(B)[:70000],
                              "HALO64/my copy.h64": pack(C), "halo-n64-abcdefgh.tmp": rom({}, title="HALO N64")[:5000]})
        changes, rows = self.rows()
        self.assertEqual(rows, {f"HALO64/{C}.h64": ("not in the new ROM", True), f"HALO64/{D}.h64": (sd.DAMAGED, True),
                                f"HALO64/{PC_MAPS[0]}.h64": ("damaged, or not a file of Halo 64", False), f"HALO64/{B}-abcdefgh.tmp": (sd.UNFINISHED, True),
                                "HALO64/my copy.h64": (sd.RENAMED, False), "halo-n64-abcdefgh.tmp": (sd.UNFINISHED, True)})
        self.assertEqual({f.map for f in changes.replaced}, {A, B})
        self.assertEqual((changes.roms, changes.question), (["halo-sd.z64"], True))
        # (the new files are there: the good one stays)
        new = {m: pack(m)[:512] for m in (A, B)}
        changes, _ = self.rows(new=new)
        self.assertEqual(([f.map for f in changes.kept], [f.map for f in changes.replaced]), ([B], [A]))
        # a build without the ROM whose maps are files: its files belong to the one on the card
        changes, rows = self.rows(["halo-n64.z64"], ())
        self.assertNotIn(f"HALO64/{A}.h64", rows)
        self.assertEqual(rows[f"HALO64/{B}.h64"], ("no ROM on the card needs it", True))
        self.assertEqual(changes.replaced, [])

    def test_no_question_without_old_files(self):
        self.write(self.top, {**self.own, "halo-sd.z64": rom({A: "old"}), f"HALO64/{A}.h64": pack(A, "old")})
        changes, rows = self.rows()
        self.assertEqual((changes.question, rows), (False, {}))

    def test_another_rom_that_needs_a_file(self):
        other = {"Old/halo-sd.z64": rom({A: "old", C: "old", D: "old"}), f"HALO64/{A}.h64": pack(A, "old"),
                 f"HALO64/{C}.h64": pack(C, "old"), f"HALO64/{D}.h64": pack(D, "older")}
        self.write(self.top, other)
        changes, rows = self.rows()
        needs = os.path.join("Old", "halo-sd.z64") + " may need it"
        # (D has another key: it is of no use to that ROM)
        self.assertEqual(rows, {f"HALO64/{C}.h64": (needs, False), f"HALO64/{D}.h64": ("not in the new ROM", True)})
        self.assertEqual([r.held for r in changes.rows], [r.found.map == C for r in changes.rows])
        # its bytes in another order, or the first form of such a ROM: the same
        data, first = other["Old/halo-sd.z64"], rom("MP17-old\n", title="HALO 64 PC EXPANSION")
        (self.top / "Old/halo-sd.z64").unlink()
        for name, one, size in itertools.product(("a.z64", "b.v64", "c.n64"), (data, first), (1, 2, 4)):
            self.write(self.top, {name: in_groups(one, size)})
            _, rows = self.rows()
            # (the first form has one key for all: any of these files can be its own)
            self.assertEqual(rows, {f"HALO64/{C}.h64": (f"{name} may need it", False), f"HALO64/{D}.h64":
                                    ("not in the new ROM", True) if one is data else (f"{name} may need it", False)}, (name, size))
            self.assertEqual(self.way()[0], "HALO64-2")
            (self.top / name).unlink()
        # its list cannot be read, under its name or a copy's, or a folder of the card cannot: all may be needed
        for name, bytes_ in (("Old/halo-sd.v64", in_groups(data, 2)[:0x3004]), ("Old/halo-sd-abcdefgh.tmp", data[:0x3004]),
                             ("Old/halo-sd.z64", data[:0x3004])):
            self.write(self.top, {name: bytes_})
            changes, rows = self.rows()
            self.assertEqual({(r.held, r.tick) for r in changes.rows if r.found.map}, {(True, False)}, name)
            self.assertIn("may need it", rows[f"HALO64/{D}.h64"][0])
            (self.top / name).unlink()
        look = self.card().look()
        _, rows = self.rows(look=look)
        self.assertEqual({tick for _, tick in rows.values()}, {True})
        look.complete = False
        changes, rows = self.rows(look=look)
        self.assertEqual({(r.held, r.tick) for r in changes.rows}, {(True, False)})
        self.assertIn("not all of the card could be read", rows[f"HALO64/{D}.h64"][0])
        # (in any folder that is not the system's own, under any of a ROM's names)
        for name in ("$Games/a.z64", ".hidden/a.n64", ".Trash-backup/a.z64", "b/c/d/e.v64", ".a.z64", "a.rom"):
            self.write(self.top, {name: data})
            _, rows = self.rows()
            self.assertFalse(rows[f"HALO64/{C}.h64"][1], name)
            (self.top / name).unlink()
        for name in ("$RECYCLE.BIN/a.z64", ".Trash-1000/files/a.z64"):
            self.write(self.top, {name: data})
            self.assertTrue(self.rows()[1][f"HALO64/{C}.h64"][1], name)
        # another ROM's own folder is looked in too, and those beside HALO64 without a ROM
        self.write(self.top, {"Old/halo-sd.z64": rom({C: "old"}, "Old/maps"), f"Old/maps/{C}.h64": pack(C, "old"),
                              f"Old/maps/{D}.h64": pack(D), f"halo64-3/{D}.h64": pack(D), f"halo64-3/{C}.h64": pack(C, "old"), f"HALO64-mine/{D}.h64": pack(D)})
        _, rows = self.rows()
        self.assertEqual(rows[f"Old/maps/{C}.h64"], (needs, False))
        for folder in ("Old/maps", "halo64-3"):
            self.assertEqual(rows[f"{folder}/{D}.h64"], ("not in the new ROM", True))
        # (its key is right, but that ROM does not look there)
        self.assertEqual(rows[f"halo64-3/{C}.h64"], ("not in the new ROM", True))
        self.assertNotIn(f"HALO64-mine/{D}.h64", rows)

    def way(self, roms=None, maps=(A, B), look=None, **folders):
        """the folder that a build with this card gets for its maps, and the sentence about it"""
        card = self.card(**folders)
        card.make_way(look or card.look(), self.roms if roms is None else roms, maps)
        return card.maps_folder, card.note

    def test_a_folder_of_their_own(self):
        """a file that a ROM which stays may read is not replaced: the new files go beside it, and the ROM looks there"""
        old = {"Old/a.z64": rom({A: "old"}), f"HALO64/{A}.h64": pack(A, "old"), f"HALO64/{B}.h64": pack(B, "old")}
        self.write(self.top, old)
        folder, note = self.way()
        self.assertEqual(folder, "HALO64-2")
        self.assertRegex(note, f"to HALO64-2, a second maps folder .HALO64.{A}.h64: Old.a.z64 may need it.*leave both")
        self.assertEqual(self.way(maps_folder="Halo maps"), ("Halo maps", ""))
        # finished ROMs that look in HALO64 are not copied; those of a build with this card are, and nothing of the old one goes
        said = []
        with self.assertRaisesRegex(sd.CardError, f"{A}.h64: Old.a.z64 may need it. The new files would take its place"):
            self.copy(progress=lambda fraction, text: said.append(text))
        self.assertEqual((self.there(), [text for text in said if text.startswith("Copying")]), (old, []))
        self.write(self.made, {"halo-sd.z64": rom({A: "new", B: "new"}, "HALO64-2")})
        card = self.card()
        rows = card.changes(card.look(), self.roms, [A, B]).rows
        self.copy(delete=rows)
        new = {n.replace("HALO64/", "HALO64-2/"): data for n, data in self.new().items()}
        self.assertEqual(self.there(), {**old, **new})
        # the next build: the new ROM is replaced, so its own folder is free again; and a third one is not needed
        self.assertEqual(self.way()[0], "HALO64-2")
        for maps_folder in ("HALO64", "HALO64-2"):
            self.assertEqual(self.way(rom_folder="Games", maps_folder=maps_folder)[0], "HALO64-3")
        # the old ROM is gone: HALO64 again, and what is in the other one is old
        (self.top / "Old/a.z64").unlink()
        self.assertEqual(self.way(), ("HALO64", ""))
        self.assertEqual({n for n, (_, tick) in self.rows()[1].items() if tick}, {f"HALO64-2/{A}.h64", f"HALO64-2/{B}.h64"})

    def test_when_the_folder_is_taken(self):
        whole, cut = rom({A: "old", B: "old"}), rom({A: "old"})[:0x3004]
        for files, taken in (({"halo-sd.z64": whole, f"HALO64/{A}.h64": pack(A, "old")}, False),
                             ({f"HALO64/{A}.h64": pack(A, "old")}, False),
                             ({"Old/a.z64": whole, f"HALO64/{A}.h64": pack(A, "other")}, False),
                             ({"Old/a.z64": whole, f"HALO64/{A}.h64": pack(A, "old")[:-1]}, False),
                             ({"Old/a.z64": whole, f"HALO64/{C}.h64": pack(C, "old")}, False),
                             ({"Old/a.z64": whole, f"HALO64/{A}.h64": pack(A, "old")}, True),
                             ({"Old/a.z64": whole, f"HALO64/{A}.h64": pack(A, "old", version=3)}, True),
                             ({"Old/a.z64": whole, f"HALO64/{A}-abcdefgh.tmp": pack(A, "old")}, True),
                             ({"halo-sd-abcdefgh.tmp": whole, f"HALO64/{A}.h64": pack(A, "old")}, False),
                             ({"Old/halo-sd-abcdefgh.tmp": whole, f"HALO64/{A}.h64": pack(A, "old")}, True),
                             ({"Old/a.z64": cut, f"HALO64/{A}.h64": pack(A, "other")}, True),
                             ({"Old/a.z64": rom({A: "old"}, "Old/maps"), f"HALO64/{A}.h64": pack(A, "old")}, True),
                             ({f"HALO64/{A}.h64": pack(A)[:100]}, False),
                             # (without our first bytes it is not ours, whatever else is in it)
                             ({f"HALO64/{A}.h64": b""}, True), ({f"HALO64/{A}.h64": bytes(9000)}, True),
                             ({f"HALO64/{A}.h64": bytes(512) + b"mine"}, True),
                             ({f"HALO64/{A}.h64": b"who knows"}, True)):
            for p in sorted(self.top.rglob("*"), reverse=True):
                p.rmdir() if p.is_dir() else p.unlink()
            self.write(self.top, files)
            self.assertEqual(self.way()[0], "HALO64-2" if taken else "HALO64", [*files])
            if taken:
                before = self.there()
                with self.assertRaisesRegex(sd.CardError, "The new files would take its place"):
                    self.copy()
                self.assertEqual(self.there(), before)
            else:
                self.copy()
                self.assertEqual({n: self.there()[n] for n in self.new()}, self.new())
        # not all of the card could be read: any whole file may be needed
        self.write(self.top, {f"HALO64/{A}.h64": pack(A, "old")})
        look = self.card().look()
        look.complete = False
        folder, note = self.way(look=look)
        self.assertEqual(folder, "HALO64-2")
        self.assertIn("not all of the card could be read", note)
        # (a file, a link, or a folder with such files, has the next name)
        self.write(self.top, {"Old/a.z64": whole, "Old/b.z64": rom({A: "old"}, "HALO64-3"), "HALO64-2": b"mine", f"HALO64-3/{A}.h64": pack(A, "old"), "HALO64-4/notes.txt": b"mine"})
        self.assertEqual(self.way()[0], "HALO64-4")

    def test_a_rom_that_comes_after_the_question(self):
        """the yes was for a file that no ROM needed: it does not hold any more"""
        self.write(self.top, {f"HALO64/{C}.h64": pack(C, "old"), f"HALO64/{D}.h64": pack(D, "old")})
        changes, rows = self.rows()
        self.assertEqual({tick for _, tick in rows.values()}, {True})
        self.write(self.top, {"Old/halo-sd.z64": rom({C: "old"})})
        lines = self.copy(delete=changes.rows)
        self.assertIn("1 old file deleted", "\n".join(lines))
        self.assertRegex("\n".join(lines), f"{C}.h64 was not deleted: Old.halo-sd.z64 may need it")
        self.assertEqual({name for name in self.there() if name not in self.new()}, {"Old/halo-sd.z64", f"HALO64/{C}.h64"})
        # the ROM is there, but the second look does not come to it
        self.write(self.top, {f"HALO64/{D}.h64": pack(D, "old"), "Old/b.z64": rom({D: "old"})})
        card = self.card()
        look = card.look()
        look.roms, look.complete = [], True
        rows = card.changes(look, self.roms, [A, B]).rows
        with patch.object(sd, "LOOK_SECONDS", -1):
            lines = self.copy(delete=rows)
        self.assertIn(f"{D}.h64 was not deleted: perhaps needed", "\n".join(lines))
        self.assertIn(f"HALO64/{D}.h64", self.there())
        # (nor when the file's folder is not one of those that the second look goes to)
        self.write(self.top, {f"Mine/{D}.h64": pack(D, "old")})
        card = self.card(maps_folder="Mine")
        look = card.look()
        look.roms, look.complete = [], True
        rows = [r for r in card.changes(look, self.roms, [A, B]).rows if r.found.path.parent.name == "Mine"]
        self.assertEqual([r.tick for r in rows], [True])
        with patch.object(sd, "LOOK_SECONDS", -1):
            self.copy(delete=rows)
        self.assertIn(f"Mine/{D}.h64", self.there())
        (self.top / f"Mine/{D}.h64").unlink()
        (self.top / "Old/b.z64").unlink()
        # (without new ROMs too)
        self.write(self.top, {f"HALO64/{D}.h64": pack(D, "old")})
        card = self.card()
        rows = card.changes(card.look(), self.roms, [A, B]).rows
        self.assertEqual({(r.found.map, r.tick) for r in rows}, {(C, False), (D, True)})
        self.write(self.top, {"Old/b.z64": rom({D: "old"})})
        self.assertIn("b.z64 may need it", "\n".join(card.copy(self.made, [], rows, log=lambda text: None)))
        self.assertIn(f"HALO64/{D}.h64", self.there())

    def test_the_first_roms_with_maps_on_the_card(self):
        """PC Expansion's title, a list without names, files of version 3: a new build leaves them alone"""
        first = {"free play.z64": rom("MP17-first\n", title="HALO 64 PC EXPANSION"),
                 **{f"HALO64/{m}.h64": pack(m, "first", version=3) for m in (A, B, C)}}
        self.write(self.top, first)
        folder, note = self.way()
        self.assertEqual(folder, "HALO64-2")
        self.assertIn("free play.z64 may need it", note)
        self.assertEqual({(r.why, r.held) for r in self.rows(maps=(D,))[0].rows}, {("free play.z64 may need it", True)})
        self.write(self.made, {"halo-sd.z64": rom({A: "new", B: "new"}, folder)})
        self.copy()
        self.assertEqual({n: self.there().get(n) for n in first}, first)
        # the ROM is gone: they are old
        (self.top / "free play.z64").unlink()
        self.assertEqual(self.rows()[1][f"HALO64/{C}.h64"], (sd.OTHER, True))

    def test_a_rom_that_stays_after_a_stopped_copy(self):
        """its maps have only a copy's name; now the ROM goes to another folder, so the old one stays and needs them"""
        old = {"halo-sd.z64": rom({A: "old", B: "old"}), f"HALO64/{A}-abcdefgh.tmp": pack(A, "old"),
               # (the stop came after both names of this one)
               f"HALO64/{B}-abcdefgh.tmp": pack(B, "old"), f"HALO64/{B}.h64": pack(B)}
        self.write(self.top, old)
        folder, note = self.way(rom_folder="Games")
        self.assertEqual(folder, "HALO64-2")
        self.assertRegex(note, "-abcdefgh.tmp: halo-sd.z64 may need it, as .*.h64")
        self.write(self.made, {"halo-sd.z64": rom({A: "new", B: "new"}, folder)})
        card = self.card(rom_folder="Games", maps_folder=folder)
        rows = card.changes(card.look(), self.roms, [A, B]).rows
        self.assertEqual({(r.found.path.name, r.held) for r in rows},
                         {(f"{A}-abcdefgh.tmp", True), (f"{B}-abcdefgh.tmp", True), (f"{B}.h64", False)})
        # the new build of the stopped copy goes, and both files have their names again (B at the next look: its name is free now)
        card.copy(self.made, self.roms, rows, log=lambda text: None)
        new = {"Games/" * n.endswith("z64") + n.replace("HALO64/", "HALO64-2/"): data for n, data in self.new().items()}
        self.assertEqual(self.there(), {"halo-sd.z64": old["halo-sd.z64"], f"HALO64/{A}.h64": pack(A, "old"),
                                        f"HALO64/{B}.h64": pack(B, "old"), **new})

    def test_a_card_that_is_not_the_same_when_the_build_ends(self):
        """a ROM that comes to the card during the build, or a card that cannot all be read the second time"""
        old = {f"HALO64/{A}.h64": pack(A, "old"), f"HALO64/{B}.h64": pack(B, "old")}
        self.write(self.top, old)
        card = self.card()
        self.assertEqual(self.way()[0], "HALO64")
        self.write(self.top, {"Keep/a.z64": rom({A: "old"})})
        with self.assertRaisesRegex(sd.CardError, "Keep.a.z64 may need it. The new files would take its place"):
            card.copy(self.made, self.roms, log=lambda text: None)
        (self.top / "Keep/a.z64").unlink()
        with patch.object(sd, "LOOK_SECONDS", -1), self.assertRaisesRegex(sd.CardError, "not all of the card could be read"):
            card.copy(self.made, self.roms, log=lambda text: None)
        self.assertEqual(self.there(), old)
        card.copy(self.made, self.roms, log=lambda text: None)
        self.assertEqual(self.there(), self.new())

    def test_the_new_file_goes_and_the_old_one_has_its_name(self):
        """a card taken out while the names changed, then the new build given up"""
        lost = f"HALO64/{A}-abcdefgh.tmp"
        old = {"halo-sd.z64": rom({A: "old", B: "old"}), f"HALO64/{B}.h64": pack(B, "old")}
        self.write(self.top, {**old, lost: pack(A, "old"), f"HALO64/{A}.h64": pack(A)})
        card = self.card()
        changes = card.changes(card.look(), [])
        self.assertEqual({(r.found.path.name, r.why, r.tick) for r in changes.rows},
                         {(Path(lost).name, f"halo-sd.z64 may need it, as {A}.h64", False), (f"{A}.h64", "no ROM on the card needs it", True)})
        card.copy(self.made, [], [r for r in changes.rows if r.tick], log=lambda text: None)
        self.assertEqual(self.there(), {**old, f"HALO64/{A}.h64": pack(A, "old")})

    def test_a_file_that_lost_its_name(self):
        """a card taken out while the names changed: a whole file that has only a copy's name is not given up"""
        old = {"halo-sd.z64": rom({A: "old", B: "old"}), f"HALO64/{B}.h64": pack(B, "old")}
        lost = f"HALO64/{A}-abcdefgh.tmp"
        self.write(self.top, {**old, lost: pack(A, "old"), f"HALO64/{A}-bcdefghi.tmp": pack(A), f"HALO64/{C}-abcdefgh.tmp": pack(C)[:70000]})
        card = self.card()
        changes = card.changes(card.look(), [])
        rows = {card.name_on(r.found.path).replace(os.sep, "/"): (r.why, r.tick) for r in changes.rows}
        # (the other one has another key: no ROM can read it)
        self.assertEqual(rows, {lost: (f"halo-sd.z64 may need it, as {A}.h64", False), f"HALO64/{A}-bcdefghi.tmp": (sd.UNFINISHED, True),
                                f"HALO64/{C}-abcdefgh.tmp": (sd.UNFINISHED, True)})
        # the old files' question alone puts it right
        lines = card.copy(self.made, [], [r for r in changes.rows if r.tick], log=lambda text: None)
        self.assertRegex("\n".join(lines), f"HALO64.{A}.h64 has its name again")
        self.assertEqual(self.there(), {**old, f"HALO64/{A}.h64": pack(A, "old")})
        self.assertEqual(card.changes(card.look(), []).rows, [])
        # a new build comes: the names are all there afterwards, and what is left can go
        (self.top / f"HALO64/{A}.h64").rename(self.top / lost)
        changes, rows = self.rows()
        self.assertEqual(set(rows.values()), {(sd.UNFINISHED, True)})
        self.copy(delete=changes.rows)
        self.assertEqual(self.there(), self.new())

    def test_a_name_that_is_not_free(self):
        """whatever has it stays as it is"""
        old = {"a.z64": rom({A: "old", B: "old"}), f"HALO64/{A}-abcdefgh.tmp": pack(A, "old"), f"HALO64/{A}.h64": b"who knows",
               f"HALO64/{B}-abcdefgh.tmp": pack(B, "old"), f"HALO64/{B}.h64": pack(B)}
        self.write(self.top, old)
        self.assertEqual(self.card().copy(self.made, [], log=lambda text: None), [])
        self.assertEqual(self.there(), old)

    def test_a_rom_that_lost_its_name(self):
        lost = "halo-sd-abcdefgh.tmp"
        self.write(self.top, {lost: rom({A: "old"}), f"HALO64/{A}.h64": pack(A, "old"), "halo-n64-abcdefgh.tmp": b""})
        card = self.card()
        rows = {r.found.path.name: (r.why, r.tick) for r in card.changes(card.look(), []).rows}
        self.assertEqual(rows[lost], ("there is no halo-sd.z64: this may be it", False))
        # (a named ROM's own files are not in the list; this one's are, so that one sees why they stay)
        self.assertNotIn(True, [tick for name, (_, tick) in rows.items() if name.endswith(".h64")])
        self.assertEqual(rows["halo-n64-abcdefgh.tmp"], (sd.UNFINISHED, True))
        self.assertEqual(self.rows()[1][lost], (sd.UNFINISHED, True))

    def test_a_card_folder_that_cannot_be_read(self):
        self.write(self.top, {f"HALO64/{C}.h64": pack(C), "closed/a.z64": b""})
        scandir = os.scandir

        def closed(path):
            if str(path).endswith("closed"):
                raise PermissionError(13, "Permission denied")
            return scandir(path)

        with patch.object(sd.os, "scandir", closed):
            look = self.card().look()
        self.assertFalse(look.complete)

    def test_a_file_that_is_none_of_ours_under_a_maps_name(self):
        """never replaced, never deleted: a sentence names it"""
        foreign = {f"HALO64/{A}.h64": b"who knows", f"HALO64/{C}.h64": bytes(512) + b"mine", f"HALO64/{D}.h64": b""}
        self.write(self.top, foreign)
        folder, note = self.way()
        self.assertEqual(folder, "HALO64-2")
        self.assertIn(f"{A}.h64: damaged, or not a file of Halo 64", note)
        with self.assertRaisesRegex(sd.CardError, f"{A}.h64: damaged, or not a file of Halo 64. The new files would take its place"):
            self.copy()
        self.assertEqual(self.there(), foreign)
        card = self.card()
        rows = card.changes(card.look(), []).rows
        self.assertEqual({(r.found.map, r.why, r.held, r.tick) for r in rows},
                         {(m, "damaged, or not a file of Halo 64", True, False) for m in (A, C, D)})
        # (nor with a yes, however it came about)
        lines = card.copy(self.made, [], rows, log=lambda text: None)
        self.assertEqual(len([line for line in lines if "was not deleted: damaged, or not a file" in line]), 3)
        self.assertEqual(len(card.delete([r.found for r in rows], log=lambda text: None)[1]), 3)
        self.assertEqual(self.there(), foreign)

    def test_what_changes_between_the_look_and_the_change(self):
        """one fresh look just before: a ROM that comes while the files are copied, a file that is good again after the question"""
        old = {f"HALO64/{A}.h64": pack(A, "old"), f"HALO64/{B}.h64": pack(B, "old"), "halo-sd.z64": rom({A: "old", B: "old"})}
        self.write(self.top, old)

        def comes(text):
            if "copied and compared" in text:
                self.write(self.top, {"Keep/a.z64": old["halo-sd.z64"]})

        with self.assertRaisesRegex(sd.CardError, "Keep.a.z64 may need it"):
            self.card().copy(self.made, self.roms, log=comes)
        self.assertEqual(self.there(), {**old, "Keep/a.z64": old["halo-sd.z64"]})
        path = self.top / f"HALO64/{C}.h64"
        bad = bytearray(pack(C, "old"))
        bad[-1] ^= 1
        self.write(self.top, {f"HALO64/{C}.h64": bytes(bad), "Keep/a.z64": rom({C: "old"})})
        card, status = self.card(), path.stat()
        rows = card.changes(card.look(), []).rows
        self.assertEqual([(r.why, r.tick) for r in rows], [(sd.DAMAGED, True)])
        path.write_bytes(pack(C, "old"))
        os.utime(path, ns=(status.st_atime_ns, status.st_mtime_ns))
        self.assertIn(f"{C}.h64 was not deleted: it has changed", "\n".join(card.copy(self.made, [], rows, log=lambda text: None)))
        self.assertEqual(path.read_bytes(), pack(C, "old"))

    def test_only_what_was_shown_and_is_the_same_is_deleted(self):
        self.write(self.top, {**self.own, f"HALO64/{C}.h64": pack(C), f"HALO64/{D}.h64": pack(D), f"HALO64/{B}.h64": pack(B)})
        card = self.card()
        found = {f.map: f for f in card.look().files}
        # a file that changed after the look, one that is not ours (however it came into the list), one that is gone
        (self.top / f"HALO64/{D}.h64").write_bytes(pack(D, "changed"))
        (self.top / f"HALO64/{B}.h64").unlink()
        own = []
        for name in self.own:
            status = (self.top / name).stat()
            own.append(sd.Found(self.top / name, status.st_size, status.st_mtime_ns, sd.DAMAGED, "x", header=self.own[name][:512]))
        deleted, left = card.delete([*found.values(), *own], log=lambda text: None)
        self.assertEqual([f.map for f in deleted], [C])
        self.assertEqual(len(left), 2 + len(own))
        self.assertEqual(self.there(), {**self.own, f"HALO64/{D}.h64": pack(D, "changed")})
        # (what has just been copied is never deleted)
        path = self.top / f"HALO64/{D}.h64"
        deleted, left = card.delete([sd.read_pack(path, KNOWN)], {path}, log=lambda text: None)
        self.assertEqual((deleted, len(left)), ([], 1))

    def test_a_link_is_not_followed(self):
        target = self.root / "elsewhere.h64"
        target.write_bytes(pack(C))
        (self.top / "HALO64").mkdir()
        try:
            (self.top / "HALO64" / f"{C}.h64").symlink_to(target)
        except (OSError, NotImplementedError) as error:
            self.skipTest(str(error))
        if not (self.top / "HALO64" / f"{C}.h64").is_file():
            self.skipTest("no links here")
        self.assertEqual(self.card().look().files, [])
        found = sd.read_pack(self.top / "HALO64" / f"{C}.h64", KNOWN)
        self.assertEqual(self.card().delete([found], log=lambda text: None)[0], [])
        self.assertTrue(target.is_file())

    def test_a_folder_goes_only_when_it_is_empty(self):
        """the earlier folder of the maps, not the one in use, not the card"""
        def left_after(files, **folders):
            for p in sorted(self.top.rglob("*"), reverse=True):
                p.unlink() if p.is_file() else p.rmdir()
            self.write(self.top, files)
            card = self.card(**folders)
            card.delete(card.look().files, log=lambda text: None)
            return {p.relative_to(self.top).as_posix() for p in self.top.rglob("*")}
        file = {f"HALO64/{C}.h64": pack(C)}
        self.assertEqual(left_after(file, maps_folder="Halo"), set())
        self.assertEqual(left_after(file), {"HALO64"})
        self.assertEqual(left_after({**file, "HALO64/mine": b""}, maps_folder="Halo"), {"HALO64", "HALO64/mine"})
        (self.top / "HALO64" / "mine").unlink()
        self.assertEqual(left_after({f"{C}.h64": pack(C)}, maps_folder=""), set())
        self.write(self.top, {f"{C}.h64": pack(C)})
        self.card().delete([sd.read_pack(self.top / f"{C}.h64", KNOWN)], log=lambda text: None)
        self.assertEqual((self.top.is_dir(), list(self.top.iterdir())), (True, []))

    def test_the_words(self):
        self.write(self.top, {"halo-sd.z64": rom({A: "old"}), f"HALO64/{A}.h64": pack(A)[:99999], f"HALO64/{B}.h64": pack(B, "old")})
        changes, _ = self.rows()
        self.assertEqual(sd.changes_text(self.card(), changes), [
            f"2 map files are replaced if the new build's differ. 1 is damaged ({A}).",
            "halo-sd.z64 on the card is replaced. The old one stays until the new one is copied and checked.",
            "No other file on the card is touched."])
        # (without a build: the new files are there, but not yet compared)
        changes, _ = self.rows(new={m: pack(m)[:512] for m in (A, B)})
        self.assertIn("halo-sd.z64 on the card is replaced if the new one differs.", sd.changes_text(self.card(), changes)[1])


class Folders(CardTest):
    def test_a_folder_of_the_card(self):
        for text, folder in (("", ""), (str(self.top), ""), ("Games", "Games"), ("Games/My Halo/", "Games/My Halo"),
                             (str(self.top / "Games" / "N64"), "Games/N64"), ("./Games", "Games"), (" Games ", "Games")):
            self.assertEqual(sd.folder_on(self.top, text), folder, text)
        for text in ("../x", "a/../../b", str(self.root / "made"), "a:b", "what?", "dot./x", "a|b", 'a"b', "a\nb"):
            with self.assertRaises(sd.CardError, msg=text):
                sd.folder_on(self.top, text)
        # (the flash cart reads any name of a ROM's folder, the game not)
        self.assertEqual(sd.folder_on(self.top, "Spiele/Übung"), "Spiele/Übung")
        for text in ("Spiele/Übung", "x" * 101):
            with self.assertRaisesRegex(sd.CardError, "The game cannot read the folder"):
                sd.folder_on(self.top, text, maps=True)
        self.assertEqual(sd.folder_on(self.top, "x" * 100, maps=True), "x" * 100)

    def test_the_games_own_numbers(self):
        """the folder's name and its longest path are the program's (n64_pack.h), and so are the ROM's title and the list's room"""
        header = (Path(rb.REPO) / "port/n64/src/n64_pack.h").read_text()
        self.assertIn(f'#define N64_PACK_FOLDER "{map_pack.FOLDER}"\n', header)
        self.assertIn(f"#define N64_PACK_FOLDER_LENGTH {map_pack.FOLDER_LENGTH}\n", header)
        self.assertEqual(rb.SD_FOLDER, map_pack.FOLDER)
        maps = [*XBOX, *PC_MAPS]
        text = map_pack.base_text(dict.fromkeys(maps, "MP17-0123456789abcdef"), dict.fromkeys(maps, 2797064), "x" * 100)
        self.assertLess(len(text), 1024)
        with self.assertRaises(SystemExit):
            map_pack.base_text(dict.fromkeys([f"map{i}" for i in range(40)], "MP17-0123456789abcdef"),
                               dict.fromkeys([f"map{i}" for i in range(40)], 2797064))

    @unittest.skipIf(sys.platform == "win32", "macOS and Linux")
    def test_the_systems_list_of_disks(self):
        mac = ("/dev/disk3s1s1 on / (apfs, sealed, local, read-only, journaled)\ndevfs on /dev (devfs, local, nobrowse)\n"
               "/dev/disk16s1 on /Volumes/HALO 64 (2) (msdos, local, nodev, noowners, fskit)\n"
               "map auto_home on /System/Volumes/Data/home (autofs, automounted, nobrowse)\n")
        done = subprocess.CompletedProcess([], 0, mac, "")
        with patch.object(sd.sys, "platform", "darwin"), patch.object(sd.subprocess, "run", return_value=done):
            self.assertEqual(sd.mounts(), {Path("/"): ("apfs", "/dev/disk3s1s1"), Path("/dev"): ("devfs", "devfs"),
                                           Path("/Volumes/HALO 64 (2)"): ("msdos", "/dev/disk16s1"),
                                           Path("/System/Volumes/Data/home"): ("autofs", "map auto_home")})
        linux = "/dev/sda1 / ext4 rw 0 0\n/dev/sdb1 /media/me/HALO\\04064 exfat rw,nosuid 0 0\n/dev/sdc1 /boot/efi vfat rw 0 0\n"
        with patch.object(sd.sys, "platform", "linux"), patch.object(sd.Path, "read_text", return_value=linux):
            self.assertEqual(sd.mounts(), {Path("/"): ("ext4", "/dev/sda1"), Path("/media/me/HALO 64"): ("exfat", "/dev/sdb1"),
                                           Path("/boot/efi"): ("vfat", "/dev/sdc1")})
            with patch.object(sd, "volume_at", side_effect=lambda top, mark: top):
                self.assertEqual(sd.cards(), [Path("/media/me/HALO 64")])

    def test_this_computers_cards(self):
        """whatever is in: no error, and each is a disk's top"""
        for volume in sd.cards():
            self.assertEqual(sd.volume_at(volume.top).name, volume.name)
            self.assertIn(volume.name or "SD card", volume.label())
        self.assertIsNone(sd.volume_at(self.top))
        self.assertIsNotNone(sd.volume_at(sd.disk_of(self.top)))

    @unittest.skipIf(sys.platform == "win32", "macOS and Linux")
    def test_two_cards_of_one_size(self):
        """what tells them apart is the number that each got when it was formatted"""
        ids = {}
        with patch.object(sd.os.path, "ismount", side_effect=lambda path: Path(path) in (self.top, Path("/"))), \
                patch.object(sd, "mounts", return_value={self.top: ("exfat", "/dev/sdb1")}), \
                patch.object(sd, "disk_sizes", return_value=(32 << 30, 1 << 30)), \
                patch.object(sd, "disk_id", side_effect=lambda device: ids.get(device, "")):
            self.assertFalse(sd.volume_at(self.top).numbered)
            ids["/dev/sdb1"] = "1234-ABCD"
            card = self.card()
            self.assertTrue(card.disk.numbered)
            card.check_there()
            ids["/dev/sdb1"] = "5678-ABCD"
            with self.assertRaisesRegex(sd.CardError, "Another card is in"):
                card.copy(self.made, self.roms, log=lambda text: None)
        self.assertEqual(self.there(), {})


    def test_a_card_without_a_number(self):
        """two of one size cannot be told apart: what is there must be what the player was asked about"""
        self.write(self.top, {"halo-n64.z64": rom({}, title="HALO N64")[:300], f"HALO64/{A}.h64": pack(A, "old")})
        volume_at = sd.volume_at

        def no_number(top, mark=True):
            volume = volume_at(top, mark)
            return volume and dataclasses.replace(volume, numbered=False)

        with patch.object(sd, "volume_at", side_effect=no_number):
            for another in ({f"HALO64/{A}.h64": pack(A, "other")}, {f"HALO64/{B}.h64": pack(B, "other")},
                            {"halo-n64.z64": rom({}, title="HALO N64")[:400]}):
                card = self.card()
                card.look()
                self.write(self.top, another)
                before = self.there()
                for _ in range(2):
                    with self.assertRaisesRegex(sd.CardError, "not those that you were asked about"):
                        card.copy(self.made, self.roms, log=lambda text: None)
                    self.assertEqual(self.there(), before)
            # (asked again, and a player's own files do not matter)
            card.look()
            self.write(self.top, {"notes.txt": b"mine"})
            card.copy(self.made, self.roms, log=lambda text: None)
        self.assertEqual(self.there(), {**self.new(), "notes.txt": b"mine"})


class Kept(CardTest):
    def test_roms_that_are_saved_nowhere_else(self):
        work = self.root / "work"
        folder = sd.new_kept(work, self.roms)
        self.write(folder, {name: data for name, data in self.new().items() if name != "halo-sd.z64"})
        self.assertEqual(sd.kept_builds(work), [])
        self.write(folder, self.new())
        # (a disk that is full by then: the list is there already)
        with patch.object(sd.Path, "write_text", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            sd.keep(folder)
        self.assertEqual(sd.kept_builds(work), [(folder, self.roms)])
        out = self.root / "out"
        self.write(out, {"mine.txt": b"mine", f"HALO64/{C}.h64": pack(C)})
        sd.save_kept(folder, self.roms, out)
        self.assertEqual({p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file()},
                         {**self.new(), "mine.txt": b"mine", f"HALO64/{C}.h64": pack(C)})
        # (nothing but such a folder is ever removed)
        sd.drop_kept(out)
        self.assertTrue(out.is_dir())
        sd.drop_kept(folder)
        self.assertEqual((sd.kept_builds(work), folder.exists()), ([], False))
        for text in ("", "[1]", "{}", '["../x"]'):
            broken = sd.new_kept(work, [])
            (broken / sd.LIST).write_text(text)
            self.assertEqual(sd.kept_builds(work), [], text)

    def test_saved_nothing_is_replaced(self):
        """whoever's file it is: an older ROM there, or on a card, can need it"""
        folder = sd.new_kept(self.root / "work", self.roms)
        self.write(folder, self.new())
        for number, (name, data) in enumerate((("halo-n64.z64", b"mine"), (f"HALO64/{A}.h64", b"mine"), (f"HALO64/{B}.h64", pack(B, "old")),
                                               ("halo-sd.z64", rom({A: "old"})))):
            out = self.root / f"out {number}"
            self.write(out, {name: data})
            with self.assertRaisesRegex(rb.BuildError, "is there already. Choose a folder without"):
                sd.save_kept(folder, self.roms, out)
            self.assertEqual({p.relative_to(out).as_posix(): p.read_bytes() for p in out.rglob("*") if p.is_file()}, {name: data})

    def test_stopped_after_the_last_rom(self):
        """an error or Ctrl-C while the build puts its work files away: the ROMs are finished"""
        for files, stays in ((self.new(), True), ({"halo-n64.z64": self.new()["halo-n64.z64"]}, False), ({}, False)):
            args = argparse.Namespace(sd_card=self.top, sd_only=True, output=None, sd_rom_folder="", sd_maps_folder="HALO64", pc_source=None)
            said = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said):
                job = sd.InTerminal(args, ["sd_maps", "multiplayer"], self.root / "work")
                with self.assertRaises(KeyboardInterrupt), job.kept_or_gone():
                    self.write(job.output, files)
                    raise KeyboardInterrupt
            self.assertEqual(f"saved in {job.output}. To copy them later: " in said.getvalue(), stays)
            self.assertEqual((job.output.exists(), len(sd.kept_builds(self.root / "work"))), (stays, int(stays)))
            sd.drop_kept(job.output)

    def test_saved_where_they_wait(self):
        """that folder goes afterwards, so nothing is saved, or copied, into it"""
        folder = sd.new_kept(self.root / "work", self.roms)
        self.write(folder, self.new())
        for output in (folder, folder / "deep" / "er", folder / "HALO64"):
            with self.assertRaisesRegex(rb.BuildError, "is a folder where finished ROMs wait"):
                sd.save_kept(folder, self.roms, output)
        (folder / "card").mkdir()
        with self.assertRaisesRegex(sd.CardError, "is a folder where finished ROMs wait"):
            sd.Card(folder / "card").copy(folder, self.roms, log=lambda text: None)
        # (or with one of the card's two folders: the copy would find its own source there, all good)
        for rom_folder, maps_folder in ((folder.name, "HALO64"), ("", f"{folder.name}/HALO64")):
            self.write(folder, {"halo-sd.z64": rom({A: "new", B: "new"}, maps_folder)})
            with self.assertRaisesRegex(sd.CardError, "is a folder where finished ROMs wait"):
                sd.Card(folder.parent, rom_folder).copy(folder, self.roms, log=lambda text: None)
        self.assertEqual({p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}, {*self.new(), sd.PLAN})

    def test_two_builds_wait(self):
        """the ROMs of one do not go where the other's wait: that folder goes when the card has its own"""
        work, campaign = self.root / "work", rom({}, title="HALO 64 CAMPAIGN")
        first, second = (sd.new_kept(work, [name]) for name in ("halo-n64.z64", "halo-campaign.z64"))
        self.write(first, {"halo-n64.z64": self.new()["halo-n64.z64"]})
        self.write(second, {"halo-campaign.z64": campaign})
        for folder in (first, second):
            sd.keep(folder)
        with self.assertRaisesRegex(rb.BuildError, "is a folder where finished ROMs wait"):
            sd.save_kept(second, ["halo-campaign.z64"], first)
        args = argparse.Namespace(sd_card=None, sd_only=False, output=first, sd_rom_folder="", sd_maps_folder="HALO64", pc_source=None)
        with self.assertRaisesRegex(sd.CardError, "is a folder where finished ROMs wait"):
            sd.InTerminal(args, ["campaign"], work)
        # (put there by hand: what is not in its list stays)
        other = {"halo-campaign.z64": campaign, f"HALO64/{A}.h64": pack(A)}
        self.write(first, other)
        sd.drop_kept(first)
        self.assertEqual({p.relative_to(first).as_posix(): p.read_bytes() for p in first.rglob("*") if p.is_file()}, other)
        self.assertEqual(sd.kept_builds(work), [(second, ["halo-campaign.z64"])])

    def test_something_else_among_them(self):
        """only what a build puts there goes"""
        folder = sd.new_kept(self.root / "work", [*self.roms, "halo-campaign.z64"])
        mine = {"notes.txt": b"mine", "HALO64/my map.h64": b"mine", "HALO64/deep/a.h64": b"mine",
                # (a map's or a ROM's name, but not our first bytes; ours, but the player gave it a name)
                f"HALO64/{D}.h64": b"mine", f"HALO64/{C}.h64": bytes(600), "halo-campaign.z64": b"mine", "HALO64/my copy.h64": pack(C),
                "my halo.z64": rom({A: "x"})}
        self.write(folder, {**self.new(), "halo-sd-abcdefgh.tmp": rom({A: "x"})[:9000], **mine})
        sd.drop_kept(folder)
        self.assertEqual({p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}, set(mine))
        self.assertEqual(sd.kept_builds(self.root / "work"), [])
        # (and not a folder that only has such a name)
        self.write(self.root / "kept-mine", self.new())
        sd.drop_kept(self.root / "kept-mine")
        self.assertTrue((self.root / "kept-mine/halo-sd.z64").is_file())

    def test_no_room_to_save_them(self):
        folder = sd.new_kept(self.root / "work", self.roms)
        self.write(folder, self.new())
        with patch.object(sd, "copy_and_compare", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            with self.assertRaisesRegex(rb.BuildError, "could not be saved in .*No space left"):
                sd.save_kept(folder, self.roms, self.root / "out")
        self.assertEqual([p for p in (self.root / "out").rglob("*") if p.is_file()], [])
        self.assertEqual({p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}, {*self.new(), sd.PLAN})

    def test_a_list_that_cannot_be_finished_loses_no_rom(self):
        args = argparse.Namespace(sd_card=self.top, sd_only=True, output=None, sd_rom_folder="", sd_maps_folder="HALO64", pc_source=None)
        with contextlib.redirect_stdout(io.StringIO()):
            job = sd.InTerminal(args, ["sd_maps", "multiplayer"], self.root / "work")
            with patch.object(sd.os, "replace", side_effect=OSError(errno.EIO, "Input/output error")):
                with job.kept_or_gone():
                    self.write(job.output, self.new())
            self.assertTrue(sd.is_kept(job.output))
            # (found again by the next window)
            self.assertEqual(sd.kept_builds(self.root / "work"), [(job.output, job.roms)])
            self.assertEqual((job.output / "halo-sd.z64").read_bytes(), self.new()["halo-sd.z64"])
            job.copy()
        self.assertEqual((self.there(), job.output.exists()), (self.new(), False))


class CommandLine(CardTest):
    def run_line(self, *line, answers=(), cartridges=("sd_maps", "multiplayer"), build=None):
        """the options, then a build that puts the ROMs in its folder: (what was printed, how it ended)"""
        parser = argparse.ArgumentParser()
        parser.add_argument("-o", "--output", type=Path)
        parser.add_argument("--pc-source")
        sd.add_options(parser)
        said, answers = io.StringIO(), list(answers)

        def answer(text):
            said.write(text + "\n")
            return answers.pop(0)

        terminal = patch.object(sys, "stdin", type("Terminal", (), {"isatty": lambda self: bool(answers)})())
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said), terminal, patch("builtins.input", answer):
            try:
                args = parser.parse_args([str(a) for a in line])
                sd.check_options(parser, args, cartridges)
                job = sd.InTerminal(args, cartridges, self.root / "work")
                self.folder = job.output
                with job.kept_or_gone():
                    if build:
                        build(job)
                    self.write(job.output, self.new())
                job.copy()
                end = 0
            except (rb.BuildError, SystemExit) as error:
                end = str(error)
        self.assertEqual(answers, [])
        return said.getvalue(), end

    def test_without_a_card_as_before(self):
        said, end = self.run_line("-o", self.root / "out")
        self.assertEqual((said, end, self.there()), ("", 0, {}))
        self.assertIn("the following arguments are required: -o/--output", self.run_line()[0])

    def test_both_places(self):
        self.write(self.top, {**self.own, f"HALO64/{PC_MAPS[0]}.h64": pack(PC_MAPS[0])})
        # (nobody there to say yes, a no, a yes)
        for answers, left in (((), 1), (("",), 1), (("n",), 1), (("y",), 0)):
            said, end = self.run_line("-o", self.root / "out", "--sd-card", self.top, answers=answers)
            self.assertEqual(end, 0)
            self.assertIn(f"{PC_MAPS[0]}.h64", said)
            self.assertEqual(self.there(), {**self.own, **self.new(), **({f"HALO64/{PC_MAPS[0]}.h64": pack(PC_MAPS[0])} if left else {})})
        self.assertTrue((self.root / "out/halo-sd.z64").is_file())

    def test_the_card_alone(self):
        said, end = self.run_line("--sd-card", self.top, "--sd-only")
        self.assertEqual((end, self.there()), (0, self.new()))
        self.assertFalse(self.folder.exists())
        for line, words in ((("--sd-only",), "--sd-only needs --sd-card"),
                            (("--sd-only", "--sd-card", self.top, "-o", "x"), "leave out -o"),
                            (("--sd-card", self.top), "required: -o/--output")):
            self.assertIn(words, self.run_line(*line)[0])
        self.assertIn("leave out --sd-only", self.run_line("--sd-card", self.top, "--sd-only", cartridges=("online",))[0])

    def test_the_card_alone_and_the_copy_fails(self):
        """the ROMs stay until a copy is good; the command that it names copies them later"""
        def pulled(job):
            self.top.rename(self.root / "pulled")
        said, end = self.run_line("--sd-card", self.top, "--sd-only", build=pulled)
        self.assertIn("The ROMs are finished and saved in", said)
        self.assertIn("python3 -m tools.n64.sd_card", end)
        self.assertEqual(sd.kept_builds(self.root / "work"), [(self.folder, ["halo-sd.z64", "halo-n64.z64"])])
        (self.root / "pulled").rename(self.top)
        # (a player's folder with such a name and list is not the builder's: it stays)
        backup = self.root / "kept-backup"
        shutil.copytree(self.folder, backup)
        for folder in (backup, self.folder):
            with patch.object(sys, "argv", ["sd_card", str(folder), str(self.top)]), contextlib.redirect_stdout(io.StringIO()), \
                    patch.object(sd, "default_work_folder", return_value=self.root / "work"):
                sd.main()
        self.assertEqual(self.there(), self.new())
        self.assertEqual([sorted(p.name for p in backup.iterdir()), self.folder.exists()],
                         [["HALO64", "halo-n64.z64", "halo-sd.z64", "roms.json"], False])
        # somebody is there: again, until it is right
        self.top.rename(self.root / "pulled")
        self.top.mkdir()
        def back(text):
            (self.root / "pulled").rename(self.top)
            return ""
        out = []

        def there(card):
            if out:
                raise sd.CardError(out.pop())

        with patch.object(sd.Card, "check_there", there):
            said, end = self.run_line("--sd-card", self.top, "--sd-only", answers=("",), build=lambda job: out.append("The card is no longer there"))
        self.assertIn("The card is no longer there", said)
        self.assertEqual((end, self.there()), (0, self.new()))
        self.assertFalse(self.folder.exists())

    def test_another_card_during_the_build(self):
        marks = ["1"]
        with patch.object(sd, "volume_at", side_effect=lambda top, mark=True: sd.Volume(self.top, "", "exfat", marks[0])):
            _, end = self.run_line("-o", self.root / "out", "--sd-card", self.top, build=lambda job: marks.__setitem__(0, "2"))
        self.assertIn("To copy them later", end)
        self.assertEqual(self.there(), {})

    def test_a_rom_under_another_roms_name(self):
        """what it is counts: its maps on the card are not old"""
        sd_rom = (self.made / "halo-sd.z64").read_bytes()
        there = {"halo-n64.z64": sd_rom, **{f"HALO64/{m}.h64": pack(m) for m in (A, B)}}
        self.write(self.top, there)
        self.write(self.made, {"halo-n64.z64": sd_rom})
        for source in (self.top, self.made):
            with self.assertRaisesRegex(sd.CardError, "halo-n64.z64 is the ROM that has its maps on the card: call it halo-sd.z64"):
                sd.look_and_ask(self.card(), source, ["halo-n64.z64"])
            with self.assertRaisesRegex(sd.CardError, "call it halo-sd.z64"):
                self.card().copy(source, ["halo-n64.z64"], log=lambda text: None)
        self.assertEqual(self.there(), there)
        # (a good one that only has its own name: the card onto itself changes nothing)
        (self.top / "halo-n64.z64").rename(self.top / "halo-sd.z64")
        there = self.there()
        self.assertEqual(sd.look_and_ask(self.card(), self.top, ["halo-sd.z64"]), [])
        self.card().copy(self.top, ["halo-sd.z64"], log=lambda text: None)
        self.assertEqual(self.there(), there)

    def test_a_folder_on_a_card_is_not_the_card(self):
        """ROMs outside it would not be seen, and the game looks from the card's top"""
        (self.top / "Games").mkdir()
        for system, card in (("exfat", True), ("msdos", True), ("FAT32", True), ("fuseblk", True), ("apfs", False), ("ntfs", False), ("", False)):
            def volume(folder, mark=True):
                return sd.Volume(self.top, "CARD", system, "1") if Path(folder) == self.top else None
            with patch.object(sd, "volume_at", side_effect=volume), patch.object(sd, "disk_of", return_value=self.top):
                self.assertIsNone(sd.card_around(self.top))
                self.assertEqual(sd.card_around(self.top / "Games"), volume(self.top) if card else None)
                if card:
                    sd.Card(self.top, "Games")
                    with self.assertRaisesRegex(sd.CardError, "Games is a folder on the card .*card. Choose the card itself"):
                        sd.Card(self.top / "Games")
                else:
                    sd.Card(self.top / "Games")

    def test_another_card_in_the_middle(self):
        """nothing is removed there, and nothing gets its name back: it is not our card"""
        old = {"halo-sd.z64": rom({A: "old", B: "old"}), f"HALO64/{A}.h64": pack(A, "old"), f"HALO64/{B}.h64": pack(B, "old")}
        replace = os.replace
        for before, moment in itertools.product((old, {}), ("Copying halo-n64", "Checking halo-sd", 1, 2, 3, 4, 7, "last")):
            # (four new names; over the old set three old ones too)
            if moment == 7 and not before:
                continue
            for p in sorted(self.top.rglob("*"), reverse=True):
                p.rmdir() if p.is_dir() else p.unlink()
            self.write(self.top, before)
            marks, there, count = ["1"], {}, [0]

            def swap():
                marks[0] = "2"
                for p in self.top.rglob("*.tmp"):
                    # (Windows: not the one that is just read)
                    with contextlib.suppress(PermissionError):
                        p.write_bytes(b"mine")
                there.update(self.there())

            def progress(fraction, text):
                if str(moment) in text and marks[0] == "1":
                    swap()
                    raise OSError(errno.EIO, "Input/output error")

            def counted(source, target):
                count[0] += 1
                if count[0] == moment:
                    swap()
                    raise OSError(errno.EIO, "Input/output error")
                replace(source, target)
                # (the ROM is the last of the names)
                if moment == "last" and Path(target) == self.top / "halo-sd.z64":
                    swap()

            with patch.object(sd, "volume_at", side_effect=lambda top, mark=True: sd.Volume(self.top, "", "exfat", marks[0])), \
                    patch.object(rb.os, "replace", side_effect=counted), self.assertRaisesRegex(sd.CardError, "Another card is in"):
                self.card().copy(self.made, self.roms, log=lambda text: None, progress=progress)
            self.assertEqual(marks[0], "2", moment)
            self.assertEqual(self.there(), there, (len(before), moment))
        # (nor an empty folder of the same name)
        for p in self.top.rglob("*.tmp"):
            p.unlink()
        self.assertTrue((self.top / "HALO64").is_dir())
        card = self.card()
        with patch.object(sd, "volume_at", return_value=sd.Volume(self.top, "", "exfat", "2")):
            for name in ("HALO64", "Games"):
                (self.top / name).mkdir(exist_ok=True)
            self.assertEqual(card.remove([self.top / "halo-sd.z64"], [self.top / "Games"]),
                             {self.top / "halo-sd.z64": f"Another card is in ({self.top})"})
        self.assertTrue((self.top / "Games").is_dir())

    def test_the_computers_folder_is_on_the_card(self):
        """no build: it would delete there before anyone is asked"""
        old = {f"HALO64/{PC_MAPS[0]}.h64": pack(PC_MAPS[0])}
        self.write(self.top, old)
        built = []
        _, end = self.run_line("-o", self.top, "--sd-card", self.top, build=built.append)
        self.assertIn("is on the card", end)
        self.assertEqual((built, self.there()), ([], old))

    def test_a_build_that_fails_keeps_nothing(self):
        def failing(job):
            raise rb.BuildError("the build failed")
        _, end = self.run_line("--sd-card", self.top, "--sd-only", build=failing)
        self.assertEqual((end, self.folder.exists(), self.there()), ("the build failed", False, {}))

    def test_a_full_card_stops_before_the_build(self):
        built = []
        for free, end in (((128 << 20) + len(XBOX) * sd.MAP_ROOM - 1, "The card has"), ((128 << 20) + len(XBOX) * sd.MAP_ROOM, "0")):
            with patch.object(sd, "disk_sizes", return_value=(1 << 30, free)):
                said = self.run_line("-o", self.root / "out", "--sd-card", self.top, build=built.append)[1]
            self.assertIn(end, str(said))
        self.assertEqual(len(built), 1)

    def test_another_rom_that_needs_its_maps(self):
        """a folder of their own, and the program that builds the ROM is told it"""
        old = {"Old/halo-sd.z64": rom({A: "old"}), f"HALO64/{A}.h64": pack(A, "old")}
        self.write(self.top, old)

        def build(job):
            self.write(self.made, {"halo-sd.z64": rom({A: "new", B: "new"}, job.maps_folder)})

        said, end = self.run_line("-o", self.root / "out", "--sd-card", self.top, build=build)
        self.assertRegex(said, "The new maps go to HALO64-2, a second maps folder .HALO64.*Old.halo-sd.z64 may need it.*leave both on the card")
        self.assertIn("HALO64-2 is a second maps folder: this halo-sd.z64 looks there, HALO64 belongs to what was on the card before, so leave both", said)
        self.assertEqual(end, 0)
        self.assertEqual(self.there(), {**old, **{n.replace("HALO64/", "HALO64-2/"): d for n, d in self.new().items()}})

    def test_a_strange_file_is_left_alone(self):
        self.write(self.top, {f"HALO64/{A}.h64": b"who knows"})
        said, end = self.run_line("-o", self.root / "out", "--sd-card", self.top,
                                  build=lambda job: self.write(self.made, {"halo-sd.z64": rom({A: "new", B: "new"}, job.maps_folder)}))
        self.assertEqual((end, self.there()), (0, {f"HALO64/{A}.h64": b"who knows",
                                                   **{n.replace("HALO64/", "HALO64-2/"): d for n, d in self.new().items()}}))

    def test_by_itself(self):
        """python3 -m tools.n64.sd_card: a damaged file mended from the ROMs' folder"""
        self.copy()
        path = self.top / "HALO64" / f"{A}.h64"
        path.write_bytes(path.read_bytes()[:-5])
        # (a map's file that the ROM has not, of an earlier build in the same folder, is not copied)
        shutil.copy(self.made / "HALO64" / f"{A}.h64", self.made / "HALO64" / f"{PC_MAPS[0]}.h64")
        done = subprocess.run([sys.executable, "-m", "tools.n64.sd_card", str(self.made), str(self.top)], cwd=rb.REPO,
                              capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("1 file copied to the card, 3 were there and good", done.stdout)
        self.assertEqual(self.there(), self.new())
        done = subprocess.run([sys.executable, "-m", "tools.n64.rombuilder", str(self.root), "--sd-only", "--sd-card",
                               str(self.root / "nothing"), "--sd-maps", "--work", str(self.root / "work")], cwd=rb.REPO,
                              capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual((done.returncode, done.stderr), (1, f"error: There is no card at {self.root / 'nothing'}\n"))
        # (a build that cannot begin leaves no folder for its ROMs)
        done = subprocess.run([sys.executable, "-m", "tools.n64.rombuilder", str(self.root / "nothing"), "--sd-only", "--sd-card",
                               str(self.top), "--sd-maps", "--work", str(self.root / "work")], cwd=rb.REPO,
                              capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual((done.returncode, list((self.root / "work").glob("*"))), (1, []), done.stderr)


if __name__ == "__main__":
    unittest.main()
