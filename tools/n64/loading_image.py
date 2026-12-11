"""The loading screen's image (rom:/ui/loading.bin: port/n64/src/n64_loading_module.h)
from the game's program on the player's disc (default.xbe).

Halo's loading screen (source/interface/progress_bar.c, "glowy halo gravy")
lights an image with a glow that sweeps across it. The earlier build this
repository's code comes from reads the image from a file (maps\\loading.tga);
the retail game carries it in its program instead: its width and height as
two 32-bit words (320, 240), then the pixels as runs, a byte a run -- the low
4 bits the grey level (16 levels), the high 4 bits how many pixels. It is
found by that shape, not by its place in the program: the two sizes, then
runs of 1 to 15 pixels that add up to exactly 320 x 240.

Written for the N64: a 16-byte header ("LDS1", the width and height as two
16-bit numbers, 8 bytes of zero), the image's levels at 4 bits a pixel (two
pixels a byte, the left one in the high 4 bits), then the same at half the
size (160x120, each pixel the rounded mean of 4), which the screen's trail
draws softer. Without the image (no program, a program or disc that cannot
be read, no image in it) the converter says so in one line and writes
nothing: the cartridge then shows the menu's loading screen, as before.
That is an error, except with --optional (the developer build's step:
tools/n64_build.py), which also removes an earlier build's file.

    python3 -m tools.n64.loading_image <default.xbe, a disc image or a folder with default.xbe> -o <loading.bin>
        [--optional]
"""

import argparse
import struct
import sys
from pathlib import Path

WIDTH, HEIGHT = 320, 240
HEADER = struct.pack(">4sHH8x", b"LDS1", WIDTH, HEIGHT)
SIZES = struct.pack("<II", WIDTH, HEIGHT)
# the run-length data is about 26 KB in the retail program; a stream longer
# than one byte a pixel is not this image
LONGEST = WIDTH * HEIGHT


def find_image(program):
    """the image's levels (WIDTH x HEIGHT values 0-15, by rows), or None"""
    found = []
    start = program.find(SIZES)
    while start >= 0:
        levels = decode(program, start + len(SIZES))
        if levels is not None:
            found.append(levels)
        start = program.find(SIZES, start + 1)
    # (two different pictures of this shape: neither is taken)
    if not found or any(levels != found[0] for levels in found[1:]):
        return None
    return found[0]


def decode(program, at):
    """the runs from at, if they make exactly one WIDTH x HEIGHT picture"""
    levels = bytearray()
    end = min(len(program), at + LONGEST)
    while at < end and len(levels) < WIDTH * HEIGHT:
        run, level = program[at] >> 4, program[at] & 15
        if not run:
            return None
        levels += bytes([level]) * run
        at += 1
    return bytes(levels) if len(levels) == WIDTH * HEIGHT else None


def pack(levels, width, height):
    """4 bits a pixel, the left pixel in the high bits"""
    return bytes((levels[y * width + x] << 4) | levels[y * width + x + 1]
                 for y in range(height) for x in range(0, width, 2))


def half(levels):
    """the image at half size, each pixel the rounded mean of 4"""
    out = bytearray()
    for y in range(0, HEIGHT, 2):
        for x in range(0, WIDTH, 2):
            total = (levels[y * WIDTH + x] + levels[y * WIDTH + x + 1] +
                     levels[(y + 1) * WIDTH + x] + levels[(y + 1) * WIDTH + x + 1])
            out.append((total + 2) // 4)
    return bytes(out)


def convert(levels):
    """the file's bytes"""
    return HEADER + pack(levels, WIDTH, HEIGHT) + pack(half(levels), WIDTH // 2, HEIGHT // 2)


def read_program(source):
    """default.xbe's bytes: the file itself, from a disc image, or from a folder
    (the disc's files, or its maps folder's parent); None where there is none"""
    source = Path(source)
    if source.is_dir():
        for folder in (source, source.parent):
            for path in folder.iterdir():
                if path.is_file() and path.name.lower() == "default.xbe":
                    return path.read_bytes()
        return None
    if not source.is_file():
        return None
    with source.open("rb") as stream:
        magic = stream.read(4)
    if magic == b"XBEH":
        return source.read_bytes()
    from .xiso import XboxDisc
    disc = XboxDisc(source)
    try:
        entry = disc.files.get("default.xbe")
        if entry is None:
            return None
        sector, size = entry
        disc.file.seek(disc.partition + sector * 2048)
        return disc.file.read(size)
    finally:
        disc.close()


def image_from(source):
    """the image's levels from source (as read_program takes it) and None, or
    None and why there are none: no program, a program or disc that cannot be
    read, or no image in the program"""
    try:
        program = read_program(source)
    except (OSError, ValueError) as error:
        return None, f"the game's program (default.xbe) could not be read ({error})"
    if not program:
        return None, "no game's program (default.xbe)"
    levels = find_image(program)
    if levels is None:
        return None, "no loading screen image in the game's program (default.xbe)"
    return levels, None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", help="default.xbe, a disc image, or a folder with default.xbe")
    parser.add_argument("-o", "--output", required=True)
    parser.add_argument("--optional", action="store_true",
                        help="without the image: no file (an earlier one removed), and not an error")
    args = parser.parse_args(argv)
    levels, missing = image_from(args.source)
    output = Path(args.output)
    if levels is None:
        print(f"{missing}: the cartridge shows the menu's loading screen", file=sys.stderr)
        if args.optional:
            output.unlink(missing_ok=True)
            return 0
        return 1
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(convert(levels))
    return 0


if __name__ == "__main__":
    sys.exit(main())
