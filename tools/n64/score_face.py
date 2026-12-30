"""LIVE SCORE's letters (port/n64/src/n64_live_score.c, rom:/score/<n>.bin): the digits, the minus, the colon and the
three words of the score at the lower right, one file for each canvas of the HUD: 0 and 1 for 320 pixels across (1:
WIDESCREEN's), 2 and 3 for 640 across at 240 lines, made from Halo's large font by font240.py's rules and those below
(VERSIONS); 4 and 5 for 480 lines, whose capitals are the port's own (CAPITALS), as no HUD text of Halo's is
made for them.

A file: a head of HEAD bytes -- 'H64S', its version, a cell's rows, those of them above the baseline, the pixels
between two letters and between two words, three bytes 0, the words' colour and the numbers' (0RGB), the width of each
cell's ink in CELLS' order, 0s -- then the cells side by side, IA4 (3 bits of intensity, 1 of alpha), a row a multiple
of 8 bytes. A cell is its ink with a pixel either side and, in WORDS, its letters already set: a word is one rectangle.
Intensity 0 is the letters' navy edge, 7 their colour."""

import struct
from fractions import Fraction
from pathlib import Path

from . import font240

CELLS = "0123456789-:"
WORDS = ("You", "1st", "2nd")
VERSION = 1
HEAD = 40

# (Halo's text colour for the words -- its HUD globals' "text color" -- and the numbers' near white. At 480 lines, whose
# letters are all of one intensity, a paler blue; there each colour is one more than it shows, as the RDP takes 255 / 256
# of its difference to the edge's navy)
COLOURS = (0x75BAFF, 0xE6F0FF)
COLOURS_480 = (0xD9EDFF, 0xE7F1FF)

# the 480 lines' capitals, 14 rows, in CELLS' and WORDS' order with nothing between two cells: each cell's width, then the
# rows as hexadecimal numbers (the leftmost pixel the highest bit): the 4:3 picture's, and WIDESCREEN's, 72% as wide
CAPITALS = (
    ((10, 6, 12, 12, 12, 12, 12, 12, 12, 12, 8, 4, 40, 34, 40), 238, (
        "078187e07e0061ffc1f3ff87e07e00018181f81818607e0fff1f818187f8",
        "1fe7dff9ff81f3ffc7f3ffdff9ff8003c3c7fe3c3df1ff8fff7fe3e3cffe",
        "1ceffe7be781f3c0078003fc3de7801bc3c79e3c3ff1e7c1f8f9e3e3cf9e",
        "3cfff83f83c7f3c01e0003bc3fc3c03de78f0f3c3ff3c1c0f0e0f3f3cf0f",
        "3cf7c03c03c7f3fe1c00078ff3c3c03dff8f0f3c3df3c000f000f3ffcf0f",
        "3cf3c078079ff1ffbc001e0ff1e7c0187e0f0f3c3cf1e000f001e3ffcf0f",
        "3cf3c0783f1cf007bfe01e1e79ffffc07e0f0f3c3cf1fe00f001e3cfcf0f",
        "3cf3c1e03f3cf803fff83c3c3c7fffc03c0f0f3c3cf07f80f00783c7cf0f",
        "3cf3c1e007bffc03fe783c3c3c03c0183c0f0f3c3cf00780f00783c7cf0f",
        "3cf3c78003dffc03fc3c3c3c3c03803c3c0f0f3c3cf003c0f01e03c3cf0f",
        "3cf3c70383c1fb83fc3c3c3c3c07803c3c0f0f3c3cf383c0f01c03c3cf0f",
        "1ce3df03e780f3e79e783c1e781e00183c079e1e78f3e780f07c03c3cf9e",
        "1fe3fffdff80f1ff9ff83c1ff8fe00003c07fe1ff8f1ff80f0fff3c3cffe",
        "0781bffc7e00607e07e01807e0f800001801f807e0607e0060fff18187f8")),
    ((7, 4, 9, 9, 9, 9, 9, 9, 9, 9, 6, 3, 31, 26, 31), 180, (
        "38c7c3c061fe1cff0e078006307c18cc1f0ff9f0630f8", "7cefe7f0f3fe7cffbf9fc00e78fe3dee3f8ffbf8f79fe",
        "6dfceef0f3807003fbddc06e78ee3dfe3bc7e738f79de", "eff87c79f380e0037bfce07671c73dfe70c3c61cf798f",
        "eee07079f3f8c0071f3ce077f1c73dee7003c01cff98f", "eee0e0f3f1fdc01e1f1de061c1c73dee3803c038ff98f",
        "eee0e1e3701df81e3b9fff81c1c73dee3f03c038ef98f", "eee3c1e7780ffe3c7bc7ff8181c73dee1f83c0f0ef98f",
        "eee3c0f7fc0fee3c7bc0e06181c73dee0383c0f0ef98f", "eee7007bfc0fcf3c7bc0c07181c73dee01c3c1c0e798f",
        "eee60c78fb0fcf3c7bc1c07181c73dee61c3c180e798f", "6cee0ef073dcee3c3b83806180ee1dce7b83c380e79de",
        "7cfff7f071fcfe3c3f8f800180fe1fce3f83c7fce79fe", "38dff3c060f878180e0e0001807c070c1f0187fc630f8")),
)
CAPITALS_GAP = 2
CAPITALS_SPACE = (6, 5)
# the pixels round a capital's that its edge takes: one across and two down (a row alone flickers in an interlaced
# picture), none straight above it, under it or beside it that these do not reach
CAPITALS_EDGE = ((-1, -2), (1, -2), (-1, -1), (1, -1), (-1, 1), (1, 1), (-1, 2), (1, 2))


