"""Map packs (port/n64/src/n64_pack.h): the maps of a cartridge's file tree
taken out of it, each into a file for the flash cart's SD card.

    python3 -m tools.n64.map_pack <file tree> <out folder> [<map>...]
        --mkdfs <libdragon's mkdfs>

The tree is the one mkdfs would pack (the ROM Builder's), with or without the
program's modules. Written, for all its maps or those named:

    <out>/fs               the tree that stays on the cartridge: without the
                           packs' files, with maps/pack.base, a line for each
                           pack: its map and its key
    <out>/HALO64/<map>.h64 the packs

A pack holds what no other map uses: the map's own files (named after it),
the textures, models, sprites, animations and pictures its lists alone name,
and the sounds it alone plays (snd/pack.bank; an offset in the map's table
with the top bit set is in that file). What two maps share, and all else,
stays on the cartridge.

A pack's key is a hash of its own files and of all that its map takes from the
cartridge (the shared files its lists name, the shared sounds and their
places). The program refuses a pack whose key is not the one in maps/pack.base:
a pack stays good with every later ROM for which this tool would make the same
pack, whatever else has changed there.

The program sums a pack's 64 KB blocks at a load, but not those with sounds
alone (the header's "late" bits): a sound's samples cannot stop the program,
and its head is summed when it is played (a CRC-32 of the first 264 bytes in
the 16 bytes before it).
"""

import argparse
import hashlib
import re
import shutil
import struct
import subprocess
import tempfile
import zlib
from pathlib import Path

from .compress_map import decode

FRONT = BLOCK = 65536
HEADER = CRCS = 512
VERSION = 3
MOST_BLOCKS = 960
SOUND_BANK = "snd/pack.bank"
SOUND_HEAD, SOUND_GUARD = 264, 16
# the lists a map names shared files in (prune.py): where they are, what the
# files are called
LISTS = {"tex": ".sprite", "hud": ".sprite", "mdl": ".bin"}
# what the maps share and their own files point into, by numbers and not by
# names: the effects' records (fx_pool.py)
INDEXED = ("fx/records.bank",)


def files_of(root):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def owner(path, maps):
    """the map a file is named after (levels/<map>-low.lvl), or None"""
    name = path.rsplit("/", 1)[-1]
    return next((m for m in maps if re.match(re.escape(m) + r"[.-]", name)), None)


def names_in(path):
    """a list's names (a header's line starts with #, a mark can follow a
    name: hud.py's write_lists)"""
    return [line.strip().rstrip("*+-=") for line in path.read_text().splitlines()
            if line.strip() and not line.startswith("#")]


def used_by(root, own):
    """the shared files that these files' lists name"""
    used = set()
    for path in own:
        folder, _, name = path.rpartition("/")
        if folder in LISTS and name.endswith(".list"):
            used.update(f"{folder}/{n}{LISTS[folder]}" for n in names_in(root / path))
        elif folder == "maps" and name.endswith(".anims"):
            used.update(f"anim/{n}.anim" for n in names_in(root / path))
        elif folder == "fx" and name.endswith(".pop"):
            # (tools/n64/effects.py PopPictures)
            data = (root / path).read_bytes()
            first = 8 + 8 * data[5]
            used.update("fx/pop-%08x.pic" % struct.unpack_from(">I", data, first + 4 * i)[0] for i in range(data[6]))
        elif folder == "fx" and name.endswith(".dsp"):
            from .displays import shared
            used.update(f"fx/{n}.bin" for n in shared((root / path).read_bytes()))
    missing = sorted(f for f in used if not (root / f).is_file())
    if missing:
        raise SystemExit(f"named in a list and not in the tree: {', '.join(missing[:5])}")
    return used


