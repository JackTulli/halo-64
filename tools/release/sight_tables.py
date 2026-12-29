"""The levels' sight tables (tools/n64/level_sight.py) for the package.

    python3 tools/release/sight_tables.py make <tables> <converter's commit> [<folder for the zip>]
    python3 tools/release/sight_tables.py changed
    python3 tools/release/sight_tables.py fetch nightly|stable <folder> [--without]

They are made from the game's maps, so GitHub cannot make them, and they are
not in the repository. They come as a zip from the release page sight-tables,
which somebody uploads by hand. sight_tables.txt, beside this file, names it:
its address, its SHA-256, how many tables it has, and the commit whose
converter made the levels that they fit.

make writes that zip, beside the folder of tables, and that text.
changed prints which of the converter's files have changed since that commit.
fetch puts the tables into a folder for package_rombuilder.py --sight-tables,
and prints maps=<how many maps have one>. A zip that is named has to come, and
to be exactly that one: else every build stops. Only "zip: none" builds without
tables: a nightly says so, a stable version needs --without as well.
"""

import argparse
import ast
import hashlib
import io
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from versions import REPO, git  # noqa: E402

PINNED = Path(__file__).with_suffix(".txt")
NAME = "tools/release/sight_tables.txt"
PAGE = f"https://github.com/{os.environ.get('GITHUB_REPOSITORY', 'JackTulli/halo-64')}/releases/download/sight-tables"
ADDRESS = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/releases/download/[\w.-]+/[\w.-]+")
TABLE = re.compile(r"([a-z0-9_]+?)(-low)?\.vis")
# (a zip's text about itself, for who finds it; the only other name in it)
ABOUT = "README.txt"
# bytes: the largest table has 70,000, all of them 570,000
LARGEST, LARGEST_ZIP = 1 << 20, 1 << 24
ANNOTATION = {"error": "::error::", "warning": "::warning::"}


def say(kind, text):
    """on the run's page too, when GitHub runs this"""
    print((ANNOTATION[kind] if os.environ.get("GITHUB_ACTIONS") else f"{kind}: ") + text, file=sys.stderr)


def maps():
    """the maps that the package's cartridges have and that can have a table"""
    return json.loads((REPO / "port" / "n64" / "port.json").read_text("utf-8"))["maps"]


def pinned(path=None):
    """the text as {name: value}, or None when it names no zip"""
    lines = [line for line in (path or PINNED).read_text("utf-8").splitlines() if line.strip() and not line.startswith("#")]
    values = {name.strip(): value.strip() for name, _, value in (line.partition(":") for line in lines)}
    if values.get("zip") == "none":
        return None
    if values.keys() != {"zip", "sha256", "files", "converter"} or not values["files"].isdigit() or \
            not re.fullmatch(r"[0-9a-f]{64}", values["sha256"]) or not re.fullmatch(r"[0-9a-f]{40}", values["converter"]):
        raise ValueError(f"{NAME} is not as sight_tables.py make writes it")
    if not ADDRESS.fullmatch(values["zip"]):
        raise ValueError(f"{values['zip']} is no file of a release page on GitHub")
    return values


def whole(table):
    """is it a table as level_sight.py makes it, whose own numbers give its length? (n64_render.c level_sight_fits, but for
    the level that it was made from; version 3 is only what convert.py puts on a cartridge)"""
    try:
        magic, version, batches = struct.unpack_from(">4s2H", table)
        *sides, rows, row_bytes = struct.unpack_from(">5H", table, 36)
        cells = sides[0] * sides[1] * sides[2]
        end = 48 + cells + rows * row_bytes
        if magic != b"H64V" or version not in (1, 2) or row_bytes != (batches + 7) // 8 or max(table[48:48 + cells]) > rows:
            return False
        if version == 2:
            # (the part about the objects)
            part, words = (end + 3) & ~3, (cells + 31) // 32
            pieces, squares, object_rows, object_bytes = struct.unpack_from(">4H", table, part)
            if object_bytes != (pieces + squares + 7) // 8:
                return False
            end = part + 28 + 6 * words + 12 * pieces + 6 * table[part + 20] * table[part + 21] + object_rows * object_bytes
        return len(table) == end
    except (struct.error, IndexError, ValueError):
        return False


