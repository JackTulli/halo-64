#!/usr/bin/env python3
"""Generates the N64 build's stand-ins for code it leaves out.

    python3 tools/n64_stubs.py build/n64/undef.txt > port/n64/game/n64_stubs_generated.c

The N64 build drops whole subsystems (AI, networking, the menus, sound, the
Xbox renderer: port/n64/port.json); what the remaining game still calls in
them is defined here as doing nothing: functions return zero (NONE-like
values are listed in OVERRIDES), data is zeroed. Each stand-in is written
from the declaration the game sees, so its types are the real ones (a
function returning real must return 0.0 in the floating point register,
one returning a structure must fill the caller's buffer). A number or a
pointer is returned as a plain 0: the link-time optimisation then puts the
answer in place of the call and drops what it guards (a stand-in that
cleared its result with memset was a call to memset each time, and the game
asks some of them for every object every tick: game_in_editor,
network_game_distributed, cinematic_in_progress).

Symbols the platform layer implements by hand are skipped: list them in
port/n64/stubs_skip.txt.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMMENT = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)
PREPROC = re.compile(r"^\s*#.*?(?<!\\)$", re.M | re.S)

# return types whose zero is a plain 0 (pointers too); anything else, a
# structure, is cleared with memset
SCALAR_TYPES = {
    "boolean", "char", "signed char", "unsigned char", "byte",
    "short", "unsigned short", "word", "int", "unsigned int",
    "long", "unsigned long", "dword", "real", "float", "double",
}

# functions whose "nothing happened" answer is not zero
OVERRIDES = {
    "global_network_game_server_get": "return NULL;",
    "global_network_game_client_get": "return NULL;",
    # no network object index: the object takes any free one
    "network_objects_new_object_index": "return NONE;",
    # sounds, decals and dynamic geometry that were not made
    "game_looping_sound_new": "return NONE;",
    "object_impulse_sound_new": "return NONE;",
    "unattached_impulse_sound_new": "return NONE;",
    "unattached_looping_sound_start": "return NONE;",
    "unspatialized_impulse_sound_new": "return NONE;",
    "rasterizer_decal_vertices_new": "return NONE;",
    "rasterizer_dynamic_triangles_new": "return NONE;",
    "rasterizer_dynamic_vertices_new": "return NONE;",
    # the Linux port's distributed-netcode hooks: a local game deals its
    # own damage and deletes its own objects
    "network_damage_deals": "return TRUE;",
    "network_objects_may_delete": "return TRUE;",
    # sound scenery is an object like any other (it just makes no sound)
    "sound_scenery_new": "return TRUE;",
}


def load_texts():
    texts = {}
    for path in sorted((ROOT / "source").rglob("*")):
        if path.suffix in (".h", ".c") and path.is_file():
            text = COMMENT.sub(" ", path.read_text(encoding="latin-1"))
            texts[path] = text
    return texts


def top_level(text):
    """the text with function bodies blanked (brace depth > 0)"""
    out = []
    depth = 0
    for ch in text:
        if ch == "{":
            depth += 1
            out.append(" ")
        elif ch == "}":
            depth -= 1
            out.append(" " if depth else ";")
        else:
            out.append(ch if depth == 0 else (" " if ch != "\n" else "\n"))
    return "".join(out)


def find_declaration(name, texts, tops):
    func = re.compile(r"(?:^|;|\n)\s*((?:extern\s+)?[A-Za-z_][\w\s\*]*?[\s\*])" + re.escape(name) +
                      r"\s*\(([^;{}]*?)\)\s*;", re.S)
    data = re.compile(r"(?:^|;|\n)\s*extern\s+([A-Za-z_][\w\s\*]*?[\s\*])" + re.escape(name) +
                      r"\s*((?:\[[^\]]*\])*)\s*;", re.S)
    # headers first, then sources (a .c file's own prototype)
    order = sorted(texts, key=lambda p: (p.suffix != ".h", str(p)))
    for path in order:
        top = tops[path]
        if name not in top:
            continue
        m = func.search(top)
        if m and "typedef" not in m.group(1):
            return "func", path, m.group(1), m.group(2)
        m = data.search(top)
        if m:
            return "data", path, m.group(1), m.group(2)
    return None


def renamed():
    """what the port's prefix header calls differently: the linker's name -> the game's
    (console_close, a function of libdragon's too, is halo_console_close)"""
    text = (ROOT / "port/n64/include/halo_n64_prefix.h").read_text()
    return {new: old for old, new in re.findall(r"^#define (\w+) (halo_\1)\s*$", text, re.M)}


def clean(text):
    text = PREPROC.sub(" ", text)
    return " ".join(text.split())


def main():
    own = renamed()
    names = [line.split()[-1] for line in open(sys.argv[1]) if line.strip()]
    names = [own.get(name, name) for name in names]
    skip_file = ROOT / "port/n64/stubs_skip.txt"
    skip = set()
    if skip_file.exists():
        skip = {l.split("#")[0].strip() for l in skip_file.read_text().splitlines()} - {""}
    texts = load_texts()
    tops = {p: top_level(t) for p, t in texts.items()}
    headers = set()
    funcs, datas, missing = [], [], []
    for name in names:
        if name in skip:
            continue
        found = find_declaration(name, texts, tops)
        if not found:
            missing.append(name)
            continue
        kind, path, rtype, rest = found
        rtype = clean(rtype).replace("extern ", "").strip()
        rtype = re.sub(r"\b(static|__inline|_inline|__forceinline|__cdecl|__stdcall|WINAPI)\b", "", rtype).strip()
        if path.suffix == ".h":
            headers.add(path)
        if kind == "func":
            funcs.append((name, rtype, clean(rest), path))
        else:
            datas.append((name, rtype, clean(rest), path))
    print("/* generated by tools/n64_stubs.py - do not edit (see that script) */")
    print()
    print('#include "cseries.h"')
    for h in sorted(headers, key=str):
        rel = h.relative_to(ROOT / "source")
        print(f'#include "{rel}"')
    print("#include <string.h>")
    print()
    for name, rtype, dims, path in datas:
        # an array the declaration leaves unsized: room enough for a flag
        dims = dims.replace("[]", "[16]")
        print(f"{rtype} {name}{dims}; /* {path.relative_to(ROOT)} */")
    print()
    for name, rtype, params, path in funcs:
        params = params or "void"
        if name in OVERRIDES:
            body = OVERRIDES[name]
        elif rtype == "void":
            body = ""
        elif rtype.endswith("*") or rtype in SCALAR_TYPES:
            body = "return 0;"
        else:
            body = f"{rtype} result; memset(&result, 0, sizeof(result)); return result;"
        print(f"{rtype} {name}({params}) {{ {body} }} /* {path.relative_to(ROOT)} */")
    if missing:
        print()
        print("/* no declaration found: " + " ".join(missing) + " */")
    sys.stderr.write(f"{len(funcs)} functions, {len(datas)} data, {len(missing)} missing, {len(headers)} headers\n")


if __name__ == "__main__":
    main()
