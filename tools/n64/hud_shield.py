"""Split screen's shield bar, with the health's cells nested under it as in one
player's HUD (hud.py HudExporter.redrawn).

One player's bar ends in a tail that comes down to the last line of the cells.
Halo's own picture for split screen has a tail that ends a line of 480 above
that; at 240 lines this is a whole row. And the cells as hud_raster.py draws
them, a whole number of columns apart, begin two columns left of the bar at 640
across in 4:3, and at 320 across in WIDESCREEN, where they touched the tail too.
Here the tail is one row longer, along its slope, and the bar begins where the
cells do or before them. The fill has the same shape, and its fill order is
stretched over it: a full shield reaches both ends, and half a shield still ends
in the middle. The bar's right side stays, and so do the cells, but for one
column at 320 across in WIDESCREEN.

Only where a map's HUD has Halo's three pictures at Halo's places (find): the
bar of a Custom Edition map author stays as it is.
"""

import struct

from .bitmaps import bitmap_images, decode

# split screen's shield and health as Halo's HUD tag has them: the place (the
# anchor offset), the picture (the CRC-32 of its RGBA texels) and, of the
# meters' picture, the rectangle
FRAME, METERS = "73a320a8", "aeb2de1f"
FILL, CELLS = (130, 0, 252, 31), (0, 65, 88, 79)
PANELS = {"shield panel background": ((-7, 1), FRAME, None),
          "shield panel meter": ((0, 0), METERS, FILL),
          "health panel meter": ((29, 11), METERS, CELLS)}
# the columns that the bar begins further left, by the pixels across for one of
# Halo's units. TIGHT (320 across in WIDESCREEN): the cells take 31 columns
# where Halo's bar has 28 or 29 before its tail (each picture is put on whole
# pixels by itself): there the tail is a column narrower and the cells stand a
# column further left
EARLIER = {1.0: 2, 0.75: 0, 0.5: 0, 0.375: 3}
TIGHT = 0.375


def find(exporter, fingerprint):
    """{(a bitmap tag's index, an image's number): "frame" or "fill"}, {} where
    a unit's HUD on the map draws one of the two and is not Halo's"""
    xmap, defs = exporter.map, exporter.defs
    fields = {f.name: o for o, f in defs.fields("UnitHUDInterface")}
    found, pictures = {}, {}

    def panel(tag, stem):
        """(its place, its picture, its rectangle), the picture's key"""
        def value(field, code="<h"):
            got = struct.unpack(code, xmap.read(tag.address + fields[f"{stem} {field}"], struct.calcsize(code)))
            return got if len(got) > 1 else got[0]

        bitmap = xmap.tag(value("meter bitmap" if stem.endswith("meter") else "interface bitmap", "<4I")[3])
        if bitmap is None or bitmap.group_name != "bitm" or \
                not all(value(f"{side} scale", "<f") in (0, 1) for side in ("width", "height")):
            return None, None
        sequence = value("sequence index")
        if stem.endswith("meter"):
            drawn = exporter.sequence_sprite(bitmap, sequence)
        else:
            whole = exporter.sequence_images(bitmap, sequence)
            drawn = (whole[0], None) if len(whole) == 1 else None
        if drawn is None:
            return None, None
        key = bitmap.index, drawn[0]
        if key not in pictures:
            images = bitmap_images(xmap, bitmap, defs)
            try:
                image = images[key[1]]
                pictures[key] = decode(xmap, image, max(image.width, image.height)), image.format
            except (IndexError, ValueError):
                return None, None
        image, source_format = pictures[key]
        box = drawn[1] and tuple(round(v * size) for v, size in zip(drawn[1], image.size * 2))
        return (value("anchor offset", "<2h"), fingerprint(image, source_format, bool(box)), box), key

    for tag in xmap.tags:
        if tag.group_name != "unhi":
            continue
        drawn = {stem: panel(tag, stem) for stem in PANELS}
        ours = [stem for stem, (seen, _) in drawn.items() if seen and seen[1:] in ((FRAME, None), (METERS, FILL))]
        if not ours:
            continue
        if any(seen != PANELS[stem] for stem, (seen, _) in drawn.items()):
            return {}
        found[drawn["shield panel background"][1]] = "frame"
        found[drawn["shield panel meter"][1]] = "fill"
    return found


def longer(sprite, across, fill):
    """the bar's frame, or its fill (fill: the fill order in the intensity),
    at the sprite's own pixels, longer: a row at the tail's end, the columns of
    EARLIER at the bar's beginning"""
    made = sprite.copy()
    width, height = sprite.size
    alpha = sprite.getchannel("A")
    rows = {}
    for y in range(height):
        box = alpha.crop((0, y, width, y + 1)).getbbox()
        if box:
            rows[y] = box[0], box[2]
    first, last = min(rows), max(rows)
    # (the bar's rows begin at the left, the tail's where the bar ends)
    bar = [y for y in rows if rows[y][0] < rows[first][0] + width // 4]
    tail = rows[max(bar) + 1][0]
    # the last row again a row lower, and the one before it in its place, each a
    # column further along the slope
    made.paste((*made.getpixel((0, 0))[:3], 0), (0, last, width, last + 1))
    for y in last - 1, last:
        left, right = rows[y]
        made.paste(sprite.crop((left, y, right, y + 1)), (left + 1, y + 1))
        if across == TIGHT:
            narrow(made, left + 1, y + 1, fill)
    for y in range(max(bar) + 1, last) if across == TIGHT else ():
        narrow(made, rows[y][0], y, fill)
    more = EARLIER[across]
    for y in bar if more else ():
        left = rows[y][0]
        if fill:
            # the fill order from end to end over the longer bar
            long = tail - 1 - left
            for x in range(-more, long + 1):
                made.putpixel((left + x, y), sprite.getpixel((left + round((x + more) * long / (long + more)), y)))
        else:
            # (the end as it is, further left; behind it the bar has one tone)
            end = left + round(6 * across)
            made.paste(sprite.crop((left, y, end, y + 1)), (left - more, y))
            made.paste(sprite.getpixel((end, y)), (end - more, y, end, y + 1))
    return made


def narrow(made, left, y, fill):
    """a row of the tail begun a column further right"""
    clear, line = made.getpixel((left, y)), made.getpixel((left + 1, y))
    made.putpixel((left, y), (*clear[:3], 0))
    if not fill:
        made.putpixel((left + 1, y), (*line[:3], max(clear[3], line[3])))


def longer_fill(sheet, across):
    """the meters' sprite with the longer fill"""
    box = round(FILL[0] * across), FILL[1] // 2, round(FILL[2] * across), (FILL[3] + 1) // 2
    made = sheet.copy()
    made.paste(longer(sheet.crop(box), across, True), box)
    if across == TIGHT:
        # (their first column is clear, and their rows end above the next meter)
        left, top, right, low = round(CELLS[0] * across), CELLS[1] // 2, round(CELLS[2] * across), CELLS[3] // 2
        cells = sheet.crop((left, top, right, low))
        made.paste((*cells.getpixel((0, 0))[:3], 0), (left, top, right, low))
        made.paste(cells.crop((1, 0, cells.width, cells.height)), (left, top))
    return made
