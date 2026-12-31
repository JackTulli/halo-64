"""The reticles for the HUD's finer pixels: HUD RESOLUTION 640x240 (the HUD's
full-width sheets, tools/n64/hud_reticles.py draw) and the pictures of 480
lines (a sprite for each reticle, fine). hud_zoom_gen.py --fine stores them in
tools/n64/hud_reticle_fine.py.

Made by this code alone: no image is read. The shapes are Halo's, measured --
radii, angles, lengths, in the HUD's units of 640x480 from the aim point, y
down. The lines are as heavy as those of the 320x240 drawings
(hud_zoom_art.py), across and down alike, without an outline; a slant or a
curve goes from pixel to pixel in steps of alpha, sixteen as the sprites hold
them, each the part of the pixel (8x8 samples a unit) that the shape covers.

A grid: its units a pixel, and where the middle of a drawing is.
  640x240      1 across, 2 down; the aim point across (a pixel's edge: a line
               down the middle is two pixels wide), the middle of the row under
               it down (it is one row high)
  640x480      1 both ways; the middle of the pixel right of and under it: a
               line is one pixel
  ...-ws       WIDESCREEN's, three quarters of the pixels across for the same
               shapes; also what displays of 480, 512 and 520 pixels across show
"""
import math

import numpy as np

GRIDS = ("640x240", "640x240-ws", "640x480", "640x480-ws")
WS = 0.75
SAMPLES = 8     # a unit, both ways
REACH = 40      # units from the middle to the picture's edge
# 480 lines on an interlaced television: a level line one line high is in every
# second picture alone. True: a quarter of its strength above and below it too
# (hud_zoom_gen.py --soft-lines)
SOFT_LINES = False


def rnd(v):
    """round half away from zero: the same for v and -v"""
    return math.copysign(math.floor(abs(v) + 0.5 + 1e-9), v)


