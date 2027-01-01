#!/usr/bin/env python3
"""Converting an Xbox multiplayer map for the Nintendo 64 build.

    python3 -m tools.n64.convert build/xbox/disc/maps/chillout.map -o build/n64/maps/chillout.map

The output (N64 map) is one file the game copies from the cartridge into
RAM and relocates (port/n64/src/n64_cache.c):

    header (64 bytes, big-endian)
        'H64M', version, name[32], image size, relocation count,
        tag header offset, BSP header offset, format kind ('MP17'/'CP17'), reserved
    image (tag data, big-endian; pointers are image offsets)
    relocations (image offsets of every non-null pointer, u32 each)

Tag data the N64 draws or plays differently (bitmaps, sounds, render
geometry) is left out here and converted separately.
"""

import argparse
import struct
from pathlib import Path

from .kept import kept
from .repack import NONE, External, Policy, Repacker, swap_array
from .xboxmap import XboxMap

MAGIC = b"H64M"
VERSION = 2
MAP_KIND_MULTIPLAYER = 0x4D503137  # MP17: 16-bit collision (collision.py), native cluster-only leaves
MAP_KIND_CAMPAIGN = 0x43503137     # CP17: the campaign's own, 16-bit collision
# The map image is loaded whole into the heap, so every byte of it the game
# never reads is heap the model cache could use. Left out of the image:
# - the blocks of bitmap tags that only shaders, or tags of a group the
#   image leaves out (DROPPED_GROUPS: particles, contrails, ...), refer to,
#   and that no HUD tag reaches: the N64 draws its own converted textures.
#   The instance, the tag index and the tag body stay. A group taken out of
#   DROPPED_GROUPS keeps its bitmaps again (bitmap_stubs).
# - the scenario's script data and blocks: Halo's scripts (source/hs) are
#   not built on the N64.
# - the names of tags the image leaves out (group NONE): one shared empty
#   name.
# - a third of the collision BSPs' bytes, the level's and the objects': their
#   indices in 16 bits (collision.py compact_rows; not on the campaign's
#   maps, whose image never had them wider).
# The bytes left out go in the map's header (image_left_out): the game
# sizes the maps' home and the map's arena, and makes the map's display and
# level, for the image as it was, and gives the bytes to the heap after
# (n64_game.c n64_map_give_back) -- the display's buffers and the HUD's
# width stay as they were on every map, and the heap gains the bytes. Where
# the heap has no room for the level's geometry whole, that takes its place in
# them first (n64_map_held_take).
SHADER_GROUPS = {"soso", "senv", "schi", "scex", "swat", "sgla", "smet", "spla", "sotr", "shdr"}
SCRIPT_BLOCKS = {"Scenario.scripts[]", "Scenario.globals[]", "Scenario.references[]", "Scenario.source files[]"}
PC_MAPS = {"dangercanyon", "deathisland", "gephyrophobia", "icefields", "infinity", "timberland"}


def validate_pc_maps(pc_expansion=False, pc_maps=None, campaign=False):
    """The optional expansion reads only an explicitly staged Xbox-v5 set.

    Retail PC-v7 inputs must first pass the installer's Invader normalization;
    a sibling Timberland file never enables imports for a vanilla cartridge.
    """
    if not pc_expansion:
        if pc_maps is not None:
            raise ValueError("--pc-maps requires --pc-expansion")
        return None
    if campaign:
        raise ValueError("campaign and PC expansion are separate cartridges")
    if pc_maps is None:
        raise ValueError("PC expansion requires --pc-maps with all six normalized Xbox-v5 maps")
    folder = Path(pc_maps).expanduser().resolve()
    for name in sorted(PC_MAPS):
        path = folder / f"{name}.map"
        with path.open("rb") as stream:
            header = stream.read(0x800)
        if (len(header) != 0x800 or header[:4] != b"daeh" or
                struct.unpack_from("<I", header, 4)[0] != 5 or
                header[0x20:0x40].split(b"\0")[0] != name.encode("ascii") or
                struct.unpack_from("<H", header, 0x60)[0] != 1):
            raise ValueError(f"{path}: expected a normalized Xbox-v5 multiplayer map named {name}")
    return folder

# Firefight's Covenant (port/n64/game/n64_firefight.c), imported into every
# multiplayer map from a campaign map beside it (merge.py)
# the view models' qualities (the menu's settings): their number (the
# model set's suffix, -fp<n>; 0 the plain set) and the first-person
# models' triangle budget's scale
VIEW_MODEL_QUALITIES = ((0, 1.0), (1, 1.25), (2, 2.0))
# PC Expansion maps, and Custom Edition maps, whose lighter model sets (the
# ones a game loads with three or four players, or where the heap is under
# 1 MB at the level's load: n64_render_game.c) make the first-person
# models' textures at half their size a side (models.py
# first_person_texture_scale): on them the local player's weapon could find
# no room to load -- on Infinity after a respawn at some spawn points, on
# Yoyorast Island at all. The other maps and model sets convert as before.
SMALL_FIRST_PERSON_TEXTURE_MAPS = frozenset(("infinity",))
SMALL_FIRST_PERSON_TEXTURE_CUSTOM_MAPS = frozenset(("yoyorast_island",))
SMALL_FIRST_PERSON_TEXTURE_SCALE = 0.5
FIREFIGHT_SOURCE = "a30"
FIREFIGHT_ROOTS = [("bipd", "characters\\grunt\\grunt"), ("bipd", "characters\\jackal\\jackal"),
                   ("bipd", "characters\\elite\\elite")]

# tag groups the N64 game never loads: the Xbox menus and input devices,
# and sound environments (the N64 has no reverb); sounds and looping
# sounds are kept in a form of the N64's own (sounds.py) or left out
DROPPED_GROUPS = {b"DeLa", b"Soul", b"vcky", b"mply", b"devc", b"ngpr", b"snde",
                  # particles, particle systems, contrails, antennas and
                  # glows: the N64 makes none of them (its own simple
                  # particles come from effects.py's records)
                  b"part", b"pctl", b"cont", b"ant!", b"glw!"}
# cloth flags: kept on the multiplayer cartridges, where the N64 makes the
# cloth of Capture the Flag's flag (objects/widgets/widgets.c, HALO_N64; its
# look: dynamic.py); left out of a campaign level, as all were before
FLAG_GROUP = int.from_bytes(b"flag", "big")
SOUND_GROUPS = {int.from_bytes(g, "big") for g in (b"snd!", b"lsnd")}


def fourcc(text):
    return int.from_bytes(text, "big")


def coarse_cloth(points, step):
    """a cloth flag's points across (or down) on the N64: one in `step`, the
    last kept (N64Policy.override_bytes)"""
    return (points - 1) // step + 1 if points > step else points


DROPPED = {fourcc(g) for g in DROPPED_GROUPS}


def swap_animation(raw, struct_raw, defs):
    """the frame data / default data of an uncompressed animation: per node,
    a rotation (4 shorts), a translation (3 floats) and a scale (float),
    each either per frame (the node's flag set) or in the default data
    (model_animations.c animation_get_node_orientations)"""
    return raw


