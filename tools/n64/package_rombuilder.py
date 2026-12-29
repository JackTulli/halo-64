"""Packages the Halo 64 ROM Builder for Windows (PyInstaller), run with a
Windows Python that has pillow, tkinterdnd2, sv-ttk and pyinstaller:

    python tools/n64/package_rombuilder.py --tools <folder> --out <folder>
        [--elf build/n64] [--invader ~/n64/invader]
        [--pc-expansion-elf build/n64/pc-expansion --pc-tools <trusted tools>
         --pc-tool-notices <matching licence/source-offer files>]
        [--custom-elf build/n64/custom --ce-tools <invader-lite and ogg2wav for Windows>]
        [--online-kit <halo64-link's link/sc64/make-kit.sh --template folder>]
        [--sight-tables <folder of the levels' sight tables>]
        [--allow-test-flags]

The online cartridge's program comes from build/n64/online when the build
has it (ninja target online); --online-kit adds Halo 64 Link's kit (the
Link, the SummerCart64 bridge, the launchers and their licences), which the
builder fills with the cartridge and the player's maps (the Halo64Online
folder).

--sight-tables adds the levels' sight tables (tools/n64/level_sight.py), which
convert.py then puts onto the cartridge. They are numbers made from the game's
maps, so nothing of them goes in without the option.

The Custom Edition cartridge (--custom-elf, --ce-tools, together): its
program (ninja target custom) and the tools that make Custom Edition maps
Xbox maps, built by tools/n64/invader_lite/build.sh for Windows; their
notices come from tools/n64/invader_lite.

What goes in, beside Python and the converters (tools/n64): the payload --
libdragon's tools for Windows (tools/n64/build_windows_tools.sh), each
cartridge's prebuilt program (the compressed stripped ELF and its symbols
from the N64 build, configured with `tools/n64_build.py --release`: without
the test flags, which the packaging checks in the build folder's halo.elf,
--allow-test-flags for a test package; code, no Halo data; with its modules
-- HUD STYLE 64's and the projectiles' -- and the program's symbols for
them), HUD STYLE 64's textures (assets/hud64,
project-original), SCREEN CHEAT's game type picture (assets/gametype,
project-original), Invader's tag definitions (the converters read them),
port/n64/port.json and version.txt (tools/n64/version.py's) -- and the licences of what it carries. The result is a folder (Halo64RomBuilder.exe beside its
_internal folder) and a zip of it.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO))
from tools.n64.rombuilder import BuildError, check_module_files, elf_symbols  # noqa: E402
from tools.n64.version import VERSION  # noqa: E402
NAME = "Halo64RomBuilder"
# (mkasset compresses every cartridge's maps: compress_map.py)
TOOLS = ("mksprite", "audioconv64", "mkdfs", "n64tool", "ed64romconfig", "mkasset")
# this repository's own (a level's far hills: level_horizon.py)
OWN_TOOLS = ("horizon",)
CONVERTERS = ("convert", "ui", "music", "soundbank", "prune", "pc_prepare", "pc_thumbnails", "paint_masks", "decal_bank",
              "compress_map", "fx_pool", "ce_prepare", "animation_decompress")
PC_TOOLS = tuple("invader-" + name for name in ("extract", "convert", "refactor", "bludgeon", "edit", "sound", "build")) + ("ffmpeg",)
# the Custom Edition maps' tools (tools/n64/ce_prepare.py)
CE_TOOLS = tuple("invader-" + name for name in ("extract", "convert", "refactor", "bludgeon", "edit", "sound", "build")) + ("ogg2wav",)

NOTICES = """Halo 64 ROM Builder
===================

Makes the Halo 64 cartridges (Nintendo 64 ROMs) from your own copy of
Halo: Combat Evolved for the original Xbox. No Halo files come with it.

https://github.com/JackTulli/halo-64

It carries:

