"""A space map's sky for the N64 (port/n64/src/n64_render.c, draw_space_sky).

Boarding Action's and Derelict's sky is a model about the eye: a dome of
stars (a stars map times a star mask, on Derelict also a faint nebula added),
the planet Threshold, the moon Basis and a galaxy band. The N64 draws:

- the dome as one repeating star tile: one repeat of the stars map (it
  repeats 16 x 10 times over the dome, about 18 degrees each way) taken down
  to 64x64 texels, each texel the brightest it covers (the stars stay single
  bright texels), times the star mask's mean, on a backdrop colour (black, or
  the nebula's mean on Derelict). Its four bands of 16 rows are laid side by
  side: a 256x16 CI4 texture. The renderer slides it with the view and gives
  each band of 16 rows on the sky its own horizontal offset: no grid of
  repeats shows;
- Threshold and Basis each as an opaque disc and a soft rim on the plane
  of their quad in the model. The disc is a polygon with a CI8 texture of
  the bitmap's colours (Threshold 124x124, Basis 32x32; one 256-colour
  palette each), drawn in horizontal strips whose texels fit the RDP's
  texture memory; the strips' borders pass through the polygon's corners,
  so the pieces share their corners and no crack opens between them. The
  rim is rings of corners about the disc, from its edge out to where
  Halo's bitmap is fully transparent, each corner with the bitmap's colour
  and alpha there (the thin glow: violet on the lit side, blue on the
  dark); the renderer blends it over the stars. Its first ring is the
  disc's outline;
- the galaxy band, which Halo adds to what is behind it, with its own
  geometry and a soft I4 128x64 texture: each texel its brightest channel.
  The renderer blends it over the stars with that intensity as the alpha,
  its colour on a ramp between two colours fit to the map (dim texels
  teal, the bright core pale yellow): out = colour x I + behind x (1 - I).
  Where the galaxy is faint this is Halo's sum; where it is bright the sum
  would pass white (the RDP's additive blend wraps there). Its quads are
  cut to the rows that hold a texel above zero (the RDP steps every pixel
  of a triangle, the empty ones too).

A sky is a space sky when its model has a part with the shader "space" whose
maps include "stars"; on other maps nothing is written (and an earlier
build's files are removed). Only the original game's maps (not Custom
Edition's, not the campaign's).

levels/<map>.sky (big-endian): 'H64K', u16 version 2, u16 feature count, u32
backdrop colour (0x00RRGGBB), u16 tile width, u16 tile height (the star
sprite's, 256 x 16), char star sprite[48]; per
feature: char sprite[48], u16 vertex count, u16 triangle count, u16 flags (2
the galaxy's soft blend, 4 a planet), u16 texture width, u16 texture height,
u16 0, u32 ramp colours at intensity 0 and 1 (0x00RRGGBB; 0 for a planet).
Then the galaxy: vertices (float x, y, z: the model's position / SKY_UNIT;
float s, t in texels); triangles (u8 x 3, padded to 4 bytes). A planet
(the vertex count is its outline's corners, A; the triangle count its
disc's, T): u16 rings R, u16 strips S; float O[3], U[3], V[3] (a position
on its quad: O + u U + v V, u and v 0 to 1 over the bitmap); float
radius[R] (of the bitmap's width, about its middle); float cos, sin[A] (the
corners' directions); u32 colour[R][A] (0xRRGGBBAA, ring after ring); S
strips (u16 s0, t0, s1, t1: the texels to load, the ends excluded; u16 its
triangles' count), padded to 4 bytes; the disc's triangles (u8 x 3: corner
indices, strip after strip), padded to 4 bytes. The sprites:
sky/<map>-<part>.sprite."""

import itertools
import math
import shutil
import struct
import tempfile
from pathlib import Path

from PIL import Image

from . import toolpaths
from .bitmaps import bitmap_images, decode
from .level import MKSPRITE
from .models import strip_triangles

SKY_UNIT = 20000.0
TILE = 64
# the star tile's bands of rows, laid side by side
BAND = 16
GALAXY = (128, 64)
# a planet: its texture's size (texels) and its outline's corners
PLANETS = {"threshold": (124, 48), "basis": (32, 24)}
# the rim's rings (the disc's outline the first)
RINGS = 4
# the texture memory a CI8 texture may take (the palette takes the rest)
TMEM_CI8 = 2048
# tiny3d's vertex cache: the disc's corners load at once
VERTEX_CACHE = 70
# how far past a texel the bilinear filter reaches (texels)
GROW = 1.5
GLOW, PLANET = 2, 4


