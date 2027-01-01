"""Equal tables stored once by the repacker (tools/n64/repack.py), with a made-up map, without retail data."""
import struct
import unittest
from types import SimpleNamespace
from unittest import mock
from tools.n64 import convert
from tools.n64.collision import BLOCK_NAMES
from tools.n64.convert import N64Policy, SHARED_TABLES
from tools.n64.repack import Policy, Repacker

def field(name, size, kind="prim", struct_name=None, swap=4):
    return SimpleNamespace(name=name, size=size, count=1, kind=kind, swap=swap, struct=struct_name, type="")

class Defs:
    """Root: a number and a block of rows; Row: a number and a block of leaves; Leaf: a number"""
    LAYOUT = {
        "Root": (16, [(0, field("id", 4)), (4, field("rows", 12, "TagReflexive", "Row"))]),
        "Row": (16, [(0, field("value", 4)), (4, field("leaves", 12, "TagReflexive", "Leaf"))]),
        "Leaf": (4, [(0, field("value", 4))]),
    }
    def size(self, name): return self.LAYOUT[name][0]
    def fields(self, name): return self.LAYOUT[name][1]
    def fourcc_struct(self, group): return "Root"

class Map:
    def __init__(self): self.data = bytearray(16)
    def add(self, raw): at = len(self.data); self.data += raw; return at
    def read(self, address, size): return bytes(self.data[address:address + size])
    def root(self, number, rows):
        """a tag: its rows as (value, leaves)"""
        made = b""
        for value, leaves in rows:
            at = self.add(struct.pack(f"<{len(leaves)}I", *leaves))
            made += struct.pack("<IiII", value, len(leaves), at, 0)
        return self.add(struct.pack("<IiII", number, len(rows), self.add(made), 0))

class Sharing(Policy):
    def __init__(self, paths): self.paths = paths
    def share_key(self, tag, path): return path if path in self.paths else None

def repack(tags, paths):
    game = Map()
    made = [SimpleNamespace(index=i, group=0, group_name="test", name=str(i), address=game.root(*t)) for i, t in enumerate(tags)]
    with mock.patch("tools.n64.repack.Walker"):
        repacker = Repacker(game, Sharing(paths), Defs())
    return repacker, repacker.repack(made)

def read(image, root):
    """what the game reads from a root"""
    number, count, rows = struct.unpack_from(">IiI", image.data, root)
    out = []
    for i in range(count):
        value, leaves, at = struct.unpack_from(">IiI", image.data, rows + 16 * i)
        out.append((value, list(struct.unpack_from(f">{leaves}I", image.data, at))))
    return number, out

ALL = ("Root", "Root.rows[]", "Root.rows[].leaves[]")
TAGS = [(1, [(5, [7, 8]), (6, [9])]), (2, [(5, [7, 8]), (6, [9])]), (1, [(5, [7, 8]), (6, [9])]), (3, [(5, [7, 9])])]

