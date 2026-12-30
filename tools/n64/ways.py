"""The links between a map's floors for the bots (maps/<map>.ways).

Halo's path data joins two walkable surfaces only where they share an edge,
so a floor that is reached by a jump, a drop, a teleporter or a ladder alone
is a floor of its own there: no search finds a way to it. This finds the
floors and the links between them from the level's collision, tests each
jump with the game's own numbers (a body run off the edge, step by step),
and keeps the links that the shortest ways between the floors use. A few
places are the other way round: the path data joins them to the rest, but a
standing body hardly ever gets out of them, and a crouched one does
(CROUCH_WAYS). They become floors of their own, with a link out.

The file (big-endian; empty for a map where no link matters), read by
port/n64/game/n64_bots.c:
    4s   "WAYS"
    u32  the level's surfaces (a check that map and file belong together)
    u8   floors, u8 links, u16 1 where they are of use in Slayer too (SLAYER_GROUND), else 0
         (Slayer then loads the crouched links alone: they come last, and
         their floors are numbered after all others)
    links, 32 bytes each: 3f where it starts, 3f where it ends (feet, on the
         ground), u16 the surface of the place to line up at, u8 floor it starts on, u8
         floor it ends on, u8 kind, u8 its cost (units of walking), u8 a
         ladder's way into its wall (256 a turn), u8 how far back a bot
         lines up for it (hundredths of a unit)
    links x floors bytes: from a link's end to each floor, over more links
         (units, rounded up; 255: no way)
    a byte a surface: its floor, 1 to 62, or 0
"""

import heapq
import math
import struct
from collections import defaultdict

from .collision import CollisionBSP

WALKABLE = 0x40
CLIMBABLE = 0x04
KIND_DROP, KIND_JUMP, KIND_TELEPORTER, KIND_LADDER, KIND_CROUCH = range(5)
MAXIMUM_FLOORS = 62
MAXIMUM_LINKS = 96
# (a floor smaller than this, with nothing on it, does not matter)
LEAST_AREA = 8.0
# (in Slayer a bot's goal is a player, who may stand anywhere: links are of
# use there only on a map with at least this part of its ground off its
# largest floor -- Damnation 24 %, Wizard 23 %, Prisoner 6 %; Sidewinder,
# Infinity 3 %: hardly ever on the way to anyone)
SLAYER_GROUND = 0.05

# (n64_bots.c bot_take_link: how high over a ladder's end a bot's feet are when
# it leaves the ladder, for an end behind its wall and for one before it)
LADDER_OVER, LADDER_BESIDE = -0.1, 0.2

# the players' biped and globals.globals, a tick (1/30 s) the unit of time
GRAVITY = 0.0035651792
JUMP = 0.07
RUN = 0.075
AIR = 0.00117
RADIUS, HEIGHT = 0.2, 0.7
# (a fall from higher hurts: minimum hard landing velocity 5 a second)
HIGHEST_DROP = 3.8
# (down a ladder's shaft: a little hurt)
HIGHEST_STEP_OFF = 5.2
# (what a jump costs next to walking as far: it may miss)
JUMP_COST, DROP_COST, TELEPORTER_COST = 4.0, 1.0, 2.0

TELEPORTER_SOURCE, TELEPORTER_TARGET = 6, 7

# (a crouched body's height)
CROUCHED = 0.5
# the places that a body can fall into and leaves only crouched, by map: where
# it stands in one and where it comes out. Infinity: beside the ramps at each
# base, between a ramp and a pillar 0.13 apart. One jump does not reach the
# ramp there (0 of 180 in the game); under the ramp's end 0.53 is free
CROUCH_WAYS = {
    "infinity": (
        ((-0.80, 23.12, 14.09), (0.45, 23.12, 14.09)),
        ((-2.78, 23.12, 14.09), (-4.03, 23.12, 14.09)),
        ((1.47, -140.03, 15.97), (2.72, -140.03, 15.97)),
        ((-0.31, -140.03, 15.97), (-1.56, -140.03, 15.97)),
    ),
}


