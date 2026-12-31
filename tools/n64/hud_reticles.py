"""The reticles in the HUD's sheets (hud.py HudExporter.collect), at the
pixels they are shown at.

Halo's reticles lie several to an image, their rectangles where they fit. At
half size, and again at three quarters across in WIDESCREEN, a rectangle
begins inside a texel, and the program draws whole texels from the one its
corner lies in (n64_hud.c): the pistol's ring lost its right side and got a
second column on its left. And a raster of the whole image has a ring's axis
inside a pixel: one pixel thick here, two there.

So each reticle has a cell of its own in its image (SHEETS): whole texels in
every set, its middle the aim pixel, where the zoomed views draw theirs. In it
stands the zoomed view's own drawing (hud_reticle_art.py, from
hudzoom/hud_zoom_art.py), and the map's sprite rectangle becomes the cell
(HudExporter.changed). An element is centred on its rectangle, so it stays
where Halo has it. In hud.py's full-width sets, for 640x240, a reticle is drawn
for those pixels: its curves and slants in soft steps (hud_reticle_fine.py,
from hudzoom/hud_fine_art.py).

At 480 lines, and on displays between 320 and 640 across, the HUD is the
half-size set, enlarged. For one player each reticle has a sprite of its own
there, drawn for the display's pixels (FINE_SETS; HudExporter.write_fine):
the program draws the one that the player sees in its image's place, where the
heap has room to spare (n64_hud.c fine_quad). The same is done at 640x240 for
the reticles that split screen draws from the full-width sheets too (in_sheet),
where they stay as they are: the sniper rifle's ring, the Warthog driver's
mark, those of an image without a second sprite, and those of an image that a
HUD draws at another size than Halo's or at full size there (kept).

Split screen draws a reticle at half its size, one texel of two: a ring would
be dots. So each image has a second sprite, half as large, with the zoomed
views' split screen drawings in the same cells (HudExporter.append_split): the
program draws it in the image's place there (n64_hud.c split_of).

Only Halo's own reticles, each in the image and at the place where Halo has
it: a map author's stay as they are, also one that is another of Halo's images.
"""

import math
import struct

from PIL import Image

from .bitmaps import bitmap_images, decode
from .hud_reticle_art import ART
from .hud_reticle_fine import FINE

RETICLES = "ui\\hud\\bitmaps\\combined\\hud_reticles"
SCOPE = "ui\\hud\\bitmaps\\sniper\\hud_reticles_scope"
ALONE = ((0, 0, 64, 64),)
# a sheet -> its reticles: the sequence, Halo's rectangles for it (the Xbox's
# and the PC's sniper sheets differ), its cell (texels of Halo's image, on
# multiples of 8: 3 texels in WIDESCREEN), the drawing, the rows it stands off
# the cell's middle, the scale Halo draws it at (the drawing has it already).
# The Warthog driver's mark: Halo's place is between two rows, the zoomed
# view's drawing on the upper one
SHEETS = {
    RETICLES: (
        (0, ((0, 0, 66, 66),), (0, 0, 64, 64), "assault_rifle", 0, 1.0),
        (1, ALONE, ALONE[0], "banshee", 0, 1.0),
        (2, ALONE, ALONE[0], "warthog_gunner", 0, 1.0),
        (3, ALONE, ALONE[0], "plasma_pistol", 0, 1.0),
        (4, ALONE, ALONE[0], "plasma_rifle", 0, 1.0),
        (6, ALONE, ALONE[0], "needler", 0, 1.0),
        (7, ((94, 0, 122, 28),), (96, 0, 128, 32), "unarmed", 0, 1.0),
        (8, ((66, 0, 94, 28),), (64, 0, 96, 32), "pistol", 0, 1.0),
        (9, ALONE, ALONE[0], "rocket_launcher", 0, 1.0),
        (10, ALONE, ALONE[0], "shotgun", 0, 1.0),
        (11, ALONE, ALONE[0], "scorpion", 0, 1.0),
        (12, ALONE, ALONE[0], "covenant_turret", 0, 1.0),
        (13, ALONE, ALONE[0], "ghost", 0, 1.0),
        (14, ((0, 66, 18, 76),), (0, 64, 32, 80), "warthog_driver", -1, 1.0),
        (15, ALONE, ALONE[0], "fuel_rod", 0, 1.0),
        (16, ALONE, ALONE[0], "rocket_warthog", 0, 0.8),
    ),
    SCOPE: ((0, ((32, 0, 50, 18), (51, 0, 63, 12)), (0, 48, 16, 64), "sniper_rifle", 0, 1.0),),
}
# a drawing -> the images of Halo's (width, height, hud.py fingerprint) that its
# reticle lies in, each at the rectangle of the same place in SHEETS: the same in
# every one of Halo's maps, but for the Xbox's and the PC's sniper sheets
IMAGES = {
    **dict.fromkeys(("assault_rifle", "unarmed", "pistol", "warthog_driver"), ((128, 128, "1485c2de"),)),
    "banshee": ((64, 64, "86d861d7"),), "warthog_gunner": ((64, 64, "5ae5a3c0"),),
    "plasma_pistol": ((64, 64, "7b58b106"),), "plasma_rifle": ((64, 64, "f4307c18"),),
    "needler": ((64, 64, "a76a5967"),), "rocket_launcher": ((64, 64, "b093f3a2"),),
    "shotgun": ((64, 64, "c29519e1"),), "scorpion": ((64, 64, "35bd2c2c"),),
    "covenant_turret": ((64, 64, "1d3f34f4"),), "ghost": ((64, 64, "90bb8745"),),
    "fuel_rod": ((64, 64, "dee6f34e"),), "rocket_warthog": ((64, 64, "cf3d1c4d"),),
    "sniper_rifle": ((64, 64, "0803389d"), (64, 64, "6fbbf959")),
}
# (merge.py's name for the PC maps' sheet beside the Xbox's)
SHEETS[RETICLES + "\\pc_expansion"] = SHEETS[RETICLES]


