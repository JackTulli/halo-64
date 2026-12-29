"""A map's ground mist, baked into its level.

Halo has a second fog beside the one of distance: a plane with a layer of mist
under it (the structure's fog planes, each with a fog tag). Over Chill Out's
lower floor it is a pale blue. What lies under the plane has a share of the
mist's colour: the tag's density x f(depth under the plane / the tag's depth) x
f(distance from the eye / the tag's distance), f the curve in the map's own
texture (rasterizer\\planar fog density: 0 at 0, 1/2 near 1/2, 1 at 1).

The N64 draws no second fog. But most of Chill Out's floor is seen from further
than the mist's distance (two units), and from there on the share depends on the
place alone. So the mist is a part of the level's own drawing, over the same
pixels (lay): the floor has a material of its own, whose second texture is the
mist's share, a soft pattern. The renderer lets it drift, and moves it with the
eye as if it lay a little over the floor (n64_render.c MATERIAL_MISTY). Halo's
mist has the same share everywhere and stands still: drawn so in the floor, it
looked like paint.

What stands in the mist loses its foot in it: a triangle that goes through the
mist's top is cut there, and the renderer blends what is under it toward the
mist's colour by the height, as it blends the distance's fog (cut). The cut
costs triangles and batches; the lighter level of 3-4 player games has the
floor alone, and there a slope has the mist in its vertices' light, up to RISE
over the plane (bake).

Light and shadow are weaker under the mist, and the floor needs fewer triangles
to show them (level.py split_by_lightmap). An edge is split the same for the two
triangles on it, so a wall's foot too can have fewer vertices there. A slope
that goes on over the plane takes the mist at the vertices that it shares with
the floor.

Gephyrophobia's fills a deep pit, whose walls stand in it. It has a form of its
own there (pit).

Not for Battle Creek or Damnation. Battle Creek's lies in low tunnels: Halo
shows the floor at the player's feet without it, and only the far end in it.
Damnation's fills the bottom of a deep shaft.
"""

import math
import random
import struct

from PIL import Image

from . import dither
from .bitmaps import bitmap_images, decode

# (level.py's: that module imports this one)
MATERIAL_MIST = 8 | 128
MATERIAL_SLIDE = 16384
# what the mist lies on: MATERIAL_FALLS on an opaque material. With
# MATERIAL_SLIDE it is the floor
MATERIAL_MISTY = 8192
# not ground, or drawn over it: glass, water, a teleporter's field, an overlay
BLENDED = 4 | 1024 | 2048 | 512

# the maps whose floor has the mist on it (lay, bake), and those with a pit
# full of it (pit)
MAPS = ("chillout",)
PITS = ("gephyrophobia",)
DENSITY_MAP = "rasterizer\\planar fog density"
# a fog tag's flag: the plane is a water's surface (Death Island's sea)
ATMOSPHERE_DOMINANT = 1
# how far over the plane a triangle in the mist may end (world units)
RISE = 0.15

# the floor's own texture as the renderer needs it: a grey of GRAIN texels a
# side (half of the texture memory), as large on the floor as Halo's
GRAIN = 64
# the pattern of the mist's share: its texels, and how many of the grain's go
# into one of them
PATTERN, PATTERN_STEP = (32, 64), 8
# the floor's coordinates are written 2^FINER times finer than the grain's
# texels: the RDP's level of detail goes by them, and by that the pattern
# begins (n64_render.c record_mist_floor)
FINER = 1
# the share far from the eye: its mean, and how far the pattern goes from it.
# Halo's is 0.43 everywhere; a stronger pattern has dark holes in which a
# plasma grenade is hard to see, a mean below this one too
SHARE_MEAN, SHARE_SWING = 0.47, 0.20
# how high the mist reaches up a wall, as a share of the plane's height, in a
# straight line from the floor's share to none: Halo's curve is within 0.05 of
# it. On the grid of the level's vertices (GRID)
TOP, GRID = 0.71, 64


def steep(triangle):
    """a wall: 60 degrees and more"""
    a, b, c = (v[0] for v in triangle)
    p, q = ([y - x for x, y in zip(a, d)] for d in (b, c))
    normal = p[1] * q[2] - p[2] * q[1], p[2] * q[0] - p[0] * q[2], p[0] * q[1] - p[1] * q[0]
    return abs(normal[2]) < 0.5 * math.hypot(*normal)


