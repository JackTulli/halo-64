"""tools/n64/function_order.py: the layout, the names, the replay with a program of a few instructions, and the build's use of
an order file; writes only into temporary directories."""
import contextlib
import io
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.n64 import function_order as fo  # noqa: E402


class LayOut(unittest.TestCase):
    def positions(self, lines, sizes, aligned):
        """what the linker makes of the lines: name: address"""
        at, result = 0, {}
        for line in lines:
            name = line
            if line.startswith(". = MAX"):
                place, name = line.split("; ")
                at = max(at, int(place.split("0x")[1].rstrip(")"), 16))
            at = (at + aligned.get(name, 4) - 1) & -aligned.get(name, 4)
            result[name] = at
            at += sizes[name]
        return result

    def test_each_place_is_kept_and_the_room_filled(self):
        places = {f"*(.text.hot{i})": (i * 7936 % fo.CACHE & -fo.LINE, 200 + 88 * i) for i in range(40)}
        fillers = [(size, 8 if size % 3 else 32, f"*(.text.cold{size})") for size in range(8, 6000, 24)]
        lines, end = fo.lay_out(places, fillers, 0, 32)
        sizes = {name: size for name, (_, size) in places.items()} | {name: size for size, _, name in fillers}
        at = self.positions(lines, sizes, {name: align for _, align, name in fillers})
        for name, (place, _) in places.items():
            self.assertEqual(at[name] % fo.CACHE, place, name)
        order = sorted(at, key=at.get)
        for one, two in zip(order, order[1:]):
            self.assertLessEqual(at[one] + sizes[one], at[two])
        self.assertEqual(len(lines), len(set(lines)))
        self.assertLess(end - sum(sizes[name] for name in at), 0.05 * end)
        # a function that shrinks moves none; one that grows by the spare room moves those of its 2 KB or so
        first = next(line.split("; ")[1] for line in lines if line.startswith(". = MAX"))
        smaller = self.positions(lines, sizes | {first: sizes[first] - 64}, {})
        self.assertTrue(all(smaller[name] == at[name] for name in places))
        larger = self.positions(lines, sizes | {first: sizes[first] + 32}, {name: align for _, align, name in fillers})
        self.assertLess(sum(larger[name] != at[name] for name in places), 8)

    def test_names_survive_another_link(self):
        program = SimpleNamespace(pieces={
            1: (".text.biped_update", 8, "halo.elf.ltrans3.ltrans.o"),
            2: (".text.put.lto_priv.12", 8, "halo.elf.ltrans4.ltrans.o"),
            3: (".text.twice.lto_priv.0", 8, "halo.elf.ltrans4.ltrans.o"),
            4: (".text.twice.lto_priv.1", 8, "halo.elf.ltrans5.ltrans.o"),
            5: (".text", 8, "/sdk/lib/libc.a(libc_a-memcpy.o)"),
            6: (".text", 8, "build/n64/obj/port/n64/src/n64_main.o"),
            7: (".text.clone.isra.0", 8, "halo.elf.ltrans6.ltrans.o"),  # (the first's pattern would find both)
            8: (".text.clone.isra.0.constprop.0", 8, "halo.elf.ltrans6.ltrans.o")})
        self.assertEqual(fo.Program.names(program), {
            1: "*(.text.biped_update)", 2: "*(.text.put.lto_priv.*)", 3: "*(.text.twice.lto_priv.0)",
            4: "*(.text.twice.lto_priv.1)", 5: "*libc.a:libc_a-memcpy.o(.text)", 6: "*n64_main.o(.text)",
            7: "*(.text.clone.isra.0)", 8: "*(.text.clone.isra.*.constprop.*)"})