def divide(root, chosen):
    """(what stays on the cartridge, {map: what goes into its pack}, {map:
    the cartridge's files that it takes})"""
    every = files_of(root)
    maps = sorted(Path(f).stem for f in every if re.fullmatch(r"maps/[^/]+\.map", f))
    if not maps or any(m not in maps for m in chosen):
        raise SystemExit(f"the tree's maps are: {', '.join(maps) or 'none'}")
    chosen = list(chosen) or maps
    own = {m: {f for f in every if owner(f, chosen) == m} for m in chosen}
    rest = set(every).difference(*own.values())
    users = {None: used_by(root, rest), **{m: used_by(root, own[m]) for m in chosen}}
    count = {}
    for used in users.values():
        for f in used:
            count[f] = count.get(f, 0) + 1
    alone = {m: {f for f in users[m] if count[f] == 1} for m in chosen}
    packs = {m: own[m] | alone[m] for m in chosen}
    stays = set(every).difference(*packs.values())
    # (and those that a map's files name places in: INDEXED)
    return stays, packs, {m: users[m] & stays | stays.intersection(INDEXED) for m in chosen}


def map_form(root):
    """the form of the tree's maps (n64_game.c N64_MAP_FORMAT_KIND)"""
    return decode(min((root / "maps").glob("*.map")).read_bytes())[56:60].decode("ascii")


def pack_key(form, tree, root, taken, table, sounds, stay):
    """a pack's name for itself: its files (tree), the cartridge's files that
    its map takes (taken, of root), the cartridge's sounds that it plays"""
    digest = hashlib.sha256()

    def add(name, data):
        digest.update(name.encode() + b"\0" + hashlib.sha256(data).digest())

    for f in files_of(tree):
        add(f, (tree / f).read_bytes())
    for f in sorted(taken):
        add("cartridge/" + f, (root / f).read_bytes())
    for offset in sorted(set(table) & stay):
        add("cartridge/sound", sounds[offset])
    return f"{form}-{digest.hexdigest()[:16]}"


def sound_tables(root, maps):
    """each map's offsets, and each sound of the bank by its offset"""
    bank = (root / "snd" / "sounds.bank").read_bytes()
    tables = {}
    for m in maps:
        data = (root / "snd" / f"{m}.ofs").read_bytes()
        tables[m] = struct.unpack(f">{len(data) // 4}I", data)
    starts = sorted({o for table in tables.values() for o in table}) + [len(bank)]
    return tables, {a: bank[a:b] for a, b in zip(starts, starts[1:])}


def make_bank(sounds, offsets, guard=False):
    """(the bank of these sounds, {old offset: new offset}); guard: each with
    its head's CRC-32 before it"""
    bank, places = bytearray(), {}
    for offset in sorted(offsets):
        bank += bytes(-len(bank) % 16)
        if guard:
            bank += struct.pack(">I", zlib.crc32(sounds[offset][:SOUND_HEAD])) + bytes(SOUND_GUARD - 4)
        places[offset] = len(bank)
        bank += sounds[offset]
    return bytes(bank), places


def write_table(path, table, places, own=None):
    path.write_bytes(b"".join(struct.pack(">I", places[o] if o in places else own[o] | 0x80000000) for o in table))


def image_bytes(path):
    """a map's image and what the converter left out of it (n64_map_header)"""
    data = decode(path.read_bytes())
    size, = struct.unpack_from(">I", data, 40)
    left_out, = struct.unpack_from(">I", data, 60)
    return size + left_out


def dfs_files(data):
    """a DragonFS image's files: {path: (place, size)} (dfs_internal.h: the
    root, the table, the paths; numbers relative to them)"""
    _, flags, table = struct.unpack_from(">3I", data)
    count, paths = struct.unpack_from(">2I", data, table)
    if flags != 0xFFFFFFFF or not 0 < count < 65536:
        raise SystemExit("not a DragonFS image as expected")
    files = {}
    for i in range(count):
        _, path, offset, size = struct.unpack_from(">4I", data, table + 8 + 16 * i)
        at = paths + (path & 0xFFFFF)
        files[data[at:at + (path >> 20) - 1].decode()] = (offset, size)
    return files


