"""Converting a structure BSP's render geometry for the N64 renderer.

The level is drawn as tiny3d vertex batches (port/n64/src/n64_render.c):
each batch is up to 70 vertices (the RSP's vertex cache) and the triangles
that use them, with one material. Batches are grouped by BSP cluster, so a
view can skip clusters outside its frustum.

There are no lightmaps (the first milestone leaves them out): each vertex
is lit by its material's own lighting summary from the lightmapper (ambient
colour and two distant lights), against the vertex normal.

The output file (big-endian):

    header         'H64L', version, counts and offsets (struct below); then, in a level
                   with finer texture coordinates (UV_SHIFT) or a ground mist on its
                   floor, four bytes more: that shift, the mist's colour (level_mist.py lay)
    textures[]     name[24] (rom:/tex/<map>/<name>.sprite), width, height
    materials[]    texture index, flags
    clusters[]     bounds min[3], max[3] (floats, world units), first batch, batch count,
                   first owner, owner count: drawn when any of its owners (BSP clusters,
                   in owners[]) is in the eye's potentially visible set; none, always
    owners[]       u16 BSP cluster indices, padded to 4 bytes
    batches[]      material, vertex count, triangle count, vertex pair offset, index offset,
                   bounds min[3], max[3] (s16, N64 units)
    slides[]       the sliding textures (MATERIAL_SLIDE) and the greys stretched from their
                   darkest texel (stretch_greys), the header's slide count: texture, rates s and
                   t (1/32 texel a second), that texel's share of the stretch (of 255), pad
    vertices       tiny3d T3DVertPacked, two vertices per 32 bytes
    indices        each batch's triangles as tiny3d strips (strip_chunks), in chunks
                   of an 8-byte head (u16 index count, u16 another chunk follows)
                   and u16 indices, 8-byte aligned

Positions are stored in fixed point, world units * POSITION_SCALE.
"""

import math
import os
import struct
import subprocess
from pathlib import Path

from PIL import Image

from . import dither as dithering
from . import level_light, level_mist, toolpaths
from .bitmaps import bitmap_images, decode
from .kept import kept

POSITION_SCALE = 64.0
TEXTURE_FORMAT = os.environ.get("N64_TEXTURE_FORMAT", "CI4")
# the RSP's vertex cache holds 70; a batch's strips' indices are read into
# the slots it leaves (six of 36 bytes: STRIP_CHUNK_INDICES at a time)
MAXIMUM_BATCH_VERTICES = 64
STRIP_CHUNK_INDICES = 104
MAXIMUM_UV_EXTENT = 512.0  # texels; s10.5 holds +-1024, keep well inside it
# a greyscale level texture (LevelBuilder.greyscale): 4 bits a texel, all
# 4 KB of TMEM (no palette), twice a colour texture's texels
GREYSCALE_TEXELS = 8192
# its batches' uv extent: twice the texels a side would double the batches
# at MAXIMUM_UV_EXTENT; a batch's coordinates are centred on 0 (write), so
# they stay within half of it and half a repeat, inside s10.5's +-1024 (a
# batch's first triangle is taken whatever its extent: up to ~2000 texels)
GREYSCALE_UV_EXTENT = 832.0
# A level's texture coordinates are 2^UV_SHIFT times finer than s10.5's 1/32
# texel, and the renderer takes each level texture's tile that many steps
# coarser (n64_render.c material_tile_shift): the same picture. The triangle
# setup and the RDP divide a coordinate by the distance, at the polygon's
# nearest corner's scale, so one step grows with the distance over the
# polygon: near the eye a texture swam by a pixel and more as the eye moved.
# With finer steps it moves that much less.
# Not finer: the tiled terrain (MATERIAL_TILED), whose detail fades out by the
# RDP's level of detail, which it takes from the coordinates as they are; a
# triangle too wide for the finer range (MATERIAL_COARSE_UV); a mist's floor,
# which has its own (level_mist.py FINER); a Custom Edition map's level, the
# same bytes as before
UV_SHIFT = 1
VERSION = 4
# a streamed level's chunks hold this much at most (the N64 reads one in
# ~2 ms; a view needs ~90 KB of them, 230 KB at most in nine places of ten)
CHUNK_BYTES = 8 * 1024

MATERIAL_ALPHA_TEST = 1
MATERIAL_TWO_SIDED = 2
MATERIAL_TRANSPARENT = 4
MATERIAL_UNTEXTURED = 8
# a model batch whose texture's palette is split for a player's colour
# (split_palette)
MATERIAL_CHANGE_COLOR = 16
# a transparent model shader drawn as a cut-out glow (models.py glow_texture)
MATERIAL_GLOW = 32
# a level material's copy for triangles too wide for finer texture coordinates
# (UV_SHIFT): these keep 1/32 texel. (The models' bit for a sky, which no level
# material has)
MATERIAL_COARSE_UV = 64
# natural terrain: the texture is a detail map, the vertices carry the base
# map's colour (LevelBuilder.terrain_materials)
MATERIAL_DETAIL = 128
# a greyscale texture (grey_texture): the renderer doubles texture x light
# in a second cycle, Halo's doubling
MATERIAL_DOUBLE = 256
# a natural material's detail, drawn over it (overlay_material)
MATERIAL_OVERLAY = 512
# a MATERIAL_DOUBLE vertex's light at most (per channel, of 255): the RDP's
# combiner does not clamp -- the doubling cycle's 1.0-1.5 clips to white but
# 1.5-2.0 wraps to black -- so texture x light must stay under 0.75. Above
# it Sidewinder's bright snow (the cliffs' light x the stretch x the
# overlay's brightening, up to ~1.1) was speckled black, blue and cyan where
# one channel or all wrapped. Halo's own min(1, 2 x texture x light) is kept
# up to 0.75, 1.5 x texture past it (the brightest texels clip to white)
DOUBLE_SHADE_LIMIT = 191
# A grey texture is stretched to its brightest texel; where it gains this many
# of I4's 16 levels or more, from its darkest one too (stretch_greys): Blood
# Gulch's cliff rock, its greys 43 to 127, had 11 of them, and bands on the
# cave's walls. The renderer adds the darkest texel back in the doubling
# combiner's second cycle
GREY_STRETCH_GAIN = 2
# how near a map's walls and floors come to the light that Halo's own renderer
# shows on them, the Xbox's (LevelBuilder.detail_factor, level_light.py): 1, the
# same; 0, twice texture x light whatever the shader. That "twice" is a detail
# map's (double multiply about its grey): a surface without one was twice too
# bright. 1 but where that hides players: of 18 colours before the walls near the
# starts, 17 to 19 in 100 more came within 12 (CIE Lab) of the wall on these three
# maps, on the others 13 at most. They go half way (0.5: the square root of
# the factor)
DETAIL_LIGHT = {
    **dict.fromkeys(("bloodgulch", "carousel", "chillout", "damnation", "dangercanyon", "deathisland", "gephyrophobia",
                     "hangemhigh", "icefields", "infinity", "longest", "prisoner", "putput", "ratrace",
                     "timberland", "beavercreek"), 1.0),
    **dict.fromkeys(("boardingaction", "sidewinder", "wizard"), 0.5),
}


def fit_shade(colour, top):
    """a vertex colour (0..255 a channel, unrounded) within top: past it
    the three channels scaled down together. Clipped one by one, a tinted
    grey's colour turned where one channel reached top and the others did
    not -- Beaver Creek's tan cliffs and boulders (a red tint of 1.2) in its
    sun, red held and green still rising, came out lime green"""
    over = max(colour) / top
    if over > 1.0:
        colour = [c / over for c in colour]
    return [min(top, int(round(c))) for c in colour]
# Halo's water (shader_transparent_water): untextured, its vertices one flat
# colour (water_colour), blended at the renderer's WATER_ALPHA -- the
# cheapest transparent surface: no texture load, no lightmap splits. (Its
# base map's alpha, ~0.2, was lost in CI4's one-bit palette alpha, and the
# vertices of a surface without a lightmap had no light: the creek drew black)
MATERIAL_WATER = 1024
# a model glow of one emitted colour (models.py glow_texture: a teleporter's
# energy), drawn translucent (the renderer's GLOW_ALPHA)
MATERIAL_BLEND = 2048
# natural terrain whose colour map is in tiles of its own (terrain_tiles.py:
# a tile a batch, the lightmap baked in), the detail map drawn over them
MATERIAL_TILED = 4096
# a pit's mist (level_mist.py), drawn before the level and without depth: an
# untextured material that says "detail", the level's first
MATERIAL_MIST = MATERIAL_UNTEXTURED | MATERIAL_DETAIL
# half the side of the box that the mist's clusters and batches get in the
# file: every eye is in it, and the renderer draws them at any distance (world
# units: what a batch's coordinates hold)
EVERYWHERE = 511.0
# a chicago water's falls (its first map a mask: Damnation's and Timberland's
# waterfalls; not the campaign's): water drawn at the renderer's FALLS_ALPHA,
# about 0.70 -- Halo's sheet over its middle, from the shader's data -- in
# place of WATER_ALPHA. On an opaque material: what a ground mist lies on
# (level_mist.py MATERIAL_MISTY)
MATERIAL_FALLS = 8192
# a texture the renderer slides each frame, at its rate in the file's slide
# table (Halo's map animation "slide": a teleporter's field, the falls'
# streaks; slide_rates), or the pattern of a ground mist (level_mist.py lay)
MATERIAL_SLIDE = 16384
# a shield's energy (a model batch: is_energy_shield): drawn in the object's
# own shield colour, which the renderer asks the game for
MATERIAL_SHIELD = 32768
# a level material a permanent decal lies on (level_decals.py), and its
# nearer copies: drawn before the decals, the other opaque materials after
# them. The models' MATERIAL_SHIELD bit, which no level material has
MATERIAL_DECAL_HOST = MATERIAL_SHIELD
# on a permanent decal's material (transparent, nearer: never a host), the
# same bit: a decal Halo adds (level_decals.py ADD_BLEND), its texture the
# coverage alone (I4), its colour the vertices'
MATERIAL_DECAL_ADD = MATERIAL_SHIELD
# Halo's map animation function "slide": the map's offset moves a whole
# repeat (its animation scale) in its period
ANIMATION_SLIDE = 6
# a slide table's rates: 1/32 texel a second
SLIDE_RATE_UNITS = 32
# the teleporters' energy fields drawn as their noise in one colour, sliding
# (energy_texture): green (the original game's shader's emitted light; the PC
# version's chicago shader emits none, its green is in its mask map)
TELEPORTER_GREEN = (0.0627, 0.8196, 0.0196)
# the Covenant shields (shield_texture): the least opacity inside their shape.
# Halo adds the stand's light to the frame: what is behind it stays whole.
# Blended, its middle lets through about half of that with 0.25. The stand is
# an obstacle: its middle stands out from what is behind it more than Halo's
# does over dark rock, a sunlit cliff and a grey wall, and nearly as much over
# the sky (colour differences, CIEDE2000: 31, 33, 29 and 9 against 24, 23, 24
# and 10). The Jackal's, on an arm that shows where it is, keeps Halo's own
SHIELD_LEAST = {
    "generator shield": 0.25,
    "jackal shield": 0.0,
}
# how white their picture is: how much paler than the light over a dark wall,
# and how much of the light's white part is added to that. The stand's middle
# has hardly any white of its own, its rim and its veins have: the second
# keeps those pale while the middle stays clear. (The PC maps' shader has its
# white rim in its mask)
SHIELD_WHITE = {
    ("sotr", "generator shield"): (1.0, 1.0), ("schi", "generator shield"): (1.0, 0.0),
    ("sotr", "jackal shield"): (1.5, 0.0), ("schi", "jackal shield"): (1.0, 0.0),
}
# the moment of the shields' two sliding noises that their picture shows; how
# bright a frame behind them it is made for (Halo adds their light, the N64
# blends it); the opacity in Halo's picture under which it is their soft edge
SHIELD_SECONDS = 0.7
SHIELD_BEHIND = 0.12
SHIELD_EDGE = 0.12
# a shield's movement (moving_shield): its shader's first noise slides over the
# still picture, twice across it (the renderer's SHIELD_NOISE_SHIFT), and
# brightens and dims its pale parts by up to this much from the noise's black
# to its white. Each moves the light as much as Halo's two noises do (the
# root mean square of a texel's brightness over time: the stand's 0.034 and
# 0.023 of full white, the Jackal's 0.032 and 0.035, which 1 comes nearest).
# The first stand's picture is so clear that 1, the noise's most, gives 0.028
SHIELD_MOVE = {
    ("sotr", "generator shield"): 1.0, ("schi", "generator shield"): 0.4,
    ("sotr", "jackal shield"): 1.0, ("schi", "jackal shield"): 1.0,
}
# a teleporter's field (energy_texture): Halo adds it to the frame, which the
# RDP's blender cannot do without wrapping where it passes 255. Blended
# instead, its noise over 0 to 1 as the opacity (drawn at full PRIM / ENV
# alpha: ENERGY_ALPHA in the renderer) and its colour from the field's toward
# white by this much times the noise: where the noise is faint the field adds
# nothing and is clear; where it is strong it is a bright glow, nearly opaque.
# Over a dark wall it comes close to Halo's add; it cannot overflow
FIELD_PALE = 0.35
# the falls' streaks (falls_texture): I8, their mean this bright (the colour
# map's mean is about half: the falls would darken by as much)
FALLS_STREAK_MEAN = 0.85
# the water's colour: its perpendicular and parallel tints' mean (by their
# brightness), dimmed about as far as its reflection map darkens it
WATER_SHADE = 0.7
# a water shader without a tint of its own
WATER_DEFAULT_COLOUR = (0.12, 0.16, 0.45)
# chicago shaders drawn as water (LevelBuilder.material)
WATER_NAMES = ("water", "river", "stream")
# a chicago map's "alpha replicate" flag: its alpha is its colour too -- a
# mask (chicago_water_tint)
CHICAGO_MAP_ALPHA_REPLICATE = 2
# in the campaign's level (LevelBuilder.campaign_blue), water whose own
# colour is grey (a30's: Halo's blue is the sky
# in its reflection, which the N64 has not -- the user: "the water looks
# grey not blue") is a river's blue, or a waterfall's paler one
CAMPAIGN_WATER_COLOUR = (0.16, 0.30, 0.44)
CAMPAIGN_WATERFALL_COLOUR = (0.42, 0.53, 0.62)
WATER_GREY_SPREAD = 0.06
# the falls' colours (MATERIAL_FALLS): near-white, chosen so that, blended at
# FALLS_ALPHA, the falls come out about as bright as the original game's
# screenshots show them, the brightest surfaces where they are, Damnation's a
# little blue -- their colour maps' mean, (124, 123, 126), at WATER_ALPHA, drew
# them about half as bright
FALLS_COLOURS = {
    "dam_waterfall_frontc": (215 / 255, 215 / 255, 228 / 255),
    "timberland_waterfall": (220 / 255, 220 / 255, 222 / 255),
}

# rock, earth, snow, wood (Halo's material types: dirt, sand, stone, snow,
# wood, leaves, ice) with a detail map have it drawn over them in a second
# pass (overlay_material): one pass cannot take a colour texture, a detail
# texture and the vertices' light (three products, two combiner cycles). The
# overlay darkens what the first drew by its texel (the RDP's blender wraps
# brighter), the first drawn brighter by the overlay's mean (at least
# OVERLAY_MEAN: the detail's contrast is cut to keep it there; at 0.75 the
# brightening saturated bright rock, whose colour then went grey)
NATURAL_MATERIAL_TYPES = {0, 1, 2, 3, 4, 29, 31}
OVERLAY_MEAN = 0.88
# the overlay's darkest level (of 15): never black -- consoles showed black
# smudges on these passes away from the eye; whatever goes wrong there, a
# texel darkens by a third at most
OVERLAY_FLOOR_LEVEL = 5
# a multiplayer level's unlit chicago map whose alpha is soft (Death Island's
# shore waves: the mask of their band, fading at its edges) as an IA8 texture
# of that alpha times this, its colour on the vertices (unlit_colour): the sea
# shows through, as it shows between Halo's foam streaks (the foam map's alpha
# averages 0.45 under the mask). IA8 32x32 is 1 KB, as the CI4 32x64 it
# replaces is (with its palette, a little more)
UNLIT_SOFT_ALPHA = 0.5
UNLIT_SOFT_BOX = (32, 32)

# natural terrain: an environment shader with detail maps whose base map
# spans at least TERRAIN_REPEAT_UNITS world units a repeat -- a colour map
# laid over the ground (Blood Gulch's spans the map), the grain of grass and
# sand left to the detail maps. The N64 cannot sample both well (the detail
# needs coordinates a hundred times finer than s10.5 carries over the base
# map's span), so the base map's colour goes on the vertices, sampled from
# it at TERRAIN_SAMPLES a side (the ground's vertices are about that far
# apart; edges are also split where its colour changes by more than
# TERRAIN_SPLIT_DIFFERENCE), and the texture is the detail map, greyscale,
# DETAIL_SIZE a side with mipmaps (they fade it to grey in the distance)
TERRAIN_REPEAT_UNITS = 40.0
TERRAIN_SAMPLES = 64
TERRAIN_SPLIT_DIFFERENCE = 0.08
DETAIL_SIZE = 64
# an environment texture keeps its colour (needs_colour) with a mean
# saturation (HSV, 0-255) or a mean colour's spread of channels at least
# these: the Covenant's purples and blues, rock and earth, tinted metal
COLOUR_SATURATION = 38
COLOUR_TINT = 25

# the format chosen for a level texture, by its bitmap's name: the texture
# picker's choices (texture_choices.json beside this file, or the file
# N64_TEXTURE_CHOICES names), each one of these; a texture without one is
# chosen as above (greyscale unless it needs colour)
#   colour-32x64      RGBA16, 64x32 or 32x64 (the way round that loses least)
#   ci4-64x64         CI4, 16 colours, 64 a side at most (write_texture)
#   grey-64x64        I4 (IA4 cut out) of 4096 texels (grey_texture)
#   grey-128x64       I4 of 8192 texels (GREYSCALE_TEXELS)
#   ...-tint          the grey times a colour on the vertices (the choice's,
#                     else grey_tint's): the colour back for free
TEXTURE_CHOICES = Path(__file__).with_name("texture_choices.json")
TEXTURE_OPTIONS = ("colour-32x64", "ci4-64x64", "grey-64x64", "grey-128x64", "grey-64x64-tint", "grey-128x64-tint")
# the second picker's sections (models.py; detail_texture, overlay_texture):
# the objects' (keyed by bitmap name, "<name> (first person)" for the
# first-person atlas) take the levels' options; the ground's grain, drawn
# beside its colour tile (2 KB at most), and the rock and snow overlays
#   grain-i4-64x64        I4 64x64 (now: I4 64x64 drawn at its 32x32 level)
#   grain-i8-32x32        I8 32x32, 256 greys
#   grain-i8-64x32        I8 64x32
#   grain-i4-64x64-micro  I4 64x64 with the shader's micro detail map in it
#   overlay-i4-32x32      I4 32x32 with mipmaps (now: I4 64x64 with them)
#   overlay-i8-64x32      I8 64x32 with mipmaps
#   overlay-i8-64x64      I8 64x64, 4 KB: no room for mipmaps
#   overlay-i4-128x64     I4 128x64, 4 KB: no mipmaps either
SECTION_OPTIONS = {
    "textures": TEXTURE_OPTIONS,
    "objects": TEXTURE_OPTIONS,
    "grain": ("now", "grain-i4-64x64", "grain-i8-32x32", "grain-i8-64x32", "grain-i4-64x64-micro"),
    "overlays": ("now", "overlay-i4-32x32", "overlay-i8-64x32", "overlay-i8-64x64", "overlay-i4-128x64"),
}
# a tint's channels at most (the vertices' light is clamped anyway)
TINT_MAXIMUM = 4.0
# the options "more dithering" (dither.py) applies to: 16 colours and the
# 16 (I4) and 8 (IA4) greys; not full colour or the 256-grey I8
DITHERED_OPTIONS = {"ci4-64x64", "grey-64x64", "grey-64x64-tint", "grey-128x64", "grey-128x64-tint",
                    "now", "grain-i4-64x64", "grain-i4-64x64-micro", "overlay-i4-32x32", "overlay-i4-128x64"}


class Choice(tuple):
    """the texture picker's choice for a texture: its option, its tint (a
    tinted grey's, or None) and whether it is dithered more (dither.py)"""
    __slots__ = ()

    def __new__(cls, option, tint=None, dither=False):
        return super().__new__(cls, (option, tint, bool(dither) and option in DITHERED_OPTIONS))

    option = property(lambda self: self[0])
    tint = property(lambda self: self[1])
    dither = property(lambda self: self[2])


