"""A level's horizon: its ground, cliffs and structures simplified for the
distance, so that the game (load_level_horizon, port/n64/src/n64_horizon.h)
draws the whole level, to its end, in Halo's own fog.

tools/n64/convert.py makes levels/<map>.hzn beside levels/<map>.lvl, and
<map>-low.hzn beside the lighter level of three and four players, for the maps
of LEVELS. The mesh is level_horizon/horizon.c's work: the ROM builder for
Windows brings that program, any other build compiles it. Where that cannot be
done the level has no horizon (NoHorizon) and is drawn as before.

Near the eye the level's own batches are drawn. From a distance on the mesh
stands for them. Its triangles are joined within MESH.error of the level
(MESH.piece_error for structures, ROUGHER on some maps; TEST_SLACK in horizon.c lets a point of a new
triangle be a tenth further off). That does not bound the finished mesh: after it
the ground sinks wherever it lies above the level's, which would hide who stands
there, and so do the cells' borders. Measured on Blood Gulch's finished mesh: the
ground .22 units from the level on the mean, 1.09 at most; its rock .06 and 1.09;
its structures .01 and .70.

The mesh is cut into cells; a batch is drawn until every cell that it lies in is
far enough, so a piece changes whole and the ground never has a gap.

The mesh has three kinds of surface: the ground, all of it in one small colour
map of the level from above, its light baked in; surfaces of a texture that
covers much of the level (its cliffs' rock), in small levels of that texture
times their light; and the rest, in their texture's mean colour times their
light.

The file, levels/<map>.hzn (big-endian):

    header    'H64H', version, the level's batch count and check, the counts and
              offsets of struct horizon_header (n64_horizon.h), mesh_check
    cells     s16 min[3], max[3]; u16 first batch, count
    batches   by cell: u16 first vertex pair; u16 its strips / 8; u8 vertices,
              surface (0 ground, 1 plain, then the textures), triangles, 0
    rows      a bit a batch of the level each, from each byte's top down, whole
              words: ROW_*. Then the batches that lie in each cell, the words of
              such a row that have one: u16 by cell its first word (and the end),
              to a multiple of 4 bytes; the words; u8 by word its place in the row
    dims      by material of the level: u8 the mean of an overlay (255: none).
              Far enough the overlay is not drawn, what it lies on so much darker
    textures  u16 width, height of the first level (each next one half as large;
              a row of at least 8 texels: a narrower level twice over); u16
              levels; u16 0; u32 offset
    vertices  tiny3d T3DVertPacked, two a record
    strips    as the level's (level.py strip_chunks)
    pictures  the ground's CI4 texels and palette, then the textures' levels (I8)
    skyline   how low the sky is seen (n64_painted_sky.h struct painted_skyline):
              s16 the first column of blocks west and south; u16 how many each
              way; by column s16 its lowest block, u16 the blocks up to its end;
              by block 16 rows of heights, 4 bits each, by sector of the compass
"""

import math
import os
import shlex
import shutil
import statistics
import struct
import tempfile
import zlib
from collections import Counter, namedtuple
from pathlib import Path

from PIL import Image

from .level import (MATERIAL_ALPHA_TEST, MATERIAL_COARSE_UV, MATERIAL_DETAIL, MATERIAL_DOUBLE, MATERIAL_OVERLAY,
                    MATERIAL_TILED, MATERIAL_TRANSPARENT, MATERIAL_TWO_SIDED, MAXIMUM_BATCH_VERTICES, strip_chunks)
from .standins import sprite_texels
from .toolpaths import run, tool

VERSION = 3
# the maps that get one
LEVELS = {"bloodgulch", "sidewinder", "icefields", "dangercanyon"}
# the program that makes the mesh (in N64_TOOLS), and its source
TOOL = "horizon"
SOURCE = Path(__file__).parent / "level_horizon" / "horizon.c"
# world units: the error that triangles are joined within, the structures', how
# far a texture's seam may move, the cells' size, the least distance that the mesh
# is seen from (what nobody sees from there is left out), how far a batch reaches
# into the cells beside its own, how far the light on it may be off (of 1)
Settings = namedtuple("Settings", "error piece_error seam cell distance reach light")
MESH = Settings(0.45, 0.08, 4.5, 18.0, 18.0, 1.0, 0.15)
# maps whose structures may be farther off: a third fewer triangles on Sidewinder and
# 50 KB, on Ice Fields a quarter and 43 KB, the memory that their HUD at 640x240 is
# short of. Nobody on their structures is hidden by it. On the others a person or a
# weapon far away, one to three pixels large, would be now and then
ROUGHER = {"icefields": 0.24, "sidewinder": 0.24}
# with two players vehicles and scenery past the old range are drawn while so many
# pixels large (of 240 lines). Without a line here 5 (n64_horizon.h). Those between
# 5 and 8 took 3 ms of a frame at Sidewinder's longest views, in ares
TWO_VIEWS_PIXELS = {"dangercanyon": 8, "icefields": 8, "sidewinder": 8}
GROUND, PLAIN = -2, -1
# a face is steep where its normal rises less than this (60 degrees and more)
STEEP = 0.5
# a texture is kept when it covers this share of the level and its texels are
# at most so many a unit (a finer grain is its mean from afar)
KEPT_SHARE = 0.06
KEPT_DENSITY = 20
# a batch keeps its overlay where it would be so far off without (of white, the
# root of the mean square: can_dim)
CLIPPED = 8 / 255
# what one cycle of the N64's colour combiner can hold, a little less: 1.5 and
# more wraps round (n64_horizon.h record_dimmed_material)
MOST_IN_A_CYCLE = 1.45
# the ground's colour map: its side, its colours, the samples a texel's side
GROUND_SIDE = 64
GROUND_COLOURS = 16
GROUND_SAMPLES = 8
# its coordinates' steps: 2^shift finer than s10.5's 1/32 texel
GROUND_SHIFT = 3
# a kept texture's levels: the first is half its size
TEXTURE_LEVELS = 4
# the file's header
HEADER_SIZE = 64
# corners are one vertex where their coordinates agree to this, and their light
# lies within this of each other (a step of the picture's 5 bits either way)
VERTEX_STEPS = 24
VERTEX_LIGHT = 16 / 255
MAXIMUM_CELLS = 255
# the rows: batches that the mesh does not stand for (a force field); those with
# an overlay that the game can leave out; those overlays; four of the game's own
# to work in
ROW_ALONE, ROW_UNDER, ROW_OVER = 0, 1, 2
ROWS = 7
# the skyline's sectors (horizon.c SKY_SECTORS)
SKY_SECTORS = 16
# collision surfaces: a flag, and the sky's material
SURFACE_TWO_SIDED = 1
SKY_MATERIAL = -1


