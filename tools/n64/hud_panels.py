"""The HUD's panels that 320 pixels across have no room for as Halo lays them
out (hud.py HudExporter.collect): a type glyph and a count side by side.

The grenades' glyph as a raster draws it stands one pixel from the count, and
in WIDESCREEN touches it. The split screen's rounds -- the rounds loaded, a
multiplication sign with a round, the magazines -- have the same fault. Here
the glyphs are narrower, set by hand (GLYPHS), and the parts stand a pixel or
two from where Halo's units put them (MOVES). A map's half-size lists say
which (lines; n64_hud.c n64_hud_place). In split screen both panels are cards
of their own where every count is Halo's (hud_cards.py), and the rounds' parts
are not needed.

A panel is known by its data (PANELS): the same digits and pictures at the
same places as Halo's. The PC version's pictures are Halo's in another
format, texel for texel; a Custom Edition map author's own panel is not
touched.
"""

import struct
import zlib

from PIL import Image

from . import hud_cards
from .bitmaps import bitmap_images, decode

# Halo's pictures, the CRC-32 of their RGBA texels: the counter's digits, the
# frag, the plasma grenade, the multiplication sign with a round
DIGITS, FRAG, PLASMA, ROUNDS = "3f651b9a", "472a22e2", "969a4d90", "7588d813"
# the elements' view types: every one, split screen's
ANY, SPLIT = 0, 2
# each panel's layouts, each a HUD tag's: its parts' names, their places (the
# tag's anchor offsets, from the top left corner), the views they are drawn in,
# and what is drawn there and nothing else: a count of so many digits or a
# picture
COUNT = ("count", (107, 3), ANY, 1)
PANELS = {
    "grenades": ((COUNT, ("frag", (90, 4), ANY, FRAG)), (COUNT, ("plasma", (88, 2), ANY, PLASMA))),
    "rounds": ((("loaded", (25, 3), SPLIT, 2), ("times", (36, 4), SPLIT, ROUNDS), ("magazines", (65, 3), SPLIT, 2)),),
}
# the pixels a part moves right, at 320 across and in WIDESCREEN
MOVES = {0.5: {"frag": -1}, 0.375: {"count": 2, "loaded": 1}}
# the glyphs, from their image's corner ("+": about half strength); the frag
# and the plasma grenade two clear pixels or more from the count and one from
# the frame. The multiplication sign: in WIDESCREEN alone, no room for the
# round; else times_apart
GLYPHS = {
    "frag": {0.5: ".##. ...# +##. ###. +#+.", 0.375: ".## #.# ##. ##. ##."},
    "plasma": {0.5: "..... ..... .+##+ .#### .#### .+##+", 0.375: ".... .... .+#+ .### .### .+#+"},
    "times": {0.375: "..... ..... ..#.# ...#. ..#.#"},
}


def glyph(name, across, size):
    """a glyph set by hand (straight: white, its shape the alpha) in a picture
    of size"""
    made = Image.new("RGBA", size, (255, 255, 255, 0))
    for y, row in enumerate(GLYPHS[name][across].split()):
        for x, c in enumerate(row):
            if c != ".":
                made.putpixel((x, y), (255, 255, 255, 255 if c == "#" else 136))
    return made


def times_apart(rounds):
    """the multiplication sign with a round (its picture at half size): the
    sign a pixel further right, off the count before it, the round where it
    is"""
    alpha = rounds.getchannel("A")
    # (what the sprite's four bits keep)
    ink = [alpha.crop((x, 0, x + 1, rounds.height)).getextrema()[1] >= 16 for x in range(rounds.width)]
    made = rounds.copy()
    made.paste(rounds.crop((0, 0, ink.index(False, ink.index(True)), rounds.height)), (1, 0))
    return made


