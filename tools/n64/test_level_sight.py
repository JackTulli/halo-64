"""The sight tables' tool (level_sight/sight_table.c) on made-up levels: two
rooms with a thick wall between them, with and without a door; a room with a
thin deck in it."""
import contextlib
import io
import itertools
import math
import os
import random
import re
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from . import level_sight
from .level import (MATERIAL_ALPHA_TEST, MATERIAL_DOUBLE, MATERIAL_FALLS, MATERIAL_MIST, MATERIAL_SLIDE,
                    MATERIAL_TRANSPARENT, MATERIAL_TWO_SIDED, MATERIAL_WATER)
from .level_sight import (AT_REST, MODEL_SCALE, NO_GROUND, PACKED_STEPS, TOOL, Level, air_batches, boxes_about, build_tool,
                          carried, cover_flags, cropped, fits, ground_squares, is_whole, item_box, model_boxes, objects_part,
                          packed, packed_rows, piece_box, run_tool, table_end)
from .models import transform_point

ROOM_A, WALL_A, ROOM_B = range(3)
TRANSPARENT = 1
AIR = -(1 << 31)
SOLID = -1


def quad(axis, at, towards, low, high):
    """a wall at `at` on an axis, seen from its `towards` side: two triangles"""
    u, v = (axis + 1) % 3, (axis + 2) % 3
    corners = []
    for a, b in ((low[0], low[1]), (high[0], low[1]), (high[0], high[1]), (low[0], high[1])):
        point = [0.0] * 3
        point[axis], point[u], point[v] = at, a, b
        corners.append(tuple(point))
    if towards < 0:
        corners.reverse()
    return [(corners[0], corners[1], corners[2]), (corners[0], corners[2], corners[3])]


def level(door, wall_flags=0, air=(), strip=None, slot=0):
    """sight_table.c's input: rooms of 16 x 16 x 6, x 0 to 16 and 20 to 36;
    air: boxes of it, batches of their own; strip: the first room's wall is of its
    own batch, and the second batch only this quad; slot: so wide a closed one in
    the wall, from x 17 on"""
    planes = [(1, 0, 0, 0), (1, 0, 0, 36), (0, 1, 0, 0), (0, 1, 0, 16), (0, 0, 1, 0), (0, 0, 1, 6), (1, 0, 0, 16),
              (1, 0, 0, 20), (0, 1, 0, 6), (0, 1, 0, 10), (0, 0, 1, 4)]
    nodes = [(0, SOLID, 1), (1, 2, SOLID), (2, SOLID, 3), (3, 4, SOLID), (4, SOLID, 5), (5, 6, SOLID), (6, AIR, 7),
             (7, 8 if door else SOLID, AIR + 1), (8, SOLID, 9), (9, 10, SOLID), (10, AIR + 2, SOLID)]
    walls = []
    for batch, x0, x1 in ((ROOM_A, 0, 16), (ROOM_B, 20, 36)):
        walls += [(batch, *w) for w in ((1, 0, 1, (0, x0), (6, x1), 2), (1, 16, -1, (0, x0), (6, x1), 3),
                                        (2, 0, 1, (x0, 0), (x1, 16), 4), (2, 6, -1, (x0, 0), (x1, 16), 5))]
    walls += [(ROOM_A, 0, 0, 1, (0, 0), (16, 6), 0), (ROOM_B, 0, 36, -1, (0, 0), (16, 6), 1)]
    for batch, x, towards, plane in ((WALL_A, 16, -1, 6), (ROOM_B, 20, 1, 7)):
        if door:
            walls += [(batch, 0, x, towards, *w, plane) for w in (((0, 0), (6, 6)), ((10, 0), (16, 6)), ((6, 4), (10, 6)))]
        else:
            walls.append((batch, 0, x, towards, (0, 0), (16, 6), plane))
    if door:
        walls += [(ROOM_A, 1, 6, 1, (0, 16), (4, 20), 8), (ROOM_A, 1, 10, -1, (0, 16), (4, 20), 9),
                  (ROOM_A, 2, 0, 1, (16, 6), (20, 10), 4), (ROOM_A, 2, 4, -1, (16, 6), (20, 10), 10)]
    if slot:
        nodes[7] = (7, len(nodes), AIR + 1)
        nodes += [(len(planes), SOLID, len(nodes) + 1), (len(planes) + 1, AIR + 2, SOLID)]
        walls += [(WALL_A, 0, 17, 1, (0, 0), (16, 6), len(planes)), (WALL_A, 0, 17 + slot, -1, (0, 0), (16, 6), len(planes) + 1)]
        planes += [(1, 0, 0, 17), (1, 0, 0, 17 + slot)]
    drawn = walls
    if strip:
        drawn = [(ROOM_A if batch == WALL_A else batch, *wall) for batch, *wall in walls] + [(WALL_A, *strip, 6)]
    return pack(drawn, walls, planes, nodes, 3, (8, 8, 0), wall_flags, air)


def deck(drawn_edge):
    """a room of 16 x 16 x 6, a deck 3 to 3.2 high in it for x 0 to 8, drawn as
    far as drawn_edge. Batches: the room, the deck, the floor's x 7 to 7.96"""
    planes = [(1, 0, 0, 0), (1, 0, 0, 16), (0, 1, 0, 0), (0, 1, 0, 16), (0, 0, 1, 0), (0, 0, 1, 6), (1, 0, 0, 8),
              (0, 0, 1, 3.2), (0, 0, 1, 3)]
    nodes = [(0, SOLID, 1), (1, 2, SOLID), (2, SOLID, 3), (3, 4, SOLID), (4, SOLID, 5), (5, 6, SOLID), (6, 7, AIR),
             (7, 8, AIR + 1), (8, AIR + 2, SOLID)]

    def walls(edge):
        return [(0, 0, 0, 1, (0, 0), (16, 6), 0), (0, 0, 16, -1, (0, 0), (16, 6), 1), (0, 1, 0, 1, (0, 0), (6, 16), 2),
                (0, 1, 16, -1, (0, 0), (6, 16), 3), (0, 2, 6, -1, (0, 0), (16, 16), 5), (0, 2, 0, 1, (0, 0), (7, 16), 4),
                (0, 2, 0, 1, (7.96, 0), (16, 16), 4), (2, 2, 0, 1, (7, 0), (7.96, 16), 4), (1, 2, 3.2, 1, (0, 0), (edge, 16), 7),
                (1, 2, 3, -1, (0, 0), (edge, 16), 8), (1, 0, edge, 1, (0, 3), (16, 3.2), 6)]
    return pack(walls(drawn_edge), walls(8), planes, nodes, 3, (2, 8, 3.2))


def pack(drawn, solid, planes, nodes, leaves, start, second_flags=0, air=()):
    """drawn and solid: (batch, axis, at, towards, low, high, plane) each"""
    def triangles_of(walls):
        made = [(batch, triangle, plane * 2 + (towards < 0)) for batch, axis, at, towards, low, high, plane in walls
                for triangle in quad(axis, at, towards, low, high)]
        return sorted(made, key=lambda t: t[0])

    def points(made):
        return struct.pack(f"<{len(made) * 9}f", *(v for _, triangle, _ in made for point in triangle for v in point))
    triangles, surfaces = triangles_of(drawn), triangles_of(solid)
    air_flags = []
    for i, (flags, _, faces) in enumerate(air_batches([[v * 64 for v in box] for box in air])):
        air_flags.append(flags)
        triangles += [(3 + i, [[v / 64 for v in point] for point in face], None) for face in faces]
    batches = 3 + len(air_flags)
    boxes = []
    for batch in range(batches):
        own = [point for owner, triangle, _ in triangles if owner == batch for point in triangle]
        boxes += [int(min(p[k] for p in own) * 64) for k in range(3)] + [int(max(p[k] for p in own) * 64) for k in range(3)]
    return (struct.pack("<4sI8i", b"SGT1", 0x1234, len(triangles), batches, len(nodes), len(planes), leaves, 1, len(surfaces), 0) +
            points(triangles) + struct.pack(f"<{len(triangles)}H", *(t[0] for t in triangles)) +
            struct.pack(f"<{batches}H", 0, second_flags, 0, *air_flags) + struct.pack(f"<{len(boxes)}h", *boxes) +
            struct.pack(f"<{len(nodes) * 3}i", *(v for n in nodes for v in n)) +
            struct.pack(f"<{len(planes) * 4}f", *(v for p in planes for v in p)) + struct.pack("<3f", *start) +
            points(surfaces) + struct.pack(f"<{len(surfaces)}i", *(side for _, _, side in surfaces)))


NEEDS_COMPILER = unittest.skipUnless(shutil.which(os.environ.get("CC", "cc")), "needs a C compiler")


