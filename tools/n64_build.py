#!/usr/bin/env python3
"""Ninja file for the Nintendo 64 build (port/n64).

    python3 tools/n64_build.py        # writes build/n64/build.ninja
    ninja -f build/n64/build.ninja    # build/n64/halo.z64 (from the repo root)

The game sources are the matching project's own (config/config.json,
project halobetacache), less the subsystems the N64 leaves out
(port/n64/port.json "exclude_dirs"/"exclude_sources"), compiled with
libdragon's MIPS GCC for the big-endian VR4300. The platform layer
(port/n64/src) is ordinary libdragon code. See port/n64/README.md.
"""

import argparse
import fnmatch
import json
import os
import re
import shlex
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tools.ninja_syntax import Writer, escape_path  # noqa: E402
from tools.n64.version import VERSION  # noqa: E402
from tools.n64 import loading_image  # noqa: E402

def posix(value):
    return str(value).replace("\\", "/")


def q(value):
    """Quote one literal path/argument for the POSIX shell used by Ninja/MSYS."""
    return shlex.quote(posix(value).replace("\\", "/")).replace("$", "$$")


N64_INST = Path(os.environ.get("N64_INST", Path.home() / "n64" / "toolchain"))
PORT_DIR = Path("port/n64")
BUILD_DIR = Path("build/n64")
XDK_INCLUDE = Path("port/include/xdk")
TINY3D = Path(os.environ.get("TINY3D", Path.home() / "n64" / "tiny3d"))

# The installer and archive/PC normalization tools produce the explicit input
# files before conversion. They are not imported by the converter dependency
# closure and must not invalidate every converted level when their UI changes.
# (The loading screen's image is its own step: tools/n64/loading_image.py.)
NON_CONVERTER_TOOLS = frozenset({"package_rombuilder.py", "pc_input.py", "pc_prepare.py", "invader_tools.py", "xiso.py",
                                 "fx_pool.py", "loading_image.py", "program_modules.py"})


def converter_source(path):
    return path.name not in NON_CONVERTER_TOOLS and not path.name.startswith(("rombuilder", "test_", "function_order"))


# The loading screen's image (port/n64/src/n64_loading.c) comes from the game's
# program on the disc; whether that program has it is found once a build file.
LOADING_PROGRAM = Path("build/xbox/disc/default.xbe")
LOADING_IMAGE_RULE = "cd $root && $python -m tools.n64.loading_image $in -o $out --optional"
loading_found = {}


def loading_image_step(n, fsdir, program=LOADING_PROGRAM):
    """The build step of the loading screen's image, rom:/ui/loading.bin
    (tools/n64/loading_image.py, LOADING_IMAGE_RULE), and its file; or None
    where the program is missing, cannot be read or has no image: one line
    says which, an earlier build's file is removed, and the build goes on (the
    cartridge shows the menu's loading screen while a map loads). The step is
    --optional and the program a phony target too: a program removed, or
    changed to one without the image, after this does not stop the build
    either (the step then says so, and the file is left out)."""
    if program not in loading_found:
        levels, missing = loading_image.image_from(program)
        if missing:
            print(f"N64 LOADING: {missing}: built without the loading screen's image (the menu's loading screen "
                  "shows while a map loads)")
        loading_found[program] = levels is not None
        if levels is not None:
            # (missing later: out of date, not Ninja's "no known rule" stop)
            n.build(posix(program), "phony")
    loading = fsdir / "ui" / "loading.bin"
    if loading_found[program]:
        n.build(posix(loading), "loading_image", posix(program), implicit=["tools/n64/loading_image.py"])
        return posix(loading)
    if loading.is_file():
        loading.unlink()
    return None


# The MSVC/Xbox environment of the game (see tools/linux_build.py for the
# reasons behind each): 16-bit wchar_t, C89 with common tentative
# definitions, MSVC's tolerance of aliasing, overflow and null checks, small
# structures returned in registers (hs_runtime.c), no fused multiply-adds.
# Retain the early hardware multiplier workaround for physical cartridges.
# No padding before loops, jump targets and labels: the VR4300 issues
# one instruction a cycle from its 16 KB instruction cache, so aligning them
# to 8 bytes gains nothing and the padding takes cache lines (a miss is 48
# cycles in ares).
CODE_FLAGS = [
    "-mfix4300",
    "-falign-jumps=1", "-falign-loops=1", "-falign-labels=1",
]

GAME_ABI = [
    "-march=vr4300", "-mtune=vr4300", "-mabi=o64",
    "-G0",
    "-fms-extensions",
    "-fshort-wchar",
    "-fcommon",
    "-fno-strict-aliasing",
    "-fwrapv",
    "-fno-delete-null-pointer-checks",
    "-freg-struct-return",
    "-ffp-contract=off",
    "-fno-math-errno",
    "-fsigned-char",
    "-ffunction-sections", "-fdata-sections",
    "-falign-functions=32",
    *CODE_FLAGS,
    "-g",
    *(f"-fno-builtin-{name}" for name in (
        "wcslen", "wcsnlen", "wcschr", "wcsrchr", "wcscmp", "wcsncmp", "wcscpy",
        "wcsncpy", "wcscat", "wcsncat", "wmemchr", "wmemcmp", "wmemcpy",
        "wmemmove", "wmemset",
    )),
]

GAME_FLAGS = [
    "-std=gnu89",
    "-D__STRICT_ANSI__",
    "-w",
    "-Wno-error=incompatible-pointer-types",
    "-Wno-error=int-conversion",
    "-Wno-error=implicit-function-declaration",
    "-Wno-error=implicit-int",
    "-Wno-error=return-type",
    "-Wno-error=return-mismatch",
    "-Wno-error=declaration-missing-parameter-type",
]

# libdragon's own flags (n64.mk), for the platform layer
PLATFORM_FLAGS = [
    "-march=vr4300", "-mtune=vr4300", "-mabi=o64", "-G0",
    q(f"-I{N64_INST}/mips64-elf/include/newlib_overrides") if (N64_INST / "mips64-elf/include/newlib_overrides").is_dir() else "",
    q(f"-I{N64_INST}/include"),
    q(f"-I{N64_INST}/mips64-elf/include"),
    "-include", "ktls.h",
    "-falign-functions=32",
    *CODE_FLAGS,
    "-ffunction-sections", "-fdata-sections", "-g",
    "-std=gnu17",
    "-DN64", "-DLIBDRAGON_PREVIEW=2",
    "-Wall", "-Wno-unused-function", "-Wno-unused-variable",
]


