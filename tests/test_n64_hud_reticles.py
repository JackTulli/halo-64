"""The reticles in the HUD's own sheets (tools/n64/hud_reticles.py) without
game data: each reticle's cell begins on a whole texel in every set of sprites,
the view's quad draws it whole pixel for whole pixel, its middle the pixel the
zoomed views draw theirs around, in split screen from the image's sprite for
there; the drawings are the zoomed views' own; a map's reticles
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

from tools.n64 import convert, hud, hud_reticles, prune
from tools.n64.hud_reticle_art import ART

ROOT = Path(__file__).resolve().parents[1]
ROWS = {name: rows for name, rows in hud_reticles.SHEETS.items() if not name.endswith("pc_expansion")}
# a set of sprites: full width, WIDESCREEN; its pixels a native texel, across
SETS = {(full, squeezed): (2 if full else 1) * (0.375 if squeezed else 0.5) for _, full, squeezed in hud.SETS}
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
                            expected = {(px * wide + k, py + rows): alpha for (px, py), alpha
                                        in drawn(name, size / wide).items() for k in range(wide)}
                            # (640x240, one player: drawn for its pixels, but for those that split screen shows too)
                            if full and not split and not unscaled:
                                picture, left, top = hud_reticles.fine(name, "640x240-ws" if squeezed else "640x240")
                                alphas_ = picture.getchannel("A").load()
                                expected = {(left + u, top + v + rows): alphas_[u, v] for u in range(picture.width)
                                            for v in range(picture.height) if alphas_[u, v]}
                            self.assertEqual(shown, expected, (name, full, squeezed, views))

    def test_an_image_without_a_second_sprite_keeps_its_drawings(self):
        """split screen draws it from the full-width sheet, at half size (HudExporter.append_split leaves it out)"""
        cells_ = (((0, 0, 32, 32), "pistol", 0), ((32, 0, 64, 32), "unarmed", 0))
        for full, squeezed in SETS:
            size = (64 if full else 32) * (3 if squeezed else 4) // 4, 16
            empty = Image.new("RGBA", size, (255, 255, 255, 0))
            half = hud_reticles.draw(empty.resize((size[0] // 2, 16)) if full else empty, cells_, False, squeezed)
            kept = hud_reticles.draw(empty, cells_, full, squeezed, others=True)
            self.assertEqual(kept.tobytes(), half.resize(size, Image.NEAREST).tobytes(), (full, squeezed))
            self.assertEqual(kept.tobytes() != hud_reticles.draw(empty, cells_, full, squeezed).tobytes(), full)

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
    "WeaponHUDInterfaceCrosshairOverlay": (("width scale", 4), ("height scale", 4), ("sequence index", 2),
                                           ("scaling flags", 2)),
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
        huds = [self.put(block([struct.pack("<4I", 0, 0, 0, 7) + block([struct.pack("<ffhH", scale, scale, sequence, *flags)])]))
                for sequence, scale, *flags in (one if len(one) > 2 else (*one, 0) for one in drawn)]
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
            found, changed = hud_reticles.find(world, [world.sheet], lambda image: prints.get(image, "none"))
            self.kept = hud_reticles.kept(world, [world.sheet], found)
            return world, found, changed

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
        self.assertEqual(self.kept, set())

    def test_what_a_hud_draws_at_another_size_or_whole(self):
        """the rocket launcher's at 0.8 (the rocket Warthog's HUD on Custom Edition maps), with the launcher's own at full
        size; the assault rifle's and the driver's mark whole in split screen: the mark is so in Halo"""
        at = {row[3]: row[0] for row in hud_reticles.SHEETS[hud_reticles.RETICLES]}
        rifle, rocket, mark = at["assault_rifle"], at["rocket_launcher"], at["warthog_driver"]
        for drawn_, kept in (([(rocket, 1.0), (rocket, 0.8), (at["ghost"], 1.0, 1)], {(7, rocket)}),
                             ([(rifle, 1.0, 1), (rifle, 1.0, 2)], {(7, 0)}), ([(mark, 1.0, 2), (rifle, 1.0, 1)], set())):
            self.find(hud_reticles.RETICLES, self.halos(), drawn_)
            self.assertEqual(self.kept, kept)
        # (an author's own image: nothing to keep)
        _, found, _ = self.find(hud_reticles.RETICLES, self.halos(), [(rocket, 0.8)], pictures={rocket: "mine"})
        self.assertNotIn((7, rocket), found)
        self.assertEqual(self.kept, set())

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
        """the zoom labels beside the sniper rifle's ring; its old place empties. A reticle that split screen halves, in
        such an image, keeps its first drawing in the full-width sheets too"""
        exporter = hud.HudExporter(None, None, "a", "/none")
        source = Image.new("RGBA", (64, 64), (255, 255, 255, 0))
        source.paste((255, 255, 255, 255), (2, 2, 20, 6))
        source.paste((255, 255, 255, 255), (40, 4, 44, 14))
        row = hud_reticles.SHEETS[hud_reticles.SCOPE][0]
        exporter.art = {4: ("reticles", (row[2:5], ((32, 32, 64, 64), "pistol", 0)), ((0, 0, 24, 11),), True), 5: ("shape", ())}
        redrawn = False
        for _, full, squeezed in hud.SETS:
            across = SETS[full, squeezed]
            made = exporter.draw(4, source, False, full, squeezed)
            self.assertEqual(made.size, (round(64 * across), 32))
            self.assertGreater(made.getpixel((round(10 * across), 2))[3], 128)
            left, top, right, bottom = row[2]
            box = made.crop((round(left * across), top // 2, round(right * across), bottom // 2)).getchannel("A")
            self.assertEqual(box.histogram()[255], len(drawn("sniper_rifle", 0.5)) * (2 if full else 1))
            box = made.crop((round(32 * across), 16, round(64 * across), 32)).getchannel("A")
            wide = 2 if full else 1
            self.assertEqual(sum(box.histogram()[1:]), len(drawn("pistol", across / wide)) * wide)
            averaged = exporter.prepare(source, False, full, squeezed=squeezed)
            redrawn |= exporter.draw(5, source, False, full, squeezed).tobytes() != averaged.tobytes()
        # (another image of the map's: drawn again whole)
        self.assertTrue(redrawn)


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
        exporter.art = {3: ("reticles", (), None, False), 5: ("reticles", (), None, False), 7: ("shape", ())}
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
            for number, side in ((11, 32), (12, 16)) for name, full, squeezed in hud.SETS])
        self.assertEqual([name for name, *_ in lists], [f"a{name}.list" for name, *_ in hud.SETS])
        for (_, lines), (name, *_) in zip(lists, hud.SETS):
            marks = ["" if k in (3, 5, 7) else "+" for k in range(11)]
            self.assertEqual(lines, ["#0", *("-" * 16 + mark for mark in marks), f"{'11' + name:>16}/3", f"{'12' + name:>16}/5", ""])
        # (the pistol's, the assault rifle's and the X; the driver's mark is not halved)
        ink = made[0][1].getchannel("A").histogram()[255]
        self.assertEqual(ink, sum(len(drawn(name, 0.25)) for name in ("assault_rifle", "pistol", "unarmed")))


class FineTest(unittest.TestCase):
    def write(self, reticles, folder, kept=()):
        exporter = hud.HudExporter(None, None, "a", folder)
        exporter.reticles, exporter.reticles_kept = reticles, set(kept)
        exporter.numbers_of = {7: {0: (3, None, False, None), 9: (5, None, False, None)}, 8: {0: (6, None, False, None)}}
        saved, out = [], Path(folder, "hud", ".a")
        out.mkdir(parents=True, exist_ok=True)

        def save(image, png, fmt):
            saved.append((image, fmt))
            png.with_suffix(".sprite").write_bytes(bytes(image.size) + image.getchannel("A").tobytes())
        with mock.patch.object(exporter, "save", save):
            exporter.write_fine(out)
        self.assertEqual({name: names for name, names in exporter.names.items() if names}, {})
        self.assertEqual(exporter.count, 0)
        return saved

    def test_the_list_of_the_finer_pixels_sprites(self):
        """each reticle's image and cell, then each set's sprites, which every tool that reads a list finds and keeps"""
        shared, alone = hud_reticles.SHEETS[hud_reticles.RETICLES], hud_reticles.ALONE[0]
        cells_ = tuple(row[2:5] for row in shared if row[1] != hud_reticles.ALONE)
        with tempfile.TemporaryDirectory() as folder:
            listing = Path(folder, "hud", "a-fine.list")
            saved = self.write({(7, 0): (cells_, False), (7, 9): (((alone, "rocket_launcher", 0),), False),
                                (8, 0): ((((0, 48, 16, 64), "sniper_rifle", 0), ((96, 0, 128, 32), "pistol", 0)), True)},
                               folder)
            lines = listing.read_text().split("\n")
            self.assertEqual(lines[:6], ["#3 0 0 32 32 1", "#3 48 0 64 16 1", "#3 32 0 48 16 1", "#3 0 32 16 40 0",
                                         "#5 0 0 32 32 1", "#6 0 24 8 32 0"])
            self.assertEqual(lines[6], "#6 48 0 64 16 0")
            # (three sets of all seven, two of the three that the full-width sheets do not have: the last, a pistol's, is
            # in an image that has no second sprite for split screen)
            places = [line[16:].split() for line in lines[7:-1]]
            self.assertEqual([place[0] for place in places], [f"/{letter}{k}" for letter in "fwm" for k in range(7)] +
                             [f"/{letter}{k}" for letter in "hx" for k in (3, 5, 6)])
            self.assertEqual((places[4], places[5], places[3], places[21]),
                             (["/f4", "-31", "-31"], ["/f5", "-4", "-4"], ["/f3", "-8", "-5"], ["/h3", "-8", "-3"]))
            # (the sniper rifle's ring at 640x240 a pixel further right: its scope's middle)
            rings = {place[0][:2]: int(place[1]) - hud_reticles.fine("sniper_rifle", grid)[1] for place, grid in (
                (places[22], "640x240"), (places[25], "640x240-ws"), (places[5], "640x480"))}
            self.assertEqual(rings, {"/h": 1, "/x": 1, "/f": 0})
            self.assertEqual({fmt for _, fmt in saved}, {"IA8"})
            names = prune.listed(listing)
            self.assertEqual(sorted({f"{name}.sprite" for name in names}),
                             sorted(path.name for path in Path(folder, "hud").glob("*.sprite")))
            self.assertEqual([len(line) for line in lines[7:-1] if line[16] != "/"], [])
            # the cartridge's tree keeps them with their map, and not without it
            for folder_, name in (("maps", "a.map"), ("maps", "b.map")):
                Path(folder, folder_).mkdir(exist_ok=True)
                Path(folder, folder_, name).write_bytes(b"")
            for maps, kept in ((["a", "b"], len(set(names))), (["b"], 0)):
                with mock.patch.object(sys, "argv", ["prune", folder, *maps]):
                    prune.main()
                self.assertEqual((len(list(Path(folder, "hud").glob("*.sprite"))), listing.exists()), (kept, kept > 0))

    def test_what_a_hud_draws_otherwise(self):
        """its image keeps what the full-width sheet had, and one player's view has all its sprites"""
        cells_ = ((hud_reticles.ALONE[0], "rocket_launcher", 0),)
        for kept, line, count in ((set(), "#3 0 0 32 32 1", 3), ({(7, 0)}, "#3 0 0 32 32 0", 5)):
            with tempfile.TemporaryDirectory() as folder:
                self.assertEqual(len(self.write({(7, 0): (cells_, False)}, folder, kept)), count)
                self.assertEqual(Path(folder, "hud", "a-fine.list").read_text().split("\n")[0], line)
            exporter = hud.HudExporter(None, None, "a", "/none")
            exporter.reticles, exporter.reticles_kept = {(7, 0): (cells_, False)}, kept
            art = exporter.redrawn(SimpleNamespace(index=7, name=hud_reticles.RETICLES), 0, None, ())
            self.assertEqual(art, ("reticles", cells_, None, bool(kept)))

    def test_a_map_without_halos_reticles_has_no_list(self):
        with tempfile.TemporaryDirectory() as folder:
            listing = Path(folder, "hud", "a-fine.list")
            listing.parent.mkdir()
            listing.write_text("an earlier conversion's")
            self.assertEqual(self.write({}, folder), [])
            self.assertFalse(listing.exists())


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