class Mist:
    """a level plane (its height), and what lies under it"""

    def __init__(self, height, colour, density, depth, curve, fills_pit=False):
        self.height, self.colour, self.density, self.depth, self.curve = height, colour, density, depth, curve
        self.fills_pit = fills_pit

    def share(self, z):
        """the mist's share of what is seen at a height, from the mist's
        distance on"""
        at = min(1.0, max(0.0, (self.height - z) / self.depth)) * len(self.curve) - 0.5
        if at <= 0:
            return self.density * self.curve[0] * max(0.0, 2 * at + 1)
        low = min(int(at), len(self.curve) - 1)
        high = min(low + 1, len(self.curve) - 1)
        return self.density * (self.curve[low] + (self.curve[high] - self.curve[low]) * (at - low))

    def top(self):
        """where the mist ends on a wall (cut)"""
        return round(self.height * TOP * GRID) / GRID

    def foot(self, z, floor=0.0):
        """the mist's share on a wall at a height, over the floor's height"""
        return self.share(floor) * min(1.0, max(0.0, (self.top() - z) / (self.top() - floor)))

    def holds(self, triangle):
        """whether a triangle (its three vertices) is ground in the mist"""
        heights = [v[0][2] for v in triangle]
        return min(heights) < self.height and max(heights) <= self.height + RISE and not steep(triangle)


def read(xmap, defs):
    """the Mist of a map's structure, or None (no map: a test's own level; not
    one of MAPS or PITS; not one level plane; a water's)"""
    if xmap is None or xmap.name not in MAPS + PITS:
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
                value(fog.address + f["opaque depth"], "f")[0], curve, xmap.name in PITS)


def add(builder, clusters, surface_info, mist):
    """a map's mist put into its level (level.py build's clusters and surfaces);
    the number of triangles that show it. (Chill Out's floor and walls get theirs
    later, from lay)"""
    if mist.fills_pit:
        return pit(builder, clusters, surface_info, mist)
    # (a slope in the mist: in its light where nothing is cut)
    return 0 if builder.mist_on_walls else bake(builder, surface_info, mist)


class Looks(dict):
    """what a material makes of a light of 1, on average: here (its texture,
    doubled as far as the map has it: level.py DETAIL_LIGHT), and in Halo (its
    base map with its detail maps); None for what has no such texture"""

    def __init__(self, builder):
        super().__init__()
        self.builder = builder
        self.shaders = {material: datum for datum, material in builder.material_by_shader.items()}

    def __missing__(self, material):
        self[material] = self.look(material)
        return self[material]

    def look(self, material):
        builder, shaders = self.builder, self.shaders
        texture, _ = builder.materials[material]
        tag = builder.map.tag(shaders[material]) if material in shaders else None
        if texture < 0 or builder.material_terrain[material] or tag is None or tag.group_name != "senv":
            return None
        here = [c * t for c, t in zip(builder.textures[texture].colour, builder.material_tint[material])]
        doubling = builder.shader_doubling.get(shaders[material]) or [builder.texture_brightness] * 3
        base = [c / max(d, 1e-3) for c, d in zip(here, doubling)]
        return here, builder.detailed(tag, base)


def bake(builder, surface_info, mist):
    """the mist's share in the light on the vertices of the triangles that lie in
    it (level.py build's lists of (material, three vertices), by surface); how
    many triangles"""
    looks = Looks(builder)

    def veiled(material, v):
        here, halo = looks[material]
        share = mist.share(v[0][2])
        light = tuple(((1 - share) * l * h + share * m) / max(c, 1e-3)
                      for l, h, m, c in zip(v[3], halo, mist.colour, here))
        return v[:3] + (light,) + v[4:]

    lit = {}
    count = 0
    # (the level floor has the mist from lay: its own light stays)
    floor = floor_height(surface_info, mist)
    for triangles in surface_info:
        for material, *corners in triangles or ():
            if mist.holds(corners) and looks[material]:
                count += not level_at(corners, floor)
                for v in corners:
                    if v[0][2] < mist.height and (material, id(v)) not in lit:
                        lit[material, id(v)] = veiled(material, v)
    for triangles in surface_info:
        for i, t in enumerate(triangles or ()):
            if any((t[0], id(v)) in lit for v in t[1:]) and not steep(t[1:]) and not (
                    looks[t[0]] and level_at(t[1:], floor)):
                triangles[i] = t[:1] + tuple(lit.get((t[0], id(v)), v) for v in t[1:])
    return count


