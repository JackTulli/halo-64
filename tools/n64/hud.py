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

Two panels' glyphs are set by hand at 320 across and stand a pixel or two
from where Halo's units put them (hud_panels.py): the half-size lists begin
with their places. The reticles are the zoomed views' own drawings, each in a
cell of whole texels (hud_reticles.py), and their images have a second sprite
for split screen, "/<the image's number>" after its name in the lists. For the
pictures of 480 lines each reticle has a sprite of its own, named by
rom:/hud/<map>-fine.list (hud_reticles.fine_sprites), which no other list
counts. Split screen's ammunition and grenades are cards of their own
(hud_cards.py): the last sprite, "<" after its name, and its parts' places
before the names.

WIDESCREEN squeezes the picture to three quarters of its width, the HUD with
it (n64_render_hud_squeeze): both sets again at three quarters across,
<map>-ws.list and <map>-ws-wide.list, so that a texel is a pixel there too.
The game reads the sets of the display's shape alone.

Halo's own images are drawn again at the pixels they are shown at, not
averaged (redrawn, hud_raster.py): lines stay whole, holes open, rounds and
health cells even and apart. An image is still averaged where a map's author
made it (not one of HALO_IMAGES), or where a HUD tag draws it at half
its size (art made at twice the size: the game takes one texel of two).
Such an image has the one sprite for both pictures ("+" after its name in the
lists): squeezed as it is drawn, no texel is a pixel of it.
Each image of more than 256x256 texels -- Halo PC's 512x512 unit meters,
ammo meters and ammo glyphs, mostly empty, where a map has them
(pc_prepare.py takes the Xbox's in their place) -- also gets a sprite for
each of its bitmap's sprite rectangles, cropped from its own sprites (the
same texels, one texel of margin): numbered after the images, named at the
end of the lists, and placed by rom:/hud/<map>.subs (<map>-ws.subs), a line
"<image> <sprite> <s0> <t0> <s1> <t1>" each (the half-size set's texels). The
HUD draws a quad inside such a rectangle from that sprite (n64_hud.c): a
weapon's bullet row needs a few KB, not its image's 128 (pack). On the Custom
Edition and PC Expansion cartridges (pack_meters) so does each meter image of
256x256 texels: the Xbox HUD's unit and ammunition meters, which every map of
those cartridges has, take 32 KB each at half size for a few strips. On a map
with such images the HUD's
digits image and the motion sensor's images, drawn on every frame, each get
one more: the digits
cropped to their glyphs' rectangles, the motion sensor's (drawn whole, no
rectangles) to what is not clear, where that is at most half the image (a
line's seventh field, 1: the sprite the image is drawn from).

On the Custom Edition cartridge a map author's own image (in a format the
Xbox HUD's are not: its DXT and 32-bit images) keeps its thin lines
(keep_lines): a stroke of one or two texels stays a pixel wide and opaque
where halving it would have left it half transparent, under the half the
game's meters and the eye need. Not an image every HUD element draws at
half scale (art at twice the size): the game takes one texel of two of
its sprite, and the strokes it shows are wide enough already.
"""

import bisect
import hashlib
import math
import os
import re
import struct
from struct import unpack as struct_unpack
import subprocess
import sys
import zlib
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter

from . import hud_cards, hud_panels, hud_raster, hud_reticles, hud_shield, toolpaths
from .bitmaps import bitmap_images, decode
from .level import MKSPRITE, share_file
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


def squeezed_box(box, width):
    """crop_box's box and crop in a WIDESCREEN sprite, three quarters as wide:
    the box widened to every fourth of the half-size image's texels, whole
    ones of the sprite's"""
    s0, t0, s1, t1 = box
    s0, s1 = s0 & ~3, min(math.ceil(width / 2), (s1 + 3) & ~3)
    return (s0, t0, s1, t1), (s0 * 3 // 4, t0, math.ceil(s1 * 3 / 4), t1)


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
# the sniper's angle ticks (redrawn)
ANGLE_TICKS = ("\\angle_ticks", "\\angle_ticks2")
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


def halve(img, premultiplied, full_width=False, squeezed=False):
    """an image at half size (full_width: half its height alone; squeezed:
    three quarters of that across, WIDESCREEN's), each texel its area's mean
    (Lanczos rang: its undershoot, divided by a small alpha, left dark texels
    along every thin outline). Premultiplied channels are averaged each on
    its own; a meter's fill order is weighted by its shape (PIL weights
    colour by alpha)"""
    size = (img.width if full_width else max(1, img.width // 2), max(1, img.height // 2))
    if squeezed:
        size = (max(1, round(size[0] * 0.75)), size[1])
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
# map only these are drawn again, never its author's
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


def fingerprint(img):
    """an image's texels, as HALO_IMAGES names them"""
    return f"{zlib.crc32(img.convert('RGBA').tobytes()):08x}"


def halo_image(img):
    """whether an image is Halo's own, texel for texel"""
    return fingerprint(img) in HALO_IMAGES


# the sets of sprites: a list's name after the map's; full width; WIDESCREEN's
SETS = (("", False, False), ("-wide", True, False), ("-ws", False, True), ("-ws-wide", True, True))


class HudExporter:
    def __init__(self, xmap, defs, map_name, out_dir, pack_meters=False, custom=False, cache=None):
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
        # each set's sprites' names, and the memory a set all loads into
        # without the packed sprites
        self.names = {name: [] for name, _, _ in SETS}
        self.bytes = {}
        # the sprite numbers of the images drawn again, their packed sprites
        # too: how (redrawn)
        self.art = {}
        # the numbers of the meters' sprites drawn again, packed ones too:
        # marked "*" in the lists (n64_hud.c meter_blended)
        self.meters = set()
        # the image of the rounds' meters, and an image of empty slots (its
        # tag's index, its number) -> how it is cut from those (find_slots):
        # marked "-" or "=" in the lists, drawn from the meter's own corner
        self.slots = {}
        # the panels' glyphs set by hand, and where their parts stand
        # (hud_panels.find)
        self.glyphs, self.parts = {}, {}
        # split screen's cards: their parts' images (hud_cards.find) and the
        # drawings' places on each set's sprite, once it is made
        self.cards, self.card_places = {}, {}
        # split screen's shield bar, its two images (hud_shield.find)
        self.shield = {}
        # the reticles' images, their cells (hud_reticles.find), and the map's
        # fields that change with the HUD's sprites: (a record's address, its
        # field) -> bytes (convert.py override_bytes)
        self.reticles, self.changed = {}, {}
        # those of these images that a HUD draws otherwise than Halo's own (hud_reticles.kept)
        self.reticles_kept = set()
        # the folder of the images drawn again, shared by the maps (their
        # HUDs are the same art, some seconds of work each); None: none
        self.cache = Path(cache) if cache else None
        # the space between the counter's digits where they are set by hand
        # (hud_raster.DIGIT_PITCH)
        self.digits_set = False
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
        # (each struct a HUD tag holds -- (address, size, struct name) -- and
        # a bitmap tag's index -> each field that names it, its address and
        # name: the scales the HUD draws the bitmap at)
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
                walker.walk(tag, on_struct=on_struct, on_dependency=on_dependency)
        scales = self.drawn_scales(structs, named)
        self.find_slots(bitmaps, scales)
        self.glyphs, self.parts, unknown, self.cards = hud_panels.find(self, bitmaps, scales)
        if unknown:
            print(f"warning: {self.map_name}: the HUD's {' and '.join(unknown)} panel is not Halo's: its glyph and "
                  f"count stay as the map has them", file=sys.stderr)
        self.reticles, self.changed = hud_reticles.find(self, bitmaps, fingerprint)
        self.reticles_kept = hud_reticles.kept(self, bitmaps, self.reticles)
        self.shield = hud_shield.find(self, lambda img, form, meter: fingerprint(meter_channels(img, form) if meter else img))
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
                art = self.redrawn(tag, i, img, scales.get(tag.index, ()))
                if art:
                    self.art[number] = art
                    if "meter" in tag.name:
                        self.meters.add(number)
                elif self.keeps_lines(image, img, scales.get(tag.index)):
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
                self.write(img, out, "meter" in tag.name, additive=number in self.additive,
                           lines=number in self.lines)
                self.sprite_of[pointer + i * size] = number
                self.count += 1
        if self.large or meters:
            self.large.extend(arrows + meters)
        self.find_whole()
        hud_dir = self.out_dir / "hud"
        self.bytes = {name: sum(sprite_bytes(hud_dir / f"{n}.sprite") for n in names)
                      for name, names in self.names.items()}
        self.write_lists()
        for name in ("", "-ws"):
            (hud_dir / f"{self.map_name}{name}.subs").unlink(missing_ok=True)
        images = self.count
        self.pack()
        if markers is not None:
            images += self.append_markers(markers, out, bf, size)
        self.append_split(out)
        self.append_cards(out)
        self.write_fine(out)
        return images

    def append_cards(self, out):
        """split screen's cards (hud_cards.py), the last sprite of the lists (written again)"""
        if not self.cards:
            return
        numbered = all(index in self.numbers_of.get(tag, {}) for tag, index in self.cards.values())
        if self.count >= 256 or not numbered:  # n64_hud.c MAXIMUM_SPRITES
            print(f"warning: {self.map_name}: split screen's cards have no sprite "
                  f"({'no number left' if numbered else 'an image of theirs has none'}): drawn from Halo's images")
            return
        self.art[self.count] = ("cards",)
        for name, full_width, squeezed in SETS:
            made, self.card_places[name] = hud_cards.sheet(hud_cards.across_of(full_width, squeezed))
            png = out / f"{self.count}{name}.png"
            self.save(made, png, "IA8")
            self.names[name].append(share_file(png.with_suffix(".sprite"), self.out_dir / "hud", ".sprite"))
        self.count += 1
        self.write_lists()

    def append_split(self, out):
        """the reticles' images as split screen draws them, at half the size (hud_reticles.py), the last sprites of
        the lists (written again): one for each image that holds nothing else"""
        first = self.count
        for (tag, index), (cells, others) in self.reticles.items():
            cells = hud_reticles.halved(cells)
            if others or not cells:
                continue
            if self.count >= 256:  # n64_hud.c MAXIMUM_SPRITES
                print(f"warning: {self.map_name}: no sprite number left for the reticles of split screen")
                break
            number, img, _, _ = self.numbers_of[tag][index]
            self.art[self.count] = ("split", number)
            for name, full_width, squeezed in SETS:
                across = (1.0 if full_width else 0.5) * (0.375 if squeezed else 0.5)
                sheet = Image.new("RGBA", (round(img.width * across), img.height // 4), (255, 255, 255, 0))
                png = out / f"{self.count}{name}.png"
                self.save(hud_reticles.draw(sheet, cells, full_width, squeezed, True), png, "IA8")
                self.names[name].append(share_file(png.with_suffix(".sprite"), self.out_dir / "hud", ".sprite"))
            self.count += 1
        if self.count > first:
            self.write_lists()

    def write_fine(self, out):
        """the reticles' sprites for the finer pixels, and their list (hud_reticles.fine_sprites); no list on a map
        without Halo's reticles"""
        listing = self.out_dir / "hud" / f"{self.map_name}-fine.list"
        listing.unlink(missing_ok=True)
        if not self.reticles:
            return
        lines, sprites = hud_reticles.fine_sprites([
            (self.numbers_of[at[0]][at[1]][0], cells, others or at in self.reticles_kept)
            for at, (cells, others) in self.reticles.items()])
        for k, (picture, place) in enumerate(sprites):
            png = out / f"fine{k}.png"
            self.save(picture, png, "IA8")
            lines.append(share_file(png.with_suffix(".sprite"), self.out_dir / "hud", ".sprite") + place)
        listing.write_text("".join(f"{line}\n" for line in lines), newline="\n")

    def append_markers(self, tag, out, bf, size):
        """the teammates' markers' images as the last sprites of the lists,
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
            if not self.custom or halo_image(img):
                self.art[number] = ("shape", ())
            self.write(img, out, False, marker=True)
            self.sprite_of[pointer + i * size] = number
            self.count += 1
            made += 1
        if made:
            self.write_lists()
        return made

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
        def number_of(image):
            return self.numbers_of[image[0]][image[1]][0]

        hud_dir = self.out_dir / "hud"
        for name, full_width, squeezed in SETS:
            # (the full-width set's memory as without the packed sprites: the
            # set is chosen as before. The half-size set's first line, "#":
            # where the counter's digits are set by hand Halo's units from
            # one to the next, n64_hud_digit_pitch, else 0. A list without it
            # is of averaged images alone, as all were before these sets)
            pitch = hud_raster.DIGIT_PITCH[squeezed] if self.digits_set else 0
            first = f"#{self.bytes.get(name, 0) if full_width else pitch}\n"
            if not full_width:
                # (before the "#" line: the last of them is the pitch to a
                # program without n64_hud_place)
                first = hud_panels.lines(self.parts, 0.375 if squeezed else 0.5, number_of) + first
            if name in self.card_places:
                first = hud_cards.lines(self.cards, hud_cards.across_of(full_width, squeezed), self.card_places[name],
                                        number_of) + first
            marks = (self.mark(k) for k in range(self.count))
            (hud_dir / f"{self.map_name}{name}.list").write_text(
                first + "".join(f"{n}{mark}\n" for n, mark in zip(self.names[name], marks)), newline="\n")

    def mark(self, number):
        """what follows a sprite's name in the lists (n64_hud.c read_list)"""
        art = self.art.get(number)
        if art is None:
            return "+"
        return "*" if number in self.meters else art[1] if art[0] == "slots" else f"/{art[1]}" if art[0] == "split" else \
            "<" if art[0] == "cards" else ""

    def redrawn(self, tag, index, img, scales):
        """how an image is drawn again at its sprites' own pixels
        (hud_raster.py), (kind, its sprite rectangles), or None: averaged. A
        map author's image (the Custom Edition's: not one of HALO_IMAGES) is
        averaged, and one a HUD tag draws at half its size, where the game
        takes one texel of two, and the sniper's angle ticks: lines of one
        texel in colour, whose sprites (RGBA16, one bit of alpha) hold every
        averaged line whole and opaque, the arrows at the horizon closed"""
        if (tag.index, index) in self.glyphs:
            return ("glyph", *self.glyphs[tag.index, index])
        if (tag.index, index) in self.reticles:
            cells, others = self.reticles[tag.index, index]
            rest = tuple(hud_raster.whole(self.rectangles(tag, index, img), *img.size)) if others else None
            return "reticles", cells, rest, others or (tag.index, index) in self.reticles_kept
        if self.custom and not halo_image(img) or any(min(scale) < 0.75 for scale in scales) or \
                tag.name.endswith(ANGLE_TICKS):
            return None
        if (tag.index, index) in self.slots:
            return ("slots", *self.slots[tag.index, index])
        boxes = hud_raster.whole(self.rectangles(tag, index, img), *img.size)
        if "meter" in tag.name:
            return "shield fill" if (tag.index, index) in self.shield else "meter", boxes
        if tag.name.endswith("hud_counter_numbers"):
            self.digits_set = self.digits_set or hud_raster.digits_known(boxes)
            return "digits", boxes
        if tag.name.endswith("hud_reticle_warnings") and hud_raster.warnings_known(boxes):
            return "words", boxes
        if tag.name.endswith("hud_ammo_outlines") and img.height == 8 and index == 1:
            return "bar", ()
        if tag.name.endswith("hud_unit_backgrounds") and fingerprint(img) in hud_raster.TRACKERS:
            return "tracker", tuple(boxes) if len(boxes) > 1 else ()
        return "shield frame" if (tag.index, index) in self.shield else "shape", tuple(boxes) if len(boxes) > 1 else ()

    def keeps_lines(self, image, img, scales):
        """whether an averaged image (its texels: img) keeps its thin lines
        (keep_lines): a map author's -- in a format the Xbox HUD's are not,
        and not one of Halo's own, which the Xbox and Halo PC have in such
        formats too (halo_image) -- but for one the HUD draws only at half
        scale"""
        return self.custom and image.format not in XBOX_HUD_FORMATS and not half_scale_only(scales) and \
            not halo_image(img)

    def find_slots(self, bitmaps, scales):
        """the rounds' empty slots (hud_ammo_alphas): the shapes of the
        rounds' meters (a rectangle of hud_ammo_meters each, a texel of
        margin round it), which a weapon's HUD draws under its meter, that a
        unit further left ("-"; the pistol's a unit higher too, "="): cut from
        the drawn meter they lie under the rounds pixel for pixel"""
        by_name = {t.name: t for t in bitmaps}
        hf = {fl.name: (o, fl) for o, fl in self.defs.fields("WeaponHUDInterface")}

        def elements(tag, block, field):
            offset, entry = hf[block]
            names = {fl.name: o for o, fl in self.defs.fields(entry.struct)}
            count, pointer = struct.unpack("<iI", self.map.read(tag.address + offset, 8))
            for k in range(max(0, min(count, 64))):
                at = pointer + k * self.defs.size(entry.struct)
                place = struct.unpack("<hh", self.map.read(at + names["anchor offset"], 4))
                yield (struct_unpack("<I", self.map.read(at + names[field] + 12, 4))[0], place,
                       struct_unpack("<h", self.map.read(at + names["sequence index"], 2))[0])

        def texels(image):
            """an image, or None (a map's data cut short: not a match)"""
            try:
                return decode(self.map, image, max(image.width, image.height))
            except ValueError:
                return None

        for name, tag in by_name.items():
            source = by_name.get(name[:-len("alphas")] + "meters") if name.endswith("hud_ammo_alphas") else None
            if source is None or any(min(s) < 0.75 for t in (tag, source) for s in scales.get(t.index, ())):
                continue
            images = bitmap_images(self.map, source, self.defs)
            if len(images) != 1 or images[0].format not in XBOX_HUD_FORMATS:
                continue
            meter = texels(images[0])
            if meter is None:
                continue
            meter = meter_channels(meter, images[0].format).convert("RGBA")
            if self.custom and not halo_image(meter):
                continue
            # (each wider and higher than its margin)
            boxes = tuple(box for box in hud_raster.whole(self.rectangles(source, 0, meter), *meter.size)
                          if min(box[2] - box[0], box[3] - box[1]) > 2)
            # (a slot image's sequence -> where its meters' corners are)
            marks = {}
            for hud in self.map.tags:
                if hud.group_name != "wphi":
                    continue
                meters = [at for datum, at, _ in elements(hud, "meter elements", "meter bitmap")
                          if self.map.tag(datum) is source]
                for datum, at, sequence in elements(hud, "static elements", "interface bitmap"):
                    if self.map.tag(datum) is tag:
                        marks.setdefault(sequence, set()).update(
                            {(1, 0): "-", (1, 1): "="}.get((at[0] - x, at[1] - y)) for x, y in meters or [at])
            for k, image in enumerate(bitmap_images(self.map, tag, self.defs)):
                if marks.get(k) not in ({"-"}, {"="}) or image.format not in XBOX_HUD_FORMATS:
                    continue
                shape = texels(image)
                if shape is None:
                    continue
                shape = shape.convert("RGBA").getchannel("A")
                solid = shape.point([255 * (v > shape.getextrema()[1] // 2) for v in range(256)])
                for box in boxes:
                    left, top, right, bottom = box
                    part = meter.getchannel("A").crop((left + 1, top + 1, right - 1, bottom - 1))
                    part = part.point([255 * (v > part.getextrema()[1] // 2) for v in range(256)])
                    here = Image.new("L", shape.size)
                    here.paste(part, (0, 0))
                    wrong = ImageChops.difference(solid, here).histogram()[255]
                    if solid.getbbox() and wrong * 50 < solid.histogram()[255]:
                        self.slots[tag.index, k] = *marks[k], meter, boxes, box, shape.getextrema()[1]
                        break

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

    def sequence_sprite(self, tag, sequence):
        """(the image's number, the rectangle: left, top, right, bottom of 1) that
        a bitmap's sequence of one sprite draws, None of any other"""
        bf, sf, pf = ({fl.name: o for o, fl in self.defs.fields(name)}
                      for name in ("Bitmap", "BitmapGroupSequence", "BitmapGroupSprite"))
        count, pointer = struct.unpack("<iI", self.map.read(tag.address + bf["bitmap group sequence"], 8))
        if not 0 <= sequence < count:
            return None
        n, sprite = struct.unpack("<iI", self.map.read(
            pointer + sequence * self.defs.size("BitmapGroupSequence") + sf["sprites"], 8))
        if n != 1:
            return None
        left, right, top, bottom = struct.unpack("<ffff", self.map.read(sprite + pf["left"], 16))
        if not all(math.isfinite(v) for v in (left, right, top, bottom)):
            return None
        return struct.unpack("<h", self.map.read(sprite + pf["bitmap index"], 2))[0], (left, top, right, bottom)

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
        of it (every set), named after the images in the lists and placed by
        <map>.subs and <map>-ws.subs; the number of sprites made"""
        if not self.large:
            return 0
        out = self.out_dir / "hud" / f".{self.map_name}"
        # (by set: the lines of <map>.subs and <map>-ws.subs)
        lines, squeezed_lines = [], []

        def pack_box(number, img, meter, box, crop, whole):
            """a sprite in each set for one box of an image"""
            squeezed = squeezed_box(box, img.width) if number in self.art else (box, crop)
            if number in self.art:
                self.art[self.count] = self.art[number]
            if number in self.meters:
                self.meters.add(self.count)
            fmt = self.format(self.draw(number, img, meter), meter)
            for name, full_width, ws in SETS:
                left, top, right, bottom = squeezed[1] if ws else crop
                across = 2 if full_width else 1
                sprite = self.draw(number, img, meter, full_width, ws)
                png = out / f"{self.count}{name}.png"
                self.save(sprite.crop((across * left, top, across * right, bottom)), png, fmt)
                self.names[name].append(share_file(png.with_suffix(".sprite"), self.out_dir / "hud", ".sprite"))
            for to, place in ((lines, box), (squeezed_lines, squeezed[0])):
                to.append(" ".join(map(str, (number, self.count, *place, whole))) + "\n")
            self.count += 1

        # (the images whose rectangles or box the limits left unpacked: the
        # game draws those from the whole image)
        unpacked = {}
        for number, img, meter, boxes in self.large:
            for k, box in enumerate(boxes):
                if self.count >= 256 or len(lines) >= PACKED_SPRITES:  # n64_hud.c MAXIMUM_SPRITES
                    unpacked[number] = unpacked.get(number, 0) + len(boxes) - k
                    break
                pack_box(number, img, meter, *crop_box(*box, img.width, img.height), 0)
        for number, img, meter, box in self.whole:
            box, crop = crop_box(*box, img.width, img.height)
            if (crop[2] - crop[0]) * (crop[3] - crop[1]) * 2 > (img.width // 2) * (img.height // 2):
                continue
            if self.count >= 256 or len(lines) >= PACKED_SPRITES:
                unpacked[number] = unpacked.get(number, 0) + 1
                continue
            pack_box(number, img, meter, box, crop, 1)
        if unpacked:
            print(f"warning: {self.map_name}: HUD packing stopped at {len(lines)} packed sprites ({self.count} sprites; "
                  f"the limits are {PACKED_SPRITES} packed and 256 in all): {sum(unpacked.values())} rectangle(s) or "
                  f"box(es) of image(s) {', '.join(str(n) for n in sorted(unpacked))} not packed; the game draws "
                  f"them from the whole image", file=sys.stderr)
        self.write_lists()
        for name, text in (("", lines), ("-ws", squeezed_lines)):
            (self.out_dir / "hud" / f"{self.map_name}{name}.subs").write_text("".join(text), newline="\n")
        return len(lines)

    def write(self, img, out, meter, additive=False, marker=False, lines=False):
        """an image's sprite in each set (SETS), its number self.count"""
        for name, full_width, squeezed in SETS:
            sprite = self.prepare(img, meter, full_width, additive, squeezed, self.art.get(self.count), lines)
            fmt = self.format(sprite, meter)
            if marker:
                # (IA8 only for the green image, which the program tints green;
                # any other marker image in its own colours, RGBA16)
                grey = marker_intensity(sprite)
                sprite, fmt = grey, "RGBA16" if grey is sprite else "IA8"
            png = out / f"{self.count}{name}.png"
            self.save(sprite, png, fmt)
            self.names[name].append(share_file(png.with_suffix(".sprite"), self.out_dir / "hud", ".sprite"))

    def draw(self, number, img, meter, full_width=False, squeezed=False):
        """a sprite's image as write made it"""
        return self.prepare(img, meter, full_width, number in self.additive, squeezed, self.art.get(number),
                            number in self.lines)

    def prepare(self, img, meter, full_width=False, additive=False, squeezed=False, art=None, lines=False):
        """a sprite's image: averaged (halve; WIDESCREEN's the same; lines: a
        map author's image, keep_lines), or drawn again (art: redrawn), that
        kept in the cache"""
        if art is None:
            made = halve(img.convert("RGBA"), not meter, full_width)
            if lines:
                made = keep_lines(img, made, not meter, full_width)
            if additive:
                made = additive_alpha(made)
            return made if meter else bleed(unpremultiply(made))
        img = img.convert("RGBA")
        across = (1.0 if full_width else 0.5) * (0.75 if squeezed else 1.0)
        if art[0] == "slots":
            _, _, rounds, boxes, (left, top, right, bottom), peak = art
            drawn = self.prepare(rounds, True, full_width, squeezed=squeezed, art=("meter", boxes))
            x, y = math.floor(left * across), top // 2
            part = drawn.getchannel("A").crop((x, y, min(math.floor(right * across), x + round(img.width * across)),
                                               min(bottom // 2, y + img.height // 2)))
            made = Image.new("RGBA", (round(img.width * across), img.height // 2), (255, 255, 255, 0))
            made.paste(Image.merge("RGBA", (*[Image.new("L", part.size, 255)] * 3,
                                            part.point([v * peak // 255 for v in range(256)]))), (0, 0))
            return made
        if art[0] == "glyph":
            if not full_width:
                size = round(img.width * across), img.height // 2
                if art[1] != "times":
                    return hud_panels.glyph(art[1], across, size)
                size = round(art[2].width * across), art[2].height // 2
                return hud_panels.glyph("times", across, size) if squeezed else \
                    hud_panels.times_apart(self.prepare(art[2], False, art=("shape", ())))
            art = ("shape", ())
        if art[0] == "reticles":
            # (what else the image has -- the zoom labels -- as before)
            sheet = Image.new("RGBA", (round(img.width * across), img.height // 2), (255, 255, 255, 0)) \
                if art[2] is None else self.prepare(img, False, full_width, squeezed=squeezed, art=("shape", art[2]))
            return hud_reticles.draw(sheet, art[1], full_width, squeezed, others=art[3])
        kept = None
        if self.cache:
            key = repr((hud_raster.VERSION, img.size, across, art)).encode() + img.tobytes()
            kept = self.cache / f"{hashlib.sha256(key).hexdigest()[:32]}.png"
            if kept.is_file():
                with Image.open(kept) as made:
                    return made.convert("RGBA")
        kind, boxes = art
        if kind in ("meter", "shield fill"):
            made = hud_raster.meter(img, across, boxes)
            if kind == "shield fill":
                made = hud_shield.longer_fill(made, across)
        elif kind == "digits":
            made = bleed(unpremultiply(hud_raster.digits(img, across, boxes)))
        else:
            def draw(img):
                return bleed(unpremultiply(hud_raster.shape(img, halve(img, True, full_width, squeezed))))

            made = draw(img)
            if kind in ("shape", "tracker", "shield frame"):
                made = hud_raster.own_texels(img, made, boxes, across, draw)
            if kind == "words" and not full_width:
                # (letters of two pixels and a half in WIDESCREEN: averaged)
                made = bleed(unpremultiply(halve(img, True, False, True))) if squeezed else \
                    hud_raster.warnings(img, made, boxes)
            if kind == "bar":
                made = hud_raster.hollow_bar(img, made, across)
            if kind == "tracker":
                made = hud_raster.range_label(made, across)
            if kind == "shield frame":
                made = hud_shield.longer(made, across, False)
        if kept:
            # (several maps' converters share the folder: a file appears whole)
            self.cache.mkdir(parents=True, exist_ok=True)
            part = kept.with_suffix(f".{os.getpid()}.png")
            made.save(part)
            toolpaths.replace_shared(part, kept)
        return made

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
