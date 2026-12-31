#!/usr/bin/env python3
"""Makes port/n64/order/<cartridge>.ld: the order the linker lays a cartridge's functions in.

The VR4300's instruction cache is direct mapped (16 KB, lines of 32 bytes): two functions of a frame that lie a
multiple of 16 KB apart push each other out at every call, 48 cycles a line.  The linker's own order is chance, and any
change of the code draws another.  An order file gives each function a frame runs a place of its own, and fills what is
left between them with code that did not run.  It moves code, it changes none.

The order is optional: a cartridge without one is linked in the linker's own order, and a name the program no longer
has is passed over.  It ages as functions change size: one that no longer fits moves those behind it.  In one heavy
match, with functions made longer at random, a model of the replay lost at most 0.25 ms of the 6.4 an order saved there
with 95 % of them on their place, up to 2.5 with 80 to 90 %, and most of it with 60 %.  Make it again when a release's
code is final.

Needed: the cartridge's build as the releases have it (tools/n64_build.py --release: a developer build's functions have
other sizes), its halo.elf, halo.elf.map and ROM, a C compiler, and ares (or another emulator whose debug server speaks
GDB's protocol and gives the memory).  The snapshots hold the game's data: keep them out of the repository.  About five
minutes, the play included.

1. In ares: Settings, Debug, the GDB server on, port 9123.  Open the ROM and start a game that is heavy to run: two to
   four players, bots, a large map.
2. While the game runs, once each in two or three such games:
       python3 -m tools.n64.function_order snapshot one.snap --elf build/n64/halo.elf
3. The order (90 seconds of search), then a build with it:
       python3 -m tools.n64.function_order make port/n64/order/multiplayer.ld --elf build/n64/halo.elf \\
           --rom build/n64/halo.z64 one.snap two.snap three.snap
4. How much of an order a program built with it still has.  Under 95 % of the functions on their place: an error (exit
   code 1), make it again.  With --rom and snapshots of that program, the cost of the misses now and with a new order as
   well.  More than 1 ms between them: make it again too.
       python3 -m tools.n64.function_order check port/n64/order/multiplayer.ld --elf build/n64/halo.elf
   The same for every program of a build folder, never an error, for the release builds (tools/release/programs.sh): a
   nightly with an old order runs, only slower.
       python3 -m tools.n64.function_order warn build/n64

The online cartridge's order comes from Multiplayer's games: make port/n64/order/online.ld, --elf, --rom and the
snapshots Multiplayer's, --for build/n64/online/halo.elf.  A snapshot the replay cannot go on from is left out (one taken
while the program waited for the sound's RSP task).
"""

import argparse
import bisect
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

CACHE = 16384          # the instruction cache, bytes
LINE = 32              # and its lines
REGISTERS = 71         # of the debug server: r0-r31, status, lo, hi, badvaddr, cause, pc, f0-f31, fcsr
RAM = 0x80000000
RAM_SIZE = 8 << 20
SPARE = 32             # bytes left empty for functions that grow
SPARE_EVERY = 2048     # in so many
FRAME = "display_get"  # called once a frame
START = "__function_order"  # the symbol the places count from
LEAST_ON_PLACE = 0.95  # check fails where fewer of the functions are on their places
MOST = 0.25            # of the lines the frames entered: a function with more is a wait that the replay does not know
# what the replay needs besides (function_order.c): the RSP's and the frame buffers' waits, a DMA under way
SYMBOLS = (FRAME, "drawing_mask", "ready_mask", "rspq_syncpoints_genid", "__rspq_syncpoints_done", "pi_state")


