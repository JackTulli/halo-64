"""The HUD's panels whose glyph and count are set by hand at 320 across
(tools/n64/hud_panels.py) without game data: at every place a view gives them,
4:3 and WIDESCREEN, clear pixels part a glyph and its count; a map's panels are
known by the pictures and the places of its HUD tags (made up here, in a memory
with a small layout of the tags' fields), a map author's own are left alone;
the lines a list begins with fit the program's line."""
import math
import struct
import unittest
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from tools.n64 import hud, hud_cards, hud_panels, hud_raster

HALF, WIDESCREEN = 0.5, 0.375


def left_edges(across):
    """the x of the HUD's window in Halo's units, and the view's middle, for
    1 to 4 views and each HUD INSET (n64_render_game.c)"""
    for left, right in ((0, 640), (0, 320), (320, 640)):
        for inset in range(17):
            x, middle = left + (4 if left else 16) + 2 * inset, (left + right) / 2
            yield int(middle + (x - middle) * 4 / 3) if across == WIDESCREEN else x, middle


def columns(rows, left, strong="#+"):
    """the screen's columns of each row's ink"""
    return [{left + x for x, c in enumerate(row) if c in strong} for row in rows]


def clear_between(a, b):
    """the least clear columns from a's ink to b's, right of it, over the rows
    both have and their neighbours"""
    return min(min(b[y + d]) - max(row) - 1 for y, row in enumerate(a) for d in (-1, 0, 1)
               if row and 0 <= y + d < len(b) and b[y + d])