def sprites(exporter, tag):
    """each sprite of a bitmap: (its sequence, its record's address, its image, its rectangle in the image's texels)"""
    defs, read = exporter.defs, exporter.map.read
    bitmap, sequence, sprite = ({f.name: o for o, f in defs.fields(name)}
                                for name in ("Bitmap", "BitmapGroupSequence", "BitmapGroupSprite"))
    images = bitmap_images(exporter.map, tag, defs)
    count, pointer = struct.unpack("<iI", read(tag.address + bitmap["bitmap group sequence"], 8))
    for k in range(max(count, 0)):
        n, first = struct.unpack("<iI", read(pointer + k * defs.size("BitmapGroupSequence") + sequence["sprites"], 8))
        for j in range(max(n, 0)):
            at = first + j * defs.size("BitmapGroupSprite")
            index = struct.unpack("<h", read(at + sprite["bitmap index"], 2))[0]
            left, right, top, bottom = struct.unpack("<ffff", read(at + sprite["left"], 16))
            if 0 <= index < len(images) and all(map(math.isfinite, (left, right, top, bottom))):
                w, h = images[index].width, images[index].height
                yield k, at, index, (left * w, top * h, right * w, bottom * h)


def overlays(exporter, tag):
    """each overlay of the weapon HUDs' crosshairs that draw a bitmap: (its record's address, its sequence, its
    scales)"""
    defs, read = exporter.defs, exporter.map.read
    hud, crosshair, overlay = ({f.name: o for o, f in defs.fields(name)} for name in (
        "WeaponHUDInterface", "WeaponHUDInterfaceCrosshair", "WeaponHUDInterfaceCrosshairOverlay"))
    for user in exporter.map.tags:
        if user.group_name != "wphi":
            continue
        count, pointer = struct.unpack("<iI", read(user.address + hud["crosshairs"], 8))
        for k in range(max(count, 0)):
            at = pointer + k * defs.size("WeaponHUDInterfaceCrosshair")
            datum = struct.unpack("<I", read(at + crosshair["crosshair bitmap"] + 12, 4))[0]
            if exporter.map.tag(datum) is not tag:
                continue
            n, first = struct.unpack("<iI", read(at + crosshair["crosshair overlays"], 8))
            for j in range(max(n, 0)):
                record = first + j * defs.size("WeaponHUDInterfaceCrosshairOverlay")
                yield (record, struct.unpack("<h", read(record + overlay["sequence index"], 2))[0],
                       struct.unpack("<ff", read(record + overlay["width scale"], 8)))


