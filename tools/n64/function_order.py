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

Between two orders the functions change size and name: those behind one that grew leave their places, and the room of
fillers that shrank or left the program stays empty.  That is memory a game does not have (31 to 42 KB at the end of
December 2026).  refill mends both from a build as above alone, without an emulator: each function gets its place in the
cache back, and the room between them is filled again from today's program.  Then build again.
       python3 -m tools.n64.function_order refill port/n64/order/multiplayer.ld --elf build/n64/halo.elf
It places no function that had no place, so it is no new order: a stable version needs one from make.  And check and
warn find every function on its place after it.  How old the order is, the file's first lines tell (how many functions
are left of those that make placed), and the misses (check with --rom and snapshots).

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
# what link-time optimization puts behind a function's name, by the use of the name elsewhere and by its calls
ENDINGS = re.compile(r"(\.(lto_priv|constprop|isra|part|cold)(\.(\d+|\*))?)+(?=\)$)")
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


def alignment(address, size):
    """what a piece may ask for at the most, by where the linker put it and by its size (the map does not tell; the assembler
    fills a section of code up to its alignment)"""
    return min(address & -address, size & -size, LINE)


class Fillers:
    """the pieces that did not run, to fill the room between those that did"""

    def __init__(self, pieces):
        self.pieces = {}  # alignment: [(size, name)], by size
        for size, align, name in sorted(pieces):
            self.pieces.setdefault(align, []).append((size, name))

    def largest(self, at, goal, taken=None):
        """the largest piece that fits between at and goal: (its size, its alignment, its index); none: None"""
        best = None
        for align, row in self.pieces.items():
            i = bisect.bisect_left(row, (goal - (at + align - 1 & -align) + 1,)) - 1
            i -= (align, i) == taken
            if i >= 0 and (best is None or row[i][0] > best[0]):
                best = row[i][0], align, i
        return best

    def take(self, at, goal):
        """the largest piece for the room from at to goal, or two, one behind the other, that fill more of it:
        [(alignment, (size, name))]"""
        best = self.largest(at, goal)
        if best is None:
            return []
        chosen, full = [best[1:]], best[0]
        for align, row in self.pieces.items() if goal - at < 4096 else ():
            begin = at + align - 1 & -align
            for i in range(bisect.bisect_left(row, (goal - begin + 1,)) - 1, -1, -1):
                if full == goal - at:
                    break
                second = self.largest(begin + row[i][0], goal, (align, i))
                if second and row[i][0] + second[0] > full:
                    chosen, full = [(align, i), second[1:]], row[i][0] + second[0]
        pieces = [(align, self.pieces[align][i]) for align, i in chosen]
        for align, piece in pieces:
            self.pieces[align].remove(piece)
        return pieces

    def fill(self, at, goal):
        """the pieces to put from at on, and where the last one ends (goal at the most)"""
        names = []
        while pieces := self.take(at, goal):
            for align, (size, name) in pieces:
                names.append(name)
                at = (at + align - 1 & -align) + size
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


def movable(program, places):
    """the pieces of .text that have no place, for Fillers"""
    names = program.names()
    return [(size, alignment(address, size), names[address]) for address in program.code()[0]
            for section, size, _ in [program.pieces[address]] if section.startswith(".text") and names[address] not in places]


def write_order(path, placed, said, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"""/* The order of the functions a frame runs, for the instruction cache: made by tools/n64/function_order.py (its text says
how), which halo64.ld includes. A name the program no longer has is passed over. {placed} functions placed;
{said} */
. = ALIGN({LINE});
{START} = .;
""" + "\n".join(lines) + "\n", encoding="utf-8", newline="\n")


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
    first = next((a + target.pieces[a][1] for a in code if target.pieces[a][0] == ".boot"), start)
    first = (first + LINE - 1) & -LINE
    lines, end = lay_out(places, movable(target, places), first, args.spare)
    write_order(args.out, len(places), f"the misses of the frames it was made from: {before:.1f} ms a frame before, {after:.1f} after.", lines)
    print(f"{args.out}: {len(places)} functions placed in {end - first} bytes, {len(lines) - len(places)} others between them; "
          f"the misses: {before:.2f} -> {after:.2f} ms a frame")


# ---------- the room between the places, filled again