class Check(unittest.TestCase):
    ORDER = "".join(f". = MAX(., {fo.START} + 0x{i * 0x100:x}); *(.text.hot{i})\n*(.text.cold{i})\n" for i in range(40))

    @staticmethod
    def program(addresses, **symbols):
        return SimpleNamespace(symbols=symbols or {fo.START: 0x1000}, path="halo.elf",
                               names=lambda: {a: f"*(.text.{n})" for n, a in addresses.items()})

    def check(self, addresses, text=ORDER):
        """check's exit code and text: an order of 40 functions 0x100 apart, and a program that has them at addresses"""
        with tempfile.TemporaryDirectory() as folder:
            order = Path(folder) / "order.ld"
            order.write_text(text)
            program = self.program(addresses)
            with mock.patch.object(fo, "Program", lambda elf: program), contextlib.redirect_stdout(io.StringIO()) as text:
                return fo.main(["check", str(order), "--elf", "halo.elf"]), text.getvalue()

    def test_a_program_that_no_longer_fits_fails(self):
        right = {f"hot{i}": 0x1000 + i * 0x100 for i in range(40)}
        self.assertEqual(self.check(right)[0], 0)
        two = right | {"hot3": right["hot4"], "hot4": right["hot3"]}
        code, text = self.check(two)
        self.assertEqual(code, 0)
        self.assertIn("40 functions with a place: 38 on it (95.0 %), 2 moved, 0 no longer in the program (40 of the others neither)", text)
        self.assertNotIn("again", text)
        self.assertEqual(self.check(two | {"hot9": right["hot9"] + 32})[0], 1)
        code, text = self.check({n: a for n, a in two.items() if n != "hot9"})
        self.assertEqual(code, 1)
        self.assertIn("37 on it (92.5 %), 2 moved, 1 no longer", text)
        self.assertIn("less than 95 % of ", text)
        for gone, code in (2, 0), (3, 1):
            self.assertEqual(self.check({n: a for n, a in list(right.items())[gone:]})[0], code, gone)
        for order in "", "/* an order */\n*(.text.cold1)\n":
            with self.assertRaisesRegex(SystemExit, "gives no function a place"):
                self.check(right, order)

    def test_a_build_only_warns(self):
        right = {f"hot{i}": 0x1000 + i * 0x100 for i in range(40)}
        enough, few = (dict(list(right.items())[gone:]) for gone in (2, 3))               # (95 % of 40: 38)
        programs = {"": enough, "campaign": few, "custom": right, "online": right, "pc-expansion": None, "map-packs": right}
        orders = {name: "" if name == "online" else self.ORDER for name in programs}
        def program(elf):
            name = elf.parent.relative_to(folder).as_posix().rstrip(".")
            if programs[name] is None:
                raise struct.error("no ELF:\ntwo lines")
            return self.program(programs[name], **({"main": 1} if name == "custom" else {}))
        def warn():
            with mock.patch.object(fo, "Program", program), contextlib.redirect_stdout(io.StringIO()) as text:
                self.assertEqual(fo.main(["warn", str(folder)]), 0)
            return text.getvalue().splitlines()
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            for name, order in orders.items():
                (folder / name).mkdir(exist_ok=True)
                (folder / name / "function_order.ld").write_text(order)
            *lines, last = warn()
            self.assertEqual([line.split(": ")[1:3] for line in lines[:2]], [["multiplayer", "38 of 40 (95.0 %)"], ["campaign", "37 of 40 (92.5 %)"]])
            self.assertEqual(len(lines), len(programs))
            self.assertRegex(last, "^::warning title=[^:]*::")
            self.assertNotIn("% ", last.replace("%25", ""))
            for said in ("campaign: 37 of 40 (92.5 %25)", "custom: not checked (halo.elf was built without an order)",
                         "online: not checked (the order of halo.elf gives no function a place)", "pc-expansion: not checked (no ELF: two lines)"):
                self.assertIn(said, last)
            for fits in "multiplayer", "map-packs":
                self.assertNotIn(fits, last)
            for name in "campaign", "custom", "online", "pc-expansion":
                shutil.rmtree(folder / name)
            self.assertEqual(len(warn()), 2)                                            # (all fit: no warning)
            (folder / "map-packs" / "halo.elf").touch()
            (folder / "map-packs" / "function_order.ld").unlink()                       # (a program without the file)
            self.assertIn("map-packs: not checked (", warn()[-1])


