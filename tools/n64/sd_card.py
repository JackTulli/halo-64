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


# ---------- a folder on the card

def folder_on(top, text, maps=False):
    """a folder of the card as the player gave it, from the card's top or with
    the card's own path before it: "Games/Halo". maps: the maps' folder, which
    the game must find"""
    top, text = Path(top), str(text).strip()
    path = Path(text)
    for above in (top, top.resolve()):
        if path.is_absolute() and path.is_relative_to(above):
            path = path.relative_to(above)
    if path.is_absolute() or path.drive:
        raise CardError(f"{text} is not on the card {top}")
    parts = [part for part in PurePosixPath(path.as_posix().lstrip("/")).parts if part != "."]
    for part in parts:
        if part != part.rstrip(" .") or re.search(r'[<>:"\\|?*\x00-\x1f]', part):
            raise CardError(f"A folder on the card cannot be called {part}")
    folder = "/".join(parts)
    if maps and (not folder.isascii() or len(folder) > FOLDER_LENGTH):
        raise CardError(f"The game cannot read the folder {folder}: choose one with the letters A to Z and numbers, "
                        f"{FOLDER_LENGTH} at most")
    return folder


@dataclasses.dataclass
class Look:
    """what is on the card of this game"""
    files: list
    roms: list
    # was all of the card looked at for ROMs?
    complete: bool
    free: int


@dataclasses.dataclass
class Row:
    """a file of the list: why it is there, may a ROM on the card need it (then
    it stays, whatever one ticks), and whether it is ticked by itself"""
    found: Found
    why: str
    held: bool
    tick: bool


@dataclasses.dataclass
class Changes:
    """what a copy to the card would do with what is there"""
    rows: list
    # old files under a name that the new ones take, those that stay, the ROMs
    # of these names
    replaced: list
    kept: list
    roms: list
    # the new files are there: what stays is known
    known: bool = False

    @property
    def question(self):
        return any(row.tick for row in self.rows)