class PanelTest(unittest.TestCase):
    def place(self, across, x0, middle, units, part=None):
        """the pixel a part's texels begin at (n64_hud_game.c hud_x, n64_hud_quad)"""
        x = (x0 + units) * 0.5 if across == HALF else middle * 0.5 + ((x0 + units) * 0.5 - middle * 0.5) * 0.75
        return math.floor(x + 0.5) + hud_panels.MOVES[across].get(part, 0)

    def digits(self, across, value, count, left):
        """the rows of a count's digits, its last digit's image at left(units)"""
        pitch, rows = hud_raster.DIGIT_PITCH[across == WIDESCREEN], [set() for _ in range(6)]
        for k in range(count):
            art = hud_raster.DIGITS[across][value // 10 ** k % 10].split()
            for y, ink in enumerate(columns(art, left((count - 2) * pitch - k * pitch) + hud_raster.DIGIT_LEFT[across])):
                rows[y] |= ink
        return rows

    def test_the_grenades_count_is_clear_of_their_glyph(self):
        at = {part: place for layout in hud_panels.PANELS["grenades"] for part, place, _, _ in layout}
        for across in (HALF, WIDESCREEN):
            for x0, middle in left_edges(across):
                for part in ("frag", "plasma"):
                    glyph = columns(hud_panels.GLYPHS[part][across].split(), self.place(across, x0, middle, at[part][0], part))
                    for value in range(10):
                        count = self.digits(across, value, 1, lambda units: self.place(across, x0, middle, at["count"][0] + units, "count"))
                        # (the glyph's rows begin a line lower, the plasma grenade's on the frame's: at worst a line apart)
                        self.assertGreaterEqual(clear_between(glyph, count), 2, (across, x0, part, value))

    def test_the_rounds_sign_is_clear_of_both_counts(self):
        at = {part: place for part, place, _, _ in hud_panels.PANELS["rounds"][0]}
        sign = {HALF: "..... ..... ..#.# ...## ..###", WIDESCREEN: hud_panels.GLYPHS["times"][WIDESCREEN]}
        for across in (HALF, WIDESCREEN):
            for x0, middle in left_edges(across):
                here = columns(sign[across].split(), self.place(across, x0, middle, at["times"][0]))
                for value in (0, 7, 11, 36, 60, 99):
                    loaded = self.digits(across, value, 2, lambda units: self.place(across, x0, middle, at["loaded"][0] + units, "loaded"))
                    magazines = self.digits(across, value, 2, lambda units: self.place(across, x0, middle, at["magazines"][0] + units))
                    self.assertGreaterEqual(clear_between(loaded, here), 1, (across, x0, value))
                    self.assertGreaterEqual(clear_between(here, magazines), 1, (across, x0, value))

    def test_the_sign_moves_and_the_round_stays(self):
        rounds = Image.new("RGBA", (16, 8), (255, 255, 255, 0))
        for x, y in ((2, 2), (4, 2), (3, 3), (2, 4), (4, 4), (7, 1), (8, 1), (7, 4), (9, 0)):
            rounds.putpixel((x, y), (255, 255, 255, 255))
        rounds.putpixel((5, 3), (255, 255, 255, 9))  # (nothing in the sprite's four bits)
        made = hud_panels.times_apart(rounds)
        ink = {(i % 16, i // 16) for i, p in enumerate(made.getdata()) if p[3] >= 16}
        self.assertEqual(ink, {(3, 2), (5, 2), (4, 3), (3, 4), (5, 4), (7, 1), (8, 1), (7, 4), (9, 0)})

    def test_full_width_glyphs_are_halos(self):
        """at 640 across, and for the image that lends its sprite, nothing changes"""
        source = Image.new("RGBA", (32, 16), (0, 0, 0, 0))
        source.paste((255, 255, 255, 255), (6, 3, 15, 12))
        exporter = hud.HudExporter(None, None, "a", "/none")
        for squeezed in (False, True):
            as_before = exporter.prepare(source, False, True, squeezed=squeezed, art=("shape", ()))
            for art in (("glyph", "frag"), ("glyph", "times", source)):
                self.assertEqual(exporter.prepare(source, False, True, squeezed=squeezed, art=art).tobytes(), as_before.tobytes())
            self.assertEqual(exporter.prepare(source, False, squeezed=squeezed, art=("glyph", "plasma")).size,
                             (12, 8) if squeezed else (16, 8))

    def test_lines(self):
        parts = {"count": ((107, 3), None), "frag": ((90, 4), None), "loaded": ((25, 3), None), "times": ((36, 4), (9, 1))}
        self.assertEqual(hud_panels.lines(parts, HALF, lambda image: 200), "#>90 4 -1 -1\n#>36 4 0 200\n")
        self.assertEqual(hud_panels.lines(parts, WIDESCREEN, lambda image: 200), "#>107 3 2 -1\n#>25 3 1 -1\n#>36 4 0 200\n")
        # (n64_hud.c read_list: lines of 64 bytes, at most MAXIMUM_PLACES of them)
        for across in (HALF, WIDESCREEN):
            lines = hud_panels.lines({part: ((-1000, -1000), (9, 1)) for part in parts}, across, lambda image: 255)
            self.assertLessEqual(len(lines.splitlines()), 4)
            self.assertLess(max(map(len, lines.splitlines())), 63)


def FACE(stem):
    """a picture behind a count"""
    return ((stem + "anchor offset", 4, None), *SCALES(stem), (stem + "interface bitmap", 16, None),
            (stem + "sequence index", 2, None))


def SCALES(stem=""):
    return (stem + "width scale", 4, None), (stem + "height scale", 4, None)


def COUNT(stem=""):
    return ((stem + "anchor offset", 4, None), (stem + "maximum number of digits", 1, None),
            (stem + "number of fractional digits", 1, None), (stem + "flags", 1, None))


# the fields of the HUD's tags that find reads, by struct: (name, bytes, the block's struct)
LAYOUT = {
    "HUDNumber": (("digits bitmap", 16, None),),
    "GrenadeHUDInterface": (("anchor", 2, None), *FACE("background "), *FACE("total grenades background "),
                            *COUNT("total grenades numbers "), ("total grenades overlay bitmap", 16, None),
                            ("total grenades overlays", 12, "Item")),
    "WeaponHUDInterface": (("anchor", 2, None), ("static elements", 12, "Static"), ("number elements", 12, "Number"),
                           ("overlay elements", 12, "Overlay")),
    "Static": (("allowed view type", 2, None), *FACE("")),
    "Number": (("state attached to", 2, None), ("allowed view type", 2, None), *COUNT()),
    "Overlay": (("state attached to", 2, None), ("allowed view type", 2, None), ("overlay bitmap", 16, None),
                ("overlays", 12, "Item")),
    "Item": (("anchor offset", 4, None), *SCALES(), ("sequence index", 2, None)),
    "UnitHUDInterface": (*FACE("shield panel background "), ("auxiliary overlays", 12, "Extra")),
    "Extra": FACE(""),
}


# (a field that names no bitmap)
NO_BITMAP = 0xFFFFFFFF


class Tags:
    """a map's memory, its tags' definitions and the exporter's part find uses"""
    def __init__(self, tags, bitmaps):
        self.map = self.defs = self
        self.memory = bytearray()
        self.bitmaps = [SimpleNamespace(index=k, group_name="bitm", pictures=v) for k, v in enumerate(bitmaps)]
        self.tags = [SimpleNamespace(index=100 + k, group_name=group, address=self.put(name, values))
                     for k, (group, name, values) in enumerate(tags)]

    def fields(self, name):
        offset = 0
        for field, size, entry in LAYOUT[name]:
            yield offset, SimpleNamespace(name=field, struct=entry, kind="TagReflexive" if entry else "prim")
            offset += size

    def size(self, name):
        return sum(size for _, size, _ in LAYOUT[name])

    def pack(self, name, values):
        out = b""
        for field, size, entry in LAYOUT[name]:
            v = values.get(field, () if entry else (0, 0) if size == 4 else NO_BITMAP if field.endswith("bitmap") else 0)
            if entry:
                data = b"".join(self.pack(entry, e) for e in v)
                out += struct.pack("<iII", len(v), len(self.memory), 0)
                self.memory += data
            elif field.endswith("bitmap"):
                out += struct.pack("<4I", 0, 0, 0, v)
            else:
                out += struct.pack("<2h", *v) if size == 4 else v.to_bytes(size, "little", signed=True)
        return out

    def put(self, name, values):
        data = self.pack(name, values)
        self.memory += data
        return len(self.memory) - len(data)

    def read(self, address, size):
        return bytes(self.memory[address:address + size])

    def tag(self, datum):
        return self.bitmaps[datum] if datum < len(self.bitmaps) else None

    def sequence_images(self, tag, sequence):
        return [sequence] if sequence >= 0 else []


class FindTest(unittest.TestCase):
    def find(self, change=lambda tags, bitmaps: None, scales=None, cards=False):
        """find's answer for Halo's tags as change leaves them, without split screen's cards: with them (cards) the
        rounds need no places of their own"""
        bitmaps = [[hud_panels.ROUNDS, "unused", hud_panels.FRAG, hud_panels.PLASMA], [hud_panels.DIGITS]]

        def item(x, y, sequence):
            return {"anchor offset": (x, y), "sequence index": sequence}

        def grenades(x, y, sequence):
            return ("grhi", "GrenadeHUDInterface", {
                "total grenades numbers anchor offset": (107, 3), "total grenades numbers maximum number of digits": 1,
                "total grenades overlay bitmap": 0, "total grenades overlays": [item(x, y, sequence)] * 2})

        tags = [("hud#", "HUDNumber", {"digits bitmap": 1}), grenades(90, 4, 2), grenades(88, 2, 3),
                ("wphi", "WeaponHUDInterface", {
                    "number elements": [
                        {"allowed view type": view, "anchor offset": place, "maximum number of digits": count}
                        for view, place, count in ((1, (29, 3), 3), (2, (25, 3), 2), (2, (65, 3), 2))],
                    "overlay elements": [{"allowed view type": view, "overlay bitmap": 0, "overlays": [item(x, 4, 0)]}
                                         for view, x in ((1, 53), (2, 36))]})]
        if cards:
            # (Halo's panels and frames behind them: without them no cards)
            bitmaps.append([hud_cards.FACES[name][1] for name in ("panel", "frame", "grenades' panel", "grenades' frame")])
            tags[3][2]["static elements"] = [
                {"allowed view type": 2, "anchor offset": (12, 1), "interface bitmap": 2, "sequence index": k} for k in (0, 1)]
            for _, _, grenade in tags[1:3]:
                for k, stem in enumerate(("background ", "total grenades background ")):
                    grenade |= {stem + "anchor offset": (82, 1), stem + "interface bitmap": 2, stem + "sequence index": 2 + k}
        change(tags, bitmaps)
        world = Tags(tags, bitmaps)
        # (an image's texels stand for its picture's name)
        with mock.patch.object(hud_panels, "bitmap_images", lambda xmap, tag, defs: [
                SimpleNamespace(width=1, height=1, picture=p) for p in tag.pictures]), \
                mock.patch.object(hud_panels, "decode", lambda xmap, image, most: SimpleNamespace(
                    convert=lambda mode: SimpleNamespace(tobytes=lambda: image.picture, picture=image.picture))), \
                mock.patch.object(hud_panels, "zlib", SimpleNamespace(
                    crc32=lambda name: int(name, 16) if name != "unused" else 0)):
            *found, seen = hud_panels.find(world, world.bitmaps, scales or {})
            self.assertEqual(bool(seen), cards)
            return (*found, seen) if cards else tuple(found)

    def test_split_screens_cards(self):
        sprites, parts, unknown, seen = self.find(cards=True)
        self.assertEqual((unknown, set(parts)), ([], {"count", "frag", "plasma"}))
        self.assertEqual({at: glyph[0] for at, glyph in sprites.items()}, {(0, 2): "frag", (0, 3): "plasma"})
        self.assertEqual(seen, {"loaded": (1, 0), "magazines": (1, 0), "count": (1, 0), "times": (0, 0), "frag": (0, 2),
                                "plasma": (0, 3), "panel": (2, 0), "frame": (2, 1), "grenades' panel": (2, 2),
                                "grenades' frame": (2, 3)})

    def test_no_cards_for_an_element_drawn_in_another_way(self):
        """a scale, a point, an "m" or a zoomed count, a panel in a unit's HUD: what the cards' one sprite cannot draw"""
        def changed(tag, path, **fields):
            def change(tags, bitmaps):
                at = tags[tag][2]
                for step in path:
                    at = at[step]
                at |= {name.replace("_", " "): value for name, value in fields.items()}
            return change

        def unit(**fields):
            return lambda tags, bitmaps: tags.append(("unhi", "UnitHUDInterface", {
                name.replace("_", " "): value for name, value in fields.items()}))

        scale = struct.unpack("<2h", struct.pack("<f", 1.5))
        count, sign, face = (3, ("number elements", 1)), (3, ("overlay elements", 1, "overlays", 0)), (3, ("static elements", 1))
        for change in (changed(*count, number_of_fractional_digits=1), changed(*count, flags=2), changed(*count, flags=5),
                       changed(*sign, width_scale=scale), changed(*face, height_scale=scale),
                       changed(1, (), total_grenades_numbers_flags=4), changed(2, (), background_width_scale=scale),
                       unit(shield_panel_background_interface_bitmap=2, shield_panel_background_sequence_index=1),
                       unit(auxiliary_overlays=[{"interface bitmap": 2, "sequence index": 3}])):
            with self.assertRaises(AssertionError):
                self.find(change, cards=True)
        # (what Halo's own have: a scale of one, the zeros in front, other pictures in a unit's HUD)
        one = struct.unpack("<2h", struct.pack("<f", 1))
        for change in (changed(*count, flags=1), changed(*sign, width_scale=one, height_scale=one),
                       unit(shield_panel_background_interface_bitmap=0, shield_panel_background_sequence_index=1)):
            self.find(change, cards=True)

    def test_halos_panels(self):
        sprites, parts, unknown = self.find()
        self.assertEqual(unknown, [])
        self.assertEqual({at: glyph[0] for at, glyph in sprites.items()}, {(0, 1): "times", (0, 2): "frag", (0, 3): "plasma"})
        self.assertEqual(sprites[0, 1][1].picture, hud_panels.ROUNDS)
        self.assertEqual(parts, {"count": ((107, 3), None), "frag": ((90, 4), None), "plasma": ((88, 2), None),
                                 "loaded": ((25, 3), None), "times": ((36, 4), (0, 1)), "magazines": ((65, 3), None)})

    def test_an_authors_panel_is_left_alone(self):
        def moved_count(tags, bitmaps):
            tags[1][2]["total grenades numbers anchor offset"] = (22, 5)

        def another_weapons(tags, bitmaps):
            tags.append(("wphi", "WeaponHUDInterface", {"number elements": [
                {"allowed view type": 2, "anchor offset": (25, 3), "maximum number of digits": 2}], "overlay elements": []}))

        def moved_glyph(tags, bitmaps):
            tags[2][2]["total grenades overlays"][1] = {"anchor offset": (12, 4), "sequence index": 3}

        def other_picture(tags, bitmaps):
            bitmaps[0][2] = "12345678"

        def other_corner(tags, bitmaps):
            tags[1][2]["anchor"] = 1

        def drawn_twice(tags, bitmaps):
            tags[3][2]["overlay elements"].append({"allowed view type": 0, "overlay bitmap": 0,
                                                   "overlays": [{"anchor offset": (51, 2), "sequence index": 2}]})

        def three_digits(tags, bitmaps):
            tags[3][2]["number elements"][1]["maximum number of digits"] = 3

        def no_spare_image(tags, bitmaps):
            tags[3][2]["overlay elements"].append({"allowed view type": 0, "overlay bitmap": 0,
                                                   "overlays": [{"anchor offset": (51, 2), "sequence index": 1}]})

        def other_digits(tags, bitmaps):
            bitmaps[1][0] = "12345678"

        for change, left in ((moved_count, ["grenades"]), (moved_glyph, ["grenades"]), (other_picture, ["grenades"]),
                             (other_corner, ["grenades"]), (drawn_twice, ["grenades"]), (three_digits, ["rounds"]),
                             (another_weapons, ["rounds"]),
                             (no_spare_image, ["rounds"]), (other_digits, ["grenades", "rounds"])):
            sprites, parts, unknown = self.find(change)
            self.assertEqual(unknown, left, change.__name__)
            for panel in left:
                self.assertFalse({part for layout in hud_panels.PANELS[panel] for part, *_ in layout} & set(parts), change.__name__)
            self.assertEqual(len(sprites), {("grenades",): 1, ("rounds",): 2}.get(tuple(left), 0), change.__name__)

    def test_a_bitmap_without_images_is_left_alone(self):
        def no_digits(tags, bitmaps):
            bitmaps[1].clear()

        def no_glyphs(tags, bitmaps):
            bitmaps[0].clear()

        for change in no_digits, no_glyphs:
            self.assertEqual(self.find(change), ({}, {}, ["grenades", "rounds"]), change.__name__)

    def test_glyphs_drawn_at_half_their_size_are_left_alone(self):
        self.assertEqual(self.find(scales={0: [(0.5, 0.5)]})[2], ["grenades", "rounds"])


if __name__ == "__main__":
    unittest.main()
