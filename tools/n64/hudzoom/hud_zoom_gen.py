#!/usr/bin/env python3
"""The zoomed views' data: the reticles and the scopes of hud_zoom_art.py as
textures and tables.

    python3 -B tools/n64/hudzoom/hud_zoom_gen.py --fs assets --header port/n64/src/n64_hud_zoom_data.h \
        --sheet tools/n64/hud_reticle_art.py --fine tools/n64/hud_reticle_fine.py

It writes:

  --fs      <dir>/hudzoom/zoom<WIDESCREEN><3-4 players>.bin: the textures of
            a view, in N64 formats (assets/hudzoom in the repository;
            tools/n64_build.py and the ROM Builder copy them into the ROM's
            files, beside the module that reads them, rom:/hudzoom.dso);
  --header  port/n64/src/n64_hud_zoom_data.h: the C tables -- Halo's items and
            the art that stands for each, each art's place, a scope's
            distances in pixels (n64_hud_zoom.c draws from them);
  --sheet   tools/n64/hud_reticle_art.py: the drawings for the HUD's own
            sheets, which the view that is not zoomed is drawn from
            (tools/n64/hud_reticles.py);
  --fine    tools/n64/hud_reticle_fine.py: the reticles of hud_fine_art.py,
            for the displays 640 pixels across and those of 480 lines.
            --soft-lines: at 480 lines a level line with a quarter of its
            strength above and below it (hud_fine_art.py SOFT_LINES).

The first two carry the same tables id (ZOOM_TABLES_ID), and each file its length: the
game refuses a file whose id is not its tables' (write both from one run) or
that is not as long as it says (cut short). Needs numpy (not the ROM Builder:
its output is in the repository).
"""
import argparse
import hashlib
import struct
import sys
from pathlib import Path

import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hud_fine_art  # noqa: E402
import hud_zoom_art as art  # noqa: E402

FMT_CODE = {"I4": 0, "IA4": 1, "I8": 2}
SETS = ("full", "split", "full_ws", "split_ws")
HOW = {"whole": 0, "x": 1, "xy": 2}     # whole picture, left half (2 mirrored rectangles), quarter (4)
ATLAS_W = 32                            # texels across (IA4: 16 bytes a row; the least bytes of 32-128)
# a file's textures, in its order (n64_hud_zoom_data.h's ZOOM_TEXTURE_*)
TEXTURES = ("ATLAS", "CIRCLE", "CORNER", "CORNER_SPLIT", "LADDER")
BITMAPS = ("RETICLES", "WARNINGS", "SCOPE", "LINES", "LINES_SM", "PISTOL_MASK", "PISTOL_MASK_SPLIT", "SNIPER_MASK",
           "SNIPER_MASK_SPLIT")
TABLES_ID_LINE = "@TABLES_ID@"
# the drawings that are no reticle of a sheet: the zoom labels and the overheat dots
SHEET_LEAVES_OUT = ("dots", "label_2x", "label_10x")