def wrong_table(name, data):
    """what is wrong with a table, or None"""
    match = TABLE.fullmatch(name)
    if not match:
        return "is not <map>.vis or <map>-low.vis"
    if match[1] not in maps():
        return "is of no map in the package (port/n64/port.json)"
    if len(data) > LARGEST or not whole(data):
        return "is not a whole sight table"
    return None


def unpacked(data, count):
    """the zip's tables as {name: bytes}, once everything in it is right"""
    tables = {}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > count + 1:
            raise ValueError(f"it has {len(entries)} files for {count} tables")
        for entry in entries:
            if entry.filename == ABOUT:
                continue
            with archive.open(entry) as file:
                table = file.read(LARGEST + 1)
            wrong = "is there twice" if entry.filename in tables else wrong_table(entry.filename, table)
            if wrong:
                raise ValueError(f"{entry.filename!r} {wrong}")
            tables[entry.filename] = table
    if len(tables) != count:
        raise ValueError(f"it has {len(tables)} tables, not {count}")
    return tables


def download(address):
    """a file's bytes, in three tries"""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "tables.zip"
        done = subprocess.run(["curl", "-fsSL", "--proto", "=https", "--retry", "2", "--retry-all-errors", "--max-time", "30",
                               "--max-filesize", str(LARGEST_ZIP), "-o", str(path), "--", address], capture_output=True)
        if done.returncode:
            said = done.stderr.decode("utf-8", "replace").splitlines() or [f"curl ended with {done.returncode}"]
            raise ValueError(f"{address} cannot be fetched ({said[-1]})")
        # (an old curl learns a file's size only at its end)
        if path.stat().st_size > LARGEST_ZIP:
            raise ValueError(f"{address} is too large")
        return path.read_bytes()


def converter():
    """the files that shape a level, and so decide which tables fit: convert.py, level.py and level_*.py, and what these two
    import of this repository, and so on"""
    tools = REPO / "tools" / "n64"
    found, open_ones = {"convert"}, ["level", *(path.stem for path in tools.glob("level_*.py"))]
    while open_ones:
        module = open_ones.pop()
        if module in found or not (tools / f"{module}.py").is_file():
            continue
        found.add(module)
        for node in ast.walk(ast.parse((tools / f"{module}.py").read_text("utf-8"))):
            if isinstance(node, ast.ImportFrom) and (node.level == 1 or (node.module or "").startswith("tools.n64")):
                source = (node.module or "").removeprefix("tools.n64").strip(".")
                open_ones += [source] if source else [name.name for name in node.names]
            elif isinstance(node, ast.Import):
                open_ones += [name.name.removeprefix("tools.n64.") for name in node.names]
    return [f"tools/n64/{module}.py" for module in sorted(found)]


def converter_changes(commit, until="HEAD"):
    """the converter's files that differ since the tables were made; None when that commit is not known here"""
    try:
        return git("diff", "--name-only", commit, until, "--", *converter()).split()
    except subprocess.CalledProcessError:
        return None


def maps_of(names):
    """how many maps have a table among files of these names"""
    return len({match[1] for name in names if (match := TABLE.fullmatch(name))})


def fetch(kind, folder, without=False):
    """the tables into a new folder; how many maps have one"""
    folder = Path(folder)
    if folder.exists():
        raise SystemExit(f"{folder} is there already")
    try:
        source = pinned()
        if source:
            data = download(source["zip"])
            if hashlib.sha256(data).hexdigest() != source["sha256"]:
                raise ValueError(f"{source['zip']} is not the file that is named (another SHA-256)")
            tables = unpacked(data, int(source["files"]))
    except (ValueError, zipfile.BadZipFile) as error:
        say("error", f"sight tables: {error}. Nothing is built until {NAME} names a right zip or says \"zip: none\" (RELEASING.md)")
        raise SystemExit(1) from error
    if not source:
        if kind == "stable" and not without:
            say("error", f"{NAME} names no sight tables. A stable version needs them, or the word that it is meant to have none")
            raise SystemExit(1)
        say("warning", f"{NAME} names no sight tables: built without them, the game looks the same but draws more")
        return 0
    folder.mkdir(parents=True)
    for name, table in tables.items():
        (folder / name).write_bytes(table)
    changed = converter_changes(source["converter"])
    if changed is None or changed:
        say("warning", f"the sight tables were made with the converter of {source['converter'][:8]}. Since then "
            f"{', '.join(changed) if changed else 'nobody knows what'} changed: a table that does not fit its map any more is left out "
            "when a player makes the cartridge")
    return maps_of(tables)


