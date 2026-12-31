"""Particles for the N64 (port/n64/src/n64_particles.c).

The N64 does not keep Halo's effect particle lists (Effect.events[].
particles[]: 232 bytes an entry, ~1,900 of them a map) nor its particle
tags; the effect code asks for an effect's particles in a form of the
N64's own, kept on the cartridge and read when an effect plays:

    fx/<map>.fx
        header (32 bytes): 'N64F', u32 version, u16 entry count, cell
            count, u32 index offset, atlas offset
        index: u16 effect tag index, u16 record size, u32 record offset
            (sorted by tag index)
        atlas: 128x64 I4, 32 cells of 16x16 (the particles' bitmaps'
            first sprites, cell 0 a soft round blob), then each cell's
            colour (RGBA, white: the tints hold the pictures' own hues)
        records: u16 event count, u16 emitter count, u16 first emitter of
            each event and one past the last, then 80-byte emitters:
            u8 location, flags (camera mode 0-1, attached 2, additive 3),
               cell, distribution function, count min, max, violence mode,
               s8 gravity (wu/s^2 x8)
            u16 lifespan min, max, fade in, fade out (ms)
            f32 velocity min, max, cone angle, radius min, max,
                distribution radius min, max, offset x y z, direction x y z
            u8 tint lower rgba, upper rgba, drag (/16 per s), end scale
               (/32), pad x2

    python3 -m tools.n64.effects <map> --filesystem <file tree>
"""

import math
import os
import struct
from pathlib import Path

from PIL import Image

from . import toolpaths
from .bitmaps import bitmap_images, decode

MAGIC = b"N64F"
VERSION = 2
# the explosions the N64 draws its own way (n64_particles.c n64_explosion:
# a flash, a fireball, smoke): the effect's tag name, its kind (n64.h
# N64_EXPLOSION_*); listed after the records, the header's bytes 20-25 the
# list's offset (u32) and count (u16), each entry u16 effect tag index, u8
# kind, u8 pad
EXPLOSIONS = {
    "weapons\\frag grenade\\effects\\explosion": 0,
    "weapons\\plasma grenade\\effects\\explosion": 1,
    "weapons\\rocket launcher\\effects\\rocket explosion": 2,
    "vehicles\\scorpion\\shell explosion": 3,
    "weapons\\needler\\effects\\explosion": 4,
    "weapons\\plasma_cannon\\effects\\explosion": 5,
}
CELL = 16
COLUMNS, ROWS = 8, 4
CELLS = COLUMNS * ROWS
EMITTER = struct.Struct(">BBBBBBBbHHHH13f8BBBBB")
assert EMITTER.size == 80
# at most this many emitters an event (the game counts them in a byte array
# of 32), and this many bytes a record
MAXIMUM_EMITTERS = 16
MAXIMUM_RECORD = 2048
GRAVITY = 3.2  # world units/s^2 (~9.8 m/s^2)


def _fields(defs, name):
    return {f.name: o for o, f in defs.fields(name)}


def _blob():
    img = Image.new("L", (CELL, CELL))
    for y in range(CELL):
        for x in range(CELL):
            d = math.hypot(x + 0.5 - CELL / 2, y + 0.5 - CELL / 2) / (CELL / 2)
            img.putpixel((x, y), int(max(0.0, 1.0 - d) ** 1.5 * 255))
    return img


