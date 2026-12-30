"""The walls cut out under the panels that level_panels.draw_nearer leaves
as before: a panel that a few depth steps nearer would be drawn over
something in front of it (hidden_caps) stays at its own depth, and far
away it fights its wall as in v0.8.0 -- the N64's depth steps lose the
gap. Here the wall under such a panel is cut away and the panel pressed
flat onto the wall's plane (it stands at most a grid step out: FLAT_GAP),
so the panel fills the cut and nothing is left there to fight: no depth
offset, and no gap left between panel and wall, where a camera could get
(a camera stops 0.02 unit before the first collision surface along its
line, and a panel that is only drawn does not stop it). The panel and the
wall left around it are one surface on one plane, as any wall is.

The panel's faces and walls go on the writer's 1/64 grid first (where it
puts them anyway), so the cut meets their corners exactly; the new points
are put into every edge they lie on, also once on the grid (snap_round), so
no crack opens.

A panel's group is cut only when the result is sure to look as before but
for the panel's move onto the wall: the panel and its side faces opaque (no
alpha test, not blended, not two-sided), its walls of one plane, opaque too
and not tiled; no side face leaning in under the panel (a light fixture on
Chill Out: a cut that followed the front face, wider than where the side
faces meet the wall, was seen through past them at a slant); the panel's
surfaces drawn wherever its walls are (the clusters' potentially visible
sets); its walls on one plane of the grid's, so that the points the cut
makes stay on them once on the grid, and the panel at most FLAT_GAP out of
it; and, once cut and on the grid, nothing moved (every triangle it made
inside a triangle of the level as it was, turned its way, or on the wall's
plane inside the wall as it was: the pressed panel and the wall's pieces),
nothing lost (every face outside the cut keeps its area), and closed: every
edge of an opaque face near the cut has an opaque face the other way, drawn
wherever the walls are (the edges open before, clear of the cut and not
the panel's, aside). The pressed panel and the wall left around it then
make one closed, flat surface. A group that fails any of these is left as
before.

Only the render geometry changes: the collision, the tags and the map's
image are not read or written here. Triangles as level_panels.py's."""


import math

from .level_panels import AREA_EPSILON, PANEL_GAP, Plane, _add, _area, _cells, _clip, _cross, \
    _dot, _intersection, _scale, _side, _sub

# (2D lengths under this are one point)
POINT_EPSILON = 1e-6
# the writer's grid (LevelBuilder.write: positions x POSITION_SCALE, rounded)
GRID_SCALE = 64
GRID = 1.0 / GRID_SCALE


def _key(p):
    return (round(p[0], 4), round(p[1], 4), round(p[2], 4))


def _edge_key(p, q):
    a, b = _key(p), _key(q)
    return (a, b) if a <= b else (b, a)

def _subtract(poly, tri):
    """a convex polygon less a counter-clockwise triangle: convex pieces"""
    out = []
    inside = poly
    for i in range(3):
        a, b = tri[i], tri[(i + 1) % 3]
        outside = _clip(inside, b, a)
        if len(outside) >= 3 and _area(outside) > AREA_EPSILON:
            out.append(outside)
        inside = _clip(inside, a, b)
        if len(inside) < 3:
            break
    return out


def _box(poly):
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def _boxes_meet(a, b, margin=1e-6):
    return a[0] <= b[2] + margin and b[0] <= a[2] + margin and a[1] <= b[3] + margin and b[1] <= a[3] + margin


def _on_segment(p, a, b):
    """p strictly inside segment a-b (within POINT_EPSILON of the line)"""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    if length2 <= POINT_EPSILON * POINT_EPSILON:
        return None
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2
    length = math.sqrt(length2)
    if t * length <= POINT_EPSILON or (1 - t) * length <= POINT_EPSILON:
        return None
    if abs(dx * (p[1] - a[1]) - dy * (p[0] - a[0])) / length > POINT_EPSILON:
        return None
    return t


def _on_segment3(p, a, b):
    """p strictly inside segment a-b in space (within POINT_EPSILON * 10 of
    it, past 1e-4 from its ends)"""
    d = _sub(b, a)
    length2 = _dot(d, d)
    if length2 < 1e-12:
        return False
    t = _dot(_sub(p, a), d) / length2
    length = math.sqrt(length2)
    if t * length <= 1e-4 or (1 - t) * length <= 1e-4:
        return False
    return math.dist(p, _add(a, _scale(d, t))) <= 1e-5


def _with_points(poly, points):
    """a polygon with the points that lie on its edges added in order (no
    T-junction left against a neighbour that has them)"""
    out = []
    for i in range(len(poly)):
        a, b = poly[i], poly[(i + 1) % len(poly)]
        out.append(a)
        on = []
        for p in points:
            t = _on_segment(p, a, b)
            if t is not None:
                on.append((t, p))
        on.sort()
        for t, p in on:
            if not out or math.hypot(out[-1][0] - p[0], out[-1][1] - p[1]) > POINT_EPSILON:
                out.append(p)
    return out


def _in_closed_triangle(p, a, b, c):
    for u, v in ((a, b), (b, c), (c, a)):
        length = math.hypot(v[0] - u[0], v[1] - u[1]) or 1.0
        if _side(u, v, p) / length < -POINT_EPSILON:
            return False
    return math.dist(p, a) > POINT_EPSILON and math.dist(p, b) > POINT_EPSILON and math.dist(p, c) > POINT_EPSILON


def _triangulate(poly):
    """ear clipping of a polygon that is convex but for points along its
    edges: triangles of positive area only, the fattest ear first"""
    poly = list(poly)
    out = []
    while len(poly) > 3:
        best, best_quality = None, 0.0
        n = len(poly)
        for i in range(n):
            a, b, c = poly[i - 1], poly[i], poly[(i + 1) % n]
            area = _side(a, b, c) / 2
            if area <= AREA_EPSILON * 1e-3:
                continue
            # (no other point in it or on its new edge a-c: that one would
            # be left as a T-junction)
            if any(p is not a and p is not b and p is not c and _in_closed_triangle(p, a, b, c)
                   for p in poly):
                continue
            longest = max(math.dist(a, b), math.dist(b, c), math.dist(c, a))
            quality = area / (longest * longest)
            if best is None or quality > best_quality:
                best, best_quality = i, quality
        if best is None:
            # (what is left is a line: nothing to draw)
            return out
        n = len(poly)
        out.append((poly[best - 1], poly[best], poly[(best + 1) % n]))
        del poly[best]
    if len(poly) == 3 and _side(*poly) / 2 > AREA_EPSILON * 1e-3:
        out.append(tuple(poly))
    return out