def load_projects():
    config = json.load(open(ROOT / "config" / "config.json", encoding="utf-8"))
    return {p["name"]: p for p in config["projects"]}


def main(argv=None):
    global BUILD_DIR
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pc-expansion", action="store_true", help="also generate the separate PC multiplayer cartridge")
    parser.add_argument("--pc-maps", type=Path, help="explicit folder containing all six normalized Xbox-v5 PC maps")
    parser.add_argument("--pc-ui-bitmap", type=Path, help="owned extracted HEK mp_map_grafix.bitmap with the PC thumbnails")
    parser.add_argument("--definitions", type=Path, default=Path(os.environ.get("INVADER_DEFINITIONS", "dependencies/invader/src/tag/hek/definition")))
    parser.add_argument("--build-dir", type=Path, default=BUILD_DIR, help="generated artifacts (default build/n64; Ninja execution uses a POSIX/MSYS shell)")
    parser.add_argument("--release", action="store_true",
                        help="release programs (the ROM Builder's): the test flags left out, each use folded to its "
                             "value with no flag file (N64_STRIP_TEST_FLAGS, port/n64/include/n64_debug_flags.h); "
                             "62 to 80 KB less program, so more heap. Developer and test builds leave it off")
    parser.add_argument("--programs-only", action="store_true",
                        help="the cartridges' programs alone, as tools/n64/package_rombuilder.py takes them: no maps "
                             "are read and no ROM is made (tools/release/programs.sh)")
    args = parser.parse_args(argv)
    os.chdir(ROOT)
    BUILD_DIR = args.build_dir
    from tools.n64.convert import validate_pc_maps, PC_MAPS
    from tools.n64.pc_prepare import check_recipe
    # (the PC cartridge's ROM needs its maps; its program alone, as the other cartridges', none)
    pc_rom = args.pc_expansion and not args.programs_only
    if args.programs_only and (args.pc_maps or args.pc_ui_bitmap):
        parser.error("--programs-only reads no maps: leave out --pc-maps and --pc-ui-bitmap")
    try:
        pc_maps = validate_pc_maps(pc_rom, args.pc_maps)
        if pc_maps is not None:
            check_recipe(pc_maps)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    if pc_rom:
        if args.pc_ui_bitmap is None or not args.pc_ui_bitmap.is_file():
            parser.error("--pc-expansion requires --pc-ui-bitmap with the extracted owned PC menu bitmap")
        args.pc_ui_bitmap = args.pc_ui_bitmap.resolve()
    elif args.pc_ui_bitmap is not None:
        parser.error("--pc-ui-bitmap requires --pc-expansion")
    definitions = args.definitions.resolve()
    p8_palette = posix(definitions.parents[2] / "bitmap" / "p8" / "p8_palette")
    port = json.load(open(PORT_DIR / "port.json", encoding="utf-8"))
    opt = port.get("optimisation", "-Os")
    # the game's units (and the XDK layer compiled with them) may have a
    # level of their own ("game_optimisation"). The cartridge platform
    # retains its separately selected optimisation (rendering is speed-sensitive).
    game_opt = port.get("game_optimisation", opt)
    platform_opt = port.get("platform_optimisation", opt)
    # small data ("small_data": bytes, -G): globals up to that size in
    # .sdata/.sbss, reached from $gp in one instruction instead of two
    # (libdragon itself is built with the compiler's default, 8); 0 keeps
    # every global out of it
    small = f"-G{int(port.get('small_data', 0))}"
    global GAME_ABI, PLATFORM_FLAGS
    GAME_ABI = [small if flag == "-G0" else flag for flag in GAME_ABI]
    PLATFORM_FLAGS = [small if flag == "-G0" else flag for flag in PLATFORM_FLAGS]
    projects = load_projects()
    project = projects["halobetacache"]
    options = project.get("options", {})
    exclude_dirs = [d.rstrip("/") + "/" for d in port.get("exclude_dirs", [])]
    exclude_sources = set(port.get("exclude_sources", []))

    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    out = open(BUILD_DIR / "build.ninja", "w", encoding="utf-8")
    n = Writer(out)
    n.comment("generated by tools/n64_build.py - do not edit")
    n.variable("builddir", posix(BUILD_DIR))
    n.variable("root", q(ROOT))
    n.variable("bin", q(N64_INST / "bin"))
    n.variable("n64inst", q(N64_INST))
    n.variable("cc", q(N64_INST / "bin" / "mips64-elf-gcc"))
    n.variable("python", q(os.environ.get("N64_PYTHON", sys.executable)))
    n.variable("definitions", q(definitions))
    n.newline()

    n.rule("cc", command="cd $root && $cc -MMD -MF $out.d $cflags -c $in -o $out",
           description="N64 CC $in", depfile="$out.d", deps="gcc")
    n.rule("semantics",
           command="cd $root && $python tools/linux_msvc_semantics.py --output $out $scan",
           description="N64 MSVC SEMANTICS $out", restat=True)
    n.rule("link",
           command=("cd $root && export N64_INST=$n64inst && $cc -march=vr4300 -mtune=vr4300 -mabi=o64 -g -o $out @$out.rsp "
                    "-L$libdir $ldlibs -lc -Wl,-L$libdir -Wl,-L$orderdir -Wl,-T$ldscript -Wl,--gc-sections "
                    "-Wl,--wrap,__do_global_ctors -Wl,-Map=$out.map $ldflags "
                    "&& $python tools/n64_link_check.py $objlist --check"),
           description="N64 LINK $out", rspfile="$out.rsp", rspfile_content="$in_newline")
    # a cartridge's program alone (the ROM Builder's: it makes the ROM)
    n.rule("program",
           command=("cd $root && export N64_INST=$n64inst && $bin/n64sym --all $in $in.sym && cp $in $in.stripped && "
                    "$bin/mips64-elf-strip -s $in.stripped && "
                    "$bin/n64elfcompress -o $outdir -c $rom_elf_compression $in.stripped"),
           description="N64 PROGRAM $in")
    # a module (the projectiles': port/n64/src/n64_particles.c loads it, with
    # port/n64/src/n64_module.c): linked on its own, keeping only what its
    # one export reaches (n64_projectiles_module.h), its imports kept in the
    # program (one externs linker script for all), the program's symbols for
    # them in the ROM (.msym); stored as it is (-c 0: n64_module.c reads it
    # so)
    n.rule("dso_link",
           command=("cd $root && $bin/mips64-elf-ld --emit-relocs --unresolved-symbols=ignore-all --nmagic "
                    "--gc-sections -u $export -T$libdir/dso.ld -Map=$out.map -o $out $in"),
           description="N64 MODULE LINK $out")
    n.rule("dso", command="cd $root && export N64_INST=$n64inst && $bin/n64dso -o $outdir -c 0 $in",
           description="N64 MODULE $out")
    n.rule("dso_extern", command="cd $root && export N64_INST=$n64inst && $bin/n64dso-extern -o $out $in",
           description="N64 MODULE IMPORTS $out")
    n.rule("msym", command="cd $root && export N64_INST=$n64inst && $bin/n64dso-msym -e $externs $in $out",
           description="N64 PROGRAM SYMBOLS $out")
    n.rule("copy", command="cd $root && mkdir -p $$(dirname $out) && cp $in $out", description="N64 COPY $out")
    n.rule("z64",
           command=("cd $root && export N64_INST=$n64inst INVADER_DEFINITIONS=$definitions && $bin/n64sym --all $in $in.sym && cp $in $in.stripped && "
                    "$bin/mips64-elf-strip -s $in.stripped && "
                    "$bin/n64elfcompress -o $outdir -c $rom_elf_compression $in.stripped && "
                    "$bin/n64tool --toc --title \"$title\" --output $out.tmp --align 256 $in.stripped $in.sym $msym $extra && "
                    "$bin/ed64romconfig --expansionpak required --savetype eeprom4k --regionfree $out.tmp && mv $out.tmp $out"),
           description="N64 ROM $out")
    n.newline()

    semantics = BUILD_DIR / "halo_msvc_semantics.h"
    game_headers = sorted(posix(p) for p in Path("source").rglob("*") if p.suffix in (".c", ".h"))
    n.build(posix(semantics), "semantics",
            implicit=["tools/linux_msvc_semantics.py", *map(posix, sorted(XDK_INCLUDE.glob("*.h"))), *game_headers],
            variables={"scan": f"--all-inlines --exclude-static --tags source --inlines source --inlines {XDK_INCLUDE.as_posix()}"})

    base_defines = " ".join(f"-D{d}" for d in options.get("defines") or [] if d not in port.get("drop_defines", []))
    base_defines += " " + " ".join(f"-D{d}" for d in port.get("defines", []))
    includes = " ".join(
        "-I" + shlex.quote(d) for d in options.get("include_dirs") or [] if Path(d) != Path("xbox/include"))
    # link-time optimisation of the game's units (port.json "lto"): the
    # decompiled code calls small getters across files on every object
    # (datum_get, tag_get, tag_block_get_element_with_size...); fat objects
    # keep the plain symbols tools/n64_link_check.py reads
    lto = ["-flto", "-ffat-lto-objects"] if port.get("lto") else []
    # extra flags by source: a path, or a pattern ("source/physics/*.c");
    # every matching entry's flags are added, in port.json's order (a later
    # -O wins over the unit's own)
    source_flags = port.get("source_flags", {})

    # the modules' units, by module: the projectiles' tracers, trails and
    # glows, rom:/projectiles.dso (the program keeps the setting, the hook and the dots,
    # port/n64/src/n64_particles.c), and the bots', rom:/bots.dso, and
    # rom:/bots_objectives.dso for games with objectives (one source; the
    # program keeps a stub, port/n64/game/n64_bots_stub.c; the campaign and
    # online cartridges, whose games have no bots, have none), and SCREEN
    # CHEAT's, rom:/screencheat.dso (the program keeps the mode and the
    # bodies' test, port/n64/game/n64_screen_cheat_stub.c; the campaign
    # cartridge, whose menu has no game types, has none), the main menu's
    # with its CONTROLS and CONTROL STYLE pages, rom:/menu.dso (loaded as the
    # menu opens, given back before a map loads; the program keeps its state,
    # the maps' names and the settings: n64_menu_store.c), the title's
    # stars', rom:/titlestars.dso
    # (loaded with the title's scene: n64_menu.c), the loading screen's,
    # rom:/loading.dso (the program keeps the hooks,
    # port/n64/src/n64_loading.c), and the weapons' displays',
    # rom:/weapons.dso (the program keeps a stub,
    # port/n64/src/n64_weapon_details_stub.c); no link-time optimisation, no small data
    # (-G0: a module reaches the program's data by address). Each module is
    # linked on its own with its one export
    module_sources = {"port/n64/src/n64_projectiles.c": "projectiles", "port/n64/game/n64_projectiles_game.c": "projectiles",
                      "port/n64/src/n64_projectiles_full.c": "projectiles_full", "port/n64/game/n64_bots.c": "bots",
                      "port/n64/game/n64_bots_objectives.c": "bots_objectives",
                       "port/n64/game/n64_screen_cheat.c": "screencheat", "port/n64/src/n64_screen_cheat_draw.c": "screencheat",
                       "port/n64/src/n64_menu.c": "menu", "port/n64/src/n64_menu_pages.c": "menu",
                       "port/n64/src/n64_title_stars.c": "titlestars",
                       "port/n64/src/n64_loading_draw.c": "loading", "port/n64/src/n64_weapon_details.c": "weapons",
                       "port/n64/src/n64_pack_card.c": "pack"}
    module_exports = {"projectiles": "n64_projectiles_entries",
                      "projectiles_full": "n64_projectiles_full_entries", "bots": "n64_bots_entries",
                      "bots_objectives": "n64_bots_entries",
                       "screencheat": "n64_screen_cheat_entries", "menu": "n64_menu_entries",
                       "titlestars": "n64_title_stars_entries", "loading": "n64_loading_entries",
                       "weapons": "n64_weapon_details_entries",
                       "pack": "n64_pack_entries"}

    # (and the zoomed views, rom:/hudzoom.dso: the program
    # keeps a stub, port/n64/game/n64_hud_zoom_stub.c)
    module_sources["port/n64/src/n64_hud_zoom.c"] = "hudzoom"
    module_exports["hudzoom"] = "n64_hud_zoom_entries"

    # (and the postgame carnage report's, rom:/report.dso, loaded as a game's
    # report shows: port/n64/game/n64_hud_game.c)
    module_sources["port/n64/game/n64_report.c"] = "report"
    module_exports["report"] = "n64_report_entries"

    # (and LIVE SCORE, rom:/score.dso, loaded in a game played to a score: the
    # program keeps a stub, port/n64/game/n64_live_score_stub.c; the campaign
    # and online cartridges have none)
    module_sources["port/n64/src/n64_live_score.c"] = module_sources["port/n64/game/n64_live_score_game.c"] = "score"
    module_exports["score"] = "n64_live_score_entries"

    # (and the panes of glass, rom:/glass.dso, loaded with a level that has
    # some: port/n64/src/n64_render.c glass_load; the campaign's converter does
    # not write its levels' glass yet, so that cartridge has no such module)
    for source in ("src/n64_glass.c", "src/n64_glass_pieces.c", "game/n64_glass_game.c"):
        module_sources[f"port/n64/{source}"] = "glass"
    module_exports["glass"] = "n64_glass_entries"

    def module_flags(cflags):
        flags = [f for f in cflags.split(" ") if f not in ("-flto", "-ffat-lto-objects") and not re.fullmatch(r"-G\d+", f)]
        # (the module compiled for size, -Os: its image is memory a map gives it while it plays; a function that runs
        # often may ask for -O2 itself)
        flags = ["-Os" if f == "-O2" else f for f in flags]
        return " ".join(flags + ["-G0", "-DN64_DSO"])

    def add(objects, obj_dir, source, cflags):
        name = posix(source).replace(os.sep, "/")
        extra = " ".join(flags for pattern, flags in source_flags.items()
                         if pattern == name or fnmatch.fnmatchcase(name, pattern))
        # (the version on the title page: in the menu's unit alone, so that
        # raising it rebuilds that unit and not the game)
        if name == "port/n64/src/n64_menu.c":
            extra = f"{extra} -DHALO64_VERSION='\"{VERSION}\"'"
        if extra:
            cflags = f"{cflags} {extra}"
        if name in module_sources:
            cflags = module_flags(cflags)
            obj_dir = obj_dir / "module" / module_sources[name]
        obj = obj_dir / Path(source).with_suffix(".o")
        objects.append(posix(obj))
        n.build(posix(obj), "cc", posix(source), implicit=[posix(semantics)],
                variables={"cflags": cflags})

    # the game's sin, pow and the rest (port/include/halo_math.h): the same
    # objects for every cartridge
    musl_objects = []
    musl = Path("port/third_party/musl-math")
    musl_cflags = " ".join([*GAME_ABI, "-O2", "-std=gnu11", "-w", f"-I{musl.as_posix()}/include",
                            f"-include {musl.as_posix()}/include/libm.h"])
    for source in sorted((musl / "src").glob("*.c")):
        add(musl_objects, BUILD_DIR / "obj", source, musl_cflags)

    # the cartridge's files (DragonFS): the converted maps, and the flags
    # port.json asks for (an "autotest" file drives the controllers by script)
    # the converters take ~800 MB each: three at a time (thirteen at once,
    # with the link, ran a 15 GB machine out of memory and froze it)
    n.pool("convert", 1 if sys.platform == "win32" or os.environ.get("N64_SERIAL_CONVERT") else 3)
    n.rule("convert_map",
           command="cd $root && export N64_INST=$n64inst INVADER_DEFINITIONS=$definitions && $python -m tools.n64.convert $in -o $map --filesystem $fsdir $convert_flags && $python -m tools.n64.compress_map $map --backup $map_backup",
           pool="convert",
           description="N64 MAP $out")
    n.rule("convert_ui", command="cd $root && export N64_INST=$n64inst INVADER_DEFINITIONS=$definitions && $python -m tools.n64.ui $in --filesystem $fsdir --emblem assets/gametype/screen-cheat.png $ui_flags",
           pool="convert",
           description="N64 MENU $out")
    n.rule("loading_image", command=LOADING_IMAGE_RULE,
           description="N64 LOADING $out")
    n.rule("convert_music", command="cd $root && export INVADER_DEFINITIONS=$definitions && $python -m tools.n64.music $in --filesystem $fsdir",
           pool="convert",
           description="N64 MUSIC $out")
    n.rule("sound_bank", command="cd $root && $python -m tools.n64.soundbank $variantdir $fsdir $maps",
           description="N64 SOUNDS $out")
    n.rule("touch", command="cd $root && mkdir -p $$(dirname $out) && : > $out", description="N64 FLAG $out")
    n.rule("mkdfs", command="cd $root && $python -m tools.n64.prune $fsdir $maps && $bin/mkdfs $out $fsdir > /dev/null && : $in $flags",
           description="N64 DFS $out")
    # Shared packing records the complete copied tree. Never mutate that owned
    # inventory afterward: default/campaign retain their historical pruning rule.
    n.rule("mkdfs_packed", command="cd $root && $bin/mkdfs $out $fsdir > /dev/null && : $in $flags",
           description="N64 PC DFS $out")
    # Packing is an independent, serialized PC-only step after raw assets exist.
    # Its helper must not invalidate the expensive per-map conversions.
    n.pool("pack", 1)
    # (first the files of maps an earlier build had: fx_pool.py takes no other maps' records)
    n.rule("fx_pool", command="cd $root && $python -m tools.n64.prune $source_fs $maps ui && $python -m tools.n64.fx_pool --filesystem $source_fs --output $packed_fs --maps $maps --stamp $stamp",
           pool="pack", description="N64 PC SHARED FX $packed_fs", restat=True)
    n.rule("paint_masks", command="cd $root && export INVADER_DEFINITIONS=$definitions && $python -m tools.n64.paint_masks --map $source_map --output $out", description="N64 PAINT $out")
    n.rule("decal_bank", command="cd $root && export INVADER_DEFINITIONS=$definitions && $python -m tools.n64.decal_bank --maps $sources --output $out $convert_flags", pool="convert", description="N64 DECALS $out")
    n.rule("pc_thumbnails", command="cd $root && export N64_INST=$n64inst INVADER_DEFINITIONS=$definitions && $python -m tools.n64.pc_thumbnails --bitmap $bitmap --output $outputdir", description="N64 PC MAP PICTURES")
    converter_tools = [posix(N64_INST / "bin" / (name + (".exe" if sys.platform == "win32" else ""))) for name in ("mksprite", "audioconv64", "mkasset")]
    tool_sources = sorted(posix(p) for p in Path("tools/n64").glob("*.py") if converter_source(p)) + [p8_palette]
    tool_sources += sorted(posix(p) for p in definitions.glob("*.json"))
    # (the program that makes the levels' far hills: level_horizon.py compiles it)
    tool_sources.append("tools/n64/level_horizon/horizon.c")

    def variant(variant_dir, extra_defines, maps, flags, rom, title, campaign, pc_expansion=False, compression=1,
                program_only=False, order=None):
        """one cartridge: the game compiled with its defines, its files, its
        ROM (program_only: the program alone, stripped and compressed, and its
        symbols; order: the cartridge whose function order it takes, else its
        own)"""
        if type(compression) is not int or not 0 <= compression <= 3:
            raise ValueError("rom_elf_compression must be an integer from 0 to 3")
        convert_flags = "--campaign" if campaign else ""
        if pc_expansion:
            convert_flags = "--pc-expansion --pc-maps " + q(pc_maps)
        def map_source(name):
            return pc_maps / f"{name}.map" if pc_expansion and name in PC_MAPS else Path(f"build/xbox/disc/maps/{name}.map")
        # (--release: every unit of the cartridge, the game's, the platform's and the modules', without the
        # test flags; its ROM without flag files, as the ROM Builder's ROMs are: rombuilder.py removes them)
        if args.release:
            if flags:
                print(f"--release: {rom or title} without its port.json flag files ({' '.join(flags)})")
                flags = []
            extra_defines = [*extra_defines, "N64_STRIP_TEST_FLAGS"]
        defines = base_defines + " " + " ".join(f"-D{d}" for d in extra_defines)
        game_cflags = " ".join([
            *GAME_ABI, game_opt, *lto, *GAME_FLAGS,
            f"-I{PORT_DIR.as_posix()}/include", "-Iport/linux/include", "-Iport/include",
            f"-include {PORT_DIR.as_posix()}/include/halo_n64_prefix.h",
            f"-include {q(semantics)}",
            defines, includes,
            f"-idirafter {XDK_INCLUDE.as_posix()}",
        ])
        obj_dir = variant_dir / "obj"
        objects = []
        game_objects = []
        for o in project["objects"]:
            name = o["name"].replace(os.sep, "/")
            if o["status"] == "MISSING" or not name.endswith(".c") or not Path(name).is_file():
                continue
            if name in exclude_sources or any(name.startswith(d) for d in exclude_dirs):
                continue
            add(objects, obj_dir, name, game_cflags)
            game_objects.append(name)
        for source in sorted((PORT_DIR / "game").glob("*.c")):
            # (the bots' modules: not on the campaign and online cartridges, where no game has bots)
            if source.name in {"n64_bots.c", "n64_bots_objectives.c"} and (campaign or "HALO_N64_ONLINE" in extra_defines):
                continue
            # (SCREEN CHEAT's module: not on the campaign cartridge, which has no game types)
            if source.name == "n64_screen_cheat.c" and campaign:
                continue
            # (the carnage report's module: not on the campaign and online cartridges, where no game comes to it)
            if source.name == "n64_report.c" and (campaign or "HALO_N64_ONLINE" in extra_defines):
                continue
            # (LIVE SCORE's module: not there, nor on the online cartridge, whose games' scores are the Link's)
            if source.name == "n64_live_score_game.c" and (campaign or "HALO_N64_ONLINE" in extra_defines):
                continue
            # (the glass's module: below)
            if source.name == "n64_glass_game.c" and campaign:
                continue
            extra_flags = " -std=gnu99" if source.name in {"n64_golden.c", "n64_modifiers.c", "n64_render_game.c"} else ""
            if source.name in {"n64_golden.c", "n64_modifiers.c"}:
                extra_flags += " -Werror=implicit-function-declaration -Werror=int-conversion"
            add(objects, obj_dir, source, game_cflags + extra_flags)
        for extra in port.get("extra_game_sources", []):
            add(objects, obj_dir, extra, game_cflags)

        # the XDK-facing half of the platform layer (port/n64/src/xdk_*.c) and
        # the host-independent Linux units compiled again: the game's ABI and
        # the SDK declarations, through platform.h
        xdk_cflags = " ".join([
            *GAME_ABI, game_opt, *lto,
            "-std=gnu11", "-w", "-DHALO_LINUX_PLATFORM_LAYER",
            f"-I{PORT_DIR.as_posix()}/src", f"-I{PORT_DIR.as_posix()}/include", "-Iport/linux/src",
            "-Iport/linux/include", "-Iport/include", "-Isource", "-Isource/cseries",
            f"-include {PORT_DIR.as_posix()}/include/halo_n64_prefix.h",
            f"-include {q(semantics)}",
            f"-idirafter {XDK_INCLUDE.as_posix()}",
            " ".join(f"-D{d}" for d in extra_defines),
        ])
        for source in sorted((PORT_DIR / "src").glob("xdk_*.c")):
            add(objects, obj_dir, source, xdk_cflags)
        for name in port.get("linux_platform_sources", []):
            add(objects, obj_dir, Path("port/linux/src") / name, xdk_cflags)

        # the libdragon-facing half (port/n64/src/n64_*.c)
        platform_cflags = " ".join([platform_opt, *[f for f in PLATFORM_FLAGS if f], f"-I{PORT_DIR.as_posix()}/src", f"-I{PORT_DIR.as_posix()}/include",
                                    q(f"-I{TINY3D}/src"), *(f"-D{d}" for d in extra_defines)])
        for source in sorted((PORT_DIR / "src").glob("n64_*.c")):
            # (SCREEN CHEAT's module and LIVE SCORE's: not where their other halves are not, above)
            if source.name == "n64_screen_cheat_draw.c" and campaign:
                continue
            # (the glass's module: the campaign's converter writes no glass yet)
            if source.name in ("n64_glass.c", "n64_glass_pieces.c") and campaign:
                continue
            if source.name == "n64_live_score.c" and (campaign or "HALO_N64_ONLINE" in extra_defines):
                continue
            # (the map packs' units: only in the program that takes them)
            if source.name in ("n64_pack.c", "n64_pack_card.c") and "HALO_N64_MAP_PACKS" not in extra_defines:
                continue
            add(objects, obj_dir, source, platform_cflags)
        objects += musl_objects

        variant_dir.mkdir(parents=True, exist_ok=True)
        # the modules: their objects out of the program
        module_objects = {m: [o for o in objects if f"/obj/module/{m}/" in o] for m in module_exports}
        objects = [o for o in objects if "/obj/module/" not in o]
        libdir = N64_INST / "mips64-elf" / "lib"
        modules = []
        for m, export in module_exports.items():
            if not module_objects[m]:
                continue
            module_elf = variant_dir / f"{m}.elf"
            module = variant_dir / f"{m}.dso"
            n.build(posix(module_elf), "dso_link", module_objects[m], implicit=[posix(libdir / "dso.ld")],
                    variables={"libdir": q(libdir), "export": export})
            n.build(posix(module), "dso", posix(module_elf), variables={"outdir": q(variant_dir)})
            modules.append(module)
        externs = variant_dir / "halo.externs"
        msym = variant_dir / "halo.msym"
        # (the program keeps every module's imports: one externs script from all of them)
        n.build(posix(externs), "dso_extern", [posix(module) for module in modules])
        # the object list, for tools/n64_link_check.py
        objlist = variant_dir / "objects.txt"
        objlist.write_text("\n".join(objects) + "\n", encoding="utf-8")
        elf = variant_dir / "halo.elf"
        libdir = N64_INST / "mips64-elf" / "lib"
        # (the places of the functions a frame runs, for the instruction cache: port/n64/order/<cartridge>.ld, made by
        # tools/n64/function_order.py; halo64.ld includes it from the cartridge's folder, there empty for a cartridge
        # that has none)
        order = PORT_DIR / "order" / f"{order or ('multiplayer' if variant_dir == BUILD_DIR else variant_dir.name)}.ld"
        order_copy = variant_dir / "function_order.ld"
        if order.is_file():
            n.build(posix(order_copy), "copy", posix(order))
        elif not order_copy.is_file() or order_copy.read_bytes():
            order_copy.write_bytes(b"")
        # (the linker script: the port's, port.json "linker_script", which lays the program out for the caches, or
        # libdragon's n64.ld)
        script = port.get("linker_script")
        link_dependencies = [posix(libdir / name) for name in ("libdragon.a", "libm.a", "libdragonsys.a", "libc.a", "crt0.o")]
        link_dependencies += [script or posix(libdir / "n64.ld"), posix(TINY3D / "build/libt3d.a"), "tools/n64_link_check.py",
                              posix(order_copy)]
        n.build(posix(elf), "link", objects, implicit=link_dependencies + [posix(externs)], variables={
            "libdir": q(libdir),
            "orderdir": q(variant_dir),
            "ldscript": q(script) if script else "n64.ld",
            "objlist": q(objlist),
            "ldlibs": " ".join(port.get("libraries", [])) + f" {q(TINY3D / 'build/libt3d.a')} -ldragon -lm -ldragonsys",
            # (four link-time jobs: each lto1 takes hundreds of MB, and sixteen
            # of them beside the map conversions froze a 15 GB machine)
            # (a section for each function: the order file places them one by one, and --gc-sections drops the unused ones)
            "ldflags": " ".join(port.get("ldflags", [])
                                + (["-flto=4", game_opt, small, "-ffunction-sections", *CODE_FLAGS] if lto else [])
                                + [f"-Wl,-T{q(externs)}"]),
        })
        n.build(posix(msym), "msym", posix(elf), implicit=[posix(externs)], variables={"externs": q(externs)})
        if program_only:
            products = [posix(variant_dir / "halo.elf.stripped"), posix(variant_dir / "halo.elf.sym")]
            n.build(products, "program", posix(elf),
                    implicit=[posix(N64_INST / "bin" / (name + (".exe" if sys.platform == "win32" else "")))
                              for name in ("n64sym", "mips64-elf-strip", "n64elfcompress")],
                    variables={"outdir": q(variant_dir), "rom_elf_compression": str(compression)})
            # (what a ROM made from this program needs, tools/n64/rombuilder.py: the program and its symbols,
            # the modules and the program's symbols for them, all from the same link)
            return products + [posix(module) for module in modules] + [posix(msym)], len(game_objects), len(objects)

        fsdir = variant_dir / "filesystem"
        fs_files = []
        # (the modules, rom:/<name>.dso)
        for module in modules:
            n.build(posix(fsdir / module.name), "copy", posix(module))
            fs_files.append(posix(fsdir / module.name))
        # (and the zoomed views' textures, beside their module, rom:/hudzoom.dso: assets/hudzoom, written by
        # tools/n64/hudzoom/hud_zoom_gen.py with port/n64/src/n64_hud_zoom_data.h)
        for texture_file in sorted(Path("assets/hudzoom").glob("*.bin")):
            n.build(posix(fsdir / "hudzoom" / texture_file.name), "copy", posix(texture_file))
            fs_files.append(posix(fsdir / "hudzoom" / texture_file.name))
        for name in maps:
            out_map = fsdir / "maps" / f"{name}.map"
            outputs = [posix(out_map), posix(fsdir / "levels" / f"{name}.lvl"), posix(fsdir / "maps" / f"{name}.anims"),
                       posix(variant_dir / "sound" / f"{name}.slist"), posix(fsdir / "fx" / f"{name}.fx"),
                       posix(fsdir / "levels" / f"{name}.sti")]
            if campaign:
                outputs.append(posix(fsdir / "levels" / f"{name}.enc"))
            else:
                outputs += [posix(fsdir / "levels" / f"{name}.tiles"), posix(fsdir / "levels" / f"{name}-low.lvl"),
                            posix(fsdir / "levels" / f"{name}-low.mdl"), posix(fsdir / "fx" / f"{name}.dyn"),
                            posix(fsdir / "maps" / f"{name}.ways")]
            sources = ["build/xbox/disc/maps/a30.map"] if not campaign else []
            # (the level's edits: tools/n64/campaign_editor.html)
            edits = Path("campaign_edits") / f"{name}.json"
            if campaign and edits.is_file():
                sources.append(posix(edits))
            if pc_expansion:
                # Both explicit donors can contribute tag dependencies. Track
                # aircraft donor changes just like the weapon/ground donor.
                sources += [posix(pc_maps / "timberland.map"),
                            posix(pc_maps / "deathisland.map")]
            # (the texture picker's choices of the levels' textures: level.py)
            choices = Path("tools/n64/texture_choices.json")
            if choices.is_file():
                sources.append(posix(choices))
            # (the level's sight tables: tools/n64/level_sight.py)
            sources += [posix(p) for p in sorted(Path("sight_tables").glob("*.vis")) if p.stem in (name, f"{name}-low")]
            n.build(outputs, "convert_map", posix(map_source(name)), implicit=tool_sources + converter_tools + sources,
                    variables={"fsdir": q(fsdir), "map": q(out_map),
                               "map_backup": q(variant_dir / "maps-uncompressed" / f"{name}.map"),
                               "convert_flags": convert_flags})
            fs_files.append(posix(out_map))
        # Variant-local material banks have explicit owned source maps.
        paint = fsdir / "paint/masks.i4"
        paint_source = pc_maps / "timberland.map" if pc_expansion else Path("build/xbox/disc/maps/a30.map")
        n.build(posix(paint), "paint_masks", posix(paint_source), implicit=tool_sources + ["assets/paintball/paint-splatter-original.png"],
                variables={"source_map": q(paint_source)})
        fs_files.append(posix(paint))
        decals = fsdir / "decals/materials.bank"
        decal_sources = [posix(map_source(name)) for name in maps]
        imports = ["build/xbox/disc/maps/a30.map"] if not campaign else []
        if pc_expansion:
            imports.append(posix(pc_maps / "timberland.map"))
        n.build(posix(decals), "decal_bank", decal_sources, implicit=tool_sources + imports,
                variables={"sources": " ".join(q(p) for p in decal_sources), "convert_flags": convert_flags})
        fs_files.append(posix(decals))
        # the maps' gameplay sounds in one bank (tools/n64/soundbank.py)
        bank = fsdir / "snd" / "sounds.bank"
        n.build([posix(bank)] + [posix(fsdir / "snd" / f"{name}.ofs") for name in maps], "sound_bank",
                [posix(variant_dir / "sound" / f"{name}.slist") for name in maps], implicit=["tools/n64/soundbank.py"],
                variables={"variantdir": q(variant_dir), "fsdir": q(fsdir), "maps": " ".join(maps)})
        fs_files.append(posix(bank))
        # the menu (port/n64/src/n64_menu.c): ui.map's scene, fonts and pictures
        ui_scene = fsdir / "ui" / "scene.bin"
        # (the carnage report's header: the cartridges that have its module)
        n.build([posix(ui_scene), posix(fsdir / "levels" / "ui.mdl"), posix(fsdir / "fonts" / "small.glyphs")], "convert_ui",
                "build/xbox/disc/maps/ui.map", implicit=tool_sources + converter_tools + ["assets/gametype/screen-cheat.png"],
                variables={"fsdir": q(fsdir), "ui_flags": "" if campaign or "HALO_N64_ONLINE" in extra_defines else "--carnage"})
        fs_files.append(posix(ui_scene))
        if pc_expansion:
            pictures = [posix(fsdir / "ui" / f"map{i}.sprite") for i in range(13, 19)]
            n.build(pictures, "pc_thumbnails", posix(args.pc_ui_bitmap), implicit=tool_sources + converter_tools + [posix(ui_scene)],
                    variables={"bitmap": q(args.pc_ui_bitmap), "outputdir": q(fsdir / "ui")})
            fs_files.extend(pictures)
        loading = loading_image_step(n, fsdir)
        if loading:
            fs_files.append(loading)
        # the main menu's music (tools/n64/music.py, port/n64/src/n64_sound.c)
        music = [posix(fsdir / "music" / f"title_{name}.wav64") for name in ("in", "loop0", "loop1", "loop2")]
        n.build(music, "convert_music", "build/xbox/disc/maps/ui.map", implicit=tool_sources,
                variables={"fsdir": q(fsdir)})
        fs_files.append(music[0])
        # the debug switches the cartridge carries (n64_debug_flag) are the files
        # at its root (everything else is in folders): the ones port.json does
        # not ask for are removed, so none lingers in a build (a list of known
        # switches missed the new ones)
        flag_names = [flag.split("=", 1)[0] for flag in flags]
        if fsdir.exists():
            for path in fsdir.iterdir():
                if path.is_file() and path.name not in flag_names:
                    path.unlink()
            # (what a folder used before HUD STYLE 64 went still has of it, which nothing reads)
            shutil.rmtree(fsdir / "hud64", ignore_errors=True)
            for path in (*fsdir.glob("hud/*-64.list"), *fsdir.glob("hud/*-64-wide.list")):
                path.unlink()
        for flag in flags:
            name, _, value = flag.partition("=")
            out_flag = fsdir / name
            if value:
                fsdir.mkdir(parents=True, exist_ok=True)
                if not out_flag.exists() or out_flag.read_text() != value + "\n":
                    out_flag.write_text(value + "\n")
            else:
                n.build(posix(out_flag), "touch")
            fs_files.append(posix(out_flag))
        dfs = variant_dir / "halo.dfs"
        dfsdir = fsdir
        dfs_files = fs_files
        if pc_expansion:
            # The raw conversion tree is pruned as the other cartridges'. The helper
            # then creates a distinct owned tree; DragonFS packing uses only that tree.
            dfsdir = variant_dir / "filesystem-packed"
            stamp = variant_dir / "filesystem-packed.fx-pool.stamp"
            manifest = variant_dir / "filesystem-packed.fx-pool.json"
            # The helper's durable sibling .owner.json is deliberately not a
            # Ninja output: `ninja -t clean` must leave ownership proof intact.
            raw_fx = [posix(fsdir / "fx" / f"{name}.fx") for name in maps]
            copies = [posix(dfsdir / Path(path).relative_to(fsdir)) for path in fs_files]
            packed_fx = [posix(dfsdir / "fx" / f"{name}.fx") for name in maps]
            dfs_files = list(dict.fromkeys([*copies, *packed_fx, posix(dfsdir / "fx/records.bank"),
                                            posix(stamp), posix(manifest)]))
            # Validate the dynamic copied asset tree on every invocation. On
            # identical bytes the helper preserves output mtimes, so restat
            # prevents an otherwise unnecessary DragonFS/ROM rebuild.
            validate = variant_dir / "fx-pool-validate"
            n.build(posix(validate), "phony")
            n.build(dfs_files, "fx_pool", list(dict.fromkeys([*fs_files, *raw_fx, posix(validate)])),
                    implicit=["tools/n64/fx_pool.py"],
                    variables={"source_fs": q(fsdir), "packed_fs": q(dfsdir),
                               "maps": " ".join(maps), "stamp": q(stamp)})
        n.build(posix(dfs), "mkdfs_packed" if pc_expansion else "mkdfs", dfs_files, variables={"fsdir": q(dfsdir), "flags": " ".join(flags),
                                                           "maps": " ".join(maps + ["ui"])})
        target = BUILD_DIR / rom
        n.build(posix(target), "z64", posix(elf), implicit=[posix(dfs), posix(msym)] + [posix(N64_INST / "bin" / (name + (".exe" if sys.platform == "win32" else ""))) for name in ("n64sym", "mips64-elf-strip", "n64elfcompress", "n64tool", "ed64romconfig")],
                variables={"extra": q(dfs), "msym": q(msym), "outdir": q(variant_dir), "title": title,
                           "rom_elf_compression": str(compression)})
        return target, len(game_objects), len(objects)

    targets = []
    main_rom, game_count, object_count = variant(BUILD_DIR, [], port.get("maps", []), port.get("flags", []),
                                                 "halo.z64", "HALO N64", False, compression=port.get("rom_elf_compression", 1),
                                                 program_only=args.programs_only)
    # (a cartridge's products: its ROM or, program_only, its program's files)
    def products(built):
        return built if isinstance(built, list) else [posix(built)]
    targets += products(main_rom)
    main_count = len(targets)
    # the campaign's cartridge (port.json "campaign"): its own build of the
    # game (HALO_N64_CAMPAIGN: the compact collision of tools/n64/
    # collision.py) and its levels converted as campaign maps
    campaign = port.get("campaign")
    if campaign:
        rom, _, _ = variant(BUILD_DIR / "campaign", campaign.get("defines", []), campaign.get("maps", []),
                            campaign.get("flags", []), campaign.get("rom", "halo-campaign.z64"),
                            campaign.get("title", "HALO N64 CAMPAIGN"), True, compression=campaign.get("rom_elf_compression", 1),
                            program_only=args.programs_only)
        targets += products(rom)
    n.build("campaign", "phony", targets[main_count:])
    # the online cartridge (port.json "online"): the multiplayer cartridge's
    # maps unless it names its own; not built by default
    online = port.get("online")
    if online:
        rom, _, _ = variant(BUILD_DIR / "online", online.get("defines", []), online.get("maps") or port.get("maps", []),
                            online.get("flags", []), online.get("rom", "halo-online.z64"),
                            online.get("title", "HALO 64 ONLINE"), False,
                            compression=online.get("rom_elf_compression", 1), program_only=args.programs_only)
        n.build("online", "phony", products(rom))
    # the Custom Edition cartridge's program (port.json "custom"): not built by
    # default; the ROM Builder makes its ROMs from the player's maps
    custom = port.get("custom")
    if custom:
        program, _, _ = variant(BUILD_DIR / "custom", custom.get("defines", []), [], [], custom.get("rom"),
                                custom.get("title"), False, compression=custom.get("rom_elf_compression", 1),
                                program_only=True)
        n.build("custom", "phony", program)
    # the program for maps on an SD card (port.json "map_packs"): not built by default; the ROM Builder makes its ROM and
    # the maps' files (tools/n64/map_pack.py) from the player's maps
    packs = port.get("map_packs")
    if packs:
        program, _, _ = variant(BUILD_DIR / "map-packs", packs.get("defines", []), [], [], packs.get("rom"),
                                packs.get("title"), False, compression=packs.get("rom_elf_compression", 1),
                                program_only=True, order=packs.get("function_order"))
        n.build("map-packs", "phony", program)
    # the PC maps' cartridge (port.json "pc_expansion"): with --pc-expansion and its maps, or (--programs-only) its
    # program alone, target pc-expansion, for the ROM Builder, which makes its ROMs from the player's maps
    if args.pc_expansion or args.programs_only:
        pc = port.get("pc_expansion")
        if not pc:
            parser.error("port.json has no pc_expansion configuration")
        rom, _, _ = variant(BUILD_DIR / "pc-expansion", pc.get("defines", []), pc.get("maps", []),
                            pc.get("flags", []), pc.get("rom", "halo-pc-expansion.z64"),
                            pc.get("title", "HALO 64 PC EXPANSION"), False, pc_rom,
                            pc.get("rom_elf_compression", 1), program_only=args.programs_only)
        if pc_rom:
            targets += products(rom)
        n.build("pc-expansion", "phony", products(rom))
    n.default([escape_path(posix(t)) for t in targets])
    out.close()
    print(f"wrote {BUILD_DIR / 'build.ninja'}: {game_count} game units, {object_count} objects a cartridge, "
          f"{'programs only' if args.programs_only else f'{len(targets)} cartridges'}")


if __name__ == "__main__":
    main()