class Drawing:
    def __init__(self, grid):
        self.low = grid.startswith("640x240")
        self.across = WS if grid.endswith("-ws") else 1.0   # pixels a unit
        self.down = 2 if self.low else 1                    # units a pixel
        self.middle = 0.0 if self.low else 0.5              # pixels from the aim point
        # (samples a pixel across: whole ones in WIDESCREEN too)
        n = 2 * REACH * SAMPLES
        x = ((np.arange(n) + 0.5) / SAMPLES - REACH - self.middle) / self.across
        y = (np.arange(n) + 0.5) / SAMPLES - REACH - self.down / 2
        self.x, self.y = np.meshgrid(x, y)
        self.alpha = np.zeros((2 * REACH // self.down, 2 * REACH))
        self.weight = 2.0 if self.low else 1.5

    # the pixels' edges nearest to a place (units from the middle)
    def edge_x(self, x):
        return (rnd(x * self.across) if self.low else rnd(x * self.across - math.copysign(0.5, x)) + math.copysign(0.5, x)) \
            / self.across

    def edge_y(self, y):
        return math.copysign(math.floor(abs(y) / self.down) * self.down + self.down / 2, y)

    def row(self, y):
        return round(y / self.down) * self.down

    def column(self, x):
        return rnd(x * self.across) / self.across

    def add(self, cover, alpha=1.0, mirror=""):
        for way in mirror:
            turned = cover[:, ::-1] if way == "x" else np.roll(cover[::-1], 1, 0)
            cover = np.maximum(cover, turned if way == "y" or self.low else np.roll(turned, 1, 1))
        self.alpha = np.maximum(self.alpha, cover * alpha)

    def fill(self, inside, alpha=1.0, mirror="xy"):
        rows = SAMPLES * self.down
        self.add(inside.reshape(2 * REACH // self.down, rows, 2 * REACH, SAMPLES).mean((1, 3)), alpha, mirror)

    def pixels(self, places, mirror="xy"):
        """(column, row) from the middle's pixel (640x240: the one right of it)"""
        cover = np.zeros_like(self.alpha)
        for x, y in places:
            cover[REACH // self.down + y, REACH + x] = 1
        self.add(cover, 1.0, mirror)

    def box(self, x0, x1, y0, y1, mirror):
        self.fill((self.x >= x0) & (self.x <= x1) & (self.y >= y0) & (self.y <= y1), 1.0, mirror)

    def level(self, y, x0, x1, mirror="xy"):
        """a level line: a row; at 480 lines with SOFT_LINES half a line more"""
        half = 1.0 if self.low else 0.75 if SOFT_LINES else 0.5
        self.box(self.edge_x(x0), self.edge_x(x1), self.row(y) - half, self.row(y) + half, mirror)

    def upright(self, x, y0, y1, mirror="xy"):
        """an upright line, two units wide, at 480 lines a pixel; its left edge. Left of the middle it begins on a
        pixel's edge, so that WIDESCREEN's (a pixel and a half) is a whole pixel and a half one, not two pale ones"""
        width = 2.0 if self.low else 1 / self.across
        left = self.edge_x(x - 1) if self.low and x else self.column(x) - width / 2
        self.box(left, left + width, self.edge_y(y0), self.edge_y(y1), mirror)
        return left

    def ring(self, radius, x=0, y=0, half=None, mirror="xy", weight=None):
        """radius: the outer edge's, on whole pixels; half: arcs alone, so many degrees each side of the four axes"""
        weight = weight or (1.7 if self.low else 1.5)
        left, right = self.edge_x(x - radius), self.edge_x(x + radius)
        x, rx, ry = (left + right) / 2, (right - left) / 2, self.edge_y(radius)
        dx, dy = self.x - x, self.y - self.row(y)
        inside = (np.hypot(dx / rx, dy / ry) <= 1) & (np.hypot(dx / (rx - weight), dy / (ry - weight)) >= 1)
        if half is not None:
            angle = np.degrees(np.arctan2(abs(dy), abs(dx)))
            inside &= np.minimum(angle, 90 - angle) <= half
        self.fill(inside, 1.0, mirror)

    def polygon(self, points, mirror="xy", alpha=1.0):
        inside = np.zeros(self.x.shape, bool)
        for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]):
            inside ^= ((y0 > self.y) != (y1 > self.y)) & (self.x < x0 + (self.y - y0) * (x1 - x0) / (y1 - y0 + 1e-12))
        self.fill(inside, alpha, mirror)

    def wedge(self, tip, base, width, blunt=0.5, mirror="xy", alpha=1.0):
        """from its tip, blunt wide, to its base"""
        dx, dy = base[0] - tip[0], base[1] - tip[1]
        qx, qy = -dy / math.hypot(dx, dy) / 2, dx / math.hypot(dx, dy) / 2
        self.polygon([(tip[0] + qx * blunt, tip[1] + qy * blunt), (base[0] + qx * width, base[1] + qy * width),
                      (base[0] - qx * width, base[1] - qy * width), (tip[0] - qx * blunt, tip[1] - qy * blunt)], mirror, alpha)

    def crescent(self, outer, inner, tips, y=0, mirror="xy"):
        """between two arcs with the same tips, (x, +-y); outer, inner: where they cross the axis"""
        circles = []
        for edge in (outer, inner):
            deep = abs(tips[0] - edge)
            r = (tips[1] ** 2 + deep ** 2) / (2 * deep)
            circles.append((edge + math.copysign(r, tips[0] - edge), r))
        (ax, ar), (bx, br) = circles
        self.fill((np.hypot(self.x - ax, self.y - y) <= ar) & (np.hypot(self.x - bx, self.y - y) > br), 1.0, mirror)


def draw(d, name):
    low = d.low
    if name == "assault_rifle":
        # four arcs with gaps on the diagonals, ticks out
        d.ring(23 if low else 22.5, half=36)
        d.upright(0, -27.5, -22)
        d.level(0, -27.5, -22)
    elif name == "pistol":
        d.ring(13 if low else 12.5, mirror="x")
        d.upright(0, -12, -9, "x")
        d.level(0, -12, -9, "x")
        d.upright(0, 7 if low else 6.5, 12, "x")
    elif name == "sniper_rifle":
        d.ring(5 if low else 4.5)
        if low:
            d.level(0, -1, 1)
        else:
            d.fill(np.hypot(d.x, d.y) <= 1.05)
    elif name == "shotgun":
        d.ring(27 if low else 27.5)
    elif name == "rocket_launcher":
        d.ring(31 if low else 31.5)
        for y in (0, 10 if low else 11, 22):
            d.level(y, -6.5, 6.5)
        d.level(0, -20.5, -13.5)
        d.level(0, -30.5, -25.5)
    elif name == "rocket_warthog":
        d.ring(25 if low else 25.5)
        d.ring(17 if low else 16.5)
        d.level(0, -24.5, -11.5)
        d.upright(0, -24.5, -16)
        for y in (0, 8 if low else 9):
            d.level(y, -4.5, 4.5)
    elif name == "warthog_gunner":
        # two rings and spokes; two quarters between them faint, as strong as Halo's
        outer, inner = (27, 17) if low else (26.5, 17.5)
        r = np.hypot(d.x, d.y)
        d.fill((r >= inner - 0.5) & (r <= outer - 0.5) & (d.x * d.y > 0), FAINT, "")
        d.ring(outer)
        d.ring(inner)
        d.level(0, 1 - outer, 1 - inner)
        d.upright(0, 1 - outer, 1 - inner)
    elif name == "plasma_rifle":
        d.wedge((-9.6, -9.6), (-20.4, -20.4), 5.8)
    elif name == "plasma_pistol":
        d.wedge((0, -14.5), (0, -29 if low else -28.5), 4.8, 0.6, "x")
        d.wedge((-10, 5.8), (-25, 14.2), 5, 0.3, "x")
    elif name == "needler":
        d.crescent(-27.5, -24.5, (-18, 8.7))
        d.polygon([(-21.5, -3), (-21.5, 3), (-16.5, 0)])
    elif name == "fuel_rod":
        d.crescent(-29.5, -24.4, (-18, 22.5))
        for y, x in ((0, 8.5), (6, 8.5), (12, 6), (18, 3)):
            d.level(y, -x, x)
    elif name == "scorpion":
        # brackets, a triangle in each, a ladder outside
        side = d.upright(-14, -24.5, -6.5)
        d.level(-24, side, -3.5)
        d.polygon([(side, -3.7), (side, 3.7), (-6, 0)])
        for y in (0, 6, 12, 18):
            d.level(y, -26 if low else -25.5, -21 if low else -20.5)
    elif name in ("ghost", "banshee"):
        # a spike down, two small rings with crescents or tails
        y = 2 if low else 3
        if name == "ghost":
            d.wedge((0, -9), (0, -22.5), 6.4, 0.8, "x")
            d.crescent(-27.5, -24.5, (-18, 9.3), y, "x")
        else:
            d.wedge((0, -8), (0, -21.5), 6.4, 0.8, "x")
            d.wedge((-11.5, y + 0.5), (-21, y + 7), 6.6, 0.5, "x")
        d.ring(7 if low else 6.5, -10, y, mirror="x", weight=1.7 if low else 1.6)
    elif name == "covenant_turret":
        # three wedges pointing in, inside them a ring of faint ticks
        for k in (-3, -2, -1, 0, 1, 3, 4):
            c, s = math.cos(math.radians(22.5 * k)), math.sin(math.radians(22.5 * k))
            d.wedge((10.5 * c, -3.5 - 10.5 * s), (16.5 * c, -3.5 - 16.5 * s), 2.8, 0.8, "x", 0.47)
        d.wedge((-8.2, -10.2), (-21.3, -24), 9, 0.3, "x")
        d.wedge((0, 6), (0, 25 if low else 25.5), 8.4, 0.6, "x")
    elif name == "warthog_driver":
        t = 1.24 if low else 0.93
        d.polygon([(1, -2 - t), (-1, -2 - t), (-8, 2 - t), (-8, 2 + t), (-1, -2 + t), (1, -2 + t)], "x")
    elif name == "unarmed":
        # Halo's own, a pixel each
        d.pixels([(0, 0), (-1, 0), (-3, -1), (-2, -1)] if low else [(0, 0), (-1, 0), (0, -1), (-3, -2), (-2, -2), (-2, -3)])
    else:
        raise ValueError(name)


FAINT = 0.14
NAMES = ("assault_rifle", "pistol", "sniper_rifle", "rocket_launcher", "shotgun", "plasma_rifle", "plasma_pistol", "needler",
         "unarmed", "warthog_gunner", "ghost", "scorpion", "banshee", "warthog_driver", "fuel_rod", "rocket_warthog",
         "covenant_turret")


def picture(name, grid):
    """a reticle on a grid: its alphas (0 to 15) as rows of whole numbers, and its left column and top row, pixels from
    the aim point"""
    d = Drawing(grid)
    draw(d, name)
    alpha = np.round(np.clip(d.alpha, 0, 1) * 15).astype(int)
    rows, columns = np.nonzero(alpha.any(1))[0], np.nonzero(alpha.any(0))[0]
    top, left = int(rows[0]), int(columns[0])
    return alpha[top:rows[-1] + 1, left:columns[-1] + 1].tolist(), left - REACH, top - REACH // d.down