def _seg_cross(p, q, a, b):
    """segments p-q and a-b cross at a point inside both (not at a shared end)"""
    d1, d2 = _side(a, b, p), _side(a, b, q)
    d3, d4 = _side(p, q, a), _side(p, q, b)
    la = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
    lp = math.hypot(q[0] - p[0], q[1] - p[1]) or 1.0
    e = 1e-9
    return ((d1 / la > e and d2 / la < -e) or (d1 / la < -e and d2 / la > e)) and \
        ((d3 / lp > e and d4 / lp < -e) or (d3 / lp < -e and d4 / lp > e))


def _seg_hit(p, q, a, b):
    """where segment p-q meets segment a-b, strictly inside p-q and within a-b (its ends included), or None"""
    rx, ry = q[0] - p[0], q[1] - p[1]
    sx, sy = b[0] - a[0], b[1] - a[1]
    den = rx * sy - ry * sx
    if abs(den) < 1e-14:
        return None
    t = ((a[0] - p[0]) * sy - (a[1] - p[1]) * sx) / den
    u = ((a[0] - p[0]) * ry - (a[1] - p[1]) * rx) / den
    if 1e-9 < t < 1 - 1e-9 and -1e-9 <= u <= 1 + 1e-9:
        return (p[0] + rx * t, p[1] + ry * t)
    return None


def _strictly_inside(p, tri):
    for i in range(3):
        a, b = tri[i], tri[(i + 1) % 3]
        length = math.hypot(b[0] - a[0], b[1] - a[1]) or 1.0
        if _side(a, b, p) / length <= POINT_EPSILON:
            return False
    return True


def _cut_triangulation(corners, footprints):
    """(B2) a wall triangle less the panels' footprints, triangulated with only the points that belong there: its
    corners, the footprints' corners inside it, and where the footprints' edges cross its edges or one another --
    no point where the convex pieces' cut lines (_subtract) met its edges, which then went into the neighbours'
    edges too. Footprints counter-clockwise, corners counter-clockwise; returns triangles (counter-clockwise), or
    None when it cannot (the convex pieces are used then)"""
    def inside_wall(p):
        return _in_closed_triangle(p, *corners) or any(math.dist(p, c) <= POINT_EPSILON for c in corners)

    def covered(p):
        return any(_strictly_inside(p, f) for f in footprints)
    # the segments that bound the region: the wall's edges and the footprints' edges, each split where another
    # crosses it; kept where one side is in the region and the other is not
    raw = [(corners[i], corners[(i + 1) % 3]) for i in range(3)]
    for f in footprints:
        for i in range(3):
            raw.append((f[i], f[(i + 1) % 3]))
    points = {}

    def pt(p):
        return points.setdefault(_flat_key(p), p)
    pieces = []
    for k, (a, b) in enumerate(raw):
        cuts = [0.0, 1.0]
        for j, (c, d) in enumerate(raw):
            if j == k:
                continue
            h = _seg_hit(a, b, c, d)
            if h is not None:
                length2 = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2
                cuts.append(((h[0] - a[0]) * (b[0] - a[0]) + (h[1] - a[1]) * (b[1] - a[1])) / length2)
            for e in (c, d):
                t = _on_segment(e, a, b)
                if t is not None:
                    cuts.append(t)
        cuts = sorted(set(round(t, 9) for t in cuts))
        for t0, t1 in zip(cuts, cuts[1:]):
            if t1 - t0 < 1e-9:
                continue
            p = (a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0)
            q = (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1)
            if math.dist(p, q) <= POINT_EPSILON:
                continue
            m = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
            nx, ny = -(q[1] - p[1]), q[0] - p[0]
            length = math.hypot(nx, ny)
            off = 1e-5
            left = (m[0] + nx / length * off, m[1] + ny / length * off)
            right = (m[0] - nx / length * off, m[1] - ny / length * off)
            in_l = inside_wall(left) and not covered(left)
            in_r = inside_wall(right) and not covered(right)
            if in_l != in_r:
                pieces.append((pt(p), pt(q)))
    if not pieces:
        return []
    verts = list({_flat_key(p): p for s in pieces for p in s}.values())
    edges = set()
    for p, q in pieces:
        edges.add((_flat_key(p), _flat_key(q)) if _flat_key(p) < _flat_key(q) else (_flat_key(q), _flat_key(p)))
    seg = [(points[a], points[b]) for a, b in edges]
    # greedy: the shortest segments first, each kept if it crosses none kept, has no point on it, and lies in the
    # region (its middle)
    cand = []
    for i in range(len(verts)):
        for j in range(i + 1, len(verts)):
            cand.append((math.dist(verts[i], verts[j]), i, j))
    cand.sort()
    for _, i, j in cand:
        p, q = verts[i], verts[j]
        key = (_flat_key(p), _flat_key(q)) if _flat_key(p) < _flat_key(q) else (_flat_key(q), _flat_key(p))
        if key in edges:
            continue
        m = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
        if not inside_wall(m) or covered(m):
            continue
        if any(_on_segment(v, p, q) is not None for v in verts if v is not p and v is not q):
            continue
        if any(_seg_cross(p, q, a, b) for a, b in seg):
            continue
        edges.add(key)
        seg.append((p, q))
    adj = {}
    for a, b in edges:
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)
    out = []
    seen = set()
    for a, b in edges:
        for c in adj[a] & adj[b]:
            tri = tuple(sorted((a, b, c)))
            if tri in seen:
                continue
            seen.add(tri)
            pa, pb, pc = points[a], points[b], points[c]
            area = _side(pa, pb, pc) / 2
            if abs(area) <= AREA_EPSILON * 1e-3:
                continue
            g = ((pa[0] + pb[0] + pc[0]) / 3, (pa[1] + pb[1] + pc[1]) / 3)
            if not inside_wall(g) or covered(g):
                continue
            if area < 0:
                pb, pc = pc, pb
            if any(v is not pa and v is not pb and v is not pc and _in_closed_triangle(v, pa, pb, pc) for v in verts):
                continue
            out.append((pa, pb, pc))
    return out


def _barycentric(f, corners):
    (x0, y0), (x1, y1), (x2, y2) = corners
    det = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
    if abs(det) < 1e-18:
        return (1.0, 0.0, 0.0)
    a = ((y1 - y2) * (f[0] - x2) + (x2 - x1) * (f[1] - y2)) / det
    b = ((y2 - y0) * (f[0] - x2) + (x0 - x2) * (f[1] - y2)) / det
    return (a, b, 1.0 - a - b)


