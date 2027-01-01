"""Halo's HUD art drawn for the N64's own pixels (tools/n64/hud.py).

Halo's HUD is art for 480 lines; the N64 shows 240, and 320 or 640 pixels
across (three quarters of them in WIDESCREEN). An averaged half-size image
leaves a line one texel wide half transparent, closes a digit's holes and
runs a weapon's rounds together. Here an image's shape is drawn again at the
pixels it is shown at:

- shape(): an exact area raster, then: a line thinner than a pixel stays one
  pixel wide, a hole Halo's art has stays open, two lines that do not touch
  in Halo's art do not touch here (integrity), an area of a soft tone
  and a dim line keep their tone (soft_areas, strengths);
- meter(): a meter's parts (rounds, health cells, bars) one by one. Each
  pixel belongs to one part and has that part's fill order, so that a spent
  round leaves nothing. A row of rounds or cells has one whole-pixel pitch;
  rows of like rounds have one height and one gap;
- digits(): the ammunition counter's digits, each in its own rectangle, at
  320 across set by hand (DIGITS): there is no room for a raster's holes;
- hollow_bar(): the split screen heat bar's frame, 4 of Halo's 480 lines;
- range_label(): the motion tracker's range, set by hand;
- letter(): a character of the HUD's fonts, every one on the same lines;
  full_letter(): the same at 480 lines, where it is Halo's own.

Pillow and the standard library alone, as the rest of the converter. A mask
is a list of rows, each an int: bit x is column x.
"""

import math
import operator

from PIL import Image


# how this module draws, and hud_shield.py with it: one more with each change of
# what they draw. An image
# kept by an earlier conversion is used again only where this number, a part of
# its name, is the same (hud.py). Not the module's text: the ROM Builder's
# package has none
VERSION = 3


# ---------- masks


def mask_of(rows, threshold):
    """the texels of rows (lists of floats) at threshold or more"""
    out = []
    for row in rows:
        bits = 0
        for x, v in enumerate(row):
            if v >= threshold:
                bits |= 1 << x
        out.append(bits)
    return out


def columns(bits):
    """the columns set in a row, left to right"""
    while bits:
        low = bits & -bits
        yield low.bit_length() - 1
        bits ^= low


def count(mask):
    return sum(map(int.bit_count, mask))


def both(a, b):
    return list(map(operator.and_, a, b))


def grow(mask, width, diagonal=True):
    """the mask and its neighbours"""
    full = (1 << width) - 1
    across = [(r | r << 1 | r >> 1) & full for r in mask]
    ends = across if diagonal else mask
    out = []
    for y in range(len(mask)):
        out.append(across[y] | (ends[y - 1] if y else 0) | (ends[y + 1] if y + 1 < len(mask) else 0))
    return out


def parts(mask, width, diagonal=True, least=1):
    """the mask's connected parts of least texels or more, in the order of
    their first texel"""
    # the runs of each row, joined to the row above's they touch (above: a
    # run and what it reaches a row down); joined to: an earlier run's number
    runs, join, above = [], [], []

    def first(k):
        while join[k] != k:
            join[k] = k = join[join[k]]
        return k

    for y, row in enumerate(mask):
        here = []
        while row:
            run = row & ~(row + (row & -row))
            row ^= run
            k = len(runs)
            runs.append((y, run))
            join.append(k)
            for other, reach in above:
                if reach & run:
                    p, q = first(k), first(other)
                    join[max(p, q)] = min(p, q)
            here.append((k, run | run << 1 | run >> 1 if diagonal else run))
        above = here
    found = {}
    for k, (y, run) in enumerate(runs):
        found.setdefault(first(k), [0] * len(mask))[y] |= run
    return [part for part in found.values() if least == 1 or count(part) >= least]


def holes(mask, width, least=1):
    """the background's parts (4-connected) that do not reach the edge"""
    full = (1 << width) - 1
    edge = 1 | 1 << (width - 1)
    return [p for p in parts([~r & full for r in mask], width, False)
            if not p[0] and not p[-1] and not any(r & edge for r in p) and count(p) >= least]


def opened(mask, width, tall, wide):
    """the texels some tall x wide block of the mask holds"""
    height = len(mask)
    if tall <= 1 and wide <= 1:
        return list(mask)
    rows = []
    for r in mask:
        for _ in range(wide - 1):
            r &= r >> 1
        rows.append(r)
    out = [0] * height
    for y in range(height - tall + 1):
        block = -1
        for r in rows[y:y + tall]:
            block &= r
        if block > 0:
            wider = block
            for _ in range(wide - 1):
                wider |= wider << 1
            for k in range(y, y + tall):
                out[k] |= wider
    return out


# ---------- rasters


def spans(size_in, size_out, off=0):
    """for each of size_out pixels, the texels it covers and each one's
    share of it; the art moved off texels right or down"""
    f = size_in / size_out
    out = []
    for i in range(size_out):
        a, b = i * f - off, (i + 1) * f - off
        out.append([(j, (min(b, j + 1) - max(a, j)) / f)
                    for j in range(max(0, math.floor(a)), min(size_in, math.ceil(b))) if min(b, j + 1) > max(a, j)])
    return out


def centres(size_in, size_out, off=0):
    """the pixel that holds each texel's centre, None outside"""
    out = []
    for j in range(size_in):
        i = math.floor((j + 0.5 + off) * size_out / size_in)
        out.append(i if 0 <= i < size_out else None)
    return out


def area(rows, down, across):
    """rows (floats) by the area each pixel covers"""
    half = [[sum(row[j] * share for j, share in span) for span in across] for row in rows]
    width = len(across)
    out = []
    for span in down:
        line = [0.0] * width
        for j, share in span:
            row = half[j]
            for x in range(width):
                line[x] += row[x] * share
        out.append(line)
    return out


def shares(mask, down, across):
    """{(y, x): how much of the pixel a mask covers}, where it covers any"""
    out = {}
    for y, span in enumerate(down):
        rows = [(mask[j], share) for j, share in span if mask[j]]
        for x, cols in enumerate(across) if rows else ():
            v = sum(a * b for row, a in rows for i, b in cols if row >> i & 1)
            if v > 1e-9:
                out[(y, x)] = v
    return out


def onto(mask, down, across, height):
    """the pixels that hold a set texel's centre (centres)"""
    out = [0] * height
    for y, r in enumerate(mask):
        if r and down[y] is not None:
            bits = 0
            for x in columns(r):
                if across[x] is not None:
                    bits |= 1 << across[x]
            out[down[y]] |= bits
    return out


class Art:
    """an image's shape (rows of 0 to 1) and what it is made of: its strokes
    (parts of 3 texels or more at half its peak) and the holes in them, each
    stroke's number of holes (rings)"""

    def __init__(self, rows):
        self.rows, self.height, self.width = rows, len(rows), len(rows[0])
        self.peak = max(map(max, rows)) or 1.0
        self.mask = mask_of(rows, 0.5 * self.peak)
        self.strokes = parts(self.mask, self.width, True, 3)
        self.holes = holes(self.mask, self.width, 3)
        self.rings = [len(holes(s, self.width, 3)) for s in self.strokes]


class Raster:
    """an Art at height x width pixels, moved (oy, ox) texels: the area
    raster (area), what is solid (on) -- half covered, or on a line too thin
    for that -- and where each texel's centre falls"""

    def __init__(self, art, height, width, oy=0, ox=0, rows=None):
        rows = art.rows if rows is None else rows
        self.down, self.across = centres(art.height, height, oy), centres(art.width, width, ox)
        self.area = area(rows, spans(art.height, height, oy), spans(art.width, width, ox))
        self.on = mask_of(self.area, 0.5 * art.peak - 1e-7)
        mask = art.mask if rows is art.rows else mask_of(rows, 0.5 * art.peak)
        tall = math.ceil(art.height / height - 1e-6) + 1 if height < 0.999 * art.height else 1
        wide = math.ceil(art.width / width - 1e-6) + 1 if width < 0.999 * art.width else 1
        thin = [m & ~o for m, o in zip(mask, opened(mask, art.width, tall, wide))]
        self.on = [a | b for a, b in zip(self.on, self.place(thin))]

    def place(self, mask):
        return onto(mask, self.down, self.across, len(self.area))


