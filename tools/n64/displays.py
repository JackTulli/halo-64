"""The displays on the first-person weapons (port/n64/src/n64_weapon_details.c).

Some of Halo's weapons have a screen that the player reads: the assault rifle's
number of rounds and compass, the sniper rifle's moving trace and dial, the
plasma rifle's heat gauge, the plasma pistol's ring of charge, the fuel rod
gun's bars of battery and heat. Their shaders pick a frame of a bitmap from the
weapon's function values (numeric), slide a map by one, mix several maps that
move with the time, or light the part of a map that is under such a value
(meter), which a model's batch on the N64 cannot do (models.py). Each weapon's display is written here,
small, and models.py leaves its parts out of the model:

    fx/<map>.dsp
        header (16 bytes): 'N64W', u16 version, u16 display count, 8 bytes 0
        five displays (20 bytes each; the rest 0), or six: u16 the
            first-person model's tag index, u8 its kind (0 the assault rifle's,
            1 the sniper rifle's, 2 a gauge), u8 0, u32 the CRC-32 of its data
            with the small and with the large pictures, their sizes
    fx/dsp-<CRC-32>.bin
        a display's data, small or large, which the maps share: what is
            below, then the pictures, a rifle's I4, in one column 16 texels
            (8 bytes) wide

(Version 3 had the data in the map's own file, after the displays, the offsets
in place of the CRC-32s: the program reads it still.)

The rifle's (RIFLE): its three forms' colours (u32 RGBA, none and full each):
on the weapon, upright with 4x6 digits and with 3x5 digits; the nodes of the
four parts (the tens, the ones, the needle, the cross and the round); the
parts' places in the two upright forms, from the middle of the digits; each
form's 19 pictures (ten digits, the needle's eight frames, the cross and the
round), 4 bytes each: texels across, rows down / 2, the width (under 0:
mirrored) and height drawn; the parts' four corners in their nodes' spaces.
A picture on the weapon lies from the middle of its first texel to the middle
of its last, so that the filter takes nothing of its neighbours. Its pictures:

    small: ten digits 16x12, the needle's first five frames 16x8 (the others
        are mirrored), the cross and the round 16x12 (on their side, as Halo's
        bitmap has them), then for views so small
        that a digit is a few pixels, point sampled on whole pixels: ten
        digits 4x6 (four a row), ten 3x5 in rows of 6 (five a row), the
        needle's eight frames 5x5 in rows of 6 (three a row), the cross and
        the round 7x3 in 4 rows
    large (480 lines): digits 16x24, needles 16x16, the cross and the round
        16x24

The sniper rifle's (SNIPER): four pictures' tiles (u16 their place in texture
memory, u8 bytes a row, the mask across, the width and height, u16 0); seven
motions (u32 Halo's periodic function, f32 its period (s), phase (s), scale
and what is added to it): the places across of the trace's three layers (the band, the trace, the trace again) and the angles in degrees of the dial's
four (ring, spot, spot, ring); the nodes of the trace and the dial (u8, u16
0); their corners, the trace's six (two mirrored halves that share an
edge, as a fan) and the dial's four; the corners' places in the pictures (u
and v less 0.5). Its pictures: the trace's band 32x8 and the trace 64x16 (both
repeat across), the dial's ring 16x16 and its spot 8x8, the large ones twice
that each way; their words are laid as the RDP wants them after a load 8 bytes
wide (_column_words).

A gauge (GAUGE): Halo's meter shader, whose map holds in each texel the value
from which it is lit. Its picture has 16 colours a part (CI4; CI8 where a weapon
has more parts, 16 of the palette each) and for each of STEPS values a palette,
so that the RDP draws it in one pass, whatever its value: what is read is one
palette a part. A colour is open (0) or solid: a texel that Halo's strokes cover
in part has the weapon's colour mixed in. The PC maps' flamethrower has digits
too: a digit's ten values are ten palettes of 32 colours, which stand for groups
of texels that are lit by the same values. First u8 the weapon's functions of
four parts, the meters' before the digits' (the ones, the tens, the hundreds),
the number of parts and of digits among them, the node of its mesh, the numbers
of points and triangles (the digits' last, two each), the picture's width and
height, the texels of the digit farthest to the left (s, t, width, height) and
from one digit to the next, u16 the offsets of the triangles (three u8 points
each), of the picture and of the palettes (a meter's STEPS after the one's
before it, then the digits'), and what the digits count to; f32 the digits'
height at a distance of 1 at rest, their middle's place; u8 the steps of tiny3d's
depth that it is drawn nearer than the weapon, 7 bytes 0; then the points, tiny3d's packed pairs, as in the models (models.py).

The PC maps' fuel rod gun's two bars are such parts too: Halo adds a map's light
to the weapon, and slides the map with the battery's age or with the heat, so a
texel is open where its light is none at a value. The battery has 30 colours: of
two parts, the second without triangles.
"""

import math
import os
import struct
import zlib
from pathlib import Path

from PIL import Image, ImageChops

from .bitmaps import bitmap_images, decode
from .kept import kept

MAGIC, VERSION = b"N64W", 4
# the displays that the file holds, and its room for them where there are fewer
DISPLAYS, ROOM = 6, 5
RIFLE_KIND, SNIPER_KIND, GAUGE_KIND = range(3)
DISPLAY = struct.Struct(">HBx4I")
FILE_BYTES = 16 + ROOM * DISPLAY.size
RIFLE = struct.Struct(">6I4B16b228s48f")
CELL = struct.Struct(">BBbb")
SNIPER = struct.Struct(">32s140s4B30f20f")
TILE = struct.Struct(">H4B2x")
MOTION = struct.Struct(">I4f")
PARTS, POINTS, STEPS = 4, 70, 32
GAUGE = struct.Struct(">16B4H4fB7x")
# what the RDP's texture memory has for a picture with a palette
PICTURE_BYTES = 2048
# what Halo's numeric shaders of the rifle count to, as the program does
# (n64_weapon_details.c rifle_draw)
ROUNDS, HEADINGS = 60, 8
CHICAGO, CHICAGO_MAP = "ShaderTransparentChicago", "ShaderTransparentChicagoMap"
METER = "ShaderTransparentMeter"

# the shaders of a display's parts, by the end of their tags' names (the last
# of the rifle's is left out: a faint line pattern, 9 of 255 on average in
# Halo, over the whole glass)
RIFLE_PARTS = ("compass", "ar data", "numbers", "icons")
SNIPER_PARTS = ("sniper rifle screen", "sniper rifle subscreen")

# what the cells hold of Halo's bitmaps (u0, v0, u1, v1): the digits' strokes,
# with room for the filter in the small ones; the cross and the round
DIGIT_SMALL = (8 / 64, 5 / 64, 56 / 64, 57 / 64)
DIGIT_LARGE = (15 / 64, 7 / 64, 47 / 64, 55 / 64)
WHOLE = (0.0, 0.0, 1.0, 1.0)
MARK = (0.5, 0.0, 1.0, 1.0)
# Halo's digits are outlines with a dimmer inside: in the small cells the
# stroke is one, as bright inside as this share of the brightest
STROKE = 0.45

