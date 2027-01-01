"""Halo 64's ROM builder for players: Halo's Xbox maps in, the cartridges
out, without the N64 toolchain.

The game's program comes ready-made (the payload: the prebuilt, compressed
ELF of each cartridge and its symbols -- code, no Halo data); the maps of
the player's own copy of Halo: Combat Evolved for Xbox, from its disc image
(tools/n64/xiso.py) or a folder of them, are converted here as
tools/n64_build.py's ninja build converts them (tools/n64/convert.py, ui.py,
music.py, soundbank.py, prune.py), and libdragon's mkdfs, n64tool and
ed64romconfig put each cartridge together. The Windows program
(rombuilder_gui.py, packaged by tools/n64/package_rombuilder.py) runs this;
so does a command line:

    python3 -m tools.n64.rombuilder <disc image or maps folder> -o <folder>
        [--multiplayer] [--campaign] [--online] [--jobs N] [--work <folder>] [--font <Halo.ttf>]

--online makes Halo 64 Online's cartridge (the multiplayer cartridge's
files, its own program) and, when the builder carries Halo 64 Link's kit
(the package's payload/online-kit, or N64_ONLINE_KIT from the repository:
halo64-link's link/sc64/make-kit.sh --template), the Halo64Online folder
beside it: the kit, the cartridge and the Xbox maps the Link plays, for a
PC with a SummerCart64.

    # the PC maps' cartridge (also requires Xbox data):
    python3 -m tools.n64.rombuilder <Xbox maps> -o <folder> --pc-expansion
        --pc-source <retail PC ISO or Maps folder> [--ce-tools <Invader's tools and ogg2wav>]

    # one ROM and a folder with a file for each map, for a flash cart's SD
    # card: the 13 Xbox maps, and Halo PC's six when --pc-source is given:
    python3 -m tools.n64.rombuilder <Xbox maps> -o <folder> --sd-maps
        [--pc-source <retail PC ISO or Maps folder> [--ce-tools <folder>]]
    # any of the ROMs also on an SD card, or (--sd-only) nowhere else:
        [--sd-card <the card's top folder> [--sd-rom-folder <on the card>]
        [--sd-maps-folder <on the card>] [--sd-only]]

    # a cartridge of Halo: Custom Edition maps (also requires Xbox data):
    python3 -m tools.n64.rombuilder <Xbox maps> -o <folder> --custom-edition
        <CE map or .zip of one>... [--ce-tools <Invader's tools and ogg2wav>]
        [--pc-source <retail PC ISO or Maps folder>: its shared bitmaps]

The Custom Edition maps are made Xbox maps first (tools/n64/ce_prepare.py,
with Invader's tools: tools/n64/invader_lite), then converted as the others
(convert.py --custom) for a cartridge whose program reads its maps' names
from the cartridge (maps/custom.list: port.json "custom").

Each conversion runs in a process of its own (the converters take ~800 MB
each): this program again, "--worker <module> <arguments>", its output in a
log file.
"""

import argparse
import contextlib
import ctypes
import filecmp
import gc
import itertools
import json
import os
import shutil
import subprocess
import sys
import threading
import tempfile
import struct
import time
from pathlib import Path

from . import toolpaths

REPO = Path(__file__).resolve().parent.parent.parent

# the cartridges (port/n64/port.json's: the multiplayer one's maps, the
# campaign's), the files a player's ROM is called
CARTRIDGE_NAMES = {"multiplayer": "Multiplayer", "campaign": "Campaign", "pc_expansion": "PC Expansion",
                   "custom": "Custom Edition", "sd_maps": "Maps on the SD card", "online": "Online"}
CARTRIDGES = {
    "multiplayer": {"rom": "halo-n64.z64", "elf": "multiplayer"},
    "campaign": {"rom": "halo-campaign.z64", "elf": "campaign"},
    "pc_expansion": {"rom": "halo-pc-expansion.z64", "elf": "pc-expansion"},
    "custom": {"rom": "halo-custom-edition.z64", "elf": "custom"},
    # (one ROM whose maps are files for a flash cart's SD card: map_pack.py)
    "sd_maps": {"rom": "halo-sd.z64", "elf": "map-packs"},
    # (Halo 64 Online: the multiplayer cartridge's files, its own program)
    "online": {"rom": "halo-online.z64", "elf": "online"},
}
# what a conversion costs, roughly (the progress bar's shares). The disc's copy
# is quick beside a map: the window reckons the time left from the shares done
# once they are a twentieth (rombuilder_gui.py clock_text), so it stays below.
# The PC maps' preparation took 3 minutes where one map took 7, and several maps
# are converted at a time
WEIGHTS = {"disc": 2, "map": 10, "campaign map": 60, "ce map": 20, "pc maps": 10, "compress": 1, "ui": 6, "music": 4,
           "sounds": 2, "pack": 2, "rom": 1, "online kit": 3}
# the folder of the maps' files, beside halo-sd.z64 and at the top of the SD
# card (n64_pack_card.c)
SD_FOLDER = "HALO64"
# Halo 64 Online's folder for a PC with a SummerCart64, beside the ROMs
ONLINE_FOLDER = "Halo64Online"
# the most Custom Edition maps a cartridge takes (n64_menu_store.c CUSTOM_MAP_LIMIT)
CUSTOM_MAP_LIMIT = 24
# a Custom Edition map's file at most (and so a .zip member's)
CE_MAP_BYTES = 1 << 30
# a converter's memory at most (three at a time took ~2.4 GB)
CONVERSION_BYTES = 900 << 20
# a Custom Edition map's preparation with the campaign maps staged: its
# largest process took 590 MiB at its peak (Yoyorast Island; pack 3's
# 580-581), while it read the largest Xbox map; about 8 % more
PREPARATION_BYTES = 640 << 20
MAX_ROM_BYTES = 64 << 20
# the work files of a cartridge beside its maps' copies: its file trees, its
# sounds, its packed files, the maps that are being converted (a build of all
# 13 maps had 172 MB there at its peak)
WORK_BYTES = 300 << 20
# the campaign's one map takes less (136 MB)
CAMPAIGN_WORK_BYTES = 200 << 20
# Halo 64 Link's kit and the folder of the maps' files, at most
KIT_BYTES = 60 << 20
SD_FILES_BYTES = 100 << 20
# a map made an Xbox map leaves its tags, its sounds and the new map, about this
# many times its own size (Halo PC's six: 372 MB from 100 MB)
PREPARED = 4
# a build's folder in the work folder: its name, and its mark, which is locked
# while the build runs
INPUTS = "inputs-"
INPUTS_MARK = "building.lock"
# in it: what the maps' conversions made and can use again, all cartridges' (kept.py)
KEPT = "kept"
# the folder of a builder without this mark (0.9.0 and before) is an old one when
# nothing in it changed for this long
UNMARKED_SECONDS = 2 * 86400
# the list of the files that the builder wrote into Halo 64 Online's folder
KIT_LIST = "kit-files.txt"
# (and the name of a copy that is not finished yet)
KIT_COPY = "kit-copy.tmp"
KIT_LIST_HEAD = "The ROM Builder wrote these files. The next build replaces or removes them, and no other file here."


class BuildError(Exception):
    pass


class TooLarge(BuildError):
    """a ROM over MAX_ROM_BYTES"""


class Cancelled(Exception):
    pass


def new_name(path):
    """an empty file with a name of its own beside this one: nobody else's
    file is written over or deleted"""
    with tempfile.NamedTemporaryFile(prefix=path.stem + "-", suffix=".tmp", dir=path.parent, delete=False) as reserved:
        return Path(reserved.name)


def replace_together(new, again="Close that program and build again.", still=lambda: None):
    """files that belong together get their names, all or none of them: new,
    {path: its finished copy}. One that cannot be replaced (open in another
    program) leaves every file as it was. still(): an error when this is
    another disk by now: then nothing is put back"""
    aside, placed = {}, []
    path = None
    try:
        for path in new:
            if path.exists():
                keep = new_name(path)
                try:
                    os.replace(path, keep)
                except BaseException:
                    still()
                    keep.unlink(missing_ok=True)
                    raise
                aside[path] = keep
            os.replace(new[path], path)
            placed.append(path)
    except BaseException as error:
        still()
        lost = []
        for back in dict.fromkeys((*placed, *aside)):
            try:
                if back in aside:
                    os.replace(aside[back], back)
                else:
                    back.unlink()
            except OSError:
                # (whole paths: a relative one says little in a window)
                now = [f"{back.absolute()} is of this build"] if back in placed else []
                lost.append(" and ".join(now + ([f"the earlier {back.name} is {aside[back].absolute()}"] if back in aside else [])))
        if not isinstance(error, OSError):
            raise
        state = "The earlier ROM and its files are as they were" if not lost else f"Not put back: {'; '.join(lost)}"
        raise BuildError(f"{path.name} cannot be replaced ({error.strerror or error}). It may be open in another program. "
                         f"{state}. {again}") from error
    still()
    for keep in aside.values():
        try:
            keep.unlink()
        except OSError:
            pass


# ---------- the work folder

