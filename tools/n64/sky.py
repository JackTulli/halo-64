"""A space map's or a planet's sky for the N64 (port/n64/src/n64_render.c,
draw_space_sky, draw_painted_sky).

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
sky/<map>-<part>.sprite.

A planet's sky (PaintedSky; the maps in PAINTED_MAPS and OPEN_MAPS). Wizard's,
and most of the ground maps', is the same model: a dome, Threshold, Basis, the
ring and the clouds, each blended over the ones before it, with stars added to
the dome. The N64 blends nothing: what Halo's layers come to in each direction is
worked out here, and cut into opaque pieces, each drawn over the last without
depth:

- the dome: 16 sectors, its corners in the sky's colour. Up to 32 degrees
  the clouds are a texture round the horizon (512 x 48 texels, loaded by
  quarters), and under the horizon, where Halo's model ends, its last row
  goes on down to 30 degrees;
- on Damnation, whose sky is Halo's dusk, land and sea instead, for its
  windows show what is under the eye. The land's picture (512 x 18 texels, by
  quarters) goes from the horizon down to 6 degrees, and the sea in its
  corners' colours on to straight under the eye. Halo's sea is its reflection
  map (a cube map) where the look is mirrored; Halo draws it opaque. Over all
  of that sky lies a fifth of the map's own haze (DUSK_HAZE). It has no ring,
  Threshold or Basis: they are in its model, but before the dome, and Halo
  draws a sky's parts in the model's order, without depth. So the dome covers
  them;
- on an open map (OPEN_MAPS) the dome ends at the horizon, under which Halo
  shows its fog's colour. Danger Canyon's has a band of haze at its foot;
  Sidewinder's and Ice Fields' is a dusk without clouds, with some of the map's
  own haze over it (DUSK_HAZE), and its Threshold is cut off near the horizon:
  the rings of its disc follow the cut;
- Threshold and Basis: a disc of rings of corners, with a texture. The last
  ring is a little outside the outline, in the colours of the sky behind it:
  a soft edge without blending;
- the ring: its two feet from the horizon to 60 degrees, with a texture up
  to 33 degrees and the same soft edge, and overhead one flat band between
  them.

A texture is 4-bit intensity: 0 leaves the corners' colour, 15 is one colour
of its own (ENV), and a texel lies as far between the two as brings it
nearest to Halo's colour. The corners' colours are the darker ones about
them, so the texture has only to lighten. The stars, smaller than a pixel here,
are left out in the windows of a closed map. On an open one they are a small
4-bit texture of their own that repeats over the dome (without clouds; else over
the rows above their picture): the light that Halo's stars map has in each
texel, its twinkle mask's mean in it. It is added to the corners' colours by
their alpha, which is how much of the stars Halo shows there.

Halo shows the sky through the level's collision surfaces that have no
material. Those are the windows: an outline, its plane and the clusters in
front of it, so that the renderer draws the sky only there. An open map has
none in its file: its sky is seen over its far hills (level_horizon.py), and is
not shown without them.

levels/<map>.sky, version 5 (big-endian; port/n64/src/n64_painted_sky.h has
the structures): 'H64K', u16 version 5, u16 pieces, textures, windows; u32
offsets of the sections: pieces, textures, windows, the windows' corners
(float x, y, z), their clusters (u16), vertices (tiny3d's, in pairs: the
position from the eye x SKY_FIXED, 10.5 texels counted from the picture's
first column, RGBA; the alpha is the stars'), indices (u16 strips, the high bit starts a new one),
texels (each section from a multiple of 16, in this order: the renderer
changes the indices in place and refuses sections that overlap); u16 corners, clusters; u32
bytes of vertices, of indices; float axis[3], cosine: a cone inside
Threshold's disc; u32 1 where three and four players see it only on a machine
that draws faster than the N64 (FEW_PLAYERS). A piece: float axis[3], cosine (the cone that holds it),
s16 texture (-1 none), u8 1 for the dome, u8 the corners of its outline (its
first ones, in order: seen from the eye the piece lies inside them), u16
vertices, indices, u32 the first vertex's and the first index's place
(bytes). A texture: u32 its place in the texels, u8 ENV[3], u8 255, or 0: the
stars, u16 bytes a row, rows, first column, columns. A window, or several gathered: float normal[3],
distance, bent (its corners lie on that plane or before it, no farther than
this), u16 first corner, corners, first cluster, clusters. The sky is held in
memory as the file is (PAINTED_BYTES at most)."""

import itertools
import math
import shutil
import struct
import tempfile
from pathlib import Path

from PIL import Image

from . import toolpaths
from .bitmaps import _mip_size, bitmap_images, decode
from .collision import NONE as COLLISION_NONE
from .collision import CollisionBSP
from .level import MKSPRITE, triangle_strips
from .models import strip_triangles

SKY_UNIT = 20000.0
# a painted sky's positions in the file: their 16 bits (n64_render.c
# SPACE_FIXED)
SKY_FIXED = 16384
# its header's size
PAINTED_HEADER = 80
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

    def clear(self):
        """an earlier build's files removed; where the map's sky goes"""
        sky_file = self.root / "levels" / f"{self.name}.sky"
        sky_file.unlink(missing_ok=True)
        for old in (self.root / "sky").glob(f"{self.name}-*.sprite"):
            old.unlink()
        return sky_file

    def first_sky(self):
        """the scenario's first sky, or None"""
        count, pointer = self.block(self.m.scenario.address + self.offsets("Scenario")["skies"])
        return self.dependency(pointer) if count > 0 else None

    def sky_model(self):
        """its model, or None"""
        sky = self.first_sky()
        return None if sky is None else self.dependency(sky.address + self.offsets("Sky")["model"])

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

    def model_parts(self, model):
        """the sky model's parts: (shader, positions, uvs, triangles)"""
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
        return parts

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
        sky_file = self.clear()
        model = self.sky_model()
        if model is None:
            return {"space sky": "none"}
        parts = self.model_parts(model)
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


# ---------- a planet's sky (levels/<map>.sky, version 5)

