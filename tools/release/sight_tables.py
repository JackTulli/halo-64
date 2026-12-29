"""The levels' sight tables (tools/n64/level_sight.py) for the package.

    python3 tools/release/sight_tables.py make <tables> <converter's commit> [<folder for the zip>]
    python3 tools/release/sight_tables.py fetch nightly|stable <folder> [--without]

They are made from the game's maps, so GitHub cannot make them, and they are
not in the repository. They come as a zip from the release page sight-tables,
which somebody uploads by hand. sight_tables.txt, beside this file, names it:
its address, its SHA-256, how many tables it has, and the commit whose
converter made the levels that they fit.

make writes that zip from a folder of tables, and that text.
fetch puts the tables into a folder for package_rombuilder.py --sight-tables,
and prints maps=<how many maps have one>. A zip that is not exactly the one
that the text names always stops the build. Without one, or when it cannot be
fetched, a nightly goes on without tables and says so; a stable version stops,
unless --without says that it is meant.
"""

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from versions import REPO, git  # noqa: E402

PINNED = Path(__file__).with_suffix(".txt")
PAGE = f"https://github.com/{os.environ.get('GITHUB_REPOSITORY', 'JackTulli/halo-64')}/releases/download/sight-tables"
TABLE = re.compile(r"([a-z0-9_]+?)(-low)?\.vis")
# (level_sight.py's own, with their version; the third version is what convert.py puts on a cartridge)
STARTS = (b"H64V\0\1", b"H64V\0\2")
# (a zip's text about itself, for who finds it; the only other name in it)
ABOUT = "README.txt"
# bytes: the largest table has 70,000, all of them 570,000
LARGEST, LARGEST_ZIP = 1 << 20, 1 << 24
# what decides which tables fit: the converter of the levels
CONVERTER = ("tools/n64/level.py", "tools/n64/level_*.py", "tools/n64/convert.py")
ANNOTATION = {"error": "::error::", "warning": "::warning::"}


def say(kind, text):
    """on the run's page too, when GitHub runs this"""
    print((ANNOTATION[kind] if os.environ.get("GITHUB_ACTIONS") else f"{kind}: ") + text, file=sys.stderr)


def maps():
    """the maps that the package's cartridges have and that can have a table"""
    return json.loads((REPO / "port" / "n64" / "port.json").read_text("utf-8"))["maps"]


def pinned(path=None):
    """sight_tables.txt as {name: value}, or None when it names no zip"""
    lines = [line for line in (path or PINNED).read_text("utf-8").splitlines() if line.strip() and not line.startswith("#")]
    values = {name.strip(): value.strip() for name, _, value in (line.partition(":") for line in lines)}
    if values.get("zip") == "none":
        return None
    if values.keys() != {"zip", "sha256", "files", "converter"} or not values["files"].isdigit() or \
            not re.fullmatch(r"[0-9a-f]{64}", values["sha256"]) or not re.fullmatch(r"[0-9a-f]{40}", values["converter"]):
        raise ValueError(f"{PINNED.name} is not as sight_tables.py make writes it")
    return values


def wrong_table(name, data):
    """what is wrong with a table's name or start, or None"""
    match = TABLE.fullmatch(name)
    if not match:
        return "is not <map>.vis or <map>-low.vis"
    if match[1] not in maps():
        return "is of no map in the package (port/n64/port.json)"
    if not data.startswith(STARTS) or len(data) > LARGEST:
        return "is not a sight table"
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
    """a file's bytes, or an OSError that says why it does not come"""
    done = subprocess.run(["curl", "-fsSL", "--retry", "3", "--max-time", "30", "--max-filesize", str(LARGEST_ZIP), address],
                          capture_output=True)
    if done.returncode:
        raise OSError((done.stderr.decode("utf-8", "replace").splitlines() or [f"curl ended with {done.returncode}"])[-1])
    return done.stdout


def converter_changes(commit, until="HEAD"):
    """the converter's files that differ since the tables were made; None when that commit is not known here"""
    try:
        return git("diff", "--name-only", commit, until, "--", *CONVERTER).split()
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
    if without:
        say("warning", "built without sight tables, as asked")
        return 0
    try:
        source, missing = pinned(), f"{PINNED.name} names no sight tables"
        if source:
            try:
                data = download(source["zip"])
            except OSError as error:
                source, missing = None, f"{source['zip']} cannot be fetched ({error})"
        if not source:
            if kind == "stable":
                raise ValueError(f"{missing}: a stable version needs them (or say that it is meant to have none)")
            say("warning", f"{missing}: built without them, the game looks the same but draws more")
            return 0
        if hashlib.sha256(data).hexdigest() != source["sha256"]:
            raise ValueError(f"{source['zip']} is not the file that {PINNED.name} names (another SHA-256)")
        tables = unpacked(data, int(source["files"]))
    except (ValueError, zipfile.BadZipFile) as error:
        say("error", f"sight tables: {error}")
        raise SystemExit(1) from error
    folder.mkdir(parents=True)
    for name, table in tables.items():
        (folder / name).write_bytes(table)
    changed = converter_changes(source["converter"])
    if changed is None or changed:
        say("warning", f"the sight tables were made with the converter of {source['converter'][:8]}. Since then "
            f"{', '.join(changed) if changed else 'nobody knows what'} changed: a table that does not fit its map any more is left out "
            "when a player makes the cartridge")
    return maps_of(tables)


def make(folder, converter, out="."):
    """the zip from a folder of tables, and sight_tables.txt; the zip's path"""
    commit = git("rev-parse", f"{converter}^{{commit}}")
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
    path = Path(out) / f"sight-tables-{checksum[:8]}.zip"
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
    making.add_argument("out", type=Path, nargs="?", default=Path("."))
    fetching = commands.add_parser("fetch")
    fetching.add_argument("kind", choices=("nightly", "stable"))
    fetching.add_argument("folder", type=Path)
    fetching.add_argument("--without", action="store_true", help="none, on purpose")
    args = parser.parse_args()
    if args.command == "make":
        path = make(args.tables, args.converter, args.out)
        print(f"{path}\n{PINNED.read_text('utf-8')}\nNow: upload the zip to the release page sight-tables, then commit {PINNED.name}")
        return
    print(f"maps={fetch(args.kind, args.folder, args.without)}")


if __name__ == "__main__":
    main()