def _blend(vertices, weights, position):
    """a vertex at position with the attributes of vertices mixed by weights:
    normal, texture coordinate, colour, lightmap place"""
    n = [sum(w * v[1][k] for v, w in zip(vertices, weights)) for k in range(3)]
    length = math.sqrt(sum(c * c for c in n)) or 1.0
    uv = tuple(sum(w * v[2][k] for v, w in zip(vertices, weights)) for k in range(2))
    colour = tuple(min(1.0, max(0.0, sum(w * v[3][k] for v, w in zip(vertices, weights))))
                   for k in range(len(vertices[0][3])))
    lightmap = None
    if all(v[4] is not None for v in vertices) and all(v[4][0] is vertices[0][4][0] for v in vertices):
        lightmap = (vertices[0][4][0], sum(w * v[4][1] for v, w in zip(vertices, weights)),
                    sum(w * v[4][2] for v, w in zip(vertices, weights)))
    return (position, tuple(c / length for c in n), uv, colour, lightmap)


def _flat_key(f):
    return (round(f[0], 6), round(f[1], 6))


class _Rebuilt:
    """one level triangle made again: its polygons (2D in its plane), the
    points to add on their edges, and the vertices made for it"""

    def __init__(self, tri, plane):
        self.tri, self.plane = tri, plane
        self.corners = [plane.flat(v[0]) for v in tri.v]
        self.polygons = [list(self.corners)]
        self.cut = False
        self.made = {}
        # (points known in 3D -- on an edge shared with another plane --
        # made at exactly that place)
        self.exact = {}

    def vertex(self, f):
        for c, v in zip(self.corners, self.tri.v):
            if math.hypot(c[0] - f[0], c[1] - f[1]) <= POINT_EPSILON:
                return v
        key = _flat_key(f)
        v = self.made.get(key)
        if v is None:
            weights = _barycentric(f, self.corners)
            v = _blend(self.tri.v, weights, self.exact.get(key) or self.plane.point(f))
            self.made[key] = v
        return v


def _cells_along(p, q, cell):
    """the grid cells along segment p-q (sampled every eighth of a cell: a
    long terrain edge's box would be thousands of cells)"""
    d = _sub(q, p)
    steps = max(1, int(math.sqrt(_dot(d, d)) / (cell / 8)) + 1)
    seen = []
    for i in range(steps + 1):
        x = _add(p, _scale(d, i / steps))
        c = (int(math.floor(x[0] / cell)), int(math.floor(x[1] / cell)), int(math.floor(x[2] / cell)))
        if c not in seen[-4:]:
            seen.append(c)
    return list(dict.fromkeys(seen))


def _overlap(poly, tri):
    clipped = _intersection(poly, tri)
    return _area(clipped) if len(clipped) >= 3 else 0.0


def _snapped(p):
    return tuple(round(c / GRID) * GRID for c in p)


def grid_gap(t, wall):
    """how far a triangle's nearest corner stands out of a wall's plane, both
    as the writer rounds them (world units)"""
    a, b, c = (_snapped(v[0]) for v in wall.v)
    n = _cross(_sub(b, a), _sub(c, a))
    size = math.sqrt(_dot(n, n))
    return min(_dot(n, _sub(_snapped(v[0]), a)) for v in t.v) / size if size else 0.0


def _on_grid_edge(h, a, b):
    """h strictly inside edge a-b, all three on the grid: where along it, or
    None (exact, in grid steps)"""
    a, b, h = (tuple(round(c / GRID) for c in p) for p in (a, b, h))
    d = _sub(b, a)
    e = _sub(h, a)
    if _cross(d, e) != (0, 0, 0):
        return None
    along, length2 = _dot(e, d), _dot(d, d)
    if along <= 0 or along >= length2:
        return None
    return along / length2


def snap_round(surface_info, original, original_triangles=()):
    """The writer rounds every position to the 1/64 grid (LevelBuilder.write).
    A new point there can land on another triangle's edge that it was not
    on before (Boarding Action's walls are not on the grid), a T-junction
    that shows as a crack. So the new points go to the grid first, and
    every edge that a new point lies on there takes that point: what is
    joined stays joined once rounded. Returns how many triangles took a
    point"""
    made = {}
    for triangles in surface_info:
        for t in triangles or ():
            for v in t[1:]:
                if id(v) not in original and id(v) not in made:
                    made[id(v)] = (_snapped(v[0]),) + v[1:]
    if not made:
        return 0
    for s, triangles in enumerate(surface_info):
        for k, t in enumerate(triangles or ()):
            if any(id(v) in made for v in t[1:]):
                triangles[k] = (t[0],) + tuple(made.get(id(v), v) for v in t[1:])
    hot = {}
    for v in made.values():
        hot.setdefault(v[0], None)
    cells = {}
    for h in hot:
        cells.setdefault(tuple(int(math.floor(c / 0.25)) for c in h), []).append(h)
    # (a new triangle's edges take the level's own points too: a level
    # point on an edge a new triangle now runs along)
    every = {}
    for triangles in surface_info:
        for t in triangles or ():
            for v in t[1:]:
                every.setdefault(_snapped(v[0]), None)
    cells_all = {}
    for h in every:
        cells_all.setdefault(tuple(int(math.floor(c / 0.25)) for c in h), []).append(h)
    old = set(original_triangles)
    count = 0
    for _ in range(6):
        taken = set()
        took = _snap_pass(surface_info, cells, cells_all, old, taken)
        count += took
        # (a level point a new triangle took is taken by the old ones along
        # that edge too)
        for h in taken - set(hot):
            hot[h] = None
            cells.setdefault(tuple(int(math.floor(c / 0.25)) for c in h), []).append(h)
        if not took:
            break
    # (a new triangle with no area once on the grid draws nothing)
    for triangles in surface_info:
        if triangles and any(tuple(id(v) for v in t[1:]) not in old for t in triangles):
            triangles[:] = [t for t in triangles if tuple(id(v) for v in t[1:]) in old or _grid_area(t) > 0]
    return count


def _grid_area(t):
    a, b, c = (tuple(round(x / GRID) for x in v[0]) for v in t[1:])
    n = _cross(_sub(b, a), _sub(c, a))
    return abs(n[0]) + abs(n[1]) + abs(n[2])


