"""Converting a map's object models (mode tags) for the N64 renderer.

Every model an object of the map uses is written at one level of detail
("low", or the nearest that exists) as tiny3d batches, like the level's
(level.py), but skinned: each vertex belongs to one node (the heavier of its
two), is stored in that node's space (the node's inverse default transform,
which the cache file keeps with each node, applied ahead of time) and is
loaded under that node's matrix. A batch is a list of segments -- (node,
vertices) -- loaded into the RSP's 70-vertex cache, then triangles that may
use vertices of several nodes, which stretches the skin between them.

A first-person model's texture is usually one atlas for the whole weapon
(512x512), far more than the 64x64 a texture can be in TMEM. Its triangles
are grouped into windows of the atlas (at DETAIL_ATLAS texels a side) that
fit 64x64, each window its own texture with its own palette; triangles too
big for any window keep the whole atlas at 64x64.

There is no lighting on the RSP for models (the first milestone): each
vertex carries a sky light from above, baked against its default-pose
normal, which stays right while a model turns about its up axis.

The output file (big-endian):

    header        'H64O', version, counts, offsets (the tables: everything up to
                  the first model's data, which the N64 keeps in memory)
    textures[]    name[24] (rom:/tex/<map>/<name>.sprite), width, height
    models[]      tag index, node count, region count (its top bit: the far
                  version is some of its own cards, far_cards.py), first region, scale
                  (its positions are stored at 1 / 2^scale: scale_shift),
                  first batch, batch count, data name[16] (rom:/mdl/<name>.bin,
                  shared by content), vertex bytes, index bytes,
                  first far batch, far batch count (the far version: the
                  whole model at a quarter of the triangles, untextured,
                  coloured with its textures' average colours; no far
                  version for players and first-person models)
    regions[]     permutation count, first permutation
    permutations[] geometry (index into geometries, -1 for none), and
                  PERMUTATION_NO_SHIELD: drawn without its energy-shield batches
    geometries[]  first batch, batch count
    batches[]     texture, flags, segment count, triangle count, first segment, index offset
    segments[]    node, cache slot, vertex count, vertex pair offset
    slides[]      after the segments: the sliding textures (MATERIAL_SLIDE; the
                  header's slide count): texture, rates s and t (1/32 texel a
                  second), pad
    model data    per model, a file of its own: its vertices (T3DVertPacked,
                  positions in node space * MODEL_SCALE), then its indices
                  (three u8 per triangle: cache slots); a batch's segments and
                  indices are offsets into its model's data. The N64 reads a
                  model's data from the cartridge when it is first drawn.
"""

import collections
import contextlib
import copy
import io
import math
import os
import struct
import tempfile
import weakref
from pathlib import Path

from PIL import Image, ImageChops

from .bitmaps import bitmap_images, decode
from .level import is_light_volume
from .unfold import corner, folded_pieces
from .stages import evaluate as evaluate_stages
from . import displays, first_person, teleporter_fields
from .decimate import decimate
from .far_cards import FAR_CARDS, cards, kept
from .level import (LevelBuilder, MATERIAL_ALPHA_TEST, MATERIAL_BLEND, MATERIAL_CHANGE_COLOR, MATERIAL_GLOW,
                    MATERIAL_SHIELD, MATERIAL_SLIDE, MATERIAL_TRANSPARENT, MATERIAL_TWO_SIDED, MATERIAL_UNTEXTURED, GREYSCALE_TEXELS,
                    Texture, fit_shade, is_energy_shield, is_teleporter_cone, is_teleporter_field, pack_normal,
                    unpack_normal,
                    texture_choices)

MODEL_SCALE = 1024.0
MAXIMUM_CACHE = 70
# a batch's texture coordinates span at most this many texels (centred on
# 0: s10.5 holds +-1024), where a part's span more (build_batches)
MODEL_UV_EXTENT = 1792.0
# (the converter's own flag, not written: a part of an alpha-blended decal
# shader, left out of the far version; above the file's 16 bits of flags,
# where MATERIAL_SHIELD is the top one)
DECAL = 0x10000
VERSION = 5
# a permutation record's bit (the geometry index below it): the geometry is
# drawn without its energy-shield batches (MATERIAL_SHIELD), and so is the
# model's far version while the object shows this permutation, where
# convert_far keeps any. A Covenant shield stand's depleted shield is its
# region's permutation "~shield_off", which has the shield at every level of
# detail but super high, the only one Halo draws for this model (its cutoffs
# are all 0: models.c render_model): the shield stayed drawn when it was down
# (shield_off_permutation)
PERMUTATION_NO_SHIELD = 0x4000
LOD_PREFERENCE = ("low", "super low", "medium", "high", "super high")
# the models whose low level folds the air intake on the hood to a spike
# (unfold.py), and the most triangles that a piece taken from the medium level
# may add to a model
FOLDED_INTAKES = ("vehicles\\warthog\\warthog", "vehicles\\rwarthog\\rwarthog")
UNFOLDED_MOST = 4
OBJECT_GROUPS = ("bipd", "vehi", "weap", "eqip", "garb", "proj", "scen", "mach", "ctrl", "lifi", "plac", "ssce")
SKY_LIGHT = (0.3, 0.2, 0.93)
# triangles a model may keep (tools/n64/decimate.py): the first-person
# models are drawn in every view
FIRST_PERSON_BUDGET = int(os.environ.get("N64_FIRST_PERSON_BUDGET", "500"))
# the first-person hands (their fingers need the triangles)
HANDS_BUDGET = FIRST_PERSON_BUDGET
MODEL_BUDGET = 400
# how far (a share of the part's size) the simplifier may move a
# first-person weapon's surface (with the budget alone the pistol lost its
# muzzle); the others keep their budget alone
FIRST_PERSON_DEVIATION = float(os.environ.get("N64_FIRST_PERSON_DEVIATION", "0.015"))
# a first-person model whose animations show how it is seen (first_person.py),
# by quality (convert.py VIEW_MODEL_QUALITIES): the triangles the hands keep,
# the most and the least a weapon keeps, and between those what a collapse may
# cost it (pixels shown times pixels moved squared). SPLIT: the 3-4 player
# sets', whose views are a quarter of the screen
FIRST_PERSON_SHAPES = ((770, 1250, 780, 400), (842, 1250, 830, 260), (1084, 1250, 930, 140))
FIRST_PERSON_SHAPES_SPLIT = ((600, 800, 400, 1500), (700, 900, 440, 1300), (842, 1000, 660, 600))
# the hands' least `most` on a map with more weapons than Halo's own
# multiplayer maps have (each weapon's poses need other fingers), and that of
# a weapon without texture windows (with less the fuel rod gun came apart)
HANDS_WEAPONS = 11
HANDS_LEAST = 700
ONE_TEXTURE_LEAST = 470
# a base map's colour is strong (first_person.py keeps it in sight) where its
# channels are this far apart, and by half of the largest (colour_marks); a
# triangle is looked at in a grid of up to so many places a side, one a texel
STRONG_COLOUR = 45
MARK_SAMPLES = 12
# a far version keeps this share of the model's triangles (at least
# FAR_MINIMUM)
FAR_SHARE = 0.25
FAR_MINIMUM = 24
# a far version with cut-out parts is kept only below this share of the
# near version's triangles
FAR_CUTOUT_SHARE = 0.75
# by the object's group: players matter most; what lies on the floor or
# flies is small on screen
GROUP_BUDGETS = {"bipd": 600, "vehi": 600, "weap": 250, "eqip": 250, "garb": 250, "proj": 150}
# static objects (scenery, machines...) bigger than this many triangles are
# pieces of the level (Custom Edition maps: Foundry's warehouse shell, pipes
# and roof are machines): they keep this share of their triangles (not a
# prop's budget) and have no far version
STATIC_GROUPS = ("scen", "mach", "ctrl", "lifi", "plac", "ssce")
# Halo's material type of an energy shield's collision surfaces ("jackal
# energy shield": a Covenant shield stand's shield, a Jackal's, a light
# bridge's top): a model whose object collides with such a surface keeps its
# glow parts in its far version (object_models, convert_far)
ENERGY_SHIELD_MATERIAL = "jackal energy shield"
BIG_STATIC_TRIANGLES = 2000
BIG_STATIC_SHARE = 0.12
# a part the simplifier left above this many times its target is simplified
# again with decimate's open_edges (open shapes: pipes, open boxes)
OPEN_EDGE_RETRY = 1.5
# first-person textures: the atlas at this size (each window is a texture
# load and a batch more: 256 cost the RSP/RDP ~15 ms a frame more than 128),
# cut into windows of at most
# WINDOW texels a side (CI4, 2 KB of TMEM); a window keeps a texel of
# margin for the filtering
DETAIL_ATLAS = int(os.environ.get("N64_DETAIL_ATLAS", "128"))
WINDOW = 64
DETAIL_WINDOWS = os.environ.get("N64_DETAIL_WINDOWS", "1") == "1"
# prepare_pc_content.py builds these owned PC maps into Xbox-format
# intermediates. Invader changes the cache layout, not the bitmap channels.
# Imported tags retain their source map through merge_tags.
PC_INTERMEDIATE_MAPS = frozenset(("dangercanyon", "deathisland", "gephyrophobia", "icefields", "infinity", "timberland"))


def matrix4x3(values):
    """(scale, forward, left, up, position) from 13 floats"""
    return values[0], values[1:4], values[4:7], values[7:10], values[10:13]


def transform_point(m, p):
    scale, f, l, u, t = m
    x, y, z = (c * scale for c in p)
    return (u[0] * z + l[0] * y + f[0] * x + t[0],
            u[1] * z + l[1] * y + f[1] * x + t[1],
            u[2] * z + l[2] * y + f[2] * x + t[2])


# the powerups' energy (stages_texture): brightened by about 1 / the blend's
# alpha (GLOW_ALPHA, n64_render.c: 112 of 255), transparent below the floor
POWERUP_ENERGY_GAIN = 2.25
POWERUP_ENERGY_FLOOR = 20
# the active camouflage's and the overshield's energy (tinted_glow_texture): Halo adds its light to the
# frame, which the N64's blender cannot (it wraps past white), so the energy is
# blended: an intensity texture of its light's strength, which is its alpha
# too, coloured by its vertices (the light's hue where it is dim) and paler
# where it is strong (n64_render.c MODEL_TINTED_GLOW); 64 texels a side (at
# 32, as an RGBA16 texture at a fixed alpha, its veins -- Halo's pattern --
# were lost and it read as a solid ball)
POWERUP_GLOW_SIZE = 64
# (texels whose light is under this share of white lie outside the energy's
# shape, the holes in its sphere: transparent)
POWERUP_GLOW_EDGE = 0.03
# the powerups' glass (tinted_glass_texture): a film at POWERUP_GLASS_ALPHA,
# its vertices' colour the background tint times POWERUP_GLASS_SHADE; the
# tinted glow's mode adds the texel times its lift (n64_render.c
# TINTED_GLOW_LIFT: 0.24 x (110, 90, 70), about +26, +21, +17 of 255), so the
# film is about (152, 155, 208) of 255; one-sided -- the pyramid
# and the cube are closed and convex, so their front panes alone cover the
# whole shape once (two-sided, each pixel was drawn twice for the same flat
# film); Halo multiplies what is behind by the tint and adds faint
# reflections, which the blender cannot: a faint grey-blue film
POWERUP_GLASS_SHADE = 0.75
POWERUP_GLASS_ALPHA = 0.24


# the active camouflage's and the overshield's energy shaders, by name (Bungie's
# tags swap the names: the camouflage's model is "over shield", its energy blue)
# -- not the other powerups' that a Custom Edition map may add (double speed,
# full spectrum vision)
POWERUP_ENERGY_SHADERS = frozenset(("powerups\\over shield\\shaders\\over shield",
                                    "powerups\\active camoflage\\shaders\\active camoflage"))
# their models (tinted_glass_texture: their glass alone)
POWERUP_MODELS = frozenset(("powerups\\over shield\\over shield", "powerups\\active camoflage\\active camoflage"))
# a first-person part's own light (lit_grey): the share of it lit from which
# its texture is stretched and tinted by itself, and the light (of 255) where
# the map that says where is empty: the PC maps' files lost the assault
# rifle's, whose glass has this much in Halo's own (a Custom Edition map's
# is its maker's)
OWN_LIGHT_LEAST = 0.1
OWN_LIGHT_LOST = 56


def is_powerup_energy(shader_name):
    """the overshield's and active camouflage's energy shaders
    (powerups\\over shield\\shaders\\over shield, powerups\\active
    camoflage\\shaders\\active camoflage): not the ammunition's glows"""
    name = shader_name.lower()
    return name.startswith("powerups\\") and "ammo" not in name


def part_size(vertices, triangles):
    """the diagonal of the box around a part's triangles (node space, which
    for a part on few nodes is close enough)"""
    used = {i for t in triangles for i in t}
    if not used:
        return 0.0
    lo = [min(vertices[i][1][k] for i in used) for k in range(3)]
    hi = [max(vertices[i][1][k] for i in used) for k in range(3)]
    return math.sqrt(sum((b - a) ** 2 for a, b in zip(lo, hi)))


# the atlas with the PC flamethrower's painted dragon face
PAINTED_ATLAS = "weapons\\flamethrower\\bitmaps\\flamethrower"


def split_painted_faces(vertices, triangles, atlas_size, span=WINDOW - 2):
    """Keep rigid painted panels out of the coarse whole-gun fallback.

    Subdivide only edges on the same bone; interpolating across two local
    bone spaces would deform the weapon. A fixed depth bounds the work.
    """
    out, midpoints = [], {}
    pending = [(tuple(t), 0) for t in triangles]
    while pending:
        tri, depth = pending.pop()
        uv = [vertices[i][2] for i in tri]
        fits = all((max(p[k] for p in uv) - min(p[k] for p in uv)) * atlas_size[k] <= span
                   for k in range(2))
        if fits or depth >= 8 or len({vertices[i][0] for i in tri}) != 1:
            out.append(tri)
            continue
        edges = [(tri[0], tri[1], tri[2]), (tri[1], tri[2], tri[0]), (tri[2], tri[0], tri[1])]
        a, b, c = max(edges, key=lambda e: sum(((vertices[e[0]][2][k] - vertices[e[1]][2][k]) * atlas_size[k])**2
                                               for k in range(2)))
        key = tuple(sorted((a, b)))
        if key not in midpoints:
            va, vb = vertices[a], vertices[b]
            average = lambda x, y: tuple((p + q) * 0.5 for p, q in zip(x, y))
            normal = average(va[4], vb[4])
            length = math.sqrt(sum(n*n for n in normal)) or 1.0
            normal = tuple(n / length for n in normal)
            shade = average(va[3], vb[3]) if isinstance(va[3], tuple) else (va[3] + vb[3]) * 0.5
            midpoints[key] = len(vertices)
            vertices.append((va[0], average(va[1], vb[1]), average(va[2], vb[2]), shade, normal))
        middle = midpoints[key]
        pending.extend((((a, middle, c), depth + 1), ((middle, b, c), depth + 1)))
    return out


def strip_triangles(indices):
    """a Direct3D triangle strip as triangles, degenerate ones dropped,
    each wound as the strip's first (clockwise front faces)"""
    out = []
    for i in range(len(indices) - 2):
        a, b, c = indices[i], indices[i + 1], indices[i + 2]
        if a == b or b == c or a == c or 0xFFFF in (a, b, c):
            continue
        out.append((a, b, c) if i % 2 == 0 else (b, a, c))
    return out


def scale_shift(least, greatest):
    """the power of two that a model is stored smaller by, so that its least and
    greatest coordinates (node space) fit the vertices' 16 bits: 0 for all but a
    few (a beam emitter's beam is 341 units long, and ended at 32)"""
    shift = 0
    while (round(least / (1 << shift) * MODEL_SCALE) < -32768 or
           round(greatest / (1 << shift) * MODEL_SCALE) > 32767):
        shift += 1
    return shift


def vertex_node(n0, n1, weight, node_count):
    """Dominant bone of a Halo compressed vertex.

    The weight uses Halo's signed-normalized 16-bit encoding: 32767 is
    +1, not one half. PC rigid vertices often retain a valid node1=0 with
    zero influence, while Xbox rigid vertices usually mark node1 absent.
    Dividing by 65535 attached nearly all PC meshes to that zero-weight
    second bone, freezing turrets and stretching animated player meshes.

    Each vertex keeps its own, also where another lies on it at rest: parts
    of a weapon part as they move (a magazine and its gun), as in Halo.
    """
    decoded = (weight & 0x7FFF) / 32767.0 - (1.0 if weight & 0x8000 else 0.0)
    decoded = min(1.0, max(0.0, decoded))
    node0 = n0 // 3 if n0 >= 0 else -1
    node1 = n1 // 3 if n1 >= 0 else -1
    node = node0 if node1 < 0 or (node0 >= 0 and decoded >= 0.5) else node1
    return node if 0 <= node < node_count else 0