class Program:
    """halo.elf and the linker's map beside it"""

    def __init__(self, elf):
        self.path = Path(elf)
        self.data = data = self.path.read_bytes()
        if data[:6] != b"\x7fELF\x01\x02":
            sys.exit(f"{elf}: not a program of the N64")
        table, = struct.unpack_from(">I", data, 32)
        size, count, names = struct.unpack_from(">HHH", data, 46)
        headers = [struct.unpack_from(">10I", data, table + i * size) for i in range(count)]

        def text(strings, offset):
            start = strings[4] + offset
            return data[start:data.index(b"\0", start)].decode("latin-1")

        # name: (address, size, offset in the file)
        self.sections = {text(headers[names], h[0]): (h[3], h[5], h[4]) for h in headers if h[3] and h[5]}
        self.symbols = {}
        for h in headers:
            if h[1] == 2:
                for at in range(h[4], h[4] + h[5], 16):
                    name, value = struct.unpack_from(">II", data, at)
                    if value:
                        self.symbols.setdefault(text(headers[h[6]], name), value)
        self.pieces = self.read_map()

    def read_map(self):
        """the linker's input sections of code: address: (section, size, object file)"""
        path = self.path.with_name(self.path.name + ".map")
        lines = path.read_text(encoding="latin-1")
        lines = lines[lines.index("Linker script and memory map"):]
        found = {}
        for m in re.finditer(r"^ (\.text\S*|\.init|\.fini|\.boot)\s+0x([0-9a-f]{8,16})\s+0x([0-9a-f]+)\s+(\S.*)", lines, re.M):
            address, size = int(m[2], 16) & 0xFFFFFFFF, int(m[3], 16)
            if size and address >= RAM + 0x400:
                found[address] = (m[1], size, m[4])
        return found

    def code(self):
        """the pieces of .text, in the order of the addresses, and .text's start and end"""
        start, size, _ = self.sections[".text"]
        return sorted(a for a in self.pieces if start <= a < start + size), start, start + size

    def names(self):
        """address: the pattern that finds the piece in another link of the same source"""
        def general(name):  # (the compiler numbers the clones and the private names anew at each change)
            return re.sub(r"\.(lto_priv|constprop|isra|part|cold)\.\d+", r".\1.*", name)

        found = Counter(name for name, _, _ in self.pieces.values())

        def alone(pattern):  # (the linker's * takes dots too: .text.f.isra.* also finds .text.f.isra.0.constprop.0)
            if "*" not in pattern:
                return found[pattern] == 1
            fits = re.compile(re.escape(pattern).replace(r"\*", ".*")).fullmatch
            return sum(uses for name, uses in found.items() if fits(name)) == 1

        result = {}
        for address, (name, _, file) in self.pieces.items():
            member = re.search(r"([^/\\]+\.a)\((\S+)\)$", file)
            if name != ".text" and alone(general(name)):
                result[address] = f"*({general(name)})"
            elif member:
                result[address] = f"*{member[1]}:{member[2]}({name})"
            elif ".ltrans" in file:  # (a name twice in the game's code: by its number)
                result[address] = f"*({name})"
            else:
                result[address] = f"*{re.split(r'[/]', file)[-1]}({name})"
        return result


# ---------- the snapshot


class Debugger:
    """GDB's remote protocol, as much of it as a snapshot needs"""

    def __init__(self, host, port):
        try:
            self.socket = socket.create_connection((host, port), timeout=20)
        except OSError as error:
            sys.exit(f"no debug server at {host}:{port} ({error}): ares, Settings, Debug")
        self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.socket.settimeout(60)
        self.buffer = b""

    def answer(self):
        while True:
            start = self.buffer.find(b"$")
            end = self.buffer.find(b"#", start) if start >= 0 else -1
            if end >= 0 and len(self.buffer) >= end + 3:
                packet, self.buffer = self.buffer[start + 1:end], self.buffer[end + 3:]
                return packet.decode("latin-1")
            data = self.socket.recv(1 << 20)
            if not data:
                sys.exit("the emulator closed the connection")
            self.buffer += data

    def ask(self, command):
        self.socket.sendall(f"+${command}#{sum(command.encode()) & 255:02x}".encode())
        return self.answer()

    def run(self, command):
        """step or continue, until the program stops"""
        reply = self.ask(command)
        while reply[:1] not in "TS":
            reply = self.answer()

    def registers(self):
        reply = self.ask("g")
        while len(reply) < REGISTERS * 16:
            reply = self.answer()
        return [int(reply[16 * i:16 * i + 16], 16) for i in range(REGISTERS)]

    def memory(self, address, size):
        reply = self.ask(f"m{address:x},{size:x}")
        while len(reply) < 2 * size:
            if reply[:1] == "E":
                sys.exit(f"the emulator did not give the memory at {address:x}")
            reply = self.answer()
        return bytes.fromhex(reply)

    def leave(self):
        self.socket.sendall(b"+$c#63")
        time.sleep(0.2)
        self.socket.close()


