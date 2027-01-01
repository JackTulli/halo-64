"""The ball and the box around an object's collision BSP: what lies outside one
of them, the BSP need not be asked about (source/physics/collision_models.c
n64_bsp_out_of_reach, n64_bsp_box_...).

A ray or a point meets a BSP's solid space, a sphere its surfaces. A ball that
holds all vertices is not always enough: where a BSP's planes leave a piece of
solid space open, a ray is stopped outside the surfaces too. So the solid
cells are cut out of a big cube, by the nodes' planes from the root down, and
the ball must hold their corners as well. The cells are cut a little too
large, so that a thin piece that rounding finds on the N64 is among them. A
BSP whose solid space goes far past its surfaces, or to the cube's sides, has
no ball: it is always asked. Nor has one with a surface so thin that its
corners may lie in a line: the game's tests find such a surface anywhere along
that line.

The ball is written in the blocks' third words, the address of a definition
that only the original's tools use: centre and radius in those of the first
four blocks. Radius 0: no ball.

The box holds the same corners as the ball, along the node's own axes: the ball
around a tall tree's thin trunk is a hundred times as large. It is written in the
next three blocks, one axis each: the low end and the high end in 256ths. Both 0:
no box (a BSP without a ball has none)."""

import math
import struct

from .collision import CHILD_BIAS, NONE

CUBE = 1000.0    # half its side; a model is a few units
CELL_ROOM = 1e-4  # a cell is this much too large on each side
FAR = 1.5         # solid space this much farther than the surfaces: no ball
THIN = 1 / 512    # a surface less wide than this: no ball

# the ball's room for the N64's rounding: a part of the radius, a length, and
# a part of the centre's distance from the node (its matrix is not exactly
# square)
ROOM_PART = 1 / 64
ROOM = 1 / 64
ROOM_CENTRE = 1 / 256

WORDS = (8, 20, 32, 44)

BOX_UNIT = 256      # the box's ends are whole numbers of this part of a unit
BOX_ROOM = 1 / 64   # for the rounding of the N64's walk
BOX_WORDS = (56, 68, 80)


def _cube():
    c = [(x, y, z) for x in (-CUBE, CUBE) for y in (-CUBE, CUBE) for z in (-CUBE, CUBE)]
    return [[c[i] for i in face] for face in
            ((0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5))]


def _cut(cell, normal, distance, side):
    """a cell's (a list of convex faces) part on a plane's side (1 the front)"""
    i, j, k = normal
    faces, rim = [], []
    for face in cell:
        away = [side * (i * x + j * y + k * z - distance) for x, y, z in face]
        kept = []
        for n, (point, a) in enumerate(zip(face, away)):
            other, b = face[n - len(face) + 1], away[n - len(face) + 1]
            if a >= 0:
                kept.append(point)
            if a > 0 > b or a < 0 < b:
                t = a / (a - b)
                kept.append(tuple(p + t * (q - p) for p, q in zip(point, other)))
        if len(kept) >= 3:
            faces.append(kept)
            rim += [p for p in kept if abs(i * p[0] + j * p[1] + k * p[2] - distance) < 1e-6 * max(1.0, abs(distance))]
    if len(rim) >= 3:
        # the new face: its corners in turn about their middle
        middle = [sum(p[n] for p in rim) / len(rim) for n in range(3)]
        axis = max(range(3), key=lambda n: abs(normal[n]))
        u, v = (axis + 1) % 3, (axis + 2) % 3
        rim.sort(key=lambda p: math.atan2(p[v] - middle[v], p[u] - middle[u]))
        faces.append(rim)
    return faces


