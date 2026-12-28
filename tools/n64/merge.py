"""Tags from another Xbox map, merged into a map before it is converted.

Firefight (port/n64/game/n64_firefight.c) needs the Covenant on the
multiplayer maps, whose cache files hold none: their bipeds, models,
animations, collision and shaders come from a campaign map (a30 has the
grunt, the jackal and the elite). merge_tags() appends the tags a set of
root tags needs to a map (an XboxMap, changed in place):

- a tag the map already has (the same group and name: the plasma weapons,
  most effects) is the map's own;
- groups the N64 does not use are left out (references to them become
  NONE): sound environments, unit HUD interfaces, actors; of a dialogue
  ('udlg') only the vocalizations Firefight plays are followed (the
  game's own pain and death sounds, the AI's few lines), the rest NONE;
  but a unit HUD interface the base map has under the same name stands
  in (a copied vehicle's seats keep their HUDs: the PC rocket Warthog's);
- the rest are copied: the source's tag data is mapped at IMPORT_BASE
  instead of TAG_BASE, its block, data and plain pointers moved there, and
  its tag references renumbered to the merged tags.

The converter (convert.py, models.py, level.py's textures, hud.py) then
sees one map.
"""

import struct

from .tagdefs import TagDefinitions
from .xboxmap import TAG_BASE, Tag

IMPORT_BASE = 0x50000000
NONE = 0xFFFFFFFF

# groups whose tags are not imported (references to them are cleared)
LEFT_OUT = {b"snde", b"unhi", b"actv", b"actr", b"DeLa", b"Soul", b"spk!"}
# a dialogue's vocalizations that are imported (unit_dialogue.c: the pain,
# scream and death sounds 6-19 the game plays itself; n64_firefight.c's
# killed enemy 53/55, new combat 108, unexpected enemy 111, grenade throw
# 115 and sighted 116, shooting 149, taunt 154, flee 156/158, melee 179,
# celebration 188)
DIALOG_VOCALIZATIONS = list(range(6, 20)) + [53, 55, 108, 111, 115, 116, 149, 154, 156, 158, 179, 188]
# groups for which the map's own first tag stands in (a biped's material
# effects: its footsteps)
STAND_INS = {b"foot"}

# the flamethrower's HUD, the one it hangs on, and those they are finished
# from (finish_flamethrower_hud); Halo PC's: the heat that its HUD warns at,
# in percent, the fuel left in the tank that it warns at, and its reticle's
# warnings, by the crosshair's type and the warning's picture (reload, low
# ammunition, none left)
FLAMETHROWER_HUDS = (r"weapons\flamethrower\flame thrower", r"ui\hud\master fuel", r"ui\hud\master plasma",
                     r"weapons\shotgun\shotgun")
FUEL_HEAT_CUTOFF = 60
FUEL_LOADED_CUTOFF = 20
FUEL_WARNINGS = ((3, 1), (10, 3), (8, 4))


def fourcc(text):
    return int.from_bytes(text, "big")


