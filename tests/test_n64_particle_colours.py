"""The particles' colours (tools/n64/effects.py): each emitter in its own
picture's, on made-up tags (no game data)."""

import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from tools.n64 import effects

# (the brightest channel at 255, as the converter writes a colour)
COLOURS = [(255, 40 + 5 * i, 255 - 6 * i) for i in range(40)]
SIZE = 0x200


class Offsets(dict):
    """a tag structure's fields, each 16 bytes after the last"""

    def __missing__(self, name):
        self[name] = 16 * len(self)
        return self[name]


class Map:
    """a made-up map: its tags and the bytes that they point to"""

    def __init__(self):
        self.raw, self.tags = bytearray(SIZE), []

    def put(self, fields, *structures):
        """a block of structures ({field: bytes}), each of SIZE bytes: where it is"""
        address = len(self.raw)
        for values in structures:
            raw = bytearray(SIZE)
            for name, value in values.items():
                raw[fields[name]:fields[name] + len(value)] = value
            self.raw += raw
        return address

    def add(self, group, address, **more):
        """a tag, and the reference to it"""
        self.tags.append(SimpleNamespace(group_name=group, name=f"{group} {len(self.tags)}", address=address,
                                         index=len(self.tags), **more))
        return struct.pack("<4I", 0, 0, 0, len(self.tags))

    def read(self, address, size):
        return bytes(self.raw[address:address + size])

    def tag(self, datum):
        return self.tags[datum - 1] if datum else None


def picture(colour, columns=16):
    """a sprite with its first columns covered, the others white but transparent"""
    image = Image.new("RGBA", (16, 16), (255, 255, 255, 0))
    image.paste(colour + (255,), (0, 0, columns, 16))
    return image


class Particles:
    """effects of one event and up to 16 emitters, written by the converter"""

    def __init__(self):
        self.map = Map()
        with mock.patch.object(effects, "_fields", lambda defs, name: Offsets()):
            self.made = effects.EffectParticles(self.map, SimpleNamespace(size=lambda name: SIZE))
        self.emitters = []

    def bitmap(self, *sequences):
        """a bitmap with one image, up to 8 sprites side by side: each sequence its sprites"""
        sheet, at, blocks = Image.new("RGBA", (128, 16)), 0, []
        for sequence in sequences:
            structures = []
            for sprite in sequence:
                sheet.paste(sprite, (16 * at, 0))
                structures.append({"bitmap index": struct.pack("<h", 0), "top": struct.pack("<f", 0.0),
                                   "bottom": struct.pack("<f", 1.0), "left": struct.pack("<f", at / 8),
                                   "right": struct.pack("<f", (at + 1) / 8)})
                at += 1
            blocks.append({"sprites": struct.pack("<iI", len(sequence), self.map.put(self.made.spf, *structures))})
        block = struct.pack("<iI", len(sequences), self.map.put(self.made.sf, *blocks))
        return self.map.add("bitm", self.map.put(self.made.bf, {"bitmap group sequence": block}), images=[sheet])

    def emitter(self, bitmap, *sequences, tint=(1.0, 1.0, 1.0)):
        """a particle that starts with the bitmap's sequences (the first one, how many initial, looping, final)"""
        sequences = struct.pack("<4h", *(sequences or (0, 1, 0, 0)))
        part = self.map.add("part", self.map.put(self.made.pf, {"bitmap": bitmap, "first sequence index": sequences}))
        tint = struct.pack("<4f", 1.0, *tint)
        self.emitters.append({"particle type": part, "tint lower bound": tint, "tint upper bound": tint})

    def drawn(self):
        """each emitter's cell and its colour on the screen (its lower tint times its cell's colour), read from the
        file as the N64 reads it"""
        most = effects.MAXIMUM_EMITTERS
        for group in (self.emitters[i:i + most] for i in range(0, len(self.emitters), most)):
            event = {"particles": struct.pack("<iI", len(group), self.map.put(self.made.ep, *group))}
            events = {"events": struct.pack("<iI", 1, self.map.put(self.made.ev, event))}
            self.map.add("effe", self.map.put(self.made.ef, events))
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(effects, "bitmap_images", lambda xmap, bitmap, defs: bitmap.images), \
                mock.patch.object(effects, "decode", lambda xmap, image, target: image):
            path = Path(folder) / "fx" / "map.fx"
            self.made.write(path)
            data = path.read_bytes()
        out = []
        count, _, index_offset, atlas_offset = struct.unpack_from(">HHII", data, 8)
        for i in range(count):
            _, size, offset = struct.unpack_from(">HHI", data, index_offset + 8 * i)
            _, emitters = struct.unpack_from(">HH", data, offset)
            for at in range(offset + size - emitters * effects.EMITTER.size, offset + size, effects.EMITTER.size):
                emitter = effects.EMITTER.unpack_from(data, at)
                # (the emitters here have one tint: its lower and its upper bound)
                assert emitter[29:32] == emitter[25:28], "the two tints differ"
                hue = data[atlas_offset + 4096 + 4 * emitter[2]:][:3]
                out.append((emitter[2], tuple(round(t * h / 255) for t, h in zip(emitter[25:28], hue))))
        return out