class Card:
    """a card (its top folder) and the two folders on it"""

    def __init__(self, top, rom_folder="", maps_folder=FOLDER):
        self.top = Path(top)
        if not self.top.is_dir():
            raise CardError(f"There is no card at {top}")
        # (the top of a card, and the disk that it is or is on)
        self.volume = volume_at(self.top)
        self.disk = self.volume or volume_at(disk_of(self.top))
        # what the player was asked about (state(), of the last look), and what
        # make_way() did
        self.seen, self.note = None, ""
        # (the game looks from the card's top, and so must the look for ROMs)
        if card := card_around(self.top):
            raise CardError(f"{self.top} is a folder on the card {card.top}. Choose the card itself, and name this folder for the ROMs "
                            "or the maps")
        system = self.volume.system if self.volume else ""
        if system and system.upper() not in READABLE and not system.startswith("fuse"):
            raise CardError(f"The card {self.top} is {system}. The game reads FAT32 and exFAT cards only: save its "
                            "files, format it, copy them back")
        self.rom_folder, self.maps_folder = self.checked(rom_folder), self.checked(maps_folder, maps=True)

    def checked(self, folder, maps=False):
        folder = folder_on(self.top, folder, maps)
        if not inside(self.at(folder), self.top):
            raise CardError(f"The folder {folder} is a link that leads away from the card: choose another one")
        return folder

    def at(self, folder):
        return self.top / folder if folder else self.top

    def check_there(self):
        """is it still in, and not another one?"""
        now = volume_at(self.top) if self.top.is_dir() else None
        if not self.top.is_dir() or self.volume and not now:
            raise CardError(f"The card is no longer there ({self.top})")
        now = now or volume_at(disk_of(self.top))
        if (now and now.mark) != (self.disk and self.disk.mark):
            raise CardError(f"Another card is in ({self.top})")

    def check_apart(self, output):
        """a build's folder on this computer is not on the card: the build
        would replace and delete files there before anyone is asked"""
        output = Path(output).absolute()
        maps = output / SD_FOLDER
        if inside(output, self.top) or inside(maps, self.top) or inside(self.top, maps):
            raise CardError(f"The folder for this computer ({output}) is on the card. Choose another folder, or save the ROMs on the "
                            "card alone")

    def check_names(self, roms):
        """what has a ROM's name there is a ROM of this program's"""
        for name in roms:
            path = self.at(self.rom_folder) / name
            if not os.path.lexists(path) or is_ours(path):
                continue
            raise CardError(f"{self.name_on(path)} on the card is not a ROM of Halo 64. Move it away, or choose another folder for "
                            "the ROMs")

    def check_maps(self, places, look):
        """what has a map file's name there is a file that the look has read,
        and still the same: no link, no folder, none that has come since"""
        for path in places:
            if not os.path.lexists(path):
                continue
            seen = [f for f in look.files if f.named and same_place(f.path, path)]
            f = next((f for f in seen if f.path.name == path.name), seen[0] if seen else None)
            if path.is_symlink() or not path.is_file():
                raise CardError(f"{self.name_on(path)} on the card is not a map's file of Halo 64: move it away first")
            if not f or (path.stat().st_size, path.stat().st_mtime_ns) != (f.size, f.changed):
                raise CardError(f"{self.name_on(path)} on the card has changed since the card was looked at. Look at the card again")

    def check_writable(self):
        """a file made and removed again, in the nearest folder that is there"""
        for folder in {self.at(self.rom_folder), self.at(self.maps_folder)}:
            while not folder.exists():
                folder = folder.parent
            if not folder.is_dir():
                raise CardError(f"{folder} is a file: choose another folder")
            try:
                left = self.remove([new_name(folder / SD_ROM)])
            except OSError as error:
                raise self.told(error) from error
            if left:
                raise CardError(f"The card cannot be written ({', '.join(left.values())})")

    def told(self, error):
        """an error of the system's as a sentence"""
        try:
            self.check_there()
        except CardError as gone:
            return gone
        except OSError:
            return CardError(f"The card cannot be read ({self.top})")
        if error.errno == errno.ENOSPC:
            return CardError("The card is full")
        if error.errno in (errno.EROFS, errno.EACCES, errno.EPERM):
            return CardError("The card cannot be written. An SD card has a small lock switch on its side")
        return CardError(f"The card cannot be read or written ({error.strerror or error})")

    # ---------- the look

    def look(self, whole=True, progress=lambda fraction, text: None, cancel=None, maps=()):
        """this game's files on the card; whole: the maps' files are read to
        their ends; maps: those of a ROM that comes there"""
        cancel = cancel or threading.Event()
        try:
            progress(0.0, "Looking at the card")
            roms, complete = self.find_roms(cancel)
            folders = [self.at(folder) for folder in (self.maps_folder, FOLDER, *(r.folder for r in roms if r.folder is not None))]
            # (and those that make_way() made: their ROM can be gone)
            for first in (self.at(self.first_folder()), self.at(FOLDER)):
                if first.parent.is_dir():
                    folders += [p for p in sorted(first.parent.iterdir()) if re.fullmatch(re.escape(first.name) + r"(-\d+)?", p.name, re.I)]
            # (each folder once, by whatever names, and none that a link leads to elsewhere)
            looked = []
            for folder in folders:
                if folder.is_dir() and inside(folder, self.top) and not any(same_folder(folder, other) for other in looked):
                    looked.append(folder)
            paths = [p for folder in looked for p in sorted(folder.iterdir()) if p.is_file() and not p.is_symlink()]
            size = sum(p.stat().st_size for p in paths if p.suffix.lower() == ".h64") or 1
            done, files, maps = 0, [], {*known_maps(roms), *maps}

            def step(count):
                nonlocal done
                done += count
                progress(min(1.0, done / size), "Checking the maps' files on the card")
                if cancel.is_set():
                    raise Cancelled()

            for p in paths:
                found = read_pack(p, maps, whole, step)
                if found:
                    files.append(found)
            # (an unfinished ROM is where the ROMs go, a file made to try the card in any of these)
            for folder in (self.top, self.at(self.rom_folder)):
                if folder.is_dir() and not any(same_folder(folder, other) for other in looked):
                    looked.append(folder)
            copies = [p for folder in looked for p in sorted(folder.glob("*.tmp")) if p.is_file() and not p.is_symlink()]
            files += filter(None, map(rom_copy, copies))
            self.seen = self.state(files)
            return Look(files, roms, complete, disk_sizes(self.top)[1])
        except OSError as error:
            raise self.told(error) from error

    def state(self, files):
        """what a copy can replace, as it is now: {its place: (its size, its
        time)}"""
        state = {f.path: (f.size, f.changed) for f in files if f.named}
        for path in (self.at(self.rom_folder) / c["rom"] for c in CARTRIDGES.values()):
            if path.is_file():
                state[path] = (path.stat().st_size, path.stat().st_mtime_ns)
        return state

    def find_roms(self, cancel):
        """(every ROM on the card whose maps are files, was everything
        looked at)"""
        roms, complete, until = [], True, time.monotonic() + LOOK_SECONDS

        def failed(_error):
            nonlocal complete
            complete = False

        for folder, folders, names in os.walk(self.top, onerror=failed):
            folders[:] = sorted(f for f in folders if f not in SYSTEMS_OWN and not LINUX_TRASH.fullmatch(f))
            if time.monotonic() > until:
                return roms, False
            for name in sorted(names):
                if cancel.is_set():
                    raise Cancelled()
                path = Path(folder) / name
                try:
                    if name.lower().endswith((".z64", ".n64", ".v64", ".rom", ".bin")):
                        rom = sd_rom(path)
                    elif name.lower().endswith(".tmp") and rom_copy(path) and not proper(path, ".z64").exists():
                        # (a card taken out while the names changed: the ROM has
                        # only a copy's name, and still needs its files)
                        rom = sd_rom(path)
                    else:
                        continue
                except OSError:
                    complete = False
                    continue
                if rom:
                    roms.append(rom)
        return roms, complete

    def name_on(self, path):
        """a path from the card's top, as the player's system writes it"""
        return str(Path(path).relative_to(self.top))

    def holder(self, f, look, roms):
        """why a file may not be replaced or deleted when these ROMs come, or "":
        it is ours, and no ROM that stays on the card may read it. The one rule
        for all that a copy takes away"""
        if f.foreign:
            return "damaged, or not a file of Halo 64"
        coming = [self.at(self.rom_folder) / name for name in roms]
        if not f.map:
            # (a ROM under a copy's name: a card was taken out while the names changed)
            lost = f.size and not f.proper().is_file() and not any(same_place(f.proper(), path) for path in coming)
            return f"there is no {f.proper().name}: this may be it" if lost else ""
        if not f.usable:
            return ""
        for rom in look.roms:
            if not any(same_place(rom.place(), path) for path in coming) and rom.may_read(f, self):
                return f"{self.name_on(rom.path)} may need it" + f", as {f.map}.h64" * (not f.named)
        return "" if look.complete else "perhaps needed: not all of the card could be read"

    def taken(self, look, roms, maps, folder, new=None):
        """why the new files of these maps cannot go to this folder, or """""
        for f in look.files:
            if f.map not in maps or not (f.named or f.usable) or not same_folder(f.path.parent, self.at(folder)):
                continue
            if not (new and f.state == GOOD and f.header == new[f.map]):
                why = self.holder(f, look, roms)
                if why:
                    return f"{self.name_on(f.path)}: {why}"
        return ""

    def first_folder(self):
        """HALO64 of HALO64-2"""
        return re.sub(r"-\d+$", "", self.maps_folder) or FOLDER

    def make_way(self, look, roms, maps):
        """before a build: when the maps' folder is taken, the new files get one of
        their own beside it, and the new ROM looks there (note: a sentence about
        it)"""
        why = self.taken(look, roms, maps, self.maps_folder)
        if not why:
            return

        def free(folder):
            path = self.at(folder)
            return not os.path.lexists(path) or path.is_dir() and not path.is_symlink() and not self.taken(look, roms, maps, folder)

        self.maps_folder = self.checked(next(filter(free, (f"{self.first_folder()}-{n}" for n in itertools.count(2)))), maps=True)
        self.note = f"The new maps go to {self.maps_folder}, a second maps folder ({why}). The new ROM looks there: leave both on the card."

    def changes(self, look, roms, maps=(), new=None):
        """what these ROMs would change on the card: file names, with the maps
        of the one whose maps are files, and, once it is built, {map: its
        file's first bytes} of those"""
        target, maps = self.at(self.maps_folder), set(maps) if SD_ROM in roms else set()
        result = Changes([], [], [], [name for name in roms if (self.at(self.rom_folder) / name).is_file()], bool(new))
        for f in look.files:
            if f.named and f.map in maps and same_folder(f.path.parent, target):
                same = new and f.state == GOOD and f.header == new[f.map]
                (result.kept if same else result.replaced).append(f)
                continue
            held = why = self.holder(f, look, roms)
            if not why:
                why = f.state if f.state != GOOD else "not in the new ROM" if maps else "no ROM on the card needs it"
            # (a ROM's own good files are no old ones)
            if held and f.named and not f.foreign and not maps:
                continue
            result.rows.append(Row(f, why, bool(held), not held and f.state != RENAMED))
        return result

    # ---------- the copy

    def copy(self, source, roms, delete=(), log=print, progress=lambda fraction, text: None, cancel=None):
        """these ROMs of a folder, and the maps' files with the one that needs
        them, to the card. delete: the Rows whose files the player gave up.
        Returns lines for the player; CardError: the card is as it was"""
        cancel, source = cancel or threading.Event(), Path(source)
        copies = {}
        try:
            self.check_there()
            self.check_names(roms)
            pairs, new = self.wanted(source, roms)
            for folder in (self.top, self.at(self.rom_folder), self.at(self.maps_folder)):
                check_output(folder)
            seen = self.seen
            look = self.look(True, lambda f, text: progress(f * 0.2, text), cancel, new)
            now, self.seen = self.seen, seen
            if seen not in (None, now) and not (self.disk and self.disk.numbered):
                raise CardError("The files on the card are not those that you were asked about, and this computer cannot tell two "
                                "cards of one size apart. Look at the card again")
            changes = self.changes(look, roms, new, new)
            self.check_free(look, roms, new)
            places = [b for _, b in pairs]
            packs = [b for b in places if b.suffix == ".h64"]
            self.check_maps(packs, look)
            keep = {b for a, b in pairs if (same_bytes(a, b) if b.suffix == ".z64" and b.is_file() else
                                            any(same_place(f.path, b) for f in changes.kept))}
            pairs = [(a, b) for a, b in pairs if b not in keep]
            self.check_room(pairs, look.free)
            self.check_writable()
            made = []
            size, done = sum(2 * a.stat().st_size for a, _ in pairs) or 1, 0

            def step(count, text):
                nonlocal done
                done += count
                progress(0.2 + 0.8 * done / size, text)
                if cancel.is_set():
                    raise Cancelled()

            try:
                self.make_folders({b.parent for _, b in pairs}, made)
                for a, b in pairs:
                    copies[b] = new_name(b)
                    copy_and_compare(a, copies[b], b.name, step)
                    log(f"{b}: copied and compared")
                self.check_there()
                self.check_names(roms)
                self.check_maps(packs, look)
                # (a ROM can have come during the copy)
                look.roms, look.complete = self.find_roms(cancel)
                self.check_free(look, roms, new)
                # (the ROM last: the pairs' order)
                replace_together(dict(copies), again="Close that program and copy again.", still=self.check_there)
            except BaseException:
                self.remove(copies.values(), reversed(made))
                raise
            lines = [f"{len(pairs)} file{'s' * (len(pairs) != 1)} copied to the card" +
                     (f", {len(keep)} {'were' if len(keep) > 1 else 'was'} there and good" if keep else "")] if roms else []
            # (the player's yes was for what the list said: a ROM can have come since, or a good file)
            now = {f.path: f for f in look.files}
            reasons = [(row.found, "it has changed" if now.get(row.found.path, row.found) != row.found else
                        self.holder(row.found, look, roms)) for row in delete]
            deleted, left = self.delete([f for f, why in reasons if not why], places, log)
            if deleted:
                lines.append(f"{len(deleted)} old file{'s' * (len(deleted) != 1)} deleted ({size_text(sum(f.size for f in deleted))})")
            lines += [f"{self.name_on(f.path)} was not deleted: {why}" for f, why in [r for r in reasons if r[1]] + left]
            lines += self.names_back([f for f in look.files if self.holder(f, look, roms)])
            if SD_ROM in roms and re.search(r"-\d+$", self.maps_folder) and self.at(self.first_folder()).is_dir():
                lines.append(f"{self.maps_folder} is a second maps folder: this {SD_ROM} looks there, {self.first_folder()} belongs to what was on "
                             "the card before, so leave both")
            progress(1.0, "The card is ready")
            return lines
        except OSError as error:
            raise self.told(error) from error
        except CardError:
            raise
        except BuildError:
            # (replace_together's: a card taken out has no program that holds a file)
            self.check_there()
            raise

    def names_back(self, held):
        """the card was taken out while the names changed: a whole map's file that
        a ROM needs gets its name again, where that is free"""
        lines, held = [], [f for f in held if f.map and f.state == UNFINISHED]
        if held:
            self.check_there()
        for f in held:
            if not os.path.lexists(f.proper()):
                f.path.rename(f.proper())
                lines.append(f"{self.name_on(f.proper())} has its name again (a copy was stopped)")
        return lines

    def check_free(self, look, roms, new):
        """finished ROMs: the one with its maps on the card looks in the folder
        that it was built for, so that one must be free for them"""
        why = self.taken(look, roms, new, self.maps_folder, new)
        if why:
            raise CardError(f"{why}. The new files would take its place, and this {SD_ROM} looks in no other folder. Build the ROMs "
                            "again with the card chosen (the maps then get a folder of their own), or first move that ROM or file away")

    def wanted(self, source, roms):
        """([(a file of the folder, its place on the card)], {map: the first
        bytes of its file}), the ROMs last. The ROM says where its maps are"""
        pairs, new, last = [], {}, []
        for name in roms:
            rom = source / name
            if not rom.is_file():
                raise CardError(f"There is no {name} in {source}: build it first")
            last.append((rom, self.at(self.rom_folder) / name))
            made = sd_rom(rom)
            if name != SD_ROM:
                # (what it is counts, not its name)
                if made:
                    raise CardError(f"{rom} is the ROM that has its maps on the card: call it {SD_ROM}")
                continue
            if made is None or not made.keys:
                raise CardError(f"{rom} is not complete: build it again")
            self.maps_folder = self.checked(made.folder, maps=True)
            for m, key in made.keys.items():
                path = source / SD_FOLDER / f"{m}.h64"
                found = read_pack(path, {m}) if path.is_file() else None
                if not found or found.state != GOOD or found.key != key:
                    raise CardError(f"{path} is {'missing' if not found else 'damaged or of another build'}: build it again")
                new[m] = found.header
                pairs.append((path, self.at(self.maps_folder) / path.name))
        return pairs + last, new

    def check_start(self, look, roms, maps):
        """before a build: has the card the names and the room for what comes?"""
        self.check_names(roms)
        self.check_maps([self.at(self.maps_folder) / f"{m}.h64" for m in maps], look)
        need = MAX_ROM_BYTES * len(roms) + MAP_ROOM * len(maps)
        if need > look.free:
            raise CardError(f"The card has {size_text(look.free)} free. The new files need up to {size_text(need)}, beside the "
                            "old ones until these are replaced")

    def check_room(self, pairs, free):
        need = sum(a.stat().st_size + CLUSTER for a, _ in pairs)
        if need > free:
            raise CardError(f"The card has {size_text(free)} free, {size_text(need)} are needed. (The old files stay until the "
                            "new ones are checked)")

    def make_folders(self, folders, made):
        """the folders that are not there; made: the list of those made here"""
        for folder in sorted(folders):
            missing = []
            while not folder.exists():
                missing.append(folder)
                folder = folder.parent
            for path in reversed(missing):
                path.mkdir()
                made.append(path)

    def remove(self, files, folders=()):
        """the one place where something on the card goes: these files, and these
        folders if they are empty; nothing when it is another card by now.
        Returns {a file that stays: why}"""
        try:
            self.check_there()
        except (CardError, OSError) as error:
            return dict.fromkeys(files, str(error))
        left = {}
        for path in files:
            try:
                path.unlink(missing_ok=True)
            except OSError as error:
                left[path] = error.strerror or str(error)
        for folder in folders:
            with contextlib.suppress(OSError):
                folder.rmdir()
        return left

    def delete(self, files, new=(), log=print):
        """these Found files deleted, if they are still what the player saw:
        (those deleted, [(one that was not, why)]). new: names that must stay"""
        same, left = [], []
        for f in files:
            try:
                now = None if f.path.is_symlink() else read_pack(f.path, {f.map}, False) or rom_copy(f.path)
            except OSError as error:
                left.append((f, error.strerror or str(error)))
                continue
            if now is None or now.foreign or (now.size, now.changed, now.header) != (f.size, f.changed, f.header) or \
                    any(same_place(f.path, place) for place in new):
                left.append((f, "it has changed"))
            else:
                same.append(f)
        # (a folder of maps' files that is empty then goes too, but not one in use, nor the card itself)
        folders = {f.path.parent for f in same if f.path.parent != self.top and not same_folder(f.path.parent, self.at(self.maps_folder))}
        stay = self.remove([f.path for f in same], folders)
        deleted = [f for f in same if f.path not in stay]
        for f in deleted:
            log(f"{f.path}: deleted")
        return deleted, left + [(f, stay[f.path]) for f in same if f.path in stay]


