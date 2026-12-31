"""Removes the files of maps the cartridge no longer has, and the shared files
no map of it uses any more.

The converter shares textures, HUD sprites, animation graphs and model data
between maps by content (tex/, hud/, anim/, mdl/ in the cartridge's file
tree, each map's list of what it uses beside them), and the shield pop's
pictures (fx/pop-<CRC-32>.pic, named by each map's fx/<map>.pop) and the
weapons' displays' data (fx/dsp-<CRC-32>.bin, by each map's fx/<map>.dsp);
conversions of earlier builds leave files behind. Run before the file
system is packed:

    python3 -m tools.n64.prune <file tree> <map>...
"""

import shutil
import sys
from pathlib import Path

SHARED = (("tex", ".sprite", "tex/{map}.list"), ("hud", ".sprite", "hud/{map}.list"),
          ("anim", ".anim", "maps/{map}.anims"), ("mdl", ".bin", "mdl/{map}.list"))


def listed(listing):
    """a list's names. A mark can follow a name, or /<number> (hud.py's
    write_lists); a header's line starts with #"""
    return [line.split("/")[0].strip().rstrip("*+-=<") for line in listing.read_text().splitlines()
            if line.strip() and not line.startswith("#")]


def remove_other_maps(root, maps):
    """the files of the tree's maps (maps/<map>.map, or of a build that was
    stopped only fx/<map>.fx, which fx_pool.py counts) that are not among these:
    <map>.* and <map>-<kind>.* in each folder. An earlier build's, or a map the
    ROM Builder leaves out of a cartridge that would be too large; the program
    of the PC maps' cartridge would list them (n64_menu.c cartridge_maps)"""
    others = {path.stem for path in (*(root / "maps").glob("*.map"), *(root / "fx").glob("*.fx"))} - set(maps)
    for path in [path for path in root.rglob("*") if path.is_file()] if others else ():
        if path.name.split(".")[0].split("-")[0] in others:
            path.unlink()


def main():
    root = Path(sys.argv[1])
    maps = sys.argv[2:]
    remove_other_maps(root, maps)
    for directory, suffix, list_name in SHARED:
        used = set()
        # (each map's lighter models of 3-4 player games list theirs as
        # <map>-low, the sets with better view models <map>[-low]-fp<n>)
        names = maps + [f"{m}-low" for m in maps]
        names += [f"{m}-fp{q}" for m in names for q in (1, 2)]
        # (and the HUD's other sets, hud.py SETS, and its fine reticles)
        names += [f"{m}{s}" for m in maps for s in ("-wide", "-ws", "-ws-wide", "-fine")]
        for m in names:
            listing = root / list_name.format(map=m)
            if listing.exists():
                used.update(listed(listing))
        folder = root / directory
        if not folder.exists():
            continue
        for path in folder.iterdir():
            if path.is_dir():
                # the per-map folders of earlier builds, and work folders
                shutil.rmtree(path)
            elif path.suffix == suffix and path.stem not in used:
                path.unlink()
            elif path.suffix == ".list" and path.stem not in names:
                path.unlink()
    # earlier builds' per-map animation files
    for path in (root / "maps").glob("*.anim"):
        path.unlink()
    prune_shield_pop(root, maps)
    prune_displays(root, maps)


def prune_displays(root, maps):
    """the displays' data that no map's file names, and the files of maps the
    cartridge no longer has (tools/n64/displays.py)"""
    from .displays import shared
    folder = root / "fx"
    tables = [folder / f"{m}.dsp" for m in maps]
    used = set().union(*(shared(table.read_bytes()) for table in tables if table.exists()))
    for path in folder.glob("dsp-*.bin"):
        if path.stem not in used:
            path.unlink()
    for path in folder.glob("*.dsp"):
        if path not in tables:
            path.unlink()


def prune_shield_pop(root, maps):
    """the shield pop's pictures no map's table names, and the tables of maps
    the cartridge no longer has (tools/n64/effects.py PopPictures: a table is
    'N64P', a version, its entry and picture counts, a pad byte, 8 bytes an
    entry, then each picture's CRC-32)"""
    folder = root / "fx"
    if not folder.exists():
        return
    used = set()
    for m in maps:
        table = folder / f"{m}.pop"
        if not table.exists():
            continue
        data = table.read_bytes()
        if len(data) < 8 or data[:4] != b"N64P":
            continue
        first = 8 + 8 * data[5]
        for i in range(data[6]):
            if first + 4 * i + 4 <= len(data):
                used.add(f"pop-{int.from_bytes(data[first + 4 * i:first + 4 * i + 4], 'big'):08x}")
    for path in folder.glob("pop-*.pic"):
        if path.stem not in used:
            path.unlink()
    for path in folder.glob("*.pop"):
        if path.stem not in maps:
            path.unlink()


if __name__ == "__main__":
    main()