# The tables equal ones of which the image holds once, however many tags have
# them (Repacker.shared): only tables that the game reads and never writes,
# and whose address it neither compares nor keeps. A table that is not named
# here has a copy for each tag. Before a path is added: every structure the
# game reads it with made const in a build must give no error, and nothing
# may write into it here after the tags are repacked. Tag numbers and the
# tags' instances stay as they are: the online game names tags by number. The
# tables the game writes: tests/test_n64_shared_tables.py WRITTEN_TABLES. The
# tables of an object's collision BSPs are here, "bsps[]" itself is not (a
# precaution: the game keeps the address of the level's BSP, collisions.c
# n64_pill_caches).
SHARED_TABLES = frozenset((
    "Effect", "Effect.locations[]", "Effect.events[]", "Effect.events[].parts[]",
    "MaterialEffects.effects[]", "MaterialEffects.effects[].materials[]",
    "Projectile.projectile material response[]",
    "Bitmap", "Bitmap.bitmap group sequence[]", "Bitmap.bitmap group sequence[].sprites[]",
    "Model.nodes[]", "Model.markers[]", "Model.markers[].instances[]",
    "Model.regions[]", "Model.regions[].permutations[]", "Model.geometries[]",
    "ModelCollisionGeometry.materials[]", "ModelCollisionGeometry.regions[]",
    "ModelCollisionGeometry.regions[].permutations[]", "ModelCollisionGeometry.pathfinding spheres[]",
    *(f"ModelCollisionGeometry.nodes[].bsps[].{block}[]" for block in (
        "bsp3d nodes", "planes", "leaves", "bsp2d references", "bsp2d nodes", "surfaces", "edges", "vertices")),
    "ModelAnimations.units[].animations[]", "ModelAnimations.units[].ik points[]",
    "ModelAnimations.units[].weapons[]", "ModelAnimations.units[].weapons[].animations[]",
    "ModelAnimations.units[].weapons[].ik point[]", "ModelAnimations.units[].weapons[].weapon types[]",
    "ModelAnimations.units[].weapons[].weapon types[].animations[]",
    "Font.character tables[]", "Font.character tables[].character table[]",
    *(f"{kind}.{block}[]" for block in ("functions", "attachments")
      for kind in ("Biped", "Vehicle", "Weapon", "Equipment", "Projectile", "Scenery", "DeviceMachine", "DeviceControl",
                   "DeviceLightFixture"))))