def hold(path, wait=False):
    """this file, open and locked until it is closed or this process ends (also
    when it is killed). None when another process holds it, or when files cannot
    be locked here"""
    file = None
    try:
        file = open(path, "a+b")
        if os.name == "nt":
            import msvcrt
            file.seek(0)
            # (LK_LOCK waits for ten seconds)
            msvcrt.locking(file.fileno(), msvcrt.LK_LOCK if wait else msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(file, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
    except OSError:
        if file:
            file.close()
        return None
    return file


def cut_off(folder):
    """is this inputs-... folder a build's that was killed?"""
    if folder.is_symlink() or not folder.is_dir():
        return False
    if (folder / INPUTS_MARK).is_file():
        mark = hold(folder / INPUTS_MARK)
        if mark:
            mark.close()
        return mark is not None
    # (an older builder's has no mark: its receipts say that it is a build's. One
    # that was killed before it had a mark is empty)
    inside = [*folder.rglob("*")]
    changed = max(path.lstat().st_mtime for path in (folder, *inside))
    return (not inside or (folder.parent / "receipts" / folder.name).is_dir()) and time.time() - changed > UNMARKED_SECONDS


def left_behind(work):
    """the folders of builds that were killed"""
    found = []
    for folder in sorted(work.glob(INPUTS + "*")):
        with contextlib.suppress(OSError):
            if cut_off(folder):
                found.append(folder)
    return found


def left_bytes(work):
    """what the next build removes of them. 0 while another builder is there"""
    size = 0
    door = hold(work / "inputs.lock")
    if door:
        # (a folder can go while it is read)
        with contextlib.closing(door), contextlib.suppress(OSError):
            size = sum(path.lstat().st_size for folder in left_behind(work) for path in folder.rglob("*"))
    return size


def remove(folder):
    """a work folder with all in it (Windows leaves a file with the read-only
    mark, and the folder with it)"""
    for path in folder.rglob("*"):
        toolpaths.writable(path)
    shutil.rmtree(folder, ignore_errors=True)


@contextlib.contextmanager
def cleared(work, log):
    """the work folder without the folders of builds that were killed: nobody
    else removes them. One whose build still runs (another window, another
    command) stays. Inside this, no other builder clears the folder"""
    work.mkdir(parents=True, exist_ok=True)
    door = hold(work / "inputs.lock", wait=True)
    try:
        for folder in left_behind(work) if door else ():
            log(f"removing {folder.name}: the work files of an earlier build that was cut off")
            remove(folder)
        yield
    finally:
        if door:
            door.close()


def gigabytes(size):
    return f"{size / (1 << 30):.1f} GB"


def disk_of(folder):
    """(the disk's number, its free bytes) for a folder that may not be there yet"""
    folder = Path(folder).absolute()
    there = next((path for path in (folder, *folder.parents) if path.exists()), folder)
    return there.stat().st_dev, shutil.disk_usage(there).free


# ---------- are the packed files whole? mkdfs and n64tool do not look whether
# what they write arrives: on a full disk both report success and leave a file
# without its end. The list of the cartridge's files is at the end, so the game
# then finds none of them ("error opening file rom:/fonts/small.sprite")

def file_system_whole(path):
    """a file system as mkdfs writes it, to the end of its last part: the
    files' names (libdragon's dfsinternal.h: the first sector gives the size
    and the place of the list of files, the list the names' place, and each
    file's length of name and place in the names)"""
    size = path.stat().st_size
    with path.open("rb") as stream:
        head = stream.read(12)
        if len(head) < 12:
            return False
        length, _, place = struct.unpack(">3I", head)
        stream.seek(place)
        listing = stream.read(length)
    if length < 8 or len(listing) < length:
        return False
    count, names = struct.unpack_from(">2I", listing)
    if length != 8 + 16 * count:
        return False
    ends = [(word >> 20) + (word & 0xFFFFF) for _, word, _, _ in struct.iter_unpack(">4I", listing[8:])]
    return size >= names + max(ends, default=0)


def rom_holds(rom, parts):
    """are all of these files in the ROM, whole and in this order?"""
    data, place = rom.read_bytes(), 0
    for part in parts:
        content = Path(part).read_bytes()
        place = data.find(content, place)
        if place < 0:
            return False
        place += len(content)
    return True


def map_title(name):
    """an Xbox map of the PC maps' cartridge as players know it"""
    return {"beavercreek": "Battle Creek", "bloodgulch": "Blood Gulch", "hangemhigh": "Hang 'Em High"}.get(name, name.title())


# ---------- the payload: what the builder carries besides Python

def payload_root():
    """the packaged builder's payload folder, or None (running from the
    repository: the toolchain's tools, build/n64's ELFs)"""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "payload"
    folder = os.environ.get("HALO64_PAYLOAD")
    return Path(folder) if folder else None


def port_config():
    root = payload_root()
    path = root / "port.json" if root else REPO / "port" / "n64" / "port.json"
    return json.loads(path.read_text(encoding="utf-8"))


def elf_files(cartridge):
    """the cartridge's prebuilt program: (compressed stripped ELF, symbols)"""
    root = payload_root()
    if root:
        folder = root / "elf" / CARTRIDGES[cartridge]["elf"]
    else:
        folder = REPO / "build" / "n64" / ({"campaign": "campaign", "pc_expansion": "pc-expansion",
                                            "custom": "custom", "online": "online",
                                            "sd_maps": "map-packs"}.get(cartridge, ""))
    return folder / "halo.elf.stripped", folder / "halo.elf.sym"


# the modules a program may have beside it, each in the ROM's files as it is:
# the projectiles' tracers, trails and glows (rom:/projectiles.dso),
# PROJECTILES FULL's long contrails (rom:/projectiles_full.dso), the bots'
# (rom:/bots.dso; for games with objectives rom:/bots_objectives.dso),
# SCREEN CHEAT's (rom:/screencheat.dso), the main menu (rom:/menu.dso), the
# title's stars' (rom:/titlestars.dso) and the loading screen's
# (rom:/loading.dso)
MODULES = ("projectiles.dso", "projectiles_full.dso", "bots.dso", "bots_objectives.dso", "screencheat.dso",
           "menu.dso", "titlestars.dso", "loading.dso")

# (and the displays' on the player's own weapons)
MODULES += ("weapons.dso",)

# (and the zoomed views', and the map packs' reader of the SD card)
MODULES += ("hudzoom.dso", "pack.dso")

# (and the postgame carnage report's)
MODULES += ("report.dso",)

# (and LIVE SCORE's)
MODULES += ("score.dso",)

# (and the panes of glass')
MODULES += ("glass.dso",)

# a module's other files: they go with it from the online cartridge, whose files are the multiplayer one's
MODULE_FILES = {"report.dso": "ui/carnage*.sprite", "score.dso": "score/*.bin"}


def module_files(cartridge):
    """the modules built with the cartridge's own program (MODULES), and that
    program's symbols, which a module is linked against when it loads (the
    ROM's .msym, port/n64/src/n64_module.c): (modules, symbols), or None for
    a program built without them (it then draws no tracers)"""
    elf, _ = elf_files(cartridge)
    return check_module_files(elf.parent)


def check_module_files(folder):
    """the modules and the program's symbols for them beside a program:
    (modules, symbols) when the symbols and a module are there, None when
    neither is. One without the other is an error, and so is a .msym that is
    not from the link of the halo.elf beside it, where there is one (the
    build folder; the package is checked so): a module linked against another
    link's addresses would call into the wrong code"""
    modules = [folder / name for name in MODULES if (folder / name).is_file()]
    symbols = folder / "halo.msym"
    if not modules and not symbols.is_file():
        return None
    if not modules or not symbols.is_file():
        have, missing = (modules[0].name, symbols.name) if modules else (symbols.name, "a module")
        raise BuildError(f"{folder} has {have} but not {missing} (the modules and the program's symbols for "
                         "them go together): build the cartridge again")
    program = folder / "halo.elf"
    if program.is_file():
        wrong = msym_mismatch(symbols, program)
        if wrong:
            raise BuildError(f"{symbols} is not from the link of {program} ({wrong}): build the cartridge again")
    return modules, symbols


def msym_mismatch(msym, elf):
    """None if every symbol of a .msym (n64dso-msym: "MSYM", the table's
    size, its count; then each symbol's name offset, value and info, and the
    names) has that value in the ELF's symbol table; else what differs"""
    data = msym.read_bytes()
    if len(data) < 12 or data[:4] != b"MSYM":
        return "not a .msym file"
    size, count = struct.unpack_from(">II", data, 4)
    table = data[12:12 + size]
    if len(table) < size or 12 * count > size:
        return "the .msym file is cut short"
    symbols = elf_symbols(elf)
    for i in range(count):
        name_offset, value, _ = struct.unpack_from(">III", table, 12 * i)
        name = table[name_offset:table.find(b"\0", name_offset)].decode("ascii", "replace")
        if symbols.get(name) != value:
            program = f"0x{symbols[name]:08X}" if name in symbols else "no such symbol"
            return f"{name} at 0x{value:08X}, in the program {program}"
    return None


def elf_symbols(path):
    """a big-endian ELF file's defined global and weak symbols: {name: value}"""
    data = path.read_bytes()
    if data[:4] != b"\x7fELF" or data[5] != 2:
        raise BuildError(f"{path} is not a big-endian ELF file")
    wide = data[4] == 2
    if wide:
        offset, = struct.unpack_from(">Q", data, 0x28)
        entry_size, count = struct.unpack_from(">HH", data, 0x3A)
    else:
        offset, = struct.unpack_from(">I", data, 0x20)
        entry_size, count = struct.unpack_from(">HH", data, 0x2E)
    header = ">IIQQQQIIQQ" if wide else ">IIIIIIIIII"
    sections = [struct.unpack_from(header, data, offset + i * entry_size) for i in range(count)]
    found = {}
    for _, kind, _, _, start, size, link, _, _, step in sections:
        if kind != 2:  # (SHT_SYMTAB)
            continue
        strings = sections[link][4]
        for at in range(start, start + size, step):
            if wide:
                name, info, _, index, value, _ = struct.unpack_from(">IBBHQQ", data, at)
            else:
                name, value, _, info, _, index = struct.unpack_from(">IIIBBH", data, at)
            if index and info >> 4 in (1, 2):  # (defined; STB_GLOBAL or STB_WEAK)
                at_name = strings + name
                found[data[at_name:data.index(b"\0", at_name)].decode("ascii", "replace")] = value
    return found


def screen_cheat_emblem():
    """SCREEN CHEAT's game type picture (rom:/ui/gametype6.sprite): assets/gametype,
    written by tools/n64/screen_cheat_emblem.py; project-original art, no Halo data"""
    root = payload_root()
    return root / "art" / "gametype" / "screen-cheat.png" if root else REPO / "assets" / "gametype" / "screen-cheat.png"


def hud_zoom_textures():
    """the zoomed views' scopes and reticles (rom:/hudzoom/*.bin):
    assets/hudzoom, written by tools/n64/hudzoom/hud_zoom_gen.py;
    project-original art, no Halo data"""
    root = payload_root()
    return root / "art" / "hudzoom" if root else REPO / "assets" / "hudzoom"


def worker_environment(font=None):
    env = dict(os.environ)
    root = payload_root()
    if root:
        env["N64_TOOLS"] = str(root / "bin")
        env["INVADER_DEFINITIONS"] = str(root / "invader" / "src" / "tag" / "hek" / "definition")
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if font:
        env["HALO_FONT"] = str(font)
    return env


# libdragon's tools that a build runs (the package's bin folder)
TOOLS = ("mksprite", "audioconv64", "mkdfs", "n64tool", "ed64romconfig", "mkasset")


def tool(name):
    root = payload_root()
    if root:
        return str(root / "bin" / (name + ".exe" if sys.platform == "win32" else name))
    from .toolpaths import tool as toolchain_tool
    return toolchain_tool(name)


def ce_tools_folder():
    """the tools that make the PC maps and Custom Edition's Xbox maps
    (invader_tools.py): the package's, or (from the repository) N64_CE_TOOLS"""
    root = payload_root()
    if root:
        return root / "ce-tools"
    folder = os.environ.get("N64_CE_TOOLS")
    return Path(folder) if folder else None


def online_kit_folder():
    """Halo 64 Online's kit without the cartridge and the maps -- Halo 64
    Link, the SummerCart64 bridge, the launchers (halo64-link's
    link/sc64/make-kit.sh --template) -- or None: the package's, or (from
    the repository) N64_ONLINE_KIT"""
    root = payload_root()
    folder = root / "online-kit" if root else (Path(os.environ["N64_ONLINE_KIT"])
                                               if os.environ.get("N64_ONLINE_KIT") else None)
    return folder if folder and (folder / "play-sc64.bat").is_file() else None


def kit_list(folder):
    """the files that a build wrote into Halo 64 Online's folder, or None: it
    has no such list. (A name that leads out of the folder is not the builder's)"""
    try:
        lines = (folder / KIT_LIST).read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return None
    if lines[:1] != [KIT_LIST_HEAD]:
        return None
    return [line for line in lines[1:] if line and not set(line) & set("\\:") and not {"", ".", ".."} & set(line.split("/"))]


def kit_copy(folder, name, write):
    """a file of the kit: whole, or as it was before (a full disk, a kill)"""
    copy = folder / KIT_COPY
    try:
        write(copy)
        toolpaths.writable(copy)
        os.replace(copy, folder / name)
    finally:
        copy.unlink(missing_ok=True)


def write_kit_list(folder, names):
    text = "\n".join([KIT_LIST_HEAD, *sorted({*names, KIT_COPY})]) + "\n"
    kit_copy(folder, KIT_LIST, lambda copy: copy.write_text(text, encoding="utf-8"))


def in_kit(folder, name):
    """is this file's place really in the folder? Not where a link (or a file)
    stands for one of the folders between"""
    parent = (folder / name).parent
    return not os.path.lexists(parent) or parent.is_dir() and \
        parent.resolve() == folder.resolve() / parent.relative_to(folder)


def free_name(path):
    """a name beside this one that no file has: ui (2).map"""
    return next(other for number in itertools.count(2)
                if not os.path.lexists(other := path.with_name(f"{path.stem} ({number}){path.suffix}")))


def sight_tables():
    """convert.py's option for the package's sight tables (level_sight.py),
    where it has them; else none: the converter's own default"""
    root = payload_root()
    return ["--sight-tables", str(root / "sight_tables")] if root and (root / "sight_tables").is_dir() else []


def halo_font():
    """the fan-made Halo font for the menu logo's 64 (ui.py), if this PC has
    it installed (Windows' fonts folders) or as ~/n64/fonts/Halo.ttf"""
    places = [Path.home() / "n64" / "fonts" / "Halo.ttf"]
    windir = os.environ.get("WINDIR")
    if windir:
        places.append(Path(windir) / "Fonts" / "Halo.ttf")
    local = os.environ.get("LOCALAPPDATA")
    if local:
        places.append(Path(local) / "Microsoft" / "Windows" / "Fonts" / "Halo.ttf")
    return next((p for p in places if p.is_file()), None)


def free_memory():
    """physical memory free now (bytes), or None"""
    try:
        if sys.platform == "win32":
            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("available", ctypes.c_ulonglong), ("page_total", ctypes.c_ulonglong),
                            ("page_available", ctypes.c_ulonglong), ("virtual_total", ctypes.c_ulonglong),
                            ("virtual_available", ctypes.c_ulonglong), ("extended", ctypes.c_ulonglong)]
            status = Status()
            status.length = ctypes.sizeof(Status)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            return status.available
        return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (AttributeError, OSError, ValueError):
        return None


def default_jobs():
    cpus = os.cpu_count() or 2
    jobs = max(1, min(3, cpus // 2 or 1))
    memory = free_memory()
    if memory:
        jobs = max(1, min(jobs, int((memory - (1 << 30)) // CONVERSION_BYTES)))
    return jobs


# ---------- the maps

class MapSource:
    """Halo's Xbox maps: a disc image's (extracted as needed) or a folder's
    (the folder itself, or its maps folder)"""

    def __init__(self, path):
        self.path = Path(path)
        self.disc = None
        self.folder = None
        if self.path.is_file():
            from .xiso import XboxDisc
            self.disc = XboxDisc(self.path)
            self.names = sorted(Path(n).stem for n in self.disc.files
                                if n.startswith("maps/") and n.endswith(".map") and n.count("/") == 1)
        elif self.path.is_dir():
            for candidate in (self.path, self.path / "maps", self.path / "Maps"):
                if candidate.is_dir() and any(p.is_file() and p.suffix.lower() == ".map" for p in candidate.iterdir()):
                    self.folder = candidate
                    break
            if self.folder is None:
                raise BuildError(f"no Halo maps (.map files) in {self.path}")
            self.names = sorted(p.stem.lower() for p in self.folder.iterdir() if p.is_file() and p.suffix.lower() == ".map")
            if len(self.names) != len(set(self.names)):
                raise BuildError("ambiguous map names differing only in case")
        else:
            raise BuildError(f"{self.path} is neither a disc image nor a folder")

    def close(self):
        if self.disc:
            self.disc.close()

    def missing(self, names):
        return [n for n in names if n not in self.names]

    def size(self, name):
        if self.disc:
            return self.disc.files[f"maps/{name}.map"][1]
        return self.map_path(name).stat().st_size

    def map_path(self, name):
        if self.folder:
            for p in self.folder.iterdir():
                if p.is_file() and p.suffix.lower() == ".map" and p.stem.lower() == name:
                    return p
        raise KeyError(name)

    def provide(self, names, folder, progress=None):
        """the maps in one folder (copied from the disc, linked or copied
        from a folder elsewhere): the converter looks for a30.map beside
        the map it converts (Firefight's Covenant)"""
        folder.mkdir(parents=True, exist_ok=True)
        for name in names:
            target = folder / f"{name}.map"
            if self.disc:
                self.disc.extract(f"maps/{name}.map", target,
                                  (lambda done, total, n=name: progress(n, done, total)) if progress else None)
            else:
                shutil.copyfile(self.map_path(name), target)
        return folder

    def validate(self, names):
        """Reject PC/Custom Edition data in the Xbox input before converters run."""
        missing = self.missing(names)
        if missing:
            raise BuildError("missing Xbox maps: " + ", ".join(missing))
        for name in names:
            size = self.size(name)
            if self.disc:
                sector, _ = self.disc.files[f"maps/{name}.map"]
                self.disc.file.seek(self.disc.partition + sector * 2048)
                header = self.disc.file.read(2048)
            else:
                with self.map_path(name).open("rb") as stream:
                    header = stream.read(2048)
            if (len(header) != 2048 or header[:4] != b"daeh" or
                    struct.unpack_from("<I", header, 4)[0] != 5 or header[-4:] != b"toof"):
                raise BuildError(f"{name}.map is not a Halo Xbox version-5 cache file; choose Xbox data here")
            declared, _, tag_offset, tag_size = struct.unpack_from("<4I", header, 8)
            # Xbox files are compressed and 4096-byte padded; the length in
            # the cache header describes the decompressed stream.
            if (size < 2048 or not 2048 <= declared <= (2 << 30) or
                    tag_offset < 2048 or tag_size < 36 or tag_offset + tag_size > declared):
                raise BuildError(f"{name}.map has invalid Xbox tag-data bounds")
            actual_name = header[0x20:0x40].split(b"\0", 1)[0]
            if actual_name.lower() != name.encode("ascii"):
                raise BuildError(f"{name}.map identifies itself as another map")

    def describe(self):
        """a line on what was found: is it Halo for Xbox?"""
        kind = "disc image" if self.disc else "maps folder"
        return f"Halo: Combat Evolved (Xbox) {kind}, {len(self.names)} maps"


# ---------- the build

class RomBuilder:
    """builds the chosen cartridges into an output folder; log(text) and
    progress(fraction, step) report, cancel (a threading.Event) stops it"""

    def __init__(self, source, output, cartridges, work=None, jobs=None, font=None, log=print, progress=None,
                 cancel=None, pc_source=None, custom_maps=None, ce_tools=None, maps_folder=SD_FOLDER, to_card=False):
        self.source = MapSource(source)
        # where on the SD card the maps' files will be (the ROM looks there),
        # and whether they are copied there after this (sd_card.py): else the
        # player is told to
        self.maps_folder = maps_folder
        self.to_card = to_card
        # the Custom Edition cartridge's maps as chosen (.map files, .zip
        # files of them), the tools (the PC maps' too), and the maps once made Xbox maps
        # ({"name", "display", "source", "game types"}, in order)
        self.custom_inputs = [Path(p) for p in custom_maps or []]
        self.ce_tools = Path(ce_tools) if ce_tools else ce_tools_folder()
        self.custom = []
        self.custom_folder = None
        # (the campaign maps provide_maps() staged for ce_prepare.py beyond
        # the required ones)
        self.optional_maps = []
        self.pc_source = Path(pc_source) if pc_source is not None else None
        self.pc_maps = None
        self.pc_bitmap = None
        self.output = Path(output)
        self.cartridges = list(cartridges)
        self.work = Path(work) if work else default_work_folder()
        self.jobs = default_jobs() if jobs is None else jobs
        self.jobs_chosen = jobs is not None
        self.font = font or halo_font()
        self.log = log
        self.report = progress or (lambda fraction, step: None)
        self.cancel = cancel or threading.Event()
        self.config = port_config()
        self.done = 0
        self.total = 1
        self.processes = set()
        self.lock = threading.Lock()
        # (the title music, the same on every cartridge: converted once)
        self.music = None
        # the loading screen's image, once read from the game's program
        # (tools/n64/loading_image.py): its file's bytes, b"" without it
        self.loading_image = None
        # what the player should hear of when the build is done (Custom
        # Edition maps left out)
        self.notes = []
        # the multiplayer cartridge's packed files, once made (the online
        # cartridge's too), and the tree they were packed from
        self.multiplayer_dfs = None
        self.multiplayer_fs = None
        # {a ROM's name: the file with the new one}, where the earlier ROM could
        # not be replaced (put_in_place)
        self.beside = {}

    # (what each cartridge needs)
    def maps_for(self, cartridge):
        if cartridge == "custom":
            return [m["name"] for m in self.custom]
        if cartridge in ("campaign", "pc_expansion"):
            return list(self.config[cartridge]["maps"])
        if self.with_pc(cartridge):
            from .pc_input import PC_MAPS
            return [*self.config["maps"], *PC_MAPS]
        return list(self.config["maps"])

    def with_pc(self, cartridge):
        """has the cartridge Halo PC's maps? (sd_maps: when their data is given)"""
        return cartridge == "pc_expansion" or cartridge == "sd_maps" and self.pc_source is not None

    def needed_maps(self):
        """the Xbox maps this build reads"""
        from .pc_input import PC_MAPS
        from .pc_prepare import XBOX_HUD_SOURCE
        names = {"ui"}
        for cartridge in self.cartridges:
            # (the custom cartridge's: the multiplayer maps' tags stand in
            # for Custom Edition's shared ones, ce_prepare.py)
            names.update(self.config["maps"] if cartridge == "custom" else self.maps_for(cartridge))
            if self.with_pc(cartridge):
                # (its own of Halo PC's come from the PC data; the PC maps'
                # HUD images from the Xbox map pc_prepare.py names)
                names -= set(PC_MAPS)
                names.add(XBOX_HUD_SOURCE)
            if cartridge != "campaign":
                # (Firefight's Covenant come from a30, convert.py)
                names.add("a30")
        return sorted(names)

    def check(self):
        if not isinstance(self.jobs, int) or self.jobs < 1:
            raise BuildError("conversion jobs must be a positive integer")
        if not self.cartridges or any(c not in CARTRIDGES for c in self.cartridges):
            raise BuildError("choose at least one supported cartridge")
        # (now, not after the first maps or at the build's end)
        gone = [path for path in map(Path, map(tool, TOOLS)) if not path.is_file()]
        if gone:
            raise BuildError(f"the builder is missing {', '.join(path.name for path in gone)} (in {gone[0].parent}). " +
                             ("An antivirus program may have removed it: allow it there, or unpack the download again."
                              if payload_root() else "They are libdragon's tools: include them in N64_TOOLS."))
        if "sd_maps" in self.cartridges and "map_packs" not in self.config:
            raise BuildError("this builder cannot put the maps on an SD card")
        if any(self.with_pc(c) for c in self.cartridges):
            if not self.pc_source:
                raise BuildError("the PC Expansion cartridge also needs your Halo PC retail disc image or installed maps folder")
            if "pc_expansion" in self.cartridges and "pc_expansion" not in self.config:
                raise BuildError("this builder has no PC Expansion cartridge")
            from .invader_tools import find_tools
            from .pc_input import PCMapSource, PC_MAPS
            try:
                pc = PCMapSource(self.pc_source)
                try:
                    pc.validate([*PC_MAPS, "ui"])
                finally:
                    pc.close()
                find_tools(self.ce_tools, "the PC maps")
            except (ValueError, OSError) as error:
                raise BuildError(str(error)) from error
        if "custom" in self.cartridges:
            self.check_custom()
        missing = self.source.missing(self.needed_maps())
        if missing:
            raise BuildError("these maps are not in " + self.source.path.name + ": " + ", ".join(missing) +
                             " (Halo 64 needs Halo: Combat Evolved for the original Xbox)")
        self.source.validate(self.needed_maps())
        for cartridge in self.cartridges:
            for path in elf_files(cartridge):
                if not path.is_file():
                    raise BuildError(f"the builder is missing its {cartridge} program ({path.name})")
            module_files(cartridge)
        if "online" in self.cartridges and online_kit_folder():
            self.check_kit_folder()

    def needed_room(self):
        """about what the build writes, and when it is all there at its end:
        {what: bytes} in the work folder, the same in the folder for the ROMs"""
        def sizes(source, names):
            missing = source.missing(names)
            return sum(source.size(name) for name in names if name not in missing)

        work, output = {"Halo's maps": sizes(self.source, self.needed_maps())}, {}
        pictures = 0
        if self.pc_source:
            from .ce_prepare import PC_ORDER
            from .pc_input import PCMapSource, PC_MAPS
            # (data that cannot be read: the build says so)
            with contextlib.suppress(ValueError, OSError), contextlib.closing(PCMapSource(self.pc_source)) as pc:
                pictures = sizes(pc, ("bitmaps", *PC_ORDER))
                if any(self.with_pc(c) for c in self.cartridges):
                    # (prepare_pc: all of these copied, the maps made Xbox maps)
                    maps = sizes(pc, PC_MAPS)
                    work["Halo PC's maps"] = maps + sizes(pc, ("ui", "bitmaps", "sounds")) + PREPARED * maps
        for cartridge in self.cartridges:
            size, rom = CAMPAIGN_WORK_BYTES if cartridge == "campaign" else WORK_BYTES, MAX_ROM_BYTES
            if cartridge == "online":
                # (its files are the multiplayer cartridge's)
                size = MAX_ROM_BYTES if "multiplayer" in self.cartridges else size
                if online_kit_folder():
                    rom += MAX_ROM_BYTES + KIT_BYTES + sizes(self.source, ["ui", *self.config["maps"]])
            elif cartridge == "sd_maps":
                size, rom = size + SD_FILES_BYTES, rom + SD_FILES_BYTES
            elif cartridge == "custom":
                from .ce_prepare import XBOX_ORDER
                zipped = sum(m.file_size for path in self.custom_inputs if path.suffix.lower() == ".zip" for m in zip_maps(path))
                loose = sum(path.stat().st_size for path in self.custom_inputs if path.suffix.lower() != ".zip")
                # (prepare_custom: beside them the other Xbox maps, and Halo PC's pictures)
                size += zipped + PREPARED * (zipped + loose) + pictures + \
                    sizes(self.source, set(XBOX_ORDER) - set(self.needed_maps()))
            work[CARTRIDGE_NAMES[cartridge]] = size
            output[CARTRIDGES[cartridge]["rom"]] = rom
        return work, output

    def short_of_room(self):
        """a sentence for each disk that may be too full for this build, with
        what each cartridge takes, or "". The sizes are a guess: this stops no
        build"""
        work, output = self.needed_room()
        disk, free = disk_of(self.work)
        output_disk, output_free = disk_of(self.output)
        left = left_bytes(self.work)
        places = [(self.work, free + left, work)]
        if output_disk == disk:
            work["the finished ROMs"] = sum(output.values())
        else:
            places.append((self.output, output_free, output))
        lines = []
        for folder, free, parts in places:
            need = sum(parts.values())
            if free < need:
                each = ", ".join(f"{what} {gigabytes(size)}" for what, size in parts.items())
                lines.append(f"The disk may be too full: the build needs about {gigabytes(need)} in {folder} ({each}), and "
                             f"{gigabytes(free)} are free there.")
        return " ".join(lines)

    def check_custom(self):
        """the Custom Edition cartridge's maps and tools, before anything runs"""
        from .ce_prepare import CEPrepareError, read_ce_map
        from .invader_tools import ToolsError, find_tools
        if "custom" not in self.config:
            raise BuildError("this builder has no Custom Edition cartridge")
        if not self.custom_inputs:
            raise BuildError("the Custom Edition cartridge needs at least one Custom Edition map (.map or .zip)")
        try:
            find_tools(self.ce_tools, "the Custom Edition maps")
        except ToolsError as error:
            raise BuildError(str(error)) from error
        count = 0
        for path in self.custom_inputs:
            if not path.is_file():
                raise BuildError(f"{path} is not a file")
            if path.suffix.lower() == ".zip":
                count += len(zip_maps(path))
                continue
            try:
                read_ce_map(path)
            except CEPrepareError as error:
                raise BuildError(str(error)) from error
            count += 1
        if count > CUSTOM_MAP_LIMIT:
            raise BuildError(f"{count} Custom Edition maps: a cartridge takes {CUSTOM_MAP_LIMIT} at most")

    def step(self, weight, text):
        with self.lock:
            self.done += weight
            self.report(min(1.0, self.done / self.total), text)

    def run(self):
        try:
            with toolpaths.patient_files():
                return self._run()
        except (ValueError, OSError) as error:
            raise BuildError(self.with_advice(str(error), isinstance(error, PermissionError))) from error
        finally:
            self.source.close()

    def with_advice(self, error, refused):
        """an error's words, after what to do when Windows refused a file (the
        reason stays the last line: prepare_custom_again)"""
        if not refused or not toolpaths.WINDOWS:
            return error
        return ("Windows refused a file, which is named below. Another program, often a virus scanner, may have it open: "
                f"close that program and build again. If it is refused again, delete the builder's work folder, {self.work}: "
                f"the builder makes it again.\n\n{error}")

    def _run(self):
        started = time.time()
        self.check()
        # (the ROM is written there at the build's end: a folder that takes no
        # file, a protected one of Windows' say, is told before the conversions)
        self.try_folder(self.output, "choose another folder for the ROMs")
        for folder in (self.work, self.work / "logs", self.work / "receipts"):
            self.try_folder(folder, f"it is the builder's own. Delete {self.work} (another user of this computer, or a "
                                    "start as administrator, may have made it): the builder makes it again")
        self.total = 0
        for cartridge in self.cartridges:
            # (the online cartridge with the multiplayer one: their files once)
            if cartridge == "online" and "multiplayer" in self.cartridges:
                self.total += WEIGHTS["rom"]
                continue
            maps = self.maps_for(cartridge) if cartridge != "custom" else self.custom_inputs
            if cartridge == "custom":
                self.total += len(maps) * WEIGHTS["ce map"]
            self.total += len(maps) * (WEIGHTS["campaign map" if cartridge == "campaign" else "map"] + WEIGHTS["compress"])
            self.total += WEIGHTS["ui"] + WEIGHTS["music"] + WEIGHTS["sounds"] + WEIGHTS["pack"] + WEIGHTS["rom"]
        if any(self.with_pc(c) for c in self.cartridges):
            self.total += WEIGHTS["pc maps"]
        if "sd_maps" in self.cartridges:
            self.total += WEIGHTS["pack"]
        if "online" in self.cartridges:
            self.total += WEIGHTS["online kit"]
        if self.source.disc:
            self.total += WEIGHTS["disc"]
        self.log(f"{self.source.describe()}; {self.jobs} conversion(s) at a time; work folder {self.work}")
        if not self.font:
            self.log("(the Halo.ttf font is not installed. The build does not need it: only the 64 in the menu's logo is left out)")
        made = []
        # (before this build has a folder: where the system only imitates such a
        # lock, NFS, a second look at a file of one's own opens it. A disk that
        # does not tell its free space is no reason not to build)
        with contextlib.suppress(OSError, ValueError):
            short = self.short_of_room()
            if short:
                self.log(short)
        # Each run owns a new input stage; equal-size data from a previous disc
        # can never be reused. At its end only this generated folder is removed.
        with cleared(self.work, self.log):
            self.input_stage = Path(tempfile.mkdtemp(prefix=INPUTS, dir=self.work))
            mark = hold(self.input_stage / INPUTS_MARK)
        try:
            self.receipts = self.work / "receipts" / self.input_stage.name
            self.receipts.mkdir(parents=True)
            maps = self.provide_maps()
            if any(self.with_pc(c) for c in self.cartridges):
                self.prepare_pc(maps)
            if "custom" in self.cartridges:
                self.prepare_custom(maps)
            # (the multiplayer cartridge before the online one, whose files it shares)
            for cartridge in sorted(self.cartridges, key=lambda c: c == "online"):
                if cartridge == "online":
                    made.append(self.build_online(maps))
                else:
                    made.append(self.build(cartridge, maps))
            if "online" in self.cartridges:
                kit = self.write_online_kit(maps)
                if kit:
                    made.append(kit)
        finally:
            if mark:
                mark.close()
            remove(self.input_stage)
        self.report(1.0, "Done")
        self.log(f"done in {(time.time() - started) / 60:.1f} minutes: " + ", ".join(str(m) for m in made))
        return made

    @staticmethod
    def try_folder(folder, advice):
        """a folder that takes no file ends the build now, with what to do"""
        # (not by tempfile: before Python 3.13.6 it tries names there for ever)
        trial = folder / f".halo64-{os.getpid()}.tmp"
        try:
            folder.mkdir(parents=True, exist_ok=True)
            trial.write_bytes(b"")
        except OSError as error:
            raise BuildError(f"nothing can be written in {folder}: {advice} ({error})") from error
        # (whether it goes says nothing: a virus scanner may have it open)
        with contextlib.suppress(OSError):
            trial.unlink()

    def provide_maps(self):
        maps = self.input_stage / "xbox"
        names = self.needed_maps()
        def progress(name, done, size):
            self.check_cancel()
            self.report(min(1.0, self.done / self.total), f"Copying {name}.map")
        self.source.provide(names, maps, progress)
        if "custom" in self.cartridges:
            # (and the campaign maps the source has: ce_prepare.py looks in
            # them after the maps above for Custom Edition's shared tags
            # (XBOX_ORDER); without them the bitmaps only they have --
            # Hyrule Field's dense leafy trees, b30's -- were white stand-ins.
            # Each is optional: copied to a folder of its own, it joins the
            # others only once it passes the Xbox map check and its tag names
            # read; else it is left out, as if absent, and the log says why.
            # A cancel still stops)
            from .ce_prepare import XBOX_ORDER, xbox_tag_names
            optional = self.input_stage / "xbox-optional"
            for name in XBOX_ORDER:
                if name in names or self.source.missing([name]):
                    continue
                self.check_cancel()
                try:
                    self.source.validate([name])
                    self.source.provide([name], optional, progress)
                    xbox_tag_names(optional / f"{name}.map")
                    (optional / f"{name}.map").replace(maps / f"{name}.map")
                    self.optional_maps.append(name)
                except (BuildError, OSError, ValueError, KeyError, IndexError, struct.error) as error:
                    self.log(f"{name}.map not used for Custom Edition's shared tags: {error}")
                shutil.rmtree(optional, ignore_errors=True)
                # (the map just read, all of it decompressed, is held by
                # objects that refer to each other (an XboxMap and its tags),
                # so it stays in memory until a full garbage collection: the
                # 9 campaign maps kept 1,878 MiB. Collected here, the next
                # map is read without it)
                gc.collect()
        if self.source.disc:
            self.step(WEIGHTS["disc"], "Maps copied from the disc")
        return maps

    def prepare_pc(self, maps):
        """the PC maps made Xbox maps (pc_prepare.py), with the Xbox maps'
        HUD images in place of Halo PC's 2x ones"""
        from .pc_input import PCMapSource
        source = PCMapSource(self.pc_source)
        try:
            from .pc_input import PC_MAPS
            available = set(source.names())
            needed = [*PC_MAPS, "ui", *[name for name in ("bitmaps", "sounds") if name in available]]
            raw = source.provide(needed, self.input_stage / "pc-retail",
                                 lambda *_: self.check_cancel())
            (self.receipts / "pc-inputs.json").write_text(json.dumps(source.last_manifest, indent=2), encoding="utf-8")
        finally:
            source.close()
        destination = self.input_stage / "pc-preparation"
        self.run_worker("Making the PC maps Xbox maps (every sound is converted)", "pc_prepare",
                        [str(raw), "--work", str(destination), "--tools", str(self.ce_tools),
                         "--xbox-maps", str(maps)])
        result = json.loads((destination / "result.json").read_text(encoding="utf-8"))
        self.pc_maps = Path(result["maps"])
        self.pc_bitmap = Path(result["ui_bitmap"])
        # The worker must return generated paths inside this run's own stage.
        for path in (self.pc_maps, self.pc_bitmap):
            if not path.resolve().is_relative_to(destination.resolve()):
                raise BuildError("PC preparation returned a path outside its work folder")
        shutil.copy2(self.pc_maps.parent / "manifest.json", self.receipts / "pc-normalization.json")
        self.step(WEIGHTS["pc maps"], "The PC maps are Xbox maps")

    def stage_pc_bitmaps(self):
        """the retail Halo PC maps whose tags hold Custom Edition's shared
        bitmaps that no Xbox map has (ce_prepare.py's PC_ORDER) and
        bitmaps.map (their pixels), staged for ce_prepare.py (--pc-maps)
        when the PC data was given: the folder, else None -- those bitmaps
        then keep their stand-ins (most white), and the log says why. Each
        file is checked and copied on its own: one that fails is left out
        (the log says why), and the others serve. sounds.map is left out
        (Invader would hold it in memory too)"""
        if not self.pc_source:
            self.log("no Halo PC data given: Custom Edition's shared bitmaps that no Xbox map has keep their stand-ins "
                     "(most white)")
            return None
        from .ce_prepare import PC_ORDER
        from .pc_input import PCMapSource
        folder = self.input_stage / "pc-bitmaps"
        staged, left_out = [], []
        try:
            source = PCMapSource(self.pc_source)
            try:
                available = set(source.names())
                for name in ("bitmaps", *PC_ORDER):
                    if name not in available:
                        left_out.append(f"{name}.map: not there")
                        continue
                    try:
                        source.provide([name], folder, lambda *_: self.check_cancel())
                        staged.append(name)
                    except (ValueError, OSError) as error:
                        left_out.append(f"{name}.map: {error}")
            finally:
                source.close()
            if "bitmaps" not in staged or len(staged) == 1:
                raise ValueError("no usable bitmaps.map, or none of " + ", ".join(f"{name}.map" for name in PC_ORDER) +
                                 " (" + "; ".join(left_out) + ")")
            if left_out:
                self.log("the Halo PC data's files left out (" + "; ".join(left_out) + "): the Custom Edition maps' "
                         "shared bitmaps only those have keep their stand-ins (most white)")
        except (ValueError, OSError) as error:
            shutil.rmtree(folder, ignore_errors=True)
            self.log(f"the Halo PC data is not used for the Custom Edition maps ({error})")
            self.notes.append("The Halo PC data could not be used for the Custom Edition cartridge (the log has the "
                              "reason): its shared textures that no Xbox map has keep their stand-ins (most are white)")
            return None
        return folder

    def prepare_custom(self, maps):
        """the Custom Edition maps made Xbox maps (ce_prepare.py, a few at a
        time), in one folder with a30.map beside them (Firefight's Covenant,
        convert.py)"""
        from .ce_prepare import cartridge_name, read_ce_map
        pc_maps = self.stage_pc_bitmaps()
        pc_arguments = ["--pc-maps", str(pc_maps)] if pc_maps is not None else []
        inputs = []
        unpacked = self.input_stage / "ce-input"
        for path in self.custom_inputs:
            if path.suffix.lower() == ".zip":
                inputs += unzip_maps(path, unpacked)
            else:
                inputs.append(path)
        names, tasks, left_out = [], [], []
        for path in inputs:
            try:
                header_name = read_ce_map(path)[0]
            except ValueError as error:
                left_out.append(f"{path.name}: {error}")
                continue
            name = base = cartridge_name(header_name or path.stem)
            number = 2
            while name in names:
                name = f"{base[:20]}_{number}"
                number += 1
            names.append(name)
            work = self.input_stage / "ce-preparation" / name
            tasks.append((f"Making {path.name} an Xbox map", "ce_prepare",
                          [str(path), "--xbox-maps", str(maps), *pc_arguments, "--tools", str(self.ce_tools),
                           "--work", str(work),
                           "--name", name], WEIGHTS["ce map"]))
        jobs = self.jobs
        memory = free_memory() if self.optional_maps and not self.jobs_chosen else None
        if memory:
            # (the default count, sized for conversions, lowered to what
            # the preparations with the campaign maps take)
            jobs = max(1, min(jobs, int((memory - (1 << 30)) // PREPARATION_BYTES)))
            self.log(f"Custom Edition preparations: {jobs} at a time (with the campaign maps staged, about "
                     f"{PREPARATION_BYTES >> 20} MiB each)")
        failed = self.run_parallel(tasks, keep_going=True, jobs=jobs)
        if failed and self.optional_maps:
            first = {task[2][task[2].index("--name") + 1]: Path(task[2][0]).name for task, _ in failed}
            failed = self.prepare_custom_again(failed, maps)
            again = {task[2][task[2].index("--name") + 1] for task, _ in failed}
            for name, source in sorted(first.items()):
                if name not in again:
                    self.notes.append(f"{source} ({name}): made from the required Xbox maps alone, after a first "
                                      "preparation with the campaign maps failed (the log has the reason): the "
                                      "textures and sounds only the campaign maps have are white or silent on it")
        for (text, _, arguments, _), error in failed:
            names.remove(arguments[arguments.index("--name") + 1])
            reason = str(error).splitlines()
            reason = next((line.split("error: ", 1)[1] for line in reversed(reason) if "error: " in line), reason[0])
            left_out.append(f"{Path(arguments[0]).name}: {reason}")
        for note in left_out:
            self.log(f"left out: {note}")
            self.notes.append(f"Left out of the Custom Edition cartridge -- {note}")
        if not names:
            raise BuildError("none of the Custom Edition maps could be converted:\n" + "\n".join(left_out))
        self.custom_folder = self.input_stage / "custom-maps"
        self.custom_folder.mkdir(parents=True, exist_ok=True)
        for name in names:
            work = self.input_stage / "ce-preparation" / name
            result = json.loads((work / "result.json").read_text(encoding="utf-8"))
            made = Path(result["map"])
            if result["name"] != name or not made.resolve().is_relative_to(work.resolve()):
                raise BuildError(f"the Custom Edition conversion of {name} returned something unexpected")
            shutil.move(str(made), str(self.custom_folder / f"{name}.map"))
            self.custom.append({"name": name, "display": result["display"], "source": result["source"],
                                "game types": " ".join(result["game types"])})
            self.log(f"{result['source']}: on the cartridge as {result['display']} ({name})")
        shutil.copyfile(maps / "a30.map", self.custom_folder / "a30.map")

    def prepare_custom_again(self, failed, maps):
        """the Custom Edition maps whose preparation failed with the campaign
        maps staged, prepared again from the required maps alone (as before
        those were staged), each in a fresh work folder: the failures left.
        If those maps cannot be staged for it, nothing is retried"""
        self.check_cancel()
        required = self.input_stage / "xbox-required"
        try:
            required.mkdir(parents=True, exist_ok=True)
            for name in self.needed_maps():
                self.check_cancel()
                target = required / f"{name}.map"
                if not target.exists():
                    try:
                        os.link(maps / f"{name}.map", target)
                    except OSError:
                        shutil.copyfile(maps / f"{name}.map", target)
        except OSError as error:
            self.log(f"the failed Custom Edition maps are not prepared again from the required maps alone: {error}")
            shutil.rmtree(required, ignore_errors=True)
            return failed
        tasks = []
        for (text, module, arguments, weight), error in failed:
            arguments = list(arguments)
            arguments[arguments.index("--xbox-maps") + 1] = str(required)
            shutil.rmtree(arguments[arguments.index("--work") + 1], ignore_errors=True)
            reason = (str(error).splitlines() or [""])[-1]
            self.log(f"{Path(arguments[0]).name}: its preparation failed ({reason}); prepared again from the required "
                     "maps alone")
            tasks.append((text, module, arguments, weight))
        try:
            return self.run_parallel(tasks, keep_going=True)
        finally:
            shutil.rmtree(required, ignore_errors=True)

    def build_online(self, maps):
        """Halo 64 Online's cartridge: the multiplayer cartridge's files (made
        now if that cartridge isn't), with the online program -- and the
        modules built with that program (MODULES): the files packed again
        where they are not the multiplayer one's"""
        if self.multiplayer_dfs is None:
            return self.build("multiplayer", maps, rom_cartridge="online")
        dfs = self.multiplayer_dfs
        if self.add_modules(self.multiplayer_fs, "online"):
            dfs = self.multiplayer_dfs.with_name("halo-online.dfs")
            self.pack_files("Packing the files (online)", dfs, self.multiplayer_fs)
        return self.make_rom("online", dfs, "online")

    def add_modules(self, folder, cartridge):
        """the modules' files in a cartridge's tree, before it is packed: the
        modules of the cartridge's program (MODULES) and the zoomed views'
        textures. True if the tree's modules changed"""
        files = module_files(cartridge)
        modules = files[0] if files else []
        changed = False
        for name in MODULES:
            target = folder / name
            module = next((m for m in modules if m.name == name), None)
            if module is None:
                # (none with this program: none in its tree either, where another
                # cartridge's was put -- it would find no symbols to link against)
                for path in (target, *folder.glob(MODULE_FILES.get(name, name))):
                    if path.is_file():
                        path.unlink()
                        changed = True
                continue
            changed |= not target.is_file() or target.read_bytes() != module.read_bytes()
            # (copyfile: without the read-only mark that the package may have)
            shutil.copyfile(module, target)
            if name == "hudzoom.dso":
                (folder / "hudzoom").mkdir(exist_ok=True)
                for texture in sorted(hud_zoom_textures().glob("*.bin")):
                    shutil.copyfile(texture, folder / "hudzoom" / texture.name)
        return changed

    def kit_files(self, maps):
        """{name in Halo 64 Online's folder: the file it is a copy of}"""
        template, rom = online_kit_folder(), CARTRIDGES["online"]["rom"]
        return {**{path.relative_to(template).as_posix(): path for path in sorted(template.rglob("*")) if path.is_file()},
                **{f"maps/{name}.map": maps / f"{name}.map" for name in ["ui", *self.config["maps"]]},
                rom: self.beside.get(rom, self.output / rom)}

    def check_kit_folder(self):
        """can the kit's files be written? Said before the build, not after it"""
        folder = self.output / ONLINE_FOLDER
        for name in (*self.kit_files(self.work), KIT_LIST, KIT_COPY):
            path = folder / name
            if not in_kit(folder, name) or path.is_dir():
                raise BuildError(f"{path if path.is_dir() and in_kit(folder, name) else path.parent} is in the way of Halo 64 "
                                 "Online's files. Rename it and build again")
            if os.name == "nt" and path.is_file():
                try:
                    # (a program that runs refuses the first, a file open in a program the second)
                    path.open("r+b").close()
                    os.rename(path, path)
                except OSError as error:
                    raise BuildError(f"{path} cannot be replaced ({error.strerror}). Close Halo 64 Online and build again") from error

    def write_online_kit(self, maps):
        """(another build may write the same folder: one after the other)"""
        door = hold(self.work / "kit.lock", wait=True)
        try:
            return self.write_kit(maps)
        finally:
            if door:
                door.close()

    def write_kit(self, maps):
        """Halo 64 Online's folder for a PC with a SummerCart64, beside the
        ROMs: the kit (Halo 64 Link, the bridge, the launchers), the online
        cartridge, and the Xbox maps the Link plays -- the very ones the
        cartridge was made from (the Link names everything by their tags).
        Its README.txt is the player's guide. None when this builder carries
        no kit."""
        template = online_kit_folder()
        if template is None:
            self.notes.append("This builder carries no Halo 64 Link, so only the online cartridge was made: "
                              "Halo 64 Link is built from github.com/JackTulli/halo64-link (its link/README.md).")
            return None
        folder = self.output / ONLINE_FOLDER
        new = self.kit_files(maps)
        ours = {name.lower() for name in new}
        # (a kit from before the list: only the files with these names are its)
        listed = kit_list(folder)
        old = {name.lower() for name in listed} if listed is not None else ours
        folder.mkdir(parents=True, exist_ok=True)
        # (somebody else's file under a name that the kit needs now)
        if listed is not None:
            old.add(KIT_LIST)
        for name in (*new, KIT_LIST, KIT_COPY):
            if name.lower() not in old and os.path.lexists(folder / name):
                (folder / name).rename(free_name(folder / name))
        # (both kits' files until all is done: a build that is cut off here leaves none unnamed)
        write_kit_list(folder, {*new, *(listed or ())})
        for name in listed or ():
            path = folder / name
            if name.lower() not in ours and in_kit(folder, name) and (path.is_file() or path.is_symlink()):
                path.unlink()
                # (a folder that still holds others stays; asking Windows would be a refusal to wait for)
                with contextlib.suppress(OSError):
                    if not any(path.parent.iterdir()):
                        path.parent.rmdir()
        for name, source in new.items():
            self.check_cancel()
            target = folder / name
            if not target.is_symlink() and target.is_file() and filecmp.cmp(source, target, shallow=False):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            kit_copy(folder, name, lambda copy, source=source: shutil.copy2(source, copy))
        write_kit_list(folder, new)
        # (data: the kit's own logs)
        others = sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_symlink() or path.is_file())
        others = [name for name in others if name.lower() not in {*ours, KIT_LIST} and not name.startswith("data/")]
        if others:
            self.notes.append(f"{ONLINE_FOLDER} also holds {len(others)} file{'s' * (len(others) > 1)} that the builder did not write: "
                              f"{', '.join(others[:6])}{f' and {len(others) - 6} more' if len(others) > 6 else ''}. "
                              f"{'They stay' if len(others) > 1 else 'It stays'} there")
        self.step(WEIGHTS["online kit"], f"{ONLINE_FOLDER} folder written")
        self.log(f"{folder}: Halo 64 Online for a PC with a SummerCart64 (its README.txt says how to play)")
        return folder

    def build(self, cartridge, maps, rom_cartridge=None):
        """a cartridge's files, then its ROM (rom_cartridge: another
        cartridge's ROM of these files, the online one's)"""
        names = self.maps_for(cartridge)
        variant = self.input_stage / cartridge
        fsdir = variant / "filesystem"
        fsdir.mkdir(parents=True, exist_ok=True)
        # (the flags a developer's build may carry: files at the root)
        for path in fsdir.iterdir():
            if path.is_file():
                path.unlink()
        label = {"campaign": "the campaign", "pc_expansion": "PC Expansion", "sd_maps": "maps on the SD card",
                 "custom": "Custom Edition"}.get(cartridge, "multiplayer")
        weight = WEIGHTS["campaign map" if cartridge == "campaign" else "map"]
        # the maps, a few at a time
        tasks = []
        for name in names:
            source_maps = self.source_folder(cartridge, name, maps)
            arguments = [str(source_maps / f"{name}.map"), "-o", str(fsdir / "maps" / f"{name}.map"),
                         "--filesystem", str(fsdir), "--kept", str(self.input_stage / KEPT), *sight_tables()]
            if cartridge == "campaign":
                arguments.append("--campaign")
            elif cartridge == "custom":
                arguments.append("--custom")
            elif self.with_pc(cartridge):
                arguments += ["--pc-expansion", "--pc-maps", str(self.pc_maps)]
            tasks.append((f"Converting {name} ({label})", "convert", arguments, weight))
        self.run_parallel(tasks)
        if cartridge == "custom":
            # (the program's list of its maps: n64_menu_store.c)
            (fsdir / "maps" / "custom.list").write_text(
                "".join(f"{m['name']}|{m['display']}|{m['game types']}\n" for m in self.custom), encoding="utf-8",
                newline="\n")
        # the maps compressed (LZ4, as the ninja build's: compress_map.py), a few
        # at a time: uncompressed, the multiplayer cartridge was ~62 of the 64
        # MiB a cartridge may be, with no room for the maps' ambient sounds
        self.run_parallel([(f"Compressing {name} ({label})", "compress_map", [str(fsdir / "maps" / f"{name}.map")],
                            WEIGHTS["compress"]) for name in names])
        # (the carnage report's header: the cartridges with multiplayer games)
        carnage = [] if cartridge == "campaign" else ["--carnage"]
        self.run_worker(f"Converting the menu ({label})", "ui", [str(maps / "ui.map"), "--filesystem", str(fsdir),
                                                                 "--emblem", str(screen_cheat_emblem()), *carnage])
        if self.with_pc(cartridge):
            self.run_worker("Adding the PC map thumbnails", "pc_thumbnails",
                            ["--bitmap", str(self.pc_bitmap), "--output", str(fsdir / "ui")])
        self.step(WEIGHTS["ui"], f"Menu converted ({label})")
        if self.music:
            shutil.copytree(self.music, fsdir / "music", dirs_exist_ok=True)
        else:
            self.run_worker(f"Converting the title music ({label})", "music",
                            [str(maps / "ui.map"), "--filesystem", str(fsdir)])
            self.music = fsdir / "music"
        self.step(WEIGHTS["music"], f"Music converted ({label})")
        self.add_loading_image(fsdir)
        done = self.done
        while True:
            try:
                return self.pack(cartridge, names, maps, variant, label, rom_cartridge)
            except TooLarge as error:
                name = self.map_to_leave_out(cartridge, names)
                if name is None:
                    raise
                # (its files go when the tree is tidied: prune.py)
                names.remove(name)
                self.log(f"{error}: {name} left out, packing again")
                self.notes.append(f"{CARTRIDGES[cartridge]['rom']} has {len(names)} maps: {map_title(name)} did not fit in "
                                  "a cartridge's 64 MB")
                with self.lock:
                    self.done = done

    def map_to_leave_out(self, cartridge, names):
        """the map a ROM over 64 MB goes without: the PC maps' cartridge, the
        last of the Xbox maps (port.json's order), but the last one left
        (Firefight is only on those); else none"""
        xbox = [name for name in names if name in self.config["maps"]] if cartridge == "pc_expansion" else []
        return xbox[-1] if len(xbox) > 1 else None

    def pack(self, cartridge, names, maps, variant, label, rom_cartridge=None):
        """what a cartridge's maps share, for these of them (the sounds, the
        decals, the files no map uses removed), its file system and its ROM"""
        fsdir = variant / "filesystem"
        self.run_worker(f"Packing the sounds ({label})", "soundbank", [str(variant), str(fsdir), *names])
        self.step(WEIGHTS["sounds"], f"Sounds packed ({label})")
        # Derive decal pixels from the selected legal maps; the paint mask's
        # outline is project-original art, packaged separately from Halo data.
        paint_map = self.pc_maps / "timberland.map" if self.with_pc(cartridge) else maps / "a30.map"
        root = payload_root()
        paint_art = root / "art" / "paint-splatter-original.png" if root else REPO / "assets" / "paintball" / "paint-splatter-original.png"
        self.run_worker(f"Preparing paint ({label})", "paint_masks",
                        ["--map", str(paint_map), "--output", str(fsdir / "paint" / "masks.i4"), "--art", str(paint_art)])
        decal_maps = [str(self.source_folder(cartridge, n, maps) / f"{n}.map") for n in names]
        decal_args = ["--maps", *decal_maps, "--output", str(fsdir / "decals" / "materials.bank")]
        if self.with_pc(cartridge):
            decal_args += ["--pc-expansion", "--pc-maps", str(self.pc_maps)]
        elif cartridge == "campaign":
            decal_args += ["--campaign"]
        self.run_worker(f"Preparing impact decals ({label})", "decal_bank", decal_args)
        # the cartridge's file system
        self.run_worker(f"Tidying the files ({label})", "prune", [str(fsdir), *names, "ui"])
        packed_fs = fsdir
        if self.with_pc(cartridge):
            # (a new folder for each choice of maps: fx_pool.py takes no other tree's)
            packed_fs = variant / f"packed-filesystem-{len(names)}"
            self.run_worker("Sharing exact PC effect records", "fx_pool",
                            ["--filesystem", str(fsdir), "--output", str(packed_fs), "--maps", *names])
            manifest = packed_fs.with_name(packed_fs.name + ".fx-pool.json")
            shutil.copy2(manifest, self.receipts / "pc-fx-pool.json")
        if cartridge == "sd_maps":
            sd = variant / "sd"
            self.run_worker(f"Making the maps' files ({label})", "map_pack",
                            [str(packed_fs), str(sd), "--mkdfs", tool("mkdfs"),
                             *(["--folder", self.maps_folder] if self.maps_folder != SD_FOLDER else [])])
            packed_fs = sd / "fs"
            self.step(WEIGHTS["pack"], f"The maps' files made ({label})")
        # The pooled tree is already final; do not prune or modify it here
        # (only the modules' files are added: the program's modules and the
        # zoomed views' textures, which no effect record names).
        self.add_modules(packed_fs, rom_cartridge or cartridge)
        dfs = variant / "halo.dfs"
        self.pack_files(f"Packing the files ({label})", dfs, packed_fs)
        self.step(WEIGHTS["pack"], f"Files packed ({label})")
        if cartridge == "multiplayer":
            self.multiplayer_dfs = dfs
            self.multiplayer_fs = packed_fs
        if cartridge == "sd_maps":
            return self.make_sd_rom(variant / "sd" / SD_FOLDER, dfs, label)
        return self.make_rom(rom_cartridge or cartridge, dfs, "online" if rom_cartridge == "online" else label)

    def make_sd_rom(self, made, dfs, label):
        """the ROM and beside it the maps' files. They get their names when
        all of them and the ROM are there, all or none: after a build that
        failed or was cancelled the earlier ROM still has its own files. A
        map's file that this ROM has not stays, and the player reads its
        name: another ROM may play it"""
        from .sd_card import is_ours
        folder = self.output / SD_FOLDER
        folder.mkdir(exist_ok=True)
        files = sorted(made.glob("*.h64"))
        copies = {}
        try:
            for f in files:
                self.check_cancel()
                copy = copies[folder / f.name] = new_name(folder / f.name)
                shutil.copy(f, copy)
                if not filecmp.cmp(f, copy, shallow=False):
                    raise self.cut_short(copy, f.name)
            rom = self.make_rom("sd_maps", dfs, label, lambda file, name: replace_together({**copies, name: file}))
        finally:
            for copy in copies.values():
                copy.unlink(missing_ok=True)
        size = sum(f.stat().st_size for f in files)
        self.log(f"{folder}: {len(files)} maps, {size / (1 << 20):.1f} MB")
        if not self.to_card:
            place = "goes to the top of the card, not into another folder" if self.maps_folder == SD_FOLDER else \
                f"is the card's folder {self.maps_folder or '(its top)'}"
            self.notes.append(f"Copy {CARTRIDGES['sd_maps']['rom']} and the folder {SD_FOLDER} to the SD card together; {SD_FOLDER} "
                              f"{place}. Copy both again after each new build. It was tried on a SummerCart64 only")
        # (the build is finished: a file that cannot be read does not stop it)
        with contextlib.suppress(OSError):
            others = [p.stem for p in sorted(folder.glob("*.h64")) if p not in copies and is_ours(p)]
            if others:
                self.notes.append(f"{SD_FOLDER} also holds {len(others)} map{'s' * (len(others) > 1)} that this ROM does not use: "
                                  f"{', '.join(others)}. Another Halo 64 ROM may use {'them' if len(others) > 1 else 'it'}")
        return rom

    def add_loading_image(self, fsdir):
        """the loading screen's image (rom:/ui/loading.bin), from the game's
        program on the disc, or in the folder of maps (default.xbe); without
        it (none, not readable, no image in it: one line says which) the
        cartridge shows the menu's loading screen while a map loads, and the
        build goes on"""
        from . import loading_image
        if self.loading_image is None:
            levels, missing = loading_image.image_from(self.source.path)
            self.loading_image = loading_image.convert(levels) if levels is not None else b""
            if missing:
                self.log(f"({missing}: the menu's loading screen is shown while a map loads)")
        target = fsdir / "ui" / "loading.bin"
        if self.loading_image:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(self.loading_image)
        elif target.is_file():
            target.unlink()

    def pack_files(self, text, dfs, folder):
        """a folder of files as the cartridge's file system (mkdfs)"""
        self.run_tool(text, [tool("mkdfs"), str(dfs), str(folder)])
        if not file_system_whole(dfs):
            raise self.cut_short(dfs, dfs.name)

    def cut_short(self, made, name):
        """the error for a file without its end"""
        free = shutil.disk_usage(made.parent).free
        return BuildError(f"{name} is not complete ({made.stat().st_size / (1 << 20):.1f} MB were written): the disk is "
                          f"probably full. {free / (1 << 20):.0f} MB are free for {made.parent}. Make room there and "
                          "build again.")

    def put_in_place(self, made, rom):
        """the finished ROM gets its name, or one beside it: Windows does not
        replace a ROM that an emulator has open, and the work of a whole build
        would be lost. The path that it has now"""
        try:
            os.replace(made, rom)
            return rom
        except PermissionError as error:
            # (not an open ROM: another system, a folder that takes nothing, or the new file is held)
            if not toolpaths.WINDOWS or not rom.is_file():
                raise
            path = free_name(rom)
            try:
                os.replace(made, path)
            except OSError:
                raise error from None
        self.beside[rom.name] = path
        self.notes.append(f"{rom.name} could not be replaced, so it is still the old ROM. Probably another program, such as an emulator, "
                          f"has it open. The new ROM is {path.name}, in the same folder. To have it under the usual name, close that "
                          f"program, delete {rom.name} and rename {path.name}. Do this before you copy the ROM to an SD card")
        # (and now: a later cartridge's error leaves the notes unread)
        self.log(f"{rom.name} could not be replaced: the new ROM is {path.name}")
        return path

    def not_for_card(self):
        """why nothing of this build is copied to a card: the copy takes the
        ROMs by their names, and those of self.beside are old ones"""
        return (f"The ROMs are finished, but nothing was copied to the SD card: the copy would take the old {' and '.join(self.beside)}. "
                "First give each new ROM its usual name.")

    def make_rom(self, cartridge, dfs, label, publish=None):
        """the ROM: the cartridge's program, its symbols, the program's symbols
        for its modules, the files; publish(its finished
        file, its name) puts it in its place (else put_in_place)"""
        config = self.config.get("map_packs" if cartridge == "sd_maps" else cartridge, self.config)
        elf, symbols = elf_files(cartridge)
        files = module_files(cartridge)
        extra = [str(files[1])] if files else []
        rom = self.output / CARTRIDGES[cartridge]["rom"]
        # Reserve a unique owned temporary file so rejection/cleanup cannot
        # remove another build's file or the previously published ROM.
        with tempfile.NamedTemporaryFile(prefix=rom.stem + "-", suffix=".tmp", dir=self.output, delete=False) as reserved:
            temporary = Path(reserved.name)
        title = config.get("title", "HALO N64")
        try:
            self.run_tool(f"Making the ROM ({label})", [tool("n64tool"), "--toc", "--title", title, "--output",
                                                       str(temporary), "--align", "256", str(elf), str(symbols), *extra,
                                                       str(dfs)])
            if not rom_holds(temporary, [elf, symbols, *extra, dfs]):
                raise self.cut_short(temporary, rom.name)
            self.run_tool(f"Making the ROM ({label})", [tool("ed64romconfig"), "--expansionpak", "required", "--savetype",
                                                       "eeprom4k", "--regionfree", str(temporary)])
            size = temporary.stat().st_size
            if size > MAX_ROM_BYTES:
                raise TooLarge(f"{rom.name} would be {size / (1 << 20):.2f} MiB; maximum ROM size is 64 MiB")
            if publish:
                publish(temporary, rom)
            else:
                rom = self.put_in_place(temporary, rom)
        finally:
            temporary.unlink(missing_ok=True)
        self.step(WEIGHTS["rom"], f"{rom.name} made")
        self.log(f"{rom}: {rom.stat().st_size / (1 << 20):.1f} MB")
        return rom

    def source_folder(self, cartridge, name, maps):
        """the folder a cartridge's map is converted from"""
        if cartridge == "custom":
            return self.custom_folder
        if self.with_pc(cartridge) and name not in self.config["maps"]:
            return self.pc_maps
        return maps

    # ---------- processes

    def check_cancel(self):
        if self.cancel.is_set():
            raise Cancelled()

    def worker_command(self, module, arguments, log_path):
        if getattr(sys, "frozen", False):
            command = [sys.executable]
        else:
            command = [sys.executable, "-m", "tools.n64.rombuilder"]
        return command + ["--worker", module, "--log", str(log_path), *arguments]

    def start(self, command, capture):
        """a process (no console window); its output piped back, or not
        (a worker writes its own log)"""
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        cwd = None if getattr(sys, "frozen", False) else str(REPO)
        try:
            process = subprocess.Popen(command, cwd=cwd, env=worker_environment(self.font),
                                       stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                                       stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=flags)
        except OSError as error:
            # (Windows' own words do not say which program)
            raise BuildError(f"{command[0]} did not start: {error}") from error
        with self.lock:
            self.processes.add(process)
        return process

    def wait(self, process):
        while True:
            try:
                code = process.wait(timeout=0.25)
                break
            except subprocess.TimeoutExpired:
                if self.cancel.is_set():
                    self.stop_all()
        with self.lock:
            self.processes.discard(process)
        self.check_cancel()
        return code

    def stop_all(self):
        with self.lock:
            processes = list(self.processes)
        for process in processes:
            try:
                if sys.platform == "win32" and process.poll() is None:
                    # A converter can own an Invader/FFmpeg child. Stop that
                    # process tree rather than leaving a writer behind.
                    taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
                    subprocess.run([str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
                if process.poll() is None:
                    process.kill()
            except OSError:
                pass

    def run_worker(self, text, module, arguments):
        self.check_cancel()
        self.report(min(1.0, self.done / self.total), text)
        logs = self.work / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        log_path = logs / f"{module}-{abs(hash(tuple(arguments))) % 100000}.log"
        process = self.start(self.worker_command(module, arguments, log_path), capture=False)
        code = self.wait(process)
        text_out = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
        for line in text_out.splitlines():
            if line.strip():
                self.log(line)
        if code != 0:
            tail = "\n".join(text_out.splitlines()[-12:])
            raise BuildError(self.with_advice(f"{text} failed (code {code}):\n{tail}", "PermissionError" in tail))

    def run_parallel(self, tasks, keep_going=False, jobs=None):
        """the tasks, a few at a time (jobs, else self.jobs); the first error
        stops them and is raised, or (keep_going) each task's error is kept
        and the rest go on: [(task, error)] returned"""
        errors = []
        queue = list(tasks)
        lock = threading.Lock()

        def runner():
            while True:
                with lock:
                    if not queue or (errors and not keep_going) or self.cancel.is_set():
                        return
                    task = queue.pop(0)
                text, module, arguments, weight = task
                try:
                    self.run_worker(text, module, arguments)
                    self.step(weight, text.replace("Converting", "Converted"))
                except Cancelled:
                    return
                except BuildError as error:
                    with lock:
                        errors.append((task, error))
                    if keep_going:
                        self.step(weight, text)
                except Exception as error:  # noqa: BLE001 (reported; the queue stops)
                    with lock:
                        errors.append((task, error))

        threads = [threading.Thread(target=runner, daemon=True) for _ in range(min(jobs or self.jobs, len(tasks)))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.check_cancel()
        if errors and not keep_going:
            raise errors[0][1]
        return errors

    def run_tool(self, text, command):
        self.check_cancel()
        self.report(min(1.0, self.done / self.total), text)
        process = self.start(command, capture=True)
        while True:
            try:
                output, _ = process.communicate(timeout=0.25)
                break
            except subprocess.TimeoutExpired:
                if self.cancel.is_set():
                    self.stop_all()
        code = self.wait(process)
        if code != 0:
            raise BuildError(f"{text} failed: {Path(command[0]).name} said:\n" +
                             output.decode("utf-8", "replace")[-1500:])


# ---------- Custom Edition maps in .zip files (as maps sites give them)

def zip_maps(path):
    """the .map members of a .zip (the player's download: read as data,
    names checked, sizes bounded)"""
    import zipfile
    try:
        with zipfile.ZipFile(path) as archive:
            members = [m for m in archive.infolist() if not m.is_dir() and m.filename.lower().endswith(".map")]
    except (zipfile.BadZipFile, OSError) as error:
        raise BuildError(f"{path.name} is not a readable .zip file") from error
    if not members:
        raise BuildError(f"{path.name} has no Halo map (.map) in it")
    for member in members:
        if member.file_size > CE_MAP_BYTES:
            raise BuildError(f"{path.name}: {member.filename} is too big for a Halo map")
    return members


def unzip_maps(path, folder):
    """a .zip's maps written to a folder of their own (the file name alone,
    never the member's path), their paths"""
    import zipfile
    out = []
    target = folder / f"{len(list(folder.iterdir())) if folder.is_dir() else 0}"
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path) as archive:
        for member in zip_maps(path):
            name = "".join(c for c in Path(member.filename.replace("\\", "/")).name if c.isalnum() or c in " ._-")
            name = name.strip(" .") or "map.map"
            destination = target / name
            if destination.exists():
                destination = target / f"{len(out)}-{name}"
            written = 0
            with archive.open(member) as source, destination.open("wb") as stream:
                for block in iter(lambda: source.read(1 << 20), b""):
                    written += len(block)
                    if written > CE_MAP_BYTES:
                        raise BuildError(f"{path.name}: {member.filename} is too big for a Halo map")
                    stream.write(block)
            out.append(destination)
    return out


def default_work_folder():
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "Halo64RomBuilder" / "work"
    return Path.home() / ".cache" / "halo64-rombuilder"


# ---------- a worker: one converter, its output in a log file

def run_worker(arguments):
    module, log_path, rest = arguments[0], None, arguments[1:]
    if rest[:1] == ["--log"]:
        log_path, rest = rest[1], rest[2:]
    if log_path:
        log = open(log_path, "w", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log
    # (the payload's tools and tag definitions, before the converters read
    # where they are)
    for key, value in worker_environment().items():
        os.environ.setdefault(key, value)
    import importlib
    import traceback
    allowed = {"convert", "ui", "music", "soundbank", "prune", "pc_prepare", "pc_thumbnails", "paint_masks", "decal_bank",
               "compress_map", "fx_pool", "ce_prepare", "map_pack"}
    if module not in allowed:
        print(f"no such converter: {module}")
        return 2
    try:
        with toolpaths.patient_files():
            if module == "compress_map":
                if len(rest) != 1:
                    print("compress_map worker expects exactly one generated map path")
                    return 2
                # Keep the existing Ninja CLI/helper unchanged: it is a global
                # converter dependency. The installer only needs this function.
                from .compress_map import compress
                compress(Path(rest[0]))
                return 0
            target = importlib.import_module(f"tools.n64.{module}")
            sys.argv = [f"tools.n64.{module}", *rest]
            result = target.main()
            return result if isinstance(result, int) else 0
    except SystemExit as exit:
        return exit.code if isinstance(exit.code, int) else 1
    except BaseException:  # noqa: BLE001 (the worker's own report)
        traceback.print_exc()
        return 1
    finally:
        sys.stdout.flush()


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        sys.exit(run_worker(sys.argv[2:]))
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path, help="Halo's Xbox disc image, or its maps folder")
    parser.add_argument("-o", "--output", type=Path, help="the folder for the ROMs (needed without --sd-only)")
    parser.add_argument("--multiplayer", action="store_true")
    parser.add_argument("--campaign", action="store_true")
    parser.add_argument("--online", action="store_true", help="Halo 64 Online's cartridge (halo-online.z64)")
    parser.add_argument("--pc-expansion", action="store_true",
                        help="a cartridge of Halo PC's six maps and as many of the Xbox maps as fit beside them")
    parser.add_argument("--sd-maps", action="store_true",
                        help="one ROM (halo-sd.z64) and the folder HALO64 with a file for each map, for a flash cart's SD "
                        "card: the 13 Xbox maps, and Halo PC's six with --pc-source (tried on a SummerCart64 only)")
    parser.add_argument("--pc-source", type=Path, help="your PC retail ISO or installed maps folder (the PC Expansion cartridge; "
                        "--sd-maps; the Custom Edition cartridge's shared bitmaps that no Xbox map has)")
    parser.add_argument("--custom-edition", type=Path, nargs="+", metavar="MAP",
                        help="a cartridge of these Halo Custom Edition maps (.map, or .zip files of them)")
    parser.add_argument("--ce-tools", type=Path,
                        help="Invader's tools and ogg2wav for the PC maps and the Custom Edition maps (default: the "
                        "package's, or N64_CE_TOOLS)")
    parser.add_argument("--jobs", type=int)
    parser.add_argument("--work", type=Path)
    parser.add_argument("--font", type=Path)
    from . import sd_card
    sd_card.add_options(parser)
    parser.add_argument("--copied-later", action="store_true", help=argparse.SUPPRESS)  # (rombuilder_unix.py copies)
    args = parser.parse_args()
    cartridges = [c for c in ("multiplayer", "campaign", "pc_expansion", "sd_maps", "online") if getattr(args, c)]
    if args.custom_edition:
        cartridges.append("custom")
    cartridges = cartridges or ["multiplayer", "campaign"]
    sd_card.check_options(parser, args, cartridges)

    def progress(fraction, step):
        print(f"[{fraction * 100:5.1f}%] {step}", flush=True)

    try:
        card = sd_card.InTerminal(args, cartridges, args.work)
        with card.kept_or_gone():
            builder = RomBuilder(args.source, card.output, cartridges, work=args.work, jobs=args.jobs, font=args.font,
                       pc_source=args.pc_source, custom_maps=args.custom_edition,
                       ce_tools=args.ce_tools, log=lambda text: print("   ", text, flush=True), progress=progress,
                       maps_folder=card.maps_folder, to_card=bool(args.sd_card) or args.copied_later)
            builder.run()
        for note in builder.notes:
            print(f"note: {note}", file=sys.stderr)
        if builder.beside and args.sd_card:
            raise BuildError(f"{builder.not_for_card()} {card.later()}")
        card.copy()
    except BuildError as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    # (as the module that sd_card.py takes its errors from)
    from tools.n64.rombuilder import main as run
    run()
