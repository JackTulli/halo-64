"""The pieces of a pane of glass that breaks: the end of levels/<map>.glass
(glass.py), read by port/n64/src/n64_glass_pieces.c. Only a level whose glass can
break has one.

Halo makes them where it breaks the pane (source/physics/breakable_surfaces.c):
their places, number, speeds, spin and radius come from its globals and from
the damage, which the cartridge has. The rest is in the particle's tag, which
it has not, and is here: the life, the fall, the least size, the picture.

Halo draws a piece as one of four still pictures x a cloudy mask x the light of
the floor below, wherever that is brighter than what is behind it. Here the
pictures are an opacity, and the colour is that light.

The end, big endian, after the shapes:

    head (48)    HEAD: 4s "H64P"; H the breakable surfaces, H 0; then f each:
                 the fall (units a second, a second), the life's least and most
                 and the part of it that fades (seconds), the least size and
                 the size that is not drawn any more (a piece's width over the
                 view's height), half the side of each picture over the
                 piece's radius
    colours      4B each, a breakable surface's: the light on its pieces
    pictures     SIDE x SIDE of 4 bits each, two by two in one"""

import math
import struct

from .bitmaps import bitmap_images, decode
from .collision import CollisionBSP
from .effects import EffectParticles
from .level import sample_lightmap

MAGIC, HEAD = b"H64P", ">4s2H10f"
# a picture's texels a side; the pictures (n64_glass_pieces.c PIECE_TEXELS)
SIDE, PICTURES = 32, 4
# how strong the pieces are: 1, as bright as Halo's own where they are
# brightest. Halo's are faint at 320x240
STRENGTH = 0.9
# the part of a picture's brightness that is no more than what is behind it:
# Halo shows none of that
UNSEEN = 0.15
# a texel: this much of it its brightest third, so that the thin bright edges
# stay, the rest its mean
EDGES = 0.8
LUMA = (0.3, 0.59, 0.11)
# (source/physics/point_physics.c: units a tick a tick; the ticks a second; the
# lines that a particle's least size is of: source/render/render_particles.c)
GRAVITY, TICKS, LINES = 0.0035651791, 30, 480
# (source/effects/particles.c light_particle: added to the lightmap's colour,
# looked for this far down)
AMBIENT, DOWN = 0.1, 10.0
# a surface's flag: it can break
BREAKABLE = 8


def dependency(xmap, raw, offset):
    datum = struct.unpack_from("<I", raw, offset + 12)[0]
    return xmap.tag(datum) if datum != 0xFFFFFFFF else None


def breakables(builder, bsp_tag):
    """(how many breakable surfaces the level has, their material's number in
    the globals), or None"""
    x, bo = builder.map, builder.fields("ScenarioStructureBSP")
    count = struct.unpack("<i", x.read(bsp_tag.address + bo["breakable surfaces"], 4))[0]
    if count <= 0:
        return None
    bsp = CollisionBSP.read(x, struct.unpack("<iI", x.read(bsp_tag.address + bo["collision bsp"], 8))[1])
    listed, pointer = struct.unpack("<iI", x.read(bsp_tag.address + bo["collision materials"], 8))
    offset = builder.fields("ScenarioStructureBSPCollisionMaterial")["material"]
    size = builder.defs.size("ScenarioStructureBSPCollisionMaterial")
    for surface in bsp.surfaces:
        if surface[2] & BREAKABLE and 0 <= surface[4] < listed:
            return count, struct.unpack("<h", x.read(pointer + surface[4] * size + offset, 2))[0]
    return None


def particle_of(builder, material):
    """the particle's tag that the globals have for a broken surface of the
    material, or None"""
    x, defs = builder.map, builder.defs
    for tag in x.tags:
        if tag.group_name == "matg":
            count, pointer = struct.unpack("<iI", x.read(tag.address + builder.fields("Globals")["materials"], 8))
            if not 0 <= material < count:
                return None
            at = pointer + material * defs.size("GlobalsMaterial") + builder.fields("GlobalsMaterial")["particle effects"]
            count, pointer = struct.unpack("<iI", x.read(at, 8))
            found = dependency(x, x.read(pointer, 16), 0) if count > 0 else None
            return found if found is not None and found.group_name == "part" else None
    return None


