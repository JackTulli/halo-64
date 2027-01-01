"""A transparent generic shader's look ('sotr'), evaluated on the CPU.

Halo draws such a shader with up to seven register-combiner stages over its
maps; the N64 draws one texture. For shaders whose colour lives in the
stages (the overshield's and active camouflage's energy: grey noise maps,
coloured by the stages' constant colours) the stages are evaluated here,
texel by texel, into that texture: the maps sampled where they lie (their
animations still, or their slides at a moment), vertex colours and fades
full, the object's functions 0 (a constant colour "controlled by A out" is
its lower bound), outputs as the combiners give them (mux on scratch alpha 0,
scale and bias, clamped to -1..1), into the scratch registers and, as the
shields' stages do, the vertex colours' and the maps'. The final colour is
scratch colour 0, its alpha scratch alpha 0.
"""

import struct

from PIL import Image, ImageChops

from .bitmaps import bitmap_images, decode
from .kept import kept

ZERO_ONE = (0.0, 1.0, 0.5, -1.0, -0.5)
OUTPUT_SCALE = (1.0, 0.5, 2.0, 4.0, 1.0, 1.0)
OUTPUT_BIAS = (0.0, 0.0, 0.0, 0.0, -0.5, 0.0)
# a stage's first constant colour times the object's third change colour (its
# "color0 source"), and a map's animation function "slide"
CHANGE_COLOR_C = 3
ANIMATION_SLIDE = 6
# the inputs' order of the registers (the maps, the vertex colours, scratch), in
# the outputs' (scratch, the vertex colours, the maps)
INPUTS = (4, 5, 6, 7, 2, 3, 0, 1)


def _clamp(x, lo=0.0, hi=1.0):
    return lo if x < lo else hi if x > hi else x


def _mapping(x, kind):
    """an input's mapping: clamp(x), 1 - clamp(x), expand, negated expand,
    half bias, negated half bias, signed, signed negated"""
    c = _clamp(x)
    return (c, 1.0 - c, 2.0 * c - 1.0, 1.0 - 2.0 * c, c - 0.5, 0.5 - c, x, -x)[kind]


def evaluate(xmap, defs, tag, size, change_color=None, seconds=0.0):
    """the shader's colour (RGB) and alpha (A) as a size x size image, or None;
    change_color: the object's third, where a stage takes it (None: as if
    white); seconds: the moment of the maps' slides"""
    gf = {f.name: o for o, f in defs.fields("ShaderTransparentGeneric")}
    mf = {f.name: o for o, f in defs.fields("ShaderTransparentGenericMap")}
    map_size = defs.size("ShaderTransparentGenericMap")
    stage_size = defs.size("ShaderTransparentGenericStage")
    count, pointer = struct.unpack("<iI", xmap.read(tag.address + gf["maps"], 8))
    maps = []
    for i in range(min(count, 4)):
        datum = struct.unpack("<I", xmap.read(pointer + i * map_size + mf["map"] + 12, 4))[0]
        bitmap = xmap.tag(datum)
        images = bitmap_images(xmap, bitmap, defs) if bitmap is not None else []
        if not images:
            return None
        try:
            img = decode(xmap, images[0], size)
        except ValueError:
            return None
        img = img.convert("RGBA").resize((size, size), Image.BILINEAR)
        slide = []
        for axis in ("u", "v"):
            function = struct.unpack("<h", xmap.read(pointer + i * map_size + mf[f"{axis} animation function"], 2))[0]
            period, scale = (struct.unpack("<f", xmap.read(pointer + i * map_size + mf[f"{axis} animation {k}"], 4))[0]
                             for k in ("period", "scale"))
            slide.append(round(seconds / period % 1.0 * scale * size)
                         if seconds and function == ANIMATION_SLIDE and abs(period) > 0.01 else 0)
        maps.append(ImageChops.offset(img, -slide[0], -slide[1]) if any(slide) else img)
    count, pointer = struct.unpack("<iI", xmap.read(tag.address + gf["stages"], 8))
    stages = [xmap.read(pointer + i * stage_size, stage_size) for i in range(count)]
    if not maps or not stages:
        return None
    return over_maps(size, maps, stages, change_color)


def over_maps(size, maps, stages, change_color):
    """the stages over the maps' images, once for all the sets"""
    pixels = kept("stages", (size, [img.tobytes() for img in maps], stages, change_color),
                  lambda: combined([list(img.getdata()) for img in maps], stages, change_color))
    return Image.frombytes("RGBA", (size, size), pixels)