def strip_triangles(data, at):
    """the triangles of a batch's strips (level.py strip_chunks)"""
    out, more = [], 1
    while more:
        count, more = struct.unpack_from(">HH", data, at)
        indices = struct.unpack_from(f">{count}H", data, at + 8)
        at += (8 + count * 2 + 7) & ~7
        strip = []
        for index in indices:
            # (bit 15: another strip begins)
            strip = [index & 0x7FFF] if index & 0x8000 else strip + [index]
            if len(strip) >= 3:
                a, b, c = strip[-3:]
                out.append((a, b, c) if len(strip) % 2 else (b, a, c))
    return out


class Surfaces:
    """a converted level's (level.py LevelBuilder.write) triangles as the
    renderer colours them"""

    def __init__(self, data, filesystem):
        if data[:4] != b"H64L":
            raise ValueError("not a converted level")
        texture_count, material_count, _, self.batch_count = struct.unpack_from(">4H", data, 12)
        textures, materials, _, self.batches = struct.unpack_from(">4I", data, 20)
        vertices, _, indices = struct.unpack_from(">3I", data, 36)
        self.data = data
        self.filesystem = Path(filesystem)
        self.images, self.counts, self.means = {}, {}, {}
        self.textures = []
        for i in range(texture_count):
            name = data[textures + i * 28:textures + i * 28 + 24].split(b"\0")[0].decode()
            self.textures.append((name, *struct.unpack_from(">HH", data, textures + i * 28 + 24)))
        self.materials = [struct.unpack_from(">hH", data, materials + i * 4) for i in range(material_count)]
        # how much finer than 1/32 texel a material's coordinates are (level.py
        # UV_SHIFT: in the header, if the tables leave it the room)
        finer = 1 << (data[64] if textures > 64 else 0)
        # by batch: (texture, flags, corners (position, colour, st in 1/32
        # texel), triangles)
        self.records = []
        for i in range(self.batch_count):
            material, count, _, pair, strips = struct.unpack_from(">HBBII", data, self.batches + i * 24)
            corners = []
            step = 1 if self.materials[material][1] & (MATERIAL_TILED | MATERIAL_COARSE_UV) else finer
            for v in range(count):
                # (vertices in pairs of 32 bytes: position 8 each, colour, st)
                at, second = vertices + (pair + v // 2) * 32, v % 2
                corners.append((struct.unpack_from(">3h", data, at + second * 8),
                                [c / 255 for c in struct.unpack_from(">3B", data, at + 16 + second * 4)],
                                tuple(c / step for c in struct.unpack_from(">2h", data, at + 24 + second * 4))))
            self.records.append((*self.materials[material], corners, strip_triangles(data, indices + strips)))
        # a grey stretched from its darkest texel (level.py stretch_greys) as if
        # it were stretched to its brightest alone: the light on its corners
        # not doubled, its texels with the offset (image)
        slides, = struct.unpack_from(">H", data, 58)
        self.offsets = {}
        for i in range(slides):
            texture, offset = struct.unpack_from(">h4xB", data, self.batches + self.batch_count * 24 + i * 8)
            if offset:
                self.offsets[texture] = offset / 255
        self.records = [(texture, flags, [(place, [c * (1 + self.offsets[texture]) / 2 for c in colour], st)
                                          for place, colour, st in corners], faces)
                        if texture in self.offsets and flags & MATERIAL_DOUBLE else (texture, flags, corners, faces)
                        for texture, flags, corners, faces in self.records]
        self.walls = steep_textures(self.records)

    def check(self):
        """load_level_horizon's: FNV-1a over the batch table's words"""
        check = 2166136261
        for word in struct.unpack_from(f">{self.batch_count * 6}I", self.data, self.batches):
            check = ((check ^ word) * 16777619) & 0xFFFFFFFF
        return check

    def image(self, texture):
        """(width, height, texels) of a texture as converted"""
        if texture not in self.images:
            name = self.textures[texture][0]
            # (rom:/tex/<hash>.sprite, or its name alone)
            name = name.replace("rom:/", "").replace("tex/", "")
            path = self.filesystem / "tex" / (name if name.endswith(".sprite") else name + ".sprite")
            width, height, texels = sprite_texels(path)
            if texture in self.offsets:
                offset = self.offsets[texture]
                texels = [(*((c + offset) / (1 + offset) for c in t[:3]), t[3]) for t in texels]
            self.images[texture] = width, height, texels
        return self.images[texture]

    def mean(self, texture):
        if texture not in self.means:
            _, _, texels = self.image(texture)
            self.means[texture] = tuple(sum(t[k] for t in texels) / len(texels) for k in range(3))
        return self.means[texture]

    def greys(self, texture):
        """how many of a texture's texels have each brightness"""
        if texture not in self.counts:
            self.counts[texture] = Counter(round(sum(t[:3]) / 3, 2) for t in self.image(texture)[2])
        return self.counts[texture].items()


def steep_textures(records):
    """the terrain textures most of whose area is steep"""
    areas = {}
    for texture, flags, corners, faces in records:
        if not is_solid(flags) or not is_tiled(flags):
            continue
        for face in faces:
            a, b, c = (corners[v][0] for v in face)
            u, v = [b[k] - a[k] for k in range(3)], [c[k] - a[k] for k in range(3)]
            normal = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
            size = math.hypot(*normal)
            areas.setdefault(texture, [0, 0])[abs(normal[2]) < size * STEEP] += size
    return {texture for texture, (gentle, steep) in areas.items() if steep > gentle}


def is_tiled(flags):
    """a surface of terrain tiles (level.py)"""
    return bool(flags & (MATERIAL_TILED | MATERIAL_DETAIL))


def is_ground(level, texture, flags):
    """a surface that the picture from above shows: tiled, but no wall. A
    cliff's tiles there are the ground's over it: a black canyon was the
    colour of the snow on its rim"""
    return is_tiled(flags) and texture not in level.walls


def is_solid(flags):
    """drawn for itself and opaque"""
    return not flags & (MATERIAL_OVERLAY | MATERIAL_TRANSPARENT)


def can_dim(level, i):
    """whether the overlay after batch i can be left out, the batch itself
    darker (record_material's one-texture modes)"""
    if i + 1 >= level.batch_count or level.records[i + 1][0] < 0 or not level.records[i + 1][1] & MATERIAL_OVERLAY:
        return False
    texture, flags, batch, _ = level.records[i]
    if texture < 0 or not is_solid(flags) or is_tiled(flags) or flags & MATERIAL_ALPHA_TEST:
        return False
    # the N64 clips the batch's colour, then draws the overlay on it: no white
    # is left. Darkened first, what clips comes out too bright (a sunlit cliff
    # white from there on): such a batch keeps its overlay
    factor = brightness(flags)
    dim = level.mean(level.records[i + 1][0])[0]
    if dim * (1 + level.offsets.get(texture, 0)) > MOST_IN_A_CYCLE:
        return False
    off = count = 0
    for _, colour, _ in batch:
        light = sum(colour) / 3
        for grey, texels in level.greys(texture):
            lit = light * grey * factor
            off += texels * (min(1.0, lit * dim) - min(1.0, lit) * dim) ** 2
            count += texels
    return off <= count * CLIPPED ** 2


def triangle_area(a, b, c):
    u, v = [b[k] - a[k] for k in range(3)], [c[k] - a[k] for k in range(3)]
    n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    return math.sqrt(sum(x * x for x in n)) / 2


def texel_uv(st):
    """a vertex's coordinates in texels of its texture (s10.5)"""
    return [c / 32 for c in st]


def kept_textures(level):
    """the textures that the meshes keep"""
    areas, densities, cut, total = {}, {}, set(), 0
    for texture, flags, corners, faces in level.records:
        if not is_solid(flags):
            continue
        for face in faces:
            p = [[c / 64 for c in corners[v][0]] for v in face]
            area = triangle_area(*p)
            total += area
            if is_tiled(flags) or texture < 0:
                continue
            areas[texture] = areas.get(texture, 0) + area
            if flags & MATERIAL_ALPHA_TEST:
                cut.add(texture)
            uv = [texel_uv(corners[v][2]) for v in face[:2]]
            densities.setdefault(texture, []).append(math.dist(*uv) / max(math.dist(p[0], p[1]), 0.01))
    density = {t: statistics.median(d) for t, d in densities.items()}
    return [t for t in sorted(areas) if t in cut or areas[t] > KEPT_SHARE * total and density[t] <= KEPT_DENSITY]


def overlay_means(level):
    """by batch: what the overlay drawn over it leaves of its colour"""
    out = [1.0] * level.batch_count
    for i, (texture, flags, _, _) in enumerate(level.records):
        if flags & MATERIAL_OVERLAY and texture >= 0 and i:
            out[i - 1] = level.mean(texture)[0]
    return out


def brightness(flags):
    """how many times brighter the renderer draws a texture (record_material)"""
    return 2.0 if flags & MATERIAL_DOUBLE else 1.0


def texture_tints(level, kept):
    """by kept texture: its colour, which goes to the corners' light (its
    levels are grey)"""
    tints = {}
    for t in kept:
        mean = level.mean(t)
        grey = sum(mean) / 3
        tints[t] = [c / grey if grey > 0 else 1.0 for c in mean]
    return tints


def texture_tops(level, kept, tints, dimmed):
    """by kept texture: the brightness that its levels hold as white. The
    renderer's goes past 1; it stays in the levels,
    not on the vertices, where the most lit corner would clip (and an orange
    cliff turn yellow)"""
    tops = {}
    for t in kept:
        lit = 0
        for i, (texture, flags, batch, _) in enumerate(level.records):
            if texture == t and is_solid(flags):
                top = brightness(flags)
                lit = max(lit, *(max(c * k for c, k in zip(colour, tints[t])) * dimmed[i] for _, colour, _ in batch))
        tops[t] = min(top, 1 / max(lit, 0.01))
    return tops


def on_screen(level, texture, flags, dim, dims, colour):
    """[(texels, colour)]: what a texture's texels come to at a corner's colour:
    clipped, then under its overlay's mean; or that first (dims: can_dim)"""
    factor, mean = brightness(flags), level.mean(texture)
    grey = sum(mean) / 3
    lit = [c * k / grey if grey > 0 else c for c, k in zip(colour, mean)]
    before, after = (dim, 1.0) if dims else (1.0, dim)
    return [(texels, [min(1.0, c * g * factor * before) * after for c in lit])
            for g, texels in level.greys(texture)]


def mean_colour(texels):
    total = sum(count for count, _ in texels)
    return [sum(count * colour[k] for count, colour in texels) / total for k in range(3)]


def texture_lights(level, kept, dimmed):
    """by kept texture: the brightness that its levels hold as white, and what
    they come to then, the mean of their texels. A corner's colour divides what
    the level looks like there by that (corner_tones), and white is as near as
    it comes to the level's own batches texel by texel"""
    lights = {}
    for t in kept:
        parts, most = [], 0
        for i, (texture, flags, batch, faces) in enumerate(level.records):
            if texture != t or not is_solid(flags):
                continue
            factor = most = brightness(flags)
            dims = can_dim(level, i)
            areas = {}
            for face in faces:
                area = triangle_area(*([c / 64 for c in batch[v][0]] for v in face))
                # (faces of one light are one)
                colour = tuple(round(sum(batch[v][1][k] for v in face) / 3 * 32) / 32 for k in range(3))
                areas[colour] = areas.get(colour, 0) + area
            parts += [(area, on_screen(level, t, flags, dimmed[i], dims, colour)) for colour, area in areas.items()]
        lit = [grey * factor for grey, _ in level.greys(t)]
        total = sum(texels for _, texels in level.greys(t))

        def held(top):
            return sum(min(1.0, l / top) * texels for l, (_, texels) in zip(lit, level.greys(t))) / total

        def error(top):
            mean, off = held(top), 0
            for area, texels in parts:
                shade = [min(1.0, c / mean) for c in mean_colour(texels)]
                for l, (count, colour) in zip(lit, texels):
                    off += area * count * sum((s * min(1.0, l / top) - c) ** 2 for s, c in zip(shade, colour))
            return off
        top = min((most * k / 20 for k in range(8, 21)), key=error)
        lights[t] = top, held(top)
    return lights


def corner_tones(level, i, lights, dimmed):
    """by corner of batch i: its colour in a mesh that looks like the batch does
    on the screen, the grain of its texture left out"""
    texture, flags, batch, _ = level.records[i]
    if texture < 0:
        return [[c * dimmed[i] for c in colour] for _, colour, _ in batch]
    if is_ground(level, texture, flags):
        return [colour for _, colour, _ in batch]
    if is_tiled(flags):
        return [[min(1.0, c * (0.5 + m)) for c, m in zip(colour, level.mean(texture))] for _, colour, _ in batch]
    held = lights[texture][1] if texture in lights else 1.0
    dims, known = can_dim(level, i), {}
    for _, colour, _ in batch:
        if tuple(colour) not in known:
            seen = mean_colour(on_screen(level, texture, flags, dimmed[i], dims, colour))
            known[tuple(colour)] = [min(1.0, c / held) for c in seen]
    return [known[tuple(colour)] for _, colour, _ in batch]


def write_input(level, kept, tints, tops, lights, dimmed, starts, skies, path, settings=MESH):
    """horizon.c's input (little-endian); skies: the triangles that no one flies
    through"""
    points, corners, tones, kinds, structures, owners = [], [], [], [], [], []
    for i, (texture, flags, batch, faces) in enumerate(level.records):
        if not is_solid(flags):
            continue
        kind = GROUND if is_ground(level, texture, flags) else texture if texture in kept else PLAIN
        if texture < 0:
            scale = [1.0] * 3
        elif is_tiled(flags):
            scale = [0.5 + c for c in level.mean(texture)]
        elif kind == PLAIN:
            scale = [c * brightness(flags) for c in level.mean(texture)]
        else:
            scale = [c * tops[texture] for c in tints[texture]]
        tone = corner_tones(level, i, lights, dimmed)
        for face in faces:
            for v in face:
                position, colour, st = batch[v]
                tones += tone[v]
                points += [c / 64 for c in position]
                uv = [0.0, 0.0]
                if kind >= 0:
                    size = level.textures[texture][1:]
                    uv = [c / s for c, s in zip(texel_uv(st), size)]
                corners += uv + [min(1.0, c * s * dimmed[i]) for c, s in zip(colour, scale)]
            kinds.append(kind)
            structures.append(int(kind == PLAIN and not is_tiled(flags)))
            owners.append(i)
    with open(path, "wb") as file:
        file.write(struct.pack("<4s4i7d", b"HZN2", len(kinds), level.batch_count, len(starts), len(skies), *settings))
        for form, values in (("d", points), ("d", corners), ("d", tones), ("i", kinds), ("i", structures), ("i", owners),
                             ("f", [c for start in starts for c in start]),
                             ("d", [c for triangle in skies for point in triangle for c in point])):
            file.write(struct.pack(f"<{len(values)}{form}", *values))
    return kinds


class NoHorizon(Exception):
    """the mesh could not be made, and why: the level goes without a horizon"""


def c_compiler():
    """the C compiler's command, $CC or cc, in words ("ccache gcc"); None without
    one"""
    command = os.environ.get("CC") or "cc"
    # (a path with a space in it, or Windows' backslashes, is one word)
    words = [command] if shutil.which(command) else shlex.split(command)
    found = shutil.which(words[0]) if words else None
    return [found] + words[1:] if found else None


def run_or_leave(command):
    """runs a program that the mesh needs; NoHorizon with the program's own
    message where it fails"""
    try:
        result = run(command, capture_output=True)
    except OSError as error:
        raise NoHorizon(error.strerror or str(error)) from error  # (run's words: which program did not start)
    if result.returncode:
        said = result.stderr.decode("utf-8", "replace").strip()
        raise NoHorizon(f"{command[0]} failed ({result.returncode}): {said or 'it gave no message'}")


def mesh_program(folder):
    """the program that makes the mesh: the one among the ROM builder's tools, or
    compiled here"""
    if os.environ.get("N64_TOOLS") and Path(tool(TOOL)).is_file():
        return tool(TOOL)
    compiler = c_compiler()
    if not compiler:
        raise NoHorizon("it needs a C compiler (cc)")
    # (no fused multiply-add, which some machines have and some not)
    made = Path(folder) / TOOL
    run_or_leave(compiler + ["-O3", "-ffp-contract=off", "-o", str(made), str(SOURCE), "-lm"])
    return str(made)


class Mesh:
    """horizon.c's output (write_mesh)"""

    def __init__(self, file, kinds):
        read = lambda form: struct.unpack("<" + form, file.read(struct.calcsize("<" + form)))
        count, self.cell_count, owners = read("3i")
        self.boxes = [read("6d") for _ in range(self.cell_count)]
        self.triangles = []
        for _ in range(count):
            values, (source, cell) = read("33d"), read("2i")
            # (place, texture's place, the light that joined it to others, its light)
            corners = [(values[k * 3:k * 3 + 3], values[9 + k * 2:11 + k * 2], values[15 + k * 3:18 + k * 3],
                        values[24 + k * 3:27 + k * 3]) for k in range(3)]
            self.triangles.append((kinds[source], cell, corners))
        links = file.read(owners * self.cell_count)
        self.links = [[c for c in range(self.cell_count) if links[o * self.cell_count + c]] for o in range(owners)]


def read_skyline(file):
    """horizon.c's skyline (put_skyline), after its mesh, as the level's file has it"""
    head = struct.unpack("<4i", file.read(16))
    columns, rows = b"", b""
    for _ in range(head[2] * head[3]):
        low, count = struct.unpack("<2i", file.read(8))
        rows += file.read(count * SKY_SECTORS)
        columns += struct.pack(">hH", low if count else 0, len(rows) // SKY_SECTORS)
    return struct.pack(">2h2H", *head) + columns + bytes(a << 4 | b for a, b in zip(rows[0::2], rows[1::2]))


def joined_corners(mesh):
    """by triangle its corners (place, texture's place, light): those of one cell
    and surface at one place, whose light is almost the same, have their mean,
    for one vertex"""
    places = {}
    for i, (kind, cell, corners) in enumerate(mesh.triangles):
        for k, (position, uv, _, light) in enumerate(corners):
            key = (cell, kind) + tuple(round(c * 64) for c in position)
            if kind >= 0:
                key += tuple(round(c * VERTEX_STEPS) for c in uv)
            places.setdefault(key, []).append((sum(light), light, i, k))
    lights = {}
    for corners in places.values():
        groups = []
        for corner in sorted(corners):
            for group in groups:
                if all(max(c[1][k] for c in group + [corner]) - min(c[1][k] for c in group + [corner])
                       <= VERTEX_LIGHT
                       for k in range(3)):
                    group.append(corner)
                    break
            else:
                groups.append([corner])
        for group in groups:
            mean = tuple(sum(c[1][k] for c in group) / len(group) for k in range(3))
            lights.update({(i, k): mean for _, _, i, k in group})
    return [[(position, uv, lights[i, k]) for k, (position, uv, _, _) in enumerate(corners)]
            for i, (_, _, corners) in enumerate(mesh.triangles)]


def batches(mesh):
    """the mesh's triangles in batches: (kind, cell, vertices, faces, the
    triangles' numbers). A batch grows by the triangle that adds the fewest
    vertices"""
    groups, corners = {}, joined_corners(mesh)
    for i, (kind, cell, _) in enumerate(mesh.triangles):
        groups.setdefault((cell, kind), []).append(i)
    out = []
    for (cell, kind), members in sorted(groups.items()):
        keys = {}
        for i in members:
            keys[i] = []
            for position, uv, light in corners[i]:
                key = tuple(round(c * 64) for c in position)
                if kind != GROUND:
                    key += light
                if kind >= 0:
                    key += tuple(round(c * VERTEX_STEPS) for c in uv)
                keys[i].append(key)
        left = set(members)
        while left:
            places, vertices, faces, numbers = {}, [], [], []
            while left:
                best = None
                for i in sorted(left):
                    new = len({key for key in keys[i] if key not in places})
                    if len(places) + new <= MAXIMUM_BATCH_VERTICES and (best is None or new < best[0]):
                        best = (new, i)
                        if not new:
                            break
                if best is None:
                    break
                i = best[1]
                left.discard(i)
                face = []
                for key, corner in zip(keys[i], corners[i]):
                    if key not in places:
                        places[key] = len(places)
                        vertices.append(corner)
                    face.append(places[key])
                if len(set(face)) == 3:
                    faces.append(tuple(face))
                numbers.append(i)
            if faces:
                out.append((kind, cell, vertices, faces, numbers))
    return out


def read_tiles(path):
    """the ground's tiles (terrain_tiles.py): {batch: (width, height, shift s,
    shift t, texels)}, the larger ones (the level for three and four players has
    none)"""
    if not path.is_file():
        return {}
    data = path.read_bytes()
    _, _, count, _, entries, resident, _, big, _ = struct.unpack_from(">4sIHHIIIII", data, 0)
    out = {}
    for i in range(count):
        batch, ss, st, size, big_ss, big_st, big_size, at, big_at = struct.unpack_from(">HBBBBBBII", data, entries + i * 16)
        at += resident
        if big_size:
            ss, st, size, at = big_ss, big_st, big_size, big_at + big
        width, height = 1 << (size >> 4), 1 << (size & 15)
        texels = struct.unpack_from(f">{width * height}H", data, at)
        out[batch] = (width, height, ss, st, [((v >> 11 & 31) / 31, (v >> 6 & 31) / 31, (v >> 1 & 31) / 31) for v in texels])
    return out


def ground_map(level, tiles):
    """the ground from above, the highest where it lies over itself: (its
    colour map, its least x and y, its size)"""
    patches = []
    for i, (texture, flags, batch, faces) in enumerate(level.records):
        if not is_solid(flags) or not is_ground(level, texture, flags):
            continue
        mean = [0.5 + c for c in level.mean(texture)]
        for face in faces:
            corners = []
            for v in face:
                position, colour, st = batch[v]
                corners.append(([c / 64 for c in position], [c * m for c, m in zip(colour, mean)],
                                texel_uv(st)))
            patches.append((tiles.get(i), corners))
    low = [min(c[0][k] for _, p in patches for c in p) - 0.5 for k in range(2)]
    size = [max(c[0][k] for _, p in patches for c in p) + 0.5 - low[k] for k in range(2)]
    side = GROUND_SIDE * GROUND_SAMPLES
    heights = [-math.inf] * (side * side)
    colours = [None] * (side * side)
    for tile, corners in patches:
        (ax, ay), (bx, by), (cx, cy) = [[(c[0][k] - low[k]) / size[k] * side - 0.5 for k in range(2)] for c in corners]
        area = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
        if abs(area) < 1e-9:
            continue
        for y in range(max(0, math.ceil(min(ay, by, cy))), min(side - 1, math.floor(max(ay, by, cy))) + 1):
            for x in range(max(0, math.ceil(min(ax, bx, cx))), min(side - 1, math.floor(max(ax, bx, cx))) + 1):
                b = ((x - ax) * (cy - ay) - (cx - ax) * (y - ay)) / area
                c = ((bx - ax) * (y - ay) - (x - ax) * (by - ay)) / area
                a = 1 - b - c
                if min(a, b, c) < -1e-9:
                    continue
                height = a * corners[0][0][2] + b * corners[1][0][2] + c * corners[2][0][2]
                if height <= heights[y * side + x]:
                    continue
                heights[y * side + x] = height
                if tile:
                    width, tall, ss, st, texels = tile
                    s, t = (a * corners[0][2][k] + b * corners[1][2][k] + c * corners[2][2][k] for k in range(2))
                    colours[y * side + x] = texels[
                        math.floor(t / (1 << st) + 0.5) % tall * width + math.floor(s / (1 << ss) + 0.5) % width]
                else:
                    colours[y * side + x] = [a * corners[0][1][k] + b * corners[1][1][k] + c * corners[2][1][k]
                                             for k in range(3)]
    texels = []
    for y in range(GROUND_SIDE):
        for x in range(GROUND_SIDE):
            under = [colours[(y * GROUND_SAMPLES + j) * side + x * GROUND_SAMPLES + i]
                     for j in range(GROUND_SAMPLES) for i in range(GROUND_SAMPLES)]
            under = [c for c in under if c]
            texels.append([sum(c[k] for c in under) / len(under) for k in range(3)] if under else None)
    if not any(texels):
        raise ValueError("no ground")
    colour = lambda texel: tuple(round(min(1.0, max(0.0, c)) * 255) for c in texel)
    # (the palette of what is ground)
    shown = [colour(t) for t in texels if t]
    palette = Image.new("RGB", (len(shown), 1))
    palette.putdata(shown)
    palette = palette.quantize(GROUND_COLOURS, method=Image.MEDIANCUT, kmeans=4, dither=Image.NONE)
    # (past the ground: its neighbours')
    while any(t is None for t in texels):
        filled = list(texels)
        for i, texel in enumerate(texels):
            if texel is None:
                x, y = i % GROUND_SIDE, i // GROUND_SIDE
                near = [texels[j * GROUND_SIDE + k] for k, j in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1))
                        if 0 <= k < GROUND_SIDE and 0 <= j < GROUND_SIDE and texels[j * GROUND_SIDE + k]]
                if near:
                    filled[i] = [sum(c[k] for c in near) / len(near) for k in range(3)]
        texels = filled
    image = Image.new("RGB", (GROUND_SIDE, GROUND_SIDE))
    image.putdata([colour(t) for t in texels])
    return image.quantize(palette=palette, dither=Image.NONE), low, size


