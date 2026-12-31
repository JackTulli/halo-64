"""Split screen's cards: the ammunition's and the grenades', with their digits
and signs (hud.py HudExporter.append_cards, n64_hud.c n64_hud_card).

Halo lays both out on 16 of its rows, which are 8 of the display's: the digits
stood on the frame, through a panel as light as they are. In split screen
the cards are 10 rows high, a row more above and below: the frame, a clear row,
the digits' six where they stood, a clear row, the frame. The panel is deeper
and denser. Between two digits, a digit and a sign, and either and the frame at
least one column stays clear on every row (tests/test_n64_hud_cards.py): so the
battery is narrower at 320 across, and the rounds' sign is the cross alone.

All of it is one sprite a set, drawn a texel a pixel from the ammunition card's
corner, not from Halo's units: so no rounding moves a digit to its neighbour.
A map's lists have its parts' places (lines).

The cards are drawn on a map whose HUD tags have in split screen no count or
type icon but Halo's (find): a Custom Edition map author's own HUD is not
touched.
"""

from PIL import Image

# the elements' view types: every one, one player's, split screen's
ANY, ONE, SPLIT = 0, 1, 2
# the parts as Halo's HUD tags have them: the place (the anchor offset) and what
# is drawn there, a count of so many digits or a picture (the CRC-32 of its RGBA
# texels: the Xbox's, and the PC version's where that is another)
COUNTS = {"loaded": ((25, 3), 2), "magazines": ((65, 3), 2), "charge": ((26, 3), 3), "count": ((107, 3), 1)}
SIGNS = {"times": ((36, 4), "7588d813"), "fuel": ((51, 2), "7588d813"), "battery": ((51, 2), "8fab6dd9"),
         "frag": ((90, 4), "472a22e2"), "plasma": ((88, 2), "969a4d90")}
GRENADES = {"count", "frag", "plasma"}
FACES = {"panel": ((12, 1), "2ed2b116"), "frame": ((12, 1), "c89700c4", "b4f26094"),
         "grenades' panel": ((82, 1), "ee3f4242"), "grenades' frame": ((82, 1), "b0418937", "6ec55cb9")}

ROWS = 10
# the sets, by their pixels across for one of Halo's units: the frame's left and
# right columns, row by row, from the column of Halo's anchor, for the ammunition
# and for the grenades, whose card stands so many columns right of the first
EDGES = {
    1.0: (((10, 9, 8, 6, 5, 4, 3, 2, 0, -1), (72, 72, 72, 71, 70, 69, 68, 67, 66, 65)),
          ((7, 6, 5, 4, 3, 2, 1, 0, -1, -2), (37, 37, 37, 36, 35, 34, 33, 32, 31, 30)), 70),
    0.75: (((7, 6, 6, 5, 4, 3, 2, 1, 0, -1), (54, 54, 54, 53, 52, 52, 51, 50, 50, 49)),
           ((5, 5, 4, 3, 2, 1, 1, 0, -1, -2), (28, 28, 27, 27, 26, 25, 24, 24, 23, 22)), 53),
    0.5: (((5, 4, 4, 3, 2, 2, 1, 1, 0, -1), (36, 36, 36, 35, 35, 34, 34, 33, 33, 32)),
          ((3, 3, 2, 2, 1, 1, 0, 0, -1, -1), (18, 18, 18, 18, 17, 17, 16, 16, 15, 15)), 36),
    0.375: (((3, 3, 3, 2, 2, 1, 1, 0, 0, -1), (27, 27, 27, 26, 26, 26, 25, 25, 25, 24)),
            ((2, 2, 2, 1, 1, 0, 0, 0, -1, -1), (14, 14, 13, 13, 13, 12, 12, 12, 11, 11)), 28),
}
# the panel's strength from its top row to its bottom row
DENSE = 0.94, 0.78

# the digits: open shapes, a 6 and a 9 without the corner that made them an 8,
# a 3 with a short middle and a 5 with a round one. At 640 across each cell is
# two columns, and the rows lean as Halo's digits do
DIGITS = {
    4: ("####/#..#/#..#/#..#/#..#/####", "..#./.##./..#./..#./..#./.###", "####/...#/...#/####/#.../####",
        "####/...#/..##/...#/...#/####", "#..#/#..#/####/...#/...#/...#", "####/#.../###./...#/...#/###.",
        "###./#.../####/#..#/#..#/####", "####/...#/...#/...#/...#/...#", "####/#..#/####/#..#/#..#/####",
        "####/#..#/#..#/####/...#/.###"),
    3: ("###/#.#/#.#/#.#/#.#/###", "##./.#./.#./.#./.#./###", "###/..#/..#/###/#../###", "###/..#/.##/..#/..#/###",
        "#.#/#.#/###/..#/..#/..#", "###/#../##./..#/..#/##.", "##./#../###/#.#/#.#/###", "###/..#/..#/..#/..#/..#",
        "###/#.#/###/#.#/#.#/###", "###/#.#/#.#/###/..#/.##"),
}
LEAN = {1.0: (2, 2, 1, 1, 0, 0), 0.75: (2, 1, 1, 1, 0, 0)}

