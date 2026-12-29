"""The Xbox maps' unfinished flamethrower HUD (tools/n64/merge.py finish_flamethrower_hud) without game data: the fuel's
count, the heat bar and the reticle are made from the plasma weapons' and the shotgun's own; a HUD that draws stays"""
import struct
import unittest
from types import SimpleNamespace

from tools.n64 import merge

WEAPON, FUEL, PLASMA, SHOTGUN = merge.FLAMETHROWER_HUDS
BLOCKS = ("static elements", "meter elements", "number elements", "crosshairs", "overlay elements")
# (the structures' fields that are used, each a word or, for a block, its count and place)
HUD = ("child hud", "child hud 1", "child hud 2", "child hud 3", "flags", "loaded ammo cutoff", "heat cutoff",
       "crosshair types") + tuple(
    f"{b}{end}" for b in BLOCKS for end in ("", " place"))
LAYOUT = {
    "WeaponHUDInterface": HUD,
    "WeaponHUDInterfaceStaticElement": ("state attached to", "picture"),
    "WeaponHUDInterfaceMeter": ("state attached to", "picture"),
    "WeaponHUDInterfaceNumber": ("state attached to", "allowed view type"),
    "WeaponHUDInterfaceCrosshair": ("crosshair type", "crosshair overlays", "crosshair overlays place"),
    "WeaponHUDInterfaceCrosshairOverlay": ("sequence index", "color"),
    "WeaponHUDInterfaceOverlayElement": ("state attached to", "overlays", "overlays place"),
    "WeaponHUDInterfaceOverlay": ("sequence index", "color"),
}
ROWS = {"static elements": "StaticElement", "meter elements": "Meter", "number elements": "Number",
        "crosshairs": "Crosshair", "overlay elements": "OverlayElement"}


class Definitions:
    def fields(self, name):
        return [(4 * k, SimpleNamespace(name=field)) for k, field in enumerate(LAYOUT[name])]

    def size(self, name):
        return 4 * len(LAYOUT[name])


class Map:
    """the four HUDs at 0x1000 ..., their elements from 0x2000 on"""
    def __init__(self, names=merge.FLAMETHROWER_HUDS):
        self.regions = [(0x1000, bytes(0x2000))]
        self.tags = [SimpleNamespace(group_name="wphi", name=name, address=0x1000 + 0x100 * k)
                     for k, name in enumerate(names)]
        self.end = 0x2000

    def read(self, address, size):
        for base, data in self.regions:
            if base <= address < base + len(data):
                return data[address - base:address - base + size]
        raise KeyError(address)

    def write(self, address, raw):
        for k, (base, data) in enumerate(self.regions):
            if base <= address < base + len(data):
                self.regions[k] = (base, data[:address - base] + bytes(raw) + data[address - base + len(raw):])
                return
        raise KeyError(address)

    def hud(self, name):
        return next(t.address for t in self.tags if t.name == name)

    def put(self, *words):
        place = self.end
        self.write(place, struct.pack(f"<{len(words)}I", *words))
        self.end += 4 * len(words)
        return place

    def set(self, name, field, *words):
        self.write(self.hud(name) + 4 * HUD.index(field), struct.pack(f"<{len(words)}I", *words))

    def get(self, name, field):
        return struct.unpack("<I", self.read(self.hud(name) + 4 * HUD.index(field), 4))[0]

    def rows(self, name, block):
        count, first = struct.unpack("<II", self.read(self.hud(name) + 4 * HUD.index(block), 8))
        return self.elements(count, first, "WeaponHUDInterface" + ROWS[block])

    def elements(self, count, first, kind):
        size = Definitions().size(kind)
        return [struct.unpack(f"<{size // 4}I", self.read(first + k * size, size)) for k in range(count)]


def xbox_map(**changes):
    m = Map(**changes)
    if PLASMA not in [t.name for t in m.tags]:
        return m
    m.set(PLASMA, "child hud", 1, 2, 3, 77)
    m.set(PLASMA, "flags", 1)
    m.set(PLASMA, "heat cutoff", 75)
    m.set(PLASMA, "static elements", 5, m.put(3, 50, 3, 51, 2, 52, 2, 53, 2, 54))
    m.set(PLASMA, "meter elements", 2, m.put(2, 60, 2, 61))
    m.set(PLASMA, "number elements", 1, m.put(3, 0))
    m.set(PLASMA, "crosshairs", 1, m.put(18, 1, m.put(10, 0xABC)))
    m.set(PLASMA, "overlay elements", 1, m.put(3, 1, m.put(4, 0xDEF)))
    m.set(SHOTGUN, "crosshairs", 1, m.put(0, 1, m.put(10, 0x123)))
    if WEAPON in [t.name for t in m.tags]:
        m.set(WEAPON, "loaded ammo cutoff", 10)
    return m