# ---------- the floor in the mist, and the feet of what stands in it

def area(triangle):
    """twice a triangle's area, seen from above"""
    a, b, c = (v[0] for v in triangle)
    return abs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]))


def level_at(triangle, height):
    return height is not None and all(abs(v[0][2] - height) < 0.5 / GRID for v in triangle)


def floor_height(surface_info, mist):
    """the height at which most of the level ground under the plane lies, or
    None"""
    ground = {}
    for triangles in surface_info:
        for _, *corners in triangles or ():
            height = round(corners[0][0][2] * GRID) / GRID
            if height < mist.height and level_at(corners, height):
                ground[height] = ground.get(height, 0.0) + area(corners)
    return max(ground, key=ground.get) if ground else None


def grain(builder, shader):
    """a floor's own texture for lay: Halo's base map in GRAIN x GRAIN greys,
    stretched to the full range (level.py grey_texture), and their mean"""
    fields = builder.fields("ShaderEnvironment")
    base = struct.unpack("<I", builder.map.read(shader.address + fields["base map"] + 12, 4))[0]
    image = decode(builder.map, bitmap_images(builder.map, builder.map.tag(base), builder.defs)[0], 256)
    grey = image.convert("L").resize((GRAIN, GRAIN), Image.LANCZOS)
    grey = dither.grey_steps(grey, max(grey.getdata()) or 1, 15)
    return grey, sum(grey.getdata()) / GRAIN ** 2 / 255.0


def sprite(builder, image, form):
    """a picture as one of the level's textures; its number"""
    from .level import Texture  # (that module imports this one)

    folder = builder.out_dir / "tex" / f".{builder.map_name}"
    folder.mkdir(parents=True, exist_ok=True)
    png = folder / f"mist{len(builder.textures)}.png"
    image.save(png)
    grey = sum(image.getdata()) / (image.width * image.height) / 255.0
    builder.textures.append(Texture(builder.make_sprite(png, form), image.width, image.height, (grey,) * 3))
    return len(builder.textures) - 1


def pattern():
    """the mist's share on the floor, a texture that repeats: soft banks, a
    sum of waves (the longest the strongest) about SHARE_MEAN"""
    width, height = PATTERN
    chance = random.Random(11)
    waves = []
    for across in range(-4, 5):
        for down in range(-7, 8):
            # (its waves in the width of a pattern)
            size = math.hypot(across, down * width / height)
            if 0 < size <= 3.6:
                waves.append((2 * math.pi * across / width, 2 * math.pi * down / height,
                              2 * math.pi * chance.random(),
                              math.sqrt(-2 * math.log(1 - chance.random())) / size ** 1.15))
    sums = [sum(a * math.cos(x * i + y * j + phase) for i, j, phase, a in waves)
            for y in range(height) for x in range(width)]
    spread = math.sqrt(sum(s * s for s in sums) / len(sums)) * 2.1
    sums = [max(-1.0, min(1.0, s / spread)) for s in sums]
    middle = sum(sums) / len(sums)
    image = Image.new("L", PATTERN)
    image.putdata([round(255 * (SHARE_MEAN + SHARE_SWING * (s - middle))) for s in sums])
    return image


