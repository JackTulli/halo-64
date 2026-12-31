"""The reticles in the HUD's own sheets (tools/n64/hud_reticles.py) without
game data: each reticle's cell begins on a whole texel in every set of sprites,
the view's quad draws it whole pixel for whole pixel, its middle the pixel the
zoomed views draw theirs around, in split screen from the image's sprite for
there; the drawings are the zoomed views' own, HUD STYLE 64's; a map's reticles
are known by the pictures and the rectangles of its sheet (made up here), a map
author's own are left alone."""
import importlib.util
import math
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from tools.n64 import convert, hud, hud_reticles
from tools.n64.hud_reticle_art import ART

ROOT = Path(__file__).resolve().parents[1]
ROWS = {name: rows for name, rows in hud_reticles.SHEETS.items() if not name.endswith("pc_expansion")}
# a set of sprites: full width, WIDESCREEN; its pixels a native texel, across
SETS = {(full, squeezed): (2 if full else 1) * (0.375 if squeezed else 0.5) for _, full, squeezed, _ in hud.SETS}
# a player's view in the layout of 640x480
VIEWS = {1: ((0, 0, 640, 480),), 2: ((0, 0, 640, 240), (0, 240, 640, 480)),
         4: ((0, 0, 320, 240), (320, 0, 640, 240), (0, 240, 320, 480), (320, 240, 640, 480))}
# not mirrored left to right: the Warthog gunner's faint quarters
LOPSIDED = {"warthog_gunner"}


def drawn(name, across):
    """{(column, row) from the aim pixel: alpha} of a drawing"""
    column, row, layers = ART[name][across]
    return {(x - column, y - row): alpha for alpha, rows in layers for y, bits in enumerate(rows.split())
            for x in range(64) if int(bits, 16) >> x & 1}


def sizes(name):
    """the pixels a native texel a reticle is drawn at: one player's two sets, split screen's half of them"""
    return (0.5, 0.375) + ((0.25, 0.1875) if name not in ("sniper_rifle", "warthog_driver") else ())


def cells(sheet, every=None):
    return [(row[2], row[3], row[4]) for row in sheet if (row[1] != hud_reticles.ALONE) == bool(every)]