class EffectParticles:
    def __init__(self, xmap, defs):
        self.map = xmap
        self.defs = defs
        self.ef = _fields(defs, "Effect")
        self.ev = _fields(defs, "EffectEvent")
        self.ep = _fields(defs, "EffectParticle")
        self.pf = _fields(defs, "Particle")
        self.bf = _fields(defs, "Bitmap")
        self.sf = _fields(defs, "BitmapGroupSequence")
        self.spf = _fields(defs, "BitmapGroupSprite")
        self.phf = _fields(defs, "PointPhysics")
        self.sprites = {}   # bitmap tag index -> 16x16 L image (or None)
        self.colours = {}   # particle tag index -> its picture's (r, g, b)

    def _dep(self, address):
        return self.map.tag(struct.unpack("<I", self.map.read(address + 12, 4))[0])

    def _block(self, address):
        return struct.unpack("<iI", self.map.read(address, 8))

    def first_sprite(self, bitmap, first):
        """a bitmap's sequence's first sprite, 16x16 RGBA (None: it has none)"""
        images = bitmap_images(self.map, bitmap, self.defs)
        count, pointer = self._block(bitmap.address + self.bf["bitmap group sequence"])
        index, box = 0, (0.0, 0.0, 1.0, 1.0)
        sequence = max(0, min(first, count - 1))
        if count > 0:
            sc, sp = self._block(pointer + sequence * self.defs.size("BitmapGroupSequence") + self.sf["sprites"])
            if sc > 0:
                raw = self.map.read(sp, self.defs.size("BitmapGroupSprite"))
                index = struct.unpack_from("<h", raw, self.spf["bitmap index"])[0]
                left, right, top, bottom = (struct.unpack_from("<f", raw, self.spf[k])[0]
                                            for k in ("left", "right", "top", "bottom"))
                box = (left, top, right, bottom)
            else:
                index = struct.unpack("<h", self.map.read(
                    pointer + sequence * self.defs.size("BitmapGroupSequence") + self.sf["first bitmap index"], 2))[0]
        if not 0 <= index < len(images):
            return None
        full = decode(self.map, images[index], 128)
        w, h = full.size
        x0, y0 = int(box[0] * w), int(box[1] * h)
        x1, y1 = max(x0 + 1, int(math.ceil(box[2] * w))), max(y0 + 1, int(math.ceil(box[3] * h)))
        return full.crop((x0, y0, x1, y1)).resize((CELL, CELL), Image.LANCZOS)

    def start_sequences(self, part):
        """the bitmap's sequences the particle can start with, one of them by
        chance: its initial ones, else its looping, else its final ones
        (source/effects/particles.c particle_next_sequence)"""
        first, *counts = struct.unpack("<4h", self.map.read(part.address + self.pf["first sequence index"], 8))
        return range(first, first + next((n for n in counts if n > 0), 1))

    def sprite(self, part):
        """the particle's bitmap's first sprite, 16x16 greyscale (its
        brightness times its coverage)"""
        bitmap = part if part.group_name == "bitm" else self._dep(part.address + self.pf["bitmap"])
        if bitmap is None or bitmap.group_name != "bitm":
            return None, None
        if bitmap.index in self.sprites:
            return bitmap.index, self.sprites[bitmap.index]
        image = None
        try:
            crop = self.first_sprite(bitmap, 0 if part.group_name == "bitm" else self.start_sequences(part)[0])
            if crop is not None:
                r, g, b, a = crop.split()
                luma = Image.merge("RGB", (r, g, b)).convert("L")
                # brightness times coverage
                pixels = [lv * av // 255 for lv, av in zip(luma.getdata(), a.getdata())]
                peak = max(pixels) or 1
                image = Image.new("L", (CELL, CELL))
                image.putdata([min(255, p * 255 // peak) for p in pixels])
        except (ValueError, KeyError, IndexError, OSError):
            image = None
        self.sprites[bitmap.index] = image
        return bitmap.index, image

    def colour(self, part):
        """the colour of the particle's picture (the tint multiplies it: a
        muzzle flash's orange is its bitmap's): the first sprites of the
        sequences it can start with together, weighted by coverage, brightest
        channel 255. By particle, not by bitmap: a bitmap's sequences differ
        (a covenant flash is a pale green in one and cyan in another)"""
        if part.index in self.colours:
            return self.colours[part.index]
        made = (255, 255, 255)
        try:
            bitmap = self._dep(part.address + self.pf["bitmap"])
            crops = [self.first_sprite(bitmap, sequence) for sequence in self.start_sequences(part)] \
                if bitmap is not None and bitmap.group_name == "bitm" else []
            sums, total = [0, 0, 0], 0
            for crop in crops:
                if crop is not None:
                    *bands, a = crop.split()
                    weights = list(a.getdata())
                    total += sum(weights)
                    sums = [v + sum(c * w for c, w in zip(band.getdata(), weights)) for v, band in zip(sums, bands)]
            top = max(sums)
            if top >= 8 * max(total, 1):
                made = tuple(int(round(v * 255 / top)) for v in sums)
        except (ValueError, KeyError, IndexError, OSError):
            pass
        self.colours[part.index] = made
        return made

    def physics(self, part):
        """gravity (wu/s^2, + falls) and drag (1/s) from the particle's point
        physics: lighter than air rises"""
        physics = self._dep(part.address + self.pf["physics"])
        if physics is None or physics.group_name != "pphy":
            return 0.0, 0.0
        raw = self.map.read(physics.address, self.defs.size("PointPhysics"))
        density = struct.unpack_from("<f", raw, self.phf["density"])[0]
        scale = struct.unpack_from("<f", raw, self.phf["air gravity scale"])[0] or 1.0
        friction = struct.unpack_from("<f", raw, self.phf["air friction"])[0]
        if density <= 0:
            gravity = 0.0
        else:
            gravity = GRAVITY * scale * max(-0.3, 1.0 - 0.0011 / density)
        return gravity, max(0.0, min(15.0, friction * 30.0))

    def build(self):
        """the records (by effect tag index), the cells' images, and which
        bitmap each record's emitters use"""
        emitters_by_effect = {}
        usage = {}
        for tag in self.map.tags:
            if tag.group_name != "effe":
                continue
            ec, eptr = self._block(tag.address + self.ef["events"])
            events = []
            for e in range(max(ec, 0)):
                base = eptr + e * self.defs.size("EffectEvent")
                pc, pp = self._block(base + self.ev["particles"])
                entries = []
                for k in range(max(pc, 0))[:MAXIMUM_EMITTERS]:
                    raw = self.map.read(pp + k * self.defs.size("EffectParticle"), self.defs.size("EffectParticle"))
                    part = self.map.tag(struct.unpack_from("<I", raw, self.ep["particle type"] + 12)[0])
                    if part is None or part.group_name != "part":
                        continue
                    bitmap_index, image = self.sprite(part)
                    if bitmap_index is not None and image is not None:
                        usage[bitmap_index] = usage.get(bitmap_index, 0) + 1
                    entries.append((raw, part, bitmap_index))
                events.append(entries)
            if any(events):
                emitters_by_effect[tag.index] = events
        # the cells: the most used bitmaps, the rest the most like one of them
        # The PC flame travels as a contrail, rather than an effect emitter.
        # Reserve its original cloud-fire sprite explicitly for the native trail.
        for tag in self.map.tags:
            if tag.group_name == "bitm" and tag.name == "weapons\\flamethrower\\bitmaps\\cloud fire":
                _, image = self.sprite(tag)
                if image is not None:
                    usage[tag.index] = usage.get(tag.index, 0) + 1
        # Keep actual flame shapes instead of replacing the Flamethrower
        # stream with the nearest generic spark when the 32-cell atlas fills.
        ranked = [b for b, _ in sorted(usage.items(), key=lambda kv:
                  (not self.map.tags[kv[0]].name.startswith("weapons\\flamethrower\\"), -kv[1]))]
        cells = [_blob()] + [self.sprites[b] for b in ranked[:CELLS - 1]]
        cell_of = {b: i + 1 for i, b in enumerate(ranked[:CELLS - 1])}
        self.flame_cell = next((cell_of[b] for b in ranked[:CELLS - 1]
                               if self.map.tags[b].name.startswith("weapons\\flamethrower\\")), 0)
        for b in ranked[CELLS - 1:]:
            img = list(self.sprites[b].getdata())
            best, best_cost = 0, None
            for i, cell in enumerate(cells):
                cost = sum((p - q) * (p - q) for p, q in zip(img, cell.getdata()))
                if best_cost is None or cost < best_cost:
                    best, best_cost = i, cost
            cell_of[b] = best
        records = {}
        for index, events in emitters_by_effect.items():
            records[index] = self.record(events, cell_of)
        # (white: each emitter's tint holds its picture's colour, record)
        colours = [(255, 255, 255)] * len(cells)
        return records, cells, colours

    def record(self, events, cell_of):
        ep, pf = self.ep, self.pf
        out = bytearray()
        firsts = [0]
        packed = []
        for entries in events:
            for raw, part, bitmap_index in entries:
                praw = self.map.read(part.address, self.defs.size("Particle"))

                def f(offset, n=1):
                    return struct.unpack_from(f"<{n}f", raw, offset)

                create = struct.unpack_from("<H", raw, ep["create"])[0] & 3
                violence = struct.unpack_from("<H", raw, ep["violence mode"])[0]
                location = struct.unpack_from("<h", raw, ep["location"])[0]
                pflags = struct.unpack_from("<I", raw, ep["flags"])[0]
                distribution = struct.unpack_from("<H", raw, ep["distribution function"])[0]
                count_min, count_max = struct.unpack_from("<2h", raw, ep["count"])
                blend = struct.unpack_from("<H", praw, pf["framebuffer blend function"])[0]
                life = struct.unpack_from("<2f", praw, pf["lifespan"])
                fade_in, fade_out = struct.unpack_from("<2f", praw, pf["fade in time"])
                animation = struct.unpack_from("<2f", praw, pf["radius animation"])
                gravity, drag = self.physics(part)
                # tint: Halo's ARGB floats
                lower = struct.unpack_from("<4f", raw, ep["tint lower bound"])
                upper = struct.unpack_from("<4f", raw, ep["tint upper bound"])

                # (times its picture's own colour: the renderer draws nearly
                # every particle as one round glow in its cell's colour, and
                # half of a map's 58-63 bitmaps have no cell of their own)
                own = self.colour(part)

                def rgba(c):
                    a, r, g, b = (max(0, min(255, int(round(v * 255)))) for v in c)
                    return tuple(int(round(v * o / 255)) for v, o in zip((r, g, b), own)) + (a,)

                flags = create | ((pflags & 1) << 2) | ((1 if blend in (3, 7) else 0) << 3)
                end_scale = animation[1] if animation[1] > 0 else 1.0

                def ms(v):
                    return max(0, min(65535, int(round(v * 1000))))

                packed.append(EMITTER.pack(
                    max(0, min(255, location)) if location >= 0 else 255, flags,
                    cell_of.get(bitmap_index, 0), distribution & 255,
                    max(0, min(255, count_min)), max(0, min(255, max(count_min, count_max))),
                    violence & 255, max(-127, min(127, int(round(gravity * 8)))),
                    ms(life[0]), ms(max(life)), ms(fade_in), ms(fade_out),
                    *f(ep["velocity"], 2), *f(ep["velocity cone angle"]), *f(ep["radius"], 2),
                    *f(ep["distribution radius"], 2), *f(ep["relative offset"], 3),
                    *f(ep["relative direction vector"], 3),
                    *rgba(lower), *rgba(upper),
                    max(0, min(255, int(round(drag * 16)))), max(0, min(255, int(round(end_scale * 32)))), 0, 0))
            firsts.append(len(packed))
        # (an effect's emitters past MAXIMUM_RECORD are left out, from its
        # last events)
        while 4 + 2 * len(firsts) + 2 + EMITTER.size * len(packed) > MAXIMUM_RECORD and packed:
            packed.pop()
            firsts = [min(x, len(packed)) for x in firsts]
        out += struct.pack(">HH", len(firsts) - 1, len(packed))
        out += struct.pack(f">{len(firsts)}H", *firsts)
        out += b"\0" * ((-len(out)) % 4)
        out += b"".join(packed)
        return bytes(out)

    def write(self, path):
        records, cells, colours = self.build()
        atlas = Image.new("L", (COLUMNS * CELL, ROWS * CELL))
        for i, cell in enumerate(cells):
            atlas.paste(cell, ((i % COLUMNS) * CELL, (i // COLUMNS) * CELL))
        pixels = list(atlas.getdata())
        i4 = bytes(((pixels[i] * 15 + 127) // 255) << 4 | ((pixels[i + 1] * 15 + 127) // 255)
                   for i in range(0, len(pixels), 2))
        indices = sorted(records)
        index_offset = 32
        atlas_offset = index_offset + 8 * len(indices)
        atlas_offset += (-atlas_offset) % 16
        # each cell's colour (RGBA) after the atlas
        colour_table = b"".join(bytes((r, g, b, 255)) for r, g, b in colours)
        colour_table += b"\0" * (4 * CELLS - len(colour_table))
        offset = atlas_offset + len(i4) + len(colour_table)
        table = bytearray()
        body = bytearray()
        for index in indices:
            record = records[index]
            table += struct.pack(">HHI", index, len(record), offset + len(body))
            body += record
            body += b"\0" * ((-len(body)) % 16)
        out = bytearray(MAGIC + struct.pack(">IHHII", VERSION, len(indices), len(cells), index_offset, atlas_offset))
        out += b"\0" * (index_offset - len(out))
        out += table
        out += b"\0" * (atlas_offset - len(out))
        out += i4
        out += colour_table
        out += body
        explosions = sorted((t.index, EXPLOSIONS[t.name]) for t in self.map.tags
                            if t.group_name == "effe" and t.name in EXPLOSIONS)
        out += b"\0" * ((-len(out)) % 4)
        struct.pack_into(">IH", out, 20, len(out), len(explosions))
        out[26] = self.flame_cell
        for index, kind in explosions:
            out += struct.pack(">HBB", index, kind, 0)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(bytes(out))
        return {"effects": len(indices), "emitters": sum(struct.unpack_from(">H", r, 2)[0] for r in records.values()),
                "cells": len(cells), "explosions": len(explosions), "bytes": len(out)}


# ---------- a shield's pop: its particles' own pictures

# (port/n64/src/n64_particles.c draw_pops: SHIELD FLARE's pop, drawn as Halo
# draws its particles -- each one its bitmap's frames, in turn, screen-facing
# or along its motion. Only the shield depleted effects of the map's bipeds.)
#
#     fx/<map>.pop: 'N64P', u8 version, entry count, picture count, pad;
#         entries: u16 effect tag index, u8 event, u8 emitter, u8 picture,
#         pad x3; then each picture's u32 CRC-32: its file
#     fx/pop-<crc32, 8 hex digits>.pic (a picture, written once a cartridge
#         whatever the maps that use it): 'N64Q', u8 version, frames (1-8),
#         orientation (0 facing the screen, 1 along its motion), flags (1
#         may run backwards, 2 starts on a random frame, 4 and 8 mirrored at
#         random across and up, 16 plays once and is gone); u16 a frame's
#         width (a multiple of 16) and height (even), in texels; u8 frames a
#         second, least and most; u16 the sprite pixels twice the particle's
#         radius spans (Halo's 1 / "sprite size"); u8 its least size in
#         pixels, pad; s8 each frame's registration point in its frame
#         (x, y; 8 pairs); pad to 48 bytes; then the frames, I4 (each
#         width / 2 x height bytes)
POP_MAGIC, POP_PICTURE_MAGIC = b"N64P", b"N64Q"
POP_VERSION = 1
POP_FRAMES = 8
POP_PICTURES = 4
POP_ENTRIES = 32
POP_TEXELS = 4096  # a frame's texels at most: a texture load (TMEM) at most
# (the pictures half again as bright: Halo adds them to the screen, the N64
# blends them over it, which shows them fainter on a lit background)
POP_GAIN = 1.5
POP_HEADER = struct.Struct(">4sBBBBHHBBHBB16b14x")
assert POP_HEADER.size == 48
# (particle definition flags, source/effects/particles.c)
_CAN_ANIMATE_BACKWARDS, _RANDOM_START_FRAME = 1 << 0, 1 << 2
_RANDOM_H_MIRROR, _RANDOM_V_MIRROR = 1 << 10, 1 << 11


class PopPictures:
    """the pictures of the particles of the map's bipeds' shield depleted
    effects, each its bitmap's frames (one sequence's sprites) as I4: Halo's
    own, at full size, cropped to what they show"""

    def __init__(self, xmap, defs):
        self.map = xmap
        self.defs = defs
        self.particles = EffectParticles(xmap, defs)
        self.bf = _fields(defs, "Bitmap")
        self.sf = _fields(defs, "BitmapGroupSequence")
        self.spf = _fields(defs, "BitmapGroupSprite")
        self.pf = _fields(defs, "Particle")
        self.object_fields = _fields(defs, "Object")
        self.collision_fields = _fields(defs, "ModelCollisionGeometry")

    def depletion_effects(self):
        """the map's bipeds' shield depleted effects (tags), each once"""
        found = {}
        for tag in self.map.tags:
            if tag.group_name != "bipd":
                continue
            collision = self.particles._dep(tag.address + self.object_fields["collision model"])
            if collision is None or collision.group_name != "coll":
                continue
            effect = self.particles._dep(collision.address + self.collision_fields["shield depleted effect"])
            if effect is not None and effect.group_name == "effe":
                found[effect.index] = effect
        return [found[i] for i in sorted(found)]

    def picture(self, part):
        """a particle's picture (the file's bytes), or None"""
        pf = self.pf
        raw = self.map.read(part.address, self.defs.size("Particle"))
        bitmap = self.particles._dep(part.address + pf["bitmap"])
        if bitmap is None or bitmap.group_name != "bitm":
            return None
        flags = struct.unpack_from("<I", raw, pf["flags"])[0]
        rate = struct.unpack_from("<2f", raw, pf["animation rate"])
        first, initial, looping, final = struct.unpack_from("<4h", raw, pf["first sequence index"])
        sprite_size = struct.unpack_from("<f", raw, pf["sprite size"])[0]
        orientation = struct.unpack_from("<H", raw, pf["orientation"])[0]
        minimum = struct.unpack_from("<f", raw, pf["minimum size"])[0]
        if sprite_size <= 0 or orientation > 1:
            return None
        try:
            images = bitmap_images(self.map, bitmap, self.defs)
            count, pointer = self.particles._block(bitmap.address + self.bf["bitmap group sequence"])
            sequence = first if 0 <= first < count else 0
            if count <= 0:
                return None
            sprite_count, sprites = self.particles._block(
                pointer + sequence * self.defs.size("BitmapGroupSequence") + self.sf["sprites"])
            frames = []
            for k in range(min(max(sprite_count, 0), POP_FRAMES)):
                sraw = self.map.read(sprites + k * self.defs.size("BitmapGroupSprite"),
                                     self.defs.size("BitmapGroupSprite"))
                index = struct.unpack_from("<h", sraw, self.spf["bitmap index"])[0]
                if not 0 <= index < len(images):
                    return None
                left, right, top, bottom = (struct.unpack_from("<f", sraw, self.spf[q])[0]
                                            for q in ("left", "right", "top", "bottom"))
                rx, ry = struct.unpack_from("<2f", sraw, self.spf["registration point"])
                full = decode(self.map, images[index], 1 << 16)
                w, h = full.size
                box = (int(round(left * w)), int(round(top * h)), int(round(right * w)), int(round(bottom * h)))
                r, g, b, a = full.crop(box).split()
                # brightness times coverage (an additive particle's picture:
                # its colour is what it adds)
                grey = Image.merge("RGB", (r, g, b)).convert("L")
                grey = Image.frombytes("L", grey.size, bytes(v * c // 255 for v, c in zip(grey.tobytes(), a.tobytes())))
                frames.append((grey, (rx * w, ry * h)))
        except (ValueError, KeyError, IndexError, OSError):
            return None
        if not frames:
            return None
        # (each frame cropped to what it shows, its registration point kept;
        # one frame size for all, a texture load each)
        boxes = [f.point(lambda v: 255 if v * POP_GAIN >= 9 else 0).getbbox() or (0, 0, 1, 1) for f, _ in frames]
        width = max(b[2] - b[0] for b in boxes)
        height = max(b[3] - b[1] for b in boxes)
        width = (width + 15) & ~15
        height = (height + 1) & ~1
        if width * height > POP_TEXELS or width > 255 or height > 255:
            return None
        pixels = bytearray()
        anchors = []
        for (grey, (rx, ry)), box in zip(frames, boxes):
            cell = Image.new("L", (width, height))
            cell.paste(grey.crop(box), (0, 0))
            values = cell.tobytes()
            levels = [min(15, (int(v * POP_GAIN) * 15 + 127) // 255) for v in values]
            pixels += bytes(levels[i] << 4 | levels[i + 1] for i in range(0, len(levels), 2))
            anchor = (int(round(rx - box[0])), int(round(ry - box[1])))
            # (a registration point a byte cannot hold: no picture, the pop's
            # round glows)
            if not all(-128 <= v <= 127 for v in anchor):
                return None
            anchors += anchor
        anchors += [0, 0] * (POP_FRAMES - len(frames))
        once = initial > 0 and looping <= 0 and final <= 0
        bits = ((1 if flags & _CAN_ANIMATE_BACKWARDS else 0) |
                (2 if flags & _RANDOM_START_FRAME else 0) |
                (4 if flags & _RANDOM_H_MIRROR else 0) | (8 if flags & _RANDOM_V_MIRROR else 0) |
                (16 if once else 0))
        low, high = (max(0, min(255, int(round(v)))) for v in (min(rate), max(rate)))
        header = POP_HEADER.pack(POP_PICTURE_MAGIC, POP_VERSION, len(frames), orientation, bits, width, height,
                                 low, high, max(1, min(65535, int(round(1.0 / sprite_size)))),
                                 max(0, min(255, int(round(minimum)))), 0, *anchors)
        return header + bytes(pixels)

    def write(self, filesystem):
        """fx/<map>.pop and the pictures it names (fx/pop-*.pic)"""
        import zlib
        filesystem = Path(filesystem)
        entries, pictures, files = [], [], {}
        by_part = {}
        ep, ev = self.particles.ep, self.particles.ev
        for effect in self.depletion_effects():
            count, pointer = self.particles._block(effect.address + self.particles.ef["events"])
            for e in range(max(count, 0)):
                base = pointer + e * self.defs.size("EffectEvent")
                pc, pp = self.particles._block(base + ev["particles"])
                emitter = 0
                # (the emitters as EffectParticles.build counts them)
                for k in range(max(pc, 0))[:MAXIMUM_EMITTERS]:
                    raw = self.map.read(pp + k * self.defs.size("EffectParticle"), self.defs.size("EffectParticle"))
                    part = self.map.tag(struct.unpack_from("<I", raw, ep["particle type"] + 12)[0])
                    if part is None or part.group_name != "part":
                        continue
                    if part.index not in by_part:
                        by_part[part.index] = self.picture(part)
                    data = by_part[part.index]
                    if data is not None and e < 256 and emitter < 256 and len(entries) < POP_ENTRIES:
                        crc = zlib.crc32(data)
                        if crc not in pictures and len(pictures) < POP_PICTURES:
                            pictures.append(crc)
                            files[crc] = data
                        if crc in pictures:
                            entries.append((effect.index, e, emitter, pictures.index(crc)))
                    emitter += 1
        path = filesystem / "fx" / f"{self.map.name}.pop"
        if not entries:
            path.unlink(missing_ok=True)
            return {"effects": 0, "pictures": 0, "bytes": 0}
        out = bytearray(POP_MAGIC + struct.pack(">BBBB", POP_VERSION, len(entries), len(pictures), 0))
        for index, event, emitter, picture in entries:
            out += struct.pack(">HBBB3x", index, event, emitter, picture)
        for crc in pictures:
            out += struct.pack(">I", crc)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(bytes(out))
        written = 0
        for crc, data in files.items():
            picture_path = filesystem / "fx" / f"pop-{crc:08x}.pic"
            if not picture_path.exists() or picture_path.read_bytes() != data:
                # (written whole, then named: maps converted at once share it)
                temporary = picture_path.with_name(f".{picture_path.name}.{os.getpid()}")
                try:
                    temporary.write_bytes(data)
                    toolpaths.replace_shared(temporary, picture_path)
                finally:
                    # (no half-written file left behind when the write fails)
                    temporary.unlink(missing_ok=True)
            written += len(data)
        return {"effects": len({e[0] for e in entries}), "emitters": len(entries), "pictures": len(pictures),
                "bytes": len(out), "picture bytes": written}
