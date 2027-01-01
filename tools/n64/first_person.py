"""The first-person models (the weapons held, and the hands) simplified as the
game shows them.

decimate.py works towards a number of triangles in a model's default pose,
one part at a time, and locks each vertex where parts or bones meet. The
hands (37 bones) have so many of those that the number was never reached:
every vertex that could move did, whatever it cost, and the fingers became
spikes -- the background showed between the hands and the weapon.

Here a model is simplified whole, by what a collapse costs on the screen:

- poses: frames of every animation of each weapon that shows the model, from
  the map's own animation graphs. The first-person camera is the graph's
  root: the eye at the origin, x forward, y left, z up;
- in each pose the triangles are drawn into a small depth buffer, and each
  weighs the pixels it shows there. What no pose shows (the inside of a
  weapon, the far side of the skull) costs next to nothing, so it goes
  first; it is never cut out, so nothing opens where a pose was not sampled;
- the error of an edge's collapse is a quadric error metric, the mean
  over the poses of the squared distances, in pixels, from the planes of the
  triangles around it, times the pixels these show. It is kept in the space
  of each bone near the vertex, so a collapse across a joint costs what it
  does to the bent finger;
- the vertex left takes the place where that sum is least, not one of the two
  ends: a shape no longer shrinks with every collapse;
- a triangle's corners are wedges: one per texture island at a
  vertex, each moved with its own triangles' texture maps, and how far those
  then disagree is a part of the cost;
- what has a strong colour (lights, displays, a sight's dots, the player's
  armour) must stay in sight: the pixels of it a collapse takes away cost
  more, a small spot of it stays as it is, a large one keeps most of it;
- open edges and the edges between parts have planes of their own, across
  their triangles. Small parts (sights, counters, decals) stay as they are.

A collapse is made while the model has more triangles than `most`, or while
it has more than `least` and the collapse costs at most `error`.

Only + - * / and square roots: the same file on every system.
"""

import bisect
import heapq
import math
import struct
import weakref

from .kept import digest, kept

# the poses sampled of a model, about; and per animation at most
POSES = 170
POSES_PER_ANIMATION = 9
# the depth buffer: pixels a unit of tangent, and its sides' tangents (wider
# than any view's FIELD OF VIEW shows of the hands at 320 pixels)
RESOLUTION = 64
VIEW_X, VIEW_Y = 1.8, 1.1
NEAR = 0.01171875
# a 320x240 view's pixels a unit of tangent at 70 degrees: the errors' unit
SCREEN = 230.0
# pixels a triangle counts for in one pose at the least (all of them: what is
# never seen keeps its shape loosely, and still closes)
UNSEEN_PIXELS = 0.5
# a surface moved shows by how far it moves across the view, not along it: the
# weight of one seen face on (one seen edgewise: 1), and the least cosine its
# pixels are divided by (to its own size)
FACING, GRAZING = 0.2, 0.05
# a surface of a strong colour (lights, displays, the player's armour: models.py
# colour_marks), from this share of a triangle on: it weighs the same seen face
# on (it must not sink into what is beside it), and a pixel of it that a
# collapse takes away costs so much
MARKED_SHARE, LOST = 0.25, 1000.0
# (one that no sampled pose shows: so many times its size at this distance)
UNSEEN_STRONG, HELD = 0.005, 0.35
# a spot of it (triangles that share corners) that shows so few pixels, the mean
# of all poses, but not next to none, stays as it is (a sight's dots); any
# other keeps this share of its pixels
SPOT_PIXELS, SPOT_KEPT = (1.0, 60.0), 0.8
# the planes across open edges and across the edges between two parts; and, by
# the pixels shown alone, across those where a surface turns by more than CREASE
# (a cosine)
OPEN_EDGE, PART_EDGE = 1.0, 0.2
CREASE_EDGE, CREASE = 0.1, 0.7
# the texture's place, by the triangles around a corner: a texel apart (the
# atlas 256 wide) counts as this many pixels, and more than so many is refused
TEXEL_PIXELS, TEXELS_APART = 1.0, 12.0
# and that, so many times: of one colour, and more by how far apart a
# triangle's colours are (1: black and white)
TEXEL_FLAT, TEXEL_CONTRAST = 0.4, 3.0
ATLAS = 256.0
# a triangle may turn so far (cosine) in the default pose and in FLIP_POSES
FLIP, FLIP_POSES = -0.2, 5
# the pull of the new vertex to its edge's middle (flat surfaces have no best)
PULL = 1e-3
# parts of at most so many triangles are kept as they are
SMALL_PART = 24
# and so is what lies this near behind a part that hides nothing (a panel, a
# sight), as far apart in direction at most (a cosine): it would come through
BACKING = 0.0005, 0.95
# a Custom Edition map's models against the same made part by part (outlines,
# no_worse): the frames from one pose looked at to the next, their pixels a
# unit of tangent, their sides' tangents (a wide screen at 70 degrees; the
# columns a 4:3 one has of it, as bits), the numbers of triangles tried, and
# the batches it may have more: one, or this share
OUTLINE_STEP, OUTLINE_RESOLUTION = 8, 128
OUTLINE_X, OUTLINE_Y = 0.94, 0.53
MIDDLE = sum(1 << x for x in range(int(2 * OUTLINE_X * OUTLINE_RESOLUTION))
             if abs((x + 0.5) / OUTLINE_RESOLUTION - OUTLINE_X) < 0.7)
TRIES = 7
MORE_BATCHES = 9, 8
# less open than before: clearly (a share of its pixels), and no more (these
# pixels of the screen are nothing)
CLEARLY, CLOSE = 0.8, 0.5
# the gaps in a weapon held still, without the hands (a 320x240 view's
# pixels, SCREEN a unit): the frames of its idle animation looked at, how much
# larger than part by part one may be, and how many times it is made again
# with the triangles held that close them
GAP_POSES, GAP_CLOSE, GAP_TRIES = 4, 5, 6
# and likewise a light behind what covered it (light_spot: this far beside the
# original's own light it counts as that; one on a surface may lie so little
# behind it: a step of the packed places), and a piece of its outline that one
# made part by part has (lump: as thick as this at least, and the pixels it may
# have)
LIGHT_APART, LIGHT_ON = 2, 0.001
LUMP_THICK, LUMP_MOST = 5, 100


def matrix_product(a, b):
    """a x b of (nine of a 3x3 by rows, then the position)"""
    return (a[0] * b[0] + a[1] * b[3] + a[2] * b[6], a[0] * b[1] + a[1] * b[4] + a[2] * b[7],
            a[0] * b[2] + a[1] * b[5] + a[2] * b[8],
            a[3] * b[0] + a[4] * b[3] + a[5] * b[6], a[3] * b[1] + a[4] * b[4] + a[5] * b[7],
            a[3] * b[2] + a[4] * b[5] + a[5] * b[8],
            a[6] * b[0] + a[7] * b[3] + a[8] * b[6], a[6] * b[1] + a[7] * b[4] + a[8] * b[7],
            a[6] * b[2] + a[7] * b[5] + a[8] * b[8],
            a[0] * b[9] + a[1] * b[10] + a[2] * b[11] + a[9], a[3] * b[9] + a[4] * b[10] + a[5] * b[11] + a[10],
            a[6] * b[9] + a[7] * b[10] + a[8] * b[11] + a[11])


def matrix_point(m, p):
    x, y, z = p
    return (m[0] * x + m[1] * y + m[2] * z + m[9], m[3] * x + m[4] * y + m[5] * z + m[10],
            m[6] * x + m[7] * y + m[8] * z + m[11])


def matrix_inverse(m):
    a, b, c, d, e, f, g, h, i, x, y, z = m
    ca, cb, cc = e * i - f * h, c * h - b * i, b * f - c * e
    k = 1.0 / (a * ca + d * cb + g * cc)
    r = (ca * k, cb * k, cc * k, (f * g - d * i) * k, (a * i - c * g) * k, (c * d - a * f) * k,
         (d * h - e * g) * k, (b * g - a * h) * k, (a * e - b * d) * k)
    return r + (-(r[0] * x + r[1] * y + r[2] * z), -(r[3] * x + r[4] * y + r[5] * z), -(r[6] * x + r[7] * y + r[8] * z))


def orientation_matrix(q, t, s):
    """matrix4x3_from_orientation (source/math/matrix_math.c)"""
    i, j, k, w = q
    n = i * i + j * j + k * k + w * w
    n = 2.0 / n if n else 0.0
    x, y, z = n * i, n * j, n * k
    wx, wy, wz, xx, xy, xz, yy, yz, zz = w * x, w * y, w * z, i * x, i * y, i * z, j * y, j * z, k * z
    return ((1.0 - yy - zz) * s, (xy + wz) * s, (xz - wy) * s, (xy - wz) * s, (1.0 - xx - zz) * s, (yz + wx) * s,
            (xz + wy) * s, (yz - wx) * s, (1.0 - xx - yy) * s, t[0], t[1], t[2])


