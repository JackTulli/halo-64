"""The N64 menu's assets from the Xbox game's ui.map (port/n64/src/n64_menu.c).

The menu itself is the N64's own (split screen multiplayer only); from
Halo it takes:

- the scene behind Halo's main menu: the space sky (sky\\sky_ui) and the
  ring (scenery\\halo\\halo) as models (levels/ui.mdl, models.py), the ring's
  placement and the menu's camera points (ui/scene.bin);
- its fonts (fonts/<name>.font: an I8 atlas and the glyphs' places), and
  from the large one the pause screens' 240-line font (font240.py);
- pictures: the Halo logo, the multiplayer maps' and game types' pictures
  (ui/<name>.sprite).

With --emblem, a game type picture of the port's own is added beside Halo's:
SCREEN CHEAT's (ui/gametype6.sprite, from assets/gametype/screen-cheat.png:
project-original art, tools/n64/screen_cheat_emblem.py).

The two fonts Halo's HUD uses are drawn as pixels of the HUD's display too
(fonts/hud-<name>-<face>, export_hud_faces).

With --carnage (the cartridges with multiplayer games), LIVE SCORE's letters,
from the large font (score/<n>.bin; score_face.py), and the carnage report's
header (port/n64/src/n64_hud.c n64_hud_report_header_draw): the top of
Halo's report background (ui\\shell\\bitmaps\\postgame_carnage_report) over
black, as the report draws no world under it, for each display.

    python3 -m tools.n64.ui <ui.map> --filesystem <file tree> [--emblem <png>] [--carnage]
"""

import argparse
import math
import os
import struct
import subprocess
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from . import font240, score_face, toolpaths
from .bitmaps import bitmap_images, decode
from .level import MKSPRITE, MATERIAL_GLOW, MATERIAL_TRANSPARENT, MATERIAL_TWO_SIDED
from .models import MODEL_SCALE, ModelConverter, strip_triangles, transform_point
from .repack import Repacker
from .tagdefs import TagDefinitions
from .xboxmap import XboxMap
from .hud_raster import edged, full_letter, hand_letter, letter, line_rows

FONTS = {"ui\\large_ui": "large", "ui\\small_ui": "small", "ui\\interstate": "interstate"}
SKY = "sky\\sky_ui\\sky_ui"
RING = "scenery\\halo\\halo"
# the sky is drawn as a sphere of this radius around the eye (it is
# ~27,000 units across; the menu's scene is ~40)
SKY_RADIUS = 30.0
# a model batch drawn first, without depth (models.py, n64_render.c)
MATERIAL_SKY = 64
# the sky's nebula (the space shader's map that the stars are added to;
# Halo draws the shader unlit): its brightness an I8 texture SKY_SIZE a side
# (each texel the brightest of its colour's channels, stretched to the full
# range), its colour on the vertices (the map blurred by SKY_HUE_BLUR of its
# texels, over that brightest channel, times the stretch undone: the RDP's
# texture x shade gives the map's colour back), no light. (It was baked with
# the stars into one CI4 64x64 under the models' light: 16 colours for the
# whole sphere drew flat blotches with hard edges, at half brightness away
# from the light, and the stars, far finer than its texels, came out as
# grey speckle.)
SKY_SIZE = 64
SKY_HUE_BLUR = 6
# the sky's stars: Halo's star layer (the space shader's star mask times its
# star map, tiled 16 x 10 times round the sphere) as points on the N64
# (n64_title_stars.c, a module): the TITLE_STARS brightest over the whole
# sphere, about 300 a screen. A star's brightness is the light of its texels
# (the star map's 3x3 about its peak, times the mask) times
# STAR_TEXEL_SHARE: a texel covers about 0.52 of a screen pixel (the title
# shows that map at ~1.9 texels a pixel: 1.24 across, 1.56 down), and the
# star's light is split over the two bright rows of its point. In
# ui/stars.bin: STAR_LEVELS brightnesses, the stars by cell of a cube about
# the eye (STAR_GRID cells a face side), then by brightness, each star two
# bytes: its place in its cell (256 steps a side)
TITLE_STARS = 3600
STAR_TEXEL_SHARE = 0.26
STAR_LEVELS = 8
STAR_GRID = 8  # (even: the N64 tests blocks of 2x2 cells first)
# the sky's galaxy band. Halo adds it to what is behind it (its shader,
# sky_x10's galaxy, the maps' own: framebuffer blend "add", one 1024x256
# map); as a glow it was a cut-out, a 32x8 texture drawn opaque where its
# alpha passed half: a hard-edged pale blotch. Here an I4 texture,
# GALAXY_SIZE, each texel the brightest channel of the map at that size;
# the renderer blends it over the sky with that intensity, I, as the alpha
# (n64_render.c, the sky's glow mode): out = colour x I + behind x (1 - I),
# its colour on a ramp from the vertices' colour, where the band is dim, to
# white, by the same intensity. The vertices' colour is fit to the map by
# least squares with the ramp's bright end white (the mode takes the dim
# end from the vertices' colour; a model batch has no second colour for the
# bright end; the maps' galaxy has a pale yellow end: polish space sky,
# sky.py). Its quads cut to the rows that hold a texel above zero
# (the RDP steps every pixel of a triangle, the empty ones too), grown by
# the bilinear filter's reach, GALAXY_GROW texels
GALAXY = "\\galaxy"
GALAXY_SIZE = (128, 64)
GALAXY_GROW = 1.5
# the sky's planets, Threshold and Basis: left out (as cut-outs of their
# transparent shaders they looked crude)
SKY_LEFT_OUT = ("\\threshold", "\\basis")
# the ring's triangles: all of them (1,894)
RING_BUDGET = 4000
# the ring's inner surface, its landscapes (a 2048x128 base map six times
# round the ring; it was one 64x4 texture): at RING_ATLAS texels, in cells
# of CELL texels, each cell a texture of its own with a texel of margin all
# round (its neighbours': no seams with the filtering), the triangles cut
# along the cells' edges (UIModels.ring_cells); the six repeats share them
RING_INNER = "\\halo inner ring"
RING_ATLAS = (992, 124)
CELL = 62
# its shadow (a multiply pass over the landscapes: lit in the middle of
# its run, dark at its ends; it drew as white cut-outs): baked into the
# landscapes' vertices instead, the landscapes self-lit (their multipurpose
# map's self-illumination is full), the shadow's own part left out
RING_SHADOW = "\\halo inner ring shadow"
# the ring's outer surface (dark green plating, 1024x512, 48 times round,
# blotchy close up as CI4 64x32): greyscale I4 HULL_SIZE a side, its greys
# stretched to the full sixteen, with mipmaps (the far side) and Halo's
# detail map as the RDP's detail texture (close up: rdpq_sprite_upload turns
# it on), the plating's green on the vertices
RING_HULL = "\\halo outer ring"
HULL_SIZE = 64
HULL_DETAIL_SIZE = 32
HULL_DETAIL_FACTOR = 0.5
# The ring's vertices near the title camera are grouped by place, each group
# drawn under a node of its own whose origin is its group's centre
# (UIModels.ring_grouped): a grid of cubes RING_GROUP model units (2 world
# units) a side about the ring's centre. The ring is ~19 world units in
# radius, so every vertex lay ~19,600 of its model units from its one
# origin, and the RSP's 16.16 rounding of the ring's matrix times the
# camera's moved each vertex by up to that many times its step, frame to
# frame as the camera turned: close to the eye the corners of the ring's
# large triangles stepped back and forth, and the texture inside them
# crawled with them (port/n64/src/n64_menu.c). Within its cube a vertex
# lies at most ~1,450 units from its origin. Only the vertices within
# RING_GROUP_REACH world units of the camera points' bounding sphere are
# grouped; the rest stay on the ring's own node (origin at its centre), at
# least that far from the eye, where the rounding is already under the
# RSP's own quarter-pixel step (each segment under a node of its own costs
# the RSP a matrix: all of the ring in groups, 501 segments instead of 46,
# took ~5.7 ms more a frame in the emulator). The groups (at most
# RING_GROUPS_MAXIMUM, n64_menu.c's) and their origins follow the camera
# points in ui/scene.bin (export_ring_groups)
RING_GROUP = 2048
RING_GROUP_REACH = 8.0
RING_GROUPS_MAXIMUM = 64
# The ring's triangles near the title camera's path, split before they are
# grouped (UIModels.ring_split). The camera passes 0.5-0.9 world units over
# the ring's outer surface, and one of its triangles there (edges of about
# 1 unit) had a corner beside the eye, past tiny3d's guard band: the RSP
# clipped it, and what it drew was a polygon up to the guard band's whole
# width (2,560 pixels), of which the top of the screen, behind the logo,
# showed. Its texture sat 0.05-0.1 texels off its place, a different
# amount each frame; that surface is magnified 12-23 pixels a texel there,
# so it moved by 1-2 pixels from frame to frame, the rest of the ring 0.1-
# 0.3 (measured in the emulator (ares); the error grows with the clipped
# polygon's size, so the inference is the precision of the RSP's triangle
# set-up for very large triangles). Split, the pieces that show are small,
# and while the camera is within the reach (title time 0-35 s) those
# still clipped cover under 0.5 % of the screen. Each level splits the
# triangles within its reach of the path (world units) at their shared
# edges' middles (ring_split); a wider reach costs more triangles for no
# less movement, a narrower one leaves more (0.9 and 0.65: 246 more, of
# 2,880)
RING_SPLIT = (0.9, 0.65)
# the scenario's camera points in the order the title's camera visits them,
# round and round (port/n64/src/n64_menu.c camera_path)
RING_CAMERA_PATH = ("uicam", "point_2", "point_3", "point_4", "point_5", "point_6", "point_7", "point_8", "point_9",
                    "point_10", "point_11")
