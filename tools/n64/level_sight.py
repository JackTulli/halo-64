"""A level's sight table: which of its batches can be seen from where, so
that the game (load_level_sight, port/n64/src/n64_render.c) leaves out those
that the level itself hides.

    python -m tools.n64.level_sight make <map file> <file tree> <tables>
        [--rows N] [--low-rows N] [--threads N] [--fine] [--keep <folder>]

makes <tables>/<map>.vis and <map>-low.vis for the converted levels
<file tree>/levels/<map>.lvl and <map>-low.lvl. Needs a C compiler: the work
is level_sight/sight_table.c's, which proves each batch that a table leaves
out hidden: some minutes a small level, half an hour and more a large one. A
table holds only for the level that it was made from: a check of what the level's
file has of the proof (Level.check) is in it, and the game takes no other. So the
tables are made once for a version of the converter, and

    python -m tools.n64.convert ... --sight-tables <tables>

only puts those that fit into the file tree (install; without the option it
takes them from the repository's sight_tables). A level without a table is
drawn as before.

A row has a bit a batch and the cells of a level share --rows of them, the
most alike joined: fewer rows are fewer bytes and more batches drawn, never a
batch missing. --fine makes the cells of FINE_CELL and proves with solids of
half the size: twice the bytes, a few times the work. It is for a level of
small rooms with doorways, where a cell reaches into the next room; on an open
one it leaves out hardly more.

    python -m tools.n64.level_sight objects <map file> <file tree> <tables>
        [--low] [--still] [--threads N] [--keep <folder>]

adds to the map's table what the level hides of the objects on it
(object_hidden there): a bit for the box about each piece of its scenery and
about each place where a weapon or other item lies until it is taken; and one
for each GROUND x GROUND units of its ground with the air over it, for what
moves (not with --still). And, where the file tree has the level's far hills
(level_horizon.py), a bit for each cell of them: such a cell stands for many
batches, of which often one is seen where nothing of the cell itself is. The same
tool proves all these hidden, as if they were batches of the level that hide
nothing themselves. Far hills that another converter made are drawn as if they
had no bit.

    python -m tools.n64.level_sight refine <map file> <file tree> <tables> <minutes>
        [--least <cost>] [--rows N] [--low] [--threads N] [--keep <folder>]

makes the map's table hide more, for so many minutes: what a cell draws though
no ray sees it is tried again with smaller parts, the cells first where that
costs a player the most. The objects' part stays as it is. A cell that hides
more needs a row of its own; when there are more than --rows, the most alike
are joined again, those first where people's eyes hardly get, and such a cell
can draw more than before: up to a fifth more than in the table that the run
began with, as long as that leaves few enough rows (the tool says so if not).
It writes over its table: keep a copy of `make`'s one, and go on another time
from that with the same --keep, else a fifth can come to each fifth. It ends
sooner when the last 20 cells gained less than <cost> on average (300: a batch
costs its triangles and 11), or on Ctrl-C. With --keep the next run goes on
from there: only what this tool proved is kept, not what the table had.

    python -m tools.n64.level_sight carry <old file tree> <file tree> <tables> <new tables>

takes the tables of the old tree's levels over to the levels of the new one, in
seconds, where a converter only cut a level's triangles into other batches: a
new batch is left out of a cell if each of its triangles is hidden there. Two
rules say which are: a batch that is unchanged as a whole keeps its own bits;
for any other, a triangle that several old batches have (an overlay's, a twin)
is hidden only where all of these are. No proof is made, so a level whose
triangles moved, or hide what they did not or the other way about, needs `make`
again, and says so. The objects' part goes with the rows: the level hides them,
and that is the same.

A large open level takes hours. With --keep each finished cell goes to a file
in <folder> (a few MB a level at most), and the same command goes on from there
after a stop, with `make` and `objects` to the same table byte for byte. Cells
of another level, tool or setting are not taken. The files stay until somebody
removes the folder. With or without it, while it proves the cells, the tool
says how many are done, at most every 30 seconds."""

import argparse
import hashlib
import itertools
import math
import os
import shutil
import signal
import struct
import subprocess
import tempfile
from pathlib import Path

from .level import (MATERIAL_ALPHA_TEST, MATERIAL_BLEND, MATERIAL_FALLS, MATERIAL_OVERLAY, MATERIAL_TRANSPARENT,
                    MATERIAL_TWO_SIDED, MATERIAL_WATER, is_mist)

# the cells (world units: sideways, up)
CELL = (8, 2)
SMALL_CELL = (4, 2)
# a level smaller than this sideways has the small ones
SMALL_LEVEL = 50
FINE_CELL, FINE_VOXEL = (2, 2), 0.125
LAID_OUT = 6
FLAG_TWO_SIDED = 1
# a square of ground (world units); its air: from GROUND_LOW under its lowest
# floor to GROUND_AIR over its highest, of the floors up to GROUND_FLOORS over
# the lowest; a floor is no steeper than this (its normal's height)
GROUND = 12
GROUND_LOW, GROUND_AIR, GROUND_FLOORS, GROUND_LEVEL = 0.3, 1.4, 5, 0.55
NO_GROUND = 0xFFFF
# a piece's box is this much wider (more than n64_render.c's HIDDEN_MARGIN)
PIECE_MARGIN = 0.07
# an item's place: how far it may slide and sink in as it comes to rest, and how
# far under its place its floor is looked for
ITEM_SLIDE, ITEM_SINK, ITEM_DROP = 0.15, 0.1, 4.0
# an entry of a scenario's palette of objects
PALETTE_ENTRY = 48
# a table's pieces at most (n64_render.c object_hidden: a byte an object)
MOST_PIECES = 252
MODEL_SCALE = 1024
SKY = -1
# what the proof reads of a material's flags: what is no cover (sight_table.c
# FLAGS_NOT_COVER), and what has no back
NOT_COVER = (MATERIAL_ALPHA_TEST | MATERIAL_TRANSPARENT | MATERIAL_OVERLAY | MATERIAL_WATER | MATERIAL_BLEND |
             MATERIAL_FALLS)
