"""Checks a packaged ROM Builder before it is published:

    python3 tools/release/check_package.py <Halo64RomBuilder.zip> <programs folder> <tools folder> <version> [<sight tables folder>]

Each file of it has to be on the list of what may be there; anything else, such
as a map, a disc image, a ROM or another zip, stops the build:

- what this repository and the Linux steps make (tools/release/programs.sh,
  windows_tools.sh), and the sight tables that sight_tables.py fetched: there,
  the same bytes, and of the names and kinds in OURS, so that a map or a ROM in
  one of our own folders does not pass either;
- what the packaging on Windows adds, Python's parts for the most: MADE, by
  folder, name and kind. A new version of Python or PyInstaller may need a line
  more there.

The ROM Builder on macOS and Linux has to take it with this checkout, too (its
version, port.json and programs: tools/n64/rombuilder_unix.py's own checks).
"""

import io
import re
import sys
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path[:0] = [str(REPO), str(Path(__file__).resolve().parent)]
import sight_tables  # noqa: E402
from tools.n64 import package_rombuilder as package  # noqa: E402
from tools.n64 import rombuilder_unix as unix  # noqa: E402
from tools.n64.rombuilder import BuildError  # noqa: E402

# (the cartridges' folders in the package, and in the build)
PROGRAMS = {"multiplayer": ".", "campaign": "campaign", "custom": "custom", "online": "online", "pc-expansion": "pc-expansion",
            "map-packs": "map-packs"}
PAYLOAD = "_internal/payload/"


def python_archive(data):
    """Python's own library: a zip with compiled modules alone"""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return all(name.endswith((".pyc", "/")) for name in archive.namelist())
    except zipfile.BadZipFile:
        return False


def starts(*beginnings):
    return lambda data: data.startswith(beginnings)


def text(data):
    """no map, ROM, picture or program is without a zero byte"""
    return b"\0" not in data


def textures(data):
    """the zoomed views', which begin with their length (hudzoom/hud_zoom_gen.py)"""
    return data[:4] == len(data).to_bytes(4, "big")