def f32(x):
    """x rounded to a 32-bit float (the arithmetic the textures were tuned in)"""
    return struct.unpack("<f", struct.pack("<f", x))[0]


class SpaceSky:
    def __init__(self, xmap, defs, filesystem, name):
        self.m = xmap
        self.defs = defs
        self.root = Path(filesystem)
        self.name = name
        self.sizes = {}
        self.rims = {}

    def offsets(self, struct_name):
        return {f.name: o for o, f in self.defs.fields(struct_name)}

    def block(self, address):
        return struct.unpack("<iI", self.m.read(address, 8))

    def dependency(self, address):
        return self.m.tag(struct.unpack("<I", self.m.read(address + 12, 4))[0])

    def enum_field(self, struct_name, address, name):
        for o, f in self.defs.fields(struct_name):
            if f.name == name:
                v = struct.unpack("<h", self.m.read(address + o, 2))[0]
                options = self.defs.enums.get(f.type, {}).get("options", [])
                return options[v] if 0 <= v < len(options) else v
        return None

    def bitmap(self, tag):
        return decode(self.m, bitmap_images(self.m, tag, self.defs)[0], 4096).convert("RGBA")

    def shader_maps(self, shader):
        sname = self.defs.fourcc_struct(shader.group)
        if sname is None or ("Chicago" not in sname and "Generic" not in sname):
            return []
        f = self.offsets(sname)
        msname = "ShaderTransparentChicagoMap" if "Chicago" in sname else "ShaderTransparentGenericMap"
        mf = self.offsets(msname)
        msize = self.defs.size(msname)
        if "maps" not in f:
            return []
        count, pointer = self.block(shader.address + f["maps"])
        return [self.dependency(pointer + i * msize + mf["map"]) for i in range(count)]

    def sky_model(self):
        """the scenario's first sky's model, or None"""
        sf = self.offsets("Scenario")
        count, pointer = self.block(self.m.scenario.address + sf["skies"])
        if count < 1:
            return None
        sky = self.dependency(pointer)
        if sky is None:
            return None
        return self.dependency(sky.address + self.offsets("Sky")["model"])

    def sprite(self, img, part, fmt):
        """a sprite of img: CI4 of RGBA, 16 colours (median cut); CI8 of a
        paletted image (its palette 256 colours); I4 of a grey image (its
        values multiples of 17: the N64's I4 levels)"""
        name = f"{self.name}-{part}"
        work = Path(tempfile.mkdtemp(prefix="n64sky-"))
        png = work / f"{name}.png"
        if fmt in ("I4", "CI8"):
            img.save(png)
        else:
            q = img.convert("RGB").quantize(colors=16, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
            palette = q.getpalette()[:48]
            palette += [0] * (48 - len(palette))
            q.putpalette(palette)
            q.save(png)
        toolpaths.run([MKSPRITE, "--format", fmt, "--compress", "1", "-o", str(work), str(png)], check=True,
                      capture_output=True)
        out = self.root / "sky"
        out.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(work / f"{name}.sprite", out / f"{name}.sprite")
        shutil.rmtree(work)
        self.sizes[part] = (out / f"{name}.sprite").stat().st_size
        return f"rom:/sky/{name}.sprite"

    def part_mesh(self, address, u_scale, v_scale):
        pf = self.offsets("ModelGeometryPart")
        raw = self.m.read(address, self.defs.size("ModelGeometryPart"))
        shader = struct.unpack_from("<h", raw, pf["shader index"])[0]
        tc, tp = struct.unpack_from("<I", raw, pf["triangle count"])[0], struct.unpack_from("<I", raw, pf["triangle offset"])[0]
        vc, ve = struct.unpack_from("<I", raw, pf["vertex count"])[0], struct.unpack_from("<I", raw, pf["vertex offset"])[0]
        vp = struct.unpack("<I", self.m.read(ve + 4, 4))[0]
        data = self.m.read(vp, vc * 32)
        positions, uvs = [], []
        for v in range(vc):
            px, py, pz, _, _, _, tu, tv, _, _, _ = struct.unpack_from("<3fIIIhhbbH", data, v * 32)
            positions.append((px / SKY_UNIT, py / SKY_UNIT, pz / SKY_UNIT))
            uvs.append((tu / 32767.0 * (u_scale or 1), tv / 32767.0 * (v_scale or 1)))
        strip = struct.unpack(f"<{tc + 2}H", self.m.read(tp, 2 * (tc + 2)))
        triangles = [t for t in strip_triangles(strip) if max(t) < vc]
        return shader, positions, uvs, triangles

    def star_tile(self, maps, backdrop):
        """the dome's star field as one TILE x TILE tile, its bands of BAND
        rows side by side (see the module's text); the count of stars above
        24 for the log"""
        stars = next(t for t in maps if t.name.endswith("\\stars"))
        mask = next((t for t in maps if t.name.endswith("star mask")), None)
        img = self.bitmap(stars).convert("L")
        k = img.width // TILE
        texels = img.load()
        dim = 1.0
        if mask is not None:
            values = list(self.bitmap(mask).convert("L").getdata())
            # (the integers' sum is exact in 32-bit floats; the mean and the
            # factor rounded to them)
            dim = f32(f32(sum(values) / len(values)) / 255.0)
        out = Image.new("RGB", (TILE, TILE))
        pixels = out.load()
        count = 0
        for y in range(TILE):
            for x in range(TILE):
                brightest = max(texels[x * k + i, y * k + j] for j in range(k) for i in range(k))
                a = f32(brightest * dim)
                count += a > 24
                pixels[x, y] = tuple(int(min(255.0, f32(c + a))) for c in backdrop)
        bands = Image.new("RGB", (TILE * TILE // BAND, BAND))
        for j in range(TILE // BAND):
            bands.paste(out.crop((0, j * BAND, TILE, (j + 1) * BAND)), (j * TILE, 0))
        return bands.convert("RGBA"), count

    @staticmethod
    def plane(positions, uvs, triangles):
        """a quad's plane by one triangle (the quad is planar, its uv
        affine): O, U, V, a position O + u U + v V"""
        a, b, c = triangles[0]
        m00, m01 = uvs[b][0] - uvs[a][0], uvs[c][0] - uvs[a][0]
        m10, m11 = uvs[b][1] - uvs[a][1], uvs[c][1] - uvs[a][1]
        det = m00 * m11 - m01 * m10
        inverse = ((m11 / det, -m01 / det), (-m10 / det, m00 / det))
        pa, pb, pc = positions[a], positions[b], positions[c]

        def at(u, v):
            du, dv = u - uvs[a][0], v - uvs[a][1]
            w0 = inverse[0][0] * du + inverse[0][1] * dv
            w1 = inverse[1][0] * du + inverse[1][1] * dv
            return [pa[k] + w0 * (pb[k] - pa[k]) + w1 * (pc[k] - pa[k]) for k in range(3)]

        o = at(0.0, 0.0)
        return o, [x - y for x, y in zip(at(1.0, 0.0), o)], [x - y for x, y in zip(at(0.0, 1.0), o)]

    @staticmethod
    def profile(img):
        """the rim's rings: (radius, alpha), RINGS of them, a share of the
        bitmap's width about its middle. From the bitmap's alpha by radius
        (its mean in rings a quarter of a texel wide), from the last radius
        still opaque (alpha 0.995 or more) to the first transparent one
        (0.005 or less): the straight lines through the rings that fit it
        best (least squares; the alpha falls in steps of 1/15, a 4-bit
        alpha, which the fit smooths)"""
        n = img.width
        alpha = img.getchannel("A").tobytes()
        sums, counts = {}, {}
        for y in range(n):
            dy = y + 0.5 - n / 2
            for x in range(n):
                k = int(math.hypot(x + 0.5 - n / 2, dy) * 4)
                sums[k] = sums.get(k, 0) + alpha[y * n + x]
                counts[k] = counts.get(k, 0) + 1
        points = [((k + 0.5) / 4 / n, sums[k] / counts[k] / 255.0) for k in sorted(sums)]
        first = next(i for i, (_, a) in enumerate(points) if a < 0.995)
        last = next(i for i in range(first, len(points)) if points[i][1] <= 0.005)
        curve = points[first - 1:last + 1]
        ends = (curve[0][0], curve[-1][0])

        def fit(knots):
            """the inner rings' alphas for rings at these radii (with the
            ends at 1 and 0) by least squares, and the squared error"""
            rs = [ends[0]] + [curve[i][0] for i in knots] + [ends[1]]
            m = len(knots)
            rows = []
            for r, a in curve:
                j = max(q for q in range(len(rs) - 1) if rs[q] <= r) if r < rs[-1] else len(rs) - 2
                f = (r - rs[j]) / (rs[j + 1] - rs[j])
                basis = [0.0] * (m + 2)
                basis[j], basis[j + 1] = 1.0 - f, f
                rows.append((basis[1:m + 1], a - basis[0]))
            ata = [[sum(b[i] * b[k] for b, _ in rows) for k in range(m)] for i in range(m)]
            atb = [sum(b[i] * y for b, y in rows) for i in range(m)]
            # (Gauss-Jordan; the matrix is tridiagonal, positive definite)
            for i in range(m):
                for k in range(m):
                    if k != i and ata[i][i]:
                        q = ata[k][i] / ata[i][i]
                        ata[k] = [x - q * y for x, y in zip(ata[k], ata[i])]
                        atb[k] -= q * atb[i]
            values = [min(1.0, max(0.0, atb[i] / ata[i][i])) for i in range(m)]
            error = sum((y - sum(x * v for x, v in zip(b, values))) ** 2 for b, y in rows)
            return error, values

        best = min(((fit(k), k) for k in itertools.combinations(range(1, len(curve) - 1), RINGS - 2)),
                   key=lambda e: e[0][0])
        (_, values), knots = best
        return [(ends[0], 1.0)] + [(curve[i][0], v) for i, v in zip(knots, values)] + [(ends[1], 0.0)]

    @staticmethod
    def bled(img, radius):
        """the bitmap's colours, those outside its opaque disc (alpha under
        250) replaced by the disc's at the same direction a texel inside
        radius (of the width): the texture filtered at the disc's outline
        reads the disc's colours alone (not darkened by the transparent
        texels' black)"""
        n = img.width
        pixels = list(img.getdata())
        inner = radius * n - 1.0
        c = n / 2.0
        out = []
        for i, (r, g, b, a) in enumerate(pixels):
            if a >= 250:
                out.append((r, g, b))
                continue
            dx, dy = i % n + 0.5 - c, i // n + 0.5 - c
            d = math.hypot(dx, dy) or 1.0
            x = min(n - 1, max(0, int(c + dx * inner / d)))
            y = min(n - 1, max(0, int(c + dy * inner / d)))
            out.append(pixels[y * n + x][:3])
        bled = Image.new("RGB", img.size)
        bled.putdata(out)
        return bled

    @staticmethod
    def load_rect(size, smin, smax, tmin, tmax):
        """the texels to load for a piece whose texture coordinates span
        these (the filter reads a texel past each; the RDP may step up to
        0.7 texel past a triangle's edge), and their bytes in TMEM (CI8:
        rows of 8-byte words)"""
        s0, t0 = max(0, math.floor(smin - 0.7)), max(0, math.floor(tmin - 0.7))
        s1, t1 = min(size, math.floor(smax + 0.7) + 2), min(size, math.floor(tmax + 0.7) + 2)
        return (s0, t0, s1, t1), (s1 - s0 + 7) // 8 * 8 * (t1 - t0)

    def planet(self, part, img, positions, uvs, triangles):
        """Threshold or Basis (see the module's text): its feature"""
        size, sides = PLANETS[part]
        rings = self.profile(img)
        r0 = rings[0][0]
        # the strips: borders on whole rows (t = v x size - 0.5), each strip
        # as tall as its load fits in TMEM (planned on the circle, which
        # holds the polygon)
        middle, reach = (size - 1) / 2.0, r0 * size
        top, bottom = middle - reach, middle + reach

        def fits(a, b):
            near = 0.0 if a <= middle <= b else min(abs(a - middle), abs(b - middle))
            half = math.sqrt(max(0.0, reach * reach - near * near))
            return self.load_rect(size, middle - half, middle + half, a, b)[1] <= TMEM_CI8

        borders, a = [], top
        while not fits(a, bottom):
            b = math.floor(a) + 1
            if not fits(a, b):
                raise ValueError(f"{part}: a strip of one row does not fit TMEM")
            while fits(a, b + 1):
                b += 1
            borders.append(b)
            a = b
        # the corners: evenly spaced, and where each border meets the
        # circle (a regular corner closer than 0.3 of a step to one left out)
        step = 2 * math.pi / sides
        cuts = []
        for b in borders:
            e = math.asin(((b + 0.5) / size - 0.5) / r0)
            cuts += [e % (2 * math.pi), (math.pi - e) % (2 * math.pi)]

        def gap(x, y):
            d = abs(x - y) % (2 * math.pi)
            return min(d, 2 * math.pi - d)

        angles = sorted(cuts + [k * step for k in range(sides) if all(gap(k * step, c) >= 0.3 * step for c in cuts)])
        if len(angles) > VERTEX_CACHE:
            raise ValueError(f"{part}: {len(angles)} corners")
        st = [((0.5 + r0 * math.cos(x)) * size - 0.5, (0.5 + r0 * math.sin(x)) * size - 0.5) for x in angles]
        # each strip's piece: the corners between its borders, in the
        # polygon's order (the piece is convex), as a fan
        limits = [-math.inf] + borders + [math.inf]
        strips, disc = [], []
        for lo, hi in zip(limits, limits[1:]):
            piece = [k for k, (_, t) in enumerate(st) if lo - 1e-6 <= t <= hi + 1e-6]
            if len(piece) < 3:
                raise ValueError(f"{part}: a strip of {len(piece)} corners")
            rect, used = self.load_rect(size, min(st[k][0] for k in piece), max(st[k][0] for k in piece),
                                        min(st[k][1] for k in piece), max(st[k][1] for k in piece))
            if used > TMEM_CI8:
                raise ValueError(f"{part}: a strip of {used} B")
            fan = [(piece[0], piece[i], piece[i + 1]) for i in range(1, len(piece) - 1)]
            strips.append(rect + (len(fan),))
            disc += fan
        # the rim's colours: each ring's corner the bitmap's colour about it
        # (alpha weighted: the colour Halo blends; the first ring the opaque
        # texels'), from the texels whose direction is closest to the
        # corner's and whose radius is within 0.004 of the ring's
        n = img.width
        pixels = list(img.getdata())
        sums = [[[0.0, 0.0, 0.0, 0.0] for _ in angles] for _ in rings]
        lo, hi = rings[0][0] - 0.004, rings[-1][0] + 0.004
        for i, (r, g, b, a) in enumerate(pixels):
            dx, dy = i % n + 0.5 - n / 2, i // n + 0.5 - n / 2
            d = math.hypot(dx, dy) / n
            if d < lo or d > hi:
                continue
            x = math.atan2(dy, dx) % (2 * math.pi)
            k = min(range(len(angles)), key=lambda q: gap(angles[q], x))
            for j, (radius, _) in enumerate(rings):
                if abs(d - radius) < 0.004:
                    w = (1.0 if a >= 253 else 0.0) if j == 0 else a / 255.0
                    acc = sums[j][k]
                    acc[0], acc[1], acc[2], acc[3] = acc[0] + r * w, acc[1] + g * w, acc[2] + b * w, acc[3] + w
        colours = []
        for j, (_, alpha) in enumerate(rings):
            row = []
            for k in range(len(angles)):
                acc = sums[j][k]
                rgb = [int(acc[q] / acc[3] + 0.5) for q in range(3)] if acc[3] > 0 else colours[j - 1][k][:3]
                row.append(rgb + [int(alpha * 255 + 0.5)])
            colours.append(row)
        # the texture: the bled colours at size x size, 256 colours
        small = self.bled(img, r0).resize((size, size), Image.LANCZOS)
        paletted = small.quantize(colors=256, method=Image.Quantize.MEDIANCUT, kmeans=3, dither=Image.Dither.NONE)
        palette = paletted.getpalette()[:768]
        paletted.putpalette(palette + [0] * (768 - len(palette)))
        name = self.sprite(paletted, part, "CI8")
        o, u, v = self.plane(positions, uvs, triangles)
        body = struct.pack(">HH9f", len(rings), len(strips), *o, *u, *v)
        body += struct.pack(f">{len(rings)}f", *(radius for radius, _ in rings))
        body += b"".join(struct.pack(">2f", math.cos(x), math.sin(x)) for x in angles)
        body += b"".join(struct.pack(">4B", *c) for row in colours for c in row)
        packed = b"".join(struct.pack(">5H", *strip) for strip in strips)
        body += packed + b"\0" * (-len(packed) % 4)
        packed = b"".join(struct.pack(">3B", *t) for t in disc)
        body += packed + b"\0" * (-len(packed) % 4)
        self.rims[part] = (len(angles), len(strips), [round(r, 4) for r, _ in rings])
        return name, len(angles), len(disc), PLANET, size, size, 0, 0, body

    def galaxy(self, img, positions, uvs, triangles):
        """the galaxy band (see the module's text): its feature"""
        w, h = GALAXY
        rgb = list(img.convert("RGB").resize(GALAXY, Image.LANCZOS).getdata())
        levels = [int(max(p) / 17.0 + 0.5) for p in rgb]
        grey = Image.new("L", GALAXY)
        grey.putdata([v * 17 for v in levels])
        name = self.sprite(grey, "galaxy", "I4")
        # the ramp: each channel out = I x (low + (high - low) x I), least
        # squares over the texels above zero (I the texel's level / 15)
        ramp = []
        for k in range(3):
            s2 = s3 = s4 = sy1 = sy2 = 0.0
            for p, v in zip(rgb, levels):
                if v:
                    i, y = v / 15.0, p[k] / 255.0
                    s2, s3, s4, sy1, sy2 = s2 + i * i, s3 + i ** 3, s4 + i ** 4, sy1 + i * y, sy2 + i * i * y
            det = s2 * s4 - s3 * s3
            a = (sy1 * s4 - sy2 * s3) / det if det else 0.0
            b = (s2 * sy2 - s3 * sy1) / det if det else 0.0
            ramp.append((min(1.0, max(0.0, a)), min(1.0, max(0.0, a + b))))
        low, high = ((int(ramp[0][j] * 255 + 0.5) << 16) | (int(ramp[1][j] * 255 + 0.5) << 8) |
                     int(ramp[2][j] * 255 + 0.5) for j in (0, 1))
        # the band is a strip of quads between columns of constant s, two
        # vertices each (top and bottom, every column's at the same two t),
        # each quad two triangles split along a diagonal. Each column's two
        # vertices move along their edge to the rows that the texels above
        # zero of the quads beside it use, grown by the filter's reach: the
        # cut never passes such a texel, and neighbouring quads keep the same
        # points on the edge they share (no T-junction, so no crack between
        # them). A quad with no texel above zero is left out. (Any other
        # mesh is kept whole.)
        corners = [positions[i] + (uvs[i][0] * w, uvs[i][1] * h) for i in range(len(positions))]
        columns = sorted({round(c[3], 3) for c in corners})
        members = [sorted((i for i, c in enumerate(corners) if round(c[3], 3) == s), key=lambda i: corners[i][4])
                   for s in columns]
        column = {i: k for k, m in enumerate(members) for i in m}

        def strip():
            if any(len(m) != 2 for m in members) or len(triangles) != 2 * (len(members) - 1):
                return False
            top, bottom = corners[members[0][0]][4], corners[members[0][1]][4]
            if top >= bottom or any(corners[a][4] != top or corners[b][4] != bottom for a, b in members):
                return False
            for k in range(len(members) - 1):
                quad = [t for t in triangles if min(column[i] for i in t) == k]
                if len(quad) != 2 or any(max(column[i] for i in t) != k + 1 for t in quad):
                    return False
                (a0, b0), (a1, b1) = members[k], members[k + 1]
                if set(quad[0]) | set(quad[1]) != {a0, b0, a1, b1} or (set(quad[0]) & set(quad[1])) not in (
                        {a0, b1}, {b0, a1}):
                    return False
            return True

        if not strip():
            return name, corners, triangles, GLOW, w, h, low, high
        spans = []
        for k in range(len(columns) - 1):
            x0 = max(0, int(math.floor(columns[k] - GROW)))
            x1 = min(w, int(math.ceil(columns[k + 1] + GROW)))
            rows = [y for y in range(h) if any(levels[y * w + x] for x in range(x0, x1))]
            spans.append((rows[0] - GROW, rows[-1] + 1 + GROW) if rows else None)
        vertices = list(corners)
        for k, (top, bottom) in enumerate(members):
            near = [spans[q] for q in (k - 1, k) if 0 <= q < len(spans) and spans[q]]
            if not near:
                continue
            a, b = corners[top], corners[bottom]
            for i, t in ((top, min(b[4], max(a[4], min(n[0] for n in near)))),
                         (bottom, min(b[4], max(a[4], max(n[1] for n in near))))):
                f = (t - a[4]) / (b[4] - a[4])
                vertices[i] = tuple(a[j] + (b[j] - a[j]) * f for j in range(5))
        kept = [t for t in triangles if spans[min(column[i] for i in t)]]
        return name, vertices, kept, GLOW, w, h, low, high

    def write(self):
        """levels/<map>.sky and its sprites, or nothing (and an earlier
        build's files removed) when the map's sky is not a space sky.
        Returns the statistics"""
        sky_file = self.root / "levels" / f"{self.name}.sky"
        sky_file.unlink(missing_ok=True)
        for old in (self.root / "sky").glob(f"{self.name}-*.sprite"):
            old.unlink()
        model = self.sky_model()
        if model is None:
            return {"space sky": "none"}
        mf, gf = self.offsets("Model"), self.offsets("ModelGeometry")
        u_scale, v_scale = struct.unpack("<2f", self.m.read(model.address + mf["base map u scale"], 8))
        sc, sp = self.block(model.address + mf["shaders"])
        shaders = [self.dependency(sp + i * 32) for i in range(sc)]
        gc, gp = self.block(model.address + mf["geometries"])
        psize, gsize = self.defs.size("ModelGeometryPart"), self.defs.size("ModelGeometry")
        parts = []
        for g in range(gc):
            pc, pp = self.block(gp + g * gsize + gf["parts"])
            for p in range(pc):
                shader, positions, uvs, triangles = self.part_mesh(pp + p * psize, u_scale, v_scale)
                if 0 <= shader < len(shaders) and shaders[shader] is not None:
                    parts.append((shaders[shader], positions, uvs, triangles))
        dome = next((s for s, _, _, _ in parts if s.name.rsplit("\\", 1)[-1] == "space" and
                     any(t is not None and t.name.endswith("\\stars") for t in self.shader_maps(s))), None)
        if dome is None:
            return {"space sky": "none"}
        features = []
        star_sprite = None
        backdrop = (0, 0, 0)
        count = 0
        for shader, positions, uvs, triangles in parts:
            part = shader.name.rsplit("\\", 1)[-1]
            maps = [t for t in self.shader_maps(shader) if t is not None]
            if shader is dome:
                # (Derelict's space map, added over the whole dome: its mean
                # colour as the backdrop's)
                space = next((t for t in maps if t.name.endswith("bitmaps\\space")), None)
                if space is not None:
                    rgb = list(self.bitmap(space).convert("RGB").getdata())
                    backdrop = tuple(int(sum(p[k] for p in rgb) / len(rgb)) for k in range(3))
                tile, count = self.star_tile(maps, backdrop)
                star_sprite = self.sprite(tile, "stars", "CI4")
                continue
            if not maps or part not in ("threshold", "basis", "galaxy"):
                continue
            img = self.bitmap(maps[0])
            if part == "galaxy":
                name, vertices, kept, flags, w, h, low, high = self.galaxy(img, positions, uvs, triangles)
                body = b"".join(struct.pack(">5f", *v) for v in vertices)
                packed = b"".join(struct.pack(">BBB", *t) for t in kept)
                features.append((name, len(vertices), len(kept), flags, w, h, low, high,
                                 body + packed + b"\0" * (-len(packed) % 4)))
                continue
            features.append(self.planet(part, img, positions, uvs, triangles))
        out = bytearray(b"H64K" + struct.pack(">HHI", 2, len(features),
                                              (backdrop[0] << 16) | (backdrop[1] << 8) | backdrop[2]))
        out += struct.pack(">HH", TILE * TILE // BAND, BAND) + star_sprite.encode().ljust(48, b"\0")
        for name, vertex_count, triangle_count, flags, w, h, low, high, body in features:
            out += name.encode().ljust(48, b"\0") + struct.pack(">HHHHHHII", vertex_count, triangle_count, flags, w,
                                                                 h, 0, low, high) + body
        sky_file.parent.mkdir(parents=True, exist_ok=True)
        sky_file.write_bytes(out)
        stats = {"space sky": f"{len(features)} features", "file": len(out), "sprites": sum(self.sizes.values()),
                 "stars above 24": count}
        for part, (corners, strips, radii) in sorted(self.rims.items()):
            stats[part] = f"{corners} corners, {strips} strips, rings at {radii}"
        return stats


def write(xmap, defs, filesystem, name):
    """levels/<name>.sky and sky/<name>-*.sprite for a space sky (see the
    module's text); the statistics"""
    return SpaceSky(xmap, defs, filesystem, name).write()
