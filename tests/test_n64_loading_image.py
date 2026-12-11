"""The loading screen's image (tools/n64/loading_image.py) without game data: a
made-up picture of the retail program's shape (the sizes, then runs) is found
wherever it lies, nothing else is taken for it, and the file the N64 reads
has the layout port/n64/src/n64_loading_module.h describes. Without the image
(no program, one that cannot be read, none in it) the developer build
(tools/n64_build.py) and the ROM builder say so in one line and build on
without it."""
import io
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools import n64_build
from tools.n64 import loading_image
from tools.n64.rombuilder import RomBuilder
from tools.ninja_syntax import Writer

WIDTH, HEIGHT = loading_image.WIDTH, loading_image.HEIGHT


def picture(seed):
    rng = random.Random(seed)
    levels = bytearray()
    while len(levels) < WIDTH * HEIGHT:
        levels += bytes([rng.randrange(16)]) * rng.randrange(1, 40)
    return bytes(levels[:WIDTH * HEIGHT])


def runs(levels):
    out = bytearray()
    at = 0
    while at < len(levels):
        run = 1
        while run < 15 and at + run < len(levels) and levels[at + run] == levels[at]:
            run += 1
        out.append((run << 4) | levels[at])
        at += run
    return bytes(out)


def program(levels, before=5000, after=3000, seed=1):
    rng = random.Random(seed)
    noise = bytes(rng.randrange(256) for _ in range(before))
    return noise + struct.pack("<II", WIDTH, HEIGHT) + runs(levels) + bytes(rng.randrange(256) for _ in range(after))