class Level:
    def __init__(self, bsp, pathfinding):
        self.bsp = bsp
        self.walk = [bool(flags & WALKABLE) for flags in pathfinding]
        self.floor = [-1] * len(self.walk)
        self.floors = []
        self.polygons = {}
        self.graphs = {}
        self.areas = {}
        near = defaultdict(list)
        for edge in bsp.edges:
            s, t = edge[4], edge[5]
            if 0 <= s < len(self.walk) and 0 <= t < len(self.walk) and self.walk[s] and self.walk[t]:
                near[s].append(t)
                near[t].append(s)
        for s in range(len(self.walk)):
            if self.walk[s] and self.floor[s] < 0:
                members = [s]
                self.floor[s] = len(self.floors)
                for x in members:
                    for y in near[x]:
                        if self.floor[y] < 0:
                            self.floor[y] = len(self.floors)
                            members.append(y)
                self.floors.append(members)

    def polygon(self, s):
        if s not in self.polygons:
            self.polygons[s] = [self.bsp.vertices[v][:3] for v in self.bsp.surface_polygon(s)]
        return self.polygons[s]

    def area(self, f):
        if f in self.areas:
            return self.areas[f]
        total = 0.0
        for s in self.floors[f]:
            p = self.polygon(s)
            total += abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(p, p[1:] + p[:1]))) / 2
        self.areas[f] = total
        return total

    def centre(self, s):
        p = self.polygon(s)
        return tuple(sum(v[k] for v in p) / len(p) for k in range(3))

    def nearest(self, floor, point):
        g = self.ground(point[0], point[1], point[2] + 0.3, 0.8)
        if g and self.floor[g[1]] == floor:
            return g[1]
        return min(self.floors[floor], key=lambda s: math.dist(self.centre(s), point))

    def middle(self, floor):
        points = [self.centre(s) for s in self.floors[floor]]
        mean = tuple(sum(p[k] for p in points) / len(points) for k in range(3))
        return min(points, key=lambda p: math.dist(p, mean))

    def hit(self, a, b):
        """the first surface from a to b: (t, surface) or None"""
        return self.bsp.test_vector(a, (b[0] - a[0], b[1] - a[1], b[2] - a[2]))

    def ground(self, x, y, z, down=1.0):
        """the ground under a point: (height, surface), or None (also a
        little beside it: a ray through a corner of surfaces misses)"""
        for dx, dy in ((0, 0), (0.03, 0.01), (-0.01, 0.03), (0.02, -0.03)):
            r = self.hit((x + dx, y + dy, z), (x + dx, y + dy, z - down))
            if r:
                return z - r[0] * down, r[1]
        return None

    def rims(self):
        """the places on the rim of each floor: (floor, x, y, z, the way out)"""
        for edge in self.bsp.edges:
            for side in (0, 1):
                s, other = edge[4 + side], edge[5 - side]
                if not (0 <= s < len(self.walk) and self.walk[s]) or (0 <= other < len(self.walk) and self.walk[other]):
                    continue
                a, b = self.bsp.vertices[edge[0]][:3], self.bsp.vertices[edge[1]][:3]
                ex, ey = b[0] - a[0], b[1] - a[1]
                length = math.hypot(ex, ey)
                if length < 0.2:
                    continue
                p = self.polygon(s)
                cx, cy = sum(v[0] for v in p) / len(p), sum(v[1] for v in p) / len(p)
                i, j = ey / length, -ex / length
                if (cx - a[0]) * i + (cy - a[1]) * j > 0:
                    i, j = -i, -j
                n = max(1, int(length / 0.75))
                for k in range(n):
                    t = (k + 0.5) / n
                    yield self.floor[s], a[0] + t * ex, a[1] + t * ey, a[2] + t * (b[2] - a[2]), i, j

    def body_free(self, a, b, i, j):
        """whether a body's middle, its two sides and its head pass from feet
        place a to b"""
        for side in (0.0, RADIUS * 0.8, -RADIUS * 0.8):
            for height in ((0.02, HEIGHT) if side == 0.0 else (0.25, HEIGHT - 0.1)):
                p = (a[0] - j * side, a[1] + i * side, a[2] + height)
                q = (b[0] - j * side + i * 0.05, b[1] + i * side + j * 0.05, b[2] + height)
                if self.hit(p, q):
                    return False
        return True

    def run(self, floor, x, y, z, i, j, back, speed, jumps):
        """runs from a place back from a rim over it, with a jump at that place
        or none: (where it lands, its surface) on another floor, or None. In
        the air a wall stops it, no more: it rises or falls on along it, and
        gathers way again over the wall's top"""
        at = (x - i * back, y - j * back)
        g = self.ground(at[0], at[1], z + 0.4, 0.9)
        if not g or self.floor[g[1]] != floor:
            return None
        # (a run-up of half a unit on its floor)
        up = self.ground(at[0] - i * 0.45, at[1] - j * 0.45, g[0] + 0.5, 1.0)
        if not up or self.floor[up[1]] != floor:
            return None
        feet = (at[0], at[1], g[0])
        # (room for the body before a wall it jumps over)
        ahead = RADIUS + 0.05
        if jumps and any(self.hit((feet[0], feet[1], feet[2] + h), (feet[0] + i * ahead, feet[1] + j * ahead, feet[2] + h))
                         for h in (0.1, 0.25, 0.45)):
            return None
        rise = JUMP if jumps else 0.0
        step = 3
        full = speed
        for tick in range(0, 75, step):
            rise_after = rise - GRAVITY * step
            to = (feet[0] + i * speed * step, feet[1] + j * speed * step, feet[2] + (rise + rise_after) / 2 * step)
            if not jumps and tick * speed <= back + 0.1:
                # (not over the rim yet: on its feet)
                to = (to[0], to[1], z)
                rise_after = 0.0
            if to[2] < z - HIGHEST_DROP:
                return None
            r = self.hit((feet[0], feet[1], feet[2] + 0.02), (to[0], to[1], to[2] + (0.02 if rise_after > 0 else -0.01)))
            if r and self.walk[r[1]]:
                f = self.floor[r[1]]
                if f == floor and not jumps and tick * speed <= back + 0.2:
                    feet, rise = to, rise_after
                    continue
                if f == floor:
                    return None
                if jumps and self.area(f) < 1.0:
                    # (a wall's top, a rail: on over it)
                    feet, rise, speed = tuple(p + r[0] * (q - p) for p, q in zip(feet, to)), 0.0, full
                    continue
                t = r[0]
                land = tuple(p + t * (q - p) for p, q in zip(feet, to))
                if not self.body_free(feet, (land[0], land[1], max(land[2], min(feet[2], land[2] + 0.05)) + 0.05), i, j):
                    return None
                return land, r[1]
            if r or not self.body_free(feet, to, i, j):
                # (up or down along what stops it, a hair before it)
                feet = (feet[0] - 0.06 * i, feet[1] - 0.06 * j, feet[2])
                to = (feet[0], feet[1], to[2])
                if not jumps or not self.body_free(feet, to, i, j):
                    return None
                r = self.hit((feet[0], feet[1], feet[2] + 0.02), (to[0], to[1], to[2] - 0.01)) if rise_after < 0 else None
                if r:
                    if not self.walk[r[1]] or self.floor[r[1]] == floor:
                        return None
                    return (to[0], to[1], feet[2] + r[0] * (to[2] - feet[2])), r[1]
                speed = 0.0
            speed = min(full, speed + AIR * step)
            feet, rise = to, rise_after
        return None

    def links(self):
        """every jump and drop from a floor to another that a runner makes at
        full speed and at nine tenths of it"""
        found = []
        for f, x, y, z, i, j in self.rims():
            seen = set()
            for jumps, backs in ((False, (0.3,)), (True, (0.1, 0.35, 0.55, 0.8, 1.1))):
                for back in backs:
                    a = self.run(f, x, y, z, i, j, back, RUN, jumps)
                    if not a or (self.floor[a[1]], jumps) in seen:
                        continue
                    b = self.run(f, x, y, z, i, j, back, RUN * 0.9, jumps)
                    g = self.floor[a[1]]
                    if not b or self.floor[b[1]] != g:
                        continue
                    if jumps and (g, False) in seen:
                        continue
                    seen.add((g, jumps))
                    start = self.ground(x - i * back, y - j * back, z + 0.4, 0.9)
                    found.append((f, g, KIND_JUMP if jumps else KIND_DROP, (x - i * back, y - j * back, start[0]), a[0]))
        return found


