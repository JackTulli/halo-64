"""The Xbox maps' unfinished flamethrower (tools/n64/convert.py flame_hurts) without game data: its flame gets the
damage of its own explosion as impact damage; a finished flame, the PC version's or a map author's, stays as it is"""
import struct
import unittest
from types import SimpleNamespace

from tools.n64.convert import FLAME, flame_hurts
from tools.n64.xboxmap import XboxMap

NONE = 0xFFFFFFFF
# the fields that flame_hurts reads (made up here: their places are not the game's)
FIELDS = {"Projectile": (("impact damage", 16), ("effect", 16), ("projectile material response", 12)),
          "ProjectileMaterialResponse": (("flags", 2), ("default response", 2), ("potential response", 2)),
          "Effect": (("events", 12),), "EffectEvent": (("parts", 12),), "EffectPart": (("type", 16),)}
BASE, EFFECT, EVENT, PARTS, RESPONSES = 0x1000, 0x1100, 0x1200, 0x1300, 0x1400
DAMAGE = 0xE4780305


class Definitions:
    def fields(self, name):
        offset = 0
        for field, size in FIELDS[name]:
            yield offset, SimpleNamespace(name=field)
            offset += size

    def size(self, name):
        return sum(size for _, size in FIELDS[name])


def made(responses, damage=NONE, name=FLAME, parts=(2, 3), map_name="carousel"):
    """a map: the flame (tag 0), its explosion (1) with a particle (2) and a damage effect (3)"""
    memory = bytearray(0x800)
    struct.pack_into("<8I", memory, 0, 0, 0, 0, damage, 0, 0, 0, 1)
    struct.pack_into("<iI", memory, 32, len(responses), RESPONSES)
    struct.pack_into("<iI", memory, EFFECT - BASE, 1, EVENT)
    struct.pack_into("<iI", memory, EVENT - BASE, len(parts), PARTS)
    for k, part in enumerate(parts):
        struct.pack_into("<4I", memory, PARTS - BASE + 16 * k, 0, 0, 0, part)
    for k, (response, potential) in enumerate(responses):
        struct.pack_into("<3h", memory, RESPONSES - BASE + 6 * k, 0, response, potential)
    xmap = XboxMap.__new__(XboxMap)
    xmap.name = map_name
    xmap.tag_data = bytes(memory)
    xmap.regions = [(BASE, xmap.tag_data)]
    tags = ((name, "proj", BASE, 0), ("flame detonation", "effe", EFFECT, 1), ("smoke", "part", 0, 2),
            ("explosion", "jpt!", 0, DAMAGE))
    xmap.tags = [SimpleNamespace(name=n, group_name=g, address=address, datum=datum) for n, g, address, datum in tags]
    return xmap


class FlameTest(unittest.TestCase):
    def stays(self, *arguments, **named):
        xmap = made(*arguments, **named)
        before = xmap.tag_data
        self.assertFalse(flame_hurts(xmap, Definitions()))
        self.assertEqual(xmap.regions, [(BASE, before)])

    def test_the_unfinished_flame_gets_its_explosions_damage(self):
        xmap = made([(0, 0)] * 31)
        before = xmap.tag_data
        self.assertTrue(flame_hurts(xmap, Definitions()))
        self.assertEqual(xmap.u32(BASE + 12), DAMAGE)
        # nothing else, the responses too: the flame still disappears
        self.assertEqual(xmap.tag_data, before[:12] + struct.pack("<I", DAMAGE) + before[16:])
        self.assertEqual(xmap.regions, [(BASE, xmap.tag_data)])

    def test_a_finished_flame_stays(self):
        self.stays([(0, 0)] * 31, damage=3)
        self.stays([(0, 0)] * 30 + [(4, 0)])
        self.stays([(0, 2)] + [(0, 0)] * 30)

    def test_no_damage_or_two_in_the_explosion(self):
        self.stays([(0, 0)] * 31, parts=(2,))
        self.stays([(0, 0)] * 31, parts=(3, 3))

    def test_another_projectile_stays(self):
        self.stays([(0, 0)] * 31, name=r"weapons\pistol\bullet")

    def test_only_the_xbox_games_own_maps_change(self):
        self.stays([(0, 0)] * 31, map_name="unlisted_multiplayer")
        self.stays([(0, 0)] * 31, map_name="timberland")


if __name__ == "__main__":
    unittest.main()