def find(exporter, bitmaps, scales):
    """a map's panels that are Halo's: ({(a bitmap tag's index, an image's
    number): the glyph drawn as that image's sprite, or for "times" its name
    and the rounds' image}, {a part's name: (its place, the image drawn there
    in its own's stead, or None)}, the panels that are not, by name, split
    screen's cards: hud_cards.find)"""
    xmap, defs = exporter.map, exporter.defs
    by_index = {t.index: t for t in bitmaps}
    texels = {}
    # what each HUD tag draws at each place, and the images they draw, where;
    # each tag's counts, signs and faces as hud_cards.find takes them
    drawn, used, elements = [], {}, []

    def value(address, name, field, code="<h"):
        offset = next(o for o, f in defs.fields(name) if f.name == field)
        got = struct.unpack(code, xmap.read(address + offset, struct.calcsize(code)))
        return got if len(got) > 1 else got[0]

    def block(address, name, field):
        entry = next(f for _, f in defs.fields(name) if f.name == field).struct
        count, pointer = value(address, name, field, "<iI")
        return [(pointer + k * defs.size(entry), entry) for k in range(max(0, min(count, 64)))]

    def bitmap(address, name, field):
        tag = xmap.tag(value(address, name, field, "<4I")[3])
        return by_index.get(tag.index) if tag is not None else None

    def picture(tag, index):
        """an image's CRC-32, "" where it is not drawn at its own size"""
        if (tag.index, index) not in texels:
            images = bitmap_images(xmap, tag, defs)
            try:
                # (none of that number: a map author's bitmap without images)
                image = images[index] if index < len(images) else None
                img = decode(xmap, image, max(image.width, image.height)).convert("RGBA") if image else None
            except ValueError:
                img = None
            texels[tag.index, index] = img, f"{zlib.crc32(img.tobytes()):08x}" if img else ""
        return "" if any(min(s) < 0.75 for s in scales.get(tag.index, ())) else texels[tag.index, index][1]

    def halos(address, name, stem, what):
        """what an element draws, "" where it is not at its own size (a scale of 0 is one: hud.py drawn_scales)"""
        scales = [value(address, name, f"{stem}{side} scale", "<f") for side in ("width", "height")]
        return what if all(scale in (0, 1) for scale in scales) else ""

    def number(address, name, stem, view, corner, state=0):
        place = value(address, name, stem + "anchor offset", "<2h")
        count = value(address, name, stem + "maximum number of digits", "<b")
        drawn[-1].setdefault(place, set()).add((corner, view, count))
        # (split screen's cards have no point, no "m" and no zoomed count: any
        # flag but the zeros in front)
        plain = not value(address, name, stem + "number of fractional digits", "<b") and \
            not value(address, name, stem + "flags", "<B") & ~1
        if count:
            elements[-1].append((corner, "count", place, view, state, count if plain else -1, None))

    def face(address, name, stem, view, corner):
        """a picture drawn whole behind a count"""
        tag = bitmap(address, name, stem + "interface bitmap")
        for index in exporter.sequence_images(tag, value(address, name, stem + "sequence index")) if tag is not None else ():
            place = value(address, name, stem + "anchor offset", "<2h")
            what = halos(address, name, stem, picture(tag, index))
            elements[-1].append((corner, "face", place, view, 0, what, (tag.index, index)))

    def glyphs(address, name, stem, items, view, corner, state=0):
        tag = bitmap(address, name, stem + "overlay bitmap")
        for at, entry in block(address, name, items) if tag is not None else ():
            for index in exporter.sequence_images(tag, value(at, entry, "sequence index")):
                place = value(at, entry, "anchor offset", "<2h")
                used.setdefault((tag.index, index), set()).add(place)
                drawn[-1].setdefault(place, set()).add((corner, view, picture(tag, index)))
                what = halos(at, entry, "", picture(tag, index))
                elements[-1].append((corner, "sign", place, view, state, what, (tag.index, index)))

    def faces(address, name):
        """the pictures of a unit's HUD: the cards' panel and frame are known by their picture alone (n64_hud_card)"""
        for _, field in list(defs.fields(name)):
            if field.name.endswith("interface bitmap"):
                tag = bitmap(address, name, field.name)
                index = value(address, name, field.name[:-len("interface bitmap")] + "sequence index")
                for index in exporter.sequence_images(tag, index) if tag is not None else ():
                    elements[-1].append((None, "face", None, ANY, 0, picture(tag, index), (tag.index, index)))
            elif field.kind == "TagReflexive":
                for at, entry in block(address, name, field.name):
                    faces(at, entry)

    digits, sheets = set(), set()
    for tag in xmap.tags:
        drawn.append({})
        elements.append([])
        if tag.group_name == "hud#":
            sheet = bitmap(tag.address, "HUDNumber", "digits bitmap")
            digits.add(picture(sheet, 0) if sheet is not None else "")
            sheets.add((sheet.index, 0) if sheet is not None else None)
        elif tag.group_name == "grhi":
            name, stem = "GrenadeHUDInterface", "total grenades "
            corner = value(tag.address, name, "anchor")
            number(tag.address, name, stem + "numbers ", ANY, corner)
            glyphs(tag.address, name, stem, stem + "overlays", ANY, corner)
            for back in ("background ", stem + "background "):
                face(tag.address, name, back, ANY, corner)
        elif tag.group_name == "unhi":
            faces(tag.address, "UnitHUDInterface")
        elif tag.group_name == "wphi":
            name = "WeaponHUDInterface"
            corner = value(tag.address, name, "anchor")
            for at, entry in block(tag.address, name, "number elements"):
                number(at, entry, "", value(at, entry, "allowed view type"), corner, value(at, entry, "state attached to"))
            for at, entry in block(tag.address, name, "overlay elements"):
                glyphs(at, entry, "", "overlays", value(at, entry, "allowed view type"), corner,
                       value(at, entry, "state attached to"))
            for at, entry in block(tag.address, name, "static elements"):
                face(at, entry, "", value(at, entry, "allowed view type"), corner)

    def is_halos(layouts):
        """each layout has its tag, and no tag has a part of one"""
        found = set()
        for tag in drawn:
            whole = {layout for layout in layouts
                     if all(tag.get(place) == {(0, view, what)} for _, place, view, what in layout)}
            if not whole and any(place in tag for layout in layouts for _, place, _, _ in layout):
                return False
            found |= whole
        return found == set(layouts)

    cards = hud_cards.find(elements, sheets.pop() if digits == {DIGITS} and len(sheets) == 1 else None)
    sprites, parts, unknown = {}, {}, []
    for panel, layouts in PANELS.items():
        if panel == "rounds" and cards:
            continue
        known, own = digits == {DIGITS} and is_halos(layouts), {}
        for part, place, _, what in {rule for layout in layouts for rule in layout} if known else ():
            at = next((k for k in sorted(used) if picture(by_index[k[0]], k[1]) == what), None)
            rounds = None
            if part == "times":
                # (the rounds' picture is one player's too: the split screen's
                # own is the sprite of an image that no tag draws)
                rounds, count = texels[at][0], len(bitmap_images(xmap, by_index[at[0]], defs))
                at = next(((at[0], k) for k in range(count) if (at[0], k) not in used), None)
                known = known and at is not None
            elif at is not None:
                known = known and used[at] == {place}
            own[part] = place, at, rounds
        if not known:
            unknown.append(panel)
            continue
        for part, (place, at, rounds) in sorted(own.items()):
            if at is not None:
                sprites[at] = (part, rounds) if rounds else (part,)
            parts[part] = place, at if rounds else None
    return sprites, parts, unknown, cards


def lines(parts, across, number):
    """the half-size lists' lines that place a map's parts (n64_hud.c
    n64_hud_place): "#>", the part's place in its tag, the pixels it moves
    right, the sprite drawn there (number: an image's), -1 its own"""
    out = []
    for part, (place, image) in parts.items():
        move, sprite = MOVES[across].get(part, 0), number(image) if image else -1
        if move or sprite >= 0:
            out.append(f"#>{place[0]} {place[1]} {move} {sprite}\n")
    return "".join(out)
