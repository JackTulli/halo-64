"""The Xbox maps' flamethrower in a player's hands (tools/n64/convert.py flamethrower_is_carried) without game data:
its empty class of animations uses the rifle's lists, and the marker by which the right hand holds the gun becomes
straight; a finished class, and the maps that are not the Xbox's multiplayer maps, stay as they are"""
import struct
import unittest
from types import SimpleNamespace

from tools.n64.convert import FLAMETHROWER, PLAYER_ANIMATIONS, flamethrower_is_carried
from tools.n64.xboxmap import XboxMap

GRAPH = "ModelAnimationsAnimationGraph"
# the fields that flamethrower_is_carried reads (made up here: their places are not the game's)
FIELDS = {"ModelAnimations": (("objects", 12), ("units", 12)),
          GRAPH + "UnitSeat": (("label", 32), ("weapons", 12)),
          GRAPH + "Weapon": (("name", 32), ("grip marker", 32), ("right yaw per frame", 4), ("up pitch per frame", 4),
                             ("animations", 12), ("ik point", 12), ("weapon types", 12)),
          GRAPH + "WeaponType": (("label", 32), ("animations", 12)),
          GRAPH + "UnitSeatikPoint": (("marker", 32), ("attach to marker", 32)),
          "Model": (("markers", 12),), "ModelMarker": (("name", 32), ("instances", 12)),
          "ModelMarkerInstance": (("node index", 4), ("translation", 12), ("rotation", 16))}
BASE = 0x1000
# the gun's markers (numbers that a float has exactly): the place and the rotation of each
MARKERS = {"cyborg left hand": [(0.125, 0.0, 0.25, 0.5, 0.5, 0.5, 0.5)],
           "flood right hand": [(-0.140625, 0.0078125, -0.0234375, -0.5, 0.5, 0.25, 0.75),
                                (-0.125, 0.0, -0.0234375, 0.5, 0.5, 0.25, 0.75)]}
STRAIGHT = (0.0, 0.0, 0.0, 1.0)
EMPTY = (-1,) * 4
RIFLE, SNIPER, ASSAULT = (7, -1, 8, 9), (20, -1, 21), (22, 23, 24)
MISSILE = ("missile", (5.0, 6.0), (1, 2, 3, 4), ("left hand cyborg",), (("sr", (5, 6, 7)),))


class Definitions:
    def fields(self, name):
        offset = 0
        for field, size in FIELDS[name]:
            yield offset, SimpleNamespace(name=field)
            offset += size

    def size(self, name):
        return sum(size for _, size in FIELDS[name])


def support(animations=EMPTY, types=(("ft", (-1, -1, -1)),), hands=("left hand cyborg",), aim=(1.0, 2.0)):
    return "support", aim, animations, hands, types


def rifle(types=(("ar", ASSAULT), ("sr", SNIPER))):
    return "rifle", (3.0, 4.0), RIFLE, ("left hand cyborg",), types


def made(seats, map_name="carousel", names=(PLAYER_ANIMATIONS, FLAMETHROWER)):
    """a map: the player's animations with these seats (lists of classes) and the gun's model with its markers"""
    memory = bytearray()

    def put(raw):
        memory.extend(raw)
        return BASE + len(memory) - len(raw)

    def text(value):
        return value.encode().ljust(32, b"\0")

    def block(rows):
        rows = list(rows)
        return struct.pack("<iII", len(rows), put(b"".join(rows)) if rows else 0, 0)

    def numbers(values):
        return struct.pack("<iII", len(values), put(struct.pack(f"<{len(values)}h", *values)) if values else 0, 0)

    def weapon(name, aim, animations, hands, types):
        return (text(name) + text("") + struct.pack("<2f", *aim) + numbers(animations)
                + block(text("left hand") + text(hand) for hand in hands)
                + block(text(label) + numbers(values) for label, values in types))

    graph = put(bytes(12) + block(text(label) + block(weapon(*c) for c in classes) for label, classes in seats))
    model = put(block(text(name) + block(struct.pack("<I7f", 0, *place) for place in places)
                      for name, places in MARKERS.items()))
    xmap = XboxMap.__new__(XboxMap)
    xmap.name, xmap.tag_data = map_name, bytes(memory)
    xmap.regions = [(BASE, xmap.tag_data)]
    xmap.tags = [SimpleNamespace(name=names[0], group_name="antr", address=graph),
                 SimpleNamespace(name=names[0], group_name="mode", address=0),
                 SimpleNamespace(name=names[1], group_name="weap", address=0),
                 SimpleNamespace(name=names[1], group_name="mode", address=model)]
    return xmap