def make(folder, commit, out=None):
    """the zip from a folder of tables, and sight_tables.txt; the zip's path"""
    commit = git("rev-parse", f"{commit}^{{commit}}")
    tables = {path.name: path.read_bytes() for path in sorted(Path(folder).glob("*.vis"))}
    # (a folder can have the PC maps' too, whose cartridge the package does not make)
    others = json.loads((REPO / "port" / "n64" / "port.json").read_text("utf-8"))["pc_expansion"]["maps"]
    for name in [name for name in tables if (match := TABLE.fullmatch(name)) and match[1] in set(others) - set(maps())]:
        print(f"{name}: left out, a map of the PC cartridge", file=sys.stderr)
        del tables[name]
    wrong = [f"{name} {why}" for name, data in tables.items() if (why := wrong_table(name, data))]
    if wrong or not tables:
        raise SystemExit("\n".join(wrong) or f"no sight tables (*.vis) in {folder}")
    about = (f"Sight tables for the Halo 64 ROM Builder: {len(tables)} files.\n\nNumbers that tools/n64/level_sight.py calculated from the "
             f"game's maps:\nwhat part of a level can be seen from where. They fit levels made with the\nconverter of commit {commit}.\n"
             "Not a download for players: the ROM Builder has them already.\n")
    made = io.BytesIO()
    with zipfile.ZipFile(made, "w", zipfile.ZIP_DEFLATED) as archive:
        # (the same tables, the same zip: no dates)
        for name, data in {ABOUT: about.encode(), **tables}.items():
            archive.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)
    checksum = hashlib.sha256(made.getvalue()).hexdigest()
    path = Path(out or Path(folder).resolve().parent) / f"sight-tables-{checksum[:8]}.zip"
    path.write_bytes(made.getvalue())
    head = [line for line in PINNED.read_text("utf-8").splitlines() if line.startswith("#")]
    PINNED.write_text("\n".join([*head, f"zip: {PAGE}/{path.name}", f"sha256: {checksum}", f"files: {len(tables)}",
                                 f"converter: {commit}"]) + "\n", encoding="utf-8", newline="\n")
    return path


def main():
    parser = argparse.ArgumentParser(description="the levels' sight tables for the package")
    commands = parser.add_subparsers(dest="command", required=True)
    making = commands.add_parser("make")
    making.add_argument("tables", type=Path)
    making.add_argument("converter", help="the commit whose converter made the levels")
    making.add_argument("out", type=Path, nargs="?", help="where the zip goes (else beside the tables' folder)")
    commands.add_parser("changed")
    fetching = commands.add_parser("fetch")
    fetching.add_argument("kind", choices=("nightly", "stable"))
    fetching.add_argument("folder", type=Path)
    fetching.add_argument("--without", action="store_true", help="a stable version without tables, on purpose, when none are named")
    args = parser.parse_args()
    if args.command == "make":
        path = make(args.tables, args.converter, args.out)
        print(f"{path}\n{PINNED.read_text('utf-8')}\nNow: upload the zip to the release page sight-tables, then commit {PINNED.name}")
        return
    if args.command == "changed":
        source = pinned()
        changes = converter_changes(source["converter"]) if source else None
        print("\n".join(changes) or "nothing: the tables fit" if changes is not None else
              f"{NAME} names {'a commit that is not here' if source else 'no tables'}: make them all")
        return
    print(f"maps={fetch(args.kind, args.folder, args.without)}")


if __name__ == "__main__":
    main()