def _snap_pass(surface_info, cells, cells_all, old, taken):
    count = 0
    for s, triangles in enumerate(surface_info):
        if not triangles:
            continue
        out = []
        changed = False
        for t in triangles:
            ps = [_snapped(v[0]) for v in t[1:]]
            pick = cells if tuple(id(v) for v in t[1:]) in old else cells_all
            near = {h for i in range(3) for c in _cells_along(ps[i], ps[(i + 1) % 3], 0.25)
                    for h in pick.get(c, ())}
            inserts = [[] for _ in range(3)]
            for h in near:
                if h in ps:
                    continue
                for i in range(3):
                    u = _on_grid_edge(h, ps[i], ps[(i + 1) % 3])
                    if u is not None:
                        inserts[i].append((u, h))
                        break
            if not any(inserts):
                out.append(t)
                continue
            # (all in the grid's positions, as the writer will have them: a
            # point the edge passes through is on it there)
            n = _cross(_sub(ps[1], ps[0]), _sub(ps[2], ps[0]))
            length = math.sqrt(_dot(n, n))
            if length < 1e-12:
                out.append(t)
                continue
            n = _scale(n, 1.0 / length)
            plane = Plane(n, _dot(n, ps[0]))
            corners = [plane.flat(p) for p in ps]
            ring = []
            for i in range(3):
                ring.append((corners[i], t[1 + i]))
                for u, h in sorted(inserts[i]):
                    weights = _barycentric(plane.flat(h), corners)
                    ring.append((plane.flat(h), _blend(t[1:], weights, h)))
                    taken.add(h)
            lookup = {_flat_key(f): v for f, v in ring}
            pieces = _triangulate([f for f, v in ring])
            if not pieces:
                out.append(t)
                continue
            for a, b, c in pieces:
                out.append((t[0], lookup[_flat_key(a)], lookup[_flat_key(b)], lookup[_flat_key(c)]))
            changed = True
            count += 1
        if changed:
            surface_info[s][:] = out
    return count


# the cut is made only when True (off: no level changes)
CUT_UNDER_PANELS = True
# a panel pressed flat onto its walls stands at most this far out of them on
# the grid (units: one grid step; Boarding Action's plate is a wedge up to
# 1/64 out): the move stays as small as the writer's grid
FLAT_GAP = 1.0 / 64
# a triangle lies on a wall's plane when every vertex is this near it
# (units: a quarter of the writer's 1/64 grid step -- Boarding Action's
# walls are a little bent, 0.0007 unit, and a grid step apart they are one
# plane once written)
ON_PLANE = 1.0 / 256
# and its normal this near the wall's (cosine)
SAME_FACING = 0.999


def _grid(p):
    return (int(round(p[0] * GRID_SCALE)), int(round(p[1] * GRID_SCALE)), int(round(p[2] * GRID_SCALE)))


def _groups(panels, dropped):
    """the triangles given in groups: joined by a shared edge, a side face
    with its panel; only groups that hold a panel"""
    chosen = sorted(set(dropped), key=lambda t: (t.s, t.k))
    parent = {t: t for t in chosen}

    def root(t):
        while parent[t] is not t:
            parent[t] = parent[parent[t]]
            t = parent[t]
        return t

    def join(a, b):
        a, b = root(a), root(b)
        if a is not b:
            parent[a] = b
    by_key = {}
    for t in chosen:
        for i in range(3):
            by_key.setdefault(_edge_key(t.v[i][0], t.v[(i + 1) % 3][0]), []).append(t)
    for shared in by_key.values():
        for u in shared[1:]:
            join(shared[0], u)
    for t in chosen:
        if t in panels.sides and panels.sides[t] in parent:
            join(t, panels.sides[t])
    groups = {}
    for t in chosen:
        groups.setdefault(id(root(t)), []).append(t)
    return [members for members in groups.values() if any(t in panels.walls for t in members)]


def _on_plane(t, n, d):
    return _dot(t.n, n) >= SAME_FACING and all(abs(_dot(n, v[0]) - d) <= ON_PLANE for v in t.v)


def _leans_in(t, n, d):
    """a face leaning in under its panel: its top reaches out past its foot
    (over the wall's plane n, d) by more than ON_PLANE (Ice Fields' end
    faces lean 0.2 degree: 0.0001 unit)"""
    c = _dot(t.n, n)
    if c >= 0:
        return False
    height = max(_dot(n, v[0]) - d for v in t.v)
    return height * -c > ON_PLANE * math.sqrt(max(1.0 - c * c, 1e-12))


def _plan(surface_info, panels, members, can_cut_panel, can_cut_wall, drawn_with):
    """a group's cut: (the wall's plane (n, d), the panel's faces that stand
    out of it, the triangles on the plane under them), or why not (a
    string)"""
    member_set = set(members)
    walls = []
    for t in members:
        for u, gap, area in panels.walls.get(t, ()):
            if u not in member_set and u not in walls:
                walls.append(u)
    if not walls:
        return "no wall"
    ref = max(walls, key=lambda u: (u.area, -u.s, -u.k))
    n, d = ref.n, ref.d
    if not all(_on_plane(u, n, d) for u in walls):
        return "walls of two planes"
    # (a piece of the group on the wall's plane is the wall)
    cap = [t for t in members if not _on_plane(t, n, d)]
    if not any(t in panels.walls for t in cap):
        return "no panel out of the wall"
    if any(_dot(n, v[0]) - d < -ON_PLANE for t in cap for v in t.v):
        return "behind the wall"
    if not all(can_cut_panel(t.material) for t in cap):
        return "panel not opaque"
    if any(_leans_in(t, n, d) for t in cap):
        return "side face leaning in"
    # (the walls are up to PANEL_GAP behind the panel)
    lo = [min(t.lo[k] for t in cap) - PANEL_GAP - ON_PLANE for k in range(3)]
    hi = [max(t.hi[k] for t in cap) + PANEL_GAP + ON_PLANE for k in range(3)]
    # (what lies under the panel, on the grid: a wall triangle that meets
    # its footprint only in a sliver the grid closes -- Boarding Action's
    # bent walls, 0.007 unit -- is not under it)
    plane = Plane(n, d)
    footprints = [[plane.flat(_snapped(v[0])) for v in t.v] for t in cap]
    under = []
    on_top = set(cap)
    for u in panels.triangles:
        if u in on_top:
            continue
        if any(u.lo[k] > hi[k] or u.hi[k] < lo[k] for k in range(3)) or not _on_plane(u, n, d):
            continue
        corners = [plane.flat(_snapped(v[0])) for v in u.v]
        if _area(corners) <= AREA_EPSILON:
            continue
        if any(_overlap(corners, f if _area(f) > 0 else f[::-1]) > AREA_EPSILON for f in footprints
               if abs(_area(f)) > AREA_EPSILON):
            under.append(u)
    if not under:
        return "nothing under it"
    if not all(can_cut_wall(surface_info[u.s][u.k][0]) for u in under):
        return "wall may not be cut"
    if not all(drawn_with(t.s, u.s) for t in cap for u in under):
        return "drawn apart"
    return (n, d), cap, under