def faults(art, on, feet, raster, width):
    """what a raster lost: strokes missing or broken, strokes that touch,
    holes closed. feet: each stroke's own pixels"""
    lost = touching = 0
    whole = parts(on, width)
    owners = [0] * len(whole)
    for foot in feet:
        drawn = both(on, foot)
        if not any(drawn) or len(parts(drawn, width)) > 1:
            lost += 1
        for k, part in enumerate(whole):
            owners[k] += any(both(part, foot))
    touching = sum(n - 1 for n in owners if n)
    shown = holes(on, width)
    closed = 0
    for hole in art.holes:
        place = raster.place(hole)
        k = next((k for k, h in enumerate(shown) if any(both(h, place))), None)
        if k is None:
            closed += 1
        else:
            shown.pop(k)
    return lost, touching, closed


def open_holes(art, raster, feet, down, across, width):
    """each hole of the art that the raster closed opened again: the pixel
    that holds most of it cleared, where no stroke breaks"""
    on = list(raster.on)
    pieces = [len(parts(both(on, f), width)) for f in feet]
    for hole in art.holes:
        share = shares(hole, down, across)
        place = [0] * len(on)
        for y, x in share:
            place[y] |= 1 << x
        if any(any(both(h, place)) for h in holes(on, width)):
            continue
        inside = sorted((p for p in share if on[p[0]] >> p[1] & 1), key=lambda p: -round(share[p], 6))
        for y, x in inside[:4]:
            tried = list(on)
            tried[y] &= ~(1 << x)
            if all(any(both(tried, f)) and len(parts(both(tried, f), width)) <= max(1, n)
                   for f, n in zip(feet, pieces)) and any(any(both(h, place)) for h in holes(tried, width)):
                on = tried
                pieces = [len(parts(both(on, f), width)) for f in feet]
                break
    return on


def pull_apart(on, shade, feet, width, rings):
    """a clear pixel between two strokes that touch: the pixels next to both
    cleared, the least covered first, while each stroke stays in one piece
    and keeps half its pixels. A frame cut open is still in one piece, joined
    the other way round: so a pixel whose loss leaves its stroke fewer holes
    (only counted; rings: how many each has in the art) moves one on, away
    from the other strokes, or stays. Only where this cannot part the two are
    they parted without regard to holes. (the mask, the feet)"""
    on, feet = list(on), [list(f) for f in feet]
    drawn = [both(on, f) for f in feet]
    start, pieces = [count(d) for d in drawn], [len(parts(d, width)) for d in drawn]

    def whole_still(mask, k, foot):
        own = both(mask, foot)
        return any(own) and len(parts(own, width)) <= max(1, pieces[k]) and count(own) >= 0.5 * start[k]

    def shut(mask, k, foot):
        return len(holes(both(mask, foot), width)) >= needed[k]

    def moved(y, x):
        """a pixel moved one on, to the most covered place; None: no room"""
        ways = []
        for k in pair:
            others = [0] * len(on)
            for j in range(len(feet)):
                if j != k:
                    others = [o | n for o, n in zip(others, both(on, feet[j]))]
            free = [~(o | n) for o, n in zip(on, grow(others, width))]
            ways += [(-round(shade[v][u], 6), k, v, u) for v, u in ((y, x + 1), (y, x - 1), (y + 1, x), (y - 1, x))
                     if feet[k][y] >> x & 1 and 0 <= v < len(on) and 0 <= u < width and free[v] >> u & 1]
        for _, k, v, u in sorted(ways):
            tried, foot = list(on), list(feet[k])
            tried[y] &= ~(1 << x)
            tried[v] |= 1 << u
            foot[v] |= 1 << u
            own = feet[:k] + [foot] + feet[k + 1:]
            if all(whole_still(tried, j, own[j]) and shut(tried, j, own[j]) for j in pair):
                return tried, own
        return None

    last, stuck, opened, left = None, set(), set(), 400
    while left:
        left -= 1
        whole = parts(on, width)
        inside = [{k for k, part in enumerate(whole) if any(both(part, f))} for f in feet]
        pair = next(((i, j) for i in range(len(feet)) for j in range(i + 1, len(feet))
                     if (i, j) not in stuck and inside[i] & inside[j]), None)
        if pair is None:
            break
        if pair != last:
            last, before = pair, (on, feet, left + 1)
            needed = {k: min(rings[k], len(holes(both(on, feet[k]), width))) for k in pair}
            if not any(needed.values()):
                opened.add(pair)
        a, b = (both(on, feet[k]) for k in pair)
        near_a, near_b = grow(a, width), grow(b, width)
        between = [o & ((p & q) | (r & s) | (q & s)) for o, p, q, r, s in zip(on, a, near_b, b, near_a)]
        between = sorted(((y, x) for y, r in enumerate(between) for x in columns(r)),
                         key=lambda p: round(shade[p[0]][p[1]], 6))
        for y, x in between:
            tried = list(on)
            tried[y] &= ~(1 << x)
            if all(whole_still(tried, k, feet[k]) for k in pair):
                way = (tried, feet) if pair in opened or all(shut(tried, k, feet[k]) for k in pair) else moved(y, x)
                if way:
                    on, feet = way
                    break
        else:
            if pair in opened:
                stuck.add(pair)
            else:
                opened.add(pair)
                on, feet, left = before
    return on, feet


def box_of(mask):
    """a mask's top, left, bottom and right (the last two past it)"""
    rows = [y for y, r in enumerate(mask) if r]
    bits = 0
    for r in mask:
        bits |= r
    return rows[0], (bits & -bits).bit_length() - 1, rows[-1] + 1, bits.bit_length()


def stamped(art, height, width, spine_only):
    """a regular row of like strokes (8 or more): one of them rastered, and
    stamped at each one's place rounded to whole pixels; the other strokes
    alone. (on, feet), or None"""
    down, across = height / art.height, width / art.width
    boxes = [box_of(s) for s in art.strokes]
    sizes = [(b[2] - b[0], b[3] - b[1]) for b in boxes]
    if not sizes:
        return None
    usual = max(sorted(set(sizes)), key=sizes.count)
    like = [i for i, z in enumerate(sizes) if abs(z[0] - usual[0]) <= 1 and abs(z[1] - usual[1]) <= 1]
    if len(like) < 8:
        return None

    def alone(i):
        near = grow(art.strokes[i], art.width)
        return [[v if near[y] >> x & 1 else 0.0 for x, v in enumerate(row)] for y, row in enumerate(art.rows)]

    top, left, bottom, right = boxes[like[0]]
    top, left = max(0, top - 1), max(0, left - 1)
    bottom, right = min(art.height, bottom + 1), min(art.width, right + 1)
    one = Art([row[left:right] for row in alone(like[0])[top:bottom]])
    tall, wide = max(1, round((bottom - top) * down)), max(1, round((right - left) * across))
    best = None
    for oy in range(max(1, math.ceil(1 / down - 1e-6))):
        for ox in range(max(1, math.ceil(1 / across - 1e-6))):
            r = Raster(one, tall, wide, oy, ox)
            spine = []
            for y, row in enumerate(r.on):
                spine.append(1 << max(columns(row), key=lambda x: (round(r.area[y][x], 6), -x)) if row else 0)
            for drawn, thin in ((r.on, 0), (spine, 1)):
                if spine_only and not thin:
                    continue
                key = faults(one, drawn, [r.place(s) for s in one.strokes], r, wide) + (thin, -count(drawn))
                if best is None or key < best[0]:
                    best = key, drawn
    full = (1 << width) - 1
    on, feet = [0] * height, []
    for i, b in enumerate(boxes):
        if i in like:
            y0, x0 = round(max(0, b[0] - 1) * down), round(max(0, b[1] - 1) * across)
            foot = [0] * height
            for y, r in enumerate(best[1]):
                if y0 + y < height:
                    foot[y0 + y] = r << x0 & full
        else:
            foot = Raster(art, height, width, rows=alone(i)).on
        feet.append(foot)
        on = [a | b for a, b in zip(on, foot)]
    return on, feet


# a soft area: blocks of so many texels a side, none under the first of the
# peak (less is never drawn solid) and none further than the second from
# another in its block; the mean of an area that touches is under the third
AREA_SIDE, AREA_LEAST, AREA_EVEN, AREA_MEAN = 4, 0.45, 0.2, 0.9