def ladders(level):
    """from the foot of each ladder to the floor at its top, and down again
    by a step off it"""
    bsp, found = level.bsp, []
    for s, surface in enumerate(bsp.surfaces):
        if not surface[2] & CLIMBABLE:
            continue
        p = level.polygon(s)
        if len(p) < 3:
            continue
        a, b, c = p[0], p[1], p[2]
        i = (b[1] - a[1]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[1] - a[1])
        j = (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2])
        length = math.hypot(i, j)
        if length < 1e-6:
            continue
        i, j = i / length, j / length
        middle = level.centre(s)
        for i, j in ((i, j), (-i, -j)):
            # (a side of it that is climbed: the ray meets this surface)
            r = level.hit((middle[0] + 0.15 * i, middle[1] + 0.15 * j, middle[2]), (middle[0] - 0.15 * i, middle[1] - 0.15 * j, middle[2]))
            if not r or r[1] != s:
                continue
            for ladder in found:
                if (ladder[0] * i + ladder[1] * j > 0.9 and abs((middle[0] - ladder[2]) * i + (middle[1] - ladder[3]) * j) < 0.1 and
                        abs((middle[1] - ladder[3]) * i - (middle[0] - ladder[2]) * j) < 1.0):
                    ladder[4].append(p)
                    break
            else:
                found.append([i, j, middle[0], middle[1], [p]])
    out = []
    # (found grows: what stands on a deck over a ladder is a ladder of its own)
    for i, j, x, y, polygons in found:
        p = [v for polygon in polygons for v in polygon]
        across = [v[1] * i - v[0] * j for v in p]
        half, middle = (max(across) - min(across)) / 2, (max(across) + min(across)) / 2
        off = x * i + y * j
        x, y = off * i - middle * j, off * j + middle * i
        low, top = min(v[2] for v in p), max(v[2] for v in p)
        # (a body climbs until its head meets a deck: how high its feet get)
        at, most = (x + RADIUS * i, y + RADIUS * j), math.inf
        deck = level.hit((at[0], at[1], low + 0.5), (at[0], at[1], top + HEIGHT + 0.5))
        if deck:
            deck = low + 0.5 + deck[0] * (top - low + HEIGHT)
            most = deck - HEIGHT
            over = [polygon for polygon in polygons if min(v[2] for v in polygon) > deck]
            if over:
                found.append([i, j, x, y, over])
                p = [v for polygon in polygons if polygon not in over for v in polygon]
                top = max(v[2] for v in p)
            top = min(top, most)
        foot = level.ground(x + 0.4 * i, y + 0.4 * j, low + 0.5, 1.0)
        if not foot or not level.walk[foot[1]]:
            continue
        # (over its top, else beside it: the nearest place)
        end = None
        for ahead, beside in ((-0.5, 0), (-0.9, 0), (-0.3, half + 0.4), (-0.3, -half - 0.4), (-0.6, half + 0.8), (-0.6, -half - 0.8),
                              (0.3, half + 0.5), (0.3, -half - 0.5), (-0.3, half + 1.2), (-0.3, -half - 1.2), (0.7, 0)):
            at = (x + ahead * i - beside * j, y + ahead * j + beside * i)
            g = level.ground(at[0], at[1], top + 0.4, 1.3)
            if (g and level.walk[g[1]] and level.floor[g[1]] != level.floor[foot[1]] and g[0] > low + 0.7 and
                    g[0] + (LADDER_OVER if ahead < -0.2 else LADDER_BESIDE) < most):
                end = (at[0], at[1], g[0]), g[1]
                break
        start = (x + 0.4 * i, y + 0.4 * j, foot[0])
        a, turn = level.floor[foot[1]], math.atan2(-j, -i)
        if end:
            b = level.floor[end[1]]
            out.append((a, b, KIND_LADDER, start, end[0], turn))
            if end[0][2] - foot[0] <= HIGHEST_STEP_OFF:
                out.append((b, a, KIND_DROP, end[0], start))
        # (and the floors it passes, across its shaft: a jump off it to one,
        # a step onto it from one)
        passed, z = {a, level.floor[end[1]] if end else a}, low + 1.0
        while z < top - 0.6:
            for d in (0.7, 0.95, 1.2):
                g = level.ground(x + d * i, y + d * j, z, 0.3)
                if g and level.walk[g[1]] and level.floor[g[1]] not in passed:
                    c = level.floor[g[1]]
                    passed.add(c)
                    place = (x + (d + 0.1) * i, y + (d + 0.1) * j, g[0])
                    out.append((a, c, KIND_LADDER, start, place, turn))
                    if end:
                        out.append((c, b, KIND_LADDER, place, end[0], turn))
                    if g[0] - foot[0] <= HIGHEST_STEP_OFF:
                        out.append((c, a, KIND_DROP, place, start))
                    break
            z += 0.25
    return out