def read_order(text):
    """an order file's lines: (the place, counted from START, or None for a filler, the name)"""
    for line in text.splitlines():
        m = re.fullmatch(r"(?:\. = MAX\(\., \w+ \+ 0x([0-9a-f]+)\); )?(\*.*\))", line)
        if m:
            yield (int(m[1], 16) if m[1] else None), m[2]


def today(order, program):
    """the functions that an order places, as this program has them: name: (place in the cache from START's on, size); those
    whose name ends another way: (old, new); those whose name no single function has now"""
    names, pieces = program.names(), program.pieces
    here = {names[a]: a for a in program.code()[0] if pieces[a][0].startswith(".text")}
    old = {name: place for place, name in read_order(order) if place is not None}
    places = {name: (place % CACHE, pieces[here[name]][1]) for name, place in old.items() if name in here}
    renamed, gone = [], []
    for name in [n for n in old if n not in here]:
        fits = [n for n in here if n not in places and ENDINGS.sub("", n) == ENDINGS.sub("", name)]
        if len(fits) == 1:
            renamed.append((name, fits[0]))
            places[fits[0]] = old[name] % CACHE, pieces[here[fits[0]]][1]
        else:
            gone.append(name)
    return places, renamed, gone


def overgrown(order, places, renamed):
    """the functions that reach over the place of the next one in the order: (by how many bytes, name, the next one)"""
    new = dict(renamed)
    row = sorted((place, new.get(name, name)) for place, name in read_order(order) if place is not None)
    row = [(place, name) for place, name in row if name in places]
    return [(place + places[name][1] - after, name, following)
            for (place, name), (after, following) in zip(row, row[1:]) if place + places[name][1] > after]


def refill(args):
    program = Program(args.elf)
    order = args.order.read_text(encoding="utf-8")
    places, renamed, gone = today(order, program)
    if not places:
        sys.exit(f"{args.order} gives no function of {program.path} a place")
    # (counted from START, as the file counts: it may have another place in the cache than when the order was made)
    fillers = movable(program, places)
    lines, end = lay_out(places, fillers, 0, args.spare)
    used = set(lines)
    full = sum(size for _, size in places.values()) + sum(size for size, _, name in fillers if name in used)
    code, start, stop = program.code()
    empty = stop - start - sum(program.pieces[a][1] for a in code)
    said = re.search(r"the misses of the frames it was made from: [^*]*?after\.", order)
    first = re.search(r"are left of (\d+)", order) or re.search(r"(\d+) functions placed", order)
    write_order(args.out or args.order, len(places), (said[0] + "\n" if said else "")
                + "Later the room between them was filled again for a changed program (refill)"
                + (f"; they are left of {first[1]}." if first else "."), lines)
    print(f"{args.out or args.order}: {len(places)} functions on their places in the cache, {len(lines) - len(places)} others "
          f"between them; {end - full} bytes of these {end} are empty, in the program's code now {empty}")
    for old, new in renamed:
        print(f"  another ending now: {old} -> {new}")
    for name in gone:
        print(f"  no single function has this name now, its place is filled: {name}")
    for more, name, following in overgrown(order, places, renamed):
        print(f"  {name}: {more} bytes over the place of {following} (each keeps its own, 16 KB or more apart)")


# ---------- the check


def compare(order, program):
    """an order file's text and a program linked with it: (how many functions have a place, those of them that moved: by how
    much, name; those that are gone, how many of the others are)"""
    if START not in program.symbols:
        sys.exit(f"{program.path} was built without an order")
    names = {name: address for address, name in program.names().items()}
    start, gone, moved, placed, fillers_gone = program.symbols[START], [], [], 0, 0
    for place, name in read_order(order):
        address = names.get(name)
        if address is None:
            fillers_gone += place is None
            if place is not None:
                gone.append(name)
        elif place is not None:
            placed += 1
            off = address - start - place
            if off:
                moved.append((off, name))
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
    command = commands.add_parser("refill")
    command.set_defaults(function=refill)
    command.add_argument("order", type=Path, help="port/n64/order/<cartridge>.ld")
    command.add_argument("--out", type=Path, help="the new order file (default: the order file itself)")
    command.add_argument("--spare", type=int, default=SPARE, help="as make's")
    command.add_argument("--elf", type=Path, required=True, help="the build's halo.elf, its halo.elf.map beside it")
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
