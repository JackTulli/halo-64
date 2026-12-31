"""The ROM Builder's SD card: the finished ROMs and the maps' files copied to
it, and the maps' files of earlier builds that are there checked, replaced
and, after a question, deleted. The window (rombuilder_gui.py) and the command
lines (rombuilder.py, rombuilder_unix.py) use it after a build; by itself it
copies or mends without one:

    python3 -m tools.n64.sd_card <folder with the ROMs> <the card's top folder>
        [--rom-folder <folder on the card>]

Rules:

- Nothing on the card is in the way of an accident: each file is written under
  a name of its own beside the old one, read back and compared; when all of
  them are there they get their names, all or none (replace_together). Until
  then the card is as it was, and a card taken out too early keeps its earlier
  ROM and files (and some files *.tmp, which the next look finds).
- A map's file that is there, good and the same is not written again.
- A map's file that a ROM on the card may read is neither replaced nor deleted
  while that ROM stays (Card.holder): a new build's files then get a folder of
  their own, HALO64-2, and its ROM looks there (Card.make_way).
- Ours is only what its first bytes say: a map's file, a ROM of this program's,
  or an unfinished copy under a name as this program gives it (that one can be
  empty). Another file with a map's or a ROM's name is not replaced and not
  deleted: a sentence names it.
- Deleted is only what is ours, what the player was shown and said yes to, and
  what is still the same. A folder goes only if that made it empty.

What this promises: after any order of the player's own actions in the window or
the command line, a card pulled out or full at any moment, or a build stopped at
any moment, no file that is not ours is lost, and no ROM loses a map without a
sentence. Not more than one fresh look directly before each change: another
program, or the player in the Finder or Explorer, can change the same folder in
the seconds between that look and the change.
"""

import argparse
import contextlib
import dataclasses
import errno
import itertools
import json
import mmap
import os
import plistlib
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from pathlib import Path, PurePosixPath

from .map_pack import BLOCK, CRCS, FOLDER, FOLDER_LENGTH, FRONT, HEADER, MOST_BLOCKS, VERSION, read_base
from .pc_input import PC_MAPS
from .rombuilder import (CARTRIDGES, MAX_ROM_BYTES, SD_FOLDER, BuildError, Cancelled, default_work_folder, new_name,
                         port_config, replace_together)

SD_ROM = CARTRIDGES["sd_maps"]["rom"]
MAGIC = b"H64PACK1"
# what a map's file is
GOOD, OTHER, DAMAGED, UNFINISHED, RENAMED = "good", "of another version", "damaged", "left over from a copy", "renamed"
# the file systems that the game reads (FatFs), as the systems call them
READABLE = {"FAT", "FAT12", "FAT16", "FAT32", "EXFAT", "MSDOS", "VFAT"}
PIECE = 1 << 20
# a file takes whole clusters on a card: this much more at most, for each
CLUSTER = 256 << 10
# about a map's file, before it is made (the 19 maps': 2 to 6 MB)
MAP_ROOM = 4 << 20
# the systems' own folders, with deleted files at most: no flash cart plays a
# ROM from there
SYSTEMS_OWN = {"System Volume Information", "$RECYCLE.BIN", ".Trashes", ".Spotlight-V100", ".fseventsd", ".TemporaryItems",
               ".DocumentRevisions-V100"}
LINUX_TRASH = re.compile(r"\.Trash-\d+")
# (a whole disk chosen for a card has no end of files)
LOOK_SECONDS = 60


class CardError(BuildError):
    """what the player reads"""


def known_maps(roms=()):
    """the maps that a file without a readable header is known by: this
    version's, and those of the ROMs on the card"""
    return {*port_config()["maps"], *PC_MAPS, *(m for rom in roms for m in rom.keys or ())}


# ---------- a map's file

@dataclasses.dataclass
class Found:
    """a file of this game's in a folder of maps' files"""
    path: Path
    size: int
    changed: int
    state: str
    map: str = None
    key: str = None
    header: bytes = b""
    # can a ROM read it, or could one if it had its own name? (of another version: it may)
    usable: bool = False

    @property
    def foreign(self):
        """a map's name, but not our first bytes: a player's own, or damaged"""
        return self.named and self.header[:8] != MAGIC

    @property
    def named(self):
        """has it the name under which the game reads it?"""
        return self.map is not None and self.path.name.lower() == f"{self.map}.h64"

    def proper(self):
        """an unfinished copy's place once it is finished (new_name)"""
        return proper(self.path, ".h64" if self.map else ".z64")