def merge_tags(base, source, roots, defs=None):
    """imports the (group, name) roots of the source map, and what they
    need, into the base map; returns the imported tags"""
    defs = defs or TagDefinitions()
    # Several additive packs (PC content, then Covenant) must not alias the
    # same imported virtual region. Existing tag addresses stay unchanged.
    import_base = IMPORT_BASE
    while any(b <= import_base < b + max(len(d), 0x04000000) for b, d in base.regions):
        import_base += 0x04000000
    left_out = {fourcc(g) for g in LEFT_OUT}
    stand_ins = {fourcc(g) for g in STAND_INS}
    own = {(t.group, t.name): t for t in base.tags}
    own_first = {}
    for t in base.tags:
        own_first.setdefault(t.group, t)

    # the closure: each source tag the roots reach -> the base's tag, None
    # (left out) or "import"
    decided = {}
    scoped_bitmaps = set()
    order = []
    todo = []
    for group, name in roots:
        found = [t for t in source.tags if t.group_name == group and t.name == name]
        if not found:
            raise KeyError(f"{source.name} has no {group} {name}")
        todo.append(found[0])
    while todo:
        t = todo.pop()
        if t.index in decided:
            continue
        if t.group in left_out:
            decided[t.index] = None
            if t.group_name == "unhi":
                decided[t.index] = own.get((t.group, t.name))
            continue
        if (t.group, t.name) in own:
            existing = own[(t.group, t.name)]
            # PC Fuel Rod uses sequences 15/16, beyond the Xbox sheet's 15.
            # Give imported HUDs their own full sheet; original weapon HUDs
            # retain both their tag and the original sequence/image indices.
            conflict = False
            if t.group_name == 'bitm' and t.name == r'ui\hud\bitmaps\combined\hud_reticles':
                sequence_offset = next(o for o, f in defs.fields('Bitmap') if f.name == 'bitmap group sequence')
                incoming_count = struct.unpack('<i', source.read(t.address + sequence_offset, 4))[0]
                existing_count = struct.unpack('<i', base.read(existing.address + sequence_offset, 4))[0]
                conflict = incoming_count > existing_count
            if conflict:
                scoped = own.get((t.group, t.name + r'\pc_expansion'))
                if scoped is not None and struct.unpack('<i', base.read(scoped.address + sequence_offset, 4))[0] >= incoming_count:
                    decided[t.index] = scoped
                    continue
                scoped_bitmaps.add(t.index)
            else:
                decided[t.index] = existing
                continue
        if t.group in stand_ins and t.group in own_first:
            decided[t.index] = own_first[t.group]
            continue
        decided[t.index] = "import"
        order.append(t)
        if t.group_name == "udlg":
            needs = [struct.unpack("<I", source.read(t.address + 16 + 16 * v + 12, 4))[0]
                     for v in DIALOG_VOCALIZATIONS]
        else:
            needs = dependencies(source, defs, t)
        for datum in needs:
            d = source.tag(datum)
            if d is not None:
                todo.append(d)

    # the imported tags' places in the merged map
    first = len(base.tags)
    salt = max((t.datum >> 16) & 0xFFFF for t in base.tags) + 1
    new = {}
    for k, t in enumerate(order):
        n = Tag()
        n.index = first + k
        n.datum = (((salt + k) & 0x7FFF) << 16) | n.index
        n.group, n.parents, n.name = t.group, t.parents, t.name
        if t.index in scoped_bitmaps:
            n.name += r'\pc_expansion'
        n.address = rebase(source, t.address, import_base)
        n.map = base
        n.source = source
        new[t.index] = n

    def renumber(datum):
        if datum in (NONE, -1):
            return NONE
        index = datum & 0xFFFF
        target = decided.get(index, None)
        if index not in decided:
            # (a reference the walk did not follow: a tag left out)
            return NONE
        if target is None:
            return NONE
        if target == "import":
            return new[index].datum & 0xFFFFFFFF
        return target.datum & 0xFFFFFFFF

    data = bytearray(source.tag_data)
    for t in order:
        rewrite(source, defs, t, data, renumber, import_base)
    base.regions.append((import_base, bytes(data)))
    base.tags.extend(new[t.index] for t in order)
    return [new[t.index] for t in order]


