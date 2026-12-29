"""The game types a Custom Edition map has the places for (ce_prepare.py's
map_game_types, the third part of a line of maps/custom.list)."""

import struct
import unittest
from types import SimpleNamespace
from unittest import mock

from tools.n64 import ce_prepare as ce

# (scenario_definitions.h's: the block's place in the scenario, the size of one)
FLAGS, SIZE = 0x378, 148
FLAG, BALL, TRACK, HILL = 0, 2, 3, 8


class GameTypes(unittest.TestCase):
    def types(self, *places):
        """the game types of a map with these (type, number) places"""
        flags = b"".join(bytes(16) + struct.pack("<hh", *p) + bytes(SIZE - 20) for p in places)
        memory = bytes(FLAGS) + struct.pack("<II", len(places), FLAGS + 8) + flags
        xmap = SimpleNamespace(scenario=SimpleNamespace(address=0), read=lambda at, size: memory[at:at + size])
        with mock.patch("tools.n64.xboxmap.XboxMap", return_value=xmap):
            return ce.map_game_types("a.map")

    def test_every_place(self):
        self.assertEqual(self.types((FLAG, 0), (FLAG, 1), (HILL, 0), (BALL, 0), (TRACK, 0), (TRACK, 1)),
                         ["ctf", "king", "oddball", "race"])

    def test_no_places(self):
        self.assertEqual(self.types(), [])

    def test_a_flag_for_each_team(self):
        self.assertEqual(self.types((FLAG, 0)), [])
        self.assertEqual(self.types((FLAG, 0), (FLAG, 0)), [])

    def test_a_hill_with_an_area(self):
        self.assertEqual(self.types((HILL, 0)), ["king"])
        self.assertEqual(self.types((HILL, 0), (HILL, 0)), [])
        self.assertEqual(self.types((HILL, 0), (HILL, 0), (HILL, 0)), ["king"])

    def test_the_game_starts_with_hill_0_or_the_first(self):
        self.assertEqual(self.types((HILL, 1)), ["king"])
        self.assertEqual(self.types((HILL, 1), (HILL, 1), (HILL, 2)), [])
        self.assertEqual(self.types((HILL, 0), (HILL, 0), (HILL, 1), (HILL, 1), (HILL, 1)), [])

    def test_a_track_of_two_marks(self):
        self.assertEqual(self.types((TRACK, 0)), [])
        self.assertEqual(self.types((TRACK, 0), (TRACK, 1)), ["race"])


if __name__ == "__main__":
    unittest.main()