def teleporters(xmap, defs, level):
    ends = {TELEPORTER_SOURCE: [], TELEPORTER_TARGET: []}
    for (x, y, z), (kind,), (number,) in rows(xmap, defs, "netgame flags", "ScenarioNetgameFlags", ("position", "<3f"),
                                            ("type", "<h"), ("usage id", "<h")):
        if kind in ends:
            g = level.ground(x, y, z + 0.5, 3.5)
            if g and level.walk[g[1]]:
                ends[kind].append((number, level.floor[g[1]], (x, y, g[0])))
    out = []
    for number, f, start in ends[TELEPORTER_SOURCE]:
        for other, g, end in ends[TELEPORTER_TARGET]:
            if other == number:
                out.append((f, g, KIND_TELEPORTER, start, end))
                break
    return out


def rows(xmap, defs, name, struct_name, *fields):
    """the fields (offset, format) of each element of a scenario's block"""
    offsets = {f.name: o for o, f in defs.fields("Scenario")}
    inside = {f.name: o for o, f in defs.fields(struct_name)}
    count, address = struct.unpack("<iI", xmap.read(xmap.scenario.address + offsets[name], 8))
    size = defs.size(struct_name)
    for k in range(max(count, 0)):
        row = xmap.read(address + k * size, size)
        yield tuple(struct.unpack_from(form, row, inside[field]) for field, form in fields)