def repeats(vertices, triangles):
    """whether most of a part's triangles lie outside their base map (it
    repeats over them): windows of it would be many, it stays whole"""
    outside = sum(any(not -1e-3 <= c <= 1.001 for i in tri for c in vertices[i][2]) for tri in triangles)
    return 2 * outside > len(triangles)


SOURCE_OUTLINES = weakref.WeakKeyDictionary()

# (first_person.outline_poses, and outlines: the source models', and the
# weapon's, by tag index, made part by part and as it is to be made, or None)
View = collections.namedtuple("View", "poses whole index before now", defaults=(None, None, None))

# a first-person model made: its triangles seen (made_triangles), its memory
# (first_person_bytes), its batches and the most triangles of a geometry
Made = collections.namedtuple("Made", "triangles size batches largest")

# what the game counts for a batch (its recorded commands: n64_render.c
# model_allocation), and for a texture beside its texels and palette: 64, and
# a sprite's 136 of headers
BATCH_BYTES, TEXTURE_BYTES = 768, 64 + 136


def first_person_bytes(batches, vertex_data, index_data, textures):
    """the memory the game counts for a model: its data, its batches'
    recorded commands and its textures (each index, two of the same contents
    too: the game reads both)"""
    size = len(vertex_data) + len(index_data) + len(batches) * BATCH_BYTES
    for texture in {batch[0] for batch in batches} - {-1}:
        texture = textures[texture]
        bits = int(texture.fmt.strip("RGBACI"))
        size += texture.width * texture.height * bits // 8 + TEXTURE_BYTES
        if texture.fmt.startswith("CI"):
            size += 2 << bits
    return size


class TriedModel:
    """a first-person model made in a trial converter to some numbers of
    triangles, and the number chosen (ModelConverter.first_person_choices)"""

    def __init__(self, converter, tag):
        self.tag = tag
        self.regions = converter.geometry_sources(tag)
        # (only between geometries do the textures' names count: geometry)
        self.converter = converter = converter.trial(len({gi for region in self.regions for gi in region} - {-1}) > 1)
        # (the game draws a region's first permutation)
        self.drawn = sorted({r[0] for r in self.regions if r and r[0] >= 0})
        self.names, self.source = converter.first_person_source(tag, converter.first_person_setup(tag), self.drawn)
        self.made = {}
        self.views = []
        self.most = None

    def make(self, most):
        """the model Made to `most` triangles a geometry (0: part by part),
        as ModelConverter.write makes it"""
        if most not in self.made:
            batches, vertex_data, index_data = [], bytearray(), bytearray()
            records, known = [], {}
            setup = self.converter.first_person_setup(self.tag)
            for gi in (gi for region in self.regions for gi in region if gi >= 0):
                self.converter.geometry(self.tag, gi, setup, most, 0.0, batches, vertex_data, index_data, records, known)
            triangles = [made_triangles(batches[first:first + count], vertex_data, index_data)
                         for first, count in records]
            drawn = {known[region[0]] for region in self.regions if region and region[0] >= 0}
            self.made[most] = Made([t for record in sorted(drawn) for t in triangles[record]],
                                   first_person_bytes(batches, vertex_data, index_data, self.converter.textures.textures),
                                   len(batches), max(map(len, triangles), default=0))
        return self.made[most]

    def left_open(self, view, most, weapon):
        """the pixels (first_person.open_pixels) a view leaves open with
        this model made to `most`, and a weapon's outlines or None"""
        mine = first_person.outlines(view.poses, self.names, self.make(most).triangles)
        return first_person.open_pixels(view.whole, first_person.together(mine, weapon) if weapon else mine)

    def choose(self, most):
        """the number of triangles, about `most`, that is no worse in its
        views than part by part (first_person.no_worse), or 0"""
        def measure(most, before=False):
            made = self.make(most)
            opened = [pixels for view in self.views
                      for pixels in self.left_open(view, most, view.before if before else view.now)]
            return opened, made.size, made.batches

        self.most = first_person.no_worse(measure, measure(0, True), most) if self.views else 0

    def idle(self):
        """[(its nodes' matrices, what the source covers, its lights)] of its
        weapons' idle poses"""
        found = []
        for graph in self.converter.first_person_graphs[self.tag.index]:
            place, poses = still = first_person.idle_poses(self.converter.map, self.converter.defs, graph)
            whole = self.converter.source_outlines(graph, still, self.names, self.source, first_person.SCREEN)
            for pose, rows in zip(poses, whole or ()):
                matrices = [pose[place[name]] for name in self.names]
                found.append((matrices, rows, first_person.lights(self.source, matrices)))
        return found

    def larger_gaps(self):
        """what the source closes them with (first_person.gap_corners), of the
        gaps in this weapon alone, held still, that are larger than in one
        made part by part: where the background shows (first_person.gaps), a
        light that was covered (light_spot), and a piece of its outline that
        only the other one has (lump)"""
        idle, setup = self.idle(), self.converter.first_person_setup(self.tag)

        def covers(triangles):
            return [first_person.covered(triangles, pose[0], first_person.SCREEN) for pose in idle]

        def gaps(triangles, covered):
            return [first_person.gaps(whole, made) +
                    [first_person.light_spot(whole, lights, first_person.lights(triangles, matrices))]
                    for (matrices, whole, lights), made in zip(idle, covered)]

        triangles = self.make(0).triangles if self.most == 0 else [
            t for gi in self.drawn for t in self.converter.first_person_shown(self.tag, gi, setup, self.most)]
        made = covers(triangles)
        now, before = gaps(triangles, made), None
        held = set()
        for kind in range(len(now[0]) if now else 0):
            if max(gap[kind][0] for gap in now) <= first_person.GAP_CLOSE:
                continue
            before = before or gaps(self.make(0).triangles, covers(self.make(0).triangles))
            most = max(gap[kind][0] for gap in before) + first_person.GAP_CLOSE
            for (matrices, *_), gap in zip(idle, now):
                if gap[kind][0] > most:
                    held |= first_person.gap_corners(gap[kind][1], self.source, matrices)
        for (matrices, whole, _), mine in zip(idle, made):
            if first_person.lump(whole, mine)[0] > first_person.LUMP_MOST:
                other = first_person.covered(self.make(0).triangles, matrices, first_person.SCREEN)
                pixels, piece = first_person.lump([a & b for a, b in zip(whole, other)], mine)
                if pixels > first_person.LUMP_MOST:
                    held |= first_person.gap_corners(piece, self.source, matrices)
        return held

    def close_gaps(self, again):
        """makes a weapon with larger_gaps `again`, the triangles held that
        close them; part by part where they stay"""
        for tries in range(first_person.GAP_TRIES + 1):
            held = self.larger_gaps() if self.most != 0 else None
            if not held:
                return
            if tries == first_person.GAP_TRIES:
                break
            index = self.tag.index
            self.converter.held[index] = self.converter.held.get(index, set()) | held
            self.made = {0: self.make(0)}
            again()
        self.most = 0

    def worse_weapons(self):
        """the weapons (tag indices) that leave more open, as they are to be
        made, with these hands part by part than part by part themselves"""
        return {view.index for view in self.views if view.now is not None and
                any(now > before + first_person.CLOSE for now, before in
                    zip(self.left_open(view, 0, view.now), self.left_open(view, 0, view.before)))}


def packed_place(place):
    """a place in its node's space as the vertices have it"""
    return [max(-32768, min(32767, int(round(c * MODEL_SCALE)))) for c in place]


def seen_as(flags):
    """(two-sided, glows) of a material"""
    return bool(flags & MATERIAL_TWO_SIDED), bool(flags & MATERIAL_GLOW)


