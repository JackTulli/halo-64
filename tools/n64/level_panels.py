"""A level's panels: thin surfaces a little in front of a parallel surface
that faces the same way -- Boarding Action's dark wall panels, ladders and
floor plates, 1/64 to 1/16 unit out from its pale walls; a few on Chiron
TL-34, Wizard and others. Halo draws them with a 24-bit depth buffer, and
they stay in front at any distance. The N64's depth is a whole step a
vertex (tiny3d), about d^2 / 2048 units at d units from the eye (0.16 at
18): far away the gap is lost, the vertices' rounding picks which surface
is in front, and the choice changes as the eye moves -- the panels flicker
and break up.

Here (draw_nearer) each panel triangle goes into batches of its own under a
copy of its material marked MATERIAL_NEARER, which the renderer draws a few
depth steps nearer (n64_render.c draw_level); a panel on a panel one layer
nearer again. Only the render geometry's materials change: the collision,
the tags and the map's image are not read or written here.

The triangles are LevelBuilder.build's surface_info: by BSP surface, a list
of (material, v0, v1, v2), each vertex (position, normal, (u, v), colour,
lightmap or None), front faces counter-clockwise."""

import math

# a panel drawn nearer, in layers: the renderer draws a material with these
# bits (1-3 times MATERIAL_NEARER) that many layers nearer (n64_render.c
# draw_level). They are the model flags MATERIAL_CHANGE_COLOR and
# MATERIAL_GLOW (level.py), which no level material has
MATERIAL_NEARER = 16
MATERIAL_NEARER_LAYERS = 0x30
# the Custom Edition cartridge's maps get their panels too (LevelBuilder.custom;
# 13 of the 19 pack maps would change). Off: they convert byte for byte as
# before, and only the Multiplayer and PC Expansion levels change
CUSTOM_EDITION_PANELS = False

# a panel's gap to the surface behind it (world units): at most PANEL_GAP
# at any vertex -- Halo's are 1/64 to 1/16 (and ~0.09 on Boarding Action's
# floor marks); at 1/8, 4 depth steps are lost past ~30 units -- and at least
# PANEL_MIN_GAP on average (a bevelled panel touches its wall along an
# edge); no vertex behind the wall. Closer than that the two are one surface (left
# as they are)
PANEL_GAP = 0.125
PANEL_MIN_GAP = 1.0 / 512
# facing the way its wall faces: the normals' cosine at least (a bevel's
# corner pieces, one vertex 1/32 out and two on the wall, lean up to ~70
# degrees; a face across the wall -- a side face -- overlaps it in nothing:
# find_sides)
PARALLEL = 0.3
# an overlap smaller than this (square units) is none
AREA_EPSILON = 1e-6


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _scale(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


class Plane:
    """a plane's 2D frame: an axis-aligned plane's own axes (exact for
    coordinates on the 1/64 grid), else any two at right angles; e1 x e2 is
    the normal, so a front face is counter-clockwise in 2D too"""

    def __init__(self, n, d):
        self.n, self.d = n, d
        axis = max(range(3), key=lambda k: abs(n[k]))
        if abs(abs(n[axis]) - 1.0) < 1e-9:
            sign = 1.0 if n[axis] > 0 else -1.0
            u, v = (axis + 1) % 3, (axis + 2) % 3
            e1 = [0.0, 0.0, 0.0]
            e2 = [0.0, 0.0, 0.0]
            e1[u] = 1.0
            e2[v] = sign
            self.e1, self.e2 = tuple(e1), tuple(e2)
            self.origin = tuple(sign * d if k == axis else 0.0 for k in range(3))
        else:
            helper = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
            e1 = _cross(helper, n)
            length = math.sqrt(_dot(e1, e1))
            self.e1 = _scale(e1, 1.0 / length)
            self.e2 = _cross(n, self.e1)
            self.origin = _scale(n, d)

    def flat(self, p):
        q = _sub(p, self.origin)
        return (_dot(q, self.e1), _dot(q, self.e2))

    def point(self, f):
        return _add(self.origin, _add(_scale(self.e1, f[0]), _scale(self.e2, f[1])))


def _area(poly):
    total = 0.0
    for i in range(len(poly)):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % len(poly)]
        total += x0 * y1 - x1 * y0
    return total / 2


