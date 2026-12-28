"""Where a view of a level can be from in a game: never from inside the
level's solid. level_panels.hidden_caps counts a view that would show a
panel drawn over something only when one of its eyes can occur.

The cameras of a game (source/camera/director.c
director_choose_camera_game): the first-person camera at a unit's eye
(first_person_camera.c), the following camera in a vehicle seat
(following_camera.c: the seat's camera marker and its camera track's
offset), and after a death the dead camera (dead_camera.c: 2 to 6 units
from the dead body, or 15 seconds later in a multiplayer game from
another player's unit). The observer (observer.c observer_postcheck)
moves a camera from its focus back along the view only up to the first
surface, 0.02 unit short of it (observer_check_penetration). The dead
camera's focus is the body's middle and the first person's is inside the
unit, both in open air: those eyes are never inside the collision BSP's
solid -- behind a wall, inside a hull, or outside the level, which a BSP
closes as solid. The following camera's focus is first moved by its
offset without that test (up to the track's offset and as far again
forward): on a map that places vehicles an eye inside solid counts when
open air is within twice the longest camera track's offset plus
VEHICLE_MARGIN (the seat's camera marker). The flying, orbiting and
editor cameras are debug cameras: they need the black button held a
second (director_update_controls), which the N64's controls never send (a
tap only, xdk_input.c), or a debug mode. A scripted camera (hs.c
camera_set; camera_scripting.c) is placed without that test: on a map
that has scripts or cutscene camera points every eye counts. After the
observer, a camera effect moves the eye again (main.c, effects/
player_effects.c player_effect_get_camera_effect_matrix): a damage
effect's camera impulse (its pushback and jitter) and shaking, and the
continuous damage effects' shaking added up; their largest from the
map's tags, twice, is added to every distance here.

So an eye counts unless it lies inside solid, that far from open air.
Where a body can be thrown, or a vehicle or a dead camera can go, is not
worked out: explosions add up without a bound (units/bipeds.c
biped_accelerate), so any open air can hold an eye. A view's eyes are a
polygon (the covered part, moved back along the view): it is left out
only when no collision surface comes within that distance (and TOUCH) of
it and its middle is inside solid, so that every one of its eyes is."""

import math
import struct

# a collision surface this near the eyes' polygon counts as crossing it
# (units; the observer keeps a camera 0.02 unit off a surface)
TOUCH = 1.0 / 64
# a vehicle seat's camera marker above its vehicle, at most (units)
VEHICLE_MARGIN = 3.0
# the camera effects' largest move, this many times (impulse, shaking)
EFFECT_TIMES = 2.0
# the cells of the surfaces' grid (units)
CELL = 4.0