class Texture:
    """one stored texture: its N64 format and its values (0-1; IA4: opaque ink on nothing)"""

    def __init__(self, fmt, values):
        self.fmt = fmt
        self.values = np.asarray(values, np.float32)
        self.h, self.w = self.values.shape
        self.stride = ((self.w * (8 if fmt == "I8" else 4) + 7) // 8 + 7) & ~7

    def pixels(self):
        """N64 bytes, rows of stride bytes (8-byte aligned)"""
        out = bytearray(self.stride * self.h)
        if self.fmt == "I4":
            v = np.round(self.values * 15).astype(np.uint8)
        elif self.fmt == "IA4":
            v = (np.round(self.values * 7).astype(np.uint8) << 1) | (self.values >= 0.5).astype(np.uint8)
        else:
            v = np.round(self.values * 255).astype(np.uint8)
        for y, row in enumerate(v):
            row = [int(n) for n in row]
            if self.fmt != "I8":
                row += [0] * (len(row) % 2)
                row = [a << 4 | b for a, b in zip(row[::2], row[1::2])]
            out[y * self.stride:y * self.stride + len(row)] = bytes(row)
        return bytes(out)


def skyline(parts, base, width):
    """places for parts (h x w bitmaps) on an atlas width wide whose columns
    start at base: each at the lowest place it fits (then the leftmost), the
    tallest first; -> {index: (s, t)}, the height used"""
    tops = [base] * width
    out = {}
    for i in sorted(range(len(parts)), key=lambda i: (-parts[i].shape[0], -parts[i].shape[1], i)):
        h, w = parts[i].shape
        assert w <= width, (w, width)
        y, x = min((max(tops[x:x + w]), x) for x in range(width - w + 1))
        out[i] = (x, y)
        tops[x:x + w] = [y + h] * w
    return out, max(tops)


def atlas(ws):
    """the reticles for 4:3 ("") or WIDESCREEN ("_ws"): one IA4 atlas holding every art's stored part (a quarter, a
    half or the whole picture), the 2-4 player set in its first rows and the 1-player set below them -- a 1-2 player
    file has the whole atlas, a 3-4 player file only those first rows (the same places: one table); -> its texels,
    those rows, {(art, set): its record}"""
    arts, base, blits, shared = {}, 0, [], {}
    for half in ("split", "full"):
        parts, keys = [], []
        for name in art.ART:
            a, c, sym = art.art(name, half + ws)
            p = art.stored(a, c, sym)
            e = arts[(name, half + ws)] = dict(cx=c[0], cy=c[1], how=HOW[sym])
            # (one copy of a part both sets draw the same: the sniper's ring, the X, the mark, the dots, the labels
            # -- kept with the 2-4 player set)
            key = (p.tobytes(), p.shape)
            if key in shared:
                e.update(shared[key])
                continue
            parts.append(p)
            keys.append((name, key))
        pos, base = skyline(parts, base, ATLAS_W)
        for i, p in enumerate(parts):
            s, t = pos[i]
            blits.append((p, s, t))
            name, key = keys[i]
            shared[key] = dict(s=s, t=t, w=p.shape[1], h=p.shape[0])
            arts[(name, half + ws)].update(shared[key])
        if half == "split":
            split_rows = base
    texels = np.zeros((base, ATLAS_W), np.float32)
    for p, s, t in blits:
        texels[t:t + p.shape[0], s:s + p.shape[1]] = p
    # (TMEM: an atlas is loaded whole, 4 KB at most)
    assert Texture("IA4", texels).stride * base <= 4096, base
    return texels, split_rows, arts


class Data:
    def __init__(self):
        self.arts, self.files = {}, {}
        # (the corners I8: their two alphas exactly those of the plain rectangles; the ladder one period of 8 rows,
        # drawn wrapped)
        circle = Texture("I4", art.circle_quarter())
        self.corners = [Texture("I8", art.sniper_corner(s)) for s in (1.0, 0.5)]
        ladder = Texture("I4", art.sniper_ladder())
        for wide, ws in enumerate(("", "_ws")):
            texels, split_rows, arts = atlas(ws)
            self.arts.update(arts)
            for many in (0, 1):
                self.files[(wide, many)] = {
                    "ATLAS": Texture("IA4", texels[:split_rows] if many else texels), "CIRCLE": circle,
                    "CORNER": None if many else self.corners[0], "CORNER_SPLIT": self.corners[1], "LADDER": ladder}
        self.views = [[art.zoom_view(s, ws) for ws in (False, True)] for s in (1.0, 0.5)]


def fnv1a(text):
    """the 32-bit FNV-1a hash of a tag's name (n64_hud_zoom.c bitmap_kind)"""
    h = 2166136261
    for c in text.encode():
        h = ((h ^ c) * 16777619) & 0xFFFFFFFF
    return h


def header_lines(data):
    """the header's lines, its tables id's line a placeholder (main)"""
    L = []
    w = L.append
    # (the C code's ranges of kinds -- masks from PISTOL_MASK on, the sniper's from SNIPER_MASK -- follow this order)
    assert [getattr(art, n) for n in BITMAPS] == list(art.BITMAPS)
    w("/* n64_hud_zoom_data.h: the zoomed views' tables, written by tools/n64/hudzoom/hud_zoom_gen.py from the art")
    w("(hud_zoom_art.py beside it). Do not edit: regenerate (with assets/hudzoom). */")
    w("#ifndef N64_HUD_ZOOM_DATA_H\n#define N64_HUD_ZOOM_DATA_H\n")
    w("/* the texture files' tables id (in their head): a file from other tables is refused */")
    w(TABLES_ID_LINE)
    w("/* a view's file: WIDESCREEN, 3-4 views; and its textures (_CORNER: 1-2 views' files only) */")
    w('#define ZOOM_FILE "rom:/hudzoom/zoom%d%d.bin"')
    w("enum { " + ", ".join(f"ZOOM_TEXTURE_{n}" for n in TEXTURES) + ", ZOOM_TEXTURES };")
    w("/* the bitmaps whose items are drawn, by the hash of their tag's name (32-bit FNV-1a), and each one's kind */")
    w("enum { " + ", ".join(f"ZOOM_BITMAP_{n}" for n in BITMAPS) + " };")
    tags = [(b, b) for b in art.BITMAPS] + sorted(art.ALIASES.items())
    hashes = [fnv1a(t) for t, _ in tags]
    assert len(set(hashes)) == len(hashes)
    w(f"#define ZOOM_NAMES {len(tags)}")
    w("static const uint32_t zoom_names[ZOOM_NAMES] = {")
    for (t, _), h in zip(tags, hashes):
        w(f"\t0x{h:08X}, /* {t} */")
    w("};")
    w("static const uint8_t zoom_name_kinds[ZOOM_NAMES] = {" +
      ", ".join(f"ZOOM_BITMAP_{BITMAPS[art.BITMAPS.index(k)]}" for _, k in tags) + "};")
    w("enum { " + ", ".join(f"ZOOM_ART_{a.upper()}" for a in art.ART) + ", ZOOM_ARTS };")
    w("/* Halo's item (its bitmap, sequence, frames, offset in its tag) -> the art, its aim pixel this far from the")
    w("   view's */")
    w("struct zoom_item { uint8_t bitmap, sequence, frame0, frame1; int16_t ox, oy; uint8_t art; int8_t dx, dy; };")
    w(f"#define ZOOM_ITEMS {len(art.ITEMS)}")
    w("static const struct zoom_item zoom_items[ZOOM_ITEMS] = {")
    for b, seq, f0, f1, (ox, oy), name, (dx, dy) in art.ITEMS:
        w(f"\t{{ZOOM_BITMAP_{BITMAPS[art.BITMAPS.index(b)]}, {seq}, {f0}, {f1}, {ox}, {oy}, ZOOM_ART_{name.upper()}, "
          f"{dx}, {dy}}},")
    w("};")
    w("/* an art in a set (full, split, full_ws, split_ws): its stored part's place in the atlas (texels), the aim")
    w("   pixel in the whole picture, how stored (ZOOM_WHOLE: as it is; _HALF: the left half, centre column")
    w("   included, drawn again mirrored; _QUARTER: the top-left quarter, drawn 4 times) */")
    w("enum { ZOOM_WHOLE, ZOOM_HALF, ZOOM_QUARTER };")
    w("struct zoom_art { uint8_t s, t, w, h, cx, cy, how; };")
    w("static const struct zoom_art zoom_arts[4][ZOOM_ARTS] = {")
    for name in SETS:
        w(f"\t{{ /* {name} */")
        for a in art.ART:
            e = [data.arts[(a, name)][k] for k in ("s", "t", "w", "h", "cx", "cy", "how")]
            assert all(0 <= v < 256 for v in e), (a, name, e)
            w(f"\t\t{{{', '.join(map(str, e))}}}, /* {a} */")
        w("\t},")
    w("};")
    w("/* a scope, at 1 player and 2-4 players, 4:3 and WIDESCREEN (hud_zoom_art.py zoom_view), in grid pixels from")
    w("   the aim pixel: the sniper window's outline rectangle (exclusive), its corner squares' size (the corner")
    w("   texture drawn into them), the rectangles darkened (x0, y0, x1, y1 exclusive; the outline's alpha 1, the")
    w("   dark lines' 2), the side frames' bar across, the ladder's half height and texel rows a line; the circle's")
    w("   half size */")
    w("struct zoom_scope { int8_t box[4], corner[2], rects[10][5], bar, top, step, circle[2]; };")
    w("static const struct zoom_scope zoom_scopes[2][2] = {")
    for views in data.views:
        cells = []
        for v in views:
            for k in ("box", "corner", "circle"):
                assert all(-128 <= x < 128 for x in v[k]), (k, v[k])
            assert len(v["rects"]) == 10 and all(-128 <= x < 128 for q in v["rects"] for x in q)
            rects = ", ".join("{%d, %d, %d, %d, %d}" % q for q in v["rects"])
            cells.append(f"{{{{{', '.join(map(str, v['box']))}}}, {{{v['corner'][0]}, {v['corner'][1]}}}, {{{rects}}}, "
                         f"{v['bar']}, {v['top']}, {v['step']}, {{{v['circle'][0]}, {v['circle'][1]}}}}}")
        w(f"\t{{{cells[0]},\n\t\t{cells[1]}}},")
    w("};")
    w("/* the scopes' alphas: the circle's outside (its texture's outer value as the combiner gives it, the texel")
    w("   times the primitive's 255: the RDP's (a x b + 128) >> 8), the sniper's outside, its window's outline, its")
    w("   dark lines (Halo's) */")
    alphas = {"SNIPER_OUT": art.SNIPER_DARK_OUT, "SNIPER_OUTLINE": art.SNIPER_DARK_OUTLINE,
              "SNIPER_LINES": art.SNIPER_DARK_LINES}
    alphas = {k: int(np.round(v * 255)) for k, v in alphas.items()}
    w(f"#define ZOOM_ALPHA_CIRCLE_OUT {(int(round(art.CIRCLE_OUT * 15)) * 17 * 255 + 128) >> 8}")
    for k, v in alphas.items():
        w(f"#define ZOOM_ALPHA_{k} {v}")
    # (the plain rectangles' alphas are the textures' own, as stored)
    # (the sniper's fills against its corner texels as the combiner gives them: the same 5-bit blend weight, or a
    # seam shows where a fill meets a corner -- the circle's 136 became 135, one 5-bit step darker in the fills)
    corner = data.corners[0].pixels()
    for v in (alphas["SNIPER_OUT"], alphas["SNIPER_OUTLINE"]):
        assert v in corner and ((v * 255 + 128) >> 8) >> 3 == v >> 3, v
    w("\n#endif")
    return L


def tables_id(data, lines):
    """16 bits of the SHA-1 of the header's text and every file's texels"""
    h = hashlib.sha1("\n".join(lines).encode())
    for textures in data.files.values():
        for t in filter(None, textures.values()):
            h.update(t.fmt.encode() + struct.pack(">HH", t.w, t.h) + t.pixels())
    return int(h.hexdigest()[:4], 16)


def write_fs(data, fs, ident):
    """hudzoom/zoom<WIDESCREEN><3-4 players>.bin: its length (u32), the tables id, count, then per texture: its place
    in TEXTURES (u16), format, (pad), width, height, stride (u16 each), (pad), offset (u32 from the file's start);
    the texels 8-byte aligned"""
    out = Path(fs) / "hudzoom"
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.bin"):
        old.unlink()
    for (wide, many), textures in data.files.items():
        kept = [(i, textures[n]) for i, n in enumerate(TEXTURES) if textures[n]]
        off = 8 + 16 * len(kept)
        entries = texels = b""
        for i, t in kept:
            entries += struct.pack(">HBBHHHHI", i, FMT_CODE[t.fmt], 0, t.w, t.h, t.stride, 0, off + len(texels))
            texels += t.pixels()
        name = f"zoom{wide}{many}.bin"
        size = (out / name).write_bytes(struct.pack(">IHH", off + len(texels), ident, len(kept)) + entries + texels)
        print(f"{name} {size} B")


def sheet_lines():
    """hud_reticle_art.py: each reticle at half size and in WIDESCREEN, and at half of either for split screen: its
    alphas (of 255), each with its rows, a row's leftmost pixel its lowest bit"""
    L = ['"""The reticles for the HUD\'s own sheets (hud_reticles.py), written by',
         'tools/n64/hudzoom/hud_zoom_gen.py --sheet from the drawings of hud_zoom_art.py',
         'beside it: do not edit. ART[name][pixels a native texel, across]: (the aim',
         "pixel's column, its row, ((alpha of 255, the rows, each pixel's column its",
         'bit, in hex), ...)), the faint parts first."""', "", "ART = {"]
    for name in (*(n for n in art.ART if n not in SHEET_LEAVES_OUT), *art.SHEET_R):
        L.append(f'    "{name}": {{')
        for across, setname in ((0.5, "full"), (0.375, "full_ws"), (0.25, "split"), (0.1875, "split_ws")):
            if across < 0.375 and name in art.NOT_HALVED:
                continue
            pixels = art.sheet_art(name, setname)
            left, top = min(x for x, _ in pixels), min(y for _, y in pixels)
            bottom = max(y for _, y in pixels)
            layers = []
            for alpha in sorted(set(pixels.values())):
                rows = [sum(1 << x - left for x, y in pixels if y == row and pixels[x, y] == alpha)
                        for row in range(top, bottom + 1)]
                layers.append(f'({round(alpha * 255)}, "{" ".join(f"{r:x}" for r in rows)}")')
            text = f"        {across}: ({-left}, {-top}, ({', '.join(layers)},)),"
            while len(text) > 116:
                cut = text.rindex(" ", 0, 115) + 1
                quoted = text[:cut].count('"') % 2
                L.append(text[:cut] + ('"' if quoted else ""))
                text = " " * 13 + ('"' if quoted else "") + text[cut:]
                if not quoted:
                    L[-1] = L[-1].rstrip()
            L.append(text)
        L.append("    },")
    return L + ["}"]


def fine_lines():
    """hud_reticle_fine.py: each reticle on each of hud_fine_art.py's grids, the part that is not another's mirror
    image"""
    L = ['"""The reticles for the HUD\'s finer pixels (hud_reticles.py), written by',
         'tools/n64/hudzoom/hud_zoom_gen.py --fine from the drawings of hud_fine_art.py',
         "beside it: do not edit. FINE[name][grid]: (the left column and the top row, in",
         "pixels from the aim point; the columns; whether the right half is the left one",
         "mirrored and the lower half the upper one, their middle column and row not",
         "twice: \"x\", \"xy\" or \"\"; the rows, each pixel's alpha a hex digit, zeros on the",
         'left left out)."""', "", "FINE = {"]
    for name in hud_fine_art.NAMES:
        L.append(f'    "{name}": {{')
        for grid in hud_fine_art.GRIDS:
            rows, left, top = hud_fine_art.picture(name, grid)
            columns, mirrored = len(rows[0]), ""
            if all(row == row[::-1] for row in rows):
                rows, mirrored = [row[:(columns + 1) // 2] for row in rows], "x"
                if rows == rows[::-1] and len(rows) % 2:
                    rows, mirrored = rows[:len(rows) // 2 + 1], "xy"
            L.append(f'        "{grid}": ({left}, {top}, {columns}, "{mirrored}",')
            line = ""
            for row in rows:
                word = "".join(f"{a:x}" for a in row).lstrip("0") or "0"
                if len(line) + len(word) > 98:
                    L.append(f'            "{line}"')
                    line = ""
                line += word + " "
            L.append(f'            "{line.rstrip()}"),')
        L.append("    },")
    return L + ["}"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fs")
    ap.add_argument("--header")
    ap.add_argument("--sheet")
    ap.add_argument("--fine")
    ap.add_argument("--soft-lines", action="store_true")
    a = ap.parse_args()
    data = Data()
    lines = header_lines(data)
    ident = tables_id(data, lines)
    if a.fs:
        write_fs(data, a.fs, ident)
    if a.header:
        Path(a.header).write_text("\n".join(f"#define ZOOM_TABLES_ID 0x{ident:04X}" if x == TABLES_ID_LINE else x
                                            for x in lines) + "\n")
    if a.sheet:
        Path(a.sheet).write_text("\n".join(sheet_lines()) + "\n")
    if a.fine:
        hud_fine_art.SOFT_LINES = a.soft_lines
        Path(a.fine).write_text("\n".join(fine_lines()) + "\n")
    print(f"tables id 0x{ident:04X}")


if __name__ == "__main__":
    main()