def _side(a, b, p):
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def _clip(poly, a, b):
    """the part of a convex polygon left of a -> b (on the line kept)"""
    if not poly:
        return []
    length = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
    sides = [_side(a, b, p) / length for p in poly]
    if all(s >= -1e-9 for s in sides):
        return list(poly)
    if all(s <= 1e-9 for s in sides):
        return []
    out = []
    for i in range(len(poly)):
        p, q = poly[i], poly[(i + 1) % len(poly)]
        sp, sq = sides[i], sides[(i + 1) % len(poly)]
        if sp >= -1e-9:
            out.append(p)
        if (sp > 1e-9 and sq < -1e-9) or (sp < -1e-9 and sq > 1e-9):
            t = sp / (sp - sq)
            out.append((p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t))
    return out


def _intersection(poly, tri):
    for i in range(3):
        poly = _clip(poly, tri[i], tri[(i + 1) % 3])
        if not poly:
            break
    return poly


class _Triangle:
    __slots__ = ("s", "k", "material", "v", "n", "d", "lo", "hi", "area")


def _triangles(surface_info):
    out = []
    for s, triangles in enumerate(surface_info):
        for k, t in enumerate(triangles or ()):
            p0, p1, p2 = t[1][0], t[2][0], t[3][0]
            c = _cross(_sub(p1, p0), _sub(p2, p0))
            length = math.sqrt(_dot(c, c))
            if length < 1e-9:
                continue
            tri = _Triangle()
            tri.s, tri.k, tri.material, tri.v = s, k, t[0], t[1:]
            tri.n = _scale(c, 1.0 / length)
            tri.d = _dot(tri.n, p0)
            tri.lo = tuple(min(p0[i], p1[i], p2[i]) for i in range(3))
            tri.hi = tuple(max(p0[i], p1[i], p2[i]) for i in range(3))
            tri.area = length / 2
            out.append(tri)
    return out


def _cells(lo, hi, margin):
    a = [int(math.floor(lo[k] - margin)) for k in range(3)]
    b = [int(math.floor(hi[k] + margin)) for k in range(3)]
    for x in range(a[0], b[0] + 1):
        for y in range(a[1], b[1] + 1):
            for z in range(a[2], b[2] + 1):
                yield (x, y, z)


class Panels:
    """the level's panels (find): each panel triangle's walls -- the parallel
    surfaces behind it, facing the same way, that it overlaps"""

    def __init__(self, surface_info):
        self.surface_info = surface_info
        self.triangles = _triangles(surface_info)
        # panel triangle -> [(wall triangle, gap, overlap area)]
        self.walls = {}
        self.find()
        # a panel's side faces: side triangle -> its panel triangle
        self.sides = {}
        self.find_sides()

    def find(self):
        # (the triangles by the unit cubes their boxes touch: a panel's
        # walls are within PANEL_GAP of it)
        grid = {}
        for t in self.triangles:
            for c in _cells(t.lo, t.hi, 0.0):
                grid.setdefault(c, []).append(t)
        for t in self.triangles:
            found = []
            seen = set()
            for c in _cells(t.lo, t.hi, PANEL_GAP):
                for u in grid.get(c, ()):
                    if id(u) in seen:
                        continue
                    seen.add(id(u))
                    if u is t or u.s == t.s or _dot(t.n, u.n) < PARALLEL:
                        continue
                    if any(t.lo[i] > u.hi[i] + PANEL_GAP or u.lo[i] > t.hi[i] + PANEL_GAP for i in range(3)):
                        continue
                    gaps = [_dot(u.n, v[0]) - u.d for v in t.v]
                    if min(gaps) < -PANEL_MIN_GAP or sum(gaps) < 3 * PANEL_MIN_GAP or max(gaps) > PANEL_GAP:
                        continue
                    plane = Plane(u.n, u.d)
                    tri = [plane.flat(v[0]) for v in u.v]
                    poly = [plane.flat(v[0]) for v in t.v]
                    overlap = _intersection(poly, tri)
                    area = _area(overlap) if len(overlap) >= 3 else 0.0
                    if area > AREA_EPSILON:
                        found.append((u, sum(gaps) / 3, area))
            if found:
                self.walls[t] = found

    def find_sides(self):
        """the faces along a panel's edges that stand in the gap between it
        and its wall -- a raised plate's or a ladder rail's sides, a bevel:
        seen slanted, they are as close to the wall behind them as the panel
        is, and break up the same way"""
        at = {}
        for t in self.triangles:
            for v in t.v:
                at.setdefault(_vkey(v[0]), []).append(t)
        root = {t: t for t in self.walls}
        frontier = list(self.walls)
        for _ in range(2):
            found = []
            for t in frontier:
                r = root[t]
                wall = self.walls[r][0][0]
                top = max(_dot(wall.n, v[0]) - wall.d for v in r.v)
                near = {id(u): u for v in t.v for u in at.get(_vkey(v[0]), ())}
                for u in near.values():
                    # (not one parallel to the face it joins, unless that is
                    # a side face and this its other half: a side split along
                    # its diagonal, standing across the panel all the same)
                    if u is t or u in self.walls or u in self.sides or \
                            (abs(_dot(u.n, t.n)) > 0.9 and abs(_dot(u.n, r.n)) > 0.9):
                        continue
                    heights = [_dot(wall.n, v[0]) - wall.d for v in u.v]
                    if min(heights) < -PANEL_MIN_GAP or max(heights) > top + PANEL_MIN_GAP:
                        continue
                    # (a face lying on the wall is the wall, not a side:
                    # beside a steep panel it was taken, and cut away whole)
                    if max(heights) < PANEL_MIN_GAP:
                        continue
                    if not _edge_along(u, t):
                        continue
                    self.sides[u] = r
                    root[u] = r
                    found.append(u)
            frontier = found