def seen(xmap):
    """the seats as they are read back: {seat: {class: (right hand, aim, animations, left hand, {type: animations})}},
    and the gun's markers"""
    defs = Definitions()

    def at(name, field):
        return next(o for o, f in defs.fields(name) if f.name == field)

    def rows(address, name, field, row):
        count, first = struct.unpack("<iI", xmap.read(address + at(name, field), 8))
        return [first + k * defs.size(row) for k in range(count)]

    def numbers(address):
        count, first = struct.unpack("<iI", xmap.read(address, 8))
        return struct.unpack(f"<{count}h", xmap.read(first, 2 * count)) if count else ()

    row = GRAPH + "Weapon"
    seats = {xmap.cstring(s): {
        xmap.cstring(c): (xmap.cstring(c + 32), struct.unpack("<2f", xmap.read(c + 64, 8)),
                          numbers(c + at(row, "animations")),
                          tuple(xmap.cstring(h + 32) for h in rows(c, row, "ik point", GRAPH + "UnitSeatikPoint")),
                          {xmap.cstring(t): numbers(t + 32)
                           for t in rows(c, row, "weapon types", GRAPH + "WeaponType")})
        for c in rows(s, GRAPH + "UnitSeat", "weapons", row)}
        for s in rows(xmap.tags[0].address, "ModelAnimations", "units", GRAPH + "UnitSeat")}
    markers = {xmap.cstring(m): [struct.unpack("<7f", xmap.read(p + 4, 28))
                                 for p in rows(m, "ModelMarker", "instances", "ModelMarkerInstance")]
               for m in rows(xmap.tags[3].address, "Model", "markers", "ModelMarker")}
    return seats, markers


class FlamethrowerCarriedTest(unittest.TestCase):
    def cured(self, xmap):
        self.assertTrue(flamethrower_is_carried(xmap, Definitions()))
        self.assertEqual(xmap.regions, [(BASE, xmap.tag_data)])
        return seen(xmap)

    def stays(self, *arguments, **named):
        xmap = made(*arguments, **named)
        before = xmap.tag_data
        self.assertFalse(flamethrower_is_carried(xmap, Definitions()))
        self.assertEqual((xmap.tag_data, xmap.regions), (before, [(BASE, before)]))

    def test_the_empty_class_uses_the_rifles_lists(self):
        xmap = made([("stand", [MISSILE, rifle(), support()]), ("crouch", [support(), rifle()])])
        before, _ = seen(xmap)
        after, _ = self.cured(xmap)
        for seat in ("stand", "crouch"):
            self.assertEqual(after[seat]["support"],
                             ("flood right hand", (3.0, 4.0), RIFLE, ("cyborg left hand",), {"ft": SNIPER}))
            self.assertEqual(after[seat]["rifle"], before[seat]["rifle"])
        self.assertEqual(after["stand"]["missile"], before["stand"]["missile"])
        # once: the second time the class is a finished one
        self.assertFalse(flamethrower_is_carried(xmap, Definitions()))

    def test_the_gun_lies_straight_at_its_place_in_the_right_hand(self):
        _, markers = self.cured(made([("stand", [rifle(), support()])]))
        self.assertEqual(markers, {"cyborg left hand": MARKERS["cyborg left hand"],
                                   "flood right hand": [p[:3] + STRAIGHT for p in MARKERS["flood right hand"]]})

    def test_a_passengers_shorter_type_stays(self):
        after, _ = self.cured(made([("W-passenger", [rifle(), support(types=(("ft", (-1,)),), hands=())])]))
        self.assertEqual(after["W-passenger"]["support"],
                         ("flood right hand", (3.0, 4.0), RIFLE, (), {"ft": (-1,)}))

    def test_a_seat_without_the_gun_stays(self):
        # (a tank's: the class has no type for the flamethrower)
        xmap = made([("scorpion", [rifle(), support(types=(("", ()),))]), ("stand", [rifle(), support()])])
        before, _ = seen(xmap)
        after, _ = self.cured(xmap)
        self.assertEqual(after["scorpion"], before["scorpion"])

    def test_a_finished_class_stays(self):
        self.stays([("stand", [rifle(), support(animations=(0, -1, -1, -1))])])
        self.stays([("stand", [rifle(), ("flamethrower",) + support()[1:]])])

    def test_nothing_to_lend(self):
        self.stays([("stand", [support()])])
        self.stays([("stand", [rifle(types=(("ar", ASSAULT),)), support()])])
        self.stays([("stand", [rifle(), support()])], names=("characters\\elite\\elite", FLAMETHROWER))
        self.stays([("stand", [rifle(), support()])], names=(PLAYER_ANIMATIONS, "weapons\\pistol\\pistol"))

    def test_only_the_xboxs_multiplayer_maps(self):
        for name in ("c20", "d20", "gephyrophobia", "a_custom_map"):
            self.stays([("stand", [rifle(), support()])], map_name=name)


if __name__ == "__main__":
    unittest.main()
