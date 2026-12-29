"""Converting the HUD's bitmaps for the N64 (the game's own HUD draws them,
port/n64/game/n64_hud_game.c).

Every image of every bitmap a HUD tag uses (unit, weapon and grenade HUD
interfaces, the HUD globals, HUD numbers), and of the globals' multiplayer
HUD bitmap (the teammates' markers), becomes a sprite at half its size
(the game lays the HUD out on 640x480; the N64 shows 320x240), and a second
one at its full width and half its height, for a HUD 640 wide with 240
lines (high detail's: n64_hud_set_wide), in IA8
(intensity and alpha: the HUD's bitmaps are grey, tinted by the HUD's
colours), IA16 for the meters (intensity = each texel's fill order, alpha =
the shape; 4 bits are too coarse) or RGBA16 for the rare coloured one (the
teammates' markers' green image: IA8, tinted green where it is drawn). The
HUD's bitmaps are premultiplied; all but the meters are stored straight. The image's bitmap data
(in the converted tags) carries the sprite's number + 1 in pixels_offset:
rom:/hud/<hash>.sprite, named in number order by rom:/hud/<map>.list (the
full-width ones by rom:/hud/<map>-wide.list, in the same order, after a line
"#<bytes>": the memory they all load into, for the game's room check).

Each image of more than 256x256 texels -- Halo PC's 512x512 unit meters,
ammo meters and ammo glyphs, mostly empty, where a map has them
(pc_prepare.py takes the Xbox's in their place) -- also gets a sprite for
each of its
bitmap's sprite rectangles, cropped from its own sprites (the same texels,
one texel of margin): numbered after the images, named at the end of both
lists, and placed by rom:/hud/<map>.subs, a line "<image> <sprite> <s0>
<t0> <s1> <t1>" each (the half-size set's texels). The HUD draws a quad
inside such a rectangle from that sprite (n64_hud.c): a weapon's bullet row
needs a few KB, not its image's 128 (pack). On the Custom Edition and PC
Expansion cartridges (pack_meters) so does each meter image of 256x256
texels: the Xbox HUD's unit and ammunition meters, which every map of those
cartridges has, take 32 KB each at half size for a few strips. On a map with such images the HUD's
digits image and the motion sensor's images, drawn on every frame, each get
one more: the digits
cropped to their glyphs' rectangles, the motion sensor's (drawn whole, no
rectangles) to what is not clear, where that is at most half the image (a
line's seventh field, 1: the sprite the image is drawn from).

On the Custom Edition cartridge a map author's own image (in a format the
Xbox HUD's are not: its DXT and 32-bit images; not one of Halo's own in such
a format, HALO_IMAGES) keeps its thin lines (keep_lines): a stroke of one or
two texels stays a pixel wide and opaque where halving it would have left it
half transparent, under the half the game's meters and the eye need. Not an
image every HUD element draws at half scale (art at twice the size): the
game takes one texel of two of its sprite, and the strokes it shows are wide
enough already.
"""

import bisect
import math
import re
import struct
from struct import unpack as struct_unpack
import subprocess
import sys
import zlib
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter

from . import toolpaths
from .bitmaps import bitmap_images, decode
from .level import MKSPRITE, share_file, write_list
from .walk import Walker

HUD_GROUPS = ("unhi", "wphi", "grhi", "hudg", "hud#")
# an image of more texels than this is packed (pack): the Xbox maps' HUD
# images have no more, the PC HUD's 512x512 ones four times as many
PACKED_TEXELS = 256 * 256
# a meter image of this many texels or more is packed where meters are
# (HudExporter pack_meters: the Custom Edition and PC Expansion cartridges'
# maps): the Xbox HUD's unit and ammunition meters, 256x256
PACKED_METER_TEXELS = 256 * 256
# the packed sprites the HUD reads a map (n64_hud.c MAXIMUM_PACKED_SPRITES):
# more would be ignored there
PACKED_SPRITES = 64