def same_folder(a, b):
    """one folder, also by two names (a link, a short name of Windows')"""
    if str(a).lower() == str(b).lower():
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def same_place(a, b):
    return a.name.lower() == b.name.lower() and same_folder(a.parent, b.parent)


def copy_and_compare(source, copy, name, step):
    """a file's bytes into this one, down to the card, then read back from
    there and compared"""
    with open(source, "rb") as a, open(copy, "r+b") as b:
        past_memory(b)
        while data := a.read(PIECE):
            b.write(data)
            step(len(data), f"Copying {name} to the card")
        b.flush()
        os.fsync(b.fileno())
        past_memory(b)
    if not same_bytes(source, copy, lambda count: step(count, f"Checking {name} on the card")):
        raise CardError(f"{name} on the card is not the same as what was written: the card may be bad or full")


def same_bytes(source, copy, step=lambda count: None):
    """does the card hold this file's bytes there? Always read again: a card's
    fault changes neither a file's size nor its time (filecmp's memory of
    earlier answers goes by these)"""
    size = os.path.getsize(source)
    if os.path.getsize(copy) != size:
        return False
    with open(source, "rb") as a, open_from_card(copy) as b:
        # (memory that begins at a page: Windows asks for that)
        page = mmap.mmap(-1, PIECE)
        for _ in range(0, size, PIECE):
            data, there = a.read(PIECE), 0
            while there < len(data):
                # (whole pieces are asked for, the file's end cuts the last)
                count = b.readinto(memoryview(page)[there:] if there else page)
                if not count:
                    break
                there += count
            if page[:there] != data:
                return False
            step(len(data))
    return True