def finish_flamethrower_hud(xmap, defs=None):
    """The Xbox game's multiplayer maps hold an unfinished flamethrower: its HUD has no reticle, and the HUD that one
    hangs on (the fuel's count, the heat bar) draws nothing. Halo PC finished both with pictures that the Xbox maps have
    too: its "master fuel" is the plasma weapons' HUD with the fuel in place of the charge, its reticle the shotgun's.
    The same is made here from the map's own tags, in the loaded map (its file stays as it is). In split screen the count
    and the small bar are where the plasma weapons have theirs; the PC version, without split screen, shows no count
    there. Whether it was made: not when one of the map's own two draws something"""
    offsets = {}

    def at(struct_name, field):
        if struct_name not in offsets:
            offsets[struct_name] = {f.name: o for o, f in defs.fields(struct_name)}
        return offsets[struct_name][field]

    def hud(name):
        return next((t.address for t in xmap.tags if t.group_name == "wphi" and t.name == name), None)

    def block(address, field, struct_name="WeaponHUDInterface"):
        """(the count, where the first element is)"""
        return struct.unpack("<iI", xmap.read(address + at(struct_name, field), 8))

    weapon, fuel, plasma, shotgun = (hud(name) for name in FLAMETHROWER_HUDS)
    if None in (weapon, fuel, plasma, shotgun):
        return False
    defs = defs or TagDefinitions()
    blocks = ("static elements", "meter elements", "number elements", "crosshairs", "overlay elements")
    if (any(block(own, name)[0] for own in (weapon, fuel) for name in blocks) or
            [block(plasma, name)[0] for name in blocks] != [5, 2, 1, 1, 1] or block(shotgun, "crosshairs")[0] != 1):
        return False
    base = 0x70000000
    while any(base < start + len(data) and start < base + 0x1000 for start, data in xmap.regions):
        base += 0x01000000
    made = bytearray()

    def rows(address, field, struct_name, changes, owner="WeaponHUDInterface"):
        """a block's copy, an element for each of the changes ({field: value}); the block that points to it"""
        count, first = block(address, field, owner)
        size, copies = defs.size(struct_name), bytearray()
        for k, change in enumerate(changes):
            row = bytearray(xmap.read(first + min(k, count - 1) * size, size))
            for name, value in change.items():
                value = value if isinstance(value, bytes) else struct.pack("<h", value)
                row[at(struct_name, name):at(struct_name, name) + len(value)] = value
            copies += row
        made.extend(copies)
        return struct.pack("<iI", len(changes), base + len(made) - len(copies))

    # (what the elements follow: 0 the weapon's ammunition, all of it, 2 its heat, 3 its charge)
    warning = block(plasma, "crosshairs")[1]
    icon = block(plasma, "overlay elements")[1]
    changes = {
        "static elements": rows(plasma, "static elements", "WeaponHUDInterfaceStaticElement",
                                [{"state attached to": 2}, {}, {}, {}, {}]),
        "meter elements": struct.pack("<iI", *block(plasma, "meter elements")),
        "number elements": rows(plasma, "number elements", "WeaponHUDInterfaceNumber", [{"state attached to": 0}]),
        "crosshairs": rows(plasma, "crosshairs", "WeaponHUDInterfaceCrosshair", [
            {"crosshair type": kind, "crosshair overlays": rows(
                warning, "crosshair overlays", "WeaponHUDInterfaceCrosshairOverlay", [{"sequence index": sequence}],
                "WeaponHUDInterfaceCrosshair")} for kind, sequence in FUEL_WARNINGS]),
        "overlay elements": rows(plasma, "overlay elements", "WeaponHUDInterfaceOverlayElement", [
            {"state attached to": 0, "overlays": rows(icon, "overlays", "WeaponHUDInterfaceOverlay",
                                                      [{"sequence index": 0}], "WeaponHUDInterfaceOverlayElement")}]),
        "child hud": xmap.read(plasma + at("WeaponHUDInterface", "child hud"), 16),
        "flags": xmap.read(plasma + at("WeaponHUDInterface", "flags"), 2),
        "crosshair types": struct.pack("<I", sum(1 << kind for kind, _ in FUEL_WARNINGS)),
    }
    xmap.regions.append((base, bytes(made)))
    for name, value in changes.items():
        xmap.write(fuel + at("WeaponHUDInterface", name), value)
    xmap.write(weapon + at("WeaponHUDInterface", "heat cutoff"), struct.pack("<h", FUEL_HEAT_CUTOFF))
    xmap.write(weapon + at("WeaponHUDInterface", "loaded ammo cutoff"), struct.pack("<h", FUEL_LOADED_CUTOFF))
    xmap.write(weapon + at("WeaponHUDInterface", "crosshairs"), struct.pack("<iI", *block(shotgun, "crosshairs")))
    xmap.write(weapon + at("WeaponHUDInterface", "crosshair types"), struct.pack("<I", 1))
    return True