def lay(builder, clusters, surface_info, mist):
    """the mist on its floor, as a material of its own, and (builder.
    mist_on_walls) on the feet of what stands in it; how many triangles"""
    looks = Looks(builder)
    floor = floor_height(surface_info, mist)
    ground = {}
    for triangles in surface_info:
        for material, *corners in triangles or ():
            if level_at(corners, floor) and looks[material]:
                ground[material] = ground.get(material, 0.0) + area(corners)
    if not ground:
        return 0
    # the floor's textures, one after the other: the grain and the pattern
    # (n64_render.c record_mist_floor)
    main = max(ground, key=ground.get)
    grey, mean = grain(builder, builder.map.tag(looks.shaders[main]))
    texture = sprite(builder, grey, "I4")
    sprite(builder, pattern(), "I8")
    misty = builder.add_material(texture, MATERIAL_MISTY | MATERIAL_SLIDE)
    # (coordinates in repeats of the pattern, so that a batch's, whole repeats
    # off, are right for it too; the grain as large as Halo's on the floor)
    size = tuple(side * PATTERN_STEP for side in PATTERN)
    builder.material_size[misty] = tuple(side << FINER for side in size)
    repeats = texture_repeats(surface_info, main, floor)
    across, down = (GRAIN * repeats / side for side in size)
    moved = {}

    def on_floor(material, v):
        if (material, id(v)) not in moved:
            light = tuple(l * c / mean for l, c in zip(v[3], looks[material][1]))
            moved[material, id(v)] = v[:2] + ((v[0][0] * across, -v[0][1] * down), light) + v[4:]
        return moved[material, id(v)]

    count = 0
    for triangles in surface_info:
        for i, (material, *corners) in enumerate(triangles or ()):
            if material in ground and level_at(corners, floor):
                triangles[i] = (misty,) + tuple(on_floor(material, v) for v in corners)
                count += 1
    builder.mist_floor = floor
    if builder.mist_on_walls:
        count += cut(builder, clusters, surface_info, mist.top())
    return count


def texture_repeats(surface_info, material, height):
    """how often a material's texture repeats in a world unit of a floor"""
    on_map = on_texture = 0.0
    for triangles in surface_info:
        for m, *corners in triangles or ():
            if m == material and level_at(corners, height):
                on_map += area(corners)
                on_texture += area([(v[2],) for v in corners])
    return math.sqrt(on_texture / on_map)


def cut(builder, clusters, surface_info, top):
    """every opaque triangle that goes through a height cut there, what is
    under it given to a misty copy of its material (level.py write puts the
    share in its vertices' alpha: Mist.foot); how many are under it"""
    feet = {}

    def foot(material):
        if material not in feet:
            texture, flags = builder.materials[material]
            feet[material] = builder.add_material(texture, flags | MATERIAL_MISTY, builder.material_shade[material],
                                                  builder.material_terrain[material],
                                                  builder.material_uv_scale[material], builder.material_tint[material])
        return feet[material]

    count = 0
    for listed, _ in clusters:
        crossing = {}
        for i in listed:
            kept = []
            for t in surface_info[i] or ():
                sides = [side_of(v, top) for v in t[1:]]
                lowest = min(steps_over(v, top) for v in t[1:])
                flags = builder.materials[t[0]][1]
                if (lowest >= 0 or min(sides) == 0 < max(sides) or t[0] in builder.overlay_of or
                        flags & (BLENDED | MATERIAL_MISTY | MATERIAL_SLIDE)):
                    kept.append(t)
                elif max(sides) <= 0:
                    kept.append((foot(t[0]),) + t[1:])
                    count += 1
                else:
                    crossing.setdefault(t[0], []).append((i, t[1:]))
            surface_info[i] = kept
        for material, triangles in crossing.items():
            under, over = Cut(triangles, top).halves()
            count += len(under)
            for part, m in ((under, foot(material)), (over, material)):
                for i, corners in part:
                    surface_info[i].append((m,) + corners)
    return count


def steps_over(v, height):
    """how far a corner is over a height, in steps of the file's grid"""
    return round(v[0][2] * GRID) - round(height * GRID)


def side_of(v, height):
    """where a corner is: 1 over a height, -1 under it, 0 on it. One step of the
    file beside the height is on it too, for each triangle that has the corner:
    neighbours keep the edge that they share, and nothing shows through between
    them. (Where one of them was cut a hair from a corner and the other one was
    not, a line of the background stood on a ramp.)"""
    steps = steps_over(v, height)
    return (steps > 1) - (steps < -1)


