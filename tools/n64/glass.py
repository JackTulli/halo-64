"""The panes of glass of a level: levels/<map>.glass, drawn by
port/n64/src/n64_glass.c over the level, its bodies, items and shots.

Halo draws glass in three passes (rasterizer_xbox_transparent_geometry.c): the
picture behind it x the shader's tint; its reflection cube added, whose
brightness and tint depend on the angle; its dirt map x the lightmap, laid on
by the map's alpha. The N64 has one see-through pass for it. The level's own
converter leaves glass out (level.py dropped_shader), but its collision stays:
the player was stopped by nothing that could be seen.

The maps of LOOKS have the tint and the reflection, which moves with the eye,
and the dirt as its mean. Any other map's glass is thin panes in one colour
(PLAIN).

The reflection. A ray from the eye to the place p of a pane with the normal n
goes on in the direction v - 2 (v . n) n. Over (p - eye) . across and
(p - eye) . up, divided by the eye's distance to the pane's plane, that
direction is the same for every eye: the cube, with its brightness by the
angle, is laid flat once for each way that panes face (TEXELS a side, SPAN to
each side), and the corners' places in that picture are linear on the pane. The
tint's grey part and the dirt's cover are one opacity; the tint's colour, times
what is behind panes on that map on average, and the dirt's own light are the
picture's dark end.

The file, big endian, its distances in the level's vertices' units
(POSITION_SCALE):

    head (32)    4s "H64G"; H each: the version, the panes, the pictures, the
                 owners, the shapes, the pairs of vertices of the panes that a
                 view can see at once; I each: where the pictures, the vertices
                 and the shapes start; the thin panes' colour
    panes        PANE each
    looks        LOOK each, a pane's: only in a file with pictures
    owners       H each: the BSP's clusters that list a pane's surfaces
    pictures     TEXELS x TEXELS of 4 bits each, at a multiple of 16
    vertices     PAIR each: two, as the RSP reads them
    shapes       BB the vertices (even) and the triangles, 3B each triangle,
                 counter-clockwise from the side that it is seen from
    pieces       of the panes that can break (glass_pieces.py); not in a file
                 of a level without, nor in one of before there were any"""

import copy
import math
import struct
from collections import namedtuple

from . import glass_pieces
from .bitmaps import bitmap_images, decode
from .level import POSITION_SCALE, sample_lightmap, unpack_normal

MAGIC, VERSION = b"H64G", 1
HEAD = ">4s6H4I"
# the plane's normal and distance, the middle and radius (thin panes, many in
# one: a normal of 0, a distance of -1: the eye is before it always); the
# breakable surface or -1; the first pair of vertices, the shape, the first
# owner, the owners; the pairs, the picture
PANE = ">3ff3ffh4HBB"
# the picture's two directions on the pane; its dark end; its bright end with
# the opacity
LOOK = ">3f3f4B4B"
# two vertices (T3DVertPacked): the places, white, no texture's place yet
PAIR = ">3hH3hHII4h"
# (n64_glass.c GLASS_TEXELS, GLASS_SPAN)
TEXELS, SPAN = 64, 2.0
# a pane's most vertices (tiny3d holds 70), its triangles; how far thin panes
# reach that are drawn at once
VERTICES, TRIANGLES, TOGETHER = 60, 255, 12.0

LUMA = (0.3, 0.59, 0.11)
# a map whose glass reflects: a thin pane's colour, for one that finds no room;
# what is behind its panes, the picture's mean; what is where only the sky is,
# if that is another colour
Look = namedtuple("Look", "plain behind sky", defaults=(None,))
LOOKS = {"carousel": Look((0.10, 0.157, 0.196), (0.11, 0.20, 0.34), (0.047, 0.038, 0.058)),
         "chillout": Look((0.069, 0.128, 0.314), (0.35, 0.25, 0.32)),
         "prisoner": Look((0.03, 0.17, 0.22), (0.27, 0.24, 0.15))}
