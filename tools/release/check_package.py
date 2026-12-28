"""Checks a packaged ROM Builder before it is published:

    python3 tools/release/check_package.py <Halo64RomBuilder.zip> <programs folder> <version>

The ROM Builder on macOS and Linux takes it with this checkout (its version,
port.json and programs: tools/n64/rombuilder_unix.py's own checks); its
programs are the ones built (tools/release/programs.sh); the Windows tools and
the online kit are in it; and no file of it is Halo's data or a ROM.
"""

import sys
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPO))
from tools.n64 import package_rombuilder as package  # noqa: E402
from tools.n64 import rombuilder_unix as unix  # noqa: E402
from tools.n64.rombuilder import BuildError  # noqa: E402

# (the cartridges' folders in the package, and in the build)
PROGRAMS = {"multiplayer": ".", "campaign": "campaign", "custom": "custom", "online": "online"}
NEEDED = ("Halo64RomBuilder.exe", "README.txt", "_internal/payload/online-kit/link/halo64-link",
          *(f"_internal/payload/bin/{name}.exe" for name in package.TOOLS),
          *(f"_internal/payload/ce-tools/{name}.exe" for name in package.CE_TOOLS))
# an Xbox disc's files and a cartridge's, and how they begin: a map, an Xbox
# program, an N64 ROM, a Bink film
HALO_NAMES = (".map", ".iso", ".xbe", ".bik", ".z64", ".n64", ".v64", ".wav64")
HALO_STARTS = (b"daeh", b"XBEH", b"\x80\x37\x12\x40", b"BIKi")


def check(zip_path, programs, version):
    """what is wrong with the package, a line each"""
    wrong = []
    with zipfile.ZipFile(zip_path) as archive:
        names = [name for name in archive.namelist() if not name.endswith("/")]
        for name in names:
            with archive.open(name) as stream:
                start = stream.read(4)
            if name.lower().endswith(HALO_NAMES) or start in HALO_STARTS:
                wrong.append(f"{name} looks like Halo's data or a ROM")
        wrong += [f"no {name}" for name in NEEDED if f"{package.NAME}/{name}" not in names]
        for cartridge, folder in PROGRAMS.items():
            built = {p.name: p.read_bytes() for p in (programs / folder).iterdir() if p.is_file() and p.name != "halo.elf"}
            inside = f"{package.NAME}/_internal/payload/elf/{cartridge}/"
            packed = {name[len(inside):]: archive.read(name) for name in names if name.startswith(inside)}
            if not built or packed != built:
                wrong.append(f"the {cartridge} program is not the one in {programs / folder}")
    with tempfile.TemporaryDirectory() as folder:
        try:
            unix.extract_payload(zip_path, Path(folder), list(PROGRAMS)[:3])
            unix.check_version(Path(folder))
            unix.check_port_json(Path(folder))
        except BuildError as error:
            wrong.append(str(error))
    if unix.VERSION != version:
        wrong.append(f"this checkout is version {unix.VERSION}, not {version}")
    return wrong


def main():
    zip_path, programs, version = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    wrong = check(zip_path, programs, version)
    for line in wrong:
        print(line, file=sys.stderr)
    if not wrong:
        print(f"{zip_path.name}: version {version}, {zip_path.stat().st_size:,} bytes, checked")
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