class Cut:
    """a cluster's triangles of one material that go through a height, cut
    there. Neighbours in one plane are cut as one polygon, without the points
    of the cut between them, where their light and texture stay as they are: a
    wall of two triangles keeps two over the cut, not three"""

    # how far the light (of 1) and the texture (repeats) may go from what they
    # were in a polygon's new triangles; how even two planes are
    LIGHT, TEXTURE, EVEN = 0.06, 0.004, 0.9998
    # places in a triangle where both are looked at
    PLACES = ((0.6, 0.2, 0.2), (0.2, 0.6, 0.2), (0.2, 0.2, 0.6), (1 / 3, 1 / 3, 1 / 3),
              (0.48, 0.48, 0.04), (0.04, 0.48, 0.48), (0.48, 0.04, 0.48))

    def __init__(self, triangles, top):
        """triangles: (surface, three vertices)"""
        self.top = top
        # (vertices that are the same in the file are one here)
        same = {}

        def one(v):
            key = (tuple(round(c * GRID) for c in v[0]), tuple(round(c, 4) for c in v[2]),
                   tuple(round(c * 100) for c in v[3]))
            return same.setdefault(key, v)

        self.surfaces = [i for i, _ in triangles]
        self.triangles = [tuple(one(v) for v in corners) for _, corners in triangles]
        self.normals = [normal([place(v) for v in t]) for t in self.triangles]
        self.points = {}

    def crossed(self, triangle):
        """the edges that go through the height, each from its low end"""
        edges = []
        for a, b in zip(triangle, triangle[1:] + triangle[:1]):
            if side_of(a, self.top) * side_of(b, self.top) < 0:
                edges.append((a, b) if a[0][2] < b[0][2] else (b, a))
        return edges

    def point(self, edge, triangle):
        """the cut's point on an edge, on the file's grid, from the ends' places
        there: the same for each triangle on that edge; its texture place and
        light are the triangle's there"""
        low, high = edge
        key = id(low), id(high)
        if key not in self.points:
            foot, head = place(low), place(high)
            k = (self.top - foot[2]) / (head[2] - foot[2])
            x, y = (round((a + (b - a) * k) * GRID) / GRID for a, b in zip(foot[:2], head[:2]))
            uv, light = values(triangle, (x, y, self.top))
            nearer = low if k < 0.5 else high
            self.points[key] = ((x, y, self.top), nearer[1], uv, tuple(max(0.0, c) for c in light), nearer[4])
        return self.points[key]

    def halves(self):
        """(under, over) the height: lists of (surface, three vertices)"""
        under, over = [], []
        for chain, edges in self.chains():
            first = 0
            while first < len(chain):
                # (the most of the chain that can be one polygon)
                for last in range(len(chain), first, -1):
                    halves = self.polygon(chain[first:last], edges[first:last + 1])
                    if halves:
                        break
                for part, triangles in zip((under, over), halves):
                    part += [(self.surfaces[chain[first]], t) for t in triangles]
                first = last
        return under, over

    def chains(self):
        """the triangles in rows along the cut, each with the crossed edges at
        their ends and between them"""
        crossed = [self.crossed(t) for t in self.triangles]
        sharing = {}
        for i, edges in enumerate(crossed):
            for low, high in edges if len(edges) == 2 else ():
                sharing.setdefault((id(low), id(high)), []).append(i)

        def beside(i, edge):
            pair = sharing.get((id(edge[0]), id(edge[1])), ())
            if len(pair) == 2 and sum(a * b for a, b in zip(*(self.normals[k] for k in pair))) > self.EVEN:
                return pair[0] if pair[1] == i else pair[1]
            return None

        done = set()
        # (from the rows' ends first)
        for i in sorted(range(len(self.triangles)), key=lambda i: sum(beside(i, e) is not None for e in crossed[i])):
            if i in done:
                continue
            done.add(i)
            if len(crossed[i]) < 2:
                yield [i], crossed[i]
                continue
            chain, (back, ahead) = [i], sorted(crossed[i], key=lambda e: beside(i, e) is not None)
            edges = [back, ahead]
            while True:
                k = beside(chain[-1], edges[-1])
                if k is None or k in done:
                    break
                done.add(k)
                chain.append(k)
                edges.append(next(e for e in crossed[k] if (id(e[0]), id(e[1])) != (id(edges[-1][0]), id(edges[-1][1]))))
            yield chain, edges

    def polygon(self, chain, edges):
        """a row's triangles under and over the cut, or None where that is not
        what they were"""
        triangles = [self.triangles[i] for i in chain]
        if len(chain) == 1:
            return [self.side(triangles[0], sign) for sign in (-1, 1)]
        facing = self.normals[chain[0]]
        ends = [self.point(edges[0], triangles[0]), self.point(edges[-1], triangles[-1])]
        halves = []
        for side in (0, 1):
            line = [ends[0]]
            for edge in edges:
                if edge[side] is not line[-1]:
                    line.append(edge[side])
            line.append(ends[1])
            made = ears(line, facing) or ears(line[::-1], facing)
            if not made:
                return None
            halves.append(made)
        for t in triangles:
            for weights in self.PLACES:
                at = [sum(k * v[0][c] for k, v in zip(weights, t)) for c in range(3)]
                uv, light = values(t, at)
                uv2, light2 = values(inside(halves[at[2] > self.top], at, facing), at)
                if (any(abs(a - b) > self.LIGHT for a, b in zip(light, light2)) or
                        any(abs(a - b) > self.TEXTURE for a, b in zip(uv, uv2))):
                    return None
        return halves

    def side(self, triangle, sign):
        """one triangle's part over (1) or under (-1) the height"""
        line = []
        for a, b in zip(triangle, triangle[1:] + triangle[:1]):
            if side_of(a, self.top) * sign >= 0:
                line.append(a)
            if side_of(a, self.top) * side_of(b, self.top) < 0:
                line.append(self.point((a, b) if a[0][2] < b[0][2] else (b, a), triangle))
        return [(line[0], line[k], line[k + 1]) for k in range(1, len(line) - 1)]