@unittest.skipUnless(shutil.which("cc"), "needs a C compiler")
class Replay(unittest.TestCase):
    def test_two_functions_on_one_place_are_parted(self):
        frame, one, two = 0x1000, 0x2000, 0x6000  # (one and two: 16 KB apart)
        jal = lambda target: 3 << 26 | target >> 2
        code = {frame: [0x24100004,                                                     # li s0, 4
                        jal(one), 0, jal(two), 0,
                        0x2610FFFF, 0x1600FFFA, 0,                                      # s0--, bnez to the first jal
                        2 << 26 | frame >> 2, 0],
                one: [0x03E00008, 0], two: [0x03E00008, 0]}                             # jr ra
        ram = bytearray(fo.RAM_SIZE)
        for address, words in code.items():
            struct.pack_into(f">{len(words)}I", ram, address, *words)
        registers = [0] * 72
        registers[37] = 0x80000000 + frame
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            subprocess.run(["cc", "-O1", "-o", folder / "helper", ROOT / "tools/n64/function_order.c", "-lm"], check=True)
            (folder / "pieces").write_text(f"{frame:x} 40 1\n{one:x} 8 1\n{two:x} 8 1\n")
            (folder / "symbols").write_text(f"display_get {0x80000000 + frame:x}\n")
            (folder / "rom").write_bytes(b"\0" * 64)
            (folder / "snapshot").write_bytes(struct.pack(">72Q", *registers) + ram)
            # (one that calls the first function, then runs into what is no instruction: it is left out)
            struct.pack_into(">I", ram, two, 0x0000004C)
            (folder / "unfit").write_bytes(struct.pack(">72Q", *registers) + ram)
            for seconds in "0", "1":
                out = subprocess.run([folder / "helper", folder / "pieces", folder / "result", seconds, "3", folder / "rom",
                                      folder / "symbols", folder / "unfit", folder / "snapshot"],
                                     check=True, capture_output=True, text=True).stdout
                self.assertIn("unfit: left out", out)
                before, after = map(float, out.split()[-2:])
                # one and two, four times a frame: 8 misses; apart: once each in three frames, and frame's two lines
                miss = 48 * 1000 / 93.75e6
                self.assertAlmostEqual(before, (24 + 2) / 3 * miss, delta=0.0006)
                self.assertAlmostEqual(after, before if seconds == "0" else 4 / 3 * miss, delta=0.0006)

    def test_a_wait_for_a_picture_is_no_work(self):
        # (it waits without a time limit: a replay that does not end it leaves the snapshot out. The picture that a frame draws
        # is not taken from it)
        frame, display, drawing, ready = 0x1000, 0x2000, 0x4000, 0x4004
        code = {frame: [3 << 26 | display >> 2, 0,
                        0x8D090000 | drawing, 0x11200003, 0, 2 << 26 | frame >> 2, 0,   # its picture gone: what is no instruction
                        0x0000004C],
                display: [0x3C088000,
                          0x8D090000 | drawing, 0x1520FFFE, 0,                          # until each of these is 0
                          0x8D090000 | ready, 0x1520FFFE, 0,
                          0x34090001, 0xAD090000 | drawing, 0xAD090000 | ready,         # a picture is drawn, one waits
                          0x03E00008, 0],
                drawing: [1], ready: [2]}
        ram = bytearray(fo.RAM_SIZE)
        for address, words in code.items():
            struct.pack_into(f">{len(words)}I", ram, address, *words)
        registers = [0] * 72
        registers[8], registers[31], registers[37] = 0x80000000, 0x80000000 + frame + 8, 0x80000000 + display
        names = {"display_get": display, "drawing_mask": drawing, "ready_mask": ready}
        self.assertLessEqual(set(names), set(fo.SYMBOLS))
        pieces = {0x80000000 + a: (f".text.{n}", 4 * len(code[a]), "") for n, a in (("frame", frame), ("display_get", display))}
        program = SimpleNamespace(symbols={n: 0x80000000 + a for n, a in names.items()}, pieces=pieces, path="halo.elf",
                                  sections={".text": (0x80001000, 0x3000, 0)}, data=bytes(ram[0x1000:0x4000]),
                                  code=lambda: (sorted(pieces), 0x80001000, 0x80004000),
                                  names=lambda: {a: f"*({n})" for a, (n, _, _) in pieces.items()})
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "rom").write_bytes(b"\0" * 64)
            (folder / "snapshot").write_bytes(struct.pack(">72Q", *registers) + ram)
            args = SimpleNamespace(frames=3, rom=folder / "rom", snapshots=[folder / "snapshot"])
            with contextlib.redirect_stdout(io.StringIO()) as said, contextlib.redirect_stderr(io.StringIO()) as warned:
                fo.run_helper(program, args, 0)
        self.assertRegex(said.getvalue(), r"snapshot: 3 frames, \d\d instructions")
        # (two functions: one has more than a quarter of the lines)
        self.assertRegex(warned.getvalue(), r"WARNING: \*\(\.text\.\w+\) has \d+ % ")

    def test_a_wait_that_is_counted_is_said(self):
        ran = {0x80001000: (0, 64, 74), 0x80002000: (64, 64, 26)} | {0x80003000 + 64 * i: (0, 64, 2) for i in range(100)}
        names = {0x80001000: "*(.text.new_wait)"}
        self.assertIsNone(fo.wait_seen(ran, names))                                     # 74 of 300
        self.assertIsNone(fo.wait_seen({}, names))
        for lines, share in (76, 25), (300, 57):                                        # (76 of 302: 25.2 %)
            self.assertRegex(fo.wait_seen(ran | {0x80001000: (0, 64, lines)}, names), rf"WARNING: .*new_wait\) has {share} % ")


class Build(unittest.TestCase):
    def test_an_order_is_used_where_there_is_one(self):
        with tempfile.TemporaryDirectory(prefix="halo order ") as folder:
            base = Path(folder)
            env = dict(os.environ, N64_INST=str(base / "sdk"), TINY3D=str(base / "tiny3d"))
            subprocess.run([sys.executable, str(ROOT / "tools/n64_build.py"), "--build-dir", str(base / "out")], cwd=ROOT, env=env,
                           check=True, capture_output=True)
            text = (base / "out/build.ninja").read_text().replace("$\n    ", "")
            blocks = {b.split(":")[0]: b for b in text.split("\nbuild ")}
            for name, path in (("multiplayer", ""), ("campaign", "campaign/"), ("online", "online/"), ("custom", "custom/")):
                link = next(b for k, b in blocks.items() if k.endswith(f"out/{path}halo.elf") and " link " in b.split("\n")[0])
                copied = f"port/n64/order/{name}.ld" in text
                self.assertEqual(copied, (ROOT / f"port/n64/order/{name}.ld").is_file(), name)
                self.assertIn("-ffunction-sections", link.split("ldflags = ")[1])
                self.assertIn(f"{path}function_order.ld", link)
                if not copied:
                    self.assertEqual((base / f"out/{path}function_order.ld").read_bytes(), b"")


if __name__ == "__main__":
    unittest.main()
