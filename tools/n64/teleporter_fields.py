"""A teleporter's field cut to its frame's opening.

Halo's teleporters are a scenery model (scenery\\teleporter_shield), one bent
sheet of 0.91 x 1.2 units, that stands in a frame of the level. On some maps the
frame's opening is smaller (Sidewinder 0.72 x 0.94, Gephyrophobia 0.72 x 0.98 to
1.04): the sheet's sides and its top stand inside the frame's stone, and on
Sidewinder its top edge even comes out of the lintel's upper side. The Xbox's
depth buffer hides what is inside. The N64's has steps of about distance^2 / 2048
units: from some way off a green edge showed through the stone. Here the sheet
ends FIELD_MARGIN inside the stone: what is in the opening stays as it is.
"""
import math
import struct

from .level_sight import read_solid, turned
from .ways import rows

# how far the sheet still goes into the stone (what is drawn of a frame lies
# within some hundredths of a unit of its collision, which the opening is
# found from)
FIELD_MARGIN = 0.03
# the opening is looked for in steps of this
FIELD_STEP = 1 / 64


def placements(xmap, defs, model):
    """(position, forward, left, up) of each scenery of the map that shows a model"""
    offset = next(o for o, f in defs.fields("Scenario") if f.name == "scenery palette")
    kinds, palette = struct.unpack("<iI", xmap.read(xmap.scenario.address + offset, 8))
    entry = defs.size("ScenarioSceneryPalette")
    offset = next(o for o, f in defs.fields("Object") if f.name == "model")

    def tag_at(address):
        return xmap.tag(struct.unpack("<I", xmap.read(address + 12, 4))[0])
    out = []
    for (kind,), position, angles in rows(xmap, defs, "scenery", "ScenarioScenery", ("type", "<h"), ("position", "<3f"),
                                          ("rotation", "<3f")):
        tag = tag_at(palette + kind * entry) if 0 <= kind < kinds else None
        shown = tag and tag_at(tag.address + offset)
        if shown and shown.index == model:
            out.append((position, *turned(angles)))
    return out


class Sheet:
    """a field's part: points (x y z) and triangles of one upright sheet, each
    place across (y) and up (z) once"""

    def __init__(self, points, triangles):
        self.points, self.triangles = points, triangles
        # (the middles of opening's steps, by place)
        self.cells = {}
        self.low, self.high = ([side(p[k] for p in points) for k in (1, 2)] for side in (min, max))

    def upright(self):
        """it stands across the way (an exit's plate has a disc of the same
        shader that lies flat: it is in no frame)"""
        ahead = whole = 0.0
        for corners in self.triangles:
            a, b, c = (self.points[i] for i in corners)
            u, v = [b[k] - a[k] for k in range(3)], [c[k] - a[k] for k in range(3)]
            normal = [u[k - 2] * v[k - 1] - u[k - 1] * v[k - 2] for k in range(3)]
            ahead, whole = ahead + abs(normal[0]), whole + math.hypot(*normal)
        return ahead > whole / 2

    def shares(self, y, z):
        """((corner, its share), ...) of the triangle that the place (y, z) is
        in, or of the nearest to it"""
        best, found = -math.inf, None
        for a, b, c in self.triangles:
            (_, ay, az), (_, by, bz), (_, cy, cz) = (self.points[i] for i in (a, b, c))
            area = (by - ay) * (cz - az) - (cy - ay) * (bz - az)
            if abs(area) < 1e-9:
                continue
            v = ((y - ay) * (cz - az) - (cy - ay) * (z - az)) / area
            w = ((by - ay) * (z - az) - (y - ay) * (bz - az)) / area
            inside = min(1 - v - w, v, w)
            if inside > best:
                best, found = inside, ((a, 1 - v - w), (b, v), (c, w))
        return found

    def opening(self, open_at):
        """the part of the sheet about its middle that is in the open (open_at:
        whether a point of the model is): (least y, least z, greatest y,
        greatest z), None if its middle is not"""
        size = [int((self.high[k] - self.low[k]) / FIELD_STEP) + 1 for k in (0, 1)]
        step = [(self.high[k] - self.low[k]) / size[k] for k in (0, 1)]

        def is_open(cell):
            if cell not in self.cells:
                y, z = (self.low[k] + (cell[k] + 0.5) * step[k] for k in (0, 1))
                self.cells[cell] = [sum(self.points[i][k] * share for i, share in self.shares(y, z)) for k in range(3)]
            return open_at(self.cells[cell])
        start = size[0] // 2, size[1] // 2
        if not is_open(start):
            return None
        seen, found = {start}, [start]
        for y, z in found:
            for cell in ((y - 1, z), (y + 1, z), (y, z - 1), (y, z + 1)):
                if cell not in seen and 0 <= cell[0] < size[0] and 0 <= cell[1] < size[1]:
                    seen.add(cell)
                    if is_open(cell):
                        found.append(cell)
        return tuple(self.low[k] + min(c[k] for c in found) * step[k] for k in (0, 1)) + tuple(
            self.low[k] + (max(c[k] for c in found) + 1) * step[k] for k in (0, 1))


def cut(points, triangles, bounds):
    """for each point its new place's shares (Sheet.shares), or None where it
    stays: the sheet ends at the bounds; the triangles that are left"""
    sheet = Sheet(points, triangles)
    places = [tuple(min(max(p[1 + k], bounds[k]), bounds[2 + k]) for k in (0, 1)) for p in points]

    def area(a, b, c):
        (ay, az), (by, bz), (cy, cz) = places[a], places[b], places[c]
        return (by - ay) * (cz - az) - (cy - ay) * (bz - az)
    return ([None if place == tuple(p[1:]) else sheet.shares(*place) for p, place in zip(points, places)],
            [t for t in triangles if abs(area(*t)) > 1e-9])


def opening(xmap, defs, model, points, triangles):
    """the bounds (Sheet.opening) of a field's part that hold the frames'
    openings of all the places of the map where it stands, with the margin;
    None: it stays whole"""
    sheet = Sheet(points, triangles)
    where = placements(xmap, defs, model) if sheet.upright() else ()
    if not where:
        return None
    bsp, found = read_solid(xmap), []
    for position, *axes in where:
        def open_at(p):
            return bsp.test_point([position[k] + sum(p[i] * axes[i][k] for i in range(3)) for k in range(3)]) != -1
        found.append(sheet.opening(open_at))
    if None in found:
        return None
    bounds = [min(b[k] for b in found) - FIELD_MARGIN for k in (0, 1)] + [max(b[k] for b in found) + FIELD_MARGIN for k in (2, 3)]
    return None if all(bounds[k] <= sheet.low[k] and bounds[2 + k] >= sheet.high[k] for k in (0, 1)) else bounds