def soft_areas(art):
    """an Art's rows without its areas of a soft tone -- the motion sensor's
    disc, a sight's side bars, a panel that fades down -- and their edges: the
    lines in them and round them. None for an art without such an area"""
    n, least, even = AREA_SIDE, AREA_LEAST * art.peak, AREA_EVEN * art.peak
    flat = [0] * art.height
    for y in range(art.height - n + 1):
        for x in range(art.width - n + 1):
            block = [v for row in art.rows[y:y + n] for v in row[x:x + n]]
            if min(block) >= least and max(block) - min(block) <= even:
                for k in range(y, y + n):
                    flat[k] |= (1 << n) - 1 << x
    soft = [0] * art.height
    for part in parts(flat, art.width):
        if sum(art.rows[y][x] for y, r in enumerate(part) for x in columns(r)) < AREA_MEAN * art.peak * count(part):
            soft = [a | b for a, b in zip(soft, part)]
    if not any(soft):
        return None
    rest = [[0.0 if r >> x & 1 else v for x, v in enumerate(row)] for row, r in zip(art.rows, soft)]
    # (an edge: up to two texels past the area, no stronger than it)
    for y, near in enumerate(grow(grow(soft, art.width), art.width)):
        for x in columns(near & ~soft[y]):
            beside = [art.rows[j][i] for j in range(max(0, y - 2), min(art.height, y + 3))
                      for i in range(max(0, x - 2), min(art.width, x + 3)) if soft[j] >> i & 1]
            if art.rows[y][x] <= max(beside) + even:
                rest[y][x] = 0.0
    return rest


# a stroke with no texel over this of the peak (the dim ring of a reticle) is
# drawn as strong as its strongest texel
DIM = 0.6


def strengths(art, feet, height, width):
    """what a solid pixel of an Art's raster shows, of the art's peak"""
    out = [[0.0] * width for _ in range(height)]
    for stroke, foot in zip(art.strokes, feet):
        strongest = max(art.rows[y][x] for y, r in enumerate(stroke) for x in columns(r)) / art.peak
        for y, r in enumerate(foot):
            for x in columns(r):
                out[y][x] = max(out[y][x], strongest if strongest < DIM else 1.0)
    return [[v or 1.0 for v in row] for row in out]


def integrity(art, height, width, rest=None):
    """an Art's best raster at height x width: of each whole-texel phase the
    one that loses least, its touching strokes pulled apart or stamped one by
    one. Rows of 0 to 1: solid pixels 1 (strengths), a pixel cleared for a hole or
    a gap 0, soft parts as their area, under half. rest: soft_areas; a solid
    pixel in such an area is as strong as the area, but on a line in rest"""
    best = None
    for oy in range(max(1, math.ceil(art.height / height - 1e-6))):
        for ox in range(max(1, math.ceil(art.width / width - 1e-6))):
            r = Raster(art, height, width, oy, ox)
            feet = [r.place(s) for s in art.strokes]
            on = open_holes(art, r, feet, spans(art.height, height, oy), spans(art.width, width, ox), width)
            key = faults(art, on, feet, r, width) + (oy + ox,)
            if best is None or key < best[0]:
                best = key, r, on, feet, (oy, ox)
    key, raster, on, feet, place = best
    lost, homes = key[:3], feet
    if lost[1]:
        tried, own = pull_apart(on, raster.area, feet, width, art.rings)
        now = faults(art, tried, own, raster, width)
        if now < lost:
            on, lost, homes = tried, now, own
    for spine in (False, True) if lost[1] else ():
        stamps = stamped(art, height, width, spine)
        if stamps is None:
            break
        # (no pixel moves here: like strokes stay alike)
        tried, _ = pull_apart(stamps[0], raster.area, stamps[1], width, [0] * len(stamps[1]))
        now = faults(art, tried, stamps[1], raster, width)
        if now < lost:
            on, lost, homes = tried, now, feet
    strong, out = strengths(art, homes, height, width), []
    for y in range(height):
        out.append([strong[y][x] if on[y] >> x & 1 else 0.0 if raster.on[y] >> x & 1 else min(raster.area[y][x] / art.peak, 0.49)
                    for x in range(width)])
    if rest is None:
        return out
    oy, ox = place
    lines = Raster(art, height, width, oy, ox, rest)
    for foot, home in zip(feet, homes):
        # (a pixel that moved is a line's)
        lines.on = [n | o & h & ~f for n, o, h, f in zip(lines.on, on, home, foot)]
    across = spans(art.width, width, ox)
    for y, down in enumerate(spans(art.height, height, oy)):
        for x, right in enumerate(across):
            if lines.on[y] >> x & 1:
                if not raster.on[y] >> x & 1:
                    out[y][x] = strong[y][x]
            elif on[y] >> x & 1 and lines.area[y][x] < raster.area[y][x]:
                # (what the lines leave of the pixel, averaged)
                tones = [(a * b, art.rows[j][i]) for j, a in down for i, b in right if not rest[j][i]]
                out[y][x] = sum(a * v for a, v in tones) / sum(a for a, _ in tones) / art.peak
    return out


# ---------- images

# an image of more strokes than this is no HUD symbol (a grid, a noise): it
# keeps its average
MOST_STROKES = 400


def shape(source, sprite):
    """sprite (source at the sprite's size, averaged; premultiplied) with
    its shape -- the alpha, an opaque image's brightness -- by integrity, its
    colours scaled with it"""
    source = source.convert("RGBA")
    width, height = source.size
    channels = [list(c.getdata()) for c in source.split()]
    opaque = min(channels[3]) == 255
    flat = [max(p) for p in zip(*channels[:3])] if opaque else channels[3]
    if max(flat) <= 5:
        return sprite
    art = Art([[v / 255 for v in flat[y * width:(y + 1) * width]] for y in range(height)])
    if len(art.strokes) > MOST_STROKES:
        return sprite
    W, H = sprite.size
    texels = list(sprite.convert("RGBA").getdata())
    wanted = [v * art.peak * 255 for row in integrity(art, H, W, soft_areas(art)) for v in row]
    have = [max(p[:3]) if opaque else p[3] for p in texels]
    # (a pixel with no colour of its own: the art's brightest)
    fill = [max((p[c] / h for p, h in zip(texels, have) if h), default=0.0) for c in range(3)]
    out = []
    for p, h, v in zip(texels, have, wanted):
        colour = [c / h for c in p[:3]] if h else [0.0] * 3 if opaque or v <= 0.5 else fill
        out.append(tuple(min(255, round(c * v)) for c in colour) + (p[3] if opaque else min(255, round(v)),))
    made = Image.new("RGBA", (W, H))
    made.putdata(out)
    return made


def own_texels(source, made, boxes, across, draw):
    """made, a picture of several sprites (their rectangles: boxes) drawn again
    as one, without the neighbours' ink in each sprite's first column and row.
    Where a rectangle begins inside a texel, that texel can have it, and the
    game draws the texel with this sprite (n64_hud.c: from the one the corner
    lies in, as many as the rectangle holds): a stray dot. No more ink stays
    there than the sprite has drawn alone (draw), unless another sprite is
    drawn with that texel too"""
    source = source.convert("RGBA")
    if source.getchannel("A").getextrema()[0] == 255:
        return made
    places = []
    for left, top, right, bottom in boxes:
        x, y = math.floor(left * across + 0.02), math.floor(top / 2 + 0.02)
        places.append((x, y, min(made.width, x + max(1, math.floor((right - left) * across + 0.02))),
                       min(made.height, y + max(1, math.floor((bottom - top) / 2 + 0.02)))))
    made = made.copy()
    for box, (x0, y0, x1, y1) in zip(boxes, places):
        shared = [(x0, y) for y in range(y0, y1) if box[0] * across - x0 > 0.03]
        shared += [(x, y0) for x in range(x0, x1) if box[1] / 2 - y0 > 0.03]
        shared = [(x, y) for x, y in shared if sum(a <= x < c and b <= y < d for a, b, c, d in places) == 1]
        if shared:
            alone = Image.new("RGBA", source.size, (0, 0, 0, 0))
            alone.paste(source.crop(box), box[:2])
            alone = draw(alone)
            for at in shared:
                made.putpixel(at, min(made.getpixel(at), alone.getpixel(at), key=lambda texel: texel[3]))
    return made


# ---------- meters: the fill order in the intensity, the shape in the alpha

# a health cell's inside against its outline (and that of the health's cross and
# the vehicle's wrench). Halo's art has 127 of 255; at the N64's pixels, with an
# outline a whole pixel wide, that reads as an empty box
INSIDE = 0.85


class Meter:
    """one sprite rectangle of a meter: its texels' fill order and shape,
    and what is drawn of it, height x width pixels"""

    def __init__(self, order, cover, across, down):
        self.order, self.cover, self.across, self.down = order, cover, across, down
        self.high, self.wide = len(cover), len(cover[0])
        self.height = max(1, math.floor(self.high * down + 1e-6))
        self.width = max(1, math.floor(self.wide * across + 1e-6))
        self.fill = [[0.0] * self.width for _ in range(self.height)]
        self.shown = [[0.0] * self.width for _ in range(self.height)]
        self.peak = max(map(max, cover))

    def put(self, x, y, order, shape):
        if 0 <= x < self.width and 0 <= y < self.height:
            self.fill[y][x], self.shown[y][x] = order, shape