def rebase(source, address, import_base=IMPORT_BASE):
    """a source tag data address, moved to IMPORT_BASE (others: unchanged)"""
    if TAG_BASE <= address < TAG_BASE + len(source.tag_data):
        return address - TAG_BASE + import_base
    return address


def dependencies(xmap, defs, tag):
    found = []

    def visit(address, name):
        size = defs.size(name)
        blob = xmap.read(address, size)
        for offset, f in defs.fields(name):
            for i in range(f.count):
                o = offset + i * f.size
                if f.kind == "struct":
                    visit(address + o, f.struct)
                elif f.kind == "TagReflexive":
                    count, pointer, _ = struct.unpack_from("<iII", blob, o)
                    for e in range(max(count, 0)):
                        visit(pointer + e * defs.size(f.struct), f.struct)
                elif f.kind == "TagDependency":
                    found.append(struct.unpack_from("<I", blob, o + 12)[0])
                elif f.type == "TagID":
                    found.append(struct.unpack_from("<I", blob, o)[0])

    visit(tag.address, defs.fourcc_struct(tag.group))
    return found


def rewrite(source, defs, tag, data, renumber, import_base=IMPORT_BASE):
    """the tag's pointers and references in data (the source's tag data,
    copied): pointers into the tag data moved to IMPORT_BASE, references
    renumbered"""

    def put(address, value):
        o = address - TAG_BASE
        struct.pack_into("<I", data, o, value & 0xFFFFFFFF)

    def visit(address, name):
        size = defs.size(name)
        blob = source.read(address, size)
        for offset, f in defs.fields(name):
            for i in range(f.count):
                o = offset + i * f.size
                a = address + o
                if f.kind == "struct":
                    visit(a, f.struct)
                elif f.kind == "TagReflexive":
                    count, pointer, _ = struct.unpack_from("<iII", blob, o)
                    if count > 0 and pointer:
                        put(a + 4, rebase(source, pointer, import_base))
                        for e in range(count):
                            visit(pointer + e * defs.size(f.struct), f.struct)
                elif f.kind == "TagDataOffset":
                    size_, flags, file_offset, pointer, _ = struct.unpack_from("<iIIII", blob, o)
                    if size_ > 0 and pointer:
                        put(a + 12, rebase(source, pointer, import_base))
                elif f.kind == "TagDependency":
                    group, name_ptr, nlen, datum = struct.unpack_from("<IIiI", blob, o)
                    if name_ptr:
                        put(a + 4, rebase(source, name_ptr, import_base))
                    put(a + 12, renumber(datum))
                elif f.type == "TagID":
                    put(a, renumber(struct.unpack_from("<I", blob, o)[0]))
                elif f.type == "Pointer":
                    value = struct.unpack_from("<I", blob, o)[0]
                    if value:
                        put(a, rebase(source, value, import_base))
                elif f.type == "uint32" and "offset" in f.name:
                    # addresses kept as plain numbers (a model part's
                    # triangles and vertex buffer); file offsets are far
                    # below the tag data's addresses
                    value = struct.unpack_from("<I", blob, o)[0]
                    if TAG_BASE <= value < TAG_BASE + len(source.tag_data):
                        put(a, rebase(source, value, import_base))
                        if name == "ModelGeometryPart" and f.name == "vertex offset":
                            # its vertex buffer descriptor: the vertices' address at +4
                            vertices = struct.unpack("<I", source.read(value + 4, 4))[0]
                            put(value + 4, rebase(source, vertices, import_base))

    visit(tag.address, defs.fourcc_struct(tag.group))


if __name__ == "__main__":
    import sys
    from pathlib import Path
    from .xboxmap import XboxMap
    base = XboxMap(Path(sys.argv[1]))
    base.load_bsp(0)
    source = XboxMap(Path(sys.argv[2]))
    roots = [tuple(r.split(":", 1)) for r in sys.argv[3:]]
    imported = merge_tags(base, source, roots)
    groups = {}
    for t in imported:
        groups[t.group_name] = groups.get(t.group_name, 0) + 1
    print(f"{len(imported)} tags imported:", ", ".join(f"{g} {n}" for g, n in sorted(groups.items())))