def texture_choices(section="textures", map_name=None):
    """{bitmap name (lower case): Choice} from the choices file's section,
    the map's own (its "maps" entry: the per-map picker, make_picker3.py)
    over the file's shared ones; empty without a file"""
    import json
    path = Path(os.environ.get("N64_TEXTURE_CHOICES") or TEXTURE_CHOICES)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    entries = dict(data.get(section) or {})
    if map_name is not None:
        entries.update(((data.get("maps") or {}).get(map_name) or {}).get(section) or {})
    choices = {}
    for name, entry in entries.items():
        option = entry if isinstance(entry, str) else (entry or {}).get("option")
        if option not in SECTION_OPTIONS[section]:
            continue
        tint = entry.get("tint") if isinstance(entry, dict) else None
        if tint is not None and not (len(tint) == 3 and all(isinstance(t, (int, float)) and 0 <= t <= TINT_MAXIMUM
                                                             for t in tint)):
            raise ValueError(f"{path}: {name}: a tint is three numbers from 0 to {TINT_MAXIMUM}")
        dither = entry.get("dither", False) if isinstance(entry, dict) else False
        if not isinstance(dither, bool):
            raise ValueError(f"{path}: {name}: dither is true or false")
        choices[name.lower()] = Choice(option, tuple(float(t) for t in tint) if tint else None, dither)
    return choices


def fit_box(img, long_side, short_side):
    """a size within long x short (no side larger than the image's, powers
    of two), the way round that loses least of the image"""
    w, h = img.size
    lum = img.convert("L")
    best = None
    for bw, bh in ((long_side, short_side), (short_side, long_side)):
        size = (min(bw, 1 << int(math.log2(max(1, w)))), min(bh, 1 << int(math.log2(max(1, h)))))
        back = lum.resize(size, Image.LANCZOS).resize(lum.size, Image.BILINEAR)
        error = sum((a - b) ** 2 for a, b in zip(lum.getdata(), back.getdata()))
        if best is None or error < best[0]:
            best = (error, size)
        if long_side == short_side:
            break
    return best[1]

from .toolpaths import tool  # noqa: E402

MKSPRITE = tool("mksprite")


def unpack_normal(value):
    """Halo's compressed normal: 11, 11 and 10 signed bits"""
    def signed(v, bits):
        return v - (1 << bits) if v & (1 << (bits - 1)) else v
    x = signed(value & 0x7FF, 11) / 1023.0
    y = signed((value >> 11) & 0x7FF, 11) / 1023.0
    z = signed((value >> 22) & 0x3FF, 10) / 511.0
    return x, y, z


def pack_normal(n):
    """tiny3d's 5.6.5 normal"""
    x, y, z = n
    length = math.sqrt(x * x + y * y + z * z) or 1.0
    x, y, z = x / length, y / length, z / length
    xi = max(-16, min(15, int(round(x * 15.5))))
    yi = max(-32, min(31, int(round(y * 31.5))))
    zi = max(-16, min(15, int(round(z * 15.5))))
    return ((xi & 31) << 11) | ((yi & 63) << 5) | (zi & 31)