def snapshot(args):
    program = Program(args.elf)
    stop = program.symbols[FRAME]
    debugger = Debugger(args.host, args.port)
    debugger.ask("?")
    debugger.ask(f"Z0,{stop:x},4")
    for _ in range(1000):  # (ares stops at each exception too: an interrupt that uses a float register)
        debugger.run("c")
        registers = debugger.registers()
        if registers[37] & 0xFFFFFFFF == stop:
            break
    else:
        sys.exit("the program does not come to a new frame: is a game running, and is this its halo.elf?")
    mask = debugger.memory(0xA430000C, 4)
    words = registers + [int.from_bytes(mask, "big")]
    ram = b"".join(debugger.memory(RAM + at, 0x4000) for at in range(0, RAM_SIZE, 0x4000))
    debugger.ask(f"z0,{stop:x},4")
    debugger.leave()
    args.out.write_bytes(struct.pack(f">{len(words)}Q", *words) + ram)
    same_build(args.out, program)
    print(f"{args.out}: {args.out.stat().st_size} bytes; the game runs on")


def same_build(path, program):
    """ends when the snapshot is not one of this program, or was taken in an interrupt"""
    address, size, offset = program.sections[".text"]
    with open(path, "rb") as file:
        words = struct.unpack(f">{REGISTERS + 1}Q", file.read((REGISTERS + 1) * 8))
        file.seek(address - RAM, os.SEEK_CUR)
        if file.read(size) != program.data[offset:offset + size]:
            sys.exit(f"{path}: a snapshot of another program than {program.path}")
    if words[32] & 6:
        sys.exit(f"{path}: taken in an interrupt")


# ---------- the places


def run_helper(program, args, seconds):
    """function_order.c: address of a piece that ran: (its place in the cache, its size, the lines entered); the cost of the
    misses, ms a frame, with today's places and with these"""
    compiler = next((c for c in (os.environ.get("CC"), "cc", "gcc", "clang") if c and shutil.which(c.split()[0])), None)
    if not compiler:
        sys.exit("no C compiler (cc, gcc, clang or $CC)")
    for path in args.snapshots:
        same_build(path, program)
    code, start, end = program.code()
    rows, at = [], start
    for address in code:
        name, size, _ = program.pieces[address]
        if address > at:
            rows.append((at, address - at, 0))
        rows.append((address, size, int(name.startswith(".text"))))
        at = address + size
    rows.append((at, end - at, 0))
    rows += [(a, size, 0) for name, (a, size, _) in program.sections.items() if name in (".cold", ".rodata")]
    rows.append((RAM, 0x400, 0))
    # (and the heap, where the modules' code is)
    at = max(address + size for address, size, _ in program.sections.values()) + CACHE - 1 & -CACHE
    rows += [(a, CACHE, 0) for a in range(at, RAM + RAM_SIZE, CACHE)]
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        helper = folder / "function_order"
        subprocess.run([*compiler.split(), "-O2", "-o", helper, Path(__file__).with_suffix(".c"), "-lm"], check=True)
        (folder / "pieces").write_text("".join(f"{a:x} {size:x} {movable}\n" for a, size, movable in sorted(rows) if size))
        (folder / "symbols").write_text("".join(f"{name} {program.symbols[name]:x}\n" for name in SYMBOLS
                                                if name in program.symbols))
        done = subprocess.run([helper, folder / "pieces", folder / "result", str(seconds), str(args.frames), args.rom,
                               folder / "symbols", *args.snapshots], stdout=subprocess.PIPE, text=True)
        if done.returncode:
            print(done.stdout, end="")
            sys.exit(done.returncode)
        lines = done.stdout.splitlines()
        print("\n".join(lines[:-1]))
        ran = {}
        for line in (folder / "result").read_text().splitlines():
            address, place, size, entered = line.split()
            ran[int(address, 16)] = int(place, 16), int(size, 16), int(entered)
    warning = wait_seen(ran, program.names())
    if warning:
        print(warning, file=sys.stderr)
    return ran, *map(float, lines[-1].split()[1:])


def wait_seen(ran, names):
    """a warning when one function has more than MOST of the lines the frames entered, else None: a wait that
    function_order.c does not end (a new one, or a name of SYMBOLS that the program no longer has) counts as work"""
    total = sum(entered for _, _, entered in ran.values())
    address, most = max(((a, entered) for a, (_, _, entered) in ran.items()), key=lambda item: item[1], default=(0, 0))
    if most <= MOST * total:
        return None
    return (f"WARNING: {names.get(address, hex(address))} has {100 * most / total:.0f} % of the lines the frames entered: "
            "a wait that the replay does not know (SYMBOLS)? The order would be made from it")


def alignment(address):
    """what a piece may ask for at the most, by where the linker put it (the map does not tell)"""
    return min(address & -address, LINE)