def find(exporter, bitmaps, fingerprint):
    """the reticles' images -- {(the bitmap tag's index, the image): (its cells, ((cell, drawing, rows), ...),
    whether the image has more)} -- and the map's fields that change with them, {(the record's address, the field): its
    bytes, big-endian}"""
    found, changed = {}, {}
    for tag in bitmaps:
        sheet = {row[0]: row for row in SHEETS.get(tag.name, ())}
        if not sheet:
            continue
        images = {}
        for sprite in sprites(exporter, tag):
            images.setdefault(sprite[2], []).append(sprite)
        drawn = list(overlays(exporter, tag))
        for index, parts in images.items():
            mine = [(sheet[k], at, box) for k, at, _, box in parts
                    if k in sheet and any(near(box, one) for one in sheet[k][1])]
            if not mine:
                continue
            image = bitmap_images(exporter.map, tag, exporter.defs)[index]
            try:
                texels = decode(exporter.map, image, max(image.width, image.height))
            except ValueError:
                continue
            # (another of Halo's images in a sequence, or another place in its own, is its author's choice)
            picture = image.width, image.height, fingerprint(texels)
            mine = [(row, at, box) for row, at, box in mine
                    if any(picture == own and near(box, one) for one, own in zip(row[1], IMAGES[row[3]]))]
            known = {at for _, at, _ in mine}
            rest = [box for _, at, _, box in parts if at not in known]
            if not mine or any(apart(row[2], box) is False for row, _, _ in mine for box in rest) or \
                    any(not near(scales, (row[5],) * 2) for row, _, _ in mine if row[5] != 1.0
                        for _, k, scales in drawn if k == row[0]):
                continue
            found[tag.index, index] = tuple((row[2], row[3], row[4]) for row, _, _ in mine), bool(rest)
            for row, at, _ in mine:
                left, top, right, bottom = row[2]
                for field, value in (("left", left / image.width), ("right", right / image.width),
                                     ("top", top / image.height), ("bottom", bottom / image.height)):
                    changed[at, field] = struct.pack(">f", value)
                for record, k, _ in drawn if row[5] != 1.0 else ():
                    if k == row[0]:
                        changed[record, "width scale"] = changed[record, "height scale"] = struct.pack(">f", 1.0)
    return found, changed


def kept(exporter, bitmaps, found):
    """of the images that find gave those with a reticle that a weapon's HUD draws at another size than Halo's own, or
    at full size in split screen too, {(the bitmap tag's index, the image)}: that HUD draws it from the image's own
    sprite in every picture, so the full-width sheet keeps the drawings that it had. (The rocket Warthog's on Custom
    Edition maps: the rocket launcher's at 0.8, ce_prepare.py)"""
    flags = next(o for o, f in exporter.defs.fields("WeaponHUDInterfaceCrosshairOverlay") if f.name == "scaling flags")
    made = set()
    for tag in bitmaps:
        sheet = {row[0]: row for row in SHEETS.get(tag.name, ())}
        if not sheet:
            continue
        images = {k: index for k, _, index, _ in sprites(exporter, tag)}
        for record, k, scales in overlays(exporter, tag):
            if k in sheet and (tag.index, images.get(k)) in found and (
                    not near(scales, (sheet[k][5],) * 2) or
                    0.25 in ART[sheet[k][3]] and exporter.map.read(record + flags, 2)[0] & 2):  # (don't scale size)
                made.add((tag.index, images[k]))
    return made


def near(a, b):
    return all(abs(x - y) < 0.01 for x, y in zip(a, b))


def apart(a, b):
    """whether two rectangles share nothing"""
    return a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]


def halved(cells):
    """the reticles of an image that split screen draws at half size (not the sniper rifle's, the Warthog driver's)"""
    return tuple(cell for cell in cells if 0.25 in ART[cell[1]])


def in_sheet(name, others):
    """whether a reticle's drawing for 640x240 is in the full-width sheet: not where split screen draws it from there,
    at full size or, its image holding other things too, at half size (HudExporter.append_split); others: that, or its
    image is one of kept's"""
    return 0.25 in ART[name] and not others