def past_memory(f):
    """asks the system not to keep this file's bytes in the computer's memory:
    what is read back shall be the card's"""
    try:
        if sys.platform == "darwin":
            import fcntl
            fcntl.fcntl(f.fileno(), fcntl.F_NOCACHE, 1)
        elif hasattr(os, "posix_fadvise"):
            os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
    except OSError:
        pass


def open_from_card(path):
    """a file to read past the computer's memory of it, where that can be asked
    for"""
    if sys.platform == "win32":
        try:
            import ctypes
            import msvcrt
            create = ctypes.windll.kernel32.CreateFileW
            create.restype, create.argtypes = ctypes.c_void_p, [ctypes.c_wchar_p] + [ctypes.c_ulong] * 2 + \
                [ctypes.c_void_p] + [ctypes.c_ulong] * 2 + [ctypes.c_void_p]
            # (GENERIC_READ, FILE_SHARE_READ, OPEN_EXISTING, FILE_FLAG_NO_BUFFERING)
            handle = create(str(path), 0x80000000, 1, None, 3, 0x20000000, None)
            if handle not in (None, ctypes.c_void_p(-1).value):
                return open(msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY), "rb", buffering=0)
        except (OSError, ValueError, AttributeError):
            pass
    f = open(path, "rb", buffering=0)
    past_memory(f)
    return f


