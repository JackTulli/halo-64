"""A space map's sky for the N64 (port/n64/src/n64_render.c, draw_space_sky).

Boarding Action's and Derelict's sky is a model about the eye: a dome of
stars (a stars map times a star mask, on Derelict also a faint nebula added),
the planet Threshold, the moon Basis and a galaxy band. The N64 draws:

- the dome as one repeating 64x64 CI4 star tile: one repeat of the stars map
  (it repeats 16 x 10 times over the dome, about 18 degrees each way) taken
  down to 64 texels, each texel the brightest it covers (the stars stay single
  bright texels), times the star mask's mean, on a backdrop colour (black, or
  the nebula's mean on Derelict). The renderer slides it with the view;
- the other parts with their own geometry and small cut-out CI4 textures:
  Threshold in 2 x 2 cells of 64x64 (a texel of margin all round), Basis
  32x32, the galaxy 128x32 (its dark texels cut out: the stars show there).

A sky is a space sky when its model has a part with the shader "space" whose
maps include "stars"; on other maps nothing is written (and an earlier
build's files are removed). Only the original game's maps (not Custom
Edition's, not the campaign's).

levels/<map>.sky (big-endian): 'H64K', u16 version 1, u16 feature count, u32
backdrop colour (0x00RRGGBB), u16 tile size, u16 0, char star sprite[48]; per
feature: char sprite[48], u16 vertex count, u16 triangle count, u16 flags (1
cut out), u16 texture width, u16 texture height, u16 0; vertices (float x, y,
z: the model's position / SKY_UNIT; float s, t in texels); triangles (u8 x 3,
padded to 4 bytes a feature). The sprites: sky/<map>-<part>.sprite."""

import math
import shutil
import struct
import tempfile
from pathlib import Path

from PIL import Image

from . import toolpaths
from .bitmaps import bitmap_images, decode
from .level import MKSPRITE, cutout_palette
from .models import strip_triangles

SKY_UNIT = 20000.0
TILE = 64
# Threshold: a 124-texel image in 2 x 2 cells of 62 texels, each a 64x64
# texture with a texel of margin all round (no seams with the filtering)
CELL = 62
CELLS = 2
GALAXY = (128, 32)
BASIS = 32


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

    def sprite(self, img, part, fmt, cut):
        """a CI4 sprite of img (RGBA): cut out (entry 15 transparent:
        level.py cutout_palette) or 16 colours (median cut)"""
        name = f"{self.name}-{part}"
        work = Path(tempfile.mkdtemp(prefix="n64sky-"))
        png = work / f"{name}.png"
        if cut:
            paletted, transparency = cutout_palette(img)
            paletted.save(png, transparency=transparency)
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
        """the dome's star field as one TILE x TILE tile (see the module's
        text); the count of stars above 24 for the log"""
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
        return out.convert("RGBA"), count

    @staticmethod
    def premultiplied(img):
        """over black: the colour times its alpha (in 32-bit floats), the
        alpha kept (for the cut)"""
        scale = [f32(a / 255.0) for a in range(256)]
        table = [[int(min(255.0, f32(c * scale[a]))) for c in range(256)] for a in range(256)]
        out = Image.new("RGBA", img.size)
        out.putdata([(table[a][r], table[a][g], table[a][b], a) for r, g, b, a in img.getdata()])
        return out

    def threshold(self, img, positions, uvs, triangles, features):
        img = self.premultiplied(img).resize((CELL * CELLS, CELL * CELLS), Image.LANCZOS)
        edged = Image.new("RGBA", (CELL * CELLS + 2, CELL * CELLS + 2))
        edged.paste(img, (1, 1))
        # the quad's plane: a position from (u, v) by one triangle (the quad
        # is planar, its uv affine)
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
            return tuple(pa[k] + w0 * (pb[k] - pa[k]) + w1 * (pc[k] - pa[k]) for k in range(3))

        for j in range(CELLS):
            for i in range(CELLS):
                crop = edged.crop((i * CELL, j * CELL, i * CELL + CELL + 2, j * CELL + CELL + 2))
                name = self.sprite(crop, f"threshold{i}{j}", "CI4", True)
                u0, u1 = i / CELLS, (i + 1) / CELLS
                v0, v1 = j / CELLS, (j + 1) / CELLS
                corners = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
                vertices = [at(u, v) + (u * CELL * CELLS - i * CELL + 1, v * CELL * CELLS - j * CELL + 1)
                            for u, v in corners]
                features.append((name, vertices, [(0, 1, 2), (0, 2, 3)], 1, 64, 64))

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
                star_sprite = self.sprite(tile, "stars", "CI4", False)
                continue
            if not maps or part not in ("threshold", "basis", "galaxy"):
                continue
            img = self.bitmap(maps[0])
            if part == "threshold":
                self.threshold(img, positions, uvs, triangles, features)
                continue
            if part == "basis":
                img = self.premultiplied(img).resize((BASIS, BASIS), Image.LANCZOS)
                name = self.sprite(img, "basis", "CI4", True)
                w, h = BASIS, BASIS
            else:
                # added to black: dark texels cut out (the stars behind
                # show), the rest drawn as it is
                img = img.resize(GALAXY, Image.LANCZOS).convert("RGB")
                alpha = img.convert("L").point(lambda v: 255 if v >= 10 else 0)
                img = Image.merge("RGBA", (*img.split(), alpha))
                name = self.sprite(img, "galaxy", "CI4", True)
                w, h = GALAXY
            vertices = [positions[i] + (uvs[i][0] * w, uvs[i][1] * h) for i in range(len(positions))]
            features.append((name, vertices, triangles, 1, w, h))
        out = bytearray(b"H64K" + struct.pack(">HHI", 1, len(features),
                                              (backdrop[0] << 16) | (backdrop[1] << 8) | backdrop[2]))
        out += struct.pack(">HH", TILE, 0) + star_sprite.encode().ljust(48, b"\0")
        for name, vertices, triangles, flags, w, h in features:
            out += name.encode().ljust(48, b"\0") + struct.pack(">HHHHHH", len(vertices), len(triangles), flags, w, h, 0)
            for v in vertices:
                out += struct.pack(">5f", *v)
            packed = b"".join(struct.pack(">BBB", *t) for t in triangles)
            out += packed + b"\0" * (-len(packed) % 4)
        sky_file.parent.mkdir(parents=True, exist_ok=True)
        sky_file.write_bytes(out)
        return {"space sky": f"{len(features)} features", "file": len(out), "sprites": sum(self.sizes.values()),
                "stars above 24": count}


def write(xmap, defs, filesystem, name):
    """levels/<name>.sky and sky/<name>-*.sprite for a space sky (see the
    module's text); the statistics"""
    return SpaceSky(xmap, defs, filesystem, name).write()