PLAIN, PLAIN_ALPHA = (0.06, 0.17, 0.22), 112 / 255.0
# reflecting panes that lean less than this against each other (the cosine)
# share a picture; those of one plane are one pane up to this radius
SAME_WAY, NEAR = 0.985, 3.2
# a picture this near before a wall is no pane (H2 Zanzibar's signs: 0.01)
ON_WALL = 0.03
# a file's most bytes (Derelict's: 23,600): the level that it is drawn in needs
# the heap more (n64_glass.h N64_GLASS_HEAP_FREE)
LARGEST = 64 * 1024


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def minus(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def along(a, b, k):
    return (a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k)


def unit(a):
    length = math.sqrt(dot(a, a)) or 1.0
    return (a[0] / length, a[1] / length, a[2] / length)


def mean(rows):
    rows = list(rows)
    return tuple(sum(r[k] for r in rows) / len(rows) for k in range(len(rows[0])))


def axes(normal, way=None):
    """the directions across and up a pane, seen from its side; way, the
    normal of the picture that it shares: those of the picture, on the pane"""
    up = (0.0, 0.0, 1.0) if abs((way or normal)[2]) < 0.7 else (0.0, 1.0, 0.0)
    across = unit(cross(up, way or normal))
    if way:
        across = unit(along(across, normal, -dot(across, normal)))
    return across, cross(normal, across)


def sphere(points):
    """(the middle of the points' box, the radius about it)"""
    low, high = [min(p[k] for p in points) for k in range(3)], [max(p[k] for p in points) for k in range(3)]
    middle = tuple((a + b) / 2 for a, b in zip(low, high))
    return middle, max(math.sqrt(dot(d, d)) for d in (minus(p, middle) for p in points))


class Shader:
    """a glass shader's tag (sgla), what is drawn of it"""

    def __init__(self, xmap, defs, tag):
        fields = {f.name: o for o, f in defs.fields("ShaderTransparentGlass")}

        def read(field, fmt, more=0):
            return struct.unpack("<" + fmt, xmap.read(tag.address + fields[field] + more, struct.calcsize("<" + fmt)))

        def image(field):
            datum = read(field, "I", 12)[0]
            bitmap = xmap.tag(datum) if datum != 0xFFFFFFFF else None
            found = bitmap_images(xmap, bitmap, defs) if bitmap is not None else []
            return found[0] if found else None

        self.tint = read("background tint color", "3f")
        # (black: a shader without a tint)
        if max(self.tint) <= 0.0:
            self.tint = (1.0, 1.0, 1.0)
        self.straight = read("perpendicular brightness", "f") + read("perpendicular tint color", "3f")
        self.grazing = read("parallel brightness", "f") + read("parallel tint color", "3f")
        self.faces = []
        cube = image("reflection map")
        for face in range(6 if cube is not None else 0):
            part = copy.copy(cube)
            part.size = cube.size // 6
            part.offset = cube.offset + face * part.size
            picture = decode(xmap, part, 1 << 16).convert("RGB")
            self.faces.append((picture.width, list(picture.getdata())))
        dirt = image("diffuse map")
        pixels = list(decode(xmap, dirt, 256).convert("RGBA").getdata()) if dirt is not None else [(0, 0, 0, 0)]
        self.cover = sum(p[3] for p in pixels) / len(pixels) / 255.0
        self.dirt_colour = tuple(sum(p[k] * p[3] for p in pixels) / len(pixels) / 65025.0 for k in range(3))

    def mirrored(self, way):
        """the cube's colour in a direction, 0 to 1"""
        x, y, z = way
        a, b, c = abs(x), abs(y), abs(z)
        if a >= b and a >= c:
            face, s, t, most = (0, -z, -y, a) if x > 0 else (1, z, -y, a)
        elif b >= c:
            face, s, t, most = (2, x, z, b) if y > 0 else (3, x, -z, b)
        else:
            face, s, t, most = (4, x, -y, c) if z > 0 else (5, -x, -y, c)
        size, pixels = self.faces[face]
        column = min(size - 1, max(0, int((s / most * 0.5 + 0.5) * size)))
        row = min(size - 1, max(0, int((t / most * 0.5 + 0.5) * size)))
        return pixels[row * size + column]

    def reflection(self, normal, size=TEXELS, span=SPAN, rays=2):
        """what Halo adds of the cube, laid flat along the normal: rows of
        colours; each texel the mean of rays x rays"""
        if not self.faces:
            return [[(0.0, 0.0, 0.0)] * size for _ in range(size)]
        across, up = axes(normal)
        at = [(k + 0.5) / (size * rays) * 2 * span - span for k in range(size * rays)]
        fine = []
        for b in at:
            row = []
            for a in at:
                v = unit(tuple(across[k] * a - up[k] * b - normal[k] for k in range(3)))
                facing = -dot(v, normal)
                share = facing * facing
                bright, *tint = (p * (1 - share) + s * share for s, p in zip(self.straight, self.grazing))
                c = [q / 255.0 for q in self.mirrored(along(v, normal, 2 * facing))]
                row.append(tuple((q ** 8 * (1 - t) + q * t) * bright for q, t in zip(c, tint)))
            fine.append(row)
        return [[mean(fine[j * rays + v][i * rays + u] for v in range(rays) for u in range(rays)) for i in range(size)]
                for j in range(size)]


class Triangle:
    def __init__(self, shader, breakable, surface, points, normal, light):
        self.shader, self.breakable, self.surface = shader, breakable, surface
        self.points, self.normal, self.light = points, normal, light


def materials(builder, bsp_tag):
    """the level's drawn materials: (the shader's tag, the lightmap's page, the
    material's bytes, its triangles' numbers, its vertices' count and place)"""
    x, defs = builder.map, builder.defs
    bo, lo, mo = (builder.fields("ScenarioStructureBSP" + n) for n in ("", "Lightmap", "Material"))
    sizes = [defs.size("ScenarioStructureBSP" + n) for n in ("Lightmap", "Material")]
    count, pointer = struct.unpack("<iI", x.read(bsp_tag.address + bo["lightmaps"], 8))
    for i in range(max(count, 0)):
        lightmap = pointer + i * sizes[0]
        page = struct.unpack("<h", x.read(lightmap + lo["bitmap"], 2))[0]
        listed, first_material = struct.unpack("<iI", x.read(lightmap + lo["materials"], 8))
        for j in range(max(listed, 0)):
            raw = x.read(first_material + j * sizes[1], sizes[1])
            tag = x.tag(struct.unpack_from("<I", raw, mo["shader"] + 12)[0])
            first, triangles = struct.unpack_from("<ii", raw, mo["surfaces"])
            vertices = struct.unpack_from("<I", raw, mo["rendered vertices count"])[0]
            place = struct.unpack_from("<iIIII", raw, mo["compressed vertices"])[3]
            if tag is not None and triangles > 0 and vertices and place:
                yield tag, page, raw, range(first, first + triangles), vertices, place


def corners_of(builder, bsp_tag, numbers):
    """the corners of the level's triangles, as numbers of their material's vertices"""
    pointer = struct.unpack("<iI", builder.map.read(bsp_tag.address + builder.fields("ScenarioStructureBSP")["surfaces"], 8))[1]
    data = builder.map.read(pointer + numbers.start * 6, len(numbers) * 6)
    return [struct.unpack_from("<3h", data, 6 * k) for k in range(len(numbers))]


def solid_triangles(builder, bsp_tag):
    """the corners of the drawn triangles that hide what is behind them"""
    out = []
    for tag, _, _, numbers, vertices, place in materials(builder, bsp_tag):
        if tag.group_name == "senv":
            data = builder.map.read(place, vertices * 32)
            points = [struct.unpack_from("<3f", data, v * 32) for v in range(vertices)]
            out += [[points[c] for c in corners] for corners in corners_of(builder, bsp_tag, numbers)]
    return out


def behind(triangles, normal, others):
    """how far straight behind the triangles' middle the first of the others is, or None"""
    start, ray = sphere([p for t in triangles for p in t.points])[0], along((0.0, 0.0, 0.0), normal, -1)
    found = None
    for a, b, c in others:
        ab, ac = minus(b, a), minus(c, a)
        across = cross(ray, ac)
        size = dot(ab, across)
        if abs(size) < 1e-9:
            continue
        from_a = minus(start, a)
        u, other = dot(from_a, across) / size, cross(from_a, ab)
        v, far = dot(ray, other) / size, dot(ac, other) / size
        if u >= 0 and v >= 0 and u + v <= 1 and far > -0.001 and (found is None or far < found):
            found = far
    return found


def glass_triangles(builder, bsp_tag):
    """the drawn triangles of the level with a glass shader"""
    x = builder.map
    bo, mo = (builder.fields("ScenarioStructureBSP" + n) for n in ("", "Material"))
    pages, out = None, []
    for tag, page, raw, numbers, vertices, place in materials(builder, bsp_tag):
        if tag.group_name == "sgla":
            data = x.read(place, vertices * 32)
            light = [struct.unpack_from("<3f", raw, mo["ambient color"])] * vertices
            if page >= 0 and struct.unpack_from("<I", raw, mo["lightmap vertices count"])[0] >= vertices:
                pages = builder.lightmap_pages(bsp_tag, bo) if pages is None else pages
                places = x.read(place + vertices * 32, vertices * 8)
                for v in range(vertices if page < len(pages) and pages[page] else 0):
                    s, t = struct.unpack_from("<hh", places, v * 8 + 4)
                    light[v] = tuple(sample_lightmap(pages[page], s / 32767.0, t / 32767.0) or light[v])
            points = [struct.unpack_from("<3f", data, v * 32) for v in range(vertices)]
            normals = [unpack_normal(struct.unpack_from("<I", data, v * 32 + 12)[0]) for v in range(vertices)]
            breakable = struct.unpack_from("<h", raw, mo["breakable surface"])[0]
            for k, corners in zip(numbers, corners_of(builder, bsp_tag, numbers)):
                out.append(Triangle(tag, breakable, k, [points[c] for c in corners], unit(mean(normals[c] for c in corners)),
                                    mean(tuple(min(1.0, max(0.0, q)) for q in light[c]) for c in corners)))
    return out


def reflects(builder, tag):
    """whether a glass shader has a reflection map"""
    offset = next(o for o, f in builder.defs.fields("ShaderTransparentGlass") if f.name == "reflection map")
    return struct.unpack("<I", builder.map.read(tag.address + offset + 12, 4))[0] != 0xFFFFFFFF


def without_signs(builder, bsp_tag, triangles):
    """the triangles but for signs and stripes, which maps draw with a glass
    shader too: they reflect nothing and lie on a wall. (A grate without a wall
    behind it stays: it stops players, too)"""
    shaders = {t.shader.address: t.shader for t in triangles}
    dull = {address for address, tag in shaders.items() if not reflects(builder, tag)}
    solid = solid_triangles(builder, bsp_tag) if dull else ()

    def on_a_wall(t):
        far = behind([t], t.normal, solid) if t.shader.address in dull else None
        return far is not None and far < ON_WALL

    return [t for t in triangles if not on_a_wall(t)]


def gather(triangles):
    """the panes that reflect: lists of triangles of one shader on one plane,
    near each other"""
    planes = []
    for t in triangles:
        for plane in planes:
            f = plane[0]
            if (t.shader is f.shader and t.breakable == f.breakable and dot(t.normal, f.normal) > 0.9995 and
                    all(abs(dot(f.normal, minus(p, f.points[0]))) < 0.01 for p in t.points)):
                plane.append(t)
                break
        else:
            planes.append([t])
    out = []
    for plane in planes:
        near = []
        for t in plane:
            for other in near:
                if sphere([p for o in (*other, t) for p in o.points])[1] <= NEAR:
                    other.append(t)
                    break
            else:
                near.append([t])
        out += near
    return out


def corners(triangles):
    """the triangles' places, each once, and the triangles as their numbers"""
    known = {}
    numbers = [tuple(known.setdefault(tuple(round(q * POSITION_SCALE) for q in p), len(known)) for p in t.points) for t in triangles]
    return list(known), numbers


def halves(triangles):
    """thin panes that are drawn at once: all, or cut in two along the longest
    side until each fits"""
    if len(triangles) == 1 or (len(triangles) <= TRIANGLES and len(corners(triangles)[0]) <= VERTICES and
                               sphere([p for t in triangles for p in t.points])[1] <= TOGETHER):
        return [triangles]
    middles = [sphere(t.points)[0] for t in triangles]
    side = max(range(3), key=lambda k: max(m[k] for m in middles) - min(m[k] for m in middles))
    order = sorted(range(len(triangles)), key=lambda i: (middles[i][side], i))
    half = len(order) // 2
    return halves([triangles[i] for i in order[:half]]) + halves([triangles[i] for i in order[half:]])


def reflected(shader, normal):
    """the picture for panes that face that way, its brightest colour"""
    rows = shader.reflection(normal)
    flat = [c for row in rows for c in row]
    light = [dot(c, LUMA) for c in flat]
    top = sorted(light)[int(0.995 * (len(light) - 1))]
    weight = sum(q * q for q in light) or 1.0
    colour = tuple(sum(c[k] * q for c, q in zip(flat, light)) / weight * top for k in range(3))
    grey = [round(min(1.0, q / top) * 15) if top else 0 for q in light]
    return bytes(a << 4 | b for a, b in zip(grey[::2], grey[1::2])), colour


def tinted(shader, light, seen, bright):
    """the picture's two colours and its opacity"""
    grey, clear = dot(shader.tint, LUMA), 1 - shader.cover
    opacity = max(1 - grey * clear, 1 / 255.0)
    dark = [(b * (t - grey) * clear + d * l) / opacity
            for b, t, d, l in zip(seen, shader.tint, shader.dirt_colour, light)]
    return dark, [d + q * clear / opacity for d, q in zip(dark, bright)], opacity


def bytes_of(colour, alpha=1.0):
    return [int(round(min(1.0, max(0.0, c)) * 255)) for c in (*colour, alpha)]


def surface_clusters(builder, bsp_tag):
    """the clusters that list each surface"""
    x, defs = builder.map, builder.defs
    bo, co, so = (builder.fields("ScenarioStructureBSP" + n) for n in ("", "Cluster", "Subcluster"))
    out = {}
    count, pointer = struct.unpack("<iI", x.read(bsp_tag.address + bo["clusters"], 8))
    for c in range(max(count, 0)):
        at = pointer + c * defs.size("ScenarioStructureBSPCluster")
        lists = [struct.unpack("<iI", x.read(at + co["surface indices"], 8))]
        subs, first = struct.unpack("<iI", x.read(at + co["subclusters"], 8))
        for s in range(max(subs, 0)):
            sub = first + s * defs.size("ScenarioStructureBSPSubcluster")
            lists.append(struct.unpack("<iI", x.read(sub + so["surface indices"], 8)))
        for n, p in lists:
            for surface in struct.unpack(f"<{n}i", x.read(p, 4 * n)) if n > 0 else ():
                out.setdefault(surface, set()).add(c)
    return out


class File:
    def __init__(self, colour):
        self.colour = colour
        self.panes, self.looks, self.owners, self.pictures, self.pairs, self.shapes = [], [], [], [], [], []
        self.seen = []

    def number(self, name, thing):
        """a picture's or a shape's number; the same one is there once"""
        listed = getattr(self, name)
        if thing not in listed:
            listed.append(thing)
        return listed.index(thing)

    def add(self, triangles, clusters, plane=None, picture=0, look=None):
        """a pane; plane: its normal, or None, thin panes that face any way"""
        places, numbers = corners(triangles)
        if len(places) > VERTICES or len(triangles) > TRIANGLES:
            raise ValueError("a pane of glass of too many corners")
        # (Halo's front faces wind clockwise, tiny3d's counter-clockwise)
        shape = bytes([len(places) + 1 & ~1, len(numbers)]) + b"".join(bytes((a, c, b)) for a, b, c in numbers)
        middle, radius = sphere(places)
        front = (*plane, dot(plane, triangles[0].points[0]) * POSITION_SCALE) if plane else (0.0, 0.0, 0.0, -1.0)
        pairs = [(a, b) for a, b in zip(places[::2], places[1::2] + places[-1:])]
        self.panes.append(struct.pack(PANE, *front, *middle, radius, triangles[0].breakable, len(self.pairs),
                                      self.number("shapes", shape), len(self.owners), len(clusters), len(pairs), picture))
        if look:
            self.looks.append(look)
        # (a view sees one side of a pane: the other is not counted)
        if not any(dot(plane or front, n) < -0.99 and math.dist(middle, m) < 0.1 * POSITION_SCALE for n, m, _ in self.seen):
            self.seen.append((plane or front, middle, len(pairs)))
        self.pairs += [struct.pack(PAIR, *a, 0, *b, 0, 0xFFFFFFFF, 0xFFFFFFFF, 0, 0, 0, 0) for a, b in pairs]
        self.owners += clusters

    def data(self):
        stays = b"".join(self.panes) + b"".join(self.looks) + struct.pack(f">{len(self.owners)}H", *self.owners)
        stays += bytes(-(struct.calcsize(HEAD) + len(stays)) % 16)
        texels = struct.calcsize(HEAD) + len(stays)
        vertices = texels + sum(map(len, self.pictures))
        head = struct.pack(HEAD, MAGIC, VERSION, len(self.panes), len(self.pictures), len(self.owners), len(self.shapes),
                           sum(s[2] for s in self.seen), texels, vertices, vertices + sum(map(len, self.pairs)),
                           int.from_bytes(bytes_of(self.colour, PLAIN_ALPHA), "big"))
        return head + stays + b"".join(self.pictures + self.pairs + self.shapes)


def make(builder, bsp_tag, map_name):
    """the file's bytes and what is in it, or None: a level without glass"""
    look, triangles = LOOKS.get(map_name), glass_triangles(builder, bsp_tag)
    if not look:
        triangles = without_signs(builder, bsp_tag, triangles)
    if not triangles:
        return None
    listed = surface_clusters(builder, bsp_tag)
    file = File(look.plain if look else PLAIN)

    def clusters_of(pane):
        return sorted(set().union(*(listed.get(t.surface, ()) for t in pane)))

    if look:
        shaders, ways = {}, []
        solid = solid_triangles(builder, bsp_tag) if look.sky else ()
        for pane in gather(triangles):
            tag, normal = pane[0].shader, pane[0].normal
            if tag.address not in shaders:
                shaders[tag.address] = Shader(builder.map, builder.defs, tag)
            shader = shaders[tag.address]
            # (each way: the shader's address, the normal, its picture, its brightest colour)
            near = [w for w in ways if w[0] == tag.address and dot(w[1], normal) > SAME_WAY]
            if not near:
                picture, light = reflected(shader, normal)
                near = [(tag.address, normal, file.number("pictures", picture), light)]
                ways += near
            _, way, picture, light = max(near, key=lambda w: dot(w[1], normal))
            behind_it = look.sky if look.sky and behind(pane, normal, solid) is None else look.behind
            dark, bright, opacity = tinted(shader, mean(t.light for t in pane), behind_it, light)
            across, up = axes(normal, way)
            file.add(pane, clusters_of(pane), normal, picture, struct.pack(LOOK, *across, *up, *bytes_of(dark), *bytes_of(bright, opacity)))
    else:
        for surface in sorted({t.breakable for t in triangles}):
            for panes in halves([t for t in triangles if t.breakable == surface]):
                file.add(panes, clusters_of(panes))
    data = file.data()
    if len(data) > LARGEST:
        raise ValueError(f"{len(data) // 1024} KB of it")
    try:
        pieces = glass_pieces.make(builder, bsp_tag, triangles)
        if len(data) + len(pieces) > LARGEST:
            raise ValueError("no room for them in the file")
    except (ValueError, IndexError, KeyError, struct.error) as error:
        # (a pane that breaks is gone at once then, as it was)
        print(f"{map_name}: its glass breaks without pieces: {error}")
        pieces = b""
    return data + pieces, dict(triangles=len(triangles), panes=len(file.panes), vertices=2 * len(file.pairs),
                               pictures=len(file.pictures), **({"KB of pieces": round(len(pieces) / 1024, 1)} if pieces else {}))


def write(builder, bsp_tag, path, map_name):
    """levels/<map>.glass; none for a level without glass, or with some that the
    file cannot hold (an earlier build's is removed). What is in it, or None"""
    try:
        made = make(builder, bsp_tag, map_name)
    except (ValueError, struct.error) as error:
        # (the map is worth more than its glass)
        print(f"{map_name}: its panes of glass are left out: {error}")
        made = None
    if made is None:
        path.unlink(missing_ok=True)
        return None
    path.write_bytes(made[0])
    return dict(made[1], KB=round(len(made[0]) / 1024, 1))
