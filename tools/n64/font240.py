"""The pause screens' 240-line font (port/n64/src/n64_hud.c), made from Halo's
large font as the converter reads it from ui.map (tools/n64/ui.py export_font,
which calls make_pause_fonts with the large font's atlas and glyphs): nothing
of the font is in the source; every pixel comes from the game's own font, by
the rules below.

The pause screens draw on the game's display. At HUD RESOLUTION HIGH DETAIL
it is 640x240: Halo's small font, drawn one font pixel to one display pixel,
gives letters 2.2 times as tall as wide on the screen, half of their edge
pixels grey and every grey row doubled. This font is the large font (the main
menu's rows, a 13-line capital on its 480-line screen) re-made for 240 lines:
a capital of CAP lines (the menu's size on the screen), solid rows, the
menu's widths across. Two versions: pause640 for the 640-pixel line, and
pause640w, three quarters as wide, for the anamorphic picture (WIDESCREEN),
pre-squeezed so that it draws without a filter. At STANDARD (320x240) the
pause keeps the small font, which reads better there (the large font's
letters at 320 pixels across are blockier); at ULTRA DETAIL (480 lines) too.

Rules:

1. Down: solid rows. A 240-line display doubles every row; a grey row reads
   as fuzz. Each glyph is re-rasterised by area to a capital of CAP lines;
   a row's coverage v becomes clip((v - 0.3) / 0.25): under 0.3 nothing,
   over 0.55 solid.
2. Across: pause640 keeps a soft edge (its pixels are half as wide as a line
   is tall); pause640w is solid (v >= 0.5).
3. A lone pixel (no inked neighbour of its 8) goes: the area raster leaves
   such strays.
4. A glyph keeps at least one column (a narrow I or 1 never vanishes).
5. Spacing: pause640w by ink, one pixel between letters; pause640 keeps the
   large font's advance, at least its ink and one pixel.
6. A space is at least half a capital wide.

The atlas is I4 (the rules leave few grey levels), shelves 128 texels wide,
as tall as its glyphs need (a multiple of 8 lines); the glyph table as
export_font writes it ('H64F')."""

import struct
from fractions import Fraction
from pathlib import Path

from PIL import Image

from . import toolpaths

CAP = 7
VERSIONS = {"pause640": Fraction(1), "pause640w": Fraction(3, 4)}


def area(rows, num, den, axis):
    """rows (a list of lists of coverage) resampled along axis by num / den
    exactly, by area"""
    if axis == 1:
        return [list(r) for r in zip(*area([list(c) for c in zip(*rows)], num, den, 0))]
    stretched = [r for r in rows for _ in range(num)]
    width = len(rows[0]) if rows else 0
    stretched += [[0.0] * width] * ((-len(stretched)) % den)
    return [[sum(stretched[i + k][j] for k in range(den)) / den for j in range(width)]
            for i in range(0, len(stretched), den)]


def strays(v):
    """rule 3: inked pixels with no inked neighbour of their 8 dropped"""
    h, w = len(v), len(v[0])
    out = [list(r) for r in v]
    for y in range(h):
        for x in range(w):
            if v[y][x] <= 0.02:
                continue
            if not any(v[y + dy][x + dx] > 0.02 for dy in (-1, 0, 1) for dx in (-1, 0, 1)
                       if (dy or dx) and 0 <= y + dy < h and 0 <= x + dx < w):
                out[y][x] = 0.0
    return out