class ReticleTest(unittest.TestCase):
    def test_every_cell_begins_on_a_whole_texel(self):
        for name, sheet in ROWS.items():
            for row in sheet:
                left, top, right, bottom = row[2]
                for across in sizes(row[3]):
                    for edge in (left, right, (left + right) / 2):
                        self.assertEqual(edge * across % 1, 0, (row[3], across))
                    down = 2 if across > 0.25 else 4
                    self.assertEqual((top % down, bottom % down, (top + bottom) // 2 % down), (0, 0, 0), row[3])
            shared = [cell for cell, _, _ in cells(sheet, every=True)]
            for i, a in enumerate(shared):
                self.assertTrue(all(hud_reticles.apart(a, b) for b in shared[:i]), name)

    def test_every_drawing_fits_its_cell_and_is_mirrored(self):
        for sheet in ROWS.values():
            for _, _, (left, top, right, bottom), name, rows, _ in sheet:
                self.assertEqual(tuple(ART[name]), sizes(name))
                for across in sizes(name):
                    ink = drawn(name, across)
                    self.assertTrue(ink, name)
                    half_width, half_height = (right - left) * across / 2, (bottom - top) / (4 if across > 0.25 else 8)
                    for x, y in ink:
                        self.assertTrue(-half_width <= x < half_width and -half_height <= y + rows < half_height,
                                        (name, across, x, y))
                    lines = {at for at, alpha in ink.items() if alpha == 255}
                    self.assertEqual(lines, {(-x, y) for x, y in lines}, (name, across))
                    if name not in LOPSIDED:
                        self.assertEqual(ink, {(-x, y): a for (x, y), a in ink.items()}, (name, across))

    def quad(self, cell, view, views, width, squeezed, unscaled):
        """a reticle's quad on the display and its first texel in Halo's image (hud_draw.c, n64_hud_game.c hud_x)"""
        left, top, right, bottom = cell
        x0, y0, x1, y1 = view
        scale = 0.5 if views > 1 and not unscaled else 1.0
        middle = (x0 + x1) / 2 * width / 640
        x, y = (x1 - x0) // 2 + math.trunc((left - right) / 2 * scale), (y1 - y0) // 2 + math.trunc((top - bottom) / 2 * scale)
        x, y = (x0 + x) * width / 640, (y0 + y) * 240 / 480
        return middle + (x - middle) * (0.75 if squeezed else 1), y, middle, (y0 + y1) / 4

    def test_the_views_draw_them_whole_around_the_aim_pixel(self):
        """n64_hud.c n64_hud_quad: whole texels on whole pixels from the texel its corner lies in, in split screen those
        of the image's sprite for there"""
        for sheet in ROWS.values():
            for sequence, boxes, cell, name, rows, _ in sheet:
                cells_ = tuple(row[2:5] for row in sheet if row[1] != hud_reticles.ALONE) if boxes != hud_reticles.ALONE \
                    else ((cell, name, rows),)
                for (full, squeezed), across in SETS.items():
                    for views in (1, 2, 4):
                        unscaled = len(sizes(name)) == 2
                        split = views > 1 and not unscaled
                        size, down = across / 2 if split else across, 4 if split else 2
                        empty = Image.new("RGBA", (round(128 * size), 128 // down), (255, 255, 255, 0))
                        sprite = hud_reticles.draw(empty, hud_reticles.halved(cells_) if split else cells_, full,
                                                   squeezed, split)
                        self.assertEqual(sprite.size, empty.size)
                        alphas = sprite.getchannel("A").load()
                        for view in VIEWS[views]:
                            x, y, *middle = self.quad(cell, view, views, 640 if full else 320, squeezed, unscaled)
                            self.assertEqual((x % 1, y % 1, middle[0] % 1, middle[1] % 1), (0, 0, 0, 0), (name, view))
                            shown = {}
                            for v in range((cell[3] - cell[1]) // down):
                                for u in range(round((cell[2] - cell[0]) * size)):
                                    alpha = alphas[round(cell[0] * size) + u, cell[1] // down + v]
                                    if alpha:
                                        shown[x + u - middle[0], y + v - middle[1]] = alpha
                            wide = 2 if full else 1
                            self.assertEqual(shown, {(px * wide + k, py + rows): alpha for (px, py), alpha
                                                     in drawn(name, size / wide).items() for k in range(wide)},
                                             (name, full, squeezed, views))

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "no numpy")
    def test_the_drawings_are_the_zoomed_views(self):
        with tempfile.TemporaryDirectory() as out:
            subprocess.run([sys.executable, "-B", ROOT / "tools/n64/hudzoom/hud_zoom_gen.py", "--fs", out,
                            "--header", f"{out}/header.h", "--sheet", f"{out}/art.py"], check=True, capture_output=True)
            files = sorted(path.name for path in Path(out, "hudzoom").iterdir())
            self.assertEqual(files, sorted(path.name for path in (ROOT / "assets/hudzoom").iterdir()))
            for made, kept in ((f"{out}/header.h", "port/n64/src/n64_hud_zoom_data.h"),
                               (f"{out}/art.py", "tools/n64/hud_reticle_art.py"),
                               *((f"{out}/hudzoom/{name}", f"assets/hudzoom/{name}") for name in files)):
                self.assertEqual(Path(made).read_bytes(), (ROOT / kept).read_bytes(), kept)

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "no numpy")
    def test_nothing_jumps_when_a_view_zooms(self):
        """each reticle at the place the zoomed view gives it: its tag's offset halved, and the drawing's own rows"""
        spec = importlib.util.spec_from_file_location("hud_zoom_art", ROOT / "tools/n64/hudzoom/hud_zoom_art.py")
        spec.loader.exec_module(art := importlib.util.module_from_spec(spec))
        places = {(bitmap, sequence): (name, x - math.trunc(at[0] / 2), y - math.trunc(at[1] / 2))
                  for bitmap, sequence, _, _, at, name, (x, y) in art.ITEMS if not name.startswith("label")}
        for bitmap, sheet in ROWS.items():
            for sequence, _, _, name, rows, _ in sheet:
                if name not in art.SHEET_R:
                    self.assertEqual(places[bitmap, sequence], (name, 0, rows))


# the made-up map's images: texels a side, all but the first's
SIZE, FIRST_SIZE = 64, 128


def side(image):
    return SIZE if image else FIRST_SIZE


# the fields of the tags that find reads, by struct
LAYOUT = {
    "Bitmap": (("bitmap group sequence", 12),), "BitmapGroupSequence": (("sprites", 12),),
    "BitmapGroupSprite": (("bitmap index", 4), ("left", 4), ("right", 4), ("top", 4), ("bottom", 4)),
    "WeaponHUDInterface": (("crosshairs", 12),),
    "WeaponHUDInterfaceCrosshair": (("crosshair bitmap", 16), ("crosshair overlays", 12)),
    "WeaponHUDInterfaceCrosshairOverlay": (("width scale", 4), ("height scale", 4), ("sequence index", 2)),
}


class Sheets:
    """a map with one sheet and the weapon HUDs that draw from it"""
    def __init__(self, name, sequences, drawn=()):
        self.map = self.defs = self
        self.side = side if name == hud_reticles.RETICLES else lambda image: SIZE
        self.memory = bytearray()
        block = self.block
        self.sheet = SimpleNamespace(index=7, group_name="bitm", name=name)
        self.sheet.address = self.put(block([block([
            struct.pack("<i4f", image, *(edge / self.side(image) for edge in (left, right, top, bottom)))
            for image, (left, top, right, bottom) in sprites]) for sprites in sequences]))
        huds = [self.put(block([struct.pack("<4I", 0, 0, 0, 7) + block([struct.pack("<ffh", scale, scale, sequence)])]))
                for sequence, scale in drawn]
        self.tags = [self.sheet, *(SimpleNamespace(index=k, group_name="wphi", address=at) for k, at in enumerate(huds))]

    def put(self, data):
        self.memory += data
        return len(self.memory) - len(data)

    def block(self, entries):
        return struct.pack("<iII", len(entries), self.put(b"".join(entries)), 0)

    def fields(self, name):
        offset = 0
        for field, size in LAYOUT[name]:
            yield offset, SimpleNamespace(name=field)
            offset += size

    def size(self, name):
        return sum(size for _, size in LAYOUT[name])

    def read(self, address, size):
        return bytes(self.memory[address:address + size])

    def tag(self, datum):
        return self.sheet if datum == 7 else None

    def rectangle(self, changed, sequence):
        """a sequence's first sprite's rectangle in texels, with the changed fields (big-endian) in place"""
        _, sprites = struct.unpack("<iI", self.read(struct.unpack("<iI", self.read(self.sheet.address, 8))[1] + 12 * sequence, 8))
        image, *kept = struct.unpack("<i4f", self.read(sprites, 20))
        left, right, top, bottom = (struct.unpack(">f", changed[sprites, field])[0] if (sprites, field) in changed else old
                                    for field, old in zip(("left", "right", "top", "bottom"), kept))
        return tuple(edge * self.side(image) for edge in (left, top, right, bottom))


class FindTest(unittest.TestCase):
    def halos(self):
        """Halo's sequences as SHEETS knows them: those that share an image in image 0, the others an image each"""
        rows, sequences = {row[0]: row for row in hud_reticles.SHEETS[hud_reticles.RETICLES]}, []
        for k in range(17):
            boxes = rows[k][1] if k in rows else ((0, 0, 0, 0),)
            sequences.append([(k if boxes == hud_reticles.ALONE else 0, boxes[0])] if k in rows else [])
        return sequences

    def find(self, name, sequences, drawn=(), pictures=()):
        """what find answers; an image's picture: Halo's for the first sequence of its number, or pictures' {the image:
        its fingerprint}"""
        world = Sheets(name, sequences, drawn)
        prints = {row[0]: hud_reticles.IMAGES[row[3]][0][2] for row in hud_reticles.SHEETS.get(name, ())}
        prints.update(pictures)
        with mock.patch.object(hud_reticles, "bitmap_images", lambda *_: [
                SimpleNamespace(width=world.side(k), height=world.side(k), number=k) for k in range(17)]), \
                mock.patch.object(hud_reticles, "decode", lambda xmap, image, most: image.number):
            return world, *hud_reticles.find(world, [world.sheet], lambda image: prints.get(image, "none"))

    def test_halos_sheet(self):
        world, found, changed = self.find(hud_reticles.RETICLES, self.halos(), [(0, 1.0), (16, 0.8)])
        self.assertEqual(len(found), 13)
        self.assertEqual({name for reticles, _ in found.values() for _, name, _ in reticles},
                         {row[3] for row in hud_reticles.SHEETS[hud_reticles.RETICLES]})
        self.assertEqual([name for _, name, _ in found[7, 0][0]], ["assault_rifle", "unarmed", "pistol", "warthog_driver"])
        self.assertFalse(any(others for _, others in found.values()))
        for row in hud_reticles.SHEETS[hud_reticles.RETICLES]:
            self.assertEqual(world.rectangle(changed, row[0]), row[2], row[3])
        # (the rocket Warthog's drawing has the size its HUD asks for: no scale is left; no other HUD's changes)
        scales = [value for (_, field), value in changed.items() if field.endswith("scale")]
        self.assertEqual(scales, [struct.pack(">f", 1.0)] * 2)

    def test_the_sniper_rifles_sheets(self):
        label = (0, (0, 0, 24, 11))
        # (the Xbox's and the PC's)
        for ring, picture in (((32, 0, 50, 18), "0803389d"), ((51, 0, 63, 12), "6fbbf959")):
            world, found, changed = self.find(hud_reticles.SCOPE, [[(0, ring)], [label, (0, (0, 14, 30, 25))]],
                                              pictures={0: picture})
            self.assertEqual(found, {(7, 0): ((((0, 48, 16, 64), "sniper_rifle", 0),), True)})
            self.assertEqual((world.rectangle(changed, 0), world.rectangle(changed, 1)), ((0, 48, 16, 64), label[1]))
        # one's rectangle in the other's sheet: nothing, or a label, is there, a reticle that an author hid
        for ring, picture in (((51, 0, 63, 12), "0803389d"), ((32, 0, 50, 18), "6fbbf959")):
            self.assertEqual(self.find(hud_reticles.SCOPE, [[(0, ring)]], pictures={0: picture})[1:], ({}, {}), ring)

    def test_an_authors_sheet_is_left_alone(self):
        every = self.halos()

        def without(*sequences):
            return {row[3] for row in hud_reticles.SHEETS[hud_reticles.RETICLES] if row[0] not in sequences}

        def names(*found):
            return {name for _, sheet, _ in [found] for reticles, _ in sheet.values() for _, name, _ in reticles}

        # another name, other pictures
        self.assertEqual(self.find("weapons\\my\\reticles", every)[1:], ({}, {}))
        self.assertEqual(self.find(hud_reticles.RETICLES, every, pictures=dict.fromkeys(range(17), "mine"))[1:], ({}, {}))
        self.assertEqual(names(*self.find(hud_reticles.RETICLES, every, pictures={9: "mine"})), without(9))
        # a reticle elsewhere in its image; something of the author's where a cell would be; another size asked for
        moved = [s if k != 4 else [(4, (2, 0, 64, 64))] for k, s in enumerate(every)]
        self.assertEqual(names(*self.find(hud_reticles.RETICLES, moved)), without(4))
        taken = [s if k != 5 else [(0, (110, 20, 126, 30))] for k, s in enumerate(every)]
        self.assertEqual(names(*self.find(hud_reticles.RETICLES, taken)), without(0, 7, 8, 14))
        self.assertEqual(names(*self.find(hud_reticles.RETICLES, every, [(16, 1.5)])), without(16))
        # one more frame of the author's in a sequence that is Halo's
        more = [s if k != 0 else [*s, (s[0][0], (32, 32, 64, 64))] for k, s in enumerate(every)]
        self.assertEqual(names(*self.find(hud_reticles.RETICLES, more)), without(0, 7, 8, 14))

    def test_another_of_halos_reticles_is_an_authors_choice(self):
        """Halo's own images in each other's sequences: the map's rectangles stay, and no drawing is put over them"""
        every, prints = self.halos(), {name: images[0][2] for name, images in hud_reticles.IMAGES.items()}
        swapped = [[(4, s[0][1])] if k == 1 else [(1, s[0][1])] if k == 4 else s for k, s in enumerate(every)]
        both = [[(4, s[0][1])] if k == 1 else s for k, s in enumerate(every)]
        for name, sequences, pictures, alone in (
                ("the sequences' images", swapped, {}, (1, 4)), ("one image for both", both, {}, (1, 4)),
                ("the images' texels", every, {1: prints["plasma_rifle"], 4: prints["banshee"]}, (1, 4)),
                ("one texel image twice", every, {13: prints["shotgun"]}, (13,)),
                ("a small one in the large one's place", every, {6: prints["pistol"]}, (6,))):
            with self.subTest(name):
                world, found, changed = self.find(hud_reticles.RETICLES, sequences, pictures=pictures)
                self.assertEqual({at: cells for at, (cells, _) in found.items()}, {
                    at: cells for at, (cells, _) in self.find(hud_reticles.RETICLES, every)[1].items() if at[1] not in alone})
                for row in hud_reticles.SHEETS[hud_reticles.RETICLES]:
                    self.assertEqual(world.rectangle(changed, row[0]), row[1][0] if row[0] in alone else row[2], row[3])
                self.assertEqual(len(changed), 4 * (16 - len(alone)))

    def test_every_reticle_has_its_image(self):
        """one of the converter's list of Halo's images, no other reticle's but where Halo has several to an image"""
        rows = [(name, row) for name, sheet in ROWS.items() for row in sheet]
        self.assertEqual({row[3] for _, row in rows}, set(hud_reticles.IMAGES))
        owners = {}
        for _, row in rows:
            # (its rectangles and its images are pairs)
            self.assertEqual(len(row[1]), len(hud_reticles.IMAGES[row[3]]), row[3])
            for width, height, picture in hud_reticles.IMAGES[row[3]]:
                self.assertIn(picture, hud.HALO_IMAGES)
                self.assertTrue(all(box[2] <= width and box[3] <= height for box in (row[2], *row[1][:1])), row[3])
                owners.setdefault(picture, []).append(row)
        self.assertEqual([len(own) for own in owners.values() if len(own) > 1], [4])
        # (the CRC-32 of its RGBA texels)
        self.assertEqual(hud.fingerprint(Image.new("RGBA", (1, 1))), "2144df1c")

    def test_the_sheet_keeps_what_else_it_has(self):
        """the zoom labels beside the sniper rifle's ring; its old place empties"""
        exporter = hud.HudExporter(None, None, "a", "/none")
        source = Image.new("RGBA", (64, 64), (255, 255, 255, 0))
        source.paste((255, 255, 255, 255), (2, 2, 20, 6))
        source.paste((255, 255, 255, 255), (40, 4, 44, 14))
        row = hud_reticles.SHEETS[hud_reticles.SCOPE][0]
        exporter.art = {4: ("reticles", (row[2:5],), ((0, 0, 24, 11),)), 5: ("shape", ())}
        redrawn = set()
        for _, full, squeezed, again in hud.SETS:
            across = SETS[full, squeezed]
            made = exporter.draw(4, source, False, full, squeezed, again)
            self.assertEqual(made.size, (round(64 * across), 32))
            self.assertGreater(made.getpixel((round(10 * across), 2))[3], 128)
            left, top, right, bottom = row[2]
            box = made.crop((round(left * across), top // 2, round(right * across), bottom // 2)).getchannel("A")
            self.assertEqual(box.histogram()[255], len(drawn("sniper_rifle", 0.5)) * (2 if full else 1))
            # (HUD STYLE 64's set: the reticles' cells, as the map's rectangles say; another image averaged)
            averaged = exporter.prepare(source, False, full, squeezed=squeezed)
            if exporter.draw(5, source, False, full, squeezed, again).tobytes() != averaged.tobytes():
                redrawn.add(again)
        self.assertEqual(redrawn, {True})


class SplitTest(unittest.TestCase):
    def test_the_second_sprites_and_their_marks(self):
        """an image of reticles that split screen halves has a second sprite in every set, after all others, half as
        large, its image's number behind its name; not one with something else, or with the sniper rifle's alone"""
        exporter = hud.HudExporter(None, None, "a", "/none")
        reticles, alone = hud_reticles.SHEETS[hud_reticles.RETICLES], hud_reticles.ALONE[0]
        exporter.reticles = {
            (7, 0): (tuple(row[2:5] for row in reticles if row[1] != hud_reticles.ALONE), False),
            (7, 9): (((alone, "rocket_launcher", 0),), False), (7, 4): (((alone, "plasma_rifle", 0),), True),
            (8, 0): ((((0, 48, 16, 64), "sniper_rifle", 0),), False)}
        exporter.numbers_of = {7: {k: (n, Image.new("L", (size, size)), False, None) for k, n, size in (
            (0, 3, 128), (9, 5, 64), (4, 4, 64))}, 8: {0: (6, Image.new("L", (64, 64)), False, None)}}
        exporter.count = 11
        exporter.art = {3: ("reticles", (), None), 5: ("reticles", (), None), 7: ("shape", ())}
        for names in exporter.names.values():
            names.extend(["-" * 16] * 11)
        made, lists = [], []
        with mock.patch.object(exporter, "save", lambda image, png, fmt: made.append((png.name, image, fmt))), \
                mock.patch.object(hud, "share_file", lambda path, *_: f"{path.stem:>16}"), \
                mock.patch.object(Path, "write_text", lambda path, text, **_: lists.append((path.name, text.split("\n")))):
            exporter.append_split(Path("/none"))
        self.assertEqual(exporter.count, 13)
        self.assertEqual([(name, image.size, fmt) for name, image, fmt in made], [
            (f"{number}{name}.png", (round(side * (2 if full else 1) * (0.75 if squeezed else 1)), side), "IA8")
            for number, side in ((11, 32), (12, 16)) for name, full, squeezed, _ in hud.SETS])
        self.assertEqual([name for name, *_ in lists], [f"a{name}.list" for name, *_ in hud.SETS])
        for (_, lines), (name, _, _, again) in zip(lists, hud.SETS):
            # (HUD STYLE 64's too, whose other images are all averaged, "+")
            marks = ["" if k in (3, 5) or again and k == 7 else "+" for k in range(11)]
            self.assertEqual(lines, ["#0", *("-" * 16 + mark for mark in marks), f"{'11' + name:>16}/3", f"{'12' + name:>16}/5", ""])
        # (the pistol's, the assault rifle's and the X; the driver's mark is not halved)
        ink = made[0][1].getchannel("A").histogram()[255]
        self.assertEqual(ink, sum(len(drawn(name, 0.25)) for name in ("assault_rifle", "pistol", "unarmed")))


class MapTest(unittest.TestCase):
    def test_the_rectangles_go_into_every_cartridges_maps(self):
        cell = struct.pack(">f", 0.25)
        for kind in (convert.N64Policy, convert.CampaignPolicy):
            policy = kind.__new__(kind)
            policy.placements = SimpleNamespace(moved={})
            policy.hud = SimpleNamespace(changed={(0x40, "left"): cell})
            self.assertEqual(policy.override_bytes(None, "BitmapGroupSprite", "left", 0x40), cell, kind)
            self.assertIsNone(policy.override_bytes(None, "BitmapGroupSprite", "right", 0x40), kind)
            self.assertIsNone(policy.override_bytes(None, "BitmapGroupSprite", "left", 0x60), kind)
            # (a map without the HUD's files)
            policy.hud = None
            self.assertIsNone(policy.override_bytes(None, "BitmapGroupSprite", "left", 0x40), kind)


if __name__ == "__main__":
    unittest.main()