# an animation's type (ModelAnimationsAnimation): moves another's pose
OVERLAY = 1


class AnimationGraph:
    """a weapon's first-person animation graph (antr): its nodes, and the
    frames of its base animations (uncompressed: the stock maps', and a
    Custom Edition map's once animation_decompress.py has been over them)"""

    def __init__(self, xmap, tag, defs):
        self.map = xmap
        gf = {f.name: o for o, f in defs.fields("ModelAnimations")}
        nf = {f.name: o for o, f in defs.fields("ModelAnimationsAnimationGraphNode")}
        self.af = {f.name: o for o, f in defs.fields("ModelAnimationsAnimation")}
        nsize, self.asize = defs.size("ModelAnimationsAnimationGraphNode"), defs.size("ModelAnimationsAnimation")
        count, pointer = struct.unpack("<iI", xmap.read(tag.address + gf["nodes"], 8))
        self.names, self.parents = [], []
        for n in range(count):
            raw = xmap.read(pointer + n * nsize, nsize)
            self.names.append(raw[:32].split(b"\0")[0])
            self.parents.append(struct.unpack_from("<h", raw, nf["parent node index"])[0])
        count, pointer = struct.unpack("<iI", xmap.read(tag.address + gf["animations"], 8))
        self.animations = [xmap.read(pointer + a * self.asize, self.asize) for a in range(max(count, 0))]
        self.idle = self.first_kind(tag.address + gf["first person weapons"], defs)

    def first_kind(self, address, defs):
        """the animation of the first kind of a first-person weapon's: idle;
        -1 for none"""
        count, pointer = struct.unpack("<iI", self.map.read(address, 8))
        if count <= 0:
            return -1
        offset = next(o for o, f in defs.fields("ModelAnimationsAnimationGraphFirstPersonWeaponAnimations")
                      if f.name == "animations")
        count, pointer = struct.unpack("<iI", self.map.read(pointer + offset, 8))
        return struct.unpack("<h", self.map.read(pointer, 2))[0] if count > 0 else -1

    def seen(self):
        """[(animation, frame)] of all the frames of its base animations, and
        for those of its overlays (walking, sway, recoil: small moves of the
        idle pose) as many of the idle one"""
        found = [(a, f) for a in range(len(self.animations)) for f in range(self.frames(a))]
        idle = self.frames(self.idle) if 0 <= self.idle < len(self.animations) else 0
        overlays = sum(max(0, count) for kind, count in (struct.unpack_from("<2h", raw, self.af["type"])
                                                         for raw in self.animations) if kind == OVERLAY)
        return found + [(self.idle, f % idle) for f in range(overlays if idle else 0)]

    def frames(self, animation):
        """the frames of a base animation this can read, or 0"""
        raw, af = self.animations[animation], self.af
        kind, count, size = struct.unpack_from("<3h", raw, af["type"])
        nodes = struct.unpack_from("<h", raw, af["node count"])[0]
        if kind != 0 or struct.unpack_from("<H", raw, af["flags"])[0] & 1 or nodes != len(self.names) or count <= 0:
            return 0
        return count

    def pose(self, animation, frame):
        """the graph's node matrices at a frame (model_animations.c
        animation_get_node_orientations), the eye their root"""
        raw, af = self.animations[animation], self.af
        size = struct.unpack_from("<h", raw, af["frame size"])[0]
        moved, turned, scaled = (struct.unpack_from("<2I", raw, af[f"node {k}flag data"])
                                 for k in ("transform ", "rotation ", "scale "))
        still_size, _, _, still_pointer = struct.unpack_from("<iIII", raw, af["default data"])
        data_pointer = struct.unpack_from("<iIII", raw, af["frame data"])[3]
        still = self.map.read(still_pointer, still_size) if still_size > 0 else b""
        data = self.map.read(data_pointer + size * frame, size) if size > 0 else b""
        at = [0, 0]
        sources = (still, data)

        def take(flags, n, form, length):
            which = flags[n >> 5] >> (n & 31) & 1
            value = struct.unpack_from(form, sources[which], at[which])
            at[which] += length
            return value

        local = []
        for n in range(len(self.names)):
            q = take(turned, n, "<4h", 8)
            t = take(moved, n, "<3f", 12)
            s = take(scaled, n, "<f", 4)[0]
            local.append(orientation_matrix(q, t, s))
        out = [None] * len(local)

        def matrix(n, depth=0):
            if out[n] is None:
                parent = self.parents[n]
                out[n] = local[n] if n == 0 or not 0 <= parent < len(local) or depth > len(local) else \
                    matrix_product(matrix(parent, depth + 1), local[n])
            return out[n]

        return [matrix(n) for n in range(len(local))]


