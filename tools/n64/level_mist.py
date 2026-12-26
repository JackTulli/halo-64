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

Gephyrophobia's fills a deep pit, whose walls stand in it. It has a form of its
own there (pit).

Not for Battle Creek or Damnation. Battle Creek's lies in low tunnels: Halo
shows the floor at the player's feet without it, and only the far end in it.
Damnation's fills the bottom of a deep shaft.
"""

import math
import struct

from .bitmaps import bitmap_images, decode

# (level.py's: that module imports this one)
MATERIAL_MIST = 8 | 128

# the maps whose floor has the mist in its light (bake), and those with a pit
# full of it (pit)
MAPS = ("chillout",)
PITS = ("gephyrophobia",)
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
    the number of triangles that show it"""
    if mist.fills_pit:
        return pit(builder, clusters, surface_info, mist)
    return bake(builder, surface_info, mist)


def bake(builder, surface_info, mist):
    """the mist's share in the light on the vertices of the triangles that lie in
    it (level.py build's lists of (material, three vertices), by surface); how
    many triangles"""
    shaders = {material: datum for datum, material in builder.material_by_shader.items()}
    looks = {}

    def look(material):
        """what a material makes of a light of 1, on average: here (its texture,
        doubled as far as the map has it: level.py DETAIL_LIGHT), and in Halo
        (its base map with its detail maps)"""
        texture, flags = builder.materials[material]
        tag = builder.map.tag(shaders[material]) if material in shaders else None
        if texture < 0 or builder.material_terrain[material] or tag is None or tag.group_name != "senv":
            return None
        here = [c * t for c, t in zip(builder.textures[texture].colour, builder.material_tint[material])]
        doubling = builder.shader_doubling.get(shaders[material]) or [builder.texture_brightness] * 3
        base = [c / max(d, 1e-3) for c, d in zip(here, doubling)]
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

    def along(v, u):
        k = (height - v[0][2]) / (u[0][2] - v[0][2])
        mixed = [tuple(a + (b - a) * k for a, b in zip(v[i], u[i])) for i in (0, 2, 3)]
        page = v[4]
        if page is not None and u[4] is not None and u[4][0] is page[0]:
            page = (page[0],) + tuple(a + (b - a) * k for a, b in zip(page[1:], u[4][1:]))
        return (mixed[0][:2] + (height,), v[1], mixed[1], mixed[2], page)

    def steepness(v, u):
        return (u[0][2] - v[0][2]) / (math.dist(u[0][:2], v[0][:2]) + 1e-3)

    raised = {}

    def up(v, triangle):
        if v[0][2] >= height:
            return v
        if id(v) not in raised:
            best = max(edges[corner(v)], key=lambda u: steepness(v, u))
            # (its texture and light too, where the edge is this vertex's own)
            own = next((u for u in triangle if corner(u) == corner(best)), None)
            moved = along(v, own or best)
            raised[id(v)] = moved if own else moved[:2] + v[2:]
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