# the canvases of 240 lines: the large font's share across (its 480-line screen is 640 across; WIDESCREEN's 3/4 of it),
# the pixels between two letters and between two words
VERSIONS = ((Fraction(1, 2), 1, 3), (Fraction(3, 8), 1, 2), (Fraction(1), 2, 6), (Fraction(3, 4), 2, 4))
# At 7 lines a counter (the enclosed hole of a 0) is a pixel or two, and font240.py's coverage rule can fill it. A glyph
# keeps as many as it has: while the raster has fewer enclosed background regions, a counter of the source glyph
# (enclosed background under 0.6 coverage, the largest first) is carved at the raster pixel holding most of it that
# opens a new enclosed region.
COUNTERS = {**{c: 1 for c in "0469do"}, "8": 2}
# A glyph's top row whose every pixel is this faint (of the 7 levels) goes: at 640 across the small letters' top row is
# nearly the edge's navy, two dark rows over them where the other canvases have one. A glyph keeps at least three rows.
FAINT = 2
# The edge above the ink is a soft tone of the text's colour (of 7): the sides and the row under the ink, in navy, hold
# the letters over a bright picture, and the line has no dark bar over it.
SOFT = 2
# The characters 320 across that are drawn by hand (rows of pixels, the last above the baseline), in VERSIONS' order:
# there a stroke is 1 or 2 pixels, and the rules lose what tells these from others (6 as 8, o as e, s as e).
DRAWN = (
    {"o": ".###. ##.## ##.## ##.## .###.", "s": ".### ##.. .##. ..## ###.",
     "3": "####. ...## ...## .###. ...## ...## ####.", "6": "..###. .##... ##.... #####. ##..## ##..## .####."},
    {"o": ".##. ##.# ##.# ##.# .##.", "5": "##### ##... ####. ...## ...## ##.## .###."}, {}, {})