def late_blocks(data):
    """the blocks of a pack's image with bytes of its sounds alone"""
    offset, size = dfs_files(data).get(SOUND_BANK, (0, 0))
    return set(range((offset + BLOCK - 1) // BLOCK, (offset + size) // BLOCK))


def pack_file(image, folder, key, room):
    """a pack: (its bytes, the bytes summed at a first load)"""
    image += bytes(-len(image) % BLOCK)
    blocks, late = len(image) // BLOCK, late_blocks(image)
    if blocks > MOST_BLOCKS:
        raise SystemExit(f"{folder}: too large for a pack")
    crcs = b"".join(struct.pack(">I", zlib.crc32(image[i:i + BLOCK])) for i in range(0, len(image), BLOCK))
    bits = bytearray(MOST_BLOCKS // 8)
    for i in late:
        bits[i >> 3] |= 1 << (i & 7)
    names = [n.encode() for n in (folder, key)]
    if any(len(n) > 31 for n in names):
        raise SystemExit(f"{folder}: a name is too long for a pack")
    header = struct.pack(f">8s5I32s32s{len(bits)}s", b"H64PACK1", VERSION, FRONT + len(image), blocks, room,
                         zlib.crc32(crcs), *names, bytes(bits))
    header += bytes(HEADER - 4 - len(header))
    header += struct.pack(">I", zlib.crc32(header))
    front = header + crcs
    return front + bytes(FRONT - len(front)) + image, (blocks - len(late)) * BLOCK


def make_packs(root, out, chosen, mkdfs):
    """the tree's maps (chosen: these of them) in packs: out/fs, what stays,
    and out/HALO64"""
    from .rombuilder import file_system_whole
    stays, packs, taken = divide(root, chosen)
    form = map_form(root)
    every = sorted(p.stem for p in (root / "maps").glob("*.map"))
    kept = [m for m in every if m not in packs]
    tables, sounds = sound_tables(root, every)
    played = {}
    for m in every:
        for offset in set(tables[m]):
            played.setdefault(offset, set()).add(m)
    # (never an empty bank: the program opens its first sound at boot, n64_sound_reserve)
    stay_sounds = {o for o, by in played.items() if len(by) > 1 or by & set(kept)} or {min(sounds)}
    fs, card = out / "fs", out / "HALO64"
    for folder in (fs, card):
        if folder.exists():
            shutil.rmtree(folder)
        folder.mkdir(parents=True)
    for f in stays:
        (fs / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / f, fs / f)
    bank, places = make_bank(sounds, stay_sounds)
    (fs / "snd").mkdir(exist_ok=True)
    (fs / "snd" / "sounds.bank").write_bytes(bank)
    for m in kept:
        write_table(fs / "snd" / f"{m}.ofs", tables[m], places)
    keys = {}
    for m, files in packs.items():
        with tempfile.TemporaryDirectory(dir=out) as work:
            tree, dfs = Path(work) / "fs", Path(work) / "pack.dfs"
            for f in files:
                (tree / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(root / f, tree / f)
            own, own_places = make_bank(sounds, set(tables[m]) - stay_sounds, guard=True)
            if own:
                (tree / SOUND_BANK).write_bytes(own)
            write_table(tree / "snd" / f"{m}.ofs", tables[m], places, own_places)
            keys[m] = pack_key(form, tree, root, taken[m], tables[m], sounds, stay_sounds)
            subprocess.run([str(mkdfs), str(dfs), str(tree)], check=True, stdout=subprocess.DEVNULL)
            if not file_system_whole(dfs):
                raise SystemExit(f"{m}: its files are not complete: the disk is probably full")
            data, summed = pack_file(dfs.read_bytes(), m, keys[m], image_bytes(root / "maps" / f"{m}.map"))
        (card / f"{m}.h64").write_bytes(data)
        print(f"{m}: {len(data)} bytes ({summed} summed at a first load), {len(files) + bool(own)} files, "
              f"sounds {len(own)}, {keys[m]}")
    (fs / "maps").mkdir(exist_ok=True)
    text = "".join(f"{m} {keys[m]}\n" for m in sorted(keys))
    # (n64_pack_card.c reads it into 1 KB)
    if len(text) > 1023:
        raise SystemExit("too many maps for packs")
    (fs / "maps" / "pack.base").write_bytes(text.encode("ascii"))
    base_files = files_of(fs)
    print(f"the cartridge: {len(kept)} maps, {len(base_files)} files, "
          f"{sum((fs / f).stat().st_size for f in base_files)} bytes, sounds {len(bank)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tree", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("maps", nargs="*")
    parser.add_argument("--mkdfs", type=Path, required=True)
    args = parser.parse_args()
    make_packs(args.tree, args.out, args.maps, args.mkdfs)


if __name__ == "__main__":
    main()