# the sets of sprites that <map>-fine.list names (n64_hud.c fine_set): a set's letter there, its drawings, and whether
# they are only those that the full-width sheets do not have (in_sheet). In turn for 640x480; 640x480 in WIDESCREEN,
# and 512x480; 240 lines and 480 or 520 across; 640x240 and its WIDESCREEN
FINE_SETS = (("f", "640x480", False), ("w", "640x480-ws", False), ("m", "640x240-ws", False), ("h", "640x240", True),
             ("x", "640x240-ws", True))


def fine(name, grid):
    """a drawing for the finer pixels (hud_reticle_fine.py): (its picture, its left column and its top row, pixels
    from the aim point)"""
    left, top, columns, mirrored, rows = FINE[name][grid]
    kept = (columns + 1) // 2 if mirrored else columns
    rows = [row.rjust(kept, "0") for row in rows.split()]
    if mirrored:
        rows = [row + row[:columns // 2][::-1] for row in rows]
    if mirrored == "xy":
        rows += rows[-2::-1]
    made = Image.new("RGBA", (columns, len(rows)), (255, 255, 255, 0))
    made.putdata([(255, 255, 255, int(alpha, 16) * 17) for row in rows for alpha in row])
    return made, left, top


def fine_sprites(reticles):
    """<map>-fine.list for these reticles, ((their image's sprite number, its cells, in_sheet's others), ...): its
    lines "#" -- the image, the cell in the half-size set's texels, 1 where the full-width sheet has its fine drawing --
    and then of each sprite (its picture, what follows its name: "/", the set's letter, the reticle's place among those
    lines, its left column and top row from the cell's middle, in pixels). At 640x240 a drawing has its middle on the
    view's, but the sniper rifle's ring a pixel right of it, as the old one under it and the lines of its scope"""
    every = [(number, *cell, in_sheet(cell[1], others)) for number, cells, others in reticles for cell in cells]
    lines = [f"#{number} {left // 2} {top // 2} {right // 2} {bottom // 2} {int(there)}"
             for number, (left, top, right, bottom), _, _, there in every]
    made = []
    for letter, grid, left_out in FINE_SETS:
        for k, (_, _, name, rows, there) in enumerate(every):
            if not (left_out and there):
                picture, column, row = fine(name, grid)
                column += left_out and name == "sniper_rifle"
                made.append((picture, f"/{letter}{k} {column} {row + rows * (2 if '480' in grid else 1)}"))
    return lines, made


def draw(sheet, cells, full_width, squeezed, split=False, others=False):
    """a sheet's sprite (straight alpha) with its reticles in their cells; full_width: the drawings for 640x240, or,
    where split screen draws them from it (in_sheet, others), each pixel twice across, as the zoomed views draw theirs;
    split: at half the size, split screen's"""
    made, wide = sheet.copy(), 2 if full_width else 1
    down = 4 if split else 2
    across = (0.75 if squeezed else 1) / down
    for (left, top, right, bottom), name, rows in cells:
        x0, y0, x1, y1 = round(left * across), top // down, round(right * across), bottom // down
        cell = Image.new("RGBA", (x1 - x0, y1 - y0), (255, 255, 255, 0))
        if full_width and not split and in_sheet(name, others):
            cell = Image.new("RGBA", (cell.width * 2, cell.height), (255, 255, 255, 0))
            picture, column, row = fine(name, "640x240-ws" if squeezed else "640x240")
            cell.paste(picture, (cell.width // 2 + column, cell.height // 2 + rows + row))
            made.paste(cell, (x0 * wide, y0))
            continue
        column, row, layers = ART[name][across]
        for alpha, bits in layers:
            for y, line in enumerate(bits.split()):
                line = int(line, 16)
                for x in range(line.bit_length()):
                    if line >> x & 1:
                        cell.putpixel(((x1 - x0) // 2 - column + x, (y1 - y0) // 2 + rows - row + y),
                                      (255, 255, 255, alpha))
        made.paste(cell.resize((cell.width * wide, cell.height), Image.NEAREST), (x0 * wide, y0))
    return made