def unpacked(rows, row, size):
    """a packed row as the game reads it (sight_unpack)"""
    out, back = [0] * size, 1
    while back:
        at, = struct.unpack_from(">H", rows, row * 2)
        back, differs, at = rows[at], rows[at + 1:], at + 1 + (size + 7) // 8
        row -= back
        for i in range(size):
            if differs[i // 8] >> 7 - i % 8 & 1:
                out[i] ^= rows[at]
                at += 1
    return bytes(out)


def rows_at(table, eye):
    """the level's row and the objects' that the game finds for an eye in a
    table of version 2 or 3 (level_sight_row), or None"""
    version, = struct.unpack_from(">H", table, 4)
    origin, per_unit = struct.unpack_from(">3f", table, 12), struct.unpack_from(">3f", table, 24)
    *cells, count, size, packed_bytes = struct.unpack_from(">6H", table, 36)
    cell, total = 0, cells[0] * cells[1] * cells[2]
    for k in range(3):
        place = (eye[k] - origin[k]) * per_unit[k]
        if not 0 <= place < cells[k]:
            return None
        cell = cell * cells[k] + int(place)
    if not table[48 + cell]:
        return None

    def row(first, i, length):
        return unpacked(table[first:], i, length) if version == 3 else table[first + i * length:first + (i + 1) * length]

    first = 48 + total + (total % 2 if version == 3 else 0)
    part = first + (packed_bytes if version == 3 else count * size) + 3 & ~3
    pieces, _, object_rows, object_size = struct.unpack_from(">4H", table, part)
    words = (total + 31) // 32
    bits = struct.unpack_from(f">{words}I", table, part + 28)
    before = part + 28 + 4 * words + 12 * pieces + 6 * table[part + 20] * table[part + 21]
    i = struct.unpack_from(">H", table, before + cell // 32 * 2)[0] + bin(bits[cell // 32] >> 31 - cell % 32 >> 1).count("1")
    return row(first, table[48 + cell] - 1, size), \
        row(before + 2 * words, i, object_size) if bits[cell // 32] >> 31 - cell % 32 & 1 else None


class RowsTests(unittest.TestCase):
    def same_rows(self, whole, other):
        """an eye in the middle of each cell, and of those around them all"""
        cells, found = struct.unpack_from(">3H", whole, 36), 0
        origin, per_unit = struct.unpack_from(">3f", whole, 12), struct.unpack_from(">3f", whole, 24)
        for cell in itertools.product(*(range(-1, count + 1) for count in cells)):
            eye = [origin[k] + (cell[k] + 0.5) / per_unit[k] for k in range(3)]
            rows = rows_at(whole, eye)
            self.assertEqual(rows_at(other, eye), rows)
            found += rows is not None
        self.assertEqual(found, sum(row != 0 for row in whole[48:48 + cells[0] * cells[1] * cells[2]]))


class PackedTests(unittest.TestCase):
    def test_rows(self):
        chance = random.Random(4)
        rows = [bytes(60)]
        for i in range(300):
            row = bytearray(chance.choice(rows[-20:]))
            for _ in range(chance.randrange(4)):
                row[chance.randrange(60)] = chance.randrange(256)
            rows.append(bytes(row))
        made = packed_rows(rows)
        self.assertLess(len(made), len(rows) * 60 / 3)
        self.assertEqual([unpacked(made, i, 60) for i in range(len(rows))], rows)

    def test_steps(self):
        """a row that differs from the one before it by a byte each time: no
        long chain of them to go back through"""
        rows = [bytes([1] * i + [0] * (60 - i)) for i in range(60)]
        made = packed_rows(rows)
        for row in range(60):
            steps = 0
            while back := made[struct.unpack_from(">H", made, row * 2)[0]]:
                row, steps = row - back, steps + 1
            self.assertLessEqual(steps, PACKED_STEPS)
        self.assertEqual(packed_rows([]), b"")


def scattered_table(check=1234):
    """a table of 70 batches, 4 boxes and 3 cells of far hills with a grid of
    5 x 6 x 40 cells, people in 3 x 2 x 34 of them; and its objects' part alone"""
    chance, cells = random.Random(6), (5, 6, 40)
    rows, object_rows = [bytes(chance.randrange(256) for _ in range(9)) for _ in range(20)], []
    grid, words, befores = bytearray(5 * 6 * 40), [0] * 38, []
    for cell in range(len(grid)):
        if not cell % 32:
            befores.append(len(object_rows))
        x, y, z = cell // 240, cell // 40 % 6, cell % 40
        if cell in (1 * 240 + 3 * 40 + 4, 3 * 240 + 4 * 40 + 37) or \
                1 <= x <= 3 and 3 <= y <= 4 and 4 < z < 37 and chance.random() < 0.4:
            grid[cell] = chance.randrange(20) + 1
            # (a cell without a row of the objects sees all of them)
            if z != 4 and chance.random() < 0.8:
                words[cell // 32] |= 1 << 31 - cell % 32
                object_rows.append(bytes(chance.randrange(256) for _ in range(1)))
    whole = b"H64V" + struct.pack(">HHI6f3H3H", 2, 70, check, -7.3, 11.9, -0.7, 0.25, 0.25, 0.5, *cells, 20, 9, 0) + grid + b"".join(rows)
    objects = struct.pack(">4H3f2BHI", 3, 1, len(object_rows), 1, 1.0, 2.0, 0.1, 2, 1, 3, 0x89ABCDEF) + struct.pack(">38I", *words) + \
        bytes(range(3 * 12)) + struct.pack(">2hH2hH", -5, 90, 3, 0, 0, NO_GROUND) + struct.pack(">38H", *befores) + b"".join(object_rows)
    return whole + bytes(-len(whole) % 4) + objects, objects


class HillsTests(unittest.TestCase):
    def test_what_the_converter_says(self):
        """a line when the table's bits are for other far hills, and none when they
        are for these, when it has none, or when there is no table"""
        table, objects = scattered_table()
        without = bytearray(table)
        struct.pack_into(">H", without, len(table) - len(objects) + 22, 0)
        with tempfile.TemporaryDirectory() as folder, mock.patch("builtins.print") as said:
            installed = Path(folder) / "levels" / "valley.vis"
            installed.parent.mkdir()
            installed.touch()
            for file, mesh, lines in (table, 0x89ABCDEF, 0), (table, 0x89ABCDEE, 1), (without, 5, 0), (table[:-1], 5, 0):
                (Path(folder) / "valley.vis").write_bytes(file)
                said.reset_mock()
                level_sight.check_hills(folder, "valley", folder, mesh)
                self.assertEqual(said.call_count, lines)
            # (a table that was left out, or none)
            said.reset_mock()
            (Path(folder) / "valley.vis").write_bytes(table)
            installed.unlink()
            level_sight.check_hills(folder, "valley", folder, 5)
            level_sight.check_hills(folder, "valley", None, 5)
            said.assert_not_called()


class CroppedTests(RowsTests):
    def test_the_edges_go(self):
        """each eye, in the grid, in what is cropped and out of both, finds what
        it found"""
        whole, objects = scattered_table()
        small = cropped(whole)
        self.assertEqual(struct.unpack_from(">3H", small, 36), (3, 2, 34))
        self.assertEqual(cropped(small), small)
        boxes = bytes(range(3 * 12)) + struct.pack(">2hH2hH", -5, 90, 3, 0, 0, NO_GROUND)
        self.assertIn(boxes, small)
        self.same_rows(whole, small)
        # (what the converter puts into the file tree is cropped too)
        made = packed(whole)
        self.assertEqual(struct.unpack_from(">3H", made, 36), (3, 2, 34))
        self.same_rows(whole, made)
        for table in (small, made):
            count, size, packed_bytes = struct.unpack_from(">3H", table, 42)
            part = 48 + 3 * 2 * 34 + (packed_bytes if table is made else count * size) + 3 & ~3
            self.assertEqual(table[part:part + 28], objects[:28])
        nobody = whole[:48] + bytes(1200) + whole[1248:].replace(objects[28:28 + 4 * 38], bytes(4 * 38))
        self.assertEqual(cropped(nobody), nobody)


# what the test's program has of n64_render.c around object_hidden: a level of
# one cell, whose eye sees neither the piece nor the square there
HIDDEN = r"""
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define FLAG(b) (1 << (b))
#define TEST_FLAG(flags, bit) (((flags) & (unsigned)FLAG(bit)) != 0)
#define NONE -1
@object@
struct model_record { int node_count; };
@sight@
static struct { struct level_sight *sight; struct sight_objects *objects; const uint8_t *objects_seen; uint8_t *object_pieces; } level;
static struct { int first_person; unsigned long frame_index; } renderer;
static struct { struct { int boxed; } loaded[1]; } models = { { { 1 } } };
#define OBJECT_PIECES 1024
@parts@
static int object_box(const struct n64_object *object, int model_index, const struct model_record *model, float *low, float *high)
{
    for (int k = 0; k < 3; k++)
    {
        low[k] = (object->center[k] - object->radius) * 64.f;
        high[k] = (object->center[k] + object->radius) * 64.f;
    }
    return 1;
}
@hidden@
enum { @types@ };
/* n64_render_game.c: an object of the game played here */
static void of_the_game(struct n64_object *n64, int type, int held, int solid)
{
    struct { struct { struct { long index; } collision_model; } object; } known = { { { solid ? 5 : NONE } } }, *definition = &known;
    const long object_index = 7;
    struct { long ultimate_parent; } its_entry = { held ? 9 : 7 }, *entry = &its_entry;

    /* (its entry made, and then kept for the next picture) */
    for (int kept = 0; kept < 2; kept++)
    {
        if (!kept)
        {
            @made@
        }
        @game@
    }
}
/* n64_online.c: one that another computer's game sent */
static void of_an_online_game(struct n64_object *n64)
{
    struct { struct n64_object n64; } its, *o = &its;
    int model = 1;

    memset(&its, 0xFF, sizeof(its));
    @online@
    *n64 = its.n64;
}
int main(void)
{
    static struct level_sight sight;
    static uint32_t made[64];
    static uint8_t places[OBJECT_PIECES], seen[1];
    static const struct model_record model;
    struct n64_object object;
    struct sight_piece *piece;

    sight.cells[0] = sight.cells[1] = sight.cells[2] = 1;
    level.sight = &sight;
    level.objects = (struct sight_objects *)made;
    level.objects_seen = seen;
    level.object_pieces = places;
    level.objects->piece_count = 1;
    piece = (struct sight_piece *)sight_pieces();
    for (int k = 0; k < 3; k++)
        piece->high[k] = 640;
    for (int i = 0; i < (TYPES + 1) * 4; i++)
    {
        memset(&object, 0xFF, sizeof(object));
        if (i / 4 < TYPES)
            of_the_game(&object, i / 4, i >> 1 & 1, i & 1);
        else
            of_an_online_game(&object);
        object.center[0] = object.center[1] = object.center[2] = 5.f;
        object.radius = 1.f;
        object.key = 1;
        object.flare = 0;
        object.head_node = -1;
        places[1] = 0;
        /* (found among the pieces in one picture, only looked at in the next) */
        renderer.frame_index = 1;
        object_hidden(&object, 0, &model);
        renderer.frame_index = 2;
        printf("%d %d %d\n", i / 4, i >> 1 & 1, object_hidden(&object, 0, &model));
    }
    /* a weapon on the ground, and in the next picture in a hand: its piece is
    still known by its key */
    of_the_game(&object, _object_type_weapon, 0, 0);
    places[1] = 0;
    renderer.frame_index = 1;
    printf("lying %d\n", object_hidden(&object, 0, &model));
    of_the_game(&object, _object_type_weapon, 1, 0);
    renderer.frame_index = 2;
    printf("picked up %d\n", object_hidden(&object, 0, &model));
    return 0;
}
"""


def between(path, first, last, more=0):
    """a source's text from first up to last (and more characters after)"""
    text = (Path(__file__).resolve().parents[2] / path).read_text(encoding="latin-1")
    start = text.index(first)
    return text[start:text.index(last, start) + more]


@NEEDS_COMPILER
class HiddenObjectTests(unittest.TestCase):
    def test_the_box_is_where_the_object_is_drawn(self):
        """the program may draw an object elsewhere than the game has it (between
        two physics steps: object_motion, which may be looked up only when it is
        drawn: object_motion_found), or larger than its vertices are stored
        (scale_shift). Its box has to be there and as large, or one in sight could
        be left out; two changes that git merges without a conflict can miss that"""
        render = "port/n64/src/n64_render.c"
        program = (Path(__file__).resolve().parents[2] / render).read_text(encoding="latin-1")
        box = between(render, "static int object_box(", "\n}")
        if "object_motion" in program:
            with self.subTest("moved"):
                self.assertTrue("moved_node(" in box, "object_box has to take each node's matrix as it is drawn "
                                                      "(moved_node, where object_motion is set)")
        if "object_motion_found" in program:
            with self.subTest("looked up"):
                self.assertTrue("object_motion_found();" in box and
                                box.index("object_motion") == box.index("object_motion_found();"),
                                "object_box has to look the motion up (object_motion_found) before it asks for object_motion")
        if "scale_shift" in program:
            with self.subTest("stored smaller"):
                self.assertTrue("scale_shift" in box, "object_box has to be as large as the model is drawn (scale_shift)")

    def test_a_model_stored_smaller_has_the_box_it_is_drawn_in(self):
        """model_boxes: two models of the same vertices, one of them stored at an
        eighth of its size; each of two nodes"""
        points = ((-64, 0, 32), (640, 128, 32), (0, -256, -32), (16, 16, 16))
        vertices = b"".join(struct.pack(">4h", *point, 0) for pair in (0, 2) for point in points[pair:pair + 2] + points[:2])
        header = bytearray(64)
        struct.pack_into(">H", header, 10, 2)
        for at, offset in ((28, 64), (44, 64 + 2 * 40), (48, 64 + 2 * 40 + 12)):
            struct.pack_into(">I", header, at, offset)
        models = b"".join(struct.pack(">HBBHHHH16sIIHH", tag, 2, 1, 0, shift, 0, 1, b"stored", len(vertices), 0, 0, 0)
                          for tag, shift in ((5, 0), (9, 3)))
        batch = struct.pack(">hHBBHI", 0, 0, 2, 2, 0, 0)
        segments = struct.pack(">BBBBI", 0, 0, 2, 0, 0) + struct.pack(">BBBBI", 1, 0, 2, 0, 1)
        with tempfile.TemporaryDirectory() as folder:
            for path, data in (("levels/made.mdl", bytes(header) + models + batch + segments), ("mdl/stored.bin", vertices)):
                (Path(folder) / path).parent.mkdir()
                (Path(folder) / path).write_bytes(data)
            boxes = model_boxes(folder, "made")
        as_stored = [[-64, 0, 32, 640, 128, 32], [0, -256, -32, 16, 16, 16]]
        for tag, size in ((5, 1), (9, 8)):
            self.assertEqual(boxes[tag], [[v * size / MODEL_SCALE for v in box] for box in as_stored])

    def test_what_a_piece_may_hide(self):
        """object_hidden, an object of each type wholly in a piece that is not
        seen: left out are scenery, devices and what lies on the ground; never a
        body, a vehicle, a projectile, what a unit holds, or anything of an
        online game, whose objects do not say what they are"""
        render, game = "port/n64/src/n64_render.c", "port/n64/game/n64_render_game.c"
        header = "source/objects/object_types.h"
        types = between(header, "_object_type_biped", "NUMBER_OF_OBJECT_TYPES")
        names = [name.split("=")[0].strip().replace("_object_type_", "") for name in types.split(",") if name.strip()]
        source = HIDDEN
        for name, text in (
                ("object", between("port/n64/src/n64.h", "struct n64_object\n", "\n\n", 0)),
                ("sight", between(render, "struct level_sight\n", "};", 2) + between(render, "struct sight_objects\n", "static inline")),
                ("parts", between(render, "static inline int sight_words(", "/* A packed row") +
                 between(render, "static inline int in_sight(", "\n}", 2)),
                ("hidden", between(render, "static int in_piece(", "\n}", 2) + between(render, "static int object_hidden(", "\n}", 2)),
                ("types", types + "TYPES, " + between(header, "_object_mask_scenery =", "_object_mask_sound_scenery") +
                 between(header, "_object_mask_device =", "_object_mask_machine")),
                ("made", between(game, "n64->lowest =", "\n\t\t}\n")),
                ("game", between(game, "switch (type)\n\t\t{\n\t\tcase _object_type_biped:\n\t\tcase _object_type_vehicle:",
                                 "n64->head_node = -1;")),
                ("online", between("port/n64/src/n64_online.c", "memset(&o->n64, 0", "o->n64.node_count"))):
            source = source.replace(f"@{name}@", text)
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "hidden.c").write_text(source, encoding="latin-1")
            subprocess.run([os.environ.get("CC", "cc"), "-w", "-o", f"{folder}/hidden", f"{folder}/hidden.c", "-lm"], check=True)
            lines = subprocess.run([f"{folder}/hidden"], check=True, capture_output=True, text=True).stdout.splitlines()
        self.assertEqual(lines[-2:], ["lying 1", "picked up 0"])
        lines = lines[:-2]
        self.assertEqual(len(lines), (len(names) + 1) * 4)
        left_out = set()
        for line in lines:
            kind, held, hidden = map(int, line.split())
            if hidden:
                left_out.add((names + ["online"])[kind] + (" held" if held else ""))
        scenery = {"scenery", "machine", "control", "light_fixture"}
        self.assertEqual(left_out, {"weapon", "equipment", "garbage"} | scenery | {f"{name} held" for name in scenery})


def level_file(batches=70, materials=((3, 0), (4, 2))):
    """a converted level (level.py LevelBuilder.write) of small batches"""
    records, vertices, strips = b"", b"", b""
    for i in range(batches):
        records += struct.pack(">HBBII6h", i % len(materials), 4, 2, len(vertices) // 32, len(strips), i, 0, 0, i + 64, 64, 64)
        for x in (i, i + 64):
            vertices += struct.pack(">3hH3hHII2h2h", x, 0, 0, 7, x, 64, 64, 7, i * 5, i * 9, 1, 2, 3, 4)
        strips += struct.pack(">HHI4H", 4, 0, 0, 0, 1, 2, 3)
    offsets = [68]
    for size in (4 * len(materials), len(records), len(vertices)):
        offsets.append(offsets[-1] + size + 15 & ~15)
    material_at, batches_at, vertices_at, strips_at = offsets
    out = struct.pack(">4sIf4H8IIHxxI", b"H64L", 4, 1 / 64, 0, len(materials), 0, batches, 68, material_at, 68, batches_at,
                      vertices_at, len(vertices), strips_at, len(strips), 68, 0, 0)
    for at, part in zip(offsets, (b"".join(struct.pack(">hH", *m) for m in materials), records, vertices, strips)):
        out += bytes(at - len(out)) + part
    return out


def words_turned(data, size, first=0, last=None):
    """numbers of size bytes in this computer's order for the N64's"""
    last = len(data) if last is None else last
    if sys.byteorder == "little":
        data[first:last] = b"".join(bytes(data[i:i + size][::-1]) for i in range(first, last, size))


def level_here(data):
    """a level's file as a program on this computer reads it"""
    data, (material_at,), parts = bytearray(data), struct.unpack_from(">I", data, 24), struct.unpack_from(">5I", data, 32)
    materials, _, _ = struct.unpack_from(">3H", data, 14)
    batches_at, vertices_at, _, strips_at, _ = parts
    words_turned(data, 2, material_at, material_at + materials * 4)
    words_turned(data, 4, batches_at)
    words_turned(data, 2, 12, 20)
    words_turned(data, 4, 4, 12)
    words_turned(data, 4, 20, 60)
    words_turned(data, 2, 60, 64)
    return bytes(data)


def table_here(table, damage=None):
    """a table (version 2 or 3) as a program on this computer reads it, with
    (place, form, value) written into it first"""
    data = bytearray(table)
    if damage:
        struct.pack_into(damage[1], data, damage[0], damage[2])
    version, = struct.unpack_from(">H", table, 4)
    cells, (count, size, packed_bytes) = struct.unpack_from(">3H", table, 36), struct.unpack_from(">3H", table, 42)
    total = cells[0] * cells[1] * cells[2]
    rows = 48 + total + (total % 2 if version == 3 else 0)
    part = rows + (packed_bytes if version == 3 else count * size) + 3 & ~3
    pieces, _, object_rows, _ = struct.unpack_from(">4H", table, part)
    boxes = part + 28 + (total + 31) // 32 * 4
    last = boxes + 12 * pieces + 6 * table[part + 20] * table[part + 21] + (total + 31) // 32 * 2
    for number, first, end in ((2, 4, 8), (4, 8, 36), (2, 36, 48), (2, part, part + 8), (4, part + 8, part + 20),
                               (2, part + 22, part + 24), (4, part + 24, boxes), (2, boxes, last)) + \
            (((2, rows, rows + 2 * count), (2, last, last + 2 * object_rows)) if version == 3 else ()):
        words_turned(data, number, first, end)
    return bytes(data)


# what the reader's program has around n64_render.c's own code
READER = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define MAXIMUM_VIEWS 4
@level@
struct n64_view { short eye_open; };
@sight@
static struct { struct level_header *header; struct level_batch *batches; struct level_material *materials; void *vertices;
    uint8_t *indices; struct level_sight *sight; const struct sight_objects *objects; const uint8_t *objects_seen;
    uint8_t *object_pieces; uint8_t *sight_rows; @place@ } level;
static struct { int view_count; float eye[3]; } renderer;
@parts@
@reader@
@row@
static uint8_t *file(const char *path, long *size)
{
    FILE *f = fopen(path, "rb");
    uint8_t *data;

    fseek(f, 0, SEEK_END);
    data = malloc(*size = ftell(f));
    rewind(f);
    if (fread(data, 1, *size, f) != (size_t)*size)
        exit(3);
    fclose(f);
    return data;
}
static void show(const uint8_t *row, int bytes)
{
    printf(row ? " " : " -");
    for (int i = 0; row && i < bytes; i++)
        printf("%02x", row[i]);
}
/* <level> <table> <eyes: three floats and an int, open, each> */
int main(int argc, char **argv)
{
    long size, stored, eyes;
    uint8_t *data = file(argv[1], &size), *places = file(argv[3], &eyes);
    struct level_sight *sight = (struct level_sight *)file(argv[2], &stored);

    level.header = (struct level_header *)data;
    level.materials = (struct level_material *)(data + level.header->materials_offset);
    level.batches = (struct level_batch *)(data + level.header->batches_offset);
    level.vertices = data + level.header->vertices_offset;
    level.indices = data + level.header->indices_offset;
    printf("%08x\n", (unsigned)level_check());
    if (!level_sight_fits(sight, stored))
        return !puts("refused");
    level.sight = sight;
    if (sight->version == 3)
        level.sight_rows = calloc(MAXIMUM_VIEWS, sight->row_bytes + level.objects->row_bytes);
    for (long i = 0; i < eyes / 16; i++)
    {
        struct n64_view view;
        const uint8_t *row;

        /* (each view has its own place, and stays in a cell for two pictures) */
        memcpy(renderer.eye, places + i * 16, 12);
        view.eye_open = *(int32_t *)(places + i * 16 + 12);
        renderer.view_count = i / 2 % MAXIMUM_VIEWS + 1;
        level.objects_seen = NULL;
        row = level_sight_row(&view);
        show(row, sight->row_bytes);
        show(level.objects_seen, level.objects->row_bytes);
        puts("");
    }
    return 0;
}
"""


# what the eye's tests have around n64_render_game.c's own code
EYES = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define long int
#define LONG_MAX 0x7FFFFFFF
#define NONE -1
#define TRUE 1
#define FALSE 0
#define MAXIMUM_WINDOWS 4
#define NUMBEROF(array) (sizeof(array) / sizeof(array[0]))
#define BSP_FLAGGED_INDEX(value) ((long)(value))
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)*(block) + (index))
#define LEAF(i) (int)(0x80000000u | (i))
typedef int boolean;
typedef struct { struct { float i, j, k; } n; float d; } real_plane3d;
@node@
struct bsp3d { void *nodes, *planes; };
struct collision_bsp { struct bsp3d bsp3d; };
struct structure_leaf { short cluster_index; };
struct structure_bsp { void *leaves; };
static struct collision_bsp collision;
static struct structure_bsp structure;
static short bsp_index;
static struct bsp3d *global_bsp3d_get(void) { return &collision.bsp3d; }
static struct collision_bsp *global_collision_bsp_get(void) { return &collision; }
static struct structure_bsp *global_structure_bsp_get(void) { return &structure; }
static short global_structure_bsp_index_get(void) { return bsp_index; }
@place@
@reach@
@open@
static real_plane3d planes[2048];
static struct bsp3d_node nodes[2048];
static struct structure_leaf leaves[2048];
static int node_count, leaf_count;
static float middle;

static float chance(float low, float high)
{
    static unsigned state = 12345;

    state = state * 1664525u + 1013904223u;
    return low + (high - low) * (state >> 8) * (1.f / 16777216.f);
}

/* a level of random planes; one leaf in six is solid */
static int make_node(int depth)
{
    int node = node_count;
    float length, n[3];

    if (!depth)
    {
        if (chance(0, 6) < 1)
            return NONE;
        leaves[leaf_count].cluster_index = leaf_count % 50;
        return LEAF(leaf_count++);
    }
    node_count++;
    for (int k = 0; k < 3; k++)
        n[k] = chance(-1, 1);
    length = sqrtf(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
    planes[node].n.i = n[0] /= length;
    planes[node].n.j = n[1] /= length;
    planes[node].n.k = n[2] /= length;
    planes[node].d = (n[0] + n[1] + n[2]) * middle + chance(-8, 8);
    nodes[node].plane_designator = node;
    nodes[node].children[0] = make_node(depth - 1);
    nodes[node].children[1] = make_node(depth - 1);
    return node;
}

static float distance(int node, const float *eye)
{
    return eye[0] * planes[node].n.i + eye[1] * planes[node].n.j + eye[2] * planes[node].n.k - planes[node].d;
}

static int plain_cluster(const float *eye)
{
    int node = 0;

    while (node >= 0)
        node = nodes[node].children[distance(node, eye) >= 0.f];
    return node == NONE ? NONE : leaves[node & LONG_MAX].cluster_index;
}

static int plain_open(int node, const float *eye)
{
    float d;

    if (node < 0)
        return node != NONE;
    d = distance(node, eye);
    return (d <= -NEAR_REACH || plain_open(nodes[node].children[1], eye)) && (d >= NEAR_REACH || plain_open(nodes[node].children[0], eye));
}

/* the tool's own rule (sight_table.c), on the same level in its form */
#define planes tool_planes
#define nodes tool_nodes
static float planes[2048][4];
static int nodes[2048][3];
@asked@
#undef planes
#undef nodes

/* a solid leaf is within reach of the eye, by the planes of its way */
static int within(int node, const float *eye, float reach)
{
    float d;

    if (node < 0)
        return node == NONE;
    d = distance(node, eye);
    return (d > -reach && within(nodes[node].children[1], eye, reach)) || (d < reach && within(nodes[node].children[0], eye, reach));
}

/* boxes at random places of random levels: eyes in a box that the tool leaves
out and the game asks for (its corners and some within); points nearer than
.107 to the solid that the tool does not leave out; the boxes left out */
static void boxes(void)
{
    int wrong = 0, missed = 0, left_out = 0, points = 0;

    for (int i = 0; i < 400000; i++)
    {
        float centre[3], half[3];

        if (i % 2000 == 0)
        {
            node_count = leaf_count = 0;
            make_node(10);
            for (int n = 0; n < node_count; n++)
            {
                memcpy(tool_planes[n], &planes[n], sizeof(tool_planes[n]));
                tool_nodes[n][0] = n;
                tool_nodes[n][1] = nodes[n].children[0];
                tool_nodes[n][2] = nodes[n].children[1];
            }
        }
        for (int k = 0; k < 3; k++)
        {
            centre[k] = chance(-8, 8);
            half[k] = i % 4 ? chance(0, .12f) : 0.f;
        }
        if (!not_asked(centre, half, 0))
        {
            missed += i % 4 == 0 && within(0, centre, .107f);
            continue;
        }
        left_out += i % 4 != 0;
        points += i % 4 == 0;
        for (int n = 0; n < 24; n++)
        {
            struct eye_place place = {0};
            float eye[3];

            for (int k = 0; k < 3; k++)
                eye[k] = centre[k] + half[k] * (n < 8 ? (n >> k & 1) * 2 - 1 : chance(-1, 1));
            wrong += eye_open(&place, eye);
        }
    }
    printf("%d %d %d %d\n", wrong, missed, left_out, points);
}

/* eyes that go through the level in small steps: with the answers that are kept,
and without: how many are not the same, and how many of the walks were left out */
static void go(float where, float step)
{
    struct eye_place place = {0};
    float eye[3] = {where, where, where}, way[3] = {0};
    int wrong = 0, kept = 0, clusters = 0, open = 0, last = NONE;

    middle = where;
    for (int i = 0; i < 200000; i++)
    {
        float before[3] = {place.eye[0], place.eye[1], place.eye[2]};
        int cluster, is_open;

        /* (another level under the same eye, as in the campaign) */
        if (i % 1000 == 0)
        {
            node_count = leaf_count = 0;
            make_node(10);
            bsp_index++;
        }
        if (i % 50 == 0)
            for (int k = 0; k < 3; k++)
                way[k] = chance(-step, step) * (i / 50 % 3 != 0);
        for (int k = 0; k < 3; k++)
        {
            eye[k] += way[k];
            if (fabsf(eye[k] - where) > 8.f)
                way[k] = -way[k];
        }
        cluster = eye_cluster(&place, eye);
        is_open = eye_open(&place, eye);
        wrong += cluster != plain_cluster(eye) || is_open != plain_open(0, eye);
        kept += !memcmp(before, place.eye, sizeof(before));
        clusters += cluster != last;
        open += is_open;
        last = cluster;
    }
    printf("%d %d %d %d\n", wrong, kept, clusters, open);
}

/* one step beside a plane, or beside NEAR_REACH from it, as short as the numbers
allow */
static void step_beside(float where)
{
    int wrong = 0, kept = 0, clusters = 0, open = 0;

    middle = where;
    for (int i = 0; i < 200000; i++)
    {
        struct eye_place place = {0};
        float eye[3], beside, digit = where * (1.f / 8388608.f) + 1e-6f;
        int cluster, is_open;

        node_count = leaf_count = 0;
        make_node(1);
        for (int k = 0; k < 3; k++)
            eye[k] = where + chance(-8, 8);
        beside = distance(0, eye) + (i % 3 - 1) * NEAR_REACH + chance(-8, 8) * digit;
        eye[0] -= beside * planes[0].n.i;
        eye[1] -= beside * planes[0].n.j;
        eye[2] -= beside * planes[0].n.k;
        cluster = eye_cluster(&place, eye);
        eye_open(&place, eye);
        for (int k = 0; k < 3; k++)
            eye[k] += chance(-4, 4) * digit;
        beside = place.eye[0];
        clusters += plain_cluster(eye) != cluster;
        cluster = eye_cluster(&place, eye);
        is_open = eye_open(&place, eye);
        wrong += cluster != plain_cluster(eye) || is_open != plain_open(0, eye);
        kept += beside == place.eye[0];
        open += is_open;
    }
    printf("%d %d %d %d\n", wrong, kept, clusters, open);
}

int main(int argc, char **argv)
{
    collision.bsp3d.nodes = nodes;
    collision.bsp3d.planes = planes;
    structure.leaves = leaves;
    if (argc == 1)
    {
        /* (beside the origin a step may be shorter than a distance's last digit) */
        struct eye_place place = {0};
        float eye[3] = {0, 0, 0};

        planes[0] = (real_plane3d){ { 1, 0, 0 }, -(NEAR_REACH - 0x1p-27f) };
        nodes[0] = (struct bsp3d_node){ 0, { NONE, LEAF(0) } };
        eye_cluster(&place, eye);
        eye_open(&place, eye);
        eye[0] = 0x1.4p-28f;
        eye_cluster(&place, eye);
        if (eye_open(&place, eye) != plain_open(0, eye))
            return 1;
        go(0.f, .01f);
        go(100.f, .1f);
        go(16384.f, .003f);
        step_beside(100.f);
        step_beside(16384.f);
        return 0;
    }
    if (argc == 2)
    {
        boxes();
        return 0;
    }
    /* a wall at x = 0 up to y = 5, open air past it */
    planes[0] = (real_plane3d){ { 0, 1, 0 }, 5 };
    planes[1] = (real_plane3d){ { 1, 0, 0 }, 0 };
    nodes[0] = (struct bsp3d_node){ 0, { 1, LEAF(0) } };
    nodes[1] = (struct bsp3d_node){ 1, { NONE, LEAF(1) } };
    for (int i = 1; i + 1 < argc; i += 2)
    {
        float point[3] = { atof(argv[i]), atof(argv[i + 1]), 0 };
        struct eye_place place = {0};

        eye_cluster(&place, point);
        printf("%d", eye_open(&place, point));
    }
    return 0;
}
"""


@NEEDS_COMPILER
class EyeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        game, tool, source = "port/n64/game/n64_render_game.c", "tools/n64/level_sight/sight_table.c", EYES
        for name, text in (("node", between("source/physics/bsp3d.h", "struct bsp3d_node\n{\n\tlong", "};", 2)),
                           ("place", between(game, "static struct eye_place\n", "MAXIMUM_WINDOWS];", 17)),
                           ("reach", between(game, "#define NEAR_REACH", "\n", 1)),
                           ("asked", between(tool, "#define NEAR_SOLID", "\n", 1) +
                            between(tool, "static int not_asked(", "static void triangle_box(")),
                           ("open", between(game, "static inline float eye_room(", "static void render_frame_begin("))):
            source = source.replace(f"@{name}@", text)
        (Path(cls.folder.name) / "eyes.c").write_text(source, encoding="latin-1")
        subprocess.run([os.environ.get("CC", "cc"), "-O1", "-w", "-ffp-contract=off", "-o", f"{cls.folder.name}/eyes",
                        f"{cls.folder.name}/eyes.c", "-lm"], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def run_it(self, *values):
        return subprocess.run([f"{self.folder.name}/eyes", *map(str, values)], check=True, capture_output=True, text=True).stdout

    def test_an_eye_in_open_air(self):
        """the table is asked only for an eye that has open air around it as far
        as the near plane's corners reach (eye_open)"""
        places = [(x, y) for x in (-3, -0.1, 0.05, 0.1, 0.12, 2) for y in (0, 4.85, 4.95, 5.05, 5.15, 9)]
        made = self.run_it(*(value for place in places for value in place))
        self.assertEqual(made, "".join(str(int(y > 5.11 or x > 0.11)) for x, y in places))

    def test_a_place_that_the_tool_leaves_out(self):
        """the tool's rule for a whole box (not_asked) against the game's for an
        eye: it leaves out no box with an eye that the game asks for, and no
        point near the solid stays in"""
        wrong, missed, boxes, points = map(int, self.run_it("boxes").split())
        self.assertEqual((wrong, missed), (0, 0))
        self.assertGreater(boxes, 1000)
        self.assertGreater(points, 1000)

    def test_the_answers_that_are_kept(self):
        """an eye's cluster and whether it stands free are kept while it is near
        (eye_places): they are the ones of a walk from the top at each step, also
        far from the origin, where a distance has few digits"""
        for line in self.run_it().splitlines():
            wrong, kept, clusters, is_open = map(int, line.split())
            self.assertEqual(wrong, 0)
            self.assertGreater(kept, 60000)
            self.assertGreater(clusters, 100)
            self.assertGreater(is_open, 1000)


@NEEDS_COMPILER
class GameReaderTests(unittest.TestCase):
    """the game's own code for a table (n64_render.c), built for this computer"""
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        render, source = "port/n64/src/n64_render.c", READER
        for name, text in (
                ("level", between(render, "struct level_header\n", "};", 2) + between(render, "struct level_material\n", "};", 2) +
                 between(render, "struct level_batch\n", "packed));", 9)),
                ("sight", between(render, "struct level_sight\n", "};", 2) + between(render, "struct sight_objects\n", "static inline")),
                ("parts", between(render, "static inline int sight_words(", "/* A packed row")),
                ("reader", between(render, "static __attribute__((cold)) void sight_unpack(", "/* (a slot an object")),
                ("place", between(render, "struct sight_place {", ";\n", 1).replace("\n", " ")),
                ("row", between(render, "static __attribute__((cold, noinline)) void find_sight_rows(", "/* whether a row has"))):
            source = source.replace(f"@{name}@", text)
        (Path(cls.folder.name) / "reader.c").write_text(source, encoding="latin-1")
        subprocess.run([os.environ.get("CC", "cc"), "-w", "-fno-strict-aliasing", "-o", f"{cls.folder.name}/reader",
                        f"{cls.folder.name}/reader.c"], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def read(self, level_data, table, eyes=()):
        """(the level's check, None if the game refuses the table, or by eye the
        rows it finds)"""
        names = [f"{self.folder.name}/{name}" for name in ("level", "table", "eyes")]
        for name, data in zip(names, (level_here(level_data), table, b"".join(struct.pack("=3fi", *eye, is_open) for eye, is_open in eyes))):
            Path(name).write_bytes(data)
        check, *lines = subprocess.run([f"{self.folder.name}/reader", *names], check=True, capture_output=True, text=True).stdout.splitlines()
        rows = [tuple(None if row == "-" else bytes.fromhex(row) for row in line.split()) for line in lines if line != "refused"]
        return int(check, 16), None if lines == ["refused"] else [row if row[0] is not None else None for row in rows]

    def test_the_rows(self):
        """for an eye anywhere in each cell, and out of the grid, the game finds
        the tool's row, from the packed file too; for one that is not in open air
        none"""
        data = level_file()
        whole, _ = scattered_table(Level(data).check())
        cells = struct.unpack_from(">3H", whole, 36)
        origin, per_unit, chance = struct.unpack_from(">3f", whole, 12), struct.unpack_from(">3f", whole, 24), random.Random(8)
        eyes = []
        # (four views that go about in small steps, two pictures of each in turn)
        walkers = [[chance.uniform(0, count) for count in cells] for _ in range(4)]
        for _ in range(500):
            for walker in walkers:
                for _ in range(2):
                    walker[:] = [min(max(value + chance.uniform(-0.3, 0.3), -0.5), count + 0.5) for value, count in zip(walker, cells)]
                    eyes.append(([origin[k] + walker[k] / per_unit[k] for k in range(3)], 1))
        for cell in itertools.product(*(range(-1, count + 1) for count in cells)):
            eye = [origin[k] + (cell[k] + chance.uniform(0.01, 0.99)) / per_unit[k] for k in range(3)]
            eyes += [(eye, 1), (eye, chance.random() < 0.9)]
        expected = [rows_at(whole, eye) if is_open else None for eye, is_open in eyes]
        self.assertGreater(len({row for row in expected if row}), 50)
        self.assertTrue(any(row and row[1] is None for row in expected))
        for table in (whole, packed(whole)):
            check, rows = self.read(data, table_here(table), eyes)
            self.assertEqual(check, Level(data).check())
            self.assertEqual(rows, expected)

    def test_only_its_own_level(self):
        """a table is of no use to a level that differs in anything that may show
        what it hides; what cannot does not count"""
        data = level_file()
        level_read, (materials,) = Level(data), struct.unpack_from(">I", data, 24)
        vertices, _, strips = struct.unpack_from(">3I", data, 36)
        whole, _ = scattered_table(level_read.check())

        def changed(at, form, value):
            other = bytearray(data)
            struct.pack_into(form, other, at, struct.unpack_from(form, data, at)[0] + value)
            return bytes(other)

        for name, other, same in (
                ("nothing", data, True),
                ("a batch's box", changed(level_read.batches + 24 * 69 + 12, ">h", 1), False),
                ("a material seen through", changed(materials + 2, ">H", 1), False),
                ("a material seen from one side", changed(materials + 4 + 2, ">H", -2), False),
                *((f"a vertex's {'xyz'[k]}", changed(vertices + 32 * pair + 8 * second + 2 * k, ">h", 192), False)
                  for pair in (0, 139) for second in (0, 1) for k in range(3)),
                ("a triangle", changed(strips + 16 * 69 + 8 + 6, ">H", -2), False),
                ("another texture", changed(materials, ">h", 1), True),
                ("a vertex's light", changed(vertices + 32 * 9 + 16, ">I", 1), True),
                ("a vertex's place in the texture", changed(vertices + 32 * 9 + 24, ">h", 1), True)):
            with self.subTest(name):
                self.assertEqual(fits(whole, Level(other)), same)
                check, rows = self.read(other, table_here(packed(whole)))
                self.assertEqual((check, rows is not None), (Level(other).check(), same))
        everything = bytearray(data)
        for at in range(vertices, strips, 8):
            if (at - vertices) % 32 < 16:
                struct.pack_into(">h", everything, at, struct.unpack_from(">h", data, at)[0] + 192)
        self.assertFalse(fits(whole, Level(bytes(everything))))

    def test_a_damaged_file(self):
        """what would lead the game out of the file is refused"""
        data = level_file()
        whole, objects = scattered_table(Level(data).check())
        part, squares = len(whole) - len(objects), 28 + 4 * 38 + 3 * 12
        self.assertIsNone(self.read(data, table_here(whole) + bytes(4))[1])
        for table in (whole, packed(whole)):
            self.assertIsNone(self.read(data, table_here(table)[:-1])[1])
            for damage in ((48 + 100, ">B", 21), (40, ">H", 65535), (4, ">H", 4), (44, ">H", 10)):
                with self.subTest(damage):
                    self.assertIsNone(self.read(data, table_here(table, damage))[1])
        # (more far hills than a row has bits; a cell more with a row; the rows before some cells; a square's bit)
        for damage in ((part + 22, ">H", 5), (part + 28 + 4 * 36 + 3, ">B", 255), (part + squares + 12 + 2 * 20, ">H", 9999), (part + squares + 4, ">H", 4)):
            with self.subTest(damage):
                self.assertIsNone(self.read(data, table_here(whole, damage))[1])


DISTANCE = """
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static int voxel_count[3];
static void *allocate(size_t size) { return calloc(size + 16, 1); }
%s
/* the larger of the axes' ways to the nearest 0, looked for one after the other */
static int slow(const uint8_t *field, int x, int y, int z)
{
	int best = 250;

	for (int a = 0, i = 0; a < voxel_count[0]; a++)
		for (int b = 0; b < voxel_count[1]; b++)
			for (int c = 0; c < voxel_count[2]; c++, i++)
			{
				int far = abs(a - x) > abs(b - y) ? abs(a - x) : abs(b - y);

				far = far > abs(c - z) ? far : abs(c - z);
				if (!field[i] && far < best)
					best = far;
			}
	return best;
}
int main(void)
{
	long places = 0, wrong = 0;
	unsigned random = 1;

	for (int n = 0; n < 200; n++)
	{
		int shape = n %% 3, few = 1 + n %% 7 * 40;
		uint8_t *field, *made;

		for (int k = 0; k < 3; k++)
			voxel_count[k] = 1 + (random = random * 1103515245 + 12345) / 65536 %% (shape == k ? 300 : n %% 2 ? 2 : 6);
		field = allocate(voxel_count[0] * voxel_count[1] * voxel_count[2]);
		made = allocate(voxel_count[0] * voxel_count[1] * voxel_count[2]);
		for (int i = 0; i < voxel_count[0] * voxel_count[1] * voxel_count[2]; i++)
			made[i] = field[i] = (random = random * 1103515245 + 12345) / 65536 %% few ? 255 : 0;
		spread_distance(made);
		for (int x = 0, i = 0; x < voxel_count[0]; x++)
			for (int y = 0; y < voxel_count[1]; y++)
				for (int z = 0; z < voxel_count[2]; z++, i++, places++)
					wrong += made[i] != slow(field, x, y, z);
		free(field);
		free(made);
	}
	/* lines far longer than the most that is looked for, a 0 at one end */
	for (int n = 0; n < 6; n++)
	{
		uint8_t *field = allocate(2400), *made = allocate(2400);

		for (int k = 0; k < 3; k++)
			voxel_count[k] = k == n / 2 ? 600 : 2;
		memset(field, 255, 2400);
		field[n %% 2 ? 2399 : 0] = 0;
		memcpy(made, field, 2400);
		spread_distance(made);
		for (int x = 0, i = 0; x < voxel_count[0]; x++)
			for (int y = 0; y < voxel_count[1]; y++)
				for (int z = 0; z < voxel_count[2]; z++, i++)
					wrong += made[i] != slow(field, x, y, z);
		free(field);
		free(made);
	}
	printf("%%d %%ld", places > 50000, wrong);
	return 0;
}
"""


@NEEDS_COMPILER
class DistanceTests(unittest.TestCase):
    def test_the_distance_to_the_nearest(self):
        source = TOOL.read_text()
        first = source.index("static void spread_line(")
        last = source.index("\n}\n", source.index("static void spread_distance(")) + 3
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "distance.c").write_text(DISTANCE % source[first:last])
            subprocess.run([os.environ.get("CC", "cc"), "-O2", "-w", "-o", f"{folder}/distance", f"{folder}/distance.c"], check=True)
            made = subprocess.run([f"{folder}/distance"], check=True, capture_output=True, text=True)
        self.assertEqual(made.stdout, "1 0")


def level_of(batches):
    """a converted level: (its material's flags, its triangles) by batch"""
    records, vertices, strips = b"", b"", b""
    for i, (_, triangles) in enumerate(batches):
        records += struct.pack(">HBBII6h", i, 3 * len(triangles), len(triangles), len(vertices) // 32, len(strips), *[0] * 6)
        points = [point for triangle in triangles for point in triangle]
        for a, b in zip(points[::2], points[1::2] + [(0, 0, 0)]):
            vertices += struct.pack(">3hH3hH16x", *a, 0, *b, 0)
        for k in range(len(triangles)):
            strips += struct.pack(">HHI4H", 3, k + 1 < len(triangles), 0, 3 * k, 3 * k + 1, 3 * k + 2, 0)
    materials = b"".join(struct.pack(">hH", 0, flags) for flags, _ in batches)
    at = [68, 68 + len(materials)]
    at += [at[1] + len(records), at[1] + len(records) + len(vertices)]
    return Level(struct.pack(">4sIf4H8I16x", b"H64L", 4, 1 / 64, 0, len(batches), 0, len(batches), 68, at[0], 68, at[1], at[2],
                             len(vertices), at[3], len(strips)) + materials + records + vertices + strips)


class CarryTests(unittest.TestCase):
    """a table for the same level cut into other batches"""
    OPAQUE, GLASS = 0, MATERIAL_TRANSPARENT

    def triangle(self, number, turn=0):
        points = [(number, 0, 0), (number, 640, 0), (number, 0, 640)]
        return points[turn:] + points[:turn]

    # (the head, one cell in the words, its place, its row; no pieces, no ground)
    OBJECTS = struct.pack(">4H3f2B6xIHB", 0, 0, 1, 1, 0, 0, 1, 0, 0, 1 << 30, 0, 0x80)

    def table(self, level, *rows, part=b""):
        """by cell the batches that are seen from it"""
        size = (level.batch_count + 7) // 8
        out = struct.pack(">4s2HI6f3H2H2x", b"H64V", 2 if part else 1, level.batch_count, level.check(), *[0.0] * 3, *[0.5] * 3,
                          len(rows) + 1, 1, 1, len(rows), size) + bytes([0, *range(1, len(rows) + 1)])
        for seen in rows:
            out += sum(1 << size * 8 - 1 - batch for batch in seen).to_bytes(size, "big")
        return out + (bytes(-len(out) % 4) + part if part else b"")

    def rows(self, table):
        size, = struct.unpack_from(">H", table, 44)
        first = 48 + struct.unpack_from(">H", table, 36)[0]
        return [{b for b in range(size * 8) if table[at + b // 8] & 0x80 >> b % 8} for at in range(first, table_end(table), size)]

    def setUp(self):
        t = self.triangle
        self.batches = [(self.OPAQUE, [t(0), t(1)]), (self.OPAQUE, [t(2), t(3)]), (self.GLASS, [t(4), t(5)])] + \
            [(self.OPAQUE, [t(10 + i)]) for i in range(6)]
        self.old = level_of(self.batches)
        self.made = self.table(self.old, {0, 4}, {1, 2, 8}, part=self.OBJECTS)

    def test_the_same_level_has_the_same_table(self):
        self.assertEqual(carried(self.made, self.old, self.old)[0], self.made)
        # (one triangle in two batches, of which only one is seen)
        for flags in self.OPAQUE, self.GLASS:
            level = level_of([*self.batches, (flags, [self.triangle(0), self.triangle(20)])])
            for seen in {0}, {9}:
                made = self.table(level, seen)
                self.assertEqual(carried(made, level, level)[0], made)

    def test_a_batch_is_seen_where_a_triangle_of_it_is(self):
        t = self.triangle
        new = level_of([(self.OPAQUE, [t(3, 1), t(10, 2)]), (self.OPAQUE, [t(2), t(0)]), (self.OPAQUE, [t(1)]),
                        (self.OPAQUE, [t(11), t(12), t(13), t(14)]), (self.GLASS, [t(5)]), (self.GLASS, [t(4)]),
                        (self.OPAQUE, [t(15)])] + [(self.GLASS, [t(5)])] * 3)
        table, sources = carried(self.made, self.old, new)
        self.assertEqual(self.rows(table), [{1, 2, 3}, {0, 1, 4, 5, 6, 7, 8, 9}])
        self.assertEqual(sources, [[1, 3], [0, 1], [0], [4, 5, 6, 7], [2], [2], [8], [2], [2], [2]])
        self.assertTrue(fits(table, new) and not fits(table, self.old))
        self.assertEqual(table[12:44] + table[48:51], self.made[12:44] + self.made[48:51])
        self.assertEqual((table_end(table) % 4 != 0, table[(table_end(table) + 3) & ~3:]), (True, self.OBJECTS))

    def test_a_triangle_of_two_batches_is_seen_where_one_is(self):
        t = self.triangle
        level = level_of([*self.batches, (self.OPAQUE, [t(0), t(20)])])
        new = level_of([(self.OPAQUE, [t(1)]), (self.OPAQUE, [t(0)]), (self.OPAQUE, [t(20), t(0)]), *self.batches[1:]])
        self.assertEqual(self.rows(carried(self.table(level, {0}, {9}, {4}), level, new)[0]), [{0, 1}, {1, 2}, {6}])

    def test_a_table_that_is_cut_off_is_not_carried(self):
        for table in self.made, self.table(self.old, {0}, {1}):
            self.assertEqual([length for length in range(len(table) + 1) if is_whole(table[:length])], [len(table)])
            with self.assertRaisesRegex(ValueError, "cut off"):
                carried(table[:-1], self.old, self.old)

    def test_what_is_new_is_drawn(self):
        t = self.triangle
        for more in t(30), [t(4)[0], t(4)[2], t(4)[1]], [(4, 0, 1), *t(4)[1:]]:
            new = level_of([*self.batches[:2], (self.GLASS, [t(4), t(5), more]), *self.batches[3:]])
            table, sources = carried(self.table(self.old, {0}), self.old, new)
            self.assertEqual((self.rows(table), sources[2]), ([{0, 2}], None))

    def test_a_cover_that_is_not_there_refuses(self):
        t = self.triangle
        for changed, said in (([t(0)], "gone"), ([t(0), t(1), t(1)[::-1]], None), ([t(0), t(1)[::-1]], "gone"),
                              ([t(0), [(1, 0, 1), *t(1)[1:]]], "gone")):
            new = level_of([(self.OPAQUE, changed), *self.batches[1:]])
            with self.assertRaisesRegex(ValueError, said) if said else contextlib.nullcontext():
                carried(self.made, self.old, new)
        # (glass hid nothing)
        carried(self.made, self.old, level_of([*self.batches[:2], (self.GLASS, [t(4)]), *self.batches[3:]]))

    def test_another_kind_of_material_refuses(self):
        for batch, flags, refused in ((0, MATERIAL_TRANSPARENT, True), (0, MATERIAL_TWO_SIDED, True), (0, MATERIAL_ALPHA_TEST, True),
                                      (2, 0, True), (2, MATERIAL_TRANSPARENT | MATERIAL_WATER, True), (0, MATERIAL_MIST, True),
                                      (0, MATERIAL_DOUBLE, False), (0, 64, False), (0, MATERIAL_SLIDE, False)):
            changed = list(self.batches)
            changed[batch] = flags, changed[batch][1]
            with self.subTest(batch=batch, flags=flags), \
                    self.assertRaisesRegex(ValueError, "another kind") if refused else contextlib.nullcontext():
                carried(self.made, self.old, level_of(changed))

    def test_only_its_own_level_s_table(self):
        with self.assertRaisesRegex(ValueError, "another conversion"):
            carried(self.made, level_of(self.batches[1:]), self.old)

    def test_the_flags_are_those_that_the_proof_reads(self):
        text = TOOL.read_text()
        numbers, = re.findall(r"FLAGS_NOT_COVER = ([\d| ]+)", text)
        self.assertEqual(level_sight.NOT_COVER, sum(map(int, numbers.split("|"))))
        # (an overlay is no cover)
        self.assertEqual(sorted(set(re.findall(r"batch_flags\[[^&]*& (\w+)", text))), ["FLAGS_NOT_COVER", "FLAG_OVERLAY", "FLAG_TWO_SIDED"])
        self.assertEqual(level_sight.PROOF_FLAGS, level_sight.NOT_COVER | int(*re.findall(r"FLAG_TWO_SIDED = (\d+)", text)))

    def test_the_command(self):
        with tempfile.TemporaryDirectory() as folder:
            old, new, tables, out = (Path(folder, name) for name in ("old", "new", "tables", "out"))
            moved = level_of([(self.OPAQUE, [self.triangle(40)]), *self.batches[1:]])
            for tree, levels in (old, {"a": self.old, "b": self.old}), (new, {"a": level_of(self.batches[::-1]), "b": moved}):
                (tree / "levels").mkdir(parents=True)
                for name, level in levels.items():
                    (tree / "levels" / f"{name}.lvl").write_bytes(level.data)
            tables.mkdir()
            for name in "abc":
                (tables / f"{name}.vis").write_bytes(self.made)
            with contextlib.redirect_stdout(io.StringIO()) as said:
                self.assertFalse(level_sight.carry(old, new, tables, out))
                (tables / "b.vis").unlink()
                self.assertTrue(level_sight.carry(old, new, tables, out))
            self.assertEqual([path.name for path in out.iterdir()], ["a.vis"])
            self.assertEqual(self.rows((out / "a.vis").read_bytes()), [{8, 4}, {7, 6, 0}])
            self.assertRegex(said.getvalue(), "b: 2 triangles that hide something moved or are gone")
            self.assertIn("c: no level", said.getvalue())


@NEEDS_COMPILER
class SightTableTests(RowsTests):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.programs = {}
        cls.program = cls.built()

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def rows(self, data, limit=255, height=False):
        """by cell with a row: (its middle's x, the batches drawn), or with
        height ((x, z), the batches drawn)"""
        source, made = Path(self.folder.name) / "in", Path(self.folder.name) / "out.vis"
        source.write_bytes(data)
        subprocess.run([str(self.program), str(source), str(made), "4", "2", str(limit), "2"], check=True, capture_output=True)
        table = made.read_bytes()
        magic, version, batches, check = struct.unpack_from(">4sHHI", table)
        origin, per_unit = struct.unpack_from(">3f", table, 12), struct.unpack_from(">3f", table, 24)
        cells, (count, size) = struct.unpack_from(">3H", table, 36), struct.unpack_from(">2H", table, 42)
        self.assertEqual((magic, version, batches, check, size), (b"H64V", 1, 3, 0x1234, 1))
        total = cells[0] * cells[1] * cells[2]
        self.assertEqual(len(table), 48 + total + count * size)
        self.assertLessEqual(count, limit)
        result = []
        for i, row in enumerate(table[48:48 + total]):
            if row:
                bits = table[48 + total + (row - 1) * size]
                x = origin[0] + (i // (cells[1] * cells[2]) + 0.5) / per_unit[0]
                z = origin[2] + (i % cells[2] + 0.5) / per_unit[2]
                result.append(((x, z) if height else x, {b for b in range(3) if bits >> (7 - b) & 1}))
        return result

    def test_a_closed_wall_hides_the_other_room(self):
        rows = self.rows(level(door=False))
        self.assertTrue(rows)
        # (nobody gets into the other room: no row there)
        self.assertTrue(all(x < 16 for x, _ in rows))
        self.assertTrue(all(ROOM_A in seen and ROOM_B not in seen for _, seen in rows))

    def drawn(self, strip, flags=0):
        """is a quad drawn in the first room?  In no cell, or in all of them (the
        ones at the wall reach a little over it: they are left out)"""
        rows = [row for row in self.rows(level(door=False, wall_flags=flags, strip=strip)) if row[0] < 12]
        self.assertEqual({ROOM_B in seen for _, seen in rows}, {False})
        self.assertEqual(len({WALL_A in seen for _, seen in rows}), 1)
        return WALL_A in rows[0][1]

    def test_a_strip_without_width_has_no_back(self):
        """a converted level has such triangles, and the N64 draws their pixels:
        hidden only by what stands before them"""
        for flags in (0, MATERIAL_ALPHA_TEST, MATERIAL_TRANSPARENT, MATERIAL_WATER):
            self.assertTrue(self.drawn((0, 16, -1, (8, 0), (8, 6)), flags), flags)
            self.assertFalse(self.drawn((0, 30, -1, (8, 0), (8, 6)), flags), flags)

    def test_a_strip_as_wide_as_a_corners_rounding_has_no_back(self):
        """turned away from the room, on its wall"""
        for width, drawn in ((1 / 64, True), (3 / 64, False)):
            self.assertEqual(self.drawn((0, 16, 1, (8, 0), (8 + width, 6))), drawn, width)
        # (nor has any one of a two-sided material)
        self.assertTrue(self.drawn((0, 16, 1, (8, 0), (9, 6)), MATERIAL_TWO_SIDED))

    def test_the_proof_alone_draws_a_strip_that_no_ray_meets(self):
        """from the wall's own surface into the solid: the rays end at the wall,
        and the proof wants the solid SLACK before what it hides"""
        self.assertTrue(self.drawn((1, 8, -1, (3, 16), (3, 30))))
        self.assertFalse(self.drawn((1, 8, -1, (3, 17), (3, 30))))

    def objects(self, data, count):
        """the tool's rows of the boxes, and a table's file with them"""
        source, made = Path(self.folder.name) / "in", Path(self.folder.name) / "out"
        source.write_bytes(data)
        for name, more in (("table", []), ("rows", ["1", str(count)])):
            subprocess.run([str(self.program), str(source), str(made), "4", "2", "255", "2", *more], check=True, capture_output=True)
            if name == "table":
                table = made.read_bytes()
        return made.read_bytes(), table

    def test_what_a_wall_hides(self):
        """a box of air in the other room is proven hidden, one in this room is
        not; one that reaches through the wall is seen"""
        air = [(22, 4, 0, 24, 6, 2), (4, 4, 0, 6, 6, 2), (14, 4, 0, 24, 6, 2)]
        rows, _ = self.objects(level(door=False, air=air), 3)
        *cells, targets, count = struct.unpack_from("<5i", rows)
        self.assertEqual(targets, 3)
        self.assertGreater(count, 0)
        self.assertEqual(len(rows), 32 + count * 5)
        self.assertEqual({rows[36 + i * 5] for i in range(count)}, {0b01100000})
        rows, _ = self.objects(level(door=True, air=air), 3)
        count, = struct.unpack_from("<i", rows, 16)
        self.assertTrue(any(rows[36 + i * 5] & 0b10000000 for i in range(count)))

    def test_the_file_as_the_game_reads_it(self):
        """each cell of the table that has a row finds its own objects' row by
        the bits before it (level_sight_row)"""
        air = [(22, 4, 0, 24, 6, 2), (4, 4, 0, 6, 6, 2)]
        rows, table = self.objects(level(door=True, air=air), 2)
        # (the file's batches are the level's and the boxes; the game's are the level's)
        piece, square = [int(v * 64) for v in air[0]], [int(v * 64) for v in air[1]]
        part = objects_part(rows, table, [piece], (4.0, 4.0), (1, 2), {(0, 1): square}, size=2)
        pieces, ground, row_count, row_bytes, x, y, per_unit, across, along = struct.unpack_from(">4H3f2B", part)
        self.assertEqual((pieces, ground, row_bytes, x, y, per_unit, across, along), (1, 1, 1, 4.0, 4.0, 0.5, 1, 2))
        cells = struct.unpack_from(">3H", table, 36)
        total = cells[0] * cells[1] * cells[2]
        words = (total + 31) // 32
        bits = struct.unpack_from(f">{words}I", part, 28)
        at = 28 + words * 4
        self.assertEqual(list(struct.unpack_from(">6h", part, at)), piece)
        self.assertEqual(struct.unpack_from(">2hH2hH", part, at + 12), (0, 0, NO_GROUND, square[2], square[5], 1))
        before = struct.unpack_from(f">{words}H", part, at + 24)
        first = at + 24 + words * 2
        self.assertEqual(len(part), first + row_count)
        made = {struct.unpack_from("<i", rows, 32 + i * 5)[0]: rows[36 + i * 5] for i in range(row_count)}
        for cell in range(total):
            has = bits[cell >> 5] << (cell & 31) >> 31 & 1
            self.assertEqual(bool(has), table[48 + cell] != 0)
            if has:
                row = before[cell >> 5] + bin(bits[cell >> 5] >> (31 - (cell & 31)) >> 1).count("1")
                self.assertEqual(part[first + row], made[cell])
        self.assertEqual(table_end(table), len(table))
        # (and packed: the same rows, the parts in the places that the game looks at)
        whole = table[:4] + struct.pack(">H", 2) + table[6:] + bytes(-len(table) % 4) + part
        made_smaller = packed(whole)
        self.assertEqual(packed(made_smaller), made_smaller)
        self.same_rows(whole, made_smaller)

    def test_a_box_about_the_eye_is_seen(self):
        """a box larger than the level, each face of it proven hidden: that is
        not what stands in it beside the eye"""
        air = [(-8, -8, -8, 48, 24, 24), (22, 4, 0, 24, 6, 2)]
        rows, table = self.objects(level(door=False, air=air), 2)
        count, = struct.unpack_from("<i", rows, 16)
        rows = rows[:32] + b"".join(rows[32 + i * 5:36 + i * 5] + bytes(1) for i in range(count))
        boxes = [[int(v * 64) for v in box] for box in air]
        part = objects_part(rows, table, boxes, (0.0, 0.0), (0, 0), {})
        self.assertEqual(set(part[-count:]), {0b10000000})
        # (a square of ground's air the same; the cells are the table's)
        part = objects_part(rows, table, boxes[1:], (0.0, 0.0), (1, 1), {(0, 0): boxes[0]})
        self.assertEqual(set(part[-count:]), {0b01000000})
        # (and a cell of far hills, after both)
        part = objects_part(rows, table, boxes[1:], (0.0, 0.0), (0, 0), {}, hills=(7, [(boxes[0], [])]))
        self.assertEqual((set(part[-count:]), struct.unpack_from(">HI", part, 22)), ({0b01000000}, (1, 7)))
        origin, per_unit = struct.unpack_from(">3f", table, 12), struct.unpack_from(">3f", table, 24)
        cells = struct.unpack_from(">3H", table, 36)
        cell = [1, 0, 1]
        inside = [int((origin[k] + (cell[k] + 0.5) / per_unit[k]) * 64) for k in range(3)] * 2
        number = (cell[0] * cells[1] + cell[1]) * cells[2] + cell[2]
        self.assertEqual([i for i in range(cells[0] * cells[1] * cells[2]) if boxes_about(i, table, [inside])], [number])

    def test_a_pieces_box(self):
        """a model 4 long, turned a quarter and then rolled a quarter, reaches
        as far along y and x as the game places it"""
        model = [[0.0, -1.0, 0.0, 4.0, 1.0, 0.25]]
        self.assertEqual([round(v / 64) for v in piece_box(model, (10, 20, 30), (0, 0, 0))], [10, 19, 30, 14, 21, 30])
        self.assertEqual([round(v / 64) for v in piece_box(model, (10, 20, 30), (math.pi / 2, 0, 0))], [9, 20, 30, 11, 24, 30])
        low, high = (piece_box(model, (0, 0, 0), (0, math.pi / 2, 0))[k] for k in (2, 5))
        self.assertEqual((round(low / 64), round(high / 64)), (0, 4))
        # (a second node, 10 along x and turned a quarter: its box's x is the
        # model's y; what the model has at (10, 0, 5) is its (0, 0, 5))
        turned_node = (1.0, (0.0, -1.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, 10.0, 0.0))
        self.assertEqual([round(v, 6) for v in transform_point(turned_node, (10, 0, 5))], [0, 0, 5])
        self.assertEqual([round(v / 64) for v in piece_box([None, [0.0, 0.0, 5.0, 3.0, 1.0, 9.0]], (0, 0, 0), (0, 0, 0),
                                                          (AT_REST, turned_node))], [9, 0, 5, 10, 3, 9])

    def test_an_items_box(self):
        """over the floor right under its place, not one below that or above
        it; none without a floor"""
        def floor(z):
            return [(0, 0, z), (8, 0, z), (0, 8, z)]
        box = item_box((2, 2, 1.25), 0.4, [floor(-1), floor(1), floor(3)])
        self.assertEqual([v / 64 for v in box], [1.4375, 1.4375, 0.828125, 2.5625, 2.5625, 1.8125])
        self.assertIsNone(item_box((2, 2, 9), 0.4, [floor(1)]))
        self.assertIsNone(item_box((7, 7, 1.25), 0.4, [floor(1)]))
        # (a ceiling's triangles turn the other way)
        self.assertIsNone(item_box((2, 2, 1.25), 0.4, [floor(1)[::-1]]))

    def test_squares_of_ground(self):
        """a square's air is over its floors, not over a wall or a roof far
        above them; a square without a floor has none"""
        def flat(x0, y0, x1, y1, z):
            return [((x0, y0, z), (x1, y0, z), (x1, y1, z)), ((x0, y0, z), (x1, y1, z), (x0, y1, z))]
        faces = flat(0, 0, 8, 8, 1) + flat(0, 0, 8, 8, 20) + flat(27, 0, 40, 8, 3) + [((0, 0, -9), (0, 9, -9), (0, 9, 9))]
        origin, count, boxes = ground_squares(faces)
        self.assertEqual((origin, count), ([-3, -3], [4, 2]))
        self.assertEqual(set(boxes), {(0, 0), (2, 0), (3, 0)})
        self.assertLess(boxes[0, 0][2], 1 * 64)
        self.assertTrue(2 * 64 < boxes[0, 0][5] < 3 * 64)

    def test_a_door_shows_it(self):
        rows = self.rows(level(door=True))
        self.assertTrue(any(ROOM_B in seen for x, seen in rows if x < 16))
        self.assertTrue(all(ROOM_B in seen for x, seen in rows if x > 20))
        self.assertTrue(any(x > 20 for x, _ in rows))

    def test_a_wall_seen_through_hides_nothing(self):
        rows = self.rows(level(door=False, wall_flags=TRANSPARENT))
        self.assertTrue(rows and all(ROOM_B in seen for _, seen in rows))

    def test_what_a_ground_mist_lies_on_hides_and_a_pits_mist_does_not(self):
        """the falls' flag is on both a waterfall and a floor or wall in a
        mist: the water is seen through, the other two are not"""
        for flags, hides in ((MATERIAL_FALLS | MATERIAL_SLIDE, True), (MATERIAL_FALLS | MATERIAL_DOUBLE, True),
                             (MATERIAL_FALLS | MATERIAL_WATER | MATERIAL_TRANSPARENT, False),
                             (MATERIAL_FALLS | MATERIAL_ALPHA_TEST, False), (MATERIAL_MIST, False)):
            rows = self.rows(level(door=False, wall_flags=cover_flags(flags)))
            self.assertTrue(rows)
            self.assertEqual({ROOM_B not in seen for _, seen in rows}, {hides}, flags)

    def test_joined_rows_only_add(self):
        self.assertTrue(all({ROOM_A, ROOM_B} <= seen for _, seen in self.rows(level(door=True), limit=1)))

    def test_a_deck_drawn_short_of_its_solid_does_not_hide_the_floor_at_its_edge(self):
        above = [(x, 2 in seen) for (x, z), seen in self.rows(deck(drawn_edge=7.98), height=True) if z > 4]
        # (from (8, 4) past the drawn edge the floor is seen from x 7.9 on)
        self.assertEqual({seen for x, seen in above if x > 4}, {True})
        # (but not from farther back)
        self.assertIn(False, {seen for x, seen in above if x < 4})

    def kept(self, data, keep, key="key", rows="255", threads="2"):
        """the table made with a file of kept cells, and what the tool said"""
        source, made = Path(self.folder.name) / "in", Path(self.folder.name) / "out"
        source.write_bytes(data)
        said = subprocess.run([str(self.program), "--keep", str(keep), key, str(source), str(made), "4", "2", rows, threads],
                              check=True, capture_output=True, text=True)
        return made.read_bytes(), said.stderr

    def test_kept_cells(self):
        """after a stop anywhere the whole records are taken and the table is
        the same; none are taken with another key, nor a damaged one"""
        data, keep, record = level(door=True), Path(self.folder.name) / "cells", 4 + 1 + 3 + 4
        self.rows(data)
        table = (Path(self.folder.name) / "out.vis").read_bytes()
        keep.unlink(missing_ok=True)
        self.assertEqual(self.kept(data, keep), (table, ""))
        whole = keep.read_bytes()
        count = (len(whole) - 4) // record
        self.assertGreater(count, 6)
        self.assertEqual(len(whole), 4 + count * record)
        for length, cells in ((0, None), (2, None), (4, 0), (4 + record - 1, 0), (4 + 3 * record, 3), (4 + 5 * record + 7, 5),
                              (len(whole) - 1, count - 1), (len(whole), count)):
            for threads in "1", "3":
                keep.write_bytes(whole[:length])
                said = "" if cells is None else f"sight_table: goes on from {cells} of {count} cells\n"
                self.assertEqual(self.kept(data, keep, threads=threads), (table, said))
                self.assertEqual(sorted(keep.read_bytes()[at:at + record] for at in range(4, len(whole), record)),
                                 sorted(whole[at:at + record] for at in range(4, len(whole), record)))
                self.assertEqual(len(keep.read_bytes()), len(whole))
        keep.write_bytes(whole[:4 + 3 * record + 6] + bytes([whole[4 + 3 * record + 6] ^ 1]) + whole[4 + 3 * record + 7:])
        self.assertEqual(self.kept(data, keep), (table, f"sight_table: goes on from 3 of {count} cells\n"))
        self.assertEqual(self.kept(data, keep, key="yek"), (table, ""))
        self.assertEqual(keep.read_bytes()[:4], b"yek\n")
        # (the rows' number is no part of a cell)
        one = self.kept(data, keep, key="yek", rows="1")
        self.assertIn(f"from {count} of {count} cells", one[1])
        self.rows(data, limit=1)
        self.assertEqual(one[0], (Path(self.folder.name) / "out.vis").read_bytes())
        # (the kept rows are what the table is made from: whole records of the
        # right key with everything seen make another one)
        seen = whole[:4]
        for at in range(4, len(whole), record):
            row = whole[at:at + 5] + bytes([1, 1, 1])
            total = 2166136261
            for byte in row:
                total = (total ^ byte) * 16777619 & 0xFFFFFFFF
            seen += row + struct.pack("<I", total)
        keep.write_bytes(seen)
        self.assertNotEqual(self.kept(data, keep)[0], table)

    def run_on(self, data, *options, program=None, cell="4", fails=False, stop=False):
        """a table of the made-up level, or what the tool said if it fails"""
        source, made = Path(self.folder.name) / "in", Path(self.folder.name) / "made.vis"
        source.write_bytes(data)
        with subprocess.Popen([str(program or self.program), *map(str, options), str(source), str(made), cell, "2", "255", "2"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as tool:
            if stop:
                # (it has read the table)
                while "cells from" not in tool.stderr.readline():
                    self.assertIsNone(tool.poll())
                tool.send_signal(signal.SIGTERM)
            self.said, said = tool.communicate()
        self.assertEqual(tool.returncode != 0, fails, said)
        return said if fails else made.read_bytes()

    def hidden(self, table):
        """by cell with a row, its batches that are not drawn"""
        batches, (count, size) = struct.unpack_from(">H", table, 6)[0], struct.unpack_from(">2H", table, 42)
        total = math.prod(struct.unpack_from(">3H", table, 36))
        self.assertEqual(len(table), 48 + total + count * size)
        return {cell: {b for b in range(batches) if not table[48 + total + (row - 1) * size + b // 8] & 0x80 >> b % 8}
                for cell, row in enumerate(table[48:48 + total]) if row}

    @classmethod
    def built(cls, *options):
        """the tool with these options, built once for all tests"""
        key = level_sight.TOOL_FLAGS, options
        if key not in cls.programs:
            cls.programs[key] = build_tool(tempfile.mkdtemp(dir=cls.folder.name), *options)
        return cls.programs[key]

    def refining(self):
        """two rooms and a door, boxes of air in both; the table of a tool with
        large parts, that shows more than the usual one's"""
        air = [(x, y, z, x + 1, y + 1, z + 1) for x in (2, 13, 22, 33) for y in range(0, 16, 3) for z in (0, 2, 4)]
        data = level(door=True, air=air)
        rough = self.run_on(data, program=self.built("-DSMALLEST=2.f"))
        path = Path(self.folder.name) / "rough.vis"
        path.write_bytes(rough)
        return data, air, rough, path

    def test_an_eye_that_the_game_does_not_ask_for_sees_nothing(self):
        """one within NEAR_REACH of the solid (eye_open): so nothing counts that
        is seen from a narrow slot, and from a wider one it does"""
        limits = [float(re.search(rf"#define {name} (0?\.\d+)f", (TOOL.parents[3] / path).read_text(encoding="latin-1"))[1])
                  for name, path in (("NEAR_SOLID", "tools/n64/level_sight/sight_table.c"),
                                     ("NEAR_REACH", "port/n64/game/n64_render_game.c"))]
        self.assertLessEqual(limits[0], limits[1] - 0.001)
        self.assertGreater(limits[0], limits[1] - 0.005)
        for slot, seen in ((0.1, False), (0.25, True), (0.5, True)):
            data = level(door=False, slot=slot, strip=(0, 17 + slot, -1, (8, 2), (8.5, 2.5)))
            table = self.run_on(data, program=self.built("-DSMALLEST=.05f"), cell="3")
            self.assertEqual(any(WALL_A not in hidden for hidden in self.hidden(table).values()), seen, slot)

    def test_a_refined_table_hides_more_and_nothing_that_is_seen(self):
        data, air, rough, path = self.refining()
        self.assertEqual(self.run_on(data, "--from", path, "--refine", 0), rough)
        fine = self.run_on(data, "--from", path, "--refine", 1)
        self.assertEqual(fine[:12], rough[:12])
        before, after = self.hidden(rough), self.hidden(fine)
        self.assertEqual(before.keys(), after.keys())
        self.assertTrue(all(before[cell] <= after[cell] for cell in before))
        self.assertGreater(sum(map(len, after.values())), sum(map(len, before.values())) * 1.1)
        # (the way from one room into the other is through the door or in the wall)
        chance, found = random.Random(1), 0
        origin, per_unit = struct.unpack_from(">3f", rough, 12), struct.unpack_from(">3f", rough, 24)
        cells, first = struct.unpack_from(">3H", rough, 36), struct.unpack_from(">H", rough, 6)[0] - len(air)
        for cell, hidden in after.items():
            place = cell // cells[2] // cells[1], cell // cells[2] % cells[1], cell % cells[2]
            for b in range(first, first + len(air)):
                for _ in range(60):
                    eye = [origin[k] + (place[k] + chance.random()) / per_unit[k] for k in range(3)]
                    to = [chance.uniform(air[b - first][k], air[b - first][3 + k]) for k in range(3)]
                    if not (0 < eye[0] < 16 or 20 < eye[0] < 36) or not 0 < eye[1] < 16 or not 0 < eye[2] < 6:
                        continue
                    if (eye[0] < 18) != (to[0] < 18):
                        ends = [[eye[k] + (to[k] - eye[k]) * (x - eye[0]) / (to[0] - eye[0]) for k in (1, 2)] for x in (16, 20)]
                        if not all(6 < y < 10 and z < 4 for y, z in ends):
                            continue
                    found += b in hidden
        self.assertEqual(found, 0)

    def test_a_refined_table_goes_on(self):
        """refined cells are kept: a start again without time has them, and a
        start without --refine does not take them"""
        data, _, rough, path = self.refining()
        keep, other = (Path(self.folder.name) / name for name in ("refined", "other"))
        for file in keep, other:
            file.unlink(missing_ok=True)
        options = "--keep", keep, "key", "--from", path, "--refine"
        self.assertEqual(self.run_on(data, *options, 0), rough)
        # (stopped at once and not after 20 minutes: a whole table all the same)
        early, before = (self.hidden(table) for table in (self.run_on(data, *options, 20, stop=True), rough))
        self.assertLessEqual(int(re.search(r"(\d+) cells refined", self.said).group(1)), len(before) // 2, self.said)
        self.assertEqual(early.keys(), before.keys())
        self.assertTrue(all(before[cell] <= early[cell] for cell in before))
        # (when nothing gains enough)
        self.assertEqual(self.run_on(data, "--from", path, "--least", 1e9, "--refine", 0), rough)
        few = self.run_on(data, "--from", path, "--least", 1e9, "--refine", 1)
        fine = self.run_on(data, *options, 1)
        count = [sum(map(len, self.hidden(table).values())) for table in (rough, few, fine)]
        self.assertEqual(count, sorted(set(count)))
        self.assertEqual(self.run_on(data, *options, 0), fine)
        self.assertEqual(self.run_on(data, "--keep", keep, "key"), self.run_on(data))
        # (what is hidden in the table, and what was proven for a kept cell)
        path.write_bytes(fine)
        self.assertEqual(self.run_on(data, "--keep", other, "key", "--from", path, "--refine", 0), fine)

    def test_what_a_table_hides_is_not_kept_as_proven(self):
        """a wrong table was refined, then the right one with the same folder"""
        data, _, rough, path = self.refining()
        keep = Path(self.folder.name) / "wrong"
        keep.unlink(missing_ok=True)
        count, size = struct.unpack_from(">2H", rough, 42)
        path.write_bytes(rough[:-count * size] + bytes(count * size))
        options = "--keep", keep, "key", "--from", path, "--refine", 0
        self.assertTrue(all(len(hidden) == struct.unpack_from(">H", rough, 6)[0]
                            for hidden in self.hidden(self.run_on(data, *options)).values()))
        path.write_bytes(rough)
        self.assertEqual(self.run_on(data, *options), rough)
        # (what a ray saw in an earlier run is drawn, whatever the table says)
        keep.unlink()
        self.run_on(data, *options)
        path.write_bytes(rough[:-count * size] + bytes(count * size))
        self.assertTrue(all(len(hidden) < struct.unpack_from(">H", rough, 6)[0]
                            for hidden in self.hidden(self.run_on(data, *options)).values()))
        # (a cell that was kept as without open air has nothing proven)
        kept, batches = keep.read_bytes(), struct.unpack_from(">H", rough, 6)[0]
        closed = b"key\n"
        for at in range(4, len(kept), 9 + batches):
            record, check = kept[at:at + 4] + bytes(1 + batches), 2166136261
            for byte in record:
                check = (check ^ byte) * 16777619 & 0xFFFFFFFF
            closed += record + struct.pack("=I", check)
        keep.write_bytes(closed)
        path.write_bytes(rough)
        self.assertEqual(self.run_on(data, *options), rough)

    def joined(self, data, kinds):
        """four kinds of rows, two for the cells that an eye is in and two for
        those above, and room for three: by cell (whether it is above, the
        batches of its kind, those that are drawn from it in the end)"""
        table = bytearray(self.run_on(data))
        cells, batches = struct.unpack_from(">3H", table, 36), struct.unpack_from(">H", table, 6)[0]
        size, total = (batches + 7) // 8, math.prod(cells)
        path = Path(self.folder.name) / "four.vis"
        for i in range(total):
            if table[48 + i]:
                table[48 + i] = 1 + i % cells[2] * 2 + i // cells[2] % 2
        table[48 + total:] = b"".join(sum(1 << size * 8 - 1 - b for b in kind).to_bytes(size, "big") for kind in kinds)
        struct.pack_into(">H", table, 42, 4)
        path.write_bytes(table)
        source, made = Path(self.folder.name) / "in", Path(self.folder.name) / "made.vis"
        self.said = subprocess.run([str(self.program), "--from", str(path), str(source), str(made), "4", "2", "3", "2"], check=True,
                                   capture_output=True, text=True).stderr
        made = made.read_bytes()
        self.assertEqual(struct.unpack_from(">H", made, 42)[0], 3)
        cells = [(cell % cells[2], kinds[cell % cells[2] * 2 + cell // cells[2] % 2], set(range(batches)) - hidden)
                 for cell, hidden in self.hidden(made).items()]
        self.assertEqual({above for above, _, _ in cells}, {0, 1})
        self.assertTrue(all(kind <= drawn for _, kind, drawn in cells))
        return cells

    def test_what_no_eye_sees_is_joined_first(self):
        """though fewer triangles are between the rows of the cells below"""
        for above, kind, drawn in self.joined(level(door=True), [{ROOM_A, WALL_A, ROOM_B}, {ROOM_A, ROOM_B}, {ROOM_A}, {ROOM_B}]):
            if not above:
                self.assertEqual(drawn, kind)

    def test_no_cell_costs_much_more_than_before(self):
        """the rows above would cost twice as much: those below are joined"""
        air = [(x, 2, 2, x + 1, 3, 3) for x in range(2, 14)]
        everything = set(range(3 + len(air)))
        for above, kind, drawn in self.joined(level(door=True, air=air), [everything, everything - {5}, {ROOM_A}, {ROOM_B}]):
            self.assertEqual(drawn, kind if above else everything)
        self.assertNotIn("too few rows", self.said)
        # (every two would: the number of rows counts more)
        for above, kind, drawn in self.joined(level(door=True, air=air), [{ROOM_A}, {ROOM_B}, {WALL_A, 3, 4}, {5, 6, 7}]):
            self.assertEqual(drawn, {WALL_A, 3, 4, 5, 6, 7} if above else kind)
        self.assertIn("too few rows: 1 joined", self.said)

    def test_a_table_of_another_level_is_not_refined(self):
        data, _, rough, path = self.refining()
        for table, said in ((rough[:8] + bytes(4) + rough[12:], "another level"), (rough[:6] + b"\0\3" + rough[8:], "another level"),
                            (rough[:12] + struct.pack(">f", -8) + rough[16:], "other cells"), (rough[:-1], "cut off"),
                            (rough[:40], "no table")):
            path.write_bytes(table)
            self.assertIn(said, self.run_on(data, "--from", path, "--refine", 0, fails=True))
        path.write_bytes(rough)
        self.assertIn("other cells", self.run_on(data, "--from", path, "--refine", 0, cell="8", fails=True))

    def test_a_key_stands_for_level_tool_and_settings(self):
        """each has a file of its own, so that none is written over; and the
        key is of the tool that runs, not of the text as it is by then"""
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            source, made, keep, text, compiler, version = (folder / name for name in ("in", "out", "keep", "tool.c", "cc", "version"))
            text.write_bytes(TOOL.read_bytes())
            version.write_text("1")
            compiler.write_text(f'#!/bin/sh\n[ "$1" = --version ] && exec cat "{version}"\nexec {os.environ.get("CC", "cc")} "$@"\n')
            compiler.chmod(0o755)

            def new(program, data, cell=(4, 2), rows=255, threads=2, *more):
                """how many files a run adds; its own has the file's whole key"""
                before = set(keep.glob("*")) if keep.exists() else set()
                source.write_bytes(data)
                run_tool(program, source, made, cell, rows, threads, *more, keep=keep, name="level")
                for path in keep.glob("*"):
                    self.assertEqual(path.name, f"level-{path.read_bytes()[:16].decode()}.cells")
                return len(set(keep.glob("*")) - before)

            with mock.patch.object(level_sight, "TOOL", text), mock.patch.dict(os.environ, CC=str(compiler)):
                program, shut, door = build_tool(folder), level(door=False), level(door=True)
                self.assertEqual(new(program, shut), 1)
                self.assertEqual(new(program, shut, rows=1, threads=1), 0)
                self.assertEqual([new(program, door), new(program, shut, (8, 2)), new(program, shut, (4, 2), 255, 2, 7)], [1, 1, 1])
                text.write_bytes(TOOL.read_bytes() + b"/* changed */\n")
                self.assertEqual(new(program, shut), 0)
                self.assertEqual(new(build_tool(folder), shut), 1)
                version.write_text("2")
                self.assertEqual(new(build_tool(folder), shut), 1)
                self.assertEqual(new(build_tool(folder, "-DVOXEL=.25f"), shut), 1)
                with mock.patch.object(level_sight, "TOOL_FLAGS", ("-O2", "-ffp-contract=off")):
                    self.assertEqual(new(build_tool(folder), shut), 1)

    def test_a_maps_tables_with_kept_cells(self):
        """make and add_objects: the same tables with and without them, whole
        or cut, and each level and part has a file of its own"""
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "levels").mkdir()
            data = {"m": level(door=True), "m-low": level(door=False)}
            for name in data:
                (folder / "levels" / f"{name}.lvl").write_text(name)
            made = SimpleNamespace(name="m")

            class Made:
                """a level's file that has only its name"""
                version, batch_count, check, triangles = 1, 3, (lambda self: 0x1234), (lambda self: ())

                def __init__(self, data):
                    self.name = data.decode()

            def write_input(xmap, definitions, level, path):
                Path(path).write_bytes(level if isinstance(level, bytes) else data[level.name])
                return (4, 2)

            boxes = [(1, 1, 1, 2, 2, 2), (30, 1, 1, 31, 2, 2)]
            with mock.patch.multiple(level_sight, Level=Made, write_input=write_input, model_boxes=mock.DEFAULT,
                                     build_tool=lambda folder, *options: self.built(*options),
                                     pieces=lambda *_: boxes, item_places=lambda *_: [],
                                     ObjectsLevel=lambda data, targets: level(door=data == b"m", air=[box for _, box, _ in targets])), \
                    mock.patch("tools.n64.convert.open_map", lambda path: made), mock.patch("tools.n64.tagdefs.TagDefinitions"), \
                    contextlib.redirect_stdout(io.StringIO()):
                def tables(keep, **options):
                    out = Path(tempfile.mkdtemp(dir=folder))
                    level_sight.make("m.map", folder, out, threads=2, keep=keep, **options)
                    for low in False, True:
                        level_sight.add_objects("m.map", folder, out, low=low, threads=2, still=True, keep=keep)
                    return [(out / f"{name}.vis").read_bytes() for name in data]

                want, keep = tables(None), folder / "keep"
                self.assertNotEqual(*want)
                self.assertEqual(tables(keep), want)
                files = sorted(keep.glob("*"))
                self.assertEqual(sorted(path.name[:-len("-0123456789abcdef.cells")] for path in files), ["m", "m-low", "m-low-objects", "m-objects"])
                for path in files:
                    path.write_bytes(path.read_bytes()[:-20])
                self.assertEqual(tables(keep), want)
                self.assertEqual(sorted(keep.glob("*")), files)

                # refined: the objects' part stays as it is
                out = Path(tempfile.mkdtemp(dir=folder))
                with mock.patch.object(level_sight, "TOOL_FLAGS", (*level_sight.TOOL_FLAGS, "-DSMALLEST=8.f")):
                    level_sight.make("m.map", folder, out, threads=2)
                    for low in False, True:
                        level_sight.add_objects("m.map", folder, out, low=low, threads=2, still=True)
                rough = [(out / f"{name}.vis").read_bytes() for name in data]
                for low in False, True:
                    level_sight.refine("m.map", folder, out, 0, low=low, threads=2)
                self.assertEqual([(out / f"{name}.vis").read_bytes() for name in data], rough)
                self.assertNotEqual(rough[0], want[0])
                level_sight.refine("m.map", folder, out, 1, threads=2, keep=keep, least=0)
                fine = (out / "m.vis").read_bytes()
                self.assertNotEqual(fine, rough[0])
                self.assertTrue(fits(fine, Made(b"m")))
                end = [table_end(table) + 3 & ~3 for table in (rough[0], fine)]
                self.assertEqual((fine[4:6], fine[end[1]:]), (rough[0][4:6], rough[0][end[0]:]))
                (out / "m.vis").write_bytes(rough[0])
                level_sight.refine("m.map", folder, out, 0, threads=2, keep=keep)
                self.assertEqual((out / "m.vis").read_bytes(), fine)
                for other in packed(rough[0]), rough[0][:8] + b"\1" + rough[0][9:]:
                    (out / "m.vis").write_bytes(other)
                    with self.assertRaisesRegex(ValueError, "another conversion"):
                        level_sight.refine("m.map", folder, out, 0)


if __name__ == "__main__":
    unittest.main()