def place(v):
    """a vertex's place as the file has it"""
    return tuple(round(c * GRID) / GRID for c in v[0])


def normal(points):
    a, b, c = points
    p, q = ([y - x for x, y in zip(a, d)] for d in (b, c))
    n = p[1] * q[2] - p[2] * q[1], p[2] * q[0] - p[0] * q[2], p[0] * q[1] - p[1] * q[0]
    size = math.hypot(*n) or 1.0
    return tuple(c / size for c in n)


def flat(facing):
    """the two axes a plane is seen along best, and whether that is from
    behind"""
    away = max(range(3), key=lambda k: abs(facing[k]))
    return ((1, 2), (2, 0), (0, 1))[away], facing[away] < 0


def weights(triangle, at, facing):
    """a place's shares of a triangle's corners"""
    (i, j), _ = flat(facing)
    (x0, y0), (x1, y1), (x2, y2) = ((p[i], p[j]) for p in map(place, triangle))
    size = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    if not size:
        return (-math.inf, 0.0, 0.0)
    u = ((at[i] - x0) * (y2 - y0) - (x2 - x0) * (at[j] - y0)) / size
    w = ((x1 - x0) * (at[j] - y0) - (at[i] - x0) * (y1 - y0)) / size
    return 1 - u - w, u, w


def values(triangle, at):
    """a triangle's texture place and light at a place in its plane"""
    shares = weights(triangle, at, normal([place(v) for v in triangle]))
    if shares[0] == -math.inf:
        shares = (1.0, 0.0, 0.0)
    return tuple(tuple(sum(k * v[n][c] for k, v in zip(shares, triangle)) for c in range(len(triangle[0][n])))
                 for n in (2, 3))


def inside(triangles, at, facing):
    """of a polygon's triangles, the one that a place is in"""
    return max(triangles, key=lambda t: min(weights(t, at, facing)))


def ears(line, facing):
    """a polygon's triangles, the best shaped ear cut off first; None if it is
    seen from behind or crosses itself"""
    (i, j), behind = flat(facing)
    points = [(p[i], -p[j] if behind else p[j]) for p in map(place, line)]
    left = list(range(len(line)))
    triangles = []

    def size(a, b, c):
        (ax, ay), (bx, by), (cx, cy) = points[a], points[b], points[c]
        return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)

    while len(left) > 2:
        best = None
        for k, b in enumerate(left):
            a, c = left[k - 1], left[(k + 1) % len(left)]
            doubled = size(a, b, c)
            if doubled <= 0 or any(size(a, b, p) >= 0 and size(b, c, p) >= 0 and size(c, a, p) >= 0
                                   for p in left if p not in (a, b, c)):
                continue
            shape = doubled / max(math.dist(points[p], points[q]) for p, q in ((a, b), (b, c), (c, a))) ** 2
            if best is None or shape > best[0]:
                best = shape, k, (a, b, c)
        if best is None:
            return None
        triangles.append(tuple(line[p] for p in best[2]))
        del left[best[1]]
    return triangles


