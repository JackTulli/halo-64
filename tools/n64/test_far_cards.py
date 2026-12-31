"""Tests of the far versions of trees (far_cards.py): python -m unittest tools.n64.test_far_cards"""
import unittest

from .far_cards import FAR_CARDS, cards, kept


class FarCardTests(unittest.TestCase):
    # three cards: two triangles that share two points, by number in one part of
    # the model and by place in another, and one alone
    POINTS = [(0, 0, 0), (2, 0, 0), (2, 0, 2), (0, 0, 2),
              (5, 5, 5), (6, 5, 5), (5, 6, 5),
              (9, 0, 0), (9, 1, 0), (9, 1, 1), (9, 0, 0), (9, 1, 1), (9, 0, 1)]
    TRIANGLES = [(4, 5, 6), (0, 1, 2), (7, 8, 9), (0, 2, 3), (10, 11, 12)]

    def test_what_shares_a_point_is_one_card(self):
        self.assertEqual(cards(self.POINTS, self.TRIANGLES), [0, 1, 2, 1, 2])

    def test_a_card_grows_about_its_middle_or_a_corner(self):
        (whole, places), (corner, moved) = kept(self.POINTS, self.TRIANGLES, ((1, -1, 2.0), (2, 0, 3.0)))
        self.assertEqual(whole, [(0, 1, 2), (0, 2, 3)])
        self.assertEqual(places, {0: (-1, 0, -1), 1: (3, 0, -1), 2: (3, 0, 3), 3: (-1, 0, 3)})
        self.assertEqual(corner, [(7, 8, 9), (10, 11, 12)])
        self.assertEqual(moved, {7: (9, 0, 0), 8: (9, 3, 0), 9: (9, 3, 3), 10: (9, 0, 0), 11: (9, 3, 3), 12: (9, 0, 3)})

    def test_the_picks_are_of_their_trees(self):
        for name, (count, trunk, picks) in FAR_CARDS.items():
            with self.subTest(name=name):
                numbers = [card for card, _, _ in picks]
                self.assertEqual(numbers, sorted(set(numbers)))
                self.assertLess(numbers[-1], count)
                self.assertGreater(trunk, 0)


if __name__ == "__main__":
    unittest.main()