# the signs: the card's row (its frame's top is row 0) that a sign's first row
# is on, and the sign's rows, a texel's strength in fifteenths ("#": all of it).
# Halo's own pictures as the converter draws them (hud_raster.shape) where the
# line has the room
GLYPHS = {
    1.0: {"times": (4, "##..##/..##../##..##"),
          "fuel": (2, "...............6#./.............####1/##..##.....######./..##......######../##..##...#####6..."),
          "battery": (2, "...3#####################2./..3#a999999999999999999####/.2#a99999999999999999999a#3/"
                         "2#a99999999999999999a####3./#####################4....."),
          "frag": (3, "...2####./..26..3##/.#####..4/4#####3../2####2..."),
          "plasma": (2, "....22222..../..357###7532./247#######742/25#########52/24#########42/.246#####642.")},
    0.75: {"times": (4, "##.##/.###./##.##"),
           "fuel": (2, "...........##./.........2###1/##.##...3####./.###...2####2./##.##..####3.."),
           "battery": (2, "..3################../..#a9999999999999###2/.#a999999999999999a#./5#9999999999999a###2./"
                          "################2...."),
           "frag": (3, "...###./..5.5.#/2####3#/7####../4##7..."),
           "plasma": (2, "...222..../.357##63../36######3./4#######42/37######4./.37###742.")},
    0.5: {"times": (4, "#.#/.#./#.#"),
          "fuel": (2, ".......#/.....1##/#.#..###/.#..4##4/#.#.###."),
          "battery": (2, ".##########/.#99999999#/#99999999##/#99999999#./##########."),
          "frag": (3, ".##./...#/8##./###./8#8."),
          "plasma": (3, ".8##8/.####/.####/.8##8")},
    0.375: {"times": (4, "#.#/.#./#.#"),
            "fuel": (2, "......#/.....##/#.#.###/.#..##1/#.#...."),
            "battery": (2, ".######./.#9999##/#99999##/#9999#../######.."),
            "frag": (3, ".##/#.#/##./##./##."),
            "plasma": (3, ".8#8/.###/.###/.8#8")},
}
# where the parts stand, in columns from Halo's anchor of their card: a sign's
# left column; a count's first digit's, and the columns from one to the next
PLACES = {
    1.0: {"loaded": 8, "times": 35, "magazines": 47, "charge": 8, "battery": 41, "fuel": 45,
          "frag": 9, "plasma": 6, "count": 22, "pitch": 11},
    0.75: {"loaded": 6, "times": 25, "magazines": 35, "charge": 6, "battery": 31, "fuel": 33,
           "frag": 7, "plasma": 5, "count": 16, "pitch": 8},
    0.5: {"loaded": 6, "times": 17, "magazines": 23, "charge": 6, "battery": 22, "fuel": 23,
          "frag": 5, "plasma": 4, "count": 11, "pitch": 5},
    0.375: {"loaded": 5, "times": 13, "magazines": 17, "charge": 5, "battery": 17, "fuel": 17,
            "frag": 3, "plasma": 2, "count": 8, "pitch": 4},
}
# the most texels one load of the RDP's texture memory holds (IA8), in rows of 8
SHEET = 4096


def across_of(full_width, squeezed):
    return (1.0 if full_width else 0.5) * (0.75 if squeezed else 1.0)


def digit(across, value):
    """a digit's rows of alpha"""
    rows = DIGITS[4 if across in (1.0, 0.5) else 3][value].split("/")
    if across in LEAN:
        lean = LEAN[across]
        rows = ["." * k + "".join(c * 2 for c in row) + "." * (max(lean) - k) for k, row in zip(lean, rows)]
    return [[255 * (c == "#") for c in row] for row in rows]


def glyph(across, name):
    """a sign's rows of alpha"""
    return [[0 if c == "." else 255 if c == "#" else 17 * int(c, 16) for c in row]
            for row in GLYPHS[across][name][1].split("/")]


def face(across, grenades, frame):
    """a card's frame, or its panel: its rows of alpha, from its lowest left column"""
    lefts, rights = EDGES[across][grenades]
    first, out = min(lefts), []
    for y, (left, right) in enumerate(zip(lefts, rights)):
        edge = y in (0, ROWS - 1)
        strength = DENSE[0] + (DENSE[1] - DENSE[0]) * y / (ROWS - 1)
        row = [0] * (max(rights) - first + 1)
        for x in range(left, right + 1):
            line = edge or x in (left, right)
            row[x - first] = 255 * line if frame else round(255 * strength * (0.5 if line else 1))
        # (where the side steps two columns, half a texel between)
        if frame and not edge and lefts[y - 1] > left + 1:
            row[left + 1 - first] = 128
        out.append(row)
    return out