def enclosed(rows, wall):
    """the 4-connected regions of non-wall cells that do not reach the grid's edge: lists of (row, column)"""
    h, w = len(rows), len(rows[0]) if rows else 0
    seen = [[False] * w for _ in range(h)]
    out = []
    for y in range(h):
        for x in range(w):
            if seen[y][x] or wall(rows[y][x]):
                continue
            stack, part, edge = [(y, x)], [], False
            seen[y][x] = True
            while stack:
                cy, cx = stack.pop()
                part.append((cy, cx))
                edge |= cy in (0, h - 1) or cx in (0, w - 1)
                for ny, nx in ((cy + 1, cx), (cy - 1, cx), (cy, cx + 1), (cy, cx - 1)):
                    if 0 <= ny < h and 0 <= nx < w and not seen[ny][nx] and not wall(rows[ny][nx]):
                        seen[ny][nx] = True
                        stack.append((ny, nx))
            if not edge:
                out.append(part)
    return out


def carve(v, can, want, sc, across):
    """the counter rule above on the raster v (the full canvas, before its crop), from the source canvas can"""
    inked = lambda c: c > 0.02  # noqa: E731
    have = len(enclosed(v, inked))
    if have >= want:
        return
    for hole in sorted(enclosed(can, lambda c: c >= 0.6), key=len, reverse=True):
        if have >= want:
            return
        mask = [[0.0] * len(can[0]) for _ in can]
        for y, x in hole:
            mask[y][x] = 1.0
        share = font240.area(mask, font240.CAP, sc, 0)
        if across != 1:
            share = font240.area(share, across.numerator, across.denominator, 1)
        for _, y, x in sorted(((share[y][x], y, x) for y in range(len(v)) for x in range(len(v[0]))
                               if share[y][x] > 0 and v[y][x] > 0.02), reverse=True):
            keep, v[y][x] = v[y][x], 0.0
            now = len(enclosed(v, inked))
            if now > have:
                have = now
                break
            v[y][x] = keep


def level(c):
    """an inked pixel's coverage in the sheets' levels, 1 to 7"""
    return max(1, min(7, int(round(c * 7))))


def letters_of(atlas, glyphs, across, drawn):
    """the glyphs of one canvas (font240.make's), with their counters, without a faint top row; drawn's in their place"""
    capital = glyphs[ord("H")][5]

    def touch(character, v, source):
        if character in COUNTERS:
            carve(v, source, COUNTERS[character], capital, across)
        rows = [j for j, row in enumerate(v) if max(row) > 0.02]
        if len(rows) > 3 and level(max(v[rows[0]])) <= FAINT:
            v[rows[0]] = [0.0] * len(v[0])

    made = font240.make(atlas, glyphs, across, touch)
    for character, rows in drawn.items():
        m = [[float(p == "#") for p in row] for row in rows.split()]
        made[ord(character)] = dict(m=m, w=len(m[0]), h=len(m), ox=0, oy=len(m), adv=len(m[0]) + 1)
    return made


def edged_cell(coverage):
    """rows of ink coverage as a cell: the ink's levels and the edge of a pixel around it, without its corners"""
    w, h = len(coverage[0]) + 2, len(coverage) + 2
    ink = [[0.0] * w for _ in range(h)]
    for j, row in enumerate(coverage):
        for i, c in enumerate(row):
            ink[j + 1][i + 1] = c
    cell = [[0] * w for _ in range(h)]
    inked = lambda y, x: 0 <= y < h and 0 <= x < w and ink[y][x] > 0.02  # noqa: E731
    # (the edge outside the ink only: a counter keeps the picture behind it -- an edge pixel in a hole a pixel
    # wide fills it, and the letter reads as a blob)
    holes = {p for part in enclosed(ink, lambda c: c > 0.02) for p in part}
    for y in range(h):
        for x in range(w):
            above, under = inked(y + 1, x), inked(y - 1, x)
            if inked(y, x):
                cell[y][x] = level(ink[y][x]) << 1 | 1
            elif (y, x) not in holes and (above or under or inked(y, x - 1) or inked(y, x + 1)):
                # (between two inks -- an i under its dot -- it is the row under one: navy)
                cell[y][x] = (SOFT if above and not under else 0) << 1 | 1
    return cell