class LoadingImageTest(unittest.TestCase):
    def test_found_by_its_shape(self):
        levels = picture(7)
        self.assertEqual(loading_image.find_image(program(levels)), levels)
        self.assertEqual(loading_image.find_image(program(levels, before=123, after=0)), levels)

    def test_nothing_else_is_taken(self):
        self.assertIsNone(loading_image.find_image(bytes(random.Random(3).randrange(256) for _ in range(100000))))
        levels = picture(8)
        # (runs a pixel short, a run of none, two different pictures)
        short = struct.pack("<II", WIDTH, HEIGHT) + runs(levels)[:-1] + b"\x00" * 64
        self.assertIsNone(loading_image.find_image(short))
        broken = bytearray(program(levels))
        broken[5000 + 8 + 100] &= 0x0F
        self.assertIsNone(loading_image.find_image(bytes(broken)))
        self.assertIsNone(loading_image.find_image(program(levels) + program(picture(9))))
        self.assertEqual(loading_image.find_image(program(levels) + program(levels)), levels)

    def test_file_layout(self):
        levels = picture(10)
        data = loading_image.convert(levels)
        self.assertEqual(len(data), 16 + WIDTH * HEIGHT // 2 + WIDTH * HEIGHT // 8)
        self.assertEqual(data[:8], b"LDS1" + struct.pack(">HH", WIDTH, HEIGHT))
        self.assertEqual(data[8:16], bytes(8))
        # (the left pixel in the high 4 bits)
        self.assertEqual(data[16], (levels[0] << 4) | levels[1])
        self.assertEqual(data[16 + WIDTH // 2], (levels[WIDTH] << 4) | levels[WIDTH + 1])
        # (the half size: the rounded mean of 4)
        first = (levels[0] + levels[1] + levels[WIDTH] + levels[WIDTH + 1] + 2) // 4
        self.assertEqual(data[16 + WIDTH * HEIGHT // 2] >> 4, first)

    def test_sources(self):
        levels = picture(11)
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            xbe = folder / "default.xbe"
            xbe.write_bytes(b"XBEH" + program(levels))
            (folder / "maps").mkdir()
            self.assertEqual(loading_image.find_image(loading_image.read_program(xbe)), levels)
            self.assertEqual(loading_image.find_image(loading_image.read_program(folder)), levels)
            self.assertEqual(loading_image.find_image(loading_image.read_program(folder / "maps")), levels)
            output = folder / "out" / "loading.bin"
            self.assertEqual(loading_image.main([str(xbe), "-o", str(output)]), 0)
            self.assertEqual(output.read_bytes(), loading_image.convert(levels))
            xbe.unlink()
            self.assertIsNone(loading_image.read_program(folder / "maps"))
            with redirect_stderr(io.StringIO()):
                self.assertEqual(loading_image.main([str(folder / "maps"), "-o", str(folder / "none.bin")]), 1)
            self.assertFalse((folder / "none.bin").exists())
            # (--optional: not an error, and an earlier file removed)
            with redirect_stderr(io.StringIO()) as said:
                self.assertEqual(loading_image.main([str(folder / "maps"), "-o", str(output), "--optional"]), 0)
            self.assertEqual(len(said.getvalue().splitlines()), 1)
            self.assertFalse(output.exists())

    def test_developer_build_goes_on_without_the_image(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            fsdir = folder / "fs"
            stale = fsdir / "ui" / "loading.bin"
            stale.parent.mkdir(parents=True)
            no_image, unreadable, good = folder / "none.xbe", folder / "unreadable.xbe", folder / "good.xbe"
            no_image.write_bytes(b"XBEH" + bytes(10000))
            unreadable.write_bytes(b"XBEH" + program(picture(12)))
            good.write_bytes(b"XBEH" + program(picture(12)))
            lines = {}
            for xbe, fails in ((no_image, None), (unreadable, OSError("unreadable")), (folder / "missing.xbe", None)):
                stale.write_bytes(b"an earlier build's")
                ninja = io.StringIO()
                with redirect_stdout(io.StringIO()) as said, \
                        patch.object(loading_image, "read_program", side_effect=fails, wraps=loading_image.read_program):
                    self.assertIsNone(n64_build.loading_image_step(Writer(ninja), fsdir, xbe))
                    # (said once a build file)
                    self.assertIsNone(n64_build.loading_image_step(Writer(ninja), fsdir, xbe))
                lines[xbe.name] = said.getvalue().splitlines()
                self.assertEqual(len(lines[xbe.name]), 1, lines[xbe.name])
                self.assertEqual(ninja.getvalue(), "")
                self.assertFalse(stale.exists())
            self.assertIn("no loading screen image", lines["none.xbe"][0])
            self.assertIn("could not be read (unreadable)", lines["unreadable.xbe"][0])
            self.assertIn("no game's program", lines["missing.xbe"][0])
            ninja = io.StringIO()
            with redirect_stdout(io.StringIO()) as said:
                self.assertEqual(n64_build.loading_image_step(Writer(ninja), fsdir, good), n64_build.posix(stale))
            self.assertEqual(said.getvalue(), "")
            self.assertIn("loading_image", ninja.getvalue())

    @unittest.skipUnless(shutil.which("ninja"), "ninja is not installed")
    def test_developer_build_goes_on_when_the_program_goes_after_generation(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            fsdir, xbe = folder / "fs", folder / "default.xbe"
            loading = fsdir / "ui" / "loading.bin"
            xbe.write_bytes(b"XBEH" + program(picture(14)))
            text = io.StringIO()
            n = Writer(text)
            # (n64_build.py's variables; Ninja's log in the test's folder)
            n.variable("builddir", n64_build.posix(folder))
            n.variable("root", n64_build.q(n64_build.ROOT))
            n.variable("python", n64_build.q(sys.executable))
            n.rule("loading_image", command=n64_build.LOADING_IMAGE_RULE)
            # (the file system's step: what it packs, and a line each time it runs)
            n.rule("pack", command="ls -R $fsdir > $out && echo ran >> $out.runs")
            with redirect_stdout(io.StringIO()):
                step = n64_build.loading_image_step(n, fsdir, xbe)
            n.build(n64_build.posix(folder / "packed.txt"), "pack", [step], variables={"fsdir": n64_build.q(fsdir)})
            (folder / "build.ninja").write_text(text.getvalue())

            def build():
                return subprocess.run(["ninja", "-f", str(folder / "build.ninja")], cwd=n64_build.ROOT,
                                      capture_output=True, text=True)

            packed, runs = folder / "packed.txt", folder / "packed.txt.runs"
            done = build()
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertEqual(loading.read_bytes(), loading_image.convert(picture(14)))
            self.assertIn("loading.bin", packed.read_text())
            self.assertEqual(len(runs.read_text().splitlines()), 1)
            # (the program removed, then one without the image: the step says so, the build goes on)
            xbe.unlink()
            done = build()
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn("no game's program", done.stdout + done.stderr)
            self.assertFalse(loading.exists())
            self.assertNotIn("loading.bin", packed.read_text())
            self.assertEqual(len(runs.read_text().splitlines()), 2)
            xbe.write_bytes(b"XBEH" + bytes(10000))
            done = build()
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn("no loading screen image", done.stdout + done.stderr)
            self.assertFalse(loading.exists())
            self.assertNotIn("loading.bin", packed.read_text())
            self.assertEqual(len(runs.read_text().splitlines()), 3)

    def test_rom_builder_goes_on_without_the_image(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            fsdir = folder / "fs"
            stale = fsdir / "ui" / "loading.bin"
            stale.parent.mkdir(parents=True)
            (folder / "maps").mkdir()
            (folder / "default.xbe").write_bytes(b"XBEH" + bytes(10000))
            (folder / "disc.iso").write_bytes(b"not a disc")
            for source, fails in ((folder / "maps", None), (folder / "disc.iso", None),
                                  (folder / "maps", OSError("unreadable"))):
                stale.write_bytes(b"an earlier build's")
                said = []
                builder = SimpleNamespace(source=SimpleNamespace(path=source), loading_image=None, log=said.append)
                if fails:
                    with patch.object(loading_image, "read_program", side_effect=fails):
                        RomBuilder.add_loading_image(builder, fsdir)
                else:
                    RomBuilder.add_loading_image(builder, fsdir)
                self.assertEqual(len(said), 1, said)
                self.assertEqual(builder.loading_image, b"")
                self.assertFalse(stale.exists())
            self.assertIn("could not be read", said[0])
            (folder / "default.xbe").write_bytes(b"XBEH" + program(picture(13)))
            said = []
            builder = SimpleNamespace(source=SimpleNamespace(path=folder / "maps"), loading_image=None, log=said.append)
            RomBuilder.add_loading_image(builder, fsdir)
            self.assertEqual(said, [])
            self.assertEqual(stale.read_bytes(), loading_image.convert(picture(13)))


if __name__ == "__main__":
    unittest.main()