PROOF_FLAGS = NOT_COVER | MATERIAL_TWO_SIDED
# a packed row is made from at most so many others, one from the next
PACKED_STEPS = 8


def strip_triangles(data, at):
    """a batch's triangles from its strips (level.py strip_chunks): (a, b, c)
    vertex numbers"""
    faces, more = [], 1
    while more:
        length, more = struct.unpack_from(">HH", data, at)
        strip = []
        for index in struct.unpack_from(f">{length}H", data, at + 8):
            if index & 0x8000:
                strip = []
            strip.append(index & 0x7FFF)
            if len(strip) >= 3:
                a, b, c = strip[-3:]
                if a != b and b != c and a != c:
                    faces.append((a, b, c) if len(strip) % 2 else (b, a, c))
        at += 8 + ((length * 2 + 7) & ~7)
    return faces


def cover_flags(flags):
    """a material's flags for the proof (sight_table.c FLAGS_NOT_COVER). A
    pit's mist, drawn without depth, hides nothing, though untextured and
    opaque. What a ground mist lies on (level_mist.py MATERIAL_MISTY: the falls'
    flag without the water's) is as opaque as any floor or wall"""
    if is_mist(flags):
        return flags | MATERIAL_TRANSPARENT
    return flags if flags & MATERIAL_WATER else flags & ~MATERIAL_FALLS