def crop_box(left, top, right, bottom, width, height):
    """a sprite rectangle (an image's texels) as a packed sprite: its box in
    the half-size image's texels, one texel of margin (s0, t0, s1, t1: the
    quads the game draws in it lie inside, an odd-sized image's last half
    texel too), and the crop of the half-size image (width // 2 by
    height // 2) it is cut from"""
    s0, t0 = max(0, math.floor(left / 2) - 1), max(0, math.floor(top / 2) - 1)
    s1 = min(math.ceil(width / 2), math.ceil(right / 2) + 1)
    t1 = min(math.ceil(height / 2), math.ceil(bottom / 2) + 1)
    return (s0, t0, s1, t1), (s0, t0, min(width // 2, s1), min(height // 2, t1))
# full-screen images the first milestone leaves out (the postgame report,
# the scope masks)
SKIPPED_NAMES = ("postgame_carnage_report", "scope_mask")


def unpremultiply(img):
    """the HUD blends premultiplied (colour + framebuffer * (1 - alpha)); the
    N64 blends straight, so colour / alpha (colour brighter than its alpha,
    a glow, saturates)"""
    r, g, b, a = img.split()
    alpha = a.tobytes()

    def divide(channel):
        return Image.frombytes("L", img.size, bytes(
            0 if not k else min(255, v * 255 // k) for v, k in zip(channel.tobytes(), alpha)))

    return Image.merge("RGBA", (divide(r), divide(g), divide(b), a))


# the source formats of a meter bitmap that keep the meter's fill order in
# intensity and its shape in alpha (the Xbox maps' meters): what
# n64_hud.c's meter_surface reads from the IA16 sprite
METER_INTENSITY_FORMATS = ("a8y8", "ay8", "y8")


def meter_channels(img, source_format):
    """a meter image with the fill order in intensity and the shape in
    alpha. The PC version's meter bitmaps (DXT5, A8R8G8B8) keep the fill
    order in alpha and the shape in colour, the reverse of the Xbox
    bitmaps': for those, alpha becomes the intensity and the colour's
    luminance the alpha"""
    if source_format in METER_INTENSITY_FORMATS:
        return img
    rgba = img.convert("RGBA")
    order = rgba.getchannel("A")
    shape = rgba.convert("L")
    return Image.merge("RGBA", (order, order, order, shape))


# the Xbox HUD's own formats (the shape in alpha or in the one channel): an
# image in any other (the Custom Edition's DXT and A8R8G8B8 crosshairs) is
# one additive_alpha may change
XBOX_HUD_FORMATS = ("a8", "y8", "ay8", "a8y8")
# the crosshair types that are reticles (aim, zoom overlay); the others are
# warnings and indicators (no ammo, reload, ...), left as they are
RETICLE_CROSSHAIR_TYPES = (0, 1)


def additive_alpha(img):
    """a sprite's image (halved, its RGBA channels averaged each on its own:
    HudExporter.prepare) of an image whose recorded HUD references are all
    crosshairs that Halo only adds to the screen (additive_crosshairs):
    each texel's alpha its brightest channel, its colour as it is. Halo
    adds the overlay's colour times the texels' colour, whatever their
    alpha, and keeps the whole screen behind; the N64 blends a glow by
    alpha (n64_hud.c over_color: colour times texels times alpha, plus the
    screen times one less the alpha), so each sprite texel, drawn as it
    is, adds the colour Halo adds (unpremultiply; before the sprite's
    4-bit truncation) and covers the screen behind by that colour's
    brightest channel. The Custom Edition's crosshairs made opaque black
    around the shape were black squares, and their lines, stored bright
    with little alpha, faint"""
    rgba = img.convert("RGBA")
    r, g, b, _ = rgba.split()
    alpha = ImageChops.lighter(ImageChops.lighter(r, g), b)
    return Image.merge("RGBA", (r, g, b, alpha))


def sprite_bytes(path):
    """the memory a sprite loads into, as the game counts it
    (n64_hud.c sprite_bytes): a compressed asset's original size and
    in-place margin (its "DCA" header's LEB128 fields), else the file's size"""
    data = Path(path).read_bytes()[:16]
    if data[:3] != b"DCA":
        return Path(path).stat().st_size
    fields, p = [], 5
    for _ in range(3):
        value = shift = 0
        while p < len(data):
            byte = data[p]
            p += 1
            value |= (byte & 0x7F) << shift
            shift += 7
            if not byte & 0x80:
                break
        fields.append(value)
    return fields[1] + fields[2]


def halve(img, premultiplied, full_width=False):
    """an image at half size (full_width: half its height alone), each texel
    its area's mean (Lanczos rang: its undershoot, divided by a small alpha,
    left dark texels along every thin outline). Premultiplied channels are
    averaged each on its own; a meter's fill order is weighted by its shape
    (PIL weights colour by alpha)"""
    size = (img.width if full_width else max(1, img.width // 2), max(1, img.height // 2))
    if not premultiplied:
        return img.resize(size, Image.BOX)
    return Image.merge("RGBA", [c.resize(size, Image.BOX) for c in img.split()])


def box_spans(size_in, size_out):
    """the source texels (start, end) each of size_out pixels takes when
    Pillow's BOX filter resizes size_in texels to size_out (as its
    resample computes them: around each pixel's centre, the texels whose
    offset, in pixels, is in (-0.5, 0.5]); at least one"""
    scale = size_in / size_out
    out = []
    for x in range(size_out):
        centre = (x + 0.5) * scale
        low = max(0, int(centre - 0.5 * scale + 0.5))
        high = min(size_in, int(centre + 0.5 * scale + 0.5))
        taken = [i for i in range(low, high) if -0.5 < (i - centre + 0.5) / scale <= 0.5]
        out.append((taken[0], taken[-1] + 1) if taken else (min(low, size_in - 1), min(low, size_in - 1) + 1))
    return out


def keep_lines(source, sprite, premultiplied, full_width=False):
    """sprite (halve's of source, the native image) with the source's thin
    strokes kept: a stroke is what the shape (alpha; an opaque image's
    brightest channel) at half its peak or more has that a 3x3 opening
    removes -- lines of one or two texels. Each sprite pixel whose texels
    (the BOX filter's, box_spans) hold a stroke's takes their brightest
    value in each channel (a meter only its shape, the alpha: its intensity
    is the fill order) instead of their mean -- but for a pixel whose four
    neighbours hold strokes too (strokes closer than the sprite's pixels:
    ticks, a fine grid), which stays as halve made it, as do fills and soft
    glows"""
    src = source.convert("RGBA")
    w, h = src.size
    r, g, b, a = src.split()
    shape = a if a.getextrema()[0] < 250 else ImageChops.lighter(ImageChops.lighter(r, g), b)
    peak = shape.getextrema()[1]
    if not peak:
        return sprite
    mask = shape.point(lambda v: 255 if 2 * v >= peak else 0)
    thin = ImageChops.subtract(mask, mask.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3)))
    if not thin.getbbox():
        return sprite
    cw, ch = sprite.size
    xs, ys = box_spans(w, cw), box_spans(h, ch)
    lines = thin.tobytes()
    top, bottom = thin.getbbox()[1::2]
    hit = bytearray(cw * ch)
    for y, (y0, y1) in enumerate(ys):
        if y1 <= top or y0 >= bottom:
            continue
        row = bytearray(w)
        for j in range(y0, y1):
            for i in range(w):
                row[i] |= lines[j * w + i]
        for x, (x0, x1) in enumerate(xs):
            hit[y * cw + x] = any(row[x0:x1])

    def struck(x, y):
        return 0 <= x < cw and 0 <= y < ch and hit[y * cw + x]

    out = bytearray(sprite.convert("RGBA").tobytes())
    px = src.tobytes()
    channels = range(4) if premultiplied else (3,)
    for y, (y0, y1) in enumerate(ys):
        for x, (x0, x1) in enumerate(xs):
            if not hit[y * cw + x] or (struck(x - 1, y) and struck(x + 1, y) and struck(x, y - 1) and struck(x, y + 1)):
                continue
            o = (y * cw + x) * 4
            for c in channels:
                out[o + c] = max(px[(j * w + i) * 4 + c] for j in range(y0, y1) for i in range(x0, x1))
    return Image.frombytes("RGBA", sprite.size, bytes(out))


def half_scale_only(scales):
    """whether every HUD element that draws an image draws it at half scale
    on both axes ((width, height) scales, drawn_scales)"""
    return bool(scales) and all(abs(sw - 0.5) < 0.01 and abs(sh - 0.5) < 0.01 for sw, sh in scales)


def bleed(img, passes=2):
    """the colour of the transparent texels next to a shape: the mean of its
    neighbours' (bilinear filtering mixes each texel with its neighbours, and
    transparent black ones darkened the shapes' edges)"""
    w, h = img.size
    px = bytearray(img.tobytes())
    known = bytearray(1 if px[i * 4 + 3] else 0 for i in range(w * h))
    for _ in range(passes):
        filled = []
        for i in range(w * h):
            if known[i]:
                continue
            x, y = i % w, i // w
            r = g = b = n = 0
            for yy in range(max(0, y - 1), min(h, y + 2)):
                for xx in range(max(0, x - 1), min(w, x + 2)):
                    j = yy * w + xx
                    if known[j]:
                        r += px[j * 4]
                        g += px[j * 4 + 1]
                        b += px[j * 4 + 2]
                        n += 1
            if n:
                filled.append((i, r // n, g // n, b // n))
        for i, r, g, b in filled:
            px[i * 4:i * 4 + 3] = bytes((r, g, b))
            known[i] = 1
    return Image.frombytes("RGBA", img.size, bytes(px))


# the teammates' markers' tint (n64_hud.c MARKER_TINT): the green of Halo's
# multiplayer HUD bitmap's outline (16, 219, 0) at full green
MARKER_TINT = (19, 255, 0)


def marker_intensity(img):
    """the teammates' markers' image (straight, as prepare leaves it) as grey
    intensity and alpha -- IA8 (write), tinted MARKER_TINT where it is drawn:
    intensity = each texel's green, which MARKER_TINT holds at 255 -- where
    every texel that shows is that hue (red and blue at most a quarter of the
    green, as in Halo's bitmap: its outline 16, 219, 0 and its fill); else
    unchanged (write stores it RGBA16: the bitmap's own colours, its fill's
    alpha at one bit). Halo blends it premultiplied (colour + framebuffer x (1 - alpha)):
    the fill's colour, 101 of green at alpha 85, is more than its alpha, and
    straight its green is held at 255 (85 on screen)"""
    r, g, b, a = img.split()
    if any(al and (rr > gg // 4 + 2 or bb > gg // 4 + 2)
           for rr, gg, bb, al in zip(r.getdata(), g.getdata(), b.getdata(), a.getdata())):
        return img
    return Image.merge("RGBA", (g, g, g, a))


# Halo's own HUD images (the Xbox maps' and Halo PC's), as decode and
# meter_channels give them: the CRC-32 of the RGBA texels. On a Custom Edition
# map every other image is its author's
HALO_IMAGES = frozenset("""
    011fb794 03fa6945 0803389d 110de456 128fcfb2 1485c2de 17446e88 19cc4011 1d3f34f4 227cfe37 23894da5 272fd84e
    281ce30d 2d875357 2ed2b116 2f29a51d 31913991 343017b0 34a2af90 3527509b 35bd2c2c 38fb467a 3d4c3a02 3d62fb8c
    3f651b9a 3ff1da20 472a22e2 4769e369 48495570 4bc64061 4ce2e74b 524c13dc 529003a1 53f2aab8 585a4d96 5ae5a3c0
    60a701da 6435154e 65bf6b14 65dacffd 6c2ce1d5 6ec55cb9 6f23f50e 6fbbf959 713f0e6f 73a320a8 73fd0dce 7588d813
    783a8db5 79e6af31 7aee5999 7b58b106 82d0291d 86d861d7 8a76c7cf 8ab157dc 8fab6dd9 90bb8745 93580482 95a862ff
    969a4d90 9acfa870 9ef25fff 9fd37561 9fe64b80 a76a5967 aba9c6d2 aeb2de1f b0418937 b093f3a2 b14f00a1 b4f26094
    b9297a2c ba3f8601 ba584943 beb9830f c29519e1 c5f92b0b c69f01bc c6db492c c89700c4 c8a948d3 caa03a71 cd279468
    cf3d1c4d cfcc5586 d447e7c6 d88123ae d8f49994 ddb96419 dee6f34e e0672497 e0eda131 edb98bde ee3f4242 ef905a91
    f3f1e8e8 f4307c18 f5159516 f617efde f99a33ab fd466369
""".split())


def halo_image(img):
    """whether an image is Halo's own, texel for texel"""
    return f"{zlib.crc32(img.convert('RGBA').tobytes()):08x}" in HALO_IMAGES


class HudExporter:
    def __init__(self, xmap, defs, map_name, out_dir, pack_meters=False, custom=False):
        self.map = xmap
        self.defs = defs
        self.map_name = map_name
        self.out_dir = Path(out_dir)
        # the meter images of PACKED_METER_TEXELS packed too (pack)
        self.pack_meters = pack_meters
        # the Custom Edition cartridge: additive crosshairs' alpha their
        # brightest colour channel (additive_crosshairs, additive_alpha)
        self.custom = custom
        # the sprite numbers of those images
        self.additive = set()
        # the Xbox address of an image's bitmap data -> sprite number
        self.sprite_of = {}
        self.count = 0
        self.names = []
        self.wide_names = []
        # (number, image, meter, rectangles in its texels) of each image
        # pack may crop
        self.large = []
        # (number, image, meter, box in its texels) of the digits' and the
        # motion sensor's images, which pack may crop to one box
        self.whole = []
        # a bitmap tag's index -> its images' sprite numbers
        self.numbers_of = {}
        # (custom) the sprite numbers of the map authors' images that keep
        # their thin lines (keep_lines)
        self.lines = set()

    def collect(self):
        bitmaps = []
        walker = Walker(self.map, self.defs)
        # (with custom: a bitmap tag's index -> each HUD field that names it,
        # its path and address)
        uses = {}
        # (with custom: each struct a HUD tag holds -- (address, size, struct
        # name) -- and a bitmap tag's index -> each field that names it, its
        # address and name: the scales the HUD draws the bitmap at)
        structs, named = [], {}

        def on_struct(tag, address, name, path):
            structs.append((address, self.defs.size(name), name))

        def on_dependency(tag, address, f, path, group, datum):
            t = self.map.tag(datum)
            if t is not None and t.group_name == "bitm":
                if t not in bitmaps:
                    bitmaps.append(t)
                if self.custom:
                    uses.setdefault(t.index, []).append((path, address))
                    named.setdefault(t.index, []).append((address, f.name))

        for tag in self.map.tags:
            if tag.group_name in HUD_GROUPS:
                walker.walk(tag, on_struct=on_struct if self.custom else None, on_dependency=on_dependency)
        scales = self.drawn_scales(structs, named) if self.custom else {}
        additive = self.additive_crosshairs(uses) if self.custom else set()
        # (the teammates' markers' bitmap, hud.c hud_n64_draw_players: the
        # globals' multiplayer HUD bitmap, which no HUD tag reaches; converted
        # after pack, so that every other sprite, packed ones too, keeps its
        # number)
        markers = self.multiplayer_hud_bitmap()
        if markers in bitmaps:
            markers = None
        # (every bitmap a HUD tag reaches, its images converted or not: convert.py's bitmap_stubs keeps them)
        self.reached = {t.index for t in bitmaps} | ({markers.index} if markers is not None else set())
        out = self.out_dir / "hud" / f".{self.map_name}"
        out.mkdir(parents=True, exist_ok=True)
        bf = {fl.name: o for o, fl in self.defs.fields("Bitmap")}
        size = self.defs.size("BitmapData")
        # (the damage arrows' images: drawn from one sprite rectangle of a
        # large image, cropped to it like the large images, on the maps that
        # pack -- those with large images: the PC maps; the Xbox maps' lists
        # stay as they were)
        arrows = []
        # (with pack_meters, the meter images of PACKED_METER_TEXELS: after
        # the large images, so that a map's packed sprites keep their numbers)
        meters = []
        for tag in bitmaps:
            if any(name in tag.name for name in SKIPPED_NAMES):
                continue
            count, pointer = struct.unpack("<iI", self.map.read(tag.address + bf["bitmap data"], 8))
            images = bitmap_images(self.map, tag, self.defs)
            for i, image in enumerate(images):
                if image.type != 0:  # 2D images only
                    continue
                try:
                    img = decode(self.map, image, max(image.width, image.height))
                except ValueError:
                    continue
                if "meter" in tag.name:
                    img = meter_channels(img, image.format)
                number = self.count
                if self.keeps_lines(image, img, scales.get(tag.index)):
                    self.lines.add(number)
                # (not where the sprite, half-size or full-width, is RGBA16
                # as before or would be after: its 1-bit alpha would drop
                # every texel whose brightest channel is under half, and a
                # change to IA8 would drop the hues)
                if "meter" not in tag.name and tag.index in additive and image.format not in XBOX_HUD_FORMATS and \
                        all(self.format(self.prepare(img, False, wide, additive=flag, lines=number in self.lines),
                                        False) != "RGBA16"
                            for wide in (False, True) for flag in (False, True)):
                    self.additive.add(number)
                if img.width * img.height > PACKED_TEXELS:
                    self.large.append((number, img, "meter" in tag.name, self.rectangles(tag, i, img)))
                elif self.pack_meters and "meter" in tag.name and img.width * img.height >= PACKED_METER_TEXELS:
                    meters.append((number, img, True, self.rectangles(tag, i, img)))
                elif "damage_arrows" in tag.name:
                    arrows.append((number, img, False, self.rectangles(tag, i, img)))
                self.numbers_of.setdefault(tag.index, {})[i] = (number, img, "meter" in tag.name, tag)
                self.write(img, out / f"{number}.png", "meter" in tag.name, additive=number in self.additive,
                           lines=number in self.lines)
                self.names.append(share_file(out / f"{number}.sprite", self.out_dir / "hud", ".sprite"))
                self.write(img, out / f"{number}w.png", "meter" in tag.name, full_width=True,
                           additive=number in self.additive, lines=number in self.lines)
                self.wide_names.append(share_file(out / f"{number}w.sprite", self.out_dir / "hud", ".sprite"))
                self.sprite_of[pointer + i * size] = number
                self.count += 1
        if self.large or meters:
            self.large.extend(arrows + meters)
        self.find_whole()
        hud_dir = self.out_dir / "hud"
        self.wide_bytes = sum(sprite_bytes(hud_dir / f"{name}.sprite") for name in self.wide_names)
        self.write_lists()
        (hud_dir / f"{self.map_name}.subs").unlink(missing_ok=True)
        images = self.count
        self.pack()
        if markers is not None:
            images += self.append_markers(markers, out, bf, size)
        return images

    def append_markers(self, tag, out, bf, size):
        """the teammates' markers' images as the last sprites of both lists,
        after the packed ones (the lists written again); the images made.
        The full-width list's #<bytes> does not count them: they load only in
        team games, under their own reserve (n64_hud.c), and each map keeps
        its choice of the full-width HUD"""
        count, pointer = struct.unpack("<iI", self.map.read(tag.address + bf["bitmap data"], 8))
        made = 0
        for i, image in enumerate(bitmap_images(self.map, tag, self.defs)):
            if image.type != 0:
                continue
            if self.count >= 256:  # n64_hud.c MAXIMUM_SPRITES
                print(f"warning: {self.map_name}: no sprite number left for the teammates' markers")
                break
            try:
                img = decode(self.map, image, max(image.width, image.height))
            except ValueError:
                continue
            number = self.count
            self.write(img, out / f"{number}.png", False, marker=True)
            self.names.append(share_file(out / f"{number}.sprite", self.out_dir / "hud", ".sprite"))
            self.write(img, out / f"{number}w.png", False, full_width=True, marker=True)
            self.wide_names.append(share_file(out / f"{number}w.sprite", self.out_dir / "hud", ".sprite"))
            self.sprite_of[pointer + i * size] = number
            self.count += 1
            made += 1
        if made:
            self.write_lists()
        return made

    def keeps_lines(self, image, img, scales):
        """whether an image (its texels: img) keeps its thin lines in its
        sprite (keep_lines): a map author's -- in a format the Xbox HUD's are
        not, and not one of Halo's own, which the Xbox and Halo PC have in
        such formats too (halo_image) -- but for one the HUD draws only at
        half scale"""
        return self.custom and image.format not in XBOX_HUD_FORMATS and not half_scale_only(scales) and \
            not halo_image(img)

    def drawn_scales(self, structs, named):
        """a bitmap tag's index -> the (width, height) scales (0 is one) the
        HUD elements naming it draw it at: the scales beside the field that
        names it ("shield panel meter width scale" for "shield panel meter
        meter bitmap"), else those of the elements of its struct's blocks
        that have them (a crosshair's overlays)"""
        structs.sort()
        starts = [s[0] for s in structs]
        out = {}

        def pair(address, fields, stem):
            values = [struct.unpack("<f", self.map.read(address + fields[stem + axis + " scale"], 4))[0]
                      for axis in ("width", "height")]
            return tuple(v if v and math.isfinite(v) else 1.0 for v in values)

        for index, fields_named in named.items():
            for address, name in fields_named:
                k = bisect.bisect_right(starts, address) - 1
                if k < 0 or address >= structs[k][0] + structs[k][1]:
                    continue
                base, _, struct_name = structs[k]
                layout = self.defs.fields(struct_name)
                fields = {f.name: o for o, f in layout}
                stem = re.sub(r"(interface |meter )?bitmap$", "", name)
                if stem + "width scale" in fields:
                    out.setdefault(index, []).append(pair(base, fields, stem))
                    continue
                for o, f in layout:
                    inner = {g.name: go for go, g in self.defs.fields(f.struct)} if f.kind == "TagReflexive" else {}
                    if "width scale" not in inner:
                        continue
                    count, pointer = struct.unpack("<iI", self.map.read(base + o, 8))
                    size = self.defs.size(f.struct)
                    for e in range(max(0, min(count, 256))):
                        out.setdefault(index, []).append(pair(pointer + e * size, inner, ""))
        return out

    def multiplayer_hud_bitmap(self):
        """the globals' interface bitmaps' multiplayer HUD bitmap (the
        teammates' markers, interface_get_tag_index's
        _interface_bitmap_multiplayer_hud), or None"""
        gf = {fl.name: o for o, fl in self.defs.fields("Globals")}
        bf = {fl.name: o for o, fl in self.defs.fields("GlobalsInterfaceBitmaps")}
        for tag in self.map.tags:
            if tag.group_name != "matg":
                continue
            count, pointer = struct.unpack("<iI", self.map.read(tag.address + gf["interface bitmaps"], 8))
            if count < 1:
                return None
            datum = struct_unpack("<I", self.map.read(pointer + bf["multiplayer hud bitmap"] + 12, 4))[0]
            target = self.map.tag(datum) if datum != 0xFFFFFFFF else None
            return target if target is not None and target.group_name == "bitm" else None
        return None

    def write_lists(self):
        hud_dir = self.out_dir / "hud"
        write_list(hud_dir / f"{self.map_name}.list", self.names)
        # (the full-width set's memory as without the packed sprites: the
        # set is chosen as before)
        (hud_dir / f"{self.map_name}-wide.list").write_text(
            f"#{self.wide_bytes}\n" + "".join(f"{n}\n" for n in self.wide_names), newline="\n")

    def additive_crosshairs(self, uses):
        """the bitmaps (tag indices) the HUD tags name only as the bitmaps of
        reticles (crosshairs of the types RETICLE_CROSSHAIR_TYPES), each
        overlay of each of those crosshairs with a default and a flashing
        colour of alpha 0: Halo adds such an overlay to the screen (colour *
        texels + screen * (1 - alpha * texel alpha), hud_draw.c's
        alpha-multiply-add; the crosshair's colour is its default, its
        flashing or one between, hud_weapon.c), and the texels' alpha does not
        show. The warnings' bitmaps are left as they are: their symbols read
        better as they were"""
        cf = {fl.name: o for o, fl in self.defs.fields("WeaponHUDInterfaceCrosshair")}
        of = {fl.name: o for o, fl in self.defs.fields("WeaponHUDInterfaceCrosshairOverlay")}
        size = self.defs.size("WeaponHUDInterfaceCrosshairOverlay")
        found = set()
        for index, fields in uses.items():
            if not all(path.endswith(".crosshairs[].crosshair bitmap") for path, _ in fields):
                continue
            colors = []
            for _, address in fields:
                crosshair = address - cf["crosshair bitmap"]
                if struct.unpack("<h", self.map.read(crosshair + cf["crosshair type"], 2))[0] \
                        not in RETICLE_CROSSHAIR_TYPES:
                    colors = []
                    break
                count, pointer = struct.unpack("<iI", self.map.read(crosshair + cf["crosshair overlays"], 8))
                for k in range(max(count, 0)):
                    overlay = pointer + k * size
                    colors += [struct.unpack("<I", self.map.read(overlay + of[name], 4))[0]
                               for name in ("default color", "flashing color")]
            if colors and not any(color >> 24 for color in colors):
                found.add(index)
        return found

    def find_whole(self):
        """the digits' images (the HUD numbers' digits bitmap: the box of its
        sprite rectangles) and the motion sensors' (each unit HUD's
        background and foreground sequence, drawn whole: the box of what is
        not clear)"""
        def dependency(tag, field, struct):
            offset = {fl.name: o for o, fl in self.defs.fields(struct)}[field]
            datum = struct_unpack("<I", self.map.read(tag.address + offset + 12, 4))[0]
            target = self.map.tag(datum) if datum != 0xFFFFFFFF else None
            return target.index if target is not None and target.index in self.numbers_of else None

        def add(number, img, meter, box):
            if box and all(number != w[0] for w in self.whole):
                self.whole.append((number, img, meter, box))

        for tag in self.map.tags:
            if tag.group_name == "hud#":
                index = dependency(tag, "digits bitmap", "HUDNumber")
                for i, (number, img, meter, bitmap) in sorted((self.numbers_of.get(index) or {}).items()):
                    boxes = self.rectangles(bitmap, i, img)
                    if boxes:
                        add(number, img, meter, (min(b[0] for b in boxes), min(b[1] for b in boxes),
                                                 max(b[2] for b in boxes), max(b[3] for b in boxes)))
            elif tag.group_name == "unhi":
                uf = {fl.name: o for o, fl in self.defs.fields("UnitHUDInterface")}
                for part in ("motion sensor background", "motion sensor foreground"):
                    index = dependency(tag, part + " interface bitmap", "UnitHUDInterface")
                    if index is None:
                        continue
                    sequence = struct_unpack("<h", self.map.read(tag.address + uf[part + " sequence index"], 2))[0]
                    bitmap = next(iter(self.numbers_of[index].values()))[3]
                    for i in self.sequence_images(bitmap, sequence):
                        number, img, meter, _ = self.numbers_of[index].get(i, (None,) * 4)
                        if number is not None:
                            add(number, img, meter, img.convert("RGBA").split()[3].getbbox())

    def sequence_images(self, tag, sequence):
        """the image indices a bitmap's sequence draws whole (no sprite
        rectangles)"""
        bf = {fl.name: o for o, fl in self.defs.fields("Bitmap")}
        sf = {fl.name: o for o, fl in self.defs.fields("BitmapGroupSequence")}
        count, pointer = struct_unpack("<iI", self.map.read(tag.address + bf["bitmap group sequence"], 8))
        images = struct_unpack("<i", self.map.read(tag.address + bf["bitmap data"], 4))[0]
        if not 0 <= sequence < count:
            return []
        address = pointer + sequence * self.defs.size("BitmapGroupSequence")
        first, n = struct_unpack("<hH", self.map.read(address + sf["first bitmap index"], 4))
        sprites = struct_unpack("<i", self.map.read(address + sf["sprites"], 4))[0]
        # (a sequence with no bitmaps, or past the bitmap's images -- some
        # Custom Edition maps have them -- draws none of them whole)
        if sprites > 0 or first < 0 or n == 0 or first + n > images:
            return []
        return list(range(first, first + n))

    def rectangles(self, tag, index, img):
        """the distinct sprite rectangles of a bitmap's sequences on its image
        index, in the image's texels (left, top, right, bottom)"""
        bf = {fl.name: o for o, fl in self.defs.fields("Bitmap")}
        sf = {fl.name: o for o, fl in self.defs.fields("BitmapGroupSequence")}
        pf = {fl.name: o for o, fl in self.defs.fields("BitmapGroupSprite")}
        count, pointer = struct.unpack("<iI", self.map.read(tag.address + bf["bitmap group sequence"], 8))
        out = []
        for k in range(max(count, 0)):
            sequence = pointer + k * self.defs.size("BitmapGroupSequence")
            n, sprites = struct.unpack("<iI", self.map.read(sequence + sf["sprites"], 8))
            for j in range(max(n, 0)):
                sprite = sprites + j * self.defs.size("BitmapGroupSprite")
                bitmap = struct.unpack("<h", self.map.read(sprite + pf["bitmap index"], 2))[0]
                left, right, top, bottom = struct.unpack("<ffff", self.map.read(sprite + pf["left"], 16))
                box = (left * img.width, top * img.height, right * img.width, bottom * img.height)
                # (a rectangle under one half-size texel, or not a number --
                # corrupt sprite data in some Custom Edition maps: zeros,
                # denormals -- is no sprite's)
                if (bitmap == index and all(math.isfinite(v) for v in box) and box[2] - box[0] >= 2 and
                        box[3] - box[1] >= 2 and box not in out):
                    out.append(box)
        return out

    def pack(self):
        """a sprite for each sprite rectangle of each image of more than
        PACKED_TEXELS texels (with pack_meters, of each meter image of
        PACKED_METER_TEXELS too), and, on a map with such images, one for the box
        of each digits' and motion sensor's image where the box is at most half
        of it (both sets), named after the images in both lists and placed by
        <map>.subs; the number of sprites made"""
        if not self.large:
            return 0
        out = self.out_dir / "hud" / f".{self.map_name}"
        lines = []
        # (the images whose rectangles or box the limits left unpacked: the
        # game draws those from the whole image)
        unpacked = {}
        for number, img, meter, boxes in self.large:
            half = self.prepare(img, meter, additive=number in self.additive, lines=number in self.lines)
            wide = self.prepare(img, meter, full_width=True, additive=number in self.additive,
                                lines=number in self.lines)
            fmt = self.format(half, meter)
            for k, box in enumerate(boxes):
                if self.count >= 256 or len(lines) >= PACKED_SPRITES:  # n64_hud.c MAXIMUM_SPRITES
                    unpacked[number] = unpacked.get(number, 0) + len(boxes) - k
                    break
                (s0, t0, s1, t1), crop = crop_box(*box, img.width, img.height)
                sub = self.count
                self.save(half.crop(crop), out / f"{sub}.png", fmt)
                self.names.append(share_file(out / f"{sub}.sprite", self.out_dir / "hud", ".sprite"))
                self.save(wide.crop((2 * crop[0], crop[1], 2 * crop[2], crop[3])), out / f"{sub}w.png", fmt)
                self.wide_names.append(share_file(out / f"{sub}w.sprite", self.out_dir / "hud", ".sprite"))
                lines.append(f"{number} {sub} {s0} {t0} {s1} {t1} 0\n")
                self.count += 1
        for number, img, meter, box in self.whole:
            half = self.prepare(img, meter, lines=number in self.lines)
            (s0, t0, s1, t1), crop = crop_box(*box, img.width, img.height)
            if (crop[2] - crop[0]) * (crop[3] - crop[1]) * 2 > half.width * half.height:
                continue
            if self.count >= 256 or len(lines) >= PACKED_SPRITES:
                unpacked[number] = unpacked.get(number, 0) + 1
                continue
            out_png = out / f"{self.count}.png"
            fmt = self.format(half, meter)
            self.save(half.crop(crop), out_png, fmt)
            self.names.append(share_file(out / f"{self.count}.sprite", self.out_dir / "hud", ".sprite"))
            wide = self.prepare(img, meter, full_width=True, lines=number in self.lines)
            self.save(wide.crop((2 * crop[0], crop[1], 2 * crop[2], crop[3])), out / f"{self.count}w.png", fmt)
            self.wide_names.append(share_file(out / f"{self.count}w.sprite", self.out_dir / "hud", ".sprite"))
            lines.append(f"{number} {self.count} {s0} {t0} {s1} {t1} 1\n")
            self.count += 1
        if unpacked:
            print(f"warning: {self.map_name}: HUD packing stopped at {len(lines)} packed sprites ({self.count} sprites; "
                  f"the limits are {PACKED_SPRITES} packed and 256 in all): {sum(unpacked.values())} rectangle(s) or "
                  f"box(es) of image(s) {', '.join(str(n) for n in sorted(unpacked))} not packed; the game draws "
                  f"them from the whole image", file=sys.stderr)
        self.write_lists()
        (self.out_dir / "hud" / f"{self.map_name}.subs").write_text("".join(lines), newline="\n")
        return len(lines)

    def write(self, img, png, meter, full_width=False, additive=False, marker=False, lines=False):
        img = self.prepare(img, meter, full_width, additive, lines)
        if marker:
            # (IA8 only for the green image, which the program tints green;
            # any other marker image in its own colours, RGBA16)
            grey = marker_intensity(img)
            self.save(grey if grey is not img else img, png, "IA8" if grey is not img else "RGBA16")
            return
        self.save(img, png, self.format(img, meter))

    @staticmethod
    def prepare(img, meter, full_width=False, additive=False, lines=False):
        """the sprite's image (lines: a map author's image, keep_lines)"""
        source = img
        img = halve(img.convert("RGBA"), not meter, full_width)
        if lines:
            img = keep_lines(source, img, not meter, full_width)
        if additive:
            img = additive_alpha(img)
        if not meter:
            img = bleed(unpremultiply(img))
        return img

    @staticmethod
    def format(img, meter):
        r, g, b, a = img.split()
        grey = max(abs(x - y) for x, y in zip(r.getextrema(), g.getextrema())) < 24 and \
            max(abs(x - y) for x, y in zip(g.getextrema(), b.getextrema())) < 24
        if meter:
            return "IA16"
        return "IA8" if grey else "RGBA16"

    @staticmethod
    def save(img, png, fmt):
        img.save(png)
        toolpaths.run([MKSPRITE, "--format", fmt, "--compress", "1", "-o", str(png.parent), str(png)],
                       check=True, capture_output=True)
        png.unlink()