# the title's logo: HALO with a 64 under it (logo_64), in Will Turnbow's
# fan-made Halo font (dafont.com "Halo", free: ~/n64/fonts/Halo.ttf; without
# it the logo is Halo's own alone)
HALO_FONT = Path(os.environ.get("HALO_FONT", Path.home() / "n64" / "fonts" / "Halo.ttf"))
PICTURES = {
    # (for the menu's 640x480 screen: the logo cropped to what it draws --
    # its left 640x252 of 1024x256, with the 64 under it, 640x272 -- across
    # most of the screen, its soft edges and faint lines kept; the maps'
    # across the setup page's right column, 256 wide, the game types' as the
    # emblem in its corner, 92 wide -- both the picture alone, MENU_PICTURE)
    "ui\\shell\\main_menu\\halo_logo": ("logo", 560, "RGBA32"),
    "ui\\shell\\bitmaps\\mp_map_grafix": ("map", 256, "RGBA16"),
    "ui\\shell\\bitmaps\\game_type_grafix": ("gametype", 92, "RGBA16"),
}
# the maps' and game types' pictures are their bitmaps' top left 140x114
# (the rest of the 256x128 is padding to a power of two: Halo's menus showed
# that corner alone); also the PC maps' (pc_thumbnails.py)
MENU_PICTURE = (0, 0, 140, 114)


def menu_picture(img, width):
    """a map's or game type's picture: cut from its bitmap, at width"""
    img = img.crop(MENU_PICTURE)
    return img.resize((width, max(1, round(img.height * width / img.width))), Image.LANCZOS)


def rotation(yaw, pitch, roll):
    """Halo's matrix4x3_rotation_from_angles: forward, left, up"""
    cr, sr, cp, sp, cy, sy = math.cos(roll), math.sin(roll), math.cos(pitch), math.sin(pitch), math.cos(yaw), math.sin(yaw)
    forward = (cy * cp, sy * cr - cy * sp * sr, cy * sp * cr + sy * sr)
    left = (-(sy * cp), sy * sp * sr + cy * cr, cy * sr - sy * sp * cr)
    up = (-sp, -(cp * sr), cp * cr)
    return forward, left, up


def export_font(xmap, defs, tag, out, score=False):
    """the font's glyphs (Halo's own 8-bit coverage) in one I8 atlas, and
    their places: 'H64F', ascent, descent, glyph count, then per glyph its
    character, atlas x and y, width, height, origin x and y, advance.
    score: LIVE SCORE's letters too, from the large one"""
    ascent, descent, glyphs = font_glyphs(xmap, defs, tag)
    # shelves 128 texels wide
    atlas_width = 128
    x = y = shelf = 0
    places = []
    for code, advance, width, height, ox, oy, data in glyphs:
        if x + width + 1 > atlas_width:
            x = 0
            y += shelf + 1
            shelf = 0
        places.append((x, y))
        x += width + 1
        shelf = max(shelf, height)
    # (no taller than its glyphs: the HUD keeps the small one in memory)
    atlas = Image.new("L", (atlas_width, y + shelf + 1), 0)
    for (code, advance, width, height, ox, oy, data), (px, py) in zip(glyphs, places):
        if width and height and len(data) == width * height:
            atlas.paste(Image.frombytes("L", (width, height), data), (px, py))
    out.mkdir(parents=True, exist_ok=True)
    name = FONTS[tag.name]
    png = out / f"{name}.png"
    atlas.save(png)
    toolpaths.run([MKSPRITE, "--format", "I8", "--compress", "1", "-o", str(out), str(png)], check=True,
                   capture_output=True)
    png.unlink()
    table = b"H64F" + struct.pack(">hhH", ascent, descent, len(glyphs))
    for (code, advance, width, height, ox, oy, data), (px, py) in zip(glyphs, places):
        table += struct.pack(">HHHBBbbB", code, px, py, width, height, ox, oy, max(0, min(255, advance)))
        table += b"\0"
    (out / f"{name}.glyphs").write_bytes(table)
    if name == "large":
        # the pause screens' 240-line font, made from this one (font240.py)
        font240.make_pause_fonts(atlas, ascent, descent,
                                 {code: (px, py, width, height, ox, oy, max(0, min(255, advance)))
                                  for (code, advance, width, height, ox, oy, data), (px, py) in zip(glyphs, places)},
                                 out, MKSPRITE)
        if score:
            score_face.make_score_faces(atlas, {code: (px, py, width, height, ox, oy, max(0, min(255, advance)))
                                                for (code, advance, width, height, ox, oy, data), (px, py) in
                                                zip(glyphs, places)}, out.parent / "score")
    return len(glyphs)