def made_triangles(batches, vertex_data, index_data):
    """build_batches' triangles: [([(node, place), ...], two-sided, glows)]"""
    out = []
    for _, flags, segments, count, at in batches:
        corners = {}
        for node, slot, members, pair in segments:
            for i in range(members):
                place = struct.unpack_from(">3h", vertex_data, (pair + i // 2) * 32 + i % 2 * 8)
                corners[slot + i] = node, tuple(c / MODEL_SCALE for c in place)
        out += [([corners[i] for i in index_data[at + 3 * t:at + 3 * t + 3]], *seen_as(flags)) for t in range(count)]
    return out


def triangle_colours(source, places, triangles):
    """by triangle (its corners' texture places), its base map's colours in a
    grid over it: [(red, green, blue, 255 where the player's colour goes, the
    change colour's mask, or 0), ...]; None for a map that cannot be read, []
    for what glows without one (ModelConverter.colour_source)"""
    if not source:
        return [None if source is None else []] * len(triangles)
    w, h, texels, mask = source
    colours = [(*texels[3 * i:3 * i + 3], 255 if mask and mask[i] >= 128 else 0) for i in range(w * h)]
    grids = {n: [((j + 1 / 3) / n, (k + 1 / 3) / n) for j in range(n) for k in range(n - j)]
             for n in range(4, MARK_SAMPLES + 1)}
    floor = math.floor
    out = []
    for tri in triangles:
        (u0, v0), (u1, v1), (u2, v2) = ((places[i][0] * w, places[i][1] * h) for i in tri)
        size = max(max(u0, u1, u2) - min(u0, u1, u2), max(v0, v1, v2) - min(v0, v1, v2))
        n = max(4, min(MARK_SAMPLES, math.ceil(size)))
        u1, v1, u2, v2 = u1 - u0, v1 - v0, u2 - u0, v2 - v0
        out.append([colours[floor(v0 + v1 * a + v2 * b) % h * w + floor(u0 + u1 * a + u2 * b) % w] for a, b in grids[n]])
    return out


def colour_marks(parts):
    """by part and triangle (their triangle_colours), the share of it whose
    colour is strong or the player's, and how far apart its colours are (both
    0..1). What glows without a base map: strong, all. A model nearly all of
    one colour (a skull): strong is what is not that one's shade"""
    # (each colour once, with how often it is there)
    counts = collections.Counter()
    for part in parts:
        for colours in part:
            counts.update(colours or ())
    seen = {c: n for c, n in counts.items() if not c[3]}
    total = sum(seen.values())
    mean = [sum(c[k] * n for c, n in seen.items()) / max(1, total) for k in range(3)]
    light = max(1.0, sum(mean) / 3)

    def apart(c):
        """from the mean at this colour's brightness"""
        level = sum(c[:3]) / 3 / light
        d = [c[k] - mean[k] * level for k in range(3)]
        return max(d) - min(d)

    one = 20 * sum(n for c, n in seen.items() if apart(c) > STRONG_COLOUR) <= total

    def strong(c):
        least = max(STRONG_COLOUR, max(c[:3]) / 2)
        return max(c[:3]) - min(c[:3]) > least and (not one or apart(c) > least)

    marked = {c for c in counts if c[3] > 0 or strong(c)}

    def mark(colours):
        if not colours:
            return (0.0, 0.0) if colours is None else (1.0, 0.0)
        return (sum(c in marked for c in colours) / len(colours),
                max(max(c[k] for c in colours) - min(c[k] for c in colours) for k in range(4)) / 255)

    return [[mark(colours) for colours in part] for part in parts]


class ModelConverter:
    # the reductions for open shapes and big static models (OPEN_EDGE_RETRY,
    # BIG_STATIC_TRIANGLES): Custom Edition maps' (convert.py --custom); the
    # stock maps are converted as they always were
    reduce_open_shapes = False
    # a Custom Edition map's models (convert.py --custom): an alpha-tested
    # environment shader with no bump map drawn opaque, as the level's are
    # (level.py LevelBuilder.custom)
    custom = False
    # by address of a part of the current model: its pieces taken from the
    # medium level of detail (folded_parts)
    unfolded = {}

    def __init__(self, xmap, defs, map_name, out_dir):
        self.map = xmap
        self.defs = defs
        # textures go through the level builder's writer, named m00...
        self.textures = LevelBuilder(xmap, defs, map_name, out_dir)
        self.textures.texture_prefix = "m"
        # Halo doubles a model's colour, its lighting being kept at half;
        # the sky light baked here is whole, so the texture is not doubled
        self.textures.texture_brightness = 1.0
        # (base map, multipurpose map) -> texture with a split palette
        self.masked = {}
        # the weapons' displays by model (displays.py)
        self.displays = {}
        # glow textures of one emitted colour (glow_texture: MATERIAL_BLEND)
        self.solid_glows = set()
        # the teleporters' fields' textures (cut to their frames: teleporter_fields.py)
        self.field_textures = set()
        # intensity textures of translucent glows, their vertices' colour
        # unlit (tinted_glow_texture: MATERIAL_BLEND)
        self.tinted_glows = set()
        # (the model being written, its tag's name in lower case: the
        # powerups' glass is drawn on the two pickups' models alone)
        self.current_model = ""
        # by model tag index: a factor for its vertices' positions, flags
        # for its batches, no far version (tools/n64/ui.py's sky)
        self.position_scales = {}
        self.extra_flags = {}
        # by tag index: the models stored smaller than they are (scale_shift);
        # storage_scale: the current model's, applied as its vertices are packed
        self.scale_shifts = {}
        self.storage_scale = 1.0
        self.no_far = set()
        # (a level with a horizon: some trees have a far version of their own
        # cards, far_cards.py; those made so)
        self.far_cards = False
        self.far_trees = set()
        # by model tag index: the nodes its record gives in place of its
        # tag's (tools/n64/ui.py's ring: its groups by place); the model
        # being converted
        self.node_counts = {}
        self.current_tag = None
        self.current_scale = 1.0
        self.current_flags = 0
        # by first-person model's tag index: the animation graphs of the
        # weapons that show it (first_person.py)
        self.first_person_graphs = {}
        # and the vertices of its that stay as they are (close_gaps)
        self.held = {}
        self.models = []
        # the lighter set of 3-4 player games: the objects' budgets scaled,
        # the first-person models' (weapons and hands) set
        self.budget_scale = 1.0
        self.first_person_budget = FIRST_PERSON_BUDGET
        # how far the first-person weapons' simplifier may move their
        # surface, and their atlas's size (the 3-4 player set's views are a
        # quarter of the screen: a looser bound reaches the budget, one
        # 64-texel atlas is one texture load a part instead of several)
        self.first_person_deviation = FIRST_PERSON_DEVIATION
        self.first_person_shape = FIRST_PERSON_SHAPES[0]
        self.detail_atlas = DETAIL_ATLAS
        # the share of a side the first-person models' textures keep (their
        # atlas, its windows and their other textures: convert.py's maps
        # with smaller first-person textures), made apart from the other
        # models' (use_small_textures)
        self.first_person_texture_scale = 1.0
        self.small_textures = False
        self.other_caches = ({}, {}, {})
        # by model tag index: another order of levels of detail to take
        # (Firefight's Covenant: their lowest)
        self.lod_preferences = {}
        # by model tag index: a budget that overrides its group's
        self.budget_overrides = {}
        # the texture picker's choices of the objects' textures (by bitmap
        # name, "<name> (first person)" for a first-person atlas: level.py
        # texture_choices), and what a grey texture's vertices are
        # multiplied by (its stretch undone, times its tint: by texture)
        self.object_choices = texture_choices("objects", map_name)
        self.texture_colour = {}

    def f(self, name):
        return {fl.name: o for o, fl in self.defs.fields(name)}

    def use_small_textures(self, small):
        """the textures made from here on at first_person_texture_scale (a
        first-person model's), from caches of their own so that a texture
        another model shares keeps its size there; or as before"""
        if self.first_person_texture_scale == 1.0 or small == self.small_textures:
            return
        builder = self.textures
        caches = (builder.texture_by_bitmap, builder.grey_by_bitmap, self.masked)
        builder.texture_by_bitmap, builder.grey_by_bitmap, self.masked = self.other_caches
        self.other_caches = caches
        builder.texture_scale = self.first_person_texture_scale if small else 1.0
        self.small_textures = small

    def block(self, address):
        return struct.unpack("<iI", self.map.read(address, 8))

    def collides_as_shield(self, tag, shield_type):
        """whether an object's collision model has a material of an energy
        shield's type (ENERGY_SHIELD_MATERIAL): it stops shots and players
        there, so that part must show at every distance"""
        datum = struct.unpack("<I", self.map.read(tag.address + self.f("Object")["collision model"] + 12, 4))[0]
        collision = self.map.tag(datum)
        if collision is None or collision.group_name != "coll":
            return False
        cf, mf = self.f("ModelCollisionGeometry"), self.f("ModelCollisionGeometryMaterial")
        size = self.defs.size("ModelCollisionGeometryMaterial")
        count, pointer = self.block(collision.address + cf["materials"])
        return any(struct.unpack("<H", self.map.read(pointer + i * size + mf["material type"], 2))[0] == shield_type
                   for i in range(max(count, 0)))

    def object_models(self):
        """the model tags the map's objects use"""
        of = self.f("Object")
        found = []
        self.budgets = {}
        self.first_person = set()
        self.hands = set()
        # models static objects use (big ones: BIG_STATIC_TRIANGLES)
        self.static = set()
        # models a unit (a player) uses keep their textures at any distance
        # (a player's colour)
        self.units = set()
        # models of objects with an energy shield's collision surfaces
        # (ENERGY_SHIELD_MATERIAL): their glow parts in the far version too
        self.shield_models = set()
        shield_type = self.defs.enums["MaterialType"]["options"].index(ENERGY_SHIELD_MATERIAL)
        for tag in self.map.tags:
            if tag.group_name not in OBJECT_GROUPS:
                continue
            datum = struct.unpack("<I", self.map.read(tag.address + of["model"] + 12, 4))[0]
            model = self.map.tag(datum)
            if model is not None and model.group_name == "mode":
                if model not in found:
                    found.append(model)
                # a model several groups use keeps the largest budget
                budget = int(GROUP_BUDGETS.get(tag.group_name, MODEL_BUDGET) * self.budget_scale)
                self.budgets[model.index] = max(self.budgets.get(model.index, 0), budget)
                if tag.group_name in ("bipd", "vehi"):
                    self.units.add(model.index)
                if tag.group_name in STATIC_GROUPS:
                    self.static.add(model.index)
                if self.collides_as_shield(tag, shield_type):
                    self.shield_models.add(model.index)
        # the first-person views: each weapon's model, and the hands
        wf = self.f("Weapon")
        # (every weapon's animations move the hands)
        graphs = []
        for tag in self.map.tags:
            if tag.group_name == "weap":
                datum = struct.unpack("<I", self.map.read(tag.address + wf["first person model"] + 12, 4))[0]
                model = self.map.tag(datum)
                if model is not None and model.group_name == "mode" and model not in found:
                    found.append(model)
                if model is not None:
                    self.budgets[model.index] = self.first_person_budget
                    self.first_person.add(model.index)
                    datum = struct.unpack("<I", self.map.read(tag.address + wf["first person animations"] + 12, 4))[0]
                    graph = self.map.tag(datum)
                    if graph is not None and graph.group_name == "antr":
                        of_model = self.first_person_graphs.setdefault(model.index, [])
                        for known in (of_model, graphs):
                            if graph not in known:
                                known.append(graph)
        gf = self.f("Globals")
        for tag in self.map.tags:
            if tag.group_name == "matg":
                count, pointer = self.block(tag.address + gf["first person interface"])
                if count > 0:
                    datum = struct.unpack("<I", self.map.read(pointer + 12, 4))[0]
                    model = self.map.tag(datum)
                    if model is not None and model.group_name == "mode" and model not in found:
                        found.append(model)
                    if model is not None:
                        self.budgets[model.index] = self.first_person_budget
                        self.first_person.add(model.index)
                        self.hands.add(model.index)
                        self.first_person_graphs[model.index] = graphs
        # (by name: maps with the same weapons share the files)
        for of_model in self.first_person_graphs.values():
            of_model.sort(key=lambda graph: graph.name)
        self.budgets.update(self.budget_overrides)
        return found

    def shader_v_floor(self, geometries, count, shader_index, v_scale):
        """the whole repeats under the lowest texture v (the model's base map
        v scale applied) of a model's parts drawn with one of its shaders (by
        index), 0 if none (cone_texture: the cone's v runs from 1 to 2)"""
        gf, pf = self.f("ModelGeometry"), self.f("ModelGeometryPart")
        gsize, psize = self.defs.size("ModelGeometry"), self.defs.size("ModelGeometryPart")
        lowest = None
        for g in range(max(count, 0)):
            pc, pp = self.block(geometries + g * gsize + gf["parts"])
            for p in range(max(pc, 0)):
                raw = self.map.read(pp + p * psize, psize)
                if struct.unpack_from("<h", raw, pf["shader index"])[0] != shader_index:
                    continue
                vertex_count = struct.unpack_from("<I", raw, pf["vertex count"])[0]
                vertex_entry = struct.unpack_from("<I", raw, pf["vertex offset"])[0]
                if not vertex_count or not vertex_entry:
                    continue
                vertex_pointer = struct.unpack("<I", self.map.read(vertex_entry + 4, 4))[0]
                data = self.map.read(vertex_pointer, vertex_count * 32)
                low = min(struct.unpack_from("<h", data, v * 32 + 26)[0] for v in range(vertex_count)) / 32767.0 * v_scale
                lowest = low if lowest is None else min(lowest, low)
        return math.floor(lowest + 1e-3) if lowest is not None else 0

    def shader_texture(self, shader_datum, v_floor=lambda: 0):
        """(texture, material flags, base map's bitmap or None) of a model's shader (tools/n64/level.py's
        MATERIAL_* bits): two-sided shaders are drawn without culling. (v_floor: shader_v_floor of the parts
        drawn with it, asked for by a receiver's cone)"""
        tag = self.map.tag(shader_datum)
        if tag is None:
            return -1, 0, None
        if tag.group_name == "soso":
            so = self.f("ShaderModel")
            base = struct.unpack("<I", self.map.read(tag.address + so["base map"] + 12, 4))[0]
            model_flags = struct.unpack("<H", self.map.read(tag.address + so["shader model flags"], 2))[0]
            flags = MATERIAL_TWO_SIDED if model_flags & 2 else 0
            # Native Xbox multipurpose maps use blue; the PC intermediates
            # retain PC pixels (alpha), even though their cache format is
            # Xbox. Bit 6 explicitly selects Xbox order for PC shaders.
            change_source = struct.unpack("<H", self.map.read(tag.address + so["change color source"], 2))[0]
            multipurpose = struct.unpack("<I", self.map.read(tag.address + so["multipurpose map"] + 12, 4))[0]
            channel = self.change_channel(tag, model_flags)
            # Halo tests the base map's alpha (at 0x7F) unless the shader says
            # "not alpha tested"; an alpha-blended decal (bit 3) is blended
            # by it -- here both cut out, where the base map has transparent
            # texels (Sidewinder's snow pines' needles, Blood Gulch's shrubs
            # and plants were solid cards; the weapons' decals were drawn
            # whole over their bodies)
            cut = (not model_flags & 4 or model_flags & 8) and self.textures.has_cutout(base)
            cut_flags = (MATERIAL_ALPHA_TEST | (DECAL if model_flags & 8 else 0)) if cut else 0
            texture = self.chosen_texture(base, bool(cut), None,
                                          player_colour=bool(change_source and self.map.tag(multipurpose) is not None))
            source = (base, None)
            light = self.own_light(tag, multipurpose)
            choice = self.object_choice(base, first_person=True)
            if light is not None and choice is not None and choice.option.endswith("-tint"):
                source = (base, None, channel, light)
            if texture is not None:
                return texture, flags | cut_flags, source
            dither = self.colours_dithered(base)
            if change_source and self.map.tag(multipurpose) is not None:
                texture = self.masked_texture(base, multipurpose, cut, channel, dither=dither)
                if texture >= 0:
                    return texture, flags | MATERIAL_CHANGE_COLOR | cut_flags, (base, multipurpose, channel)
            if cut:
                return self.textures.cutout_texture(base, dither=dither)[0], flags | cut_flags, (base, None)
            return self.textures.texture(base, dither=dither), flags, source
        if tag.group_name == "senv":
            so = self.f("ShaderEnvironment")
            base = struct.unpack("<I", self.map.read(tag.address + so["base map"] + 12, 4))[0]
            env_flags = struct.unpack("<H", self.map.read(tag.address + so["shader environment flags"], 2))[0]
            bump = struct.unpack("<I", self.map.read(tag.address + so["bump map"] + 12, 4))[0]
            # (a Custom Edition map's: no bump map, nothing to cut -- custom)
            if self.custom and bump == 0xFFFFFFFF:
                env_flags &= ~1
            scale = struct.unpack("<f", self.map.read(tag.address + so["bump map scale"], 4))[0] or 1.0
            # (a Custom Edition map's: a flat base map, the picture in the
            # primary detail map -- Area 54's masks -- composed as Halo draws
            # an object's environment shader)
            if self.custom:
                texture = self.flat_base_detail_texture(tag, base, bump if env_flags & 1 else None, scale)
                if texture is not None:
                    return texture, MATERIAL_ALPHA_TEST if env_flags & 1 else 0, None
            if env_flags & 1:
                texture = self.chosen_texture(base, True, (bump, scale))
                if texture is not None:
                    return texture, MATERIAL_ALPHA_TEST, None
                # Keep the composed mask intact; base-only atlas windows
                # would throw the bump alpha away again.
                return (self.textures.environment_texture(base, bump, scale, dither=self.colours_dithered(base)),
                        MATERIAL_ALPHA_TEST, None)
            texture = self.chosen_texture(base, False, None)
            if texture is not None:
                return texture, 0, (base, None)
            return self.textures.texture(base, dither=self.colours_dithered(base)), 0, (base, None)
        # transparent shaders (glowing screens, sights, meters): meters and
        # numeric displays need Halo's own drawing and are left out (texture
        # None: the part is not converted);
        # the rest are cut-out glows of their first map
        if tag.group_name == "smet":
            return None, 0, None
        # light volumes, left out: the spotlights' cones on Rat Race,
        # Derelict and Damnation (car_spotlight, dam_spotlight:
        # b40_volumelight_nolight), faint glows in Halo, drawn here as solid
        # cones by the glow below -- triangles for nothing
        if is_light_volume(tag.name):
            return None, 0, None
        flags = MATERIAL_TRANSPARENT | MATERIAL_GLOW
        # the transparent shaders' own flags: "two sided" is bit 2, "numeric"
        # bit 7
        for struct_name, field, group in (("ShaderTransparentChicago", "shader transparent chicago flags", "schi"),
                                          ("ShaderTransparentChicagoExtended", "shader transparent chicago extended flags", "scex"),
                                          ("ShaderTransparentGeneric", "shader transparent generic flags", "sotr"),
                                          ("ShaderTransparentGlass", "shader transparent glass flags", "sgla")):
            if tag.group_name == group:
                fields = self.f(struct_name)
                value = self.map.read(tag.address + fields[field], 1)[0] if field in fields else 0
                if value & 4:
                    flags |= MATERIAL_TWO_SIDED
                if value & 0x80 and group != "sgla":
                    return None, 0, None
        # the needler's glass (its needles in first person, the needler
        # ammo's crystals): the glass's first map is its reflection cube, a
        # grey one -- the needles were grey; its colour is its tint, drawn
        # as a translucent glow of it (the other glass, clear or faintly
        # tinted, stays as it was)
        if tag.group_name == "sgla" and "needler" in tag.name.lower():
            texture = self.glass_tint_texture(tag)
            if texture >= 0:
                return texture, flags | MATERIAL_BLEND, None
        # the powerups' glass (the active camouflage's pyramid, the
        # overshield's cube, which their clamps hold): near clear in Halo, a
        # faint blue tint and faint reflections -- a faint film of its tint
        # (its first map, a grey reflection cube, was a grey patch over the
        # energy inside; left out, the clamps floated)
        if tag.group_name == "sgla" and tag.name.lower().endswith("\\powerup glass"):
            # (on the two pickups' models alone: a Custom Edition map's other
            # powerups -- double speed, full spectrum vision -- and the item
            # collection's model share this shader and keep it left out)
            texture = self.tinted_glass_texture(tag) if self.current_model in POWERUP_MODELS else -1
            if texture < 0:
                return None, 0, None
            return texture, (flags | MATERIAL_BLEND) & ~MATERIAL_TWO_SIDED, None
        # the active camouflage's and the overshield's energy (the
        # camouflage's blue, the overshield's red: grey noise maps coloured by
        # the shader's stages, added to the frame in Halo; the PC version's, a
        # chicago shader, in its own colour map -- its first map, a grey dust
        # that slides over it, was drawn alone, a grey sphere): its light as a
        # translucent glow
        if tag.group_name in ("sotr", "schi") and tag.name.lower() in POWERUP_ENERGY_SHADERS:
            texture = self.tinted_glow_texture(tag)
            if texture >= 0:
                return texture, flags | MATERIAL_BLEND, None
        # (another powerup's energy, a transparent generic shader: its stages
        # evaluated into a coloured texture, drawn translucent -- its first
        # map alone was a grey cut-out)
        if tag.group_name == "sotr" and is_powerup_energy(tag.name):
            texture = self.stages_texture(tag)
            if texture >= 0:
                return texture, flags | MATERIAL_BLEND, None
        # a Covenant shield stand's or a Jackal's shield: its shape and its
        # pale rim, translucent, a noise sliding over them; its colour the
        # game's (level.py shield_texture)
        if not self.custom and tag.group_name in ("sotr", "schi") and is_energy_shield(tag.name):
            texture = self.textures.shield_texture(tag)
            if texture >= 0:
                return texture, flags | MATERIAL_BLEND | MATERIAL_SHIELD | (
                    MATERIAL_SLIDE if texture in self.textures.slides else 0), None
        # a teleporter's field: its noise in its colour, sliding, translucent
        # (Halo adds it to the frame: noise maps sliding over a mask) --
        # level.py energy_texture
        if not self.custom and tag.group_name in ("sotr", "schi") and is_teleporter_field(tag.name):
            texture = self.textures.energy_texture(tag, self.textures.energy_colour(tag))
            if texture >= 0:
                self.field_textures.add(texture)
                return texture, flags | MATERIAL_BLEND | (MATERIAL_SLIDE if texture in self.textures.slides else 0), None
        # a teleporter receiver's cone of light (Halo adds two sliding dust
        # maps times a green gradient: a faint haze over the pad, brightest
        # near its foot): level.py cone_texture, sliding, translucent. It was a
        # solid green block (the original game's shader: one emitted colour)
        # or an opaque grey speckle (the PC version's: none)
        if not self.custom and tag.group_name == "schi" and is_teleporter_cone(tag.name):
            texture = self.textures.cone_texture(tag, v_floor())
            if texture >= 0:
                return texture, flags | MATERIAL_BLEND | (MATERIAL_SLIDE if texture in self.textures.slides else 0), None
        texture = self.glow_texture(tag)
        # a glow of one emitted colour (a teleporter's energy) is drawn
        # translucent: solid, Sidewinder's teleporters were opaque green slabs
        if texture in self.solid_glows:
            flags |= MATERIAL_BLEND
        return texture, flags, None

    def object_choice(self, bitmap_datum, first_person=False):
        """the texture picker's (option, tint or None) for an object's
        bitmap (its first-person atlas's), or None"""
        tag = self.map.tag(bitmap_datum) if bitmap_datum != 0xFFFFFFFF else None
        if tag is None:
            return None
        return self.object_choices.get(tag.name.lower() + (" (first person)" if first_person else ""))

    def colours_dithered(self, base):
        """whether the texture picker chose an object bitmap's 16 colours
        dithered more (level.py write_texture, dither.py)"""
        choice = self.object_choice(base)
        return choice is not None and choice.option == "ci4-64x64" and choice.dither

    def flat_base_detail_texture(self, tag, base, bump, bump_scale):
        """the texture of an object's environment shader (tag) whose base
        map is one flat colour and whose picture is in its primary detail
        map (Area 54's masks: a white base, the face in the detail map and
        in the bump map's alpha), composed as Halo draws an object's
        environment shader (rasterizer_xbox_models.c,
        rasterizer_model_draw_environment_shader: the base map and the
        primary detail map by the detail function -- double/biased multiply
        2 x base x detail, clamped; multiply base x detail; double/biased
        add base + 2 x detail - 1 -- the alpha test on the bump map's
        alpha), with the base's mean colour, on a square of the detail map's
        largest side (at least 64). Cut out by the bump map's alpha (bump:
        environment_alpha) where the shader is alpha tested. None, to draw
        it as before, unless the base map has no texture picker's choice of
        another format and is flat (each RGB channel's spread at most 8, as
        read at 64 texels a side), the primary detail map decodes and lies
        on the base map's texels (scale 1), and an alpha-tested shader's
        bump map has an image"""
        key = ("flat-base-detail", tag.index)
        if key in self.textures.texture_by_bitmap:
            return self.textures.texture_by_bitmap[key]
        self.textures.texture_by_bitmap[key] = None
        so = self.f("ShaderEnvironment")
        read = lambda field, fmt: struct.unpack(fmt, self.map.read(tag.address + so[field], struct.calcsize(fmt)))[0]

        def image(datum, size):
            bitmap = self.map.tag(datum) if datum != 0xFFFFFFFF else None
            images = bitmap_images(self.map, bitmap, self.defs) if bitmap is not None else []
            try:
                return decode(self.map, images[0], size).convert("RGBA") if images else None
            except (ValueError, OSError):
                return None

        # (a texture picker's choice of another format for the base keeps
        # its own path)
        choice = self.object_choice(base)
        if choice is not None and choice[0] != "ci4-64x64":
            return None
        base_img = image(base, 64)
        if base_img is None or max(hi - lo for lo, hi in base_img.convert("RGB").getextrema()) > 8:
            return None
        if read("primary detail map scale", "<f") != 1.0:
            return None
        detail = image(struct.unpack("<I", self.map.read(tag.address + so["primary detail map"] + 12, 4))[0], 256)
        if detail is None:
            return None
        if bump is not None:
            bump_tag = self.map.tag(bump)
            if bump_tag is None or not bitmap_images(self.map, bump_tag, self.defs):
                return None
        # (on a square of the detail map's largest side, at least the 64
        # texels a side the base map's cut-out had: write_texture keeps the
        # aspect, so neither the detail nor the bump map's shape is written
        # coarser than before)
        side = max(64, detail.width, detail.height)
        size = (side, side)
        primary = detail.convert("RGB").resize(size, Image.BILINEAR)
        colour = [sum(c.getdata()) / (c.width * c.height) / 255.0 for c in base_img.convert("RGB").split()]
        function = read("detail map function", "<H")
        out = []
        for p in primary.getdata():
            texel = []
            for k in range(3):
                d = p[k] / 255.0
                v = 2.0 * colour[k] * d if function == 0 else colour[k] * d if function == 1 else \
                    colour[k] + 2.0 * d - 1.0
                texel.append(max(0, min(255, round(v * 255))))
            out.append(tuple(texel) + (255,))
        img = Image.new("RGBA", size)
        img.putdata(out)
        name = self.map.tag(base).name
        dither = self.colours_dithered(base)
        if bump is not None:
            img = self.textures.environment_alpha(img, bump, bump_scale)
            texture = self.textures.write_texture(img, name, cutout=True, dither=dither)
        else:
            texture = self.textures.write_texture(img, name, dither=dither)
        self.textures.texture_by_bitmap[key] = texture
        return texture

    def chosen_texture(self, base, cutout, alpha_source, player_colour=False):
        """an object texture in the format the texture picker chose for it
        (a third-person one), or None to make it as before: greyscale (I4;
        IA4 cut out) with its vertices multiplied by its stretch undone
        and its tint (texture_colour), or full colour (RGBA16 64x32). A
        texture with the player's colour keeps its 16 colours, the palette's
        upper half the player's -- unless the picker chose otherwise, which
        it said would lose the colour"""
        choice = self.object_choice(base)
        if choice is None or choice[0] == "ci4-64x64":
            return None
        if player_colour:
            # (the picker said so: its other options lose the colour change)
            print(f"{self.map.name}: {self.map.tag(base).name}: {choice[0]}, without the player's colour")
        if choice[0] == "colour-32x64":
            tag = self.map.tag(base)
            img = decode(self.map, bitmap_images(self.map, tag, self.defs)[0], 64)
            if cutout and alpha_source is not None:
                img = self.textures.environment_alpha(img, *alpha_source)
            return self.textures.write_texture(img, tag.name, fmt="RGBA16", cutout=cutout, box=(64, 32))
        return self.grey_texture(base, cutout, alpha_source, choice)

    def grey_texture(self, base, cutout, alpha_source, choice):
        """level.py's grey texture of a bitmap (choice: the texture
        picker's, its texels and tint), its vertices' multiplier noted, the
        far version's colour the grey's mean times the tint"""
        option, tint = choice.option, choice.tint
        limit = GREYSCALE_TEXELS if option.startswith("grey-128x64") else GREYSCALE_TEXELS // 2
        texture, shade = self.textures.grey_texture(base, cutout, alpha_source, limit, dither=choice.dither)
        if texture < 0:
            return None
        tint = (tint or self.textures.grey_tint(base)) if option.endswith("-tint") else (1.0, 1.0, 1.0)
        self.texture_colour[texture] = tuple(shade * t for t in tint)
        t = self.textures.textures[texture]
        t.colour = tuple(min(1.0, c * k) for c, k in zip(t.colour, tint))
        return texture

    def grey_window(self, grey, alpha, name, colour):
        """an atlas window of a grey first-person texture (I4; IA4 cut
        out): its texture, its vertices' multiplier noted"""
        index = len(self.textures.textures)
        work_dir = self.textures.out_dir / "tex" / f".{self.textures.map_name}"
        work_dir.mkdir(parents=True, exist_ok=True)
        png = work_dir / f"{self.textures.texture_prefix}w{index:02d}.png"
        if alpha is not None:
            Image.merge("LA", (grey, alpha)).save(png)
        else:
            grey.save(png)
        sprite = self.textures.make_sprite(png, "IA4" if alpha is not None else "I4")
        mean = sum(grey.getdata()) / (grey.width * grey.height) / 255.0
        self.textures.textures.append(Texture(sprite, grey.width, grey.height,
                                              tuple(min(1.0, mean * c) for c in colour),
                                              fmt="IA4" if alpha is not None else "I4"))
        self.texture_colour[index] = colour
        return index

    def stages_texture(self, shader_tag):
        """a transparent generic shader's stages evaluated (tools/n64/stages.py)
        as an RGBA16 texture for a translucent glow (MATERIAL_BLEND): Halo
        adds the colour to the frame, the N64 blends it at GLOW_ALPHA, so the
        colour is brightened by about as much, and the texels that add next
        to nothing are transparent (blended, they would darken); or -1"""
        key = ("stages", shader_tag.index)
        if key in self.masked:
            return self.masked[key]
        img = evaluate_stages(self.map, self.defs, shader_tag, 32)
        index = self.energy_glow_texture(img, shader_tag.name) if img is not None else -1
        self.masked[key] = index
        return index

    def energy_glow_texture(self, img, name):
        """a powerup energy's colour (an image) as stages_texture's
        translucent glow (RGBA16), or -1 if it adds next to nothing"""
        rgb = img.convert("RGB").point(lambda v: min(255, int(v * POWERUP_ENERGY_GAIN)))
        seen = [px for px in rgb.getdata() if max(px) >= POWERUP_ENERGY_FLOOR]
        if not seen:
            return -1
        # (the transparent texels take the mean colour: filtered, they
        # would otherwise darken the edges)
        mean = tuple(sum(px[k] for px in seen) // len(seen) for k in range(3))
        out = Image.new("RGBA", rgb.size)
        out.putdata([px + (255,) if max(px) >= POWERUP_ENERGY_FLOOR else mean + (0,)
                     for px in rgb.getdata()])
        return self.textures.write_texture(out, name, fmt="RGBA16")

    def tinted_glow_texture(self, shader_tag):
        """a powerup energy's light -- the original game's shader's stages evaluated
        (tools/n64/stages.py), the PC version's colour map lifted by its dust
        (chicago_energy_image) -- as an intensity texture (I4) of its
        strength: its light as Halo adds it (0 to 1, no floor, no gain) within
        the energy's shape, 0 outside it; its vertices' colour the light's hue
        where it is dim, the dimmer half of its shape (texture_colour, unlit:
        tinted_glows). Drawn as MATERIAL_BLEND, which with an intensity
        texture is n64_render.c's MODEL_TINTED_GLOW. Or -1"""
        key = ("tinted glow", shader_tag.index)
        if key in self.masked:
            return self.masked[key]
        index = -1
        size = POWERUP_GLOW_SIZE
        # (evaluated at twice the size, then averaged: the veins' share of a
        # texel kept)
        img = evaluate_stages(self.map, self.defs, shader_tag, 2 * size) if shader_tag.group_name == "sotr" else \
            self.chicago_energy_image(shader_tag, 2 * size)
        rgb = list(img.convert("RGB").resize((size, size), Image.BOX).getdata()) if img is not None else []
        lights = [max(px) / 255.0 for px in rgb]
        within = sorted(v for v in lights if v > POWERUP_GLOW_EDGE)
        if within:
            out = Image.new("L", (size, size))
            # (in I4's 16 steps, as mksprite writes them)
            out.putdata([round(v * 15) * 17 if v > POWERUP_GLOW_EDGE else 0 for v in lights])
            index = self.textures.write_texture(out, shader_tag.name, fmt="I4")
            median = within[len(within) // 2]
            dim = [px for px, v in zip(rgb, lights) if POWERUP_GLOW_EDGE < v <= median]
            self.texture_colour[index] = tuple(sum(px[k] / max(px) for px in dim) / len(dim) for k in range(3))
            self.tinted_glows.add(index)
        self.masked[key] = index
        return index

    def chicago_energy_image(self, shader_tag, size):
        """a PC powerup energy shader's (shader_transparent_chicago) colour
        at size x size, or None: Halo's map chain adds (dust 0 + dust 1) x
        colour + colour, its two dust maps sliding -- here the colour map
        (the first whose bitmap is the powerup's own, under powerups\\) times
        the dust's mean lift (1 + twice the first map's mean)"""
        f = self.f("ShaderTransparentChicago")
        mf = self.f("ShaderTransparentChicagoMap")
        map_size = self.defs.size("ShaderTransparentChicagoMap")
        count, pointer = struct.unpack("<iI", self.map.read(shader_tag.address + f["maps"], 8))

        def image(i):
            datum = struct.unpack("<I", self.map.read(pointer + i * map_size + mf["map"] + 12, 4))[0]
            bitmap = self.map.tag(datum) if datum != 0xFFFFFFFF else None
            images = bitmap_images(self.map, bitmap, self.defs) if bitmap is not None else []
            try:
                img = decode(self.map, images[0], size).convert("RGB") if images else None
            except ValueError:
                img = None
            return bitmap, img

        maps = [image(i) for i in range(min(max(count, 0), 4))]
        colour = next((img for bitmap, img in maps if img is not None and bitmap.name.lower().startswith("powerups\\")),
                      None)
        if colour is None or maps[0][1] is None or maps[0][1] is colour:
            return None
        dust = maps[0][1]
        lift = 1.0 + 2.0 * sum(sum(ch.getdata()) for ch in dust.split()) / (3 * dust.width * dust.height * 255.0)
        return colour.resize((size, size), Image.BILINEAR).point(lambda v: min(255, int(v * lift)))

    def tinted_glass_texture(self, shader_tag):
        """a powerup's glass as a tinted glow (tinted_glow_texture's drawing):
        an intensity texture (I8) of POWERUP_GLASS_ALPHA, its vertices' colour
        the glass's background tint times POWERUP_GLASS_SHADE (the mode adds
        TINTED_GLOW_LIFT times the texel: the film about (152, 155, 208) of
        255), or -1 if it has no tint"""
        key = ("tinted glass", shader_tag.index)
        if key in self.masked:
            return self.masked[key]
        index = -1
        fields = self.f("ShaderTransparentGlass")
        tint = struct.unpack("<3f", self.map.read(shader_tag.address + fields["background tint color"], 12)) \
            if "background tint color" in fields else (0.0, 0.0, 0.0)
        if max(tint) > 0.05:
            index = self.textures.write_texture(Image.new("L", (4, 4), round(POWERUP_GLASS_ALPHA * 255)),
                                                shader_tag.name, fmt="I8")
            self.texture_colour[index] = tuple(max(0.0, min(1.0, c)) * POWERUP_GLASS_SHADE for c in tint)
            self.tinted_glows.add(index)
        self.masked[key] = index
        return index

    def glass_tint_texture(self, shader_tag):
        """a glass shader's tint seen face on (its perpendicular tint, else
        its background tint) as a solid glow, or -1 if it has none"""
        key = ("glass", shader_tag.index)
        if key in self.masked:
            return self.masked[key]
        index = -1
        fields = self.f("ShaderTransparentGlass")
        for field in ("perpendicular tint color", "background tint color"):
            if field not in fields:
                continue
            tint = struct.unpack("<3f", self.map.read(shader_tag.address + fields[field], 12))
            if max(tint) > 0.05:
                colour = tuple(int(max(0.0, min(1.0, c)) * 255) for c in tint) + (255,)
                index = self.textures.write_texture(Image.new("RGBA", (4, 4), colour), shader_tag.name, fmt="RGBA16")
                self.solid_glows.add(index)
                break
        self.masked[key] = index
        return index

    def glow_texture(self, shader_tag):
        """a transparent shader's first map as a cut-out glow (RGBA16): its
        brighter texels, the rest transparent (the RDP's additive blending
        wraps around)"""
        found = []

        def on_dependency(t, address, f, path, group, datum):
            if group == 0x6269746D and datum != 0xFFFFFFFF and not found:  # 'bitm'
                found.append(datum)

        from .walk import Walker
        Walker(self.map, self.defs).walk(shader_tag, on_dependency=on_dependency)
        if not found:
            return -1
        key = ("glow", found[0], shader_tag.index)
        if key in self.masked:
            return self.masked[key]
        index = -1
        tag = self.map.tag(found[0])
        images = bitmap_images(self.map, tag, self.defs) if tag is not None else []
        if images:
            try:
                img = decode(self.map, images[0], 32)
            except ValueError:
                img = None
            if img is not None:
                r, g, b, a = img.convert("RGBA").split()
                # a grey map (a mask: its colour comes from the shader's
                # other layers, as the teleporters' energy) takes the colour
                # the shader emits, solid
                emitted = struct.unpack("<3f", self.map.read(shader_tag.address + self.f("Shader")["color of emitted light"], 12))
                spread = max(abs(x - y) for x, y in zip(r.getextrema() + g.getextrema(), g.getextrema() + b.getextrema()))
                if spread < 24 and max(emitted) - min(emitted) > 0.2:
                    colour = tuple(int(max(0.0, min(1.0, c)) * 255) for c in emitted) + (255,)
                    img = Image.new("RGBA", (4, 4), colour)
                    index = self.textures.write_texture(img, tag.name, fmt="RGBA16")
                    self.solid_glows.add(index)
                else:
                    brightness = Image.merge("RGB", (r, g, b)).convert("L").point(lambda v: 255 if v >= 48 else 0)
                    index = self.textures.write_texture(Image.merge("RGBA", (r, g, b, brightness)), tag.name, fmt="RGBA16")
        self.masked[key] = index
        return index

    def change_channel(self, shader, flags):
        """Pixel layout follows an imported shader's source, not the map
        receiving it. Native Xbox maps predate the explicit PC Xbox-order
        flag; their multipurpose pixels always use blue.
        """
        source = getattr(shader, "source", None) or self.map
        return "A" if source.name in PC_INTERMEDIATE_MAPS and not flags & 64 else "B"

    def own_light(self, shader, multipurpose):
        """the light an object's shader gives itself in Halo: (its
        multipurpose map, whose green says where, the colour), or None where
        it has none or changes it with the time"""
        so = self.f("ShaderModel")
        moves = struct.unpack("<H", self.map.read(shader.address + so["animation function"], 2))[0]
        colour = struct.unpack("<3f", self.map.read(shader.address + so["animation color upper bound"], 12))
        return (multipurpose, colour) if not moves and max(colour) > 0 and self.map.tag(multipurpose) is not None else None

    def lit_grey(self, atlas, light, vertices, triangles):
        """a first-person part's grey atlas (its greys, the multiplier) where
        the part is lit by itself all over -- the assault rifle's display:
        its own light on its colours, and the stretch and the tint those of
        the texels it uses, not of the whole atlas, whose bright parts are
        others' -- or None"""
        width, height = atlas.size
        mask = self.change_mask(light[0], atlas.size, "G")
        if mask is None:
            return None
        if (not self.custom and not mask.getextrema()[1] and
                not self.change_mask(light[0], atlas.size, "A").getextrema()[1]):
            mask = Image.new("L", atlas.size, OWN_LIGHT_LOST)
        used = set()
        for tri in triangles:
            us, vs = ([vertices[i][2][k] * size for i in tri] for k, size in enumerate(atlas.size))
            used.update((x % width, y % height) for x in range(math.floor(min(us)), math.ceil(max(us)))
                        for y in range(math.floor(min(vs)), math.ceil(max(vs))))
        if not used or sum(mask.getpixel(at) for at in used) < OWN_LIGHT_LEAST * 255 * len(used):
            return None
        lit = Image.merge("RGB", [ImageChops.add(band, ImageChops.multiply(band, mask.point(lambda v, c=c: int(v * c + 0.5))))
                                  for band, c in zip(atlas.convert("RGB").split(), light[1])])
        grey = lit.convert("L")
        top = max(grey.getpixel(at) for at in used) or 1
        texels = [(grey.getpixel(at), lit.getpixel(at)) for at in used]
        square = sum(g * g for g, _ in texels) or 1
        return (grey.point(lambda v: int(round(min(15, round(v / top * 15)) * 17))),
                tuple(top / 255.0 * sum(c[k] * g for g, c in texels) / square for k in range(3)))

    def change_mask(self, multipurpose, size, channel="B"):
        """The source shader's colour-change channel at size."""
        tag = self.map.tag(multipurpose)
        images = bitmap_images(self.map, tag, self.defs) if tag is not None else []
        if not images:
            return None
        try:
            img = decode(self.map, images[0], max(size))
        except ValueError:
            return None
        return img.getchannel(channel).resize(size, Image.BILINEAR)

    def masked_texture(self, base, multipurpose, cutout=False, channel="B", dither=False):
        """the base map whole at 64x64, its palette split by the colour-change
        mask (and its transparent texels cut out; dithered more, the
        picker's choice), or -1"""
        key = (base, multipurpose, bool(cutout), channel) + (("dither",) if dither else ())
        if key in self.masked:
            return self.masked[key]
        index = -1
        tag = self.map.tag(base)
        images = bitmap_images(self.map, tag, self.defs) if tag is not None else []
        if images:
            try:
                img = decode(self.map, images[0], 64)
            except ValueError:
                img = None
            mask = self.change_mask(multipurpose, img.size, channel) if img is not None else None
            if img is not None:
                index = self.textures.write_texture(img, tag.name, mask=mask, cutout=cutout, dither=dither)
        self.masked[key] = index
        return index

    def folded_parts(self, tag, nodes_inverse, u_scale, v_scale, shaders):
        """a player's or vehicle's pieces that the low level of detail folds
        to a spike (unfold.py): by address of the low level's part, [(the
        piece's corners, the vertices and the triangles of the medium level's
        piece)]. A model of FOLDED_INTAKES must have one, its air intake; if it
        does not, a line says so and the model stays as it is"""
        if tag.index not in self.units:
            return {}
        mf, rf, pf, gf, qf = (self.f(s) for s in ("Model", "ModelRegion", "ModelRegionPermutation", "ModelGeometry",
                                                  "ModelGeometryPart"))
        gc, gp = self.block(tag.address + mf["geometries"])
        rc, rp = self.block(tag.address + mf["regions"])

        def parts(gi):
            """a geometry's parts' addresses by shader"""
            count, first = self.block(gp + gi * self.defs.size("ModelGeometry") + gf["parts"])
            addresses = [first + p * self.defs.size("ModelGeometryPart") for p in range(max(count, 0))]
            return {struct.unpack("<h", self.map.read(a + qf["shader index"], 2))[0]: a for a in addresses}

        levels = set()
        for r in range(max(rc, 0)):
            pc, pp = self.block(rp + r * self.defs.size("ModelRegion") + rf["permutations"])
            for p in range(max(pc, 0)):
                raw = self.map.read(pp + p * self.defs.size("ModelRegionPermutation"),
                                    self.defs.size("ModelRegionPermutation"))
                taken = next((g for g in (struct.unpack_from("<h", raw, pf[lod])[0] for lod in
                                          self.lod_preferences.get(tag.index, LOD_PREFERENCE)) if 0 <= g < gc), -1)
                medium = struct.unpack_from("<h", raw, pf["medium"])[0]
                if 0 <= medium < gc and medium != taken:
                    levels.add((taken, medium))
        setup = nodes_inverse, u_scale, v_scale, shaders
        found = {}
        for taken, medium in sorted(levels):
            finer = parts(medium)
            for shader, address in parts(taken).items():
                if shader not in finer or address in found:
                    continue
                vertices, triangles = self.part_mesh(address, *setup)[:2]
                finer_vertices, finer_triangles = self.part_mesh(finer[shader], *setup)[:2]
                for corners, members, piece in folded_pieces(vertices, triangles, finer_vertices, finer_triangles):
                    if len(piece) - len(members) > UNFOLDED_MOST:
                        continue
                    used = sorted({i for t in piece for i in t})
                    place = {i: k for k, i in enumerate(used)}
                    found.setdefault(address, []).append(
                        (corners, [finer_vertices[i] for i in used], [tuple(place[i] for i in t) for t in piece]))
        if tag.name.lower() in FOLDED_INTAKES and sum(len(pieces) for pieces in found.values()) != 1:
            print(f"WARNING {self.map.name}: {tag.name}: not the one folded air intake expected (unfold.py), "
                  f"the model stays as it is")
            return {}
        return found

    def part_triangle_count(self, part_address):
        pf = self.f("ModelGeometryPart")
        raw = self.map.read(part_address, self.defs.size("ModelGeometryPart"))
        triangle_count = struct.unpack_from("<I", raw, pf["triangle count"])[0]
        triangle_pointer = struct.unpack_from("<I", raw, pf["triangle offset"])[0]
        if not triangle_pointer:
            return 0
        indices = struct.unpack(f"<{triangle_count + 2}H", self.map.read(triangle_pointer, 2 * (triangle_count + 2)))
        return len(strip_triangles(indices))

    def convert_part(self, part_address, nodes_inverse, u_scale, v_scale, shaders, batches, vertex_data, index_data,
                     keep=1.0, detail=False, hands=False):
        pf = self.f("ModelGeometryPart")
        raw = self.map.read(part_address, self.defs.size("ModelGeometryPart"))
        shader_index = struct.unpack_from("<h", raw, pf["shader index"])[0]
        triangle_count = struct.unpack_from("<I", raw, pf["triangle count"])[0]
        triangle_pointer = struct.unpack_from("<I", raw, pf["triangle offset"])[0]
        vertex_count = struct.unpack_from("<I", raw, pf["vertex count"])[0]
        vertex_entry = struct.unpack_from("<I", raw, pf["vertex offset"])[0]
        if not vertex_count or not triangle_pointer or not vertex_entry:
            return
        vertex_pointer = struct.unpack("<I", self.map.read(vertex_entry + 4, 4))[0]
        data = self.map.read(vertex_pointer, vertex_count * 32)
        indices = struct.unpack(f"<{triangle_count + 2}H", self.map.read(triangle_pointer, 2 * (triangle_count + 2)))
        texture, flags, bitmap = shaders[shader_index] if 0 <= shader_index < len(shaders) else (-1, 8, None)
        if texture is None:
            return
        flags |= self.current_flags

        vertices = []
        places = []  # (at rest, in the model)
        for v in range(vertex_count):
            px, py, pz, normal, binormal, tangent, tu, tv, n0, n1, w0 = struct.unpack_from("<3fIIIhhbbH", data, v * 32)
            node = vertex_node(n0, n1, w0, len(nodes_inverse))
            local = tuple(c * self.current_scale for c in transform_point(nodes_inverse[node], (px, py, pz)))
            n = unpack_normal(normal)
            light = max(0.0, n[0] * SKY_LIGHT[0] + n[1] * SKY_LIGHT[1] + n[2] * SKY_LIGHT[2])
            shade = min(1.0, 0.5 + 0.5 * light)
            vertices.append((node, local, (tu / 32767.0 * u_scale, tv / 32767.0 * v_scale), shade, n))
            places.append((px, py, pz))

        # tiny3d winds front faces counter-clockwise
        triangles = [(a, c, b) for a, b, c in strip_triangles(indices)
                     if a < vertex_count and b < vertex_count and c < vertex_count]
        if texture in self.field_textures:
            vertices, triangles = self.cut_field(vertices, places, triangles)
        if keep < 1.0:
            # (the hands keep their budget alone: the bound kept them at
            # ~1,300 triangles)
            deviation = part_size(vertices, triangles) * self.first_person_deviation if detail and not hands else None
            target = max(8, int(len(triangles) * keep))
            simplified = decimate(vertices, triangles, target, cross_nodes=not detail,
                                  max_deviation=deviation)
            if (self.reduce_open_shapes and not hands and len(simplified) > OPEN_EDGE_RETRY * target and
                    len(triangles) >= 64):
                again = decimate(vertices, triangles, target, cross_nodes=not detail,
                                 max_deviation=deviation, open_edges=True, new_vertices=True,
                                 places=places)
                if len(again) < len(simplified):
                    simplified = again
            triangles = simplified
        # (after the simplifier: the rest of the part is as without them)
        for corners, piece_vertices, piece in self.unfolded.get(part_address, ()):
            triangles = [t for t in triangles if corner(vertices[t[0]]) not in corners]
            triangles += [tuple(len(vertices) + i for i in t) for t in piece]
            vertices += piece_vertices

        groups = None
        if detail and texture >= 0 and DETAIL_WINDOWS:
            # (cut out: the windows keep the transparent texels; ui.py's
            # override takes no such argument)
            groups = self.texture_windows(bitmap, vertices, triangles, cutout=True) if flags & MATERIAL_ALPHA_TEST \
                else self.texture_windows(bitmap, vertices, triangles)
        if not groups:
            groups = [(texture, None, triangles)]
        for group_texture, st_of, group_triangles in groups:
            self.build_batches(vertices, group_triangles, group_texture, flags, st_of, batches, vertex_data, index_data)

    def first_person_meshes(self, tag, parts, nodes_inverse, u_scale, v_scale, shaders):
        """a first-person model's parts (part_mesh_and_map) and its nodes'
        names"""
        meshes = [self.part_mesh_and_map(part, nodes_inverse, u_scale, v_scale, shaders) for part in parts]
        nf = self.f("ModelNode")
        nsize = self.defs.size("ModelNode")
        count, pointer = self.block(tag.address + self.f("Model")["nodes"])
        return [m for m in meshes if m[1] and m[2] is not None], \
            [self.map.read(pointer + i * nsize + nf["name"], 32).split(b"\0")[0] for i in range(count)]

    def first_person_source(self, tag, setup, drawn):
        """a first-person model's nodes' names and the source triangles of
        its `drawn` geometries (made_triangles' form)"""
        names, source = [], []
        for gi in drawn:
            meshes, names = self.first_person_meshes(tag, self.geometry_parts(tag, gi), *setup)
            source += [([vertices[i][:2] for i in triangle], *seen_as(flags))
                       for vertices, triangles, _, flags, _ in meshes for triangle in triangles]
        return names, source

    def hands_most(self, tag):
        """the triangles the hands keep"""
        most = self.first_person_shape[0]
        return max(most, HANDS_LEAST) if len(self.first_person_graphs[tag.index]) > HANDS_WEAPONS else most

    def trial(self, sprites):
        """a converter like this one to try models with, which leaves this
        one as it is: its textures have only sizes, or `sprites` of their own
        in a temporary folder (their names are of their contents)"""
        trial = copy.copy(self)
        trial.textures = copy.copy(self.textures)
        for maker in (trial, trial.textures):
            for name, value in list(vars(maker).items()):
                if isinstance(value, (dict, list, set)):
                    setattr(maker, name, copy.copy(value))
        # (a display is of the map's model alone: whoever makes it, for both)
        trial.displays = self.displays
        trial.other_caches = tuple(copy.copy(cache) for cache in self.other_caches)
        trial.textures.textures = [copy.copy(texture) for texture in self.textures.textures]
        trial.textures.trial = not sprites
        if sprites:
            trial.folder = tempfile.TemporaryDirectory()
            trial.textures.out_dir = Path(trial.folder.name)
        return trial

    def first_person_choices(self, models):
        """by a Custom Edition map's first-person model, the triangles for
        convert_first_person to leave it, so that no view is worse than of
        models made part by part (first_person.no_worse); 0 to make it so.
        First the weapons, each by itself; then the hands, with each weapon
        as it is made, against both part by part: what one leaves open the
        other can hide. Where the hands stay part by part, a weapon that has
        more open with those goes back too, and the hands are tried again"""
        with contextlib.redirect_stdout(io.StringIO()):
            tried = {tag.index: TriedModel(self, tag) for tag in models if tag.index in self.first_person_graphs}
            weapons = {index: model for index, model in tried.items() if index not in self.hands}
            for model in weapons.values():
                model.views = self.first_person_views(model, {})
                most = max(self.first_person_budget, model.make(0).largest)
                model.choose(most)
                model.close_gaps(lambda: model.choose(most))
            back = True
            while back:
                back = set()
                for hands in (model for index, model in tried.items() if index in self.hands):
                    hands.views = self.first_person_views(hands, weapons)
                    hands.choose(self.hands_most(hands.tag))
                    if hands.most == 0:
                        back |= hands.worse_weapons()
                for index in back:
                    weapons[index].most = 0
        return self.first_person_tried(tried.values())

    def first_person_tried(self, tried):
        """the triangles chosen of TriedModels, by tag index; what they hold,
        held here too"""
        for model in tried:
            self.held[model.tag.index] = model.converter.held.get(model.tag.index, ())
        return {model.tag.index: model.most for model in tried}

    def first_person_checked(self, models):
        """first_person_choices for Halo's own maps, whose models are worse in
        two ways only. A weapon with a larger gap than part by part
        (TriedModel.larger_gaps) is made with what closes it held, or part by
        part. And in the sets with smaller first-person textures (convert.py
        SMALL_FIRST_PERSON_TEXTURE_MAPS: Infinity's for 3-4 players), where a
        weapon could find no room, a model that needs more memory is made part
        by part: the skull there would need 558 bytes more at LOW"""
        small = self.first_person_texture_scale != 1.0

        def again():
            made, before = model.make(None), model.make(0)
            model.most = None if first_person.fits(made.size, made.batches, before[1:3]) else 0

        with contextlib.redirect_stdout(io.StringIO()):
            tried = [TriedModel(self, tag) for tag in models if tag.index in self.first_person_graphs and
                     (small or tag.index not in self.hands)]
            for model in tried:
                if small and model.make(None).size > model.make(0).size:
                    model.most = 0
                elif model.tag.index not in self.hands:
                    model.close_gaps(again)
        return self.first_person_tried(tried)

    def first_person_views(self, model, weapons):
        """what is seen of a first-person model (a TriedModel) in its
        weapons' animations: a View for each. The hands': with each of the
        `weapons` (TriedModels by tag index), as it is to be made"""
        views = []
        for graph in self.first_person_graphs[model.tag.index]:
            poses = first_person.outline_poses(self.map, self.defs, graph)
            whole = self.source_outlines(graph, poses, model.names, model.source)
            if whole is None:
                continue
            held = [(index, weapon, self.source_outlines(graph, poses, weapon.names, weapon.source))
                    for index, weapon in weapons.items() if graph in self.first_person_graphs[index]]
            found = [View(poses, first_person.together(whole, seen), index,
                          first_person.outlines(poses, weapon.names, weapon.make(0).triangles),
                          first_person.outlines(poses, weapon.names, weapon.make(weapon.most).triangles))
                     for index, weapon, seen in held if seen is not None]
            views += found or [View(poses, whole)]
        return views

    def source_outlines(self, graph, poses, names, source, k=first_person.OUTLINE_RESOLUTION):
        """first_person.outlines of a source model, once for all the sets"""
        known = SOURCE_OUTLINES.setdefault(self.map, {})
        key = graph.index, tuple(names), repr(source), k
        if key not in known:
            known[key] = first_person.outlines(poses, names, source, k)
        return known[key]

    def simplified_first_person(self, tag, parts, nodes_inverse, u_scale, v_scale, shaders, most):
        """(a first-person model's geometry's parts, whether each goes into
        texture windows, and their vertices and triangles simplified whole by
        what its weapons' animations show of it (first_person.py), to `most`
        triangles if given; None where the map has no animations of it)"""
        meshes, names = self.first_person_meshes(tag, parts, nodes_inverse, u_scale, v_scale, shaders)
        cut = [DETAIL_WINDOWS and texture >= 0 and not repeats(vertices, triangles)
               for vertices, triangles, texture, _, _ in meshes]
        spans = [self.window_spans(m[4]) if windows else None for m, windows in zip(meshes, cut)]
        if most is not None or tag.index in self.hands:
            limits = [most or self.hands_most(tag)] * 2 + [0]
        else:
            limits = list(self.first_person_shape[1:])
            if not any(spans):
                # (no windows to share: its triangles alone are what it costs)
                limits[0] = max(self.first_person_budget * 9 // 8, ONE_TEXTURE_LEAST)
                limits[1] = min(limits[:2])
        # (what is held comes on top: the rest keeps its shape)
        held = self.held.get(tag.index, ())
        limits[0] += len(held)
        coloured = [(self.colour_source(bitmap), [v[2] for v in vertices], triangles)
                    for vertices, triangles, _, _, bitmap in meshes]
        marks = colour_marks([triangle_colours(*part) for part in coloured])
        return meshes, cut, first_person.simplified(
            self.map, self.defs, self.first_person_graphs[tag.index], names, nodes_inverse,
            [(vertices, triangles, span, bool(flags & MATERIAL_TWO_SIDED),
              not flags & (MATERIAL_TRANSPARENT | MATERIAL_ALPHA_TEST), mark)
             for (vertices, triangles, _, flags, _), span, mark in zip(meshes, spans, marks)], *limits,
            held)

    def first_person_shown(self, tag, gi, setup, most):
        """a geometry's triangles as simplified_first_person leaves them,
        texture_windows splits them (PAINTED_ATLAS) and build_batches packs
        their places, in made_triangles' form"""
        meshes, cut, simplified = self.simplified_first_person(tag, self.geometry_parts(tag, gi), *setup, most)
        out = []
        for (vertices, triangles), mesh, windows in zip(simplified or (), meshes, cut):
            plan = self.window_plan(mesh[4]) if windows else None
            if plan is not None and plan[0].name == PAINTED_ATLAS:
                vertices = list(vertices)
                triangles = split_painted_faces(vertices, triangles, self.atlas_size(plan), span=plan[-1] - 2)
            corners = [(v[0], tuple(c / MODEL_SCALE for c in packed_place(v[1]))) for v in vertices]
            out += [([corners[i] for i in triangle], *seen_as(mesh[3])) for triangle in triangles]
        return out

    def convert_first_person(self, tag, parts, nodes_inverse, u_scale, v_scale, shaders, batches, vertex_data,
                             index_data, most=None):
        """a first-person model's geometry (simplified_first_person); False
        where the map has no animations of it to go by"""
        meshes, cut, simplified = self.simplified_first_person(tag, parts, nodes_inverse, u_scale, v_scale, shaders,
                                                               most)
        if simplified is None:
            return False
        # (parts of one texture and one way to draw it: their windows shared)
        merged = []
        for (vertices, triangles), (_, _, texture, flags, bitmap), windows in zip(simplified, meshes, cut):
            same = next((m for m in merged if m[2:] == (texture, flags, bitmap, windows)), None) \
                if not flags & (MATERIAL_TRANSPARENT | DECAL) else None
            if same is None:
                merged.append((list(vertices), list(triangles), texture, flags, bitmap, windows))
            else:
                base = len(same[0])
                same[0].extend(vertices)
                same[1].extend(tuple(i + base for i in t) for t in triangles)
        for vertices, triangles, texture, flags, bitmap, windows in merged:
            if not triangles:
                continue
            groups = None
            if windows:
                groups = self.texture_windows(bitmap, vertices, triangles, cutout=bool(flags & MATERIAL_ALPHA_TEST),
                                              cover=True)
            for group_texture, st_of, group_triangles, corners in groups or [(texture, None, triangles, vertices)]:
                # (the order that makes the fewest batches, then vertices)
                marks = len(batches), len(vertex_data), len(index_data)
                made = []
                for pack in (True, False):
                    self.build_batches(corners, group_triangles, group_texture, flags, st_of, batches, vertex_data,
                                       index_data, pack=pack)
                    made.append((batches[marks[0]:], vertex_data[marks[1]:], index_data[marks[2]:]))
                    del batches[marks[0]:], vertex_data[marks[1]:], index_data[marks[2]:]
                best = min(made, key=lambda m: (len(m[0]), len(m[1])))
                batches.extend(best[0])
                vertex_data += best[1]
                index_data += best[2]
        return True

    def convert_far(self, address, gc, gp, nodes_inverse, u_scale, v_scale, shaders, budget, batches, vertex_data,
                    index_data, keep_glow=False):
        """the model's far version: every region's first permutation at its
        lowest level of detail, one untextured mesh coloured with each part's
        texture's average colour, simplified to a quarter of the budget. Cut
        out (alpha-tested) parts keep their texture, each its share of the
        triangles (a snow pine's needles: untextured, their cards were
        solid green slabs); decals are left out, and glows unless keep_glow
        (a model whose object collides as an energy shield, shield_models:
        kept as the cut-out parts are -- a Covenant shield stand's shield
        was not drawn where its far version was, at 3-4 views from ~3
        units, and stopped shots there all the same)"""
        rf, pf, gf = self.f("ModelRegion"), self.f("ModelRegionPermutation"), self.f("ModelGeometry")
        rsize, psize, gsize = (self.defs.size(s) for s in ("ModelRegion", "ModelRegionPermutation", "ModelGeometry"))
        part_size = self.defs.size("ModelGeometryPart")
        mf = self.f("Model")
        vertices, triangles = [], []
        cut_parts = []
        tree = FAR_CARDS.get(self.current_model) if self.far_cards else None
        rc, rp = self.block(address + mf["regions"])
        for r in range(rc):
            pc, pp = self.block(rp + r * rsize + rf["permutations"])
            if pc <= 0:
                continue
            raw = self.map.read(pp, psize)
            gi = -1
            for lod in ("super low", "low", "medium", "high", "super high"):
                gi = struct.unpack_from("<h", raw, pf[lod])[0]
                if 0 <= gi < gc:
                    break
            if not 0 <= gi < gc:
                continue
            parts_count, parts = self.block(gp + gi * gsize + gf["parts"])
            addresses = [parts + p * part_size for p in range(parts_count)]
            if tree and self.far_tree(tree, addresses, (nodes_inverse, u_scale, v_scale, shaders), batches, vertex_data,
                                      index_data):
                self.far_trees.add(self.current_tag)
                continue
            for part in addresses:
                part_vertices, part_triangles, texture, flags = self.part_mesh(part, nodes_inverse, u_scale, v_scale, shaders)
                if not part_triangles or flags & DECAL or (flags & MATERIAL_GLOW and not keep_glow):
                    continue
                if flags & (MATERIAL_ALPHA_TEST | MATERIAL_GLOW) and texture is not None and texture >= 0:
                    cut_parts.append((part_vertices, part_triangles, texture, flags))
                    continue
                colour = self.textures.textures[texture].colour if texture is not None and texture >= 0 else (0.6, 0.6, 0.6)
                base = len(vertices)
                for v in part_vertices:
                    vertices.append((v[0], v[1], v[2], tuple(min(1.0, c * v[3]) for c in colour), v[4]))
                triangles.extend((a + base, b + base, c + base) for a, b, c in part_triangles)
        total = len(triangles) + sum(len(p[1]) for p in cut_parts)
        if not total:
            return
        target = max(FAR_MINIMUM, int(budget * FAR_SHARE))
        for part_vertices, part_triangles, texture, flags in cut_parts:
            share = max(8, target * len(part_triangles) // total)
            if len(part_triangles) > share:
                part_triangles = decimate(part_vertices, part_triangles, share, cross_nodes=True)
            self.build_batches(part_vertices, part_triangles, texture, flags | self.current_flags, None, batches,
                               vertex_data, index_data)
        if not triangles:
            return
        share = max(8, target * len(triangles) // total)
        if len(triangles) > share:
            triangles = decimate(vertices, triangles, share, cross_nodes=True)
        self.build_batches(vertices, triangles, -1, MATERIAL_UNTEXTURED, lambda uv: (0.0, 0.0), batches, vertex_data,
                           index_data)

    def far_tree(self, tree, addresses, setup, batches, vertex_data, index_data):
        """a tree's far version from some of its own cards (far_cards.py); 0 if
        it is not the tree that they were picked from"""
        count, trunk, picks = tree
        made = []
        for address in addresses:
            vertices, triangles, texture, flags = self.part_mesh(address, *setup)
            points = self.part_points(address)
            if flags & MATERIAL_ALPHA_TEST:
                if len(set(cards(points, triangles))) != count:
                    return 0
                larger, faces = [], []
                for own, places in kept(points, triangles, picks):
                    number = {v: len(larger) + i for i, v in enumerate(places)}
                    larger += [(vertices[v][0], transform_point(setup[0][vertices[v][0]], p), *vertices[v][2:])
                               for v, p in places.items()]
                    faces += [tuple(number[v] for v in t) for t in own]
                vertices, triangles = larger, faces
            else:
                # (all of it one piece, whatever node bends it)
                triangles = decimate([(0, p, *v[2:]) for v, p in zip(vertices, points)], triangles, trunk, cross_nodes=True)
            made.append((vertices, triangles, texture, flags))
        if not any(flags & MATERIAL_ALPHA_TEST for _, _, _, flags in made):
            return 0
        for vertices, triangles, texture, flags in made:
            self.build_batches(vertices, triangles, texture, flags | self.current_flags, None, batches, vertex_data, index_data)
        return 1

    def part_points(self, part_address):
        """where a part's vertices are in the model at rest"""
        pf = self.f("ModelGeometryPart")
        raw = self.map.read(part_address, self.defs.size("ModelGeometryPart"))
        count, entry = (struct.unpack_from("<I", raw, pf[name])[0] for name in ("vertex count", "vertex offset"))
        data = self.map.read(struct.unpack("<I", self.map.read(entry + 4, 4))[0], count * 32)
        return [struct.unpack_from("<3f", data, v * 32) for v in range(count)]

    def part_mesh(self, part_address, nodes_inverse, u_scale, v_scale, shaders):
        """a part's vertices (node, position in node space, uv, shade,
        normal) and triangles (tiny3d's winding), its texture and flags"""
        return self.part_mesh_and_map(part_address, nodes_inverse, u_scale, v_scale, shaders)[:4]

    def part_mesh_and_map(self, part_address, nodes_inverse, u_scale, v_scale, shaders):
        """part_mesh, and the part's base map"""
        pf = self.f("ModelGeometryPart")
        raw = self.map.read(part_address, self.defs.size("ModelGeometryPart"))
        shader_index = struct.unpack_from("<h", raw, pf["shader index"])[0]
        triangle_count = struct.unpack_from("<I", raw, pf["triangle count"])[0]
        triangle_pointer = struct.unpack_from("<I", raw, pf["triangle offset"])[0]
        vertex_count = struct.unpack_from("<I", raw, pf["vertex count"])[0]
        vertex_entry = struct.unpack_from("<I", raw, pf["vertex offset"])[0]
        texture, flags, bitmap = shaders[shader_index] if 0 <= shader_index < len(shaders) else (-1, 8, None)
        if texture is None or not vertex_count or not triangle_pointer or not vertex_entry:
            return [], [], texture, flags, bitmap
        vertex_pointer = struct.unpack("<I", self.map.read(vertex_entry + 4, 4))[0]
        data = self.map.read(vertex_pointer, vertex_count * 32)
        indices = struct.unpack(f"<{triangle_count + 2}H", self.map.read(triangle_pointer, 2 * (triangle_count + 2)))
        vertices = []
        for v in range(vertex_count):
            px, py, pz, normal, binormal, tangent, tu, tv, n0, n1, w0 = struct.unpack_from("<3fIIIhhbbH", data, v * 32)
            node = vertex_node(n0, n1, w0, len(nodes_inverse))
            n = unpack_normal(normal)
            light = max(0.0, n[0] * SKY_LIGHT[0] + n[1] * SKY_LIGHT[1] + n[2] * SKY_LIGHT[2])
            vertices.append((node, transform_point(nodes_inverse[node], (px, py, pz)),
                             (tu / 32767.0 * u_scale, tv / 32767.0 * v_scale), min(1.0, 0.5 + 0.5 * light), n))
        triangles = [(a, c, b) for a, b, c in strip_triangles(indices)
                     if a < vertex_count and b < vertex_count and c < vertex_count]
        return vertices, triangles, texture, flags, bitmap

    def colour_source(self, bitmap):
        """what triangle_colours looks at: a base map's (width, height, its
        texels' RGB, the change colour's mask or None); None for a map that
        cannot be read, () for what glows without one"""
        tag = self.map.tag(bitmap[0]) if bitmap is not None else None
        images = bitmap_images(self.map, tag, self.defs) if tag is not None else []
        if not images:
            return ()
        try:
            image = decode(self.map, images[0], 128).convert("RGB")
        except ValueError:
            return None
        mask = self.change_mask(bitmap[1], image.size, bitmap[2] if len(bitmap) > 2 else "B") \
            if bitmap[1] is not None else None
        return *image.size, image.tobytes(), mask.tobytes() if mask else None

    def window_plan(self, bitmap):
        """how a first-person part's atlas is cut into windows: (its bitmap
        tag, image, multipurpose map, that one's channel, the picker's
        choice, grey, the atlas's size, the windows' shapes, a window's side),
        or None to keep the atlas whole"""
        if bitmap is None:
            return None
        bitmap, multipurpose, *channels = bitmap
        channel = channels[0] if channels else "B"
        tag = self.map.tag(bitmap)
        if tag is None:
            return None
        images = bitmap_images(self.map, tag, self.defs)
        if not images or max(images[0].width, images[0].height) <= WINDOW:
            return None
        # (the texture picker's grey for this atlas: twice the texels in
        # windows of 128x64 (4 KB of I4), or the same in windows of 64x64)
        choice = self.object_choice(bitmap, first_person=True)
        # (a first-person atlas with a change colour has the player's: it
        # keeps its 16 colours, the palette's upper half the player's, as
        # the user asked -- the grey hands lost the team colour)
        grey = choice is not None and choice[0].startswith("grey") and multipurpose is None
        wide = grey and choice[0].startswith("grey-128x64")
        # Preserve the PC Flamethrower's painted dragon face. Only this gun's
        # first-person body gets a 256px source atlas; each RDP window still
        # fits the existing 64px / CI4 TMEM limit. Other weapons keep budgets.
        atlas_limit = (128 if self.detail_atlas <= 64 else 256) if tag.name == "weapons\\flamethrower\\bitmaps\\flamethrower" else self.detail_atlas
        if wide:
            atlas_limit = 2 * self.detail_atlas
        # (smaller, first_person_texture_scale: the atlas and its windows)
        atlas_limit = int(atlas_limit * self.first_person_texture_scale)
        window = int(WINDOW * self.first_person_texture_scale)
        shapes = ((2 * window, window), (window, 2 * window)) if wide else ((window, window),)
        return tag, images[0], multipurpose, channel, choice, grey, atlas_limit, shapes, window

    def window_spans(self, bitmap):
        """the extents in the atlas (shares of its sides) a triangle may have
        to fit one of its windows, and, of an atlas that is just two windows,
        a window's: ([(u, v), ...], (u, v) or None); or None"""
        plan = self.window_plan(bitmap)
        if plan is None:
            return None
        image, atlas_limit, shapes = plan[1], plan[6], plan[7]
        scale = min(1.0, atlas_limit / max(image.width, image.height))
        aw, ah = max(1, int(image.width * scale)), max(1, int(image.height * scale))
        # (cut in two, an atlas is two textures and what lies across the cut
        # a third: the simplifier adds no triangle to that)
        cell = next(((w / aw, h / ah) for w, h in shapes if aw % w == ah % h == 0 and aw * ah == 2 * w * h), None)
        return [((w - 2) / aw, (h - 2) / ah) for w, h in shapes], cell

    def atlas_size(self, plan):
        """the size texture_windows gives a window_plan's atlas"""
        _, image, _, _, _, _, limit, _, _ = plan
        atlas = decode(self.map, image, limit)
        scale = min(1.0, limit / max(atlas.size))
        return tuple(max(1, int(side * scale)) for side in atlas.size)

    def texture_windows(self, bitmap, vertices, triangles, cutout=False, cover=False):
        """a first-person part's triangles grouped by window of its atlas:
        [(texture, uv -> texels, triangles)], or None to keep the atlas
        whole (cutout: alpha-tested, the windows' transparent texels kept;
        cover: atlas_windows')"""
        plan = self.window_plan(bitmap)
        if plan is None:
            return None
        tag, image, multipurpose, channel, choice, grey, atlas_limit, shapes, window = plan
        light = bitmap[3] if len(bitmap) > 3 else None
        bitmap = bitmap[0]
        if choice is not None and choice[0].startswith("grey") and not grey:
            print(f"{self.map.name}: {tag.name} (first person): {choice[0]} chosen, kept in 16 colours "
                  f"for the player's colour")
        try:
            atlas = decode(self.map, image, atlas_limit)
        except ValueError:
            return None
        scale = min(1.0, atlas_limit / max(atlas.size))
        aw, ah = max(1, int(atlas.width * scale)), max(1, int(atlas.height * scale))
        atlas = atlas.resize((aw, ah), Image.LANCZOS)
        mask = self.change_mask(multipurpose, (aw, ah), channel) if multipurpose is not None else None
        grey_atlas = None
        if grey:
            whole = self.grey_texture(bitmap, cutout, None, choice)
            if whole is None:
                return None
            # (one stretch over the whole atlas, so the windows match)
            lum = atlas.convert("L")
            top = max(lum.getdata()) or 1
            levels = 7 if cutout else 15
            lum = lum.point(lambda v: int(round(round(v / top * levels) * 255 / levels)))
            alpha = atlas.getchannel("A").point(lambda v: 255 if v >= 128 else 0) if cutout else None
            tint = (choice[1] or self.textures.grey_tint(bitmap)) if choice[0].endswith("-tint") else (1.0, 1.0, 1.0)
            grey_atlas = (lum, alpha, tuple(top / 255.0 * t for t in tint), shapes)
            lit = self.lit_grey(atlas, light, vertices, triangles) if light and not cutout else None
            if lit is not None:
                grey_atlas = (lit[0], None, lit[1], shapes)
                # (as bright on the side away from the sky)
                for i in {i for tri in triangles for i in tri}:
                    vertices[i] = (*vertices[i][:3], 1.0, *vertices[i][4:])
        elif multipurpose is not None:
            whole = self.masked_texture(bitmap, multipurpose, cutout, channel)
        elif cutout:
            whole = self.textures.cutout_texture(bitmap)[0]
        else:
            whole = self.textures.texture(bitmap)
        if tag.name == PAINTED_ATLAS:
            triangles = split_painted_faces(vertices, triangles, (aw, ah), span=window - 2)
        return self.atlas_windows(atlas, mask, whole, tag.name, vertices, triangles, cutout, grey_atlas, window, cover)

    def atlas_windows(self, atlas, mask, whole, name, vertices, triangles, cutout=False, grey=None, window=WINDOW,
                      cover=False):
        """texture_windows' grouping over an image already at its size: the
        triangles that fit a window's span (window texels a side) get that
        window, the rest the whole texture. grey: (the atlas's greys, its
        cut-out alpha or None, the vertices' multiplier, the windows' shapes)
        for grey windows; cover: packed_windows' groups"""
        aw, ah = atlas.size
        shapes = grey[3] if grey else ((window, window),)
        if cover and any(aw <= w and ah <= h for w, h in shapes):
            # (the whole atlas is a window)
            texture = self.grey_window(grey[0], grey[1], f"{name} window", grey[2]) if grey else \
                self.textures.write_texture(atlas, f"{name} window", mask=mask, cutout=cutout)
            return [(texture, None, triangles, vertices)]

        def fits(w, h):
            return any(w <= a - 2 and h <= b - 2 for a, b in shapes)

        def extent(tri):
            us = [vertices[i][2][0] * aw for i in tri]
            vs = [vertices[i][2][1] * ah for i in tri]
            return min(us), min(vs), max(us), max(vs)

        # windows filled first-fit, the triangles taken in Z order of their
        # centres in the atlas
        def z_order(tri):
            x0, y0, x1, y1 = extent(tri)
            x, y = int(max(0, min(aw - 1, (x0 + x1) / 2))), int(max(0, min(ah - 1, (y0 + y1) / 2)))
            key = 0
            for bit in range(10):
                key |= ((x >> bit) & 1) << (2 * bit) | ((y >> bit) & 1) << (2 * bit + 1)
            return key

        windows = []  # [x0, y0, x1, y1, triangles]
        coarse = []
        for tri in sorted(triangles, key=z_order):
            x0, y0, x1, y1 = extent(tri)
            if not fits(x1 - x0, y1 - y0) or not cover and (x0 < 0 or y0 < 0 or x1 > aw or y1 > ah):
                coarse.append(tri)
                continue
            if cover:
                windows.append([x0, y0, x1, y1, [tri]])
                continue
            for w in windows:
                nx0, ny0, nx1, ny1 = min(w[0], x0), min(w[1], y0), max(w[2], x1), max(w[3], y1)
                if fits(nx1 - nx0, ny1 - ny0):
                    w[0:4] = [nx0, ny0, nx1, ny1]
                    w[4].append(tri)
                    break
            else:
                windows.append([x0, y0, x1, y1, [tri]])

        if cover:
            return self.packed_windows(atlas, mask, whole, name, vertices, windows, coarse, cutout, grey, shapes)

        groups = []
        for x0, y0, x1, y1, tris in windows:
            # a power-of-two window around the triangles, a texel of margin,
            # inside the atlas where it can be
            ww = 1 << max(2, math.ceil(math.log2(max(1.0, x1 - x0 + 2))))
            wh = 1 << max(2, math.ceil(math.log2(max(1.0, y1 - y0 + 2))))
            ox = int(max(0, min(math.floor(x0) - 1, aw - ww)))
            oy = int(max(0, min(math.floor(y0) - 1, ah - wh)))
            box = (ox, oy, ox + ww, oy + wh)
            if grey:
                texture = self.grey_window(grey[0].crop(box), grey[1].crop(box) if grey[1] else None,
                                           f"{name} window", grey[2])
            else:
                texture = self.textures.write_texture(atlas.crop(box), f"{name} window",
                                                      mask=mask.crop(box) if mask else None, cutout=cutout)
            groups.append((texture, lambda uv, ox=ox, oy=oy: (uv[0] * aw - ox, uv[1] * ah - oy), tris))
        if coarse:
            groups.append((whole, None, coarse))
        return groups

    def packed_windows(self, atlas, mask, whole, name, vertices, windows, coarse, cutout, grey, shapes):
        """atlas_windows' groups with the pieces of the atlas that triangles
        use packed into few textures (first_person.py), their texels as they
        are"""
        aw, ah = atlas.size

        def piece(image, box):
            """a box of the image, which repeats"""
            x0, y0, x1, y1 = box
            out = Image.new(image.mode, (x1 - x0, y1 - y0))
            for x in range(x0 // aw * aw, x1, aw):
                for y in range(y0 // ah * ah, y1, ah):
                    out.paste(image, (x - x0, y - y0))
            return out

        groups = []
        for width, height, pieces in first_person.packed([w[:4] for w in windows], [w[4][0] for w in windows], shapes):
            def packed(image):
                left, top = pieces[0][1][:2]
                out = Image.new(image.mode, (width, height), image.getpixel((left % aw, top % ah)))
                for _, box, at in pieces:
                    out.paste(piece(image, box), at)
                return out

            # (the corners with their texels in this texture)
            corners, tris, index = [], [], {}
            for members, box, at in pieces:
                for i in members:
                    tri = []
                    for v in windows[i][4][0]:
                        if (v, at) not in index:
                            index[v, at] = len(corners)
                            node, place, uv, shade, normal = vertices[v]
                            # (a piece without its margin: no texel past its
                            # side, where the texture's other pieces are)
                            texel = [min(max(uv[k] * size - box[k], 0.5), box[k + 2] - box[k] - 1.0) + at[k]
                                     for k, size in enumerate((aw, ah))]
                            corners.append((node, place, tuple(texel), shade, normal))
                        tri.append(index[v, at])
                    tris.append(tuple(tri))
            if grey:
                texture = self.grey_window(packed(grey[0]), packed(grey[1]) if grey[1] else None, f"{name} window", grey[2])
            else:
                texture = self.textures.write_texture(packed(atlas), f"{name} window", mask=packed(mask) if mask else None,
                                                      cutout=cutout, used=first_person.texels_used(
                                                          [[corners[i][2] for i in tri] for tri in tris], width, height))
            groups.append((texture, lambda uv: uv, tris, corners))
        if coarse:
            groups.append((whole, None, coarse, vertices))
        return groups

    def build_batches(self, vertices, triangles, texture, flags, st_of, batches, vertex_data, index_data, pack=False):
        """batches of triangles while the per-node groups (padded to pairs)
        fit the vertex cache; st_of maps a texture coordinate to texels of
        the batch's texture (None: the texture's texels from the batch's
        lowest whole coordinate); pack: each batch filled with the triangles
        that add the fewest vertices to it"""
        # triangles of the same nodes together: fewer segments per batch
        triangles = sorted(triangles, key=lambda t: tuple(sorted({vertices[i][0] for i in t})))
        tw, th = (self.textures.textures[texture].width, self.textures.textures[texture].height) if texture >= 0 else (32, 32)
        # (a grey texture's vertices: times its stretch undone and its tint;
        # no palette for a player's colour)
        colour = self.texture_colour.get(texture)
        if colour is not None:
            flags &= ~MATERIAL_CHANGE_COLOR
        # (a tinted glow's vertices: its colour alone, unlit)
        if texture in self.tinted_glows:
            vertices = [v[:3] + (1.0,) + v[4:] for v in vertices]
        # (a moving shield's: the mean of its noise, level.py moving_shield)
        if texture in self.textures.shield_mean:
            vertices = [v[:3] + (self.textures.shield_mean[texture],) + v[4:] for v in vertices]
        # a part whose texture coordinates span more than s10.5 holds (Blood
        # Gulch's trees: bark repeated ~100 times, 8,000 texels): its batches
        # each within MODEL_UV_EXTENT, the triangles in order of their
        # coordinates within a group of nodes
        wide = False
        if st_of is None and triangles and texture >= 0:
            us = [vertices[i][2][0] for t in triangles for i in t]
            vs = [vertices[i][2][1] for t in triangles for i in t]
            wide = (max(us) - min(us)) * tw > MODEL_UV_EXTENT or (max(vs) - min(vs)) * th > MODEL_UV_EXTENT
        if wide:
            triangles = sorted(triangles, key=lambda t: (tuple(sorted({vertices[i][0] for i in t})),
                                                         min(vertices[i][2][0] for i in t), min(vertices[i][2][1] for i in t)))
        while triangles:
            if pack and not wide:
                triangles = first_person.batch_order([v[0] for v in vertices], triangles, MAXIMUM_CACHE)
            groups = {}
            taken = []
            rest = []
            full = False
            box = None
            for tri in triangles:
                if full:
                    rest.append(tri)
                    continue
                if wide:
                    tu = [vertices[i][2][0] for i in tri]
                    tv = [vertices[i][2][1] for i in tri]
                    grown = (min(tu), min(tv), max(tu), max(tv)) if box is None else \
                        (min(box[0], *tu), min(box[1], *tv), max(box[2], *tu), max(box[3], *tv))
                    if taken and ((grown[2] - grown[0]) * tw > MODEL_UV_EXTENT or
                                  (grown[3] - grown[1]) * th > MODEL_UV_EXTENT):
                        rest.append(tri)
                        continue
                trial = {k: set(v) for k, v in groups.items()}
                for i in tri:
                    trial.setdefault(vertices[i][0], set()).add(i)
                slots = sum((len(s) + 1) // 2 * 2 for s in trial.values())
                if slots > MAXIMUM_CACHE and taken:
                    rest.append(tri)
                    full = True
                    continue
                groups = trial
                taken.append(tri)
                if wide:
                    box = grown
            triangles = rest
            batch_st = st_of
            if batch_st is None:
                # (centred on 0, whole repeats off: from the lowest whole
                # coordinate, Blood Gulch's trees passed s10.5's 1024 texels)
                us = [vertices[i][2][0] for t in taken for i in t]
                vs = [vertices[i][2][1] for t in taken for i in t]
                u0 = round((min(us) + max(us)) / 2)
                v0 = round((min(vs) + max(vs)) / 2)
                batch_st = lambda uv, u0=u0, v0=v0: ((uv[0] - u0) * tw, (uv[1] - v0) * th)
            slot_of = {}
            segments = []
            slot = 0
            for node in sorted(groups):
                members = sorted(groups[node])
                if len(members) % 2:
                    members.append(members[-1])
                pair_offset = len(vertex_data) // 32
                for i, a in enumerate(members):
                    slot_of.setdefault(a, slot + i)
                for a, b in zip(members[0::2], members[1::2]):
                    vertex_data += self.pack_pair(self.stored(vertices[a]), self.stored(vertices[b]), batch_st, colour)
                segments.append((node, slot, len(members), pair_offset))
                slot += len(members)
            index_offset = len(index_data)
            for tri in taken:
                index_data += bytes(slot_of[i] for i in tri)
            batches.append((texture, flags & ~DECAL, segments, len(taken), index_offset))

    def coordinate_range(self, geometries, geometry_count, nodes_inverse):
        """the least and the greatest coordinate (node space) of a model's vertices"""
        gf, pf = self.f("ModelGeometry"), self.f("ModelGeometryPart")
        gsize, psize = self.defs.size("ModelGeometry"), self.defs.size("ModelGeometryPart")
        least = greatest = 0.0
        for gi in range(max(geometry_count, 0)):
            count, parts = self.block(geometries + gi * gsize + gf["parts"])
            for p in range(max(count, 0)):
                raw = self.map.read(parts + p * psize, psize)
                vertex_count = struct.unpack_from("<I", raw, pf["vertex count"])[0]
                entry = struct.unpack_from("<I", raw, pf["vertex offset"])[0]
                if not vertex_count or not entry:
                    continue
                data = self.map.read(struct.unpack("<I", self.map.read(entry + 4, 4))[0], vertex_count * 32)
                for v in range(vertex_count):
                    place = struct.unpack_from("<3f", data, v * 32)
                    n0, n1, w0 = struct.unpack_from("<bbH", data, v * 32 + 28)
                    node = vertex_node(n0, n1, w0, len(nodes_inverse))
                    local = transform_point(nodes_inverse[node], place)
                    least, greatest = min(least, *local), max(greatest, *local)
        return least, greatest

    def stored(self, vertex):
        """a vertex, its place at the scale its model is stored at"""
        if self.storage_scale == 1.0:
            return vertex
        return (vertex[0], tuple(c * self.storage_scale for c in vertex[1]), *vertex[2:])

    @staticmethod
    def pack_pair(a, b, st_of, colour=None):
        """two vertices (tiny3d's packed pair); colour: what their light is
        multiplied by (a grey texture's: texture_colour)"""
        def pos(v):
            return packed_place(v[1])

        def st(v):
            s_, t_ = st_of(v[2])
            return [max(-32768, min(32767, int(round(s_ * 32)))), max(-32768, min(32767, int(round(t_ * 32))))]

        def rgba(v):
            if colour is not None:
                # (past white the channels scaled down together: level.py
                # fit_shade)
                light = v[3] if isinstance(v[3], tuple) else (v[3],) * 3
                r, g, b = fit_shade([max(0.0, c * k) * 255 for c, k in zip(light, colour)], 255)
                return (r << 24) | (g << 16) | (b << 8) | 255
            if isinstance(v[3], tuple):
                r, g, b = (int(round(min(1.0, c) * 255)) for c in v[3])
                return (r << 24) | (g << 16) | (b << 8) | 255
            c = int(round(v[3] * 255))
            return (c << 24) | (c << 16) | (c << 8) | 255
        return struct.pack(">3hH3hHII2h2h", *pos(a), pack_normal(a[4]), *pos(b), pack_normal(b[4]),
                           rgba(a), rgba(b), *st(a), *st(b))

    def geometry_shaders(self, gp, gf, gsize, gi, shaders):
        """geometry gi's parts' shaders: (those drawn as an energy shield
        (MATERIAL_SHIELD), the others), sets of shader indices"""
        pf = self.f("ModelGeometryPart")
        part_size = self.defs.size("ModelGeometryPart")
        pc, pp = self.block(gp + gi * gsize + gf["parts"])
        shield, other = set(), set()
        for p in range(max(pc, 0)):
            s = struct.unpack_from("<h", self.map.read(pp + p * part_size, part_size), pf["shader index"])[0]
            (shield if 0 <= s < len(shaders) and shaders[s][1] & MATERIAL_SHIELD else other).add(s)
        return shield, other

    def shield_off_permutation(self, raw, pf, gc, gp, gf, gsize, shaders, source, address, mf):
        """whether a permutation (its record raw) is drawn without its
        energy-shield batches (PERMUTATION_NO_SHIELD): Halo draws the model at
        super high detail at every size (every cutoff 0: render_model keeps
        the last level), and the permutation's super-high geometry is the
        geometry taken here (source) without its shield parts -- by their
        shaders (the powerups' overshield, whose super-high geometry has
        another shader, is not)"""
        if source < 0:
            return False
        shield, other = self.geometry_shaders(gp, gf, gsize, source, shaders)
        if not shield:
            return False
        cutoffs = [struct.unpack("<f", self.map.read(address + mf[name + " detail cutoff"], 4))[0]
                   for name in ("super high", "high", "medium", "low", "super low")]
        if any(c > 0.0 for c in cutoffs):
            return False
        top = struct.unpack_from("<h", raw, pf["super high"])[0]
        return 0 <= top < gc and self.geometry_shaders(gp, gf, gsize, top, shaders) == (set(), other)

    def first_person_setup(self, tag):
        """readies a trial converter for a first-person model as write does:
        (its nodes' inverse matrices, the texture coordinates' u and v
        scales, its shaders' textures)"""
        self.use_small_textures(True)
        self.current_scale = self.position_scales.get(tag.index, 1.0)
        self.current_flags = self.extra_flags.get(tag.index, 0)
        return (*self.mesh_setup(tag), self.model_shaders(tag))

    def model_shaders(self, tag):
        """a model's shaders' textures (shader_texture), those of a weapon's
        display left out: drawn by themselves (displays.py)"""
        drawn = displays.left_out(self, tag)
        mf = self.f("Model")
        count, pointer = self.block(tag.address + mf["shaders"])
        parts, geometries = self.block(tag.address + mf["geometries"])
        v_scale = struct.unpack("<2f", self.map.read(tag.address + mf["base map u scale"], 8))[1] or 1.0
        return [(None, 0, None) if i in drawn else
                self.shader_texture(struct.unpack("<I", self.map.read(pointer + i * 32 + 12, 4))[0],
                                    lambda i=i: self.shader_v_floor(geometries, parts, i, v_scale))
                for i in range(count)]

    def mesh_setup(self, tag):
        """what a model's vertices are read with: its nodes' inverse
        matrices, the texture coordinates' u and v scales"""
        mf, nf = self.f("Model"), self.f("ModelNode")
        count, pointer = self.block(tag.address + mf["nodes"])
        nodes_inverse = []
        for i in range(count):
            raw = self.map.read(pointer + i * self.defs.size("ModelNode"), self.defs.size("ModelNode"))
            nodes_inverse.append(matrix4x3(struct.unpack_from("<f", raw, nf["scale"]) +
                                           struct.unpack_from("<9f", raw, nf["rotation"]) +
                                           struct.unpack_from("<3f", raw, nf["translation"])))
        u_scale, v_scale = struct.unpack("<2f", self.map.read(tag.address + mf["base map u scale"], 8))
        return nodes_inverse, u_scale or 1.0, v_scale or 1.0

    def geometry_parts(self, tag, gi):
        """the addresses of a model's geometry's parts"""
        _, pointer = self.block(tag.address + self.f("Model")["geometries"])
        count, pointer = self.block(pointer + gi * self.defs.size("ModelGeometry") + self.f("ModelGeometry")["parts"])
        return [pointer + p * self.defs.size("ModelGeometryPart") for p in range(count)]

    def geometry_sources(self, tag):
        """by region of a model, the geometry of each of its permutations
        (-1: none)"""
        mf, rf, pf = self.f("Model"), self.f("ModelRegion"), self.f("ModelRegionPermutation")
        rsize, psize = self.defs.size("ModelRegion"), self.defs.size("ModelRegionPermutation")
        gc, _ = self.block(tag.address + mf["geometries"])
        rc, rp = self.block(tag.address + mf["regions"])
        sources = []
        for r in range(rc):
            pc, pp = self.block(rp + r * rsize + rf["permutations"])
            sources.append([])
            for p in range(max(pc, 0)):
                raw = self.map.read(pp + p * psize, psize)
                choices = (struct.unpack_from("<h", raw, pf[lod])[0]
                           for lod in self.lod_preferences.get(tag.index, LOD_PREFERENCE))
                sources[-1].append(next((gi for gi in choices if 0 <= gi < gc), -1))
        return sources

    def cut_field(self, vertices, places, triangles):
        """a teleporter's field without what of it stands inside its frame's
        stone on every place of the map (teleporter_fields.py)"""
        bounds = teleporter_fields.opening(self.map, self.defs, self.current_tag, places, triangles)
        if bounds is None or len({v[0] for v in vertices}) > 1:
            return vertices, triangles
        moved, triangles = teleporter_fields.cut(places, triangles, bounds)

        def mix(shares, k):
            values = [vertices[i][k] for i, _ in shares]
            return tuple(sum(v[c] * share for v, (_, share) in zip(values, shares)) for c in range(len(values[0])))
        return [v if shares is None else (v[0], mix(shares, 1), mix(shares, 2), v[3], v[4])
                for v, shares in zip(vertices, moved)], triangles

    def convert_geometry(self, tag, gi, setup, most, least, batches, vertex_data, index_data):
        """converts a geometry of a model (first_person_setup): a first-person one
        whole, to `most` triangles if given (0: part by part), else each part
        by the model's budget, but at least the share `least` of it"""
        parts = self.geometry_parts(tag, gi)
        if tag.index in self.first_person_graphs and most != 0 and self.convert_first_person(
                tag, parts, *setup, batches, vertex_data, index_data, most):
            return
        total = sum(self.part_triangle_count(part) for part in parts)
        keep = max(least, min(1.0, self.budgets.get(tag.index, MODEL_BUDGET) / total) if total else 1.0)
        for part in parts:
            self.convert_part(part, *setup, batches, vertex_data, index_data, keep,
                              detail=tag.index in self.first_person, hands=tag.index in self.hands)

    def geometry(self, tag, gi, setup, most, least, batches, vertex_data, index_data, records, known):
        """the index in `records` [(its first batch, its batches)] of a
        geometry of a model, converted where it is not `known` yet
        (convert_geometry)"""
        if gi in known:
            return known[gi]
        first = len(batches)
        marks = len(vertex_data), len(index_data)
        self.convert_geometry(tag, gi, setup, most, least, batches, vertex_data, index_data)
        # a geometry whose converted batches are the same as an earlier
        # one's of this model (the draw data its batches reference: the
        # texture's name (a hash of its sprite file) and size, flags,
        # segments, vertices, indices) is that one:
        # its batches and data are taken back and its permutations point
        # to the earlier one (Chronopolis C3's arms and biped: 8 and 9
        # permutations, each the same geometry, converted 8 and 9 times)
        textures = self.textures.textures
        contents = tuple(
            ((textures[texture].name, textures[texture].width, textures[texture].height) if texture >= 0
             else texture, flags, tri_count,
             tuple((node, slot, count, bytes(vertex_data[pair * 32:(pair + count // 2) * 32]))
                   for node, slot, count, pair in segs),
             bytes(index_data[index_offset:index_offset + 3 * tri_count]))
            for texture, flags, segs, tri_count, index_offset in batches[first:])
        if contents and contents in known:
            del batches[first:]
            del vertex_data[marks[0]:]
            del index_data[marks[1]:]
            known[gi] = known[contents]
            return known[gi]
        known[gi] = len(records)
        records.append((first, len(batches) - first))
        known.setdefault(contents, known[gi])
        return known[gi]

    def write(self, path):
        mf, nf, rf, pf, gf = (self.f(s) for s in ("Model", "ModelNode", "ModelRegion", "ModelRegionPermutation", "ModelGeometry"))
        nsize, rsize, psize, gsize = (self.defs.size(s) for s in ("ModelNode", "ModelRegion", "ModelRegionPermutation", "ModelGeometry"))
        model_records, region_records, permutation_records, geometry_records = [], [], [], []
        batches = []
        model_data = []
        models = self.object_models()
        chosen = self.first_person_choices(models) if self.reduce_open_shapes else self.first_person_checked(models)
        for tag in models:
            self.use_small_textures(tag.index in self.first_person)
            vertex_data, index_data = bytearray(), bytearray()
            first_batch = len(batches)
            self.current_tag = tag.index
            self.current_scale = self.position_scales.get(tag.index, 1.0)
            self.current_flags = self.extra_flags.get(tag.index, 0)
            self.current_model = tag.name.lower()
            a = tag.address
            u_scale, v_scale = struct.unpack("<2f", self.map.read(a + mf["base map u scale"], 8))
            u_scale = u_scale or 1.0
            v_scale = v_scale or 1.0
            nc, np_ = self.block(a + mf["nodes"])
            nodes_inverse = []
            for i in range(nc):
                raw = self.map.read(np_ + i * nsize, nsize)
                scale = struct.unpack_from("<f", raw, nf["scale"])[0]
                rot = struct.unpack_from("<9f", raw, nf["rotation"])
                trans = struct.unpack_from("<3f", raw, nf["translation"])
                nodes_inverse.append(matrix4x3((scale,) + rot + trans))
            shaders = self.model_shaders(tag)
            gc, gp = self.block(a + mf["geometries"])
            geometry_map = {}

            budget = self.budgets.get(tag.index, MODEL_BUDGET)
            shift = 0
            if tag.index not in self.position_scales and tag.index not in self.first_person:
                shift = scale_shift(*self.coordinate_range(gp, gc, nodes_inverse))
            self.scale_shifts[tag.index] = shift
            self.storage_scale = 1.0 / (1 << shift)
            big_static = set()
            if (self.reduce_open_shapes and tag.index in getattr(self, "static", ()) and
                    tag.index not in self.units and tag.index not in self.first_person):
                part_size = self.defs.size("ModelGeometryPart")
                biggest = 0
                for gi in range(max(gc, 0)):
                    pc, pp = self.block(gp + gi * gsize + gf["parts"])
                    biggest = max(biggest, sum(self.part_triangle_count(pp + p * part_size) for p in range(pc)))
                if biggest > BIG_STATIC_TRIANGLES:
                    big_static.add(tag.index)
                    self.no_far.add(tag.index)
            self.unfolded = self.folded_parts(tag, nodes_inverse, u_scale, v_scale, shaders)

            setup = nodes_inverse, u_scale, v_scale, shaders
            least = BIG_STATIC_SHARE if tag.index in big_static else 0.0
            # each region's permutations' source geometries (-1: none), and
            # the first one's (the far version's test below)
            sources = self.geometry_sources(tag)
            first_sources = [region[0] for region in sources if region]
            rc, rp = self.block(a + mf["regions"])
            first_region = len(region_records)
            for r, region in enumerate(sources):
                _, pp = self.block(rp + r * rsize + rf["permutations"])
                region_records.append((len(region), len(permutation_records)))
                for p, gi in enumerate(region):
                    choice = -1
                    if gi >= 0:
                        choice = self.geometry(tag, gi, setup, chosen.get(tag.index), least, batches, vertex_data,
                                               index_data, geometry_records, geometry_map)
                        raw = self.map.read(pp + p * psize, psize)
                        if self.shield_off_permutation(raw, pf, gc, gp, gf, gsize, shaders, gi, a, mf):
                            choice |= PERMUTATION_NO_SHIELD
                    permutation_records.append(choice)
            near_count = len(batches) - first_batch
            far_first = len(batches)
            if tag.index not in self.first_person and tag.index not in self.units and tag.index not in self.no_far:
                marks = len(vertex_data), len(index_data)
                self.convert_far(a, gc, gp, nodes_inverse, u_scale, v_scale, shaders, budget, batches, vertex_data, index_data,
                                 keep_glow=tag.index in self.shield_models)
                # a far version with textured cut-out parts no lighter than
                # the near one (a snow pine's needles are cards the simplifier
                # cannot merge) is only the model's data twice over
                # (counted by source geometry, each once: two regions whose
                # identical geometries now share a record count twice, as when
                # each had a record of its own)
                near_triangles = sum(batches[b][3] for gi in set(first_sources) if gi >= 0
                                     for g in (geometry_map[gi],)
                                     for b in range(geometry_records[g][0], geometry_records[g][0] + geometry_records[g][1]))
                far_triangles = sum(b[3] for b in batches[far_first:])
                if any(b[1] & MATERIAL_ALPHA_TEST for b in batches[far_first:]) and \
                        far_triangles > FAR_CUTOUT_SHARE * near_triangles:
                    del batches[far_first:]
                    del vertex_data[marks[0]:]
                    del index_data[marks[1]:]
                    self.far_trees.discard(tag.index)
            model_records.append((tag.index, self.node_counts.get(tag.index, nc), rc, first_region, first_batch,
                                  near_count, far_first - first_batch, len(batches) - far_first))
            model_data.append((vertex_data, index_data))
        self.use_small_textures(False)

        textures = self.textures.textures
        segments = []
        batch_records = []
        for texture, flags, segs, tri_count, index_offset in batches:
            batch_records.append((texture, flags, len(segs), tri_count, len(segments), index_offset))
            segments.extend(segs)

        # (the textures' slides, MATERIAL_SLIDE: a record each -- texture,
        # rates (u, v) -- after the segments, if any)
        slides = sorted(self.textures.slides.items())
        sizes = [len(textures) * 28, len(model_records) * 40, len(region_records) * 4, len(permutation_records) * 2,
                 len(geometry_records) * 4, len(batch_records) * 12, len(segments) * 8 + len(slides) * 8]
        offset = 64
        offsets = []
        for size in sizes:
            offsets.append(offset)
            offset = (offset + size + 3) & ~3
        tables_size = (offset + 15) & ~15
        # each model's data in a file of its own, shared by content
        from .level import share_file, write_list
        mdl_dir = self.textures.out_dir / "mdl"
        mdl_dir.mkdir(parents=True, exist_ok=True)
        data_names = []
        for i, (vertex_data, index_data) in enumerate(model_data):
            made = mdl_dir / f".{self.textures.map_name}-{i}.bin"
            made.write_bytes(bytes(vertex_data) + bytes(index_data))
            data_names.append(share_file(made, mdl_dir, ".bin"))
        write_list(mdl_dir / f"{self.textures.map_name}.list", sorted(set(data_names)))

        out = bytearray()
        out += b"H64O" + struct.pack(">I HHHHHHH H", VERSION, len(textures), len(model_records), len(region_records),
                                     len(permutation_records), len(geometry_records), len(batch_records), len(segments),
                                     len(slides))
        out += struct.pack(">7I II", *offsets, tables_size, 0)
        out += b"\0" * (64 - len(out))

        def pad_to(o):
            out.extend(b"\0" * (o - len(out)))

        pad_to(offsets[0])
        for t in textures:
            name = t.name.encode()
            out += name + b"\0" * (24 - len(name)) + struct.pack(">HH", t.width, t.height)
        pad_to(offsets[1])
        for (tag_index, nc, rc, first_region, first_batch, batch_count, far_offset, far_count), (vertex_data, index_data), \
                data_name in zip(model_records, model_data, data_names):
            out += struct.pack(">HBBHHHH16sIIHH", tag_index, min(nc, 255), rc | (tag_index in self.far_trees) << 7, first_region,
                               self.scale_shifts[tag_index], first_batch, batch_count,
                               data_name.encode(), len(vertex_data), len(index_data), far_offset, far_count)
        pad_to(offsets[2])
        for count, first in region_records:
            out += struct.pack(">HH", count, first)
        pad_to(offsets[3])
        for g in permutation_records:
            out += struct.pack(">h", g)
        pad_to(offsets[4])
        for first, count in geometry_records:
            out += struct.pack(">HH", first, count)
        pad_to(offsets[5])
        for texture, flags, seg_count, tri_count, first_segment, index_offset in batch_records:
            out += struct.pack(">hHBBHI", texture, flags, seg_count, tri_count, first_segment, index_offset)
        pad_to(offsets[6])
        for node, slot, count, pair_offset in segments:
            out += struct.pack(">BBBxI", node, slot, count, pair_offset)
        for texture, (u, v) in slides:
            out += struct.pack(">hhhxx", texture, u, v)
        pad_to(tables_size)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(out)
        return {"models": len(model_records), "geometries": len(geometry_records), "batches": len(batch_records),
                "segments": len(segments), "vertices": sum(len(v) for v, i in model_data) // 16,
                "triangles": sum(len(i) for v, i in model_data) // 3, "textures": len(textures), "bytes": len(out),
                "tables": tables_size}