# ---------- the question, in words

def changes_text(card, changes):
    """the lines under the list of old files"""
    lines = [card.note] if card.note else []
    old = [f for f in changes.replaced if f.state == GOOD or f.state == OTHER]
    bad = [f.map for f in changes.replaced if f not in old]
    if changes.replaced:
        count = len(changes.replaced)
        more = " more" * bool(changes.rows)
        lines.append((f"1{more} map file is replaced" if count == 1 else f"{count}{more} map files are replaced") +
                     ("" if changes.known else " if the new build's differ" + "s" * (count == 1)) + "." +
                     (f" {len(bad)} {'is' if len(bad) == 1 else 'are'} damaged ({', '.join(bad[:3])}{', …' * (len(bad) > 3)})." if bad else ""))
    for name in changes.roms:
        lines.append(f"{name} on the card is replaced{' if the new one differs' * changes.known}. The old one stays until the new "
                     "one is copied and checked.")
    return lines + ["No other file on the card is touched."]


def ask_in_terminal(card, changes, answer=None):
    """the list of old files and the question; returns those Rows that may go.
    Without a terminal nothing is deleted"""
    answer = answer or (lambda text: input(text) if sys.stdin and sys.stdin.isatty() else "")
    delete = []
    if changes.rows:
        print("Old map files on the card:")
        for row in changes.rows:
            print(f"  [{'x' if row.tick else ' '}] {card.name_on(row.found.path)}  {size_text(row.found.size)}  {row.why}")
    for line in changes_text(card, changes):
        print(line)
    ticked = [row for row in changes.rows if row.tick]
    if ticked:
        size = size_text(sum(row.found.size for row in ticked))
        if answer(f"Delete the {len(ticked)} marked [x] ({size})? [y/N] ").strip().lower() in ("y", "yes"):
            delete = ticked
        else:
            print("They stay.")
    return delete