def make(atlas, glyphs, across, touch=None):
    """the glyphs (code: x, y, w, h, ox, oy, adv, as the large font's table
    has them) re-made at CAP lines and across times as wide; per glyph its
    coverage rows (or None), w, h, ox, oy, adv; touch: a caller's own rule on
    a character's raster, before its crop, from the source's canvas
    (score_face.py)"""
    sc = glyphs[ord("H")][5]  # the large font's capital (its H's origin)
    narrow = across != 1
    out = {}
    for code, (gx, gy, gw, gh, gox, goy, gadv) in glyphs.items():
        adv = int(round(gadv * across))
        if not gw or not gh:
            out[code] = dict(m=None, w=0, h=0, ox=0, oy=0, adv=max(adv, (CAP + 1) // 2))  # rule 6
            continue
        m = [[atlas.getpixel((gx + i, gy + j)) / 255.0 for i in range(gw)] for j in range(gh)]
        # (a canvas from two capitals above the baseline to one below, a
        # column clear either side)
        can = [[0.0] * (gw + 2) for _ in range(3 * sc)]
        for j in range(gh):
            row = 2 * sc - goy + j
            if 0 <= row < 3 * sc:
                can[row][1:1 + gw] = m[j]
        v = area(can, CAP, sc, 0)
        if across != 1:
            v = area(v, across.numerator, across.denominator, 1)
        v = [[min(1.0, max(0.0, (c - 0.3) / 0.25)) for c in r] for r in v]  # rule 1
        if narrow:
            v = [[1.0 if c >= 0.5 else 0.0 for c in r] for r in v]  # rule 2
        v = strays(v)
        rows = [j for j, r in enumerate(v) if max(r) > 0.02]
        if not rows:
            # rule 4: the source's strongest column, solid, a capital high (or
            # as high as the glyph rises, at least a row; a glyph under the
            # baseline: a row at its top), placed as in the canvas (its clear
            # column first), so that ox below holds
            strongest = max(range(gw), key=lambda i: max(m[j][i] for j in range(gh)))
            col = int((strongest + 1) * across)
            v = [[0.0] * (col + 2) for _ in range(3 * CAP)]
            if goy > 0:
                lit = range(2 * CAP - max(1, min(CAP, goy * CAP // sc)), 2 * CAP)
            else:
                lit = [min(3 * CAP - 1, 2 * CAP + -goy * CAP // sc)]
            for j in lit:
                v[j][col] = 1.0
            rows = [j for j, r in enumerate(v) if max(r) > 0.02]
        if touch:
            touch(chr(code), v, can)
            rows = [j for j, r in enumerate(v) if max(r) > 0.02]
        cols = [i for i in range(len(v[0])) if max(r[i] for r in v) > 0.02]
        v = [r[cols[0]:cols[-1] + 1] for r in v[rows[0]:rows[-1] + 1]]
        e = dict(m=v, w=len(v[0]), h=len(v), ox=int(round(gox * across - cols[0] + across)), oy=2 * CAP - rows[0],
                 adv=adv)
        if narrow:
            e["ox"], e["adv"] = 0, e["w"] + 1  # rule 5
        elif e["adv"] - e["w"] < 1:
            e["adv"] = e["w"] + 1
        out[code] = e
    return out


def write(out, name, ascent, descent, made, sc, mksprite):
    """the atlas (I4, compressed as the other fonts) and the glyph table"""
    width, x, y, shelf, places = 128, 0, 0, 0, {}
    for code in sorted(made):
        e = made[code]
        if x + e["w"] + 1 > width:
            x, y, shelf = 0, y + shelf + 1, 0
        places[code] = (x, y)
        x += e["w"] + 1
        shelf = max(shelf, e["h"])
    height = (y + shelf + 1 + 7) & ~7
    atlas = Image.new("L", (width, height), 0)
    for code, e in made.items():
        if e["m"] is not None:
            px, py = places[code]
            for j, row in enumerate(e["m"]):
                for i, c in enumerate(row):
                    atlas.putpixel((px + i, py + j), int(round(c * 255)))
    png = out / f"{name}.png"
    atlas.save(png)
    toolpaths.run([mksprite, "--format", "I4", "--compress", "1", "-o", str(out), str(png)], check=True,
                  capture_output=True)
    png.unlink()
    table = b"H64F" + struct.pack(">hhH", int(round(ascent * CAP / sc)), int(round(descent * CAP / sc)), len(made))
    for code in sorted(made):
        e = made[code]
        px, py = places[code]
        table += struct.pack(">HHHBBbbB", code, px, py, e["w"], e["h"], e["ox"], e["oy"], max(0, min(255, e["adv"])))
        table += b"\0"
    (out / f"{name}.glyphs").write_bytes(table)
    return width, height


def make_pause_fonts(atlas, ascent, descent, glyphs, out, mksprite):
    """the pause fonts from the large font: atlas its I8 atlas (a PIL "L"
    image), glyphs {code: (x, y, w, h, ox, oy, adv)}, into the fonts folder
    out; their names and atlas sizes"""
    sc = glyphs[ord("H")][5]
    made = {}
    for name, across in VERSIONS.items():
        made[name] = write(Path(out), name, ascent, descent, make(atlas, glyphs, across), sc, mksprite)
    return made