class N64Policy(Policy):
    def __init__(self, xmap, defs):
        self.map = xmap
        self.defs = defs
        offs = {f.name: o for o, f in defs.fields("ModelAnimationsAnimation")}
        self.anim = offs
        # animation frames stream from the cartridge: a file for each
        # animation graph, shared by content (anim/<hash>.anim, the map's
        # list in maps/<map>.anims); a frame data's offset carries its graph's
        # place in that list in its top 8 bits
        self.streams = {}  # graph tag index -> bytearray
        self.graphs = []   # graph tag indices in list order
        self.hud = None
        # the gameplay sounds (sounds.py; None: none)
        self.sounds = None
        # the cloth flags whose grid is made coarser, by their step
        # (coarse_flags; None: not found yet)
        self._coarse = None

    @property
    def stream_size(self):
        return sum(len(s) for s in self.streams.values())

    def keep_tag(self, tag):
        if tag.group in SOUND_GROUPS:
            return self.sounds is not None and self.sounds.keep(tag)
        return tag.group not in DROPPED

    def custom_tag(self, tag):
        if tag.group in SOUND_GROUPS:
            return self.sounds.blob(tag)
        return None

    def share_key(self, tag, path):
        return path if self.savings and path in SHARED_TABLES else None

    def array_data(self, tag, address, name, count, path):
        if name == "ScenarioStructureBSPLeaf":
            size = self.defs.size(name)
            cluster = next(o for o, f in self.defs.fields(name) if f.name == "cluster")
            return b"".join(struct.pack(">h", struct.unpack("<h", self.map.read(address + i * size + cluster, 2))[0])
                            for i in range(count))
        return None

    # render data: the N64 draws its own level and models (level.py,
    # models.py); only Halo's renderer and lightmap lookups (left out) read
    # these
    RENDER_BLOCKS = ("ScenarioStructureBSP.nodes[]", "ScenarioStructureBSP.leaf surfaces[]", "ScenarioStructureBSP.surfaces[]",
                     "ScenarioStructureBSP.clusters[].subclusters[].surface indices[]",
                     "ScenarioStructureBSP.clusters[].surface indices[]", "ScenarioStructureBSP.lightmaps[].materials[]",
                     # the models' geometry: the N64's own (models.py)
                     "Model.geometries[].parts[]",
                     # effects' particles: the N64 draws none (437 KB of Sidewinder's
                     # tags, and their simulation)
                     "Effect.events[].particles[]")

    # the bitmap tags whose blocks are left out (bitmap_stubs), and whether
    # the savings above are made (not when the image is measured without
    # them: convert)
    stub_bitmaps = frozenset()
    savings = True

    def keep_block(self, tag, path, count):
        if self.savings and (tag.index in self.stub_bitmaps or path in SCRIPT_BLOCKS):
            return 0
        return 0 if path in self.RENDER_BLOCKS else count

    # a cloth flag's grid (objects/widgets/flags.c), a third as fine on the
    # N64: each of its points is a point physics update a frame while the
    # flag is in view (Capture the Flag's: 16 x 13, its cloth 12 ms a frame in
    # ares; 2.8 ms at 8 x 7, 1.5 ms at 6 x 5), so every third row and column,
    # the cells three times as large, the cloth the same size and hung at the
    # same markers (its attachments' rows a third). Only a flag whose rows and
    # attachments divide whole, each attachment's rows still even (flags.c
    # attaches them in even spans); else halved where that divides whole;
    # else the flag keeps its grid
    def coarse_flags(self):
        """the flags whose grid is made coarser and their attachment points
        (their addresses), each with its step (3 or 2)"""
        if self._coarse is None:
            flags, attachments = {}, {}
            fields = {f.name: o for o, f in self.defs.fields("Flag")}
            size = self.defs.size("FlagAttachmentPoint")
            for t in self.map.tags:
                if t.group_name != "flag" or t.address is None:
                    continue
                width, height = struct.unpack("<hh", self.map.read(t.address + fields["width"], 4))
                count, pointer = struct.unpack("<iI", self.map.read(t.address + fields["attachment points"], 8))
                points = [pointer + i * size for i in range(max(0, count))]
                spans = [struct.unpack("<h", self.map.read(p, 2))[0] for p in points]
                for step in (3, 2):
                    if width > step and height > step and (height - 1) % step == 0 and \
                            all(s % (2 * step) == 0 for s in spans):
                        flags[t.address] = step
                        attachments.update((p, step) for p in points)
                        break
            self._coarse = (flags, attachments)
        return self._coarse

    def replace_block(self, tag, path, count, pointer):
        """the collision BSPs, the level's and the objects', in the compact
        layout (their tag's blocks, by name)"""
        level = path.startswith("ScenarioStructureBSP.collision bsp[].")
        if self.savings and (level or ".bsps[]." in path and tag.group_name == "coll"):
            from .collision import BLOCK_NAMES, compact_block_from_map
            field = path.rsplit(".", 1)[1][:-2]
            if field in BLOCK_NAMES:
                return compact_block_from_map(self.map, BLOCK_NAMES[field], count, pointer)
        return None

    def struct_done(self, tag, name, image, offset):
        """the ball and the box around each BSP of an object's collision model"""
        if self.savings and name == "ModelCollisionGeometryBSP" and tag.group_name == "coll":
            from .collision_ball import write_bounds
            write_bounds(image.data, offset)

    def override_bytes(self, tag, struct_name, field_name, address):
        # the reticles' sprite rectangles (tools/n64/hud_reticles.py)
        if self.hud is not None and (address, field_name) in self.hud.changed:
            return self.hud.changed[address, field_name]
        if struct_name == "Flag" and field_name in ("width", "height", "cell width", "cell height",
                                                    "trailing edge shape offset"):
            if address not in self.coarse_flags()[0]:
                return None
            fields = {f.name: o for o, f in self.defs.fields("Flag")}
            width, height = struct.unpack("<hh", self.map.read(address + fields["width"], 4))
            cell_width, cell_height = struct.unpack("<ff", self.map.read(address + fields["cell width"], 8))
            step = self.coarse_flags()[0][address]
            fine_width, fine_height = coarse_cloth(width, step), coarse_cloth(height, step)
            if field_name == "width":
                return struct.pack(">h", fine_width)
            if field_name == "height":
                return struct.pack(">h", fine_height)
            if field_name == "cell width":
                return struct.pack(">f", cell_width * (width - 1) / max(1, fine_width - 1))
            if field_name == "cell height":
                return struct.pack(">f", cell_height * (height - 1) / max(1, fine_height - 1))
            offset = struct.unpack("<h", self.map.read(address + fields["trailing edge shape offset"], 2))[0]
            return struct.pack(">h", offset // step)
        if struct_name == "FlagAttachmentPoint" and field_name == "height to next attachment":
            if address not in self.coarse_flags()[1]:
                return None
            rows = struct.unpack("<h", self.map.read(address, 2))[0]
            return struct.pack(">h", rows // self.coarse_flags()[1][address])
        return None

    def override(self, tag, struct_name, field_name, address):
        # a HUD image's sprite (tools/n64/hud.py): its number + 1
        if struct_name == "BitmapData" and field_name == "pixel data offset" and self.hud is not None:
            number = self.hud.sprite_of.get(address)
            return number + 1 if number is not None else 0
        return None

    def data(self, tag, path, parent, raw):
        address, struct_name, struct_raw = parent
        if path.endswith("animations[].frame data"):
            data = self.animation_data(struct_raw, raw, False)
            if tag.index not in self.streams:
                self.streams[tag.index] = bytearray()
                self.graphs.append(tag.index)
            stream = self.streams[tag.index]
            stream += b"\0" * ((-len(stream)) % 8)
            offset = len(stream)
            stream += data
            if offset >= 1 << 24 or len(self.graphs) > 255:
                raise ValueError("an animation graph past 16 MB, or 256 graphs in a map")
            return External(offset | (self.graphs.index(tag.index) << 24), len(data))
        # an animation's default pose and its per-frame root motion stream
        # too (model_animation_definitions.h/.c, HALO_N64): 190 KB of the
        # Covenant's graphs, and of every map's own
        if path.endswith("animations[].default data"):
            data = self.animation_data(struct_raw, raw, True)
            # (read whole: it must fit one of the stream cache's 4 KB chunks)
            return self.stream(tag, data) if len(data) <= 4096 else data
        if path.endswith("animations[].frame info"):
            return self.stream(tag, swap_array(raw, 4))
        if path.endswith("UnicodeStringList.strings[].string") or path.endswith("HUDMessageText.text data"):
            return swap_array(raw, 2)
        if path.endswith("StringList.strings[].string") or (
                not self.savings and path.endswith("Scenario.script string data")):
            return raw
        if path.endswith("Meter.encoded stencil") or path.endswith("permutations[].mouth data"):
            return raw
        if path.endswith("ScenarioStructureBSP.cluster data"):
            return swap_array(raw, 4)
        if path.endswith("ScenarioStructureBSP.sound pas data"):
            return raw
        return None

    def stream(self, tag, data):
        """data that streams from the cartridge with the graph's frames"""
        if tag.index not in self.streams:
            self.streams[tag.index] = bytearray()
            self.graphs.append(tag.index)
        stream = self.streams[tag.index]
        stream += b"\0" * ((-len(stream)) % 8)
        offset = len(stream)
        stream += data
        if offset >= 1 << 24 or len(self.graphs) > 255:
            raise ValueError("an animation graph past 16 MB, or 256 graphs in a map")
        return External(offset | (self.graphs.index(tag.index) << 24), len(data))

    def animation_data(self, struct_raw, raw, default):
        o = self.anim
        frame_count, frame_size = struct.unpack_from("<hh", struct_raw, o["frame count"])
        node_count = struct.unpack_from("<h", struct_raw, o["node count"])[0]
        flags = struct.unpack_from("<H", struct_raw, o["flags"])[0]
        if flags & 1:
            raise ValueError("compressed animations are not converted yet")
        rot = struct.unpack_from("<2I", struct_raw, o["node rotation flag data"])
        trans = struct.unpack_from("<2I", struct_raw, o["node transform flag data"])
        scale = struct.unpack_from("<2I", struct_raw, o["node scale flag data"])

        def flag(bits, n):
            return (bits[n >> 5] >> (n & 31)) & 1

        layout = []  # element sizes of one frame (or of the default data)
        for n in range(node_count):
            want = 0 if default else 1
            if flag(rot, n) == want:
                layout += [2, 2, 2, 2]
            if flag(trans, n) == want:
                layout += [4, 4, 4]
            if flag(scale, n) == want:
                layout += [4]
        unit = sum(layout)
        out = bytearray(raw)
        if unit == 0:
            return bytes(out)
        frames = 1 if default else frame_count
        if unit * frames != len(raw):
            raise ValueError(f"animation data is {len(raw)} bytes, layout {unit}x{frames}")
        pos = 0
        for _ in range(frames):
            for size in layout:
                out[pos:pos + size] = raw[pos:pos + size][::-1]
                pos += size
        return bytes(out)


class CampaignPolicy(N64Policy):
    """a campaign level's (tools/n64/campaign.py): only the tags its closure
    keeps, without the blocks the N64 does not use"""

    def __init__(self, xmap, defs, kept, single_bsp):
        super().__init__(xmap, defs)
        from .campaign import CAMPAIGN_DROPPED_BLOCKS
        self.kept = kept
        self.dropped_blocks = set(CAMPAIGN_DROPPED_BLOCKS)
        if single_bsp:
            # (one BSP on the cartridge: nothing to switch to)
            self.dropped_blocks.add("Scenario.bsp switch trigger volumes[]")

    def keep_tag(self, tag):
        return tag.index in self.kept and tag.group != FLAG_GROUP and super().keep_tag(tag)

    def keep_block(self, tag, path, count):
        if path in self.dropped_blocks:
            return 0
        return super().keep_block(tag, path, count)

    # the level's collision (campaign.py level_collision), and what is
    # indexed by its nodes, leaves and surfaces; every other collision BSP
    # (the objects' collision models) in the compact layout as it is
    LEVEL = "ScenarioStructureBSP.collision bsp[]."
    level_collision = None
    model_collision = {}

    def override(self, tag, struct_name, field_name, address):
        lc = self.level_collision
        if lc is not None and struct_name == "ScenarioStructureBSPClusterPortal" and field_name == "plane index":
            return lc["portal_planes"][address]
        from .campaign import PLACEMENT_STRUCTS, placement_not_placed, placement_type
        if struct_name in PLACEMENT_STRUCTS and field_name == "type":
            return placement_type(self.map, self.defs, self.placements, struct_name, address)
        if struct_name in PLACEMENT_STRUCTS and field_name == "not placed":
            return placement_not_placed(self.placements, address)
        return super().override(tag, struct_name, field_name, address)

    def override_bytes(self, tag, struct_name, field_name, address):
        # a placement moved (campaign.py Placements: the warthog by the
        # base, the level's edits)
        from .campaign import PLACEMENT_STRUCTS
        if struct_name in PLACEMENT_STRUCTS and field_name == "position" and address in self.placements.moved:
            return struct.pack(">3f", *self.placements.moved[address])
        # the reticles' sprite rectangles (tools/n64/hud_reticles.py)
        return self.hud.changed.get((address, field_name)) if self.hud is not None else None

    def replace_block(self, tag, path, count, pointer):
        from .collision import BLOCK_NAMES, compact_block_from_map
        lc = self.level_collision
        if lc is not None and path.startswith(self.LEVEL):
            return lc["blocks"][BLOCK_NAMES[path[len(self.LEVEL):-2]]]
        if lc is not None and path == "ScenarioStructureBSP.nodes[]":
            # (the nodes' bounds: the Xbox renderer's alone)
            return 0, b""
        if lc is not None and path == "ScenarioStructureBSP.leaves[]":
            # (a leaf's cluster, nothing else: structure_bsp_definitions.h,
            # HALO_N64_CAMPAIGN)
            return len(lc["clusters"]), struct.pack(f">{len(lc['clusters'])}h", *lc["clusters"])
        if lc is not None and path == "ScenarioStructureBSP.pathfinding surfaces[]":
            return len(lc["pathfinding"]), lc["pathfinding"]
        if lc is not None and path in ("ScenarioStructureBSP.pathfinding edges[]",
                                       "ScenarioStructureBSP.breakable surfaces[]",
                                       "ScenarioStructureBSP.leaf map leaves[]",
                                       "ScenarioStructureBSP.leaf map portals[]"):
            return 0, b""
        if ".bsps[]." in path and tag.group_name == "coll":
            field = path.rsplit(".", 1)[1][:-2]
            if field in BLOCK_NAMES:
                # (the scenery's simplified: campaign.py model_collisions)
                if count > 0 and pointer in self.model_collision:
                    return self.model_collision[pointer]
                return compact_block_from_map(self.map, BLOCK_NAMES[field], count, pointer)
        return None

    def data(self, tag, path, parent, raw):
        # (the scripts are not run)
        if path.endswith("Scenario.script string data"):
            return None
        return super().data(tag, path, parent, raw)


# the flamethrower's flame, and the response of a projectile that is gone when it hits
FLAME = r"weapons\flamethrower\flame"
RESPONSE_DISAPPEAR = 0
# the Xbox game's multiplayer maps: the ones that have an unfinished flame
XBOX_MULTIPLAYER = ("beavercreek", "bloodgulch", "boardingaction", "carousel", "chillout", "damnation", "hangemhigh",
                    "longest", "prisoner", "putput", "ratrace", "sidewinder", "wizard")


def tag_reader(xmap, defs):
    """at(struct, field): the field's place in the struct. rows(address, struct, field, row): the addresses of the rows
    of the block that is the field of the struct at the address"""
    def at(struct_name, field):
        return next(o for o, f in defs.fields(struct_name) if f.name == field)

    def rows(address, struct_name, field, row):
        count, first = struct.unpack("<iI", xmap.read(address + at(struct_name, field), 8))
        return [first + k * defs.size(row) for k in range(max(count, 0))]

    return at, rows


def flame_hurts(xmap, defs):
    """The Xbox's multiplayer maps have an unfinished flamethrower (Derelict lays one out): its flame has no impact
    damage and disappears on all it hits; only a flame that hits nothing explodes, 2.5 units away. The explosion's
    damage effect becomes the flame's impact damage too, in the loaded map: the game gives it to the object that is
    hit, as a bullet's (projectiles.c), and the flame still disappears. Whether it was written"""
    if xmap.name not in XBOX_MULTIPLAYER:
        return False

    at, rows = tag_reader(xmap, defs)

    def reference(address):
        return xmap.tag(xmap.u32(address + 12))

    flame = next((t for t in xmap.tags if t.group_name == "proj" and t.name == FLAME), None)
    if flame is None:
        return False
    impact = flame.address + at("Projectile", "impact damage")
    effect = reference(flame.address + at("Projectile", "effect"))
    if reference(impact) is not None or effect is None or any(
            struct.unpack("<h", xmap.read(row + at("ProjectileMaterialResponse", field), 2))[0] != RESPONSE_DISAPPEAR
            for row in rows(flame.address, "Projectile", "projectile material response", "ProjectileMaterialResponse")
            for field in ("default response", "potential response")):
        return False
    damage = [t for event in rows(effect.address, "Effect", "events", "EffectEvent")
              for part in rows(event, "EffectEvent", "parts", "EffectPart")
              if (t := reference(part + at("EffectPart", "type"))) is not None and t.group_name == "jpt!"]
    if len(damage) != 1:
        return False
    xmap.write(impact + 12, struct.pack("<I", damage[0].datum & 0xFFFFFFFF))
    return True


# the flamethrower, the player's animations, and in them the class of weapons and the type that are the flamethrower's
FLAMETHROWER = r"weapons\flamethrower\flamethrower"
PLAYER_ANIMATIONS = r"characters\cyborg\cyborg"
FLAMETHROWER_CLASS = ("support", "ft")
# the class and type that lend it their lists: with the rifle's the gun follows the look up and down and lies in both
# hands when the player crouches, with the rocket launcher's neither. The sniper rifle's type has a reload and a melee
# attack and no recoil, as the finished flamethrower of the PC maps
LENDING_CLASS = ("rifle", "sr")
# the flamethrower's own markers: the player's left hand, and the place in the right hand, which is a Flood's too
FLAMETHROWER_LEFT_HAND, FLAMETHROWER_RIGHT_HAND = "cyborg left hand", "flood right hand"


def flamethrower_is_carried(xmap, defs):
    """The Xbox's multiplayer maps have no animations for a player with the flamethrower: the body keeps its last pose
    and glides, and it stays upright when the player crouches. The flamethrower's class gets the rifle's lists, in the
    loaded map. The rifle's hands would point the gun at the sky: its first node is turned, no other gun's is. So the
    class names the marker by which the hand holds the gun, as the turrets' classes do, and that marker becomes
    straight; no animation of these maps names it, and the gun's model stays. Whether it was written"""
    if xmap.name not in XBOX_MULTIPLAYER:
        return False

    at, rows = tag_reader(xmap, defs)

    def named(name, group):
        return next((t for t in xmap.tags if t.group_name == group and t.name == name), None)

    graph, model = named(PLAYER_ANIMATIONS, "antr"), named(FLAMETHROWER, "mode")
    if graph is None or model is None:
        return False
    seat_row, class_row, type_row, hand_row = (
        "ModelAnimationsAnimationGraph" + row for row in ("UnitSeat", "Weapon", "WeaponType", "UnitSeatikPoint"))
    # (the aim's range and, behind it, the list)
    aim = at(class_row, "right yaw per frame")
    lent = at(class_row, "animations") + 12 - aim
    written = False
    for seat in rows(graph.address, "ModelAnimations", "units", seat_row):
        found = []
        for class_name, type_name in (FLAMETHROWER_CLASS, LENDING_CLASS):
            of_class = [a for a in rows(seat, seat_row, "weapons", class_row) if xmap.cstring(a) == class_name]
            found.append(next(((a, b) for a in of_class for b in rows(a, class_row, "weapon types", type_row)
                               if xmap.cstring(b) == type_name), None))
        if None in found:
            continue
        (ours, our_type), (theirs, their_type) = found
        first = xmap.u32(ours + at(class_row, "animations") + 4)
        if xmap.read(first, 2) != b"\xff\xff":
            # (an animation for standing still: a finished class)
            continue
        xmap.write(ours + aim, xmap.read(theirs + aim, lent))
        our_list, their_list = (a + at(type_row, "animations") for a in (our_type, their_type))
        if xmap.u32(our_list) == xmap.u32(their_list):
            # (on foot: a passenger's has no melee attack)
            xmap.write(our_list, xmap.read(their_list, 12))
        xmap.write(ours + at(class_row, "grip marker"), FLAMETHROWER_RIGHT_HAND.encode().ljust(32, b"\0"))
        for hand in rows(ours, class_row, "ik point", hand_row):
            # (crouching it names the other guns' marker)
            xmap.write(hand + at(hand_row, "attach to marker"), FLAMETHROWER_LEFT_HAND.encode().ljust(32, b"\0"))
        written = True
    for marker in rows(model.address, "Model", "markers", "ModelMarker") if written else ():
        if xmap.cstring(marker) == FLAMETHROWER_RIGHT_HAND:
            for place in rows(marker, "ModelMarker", "instances", "ModelMarkerInstance"):
                xmap.write(place + at("ModelMarkerInstance", "rotation"), struct.pack("<4f", 0.0, 0.0, 0.0, 1.0))
    return written


def open_map(path, *, campaign=False, pc_expansion=False, pc_maps=None, custom=False):
    """Load a map and its explicitly selected additive content for exporters."""
    pc_folder = validate_pc_maps(pc_expansion, pc_maps, campaign)
    xmap = XboxMap(path)
    xmap.load_bsp(0)
    if custom:
        # (a Custom Edition map's keyframe-compressed animations, made plain:
        # animation_decompress.py; the stock maps have none)
        from .animation_decompress import decompress_animations
        decompress_animations(xmap)
    if pc_expansion and xmap.map_type != 1:
        raise ValueError("PC expansion imports require a multiplayer target map")
    if xmap.map_type == 1 and not custom:
        from .merge import finish_flamethrower_hud
        if finish_flamethrower_hud(xmap):
            print(f"{xmap.name}: the flamethrower's HUD made from the plasma weapons'")
    if pc_folder is not None and xmap.name != "timberland":
        from .merge import merge_tags
        pc_map = XboxMap(pc_folder / "timberland.map")
        imported = merge_tags(xmap, pc_map, [
            ("weap", "weapons\\flamethrower\\flamethrower"),
            ("weap", "weapons\\plasma_cannon\\plasma_cannon"),
            ("vehi", "vehicles\\rwarthog\\rwarthog")])
        print(f"{xmap.name}: {len(imported)} additive PC tags")
    source = Path(path).parent / f"{FIREFIGHT_SOURCE}.map"
    if (xmap.map_type == 1 and source.exists() and not campaign and
            not (pc_expansion and xmap.name in PC_MAPS)):
        from .merge import merge_tags
        imported = merge_tags(xmap, XboxMap(source), FIREFIGHT_ROOTS)
        print(f"{xmap.name}: {len(imported)} Covenant tags from {FIREFIGHT_SOURCE}")
    if pc_folder is not None:
        from .pc_placements import AIRCRAFT_PLACEMENTS, map_placements
        if map_placements(xmap.name) is not None:
            from .pc_additions import add_original_map_content
            donor = XboxMap(pc_folder / "timberland.map")
            aircraft = (XboxMap(pc_folder / "deathisland.map")
                        if xmap.name in AIRCRAFT_PLACEMENTS else None)
            add_original_map_content(xmap, donor, aircraft)
    return xmap


def map_header(name, image_size, relocation_count, tag_header, bsp_header, campaign=False, left_out=0):
    """The byte56 kind binds the payload to its collision/leaf compile ABI."""
    name = name.encode()[:31]
    kind = MAP_KIND_CAMPAIGN if campaign else MAP_KIND_MULTIPLAYER
    return (MAGIC + struct.pack(">I", VERSION) + name + b"\0" * (32 - len(name)) +
            struct.pack(">IIIIII", image_size, relocation_count, tag_header, bsp_header, kind, left_out))


def bitmap_stubs(xmap, defs, hud_reached):
    """the bitmap tags that only shaders or tags the image leaves out refer
    to (or nothing), and that no HUD tag reaches: their blocks are left out"""
    from .walk import Walker
    walker = Walker(xmap, defs)
    bitmaps = {t.index for t in xmap.tags if t.group_name == "bitm"}
    other = set()
    allowed = SHADER_GROUPS | {g.decode("latin-1") for g in DROPPED_GROUPS}

    def on_dependency(tag, address, f, path, group, datum):
        t = xmap.tag(datum)
        if t is not None and t.index in bitmaps and tag.group_name not in allowed:
            other.add(t.index)

    for tag in xmap.tags:
        if tag.group_name == "bitm" or defs.fourcc_struct(tag.group) is None:
            continue
        walker.walk(tag, on_dependency=on_dependency)
    return frozenset(bitmaps - other - set(hud_reached))


def convert(path, output, filesystem=None, campaign=False, pc_expansion=False, pc_maps=None, custom=False,
            savings=True, measure=False):
    """(measure: only the image's size, returned; nothing written but the
    HUD's and sounds' files in filesystem)"""
    before = None
    if savings and not measure:
        # the image without the savings, measured (with a file system, in a
        # scratch folder, thrown away; the sound cache shared): the header's
        # image_left_out. Without the measure, no savings are made
        if filesystem is not None:
            import shutil
            scratch = Path(filesystem).parent / f".measure-{Path(output).stem}"
            try:
                before = convert(path, scratch / "maps" / Path(output).name, scratch, campaign, pc_expansion,
                                 pc_maps, custom, savings=False, measure=True)
            finally:
                shutil.rmtree(scratch, ignore_errors=True)
        else:
            before = convert(path, output, None, campaign, pc_expansion, pc_maps, custom, savings=False,
                             measure=True)
    xmap = open_map(path, campaign=campaign, pc_expansion=pc_expansion, pc_maps=pc_maps, custom=custom)
    bsp_tag, bsp_base, bsp_size = xmap.bsps[0]
    repacker = Repacker(xmap, None)
    if campaign:
        from .campaign import campaign_closure, encounter_table, mask_dropped_tags
        closure = campaign_closure(xmap, repacker.defs, (0,))
        kept = closure.kept
        # (the encounters read before the tags they name are hidden)
        table, kinds, squads, locations = encounter_table(xmap, repacker.defs, kept, closure.placements.inside)
        print(f"{xmap.name}: {len(kept)} of {len(xmap.tags)} tags kept; {len(kinds)} actor kinds, "
              f"{len(squads)} squads, {len(locations)} starting locations; {len(closure.placements.kept)} "
              f"placements kept, {closure.placements.dropped} left out ({closure.placements.thinned} "
              f"scenery thinned)")
        # (the user: "ensure the flying banshees don't spawn at all": no
        # banshee on the cartridge, whatever the placements and squads)
        flying = [t.name for t in xmap.tags if t.index in kept and t.group_name == "vehi" and "banshee" in t.name]
        if flying:
            raise ValueError(f"campaign: banshees kept ({', '.join(flying)})")
        from .campaign import level_collision, model_collisions
        collision = level_collision(xmap, repacker.defs, bsp_tag)
        models = model_collisions(xmap, repacker.defs, kept)
        mask_dropped_tags(xmap, kept)
        repacker.policy = CampaignPolicy(xmap, repacker.defs, kept, single_bsp=True)
        repacker.policy.encounters = table
        repacker.policy.level_collision = collision
        repacker.policy.placements = closure.placements
        repacker.policy.model_collision = models
    else:
        # (not a map author's flame, nor the PC maps', which has its own)
        if xmap.map_type == 1 and not custom and flame_hurts(xmap, repacker.defs):
            print(f"{xmap.name}: the unfinished flame hurts what it hits")
        if xmap.map_type == 1 and not custom and flamethrower_is_carried(xmap, repacker.defs):
            print(f"{xmap.name}: the unfinished flamethrower's carrier walks")
        repacker.policy = N64Policy(xmap, repacker.defs)
    repacker.policy.savings = savings
    if filesystem is not None:
        from .hud import HudExporter
        # (the Custom Edition and PC Expansion cartridges' meter images
        # packed too: hud.py PACKED_METER_TEXELS)
        repacker.policy.hud = HudExporter(xmap, repacker.defs, xmap.name, filesystem,
                                          pack_meters=custom or pc_expansion, custom=custom,
                                          cache=Path(filesystem).parent / "hud-cache")
        print(f"{xmap.name} hud: {repacker.policy.hud.collect()} images")
        if savings:
            repacker.policy.stub_bitmaps = bitmap_stubs(xmap, repacker.defs, repacker.policy.hud.reached)
            print(f"{xmap.name}: {len(repacker.policy.stub_bitmaps)} bitmap tags left out of the image")
        from .sounds import SoundConverter
        repacker.policy.sounds = SoundConverter(xmap, repacker.defs, Path(filesystem).parent / "sound-cache")
    image = repacker.image
    image.alloc(0)

    tags = list(xmap.tags)
    roots = repacker.repack(tags)

    # the tag header and instance array (cache_files.c)
    instances = image.alloc(32 * len(tags))
    for t in tags:
        o = instances + 32 * t.index
        kept = t.index in roots
        group = t.group if kept else NONE
        image.put(o, struct.pack(">IIII", group, t.parents[0], t.parents[1], t.datum & 0xFFFFFFFF))
        image.put_pointer(o + 16, repacker.name_offset(t.name if kept or not savings else ""))
        # the BSP's instance has no address until the game loads the BSP
        # (cache_files.c scenario_structure_bsp_load asserts it)
        image.put_pointer(o + 20, None if t.index == bsp_tag.index else roots.get(t.index))
        image.put(o + 24, b"\0" * 8)
    header = image.alloc(36)
    image.put_pointer(header, instances)
    image.put(header + 4, struct.pack(">iIiIIII", xmap.scenario_datum, xmap.tags_checksum, len(tags), 0, 0, 0, 0))
    image.put(header + 32, b"tags")

    # the structure BSP's header (cache_file_structure_bsp_header) and the
    # scenario's reference to it
    bsp_header = image.alloc(24)
    image.put_pointer(bsp_header, roots.get(bsp_tag.index))
    image.put(bsp_header + 4, struct.pack(">IIII", 0, 0, 0, 0) + b"sbsp")
    scenario_root = roots[xmap.scenario.index]
    count, refs = struct.unpack_from(">iI", image.data, scenario_root + 0x5A4)
    if count > 0:
        image.put_pointer(refs + 8, bsp_header)

    relocs = sorted(set(image.relocs))
    if measure:
        return len(image.data)
    if savings and before is None:
        raise RuntimeError(f"{xmap.name}: the savings made but the image without them not measured")
    left_out = max(0, before - len(image.data)) if before is not None else 0
    if left_out:
        print(f"{xmap.name}: {left_out} bytes left out of the image ({before} without the savings)")
    out = bytearray()
    out += map_header(xmap.name, len(image.data), len(relocs), header, bsp_header, campaign, left_out)
    out += image.data
    out += b"\0" * ((-len(out)) % 8)
    out += struct.pack(f">{len(relocs)}I", *relocs)
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    Path(output).write_bytes(out)
    # the animation graphs' frames, shared by content
    from .level import share_file, write_list
    anim_dir = (Path(filesystem) if filesystem is not None else Path(output).parent) / "anim"
    anim_dir.mkdir(parents=True, exist_ok=True)
    names = []
    for i, graph in enumerate(repacker.policy.graphs):
        made = anim_dir / f".{xmap.name}-{i}.anim"
        made.write_bytes(bytes(repacker.policy.streams[graph]))
        names.append(share_file(made, anim_dir, ".anim"))
    write_list(Path(output).with_suffix(".anims"), names)
    # the links between the level's floors, for the bots (ways.py)
    if not campaign:
        from .ways import write
        write(xmap, repacker.defs, bsp_tag, Path(output).with_suffix(".ways"))
    # the sounds' files (soundbank.py packs them)
    sounds = repacker.policy.sounds
    if sounds is not None:
        files, made = sounds.write(Path(filesystem).parent / "sound" / f"{xmap.name}.slist")
        print(f"{xmap.name} sounds: {files} files ({made} new), {sounds.seconds:.0f} s")
    # a campaign level's encounters (campaign.py encounter_table)
    if campaign:
        enc = (Path(filesystem) if filesystem is not None else Path(output).parent) / "levels" / f"{xmap.name}.enc"
        enc.parent.mkdir(parents=True, exist_ok=True)
        enc.write_bytes(repacker.policy.encounters)
    return xmap, repacker, len(out), relocs


# campaign scenery the players go inside: its highest level of detail (the
# lower ones are its outside alone), with this many triangles
INTERIOR_MODELS = ("lifepod_crashed",)
INTERIOR_BUDGET = 2000


def write_shield_pop(xmap, defs, filesystem):
    """a shield pop's particles' own pictures (SHIELD FLARE: effects.py
    PopPictures); optional, so a map whose pictures fail is converted all the
    same, without its table (its pops are drawn as round glows)"""
    from .effects import PopPictures
    try:
        stats = PopPictures(xmap, defs).write(filesystem)
        print(f"{xmap.name} shield pop pictures: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
    except Exception as error:  # noqa: BLE001 (any failure: the round glows)
        (Path(filesystem) / "fx" / f"{xmap.name}.pop").unlink(missing_ok=True)
        print(f"{xmap.name} shield pop pictures: left out ({type(error).__name__}: {error})")

def write_campaign_assets(xmap, repacker, filesystem):
    """a campaign level's render geometry, models and particles: the level
    streamed by cluster (level.py, version 5: too big to keep in memory),
    lit at its triangles' corners; the characters at their lowest level of
    detail; one player's sets only (no lighter set for split screen)"""
    from .effects import EffectParticles
    from .level import LevelBuilder, write_list
    from .models import FIRST_PERSON_SHAPES, ModelConverter
    builder = LevelBuilder(xmap, repacker.defs, xmap.name, filesystem, split_depth=0)
    builder.greyscale = builder.terrain_detail = True
    builder.campaign_blue = True
    # (no colour tiles, terrain_tiles.py: ~85 KB of a campaign level's heap,
    # which its models' cache and Halo's objects need -- the ground's colour
    # with its detail maps' tint on its vertices instead)
    # (no detail drawn over rock and earth: a second pass of each, three
    # times the batches)
    builder.streamed = True
    # (an earlier build's tiles would still be loaded beside the level)
    (filesystem / "levels" / f"{xmap.name}.tiles").unlink(missing_ok=True)
    stats = builder.write(filesystem / "levels" / f"{xmap.name}.lvl", xmap.bsps[0][0])
    print(f"{xmap.name} level: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
    characters = [t.index for t in xmap.tags if t.group_name == "mode" and t.name.startswith("characters\\")
                  and "\\fp\\" not in t.name]
    lowest = ("super low", "low", "medium", "high", "super high")
    # scenery the players stand in (a30's crashed lifepods: the level
    # starts inside one): only the highest level of detail has the inside
    highest = ("super high", "high", "medium", "low", "super low")
    insides = [t.index for t in xmap.tags if t.group_name == "mode" and t.name.endswith(INTERIOR_MODELS)]
    model_sets = []
    for quality, view_scale in VIEW_MODEL_QUALITIES:
        suffix = f"-fp{quality}" if quality else ""
        models = ModelConverter(xmap, repacker.defs, xmap.name + suffix, filesystem)
        models.lod_preferences = {i: lowest for i in characters}
        models.budget_overrides = {i: 250 for i in characters}
        models.lod_preferences.update({i: highest for i in insides})
        models.budget_overrides.update({i: INTERIOR_BUDGET for i in insides})
        models.first_person_budget = int(models.first_person_budget * view_scale)
        models.first_person_shape = FIRST_PERSON_SHAPES[quality]
        stats = models.write(filesystem / "levels" / f"{xmap.name}{suffix}.mdl")
        print(f"{xmap.name}{suffix} models: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
        model_sets.append(models)
    # the obstacles' stand-ins (standins.py), coloured from the models as written
    from . import standins
    stats = standins.write(xmap, repacker.defs, filesystem, xmap.name, filesystem / "levels" / f"{xmap.name}.sti")
    print(f"{xmap.name} stand-ins: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
    stats = EffectParticles(xmap, repacker.defs).write(filesystem / "fx" / f"{xmap.name}.fx")
    print(f"{xmap.name} particles: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
    from . import displays
    stats = displays.write(model_sets[0], filesystem / "fx" / f"{xmap.name}.dsp")
    print(f"{xmap.name} weapon displays: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
    write_shield_pop(xmap, repacker.defs, filesystem)
    write_list(filesystem / "tex" / f"{xmap.name}.list",
               sorted(builder.used_textures.union(*(m.textures.used_textures for m in model_sets))))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("map", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--stats", action="store_true")
    parser.add_argument("--filesystem", type=Path,
                        help="the cartridge's file tree: the level's render geometry goes to "
                        "levels/<map>.lvl and its textures to tex/<map>/")
    parser.add_argument("--campaign", action="store_true",
                        help="a campaign level for a cartridge of its own (tools/n64/campaign.py)")
    parser.add_argument("--pc-expansion", action="store_true",
                        help="the separate PC multiplayer expansion cartridge")
    parser.add_argument("--pc-maps", type=Path,
                        help="explicit folder containing all six normalized Xbox-v5 PC maps")
    parser.add_argument("--custom", action="store_true",
                        help="a Custom Edition map made an Xbox map (tools/n64/ce_prepare.py) for the custom "
                        "cartridge: its compressed animations decoded, its big static models reduced")
    parser.add_argument("--tags-only", action="store_true", help="the tag image alone (measuring)")
    parser.add_argument("--kept", type=Path,
                        help="a folder that the maps' conversions share for what their long steps made (tools/n64/kept.py): "
                        "the same weapons on another map are not made again")
    parser.add_argument("--sight-tables", type=Path, default=Path(__file__).resolve().parents[2] / "sight_tables",
                        help="a folder of the levels' sight tables (tools/n64/level_sight.py; default: the repository's "
                        "sight_tables): those made from the same levels go onto the cartridge")
    args = parser.parse_args()
    if args.custom and (args.campaign or args.pc_expansion):
        parser.error("--custom is a cartridge of its own")
    kept.use(args.kept)
    xmap, repacker, size, relocs = convert(args.map, args.output, None if args.tags_only else args.filesystem,
                                           campaign=args.campaign, pc_expansion=args.pc_expansion,
                                           pc_maps=args.pc_maps, custom=args.custom)
    print(f"{xmap.name}: {size / 1e6:.2f} MB, {len(relocs)} relocations, "
          f"{repacker.policy.stream_size / 1e6:.2f} MB of animation frames streamed")
    if args.filesystem and not args.tags_only and args.campaign:
        write_campaign_assets(xmap, repacker, args.filesystem)
    elif args.filesystem and not args.tags_only:
        from .level import LevelBuilder
        builder = LevelBuilder(xmap, repacker.defs, xmap.name, args.filesystem)
        # textures without colour of their own in greyscale from the larger
        # original images (level.py grey_texture), natural terrain drawn with
        # its detail maps (terrain_materials)
        builder.greyscale = builder.terrain_detail = True
        # (a Custom Edition map: its level's shaders as Halo draws them where
        # the Xbox maps never use them so: LevelBuilder.custom)
        builder.custom = args.custom
        # rock, earth, snow: their detail maps drawn over them (not in the
        # lighter level of 3-4 player games)
        builder.overlay_detail = True
        # the ground's colour map in tiles, the light baked in
        # (terrain_tiles.py; not in the lighter level either)
        builder.colour_tiles = True
        # (its alpha-blended chicago shaders drawn unlit:
        # LevelBuilder.unlit_chicago)
        builder.unlit_chicago = True
        stats = builder.write(args.filesystem / "levels" / f"{xmap.name}.lvl", xmap.bsps[0][0])
        print(f"{xmap.name} level: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
        # its panes of glass (both levels')
        from . import glass
        stats = glass.write(builder, xmap.bsps[0][0], args.filesystem / "levels" / f"{xmap.name}.glass", xmap.name)
        if stats:
            print(f"{xmap.name} glass: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
        # the lighter level of 3-4 player games: the BSP's own triangles,
        # lit at their corners
        low = LevelBuilder(xmap, repacker.defs, xmap.name, args.filesystem, split_depth=0)
        low.greyscale = low.terrain_detail = True
        low.custom = args.custom
        low.unlit_chicago = True
        stats = low.write(args.filesystem / "levels" / f"{xmap.name}-low.lvl", xmap.bsps[0][0])
        # which of both levels' batches are seen from where (level_sight.py)
        from . import level_sight
        level_sight.install(args.filesystem, xmap.name, args.sight_tables)
        print(f"{xmap.name} low level: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
        # the level simplified for the distance (level_horizon.py)
        from . import level_horizon
        hills = set()
        for name in (xmap.name, f"{xmap.name}-low") if xmap.name in level_horizon.LEVELS and not args.custom else ():
            try:
                stats = level_horizon.make(xmap, repacker.defs, args.filesystem, name)
                hills.add(name)
                print(f"{name} horizon: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
                level_sight.check_hills(args.filesystem, name, args.sight_tables, stats["mesh"])
            except level_horizon.NoHorizon as why:
                print(f"{name} horizon: none, this level ends in fog as before: {why}")
        from .models import FIRST_PERSON_SHAPES, FIRST_PERSON_SHAPES_SPLIT, ModelConverter
        # Firefight's Covenant (imported: merge.py): always their lowest
        # level of detail, few triangles
        covenant = [t.index for t in xmap.tags if getattr(getattr(t, "source", None), "name", None) == FIREFIGHT_SOURCE
                    and t.group_name == "mode"]
        lowest = ("super low", "low", "medium", "high", "super high")
        model_sets = []
        for quality, view_scale in VIEW_MODEL_QUALITIES:
            suffix = f"-fp{quality}" if quality else ""
            models = ModelConverter(xmap, repacker.defs, xmap.name + suffix, args.filesystem)
            models.reduce_open_shapes = args.custom
            models.custom = args.custom
            models.lod_preferences = {i: lowest for i in covenant}
            models.budget_overrides = {i: 250 for i in covenant}
            models.first_person_budget = int(models.first_person_budget * view_scale)
            models.first_person_shape = FIRST_PERSON_SHAPES[quality]
            models.far_cards = xmap.name in hills
            stats = models.write(args.filesystem / "levels" / f"{xmap.name}{suffix}.mdl")
            print(f"{xmap.name}{suffix} models: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
            # the lighter models of 3-4 player games (the objects at half
            # their triangles, the first-person views at 350)
            low_models = ModelConverter(xmap, repacker.defs, f"{xmap.name}-low{suffix}", args.filesystem)
            low_models.reduce_open_shapes = args.custom
            low_models.custom = args.custom
            low_models.budget_scale = 0.5
            low_models.first_person_budget = int(350 * view_scale)
            low_models.first_person_deviation = 0.06
            low_models.first_person_shape = FIRST_PERSON_SHAPES_SPLIT[quality]
            low_models.detail_atlas = 64
            low_models.far_cards = f"{xmap.name}-low" in hills
            if (args.pc_expansion and xmap.name in SMALL_FIRST_PERSON_TEXTURE_MAPS or
                    args.custom and xmap.name in SMALL_FIRST_PERSON_TEXTURE_CUSTOM_MAPS):
                low_models.first_person_texture_scale = SMALL_FIRST_PERSON_TEXTURE_SCALE
            low_models.lod_preferences = {i: lowest for i in covenant}
            low_models.budget_overrides = {i: 150 for i in covenant}
            stats = low_models.write(args.filesystem / "levels" / f"{xmap.name}-low{suffix}.mdl")
            print(f"{xmap.name}-low{suffix} models: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
            model_sets += [models, low_models]
        # the obstacles' stand-ins (standins.py), coloured from the models as
        # written (the full set's)
        from . import standins
        stats = standins.write(xmap, repacker.defs, args.filesystem, xmap.name,
                               args.filesystem / "levels" / f"{xmap.name}.sti")
        print(f"{xmap.name} stand-ins: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
        # the effects' particles (port/n64/src/n64_particles.c)
        from .effects import EffectParticles
        stats = EffectParticles(xmap, repacker.defs).write(args.filesystem / "fx" / f"{xmap.name}.fx")
        print(f"{xmap.name} particles: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
        # the looks of the geometry Halo builds each frame: King of the
        # Hill's band, the flags' cloth (port/n64/src/n64_dynamic.c)
        from . import dynamic
        stats = dynamic.write(xmap, repacker.defs, args.filesystem / "fx" / f"{xmap.name}.dyn")
        print(f"{xmap.name} dynamic geometry: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
        # the displays on the first-person weapons (port/n64/src/n64_weapon_details.c)
        from . import displays
        stats = displays.write(model_sets[0], args.filesystem / "fx" / f"{xmap.name}.dsp")
        print(f"{xmap.name} weapon displays: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
        write_shield_pop(xmap, repacker.defs, args.filesystem)
        # a space map's sky (port/n64/src/n64_render.c draw_space_sky): the
        # original game's maps
        if not args.custom:
            from . import sky
            stats = sky.write(xmap, repacker.defs, args.filesystem, xmap.name)
            print(f"{xmap.name} sky: " + ", ".join(f"{k} {v}" for k, v in stats.items()))
        # the shared files the map uses (tools/n64/prune.py removes the rest)
        from .level import write_list
        # (the lighter level's own textures too: without them prune.py
        # deleted the ones only it draws, and 3-4 player games failed to
        # open them, "error opening file rom:/tex/<name>.sprite")
        write_list(args.filesystem / "tex" / f"{xmap.name}.list",
                   sorted(builder.used_textures.union(low.used_textures,
                                                      *(m.textures.used_textures for m in model_sets))))
    if args.stats:
        for g, s in sorted(repacker.stats.items(), key=lambda x: -x[1])[:25]:
            print(f"  {g} {s / 1024:8.1f} KB")


if __name__ == "__main__":
    main()