def capital_cell(ink):
    """rows of a cell's ink (1 or 0) as texels, its edge round it; the counters keep the picture behind them"""
    w, h = len(ink[0]) + 2, len(ink) + 4
    full = [[0] * w for _ in range(h)]
    for y, row in enumerate(ink):
        full[y + 2][1:1 + len(row)] = row
    cell = [[0] * w for _ in range(h)]
    for y in range(h):
        for x in range(w):
            if full[y][x]:
                for dx, dy in CAPITALS_EDGE:
                    cell[y + dy][x + dx] = 1
    for part in enclosed(full, bool):
        for y, x in part:
            cell[y][x] = 0
    return [[15 if full[y][x] else cell[y][x] for x in range(w)] for y in range(h)]


def capitals(which):
    """the 480 lines' cells (WIDESCREEN's: 1), each with its ink's width"""
    widths, across, rows = CAPITALS[which]
    bits = [[int(c) for c in f"{int(r, 16):0{across}b}"] for r in rows]
    cells, x = [], 0
    for w in widths:
        cells.append((w, capital_cell([r[x:x + w] for r in bits])))
        x += w
    return cells


def set_text(made, text, gap, rise, rows):
    """a text's letters (font240.make's) in one cell, a pixel round their ink; the width of the ink"""
    glyphs = [made[ord(c)] for c in text]
    width = sum(e["w"] for e in glyphs) + gap * (len(glyphs) - 1)
    cell = [[0] * (width + 2) for _ in range(rows)]
    x = 0
    for e in glyphs:
        for j, row in enumerate(edged_cell(e["m"])):
            for i, v in enumerate(row):
                if v:
                    cell[rise - e["oy"] - 1 + j][x + i] = v
        x += e["w"] + gap
    return width, cell


def write_face(path, cells, rise, gap, space, colours):
    """one file from its cells (their ink's widths and texels, all as high); its size"""
    rows = len(cells[0][1])
    lines = [[v for _, cell in cells for v in cell[y]] for y in range(rows)]
    lines = [line + [0] * (-len(line) % 16) for line in lines]
    # (TMEM holds all of it at once)
    assert len(lines[0]) // 2 * rows <= 4096, (path, len(lines[0]), rows)
    head = b"H64S" + struct.pack(">BBBBB3xII", VERSION, rows, rise, gap, space, *colours) + bytes(w for w, _ in cells)
    data = head.ljust(HEAD, b"\0") + bytes(a << 4 | b for line in lines for a, b in zip(line[::2], line[1::2]))
    path.write_bytes(data)
    return len(data)


def make_score_faces(atlas, glyphs, out):
    """the six files into the folder out (the file tree's score), from the large font (tools/n64/ui.py export_font: its
    atlas and glyphs); their names and sizes"""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    wanted = set(CELLS + "".join(WORDS) + "H")  # (H: the font's capital, font240.make)
    glyphs = {code: g for code, g in glyphs.items() if chr(code) in wanted}
    sizes = {}
    for n, (across, gap, space) in enumerate(VERSIONS):
        made = letters_of(atlas, glyphs, across, DRAWN[n])
        used = [e for code, e in made.items() if chr(code) != "H"]
        rise = max(e["oy"] for e in used) + 1
        rows = rise + max(e["h"] - e["oy"] for e in used) + 1
        cells = [set_text(made, text, gap, rise, rows) for text in (*CELLS, *WORDS)]
        sizes[f"{n}.bin"] = write_face(out / f"{n}.bin", cells, rise, gap, space, COLOURS)
    for which in range(2):
        sizes[f"{4 + which}.bin"] = write_face(out / f"{4 + which}.bin", capitals(which), 16, CAPITALS_GAP,
                                               CAPITALS_SPACE[which], COLOURS_480)
    return sizes