def _cut(surface_info, panels, plans, stats):
    """the cut of the planned groups (in place): each cut wall made again
    around its panel's footprint, the new points put into every edge they
    lie on (the panel's, flat on the wall now, too), all on the grid"""
    original = {id(v) for t in panels.triangles for v in t.v}
    original_triangles = {tuple(id(v) for v in t.v) for t in panels.triangles}
    rebuilt = {}       # triangle -> _Rebuilt
    plane_pool = {}    # in-plane triangle -> its plane's points
    registry = {}      # new points (3D), each added where it lies on an edge

    def register(p):
        registry.setdefault(tuple(round(c, 6) for c in p), p)

    # (groups on one plane cut its triangles together)
    by_plane = []
    for (n, d), cap, under in plans:
        for entry in by_plane:
            if _dot(entry[0], n) >= SAME_FACING and abs(entry[1] - d) <= ON_PLANE:
                entry[2].append(cap)
                entry[3].extend(u for u in under if u not in entry[3])
                break
        else:
            by_plane.append([n, d, [cap], list(under)])
    for n, d, member_lists, in_plane in by_plane:
        plane = Plane(n, d)
        footprints = []
        for members in member_lists:
            for t in members:
                f = [plane.flat(v[0]) for v in t.v]
                if abs(_area(f)) <= AREA_EPSILON:
                    continue
                f = f if _area(f) > 0 else f[::-1]
                footprints.append((f, _box(f)))
        canon = {}
        for u in in_plane:
            r = _Rebuilt(u, plane)
            box = _box(r.corners)
            polygons = r.polygons
            for f, fbox in footprints:
                if not _boxes_meet(box, fbox) or _overlap(list(r.corners), f) <= AREA_EPSILON:
                    continue
                next_polygons = []
                for poly in polygons:
                    if _boxes_meet(_box(poly), fbox) and _overlap(poly, f) > AREA_EPSILON:
                        next_polygons.extend(_subtract(poly, f))
                    else:
                        next_polygons.append(poly)
                polygons = next_polygons
                r.cut = True
            if not r.cut:
                continue
            # (the pieces triangulated again with only the points that belong
            # there, when the area agrees)
            met = [f for f, fbox in footprints
                   if _boxes_meet(box, fbox) and _overlap(list(r.corners), f) > AREA_EPSILON]
            tris = _cut_triangulation(r.corners, met)
            if tris is not None and abs(sum(_area(q) for q in tris) - sum(_area(q) for q in polygons)) <= 1e-6:
                polygons = [list(q) for q in tris]
            # (one point one tuple: the same place on both sides of an edge)
            r.polygons = [[canon.setdefault(_flat_key(p), p) for p in poly] for poly in polygons]
            rebuilt[u] = r
            stats["walls cut"] += 1
        pool = list(canon.values())
        for u in in_plane:
            plane_pool[u] = (plane, pool)
        # (the cut's points, for every triangle with one on an edge)
        for p in pool:
            register(plane.point(p))

    # every triangle with points on its edges (a cut wall, or a neighbour
    # of one) made again without T-junctions
    replaced = {}
    point_grid = {}
    for p in registry.values():
        point_grid.setdefault(tuple(int(math.floor(c / 0.25)) for c in p), []).append(p)

    def points_on_edges(t):
        out = {}
        for i in range(3):
            a, b = t.v[i][0], t.v[(i + 1) % 3][0]
            for c in _cells_along(a, b, 0.25):
                for p in point_grid.get(c, ()):
                    if _on_segment3(p, a, b):
                        out[tuple(round(x, 6) for x in p)] = p
        return out

    for t in panels.triangles:
        exact = points_on_edges(t)
        r = rebuilt.get(t)
        in_pool = plane_pool.get(t)
        if r is None and not exact and in_pool is None:
            continue
        if r is None:
            r = _Rebuilt(t, in_pool[0] if in_pool else Plane(t.n, t.d))
        points = []
        for p in exact.values():
            f = r.plane.flat(p)
            r.exact[_flat_key(f)] = p
            points.append(f)
        if in_pool is not None:
            lo, hi = _box(r.corners)[:2], _box(r.corners)[2:]
            points.extend(p for p in in_pool[1] if lo[0] - 1e-5 <= p[0] <= hi[0] + 1e-5 and
                          lo[1] - 1e-5 <= p[1] <= hi[1] + 1e-5)
        polygons = [_with_points(poly, points) for poly in r.polygons]
        if not r.cut and len(polygons[0]) == 3:
            continue
        # (its material as drawn now: a panel drawn nearer keeps its copy)
        material = surface_info[t.s][t.k][0]
        triangles = []
        for poly in polygons:
            for a, b, c in _triangulate(poly):
                triangles.append((material, r.vertex(a), r.vertex(b), r.vertex(c)))
        replaced[(t.s, t.k)] = triangles
        rebuilt[t] = r
        if not r.cut:
            stats["triangles split"] += 1

    # (a side face pressed to nothing is left out)
    for (n, d), cap, under in plans:
        for t in cap:
            if t.area <= 0:
                replaced[(t.s, t.k)] = []
    for (s, k) in sorted(replaced, reverse=True):
        surface_info[s][k:k + 1] = replaced[(s, k)]
    snap_round(surface_info, original, original_triangles)


def _edges_of(surface_info, solid):
    """every opaque triangle's directed grid edges (a triangle with no area
    on the grid draws nothing): {edge: [its surface, ...]}"""
    edges = {}
    for s, triangles in enumerate(surface_info):
        for t in triangles or ():
            if not solid(t[0]):
                continue
            g = [_grid(v[0]) for v in t[1:]]
            if _cross(_sub(g[1], g[0]), _sub(g[2], g[0])) == (0, 0, 0):
                continue
            for i in range(3):
                edges.setdefault((g[i], g[(i + 1) % 3]), []).append(s)
    return edges