class SharedTableTests(unittest.TestCase):
    def test_each_tag_reads_the_same_with_and_without_sharing(self):
        for paths in ((), ALL[2:], ALL[1:], ALL, ALL[:1]):
            with self.subTest(paths=paths):
                repacker, roots = repack(TAGS, paths)
                self.assertEqual([read(repacker.image, roots[i]) for i in range(len(TAGS))], TAGS)
                self.assertEqual(len(repacker.image.relocs), len(set(repacker.image.relocs)))
                for place in repacker.image.relocs:
                    self.assertLess(place, len(repacker.image.data))

    def test_equal_tables_are_one_table(self):
        apart, _ = repack(TAGS, ())
        once, roots = repack(TAGS, ALL)
        self.assertEqual(roots[0], roots[2])
        self.assertEqual(len({roots[0], roots[1], roots[3]}), 3)
        # (the first tag whole, the second's root, the third nothing, the last its root, row and leaves)
        self.assertEqual(len(apart.image.data), 3 * (16 + 32 + 12) + 16 + 16 + 8)
        self.assertEqual(len(once.image.data), (16 + 32 + 12) + 16 + (16 + 16 + 8))
        self.assertEqual(sum(once.stats.values()), len(once.image.data))

    def test_a_table_not_named_keeps_its_own_copy(self):
        repacker, roots = repack(TAGS, ALL[:1] + ALL[2:])
        rows = [struct.unpack_from(">I", repacker.image.data, roots[i] + 8)[0] for i in range(3)]
        self.assertEqual(len(set(rows)), 3)
        self.assertEqual(len(set(roots.values())), 4)

    def test_the_same_bytes_with_a_pointer_and_with_a_number_stay_apart(self):
        repacker, _ = repack([], ALL)
        image = repacker.image
        tag = SimpleNamespace(group_name="test")
        def table(pointer):
            start, relocs = len(image.data), len(image.relocs)
            at = image.alloc(4)
            (image.put_pointer if pointer else image.put_u32)(at, 4)
            return repacker.shared("a table", tag, at, 4, start, relocs)
        self.assertEqual([table(False), table(True), table(False), table(True)], [0, 4, 0, 4])
        self.assertEqual(image.relocs, [4])

    def test_equal_tables_made_anew_are_one_table(self):
        """a block the converter writes itself (an object's collision tables)"""
        class Compact(Sharing):
            def replace_block(self, tag, path, count, pointer):
                return (count, bytes(4 * count)) if path == "Root.rows[]" else None
        game = Map()
        tags = [SimpleNamespace(index=i, group=0, group_name="test", name=str(i), address=game.root(i, [(5, [7])] * rows))
                for i, rows in enumerate((2, 2, 3))]
        for paths, tables in (((), 3), (("Root.rows[]",), 2)):
            with self.subTest(paths=paths), mock.patch("tools.n64.repack.Walker"):
                repacker = Repacker(game, Compact(paths), Defs())
                roots = repacker.repack(tags)
                blocks = [struct.unpack_from(">II", repacker.image.data, roots[i] + 4) for i in range(3)]
                self.assertEqual([count for count, _ in blocks], [2, 2, 3])
                self.assertEqual(len({at for _, at in blocks}), tables)
                self.assertTrue(all(at % 4 == 0 for _, at in blocks))
                self.assertEqual(sum(repacker.stats.values()), 3 * 16 + (8 if tables == 3 else 0) + 8 + 12)

    def test_elements_of_16_bytes_lie_in_one_cache_line(self):
        class Compact(Sharing):
            def replace_block(self, tag, path, count, pointer):
                return (count, bytes([tag.index + 1]) * (size * count)) if path == "Root.rows[]" else None
        game = Map()
        tags = [SimpleNamespace(index=i, group=0, group_name="test", name=str(i), address=game.root(i, [(5, [7])] * rows))
                for i, rows in enumerate((1, 3, 2, 5))]
        for size, places in ((16, {0}), (12, {0, 4, 8, 12}), (6, {0, 2, 4, 6, 8, 10, 12, 14})):
            with self.subTest(size=size), mock.patch("tools.n64.repack.Walker"):
                repacker = Repacker(game, Compact(()), Defs())
                repacker.image.alloc(4)
                roots = repacker.repack(tags)
                for i in range(len(tags)):
                    count, at = struct.unpack_from(">II", repacker.image.data, roots[i] + 4)
                    self.assertIn(at % 16, places)
                    self.assertEqual(at % 4, 0)
                    self.assertEqual(bytes(repacker.image.data[at:at + size * count]), bytes([i + 1]) * (size * count))

    def test_each_struct_is_told_when_it_is_finished(self):
        """its fields and its tables: the policy may write in it (the ball around an object's BSP)"""
        class Marks(Sharing):
            told = []
            def struct_done(self, tag, name, image, offset):
                number = struct.unpack_from(">I", image.data, offset)[0]
                if name != "Leaf":
                    count, at = struct.unpack_from(">iI", image.data, offset + 4)
                    assert at + 4 * count <= len(image.data), "its table is not there yet"
                    image.put_u32(offset + 12, 0xBA110000 + number)
                self.told.append((tag.index, name, number))
        game = Map()
        tags = [SimpleNamespace(index=i, group=0, group_name="test", name=str(i), address=game.root(*t)) for i, t in enumerate(TAGS)]
        policy = Marks(())
        with mock.patch("tools.n64.repack.Walker"):
            repacker = Repacker(game, policy, Defs())
            roots = repacker.repack(tags)
        want = []
        for i, (number, rows) in enumerate(TAGS):
            for value, leaves in rows:
                want += [(i, "Leaf", leaf) for leaf in leaves] + [(i, "Row", value)]
            want.append((i, "Root", number))
        self.assertEqual(policy.told, want)
        for i, (number, rows) in enumerate(TAGS):
            words = struct.unpack_from(">4I", repacker.image.data, roots[i])
            self.assertEqual(words[3], 0xBA110000 + number)
            self.assertEqual([struct.unpack_from(">I", repacker.image.data, words[2] + 16 * n + 12)[0] for n in range(len(rows))],
                             [0xBA110000 + value for value, _ in rows])



