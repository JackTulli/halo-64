"""Tries the ROM Builder's tools on files in a folder whose name has letters of
three alphabets, more than any Windows code page has:

    python3 tools/release/check_tools.py <folder of the tools>

Windows gives a program its paths in the PC's code page, unless the program's
manifest asks for UTF-8 (tools/n64/build_windows_tools.sh). A builder with a
tool that does not ask makes no ROM for a user with such a name: the work
folder is in the user's own. tools/release/package_windows.ps1 runs this.
"""

import struct
import sys
import tempfile
import wave
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from tools.n64 import toolpaths  # noqa: E402

LETTERS = "Łukasz Иван 日本 "


def png(size=16):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", size, size, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress((b"\0" + b"\x80\x40\x20\xff" * size) * size)) + chunk(b"IEND", b""))


def steps(folder):
    """[(tool, its arguments, the file that it makes, or the words that it says
    of a file that it could read)]"""
    files, made = folder / "files", folder / "made"
    for path in (files, made):
        path.mkdir()
    (files / "picture.png").write_bytes(png())
    (files / "data.bin").write_bytes(bytes(range(256)) * 64)
    # (an N64 program as far as n64tool reads it: where its list of parts is, and
    # one part, that is loaded, and where)
    program = bytearray(b"\x7fELF\1\2\1".ljust(84, b"\0"))
    struct.pack_into(">I12xH", program, 28, 52, 1)
    struct.pack_into(">I4xI", program, 52, 1, 0x80000400)
    (folder / "program").write_bytes(program)
    with wave.open(str(files / "sound.wav"), "wb") as sound:
        sound.setparams((1, 2, 22050, 0, "NONE", ""))
        sound.writeframes(bytes(range(256)) * 16)
    dfs, rom = folder / "files.dfs", folder / "game.z64"
    return [("mksprite", ["--format", "RGBA16", "--compress", "1", "-o", made, files / "picture.png"], made / "picture.sprite"),
            ("audioconv64", ["--wav-compress", "1", "-o", made, files / "sound.wav"], made / "sound.wav64"),
            ("mkasset", ["-c", "1", "-o", made, files / "data.bin"], made / "data.bin"),
            ("mkdfs", [dfs, files], dfs),
            ("n64tool", ["--toc", "--title", "HALO", "--output", rom, "--align", "256", folder / "program", dfs], rom),
            ("ed64romconfig", ["--savetype", "eeprom4k", "--regionfree", rom], rom),
            ("horizon", [files / "data.bin", made / "hills.bin"], "not a level for this tool")]


def check(tools):
    """what is wrong with the tools of this folder, a line each"""
    wrong = []
    with tempfile.TemporaryDirectory(prefix=LETTERS) as folder:
        for name, arguments, expected in steps(Path(folder)):
            tool = tools / (f"{name}.exe" if sys.platform == "win32" else name)
            try:
                # (as the converters run it)
                done = toolpaths.run([str(tool), *map(str, arguments)], capture_output=True)
            except OSError as error:
                wrong.append(f"{name}: {error}")
                continue
            said = (done.stdout + done.stderr).decode("utf-8", "replace").strip()
            if not (done.returncode == 0 and expected.is_file() if isinstance(expected, Path) else expected in said):
                wrong.append(f"{name} did not do its work in {folder} (code {done.returncode}): {said[-300:]}")
    return wrong


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    wrong = check(Path(sys.argv[1]).resolve())
    for line in wrong:
        # (a console of Windows may not have the letters)
        print(ascii(line), file=sys.stderr)
    if not wrong:
        print("the tools read and write files in a folder with any letters")
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