# the digits where a view has a few pixels for one (made by hand: averaged or
# filtered, Halo's lose a stroke here and there as the weapon moves)
DIGITS_4X6 = """
1111 0010 1111 1111 1001 1111 1111 1111 1111 1111
1001 0110 0001 0001 1001 1000 1000 0001 1001 1001
1001 0010 0001 0111 1001 1111 1111 0010 1111 1001
1001 0010 1111 0001 1111 0001 1001 0010 1001 1111
1001 0010 1000 0001 0001 0001 1001 0010 1001 0001
1111 0111 1111 1111 0001 1111 1111 0010 1111 1111
"""
DIGITS_3X5 = """
111 010 111 111 101 111 111 111 111 111
101 110 001 001 101 100 100 001 101 101
101 010 111 111 111 111 111 001 111 111
101 010 100 001 001 001 101 001 101 001
111 111 111 111 001 111 111 001 111 111
"""
# the needle, Halo's drop: up and up to the left, the rest turned from these
# (Halo's frames go on counter-clockwise)
DROP_UP = "00100 01010 10001 10001 01110"
DROP_UP_LEFT = "11100 11010 10001 01001 00110"
MARK_7X3 = "1010011 0100111 1010011"
# the upright forms' parts (the tens, the ones, the needle over them, the
# cross and the round under them) from the pixel between the digits, which is
# in the middle of their height
PLACES = (((-4, -3), (1, -3), (-2, -10), (-3, 4)), ((-3, -2), (1, -2), (-2, -8), (-3, 4)))
# the colours of the large pictures, of the small ones on the weapon and of the
# upright ones: with them the strokes on the glass are as Halo's, their mean
# colour (58, 157, 195) -- brighter where the filter takes some of a stroke, and
# the large pictures' intensity raised as well. (Halo adds the display's light
# to the glass, which the RDP's blender cannot: it wraps past white)
COLOUR_LARGE, COLOUR_SMALL, COLOUR_UPRIGHT = 0x5AE3FF00, 0x42B4E000, 0x3A9DC300
LARGE_GAIN = 1.15
# the gauges by weapon: the sizes of the small and the large picture, the colour
# of the weapon under it (Halo adds the gauge's light to it); where it is a
# screen, the shader and the colour of the words printed on it
GAUGES = {"plasma rifle": ((64, 32), (128, 32), (0.06, 0.08, 0.18)),
          "plasma pistol": ((32, 32), (64, 64), (0.34, 0.42, 0.64)),
          "flamethrower": ((64, 32), (64, 32), (0.0, 0.09, 0.15), "ft decals", (0.8, 0.8, 0.8))}
# the PC maps' flamethrower: its parts' shaders, its digits' colours on the
# screen (as a model's texture has them, and of the 4x6 ones), their height on
# the screen at a distance of 1, at rest
PANEL_DIGITS, PANEL_HEAT = "ft numbers", "ft heat_display"
PANEL_LIGHT, PANEL_UPRIGHT, PANEL_HIGH = (1.2, 1.3, 1.3), (0.46, 0.72, 0.82), 0.0307
# the PC maps' fuel rod gun's bars: their parts' shaders, their colours
CANNON = {"fp_plasmacannon_ammo_display": 30, "fp_plasmacannon_heat_display": 15}
# tiny3d's steps of depth that a gauge is nearer than the weapon (as the models'
# layers), and one on a screen, whose glass is not quite flat on the N64; the
# fuel rod gun's bars lie in a hollow, before which the N64's fewer triangles
# go straight on (55 steps at most in its six forms, 4 mm)
NEARER, NEARER_SCREEN, NEARER_BARS = 2, 14, 60
# a texel covered less than this is left open; one of a bar's with less light
LEAST_COVER, LEAST_LIGHT = 0.2, 0.04
# how far a gauge's mesh of fewer triangles may be from Halo's, of its size
MESH_ERROR = 0.01


def _maps(converter, shader):
    """a chicago shader's maps: [(bitmap tag, {field: value})]"""
    fields, size = converter.f(CHICAGO_MAP), converter.defs.size(CHICAGO_MAP)
    count, pointer = converter.block(shader.address + converter.f(CHICAGO)["maps"])
    maps = []
    for i in range(max(0, min(count, 4))):
        raw = converter.map.read(pointer + i * size, size)
        values = {name: struct.unpack_from("<f", raw, fields[name])[0]
                  for name in ("map u scale", "map v scale", "map u offset", "map v offset", "map rotation",
                               "u animation period", "u animation phase", "u animation scale",
                               "rotation animation period", "rotation animation phase", "rotation animation scale")}
        for name in ("u animation function", "rotation animation function"):
            values[name] = struct.unpack_from("<H", raw, fields[name])[0]
        maps.append((converter.map.tag(struct.unpack_from("<I", raw, fields["map"] + 12)[0]), values))
    return maps


def _first_map(converter, shader):
    """the bitmap tag of a chicago shader's first map, None without one (a
    map's own weapon may have none)"""
    return next((bitmap for bitmap, _ in _maps(converter, shader)), None)


def _frames(converter, bitmap, channel):
    """a bitmap's frames as L images: the brightest of the colours, or the
    alpha"""
    out = []
    for image in bitmap_images(converter.map, bitmap, converter.defs) if bitmap is not None else []:
        r, g, b, a = decode(converter.map, image, 4096).convert("RGBA").split()
        out.append(a if channel == "A" else ImageChops.lighter(ImageChops.lighter(r, g), b))
    return out


def _cell(image, window, size, gain=1.0):
    """the window of an L image averaged to size, times gain"""
    w, h = image.size
    box = (window[0] * w, window[1] * h, window[2] * w, window[3] * h)
    return image.point(lambda v: min(255, round(v * gain))).resize(size, Image.BOX, box=box)