def drawings(across):
    """each drawing on the sheet: its rows of alpha"""
    out = {"panel": face(across, 0, False), "grenades' panel": face(across, 1, False),
           "frame": face(across, 0, True), "grenades' frame": face(across, 1, True),
           "digits": [sum(rows, []) for rows in zip(*(digit(across, value) for value in range(10)))]}
    return out | {name: glyph(across, name) for name in ("times", "frag", "plasma", "battery", "fuel")}


def sheet(across):
    """the cards' sprite (white, its alpha the drawings') and where each drawing
    is on it, its left and top texel, its width and height"""
    parts, places = drawings(across), {}
    width = (len(parts["panel"][0]) + len(parts["grenades' panel"][0]) + 7) & ~7
    x = y = high = 0
    for name, rows in parts.items():
        if x + len(rows[0]) > width:
            x, y, high = 0, y + high, 0
        places[name] = x, y, len(rows[0]), len(rows)
        x, high = x + len(rows[0]), max(high, len(rows))
    made = Image.new("L", (width, y + high))
    for name, (left, top, w, h) in places.items():
        made.paste(Image.frombytes("L", (w, h), bytes(sum(parts[name], []))), (left, top))
    if width * made.height > SHEET:
        raise ValueError(f"split screen's cards take {width * made.height} texels")
    white = Image.new("L", made.size, 255)
    return Image.merge("RGBA", (white, white, white, made)), places


def find(tags, digits):
    """a map's parts that split screen draws from the sheet, {the part: the
    image it stands for}, {} where one of its HUD tags has in split screen a
    count, a sign, a panel or a frame that is not Halo's, or a count or a sign
    without Halo's panel and frame. tags: each tag's elements in its views,
    (its corner, "count", "sign" or "face", the place, the view type, the state
    it shows, what: the digits or the picture, the image), a unit's pictures
    without corner and place; digits: the counters' digits' image, None where
    they are not Halo's"""
    found = {}
    if digits is None:
        return found
    for elements in tags:
        parts = set()
        shown = {state for _, kind, _, view, state, _, _ in elements if kind == "sign" and view == ANY}
        for corner, kind, place, view, state, what, image in elements:
            # (a count for one player is drawn in split screen too beside a
            # sign for every view, hud_weapon.c weapon_hud_element_shown)
            if view == ONE and not (kind == "count" and state in shown):
                continue
            known = {"count": COUNTS, "sign": SIGNS, "face": FACES}[kind]
            part = next((name for name, (at, *own) in known.items() if at == place and what in own), None)
            if part is None and kind == "face" and all(place != at and what not in own for at, *own in FACES.values()):
                continue
            if part is None or corner != 0 or found.setdefault(part, image or digits) != (image or digits):
                return {}
            found[part] = image or digits
            parts.add(part)
        # (each count and each sign on Halo's own card)
        for part in parts - set(FACES):
            if not ({"grenades' panel", "grenades' frame"} if part in GRENADES else {"panel", "frame"}) <= parts:
                return {}
    return found


def lines(parts, across, places, number):
    """the lines of a set's list for a map's parts (find; places: sheet's;
    number: an image's), n64_hud.c read_list: "#<", the image a part stands for,
    its place in its HUD tag (-1 -1: a panel or a frame, wherever it is), its
    texels on the sheet, left, top, width and height (a digit's), the columns and
    rows from Halo's anchor of the ammunition's card, and the columns from a
    digit to the next (0: no count, -1: a panel, its colour deepened)"""
    out = []
    for part, image in sorted(parts.items()):
        grenades = part in GRENADES or part.startswith("grenades")
        at, pitch = (-1, -1), 0
        if part in FACES:
            drawing, left, top = part, min(EDGES[across][grenades][0]), -1
            pitch = -1 if part.endswith("panel") else 0
        elif part in COUNTS:
            at, drawing, left, top, pitch = COUNTS[part][0], "digits", PLACES[across][part], 1, PLACES[across]["pitch"]
        else:
            at, drawing, left, top = SIGNS[part][0], part, PLACES[across][part], GLYPHS[across][part][0] - 1
        s, t, w, h = places[drawing]
        if part in COUNTS:
            w //= 10
        left += EDGES[across][2] if grenades else 0
        out.append("#<" + " ".join(map(str, (number(image), *at, s, t, w, h, left, top, pitch))) + "\n")
    return "".join(out)