def _within(segment, a, b):
    """grid points a and b on grid segment (c, e), in its direction"""
    c, e = segment
    d = _sub(e, c)
    for p in (a, b):
        q = _sub(p, c)
        if _cross(d, q) != (0, 0, 0) or not 0 <= _dot(d, q) <= _dot(d, d):
            return False
    return _dot(d, _sub(b, a)) > 0


def _open(edges, box, drawn):
    """the directed edges with an end in box, of triangles drawn(surface),
    that no such triangle has the other way"""
    lo, hi = box
    inside = lambda p: all(lo[k] <= p[k] <= hi[k] for k in range(3))
    seen = {e for e, surfaces in edges.items() if (inside(e[0]) or inside(e[1])) and any(drawn(x) for x in surfaces)}
    return {e for e in seen if (e[1], e[0]) not in edges or not any(drawn(x) for x in edges[(e[1], e[0])])}


def _flat_distance(f, tri):
    """a 2D point's distance to a 2D triangle (0 inside)"""
    if _area(tri) < 0:
        tri = tri[::-1]
    if all(_side(tri[i], tri[(i + 1) % 3], f) >= 0 for i in range(3)):
        return 0.0
    best = math.inf
    for i in range(3):
        a, b = tri[i], tri[(i + 1) % 3]
        dx, dy = b[0] - a[0], b[1] - a[1]
        length2 = dx * dx + dy * dy
        t = 0.0 if length2 <= 0 else min(1.0, max(0.0, ((f[0] - a[0]) * dx + (f[1] - a[1]) * dy) / length2))
        best = min(best, math.hypot(f[0] - a[0] - t * dx, f[1] - a[1] - t * dy))
    return best


def _in_triangle(p, g, normal):
    """grid point p on the closed face of the triangle of grid points g
    (normal: its normal, not zero), exactly"""
    if _dot(normal, _sub(p, g[0])) != 0:
        return False
    return all(_dot(normal, _cross(_sub(g[(i + 1) % 3], g[i]), _sub(p, g[i]))) >= 0 for i in range(3))


def _grid_cells(g):
    """the cells (64 grid steps: a unit) that grid triangle g's box meets"""
    lo = [min(p[k] for p in g) >> 6 for k in range(3)]
    hi = [max(p[k] for p in g) >> 6 for k in range(3)]
    return _cells(lo, hi, 0)


def _turned(g):
    """a triangle's grid points from its least, in order (the same triangle,
    the same way round: one key)"""
    i = g.index(min(g))
    return g[i:] + g[:i]


def _grid_faces(info):
    """surface_info's triangles on the grid with area there: [(points,
    normal)]"""
    out = []
    for triangles in info:
        for t in triangles or ():
            g = tuple(_grid(v[0]) for v in t[1:])
            normal = _cross(_sub(g[1], g[0]), _sub(g[2], g[0]))
            if normal != (0, 0, 0):
                out.append((g, normal))
    return out


def _kept(old, new, plans):
    """the plans whose cut lost part of a face it did not cut: on every plane
    (each way round) but a plan's wall plane, the triangles of the level as
    it was that are gone and the new ones inside a triangle as it was, turned
    its way, must have the same area on the grid, exactly -- a face
    split for a point on its edge and made again must not lose a piece (with
    _moved: each new one lies inside an old one). On the wall plane _sealed
    keeps the wall whole around the cut"""
    from collections import Counter
    from math import gcd
    before, after = Counter(), Counter()
    shape = {}
    for info, count in ((old, before), (new, after)):
        for g, normal in _grid_faces(info):
            key = _turned(g)
            count[key] += 1
            shape[key] = (g, normal)
    gone, made = before - after, after - before
    walled = {_turned(tuple(_grid(v[0]) for v in u.v)) for (n, d), cap, under in plans for u in under}
    # (and the panels' faces as they were: pressed onto the walls, on purpose)
    cut = walled | {_turned(tuple(_grid(v[0]) for v in old[t.s][t.k][1:])) for (n, d), cap, under in plans for t in cap}

    def plane(g, normal):
        f = gcd(gcd(abs(normal[0]), abs(normal[1])), abs(normal[2]))
        unit = (normal[0] // f, normal[1] // f, normal[2] // f)
        return unit, _dot(unit, g[0])
    walls = {plane(*shape[key]) for key in walled}
    olds = [shape[key] for key in before]
    cells = {}
    for g, normal in olds:
        for c in _grid_cells(g):
            cells.setdefault(c, []).append((g, normal))
    area = {}
    where = {}
    for key, count in gone.items():
        g, normal = shape[key]
        k = plane(g, normal)
        if key in cut or k in walls:
            continue
        area[k] = _add(area.get(k, (0, 0, 0)), _scale(normal, count))
        where.setdefault(k, []).append(g)
    for key, count in made.items():
        g, normal = shape[key]
        k = plane(g, normal)
        if k in walls:
            continue
        cand = {id(x): x for c in _grid_cells(g) for x in cells.get(c, ())}
        if not any(_dot(hn, normal) > 0 and all(_in_triangle(p, h, hn) for p in g) for h, hn in cand.values()):
            continue
        area[k] = _add(area.get(k, (0, 0, 0)), _scale(normal, -count))
        where.setdefault(k, []).append(g)
    # (an uncut face on a wall plane, split: the faces with their middle
    # inside it, turned its way, fill it as they did -- a point rounded along
    # the plane that moves a sliver across its edge refuses too)
    def index(count):
        out = {}
        for key, number in count.items():
            g, normal = shape[key]
            for c in _grid_cells(g):
                out.setdefault(c, []).append((g, normal, number))
        return out
    old_index, new_index = index(before), index(after)

    def fill(index_, g, normal):
        g3 = [_scale(p, 3) for p in g]
        found = {}
        for c in _grid_cells(g):
            for h, hn, number in index_.get(c, ()):
                if _dot(hn, normal) > 0 and _in_triangle(_add(_add(h[0], h[1]), h[2]), g3, normal):
                    found[h] = _scale(hn, number)
        total = (0, 0, 0)
        for v in found.values():
            total = _add(total, v)
        return total
    for key in gone:
        g, normal = shape[key]
        if key in cut or plane(g, normal) not in walls:
            continue
        k = ("wall", key)
        area[k] = _sub(fill(old_index, g, normal), fill(new_index, g, normal))
        where[k] = [g]
    boxes = [([min(_grid(t.lo)[a] for t in cap + under) - 1 for a in range(3)],
              [max(_grid(t.hi)[a] for t in cap + under) + 1 for a in range(3)]) for (n, d), cap, under in plans]
    bad = set()
    for k, total in area.items():
        if total == (0, 0, 0):
            continue
        for g in where[k]:
            near = [i for i, (lo, hi) in enumerate(boxes)
                    if all(min(p[a] for p in g) <= hi[a] and max(p[a] for p in g) >= lo[a] for a in range(3))]
            bad.update(near or range(len(plans)))
    return [plans[i] for i in sorted(bad)]


def _covered(g, walls, k):
    """grid triangle g, on a plane where coordinate k is constant, lies
    wholly on the grid triangles walls (on that plane), exactly: the part of
    g that no wall covers has no area (g less each wall in turn, as convex
    pieces)"""
    from fractions import Fraction
    a, b = [i for i in range(3) if i != k]

    def flat(points):
        return [(Fraction(p[a]), Fraction(p[b])) for p in points]

    def cross(o, p, q):
        return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])

    def twice_area(poly):
        return sum(cross(poly[0], poly[i], poly[i + 1]) for i in range(1, len(poly) - 1))

    def clip(poly, o, p, inside):
        # (the part of convex poly on one side of the line o -> p, the line
        # itself included: left when inside, right when not)
        out = []
        for i, q in enumerate(poly):
            r = poly[(i + 1) % len(poly)]
            cq, cr = cross(o, p, q), cross(o, p, r)
            if not inside:
                cq, cr = -cq, -cr
            if cq >= 0:
                out.append(q)
            if (cq > 0 and cr < 0) or (cq < 0 and cr > 0):
                f = cq / (cq - cr)
                out.append((q[0] + (r[0] - q[0]) * f, q[1] + (r[1] - q[1]) * f))
        return out if len(out) >= 3 and twice_area(out) != 0 else []
    left = [flat(g)]
    if twice_area(left[0]) < 0:
        left[0].reverse()
    for h in walls:
        w = flat(h)
        if twice_area(w) == 0:
            continue
        if twice_area(w) < 0:
            w.reverse()
        rest = []
        for poly in left:
            for i in range(3):
                piece = clip(poly, w[i], w[(i + 1) % 3], False)
                if piece:
                    rest.append(piece)
                poly = clip(poly, w[i], w[(i + 1) % 3], True)
                if not poly:
                    break
        left = rest
        if not left:
            return True
    return not left


