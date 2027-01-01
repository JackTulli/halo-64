"""Installer contracts exercised without invoking content converters or ROM tools."""
import contextlib
import io
import gc
import json
import os
from pathlib import Path
import queue
import re
import shutil
import struct
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import weakref

from tools.n64 import invader_tools
from tools.n64 import rombuilder as rb
from tools.n64.pc_input import PC_MAPS
from tests.test_n64_toolpaths import Windows

BASE = ["bloodgulch"] + ["stock" + str(i) for i in range(12)]
CONFIG = {"maps": BASE, "campaign": {"maps": ["a30"]},
          "pc_expansion": {"maps": BASE + list(PC_MAPS), "title": "HALO PC EXPANSION"},
          "map_packs": {"title": "HALO 64 SD"}}


def cache(path, version=5, salt=0):
    data = bytearray(4096)
    data[:4] = b"daeh"
    struct.pack_into("<5I", data, 4, version, len(data), 0, 2048, 128)
    data[0x20:0x20 + len(path.stem)] = path.stem.encode("ascii")
    data[0x7fc:0x800] = b"toof"
    data[-1] = salt
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


class RecordingBuilder(rb.RomBuilder):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.calls = []

    def run_worker(self, text, module, arguments):
        self.calls.append((module, list(arguments)))
        if module == "pc_prepare":
            folder = Path(arguments[arguments.index("--work") + 1])
            maps = folder / "generated" / "maps"
            for name in PC_MAPS:
                cache(maps / (name + ".map"))
            bitmap = maps.parent / "ui-tags" / "ui" / "shell" / "bitmaps" / "mp_map_grafix.bitmap"
            bitmap.parent.mkdir(parents=True)
            bitmap.write_bytes(b"fixture")
            (maps.parent / "manifest.json").write_text(json.dumps({"status": "complete", "outputs": []}))
            (folder / "result.json").write_text(json.dumps({"maps": str(maps), "ui_bitmap": str(bitmap)}))
        elif module == "fx_pool":
            folder = Path(arguments[arguments.index("--output") + 1])
            shutil.copytree(arguments[arguments.index("--filesystem") + 1], folder)
            folder.with_name(folder.name + ".fx-pool.json").write_text(json.dumps({"source_unchanged": True}))
        elif module == "prune":
            from tools.n64 import prune
            with patch.object(sys, "argv", ["prune", *arguments]):
                prune.main()
        elif module == "map_pack":
            tree, out = Path(arguments[0]), Path(arguments[1])
            shutil.copytree(tree, out / "fs")
            (out / "fs" / "maps").mkdir(exist_ok=True)
            (out / "fs" / "maps" / "pack.base").write_text("the maps' keys")
            (out / "HALO64").mkdir()
            for name in [Path(a[0]).stem for m, a in self.calls if m == "convert"]:
                (out / "HALO64" / f"{name}.h64").write_bytes(b"H64PACK1" + name.encode() * 1000)
        elif module == "music":
            folder = Path(arguments[arguments.index("--filesystem") + 1]) / "music"
            folder.mkdir()
            (folder / "title.wav64").write_bytes(bytes(1000))

    def run_tool(self, text, command):
        command = [Path(command[0]).name, *command[1:]]
        self.calls.append(("tool", command))
        if "--output" in command:
            parts = command[command.index("--align") + 2:]
            Path(command[command.index("--output") + 1]).write_bytes(
                b"ROM-FIXTURE" + b"".join(Path(part).read_bytes() for part in parts))
        elif command[0] == "mkdfs":
            Path(command[1]).write_bytes(file_system(Path(command[2])))


def file_system(folder):
    """a folder's files with their list and their names at the end, as mkdfs
    writes them (without the folders' own entries)"""
    data, entries, names = bytearray(12), [], b""
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        content, name = path.read_bytes(), path.relative_to(folder).as_posix().encode() + b"\0"
        entries.append(struct.pack(">4I", 0, len(name) << 20 | len(names), len(data), len(content)))
        data += content
        names += name + bytes(len(name) % 2)
    listing = struct.pack(">2I", len(entries), len(data) + 8 + 16 * len(entries)) + b"".join(entries)
    struct.pack_into(">3I", data, 0, len(listing), 0, len(data))
    return bytes(data) + listing + names


class BuilderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.xbox = self.root / "xbox"
        self.pc = self.root / "pc"
        for name in [*BASE, "ui", "a30"]:
            cache(self.xbox / (name + ".map"))
        for name in [*PC_MAPS, "ui"]:
            cache(self.pc / (name + ".map"), 7)
        self.elf = self.root / "elf"
        self.elf.write_bytes(b"code")
        self.tools = self.root / "trusted-tools"
        self.tools.mkdir()
        for name in [*("invader-" + tool for tool in invader_tools.INVADER_TOOLS), "ogg2wav"]:
            (self.tools / (name + invader_tools.SUFFIXES[0])).write_bytes(b"trusted tool fixture, never executed")
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in rb.TOOLS:
            (self.bin / name).write_bytes(b"trusted tool fixture, never executed")
        self.mkasset = self.bin / "mkasset"
        self.addCleanup(patch.stopall)
        patch.object(rb, "port_config", return_value=CONFIG).start()
        patch.object(rb, "elf_files", return_value=(self.elf, self.elf)).start()
        patch.object(rb, "tool", side_effect=lambda name: str(self.bin / name)).start()
        patch.object(rb, "halo_font", return_value=None).start()

    def builder(self, selections, **kwargs):
        return RecordingBuilder(self.xbox, self.root / "out", selections,
                                work=self.root / "work", jobs=1, log=lambda _: None, **kwargs)

    def test_every_conversion_gets_the_package_s_sight_tables(self):
        with patch.object(rb, "sight_tables", return_value=["--sight-tables", "tables"]):
            builder = self.builder(["multiplayer", "campaign"], pc_source=self.root / "missing")
            builder.run()
        for arguments in [a for m, a in builder.calls if m == "convert"]:
            self.assertEqual(arguments[arguments.index("--sight-tables") + 1], "tables")

    def test_vanilla_default_sources_have_no_pc_requirement_or_flags(self):
        builder = self.builder(["multiplayer", "campaign"], pc_source=self.root / "missing")
        with patch("tools.n64.invader_tools.find_tools", side_effect=AssertionError("PC was touched")):
            outputs = builder.run()
        self.assertEqual([p.name for p in outputs], ["halo-n64.z64", "halo-campaign.z64"])
        conversions = [a for m, a in builder.calls if m == "convert"]
        self.assertEqual(len(conversions), 14)
        self.assertFalse(any("--pc-expansion" in a or "--pc-maps" in a for a in conversions))
        self.assertFalse(any(m in ("pc_prepare", "pc_thumbnails", "fx_pool") for m, _ in builder.calls))
        # (every converted map compressed, as the ninja build's)
        compressed = [Path(a[0]) for m, a in builder.calls if m == "compress_map"]
        self.assertEqual(sorted(p.stem for p in compressed), sorted([*BASE, "a30"]))
        self.assertEqual(sorted(compressed), sorted(Path(a[a.index("-o") + 1]) for a in conversions))
        self.assertFalse(builder.input_stage.exists())
        for module, args in builder.calls:
            if module == "tool" and args[0] == "mkdfs":
                self.assertEqual(Path(args[-1]).name, "filesystem")

    def test_pc_separate_19_map_pipeline_explicit_sources_and_ui(self):
        builder = self.builder(["pc_expansion"], pc_source=self.pc, ce_tools=self.tools)
        outputs = builder.run()
        self.assertEqual([p.name for p in outputs], ["halo-pc-expansion.z64"])
        # (the PC maps' preparation takes the Xbox HUD images from the staged Xbox maps)
        preparation = next(a for m, a in builder.calls if m == "pc_prepare")
        self.assertEqual(Path(preparation[preparation.index("--xbox-maps") + 1]), builder.input_stage / "xbox")
        conversions = [a for m, a in builder.calls if m == "convert"]
        self.assertEqual(len(conversions), 19)
        for args in conversions:
            self.assertIn("--pc-expansion", args)
            self.assertEqual(Path(args[args.index("--pc-maps") + 1]), builder.pc_maps)
            source = Path(args[0])
            self.assertEqual(source.parent, builder.pc_maps if source.stem in PC_MAPS else builder.input_stage / "xbox")
        compressed = [(index, args) for index, (module, args) in enumerate(builder.calls) if module == "compress_map"]
        converted = [index for index, (module, _) in enumerate(builder.calls) if module == "convert"]
        self.assertEqual(len(compressed), 19)
        self.assertLess(max(converted), compressed[0][0])
        self.assertLess(compressed[-1][0], next(i for i, (m, _) in enumerate(builder.calls) if m == "ui"))
        self.assertEqual({Path(args[0]).stem for _, args in compressed}, set(BASE) | set(PC_MAPS))
        self.assertTrue(all(len(args) == 1 for _, args in compressed))
        self.assertEqual(sum(m == "pc_thumbnails" for m, _ in builder.calls), 1)
        self.assertEqual(sum(m == "paint_masks" for m, _ in builder.calls), 1)
        self.assertEqual(sum(m == "decal_bank" for m, _ in builder.calls), 1)
        pool = [(i, a) for i, (m, a) in enumerate(builder.calls) if m == "fx_pool"]
        self.assertEqual(len(pool), 1)
        pool_index, pool_args = pool[0]
        raw_fs = Path(pool_args[pool_args.index("--filesystem") + 1])
        packed_fs = Path(pool_args[pool_args.index("--output") + 1])
        self.assertEqual(pool_args[pool_args.index("--maps") + 1:], BASE + list(PC_MAPS))
        self.assertNotEqual(raw_fs, packed_fs)
        prune_indexes = [i for i, (m, _) in enumerate(builder.calls) if m == "prune"]
        self.assertTrue(prune_indexes and max(prune_indexes) < pool_index)
        self.assertFalse(any(i > pool_index for i in prune_indexes))
        mkdfs_calls = [(i, a) for i, (m, a) in enumerate(builder.calls) if m == "tool" and a[0] == "mkdfs"]
        self.assertEqual(len(mkdfs_calls), 1)
        self.assertGreater(mkdfs_calls[0][0], pool_index)
        self.assertEqual(Path(mkdfs_calls[0][1][-1]), packed_fs)
        self.assertTrue((builder.receipts / "pc-fx-pool.json").is_file())
        manifest = json.loads((builder.receipts / "pc-inputs.json").read_text())
        self.assertTrue(manifest["maps"])
        self.assertFalse(builder.input_stage.exists())

    def test_maps_on_the_sd_card(self):
        """one ROM and a file for each map: the Xbox maps, and Halo PC's when they are given"""
        b = self.builder(["sd_maps"])
        self.assertNotIn(PC_MAPS[0], b.maps_for("sd_maps"))
        made = b.run()
        self.assertEqual([p.name for p in made], ["halo-sd.z64"])
        folder = self.root / "out" / "HALO64"
        self.assertEqual({p.name for p in folder.iterdir()}, {f"{name}.h64" for name in BASE})
        modules = [module for module, _ in b.calls]
        for module in ("pc_prepare", "pc_thumbnails", "fx_pool"):
            self.assertNotIn(module, modules)
        self.assertFalse(any("--pc-expansion" in a for _, a in b.calls))
        # (the files that stay are packed, and with the packs' program)
        mkdfs = next(command for module, command in b.calls if module == "tool" and command[0] == "mkdfs")
        self.assertEqual(Path(mkdfs[-1]).parts[-2:], ("sd", "fs"))
        self.assertIn("HALO 64 SD", next(command for module, command in b.calls if module == "tool" and "--title" in command))
        self.assertTrue(any("HALO64" in note and "SummerCart64" in note for note in b.notes))
        self.assertNotIn("--folder", next(a for m, a in b.calls if m == "map_pack"))
        # another folder on the card: the ROM is told, and the player where nobody copies
        for to_card in (False, True):
            b = self.builder(["sd_maps"], maps_folder="Games/HALO64", to_card=to_card)
            b.run()
            self.assertEqual(next(a for m, a in b.calls if m == "map_pack")[-2:], ["--folder", "Games/HALO64"])
            self.assertEqual([("HALO64 is the card's folder Games/HALO64" in note) for note in b.notes], [True] * (not to_card))
        # with Halo PC's data: 19; in the same folder, then without: nothing is deleted, and the ROM's strangers are named
        b = self.builder(["sd_maps"], pc_source=self.pc, ce_tools=self.tools)
        b.run()
        self.assertEqual({p.stem for p in folder.iterdir()}, {*BASE, *PC_MAPS})
        modules = [module for module, _ in b.calls]
        self.assertEqual([modules.count(m) for m in ("pc_prepare", "pc_thumbnails", "fx_pool", "map_pack")], [1, 1, 1, 1])
        self.assertTrue(all("--pc-expansion" in a for m, a in b.calls if m in ("convert", "decal_bank")))
        self.assertEqual(Path(next(a for m, a in b.calls if m == "map_pack")[0]).name, "packed-filesystem-19")
        self.assertFalse(any("also holds" in note for note in b.notes))
        for foreign, named in (("another", PC_MAPS), (PC_MAPS[0], PC_MAPS[1:]), (PC_MAPS[1], PC_MAPS[2:3])):
            (folder / f"{foreign}.h64").write_bytes(b"a player's")
            if len(named) == 1:
                for name in PC_MAPS[3:]:
                    (folder / f"{name}.h64").unlink()
            before = {p.name: p.read_bytes() for p in folder.iterdir()}
            b = self.builder(["sd_maps"])
            b.run()
            self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, before)
            many = len(named) > 1
            self.assertEqual([note for note in b.notes if "also holds" in note],
                             [f"HALO64 also holds {len(named)} map{'s' * many} that this ROM does not use: {', '.join(sorted(named))}. "
                              f"Another Halo 64 ROM may use {'them' if many else 'it'}"])

    def test_maps_on_the_sd_card_change_no_other_cartridge(self):
        def calls(selections):
            b = self.builder(selections, pc_source=self.pc, ce_tools=self.tools)
            b.run()
            inputs = str(b.input_stage)
            return [(m, [re.sub(r"-\w+\.tmp$", ".tmp", a.replace(inputs, "<inputs>")) for a in arguments])
                    for m, arguments in b.calls
                    if not any("sd_maps" in a or "halo-sd" in a for a in arguments) and "HALO 64 SD" not in arguments
                    and "--output" not in arguments]
        alone = calls(["multiplayer", "campaign", "pc_expansion"])
        self.assertEqual(alone, calls(["multiplayer", "campaign", "pc_expansion", "sd_maps"]))

    def test_a_failed_build_leaves_the_earlier_rom_and_its_files(self):
        """a file cut short, a ROM that cannot be made, a cancel between: the ROM and the folder are those of the
        build before, with nothing beside them"""
        self.builder(["sd_maps"]).run()
        out = self.root / "out"
        def there():
            return {p.name: p.read_bytes() for p in (out / "halo-sd.z64", *(out / "HALO64").iterdir())}
        (out / "halo-sd.z64").write_bytes(b"the ROM of the build before")
        for f in (out / "HALO64").iterdir():
            f.write_bytes(b"a file of the build before: " + f.name.encode())
        before = there()
        copy = shutil.copyfile
        def cut(source, target, **how):
            copy(source, target, **how)
            if Path(source).name == f"{PC_MAPS[0]}.h64":
                Path(target).write_bytes(Path(target).read_bytes()[:100])
        def build():
            return self.builder(["sd_maps"], pc_source=self.pc, ce_tools=self.tools)
        with patch.object(rb.shutil, "copyfile", side_effect=cut):
            with self.assertRaisesRegex(rb.BuildError, f"{PC_MAPS[0]}.h64 is not complete"):
                build().run()
        self.assertEqual(there(), before)
        with patch.object(rb, "rom_holds", return_value=False):
            with self.assertRaisesRegex(rb.BuildError, "halo-sd.z64 is not complete"):
                build().run()
        self.assertEqual(there(), before)
        b = build()
        def cancelled(source, target, **how):
            copy(source, target, **how)
            if Path(source).suffix == ".h64":
                b.cancel.set()
        with patch.object(rb.shutil, "copyfile", side_effect=cancelled):
            with self.assertRaises(rb.Cancelled):
                b.run()
        self.assertEqual(there(), before)
        build().run()
        self.assertEqual(len(there()), 20)
        self.assertFalse(set(there().values()) & set(before.values()))

    def test_a_file_in_use_leaves_the_earlier_rom_and_its_files(self):
        """a file that another program holds, whichever it is: no file of the new build under an earlier one's name"""
        def build(**more):
            return self.builder(["sd_maps"], **more)
        build(pc_source=self.pc, ce_tools=self.tools).run()
        out = self.root / "out"
        (out / "halo-sd.z64").write_bytes(b"the ROM of the build before")
        for f in (out / "HALO64").iterdir():
            f.write_bytes(b"a file of the build before: " + f.name.encode())
        # (files with names of nobody's: a player's own)
        (out / "HALO64" / f"{BASE[0]}.h64.new").write_bytes(b"a player's")
        (out / "HALO64" / f"{BASE[0]}-.tmp").write_bytes(b"a player's, too")
        def there():
            return {str(p.relative_to(out)): p.read_bytes() for p in out.rglob("*") if p.is_file() and p.suffix != ".log"
                    and "receipts" not in p.parts}
        before = there()
        replace = rb.os.replace
        # (fewer maps than before: the six that this ROM has not are not touched)
        for held in [f"HALO64/{m}.h64" for m in BASE] + ["halo-sd.z64"]:
            for moment in ("aside", "in its place"):
                def busy(source, target):
                    if Path(source if moment == "aside" else target) == out / held and not busy.done:
                        busy.done = True
                        raise PermissionError(13, "The process cannot access the file")
                    replace(source, target)
                busy.done = False
                with patch.object(rb.os, "replace", side_effect=busy):
                    with self.assertRaisesRegex(rb.BuildError, f"{Path(held).name} cannot be replaced .*are as they were"):
                        build().run()
                self.assertTrue(busy.done)
                self.assertEqual(there(), before, (held, moment))
        # (and one that cannot even be put back: its name now is told)
        def worse(source, target):
            if Path(target) == out / "halo-sd.z64" or (Path(target).name == f"{BASE[1]}.h64" and worse.rom_failed):
                worse.rom_failed = True
                raise PermissionError(13, "The process cannot access the file")
            replace(source, target)
        worse.rom_failed = False
        with patch.object(rb.os, "replace", side_effect=worse):
            with self.assertRaises(rb.BuildError) as said:
                build().run()
        for name in ("halo-sd.z64", f"HALO64/{BASE[1]}.h64"):
            path = out / name
            (kept,) = [f for f in path.parent.glob(f"{path.stem}-*.tmp") if f.name != f"{BASE[0]}-.tmp"]
            self.assertIn(f"the earlier {path.name} is {kept}", str(said.exception))
            # (the one that already had its name is of this build now, the ROM never was there)
            self.assertEqual(f"{path} is of this build" in str(said.exception), name != "halo-sd.z64")
            self.assertEqual(kept.read_bytes(), before[name])
            replace(kept, path)
        self.assertEqual(there(), before)
        build().run()
        now = there()
        self.assertEqual({k for k in now if now[k] == before.get(k)}, {f"HALO64/{BASE[0]}.h64.new", f"HALO64/{BASE[0]}-.tmp",
                                                                          *(f"HALO64/{m}.h64" for m in PC_MAPS)})
        self.assertEqual(set(now), set(before))

    def test_combined_selection_keeps_main_and_campaign_pc_free(self):
        builder = self.builder(["multiplayer", "campaign", "pc_expansion"], pc_source=self.pc, ce_tools=self.tools)
        outputs = builder.run()
        self.assertEqual(len(outputs), 3)
        args = [a for m, a in builder.calls if m == "convert"]
        self.assertEqual(sum("--pc-expansion" in a for a in args), 19)
        self.assertEqual(sum("--campaign" in a for a in args), 1)
        self.assertEqual(sum("--pc-expansion" not in a and "--campaign" not in a for a in args), 13)

    def test_the_pc_maps_xbox_maps_only_the_ones_it_needs(self):
        """its own Xbox maps, and the ones that Firefight, the menu and the PC maps' HUD images come from"""
        from tools.n64.pc_prepare import XBOX_HUD_SOURCE
        config = dict(CONFIG, pc_expansion={"maps": ["stock3", *PC_MAPS], "title": "T"})
        with patch.object(rb, "port_config", return_value=config):
            builder = self.builder(["pc_expansion"], pc_source=self.pc, ce_tools=self.tools)
            self.assertEqual(set(builder.needed_maps()), {"stock3", XBOX_HUD_SOURCE, "ui", "a30"})
            builder.run()
        self.assertEqual([Path(a[0]).stem for m, a in builder.calls if m == "convert"].count("stock3"), 1)
        self.assertEqual(len([a for m, a in builder.calls if m == "convert"]), 7)

    def too_large(self, builder, fits):
        """a ROM is over 64 MB with more than that many maps"""
        original_worker, original_tool, count = builder.run_worker, builder.run_tool, []
        def run_worker(text, module, arguments):
            original_worker(text, module, arguments)
            if module == "convert":
                name = Path(arguments[0]).stem
                tree = Path(arguments[arguments.index("--filesystem") + 1])
                for file in (f"maps/{name}.map", f"levels/{name}.lvl", f"levels/{name}-low.lvl", f"fx/{name}.fx",
                             f"tex/{name}.list", f"tex/{name}-low.list", f"tex/of-{name}.sprite", "tex/all.sprite"):
                    (tree / file).parent.mkdir(parents=True, exist_ok=True)
                    (tree / file).write_text(f"all\nof-{name}\n" if file.endswith(".list") else name)
            elif module == "soundbank":
                count[:] = [len(arguments[2:])]
        def run_tool(text, command):
            original_tool(text, command)
            if "--output" in command and count[0] > fits:
                with Path(command[command.index("--output") + 1]).open("r+b") as stream:
                    stream.truncate(rb.MAX_ROM_BYTES + 1)
        builder.run_worker, builder.run_tool = run_worker, run_tool

    def test_a_pc_rom_over_64_mb_goes_without_its_last_xbox_maps(self):
        kept = {}
        builder = self.builder(["pc_expansion"], pc_source=self.pc, ce_tools=self.tools)
        self.too_large(builder, 17)
        original_tool, fractions = builder.run_tool, []
        builder.report = lambda fraction, step: fractions.append(fraction)
        def run_tool(text, command):
            if Path(command[0]).name == "mkdfs":
                tree = Path(command[-1])
                kept[Path(command[-1]).name] = {p.relative_to(tree).as_posix() for p in tree.rglob("*") if p.is_file()}
            original_tool(text, command)
        builder.run_tool = run_tool
        output, = builder.run()
        self.assertTrue(output.is_file())
        self.assertEqual(sorted(kept), ["packed-filesystem-17", "packed-filesystem-18", "packed-filesystem-19"])
        gone = {f for name in ("stock11", "stock10") for f in
                (f"maps/{name}.map", f"levels/{name}.lvl", f"levels/{name}-low.lvl", f"fx/{name}.fx", f"tex/{name}.list",
                 f"tex/{name}-low.list", f"tex/of-{name}.sprite")}
        self.assertEqual(kept["packed-filesystem-19"] - kept["packed-filesystem-17"], gone)
        self.assertIn("maps/stock1.map", kept["packed-filesystem-17"])  # (not stock11's or stock10's)
        self.assertIn("tex/all.sprite", kept["packed-filesystem-17"])
        self.assertEqual({f for f in kept["packed-filesystem-17"] if f.startswith("maps/")},
                         {f"maps/{name}.map" for name in BASE[:-2] + list(PC_MAPS)})
        # (every step that reads the choice of maps gets the smaller one, and no map is converted again)
        left = BASE[:-2] + list(PC_MAPS)
        for module, start in (("soundbank", 2), ("prune", 1)):
            last = [a for m, a in builder.calls if m == module][-1]
            self.assertEqual([n for n in last[start:] if n != "ui"], left)
        self.assertEqual(sum(m == "convert" for m, _ in builder.calls), 19)
        self.assertEqual(sum(m == "music" for m, _ in builder.calls), 1)
        self.assertEqual([note.split(":")[1].split(" did")[0].strip() for note in builder.notes if "did not fit" in note],
                         ["Stock11", "Stock10"])
        self.assertLessEqual(max(fractions), 1.0)
        self.assertEqual(list(builder.output.glob("*.tmp")), [])

    def test_what_a_stopped_build_left_of_an_old_map_goes(self):
        """a build stopped between a map's files: its effects without its map (fx_pool.py takes no such tree)"""
        from tools.n64 import prune
        tree = self.root / "tree"
        for name in ("maps/stock1.map", "fx/stock1.fx", "fx/stock11.fx", "fx/stock11.pop", "levels/stock11-low.lvl",
                     "fx/other.pic", "ui/map1.sprite"):
            (tree / name).parent.mkdir(parents=True, exist_ok=True)
            (tree / name).write_bytes(b"x")
        prune.remove_other_maps(tree, ["stock1", "ui"])
        self.assertEqual({p.relative_to(tree).as_posix() for p in tree.rglob("*") if p.is_file()},
                         {"maps/stock1.map", "fx/stock1.fx", "fx/other.pic", "ui/map1.sprite"})

    def test_a_pc_rom_keeps_the_pc_maps_and_one_xbox_map(self):
        builder = self.builder(["pc_expansion"], pc_source=self.pc, ce_tools=self.tools)
        self.too_large(builder, 0)
        with self.assertRaisesRegex(rb.BuildError, "maximum ROM size is 64 MiB"):
            builder.run()
        last = [a for m, a in builder.calls if m == "soundbank"][-1]
        self.assertEqual(last[2:], [BASE[0], *PC_MAPS])
        self.assertEqual(list(builder.output.glob("*.z64")), [])

    def test_map_names_for_players(self):
        self.assertEqual([rb.map_title(n) for n in ("beavercreek", "hangemhigh", "sidewinder")],
                         ["Battle Creek", "Hang 'Em High", "Sidewinder"])

    def test_pc_missing_tools_fail_before_conversion(self):
        for tools in (None, self.root / "nowhere", self.root / "empty"):
            (self.root / "empty").mkdir(exist_ok=True)
            builder = self.builder(["pc_expansion"], pc_source=self.pc, ce_tools=tools)
            with patch.object(rb, "ce_tools_folder", return_value=None), self.assertRaisesRegex(rb.BuildError, "PC maps"):
                builder.run()
            self.assertEqual(builder.calls, [])

    def test_pc_missing_source_fails_before_conversion(self):
        builder = self.builder(["pc_expansion"])
        with self.assertRaisesRegex(rb.BuildError, "also needs"):
            builder.run()
        self.assertEqual(builder.calls, [])

    def test_oversize_rom_preserves_final_and_removes_only_owned_temporary(self):
        builder = self.builder(["multiplayer"])
        builder.output.mkdir()
        final = builder.output / "halo-n64.z64"
        final.write_bytes(b"previous known ROM")
        other = builder.output / "halo-n64.tmp"
        other.write_bytes(b"unrelated pre-existing temporary")
        original_tool = builder.run_tool
        def oversized(text, command):
            original_tool(text, command)
            if "--output" in command:
                with Path(command[command.index("--output") + 1]).open("r+b") as stream:
                    stream.truncate(rb.MAX_ROM_BYTES + 1)
        builder.run_tool = oversized
        with self.assertRaisesRegex(rb.BuildError, "maximum ROM size is 64 MiB"):
            builder.run()
        self.assertEqual(final.read_bytes(), b"previous known ROM")
        self.assertEqual(other.read_bytes(), b"unrelated pre-existing temporary")
        self.assertEqual(list(builder.output.glob("halo-n64-*.tmp")), [])
        self.assertFalse(builder.input_stage.exists())

    def cut(self, builder, which, lost):
        """the tool named leaves out the last bytes of its file and reports
        success, as mkdfs and n64tool do on a full disk"""
        original_tool = builder.run_tool
        def short(text, command):
            original_tool(text, command)
            if Path(command[0]).name == which:
                made = Path(command[1] if which == "mkdfs" else command[command.index("--output") + 1])
                with made.open("r+b") as stream:
                    stream.truncate(max(0, made.stat().st_size - lost))
        builder.run_tool = short

    def test_full_disk_stops_the_build_and_keeps_the_previous_rom(self):
        for which, name in (("mkdfs", "halo.dfs"), ("n64tool", "halo-campaign.z64")):
            for lost in (2, 60, 600, 1 << 30):  # (names, the list, a file's data, everything)
                with self.subTest(tool=which, lost=lost):
                    builder = self.builder(["campaign"])
                    builder.output.mkdir(exist_ok=True)
                    final = builder.output / "halo-campaign.z64"
                    final.write_bytes(b"previous known ROM")
                    self.cut(builder, which, lost)
                    with self.assertRaisesRegex(rb.BuildError, f"^{name} is not complete .*the disk is probably full. "
                                                               r"\d+ MB are free for .*build again"):
                        builder.run()
                    self.assertEqual(final.read_bytes(), b"previous known ROM")
                    self.assertEqual(list(builder.output.glob("halo-campaign-*.tmp")), [])
                    self.assertFalse(builder.input_stage.exists())

    def test_file_system_whole_only_with_its_last_name(self):
        folder, made = self.root / "files", self.root / "halo.dfs"
        folder.mkdir()
        (folder / "a.sprite").write_bytes(bytes(40))
        (folder / "b.map").write_bytes(bytes(100))
        whole = file_system(folder)
        for size in range(len(whole) + 1):
            made.write_bytes(whole[:size])
            self.assertEqual(rb.file_system_whole(made), size == len(whole), size)

    def test_rom_with_a_gap_in_a_part_is_not_whole(self):
        program, symbols, files = (bytes((i * step + i // 251) % 256 for i in range(9000)) for step in (3, 7, 11))
        parts = []
        for name, content in (("elf", program), ("sym", symbols), ("dfs", files)):
            parts.append(self.root / ("part." + name))
            parts[-1].write_bytes(content)
        rom, head, end = self.root / "halo.z64", b"head", bytes(16)
        for content, whole in ((head + program + end + symbols + end + files + end, True),
                               (head + program + symbols + files, True),
                               (head + program[:4000] + program[5000:] + symbols + files, False),
                               (head + program + symbols[1:] + files, False),
                               (head + program + symbols + files[:4000] + files[5000:], False),
                               (head + program + symbols + files[:-1], False),
                               (head + program + files + symbols, False), (b"", False)):
            rom.write_bytes(content)
            self.assertEqual(rb.rom_holds(rom, parts), whole)

    def test_exact_64mib_boundary_can_publish(self):
        builder = self.builder(["multiplayer"])
        original_tool = builder.run_tool
        def exact_size(text, command):
            original_tool(text, command)
            if "--output" in command:
                with Path(command[command.index("--output") + 1]).open("r+b") as stream:
                    stream.truncate(rb.MAX_ROM_BYTES)
        builder.run_tool = exact_size
        output, = builder.run()
        self.assertEqual(output.stat().st_size, rb.MAX_ROM_BYTES)
        self.assertEqual(list(builder.output.glob("halo-n64-*.tmp")), [])

    def test_actual_fx_pool_worker_keeps_source_and_non_fx_bytes(self):
        from tools.n64 import fx_pool
        raw = self.root / "raw-fs"
        (raw / "fx").mkdir(parents=True)
        (raw / "levels").mkdir()
        (raw / "levels" / "keep.bin").write_bytes(b"unchanged non-FX payload")
        # One zero-emitter event record shared by two independently indexed maps.
        atlas = 48
        record = atlas + fx_pool.ATLAS_BYTES
        explosions = record + 16
        def fixture(tag):
            data = bytearray(explosions + 4)
            struct.pack_into(">4sIHHIIIHB5x", data, 0, b"N64F", 2, 1, 1, 32, atlas, explosions, 1, 0)
            struct.pack_into(">HHI", data, 32, tag, 8, record)
            struct.pack_into(">HHH", data, record, 0, 0, 0)
            struct.pack_into(">HH", data, explosions, tag, 0)
            return bytes(data)
        originals = {"first": fixture(7), "second": fixture(9)}
        for name, data in originals.items():
            (raw / "fx" / (name + ".fx")).write_bytes(data)
        packed = self.root / "packed-fs"
        with patch.object(sys, "argv", ["worker"]):
            self.assertEqual(rb.run_worker(["fx_pool", "--filesystem", str(raw), "--output", str(packed),
                                            "--maps", "first", "second"]), 0)
        for name, data in originals.items():
            self.assertEqual((raw / "fx" / (name + ".fx")).read_bytes(), data)
            fx_pool.verify_map(data, (packed / "fx" / (name + ".fx")).read_bytes(),
                               (packed / fx_pool.BANK_PATH).read_bytes(), name)
        self.assertEqual((packed / "levels" / "keep.bin").read_bytes(), b"unchanged non-FX payload")
        self.assertFalse(any(p.name.endswith((".json", ".stamp")) for p in packed.iterdir()))

    def test_a_missing_tool_is_named_before_conversion(self):
        # (Windows says only "The system cannot find the file specified", and
        # mkdfs and n64tool first run after all the maps)
        for name in rb.TOOLS:
            (self.bin / name).rename(self.root / "away")
            builder = self.builder(["multiplayer"])
            with self.subTest(name), self.assertRaisesRegex(rb.BuildError, f"missing {name} "):
                builder.run()
            self.assertEqual(builder.calls, [])
            (self.root / "away").rename(self.bin / name)

    def test_a_tool_that_does_not_start_is_named(self):
        builder = self.builder(["multiplayer"])
        gone = str(self.root / "gone" / "mkdfs.exe")
        for capture in (True, False):
            with self.assertRaisesRegex(rb.BuildError, r"mkdfs\.exe did not start"):
                builder.start([gone], capture=capture)

    def test_a_folder_that_takes_no_file_is_told_before_conversion(self):
        builder = self.builder(["multiplayer"])
        with patch.object(rb.Path, "write_bytes", side_effect=PermissionError(13, "Access is denied")), \
                self.assertRaisesRegex(rb.BuildError, "nothing can be written in .*out.*Access is denied"):
            builder.run()
        self.assertEqual(builder.calls, [])

    def test_a_work_folder_of_somebody_else_is_told_with_what_to_do(self):
        builder = self.builder(["multiplayer"])
        write = Path.write_bytes
        for closed in (builder.work, builder.work / "logs", builder.work / "receipts"):
            def refuse(path, data):
                if path.parent == closed:
                    raise PermissionError(13, "Access is denied", str(path))
                return write(path, data)
            with self.subTest(closed.name), patch.object(Path, "write_bytes", refuse), \
                    self.assertRaises(rb.BuildError) as said:
                builder.run()
            self.assertIn(f"nothing can be written in {closed}", str(said.exception))
            self.assertIn(f"Delete {builder.work} ", str(said.exception))
            self.assertEqual(builder.calls, [])

    def test_a_refused_file_is_explained(self):
        builder = self.builder(["multiplayer"])
        builder.work.mkdir()
        code = "import sys; open(sys.argv[1], 'w').write(\"PermissionError: [WinError 5] Access is denied: 'a.map'\"); sys.exit(1)"
        builder.worker_command = lambda module, arguments, log: [sys.executable, "-c", code, str(log)]
        for windows in (True, False):
            with patch("tools.n64.toolpaths.WINDOWS", windows), self.assertRaises(rb.BuildError) as said:
                rb.RomBuilder.run_worker(builder, "Compressing a", "compress_map", ["a.map"])
            self.assertEqual(f"delete the builder's work folder, {builder.work}" in str(said.exception), windows)
            # (the last line is the reason: prepare_custom_again writes it in the log)
            self.assertEqual(str(said.exception).splitlines()[-1], "PermissionError: [WinError 5] Access is denied: 'a.map'")

    def test_a_scanner_s_moment_does_not_end_the_build(self):
        """the builder's own files: its trial files, a PC map's copy, the finished ROM"""
        for name in (f".halo64-{os.getpid()}.tmp", "timberland.map", "halo-pc-expansion.z64"):
            builder = self.builder(["pc_expansion"], pc_source=self.pc, ce_tools=self.tools)
            # (longer than a trial file is waited for: it says nothing about its folder)
            with self.subTest(name), Windows(tries=70 if name.startswith(".") else 2) as system:
                system.held.add(name)
                rom, = builder.run()
                self.assertGreater(system.refused, 1)
                self.assertTrue(rom.is_file())

    def test_a_rom_that_stays_open_is_named_with_what_to_do(self):
        builder = self.builder(["multiplayer"])
        with Windows(tries=1000) as system, self.assertRaises(rb.BuildError) as said:
            system.held.add("halo-n64.z64")
            builder.run()
        self.assertIn("close that program and build again", str(said.exception))
        self.assertIn("halo-n64", str(said.exception).splitlines()[-1])
        self.assertEqual(sum(system.slept), 15)
        self.assertEqual([p.name for p in builder.output.iterdir()], [])

    def test_a_rom_that_an_emulator_has_open_gets_the_new_one_beside_it(self):
        out = self.root / "out"
        out.mkdir()
        (out / "halo-n64.z64").write_bytes(b"old")
        for number in (2, 3):
            builder, log = self.builder(["multiplayer", "campaign"]), []
            builder.log = log.append
            with self.subTest(number), Windows(tries=1000) as system:
                system.held.add("halo-n64.z64")
                made = builder.run()
                self.assertIn(f"halo-n64.z64 could not be replaced: the new ROM is halo-n64 ({number}).z64", log)
                self.assertEqual([p.name for p in made], [f"halo-n64 ({number}).z64", "halo-campaign.z64"])
                self.assertEqual(sum(system.slept), 15)
                self.assertEqual((out / "halo-n64.z64").read_bytes(), b"old")
                self.assertGreater(len(made[0].read_bytes()), 1000)
                note, = builder.notes
                self.assertIn(f"The new ROM is halo-n64 ({number}).z64", note)
        self.assertEqual(len([*out.iterdir()]), 4)
        # (other systems replace an open file, and a refusal there has another reason)
        builder, replace = self.builder(["multiplayer"]), os.replace
        def refuse(made, path):
            if Path(path).name == "halo-n64.z64":
                raise PermissionError(13, "Operation not permitted", str(path))
            replace(made, path)
        with patch.object(os, "replace", refuse), patch("tools.n64.toolpaths.WINDOWS", False), \
                self.assertRaisesRegex(rb.BuildError, "Operation not permitted"):
            builder.run()
        self.assertEqual(len([*out.iterdir()]), 4)
        # (the next build, when it is closed)
        builder = self.builder(["multiplayer"])
        self.assertEqual(([p.name for p in builder.run()], builder.notes, builder.beside), (["halo-n64.z64"], [], {}))
        self.assertNotEqual((out / "halo-n64.z64").read_bytes(), b"old")

    def test_a_rom_that_can_go_nowhere_is_named(self):
        """not even under another name: the earlier one stays, and the error is the first one"""
        builder = self.builder(["multiplayer"])
        builder.output.mkdir()
        (builder.output / "halo-n64.z64").write_bytes(b"old")
        with Windows(tries=1000) as system, patch.object(rb, "free_name", lambda path: path.with_name("held")), \
                self.assertRaises(rb.BuildError) as said:
            system.held |= {"halo-n64.z64", "held"}
            builder.run()
        self.assertIn("halo-n64", str(said.exception).splitlines()[-1])
        self.assertEqual([(p.name, p.read_bytes()) for p in builder.output.iterdir()], [("halo-n64.z64", b"old")])

    def test_an_old_rom_is_not_copied_to_the_card(self):
        """the card's copy takes a ROM by its name: where that is still the old one the command line says so, and how to copy
        later (the window: test_n64_rombuilder_gui.py)"""
        out, card = self.root / "out", self.root / "card"
        for folder in (out, card):
            folder.mkdir()
        (out / "halo-n64.z64").write_bytes(b"old")
        said = io.StringIO()
        arguments = ["builder", str(self.xbox), "-o", str(out), "--work", str(self.root / "work"), "--multiplayer", "--campaign",
                     "--sd-card", str(card)]
        with Windows(tries=1000) as system, patch.object(rb, "RomBuilder", RecordingBuilder), patch.object(sys, "argv", arguments), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said):
            system.held.add("halo-n64.z64")
            with self.assertRaises(SystemExit) as stopped:
                rb.main()
        self.assertEqual(stopped.exception.code, 1)
        self.assertRegex(said.getvalue(), r"note: halo-n64\.z64 could not .* The new ROM is halo-n64 \(2\)\.z64")
        self.assertIn("error: The ROMs are finished, but nothing was copied to the SD card: the copy would take the old halo-n64.z64. "
                      "First give each new ROM its usual name. To copy them later: python3 -m tools.n64.sd_card ", said.getvalue())
        self.assertEqual([*card.iterdir()], [])

    def test_a_worker_waits_for_a_refused_file(self):
        made, target = self.root / "made", self.root / "a.map"
        refusals = [PermissionError(13, "Access is denied"), None]
        replace = rb.os.replace
        def busy(source, wanted):
            error = refusals.pop(0) if refusals else None
            if error:
                raise error
            replace(source, wanted)
        def compress(path):
            made.write_bytes(b"compressed")
            rb.os.replace(made, path)
        with patch("tools.n64.compress_map.compress", compress), patch.object(rb.os, "replace", busy), \
                patch("tools.n64.toolpaths.WINDOWS", True), patch("tools.n64.toolpaths.time.sleep"):
            self.assertEqual(rb.run_worker(["compress_map", str(target)]), 0)
        self.assertEqual(target.read_bytes(), b"compressed")

    def test_a_read_only_package_leaves_no_read_only_file(self):
        module, texture = self.root / "package" / "hudzoom.dso", self.root / "package" / "zoom00.bin"
        module.parent.mkdir()
        for file in (module, texture):
            file.write_bytes(b"DSO1")
            file.chmod(0o444)
        tree = self.root / "tree"
        tree.mkdir()
        with patch.object(rb, "module_files", return_value=([module], None)), \
                patch.object(rb, "hud_zoom_textures", return_value=module.parent):
            self.builder(["multiplayer"]).add_modules(tree, "multiplayer")
        for file in (tree / module.name, tree / "hudzoom" / texture.name):
            self.assertTrue(file.stat().st_mode & 0o200, file)

    def test_the_font_is_said_to_be_optional(self):
        said = []
        builder = self.builder(["multiplayer"])
        builder.log = said.append
        builder.run()
        self.assertIn("The build does not need it", next(line for line in said if "Halo.ttf" in line))

    def test_pc_missing_mkasset_fails_before_conversion(self):
        self.mkasset.unlink()
        builder = self.builder(["pc_expansion"], pc_source=self.pc, ce_tools=self.tools)
        with self.assertRaisesRegex(rb.BuildError, "mkasset"):
            builder.run()
        self.assertEqual(builder.calls, [])

    def test_compressor_worker_dispatches_function_without_main_adapter(self):
        with patch("tools.n64.compress_map.compress") as compress:
            self.assertEqual(rb.run_worker(["compress_map", "generated.map"]), 0)
            compress.assert_called_once_with(Path("generated.map"))

    def test_compressor_worker_rejects_missing_or_extra_arguments(self):
        with patch("tools.n64.compress_map.compress") as compress:
            for args in ([], ["generated.map", "extra"]):
                self.assertEqual(rb.run_worker(["compress_map", *args]), 2)
            compress.assert_not_called()

    def test_wrong_xbox_pc_input_and_wrong_pc_xbox_input_rejected(self):
        cache(self.xbox / "bloodgulch.map", 7)
        with self.assertRaisesRegex(rb.BuildError, "version-5"):
            self.builder(["multiplayer"]).run()
        cache(self.xbox / "bloodgulch.map", 5)
        cache(self.pc / "timberland.map", 5)
        with self.assertRaisesRegex(rb.BuildError, "Xbox cache version 5"):
            self.builder(["pc_expansion"], pc_source=self.pc, ce_tools=self.tools).run()

    def test_missing_pc_ui_fails_before_conversion(self):
        (self.pc / "ui.map").unlink()
        with self.assertRaises(rb.BuildError):
            self.builder(["pc_expansion"], pc_source=self.pc, ce_tools=self.tools).run()

    def test_same_sized_changed_xbox_input_is_fresh(self):
        source = rb.MapSource(self.xbox)
        out = self.root / "copied"
        source.provide(["bloodgulch"], out)
        first = (out / "bloodgulch.map").read_bytes()
        cache(self.xbox / "bloodgulch.map", 5, 99)
        source.provide(["bloodgulch"], out)
        self.assertNotEqual(first, (out / "bloodgulch.map").read_bytes())

    def test_case_insensitive_installed_xbox_maps(self):
        path = self.xbox / "bloodgulch.map"
        path.rename(self.xbox / "BloodGulch.MAP")
        builder = self.builder(["multiplayer"])
        builder.run()
        self.assertEqual(len([a for m, a in builder.calls if m == "convert"]), 13)

    def test_campaign_maps_staged_for_custom_edition_are_not_kept_in_memory(self):
        # (a map's tag names are read into objects that refer to each other,
        # as XboxMap and its tags, and that outlive a collection while they
        # are made, so only a full collection frees them; each must be freed
        # before the next map is read, also after a read that failed, with no
        # automatic collection to rely on)
        for name in ("a10", "a50", "b30"):
            cache(self.xbox / (name + ".map"))
        reads, held = [], []

        class Read:
            pass

        def tag_names(path):
            held.append(sum(ref() is not None for ref in reads))
            read = Read()
            read.cycle = read
            reads.append(weakref.ref(read))
            gc.collect()
            if path.stem == "a50":
                raise ValueError("damaged")
            return set()

        builder = self.builder(["custom"])
        builder.input_stage = self.root / "stage"
        if gc.isenabled():
            gc.disable()
            self.addCleanup(gc.enable)
        with patch("tools.n64.ce_prepare.xbox_tag_names", tag_names):
            builder.provide_maps()
        self.assertEqual(builder.optional_maps, ["a10", "b30"])
        self.assertEqual(held, [0, 0, 0])
        self.assertEqual([ref() for ref in reads], [None, None, None])

    def test_cli_defaults_and_pc_selection(self):
        for options, expected in (([], ["multiplayer", "campaign"]),
                                  (["--pc-expansion", "--pc-source", "owned-pc"], ["pc_expansion"])):
            with patch.object(sys, "argv", ["builder", "owned-xbox", "-o", "output", *options]), patch.object(rb, "RomBuilder") as cls:
                rb.main()
                self.assertEqual(cls.call_args.args[2], expected)

    def test_cancellation_stops_a_silent_tool_without_blocking_on_stdout(self):
        builder = self.builder(["multiplayer"])
        timer = threading.Timer(0.3, builder.cancel.set)
        timer.start()
        started = time.monotonic()
        try:
            with self.assertRaises(rb.Cancelled):
                rb.RomBuilder.run_tool(builder, "silent trusted Python fixture",
                                       [sys.executable, "-c", "import time; time.sleep(30)"])
        finally:
            timer.cancel()
        self.assertLess(time.monotonic() - started, 6)
        self.assertEqual(builder.processes, set())

    def test_window_says_why_the_bar_stands_still_at_first(self):
        try:
            from tools.n64 import rombuilder_gui as gui
        except ImportError as error:
            self.skipTest(str(error))
        waiting = "the first maps take several minutes"
        self.assertEqual(gui.clock_text(0.0, 5), "0%    0:05")
        # (Multiplayer and Campaign from a disc image: 10 of 244 shares when
        # the disc is copied, and nothing more until a map is ready)
        self.assertEqual(gui.clock_text(10 / 244, 151), f"4%    2:31    {waiting}")
        self.assertEqual(gui.clock_text(20 / 244, 200), "8%    3:20    about 37 min left")
        self.assertEqual(gui.clock_text(0.5, 59), "50%    0:59")
        self.assertEqual(gui.clock_text(0.99, 600), "99%    10:00    about a minute left")
        self.assertEqual(gui.clock_text(1.0, 600), "100%    10:00")

    def test_the_disc_s_copy_starts_no_estimate(self):
        """the window reckons the time left from the shares done once they are a twentieth. The disc's copy alone must
        not reach that: the bar then stands still for minutes, and the time left would grow with every second"""
        image, places = bytearray(), {}
        for name in (*BASE, "ui", "a30"):
            data = (self.xbox / f"{name}.map").read_bytes()
            places[f"maps/{name}.map"] = (len(image) // 2048, len(data))
            image += data + bytes(-len(data) % 2048)
        class Disc:
            files, partition, file = places, 0, io.BytesIO(bytes(image))
            extract = staticmethod(lambda name, target, *more: shutil.copyfile(self.xbox / Path(name).name, target))
            close = staticmethod(lambda: None)
        for selections in (["multiplayer"], ["campaign"], ["pc_expansion"], ["multiplayer", "campaign", "pc_expansion"]):
            with self.subTest(selections):
                reports = []
                builder = self.builder(selections, pc_source=self.pc, ce_tools=self.tools,
                                       progress=lambda fraction, text: reports.append((fraction, text)))
                builder.source.disc = Disc
                builder.run()
                copied = [fraction for fraction, text in reports if text == "Maps copied from the disc"]
                self.assertEqual(len(copied), 1)
                self.assertTrue(0 < copied[0] < 0.05, copied)
                self.assertEqual(reports[-1][0], 1.0)
        # (the smallest build: Custom Edition's cartridge with one map)
        w = rb.WEIGHTS
        one = w["ce map"] + w["map"] + w["compress"] + w["ui"] + w["music"] + w["sounds"] + w["pack"] + w["rom"]
        self.assertLess(w["disc"] / (w["disc"] + one), 0.05)

    def test_real_tk_source_gui_constructs_and_toggles_optional_panel(self):
        import tkinter as tk
        from tools.n64 import rombuilder_gui as gui
        root = gui.TkinterDnD.Tk() if gui.TkinterDnD is not None else tk.Tk()
        root.withdraw()
        try:
            for settings, folder in (({"pc_tools": "old"}, "old"), ({"pc_tools": "old", "ce_tools": "both"}, "both")):
                with patch.object(gui, "load_settings", return_value=settings), patch.object(gui, "payload_root", return_value=None), \
                        patch.dict("os.environ", N64_CE_TOOLS=""):
                    self.assertEqual(gui.App(root).ce_tools.get(), folder)
                for child in root.winfo_children():
                    child.destroy()
            with patch.object(gui, "load_settings", return_value={}), patch.object(gui, "payload_root", return_value=None):
                app = gui.App(root)
                root.update_idletasks()
                self.assertTrue(app.choice["multiplayer"].get())
                self.assertTrue(app.choice["campaign"].get())
                self.assertFalse(app.choice["pc_expansion"].get())
                self.assertEqual(app.pc_panel.winfo_manager(), "")
                app.choice["pc_expansion"].set(True)
                app.toggle_pc_inputs()
                root.update_idletasks()
                self.assertEqual(app.pc_panel.winfo_manager(), "grid")
                app.choice["pc_expansion"].set(False)
                app.toggle_pc_inputs()
                self.assertEqual(app.pc_panel.winfo_manager(), "")
                app.source = "owned-xbox"
                app.choice["multiplayer"].set(False)
                app.choice["campaign"].set(False)
                app.choice["pc_expansion"].set(True)
                with patch.object(gui.messagebox, "showinfo") as info:
                    app.build()
                    self.assertIn("Halo PC", info.call_args.args[1])
                    self.assertIsNone(app.builder_thread)
                app.choice["pc_expansion"].set(False)
                app.choice["multiplayer"].set(True)
                app.pc_source = "missing-unused-pc-input"
                app.output.set(str(self.root / "gui-output"))
                with patch.object(app, "remember"), patch.object(gui.threading, "Thread") as thread:
                    app.build()
                    self.assertIsNone(thread.call_args.kwargs["args"][3])
                    thread.return_value.start.assert_called_once()
        finally:
            root.destroy()

    def test_package_without_the_tools_or_program_greys_out_the_pc_cartridge(self):
        import tkinter as tk
        from tools.n64 import rombuilder_gui as gui
        payload = self.root / "payload-without-pc"
        (payload / "elf" / "multiplayer").mkdir(parents=True)
        root = gui.TkinterDnD.Tk() if gui.TkinterDnD is not None else tk.Tk()
        root.withdraw()
        try:
            with patch.object(gui, "load_settings", return_value={"pc_expansion": True}), \
                    patch.object(gui, "payload_root", return_value=payload):
                self.assertFalse(gui.included("pc-expansion", tools=True))
                app = gui.App(root)
                root.update_idletasks()
                self.assertFalse(app.choice["pc_expansion"].get())
                self.assertEqual(app.pc_panel.winfo_manager(), "")
            for folder, there in ((payload / "ce-tools", False), (payload / "elf" / "pc-expansion", True)):
                folder.mkdir()
                with patch.object(gui, "payload_root", return_value=payload):
                    self.assertEqual(gui.included("pc-expansion", tools=True), there)
        finally:
            root.destroy()

    def test_gui_worker_passes_selected_pc_source_and_tools(self):
        from tools.n64 import rombuilder_gui as gui
        app = object.__new__(gui.App)
        app.messages = queue.Queue()
        app.cancel = threading.Event()
        with patch.object(gui, "RomBuilder") as cls:
            cls.return_value.run.return_value = []
            app.run_build("xbox", "out", ["pc_expansion"], "pc", [], "trusted")
            self.assertEqual(cls.call_args.kwargs["pc_source"], "pc")
            self.assertEqual(cls.call_args.kwargs["ce_tools"], "trusted")


if __name__ == "__main__":
    unittest.main()