def look_and_ask(card, source, roms):
    """the same for finished ROMs"""
    _, new = card.wanted(source, roms)
    look = card.look()
    card.check_free(look, roms, new)
    return ask_in_terminal(card, card.changes(look, roms, new, new))


# ---------- the ROMs of a build that go to the card alone

LIST, PLAN = "roms.json", "roms-to-come.json"


def new_kept(work, roms):
    """a folder in the builder's work folder for these ROMs, which are saved
    nowhere else: they stay until the card has them"""
    work = Path(work) if work else default_work_folder()
    work.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="kept-", dir=work))
    (folder / PLAN).write_text(json.dumps(roms), encoding="utf-8")
    return folder


def is_kept(folder):
    folder = Path(folder)
    return folder.name.lower().startswith("kept-") and not folder.is_symlink() and any((folder / name).is_file() for name in (LIST, PLAN))


def check_output(output):
    """nothing is saved, built or copied where finished ROMs wait for a card"""
    for folder in (Path(output).resolve(), (Path(output) / SD_FOLDER).resolve()):
        if any(map(is_kept, (folder, *folder.parents))):
            raise CardError(f"{output} is a folder where finished ROMs wait for a card. It goes when the card has them: choose another one")


def keep(folder):
    """the ROMs are finished: from now on the folder is found again. (The list
    is there already, so that a full disk cannot lose them)"""
    with contextlib.suppress(OSError):
        os.replace(folder / PLAN, folder / LIST)


