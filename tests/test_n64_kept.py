"""What the converters' long steps made, kept and used again (tools/n64/kept.py)."""
import contextlib
import random
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from tests import test_n64_rombuilder_pc as pc
from tools.n64 import displays, dither, first_person as fp, kept as keeping, level, models, stages

ROOT = Path(__file__).resolve().parents[1]
# (a process that keeps results in a folder, each as large as a model's, and
# says what it got)
SHARER = """
import sys
from tools.n64.kept import Kept
kept = Kept(); kept.use(sys.argv[1])
for n in range(int(sys.argv[2])):
    got = kept("step", n, lambda: [n, [n * 0.1] * 20000])
    assert got == [n, [n * 0.1] * 20000], n
    print(n, flush=True)
"""


class Counted:
    """a step that counts how often it is made"""

    def __init__(self, result=None):
        self.times, self.result = 0, result

    def __call__(self):
        self.times += 1
        return self.result if self.result is not None else [self.times]


class KeptTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "kept"

    def kept(self, folder=True):
        """a new process's keeper"""
        made = keeping.Kept()
        made.use(self.folder if folder else None)
        return made

    def files(self):
        return sorted(self.folder.iterdir()) if self.folder.is_dir() else []

    def test_the_same_inputs_are_made_once(self):
        kept, make = self.kept(False), Counted()
        for _ in range(3):
            self.assertEqual(kept("step", ([1, 2.5], "a"), make), [1])
        self.assertEqual((make.times, self.files()), (1, []))

    def test_other_inputs_are_another_result(self):
        # (alike to Python's ==, but not the same: other bytes come of them)
        kept, make = self.kept(False), Counted()
        inputs = [0, 0.0, -0.0, False, None, (), [], [1, 2], [2, 1], (1, 2), (1.0, 2), 0.1, 0.1 + 2 ** -56, "a", b"a",
                  [[1], 2], [[1, 2]]]
        results = [kept("step", one, make)[0] for one in inputs] + [kept("another", 0, make)[0]]
        self.assertEqual(results, list(range(1, len(inputs) + 2)))

    def test_equal_inputs_are_the_same_however_they_were_made(self):
        kept, make = self.kept(False), Counted()
        twice = (0.5, "word")
        kept("step", [twice, twice], make)
        kept("step", [(float("0.5"), "word"), (0.25 * 2, "".join(("wo", "rd")))], make)
        self.assertEqual(make.times, 1)

    def test_nobody_changes_what_is_kept(self):
        kept, first = self.kept(False), [[1], (2.5, "a")]
        for _ in range(3):
            got = kept("step", 0, lambda: first)
            self.assertEqual(got, [[1], (2.5, "a")])
            got[0].append(2)
            first[0].append(3)

    def test_another_process_reads_the_folder(self):
        make = Counted([0.1, -0.0, (1, None), b"\0"])
        for _ in range(3):
            self.assertEqual(repr(self.kept()("step", 1, make)), repr([0.1, -0.0, (1, None), b"\0"]))
        self.assertEqual((make.times, len(self.files())), (1, 1))

    def test_a_damaged_file_is_no_result(self):
        make = Counted(list(range(50)))
        self.kept()("step", 1, make)
        file, = self.files()
        whole = file.read_bytes()
        flipped = bytearray(whole)
        flipped[-3] ^= 1
        other = keeping.marshal.dumps([1, 2], keeping.FORMAT)
        for number, damaged in enumerate((b"", whole[:20], whole[:-1], whole + b"x", bytes(flipped), bytes(len(whole)),
                                          whole[:32] + other)):
            file.write_bytes(damaged)
            self.assertEqual(self.kept()("step", 1, make), list(range(50)))
            self.assertEqual(make.times, number + 2)
            # (made again, it is whole again)
            self.assertEqual(self.files(), [file])
            self.assertEqual(file.read_bytes(), whole)

    def test_another_program_does_not_read_it(self):
        make = Counted()
        for program in b"one", b"two", b"two":
            with mock.patch.object(keeping, "program", lambda: program):
                self.kept()("step", 1, make)
        self.assertEqual(make.times, 2)

    def test_the_program_is_all_of_its_modules(self):
        folder = self.folder.parent / "tools"
        (folder / "part").mkdir(parents=True)
        (folder / "kept.py").write_text("one")
        (folder / "other.py").write_text("two")
        made = []
        with mock.patch.object(keeping, "__file__", str(folder / "kept.py")):
            for name, text in ("other.py", "two"), ("other.py", "tow"), ("new.py", ""), ("part/new.py", "three"):
                (folder / name).write_text(text)
                made.append(keeping.program.__wrapped__())
            # (the packaged builder has no modules' files: its own)
            packed = folder / "Halo64RomBuilder.exe"
            for data in b"1", b"2":
                packed.write_bytes(data)
                with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(sys, "executable", str(packed)):
                    made.append(keeping.program.__wrapped__())
        self.assertEqual(len(set(made)), 6)

    def test_a_folder_that_cannot_be_written_stops_nothing(self):
        self.folder.write_text("a file is here")
        make = Counted()
        kept = self.kept()
        self.assertEqual([kept("step", 1, make), kept("step", 1, make)], [[1], [1]])
        self.assertEqual(self.folder.read_text(), "a file is here")

    def test_a_file_that_cannot_be_replaced_leaves_nothing_behind(self):
        with mock.patch.object(keeping, "replace_shared", side_effect=PermissionError):
            self.assertEqual(self.kept()("step", 1, Counted()), [1])
        self.assertEqual(self.files(), [])

    def start(self, count):
        return subprocess.Popen([sys.executable, "-B", "-c", SHARER, str(self.folder), str(count)], cwd=ROOT,
                                stdout=subprocess.PIPE, text=True)

    def test_several_processes_at_once(self):
        # (each checks what it gets)
        sharers = [self.start(40) for _ in range(3)]
        for sharer in sharers:
            out, _ = sharer.communicate(timeout=120)
            self.assertEqual((sharer.returncode, out.split()), (0, [str(n) for n in range(40)]))
        self.assertEqual(len(self.files()), 40)
        self.assertTrue(all(keeping.Kept.read(file) for file in self.files()))

    def test_a_process_stopped_in_the_middle(self):
        for _ in range(3):
            sharer = self.start(100000)
            sharer.stdout.readline()
            time.sleep(random.uniform(0.0, 0.1))
            sharer.kill()
            sharer.communicate()
        # (what was not finished has another name; what has its name is whole)
        whole = [file for file in self.files() if not file.name.endswith(".part")]
        self.assertTrue(whole)
        self.assertTrue(all(keeping.Kept.read(file) for file in whole))

    def test_the_builder_s_conversions_share_a_folder_of_the_build(self):
        self.root = None
        pc.BuilderTests.setUp(self)
        builder = pc.BuilderTests.builder(self, ["multiplayer", "campaign"])
        builder.run()
        folders = {arguments[arguments.index("--kept") + 1] for m, arguments in builder.calls if m == "convert"}
        self.assertEqual([Path(folder).parent for folder in folders], [builder.input_stage])
        # (it goes with the build's folder)
        self.assertFalse(builder.input_stage.exists())