class Level:
    """a converted level's batches (level.py LevelBuilder.write): their
    records, materials' flags and triangles in 1/64 unit"""

    def __init__(self, data):
        if data[:4] != b"H64L":
            raise ValueError("not a converted level")
        self.data = data
        self.version = struct.unpack_from(">I", data, 4)[0]
        self.batch_count = struct.unpack_from(">H", data, 18)[0]
        self.batches = struct.unpack_from(">I", data, 32)[0]

    def check(self):
        """of what a table is proven from (n64_render.c level_check): the
        batches, each material's flags, where the vertices are and the strips. The
        rest of a vertex, its light and its place in the texture, hides nothing"""
        material_count, = struct.unpack_from(">H", self.data, 14)
        materials, = struct.unpack_from(">I", self.data, 24)
        vertices, vertices_size, indices, indices_size = struct.unpack_from(">4I", self.data, 36)
        places = struct.iter_unpack(">IHxxIHxx16x", self.data[vertices:vertices + vertices_size // 32 * 32])
        check = 2166136261
        for word in itertools.chain(struct.unpack_from(f">{self.batch_count * 6}I", self.data, self.batches),
                                    struct.unpack_from(">" + "xxH" * material_count, self.data, materials),
                                    itertools.chain.from_iterable(places),
                                    struct.unpack_from(f">{indices_size // 4}I", self.data, indices)):
            check = ((check ^ word) * 16777619) & 0xFFFFFFFF
            check ^= check >> 15
        return check

    def strip_triangles(self, at):
        return strip_triangles(self.data, at)

    def triangles(self):
        """by batch: (its material's flags (cover_flags), its box, its triangles)"""
        materials, = struct.unpack_from(">I", self.data, 20 + 4)
        vertices, _, indices = struct.unpack_from(">3I", self.data, 36)
        for i in range(self.batch_count):
            material, count, _, vertex_offset, index_offset, *box = struct.unpack_from(
                ">HBBII6h", self.data, self.batches + i * 24)
            flags = struct.unpack_from(">H", self.data, materials + material * 4 + 2)[0]
            # (vertices in pairs of 32 bytes: x y z of one at 0, the other's at 8)
            pairs = vertices + vertex_offset * 32
            points = [struct.unpack_from(">3h", self.data, pairs + v // 2 * 32 + v % 2 * 8) for v in range(count)]
            faces = self.strip_triangles(indices + index_offset)
            yield cover_flags(flags), box, [[points[v] for v in face] for face in faces]


def start_places(xmap, definitions):
    offset = next(o for o, f in definitions.fields("Scenario") if "player starting locations" in f.name)
    count, address = struct.unpack("<iI", xmap.read(xmap.scenario.address + offset, 8))
    size = definitions.size("ScenarioPlayerStartingLocation")
    return [struct.unpack("<3f", xmap.read(address + i * size, 12)) for i in range(count)]


def read_solid(xmap):
    from .collision import CollisionBSP
    tag, _, _ = xmap.load_bsp(0)
    return CollisionBSP.read(xmap, struct.unpack("<iI", xmap.read(tag.address + 0xB0, 8))[1])


def solid_surfaces(bsp):
    """(triangle, plane * 2 + side, sky) of the solid's surfaces; not the
    two-sided ones, which stand in the air"""
    surfaces = []
    for i, surface in enumerate(bsp.surfaces):
        if surface[2] & FLAG_TWO_SIDED:
            continue
        points = [bsp.vertices[v][:3] for v in bsp.surface_polygon(i)]
        plane = (surface[0] & 0x7FFFFFFF) * 2 + (surface[0] < 0 or surface[0] > 0x7FFFFFFF)
        surfaces += [((points[0], points[k], points[k + 1]), plane, surface[4] <= SKY) for k in range(1, len(points) - 1)]
    # (the sky's last)
    return sorted(surfaces, key=lambda s: s[2])


def write_input(xmap, definitions, level, path):
    """sight_table.c read_input's file (little-endian)"""
    bsp = read_solid(xmap)
    signed = lambda value: value - (1 << 32) if value >= 1 << 31 else value
    nodes = [(plane, signed(back), signed(front)) for plane, back, front in bsp.nodes]
    surfaces, starts = solid_surfaces(bsp), start_places(xmap, definitions)
    triangles, owners, flags, boxes = [], [], [], []
    for i, (batch_flags, box, faces) in enumerate(level.triangles()):
        flags.append(batch_flags)
        boxes += box
        owners += [i] * len(faces)
        triangles += [value / 64 for face in faces for point in face for value in point]
    points = [value for triangle, _, _ in surfaces for point in triangle for value in point]
    with open(path, "wb") as file:
        file.write(struct.pack("<4sI8i", b"SGT1", level.check(), len(owners), len(flags), len(nodes), len(bsp.planes),
                               len(bsp.leaves), len(starts), len(surfaces), sum(s[2] for s in surfaces)))
        for form, values in (("f", triangles), ("H", owners), ("H", flags), ("h", boxes),
                             ("i", [v for node in nodes for v in node]), ("f", [v for p in bsp.planes for v in p[:4]]),
                             ("f", [v for start in starts for v in start]), ("f", points),
                             ("i", [s[1] for s in surfaces])):
            file.write(struct.pack(f"<{len(values)}{form}", *values))
    width = min(max(points[k::3]) - min(points[k::3]) for k in (0, 1))
    return SMALL_CELL if width < SMALL_LEVEL else CELL


TOOL = Path(__file__).parent / "level_sight" / "sight_table.c"
TOOL_FLAGS = ("-O3", "-ffp-contract=off")


def build_tool(folder, *options):
    """the tool, made in the folder from a copy of its text; beside it, in
    sight_table.key, what it was made from and with (run_tool): the text may
    change while the tool works"""
    compiler, made = os.environ.get("CC", "cc"), Path(folder) / "sight_table"
    source, text = made.with_suffix(".c"), TOOL.read_bytes()
    source.write_bytes(text)
    subprocess.run([compiler, *TOOL_FLAGS, *options, "-o", str(made), str(source), "-lm", "-lpthread"], check=True)
    version = subprocess.run([compiler, "--version"], check=True, capture_output=True).stdout
    made.with_suffix(".key").write_bytes(repr((compiler, TOOL_FLAGS, options, version)).encode() + text)
    return made


def run_tool(program, source, made, cell, rows, threads, *more, keep=None, name=None, options=()):
    """build_tool's program on the file source; with keep its finished cells go
    to <keep>/<name>-<key>.cells, and it goes on from those that are there. The
    key is all that a cell's row depends on, so not the rows' number nor the
    threads' nor the options (--from, --refine); it is in the file's name so
    that no two levels, tools or settings write into one file"""
    command = [str(program), *map(str, options)]
    if keep:
        Path(keep).mkdir(parents=True, exist_ok=True)
        key = hashlib.sha256(repr((*cell, *more)).encode())
        for path in (Path(program).with_suffix(".key"), Path(source)):
            key.update(hashlib.sha256(path.read_bytes()).digest())
        key = key.hexdigest()
        command += ["--keep", str(Path(keep) / f"{name}-{key[:16]}.cells"), key]
    subprocess.run([*command, *map(str, (source, made, *cell, rows, threads, *more))], check=True)


def make(map_path, filesystem, tables, rows=255, low_rows=255, threads=3, fine=False, keep=None):
    from .convert import open_map
    from .tagdefs import TagDefinitions
    xmap, definitions = open_map(map_path), TagDefinitions()
    tables = Path(tables)
    tables.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as work:
        program = build_tool(work, *([f"-DVOXEL={FINE_VOXEL}f"] if fine else []))
        for suffix, limit in (("", rows), ("-low", low_rows)):
            name = f"{xmap.name}{suffix}"
            level = Level((Path(filesystem) / "levels" / f"{name}.lvl").read_bytes())
            if level.version >= LAID_OUT:
                print(f"{name}: streamed from the cartridge, no sight table")
                continue
            if not limit:
                continue
            cell = write_input(xmap, definitions, level, Path(work) / "level")
            cell = FINE_CELL if fine else cell
            made = Path(work) / f"{name}.vis"
            print(f"{name}: ", end="", flush=True)
            run_tool(program, Path(work) / "level", made, cell, limit, threads, keep=keep, name=name)
            shutil.move(made, tables / made.name)


def fits(table, level):
    """a table's file made from this level"""
    return (len(table) > 48 and table[:4] == b"H64V" and struct.unpack_from(">H", table, 4)[0] in (1, 2) and
            struct.unpack_from(">HI", table, 6) == (level.batch_count, level.check()))


def packed_rows(rows):
    """rows of one length as the game keeps them in memory (n64_render.c
    sight_unpack): the place of each (16 bits, from the start of these), then
    for each how many rows back the one is that it is made from (0: from zeros),
    a bit a byte that differs from that one's, and those bytes, exclusive or.
    Each is made from the row that leaves the fewest bytes, over at most
    PACKED_STEPS rows"""
    places, out, steps = [], bytearray(), []
    for i, row in enumerate(rows):
        others = [(0, bytes(len(row)), 0)] + [(i - j, rows[j], steps[j] + 1) for j in range(max(0, i - 255), i)
                                              if steps[j] < PACKED_STEPS]
        back, other, step = min(others, key=lambda o: (sum(a != b for a, b in zip(row, o[1])), o[2]))
        differs = [a != b for a, b in zip(row, other)] + [False] * (-len(row) % 8)
        places.append(len(rows) * 2 + len(out))
        steps.append(step)
        out.append(back)
        out += bytes(sum(d << 7 - k for k, d in enumerate(differs[j:j + 8])) for j in range(0, len(differs), 8))
        out += bytes(a ^ b for a, b in zip(row, other) if a != b)
    if len(rows) * 2 + len(out) > 0xFFFF:
        raise ValueError("a sight table too large to be packed")
    return struct.pack(f">{len(places)}H", *places) + out


def cropped(table):
    """a table with the objects' part (version 2) without the edges of its grid
    where no cell has a row: people get to a small part of some levels' box, and
    an eye out of the grid has no row either (n64_render.c level_sight_row). Not
    for the raw table: `objects` proves for the whole grid and refuses another
    ("the table has other cells")"""
    cells, (rows, row_bytes) = struct.unpack_from(">3H", table, 36), struct.unpack_from(">2H", table, 42)
    total, part = cells[0] * cells[1] * cells[2], (table_end(table) + 3) & ~3
    words, pieces, squares = (total + 31) // 32, struct.unpack_from(">H", table, part)[0], table[part + 20] * table[part + 21]
    boxes = part + 28 + 4 * words
    before = boxes + 12 * pieces + 6 * squares
    with_row = struct.unpack_from(f">{words}I", table, part + 28)

    def place(cell):
        return cell // cells[2] // cells[1], cell // cells[2] % cells[1], cell % cells[2]

    used = [place(i) for i in range(total) if table[48 + i] or with_row[i // 32] >> 31 - i % 32 & 1]
    if not used:
        return table
    low = [min(cell[k] for cell in used) for k in range(3)]
    count = [max(cell[k] for cell in used) + 1 - low[k] for k in range(3)]
    kept = [(x * cells[1] + y) * cells[2] + z for x in range(low[0], low[0] + count[0])
            for y in range(low[1], low[1] + count[1]) for z in range(low[2], low[2] + count[2])]
    words, befores, found = [0] * ((len(kept) + 31) // 32), [], 0
    for i, cell in enumerate(kept):
        if not i % 32:
            befores.append(found)
        if with_row[cell // 32] >> 31 - cell % 32 & 1:
            words[i // 32] |= 1 << 31 - i % 32
            found += 1
    origin, per_unit = struct.unpack_from(">3f", table, 12), struct.unpack_from(">3f", table, 24)
    out = table[:12] + struct.pack(">3f", *(origin[k] + low[k] / per_unit[k] for k in range(3))) + table[24:36]
    out += struct.pack(">3H", *count) + table[42:48] + bytes(table[48 + cell] for cell in kept)
    out += table[48 + total:48 + total + rows * row_bytes]
    return out + bytes(-len(out) % 4) + table[part:part + 28] + struct.pack(f">{len(words)}I", *words) + \
        table[boxes:before] + struct.pack(f">{len(befores)}H", *befores) + table[before + 2 * len(with_row):]


def packed(table):
    """a table with the objects' part (version 2) with its rows packed (version
    3), half the bytes in memory, and its grid cropped; any other as it is"""
    if struct.unpack_from(">H", table, 4)[0] != 2:
        return table
    table = cropped(table)
    cells, (rows, row_bytes) = struct.unpack_from(">3H", table, 36), struct.unpack_from(">2H", table, 42)
    first, part = 48 + cells[0] * cells[1] * cells[2], (table_end(table) + 3) & ~3
    made = packed_rows([table[first + i * row_bytes:first + (i + 1) * row_bytes] for i in range(rows)])
    _, _, object_rows, object_bytes = struct.unpack_from(">4H", table, part)
    last = len(table) - object_rows * object_bytes
    out = table[:4] + struct.pack(">H", 3) + table[6:46] + struct.pack(">H", len(made)) + table[48:first]
    out += bytes(len(out) % 2) + made
    out += bytes(-len(out) % 4) + table[part:last]
    return out + packed_rows([table[i:i + object_bytes] for i in range(last, len(table), object_bytes)])


def install(filesystem, name, tables):
    """the tables of a level that fit it into the file tree, packed and
    compressed; any other one there is removed"""
    from .toolpaths import run, tool
    size = 0
    for level_name in (name, f"{name}-low"):
        level = Path(filesystem) / "levels" / f"{level_name}.lvl"
        target, source = level.with_suffix(".vis"), Path(tables or "") / f"{level_name}.vis"
        target.unlink(missing_ok=True)
        if not tables or not source.is_file() or not level.is_file():
            continue
        if not fits(source.read_bytes(), Level(level.read_bytes())):
            print(f"{level_name}: its sight table was made from another conversion: left out")
            continue
        # (level 1, as the maps: the only one the game starts a decompressor for)
        with tempfile.TemporaryDirectory() as work:
            made = Path(work) / source.name
            try:
                made.write_bytes(packed(source.read_bytes()))
            except ValueError as error:
                print(f"{level_name}: {error}: left out")
                continue
            run([tool("mkasset"), "-c", "1", "-o", target.parent.as_posix(), made.as_posix()], check=True, capture_output=True)
        size += target.stat().st_size
    if size:
        print(f"{name} sight tables: {size} bytes")


def check_hills(filesystem, name, tables, mesh):
    """says when a level's table (install) has bits for the cells of other far hills
    than the ones made here (level_horizon.py mesh_check): the game then does
    without them"""
    if not (Path(filesystem) / "levels" / f"{name}.vis").is_file():
        return
    table = (Path(tables) / f"{name}.vis").read_bytes()
    if struct.unpack_from(">H", table, 4)[0] != 2 or not is_whole(table):
        return
    count, other = struct.unpack_from(">HI", table, (table_end(table) + 3 & ~3) + 22)
    if count and other != mesh:
        print(f"{name}: its sight table was made with other far hills: their cells' bits are not used")


class ObjectsLevel(Level):
    """a level with more batches after its own, which are no cover"""

    def __init__(self, data, targets):
        super().__init__(data)
        self.targets = targets

    def triangles(self):
        yield from super().triangles()
        yield from self.targets


def air_batches(boxes):
    """boxes of air as batches: seen from both sides"""
    for box in boxes:
        corners = [[box[(j >> k & 1) * 3 + k] for k in range(3)] for j in range(8)]
        yield MATERIAL_TWO_SIDED | MATERIAL_TRANSPARENT, list(box), [[corners[j] for j in face] for face in (
            (0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6),
            (0, 6, 4), (1, 5, 7), (1, 7, 3))]


def rounded_box(low, high):
    """in 1/64 unit, not smaller"""
    return [math.floor(v * 64) for v in low] + [math.ceil(v * 64) for v in high]


def model_boxes(filesystem, name):
    """by a converted model's tag index: by node, the box of all that it draws
    there (None: nothing), its far version too (models.py's file). A model that is
    longer than its vertices' 16 bits reach may be stored at 1 / 2^shift of its
    size: its box is as large as it is drawn"""
    from .standins import _dca
    data = _dca((Path(filesystem) / "levels" / f"{name}.mdl").read_bytes())
    model_count, = struct.unpack_from(">H", data, 10)
    models, batches, segments = (struct.unpack_from(">I", data, at)[0] for at in (28, 44, 48))
    out = {}
    for i in range(model_count):
        tag, nodes, _, _, shift, first, count, model, base, _, far, far_count = struct.unpack_from(
            ">HBBHHHH16sIIHH", data, models + i * 40)
        vertices = _dca((Path(filesystem) / "mdl" / f"{model.split(bytes(1))[0].decode()}.bin").read_bytes())
        boxes = [None] * nodes
        for b in range(first, first + max(count, far + far_count)):
            _, _, segment_count, _, segment, _ = struct.unpack_from(">hHBBHI", data, batches + b * 12)
            for g in range(segment, segment + segment_count):
                node, _, vertex_count, _, pair = struct.unpack_from(">BBBBI", data, segments + g * 8)
                low, high = boxes[node] or ([math.inf] * 3, [-math.inf] * 3)
                for v in range(vertex_count):
                    point = struct.unpack_from(">3h", vertices, (pair + v // 2) * 32 + v % 2 * 8)
                    for k in range(3):
                        low[k], high[k] = min(low[k], point[k]), max(high[k], point[k])
                boxes[node] = low, high
        if any(boxes):
            out[tag] = [box and [v * (1 << shift) / MODEL_SCALE for v in box[0] + box[1]] for box in boxes]
    return out


def turned(angles):
    """an object's forward, left and up from its placement's yaw, pitch and
    roll (matrix4x3_rotation_from_angles, source/math)"""
    (cy, sy), (cp, sp), (cr, sr) = ((math.cos(a), math.sin(a)) for a in angles)
    return ((cy * cp, sy * cr - cy * sp * sr, cy * sp * cr + sy * sr), (-sy * cp, sy * sp * sr + cy * cr, cy * sr - sy * sp * cr),
            (-sp, -cp * sr, cp * cr))


AT_REST = (1.0, (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (0.0, 0.0, 0.0))


def node_poses(xmap, definitions, model):
    """by a model's node, what takes a point of the model at rest into the
    node's space (models.py matrix4x3)"""
    fields = {f.name: o for o, f in definitions.fields("ModelNode")}
    offset = next(o for o, f in definitions.fields("Model") if f.name == "nodes")
    size = definitions.size("ModelNode")
    count, address = struct.unpack("<iI", xmap.read(model.address + offset, 8))
    poses = []
    for i in range(count):
        data = xmap.read(address + i * size, size)
        axes = struct.unpack_from("<9f", data, fields["rotation"])
        poses.append((struct.unpack_from("<f", data, fields["scale"])[0], axes[:3], axes[3:6], axes[6:],
                      struct.unpack_from("<3f", data, fields["translation"])))
    return poses


def piece_box(model, position, angles, poses=(AT_REST,)):
    """the box about a model's where it stands: about its nodes' boxes, each
    turned with its node (n64_render.c object_box)"""
    placed = turned(angles)
    low, high = [math.inf] * 3, [-math.inf] * 3
    for box, (scale, *inverse, offset) in zip(model, poses):
        if not box:
            continue
        middle, half = [(box[k] + box[3 + k]) / 2 for k in range(3)], [(box[3 + k] - box[k]) / 2 for k in range(3)]
        # (a node's axes in the model: the rows of what undoes its pose)
        axes = [[sum(inverse[m][i] * placed[m][k] for m in range(3)) / scale for k in range(3)] for i in range(3)]
        for k in range(3):
            at = position[k] + sum((middle[i] - offset[i]) * axes[i][k] for i in range(3))
            reach = sum(half[i] * abs(axes[i][k]) for i in range(3)) + PIECE_MARGIN
            low[k], high[k] = min(low[k], at - reach), max(high[k], at + reach)
    return rounded_box(low, high)


def pieces(xmap, definitions, models):
    """the boxes of what the map places for good: its scenery and its lamps"""
    offsets = {f.name: o for o, f in definitions.fields("Scenario")}
    # (type, position and rotation are at the same places in both)
    placed = {f.name: o for o, f in definitions.fields("ScenarioScenery")}
    model_offset = next(o for o, f in definitions.fields("Object") if f.name == "model")

    def block(name):
        return struct.unpack("<iI", xmap.read(xmap.scenario.address + offsets[name], 8))
    boxes = []
    for name, palette_name, struct_name in (("scenery", "scenery palette", "ScenarioScenery"),
                                            ("light fixtures", "light fixture palette", "ScenarioLightFixture")):
        (kinds, palette), (count, address) = block(palette_name), block(name)
        size = definitions.size(struct_name)
        for i in range(count):
            data = xmap.read(address + i * size, size)
            kind, = struct.unpack_from("<h", data, placed["type"])
            if not 0 <= kind < kinds:
                continue
            tag = xmap.tag(struct.unpack("<I", xmap.read(palette + kind * PALETTE_ENTRY + 12, 4))[0])
            model = tag and xmap.tag(struct.unpack("<I", xmap.read(tag.address + model_offset + 12, 4))[0])
            if model and model.index in models:
                boxes.append(piece_box(models[model.index], struct.unpack_from("<3f", data, placed["position"]),
                                       struct.unpack_from("<3f", data, placed["rotation"]), node_poses(xmap, definitions, model)))
    return boxes


def item_box(place, reach, floors):
    """the box about where an item lies, its place in the map and how far its
    model reaches from it (with the margin) given: as wide however it is
    turned, from the floor under it (floors: triangles in world units); None if
    it has none"""
    x, y, z = place
    under = []
    for a, b, c in floors:
        area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if area <= 0:
            continue
        u = ((x - a[0]) * (c[1] - a[1]) - (y - a[1]) * (c[0] - a[0])) / area
        v = ((b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0])) / area
        height = a[2] + (b[2] - a[2]) * u + (c[2] - a[2]) * v
        if u >= 0 and v >= 0 and u + v <= 1 and z - ITEM_DROP <= height <= z + ITEM_SLIDE:
            under.append(height)
    if not under:
        return None
    around = reach + ITEM_SLIDE
    return rounded_box((x - around, y - around, max(under) - ITEM_SINK - PIECE_MARGIN), (x + around, y + around, z + around))


def item_places(xmap, definitions, models, floors):
    """item_box of each place where the map puts a weapon or other item, for
    the largest that may lie there. One that lies out of its box is drawn"""
    offsets = {f.name: o for o, f in definitions.fields("Scenario")}
    placed = {f.name: o for o, f in definitions.fields("ScenarioNetgameEquipment")}
    member = {f.name: o for o, f in definitions.fields("ItemCollectionPermutation")}
    model_offset = next(o for o, f in definitions.fields("Object") if f.name == "model")
    size, member_size = definitions.size("ScenarioNetgameEquipment"), definitions.size("ItemCollectionPermutation")

    def tag_at(address):
        return xmap.tag(struct.unpack("<I", xmap.read(address + 12, 4))[0])

    def reach(item):
        model = item and tag_at(item.address + model_offset)
        if not model or not any(models.get(model.index, ())):
            return 0
        box = piece_box(models[model.index], (0, 0, 0), (0, 0, 0), node_poses(xmap, definitions, model))
        return math.hypot(*[max(abs(box[k]), abs(box[3 + k])) for k in range(3)]) / 64
    count, address = struct.unpack("<iI", xmap.read(xmap.scenario.address + offsets["netgame equipment"], 8))
    boxes = []
    for place in range(address, address + count * size, size):
        items = tag_at(place + placed["item collection"])
        if not items:
            continue
        kinds, first = struct.unpack("<iI", xmap.read(items.address, 8))
        largest = max((reach(tag_at(first + k * member_size + member["item"])) for k in range(kinds)), default=0)
        box = largest and item_box(struct.unpack("<3f", xmap.read(place + placed["position"], 12)), largest, floors)
        if box:
            boxes.append(box)
    return boxes


def ground_squares(triangles, size=GROUND):
    """(origin, squares, by square with ground its box) of a level's triangles
    ((flags, corners in world units) each)"""
    floors = []
    for a, b, c in triangles:
        u, v = [b[k] - a[k] for k in range(3)], [c[k] - a[k] for k in range(3)]
        normal = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        length = math.sqrt(sum(n * n for n in normal))
        if length and normal[2] > GROUND_LEVEL * length:
            floors.append((a, b, c))
    if not floors:
        return (0.0, 0.0), (0, 0), {}
    # (3 past the level, for what stands at its rim)
    origin = [min(p[k] for f in floors for p in f) - 3 for k in range(2)]
    count = [math.ceil((max(p[k] for f in floors for p in f) + 3 - origin[k]) / size) for k in range(2)]
    heights = {}
    for corners in floors:
        steps = max(1, math.ceil(max(math.dist(corners[i], corners[(i + 1) % 3]) for i in range(3)) / 0.5))
        for i in range(steps + 1):
            for j in range(steps + 1 - i):
                point = [(corners[0][k] * i + corners[1][k] * j + corners[2][k] * (steps - i - j)) / steps for k in range(3)]
                square = tuple(int((point[k] - origin[k]) / size) for k in range(2))
                heights.setdefault(square, []).append(point[2])
    boxes = {}
    for (x, y), found in sorted(heights.items()):
        lowest = min(found)
        highest = max(z for z in found if z <= lowest + GROUND_FLOORS)
        boxes[x, y] = rounded_box((origin[0] + x * size, origin[1] + y * size, lowest - GROUND_LOW),
                                  (origin[0] + (x + 1) * size, origin[1] + (y + 1) * size, highest + GROUND_AIR))
    return origin, count, boxes


def boxes_about(cell, table, boxes):
    """the numbers of the boxes that a cell of the table lies in or touches. The
    tool proves that no face of a box is seen, which says nothing of what is in
    it to an eye that is in it too: from such a cell the box counts as seen"""
    cells, place = struct.unpack_from(">3H", table, 36), []
    for count in reversed(cells):
        cell, along = divmod(cell, count)
        place.insert(0, along)
    origin, per_unit = struct.unpack_from(">3f", table, 12), struct.unpack_from(">3f", table, 24)
    low = [origin[k] + place[k] / per_unit[k] for k in range(3)]
    high = [low[k] + 1 / per_unit[k] for k in range(3)]
    return [i for i, box in enumerate(boxes) if all(box[k] <= high[k] * 64 and box[3 + k] >= low[k] * 64 for k in range(3))]


def objects_part(raw, table, piece_boxes, origin, count, ground, size=GROUND, hills=(0, ())):
    """what a table's file has past its rows, from the tool's (sight_table.c
    write_targets): n64_render.c struct sight_objects. hills: level_horizon.py
    sight_targets"""
    *cells, targets, rows = struct.unpack_from("<5i", raw)
    if cells != list(struct.unpack_from(">3H", table, 36)) or \
            struct.unpack_from("<3f", raw, 20) != struct.unpack_from(">3f", table, 12):
        raise ValueError("the table has other cells")
    row_bytes, total, made = (targets + 7) // 8, cells[0] * cells[1] * cells[2], {}
    for i in range(rows):
        first = 32 + i * (4 + row_bytes)
        made[struct.unpack_from("<i", raw, first)[0]] = bytearray(raw[first + 4:first + 4 + row_bytes])
    for cell in made:
        for i in boxes_about(cell, table, piece_boxes + list(ground.values()) + [box for box, _ in hills[1]]):
            made[cell][i // 8] |= 0x80 >> i % 8
    words, before = [0] * ((total + 31) // 32), []
    for cell in made:
        words[cell // 32] |= 1 << 31 - cell % 32
    for word in words:
        before.append(before[-1] + last if before else 0)
        last = bin(word).count("1")
    out = struct.pack(">4H3f2BHI", len(piece_boxes), len(ground), len(made), row_bytes, *origin, 1 / size, *count,
                      len(hills[1]), hills[0])
    out += struct.pack(f">{len(words)}I", *words) + b"".join(struct.pack(">6h", *box) for box in piece_boxes)
    numbers = {square: len(piece_boxes) + i for i, square in enumerate(ground)}
    for x in range(count[0]):
        for y in range(count[1]):
            box = ground.get((x, y))
            out += struct.pack(">2hH", box[2], box[5], numbers[x, y]) if box else struct.pack(">2hH", 0, 0, NO_GROUND)
    return out + struct.pack(f">{len(before)}H", *before) + b"".join(made[cell] for cell in sorted(made))


def table_end(table):
    """where a table's rows end"""
    cells, (rows, row_bytes) = struct.unpack_from(">3H", table, 36), struct.unpack_from(">2H", table, 42)
    return 48 + cells[0] * cells[1] * cells[2] + rows * row_bytes


def is_whole(table):
    """whether nothing of a table's file is missing, its objects' part with it"""
    if len(table) < 48 or len(table) < table_end(table):
        return False
    if struct.unpack_from(">H", table, 4)[0] != 2:
        return True
    first = (table_end(table) + 3) & ~3
    if len(table) < first + 28:
        return False
    pieces, _, rows, row_bytes, *_, x, y = struct.unpack_from(">4H3f2B", table, first)
    words = (math.prod(struct.unpack_from(">3H", table, 36)) + 31) // 32
    return len(table) >= first + 28 + words * 6 + pieces * 12 + x * y * 6 + rows * row_bytes


def add_objects(map_path, filesystem, tables, low=False, threads=3, still=False, keep=None):
    from .convert import open_map
    from .level_horizon import sight_targets
    from .standins import _dca
    from .tagdefs import TagDefinitions
    xmap, definitions = open_map(map_path), TagDefinitions()
    name = f"{xmap.name}{'-low' if low else ''}"
    path = Path(tables) / f"{name}.vis"
    table, data = path.read_bytes(), (Path(filesystem) / "levels" / f"{name}.lvl").read_bytes()
    level = Level(data)
    if not fits(table, level):
        raise ValueError(f"{name}: its sight table was made from another conversion")
    table = table[:table_end(table)]
    floors = [[[v / 64 for v in point] for point in face] for flags, _, faces in level.triangles()
              if not flags & (MATERIAL_TRANSPARENT | MATERIAL_OVERLAY) for face in faces]
    models = model_boxes(filesystem, name)
    # (some are placed twice)
    boxes = list(dict.fromkeys(map(tuple, pieces(xmap, definitions, models) +
                                   item_places(xmap, definitions, models, floors))))[:MOST_PIECES]
    origin, count, ground = ((0.0, 0.0), (0, 0), {}) if still else ground_squares(floors)
    targets = list(air_batches(boxes + list(ground.values())))
    file = Path(filesystem) / "levels" / f"{name}.hzn"
    hills = sight_targets(_dca(file.read_bytes()), level) if file.is_file() else (0, ())
    # (a cell of which nothing is drawn counts as a box of air)
    targets += [(MATERIAL_TRANSPARENT, box, faces) if faces else next(air_batches([box])) for box, faces in hills[1]]
    cell = [round(1 / per_unit) for per_unit in struct.unpack_from(">2f", table, 28)]
    with tempfile.TemporaryDirectory() as work:
        write_input(xmap, definitions, ObjectsLevel(data, targets), Path(work) / "level")
        print(f"{name}: ", end="", flush=True)
        run_tool(build_tool(work), Path(work) / "level", Path(work) / "rows", cell, 1, threads, 1, len(targets), keep=keep,
                 name=f"{name}-objects")
        part = objects_part((Path(work) / "rows").read_bytes(), table, boxes, origin, count, ground, hills=hills)
    table = table[:4] + struct.pack(">H", 2) + table[6:]
    path.write_bytes(table + bytes(-len(table) % 4) + part)
    print(f"{name}: {len(boxes)} pieces, {len(ground)} squares, {len(hills[1])} cells of far hills, {len(part)} bytes")


def refine(map_path, filesystem, tables, minutes, low=False, threads=3, keep=None, least=300, rows=255):
    from .convert import open_map
    from .tagdefs import TagDefinitions
    xmap, definitions = open_map(map_path), TagDefinitions()
    name = f"{xmap.name}{'-low' if low else ''}"
    path = Path(tables) / f"{name}.vis"
    table, level = path.read_bytes(), Level((Path(filesystem) / "levels" / f"{name}.lvl").read_bytes())
    if not fits(table, level):
        raise ValueError(f"{name}: its sight table was made from another conversion")
    end, objects = table_end(table), struct.unpack_from(">H", table, 4)[0] == 2
    cell = tuple(round(1 / per_unit) for per_unit in struct.unpack_from(">2f", table, 28))
    with tempfile.TemporaryDirectory() as work:
        source, made, before = (Path(work) / file for file in ("level", "made", "before"))
        before.write_bytes(table[:4] + struct.pack(">H", 1) + table[6:end])
        write_input(xmap, definitions, level, source)
        program = build_tool(work, *([f"-DVOXEL={FINE_VOXEL}f"] if cell == FINE_CELL else []))
        print(f"{name}: ", end="", flush=True)
        # (Ctrl-C is the tool's: it ends the cells it is at and writes the table)
        interrupt = signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            run_tool(program, source, made, cell, rows, threads, keep=keep, name=f"{name}-refined",
                     options=("--from", before, "--refine", minutes, "--least", least))
        finally:
            signal.signal(signal.SIGINT, interrupt)
        new = made.read_bytes()
        if objects:
            # (its rows are by the cell's number: they need no row of the table)
            new = new[:4] + struct.pack(">H", 2) + new[6:]
            new += bytes(-len(new) % 4) + table[(end + 3) & ~3:]
        # (in one step: a stop here leaves the one or the other)
        beside = path.with_suffix(".new")
        beside.write_bytes(new)
        os.replace(beside, path)


def placed_triangles(level):
    """by batch of a level the triangles as the proof sees them: ((the corners
    in their order round, from the least), the flags that it reads)"""
    for flags, _, faces in level.triangles():
        corners = [[tuple(point) for point in face] for face in faces]
        yield [(min((*face[k:], *face[:k]) for k in range(3)), flags & PROOF_FLAGS) for face in corners]


def carried(table, old, new):
    """(the table of a level for the same level cut into other batches, by new
    batch the old ones that have its triangles). A cell's row says of an old
    batch that no triangle of it is seen from there: so none of a new batch is
    whose triangles all come from such ones. That holds as long as what hid them
    is all there still: a cover that is gone, or that hides now what it did not,
    refuses. A new batch without an old one's triangles, or with one more, is
    drawn (None)"""
    if not is_whole(table):
        raise ValueError("its sight table is cut off")
    if not fits(table, old):
        raise ValueError("its sight table was made from another conversion")
    owners, whole, there = {}, {}, set()
    for batch, triangles in enumerate(placed_triangles(old)):
        whole.setdefault(tuple(sorted(triangles)), set()).add(batch)
        for triangle in triangles:
            owners.setdefault(triangle, set()).add(batch)
    sources = []
    for triangles in placed_triangles(new):
        there.update(triangles)
        same = whole.get(tuple(sorted(triangles)))
        known = [same] if same else [owners.get(triangle) for triangle in triangles]
        sources.append(sorted(set().union(*known)) if all(known) else None)
    changed = {corners for corners, _ in there ^ owners.keys()}
    changed &= {corners for corners, _ in there} & {corners for corners, _ in owners}
    if changed:
        raise ValueError(f"{len(changed)} triangles have a material of another kind: it needs a new sight table")
    gone = sum(not flags & NOT_COVER for _, flags in owners.keys() - there)
    if gone:
        raise ValueError(f"{gone} triangles that hide something moved or are gone: it needs a new sight table")
    cells, (rows, row_bytes) = struct.unpack_from(">3H", table, 36), struct.unpack_from(">2H", table, 42)
    first, end = 48 + cells[0] * cells[1] * cells[2], table_end(table)
    new_bytes = (new.batch_count + 7) // 8
    out = bytearray(table[:6] + struct.pack(">HI", new.batch_count, new.check()) + table[12:44] +
                    struct.pack(">H", new_bytes) + table[46:first])
    for at in range(first, end, row_bytes):
        row = bytearray(new_bytes)
        for batch, from_ones in enumerate(sources):
            if from_ones is None or any(table[at + i // 8] & 0x80 >> i % 8 for i in from_ones):
                row[batch // 8] |= 0x80 >> batch % 8
        out += row
    if len(table) > end:
        out += bytes(-len(out) % 4) + table[(end + 3) & ~3:]
    return bytes(out), sources


def carry(old_filesystem, filesystem, tables, new_tables):
    """carried for each table of a folder; whether none was refused"""
    done = True
    Path(new_tables).mkdir(parents=True, exist_ok=True)
    for path in sorted(Path(tables).glob("*.vis")):
        old, new = (Path(tree) / "levels" / f"{path.stem}.lvl" for tree in (old_filesystem, filesystem))
        if not old.is_file() or not new.is_file():
            print(f"{path.stem}: no level of this name in both file trees: left out")
            continue
        old, new = Level(old.read_bytes()), Level(new.read_bytes())
        try:
            table, sources = carried(path.read_bytes(), old, new)
        except ValueError as error:
            print(f"{path.stem}: {error}")
            done = False
            continue
        (Path(new_tables) / path.name).write_bytes(table)
        print(f"{path.stem}: {old.batch_count} batches, now {new.batch_count}; with triangles that are new (always drawn) "
              f"{sources.count(None)}")
    return done


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("make")
    command.add_argument("map", type=Path)
    command.add_argument("filesystem", type=Path)
    command.add_argument("tables", type=Path)
    command.add_argument("--rows", type=int, default=255, help="1 to 255; 0: no table")
    command.add_argument("--low-rows", type=int, default=255, help="the lighter level's (3 and 4 players)")
    command.add_argument("--threads", type=int, default=3)
    command.add_argument("--keep", type=Path, help="a folder for the finished cells: a start again goes on from there")
    command.add_argument("--fine", action="store_true", help="small cells: more hidden, more bytes")
    command = commands.add_parser("objects")
    command.add_argument("map", type=Path)
    command.add_argument("filesystem", type=Path)
    command.add_argument("tables", type=Path)
    command.add_argument("--low", action="store_true", help="to the lighter level's table")
    command.add_argument("--still", action="store_true", help="no squares of ground: bodies, vehicles and projectiles are never hidden")
    command.add_argument("--threads", type=int, default=3)
    command.add_argument("--keep", type=Path, help="a folder for the finished cells: a start again goes on from there")
    command = commands.add_parser("refine")
    command.add_argument("map", type=Path)
    command.add_argument("filesystem", type=Path)
    command.add_argument("tables", type=Path)
    command.add_argument("minutes", type=float, help="0: only what --keep has")
    command.add_argument("--least", type=float, default=300, help="it ends when the last 20 cells gained less cost than this on average")
    command.add_argument("--rows", type=int, default=255, help="1 to 255, as with make")
    command.add_argument("--low", action="store_true", help="the lighter level's table")
    command.add_argument("--threads", type=int, default=3)
    command.add_argument("--keep", type=Path, help="a folder for the refined cells: a start again goes on from there")
    command = commands.add_parser("carry")
    command.add_argument("old_filesystem", type=Path, help="the file tree whose levels the tables were made from")
    command.add_argument("filesystem", type=Path)
    command.add_argument("tables", type=Path)
    command.add_argument("new_tables", type=Path)
    args = parser.parse_args()
    if args.command == "carry":
        raise SystemExit(not carry(args.old_filesystem, args.filesystem, args.tables, args.new_tables))
    if args.command == "refine":
        refine(args.map, args.filesystem, args.tables, args.minutes, args.low, args.threads, args.keep, args.least, args.rows)
    elif args.command == "objects":
        add_objects(args.map, args.filesystem, args.tables, args.low, args.threads, args.still, args.keep)
    else:
        make(args.map, args.filesystem, args.tables, args.rows, args.low_rows, args.threads, args.fine, args.keep)


if __name__ == "__main__":
    main()