def texture_levels(level, texture, top):
    """a kept texture's levels from half its size down: [(width, height, I8
    texels)], as the renderer draws it (brightness), white at top"""
    flags = next(f for t, f, _, _ in level.records if t == texture and is_solid(f))
    width, height, texels = level.image(texture)
    grey = [min(1.0, sum(t[:3]) / 3 * brightness(flags) / top) for t in texels]
    out = []
    for _ in range(TEXTURE_LEVELS):
        if min(width, height) < 4:
            break
        grey = [(grey[y * width + x] + grey[y * width + x + 1] + grey[(y + 1) * width + x] + grey[(y + 1) * width + x + 1]) / 4
                for y in range(0, height, 2) for x in range(0, width, 2)]
        width, height = width // 2, height // 2
        rows = [bytes(round(min(1.0, g) * 255) for g in grey[y * width:(y + 1) * width]) for y in range(height)]
        # (a row fills a word of the N64's texture memory)
        out.append((width, height, b"".join(row * max(1, 8 // width) for row in rows)))
    return out


def limit(value):
    return max(-32768, min(32767, int(round(value))))


def cell_words(rows):
    """the words of rows that are not 0 (the file's rows)"""
    first, words, places = [0], b"", b""
    for row in rows:
        for i in range(0, len(row), 4):
            if any(row[i:i + 4]):
                words += row[i:i + 4]
                places += bytes([i // 4])
        first.append(len(places))
    first += [0] * (len(first) % 2)
    return struct.pack(f">{len(first)}H", *first) + words + places


def pack_box(positions):
    return struct.pack(">6h", *(limit(math.floor(min(p[k] for p in positions) * 64)) for k in range(3)),
                       *(limit(math.ceil(max(p[k] for p in positions) * 64)) for k in range(3)))


def pack_batches(mesh, kept, levels, low, size):
    """the mesh's batches and cells as the file has them: (batch count, cells,
    records, vertices, strips)"""
    cells, records, vertex_data, strips = bytearray(), bytearray(), bytearray(), bytearray()
    made = batches(mesh)
    for kind, _, vertices, faces, _ in made:
        surface = 0 if kind == GROUND else 1 if kind == PLAIN else 2 + kept.index(kind)
        records += struct.pack(">HHBBBx", len(vertex_data) // 32, len(strips) // 8, len(vertices), surface,
                               min(255, len(faces)))
        if kind >= 0:
            # (about 0, whole repeats off)
            middle = [round((min(v[1][k] for v in vertices) + max(v[1][k] for v in vertices)) / 2) for k in range(2)]
        packed = []
        for position, uv, colour in vertices:
            st = [0, 0]
            if kind == GROUND:
                st = [((position[k] - low[k]) / size[k] * GROUND_SIDE - 0.5) * (32 << GROUND_SHIFT) for k in range(2)]
                colour = [1.0] * 3
            elif kind >= 0:
                st = [(uv[k] - middle[k]) * levels[kind][0][k] * 32 for k in range(2)]
            shade = [round(min(1.0, max(0.0, c)) * 255) for c in colour]
            packed.append(([limit(c * 64) for c in position], bytes(shade) + b"\xff", [limit(c) for c in st]))
        packed += packed[-1:] * (len(packed) % 2)
        for a, b in zip(packed[0::2], packed[1::2]):
            vertex_data += struct.pack(">3hH3hH", *a[0], 0, *b[0], 0) + a[1] + b[1] + struct.pack(">4h", *a[2], *b[2])
        strips += strip_chunks(faces)
    for c, box in enumerate(mesh.boxes):
        own = [i for i, batch in enumerate(made) if batch[1] == c]
        # (the cell's whole place, with what is left out of the mesh: it is
        # near when that is)
        points = [box[:3], box[3:]] + [v[0] for i in own for v in made[i][2]]
        cells += pack_box(points) + struct.pack(">HH", own[0] if own else 0, len(own))
    return len(made), cells, records, vertex_data, strips


def pack_rows(level, mesh):
    """the rows of bits by batch of the level, and the cells' words"""
    row_size = (level.batch_count + 31) // 32 * 4
    cells = [bytearray(row_size) for _ in range(mesh.cell_count)]
    rows = [bytearray(row_size) for _ in range(ROWS)]
    for i in range(level.batch_count):
        # (an overlay lies on the batch before it)
        overlay = i > 0 and level.records[i][1] & MATERIAL_OVERLAY
        own = [cells[c] for c in mesh.links[i - 1 if overlay else i]] or [rows[ROW_ALONE]]
        if can_dim(level, i):
            own.append(rows[ROW_UNDER])
        elif overlay and can_dim(level, i - 1):
            own.append(rows[ROW_OVER])
        for row in own:
            row[i // 8] |= 0x80 >> i % 8
    return b"".join(rows) + cell_words(cells)


def pack_pictures(picture, kept, levels, at):
    """the ground's texels and palette and the textures' levels, which begin at
    a place in the file, and the textures' records"""
    palette = picture.getpalette()[:GROUND_COLOURS * 3]
    palette += [0] * (GROUND_COLOURS * 3 - len(palette))
    indices = picture.tobytes()
    pictures = bytearray(a << 4 | b for a, b in zip(indices[0::2], indices[1::2]))
    for i in range(0, GROUND_COLOURS * 3, 3):
        r, g, b = (round(c * 31 / 255) for c in palette[i:i + 3])
        pictures += struct.pack(">H", r << 11 | g << 6 | b << 1 | 1)
    textures = bytearray()
    for t in kept:
        width, height, _ = levels[t][0]
        pictures += b"\0" * (-len(pictures) % 16)
        textures += struct.pack(">HHHHI", width, height, len(levels[t]), 0, at + len(pictures))
        for _, _, texels in levels[t]:
            pictures += texels + b"\0" * (-len(texels) % 8)
    return pictures, textures


def cell_lists(data):
    """where the batches that lie in each cell begin, after the rows"""
    return struct.unpack_from(">I", data, 28)[0] + ROWS * ((struct.unpack_from(">H", data, 6)[0] + 31) // 32) * 4


def mesh_cells(data):
    """by cell of a level's file its box and the mesh's triangles there, 1/64 unit"""
    cell_count, = struct.unpack_from(">H", data, 12)
    cells, batches, _, _, vertices, strips = struct.unpack_from(">6I", data, 20)
    for c in range(cell_count):
        *box, batch, count = struct.unpack_from(">6h2H", data, cells + 16 * c)
        faces = []
        for i in range(batch, batch + count):
            pair, strip, vertex_count = struct.unpack_from(">HHB", data, batches + 8 * i)
            points = [struct.unpack_from(">3h", data, vertices + (pair + v // 2) * 32 + v % 2 * 8) for v in range(vertex_count)]
            faces += [[points[v] for v in face] for face in strip_triangles(data, strips + strip * 8)]
        yield box, [face for face in faces if len(set(face)) == 3]


def mesh_check(data):
    """a number of where a file's mesh is, by cell, and which batches of the level it
    stands for (level_sight.py proves these hidden). Not of its light, nor of what
    follows from it: the batches, the strips and the rows of what is dimmed. Light
    comes from pictures, which another computer may make a little different"""
    check = zlib.crc32(data[cell_lists(data):struct.unpack_from(">I", data, 32)[0]])
    for box, faces in mesh_cells(data):
        turned = sorted(min(face[k:] + face[:k] for k in range(3)) for face in faces)
        check = zlib.crc32(struct.pack(f">6hI{len(turned) * 9}h", *box, len(turned), *(v for face in turned for p in face for v in p)), check)
    return check


def sight_targets(data, level):
    """(mesh_check, by cell its box and its triangles, 1/64 unit) of a level's file,
    for level_sight.py. What shows a cell is in these triangles: the mesh's own, and
    those parts of the level that a far view draws the cell for, as the mesh lies now
    over them and now under"""
    _, version, batch_count, _, cell_count = struct.unpack_from(">4sHHIH", data)
    if version != VERSION or batch_count != level.batch_count:
        raise ValueError("these far hills were made with another converter")
    lists = cell_lists(data)
    first = struct.unpack_from(f">{cell_count + 1}H", data, lists)
    words = lists + (cell_count + 2 & ~1) * 2
    places = words + 4 * first[-1]
    drawn = [faces + [face[::-1] for face in faces] if flags & MATERIAL_TWO_SIDED else faces for flags, _, faces in level.triangles()]
    targets = []
    for c, (box, faces) in enumerate(mesh_cells(data)):
        for w in range(first[c], first[c + 1]):
            bits, = struct.unpack_from(">I", data, words + 4 * w)
            for k in range(32):
                if bits >> 31 - k & 1:
                    faces += [face for face in drawn[data[places + w] * 32 + k] if all(
                        min(p[a] for p in face) <= box[3 + a] and max(p[a] for p in face) >= box[a] for a in range(3))]
        if faces:
            box = [end(point[k] for face in faces for point in face) for end in (min, max) for k in range(3)]
        targets.append((box, faces))
    return struct.unpack_from(">I", data, 60)[0], targets


def write(level, mesh, skyline, kept, lights, tiles, path, pixels=0):
    """the file; returns what is in it. pixels: TWO_VIEWS_PIXELS"""
    if mesh.cell_count > MAXIMUM_CELLS:
        raise ValueError("a level too large for a horizon")
    picture, low, size = ground_map(level, tiles)
    levels = {t: texture_levels(level, t, lights[t][0]) for t in kept}
    count, cells, records, vertex_data, strips = pack_batches(mesh, kept, levels, low, size)
    dims = bytes(min(255, round(level.mean(texture)[0] * 255)) if flags & MATERIAL_OVERLAY and texture >= 0 else 255
                 for texture, flags in level.materials)
    rows = pack_rows(level, mesh)
    blocks = [cells, records, rows, b"\0" * 12 * len(kept), vertex_data, strips, dims]
    # (each on 16 bytes: the N64 reads the vertices and the pictures past its
    # data cache)
    offsets, at = [], HEADER_SIZE
    for block in blocks:
        offsets.append(at)
        at = (at + len(block) + 15) & ~15
    pictures, blocks[3] = pack_pictures(picture, kept, levels, at)
    last = (at + len(pictures) + 15) & ~15
    out = bytearray(struct.pack(">4sHHI4H9IHxxI", b"H64H", VERSION, level.batch_count, level.check(), mesh.cell_count, count,
                                len(kept), GROUND_SHIFT, *offsets, at, last, pixels, 0))
    for offset, block in zip(offsets + [at, last], blocks + [pictures, skyline]):
        out += b"\0" * (offset - len(out)) + block
    out += b"\0" * (-len(out) % 16)
    check = mesh_check(out)
    struct.pack_into(">I", out, 60, check)
    path.write_bytes(out)
    return {"cells": mesh.cell_count, "batches": count, "triangles": len(mesh.triangles), "textures": len(kept),
            "skyline": len(skyline), "bytes": len(out), "mesh": check}


def start_places(xmap, definitions):
    """where players start"""
    offset = next(o for o, f in definitions.fields("Scenario") if "player starting locations" in f.name)
    count, address = struct.unpack("<iI", xmap.read(xmap.scenario.address + offset, 8))
    size = definitions.size("ScenarioPlayerStartingLocation")
    return [struct.unpack("<3f", xmap.read(address + i * size, 12)) for i in range(count)]


def sky_triangles(xmap):
    """the collision surfaces of the sky, which stop who flies"""
    from .collision import CollisionBSP
    tag, _, _ = xmap.load_bsp(0)
    solid = CollisionBSP.read(xmap, struct.unpack("<iI", xmap.read(tag.address + 0xB0, 8))[1])
    triangles = []
    for i, surface in enumerate(solid.surfaces):
        if surface[2] & SURFACE_TWO_SIDED or surface[4] > SKY_MATERIAL:
            continue
        points = [solid.vertices[v][:3] for v in solid.surface_polygon(i)]
        triangles += [(points[0], points[k], points[k + 1]) for k in range(1, len(points) - 1)]
    return triangles


def make(xmap, definitions, filesystem, name):
    """levels/<name>.hzn for the converted level levels/<name>.lvl; returns what
    is in it. NoHorizon where the mesh cannot be made: then there is no file, an
    older one neither"""
    folder = Path(filesystem) / "levels"
    target = folder / f"{name}.hzn"
    target.unlink(missing_ok=True)
    level = Surfaces((folder / f"{name}.lvl").read_bytes(), filesystem)
    kept, dimmed = kept_textures(level), overlay_means(level)
    tints = texture_tints(level, kept)
    tops, lights = texture_tops(level, kept, tints, dimmed), texture_lights(level, kept, dimmed)
    with tempfile.TemporaryDirectory() as work:
        program, source, made = mesh_program(work), Path(work) / "level", Path(work) / "mesh"
        settings = MESH._replace(piece_error=ROUGHER.get(name.removesuffix("-low"), MESH.piece_error))
        kinds = write_input(level, kept, tints, tops, lights, dimmed, start_places(xmap, definitions),
                            sky_triangles(xmap), source, settings)
        run_or_leave([program, str(source), str(made)])
        with open(made, "rb") as file:
            mesh, skyline = Mesh(file, kinds), read_skyline(file)
        whole = Path(work) / target.name
        stats = write(level, mesh, skyline, kept, lights, read_tiles(folder / f"{name}.tiles"), whole,
                      TWO_VIEWS_PIXELS.get(name.removesuffix("-low"), 0))
        # (level 1, as the maps: the only one the game starts a decompressor for)
        run([tool("mkasset"), "-c", "1", "-o", folder.as_posix(), whole.as_posix()], check=True, capture_output=True)
    stats["on the cartridge"] = target.stat().st_size
    return stats
