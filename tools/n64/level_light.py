"""The light on a map's walls and floors, as Halo's own renderer (the Xbox's:
rasterizer_xbox_environment.c and its shaders) comes to it from the map's
lightmap. The N64 has one colour a vertex, and two parts of Halo's are not in
the lightmap's colours:

* The light's direction. A lightmap's vertices have the vector of the light
  that falls there, v. Halo draws the lightmap x (1 - a + a x (n . v / |v|)),
  a = |v| x |v|, n the bump map's normal: what is lit from the side is darker
  than its lightmap. (On the vertex, with the bump map's mean normal: share.)
* The reflection. A shader with a cube map adds it: ((c x t) + c^8 x (1 - t))
  x b, c the cube map's colour, t and b between the shader's "parallel" and
  "perpendicular" colours and brightnesses by the square of the cosine between
  the surface and the view; x the maps' alphas; x the lightmap's own
  brightness (reflection_light). The N64 draws one texture x one colour, so its
  mean over the ways to see such a surface goes to the light (Reflection).

Both cost nothing in the game: the level's colours are other ones"""

import copy
import math
import struct

from .bitmaps import bitmap_images, decode

# which parts a level has
DIRECTION = True
REFLECTION = True

# how much of each of the lightmap's channels dims a reflection (the renderer's
# constant 0x80B050 over 255)
REFLECTION_LIGHT = (0x80 / 255.0, 0xB0 / 255.0, 0x50 / 255.0)
# a view of a surface: the camera level, turned every way; the rays through
# the screen (across, up: tangents, of a 70 x 55 degree view)
TURNS = 16
RAYS = [(x, y) for x in (-0.56, -0.28, 0.0, 0.28, 0.56) for y in (-0.35, 0.0, 0.35)]
VIEWS = [((math.cos(turn), math.sin(turn)), [
    tuple(c / math.sqrt(1.0 + x * x + y * y) for c in (
        math.cos(turn) - x * math.sin(turn), math.sin(turn) + x * math.cos(turn), y)) for x, y in RAYS])
    for turn in (2.0 * math.pi * k / TURNS for k in range(TURNS))]


def direction(normal, towards):
    """a lightmap's vertex's light: (how much of it is directed, the cosine
    of its way to the surface's normal); towards, the vector to it, its length
    how directed"""
    square = sum(c * c for c in towards)
    return min(1.0, square), sum(a * b for a, b in zip(normal, towards)) / math.sqrt(square) if square else 0.0


def share(directed, facing, flatness):
    """how much of its lightmap's light a surface shows; flatness, the bump
    map's mean normal along the surface's"""
    return 1.0 - directed + directed * max(0.0, facing * flatness) if DIRECTION else 1.0


def reflection_light(light, scale):
    """how much of a reflection the lightmap leaves (scale, the shader's
    "lightmap brightness scale": 0, as bright as the lightmap; 1, all of it)"""
    bright = min(1.0, sum(c * k for c, k in zip(light, REFLECTION_LIGHT)))
    return bright + (1.0 - bright) * scale


def cube_faces(xmap, image):
    """a cube map's six faces, each (mean colour, mean of its colour's eighth
    power): +x, -x, +y, -y, +z, -z"""
    out = []
    for face in range(6):
        part = copy.copy(image)
        part.size = image.size // 6
        part.offset = image.offset + face * part.size
        means, eighths = [], []
        for channel in decode(xmap, part, 1 << 16).convert("RGB").split():
            counts = channel.histogram()
            total = float(sum(counts))
            means.append(sum(n * v for v, n in enumerate(counts)) / total / 255.0)
            eighths.append(sum(n * (v / 255.0) ** 8 for v, n in enumerate(counts)) / total)
        out.append((means, eighths))
    return out


class Reflection:
    """an environment shader's reflection, on average"""

    def __init__(self, faces, brightness, colours, scale, mask):
        # (brightness and colours: perpendicular, parallel)
        self.faces, self.brightness, self.colours, self.scale, self.mask = faces, brightness, colours, scale, mask
        self.known = {}

    def added(self, normal):
        """the colour it adds to a surface with this normal: the mean over
        VIEWS, a ray for as much of the surface as it shows"""
        key = tuple(round(c * 8.0) / 8.0 for c in normal)
        if key not in self.known:
            length = math.sqrt(sum(c * c for c in key)) or 1.0
            n = [c / length for c in key]
            total, weights = [0.0, 0.0, 0.0], 0.0
            for forward, rays in VIEWS:
                facing = max(0.0, -(n[0] * forward[0] + n[1] * forward[1])) ** 2
                bright = self.brightness[1] + (self.brightness[0] - self.brightness[1]) * facing
                tint = [b + (a - b) * facing for a, b in zip(*self.colours)]
                for ray in rays:
                    seen = -sum(a * b for a, b in zip(n, ray))
                    if seen <= 0.0:
                        continue
                    back = [r + 2.0 * seen * c for r, c in zip(ray, n)]
                    weights += seen
                    for axis, c in enumerate(back):
                        mean, eighth = self.faces[2 * axis + (c < 0.0)]
                        for k in range(3):
                            total[k] += seen * c * c * bright * (mean[k] * tint[k] + eighth[k] * (1.0 - tint[k]))
            self.known[key] = [t / weights * self.mask if weights else 0.0 for t in total]
        return self.known[key]