class Asked(Exception):
    """a step was asked for, with this key"""


class KeyTests(unittest.TestCase):
    """a step's result is kept by all that it is made of: each input changed
    by itself is another key"""

    def key(self, step, act):
        def ask(name, inputs, make):
            if name == step:
                raise Asked(keeping.digest(name, inputs))
            return make()

        with contextlib.ExitStack() as patches:
            for module in displays, dither, fp, models, stages:
                patches.enter_context(mock.patch.object(module, "kept", ask))
            with self.assertRaises(Asked) as asked:
                act()
        return asked.exception.args[0]

    def each_counts(self, step, act, inputs, others):
        self.assertEqual(len(inputs), len(others))
        keys = [self.key(step, lambda: act(*inputs))]
        self.assertEqual(self.key(step, lambda: act(*inputs)), keys[0])
        for k, other in enumerate(others):
            keys.append(self.key(step, lambda: act(*inputs[:k], other, *inputs[k + 1:])))
        self.assertEqual(len(set(keys)), len(inputs) + 1, step)

    def test_triangles_made_fewer(self):
        corner = lambda x, u=0.0: (0, (x, 0.0, 0.0), (u, 0.0), 1.0)
        vertices, triangles = [corner(0.0), corner(1.0), corner(2.0)], [(0, 1, 2)]
        self.each_counts("fewer", models.fewer, (vertices, triangles, 8, True, None),
                         ([corner(0.0), corner(1.0), corner(2.0, 0.5)], [(0, 2, 1)], 9, False, 0.5))
        self.each_counts("fewer of a display", displays.fewer, (vertices, triangles, [(0.5, 0.5)]),
                         ([corner(0.0), corner(1.0), corner(2.5)], [(0, 2, 1)], [(0.5, 0.25)]))

    def test_colour_marks(self):
        act = lambda *part: models.marks_of([part])
        source = lambda texels=bytes(12), mask=None, width=2: (width, 4 // width, texels, mask)
        inputs = source(), [(0.0, 0.0), (1.0, 0.0), (0.0, 1.0)], [(0, 1, 2)]
        for other in source(bytes(11) + b"\1"), source(mask=bytes(4)), source(width=1), None, ():
            self.each_counts("colour marks", act, inputs, (other, [(0.0, 0.0), (1.0, 0.0), (0.0, 0.5)], [(0, 2, 1)]))

    def test_a_shader_s_stages(self):
        image = lambda colour: Image.new("RGBA", (2, 2), colour)
        self.each_counts("stages", stages.over_maps, (2, [image("red"), image("blue")], [bytes(0x70)], None),
                         (1, [image("red"), image("green")], [bytes(0x6F) + b"\1"], (1.0, 0.5, 0.0)))

    def test_a_fitted_palette(self):
        image, mask = Image.new("RGB", (2, 2), "red"), Image.new("L", (2, 2), 0)
        inputs = image, [1, 1, 1, 1], None, None
        self.each_counts("fitted", dither.fitted, inputs, (Image.new("RGB", (2, 2), "blue"), [1, 1, 1, 0], mask, 128))
        self.each_counts("fitted", dither.fitted, (image, [1] * 4, mask, None),
                         (Image.new("RGB", (4, 1), "red"), [0] * 4, Image.new("L", (2, 2), 255), 1))

    def test_a_first_person_model(self):
        eye = [(1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0)]
        face = lambda y, glows=False: [([(0, (1.0, 0.0, 0.0)), (0, (1.0, y, 0.0)), (0, (1.0, 0.0, 0.1))], True, glows)]
        self.each_counts("gaps", fp.model_gaps, (face(0.1), face(0.2), eye), (face(0.1, True), face(0.3), [eye[0][:11] + (1.0,)]))
        # (the source's own outline: whatever was made of it)
        source = lambda triangles, matrices: fp.model_gaps(triangles, face(0.2), matrices)
        self.each_counts("outline", source, (face(0.1), eye), (face(0.1, True), [eye[0][:11] + (1.0,)]))
        self.each_counts("packed", fp.packed, ([[0.0, 0.0, 4.0, 4.0]], [(0, 1, 2)], [(32, 32)]),
                         ([[0.0, 0.0, 4.0, 5.0]], [(0, 1, 3)], [(32, 64)]))

    def test_a_simplified_model(self):
        # (its poses are what its graphs and its nodes' names give)
        poses = lambda graphs, names: [list(graphs), list(names)]
        act = lambda graphs, names, inverse, vertices, triangles, spans, both, solid, marks, *way: fp.simplified(
            self, None, [types.SimpleNamespace(index=g) for g in graphs], names, inverse,
            [(vertices, triangles, spans, both, solid, marks)], *way)
        inputs = [1], ["hand"], [(1.0,)], [(0, (0.0, 0.0, 0.0))], [(0, 0, 0)], None, False, True, [(0.0, 0.0)], 40, 30, 0.5, {(0, 1.0)}
        others = [2], ["arm"], [(2.0,)], [(0, (0.0, 0.0, 1.0))], [(0, 0, 1)], [1], True, False, [(0.5, 0.0)], 41, 31, 0.25, {(0, 2.0)}
        with mock.patch.object(fp, "sample_poses", poses), mock.patch.object(fp, "AnimationGraph", lambda xmap, g, defs: g.index):
            self.each_counts("simplified", act, inputs, others)


class SpriteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tool = self.root / "mksprite"
        self.tool.write_bytes(b"the tool")
        self.ran = []

        def run(command, **options):
            png = Path(command[-1])
            self.ran.append(command[1:3])
            png.with_suffix(".sprite").write_bytes(b"sprite " + command[2].encode() + png.read_bytes())

        for patched in (mock.patch.object(level.toolpaths, "run", run), mock.patch.object(level, "MKSPRITE", str(self.tool)),
                        mock.patch.object(level, "kept", keeping.Kept())):
            patched.start()
            self.addCleanup(patched.stop)

    def sprite(self, name, colour, fmt="CI4"):
        png = self.root / f"{name}.png"
        Image.new("RGB", (4, 4), colour).save(png)
        data = png.read_bytes()
        made = level.sprite_of(png, "--format", fmt)
        self.assertEqual((made, made.read_bytes()), (png.with_suffix(".sprite"), b"sprite " + fmt.encode() + data))
        self.assertFalse(png.exists())

    def test_the_same_image_is_made_once(self):
        for name in "a", "b", "a":
            self.sprite(name, "red")
        self.assertEqual(len(self.ran), 1)
        self.sprite("a", "blue")
        self.sprite("a", "red", "I4")
        self.assertEqual(len(self.ran), 3)

    def test_an_older_sprite_there_is_not_taken(self):
        self.sprite("a", "red")
        (self.root / "b.sprite").write_bytes(b"of a conversion that was cut off")
        self.sprite("b", "red")
        self.assertEqual(len(self.ran), 1)

    def test_another_tool_makes_it_again(self):
        self.sprite("a", "red")
        self.tool.write_bytes(b"a newer tool")
        level.toolpaths.contents.cache_clear()
        self.sprite("a", "red")
        self.assertEqual(len(self.ran), 2)


if __name__ == "__main__":
    unittest.main()