def proper(copy, suffix):
    return copy.with_name(copy.stem[:-9] + suffix)


def own_name(name):
    """(the map, is it the name of an unfinished copy) of a name as this
    program gives a map's file (new_name's for a copy), or (None, False)"""
    match = re.fullmatch(r"(.+?)(\.h64|-[a-z0-9_]{8}\.tmp)", name.lower())
    return (match[1], match[2] != ".h64") if match else (None, False)


def read_pack(path, maps, whole=True, step=lambda count: None):
    """what a file is (Found), or None: not this game's. Its header says which
    map it is of; a file without one is ours only by the name of one of these
    maps. whole: all of it is read and summed as the game does it, not the
    header alone; step(bytes)"""
    with open(path, "rb") as f:
        status = os.fstat(f.fileno())
        name, unfinished = own_name(path.name)
        header = f.read(HEADER)
        found = Found(path, status.st_size, status.st_mtime_ns, DAMAGED, name, header=header)
        if header[:8] != MAGIC:
            # (an unfinished copy has these bytes first, or none yet)
            found.state = UNFINISHED if unfinished else DAMAGED
            return found if name in maps and not (unfinished and header) else None
        if len(header) == HEADER:
            version, file_bytes, blocks, _, crcs_crc, folder, key = struct.unpack_from(">5I32s32s", header, 8)
            if version != VERSION:
                found.state = OTHER
            elif zlib.crc32(header[:-4]) == struct.unpack_from(">I", header, HEADER - 4)[0]:
                found.key = key.rstrip(b"\0").decode("latin-1")
                good = 0 < blocks <= MOST_BLOCKS and file_bytes == FRONT + blocks * BLOCK == status.st_size
                if good and whole:
                    good = sums_right(f, blocks, crcs_crc, step)
                found.state = GOOD if good else DAMAGED
                # (the game takes a map's file under its own name alone)
                if folder.rstrip(b"\0").decode("latin-1").lower() != name:
                    found.state = DAMAGED if name in maps else RENAMED
        found.usable = found.state in (GOOD, OTHER)
        if unfinished:
            found.state = UNFINISHED
        elif not found.key and name not in maps:
            # (a name of the player's own: its header does not say which map)
            found.state = RENAMED
        return found


def sums_right(f, blocks, crcs_crc, step):
    front = f.read(FRONT - HEADER)
    crcs = front[CRCS - HEADER:CRCS - HEADER + 4 * blocks]
    if len(front) != FRONT - HEADER or zlib.crc32(crcs) != crcs_crc:
        return False
    for crc, in struct.iter_unpack(">I", crcs):
        data = f.read(BLOCK)
        step(len(data))
        if len(data) != BLOCK or zlib.crc32(data) != crc:
            return False
    return True


# ---------- the ROM whose maps are files

@dataclasses.dataclass
class SdRom:
    path: Path
    # where it looks for its maps' files, and {map: the key of its file} ({}: its
    # list has no names). None: it could not be read
    folder: str = None
    keys: dict = None

    def place(self):
        """its path, or the one that it had before a copy's name"""
        return proper(self.path, ".z64") if self.path.suffix.lower() == ".tmp" else self.path

    def may_read(self, f, card):
        """can it play the map from this file, or perhaps? It looks in its folder
        and in HALO64 (n64_pack_card.c), and takes a file with its own key only.
        A ROM that could not be read: perhaps, wherever the file is"""
        return self.keys is None or (not self.keys or f.map in self.keys and f.key in (None, self.keys[f.map])) and \
            any(same_folder(f.path.parent, card.at(folder)) for folder in (FOLDER, self.folder))


def turned(data, size):
    """the bytes of a ROM's file in their right order: a .z64 has them so, a .v64
    turned round in twos, a .n64 in fours"""
    return data if size == 1 else b"".join(data[i:i + size][::-1] for i in range(0, len(data), size))


def byte_order(head):
    """turned()'s size for a ROM with these first bytes, or None: it is no ROM"""
    return next((size for size in (1, 2, 4) if turned(head[:4], size) == b"\x80\x37\x12\x40"), None)