class Look:
    """what Halo makes of the light on an environment shader's surfaces"""

    def __init__(self, colour, flatness, reflection):
        # (colour, what a light of 1 shows, on average)
        self.colour, self.flatness, self.reflection = colour, flatness, reflection

    def shown(self, light, normal, directions, step=1.0):
        """the light that shows the shader's mean colour as Halo does --
        step of the way there from the lightmap's (level.py DETAIL_LIGHT);
        directions, None without a lightmap (nothing is dimmed then)"""
        dimmed = share(*directions, self.flatness) if directions else 1.0
        out = [c * dimmed for c in light]
        if self.reflection:
            left = reflection_light(light, self.reflection.scale) if directions else 1.0
            out = [o + a * left / max(c, 0.02) for o, a, c in zip(out, self.reflection.added(normal), self.colour)]
        return tuple(out) if step == 1.0 else tuple(l ** (1.0 - step) * o ** step for l, o in zip(light, out))


def look(xmap, defs, fields, tag, colour):
    """an environment shader's Look; colour, what a light of 1 shows of it"""
    def read(field, fmt):
        return struct.unpack("<" + fmt, xmap.read(tag.address + fields[field], struct.calcsize("<" + fmt)))

    def images(field):
        datum = struct.unpack("<I", xmap.read(tag.address + fields[field] + 12, 4))[0]
        bitmap = xmap.tag(datum) if datum != 0xFFFFFFFF else None
        return bitmap_images(xmap, bitmap, defs) if bitmap is not None else []

    def channel(field, k, missing=1.0):
        """a map's mean, one channel (0..1)"""
        found = images(field)
        try:
            pixels = decode(xmap, found[0], 128).convert("RGBA").getchannel(k) if found else None
        except ValueError:
            pixels = None
        return missing if pixels is None else sum(pixels.getdata()) / (pixels.width * pixels.height) / 255.0

    kind, flags = read("shader environment type", "H")[0], read("shader environment flags", "H")[0]
    # (bit 1: the bump map is a mask of the reflection, no bumps)
    flatness = 1.0 if flags & 2 else max(0.0, min(1.0, 2.0 * channel("bump map", 2) - 1.0))
    brightness = read("perpendicular brightness", "f") + read("parallel brightness", "f")
    cube = images("reflection cube map") if REFLECTION and max(brightness) > 0.0 else []
    if not cube:
        return Look(colour, flatness, None)
    base, primary = channel("base map", 3), channel("primary detail map", 3)
    secondary = channel("secondary detail map", 3)
    # (the renderer's three kinds: normal, blended, blended with the base's own)
    mask = [base * ((1.0 - secondary) * secondary + secondary * primary),
            (1.0 - base) * secondary + base * primary, base][min(kind, 2)] * channel("micro detail map", 3)
    if flags & 2:
        mask *= sum(channel("bump map", k) for k in range(3)) / 3.0
    return Look(colour, flatness, Reflection(cube_faces(xmap, cube[0]), brightness,
                                             (read("perpendicular color", "3f"), read("parallel color", "3f")),
                                             read("lightmap brightness scale", "f")[0], mask))


def light_walls(builder, surface_info):
    """puts it on the level's vertices (level.py build's surfaces, split by
    the lightmap before); returns each material's Look. builder.directions
    are the new vertices' then, for the light between them (terrain_tiles.py):
    a step after this one that makes new corners of tiled ground gives them
    theirs (level_mist.py empty)"""
    fields = builder.fields("ShaderEnvironment")
    looks = {}
    for datum, material in builder.material_by_shader.items():
        tag = builder.map.tag(datum)
        if tag is None or tag.group_name != "senv":
            continue
        base = struct.unpack("<I", builder.map.read(tag.address + fields["base map"] + 12, 4))[0]
        colours = builder.wall_colours(tag, base)
        if colours is None:
            continue
        found = look(builder.map, builder.defs, fields, tag, colours[1])
        terrain = builder.material_terrain[material]
        for m in terrain.variants if terrain else (material,):
            looks[m] = found
    # (the vertices kept with their numbers: a later one never gets the same)
    made, directions = {}, {}
    for triangles in surface_info:
        for i, (material, *corners) in enumerate(triangles or ()):
            found = looks.get(material)
            if found is None:
                continue
            for v in corners:
                if (id(found), id(v)) not in made:
                    known = builder.directions.get(id(v)) if v[4] else None
                    lit = v[:3] + (found.shown(v[3], v[1], known, builder.detail_light),) + v[4:]
                    # (v kept: its number is not another's)
                    made[id(found), id(v)] = lit, v
                    directions[id(lit)] = known
            triangles[i] = (material, *(made[id(found), id(v)][0] for v in corners))
    builder.directions, builder.lit = directions, [lit for lit, _ in made.values()]
    return looks