def _moved(old, new, plans):
    """the plans whose cut moved something on the grid (old, new: surface_info
    before and after): every triangle the cut made must lie inside one
    triangle of the level as it was, turned its way (a piece of it: a face
    that took a point on an edge), or lie on a plan's wall plane, turned the
    walls' way, with every vertex inside the wall's faces as they were (a
    piece of the cut wall or of the panel pressed onto it: the plane is flat,
    a point rounded along it moves nothing) -- a point rounded off the edge
    it was put into (once or many times, at a place the level had or not)
    bends a face out of its old triangle"""
    before = _grid_faces(old)
    known = {_turned(g) for g, normal in before}
    cells = {}
    for g, normal in before:
        for c in _grid_cells(g):
            cells.setdefault(c, []).append((g, normal))
    sides = []
    for (n, d), cap, under in plans:
        k = max(range(3), key=lambda k: abs(n[k]))
        level = _grid(under[0].v[0][0])[k]
        lo = [min(_grid(t.lo)[i] for t in cap + under) - 1 for i in range(3)]
        hi = [max(_grid(t.hi)[i] for t in cap + under) + 1 for i in range(3)]
        sides.append((k, 1 if n[k] > 0 else -1, level, lo, hi))
    bad = set()
    for g, normal in _grid_faces(new):
        if _turned(g) in known:
            continue
        cand = {id(x): x for c in _grid_cells(g) for x in cells.get(c, ())}
        if any(_dot(hn, normal) > 0 and all(_in_triangle(p, h, hn) for p in g) for h, hn in cand.values()):
            continue

        def fits(k, sign, level):
            # (on the wall's plane, turned its way, the whole triangle on the
            # wall's faces as they were)
            walls = [h for h, hn in cand.values() if hn[k] * sign > 0 and all(q[k] == level for q in h)]
            return all(p[k] == level for p in g) and normal[k] * sign > 0 and _covered(g, walls, k)
        if any(fits(k, sign, level) for k, sign, level, lo, hi in sides):
            continue
        near = [i for i, (k, sign, level, lo, hi) in enumerate(sides)
                if all(min(p[a] for p in g) <= hi[a] and max(p[a] for p in g) >= lo[a] for a in range(3))]
        bad.update(near or range(len(plans)))
    return [plans[i] for i in sorted(bad)]


def _sealed(before, after, plan, box, drawn_with):
    """the open edges a cut left (watertight, module docstring): every edge
    of an opaque triangle near the cut has an opaque triangle the other way
    that is drawn whenever the cut walls are, but edges open before that are
    not the panel's and lie clear of the cut"""
    (n, d), cap, under = plan
    plane = Plane(n, d)
    footprints = [[plane.flat(_snapped(v[0])) for v in t.v] for t in cap]
    top = max(_dot(n, _snapped(v[0])) - d for t in cap for v in t.v)
    walls = {u.s for u in under}

    def drawn(s):
        return all(drawn_with(s, w) for w in walls)

    def clear(p):
        # (a grid point away from the cut: farther than a grid step and a
        # half from every footprint, or above the panel)
        q = _scale(p, GRID)
        return _dot(n, q) - d > top + 1.5 * GRID or \
            all(_flat_distance(plane.flat(q), f) > 1.5 * GRID for f in footprints)
    cap_edges = set()
    for t in cap:
        g = [_grid(v[0]) for v in t.v]
        for i in range(3):
            cap_edges.add((g[i], g[(i + 1) % 3]))
    allowed = [e for e in _open(before, box, drawn)
               if not any(_within(c, *e) for c in cap_edges) and clear(e[0]) and clear(e[1])]
    return [e for e in sorted(_open(after, box, drawn)) if any(_within(c, *e) for c in cap_edges) or
            not any(_within(a, *e) for a in allowed)]


def _off_grid(kept):
    """the triangles _on_grid moved, back as they were"""
    for t, slots in kept.items():
        t.v, t.n, t.d, t.lo, t.hi, t.area = slots
    kept.clear()