def strengths(grey, side=SIDE):
    """a picture (rows of 0 to 1) in the middle of a square of its longer side:
    side x side opacities of 0 to 15"""
    height, width = len(grey), len(grey[0])
    whole = max(height, width)
    top, left, fine = (whole - height) // 2, (whole - width) // 2, 4
    out = []
    for j in range(side):
        for i in range(side):
            samples = []
            for v in range(fine):
                row = int((j + (v + 0.5) / fine) * whole / side) - top
                for u in range(fine):
                    column = int((i + (u + 0.5) / fine) * whole / side) - left
                    samples.append(grey[row][column] if 0 <= row < height and 0 <= column < width else 0.0)
            samples = sorted(min(1.0, max(0.0, (s - UNSEEN) / (1 - UNSEEN) * STRENGTH)) for s in samples)
            brightest = samples[-(len(samples) // 3):]
            value = EDGES * sum(brightest) / len(brightest) + (1 - EDGES) * sum(samples) / len(samples)
            out.append(int(round(value * 15)))
    return out


def pictures(builder, part):
    """(the pictures together, half the side of each over the piece's radius)"""
    x, defs = builder.map, builder.defs
    reader = EffectParticles(x, defs)
    raw = x.read(part.address, defs.size("Particle"))
    bitmap, mask = (dependency(x, raw, reader.pf[name]) for name in ("bitmap", "secondary bitmap"))
    if bitmap is None:
        raise ValueError("its pieces have no picture")
    images = bitmap_images(x, bitmap, defs)
    scale = struct.unpack_from("<f", raw, reader.pf["sprite size"])[0]
    cloud = decode(x, bitmap_images(x, mask, defs)[0], 1 << 16).convert("RGB") if mask is not None else None
    count, pointer = struct.unpack("<iI", x.read(bitmap.address + reader.bf["bitmap group sequence"], 8))
    sheet, halves = [bytearray(2 * SIDE) for _ in range(2 * SIDE)], []
    starts = [s for s in reader.start_sequences(part) if s < count]
    if not starts or scale <= 0:
        raise ValueError("its pieces have no picture")
    for k in range(PICTURES):
        at = pointer + starts[k % len(starts)] * defs.size("BitmapGroupSequence") + reader.sf["sprites"]
        sprites, first = struct.unpack("<iI", x.read(at, 8))
        if sprites <= 0:
            raise ValueError("its pieces have no picture")
        sprite = x.read(first, defs.size("BitmapGroupSprite"))
        image = images[struct.unpack_from("<h", sprite, reader.spf["bitmap index"])[0]]
        full = decode(x, image, 1 << 16).convert("RGB")
        left, right, top, bottom = (struct.unpack_from("<f", sprite, reader.spf[q])[0] for q in ("left", "right", "top", "bottom"))
        x0, x1 = (int(round(q * full.width)) for q in (left, right))
        y0, y1 = (int(round(q * full.height)) for q in (top, bottom))
        own, over = full.load(), cloud.load() if cloud is not None else None
        rows = []
        for j in range(y0, y1):
            row = []
            for i in range(x0, x1):
                colour = own[i, j]
                # (the mask lies over the whole bitmap as the picture does)
                other = over[i * cloud.width // full.width, j * cloud.height // full.height] if over else (255, 255, 255)
                row.append(sum(w * a * b for w, a, b in zip(LUMA, colour, other)) / 65025.0)
            rows.append(row)
        values = strengths(rows)
        for j in range(SIDE):
            start = SIDE * (k & 1)
            sheet[SIDE * (k >> 1) + j][start:start + SIDE] = bytes(values[j * SIDE:(j + 1) * SIDE])
        halves.append(max(x1 - x0, y1 - y0) * scale)
    return b"".join(bytes(a << 4 | b for a, b in zip(row[::2], row[1::2])) for row in sheet), halves


def light_below(builder, bsp_tag, places):
    """the lightmap's colour on the floor under each place, or None"""
    from .glass import corners_of, materials
    x = builder.map
    pages = builder.lightmap_pages(bsp_tag, builder.fields("ScenarioStructureBSP"))
    found = [(DOWN, None)] * len(places)
    for tag, page, _, numbers, vertices, place in materials(builder, bsp_tag):
        if tag.group_name != "senv" or not 0 <= page < len(pages) or not pages[page]:
            continue
        data, lit = x.read(place, vertices * 32), x.read(place + vertices * 32, vertices * 8)
        points = [struct.unpack_from("<3f", data, v * 32) for v in range(vertices)]
        for triangle in corners_of(builder, bsp_tag, numbers):
            a, b, c = (points[v] for v in triangle)
            size = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
            if abs(size) < 1e-9:
                continue
            for i, p in enumerate(places):
                u = ((b[1] - c[1]) * (p[0] - c[0]) + (c[0] - b[0]) * (p[1] - c[1])) / size
                v = ((c[1] - a[1]) * (p[0] - c[0]) + (a[0] - c[0]) * (p[1] - c[1])) / size
                shares = (u, v, 1 - u - v)
                far = p[2] - sum(k * q[2] for k, q in zip(shares, (a, b, c)))
                if min(shares) < 0 or not 0 <= far < found[i][0]:
                    continue
                at = [struct.unpack_from("<hh", lit, w * 8 + 4) for w in triangle]
                s, t = (sum(k * q[n] for k, q in zip(shares, at)) / 32767.0 for n in (0, 1))
                found[i] = (far, sample_lightmap(pages[page], s, t))
    return [light for _, light in found]


def colours(builder, bsp_tag, triangles, count):
    """each breakable surface's: the mean light under its panes' triangles"""
    panes = [[tuple(sum(p[k] for p in t.points) / 3 for k in range(3)) for t in triangles if t.breakable == surface]
             for surface in range(count)]
    lights = iter(light_below(builder, bsp_tag, [p for places in panes for p in places]))
    out = []
    for places in panes:
        own = [light for light in (next(lights) for _ in places) if light is not None]
        mean = [sum(light[k] for light in own) / len(own) for k in range(3)] if own else (0.4, 0.4, 0.4)
        out.append(bytes(int(round(255 * min(1.0, max(0.0, c + AMBIENT)))) for c in mean) + b"\xff")
    return out


def make(builder, bsp_tag, triangles):
    """the file's end, or nothing: none of the level's glass can break, or it
    breaks without a particle"""
    found = breakables(builder, bsp_tag)
    part = particle_of(builder, found[1]) if found else None
    if part is None:
        return b""
    x, defs = builder.map, builder.defs
    pf, raw = builder.fields("Particle"), x.read(part.address, defs.size("Particle"))
    physics = dependency(x, raw, pf["physics"])
    # (the cached maps have the sum made: what a second adds to the speed, in
    # gravities; below 0 it falls)
    rise = struct.unpack("<f", x.read(physics.address + builder.fields("PointPhysics")["air gravity scale"], 4))[0] if physics else 0.0
    life = struct.unpack_from("<2f", raw, pf["lifespan"])
    fade, least, gone = (struct.unpack_from("<f", raw, pf[name])[0] for name in ("fade out time", "minimum size", "fade end size"))
    picture, halves = pictures(builder, part)
    numbers = (-rise * GRAVITY * TICKS * TICKS, min(life), max(life), fade, least / LINES, gone / LINES, *halves)
    if not all(map(math.isfinite, numbers)) or not 0 < max(life) < 30:
        raise ValueError("its pieces' numbers make no sense")
    return struct.pack(HEAD, MAGIC, found[0], 0, *numbers) + b"".join(colours(builder, bsp_tag, triangles, found[0])) + picture