def solid_corners(nodes, planes):
    """the corners of the solid cells; nodes (plane, back, front) with a
    child as stored (collision.py child16)"""
    corners = []
    cells = [(0, _cube(), 1)]
    while cells:
        node, cell, depth = cells.pop()
        # (a way down that is longer than the table comes to a node again)
        if node >= len(nodes) or depth > len(nodes):
            raise ValueError("an object's collision BSP: 3D node index outside the table or node cycle")
        plane, back, front = nodes[node]
        i, j, k, d = planes[plane]
        for child, side in ((back, -1), (front, 1)):
            child += CHILD_BIAS
            if child < NONE:
                continue  # an empty leaf
            part = _cut(cell, (i, j, k), d - side * CELL_ROOM, side)
            if not part:
                continue
            if child == NONE:
                corners += [p for face in part for p in face]
            else:
                cells.append((child, part, depth + 1))
    return corners


def width(corners):
    """how wide a surface is across its longest side or diagonal"""
    if len(corners) < 3:
        return 0.0
    a, b = max(((p, q) for p in corners for q in corners), key=lambda pair: math.dist(*pair))
    length = math.dist(a, b)
    if not length:
        return 0.0
    along = [(q - p) / length for p, q in zip(a, b)]
    out = []
    for corner in corners:
        i, j, k = (q - p for p, q in zip(a, corner))
        out.append(math.hypot(j * along[2] - k * along[1], k * along[0] - i * along[2], i * along[1] - j * along[0]))
    return max(out)


def surface_corners(surfaces, edges, vertices):
    """each surface's corners, by its ring of edges (from and to vertex, the
    next edge for the left and the right surface, the two surfaces). An empty
    list if the edges do not come round"""
    for index, first in enumerate(surfaces):
        corners, edge = [], first
        while not corners or edge != first:
            if not 0 <= edge < len(edges) or len(corners) == len(edges):
                corners = []
                break
            start, end, left_next, right_next, left, right = edges[edge]
            corners.append(vertices[end if right == index else start])
            edge = right_next if right == index else left_next
        yield corners


def bounds(nodes, planes, vertices, surfaces=()):
    """((centre, radius), box) with the room in them, or None. surfaces: the
    corners of each. box: each axis's low and high end in 256ths, or None"""
    if not nodes or not vertices or any(width(corners) < THIN for corners in surfaces):
        return None
    centre = [(min(v[n] for v in vertices) + max(v[n] for v in vertices)) / 2 for n in range(3)]
    radius = max(math.dist(centre, v) for v in vertices)
    cells = solid_corners(nodes, planes)
    solid = max((math.dist(centre, p) for p in cells), default=0.0)
    if solid > radius * FAR + ROOM or any(abs(n) >= CUBE for p in cells for n in p):
        return None
    radius = max(radius, solid)
    box = []
    for n in range(3):
        along = [v[n] for v in vertices] + [p[n] for p in cells]
        box.append((math.floor((min(along) - BOX_ROOM) * BOX_UNIT), math.ceil((max(along) + BOX_ROOM) * BOX_UNIT)))
    if any(low < -0x8000 or high > 0x7FFF for low, high in box):
        box = None
    return (centre, radius * (1 + ROOM_PART) + ROOM + math.hypot(*centre) * ROOM_CENTRE), box


def write_bounds(data, offset):
    """writes the ball and the box of the BSP (its blocks finished, in the
    compact layout) at an offset of the image's bytes"""
    def rows(block, fmt):
        count, address = struct.unpack_from(">iI", data, offset + 12 * block)
        size = struct.calcsize(fmt)
        return [struct.unpack_from(fmt, data, address + n * size) for n in range(max(count, 0))]
    vertices = [v[:3] for v in rows(7, ">3fi")]
    surfaces = surface_corners([row[1] for row in rows(5, ">iiBBh")], rows(6, ">6h"), vertices)
    try:
        found = bounds(rows(0, ">3h"), rows(1, ">4f"), vertices, surfaces)
    except IndexError:  # (a damaged map: a number past its table)
        found = None
    if found is not None:
        (centre, radius), box = found
        for place, value in zip(WORDS, (*centre, radius)):
            struct.pack_into(">f", data, offset + place, value)
        for place, ends in zip(BOX_WORDS, box or ()):
            struct.pack_into(">2h", data, offset + place, *ends)
    return found