def _gridded(t, made, flat_to=None):
    """triangle t's slots with its vertices on the writer's grid (shared
    vertices one tuple: made); flat_to (axis, value): pressed onto that grid
    plane too"""
    def place(x):
        p = _snapped(x[0])
        if flat_to is not None:
            p = tuple(flat_to[1] if k == flat_to[0] else p[k] for k in range(3))
        return (p,) + tuple(x[1:])
    v = tuple(made.setdefault((id(x), flat_to), place(x)) for x in t.v)
    p0, p1, p2 = (x[0] for x in v)
    c = _cross(_sub(p1, p0), _sub(p2, p0))
    length = math.sqrt(_dot(c, c))
    n = _scale(c, 1.0 / length) if length > 1e-12 else t.n
    lo = tuple(min(p0[k], p1[k], p2[k]) for k in range(3))
    hi = tuple(max(p0[k], p1[k], p2[k]) for k in range(3))
    return v, n, _dot(n, p0), lo, hi, length / 2


def _on_grid(surface_info, plans, kept):
    """the planned groups' panel faces and walls on the writer's grid, where
    it puts them anyway, and the panel's faces pressed flat onto the walls'
    plane (in place: the triangles and surface_info). On the grid the cut
    meets their corners exactly (a wall bent 0.007 unit, as Boarding
    Action's, would otherwise leave a point on the panel's edge a grid step
    off it once written). The walls must lie on one plane of the grid's (x,
    y or z whole), where the points the cut makes stay once on the grid (on
    a slanted wall they would bend it), and the panel at most FLAT_GAP out
    of it: pressed onto the walls, it fills the cut with no gap left between
    them, which a camera could get into (a camera stops 0.02 unit before the
    first collision surface along its line; a panel only drawn does not stop
    it). A face pressed to nothing (a side face) is left out of the level; a
    face that would turn round refuses the plan. -> (the plans, [(a plan
    left out, why)]: nothing of theirs moved)"""
    _off_grid(kept)
    made = {}
    out, off = [], []
    for plan in plans:
        (n, d), cap, under = plan
        slots = {t: _gridded(t, made) for t in under}
        ref = max(under, key=lambda u: (slots[u][5], -u.s, -u.k))
        rn, rd = slots[ref][1], slots[ref][2]
        flat = [k for k in range(3) if len({x[0][k] for u in under for x in slots[u][0]}) == 1]
        if slots[ref][5] <= 0 or any(slots[u][5] <= 0 for u in under) or not flat or \
                not all(_dot(slots[u][1], rn) >= SAME_FACING and
                        all(abs(_dot(rn, x[0]) - rd) <= ON_PLANE for x in slots[u][0]) for u in under):
            off.append((plan, "walls not on one grid plane"))
            continue
        k = flat[0]
        level = slots[ref][0][0][0][k]
        grid = {t: _gridded(t, made) for t in cap}
        pressed = {t: _gridded(t, made, (k, level)) for t in cap}
        why = "panel more than a grid step out" if \
            any(abs(x[0][k] - level) > FLAT_GAP + 1e-9 for t in cap for x in grid[t][0]) else \
            "a pressed face turned round" if \
            any(pressed[t][5] > 0 and _dot(pressed[t][1], rn) < SAME_FACING for t in cap) else \
            "nothing left once pressed" if not any(pressed[t][5] > 0 for t in cap) else None
        if why:
            off.append((plan, why))
            continue
        slots.update(pressed)
        for t in cap + under:
            if t not in kept:
                kept[t] = (t.v, t.n, t.d, t.lo, t.hi, t.area)
                t.v, t.n, t.d, t.lo, t.hi, t.area = slots[t]
                info = surface_info[t.s][t.k]
                surface_info[t.s][t.k] = (info[0],) + t.v
        out.append(((rn, rd), cap, under))
    return out, off


def cut_walls(surface_info, panels, dropped, can_cut_panel, can_cut_wall, solid, drawn_with):
    """the walls cut under the panel triangles given (those left as before),
    group by group, where it is sure to show nothing new (module docstring).
    Changes surface_info in place. can_cut_panel(material): a panel's face
    hides what is behind it; can_cut_wall(material): a wall may be cut;
    solid(material): a face hides all that is behind it (closes a cut);
    drawn_with(a, b): surface a is drawn wherever surface b is. Returns
    counts and the groups left uncut, with why (none, and nothing changed,
    when CUT_UNDER_PANELS is off)"""
    stats = {"groups": 0, "groups cut": 0, "panel faces": 0, "walls cut": 0, "triangles split": 0,
             "triangles before": sum(len(x or ()) for x in surface_info)}
    left = []
    plans = []
    if not CUT_UNDER_PANELS:
        return stats, left
    for members in _groups(panels, dropped):
        stats["groups"] += 1
        plan = _plan(surface_info, panels, members, can_cut_panel, can_cut_wall, drawn_with)
        if isinstance(plan, str):
            left.append((members, plan))
        else:
            plans.append(plan)
    if not plans:
        return stats, left
    backup = [list(x) if x is not None else None for x in surface_info]
    before = _edges_of(backup, solid)
    kept = {}
    while plans:
        counts = dict(stats)
        plans, off = _on_grid(surface_info, plans, kept)
        left.extend((plan[1], why) for plan, why in off)
        if not plans:
            break
        _cut(surface_info, panels, plans, counts)
        after = _edges_of(surface_info, solid)
        why = {id(plan): "something moved" for plan in _moved(backup, surface_info, plans)}
        for plan in _kept(backup, surface_info, plans):
            why.setdefault(id(plan), "something lost")
        for plan in plans:
            (n, d), cap, under = plan
            box = ([min(_grid(t.lo)[k] for t in cap + under) - 1 for k in range(3)],
                   [max(_grid(t.hi)[k] for t in cap + under) + 1 for k in range(3)])
            if id(plan) not in why and _sealed(before, after, plan, box, drawn_with):
                why[id(plan)] = "not closed"
        if not why:
            stats = counts
            break
        left.extend((plan[1], why[id(plan)]) for plan in plans if id(plan) in why)
        plans = [plan for plan in plans if id(plan) not in why]
        surface_info[:] = [list(x) if x is not None else None for x in backup]
        _off_grid(kept)
    if not plans:
        surface_info[:] = [list(x) if x is not None else None for x in backup]
        _off_grid(kept)
    stats["groups cut"] = len(plans)
    stats["panel faces"] = sum(len(plan[1]) for plan in plans)
    stats["triangles after"] = sum(len(x or ()) for x in surface_info)
    return stats, left