class Fillers:
    """the pieces that did not run, to fill the room between those that did"""

    def __init__(self, pieces):
        self.pieces = sorted(pieces)  # (size, alignment, name)

    def take(self, room):
        """the largest piece that fits, or two that fill the room better; none: []"""
        limit = bisect.bisect_left(self.pieces, (room + 1,))
        if not limit:
            return []
        best = self.pieces[limit - 1][0], limit - 1
        if best[0] < room < 4096:
            low, high = 0, limit - 1
            while low < high:
                both = self.pieces[low][0] + self.pieces[high][0]
                if best[0] < both <= room:
                    best = both, high, low
                if both < room:
                    low += 1
                else:
                    high -= 1
        return [self.pieces.pop(i) for i in best[1:]]

    def fill(self, at, goal):
        """the pieces to put from at on, and where the last one ends (goal at the most)"""
        names, room = [], goal - at
        while room >= 8:
            chosen = self.take(room)
            room = goal - at if chosen else 0
            for piece in chosen:
                size, align, name = piece
                begin = (at + align - 1) & -align
                if begin + size <= goal:
                    names.append(name)
                    at = begin + size
                    room = goal - at
                else:  # (it fits only without its alignment: something smaller)
                    bisect.insort(self.pieces, piece)
                    room = min(room, size) - 1
        return names, at


def lay_out(places, fillers, start, spare):
    """places: name: (place in the cache, size).  The script's lines, and where the last piece ends.  Each place is set
    by itself, so that a function that shrinks moves none; and every 2 KB some room stays empty, so that one that grows
    moves those up to it only"""
    waiting, at, lines, emptied = dict(places), start, [], start
    fillers = Fillers(fillers)
    while waiting:
        name = min(waiting, key=lambda n: ((waiting[n][0] - at) % CACHE, -waiting[n][1], n))
        place, size = waiting.pop(name)
        goal = at + (place - at) % CACHE
        empty = spare if goal - emptied >= SPARE_EVERY and goal - at >= spare else 0
        names, at = fillers.fill(at, goal - empty)
        if goal - at >= spare:
            emptied = goal
        lines += names
        lines.append(f". = MAX(., {START} + 0x{goal - start:x}); {name}")
        at = goal + size
    return lines, at


def make(args):
    program = Program(args.elf)
    ran, before, after = run_helper(program, args, args.seconds)
    names = program.names()
    target = Program(args.for_elf) if args.for_elf else program
    # the pieces that make 99 % of the lines a frame enters; the others are few, and fill the gaps as well as any
    total, sum_, places = sum(entered for _, _, entered in ran.values()), 0, {}
    here = {name: address for address, name in target.names().items()}
    code, start, _ = target.code()
    for address, (place, size, entered) in sorted(ran.items(), key=lambda item: -item[1][2]):
        if sum_ >= args.keep * total:
            break
        sum_ += entered
        if names[address] in here:
            places[names[address]] = place, target.pieces[here[names[address]]][1]
    target_names = target.names()
    movable = [a for a in code if target.pieces[a][0].startswith(".text")]
    fillers = [(target.pieces[a][1], alignment(a), target_names[a]) for a in movable if target_names[a] not in places]
    first = next((a + target.pieces[a][1] for a in code if target.pieces[a][0] == ".boot"), start)
    first = (first + LINE - 1) & -LINE
    lines, end = lay_out(places, fillers, first, args.spare)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(f"""/* The order of the functions a frame runs, for the instruction cache: made by tools/n64/function_order.py (its text says
how), which halo64.ld includes. A name the program no longer has is passed over. {len(places)} functions placed;
the misses of the frames it was made from: {before:.1f} ms a frame before, {after:.1f} after. */
. = ALIGN({LINE});
{START} = .;
""" + "\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"{args.out}: {len(places)} functions placed in {end - first} bytes, {len(lines) - len(places)} others between them; "
          f"the misses: {before:.2f} -> {after:.2f} ms a frame")


# ---------- the check


def compare(order, program):
    """an order file's text and a program linked with it: (how many functions have a place, those of them that moved: by how
    much, name; those that are gone, how many of the others are)"""
    if START not in program.symbols:
        sys.exit(f"{program.path} was built without an order")
    names = {name: address for address, name in program.names().items()}
    start, gone, moved, placed, fillers_gone = program.symbols[START], [], [], 0, 0
    for line in order.splitlines():
        m = re.fullmatch(r"(?:\. = MAX\(\., \w+ \+ 0x([0-9a-f]+)\); )?(\*.*\))", line)
        if not m:
            continue
        address = names.get(m[2])
        if address is None:
            fillers_gone += not m[1]
            if m[1]:
                gone.append(m[2])
        elif m[1]:
            placed += 1
            off = address - start - int(m[1], 16)
            if off:
                moved.append((off, m[2]))
    if not placed + len(gone):
        sys.exit(f"the order of {program.path} gives no function a place")
    return placed + len(gone), moved, gone, fillers_gone


