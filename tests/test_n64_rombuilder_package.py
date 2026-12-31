"""Package recipe smoke tests; PyInstaller and all native binaries are stubbed."""
import contextlib
import io
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools.n64 import package_rombuilder as package
from tools.n64 import program_modules


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / "repo"
        self.tools = self.root / "n64tools"
        self.elf = self.root / "elf"
        self.invader = self.root / "invader"
        self.ce_tools = self.root / "cetools"
        self.pc_elf = self.root / "pcelf"
        self.output = self.root / "output"
        for folder in [self.tools, self.elf / "campaign", self.ce_tools, self.pc_elf,
                       self.repo / "tools" / "n64" / "invader_lite", self.repo / "assets" / "paintball",
                       self.repo / "assets" / "hudzoom", self.repo / "assets" / "gametype",
                       self.repo / "port" / "n64", self.invader / "src" / "tag" / "hek" / "definition",
                       self.invader / "include" / "invader" / "hek", self.invader / "src" / "bitmap" / "p8"]:
            folder.mkdir(parents=True, exist_ok=True)
        for name in package.TOOLS + package.OWN_TOOLS:
            (self.tools / (name + ".exe")).write_bytes(b"never executed fixture")
        for program, folder in ("multiplayer", self.elf), ("campaign", self.elf / "campaign"), ("pc-expansion", self.pc_elf):
            for name in ["halo.elf.stripped", "halo.elf.sym", program_modules.SYMBOLS, *program_modules.MODULES[program]]:
                (folder / name).write_bytes(b"program fixture")
        for name in package.CE_TOOLS:
            (self.ce_tools / (name + ".exe")).write_bytes(b"never executed conversion fixture")
        (self.repo / "tools" / "n64" / "invader_lite" / "NOTICE").write_text("the conversion tools' licences")
        (self.repo / "tools" / "n64" / "rombuilder_main.py").write_text("# entry point")
        (self.repo / "tools" / "n64" / "texture_choices.json").write_text("{}")
        (self.tools / "libdragon-LICENSE.md").write_text("libdragon's licence")
        (self.repo / "assets" / "paintball" / "paint-splatter-original.png").write_bytes(b"original art fixture")
        # (the zoomed views' textures, which the package carries: assets/hudzoom)
        (self.repo / "assets" / "hudzoom" / "zoom00.bin").write_bytes(b"scope texture fixture")
        # (SCREEN CHEAT's game type picture, which the package carries: assets/gametype)
        (self.repo / "assets" / "gametype" / "screen-cheat.png").write_bytes(b"game type picture fixture")
        (self.repo / "port" / "n64" / "port.json").write_text('{"campaign": {"maps": ["a30"]}}')
        (self.repo / "campaign_edits").mkdir()
        (self.repo / "campaign_edits" / "a30.json").write_text("{}")
        (self.invader / "include" / "invader" / "hek" / "fourcc.hpp").write_text("// definitions")
        (self.invader / "LICENSE.md").write_text("Invader GPL licence fixture")
        self.palette_bytes = b"".join(bytes((0 if index >= 254 else 255, index, 255 - index, index ^ 0x55))
                                      for index in range(256))
        (self.invader / "src" / "bitmap" / "p8" / "p8_palette").write_bytes(self.palette_bytes)
        self.staged_palette = None
        self.addCleanup(patch.stopall)
        patch.object(package, "REPO", self.repo).start()
        patch.object(package, "make_icon", side_effect=self.icon).start()
        patch.object(package.subprocess, "run", side_effect=self.pyinstaller).start()
        self.payload = {}

    def icon(self, folder):
        png, ico = folder / "icon.png", folder / "icon.ico"
        png.write_bytes(b"png fixture")
        ico.write_bytes(b"ico fixture")
        return png, ico

    def pyinstaller(self, command, check):
        self.assertEqual(command[:3], [sys.executable, "-m", "PyInstaller"])
        self.command = command
        stage = Path(command[command.index("--distpath") + 1]).parent
        payload = stage / "payload"
        self.payload = {p.relative_to(payload).as_posix(): p.read_bytes()
                        for p in payload.rglob("*") if p.is_file()}
        # Exercise the real loader while the staged payload still exists.
        # No external Invader tree or cached palette may satisfy this read.
        from tools.n64 import bitmaps
        bitmaps._p8_palette.cache_clear()
        try:
            with patch.object(bitmaps, "DEFINITIONS", payload / "invader" / "src" / "tag" / "hek" / "definition"):
                self.staged_palette = bitmaps._p8_palette()
        finally:
            bitmaps._p8_palette.cache_clear()
        built = stage / "dist" / package.NAME
        built.mkdir(parents=True)
        (built / "Halo64RomBuilder.exe").write_bytes(b"not a real executable")

    def run_package(self, extra=(), release_check=False):
        # (the fixtures' programs are no ELFs: a test package, unless the
        # release check itself is tested)
        argv = ["package", "--tools", str(self.tools), "--elf", str(self.elf),
                "--invader", str(self.invader), "--out", str(self.output), *extra,
                *(() if release_check else ("--allow-test-flags",))]
        with patch.object(sys, "argv", argv):
            package.main()

    def test_package_refuses_a_program_it_cannot_tell_is_a_release_one(self):
        with self.assertRaises(SystemExit) as context:
            self.run_package(release_check=True)
        self.assertEqual(context.exception.code, 2)
        self.assertEqual(self.payload, {})

    def test_vanilla_package_needs_no_pc_tools_or_assets(self):
        self.run_package()
        self.assertIn("elf/multiplayer/halo.elf.stripped", self.payload)
        self.assertIn("elf/campaign/halo.elf.stripped", self.payload)
        self.assertFalse(any(k.startswith("ce-tools/") or "pc-expansion" in k for k in self.payload))
        self.assertIn("art/paint-splatter-original.png", self.payload)
        self.assertIn("art/gametype/screen-cheat.png", self.payload)
        self.assertIn("art/hudzoom/zoom00.bin", self.payload)
        # (the programs' version, which the ROM builder on macOS and Linux checks)
        from tools.n64.version import VERSION
        self.assertEqual(self.payload["version.txt"], VERSION.encode() + b"\n")
        # (every cartridge's maps are compressed: compress_map.py)
        self.assertIn("bin/mkasset.exe", self.payload)
        # (the program that makes a level's far hills: level_horizon.py)
        self.assertIn("bin/horizon.exe", self.payload)
        self.assertFalse(any(k.endswith(".map") for k in self.payload))

    def test_sight_tables_go_where_the_builder_looks(self):
        self.run_package()
        self.assertFalse(any(k.startswith("sight_tables") for k in self.payload))
        tables = self.root / "tables"
        tables.mkdir()
        (tables / "bloodgulch.vis").write_bytes(b"table fixture")
        (tables / "README.txt").write_text("not a table")
        self.run_package(["--sight-tables", str(tables)])
        self.assertEqual([k for k in self.payload if k.startswith("sight_tables")], ["sight_tables/bloodgulch.vis"])
        from tools.n64 import rombuilder
        payload = self.root / "payload"
        with patch.dict("os.environ", HALO64_PAYLOAD=str(payload)):
            self.assertEqual(rombuilder.sight_tables(), [])
            (payload / "sight_tables").mkdir(parents=True)
            self.assertEqual(rombuilder.sight_tables(), ["--sight-tables", str(payload / "sight_tables")])

    def test_package_missing_a_file_fails_before_pyinstaller(self):
        for path in (self.tools / "mkasset.exe", self.tools / "horizon.exe", self.tools / "libdragon-LICENSE.md",
                     self.repo / "tools" / "n64" / "texture_choices.json", self.repo / "campaign_edits" / "a30.json"):
            path.rename(self.root / "away")
            said = io.StringIO()
            with self.subTest(path.name), contextlib.redirect_stderr(said), self.assertRaises(SystemExit) as context:
                self.run_package()
            self.assertEqual(context.exception.code, 2)
            self.assertIn(path.name, said.getvalue())
            self.assertEqual(self.payload, {})
            (self.root / "away").rename(path)
        self.run_package()
        self.assertEqual((self.output / package.NAME / "libdragon-LICENSE.md").read_text(), "libdragon's licence")
        self.assertIn("texture_choices.json", " ".join(self.command))
        # (campaign.py's EDITS_DIR in the packaged program: _internal/campaign_edits)
        self.assertIn(f"{self.repo / 'campaign_edits'}{os.pathsep}campaign_edits", self.command)

    def test_package_missing_a_module_fails_before_pyinstaller(self):
        pc = ["--pc-expansion-elf", str(self.pc_elf), "--ce-tools", str(self.ce_tools)]
        only_own_games = set(program_modules.MODULES["multiplayer"]) - set(program_modules.MODULES["online"])
        shutil.copytree(self.elf, self.elf / "online", ignore=shutil.ignore_patterns("campaign", *only_own_games))
        folders = {"multiplayer": self.elf, "campaign": self.elf / "campaign", "online": self.elf / "online", "pc-expansion": self.pc_elf}
        for program, folder in folders.items():
            modules = [*package.PROGRAM * (program != "pc-expansion"), *program_modules.MODULES[program], program_modules.SYMBOLS]
            # (all of the online program's files away is a build without it, which is right; its modules alone are none)
            for names in [[name] for name in modules] + [[*package.PROGRAM] if program == "online" else modules]:
                for name in names:
                    (folder / name).rename(folder / f"{name}.away")
                said = io.StringIO()
                with self.subTest(program, missing=names), contextlib.redirect_stderr(said):
                    with self.assertRaises(SystemExit) as context:
                        self.run_package(pc)
                    self.assertEqual(context.exception.code, 2)
                    self.assertIn(f"{program}: no {', '.join(names)} in {folder}", said.getvalue())
                    self.assertEqual(self.payload, {})
                for name in names:
                    (folder / f"{name}.away").rename(folder / name)
        self.run_package(pc)
        self.assertEqual({name for name in self.payload if name.endswith((".dso", ".msym"))},
                         {f"elf/{program}/{name}" for program in folders
                          for name in (*program_modules.MODULES[program], program_modules.SYMBOLS)})

    def test_pc_payload_has_its_program_and_the_tools_custom_edition_maps_use(self):
        self.run_package(["--pc-expansion-elf", str(self.pc_elf), "--ce-tools", str(self.ce_tools)])
        self.assertIn("elf/pc-expansion/halo.elf.stripped", self.payload)
        self.assertIn("bin/mkasset.exe", self.payload)
        self.assertIn("compress_map", package.CONVERTERS)
        self.assertIn("fx_pool", package.CONVERTERS)
        self.assertEqual({k for k in self.payload if k.startswith("ce-tools/")}, {f"ce-tools/{n}.exe" for n in package.CE_TOOLS})
        self.assertFalse(any(k.startswith("elf/custom/") for k in self.payload))
        notices = self.output / package.NAME
        self.assertEqual((notices / "custom-edition-tools-NOTICE.txt").read_text(), "the conversion tools' licences")
        self.assertIn("PC Expansion", (notices / "README.txt").read_text())
        self.assertFalse(any(k.endswith(".map") for k in self.payload))

    def test_pc_package_missing_mkasset_fails_before_pyinstaller(self):
        (self.tools / "mkasset.exe").unlink()
        with self.assertRaises(SystemExit) as context:
            self.run_package(["--pc-expansion-elf", str(self.pc_elf), "--ce-tools", str(self.ce_tools)])
        self.assertEqual(context.exception.code, 2)
        self.assertEqual(self.payload, {})

    def test_actual_p8_loader_reads_staged_selected_invader_palette(self):
        self.run_package()
        self.assertEqual(self.payload["invader/src/bitmap/p8/p8_palette"], self.palette_bytes)
        self.assertEqual(len(self.staged_palette), 256)
        self.assertEqual(self.staged_palette[0], bytes((0, 255, 0x55, 255)))
        self.assertEqual(self.staged_palette[253], bytes((253, 2, 253 ^ 0x55, 255)))
        self.assertEqual(self.staged_palette[254], bytes((254, 1, 254 ^ 0x55, 0)))
        self.assertEqual(self.staged_palette[255], bytes((255, 0, 255 ^ 0x55, 0)))

    def test_missing_or_wrong_size_palette_rejected_before_packaging(self):
        palette = self.invader / "src" / "bitmap" / "p8" / "p8_palette"
        for data in (None, b"short", self.palette_bytes + b"excess"):
            if data is None:
                palette.unlink(missing_ok=True)
            else:
                palette.write_bytes(data)
            with self.assertRaises(SystemExit) as context:
                self.run_package()
            self.assertEqual(context.exception.code, 2)
            self.assertEqual(self.payload, {})

    def test_incomplete_pc_package_rejected_before_execution(self):
        incomplete = [["--ce-tools", str(self.ce_tools)], ["--pc-expansion-elf", str(self.pc_elf)],
                      ["--pc-expansion-elf", str(self.root), "--ce-tools", str(self.ce_tools)],
                      ["--pc-expansion-elf", str(self.pc_elf), "--ce-tools", str(self.tools)]]
        for options in incomplete:
            with self.subTest(options), self.assertRaises(SystemExit) as context:
                self.run_package(options)
            self.assertEqual(context.exception.code, 2)
            self.assertEqual(self.payload, {})


if __name__ == "__main__":
    unittest.main()