def logo_64(logo):
    """Halo's logo (RGBA) with a 64 centred under the word, as tall as its
    letters, in HALO_FONT, dressed like them: their chrome (each row's mean
    colour over the letters, row for row down the 64), a light rim just
    inside it, their soft blue glow. Without the font, the logo as it is"""
    if not HALO_FONT.is_file():
        print(f"ui: no {HALO_FONT}: the title's logo without its 64")
        return logo
    alpha = logo.getchannel("A")
    width = min(logo.width, 640)
    # the letters: rows with many opaque texels (the drawing's lines are
    # fainter), then the columns opaque in those rows
    rows = [y for y in range(logo.height) if sum(1 for x in range(width) if alpha.getpixel((x, y)) > 230) > 20]
    top, bottom = rows[0], rows[-1]
    columns = [x for x in range(width) if sum(1 for y in range(top, bottom + 1) if alpha.getpixel((x, y)) > 230) > 3]
    left, right = columns[0], columns[-1]
    gradient = []
    for y in range(top, bottom + 1):
        px = [logo.getpixel((x, y)) for x in range(left, right + 1) if logo.getpixel((x, y))[3] > 230]
        gradient.append(tuple(sum(p[k] for p in px) // len(px) for k in range(3)) if px else gradient[-1])
    height = bottom - top + 1
    supersample = 4
    font = ImageFont.truetype(str(HALO_FONT), height * supersample * 2)
    box = font.getbbox("64")
    glyph = Image.new("L", (box[2] - box[0] + 8 * supersample, box[3] - box[1] + 8 * supersample), 0)
    ImageDraw.Draw(glyph).text((4 * supersample - box[0], 4 * supersample - box[1]), "64", font=font, fill=255)
    glyph = glyph.crop(glyph.getbbox())
    glyph = glyph.resize((round(glyph.width * height / glyph.height), height), Image.LANCZOS)
    x0, y0 = (left + right + 1) // 2 - glyph.width // 2, bottom + 16
    canvas = Image.new("RGBA", (logo.width, max(logo.height, y0 + height + 12)), (0, 0, 0, 0))
    canvas.paste(logo, (0, 0))
    mask = Image.new("L", canvas.size, 0)
    mask.paste(glyph, (x0, y0))
    glow = Image.new("RGBA", canvas.size, (150, 200, 255, 0))
    glow.putalpha(mask.filter(ImageFilter.GaussianBlur(6)).point(lambda v: int(v * 0.55)))
    fill = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    for y in range(y0, y0 + height):
        fill.paste(gradient[min(len(gradient) - 1, (y - y0) * len(gradient) // height)] + (255,),
                   (0, y, canvas.width, y + 1))
    fill.putalpha(mask)
    rim = Image.new("RGBA", canvas.size, (205, 228, 255, 0))
    rim.putalpha(ImageChops.subtract(mask, mask.filter(ImageFilter.MinFilter(3))).point(lambda v: int(v * 0.85)))
    for layer in (glow, fill, rim):
        canvas = Image.alpha_composite(canvas, layer)
    return canvas


def font_glyphs(xmap, defs, tag):
    """the font tag's ascent, descent and glyphs: (character, advance, width,
    height, origin x and y, Halo's own 8-bit coverage)"""
    f = {fl.name: o for o, fl in defs.fields("Font")}
    cf = {fl.name: o for o, fl in defs.fields("FontCharacter")}
    csize = defs.size("FontCharacter")
    a = tag.address
    ascent, descent = struct.unpack("<hh", xmap.read(a + f["ascending height"], 4))
    count, pointer = struct.unpack("<iI", xmap.read(a + f["characters"], 8))
    psize, _, _, ppointer, _ = struct.unpack("<iIIII", xmap.read(a + f["pixels"], 20))
    pixels = xmap.read(ppointer, psize)
    glyphs = []
    for i in range(count):
        raw = xmap.read(pointer + i * csize, csize)
        code, advance, width, height, ox, oy = struct.unpack_from("<hhhhhh", raw, 0)
        offset = struct.unpack_from("<I", raw, cf["pixels offset"])[0]
        if code < 32 or code > 126:
            continue
        width, height = max(width, 0), max(height, 0)
        data = pixels[offset:offset + width * height] if width and height else b""
        glyphs.append((code, advance, width, height, ox, oy, data))
    return ascent, descent, glyphs


HUD_FONTS = ("ui\\large_ui", "ui\\small_ui")
# the HUD's faces of Halo's two HUD fonts (n64_hud.c n64_hud_set_text_face), at
# the N64's own pixels: 320 or 640 across at 240 lines, 640 at 480 ("480"),
# and three quarters of the width in WIDESCREEN ("-ws")
HUD_FACES = {f"{face}{'-ws' if squeezed else ''}": (across * (0.75 if squeezed else 1.0), lines)
             for face, across, lines in ((320, 0.5, 240), (640, 1.0, 240), (480, 1.0, 480))
             for squeezed in (False, True)}


def export_hud_faces(xmap, defs, tag, out):
    """fonts/hud-<large or small>-<face>.sprite and .glyphs: the font's
    glyphs as pixels (hud_raster.py letter, full_letter) with their dark edge (edged), in
    export_font's format but an IA4 atlas"""
    ascent, descent, glyphs = font_glyphs(xmap, defs, tag)
    for face, (across, lines) in HUD_FACES.items():
        name = f"hud-{FONTS[tag.name]}-{face}"
        table, letters = b"", []
        for code, *glyph in glyphs:
            if lines == 480:
                rows, left, above, advance = full_letter(glyph, across)
            else:
                rows, left, above, advance = hand_letter(FONTS[tag.name], chr(code), glyph[0], across) or \
                    letter(ascent, descent, glyph, across)
            if code == 32 and (across == 0.375 or lines == 480 and advance < 4):
                # (two pixels, three at 480 lines, are no gap between words
                # whose letters have edges)
                advance += 1
            letters.append((code, edged(rows), 1 - left, above + 1, advance))
        # (the letters first, which most texts have alone: 64 rows are in the
        # texture memory at once; the tall ones first in the fewest rows)
        letters.sort(key=lambda glyph: (not chr(glyph[0]).isalpha(), -len(glyph[1]), glyph[0]))
        x = y = shelf = 0
        atlas = Image.new("LA", (128, 256), 0)
        for code, rows, left, above, advance in letters:
            w, h = len(rows[0]) if rows else 0, len(rows)
            if x + w > 128:
                x, y, shelf = 0, y + shelf, 0
            table += struct.pack(">HHHBBbbBB", code, x, y, w, h, left if rows else 0, above if rows else 0, advance, 0)
            for v, row in enumerate(rows):
                for u, (ink, solid) in enumerate(row):
                    atlas.putpixel((x + u, y + v), (ink * 255 // 7, 255 * solid))
            x, shelf = x + w, max(shelf, h)
        atlas = atlas.crop((0, 0, 128, y + shelf))
        png = out / f"{name}.png"
        atlas.save(png)
        toolpaths.run([MKSPRITE, "--format", "IA4", "--compress", "1", "-o", str(out), str(png)], check=True,
                      capture_output=True)
        png.unlink()
        up, down = (ascent, descent) if lines == 480 else line_rows(ascent, descent)
        (out / f"{name}.glyphs").write_bytes(b"H64F" + struct.pack(">hhH", up, down, len(glyphs)) + table)


def export_pictures(xmap, defs, out):
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for tag in xmap.tags:
        if tag.group_name != "bitm" or tag.name not in PICTURES:
            continue
        name, width, fmt = PICTURES[tag.name]
        for i, image in enumerate(bitmap_images(xmap, tag, defs)):
            img = decode(xmap, image, max(image.width, image.height))
            if name == "logo":
                img = logo_64(img.convert("RGBA"))
                img = img.crop(img.getchannel("A").getbbox() or (0, 0, img.width, img.height))
                height = max(1, round(img.height * width / img.width))
                img = img.resize((width, height), Image.LANCZOS)
            else:
                img = menu_picture(img, width)
            png = out / (f"{name}.png" if name == "logo" else f"{name}{i}.png")
            img.save(png)
            toolpaths.run([MKSPRITE, "--format", fmt, "--compress", "1", "-o", str(out), str(png)], check=True,
                           capture_output=True)
            png.unlink()
            written.append(png.stem)
    return written


# the carnage report's header: Halo's report background (its top-left
# 640x480 is the screen) from line 16 to 69 and from x 36 to 587 -- the
# header's words, their glow and the panel's lit top edge (n64_hud.c draws
# it at 36, 16); a CI4 picture for each display: 480 lines (as it is),
# 640x240 (half as high), 320x240 (half as high and wide), each pixel the
# mean of those it covers, 16 colours, no dither
CARNAGE_BITMAP = "ui\\shell\\bitmaps\\postgame_carnage_report"
CARNAGE_BOX = (36, 16, 588, 70)
CARNAGE_SIZES = {"carnage480": (552, 54), "carnage640": (552, 27), "carnage320": (276, 27)}


def export_carnage(xmap, defs, out):
    """the carnage report's header pictures (ui/carnage<480|640|320>.sprite);
    none without the bitmap (the report then writes the header's words)"""
    tags = [t for t in xmap.tags if t.group_name == "bitm" and t.name == CARNAGE_BITMAP]
    images = bitmap_images(xmap, tags[0], defs) if tags else []
    if not images:
        print("ui: no carnage report bitmap: the report writes its header in the HUD's font")
        return []
    out.mkdir(parents=True, exist_ok=True)
    img = decode(xmap, images[0], max(images[0].width, images[0].height)).convert("RGBA")
    screen = Image.new("RGBA", img.size, (0, 0, 0, 255))
    screen.alpha_composite(img)
    header = screen.convert("RGB").crop(CARNAGE_BOX)
    written = []
    for name, size in CARNAGE_SIZES.items():
        picture = header if size == header.size else header.resize(size, Image.BOX)
        picture = picture.quantize(colors=16, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
        png = out / f"{name}.png"
        picture.save(png)
        toolpaths.run([MKSPRITE, "--format", "CI4", "--compress", "1", "-o", str(out), str(png)], check=True,
                      capture_output=True)
        png.unlink()
        written.append(name)
    return written


# the port's own game type pictures after Halo's (0-5): SCREEN CHEAT's
EMBLEM_PICTURE = "gametype6"


def export_emblem(png, out):
    """SCREEN CHEAT's picture (port/n64/src/n64_menu.c, picture 6): the
    project-original PNG as it is (already 92 wide, its colours RGBA5551's),
    as RGBA16 like the other game types' pictures"""
    out.mkdir(parents=True, exist_ok=True)
    copy = out / f"{EMBLEM_PICTURE}.png"
    copy.write_bytes(Path(png).read_bytes())
    toolpaths.run([MKSPRITE, "--format", "RGBA16", "--compress", "1", "-o", str(out), str(copy)], check=True,
                  capture_output=True)
    copy.unlink()


def export_scene(xmap, defs, out):
    """ui/scene.bin: 'H64S', the sky's and the ring's model tag indices
    (u16 each), the ring's node matrix (scale, forward, left, up, position:
    Halo's real_matrix4x3), the camera points' count, then each one's
    name[32], position, forward, up and vertical field of view (the ring's
    groups follow, export_ring_groups). Returns the camera points' count,
    the ring's node matrix and the camera points (name, position)"""
    scenario = xmap.scenario
    f = {fl.name: o for o, fl in defs.fields("Scenario")}
    a = scenario.address
    sc, sp = struct.unpack("<iI", xmap.read(a + f["scenery"], 8))
    sf = {fl.name: o for o, fl in defs.fields("ScenarioScenery")}
    ring = (1.0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)
    if sc > 0:
        raw = xmap.read(sp, defs.size("ScenarioScenery"))
        position = struct.unpack_from("<3f", raw, sf["position"])
        yaw, pitch, roll = struct.unpack_from("<3f", raw, sf["rotation"])
        forward, left, up = rotation(yaw, pitch, roll)
        ring = (1.0,) + forward + left + up + position
    cc, cp = struct.unpack("<iI", xmap.read(a + f["cutscene camera points"], 8))
    cf = {fl.name: o for o, fl in defs.fields("ScenarioCutsceneCameraPoint")}
    csize = defs.size("ScenarioCutsceneCameraPoint")
    points = []
    sky = [t.index for t in xmap.tags if t.group_name == "mode" and t.name == SKY]
    ring_model = [t.index for t in xmap.tags if t.group_name == "mode" and t.name == RING]
    out_data = b"H64S" + struct.pack(">HH", sky[0] if sky else 0xFFFF, ring_model[0] if ring_model else 0xFFFF)
    out_data += struct.pack(">13f", *ring) + struct.pack(">I", max(cc, 0))
    for i in range(max(cc, 0)):
        raw = xmap.read(cp + i * csize, csize)
        name = raw[cf["name"]:cf["name"] + 32].split(b"\0")[0]
        position = struct.unpack_from("<3f", raw, cf["position"])
        yaw, pitch, roll = struct.unpack_from("<3f", raw, cf["orientation"])
        fov = struct.unpack_from("<f", raw, cf["field of view"])[0]
        forward, left, up = rotation(yaw, pitch, roll)
        out_data += name + b"\0" * (32 - len(name)) + struct.pack(">10f", *position, *forward, *up, fov)
        points.append((name.decode("latin-1"), position))
    out.mkdir(parents=True, exist_ok=True)
    (out / "scene.bin").write_bytes(out_data)
    return cc, ring, points


def point_segment_distance(p, a, b):
    """the least distance from point p to segment ab (a point if a = b)"""
    ab = [b[k] - a[k] for k in range(3)]
    length = ab[0] * ab[0] + ab[1] * ab[1] + ab[2] * ab[2]
    t = max(0.0, min(1.0, sum((p[k] - a[k]) * ab[k] for k in range(3)) / length)) if length else 0.0
    return math.dist(p, [a[k] + t * ab[k] for k in range(3)])


def point_triangle_distance(p, a, b, c):
    """the least distance from point p to triangle abc (Ericson, Real-Time
    Collision Detection, 5.1.5); a triangle without area (corners at one
    place or in a line), the least distance to its edges"""
    sub = lambda x, y: [x[k] - y[k] for k in range(3)]
    dot = lambda x, y: x[0] * y[0] + x[1] * y[1] + x[2] * y[2]
    ab, ac, ap = sub(b, a), sub(c, a), sub(p, a)
    normal = [ab[1] * ac[2] - ab[2] * ac[1], ab[2] * ac[0] - ab[0] * ac[2], ab[0] * ac[1] - ab[1] * ac[0]]
    if dot(normal, normal) <= 1e-12 * dot(ab, ab) * dot(ac, ac):
        return min(point_segment_distance(p, a, b), point_segment_distance(p, b, c), point_segment_distance(p, c, a))
    d1, d2 = dot(ab, ap), dot(ac, ap)
    if d1 <= 0 and d2 <= 0:
        return math.dist(p, a)
    bp = sub(p, b)
    d3, d4 = dot(ab, bp), dot(ac, bp)
    if d3 >= 0 and d4 <= d3:
        return math.dist(p, b)
    vc = d1 * d4 - d3 * d2
    if vc <= 0 and d1 >= 0 and d3 <= 0:
        v = d1 / (d1 - d3)
        return math.dist(p, [a[k] + v * ab[k] for k in range(3)])
    cp = sub(p, c)
    d5, d6 = dot(ab, cp), dot(ac, cp)
    if d6 >= 0 and d5 <= d6:
        return math.dist(p, c)
    vb = d5 * d2 - d1 * d6
    if vb <= 0 and d2 >= 0 and d6 <= 0:
        w = d2 / (d2 - d6)
        return math.dist(p, [a[k] + w * ac[k] for k in range(3)])
    va = d3 * d6 - d5 * d4
    if va <= 0 and (d4 - d3) >= 0 and (d5 - d6) >= 0:
        w = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        return math.dist(p, [b[k] + w * (c[k] - b[k]) for k in range(3)])
    denom = 1 / (va + vb + vc)
    v, w = vb * denom, vc * denom
    return math.dist(p, [a[k] + ab[k] * v + ac[k] * w for k in range(3)])


def export_ring_groups(models, path):
    """after ui/scene.bin's camera points: the ring's groups by place
    (UIModels.ring_grouped), their count (u32), then each one's origin (3
    floats: the ring's node space, world units), in the order of their
    nodes"""
    with open(path, "ab") as f:
        f.write(struct.pack(">I", len(models.ring_groups)))
        for cube in sorted(models.ring_groups, key=models.ring_groups.get):
            f.write(struct.pack(">3f", *(k * RING_GROUP / MODEL_SCALE for k in cube)))


def chicago_maps(xmap, defs, shader_tag):
    """a chicago shader's maps: (bitmap tag, colour function, u scale, v
    scale)"""
    f = {fl.name: o for o, fl in defs.fields("ShaderTransparentChicago")}
    mf = {fl.name: o for o, fl in defs.fields("ShaderTransparentChicagoMap")}
    size = defs.size("ShaderTransparentChicagoMap")
    count, pointer = struct.unpack("<iI", xmap.read(shader_tag.address + f["maps"], 8))
    maps = []
    for i in range(max(count, 0)):
        raw = xmap.read(pointer + i * size, size)
        datum = struct.unpack_from("<I", raw, mf["map"] + 12)[0]
        function = struct.unpack_from("<H", raw, mf["color function"])[0]
        u, v = struct.unpack_from("<2f", raw, mf["map u scale"])[0], struct.unpack_from("<f", raw, mf["map v scale"])[0]
        maps.append((xmap.tag(datum), function, u or 1.0, v or 1.0))
    return maps


def space_nebula(xmap, defs, shader_tag):
    """the menu sky's space shader (a chicago shader: star mask times stars,
    plus space, added to a black framebuffer): its last map, the nebula the
    others are added to, as RGB"""
    tag = chicago_maps(xmap, defs, shader_tag)[-1][0]
    return decode(xmap, bitmap_images(xmap, tag, defs)[0], 4096).convert("RGB")


def bilinear_wrapped(image, uv):
    """an RGB image's colour at a texture coordinate (1 = the whole image),
    filtered, repeating"""
    w, h = image.size
    x, y = uv[0] * w - 0.5, uv[1] * h - 0.5
    x0, y0 = math.floor(x), math.floor(y)
    fx, fy = x - x0, y - y0
    texel = lambda i, j: image.getpixel(((x0 + i) % w, (y0 + j) % h))
    return tuple((texel(0, 0)[k] * (1 - fx) + texel(1, 0)[k] * fx) * (1 - fy) +
                 (texel(0, 1)[k] * (1 - fx) + texel(1, 1)[k] * fx) * fy for k in range(3))


def star_field(xmap, defs, shader_tag, count=TITLE_STARS):
    """the menu sky's space shader's stars (its first map, the star mask,
    times its second, the star map, each tiled by its scale): the count
    brightest, (u, v, brightness 0-255+) in the shader's texture
    coordinates (1 = the nebula map once)"""
    maps = chicago_maps(xmap, defs, shader_tag)
    (mask_tag, _, mask_u, mask_v), (stars_tag, _, stars_u, stars_v) = maps[0], maps[1]
    mask = decode(xmap, bitmap_images(xmap, mask_tag, defs)[0], 4096).convert("RGB")
    field = decode(xmap, bitmap_images(xmap, stars_tag, defs)[0], 4096).convert("L")
    w, h = field.size
    texel = field.load()
    peaks = []
    for y in range(h):
        for x in range(w):
            v = texel[x, y]
            if not v:
                continue
            # (a peak: above its neighbours before it, not below those after)
            around = [(dx, dy) for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dx or dy]
            if all(texel[(x + dx) % w, (y + dy) % h] < v if (dy, dx) < (0, 0) else
                   texel[(x + dx) % w, (y + dy) % h] <= v for dx, dy in around):
                light = sum(texel[(x + dx) % w, (y + dy) % h] for dy in (-1, 0, 1) for dx in (-1, 0, 1))
                peaks.append(((x + 0.5) / w, (y + 0.5) / h, light))
    stars = []
    for i in range(max(1, round(stars_u))):
        for j in range(max(1, round(stars_v))):
            for x, y, light in peaks:
                u, v = (x + i) / stars_u, (y + j) / stars_v
                share = bilinear_wrapped(mask, (u * mask_u, v * mask_v))[0] / 255.0
                stars.append((u, v, STAR_TEXEL_SHARE * light * share))
    stars.sort(key=lambda star: -star[2])
    return stars[:count]


def export_stars(models, path):
    """ui/stars.bin (n64_render.c, the title's stars): 'H64T', the star
    count (u16), STAR_LEVELS, STAR_GRID, each level's brightness (u8), each
    cell's count of each level (u8, cells x levels), then each star's place
    in its cell (two u8), by cell, then by level. A star's direction from
    the eye is where its texture coordinate lies on the sky's triangles
    (UIModels.sky_faces). Returns the count written"""
    stars, faces = getattr(models, "stars", None), getattr(models, "sky_faces", [])
    if not stars or not faces:
        return 0
    # (the triangles by texture-space cell: a 64 x 64 grid over their span)
    us = [uv[0] for face in faces for _, uv in face]
    vs = [uv[1] for face in faces for _, uv in face]
    u0, v0, du, dv = min(us), min(vs), (max(us) - min(us)) / 64 or 1.0, (max(vs) - min(vs)) / 64 or 1.0
    grid = {}
    for n, face in enumerate(faces):
        fu = [uv[0] for _, uv in face]
        fv = [uv[1] for _, uv in face]
        for gx in range(int((min(fu) - u0) / du), int((max(fu) - u0) / du) + 1):
            for gy in range(int((min(fv) - v0) / dv), int((max(fv) - v0) / dv) + 1):
                grid.setdefault((gx, gy), []).append(n)

    def direction(u, v):
        for shift_u in (0, -1, 1):
            for shift_v in (0, -1, 1):
                su, sv = u + shift_u, v + shift_v
                for n in grid.get((int((su - u0) // du), int((sv - v0) // dv)), ()):
                    (pa, a), (pb, b), (pc, c) = faces[n]
                    det = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
                    if abs(det) < 1e-12:
                        continue
                    wb = ((su - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (sv - a[1])) / det
                    wc = ((b[0] - a[0]) * (sv - a[1]) - (su - a[0]) * (b[1] - a[1])) / det
                    if wb >= 0 and wc >= 0 and wb + wc <= 1:
                        return tuple(pa[k] + wb * (pb[k] - pa[k]) + wc * (pc[k] - pa[k]) for k in range(3))
        return None

    low = stars[-1][2]
    top = 255.0
    levels = [min(255, int(round(low * (top / low) ** (k / (STAR_LEVELS - 1))))) for k in range(STAR_LEVELS)]
    cells = 6 * STAR_GRID * STAR_GRID
    placed = []
    for u, v, light in stars:
        d = direction(u, v)
        if d is None:
            continue
        axis = max(range(3), key=lambda k: abs(d[k]))
        if abs(d[axis]) < 1e-9:
            continue
        sign = 1 if d[axis] > 0 else 0
        s1 = (d[(axis + 1) % 3] / abs(d[axis]) + 1) * 0.5 * STAR_GRID
        s2 = (d[(axis + 2) % 3] / abs(d[axis]) + 1) * 0.5 * STAR_GRID
        i, j = min(STAR_GRID - 1, int(s1)), min(STAR_GRID - 1, int(s2))
        a, b = min(255, int((s1 - i) * 256)), min(255, int((s2 - j) * 256))
        level = min(range(STAR_LEVELS), key=lambda k: abs(math.log(max(light, 1.0) / levels[k])))
        cell = ((axis * 2 + (1 - sign)) * STAR_GRID + j) * STAR_GRID + i
        placed.append((cell, level, a, b))
    placed.sort()
    counts = [0] * (STAR_LEVELS * cells)
    for cell, level, _, _ in placed:
        counts[cell * STAR_LEVELS + level] += 1
    if max(counts) > 255:
        raise ValueError("stars.bin: over 255 stars of one level in a cell")
    data = b"H64T" + struct.pack(">HBB", len(placed), STAR_LEVELS, STAR_GRID) + bytes(levels) + bytes(counts)
    data += b"".join(bytes((a, b)) for _, _, a, b in placed)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return len(placed)


def galaxy_strip(vertices, triangles, levels):
    """the galaxy band's triangles (GALAXY) cut to the rows of its texture
    that hold a texel above zero: the band is a strip of quads between
    columns of constant u, two vertices each (top and bottom, every column's
    at the same two v), each quad two triangles split along a diagonal. Each
    column's two vertices move along their edge (vertices changed in place)
    to the rows that the texels above zero of the quads beside it use, grown
    by GALAXY_GROW: the cut never passes such a texel, and neighbouring quads
    keep the same points on the edge they share (no T-junction, so no crack
    between them). A quad with no texel above zero is left out. Any other
    mesh is kept whole. (The maps' galaxy is cut so: polish space sky,
    sky.py.) Returns the triangles kept"""
    w, h = GALAXY_SIZE
    used = sorted({i for tri in triangles for i in tri})
    if not used:
        return triangles
    # (the texture repeats: the coordinates from their lowest whole ones)
    su = math.floor(min(vertices[i][2][0] for i in used))
    sv = math.floor(min(vertices[i][2][1] for i in used))
    texel = {i: ((vertices[i][2][0] - su) * w, (vertices[i][2][1] - sv) * h) for i in used}
    columns = sorted({round(texel[i][0], 3) for i in used})
    members = [sorted((i for i in used if round(texel[i][0], 3) == s), key=lambda i: texel[i][1]) for s in columns]
    column = {i: k for k, m in enumerate(members) for i in m}
    if any(len(m) != 2 for m in members) or len(triangles) != 2 * (len(members) - 1):
        return triangles
    top, bottom = texel[members[0][0]][1], texel[members[0][1]][1]
    if top >= bottom or any(texel[a][1] != top or texel[b][1] != bottom for a, b in members):
        return triangles
    for k in range(len(members) - 1):
        quad = [t for t in triangles if min(column[i] for i in t) == k]
        if len(quad) != 2 or any(max(column[i] for i in t) != k + 1 for t in quad):
            return triangles
        (a0, b0), (a1, b1) = members[k], members[k + 1]
        if set(quad[0]) | set(quad[1]) != {a0, b0, a1, b1} or (set(quad[0]) & set(quad[1])) not in (
                {a0, b1}, {b0, a1}):
            return triangles
    if columns[-1] > w or bottom > h:
        return triangles
    spans = []
    for k in range(len(columns) - 1):
        x0 = max(0, int(math.floor(columns[k] - GALAXY_GROW)))
        x1 = min(w, int(math.ceil(columns[k + 1] + GALAXY_GROW)))
        rows = [y for y in range(h) if any(levels[y * w + x] for x in range(x0, x1))]
        spans.append((rows[0] - GALAXY_GROW, rows[-1] + 1 + GALAXY_GROW) if rows else None)
    moved = {}
    for k, (a, b) in enumerate(members):
        near = [spans[q] for q in (k - 1, k) if 0 <= q < len(spans) and spans[q]]
        if not near:
            continue
        ta, tb = texel[a][1], texel[b][1]
        for i, t in ((a, min(tb, max(ta, min(n[0] for n in near)))), (b, min(tb, max(ta, max(n[1] for n in near))))):
            f = (t - ta) / (tb - ta)
            va, vb, v = vertices[a], vertices[b], vertices[i]
            moved[i] = (v[0], tuple(p + (q - p) * f for p, q in zip(va[1], vb[1])),
                        tuple(p + (q - p) * f for p, q in zip(va[2], vb[2])), v[3], v[4])
    for i, v in moved.items():
        vertices[i] = v
    return [t for t in triangles if spans[min(column[i] for i in t)]]


class UIModels(ModelConverter):
    """the menu's scene: the sky, baked small, and the ring"""

    # (title_region: none, no group but the ring's own node and no split)
    camera_region = None
    camera_path = ()
    ring_place = (1.0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0)

    def shader_texture(self, shader_datum, v_floor=lambda: 0):
        tag = self.map.tag(shader_datum)
        if tag is not None and tag.name.endswith("\\space"):
            return self.nebula_texture(tag)
        if tag is not None and tag.name.endswith(GALAXY):
            return self.galaxy_texture(tag)
        if tag is not None and tag.name.endswith(SKY_LEFT_OUT + (RING_SHADOW,)):
            return None, 0, None
        if tag is not None and tag.name.endswith(RING_HULL):
            return self.hull_texture(tag)
        if tag is not None and tag.name.endswith(RING_INNER):
            texture, flags, (base, _) = super().shader_texture(shader_datum, v_floor)
            image = decode(self.map, bitmap_images(self.map, self.map.tag(base), self.defs)[0], 4096)
            image = image.convert("RGB").resize(RING_ATLAS, Image.LANCZOS)
            return texture, flags, ("ring", image, texture, tag.name)
        return super().shader_texture(shader_datum, v_floor)

    def texture_windows(self, bitmap, vertices, triangles):
        if bitmap is not None and bitmap[0] == "nebula":
            # (SKY_SIZE) each vertex the nebula's colour where it lies, over
            # its brightest channel, times the texture's stretch undone; no
            # light; the texture whole (it covers the sphere once)
            _, hue, top = bitmap
            # (the stars' directions: where their texture coordinates lie on
            # these triangles, export_stars; before the colours replace the
            # light, the places and coordinates as converted)
            self.sky_faces = getattr(self, "sky_faces", []) + [
                tuple((vertices[i][1], vertices[i][2]) for i in tri) for tri in triangles]
            for i in {i for tri in triangles for i in tri}:
                v = vertices[i]
                colour = bilinear_wrapped(hue, v[2])
                brightest = max(colour)
                colour = tuple(c / brightest for c in colour) if brightest >= 1.0 else (1.0, 1.0, 1.0)
                vertices[i] = (v[0], v[1], v[2], tuple(c * top / 255.0 for c in colour), v[4])
            return None
        if bitmap is not None and bitmap[0] == "galaxy":
            _, texture, levels, low = bitmap
            for i in {i for tri in triangles for i in tri}:
                v = vertices[i]
                vertices[i] = (v[0], v[1], v[2], low, v[4])
            return [(texture, None, galaxy_strip(vertices, triangles, levels))]
        if bitmap is not None and bitmap[0] == "ring":
            _, image, whole, name = bitmap
            groups = self.ring_cells(image, name, vertices, triangles)
            # self-lit, under the shadow (RING_SHADOW)
            shadow = self.ring_shadow()
            for i in {i for _, _, tris in groups for tri in tris for i in tri}:
                v = vertices[i]
                vertices[i] = (v[0], v[1], v[2], shadow(v[1]), v[4])
            return groups
        if bitmap is not None and bitmap[0] == "hull":
            # the plating's colour on the vertices, times their light; the
            # texture whole (it repeats round the ring)
            tint = bitmap[1]
            for i in {i for tri in triangles for i in tri}:
                v = vertices[i]
                vertices[i] = (v[0], v[1], v[2], tuple(min(1.0, c * v[3]) for c in tint), v[4])
            return None
        return super().texture_windows(bitmap, vertices, triangles)

    def build_batches(self, vertices, triangles, texture, flags, st_of, batches, vertex_data, index_data):
        if self.current_tag == self.ring_tag:
            vertices, triangles = self.ring_split(vertices, triangles)
            vertices = self.ring_grouped(vertices, triangles)
        return super().build_batches(vertices, triangles, texture, flags, st_of, batches, vertex_data, index_data)

    def title_region(self, ring, points):
        """the ring's node matrix (scale, forward, left, up, position) and
        the title camera's points (name, position): the region whose ring
        vertices are grouped (ring_grouped), the points' bounding sphere
        RING_GROUP_REACH wider, and the camera's path (ring_split), the
        points of RING_CAMERA_PATH joined in its order"""
        self.ring_place = ring
        eyes = [p for _, p in points]
        if eyes:
            centre = [sum(p[k] for p in eyes) / len(eyes) for k in range(3)]
            self.camera_region = (centre, max(math.dist(p, centre) for p in eyes) + RING_GROUP_REACH)
        named = dict(points)
        self.camera_path = [tuple(named[n]) for n in RING_CAMERA_PATH if n in named]

    def path_distance(self, a, b, c):
        """the least distance from triangle abc (world places) to the
        camera's path, round from its last point to its first, sampled
        every 0.05 world units (the camera stays within ~0.2 units of these
        lines)"""
        best = math.inf
        path = self.camera_path
        for k in range(len(path)):
            p, q = path[k], path[(k + 1) % len(path)]
            n = max(1, int(math.dist(p, q) / 0.05))
            for j in range(n + 1):
                x = [p[m] + (q[m] - p[m]) * j / n for m in range(3)]
                best = min(best, point_triangle_distance(x, a, b, c))
        return best

    def ring_split(self, vertices, triangles):
        """the ring's triangles near the camera's path split (RING_SPLIT),
        a level at a time: a triangle within the level's reach at its
        shared edges' middles (in four when all three are shared); a
        neighbour at the edges it shares with them, in two or three pieces
        (a neighbour with two of its edges split and the third shared is
        split in four too), so that no edge has a corner of one triangle in
        its middle and the pieces meet without a gap. An edge that no other
        triangle of this texture group (one part's triangles of one
        texture, which build_batches takes together) shares is never split:
        it may border another texture group's triangle. A middle takes the
        mean of its edge's corners' places, texture coordinates and
        colours; corners at one place with other texture coordinates (a
        seam) each get their own middle, at the same place"""
        if not self.camera_path:
            return vertices, triangles
        vertices = list(vertices)
        ring = self.ring_place
        place = lambda i: tuple(round(c, 4) for c in vertices[i][1])
        edge = lambda t, e: frozenset((place(t[e]), place(t[(e + 1) % 3])))
        triangles = [tuple(t) for t in triangles]
        for reach in RING_SPLIT:
            world = {i: [ring[10 + k] + ring[0] * sum(vertices[i][1][j] * ring[1 + 3 * j + k] for j in range(3))
                         for k in range(3)] for t in triangles for i in t}
            box = [(min(p[k] for p in self.camera_path) - reach, max(p[k] for p in self.camera_path) + reach)
                   for k in range(3)]
            near = set()
            for n, t in enumerate(triangles):
                a, b, c = (world[i] for i in t)
                if any(min(a[k], b[k], c[k]) > box[k][1] or max(a[k], b[k], c[k]) < box[k][0] for k in range(3)):
                    continue
                if self.path_distance(a, b, c) < reach:
                    near.add(n)
            if not near:
                continue
            sharing = {}
            for n, t in enumerate(triangles):
                for e in range(3):
                    sharing.setdefault(edge(t, e), []).append(n)
            split, fours = set(), set(near)
            while True:
                for n in fours:
                    split.update(k for k in (edge(triangles[n], e) for e in range(3)) if len(sharing[k]) > 1)
                grown = set()
                for n, t in enumerate(triangles):
                    ks = [edge(t, e) for e in range(3)]
                    if n not in fours and sum(k in split for k in ks) >= 2 and \
                            all(k in split or len(sharing[k]) > 1 for k in ks):
                        grown.add(n)
                if not grown:
                    break
                fours |= grown
            middles = {}

            def middle(i, j):
                if (i, j) not in middles:
                    va, vb = vertices[i], vertices[j]
                    mean = lambda x, y: tuple((p + q) * 0.5 for p, q in zip(x, y))
                    normal = mean(va[4], vb[4])
                    length = math.sqrt(sum(c * c for c in normal)) or 1.0
                    shade = mean(va[3], vb[3]) if isinstance(va[3], tuple) else (va[3] + vb[3]) * 0.5
                    vertices.append((va[0], mean(va[1], vb[1]), mean(va[2], vb[2]), shade,
                                     tuple(c / length for c in normal)))
                    middles[(i, j)] = middles[(j, i)] = len(vertices) - 1
                return middles[(i, j)]

            out = []
            for t in triangles:
                cut = [edge(t, e) in split for e in range(3)]
                a, b, c = t
                if not any(cut):
                    out.append(t)
                elif all(cut):
                    ab, bc, ca = middle(a, b), middle(b, c), middle(c, a)
                    out += [(a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca)]
                else:
                    # (turned so that the split edge is (a, b), or the two are
                    # (a, b) and (b, c); the corners' order kept)
                    while not cut[0] or (sum(cut) == 2 and not cut[1]):
                        a, b, c = b, c, a
                        cut = cut[1:] + cut[:1]
                    if sum(cut) == 1:
                        ab = middle(a, b)
                        out += [(a, ab, c), (ab, b, c)]
                    else:
                        ab, bc = middle(a, b), middle(b, c)
                        out += [(ab, b, bc), (a, ab, c), (ab, bc, c)]
            triangles = out
        return vertices, triangles

    def ring_grouped(self, vertices, triangles):
        """the vertices with those of the triangles each on its group's
        node, at its place (in model units, as pack_pair rounds it) from
        its group's origin: near the title camera (title_region) the centre
        of its cube (RING_GROUP), else the ring's centre (node 0, the cube
        there). One place, one group, so a vertex that several batches
        share is the same numbers in each and their edges meet as before"""
        out = list(vertices)
        ring = self.ring_place
        for i in {i for tri in triangles for i in tri}:
            v = vertices[i]
            if v[0]:
                raise ValueError(f"{RING}: a vertex on node {v[0]} (the ring's groups take one node)")
            place = [max(-32768, min(32767, int(round(c * MODEL_SCALE)))) for c in v[1]]
            world = [ring[10 + k] + ring[0] * sum(place[j] / MODEL_SCALE * ring[1 + 3 * j + k] for j in range(3))
                     for k in range(3)]
            near = self.camera_region and math.dist(world, self.camera_region[0]) < self.camera_region[1]
            cube = tuple((c + RING_GROUP // 2) // RING_GROUP for c in place) if near else (0, 0, 0)
            node = self.ring_groups.setdefault(cube, len(self.ring_groups))
            if node >= RING_GROUPS_MAXIMUM:
                raise ValueError(f"{RING}: more than {RING_GROUPS_MAXIMUM} groups")
            out[i] = (node, tuple((c - k * RING_GROUP) / MODEL_SCALE for c, k in zip(place, cube))) + tuple(v[2:])
        self.node_counts[self.ring_tag] = len(self.ring_groups)
        return out

    def convert_part(self, part_address, nodes_inverse, u_scale, v_scale, *rest, **options):
        # (the ring's shadow is read in the same space as the part)
        self.part_space = (nodes_inverse, u_scale, v_scale)
        return super().convert_part(part_address, nodes_inverse, u_scale, v_scale, *rest, **options)

    def nebula_texture(self, tag):
        """the sky's nebula (SKY_SIZE): (texture, flags, ('nebula', the map
        blurred for the vertices' colour, the texture's stretch))"""
        image = space_nebula(self.map, self.defs, tag)
        self.stars = star_field(self.map, self.defs, tag)
        small = image.resize((SKY_SIZE, SKY_SIZE), Image.LANCZOS)
        brightest = [max(p) for p in small.getdata()]
        top = max(brightest) or 1
        grey = Image.new("L", small.size)
        grey.putdata([min(255, int(round(v * 255 / top))) for v in brightest])
        work = self.textures.out_dir / "tex" / f".{self.textures.map_name}"
        work.mkdir(parents=True, exist_ok=True)
        index = len(self.textures.textures)
        png = work / f"{self.textures.texture_prefix}nebula{index:02d}.png"
        grey.save(png)
        name = self.textures.make_sprite(png, "I8")
        from .level import Texture
        mean = image.resize((1, 1), Image.BOX).getpixel((0, 0))
        self.textures.textures.append(Texture(name, SKY_SIZE, SKY_SIZE, tuple(c / 255.0 for c in mean)))
        return index, 0, ("nebula", image.filter(ImageFilter.GaussianBlur(SKY_HUE_BLUR)), top)

    def galaxy_texture(self, tag):
        """the sky's galaxy band (GALAXY): (texture, flags, ('galaxy',
        texture, its texels' levels 0-15 by row, the ramp's dim colour))"""
        w, h = GALAXY_SIZE
        maps = chicago_maps(self.map, self.defs, tag)
        base = maps[0][0] if maps else None
        images = bitmap_images(self.map, base, self.defs) if base is not None else []
        if not images:
            return super().shader_texture(tag.datum)
        image = decode(self.map, images[0], 4096).convert("RGB")
        rgb = list(image.resize(GALAXY_SIZE, Image.LANCZOS).getdata())
        levels = [int(max(p) / 17.0 + 0.5) for p in rgb]
        grey = Image.new("L", GALAXY_SIZE)
        grey.putdata([v * 17 for v in levels])
        work = self.textures.out_dir / "tex" / f".{self.textures.map_name}"
        work.mkdir(parents=True, exist_ok=True)
        index = len(self.textures.textures)
        png = work / f"{self.textures.texture_prefix}galaxy{index:02d}.png"
        grey.save(png)
        name = self.textures.make_sprite(png, "I4")
        from .level import Texture
        mean = image.resize((1, 1), Image.BOX).getpixel((0, 0))
        self.textures.textures.append(Texture(name, w, h, tuple(c / 255.0 for c in mean)))
        # each channel out = I x (low + (1 - low) x I): least squares for
        # low over the texels above zero (I the texel's level / 15)
        low = []
        for k in range(3):
            num = den = 0.0
            for p, v in zip(rgb, levels):
                if v:
                    i = v / 15.0
                    x = i * (1.0 - i)
                    num += x * (p[k] / 255.0 - i * i)
                    den += x * x
            low.append(min(1.0, max(0.0, num / den)) if den else 0.0)
        return index, MATERIAL_TRANSPARENT | MATERIAL_GLOW, ("galaxy", index, levels, tuple(low))

    def hull_texture(self, tag):
        """the ring's outer surface (RING_HULL): (texture, flags, ('hull',
        tint)) -- the tint the vertices' colour"""
        so = self.f("ShaderModel")
        read = lambda field, fmt: struct.unpack(fmt, self.map.read(tag.address + so[field], struct.calcsize(fmt)))[0]
        base = struct.unpack("<I", self.map.read(tag.address + so["base map"] + 12, 4))[0]
        detail = struct.unpack("<I", self.map.read(tag.address + so["detail map"] + 12, 4))[0]
        image = decode(self.map, bitmap_images(self.map, self.map.tag(base), self.defs)[0], 4096).convert("RGB")
        colour = image.resize((1, 1), Image.BOX).getpixel((0, 0))
        grey = image.convert("L").resize((HULL_SIZE, HULL_SIZE), Image.LANCZOS)
        top = max(grey.getdata()) or 1
        grey = grey.point(lambda v: min(255, int(round(v * 255 / top))))
        mean = sum(grey.getdata()) / (HULL_SIZE * HULL_SIZE) / 255.0
        # the colour per unit of grey, the stretch undone: the vertices'
        luminance = (0.299 * colour[0] + 0.587 * colour[1] + 0.114 * colour[2]) or 1.0
        tint = tuple(min(1.0, c / luminance * top / 255.0) for c in colour)
        work = self.textures.out_dir / "tex" / f".{self.textures.map_name}"
        work.mkdir(parents=True, exist_ok=True)
        index = len(self.textures.textures)
        png = work / f"{self.textures.texture_prefix}hull{index:02d}.png"
        grey.save(png)
        command = [MKSPRITE, "--format", "I4", "--mipmap", "BOX", "--compress", "1"]
        detail_tag = self.map.tag(detail)
        if detail_tag is not None:
            # the detail about the plating's mean grey (the RDP blends toward
            # it, close up), repeating Halo's times per repeat of the base
            # map: texels of it per texel of the base, as a power of two
            d = decode(self.map, bitmap_images(self.map, detail_tag, self.defs)[0], 4096).convert("L")
            d = d.resize((HULL_DETAIL_SIZE, HULL_DETAIL_SIZE), Image.LANCZOS)
            d_mean = (sum(d.getdata()) / (HULL_DETAIL_SIZE * HULL_DETAIL_SIZE)) or 1.0
            d = d.point(lambda v: min(255, int(round(mean * 255 * v / d_mean))))
            detail_png = work / f"{self.textures.texture_prefix}hulldetail{index:02d}.png"
            d.save(detail_png)
            repeats = read("detail map scale", "<f") or 1.0
            scale_log = -max(0, round(math.log2(max(1.0, repeats * HULL_DETAIL_SIZE / HULL_SIZE))))
            command += ["--detail", f"{detail_png.as_posix()},I4,{HULL_DETAIL_FACTOR}",
                        "--detail-texparms", f"0,{scale_log},2048,0"]
        toolpaths.run(command + ["-o", str(png.parent), str(png)], check=True, capture_output=True)
        png.unlink()
        if detail_tag is not None:
            detail_png.unlink()
        from .level import Texture, share_file
        name = share_file(png.with_suffix(".sprite"), self.textures.out_dir / "tex", ".sprite")
        self.textures.used_textures.add(name)
        self.textures.textures.append(Texture(name, HULL_SIZE, HULL_SIZE, tuple(c / 255.0 for c in colour)))
        model_flags = struct.unpack("<H", self.map.read(tag.address + so["shader model flags"], 2))[0]
        return index, MATERIAL_TWO_SIDED if model_flags & 2 else 0, ("hull", tint)

    def ring_shadow(self):
        """a function of a point of the ring (its part's space) to the
        shadow's brightness there (RING_SHADOW): its texel where the
        shadow's surface lies, 1 where it does not"""
        nodes_inverse, u_scale, v_scale = self.part_space
        ring = next(t for t in self.map.tags if t.group_name == "mode" and t.name == RING)
        mf, gf, pf = self.f("Model"), self.f("ModelGeometry"), self.f("ModelGeometryPart")
        sc, sp = self.block(ring.address + mf["shaders"])
        shader_names = [self.map.tag(struct.unpack("<I", self.map.read(sp + i * 32 + 12, 4))[0]) for i in range(sc)]
        gc, gp = self.block(ring.address + mf["geometries"])
        pc, pp = self.block(gp + gf["parts"])
        psize = self.defs.size("ModelGeometryPart")
        triangles, image = [], None
        for p in range(pc):
            raw = self.map.read(pp + p * psize, psize)
            shader = struct.unpack_from("<h", raw, pf["shader index"])[0]
            tag = shader_names[shader] if 0 <= shader < len(shader_names) else None
            if tag is None or not tag.name.endswith(RING_SHADOW):
                continue
            image = decode(self.map, bitmap_images(self.map, chicago_maps(self.map, self.defs, tag)[0][0], self.defs)[0],
                           4096).convert("L")
            count = struct.unpack_from("<I", raw, pf["triangle count"])[0]
            pointer = struct.unpack_from("<I", raw, pf["triangle offset"])[0]
            vertex_count = struct.unpack_from("<I", raw, pf["vertex count"])[0]
            entry = struct.unpack_from("<I", raw, pf["vertex offset"])[0]
            data = self.map.read(struct.unpack("<I", self.map.read(entry + 4, 4))[0], vertex_count * 32)
            points = []
            for v in range(vertex_count):
                px, py, pz, _, _, _, tu, tv = struct.unpack_from("<3fIIIhh", data, v * 32)
                position = tuple(c * self.current_scale for c in transform_point(nodes_inverse[0], (px, py, pz)))
                points.append((position, (tu / 32767.0 * u_scale, tv / 32767.0 * v_scale)))
            indices = struct.unpack(f"<{count + 2}H", self.map.read(pointer, 2 * (count + 2)))
            for a, b, c in strip_triangles(indices):
                if max(a, b, c) < vertex_count:
                    triangles.append((points[a], points[b], points[c]))
        if image is None:
            return lambda point: 1.0
        width, height = image.size
        pixels = image.load()

        def sample(uv):
            x = (uv[0] - math.floor(uv[0])) * width - 0.5
            y = min(height - 1.0, max(0.0, uv[1] * height - 0.5))
            x0, y0 = math.floor(x), int(y)
            fx, fy = x - x0, y - y0
            y1 = min(height - 1, y0 + 1)
            value = 0.0
            for yy, wy in ((y0, 1 - fy), (y1, fy)):
                for xx, wx in ((x0 % width, 1 - fx), ((x0 + 1) % width, fx)):
                    value += pixels[xx, yy] * wx * wy
            return value / 255.0

        sub = lambda a, b: (a[0] - b[0], a[1] - b[1], a[2] - b[2])
        dot = lambda a, b: a[0] * b[0] + a[1] * b[1] + a[2] * b[2]

        def brightness(point):
            best = None
            for (pa, ua), (pb, ub), (pc_, uc) in triangles:
                e1, e2, w = sub(pb, pa), sub(pc_, pa), sub(point, pa)
                d00, d01, d11, d20, d21 = dot(e1, e1), dot(e1, e2), dot(e2, e2), dot(w, e1), dot(w, e2)
                denominator = d00 * d11 - d01 * d01
                if denominator <= 1e-12:
                    continue
                s = (d11 * d20 - d01 * d21) / denominator
                t = (d00 * d21 - d01 * d20) / denominator
                if s < -0.02 or t < -0.02 or s + t > 1.02:
                    continue
                closest = tuple(pa[k] + e1[k] * s + e2[k] * t for k in range(3))
                distance = math.sqrt(dot(sub(point, closest), sub(point, closest)))
                if distance < 0.5 and (best is None or distance < best[0]):
                    uv = (ua[0] + (ub[0] - ua[0]) * s + (uc[0] - ua[0]) * t,
                          ua[1] + (ub[1] - ua[1]) * s + (uc[1] - ua[1]) * t)
                    best = (distance, uv)
            return sample(best[1]) if best else 1.0

        return brightness

    def ring_cells(self, image, name, vertices, triangles):
        """the ring's inner surface by cell of its base map (RING_ATLAS):
        each triangle brought into the map's first repeat, cut along the
        cells' edges, each piece drawn with its cell's texture: [(texture,
        uv -> texels, triangles)]. New vertices (the cuts', the repeats'
        copies) are added to vertices"""
        aw, ah = image.size
        columns, rows = aw // CELL, ah // CELL
        # the map with a texel more all round: wrapped across (the map
        # repeats round the ring), clamped along
        edged = Image.new("RGB", (aw + 2, ah + 2))
        edged.paste(image, (1, 1))
        edged.paste(image.crop((aw - 1, 0, aw, ah)), (0, 1))
        edged.paste(image.crop((0, 0, 1, ah)), (aw + 1, 1))
        edged.paste(edged.crop((0, 1, aw + 2, 2)), (0, 0))
        edged.paste(edged.crop((0, ah, aw + 2, ah + 1)), (0, ah + 1))
        textures = {}
        groups = {}

        def lerp(a, b, t):
            va, vb = vertices[a], vertices[b]
            mix = lambda x, y: tuple(p + (q - p) * t for p, q in zip(x, y))
            n = mix(va[4], vb[4])
            length = math.sqrt(sum(c * c for c in n)) or 1.0
            vertices.append((va[0], mix(va[1], vb[1]), mix(va[2], vb[2]), va[3] + (vb[3] - va[3]) * t,
                             tuple(c / length for c in n)))
            return len(vertices) - 1

        cuts = {}

        def cut_point(a, b, axis, value):
            key = (min(a, b), max(a, b), axis, value)
            if key not in cuts:
                pa, pb = vertices[a][2][axis], vertices[b][2][axis]
                cuts[key] = lerp(a, b, (value - pa) / (pb - pa))
            return cuts[key]

        def split(polygon, axis, value):
            """a convex polygon (vertex indices) cut by the line uv[axis] =
            value: (below, above)"""
            below, above = [], []
            for i, a in enumerate(polygon):
                b = polygon[(i + 1) % len(polygon)]
                pa, pb = vertices[a][2][axis], vertices[b][2][axis]
                (below if pa < value else above).append(a)
                if (pa < value) != (pb < value):
                    point = cut_point(a, b, axis, value)
                    below.append(point)
                    above.append(point)
            return below, above

        shifted = {}

        def shift(index, du):
            """a copy of the vertex du repeats along"""
            if not du:
                return index
            key = (index, du)
            if key not in shifted:
                v = vertices[index]
                vertices.append((v[0], v[1], (v[2][0] + du, v[2][1]), v[3], v[4]))
                shifted[key] = len(vertices) - 1
            return shifted[key]

        for tri in triangles:
            du = -math.floor(min(vertices[i][2][0] for i in tri))
            pieces = [[shift(i, du) for i in tri]]
            for axis, count, size in ((0, columns * 2, aw), (1, rows, ah)):
                for k in range(1, count):
                    value = k * CELL / size
                    next_pieces = []
                    for polygon in pieces:
                        coordinates = [vertices[i][2][axis] for i in polygon]
                        if min(coordinates) < value < max(coordinates):
                            next_pieces.extend(p for p in split(polygon, axis, value) if len(p) >= 3)
                        else:
                            next_pieces.append(polygon)
                    pieces = next_pieces
            for polygon in pieces:
                u = sum(vertices[i][2][0] for i in polygon) / len(polygon)
                v = sum(vertices[i][2][1] for i in polygon) / len(polygon)
                column, row = int(u * aw // CELL), min(rows - 1, max(0, int(v * ah // CELL)))
                # (past the first repeat: the next one's copy)
                if column >= columns:
                    polygon = [shift(i, -1) for i in polygon]
                    column -= columns
                group = groups.setdefault((column, row), [])
                for k in range(1, len(polygon) - 1):
                    group.append((polygon[0], polygon[k], polygon[k + 1]))
        result = []
        for (column, row), tris in sorted(groups.items()):
            if (column, row) not in textures:
                crop = edged.crop((column * CELL, row * CELL, column * CELL + CELL + 2, row * CELL + CELL + 2))
                textures[(column, row)] = self.textures.write_texture(crop, f"{name} cell")
            x0, y0 = column * CELL - 1, row * CELL - 1
            result.append((textures[(column, row)], lambda uv, x0=x0, y0=y0: (uv[0] * aw - x0, uv[1] * ah - y0), tris))
        return result

    def object_models(self):
        found = []
        self.budgets = {}
        self.first_person = set()
        self.hands = set()
        self.units = set()
        self.ring_tag = None
        # (node 0: the ring's centre)
        self.ring_groups = {(0, 0, 0): 0}
        for tag in self.map.tags:
            if tag.group_name == "mode" and tag.name == RING:
                self.ring_tag = tag.index
            if tag.group_name == "mode" and tag.name in (SKY, RING):
                found.append(tag)
                self.budgets[tag.index] = 100000 if tag.name == SKY else RING_BUDGET
                # (for texture_windows: the nebula's colours, the ring's
                # cells)
                self.first_person.add(tag.index)
        # the sky first: drawn first (n64_menu.c)
        found.sort(key=lambda t: t.name != SKY)
        return found


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("map", type=Path)
    parser.add_argument("--filesystem", type=Path, required=True)
    parser.add_argument("--emblem", type=Path, help="SCREEN CHEAT's picture (assets/gametype/screen-cheat.png)")
    parser.add_argument("--carnage", action="store_true", help="the carnage report's header (multiplayer cartridges)")
    args = parser.parse_args()
    xmap = XboxMap(args.map)
    defs = TagDefinitions()
    # (the score: the cartridges with multiplayer games)
    fonts = [export_font(xmap, defs, t, args.filesystem / "fonts", args.carnage) for t in xmap.tags
             if t.group_name == "font" and t.name in FONTS]
    for t in xmap.tags:
        if t.group_name == "font" and t.name in HUD_FONTS:
            export_hud_faces(xmap, defs, t, args.filesystem / "fonts")
    pictures = export_pictures(xmap, defs, args.filesystem / "ui")
    if args.emblem:
        export_emblem(args.emblem, args.filesystem / "ui")
        pictures.append(EMBLEM_PICTURE)
    if args.carnage:
        pictures += export_carnage(xmap, defs, args.filesystem / "ui")
    else:
        # (a used folder's go)
        for picture in (args.filesystem / "ui").glob("carnage*.sprite"):
            picture.unlink()
    cameras, ring, points = export_scene(xmap, defs, args.filesystem / "ui")
    models = UIModels(xmap, Repacker(xmap, None).defs, "ui", args.filesystem)
    models.title_region(ring, points)
    sky = [t for t in xmap.tags if t.group_name == "mode" and t.name == SKY]
    if sky:
        # the sky's vertices at SKY_RADIUS, its batches drawn first and
        # without depth
        models.position_scales = {sky[0].index: SKY_RADIUS / 27000.0}
        models.extra_flags = {sky[0].index: MATERIAL_SKY | MATERIAL_TWO_SIDED}
        models.no_far = {t.index for t in xmap.tags if t.group_name == "mode"}
    stats = models.write(args.filesystem / "levels" / "ui.mdl")
    export_ring_groups(models, args.filesystem / "ui" / "scene.bin")
    export_stars(models, args.filesystem / "ui" / "stars.bin")
    from .level import write_list
    write_list(args.filesystem / "tex" / "ui.list", sorted(models.textures.used_textures))
    print(f"ui: {len(fonts)} fonts, {len(pictures)} pictures, {cameras} camera points, models {stats}")


if __name__ == "__main__":
    main()