# The tables of a map that the game writes while it runs, and where. A write
# to a table that two tags have would change both. Found by a build of the
# five programs in which every structure of a tag is const, and by the words
# of a map that were not the same after minutes of a match.
# (The sounds are written too: they never reach the repacker's tables, custom_tag)
WRITTEN_TABLES = {
    "Scenario.player starting locations[]": "players.c, game_engine_ctf.c",
    "Scenario.netgame flags[]": "game_engine_race.c",
    "Scenario.object names[]": "object_types.c object_type_synchronize",
    **{f"Scenario.{kind}[]": "object_types.c object_types_place_objects" for kind in (
        "scenery", "bipeds", "vehicles", "equipment", "weapons", "machines", "controls", "light fixtures", "sound scenery")},
    "UnitHUDInterface.overlays[]": "hud_unit.c: the team's colour",
    "ParticleSystem.particle types[].particle states[]": "particle_systems.c: the second picture's radius",
    "Bitmap.bitmap data[]": "rasterizer_swizzle.c",
    "ModelAnimations.animations[]": "model_animations.c animation_set_frame_size",
}
# not on the list either: the game keeps the address of the level's BSP
# (collisions.c n64_pill_caches); the objects' as a precaution
KEPT_ADDRESSES = ("ModelCollisionGeometry.nodes[].bsps[]", "ScenarioStructureBSP.collision bsp[]")

class PathDefs(Defs):
    """the definitions of a tag with one table at a path, "Tag.block[].block[]", and nothing else but numbers"""
    def __init__(self, path):
        self.names = path.replace("[]", "").split(".")
        last = len(self.names) - 1
        self.LAYOUT = {self.struct(i): (16, [(0, field("value", 4)), (4, field(self.names[i + 1], 12, "TagReflexive", self.struct(i + 1)))])
                       for i in range(last)}
        self.LAYOUT[self.struct(last)] = (4, [(0, field("value", 4))])
    def struct(self, i): return self.names[0] if i == 0 else f"{i} {self.names[i]}"
    def fourcc_struct(self, group): return self.names[0]
    def add_tag(self, game):
        at = game.add(struct.pack("<I", 0x1234))
        for _ in self.names[1:]:
            at = game.add(struct.pack("<IiII", 5, 1, at, 0))
        return at
    def table(self, image, root):
        for _ in self.names[1:]:
            root = struct.unpack_from(">I", image.data, root + 8)[0]
        return root

class ConverterKeys(Policy):
    """what the converter itself shares"""
    savings = True
    share_key = N64Policy.share_key

def write_through_one_tag(path):
    """two equal tags, each with a table at path; the game changes one bit of the first tag's.
    What it reads through the second before and after that"""
    defs, game = PathDefs(path), Map()
    tags = [SimpleNamespace(index=i, group=0, group_name="test", name=str(i), address=defs.add_tag(game)) for i in range(2)]
    with mock.patch("tools.n64.repack.Walker"):
        repacker = Repacker(game, ConverterKeys(), defs)
    roots = repacker.repack(tags)
    first, second = (defs.table(repacker.image, roots[i]) for i in range(2))
    before = struct.unpack_from(">I", repacker.image.data, second)[0]
    repacker.image.data[first + 2] ^= 1
    return before, struct.unpack_from(">I", repacker.image.data, second)[0]

class WrittenTableTests(unittest.TestCase):
    def test_a_write_through_one_tag_does_not_change_another(self):
        for path, where in WRITTEN_TABLES.items():
            with self.subTest(path=path, written_by=where):
                self.assertEqual(write_through_one_tag(path), (0x1234, 0x1234))

    def test_the_same_write_is_seen_when_the_table_is_shared(self):
        """the test above can fail: each written table put in the list, and each table that is in it"""
        for path in WRITTEN_TABLES:
            with self.subTest(path=path), mock.patch.object(convert, "SHARED_TABLES", SHARED_TABLES | {path}):
                self.assertEqual(write_through_one_tag(path), (0x1234, 0x1334))
        for path in SHARED_TABLES:
            with self.subTest(path=path):
                self.assertEqual(write_through_one_tag(path), (0x1234, 0x1334))

    def test_a_table_whose_address_is_kept_is_not_shared(self):
        for path in KEPT_ADDRESSES:
            self.assertNotIn(path, SHARED_TABLES)

    def test_every_table_of_an_objects_collision_is_named(self):
        for block in BLOCK_NAMES:
            self.assertIn(f"ModelCollisionGeometry.nodes[].bsps[].{block}[]", SHARED_TABLES)

    def test_nothing_is_shared_in_the_image_measured_without_the_savings(self):
        policy = N64Policy.__new__(N64Policy)
        for savings, key in ((True, "Effect"), (False, None)):
            policy.savings = savings
            self.assertEqual(policy.share_key(SimpleNamespace(name="x"), "Effect"), key)

if __name__=="__main__":unittest.main()