def our_title(head):
    """the title in a ROM's first bytes when it is one of this program's, in
    any order, else b"\""""
    title = turned(head[:64], byte_order(head) or 1)[32:52]
    return title.rstrip(b"\0 ") if byte_order(head) and title.startswith((b"HALO 64", b"HALO N64")) else b""


def is_ours(path):
    """may a file be replaced by its new one? A map's file or a ROM of this
    program's, by its first bytes"""
    if path.is_symlink() or not path.is_file():
        return False
    with open(path, "rb") as f:
        head = f.read(64)
    return bool(head[:8] == MAGIC if path.suffix == ".h64" else our_title(head))


def sd_rom(path):
    """the ROM with its list of files (maps/pack.base), or None: another ROM.
    (The first such ROMs had PC Expansion's title, and a list without names)"""
    with open(path, "rb") as f:
        head = f.read(64)
        if not our_title(head):
            return None

        def bytes_at(at, size):
            first = at & ~3
            f.seek(first)
            return turned(f.read((at + size + 3 & ~3) - first), byte_order(head))[at - first:at - first + size]

        try:
            text = rom_file(bytes_at, "maps/pack.base").decode("ascii")
        except (ValueError, struct.error, IndexError):
            title = port_config().get("map_packs", {}).get("title", "HALO 64 SD").encode()
            return SdRom(path) if our_title(head) == title else None
        return SdRom(path, *read_base(text))


def rom_file(bytes_at, name):
    """a file of a ROM's file system (n64tool's list of the ROM's parts, then
    libdragon's dfsinternal.h); bytes_at(place, size): the ROM's bytes"""
    head = bytes_at(0, FRONT)
    place = next((i for i in range(0, len(head) - 16, 16) if head[i:i + 4] == b"TOC0"), None)
    if place is None:
        raise ValueError("no list of parts")
    each, count = struct.unpack_from(">2H", head, place + 12)
    parts = [struct.unpack_from(f">2I{each - 8}s", head, place + 16 + i * each) for i in range(count)]
    start = next((offset for offset, _, part in parts if part.rstrip(b"\0").endswith(b".dfs")), None)
    if start is None:
        raise ValueError("no file system")

    def read(at, size):
        data = bytes_at(start + at, size)
        if len(data) != size:
            raise ValueError("cut short")
        return data

    length, _, table = struct.unpack(">3I", read(0, 12))
    if not 8 < length < 1 << 21:
        raise ValueError("no list of files")
    listing = read(table, length)
    _, paths = struct.unpack_from(">2I", listing)
    for _, word, at, size in struct.iter_unpack(">4I", listing[8:]):
        if word >> 20 == len(name) + 1 and read(paths + (word & 0xFFFFF), len(name)) == name.encode():
            return read(at, size)
    raise ValueError(f"no {name}")


def rom_copy(path):
    """an unfinished copy of one of this program's ROMs (new_name's name, the
    ROM's own title or not a byte yet), or None"""
    match = re.fullmatch(r"(.+)-[a-z0-9_]{8}\.tmp", path.name.lower())
    if not match or f"{match[1]}.z64" not in {c["rom"] for c in CARTRIDGES.values()}:
        return None
    with open(path, "rb") as f:
        status, head = os.fstat(f.fileno()), f.read(HEADER)
    if head and not our_title(head):
        return None
    return Found(path, status.st_size, status.st_mtime_ns, UNFINISHED, header=head)


# ---------- the cards of this computer

@dataclasses.dataclass(frozen=True)
class Volume:
    """a card or disk: its top folder, its name, its file system ("" where
    nobody says; fuse...: a driver of its own, of whatever one), and what tells
    it from another one in the same place ("" in the window's list). numbered:
    is the card's own number in that?"""
    top: Path
    name: str
    system: str
    mark: str
    numbered: bool = True

    def label(self):
        """as the window's list shows it: HALO (E:), 29.7 GB"""
        size = disk_sizes(self.top)[0]
        place = f" ({self.top.drive})" if self.top.drive else ""
        return f"{self.name or 'SD card'}{place}, {size_text(size)}"


def size_text(size):
    return f"{size / (1 << 30):.1f} GB" if size >= 1 << 30 else f"{size / (1 << 20):.1f} MB"


def disk_sizes(path):
    """(all, free) bytes of the disk with this path, or of the nearest folder
    above it that is there"""
    path = Path(path).absolute()
    while not path.exists() and path != path.parent:
        path = path.parent
    usage = shutil.disk_usage(path)
    return usage.total, usage.free