WINDOWS = starts(b"MZ")
KINDS = {"dll": WINDOWS, "pyd": WINDOWS, "exe": WINDOWS, "lib": starts(b"!<arch>\n"), "so": starts(b"\x7fELF"),
         "dylib": starts(b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"), "png": starts(b"\x89PNG\r\n\x1a\n"), "gif": starts(b"GIF8"),
         "ico": starts(b"\0\0\1\0"), "zip": python_archive,
         "stripped": starts(b"\x7fELF"), "sym": starts(b"SYMT"), "msym": starts(b"MSYM"), "dso": starts(b"DSO1"),
         "bin": textures, "vis": sight_tables.whole, "halo64-link": starts(b"\x7fELF"), "chupathingyce-server": starts(b"\x7fELF"),
         "p8_palette": lambda data: len(data) == 1024}
# the names that may be there (KINDS has their kinds, by extension or whole name; the others are text). The files of
# this repository and of the Linux steps:
OURS = [re.compile(pattern) for pattern in (
    PAYLOAD + r"(port\.json|version\.txt)", r"_internal/(tools/n64/texture_choices|campaign_edits/[a-z0-9]+)\.json",
    r"(invader|libdragon)-LICENSE\.md", r"(custom-edition-tools|sd-card)-NOTICE\.txt", r"online-kit-licenses/[^/]+\.(md|txt)",
    PAYLOAD + r"elf/[^/]+/(halo\.(elf\.stripped|elf\.sym|msym)|[^/]+\.dso)", PAYLOAD + r"(bin|ce-tools)/[^/]+\.exe",
    PAYLOAD + r"art/([^/]+\.png|gametype/[^/]+\.png|hudzoom/[^/]+\.bin)",
    PAYLOAD + r"sight_tables/[a-z0-9_]+(-low)?\.vis",
    PAYLOAD + r"invader/(include/invader/hek/fourcc\.hpp|src/bitmap/p8/p8_palette|src/tag/hek/definition/[^/]+\.json)",
    PAYLOAD + r"online-kit/([^/]+/)*([^/]+\.(bat|exe|md|py|sh|txt)|halo64-link|chupathingyce-server)")]
# and what the packaging adds:
MADE = [re.compile(pattern) for pattern in (
    r"Halo64RomBuilder\.exe", r"README\.txt", PAYLOAD + r"(ce-tools\.json|rombuilder\.(ico|png))",
    r"_internal/base_library\.zip", r"_internal/[^/]+\.(dll|pyd)", r"_internal/PIL/[^/]+\.pyd",
    r"_internal/(_tcl_data|_tk_data)/([^/]+/)*([^/.]+|[^/]+\.(tcl|msg|enc|eps|gif|terms))", r"_internal/tcl8/([^/]+/)+[^/]+\.tm",
    r"_internal/sv_ttk/([^/]+/)*[^/]+\.(py|tcl|png|typed)",
    r"_internal/tkinterdnd2/([^/]+/)*[^/]+\.(py|tcl|dll|lib|so|dylib)",
    r"_internal/[^/]+\.dist-info/(licenses/)?([^/.]+|[^/]+\.txt)")]


def files_in(folder, prefix=""):
    return {prefix + path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}


def expected(programs, tools, version, tables=None):
    """the files that this repository and the Linux steps make, as package_rombuilder.py places them"""
    files = {f"{PAYLOAD}port.json": (REPO / "port" / "n64" / "port.json").read_bytes(),
             f"{PAYLOAD}version.txt": f"{version}\n".encode(),
             "_internal/tools/n64/texture_choices.json": (REPO / "tools" / "n64" / "texture_choices.json").read_bytes(),
             **{f"_internal/campaign_edits/{path.name}": path.read_bytes() for path in (REPO / "campaign_edits").glob("*.json")},
             "custom-edition-tools-NOTICE.txt": (REPO / "tools" / "n64" / "invader_lite" / "NOTICE").read_bytes(),
             "sd-card-NOTICE.txt": package.sd_card_notice(),
             "invader-LICENSE.md": (tools / "invader" / "LICENSE.md").read_bytes(),
             "libdragon-LICENSE.md": (tools / "tools" / "libdragon-LICENSE.md").read_bytes()}
    for cartridge, folder in PROGRAMS.items():
        files.update({f"{PAYLOAD}elf/{cartridge}/{path.name}": path.read_bytes() for path in (programs / folder).iterdir()
                      if path.is_file() and path.name != "halo.elf"})
    # (OWN_TOOLS: this repository's own, when package_rombuilder.py has any)
    for name in (*package.TOOLS, *getattr(package, "OWN_TOOLS", ())):
        files[f"{PAYLOAD}bin/{name}.exe"] = (tools / "tools" / f"{name}.exe").read_bytes()
    for name in package.CE_TOOLS:
        files[f"{PAYLOAD}ce-tools/{name}.exe"] = (tools / "ce-tools" / f"{name}.exe").read_bytes()
    files.update(files_in(tools / "invader", f"{PAYLOAD}invader/"))
    del files[f"{PAYLOAD}invader/LICENSE.md"]
    files.update(files_in(tools / "online-kit", f"{PAYLOAD}online-kit/"))
    files.update(files_in(tools / "online-kit" / "link" / "licenses", "online-kit-licenses/"))
    splatter = "paint-splatter-original.png"
    files[f"{PAYLOAD}art/{splatter}"] = (REPO / "assets" / "paintball" / splatter).read_bytes()
    for name in ("hudzoom", "gametype"):
        files.update(files_in(REPO / "assets" / name, f"{PAYLOAD}art/{name}/"))
    if tables and tables.is_dir():
        files.update(files_in(tables, f"{PAYLOAD}sight_tables/"))
    return files


def check(zip_path, programs, tools, version, tables=None):
    """what is wrong with the package, a line each"""
    wrong, seen = [], set()
    ours = expected(programs, tools, version, tables)
    with zipfile.ZipFile(zip_path) as archive:
        for entry in archive.infolist():
            folder, _, name = entry.filename.partition("/")
            if entry.is_dir() and folder == package.NAME:
                continue
            data = archive.read(entry)
            kind = KINDS.get(name.rpartition("/")[2].rpartition(".")[2].lower(), text)
            if folder != package.NAME or name in seen:
                wrong.append(f"{entry.filename} is there twice, or outside {package.NAME}")
            elif not any(pattern.fullmatch(name) for pattern in (OURS if name in ours else MADE)):
                wrong.append(f"{name} is not on the list of what may be in the package")
            elif data != ours.get(name, data):
                wrong.append(f"{name} is not the one that was built")
            elif not kind(data):
                wrong.append(f"{name} is not what its name says")
            seen.add(name)
    wrong += [f"no {name}" for name in ("Halo64RomBuilder.exe", "README.txt", *ours) if name not in seen]
    with tempfile.TemporaryDirectory() as folder:
        try:
            unix.extract_payload(zip_path, Path(folder), unix.UNIX_CARTRIDGES)
            unix.check_version(Path(folder))
            unix.check_port_json(Path(folder))
        except BuildError as error:
            wrong.append(str(error))
    if unix.VERSION != version:
        wrong.append(f"this checkout is version {unix.VERSION}, not {version}")
    return wrong


def main():
    if len(sys.argv) not in (5, 6):
        sys.exit(__doc__)
    zip_path, programs, tools, version = *map(Path, sys.argv[1:4]), sys.argv[4]
    wrong = check(zip_path, programs, tools, version, *map(Path, sys.argv[5:]))
    for line in wrong:
        print(line, file=sys.stderr)
    if not wrong:
        print(f"{zip_path.name}: version {version}, {zip_path.stat().st_size:,} bytes, checked")
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