# the maps drawn with one (each looked at before it is added here)
PAINTED_MAPS = ("beavercreek", "damnation", "hangemhigh", "prisoner", "wizard")
# and the open ones, over their far hills (level_horizon.py LEVELS)
OPEN_MAPS = ("bloodgulch", "dangercanyon", "icefields", "sidewinder")
# with three and four players the N64 keeps these maps' flat openings, for the
# sky takes 1 to 4 ms of a frame there with four. A machine that draws faster
# shows the sky to any number (n64_painted_sky.h painted_sky_shown)
FEW_PLAYERS = ("damnation", "prisoner")
# over Halo's dusk so much of the map's own haze (its outdoor fog's colour): a
# blue player's armour is nearly the colour of that sky. The least at which
# nobody is harder to see before it than before the flat colour, or the haze,
# that was there without it
DUSK_HAZE = {"damnation": 0.2, "icefields": 0.25, "sidewinder": 0.1}
# the dome: its sectors about the eye, its rows (degrees above the horizon):
# those under the clouds' picture, and those above it. The lowest lies under
# the horizon: a view from above a window's foot sees there too, in the
# horizon's colours (the picture's last row, repeated)
SECTORS = 16
CLOUD_ROWS = (-30, 6, 12, 20, 32)
# a sky with land and sea under it, or an open map's, ends at the horizon
LEVEL_ROWS = (0, 6, 12, 20, 32)
UPPER_ROWS = (32, 50, 70, 90)
# without clouds: the heights whose corners' colours alone lie nearest to
# Halo's (1.5 of 255 off, the mean of the directions that show sky)
CLEAR_ROWS = (0, 7, 18, 32)
CLEAR_UPPER_ROWS = (32, 90)
# the clouds' picture over the lower rows (texels), the columns repeated on
# each side of it (the filter reads past a load's last column) and the
# columns of one load: a quarter of the way round
CLOUDS = (512, 48)
CLOUD_PAD = 4
CLOUD_LOAD = CLOUDS[0] // 4 + 2 * CLOUD_PAD
# the land and the sea: their picture from the horizon down to the land's
# nearest shore (degrees; its last row empty), and the rows of corners: those
# under it have the sea alone, which goes on to straight under the eye
SHORE = (512, 18)
SHORE_LOW = 6.0
SEA_ROWS = (0, -1.5, -6)
SEA_BELOW = (-22, -90)
# the stars of an open map: the texels a side of their tile, by how often
# Halo's own repeats over the dome: 1.5 pixels each, of a view 320 wide. They
# are drawn unfiltered: a star is one or two pixels
STARS = ((12, 64), (math.inf, 32))
# a star's light against Halo's in the same place of such a view (its texels a
# pixel: STAR_PIXEL by how often they repeat), and the most (of 15): a dim
# point, never a far shot's light
STAR_GAIN, STAR_MOST, STAR_PIXEL = 1.1, 4, 0.3165
# a planet's outline: its corners, its rings (of its disc's radius; the last
# one the sky behind it: the outline soft without blending), its picture's
# side, the pieces it is cut into (each its own test against a window)
OUTLINES = {"threshold": (24, (0.0, 0.72, 0.90, 0.985, 1.03), 64, 3),
            "basis": (12, (0.0, 0.7, 0.96, 1.06), 32, 1)}
# the ring: the heights its band is cut at, the highest with its picture
# (its colours alone above), its picture's side, its soft edge (degrees)
RING_ROWS = (0, 2.5, 5, 8, 12, 17, 24, 33, 45, 60)
RING_TOP = 33.0
RING_SIZE = 64
RING_EDGE = 0.35
# (the sky model ends at the horizon: nothing is read lower than this)
LOWEST = 0.375
# a corner's bytes in tiny3d's vertex cache: a strip's indices are read into
# the places its corners leave there
CACHED_CORNER = 36
# the most memory a painted sky may take (its file, held as it is, and its
# views' matrices). The renderer needs no such limit: it is what a map's games
# are asked to give up for a sky, and only on the maps that have one. Most of
# a file is the same on every map (the pictures and the pieces); a map's own
# part is its windows
PAINTED_BYTES = 32 * 1024
MATRIX_BYTES = 3 * 4 * 64
# windows whose planes differ by less than this (cosine) are drawn as one
WINDOW_FLAT = 0.996
# the most corners a map's windows may have together, a shared one once
# (n64_painted_sky.h PAINTED_CORNERS)
WINDOW_CORNERS = 64
# windows side by side are gathered into one while their corners go no farther
# before one plane than this (world units): each costs the renderer its own
# tests in every view. More bent, and the box of one grows past theirs (all
# between its corners counts as window)
GATHER_BENT = 1.1


def direction(azimuth, height):
    """the unit vector at an azimuth and a height (degrees)"""
    a, h = math.radians(azimuth), math.radians(height)
    return (math.cos(h) * math.cos(a), math.cos(h) * math.sin(a), math.sin(h))


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def unit(a):
    n = math.sqrt(dot(a, a)) or 1.0
    return (a[0] / n, a[1] / n, a[2] / n)


def mean(colours):
    n = len(colours)
    return tuple(sum(c[k] for c in colours) / n for k in range(3))


def mix(a, b, f):
    return tuple(x + (y - x) * f for x, y in zip(a, b))


def clamp(colour):
    return tuple(min(1.0, max(0.0, c)) for c in colour)


def quantile(values, q):
    """the value a share q of the way through the sorted values (between
    two: in proportion)"""
    s = sorted(values)
    x = q * (len(s) - 1)
    k = min(int(x), len(s) - 2) if len(s) > 1 else 0
    return s[k] + (s[min(k + 1, len(s) - 1)] - s[k]) * (x - k)


def toward(colour, base, env):
    """how far from base to env a colour lies: the texel that gives the
    nearest colour, base + (env - base) x texel"""
    d = [e - b for e, b in zip(env, base)]
    return sum((c - b) * v for c, b, v in zip(colour, base, d)) / max(sum(v * v for v in d), 1e-6)