class ParticleColours(unittest.TestCase):
    def setUp(self):
        self.particles = Particles()

    def test_more_bitmaps_than_cells(self):
        """a bitmap without a cell of its own shares one, but not its colour"""
        for i, colour in enumerate(COLOURS):
            self.particles.emitter(self.particles.bitmap([picture(colour, 2 + i % 14)]))
        drawn = self.particles.drawn()
        self.assertLessEqual(len({cell for cell, _ in drawn}), effects.CELLS)
        self.assertEqual([colour for _, colour in drawn], COLOURS)

    def test_a_bitmaps_sequences_have_their_own_colours(self):
        """each particle starts with another sequence of one bitmap; a sequence's later sprites do not count"""
        bitmap = self.particles.bitmap(*([picture(colour), picture((0, 255, 0))] for colour in COLOURS[:3]))
        for first in (0, 1, 2):
            self.particles.emitter(bitmap, first, 1, 0, 0)
        # (past the last one: the last one, as the game has it)
        self.particles.emitter(bitmap, 7, 1, 0, 0)
        drawn = self.particles.drawn()
        self.assertEqual(len({cell for cell, _ in drawn}), 1)
        self.assertEqual([colour for _, colour in drawn], COLOURS[:3] + COLOURS[2:3])

    def test_a_start_by_chance_has_all_its_sequences_colour(self):
        """red (all of its sprite covered), green (half of it), an empty one, blue (all of it)"""
        bitmap = self.particles.bitmap([picture((255, 0, 0))], [picture((0, 255, 0), 8)], [picture((0, 0, 0), 0)],
                                       [picture((0, 0, 255))])
        expected = {
            (0, 2, 0, 0): (255, 128, 0),    # red and green, green half as much
            (0, 3, 0, 0): (255, 128, 0),    # the empty one adds nothing
            (2, 2, 0, 0): (0, 0, 255),      # nor when it is the first
            (0, 1, 3, 0): (255, 0, 0),      # the initial ones only
            (0, 0, 4, 0): (255, 128, 255),  # none: the looping ones
            (1, 0, 0, 3): (0, 128, 255),    # nor those: the final ones
            (2, 1, 0, 0): (255, 255, 255),  # nothing to see: white
        }
        for sequences in expected:
            self.particles.emitter(bitmap, *sequences)
        self.assertEqual([colour for _, colour in self.particles.drawn()], list(expected.values()))

    def test_the_tint_multiplies_the_colour(self):
        self.particles.emitter(self.particles.bitmap([picture((255, 40, 255))]), tint=(0.2, 1.0, 0.4))
        (_, colour), = self.particles.drawn()
        self.assertEqual(colour, (51, 40, 102))


if __name__ == "__main__":
    unittest.main()