def places(xmap, defs, level):
    """the floors that matter: where players and things are put, and goals"""
    out = set()
    for name, struct_name in (("netgame flags", "ScenarioNetgameFlags"), ("player starting locations", "ScenarioPlayerStartingLocation"),
                              ("netgame equipment", "ScenarioNetgameEquipment")):
        for (p,) in rows(xmap, defs, name, struct_name, ("position", "<3f")):
            g = level.ground(p[0], p[1], p[2] + 0.5, 3.5)
            if g and level.walk[g[1]]:
                out.add(level.floor[g[1]])
    return out


def distances(level, floor, start, ends):
    """about how far a walk on a floor is from a place to others (over the
    middles of its surfaces' shared edges)"""
    members = level.floors[floor]
    if len(members) == 1:
        return [math.dist(start, e) for e in ends]
    if floor not in level.graphs:
        graph = defaultdict(list)
        for edge in level.bsp.edges:
            s, t = edge[4], edge[5]
            if 0 <= s < len(level.walk) and 0 <= t < len(level.walk) and level.floor[s] == floor and level.floor[t] == floor:
                a, b = level.bsp.vertices[edge[0]], level.bsp.vertices[edge[1]]
                middle = tuple((a[k] + b[k]) / 2 for k in range(3))
                graph[s].append((t, middle))
                graph[t].append((s, middle))
        level.graphs[floor] = graph
    graph = level.graphs[floor]
    surface = level.nearest(floor, start)
    targets = defaultdict(list)
    out = [math.inf] * len(ends)
    for k, end in enumerate(ends):
        targets[level.nearest(floor, end)].append(k)
    best = {surface: 0.0}
    heap = [(0.0, surface, start)]
    done = set()
    while heap and targets:
        cost, s, at = heapq.heappop(heap)
        if s in done:
            continue
        done.add(s)
        for k in targets.pop(s, ()):
            out[k] = cost + math.dist(at, ends[k])
        for t, middle in graph[s]:
            c = cost + math.dist(at, middle)
            if t not in done and c < best.get(t, math.inf):
                best[t] = c
                heapq.heappush(heap, (c, t, middle))
    return out


def thin(found):
    """of the links between two floors of one kind, those over 3 units apart"""
    groups = defaultdict(list)
    for link in found:
        groups[link[:3]].append(link)
    out = []
    for links in groups.values():
        kept = []
        # (the ones with the most like them near first: the safest places)
        links.sort(key=lambda a: -sum(math.dist(a[3], b[3]) < 1.0 and math.dist(a[4], b[4]) < 1.0 for b in links))
        for link in links:
            if all(math.dist(link[3], other[3]) > 3.0 for other in kept):
                kept.append(link)
        out += kept
    return out