# ---------- a pit full of mist

# the corners of a pit's outline, and of a pier's in it (with the floor's middle
# at most level.py's MAXIMUM_BATCH_VERTICES: one batch)
RING, PIER = 26, 5
# the shares of its depth between which the mist thickens, near enough in a
# straight line: above the first the level itself stands (a few hundredths of
# mist), at the last the mist is as good as whole
FIRST, LAST = 0.15, 0.87
# how far above the level's end a pier begins, inside the outline of the
# level's own (world units; a picture point is 0.24 at 55 units): where the two
# only met, points of bright mist showed between them. The level draws over it.
# At the recess in each long side of the level's pier it stands in front of the
# recessed faces, by 0.39 units at most: without depth, it hides nothing there
JOIN = 0.3


def corner(v):
    return tuple(round(c, 2) for c in v[0])


def shown(builder, material, v):
    """the colour of a level's surface at a vertex, on average"""
    terrain = builder.material_terrain[material]
    texture = builder.materials[material][0]
    if terrain:
        own = terrain.tinted(terrain.sampler.sample(v[2]))
    elif texture >= 0:
        own = [c * t for c, t in zip(builder.textures[texture].colour, builder.material_tint[material])]
    else:
        own = (1.0, 1.0, 1.0)
    return tuple(min(1.0, c * l) for c, l in zip(own, v[3]))


def empty(builder, surface_info, height):
    """a level without what is under a height: triangles wholly under it left
    out, the others' lower corners moved up to it along their steepest edge (no
    triangle more). Returns the lines they cross it in (two points, the
    colour there), and the surfaces that lost something"""
    edges = {}
    for triangles in surface_info:
        for t in triangles or ():
            for v in t[1:]:
                if v[0][2] < height:
                    edges.setdefault(corner(v), []).extend(u for u in t[1:] if u[0][2] > height)

    def share(v, u):
        return (height - v[0][2]) / (u[0][2] - v[0][2])

    def along(v, u):
        k = share(v, u)
        mixed = [tuple(a + (b - a) * k for a, b in zip(v[i], u[i])) for i in (0, 2, 3)]
        page = v[4]
        if page is not None and u[4] is not None and u[4][0] is page[0]:
            page = (page[0],) + tuple(a + (b - a) * k for a, b in zip(page[1:], u[4][1:]))
        return (mixed[0][:2] + (height,), v[1], mixed[1], mixed[2], page)

    def steepness(v, u):
        return (u[0][2] - v[0][2]) / (math.dist(u[0][:2], v[0][:2]) + 1e-3)

    raised, directions = {}, builder.directions

    def up(v, triangle):
        if v[0][2] >= height:
            return v
        if id(v) not in raised:
            best = max(edges[corner(v)], key=lambda u: steepness(v, u))
            # (its texture and light too, where the edge is this vertex's own)
            own = next((u for u in triangle if corner(u) == corner(best)), None)
            moved = along(v, own or best)
            raised[id(v)] = moved if own else moved[:2] + v[2:]
            # (and its light's direction: level_light.py)
            here, there = (directions.get(id(e)) for e in (v, own or v))
            if here and there:
                k = share(v, own) if own else 0.0
                here = tuple(a + (b - a) * k for a, b in zip(here, there))
            directions[id(raised[id(v)])] = here
        return raised[id(v)]

    crossings, touched = [], set()
    for i, triangles in enumerate(surface_info):
        if not triangles or min(v[0][2] for t in triangles for v in t[1:]) >= height:
            continue
        touched.add(i)
        kept = []
        for t in triangles:
            low = [v for v in t[1:] if v[0][2] < height]
            if max(v[0][2] for v in t[1:]) <= height + 0.02:
                continue
            if low:
                high = [v for v in t[1:] if v[0][2] >= height]
                ends = {m[0][:2]: m for m in (along(v, u) for v in low for u in high if u[0][2] > v[0][2])}
                if len(ends) == 2:
                    crossings.append((*ends, shown(builder, t[0], next(iter(ends.values())))))
            kept.append(t[:1] + tuple(up(v, t[1:]) for v in t[1:]))
        surface_info[i] = kept
    return crossings, touched