def median(values):
    values = sorted(values)
    n = len(values)
    return (values[n // 2] + values[(n - 1) // 2]) / 2


def meter_parts(m, step=10):
    """the meter's parts: neighbouring texels whose fill orders differ by at
    most step (two rounds that touch in Halo's art are two parts: their
    orders jump by 12 or more; a bar's runs by about 2 a texel, 9 at its
    end)"""
    left = {(y, x) for y in range(m.high) for x in range(m.wide) if m.cover[y][x] >= 0.4 * m.peak}
    out = []
    for first in sorted(left):
        if first not in left:
            continue
        left.discard(first)
        stack, texels = [first], [first]
        while stack:
            y, x = stack.pop()
            for yy in (y - 1, y, y + 1):
                for xx in (x - 1, x, x + 1):
                    if (yy, xx) in left and abs(m.order[yy][xx] - m.order[y][x]) <= step:
                        left.discard((yy, xx))
                        stack.append((yy, xx))
                        texels.append((yy, xx))
        if len(texels) >= 3:
            ys, xs = [t[0] for t in texels], [t[1] for t in texels]
            out.append({"texels": set(texels), "y0": min(ys), "y1": max(ys) + 1, "x0": min(xs), "x1": max(xs) + 1,
                        "order": median([m.order[y][x] for y, x in texels])})
    return out


def rows_of(found):
    """the rows of 8 like parts or more (one top, one height, one width),
    each left to right, and the parts in none"""
    rows, used = [], set()
    for i, p in enumerate(found):
        if i in used:
            continue
        tall, wide = p["y1"] - p["y0"], p["x1"] - p["x0"]
        like = [j for j, q in enumerate(found) if j not in used and abs(q["y0"] - p["y0"]) <= 1 and
                abs(q["y1"] - q["y0"] - tall) <= 1 and abs(q["x1"] - q["x0"] - wide) <= 2]
        if len(like) >= 8:
            used.update(like)
            rows.append(sorted((found[j] for j in like), key=lambda q: q["x0"]))
    return rows, [p for i, p in enumerate(found) if i not in used]


def row_places(rows, down, height):
    """each row's top and height in pixels, a clear line between two. Rows of
    like rounds (heights a quarter apart at most: the assault rifle's 7, 8
    and 7 lines) have one height, the least, and one gap: halved one by one
    they were 3, 4 and 3 lines tall"""
    order = sorted(range(len(rows)), key=lambda r: rows[r][0]["y0"])
    places, tall = {}, {}
    last = None
    for r in order:
        y0, y1 = min(p["y0"] for p in rows[r]), max(p["y1"] for p in rows[r])
        tall[r] = y1 - y0
        h = max(2, int((y1 - y0) * down))
        t = round(y0 * down)
        if last is not None:
            t = max(t, last + 1)
        t = min(t, height - h)
        places[r] = (t, h)
        last = t + h
    if len(rows) > 1 and max(tall.values()) <= 1.25 * min(tall.values()):
        h = min(places[r][1] for r in order)
        first, end = places[order[0]][0], sum(places[order[-1]])
        pitch = max(h + 1, round((end - first - h) / (len(rows) - 1)))
        first = max(0, min(first, height - pitch * (len(rows) - 1) - h))
        places = {r: (first + pitch * k, h) for k, r in enumerate(order)}
    return places


def slope(points):
    """the least squares line's slope through (y, x) points"""
    n = len(points)
    my, mx = sum(p[0] for p in points) / n, sum(p[1] for p in points) / n
    return sum((y - my) * (x - mx) for y, x in points) / sum((y - my) ** 2 for y, _ in points)


def draw_rounds(m, found, rows):
    """rows of rounds: each row one whole-pixel pitch, and where Halo's is
    under 3 pixels, groups of five (2 pixels a round, wider between the
    groups); each round at least a clear pixel from the next"""
    places = row_places(rows, m.down, m.height)
    every = set().union(*(p["texels"] for p in found))
    for r, row in enumerate(rows):
        top, tall = places[r]
        n = len(row)
        # each round's middle and width a line (the other rounds' texels left
        # out: some strokes touch), its lean in texels a line
        middles, widths, leans, lines = [], [], [], []
        for p in row:
            near = {(y + a, x + b) for y, x in p["texels"] for a in (-1, 0, 1) for b in (-1, 0, 1)}
            mine = []
            for y in range(p["y0"], p["y1"]):
                line = [(x, m.cover[y][x] / m.peak) for x in range(m.wide)
                        if (y, x) in near and ((y, x) in p["texels"] or (y, x) not in every)]
                total = sum(v for _, v in line)
                if any(v > 0.05 for _, v in line):
                    mine.append((y, sum((x + 0.5) * v for x, v in line) / total, total))
            middles.append(sum(s[1] for s in mine) / len(mine))
            widths.append(sum(s[2] for s in mine) / len(mine))
            lines += [s[0] + 0.5 for s in mine]
            if len(mine) > 2:
                leans.append(slope([(s[0], s[1]) for s in mine]))
        pitch = (middles[-1] - middles[0]) / (n - 1)
        start = sum(c - pitch * k for k, c in enumerate(middles)) / n
        wide, lean = sum(widths) / n, sum(leans) / len(leans) if leans else 0.0
        step = pitch * m.across
        # (the strokes lean: drawn a part of a line higher or lower than
        # Halo's, they stand that much further across)
        moved = lean * m.across * ((top + tall / 2) / m.down - sum(lines) / len(lines))
        a_line = lean * (row[0]["y1"] - row[0]["y0"]) / max(1, tall) * m.across
        if step < 3 - 1e-6:
            pixels, group = 1, max(0, round((step * (n - 1) - 2 * (n - 1)) / max(1, n // 5 - 1)))
            at = [2 * k + k // 5 * group for k in range(n)]
        else:
            whole = round(step)
            pixels = min(max(1, round(wide * m.across)), whole - 1)
            at = [k * whole for k in range(n)]
        left = round(start * m.across + moved + (step * (n - 1) - at[-1]) / 2 - pixels / 2)
        for k, p in enumerate(row):
            for y in range(tall):
                x0 = left + at[k] + round(a_line * (y - (tall - 1) / 2))
                for x in range(x0, x0 + pixels):
                    m.put(x, top + y, p["order"], 1.0)


def cell_places(m, found, row, top, tall, lean, left, right):
    """a row of cells' lefts and their one width: whole pixels, one clear gap
    (two at 640 across), the row's length the nearest to Halo's that stays in
    the rectangle, a clear pixel from the row's other parts (the cross, the
    wrench) and no further right than Halo's own (the shield bar's tail stands
    there), about Halo's own middle"""
    n, gap = len(row), 2 if m.across >= 0.7 and m.width >= 0.99 * m.wide else 1
    others = [p for p in found if not any(p is q for q in row) and
              p["y1"] * m.down > top and p["y0"] * m.down < top + tall]
    low = max([0] + [math.ceil(p["x1"] * m.across) + 1 for p in others if p["x1"] * m.across <= left + 1])
    high = min([m.width] + [math.floor(p["x0"] * m.across) - 1 for p in others if p["x0"] * m.across >= right - 1])
    for pitch in sorted(range(gap + 2, 16), key=lambda p: (round(abs(n * p - gap - (right - left)), 2), -p)):
        total = n * pitch - gap
        wanted = (left + right - total) / 2
        for start in sorted(range(m.width), key=lambda v: abs(v - wanted)):
            if start >= low and start + total <= min(high, math.ceil(right)) and start + min(lean) >= 0 and \
                    start + total + max(lean) <= m.width:
                return [start + pitch * k for k in range(n)], pitch - gap
            if abs(start - wanted) > 3:
                break
    return None


def draw_cells(m, found, rows):
    """rows of health cells: an outline a pixel wide, the inside at INSIDE"""
    for row in rows:
        y0, y1 = min(p["y0"] for p in row), max(p["y1"] for p in row)
        tall = max(3, round((y1 - y0) * m.down))
        top = min(math.floor(y0 * m.down + 0.5), m.height - tall)

        def edges(p, y):
            y = min(max(y, p["y0"]), p["y1"] - 1)
            line = [x for t, x in p["texels"] if t == y]
            return min(line), max(line) + 1

        lean = sum((edges(p, y1 - 1)[0] - edges(p, y0)[0]) / max(1, y1 - 1 - y0) for p in row) / len(row)
        a_line = lean * (y1 - y0) / tall * m.across
        moved = [round(a_line * (y - (tall - 1) / 2)) for y in range(tall)]
        middle = (y0 + y1) // 2
        left, right = edges(row[0], middle)[0] * m.across, edges(row[-1], middle)[1] * m.across
        placed = cell_places(m, found, row, top, tall, moved, left, right)
        if placed is None:
            # (no even row fits: each cell where Halo has it)
            for p in row:
                draw_single(m, p, True)
            continue
        for x0, p in zip(placed[0], row):
            for y in range(tall):
                a, b = x0 + moved[y], x0 + moved[y] + placed[1]
                for x in range(a, b):
                    m.put(x, top + y, p["order"], 1.0 if y in (0, tall - 1) or x in (a, b - 1) else INSIDE)


def draw_single(m, part, cells):
    """a part of its own (a bar, a cartridge, a rocket, the cross): solid
    where half covered, its fill order its texels' mean, one value where the
    part has one"""
    solid = {(y, x): m.order[y][x] for y, x in part["texels"]}
    down, across = spans(m.high, m.height), spans(m.wide, m.width)
    if m.high * m.down > m.height + 1e-6 or m.wide * m.across > m.width + 1e-6:
        # (a rectangle of an odd size: its last half pixel not drawn)
        down = [[(j, max(0.0, min((i + 1) / m.down, j + 1) - max(i / m.down, j)) * m.down) for j in
                 range(math.floor(i / m.down), min(m.high, math.ceil((i + 1) / m.down)))] for i in range(m.height)]
        across = [[(j, max(0.0, min((i + 1) / m.across, j + 1) - max(i / m.across, j)) * m.across) for j in
                   range(math.floor(i / m.across), min(m.wide, math.ceil((i + 1) / m.across)))] for i in range(m.width)]
    low, high = min(solid.values()), max(solid.values())
    drawn = {}
    for y, rows in enumerate(down):
        for x, cols in enumerate(across):
            total = weight = 0.0
            for j, a in rows:
                for i, b in cols:
                    if (j, i) in solid:
                        total += a * b
                        weight += a * b * solid[(j, i)]
            if total >= 0.5 - 1e-7:
                drawn[(y, x)] = part["order"] if high - low <= 6 else weight / total
    # (a line of one stray pixel, two at 640 across, at a part's top or
    # bottom, on a line of many: the rim of the sniper rifle's cartridges)
    lines = {}
    for y, x in drawn:
        lines.setdefault(y, []).append(x)
    for y, inner in ((min(lines, default=0), 1), (max(lines, default=0), -1)):
        if 1 <= len(lines.get(y, ())) <= max(1, round(2 * m.across)) and len(lines.get(y + inner, ())) >= 8:
            for x in lines[y]:
                del drawn[(y, x)]
    halves = sum(0.4 < m.cover[y][x] < 0.6 for y, x in part["texels"])
    hollow = cells and halves > 0.2 * len(part["texels"])
    for (y, x), order in drawn.items():
        if m.shown[y][x] == 0:
            inner = hollow and all((y + a, x + b) in drawn for a, b in ((-1, 0), (1, 0), (0, -1), (0, 1)))
            m.put(x, y, order, INSIDE if inner else 1.0)


def alike(found):
    """the groups of like rounds in no row of 8 (the sniper rifle's, the
    rockets), and the parts in none. A round may be parts of one fill order
    side by side: a cartridge's case and its tip"""
    joined = []
    for p in sorted(found, key=lambda p: (p["x0"], p["y0"])):
        for q in joined:
            if abs(p["order"] - q["order"]) <= 2 and 0 <= p["x0"] - q["x1"] <= 2 and \
                    p["y0"] < q["y1"] and q["y0"] < p["y1"]:
                q["texels"] = q["texels"] | p["texels"]
                q["parts"].append(p)
                q["x1"], q["y0"], q["y1"] = p["x1"], min(p["y0"], q["y0"]), max(p["y1"], q["y1"])
                break
        else:
            joined.append(dict(p, parts=[p]))
    groups = []
    for p in sorted(joined, key=lambda p: p["order"]):
        p["form"] = {(y - p["y0"], x - p["x0"]) for y, x in p["texels"]}
        for group in groups:
            if len(group[0]["form"] ^ p["form"]) * 10 <= len(p["form"]):
                group.append(p)
                break
        else:
            groups.append([p])
    return [g for g in groups if len(g) > 1], [p for g in groups if len(g) == 1 for p in g[0]["parts"]]


def draw_alike(m, group):
    """like rounds: the first drawn as it lies, and that at each one's place,
    about Halo's own middle"""
    # (cut out from whole pixels at every scale to whole pixels)
    p = group[0]
    top, left = p["y0"] // 2 * 2, p["x0"] // 8 * 8
    high, wide = (p["y1"] - top + 3) // 2 * 2, (p["x1"] - left + 15) // 8 * 8

    def cut(rows, outside):
        return [[rows[y][x] if (y, x) in p["texels"] else outside for x in range(left, left + wide)]
                for y in range(top, top + high)]

    one = Meter(cut(m.order, 0), cut(m.cover, 0.0), m.across, m.down)
    draw_single(one, dict(p, texels={(y - top, x - left) for y, x in p["texels"]}), False)
    drawn = [(y, x) for y in range(one.height) for x in range(one.width) if one.shown[y][x]]
    if not drawn:
        return
    top, left = min(y for y, _ in drawn), min(x for _, x in drawn)
    tall, long = max(y for y, _ in drawn) + 1 - top, max(x for _, x in drawn) + 1 - left
    for p in group:
        y0 = math.floor((p["y0"] + p["y1"]) / 2 * m.down - tall / 2 + 0.5)
        x0 = math.floor((p["x0"] + p["x1"]) / 2 * m.across - long / 2 + 0.5)
        y0, x0 = max(0, min(y0, m.height - tall)), max(0, min(x0, m.width - long))
        for y, x in drawn:
            m.put(x0 + x - left, y0 + y - top, p["order"], one.shown[y][x])


def whole(boxes, width, height):
    """sprite rectangles in whole texels, cut to their image, without those
    that have nothing of it (a map author's)"""
    cut = ((max(0, round(a)), max(0, round(b)), min(width, round(c)), min(height, round(d))) for a, b, c, d in boxes)
    return tuple(box for box in cut if box[0] < box[2] and box[1] < box[3])


def meter(source, across, boxes):
    """a meter image (RGBA: the fill order, the shape) at across of its
    width and half its height, one sprite rectangle at a time (boxes, in its
    texels; none: the image is one)"""
    source = source.convert("RGBA")
    width, height = source.size
    red, _, _, alpha = (list(c.getdata()) for c in source.split())
    W, H = round(width * across), round(height * 0.5)
    fill, shown = [[0.0] * W for _ in range(H)], [[0.0] * W for _ in range(H)]
    for box in boxes or [(0, 0, width, height)]:
        x0, y0, x1, y1 = box
        m = Meter([red[y * width + x0:y * width + x1] for y in range(y0, y1)],
                  [[v / 255 for v in alpha[y * width + x0:y * width + x1]] for y in range(y0, y1)], across, 0.5)
        if m.peak < 0.02:
            continue
        found = meter_parts(m)
        rows, rest = rows_of(found)
        cells = any(sum(0.4 < m.cover[y][x] < 0.6 for y, x in p["texels"]) > 0.25 * len(p["texels"]) for p in found)
        if rows:
            (draw_cells if cells else draw_rounds)(m, found, rows)
        groups, rest = ([], rest) if cells else alike(rest)
        for group in groups:
            draw_alike(m, group)
        for p in rest:
            draw_single(m, p, cells)
        # (the quad's first pixel shows the texel at the floor of the
        # rectangle's corner: n64_hud.c)
        X, Y = math.floor(x0 * across), math.floor(y0 * 0.5)
        for y in range(min(m.height, H - Y)):
            for x in range(min(m.width, W - X)):
                if m.shown[y][x] > shown[Y + y][X + x]:
                    fill[Y + y][X + x], shown[Y + y][X + x] = m.fill[y][x], m.shown[y][x]
    made = Image.new("RGBA", (W, H))
    made.putdata([(min(255, round(o)),) * 3 + (min(255, round(s * 255)),)
                  for a, b in zip(fill, shown) for o, s in zip(a, b)])
    if HEAT_BAR in boxes:
        made = heat_bar_lines(made)
    return made


# ---------- the split screen's heat bar

# its rectangle on the ammunition meters' image: 4 of its 10 lines are the bar
HEAT_BAR = (0, 78, 130, 88)


def heat_bar_lines(made):
    """the split screen's heat bar, 2 lines, made the 3 of its frame
    (hollow_bar)"""
    width = made.width
    row = made.crop((0, 40, width, 41))
    bar = made.crop((0, 39, width, 42))
    if made.crop((0, 39, width, 40)).getchannel("A").getextrema()[1] and \
            not made.crop((0, 42, width, 44)).getchannel("A").getextrema()[1]:
        made.paste(bar, (0, 40))
        made.paste(Image.new("RGBA", row.size), (0, 39))
    return made


def hollow_bar(source, sprite, across):
    """the heat bar's frame: Halo's is 4 of 480 lines, 2 at 240, where no
    inside is left; a hollow frame of 3 lines, Halo's ends and slant"""
    source = source.convert("RGBA")
    alpha = source.getchannel("A")
    width, height = source.size
    peak = alpha.getextrema()[1]
    texels = list(alpha.getdata())
    lines = [[x for x in range(width) if texels[y * width + x] > 0.3 * peak] for y in range(height)]
    lines = [line for line in lines if line]
    if not lines:
        return sprite
    top, low = ((round(line[0] * across), round((line[-1] + 1) * across)) for line in (lines[0], lines[-1]))
    pixels = list(sprite.getdata())
    colour = max(pixels, key=lambda p: p[3])[:3]
    made = Image.new("RGBA", sprite.size, colour + (0,))
    ink = colour + (peak,)
    for x in range(top[0], top[1]):
        made.putpixel((x, 0), ink)
    for x in range(low[0], low[1]):
        made.putpixel((x, 2), ink)
    made.putpixel(((top[0] + low[0]) // 2, 1), ink)
    made.putpixel(((top[1] + low[1] + 1) // 2 - 1, 1), ink)
    return made


# ---------- the motion tracker's range

# Halo's pictures of the tracker, one player's and split screen's (the CRC-32 of
# their RGBA texels): "15m" in the lower left corner, 8 of 480 lines high. At
# 240 the 5 was a 6 or an 8 and the m a block
TRACKERS = ("227cfe37", "c6db492c")
# the label at each set's pixels across for one of Halo's units, 5 lines
RANGE = {
    1.0: "..##..#######......... .###..##.............. ..##..######...######. ..##......##...##.#.## ..##..#####....##.#.##",
    0.75: "..##.######....... .###.##........... ..##.#####..#####. ..##....##..#.#.## ..##.####...#.#.##",
    0.5: ".#.###...... ##.#........ .#.##..####. .#...#.#.#.# .#.##..#.#.#",
}
# as strong as its dark edge is: beside and over a stroke, and at a corner
RANGE_EDGE = 217, 102


def range_label(made, across):
    """the tracker's picture with its range drawn again (RANGE), a dark edge
    round it; at 320 across WIDESCREEN has the one of 4:3"""
    rows = RANGE[max(across, 0.5)].split()
    far, width, height = 2 if across > 0.5 else 1, made.width, made.height
    made = made.copy()
    made.paste((255, 255, 255, 0), (0, height - 5, round(36 * across * 0.5) + 2, height))
    ink = {(x, height - 5 + y) for y, row in enumerate(rows) for x, c in enumerate(row) if c == "#"}
    edge = {}
    for x, y in ink:
        for dx in range(-far, far + 1):
            for dy in (-1, 0, 1):
                at = x + dx, y + dy
                if 0 <= at[0] < width and at[1] < height and at not in ink:
                    edge[at] = max(edge.get(at, 0), RANGE_EDGE[bool(dy) and abs(dx) == far])
    for at, strength in edge.items():
        made.putpixel(at, (0, 0, 0, strength))
    for at in ink:
        made.putpixel(at, (255, 255, 255, 255))
    return made


# ---------- the ammunition counter

# its digits at 320 across, 6 lines, strokes a pixel wide, upright (Halo's
# lean is one pixel there: a step in a digit's middle that closed the gap to
# the next): 4 pixels wide and set 5 apart, 3 and 4 in WIDESCREEN
# (n64_hud_digit_pitch, n64_hud.c)
DIGITS = {
    0.5: ("#### #..# #..# #..# #..# ####", "...# ...# ...# ...# ...# ...#", "#### ...# ...# #### #... ####",
          "#### ...# .### ...# ...# ####", "#..# #..# #### ...# ...# ...#", "#### #... #### ...# ...# ####",
          "#### #... #### #..# #..# ####", "#### ...# ...# ...# ...# ...#", "#### #..# #### #..# #..# ####",
          "#### #..# #..# #### ...# ####"),
    0.375: ("### #.# #.# #.# #.# ###", "##. .#. .#. .#. .#. ###", "### ..# ..# ### #.. ###", "### ..# .## ..# ..# ###",
            "#.# #.# ### ..# ..# ..#", "### #.. ### ..# ..# ###", "### #.. ### #.# #.# ###", "### ..# ..# ..# ..# ..#",
            "### #.# ### #.# #.# ###", "### #.# #.# ### ..# ###"),
}
# each digit's rectangle on the sheet, by its corner; a digit's first column
# in it
DIGIT_AT = {(0, 0): 1, (18, 0): 2, (36, 0): 3, (54, 0): 9, (108, 0): 8,
            (34, 12): 4, (71, 12): 5, (107, 12): 6, (0, 24): 0, (18, 24): 7}
DIGIT_LEFT = {0.5: 2, 0.375: 1}
# Halo's units (its digits: 9) from one digit to the next at 320 across: 5
# pixels, 4 in WIDESCREEN
DIGIT_PITCH = (10, 11)


def digits_known(boxes):
    """whether a counter's sheet has every digit's rectangle where Halo's has"""
    return set(DIGIT_AT) <= {box[:2] for box in boxes}


def digits(source, across, boxes):
    """the counter's sheet (premultiplied): each character by integrity in
    its own rectangle, 320 across the digits by hand"""
    source = source.convert("RGBA")
    width, height = source.size
    texels = list(source.getdata())
    W, H = round(width * across), height // 2
    out = [(0, 0, 0, 0)] * (W * H)
    for box in boxes:
        x0, y0, x1, y1 = box
        cell = [texels[y * width + x0:y * width + x1] for y in range(y0, y1)]
        peak = max((p[3] for row in cell for p in row), default=0) / 255
        if peak < 0.02:
            continue
        wide, tall = max(1, math.floor((x1 - x0) * across + 1e-6)), max(1, math.floor((y1 - y0) / 2 + 1e-6))
        if across in DIGITS and (x0, y0) in DIGIT_AT:
            left = DIGIT_LEFT[across]
            made = [[0.0] * wide for _ in range(tall)]
            for y, row in enumerate(DIGITS[across][DIGIT_AT[(x0, y0)]].split()):
                for x, c in enumerate(row):
                    if y < tall and left + x < wide:
                        made[y][left + x] = float(c == "#")
        else:
            made = integrity(Art([[p[3] / 255 for p in row] for row in cell]), tall, wide)
        ink = [p for row in cell for p in row if p[3] / 255 > 0.5 * peak]
        solid = sum(p[3] for p in ink)
        colour = [min(1.0, sum(p[c] for p in ink) / solid) for c in range(3)]
        X, Y = math.floor(x0 * across), y0 // 2
        for y in range(min(tall, H - Y)):
            for x in range(min(wide, W - X)):
                v = made[y][x] * peak * 255
                out[(Y + y) * W + X + x] = tuple(round(c * v) for c in colour) + (round(v),)
    made = Image.new("RGBA", (W, H))
    made.putdata(out)
    return made


# ---------- the HUD's fonts


def line_rows(ascent, descent):
    """a line's pixels above and below the baseline, which stands on a pixel
    row's edge"""
    up = ascent + ascent % 2
    return up // 2, (descent + descent % 2) // 2


def openings(mask, width, least=2):
    """what tells a letter from another: the background between its strokes,
    in parts of least texels or more -- ink on both sides of it in its row,
    or over and under it in its column. (part, whether it is a hole: closed
    all round) each"""
    full = (1 << width) - 1
    over, under, seen = [], [], 0
    for r in mask:
        over.append(seen)
        seen |= r
    seen = 0
    for r in reversed(mask):
        under.append(seen)
        seen |= r
    under.reverse()
    between = []
    for y, r in enumerate(mask):
        sides = (1 << r.bit_length()) - 1 & ~((r & -r) - 1) if r else 0
        between.append((sides | over[y] & under[y]) & ~r & full)
    closed = holes(mask, width)
    # (a hole and a bay that touch at a corner are two)
    shut = [0] * len(mask)
    for hole in closed:
        shut = [a | b for a, b in zip(shut, hole)]
    return [(part, True) for part in closed if count(part) >= least] + \
        [(part, False) for part in parts([b & ~c for b, c in zip(between, shut)], width, False, least)]


# the small letters and the digits of Halo's small HUD font at 320 across, by
# hand: three pixels for a letter seven texels wide (five for m and w), four
# lines (b d f h i j k l t and the digits one over them, g j p q y one under).
# By any rule a, e, s and x were one block, 4 a d. So were a, e and s on their
# four lines at 640 across; in WIDESCREEN the capitals that three pixels hold
# with no room to spare
SMALL_LETTERS = {
    "a": "##. .## #.# ###", "b": "#.. ##. #.# #.# ##.", "c": ".## #.. #.. .##", "d": "..# .## #.# #.# .##",
    "e": ".#. #.# ##. .##", "f": ".## .#. ### .#. .#.", "g": ".## #.# #.# .## ##.", "h": "#.. ##. #.# #.# #.#",
    "i": "# . # # #", "j": ".# .. .# .# .# #.", "k": "#.. #.# ##. ##. #.#", "l": "# # # # #",
    "m": "####. #.#.# #.#.# #.#.#", "n": "##. #.# #.# #.#", "o": "### #.# #.# ###", "p": "##. #.# #.# ##. #..",
    "q": ".## #.# #.# .## ..#", "r": "#.# ##. #.. #..", "s": ".## ##. .## ##.", "t": ".#. ### .#. .#. .##",
    "u": "#.# #.# #.# .##", "v": "#.# #.# #.# .#.", "w": "#.#.# #.#.# #.#.# .#.#.", "x": "#.# .#. .#. #.#",
    "y": "#.# #.# #.# .## ##.", "z": "### ..# #.. ###",
    "0": "### #.# #.# #.# ###", "1": ".#. ##. .#. .#. .#.", "2": "### ..# ### #.. ###", "3": "### ..# .## ..# ###",
    "4": "#.# #.# ### ..# ..#", "5": "### #.. ### ..# ###", "6": "### #.. ### #.# ###", "7": "### ..# ..# .#. .#.",
    "8": "### #.# ### #.# ###", "9": "### #.# ### ..# ###",
}
HAND_SET = {"small": {
    1.0: {"a": ".#####. ..##### ##...## .######", "e": ".#####. ##...## #####.. .######",
          "s": ".###### ###.... ....### ######."},
    0.75: {"a": ".###. ..### ##.## .####", "e": ".###. ##.## ###.. .####", "s": ".#### ###.. ..### ####.",
           "S": ".#### ##... .###. ...## ####."},
    0.5: {**SMALL_LETTERS, "A": ".##. #..# #..# #### #..#", "B": "###. #..# ###. #..# ###.",
          "R": "###. #..# ###. #.#. #..#", "Z": "#### ..#. .#.. #... ####"},
    0.375: {**SMALL_LETTERS, "A": ".#. #.# ### #.# #.#", "B": "##. #.# ##. #.# ##.", "R": "##. #.# ##. #.# #.#",
            "Z": "### ..# .#. #.. ###", "G": ".## #.. #.# #.# .##", "M": "#.# ### ### #.# #.#", "N": "#..# ##.# #.## #..# #..#",
            "Q": "### #.# #.# ### ..#", "W": "#.# #.# ### ### #.#"},
}, "large": {
    0.5: {"l": "# # # # # # #", "A": ".###. ##.## #...# #...# ##### #...# #...#",
          "B": "####. #..## #..## ####. #..## #..## ####.", "R": "####. #..## #..## ####. #.##. #..## #...#",
          "Z": "##### ...## ..##. ..#.. .##.. ##... #####"},
    0.375: {"A": ".##. #..# #..# #..# #### #..# #..#", "B": "###. #..# #..# ###. #..# #..# ###.",
            "R": "###. #..# #..# ###. #.#. #..# #..#", "Z": "#### ...# ..#. .##. .#.. #... ####",
            "f": ".## .#. ### .#. .#. .#. .#.", "m": "##### #.#.# #.#.# #.#.# #.#.#"},
}}


# the reticle's warnings (No Ammo, Reload): each sprite's rectangle on the
# sheet by its corner, its words a line each; and the letters they need
# besides the small ones, the narrow r and t with which the longest fit
WARNINGS = {(0, 0): "Battery Depleted", (0, 27): "Low Battery", (0, 54): "No Ammo", (0, 79): "Low Ammo",
            (42, 54): "No Grenades", (42, 79): "Reload", (49, 27): "No Fuel", (56, 0): "No Weapon",
            (77, 27): "Low Fuel"}
WARNING_LETTERS = {
    **SMALL_LETTERS, "r": "## #. #. #.", "t": "#. ## #. #. .#",
    "A": ".#. #.# ### #.# #.#", "B": "##. #.# ##. #.# ##.", "D": "##. #.# #.# #.# ##.", "F": "### #.. ##. #.. #..",
    "G": ".## #.. #.# #.# .##", "L": "#.. #.. #.. #.. ###", "N": "#..# ##.# #.## #..# #..#", "R": "##. #.# ##. #.# #.#",
    "W": "#...# #...# #.#.# #.#.# .#.#.",
}


def warnings_known(boxes):
    """whether a sheet has Halo's warnings where Halo has them"""
    return set(WARNINGS) <= {box[:2] for box in boxes}


def warnings(source, made, boxes):
    """the warnings' sheet at half size (made: shape's, straight), its words by hand:
    each line centred in its rectangle, five lines of pixels and one between"""
    peak = max(p[3] for p in source.convert("RGBA").getdata())
    made = made.copy()
    for box in boxes:
        x0, y0, x1, y1 = box
        if (x0, y0) not in WARNINGS:
            continue
        left, top, wide = x0 // 2, y0 // 2, (x1 - x0) // 2
        for y in range(top, min(made.height, (y1 + 1) // 2)):
            for x in range(left, min(made.width, left + wide)):
                made.putpixel((x, y), (0, 0, 0, 0))
        for k, word in enumerate(WARNINGS[x0, y0].split()):
            letters = [(c, WARNING_LETTERS[c].split()) for c in word]
            x = left + max(0, wide - sum(len(rows[0]) + 1 for _, rows in letters) + 1) // 2
            for c, rows in letters:
                y = top + 6 * k + 1 + (c in "acegmnopqrsuvwxyz")
                for v, row in enumerate(rows):
                    for u, bit in enumerate(row):
                        if bit == "#" and x + u < made.width and y + v < made.height:
                            made.putpixel((x + u, y + v), (255, 255, 255, peak))
                x += len(rows[0]) + 1
    return made


def hand_letter(font, character, advance, across):
    """a hand-set character of the large or small font (its advance) at across
    of its width, as letter gives one; None: not by hand"""
    rows = HAND_SET[font].get(across, {}).get(character, "").split()
    if not rows:
        return None
    return [[255 * (c == "#") for c in row] for row in rows], 0, len(rows) - (character in "gjpqy"), \
        max(math.floor(advance * across + 0.5), len(rows[0]) + 1)


def full_letter(glyph, across):
    """a character of a font tag as letter gives one, at Halo's own 480 lines:
    its pixels and its place as Halo has them. across: 1, or WIDESCREEN's
    three quarters, averaged; there it stands where its strokes are the
    sharpest, half a pixel from its place at most, a clear column after it"""
    advance, width, height, ox, oy, data = glyph
    advance = max(1, math.floor(advance * across + 0.5))
    if not width or not height or not any(data):
        return [], 0, 0, advance
    best = None
    for move in (0,) if across == 1 else [i / 8 - 0.5 for i in range(8)]:
        left = math.floor(move - ox * across)
        # (where the texels' borders are, in pixels)
        borders = [move - ox * across - left + x * across for x in range(width + 1)]
        rows = []
        for y in range(height):
            row = [0.0] * math.ceil(borders[-1] - 1e-9)
            for v, a, b in zip(data[y * width:(y + 1) * width], borders, borders[1:]):
                for x in range(int(a), min(len(row), math.ceil(b))):
                    row[x] += v * max(0, min(b, x + 1) - max(a, x))
            rows.append([round(v) for v in row])
        key = sum(v * v for row in rows for v in row), -abs(move)
        if best is None or key > best[0]:
            best = key, rows, left
    _, rows, left = best
    return rows, left, oy, advance if across == 1 else max(advance, left + len(rows[0]) + 1)


def edged(rows):
    """a letter's pixels (its coverage, 0-255) with a dark edge around them, for
    an IA4 atlas: (intensity 0-7 from the edge's colour to the letter's, opaque)
    a pixel, a pixel more on each side. The edge has no corners; above the
    letter it is a little of the letter's colour, so that a line's top is soft"""
    wide = len(rows[0]) + 2 if rows else 0
    ink = [[0] * wide] + [[0, *(round(round(v / 17) * 7 / 15) for v in row), 0] for row in rows] + [[0] * wide]
    solid = [[False] * wide] + [[False, *(v > 8 for v in row), False] for row in rows] + [[False] * wide]

    def at(x, y):
        return 0 <= y < len(solid) and 0 <= x < wide and solid[y][x]

    return [[(ink[y][x], True) if at(x, y) else
             (2, True) if at(x, y + 1) and not at(x, y - 1) else
             (0, at(x - 1, y) or at(x + 1, y) or at(x, y - 1) or at(x, y + 1))
             for x in range(wide)] for y in range(len(solid) if rows else 0)]


def runs(bits):
    """how many separate runs a row has"""
    return (bits & ~(bits << 1)).bit_count()


def opened_letter(art, r, on, rows, down, across, width):
    """a letter's pixels (on) with its openings kept -- the hole and the bay
    that make an e, the two bays that make an s, the gap under an i's dot --
    no hole of its own making, its whole width and height, and as many
    strokes in each row and column as the font has there (the two arms of a
    v), by the pixels least wrong by the ink they cover. rows: the pixel rows
    that may have ink. (the pixels, how wrong they are)"""
    height = len(on)
    turned = [sum((row >> x & 1) << y for y, row in enumerate(art.mask)) for x in range(art.width)]
    row_runs = [{runs(art.mask[j]) for j, _ in span} for span in down]
    column_runs = [{runs(turned[i]) for i, share in span if share * len(span) > 0.5} for span in across]
    places = []
    for part, closed in openings(art.mask, art.width):
        share = shares(part, down, across)
        place = [0] * height
        for (y, x), v in share.items():
            if v >= 0.4 * max(share.values()):
                place[y] |= 1 << x
        places.append((place, closed))
    own_holes, own_parts = sum(closed for _, closed in places), len(parts(art.mask, art.width, True, 2))
    ink = [[min(1.0, v / art.peak) for v in row] for row in r.area]
    left, right = box_of(art.mask)[1::2]
    size = min(width, max(1, round((right - left) * width / art.width)))
    # (padded: a clear pixel at the raster's edge is open)
    wider = (1 << width + 2) - 1

    def wrong(mask):
        """(what is lost or made up, the ink wrongly set or clear)"""
        if not any(mask):
            return 100, 0
        clear = [wider] + [~(m << 1) & wider for m in mask] + [wider]
        found = parts(clear, width + 2, False)
        outside = [q >> 1 for q in found[0][1:-1]]
        inside = [[q >> 1 for q in part[1:-1]] for part in found[1:]]
        lost = 2 * max(0, len(inside) - own_holes) + 3 * abs(len(parts(mask, width)) - own_parts)
        for place, closed in places:
            if closed:
                lost += 3 * (not any(any(both(part, place)) for part in inside))
            else:
                lost += 3 * (not any(both(outside, place)))
        left, right = box_of(mask)[1::2]
        lost += 0.75 * abs(right - left - size) + 1.5 * sum(not mask[y] and max(ink[y]) >= 0.5 for y in rows)
        lines = [(runs(m), row_runs[y]) for y, m in enumerate(mask)]
        lines += [(runs(sum((m >> x & 1) << y for y, m in enumerate(mask))), column_runs[x]) for x in range(width)]
        lost += 0.5 * sum(min((abs(n - k) for k in known), default=0) for n, known in lines)
        return lost, 1.5 * sum(1 - ink[y][x] if mask[y] >> x & 1 else ink[y][x]
                               for y in range(height) for x in range(width))

    # (one pixel changed, or two close together, while that puts more right
    # than it covers wrongly)
    free = [(y, x) for y in rows for x in range(width) if 0.05 < ink[y][x] < 0.97]
    best = (1000, 0), on
    for start in (on, mask_of(ink, 0.35), mask_of(ink, 0.65)):
        now = wrong(start), start
        while now[0][0]:
            tried = []
            for k, (y, x) in enumerate(free):
                one = list(now[1])
                one[y] ^= 1 << x
                tried.append((wrong(one), one))
                for v, u in free[k + 1:]:
                    if v - y < 3 and abs(u - x) < 3:
                        two = list(one)
                        two[v] ^= 1 << u
                        tried.append((wrong(two), two))
            least = min(tried, default=now, key=lambda c: sum(c[0]))
            if sum(least[0]) > sum(now[0]) - 0.2:
                break
            now = least
        best = min(best, now, key=lambda c: sum(c[0]))
        if not best[0][0]:
            break
    return best[1], sum(best[0])


def letter(ascent, descent, glyph, across):
    """a character of a font tag (advance, width, height, origin x and y,
    8-bit coverage) at across of its width and half its height. Every
    character is drawn in the font's whole line, so that all baselines, tops
    and cross strokes are on the same rows, and has a clear column after it.
    (rows of coverage, the first column's place from the pen, the first
    row's height over the baseline, the advance in pixels)"""
    advance, width, height, ox, oy, data = glyph
    advance = max(1, math.floor(advance * across + 0.5))
    if not width or not height or not any(data):
        return [], 0, 0, advance
    up, down = line_rows(ascent, descent)
    lines, top = 2 * (up + down), 2 * up - oy
    best = None
    fit = max(1, math.ceil((width + max(0, 1 / across - 1)) * across))
    for move in range(max(1, math.ceil(1 / across - 1e-6))):
        wide = max(width + move, round(fit / across))
        box = [[0.0] * wide for _ in range(lines)]
        for y in range(height):
            if 0 <= top + y < lines:
                box[top + y][move:move + width] = [v / 255 for v in data[y * width:(y + 1) * width]]
        # (a row with much less ink than the ones over and under it: the gap
        # under a dot, a clear line of pixels)
        ink, gaps = [sum(row) for row in box], set()
        for y in range(1, lines - 1):
            if ink[y] < 0.4 * min(ink[y - 1], ink[y + 1]):
                box[y] = [0.0] * wide
                gaps.add(y // 2)
        art = Art(box)
        W = max(1, round(wide * across))
        r = Raster(art, up + down, W)
        # (a row of the line the letter covers by half or more is drawn, one
        # it covers less is clear: the first and last rows of every letter
        # alike. Such a row with nothing in it -- the top of C, of 6 -- has
        # its strongest pixels)
        full = [max(row) >= 0.5 * art.peak for row in box]
        for y in range(up + down):
            if not full[2 * y] and not full[2 * y + 1]:
                r.on[y] = 0
            elif not r.on[y] and max(r.area[y]) > 0.1 * art.peak:
                r.on[y] = mask_of([r.area[y]], 0.75 * max(r.area[y]))[0]
        if not any(r.on):
            continue
        to = spans(lines, up + down), spans(wide, W), W
        if across > 0.5:
            feet = [r.place(s) for s in art.strokes]
            on = [0 if y in gaps else row for y, row in enumerate(open_holes(art, r, feet, *to))]
            key = faults(art, on, feet, r, W)
        else:
            lit = [y for y in range(up + down) if full[2 * y] or full[2 * y + 1]]
            on, wrong = opened_letter(art, r, r.on, lit, *to)
            left, right = box_of(on)[1::2]
            key = round(wrong + 0.5 * max(0, right - left + 1 - advance), 3),
        y0, x0, y1, x1 = box_of(on)
        key += x1 - x0, move
        if best is None or key < best[0]:
            # (soft pixels only inside the ink's box: the column between two
            # letters stays clear)
            rows = [[255 if on[y] >> x & 1 else 0 if r.on[y] >> x & 1 or not (full[2 * y] or full[2 * y + 1]) else
                     round(min(r.area[y][x] / art.peak, 0.49) * 255 * 0.6) for x in range(x0, x1)]
                    for y in range(y0, y1)]
            best = key, rows, up - y0
    if best is None:
        return [], 0, 0, advance
    _, rows, above = best
    left = max(0, math.floor(ox * across + 0.5)) if across > 0.99 else 0
    return rows, left, above, max(advance, left + len(rows[0]) + 1)