def crouch_ways(level, name):
    """(the surfaces, the start, the end) of each place in the map's list
    that is there in this level: the ground on the way out, up to the last of
    it that is too low to stand on (none that goes on past it: there a body
    stands)"""
    out = []
    for start, end in CROUCH_WAYS.get(name, ()):
        length = math.dist(start, end)
        ground, low = [], 0
        steps = math.ceil(length / 0.02)
        for k in range(steps + 1):
            x, y, z = (a + (b - a) * (k * 0.02 / length if k < steps else 1.0) for a, b in zip(start, end))
            g = level.ground(x, y, z + 0.1, 0.2)
            if not g or not level.walk[g[1]]:
                break
            r = level.hit((x, y, g[0] + 0.02), (x, y, g[0] + HEIGHT))
            free = 0.02 + r[0] * (HEIGHT - 0.02) if r else HEIGHT
            if free < CROUCHED:
                break
            ground.append(g[1])
            if free < HEIGHT:
                low = len(ground)
        else:
            surfaces = set(ground[:low]).difference(ground[low:])
            if ground[0] in surfaces and level.floor[ground[-1]] == level.floor[ground[0]]:
                out.append((surfaces, start, end))
    return out


def cost_of(link):
    extra = {KIND_DROP: DROP_COST, KIND_JUMP: JUMP_COST, KIND_TELEPORTER: TELEPORTER_COST, KIND_LADDER: JUMP_COST,
             KIND_CROUCH: JUMP_COST}[link[2]]
    return extra + (0.0 if link[2] == KIND_TELEPORTER else math.dist(link[3], link[4]))


def ways(level, links, wanted):
    """each link's cost from its end to each floor, and the links that the
    cheapest ways from each floor to each wanted one begin with"""
    starts = defaultdict(list)
    for k, link in enumerate(links):
        starts[link[0]].append(k)
    walk = []
    for link in links:
        others = starts[link[1]]
        walk.append(dict(zip(others, distances(level, link[1], link[4], [links[k][3] for k in others]))))
    floors = sorted({f for link in links for f in link[:2]})
    cost = [{f: (0.0 if link[1] == f else math.inf) for f in floors} for link in links]
    changed = True
    while changed:
        changed = False
        for k, link in enumerate(links):
            for f in floors:
                best = min((d + cost_of(links[m]) + cost[m][f] for m, d in walk[k].items()), default=math.inf)
                if best < cost[k][f] - 1e-6:
                    cost[k][f] = best
                    changed = True
    used = set()
    for a in wanted:
        # (from the end of each link that comes in, and from its middle)
        froms = [walk[k] for k, link in enumerate(links) if link[1] == a]
        middle = level.middle(a)
        froms.append(dict(zip(starts[a], distances(level, a, middle, [links[k][3] for k in starts[a]]))))
        for row in froms:
            for f in wanted:
                if f == a or not row or f not in floors:
                    continue
                c, k = min((d + cost_of(links[m]) + cost[m][f], m) for m, d in row.items())
                hops = 0
                while c < math.inf and hops < 64:
                    used.add(k)
                    if links[k][1] == f:
                        break
                    c, k = min((d + cost_of(links[m]) + cost[m][f], m) for m, d in walk[k].items())
                    hops += 1
    return cost, used


def line_up(level, link):
    """how far back from a link's place its bot walks to first (hundredths
    of a unit), and that place's surface: far enough from the rim that the
    way there ends on this floor (a straight walk's test takes a place
    within 0.3 of a rim for the floor under it too)"""
    floor, _, kind, start, end = link[:5]
    if kind in (KIND_TELEPORTER, KIND_CROUCH):
        return 0, level.nearest(floor, start)
    if kind == KIND_LADDER:
        i, j = math.cos(link[5]), math.sin(link[5])
        r = level.hit((start[0], start[1], start[2] + 0.1), (start[0] + 0.6 * i, start[1] + 0.6 * j, start[2] + 0.1))
        if r and not level.walk[r[1]]:
            return 0, level.nearest(floor, start)
    else:
        i, j = end[0] - start[0], end[1] - start[1]
        length = math.hypot(i, j) or 1.0
        i, j = i / length, j / length
    for sides in ((0.0, 0.3, -0.3), (0.0,)):
        for back in (60, 45, 30, 0):
            found = []
            for side in sides:
                g = level.ground(start[0] - i * back / 100 - j * side, start[1] - j * back / 100 + i * side, start[2] + 0.4, 0.9)
                found.append(g[1] if g and level.floor[g[1]] == floor else None)
            if None not in found:
                return back, found[0]
    return 0, level.nearest(floor, start)