def listed(path):
    """the ROMs' names in such a list, or []: it is not one of ours"""
    try:
        names = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    ours = [c["rom"] for c in CARTRIDGES.values()]
    return names if isinstance(names, list) and all(name in ours for name in names) else []


def finished(folder):
    """are all the ROMs of the plan there? Each gets its name when it is made"""
    names = listed(folder / PLAN)
    return bool(names) and all((folder / name).is_file() for name in names)


def end_kept(folder):
    """a build that did not come to its end: gone, or kept when only what comes
    after the last ROM was stopped"""
    (keep if finished(folder) else drop_kept)(folder)


def kept_builds(work=None):
    """[(folder, its ROMs' names)] that still wait for a card, the newest last"""
    found = []
    work = Path(work) if work else default_work_folder()
    for path in sorted((p for name in (LIST, PLAN) for p in work.glob(f"kept-*/{name}")), key=lambda p: p.stat().st_mtime):
        names = listed(path)
        roms = [name for name in names if (path.parent / name).is_file()]
        # (a plan with all of its ROMs is a build whose list could not get its name)
        if roms and (path.name == LIST or roms == names):
            found.append((path.parent, roms))
    return found


def drop_kept(folder):
    """gone: the card has them, or the player gave them up. Only the ROMs of its
    list, and what a build puts beside them: a folder with something else in it
    stays"""
    folder = Path(folder)
    if not is_kept(folder):
        return
    maps, known, roms = folder / SD_FOLDER, known_maps(), {*listed(folder / LIST), *listed(folder / PLAN)}

    def drop(path, ours):
        with contextlib.suppress(OSError):
            if path.is_file() and not path.is_symlink() and ours(path):
                path.unlink()

    if SD_ROM in roms and maps.is_dir() and not maps.is_symlink():
        for path in list(maps.iterdir()):
            drop(path, lambda path: own_name(path.name)[0] in known and read_pack(path, (), False))
        with contextlib.suppress(OSError):
            maps.rmdir()
    # (the lists last: until then the folder is known as one of these)
    for path in sorted(folder.iterdir(), key=lambda p: p.name in (LIST, PLAN)):
        drop(path, lambda path: listed(path) if path.name in (LIST, PLAN) else rom_copy(path) or path.name in roms and is_ours(path))
    with contextlib.suppress(OSError):
        folder.rmdir()


def save_kept(folder, roms, output, progress=lambda fraction, text: None):
    """the kept ROMs, and the maps' files, into a folder of the player's choice.
    Nothing is replaced there: nobody has looked at what is in it"""
    output = Path(output)
    check_output(output)
    names = [f"{SD_FOLDER}/{p.name}" for p in sorted((folder / SD_FOLDER).glob("*.h64"))] if SD_ROM in roms else []
    copies = {}
    try:
        size, done = 2 * sum((folder / name).stat().st_size for name in [*names, *roms]) or 1, 0

        def step(count, text):
            nonlocal done
            done += count
            progress(done / size, text.replace(" to the card", "").replace(" on the card", ""))

        for name in [*names, *roms]:
            target = output / name
            if os.path.lexists(target):
                raise BuildError(f"{target} is there already. Choose a folder without Halo 64's ROMs and maps")
            target.parent.mkdir(parents=True, exist_ok=True)
            copies[target] = new_name(target)
            copy_and_compare(folder / name, copies[target], target.name, step)
        replace_together(dict(copies), again="Close that program and save again.")
    except OSError as error:
        raise BuildError(f"The ROMs could not be saved in {output} ({error.strerror or error})") from error
    finally:
        for copy in copies.values():
            copy.unlink(missing_ok=True)


# ---------- the command lines

def add_options(parser):
    parser.add_argument("--sd-card", type=Path, metavar="FOLDER",
                        help="copy the ROMs (and the maps' files of --sd-maps) to this SD card too: its top folder. Old map files "
                        "there are listed, and deleted only after a yes")
    parser.add_argument("--sd-rom-folder", default="", metavar="FOLDER", help="the ROMs' folder on the card (default: its top)")
    parser.add_argument("--sd-maps-folder", default=FOLDER, metavar="FOLDER",
                        help=f"the maps' files' folder on the card (default: {FOLDER}); the ROM looks there")
    parser.add_argument("--sd-only", action="store_true", help="save the ROMs on the card alone, nothing on the computer (no -o)")