def _vkey(p):
    return (round(p[0] * 64), round(p[1] * 64), round(p[2] * 64))


def _edge_along(u, t):
    """an edge of u lies along an edge of t (on its line, overlapping it)"""
    for i in range(3):
        a, b = t.v[i][0], t.v[(i + 1) % 3][0]
        d = _sub(b, a)
        length2 = _dot(d, d)
        if length2 < 1e-12:
            continue
        for k in range(3):
            c, e = u.v[k][0], u.v[(k + 1) % 3][0]
            sc, se = _dot(_sub(c, a), d) / length2, _dot(_sub(e, a), d) / length2
            if math.dist(c, _add(a, _scale(d, sc))) > 1e-4 or math.dist(e, _add(a, _scale(d, se))) > 1e-4:
                continue
            if (min(1.0, max(sc, se)) - max(0.0, min(sc, se))) * math.sqrt(length2) > 1e-4:
                return True
    return False


def nearer_layers(panels, triangles):
    """each panel triangle drawn nearer: its layer, 1 + the layer of a
    nearer panel it lies on (a mark on a panel on a wall: 2)"""
    chosen = set(triangles)
    layers = {}

    def layer(t):
        if t not in layers:
            # (0 while it is worked out: two leaning panels each a little in
            # front of the other end the chain there)
            layers[t] = 0
            if t in panels.sides and panels.sides[t] in chosen:
                # (a side face: its panel's)
                layers[t] = layer(panels.sides[t])
            else:
                layers[t] = 1 + max((layer(u) for u, gap, area in panels.walls.get(t, ()) if u in chosen),
                                    default=0)
        return layers[t]
    for t in triangles:
        layer(t)
    # (a side face worked out while its panel's layer was still 0 -- the
    # chain above -- takes its panel's own: drawn with it, in its batches)
    for t in triangles:
        if t in panels.sides and panels.sides[t] in chosen:
            layers[t] = layers[panels.sides[t]]
    return layers


def draw_nearer(surface_info, panels, triangles, can_be_nearer, nearer_material):
    """the panel triangles given drawn nearer (in place): their material's
    copy for their layer (nearer_layers; batches of their own). Returns
    {layer: triangle count}"""
    chosen = [t for t in triangles if can_be_nearer(t.material) and
              (t not in panels.sides or can_be_nearer(panels.sides[t].material))]
    counts = {}
    for t, layer in nearer_layers(panels, chosen).items():
        info = surface_info[t.s][t.k]
        surface_info[t.s][t.k] = (nearer_material(t.material, layer),) + info[1:]
        counts[layer] = counts.get(layer, 0) + 1
    return counts