def outlines(segments):
    """the lines joined at their ends: lists of them, the longest first"""
    parent = {}

    def root(p):
        p = tuple(round(c, 1) for c in p)
        while parent.setdefault(p, p) != p:
            p = parent[p]
        return p

    for a, b, _ in segments:
        parent[root(a)] = root(b)
    groups = {}
    for s in segments:
        groups.setdefault(root(s[0]), []).append(s)
    return sorted(groups.values(), key=lambda g: -sum(math.dist(a, b) for a, b, _ in g))


def thinned(points, count):
    """a closed line with the corners left out that change it least"""
    points = list(points)

    def loss(i):
        a, p, b = points[i - 1], points[i], points[(i + 1) % len(points)]
        return abs((p[0] - a[0]) * (b[1] - a[1]) - (p[1] - a[1]) * (b[0] - a[0]))
    while len(points) > count:
        del points[min(range(len(points)), key=loss)]
    return points


def around(segments, centre, steps=360):
    """a closed line round a centre, counterclockwise: the farthest of the lines
    in each direction"""
    points = []
    for step in range(steps):
        x, y = math.cos(2 * math.pi * step / steps), math.sin(2 * math.pi * step / steps)
        far = 0.0
        for (ax, ay), (bx, by), _ in segments:
            ax, ay, bx, by = ax - centre[0], ay - centre[1], bx - centre[0], by - centre[1]
            across, other = x * ay - y * ax, x * by - y * bx
            if across * other <= 0 and across != other:
                k = across / (across - other)
                far = max(far, x * (ax + (bx - ax) * k) + y * (ay + (by - ay) * k))
        if far:
            points.append((centre[0] + x * far, centre[1] + y * far))
    return points


def pit(builder, clusters, surface_info, mist):
    """a pit full of mist in place of what stands in it: walls that go from the
    level's own colour into the mist's, and a floor where the mist is whole. The
    renderer draws them before the level, plain and without depth (level.py
    MATERIAL_MIST), and the level stands over them: seen from above, nothing of
    it is behind them. The number of their triangles"""
    top, bottom = (mist.height - mist.depth * share for share in (FIRST, LAST))
    crossings, touched = empty(builder, surface_info, top)
    # (level.py write: the level's first)
    material = 0

    def vertex(point, height, colour):
        return ((*point, height), (0.0, 0.0, 1.0), (0.0, 0.0), tuple(colour), None)

    def middle(lines):
        ends = [p for line in lines for p in line[:2]]
        low, high = ([f(p[k] for p in ends) for k in (0, 1)] for f in (min, max))
        return [(a + b) / 2 for a, b in zip(low, high)], math.dist(low, high)

    def wall(outline, lines, over=0.0):
        """round an outline, seen from its left; and its foot"""
        upper = [vertex(p, top + over, min(lines, key=lambda s: math.dist(p, s[0]) + math.dist(p, s[1]))[2])
                 for p in outline]
        lower = [vertex(p, bottom, mist.colour) for p in outline]
        out = []
        for i in range(len(outline)):
            k = (i + 1) % len(outline)
            out += [(material, lower[i], upper[k], lower[k]), (material, lower[i], upper[i], upper[k])]
        return out, lower

    ring, *piers = outlines(crossings)
    centre, _ = middle(ring)
    room, foot = wall(thinned(around(ring, centre), RING), ring)
    floor = vertex(centre, bottom, mist.colour)
    room += [(material, floor, foot[i - 1], foot[i]) for i in range(len(foot))]
    # (after the room: a cluster of their own)
    standing = []
    for pier in piers:
        centre, size = middle(pier)
        if size > mist.depth / 5:
            standing += wall(thinned(around(pier, centre), PIER)[::-1], pier, JOIN)[0]
    owners = sorted({c for listed, owned in clusters for c in owned if touched.intersection(listed)})
    for triangles in (room, standing):
        if triangles:
            clusters.append(([len(surface_info)], owners))
            surface_info.append(triangles)
    return len(room) + len(standing)