def combined(maps, stages, change_color):
    """the stages (their records) evaluated texel by texel over the maps'
    (R, G, B, A): RGBA bytes"""
    read = []
    for raw in stages:
        flags = struct.unpack_from("<H", raw, 0)[0]
        lower = struct.unpack_from("<4f", raw, 0x0C)  # a r g b
        c1 = struct.unpack_from("<4f", raw, 0x2C)
        constant_color = ((lower[1], lower[2], lower[3]), (c1[1], c1[2], c1[3]))
        if change_color and struct.unpack_from("<h", raw, 4)[0] == CHANGE_COLOR_C:
            constant_color = (tuple(a * b for a, b in zip(constant_color[0], change_color)), constant_color[1])
        read.append((flags, constant_color, (lower[0], c1[0]), struct.unpack_from("<8H", raw, 0x3C),
                     struct.unpack_from("<6H", raw, 0x4C), struct.unpack_from("<8H", raw, 0x58),
                     struct.unpack_from("<4H", raw, 0x68)))
    out = bytearray()
    known = {}
    for texels in zip(*maps):
        pixel = known.get(texels)
        if pixel is None:
            pixel = known[texels] = combined_texel(texels, read)
        out += pixel
    return bytes(out)


def combined_texel(texels, stages):
    """one texel: its RGBA bytes"""
    texel = [tuple(c / 255.0 for c in t) for t in texels]
    while len(texel) < 4:
        texel.append((0.0, 0.0, 0.0, 0.0))
    # (the registers as the outputs number them, from 1: scratch 0 and 1,
    # vertex colour 0 and 1, the four maps)
    colors = [[0.0] * 3, [0.0] * 3, [1.0] * 3, [1.0] * 3] + [list(t[:3]) for t in texel]
    alphas = [0.0, 0.0, 1.0, 1.0] + [t[3] for t in texel]
    for flags, constant_color, constant_alpha, color_in, color_out, alpha_in, alpha_out in stages:

        def color_input(i):
            if i < 5:
                return [ZERO_ONE[i]] * 3
            if i < 13:
                return colors[INPUTS[i - 5]]
            if i in (13, 14):
                return constant_color[i - 13]
            if i < 23:
                return [alphas[INPUTS[i - 15]]] * 3
            return [constant_alpha[i - 23]] * 3

        def alpha_input(i):
            if i < 5:
                return ZERO_ONE[i]
            if i < 13:
                return alphas[INPUTS[i - 5]]
            if i in (13, 14):
                return constant_alpha[i - 13]
            if i < 23:
                return colors[INPUTS[i - 15]][2]
            return constant_color[i - 23][2]

        c = [[_mapping(v, color_in[2 * j + 1]) for v in color_input(color_in[2 * j])] for j in range(4)]
        a = [_mapping(alpha_input(alpha_in[2 * j]), alpha_in[2 * j + 1]) for j in range(4)]
        mux_high = alphas[0] >= 0.5

        # colour: A*B (or A.B), C*D (or C.D), their sum or mux
        if color_out[1] == 1:
            ab = [sum(c[0][k] * c[1][k] for k in range(3))] * 3
        else:
            ab = [c[0][k] * c[1][k] for k in range(3)]
        if color_out[3] == 1:
            cd = [sum(c[2][k] * c[3][k] for k in range(3))] * 3
        else:
            cd = [c[2][k] * c[3][k] for k in range(3)]
        total = (cd if mux_high else ab) if flags & 1 else [ab[k] + cd[k] for k in range(3)]
        cm = min(color_out[5], 5)
        fix = lambda v, m=cm: _clamp((v + OUTPUT_BIAS[m]) * OUTPUT_SCALE[m], -1.0, 1.0)
        ab, cd, total = [fix(v) for v in ab], [fix(v) for v in cd], [fix(v) for v in total]
        # alpha
        aab, acd = a[0] * a[1], a[2] * a[3]
        asum = (acd if mux_high else aab) if flags & 2 else aab + acd
        am = min(alpha_out[3], 5)
        afix = lambda v, m=am: _clamp((v + OUTPUT_BIAS[m]) * OUTPUT_SCALE[m], -1.0, 1.0)
        aab, acd, asum = afix(aab), afix(acd), afix(asum)

        new_colors, new_alphas = list(colors), list(alphas)
        for target, value in ((color_out[0], ab), (color_out[2], cd), (color_out[4], total)):
            if 1 <= target <= 8:
                new_colors[target - 1] = value
        for target, value in ((alpha_out[0], aab), (alpha_out[1], acd), (alpha_out[2], asum)):
            if 1 <= target <= 8:
                new_alphas[target - 1] = value
        colors, alphas = new_colors, new_alphas
    return bytes([int(_clamp(v) * 255) for v in colors[0]] + [int(_clamp(alphas[0]) * 255)])