def check_options(parser, args, cartridges):
    if args.sd_only and not args.sd_card:
        parser.error("--sd-only needs --sd-card")
    if args.sd_only and args.output:
        parser.error("--sd-only saves nothing on the computer: leave out -o, or --sd-only")
    if not args.sd_only and not args.output:
        parser.error("the following arguments are required: -o/--output")
    if args.sd_only and "online" in cartridges:
        parser.error("--online makes a folder for this computer: leave out --sd-only")


class InTerminal:
    """a command line's build with these options: the card looked at and the
    question asked before it, the copy after it"""

    def __init__(self, args, cartridges, work=None):
        self.args, self.roms, self.delete = args, [CARTRIDGES[c]["rom"] for c in cartridges], ()
        # (the build's end: kept_or_gone)
        self.built = True
        self.maps_folder = folder_on(args.sd_card or Path.cwd(), args.sd_maps_folder, maps=True)
        # (--copied-later: rombuilder_unix.py has looked, and may have made that folder)
        if args.output and not getattr(args, "copied_later", False):
            check_output(args.output)
        if args.sd_card:
            # (one Card from here to the copy: it knows when another one is in)
            self.card = card = Card(args.sd_card, args.sd_rom_folder, self.maps_folder)
            if args.output:
                card.check_apart(args.output)
            card.check_writable()
            maps = [*port_config()["maps"], *(PC_MAPS if args.pc_source else [])] if "sd_maps" in cartridges else []
            look = card.look()
            card.make_way(look, self.roms, maps)
            self.maps_folder = card.maps_folder
            card.check_start(look, self.roms, maps)
            self.delete = ask_in_terminal(card, card.changes(look, self.roms, maps))
        self.output = new_kept(work, self.roms) if args.sd_only else args.output

    @contextlib.contextmanager
    def kept_or_gone(self):
        """around the build: a folder for the card alone goes with a build that
        failed, and is kept with one that did not"""
        done = False
        try:
            yield
            done = self.built
        finally:
            if self.args.sd_only and done:
                keep(self.output)
            elif self.args.sd_only and finished(self.output):
                # (an error, or Ctrl-C, after the last ROM)
                keep(self.output)
                print(f"The ROMs are finished and saved in {self.output}. {self.later()}", file=sys.stderr)
            elif self.args.sd_only:
                drop_kept(self.output)

    def later(self):
        line = ["python3", "-m", "tools.n64.sd_card", str(self.output), str(self.args.sd_card)]
        return "To copy them later: " + shlex.join(line + ["--rom-folder", self.args.sd_rom_folder] * bool(self.args.sd_rom_folder))

    def copy(self):
        if not self.args.sd_card:
            return
        again = False
        while True:
            try:
                if again:
                    # (what is on the card can be another state now, or the card another one)
                    self.card = Card(self.args.sd_card, self.args.sd_rom_folder, self.maps_folder)
                    self.delete = look_and_ask(self.card, self.output, self.roms)
                for line in self.card.copy(self.output, self.roms, self.delete, log=lambda text: print("   ", text, flush=True)):
                    print(line)
                break
            except BuildError as error:
                print(f"The ROMs are finished and saved in {self.output}, but not on the card: {error}", file=sys.stderr)
                if not (sys.stdin and sys.stdin.isatty()) or \
                        input("Put it right and press Return to copy again, or type q to stop: ").strip().lower() == "q":
                    raise CardError(self.later()) from error
                again = True
            except BaseException:
                # (Ctrl-C)
                print(f"The ROMs are finished and saved in {self.output}, but not on the card. {self.later()}", file=sys.stderr)
                raise
        if self.args.sd_only:
            drop_kept(self.output)


def main():
    parser = argparse.ArgumentParser(description="Copies the ROM Builder's ROMs and maps' files to an SD card, or mends them there")
    parser.add_argument("source", type=Path, help="the folder where the ROM Builder saved them")
    parser.add_argument("card", type=Path, help="the card's top folder")
    parser.add_argument("--rom-folder", default="", help="the ROMs' folder on the card (default: its top)")
    args = parser.parse_args()
    try:
        roms = [c["rom"] for c in CARTRIDGES.values() if (args.source / c["rom"]).is_file()]
        if not roms:
            raise CardError(f"There is no ROM in {args.source}")
        card = Card(args.card, args.rom_folder)
        delete = look_and_ask(card, args.source, roms)
        for line in card.copy(args.source, roms, delete, log=lambda text: print("   ", text, flush=True)):
            print(line)
        # (a build for the card alone, in the builder's own work folder: the card has it now)
        if args.source.resolve().parent == default_work_folder().resolve():
            drop_kept(args.source)
    except BuildError as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