def grey_base(low, top, light):
    """from which grey (of 255) a texture whose texels are low to top is
    stretched (stretch_greys), or 0; light: the most on its vertices, the
    stretch to top undone in it (grey_texture).
    The renderer draws vertex x (texel + offset), offset = base / (top - base),
    at most 1. The vertex carries the doubled light, 2 x light x (top - base) /
    top: that must not pass 1. (Past DOUBLE_SHADE_LIMIT the light is cut off
    either way.)"""
    base = min(low, top // 2)
    if 2 * min(light, DOUBLE_SHADE_LIMIT / 255) * (top - base) > top:
        return 0
    levels = [16 - round(15 * (low - b) / (top - b)) for b in (0, base)]
    return base if levels[1] - levels[0] >= GREY_STRETCH_GAIN else 0


class Texture:
    def __init__(self, name, width, height, colour=(1.0, 1.0, 1.0), mipmapped=False, fmt=TEXTURE_FORMAT):
        self.name, self.width, self.height = name, width, height
        self.fmt = fmt
        # the texture's average colour (0..1), for drawing it untextured
        self.colour = colour
        # whether it has mipmaps (a tiled batch's detail map is drawn at its
        # TILE_DETAIL_LEVEL then, else whole: terrain_tiles.py)
        self.mipmapped = mipmapped


# an alpha-tested texture (cutout_texture): texels under this alpha are cut
# out (Halo's test is at 0x7F); one with fewer than this share of them is
# drawn whole
CUTOUT_ALPHA = 128
CUTOUT_MINIMUM_SHARE = 0.005


# the colours Halo fills a lightmap page's unused texels with
LIGHTMAP_FILL = ((255, 255, 0), (255, 0, 0))
# a level triangle is split where its lightmap changes across it (shadows,
# pools of light), an edge at most this many times: at an edge of more than
# LIGHTMAP_SPLIT_TEXELS texels whose middle differs from its ends' average
# by more than LIGHTMAP_SPLIT_DIFFERENCE. Each triangle costs the RSP and RDP:
# Wizard's 2,972 become 3,649 (depth 3, 2 texels, 0.06 made 5,090 and cost
# ~10 ms a frame)
LIGHTMAP_SPLIT_DEPTH = int(os.environ.get("N64_LIGHTMAP_SPLIT_DEPTH", "2"))
LIGHTMAP_SPLIT_TEXELS = 4.0
LIGHTMAP_SPLIT_DIFFERENCE = 0.1
# a map's light times (r, g, b), where the user asked for it: Battle Creek's
# lightmaps are a little green and blue beside Blood Gulch's (red over green
# 0.94-0.99, blue over green 0.84-0.87; Blood Gulch's 1.0 and 0.79), and its
# rocks and ground looked cold -- warmed past Blood Gulch's. Every lightmap
# sample and lighting summary of the map's natural materials takes it
# (NATURAL_MATERIAL_TYPES: dirt, sand, stone, snow, wood, leaves, ice;
# LevelBuilder.light), and so the terrain tiles, which are lit from the
# vertices. The bases' Forerunner metals keep their lightmaps' own colour:
# tinted, the blue base's blue light turned grey-violet and the red base's
# grey metal orange-brown
LIGHT_TINTS = {"beavercreek": (1.08, 1.0, 0.86)}


def sample_lightmap(page, u, v):
    """the lightmap's colour (0..1) around (u, v): the texels within a texel
    and a half, weighted by distance, the page's unused texels left out
    (a vertex is usually on the edge of its chart); None if there are none"""
    width, height, pixels = page
    x, y = u * width - 0.5, v * height - 0.5
    for radius in (1.5, 3.0):
        total = [0.0, 0.0, 0.0]
        weight_sum = 0.0
        for ty in range(int(math.floor(y - radius)), int(math.ceil(y + radius)) + 1):
            for tx in range(int(math.floor(x - radius)), int(math.ceil(x + radius)) + 1):
                if not (0 <= tx < width and 0 <= ty < height):
                    continue
                d = math.hypot(tx - x, ty - y)
                if d > radius:
                    continue
                texel = pixels[ty * width + tx]
                if texel in LIGHTMAP_FILL:
                    continue
                w = radius - d + 0.25
                total = [t + c * w for t, c in zip(total, texel)]
                weight_sum += w
        if weight_sum > 0:
            return [t / weight_sum / 255.0 for t in total]
    return None


def triangle_strips(triangles):
    """strips (lists of vertex numbers) drawing these triangles with their
    winding, as tiny3d draws a strip: triangle k is (s[k], s[k+1], s[k+2]),
    every other one turned round (s[k+1], s[k], s[k+2])"""
    by_edge = {}
    for i, (a, b, c) in enumerate(triangles):
        for edge, third in (((a, b), c), ((b, c), a), ((c, a), b)):
            by_edge.setdefault(edge, []).append((i, third))
    used = [False] * len(triangles)

    def extend(strip, taken):
        while True:
            n = len(strip)
            edge = (strip[n - 2], strip[n - 1]) if (n - 2) % 2 == 0 else (strip[n - 1], strip[n - 2])
            for i, third in by_edge.get(edge, ()):
                if not used[i] and i not in taken:
                    taken.add(i)
                    strip.append(third)
                    break
            else:
                return strip

    out = []
    for i, triangle in enumerate(triangles):
        if used[i]:
            continue
        best = None
        for r in range(3):
            taken = {i}
            strip = extend(list(triangle[r:] + triangle[:r]), taken)
            if best is None or len(strip) > len(best[0]):
                best = (strip, taken)
        for t in best[1]:
            used[t] = True
        out.append(best[0])
    return out


def strip_chunks(triangles):
    """a batch's triangles as tiny3d strip index buffers (the level file's
    indices): chunks of at most STRIP_CHUNK_INDICES, each strip after a
    chunk's first marked by bit 15 on its first index; a strip too long
    is cut after an even number of triangles (the next piece starts as its
    first, unturned)"""
    pieces = []
    for strip in triangle_strips(triangles):
        while len(strip) > STRIP_CHUNK_INDICES:
            cut = STRIP_CHUNK_INDICES - (STRIP_CHUNK_INDICES % 2)
            pieces.append(strip[:cut])
            strip = strip[cut - 2:]
        pieces.append(strip)
    chunks = [[]]
    for piece in pieces:
        if chunks[-1] and len(chunks[-1]) + len(piece) > STRIP_CHUNK_INDICES:
            chunks.append([])
        chunk = chunks[-1]
        chunk.extend([piece[0] | (0x8000 if chunk else 0)] + piece[1:])
    out = bytearray()
    for i, chunk in enumerate(chunks):
        out += struct.pack(">HH4x", len(chunk), 1 if i + 1 < len(chunks) else 0)
        out += struct.pack(f">{len(chunk)}H", *chunk)
        out += b"\0" * ((-len(out)) % 8)
    return bytes(out)


def needs_colour(img):
    """whether a texture would lose something in greyscale"""
    rgb = img.convert("RGB")
    n = rgb.width * rgb.height
    saturation = sum(rgb.convert("HSV").getchannel("S").getdata()) / n
    mean = [sum(channel.getdata()) / n for channel in rgb.split()]
    return saturation >= COLOUR_SATURATION or max(mean) - min(mean) >= COLOUR_TINT


class BaseSampler:
    """a terrain's base map, TERRAIN_SAMPLES a side: its colour (RGBA,
    0..1) at a texture coordinate, bilinear and repeating"""

    def __init__(self, img):
        # (the colour and the alpha scaled apart: PIL scales RGBA
        # premultiplied, and where the alpha is 0 the colour went black)
        img = img.convert("RGBA")
        size = (TERRAIN_SAMPLES, TERRAIN_SAMPLES)
        small = img.convert("RGB").resize(size, Image.LANCZOS)
        small.putalpha(img.getchannel("A").resize(size, Image.LANCZOS))
        self.pixels = [tuple(c / 255.0 for c in p) for p in small.getdata()]

    def sample(self, uv):
        n = TERRAIN_SAMPLES
        x, y = uv[0] * n - 0.5, uv[1] * n - 0.5
        x0, y0 = math.floor(x), math.floor(y)
        fx, fy = x - x0, y - y0
        out = [0.0, 0.0, 0.0, 0.0]
        for dy, wy in ((0, 1 - fy), (1, fy)):
            for dx, wx in ((0, 1 - fx), (1, fx)):
                p = self.pixels[((y0 + dy) % n) * n + (x0 + dx) % n]
                for k in range(4):
                    out[k] += p[k] * wx * wy
        return out


class Terrain:
    """a natural terrain shader's N64 materials: its detail maps' (the
    primary where the base map's alpha is high, the secondary where low,
    as Halo blends them) and the base map's colours"""

    def __init__(self, sampler, variants):
        self.sampler = sampler
        self.variants = variants
        # the base map whole (RGBA), for its tiles (LevelBuilder.colour_tiles),
        # and its detail maps' effect on it on average (detail_tint)
        self.image = None
        self.tint = None

    def tinted(self, colour):
        """a base map colour (RGBA, 0..1) with its detail maps' average
        (detail_tint): the primary's where its alpha is high, the
        secondary's where low, then the micro detail's"""
        (pm, pa), (sm, sa), (mm, ma) = self.tint
        a = colour[3]
        return [(c * (sm[k] + (pm[k] - sm[k]) * a) + sa[k] + (pa[k] - sa[k]) * a) * mm[k] + ma[k]
                for k, c in enumerate(colour[:3])]


def sprite_of(png, *options):
    """a saved image made a sprite beside it: the sprite's path, the image is
    gone. The same image for another set of models, or another map, is made
    once (kept.py)"""
    made = png.with_suffix(".sprite")

    def make():
        toolpaths.run([MKSPRITE, *options, "--compress", "1", "-o", str(png.parent), str(png)], check=True,
                      capture_output=True)
        return made.read_bytes()

    sprite = kept("sprite", (toolpaths.contents(MKSPRITE), png.read_bytes(), options), make)
    # (one there already may be another image's, of a conversion cut off)
    if not made.exists() or made.read_bytes() != sprite:
        made.write_bytes(sprite)
    png.unlink()
    return made


def share_file(path, directory, suffix):
    """moves a made file to directory/<hash of its contents><suffix> (the
    same contents made for another map is one file) and returns the hash"""
    import hashlib
    data = Path(path).read_bytes()
    name = hashlib.sha1(data).hexdigest()[:16]
    target = Path(directory) / f"{name}{suffix}"
    if target.exists() and target.read_bytes() == data:
        Path(path).unlink()
    else:
        toolpaths.replace_shared(path, target)
    return name


def write_list(path, names):
    """a map's list of the shared files it uses (tools/n64/prune.py)"""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    # (newlines alone, on Windows too: the game reads hud/<map>.list in
    # 16-character records and maps/<map>.anims a name a line)
    Path(path).write_text("".join(f"{n}\n" for n in names), newline="\n")


def split_palette(img, mask, cutout=False):
    """img (RGBA) as a 16-colour paletted image: the texels where mask < 128
    take entries 0-7, the others 8-15, each half the image's own colours
    there (median cut). Cut out (alpha-tested), the texels of alpha under
    CUTOUT_ALPHA take entry 7, transparent (its colour the lower half's
    mean), the lower half's colours the 7 others; returns the image and its
    PNG transparency then (None without)"""
    rgba = list(img.convert("RGBA").getdata())
    pixels = [p[:3] for p in rgba]
    inside = [m >= 128 for m in mask.getdata()]
    cut = [cutout and p[3] < CUTOUT_ALPHA for p in rgba]
    palette = []
    for half in (False, True):
        count = 7 if cutout and not half else 8
        colours = [p for p, m, c in zip(pixels, inside, cut) if m == half and not c] or [(0, 0, 0)]
        sample = Image.new("RGB", (len(colours), 1))
        sample.putdata(colours)
        quantized = sample.quantize(colors=count, method=Image.Quantize.MEDIANCUT)
        entries = quantized.getpalette()[:3 * count]
        entries += entries[-3:] * ((3 * count - len(entries)) // 3)
        palette.append([tuple(entries[i:i + 3]) for i in range(0, 3 * count, 3)])
        if count == 7:
            palette[-1].append(tuple(int(sum(c[k] for c in colours) / len(colours)) for k in range(3)))
    out = Image.new("P", img.size)
    out.putpalette([c for half in palette for colour in half for c in colour])
    cache = {}
    indices = []
    for p, m, c in zip(pixels, inside, cut):
        if c:
            indices.append(7)
            continue
        key = (p, m)
        index = cache.get(key)
        if index is None:
            half = palette[1 if m else 0]
            choices = range(7) if cutout and not m else range(8)
            best = min(choices, key=lambda i: (half[i][0] - p[0]) ** 2 + (half[i][1] - p[1]) ** 2 + (half[i][2] - p[2]) ** 2)
            index = cache[key] = best + (8 if m else 0)
        indices.append(index)
    out.putdata(indices)
    if cutout:
        return out, bytes([255] * 7 + [0] + [255] * 8)
    return out


def cutout_palette(img):
    """img (RGBA) as a 16-colour paletted image for an alpha-tested texture
    and its PNG transparency: the texels of alpha under CUTOUT_ALPHA take
    entry 15, transparent, its colour the others' mean (the RDP filters the
    palette's colours: the edges mix it in), the others entries 0-14 (median
    cut of their colours)"""
    pixels = list(img.convert("RGBA").getdata())
    opaque = [p[:3] for p in pixels if p[3] >= CUTOUT_ALPHA] or [(0, 0, 0)]
    sample = Image.new("RGB", (len(opaque), 1))
    sample.putdata(opaque)
    entries = sample.quantize(colors=15, method=Image.Quantize.MEDIANCUT).getpalette()[:45]
    entries += entries[-3:] * ((45 - len(entries)) // 3)
    palette = [tuple(entries[i:i + 3]) for i in range(0, 45, 3)]
    mean = tuple(int(sum(c[k] for c in opaque) / len(opaque)) for k in range(3))
    cache = {}
    indices = []
    for p in pixels:
        if p[3] < CUTOUT_ALPHA:
            indices.append(15)
            continue
        index = cache.get(p[:3])
        if index is None:
            index = cache[p[:3]] = min(range(15), key=lambda i: sum((palette[i][k] - p[k]) ** 2 for k in range(3)))
        indices.append(index)
    out = Image.new("P", img.size)
    out.putpalette([c for colour in palette + [mean] for c in colour])
    out.putdata(indices)
    return out, bytes([255] * 15 + [0])


def is_light_volume(shader_name):
    """a light cone or volume's shader by its name (the maps' spotlights'
    b40_volumelight_nolight, Derelict's and Damnation's conelights): the
    N64 leaves them out, level and models alike"""
    name = shader_name.lower()
    return any(k in name for k in ("volumelight", "conelight", "light cone", "lightcone", "light volume"))


def map_slide(xmap, defs, tag, index):
    """a transparent generic or chicago shader's map (by index): ((u, v)
    repeats a second its offset slides, (u, v) scale), or None if it has no
    such map or neither axis slides"""
    names = {"sotr": ("ShaderTransparentGeneric", "ShaderTransparentGenericMap"),
             "schi": ("ShaderTransparentChicago", "ShaderTransparentChicagoMap")}.get(tag.group_name)
    if names is None:
        return None
    f = {fd.name: o for o, fd in defs.fields(names[0])}
    mf = {fd.name: o for o, fd in defs.fields(names[1])}
    count, pointer = struct.unpack("<iI", xmap.read(tag.address + f["maps"], 8))
    if not 0 <= index < count:
        return None
    base = pointer + index * defs.size(names[1])
    rates = []
    for axis in "uv":
        function = struct.unpack("<H", xmap.read(base + mf[f"{axis} animation function"], 2))[0]
        period = struct.unpack("<f", xmap.read(base + mf[f"{axis} animation period"], 4))[0]
        scale = struct.unpack("<f", xmap.read(base + mf[f"{axis} animation scale"], 4))[0]
        rates.append(scale / period if function == ANIMATION_SLIDE and abs(period) > 0.01 else 0.0)
    if not any(rates):
        return None
    scales = struct.unpack("<2f", xmap.read(base + mf["map u scale"], 8))
    return tuple(rates), tuple(c or 1.0 for c in scales)


def is_energy_shield(shader_name):
    """a Covenant shield stand's or a Jackal's shield by its shader's name
    (SHIELD_LEAST)"""
    return shader_name.lower().rsplit("\\", 1)[-1] in SHIELD_LEAST


def is_mist(flags):
    """a pit's mist: neither ground nor a cover, though untextured and opaque"""
    return flags == MATERIAL_MIST


def is_teleporter_field(shader_name):
    """a teleporter's energy field by its shader's name
    (scenery\\teleporter_shield\\shaders\\teleporter_shield: the teleporters'
    models', and level faces' -- Blood Gulch's and Damnation's entrances)"""
    return shader_name.lower().rsplit("\\", 1)[-1] == "teleporter_shield"


def is_teleporter_cone(shader_name):
    """a teleporter receiver's cone of light by its shader's name
    (scenery\\teleporter_base\\shaders\\teleporter_cone: the receivers'
    model, scenery\\teleporter_base, on Blood Gulch, Chill Out, Sidewinder,
    Danger Canyon, Death Island and Ice Fields)"""
    return shader_name.lower().rsplit("\\", 1)[-1] == "teleporter_cone"


class LevelBuilder:
    def __init__(self, xmap, defs, map_name, out_dir, split_depth=None):
        self.map = xmap
        # how many times a triangle may be halved where the lightmap changes
        # across it (0: the BSP's own triangles, for 3-4 player games)
        self.split_depth = LIGHTMAP_SPLIT_DEPTH if split_depth is None else split_depth
        self.defs = defs
        self.map_name = map_name
        # the map's light's tint (LIGHT_TINTS), or None
        self.light_tint = LIGHT_TINTS.get(map_name)
        # (the tint of the material being lit: light_tint on a natural
        # material, none on the others -- build)
        self.tint = self.light_tint
        self.out_dir = Path(out_dir)
        self.textures = []
        # the shared textures this map uses (tex/<map>.list)
        self.used_textures = set()
        # no sprites, only sizes (models.py ModelConverter.trial)
        self.trial = False
        self.texture_by_bitmap = {}
        self.materials = []
        self.material_by_shader = {}
        self.texture_prefix = ""
        # the share of a side a texture keeps (the first-person weapons'
        # smaller textures on some maps: models.py
        # first_person_texture_scale): 1 everywhere else
        self.texture_scale = 1.0
        # Halo's environment shader doubles texture x light; the N64 draws
        # the level in one RDP cycle, so the doubling is in the texture
        self.texture_brightness = 2.0
        # that doubling by the shader's own detail maps (DETAIL_LIGHT; none for
        # the campaign's and Custom Edition's maps), the brightness that each
        # base map's texture was made with, and by shader how many times its
        # base map's colour a light of 1 shows
        self.detail_light = DETAIL_LIGHT.get(map_name, 0.0)
        self.bitmap_brightness = {}
        self.shader_doubling = {}
        # the level's vertices' light's directions (level_light.py), by id
        self.directions = {}
        # the level's environment textures in greyscale from the larger
        # original images (grey_texture), the colour left to the lighting
        self.greyscale = False
        self.grey_by_bitmap = {}
        # by I4 texture of these: (its greys, the brightest, dithered more or
        # not), and those stretched from their darkest texel: (from which grey,
        # to which) (stretch_greys)
        self.greys = {}
        self.stretched = {}
        # each material's factor on its vertices' light (grey_texture), and
        # its tint (a tinted grey's colour: TEXTURE_OPTIONS)
        self.material_shade = []
        self.material_tint = []
        # the texture picker's choices (texture_choices): the levels', the
        # ground grain's and the overlays'
        self.texture_choices = texture_choices("textures", map_name)
        self.grain_choices = texture_choices("grain", map_name)
        self.overlay_choices = texture_choices("overlays", map_name)
        # natural terrain (terrain_materials): detail maps for textures,
        # the base map's colour on the vertices
        self.terrain_detail = False
        self.colour_by_bitmap = {}
        self.detail_by_bitmap = {}
        # each material's Terrain (or None) and its texture coordinates'
        # scale (a detail map's)
        self.material_terrain = []
        self.material_uv_scale = []
        # shader datum: its base map's repeat in world units (shader_spans)
        self.shader_span = {}
        # materials left out (dropped_shader)
        self.dropped = set()
        # water materials: their colour (MATERIAL_WATER); a teleporter's
        # field's (MATERIAL_BLEND, field_colour)
        self.water_colour = {}
        # a moving shield's texture -> its noise's mean (moving_shield)
        self.shield_mean = {}
        # texture -> its slide's rates (MATERIAL_SLIDE, slide_rates)
        self.slides = {}
        # natural materials' detail drawn over them: material -> overlay
        self.overlay_detail = False
        self.overlay_of = {}
        self.overlay_by_bitmap = {}
        self.split_terrain = None
        # natural terrain's colour map in tiles, a tile a batch with the
        # light baked in (terrain_tiles.py), not on its vertices
        self.colour_tiles = False
        # a campaign level's triangles simplified (decimate.py) within this
        # many world units of where they were: a function of the position
        # (campaign.py: closer where the game is played), or None
        self.decimate_tolerance = None
        self.decimated = [0, 0]
        # alpha-blended chicago shaders named as water (WATER_NAMES) drawn as
        # water (MATERIAL_WATER), their colour their colour maps' mean: a30's
        # rivers and waterfalls (the waterfalls a mask as their first map, the
        # colour in their second) came out as slabs, as Battle Creek's creek did before
        # its water was flat (the user: "fix all the water on the level like
        # we did on beaver creek"); the campaign's level only
        # until the multiplayer levels' waterfalls: Damnation's, and
        # Timberland's waterfall and stream (PC Expansion), have no lightmap,
        # and their material's lighting summary is black -- their first map
        # times black, they drew as black slabs. Now every level but a Custom
        # Edition map's (custom: it keeps its own handling of transparent
        # shaders, unlit_first_map). The campaign's level keeps its tint, the maps
        # after the first x WATER_SHADE whatever the first map is, and draws a
        # grey water blue (chicago_water_tint, campaign_water)
        self.campaign_blue = False
        # a Custom Edition map's level (convert.py --custom): an alpha-tested
        # environment shader with no bump map drawn opaque (material), as
        # Halo draws it: its alpha test reads the bump map's alpha, and with
        # none there is nothing to cut. The base map's alpha, the fallback
        # elsewhere, can mean something else there (Hyrule Field's ground
        # field.bitmap: 94% of it cut away, the fog's colour showing through)
        self.custom = False
        # (a Custom Edition map's level: its transparent shaders' materials,
        # drawn unlit -- unlit_first_map)
        self.unlit_materials = set()
        # a multiplayer level's (convert.py: not the campaign's) alpha-blended
        # chicago shaders drawn unlit too, as Halo draws them, except those
        # with water, river or stream in their name (WATER_NAMES). Lit by
        # their material's summary, the PC maps' were dark: Death Island's
        # shore waves and Gephyrophobia's light strips have no lightmap, and
        # their summary is black. Their first map as it is, blended as
        # before; a map white everywhere drawn white (Gephyrophobia's halogen
        # strips: a10's light), as there is no Custom Edition stand-in here;
        # a soft alpha kept (UNLIT_SOFT_ALPHA)
        self.unlit_chicago = False
        # (those soft maps' colours, by texture: their vertices')
        self.unlit_colour = {}
        # the map's ground mist, baked into the level (level_mist.py; write), or
        # None; whether it is on the feet of the walls too (not in the lighter
        # level of 3-4 player games), and its floor's height
        self.mist = None
        self.mist_on_walls = split_depth != 0
        self.mist_floor = None
        # a material's texture size where its coordinates repeat with more
        # than its texture (level_mist.py lay)
        self.material_size = {}
        # the coordinates' shift (UV_SHIFT; write), and by material its copy
        # for triangles too wide for it (coarse_wide_triangles)
        self.uv_shift = 0
        self.coarse_copies = {}

    def fields(self, struct_name):
        return {f.name: o for o, f in self.defs.fields(struct_name)}

    # ---------- textures

    def texture(self, bitmap_datum, fmt=None, box=None, dither=False):
        """a bitmap's texture (in this format and box, dithered more or not:
        write_texture)"""
        key = bitmap_datum if fmt is None and box is None and not dither else (bitmap_datum, fmt, box, dither)
        if key in self.texture_by_bitmap:
            return self.texture_by_bitmap[key]
        tag = self.map.tag(bitmap_datum)
        index = -1
        if tag is not None:
            images = bitmap_images(self.map, tag, self.defs)
            if images:
                try:
                    img = decode(self.map, images[0], 64)
                except ValueError:
                    img = None
                if img is not None:
                    index = self.write_texture(img, tag.name, fmt=fmt, box=box, dither=dither)
        self.texture_by_bitmap[key] = index
        return index

    def texture_choice(self, bitmap_datum):
        """the texture picker's (option, tint or None) for a bitmap, or None"""
        tag = self.map.tag(bitmap_datum) if bitmap_datum != 0xFFFFFFFF else None
        return self.texture_choices.get(tag.name.lower()) if tag is not None else None

    def grey_tint(self, bitmap_datum):
        """the colour that times a bitmap's greys fits its colours best
        (least squares over its opaque texels), for a tinted grey without
        one of its own"""
        tag = self.map.tag(bitmap_datum)
        images = bitmap_images(self.map, tag, self.defs) if tag is not None else []
        try:
            img = decode(self.map, images[0], 256).convert("RGB") if images else None
        except ValueError:
            img = None
        if img is None:
            return (1.0, 1.0, 1.0)
        grey = list(img.convert("L").getdata())
        rgb = list(img.getdata())
        gg = sum(g * g for g in grey) or 1
        return tuple(min(TINT_MAXIMUM, sum(p[k] * g for p, g in zip(rgb, grey)) / gg) for k in range(3))

    def has_cutout(self, bitmap_datum):
        """whether a bitmap has transparent texels to cut out (at least
        CUTOUT_MINIMUM_SHARE of them under CUTOUT_ALPHA)"""
        key = ("holes", bitmap_datum)
        if key not in self.texture_by_bitmap:
            tag = self.map.tag(bitmap_datum)
            images = bitmap_images(self.map, tag, self.defs) if tag is not None else []
            try:
                img = decode(self.map, images[0], 64) if images else None
            except ValueError:
                img = None
            alpha = list(img.getchannel("A").getdata()) if img is not None else []
            self.texture_by_bitmap[key] = bool(alpha) and \
                sum(1 for a in alpha if a < CUTOUT_ALPHA) >= CUTOUT_MINIMUM_SHARE * len(alpha)
        return self.texture_by_bitmap[key]

    def cutout_texture(self, bitmap_datum, dither=False):
        """an alpha-tested texture (Halo's model shaders test the base map's
        alpha unless told not to): its transparent texels kept (write_texture
        cutout), or the plain texture if it has none (has_cutout). Returns
        (texture, whether it is cut out)"""
        key = ("cutout", bitmap_datum) + (("dither",) if dither else ())
        if key in self.texture_by_bitmap:
            return self.texture_by_bitmap[key]
        result = (self.texture(bitmap_datum, dither=dither), False)
        if self.has_cutout(bitmap_datum):
            tag = self.map.tag(bitmap_datum)
            img = decode(self.map, bitmap_images(self.map, tag, self.defs)[0], 64)
            result = (self.write_texture(img, tag.name, cutout=True, dither=dither), True)
        self.texture_by_bitmap[key] = result
        return result

    def environment_alpha(self, img, bump_datum, bump_scale=1.0):
        """Environment alpha testing uses the bump map's alpha, not the
        base map's (which can be an entirely opaque DXT1 specular map).
        Keep it with the RGB before CI4/IA4 quantization. With no bump map,
        retain the base alpha as a conservative fallback.
        """
        tag = self.map.tag(bump_datum)
        images = bitmap_images(self.map, tag, self.defs) if tag is not None else []
        if not images:
            return img
        alpha = decode(self.map, images[0], max(img.size)).getchannel("A")
        scale = bump_scale or 1.0
        if not math.isfinite(scale) or scale <= 0.0:
            raise ValueError("invalid environment bump map scale")
        if scale == 1.0:
            alpha = alpha.resize(img.size, Image.LANCZOS)
        else:
            # The bump map repeats in base UV space. Sample pixel centres;
            # wrapping also keeps a non-integral scale's last repeat correct.
            source = alpha.load()
            w, h = alpha.size
            values = []
            for y in range(img.height):
                v = ((y + 0.5) / img.height * scale % 1.0) * h - 0.5
                y0 = math.floor(v); fy = v - y0
                for x in range(img.width):
                    u = ((x + 0.5) / img.width * scale % 1.0) * w - 0.5
                    x0 = math.floor(u); fx = u - x0
                    values.append(round(sum(source[(x0 + dx) % w, (y0 + dy) % h] *
                                            (fx if dx else 1 - fx) * (fy if dy else 1 - fy)
                                            for dx in (0, 1) for dy in (0, 1))))
            alpha = Image.new("L", img.size)
            alpha.putdata(values)
        img = img.copy()
        img.putalpha(alpha)
        return img

    def environment_texture(self, base, bump, bump_scale=1.0, fmt=None, box=None, dither=False):
        """A coloured alpha-tested environment texture, keyed by its mask
        as well as its RGB map; the same base can have different masks.
        """
        key = ("environment-cutout", base, bump, bump_scale or 1.0, fmt, box) + (("dither",) if dither else ())
        if key not in self.texture_by_bitmap:
            tag = self.map.tag(base)
            images = bitmap_images(self.map, tag, self.defs) if tag is not None else []
            img = decode(self.map, images[0], 64) if images else None
            self.texture_by_bitmap[key] = self.write_texture(
                self.environment_alpha(img, bump, bump_scale), tag.name, fmt=fmt, cutout=True,
                box=box, dither=dither) if img is not None else -1
        return self.texture_by_bitmap[key]

    def write_texture(self, img, tag_name, mask=None, fmt=None, cutout=False, box=None, dither=False,
                      used=None):
        """a texture from an image; with a mask (L, the image's size: a
        player's colour change), a CI4 texture's palette is split: entries
        0-7 for the texels outside the mask, 8-15 for those in it (the
        renderer tints the upper half); cut out (alpha-tested), a CI4
        texture's transparent texels keep their own palette entry
        (cutout_palette: mksprite's quantizer drops the alpha). With a box
        (long, short), its size is the box's way round that loses least
        (fit_box): the texture picker's full colour 32x64. Dithered (a CI4
        texture: the picker's "more dithering"), each texel's entry is
        chosen with the error spread (dither.py). The size's limit and the
        box are times texture_scale. With `used` (a flag for each texel, the
        size of a CI4 texture), the palette is fitted to those texels"""
        # at most 64 texels a side and 4 KB of TMEM with mipmaps: CI4 64x64
        # is 2 KB, its mipmaps about 0.7 KB more
        fmt = fmt or TEXTURE_FORMAT
        w, h = img.size
        k = self.texture_scale
        limit = (32.0 if fmt == "RGBA16" else 64.0) * k
        scale = min(1.0, limit / max(w, h))
        w2 = max(4, 1 << int(math.log2(max(1, int(w * scale)))))
        h2 = max(4, 1 << int(math.log2(max(1, int(h * scale)))))
        if box is not None:
            w2, h2 = (max(4, side) for side in fit_box(img, *(int(side * k) for side in box)))
        img = img.resize((w2, h2), Image.LANCZOS)
        if mask is not None:
            mask = mask.resize((w2, h2), Image.BILINEAR)
        if self.texture_brightness != 1.0:
            k = self.texture_brightness
            r, g, b, a = img.split()
            r, g, b = (ch.point(lambda v: min(255, int(v * k))) for ch in (r, g, b))
            img = Image.merge("RGBA", (r, g, b, a))
        index = len(self.textures)
        if self.trial:
            self.textures.append(Texture("", w2, h2, (0.0, 0.0, 0.0), fmt=fmt))
            return index
        # made in a directory of the map's own, then shared by content:
        # rom:/tex/<hash>.sprite (every map's weapons are the same)
        work_dir = self.out_dir / "tex" / f".{self.map_name}"
        work_dir.mkdir(parents=True, exist_ok=True)
        png = work_dir / f"{self.texture_prefix}{index:02d}.png"
        dither = dither and fmt == "CI4"
        if used is not None and fmt == "CI4" and len(used) == w2 * h2:
            paletted, transparency = dithering.fitted(img, used, mask, CUTOUT_ALPHA if cutout else None)
            paletted.save(png, **({"transparency": transparency} if transparency else {}))
        elif mask is not None and fmt == "CI4" and cutout:
            paletted, transparency = dithering.split(img, mask, True, dither)
            paletted.save(png, transparency=transparency)
        elif mask is not None and fmt == "CI4":
            dithering.split(img, mask, False, dither)[0].save(png)
        elif cutout and fmt == "CI4":
            paletted, transparency = dithering.cutout(img, dither)
            paletted.save(png, transparency=transparency)
        elif dither:
            dithering.colours(img, True).save(png)
        else:
            img.save(png)
        painted_png = png.read_bytes() if tag_name.startswith("weapons\\flamethrower\\bitmaps\\flamethrower window") else None
        name = self.make_sprite(png, fmt)
        if painted_png is not None:
            # Exact quantized inputs supplied to mksprite, outside DragonFS.
            audit = self.out_dir.parent / "texture-audit"
            audit.mkdir(exist_ok=True)
            (audit / f"{name}.png").write_bytes(painted_png)
        rgb = img.convert("RGB")
        alpha = list(img.getchannel("A").getdata()) if img.mode == "RGBA" else None
        pixels = [p for i, p in enumerate(rgb.getdata()) if alpha is None or alpha[i] >= 128] or list(rgb.getdata())
        colour = tuple(sum(p[k] for p in pixels) / len(pixels) / 255.0 for k in range(3))
        self.textures.append(Texture(name, w2, h2, colour, fmt=fmt))
        return index

    def decal_texture(self, image, tint, fmt="IA8"):
        """a permanent decal's texture (level_decals.py ink_texture: an "LA"
        image, IA8's sixteen levels of brightness and of coverage; an added
        decal's coverage_texture: "L", I4) and the ink's colour: (texture,
        colour)"""
        index = len(self.textures)
        work_dir = self.out_dir / "tex" / f".{self.map_name}"
        work_dir.mkdir(parents=True, exist_ok=True)
        png = work_dir / f"{self.texture_prefix}d{index:02d}.png"
        image.save(png)
        name = self.make_sprite(png, fmt)
        if image.mode == "L":
            mean = sum(image.getdata()) / max(1, image.width * image.height) / 255.0
        else:
            mean = sum(i for i, a in image.getdata() if a) / max(1, sum(1 for _, a in image.getdata() if a)) / 255.0
        self.textures.append(Texture(name, image.width, image.height, tuple(mean * t for t in tint), fmt=fmt))
        return index, tint

    def make_sprite(self, png, fmt, mipmaps=False):
        """the sprite of a saved image, shared by content: its name"""
        # (no mipmaps but on the detail maps: the renderer's doubling
        # combiner needs both RDP cycles, and interpolated mipmapping would
        # need one of them)
        if self.trial:
            png.unlink()
            return ""
        name = share_file(sprite_of(png, "--format", fmt, "--mipmap", "BOX" if mipmaps else "NONE"),
                          self.out_dir / "tex", ".sprite")
        self.used_textures.add(name)
        return name

    def grey_texture(self, bitmap_datum, alpha_test, alpha_source=None, limit=None, dither=False):
        """an environment texture in greyscale (I4; IA4 with a cut-out):
        GREYSCALE_TEXELS (or limit) from an original image of up to 256 a side, as
        wide and high as tells the most of it (within twice the original's
        proportions: further, it streaks), its greys stretched to the full
        range (dithered more, the picker's choice: dither.py). Returns the
        texture and the factor for its vertices' light (the stretch undone;
        the renderer doubles, MATERIAL_DOUBLE: in the texture the doubling
        turned bright textures white, on the vertices bright light dark).
        The texels are times texture_scale squared."""
        limit = int((limit or GREYSCALE_TEXELS) * self.texture_scale ** 2)
        key = (bitmap_datum, alpha_test, alpha_source, limit) + (("dither",) if dither else ())
        if key in self.grey_by_bitmap:
            return self.grey_by_bitmap[key]
        tag = self.map.tag(bitmap_datum)
        images = bitmap_images(self.map, tag, self.defs) if tag is not None else []
        try:
            img = decode(self.map, images[0], 256) if images else None
        except ValueError:
            img = None
        if img is None:
            self.grey_by_bitmap[key] = (-1, 1.0)
            return self.grey_by_bitmap[key]
        if alpha_test and alpha_source is not None:
            img = self.environment_alpha(img, *alpha_source)
        if max(img.size) > 256:
            k = 256.0 / max(img.size)
            img = img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.LANCZOS)
        lum = img.convert("L")
        width, height = lum.size
        texels = min(limit, 1 << int(math.log2(max(16, width * height))))
        aspect = width / height
        best = None
        w = 4
        while w <= texels // 4:
            h = texels // w
            if 0.5 <= (w / h) / aspect <= 2.0:
                down = lum.resize((w, h), Image.LANCZOS)
                back = down.resize(lum.size, Image.BILINEAR)
                error = sum((a - b) ** 2 for a, b in zip(lum.getdata(), back.getdata()))
                if best is None or error < best[0]:
                    best = (error, down, w, h)
            w *= 2
        _, grey, w, h = best
        top = max(grey.getdata()) or 1
        levels = 7 if alpha_test else 15
        index = len(self.textures)
        if not alpha_test:
            self.greys[index] = grey, top, dither
        grey = dithering.grey_steps(grey, top, levels, dither)
        work_dir = self.out_dir / "tex" / f".{self.map_name}"
        work_dir.mkdir(parents=True, exist_ok=True)
        png = work_dir / f"{self.texture_prefix}g{index:02d}.png"
        if alpha_test:
            alpha = img.getchannel("A").resize((w, h), Image.LANCZOS).point(lambda v: 255 if v >= 128 else 0)
            Image.merge("LA", (grey, alpha)).save(png)
            fmt = "IA4"
        else:
            grey.save(png)
            fmt = "I4"
        name = self.make_sprite(png, fmt)
        shade = top / 255.0
        mean = sum(grey.getdata()) / (w * h) / 255.0 * shade * self.texture_brightness
        self.textures.append(Texture(name, w, h, (mean, mean, mean), fmt=fmt))
        self.grey_by_bitmap[key] = (index, shade)
        return self.grey_by_bitmap[key]

    def stretch_greys(self, batches):
        """the level's grey textures stretched from their darkest texel to
        their brightest (GREY_STRETCH_GAIN), where the light on these batches,
        all of the level's, lets the picture stay as bright as it is (grey_base).
        Not a Custom Edition map's: its level converts as before"""
        most = {}
        for material, vertices, _ in batches if not self.custom else ():
            texture, flags = self.materials[material]
            if texture in self.greys and flags & MATERIAL_DOUBLE:
                light = max(c * t for v in vertices for c, t in zip(v[3], self.material_tint[material]))
                most[texture] = max(most.get(texture, 0.0), light * self.material_shade[material])
        for texture, light in most.items():
            grey, top, dither = self.greys[texture]
            base = grey_base(min(grey.getdata()), top, light)
            if not base:
                continue
            work_dir = self.out_dir / "tex" / f".{self.map_name}"
            work_dir.mkdir(parents=True, exist_ok=True)
            png = work_dir / f"{self.texture_prefix}g{texture:02d}.png"
            dithering.grey_steps(grey, top, 15, dither, base=base).save(png)
            self.stretched[texture] = base, top
            before = self.textures[texture].name
            self.textures[texture].name = self.make_sprite(png, "I4")
            if before not in (t.name for t in self.textures):
                self.used_textures.discard(before)

    # ---------- shaders

    def material(self, shader_datum):
        if shader_datum in self.material_by_shader:
            return self.material_by_shader[shader_datum]
        tag = self.map.tag(shader_datum)
        texture, flags, shade, tint = -1, 0, 1.0, None
        if tag is not None:
            group = tag.group_name
            if group == "senv":
                f = self.fields("ShaderEnvironment")
                base = struct.unpack("<I", self.map.read(tag.address + f["base map"] + 12, 4))[0]
                env_flags = struct.unpack("<H", self.map.read(tag.address + f["shader environment flags"], 2))[0]
                bump = struct.unpack("<I", self.map.read(tag.address + f["bump map"] + 12, 4))[0]
                bump_scale = struct.unpack("<f", self.map.read(tag.address + f["bump map scale"], 4))[0] or 1.0
                if self.custom and bump == 0xFFFFFFFF:
                    env_flags &= ~1
                if env_flags & 1:
                    flags |= MATERIAL_ALPHA_TEST
                span = self.shader_span.get(shader_datum, 0.0)
                # Terrain detail has no alpha channel. Alpha-tested grates
                # and foliage must stay on the composed cutout path even
                # when their BSP UV span would qualify as broad terrain.
                if self.terrain_detail and not env_flags & 1 and span >= TERRAIN_REPEAT_UNITS:
                    first = self.terrain_materials(tag, base, span)
                    if first is not None:
                        self.material_by_shader[shader_datum] = first
                        return first
                # (the texture picker's format for it, else greyscale unless
                # it needs its colour: TEXTURE_OPTIONS)
                choice = self.texture_choice(base)
                if choice is not None:
                    option = choice.option
                else:
                    option = "grey-128x64" if self.greyscale and not self.base_needs_colour(base) else "ci4-64x64"
                dither = choice is not None and choice.dither
                factor = self.detail_factor(tag, base) if self.detail_light and not self.custom else None
                if factor is not None:
                    self.shader_doubling[shader_datum] = [2.0 * k for k in factor]
                if option.startswith("grey"):
                    texture, shade = self.grey_texture(base, bool(env_flags & 1),
                                                       (bump, bump_scale) if env_flags & 1 else None,
                                                       GREYSCALE_TEXELS if option.startswith("grey-128x64")
                                                       else GREYSCALE_TEXELS // 2, dither=dither)
                    if texture >= 0:
                        flags |= MATERIAL_DOUBLE
                        if option.endswith("-tint"):
                            tint = choice.tint or self.grey_tint(base)
                else:
                    fmt, box = ("RGBA16", (64, 32)) if option == "colour-32x64" else (None, None)
                    doubled = self.texture_brightness
                    if factor is not None and not (self.mist and not self.mist.fills_pit):
                        # (a bright texture is not clipped where Halo's is not. On a
                        # map with a ground mist in its light it is doubled as
                        # before: the mist can be brighter than the texture)
                        self.texture_brightness = self.bitmap_brightness.setdefault(
                            base, min(doubled, max(1.0, *(2.0 * k for k in factor))))
                        factor = [2.0 * k / self.texture_brightness for k in factor]
                    texture = (self.environment_texture(base, bump, bump_scale, fmt=fmt, box=box, dither=dither)
                               if env_flags & 1 else self.texture(base, fmt=fmt, box=box, dither=dither))
                    self.texture_brightness = doubled
                if factor is not None:
                    # (a grey texture's stretch is chosen without it, so no
                    # bitmap becomes two; write keeps the light within it)
                    tint = [t * k for t, k in zip(tint or (1.0, 1.0, 1.0), factor)]
                overlay = self.overlay_material(tag, base) if texture >= 0 and not env_flags & 1 else None
                if overlay is not None:
                    shade /= overlay[1]
                    index = self.add_material(texture, flags, shade, tint=tint)
                    self.overlay_of[index] = overlay[0]
                    self.material_by_shader[shader_datum] = index
                    return index
            elif group == "swat":
                index = self.add_material(-1, MATERIAL_TRANSPARENT | MATERIAL_WATER | MATERIAL_UNTEXTURED)
                self.water_colour[index] = self.campaign_water(tag, self.water_tint(tag))
                self.material_by_shader[shader_datum] = index
                return index
            else:
                # transparent shaders: their first map, blended
                flags |= MATERIAL_TRANSPARENT
                if self.dropped_shader(tag):
                    field = self.field_colour(tag)
                    if field is not None:
                        # (a teleporter's field: its noise, sliding,
                        # translucent, as the teleporters' models draw
                        # theirs; its colour on the vertices, the noise an
                        # IA16 texture's alpha, white: half the RGBA32's
                        # memory, the same picture -- the combiner's colour
                        # is texel x vertex either way)
                        colour, two_sided = field
                        texture = self.energy_texture(tag, colour, white=True)
                        index = self.add_material(texture, flags | MATERIAL_BLEND |
                                                  (MATERIAL_SLIDE if texture in self.slides else 0) |
                                                  (MATERIAL_UNTEXTURED if texture < 0 else 0) |
                                                  (MATERIAL_TWO_SIDED if two_sided else 0))
                        self.water_colour[index] = colour
                        self.material_by_shader[shader_datum] = index
                        return index
                    index = self.add_material(-1, flags | MATERIAL_UNTEXTURED)
                    self.dropped.add(index)
                    self.material_by_shader[shader_datum] = index
                    return index
                if not self.custom and group == "schi" and any(
                        word in tag.name.split("\\")[-1].lower() for word in WATER_NAMES):
                    flags = MATERIAL_TRANSPARENT | MATERIAL_WATER | MATERIAL_UNTEXTURED
                    colour = self.campaign_water(tag, self.chicago_water_tint(tag))
                    texture, scale = -1, (1.0, 1.0)
                    if not self.campaign_blue and self.chicago_first_is_mask(tag):
                        # (falls: MATERIAL_FALLS, FALLS_COLOURS; their
                        # streaks, falls_texture)
                        flags |= MATERIAL_FALLS
                        colour = FALLS_COLOURS.get(tag.name.split("\\")[-1].lower(), colour)
                        texture, streak_scale = self.falls_texture(tag)
                        if texture >= 0:
                            flags &= ~MATERIAL_UNTEXTURED
                            flags |= MATERIAL_SLIDE if texture in self.slides else 0
                            scale = streak_scale
                    index = self.add_material(texture, flags, uv_scale=scale)
                    self.water_colour[index] = colour
                    self.material_by_shader[shader_datum] = index
                    return index
                if self.custom:
                    texture, opaque = self.unlit_first_map(tag)
                    if texture is not None:
                        if opaque:
                            flags &= ~MATERIAL_TRANSPARENT
                        index = self.add_material(texture, flags, shade, tint=tint)
                        self.unlit_materials.add(index)
                        self.material_by_shader[shader_datum] = index
                        return index
                elif self.unlit_chicago and group == "schi" and not any(
                        word in tag.name.split("\\")[-1].lower() for word in WATER_NAMES):
                    texture, _ = self.unlit_first_map(tag, multiplayer=True)
                    if texture is not None:
                        index = self.add_material(texture, flags, shade, tint=tint)
                        self.unlit_materials.add(index)
                        self.material_by_shader[shader_datum] = index
                        return index
                texture = self.first_map(tag)
        if texture < 0:
            flags |= MATERIAL_UNTEXTURED
        index = self.add_material(texture, flags, shade, tint=tint)
        self.material_by_shader[shader_datum] = index
        return index

    def overlay_material(self, tag, base):
        """a natural material's detail map drawn over it: (the overlay
        material, the mean of its texels -- the first pass's brightening),
        or None"""
        if not self.overlay_detail:
            return None
        f = self.fields("ShaderEnvironment")
        read = lambda field, fmt: struct.unpack(fmt, self.map.read(tag.address + f[field], struct.calcsize(fmt)))[0]
        if read("material type", "<H") not in NATURAL_MATERIAL_TYPES:
            return None
        datum = struct.unpack("<I", self.map.read(tag.address + f["primary detail map"] + 12, 4))[0]
        scale = read("primary detail map scale", "<f")
        if datum == 0xFFFFFFFF or scale <= 0:
            return None
        if datum not in self.overlay_by_bitmap:
            self.overlay_by_bitmap[datum] = self.overlay_texture(datum)
        texture, size, mean = self.overlay_by_bitmap[datum]
        if texture < 0:
            return None
        su = sv = scale
        base_tag = self.map.tag(base)
        images = bitmap_images(self.map, base_tag, self.defs) if base_tag is not None else []
        if read("diffuse flags", "<H") & 1 and images and size:
            su *= images[0].width / size[0]
            sv *= images[0].height / size[1]
        return self.add_material(texture, MATERIAL_OVERLAY, uv_scale=(su, sv)), mean

    def overlay_texture(self, bitmap_datum):
        """a detail map as an overlay's I4 texture with mipmaps, DETAIL_SIZE
        a side: the factor it darkens by, its brightest 1 (Halo's detail
        multiplies by the texel over the map's mean; here over its
        brightest, the contrast cut to keep the mean at OVERLAY_MEAN).
        Returns the texture, the image's size and the texels' mean.

        The texture picker's format for it, if it has one (overlay_choices:
        SECTION_OPTIONS): I4 32x32 or I8 64x32 with mipmaps, or I8 64x64 or
        I4 128x64 without (4 KB: no room for them)"""
        tag = self.map.tag(bitmap_datum)
        choice = self.overlay_choices.get(tag.name.lower()) if tag is not None else None
        option = choice[0] if choice else "now"
        images = bitmap_images(self.map, tag, self.defs) if tag is not None else []
        try:
            img = decode(self.map, images[0], 2 * DETAIL_SIZE if option == "overlay-i4-128x64" else DETAIL_SIZE) \
                if images else None
        except ValueError:
            img = None
        if img is None:
            return -1, None, 1.0
        fmt, mipmaps = "I4", True
        size = (DETAIL_SIZE, DETAIL_SIZE)
        if option == "overlay-i4-32x32":
            size = (32, 32)
        elif option == "overlay-i8-64x32":
            fmt, size = "I8", fit_box(img, 64, 32)
        elif option == "overlay-i8-64x64":
            fmt, size, mipmaps = "I8", (64, 64), False
        elif option == "overlay-i4-128x64":
            size, mipmaps = fit_box(img, 128, 64), False
        grey = img.convert("L").resize(size, Image.LANCZOS)
        values = list(grey.getdata())
        top = max(values) or 1
        mean = sum(values) / len(values) / top
        cut = min(1.0, (1.0 - OVERLAY_MEAN) / (1.0 - mean)) if mean < 1.0 else 1.0
        steps = 15 if fmt == "I4" else 255
        floor = OVERLAY_FLOOR_LEVEL * steps // 15
        if choice is not None and choice.dither and fmt == "I4":
            # (the picker's "more dithering": dither.py)
            stepped = dithering.dither_values([1.0 - cut * (1.0 - v / top) for v in values], size[0], steps)
            grey.putdata([int(round(max(floor, round(steps * s)) * 255 / steps)) for s in stepped])
        else:
            grey = grey.point(lambda v: int(round(max(floor, round(steps * (1.0 - cut * (1.0 - v / top)))) * 255 / steps)))
        levels = list(grey.getdata())
        index = len(self.textures)
        work_dir = self.out_dir / "tex" / f".{self.map_name}"
        work_dir.mkdir(parents=True, exist_ok=True)
        png = work_dir / f"{self.texture_prefix}o{index:02d}.png"
        grey.save(png)
        name = self.make_sprite(png, fmt, mipmaps=mipmaps)
        self.textures.append(Texture(name, size[0], size[1], (1.0, 1.0, 1.0), mipmapped=mipmaps, fmt=fmt))
        return index, (images[0].width, images[0].height), sum(levels) / len(levels) / 255.0

    def dropped_shader(self, tag):
        """a transparent level shader the N64 cannot draw: Halo's additive
        ones (light strips' glow, light cones and volumes, most of them
        black -- invisible added, a black slab blended), light volumes
        whatever their blending (is_light_volume) and glass (its first map
        the dark reflection cube): only alpha-blended generic and chicago
        shaders and water are drawn"""
        group = tag.group_name
        if is_light_volume(tag.name):
            return True
        if group in ("sotr", "schi", "scex"):
            blend = struct.unpack("<H", self.map.read(tag.address + 44, 2))[0]
            return blend != 0
        return group != "swat"

    def field_colour(self, tag):
        """a teleporter's field in the level (is_teleporter_field: Blood
        Gulch's, Damnation's, and the PC maps' entrances; Halo adds it, so
        dropped_shader drops it) as the teleporters' models draw theirs
        (models.py, energy_texture): its colour (energy_colour), drawn
        translucent (MATERIAL_BLEND: the texture's alpha at the renderer's
        ENERGY_ALPHA). (colour,
        two sided), or None: not a field, or a Custom Edition map's"""
        if self.custom or tag.group_name not in ("sotr", "schi") or not is_teleporter_field(tag.name):
            return None
        return self.energy_colour(tag), self.two_sided(tag)

    def energy_colour(self, tag):
        """a teleporter's field's colour (the colour its shader emits; the PC
        maps' chicago shader emits none: TELEPORTER_GREEN)"""
        emitted = struct.unpack("<3f", self.map.read(tag.address + self.fields("Shader")["color of emitted light"], 12))
        if max(emitted) - min(emitted) <= 0.2:
            return TELEPORTER_GREEN
        return tuple(max(0.0, min(1.0, c)) for c in emitted)

    def two_sided(self, tag):
        """a transparent generic or chicago shader's "two sided" flag"""
        struct_name, field = {"sotr": ("ShaderTransparentGeneric", "shader transparent generic flags"),
                              "schi": ("ShaderTransparentChicago", "shader transparent chicago flags")}[tag.group_name]
        return bool(self.map.read(tag.address + self.fields(struct_name)[field], 1)[0] & 4)

    def energy_texture(self, tag, colour, white=False):
        """a teleporter's field (models.py, field_colour) as its first map's
        noise (the map's alpha where it varies, else its brightness),
        stretched over 0 to 1, sliding: RGBA32 32x32, the noise in the alpha,
        the colour from the field's toward white by FIELD_PALE x the noise
        (drawn at full alpha, ENERGY_ALPHA). Halo adds it to the frame; the
        N64 blends it. Its slide is the map's (slide_rates).
        White (the level's fields, their colour on their vertices): IA16,
        the alpha the same, the intensity FIELD_PALE x the noise (the
        renderer's combiner takes the colour from the vertices' toward ENV,
        white, by it). The texture, or -1"""
        key = ("energy", tag.index, colour, white)
        if key in self.texture_by_bitmap:
            return self.texture_by_bitmap[key]
        index = -1
        noise = self.first_noise(tag)
        if noise is not None:
            out = Image.new("RGBA", (32, 32))
            base = [max(0.0, min(1.0, c)) for c in colour]
            if white:
                out.putdata([(int(round(255 * FIELD_PALE * v)),) * 3 + (int(round(255 * v)),) for v in noise])
            else:
                pale = [c + (1.0 - c) * FIELD_PALE for c in base]
                out.putdata([tuple(int(round(255 * (c + (q - c) * v))) for c, q in zip(base, pale)) +
                             (int(round(255 * v)),) for v in noise])
            brightness, self.texture_brightness = self.texture_brightness, 1.0
            try:
                index = self.write_texture(out, tag.name, fmt="IA16" if white else "RGBA32")
            finally:
                self.texture_brightness = brightness
            self.slide_rates(index, map_slide(self.map, self.defs, tag, 0), scaled=False)
        self.texture_by_bitmap[key] = index
        return index

    def first_noise(self, tag):
        """a transparent shader's first map's noise (the map's alpha where it
        varies, else its brightness), stretched over 0 to 1: 32x32 texels, or
        None"""
        found = []

        def on_dependency(t, address, f, path, group, datum):
            if group == 0x6269746D and datum != 0xFFFFFFFF and not found:  # 'bitm'
                found.append(datum)

        from .walk import Walker
        Walker(self.map, self.defs).walk(tag, on_dependency=on_dependency)
        bitmap = self.map.tag(found[0]) if found else None
        images = bitmap_images(self.map, bitmap, self.defs) if bitmap is not None else []
        try:
            img = decode(self.map, images[0], 32).convert("RGBA") if images else None
        except ValueError:
            img = None
        if img is None:
            return None
        img = img.resize((32, 32), Image.LANCZOS)
        alpha = img.getchannel("A")
        low, high = alpha.getextrema()
        noise = list((alpha if high - low > 32 else img.convert("L")).getdata())
        ordered = sorted(noise)
        lo, hi = ordered[len(ordered) // 50], ordered[-1 - len(ordered) // 50]
        span = max(1, hi - lo)
        return [max(0.0, min(1.0, (n - lo) / span)) for n in noise]

    def mask_light(self, tag):
        """a PC map's shield's light as shield_texture takes it, the white part
        in red and green, all of it in blue. Its shader (chicago) adds the
        mask, its last map, and two dust maps' sum times the mask: the mask
        alone here. 64x64, or None"""
        fields = self.fields("ShaderTransparentChicago")
        count, pointer = struct.unpack("<iI", self.map.read(tag.address + fields["maps"], 8))
        if not 1 <= count <= 4:
            return None
        last = pointer + (count - 1) * self.defs.size("ShaderTransparentChicagoMap")
        reference = self.map.read(last + self.fields("ShaderTransparentChicagoMap")["map"] + 12, 4)
        bitmap = self.map.tag(struct.unpack("<I", reference)[0])
        images = bitmap_images(self.map, bitmap, self.defs) if bitmap is not None else []
        try:
            mask = decode(self.map, images[0], 64).convert("RGB").resize((64, 64), Image.BILINEAR) if images else None
        except ValueError:
            mask = None
        if mask is None:
            return None
        out = Image.new("RGB", mask.size)
        out.putdata([(min(c), min(c), max(c)) for c in mask.getdata()])
        return out

    def shield_texture(self, tag):
        """a Covenant shield's picture (a stand's, a Jackal's), without its
        colour, which is the object's and changes (n64_shield_color): IA16
        32x32, its alpha the opacity, its intensity the way from that colour
        to white. Halo's shader (its stages evaluated: stages.py) adds, texel
        by texel, a white part and a part in the shield's colour: with that
        colour blue, red and green hold the first, blue both. Blended over a
        frame of brightness SHIELD_BEHIND the same light needs the opacity
        and the paleness below. A still picture, with one of the two noises
        that Halo slides over it to follow (moving_shield). (The PC maps'
        shader has the shape and its pale rim in its mask: mask_light.) The
        texture, or -1"""
        key = ("shield", tag.index)
        if key in self.texture_by_bitmap:
            return self.texture_by_bitmap[key]
        if tag.group_name == "sotr":
            from .stages import evaluate
            img = evaluate(self.map, self.defs, tag, 64, change_color=(0.0, 0.0, 1.0), seconds=SHIELD_SECONDS)
        else:
            img = self.mask_light(tag)
        index = -1
        if img is not None:
            shield = tag.name.lower().rsplit("\\", 1)[-1]
            least, (pale, rim) = SHIELD_LEAST[shield], SHIELD_WHITE[tag.group_name, shield]
            texels = []
            # (without its alpha, which says nothing here: Pillow would weigh
            # the colours with it)
            for r, g, b in img.convert("RGB").resize((32, 32), Image.BOX).getdata():
                opacity = min(1.0, b / 255.0 / (1.0 - SHIELD_BEHIND))
                light = min(r, g) / 255.0
                white = min(1.0, pale * (light / max(opacity, 0.001) + SHIELD_BEHIND) + rim * light)
                opacity = min(1.0, opacity / SHIELD_EDGE) * (least + (1.0 - least) * opacity)
                texels.append((int(round(255 * white)),) * 3 + (int(round(255 * opacity)),))
            out = Image.new("RGBA", (32, 32))
            out.putdata(texels)
            index = self.moving_shield(tag, out, SHIELD_MOVE[tag.group_name, shield])
        self.texture_by_bitmap[key] = index
        return index

    def moving_shield(self, tag, picture, strength):
        """a shield's texture from its picture (shield_texture): under the
        picture's 32 rows, in 8 more, the noise that the renderer slides over
        it (upload_shield), I4 32x32, from 0 to strength, a repeat as often as
        the shader's first map's. Drawn at half the size, it moves half as
        fast over the surface, and the light at one place changes about as
        fast as Halo's. (Halo's second noise slides against the first.) The
        renderer multiplies the picture's intensity by
        1 + the noise - its mean (shield_mean: the shade on the shield's
        vertices, models.py build_batches), so that on average the picture
        keeps its look; its alpha, the shape, stays. Without a noise that
        slides, the picture alone. The texture"""
        noise, slide = self.first_noise(tag), map_slide(self.map, self.defs, tag, 0)
        texels = [(p[0], p[3]) for p in picture.getdata()]
        if noise is not None and slide is not None:
            levels = [int(round(15 * strength * v)) for v in noise]
            pairs = [16 * a + b for a, b in zip(levels[0::2], levels[1::2])]
            texels += zip(pairs[0::2], pairs[1::2])
        out = Image.new("LA", (32, len(texels) // 32))
        out.putdata(texels)
        index = len(self.textures)
        work_dir = self.out_dir / "tex" / f".{self.map_name}"
        work_dir.mkdir(parents=True, exist_ok=True)
        png = work_dir / f"{self.texture_prefix}s{index:02d}.png"
        out.save(png)
        white = sum(i * a for i, a in texels[:32 * 32]) / max(1, 255 * sum(a for _, a in texels[:32 * 32]))
        # (its size, to the texture coordinates and the slide: the picture's)
        self.textures.append(Texture(self.make_sprite(png, "IA16"), 32, 32, (white,) * 3, fmt="IA16"))
        if len(texels) > 32 * 32:
            # (at most half under the noise's white: the RDP's first cycle
            # holds up to 1.5 for its second)
            self.shield_mean[index] = max(sum(levels) / len(levels), max(levels) - 7.5) / 15.0
            self.slide_rates(index, slide, scaled=False)
        return index

    def cone_texture(self, tag, v_floor=0):
        """a teleporter receiver's cone (is_teleporter_cone) as Halo adds it
        to the frame: its first map (a dust noise, sliding) times its second
        (the same dust, sliding the other way) times its last (a gradient
        up the cone: green near its foot, black at its top), its faces
        fading where they face the camera (fade when parallel). Here: RGBA32
        32x32, the gradient's colour at full
        brightness everywhere, the alpha that product (the second map read
        half a texture on, as its slide moves it against the first) times
        the gradient's brightness (drawn at full alpha, the renderer's
        ENERGY_ALPHA, as the teleporters' fields) -- the N64's blend adds as
        much colour as Halo's add where the frame behind is dark; about 6% opaque on average at its brightest height, at
        most about 22%.
        The cone's texture coordinates run over one repeat up it, from
        v_floor (models.py shader_v_floor: 1 in the receiver's model, v 1 to
        2); the gradient is read where Halo reads it there, at its own scale
        (1.05: from 0.05 of it at the cone's top, its black top wrapped under
        the cone's foot). The texture slides across
        as the first map does (its u), not up: the gradient holds the
        height. (Not drawn: that fade.) The texture, or -1"""
        key = ("cone", tag.index, v_floor)
        if key in self.texture_by_bitmap:
            return self.texture_by_bitmap[key]
        self.texture_by_bitmap[key] = -1
        f = self.fields("ShaderTransparentChicago")
        mf = self.fields("ShaderTransparentChicagoMap")
        size = self.defs.size("ShaderTransparentChicagoMap")
        count, pointer = struct.unpack("<iI", self.map.read(tag.address + f["maps"], 8))
        if count < 3:
            return -1

        def image(i, mode):
            datum = struct.unpack("<I", self.map.read(pointer + i * size + mf["map"] + 12, 4))[0]
            bitmap = self.map.tag(datum) if datum != 0xFFFFFFFF else None
            images = bitmap_images(self.map, bitmap, self.defs) if bitmap is not None else []
            try:
                img = decode(self.map, images[0], 32) if images else None
            except ValueError:
                return None
            return img.convert(mode).resize((32, 32), Image.LANCZOS) if img is not None else None

        first, second, ramp = image(0, "L"), image(1, "L"), image(count - 1, "RGB")
        if first is None or second is None or ramp is None:
            return -1
        v_scale = struct.unpack("<f", self.map.read(pointer + (count - 1) * size + mf["map v scale"], 4))[0] or 1.0
        # (the gradient's rows, each its mean: it runs up the texture's v)
        rows = [tuple(sum(ramp.getpixel((x, y))[c] for x in range(32)) / (32 * 255.0) for c in range(3))
                for y in range(32)]
        peak = max(rows, key=max)
        if max(peak) <= 0.0:
            return -1
        colour = tuple(int(round(255 * c / max(peak))) for c in peak)
        out = Image.new("RGBA", (32, 32))
        texels = []
        for y in range(32):
            # (the gradient's brightness at this row, bilinear, wrapped)
            g = ((v_floor + (y + 0.5) / 32.0) * v_scale % 1.0) * 32.0 - 0.5
            low = math.floor(g)
            w = g - low
            level = (1.0 - w) * max(rows[low % 32]) + w * max(rows[(low + 1) % 32])
            for x in range(32):
                noise = first.getpixel((x, y)) / 255.0 * second.getpixel(((x + 16) % 32, (y + 16) % 32)) / 255.0
                texels.append(colour + (min(255, int(round(255 * noise * level))),))
        out.putdata(texels)
        brightness, self.texture_brightness = self.texture_brightness, 1.0
        try:
            index = self.write_texture(out, tag.name, fmt="RGBA32")
        finally:
            self.texture_brightness = brightness
        slide = map_slide(self.map, self.defs, tag, 0)
        if slide is not None and slide[0][0]:
            self.slide_rates(index, ((slide[0][0], 0.0), slide[1]), scaled=False)
        self.texture_by_bitmap[key] = index
        return index

    def slide_rates(self, texture, slide, scaled=True):
        """a texture's slide (MATERIAL_SLIDE): map_slide's rates as the
        tile's origin moves, in SLIDE_RATE_UNITS a second -- against Halo's
        offset, a whole texture a repeat; with the map's scale not in the
        texture coordinates (scaled False: the models'), divided by it, so
        that the texture moves over the surface as fast as Halo's (a shield's
        noise, which the renderer draws at half the size: half as fast)"""
        if texture < 0 or slide is None:
            return
        (u, v), (su, sv) = slide
        size = (self.textures[texture].width, self.textures[texture].height)
        if not scaled:
            u, v = u / su, v / sv
        self.slides[texture] = tuple(max(-32767, min(32767, int(round(-rate * side * SLIDE_RATE_UNITS))))
                                     for rate, side in zip((u, v), size))

    def falls_texture(self, tag):
        """the falls' streaks (MATERIAL_FALLS): the chicago shader's first
        map after its mask that slides (else the first after it), as I8
        32x64, its brightness the texel's (FALLS_STREAK_MEAN on average:
        it multiplies the falls' colour and opacity), sliding as that map
        does. (texture, (u, v) scale) or (-1, None)"""
        f = self.fields("ShaderTransparentChicago")
        mf = self.fields("ShaderTransparentChicagoMap")
        size = self.defs.size("ShaderTransparentChicagoMap")
        count, pointer = struct.unpack("<iI", self.map.read(tag.address + f["maps"], 8))
        chosen = next((i for i in range(1, max(count, 0)) if map_slide(self.map, self.defs, tag, i)), 1)
        if chosen >= count:
            return -1, None
        datum = struct.unpack("<I", self.map.read(pointer + chosen * size + mf["map"] + 12, 4))[0]
        bitmap = self.map.tag(datum) if datum != 0xFFFFFFFF else None
        images = bitmap_images(self.map, bitmap, self.defs) if bitmap is not None else []
        try:
            img = decode(self.map, images[0], 128).convert("L") if images else None
        except ValueError:
            img = None
        if img is None:
            return -1, None
        img = img.resize((32, 64), Image.LANCZOS)
        values = list(img.getdata())
        mean = sum(values) / len(values) or 1.0
        img.putdata([min(255, int(round(v * 255 * FALLS_STREAK_MEAN / mean))) for v in values])
        brightness, self.texture_brightness = self.texture_brightness, 1.0
        try:
            index = self.write_texture(img.convert("RGBA"), bitmap.name, fmt="I8")
        finally:
            self.texture_brightness = brightness
        slide = map_slide(self.map, self.defs, tag, chosen)
        scale = struct.unpack("<2f", self.map.read(pointer + chosen * size + mf["map u scale"], 8))
        self.slide_rates(index, slide)
        return index, tuple(c or 1.0 for c in scale)

    def campaign_water(self, tag, colour):
        """a water colour as the level has it: a grey one blue in a
        campaign level (campaign_blue; CAMPAIGN_WATER_COLOUR)"""
        if not self.campaign_blue or max(colour) - min(colour) >= WATER_GREY_SPREAD:
            return colour
        return CAMPAIGN_WATERFALL_COLOUR if "waterfall" in tag.name.lower() else CAMPAIGN_WATER_COLOUR

    def chicago_water_tint(self, tag):
        """a chicago water shader's colour: its colour maps averaged, as they
        are -- WATER_SHADE stands for a water shader's reflection map, and a
        chicago shader has none. Its colour maps are the maps after the first
        where the first is a mask (alpha replicated: Damnation's and
        Timberland's waterfalls, grey), else the first alone, the shader's own
        colour (Timberland's stream: blue-grey; the grey map after it only
        varies it). In the campaign's level (campaign_blue) the maps after the
        first, x WATER_SHADE, whatever the first is: its colours as they were
        (its rivers' first map is their colour too)"""
        f = self.fields("ShaderTransparentChicago")
        mf = self.fields("ShaderTransparentChicagoMap")
        size = self.defs.size("ShaderTransparentChicagoMap")
        count, pointer, _ = struct.unpack("<iII", self.map.read(tag.address + f["maps"], 12))
        indices, shade = range(1, max(count, 0)), 1.0
        if self.campaign_blue:
            shade = WATER_SHADE
        elif count > 0 and not self.chicago_first_is_mask(tag):
            indices = range(0, 1)
        means = []
        for i in indices:
            datum = struct.unpack("<I", self.map.read(pointer + i * size + mf["map"] + 12, 4))[0]
            bitmap = self.map.tag(datum) if datum != 0xFFFFFFFF else None
            images = bitmap_images(self.map, bitmap, self.defs) if bitmap is not None else []
            try:
                img = decode(self.map, images[0], 1 << 16).convert("RGB") if images else None
            except ValueError:
                img = None
            if img is not None:
                n = img.width * img.height
                means.append([sum(channel.getdata()) / n / 255.0 for channel in img.split()])
        if not means:
            return WATER_DEFAULT_COLOUR
        colour = tuple(min(1.0, sum(m[k] for m in means) / len(means) * shade) for k in range(3))
        return colour if max(colour) > 0.02 else WATER_DEFAULT_COLOUR

    def chicago_first_is_mask(self, tag):
        """a chicago shader's first map is a mask: it has maps, and the
        first's alpha is its colour too (alpha replicate)"""
        f = self.fields("ShaderTransparentChicago")
        mf = self.fields("ShaderTransparentChicagoMap")
        count, pointer, _ = struct.unpack("<iII", self.map.read(tag.address + f["maps"], 12))
        if count <= 0:
            return False
        first_flags = struct.unpack("<H", self.map.read(pointer + mf["flags"], 2))[0]
        return bool(first_flags & CHICAGO_MAP_ALPHA_REPLICATE)

    def water_tint(self, tag):
        """a water shader's colour (MATERIAL_WATER)"""
        f = self.fields("ShaderTransparentWater")
        read = lambda field, fmt: struct.unpack(fmt, self.map.read(tag.address + f[field], struct.calcsize(fmt)))
        tints = [[c * read(view + " brightness", "<f")[0] for c in read(view + " tint color", "<3f")]
                 for view in ("view perpendicular", "view parallel")]
        colour = tuple(min(1.0, (a + b) / 2 * WATER_SHADE) for a, b in zip(*tints))
        return colour if max(colour) > 0.02 else WATER_DEFAULT_COLOUR

    def add_material(self, texture, flags, shade=1.0, terrain=None, uv_scale=(1.0, 1.0), tint=None):
        self.materials.append((texture, flags))
        self.material_shade.append(shade)
        self.material_tint.append(tuple(tint) if tint else (1.0, 1.0, 1.0))
        self.material_terrain.append(terrain)
        self.material_uv_scale.append(uv_scale)
        return len(self.materials) - 1

    def base_needs_colour(self, bitmap_datum):
        if bitmap_datum not in self.colour_by_bitmap:
            tag = self.map.tag(bitmap_datum)
            images = bitmap_images(self.map, tag, self.defs) if tag is not None else []
            try:
                img = decode(self.map, images[0], 64) if images else None
            except ValueError:
                img = None
            self.colour_by_bitmap[bitmap_datum] = img is None or needs_colour(img)
        return self.colour_by_bitmap[bitmap_datum]

    def terrain_materials(self, tag, base, span):
        """a natural terrain shader's materials (Terrain): their first,
        or None (no detail maps)"""
        f = self.fields("ShaderEnvironment")
        read = lambda field, fmt: struct.unpack(fmt, self.map.read(tag.address + f[field], struct.calcsize(fmt)))[0]
        base_tag = self.map.tag(base)
        images = bitmap_images(self.map, base_tag, self.defs) if base_tag is not None else []
        try:
            img = decode(self.map, images[0], TERRAIN_SAMPLES) if images else None
        except ValueError:
            img = None
        if img is None:
            return None
        sampler = BaseSampler(img)
        # Halo's "rescale detail maps": a detail map's scale is also in
        # base map texels to its own
        rescale = read("diffuse flags", "<H") & 1
        # (the micro detail map, for a grain chosen with it: how many times
        # it repeats across one of a detail map's)
        micro_datum = struct.unpack("<I", self.map.read(tag.address + f["micro detail map"] + 12, 4))[0]
        micro_scale = read("micro detail map scale", "<f")
        micro_size = self.bitmap_size(micro_datum) if micro_scale > 0 else None
        details = []
        for field in ("primary detail map", "secondary detail map"):
            datum = struct.unpack("<I", self.map.read(tag.address + f[field] + 12, 4))[0]
            scale = read(field + " scale", "<f")
            if datum == 0xFFFFFFFF or scale <= 0:
                details.append(None)
                continue
            micro = None
            if micro_size:
                repeats = micro_scale / scale
                detail_size = self.bitmap_size(datum)
                if rescale and detail_size:
                    repeats *= detail_size[0] / micro_size[0]
                micro = (micro_datum, round(repeats, 3))
            texture, size = self.detail_texture(datum, micro)
            if texture < 0:
                details.append(None)
                continue
            su = sv = scale
            if rescale and size:
                su *= images[0].width / size[0]
                sv *= images[0].height / size[1]
            details.append((texture, (su, sv)))
        blended = read("shader environment type", "<H") in (1, 2)
        if not blended:
            details[1] = None
        available = [d for d in details if d is not None]
        if not available:
            return None
        terrain = Terrain(sampler, [])
        flags = MATERIAL_DETAIL
        terrain.tint = self.detail_tint(tag, blended)
        if self.colour_tiles:
            flags |= MATERIAL_TILED
            terrain.image = decode(self.map, images[0], 1 << 16).convert("RGBA")
        for d in (details[0] or available[0], details[1] or available[0]):
            terrain.variants.append(self.add_material(d[0], flags, terrain=terrain, uv_scale=d[1]))
        return terrain.variants[0]

    def detail_tint(self, tag, blended):
        """what a terrain shader's detail maps do to its base map's colour on
        average, Halo's functions over each map's mean colour: (primary,
        secondary, micro), each (multiplier, addend) per channel -- the
        primary where the base map's alpha is high, the secondary where low
        (the primary's where the shader is not blended). Blood Gulch's grass
        detail is green, (0.22, 0.39, 0.16): twice it greens and darkens the
        grass; its sand and micro details brighten by 0.93 and 1.21. The
        tiles take this (terrain_tiles.py), the detail texture drawn over
        them only its grain (detail_texture: about its own mean)"""
        f = self.fields("ShaderEnvironment")
        read = lambda field, fmt: struct.unpack(fmt, self.map.read(tag.address + f[field], struct.calcsize(fmt)))[0]

        def effect(field, function):
            datum = struct.unpack("<I", self.map.read(tag.address + f[field] + 12, 4))[0]
            detail = self.map.tag(datum) if datum != 0xFFFFFFFF else None
            images = bitmap_images(self.map, detail, self.defs) if detail is not None else []
            try:
                img = decode(self.map, images[0], 1 << 16).convert("RGB") if images else None
            except ValueError:
                img = None
            if img is None:
                return None
            n = img.width * img.height
            mean = [sum(channel.getdata()) / n / 255.0 for channel in img.split()]
            # Halo's detail functions: double/biased multiply, multiply,
            # double/biased add
            if function == 0:
                return [2.0 * m for m in mean], [0.0, 0.0, 0.0]
            if function == 1:
                return mean, [0.0, 0.0, 0.0]
            return [1.0, 1.0, 1.0], [2.0 * m - 1.0 for m in mean]
        identity = ([1.0, 1.0, 1.0], [0.0, 0.0, 0.0])
        function = read("detail map function", "<H")
        primary = effect("primary detail map", function)
        secondary = effect("secondary detail map", function) if blended else None
        micro = effect("micro detail map", read("micro detail map function", "<H"))
        primary = primary or secondary or identity
        return primary, secondary or primary, micro or identity

    def detailed(self, tag, colour):
        """an environment shader's base map colour with its detail maps' average"""
        shader = Terrain(None, [])
        shader.tint = self.detail_tint(tag, False)
        return shader.tinted([*colour, 1.0])

    def wall_colours(self, tag, base):
        """an environment shader's base map's mean colour, and what a light
        of 1 shows of it in Halo: its detail functions over the maps' mean
        colours (detail_tint); None where the map cannot be read"""
        f = self.fields("ShaderEnvironment")
        kind = struct.unpack("<H", self.map.read(tag.address + f["shader environment type"], 2))[0]
        base_tag = self.map.tag(base)
        images = bitmap_images(self.map, base_tag, self.defs) if base_tag is not None else []
        try:
            img = decode(self.map, images[0], 64).convert("RGBA") if images else None
        except ValueError:
            img = None
        if img is None:
            return None
        n = img.width * img.height
        mean = [max(1.0, sum(channel.getdata()) / n) / 255.0 for channel in img.split()]
        terrain = Terrain(None, [])
        terrain.tint = self.detail_tint(tag, kind in (1, 2))
        return mean, terrain.tinted(mean)

    def detail_factor(self, tag, base):
        """an environment shader's brightness as Halo has it, over the
        doubled texture x light of the N64's level, per channel
        (wall_colours); a shader without a detail map leaves texture x light
        as it is. As far as the map takes it (DETAIL_LIGHT); None where the
        map cannot be read"""
        colours = self.wall_colours(tag, base)
        return colours and [(max(0.0, c) / m / 2.0) ** self.detail_light for m, c in zip(*colours)]

    def detail_texture(self, bitmap_datum, micro=None):
        """a detail map as an I4 texture with mipmaps, DETAIL_SIZE a side,
        about grey: the renderer draws light x (0.5 + texel), so a texel
        of 0.5 leaves the base map's colour as it is; Halo's detail maps
        multiply by twice the texel (biased), here over the map's mean,
        the base map's colour unchanged on average. Returns the texture and
        the original image's size.

        The texture picker's grain for it, if it has one (grain_choices:
        SECTION_OPTIONS), instead: I4 64x64, I8 32x32 or 64x32, or I4
        64x64 with the shader's micro detail map multiplied in (micro: its
        bitmap and how many times it repeats across one of the detail's) --
        without mipmaps beside a colour tile (colour_tiles: the tile takes
        the rest of TMEM, the grain drawn whole), with them elsewhere"""
        tag = self.map.tag(bitmap_datum)
        choice = self.grain_choices.get(tag.name.lower()) if tag is not None else None
        option = choice.option if choice else "now"
        # (the picker's "more dithering", on the 16-grey ones: dither.py)
        dither = choice is not None and choice.dither
        if option != "grain-i4-64x64-micro":
            micro = None
        key = bitmap_datum if option == "now" and not dither else (bitmap_datum, option, micro, dither)
        if key in self.detail_by_bitmap:
            return self.detail_by_bitmap[key]
        result = (-1, None)
        images = bitmap_images(self.map, tag, self.defs) if tag is not None else []
        try:
            img = decode(self.map, images[0], DETAIL_SIZE) if images else None
        except ValueError:
            img = None
        if img is not None and option == "now":
            grey = img.convert("L").resize((DETAIL_SIZE, DETAIL_SIZE), Image.LANCZOS)
            mean = sum(grey.getdata()) / (DETAIL_SIZE * DETAIL_SIZE) or 1.0
            if dither:
                grain = dithering.dither_values([max(0.0, min(1.0, v / mean - 0.5)) for v in grey.getdata()],
                                                DETAIL_SIZE, 15)
                grey.putdata([int(round(g * 15)) * 17 for g in grain])
            else:
                grey = grey.point(lambda v: int(round(round(max(0.0, min(1.0, v / mean - 0.5)) * 15) * 17)))
            index = len(self.textures)
            work_dir = self.out_dir / "tex" / f".{self.map_name}"
            work_dir.mkdir(parents=True, exist_ok=True)
            png = work_dir / f"{self.texture_prefix}d{index:02d}.png"
            grey.save(png)
            name = self.make_sprite(png, "I4", mipmaps=True)
            self.textures.append(Texture(name, DETAIL_SIZE, DETAIL_SIZE, (0.5, 0.5, 0.5), mipmapped=True, fmt="I4"))
            result = (index, (images[0].width, images[0].height))
        elif img is not None:
            fmt = "I8" if option.startswith("grain-i8") else "I4"
            size = (32, 32) if option == "grain-i8-32x32" else fit_box(img, 64, 32) if option == "grain-i8-64x32" \
                else (64, 64)
            grey = img.convert("L").resize(size, Image.LANCZOS)
            values = list(grey.getdata())
            mean = sum(values) / len(values) or 1.0
            grain = [max(0.0, min(1.0, v / mean - 0.5)) for v in values]
            if micro is not None:
                grain = self.with_micro(grain, size, *micro)
            levels = 255 if fmt == "I8" else 15
            if dither and fmt == "I4":
                grain = dithering.dither_values(grain, size[0], levels)
            grey = Image.new("L", size)
            grey.putdata([int(round(round(g * levels) * 255 / levels)) for g in grain])
            index = len(self.textures)
            work_dir = self.out_dir / "tex" / f".{self.map_name}"
            work_dir.mkdir(parents=True, exist_ok=True)
            png = work_dir / f"{self.texture_prefix}d{index:02d}.png"
            grey.save(png)
            mipmapped = not self.colour_tiles
            name = self.make_sprite(png, fmt, mipmaps=mipmapped)
            self.textures.append(Texture(name, size[0], size[1], (0.5, 0.5, 0.5), mipmapped=mipmapped, fmt=fmt))
            result = (index, (images[0].width, images[0].height))
        self.detail_by_bitmap[key] = result
        return result

    def with_micro(self, grain, size, micro_datum, repeats):
        """a grain (0..1 about 0.5, the renderer's 0.5 + texel) with a micro
        detail map's multiplied in: the micro map about its mean, repeating
        repeats times (1-8) across the grain"""
        tag = self.map.tag(micro_datum)
        images = bitmap_images(self.map, tag, self.defs) if tag is not None else []
        try:
            img = decode(self.map, images[0], DETAIL_SIZE) if images else None
        except ValueError:
            img = None
        if img is None:
            return grain
        k = max(1, min(8, round(repeats)))
        w, h = size
        side_w, side_h = max(4, w // k), max(4, h // k)
        micro = img.convert("L").resize((side_w, side_h), Image.LANCZOS)
        values = list(micro.getdata())
        mean = sum(values) / len(values) or 1.0
        return [max(0.0, min(1.0, (0.5 + g) * values[(y % side_h) * side_w + x % side_w] / mean - 0.5))
                for (y, x), g in zip(((y, x) for y in range(h) for x in range(w)), grain)]

    def bitmap_size(self, bitmap_datum):
        """a bitmap's first image's size, or None"""
        tag = self.map.tag(bitmap_datum) if bitmap_datum != 0xFFFFFFFF else None
        images = bitmap_images(self.map, tag, self.defs) if tag is not None else []
        return (images[0].width, images[0].height) if images else None

    def triangle_material(self, material, triangle):
        """a terrain triangle's material: the detail map its base map's
        alpha picks (Halo's blend: primary where high)"""
        terrain = self.material_terrain[material]
        if terrain is None or terrain.variants[0] == terrain.variants[1]:
            return material
        alpha = sum(terrain.sampler.sample(v[2])[3] for v in triangle) / 3
        return terrain.variants[0] if alpha >= 0.5 else terrain.variants[1]

    def shader_spans(self, bsp_tag):
        """each environment shader's base map repeat in world units (area
        over texture coordinate area, the BSP's surfaces of it)"""
        x = self.map
        bo = self.fields("ScenarioStructureBSP")
        lo = self.fields("ScenarioStructureBSPLightmap")
        mo = self.fields("ScenarioStructureBSPMaterial")
        base = bsp_tag.address
        surfaces_count, surfaces_ptr = struct.unpack("<iI", x.read(base + bo["surfaces"], 8))
        surfaces = [struct.unpack("<hhh", x.read(surfaces_ptr + i * 6, 6)) for i in range(surfaces_count)]
        lightmap_count, lightmap_ptr = struct.unpack("<iI", x.read(base + bo["lightmaps"], 8))
        lsize, msize = self.defs.size("ScenarioStructureBSPLightmap"), self.defs.size("ScenarioStructureBSPMaterial")
        areas = {}
        for li in range(lightmap_count):
            mc, mp = struct.unpack("<iI", x.read(lightmap_ptr + li * lsize + lo["materials"], 8))
            for mi in range(mc):
                raw = x.read(mp + mi * msize, msize)
                shader_datum = struct.unpack_from("<I", raw, mo["shader"] + 12)[0]
                first, count = struct.unpack_from("<ii", raw, mo["surfaces"])
                rv_count = struct.unpack_from("<I", raw, mo["rendered vertices count"])[0]
                cv_ptr = struct.unpack_from("<iIIII", raw, mo["compressed vertices"])[3]
                if count <= 0 or rv_count == 0 or not cv_ptr:
                    continue
                data = x.read(cv_ptr, rv_count * 32)
                verts = [struct.unpack_from("<3f12x2f", data, v * 32) for v in range(rv_count)]
                world = uv = 0.0
                for si in range(first, first + count):
                    a, b, c = (verts[i] for i in surfaces[si])
                    e1 = [b[k] - a[k] for k in range(3)]
                    e2 = [c[k] - a[k] for k in range(3)]
                    cross = (e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0])
                    world += math.sqrt(sum(k * k for k in cross)) / 2
                    uv += abs((b[3] - a[3]) * (c[4] - a[4]) - (c[3] - a[3]) * (b[4] - a[4])) / 2
                total = areas.setdefault(shader_datum, [0.0, 0.0])
                total[0] += world
                total[1] += uv
        return {datum: math.sqrt(w / u) for datum, (w, u) in areas.items() if w > 0 and u > 0}

    def first_map(self, tag):
        """the first bitmap any dependency of the shader names"""
        found = []

        def on_dependency(t, address, f, path, group, datum):
            if group == 0x6269746D and datum != 0xFFFFFFFF and not found:  # 'bitm'
                found.append(datum)

        from .walk import Walker
        Walker(self.map, self.defs).walk(tag, on_dependency=on_dependency)
        if not found:
            return -1
        # (the texture picker's full colour for it, or its 16 colours dithered
        # more; a transparent texture keeps its colour, so a grey choice is not
        # taken)
        choice = self.texture_choice(found[0])
        if choice is not None and choice.option == "colour-32x64":
            return self.texture(found[0], fmt="RGBA16", box=(64, 32))
        return self.texture(found[0], dither=choice is not None and choice.option == "ci4-64x64" and choice.dither)

    def unlit_first_map(self, tag, multiplayer=False):
        """a Custom Edition level's transparent shader (an alpha-blended
        generic, chicago or chicago extended one: those dropped_shader
        keeps): (texture, opaque), or (None, False).

        The texture is the shader's first map as it is, not doubled as the
        lit textures are: Halo draws these shaders unlit, and build gives
        their vertices white. (Lit, they took the lightmap's material
        summary, black for a surface the lightmapper leaves out: Rainbow
        Road's road was black.)

        opaque: the map has no transparent texel. The N64 drew such a
        surface whole already; it is now drawn in the opaque pass, with
        depth writes.

        (None, False), and so the converter's old drawing, where there is
        no colour to show: no map, one that cannot be decoded, or one white
        and opaque everywhere. That is the preparation's stand-in
        (ce_prepare.py) for a bitmap only Custom Edition's bitmaps.map has
        (No Remorse's surf; surfaces on Area 53, H2 Zanzibar and
        Hydrolysis): unlit, it would be a white slab. A map that is really
        white everywhere is left as it was too.

        multiplayer (a multiplayer level's unlit_chicago), where there is no
        stand-in: a map white everywhere is drawn white, and a map whose
        alpha is soft is an IA8 texture of that alpha, x UNLIT_SOFT_ALPHA,
        its colour (by its alpha) on the vertices (unlit_colour)."""
        found = []

        def on_dependency(t, address, f, path, group, datum):
            if group == 0x6269746D and datum != 0xFFFFFFFF and not found:  # 'bitm'
                found.append(datum)

        from .walk import Walker
        Walker(self.map, self.defs).walk(tag, on_dependency=on_dependency)
        if not found:
            return None, False
        key = ("unlit", found[0], multiplayer)
        if key not in self.texture_by_bitmap:
            bitmap = self.map.tag(found[0])
            images = bitmap_images(self.map, bitmap, self.defs) if bitmap is not None else []
            try:
                img = decode(self.map, images[0], 64) if images else None
            except ValueError:
                img = None
            if img is not None:
                img = img.convert("RGBA")
            # (white and opaque everywhere: the stand-in -- or a map that is
            # really white everywhere, left as it was too)
            if img is None or (not multiplayer and all(low >= 255 for low, _ in img.getextrema())):
                self.texture_by_bitmap[key] = (None, False)
            elif multiplayer and any(0 < a < 255 for a in img.getchannel("A").getdata()):
                # (a soft alpha: UNLIT_SOFT_ALPHA)
                alpha = img.getchannel("A")
                weights = list(alpha.getdata())
                total = sum(weights) or 1
                colour = tuple(sum(c * w for c, w in zip(channel.getdata(), weights)) / total / 255.0
                               for channel in img.split()[:3])
                soft = Image.new("RGBA", img.size, (255, 255, 255, 0))
                soft.putalpha(alpha.point(lambda a: int(round(a * UNLIT_SOFT_ALPHA))))
                brightness, self.texture_brightness = self.texture_brightness, 1.0
                try:
                    index = self.write_texture(soft, bitmap.name, fmt="IA8", box=UNLIT_SOFT_BOX)
                finally:
                    self.texture_brightness = brightness
                self.unlit_colour[index] = colour
                self.texture_by_bitmap[key] = (index, False)
            else:
                opaque = img.getchannel("A").getextrema()[0] >= 255
                choice = self.texture_choice(found[0])
                fmt, box = ("RGBA16", (64, 32)) if choice is not None and choice.option == "colour-32x64" else (None, None)
                dither = choice is not None and choice.option == "ci4-64x64" and choice.dither
                brightness, self.texture_brightness = self.texture_brightness, 1.0
                try:
                    index = self.write_texture(img, bitmap.name, fmt=fmt, box=box, dither=dither)
                finally:
                    self.texture_brightness = brightness
                self.texture_by_bitmap[key] = (index, opaque)
        return self.texture_by_bitmap[key]

    # ---------- geometry

    def build(self, bsp_tag):
        x = self.map
        bo = self.fields("ScenarioStructureBSP")
        lo = self.fields("ScenarioStructureBSPLightmap")
        mo = self.fields("ScenarioStructureBSPMaterial")
        co = self.fields("ScenarioStructureBSPCluster")
        base = bsp_tag.address
        surfaces_count, surfaces_ptr = struct.unpack("<iI", x.read(base + bo["surfaces"], 8))
        surfaces = [struct.unpack("<hhh", x.read(surfaces_ptr + i * 6, 6)) for i in range(surfaces_count)]

        if self.terrain_detail and not self.shader_span:
            self.shader_span = self.shader_spans(bsp_tag)
        # every surface (triangle) with its world vertices, uvs, colours and material
        surface_info = [None] * surfaces_count
        # split decisions by edge (its two ends' positions), shared by the
        # triangles on both sides so that no crack opens between them
        self.edge_splits = {}
        self.midpoints = {}
        lightmap_count, lightmap_ptr = struct.unpack("<iI", x.read(base + bo["lightmaps"], 8))
        lsize, msize = self.defs.size("ScenarioStructureBSPLightmap"), self.defs.size("ScenarioStructureBSPMaterial")
        lightmap_pages = self.lightmap_pages(bsp_tag, bo)
        for li in range(lightmap_count):
            la = lightmap_ptr + li * lsize
            page_index = struct.unpack("<h", x.read(la + lo["bitmap"], 2))[0]
            page = lightmap_pages[page_index] if 0 <= page_index < len(lightmap_pages) else None
            mc, mp = struct.unpack("<iI", x.read(la + lo["materials"], 8))
            for mi in range(mc):
                ma = mp + mi * msize
                raw = x.read(ma, msize)
                shader_datum = struct.unpack_from("<I", raw, mo["shader"] + 12)[0]
                first, count = struct.unpack_from("<ii", raw, mo["surfaces"])
                rv_count = struct.unpack_from("<I", raw, mo["rendered vertices count"])[0]
                ambient = struct.unpack_from("<3f", raw, mo["ambient color"])
                light_count = struct.unpack_from("<h", raw, mo["distant light count"])[0]
                lights = [(struct.unpack_from("<3f", raw, mo["distant light 0 color"]),
                           struct.unpack_from("<3f", raw, mo["distant light 0 direction"])),
                          (struct.unpack_from("<3f", raw, mo["distant light 1 color"]),
                           struct.unpack_from("<3f", raw, mo["distant light 1 direction"]))][:max(0, light_count)]
                cv_size, _, _, cv_ptr, _ = struct.unpack_from("<iIIII", raw, mo["compressed vertices"])
                if count <= 0 or rv_count == 0 or not cv_ptr:
                    continue
                material = self.material(shader_datum)
                if material in self.dropped:
                    continue
                # (the map's light tint on its natural materials alone)
                self.tint = self.light_tint if self.light_tint and self.natural_shader(shader_datum) else None
                verts = []
                same_vertex = {}
                data = x.read(cv_ptr, rv_count * 32)
                # the lightmap's texture coordinates follow the rendered
                # vertices: a compressed normal and u, v over 32767
                lv_count = struct.unpack_from("<I", raw, mo["lightmap vertices count"])[0]
                lightmap_uvs = []
                if page is not None and lv_count >= rv_count:
                    lv_data = x.read(cv_ptr + rv_count * 32, rv_count * 8)
                    lightmap_uvs = [struct.unpack_from("<Ihh", lv_data, v * 8)[1:] for v in range(rv_count)]
                    towards = [unpack_normal(struct.unpack_from("<I", lv_data, v * 8)[0]) for v in range(rv_count)]
                for v in range(rv_count):
                    px, py, pz, normal, binormal, tangent, u, vv = struct.unpack_from("<3fIII2f", data, v * 32)
                    n = unpack_normal(normal)
                    color = None
                    if lightmap_uvs:
                        lu, lv = lightmap_uvs[v]
                        color = self.light(page, lu / 32767.0, lv / 32767.0)
                    if color is None:
                        # no lightmap: the material's lighting summary
                        color = list(ambient)
                        for (lc, ld) in lights:
                            d = -(n[0] * ld[0] + n[1] * ld[1] + n[2] * ld[2])
                            if d > 0:
                                color = [c + l * d for c, l in zip(color, lc)]
                        if self.tint:
                            color = [c * t for c, t in zip(color, self.tint)]
                    lightmap = (page, lightmap_uvs[v][0] / 32767.0, lightmap_uvs[v][1] / 32767.0) if lightmap_uvs else None
                    if material in self.water_colour:
                        # water: its flat colour, never split by light
                        color, lightmap = list(self.water_colour[material]), None
                    elif material in self.unlit_materials:
                        # (a Custom Edition level's transparent shader: unlit,
                        # its texture as it is -- unlit_first_map; a soft
                        # map's colour on the vertices, unlit_colour)
                        color = list(self.unlit_colour.get(self.materials[material][0], (1.0, 1.0, 1.0)))
                        lightmap = None
                    vertex =((px, py, pz), n, (u, vv), tuple(min(1.0, max(0.0, c)) for c in color), lightmap)
                    # the same vertex twice (position, texture coordinate,
                    # light): one, so that batches share it
                    key = (tuple(round(c, 4) for c in vertex[0]), tuple(round(c, 5) for c in vertex[2]),
                           tuple(round(c, 5) for c in lightmap[1:]) if lightmap else None)
                    verts.append(same_vertex.setdefault(key, vertex))
                    if lightmap:
                        self.directions[id(verts[-1])] = level_light.direction(verts[-1][1], towards[v])
                self.split_terrain = self.material_terrain[material]
                if self.materials[material][1] & MATERIAL_TILED:
                    self.split_terrain = None
                for s in range(first, first + count):
                    a, b, c = surfaces[s]
                    # Halo's front faces wind clockwise (Direct3D), tiny3d's
                    # counter-clockwise
                    triangles = self.split_by_lightmap((verts[a], verts[c], verts[b]))
                    surface_info[s] = [(self.triangle_material(material, t),) + t for t in triangles]
                self.split_terrain = None
                self.tint = self.light_tint

        # clusters: their surfaces (surface indices), batched per material
        cluster_count, cluster_ptr = struct.unpack("<iI", x.read(base + bo["clusters"], 8))
        csize = self.defs.size("ScenarioStructureBSPCluster")
        listed = []
        so = self.fields("ScenarioStructureBSPSubcluster")
        ssize = self.defs.size("ScenarioStructureBSPSubcluster")
        for ci in range(cluster_count):
            ca = cluster_ptr + ci * csize
            ic, ip = struct.unpack("<iI", x.read(ca + co["surface indices"], 8))
            indices = list(struct.unpack(f"<{ic}i", x.read(ip, 4 * ic))) if ic > 0 else []
            # the Xbox's maps list a cluster's surfaces by subcluster
            sc, sp = struct.unpack("<iI", x.read(ca + co["subclusters"], 8))
            for si in range(max(sc, 0)):
                sic, sip = struct.unpack("<iI", x.read(sp + si * ssize + so["surface indices"], 8))
                if sic > 0:
                    indices += struct.unpack(f"<{sic}i", x.read(sip, 4 * sic))
            seen = set()
            members = []
            for i in indices:
                if 0 <= i < surfaces_count and surface_info[i] and i not in seen:
                    seen.add(i)
                    members.append(i)
            listed.append(members)
        # (kept for fix_panels: which views draw a surface)
        self.pvs = (self.cluster_pvs(bsp_tag, bo, cluster_count), cluster_count)
        return self.surface_homes(listed, self.pvs[0], surfaces_count, surface_info), surface_info

    def cluster_pvs(self, bsp_tag, bo, cluster_count):
        """the BSP's potentially visible sets: visible(eye, cluster), or None"""
        size, _, _, pointer, _ = struct.unpack("<iIIII", self.map.read(bsp_tag.address + bo["cluster data"], 20))
        words = (cluster_count + 31) // 32
        if cluster_count <= 0 or not pointer or size < cluster_count * words * 4:
            return None
        data = self.map.read(pointer, cluster_count * words * 4)

        def visible(eye, cluster):
            word = struct.unpack_from("<I", data, (eye * words + (cluster >> 5)) * 4)[0]
            return (word >> (cluster & 31)) & 1
        return visible

    def surface_homes(self, listed, visible, surfaces_count, surface_info):
        """each BSP cluster's surfaces for the level file: [(surfaces, the BSP
        clusters whose visibility draws them)]. A surface several clusters
        list (where it crosses between them) goes to one of them that every
        eye seeing any of them sees too; if none is, to a group of its own
        drawn when any of them is visible -- given to the first that listed it,
        it was not drawn from where the potentially visible set has another
        of them and not that one: holes in Sidewinder's ground and cliffs
        (188 surfaces; Blood Gulch 75). Surfaces no cluster lists (rare): a
        last group drawn always"""
        owners = {}
        for ci, members in enumerate(listed):
            for i in members:
                owners.setdefault(i, []).append(ci)
        count = len(listed)
        out = [([], (ci,)) for ci in range(count)]
        groups = {}

        def covers(home, owned):
            return all(visible(eye, home) or not any(visible(eye, o) for o in owned) for eye in range(count))
        placed = set()
        for members in listed:
            for i in members:
                if i in placed:
                    continue
                placed.add(i)
                owned = owners[i]
                if len(owned) == 1 or visible is None:
                    out[owned[0]][0].append(i)
                    continue
                home = next((o for o in owned if covers(o, owned)), None)
                if home is not None:
                    out[home][0].append(i)
                else:
                    groups.setdefault(tuple(owned), []).append(i)
        for owned, members in groups.items():
            out.append((members, owned))
        leftover = [i for i in range(surfaces_count) if surface_info[i] and i not in placed]
        if leftover:
            out.append((leftover, ()))
        return out

    def fit_detail_scales(self, surface_info):
        """halves a detail map's scale until every triangle of it fits a
        batch's coordinates (GREYSCALE_UV_EXTENT, less one repeat): Blood
        Gulch's sand repeats every 1.4 units, its triangles span 14. (A
        detail or overlay texture the texture picker made wider than
        DETAIL_SIZE counts at its own size)"""
        widest = {}
        for triangles in surface_info:
            for t in triangles or ():
                material = t[0]
                if material in self.overlay_of:
                    material = self.overlay_of[material]
                if self.material_uv_scale[material] == (1.0, 1.0):
                    continue
                for k in range(2):
                    values = [v[2][k] for v in t[1:]]
                    widest[(material, k)] = max(widest.get((material, k), 0.0), max(values) - min(values))
        for material, scale in enumerate(self.material_uv_scale):
            if scale == (1.0, 1.0):
                continue
            texture = self.materials[material][0]
            side = max(DETAIL_SIZE, self.textures[texture].width, self.textures[texture].height) if texture >= 0 \
                else DETAIL_SIZE
            # (as many repeats as a DETAIL_SIZE texture's: a triangle's
            # coordinates centred, within +-6.5 repeats, 832 texels at 128)
            limit = (GREYSCALE_UV_EXTENT - DETAIL_SIZE) * side / DETAIL_SIZE
            su, sv = scale
            while max(widest.get((material, 0), 0.0) * su, widest.get((material, 1), 0.0) * sv) * side > limit:
                su, sv = su / 2, sv / 2
            if (su, sv) != scale and side > DETAIL_SIZE:
                print(f"{self.map_name}: {self.textures[texture].name}: detail scale halved to fit (its {side} texels)")
            if (su, sv) != scale and texture in self.slides:
                # (a sliding texture -- the falls' streaks, slide_rates --
                # spread wider: its slide slowed as much, to move over the
                # surface as fast as before)
                self.slides[texture] = tuple(int(round(rate * new / old))
                                             for rate, new, old in zip(self.slides[texture], (su, sv), scale))
                print(f"{self.map_name}: {self.textures[texture].name}: a sliding texture's scale halved to fit: "
                      f"{scale} -> {(su, sv)}, its slide {self.slides[texture]}")
            self.material_uv_scale[material] = (su, sv)

    def split_by_lightmap(self, triangle, depth=0):
        """a level triangle (three vertices) split where the lightmap changes
        across it, as a list of triangles"""
        if depth >= self.split_depth:
            return [triangle]
        split = []
        seen = 1.0
        if self.mist and self.mist.holds(triangle):
            seen -= self.mist.share(sum(v[0][2] for v in triangle) / 3)
        for i in range(3):
            p, q = triangle[i], triangle[(i + 1) % 3]
            key = tuple(sorted((tuple(round(c, 4) for c in p[0]), tuple(round(c, 4) for c in q[0]))))
            decision = self.edge_splits.get(key)
            if decision is None:
                decision = self.edge_wants_split(p, q, seen)
                self.edge_splits[key] = decision
            split.append(decision)
        if not any(split):
            return [triangle]
        a, b, c = triangle
        mab = self.midpoint(a, b) if split[0] else None
        mbc = self.midpoint(b, c) if split[1] else None
        mca = self.midpoint(c, a) if split[2] else None
        count = sum(split)
        if count == 3:
            children = [(a, mab, mca), (mab, b, mbc), (mca, mbc, c), (mab, mbc, mca)]
        elif count == 1:
            if mab:
                children = [(a, mab, c), (mab, b, c)]
            elif mbc:
                children = [(a, b, mbc), (a, mbc, c)]
            else:
                children = [(a, b, mca), (mca, b, c)]
        else:
            # two edges: the corner between them, and the rest in two
            if not mab:
                children = [(c, mca, mbc), (a, b, mbc), (a, mbc, mca)]
            elif not mbc:
                children = [(a, mab, mca), (b, c, mca), (b, mca, mab)]
            else:
                children = [(b, mbc, mab), (c, a, mab), (c, mab, mbc)]
        out = []
        for child in children:
            out.extend(self.split_by_lightmap(child, depth + 1))
        return out

    def edge_wants_split(self, p, q, seen=1.0):
        return self.lightmap_wants_split(p, q, seen) or self.terrain_wants_split(p, q)

    def terrain_wants_split(self, p, q):
        """a terrain edge across which the base map's colour changes"""
        terrain = self.split_terrain
        if terrain is None:
            return False
        if math.hypot(p[2][0] - q[2][0], p[2][1] - q[2][1]) * TERRAIN_SAMPLES <= 1.5:
            return False
        a, b = terrain.sampler.sample(p[2]), terrain.sampler.sample(q[2])
        middle = terrain.sampler.sample(((p[2][0] + q[2][0]) / 2, (p[2][1] + q[2][1]) / 2))
        return max(abs(m - (x + y) / 2) for m, x, y in zip(middle[:3], a[:3], b[:3])) > TERRAIN_SPLIT_DIFFERENCE

    def lightmap_wants_split(self, p, q, seen=1.0):
        """a level edge across which the light changes; seen, how much of the
        light shows (less in the map's mist)"""
        if p[4] is None or q[4] is None or p[4][0] is not q[4][0]:
            return False
        page, pu, pv = p[4]
        _, qu, qv = q[4]
        width, height, _ = page
        if math.hypot((pu - qu) * width, (pv - qv) * height) <= LIGHTMAP_SPLIT_TEXELS:
            return False
        middle = self.light(page, (pu + qu) / 2, (pv + qv) / 2)
        if middle is None:
            return False
        return max(abs(m - (a + b) / 2) for m, a, b in zip(middle, p[3], q[3])) * seen > LIGHTMAP_SPLIT_DIFFERENCE

    def midpoint(self, p, q):
        """the vertex halfway along p-q (one per edge and side), lit from the
        lightmap there"""
        key = (id(p), id(q)) if id(p) < id(q) else (id(q), id(p))
        vertex = self.midpoints.get(key)
        if vertex is None:
            position = tuple((a + b) / 2 for a, b in zip(p[0], q[0]))
            n = [a + b for a, b in zip(p[1], q[1])]
            length = math.sqrt(sum(c * c for c in n)) or 1.0
            uv = ((p[2][0] + q[2][0]) / 2, (p[2][1] + q[2][1]) / 2)
            lightmap = None
            color = tuple((a + b) / 2 for a, b in zip(p[3], q[3]))
            if p[4] is not None and q[4] is not None and p[4][0] is q[4][0]:
                lightmap = (p[4][0], (p[4][1] + q[4][1]) / 2, (p[4][2] + q[4][2]) / 2)
                sampled = self.light(lightmap[0], lightmap[1], lightmap[2])
                if sampled is not None:
                    color = tuple(min(1.0, max(0.0, c)) for c in sampled)
            vertex = (position, tuple(c / length for c in n), uv, color, lightmap)
            self.midpoints[key] = vertex
            if lightmap:
                self.directions[id(vertex)] = tuple(
                    (a + b) / 2 for a, b in zip(self.directions[id(p)], self.directions[id(q)]))
        return vertex

    def light(self, page, u, v):
        """the lightmap's colour around (u, v) (sample_lightmap), times the
        map's light tint on a natural material (LIGHT_TINTS, self.tint); None
        where there is none"""
        color = sample_lightmap(page, u, v)
        if color is None or not self.tint:
            return color
        return [c * t for c, t in zip(color, self.tint)]

    def natural_shader(self, shader_datum):
        """whether a level shader is an environment shader of a natural
        material type (NATURAL_MATERIAL_TYPES: dirt, sand, stone, snow, wood,
        leaves, ice)"""
        tag = self.map.tag(shader_datum)
        if tag is None or tag.group_name != "senv":
            return False
        f = self.fields("ShaderEnvironment")
        return struct.unpack("<H", self.map.read(tag.address + f["material type"], 2))[0] in NATURAL_MATERIAL_TYPES

    def lightmap_pages(self, bsp_tag, bo):
        """the BSP's lightmap bitmap: each page as (width, height, pixels)"""
        datum = struct.unpack("<I", self.map.read(bsp_tag.address + bo["lightmaps bitmap"] + 12, 4))[0]
        tag = self.map.tag(datum)
        pages = []
        if tag is None:
            return pages
        for image in bitmap_images(self.map, tag, self.defs):
            try:
                img = decode(self.map, image, 4096).convert("RGB")
            except ValueError:
                pages.append(None)
                continue
            pages.append((img.width, img.height, list(img.getdata())))
        return pages

    def batches(self, triangles):
        """splits (material, v0, v1, v2) triangles of one material into
        batches of at most 70 vertices with a bounded uv extent. A batch
        grows from a triangle by the triangle that adds the fewest new
        vertices: the RSP transforms every vertex a batch loads, and a
        compact batch is left out whole when it is out of view"""
        out = []
        material = triangles[0][0] if triangles else 0
        texture, _ = self.materials[material]
        size = (self.textures[texture].width, self.textures[texture].height) if texture >= 0 else (32, 32)
        size = self.material_size.get(material, size)
        uv_limit = GREYSCALE_UV_EXTENT if self.greyscale else MAXIMUM_UV_EXTENT
        scale = self.material_uv_scale[material]
        # (a material with an overlay: its batches are the overlay's too,
        # in the overlay's coordinates, the larger)
        if material in self.overlay_of:
            overlay_scale = self.material_uv_scale[self.overlay_of[material]]
            scale = (max(scale[0], overlay_scale[0]), max(scale[1], overlay_scale[1]))
            # (and its texels: the texture picker's overlays can be wider)
            overlay_texture = self.materials[self.overlay_of[material]][0]
            if overlay_texture >= 0:
                size = (max(size[0], self.textures[overlay_texture].width),
                        max(size[1], self.textures[overlay_texture].height))
        # (of what uv_limit lets through, only a texture of 256 texels can be
        # too wide for finer coordinates: centred on a whole repeat, half a
        # repeat more)
        shift = self.material_shift(material)
        finer = shift and (uv_limit + max(size)) / 2 * (32 << shift) > 32767
        by_vertex = {}
        for t, tri in enumerate(triangles):
            for v in tri[1:]:
                by_vertex.setdefault(id(v), []).append(t)
        remaining = set(range(len(triangles)))

        while remaining:
            current_vertices, current_map, current_tris = [], {}, []
            uv_min = [math.inf, math.inf]
            uv_max = [-math.inf, -math.inf]
            candidates = set()
            seed = min(remaining)
            while True:
                if current_tris:
                    pool = candidates & remaining
                else:
                    pool = {seed}
                best, best_new = None, None
                for t in sorted(pool):
                    new = sum(1 for v in triangles[t][1:] if id(v) not in current_map)
                    if best is None or new < best_new:
                        best, best_new = t, new
                        if new == 0:
                            break
                if best is None:
                    # nothing adjacent left: start over from any triangle
                    # that still fits
                    for t in sorted(remaining)[:64]:
                        new = sum(1 for v in triangles[t][1:] if id(v) not in current_map)
                        if len(current_vertices) + new <= MAXIMUM_BATCH_VERTICES:
                            best, best_new = t, new
                            break
                if best is None:
                    break
                tri = triangles[best]
                n_min = list(uv_min)
                n_max = list(uv_max)
                for v in tri[1:]:
                    for k in range(2):
                        n_min[k] = min(n_min[k], v[2][k] * scale[k])
                        n_max[k] = max(n_max[k], v[2][k] * scale[k])
                extent = max((n_max[0] - n_min[0]) * size[0], (n_max[1] - n_min[1]) * size[1])
                if len(current_vertices) + best_new > MAXIMUM_BATCH_VERTICES or (current_tris and (
                        extent > uv_limit or finer and not self.fits_finer(material, current_vertices + list(tri[1:])))):
                    # the best does not fit: try the others once, else close
                    candidates.discard(best)
                    if not candidates & remaining:
                        break
                    continue
                uv_min, uv_max = n_min, n_max
                idx = []
                for v in tri[1:]:
                    key = id(v)
                    if key not in current_map:
                        current_map[key] = len(current_vertices)
                        current_vertices.append(v)
                        candidates.update(by_vertex[key])
                    idx.append(current_map[key])
                current_tris.append(tuple(idx))
                remaining.discard(best)
            out.append((material, list(current_vertices), list(current_tris)))
        return out

    def material_shift(self, material):
        """how many steps finer than 1/32 texel a material's coordinates are
        (UV_SHIFT; n64_render.c material_tile_shift)"""
        coarse = self.materials[material][1] & (MATERIAL_TILED | MATERIAL_COARSE_UV) or material in self.material_size
        return 0 if coarse else self.uv_shift

    def fits_finer(self, material, corners):
        """whether these corners' finer coordinates (UV_SHIFT), centred on a
        whole repeat as write does it, all stay within s10.5's range: the
        material's and its overlay's"""
        for m in (material, self.overlay_of.get(material, material)):
            texture = self.materials[m][0]
            # (an untextured one's are never read)
            if texture < 0 or not self.material_shift(m):
                continue
            steps = 32 << self.material_shift(m)
            for k, side in enumerate((self.textures[texture].width, self.textures[texture].height)):
                along = [v[2][k] * self.material_uv_scale[m][k] for v in corners]
                low, high = min(along), max(along)
                centre = round((low + high) / 2)
                if max(high - centre, centre - low) * side * steps > 32767:
                    return False
        return True

    def coarse_wide_triangles(self, surface_info):
        """gives the triangles too wide for the finer coordinates to a copy of
        their material that keeps 1/32 texel: past s10.5's range they would be
        cut off, the texture smeared. (Cut up to fit, Damnation's long trims
        alone were 6,800 triangles more.) Returns how many"""
        moved = 0
        for triangles in surface_info:
            for i, (material, *corners) in enumerate(triangles or ()):
                if self.material_shift(material) and not self.fits_finer(material, corners):
                    triangles[i] = (self.coarse_material(material), *corners)
                    moved += 1
        return moved

    def coarse_material(self, material):
        """a material's copy with MATERIAL_COARSE_UV, its overlay's too"""
        if material not in self.coarse_copies:
            texture, flags = self.materials[material]
            copy = self.coarse_copies[material] = self.add_material(
                texture, flags | MATERIAL_COARSE_UV, self.material_shade[material], self.material_terrain[material],
                self.material_uv_scale[material], self.material_tint[material])
            if material in self.overlay_of:
                self.overlay_of[copy] = self.coarse_material(self.overlay_of[material])
        return self.coarse_copies[material]

    def decimate_triangles(self, triangles):
        """one material's triangles of a cluster, simplified within
        decimate_tolerance (its edges with other materials and clusters
        stay: decimate.py moves no vertex on an open edge)"""
        from .decimate import decimate
        index = {}
        vertices = []
        faces = []
        for t in triangles:
            face = []
            for v in t[1:]:
                key = id(v)
                if key not in index:
                    index[key] = len(vertices)
                    vertices.append((0, v[0], v[2], v))
                face.append(index[key])
            faces.append(tuple(face))
        kept = decimate(vertices, faces, 0, max_deviation=self.decimate_tolerance)
        self.decimated[0] += len(faces)
        self.decimated[1] += len(kept)
        material = triangles[0][0]
        return [(material,) + tuple(vertices[i][3] for i in face) for face in kept]

    def fix_panels(self, surface_info, bsp_tag, clusters):
        """the level's panels and their side faces (level_panels.py) in batches of their own,
        drawn nearer, and the walls cut out under those left as before when CUT_UNDER_PANELS (level_cut.py);
        returns counts"""
        from .level_cut import CUT_UNDER_PANELS, GRID, grid_gap
        from .level_eyes import PossibleEyes
        from .level_panels import (CUSTOM_EDITION_PANELS, MATERIAL_NEARER, MATERIAL_NEARER_LAYERS, PICTURE_COVERED,
                                   PICTURE_LAYERS, Panels, draw_nearer)
        # (not a streamed campaign level: its triangles are simplified after
        # this, decimate_triangles; not a Custom Edition map's unless
        # CUSTOM_EDITION_PANELS)
        if getattr(self, "streamed", False) or (self.custom and not CUSTOM_EDITION_PANELS):
            return {}
        panels = Panels(surface_info)
        if not panels.walls:
            return {}
        copies = {}

        def nearer_material(material, layer):
            layer = min(layer, 3)
            if (material, layer) not in copies:
                texture, flags = self.materials[material]
                copies[(material, layer)] = self.add_material(
                    texture, flags | layer * MATERIAL_NEARER, self.material_shade[material],
                    self.material_terrain[material], self.material_uv_scale[material], self.material_tint[material])
            return copies[(material, layer)]

        def can_be_nearer(material):
            # (opaque or cut out: what is blended -- water, glass, light --
            # is left as it is: nearer, it would cover what it meets; but
            # see picture)
            flags = self.materials[material][1]
            return not flags & (MATERIAL_TILED | MATERIAL_DETAIL | MATERIAL_OVERLAY | MATERIAL_NEARER_LAYERS |
                                MATERIAL_TRANSPARENT | MATERIAL_WATER | MATERIAL_BLEND | MATERIAL_GLOW) and \
                material not in self.overlay_of and self.material_terrain[material] is None

        def picture(material):
            # (a blended picture and nothing more: Gephyrophobia's strips of
            # light, Death Island's shallow water. On its wall it is a panel,
            # and flickers as one)
            return self.materials[material][1] == MATERIAL_TRANSPARENT and self.materials[material][0] >= 0

        def occludes(material):
            # (what is drawn without depth -- blended, a pit's mist -- hides
            # nothing)
            flags = self.materials[material][1]
            return not flags & (MATERIAL_TRANSPARENT | MATERIAL_WATER | MATERIAL_BLEND) and not is_mist(flags)

        def two_sided(material):
            return bool(self.materials[material][1] & MATERIAL_TWO_SIDED)
        # (checked only from where a view can be in a game: level_eyes.py)
        possible = PossibleEyes(self.map, self.defs, bsp_tag)
        placed = {}
        counts, capped, dropped = draw_nearer(surface_info, panels, list(panels.walls) + list(panels.sides),
                                              can_be_nearer, nearer_material, occludes, two_sided, possible, placed)
        # then the blended pictures, which hide nothing and so move no opaque
        # panel. Gephyrophobia's lie 1/128 to 1/32 unit out, and in the emulator
        # (ares) a vertex's depth was up to two steps off its place, the wall's
        # and the strip's each its own way: two layers for those that the
        # writer's grid puts flat on their wall, one for those that still stand
        # out of it, whose gap does the rest -- a layer more would only show
        # them through more of what is in front of them. Only what lies
        # on an opaque wall: a blended one writes no depth to flicker with
        # (Death Island's shallow water: sheets over the sea's floor, and over
        # each other)
        on_opaque = [t for t, walls in panels.walls.items() if picture(t.material) and
                     sum(area for u, gap, area in walls if occludes(u.material)) >= PICTURE_COVERED * t.area]
        # The opaque materials are drawn first, then the pictures, then what is
        # cut out, as the other materials beside permanent decals are
        # (level_decals.py): a grating in front of a picture covers it from any
        # distance -- those over Gephyrophobia's strips are 1/25 to 1/10 unit
        # out. (All of them, not the walls alone: a picture writes no depth, and
        # past its wall's edge the ground far behind it would be drawn over it.)
        # Not on natural ground, whose detail is drawn over it after the opaque
        # materials: a picture there (Death Island's water) comes after that,
        # with the rest of its material
        walls = {u.material for t in on_opaque for u, gap, area in panels.walls[t] if occludes(u.material)}
        natural = any(self.materials[m][1] & (MATERIAL_TILED | MATERIAL_DETAIL) or m in self.overlay_of or
                      self.material_terrain[m] is not None for m in walls)
        if walls and not natural:
            self.draw_first(walls | {m for m, (_, flags) in enumerate(self.materials)
                                     if occludes(m) and not flags & MATERIAL_ALPHA_TEST})

        def covers(material):
            return occludes(material) and (natural or bool(self.materials[material][1] & MATERIAL_DECAL_HOST))

        def lift(t):
            # (Death Island's water, sheets as wide as the shore, is seen from
            # so far that no gap helps)
            out = min(grid_gap(t, u) for u, gap, area in panels.walls[t] if occludes(u.material))
            return PICTURE_LAYERS if natural or out < GRID / 2 else 1
        pictures, _, held = draw_nearer(surface_info, panels, on_opaque, picture, nearer_material,
                                        covers, two_sided, possible, placed, lift)
        stats = {"panel triangles": len(panels.walls), "side triangles": len(panels.sides),
                 "nearer": sum(counts.values()),
                 "nearer layer 2+": sum(v for k, v in counts.items() if k > 1),
                 "capped": len(capped), "not nearer": len(dropped), "pictures nearer": sum(pictures.values()),
                 "pictures not nearer": len(held), "eyes": possible.stats}
        if CUT_UNDER_PANELS:
            stats.update(self.cut_under_panels(surface_info, clusters, panels, dropped))
        return stats

    def draw_first(self, materials):
        """these materials drawn before the decals and pictures on them, the other
        opaque ones after those (n64_render.c order_level_materials); a material
        and its nearer copies alike: the renderer links a copy to the material
        of its texture and flags but the layers. Returns how many"""
        from .level_panels import MATERIAL_NEARER_LAYERS
        families = {(self.materials[m][0], self.materials[m][1] & ~MATERIAL_NEARER_LAYERS) for m in materials}
        marked = [m for m, (texture, flags) in enumerate(self.materials) if (texture, flags & ~MATERIAL_NEARER_LAYERS) in families]
        for m in marked:
            self.materials[m] = (self.materials[m][0], self.materials[m][1] | MATERIAL_DECAL_HOST)
        return len(marked)

    def bake_decals(self, surface_info, bsp_tag):
        """the BSP's permanent decals as triangles of the level (level_decals.py),
        a nearer layer above the surfaces they lie on; returns counts. (Not a
        streamed campaign level's -- the campaign has none -- nor a Custom
        Edition map's: its maps convert as before, the engine laying their
        decals as marks)"""
        if getattr(self, "streamed", False) or self.custom:
            return {}
        from .level_decals import bake_permanent_decals
        from .level_panels import MATERIAL_NEARER, MATERIAL_NEARER_LAYERS
        # (none laid on what is blended -- water, glass, light -- nor on a
        # two-sided surface: Halo's decals skip two-sided collision surfaces)
        return bake_permanent_decals(self, surface_info, bsp_tag, (MATERIAL_NEARER, MATERIAL_NEARER_LAYERS),
                                     MATERIAL_TRANSPARENT, MATERIAL_TRANSPARENT | MATERIAL_WATER | MATERIAL_BLEND |
                                     MATERIAL_FALLS | MATERIAL_TWO_SIDED, MATERIAL_DECAL_ADD)

    def cut_under_panels(self, surface_info, clusters, panels, dropped):
        """the walls cut out under the panel triangles left as before
        (level_cut.py: only when CUT_UNDER_PANELS); returns counts"""
        from .level_cut import cut_walls
        from .level_panels import MATERIAL_NEARER_LAYERS

        # (a face that hides all behind it, all of it)
        def solid(material):
            return not self.materials[material][1] & (MATERIAL_ALPHA_TEST | MATERIAL_TRANSPARENT | MATERIAL_WATER |
                                                      MATERIAL_BLEND | MATERIAL_GLOW)

        def can_cut_panel(material):
            return solid(material) and not self.materials[material][1] & MATERIAL_TWO_SIDED

        def can_cut_wall(material):
            # (opaque too: the panel pressed onto it closes the cut against it)
            return solid(material) and not self.materials[material][1] & (MATERIAL_TWO_SIDED | MATERIAL_TILED |
                                                                          MATERIAL_NEARER_LAYERS)
        # (a surface is drawn from an eye's BSP cluster when any of its
        # cluster's owners is in that cluster's potentially visible set
        # (n64_render.c draw_level); none, or no sets: from everywhere. The
        # faces that close a cut must be drawn wherever its walls are)
        visible, cluster_count = getattr(self, "pvs", (None, 0))
        drawn_from = {}
        for indices, owned in clusters:
            eyes = None if not owned or visible is None else \
                frozenset(e for e in range(cluster_count) if any(visible(e, o) for o in owned))
            for i in indices:
                drawn_from[i] = eyes

        def drawn_with(a, b):
            if a not in drawn_from or b not in drawn_from:
                return False
            return drawn_from[a] is None or (drawn_from[b] is not None and drawn_from[b] <= drawn_from[a])
        cut, left = cut_walls(surface_info, panels, dropped, can_cut_panel, can_cut_wall, solid, drawn_with)
        return {"cut": cut, "not cut": sorted(set(why for members, why in left))}

    def chunk_batches(self, batches, limit=None):
        """a streamed level cluster's batches in chunks of near ones (each
        read when it comes into view): halved across their longest extent
        until a chunk's vertices and indices are at most CHUNK_BYTES"""
        limit = limit or CHUNK_BYTES
        items = []
        for b in batches:
            verts, tris = b[1], b[2]
            size = (len(verts) + 1) // 2 * 32 + len(strip_chunks(tris))
            centre = [sum(v[0][k] for v in verts) / len(verts) for k in range(3)] if verts else [0.0, 0.0, 0.0]
            items.append((b, size, centre))

        def split(group):
            total = sum(i[1] for i in group)
            if total <= limit or len(group) <= 1:
                return [[i[0] for i in group]]
            extents = [max(i[2][k] for i in group) - min(i[2][k] for i in group) for k in range(3)]
            axis = extents.index(max(extents))
            group = sorted(group, key=lambda i: i[2][axis])
            running, cut = 0, 1
            for n, i in enumerate(group):
                running += i[1]
                if running >= total / 2:
                    cut = max(1, min(len(group) - 1, n + 1))
                    break
            return split(group[:cut]) + split(group[cut:])
        return split(items) if items else []

    def write(self, path, bsp_tag):
        # (not a Custom Edition map that has the name of one of its maps)
        self.mist = None if self.custom else level_mist.read(self.map, self.defs)
        if self.mist and self.mist.fills_pit:
            # (the first material is drawn first)
            self.add_material(-1, MATERIAL_MIST)
        clusters, surface_info = self.build(bsp_tag)
        # (the multiplayer maps' light as Halo's own renderer has it)
        looks = level_light.light_walls(self, surface_info) if self.detail_light and not self.custom else {}
        misty = level_mist.add(self, clusters, surface_info, self.mist) if self.mist else 0
        self.fit_detail_scales(surface_info)
        # the panels, drawn nearer, or the walls cut out under them
        # (level_panels.py, level_cut.py)
        self.panel_stats = self.fix_panels(surface_info, bsp_tag, clusters)
        # the permanent decals laid on it, drawn with it (level_decals.py)
        self.decal_stats = self.bake_decals(surface_info, bsp_tag)
        # the mist on its floor and on what stands in it (level_mist.py)
        if self.mist and not self.mist.fills_pit:
            misty += level_mist.lay(self, clusters, surface_info, self.mist)
        # (all of the level's triangles are there now)
        self.uv_shift = 0 if self.custom else UV_SHIFT
        coarse = self.coarse_wide_triangles(surface_info)
        streamed = getattr(self, "streamed", False)
        # natural terrain's tiles: every terrain triangle, for the light
        # under each tile texel (the batches' own and their neighbours')
        tiles = None
        if self.colour_tiles:
            from .terrain_tiles import TerrainTiles
            tiles = TerrainTiles(light_tint=self.light_tint)
            for triangles in surface_info:
                for t in triangles or ():
                    if self.materials[t[0]][1] & MATERIAL_TILED:
                        light = tiles.light_of(self.material_terrain[t[0]])
                        light.add(t[1:])
                        light.shown_by(looks.get(t[0]), self.directions, self.detail_light)
        out_batches = []
        out_clusters = []
        out_owners = []
        # a streamed level's chunks: (first batch, batch count), each
        # cluster's in a row
        chunks = []
        cluster_chunks = []
        for indices, owned in clusters:
            first = len(out_batches)
            by_material = {}
            for i in indices:
                for info in surface_info[i]:
                    by_material.setdefault(info[0], []).append(info)
            lo = [math.inf] * 3
            hi = [-math.inf] * 3
            for material in sorted(by_material):
                triangles = by_material[material]
                if self.decimate_tolerance is not None and len(triangles) > 2:
                    triangles = self.decimate_triangles(triangles)
                for b in self.batches(triangles):
                    out_batches.append(b)
                    # a natural material's detail drawn over it: the same
                    # batch (the same culling: drawn only where it is)
                    if material in self.overlay_of:
                        out_batches.append((self.overlay_of[material],) + b[1:])
                    for v in b[1]:
                        for k in range(3):
                            lo[k] = min(lo[k], v[0][k])
                            hi[k] = max(hi[k], v[0][k])
            if lo[0] == math.inf:
                lo = hi = [0.0, 0.0, 0.0]
            elif is_mist(self.materials[out_batches[first][0]][1]):
                lo, hi = [-EVERYWHERE] * 3, [EVERYWHERE] * 3
            if streamed:
                # (the cluster's batches in chunks of near ones: chunk_batches)
                ordered = self.chunk_batches(out_batches[first:])
                out_batches[first:] = [b for chunk in ordered for b in chunk]
                cluster_chunks.append((len(chunks), len(ordered)))
                start = first
                for chunk in ordered:
                    chunks.append((start, len(chunk)))
                    start += len(chunk)
            out_clusters.append((lo, hi, first, len(out_batches) - first, len(out_owners), len(owned)))
            out_owners.extend(owned)

        self.stretch_greys(out_batches)
        vertex_data = bytearray()
        index_data = bytearray()
        batch_records = []
        for material, verts, tris in out_batches:
            texture, flags = self.materials[material]
            tw, th = (self.textures[texture].width, self.textures[texture].height) if texture >= 0 else (32, 32)
            tw, th = self.material_size.get(material, (tw, th))
            shade = self.material_shade[material]
            # (a tinted grey's colour, on its vertices)
            tint = self.material_tint[material]
            # the vertices' light at most DOUBLE_SHADE_LIMIT where the
            # renderer doubles texture x light
            top = DOUBLE_SHADE_LIMIT if flags & MATERIAL_DOUBLE else 255
            if flags & MATERIAL_DOUBLE and texture in self.stretched:
                # (doubled here, not by the renderer: grey_base)
                darkest, brightest = self.stretched[texture]
                doubling = 2 * (brightest - darkest) / brightest
                shade, top = shade * doubling, min(255, int(top * doubling))
            terrain = self.material_terrain[material]
            su, sv = self.material_uv_scale[material]
            # (the foot of what stands in a mist: the mist's share by the height)
            in_mist = flags & (MATERIAL_FALLS | MATERIAL_WATER) == MATERIAL_FALLS and not flags & MATERIAL_SLIDE
            # a tiled terrain batch's coordinates in its detail map's texels
            # at the level the renderer draws (terrain_tiles.py)
            tiled = tiles is not None and flags & MATERIAL_TILED
            # (a grain without mipmaps -- the texture picker's: detail_texture
            # -- is drawn whole, the renderer taking its only level)
            if tiled and self.textures[texture].mipmapped:
                from .terrain_tiles import TILE_DETAIL_LEVEL
                tw, th = tw >> TILE_DETAIL_LEVEL, th >> TILE_DETAIL_LEVEL
            # the batch's coordinates about 0 (whole repeats off): s10.5 holds
            # +-1024 texels, so a triangle may span up to ~2000 (from its
            # lowest whole coordinate, 1024 at most: Sidewinder's long trims
            # were clamped there, their texture smeared)
            steps = 32 << self.material_shift(material)
            u0 = round((min(v[2][0] * su for v in verts) + max(v[2][0] * su for v in verts)) / 2)
            v0 = round((min(v[2][1] * sv for v in verts) + max(v[2][1] * sv for v in verts)) / 2)
            if tiled:
                tiles.make(len(batch_records), terrain, verts, su, sv, u0, v0, tw, th, shade)
            if len(verts) % 2:
                verts = verts + [verts[-1]]
            pair_offset = len(vertex_data) // 32
            for a, b in zip(verts[0::2], verts[1::2]):
                def pos(v):
                    return [max(-32768, min(32767, int(round(c * POSITION_SCALE)))) for c in v[0]]

                def st(v):
                    return [max(-32768, min(32767, int(round((v[2][0] * su - u0) * tw * steps)))),
                            max(-32768, min(32767, int(round((v[2][1] * sv - v0) * th * steps))))]

                def rgba(v):
                    light = v[3]
                    if terrain is not None:
                        # the base map's colour with its detail maps' average
                        # (detail_tint: not doubled as the other textures
                        # are -- Halo's detail maps double), times the light
                        colour = terrain.tinted(terrain.sampler.sample(v[2]))
                        light = [min(1.0, max(0.0, l * c)) for l, c in zip(light, colour)]
                    r, g, b_, = fit_shade([c * shade * t * 255 for c, t in zip(light, tint)], top)
                    seen = 255 - round(255 * self.mist.foot(v[0][2], self.mist_floor)) if in_mist else 255
                    return (r << 24) | (g << 16) | (b_ << 8) | seen
                vertex_data += struct.pack(">3hH3hHII2h2h", *pos(a), pack_normal(a[1]), *pos(b), pack_normal(b[1]),
                                           rgba(a), rgba(b), *st(a), *st(b))
            index_offset = len(index_data)
            index_data += strip_chunks(tris)
            lo = [max(-32768, min(32767, int(math.floor(min(v[0][k] for v in verts) * POSITION_SCALE)))) for k in range(3)]
            hi = [max(-32768, min(32767, int(math.ceil(max(v[0][k] for v in verts) * POSITION_SCALE)))) for k in range(3)]
            if is_mist(flags):
                lo, hi = [int(-EVERYWHERE * POSITION_SCALE)] * 3, [int(EVERYWHERE * POSITION_SCALE)] * 3
            batch_records.append((material, len(verts), len(tris), pair_offset, index_offset, lo, hi))

        # a streamed level (version 5: a campaign level, too big to keep in
        # memory -- n64_render.c reads a chunk's vertices and indices when it
        # comes into view): after the batches, the chunk count, each
        # cluster's (first chunk, chunk count), then each chunk's bounds
        # (world units), (first batch, batch count) and (vertex bytes from,
        # vertex bytes, index bytes from, index bytes). A chunk's batches are
        # one run of each (written in order)
        chunk_records = []
        index_ends = []
        for b, record in enumerate(batch_records):
            following = batch_records[b + 1][4] if b + 1 < len(batch_records) else len(index_data)
            index_ends.append(following)
        for first, count in chunks:
            last = first + count - 1
            v_from = batch_records[first][3] * 32
            v_to = (batch_records[last][3] + (batch_records[last][1] + 1) // 2) * 32
            i_from = batch_records[first][4]
            i_to = index_ends[last]
            positions = [v[0] for b in out_batches[first:first + count] for v in b[1]]
            lo = [min(p[k] for p in positions) for k in range(3)]
            hi = [max(p[k] for p in positions) for k in range(3)]
            chunk_records.append((lo, hi, first, count, v_from, v_to - v_from, i_from, i_to - i_from))
        streamed = getattr(self, "streamed", False)
        header_size = 68 if self.uv_shift or self.mist_floor is not None else 64
        textures_size = len(self.textures) * 28
        materials_size = len(self.materials) * 4
        clusters_size = len(out_clusters) * 32
        owners_size = (len(out_owners) * 2 + 3) & ~3
        batches_size = len(batch_records) * 24
        offset = header_size
        textures_offset = offset; offset += textures_size
        materials_offset = offset; offset += materials_size
        clusters_offset = offset; offset += clusters_size
        owners_offset = offset; offset += owners_size
        batches_offset = offset; offset += batches_size
        # (the textures' slides, MATERIAL_SLIDE, and the stretched greys'
        # offsets, stretch_greys: after the batches, a record each -- texture,
        # rates (u, v), offset -- if any)
        offsets = {t: round(255 * base / (brightest - base)) for t, (base, brightest) in self.stretched.items()}
        slides = [(t, self.slides.get(t, (0, 0)), offsets.get(t, 0)) for t in sorted({*self.slides, *offsets})]
        offset += len(slides) * 8
        cluster_data_offset = 0
        if streamed:
            cluster_data_offset = offset
            offset += 4 + len(cluster_chunks) * 4 + len(chunk_records) * 44
        offset = (offset + 7) & ~7
        vertices_offset = offset; offset += len(vertex_data)
        indices_offset = offset; offset += len(index_data)

        out = bytearray()
        out += b"H64L" + struct.pack(">I f HHHH II II II II IHH", 5 if streamed else VERSION, 1.0 / POSITION_SCALE,
                                     len(self.textures), len(self.materials), len(out_clusters), len(batch_records),
                                     textures_offset, materials_offset, clusters_offset, batches_offset,
                                     vertices_offset, len(vertex_data), indices_offset, len(index_data),
                                     owners_offset, len(out_owners), len(slides))
        out += struct.pack(">I", cluster_data_offset)
        out += b"\0" * (64 - len(out))
        if header_size > 64:
            out += struct.pack(">4B", self.uv_shift, *((0, 0, 0) if self.mist_floor is None else
                                                       (round(255 * c) for c in self.mist.colour)))
        assert len(out) == header_size
        for t in self.textures:
            name = t.name.encode()
            out += name + b"\0" * (24 - len(name)) + struct.pack(">HH", t.width, t.height)
        for texture, flags in self.materials:
            out += struct.pack(">hH", texture, flags)
        for lo, hi, first, count, owner_first, owner_count in out_clusters:
            out += struct.pack(">3f3fHHHH", *lo, *hi, first, count, owner_first, owner_count)
        out += struct.pack(f">{len(out_owners)}H", *out_owners)
        out += b"\0" * (batches_offset - len(out))
        for material, nv, nt, pair_offset, index_offset, lo, hi in batch_records:
            out += struct.pack(">HBBII3h3h", material, nv, nt, pair_offset, index_offset, *lo, *hi)
        for texture, (u, v), offset in slides:
            out += struct.pack(">hhhBx", texture, u, v, offset)
        if streamed:
            out += struct.pack(">I", len(chunk_records))
            for record in cluster_chunks:
                out += struct.pack(">HH", *record)
            for lo, hi, first, count, v_from, v_size, i_from, i_size in chunk_records:
                out += struct.pack(">3f3fHH4I", *lo, *hi, first, count, v_from, v_size, i_from, i_size)
        out += b"\0" * (vertices_offset - len(out))
        out += vertex_data
        out += index_data
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(out)
        stats = {
            "textures": len(self.textures), "materials": len(self.materials), "clusters": len(out_clusters),
            "batches": len(batch_records), "vertices": len(vertex_data) // 16,
            "triangles": len(index_data) // 3, "bytes": len(out),
        }
        if self.stretched:
            stats["stretched greys"] = len(self.stretched)
        if misty:
            stats["triangles in the mist"] = misty
        if coarse:
            stats["coarse triangles"] = coarse
        if self.decal_stats.get("baked"):
            stats["permanent decals"] = self.decal_stats["baked"]
            stats["decal triangles"] = self.decal_stats["triangles"]
            # (the decals' lift off their surfaces and their corners' least
            # clearance, units: level_decals.py lift_decal)
            stats["decal lift"] = round(self.decal_stats["most lift"], 4)
            if self.decal_stats.get("most gain"):
                stats["decal gain"] = self.decal_stats["most gain"]
            stats["decal hosts"] = self.decal_stats.get("hosts", 0)
            if self.decal_stats["closest"] is not None:
                stats["decal clearance"] = round(self.decal_stats["closest"], 4)
                if self.decal_stats["closest"] < 1.0 / 1024:
                    print(f"{self.map_name}: warning: a permanent decal's corner lies "
                          f"{-self.decal_stats['closest']:.4f} unit behind its surface")
        if tiles is not None:
            for k, v in tiles.write(Path(path).with_suffix(".tiles")).items():
                stats["terrain " + k] = v
        return stats