def _i4(image):
    """an L image's texels (its width even)"""
    levels = [(v * 15 + 127) // 255 for v in image.getdata()]
    return bytes(levels[i] << 4 | levels[i + 1] for i in range(0, len(levels), 2))


def _column(cells, rows):
    """small pictures [((x, y), rows of 0 and 1, intensity)] in a column 16
    wide"""
    levels = [0] * (16 * rows)
    for (x, y), picture, level in cells:
        for j, row in enumerate(picture):
            for i, on in enumerate(row):
                levels[(y + j) * 16 + x + i] = level * on
    return bytes(levels[i] << 4 | levels[i + 1] for i in range(0, len(levels), 2))


def _pictures(text):
    """a line of pictures one beside the other, each row a line of the text"""
    rows = [line.split() for line in text.split("\n") if line]
    return [[[int(c) for c in row[i]] for row in rows] for i in range(len(rows[0]))]


def drops():
    """the needle's eight frames, 5x5"""
    up, up_left = ([[int(c) for c in row] for row in text.split()] for text in (DROP_UP, DROP_UP_LEFT))
    left = [list(row) for row in zip(*up)]
    mirrored = [[row[::-1] for row in picture] for picture in (up_left, left)]
    return [up, up_left, left, up_left[::-1], up[::-1], mirrored[0][::-1], mirrored[1], mirrored[0]]


def rifle_pictures(digits, needles, mark):
    """(small, large) from Halo's frames (L images): ten digits, eight
    needles, the picture whose right half is the cross and the round"""
    peak = max(image.getextrema()[1] for image in [*digits, *needles, mark]) / 255.0
    whole, solid = LARGE_GAIN / peak, 1.0 / (peak * STROKE)
    small = b"".join([_i4(_cell(d, DIGIT_SMALL, (16, 12), solid)) for d in digits] +
                     [_i4(_cell(n, WHOLE, (16, 8), solid)) for n in needles[:5]] +
                     [_i4(_cell(mark, MARK, (16, 12), solid))])
    small += _column([((d % 4 * 4, d // 4 * 6), p, 15) for d, p in enumerate(_pictures(DIGITS_4X6))] +
                     [((d % 5 * 3, 18 + d // 5 * 6), p, 15) for d, p in enumerate(_pictures(DIGITS_3X5))] +
                     [((f % 3 * 5, 30 + f // 3 * 6), p, 15) for f, p in enumerate(drops())] +
                     [((0, 48), [[int(c) for c in row] for row in MARK_7X3.split()], 7)], 52)
    large = b"".join([_i4(_cell(d, DIGIT_LARGE, (16, 24), whole)) for d in digits] +
                     [_i4(_cell(n, WHOLE, (16, 16), whole)) for n in needles[:5]] +
                     [_i4(_cell(mark, MARK, (16, 24), whole))])
    return small, large


def rifle_cells(digit, needle):
    """where the rifle's pictures are in their column, by form: each (s, t / 2,
    width, height); the digits' and the needles' rows (the cross and the round
    as a digit)"""
    def frame(f):
        t = (10 * digit + (8 - f if f > 4 else f) * needle) // 2
        return (15, t, -15, needle - 1) if f > 4 else (0, t, 15, needle - 1)

    whole = [(0, d * digit // 2, 15, digit - 1) for d in range(10)] + [frame(f) for f in range(8)]
    whole.append((0, (10 * digit + 5 * needle) // 2, 15, digit - 1))
    first = 11 * digit + 5 * needle
    few = [(f % 3 * 5, (first + 30 + f // 3 * 6) // 2, 5, 5) for f in range(8)] + [(0, (first + 48) // 2, 7, 3)]
    return [whole, [(d % 4 * 4, (first + d // 4 * 6) // 2, 4, 6) for d in range(10)] + few,
            [(d % 5 * 3, (first + 18 + d // 5 * 6) // 2, 3, 5) for d in range(10)] + few]


def _column_words(data, at, pitch):
    """a picture's rows of pitch bytes for a place in texture memory where the
    whole column is loaded 8 bytes a row: the RDP turns the halves of every
    second row's words about, as it loads them and as it reads them"""
    out = bytearray()
    for i in range(0, len(data), 8):
        word = data[i:i + 8]
        out += word[4:] + word[:4] if ((at + i) // 8 ^ i // pitch) & 1 else word
    return bytes(out)


def _solve(rows, values):
    """least squares, three unknowns"""
    a = [[sum(r[i] * r[j] for r in rows) for j in range(3)] + [sum(r[i] * v for r, v in zip(rows, values))]
         for i in range(3)]
    for i in range(3):
        pivot = max(range(i, 3), key=lambda k: abs(a[k][i]))
        a[i], a[pivot] = a[pivot], a[i]
        if abs(a[i][i]) < 1e-12:
            return None
        for k in range(3):
            if k != i:
                factor = a[k][i] / a[i][i]
                a[k] = [x - factor * y for x, y in zip(a[k], a[i])]
    return [a[i][3] / a[i][i] for i in range(3)]


def _quad(vertices, triangles, window=None):
    """(node, the corners' places, (u0, v0, u1, v1)) of a flat piece on which
    the texture lies straight, its window's or its own extent; None where it
    is not such a piece"""
    used = [vertices[i] for i in sorted({i for t in triangles for i in t})]
    if len({v[0] for v in used}) != 1 or len(used) < 4:
        return None
    rows = [(v[2][0], v[2][1], 1.0) for v in used]
    solved = [_solve(rows, [v[1][k] for v in used]) for k in range(3)]
    if None in solved:
        return None
    place = lambda u, v: tuple(s[0] * u + s[1] * v + s[2] for s in solved)
    extent = max(max(v[1][k] for v in used) - min(v[1][k] for v in used) for k in range(3))
    if any(abs(p - q) > 0.05 * extent for v in used for p, q in zip(v[1], place(*v[2]))):
        return None
    u0, v0, u1, v1 = window or (min(r[0] for r in rows), min(r[1] for r in rows),
                                max(r[0] for r in rows), max(r[1] for r in rows))
    return used[0][0], (place(u0, v0), place(u1, v0), place(u1, v1), place(u0, v1)), (u0, v0, u1, v1)


def _parts(converter, tag):
    """{(shader's name's end, permutation): (shader, vertices, triangles)} of
    the model's chicago parts at its highest detail; None where a name comes
    twice"""
    m = converter.f("Model")
    count, pointer = converter.block(tag.address + m["shaders"])
    shaders = []
    for i in range(count):
        raw = converter.map.read(pointer + i * 32, 32)
        shaders.append((converter.map.tag(struct.unpack_from("<I", raw, 12)[0]), struct.unpack_from("<H", raw, 16)[0]))
    nodes_inverse, u_scale, v_scale = converter.mesh_setup(tag)
    part_shader = converter.f("ModelGeometryPart")["shader index"]
    found = {}
    for region in converter.geometry_sources(tag):
        if not region or region[0] < 0:
            continue
        for part in converter.geometry_parts(tag, region[0]):
            index = struct.unpack("<h", converter.map.read(part + part_shader, 2))[0]
            shader, permutation = shaders[index] if 0 <= index < count else (None, 0)
            if shader is None or shader.group_name != "schi":
                continue
            key = shader.name.lower().rsplit("\\", 1)[-1], permutation
            if key in found:
                return {}
            vertices, triangles = converter.part_mesh(part, nodes_inverse, u_scale, v_scale,
                                                      [(0, 0, None)] * count)[:2]
            found[key] = shader, vertices, triangles
    return found


def _middles(window, width, height):
    """a window of a picture from the middle of its first texel to that of its
    last, at width by height"""
    u, v = (window[2] - window[0]) / width / 2, (window[3] - window[1]) / height / 2
    return window[0] + u, window[1] + v, window[2] - u, window[3] - v


def _counts_to(converter, shader):
    """what a numeric shader counts to: a function value of 1"""
    return converter.map.read(shader.address + converter.f(CHICAGO)["numeric counter limit"], 1)[0]


def _rifle(converter, parts):
    needed = {("compass", 0): HEADINGS, ("ar data", 0): None, ("numbers", 0): ROUNDS, ("numbers", 1): ROUNDS}
    if not set(needed) <= set(parts):
        return None
    if any(most is not None and _counts_to(converter, parts[part][0]) != most for part, most in needed.items()):
        return None
    frames = {name: _frames(converter, _first_map(converter, parts[name, 0][0]), "RGB")
              for name in ("numbers", "compass", "ar data")}
    if len(frames["numbers"]) != 10 or len(frames["compass"]) != 8 or not frames["ar data"]:
        return None
    made = []
    for pictures, digit, needle, window, colour in zip(
            rifle_pictures(frames["numbers"], frames["compass"], frames["ar data"][0]), (12, 24), (8, 16),
            (DIGIT_SMALL, DIGIT_LARGE), (COLOUR_SMALL, COLOUR_LARGE)):
        quads = [_quad(*parts[part][1:], _middles(w, 16, rows)) for part, w, rows in
                 ((("numbers", 1), window, digit), (("numbers", 0), window, digit), (("compass", 0), WHOLE, needle),
                  (("ar data", 0), MARK, digit))]
        if None in quads:
            return None
        made.append(RIFLE.pack(colour, colour, *[COLOUR_UPRIGHT] * 4, *(q[0] for q in quads),
                               *(n for form in PLACES for place in form for n in place),
                               b"".join(CELL.pack(*c) for form in rifle_cells(digit, needle) for c in form),
                               *(c for q in quads for corner in q[1] for c in corner)) + pictures)
    return RIFLE_KIND, made[0], made[1]


def _sniper(converter, parts):
    if not {("sniper rifle screen", 0), ("sniper rifle subscreen", 0)} <= set(parts):
        return None
    screen, vertices, triangles = parts["sniper rifle screen", 0]
    dial, dial_vertices, dial_triangles = parts["sniper rifle subscreen", 0]
    layers, dial_layers = _maps(converter, screen), _maps(converter, dial)
    if len(layers) != 3 or len(dial_layers) != 4 or len(triangles) != 4:
        return None
    # the trace's two halves (mirrored), each two triangles
    quads = [_quad(vertices, triangles[k:k + 2]) for k in (0, 2)] + [_quad(dial_vertices, dial_triangles)]
    if None in quads:
        return None
    rows = min(q[2][1] for q in quads[:2]), max(q[2][3] for q in quads[:2])
    # (corners: (u0, v0), (u1, v0), (u1, v1), (u0, v1); the halves share u0's)
    corners = [[(*place, uv[i], uv[j]) for place, i, j in zip(places, (0, 2, 2, 0), (1, 1, 3, 3))]
               for (_, places, _), uv in zip(quads, [(q[2][0], 0.0, q[2][2], 1.0) for q in quads[:2]] + [quads[2][2]])]
    one, other = corners[0], corners[1]
    if quads[0][0] != quads[1][0] or any(abs(a - b) > 1e-4 for k in (0, 3) for a, b in zip(one[k], other[k])):
        return None
    corners = one + [other[2], other[1]] + corners[2]
    pictures = []
    for layer, m in (layers[1], layers[0], dial_layers[0], dial_layers[1]):
        frames = _frames(converter, layer, "A")
        if not frames:
            return None
        pictures.append((frames[0], m))

    # (each layer's rows of its bitmap that the trace's screen shows)
    def shown(m):
        return (0.0, *(min(1.0, max(0.0, v * m["map v scale"] + m["map v offset"])) for v in rows))
    motions = [(m["u animation function"], m["u animation period"] or 1.0, m["u animation phase"],
                m["u animation scale"], m["map u offset"]) for _, m in layers]
    motions += [(m["rotation animation function"], m["rotation animation period"] or 1.0,
                 m["rotation animation phase"], m["rotation animation scale"], m["map rotation"]) for _, m in dial_layers]
    made = []
    for k in 1, 2:
        column, tiles = b"", []
        # the trace, the band, the ring, the spot: width, height, mask
        for i, (w, h, mask) in enumerate(((64, 16, 5 + k), (32, 8, 4 + k), (16, 16, 0), (8, 8, 0))):
            image, m = pictures[i]
            u0, v0, v1 = shown(m) if i < 2 else (0.0, 0.0, 1.0)
            texels = _i4(_cell(image, (u0, v0, 1.0, v1), (w * k, h * k)))
            pitch = max(8, w * k // 2)
            texels = b"".join(texels[r:r + w * k // 2].ljust(pitch, b"\0") for r in range(0, len(texels), w * k // 2))
            tiles.append(TILE.pack(len(column), pitch, mask, w * k, h * k))
            column += _column_words(texels, len(column), pitch)
        made.append(SNIPER.pack(tiles[1] + tiles[0] + tiles[2] + tiles[3], b"".join(MOTION.pack(*m) for m in motions),
                                quads[0][0], quads[2][0], 0, 0, *(c for corner in corners for c in corner[:3]),
                                *(c - 0.5 for corner in corners for c in corner[3:])) + column)
    return SNIPER_KIND, made[0], made[1]


def _meters(converter, tag):
    """the parts of a model that a meter shader draws: [(shader, vertices,
    triangles)], at its highest detail"""
    count, pointer = converter.block(tag.address + converter.f("Model")["shaders"])
    setup, part_shader = converter.mesh_setup(tag), converter.f("ModelGeometryPart")["shader index"]
    found = []
    for region in converter.geometry_sources(tag):
        for part in converter.geometry_parts(tag, region[0]) if region and region[0] >= 0 else ():
            index = struct.unpack("<h", converter.map.read(part + part_shader, 2))[0]
            if not 0 <= index < count:
                continue
            shader = converter.map.tag(struct.unpack("<I", converter.map.read(pointer + index * 32 + 12, 4))[0])
            if shader is not None and shader.group_name == "smet":
                found.append((shader, *converter.part_mesh(part, *setup, [(0, 0, None)] * count)[:2]))
    return found


def means(texels, weights, most):
    """the groups of like texels, tuples of numbers: each one's group. The
    nearest of most means (Lloyd's), the first ones the farthest from those
    before them; weights: the numbers'"""
    far = lambda a, b: sum(w * (x - y) ** 2 for w, x, y in zip(weights, a, b))
    nearest = lambda k: min(range(len(found)), key=lambda i: far(k, found[i]))
    counts = {}
    for t in texels:
        counts[t] = counts.get(t, 0) + 1
    kinds = sorted(counts)
    found = [max(kinds, key=lambda k: (counts[k], k))] if kinds else []
    while len(found) < min(most, len(kinds)):
        found.append(max(kinds, key=lambda k: min(far(k, m) for m in found)))
    for _ in range(12):
        of = {k: nearest(k) for k in kinds}
        for i in range(len(found)):
            own = [k for k in kinds if of[k] == i]
            total = sum(counts[k] for k in own)
            if own:
                found[i] = tuple(sum(k[n] * counts[k] for k in own) / total for n in range(len(weights)))
    of = {k: nearest(k) for k in kinds}
    return [of[t] for t in texels]


def classes(texels, most=15):
    """what a palette's colours stand for: (each texel's class, from 1, 0 for
    an open one; each class's levels, its mean cover and its share of what is
    printed there). texels: (level, cover, printed), 0 to 1"""
    solid = [t for t in texels if t[1] >= LEAST_COVER]
    of = iter(means([(round(t[0], 2), round(t[1], 1), round(t[2], 1)) for t in solid], (1, 1 / 9, 1 / 4), most))
    out = [next(of) + 1 if t[1] >= LEAST_COVER else 0 for t in texels]
    members = [[t for t, n in zip(texels, out) if n == i + 1] for i in range(max(out, default=0))]
    mean = lambda own, n: sum(t[n] for t in own) / len(own)
    return out, [([t[0] for t in own], mean(own, 1), mean(own, 2)) if own else ([1.0], 1.0, 0.0) for own in members]


def _packed(entries, count):
    """a palette (RGBA 5551) of (red, green, blue, solid), the rest as the
    first"""
    out = b""
    for *colour, solid in entries + entries[:1] * (count - len(entries)):
        r, g, b = (min(31, max(0, round(c * 31))) for c in colour)
        out += struct.pack(">H", r << 11 | g << 6 | b << 1 | solid)
    return out


def gauge_palettes(found, colours, under, printed=None):
    """a part's palettes (RGBA 5551), one for each of STEPS values from 0 to 1:
    its classes' colours, lit where Halo's meter shader is, that is where a
    texel's level is under the value. colours: from a level and the weapon's
    colour the lit one's, the dark one's, as they are on the weapon; under: the
    weapon's; printed: that of what is printed there"""
    out = b""
    for step in range(STEPS):
        value = step / (STEPS - 1)
        entries = [(*under, 0)]
        for levels, cover, share in found:
            base = [a + (b - a) * share for a, b in zip(under, printed or under)]
            lit = 1.0 if step == STEPS - 1 else sum(level < value for level in levels) / len(levels)
            mean = sum(levels) / len(levels)
            pair = colours(mean, base)
            cover = min(1.0, cover * 1.1)
            entries.append((*((a * lit + b * (1 - lit)) * cover + u * (1 - cover)
                              for a, b, u in zip(*pair, base)), 1))
        out += _packed(entries, 16)
    return out


def _gauge(converter, tag, sizes, under, words=None, printed=None):
    """a weapon's gauges, small and large; None where one is not as Halo's"""
    fields, size = converter.f(METER), converter.defs.size(METER)
    parts, bitmap = [], None
    for shader, vertices, triangles in _meters(converter, tag):
        raw = converter.map.read(shader.address, size)
        number = lambda name, count=1: struct.unpack_from(f"<{count}f", raw, fields[name])
        source = {name: struct.unpack_from("<H", raw, fields[name + " source"])[0]
                  for name in ("meter brightness", "flash brightness", "value", "gradient", "flash extension")}
        value = source.pop("value")
        own = struct.unpack_from("<I", raw, fields["map"] + 12)[0]
        nodes = {v[0] for v in vertices}
        if not 1 <= value <= 4 or any(source.values()) or any(number("flash color", 3)) or len(nodes) != 1 or \
                not triangles or bitmap not in (None, own):
            return None
        bitmap = own
        # Halo's: the light and the weapon's part of the sum, tinted either way
        # (flag 8)
        low, high, dark, tint = (number(name, 3) for name in
                                 ("gradient min color", "gradient max color", "background color", "meter tint color"))
        if struct.unpack_from("<H", raw, fields["meter flags"])[0] & 8:
            through = number("meter transparency")[0], number("background transparency")[0]
            colours = lambda level, under, low=low, high=high, dark=dark, tint=tint, through=through: (
                [(a + (b - a) * level) * t + u * through[0] for a, b, t, u in zip(low, high, tint, under)],
                [c * t + u * through[1] for c, t, u in zip(dark, tint, under)])
        else:
            colours = lambda level, under, low=low, high=high, dark=dark, tint=tint: (
                [a + (b - a) * level + u * t for a, b, t, u in zip(low, high, tint, under)],
                [c + u * t for c, t, u in zip(dark, tint, under)])
        parts.append((value - 1, nodes.pop(), vertices, triangles, colours))
    bitmap = converter.map.tag(bitmap) if parts else None
    images = bitmap_images(converter.map, bitmap, converter.defs) if bitmap is not None else []
    if not images or len(parts) > PARTS or len({node for _, node, *_ in parts}) != 1:
        return None
    red, green, blue, alpha = decode(converter.map, images[0], 4096).convert("RGBA").split()
    made = []
    cover = alpha.resize(sizes[0], Image.BOX)
    lit = [((i % cover.width + 0.5) / cover.width, (i // cover.width + 0.5) / cover.height)
           for i, a in enumerate(cover.getdata()) if a >= LEAST_COVER * 255]
    parts = [(function, node, vertices, fewer(vertices, triangles, lit), colours)
             for function, node, vertices, triangles, colours in parts]
    print_at = _printed(converter, tag, parts, words) if words else None
    for size in sizes:
        made.append(_meter_data(converter, parts, _in_memory(size, len(parts)), blue, alpha, under, printed, print_at))
    return None if None in made else (GAUGE_KIND, made[0], made[1])


def _in_memory(size, parts):
    """a gauge's picture's size, halved until the texture memory holds it beside
    its palettes: 4 bits a texel, 8 where it has more parts than one"""
    width, height = size
    while width * height > PICTURE_BYTES * (2 if parts == 1 else 1):
        width, height = (width // 2, height) if width >= height else (width, height // 2)
    return width, height


def _shares(at, corners):
    """the shares of a triangle's three corners ((u, v)) in a place, or None:
    not in it"""
    (ax, ay), (bx, by), (cx, cy) = corners
    size = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
    if not size:
        return None
    b = ((at[0] - ax) * (cy - ay) - (cx - ax) * (at[1] - ay)) / size
    c = ((bx - ax) * (at[1] - ay) - (at[0] - ax) * (by - ay)) / size
    return (1 - b - c, b, c) if min(1 - b - c, b, c) >= -0.01 else None


def _printed(converter, tag, parts, words):
    """what is printed on a weapon's screen, that shader's flat part: from a
    place (u, v) of its gauges' map its share, 0 to 1 (its bitmap's alpha)"""
    count, pointer = converter.block(tag.address + converter.f("Model")["shaders"])
    setup, part_shader = converter.mesh_setup(tag), converter.f("ModelGeometryPart")["shader index"]
    for region in converter.geometry_sources(tag):
        for part in converter.geometry_parts(tag, region[0]) if region and region[0] >= 0 else ():
            index = struct.unpack("<h", converter.map.read(part + part_shader, 2))[0]
            shader = converter.map.tag(struct.unpack("<I", converter.map.read(pointer + index * 32 + 12, 4))[0]) \
                if 0 <= index < count else None
            if shader is None or shader.group_name != "soso" or not shader.name.lower().endswith("\\" + words):
                continue
            quad = _quad(*converter.part_mesh(part, *setup, [(0, 0, None)] * count)[:2])
            own = converter.map.tag(struct.unpack("<I", converter.map.read(
                shader.address + converter.f("ShaderModel")["base map"] + 12, 4))[0])
            images = bitmap_images(converter.map, own, converter.defs) if own is not None else []
            if quad is None or not images:
                return None
            picture = decode(converter.map, images[0], 4096).convert("RGBA").split()[3]
            _, (origin, right, _, down), (u0, v0, u1, v1) = quad
            across, along = ([b - a for a, b in zip(origin, to)] for to in (right, down))
            dot = lambda a, b: sum(x * y for x, y in zip(a, b))

            def share(at):
                place = next(([sum(s * vertices[i][1][k] for s, i in zip(shares, t)) for k in range(3)]
                              for _, _, vertices, triangles, _ in parts for t in triangles
                              for shares in (_shares(at, [vertices[i][2] for i in t]),) if shares), None)
                if place is None:
                    return 0.0
                far = [a - b for a, b in zip(place, origin)]
                u, v = (a + (b - a) * dot(far, axis) / dot(axis, axis) for a, b, axis in ((u0, u1, across), (v0, v1, along)))
                return picture.getpixel((int(u * picture.width) % picture.width,
                                         int(v * picture.height) % picture.height)) / 255
            return share
    return None


def _meter_data(converter, parts, size, blue, alpha, under, printed, print_at):
    """the data of a weapon's meters with a picture of that size"""
    width, height = size
    cover = alpha.resize(size, Image.BOX).getdata()
    # (the levels where Halo draws them)
    level = ImageChops.multiply(blue, alpha).resize(size, Image.BOX).getdata()
    # (four samples of a texel: what is printed is finer than the meters)
    prints = lambda i: sum(print_at(((i % width + x) / width, (i // width + y) / height))
                           for x in (0.25, 0.75) for y in (0.25, 0.75)) / 4 if print_at else 0.0
    texels = [(min(1.0, v / a) if a else 0.0, a / 255, 0.0) for v, a in zip(level, cover)]
    # (a screen's straight edges need no colours of their own)
    if printed:
        texels = [(v, 1.0, prints(i)) if a >= 0.5 else (0.0, 0.0, 0.0) for i, (v, a, _) in enumerate(texels)]
    made = []
    for function, node, vertices, triangles, colours in parts:
        # its own part of the picture, its colours for that alone
        used = {i for t in triangles for i in t}
        if not used:
            return None
        window = [f(vertices[i][2][k] for i in used) for f in (min, max) for k in (0, 1)]
        if min(window) < -0.01 or max(window) > 1.01:
            return None
        x0, y0 = (max(0, int(window[k] * n)) for k, n in ((0, width), (1, height)))
        x1, y1 = (min(n, -int(-window[k] * n // 1)) for k, n in ((2, width), (3, height)))
        inside = [y * width + x for y in range(y0, y1) for x in range(x0, x1)]
        of, found = classes([texels[i] for i in inside])
        made.append((function, vertices, triangles, dict(zip(inside, of)), gauge_palettes(found, colours, under, printed)))
    return _gauge_data(converter, parts[0][1], made, size, NEARER_SCREEN if printed else NEARER)


def _gauge_data(converter, node, parts, size, nearer, digits=0, cell=(0, 0, 0, 0, 0), limit=0, high=0.0, middle=(0.0, 0.0, 0.0)):
    """a gauge's data. parts: [(function, vertices, triangles, {texel: its
    colour of the part's 16, or a digit's 32}, palettes)], the digits' last,
    whose palettes are the same (taken from the first)"""
    width, height = size
    picture = {}
    points, indices, palettes = [], b"", b""
    for number, (_, vertices, triangles, texels, colours) in enumerate(parts):
        digit = number - (len(parts) - digits)
        if any(picture.get(i) for i in texels):
            return None
        first = 16 * number if digit < 0 else 32 * (digit + 1)
        picture.update((i, n + first) for i, n in texels.items())
        palettes += colours if digit <= 0 else b""
        order = sorted({i for t in triangles for i in t})
        # (a map author's mesh: its indices are bytes)
        if len(points) + len(order) > POINTS:
            return None
        indices += bytes(len(points) + order.index(i) for t in triangles for i in t)
        points += [vertices[i] for i in order]
    count = len(points)
    if not count or len(parts) > PARTS or sum(len(p[2]) for p in parts) > 0xFF:
        return None
    points += points[-1:] * (count % 2)
    st = lambda uv: (uv[0] * width - 0.5, uv[1] * height - 0.5)
    pairs = b"".join(converter.pack_pair(points[i], points[i + 1], st) for i in range(0, len(points), 2))
    picture = [picture.get(i, 0) for i in range(width * height)]
    texture = bytes(picture) if len(parts) > 1 else \
        bytes(picture[i] << 4 | picture[i + 1] for i in range(0, len(picture), 2))
    if len(texture) > PICTURE_BYTES:
        return None
    at = GAUGE.size + len(pairs)
    indices += b"\0" * (-(at + len(indices)) % 16)
    return GAUGE.pack(*[p[0] for p in parts] + [0] * (PARTS - len(parts)), len(parts), digits, node, count,
                      sum(len(p[2]) for p in parts), width, height, *cell, at, at + len(indices),
                      at + len(indices) + len(texture), limit, high, *middle, nearer) + pairs + indices + texture + palettes


def _panel(converter, parts, under):
    """the PC maps' flamethrower's: a bar of heat, whose map moves with a
    function, and the three digits of its fuel"""
    names = [(PANEL_HEAT, 0)] + [(PANEL_DIGITS, k) for k in range(3)]
    if any(name not in parts for name in names):
        return None
    heat, digit = parts[names[0]][0], parts[names[1]][0]
    bar = _first_map(converter, heat)
    if bar is None:
        return None
    fields = converter.f(CHICAGO_MAP)
    source, scale = (struct.unpack(form, converter.map.read(converter.block(
        heat.address + converter.f(CHICAGO)["maps"])[1] + fields[name], size))[0]
        for name, form, size in (("v animation source", "<H", 2), ("v animation scale", "<f", 4)))
    limit = _counts_to(converter, digit)
    frames = _frames(converter, _first_map(converter, digit), "RGB")
    bar = bitmap_images(converter.map, bar, converter.defs)
    quads = [_quad(*parts[name][1:]) for name in names]
    if None in quads or not 1 <= source <= 4 or len(frames) != 10 or not bar or not limit or \
            len({q[0] for q in quads}) != 1 or any(len(parts[name][2]) != 2 for name in names[1:]):
        return None
    bar = decode(converter.map, bar[0], 4096).convert("RGB")
    lights = lambda v: [c / 255 for c in bar.getpixel((bar.width // 2, int(v * bar.height) % bar.height))]
    onto = lambda name, quad, x0, y0, x1, y1, size: [
        (*v[:2], tuple((a + (b - a) * (v[2][k] - quad[2][k]) / (quad[2][k + 2] - quad[2][k])) / size[k]
                       for k, a, b in ((0, x0, x1), (1, y0, y1))), *v[3:]) for v in parts[name][1]]
    middle = [sum(p[k] for p in quads[2][1]) / 4 for k in range(3)]
    made = []
    for size, bar_wide, wide, high, light, font in (((32, 16), 8, 4, 6, PANEL_UPRIGHT, DIGITS_4X6),
                                                   ((64, 32), 12, 11, 16, PANEL_LIGHT, None)):
        width, height = size
        # the bar: a row of the picture's a colour (or two)
        v0, v1 = quads[0][2][1], quads[0][2][3]
        rows = [1 + y * 15 // height for y in range(height)]
        steps = b""
        for step in range(STEPS):
            entries = [(*under, 0)]
            for n in range(1, 16):
                own = [y for y in range(height) if rows[y] == n]
                seen = [lights(v0 + (v1 - v0) * (y + k) / height + scale * step / (STEPS - 1)) for y in own for k in (0.25, 0.75)]
                mean = [sum(c) / len(seen) for c in zip(*seen)]
                entries.append((*(u + c for u, c in zip(under, mean)), max(mean) > 0.25))
            steps += _packed(entries, 16)
        inside = {y * width + x: rows[y] for y in range(height) for x in range(bar_wide)}
        built = [(source - 1, onto(names[0], quads[0], 0, 0, bar_wide, height, size), parts[names[0]][2], inside, steps)]
        # the digits: a texel's group is lit by the same digits
        window = quads[1][2]
        if font:
            lit = [[float(row.split()[d][x]) for d in range(10)] for row in font.strip().splitlines() for x in range(wide)]
        else:
            cells = [_cell(f, window, (wide, high)).getdata() for f in frames]
            lit = [[c[i] / 255 for c in cells] for i in range(wide * high)]
        lit = [tuple(round(c, 1) for c in t) for t in lit]
        solid = [t for t in lit if max(t) >= 0.15]
        of = iter(means(solid, (1,) * 10, 31))
        groups = [next(of) + 1 if max(t) >= 0.15 else 0 for t in lit]
        digits = b""
        for d in range(10):
            entries = [(*under, 0)]
            for n in range(1, max(groups) + 1):
                own = [t[d] for t, g in zip(lit, groups) if g == n] or [0.0]
                value = sum(own) / len(own)
                entries.append((*((u + (c - u) * value if font else u + c * value) for u, c in zip(under, light)), value > 0.15))
            digits += _packed(entries, 32)
        pitch, top = wide + 2, 1
        # (the hundreds to the left; half an open texel around the small ones)
        for k in range(3):
            left, room = bar_wide + 2 + (2 - k) * pitch, 0.5 if font else 0.0
            inside = {(top + i // wide) * width + left + i % wide: g for i, g in enumerate(groups)}
            built.append((0, onto(names[1 + k], quads[1 + k], left - room, top - room, left + wide + room, top + high + room, size),
                          parts[names[1 + k]][2], inside, digits))
        made.append(_gauge_data(converter, quads[0][0], built, size, NEARER_SCREEN, 3, (bar_wide + 2, top, wide, high, pitch), limit,
                                PANEL_HIGH, middle))
    return None if None in made else (GAUGE_KIND, made[0], made[1])


def _sliding(converter, shader):
    """the map that a chicago shader slides with one of the weapon's functions:
    (the function, how far across and along at 1, the map); None: not so"""
    fields, size = converter.f(CHICAGO_MAP), converter.defs.size(CHICAGO_MAP)
    count, pointer = converter.block(shader.address + converter.f(CHICAGO)["maps"])
    if count != 1:
        return None
    raw = converter.map.read(pointer, size)
    whole = lambda name: struct.unpack_from("<H", raw, fields[name])[0]
    number = lambda name: struct.unpack_from("<f", raw, fields[name])[0]
    sources = [whole(f"{axis} animation source") for axis in "uv"]
    functions = [whole(f"{axis} animation function") for axis in ("u", "v", "rotation")]
    bitmap = converter.map.tag(struct.unpack_from("<I", raw, fields["map"] + 12)[0])
    images = bitmap_images(converter.map, bitmap, converter.defs) if bitmap is not None else []
    if not images or any(functions) or sorted(sources)[0] or not 1 <= sum(sources) <= 4 or \
            [number(f"map {name}") for name in ("u scale", "v scale", "u offset", "v offset", "rotation")] != [1, 1, 0, 0, 0]:
        return None
    try:
        image = decode(converter.map, images[0], 4096).convert("RGB")
    except (ValueError, OSError):
        return None
    return sum(sources) - 1, [number(f"{axis} animation scale") if source else 0.0 for axis, source in zip("uv", sources)], image


def _bars(converter, parts):
    """the PC maps' fuel rod gun's: its battery, whose map slides to the left as
    it is used up, and its heat, whose map slides through its rows"""
    if {key for key in parts if key[0] in CANNON} != {(name, 0) for name in CANNON}:
        return None
    bars = []
    for (name, groups) in CANNON.items():
        shader, vertices, triangles = parts[name, 0]
        found = _sliding(converter, shader)
        if found is None or not triangles:
            return None
        # (its window in the map, from the map's repeat that it begins in; it
        # never leaves that: what is slid past the map's end would begin again)
        used = [vertices[i][2] for i in sorted({i for t in triangles for i in t})]
        if not all(math.isfinite(uv[k]) for uv in used for k in (0, 1)):
            return None
        ends = [(min(uv[k] for uv in used), max(uv[k] for uv in used)) for k in (0, 1)]
        first = [math.floor(low + 0.01) for low, _ in ends]
        window = [(low - f, high - f) for (low, high), f in zip(ends, first)]
        if not all(low < high and low + min(slide, 0.0) >= -0.01 and high + max(slide, 0.0) <= 1.01
                   for (low, high), slide in zip(window, found[1])):
            return None
        bars.append((*found, vertices, triangles, window, first, groups))
    if len({v[0] for bar in bars for v in bar[3]}) != 1:
        return None
    made = [_bars_data(converter, bars, size) for size in ((32, 4), (64, 8))]
    return None if None in made else (GAUGE_KIND, made[0], made[1])


def _bars_data(converter, bars, size):
    """the bars' data with a picture of that size for each, one under the other"""
    width, height = size
    built = []
    for number, (function, slide, image, vertices, triangles, window, first, groups) in enumerate(bars):
        (u0, u1), (v0, v1) = window
        # (a column has its share of the window; the rows' middles go from its
        # top to its bottom, so that the filter takes nothing of the other bar)
        half = (v1 - v0) / (height - 1) / 2
        seen = []
        for step in range(STEPS):
            du, dv = (s * step / (STEPS - 1) for s in slide)
            box = [min(max(at, 0.0), 1.0) * n for at, n in
                   zip((u0 + du, v0 + dv - half, u1 + du, v1 + dv + half), image.size * 2)]
            seen.append(list(image.resize(size, Image.BOX, box=box).getdata()))
        texels = [[seen[step][i] for step in range(STEPS)] for i in range(width * height)]
        # (alike: as bright at every third value)
        bright = [tuple(round(sum(light) / 255, 2) for light in own[::3]) for own in texels]
        of = means(bright, (1,) * len(bright[0]), groups)
        members = [[own for own, g in zip(texels, of) if g == group] for group in range(max(of) + 1)]
        colours = [[tuple(sum(own[step][k] for own in group) / len(group) / 255 for k in range(3)) if group else (0.0,) * 3
                    for step in range(STEPS)] for group in members]
        on = [(*v[:2], tuple((n + (v[2][k] - f - low) / (high - low) * m) / whole for k, f, (low, high), n, m, whole in
                             ((0, first[0], window[0], 0, width, width),
                              (1, first[1], window[1], number * height + 0.5, height - 1, len(bars) * height))), *v[3:])
              for v in vertices]
        # (as finely for the small picture: its mesh is as large on the weapon)
        lit = [((x + 0.5) / 64, (number * height + 0.5 + y / 7 * (height - 1)) / (len(bars) * height)) for y in range(8) for x in range(64)]
        for k in range(0, groups, 15):
            built.append((function, on, [] if k else fewer(on, triangles, lit),
                          {number * width * height + i: g - k + 1 for i, g in enumerate(of) if k <= g < k + 15},
                          b"".join(_packed([(0.0, 0.0, 0.0, 0)] + [(*c[step], max(c[step]) > LEAST_LIGHT) for c in colours[k:k + 15]], 16)
                                   for step in range(STEPS))))
    return _gauge_data(converter, bars[0][3][0][0], built, (width, len(bars) * height), NEARER_BARS)


def fewer(vertices, triangles, lit):
    """a mesh's triangles that show a lit place of its picture ((u, v)), and of
    those fewer, a point drawn into another as long as each such place stays
    within MESH_ERROR of the mesh's size of where it was: the RDP's time is
    most of all its triangles' rows"""
    inputs = [v[2] for v in vertices], [v[1] for v in vertices], [tuple(t) for t in triangles], lit
    return kept("fewer of a display", inputs, lambda: fewer_shown(*inputs))


def fewer_shown(uv, place, triangles, lit):
    """fewer, of a mesh's places in the picture and in space"""
    double = lambda t: (uv[t[1]][0] - uv[t[0]][0]) * (uv[t[2]][1] - uv[t[0]][1]) - \
        (uv[t[2]][0] - uv[t[0]][0]) * (uv[t[1]][1] - uv[t[0]][1])

    def shown(mesh):
        """(its triangles that show one; the lit places' places in space, None
        for one that no triangle has)"""
        used, places = set(), []
        for at in lit:
            shares, t = next(((s, t) for t in mesh for s in (_shares(at, [uv[i] for i in t]),) if s), (None, None))
            used.add(t)
            places.append(shares and [sum(s * place[i][k] for s, i in zip(shares, t)) for k in range(3)])
        return [t for t in mesh if t in used], places

    mesh, places = shown(triangles)
    wanted = [(at, p) for at, p in zip(lit, places) if p]
    lit = [at for at, _ in wanted]
    if not mesh or len({double(t) > 0 for t in mesh}) > 1:
        return mesh
    side = 1 if double(mesh[0]) > 0 else -1
    used = {i for t in mesh for i in t}
    limit = MESH_ERROR * max(max(place[i][k] for i in used) - min(place[i][k] for i in used) for k in range(3))
    while True:
        best = None
        for gone, to in sorted({(a, b) for t in mesh for a in t for b in t if a != b}):
            new = [tuple(to if i == gone else i for i in t) for t in mesh]
            new = [t for t in new if len(set(t)) == 3]
            if any(double(t) * side <= 1e-6 for t in new):
                continue
            new, places = shown(new)
            if None in places:
                continue
            error = max(sum((a - b) ** 2 for a, b in zip(p, q)) ** 0.5 for p, (_, q) in zip(places, wanted))
            if error <= limit and len(new) < len(mesh) and (best is None or (len(new), error) < best[:2]):
                best = len(new), error, new
        if best is None:
            return mesh
        mesh = best[2]


def _maker(tag):
    """what makes the display of a model, by its name: a rifle's function, or a
    row of GAUGES; None: it has none"""
    name = tag.name.lower()
    return _rifle if "assault rifle" in name else _sniper if "sniper rifle" in name else _bars if "plasma_cannon" in name else \
        next((gauge for part, gauge in GAUGES.items() if part in name), None)


def display(converter, tag):
    """a first-person model's display (its kind, its data with the small and
    with the large pictures), or None: a model without one, or one that is not
    made as Halo's (a Custom Edition map's own)"""
    known = converter.displays
    if tag.index not in known:
        known[tag.index] = None
        make = _maker(tag)
        if make is not None and tag.index in converter.first_person:
            parts = _parts(converter, tag)
            try:
                known[tag.index] = make(converter, parts) if callable(make) else \
                    _panel(converter, parts, make[2]) if (PANEL_HEAT, 0) in parts else _gauge(converter, tag, make[:2], *make[2:])
            except struct.error:
                # (a map author's: a number that its field does not hold)
                pass
    return known[tag.index]


def written(converter):
    """the displays that the file holds, DISPLAYS at most: [(the model's tag,
    its display)], the rifles' first (a map's own weapons of the same names
    take no gauge's place from them)"""
    made = [(tag, display(converter, tag)) for tag in converter.map.tags
            if tag is not None and tag.index in converter.first_person]
    return sorted(((tag, d) for tag, d in made if d is not None), key=lambda m: m[1][0])[:DISPLAYS]


def left_out(converter, tag):
    """the indices of a model's shaders whose parts its display takes the
    place of"""
    made = display(converter, tag)
    if made is None or all(tag.index != other.index for other, _ in written(converter)):
        return frozenset()
    # (the meters' parts are in no model: models.py shader_texture)
    names = CANNON if _maker(tag) is _bars else \
        {RIFLE_KIND: RIFLE_PARTS, SNIPER_KIND: SNIPER_PARTS, GAUGE_KIND: (PANEL_DIGITS, PANEL_HEAT)}[made[0]]
    count, pointer = converter.block(tag.address + converter.f("Model")["shaders"])
    shaders = [converter.map.tag(struct.unpack("<I", converter.map.read(pointer + i * 32 + 12, 4))[0])
               for i in range(count)]
    return frozenset(i for i, shader in enumerate(shaders) if shader is not None and shader.group_name == "schi" and
                     shader.name.lower().rsplit("\\", 1)[-1] in names)


def write(converter, path):
    """fx/<map>.dsp of the first-person models' displays, and their data beside
    it, in files that the maps share by content; returns the statistics"""
    made = written(converter)
    # (known by their names, but not made as Halo's: the weapon stays without)
    for tag in converter.map.tags:
        if tag is not None and tag.index in converter.first_person and _maker(tag) and display(converter, tag) is None:
            print(f"{Path(path).stem}: no live display for {tag.name}: it is not made as Halo's")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    table = b"".join(DISPLAY.pack(tag.index, kind, *(share(path.parent, d) for d in data), *map(len, data))
                     for tag, (kind, *data) in made)
    path.write_bytes((MAGIC + struct.pack(">HH", VERSION, len(made)) + b"\0" * 8 + table).ljust(FILE_BYTES, b"\0"))
    return {"displays": len(made), "bytes": path.stat().st_size,
            "data bytes": sum({d: len(d) for _, (_, *data) in made for d in data}.values())}


def share(folder, data):
    """a display's data in its file, unless another map has written it; returns
    the number that names it: its CRC-32, or the next that is free where other
    data have that (a file once written stays as it is)"""
    crc = zlib.crc32(data)
    while (path := folder / f"dsp-{crc:08x}.bin").exists() and path.read_bytes() != data:
        crc = crc + 1 & 0xFFFFFFFF
    if not path.exists():
        # (written whole, then named: maps converted at once share it)
        temporary = path.with_name(f".{path.name}.{os.getpid()}")
        try:
            temporary.write_bytes(data)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    return crc


def shared(table):
    """the names (without .bin) of the data files that a map's file asks for"""
    if len(table) < FILE_BYTES or struct.unpack_from(">4sH", table) != (MAGIC, VERSION):
        return set()
    return {f"dsp-{crc:08x}" for i in range(min(struct.unpack_from(">H", table, 6)[0], (len(table) - 16) // DISPLAY.size))
            for crc in DISPLAY.unpack_from(table, 16 + i * DISPLAY.size)[2:4]}