- the Halo 64 program for each cartridge, built from the halo-64 sources;
- libdragon's mksprite, audioconv64, mkdfs, n64tool, ed64romconfig and
  mkasset (https://github.com/DragonMinded/libdragon), built for Windows
  (libdragon-LICENSE.md);
- Invader's Halo tag definitions and fixed P8 palette (https://github.com/SnowyMouse/invader,
  GPL-3.0: invader-LICENSE.md; the source is at that address);
- Python (PSF licence), Pillow (MIT-CMU), tkinterdnd2 and tkdnd (MIT),
  sv-ttk (MIT), packaged with PyInstaller.
"""


def make_icon(folder):
    """the program's icon: a "64" in a ring (no Halo art)"""
    from PIL import Image, ImageDraw, ImageFont
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((8, 8, size - 8, size - 8), fill=(18, 40, 30, 255), outline=(108, 203, 95, 255), width=14)
    try:
        font = ImageFont.truetype("segoeuib.ttf", 120)
    except OSError:
        font = ImageFont.load_default()
    box = draw.textbbox((0, 0), "64", font=font)
    draw.text(((size - (box[2] - box[0])) / 2 - box[0], (size - (box[3] - box[1])) / 2 - box[1]), "64",
              font=font, fill=(220, 240, 220, 255))
    png = folder / "rombuilder.png"
    img.resize((64, 64), Image.LANCZOS).save(png)
    ico = folder / "rombuilder.ico"
    img.save(ico, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    return png, ico


def test_flags_left_in(cartridge, folder):
    """None if the program beside its build output is a release program
    (tools/n64_build.py --release: n64_debug_flag is not in its link), else
    why it may not go into the package. The link's halo.elf is read: the
    payload's halo.elf.sym is compressed"""
    program = folder / "halo.elf"
    if not program.is_file():
        return (f"{cartridge}: no halo.elf in {folder} to tell a release program from a developer one; package "
                "from the build folder, or pass --allow-test-flags for a test package")
    if "n64_debug_flag" in elf_symbols(program):
        return (f"{cartridge}: {program} was built without tools/n64_build.py --release (the test flags are in "
                "it); build it with --release, or pass --allow-test-flags for a test package")
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tools", type=Path, required=True, help="libdragon's tools for Windows (.exe)")
    parser.add_argument("--elf", type=Path, default=REPO / "build" / "n64", help="the N64 build folder")
    parser.add_argument("--invader", type=Path, default=Path.home() / "n64" / "invader")
    parser.add_argument("--pc-expansion-elf", type=Path, help="optional distinct PC expansion program folder")
    parser.add_argument("--pc-tools", type=Path, help="trusted Windows Invader + FFmpeg executables and required DLLs")
    parser.add_argument("--pc-tool-notices", type=Path, help="licence/source-offer notices matching your supplied PC tool builds")
    parser.add_argument("--custom-elf", type=Path, help="the Custom Edition cartridge's program folder (build/n64/custom)")
    parser.add_argument("--ce-tools", type=Path, help="invader-lite's Windows tools and ogg2wav.exe (tools/n64/invader_lite)")
    parser.add_argument("--online-kit", type=Path,
                        help="Halo 64 Link's kit without the cartridge and maps (halo64-link: link/sc64/make-kit.sh --template)")
    parser.add_argument("--sight-tables", type=Path,
                        help="the levels' sight tables to take along (level_sight.py; made from the game's maps)")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--allow-test-flags", action="store_true",
                        help="test packages only: take programs built without tools/n64_build.py --release")
    args = parser.parse_args()
    if args.online_kit:
        if not (args.elf / "online" / "halo.elf.stripped").is_file():
            parser.error("the online kit needs the online cartridge's program (ninja -f build/n64/build.ninja online)")
        for name in ("play-sc64.bat", "README.txt", "link/halo64-link", "link/start-link.sh", "sc64/sc64_bridge.exe"):
            if not (args.online_kit / name).is_file():
                parser.error(f"the online kit has no {name}")
        if (args.online_kit / "halo-online.z64").exists() or (args.online_kit / "maps").exists():
            parser.error("the online kit must not hold a cartridge or maps (make-kit.sh --template)")
    sight_tables = sorted(args.sight_tables.glob("*.vis")) if args.sight_tables else []
    if args.sight_tables and not sight_tables:
        parser.error(f"no sight tables (*.vis) in {args.sight_tables}")
    if bool(args.custom_elf) != bool(args.ce_tools):
        parser.error("the Custom Edition cartridge needs --custom-elf and --ce-tools together")
    if args.ce_tools:
        for name in CE_TOOLS:
            if not (args.ce_tools / f"{name}.exe").is_file():
                parser.error(f"missing Custom Edition tool: {name}.exe")
        for name in ("halo.elf.stripped", "halo.elf.sym"):
            if not (args.custom_elf / name).is_file():
                parser.error(f"missing the Custom Edition program's {name} (ninja -f build/n64/build.ninja custom)")

    for name in TOOLS:
        if not (args.tools / f"{name}.exe").is_file():
            parser.error(f"missing libdragon tool: {name}.exe (tools/n64/build_windows_tools.sh)")
    for name in OWN_TOOLS:
        if not (args.tools / f"{name}.exe").is_file():
            parser.error(f"missing tool: {name}.exe (tools/n64/build_windows_tools.sh)")
    palette = args.invader / "src" / "bitmap" / "p8" / "p8_palette"
    if not palette.is_file() or palette.stat().st_size != 1024:
        parser.error("Invader src/bitmap/p8/p8_palette must contain exactly 1024 bytes")
    selected = (args.pc_expansion_elf, args.pc_tools, args.pc_tool_notices)
    if any(selected) and not all(selected):
        parser.error("PC expansion packaging requires --pc-expansion-elf, --pc-tools and --pc-tool-notices together")
    if args.pc_expansion_elf:
        for name in PC_TOOLS:
            if not (args.pc_tools / f"{name}.exe").is_file():
                parser.error(f"missing supplied PC tool: {name}.exe")
        if not args.pc_tool_notices.is_dir() or not any(p.is_file() for p in args.pc_tool_notices.iterdir()):
            parser.error("--pc-tool-notices must contain the supplied tools' licence/source-offer notices")
    programs = [("multiplayer", args.elf), ("campaign", args.elf / "campaign")]
    if args.pc_expansion_elf:
        programs.append(("pc-expansion", args.pc_expansion_elf))
    if args.custom_elf:
        programs.append(("custom", args.custom_elf))
    # (Halo 64 Online's program, when the build has it: ninja target online)
    if (args.elf / "online" / "halo.elf.stripped").is_file():
        programs.append(("online", args.elf / "online"))
    # (release programs only, unless asked: a developer program carries the
    # test flags' code, 62 to 80 KB of the cartridge's heap)
    for cartridge, folder in programs:
        wrong = None if args.allow_test_flags else test_flags_left_in(cartridge, folder)
        if wrong:
            parser.error(wrong)
    stage = Path(tempfile.mkdtemp(prefix="halo64-package-"))
    try:
        # the converters, a regular package (tools/ is a namespace package
        # in the repository)
        source = stage / "src"
        (source / "tools").mkdir(parents=True)
        (source / "tools" / "__init__.py").write_text("", encoding="utf-8")
        shutil.copytree(REPO / "tools" / "n64", source / "tools" / "n64",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.sh"))
        # the payload
        payload = stage / "payload"
        (payload / "bin").mkdir(parents=True)
        for name in TOOLS + OWN_TOOLS:
            shutil.copy2(args.tools / f"{name}.exe", payload / "bin" / f"{name}.exe")
        for cartridge, folder in programs:
            target = payload / "elf" / cartridge
            target.mkdir(parents=True)
            for name in ("halo.elf.stripped", "halo.elf.sym"):
                shutil.copy2(folder / name, target / name)
            # (the modules built with this program -- HUD STYLE 64's, the
            # projectiles' -- and the program's symbols for them, together or
            # not at all, the symbols checked against the link's halo.elf:
            # rombuilder.check_module_files)
            try:
                files = check_module_files(folder)
            except BuildError as error:
                sys.exit(f"{cartridge}: {error}")
            if files:
                for path in [*files[0], files[1]]:
                    shutil.copy2(path, target / path.name)
        definitions = payload / "invader" / "src" / "tag" / "hek" / "definition"
        shutil.copytree(args.invader / "src" / "tag" / "hek" / "definition", definitions)
        # bitmaps._p8_palette resolves this relative to the definitions tree.
        palette_target = payload / "invader" / "src" / "bitmap" / "p8" / "p8_palette"
        palette_target.parent.mkdir(parents=True)
        shutil.copy2(palette, palette_target)
        fourcc = payload / "invader" / "include" / "invader" / "hek"
        fourcc.mkdir(parents=True)
        shutil.copy2(args.invader / "include" / "invader" / "hek" / "fourcc.hpp", fourcc / "fourcc.hpp")
        shutil.copy2(REPO / "port" / "n64" / "port.json", payload / "port.json")
        # (the version the programs are, which tools/n64/rombuilder_unix.py checks)
        # (written as bytes: on Windows, where the release is packaged, text
        # mode would end the line with CR LF)
        (payload / "version.txt").write_bytes((VERSION + "\n").encode("utf-8"))
        art = payload / "art"
        art.mkdir()
        shutil.copy2(REPO / "assets" / "paintball" / "paint-splatter-original.png", art / "paint-splatter-original.png")
        # (HUD STYLE 64's textures: project-original, tools/n64/hud64/hud64_gen.py)
        shutil.copytree(REPO / "assets" / "hud64", art / "hud64")
        # (SCREEN CHEAT's game type picture: project-original, tools/n64/screen_cheat_emblem.py)
        shutil.copytree(REPO / "assets" / "gametype", art / "gametype")
        if args.pc_tools:
            pc_tools = payload / "pc-tools"
            pc_tools.mkdir()
            supplied = [args.pc_tools / f"{name}.exe" for name in PC_TOOLS]
            supplied += sorted(p for p in args.pc_tools.iterdir() if p.suffix.lower() == ".dll" and p.is_file())
            inventory = []
            for binary in supplied:
                target_binary = pc_tools / binary.name
                shutil.copy2(binary, target_binary)
                inventory.append({"name": binary.name, "bytes": binary.stat().st_size,
                                  "sha256": hashlib.sha256(binary.read_bytes()).hexdigest()})
            (payload / "pc-tools.json").write_text(json.dumps(inventory, indent=2), encoding="utf-8")
        if args.ce_tools:
            ce_tools = payload / "ce-tools"
            ce_tools.mkdir()
            inventory = []
            for name in CE_TOOLS:
                binary = args.ce_tools / f"{name}.exe"
                shutil.copy2(binary, ce_tools / binary.name)
                inventory.append({"name": binary.name, "bytes": binary.stat().st_size,
                                  "sha256": hashlib.sha256(binary.read_bytes()).hexdigest()})
            (payload / "ce-tools.json").write_text(json.dumps(inventory, indent=2), encoding="utf-8")
        if args.online_kit:
            shutil.copytree(args.online_kit, payload / "online-kit", ignore=shutil.ignore_patterns("data"))
        for table in sight_tables:
            (stage / "sight_tables").mkdir(exist_ok=True)
            shutil.copy2(table, stage / "sight_tables" / table.name)
        print(f"sight tables: {len(sight_tables)} files, {sum(t.stat().st_size for t in sight_tables)} bytes, from {args.sight_tables}"
              if sight_tables else "sight tables: none (--sight-tables)")
        png, ico = make_icon(payload)
        notices = stage / "notices"
        notices.mkdir()
        (notices / "README.txt").write_text(NOTICES, encoding="utf-8")
        shutil.copy2(args.invader / "LICENSE.md", notices / "invader-LICENSE.md")
        if args.pc_tool_notices:
            shutil.copytree(args.pc_tool_notices, notices / "pc-tools")
            with (notices / "README.txt").open("a", encoding="utf-8") as readme:
                readme.write("\nOptional PC expansion: includes supplied Invader executables and FFmpeg. "
                             "See pc-tools/ for their matching licences and source information. "
                             "Only code, tools and project-original paint art are bundled; supply your own Halo PC maps.\n")
        if args.ce_tools:
            lite = REPO / "tools" / "n64" / "invader_lite"
            shutil.copy2(lite / "NOTICE", notices / "custom-edition-tools-NOTICE.txt")
            with (notices / "README.txt").open("a", encoding="utf-8") as readme:
                readme.write("\nThe Custom Edition cartridge: Invader's tools (GPL-3.0) built without its optional "
                             "libraries as tools/n64/invader_lite in the halo-64 sources describes, and ogg2wav "
                             "(stb_vorbis); see custom-edition-tools-NOTICE.txt for their licences and sources. "
                             "No Custom Edition maps come with it: add your own.\n")
        if sight_tables:
            with (notices / "README.txt").open("a", encoding="utf-8") as readme:
                readme.write("\nSight tables: this package has numbers that tools/n64/level_sight.py in the halo-64 sources "
                             "made from the game's maps: which parts of a level can be seen from where, and boxes about its "
                             "scenery, lamps and items. No picture, sound or model of the game is in them.\n")
        if args.online_kit:
            shutil.copytree(args.online_kit / "link" / "licenses", notices / "online-kit-licenses")
            with (notices / "README.txt").open("a", encoding="utf-8") as readme:
                readme.write("\nHalo 64 Online: the builder writes the Halo64Online folder with Halo 64 Link "
                             "(ChupathingyCE's main, 0.9.0-nightly.48, built as the N64's computer side, GPL-3.0, "
                             "statically linked with musl; source: https://github.com/JackTulli/halo64-link), its "
                             "test server, the SummerCart64 "
                             "bridge (Python, packaged with PyInstaller) and their launchers; online-kit-licenses/ "
                             "has the notices their parts' licences ask for (link/licenses/ in that folder too).\n")
        libdragon_license = args.tools / "libdragon-LICENSE.md"
        if libdragon_license.is_file():
            shutil.copy2(libdragon_license, notices / "libdragon-LICENSE.md")

        command = [
            sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
            "--name", NAME, "--icon", str(ico),
            "--paths", str(source),
            "--distpath", str(stage / "dist"), "--workpath", str(stage / "build"), "--specpath", str(stage),
            "--add-data", f"{payload}{os.pathsep}payload",
            # (the texture picker's choices, beside level.py, which reads them)
            *(["--add-data", f"{source / 'tools' / 'n64' / 'texture_choices.json'}{os.pathsep}tools/n64"]
              if (source / "tools" / "n64" / "texture_choices.json").is_file() else []),
            # (where convert.py looks for them: its --sight-tables)
            *(["--add-data", f"{stage / 'sight_tables'}{os.pathsep}sight_tables"] if sight_tables else []),
            "--collect-all", "tkinterdnd2", "--collect-all", "sv_ttk",
            "--collect-submodules", "tools.n64",
            *[f"--hidden-import=tools.n64.{m}" for m in CONVERTERS],
            str(source / "tools" / "n64" / "rombuilder_main.py"),
        ]
        subprocess.run(command, check=True)
        built = stage / "dist" / NAME
        for path in notices.iterdir():
            if path.is_dir():
                shutil.copytree(path, built / path.name)
            else:
                shutil.copy2(path, built / path.name)
        args.out.mkdir(parents=True, exist_ok=True)
        target = args.out / NAME
        if target.is_symlink() or not target.resolve().is_relative_to(args.out.resolve()):
            raise ValueError("package output must remain inside the selected output folder")
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(built, target)
        archive = shutil.make_archive(str(args.out / NAME), "zip", args.out, NAME)
        print(f"packaged: {target} and {archive}")
    finally:
        shutil.rmtree(stage, ignore_errors=True)


if __name__ == "__main__":
    main()