class FlameHudTest(unittest.TestCase):
    def test_the_fuel_takes_the_charge_s_place(self):
        m = xbox_map()
        plasma = [m.rows(PLASMA, b) for b in BLOCKS], m.read(m.hud(PLASMA), 0x100)
        self.assertTrue(merge.finish_flamethrower_hud(m, Definitions()))
        # (0: all of the weapon's ammunition, 2: its heat, 3: its charge)
        self.assertEqual(m.rows(FUEL, "static elements"), [(2, 50), (3, 51), (2, 52), (2, 53), (2, 54)])
        self.assertEqual(m.rows(FUEL, "meter elements"), [(2, 60), (2, 61)])
        # (the count in every view, split screen's too)
        self.assertEqual(m.rows(FUEL, "number elements"), [(0, 0)])
        icon, = m.rows(FUEL, "overlay elements")
        self.assertEqual((icon[0], m.elements(*icon[1:], "WeaponHUDInterfaceOverlay")), (0, [(0, 0xDEF)]))
        self.assertEqual([(kind, m.elements(count, first, "WeaponHUDInterfaceCrosshairOverlay"))
                          for kind, count, first in m.rows(FUEL, "crosshairs")],
                         [(3, [(1, 0xABC)]), (10, [(3, 0xABC)]), (8, [(4, 0xABC)])])
        self.assertEqual(m.get(FUEL, "crosshair types"), 1 << 3 | 1 << 10 | 1 << 8)
        self.assertEqual(m.get(FUEL, "child hud 3"), 77)
        self.assertEqual((m.get(FUEL, "flags"), m.get(FUEL, "heat cutoff")), (1, 0))
        # the reticle, and what the HUD warns at: the heat, the fuel left in the tank
        self.assertEqual(m.rows(WEAPON, "crosshairs"), m.rows(SHOTGUN, "crosshairs"))
        self.assertEqual((m.get(WEAPON, "crosshair types"), m.get(WEAPON, "heat cutoff")), (1, 60))
        self.assertEqual(m.get(WEAPON, "loaded ammo cutoff"), 20)
        # the plasma weapons' own is as it was
        self.assertEqual(([m.rows(PLASMA, b) for b in BLOCKS], m.read(m.hud(PLASMA), 0x100)), plasma)

    def test_it_is_made_once(self):
        m = xbox_map()
        self.assertTrue(merge.finish_flamethrower_hud(m, Definitions()))
        made = list(m.regions)
        self.assertFalse(merge.finish_flamethrower_hud(m, Definitions()))
        self.assertEqual(m.regions, made)

    def test_a_hud_that_draws_stays(self):
        for name, block in [(name, b) for name in (WEAPON, FUEL) for b in BLOCKS]:
            m = xbox_map()
            m.set(name, block, 1, m.put(9, 0, 0))
            before = list(m.regions)
            self.assertFalse(merge.finish_flamethrower_hud(m, Definitions()), (name, block))
            self.assertEqual(m.regions, before)

    def test_a_map_without_one_of_them_stays(self):
        for name in merge.FLAMETHROWER_HUDS:
            m = xbox_map(names=[n for n in merge.FLAMETHROWER_HUDS if n != name])  \
                if name != SHOTGUN else self.without_shotgun()
            before = list(m.regions)
            self.assertFalse(merge.finish_flamethrower_hud(m, Definitions()), name)
            self.assertEqual(m.regions, before)

    @staticmethod
    def without_shotgun():
        m = xbox_map()
        m.tags = [t for t in m.tags if t.name != SHOTGUN]
        return m

    def test_other_elements_are_not_guessed(self):
        m = xbox_map()
        m.set(PLASMA, "static elements", 4)
        self.assertFalse(merge.finish_flamethrower_hud(m, Definitions()))
        m = xbox_map()
        m.set(SHOTGUN, "crosshairs", 2)
        self.assertFalse(merge.finish_flamethrower_hud(m, Definitions()))


if __name__ == "__main__":
    unittest.main()