def check(args):
    program = Program(args.elf)
    placed, moved, gone, fillers_gone = compare(args.order.read_text(encoding="utf-8"), program)
    on_it = placed - len(moved) - len(gone)
    print(f"{placed} functions with a place: {on_it} on it ({100 * on_it / placed:.1f} %), {len(moved)} moved, "
          f"{len(gone)} no longer in the program ({fillers_gone} of the others neither)")
    for off, name in sorted(moved, key=lambda item: -abs(item[0]))[:10]:
        print(f"  {off:+6d} bytes  {name}")
    for name in gone[:10]:
        print(f"  gone          {name}")
    if args.snapshots:
        if not args.rom:
            sys.exit("--rom: the ROM of the snapshots")
        _, now, possible = run_helper(program, args, args.seconds)
        print(f"the misses of the instruction cache: {now:.2f} ms a frame, {possible:.2f} with a new order"
              + (": worth making again" if now - possible > 1 else ""))
    if on_it < LEAST_ON_PLACE * placed:
        # (a failure for a script)
        print(f"less than {100 * LEAST_ON_PLACE:.0f} % of {args.order} on its place in {args.elf}: make the order again")
        return 1
    return 0


def warn(args):
    """check for each program of a build folder, with the order that it was linked with (function_order.ld beside it): a
    line each, then one warning of GitHub's that names those to be made again. Nothing here ends a build"""
    old = []
    for folder in [args.build, *sorted({path.parent for name in ("halo.elf", "function_order.ld") for path in args.build.glob(f"*/{name}")})]:
        try:
            order = (folder / "function_order.ld").read_text(encoding="utf-8")
            placed, moved, gone, _ = compare(order, Program(folder / "halo.elf"))
            on_it = placed - len(moved) - len(gone)
            said, fits = f"{on_it} of {placed} ({100 * on_it / placed:.1f} %)", on_it >= LEAST_ON_PLACE * placed
        except (Exception, SystemExit) as error:
            said, fits = f"not checked ({error})", False
        said = " ".join(f"{'multiplayer' if folder == args.build else folder.name}: {said}".split())
        print(f"functions on their place: {said}")
        if not fits:
            old.append(said)
    if old:
        # (GitHub reads %25 as %)
        print(f"::warning title=The order of the functions is old::On their place: {', '.join(old)}. The programs run, only "
              "slower. Make it again before a stable version: port/n64/docs/RELEASING.md".replace("%", "%25"))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("warn")
    command.set_defaults(function=warn)
    command.add_argument("build", type=Path, help="the build folder (build/n64)")
    for name, function in (("snapshot", snapshot), ("make", make), ("check", check)):
        command = commands.add_parser(name)
        command.set_defaults(function=function)
        if name == "snapshot":
            command.add_argument("out", type=Path)
            command.add_argument("--host", default="127.0.0.1")
            command.add_argument("--port", type=int, default=9123)
        else:
            command.add_argument("out" if name == "make" else "order", type=Path, help="port/n64/order/<cartridge>.ld")
            command.add_argument("snapshots", type=Path, nargs="+" if name == "make" else "*")
            command.add_argument("--rom", type=Path, required=name == "make", help="the ROM the snapshots were taken of")
            command.add_argument("--frames", type=int, default=6, help="to replay of each snapshot (default 6)")
            command.add_argument("--seconds", type=float, default=90 if name == "make" else 30, help="of search")
        if name == "make":
            command.add_argument("--keep", type=float, default=0.99, help="the part of the lines entered to place functions for")
            command.add_argument("--spare", type=int, default=SPARE,
                                 help=f"bytes left empty in every {SPARE_EVERY} for functions that grow (default {SPARE}): "
                                      "0 saves about 4 KB of memory, and the order ages several times as fast")
            command.add_argument("--for", dest="for_elf", type=Path,
                                 help="another build's halo.elf the order is for (the snapshots' own by default)")
        command.add_argument("--elf", type=Path, required=True, help="the build's halo.elf, its halo.elf.map beside it")
    args = parser.parse_args(argv)
    return args.function(args)


if __name__ == "__main__":
    sys.exit(main())