def sample_poses(graphs, node_names):
    """poses of a model from its weapons' graphs: lists of its nodes'
    matrices. A weapon whose graph has not all the model's nodes gives none
    (Halo draws no such model)"""
    usable = []
    for graph in graphs:
        place = {name: n for n, name in reversed(list(enumerate(graph.names)))}
        if any(name not in place for name in node_names):
            continue
        animations = [a for a in range(len(graph.animations)) if graph.frames(a)]
        if animations:
            usable.append((graph, [place[name] for name in node_names], animations))
    total = sum(len(animations) for _, _, animations in usable)
    if not total:
        return []
    each = max(1, min(POSES_PER_ANIMATION, POSES // total))
    poses = []
    for graph, remap, animations in usable:
        for k, a in enumerate(animations):
            count = graph.frames(a)
            for i in range(min(each, count)):
                # (one frame of each: a third in, half in, two thirds in,
                # turn about, never only the pose they start from)
                f = (2 * i + 1) * count // (2 * each) if each > 1 else (k % 3 + 2) * count // 6
                matrices = graph.pose(a, min(f, count - 1))
                poses.append([matrices[n] for n in remap])
    return poses


def shown_pixels(positions, triangles, two_sided, hides):
    """the pixels (at SCREEN) each triangle shows in one pose, with what is
    behind others left out (one that does not hide takes none of what is
    behind it); {triangle: pixels}"""
    width, height = int(2 * VIEW_X * RESOLUTION), int(2 * VIEW_Y * RESOLUTION)
    depth = [0.0] * (width * height)
    owner = [-1] * (width * height)
    projected = []
    for x, y, z in positions:
        if x < NEAR:
            projected.append(None)
        else:
            w = 1.0 / x
            projected.append(((VIEW_X - y * w) * RESOLUTION - 0.5, (VIEW_Y - z * w) * RESOLUTION - 0.5, w))
    ceil = math.ceil
    counts = {}
    # (what hides nothing last, so that it only counts what is in front)
    for t in sorted(range(len(triangles)), key=lambda t: not hides[t]):
        a, b, c = triangles[t]
        pa, pb, pc = projected[a], projected[b], projected[c]
        if pa is None or pb is None or pc is None:
            pieces = clip_near(positions[a], positions[b], positions[c])
        else:
            pieces = ((pa, pb, pc),)
        for (x0, y0, w0), (x1, y1, w1), (x2, y2, w2) in pieces:
            area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
            if area >= 0.0 and not (area > 0.0 and two_sided[t]):
                continue
            wx = ((w1 - w0) * (y2 - y0) - (w2 - w0) * (y1 - y0)) / area
            wy = ((w2 - w0) * (x1 - x0) - (w1 - w0) * (x2 - x0)) / area
            low, high = max(0, ceil(min(y0, y1, y2))), min(height, ceil(max(y0, y1, y2)))
            edges = [(xa, ya, xb, yb) if ya < yb else (xb, yb, xa, ya)
                     for xa, ya, xb, yb in ((x0, y0, x1, y1), (x1, y1, x2, y2), (x2, y2, x0, y0)) if ya != yb]
            for y in range(low, high):
                left = right = None
                for xa, ya, xb, yb in edges:
                    if ya <= y < yb:
                        x = xa + (xb - xa) * (y - ya) / (yb - ya)
                        if left is None:
                            left = right = x
                        elif x < left:
                            left = x
                        elif x > right:
                            right = x
                if left is None:
                    continue
                first, last = max(0, ceil(left)), min(width, ceil(right))
                if first >= last:
                    continue
                w = w0 + (first - x0) * wx + (y - y0) * wy
                row = y * width
                for at in range(row + first, row + last):
                    if w > depth[at]:
                        if hides[t]:
                            depth[at] = w
                            owner[at] = t
                        else:
                            counts[t] = counts.get(t, 0) + 1
                    w += wx
    for t in owner:
        if t >= 0:
            counts[t] = counts.get(t, 0) + 1
    scale = (SCREEN / RESOLUTION) ** 2
    return {t: n * scale for t, n in counts.items()}


def in_front(*corners):
    """a triangle's part past the near plane, as triangles"""
    out = []
    for i in range(3):
        a, b = corners[i], corners[(i + 1) % 3]
        if a[0] >= NEAR:
            out.append(a)
        if (a[0] >= NEAR) != (b[0] >= NEAR):
            k = (NEAR - a[0]) / (b[0] - a[0])
            out.append((NEAR, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k))
    return [(out[0], out[i], out[i + 1]) for i in range(1, len(out) - 1)]


def clip_near(*corners):
    """a triangle's part past the near plane, projected, as triangles"""
    return [tuple(((VIEW_X - y / x) * RESOLUTION - 0.5, (VIEW_Y - z / x) * RESOLUTION - 0.5, 1.0 / x) for x, y, z in piece)
            for piece in in_front(*corners)]


def plane_of(a, b, c):
    """a triangle's plane (unit normal, distance) or None"""
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    x, y, z = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    n = math.sqrt(x * x + y * y + z * z)
    if n < 1e-14:
        return None
    x, y, z = x / n, y / n, z / n
    return x, y, z, -(x * a[0] + y * a[1] + z * a[2])


def triangle_size(a, b, c):
    ux, uy, uz, vx, vy, vz = b[0] - a[0], b[1] - a[1], b[2] - a[2], c[0] - a[0], c[1] - a[1], c[2] - a[2]
    x, y, z = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    return math.sqrt(x * x + y * y + z * z)


def backing(places, over, under):
    """which triangles of `under` lie along one of `over`, nearer than BACKING:
    the middle or a corner of the one on the other"""
    def points(tri):
        a, b, c = (places[g] for g in tri)
        middle = tuple((p + q + r) / 3.0 for p, q, r in zip(a, b, c))
        return [middle] + [tuple(p + (q - p) * 0.05 for p, q in zip(corner, middle)) for corner in (a, b, c)]

    def on(tri, plane, points):
        for p in points:
            if abs(plane[0] * p[0] + plane[1] * p[1] + plane[2] * p[2] + plane[3]) < BACKING[0]:
                sides = 0
                for i in range(3):
                    side = edge_plane(places[tri[i]], places[tri[(i + 1) % 3]], plane)
                    sides += side is not None and side[0] * p[0] + side[1] * p[1] + side[2] * p[2] + side[3] <= 0.0
                if sides in (0, 3):
                    return True
        return False

    first = [(t, plane_of(*(places[g] for g in t)), points(t)) for t in over]
    out = []
    for t, tri in enumerate(under):
        plane, mine = plane_of(*(places[g] for g in tri)), points(tri)
        if plane is not None and any(other is not None and
                                     abs(sum(p * q for p, q in zip(plane[:3], other[:3]))) > BACKING[1] and
                                     (on(tri, plane, theirs) or on(o, other, mine)) for o, other, theirs in first):
            out.append(t)
    return out


def edge_plane(a, b, normal):
    """the plane through the edge a-b along a triangle's normal, or None"""
    ex, ey, ez = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    x, y, z = normal[1] * ez - normal[2] * ey, normal[2] * ex - normal[0] * ez, normal[0] * ey - normal[1] * ex
    n = math.sqrt(x * x + y * y + z * z)
    if n < 1e-14:
        return None
    x, y, z = x / n, y / n, z / n
    return x, y, z, -(x * a[0] + y * a[1] + z * a[2])


def add_plane(q, plane, m, weight):
    """weight x the plane's quadric, in the space the matrix m comes from,
    added to q (the symmetric 4x4's ten terms)"""
    x, y, z, w = plane
    a, b, c = x * m[0] + y * m[3] + z * m[6], x * m[1] + y * m[4] + z * m[7], x * m[2] + y * m[5] + z * m[8]
    d = x * m[9] + y * m[10] + z * m[11] + w
    wa, wb, wc = weight * a, weight * b, weight * c
    q[0] += wa * a
    q[1] += wa * b
    q[2] += wa * c
    q[3] += wa * d
    q[4] += wb * b
    q[5] += wb * c
    q[6] += wb * d
    q[7] += wc * c
    q[8] += wc * d
    q[9] += weight * d * d


def quadric_at(q, p):
    x, y, z = p
    return (x * (q[0] * x + 2.0 * (q[1] * y + q[2] * z + q[3])) + y * (q[4] * y + 2.0 * (q[5] * z + q[6]))
            + z * (q[7] * z + 2.0 * q[8]) + q[9])


class Shape:
    """a first-person model being simplified. parts: a list of (vertices,
    triangles, solid, marks), the vertices as models.py's (node, place in the node's
    space, texture place, shade, normal), solid whether the part hides what
    is behind it, marks each triangle's (share of strong colour, contrast: both
    0..1). limits: by part, the largest triangles' extents in the
    texture and the cell of it a triangle must not come to lie across
    (([(u, v), ...], (u, v) or None), or None)"""

    def __init__(self, parts, two_sided, poses, nodes_inverse):
        self.limits = [None] * len(parts)
        self.to_node = [inverse_rows(m) for m in nodes_inverse]
        self.from_node = [matrix_inverse(m) for m in self.to_node]
        # the vertices by node and place: groups; their corners: wedges
        groups, wedges = {}, {}
        self.node, self.place, self.default = [], [], []
        self.wedge = []   # [group, part, u, v, shade, normal]
        self.tris = []    # [groups, wedges, part] or None once gone
        self.marks = []   # how much of the triangle has a strong colour (0..1)
        self.contrasts = []   # how far apart its colours are (0..1)
        locked = set()
        for part, (vertices, triangles, _, marks) in enumerate(parts):
            for tri, mark in zip(triangles, marks):
                corners, uses = [], []
                for i in tri:
                    node, place, uv, shade, normal = vertices[i]
                    key = (node,) + tuple(round(c, 5) for c in place)
                    g = groups.get(key)
                    if g is None:
                        g = groups[key] = len(self.node)
                        self.node.append(node)
                        self.place.append(tuple(place))
                        self.default.append(matrix_point(self.from_node[node], place))
                    key = (g, part, round(uv[0], 5), round(uv[1], 5), round(shade, 2))
                    w = wedges.get(key)
                    if w is None:
                        w = wedges[key] = len(self.wedge)
                        self.wedge.append([g, part, uv[0], uv[1], shade, normal])
                    corners.append(g)
                    uses.append(w)
                if len(set(corners)) < 3:
                    continue
                self.tris.append([corners, uses, part])
                self.marks.append(mark[0])
                self.contrasts.append(mark[1])
                if len(triangles) <= SMALL_PART:
                    locked.update(corners)
        self.locked = locked
        self.count = len(self.tris)
        self.around = [set() for _ in self.node]
        for t, (corners, _, _) in enumerate(self.tris):
            for g in corners:
                self.around[g].add(t)
        self.set_errors(poses, [two_sided[t[2]] for t in self.tris], [parts[t[2]][2] for t in self.tris])
        # (what a panel or a sight lies on stays behind it: `simplify` lets go
        # of it only where `most` cannot be reached without)
        see_through = [t[0] for t in self.tris if not parts[t[2]][2]]
        solid = [t[0] for t in self.tris if parts[t[2]][2]]
        self.backing = {g for t in backing(self.default, see_through, solid) for g in solid[t]} - self.locked
        self.version = [0] * len(self.node)
        self.heap = []
        self.edges_of(range(len(self.node)), first=True)

    def copy(self):
        """one to simplify, this one kept as it is"""
        out = Shape.__new__(Shape)
        out.__dict__.update(self.__dict__)
        out.tris = [[list(corners), list(uses), part] for corners, uses, part in self.tris]
        out.wedge = [list(w) for w in self.wedge]
        out.around = [set(a) for a in self.around]
        out.open = {g: set(o) for g, o in self.open.items()}
        out.node, out.place, out.default = list(self.node), list(self.place), list(self.default)
        out.turn_places, out.errors = list(self.turn_places), list(self.errors)
        out.version, out.heap = list(self.version), list(self.heap)
        out.spots = [list(spot) for spot in self.spots]
        return out

    def hold(self, places):
        """keeps the vertices at these {(node, place)} as they are"""
        def key(node, place):
            return (node,) + tuple(round(c, 5) for c in place)

        places = {key(*corner) for corner in places}
        held = {g for g, corner in enumerate(zip(self.node, self.place)) if key(*corner) in places}
        self.locked = self.locked | held
        self.heap = [e for e in self.heap if e[1] not in held and e[2] not in held]
        heapq.heapify(self.heap)

    def set_errors(self, poses, two_sided, solid):
        """every vertex's quadrics, {node: ten terms}, over the poses"""
        near = {}
        for corners, _, _ in self.tris:
            nodes = {self.node[g] for g in corners}
            for n in nodes:
                near.setdefault(n, set()).update(nodes)
        near = {n: sorted(set().union(*(near[k] for k in ks))) for n, ks in near.items()}
        # the planes: each triangle's, and those across its open edges, its
        # edges on other parts and its creases; (first corner's index, factor
        # or 0 for a crease)
        used = {}
        flats = [plane_of(*(self.default[g] for g in t[0])) for t in self.tris]
        for t, (corners, _, part) in enumerate(self.tris):
            for i in range(3):
                a, b = corners[i], corners[(i + 1) % 3]
                used.setdefault((a, b) if a < b else (b, a), []).append(t)
        borders = []
        self.open = {}
        for t, (corners, _, part) in enumerate(self.tris):
            mine = []
            for i in range(3):
                a, b = corners[i], corners[(i + 1) % 3]
                sharing = used[(a, b) if a < b else (b, a)]
                if len(sharing) == 1:
                    mine.append((i, OPEN_EDGE))
                    self.open.setdefault(a, set()).add(b)
                    self.open.setdefault(b, set()).add(a)
                elif any(self.tris[o][2] != part for o in sharing):
                    mine.append((i, PART_EDGE))
                elif flats[t] and any(flats[o] and sum(p * q for p, q in zip(flats[t][:3], flats[o][:3])) < CREASE
                                      for o in sharing):
                    mine.append((i, 0.0))
            borders.append(mine)
        triangles = [t[0] for t in self.tris]
        self.errors = [{} for _ in self.node]
        frames = []
        for corners in triangles:
            nodes = set(near[self.node[corners[0]]])
            nodes.update(near[self.node[corners[1]]], near[self.node[corners[2]]])
            frames.append(sorted(nodes))
            for g in corners:
                for n in frames[-1]:
                    self.errors[g].setdefault(n, [0.0] * 10)
        strong = [0.0] * len(triangles)
        turns = []
        step = max(1, len(poses) // FLIP_POSES)
        share = 1.0 / len(poses)
        for index, matrices in enumerate(poses):
            places = [matrix_point(matrices[self.node[g]], self.place[g]) for g in range(len(self.node))]
            if index % step == 0 and len(turns) < FLIP_POSES:
                turns.append((matrices, places))
            pixels = shown_pixels(places, triangles, two_sided, solid)
            for t, corners in enumerate(triangles):
                shown = pixels.get(t, 0.0)
                if not shown and index:
                    continue
                a, b, c = (places[g] for g in corners)
                plane = plane_of(a, b, c)
                if plane is None:
                    continue
                distance = max(0.03, (a[0] + b[0] + c[0]) / 3.0)
                # (the eye at the origin: the angle it sees the surface at)
                middle = [(p + q + r) / 3.0 for p, q, r in zip(a, b, c)]
                facing = min(1.0, abs(plane[3]) / (math.sqrt(sum(p * p for p in middle)) or 1.0))
                mark = self.marks[t]
                strong[t] += shown * share
                flat = shown * share * (SCREEN / distance) ** 2
                shown *= (max(FACING, mark) + 1.0 - facing * facing) / max(GRAZING, facing)
                weight = (shown * share + (UNSEEN_PIXELS if index == 0 else 0.0)) * (SCREEN / distance) ** 2
                planes = [(plane, corners, weight)]
                for i, factor in borders[t]:
                    p, q = corners[i], corners[(i + 1) % 3]
                    across = edge_plane(places[p], places[q], plane)
                    if across is not None:
                        planes.append((across, (p, q), weight * factor or flat * CREASE_EDGE))
                for n in frames[t]:
                    m = matrices[n]
                    for plane_, ends, weight_ in planes:
                        q = [0.0] * 10
                        add_plane(q, plane_, m, weight_)
                        for g in ends:
                            e = self.errors[g][n]
                            for k in range(10):
                                e[k] += q[k]
        # a strongly coloured triangle's pixels, by its size (`colour_lost`)
        self.strong = {}
        for t, pixels in enumerate(strong):
            size = triangle_size(*(self.default[g] for g in triangles[t]))
            if self.marks[t] >= MARKED_SHARE and size > 0.0:
                self.strong[t] = pixels / size + UNSEEN_STRONG * (SCREEN / HELD) ** 2
        # the spots: strongly coloured triangles that share corners
        self.spot, self.spots = {}, []
        marked = sorted(self.strong)
        for members in islands([triangles[t] for t in marked]):
            members = [marked[k] for k in members]
            for t in members:
                self.spot[t] = len(self.spots)
            if len(members) <= SMALL_PART and SPOT_PIXELS[0] <= sum(strong[t] for t in members) <= SPOT_PIXELS[1]:
                self.locked.update(g for t in members for g in triangles[t])
            whole = sum(self.strong[t] * triangle_size(*(self.default[g] for g in triangles[t])) for t in members)
            self.spots.append([whole, whole * SPOT_KEPT])
        # the poses a triangle's turning is looked at in: the default one too
        self.turn_matrices = [self.from_node] + [m for m, _ in turns]
        self.turn_places = [[self.default[g]] + [p[g] for _, p in turns] for g in range(len(self.node))]

    def neighbours(self, g):
        out = {h for t in self.around[g] for h in self.tris[t][0]}
        out.discard(g)
        return out

    def best_place(self, g, h):
        """(cost, node, place) of the one vertex for g and h"""
        best = None
        ends = ((h, g),) if self.node[g] == self.node[h] else ((h, g), (g, h))
        for keep, other in ends:
            node = self.node[keep]
            q0, q1 = self.errors[g].get(node), self.errors[h].get(node)
            if q0 is None or q1 is None:
                continue
            q = [a + b for a, b in zip(q0, q1)]
            here = self.place[keep]
            there = self.place[other] if self.node[other] == node else \
                matrix_point(self.to_node[node], self.default[other])
            middle = tuple((a + b) * 0.5 for a, b in zip(here, there))
            pull = PULL * (q[0] + q[4] + q[7]) / 3.0 + 1e-9
            a, b, c, d, e, f = q[0] + pull, q[1], q[2], q[4] + pull, q[5], q[7] + pull
            r = (pull * middle[0] - q[3], pull * middle[1] - q[6], pull * middle[2] - q[8])
            ca, cb, cc = d * f - e * e, c * e - b * f, b * e - c * d
            det = a * ca + b * cb + c * cc
            places = [here]
            if det > 0.0:
                p = ((ca * r[0] + cb * r[1] + cc * r[2]) / det,
                     (cb * r[0] + (a * f - c * c) * r[1] + (b * c - a * e) * r[2]) / det,
                     (cc * r[0] + (b * c - a * e) * r[1] + (a * d - b * b) * r[2]) / det)
                far = sum((x - y) ** 2 for x, y in zip(p, middle))
                if far > 2.25 * sum((x - y) ** 2 for x, y in zip(here, there)):
                    p = middle
                places.append(p)
            for p in places:
                cost = max(0.0, quadric_at(q, p))
                if best is None or cost < best[0]:
                    best = (cost, node, p)
        return best

    def edges_of(self, groups, first=False):
        for g in groups:
            if g in self.locked or g in self.backing:
                continue
            for h in sorted(self.neighbours(g)):
                if h in self.locked or h in self.backing or (first and h < g):
                    continue
                best = self.best_place(g, h)
                if best is not None:
                    heapq.heappush(self.heap, (best[0], g, h, self.version[g], self.version[h], 0, best[1], best[2]))

    def moved_corners(self, g, h, gone, places):
        """the corners after the collapse: ({wedge: the wedge it joins},
        {wedge: [u, v, shade, normal]}, the error in pixels squared), or None
        where a texture would tear"""
        joins = {}
        for t in gone:
            corners, uses, _ = self.tris[t]
            a, b = uses[corners.index(g)], uses[corners.index(h)]
            joins.setdefault(a, b)
        target = places[0]
        sums = {}
        for t in sorted(self.around[g] | self.around[h]):
            corners, uses, part = self.tris[t]
            a, b, c = (self.turn_places[k][0] for k in corners)
            ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
            vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
            rx, ry, rz = target[0] - a[0], target[1] - a[1], target[2] - a[2]
            uu, uv, vv = ux * ux + uy * uy + uz * uz, ux * vx + uy * vy + uz * vz, vx * vx + vy * vy + vz * vz
            det = uu * vv - uv * uv
            if det <= 1e-20:
                continue
            ru, rv = rx * ux + ry * uy + rz * uz, rx * vx + ry * vy + rz * vz
            i, j = (vv * ru - uv * rv) / det, (uu * rv - uv * ru) / det
            w0, w1, w2 = (self.wedge[k] for k in uses)
            tu = w0[2] + (w1[2] - w0[2]) * i + (w2[2] - w0[2]) * j
            tv = w0[3] + (w1[3] - w0[3]) * i + (w2[3] - w0[3]) * j
            contrast = TEXEL_FLAT + TEXEL_CONTRAST * self.contrasts[t]
            area = math.sqrt(det) * contrast
            for k in range(3):
                if corners[k] == g or corners[k] == h:
                    w = joins.get(uses[k], uses[k])
                    sums.setdefault(w, []).append((area, tu, tv, contrast))
        moved, apart = {}, 0.0
        along = [p - q for p, q in zip(self.default[h], self.default[g])]
        length = sum(c * c for c in along)
        share = min(1.0, max(0.0, sum((p - q) * c for p, q, c in zip(target, self.default[g], along)) / length)) \
            if length > 0.0 else 1.0
        for w, places_ in sums.items():
            area = sum(p[0] for p in places_)
            u, v = sum(p[0] * p[1] for p in places_) / area, sum(p[0] * p[2] for p in places_) / area
            worst = max(max(abs(p[1] - u), abs(p[2] - v)) for p in places_) * ATLAS
            if worst > TEXELS_APART:
                return None
            apart = max(apart, max(max(abs(p[1] - u), abs(p[2] - v)) * p[3] for p in places_) * ATLAS)
            mine = self.wedge[w]
            # (the light: between the two ends' where two corners became one)
            ends = [self.wedge[a] for a, b in joins.items() if b == w]
            shade, normal = mine[4], mine[5]
            if ends:
                k = share if mine[0] == h else 1.0 - share
                shade = shade * k + ends[0][4] * (1.0 - k)
                n = [p * k + q * (1.0 - k) for p, q in zip(normal, ends[0][5])]
                size = math.sqrt(sum(c * c for c in n))
                normal = tuple(c / size for c in n) if size > 1e-6 else normal
            moved[w] = [u, v, shade, normal]
        return joins, moved, apart

    def collapse(self, g, h, node, place, gone, places, joins, moved):
        for t in gone:
            for k in self.tris[t][0]:
                self.around[k].discard(t)
            self.tris[t] = None
            self.count -= 1
        for t in self.around[g]:
            corners, uses, _ = self.tris[t]
            corners[corners.index(g)] = h
            self.around[h].add(t)
        for t in self.around[h]:
            uses = self.tris[t][1]
            for k in range(3):
                uses[k] = joins.get(uses[k], uses[k])
        for w, (u, v, shade, normal) in moved.items():
            self.wedge[w][0] = h
            self.wedge[w][2:] = [u, v, shade, normal]
        if g in self.open:
            for k in self.open.pop(g):
                self.open[k].discard(g)
                if k != h:
                    self.open[k].add(h)
                    self.open.setdefault(h, set()).add(k)
        self.around[g] = set()
        self.version[g] = -1
        self.version[h] += 1
        both = self.errors[g].keys() & self.errors[h].keys()
        self.errors[h] = {n: [a + b for a, b in zip(self.errors[g][n], self.errors[h][n])] for n in sorted(both)}
        self.errors[g] = None
        self.node[h], self.place[h], self.default[h], self.turn_places[h] = node, place, places[0], places
        self.edges_of((h,))

    def turned(self, stay, g, h, places):
        """whether a triangle that stays would turn too far, or vanish"""
        for t in stay:
            corners = self.tris[t][0]
            before = [self.turn_places[k] for k in corners]
            after = [places if k == g or k == h else self.turn_places[k] for k in corners]
            for pose in range(len(places)):
                p, q = plane_of(*(k[pose] for k in before)), plane_of(*(k[pose] for k in after))
                if q is None or p is not None and p[0] * q[0] + p[1] * q[1] + p[2] * q[2] < FLIP:
                    return True
        return False

    def too_wide(self, stay, joins, moved):
        """whether a triangle would no longer fit its texture's windows (one
        that did not before may stay)"""
        for t in stay:
            _, uses, part = self.tris[t]
            if not self.limits[part]:
                continue
            limits, cell = self.limits[part]
            old = [self.wedge[w][2:4] for w in uses]
            new = [moved[joins.get(w, w)][:2] if joins.get(w, w) in moved else self.wedge[w][2:4] for w in uses]

            def extent(places):
                us, vs = [p[0] for p in places], [p[1] for p in places]
                return max(us) - min(us), max(vs) - min(vs)

            def inside(places):
                return all(math.floor(min(p[k] for p in places) / cell[k]) * cell[k] + cell[k] >=
                           max(p[k] for p in places)
                           for k in range(2))

            if cell and inside(old) and not inside(new):
                return True
            u, v = extent(new)
            if not any(u <= a and v <= b for a, b in limits):
                u, v = extent(old)
                if any(u <= a and v <= b for a, b in limits):
                    return True
        return False

    def simplify(self, most, least, error):
        """collapses edges, the least error first: down to `most` triangles
        whatever it costs, and on to `least` while one costs at most `error`"""
        while self.count > least and (self.heap or (self.backing and self.count > most)):
            if not self.heap:
                self.backing = set()
                self.edges_of(range(len(self.node)), first=True)
                continue
            cost, g, h, vg, vh, stage, node, place = self.heap[0]
            if self.count <= most and cost > error:
                break
            heapq.heappop(self.heap)
            if self.version[g] != vg or self.version[h] != vh:
                continue
            gone = self.around[g] & self.around[h]
            if not gone:
                continue
            far = {k for t in gone for k in self.tris[t][0]}
            if (self.neighbours(g) & self.neighbours(h)) - far:
                continue
            # (a vertex of an open edge only along it)
            if g in self.open and h in self.open and h not in self.open[g]:
                continue
            places = [matrix_point(m[node], place) for m in self.turn_matrices]
            corners = self.moved_corners(g, h, gone, places)
            if corners is None:
                continue
            joins, moved, apart = corners
            lost = self.colour_lost(g, h, places[0])
            if any(taken > 0.0 and self.spots[spot][0] - taken < self.spots[spot][1] for spot, taken in lost.items()):
                continue
            if stage == 0 and (apart > 0.0 or self.strong):
                # the texture's error, now known: taken in its turn. Weighed
                # as the vertex's planes are (their quadric's trace)
                q = self.errors[g].get(node)
                r = self.errors[h].get(node)
                weight = (q[0] + q[4] + q[7] + r[0] + r[4] + r[7]) / 3.0
                size = self.texel_size(g, h)
                cost += weight * (apart * TEXEL_PIXELS * size) ** 2 + LOST * max(0.0, sum(lost.values()))
                heapq.heappush(self.heap, (cost, g, h, vg, vh, 1, node, place))
                continue
            stay = sorted((self.around[g] | self.around[h]) - gone)
            if self.too_wide(stay, joins, moved) or self.turned(stay, g, h, places):
                continue
            self.collapse(g, h, node, place, gone, places, joins, moved)
            for spot, taken in lost.items():
                self.spots[spot][0] -= taken
        return self

    def colour_lost(self, g, h, place):
        """{spot: the strongly coloured pixels a collapse takes away} (a thin
        light that closes costs no more than its two sides' planes otherwise)"""
        lost = {}
        for t in sorted(self.around[g] | self.around[h]):
            if t in self.strong:
                corners = self.tris[t][0]
                size = triangle_size(*(self.default[k] for k in corners))
                if not (g in corners and h in corners):
                    size -= triangle_size(*(place if k == g or k == h else self.default[k] for k in corners))
                spot = self.spot[t]
                lost[spot] = lost.get(spot, 0.0) + self.strong[t] * size
        return lost

    def texel_size(self, g, h):
        """a texel's side on the model around an edge, by its triangles"""
        most = 0.0
        for t in self.around[g] & self.around[h]:
            corners, uses, _ = self.tris[t]
            a, b = (self.default[k] for k in (g, h))
            u, v = (self.wedge[uses[corners.index(k)]] for k in (g, h))
            texels = math.sqrt((u[2] - v[2]) ** 2 + (u[3] - v[3]) ** 2) * ATLAS
            if texels > 0.5:
                most = max(most, math.sqrt(sum((p - q) ** 2 for p, q in zip(a, b))) / texels)
        return most

    def parts(self, count):
        """the model now: a (vertices, triangles) for each part"""
        out = [([], []) for _ in range(count)]
        index = {}
        for t in self.tris:
            if t is None:
                continue
            vertices, triangles = out[t[2]]
            tri = []
            for w in t[1]:
                if w not in index:
                    g, _, u, v, shade, normal = self.wedge[w]
                    index[w] = len(vertices)
                    vertices.append((self.node[g], self.place[g], (u, v), shade, normal))
                tri.append(index[w])
            triangles.append(tuple(tri))
        return out


def inverse_rows(m):
    """a model node's stored inverse (models.py matrix4x3: scale, forward,
    left, up, position) as rows"""
    scale, f, l, u, t = m
    return (f[0] * scale, l[0] * scale, u[0] * scale, f[1] * scale, l[1] * scale, u[1] * scale,
            f[2] * scale, l[2] * scale, u[2] * scale, t[0], t[1], t[2])


# the hash of the poses sampled of a model (sample_poses), by its animation
# graphs and its nodes' names. By map object: a map's caches end with it
POSES_OF = weakref.WeakKeyDictionary()
# the last models set up: a map's sets (the VIEW MODEL qualities, the 3-4
# players' lighter ones) simplify the same ones
PREPARED = weakref.WeakKeyDictionary()
PREPARED_MOST = 64


def simplified(xmap, defs, graphs, names, nodes_inverse, parts, most, least, error, held=()):
    """a geometry's parts [(vertices, triangles, texture spans or None,
    two-sided, solid, marks)] simplified together, as [(vertices, triangles)]; None
    where no animation of the graphs moves these nodes. held: the vertices
    [(node, place)] that stay as they are (gap_corners)"""
    if not any(p[1] for p in parts):
        return None
    known = POSES_OF.setdefault(xmap, {})
    key = tuple(g.index for g in graphs), tuple(names)

    def sampled():
        return sample_poses([AnimationGraph(xmap, g, defs) for g in graphs], names)

    if key not in known:
        poses = sampled()
        known[key] = digest(poses) if poses else None
    if known[key] is None:
        return None
    shapes = [(v, t, solid, marks) for v, t, _, _, solid, marks in parts]
    two_sided, limits, held = [p[3] for p in parts], [p[2] for p in parts], sorted(held)

    def make():
        prepared = PREPARED.setdefault(xmap, {})
        contents = digest(shapes, two_sided, known[key], nodes_inverse)
        shape = prepared.get(contents)
        if shape is None:
            while len(prepared) >= PREPARED_MOST:
                del prepared[next(iter(prepared))]
            shape = prepared[contents] = Shape(shapes, two_sided, sampled(), nodes_inverse)
        made = shape.copy()
        made.limits = limits
        if held:
            made.hold(held)
        return made.simplify(most, least, error).parts(len(parts))

    return kept("simplified", (shapes, two_sided, known[key], nodes_inverse, limits, most, least, error, held), make)


def outline_poses(xmap, defs, graph):
    """a weapon's graph's nodes by name and its poses: every OUTLINE_STEP
    frames of its animations (seen), one after the other"""
    known = OUTLINE_POSES.setdefault(xmap, {})
    if graph.index not in known:
        animated = AnimationGraph(xmap, graph, defs)
        frames = animated.seen()
        known[graph.index] = {name: n for n, name in reversed(list(enumerate(animated.names)))}, \
            [animated.pose(a, f) for a, f in frames[min(OUTLINE_STEP, len(frames)) // 2::OUTLINE_STEP]]
    return known[graph.index]


OUTLINE_POSES = weakref.WeakKeyDictionary()


def outlines(poses, names, triangles, k=OUTLINE_RESOLUTION):
    """what a model covers of the view in each of outline_poses (or
    idle_poses: `k` SCREEN): from its
    nodes' names and its triangles [([(node, place), ...], two-sided)]; None
    where the graph has not all its nodes (Halo draws no such model)"""
    place, poses = poses
    if not poses or any(name not in place for name in names):
        return None
    nodes = [place[name] for name in names]
    return [covered(triangles, [pose[n] for n in nodes], k) for pose in poses]


def together(one, other):
    """what two models cover (outlines)"""
    return [[a | b for a, b in zip(*rows)] for rows in zip(one, other)]


def open_pixels(whole, made):
    """the pixels of the one that the other leaves open, the mean of the
    poses (outlines): on a 4:3 screen, and on a wide one"""
    left = [a & ~b for rows in zip(whole, made) for a, b in zip(*rows)]
    return [sum(bin(row & columns).count("1") for row in left) * (SCREEN / OUTLINE_RESOLUTION) ** 2 / len(whole)
            for columns in (MIDDLE, -1)]


def idle_poses(xmap, defs, graph):
    """outline_poses' form, of GAP_POSES frames of the idle animation"""
    known = IDLE_POSES.setdefault(xmap, {})
    if graph.index not in known:
        animated = AnimationGraph(xmap, graph, defs)
        frames = animated.frames(animated.idle) if 0 <= animated.idle < len(animated.animations) else 0
        known[graph.index] = {name: n for n, name in reversed(list(enumerate(animated.names)))}, \
            [animated.pose(animated.idle, f) for f in range(0, frames, max(1, math.ceil(frames / GAP_POSES)))]
    return known[graph.index]


IDLE_POSES = weakref.WeakKeyDictionary()


def reached(rows, free, corners=0):
    """the places of `free` (rows of bits) that `rows`' touch, on and on: side
    by side, or by their `corners` (1) too"""
    def along(row, room):
        for turn in (int.__lshift__, int.__rshift__):
            step, run = 1, room
            while run:
                row |= run & turn(row, step)
                run &= turn(run, step)
                step *= 2
        return row

    rows = [along(row & room, room) for row, room in zip(rows, free)]
    order = list(zip(range(1, len(rows)), range(len(rows) - 1)))
    order += [(b, a) for a, b in reversed(order)]
    more = True
    while more:
        more = False
        for y, near in order:
            touched = rows[near]
            if corners:
                touched |= touched << 1 | touched >> 1
            if touched & free[y] & ~rows[y]:
                rows[y] = along(rows[y] | touched & free[y], free[y])
                more = True
    return rows


def largest(rows):
    """(the pixels of the largest group of set bits, its rows)"""
    best, left = (0, [0] * len(rows)), rows
    while any(left):
        y = next(y for y, row in enumerate(left) if row)
        group = reached([row & -row if k == y else 0 for k, row in enumerate(left)], left, 1)
        best = max(best, (sum(bin(row).count("1") for row in group), group), key=lambda g: g[0])
        left = [a & ~b for a, b in zip(left, group)]
    return best


def widened(rows):
    """the bits set in `rows` or beside one"""
    rows = [row | row << 1 | row >> 1 for row in rows]
    return [a | b | c for a, b, c in zip([0] + rows, rows, rows[1:] + [0])]


def gaps(whole, made):
    """what a model leaves open (both: covered) within its outline, on a 4:3
    screen and on a wide one: [(pixels of the largest gap, its rows)] of those
    all round closed, and of those the screen's sides or bottom close: the
    background seen through the model"""
    out = []
    height, width = len(whole), int(2 * OUTLINE_X * SCREEN)
    for side in (int((OUTLINE_X - 0.7) * SCREEN), 0):
        view = (1 << width - side) - (1 << side)
        free = [~row & view for row in made]
        for sides in (view & ~(view >> 1) | view & ~(view << 1), 0):
            edge = [free[0]] + [row & sides for row in free[1:-1]] + [free[-1] if sides else 0]
            out.append(largest([a & b & ~c for a, b, c in zip(whole, free, reached(edge, free))]))
    return out


def lump(whole, made):
    """the largest piece, as gaps', of `whole` that a model lacks (both:
    covered), wherever it is; what is thinner than LUMP_THICK pixels does not
    count"""
    full = (1 << int(2 * OUTLINE_X * SCREEN)) - 1
    # (past the view's edges it goes on)
    kept = [full & ~(a & ~b) for a, b in zip(whole, made)]
    for _ in range(LUMP_THICK // 2):
        kept = widened(kept)
    gone = [full & ~row for row in kept]
    for _ in range(LUMP_THICK // 2):
        gone = widened(gone)
    return largest([row & full for row in gone])


def lights(triangles, matrices):
    """the pixels (rows of bits, SCREEN a unit of tangent) where a pose shows
    a surface that glows (a triangle's third member) and nothing before it"""
    rows = covered([t for t in triangles if t[2]], matrices, SCREEN)
    if not any(rows):
        return rows
    nearest = {}
    for t, y, first, last, piece in spans(triangles, matrices, SCREEN):
        bits = rows[y] & (1 << last) - (1 << first)
        if not bits:
            continue
        (x0, y0, w0), (x1, y1, w1), (x2, y2, w2) = piece
        area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
        across = ((w1 - w0) * (y2 - y0) - (w2 - w0) * (y1 - y0)) / area
        down = ((w2 - w0) * (x1 - x0) - (w1 - w0) * (x2 - x0)) / area
        while bits:
            x = (bits & -bits).bit_length() - 1
            bits &= bits - 1
            w = w0 + (x - x0) * across + (y - y0) * down
            if triangles[t][2]:
                w /= 1.0 - min(0.5, LIGHT_ON * w)
            if w > nearest.get((x, y), (0.0,))[0]:
                nearest[x, y] = w, triangles[t][2]
    rows = [0] * len(rows)
    for (x, y), (_, glows) in nearest.items():
        if glows:
            rows[y] |= 1 << x
    return rows


def light_spot(whole, shown, made):
    """the largest piece, as gaps', of what glows in a model (both: lights)
    within its outline, but not in the original, there or LIGHT_APART pixels
    beside it: a light behind what covered it"""
    for _ in range(LIGHT_APART):
        shown = widened(shown)
    return largest([a & b & ~c for a, b, c in zip(whole, made, shown)])


def model_gaps(source, triangles, matrices):
    """what a model lacks of its source in a pose: ([(pixels, rows) of its gaps
    and its light_spot, the rows only of those larger than GAP_CLOSE], the
    pixels of its lump)"""
    def outline():
        return covered(source, matrices, SCREEN), lights(source, matrices)

    def make():
        whole, lit = kept("outline", (source, matrices), outline)
        made = covered(triangles, matrices, SCREEN)
        found = gaps(whole, made) + [light_spot(whole, lit, lights(triangles, matrices))]
        return [(pixels, rows if pixels > GAP_CLOSE else []) for pixels, rows in found], lump(whole, made)[0]

    return kept("gaps", (source, triangles, matrices), make)


def gap_corners(gap, triangles, matrices):
    """the corners {(node, place)} of the source triangles nearest to the eye
    that cover a gap's rows in a pose: held (Shape.hold), they close it"""
    out = set()
    left = {y: row for y, row in enumerate(gap) if row}
    near = sorted(triangles, key=lambda t: sum(matrix_point(matrices[n], place)[0] for n, place in t[0]))
    for triangle in near:
        if not left:
            break
        rows = {}
        for _, y, first, last, _ in spans([triangle], matrices, SCREEN):
            rows[y] = rows.get(y, 0) | (1 << last) - (1 << first)
        if any(left.get(y, 0) & row for y, row in rows.items()):
            out.update(triangle[0])
            left = {y: row for y, row in ((y, row & ~rows.get(y, 0)) for y, row in left.items()) if row}
    return out


def covered(triangles, matrices, k=OUTLINE_RESOLUTION):
    """the pixels (`k` a unit of tangent) triangles cover in a pose, a row an
    integer's bits"""
    rows = [0] * int(2 * OUTLINE_Y * k)
    for _, y, first, last, _ in spans(triangles, matrices, k):
        rows[y] |= (1 << last) - (1 << first)
    return rows


def spans(triangles, matrices, k):
    """the pixels each triangle covers in a pose, by row: (its index, the row,
    the first pixel and the one past the last, its corners there as (column,
    row, 1 / distance))"""
    width, height = int(2 * OUTLINE_X * k), int(2 * OUTLINE_Y * k)
    seen = {}
    for t, (corners, two_sided, *_) in enumerate(triangles):
        points = []
        for corner in corners:
            p = seen.get(corner)
            if p is None:
                p = seen[corner] = matrix_point(matrices[corner[0]], corner[1])
            points.append(p)
        for piece in in_front(*points) if min(p[0] for p in points) < NEAR else (points,):
            piece = [((OUTLINE_X - y / x) * k - 0.5, (OUTLINE_Y - z / x) * k - 0.5, 1.0 / x) for x, y, z in piece]
            (x0, y0, _), (x1, y1, _), (x2, y2, _) = piece
            area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
            if area >= 0.0 and not (area > 0.0 and two_sided):
                continue
            edges = [(a, b) if a[1] < b[1] else (b, a) for a, b in zip(piece, piece[1:] + piece[:1]) if a[1] != b[1]]
            for y in range(max(0, math.ceil(min(y0, y1, y2))), min(height, math.ceil(max(y0, y1, y2)))):
                xs = [a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) for a, b in edges if a[1] <= y < b[1]]
                if xs:
                    first, last = max(0, math.ceil(min(xs))), min(width, math.ceil(max(xs)))
                    if first < last:
                        yield t, y, first, last, piece


def fits(size, batches, before):
    """whether a model has no more bytes, and hardly more batches, than the
    (bytes, batches) `before`"""
    return size <= before[0] and batches <= max(before[1] + 1, before[1] * MORE_BATCHES[0] // MORE_BATCHES[1])


def no_worse(measure, before, most):
    """the triangles (about `most`) to leave a model so that it is in nothing
    worse than `before`: measure(most) gives the pixels it leaves open (each
    weapon's), its bytes and its batches, before those of the model made
    another way. More while it does not leave clearly less open, fewer where
    it is too large; 0 (the other way) where no number tried is good enough"""
    low = high = best = last = None
    for _ in range(TRIES):
        opened, size, batches = made = measure(most)
        small = fits(size, batches, before[1:])
        good = all(mine <= other + CLOSE for mine, other in zip(opened, before[0]))
        if small and good and (best is None or sum(opened) < best[0]):
            best = sum(opened), most
        clearly = good and sum(opened) <= sum(before[0]) * CLEARLY
        # (the same model again: another number changes nothing more)
        if small and clearly or not (small or clearly or low) or made == last:
            break
        last = made
        if small:
            low = most
        else:
            high = most
        most = (low + high) // 2 if low and high else most * 9 // 8 if small else most * 8 // 9
        if most in (low, high):
            break
    return best[1] if best else 0


def cover(boxes, spans):
    """few groups of boxes (x0, y0, x1, y1), each group within one of the
    spans (width, height): [[box, ...], ...]. Every box fits one alone"""
    def reach(low, high, span):
        """the boxes (bits) from each low edge on that end within the span of
        it"""
        ends = sorted(range(len(boxes)), key=lambda i: boxes[i][high])
        before = [0]
        for i in ends:
            before.append(before[-1] | 1 << i)
        ends = [boxes[i][high] for i in ends]
        out, bits, starts = set(), 0, {}
        for i, b in enumerate(boxes):
            starts[b[low]] = starts.get(b[low], 0) | 1 << i
        for start in sorted(starts, reverse=True):
            bits |= starts[start]
            out.add(bits & before[bisect.bisect_right(ends, span, key=lambda end: end - start)])
        return out

    windows = set()
    for w, h in spans:
        across, down = reach(0, 2, w), reach(1, 3, h)
        windows.update({a & d for a in across for d in down})
    windows.discard(0)
    # the window that holds the most of what is left, again and again (what a
    # window holds of it only shrinks: one still first once counted again is it)
    left = (1 << len(boxes)) - 1
    heap = [(-window.bit_count(), window) for window in windows]
    heapq.heapify(heap)
    out = []
    # (what windows hold of what is left: of those that hold the same, the least
    # number is always the one taken)
    held = {}
    while left:
        count, window = heap[0]
        mine = window & left
        now = (-mine.bit_count(), window)
        if now[0] != count:
            if held.setdefault(mine, window) < window or not mine:
                heapq.heappop(heap)
                continue
            held[mine] = window
            if now > heap[0]:
                heapq.heapreplace(heap, now)
                continue
        out.append([i for i in range(len(boxes)) if mine >> i & 1])
        left &= ~window
        held = {}
    return out


def islands(corners):
    """the triangles (their corners' indices) in groups that share corners"""
    parent = {}

    def root(i):
        while parent.setdefault(i, i) != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a, b, c in corners:
        parent[root(b)] = root(a)
        parent[root(c)] = root(a)
    out = {}
    for i, tri in enumerate(corners):
        out.setdefault(root(tri[0]), []).append(i)
    return list(out.values())


def tight(boxes, spans):
    """boxes in groups that save the most area: two groups become one while
    their common box, margins and all, is no larger than theirs together"""
    def area(b):
        return (b[2] - b[0] + 3) * (b[3] - b[1] + 3)

    def offer(i, j, a, b):
        """two groups that lie no further apart than their margins (else
        nothing is saved), and their boxes"""
        both = min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])
        saved = area(a) + area(b) - area(both)
        if saved >= 0 and any(both[2] - both[0] <= w - 2 and both[3] - both[1] <= h - 2 for w, h in spans):
            heapq.heappush(heap, (-saved, i, j))

    groups = {i: (b, [i]) for i, b in enumerate(boxes)}
    heap = []
    # (from left to right: those that do not end before the next begins)
    along = []
    for j in sorted(groups, key=lambda i: boxes[i][0]):
        b = boxes[j]
        x0, y0, _, y1 = b
        along = [i for i in along if x0 - boxes[i][2] <= 3]
        for i in along:
            a = boxes[i]
            if y0 - a[3] <= 3 and a[1] - y1 <= 3:
                offer(min(i, j), max(i, j), a, b)
        along.append(j)
    following = len(boxes)
    while heap:
        _, i, j = heapq.heappop(heap)
        if i not in groups or j not in groups:
            continue
        (a, mine), (b, more) = groups.pop(i), groups.pop(j)
        x0, y0, x1, y1 = both = min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])
        for k, (other, _) in groups.items():
            if x0 - other[2] <= 3 and other[0] - x1 <= 3 and y0 - other[3] <= 3 and other[1] - y1 <= 3:
                offer(k, following, other, both)
        groups[following] = both, mine + more
        following += 1
    return [sorted(members) for _, members in groups.values()]


def place(sizes, width, height, order):
    """the rectangles, in this order, that go into width x height (each at the
    free corner that leaves the least beside it): {index: (x, y)}"""
    free = [(0, 0, width, height)]
    out = {}
    for i in order:
        w, h = sizes[i]
        best = None
        for x, y, fw, fh in free:
            if w <= fw and h <= fh:
                rank = (min(fw - w, fh - h), max(fw - w, fh - h), y, x)
                if best is None or rank < best[0]:
                    best = (rank, x, y)
        if best is None:
            continue
        _, x, y = best
        out[i] = (x, y)
        cut = []
        for fx, fy, fw, fh in free:
            if x >= fx + fw or x + w <= fx or y >= fy + fh or y + h <= fy:
                cut.append((fx, fy, fw, fh))
                continue
            cut += [r for r in ((fx, fy, x - fx, fh), (x + w, fy, fx + fw - x - w, fh),
                                (fx, fy, fw, y - fy), (fx, y + h, fw, fy + fh - y - h)) if r[2] > 0 and r[3] > 0]
        cut = sorted(set(cut))
        free = [r for r in cut if not any(q != r and q[0] <= r[0] and q[1] <= r[1] and q[0] + q[2] >= r[0] + r[2]
                                          and q[1] + q[3] >= r[1] + r[3] for q in cut)]
    return out


def packed(boxes, corners, shapes):
    """triangles' boxes in an atlas (texels) packed into few textures of the
    shapes: [(width, height, [(triangles, (left, top, right, bottom) in the
    atlas, (x, y) in the texture), ...]), ...]. A piece of the atlas keeps its
    texels as they are, with one more all around for the filtering"""
    if not boxes:
        return []
    return kept("packed", (boxes, corners, shapes), lambda: packed_best(boxes, corners, shapes))


def packed_best(boxes, corners, shapes):
    """packed, of the ways tried the one with the fewest textures"""
    spans = [(w - 2, h - 2) for w, h in shapes]
    pieces = []
    for island in islands(corners):
        mine = [boxes[i] for i in island]
        size = (max(b[2] for b in mine) - min(b[0] for b in mine), max(b[3] for b in mine) - min(b[1] for b in mine))
        # (whole pixels: up to two texels more than its span)
        if any(size[0] <= w - 2 and size[1] <= h - 2 for w, h in spans):
            pieces.append(island)
        else:
            pieces += [[island[k] for k in group] for group in cover(mine, spans)]
    ways = [[(piece, None) for piece in way] for way in (cover(boxes, spans), pieces, tight(boxes, spans))]
    for w, h in shapes:
        # (the atlas cut into whole windows: what lies across their edges apart)
        cells, across = {}, []
        for i, (x0, y0, x1, y1) in enumerate(boxes):
            x, y = math.floor(x0 / w) * w, math.floor(y0 / h) * h
            if x1 <= x + w and y1 <= y + h:
                cells.setdefault((x, y, x + w, y + h), []).append(i)
            else:
                across.append(i)
        ways.append([(piece, cell) for cell, piece in sorted(cells.items())] +
                    [([across[k] for k in group], None) for group in cover([boxes[i] for i in across], spans)])
    best = None
    for pieces in ways:
        areas = []
        for piece, cell in pieces:
            mine = [boxes[i] for i in piece]
            areas.append(cell or (math.floor(min(b[0] for b in mine)) - 1, math.floor(min(b[1] for b in mine)) - 1,
                                  math.ceil(max(b[2] for b in mine)) + 1, math.ceil(max(b[3] for b in mine)) + 1))
        # (a piece as wide as a window: its left and top margins give way)
        for i, area in enumerate(areas):
            if not any(area[2] - area[0] <= w and area[3] - area[1] <= h for w, h in shapes):
                w, h = min(shapes, key=lambda s: max(0, area[2] - area[0] - s[0]) + max(0, area[3] - area[1] - s[1]))
                areas[i] = (max(area[0], area[2] - w), max(area[1], area[3] - h)) + area[2:]
        sizes = [(x1 - x0, y1 - y0) for x0, y0, x1, y1 in areas]
        for rank in (lambda s: s[0] * s[1], lambda s: max(s), lambda s: s[0], lambda s: s[1]):
            left = sorted(range(len(pieces)), key=lambda i: (-rank(sizes[i]), i))
            textures = []
            while left:
                tries = [(w, h, place(sizes, w, h, left)) for w, h in shapes]
                w, h, at = max(tries, key=lambda t: sum(sizes[i][0] * sizes[i][1] for i in t[2]))
                left = [i for i in left if i not in at]
                right, bottom = (max(at[i][k] + sizes[i][k] for i in at) for k in range(2))
                w, h = (min(side, 1 << max(2, (used - 1).bit_length())) for side, used in ((w, right), (h, bottom)))
                textures.append((w, h, [(pieces[i][0], areas[i], at[i]) for i in sorted(at)]))
            size = (len(textures), sum(w * h for w, h, _ in textures))
            if best is None or size < best[0]:
                best = (size, textures)
    return best[1]


def texels_used(triangles, width, height):
    """by texel of a texture, whether a triangle (its corners' texels) shows
    it, or one within a texel of it does"""
    used = [False] * (width * height)
    for corners in triangles:
        (ax, ay), (bx, by), (cx, cy) = corners
        turn = 1.0 if (bx - ax) * (cy - ay) - (by - ay) * (cx - ax) >= 0.0 else -1.0
        sides = []
        for (x0, y0), (x1, y1) in ((corners[0], corners[1]), (corners[1], corners[2]), (corners[2], corners[0])):
            dx, dy = (x1 - x0) * turn, (y1 - y0) * turn
            sides.append((x0, y0, dx, dy, -math.sqrt(dx * dx + dy * dy)))
        for y in range(max(0, math.floor(min(ay, by, cy)) - 1), min(height, math.ceil(max(ay, by, cy)) + 1)):
            for x in range(max(0, math.floor(min(ax, bx, cx)) - 1), min(width, math.ceil(max(ax, bx, cx)) + 1)):
                if all(dx * (y + 0.5 - y0) - dy * (x + 0.5 - x0) >= least for x0, y0, dx, dy, least in sides):
                    used[y * width + x] = True
    return used


def batch_order(nodes, triangles, cache):
    """the triangles in the order that fills a batch of the vertex cache
    best: each next the first of those that add the fewest slots (a node's
    vertices are loaded in pairs, a load each node)"""
    triangles = list(triangles)
    users = {}
    for t, tri in enumerate(triangles):
        for i in tri:
            users.setdefault(i, []).append(t)
    # the triangles left by what they would load, ((node, vertices), ...):
    # alike, they cost alike, and the first of them is the one to take
    kinds, alike = [], {}

    def kind_of(tri):
        fresh = {}
        for i in {*tri} - loaded:
            fresh[nodes[i]] = fresh.get(nodes[i], 0) + 1
        return tuple(sorted(fresh.items()))

    loaded = set()
    for t, tri in enumerate(triangles):
        kinds.append(kind_of(tri))
        alike.setdefault(kinds[t], []).append(t)
    out = []
    have = {}
    used = 0
    while len(out) < len(triangles):
        best = None
        for kind in list(alike):
            first = alike[kind]
            while first and kinds[first[0]] != kind:
                heapq.heappop(first)
            if not first:
                del alike[kind]
                continue
            slots = new = count = 0
            for node, more in kind:
                count += more
                here = have.get(node, 0)
                slots += (here + more + 1) // 2 * 2 - (here + 1) // 2 * 2
                new += not here
            cost = slots + 2 * new, count, first[0]
            if best is None or cost < best[0]:
                best = cost, slots, kind
        (_, _, t), slots, kind = best
        if out and used + slots > cache:
            break
        used += slots
        for node, more in kind:
            have[node] = have.get(node, 0) + more
        out.append(t)
        kinds[t] = None
        more = {*triangles[t]} - loaded
        loaded |= more
        for other in sorted({o for i in more for o in users[i]}):
            if kinds[other] is not None:
                kinds[other] = kind_of(triangles[other])
                heapq.heappush(alike.setdefault(kinds[other], []), other)
    return [triangles[t] for t in out] + [tri for t, tri in enumerate(triangles) if kinds[t] is not None]