def build(xmap, defs, bsp, pathfinding):
    """a map's file, or None when no link matters"""
    if len(pathfinding) > 0xFFFF:
        return None
    level = Level(bsp, pathfinding)
    wanted = places(xmap, defs, level)
    links = thin([link for link in level.links() + teleporters(xmap, defs, level) + ladders(level) if link[0] != link[1]])
    # (and the larger floors that a player can get to from those: not the
    # tops of a canyon's walls)
    reached = list(wanted)
    for f in reached:
        reached += {link[1] for link in links if link[0] == f}.difference(reached)
    areas = {f: level.area(f) for f in reached}
    every, held, least = links, wanted, LEAST_AREA
    while True:
        wanted = held | {f for f in reached if areas[f] >= least}
        links = every
        cost, used = ways(level, links, wanted)
        while True:
            kept = [links[k] for k in sorted(used)]
            cost, again = ways(level, kept, wanted)
            if len(again) == len(kept):
                break
            links, used = kept, again
        links = kept
        floors = sorted({f for link in links for f in link[:2]}, key=lambda f: -areas.get(f, 0.0))
        if len(floors) <= MAXIMUM_FLOORS and len(links) <= MAXIMUM_LINKS:
            break
        # (too many: without the smaller floors that hold nothing; still
        # too many: none)
        if least > max(areas.values()):
            return None
        least *= 2
    if not links:
        return None
    for surfaces, start, end in crouch_ways(level, xmap.name):
        # (a new floor: no link leads to it and one link leads out; from that
        # link's end the costs are those of a walk from there)
        f, g = len(level.floors), level.floor[level.ground(end[0], end[1], end[2] + 0.3)[1]]
        froms = [k for k, link in enumerate(links) if link[0] == g]
        if g not in floors or len(floors) >= MAXIMUM_FLOORS or len(links) >= MAXIMUM_LINKS:
            continue
        walk = dict(zip(froms, distances(level, g, end, [links[k][3] for k in froms])))
        row = {h: 0.0 if h == g else min((d + cost_of(links[k]) + cost[k][h] for k, d in walk.items()), default=math.inf)
               for h in floors}
        for other in cost + [row]:
            other[f] = math.inf
        cost.append(row)
        links.append((f, g, KIND_CROUCH, start, end))
        floors.append(f)
        level.floors[g] = [s for s in level.floors[g] if s not in surfaces]
        level.floors.append(sorted(surfaces))
        level.graphs.pop(g, None)
        for s in surfaces:
            level.floor[s] = f
    number = {f: k + 1 for k, f in enumerate(floors)}
    ground = [areas.get(f, 0.0) for f in floors]
    slayer = sum(ground) - max(ground) >= SLAYER_GROUND * sum(ground)
    out = struct.pack(">4sIBBH", b"WAYS", len(level.walk), len(floors), len(links), slayer)
    for link in links:
        a, b, kind, start, end = link[:5]
        back, surface = line_up(level, link)
        out += struct.pack(">6fH6B", *start, *end, surface, number[a], number[b], kind, min(255, math.ceil(cost_of(link))),
                           int(link[5] * 128 / math.pi) & 255 if len(link) > 5 else 0, back)
    for row in cost:
        out += bytes(min(254, math.ceil(row[f])) if row[f] < math.inf else 255 for f in floors)
    out += bytes(number.get(f, 0) for f in level.floor)
    return out


def write(xmap, defs, bsp_tag, output):
    """a map's file (an empty one when no link matters); optional, so a map
    whose links fail is converted all the same, with an empty file (its bots
    then find no way to another floor)"""
    try:
        offsets = {f.name: o for o, f in defs.fields("ScenarioStructureBSP")}
        _, pointer = struct.unpack("<iI", xmap.read(bsp_tag.address + offsets["collision bsp"], 8))
        count, address = struct.unpack("<iI", xmap.read(bsp_tag.address + offsets["pathfinding surfaces"], 8))
        data = build(xmap, defs, CollisionBSP.read(xmap, pointer), xmap.read(address, max(count, 0)))
        print(f"{xmap.name}: {data[9] if data else 0} links between floors")
    except Exception as error:  # noqa: BLE001 (any failure: no links)
        data = None
        print(f"{xmap.name}: links between floors left out ({type(error).__name__}: {error})")
    output.write_bytes(data or b"")
