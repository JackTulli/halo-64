"""The far versions of trees whose leaves are cards.

The simplifier cannot merge cards that touch nowhere, so such a tree had no far
version (models.py convert_far) and cost as much a hundred units away as beside
it. Here it is a quarter of its own triangles: the trunk simplified, and some of
its cards, most of them larger. They were picked one by one, each time the card
and size that brought the tree's picture nearest to the whole tree's (its colours
and what it covers, in squares of a 32nd of its height, from six sides and from
three a little above), and then each exchanged for a better one, twice.

Only a level with a horizon has them (level_horizon.py): elsewhere fog ends the
view before they would be drawn.
"""
# by the model's name: how many cards its leaves are, its trunk's triangles, and
# the cards kept: a card's number (they are numbered by their first triangle), the
# corner that it is enlarged about (of its triangles' in turn; -1: its middle) and
# how many times
FAR_CARDS = {
    r"scenery\trees\tree_pine_snowsmall\tree_pine_snowsmall": (80, 8, (
        (0, 1, 1.6), (5, -1, 1.3), (6, -1, 1), (12, -1, 2), (13, -1, 1.3), (18, -1, 1), (19, -1, 1.6),
        (20, 1, 1.3), (22, 1, 1.3), (24, -1, 1.3), (26, -1, 1.3), (27, -1, 1.3), (31, -1, 1.6),
        (35, -1, 1.3), (57, 2, 1.6), (60, -1, 1.3), (63, -1, 2.4), (69, 2, 2), (70, -1, 2), (79, -1, 1.3))),
    r"scenery\trees\tree_pine_snow\tree_pine_snow": (168, 8, (
        (4, -1, 1.3), (6, -1, 1), (7, -1, 1.3), (12, 1, 1.6), (14, -1, 1.6), (19, -1, 1.3), (21, -1, 1.3),
        (23, -1, 1.6), (36, -1, 1.6), (37, -1, 2.4), (46, 7, 1.3), (51, 2, 1.3), (52, -1, 1.6),
        (54, -1, 2.4), (56, -1, 2), (57, -1, 1.3), (59, -1, 1), (61, -1, 1), (62, -1, 1), (63, -1, 2.4),
        (68, -1, 1.3), (69, -1, 2), (72, -1, 1), (74, -1, 1.3), (75, -1, 1), (76, -1, 1.6), (78, -1, 2.4),
        (86, 2, 1.3), (89, 2, 2), (95, -1, 2.4), (96, -1, 1.6), (98, -1, 2), (108, 0, 2.4), (110, 2, 1.6),
        (111, -1, 2.4), (116, 0, 2), (128, -1, 2.4), (134, -1, 2.4), (137, -1, 1), (142, -1, 2.4),
        (147, -1, 2), (151, 2, 1.6), (155, -1, 1), (163, -1, 1))),
    r"levels\test\icefields\scenery\mp_tree_pine_snow_tall\mp_tree_pine_snow_tall": (135, 8, (
        (4, -1, 1.6), (8, -1, 1.3), (12, -1, 1.6), (15, -1, 1.6), (18, 1, 1.3), (20, -1, 1.3), (24, -1, 1),
        (26, -1, 1.6), (29, -1, 1.6), (36, -1, 1.6), (37, -1, 2), (40, -1, 1.6), (43, -1, 1), (45, -1, 1),
        (46, -1, 1), (48, 1, 2.4), (50, -1, 1.3), (51, -1, 2), (52, -1, 1.3), (54, 7, 2), (56, -1, 1.3),
        (58, -1, 1.6), (59, -1, 1.3), (60, -1, 1.6), (61, -1, 1), (62, -1, 1.3), (63, -1, 2.4), (64, -1, 1),
        (65, -1, 1), (67, -1, 1.3), (71, -1, 1.3), (74, -1, 1.3), (75, -1, 2), (77, -1, 2.4), (78, -1, 2),
        (84, -1, 1.3), (87, -1, 1.6), (88, -1, 2), (93, 0, 2.4), (99, -1, 2), (101, -1, 1), (105, 0, 1.3),
        (111, -1, 2), (113, -1, 1), (118, -1, 2), (120, -1, 1.3))),
    r"levels\test\timberland\scenery\mp_tree_pine_tall\mp_tree_pine_tall": (135, 8, (
        (4, -1, 1.6), (7, -1, 1.3), (12, -1, 1.6), (14, 1, 1.3), (17, -1, 1.3), (18, -1, 1.6), (20, -1, 1.3),
        (21, 1, 1.3), (23, -1, 1.6), (24, -1, 1), (30, -1, 1.3), (36, -1, 1.6), (37, -1, 2.4), (40, -1, 1.6),
        (45, -1, 1), (51, -1, 2), (52, -1, 1.3), (54, -1, 2.4), (56, -1, 2), (57, -1, 1), (58, -1, 1.6),
        (59, -1, 1), (60, -1, 2), (61, -1, 1.3), (62, -1, 1), (63, -1, 2.4), (65, -1, 1.3), (67, -1, 1.3),
        (68, -1, 1.6), (71, -1, 1.3), (72, -1, 1.3), (75, -1, 2), (77, -1, 2.4), (83, -1, 1.6), (94, -1, 1.6),
        (99, -1, 2.4), (118, -1, 2))),
    r"levels\test\dangercanyon\scenery\mp_tree_pine_small\mp_tree_pine_small": (47, 26, (
        (2, -1, 1), (3, -1, 1), (6, -1, 1), (17, -1, 1), (22, -1, 1), (26, -1, 1), (29, -1, 1), (30, -1, 2.4),
        (31, -1, 2), (33, 10, 2), (34, -1, 2.4), (37, -1, 1), (39, -1, 1), (40, -1, 1), (41, -1, 2.4),
        (44, -1, 2))),
}


def cards(points, triangles):
    """by triangle, its card: those that share a point are of one"""
    joined = {}

    def first(point):
        while joined.setdefault(point, point) != point:
            point = joined[point]
        return point
    places = [tuple(round(c, 4) for c in p) for p in points]
    for a, b, c in triangles:
        joined[first(places[b])] = first(places[a])
        joined[first(places[c])] = first(places[a])
    numbers = {}
    return [numbers.setdefault(first(places[t[0]]), len(numbers)) for t in triangles]


def kept(points, triangles, picks):
    """[(a picked card's triangles, {its vertices' numbers: where it has them})]"""
    by_card = {}
    for triangle, card in zip(triangles, cards(points, triangles)):
        by_card.setdefault(card, []).append(triangle)
    out = []
    for card, corner, size in picks:
        own = by_card[card]
        corners = [points[v] for t in own for v in t]
        about = corners[corner] if corner >= 0 else [(min(along) + max(along)) / 2 for along in zip(*corners)]
        out.append((own, {v: tuple(a + (p - a) * size for p, a in zip(points[v], about)) for t in own for v in t}))
    return out