class PossibleEyes:
    """possible(polygon) -> whether a view can be from an eye of a convex
    polygon (3D, on one plane) in a game; worked out on the first call"""

    def __init__(self, xmap, defs, bsp_tag):
        self.map, self.defs, self.bsp_tag = xmap, defs, bsp_tag
        self.ready = False
        self.bsp = None
        self.reach = 0.0
        self.stats = {"views": 0, "left out": 0}

    def __call__(self, polygon):
        if not self.ready:
            self.prepare()
        self.stats["views"] += 1
        if self.bsp is None or self.crossed(polygon):
            return True
        middle = tuple(sum(p[k] for p in polygon) / len(polygon) for k in range(3))
        if self.bsp.test_point(middle) != self.solid:
            return True
        self.stats["left out"] += 1
        return False

    def fields(self, name):
        return {f.name: o for o, f in self.defs.fields(name)}

    def rows(self, field, struct_name):
        count, pointer = struct.unpack("<iI", self.map.read(self.map.scenario.address + self.fields("Scenario")[field], 8))
        return [pointer + i * self.defs.size(struct_name) for i in range(max(count, 0))]

    def prepare(self):
        self.ready = True
        from .collision import CollisionBSP, NONE
        if self.rows("cutscene camera points", "ScenarioCutsceneCameraPoint") or self.rows("scripts", "ScenarioScript"):
            return
        # (the camera effects: one impulse and one shake at a time, the
        # continuous effects' shaking added up)
        df, cf = self.fields("DamageEffect"), self.fields("ContinuousDamageEffect")
        f32 = lambda t, o: abs(struct.unpack("<f", self.map.read(t.address + o, 4))[0])
        effects = [t for t in self.map.tags if t.group_name == "jpt!"]
        impulse = max([f32(t, df["temporary camera impulse pushback"]) + max(f32(t, df["jitter"]), f32(t, df["jitter"] + 4))
                       for t in effects] + [0.0])
        shake = max([f32(t, df["camera shaking random translation"]) for t in effects] + [0.0])
        continuous = sum(f32(t, cf["camera shaking random translation"]) for t in self.map.tags if t.group_name == "cdmg")
        self.reach = EFFECT_TIMES * (impulse + shake) + continuous
        if self.rows("vehicles", "ScenarioVehicle"):
            # (the longest camera track's offset, twice, and the marker)
            tf, cf = self.fields("CameraTrack"), self.fields("CameraTrackControlPoint")
            size = self.defs.size("CameraTrackControlPoint")
            longest = 0.0
            for t in (t for t in self.map.tags if t.group_name == "trak"):
                count, pointer = struct.unpack("<iI", self.map.read(t.address + tf["control points"], 8))
                for i in range(max(count, 0)):
                    p = struct.unpack("<3f", self.map.read(pointer + i * size + cf["position"], 12))
                    longest = max(longest, math.sqrt(p[0] * p[0] + p[1] * p[1] + p[2] * p[2]))
            self.reach += 2.0 * longest + VEHICLE_MARGIN
        self.stats["reach"] = round(self.reach, 2)
        bo = self.fields("ScenarioStructureBSP")
        count, pointer = struct.unpack("<iI", self.map.read(self.bsp_tag.address + bo["collision bsp"], 8))
        if count <= 0:
            return
        bsp = CollisionBSP.read(self.map, pointer)
        self.solid = NONE
        # (every surface's polygon fanned into triangles: one-sided,
        # two-sided and breakable ones)
        self.grid = {}
        surfaces = 0
        for s in range(len(bsp.surfaces)):
            corners = [tuple(bsp.vertices[v][:3]) for v in bsp.surface_polygon(s)]
            for i in range(1, len(corners) - 1):
                t = (corners[0], corners[i], corners[i + 1])
                for key in _cells([min(p[k] for p in t) for k in range(3)], [max(p[k] for p in t) for k in range(3)]):
                    self.grid.setdefault(key, []).append(t)
            surfaces += 1
        self.bsp = bsp
        self.stats["surfaces"] = surfaces

    def crossed(self, polygon):
        """whether a collision surface comes within reach (and TOUCH) of
        the polygon"""
        from .level_panels import _distance
        near = self.reach + TOUCH
        lo = [min(p[k] for p in polygon) - near for k in range(3)]
        hi = [max(p[k] for p in polygon) + near for k in range(3)]
        if _normal(polygon) is None:
            return True
        seen = set()
        for key in _cells(lo, hi):
            for t in self.grid.get(key, ()):
                if id(t) in seen:
                    continue
                seen.add(id(t))
                if any(max(p[k] for p in t) < lo[k] or min(p[k] for p in t) > hi[k] for k in range(3)):
                    continue
                if _distance(polygon, list(t)) <= near:
                    return True
        return False


def _cells(lo, hi):
    for x in range(math.floor(lo[0] / CELL), math.floor(hi[0] / CELL) + 1):
        for y in range(math.floor(lo[1] / CELL), math.floor(hi[1] / CELL) + 1):
            for z in range(math.floor(lo[2] / CELL), math.floor(hi[2] / CELL) + 1):
                yield (x, y, z)


def _normal(polygon):
    n = (0.0, 0.0, 0.0)
    for i in range(1, len(polygon) - 1):
        n = _add(n, _cross(_sub(polygon[i], polygon[0]), _sub(polygon[i + 1], polygon[0])))
    length = math.sqrt(_dot(n, n))
    return tuple(c / length for c in n) if length > 1e-12 else None


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
