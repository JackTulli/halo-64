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
nearer again. A blended picture on a wall (Gephyrophobia's strips of light) is
a panel too, up to PICTURE_LAYERS nearer. Only the render geometry's materials
change: the collision, the tags and the map's image are not read or written
here.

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
# A panel drawn nearer is drawn over whatever lies within those depth
# steps in front of it, too, where it runs on behind another surface: Ice
# Fields' corner panels pass 0.22 unit behind the wall beside each base's
# doors, and from 6 to 30 units the wall lost the part in front of them (a
# dark block in the lit doorway). A step is about d^2 / 2048 units d units
# from the eye, so the reach grows with the distance, and the part drawn
# over shrinks on the screen. A panel is drawn only as many layers nearer
# as keeps every such part under HIDDEN_PIXELS wide (its narrowest width)
# from any view up to SEEN_FROM units away that a player can have in a
# game (hidden_caps; level_eyes.py): a panel's edge tucked under a floor
# or into a corner shows at most a line that thin
SEEN_FROM = 40.0
# the views' distances tried, and the pixels a unit is wide a unit away
# (the middle of a 320-pixel view 70 degrees wide)
SEEN_AT = (5.0, 7.5, 10.0, 13.0, 16.0, 20.0, 25.0, 32.0, 40.0)
PIXELS_A_UNIT = 228.0
HIDDEN_PIXELS = 3.0
# depth steps a layer (n64_render.c NEARER_STEPS), and the most layers
# (MATERIAL_NEARER_LAYERS' two bits: level.py fix_panels)
NEARER_STEPS = 2
LAYERS = 3
# a blended picture's layers over a wall it lies flat on once both are on the
# writer's grid, or over natural ground (level.py fix_panels; one that still
# stands out of its wall: 1)
PICTURE_LAYERS = 2
# ... at least this share of it on opaque walls (Gephyrophobia's strips: .85
# and more)
PICTURE_COVERED = .5
# in front of a plane, behind it: by more than this (world units)
CLEAR = 1.0 / 256
# the view directions tried (hidden_caps): even over the sphere
VIEWS = 96
# two triangles sharing an edge are on one plane: their normals' cosine
# at least (assemblies)
COPLANAR = 0.9999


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


def nearer_layers(panels, triangles, caps=None, placed=None, lift=None):
    """each panel triangle drawn nearer: its layer, 1 + the layer of a
    nearer panel it lies on (a mark on a panel on a wall: 2); none above
    its cap (caps: triangle -> highest layer; 0: not nearer), and the
    panels under a capped one lower still, so it stays in front of them.
    placed: the layers of panels drawn nearer before (draw_nearer);
    lift(triangle): a panel's layers over what it lies on (None: 1)"""
    chosen = set(triangles)
    placed = placed or {}
    caps = dict(caps or ())
    # (a panel's cap less one is the cap of the panels it lies on: else a
    # panel drawn nearer than one capped on it covers it; 0 stays 0, the two
    # then as before)
    frontier = list(caps)
    while frontier:
        t = frontier.pop()
        below = max(caps[t] - 1, 0)
        for u, gap, area in panels.walls.get(t, ()):
            if u in chosen and caps.get(u, 4) > below:
                caps[u] = below
                frontier.append(u)
    layers = {}

    def layer(t):
        if t not in layers:
            # (0 while it is worked out: two leaning panels each a little in
            # front of the other end the chain there)
            layers[t] = 0
            if t in panels.sides and panels.sides[t] in chosen:
                # (a side face: its panel's, or its own cap)
                layers[t] = min(layer(panels.sides[t]), caps.get(t, 4))
            else:
                under = max((layer(u) if u in chosen else placed.get(u, 0)
                             for u, gap, area in panels.walls.get(t, ())), default=0)
                layers[t] = min(under + (lift(t) if lift else 1), caps.get(t, 4))
        return layers[t]
    for t in triangles:
        layer(t)
    # (a side face worked out while its panel's layer was still 0 -- the
    # chain above -- takes its panel's own: drawn with it, in its batches)
    for t in triangles:
        if t in panels.sides and panels.sides[t] in chosen:
            layers[t] = min(layers[panels.sides[t]], caps.get(t, 4))
    return layers


def assemblies(panels, layers):
    """the triangles drawn nearer (layers > 0) in assemblies: a panel's
    face (triangles on one plane joined by a shared edge: a panel's two
    halves) and the nearer panels it lies on (panels.walls: a piece on a
    stacked panel and the panel under it); a side face's triangles on one
    plane apart (a side face follows its panel: same_layers). Two
    triangles that meet at an angle along an edge are left apart: no view
    sees one through the other. draw_nearer moves an assembly as one
    -> {triangle: assembly number}"""
    nearer = [t for t, layer in layers.items() if layer > 0]
    parent = {t: t for t in nearer}

    def root(t):
        while parent[t] is not t:
            parent[t] = parent[parent[t]]
            t = parent[t]
        return t

    def join(a, b):
        a, b = root(a), root(b)
        if a is not b:
            parent[a] = b
    edges = {}
    for t in nearer:
        keys = [_vkey(v[0]) for v in t.v]
        for i in range(3):
            edges.setdefault(frozenset((keys[i], keys[(i + 1) % 3])), []).append(t)
    for shared in edges.values():
        for i, t in enumerate(shared):
            for u in shared[i + 1:]:
                if _dot(t.n, u.n) > COPLANAR and (t in panels.sides) == (u in panels.sides):
                    join(t, u)
    for t in nearer:
        for u, gap, area in panels.walls.get(t, ()):
            if u in parent and u not in panels.sides:
                join(t, u)
    numbers = {}
    return {t: numbers.setdefault(id(root(t)), len(numbers)) for t in nearer}


def _clip_plane(poly, n, d, limit):
    """the part of a convex polygon (3D) where n.p - d >= limit"""
    if not poly:
        return []
    values = [_dot(n, p) - d - limit for p in poly]
    if all(v >= 0 for v in values):
        return list(poly)
    out = []
    for i, p in enumerate(poly):
        q, a, b = poly[(i + 1) % len(poly)], values[i], values[(i + 1) % len(poly)]
        if a >= 0:
            out.append(p)
        if (a > 0 and b < 0) or (a < 0 and b > 0):
            out.append(_add(p, _scale(_sub(q, p), a / (a - b))))
    return out if len(out) >= 3 else []


def _width(poly):
    """a convex polygon's narrowest width (3D, on its plane)"""
    best = math.inf
    for i in range(len(poly)):
        a, e = poly[i], _sub(poly[(i + 1) % len(poly)], poly[i])
        length = math.sqrt(_dot(e, e))
        if length < 1e-9:
            continue
        best = min(best, max(math.sqrt(_dot(c, c)) / length for c in (_cross(e, _sub(p, a)) for p in poly)))
    return best if best < math.inf else 0.0


def _segment_distance(p0, p1, q0, q1):
    """the distance between segments p0-p1 and q0-q1"""
    d1, d2, r = _sub(p1, p0), _sub(q1, q0), _sub(p0, q0)
    a, e, f = _dot(d1, d1), _dot(d2, d2), _dot(d2, r)
    if a < 1e-12 and e < 1e-12:
        return math.dist(p0, q0)
    if a < 1e-12:
        s, t = 0.0, min(1.0, max(0.0, f / e))
    else:
        c = _dot(d1, r)
        if e < 1e-12:
            s, t = min(1.0, max(0.0, -c / a)), 0.0
        else:
            b = _dot(d1, d2)
            denominator = a * e - b * b
            s = min(1.0, max(0.0, (b * f - c * e) / denominator)) if denominator > 1e-12 else 0.0
            t = (b * s + f) / e
            if t < 0.0:
                s, t = min(1.0, max(0.0, -c / a)), 0.0
            elif t > 1.0:
                s, t = min(1.0, max(0.0, (b - c) / a)), 1.0
    return math.dist(_add(p0, _scale(d1, s)), _add(q0, _scale(d2, t)))


def _inside(p, poly, n):
    """whether p (on the convex polygon's plane, normal n) lies in it"""
    sign = 0
    for i in range(len(poly)):
        side = _dot(n, _cross(_sub(poly[(i + 1) % len(poly)], poly[i]), _sub(p, poly[i])))
        if abs(side) < 1e-12:
            continue
        if sign and (side > 0) != (sign > 0):
            return False
        sign = side
    return True


def _normal(poly):
    n = (0.0, 0.0, 0.0)
    for i in range(1, len(poly) - 1):
        n = _add(n, _cross(_sub(poly[i], poly[0]), _sub(poly[i + 1], poly[0])))
    length = math.sqrt(_dot(n, n))
    return _scale(n, 1.0 / length) if length > 1e-12 else None


def _distance(a, b):
    """the distance between two convex polygons (3D)"""
    best = math.inf
    for x, y in ((a, b), (b, a)):
        n = _normal(y)
        for i in range(len(x)):
            p, q = x[i], x[(i + 1) % len(x)]
            for k in range(len(y)):
                best = min(best, _segment_distance(p, q, y[k], y[(k + 1) % len(y)]))
            if n is None:
                continue
            # (a vertex over the other's face; an edge through it)
            h = _dot(n, _sub(p, y[0]))
            if _inside(_sub(p, _scale(n, h)), y, n):
                best = min(best, abs(h))
            g = _dot(n, _sub(q, y[0]))
            if (h > 0) != (g > 0) and abs(h - g) > 1e-12:
                c = _add(p, _scale(_sub(q, p), h / (h - g)))
                if _inside(c, y, n):
                    return 0.0
    return best


def _views():
    out = []
    for i in range(VIEWS):
        z = 1.0 - (2.0 * i + 1.0) / VIEWS
        r = math.sqrt(max(0.0, 1.0 - z * z))
        a = i * math.pi * (3.0 - math.sqrt(5.0))
        out.append((r * math.cos(a), r * math.sin(a), z))
    return out


_VIEW_DIRECTIONS = _views()


def _convex_clip(poly, clip):
    """a 2D convex polygon's part inside another (counter-clockwise)"""
    for i in range(len(clip)):
        poly = _clip(poly, clip[i], clip[(i + 1) % len(clip)])
        if len(poly) < 3:
            return []
    return poly


def _width2(poly):
    """a 2D convex polygon's narrowest width"""
    best = math.inf
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        if length < 1e-9:
            continue
        best = min(best, max(abs(_side(a, b, q)) / length for q in poly))
    return best if best < math.inf else 0.0


def _hidden_pixels(p, hidden, front, n, d, steps, possible=None):
    """the widest (narrowest width, pixels) part of a surface (front: its
    part in front of panel p's plane; n, d: its plane) that panel p's part
    behind it (hidden) is drawn over, the panel steps depth steps nearer:
    from the view directions that see both faces, at SEEN_AT's distances,
    and only from where a view can be in a game (possible(eyes): the
    part's eyes, a polygon; None: from anywhere). Seen along v,
    a point of the surface is covered where the panel lies behind it
    within the steps' reach, d^2 / 2048 units a step"""
    best = 0.0
    for v in _VIEW_DIRECTIONS:
        pv, sv = _dot(p.n, v), _dot(n, v)
        if pv > -0.15 or sv > -0.15:
            continue
        helper = (1.0, 0.0, 0.0) if abs(v[0]) < 0.9 else (0.0, 1.0, 0.0)
        e1 = _cross(helper, v)
        e1 = _scale(e1, 1.0 / math.sqrt(_dot(e1, e1)))
        e2 = _cross(v, e1)

        def flat(poly):
            out = [(_dot(q, e1), _dot(q, e2)) for q in poly]
            return out if _area(out) > 0 else out[::-1]
        region = _convex_clip(flat(hidden), flat(front))
        if not region:
            continue
        # (the gap along v from the surface to the panel at a point x of the
        # view's plane: t_panel(x) - t_surface(x), each t = (d - n.x) / n.v)
        g0 = p.d / pv - d / sv
        g1 = _dot(n, e1) / sv - _dot(p.n, e1) / pv
        g2 = _dot(n, e2) / sv - _dot(p.n, e2) / pv
        for distance in SEEN_AT:
            reach = steps * distance * distance / 2048.0
            # (the part where gap <= reach: g1 x + g2 y <= reach - g0)
            inside = _clip_line(region, g1, g2, reach - g0)
            if not inside:
                continue
            pixels = PIXELS_A_UNIT * _width2(inside) / distance
            if pixels <= best:
                continue
            if possible is not None and pixels >= HIDDEN_PIXELS:
                # (the eyes: the part's points on the panel's plane,
                # distance units back along v -- a polygon)
                eyes = []
                for x, y in inside:
                    q = _add(_scale(e1, x), _scale(e2, y))
                    eyes.append(_add(q, _scale(v, (p.d - _dot(p.n, q)) / pv - distance)))
                if not possible(eyes):
                    continue
            best = pixels
    return best


def _clip_line(poly, a, b, c):
    """the part of a 2D convex polygon where a x + b y <= c"""
    values = [c - a * q[0] - b * q[1] for q in poly]
    if all(v >= 0 for v in values):
        return list(poly)
    out = []
    for i, q in enumerate(poly):
        r, x, y = poly[(i + 1) % len(poly)], values[i], values[(i + 1) % len(poly)]
        if x >= 0:
            out.append(q)
        if (x > 0 and y < 0) or (x < 0 and y > 0):
            t = x / (x - y)
            out.append((q[0] + (r[0] - q[0]) * t, q[1] + (r[1] - q[1]) * t))
    return out if len(out) >= 3 else []


def hidden_caps(panels, layers, occludes, two_sided, possible=None, placed=None):
    """the panel triangles that must be drawn fewer layers nearer: a
    surface in front of a part of the panel it hides, within the steps
    the panel is drawn nearer by, from SEEN_FROM units away -> {triangle:
    highest layer}. occludes(material): the material hides what is behind
    it (opaque or cut out); two_sided(material): both its faces drawn;
    possible(eyes): a view can be from one of a polygon of eyes in a game
    (None: anywhere); placed: the layers of panels drawn nearer before"""
    step = SEEN_FROM * SEEN_FROM / 2048.0
    placed = placed or {}
    cell = 2.0
    grid = {}
    for t in panels.triangles:
        if not occludes(t.material):
            continue
        for x in range(int(math.floor(t.lo[0] / cell)), int(math.floor(t.hi[0] / cell)) + 1):
            for y in range(int(math.floor(t.lo[1] / cell)), int(math.floor(t.hi[1] / cell)) + 1):
                for z in range(int(math.floor(t.lo[2] / cell)), int(math.floor(t.hi[2] / cell)) + 1):
                    grid.setdefault((x, y, z), []).append(t)
    caps = {}
    for p, layer in layers.items():
        layer = min(layer, LAYERS)
        if layer < 1:
            continue
        # (a side face is capped alone; neither it nor its panel covers
        # the panel's walls)
        root = panels.sides[p] if p in panels.sides and panels.sides[p] in layers else p
        own = {id(w) for w, gap, area in panels.walls.get(root, ())}
        poly = [v[0] for v in p.v]
        seen = set()
        r = NEARER_STEPS * layer * step
        lo, hi = _sub(p.lo, (r, r, r)), _add(p.hi, (r, r, r))
        for x in range(int(math.floor(lo[0] / cell)), int(math.floor(hi[0] / cell)) + 1):
            for y in range(int(math.floor(lo[1] / cell)), int(math.floor(hi[1] / cell)) + 1):
                for z in range(int(math.floor(lo[2] / cell)), int(math.floor(hi[2] / cell)) + 1):
                    for s in grid.get((x, y, z), ()):
                        if id(s) in seen:
                            continue
                        seen.add(id(s))
                        under = min(layers.get(s, placed.get(s, 0)), LAYERS)
                        if s is p or s is root or id(s) in own or under >= caps.get(p, layer) or \
                                any(s.lo[i] > hi[i] or s.hi[i] < lo[i] for i in range(3)):
                            continue
                        # (its part in front of the panel's plane; the
                        # panel's part behind its plane, which it hides from
                        # an eye in front of both)
                        front = _clip_plane([v[0] for v in s.v], p.n, p.d, CLEAR)
                        if not front:
                            continue
                        for sign in ((1.0, -1.0) if two_sided(s.material) else (1.0,)):
                            n, d = _scale(s.n, sign), s.d * sign
                            hidden = _clip_plane(poly, _scale(n, -1.0), -d, CLEAR)
                            allowed = caps.get(p, layer) - under
                            while hidden and allowed > 0:
                                # (first the bounds: the two parts within the
                                # reach from SEEN_FROM, their gap; a part no
                                # wider than the narrower, seen no nearer
                                # than where the reach first spans the gap)
                                steps = NEARER_STEPS * allowed
                                r = steps * step
                                near = _clip_plane(hidden, n, d, -r)
                                ahead = _clip_plane(front, _scale(p.n, -1.0), -p.d, -r)
                                if not near or not ahead:
                                    break
                                gap = _distance(near, ahead)
                                first = max(SEEN_AT[0], math.sqrt(gap * 2048.0 / steps))
                                if gap > r or PIXELS_A_UNIT * min(_width(near), _width(ahead)) / first < HIDDEN_PIXELS or \
                                        _hidden_pixels(p, hidden, front, n, d, steps, possible) < HIDDEN_PIXELS:
                                    break
                                allowed -= 1
                            if under + allowed < caps.get(p, layer):
                                caps[p] = under + allowed
    return caps


def same_layers(panels, base, group, caps):
    """base's layers with each assembly that holds a capped triangle moved
    down as one: by the most any of its triangles must go (caps) while
    every one of them stays nearer, else all of them back to layer 0; a
    side face no nearer than its panel. An assembly so keeps the panels'
    order, or is drawn as before: a stacked piece lowered alone onto the
    layer of the panel behind it fought it again in a band up to 9 pixels
    wide in the emulator (ares) seen along the wall 3.6 units away, and a
    panel refused one triangle at a time looked cut along its diagonal"""
    move = {}
    for t, cap in caps.items():
        if t in group and base[t] - cap > move.get(group[t], 0):
            move[group[t]] = base[t] - cap
    lowest = {}
    for t, g in group.items():
        lowest[g] = min(base[t], lowest.get(g, 4))
    for g in move:
        if move[g] >= lowest[g]:
            move[g] = LAYERS
    layers = {t: max(layer - move.get(group.get(t), 0), 0) for t, layer in base.items()}
    lowered = set()
    for t in layers:
        if t in panels.sides and panels.sides[t] in layers:
            layers[t] = min(layers[t], layers[panels.sides[t]])
        if t in panels.sides and t in group and layers[t] < base[t]:
            lowered.add(group[t])
    # (a side face lowered, with its panel or alone: its triangles on one
    # layer, the lowest any of them is on, or 0 if they were not on one)
    lowest, before = {}, {}
    for t, g in group.items():
        if g in lowered:
            lowest[g] = min(layers[t], lowest.get(g, 4))
            before.setdefault(g, set()).add(base[t])
    for t, g in group.items():
        if g in lowered:
            layers[t] = lowest[g] if len(before[g]) == 1 else 0
    return layers


def draw_nearer(surface_info, panels, triangles, can_be_nearer, nearer_material, occludes=None, two_sided=None,
                possible=None, placed=None, lift=None):
    """the panel triangles given drawn nearer (in place): their material's
    copy for their layer (nearer_layers; an assembly with a triangle that
    hidden_caps caps, when occludes is given, moved down as one:
    same_layers; batches of their own). possible(eyes): a view can be
    from one of them in a game (hidden_caps; None: from anywhere). placed:
    {triangle: layer} of the panels that a call before drew nearer -- these
    lie on them, and leave them as they are --; its own are added.
    lift(triangle): the layers over what a panel lies on (None: 1). Returns
    ({layer: triangle count}, the triangles moved down, those of them no
    longer nearer)"""
    chosen = [t for t in triangles if can_be_nearer(t.material) and
              (t not in panels.sides or can_be_nearer(panels.sides[t].material))]
    # (as drawn: at most LAYERS, so that two drawn on one layer move as one)
    placed = {} if placed is None else placed
    base = {t: min(layer, LAYERS) for t, layer in nearer_layers(panels, chosen, None, placed, lift).items()}
    layers = base
    if occludes is not None:
        group = assemblies(panels, base)
        caps = {}
        # (an assembly moved down may let others beside it in reach again:
        # worked out until it holds; each round moves one further down)
        while True:
            more = hidden_caps(panels, layers, occludes, two_sided or (lambda material: False), possible, placed)
            more = {t: c for t, c in more.items() if t in group and c < layers.get(t, 0)}
            if not more:
                break
            for t, c in more.items():
                caps[t] = min(c, caps.get(t, 4))
            layers = same_layers(panels, base, group, caps)
    counts = {}
    capped = [t for t in chosen if layers.get(t, 0) < base.get(t, 0)]
    for t, layer in layers.items():
        if layer < 1:
            continue
        info = surface_info[t.s][t.k]
        surface_info[t.s][t.k] = (nearer_material(t.material, layer),) + info[1:]
        counts[layer] = counts.get(layer, 0) + 1
        placed[t] = layer
    return counts, capped, [t for t in chosen if layers.get(t, 0) < 1]