def windows_volume(top):
    import ctypes
    kernel = ctypes.windll.kernel32
    # (no box of the system's for a reader without a card)
    before = kernel.SetErrorMode(1)
    try:
        name, system = ctypes.create_unicode_buffer(261), ctypes.create_unicode_buffer(261)
        serial = ctypes.c_ulong()
        if not kernel.GetVolumeInformationW(ctypes.c_wchar_p(str(top)), name, 261, ctypes.byref(serial), None, None, system, 261):
            return None
        return Volume(Path(top), name.value, system.value, f"{serial.value:08x}", serial.value != 0)
    finally:
        kernel.SetErrorMode(before)


def windows_removable():
    import ctypes
    kernel = ctypes.windll.kernel32
    drives = kernel.GetLogicalDrives()
    tops = [f"{chr(65 + i)}:\\" for i in range(26) if drives >> i & 1]
    # (DRIVE_REMOVABLE: cards and sticks)
    return [top for top in tops if kernel.GetDriveTypeW(ctypes.c_wchar_p(top)) == 2]


def mounts():
    """macOS and Linux: {the top folder of a disk: (its file system, its
    device)}"""
    if sys.platform == "darwin":
        text = subprocess.run(["/sbin/mount"], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout
        return {Path(m[2]): (m[3], m[1]) for m in re.finditer(r"^(\S.*?) on (/.*) \(([^,)]+)[^)]*\)$", text, re.M)}
    try:
        lines = Path("/proc/mounts").read_text(encoding="utf-8", errors="surrogateescape").splitlines()
    except OSError:
        return {}
    unescape = lambda name: re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), name)
    return {Path(unescape(line.split(" ")[1])): (line.split(" ")[2], unescape(line.split(" ")[0]))
            for line in lines if line.count(" ") > 2}


def disk_id(device):
    """macOS and Linux: the number that a card got when it was formatted (two
    cards of one size and system differ in nothing else), or \"\""""
    try:
        if sys.platform == "darwin":
            done = subprocess.run(["/usr/sbin/diskutil", "info", "-plist", device], capture_output=True, stdin=subprocess.DEVNULL)
            return plistlib.loads(done.stdout).get("VolumeUUID", "")
        real = os.path.realpath(device)
        return next((link.name for link in Path("/dev/disk/by-uuid").iterdir() if os.path.realpath(link) == real), "")
    except (OSError, ValueError, plistlib.InvalidFileException):
        return ""


def volume_at(folder, mark=True):
    """the Volume whose top this folder is, or None: it is a folder on one.
    mark: also what tells it from another one, which can take a moment"""
    folder = Path(folder)
    if sys.platform == "win32":
        return windows_volume(folder) if folder == Path(folder.anchor) else None
    if not os.path.ismount(folder):
        return None
    system, device = mounts().get(folder.resolve(), ("", ""))
    number = disk_id(device) if mark else ""
    return Volume(folder, folder.name, system, f"{system} {disk_sizes(folder)[0]} {number}" if mark else "", bool(number))


def disk_of(folder):
    """the top of the disk with this folder"""
    folder = Path(folder).resolve()
    if sys.platform == "win32":
        return Path(folder.anchor)
    while not os.path.ismount(folder):
        folder = folder.parent
    return folder


def card_around(folder):
    """the card (Volume) that this folder is a folder of, or None: it is a card's
    top, or on a disk that is no card. (fuse...: perhaps one)"""
    if volume_at(folder, False):
        return None
    disk = volume_at(disk_of(folder), False)
    return disk if disk and (disk.system.upper() in READABLE or disk.system.startswith("fuse")) else None


def inside(folder, top):
    """is this folder the other one, or in it, by whatever links?"""
    folder = Path(folder).resolve()
    return os.path.exists(top) and any(f.exists() and os.path.samefile(f, top) for f in (folder, *folder.parents))


def cards():
    """the cards (and sticks) that are in: what the window's list offers"""
    if sys.platform == "win32":
        found = [windows_volume(top) for top in windows_removable()]
    else:
        # (macOS shows its cards in /Volumes, Linux in /media or /run/media)
        places = ("/Volumes/", "/media/", "/run/media/", "/mnt/")
        found = [volume_at(top, False) for top, (system, _) in sorted(mounts().items())
                 if system.upper() in READABLE and str(top).startswith(places)]
    return [v for v in found if v is not None]
