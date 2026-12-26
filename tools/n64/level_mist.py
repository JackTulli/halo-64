"""A map's ground mist, baked into its level.

Halo has a second fog beside the one of distance: a plane with a layer of mist
under it (the structure's fog planes, each with a fog tag). Over Chill Out's
lower floor it is a pale blue. What lies under the plane has a share of the
mist's colour: the tag's density x f(depth under the plane / the tag's depth) x
f(distance from the eye / the tag's distance), f the curve in the map's own
texture (rasterizer\\planar fog density: 0 at 0, 1/2 near 1/2, 1 at 1).

The N64 draws no second fog. But most of Chill Out's floor is seen from further
than the mist's distance (two units), and from there on the share depends on the
place alone. So the converter puts it into the light on the floor's vertices:
the colour they bring the texture to, on average, is the one that Halo shows.
The renderer does the same work as before, on the same triangles, with the same
textures. Nearer than two units it shows more mist than Halo.

A wall that stands in the mist keeps its look: its foot's light reaches up to
its top, and the mist would climb it (a cut at the plane costs triangles), or
bring out the grain of a dark texture. Only ground that ends within RISE of the
plane is in the mist.

Light and shadow are weaker under the mist, and the floor needs fewer triangles
to show them (level.py split_by_lightmap). An edge is split the same for the two
triangles on it, so a wall's foot too can have fewer vertices there. A slope
that goes on over the plane takes the mist at the vertices that it shares with
the floor.

Not for the other maps with a mist (MAPS). Battle Creek's lies in low tunnels:
Halo shows the floor at the player's feet without it, and only the far end in
it. Damnation's and Gephyrophobia's fill a deep pit, whose walls stand in it.
"""

import math
import struct

from .bitmaps import bitmap_images, decode

# the maps whose mist is in their level
MAPS = ("chillout",)
DENSITY_MAP = "rasterizer\\planar fog density"
# a fog tag's flag: the plane is a water's surface (Death Island's sea)
ATMOSPHERE_DOMINANT = 1
# how far over the plane a triangle in the mist may end (world units)
RISE = 0.15


def steep(triangle):
    """a wall: 60 degrees and more"""
    a, b, c = (v[0] for v in triangle)
    p, q = ([y - x for x, y in zip(a, d)] for d in (b, c))
    normal = p[1] * q[2] - p[2] * q[1], p[2] * q[0] - p[0] * q[2], p[0] * q[1] - p[1] * q[0]
    return abs(normal[2]) < 0.5 * math.hypot(*normal)


class Mist:
    """a level plane (its height), and what lies under it"""

    def __init__(self, height, colour, density, depth, curve):
        self.height, self.colour, self.density, self.depth, self.curve = height, colour, density, depth, curve

    def share(self, z):
        """the mist's share of what is seen at a height, from the mist's
        distance on"""
        at = min(1.0, max(0.0, (self.height - z) / self.depth)) * len(self.curve) - 0.5
        if at <= 0:
            return self.density * self.curve[0] * max(0.0, 2 * at + 1)
        low = min(int(at), len(self.curve) - 1)
        high = min(low + 1, len(self.curve) - 1)
        return self.density * (self.curve[low] + (self.curve[high] - self.curve[low]) * (at - low))

    def holds(self, triangle):
        """whether a triangle (its three vertices) is ground in the mist"""
        heights = [v[0][2] for v in triangle]
        return min(heights) < self.height and max(heights) <= self.height + RISE and not steep(triangle)


def read(xmap, defs):
    """the Mist of a map's structure, or None (no map: a test's own level; not
    one of MAPS; not one level plane; a water's)"""
    if xmap is None or xmap.name not in MAPS:
        return None

    def fields(name):
        return {f.name: offset for offset, f in defs.fields(name)}

    def value(address, form):
        return struct.unpack("<" + form, xmap.read(address, struct.calcsize("<" + form)))

    structure = fields("ScenarioStructureBSP")
    base = xmap.bsps[0][0].address
    count, planes = value(base + structure["fog planes"], "iI")
    fogs, palette = value(base + structure["fog palette"], "iI")
    if count != 1 or fogs != 1:
        return None
    x, y, z, height = value(planes + fields("ScenarioStructureBSPFogPlane")["plane"], "4f")
    fog = xmap.tag(value(palette + fields("ScenarioStructureBSPFogPalette")["fog"] + 12, "I")[0])
    density_map = next((t for t in xmap.tags if t is not None and t.name == DENSITY_MAP), None)
    if fog is None or density_map is None or z < 0.999:
        return None
    f = fields("Fog")
    if value(fog.address + f["flags"], "I")[0] & ATMOSPHERE_DOMINANT:
        return None
    image = decode(xmap, bitmap_images(xmap, density_map, defs)[0], 1 << 16).convert("RGBA")
    # (by depth in the texture's last row: seen from the mist's distance on)
    curve = [image.getpixel((i, image.height - 1))[3] / 255.0 for i in range(image.width)]
    return Mist(height, value(fog.address + f["color"], "3f"),
                value(fog.address + f["maximum density"], "f")[0] or 1.0,
                value(fog.address + f["opaque depth"], "f")[0], curve)


def bake(builder, surface_info, mist):
    """the mist's share in the light on the vertices of the triangles that lie in
    it (level.py build's lists of (material, three vertices), by surface); how
    many triangles"""
    shaders = {material: datum for datum, material in builder.material_by_shader.items()}
    looks = {}

    def look(material):
        """what a material makes of a light of 1, on average: here (its texture,
        doubled), and in Halo (its base map with its detail maps)"""
        texture, flags = builder.materials[material]
        tag = builder.map.tag(shaders[material]) if material in shaders else None
        if texture < 0 or builder.material_terrain[material] or tag is None or tag.group_name != "senv":
            return None
        here = [c * t for c, t in zip(builder.textures[texture].colour, builder.material_tint[material])]
        base = [c / builder.texture_brightness for c in here]
        return here, builder.detailed(tag, base)

    def veiled(material, v):
        here, halo = looks[material]
        share = mist.share(v[0][2])
        light = tuple(((1 - share) * l * h + share * m) / max(c, 1e-3)
                      for l, h, m, c in zip(v[3], halo, mist.colour, here))
        return v[:3] + (light,) + v[4:]

    lit = {}
    count = 0
    for triangles in surface_info:
        for material, *corners in triangles or ():
            if not mist.holds(corners):
                continue
            if material not in looks:
                looks[material] = look(material)
            if looks[material]:
                count += 1
                for v in corners:
                    if v[0][2] < mist.height and (material, id(v)) not in lit:
                        lit[material, id(v)] = veiled(material, v)
    for triangles in surface_info:
        for i, t in enumerate(triangles or ()):
            if any((t[0], id(v)) in lit for v in t[1:]) and not steep(t[1:]):
                triangles[i] = t[:1] + tuple(lit.get((t[0], id(v)), v) for v in t[1:])
    return count