def darkest(colours, env, share):
    """the mean of the darkest of these colours: 1 in share of them, by how
    far they lie from black toward env"""
    order = sorted(range(len(colours)), key=lambda i: toward(colours[i], (0.0, 0.0, 0.0), env))
    return mean([colours[i] for i in order[:max(2 if len(colours) > 1 else 1, len(colours) // share)]])


def disc_outline(alpha, box, sides):
    """a planet's outline in its picture: a function, how far it lies from the
    middle of its box (x0, y0, x1, y1) in a direction, in the box's halves;
    and the directions of its corners. 1 all round for a whole disc; one that
    is cut off below has the cut's two ends among its corners"""
    x0, y0, x1, y1 = box
    cx, cy, rx, ry = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
    texels = alpha.load()
    even = [2 * math.pi * k / sides for k in range(sides)]

    def solid(x, y):
        x, y = int(cx + rx * x), int(cy + ry * y)
        return x0 <= x < x1 and y0 <= y < y1 and texels[x, y] >= 128

    def far(a):
        c, n = math.cos(a), math.sin(a)
        return max((k / 256 for k in range(1, 400) if solid(k / 256 * c, k / 256 * n)), default=0.0)

    if all(abs(far(a) - 1) < 0.04 for a in even):
        return lambda a: 1.0, even
    row = [x for x in range(x0, x1) if texels[x, y1 - 2] >= 128]
    ends = [math.atan2(1.0, (x - cx) / rx) for x in (row[-1] + 0.5, row[0] + 0.5)]
    angles = list(even)
    for a in ends:
        angles[min(range(sides), key=lambda k: abs(even[k] - a))] = a
    known = {}

    def outline_at(a):
        if a not in known:
            known[a] = far(a)
        return known[a]

    return outline_at, angles


class Layer:
    """one part of the sky model as a picture about the eye: its colour and
    alpha in a direction. maps: (width, height, RGBA bytes, repeats), one,
    or two whose product it is; times: this many times that, 1 at most"""

    # the directions' cells: cubes of 1 / CELL, each with the triangles that
    # may cover it
    CELL = 8

    def __init__(self, positions, uvs, triangles, maps, times=1):
        self.maps = maps
        self.times = times
        self.triangles = []
        self.cells = {}
        for t in triangles:
            a, b, c = (positions[i] for i in t)
            det = dot(a, cross(b, c))
            if abs(det) < 1e-12:
                continue
            # (d = x a + y b + z c: x, y and z by the inverse matrix)
            rows = [tuple(v / det for v in cross(p, q)) for p, q in ((b, c), (c, a), (a, b))]
            corners = [unit(p) for p in (a, b, c)]
            middle = unit(tuple(sum(p[k] for p in corners) for k in range(3)))
            reach = max(math.dist(middle, p) for p in corners)
            self.triangles.append((rows, [uvs[i] for i in t], middle, reach))

    def near(self, d):
        n = self.CELL
        key = (math.floor(d[0] * n), math.floor(d[1] * n), math.floor(d[2] * n))
        found = self.cells.get(key)
        if found is None:
            middle = [(k + 0.5) / n for k in key]
            half = math.sqrt(3) / 2 / n + 1e-6
            found = self.cells[key] = [t for t in self.triangles if math.dist(t[2], middle) <= t[3] + half]
        return found

    def place(self, d):
        """its texture coordinates in a direction (a unit vector), or None
        where the part has no triangle"""
        for ((a0, a1, a2), (b0, b1, b2), (c0, c1, c2)), (ta, tb, tc), _, _ in self.near(d):
            x = a0 * d[0] + a1 * d[1] + a2 * d[2]
            y = b0 * d[0] + b1 * d[1] + b2 * d[2]
            z = c0 * d[0] + c1 * d[1] + c2 * d[2]
            if x < -1e-7 or y < -1e-7 or z < -1e-7:
                continue
            w = x + y + z
            return (x * ta[0] + y * tb[0] + z * tc[0]) / w, (x * ta[1] + y * tb[1] + z * tc[1]) / w
        return None

    def at(self, d):
        """(red, green, blue, alpha) in a direction, 0 to 1, or None"""
        place = self.place(d)
        if place is None:
            return None
        out = self.texel(self.maps[0], *place)
        for m in self.maps[1:]:
            out = [min(1.0, p * q * self.times) for p, q in zip(out, self.texel(m, *place))]
        return out

    @staticmethod
    def texel(m, u, v):
        """a map at a texture coordinate, repeating, bilinear"""
        w, h, data, repeats = m
        x, y = u * repeats * w - 0.5, v * repeats * h - 0.5
        x0, y0 = math.floor(x), math.floor(y)
        fx, fy = x - x0, y - y0
        top, bottom = y0 % h * w, (y0 + 1) % h * w
        a, b, c, d = ((top + x0 % w) * 4, (top + (x0 + 1) % w) * 4, (bottom + x0 % w) * 4, (bottom + (x0 + 1) % w) * 4)
        p, q, r, s = (1 - fx) * (1 - fy) / 255, fx * (1 - fy) / 255, (1 - fx) * fy / 255, fx * fy / 255
        return [data[a + k] * p + data[b + k] * q + data[c + k] * r + data[d + k] * s for k in range(4)]


class Sea(Layer):
    """the sky model's water: Halo draws it opaque, the colour of its
    reflection map (a cube map) where the look is mirrored. faces: the map's
    six, (width, height, RGBA bytes, 1), in their order: +x, -x, +y, -y, +z, -z"""

    # (the waves tilt the mirror: a mean of still water and these slopes)
    WAVES = ((0.0, 0.0), (0.02, 0.0), (-0.02, 0.0), (0.0, 0.02), (0.0, -0.02))

    def at(self, d):
        if self.place(d) is None:
            return None
        return mean([self.reflection(d, unit((x, y, 1.0))) for x, y in self.WAVES]) + (1.0,)

    def reflection(self, d, n):
        k = 2 * dot(d, n)
        x, y, z = (a - k * b for a, b in zip(d, n))
        # (the axis it goes farthest along; Direct3D's coordinates there)
        far, face, s, t = max((abs(x), x < 0, z if x < 0 else -z, -y), (abs(y), 2 + (y < 0), x, -z if y < 0 else z),
                              (abs(z), 4 + (z < 0), -x if z < 0 else x, -y), key=lambda side: side[0])
        w, h, _, _ = self.maps[face]
        # (inside the face: texel() repeats, and the next face is another map)
        u, v = (min(1 - 0.5 / size, max(0.5 / size, (c / far + 1) / 2)) for c, size in ((s, w), (t, h)))
        return self.texel(self.maps[face], u, v)[:3]


class PaintedSky(SpaceSky):
    """a planet's sky (see the module's text): Halo's clear afternoon, with
    clouds, Threshold, Basis and the ring, or its dusk, with those but without
    clouds, or with clouds, land and sea"""

    PARTS = {"sky clear blue": "sky", "threshold clear afternoon": "threshold", "basis clear afternoon": "basis",
             "ring clear afternoon": "ring", "clouds puffy light": "clouds", "sky dusk": "sky",
             "threshold dusk": "threshold", "basis dusk": "basis", "ring dusk": "ring", "clouds dusk": "clouds",
             "water dusk": "sea", "horizon land": "land", "fog band": "haze"}
    # Danger Canyon's: a sheet of water at the height of the eye, seen edge on
    LEFT_OUT = {"water simple"}
    # Halo's order, the farthest first: what is behind the planets and the ring,
    # and all of it (a part that a sky has not is passed over)
    BEHIND = ("sea", "land", "sky", "clouds", "haze")
    WHOLE = ("sky", "threshold", "basis", "ring", "clouds", "haze")
    # the parts of the skies that this class knows
    KNOWN = ({"sky", "threshold", "basis", "ring", "clouds"}, {"sky", "threshold", "basis", "ring", "clouds", "haze"},
             {"sky", "threshold", "basis", "ring"}, {"sea", "land", "sky", "clouds"})

    def __init__(self, xmap, defs, filesystem, name):
        super().__init__(xmap, defs, filesystem, name)
        self.open = name in OPEN_MAPS
        self.layers = {}
        # an open map's: the sky's maps before its last, Halo's stars, last of
        # them, and what they are multiplied by
        self.stars = []
        # the map's haze: what Halo shows under its sky (its outdoor fog's
        # colour), and how much of it lies over the sky (DUSK_HAZE)
        self.haze = ((0.0, 0.0, 0.0), 0.0)
        # the pieces to draw, in order: (the triangles, each three corners
        # (position, s, t, colour, or with the stars' share), the texture or
        # -1, whether it is the dome), and the textures: (width, height, bytes
        # a row, rows, first column, columns, ENV; None: the stars)
        self.pieces = []
        self.textures = []
        # a cone (axis, cosine) inside Threshold's disc; no cone has cosine 2
        self.cover = ((0.0, 0.0, 1.0), 2.0)
        self.quads = {}

    # ---------- Halo's sky

    def read(self, parts):
        """the model's parts as layers; false when it is another sky"""
        for shader, positions, uvs, triangles in parts:
            name = shader.name.rsplit("\\", 1)[-1]
            kind = self.PARTS.get(name)
            if name in self.LEFT_OUT:
                continue
            if kind == "sky":
                # (Halo draws a sky's parts in the model's order, without
                # depth, and the dome is opaque: nothing before it is seen
                # but under the horizon, where it ends)
                self.layers = {k: v for k, v in self.layers.items() if k in ("sea", "land")}
            if kind is None or kind in self.layers:
                return False
            if kind == "sea":
                f = self.offsets(self.defs.fourcc_struct(shader.group))
                self.layers[kind] = Sea(positions, uvs, triangles, self.cube(self.dependency(
                    shader.address + f["reflection map"])))
                continue
            maps = [t for t in self.shader_maps(shader) if t is not None]
            if not maps:
                return False
            pictures = []
            for i, tag in enumerate(maps):
                img = self.bitmap(tag)
                repeats = self.map_scale(shader, i) if len(maps) == 2 or kind == "sky" else 1.0
                pictures.append((img.width, img.height, img.tobytes(), repeats))
            if kind == "sky":
                # (its stars, which Halo adds: star_tile; else they are left
                # out, for they are smaller than a pixel here)
                self.stars, pictures = pictures[:-1] if self.open and len(pictures) > 2 else [], pictures[-1:]
            if kind == "land":
                # (Halo draws no triangle that faces away: seen from the eye
                # these go the other way round)
                triangles = [t for t in triangles if dot(positions[t[0]], cross(positions[t[1]], positions[t[2]])) > 0]
            self.layers[kind] = Layer(positions, uvs, triangles, pictures, 2 if kind == "land" else 1)
            if kind in OUTLINES:
                self.quads[kind] = self.plane(positions, uvs, triangles) + (self.bitmap(maps[0]),)
        if "land" in self.layers or self.name in DUSK_HAZE:
            address = self.first_sky().address + self.offsets("Sky")["outdoor fog color"]
            self.haze = struct.unpack("<3f", self.m.read(address, 12)), DUSK_HAZE.get(self.name, 0.0)
        return set(self.layers) in self.KNOWN

    def cube(self, tag):
        """a cube map's six faces as Layer's maps (each with its smaller
        copies, filled up to 128 bytes)"""
        image = bitmap_images(self.m, tag, self.defs)[0]
        size, whole = image.width, 0
        for level in range(image.mipmaps + 1):
            side = max(1, size >> level)
            whole += _mip_size(image.format, side, side)
        faces = []
        for _ in range(6):
            faces.append((size, size, decode(self.m, image, 4096).convert("RGBA").tobytes(), 1))
            image.offset += (whole + 127) // 128 * 128
        return faces

    def map_scale(self, shader, i):
        """how often a shader's map i repeats over the part's coordinates"""
        f = self.offsets(self.defs.fourcc_struct(shader.group))
        mf = self.offsets("ShaderTransparentChicagoMap")
        _, pointer = self.block(shader.address + f["maps"])
        address = pointer + int(i) * self.defs.size("ShaderTransparentChicagoMap")
        return struct.unpack("<f", self.m.read(address + mf["map u scale"], 4))[0] or 1.0

    def seen(self, azimuth, height, layers):
        # (under the horizon there is something only where there is land)
        return self.look(direction(azimuth, height if "land" in self.layers else max(height, LOWEST)), layers)

    def look(self, d, layers):
        """Halo's sky in a direction, these layers over one another"""
        colour = self.haze[0]
        for kind in layers:
            c = self.layers[kind].at(d) if kind in self.layers else None
            if c is not None:
                colour = mix(colour, c[:3], c[3] if kind != "sky" else 1.0)
        return mix(colour, *self.haze)

    # ---------- the N64's

    def texture(self, texels, width, height, env):
        """an I4 texture of these texels (0 to 1), rows of 8-byte words; the
        texels as they are kept"""
        levels = [int(min(1.0, max(0.0, t)) * 15 + 0.5) for t in texels]
        stride = (width // 2 + 7) // 8 * 8
        rows = bytearray()
        for y in range(height):
            row = levels[y * width:(y + 1) * width]
            rows += bytes(row[x] << 4 | row[x + 1] for x in range(0, width, 2)).ljust(stride, b"\0")
        return [width, height, stride, bytes(rows), 0, width, env]

    def star_tile(self):
        """the stars' texture: the texel of each part of Halo's map as bright
        as the light in it, of two side by side the brighter"""
        width, height, data, repeats = self.stars[-1]
        twinkle = self.stars[-2]
        size = next(n for most, n in STARS if repeats < most)
        step = width // size
        light = [0.0] * (size * size)
        for y in range(height):
            for x in range(width):
                own = max(data[(y * width + x) * 4:][:3])
                if own:
                    u, v = (x + 0.5) / width / repeats, (y + 0.5) / height / repeats
                    light[y // step * size + x // step] += own * max(Layer.texel(twinkle, u, v)[:3])
        scale = STAR_GAIN / 17 / (STAR_PIXEL * repeats) ** 2
        levels = [min(STAR_MOST, int(e * scale)) for e in light]
        kept = []
        for i, own in enumerate(levels):
            beside = [(i // size + dy) % size * size + (i + dx) % size for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dx or dy]
            kept.append(own if all((own, light[i], i) > (levels[k], light[k], k) for k in beside) else 0)
        return self.texture([own / 15 for own in kept], size, size, None)

    def star(self, azimuth, height, size):
        """the stars at a corner of the dome: their texels, and how much of
        their light is there (nothing at the clouds' picture's edge)"""
        d = direction(azimuth, height)
        u, v = self.layers["sky"].place(d)
        share = 0.0 if "clouds" in self.layers and height <= CLOUD_ROWS[-1] else 1.0
        for m in self.stars[:-2]:
            share *= max(Layer.texel(m, u, v)[:3])
        band = self.layers["haze"].at(d) if "haze" in self.layers else None
        share *= (1.0 - band[3] if band else 1.0) * (1.0 - self.haze[1])
        repeats = self.stars[-1][3]
        return (u - 0.5) * repeats * size, (v - 0.5) * repeats * size, share

    def dome(self):
        """the dome: its rows under the clouds' picture in eighths of the way
        round, then the rows above it. A corner's colour under the clouds is
        the darkest seventh of the sky's about it, and the texture brings
        the clouds, toward one colour (ENV)"""
        step = 360.0 / SECTORS
        rows = {}
        if "clouds" not in self.layers:
            for e in CLEAR_ROWS + CLEAR_UPPER_ROWS:
                rows[e] = [self.seen(180 - i * step, e, self.BEHIND) for i in range(SECTORS)]
            self.dome_pieces(rows, CLEAR_ROWS, CLEAR_UPPER_ROWS, -1)
            return
        lower = LEVEL_ROWS if self.open or "land" in self.layers else CLOUD_ROWS
        for e in lower:
            rows[e] = []
            for i in range(SECTORS):
                around = [self.seen(180 - i * step - 9 + 1.5 * j, min(40.0, max(LOWEST, e - 4 + k)), self.BEHIND)
                          for k in range(9) for j in range(13)]
                order = sorted(around, key=sum)
                rows[e].append(mean(order[:len(order) // 7]))
        for e in UPPER_ROWS[1:]:
            rows[e] = [self.seen(180 - i * step, e, ("sky",)) for i in range(SECTORS)]
        # the clouds' picture
        width, height = CLOUDS
        colours, sky = [], []
        for y in range(height):
            e = CLOUD_ROWS[-1] * (1 - (y + 0.5) / height)
            for x in range(width):
                a = 180 - (x + 0.5) / width * 360
                colours.append(mean([self.seen(a + da, e + de, self.BEHIND) for da in (-0.18, 0.18)
                                     for de in (-0.17, 0.17)]))
                sky.append(self.seen(a, e, ("sky",)))
        change = [math.dist(c, s) for c, s in zip(colours, sky)]
        cut = quantile(change, 0.9)
        cloud = [c for c, w in zip(colours, change) if w >= cut]
        light = [sum(c) for c in cloud]
        cut = quantile(light, 0.6)
        env = mean([c for c, s in zip(cloud, light) if s >= cut])
        texels = []
        for y in range(height):
            e = CLOUD_ROWS[-1] * (1 - (y + 0.5) / height)
            j = max(k for k in range(len(lower) - 1) if lower[k] <= e)
            fe = (e - lower[j]) / (lower[j + 1] - lower[j])
            low, high = rows[lower[j]], rows[lower[j + 1]]
            line = []
            for x in range(width):
                f = (x + 0.5) / width * SECTORS
                i = int(f)
                base = mix(mix(low[i], low[(i + 1) % SECTORS], f - i), mix(high[i], high[(i + 1) % SECTORS], f - i), fe)
                t = toward(colours[y * width + x], base, env)
                # (faint ones cut: the dome's own unevenness, not clouds)
                s = min(1.0, max(0.0, (t - 0.03) / 0.09))
                line.append(t * s * s * (3 - 2 * s) * (0.5 if e > 30 else 1.0))
            texels += line[-CLOUD_PAD:] + line + line[:CLOUD_PAD]
        clouds = self.texture(texels, width + 2 * CLOUD_PAD, height, env)
        first = len(self.textures)
        for q in range(4):
            self.textures.append(clouds[:4] + [q * width // 4, CLOUD_LOAD, env])
        self.dome_pieces(rows, lower, UPPER_ROWS, first)

    def dome_pieces(self, rows, lower, upper, first):
        """the dome's pieces from its corners' colours (rows: by height, by
        sector); first: the clouds' first texture, or -1"""
        step = 360.0 / SECTORS
        width, height = CLOUDS
        stars = -1
        if self.stars:
            stars = len(self.textures)
            self.textures.append(self.star_tile())

        def quads(columns, heights, texture):
            triangles = []
            for i in columns:
                for e0, e1 in zip(heights, heights[1:]):
                    corners = []
                    for e, k in ((e0, i), (e0, i + 1), (e1, i), (e1, i + 1)):
                        # (the top: one corner)
                        k = 0 if e == 90 else k
                        s = t = 0.0
                        colour = rows[e][k % SECTORS]
                        if texture >= 0 and texture == stars:
                            s, t, share = self.star(180 - k * step, e, self.textures[stars][0])
                            colour = (*colour, share)
                        elif texture >= 0:
                            s = CLOUD_PAD + k * width / SECTORS - 0.5
                            t = (CLOUD_ROWS[-1] - e) / CLOUD_ROWS[-1] * height - 0.5
                        corners.append((direction(180 - k * step, e), s, t, colour))
                    triangles.append((corners[0], corners[1], corners[2]))
                    if e1 < 90:
                        triangles.append((corners[1], corners[3], corners[2]))
            return triangles

        for i in range(0, SECTORS, 2):
            self.pieces.append((quads((i, i + 1), upper, stars), stars, True))
        for i in range(0, SECTORS, 2):
            texture = first + i * 4 // SECTORS if first >= 0 else stars
            self.pieces.append((quads((i, i + 1), lower, texture), texture, True))

    def shore(self):
        """the land and the sea, from the horizon down: under each sixteenth
        of the way round a corner's colour is the darkest seventh about it,
        and the picture brings the rest, the land's light, toward one colour.
        Under the land the sea goes on, in its corners' colours alone (Halo's
        does too, to where its near plane cuts it)"""
        step = 360.0 / SECTORS
        width, height = SHORE
        layers = ("sea", "land", "clouds")
        texel = SHORE_LOW / (height - 1)
        colours = [mean([self.seen(180 - (x + 0.5 + dx) / width * 360, -(y + 0.5 + dy) * texel, layers)
                         for dx in (-0.25, 0.25) for dy in (-0.25, 0.25)]) for y in range(height - 1) for x in range(width)]
        light = [sum(c) for c in colours]
        cut = quantile(light, 0.9)
        env = clamp(mean([c for c, s in zip(colours, light) if s >= cut]))
        rows = {}
        for e in SEA_ROWS:
            middle = -e / texel - 0.5
            near = [y for y in range(height - 1) if abs(y - middle) <= 2.5] if e > SEA_ROWS[-1] else [height - 2]
            rows[e] = [mean(sorted((colours[y * width + (i * width // SECTORS + x) % width] for y in near
                                    for x in range(-width // SECTORS // 2, width // SECTORS // 2)), key=sum)
                            [:max(1, len(near) * width // SECTORS // 7)]) for i in range(SECTORS)]
        for e in SEA_BELOW:
            rows[e] = [mean([self.seen(180 - (i + dx) * step, e * f, ("sea",)) for dx in (-0.4, 0, 0.4) for f in (0.8, 0.9, 1)])
                       for i in range(SECTORS)]
        rows[-90] = [mean(rows[-90])] * SECTORS
        texels = []
        for y in range(height - 1):
            e = -(y + 0.5) * texel
            j = max(k for k in range(len(SEA_ROWS) - 1) if SEA_ROWS[k] >= e)
            fe = (e - SEA_ROWS[j]) / (SEA_ROWS[j + 1] - SEA_ROWS[j])
            line = []
            for x in range(width):
                f = (x + 0.5) / width * SECTORS
                i = int(f)
                low, high = ([rows[SEA_ROWS[q]][k % SECTORS] for k in (i, i + 1)] for q in (j, j + 1))
                line.append(toward(colours[y * width + x], mix(mix(*low, f - i), mix(*high, f - i), fe), env))
            texels += line[-CLOUD_PAD:] + line + line[:CLOUD_PAD]
        texels += [0.0] * (width + 2 * CLOUD_PAD)
        picture = self.texture(texels, width + 2 * CLOUD_PAD, height, env)
        first = len(self.textures)
        for q in range(4):
            self.textures.append(picture[:4] + [q * width // 4, CLOUD_LOAD, env])
        heights = SEA_ROWS + SEA_BELOW

        def corner(i, e):
            t = -e / texel - 0.5 if e > SEA_ROWS[-1] else height - 1.0
            # (straight down: one corner)
            i = i if e > -90 else q
            return direction(180 - i * step, e), CLOUD_PAD + i * width / SECTORS - 0.5, t, rows[e][i % SECTORS]

        for q in range(0, SECTORS, 2):
            triangles = []
            for i in (q, q + 1):
                for e0, e1 in zip(heights, heights[1:]):
                    a, b, c, d = corner(i, e1), corner(i + 1, e1), corner(i, e0), corner(i + 1, e0)
                    triangles += [(a, b, c), (b, d, c)] if e1 > -90 else [(a, d, c)]
            self.pieces.append((triangles, first + q * 4 // SECTORS, True))

    def planet_disc(self, part):
        """Threshold or Basis: a disc of rings of corners on the plane of its
        quad (at dusk Threshold's is cut off near the horizon: its rings
        follow the cut). A corner's colour is the darker half of Halo's
        picture about it, and the texture brings the rest, toward one
        colour"""
        sides, rings, size, parts = OUTLINES[part]
        o, u, v, img = self.quads[part]
        x0, y0, x1, y1 = img.getchannel("A").point(lambda a: 255 if a >= 128 else 0).getbbox()
        cx, cy = (x0 + x1) / 2 / img.width, (y0 + y1) / 2 / img.height
        rx, ry = (x1 - x0) / 2 / img.width, (y1 - y0) / 2 / img.height
        far, angles = disc_outline(img.getchannel("A"), (x0, y0, x1, y1), sides)

        def at(x, y):
            """the place x, y of the disc's radii from its middle"""
            p, q = cx + rx * x, cy + ry * y
            return tuple(o[k] + p * u[k] + q * v[k] for k in range(3))

        def halo(x, y, layers):
            d = unit(at(x, y))
            return self.look(d, layers)

        # the texture's texels span the outer ring
        reach = rings[-1]
        texel = 2 * reach / size
        places = [(-reach + (i + 0.5) * texel, -reach + (j + 0.5) * texel) for j in range(size) for i in range(size)]
        colours = [mean([halo(x + dx * texel, y + dy * texel, self.WHOLE) for dx in (-0.3, 0.0, 0.3)
                         for dy in (-0.3, 0.0, 0.3)]) for x, y in places]
        inside = [math.hypot(x, y) / far(math.atan2(y, x)) for x, y in places]
        light = [sum(c) for c in colours]
        cut = quantile([s for s, r in zip(light, inside) if r < 0.99], 0.93)
        env = clamp(tuple(c * 1.06 for c in mean([c for c, s, r in zip(colours, light, inside)
                                                  if r < 0.99 and s >= cut])))
        corners = [(0.0, 0.0, 0.0)] + [(r * far(a) * math.cos(a), r * far(a) * math.sin(a), r)
                                       for r in rings[1:] for a in angles]
        shades = []
        for x, y, r in corners:
            if r > 1:
                shades.append(clamp(halo(x, y, self.BEHIND)))
                continue
            near = 0.13 if r < 0.8 else 0.05
            distances = [math.hypot(px - x, py - y) for px, py in places]
            picked = [i for i, d in enumerate(distances) if d < near and inside[i] < 1.0]
            if len(picked) < 3:
                far = sorted(distances)[4]
                picked = [i for i, d in enumerate(distances) if d <= far]
            shades.append(clamp(darkest([colours[i] for i in picked], env, 2)))

        def corner(ring, k):
            return 0 if ring == 0 else 1 + (ring - 1) * sides + k % sides

        slices = []
        for k in range(sides):
            triangles = [(corner(0, 0), corner(1, k + 1), corner(1, k))]
            for r in range(1, len(rings) - 1):
                a, b, c, d = corner(r, k), corner(r, k + 1), corner(r + 1, k), corner(r + 1, k + 1)
                triangles += [(a, b, c), (b, d, c)]
            slices.append(triangles)
        # the texels: what the corners' colours, drawn first, leave to do
        texels = [0.0] * (size * size)
        for triangle in (t for s in slices for t in s):
            (ax, ay, _), (bx, by, _), (gx, gy, _) = (corners[i] for i in triangle)
            area = (bx - ax) * (gy - ay) - (gx - ax) * (by - ay)
            low_x, high_x = min(ax, bx, gx), max(ax, bx, gx)
            low_y, high_y = min(ay, by, gy), max(ay, by, gy)
            for j in range(max(0, int((low_y + reach) / texel - 1)), min(size, int((high_y + reach) / texel + 1))):
                for i in range(max(0, int((low_x + reach) / texel - 1)), min(size, int((high_x + reach) / texel + 1))):
                    n = j * size + i
                    x, y = places[n]
                    wb = ((x - ax) * (gy - ay) - (gx - ax) * (y - ay)) / area
                    wg = ((bx - ax) * (y - ay) - (x - ax) * (by - ay)) / area
                    if wb < 0 or wg < 0 or wb + wg > 1 or inside[n] > 1.0:
                        continue
                    base = tuple(shades[triangle[0]][q] * (1 - wb - wg) + shades[triangle[1]][q] * wb +
                                 shades[triangle[2]][q] * wg for q in range(3))
                    texels[n] = toward(colours[n], base, env)
        texture = len(self.textures)
        self.textures.append(self.texture(texels, size, size, env))
        # (its middle at distance 1: the corners in tiny3d's 16 bits)
        scale = 1 / math.sqrt(dot(at(0, 0), at(0, 0)))

        def vertex(i):
            x, y, _ = corners[i]
            return (tuple(c * scale for c in at(x, y)), (x / reach + 1) / 2 * (size - 1), (y / reach + 1) / 2 * (size - 1),
                    shades[i])

        for p in range(parts):
            own = slices[p * sides // parts:(p + 1) * sides // parts]
            self.pieces.append(([tuple(vertex(i) for i in t) for s in own for t in s], texture, False))
        if part == "threshold":
            # a cone wholly inside its outline: a window inside it needs no
            # dome behind
            middle = unit(at(0, 0))
            last = corners[-sides:]
            edge = [unit(at(*(p[q] + (n[q] - p[q]) * f for q in (0, 1)))) for p, n in zip(last, last[1:] + last[:1])
                    for f in (0.0, 0.25, 0.5, 0.75)]
            self.cover = (middle, max(dot(middle, d) for d in edge))

    def ring_feet(self):
        """the ring: its band's two feet, from the horizon up, each in rows
        across it: two corners inside its edges, with the texture between
        them, and one on each side in the colour of the sky behind it"""
        layer = self.layers["ring"]

        def on(azimuth, height):
            c = layer.at(direction(azimuth, max(height, LOWEST)))
            return c is not None and c[3] > 0.5

        # the feet: where the band crosses 20 degrees
        n = 1440
        hits = [k for k in range(n) if on(180 - (k + 0.5) * 360 / n, 20)]
        groups = []
        for k in hits:
            if groups and k - groups[-1][-1] <= 3:
                groups[-1].append(k)
            else:
                groups.append([k])
        if len(groups) > 1 and groups[0][0] + n - groups[-1][-1] <= 3:
            groups[0] = [k - n for k in groups.pop()] + groups[0]
        ends = []
        for group in groups:
            x = sum(group) / len(group)
            rows = []
            for e in RING_ROWS:
                left = right = x
                while on(180 - (math.floor(left + 0.5) + 0.5) * 360 / n, e) and x - left < n * 0.14:
                    left -= 1
                while on(180 - (math.floor(right + 0.5) + 0.5) * 360 / n, e) and right - x < n * 0.14:
                    right += 1
                a, b = 180 - (left + 1) / n * 360, 180 - right / n * 360
                if a - b > 0.05:
                    rows.append((e, a, b))
                if right - left > 2 and e > 20:
                    x = (left + right) / 2
            if len(rows) >= 3:
                line = self.ring_foot(rows)
                if rows[-1][0] == RING_ROWS[-1]:
                    ends.append([(direction(azimuth, RING_ROWS[-1]), colour) for azimuth, colour in line])
        if len(ends) == 2:
            self.ring_overhead(*ends)

    def ring_overhead(self, near, far):
        """the ring from the top of one foot to the other's (each its four
        corners there, across it: position, colour): narrow, and in one
        colour nearly, so that one more row of corners, half way, does"""
        # (across it the other way: the feet face each other)
        far = far[::-1]
        middle = unit(tuple(a + b for a, b in zip(near[1][0], far[2][0])))
        side = unit(tuple(near[1][0][k] - near[2][0][k] + far[1][0][k] - far[2][0][k] for k in range(3)))

        def beside(degrees):
            w = math.radians(degrees)
            return tuple(middle[k] * math.cos(w) + side[k] * math.sin(w) for k in range(3))

        def on(degrees):
            c = self.layers["ring"].at(beside(degrees))
            return c is not None and c[3] > 0.5

        hits = [k * 0.02 for k in range(-100, 101) if on(k * 0.02)]
        if not hits:
            return
        low, high = hits[0], hits[-1]
        around = [kind for kind in self.WHOLE if kind != "ring"]
        inner = mean([self.look(beside(low + (high - low) * f), self.WHOLE) for f in (0.2, 0.35, 0.5, 0.65, 0.8)])
        half = [(beside(high + RING_EDGE), self.look(beside(high + RING_EDGE), around)), (beside(high), inner),
                (beside(low), inner), (beside(low - RING_EDGE), self.look(beside(low - RING_EDGE), around))]
        rows = [[(position, 0.0, 0.0, clamp(colour)) for position, colour in line] for line in (near, half, far)]
        triangles = []
        for line, after in zip(rows, rows[1:]):
            for k in range(3):
                triangles += [(line[k], line[k + 1], after[k]), (line[k + 1], after[k + 1], after[k])]
        self.pieces.append((triangles, -1, False))

    def ring_foot(self, rows):
        size = RING_SIZE
        heights = [e for e, _, _ in rows]

        def between(e, values):
            j = min(max(k for k in range(len(heights)) if k == 0 or heights[k] <= e), len(heights) - 2)
            f = min(1.0, max(0.0, (e - heights[j]) / (heights[j + 1] - heights[j])))
            a, b = values[j], values[j + 1]
            return mix(a, b, f) if isinstance(a, tuple) else a + (b - a) * f

        # the texture: across the band, and up it by the root of the height
        # (more texels low, where it is wide)
        lefts, rights = [a for _, a, _ in rows], [b for _, _, b in rows]
        up = [((j + 0.5) / size) ** 2 * RING_TOP for j in range(size)]
        colours = []
        for j in range(size):
            # (a texel's mean over its height, of the band alone: beside its
            # outline the nearest texel's that has some)
            line = [[] for _ in range(size)]
            for k in range(4):
                e = ((j + (k + 0.5) / 4) / size) ** 2 * RING_TOP
                a, b = between(e, lefts), between(e, rights)
                for i in range(size):
                    d = direction(a + (b - a) * (i + 0.5) / size, max(e, LOWEST))
                    ring = self.layers["ring"].at(d)
                    if ring is not None and ring[3] > 0.9:
                        line[i].append(self.look(d, self.WHOLE))
            have = [i for i in range(size) if line[i]]
            if not have:
                raise ValueError(f"{self.name}: its ring has a gap")
            colours += [mean(line[min(have, key=lambda h: abs(h - i))]) for i in range(size)]
        light = [sum(c) for c in colours]
        cut = quantile(light, 0.9)
        env = clamp(tuple(c * 1.03 for c in mean([c for c, s in zip(colours, light) if s >= cut])))
        lines = []
        for e, a, b in rows:
            edge = RING_EDGE / max(0.2, math.cos(math.radians(e)))
            line = [(a + edge, self.seen(a + edge, e, self.BEHIND))]
            for side in (0, 1):
                near = [colours[j * size + i] for j in range(size) if abs(up[j] - e) < max(1.2, e * 0.12)
                        for i in range(size) if abs((i + 0.5) / size - side) < 0.3] if e <= RING_TOP else []
                if e > RING_TOP:
                    c = self.seen(a + (b - a) * (0.2 + 0.6 * side), e, self.WHOLE)
                elif len(near) > 3:
                    c = darkest(near, env, 2)
                else:
                    c = self.seen(a + (b - a) * side, e, self.WHOLE)
                line.append((a + (b - a) * side, c))
            line.append((b - edge, self.seen(b - edge, e, self.BEHIND)))
            lines.append(line)
        inner = [[clamp(line[q][1]) for line in lines] for q in (1, 2)]
        texels = []
        for j, e in enumerate(up):
            a, b = between(e, inner[0]), between(e, inner[1])
            texels += [toward(colours[j * size + i], mix(a, b, (i + 0.5) / size), env) for i in range(size)]
        # its last row and column nothing: the parts drawn in their corners'
        # colours alone read that texel (one mode for the whole foot)
        for i in range(size):
            texels[(size - 1) * size + i] = 0.0
        texture = len(self.textures)
        self.textures.append(self.texture(texels, size, size, env))

        def vertex(row, column, painted):
            azimuth, colour = lines[row][column]
            s = t = float(size - 1)
            if painted:
                # (the texture's rows but the last two, which the filter
                # must not mix)
                s = (column - 1) * (size - 1)
                t = min(size - 2.0, math.sqrt(heights[row] / RING_TOP) * (size - 1))
            return direction(azimuth, heights[row]), s, t, clamp(colour)

        triangles = []
        for row in range(len(rows) - 1):
            for column in range(3):
                painted = column == 1 and heights[row + 1] <= RING_TOP
                a, b, c, d = (vertex(row + i, column + j, painted) for i, j in ((0, 0), (0, 1), (1, 0), (1, 1)))
                triangles += [(a, b, c), (b, d, c)]
        self.pieces.append((triangles, texture, False))
        return lines[-1]

    # ---------- the windows

    def windows(self):
        """the openings that show the sky: the collision's surfaces without a
        material (Halo's sky surfaces), those of one flat opening as one.
        Each its plane, its outline and the clusters in front of it"""
        tag = (self.m.bsps or [self.m.load_bsp(0)])[0][0]
        f = self.offsets("ScenarioStructureBSP")
        bsp = CollisionBSP.read(self.m, self.block(tag.address + f["collision bsp"])[1])
        count, pointer = self.block(tag.address + f["leaves"])
        size, at = self.defs.size("ScenarioStructureBSPLeaf"), self.offsets("ScenarioStructureBSPLeaf")["cluster"]
        clusters = [struct.unpack("<h", self.m.read(pointer + i * size + at, 2))[0] for i in range(max(count, 0))]
        return find_windows(bsp, clusters)

    # ---------- the file

    def write(self):
        """levels/<map>.sky, or nothing when the map's sky is not the one
        this class knows; the statistics"""
        sky_file = self.clear()
        model = self.sky_model()
        if model is None or not self.read(self.model_parts(model)):
            return {"painted sky": "none (another sky)"}
        self.dome()
        if "land" in self.layers:
            self.shore()
        else:
            for part in ("threshold", "basis"):
                self.planet_disc(part)
            self.ring_feet()
        windows = [] if self.open else gather(self.windows())
        data = pack_painted(self.pieces, self.textures, windows, self.cover, self.name in FEW_PLAYERS)
        if len(data) + MATRIX_BYTES > PAINTED_BYTES:
            raise ValueError(
                f"{self.name}: its painted sky takes {len(data) + MATRIX_BYTES} bytes of memory (a file of {len(data)}, "
                f"{len(windows)} windows in it, and {MATRIX_BYTES} of matrices), more than the {PAINTED_BYTES} it may: "
                "nothing was written (tools/n64/sky.py, PAINTED_BYTES)")
        sky_file.parent.mkdir(parents=True, exist_ok=True)
        sky_file.write_bytes(data)
        return {"painted sky": f"{len(self.pieces)} pieces", "file": len(data),
                "triangles": sum(len(p[0]) for p in self.pieces), "windows": len(windows)}


def find_windows(bsp, clusters):
    """a collision BSP's surfaces without a material as windows: (plane,
    outline, clusters); clusters: each of its leaves'"""
    surfaces = [s for s in range(len(bsp.surfaces)) if bsp.surfaces[s][4] < 0]
    polygons = {s: bsp.surface_polygon(s) for s in surfaces}
    planes = {s: bsp.plane_of(bsp.surfaces[s][0]) for s in surfaces}
    groups = []
    for s in surfaces:
        # (with every group it shares an edge with, nearly in its plane)
        joined = [g for g in groups if any(len(set(polygons[s]) & set(polygons[o])) >= 2 and
                                           dot(planes[s], planes[o]) > WINDOW_FLAT for o in g)]
        groups = [g for g in groups if g not in joined] + [[s] + [o for g in joined for o in g]]
    out = []
    for group in sorted(sorted(g) for g in groups):
        normal = unit(tuple(sum(planes[s][k] for s in group) for k in range(3)))
        points = sorted({tuple(bsp.vertices[v][:3]) for s in group for v in polygons[s]})
        corners = outline(points, normal)
        # (the plane at its corner farthest back: an eye behind it sees none)
        plane = normal + (min(dot(normal, p) for p in corners),)
        middle = tuple(sum(p[k] for p in corners) / len(corners) for k in range(3))
        owners = set()
        for s in group:
            shape = [bsp.vertices[v][:3] for v in polygons[s]]
            centre = tuple(sum(p[k] for p in shape) / len(shape) for k in range(3))
            for f in (0.0, 0.5, 0.95):
                for p in shape:
                    for distance in (0.02, 0.1, 0.3):
                        q = tuple(centre[k] + (p[k] - centre[k]) * f + normal[k] * distance for k in range(3))
                        leaf = bsp.test_point(q)
                        if leaf != COLLISION_NONE and 0 <= leaf < len(clusters) and clusters[leaf] >= 0:
                            owners.add(clusters[leaf])
        out.append((plane, corners, sorted(owners)))
    return out


def gather(windows):
    """windows side by side (two corners shared) that are nearly in one plane
    (GATHER_BENT) as one: (plane, corners, clusters); the least bent first"""
    def one(group):
        # (their normals by their areas)
        total = [0.0, 0.0, 0.0]
        for plane, shape, _ in group:
            for a, b in zip(shape[1:], shape[2:]):
                sides = [tuple(p[k] - shape[0][k] for k in range(3)) for p in (a, b)]
                size = math.sqrt(dot(cross(*sides), cross(*sides)))
                total = [total[k] + plane[k] * size for k in range(3)]
        normal = unit(tuple(total))
        corners = list(dict.fromkeys(p for _, shape, _ in group for p in shape))
        far = [dot(normal, p) for p in corners]
        # (one without clusters is always looked at)
        own = sorted({c for w in group for c in w[2]}) if all(w[2] for w in group) else []
        return max(far) - min(far), (normal + (min(far),), corners, own)

    groups = [[w] for w in windows]
    while True:
        pairs = [(one(a + b)[0], i, j) for i, a in enumerate(groups) for j, b in enumerate(groups[:i])
                 if len({p for w in a for p in w[1]} & {p for w in b for p in w[1]}) >= 2]
        bent, i, j = min(pairs, default=(math.inf, 0, 0))
        if bent > GATHER_BENT:
            return [g[0] if len(g) == 1 else one(g)[1] for g in groups]
        groups[j] += groups.pop(i)


def outline(points, normal):
    """the convex outline of points in one plane, in order about normal"""
    across = unit(cross(normal, (1.0, 0.0, 0.0) if abs(normal[0]) < 0.7 else (0.0, 1.0, 0.0)))
    up = cross(normal, across)
    flat = sorted((dot(p, across), dot(p, up), p) for p in points)

    def half(ordered):
        chain = []
        for q in ordered:
            while len(chain) > 1:
                (ax, ay, _), (bx, by, _) = chain[-2:]
                if (bx - ax) * (q[1] - ay) - (by - ay) * (q[0] - ax) > 1e-6:
                    break
                chain.pop()
            chain.append(q)
        return chain[:-1]

    return [p for _, _, p in half(flat) + half(flat[::-1])]


def piece_cone(directions):
    """the cone about these directions: its axis and the cosine of its half
    angle"""
    axis = unit(tuple(sum(d[k] for d in directions) for k in range(3)))
    return axis, min(dot(axis, d) for d in directions)


def pack_painted(pieces, textures, windows, cover, few_players=False):
    """the file's bytes (see the module's text)"""
    vertices, indices, texels = bytearray(), bytearray(), bytearray()
    piece_rows, texture_rows, window_rows = b"", b"", b""
    corners, window_numbers = {}, []
    for triangles, texture, is_dome in pieces:
        numbers, rows = {}, []
        shape = []
        for t in triangles:
            for position, s, u, colour in t:
                key = (tuple(int(math.floor(c * SKY_FIXED + 0.5)) for c in position) +
                       (int(math.floor(s * 32 + 0.5)), int(math.floor(u * 32 + 0.5))) +
                       tuple(int(c * 255 + 0.5) for c in clamp((*colour, 1.0)[:4])))
                if key not in numbers:
                    numbers[key] = len(rows)
                    rows.append(key)
                shape.append(numbers[key])
        shape = [tuple(shape[i:i + 3]) for i in range(0, len(shape), 3)]
        axis, cosine = piece_cone([unit(r[:3]) for r in rows])
        # (the corners of its outline first: as the eye sees them, on a plane
        # across the axis)
        seen = {tuple(c / dot(r, axis) for c in r[:3]): i for i, r in enumerate(rows)}
        first = [seen[p] for p in outline(list(seen), axis)]
        order = first + [i for i in range(len(rows)) if i not in first]
        rows = [rows[i] for i in order]
        strips = []
        for strip in triangle_strips(shape):
            strip = [order.index(i) for i in strip]
            strips += [strip[0] | (0x8000 if strips else 0)] + strip[1:]
        if len(strips) * 2 + 8 > (VERTEX_CACHE - len(rows)) * CACHED_CORNER:
            raise ValueError(f"a piece of {len(rows)} corners and {len(strips)} indices")
        piece_rows += struct.pack(">4fhBBHHII", *axis, cosine, texture, is_dome, len(first), len(rows), len(strips),
                                  len(vertices), len(indices))
        for a, b in zip(rows[::2], (rows + rows[-1:])[1::2]):
            vertices += struct.pack(">3hH3hH4B4B4h", *a[:3], 0, *b[:3], 0, *a[5:], *b[5:], *a[3:5], *b[3:5])
        indices += struct.pack(f">{len(strips)}H", *strips)
        indices += b"\0" * (-len(indices) % 8)
    places = {}
    for width, height, stride, rows, first, columns, env in textures:
        if rows not in places:
            places[rows] = len(texels)
            texels += rows
        colour = [int(c * 255 + 0.5) for c in clamp(env)] + [255] if env else [0] * 4
        texture_rows += struct.pack(">I4B4H", places[rows], *colour, stride, height, first, columns)
    for plane, shape, own in windows:
        # (and a little: the renderer reckons in floats)
        bent = max(dot(plane, p) for p in shape) - plane[3] + 0.001
        window_rows += struct.pack(">5f4H", *plane, bent, len(window_numbers), len(shape),
                                   len(window_numbers) + len(shape), len(own))
        # (windows side by side share corners: each is in the file once)
        window_numbers += [corners.setdefault(struct.pack(">3f", *p), len(corners)) for p in shape]
        window_numbers += own
    if len(corners) > WINDOW_CORNERS:
        raise ValueError(f"the windows have {len(corners)} corners, more than the {WINDOW_CORNERS} they may")
    head = struct.pack(">4s4H", b"H64K", 5, len(pieces), len(textures), len(windows))
    at = PAINTED_HEADER
    body = bytearray()
    places = []
    for section in (piece_rows, texture_rows, window_rows, b"".join(corners),
                    struct.pack(f">{len(window_numbers)}H", *window_numbers), vertices, indices, texels):
        body += b"\0" * (-len(body) % 16)
        places.append(at + len(body))
        body += section
    body += b"\0" * (-len(body) % 16)
    head += struct.pack(">8I", *places) + struct.pack(">2H", len(corners), len(window_numbers))
    head += struct.pack(">2I4fI", len(vertices), len(indices), *cover[0], cover[1], few_players)
    return bytes(head.ljust(PAINTED_HEADER, b"\0") + body)


def write(xmap, defs, filesystem, name):
    """levels/<name>.sky (and a space sky's sky/<name>-*.sprite: see the
    module's text); the statistics"""
    return (PaintedSky if name in PAINTED_MAPS + OPEN_MAPS else SpaceSky)(xmap, defs, filesystem, name).write()
