#!/usr/bin/env python3
"""SCREEN CHEAT's game type picture: the menu's emblem in the setup page's
corner (port/n64/src/n64_menu.c, picture 6).

    python3 -B tools/n64/screen_cheat_emblem.py assets/gametype/screen-cheat.png

Project-original art, drawn by this code alone: no image file is read and no
Halo data is used. A four-view split screen (the views' bright lines with a
softer line beside each, so that a line does not flicker on a 480i screen);
in one view, its lower right one, only a muzzle flash -- a four-pointed
star, a white core, yellow, orange tips -- above a soft dark shadow on the
ground: a shot and its shadow, and no body. 92x75, the size of the other
game types' pictures on the menu's 640x480 screen; its colours are rounded
to RGBA5551, the format tools/n64/ui.py --emblem converts it to (mksprite
--format RGBA16), so the PNG is the picture the game shows. Needs Python
alone (the PNG written with zlib).
"""
import math
import struct
import sys
import zlib
from pathlib import Path

W, H = 92, 75
# supersamples a side, for smooth edges at this size
SS = 4

TOP = (6, 20, 52)       # navy
BOTTOM = (26, 86, 152)  # blue
LINE = (120, 196, 255)  # light blue
WHITE = (255, 255, 240)
YELLOW = (255, 222, 110)
ORANGE = (255, 140, 40)
# the views' dividing lines; the shot's view (the lower right: its lighter
# blue keeps the shadow seen)
SPLIT = (45, 37)
VIEW = (47, 39, 91, 74)


def lerp(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def coverage(inside, x, y):
    n = 0
    for sy in range(SS):
        for sx in range(SS):
            if inside(x + (sx + 0.5) / SS, y + (sy + 0.5) / SS):
                n += 1
    return n / (SS * SS)


def star(cx, cy, rx, ry):
    """a four-pointed star, long along x (the shot's way), short along y"""
    def inside(px, py):
        dx, dy = abs(px - cx), abs(py - cy)
        return min(dx / rx + dy / (ry * 0.28), dx / (rx * 0.28) + dy / ry) < 1.0 or \
            (dx / (rx * 0.32)) ** 2 + (dy / (ry * 0.45)) ** 2 < 1.0
    return inside


def draw():
    img = [[lerp(TOP, BOTTOM, y / (H - 1)) for _ in range(W)] for y in range(H)]
    cx, cy = SPLIT
    for y in range(H):
        for x in range(W):
            if x == cx or y == cy:
                img[y][x] = LINE
            elif x == cx + 1 or y == cy + 1:
                img[y][x] = lerp(img[y][x], LINE, 0.45)
    vx = (VIEW[0] + VIEW[2]) / 2.0 + 0.5
    # the shadow: a soft dark ellipse on the ground
    sx, sy, rx, ry = vx, 69.0, 12.0, 3.0
    for y in range(H):
        for x in range(W):
            d = ((x + 0.5 - sx) / rx) ** 2 + ((y + 0.5 - sy) / ry) ** 2
            if d < 1.0:
                img[y][x] = lerp(img[y][x], (0, 0, 0), 0.8 * (1.0 - d) ** 0.6)
    # the flash: an orange glow, then the star in three layers
    fx, fy, frx, fry = vx + 1.5, 52.5, 9.0, 5.0
    glow = max(frx, fry) * 0.75
    for y in range(H):
        for x in range(W):
            d = math.hypot((x + 0.5 - fx) / glow, (y + 0.5 - fy) / (glow * 0.7))
            if d < 1.0:
                img[y][x] = lerp(img[y][x], ORANGE, 0.45 * (1.0 - d) ** 1.5)
    for scale, colour in ((1.0, ORANGE), (0.7, YELLOW), (0.42, WHITE)):
        inside = star(fx, fy, frx * scale, fry * scale)
        for y in range(int(fy - fry - 2), int(fy + fry + 3)):
            for x in range(int(fx - frx - 2), int(fx + frx + 3)):
                if 0 <= x < W and 0 <= y < H:
                    c = coverage(inside, x, y)
                    if c > 0:
                        img[y][x] = lerp(img[y][x], colour, c)
    return img


def q5(c):
    """a channel as RGBA5551 keeps it, back in 8 bits"""
    v = max(0, min(31, int(round(c * 31 / 255))))
    return (v << 3) | (v >> 2)


def write_png(path, img):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
    rows = b"".join(b"\0" + bytes(q5(c) for px in row for c in (*px, 255)) for row in img)
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(data)


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    write_png(sys.argv[1], draw())


if __name__ == "__main__":
    main()
