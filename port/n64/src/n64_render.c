/*
N64_RENDER.C

The N64 renderer (n64.h): tiny3d on the RSP, libdragon's rdpq for the RDP.

The level is drawn from its converted render geometry (tools/n64/level.py:
rom:/levels/<map>.lvl): batches of at most 70 vertices with their
triangles, grouped by BSP cluster; a cluster outside a view's frustum is
skipped. Vertices are stored in the game's world units * 64 (the "N64
units" everything here is drawn in), already lit.
*/

#include <libdragon.h>
#include <malloc.h>
#include <math.h>
#include <limits.h>
#include <sys/stat.h>
#include <unistd.h>
#include <rspq_constants.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <t3d/t3d.h>
#include <t3d/t3dmath.h>

#include "n64.h"
#include "n64_glass.h"
#include "n64_painted_sky.h"

/* the screen: the game's 320x240, or the menu's 640x480 interlaced
(n64_render_set_menu_display), or the game's in more detail (Settings: 3D
RESOLUTION HIGH DETAIL, 640x240 at 240p, or ULTRA DETAIL, 480i where the map
leaves room: n64_render_set_high_detail) */
static int screen_width = 320, screen_height = 240;
enum { DISPLAY_GAME, DISPLAY_MENU, DISPLAY_GAME_HIGH };
static int display_mode = DISPLAY_GAME;
/* the detail asked for (N64_DETAIL_HIGH, N64_DETAIL_ULTRA, 0), tried for
this game yet, the frames left to say it didn't fit; the anamorphic picture
(Settings: WIDESCREEN) */
static int want_high_detail, tried_high_detail;
/* the level had its hills when the display in more detail was tried */
static int display_hills;
/* the notice that the map left no room for high detail: shown until then */
static uint64_t notice_high_detail_until;
static int anamorphic;
/* Settings: ANTI-ALIASING (the RDP's coverage on opaque surfaces, which the
VI's filter smooths the edges with) and DEDITHER (the VI rebuilding colour
from the 16-bit picture's dither; libdragon takes it at 320 across only
with the VI's anti-aliasing filter): the VI's filters, display_filters */
static int want_antialias, want_dedither;
/* Settings: HIGH DETAIL VIDEO, SAFE (the default) or STANDARD. A TEMPORARY
WORKAROUND, to remove once the stop below is fixed where it happens: outside
the emulator, on one system's fastest mode, a progressive display 640 pixels
across stopped the whole system for good (black or frozen picture, sound
stopped) when the VI's anti-aliasing filter was on, the RDP was filling
pictures, and the shown or filled picture lay in the first 4 MB of memory.
With the VI's resampling only (no anti-aliasing filter, no divot, no
dedither) the same pictures did not stop it; on the N64 and in the emulator
(ares) neither setting stops. SAFE: every progressive display wider than 320
-- high detail's (640, or its 520 and 480 fallbacks: not tried there, taken
as the same) and HUD RESOLUTION HIGH DETAIL's -- gets the resampling only;
ANTI-ALIASING then smooths only the edges the RDP blends itself, and DEDITHER
does nothing on those displays. Nothing else changes: the same buffers in
the same places, no memory and no work a frame. STANDARD: the filters as
before. The 320x240 display, ultra detail's 480i and the menu's are never
touched (a 320-wide picture and 640x480 interlaced did not stop it) */
static int want_standard_video;
/* Settings: HUD RESOLUTION HIGH DETAIL (n64_render_set_hud_detail): the
game's display at 640x240 at 240p, as high detail's, while its 3D stays at
320x240, drawn into a picture of its own (hud3d, with game_zbuf), and each
view's doubled across into the display before its HUD and text are drawn
there (hud_display_phase). The views are laid out in the 3D's pixels
(SCREEN_WIDTH is the 3D's while it is drawn), the HUD in the display's. */
static int want_hud_detail;
static surface_t hud3d;
/* the frame's display buffer; whether it is the RDP's target now (the
HUD's phase) rather than hud3d (the 3D's); the views already doubled into
it; the display's pixels for one of the 3D's; frames still to clear the
display first (a new display, or new views: what no view covers is black)
and the views it was cleared for */
static surface_t *hud_display;
static int hud_on_display, hud_views_doubled, hud_scale_x, hud_scale_y;
static int hud_clear_frames, hud_cleared_views;

/* The VI's filters for a display, from the two settings as they are when it
is made (a map's load makes the game's display again, after the menu has
set them). With both off, the resample filter alone. The VI's anti-alias
stage finds the pixels to smooth by the coverage the RDP keeps with each
(vi.h). With ANTI-ALIASING off: rdpq's modes without anti-aliasing write
full coverage (SOM_COVERAGE_DEST_ZAP); fill-mode draws are opaque colours
(coverage's top bit set); libdragon's debug font (AA_REDUCED, a blender:
coverage WRAP) draws over a box n64_plain_text fills first in
standard mode (full coverage). rdpq_mode_antialias: with AA_NONE "the VI
will not do anything to the image" even with FILTERS_RESAMPLE_ANTIALIAS.
So the picture is expected to stay the same, and the VI no longer makes
that stage's extra memory reads (vi.h: "extra memory bandwidth"). */
static filter_options_t display_filters(void)
{
	if (!want_antialias && !want_dedither)
		return FILTERS_RESAMPLE;
	return want_dedither ? FILTERS_RESAMPLE_ANTIALIAS_DEDITHER : FILTERS_RESAMPLE_ANTIALIAS;
}

/* (a game display's filters: display_filters, or with HIGH DETAIL VIDEO
SAFE the resampling only on a progressive display wider than 320) */
static filter_options_t wide_display_filters(int width, interlace_mode_t interlaced)
{
	return !want_standard_video && width > 320 && interlaced == INTERLACE_OFF ? FILTERS_RESAMPLE : display_filters();
}
#define SCREEN_WIDTH screen_width
#define SCREEN_HEIGHT screen_height
#define MAXIMUM_VIEWS 4
#define WORLD_SCALE 64.0f
/* an object smaller than this on screen is drawn in its far version */
#define FAR_PIXELS 24.0f
#ifndef GUARD_BAND_SCALE
#define GUARD_BAND_SCALE N64_GUARD_BAND
#endif

enum
{
	MATERIAL_ALPHA_TEST = 1,
	MATERIAL_TWO_SIDED = 2,
	MATERIAL_TRANSPARENT = 4,
	MATERIAL_UNTEXTURED = 8,
	/* a model texture whose palette's upper half is a player's colour
	(tools/n64/level.py split_palette) */
	MATERIAL_CHANGE_COLOR = 16,
	/* a transparent model shader drawn as a cut-out glow, unlit */
	MATERIAL_GLOW = 32,
	/* a sky's batch: drawn first, without depth (tools/n64/ui.py) */
	MATERIAL_SKY = 64,
	/* natural terrain: the texture is a detail map about grey, the
	vertices carry the base map's colour (tools/n64/level.py) */
	MATERIAL_DETAIL = 128,
	/* a greyscale texture stretched to its full range, its vertices' light
	the stretch undone: Halo's doubling of texture x light in a second
	cycle (in the texture it turned bright textures white, on the vertices
	bright light dark) */
	MATERIAL_DOUBLE = 256,
	/* a natural material's detail map, drawn over it (record_overlay) */
	MATERIAL_OVERLAY = 512,
	/* Halo's water: untextured, one flat colour on its vertices, blended at
	WATER_ALPHA (tools/n64/level.py) */
	MATERIAL_WATER = 1024,
	/* a model glow of one emitted colour, drawn translucent at GLOW_ALPHA
	(tools/n64/models.py glow_texture; a teleporter's field at ENERGY_ALPHA);
	in the level, a teleporter's field: drawn as water is, at ENERGY_ALPHA,
	its vertices' colour toward white by its texture (tools/n64/level.py
	field_colour) */
	MATERIAL_BLEND = 2048,
	/* natural terrain whose colour map is in tiles, a batch's own with the
	light baked in (tools/n64/terrain_tiles.py): drawn tile x (0.5 +
	detail), with MATERIAL_DETAIL's texture its detail map */
	MATERIAL_TILED = 4096,
	/* a chicago water's falls (Damnation's and Timberland's waterfalls):
	MATERIAL_WATER drawn at FALLS_ALPHA (tools/n64/level.py); without
	MATERIAL_WATER, what a ground mist lies on (MATERIAL_MISTY) */
	MATERIAL_FALLS = 8192,
	/* a texture that slides, at its rate in the file's slide table (Halo's
	map animation "slide": a teleporter's field, the falls' streaks, a
	shield's noise; slide_tile), or the pattern of a ground mist (slide_mist) */
	MATERIAL_SLIDE = 16384,
	/* a model glow that is a shield's energy (a stand's, a Jackal's): drawn in
	the object's shield colour (n64_shield_color), its texture's alpha its
	opacity, its intensity the way from that colour to white
	(tools/n64/level.py shield_texture); with MATERIAL_SLIDE a noise slides
	over that intensity (upload_shield) */
	MATERIAL_SHIELD = 32768,
};

/* a sliding texture's record (MATERIAL_SLIDE): its rates, the tile's origin
moving 1/32 texel a second in s and t. A level's or the models' file has
slide_count of them, after its batches (a level's) or its segments (the
models'). A level's has one too for a grey texture stretched from its darkest
texel (tools/n64/level.py stretch_greys), its rates 0: offset, of 255, is that
texel over the stretch, for the combiner to add (record_material) */
struct texture_slide
{
	int16_t texture, s_rate, t_rate;
	uint8_t offset, pad;
};

/* a panel that lies just in front of a wall (tools/n64/level_panels.py):
drawn NEARER_LAYER(flags) layers nearer, a copy of its material with
MATERIAL_NEARER times that added (draw_level). Its two bits are those of
MATERIAL_CHANGE_COLOR and MATERIAL_GLOW, model flags no level material has */
#define MATERIAL_NEARER 16
#define MATERIAL_NEARER_LAYERS 0x30
#define NEARER_LAYER(flags) (((flags) & MATERIAL_NEARER_LAYERS) >> 4)
/* a permanent decal laid in the level (tools/n64/level_decals.py): a
transparent material drawn nearer -- the panels are never transparent. Part
of the map: drawn with DECALS off too (the bullet holes, blood and scorch
marks' setting) */
#define LEVEL_DECAL(flags) (((flags) & MATERIAL_TRANSPARENT) && NEARER_LAYER(flags))
/* a material a permanent decal lies on, or a nearer copy of one: drawn
before the decals, the level's other opaque materials after them, so a
surface in front of a decal, within the decal's nearer layer, is drawn over
it (draw_level). The models' MATERIAL_SHIELD bit, no level material's
(tools/n64/level_decals.py) */
#define MATERIAL_DECAL_HOST MATERIAL_SHIELD
/* on a permanent decal, the same bit: one Halo adds to the wall (its blend
function "add": the team symbols, the stripes), drawn as that sum over the
mean colour of the wall under it -- its texture the coverage alone (I4), x a
gain, its colour on the vertices (tools/n64/level_decals.py ADD_BLEND) */
#define MATERIAL_DECAL_ADD MATERIAL_SHIELD
#define LEVEL_DECAL_ADD(flags) (LEVEL_DECAL(flags) && ((flags) & MATERIAL_DECAL_ADD))
/* a level material's copy for the triangles too wide for finer texture
coordinates (material_tile_shift). The models' MATERIAL_SKY bit, no level
material's (tools/n64/level.py coarse_wide_triangles) */
#define MATERIAL_COARSE_UV MATERIAL_SKY
/* a nearer layer (MATERIAL_NEARER) in tiny3d's depth steps: the panels sit
1/64 to 1/16 unit out, a fifth of a step 18 units away; each vertex's
depth is rounded to a whole step, so one step was not always enough */
#define NEARER_STEPS 2

/* what a map's ground mist lies on (tools/n64/level_mist.py lay: Chill Out's;
no map of the other two cartridges has one): MATERIAL_FALLS on an opaque
material. It is the foot of what stands in the mist: its vertices' alpha is
how much of it is seen, the rest the mist (the distance's fog blend, in the
mist's colour, set_mist_fog). With MATERIAL_SLIDE it is the floor
(record_mist_floor): its texture is followed by the pattern of the mist's
share */
#if !defined(HALO_N64_CUSTOM_MAPS) && !defined(HALO_N64_CAMPAIGN)
#define LEVEL_MISTS 1
#else
#define LEVEL_MISTS 0
#endif
/* the mist on the feet of the bodies that stand in it (draw_mist_feet), in
games of one and two players: 0 leaves it out of the program */
#define MIST_ON_FEET (LEVEL_MISTS && 1)
#define MATERIAL_MISTY(flags) (LEVEL_MISTS && ((flags) & (MATERIAL_FALLS | MATERIAL_WATER)) == MATERIAL_FALLS)

/* the water's opacity (MATERIAL_WATER) */
#define WATER_ALPHA 128
/* the falls' (MATERIAL_FALLS): about 0.70, Halo's sheet over its middle (the
shader's data); at WATER_ALPHA they were a thin veil */
#define FALLS_ALPHA 179
/* a translucent glow's (MATERIAL_BLEND) */
#define GLOW_ALPHA 112
/* a teleporter's field's (a sliding MATERIAL_BLEND that is not a shield): its
texture's alpha is the noise over 0 to 1, its colour paler where the noise is
strong (tools/n64/level.py FIELD_PALE): Halo adds it, which the blender cannot
without wrapping past 255 */
#define ENERGY_ALPHA 255
/* a teleporter's field, or a receiver's cone: large on the screen for one who
stands before it. The fog adds nothing to it nearer than the fog begins, but
with it the RDP takes two cycles a pixel, as the blend is one of its own: there
the field is drawn without it (before_fog), the same picture in one cycle */
#define ENERGY_FIELD(flags) (((flags) & (MATERIAL_BLEND | MATERIAL_SLIDE | MATERIAL_SHIELD)) == (MATERIAL_BLEND | MATERIAL_SLIDE))

/* ---------- the level file */

struct level_header
{
	char magic[4];
	uint32_t version;
	float scale;
	uint16_t texture_count, material_count, cluster_count, batch_count;
	uint32_t textures_offset, materials_offset;
	uint32_t clusters_offset, batches_offset;
	uint32_t vertices_offset, vertices_size;
	uint32_t indices_offset, indices_size;
	/* the clusters' owners: BSP cluster indices (level_cluster) */
	uint32_t owners_offset;
	uint16_t owner_total, slide_count;
	/* (version 5, a streamed level: its chunks, level_chunk) */
	uint32_t stream_offset;
	/* (not in every file: a level's with finer texture coordinates, by so many
	steps (tools/n64/level.py UV_SHIFT), or with a ground mist, MATERIAL_MISTY:
	its colour. The first table follows the header) */
	uint8_t uv_shift, mist[3];
};

/* A streamed level (version 5: a campaign level, too big to keep in memory
whole -- tools/n64/level.py) keeps its clusters' batches in chunks of near
ones, ~16 KB each: a chunk's bounds, its batches, and where their vertices
and indices are in the file (from vertices_offset and indices_offset). A
chunk is read when it comes into view and dropped, least recently drawn
first, past LEVEL_CACHE_BYTES (stream_chunk). At stream_offset: the chunk
count, each cluster's first chunk and chunk count, the chunks */
struct level_cluster_chunks
{
	uint16_t first, count;
};

struct level_chunk
{
	float minimum[3], maximum[3];
	uint16_t first_batch, batch_count;
	uint32_t vertex_offset, vertex_size;
	uint32_t index_offset, index_size;
};

/* a streamed level's chunks in memory at most (its slots, made when it
loads), and read in one frame at most (the rest the frames after: ~2 ms an
8 KB chunk); the heap the slots leave free (the HUD's recordings, the
game's own) */
#define LEVEL_CACHE_BYTES (320 * 1024)
#define LEVEL_READS_PER_FRAME 3
#define LEVEL_HEAP_MARGIN (128 * 1024)

struct level_texture
{
	char name[24];
	uint16_t width, height;
};

struct level_material
{
	int16_t texture;
	uint16_t flags;
};

/* a BSP cluster's surfaces, or those several clusters share (where they
cross between them): drawn when any of its owners -- BSP clusters -- is in
the eye's potentially visible set (none: always) */
struct level_cluster
{
	float minimum[3], maximum[3];
	uint16_t first_batch, batch_count;
	uint16_t first_owner, owner_count;
};

struct level_batch
{
	uint16_t material;
	uint8_t vertex_count, triangle_count;
	uint32_t vertex_pair_offset;
	uint32_t index_offset;
	int16_t minimum[3], maximum[3];
} __attribute__((packed));

/* the geometry stream cache's size and regions (draw_batch) */
#define GEOMETRY_CACHE_BYTES (64 * 1024)
#define GEOMETRY_REGIONS 4
#define GEOMETRY_REGION_BYTES (GEOMETRY_CACHE_BYTES / GEOMETRY_REGIONS)

static struct
{
	uint8_t *data;
	/* (data in the maps' home: n64_map_held_take) */
	uint8_t data_held;
	/* (the header's, 0 in a file without it) */
	uint8_t uv_shift;
	struct level_header *header;
	struct level_texture *textures;
	struct level_material *materials;
	struct level_cluster *clusters;
	uint16_t *owners;
	struct level_batch *batches;
	T3DVertPacked *vertices;
	/* each batch's triangle strips (draw_batch), chunks of tiny3d index
	buffers converted in place */
	uint8_t *indices;
	/* A version-4 level streamed from the cartridge keeps its tables in RAM
	and its visible geometry in a cache of GEOMETRY_REGIONS regions
	(draw_batch): a region is filled in turn, and when it is full the region
	used longest ago is emptied for it, once the RSP has passed the commands
	that read it (its syncpoint). geometry_offsets: by batch, its place in the
	cache (GEOMETRY_PLACE) and its region's emptying count when it was read
	from the cartridge, or NONE */
	uint32_t geometry_rom;
	/* the level file in ROM, for a mark's look at a streamed level's panels
	(mark_on_batch); 0 if not found */
	uint32_t rom;
	uint8_t *geometry_cache;
	uint32_t *geometry_offsets, *index_sizes;
	uint32_t geometry_used[GEOMETRY_REGIONS], geometry_emptied[GEOMETRY_REGIONS];
	unsigned long geometry_last_use[GEOMETRY_REGIONS], geometry_uses;
	rspq_syncpoint_t geometry_passed[GEOMETRY_REGIONS];
	uint8_t geometry_read_since[GEOMETRY_REGIONS];
	int geometry_region;
	sprite_t **sprites;
	/* a view's batches in view, then in material order (draw_level) */
	uint16_t *visible, *sorted;
	uint16_t *material_starts;
	/* a level with nearer panels (MATERIAL_NEARER): by material, the
	material a nearer copy is drawn with (its own: -1), and the copies
	drawn with a material as a list (first, next); NULL without any */
	struct level_nearer *nearer;
	/* and its batches drawn nearer, for the marks and the objects near
	them (nearer_layer_met): their boxes in runs of NEARER_RUN, first the
	runs' boxes, then the batches'; NULL without any (or without the
	memory: every batch is tested, nearer_batch_count is the level's) */
	struct nearer_box *nearer_boxes;
	int nearer_batch_count, nearer_run_count;
	/* the objects' last look-ups (object_nearer_layer), and their count
	less one; NULL without */
	struct nearer_cached *nearer_cache;
	unsigned long nearer_cache_mask;
	/* the frame's attachment trees (n64_render_object_tree), with the
	cache; NULL without. The frame whose tree pass ran last, and the last
	frame a table was full in */
	struct nearer_trees *nearer_trees;
	unsigned long nearer_trees_frame, nearer_trees_full;
#if LEVEL_MISTS
	/* its floor in a mist (MATERIAL_MISTY): its material, or -1; its height
	(world units) */
	int mist_material;
	float mist_floor;
#endif
	/* each material's render mode and texture, recorded once without fog
	and once with (set_material) */
	rspq_block_t **material_blocks[2];
	/* a big cluster's batches in groups near one another, each tested
	before its batches (build_level_groups); by cluster, its first group
	and their count (0: its batches tested one by one) */
	struct level_group *groups;
	uint16_t *group_batches;
	uint16_t *cluster_first_group, *cluster_group_count;
	/* by cluster, the box its batches' own boxes make together (N64 units,
	sides_to_ask) */
	int16_t (*cluster_boxes)[6];
	/* the boxes about CLUSTER_RUN clusters each (world units), or NULL: few
	clusters, or no memory */
	float (*cluster_runs)[6];
	/* the level simplified for the distance, or NULL (n64_horizon.h) */
	struct level_horizon *horizon;
	/* a streamed level (version 5): the file, its chunks, each chunk's data
	in memory (NULL: not read) and the frame it was last drawn in, each
	batch's chunk, the bytes in memory and read */
	FILE *stream;
	int chunk_count;
	struct level_cluster_chunks *cluster_chunks;
	struct level_chunk *chunks;
	uint8_t **resident;
	unsigned long *resident_drawn;
	uint16_t *batch_chunk;
	unsigned long resident_bytes, stream_reads;
	int stream_reads_this_frame;
	/* the chunks' memory: slots of the largest chunk's size, made when the
	level loads (stream_chunk), and each slot's chunk (-1: free) */
	uint8_t *slots;
	unsigned long slot_size;
	int slot_count;
	/* the batches seen from each place, or NULL (load_level_sight) */
	struct level_sight *sight;
	/* what stands on the level and the air over its ground, seen from each
	place: in the sight table's file, or NULL; the current view's row of
	them, or NULL; and by an object's key, its piece (object_hidden) */
	const struct sight_objects *objects;
	const uint8_t *objects_seen;
	uint8_t *object_pieces;
	/* by view: the rows of its eye's cell of the sight table, made from the
	packed ones (find_sight_rows) */
	uint8_t *sight_rows;
	/* chunks in view but not in memory, this frame and the last (the FPS
	counter's) */
	int stream_waiting, stream_waited;
	int16_t *slot_chunk;
	int16_t *chunk_slot;
	/* (its sliding textures' rates, texture_slide: last, so that no
	member before it moves) */
	struct texture_slide *slides;
	/* its materials in the order they are drawn in, without the nearer copies
	(order_level_materials): how many, and how many of them are opaque */
	uint16_t *material_order;
	int order_count, order_opaque;
	/* it has permanent decals laid in it (LEVEL_DECAL materials): the engine
	makes no marks for them (n64_render_level_decals_baked) */
	int decals_baked;
	/* where a view's eye was last in the sight table: its cell's box, a little
	smaller, and what is seen from there (all 0: nowhere) */
	struct sight_place { float low[3], high[3]; const uint8_t *batches, *objects; } sight_places[MAXIMUM_VIEWS];
} level;

struct level_nearer
{
	int16_t base, first, next;
};

/* a queued object draw's batch number (flush_draws), and above it the
object's nearer layer (object_nearer_layer) */
#define QUEUED_BATCH 0x3FFF
#define QUEUED_LAYER_SHIFT 14

/* a nearer batch's box in N64 units and its layer; a run's (NEARER_RUN
batches in the level's order): the box around theirs, their highest layer */
#define NEARER_RUN 8

struct nearer_box
{
	int16_t minimum[3], maximum[3];
	uint16_t layer;
	/* the batch's number (a run's: unused), for the marks (mark_on_batch) */
	uint16_t batch;
};

/* a look-up's sphere and the layer found (radius -1: none), at the
object's index in the game's object table (its key's low bits: the
objects of a view rarely share one): NEARER_CACHE of them in a level of
NEARER_CACHE_RUNS runs or more (Boarding Action, Chiron TL-34, Ice
Fields), NEARER_CACHE_SMALL in the others (a few panels, but a look-up's
own work is most of its cost: Blood Gulch's 4 panel batches cost 0.3 ms
a frame at 4 players in the emulator without it) */
#define NEARER_CACHE 128
#define NEARER_CACHE_SMALL 32
#define NEARER_CACHE_RUNS 4

struct nearer_cached
{
	float center[3], radius;
	unsigned long layer;
};

/* a frame's attachment trees (n64_render_object_tree), kept only on a
level with nearer panels: each tree's highest layer met (key: the tree's
root), and each object of a tree (key: the object's, value: its tree), at
the key's low bits and the next free entries, an entry of an earlier
frame free. NEARER_TREES trees that meet a panel (a few players and
vehicles) and NEARER_TREE_OBJECTS objects of trees (two a player, a
vehicle and its riders); with more, the frame's objects keep their own
layers. A bit for each tree object's key's low 8 bits spares most other
objects the look-up in the views */
#define NEARER_TREES 32
#define NEARER_TREE_OBJECTS 64

struct nearer_slot
{
	unsigned long key, frame, value;
};

struct nearer_trees
{
	struct nearer_slot trees[NEARER_TREES], objects[NEARER_TREE_OBJECTS];
	uint32_t marked[8];
};

/* whether a key's low 8 bits are marked in this frame's tree objects */
#define NEARER_MARKED(trees, key) (((trees)->marked[((key) >> 5) & 7] >> ((key) & 31)) & 1)

static void link_nearer_materials(void);
static void order_level_materials(void);
#if LEVEL_MISTS
static void find_mist(void);
#endif

struct level_group
{
	float minimum[3], maximum[3];
	uint16_t first, count; /* in level.group_batches */
};

/* ---------- natural terrain's colour map in tiles */

/* Halo's natural ground is one big colour map (Blood Gulch's spans the
map) under detail maps repeating every metre or two. The RDP takes two
textures a pixel, so the colour map had been sampled onto the vertices,
seven units apart -- the grass, dirt and paths blurred into beige. Now each
terrain batch has a tile of the map of its own, its light baked in
(tools/n64/terrain_tiles.py, rom:/levels/<map>.tiles), drawn under one
level of its detail map (record_material, bind_tile). Small tiles, and the
big ones a quarter a side, stay in memory; a big tile is read into a slot
when the eye comes within TILE_NEAR_UNITS of its batch, TILE_READS_PER_FRAME
a frame at most (2 KB, ~0.5 ms), the one drawn longest ago giving its slot
up */
struct tiles_header
{
	char magic[4];
	uint32_t version;
	uint16_t entry_count, detail_level;
	uint32_t entries_offset;
	uint32_t resident_offset, resident_size;
	uint32_t big_offset, big_largest;
};

struct tile_entry
{
	uint16_t batch;
	/* the resident tile's shifts (a tile texel is 1 << shift detail
	texels) and size (log2 width << 4 | log2 height), then the big one's
	(size 0: none) */
	uint8_t shift_s, shift_t, size;
	uint8_t big_shift_s, big_shift_t, big_size;
	uint32_t offset, big_offset;
};

#define TILE_SLOTS 24
#define TILE_NEAR_UNITS 18.0f
#define TILE_READS_PER_FRAME 2
/* the heap the slots leave free at least (else fewer slots, or none: the
small tiles alone) */
#define TILE_HEAP_MARGIN (160 * 1024)
/* the heap left past a sight table, the models' (load_level_sight) */
#define LEVEL_SIGHT_HEAP_MARGIN (256 * 1024)

static struct
{
	/* the header and entries; the resident tiles; each level batch's entry
	(-1: none) */
	uint8_t *data;
	struct tiles_header *header;
	struct tile_entry *entries;
	uint8_t *resident;
	int16_t *batch_entry;
	/* the tile's place in TMEM: past the detail map's level */
	int tmem;
	float near_squared;
	/* the big tiles: the file, the slots (each slot's entry, each entry's
	slot, -1: none) and the frame each was last drawn in */
	FILE *file;
	uint8_t *slots;
	unsigned long slot_size;
	int slot_count;
	int16_t *slot_entry, *entry_slot;
	unsigned long *entry_drawn;
	int reads_this_frame;
	/* big tiles drawn, and near batches still waiting for theirs: this
	frame's and the last's (the FPS counter's) */
	int big_drawn, waiting, big_drawn_last, waiting_last;
} tiles;

/* Division first: malformed file offsets/counts cannot wrap validation. */
static int file_span(unsigned long bytes, unsigned long offset, unsigned long count, unsigned long width)
{
	return width && offset <= bytes && count <= (bytes - offset) / width;
}

static int convert_level_strips(uint8_t *strip, unsigned long bytes)
{
	for (;;)
	{
		if (bytes < 8) return 0;
		uint16_t count = ((uint16_t *)strip)[0], more = ((uint16_t *)strip)[1];
		unsigned long step = 8 + ((count * 2UL + 7) & ~7UL);
		if (step > bytes) return 0;
		t3d_indexbuffer_convert((int16_t *)(strip + 8), count);
		if (!more) return 1;
		strip += step; bytes -= step;
	}
}

static void unload_tiles(void)
{
	free(tiles.data);
	free(tiles.resident);
	free(tiles.batch_entry);
	free(tiles.entry_slot);
	free(tiles.entry_drawn);
	free(tiles.slots);
	free(tiles.slot_entry);
	if (tiles.file) fclose(tiles.file);
	memset(&tiles, 0, sizeof(tiles));
}

static unsigned long tile_bytes(unsigned code)
{
	unsigned w = code >> 4, h = code & 15;
	/* The converter's 4..64 sides, at most1024 RGBA16 texels. */
	return w >= 2 && w <= 6 && h >= 2 && h <= 6 && w + h <= 10 ? 2UL << (w + h) : 0;
}

/* ---------- the models file (tools/n64/models.py) */

#define MODEL_SCALE 1024.0f
/* The frame matrices: each object's node matrices for the RSP, made once a
frame (an object seen in several views shares them), three frames' worth
as the RSP may still read the two before. A frame holds MATRICES_PER_FRAME.
Past the room a frame has, an object is
left out of that view (render_object, standin_queue, checked right before
the matrices are taken): nothing is written past it, and the scenery and the
items are left out first (matrices_fit). An object past the
game's range, before the far hills, has its matrices in a room of the
hills' (HORIZON_MATRICES) and none of these: it can be left out itself, but
nothing nearer for it. */
#define MATRICES_PER_FRAME 640
/* what the frame's scenery and items leave for two more bodies than the last
frame had */
#define BODY_MATRICES_SPARE 40
/* The same with more than 12 players and more than one view (4 players and 12
bots wanted 1,046 on Rat Race, 806 on Prisoner; one view with 15 bots 604), or
once a frame filled most of the usual ones (4 players and 8 bots on Rat Race):
blocks of this size for the map (n64_render_many_players), where the heap has
MATRICES_MANY_SPARE beside them with the level loaded: most models are still
to come. The usual blocks, up to 120 KB, lie idle meanwhile */
#define MATRICES_MANY 1152
#define MATRICES_MANY_SPARE (1024 * 1024)
#define FRAMES_IN_FLIGHT 3

struct models_header
{
	char magic[4];
	uint32_t version;
	uint16_t texture_count, model_count, region_count, permutation_count;
	uint16_t geometry_count, batch_count, segment_count, slide_count;
	uint32_t textures_offset, models_offset, regions_offset, permutations_offset;
	uint32_t geometries_offset, batches_offset, segments_offset;
	uint32_t vertices_offset, indices_offset;
};

struct model_record
{
	uint16_t tag_index;
	uint8_t node_count;
	/* its far version is some of its own cards: a tree of a level with far
	hills (tools/n64/far_cards.py, n64_horizon.h HORIZON_TREES) */
	uint8_t far_cards : 1, region_count : 7;
	uint16_t first_region;
	/* its vertices are stored at 1 / 2^scale_shift of its size (0 but for a few
	longer than their 16 bits reach: models.py scale_shift) */
	uint16_t scale_shift;
	uint16_t first_batch, batch_count;
	/* the model's vertices, then its indices: rom:/mdl/<data_name>.bin
	(shared by content) */
	char data_name[16];
	uint32_t vertex_bytes, index_bytes;
	/* its far version's batches (after first_batch), or none */
	uint16_t far_first, far_count;
};
struct region_record { uint16_t permutation_count, first_permutation; };
/* a permutation record's bit (below it the geometry's index): the geometry
drawn without its energy-shield batches (MATERIAL_SHIELD), and the model's
far version too while an object shows it, if that has any -- a Covenant
shield stand's depleted shield (tools/n64/models.py PERMUTATION_NO_SHIELD) */
#define PERMUTATION_NO_SHIELD 0x4000
struct geometry_record { uint16_t first_batch, batch_count; };
struct model_batch
{
	int16_t texture;
	uint16_t flags;
	uint8_t segment_count, triangle_count;
	uint16_t first_segment;
	uint32_t index_offset;
};
struct model_segment { uint8_t node, slot, count, pad; uint32_t vertex_pair_offset; };

/* Models and their textures are read from the cartridge when first drawn
and dropped, least recently drawn first, past this size (a model drawn in
the last frames in flight stays). A texture stays while a loaded model
uses it: each batch's texture and render mode are recorded with it. */
#define MODEL_CACHE_BYTES (448 * 1024)
/* ... and how far past it a projectile's model may load (a few KB each): it
drops no model for its room (load_model), so with the cache full a grenade in
flight was a dot, however much heap was free */
#define PROJECTILE_CACHE_BYTES (32 * 1024)
/* heap a model load leaves free (the game's own allocations, rspq's) */
#define MODEL_HEAP_MARGIN (96 * 1024)
/* ... while far hills are there, whose heap (more than that margin) is given back
as the next frame begins once a load finds no room, or less than this is free */
#define HILLS_MODEL_HEAP_MARGIN (64 * 1024)
/* the heap the local player's view model's load leaves free on the PC
Expansion cartridge with one or two players (load_model): the gun is kept
once loaded, but on Infinity its load found the heap short where the
program was a few KB larger. What came after such a load with no margin
of its own (the HUD's images and recordings, libdragon's uncached blocks,
which have N64_UNCACHED_RESERVE besides) took at most 32 KB of the heap in
test runs: the free heap stayed at 55 KB or more, near the least that
MODEL_HEAP_MARGIN left in the long test runs (58 KB) */
#define VIEW_MODEL_HEAP_MARGIN (80 * 1024)
/* the heap the local player's weapon's load leaves free on the custom
cartridge where the map's HUD is packed, besides the room of the HUD's
critical sprites wanted and missing (load_model): HUD_HEAP_RESERVE, the
most the game itself took in play, which the critical sprites leave too
(n64_hud.c). With MODEL_HEAP_MARGIN, on Yoyorast Island the heap in play
never had room for the weapon, with one player or four, and the gun was
never drawn; with four players and the HUD's images loaded first, 70 KB
was free there and the assault rifle's load (its half-size first-person
textures) asks about 35 KB besides the margin: it loads with 32 KB, not
with 40 */
#define CUSTOM_VIEW_MODEL_HEAP_MARGIN (32 * 1024)
/* the frames after a view model gave way for the HUD's critical sprites
(view_models_give_way) in which none gives way again, and the most frames
the view models wait for the HUD's first critical pass on a map
(load_model) */
#define GIVE_WAY_FRAMES 600
#define FIRST_PASS_FRAMES 30

struct loaded_model
{
	/* its vertices and indices; each batch's setup (render mode, texture)
	and its loads (node matrices from the segment the object sets) and
	triangles, recorded once */
	uint8_t *data;
	rspq_block_t **setups, **blocks;
	unsigned long last_drawn;
	/* the frame it was last drawn in a first-person view (0: never) */
	unsigned long first_person_drawn;
	/* the frame from which load_model may try it again (0: any): the frame
	+ 1 where one of its textures, or its push-out, found no room in a frame,
	and ARMS_HOLD_FRAMES on where it is the arms and was pushed out */
	unsigned long texture_refused;
	/* the bytes it and the textures it read count for, while only objects
	past the game's range drew it (models.far_bytes) */
	unsigned long far_bytes;
	/* the frame until which it is not asked for again for such an object */
	unsigned long far_refused;
	/* its tier (n64.h N64_TIER_*): the highest a view drew it at in the
	frames in flight, and the frame that set it */
	unsigned char tier;
	/* drawn as the first-person arms (render_object) */
	unsigned char arms;
	/* (the heap its load took besides the textures it read, in 16-byte
	units, rounded up: push_out_can) */
	uint16_t cost16;
	unsigned long tier_drawn;
	/* the frame until which its load pushes out no model, for the room or
	for a piece: PUSH_HOLD_FRAMES after a push-out that found no room, and
	after a piece's search that found no stretch to drop (nothing pushed
	out then: push_out_for_piece) */
	unsigned long push_held;
	/* its loads told apart: one more each time it is dropped (a draw or
	stand-in queued against one load is not another's) */
	uint16_t generation;
	/* drawn at its tier only as an obstacle at the actors' rank with
	OBSTACLE STAND-INS off, in the frames in flight: the local player's
	view model's load may push it out (load_model, render_object,
	push_out_may) */
	unsigned char gun_first;
	/* the view that last drew it in first person (first_person_drawn;
	switched_view_model) */
	unsigned char first_person_view;
	/* its nodes' boxes are known (model_boxes), from its first load on */
	unsigned char boxed;
};

/* what a node's vertices reach, in its own space, as they are stored */
struct node_box { int16_t low[3], high[3]; };

static struct
{
	uint8_t *data; /* the tables */
	struct models_header *header;
	struct level_texture *textures;
	struct model_record *models;
	struct region_record *regions;
	int16_t *permutations;
	struct geometry_record *geometries;
	struct model_batch *batches;
	struct model_segment *segments;
	char path[64], map_name[32];
	struct loaded_model *loaded;
	unsigned long loaded_bytes;
	sprite_t **sprites;
	unsigned short *texture_users;
	unsigned long *texture_size;
	unsigned long *texture_allocation;
	unsigned long texture_bytes;
	/* how much of loaded_bytes and texture_bytes only objects past the
	game's range need, before far hills: nothing nearer has less room for
	it (load_model) */
	unsigned long far_bytes;
	/* models that found no room, this frame and the last (drawn as nothing:
	the FPS counter's) */
	int missing, missing_last;
	/* tag index -> model record, or NULL */
	struct model_record **by_tag;
	int tag_count;
	unsigned long reads, texture_reads;
	/* model loads refused for want of room for a texture (load_model) */
	unsigned long texture_refusals;
	/* models pushed out (push_out_drop): item, obstacle and decoration
	models, for a higher tier's room (load_model) or its piece
	(push_out_for_piece), and for the HUD's images
	(n64_render_push_out_for_hud) */
	unsigned long pushed_out;
#ifdef HALO_N64_CUSTOM_MAPS
	/* the frame until which no view model gives way for the HUD
	(view_models_give_way); the first frame a view model waited for the
	HUD's first critical pass (load_model) */
	unsigned long give_way_held, first_pass_wait;
#endif
	/* the models' nodes' boxes, a model after the other, on a map whose sight
	table has objects (object_hidden), or NULL */
	struct node_box *boxes;
	/* by batch: the batches alike from it on (RUN_LENGTH) and whether a run
	starts there (RUN_HEAD) -- see mark_batch_runs */
	uint8_t *runs;
	/* (the sliding textures' rates, texture_slide: last, so that no member
	before it moves) */
	struct texture_slide *slides;
} models;

#define RUN_HEAD 0x80
#define RUN_LENGTH 0x7F

#define SEGMENT_NODE_MATRICES T3D_SEGMENT_1

/* debug switches: files on the cartridge (port.json "flags") */
static int debug_overview;
/* debugging: wait for the RSP and RDP after each part of a view, so that
the parts' times include the hardware's (and the frame is slower) */
static int debug_gpu_time;
/* debugging (port.json flag "debug_rdpq_log=<frame>", with "debug_rdpq"):
the RDP commands of that frame and the next in the log, with where they
are in memory and markers at the frame's start, its depth clears and its
end */
static unsigned long debug_rdpq_log_frame;

static void gpu_time_sync(void)
{
	if (debug_gpu_time)
	{
		rdpq_fence();
		rspq_wait();
	}
}

/* the parts of a view, timed: the time since the last change goes to the
part that was under way (with debug_gpu_time, once the RSP and RDP are
done with it) */
enum { PHASE_NONE, PHASE_LEVEL, PHASE_OBJECTS, PHASE_FIRST_PERSON, PHASE_HUD };
static void render_phase(int phase);
static int debug_untextured;
/* measuring: the level's front faces culled (what transforming and
rejecting its triangles costs) */
static int debug_cull_front;
/* measuring: 1, the level's vertices without its triangles; 2, its
materials without its batches */
static int debug_level_parts;
/* measuring the fog: 1, nothing left out past it; 2, no fog; 3, fog far
away */
static int debug_fog_test;

static struct
{
	T3DViewport viewports[MAXIMUM_VIEWS];
	int view_count;
	surface_t *surface;
	unsigned long frame_index;
	unsigned long triangles, batches, clusters, objects;
	/* microseconds of CPU in the level, objects and first-person models,
	and frames, over the statistics window */
	unsigned long long level_ticks, object_ticks, first_person_ticks, draw_ticks, window_start;
	unsigned long long hud_ticks;
	int phase;
	unsigned long phase_start;
	int first_person;
	/* the view's eye (world units) and how many pixels a unit at distance
	one covers, for leaving out objects too small to see */
	float eye[3], pixels_per_unit;
	/* the eye its objects are culled from, and the drawn eye minus it
	(n64_render_view_cull_eye; else the drawn eye and 0) */
	float cull_eye[3], cull_shift[3];
	color_t clear_color;
	T3DMat4FP *matrices[FRAMES_IN_FLIGHT];
	int matrix_count, matrix_room;
	/* of them, those of the bodies, the vehicles, what a unit carries and the
	views' own weapons and arms, those that found no room too: this frame's
	and the last frame's */
	int body_matrices, body_matrices_last;
	/* (in a game of more than 12 players the usual blocks,
	n64_render_many_players; whether that game asked) */
	T3DMat4FP *matrices_usual[FRAMES_IN_FLIGHT];
	int matrices_many_asked;
	/* the game's local players (n64_render_set_players) */
	int players;
	T3DViewport *viewport;
	int current_texture;
	float fov;
	/* each view's rectangle, for the crosshairs drawn after the 3D */
	short rects[MAXIMUM_VIEWS][4];
	/* the FPS counter: frames shown in the last second */
	unsigned long long fps_window_start;
	int fps_frames;
	int fps;
	int hide_counter;
	/* chunky mode's level (0 off, 1 medium, 2 chunky): as asked
	(n64_render_set_chunky), and in this frame; whether the current view's
	narrower picture is still to be widened */
	int want_chunky, chunky;
	int unstretched;
	/* the current view's width over its height */
	float aspect;
#if LEVEL_MISTS
	/* the game's tick (n64_view.tick) */
	long tick;
#endif
	/* the views this frame (n64_render_set_view_count) */
	int view_total;
	/* the next frame's views in the game's 640x480 layout
	(n64_render_set_view_bounds), and whether this frame's colour clear
	was left out, and for which sky (CLEAR_BY_SPACE, CLEAR_BY_GRADIENT) */
	short view_bounds[MAXIMUM_VIEWS][4];
	int view_bounds_count;
	int clear_left_out;
	/* the draw distance and its fog (n64_render_set_fog) */
	int fog;
	color_t fog_color;
	float fog_start, fog_end;
	/* the current view's camera (for its particles): its axes, near and far
	planes, its local player, whether its world particles are drawn */
	float right[3], up[3], forward[3];
	float z_near, z_far;
	int local_player;
	int world_particles_drawn;
	/* how far the game's views show anything as the game reckons
	(n64_render_visible_range), and where they begin to fade: the fog that it
	asked for; whether this frame's views draw the level's far hills past it, in
	Halo's fog (n64_render_set_horizon_fog), and that fog's colour (what is
	behind the hills keeps fog_color) */
	float visible_range, near_fog_start;
	int horizon;
	color_t horizon_color;
	/* something nearer found no heap in this frame: the hills give theirs back
	at the next one's start: when it lasts (model_missing). The first and the last
	of the frames in a row in which something found none */
	int horizon_unwanted;
	unsigned long short_first, short_last;
} renderer;

/* the game's last tick, in microseconds (n64_game.c), for the counter */
unsigned long n64_last_tick_us;
/* the CPU's time in the last frame's drawing, from the frame's start to its
end, and the RSP/RDP queue's wait inside n64_render_frame_end */
static unsigned long render_start_ticks, render_cpu_us, render_wait_us;

void n64_render_set_clear_color(unsigned long rgb)
{
	renderer.clear_color = RGBA32((rgb >> 16) & 0xFF, (rgb >> 8) & 0xFF, rgb & 0xFF, 0xFF);
}

/* (long_objects_draw) */
static void long_objects_draw(void);
static T3DViewport long_viewport;
static int long_object_count;
static int long_drawing;

static void load_models(const char *map_name);
static void load_level_horizon(const char *level_path);
static void free_horizon_modes(void);
static unsigned long horizon_bytes(void);
static int horizon_give_way(unsigned long bytes);
static int horizon_matrices_fit(int count, int share, int player);
static T3DMat4FP *horizon_matrices_take(int count, int player);
static int horizon_matrices_have(const T3DMat4FP *matrices);
static const struct painted_skyline *horizon_skyline(void);
static void flush_draws(void);
static void standin_load(const char *map_name);
static void standin_unload(void);

static int view_model_quality;
/* Settings: VIEW MODEL "OFF IN SPLIT": the low models, not drawn with three
or four views. Drawing them was the dearest part of a four-player frame
(Blood Gulch in ares: 16.8 fps drawn, 24.6 posed but not drawn) -- posed
all the same: the game takes a local player's shots from its first-person
weapon's markers */
static int view_models_hidden_in_split;

void n64_render_set_view_model_quality(int quality)
{
	view_models_hidden_in_split = quality == 3;
	view_model_quality = quality < 0 || quality == 3 ? 0 : quality > 2 ? 2 : quality;
}

int n64_render_view_models_hidden(void)
{
	return view_models_hidden_in_split && renderer.view_total > 2;
}

/* Settings: ARMS (n64.h): whether this game leaves the first-person arms
out, decided as it starts (AUTO: by the system's speed, which is measured
once and then holds, so the arms do not change during a game). Left out,
they are not drawn and so not loaded: the model cache loads a model when
it is drawn */
static int arms_hidden;

void n64_render_set_arms(int arms)
{
	arms_hidden = arms == N64_ARMS_OFF || (arms == N64_ARMS_AUTO && n64_render_slow());
}

int n64_render_arms_hidden(void)
{
	return arms_hidden;
}

/* Settings: FAR HILLS (n64.h) */
int n64_far_hills;

/* the game's views (objects.c: with three or four, every biped's pose
every other tick) */
int n64_view_total;

void n64_render_set_view_count(int count)
{
	renderer.view_total = count;
	n64_view_total = count;
	n64_particles_set_view_count(count);
}

void n64_render_set_view_bounds(const short *bounds, int count)
{
	renderer.view_bounds_count = count < 0 || count > MAXIMUM_VIEWS ? 0 : count;
	for (int i = 0; i < renderer.view_bounds_count * 4; i++)
		renderer.view_bounds[i / 4][i % 4] = bounds[i];
}

/* the frame's colour clear left out: each view's stars write every pixel
of it (draw_space_sky); each view's sky gradient, or an open map's painted
sky, and a fill of the rows below it do (draw_sky, draw_painted_sky) */
#define CLEAR_BY_SPACE 1
#define CLEAR_BY_GRADIENT 2

/* whether the views given for this frame (n64_render_set_view_bounds),
placed as render_frame places them (n64_render_layout_scale_x, _y), cover
the whole picture: inside it, none over another, their areas adding up to
its area. Halo's layouts for one to four players all do (three: a half
over two quarters); a layout that does not keeps its clear. full_width:
whether every view is as wide as the picture (one and two views) */
static int views_tile_picture(int *full_width)
{
	float scale_x = n64_render_layout_scale_x(), scale_y = n64_render_layout_scale_y();
	short rects[MAXIMUM_VIEWS][4];
	long area = 0;
	int count = renderer.view_bounds_count;

	*full_width = 0;
	if (count < 1 || !renderer.surface)
		return 0;
	*full_width = 1;
	for (int i = 0; i < count; i++)
	{
		short *r = rects[i];

		r[0] = (short)(renderer.view_bounds[i][0] * scale_x);
		r[1] = (short)(renderer.view_bounds[i][1] * scale_y);
		r[2] = (short)(renderer.view_bounds[i][2] * scale_x);
		r[3] = (short)(renderer.view_bounds[i][3] * scale_y);
		if (r[0] < 0 || r[1] < 0 || r[2] > renderer.surface->width || r[3] > renderer.surface->height ||
			r[2] <= r[0] || r[3] <= r[1])
			return 0;
		for (int j = 0; j < i; j++)
		{
			if (r[0] < rects[j][2] && rects[j][0] < r[2] && r[1] < rects[j][3] && rects[j][1] < r[3])
				return 0;
		}
		area += (long)(r[2] - r[0]) * (r[3] - r[1]);
		*full_width &= r[0] == 0 && r[2] == renderer.surface->width;
	}
	return area == (long)renderer.surface->width * renderer.surface->height;
}

void n64_render_set_fog(unsigned long rgb, float start, float end)
{
	/* (measuring, "debug_fog_test": 2 no fog, 3 fog far away) */
	if (debug_fog_test == 2)
		end = 0.f;
	if (debug_fog_test == 3 || debug_fog_test == 5)
	{
		start = 1000.f;
		end = 2000.f;
	}
	renderer.fog = end > 0.f;
	renderer.fog_color = RGBA32((rgb >> 16) & 0xFF, (rgb >> 8) & 0xFF, rgb & 0xFF, 0xFF);
	renderer.fog_start = start;
	renderer.fog_end = end;
	renderer.near_fog_start = start;
	renderer.visible_range = end;
	renderer.horizon = 0;
}

/* ---------- the sky behind a view (n64_render_set_sky) */

static const float sky_stop_degrees[N64_SKY_STOPS] = {0.f, 15.f, 30.f, 50.f, 90.f};
static float sky_colors[N64_SKY_STOPS][3];
static int sky_set;

void n64_render_set_sky(const unsigned long *colors)
{
	sky_set = colors != NULL;
	for (int i = 0; colors && i < N64_SKY_STOPS; i++)
	{
		sky_colors[i][0] = ((colors[i] >> 16) & 0xFF) / 255.f;
		sky_colors[i][1] = ((colors[i] >> 8) & 0xFF) / 255.f;
		sky_colors[i][2] = (colors[i] & 0xFF) / 255.f;
	}
}

/* the sky's colour at a height above the horizon (degrees) */
static void sky_color_at(float degrees, float *rgb)
{
	int i = 0;
	float f;

	if (degrees <= sky_stop_degrees[0])
		degrees = sky_stop_degrees[0];
	while (i < N64_SKY_STOPS - 2 && degrees > sky_stop_degrees[i + 1])
		i++;
	f = (degrees - sky_stop_degrees[i]) / (sky_stop_degrees[i + 1] - sky_stop_degrees[i]);
	if (f > 1.f)
		f = 1.f;
	for (int k = 0; k < 3; k++)
		rgb[k] = sky_colors[i][k] + (sky_colors[i + 1][k] - sky_colors[i][k]) * f;
}

/* The sky from the horizon up, in strips of the view whose rows take the
sky's colour at their height (the eye's up is the world's, but for a
vehicle's tilt). Below the horizon the frame is cleared to the fog's
colour, the sky's at the horizon (the game's table: n64_render_game.c),
so the level fades into it where it ends. In one and two views (as wide
as the picture) the frame's clear is left out (CLEAR_BY_GRADIENT): the
rows no strip draws are filled with that colour here, as the clear would
have left them, a row more into the strips, which draw over it -- the
same pixels; the fill-mode clear then writes only below the horizon, not
again under the strips */
#define SKY_STRIPS 12

static int chunky_width(int width);
static void clear_view_color(const struct n64_view *view);

static void draw_sky(const struct n64_view *view)
{
	float x0 = (float)view->x0, x1 = (float)(view->x0 + chunky_width(view->x1 - view->x0));
	float y0 = (float)view->y0, y1 = (float)view->y1;
	float middle = (y0 + y1) * 0.5f;
	float rows[SKY_STRIPS + 1], degrees[SKY_STRIPS + 1], colors[SKY_STRIPS + 1][3];

	if (!sky_set || !renderer.fog || renderer.pixels_per_unit <= 0.f)
	{
		/* (the frame's clear left out for a gradient that cannot be
		drawn: the view cleared as the frame would have been) */
		if (renderer.clear_left_out == CLEAR_BY_GRADIENT)
			clear_view_color(view);
		return;
	}
	for (int k = 0; k <= SKY_STRIPS; k++)
	{
		/* the row's direction: forward, and up by its distance from the
		view's middle over the pixels a unit away */
		float t = (middle - (y0 + (y1 - y0) * k / SKY_STRIPS)) / renderer.pixels_per_unit;
		float sine = (renderer.forward[2] + renderer.up[2] * t) / sqrtf(1.f + t * t);

		rows[k] = y0 + (y1 - y0) * k / SKY_STRIPS;
		degrees[k] = asinf(sine > 1.f ? 1.f : sine < -1.f ? -1.f : sine) * (180.f / (float)M_PI);
		sky_color_at(degrees[k], colors[k]);
	}
	rdpq_mode_push();
	if (renderer.clear_left_out == CLEAR_BY_GRADIENT)
	{
		/* each run of strips left out (below the horizon), filled */
		rdpq_set_mode_fill(renderer.fog_color);
		for (int k = 0; k < SKY_STRIPS;)
		{
			int end = k;

			while (end < SKY_STRIPS && degrees[end] <= 0.f && degrees[end + 1] <= 0.f)
				end++;
			if (end > k)
			{
				int top = (int)floorf(rows[k]) - 1, bottom = (int)ceilf(rows[end]) + 1;

				rdpq_fill_rectangle(view->x0, top < view->y0 ? view->y0 : top, view->x1,
					bottom > view->y1 ? view->y1 : bottom);
			}
			k = end + 1;
		}
	}
	rdpq_set_mode_standard();
	rdpq_mode_combiner(RDPQ_COMBINER_SHADE);
	rdpq_mode_dithering(DITHER_SQUARE_SQUARE);
	for (int k = 0; k < SKY_STRIPS; k++)
	{
		float *a = colors[k], *b = colors[k + 1];
		float v0[6] = {x0, rows[k], a[0], a[1], a[2], 1.f};
		float v1[6] = {x1, rows[k], a[0], a[1], a[2], 1.f};
		float v2[6] = {x0, rows[k + 1], b[0], b[1], b[2], 1.f};
		float v3[6] = {x1, rows[k + 1], b[0], b[1], b[2], 1.f};

		/* (all below the horizon: the clear colour is the sky there) */
		if (degrees[k] <= 0.f && degrees[k + 1] <= 0.f)
			continue;
		rdpq_triangle(&TRIFMT_SHADE, v0, v1, v2);
		rdpq_triangle(&TRIFMT_SHADE, v1, v3, v2);
	}
	rdpq_mode_pop();
}

/* a view's colour cleared as the frame's start clears the picture (when
that clear was left out for a sky that cannot draw): a 1-cycle rectangle
under the view's scissor, its colour the fill's (no dither, the coverage
bit set), as clear_depth's narrow rectangle */
static void clear_view_color(const struct n64_view *view)
{
	rdpq_mode_push();
	rdpq_set_other_modes_raw(SOM_CYCLE_1 | SOM_RGBDITHER_NONE | SOM_ALPHADITHER_NONE | SOM_COVERAGE_DEST_ZAP);
	rdpq_set_combiner_raw(RDPQ_COMBINER_FLAT);
	rdpq_set_prim_color(renderer.fog ? renderer.fog_color : renderer.clear_color);
	rdpq_fill_rectangle(view->x0, view->y0, view->x1, view->y1);
	rdpq_mode_pop();
}

/* ---------- a space map's sky (levels/<map>.sky, tools/n64/sky.py)

Halo draws Boarding Action's and Derelict's sky model about the eye: a dome
of stars, the planet Threshold, the moon Basis and a galaxy band. Here: the
dome as one repeating star tile (its bands of rows side by side), screen-
space rectangles across each view (copy mode: four pixels a clock, as the
frame's clear), slid by the view's yaw and pitch; the other parts with
their own geometry and small textures, projected with the camera's
rotation alone (no depth test or write), in front of the
stars, before the level: the galaxy (which Halo adds to what is behind it)
blended over the stars by its texels' intensity, its colour on a ramp
between two colours by the same intensity; Threshold and Basis each an
opaque disc and a soft rim blended over what is behind it. The stars write
every pixel of the view, so the frame's colour clear is left out where they
cover every view (n64_render_set_view_bounds). Memory: the file, its sprites
and recorded blocks, only on a map that has one, taken once the map's
display is settled (the high and ultra detail buffers are made at the first
frame) and only with room to spare. */

/* a feature's flags (levels/<map>.sky):
- the galaxy's soft blend: an intensity texture, I, as the blend's alpha,
  the colour (ENV - PRIM) x I + PRIM: out = colour x I + behind x (1 - I);
- a planet: an opaque disc (a polygon, its CI8 texture loaded in strips
  that fit TMEM beside the palette, dithered), then its rim: rings of
  corners about the disc, their colours and alphas Halo's bitmap's there
  (a thin glow), blended over what is behind it. The rim's first ring is
  the disc's outline: the same corners, so no crack opens between them */
#define SPACE_GLOW 2
#define SPACE_PLANET 4

struct space_feature
{
	sprite_t *sprite;
	int vertex_count, triangle_count, flags, width, height;
	/* (SPACE_GLOW) the colour at intensity 0 (PRIM) and 1 (ENV) */
	color_t low, high;
	const float *vertices; /* x y z s t */
	const uint8_t *triangles;
	float center[3], cosine;
	/* the vertices for tiny3d (uncached): position x SPACE_FIXED, uv; a
	planet's disc: its outline's corners */
	T3DVertPacked *pairs;
	/* (SPACE_PLANET) its rings' count, its strips (u16 s0 t0 s1 t1, the
	texels to load, and the count of the triangles that follow), and its
	rim's corners: corner after corner (the first again at the end), each
	ring's, with its colour */
	int rings, strip_count;
	const uint8_t *strips;
	T3DVertPacked *rim;
	/* recorded once: its texture, vertices and triangles; a planet's rim */
	rspq_block_t *block, *rim_block;
};

/* the features' positions (the model's / 20,000: about 0.3 to 1.4) in
tiny3d's 16 bits, and the radius (world units) the matrix puts them at,
about the eye: inside the far plane, no depth tested or written, no fog */
#define SPACE_FIXED 16384.f
#define SPACE_RADIUS 30.f

static struct
{
	int count;
	color_t backdrop;
	sprite_t *stars;
	struct space_feature *features;
	uint8_t *data;
	/* a painted sky's header (the file is drawn from as it is), or NULL */
	const struct painted_header *painted;
	/* whether this view shows it, and the planes about its boxes there (the
	batches' units; the near and the far one hold everything): draw_level's
	walls past the fog's end */
	int in_view;
	T3DFrustum sight;
	unsigned long bytes;
	/* each view's matrix, a set a frame in flight (the RSP may still read
	an earlier frame's while this one is built) */
	T3DMat4FP *matrices;
	/* recorded once: the stars' mode and texture (copy mode), the
	features' modes (SPACE_MODE_*) */
	rspq_block_t *stars_block, *modes[3];
	/* the map whose sky is still to be loaded (space_sky_load_pending) */
	char pending[32];
} space;

static void space_sky_unload(void)
{
	if (!space.data)
		return;
	rspq_wait();
	for (int i = 0; space.features && i < space.count; i++)
	{
		if (space.features[i].sprite)
			sprite_free(space.features[i].sprite);
		if (space.features[i].pairs)
			free_uncached(space.features[i].pairs);
		if (space.features[i].rim)
			free_uncached(space.features[i].rim);
		if (space.features[i].block)
			rspq_block_free(space.features[i].block);
		if (space.features[i].rim_block)
			rspq_block_free(space.features[i].rim_block);
	}
	if (space.stars_block)
		rspq_block_free(space.stars_block);
	for (int i = 0; i < 3; i++)
	{
		if (space.modes[i])
			rspq_block_free(space.modes[i]);
	}
	if (space.stars)
		sprite_free(space.stars);
	if (space.matrices)
		free_uncached(space.matrices);
	free(space.features);
	free(space.data);
	memset(&space, 0, sizeof(space));
}

/* the features' modes: the galaxy's blend, a planet's disc, its rim */
enum
{
	SPACE_MODE_GLOW,
	SPACE_MODE_DISC,
	SPACE_MODE_RIM
};

/* vertex v of a tiny3d pair array: a position (x SPACE_FIXED), texture
coordinates (texels) and a colour (0xRRGGBBAA) */
static void space_vertex(T3DVertPacked *pairs, int v, const float *x, float s, float t, uint32_t rgba)
{
	T3DVertPacked *pair = &pairs[v / 2];
	int16_t *pos = v & 1 ? pair->posB : pair->posA;
	int16_t *st = v & 1 ? pair->stB : pair->stA;

	for (int k = 0; k < 3; k++)
		pos[k] = (int16_t)(x[k] * SPACE_FIXED);
	st[0] = (int16_t)(s * 32.f);
	st[1] = (int16_t)(t * 32.f);
	*(v & 1 ? &pair->normB : &pair->normA) = 0;
	*(v & 1 ? &pair->rgbaB : &pair->rgbaA) = rgba;
}

/* a cone about its directions that holds these points (x y z, stride
floats apart), for the views' culling */
static void space_cone(struct space_feature *f, const float *points, int count, int stride)
{
	float sum[3] = {0, 0, 0}, length;

	for (int v = 0; v < count; v++)
	{
		const float *x = points + v * stride;
		float n = sqrtf(x[0] * x[0] + x[1] * x[1] + x[2] * x[2]);

		for (int k = 0; k < 3; k++)
			sum[k] += x[k] / n;
	}
	length = sqrtf(sum[0] * sum[0] + sum[1] * sum[1] + sum[2] * sum[2]);
	for (int k = 0; k < 3; k++)
		f->center[k] = length > 0.f ? sum[k] / length : 0.f;
	f->cosine = 1.f;
	for (int v = 0; v < count; v++)
	{
		const float *x = points + v * stride;
		float n = sqrtf(x[0] * x[0] + x[1] * x[1] + x[2] * x[2]);
		float c = (x[0] * f->center[0] + x[1] * f->center[1] + x[2] * f->center[2]) / n;

		if (c < f->cosine)
			f->cosine = c;
	}
}

/* a planet's body (levels/<map>.sky, tools/n64/sky.py): its corners made
on its quad's plane (O + u U + v V, u and v 0 to 1 over its bitmap): the
disc's (its outline, with texture coordinates: texel k's value at k + 0.5,
as Halo's) and the rim's (each ring's, with its colour); the cone that
holds the outer ring. The body's end, or NULL when it does not fit or its
strips or triangles do not fit the texture and the outline; without its
texture, or memory for the corners, f->pairs or f->rim stays NULL (not
drawn) */
static uint8_t *space_planet_load(struct space_feature *f, uint8_t *p, const uint8_t *end)
{
	int corners = f->vertex_count, rings, total = 0;
	const float *plane, *radius, *cs;
	const uint8_t *colours, *strip, *triangle;
	float outer[T3D_VERTEX_CACHE_SIZE * 3];

	if (p + 4 > end)
		return NULL;
	rings = (p[0] << 8) | p[1];
	f->strip_count = (p[2] << 8) | p[3];
	plane = (const float *)(p + 4);
	radius = plane + 9;
	cs = radius + rings;
	colours = (const uint8_t *)(cs + corners * 2);
	f->strips = colours + rings * corners * 4;
	triangle = f->strips + ((f->strip_count * 10 + 3) & ~3);
	p = (uint8_t *)triangle + ((f->triangle_count * 3 + 3) & ~3);
	if (p > end || rings < 2 || rings > T3D_VERTEX_CACHE_SIZE / 3 || corners < 3 || corners > T3D_VERTEX_CACHE_SIZE)
		return NULL;
	f->rings = rings;
	/* (each strip inside the texture, its load within TMEM's 2 KB beside
	the palette; every triangle's corners on the outline) */
	strip = f->strips;
	for (int s = 0; s < f->strip_count; s++, strip += 10)
	{
		int s0 = (strip[0] << 8) | strip[1], t0 = (strip[2] << 8) | strip[3];
		int s1 = (strip[4] << 8) | strip[5], t1 = (strip[6] << 8) | strip[7];

		if (s0 >= s1 || t0 >= t1 || s1 > f->width || t1 > f->height || ((s1 - s0 + 7) & ~7) * (t1 - t0) > 2048)
			return NULL;
		total += (strip[8] << 8) | strip[9];
	}
	if (total != f->triangle_count)
		return NULL;
	for (int t = 0; t < f->triangle_count * 3; t++)
	{
		if (triangle[t] >= corners)
			return NULL;
	}
	f->triangles = triangle;
	/* (its texture as the strips expect it, or the planet is not drawn) */
	if (!f->sprite || sprite_get_format(f->sprite) != FMT_CI8 || f->sprite->width != f->width ||
		f->sprite->height != f->height)
		return p;
	f->pairs = malloc_uncached(sizeof(T3DVertPacked) * ((corners + 1) / 2));
	f->rim = malloc_uncached(sizeof(T3DVertPacked) * (((corners + 1) * rings + 1) / 2));
	for (int k = 0; k <= corners; k++)
	{
		const float *d = cs + (k % corners) * 2;

		for (int j = 0; j < rings; j++)
		{
			const uint8_t *c = colours + (j * corners + k % corners) * 4;
			float u = 0.5f + radius[j] * d[0], v = 0.5f + radius[j] * d[1], x[3];

			for (int q = 0; q < 3; q++)
				x[q] = plane[q] + u * plane[3 + q] + v * plane[6 + q];
			if (f->rim)
				space_vertex(f->rim, k * rings + j, x, 0.f, 0.f,
					((uint32_t)c[0] << 24) | ((uint32_t)c[1] << 16) | ((uint32_t)c[2] << 8) | c[3]);
			if (j == 0 && k < corners && f->pairs)
				space_vertex(f->pairs, k, x, u * f->width - 0.5f, v * f->height - 0.5f, 0xFFFFFFFF);
			if (j == rings - 1 && k < corners)
				memcpy(&outer[k * 3], x, sizeof(x));
		}
	}
	space_cone(f, outer, corners, 3);
	return p;
}

/* the painted sky just read into space.data: checked, its indices made
tiny3d's; 0 when it cannot be drawn, -1 when this game leaves it out */
static int painted_sky_load(long size)
{
	const struct painted_header *h = painted_sky_check(space.data, (uint32_t)size);
	const struct painted_piece *piece;

	if (h && !painted_sky_shown(h, renderer.players, n64_render_slow(), level.horizon != NULL))
		return -1;
	if (!h || !(space.matrices = malloc_uncached(sizeof(T3DMat4FP) * FRAMES_IN_FLIGHT * MAXIMUM_VIEWS)))
		return 0;
	piece = (const struct painted_piece *)(space.data + h->pieces);
	for (int i = 0; i < h->piece_count; i++, piece++)
		t3d_indexbuffer_convert((int16_t *)(space.data + h->indices + piece->indices), piece->index_count);
	/* (the RSP and the RDP read the file's corners, indices and texels) */
	data_cache_hit_writeback(space.data, size);
	space.painted = h;
	return 1;
}

static void space_sky_load(const char *map_name)
{
	char path[64];
	FILE *file;
	long size;
	uint8_t *p, *end;
	unsigned long before = n64_heap_free();

	space_sky_unload();
	snprintf(path, sizeof(path), "rom:/levels/%s.sky", map_name);
	file = fopen(path, "rb");
	if (!file)
		return;
	fseek(file, 0, SEEK_END);
	size = ftell(file);
	fseek(file, 0, SEEK_SET);
	/* (decoration: only with room to spare) */
	if (size < 64 || n64_heap_free() < (unsigned long)size + 256 * 1024 ||
		!(space.data = malloc(size)) || fread(space.data, 1, size, file) != (size_t)size ||
		memcmp(space.data, "H64K", 4) || (!space.data[4] && space.data[5] < 2))
	{
		fclose(file);
		free(space.data);
		space.data = NULL;
		debugf("n64: no space sky (%ld B, %lu KB free)\n", size, n64_heap_free() / 1024);
		return;
	}
	fclose(file);
	if (painted_sky_file(space.data))
	{
		int loaded = painted_sky_load(size);

		if (loaded <= 0)
		{
			space_sky_unload();
			debugf("n64: no painted sky (%ld B, %s)\n", size, !loaded ? "not drawable or no room" :
				"left out: 3 or 4 players at the N64's speed, or an open map without its far hills");
			return;
		}
		space.bytes = before > n64_heap_free() ? before - n64_heap_free() : 0;
		debugf("n64: painted sky %s: %d pieces, %d windows, %ld B file, %lu B of heap\n", map_name,
			space.painted->piece_count, space.painted->window_count, size, space.bytes);
		return;
	}
	space.count = (space.data[6] << 8) | space.data[7];
	space.backdrop = RGBA32(space.data[9], space.data[10], space.data[11], 0xFF);
	space.data[16 + 47] = 0;
	space.stars = sprite_load((const char *)space.data + 16);
	space.features = calloc(space.count ? space.count : 1, sizeof(struct space_feature));
	if (!space.features)
	{
		space.count = 0;
		space_sky_unload();
		debugf("n64: no space sky (no room for its parts)\n");
		return;
	}
	p = space.data + 64;
	end = space.data + size;
	for (int i = 0; i < space.count && space.features; i++)
	{
		struct space_feature *f = &space.features[i];

		if (p + 68 > end)
		{
			space.count = i;
			break;
		}
		p[47] = 0;
		f->sprite = sprite_load((const char *)p);
		f->vertex_count = (p[48] << 8) | p[49];
		f->triangle_count = (p[50] << 8) | p[51];
		f->flags = (p[52] << 8) | p[53];
		f->width = (p[54] << 8) | p[55];
		f->height = (p[56] << 8) | p[57];
		f->low = RGBA32(p[61], p[62], p[63], 0xFF);
		f->high = RGBA32(p[65], p[66], p[67], 0xFF);
		p += 68;
		if (f->flags & SPACE_PLANET)
		{
			if (!(p = space_planet_load(f, p, end)))
			{
				space.count = i;
				break;
			}
			continue;
		}
		f->vertices = (const float *)p;
		f->triangles = p + f->vertex_count * 20;
		if (!(p = (uint8_t *)space_part_end(p, end, f->vertex_count, f->triangle_count)))
		{
			space.count = i;
			break;
		}
		space_cone(f, f->vertices, f->vertex_count, 5);
		f->pairs = malloc_uncached(sizeof(T3DVertPacked) * ((f->vertex_count + 1) / 2));
		for (int v = 0; f->pairs && v < f->vertex_count; v++)
		{
			const float *x = f->vertices + v * 5;

			space_vertex(f->pairs, v, x, x[3], x[4], 0xFFFFFFFF);
		}
	}
	space.matrices = malloc_uncached(sizeof(T3DMat4FP) * FRAMES_IN_FLIGHT * MAXIMUM_VIEWS);
	if (space.stars)
	{
		rspq_block_begin();
		rdpq_set_mode_copy(false);
		rdpq_sprite_upload(TILE0, space.stars, &(rdpq_texparms_t){.s.repeats = REPEAT_INFINITE,
			.t.repeats = REPEAT_INFINITE});
		space.stars_block = rspq_block_end();
	}
	rspq_block_begin();
	rdpq_set_mode_standard();
	rdpq_mode_combiner(RDPQ_COMBINER1((ENV, PRIM, TEX0, PRIM), (0, 0, 0, TEX0)));
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_mode_dithering(DITHER_SQUARE_SQUARE);
	rdpq_mode_persp(true);
	rdpq_mode_filter(FILTER_BILINEAR);
	t3d_state_set_drawflags(T3D_FLAG_TEXTURED);
	space.modes[SPACE_MODE_GLOW] = rspq_block_end();
	rspq_block_begin();
	rdpq_set_mode_standard();
	rdpq_mode_combiner(RDPQ_COMBINER_TEX);
	rdpq_mode_tlut(TLUT_RGBA16);
	rdpq_mode_dithering(DITHER_SQUARE_SQUARE);
	rdpq_mode_persp(true);
	rdpq_mode_filter(FILTER_BILINEAR);
	t3d_state_set_drawflags(T3D_FLAG_TEXTURED);
	space.modes[SPACE_MODE_DISC] = rspq_block_end();
	rspq_block_begin();
	rdpq_set_mode_standard();
	rdpq_mode_combiner(RDPQ_COMBINER_SHADE);
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_mode_dithering(DITHER_SQUARE_SQUARE);
	t3d_state_set_drawflags(T3D_FLAG_SHADED);
	space.modes[SPACE_MODE_RIM] = rspq_block_end();
	for (int i = 0; i < space.count && space.features; i++)
	{
		struct space_feature *f = &space.features[i];

		if (!f->sprite || !f->pairs)
			continue;
		if (f->flags & SPACE_PLANET)
		{
			/* the disc: its palette, its outline's corners, then each strip's
			texels and triangles; the rim: its corners a few columns at a time
			(an even count of corners to each load's start: tiny3d loads
			pairs), each column with the next by two triangles a ring.
			tiny3d's triangles are synced after each strip and each load's
			triangles: before rdpq's next texture load, and before tiny3d's
			next vertex load (a clipped triangle swaps in tiny3d's clipping
			code, which stays until the sync) */
			surface_t surface = sprite_get_pixels(f->sprite);
			const uint8_t *strip = f->strips, *triangle = f->triangles;
			int columns = (T3D_VERTEX_CACHE_SIZE / f->rings - 1) & ~1;

			if (!f->rim)
				continue;
			rspq_block_begin();
			rdpq_tex_upload_tlut(sprite_get_palette(f->sprite), 0, 256);
			t3d_vert_load(f->pairs, 0, f->vertex_count);
			for (int s = 0; s < f->strip_count; s++, strip += 10)
			{
				int count = (strip[8] << 8) | strip[9];

				rdpq_tex_upload_sub(TILE0, &surface, NULL, (strip[0] << 8) | strip[1], (strip[2] << 8) | strip[3],
					(strip[4] << 8) | strip[5], (strip[6] << 8) | strip[7]);
				for (int t = 0; t < count; t++, triangle += 3)
					t3d_tri_draw(triangle[0], triangle[1], triangle[2]);
				t3d_tri_sync();
			}
			f->block = rspq_block_end();
			rspq_block_begin();
			for (int k = 0; k < f->vertex_count; k += columns)
			{
				int last = k + columns < f->vertex_count ? k + columns : f->vertex_count;

				t3d_vert_load(f->rim + k * f->rings / 2, 0, (last - k + 1) * f->rings);
				for (int c = 0; c < last - k; c++)
				{
					for (int j = 0; j + 1 < f->rings; j++)
					{
						int a = c * f->rings + j, b = a + f->rings;

						t3d_tri_draw(a, b, b + 1);
						t3d_tri_draw(a, b + 1, a + 1);
					}
				}
				t3d_tri_sync();
			}
			f->rim_block = rspq_block_end();
			continue;
		}
		rspq_block_begin();
		if (f->flags & SPACE_GLOW)
		{
			/* (PRIM: the models that use it set it again; ENV: the
			level's white after the sky) */
			rdpq_set_prim_color(f->low);
			rdpq_set_env_color(f->high);
		}
		rdpq_sprite_upload(TILE0, f->sprite, NULL);
		t3d_vert_load(f->pairs, 0, f->vertex_count);
		for (int t = 0; t < f->triangle_count; t++)
			t3d_tri_draw(f->triangles[t * 3], f->triangles[t * 3 + 1], f->triangles[t * 3 + 2]);
		t3d_tri_sync();
		f->block = rspq_block_end();
	}
	space.bytes = before > n64_heap_free() ? before - n64_heap_free() : 0;
	debugf("n64: space sky %s: %d features, %ld B file, %lu B of heap\n", map_name, space.count, size, space.bytes);
}

/* the sky asked for at the level's load, loaded at the first frame whose
display is settled (n64_render_frame_begin, before the frame's commands) */
static void space_sky_load_pending(void)
{
	char map_name[sizeof(space.pending)];

	if (!space.pending[0])
		return;
	memcpy(map_name, space.pending, sizeof(map_name));
	space.pending[0] = 0;
	space_sky_load(map_name);
}

/* whether the space sky's stars will write every pixel of each view */
static int space_sky_covers(void)
{
	return space.data && space.stars_block;
}

/* whether the views show an open map's sky, in the gradient's place: over their
far hills alone */
static int open_sky_shown(void)
{
	return space.painted && !space.painted->window_count && renderer.horizon && renderer.pixels_per_unit > 0.f;
}

/* the sky's parts about the eye: its position, the camera's turn (tiny3d's
camera matrix, under it on the stack) */
static void space_sky_push(void)
{
	T3DMat4FP *matrix = &space.matrices[(renderer.frame_index % FRAMES_IN_FLIGHT) * MAXIMUM_VIEWS +
		(renderer.view_count - 1 < 0 ? 0 : renderer.view_count - 1) % MAXIMUM_VIEWS];
	float scale = SPACE_RADIUS * WORLD_SCALE / SPACE_FIXED;
	float scales[3] = {scale, scale, scale}, turn[3] = {0.f, 0.f, 0.f};
	float at[3] = {renderer.eye[0] * WORLD_SCALE, renderer.eye[1] * WORLD_SCALE, renderer.eye[2] * WORLD_SCALE};

	t3d_mat4fp_from_srt_euler(matrix, scales, turn, at);
	t3d_matrix_push(matrix);
}

/* ---------- a planet's sky (levels/<map>.sky, n64_painted_sky.h)

Halo's sky model of a clear afternoon: a dome, Threshold, Basis, the ring
and the clouds, one blended over another. Here nothing is blended: the
converter works out what Halo's layers come to in each direction, and cuts
that into opaque pieces (Threshold, Basis and the ring over the dome), each
drawn in one RDP cycle, without depth: its corners' colours, and a 4-bit
texture that takes them toward one colour. It is drawn before the level, in
the boxes of the view where the map's windows show the sky (the level then
covers what is not window), so that a view without a window in sight costs a
few tests. An open map's is drawn down to its skyline (horizon_skyline), before
the level's far hills. Only there are Halo's stars, a texture of their own. */

#define PAINTED_SKY_MODE (SOM_CYCLE_1 | SOM_TEXTURE_PERSP | SOM_SAMPLE_BILINEAR | SOM_TF0_RGB | SOM_TF1_RGB | \
	SOM_RGBDITHER_SQUARE | SOM_ALPHADITHER_NONE | SOM_COVERAGE_DEST_ZAP)

/* (the stars' texels are 1.5 pixels of a whole view, 320 wide: in a scope they
would be large squares, so a view under this angle, in radians, has none) */
#define PAINTED_STARS_ANGLE 0.6f

/* a painted sky's texture, or its part, into TMEM, and its full texels'
colour */
static void painted_sky_texture(const struct painted_texture *texture)
{
	uint8_t *texels = space.data + space.painted->texels + texture->texels;
	struct painted_tile tile = painted_texture_tile(texture);

	rdpq_set_texture_image_raw(0, PhysicalAddr(texels), FMT_I8, texture->stride, texture->height);
	rdpq_set_tile(TILE1, FMT_I8, 0, tile.pitch, NULL);
	rdpq_load_tile(TILE1, tile.load_first, 0, tile.load_end, texture->height);
	if (!texture->picture)
	{
		int mask = __builtin_ctz(texture->width);

		rdpq_set_tile(TILE0, FMT_I4, 0, tile.pitch, &(rdpq_tileparms_t){.s.mask = mask, .t.mask = mask});
		rdpq_set_tile_size(TILE0, 0, 0, texture->width, texture->height);
		return;
	}
	rdpq_set_tile(TILE0, FMT_I4, 0, tile.pitch, NULL);
	rdpq_set_tile_size(TILE0, tile.first, 0, tile.end, texture->height);
	rdpq_set_env_color(RGBA32(texture->red, texture->green, texture->blue, 0xFF));
}

static void draw_painted_sky(const struct n64_view *view)
{
	const struct painted_header *h = space.painted;
	const struct painted_piece *pieces = (const struct painted_piece *)(space.data + h->pieces);
	const struct painted_texture *textures = (const struct painted_texture *)(space.data + h->textures);
	int width = chunky_width(view->x1 - view->x0), count;
	struct painted_view v = {
		.scale_x = renderer.pixels_per_unit * width / ((view->y1 - view->y0) * renderer.aspect),
		.scale_y = renderer.pixels_per_unit,
		.x0 = view->x0, .y0 = view->y0, .x1 = view->x0 + width, .y1 = view->y1,
		.clusters = view->visible_clusters, .cluster_count = view->cluster_count,
	};
	struct painted_box boxes[PAINTED_BOXES];
	int pushed = 0, stars_on = 0;

	memcpy(v.eye, renderer.eye, sizeof(v.eye));
	memcpy(v.right, renderer.right, sizeof(v.right));
	memcpy(v.up, renderer.up, sizeof(v.up));
	memcpy(v.forward, renderer.forward, sizeof(v.forward));
	if (!h->window_count)
	{
		if (!open_sky_shown())
			return;
		count = painted_open_box(horizon_skyline(), &v, boxes);
		/* the frame's clear left out: the haze under the hills' height, where
		no sky is painted, and a few lines more (the dome ends at the
		horizon, a pixel or two over the box's foot) -- in the whole view
		when the box is all of it, for the horizon may lie anywhere there */
		if (renderer.clear_left_out)
		{
			int top = count && boxes[0].y1 < v.y1 && boxes[0].y1 > v.y0 + 4 ? boxes[0].y1 - 4 : v.y0;

			rdpq_mode_push();
			rdpq_set_mode_fill(renderer.fog_color);
			rdpq_fill_rectangle(view->x0, top, view->x1, view->y1);
			rdpq_mode_pop();
		}
	}
	else
		count = painted_sky_boxes(h, &v, boxes);
	if (!count)
		return;
	if (h->window_count)
	{
		space.in_view = 1;
		painted_boxes_planes(&v, boxes, count, WORLD_SCALE, (float (*)[4])space.sight.planes);
		space.sight.planes[4] = space.sight.planes[5] = (T3DVec4){{0.f, 0.f, 0.f, 1.f}};
	}
	rdpq_mode_push();
	rdpq_set_other_modes_raw(PAINTED_SKY_MODE);
	for (int b = 0; b < count; b++)
	{
		float cone[5], sides[4][4];
		int covered, loaded = -2;

		painted_box_cone(&v, &boxes[b], cone);
		/* (half a pixel wider: the RSP rounds a corner's place to a quarter) */
		painted_box_sides(&v, &boxes[b], 0.5f, sides);
		covered = painted_cone_inside(h->cover, cone);
		rdpq_set_scissor(boxes[b].x0, boxes[b].y0, boxes[b].x1, boxes[b].y1);
		for (int i = 0; i < h->piece_count; i++)
		{
			const struct painted_piece *piece = &pieces[i];
			const uint8_t *corners = space.data + h->vertices + piece->vertices;
			int texture = piece->texture, starry;

			if ((covered && piece->is_dome) || !painted_cones_meet(piece->cone, cone) ||
				painted_piece_beside((const int16_t *)corners, piece->outline_count, sides))
				continue;
			starry = texture >= 0 && !textures[texture].picture;
			if (starry && renderer.fov <= PAINTED_STARS_ANGLE)
				texture = -1, starry = 0;
			if (texture != loaded)
			{
				/* (tiny3d's settings last: each change between rdpq's
				commands and tiny3d's has the RSP swap code) */
				if (starry != stars_on)
					rdpq_set_other_modes_raw(starry ? PAINTED_SKY_MODE & ~SOM_SAMPLE_MASK : PAINTED_SKY_MODE);
				if (texture < 0)
					rdpq_set_combiner_raw(RDPQ_COMBINER_SHADE);
				else
				{
					if (starry)
						rdpq_set_combiner_raw(RDPQ_COMBINER1((TEX0, 0, SHADE_ALPHA, SHADE), (0, 0, 0, SHADE)));
					else if (loaded < 0 || stars_on)
						rdpq_set_combiner_raw(RDPQ_COMBINER1((ENV, SHADE, TEX0, SHADE), (0, 0, 0, SHADE)));
					painted_sky_texture(&textures[texture]);
				}
				if (loaded < 0 || texture < 0)
					t3d_state_set_drawflags(T3D_FLAG_SHADED | (texture < 0 ? 0 : T3D_FLAG_TEXTURED));
				/* (tiny3d's fog would write its own into the alpha) */
				if (starry != stars_on && renderer.fog)
					t3d_fog_set_enabled(!starry);
				stars_on = starry;
				if (!pushed)
					space_sky_push();
				pushed = 1;
				loaded = texture;
			}
			t3d_vert_load((T3DVertPacked *)corners, 0, piece->vertex_count);
			t3d_tri_draw_strip_and_sync((int16_t *)(space.data + h->indices + piece->indices), piece->index_count);
		}
	}
	if (stars_on && renderer.fog)
		t3d_fog_set_enabled(true);
	if (pushed)
		t3d_matrix_pop(1);
	rdpq_set_scissor(v.x0, v.y0, v.x1, v.y1);
	rdpq_mode_pop();
}

static void draw_space_sky(const struct n64_view *view)
{
	int width, x0, y0, x1, y1;
	float fh, fv, th, tv;

	space.in_view = 0;
	if (!space.data || renderer.pixels_per_unit <= 0.f)
	{
		/* (the frame's clear left out for these stars, which cannot be
		drawn: the view cleared as the frame would have been) */
		if (renderer.clear_left_out == CLEAR_BY_SPACE)
			clear_view_color(view);
		return;
	}
	if (space.painted)
	{
		draw_painted_sky(view);
		return;
	}
	width = chunky_width(view->x1 - view->x0);
	x0 = view->x0, y0 = view->y0, x1 = view->x0 + width, y1 = view->y1;
	tv = tanf(renderer.fov * 0.5f);
	th = tv * renderer.aspect;
	fv = (y1 - y0) * 0.5f / tv;
	fh = width * 0.5f / th;
	rdpq_mode_push();
	if (space.stars_block)
	{
		/* the stars slid by the view's yaw and pitch: at the view's middle
		they move as the sky would (no turn about the view's axis: at a
		steep pitch, the stars slide where Halo's would turn) */
		float yaw = atan2f(renderer.forward[1], renderer.forward[0]);
		float sine = renderer.forward[2] > 1.f ? 1.f : renderer.forward[2] < -1.f ? -1.f : renderer.forward[2];
		float pitch = asinf(sine);
		/* (the tile is the stars' bands of rows side by side: each band of
		rows on the sky, one rectangle across the view, starts at its own
		place in the tile, from a fixed hash of the band's number, so no
		grid of repeats shows; the RDP still writes each line once) */
		/* (the tile's sides are powers of two, as its repeating upload
		needs: masks, not divisions, in the loop) */
		/* (column c of the view takes the tile's place -yaw x fh + c: the
		sky's turn there is yaw - c / fh. A full turn is 2 pi fh pixels,
		not a whole number of tiles, so where atan2f's yaw jumps by a full
		turn, at 180 degrees, the field would jump. Instead the columns
		whose turn is past -180 degrees use texture coordinates shifted by
		one full turn: the field slides on without a jump, and only along
		that one line on the sky do the stars meet unmatched, which a
		random field hides) */
		int width_mask = space.stars->width - 1, band = space.stars->height;
		int s = (int)floorf(-yaw * fh), row = (int)floorf(-pitch * fv);
		int s_past = (int)floorf(-yaw * fh - 6.2831853f * fh);
		float past = (yaw + 3.14159265f) * fh;
		int cut = past < (float)width ? (int)floorf(past) + 1 : width;
		int at = row & (band - 1), number = (row - at) / band;

		if (cut < 0)
			cut = 0;
		rspq_block_run(space.stars_block);
		for (int y = y0; y < y1; number++)
		{
			int next = y + band - at < y1 ? y + band - at : y1;
			uint32_t mix = (uint32_t)number * 0x9E3779B1u;
			int offset;

			mix ^= mix >> 15;
			mix *= 0x2C1B3C6Du;
			mix ^= mix >> 12;
			offset = (int)(mix & (uint32_t)width_mask);
			if (cut > 0)
				rdpq_texture_rectangle(TILE0, x0, y, x0 + cut, next, (s + offset) & width_mask, at);
			if (cut < width)
				rdpq_texture_rectangle(TILE0, x0 + cut, y, x1, next, (s_past + cut + offset) & width_mask, at);
			y = next;
			at = 0;
		}
	}
	if (space.count)
	{
		float view_cosine = 1.f / sqrtf(1.f + th * th + tv * tv);
		float view_sine = sqrtf(1.f - view_cosine * view_cosine);
		int begun = 0, mode = -1, fog_off = 0;

		for (int i = 0; i < space.count && space.matrices && space.modes[0] && space.modes[1] && space.modes[2]; i++)
		{
			struct space_feature *f = &space.features[i];
			float c = f->center[0] * renderer.forward[0] + f->center[1] * renderer.forward[1] +
				f->center[2] * renderer.forward[2];
			float fs = sqrtf(f->cosine < 1.f ? 1.f - f->cosine * f->cosine : 0.f);

			/* (in view when the angle to its middle is under its cone's
			and the view's half angles together: cos(a) > cos(b + v)) */
			if (!f->block || c < f->cosine * view_cosine - fs * view_sine)
				continue;
			if (!begun)
			{
				space_sky_push();
				begun = 1;
			}
			if (mode != (f->flags & SPACE_PLANET ? SPACE_MODE_DISC : SPACE_MODE_GLOW))
			{
				mode = f->flags & SPACE_PLANET ? SPACE_MODE_DISC : SPACE_MODE_GLOW;
				rspq_block_run(space.modes[mode]);
			}
			rspq_block_run(f->block);
			if (f->rim_block)
			{
				/* (the rim's alpha is its corners': tiny3d's fog would
				write its own into the shade's alpha) */
				if (renderer.fog && !fog_off)
				{
					t3d_fog_set_enabled(false);
					fog_off = 1;
				}
				mode = SPACE_MODE_RIM;
				rspq_block_run(space.modes[mode]);
				rspq_block_run(f->rim_block);
			}
		}
		if (begun)
			t3d_matrix_pop(1);
		if (fog_off)
			t3d_fog_set_enabled(true);
	}
	rdpq_mode_pop();
}

/* the view's fog for its current projection (tiny3d measures it in the
projection's depth) */
static void apply_fog(void)
{
	if (!renderer.fog)
		return;
	t3d_fog_set_range(renderer.fog_start * WORLD_SCALE, renderer.fog_end * WORLD_SCALE);
	t3d_fog_set_enabled(true);
	rdpq_set_fog_color(renderer.horizon ? renderer.horizon_color : renderer.fog_color);
}

/* 0 the whole width, 1 medium (the 3D at four fifths of the view's width:
256 of 320, then widened), 2 chunky (half, each pixel doubled) */
void n64_render_set_chunky(int level)
{
	renderer.want_chunky = level < 0 ? 0 : level > 2 ? 2 : level;
}

/* the width the current level draws a view's 3D at */
static int chunky_width(int width)
{
	return renderer.chunky == 2 ? width / 2 : renderer.chunky == 1 ? width * 4 / 5 : width;
}

void n64_render_show_counter(int on)
{
	renderer.hide_counter = !on;
}

/* (draw_counter's, each frame: the line below its last line, 0 when it is
hidden) */
static int counter_bottom;

int n64_render_counter_bottom(void)
{
	return counter_bottom;
}

/* (set by a pause screen, cleared each frame by draw_crosshairs; whether a
pause screen covers this frame, set by the game before its views are drawn) */
static int pause_covers, pause_covered;

void n64_render_pause_covers(void)
{
	pause_covers = 1;
}

void n64_render_set_pause_covered(int on)
{
	pause_covered = on != 0;
}

int n64_render_pause_covered(void)
{
	return pause_covered;
}

/* chunky mode: a view's 3D is drawn into the left half of its rectangle,
then each of its pixels doubled across the whole rectangle, before its HUD
(drawn at full width); medium, into its left four fifths (256 of 320), then
widened by a quarter (point sampled: a column in four shown twice). The RDP
widens it in place, in strips from the right: a strip's pixels land at or
right of where they are read, over strips already widened */
static void stretch_view(void)
{
	const short *rect;
	surface_t picture;
	int x0, y0, x1, y1, half;
	float widen;

	if (!renderer.unstretched)
		return;
	renderer.unstretched = 0;
	rect = renderer.rects[renderer.view_count - 1];
	x0 = rect[0], y0 = rect[1], x1 = rect[2], y1 = rect[3];
	/* the width drawn, and how much wider it is shown (chunky 2, medium
	1.25): each strip still lands at or right of where it was read */
	half = chunky_width(x1 - x0);
	if (half <= 0)
		return;
	widen = renderer.chunky == 2 ? 2.f : (float)(x1 - x0) / (float)half;
	/* the RDP's writes of the 3D reach memory before it reads them back
	(the pipeline drained; a full sync would also stall the RSP) */
	rdpq_sync_pipe();
	rdpq_set_scissor(x0, y0, x1, y1);
	rdpq_set_mode_standard();
	rdpq_mode_filter(FILTER_POINT);
	picture = surface_make_sub(renderer.surface, 0, 0, renderer.surface->width, renderer.surface->height);
	for (int s = x0 + half; s > x0;)
	{
		int width = s - x0 < 32 ? s - x0 : 32;

		s -= width;
		rdpq_tex_blit(&picture, x0 + widen * (s - x0), y0, &(rdpq_blitparms_t){
			.s0 = s, .t0 = y0, .width = width, .height = y1 - y0, .scale_x = widen,
		});
	}
	renderer.current_texture = -2;
}

/* HUD RESOLUTION HIGH DETAIL: the 3D's pixels in a rectangle of hud3d
doubled across into the display (point sampled, as stretch_view widens) */
static void hud_double(int x0, int y0, int x1, int y1)
{
	if (x1 <= x0 || y1 <= y0)
		return;
	rdpq_set_scissor(x0 * hud_scale_x, y0 * hud_scale_y, x1 * hud_scale_x, y1 * hud_scale_y);
	rdpq_tex_blit(&hud3d, x0 * hud_scale_x, y0 * hud_scale_y, &(rdpq_blitparms_t){
		.s0 = x0, .t0 = y0, .width = x1 - x0, .height = y1 - y0,
		.scale_x = (float)hud_scale_x, .scale_y = (float)hud_scale_y,
	});
}

/* HUD RESOLUTION HIGH DETAIL: the display the RDP's target, for a view's
HUD (and the frame's last 2D), the views drawn since the last time doubled
across into it first (a frame of none: all of hud3d, its clear colour) */
static void hud_display_phase(void)
{
	int first = !hud_display;

	if (!hud3d.buffer || hud_on_display)
		return;
	if (first)
	{
		/* (the frame's buffer: waited for here, its wait counted) */
		unsigned long before = TICKS_READ();

		hud_display = display_get();
		render_wait_us += TICKS_TO_US(TICKS_READ() - before);
	}
	/* (hud3d's last pixels in memory before they are read: stretch_view) */
	rdpq_sync_pipe();
	rdpq_set_color_image(hud_display);
	if (first && hud_clear_frames)
	{
		/* (each of the display's two buffers once, at the frame's first
		HUD phase: black where no view is doubled; a later phase of the
		same frame would clear what its views and HUD drew) */
		hud_clear_frames--;
		rdpq_set_mode_fill(RGBA32(0, 0, 0, 0xFF));
		rdpq_fill_rectangle(0, 0, hud_display->width, hud_display->height);
	}
	rdpq_set_mode_standard();
	rdpq_mode_filter(FILTER_POINT);
	if (!renderer.view_count)
		hud_double(0, 0, hud3d.width, hud3d.height);
	for (int v = hud_views_doubled; v < renderer.view_count; v++)
		hud_double(renderer.rects[v][0], renderer.rects[v][1], renderer.rects[v][2], renderer.rects[v][3]);
	hud_views_doubled = renderer.view_count;
	renderer.current_texture = -2;
	renderer.surface = hud_display;
	screen_width = hud_display->width;
	screen_height = hud_display->height;
	hud_on_display = 1;
}

/* and hud3d the target again, for the next view's 3D */
static void hud_3d_phase(void)
{
	if (!hud3d.buffer || !hud_on_display)
		return;
	rdpq_sync_pipe();
	rdpq_set_color_image(&hud3d);
	renderer.surface = &hud3d;
	screen_width = hud3d.width;
	screen_height = hud3d.height;
	hud_on_display = 0;
}

void n64_render_hud_end(void)
{
	hud_3d_phase();
}

/* a view's rectangle, laid out in the 3D's pixels, in the display's (where
its HUD is drawn): the same unless the HUD is at 640x240 over the 3D's
320x240 */
void n64_render_hud_rect(int *x0, int *y0, int *x1, int *y1)
{
	if (!hud3d.buffer)
		return;
	*x0 *= hud_scale_x;
	*x1 *= hud_scale_x;
	*y0 *= hud_scale_y;
	*y1 *= hud_scale_y;
}

/* the size of the display the HUD is drawn in, in or before the HUD's
phase (the HUD's modules pick their files by it) */
void n64_render_hud_size(int *width, int *height)
{
	if (hud3d.buffer)
	{
		*width = hud3d.width * hud_scale_x;
		*height = hud3d.height * hud_scale_y;
		return;
	}
	*width = screen_width;
	*height = screen_height;
}

/* a scene's models without a level (the menu's: levels/<name>.mdl) */
void n64_render_load_scene(const char *name)
{
	n64_render_unload_level();
	load_models(name);
}

/* how far the CPU may run ahead of the RSP: each of the low-priority
queue's two buffers, in words (libdragon's is 512, patched to be ours:
port/n64/devtools/libdragon-rspq-buffer.patch). With 512 the CPU waited
for the RSP mid-frame instead of going on to the next ticks: 2048 (16 KB
both) let it, 4096 was no faster then -- with the level drawn as strips
(more commands a frame) 4096 is: Blood Gulch 4 players 12.5 -> 13.2 fps,
16 KB more. */
int rspq_lowpri_buffer_words = 0x1000;

/* ---------- the display: the game's 320x240, or the menu's 640x480
interlaced (n64_render_set_menu_display) */

/* the game's: three 320x240 buffers (and the z-buffer, which libdragon
puts at the top of the heap the first time a frame asks for it) */
#define GAME_DISPLAY_BYTES (4 * 320 * 240 * 2 + 1024) /* three buffers and the z-buffer */

/* the game's 320x240 z-buffer, its own, made with the buffers (below) */
static surface_t game_zbuf;
static int home_in_use;

/* the game's z-buffer when the heap had no 150 KB in one piece for it (issue
3: "no memory for the z-buffer" between the menu and the campaign's level,
on a cartridge built from another copy of the game): the model cache's
oldest models dropped, then the maps' home if no map is in it (between the
menu and the level none is; the level's load closes the display before its
image goes there, n64_render_prepare_map_image) */
static surface_t game_zbuf_made_room(void)
{
	unsigned long size = 320 * 240 * 2 + 64, available;
	surface_t zbuf = {0};
	void *home;

	if (n64_render_make_room(size, 1))
		zbuf = surface_alloc(FMT_RGBA16, 320, 240);
	home = n64_map_home_free_part(&available);
	if (!zbuf.buffer && home && available >= size)
	{
		n64_display_lend(home, available);
		zbuf = surface_alloc(FMT_RGBA16, 320, 240);
		n64_display_lend(NULL, 0);
		if (zbuf.buffer)
			home_in_use = 1;
	}
	debugf("n64: no room for the z-buffer on the heap (%lu KB free); %s\n", n64_heap_free() / 1024,
		!zbuf.buffer ? "none found" : home_in_use ? "made in the maps' home" : "made by dropping models");
	return zbuf;
}

/* The room the 320x240 display is made in when try_high_detail makes it
again: blocks the renderer holds, its buffers and z-buffer (each 320x240x2
bytes, at a multiple of 64: surface_alloc's alignment) lent from them to
display_init and surface_alloc (n64_display_lend_room). A block that is one
surface is freed with it, in libdragon's order; the others are freed (or,
from sbrk_top, given back) after the display closes */
#define GAME_SURFACE (320UL * 240 * 2)
#define GAME_ROOM_BLOCKS 4
#define GAME_ROOM_SPARES 32

void *sbrk_top(int incr);

static void *game_room[GAME_ROOM_BLOCKS];
static unsigned long game_room_sizes[GAME_ROOM_BLOCKS];
static char game_room_from_top[GAME_ROOM_BLOCKS], game_room_whole[GAME_ROOM_BLOCKS];
static int game_room_count;

static void game_room_give_back(void)
{
	n64_display_set_room(NULL, NULL, NULL, 0);
	/* (the last first: sbrk_top's blocks go back in the order they came; a
	block freed with its surface is NULL) */
	while (game_room_count > 0)
	{
		int i = --game_room_count;

		if (!game_room[i])
			continue;
		if (game_room_from_top[i])
			sbrk_top(-(int)game_room_sizes[i]);
		else
			free(game_room[i]);
	}
}

static void game_room_hold(void *block, unsigned long size, int from_top, int whole)
{
	game_room[game_room_count] = block;
	game_room_sizes[game_room_count] = size;
	game_room_whole[game_room_count] = whole;
	game_room_from_top[game_room_count++] = from_top;
}

/* The blocks game_display_init gets -- the buffers, then the z-buffer --
made first, in the same order and the same way, and held: the same calls on
the same heap get the same blocks, and the display is made from them.
(display_init's own list of buffers, a small block, is left to it: it comes
from the small free chunks either way.) 2 when all succeed; 1 when only the
z-buffer fails (the buffers kept: game_display_init's own routes for the
z-buffer then run on their own); 0 when a buffer fails (none kept). The
z-buffer is tried without the uncached reserve: game_display_init's own
call gives the reserve back if it must, after display_init's list is made */
static int game_room_trial(int buffers)
{
	for (int i = 0; i <= buffers; i++)
	{
		void *block = n64_uncached_block(64, GAME_SURFACE, i < buffers);

		if (!block)
		{
			if (i == buffers)
				return 1;
			game_room_give_back();
			return 0;
		}
		game_room_hold(CachedAddr(block), GAME_SURFACE, 0, 1);
	}
	return 2;
}

/* Missing surfaces as one block from malloc's top chunk and the room above
it together. newlib keeps up to a page of a trimmed top in its top chunk,
out of sbrk_top's reach, and growing the top asks sbrk for a whole request
again: so a first block is asked for that the top must give -- the surfaces
themselves if the top holds them, else more than the top less 16 bytes,
which grows the top by what it lacks -- and, being the top's first block,
it is then grown over the top in place (realloc). malloc gives a free chunk
as big from elsewhere first: each one is kept as a spare (game_room_take
frees them at its end) and the block asked for again. NULL (no block) if a
step does not go so */
static void *game_room_top_block(int missing, unsigned long *size, void **spare, int *spares)
{
	char *top, *block, *grown;
	unsigned long top_size = n64_heap_top(&top), pad, want, chunk, first;
	uintptr_t at;

	if (!top)
		return NULL;
	pad = (unsigned long)(-(uintptr_t)(top + 8) & 63);
	want = pad + missing * GAME_SURFACE;
	/* (malloc's chunk for want; the first block: that chunk if the top holds
	it, else more than the top less 16 bytes, and enough that the grown top
	then holds the chunk and 16 bytes) */
	chunk = (want + 11) & ~7UL;
	if (top_size >= chunk + 16)
		first = chunk;
	else
		first = chunk > 2 * top_size - 8 ? chunk - top_size : top_size - 8;
	if (first < 16)
		first = 16;
	while ((block = malloc(first - 8)) && block != top + 8)
	{
		if (*spares == GAME_ROOM_SPARES)
		{
			free(block);
			return NULL;
		}
		spare[(*spares)++] = block;
	}
	if (!block)
		return NULL;
	at = (uintptr_t)block;
	grown = realloc(block, want);
	if (grown && (uintptr_t)grown == at)
	{
		*size = want;
		return grown;
	}
	/* (not grown in place: freed) */
	if (!grown)
		free(block);
	else
		free(grown);
	return NULL;
}

/* Room for count surfaces: the heap's free chunks, the smallest first, each
taken whole (n64_heap_pieces) and cut down to the surfaces it holds at
64-byte places, then the room above the heap's top with sbrk_top (exact:
memory malloc gave back to sbrk when a free left its top chunk large) or,
failing that, with malloc's top chunk (game_room_top_block). The
chunks a closed display left hold as many surfaces as it had blocks in
them. What is taken is kept even if it is less than count: display_init
takes its buffers from it first, and a z-buffer still missing has
game_display_init's other routes (the maps' home). Nothing is taken when
the heap's chunks do not add up (n64_heap_pieces -1) */
static __attribute__((cold, noinline)) void game_room_take(int count)
{
	unsigned long sizes[16];
	void *spare[GAME_ROOM_SPARES];
	int pieces = n64_heap_pieces(sizes, 16, GAME_SURFACE + 8), spares = 0, have = 0;

	for (int i = 0; i < pieces && have < count && game_room_count < GAME_ROOM_BLOCKS; i++)
	{
		unsigned long size = sizes[i] - 8, pad, want;
		void *block, *cut;
		int fit;

		if (!(block = malloc(size)))
			continue;
		pad = (unsigned long)(-(uintptr_t)block & 63);
		fit = size >= pad + GAME_SURFACE ? (int)((size - pad) / GAME_SURFACE) : 0;
		if (fit > count - have)
			fit = count - have;
		/* (too small once a surface is at a 64-byte place: held until the
		end, so that a piece as big asked for next is another) */
		if (!fit)
		{
			spare[spares++] = block;
			continue;
		}
		/* (cut down, the rest free again; what it holds counted from where
		the block is after) */
		want = pad + fit * GAME_SURFACE;
		if ((cut = realloc(block, want)))
		{
			block = cut;
			size = want;
			pad = (unsigned long)(-(uintptr_t)block & 63);
			fit = size >= pad + GAME_SURFACE ? (int)((size - pad) / GAME_SURFACE) : 0;
		}
		game_room_hold(block, size, 0, 0);
		have += fit;
	}
	for (int missing = count - have; pieces >= 0 && missing > 0 && game_room_count < GAME_ROOM_BLOCKS; missing--)
	{
		unsigned long size = missing * GAME_SURFACE;
		void *block = sbrk_top((int)size);

		/* (the heap's top is at a 64-byte place; if not, 64 bytes more) */
		if (block != (void *)-1 && ((uintptr_t)block & 63))
		{
			sbrk_top(-(int)size);
			size += 64;
			block = sbrk_top((int)size);
		}
		if (block != (void *)-1)
		{
			game_room_hold(block, size, 1, 0);
			break;
		}
		if ((block = game_room_top_block(missing, &size, spare, &spares)))
		{
			game_room_hold(block, size, 0, 0);
			break;
		}
	}
	/* (the spares last: free, malloc would give them for the top's block) */
	while (spares)
		free(spare[--spares]);
}

/* The z-buffer in other 1 MB RDRAM banks than the colour buffers the RDP
draws the 3D into. The RDP reads and writes the z-buffer between its reads
and writes of the colour buffer, pixel by pixel. RDRAM keeps one row open in
each bank. With both buffers in one bank, each switch between them opens a
row again; in two banks each keeps its row.

The z-buffer is first made where it always was. If it shares no bank with
the colour buffers, it stays there. Else it is moved only where the heap
loses no free byte by it:
- It may have been made in the maps' home. The home is the block reserved
  at boot for a map's image (n64_game.c); the display may borrow its free
  part. Such a z-buffer moves to the first 1 MB bank start above its own
  bank that the colour buffers do not touch. It moves only if it fits there
  before the end of the home's free part. The home is not heap, and nothing
  else uses its free part while the display is there.
- If it was made on the heap, it moves to a block taken from the top of the
  heap's room with sbrk_top, under the game's stack (libdragon's display
  takes its own z-buffer from there too). The move is kept only if the heap,
  with the old z-buffer freed, has as many free bytes as before, and a block
  for malloc to give either as large as before or of ZBUF_KEEP_LARGEST (1
  MB) at least (n64_heap_if_freed counts newlib's page and trim rules). The
  condition that preserves the largest block holds when the old z-buffer
  lay next to malloc's top chunk and its pages go back to the room. The 1
  MB condition accepts a smaller largest block, still of 1 MB or more: the
  old z-buffer's hole may stay apart from it.
  The free total does not shrink, but the heap's layout changes, and as
  with any layout change a later request is not proved to fit where it
  fitted before. This trade was chosen from measurements in the emulator
  (ares): on the maps where the 1 MB condition moves the z-buffer, the
  largest block left is over 1.1 MB larger than what the game took from
  the heap later in a short scene, and the lowest free heap matched the one
  without the move within the 3-6 KB that two runs differ by where nothing
  moves. On a map whose largest block is under 1 MB the 1 MB condition does
  not apply.
- Otherwise it stays: no room, a smaller heap, a smaller largest block
  under 1 MB, or the display made in the room's blocks (game_room: heap
  blocks the renderer holds for the display when the heap is tight, also
  when a try at more detail found no room and the display is made again). So
  it stays on the PC Expansion's Infinity and Custom Edition's Yoyorast
  Island.
The RDP does the same work; only the z-buffer's address changes.

A z-buffer taken from the heap's top lies at or above libdragon's __heap_top
(the heap's chunks and the maps' home lie below it). zbuf_free gives it back
to the top when the display has no room blocks; it must then be the last
block taken from the top. A z-buffer in the room's blocks stays with them,
even if they came from the top, and goes back with them */
extern char *__heap_top;
#define ZBUF_KEEP_LARGEST (1024UL * 1024)
#define ZBUF_BYTES (320UL * 240 * 2)

static __attribute__((cold, noinline)) void zbuf_free(void)
{
	uint8_t *zbuf = game_zbuf.buffer ? CachedAddr(game_zbuf.buffer) : NULL;

	if (zbuf && zbuf >= (uint8_t *)__heap_top && !game_room_count)
	{
		if (zbuf != (uint8_t *)__heap_top)
			n64_fatal("z-buffer not at the heap's top");
		sbrk_top(-(int)ZBUF_BYTES);
	}
	else if (zbuf)
		surface_free(&game_zbuf);
	game_zbuf = (surface_t){0};
}

static __attribute__((cold, noinline)) void zbuf_apart(unsigned colour, int heap_too)
{
	unsigned long home_size, total, largest, total_after, largest_after;
	uint8_t *zbuf = game_zbuf.buffer ? CachedAddr(game_zbuf.buffer) : NULL, *home, *at;

	if (!zbuf || !(n64_rdram_banks(zbuf, ZBUF_BYTES) & colour))
		return;
	if (n64_display_home_has(zbuf))
	{
		/* (the bank starts above its own) */
		home = n64_map_home_free_part(&home_size);
		at = (uint8_t *)(((uintptr_t)zbuf | 0xFFFFF) + 1);
		while (home && at + ZBUF_BYTES <= home + home_size && n64_rdram_banks(at, ZBUF_BYTES) & colour)
			at += 1 << 20;
		if (!home || at + ZBUF_BYTES > home + home_size)
			return;
	}
	else
	{
		if (!heap_too || !(total = n64_heap_if_freed(NULL, &largest)) || (at = sbrk_top((int)ZBUF_BYTES)) == (void *)-1)
			return;
		total_after = n64_heap_if_freed(zbuf, &largest_after);
		/* (at a 64-byte place, as surface_alloc's: the top is, its blocks
		being whole surfaces and the game's stack; if not, kept where it is) */
		if ((uintptr_t)at & 63 || n64_rdram_banks(at, ZBUF_BYTES) & colour || total_after < total ||
			(largest_after < largest && largest_after < ZBUF_KEEP_LARGEST))
		{
			sbrk_top(-(int)ZBUF_BYTES);
			return;
		}
	}
	/* (freeing a surface in the home is nothing) */
	surface_free(&game_zbuf);
	data_cache_hit_invalidate(at, ZBUF_BYTES);
	game_zbuf = surface_make_linear(UncachedAddr(at), FMT_RGBA16, 320, 240);
}

/* The game's display, and its z-buffer made right after its three buffers,
in the same place (the menu keeps that place for them: GAME_DISPLAY_BYTES).
libdragon's display_get_zbuf took it from the heap's top or, failing that,
the heap -- and failing both gave a z-buffer at address 0 without a word:
the loading frame after the menu, drawn while the menu's things (its logo,
its scene) were still in memory, cleared and drew its depth over the first
150 KB of RAM, the game's code (every map then crashed in the first
function it ran from there, bipeds_dispose_from_old_map) */
static __attribute__((cold, noinline)) void game_display_init(void)
{
	static int first = 1;
	unsigned long available;
	void *home = n64_map_home_free_part(&available);
	int buffers = available == 0 ? 2 : 3;
	unsigned colour;
	if (game_room_count)
	{
		n64_display_set_room(game_room, game_room_sizes, game_room_whole, game_room_count);
		n64_display_lend_room(1);
	}
	else if (first && home && available >= GAME_DISPLAY_BYTES)
	{
		n64_display_lend(home, available);
		home_in_use = 1;
	}
	n64_surface_banks = 0;
	display_init(RESOLUTION_320x240, DEPTH_16_BPP, buffers, GAMMA_NONE, display_filters());
	colour = n64_surface_banks;
	zbuf_free();
	game_zbuf = surface_alloc(FMT_RGBA16, 320, 240);
	n64_display_lend(NULL, 0);
	n64_display_lend_room(0);
	if (!game_zbuf.buffer)
		game_zbuf = game_zbuf_made_room();
	/* (not out of the room's blocks: those are lent and given back as one) */
	zbuf_apart(colour, !game_room_count);
	first = 0;
	screen_width = 320;
	screen_height = 240;
	/* (the HUD 320 across: the half-size sprites) */
	n64_hud_set_wide(0, 0);
}

/* the display closed, the game's z-buffer with it */
static __attribute__((cold, noinline)) void game_display_close(void)
{
	/* (the weapons' details lie under the z-buffer at the heap's end) */
	n64_weapon_details_give_back();
	n64_heap_end_part();
	/* (display_close with the CPU's interrupts off: libdragon's
	vi_wait_vblank, with which display_close waits for the blanked picture
	before it frees the buffers, then makes the VI's pending register writes
	itself once it reads the vertical blank's line. With them on it leaves
	the writes to the VI interrupt and asserts at once that they were made
	(vi.c, "cfg_pending == 0"): in ares the interrupt sometimes came after
	that test. Nothing display_close does waits for an interrupt -- the line
	is read from the VI's register, the rest frees memory and lowers the
	VI's count (vi_close; the joypad keeps the VI on). This holds while
	libdragon's kernel is not started, as here: with kernel_init,
	vi_wait_vblank would wait for the VI interrupt and, with interrupts off,
	never return) */
	disable_interrupts();
	display_close();
	enable_interrupts();
	zbuf_free();
	if (hud3d.buffer)
		surface_free(&hud3d);
	hud3d = (surface_t){0};
	/* (the blocks the display was made in: freeing its buffers was
	nothing) */
	game_room_give_back();
}

/* while the menu runs, the place the game's buffers had, kept for them (so
that a game's heap is laid out as it was) */
static void *game_display_place;

/* the menu's z-buffer, its own (libdragon's display_get_zbuf would take it
from the heap's top): with its buffers in the maps' home, which has no map
while the menu runs (n64_display_lend) */
static surface_t menu_zbuf;
/* display buffers in the maps' home now: no map may go there */

int n64_render_home_in_use(void)
{
	return home_in_use;
}

void n64_render_prepare_map_image(void)
{
	rspq_wait();
	game_display_close();
	home_in_use = 0;
	n64_render_unload_level();
}

void n64_render_finish_map_image(void)
{
	game_display_init();
	display_mode = DISPLAY_GAME;
}

void *n64_render_zbuf_home(unsigned long *size)
{
	/* (the game's own, or -- high and ultra detail -- libdragon's, which
	try_high_detail has made) */
	const surface_t *zbuf = display_mode == DISPLAY_GAME || hud3d.buffer ? &game_zbuf :
		display_mode == DISPLAY_GAME_HIGH ? display_get_zbuf() : NULL;

	*size = 0;
	if (!zbuf || !zbuf->buffer)
		return NULL;
	*size = (unsigned long)zbuf->stride * zbuf->height;
	return CachedAddr(zbuf->buffer);
}

int n64_render_loading_display(void *room, unsigned long size)
{
	static void *rooms[1];
	static unsigned long sizes[1];
	static const char whole[1] = {0};

	if (!room)
	{
		/* (as game_display_close: the VI's writes made with the interrupts
		off) */
		disable_interrupts();
		display_close();
		enable_interrupts();
		n64_display_set_room(NULL, NULL, NULL, 0);
		return 0;
	}
	/* (its pictures cut from the room in turn, freeing them nothing: the
	room is the caller's) */
	rooms[0] = room;
	sizes[0] = size;
	n64_display_set_room(rooms, sizes, whole, 1);
	n64_display_lend_room(1);
	display_init(RESOLUTION_320x240, DEPTH_16_BPP, 2, GAMMA_NONE, display_filters());
	n64_display_lend_room(0);
	return 1;
}

/* The menu's frames at a steady pace. A frame was shown as soon as the RDP
finished it; where the menu's frames take a little more than two fields at
times, they were shown for two fields, then for three or four, and the
title's panning scene moved unevenly: the camera's place is taken at each
frame's start, so a frame shown a field pair late stood off its place by a
field pair's motion. Now each menu frame is shown menu_pace.period fields
after the frame before it, not sooner: by the RDP's end (rdpq_detach_cb) or
by the field's interrupt, whichever comes later. The period is two fields;
four after a frame that was shown for three or four (the frames do not fit
two fields), back to two after MENU_PACE_GOOD frames in a row whose work
(the frame's start to the RDP's end) fitted in two fields with more than 5 ms
to spare. With two
buffers the next frame's display_get waits for this one to be shown anyway,
so a held frame costs no drawing time */
#define MENU_PACE_GOOD 90
static struct
{
	/* (fields counted by the VI handler; the field from which the held
	frame may be shown; the frame the RDP has finished, held) */
	volatile unsigned long fields, show_at, work_us;
	surface_t *volatile held;
	unsigned long start_field, fit_us;
	unsigned long long start_ticks;
	int period, good, installed;
} menu_pace;
/* The title's sky (MATERIAL_SKY batches: tools/n64/ui.py, the title only)
drawn with the RDP's ordered dither: its nebula is dark (no channel over 84
of 255), and the menu's 16-bit picture keeps 32 levels a channel, so without
dither its shades fell into a few flat steps with hard edges; dithered, the
shades between are a fine pattern. Bayer's, or the magic square where the
menu's display has the VI's dedither filter (Settings: DEDITHER), which
rebuilds the colour from it (the N64's programming manual's advice,
gDPSetColorDither). Colour only; chosen as the menu's display opens, with
its filters (use_setup) */
static rdpq_dither_t sky_dither = DITHER_BAYER_NONE;

static void menu_pace_field(void *unused)
{
	(void)unused;
	menu_pace.fields++;
	if (menu_pace.held && (long)(menu_pace.fields - menu_pace.show_at) >= 0)
	{
		surface_t *surface = menu_pace.held;

		menu_pace.held = NULL;
		display_show(surface);
	}
}

static void menu_pace_rdp_done(void *surface)
{
	menu_pace.work_us = (unsigned long)TICKS_TO_US(get_ticks() - menu_pace.start_ticks);
	if ((long)(menu_pace.fields - menu_pace.show_at) >= 0)
		display_show(surface);
	else
		menu_pace.held = surface;
}

/* libdragon's crash screen closes the display with the interrupts off, and as
it waits for the blank it calls the blank's handlers itself (vi_wait_vblank). A
menu frame that is held is no longer the display's then: menu_pace_field showing
it would be an assertion inside the crash screen, which would stay blank. So it
is forgotten first (the link wraps display_close: port.json's ldflags). The
game's own closes hold none */
void __real_display_close(void);
void __wrap_display_close(void) __attribute__((used));

void __wrap_display_close(void)
{
	menu_pace.held = NULL;
	__real_display_close();
}

/* (at a menu frame's start: the period, from how long the frame before was
shown) */
static void menu_pace_begin(void)
{
	unsigned long field = menu_pace.fields, shown = field - menu_pace.start_field;

	/* (a frame shown for more than four fields is a stall -- the menu's
	first frame, a model read -- not a pace that four fields would keep) */
	if (!menu_pace.period)
		menu_pace.period = 2;
	else if (menu_pace.period == 2 && shown > 2 && shown <= 4)
	{
		menu_pace.period = 4;
		menu_pace.good = 0;
	}
	else if (menu_pace.period == 4)
	{
		menu_pace.good = menu_pace.work_us < menu_pace.fit_us ? menu_pace.good + 1 : 0;
		if (menu_pace.good >= MENU_PACE_GOOD)
			menu_pace.period = 2;
	}
	menu_pace.start_field = field;
	menu_pace.start_ticks = get_ticks();
}

void n64_render_set_menu_display(int on)
{
	heap_stats_t heap;

	/* (a loading screen still up -- a load that went back to the menu --
	gone before the game's display, its z-buffer with it) */
	n64_loading_end();
	on = on != 0;
	if (on == (display_mode == DISPLAY_MENU))
		return;
	/* the RSP and the RDP done with the buffers, the deferred calls made
	(the last frame given to the display) */
	rspq_wait();
	if (menu_pace.installed)
	{
		/* (the menu's last frame, if the pace holds it, shown by the VI
		handler within its period, before the display closes) */
		while (menu_pace.held)
			;
		vi_uninstall_vblank_handler(menu_pace_field, NULL);
		menu_pace.installed = 0;
	}
	/* (frees the buffers and the z-buffer; black until the next frame) */
	game_display_close();
	if (menu_zbuf.buffer)
		surface_free(&menu_zbuf);
	menu_zbuf = (surface_t){0};
	home_in_use = 0;
	/* (the notice is the map's: not on the menu, not on the next map) */
	notice_high_detail_until = 0;
	if (on)
	{
		unsigned long home_size;

		/* (what the map gave to the heap taken back into the home, the
		game's display closed: before the title gets the map's tail and
		before the menu's first block) */
		n64_map_take_back(1);
		/* All borrowed display buffers have closed. Give the title the
		unused tail of a large map back before its transient allocations. */
		n64_map_boot_complete();
		void *home = n64_map_home_free_part(&home_size);

		game_display_place = malloc(GAME_DISPLAY_BYTES);
		/* each frame shown as both fields (INTERLACE_FULL: a whole 640x480
		picture), two buffers: 2 x 600 KB, and the z-buffer's 600 KB -- in
		the maps' home, which has no map now, else from the heap. (From the
		heap they and what the menu made after them left blocks in the
		middle of the memory the next map wanted: Sidewinder's, Blood
		Gulch's.) */
		if (home && home_size >= 3 * (640 * 480 * 2 + 64))
		{
			n64_display_lend(home, home_size);
			home_in_use = 1;
		}
		/* (the pace's field counter, in a vblank slot before the display's
		own, installed next: it runs first at each field, so a frame it
		shows is taken by the display at that field) */
		menu_pace.period = 0;
		menu_pace.held = NULL;
		menu_pace.fit_us = (get_tv_type() == TV_PAL ? 2 * 20000 : 2 * 16683) - 5000;
		sky_dither = want_dedither ? DITHER_SQUARE_NONE : DITHER_BAYER_NONE;
		vi_install_vblank_handler(menu_pace_field, NULL);
		menu_pace.installed = 1;
		display_init((resolution_t){.width = 640, .height = 480, .interlaced = INTERLACE_FULL}, DEPTH_16_BPP, 2,
			GAMMA_NONE, display_filters());
		if (home_in_use)
		{
			menu_zbuf = surface_alloc(FMT_RGBA16, 640, 480);
			n64_display_lend(NULL, 0);
		}
		{
			/* (testing, "debug_heap_dump": what the game left behind, past
			the maps' home) */
			unsigned long home_size;
			char *home = n64_map_home_free_part(&home_size);

			n64_heap_dump("at the menu", home ? home + home_size : NULL);
		}
		screen_width = 640;
		screen_height = 480;
		display_mode = DISPLAY_MENU;
		/* (the menu's scene as it is: the game sets its own) */
		anamorphic = 0;
	}
	else
	{
		free(game_display_place);
		game_display_place = NULL;
		game_display_init();
		display_mode = DISPLAY_GAME;
		/* (high detail, if asked, once the map is in:
		n64_render_frame_begin) */
		tried_high_detail = 0;
	}
	sys_get_heap_stats(&heap);
	debugf("n64: display %dx%d%s, heap %d KB free\n", screen_width, screen_height, on ? " interlaced" : "",
		heap.free / 1024);
}

/* how far the game's views show anything: the fog's end where there is
fog, else the far plane (n64_render_game.c's 200) -- effects.c leaves out
what no view could show */
float n64_render_visible_range(void)
{
	return renderer.fog ? renderer.visible_range : 200.f;
}

int n64_render_screen_width(void)
{
	return screen_width;
}

/* ---------- high detail in the game, and the anamorphic picture */

void n64_render_set_high_detail(int level)
{
	want_high_detail = level >= N64_DETAIL_ULTRA ? N64_DETAIL_ULTRA : level > 0 ? N64_DETAIL_HIGH : 0;
}

void n64_render_set_hud_detail(int on)
{
	want_hud_detail = on != 0;
}

void n64_render_set_anamorphic(int on)
{
	anamorphic = on != 0;
}

/* Settings: HIGH DETAIL VIDEO (temporary: want_standard_video), from the
next display made */
void n64_render_set_standard_video(int on)
{
	want_standard_video = on != 0;
}

/* Settings: DEDITHER, from the next display made (the game's at a map's
start, the menu's when it comes back) */
void n64_render_set_dedither(int on)
{
	want_dedither = on != 0;
}

/* the game lays its views and HUD out on a 640x480 screen: the N64's
pixels for one of its units, across and down */
float n64_render_layout_scale_x(void)
{
	return screen_width * (1.f / 640.f);
}

float n64_render_layout_scale_y(void)
{
	return screen_height * (1.f / 480.f);
}

/* the HUD's squeeze about each view's middle: with the anamorphic picture
(a 16:9 picture squeezed into the 4:3 one, the television stretching it
back) the HUD keeps its proportions and its 4:3 place in the middle; the
game's own projections onto the screen (nav points) land where the wider
3D puts them */
float n64_render_hud_squeeze(void)
{
	return anamorphic ? 0.75f : 1.f;
}

/* the width a pixel shows at (the screen 4:3 whatever its size: 512x480's
are wider), and with the anamorphic picture a third wider again */
static float display_pixel_aspect(void)
{
	return (640.f / screen_width) * (screen_height / 480.f) * (anamorphic ? 4.f / 3.f : 1.f);
}

static void drop_all_models(void);
static void record_model_modes(int again);
static void record_rdp_output_park(void);

static unsigned long hud_detail_models_room(void);

/* the heap blocks of this branch that v0.6.7's program does not have (the
stand-ins' block, the model records' larger table): counted back as free
for the display's choices, which decide on the heap's totals -- the HUD's
width, the high and ultra detail modes, the room for the HUD's full-width
sprites -- so that the display is made as v0.6.7 with the base commit makes
it. (The program's own larger code and data are not counted: they are not
known here) */
static unsigned long display_own_blocks(void);

/* (high and ultra detail, the models' cache emptied: the heap's free total
less the blocks must hold the models' room as the HUD's width counts it,
hud_detail_models_room; then the blocks are looked for in the pieces there
are, each as display_init asks for it -- a surface's size as the uncached
blocks' allocator asks for it, at 64 bytes -- so that a piece the display's
buffer fits is one the trial's block fits: with a block 256 bytes larger,
Hang 'Em High at ultra detail found the closed 320x240 display's place,
614,656 bytes, 8 bytes short of 640x480) */
/* (a mode of 480 lines leaves the models that much more: fitted to the three
maps where this rule takes one, in test matches with each mode forced, in
test builds -- Hang 'Em High at 640x480 drew every model with 129 KB past
the room, Damnation at 512x480 drew one ground weapon fewer with 19 KB past
it, Beaver Creek at 640x480 drew ground weapons and obstacles as nothing 35
KB short of it. With it Hang 'Em High keeps 640x480, Damnation takes
640x240 and Beaver Creek 512x480) */
#define INTERLACED_HEADROOM (96 * 1024)

static int display_fits(int width, int height, int count)
{
	unsigned long size = n64_heap_uncached_asked(64, (unsigned long)width * height * 2);
	void *blocks[4] = {NULL, NULL, NULL, NULL};
	int fits = 1;

	count = count < 4 ? count : 4;
	unsigned long free_bytes = n64_heap_free() + display_own_blocks(),
		need = (unsigned long)count * (size + 8) + hud_detail_models_room() + (height > 240 ? INTERLACED_HEADROOM : 0);

	if (free_bytes < need && !horizon_give_way(need - free_bytes))
		return 0;
	for (int i = 0; i < count && fits; i++)
		fits = (blocks[i] = memalign(64, size)) != NULL;
	for (int i = 0; i < 4; i++)
		free(blocks[i]);
	return fits;
}

/* whether the HUD's full-width sprites may be loaded once a display of
this many lines is made (its z-buffer too): what the heap's free total holds
past the models' room as the display's choices count it
(hud_detail_models_room), more than nothing at 240 lines; none at 480. Fitted
to test matches with the full-width set forced on against off: at 640x240
it cost no model draws on the eight maps tried (the room left from 13 KB
short to 378 KB past it, the set's list 361 to 912 KB), at 640x480
interlaced it cost some on both (Beaver Creek, 36 KB short; Hang 'Em High,
129 KB past it). The set's listed size told nothing: its images load as they
are drawn, each with its own room test. 0 where it may not. held: bytes that the
heap gets once the display is made, where its choice counted them
(try_hud_detail) */
static unsigned long hud_sprite_room(int lines, unsigned long held)
{
	unsigned long free_bytes = n64_heap_free() + display_own_blocks() + held, need = hud_detail_models_room();

	return lines <= 240 && free_bytes >= need ? free_bytes - need + 1 : 0;
}

/* The HUD at 640x240 takes 300 KB more than the 320x240 display, and on
the PC Expansion cartridge's big maps those bytes are the models'. It is
made only where it leaves the models the room the map needs: the models of
the objects in the world at its start (n64_render_game_world_models) --
each model's data and its recordings (768 bytes a batch, as
model_allocation counts them), each of their textures once -- the cache's
margin (MODEL_HEAP_MARGIN) and HUD_DETAIL_HEADROOM besides, for what play
adds to them (the players' first-person view models, projectiles, effects,
objects made during play, the HUD's own images and recordings; the players'
and the bots' units and what they carry are in the world at the decision,
so they are among the objects counted). In a scripted match with the HUD
forced to 640 against 320, Danger Canyon and Timberland drew fewer models
at 640 (3 of 418 character views; 75 of 2,244 Warthog views and 52 item
views), Gephyrophobia, Sidewinder and Blood Gulch none fewer; at the
decision the room left past those models and the margin was 172 and about
210 KB on the first two, 269, 311 and 612 KB on the others: the headroom is
set between. Before this the HUD went 640 wherever its surfaces and one 448
KB piece for the models could be had, which moved with the heap's layout
(where small blocks lay) and on Danger Canyon and Timberland cost model
draws */
#define HUD_DETAIL_HEADROOM (240 * 1024)
#define HUD_DETAIL_MODELS 512

static unsigned long model_texture_allocation(int texture);

/* the room the models of the world's objects take (above) and the headroom:
what a 640 HUD must leave free */
static __attribute__((cold, noinline)) unsigned long hud_detail_models_room(void)
{
	short *tags = malloc(HUD_DETAIL_MODELS * sizeof(short));
	unsigned char *counted = models.header ? calloc(models.header->texture_count + 1, 1) : NULL;
	unsigned long room = MODEL_HEAP_MARGIN + HUD_DETAIL_HEADROOM;
	int count = tags && counted ? n64_render_game_world_models(tags, HUD_DETAIL_MODELS) : 0;

	for (int k = 0; k < count; k++)
	{
		struct model_record *model = tags[k] >= 0 && tags[k] < models.tag_count ? models.by_tag[tags[k]] : NULL;

		if (!model)
			continue;
		room += model->vertex_bytes + model->index_bytes + (unsigned long)(model->far_first + model->far_count) * 768;
		for (int b = 0; b < model->far_first + model->far_count; b++)
		{
			int texture = models.batches[model->first_batch + b].texture;

			if (texture >= 0 && texture < models.header->texture_count && !counted[texture])
			{
				counted[texture] = 1;
				room += model_texture_allocation(texture);
			}
		}
	}
	free(tags);
	free(counted);
	return room;
}

/* n64.h: whether bytes more fit beside everything the map shows. What the
models loaded already take is counted as free: hud_detail_models_room counts
them too */
int n64_render_room_beside_models(unsigned long bytes)
{
	if (!level.data || display_mode == DISPLAY_MENU || !models.loaded_bytes)
		return -1;
	return n64_heap_free() + display_own_blocks() + models.loaded_bytes + models.texture_bytes >=
		hud_detail_models_room() + bytes;
}

/* the surfaces of the HUD at 640x240: the display's two buffers (300 KB
each), then the 3D's 320x240 picture and its z-buffer (150 KB each) */
static const unsigned long hud_surfaces[4] = {640 * 240 * 2 + 256, 640 * 240 * 2 + 256, 320 * 240 * 2 + 256,
	320 * 240 * 2 + 256};

/* what they take from the heap, malloc's 8 bytes each too: each that still
fits in *room bytes of the maps' home goes there. *room: the bytes left */
static unsigned long hud_surfaces_on_heap(unsigned long *room)
{
	unsigned long on_heap = 0;

	for (int i = 0; i < 4; i++)
	{
		if (hud_surfaces[i] <= *room)
			*room -= hud_surfaces[i];
		else
			on_heap += hud_surfaces[i] + 8;
	}
	return on_heap;
}

/* Where the HUD at 640x240 leaves the models too little: the same with the
bytes the converter left out of the map's image, held until the display is
made (n64_map_give_back) and so not counted at first. On Ice Fields those are
830 KB, which the heap got right after a choice that had refused the HUD.
Counted, they take the surfaces that fit in them, and the heap gets the rest;
the models' room (hud_detail_models_room) is the same. The bytes the surfaces
take of them, or -1 where the models have too little then, too. Only this
choice counts them: the other display modes have more pixels to draw */
static __attribute__((cold)) long hud_detail_held(unsigned long free_bytes, unsigned long need)
{
	unsigned long held = n64_map_held(), room, rest, on_heap;

	if (!held)
		return -1;
	n64_map_home_free_part(&room);
	rest = room + held;
	on_heap = hud_surfaces_on_heap(&rest);
	rest = rest < held ? rest : held;
	return free_bytes + rest >= on_heap + need ? (long)(held - rest) : -1;
}

/* of the headroom (HUD_DETAIL_HEADROOM) so much may be the far hills': they give it
back in the match when a model finds no room. (Ice Fields with one player and eight
bots was 168 KB short of the whole headroom with hills of 169 KB) */
#define HILLS_IN_HEADROOM (176 * 1024)

/* HUD RESOLUTION HIGH DETAIL: its surfaces in the maps' home past the map's
image, each that still fits there (n64_display_lend), the others from the
heap, where the heap's free total less those leaves the models their room
(hud_detail_models_room); the surfaces are then looked for in the pieces
there are. 1 if made. */
static int try_hud_detail(void)
{
	int width = 320, height = 240;
	void *blocks[4] = {NULL, NULL, NULL, NULL};
	unsigned long home_size, room, held = 0, kept = 0;
	void *home = n64_map_home_free_part(&home_size);
	long lent = 0;
	int fits = 1, in_home = 0;
	heap_stats_t heap;

	{
		/* (the models' room first, on the totals: what the surfaces that
		the home cannot hold take from the heap) */
		unsigned long free_bytes = n64_heap_free() + display_own_blocks(), need = hud_detail_models_room(), on_heap;

		room = home_size;
		on_heap = hud_surfaces_on_heap(&room);
		if (free_bytes < on_heap + need)
		{
			unsigned long hills = horizon_bytes();

			kept = hills < HILLS_IN_HEADROOM ? hills : HILLS_IN_HEADROOM;
			lent = hud_detail_held(free_bytes + kept, need);
			/* (the far hills go only where those bytes are not enough, but
			the hills' are, alone or with them) */
			if (lent < 0 && free_bytes + kept >= on_heap + need)
				lent = 0;
			else if (lent < 0 && free_bytes + hills >= on_heap + need)
				lent = horizon_give_way(0) ? 0 : -1;
			else
			{
				if (lent < 0 && (lent = hud_detail_held(free_bytes + hills, need)) >= 0)
					horizon_give_way(0);
				if (lent >= 0)
				{
					n64_map_held_lend(lent);
					held = n64_map_held();
					home = n64_map_home_free_part(&home_size);
				}
			}
			if (lent < 0)
			{
				debugf("n64: no room for the HUD at 640x240 on this map: it would leave the models %lu KB, they need %lu KB\n",
					free_bytes > on_heap ? (free_bytes - on_heap) / 1024 : 0, need / 1024);
				return 0;
			}
		}
	}
	room = home_size;
	for (int i = 0; i < 4 && fits; i++)
	{
		if (hud_surfaces[i] <= room)
			room -= hud_surfaces[i], in_home++;
		else
			fits = (blocks[i] = malloc(hud_surfaces[i])) != NULL;
	}
	for (int i = 0; i < 4; i++)
		free(blocks[i]);
	if (!fits)
	{
		n64_map_held_lend(-lent);
		/* (no piece large enough beside the hills: once more without them) */
		return horizon_give_way(0) ? try_hud_detail() : 0;
	}
	if (in_home)
	{
		n64_display_lend(home, home_size);
		home_in_use = 1;
	}
	/* (240p, as high detail: no interlaced picture for the HUD; 480i is
	ultra detail's alone) */
	display_init((resolution_t){.width = 640, .height = 240, .interlaced = INTERLACE_OFF}, DEPTH_16_BPP, 2,
		GAMMA_NONE, wide_display_filters(640, INTERLACE_OFF));
	hud3d = surface_alloc(FMT_RGBA16, width, height);
	game_zbuf = surface_alloc(FMT_RGBA16, width, height);
	n64_display_lend(NULL, 0);
	if (!hud3d.buffer || !game_zbuf.buffer)
	{
		game_display_close();
		home_in_use = 0;
		n64_map_held_lend(-lent);
		return horizon_give_way(0) ? try_hud_detail() : 0;
	}
	/* (the 3D's colour is hud3d's: the display's buffers get the HUD and
	the views' copies, which use no z) */
	zbuf_apart(n64_rdram_banks(hud3d.buffer, (unsigned long)hud3d.stride * hud3d.height), 1);
	screen_width = width;
	screen_height = height;
	hud_scale_x = 640 / width;
	hud_scale_y = 240 / height;
	hud_clear_frames = 2;
	display_mode = DISPLAY_GAME_HIGH;
	n64_hud_forget_recordings();
	/* (the HUD 640 across: its full-width sprites, where there is room) */
	n64_hud_set_wide(1, hud_sprite_room(240, held + (level.horizon ? kept : 0)));
	sys_get_heap_stats(&heap);
	debugf("n64: HUD 640x240 over 3D %dx%d, %d of 4 surfaces in the maps' home, heap %d KB free\n", width, height,
		in_home, heap.free / 1024);
	return 1;
}

/* HUD RESOLUTION HIGH DETAIL asked for (over a 320x240 3D): whether the
memory it needs is there at all, the game's display (if on the heap) and the
models' cache counted as freed, and the far hills' room (try_hud_detail then says
whether it fits in the pieces there are); or with the bytes held for the map's image, and the
display counted as it is, two buffers or three and the z-buffer. Without it
nothing is touched, the game as without the setting (the display closed and made
again on a map that left little room found no z-buffer: "no memory for the
z-buffer", the PC cartridge's Infinity) */
static int hud_detail_may_fit(void)
{
	unsigned long home_size, need = hud_detail_models_room();
	unsigned long needed = 2 * (640UL * 240 * 2 + 256) + 2 * (320UL * 240 * 2 + 256) + need;
	unsigned long free_bytes = n64_heap_free() + display_own_blocks() + models.loaded_bytes + models.texture_bytes + horizon_bytes();

	n64_map_home_free_part(&home_size);
	return free_bytes + (home_in_use ? 0 : GAME_DISPLAY_BYTES) + home_size >= needed ||
		hud_detail_held(free_bytes + (home_in_use ? 0 : (home_size ? 4 : 3) * (320UL * 240 * 2)), need) >= 0;
}

/* The game's display in more detail, the first of these the map leaves
room for. Ultra detail starts at 480i -- 640x480 (two buffers of 600 KB and
the z-buffer's 600 KB, where 320x240 took 600 KB in all), else 512x480 (480
KB each, stretched to the same 4:3), each frame shown as both fields
(INTERLACE_FULL, as the menu); high detail at Perfect Dark's high
resolution, 640x240 at 240p: twice the pixels across, the same lines (300
KB each, three buffers or two), else 520x240, else 480x240. Neither
fitting: 320x240 as it was and a word on the screen. */
#define FIRST_HIGH_DETAIL_MODE 2
static __attribute__((cold, noinline)) void try_high_detail(void)
{
	static const struct
	{
		short width, height, interlaced, buffers;
	} modes[] = {
		{640, 480, 1, 2}, {512, 480, 1, 2}, {640, 240, 0, 3}, {640, 240, 0, 2},
		{520, 240, 0, 3}, {520, 240, 0, 2}, {480, 240, 0, 3}, {480, 240, 0, 2},
	};
	heap_stats_t heap;

	tried_high_detail = 1;
	/* (the HUD's text face and scope out of the count) */
	n64_hud_release_spare();
	display_hills = level.horizon != NULL;
	if (want_hud_detail && !want_high_detail && !hud_detail_may_fit())
	{
		/* (no word on the screen: the setting is on by default, and the
		HUD as it was is no fault -- its help says the map may leave no
		room) */
		char pieces[200];

		n64_heap_describe(pieces, sizeof(pieces));
		debugf("n64: no room for the HUD at 640x240 on this map, the display kept (heap %lu KB free, models %lu KB: %s)\n",
			n64_heap_free() / 1024, (models.loaded_bytes + models.texture_bytes) / 1024, pieces);
		return;
	}
	/* (the loading screen out of the z-buffer that closes with the display:
	drawn again into the next, n64_render_frame_begin) */
	n64_loading_map_close();
	rspq_wait();
	game_display_close();
	drop_all_models();
	/* (the models' memory freed: their releases were deferred) */
	rspq_wait();
	/* (the HUD at 640x240 over the 3D's 320x240; high and ultra detail have
	their HUD at their own resolution already) */
	if (want_hud_detail && !want_high_detail && try_hud_detail())
		return;
	for (int i = want_high_detail == N64_DETAIL_ULTRA ? 0 : FIRST_HIGH_DETAIL_MODE;
		want_high_detail && i < (int)(sizeof(modes) / sizeof(modes[0])); i++)
	{
		/* the buffers in the maps' home past the map's image, as many as
		fit there (a smaller map leaves room), the rest and the z-buffer
		from the heap */
		unsigned long surface = (unsigned long)modes[i].width * modes[i].height * 2 + 64, home_size;
		void *home = n64_map_home_free_part(&home_size);
		int in_home = home ? (int)(home_size / surface) : 0;

		if (in_home > modes[i].buffers)
			in_home = modes[i].buffers;
		if (display_fits(modes[i].width, modes[i].height, modes[i].buffers + 1 - in_home))
		{
			if (in_home)
			{
				n64_display_lend(home, home_size);
				home_in_use = 1;
			}
			display_init((resolution_t){.width = modes[i].width, .height = modes[i].height,
				.interlaced = modes[i].interlaced ? INTERLACE_FULL : INTERLACE_OFF},
				DEPTH_16_BPP, modes[i].buffers, GAMMA_NONE,
				wide_display_filters(modes[i].width, modes[i].interlaced ? INTERLACE_FULL : INTERLACE_OFF));
			n64_display_lend(NULL, 0);
			screen_width = modes[i].width;
			screen_height = modes[i].height;
			display_mode = DISPLAY_GAME_HIGH;
			n64_hud_forget_recordings();
			/* the z-buffer made now, as the frame's start would
			(display_get_zbuf): without one, the next mode down */
			if (display_get_zbuf()->buffer)
			{
				/* (a HUD 640 across, at 240 lines or 480: the full-width
				sprites, where there is room once the z-buffer is made too:
				asked before it, the room counted the z-buffer's 300 or 600
				KB as free) */
				n64_hud_set_wide(modes[i].width == 640, hud_sprite_room(modes[i].height, 0));
				sys_get_heap_stats(&heap);
				debugf("n64: %s detail %dx%d%s, %d buffers (%d in the maps' home), heap %d KB free\n",
					want_high_detail == N64_DETAIL_ULTRA ? "ultra" : "high", screen_width, screen_height,
					modes[i].interlaced ? " interlaced" : "", modes[i].buffers, in_home, heap.free / 1024);
				return;
			}
			n64_hud_set_wide(0, 0);
			game_display_close();
			home_in_use = 0;
			display_mode = DISPLAY_GAME;
		}
	}
	/* None fits: the 320x240 display again, by game_display_init's own calls
	(their blocks made first: game_room_trial); where they fail, in the room
	the closed display left, taken from the heap. Since the close nothing
	has kept memory it took (the probes, the models' releases are freed), so
	the chunks the closed display left are free. */
	unsigned long available;
	n64_map_home_free_part(&available);
	int buffers = available == 0 ? 2 : 3, trial = game_room_trial(buffers), taken = !trial;
	if (taken)
		game_room_take(buffers + 1);
	game_display_init();
	/* (the buffers where game_display_init's calls put them, no z-buffer from
	game_display_init's routes nor from libdragon's, asked for now as the
	frame's start would: the display again, in the room taken) */
	if (trial == 1 && !game_zbuf.buffer && !display_get_zbuf()->buffer)
	{
		game_display_close();
		home_in_use = 0;
		game_room_take(buffers + 1);
		game_display_init();
		taken = 1;
	}
	/* (where the room was taken -- where the game stopped before -- the
	uncached reserve a failed request gave back is taken again now, before
	the frame's loads spend its room; if it fails, the frame's start tries) */
	if (taken && n64_uncached_reserve_missing())
		n64_uncached_reserve_take();
	if (want_high_detail)
		notice_high_detail_until = get_ticks() + TICKS_FROM_MS(6000);
	{
		/* (what the heap had: its free pieces) */
		char pieces[200];

		n64_heap_describe(pieces, sizeof(pieces));
		debugf("n64: no room for %s on this map (heap %lu KB free: %s)\n",
			want_high_detail == N64_DETAIL_ULTRA ? "ultra detail" : want_high_detail ? "high detail" : "the HUD at 640x240",
			n64_heap_free() / 1024, pieces);
	}
}

int n64_render_screen_height(void)
{
	return screen_height;
}

/* ---------- ZOOM SHADE AUTO's measure (n64.h)

What decides BLEND's cost is how fast the RDP runs. Its blended fill reads
and writes memory, which takes about the same time on the N64 and where the
RDP runs faster (a whole 320x240 picture: about 2.6 ms on both); but the
rest of a frame's drawing follows the RDP's clock, so where that clock runs
faster the RDP finishes its frames early and BLEND's fill costs nothing
there. So AUTO measures the RDP's clock against the CPU's counter (which
runs at the same rate wherever the RDP runs faster: about 46.9 MHz, 781,250
ticks a 60th of a second): the RDP's clock counter (DP_CLOCK, 24 bits)
counts 62.5 MHz on the N64, so 4 RDP clocks for 3 CPU ticks is the N64's
rate, 1.00. BLEND at a rate of 1.25 or more (where the RDP runs 1.5x, BLEND
cost nothing measurable), or when a blended fill of a 320x240 picture took
under 500 us: no RDP takes that little for 76,800 blended pixels (at one
pixel a clock, its peak, the N64's takes 1,229 us; under 500 us it would
run over 2.4x the N64's clock) -- an emulator that gives the RDP no time,
which draws BLEND as fast as anything. Else the slow choice.

The rate is measured over the latest second of frames before the first game:
the two counters are read at each frame's end and summed in quarter seconds
of frames (BLEND_PART_MS), of which the latest four make the second
(BLEND_PARTS); a frame that took over 100 ms is left out, as the RDP's
24-bit counter wraps in 0.18 s at 1.5x the N64's clock. The choice is made
once, as the first game starts (n64_render_blend_choose), from that second
-- or from what there is, if a game starts within a second of the first
picture -- and kept until the power is off. (Where the RDP runs 1.5x, its
clock ran at the N64's rate for the first 7 s after the first picture and at
1.5x from then on: during the start's fill and the first seconds of frames
the rate read 1.00, while every frame of the game read 1.50. The latest
second before the game is what the game's drawing runs at.)

The fill is timed once, at the start, before the first picture: into the
game's z-buffer, which every frame clears before it uses it (nothing shown,
no memory taken), with the VI showing a picture as in a game. Its end is
the RDP's own: a SYNC_FULL's interrupt, the CPU's counter read in it. (The
RSP's wait for the RDP, which rspq_wait ends on, polls the RDP's busy flag,
which right after the RDP is given new commands may still read idle: the
likely cause of a try that read a fill of 37 us on the N64, one in 20.)
BLEND_TRIES tries, the longest kept, so that a short try cannot choose */
#define BLEND_TRIES 3
#define BLEND_FLOOR_US 500
#define BLEND_PART_MS 250
#define BLEND_PARTS 4 /* the latest second */
_Static_assert(BLEND_PARTS * BLEND_PART_MS == 1000 && !(BLEND_PARTS & (BLEND_PARTS - 1)), "a second of parts, a power of 2");
#define BLEND_FRAME_MAX_MS 100
unsigned long n64_render_blend_ticks;
int n64_render_blend_slow, n64_render_blend_chosen;

static volatile int blend_ended;
static volatile uint32_t blend_end_ticks;
/* (the frames' measure) the last frame's counters; the latest quarter
seconds of frames kept (a ring: CPU ticks and RDP clocks; 0 until made),
how many there have been, and the one being summed */
static int blend_started, blend_parts_done;
static uint32_t blend_last_ticks, blend_last_clock;
static uint32_t blend_part_ticks[BLEND_PARTS], blend_part_clocks[BLEND_PARTS];
static uint32_t blend_sum_ticks, blend_sum_clocks;

/* (the SYNC_FULL's callback, in the RDP's interrupt) */
static void blend_end(void *arg)
{
	blend_end_ticks = TICKS_READ();
	blend_ended = 1;
}

/* AUTO's choice, once (the first game's start, or the first zoomed view
before it): from the latest second of frames, or all of them if there is
less (none: the slow choice, but for an emulator's fill); 1 if BLEND is too
slow */
int n64_render_blend_choose(void)
{
	if (!n64_render_blend_chosen)
	{
		n64_render_blend_chosen = 1;
		/* (under a second: the part being summed too; the ring's parts not
		made yet are 0) */
		if (blend_parts_done >= BLEND_PARTS)
			blend_sum_ticks = blend_sum_clocks = 0;
		for (int i = 0; i < BLEND_PARTS; i++)
		{
			blend_sum_ticks += blend_part_ticks[i];
			blend_sum_clocks += blend_part_clocks[i];
		}
		/* slow under 1.25x the N64's clock: 4 RDP clocks for 3 CPU ticks is
		1.00, so 1.25x is 5 for 3 (clocks x 3 against ticks x 5); and no
		frames, the same; but for a fill under the floor (none ended: no
		floor) */
		n64_render_blend_slow = (!blend_sum_ticks ||
			(unsigned long long)blend_sum_clocks * 3 < (unsigned long long)blend_sum_ticks * 5) &&
			!(n64_render_blend_ticks && TICKS_TO_US(n64_render_blend_ticks) < BLEND_FLOOR_US);
	}
	return n64_render_blend_slow;
}

/* (n64.h) the measure as the Settings' AUTO rows read it: they depend on
this pair only, not on how the speed is measured */
int n64_render_slow(void)
{
	return n64_render_blend_choose();
}

int n64_render_speed_known(void)
{
	return n64_render_blend_chosen;
}

/* a frame's sample: CPU ticks and RDP clocks since the frame before, into
the quarter second being summed; a full one into the ring */
static void blend_sample(uint32_t ticks, uint32_t clocks)
{
	if (!ticks || ticks > TICKS_FROM_MS(BLEND_FRAME_MAX_MS))
		return;
	blend_sum_ticks += ticks;
	blend_sum_clocks += clocks;
	if (blend_sum_ticks >= TICKS_FROM_MS(BLEND_PART_MS))
	{
		blend_part_ticks[blend_parts_done & (BLEND_PARTS - 1)] = blend_sum_ticks;
		blend_part_clocks[blend_parts_done & (BLEND_PARTS - 1)] = blend_sum_clocks;
		blend_parts_done++;
		blend_sum_ticks = blend_sum_clocks = 0;
	}
}

/* (each frame's end, n64_render_frame_end, until the choice is made) */
static void blend_frame(void)
{
	uint32_t now = TICKS_READ(), clock = *DP_CLOCK & 0xFFFFFF;

	if (blend_started)
		blend_sample(now - blend_last_ticks, (clock - blend_last_clock) & 0xFFFFFF);
	blend_started = 1;
	blend_last_ticks = now;
	blend_last_clock = clock;
}

static void measure_blend(void)
{
	uint32_t ticks[BLEND_TRIES] = {0};

	if (game_zbuf.buffer)
	{
		rdpq_attach(&game_zbuf, NULL);
		rdpq_mode_push();
		rdpq_set_mode_standard();
		rdpq_mode_combiner(RDPQ_COMBINER_FLAT);
		rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
		rdpq_set_prim_color(RGBA32(0, 0, 0, 135));
		for (int i = 0; i < BLEND_TRIES; i++)
		{
			uint32_t start;

			/* (everything before it done; then the fill alone, to the RDP's
			interrupt at its end, a tenth of a second at most) */
			rspq_wait();
			blend_ended = 0;
			start = TICKS_READ();
			rdpq_fill_rectangle(0, 0, game_zbuf.width, game_zbuf.height);
			rdpq_sync_full(blend_end, NULL);
			rspq_flush();
			while (!blend_ended && TICKS_READ() - start < TICKS_FROM_MS(100))
				;
			if (blend_ended)
				ticks[i] = blend_end_ticks - start;
		}
		rdpq_mode_pop();
		rdpq_detach_wait();
	}
	/* (the longest try's time, from 0: this runs once; 0 ticks: none ended) */
	for (int i = 0; i < BLEND_TRIES; i++)
		if (ticks[i] > n64_render_blend_ticks)
			n64_render_blend_ticks = ticks[i];
}

__attribute__((cold)) void n64_render_initialize(void)
{
	char setting[16];

	/* (port.json flag "debug_rspq_words=<n>": another size) */
	if (n64_debug_text("debug_rspq_words", setting, sizeof(setting)))
		rspq_lowpri_buffer_words = atoi(setting);
	debugf("n64: rspq buffers of %d words\n", rspq_lowpri_buffer_words);
	renderer.clear_color = RGBA32(96, 112, 140, 0xFF);
	game_display_init();
	rdpq_init();
	/* (port.json flag "debug_rdpq": libdragon's RDP validator, every command
	the RDP runs checked on the CPU -- slow -- and the first that would hang
	a console stopped on, disassembled) */
	if (n64_debug_flag("debug_rdpq"))
		rdpq_debug_start();
	t3d_init((T3DInitParams){});
	for (int i = 0; i < MAXIMUM_VIEWS; i++)
	{
		/* the camera and projection matrices in a ring the RSP reads from
		while the CPU goes on: two per frame (the world's, the first-person
		weapon's) for each frame in flight and one more. Unbuffered, tiny3d
		kept one copy that each attach overwrote, and once the CPU ran
		ahead of the RSP the world's later batches and objects were drawn
		with the weapon's 16-unit far plane: distant terrain came and went */
		renderer.viewports[i] = t3d_viewport_create_buffered(2 * (FRAMES_IN_FLIGHT + 1));
		/* triangles reaching past twice the view are clipped (the RDP's
		scissor trims the rest), tiny3d's default. At four times (fewer
		clipped on the RSP) a big floor or wall near the eye kept its parts
		far off the screen's sides, close to the eye: the triangle setup
		scales 1/w by each triangle's nearest corner, so the texture's
		1/32-texel step was magnified over the whole triangle and its
		texture swam as the eye moved */
		renderer.viewports[i].guardBandScale = GUARD_BAND_SCALE;
	}
	{
		/* measuring (port.json flag "debug_guard=<1-15>"): another guard band */
		char text[16];

		if (n64_debug_text("debug_guard", text, sizeof(text)) && atoi(text) > 0)
		{
			for (int i = 0; i < MAXIMUM_VIEWS; i++)
				renderer.viewports[i].guardBandScale = atoi(text) & 15;
		}
		debug_cull_front = n64_debug_flag("debug_cull_front");
		if (n64_debug_text("debug_level_parts", text, sizeof(text)))
			debug_level_parts = atoi(text);
		if (n64_debug_text("debug_fog_test", text, sizeof(text)))
			debug_fog_test = atoi(text);
	}
	for (int i = 0; i < FRAMES_IN_FLIGHT; i++)
	{
		renderer.matrices[i] = malloc_uncached(sizeof(T3DMat4FP) * MATRICES_PER_FRAME);
		if (!renderer.matrices[i]) n64_fatal("no memory for renderer frame matrices");
	}
	renderer.matrix_room = MATRICES_PER_FRAME;
	n64_plain_text_load();
	/* the models' render modes, recorded now (the debug flags read): made
	with the first model a game loaded they stayed for good wherever the
	heap had room then, in the middle of what the next map and the menu
	wanted. With ANTI-ALIASING first, then again as it is set: a mode keeps
	the room its blocks once took, and some take more with it, so that the
	setting's change at a menu's end makes nothing new (n64_render_set_antialias) */
	{
		int antialias = want_antialias;

		want_antialias = 1;
		record_model_modes(0);
		want_antialias = antialias;
		record_model_modes(1);
	}
	/* and the RDP output's park, for the same reason (n64_render_park_rdp_output) */
	record_rdp_output_park();
	/* (ZOOM SHADE AUTO's fill: the RDP ready, the display up) */
	measure_blend();
	if (n64_debug_flag("debug_overview"))
		debug_overview = 1;
	debug_gpu_time = n64_debug_flag("debug_gpu_time");
	if (n64_debug_flag("debug_untextured"))
		debug_untextured = 1;
	{
		char text[16];

		if (n64_debug_flag("debug_rdpq") && n64_debug_text("debug_rdpq_log", text, sizeof(text)))
			debug_rdpq_log_frame = strtoul(text, NULL, 10);
	}
}

/* a model texture's sprite, its buffer allocated first, of the size the
asset needs (asset_loadf_into with no buffer): memalign answers NULL where
the heap has no piece for it, where sprite_load (asset_load) would stop the
game. The buffer is aligned to 32 bytes, as asset_load aligns it, so the
heap is laid out as with sprite_load. The sprite owns the buffer, as
sprite_load's. NULL: no room for the buffer. A file that is missing or
cannot be read stops the game, as with sprite_load */
static sprite_t *load_texture_checked(const char *path)
{
	FILE *file = fopen(path, "rb");
	struct stat st;
	int sz, size = 0;
	void *buf;
	sprite_t *sprite;
	int ok;

	/* (the calls outside assertf, which is empty under NDEBUG) */
	assertf(file, "File not found: %s", path);
	ok = fstat(fileno(file), &st) == 0 && st.st_size > 0;
	assertf(ok, "Cannot read %s", path);
	sz = (int)st.st_size;
	asset_loadf_into(file, &sz, NULL, &size);
	assertf(size > 0, "Not an asset: %s", path);
	buf = memalign(32, size);
	if (!buf)
	{
		fclose(file);
		return NULL;
	}
	ok = lseek(fileno(file), 0, SEEK_SET) == 0;
	ok = ok && asset_loadf_into(file, &sz, buf, &size);
	assertf(ok, "Cannot read %s", path);
	(void)ok;
	fclose(file);
	sprite = sprite_load_buf(buf, sz);
	if ((void *)sprite != buf)
		free(buf);
	else
		sprite->flags |= SPRITE_FLAGS_OWNEDBUFFER;
	return sprite;
}

/* a model texture: read when a model that uses it is loaded, freed (once
the RSP is done with it) when the last such model is dropped */
static sprite_t *acquire_texture(int texture)
{
	char path[64];

	if (texture < 0 || texture >= models.header->texture_count)
		return NULL;
	if (!models.sprites[texture])
	{
		snprintf(path, sizeof(path), "rom:/tex/%.24s.sprite", models.textures[texture].name);
		models.sprites[texture] = load_texture_checked(path);
		if (!models.sprites[texture])
			return NULL;
		surface_t pixels = sprite_get_pixels(models.sprites[texture]);

		models.texture_size[texture] = pixels.stride * pixels.height + 512;
		models.texture_bytes += models.texture_size[texture];
		models.texture_reads++;
	}
	models.texture_users[texture]++;
	return models.sprites[texture];
}

static void release_texture(int texture)
{
	if (texture < 0 || texture >= models.header->texture_count || !models.sprites[texture] ||
		--models.texture_users[texture])
		return;
	rdpq_call_deferred((void (*)(void *))sprite_free, models.sprites[texture]);
	models.sprites[texture] = NULL;
	models.texture_bytes -= models.texture_size[texture];
}

/* a model's data and recordings, freed once the RSP is done with them */
struct model_release
{
	uint8_t *data;
	rspq_block_t **setups, **blocks;
	int count;
};

static void release_model_contents(struct model_release *release)
{
	for (int i = 0; i < release->count; i++)
	{
		if (release->setups && release->setups[i])
			rspq_block_free(release->setups[i]);
		if (release->blocks && release->blocks[i])
			rspq_block_free(release->blocks[i]);
	}
	free(release->setups);
	free(release->blocks);
	free(release->data);
}

static void release_model(void *argument)
{
	struct model_release *release = argument;

	release_model_contents(release);
	free(release);
}

/* After a block runs, libdragon writes the RDP commands that follow into the
room left at the end of the block's RDP buffer, until it is full (rdpq.c,
__rdpq_block_end) -- so a block whose commands the RDP has finished can
still be where the RSP writes the next ones. rspq_wait() moves the writing
back to libdragon's own buffers before anything is freed; rdpq_call_deferred
(the model cache's and the HUD's frees) does not. Running this block, made
once and never freed, just before such a free moves the writing into its
room instead. Its end state leaves rdpq's tracking at "unknown" but for the
pipe: every later sync is still made. (GitHub issues 6, 7 and 11: consoles'
RDP crashes and garbage executed; a freed block still in use is one way to
them) */
static rspq_block_t *rdp_output_park;

/* Recorded at the renderer's start (n64_render_initialize), not at its first
use. Recorded at its first use -- in the first game -- it stayed for good
wherever the heap had room then, and that can be the maps' home's tail,
which the menu gives back between games (n64_map_boot_complete): a later
map whose image needs more than 3 MB could not grow the home back past it
("no memory to resize map arena: 3072 -> 4199 KB" in ares: PC Expansion,
high detail, Danger Canyon then Death Island) */
static void record_rdp_output_park(void)
{
	rspq_block_begin();
	rdpq_sync_pipe();
	rdp_output_park = rspq_block_end();
}

void n64_render_park_rdp_output(void)
{
	/* (port.json flag "debug_no_park": not parked, as before, for tests) */
	if (n64_debug_flag("debug_no_park"))
		return;
	rspq_block_run(rdp_output_park);
}

static void drop_queued_draws(int model_index);
static int queued_draws_of(int model_index);
/* (an obstacle drawn in this view that standin_pending had no room for: no
model drawn in the frame is pushed out until the flush, load_model) */
static int standin_pending_lost;

static void drop_model(int index)
{
	struct loaded_model *loaded = &models.loaded[index];
	struct model_record *model = &models.models[index];
	struct model_release fallback, *release;

	if (!loaded->data)
		return;
	/* (a model drawn in this frame -- the tiers' push-out, load_model --
	with draws of it queued: the queue drawn first, so that those draws are
	drawn, and the model's memory freed (a deferred call) once the RSP has
	drawn them. A flush in the middle of a view, as a full queue makes one
	(queue_draw): load_model runs before render_object queues the asking
	object's draws and sets its matrices, so the flush has only the draws
	queued before it. Should any still be queued, they are not drawn,
	whatever the model's slot holds by the flush (drop_queued_draws); its
	next load told from this one) */
	if (loaded->last_drawn == renderer.frame_index)
	{
		if (queued_draws_of(index))
			flush_draws();
		drop_queued_draws(index);
	}
	loaded->generation++;
	release = malloc(sizeof(*release));
	if (!release)
		release = &fallback;
	release->data = loaded->data;
	release->setups = loaded->setups;
	release->blocks = loaded->blocks;
	release->count = model->far_first + model->far_count;
	if (release == &fallback)
	{
		/* Reclaim the payload before texture releases need deferred-call
		metadata. This path is outside block recording, like the deferred path. */
		rspq_wait();
		release_model_contents(release);
	}
	else
	{
		n64_render_park_rdp_output();
		rdpq_call_deferred(release_model, release);
	}
	for (int b = 0; b < model->far_first + model->far_count; b++)
		release_texture(models.batches[model->first_batch + b].texture);
	models.loaded_bytes -= model->vertex_bytes + model->index_bytes;
	models.far_bytes -= loaded->far_bytes;
	loaded->far_bytes = 0;
	loaded->data = NULL;
	loaded->setups = NULL;
	loaded->blocks = NULL;
}

/* every model in the cache dropped (the RSP done with them:
try_high_detail) */
static void drop_all_models(void)
{
	if (!models.header || !models.loaded)
		return;
	for (int i = 0; i < models.header->model_count; i++)
		drop_model(i);
}

/* whether count blocks of size bytes can be had at once */
static int heap_has_room(unsigned long size, int count)
{
	void *blocks[8];
	int have = 0, room;

	count = count < 8 ? count : 8;
	while (have < count && (blocks[have] = malloc(size)) != NULL)
		have++;
	room = have == count;
	while (have > 0)
		free(blocks[--have]);
	return room;
}

/* the most of the model cache n64_render_make_room drops in one call */
#define MAKE_ROOM_LIMIT (160 * 1024)

/* room on the heap for something the HUD is about to allocate (its
recording), count blocks of size bytes to be had at once. The model cache
fills the heap down to its margin, and what comes after it (the HUD's
recordings and uploads, its sprites, the bots' paths) could use that up: the
HUD ran out of memory recording (__rdpq_block_next_buffer). Short of room,
the models drawn longest ago are dropped (none drawn in the frames still in
flight: their memory comes back once the RSP is done with them), up to
MAKE_ROOM_LIMIT of them a call; 0 if that isn't enough. Not while recording
a block (rspq_wait) */
static int first_person_model(int index);

int n64_render_make_room(unsigned long size, int count)
{
	unsigned long dropped = 0;

	while (!heap_has_room(size, count))
	{
		unsigned long round = 0;

		/* (the projectiles' module given back first, n64_particles.c, then
		the teammates' markers' sprite, n64_hud.c) */
		if (n64_projectiles_give_back() || n64_hud_give_back_markers(size))
			continue;
		if (!models.header || !models.loaded)
			return 0;
		/* (a round's models, then one wait for the RSP) */
		while (round < size && dropped + round < MAKE_ROOM_LIMIT)
		{
			int oldest = -1;

			for (int i = 0; i < models.header->model_count; i++)
			{
				/* (nor a view model drawn lately: first_person_model) */
				if (models.loaded[i].data && models.loaded[i].last_drawn + FRAMES_IN_FLIGHT < renderer.frame_index &&
					!first_person_model(i) && (oldest < 0 || models.loaded[i].last_drawn < models.loaded[oldest].last_drawn))
					oldest = i;
			}
			if (oldest < 0)
				break;
			round += models.models[oldest].vertex_bytes + models.models[oldest].index_bytes;
			drop_model(oldest);
		}
		if (!round)
			return 0;
		dropped += round;
		rspq_wait();
	}
	return 1;
}

int n64_render_room_leaving(unsigned long size, unsigned long margin)
{
	if (n64_heap_free() < size + margin || !n64_heap_has(size))
		n64_render_make_room(size + margin, 1);
	return n64_heap_free() >= size + margin && n64_heap_has(size);
}

/* the render modes of model batches, recorded once each: textured (the
doubling is in the texture), shaded by the baked sky light, one RDP cycle;
glows unlit and cut out; untextured; textured and cut out where the
texture's alpha is under half (Halo's alpha-tested model shaders: a snow
pine's needles, MATERIAL_ALPHA_TEST); glows of one colour translucent, over
the rest (their order last: MATERIAL_BLEND) */
enum { MODEL_MODE_TEXTURED, MODEL_MODE_GLOW, MODEL_MODE_UNTEXTURED, MODEL_MODE_CUTOUT, MODEL_MODE_BLEND,
	MODEL_MODES_WITH_DEPTH,
	/* the same, for skies: no depth */
	NUMBER_OF_MODEL_MODES = MODEL_MODES_WITH_DEPTH * 2 };
/* a translucent glow whose texture is an intensity (I4 or I8: the powerups'
energy and glass, tools/n64/models.py tinted_glow_texture,
tinted_glass_texture): the texel its strength, the vertices its colour, paler
where it is strong; without and with fog, after
the modes above in the draws' order. Recorded only when a model with such a
batch is loaded, dropped with the map's models (record_tinted_glow_modes) */
enum { MODEL_TINTED_GLOW = 2 * NUMBER_OF_MODEL_MODES, MODEL_TINTED_GLOW_FOG };
/* a tinted glow's colour at its texel's full strength: its vertices' plus
this (MODEL_TINTED_GLOW), the powerups' veins pale -- the overshield's red
toward salmon, the active camouflage's blue toward a pale cyan, as Halo's
added light runs past white in its brightest channel */
#define TINTED_GLOW_LIFT RGBA32(110, 90, 70, 255)
/* The tinted glows' modes come before the cloaked units'. Cloaked units need
only three extra modes with and without fog; skies never inherit unit camouflage. */
enum { MODEL_CLOAK_TEXTURED, MODEL_CLOAK_GLOW, MODEL_CLOAK_UNTEXTURED,
	MODEL_CLOAK_KINDS, MODEL_CLOAK_FIRST = MODEL_TINTED_GLOW_FOG + 1,
	/* the shield's flare, last in the order (n64_render_set_shield_flare):
	over a drawn body as a decal (the same vertices, the same depth); over a
	camouflaged body, which writes no depth, or on the shell, a plain depth
	test */
	MODEL_FLARE = MODEL_CLOAK_FIRST + 2 * MODEL_CLOAK_KINDS, MODEL_FLARE_DEPTH,
	/* (SCREEN CHEAT: a hidden body's flare where the flash would be -- its
	shape in the flare's colour, a plain depth test) */
	MODEL_FLARE_FLAT,
	MODEL_MODE_COUNT };
static rspq_block_t *model_modes[MODEL_MODE_COUNT];
typedef char verify_model_mode_sort_bits[MODEL_MODE_COUNT <= 32 ? 1 : -1];
static void flare_veins_update(void);
static void free_tinted_glow_modes(void);
/* (SCREEN CHEAT: the object drawn is its flare alone,
n64_render_object_flare_only; the flat flare's mode, recorded at the start
with the others, drawn only in a Screen Cheat game, n64_screen_cheat_stub.c,
set before the level's load) */
static int flare_only;
extern unsigned char n64_screen_cheat;

/* a batch drawn as a tinted glow: translucent (MATERIAL_BLEND), not a sky's,
its texture an intensity */
static int tinted_glow(sprite_t *sprite, int flags)
{
	return sprite && (flags & MATERIAL_BLEND) && !(flags & MATERIAL_SKY) &&
		(sprite_get_format(sprite) == FMT_I4 || sprite_get_format(sprite) == FMT_I8);
}

static int model_mode(sprite_t *sprite, int flags, unsigned char opacity)
{
	/* (a long glow, a beam emitter's pulse, without the drawn fog, which
	hides whatever is past its end: Halo's takes a part of a light's strength
	at most -- Infinity's 0.4 -- and the pulse is seen across the map) */
	int fog = renderer.fog && !(long_drawing && (flags & MATERIAL_GLOW));
	int mode = !sprite ? MODEL_MODE_UNTEXTURED : (flags & MATERIAL_BLEND) ? MODEL_MODE_BLEND :
		(flags & MATERIAL_GLOW) ? MODEL_MODE_GLOW : (flags & MATERIAL_ALPHA_TEST) ? MODEL_MODE_CUTOUT :
		MODEL_MODE_TEXTURED;

	if (opacity < 255 && !(flags & MATERIAL_SKY))
		return MODEL_CLOAK_FIRST + (fog ? MODEL_CLOAK_KINDS : 0) +
			(!sprite ? MODEL_CLOAK_UNTEXTURED : flags & (MATERIAL_GLOW | MATERIAL_BLEND) ?
			MODEL_CLOAK_GLOW : MODEL_CLOAK_TEXTURED);
	if (tinted_glow(sprite, flags))
		return renderer.fog ? MODEL_TINTED_GLOW_FOG : MODEL_TINTED_GLOW;
	if (flags & MATERIAL_SKY)
		mode += MODEL_MODES_WITH_DEPTH;
	return fog ? mode + NUMBER_OF_MODEL_MODES : mode;
}

/* each mode not yet recorded; again: every mode recorded again, in its own
block (n64_render_set_antialias). The flare modes too, at the start with the
others, whatever SHIELD FLARE's tier, and kept (about 1-2 KB, with Screen
Cheat's flat flare): recorded at a game's start -- the tier set at the menu's
end -- their blocks lay in the middle of the heap, past the map's arena,
which then could not grow for a larger map ("no memory to resize map arena:
3072 -> 4199 KB" on the PC Expansion's Death Island, "3072 -> 4471 KB" on
Infinity) */
static void record_model_modes(int again)
{
	for (int mode = 0; mode < MODEL_MODE_COUNT; mode++)
	{
		/* (the tinted glows' apart: record_tinted_glow_modes) */
		if ((model_modes[mode] && !again) || mode == MODEL_TINTED_GLOW || mode == MODEL_TINTED_GLOW_FOG)
			continue;
		if (mode == MODEL_FLARE_FLAT)
		{
			rspq_block_begin_reuse(model_modes[mode]);
			rdpq_mode_begin();
			rdpq_set_mode_standard();
			rdpq_mode_zbuf(debug_fog_test != 4, false);
			rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, PRIM), (0, 0, 0, PRIM)));
			rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
			rdpq_mode_end();
			model_modes[mode] = rspq_block_end();
			continue;
		}
		if (mode == MODEL_FLARE || mode == MODEL_FLARE_DEPTH)
		{
			/* the colour from the tag's (PRIM) toward white with the vein
			texture's intensity, its core; its alpha the texture's times
			PRIM's, plus ENV's (the haze over a small body); blended toward
			it, as the camouflage and the glows (the blender wraps on an
			add); no depth written */
			rspq_block_begin_reuse(model_modes[mode]);
			rdpq_mode_begin();
			rdpq_set_mode_standard();
			rdpq_mode_zbuf(debug_fog_test != 4, false);
			if (mode == MODEL_FLARE)
				rdpq_mode_zmode(ZMODE_DECAL);
			rdpq_mode_persp(true);
			rdpq_mode_filter(FILTER_BILINEAR);
			rdpq_mode_combiner(RDPQ_COMBINER1((ONE, PRIM, TEX0, PRIM), (TEX0, 0, PRIM, ENV)));
			rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
			rdpq_mode_end();
			model_modes[mode] = rspq_block_end();
			continue;
		}
		int kind = mode % MODEL_MODES_WITH_DEPTH;
		int depth = mode % NUMBER_OF_MODEL_MODES < MODEL_MODES_WITH_DEPTH;
		int cloak = mode >= MODEL_CLOAK_FIRST;
		int cloak_kind = (mode - MODEL_CLOAK_FIRST) % MODEL_CLOAK_KINDS;

		rspq_block_begin_reuse(model_modes[mode]);
		rdpq_mode_begin();
		rdpq_set_mode_standard();
		rdpq_mode_zbuf((cloak || depth) && debug_fog_test != 4, cloak ? false : depth);
		rdpq_mode_persp(true);
		rdpq_mode_fog((cloak ? mode >= MODEL_CLOAK_FIRST + MODEL_CLOAK_KINDS :
			mode >= NUMBER_OF_MODEL_MODES) ? RDPQ_FOG_STANDARD : 0);
		rdpq_mode_filter(FILTER_BILINEAR);
		if (cloak)
		{
			/* Keep authored texture coverage and shaded armour, using PRIM
			alpha for translucency; SHADE alpha remains available to fog. */
			if (cloak_kind == MODEL_CLOAK_UNTEXTURED)
				rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, SHADE), (0, 0, 0, PRIM)));
			else if (cloak_kind == MODEL_CLOAK_GLOW)
				rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, TEX0), (TEX0, 0, PRIM, 0)));
			else
				rdpq_mode_combiner(RDPQ_COMBINER1((TEX0, 0, SHADE, 0), (TEX0, 0, PRIM, 0)));
			rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
		}
		else if (kind == MODEL_MODE_GLOW && !depth)
		{
			/* (a sky's glow: the title's galaxy band, MATERIAL_SKY being
			the title's alone; tools/n64/ui.py) Halo adds it to what is
			behind it. Its texture is the band's intensity, I: the blend's
			alpha, the colour on a ramp from the vertices' colour, where
			the band is dim, to white, by the same intensity: out = colour
			x I + behind x (1 - I). The RDP's additive blend would wrap
			where the bright core and a star pass white; this one cannot
			overflow */
			rdpq_mode_combiner(RDPQ_COMBINER1((ONE, SHADE, TEX0, SHADE), (0, 0, 0, TEX0)));
			rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
		}
		else if (kind == MODEL_MODE_GLOW)
		{
			rdpq_mode_combiner(RDPQ_COMBINER_TEX);
			rdpq_mode_alphacompare(128);
		}
		else if (kind == MODEL_MODE_TEXTURED)
			rdpq_mode_combiner(RDPQ_COMBINER_TEX_SHADE);
		else if (kind == MODEL_MODE_CUTOUT)
		{
			rdpq_mode_combiner(RDPQ_COMBINER_TEX_SHADE);
			rdpq_mode_alphacompare(128);
		}
		else if (kind == MODEL_MODE_BLEND)
		{
			/* the texture's colour at GLOW_ALPHA (the shade's alpha is the
			fog), blended (the RDP cannot add: its blender wraps), tested
			against the depth but not written; a texel without alpha not
			drawn (the powerups' energy is a pattern, the rest of its
			texture adds nothing in Halo) */
			rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, TEX0), (TEX0, 0, PRIM, 0)));
			rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
			rdpq_mode_zbuf(depth && debug_fog_test != 4, false);
		}
		else
			rdpq_mode_combiner(RDPQ_COMBINER_SHADE);
		/* (Settings: ANTI-ALIASING, on the opaque surfaces) */
		if (want_antialias && !cloak && (kind == MODEL_MODE_TEXTURED || kind == MODEL_MODE_CUTOUT ||
			kind == MODEL_MODE_UNTEXTURED))
			rdpq_mode_antialias(AA_STANDARD);
		rdpq_mode_end();
		if (!cloak && kind == MODEL_MODE_BLEND)
			rdpq_set_prim_color(RGBA32(255, 255, 255, GLOW_ALPHA));
		model_modes[mode] = rspq_block_end();
	}
}

/* the tinted glows' modes (MODEL_TINTED_GLOW), when a model with such a batch
is loaded (load_model): the vertices' colour (the light's hue) lifted by ENV,
TINTED_GLOW_LIFT, as much as the texel is strong (Halo's added light, paler in
the energy's veins), at the texel's strength; blended toward it, as the other
glows (the blender wraps on an add), tested against the depth but not
written. Not antialiased: their blocks need no room for that setting. Freed
with the map's models (load_models), so a map that draws no such batch keeps
their room */
static void record_tinted_glow_modes(void)
{
	for (int mode = MODEL_TINTED_GLOW; mode <= MODEL_TINTED_GLOW_FOG; mode++)
	{
		if (model_modes[mode])
			continue;
		rspq_block_begin();
		rdpq_mode_begin();
		rdpq_set_mode_standard();
		rdpq_mode_zbuf(debug_fog_test != 4, false);
		rdpq_mode_persp(true);
		rdpq_mode_fog(mode == MODEL_TINTED_GLOW_FOG ? RDPQ_FOG_STANDARD : 0);
		rdpq_mode_filter(FILTER_BILINEAR);
		rdpq_mode_combiner(RDPQ_COMBINER1((TEX0, 0, ENV, SHADE), (0, 0, 0, TEX0)));
		rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
		rdpq_mode_end();
		rdpq_set_env_color(TINTED_GLOW_LIFT);
		model_modes[mode] = rspq_block_end();
	}
}

/* Settings: ANTI-ALIASING. The models' render modes are recorded again with
the new setting, each in its own blocks, which have the room for either
setting (n64_render_initialize): new blocks, made here at a menu's end,
would stay for good wherever the heap had room then -- in the maps' home's
tail, which a later, bigger map then could not grow the home back past
(record_rdp_output_park). The level's are dropped, recorded again when next
used (set_material) */
void n64_render_set_antialias(int on)
{
	on = on != 0;
	if (on == want_antialias)
		return;
	want_antialias = on;
	rspq_wait();
	record_model_modes(1);
	free_horizon_modes();
	for (int fog = 0; level.data && fog < 2; fog++)
	{
		for (int m = 0; level.material_blocks[fog] && m < level.header->material_count; m++)
		{
			if (level.material_blocks[fog][m])
				rspq_block_free(level.material_blocks[fog][m]);
			level.material_blocks[fog][m] = NULL;
		}
	}
}

/* A palette's load (LOAD_TLUT) then drawing, with no SYNC_LOAD between:
libdragon's own font code hung real consoles' RDPs that way (its commit
e2e2dc0, "workaround for crash related to missing sync"; its validator and
the emulators say nothing). Every palette load here is followed by one
(issues 6 and 7: "RDP crashed" on consoles at explosions and plasma fire,
whose scorch marks are paletted, n64_paint.c) */
static void upload_sprite(sprite_t *sprite, const rdpq_texparms_t *parms)
{
	tex_format_t format = sprite_get_format(sprite);

	rdpq_sprite_upload(TILE0, sprite, parms);
	if (format == FMT_CI4 || format == FMT_CI8)
		rdpq_sync_load();
}

/* a moving shield's texture (tools/n64/level.py moving_shield): the sprite's
rows are its picture, as high as it is wide, then the noise that slides over
it, as large, in I4. Both in TMEM (2 KB and 512 bytes of its 4), the noise
TILE1's, drawn at half its size, twice across the picture: so its grain is
nearer to that of Halo's two noises together, which is finer than one's */
#define SHIELD_NOISE_SHIFT (-1)
static void upload_shield(sprite_t *sprite)
{
	surface_t picture = sprite_get_pixels(sprite);
	surface_t noise;

	picture.height = picture.width;
	noise = surface_make_linear((uint8_t *)picture.buffer + picture.stride * picture.height, FMT_I4,
		picture.width, picture.height);
	rdpq_tex_upload(TILE0, &picture, &(rdpq_texparms_t){
		.s.repeats = REPEAT_INFINITE, .t.repeats = REPEAT_INFINITE,
	});
	rdpq_tex_upload(TILE1, &noise, &(rdpq_texparms_t){
		.tmem_addr = picture.stride * picture.height,
		.s = {.repeats = REPEAT_INFINITE, .scale_log = SHIELD_NOISE_SHIFT},
		.t = {.repeats = REPEAT_INFINITE, .scale_log = SHIELD_NOISE_SHIFT},
	});
}

/* a batch's texture (and the RSP's culling: Halo's two-sided shaders are
drawn without back-face culling), recorded */
static rspq_block_t *record_setup(sprite_t *sprite, int flags)
{
	int two_sided = (flags & MATERIAL_TWO_SIDED) != 0;

	rspq_block_begin();
	if (sprite && (flags & MATERIAL_SHIELD) && (flags & MATERIAL_SLIDE))
		upload_shield(sprite);
	else if (sprite)
	{
		upload_sprite(sprite, &(rdpq_texparms_t){
			.s.repeats = REPEAT_INFINITE, .t.repeats = REPEAT_INFINITE,
		});
	}
	t3d_state_set_drawflags(T3D_FLAG_SHADED | T3D_FLAG_DEPTH | (two_sided ? 0 : T3D_FLAG_CULL_BACK) |
		(sprite ? T3D_FLAG_TEXTURED : 0));
	return rspq_block_end();
}

/* A cartridge file read in big pieces at known places (a model, the level's
streamed chunks, its big tiles), without stdio's buffer. newlib gives a file
a 1 KB buffer at its first read; then a read of n bytes was n/1024 DMAs of
1 KB into the buffer, each copied on into the caller's memory, and a seek
out of the buffer a DMA of the 1 KB block around the new place. Unbuffered
(as libdragon's MPEG-1 player reads), a read is one DMA straight into the
caller's memory (DragonFS's dfs_read: through its 512-byte bounce buffer
only where the memory and the file's place differ in their 2-byte phase) and
a seek only sets the place: the same bytes, without the copying, the 1 KB
DMAs' set-ups, the bytes read for nothing and the buffer on the heap */
static FILE *open_direct(const char *path)
{
	FILE *file = fopen(path, "rb");

	if (file)
		setvbuf(file, NULL, _IONBF, 0);
	return file;
}

/* a model's data in memory (read from the cartridge, its textures read and
its batches recorded the first time), or 0 */
static unsigned long model_texture_allocation(int texture)
{
	if (!models.texture_allocation[texture])
	{
		char path[64];
		int size, allocation = 0;
		snprintf(path, sizeof(path), "rom:/tex/%.24s.sprite", models.textures[texture].name);
		FILE *file = fopen(path, "rb");
		if (file)
		{
			fseek(file, 0, SEEK_END); size = ftell(file); fseek(file, 0, SEEK_SET);
			/* Public API's size-only probe: no decompression or allocation. */
			asset_loadf_into(file, &size, NULL, &allocation);
			fclose(file);
		}
		models.texture_allocation[texture] = allocation > 0 ? (unsigned long)allocation + 64 : 4096;
	}
	return models.texture_allocation[texture];
}

static unsigned long model_allocation(struct model_record const *model, unsigned long margin)
{
	int count = model->far_first + model->far_count;
	unsigned long needed = model->vertex_bytes + model->index_bytes + count * 768 + margin;
	for (int b = 0; b < count; b++)
	{
		int texture = models.batches[model->first_batch + b].texture;
		if (texture < 0 || texture >= models.header->texture_count || models.sprites[texture]) continue;
		int previous;
		for (previous = 0; previous < b; previous++)
			if (models.batches[model->first_batch + previous].texture == texture) break;
		if (previous == b) needed += model_texture_allocation(texture);
	}
	return needed;
}

/* a first-person model drawn as one lately (on the PC Expansion cartridge
the weapon's only: the arms rank with decoration there, n64_render_game.c,
and render_object does not mark them). On the custom cartridge: a Custom Edition map (Foundry: its warehouse is machine
models, ~1.5 MB of them) filled the heap with world models drawn in the
frames in flight, and the view models, drawn last, found no room. There
they are kept once loaded, take room first (n64_render_frame_begin) and may
push out a world model from an earlier frame. On the PC Expansion cartridge
they are kept and may push out so too: on Infinity a world model's request
dropped the gun while the player was dead, and with the heap's margin the
gun found no room again for the next 1,500 frames */
#define FIRST_PERSON_FRAMES 60
static int first_person_model(int index)
{
#if defined(HALO_N64_CUSTOM_MAPS) || defined(HALO_N64_PC_EXPANSION)
	unsigned long drawn = models.loaded[index].first_person_drawn;

#ifdef HALO_N64_PC_EXPANSION
	/* (there with one or two players, as the tiers: with four, Death Island
	drew fewer ground weapons than v0.6.6 in a part of a test match) */
	if (renderer.players > 2)
		return 0;
#endif
	return drawn && drawn + FIRST_PERSON_FRAMES >= renderer.frame_index;
#else
	(void)index;
	return 0;
#endif
}

#ifdef HALO_N64_CUSTOM_MAPS
/* (the custom cartridge) the first-person model handed over next is the
arms (n64_render_game.c): render_object marks it so (loaded_model arms) */
static int view_model_arms;

void n64_render_view_model_arms(int on)
{
	view_model_arms = on;
}

/* HUD first (the HUD's tiers: its critical readouts before every
model). Where a critical HUD sprite wanted and missing
(n64_hud_view_model_room) finds too few bytes free but would find its own
bytes (not its reserve) with a loaded view model's back -- its load's heap
besides its textures (cost16) and its textures, shared ones included --
that view model gives way, the arms before the weapon, and the HUD asks for
the sprite again in its next view; the view model loads again only where
the heap has room for both (load_model). At most once in GIVE_WAY_FRAMES:
where the sprite finds no room all the same, the view model is not dropped
for it again and again */
static void view_models_give_way(void)
{
	unsigned long free, back;
	int chosen = -1;

	/* (the HUD's text face and scope before a view model) */
	if (renderer.frame_index < models.give_way_held || !n64_hud_view_model_room(~0UL) || n64_hud_give_back_spare())
		return;
	for (int i = 0; i < models.header->model_count; i++)
	{
		if (models.loaded[i].data && first_person_model(i) && (chosen < 0 || models.loaded[i].arms > models.loaded[chosen].arms))
			chosen = i;
	}
	if (chosen < 0)
		return;
	struct model_record *model = &models.models[chosen];

	free = n64_heap_free();
	back = 16UL * models.loaded[chosen].cost16;
	for (int b = 0; b < model->far_first + model->far_count; b++)
	{
		int texture = models.batches[model->first_batch + b].texture, previous;

		if (texture < 0 || texture >= models.header->texture_count)
			continue;
		for (previous = 0; previous < b; previous++)
			if (models.batches[model->first_batch + previous].texture == texture) break;
		if (previous == b) back += model_texture_allocation(texture);
	}
	if (n64_hud_view_model_room(free + back) <= n64_hud_view_model_room(free))
		return;
	drop_model(chosen);
	rspq_wait(); /* the dropped model's memory comes back once the RSP is done with it */
	models.give_way_held = renderer.frame_index + GIVE_WAY_FRAMES;
	n64_hud_view_models_gave_way();
}
#endif

#ifdef HALO_N64_PC_EXPANSION
/* the kept view model a weapon switch left: one the view drawing now drew
in first person before this frame but not in it (first_person_view), while
another view model of that view asks for room. The keep held it for
FIRST_PERSON_FRAMES more, and on Infinity the new gun was drawn as nothing
for those 60 frames at each switch; -1: none */
static int switched_view_model(int index)
{
	for (int i = 0; i < models.header->model_count; i++)
	{
		struct loaded_model *other = &models.loaded[i];

		if (i != index && other->data && first_person_model(i) && other->first_person_drawn < renderer.frame_index &&
			other->first_person_view == renderer.view_count - 1)
			return i;
	}
	return -1;
}
#endif

/* a model load given up at batch "failed": its data and the blocks recorded
so far freed, the textures its batches took given back (none of it was
drawn yet), and the model not tried again in this frame */
/* the model render_object asks for is a projectile's (n64_object.lowest) */
static int loading_lowest;
/* ... it stands past the game's range, before far hills: its model takes spare
room only */
static int loading_far;
/* projectile models refused, not asked again for LOWEST_HOLD_FRAMES (half
a second: for another object, view or frame the answer would most likely be
the same, and each try may walk the heap or read the model again); items
keep texture_refused, as a grenade on the ground still asks at its own tier.
A few: a frame's refused projectile models are a map's rockets, needles and
grenades */
#define LOWEST_HOLDS 8
#define LOWEST_HOLD_FRAMES 15
/* (the model's index + 1, 0 none; the frame it is held to, its low 16 bits:
held while that is 1 to LOWEST_HOLD_FRAMES frames ahead) */
static struct { short index; unsigned short until; } lowest_holds[LOWEST_HOLDS];

static void lowest_hold(int index)
{
	static int next;

	lowest_holds[next].index = (short)(index + 1);
	lowest_holds[next].until = (unsigned short)(renderer.frame_index + LOWEST_HOLD_FRAMES);
	next = (next + 1) % LOWEST_HOLDS;
}

static int lowest_held(int index)
{
	for (int i = 0; i < LOWEST_HOLDS; i++)
		if (lowest_holds[i].index == index + 1 &&
			(unsigned short)(lowest_holds[i].until - (unsigned short)renderer.frame_index - 1) < LOWEST_HOLD_FRAMES)
			return 1;
	return 0;
}

/* a model that found no room. For want of heap: the far hills go before
anything nearer does (n64_render_frame_begin), when it lasts. A view that jumps (a
new life) has the models of two places in the frames in flight. A body, a gun or an
item finds their room in the next frame (load_model, idle): is there none, the
hills go. (For it scenery's shortage in the last frame counts too.) Scenery, which
pushes nothing out, waits until those frames are done. A shot's model never takes
them (it is not asked for in every frame, model_not_tried): its dot shows it. One
past the game's range is not missed: without the hills it would not be drawn */
static void model_missing(int heap, int tier)
{
	if (loading_far)
		return;
	models.missing++;
	if (!heap)
		return;
	if (renderer.short_last + 1 < renderer.frame_index)
		renderer.short_first = renderer.frame_index;
	renderer.short_last = renderer.frame_index;
	if (renderer.frame_index - renderer.short_first > (tier <= N64_TIER_ITEM ? 0 : FRAMES_IN_FLIGHT + 1))
		renderer.horizon_unwanted = 1;
}

/* a model loaded for an object past the game's range, and drawn by none nearer
since: not that one, nor a gun drawn lately. -1: none */
static int far_only_model(int but)
{
	for (int i = 0; i < models.header->model_count; i++)
		if (models.loaded[i].data && models.loaded[i].far_bytes && i != but && !first_person_model(i))
			return i;
	return -1;
}

/* a model load that failed, not tried again at once: in this frame; for a
projectile, or an object past the game's range, longer, and for those alone */
static void model_not_tried(int index)
{
	if (loading_far)
		models.loaded[index].far_refused = renderer.frame_index + LOWEST_HOLD_FRAMES;
	else if (loading_lowest)
		lowest_hold(index);
	else
		models.loaded[index].texture_refused = renderer.frame_index + 1;
}

static void refuse_model_load(int index, int failed)
{
	struct model_record *model = &models.models[index];
	struct loaded_model *loaded = &models.loaded[index];

	/* (the data and recordings first: giving a texture back takes heap for
	the deferred call's record, as in drop_model) */
	for (int b = 0; b <= failed; b++)
	{
		if (loaded->setups[b])
			rspq_block_free(loaded->setups[b]);
		if (loaded->blocks[b])
			rspq_block_free(loaded->blocks[b]);
	}
	free(loaded->data);
	free(loaded->setups);
	free(loaded->blocks);
	loaded->data = NULL;
	loaded->setups = NULL;
	loaded->blocks = NULL;
	for (int b = 0; b < failed; b++)
		release_texture(models.batches[model->first_batch + b].texture);
	/* (a projectile's model held back for LOWEST_HOLD_FRAMES as a
	projectile's only: an item with the same model still asks at its own
	tier, load_model) */
	model_not_tried(index);
	models.loaded_bytes -= model->vertex_bytes + model->index_bytes;
	model_missing(1, loaded->tier);
	models.texture_refusals++;
}

/* whether the push-out may drop model i, loaded, for model index of the given
tier, in the given pass (push_out_choice: queued, drawn in this frame): a
model of a lower tier than the one asking and than the actors -- and, for
the local player's view models with OBSTACLE STAND-INS off, the obstacles,
which rank with the actors then (render_object: OFF puts the gun first) */
static int push_out_may(int i, int index, int tier, int queued)
{
	struct loaded_model *other = &models.loaded[i];

	return other->data && i != index && !first_person_model(i) &&
		(other->tier > (tier > N64_TIER_ACTOR ? tier : N64_TIER_ACTOR) ||
		(tier == N64_TIER_FIRST_PERSON && other->gun_first && other->tier == N64_TIER_ACTOR)) &&
		(other->last_drawn == renderer.frame_index) == queued && !(queued && standin_pending_lost);
}

/* the set of loaded model i in each half of the piece's push-out
(push_out_for_piece): 0 decoration, 1 obstacles, 2 items, 3 the obstacles
at the actors' rank with OBSTACLE STAND-INS off; -1: none */
static int piece_set_of(int i)
{
	struct loaded_model *loaded = &models.loaded[i];

	if (loaded->gun_first && loaded->tier == N64_TIER_ACTOR)
		return 3;
	return loaded->tier >= N64_TIER_ITEM && loaded->tier <= N64_TIER_DECORATION ?
		N64_TIER_DECORATION - loaded->tier : -1;
}

/* whether model index (-1: none) has a batch with the given texture */
static int model_uses_texture(int index, int texture)
{
	struct model_record *model = index >= 0 ? &models.models[index] : NULL;

	for (int b = 0; model && b < model->far_first + model->far_count; b++)
	{
		if (models.batches[model->first_batch + b].texture == texture)
			return 1;
	}
	return 0;
}

/* whether the tiers' push-out could make the room for a model of the given
tier at all: the free total, what each model it may push out took at its
load besides its textures (cost16), and each texture all of whose users are
such models, once -- not one that the model asking uses, which it would read
again -- cover what the model needs. Where they do not, pushing out models
only drops them for nothing. (Each such model's batches are taken off its
textures' users while they are counted, so that a texture is counted where
its count comes to 0, and given back after) */
static int push_out_can(int index, int tier, unsigned long needed)
{
	unsigned long room = n64_heap_free();
	int last = -1;

	for (int i = 0; i < models.header->model_count && room < needed; i++)
	{
		struct model_record *model = &models.models[i];

		if (!push_out_may(i, index, tier, 0) && !push_out_may(i, index, tier, 1))
			continue;
		room += 16UL * models.loaded[i].cost16;
		for (int b = 0; b < model->far_first + model->far_count; b++)
		{
			int texture = models.batches[model->first_batch + b].texture;

			if (texture >= 0 && texture < models.header->texture_count && models.sprites[texture] &&
				!--models.texture_users[texture] && !model_uses_texture(index, texture))
				room += model_texture_allocation(texture);
		}
		last = i;
	}
	for (int i = 0; i <= last; i++)
	{
		struct model_record *model = &models.models[i];

		if (!push_out_may(i, index, tier, 0) && !push_out_may(i, index, tier, 1))
			continue;
		for (int b = 0; b < model->far_first + model->far_count; b++)
		{
			int texture = models.batches[model->first_batch + b].texture;

			if (texture >= 0 && texture < models.header->texture_count && models.sprites[texture])
				models.texture_users[texture]++;
		}
	}
	return room >= needed;
}

/* whether the push-out drops model i before model oldest (-1: none yet) */
static int push_out_before(int i, int oldest)
{
	return oldest < 0 || models.loaded[i].tier > models.loaded[oldest].tier ||
		(models.loaded[i].tier == models.loaded[oldest].tier && models.loaded[i].last_drawn < models.loaded[oldest].last_drawn);
}

/* the model the tiers' push-out drops for a model of the given tier (one of
the first three): of the tiers below it and below the actors (and the
obstacles at the actors' rank for a view model with OBSTACLE STAND-INS off,
push_out_may: so after the items), the lowest tier first, the one drawn
longest ago first, the models not drawn in this frame before those drawn in
it -- and those only while standin_pending
holds every obstacle of the view; -1: none */
static int push_out_choice(int index, int tier)
{
	int oldest = -1;

	for (int queued = 0; queued < 2 && oldest < 0; queued++)
	{
		for (int i = 0; i < models.header->model_count; i++)
		{
			if (push_out_may(i, index, tier, queued) && push_out_before(i, oldest))
				oldest = i;
		}
	}
	return oldest;
}

/* (frames for which the first-person arms, once pushed out, are not loaded
again: they rank last, and loaded again at once they were pushed out again,
in test runs up to 11 times in 300 frames with two players on Death Island,
a visible flicker of the hands) */
#define ARMS_HOLD_FRAMES 300

/* a model the tiers' push-out drops */
static void push_out_drop(int index)
{
	models.pushed_out++;
	if (models.loaded[index].arms)
	{
		static unsigned long before;
		unsigned long since = renderer.frame_index - before;

		/* (over far hills, whose room is more than theirs: asked for again once
		the frames in flight are done, for it may have been a view that jumped
		(model_missing). Do they find no room then, or are they pushed out again
		soon, the hills go for them. Soon: a real shortage does it within some 30
		frames (ARMS_HOLD_FRAMES), two new lives are mostly further apart) */
		models.loaded[index].texture_refused = renderer.frame_index + (horizon_bytes() ? FRAMES_IN_FLIGHT + 2 : ARMS_HOLD_FRAMES);
		if (before && since > FRAMES_IN_FLIGHT + 2 && since < ARMS_HOLD_FRAMES / 3)
			renderer.horizon_unwanted = 1;
		if (!before || since > FRAMES_IN_FLIGHT + 2)
			before = renderer.frame_index;
	}
	drop_model(index);
}

/* The free total is not one piece (load_model): the models the push-out may
drop whose data lies in the stretch of free room and droppable models' data
that holds a piece for the model's data with the fewest of them in it
(n64_heap_window: one stretch, in one run), all dropped -- at most
PIECE_DROPS; none where more would be needed or there is no such run, as
dropping any would be for nothing. The models it may drop are tried in sets
that grow in the room push-out's order (push_out_choice): of the models not
drawn in this frame, decoration, then obstacles too, then items too, then
the obstacles at the actors' rank with OBSTACLE STAND-INS off too (of
those, the ones push_out_may lets the model drop: the last set only for the
local player's view models), then the models drawn in this frame too, in
the same order. The first set with such a stretch is the one dropped from:
a model drawn in this frame, or of a higher tier, is dropped only where
the models before it in that order hold no such stretch. Returns how many
were dropped. memalign(16, size) asks malloc for request2size(size) + 32
bytes (newlib's mallocr.c: the padded size, the alignment and MINSIZE),
which takes a chunk of request2size(size) + 40: size + 11 rounded down to
a multiple of 8, >= 16 */
#define PIECE_CANDIDATES 128
#define PIECE_DROPS 3
/* (the sets: 0-3 the models not drawn in this frame, 4-7 those drawn in it;
in each, decoration, then obstacles, then items, then the obstacles at the
actors' rank with OBSTACLE STAND-INS off: piece_set_of) */
#define PIECE_SETS 8
/* (frames in which a model pushes out nothing more, for the room or for a
piece, after its push-out or its piece's drops found no room, or its
piece's search found no stretch it may drop (nothing pushed out then). It
still loads as soon as the heap has the room, as it still tries each frame.
In test runs on Death Island and Ice Fields the piece's tries failed in 15
streaks, one try a frame, of up to 82 frames, and 11 of those models loaded
17 to 740 frames after the streak began: this cuts a long streak's tries,
each a walk of the heap, to one in 30 frames) */
#define PUSH_HOLD_FRAMES 30
static int push_out_for_piece(int index, int tier, unsigned long size)
{
	void *blocks[PIECE_CANDIDATES], *in_set[PIECE_CANDIDATES];
	short owners[PIECE_CANDIDATES];
	unsigned char sets[PIECE_CANDIDATES], from[PIECE_CANDIDATES], chosen[PIECE_CANDIDATES];
	unsigned long padded = (size + 11) & ~7UL;
	int count = 0, drops = -1, n = 0;

	for (int set = 0; set < PIECE_SETS; set++)
	{
		for (int i = 0; i < models.header->model_count && count < PIECE_CANDIDATES; i++)
		{
			if (piece_set_of(i) != set % 4 || !push_out_may(i, index, tier, set >= 4))
				continue;
			/* (in the order of their addresses) */
			int k = count++;

			for (; k > 0 && (char *)blocks[k - 1] > (char *)models.loaded[i].data; k--)
			{
				blocks[k] = blocks[k - 1];
				owners[k] = owners[k - 1];
				sets[k] = sets[k - 1];
			}
			blocks[k] = models.loaded[i].data;
			owners[k] = (short)i;
			sets[k] = (unsigned char)set;
		}
	}
	/* (the first set whose stretch takes at most PIECE_DROPS: a set with no
	model of its own answers as the one before it, and 0, a free piece there
	already, answers so for every set) */
	for (int set = 0; set < PIECE_SETS && (drops < 1 || drops > PIECE_DROPS); set++)
	{
		int added = 0;

		n = 0;
		for (int k = 0; k < count; k++)
		{
			if (sets[k] <= set)
			{
				added |= sets[k] == set;
				in_set[n] = blocks[k];
				from[n++] = (unsigned char)k;
			}
		}
		if (added)
			drops = n64_heap_window(in_set, n, (padded > 16 ? padded : 16) + 40, chosen);
		if (!drops)
			break;
	}
	if (drops < 1 || drops > PIECE_DROPS)
		return 0;
	for (int k = 0; k < n; k++)
	{
		if (chosen[k])
			push_out_drop(owners[from[k]]);
	}
	rspq_wait(); /* the dropped models' memory comes back once the RSP is done with them */
	return drops;
}

/* room for a HUD image (n64_hud.c: one that found none in a view's HUD,
asked for before the view's next recording begins -- not inside one: a
model's release is a deferred call, which a recording cannot hold). On the
PC Expansion cartridge with one or two players the tiers' push-out drops
item, obstacle and decoration models for it -- never a view model or an
actor -- the lowest tier first, the one drawn longest ago first, until the
heap has a piece of image bytes and, besides it, pieces pieces of piece
bytes (the recording's room); none where all of them could not make the
room (push_out_can). The view's draws were flushed before its HUD, so none
of this frame's is lost: an obstacle pushed out is drawn as its stand-in
from the next frame. 1: room; 0: none, nothing pushed out; -1: none,
though models were pushed out (the free total is not those pieces) */
int n64_render_push_out_for_hud(unsigned long image, int pieces, unsigned long piece)
{
	/* (the projectiles' module given back first, n64_particles.c, then the
	teammates' markers' sprite, n64_hud.c) */
	if (n64_heap_has_pieces(image, pieces, piece) ||
		(n64_projectiles_give_back() && n64_heap_has_pieces(image, pieces, piece)) ||
		(n64_hud_give_back_markers(pieces && piece > image ? piece : image) && n64_heap_has_pieces(image, pieces, piece)))
		return 1;
	/* (then the models that only objects past the game's range have) */
	for (int far; models.header && models.loaded && (far = far_only_model(-1)) >= 0;)
	{
		drop_model(far);
		rspq_wait();
		if (n64_heap_has_pieces(image, pieces, piece))
			return 1;
	}
	renderer.horizon_unwanted = 1;
#ifdef HALO_N64_PC_EXPANSION
	int pushed = 0;

	if (!models.header || !models.loaded || renderer.players > 2 ||
		!push_out_can(-1, N64_TIER_ACTOR, image + (unsigned long)pieces * piece))
		return 0;
	while (!n64_heap_has_pieces(image, pieces, piece))
	{
		int other = push_out_choice(-1, N64_TIER_ACTOR);

		if (other < 0)
			return pushed ? -1 : 0;
		pushed++;
		push_out_drop(other);
		rspq_wait(); /* the dropped model's memory comes back once the RSP is done with it */
	}
	return 1;
#else
	return 0;
#endif
}

/* the last projectile's model refused (n64_render_lowest_refused) */
static int lowest_refused;

int n64_render_lowest_refused(void)
{
	int refused = lowest_refused;

	lowest_refused = 0;
	return refused;
}
/* the heap a projectile's model leaves free past the models' own margin */
#define PROJECTILE_MODEL_MARGIN (32 * 1024)
/* ... and one of an object past the game's range */
#define FAR_MODEL_MARGIN (64 * 1024)

/* a model's nodes' boxes */
static struct node_box *boxes_of(int index)
{
	struct node_box *boxes = models.boxes;

	for (int i = 0; i < index; i++)
		boxes += models.models[i].node_count;
	return boxes;
}

/* finds what a model just loaded reaches, all of its permutations and its far
version, node by node. Kept when the model is dropped. Not a far tree's cards
(far_cards), some of them larger: a tree is hidden as its near version is, whose
box the sight table's pieces hold */
static void model_boxes(int index)
{
	const struct model_record *model = &models.models[index];
	struct loaded_model *loaded = &models.loaded[index];
	struct node_box *boxes;

	if (!models.boxes)
	{
		int nodes = 0;

		for (int i = 0; i < models.header->model_count; i++)
			nodes += models.models[i].node_count;
		if (!(models.boxes = malloc(nodes * sizeof(struct node_box))))
			return;
	}
	boxes = boxes_of(index);
	for (int n = 0; n < model->node_count; n++)
		boxes[n] = (struct node_box){{INT16_MAX, INT16_MAX, INT16_MAX}, {INT16_MIN, INT16_MIN, INT16_MIN}};
	for (int b = 0; b < model->far_first + (model->far_cards ? 0 : model->far_count); b++)
	{
		const struct model_batch *batch = &models.batches[model->first_batch + b];

		for (int g = 0; g < batch->segment_count; g++)
		{
			const struct model_segment *segment = &models.segments[batch->first_segment + g];
			const T3DVertPacked *pair = (const T3DVertPacked *)loaded->data + segment->vertex_pair_offset;

			if (segment->node >= model->node_count)
				return;
			for (int v = 0; v < segment->count; v++)
			{
				const int16_t *place = v & 1 ? pair[v / 2].posB : pair[v / 2].posA;

				for (int k = 0; k < 3; k++)
				{
					if (place[k] < boxes[segment->node].low[k])
						boxes[segment->node].low[k] = place[k];
					if (place[k] > boxes[segment->node].high[k])
						boxes[segment->node].high[k] = place[k];
				}
			}
		}
	}
	loaded->boxed = 1;
}

/* room for a model's texture that found no piece: the projectiles' module
given back first, n64_particles.c (for an object past the game's range only
the HUD's text face and scope), then the teammates' markers' sprite,
n64_hud.c. Not that for a projectile's model's texture: such a model takes
spare room only; nor for a texture never loaded, whose bytes are not
known, nor one larger than the sprite: a texture loaded before, its bytes
kept, that the sprite's could hold. 1 if something was given back */
static __attribute__((cold, noinline)) int texture_give_way(int texture, int tries)
{
	if (tries == 0 && (loading_far ? n64_hud_give_back_spare() : n64_projectiles_give_back()))
		return 1;
	return !loading_lowest && !loading_far && models.texture_size[texture] &&
		n64_hud_give_back_markers(models.texture_size[texture]);
}

/* heap for a model of that size: the projectiles' module given back first,
n64_particles.c, then the teammates' markers' sprite, n64_hud.c. Nothing gives
way to a projectile's model or to one past the game's range but the HUD's
text face and scope, which rank below every model, and the displays on the
weapons. Those go first and alone (n64_weapon_details_stub.c), the
live score alone before them: the model is tried again before anything else
goes */
static __attribute__((cold, noinline)) int model_give_way(unsigned long size)
{
	if (n64_hud_give_back_score() || n64_weapon_details_give_back())
		return 1;
	if (loading_lowest || loading_far)
		return n64_hud_give_back_spare();
	return n64_projectiles_give_back() || n64_hud_give_back_markers(size);
}

static int load_model(int index, int tier, int gun_first)
{
	struct model_record *model = &models.models[index];
	struct loaded_model *loaded = &models.loaded[index];
	unsigned long size = model->vertex_bytes + model->index_bytes;
	int priority = first_person_model(index);
	/* (on the PC Expansion cartridge with one or two players a model may
	push out the models of the tiers below it -- the local player's own
	view models and the actors push out decoration, obstacles and items,
	an item pushes out decoration and obstacles; with OBSTACLE STAND-INS
	off the view models also the obstacles, after the items -- so that
	where the heap is short they are what gives way; none while its push-outs are held,
	PUSH_HOLD_FRAMES: after a push-out that found no room, or a piece's
	search that found no stretch to drop) */
#ifdef HALO_N64_PC_EXPANSION
	int tiers = renderer.players <= 2 && renderer.frame_index >= loaded->push_held && !loading_far;
#else
	int tiers = 0;
#endif
	unsigned long margin = loading_far ? MODEL_HEAP_MARGIN + FAR_MODEL_MARGIN :
		horizon_bytes() ? HILLS_MODEL_HEAP_MARGIN : MODEL_HEAP_MARGIN;
	FILE *file;
	int pushing = 0;

#ifdef HALO_N64_PC_EXPANSION
	/* (the local player's view model, kept: VIEW_MODEL_HEAP_MARGIN) */
	if (priority && tier == N64_TIER_FIRST_PERSON && margin > VIEW_MODEL_HEAP_MARGIN)
		margin = VIEW_MODEL_HEAP_MARGIN;
#endif
	loaded->last_drawn = renderer.frame_index;
	/* (its tier: the highest a view drew it at in the frames in flight;
	at the actors' rank a draw the gun may not push out, an actor's, above
	one it may, gun_first) */
	if (!loaded->tier_drawn || tier * 2 + !!gun_first <= loaded->tier * 2 + loaded->gun_first ||
		loaded->tier_drawn + FRAMES_IN_FLIGHT < renderer.frame_index)
	{
		loaded->tier = (unsigned char)tier;
		loaded->gun_first = (unsigned char)!!gun_first;
		loaded->tier_drawn = renderer.frame_index;
	}
	if (loaded->data)
		return 1;
	/* (a model refused in this frame -- a texture or its push-out found no
	room -- is not tried again until the next, the arms once pushed out not
	for ARMS_HOLD_FRAMES: each try reads the model and its textures again) */
	if (renderer.frame_index < loaded->texture_refused || (loading_lowest && lowest_held(index)) ||
		(loading_far && renderer.frame_index < loaded->far_refused))
	{
		model_missing(0, tier);
		return 0;
	}
#ifdef HALO_N64_CUSTOM_MAPS
	/* (the local player's view models, kept, on a map whose HUD is packed
	-- where the HUD's critical pass loads its critical sprites first: the
	weapon CUSTOM_VIEW_MODEL_HEAP_MARGIN, the arms the whole margin; both
	besides the room of the HUD's critical sprites wanted and missing that
	the heap has now, which they leave them -- HUD first,
	view_models_give_way -- and none before the map's first critical pass,
	for at most FIRST_PASS_FRAMES. Elsewhere the whole margin, as before) */
	if (priority && tier == N64_TIER_FIRST_PERSON && n64_hud_packed())
	{
		if (n64_hud_view_models_wait())
		{
			if (!models.first_pass_wait)
				models.first_pass_wait = renderer.frame_index;
			if (renderer.frame_index < models.first_pass_wait + FIRST_PASS_FRAMES)
			{
				models.missing++;
				return 0;
			}
		}
		/* (the projectiles' module and the teammates' markers' sprite given
		back first where a critical sprite is wanted and missing: the margin
		then counts the heap the HUD's sprites would have once it is) */
		if (n64_hud_view_model_room(~0UL))
		{
			n64_projectiles_give_back();
			n64_hud_give_back_markers(n64_hud_view_model_room(~0UL));
		}
		margin = (loaded->arms ? MODEL_HEAP_MARGIN : CUSTOM_VIEW_MODEL_HEAP_MARGIN) +
			n64_hud_view_model_room(n64_heap_free());
	}
#endif
	/* (over far hills, which would have to go: for the first three tiers also a
	model of the frames in flight that neither this frame nor the last drew, of
	the place that the view jumped from. For a full cache too, whose models come out
	of the same heap) */
	int idle = tier <= N64_TIER_ITEM && horizon_bytes() ? 1 : FRAMES_IN_FLIGHT;

	/* room: drop the models drawn longest ago, none drawn in the frames
	still in flight but for `idle` (their textures go with the last model using
	them; for a kept view model, see below), past the cache's size or while the heap
	is short: the model, its recordings (~1 KB a batch), its textures (~2 KB
	each) and a margin, and the model's data in one piece. Where every model left was drawn in the
	frames in flight and the total is short, a model of the first three
	tiers pushes out a model of a lower tier all the same -- the lowest tier
	first (decoration, then obstacles, whose stand-ins still show them, then
	items), the one drawn longest ago first, one not drawn in this frame
	before one drawn in it -- and never one of the first two tiers (but for
	a view model with OBSTACLE STAND-INS off, the obstacles, which rank
	with the actors then, after the items: render_object).
	Decoration and obstacles pushed out push nothing out and keep the full
	margin, so they come back only once the heap has room for them; an item
	pushed out comes back where it can push out an obstacle's or
	decoration's model, which cannot push it out in turn. Where only the
	piece is short, such a model goes on to the piece's push-out below
	(push_out_for_piece), which drops only the models in the one stretch that
	would make it */
	for (;;)
	{
		/* Count each shared texture once, using its actual asset buffer size.
		Painted-panel subdivisions reuse textures across many batches. */
		int in_budget = models.loaded_bytes + models.texture_bytes + size - (loading_far ? 0 : models.far_bytes) <=
			MODEL_CACHE_BYTES + (loading_lowest && !loading_far ? PROJECTILE_CACHE_BYTES : 0);

		/* (a projectile's model past its byte budget, or one of an object past
		the game's range: refused before the heap walks below, as it would be
		after them) */
		if ((loading_lowest || loading_far) && !in_budget)
		{
			model_not_tried(index);
			model_missing(0, tier);
			return 0;
		}
		unsigned long needed = model_allocation(model, margin + (loading_lowest ? PROJECTILE_MODEL_MARGIN : 0) +
			n64_hud_recordings_room());
		/* (the total alone passed on a heap cut up by models loaded and
		dropped: memalign then found no piece the model's size, nothing was
		dropped for it, and the model was drawn as nothing frame after
		frame -- the PC cartridge's rocket launcher, 38-43 KB. The piece
		memalign(16, size) needs: newlib's dlmalloc asks malloc for
		request2size(size) + 16 + MINSIZE (16) bytes, a chunk of
		(size + 51) & ~7 -- what malloc(size + 40) takes too) */
		int short_of_room = n64_heap_free() < needed;
		int short_of_heap = short_of_room || !n64_heap_has(size + 40);

		if (in_budget && !short_of_heap)
			break;
		if (short_of_heap && model_give_way(short_of_room ? needed - n64_heap_free() : size + 40))
			continue;
		/* (a projectile's model: only into room that no other model, no
		margin and PROJECTILE_MODEL_MARGIN besides use, and only while its
		byte budget has room -- it drops no model, and nothing
		gives way to it: the gun's, the HUD's and the obstacles' room first.
		Held back for LOWEST_HOLD_FRAMES as a projectile's only (lowest_hold,
		not texture_refused): an item or a carried weapon with the same
		model, a grenade on the ground, still loads at its own tier. The same
		for an object past the game's range: model_not_tried) */
		if (loading_lowest || loading_far)
		{
			model_not_tried(index);
			model_missing(1, tier);
			return 0;
		}
		int oldest = -1, in_flight = -1;

#ifdef HALO_N64_PC_EXPANSION
		/* (a weapon switch: the view's previous view model gives way to the
		new one at once, before any other model, switched_view_model) */
		if (priority && tier == N64_TIER_FIRST_PERSON && (oldest = switched_view_model(index)) >= 0)
		{
			drop_model(oldest);
			if (short_of_heap)
				rspq_wait(); /* the dropped model's memory comes back once the RSP is done with it */
			continue;
		}
#endif

		for (int i = 0; i < models.header->model_count; i++)
		{
			if (!models.loaded[i].data || i == index || first_person_model(i))
				continue;
			if (models.loaded[i].last_drawn + idle < renderer.frame_index)
			{
				if (oldest < 0 || models.loaded[i].last_drawn < models.loaded[oldest].last_drawn)
					oldest = i;
			}
			/* (a kept view model's load: also a model drawn in the frames in
			flight but not in this one. On the PC Expansion cartridge only one
			the tiers' push-out may drop for it (push_out_may: items,
			obstacles with a stand-in, decoration, and with OBSTACLE
			STAND-INS off the obstacles), in the push-out's order;
			on the custom cartridge the one drawn longest ago, as before) */
			else if (priority && models.loaded[i].last_drawn < renderer.frame_index)
			{
#ifdef HALO_N64_PC_EXPANSION
				if (push_out_may(i, index, tier, 0) && push_out_before(i, in_flight))
#else
				if (in_flight < 0 || models.loaded[i].last_drawn < models.loaded[in_flight].last_drawn)
#endif
					in_flight = i;
			}
		}
		/* (then one that only objects past the game's range have: it took
		spare heap, and goes before the far hills do, or anything near) */
		if (short_of_heap && oldest < 0)
			oldest = far_only_model(index);
#ifdef HALO_N64_PC_EXPANSION
		/* (a model drawn in the frames in flight is taken for a kept view
		model as the tiers' push-out would take it: only where the total is
		short and all the models the push-out may drop for it make the room
		(push_out_can); then the load is pushing, and if it is still short
		after them its push-outs are held (PUSH_HOLD_FRAMES). Where only the
		piece is short, the piece's push-out below drops the one stretch) */
		if (in_flight >= 0 && oldest < 0 && !(tiers && short_of_room && push_out_can(index, tier, needed)))
			in_flight = -1;
		/* (and dropped as the tiers' push-out drops a model: counted with
		the push-outs, and the arms not loaded again for ARMS_HOLD_FRAMES) */
		int from_flight = oldest < 0 && in_flight >= 0;

		if (from_flight)
			pushing = 1;
#endif
		if (oldest < 0)
			oldest = in_flight;
		if (oldest < 0 && short_of_room && tiers && tier <= N64_TIER_ITEM)
		{
			/* (none pushed out where all of them could not make the room) */
			if (!pushing && !push_out_can(index, tier, needed))
			{
				/* (not asked again in this frame, for another object or
				view with this model: the answer would be the same) */
				loaded->texture_refused = renderer.frame_index + 1;
				model_missing(1, tier);
				return 0;
			}
			/* (the far hills stay: a view that jumps, to a start place, has
			for a frame the models of two places. Where the model pushed
			out finds no room as it is drawn next, and that lasts, they
			go: model_missing) */
			pushing = 1;
			oldest = push_out_choice(index, tier);
			if (oldest >= 0)
			{
				push_out_drop(oldest);
				if (short_of_heap)
					rspq_wait(); /* the dropped model's memory comes back once the RSP is done with it */
				continue;
			}
		}
		if (oldest < 0)
		{
			/* (only the piece short, with the tiers: the piece's push-out
			below) */
			if (short_of_heap && (short_of_room || !tiers || tier > N64_TIER_ITEM))
			{
				/* (a push-out that dropped what it could and still found
				the room short: the model not tried again in this frame, and
				its push-outs held) */
				if (pushing)
				{
					loaded->texture_refused = renderer.frame_index + 1;
					loaded->push_held = renderer.frame_index + PUSH_HOLD_FRAMES;
				}
				model_missing(1, tier);
				return 0;
			}
			break;
		}
#ifdef HALO_N64_PC_EXPANSION
		if (from_flight)
			push_out_drop(oldest);
		else
#endif
		drop_model(oldest);
		if (short_of_heap)
			rspq_wait(); /* the dropped model's memory comes back once the RSP is done with it */
	}
	/* (the free total is not one piece: where the model's data finds none
	its size, a model of the first three tiers pushes out the models whose
	data lies in the one stretch of the heap that would hold it with the
	fewest of them, at most PIECE_DROPS (push_out_for_piece), and tries once
	more; none where there is no such stretch. Where it still finds none,
	the model is not tried again in this frame, and pushes out nothing for
	PUSH_HOLD_FRAMES) */
	unsigned long heap_before;

	for (int tries = 0;; tries++)
	{
		heap_before = n64_heap_free();
		loaded->data = memalign(16, size);
		loaded->setups = calloc(model->far_first + model->far_count, sizeof(rspq_block_t *));
		loaded->blocks = calloc(model->far_first + model->far_count, sizeof(rspq_block_t *));
		if ((loaded->data && loaded->setups && loaded->blocks) || !tiers || tier > N64_TIER_ITEM)
			break;
		free(loaded->data);
		free(loaded->setups);
		free(loaded->blocks);
		loaded->data = NULL;
		loaded->setups = NULL;
		loaded->blocks = NULL;
		if (tries || !push_out_for_piece(index, tier, size))
		{
			loaded->push_held = renderer.frame_index + PUSH_HOLD_FRAMES;
			break;
		}
	}
	char path[48];

	snprintf(path, sizeof(path), "rom:/mdl/%.16s.bin", model->data_name);
	file = loaded->data && loaded->setups && loaded->blocks ? open_direct(path) : NULL;
	if (!file || fread(loaded->data, 1, size, file) != size)
	{
		if (file)
			fclose(file);
		free(loaded->data);
		free(loaded->setups);
		free(loaded->blocks);
		loaded->data = NULL;
		loaded->setups = NULL;
		loaded->blocks = NULL;
		/* (not tried again in this frame: the next try would find what this
		one did -- a projectile's model not for LOWEST_HOLD_FRAMES, and an
		item with the same model may still ask for it at its own tier) */
		model_not_tried(index);
		model_missing(1, tier);
		return 0;
	}
	fclose(file);
	data_cache_hit_writeback_invalidate(loaded->data, size);
	unsigned long bytes_before = models.loaded_bytes + models.texture_bytes;
	models.loaded_bytes += size;
	models.reads++;
	unsigned long textures_read = 0;
	for (int b = 0; b < model->far_first + model->far_count; b++)
	{
		struct model_batch *batch = &models.batches[model->first_batch + b];
		/* (the heap a texture read here takes: not the model's own, cost16) */
		int fresh = batch->texture >= 0 && batch->texture < models.header->texture_count && !models.sprites[batch->texture];
		unsigned long before_texture = fresh ? n64_heap_free() : 0;
		sprite_t *sprite = NULL;
		int run = models.runs ? models.runs[model->first_batch + b] : RUN_HEAD | 1;

		/* (where it finds no piece, once more after each thing given back for
		it, texture_give_way: a call of acquire_texture each; the heap they
		gave back is not the model's, cost16) */
		for (int tries = 0; tries < 3; tries++)
		{
			unsigned long before_back;

			if ((sprite = acquire_texture(batch->texture)) || !fresh || tries == 2)
				break;
			before_back = n64_heap_free();
			if (!texture_give_way(batch->texture, tries))
				break;
			before_back = n64_heap_free() - before_back;
			heap_before += before_back;
			before_texture += before_back;
		}

		if (fresh && sprite && before_texture > n64_heap_free())
			textures_read += before_texture - n64_heap_free();

		/* (a texture the heap had no piece for: the model refused, as one
		that found no room -- asset_load would have stopped the game) */
		if (!sprite && batch->texture >= 0 && batch->texture < models.header->texture_count)
		{
			refuse_model_load(index, b);
			return 0;
		}

		/* (a run's batches all in its first's block: the rest have none,
		mark_batch_runs) */
		if (!(run & RUN_HEAD))
			continue;
		record_model_modes(0);
		if (!debug_untextured && tinted_glow(sprite, batch->flags))
			record_tinted_glow_modes();
		loaded->setups[b] = record_setup(debug_untextured ? NULL : sprite, batch->flags);
		rspq_block_begin();
		/* Each segment's vertices are loaded under its node's matrix times
		the camera's. flush_draws moves tiny3d's matrix stack up one past the
		camera's for all its blocks, and a block sets each node there, the
		camera's multiplied in (t3d_matrix_set, as tiny3d's own model drawing
		does): the same matrices as a push and a pop around each segment,
		without the pop -- a matrix read back, normalised and multiplied by
		the projection on the RSP, ~170 of them a view for the first-person
		arms alone. A node already in force (the segment before it in the
		block was its) is not set again: the RSP's matrices are what they
		were (none at the block's start: whatever the block before left) */
		int node = -1;

		for (int k = 0; k < (run & RUN_LENGTH) && b + k < model->far_first + model->far_count; k++)
		{
			struct model_batch *part = batch + k;
			uint8_t *index = loaded->data + model->vertex_bytes + part->index_offset;

			for (int g = 0; g < part->segment_count; g++)
			{
				struct model_segment *segment = &models.segments[part->first_segment + g];

				if (segment->node != node)
				{
					t3d_matrix_set(t3d_segment_address(SEGMENT_NODE_MATRICES, (void *)(segment->node * sizeof(T3DMat4FP))), true);
					node = segment->node;
				}
				t3d_vert_load((T3DVertPacked *)loaded->data + segment->vertex_pair_offset, segment->slot, segment->count);
			}
			for (int t = 0; t < part->triangle_count; t++, index += 3)
				t3d_tri_draw(index[0], index[1], index[2]);
			t3d_tri_sync();
		}
		loaded->blocks[b] = rspq_block_end();
	}
	loaded->far_bytes = loading_far ? models.loaded_bytes + models.texture_bytes - bytes_before : 0;
	models.far_bytes += loaded->far_bytes;
	{
		unsigned long used = heap_before > n64_heap_free() + textures_read ? heap_before - n64_heap_free() - textures_read : 0;

		loaded->cost16 = (uint16_t)((used + 15) / 16 < 0xFFFF ? (used + 15) / 16 : 0xFFFF);
	}
	if (level.objects && !loaded->boxed)
		model_boxes(index);
	return 1;
}

/* The converter splits a part of a model into several batches where it
outgrows the vertex cache (tools/n64/models.py): the same texture and
flags one after another. Each was queued, sorted, set up and called on
its own; a run of them is recorded as one block (the same commands one
after the other) and drawn as one. Runs end where a geometry (a region's
permutation) or a model's far version starts or ends, so that a range of
batches is always whole runs: from a range's first batch, each run's
length leads to the next run's first. */
static void mark_batch_runs(void)
{
	int count = models.header->batch_count;
	uint8_t *edge = calloc(count + 1, 1);

	free(models.runs);
	models.runs = malloc(count ? count : 1);
	if (!edge || !models.runs)
	{
		/* (no runs: each batch its own) */
		for (int b = 0; models.runs && b < count; b++)
			models.runs[b] = RUN_HEAD | 1;
		free(edge);
		return;
	}
	for (int g = 0; g < models.header->geometry_count; g++)
	{
		struct geometry_record *geometry = &models.geometries[g];

		if (geometry->first_batch < count)
			edge[geometry->first_batch] = 1;
		if (geometry->first_batch + geometry->batch_count <= count)
			edge[geometry->first_batch + geometry->batch_count] = 1;
	}
	for (int m = 0; m < models.header->model_count; m++)
	{
		struct model_record *model = &models.models[m];
		int marks[3] = {model->first_batch, model->first_batch + model->far_first,
			model->first_batch + model->far_first + model->far_count};

		for (int i = 0; i < 3; i++)
		{
			if (marks[i] <= count)
				edge[marks[i]] = 1;
		}
	}
	/* the length from each batch to its run's end, from the last back */
	for (int b = count - 1; b >= 0; b--)
	{
		struct model_batch *batch = &models.batches[b], *next = batch + 1;
		int length = 1;

		if (b + 1 < count && !edge[b + 1] && next->texture == batch->texture && next->flags == batch->flags &&
			(models.runs[b + 1] & RUN_LENGTH) < RUN_LENGTH)
		{
			length = (models.runs[b + 1] & RUN_LENGTH) + 1;
		}
		models.runs[b] = (uint8_t)length;
	}
	/* a run's first: a range's first, or where the length didn't go on */
	for (int b = 0; b < count; b++)
	{
		if (b == 0 || edge[b] || (models.runs[b - 1] & RUN_LENGTH) != (models.runs[b] & RUN_LENGTH) + 1)
			models.runs[b] |= RUN_HEAD;
	}
	free(edge);
}

static __attribute__((cold)) void load_models(const char *map_name)
{
	struct models_header header;
	FILE *file;

	if (models.data)
	{
		rspq_wait();
		for (int i = 0; models.loaded && i < models.header->model_count; i++)
			drop_model(i);
		rspq_wait();
		free_tinted_glow_modes();
		free(models.sprites);
		free(models.texture_users);
		free(models.texture_size);
		free(models.texture_allocation);
		free(models.loaded);
		free(models.by_tag);
		t3d_viewport_destroy(&long_viewport);
		free(models.runs);
		free(models.boxes);
		free(models.data);
		memset(&models, 0, sizeof(models));
	}
	if (!map_name)
		return;
	snprintf(models.path, sizeof(models.path), "rom:/levels/%s.mdl", map_name);
	snprintf(models.map_name, sizeof(models.map_name), "%s", map_name);
	file = fopen(models.path, "rb");
	if (!file)
	{
		debugf("n64: no models %s\n", models.path);
		return;
	}
	/* Tables are required; don't publish partially read model metadata. */
	if (fseek(file, 0, SEEK_END)) { fclose(file); return; }
	long file_size = ftell(file);
	if (file_size < (long)sizeof(header) || fseek(file, 0, SEEK_SET) ||
		fread(&header, 1, sizeof(header), file) != sizeof(header) ||
		memcmp(header.magic, "H64O", 4) || header.version != 5 ||
		header.vertices_offset < sizeof(header) || header.vertices_offset > (unsigned long)file_size ||
		!file_span(header.vertices_offset, header.textures_offset, header.texture_count, sizeof(struct level_texture)) ||
		!file_span(header.vertices_offset, header.models_offset, header.model_count, sizeof(struct model_record)) ||
		!file_span(header.vertices_offset, header.regions_offset, header.region_count, sizeof(struct region_record)) ||
		!file_span(header.vertices_offset, header.permutations_offset, header.permutation_count, sizeof(int16_t)) ||
		!file_span(header.vertices_offset, header.geometries_offset, header.geometry_count, sizeof(struct geometry_record)) ||
		!file_span(header.vertices_offset, header.batches_offset, header.batch_count, sizeof(struct model_batch)) ||
		!file_span(header.vertices_offset, header.segments_offset, header.segment_count, sizeof(struct model_segment)) ||
		/* (a queued draw numbers its batch in 14 bits: QUEUED_BATCH; the
		biggest table has under a thousand) */
		header.batch_count > QUEUED_BATCH + 1)
	{
		fclose(file);
		debugf("n64: invalid/short model table %s\n", models.path);
		return;
	}
	models.data = memalign(16, header.vertices_offset);
	if (!models.data || fseek(file, 0, SEEK_SET) || fread(models.data, 1, header.vertices_offset, file) != header.vertices_offset)
	{
		free(models.data); models.data = NULL;
		fclose(file);
		debugf("n64: unavailable model table %s\n", models.path);
		return;
	}
	fclose(file);
	models.header = (struct models_header *)models.data;
	models.textures = (struct level_texture *)(models.data + models.header->textures_offset);
	models.models = (struct model_record *)(models.data + models.header->models_offset);
	models.regions = (struct region_record *)(models.data + models.header->regions_offset);
	models.permutations = (int16_t *)(models.data + models.header->permutations_offset);
	models.geometries = (struct geometry_record *)(models.data + models.header->geometries_offset);
	models.batches = (struct model_batch *)(models.data + models.header->batches_offset);
	models.segments = (struct model_segment *)(models.data + models.header->segments_offset);
	/* (the sliding textures' rates follow the segments) */
	models.slides = NULL;
	if (models.header->slide_count)
	{
		unsigned long slides_offset = models.header->segments_offset +
			(unsigned long)models.header->segment_count * sizeof(struct model_segment);

		/* (out of range: the textures drawn still, as the other tables are
		checked above -- a log line, no stop) */
		if (file_span(models.header->vertices_offset, slides_offset, models.header->slide_count, sizeof(struct texture_slide)))
			models.slides = (struct texture_slide *)(models.data + slides_offset);
		else
			debugf("n64: models' slide table out of range %s: the textures drawn still\n", models.path);
	}
	models.sprites = calloc(models.header->texture_count, sizeof(sprite_t *));
	models.texture_users = calloc(models.header->texture_count, sizeof(unsigned short));
	models.texture_size = calloc(models.header->texture_count, sizeof(unsigned long));
	models.texture_allocation = calloc(models.header->texture_count, sizeof(unsigned long));
	models.loaded = calloc(models.header->model_count, sizeof(struct loaded_model));
	if ((!models.sprites && models.header->texture_count) || (!models.texture_users && models.header->texture_count) ||
		(!models.texture_size && models.header->texture_count) || (!models.texture_allocation && models.header->texture_count) ||
		(!models.loaded && models.header->model_count))
	{
		debugf("n64: no memory for model cache tables\n");
		load_models(NULL);
		return;
	}
	/* All following table-indexed paths rely on these source ranges. */
	for (int i = 0; i < models.header->model_count; i++)
	{
		const struct model_record *m = &models.models[i];
		if (m->first_region + m->region_count > models.header->region_count ||
			m->first_batch + m->far_first + m->far_count > models.header->batch_count ||
			m->vertex_bytes > ULONG_MAX - m->index_bytes)
		{ load_models(NULL); return; }
	}
	for (int b = 0; b < models.header->batch_count; b++)
	{
		const struct model_batch *part = &models.batches[b];
		if (part->first_segment + part->segment_count > models.header->segment_count ||
			part->texture < -1 || part->texture >= models.header->texture_count)
		{ load_models(NULL); return; }
	}
	models.tag_count = 0;
	for (int i = 0; i < models.header->model_count; i++)
	{
		if (models.models[i].tag_index + 1 > models.tag_count)
			models.tag_count = models.models[i].tag_index + 1;
	}
	models.by_tag = calloc(models.tag_count ? models.tag_count : 1, sizeof(struct model_record *));
	if (!models.by_tag) { load_models(NULL); return; }
	for (int i = 0; i < models.header->model_count; i++)
		models.by_tag[models.models[i].tag_index] = &models.models[i];
	mark_batch_runs();
	/* (one attach a view and size, and one for the world again: the views' of the
	frames in flight and one more; its matrices' memory taken by the maps with
	a long model alone) */
	{
		unsigned long shifts = 0;

		for (int i = 0; i < models.header->model_count; i++)
			shifts |= 1UL << (models.models[i].scale_shift & 15);
		shifts &= ~1UL;
		n64_render_long_models = shifts != 0;
		if (shifts)
			long_viewport = t3d_viewport_create_buffered(MAXIMUM_VIEWS * (FRAMES_IN_FLIGHT + 1) *
				(__builtin_popcountl(shifts) + 1));
	}
	debugf("n64: %d models, %ld KB of tables\n", models.header->model_count, (long)header.vertices_offset / 1024);
}

static void forget_converted_matrices(void);
static void forget_queued_draws(void);

/* the hills given back, before anything of a frame is drawn */
static __attribute__((cold, noinline)) void hills_leave(void)
{
	rspq_wait();
	horizon_give_way(0);
	/* (an open map's sky is shown over them alone) */
	if (space.painted && !space.painted->window_count)
		space_sky_unload();
	/* (what was held back for want of that room is asked for again at
	once: the gun's arms, pushed out for another model, were gone for
	ARMS_HOLD_FRAMES) */
	for (int i = 0; models.loaded && i < models.header->model_count; i++)
		models.loaded[i].texture_refused = models.loaded[i].push_held = 0;
}

/* a game of more than 12 players, or one whose last frame filled most of its
room, before anything of a frame is drawn: with more
than one view bigger blocks of frame matrices, asked for once a level. The
usual ones stay where they are: the RSP may still read them, and the next map
has them again. Three and four views fill the usual ones in such a game: are the
blocks short only of what the hills and their sky hold, those go */
__attribute__((cold)) void n64_render_many_players(void)
{
	T3DMat4FP *many[FRAMES_IN_FLIGHT];
	long lack;

	if (renderer.matrices_many_asked || renderer.matrix_count || renderer.players < 2)
		return;
	renderer.matrices_many_asked = 1;
	/* (the HUD's text face and scope are room that is free to them) */
	lack = (long)(sizeof(T3DMat4FP) * MATRICES_MANY * FRAMES_IN_FLIGHT + MATRICES_MANY_SPARE - n64_heap_free() - n64_hud_spare_bytes());
	if (lack > 0)
	{
		if (!level.horizon || renderer.players < 3 || (unsigned long)lack > horizon_bytes() + space.bytes)
			return;
		hills_leave();
	}
	for (int i = 0; i < FRAMES_IN_FLIGHT; i++)
	{
		many[i] = malloc_uncached(sizeof(T3DMat4FP) * MATRICES_MANY);
		if (!many[i] && n64_hud_give_back_spare())
			many[i] = malloc_uncached(sizeof(T3DMat4FP) * MATRICES_MANY);
		if (!many[i])
		{
			while (i-- > 0)
				free_uncached(many[i]);
			return;
		}
	}
	memcpy(renderer.matrices_usual, renderer.matrices, sizeof(renderer.matrices));
	memcpy(renderer.matrices, many, sizeof(renderer.matrices));
	renderer.matrix_room = MATRICES_MANY;
	debugf("n64: frame matrices: room for %d a frame, %lu KB free\n", MATRICES_MANY, n64_heap_free() / 1024);
}

/* the usual blocks again, between frames: with the level */
static void matrices_many_free(void)
{
	renderer.matrices_many_asked = 0;
	if (renderer.matrix_room != MATRICES_MANY)
		return;
	forget_queued_draws();
	rspq_wait();
	for (int i = 0; i < FRAMES_IN_FLIGHT; i++)
		free_uncached(renderer.matrices[i]);
	memcpy(renderer.matrices, renderer.matrices_usual, sizeof(renderer.matrices));
	renderer.matrix_room = MATRICES_PER_FRAME;
	renderer.matrix_count = 0;
	forget_converted_matrices();
}

#if MIST_ON_FEET
static void mist_feet_free(void);
#endif

/* the level's panes of glass (n64_glass.h), loaded with a level that has some */
static struct
{
	void *module;
	const struct n64_glass_entries *entries;
	const unsigned long *clusters;
	int cluster_count;
} glass;
_Static_assert(N64_GLASS_FRAMES >= FRAMES_IN_FLIGHT, "n64_glass.h N64_GLASS_FRAMES");

__attribute__((cold)) static void glass_unload(void)
{
	if (!glass.module)
		return;
	rspq_wait();
	glass.entries->unload();
	n64_module_free(glass.module);
	glass.module = NULL;
}

/* (a level without glass, a map pack made before levels had theirs, or no
room: the level is drawn as it was) */
__attribute__((cold)) static void glass_load(const char *map_name)
{
	char path[64];
	unsigned long before = n64_heap_free();
	void *entries;
	FILE *file;

	glass_unload();
	snprintf(path, sizeof(path), "rom:/levels/%s.glass", map_name);
	file = fopen(path, "rb");
	if (!file)
		return;
	glass.module = n64_module_load_spare(N64_GLASS_MODULE, N64_GLASS_ENTRIES, N64_GLASS_HEAP_FREE, &entries);
	glass.entries = entries;
	if (glass.module && !glass.entries->load(file))
	{
		n64_module_free(glass.module);
		glass.module = NULL;
	}
	fclose(file);
	debugf("n64: %s's glass: %s, %lu bytes\n", map_name, glass.module ? "loaded" : "none", before - n64_heap_free());
}

__attribute__((cold)) const struct n64_glass_break *n64_glass_breaking(void)
{
	return glass.module && n64_particles_enabled() ? &glass.entries->breaks : NULL;
}

/* the panes in view, after the view's world (its projection attached, nothing
queued) */
static void glass_draw(void)
{
	struct n64_glass_view view;

	if (!glass.module || !renderer.viewport)
		return;
	view.frustum = &renderer.viewport->viewFrustum;
	for (int k = 0; k < 3; k++)
		view.eye[k] = renderer.eye[k] * WORLD_SCALE;
	view.fog_end = renderer.fog ? renderer.fog_end * WORLD_SCALE : 0.f;
	view.fov = renderer.fov;
	view.frame = renderer.frame_index;
	view.view = renderer.view_count;
	view.views = renderer.view_total > renderer.view_count ? renderer.view_total : renderer.view_count;
	view.clusters = glass.clusters;
	view.cluster_count = glass.cluster_count;
	/* (the panes fade in the fog, whatever drew before them) */
	apply_fog();
	glass.entries->draw(&view);
}

__attribute__((cold)) void n64_render_unload_level(void)
{
	matrices_many_free();
	standin_unload();
	glass_unload();
	space_sky_unload();
	space.pending[0] = 0;
	if (level.data)
	{
		rspq_wait();
		for (int fog = 0; fog < 2; fog++)
		{
			for (int m = 0; level.material_blocks[fog] && m < level.header->material_count; m++)
			{
				if (level.material_blocks[fog][m])
					rspq_block_free(level.material_blocks[fog][m]);
			}
			free(level.material_blocks[fog]);
		}
#if MIST_ON_FEET
		mist_feet_free();
#endif
		free(level.visible);
		free(level.sorted);
		free(level.material_starts);
		free(level.nearer);
		level.nearer = NULL;
		free(level.nearer_boxes);
		level.nearer_boxes = NULL;
		level.nearer_batch_count = level.nearer_run_count = 0;
		free(level.nearer_cache);
		level.nearer_cache = NULL;
		free(level.nearer_trees);
		level.nearer_trees = NULL;
		free(level.groups);
		free(level.group_batches);
		free(level.cluster_first_group);
		free(level.cluster_group_count);
		free(level.cluster_boxes);
		free(level.cluster_runs);
		free_horizon_modes();
		free(level.horizon);
		for (int i = 0; i < level.header->texture_count; i++)
		{
			if (level.sprites && level.sprites[i])
				sprite_free(level.sprites[i]);
		}
		free(level.sprites);
		if (level.stream)
		{
			free(level.slots);
			free(level.slot_chunk);
			free(level.chunk_slot);
			free(level.resident);
			free(level.resident_drawn);
			free(level.batch_chunk);
			fclose(level.stream);
		}
		unload_tiles();
		free(level.geometry_cache);
		free(level.geometry_offsets);
		free(level.sight);
		free(level.object_pieces);
		free(level.index_sizes);
		if (!level.data_held)
			free(level.data);
		memset(&level, 0, sizeof(level));
		flare_veins_update();
	}
}

/* The level's sight table (rom:/levels/<map>.vis, tools/n64/level_sight.py):
for each cell of a grid over the level, the batches that any place in open
air inside that cell sees some of, a bit each. A batch without its bit has
no pixel in a view from there, whatever its direction and field of view: the
level itself stands before all of it. A cell without a row, or an eye outside
the grid, sees everything */
struct level_sight
{
	char magic[4]; /* "H64V" */
	uint16_t version, batch_count;
	/* the level it was made from (level_check): nothing is proven of another */
	uint32_t check;
	float origin[3];
	float per_unit[3]; /* cells a world unit */
	uint16_t cells[3];
	uint16_t row_count, row_bytes;
	uint16_t packed_bytes; /* (version 3) of the packed rows */
	/* then a byte a cell (x by y by z): 0, no row; n, row n - 1; then the
	rows, a batch's bit from each byte's top down; then, from version 2 on, from
	a multiple of 4 bytes on, struct sight_objects. In version 3 its rows and
	these are packed (sight_unpack), these from an even place on */
	uint8_t rows[];
};

/* What a level hides of the objects on it. A piece is the box about one piece
of the map's scenery where it stands; a square is one of a grid over the
level, with the air over its ground. Each cell of the sight table that has a
row has one here of its own: a bit a piece, a bit a square with ground, from
each byte's top down; then a bit a cell of the level's far hills (n64_horizon.h).
What has no bit is proven hidden as a batch is: the level stands before all of it,
and what lies wholly in it has no pixel */
struct sight_objects
{
	uint16_t piece_count, ground_count, row_count, row_bytes;
	float origin[2];
	float per_unit; /* squares a world unit */
	uint8_t squares[2];
	uint16_t hill_count;
	uint32_t hill_check; /* of the hills that these bits are for (horizon_header.mesh_check) */
	/* then: by 32 cells of the sight table (x by y by z) a word, a bit each
	that has a row, from the top down; the pieces; the squares (x by y); by 32
	cells the rows before theirs, 16 bits; the rows */
	uint32_t with_row[];
};

/* (1/64 world unit) */
struct sight_piece { int16_t low[3], high[3]; };
struct sight_square
{
	int16_t low, high; /* its air, from under its ground on */
	uint16_t bit; /* its place in a row, or 0xFFFF: no ground */
};

static inline int sight_words(const struct level_sight *sight)
{
	return (sight->cells[0] * sight->cells[1] * sight->cells[2] + 31) / 32;
}

static inline const struct sight_piece *sight_pieces(void)
{
	return (const struct sight_piece *)(level.objects->with_row + sight_words(level.sight));
}

static inline const struct sight_square *sight_squares(void)
{
	return (const struct sight_square *)(sight_pieces() + level.objects->piece_count);
}

static inline const uint16_t *sight_rows_before(void)
{
	return (const uint16_t *)(sight_squares() + level.objects->squares[0] * level.objects->squares[1]);
}

/* A packed row (tools/n64/level_sight.py packed_rows) is what differs from a row
before it: how many rows back that is (0: from a row of zeros), a bit a byte that
differs, then those bytes, exclusive or. The rows' places are first, from there on */
static __attribute__((cold)) void sight_unpack(uint8_t *out, const uint16_t *places, int row, int bytes)
{
	int back;

	memset(out, 0, bytes);
	do
	{
		const uint8_t *differs = (const uint8_t *)places + places[row] + 1, *with = differs + (bytes + 7) / 8;

		back = differs[-1];
		row -= back;
		for (int i = 0; i < bytes; i += 8)
			for (int b = i, bits = differs[i >> 3]; bits && b < bytes; b++, bits = bits << 1 & 0xFF)
				if (bits & 0x80)
					out[b] ^= *with++;
	} while (back);
}

/* whether packed rows are whole within size bytes */
static __attribute__((cold)) int sight_packed_whole(const uint16_t *places, int count, int bytes, unsigned long size)
{
	if (size < count * sizeof(*places))
		return 0;
	for (int row = 0; row < count; row++)
	{
		const uint8_t *at = (const uint8_t *)places + places[row];
		unsigned long end = places[row] + 1 + (bytes + 7) / 8;

		if (end > size || at[0] > row)
			return 0;
		for (int i = 0; i < (bytes + 7) / 8; i++)
			end += __builtin_popcount(at[1 + i]);
		if (end > size)
			return 0;
	}
	return 1;
}

static inline uint32_t check_word(uint32_t check, uint32_t word)
{
	check = (check ^ word) * 16777619u;
	return check ^ check >> 15;
}

/* a check of what a table is proven from (tools/n64/level_sight.py Level.check):
the batches, each material's flags (what is seen through hides nothing), where
the vertices are and the strips, as they are in the file. The vertices' light
and their places in the texture change nothing in the proof */
static __attribute__((cold)) uint32_t level_check(void)
{
	const uint32_t *words = (const uint32_t *)level.batches;
	uint32_t check = 2166136261u;

	for (unsigned long i = 0; i < level.header->batch_count * sizeof(struct level_batch) / 4; i++)
		check = check_word(check, words[i]);
	for (int i = 0; i < level.header->material_count; i++)
		check = check_word(check, level.materials[i].flags);
	/* (two vertices in 32 bytes: x, y and z of one and its normal, the other's) */
	words = (const uint32_t *)level.vertices;
	for (unsigned long i = 0; i < level.header->vertices_size / 32 * 8; i += 8)
	{
		for (int k = 0; k < 4; k += 2)
		{
			check = check_word(check, words[i + k]);
			check = check_word(check, words[i + k + 1] >> 16);
		}
	}
	words = (const uint32_t *)level.indices;
	for (unsigned long i = 0; i < level.header->indices_size / 4; i++)
		check = check_word(check, words[i]);
	return check;
}

/* whether a table was made from the level loaded, and is whole: nothing in it
leads out of its size bytes */
static __attribute__((cold)) int level_sight_fits(const struct level_sight *sight, unsigned long size)
{
	const struct sight_objects *objects;
	const struct sight_square *squares;
	const uint16_t *before;
	unsigned long cells, end, rows, squares_count, found = 0;

	if (size <= sizeof(*sight) || memcmp(sight->magic, "H64V", 4) || sight->version < 1 || sight->version > 3 ||
		(sight->cells[0] | sight->cells[1] | sight->cells[2]) > 1023 ||
		sight->row_bytes != (level.header->batch_count + 7) / 8 || sight->check != level_check())
		return 0;
	cells = (unsigned long)sight->cells[0] * sight->cells[1] * sight->cells[2];
	end = sizeof(*sight) + cells;
	if (size < end)
		return 0;
	for (unsigned long i = 0; i < cells; i++)
		if (sight->rows[i] > sight->row_count)
			return 0;
	if (sight->version == 3)
	{
		end = (end + 1) & ~1ul;
		if (size < end + sight->packed_bytes || !sight_packed_whole((const uint16_t *)((const uint8_t *)sight + end),
				sight->row_count, sight->row_bytes, sight->packed_bytes))
			return 0;
		end += sight->packed_bytes;
	}
	else
		end += (unsigned long)sight->row_count * sight->row_bytes;
	if (sight->version == 1)
		return size == end;
	end = (end + 3) & ~3ul;
	objects = (const struct sight_objects *)((const uint8_t *)sight + end);
	if (size < end + sizeof(*objects) || objects->row_bytes !=
		(objects->piece_count + objects->ground_count + objects->hill_count + 7) / 8)
		return 0;
	/* (the objects' rows, to the file's end) */
	squares_count = objects->squares[0] * objects->squares[1];
	rows = end + sizeof(*objects) + sight_words(sight) * (sizeof(uint32_t) + sizeof(uint16_t)) +
		objects->piece_count * sizeof(struct sight_piece) + squares_count * sizeof(struct sight_square);
	if (sight->version == 2 ? size != rows + (unsigned long)objects->row_count * objects->row_bytes :
		size < rows || !sight_packed_whole((const uint16_t *)((const uint8_t *)sight + rows), objects->row_count,
			objects->row_bytes, size - rows))
		return 0;
	before = (const uint16_t *)((const uint8_t *)sight + rows) - sight_words(sight);
	for (int i = 0; i < sight_words(sight); i++)
	{
		if (before[i] != found)
			return 0;
		found += __builtin_popcount(objects->with_row[i]);
	}
	squares = (const struct sight_square *)before - squares_count;
	for (unsigned long i = 0; i < squares_count; i++)
		if (squares[i].bit != 0xFFFF && squares[i].bit >= objects->piece_count + objects->ground_count)
			return 0;
	if (found != objects->row_count)
		return 0;
	level.objects = objects;
	return 1;
}

/* (a slot an object by its key's low bits: 0, not looked for; 1, no piece; or
its piece + 2) */
#define OBJECT_PIECES 1024

static __attribute__((cold)) void load_level_sight(const char *level_path)
{
	char path[64];
	struct level_sight *sight = NULL;
	FILE *file;
	int stored, size = 0, packed, unpacked = 0;

	/* (a streamed level has none: its heap is the geometry's) */
	if (level.geometry_rom || level.stream)
		return;
	snprintf(path, sizeof(path), "%.*svis", (int)strlen(level_path) - 3, level_path);
	if (!(file = fopen(path, "rb")))
		return;
	fseek(file, 0, SEEK_END);
	stored = (int)ftell(file);
	rewind(file);
	asset_loadf_into(file, &stored, NULL, &size);
	rewind(file);
	/* (rows are read by words of 4 bytes: 3 more past the last) */
	if (size > (int)sizeof(*sight) && n64_heap_has(size + LEVEL_SIGHT_HEAP_MARGIN) && (sight = memalign(32, size + 3)) &&
		(!asset_loadf_into(file, &stored, sight, &size) || !level_sight_fits(sight, stored)))
	{
		free(sight);
		sight = NULL;
	}
	fclose(file);
	if (!sight)
		level.objects = NULL;
	packed = sight && sight->version == 3;
	if (packed)
		unpacked = MAXIMUM_VIEWS * (sight->row_bytes + level.objects->row_bytes) + 3;
	/* (without room for the slots the objects are drawn as before; without room
	for the rows all is) */
	if (level.objects && !(level.object_pieces = calloc(OBJECT_PIECES + unpacked, 1)))
	{
		level.objects = NULL;
		if (packed)
		{
			free(sight);
			sight = NULL;
		}
	}
	else if (packed)
		level.sight_rows = level.object_pieces + OBJECT_PIECES;
	level.sight = sight;
	debugf("n64: sight table: %d bytes%s\n", size, sight ? "" : ", not used");
}

int n64_render_level_has_sight(void)
{
	return level.sight != NULL;
}

/* the rows of the eye's cell, for the views until the eye leaves it */
static __attribute__((cold, noinline)) void find_sight_rows(struct sight_place *place, int v)
{
	const struct level_sight *sight = level.sight;
	int cell = 0, row = -1;
	uint8_t *rows;

	memset(place, 0, sizeof(*place));
	for (int k = 0; k < 3; k++)
	{
		float at = (renderer.eye[k] - sight->origin[k]) * sight->per_unit[k];

		if (!(at >= 0.f && at < (float)sight->cells[k]))
			return;
		cell = cell * sight->cells[k] + (int)at;
		/* (no eye at a border, whose cell the rounding decides) */
		place->low[k] = sight->origin[k] + (float)(int)at / sight->per_unit[k] + 1.f / 256.f;
		place->high[k] = sight->origin[k] + (float)((int)at + 1) / sight->per_unit[k] - 1.f / 256.f;
	}
	if (!sight->rows[cell])
		return;
	if (level.objects && level.objects->with_row[cell >> 5] << (cell & 31) >> 31)
		row = sight_rows_before()[cell >> 5] +
			__builtin_popcount(level.objects->with_row[cell >> 5] >> (31 - (cell & 31)) >> 1);
	if (level.objects && row >= level.objects->row_count)
		row = -1;
	if (level.sight_rows)
	{
		rows = level.sight_rows + v * (sight->row_bytes + level.objects->row_bytes);
		sight_unpack(rows, (const uint16_t *)(sight->rows +
			((sight->cells[0] * sight->cells[1] * sight->cells[2] + 1) & ~1)), sight->rows[cell] - 1, sight->row_bytes);
		place->batches = rows;
		if (row < 0)
			return;
		rows += sight->row_bytes;
		sight_unpack(rows, sight_rows_before() + sight_words(sight), row, level.objects->row_bytes);
		place->objects = rows;
		return;
	}
	place->batches = sight->rows + sight->cells[0] * sight->cells[1] * sight->cells[2] +
		(sight->rows[cell] - 1) * sight->row_bytes;
	if (row >= 0)
		place->objects = (const uint8_t *)(sight_rows_before() + sight_words(sight)) + row * level.objects->row_bytes;
}

/* the batches seen from the view's eye (level_sight's row), or NULL: all; and
likewise what is seen of its objects */
static const uint8_t *level_sight_row(const struct n64_view *view)
{
	struct sight_place *place = &level.sight_places[renderer.view_count - 1];
	const float *eye = renderer.eye;

	if (!level.sight || !view->eye_open)
		return NULL;
	if (!(eye[0] > place->low[0] && eye[0] < place->high[0] && eye[1] > place->low[1] && eye[1] < place->high[1] &&
		eye[2] > place->low[2] && eye[2] < place->high[2]))
		find_sight_rows(place, renderer.view_count - 1);
	level.objects_seen = place->objects;
	return place->batches;
}

/* whether a row has a batch in it */
static inline int in_sight(const uint8_t *row, int b)
{
	return !row || row[b >> 3] >> (7 - (b & 7)) & 1;
}

/* (world units: more than the fixed point of what is drawn moves it) */
#define HIDDEN_MARGIN .05f

/* (the object drawn now is drawn moved, n64_render_set_motion) */
static const struct n64_motion *object_motion;
static int object_motion_group;
static void object_motion_found(void);
static const float *moved_node(int node, const float *m, float *out);
static const float *leg_node(const struct n64_leg_motion *legs, int node, const float *m, float *out);

/* the box (1/64 world unit) about all that an object's nodes draw, where they
are drawn; 0 if that is not known. (The game's own sphere does not do: some
models reach out of theirs, and a pine fills a tenth of its) */
static int object_box(const struct n64_object *object, int model_index, const struct model_record *model, float *low,
	float *high)
{
	const struct node_box *boxes = boxes_of(model_index);
	float unit = (float)(1 << model->scale_shift) * 0.5f / MODEL_SCALE;

	for (int k = 0; k < 3; k++)
	{
		low[k] = 1e9f;
		high[k] = -1e9f;
	}
	for (int n = 0; n < model->node_count; n++)
	{
		const struct node_box *box = &boxes[n];
		const float *m = object->node_matrices + n * 13;
		float middles[3], halves[3], moved[13], leg[13];

		if (box->low[0] > box->high[0])
			continue;
		if (n >= object->node_count)
			return 0;
		/* (looked up here first: the box is asked for before the drawing. A
		body's legs go on by themselves before the whole is moved) */
		object_motion_found();
		if (object_motion)
		{
			const struct n64_leg_motion *legs = object_motion_group == N64_MOTION_VEHICLE ? object_motion->legs : NULL;

			if (legs && n < 64 && (legs->nodes[n >> 5] & (1UL << (n & 31))))
				m = leg_node(legs, n, m, leg);
			m = moved_node(n, m, moved);
		}
		for (int k = 0; k < 3; k++)
		{
			middles[k] = (box->high[k] + box->low[k]) * unit * m[0];
			halves[k] = (box->high[k] - box->low[k]) * unit * m[0];
		}
		for (int k = 0; k < 3; k++)
		{
			float place = m[10 + k] + middles[0] * m[1 + k] + middles[1] * m[4 + k] + middles[2] * m[7 + k];
			float reach = halves[0] * fabsf(m[1 + k]) + halves[1] * fabsf(m[4 + k]) + halves[2] * fabsf(m[7 + k]);

			if (place - reach < low[k])
				low[k] = place - reach;
			if (place + reach > high[k])
				high[k] = place + reach;
		}
	}
	for (int k = 0; k < 3; k++)
	{
		low[k] = (low[k] - HIDDEN_MARGIN) * 64.f;
		high[k] = (high[k] + HIDDEN_MARGIN) * 64.f;
	}
	return 1;
}

static int in_piece(const struct sight_piece *piece, const float *low, const float *high)
{
	return low[0] >= piece->low[0] && low[1] >= piece->low[1] && low[2] >= piece->low[2] && high[0] <= piece->high[0] &&
		high[1] <= piece->high[1] && high[2] <= piece->high[2];
}

/* whether the level itself hides an object from the view's eye, all of it: its
box lies in a piece, or over squares, that the eye's place sees nothing of
(struct sight_objects). A piece is where scenery stands or an item lies: a
body, a vehicle and a projectile are never looked for there. Not known, so
drawn: where the eye has no row; a model never loaded, whose reach is not known;
a flare's shell and a big head, which are drawn larger than their nodes; and what
is not wholly in such air */
static int object_hidden(const struct n64_object *object, int model_index, const struct model_record *model)
{
	const struct sight_objects *objects = level.objects;
	const uint8_t *seen = level.objects_seen;
	const struct sight_square *squares, *middle;
	float low[3], high[3];
	uint8_t *slot;
	int boxed = 0, first[2], last[2];

	if (!seen || renderer.first_person || !models.loaded[model_index].boxed || object->flare || object->head_node >= 0)
		return 0;
	/* (looked for once, and now and then again: a slot can change hands) */
	slot = &level.object_pieces[object->key & (OBJECT_PIECES - 1)];
	if (object->still && (!*slot || !((renderer.frame_index ^ object->key) & 127)))
	{
		const struct sight_piece *pieces = sight_pieces();
		int piece = 0;

		if (!(boxed = object_box(object, model_index, model, low, high)))
			return 0;
		while (piece < objects->piece_count && !in_piece(&pieces[piece], low, high))
			piece++;
		*slot = piece < objects->piece_count && piece < 254 ? piece + 2 : 1;
	}
	if (object->still && *slot > 1)
	{
		int piece = *slot - 2;

		if (in_sight(seen, piece))
			return 0;
		if (!boxed && !(boxed = object_box(object, model_index, model, low, high)))
			return 0;
		if (in_piece(&sight_pieces()[piece], low, high))
			return 1;
	}
	/* (most of what is in view is in sight, or on another floor: its middle's
	square tells) */
	squares = sight_squares();
	for (int k = 0; k < 2; k++)
	{
		float place = (object->center[k] - objects->origin[k]) * objects->per_unit;

		if (!(place >= 0.f && place < (float)objects->squares[k]))
			return 0;
		first[k] = (int)place;
	}
	middle = &squares[first[0] * objects->squares[1] + first[1]];
	if (middle->bit == 0xFFFF || in_sight(seen, middle->bit) || object->center[2] * 64.f < middle->low ||
		object->center[2] * 64.f > middle->high || (!boxed && !object_box(object, model_index, model, low, high)))
		return 0;
	for (int k = 0; k < 2; k++)
	{
		float from = (low[k] * (1.f / 64.f) - objects->origin[k]) * objects->per_unit;
		float to = (high[k] * (1.f / 64.f) - objects->origin[k]) * objects->per_unit;

		if (!(from >= 0.f && to >= from && to < (float)objects->squares[k]))
			return 0;
		first[k] = (int)from;
		last[k] = (int)to;
	}
	for (int x = first[0]; x <= last[0]; x++)
	{
		for (int y = first[1]; y <= last[1]; y++)
		{
			const struct sight_square *square = &squares[x * objects->squares[1] + y];

			if (square->bit == 0xFFFF || low[2] < square->low || high[2] > square->high || in_sight(seen, square->bit))
				return 0;
		}
	}
	return 1;
}

/* Level clusters are the BSP's: a map of one cluster (Hang 'em High,
Longest, Prisoner: 140-470 batches) or a few big ones had each batch
tested against each view's frustum and fog, every frame. A cluster of more
than GROUPED_CLUSTER batches is split here, by halves along its longest
side, into groups of at most GROUP_BATCHES lying near one another, each
with its bounds: draw_level tests a group first, then its batches only if
it is partly in view. A box out of view or past the fog holds nothing in
view; one wholly inside holds batches wholly inside: the batches drawn are
the same (and their order comes from the material sort after). */
#define GROUPED_CLUSTER 32
#define GROUP_BATCHES 16

static int group_axis;

/* the level's terrain tiles (rom:/levels/<map>.tiles beside its .lvl), if
it has any: their table and the resident tiles, and slots for the big ones
as the heap allows */
static void load_tiles(const char *level_path)
{
	char path[64];
	struct tiles_header header;
	size_t length = strlen(level_path), table;
	FILE *file;
	long file_size;

	if (length < 4 || length + 3 > sizeof(path)) return;
	memcpy(path, level_path, length - 4);
	strcpy(path + length - 4, ".tiles");
	file = open_direct(path);
	if (!file) return;
	if (fseek(file, 0, SEEK_END) || (file_size = ftell(file)) < (long)sizeof(header) ||
		fseek(file, 0, SEEK_SET) || fread(&header, 1, sizeof(header), file) != sizeof(header) ||
		memcmp(header.magic, "H64T", 4) || header.version != 1 || !header.entry_count ||
		header.entry_count > INT16_MAX || header.entry_count > level.header->batch_count ||
		header.detail_level != 1 || header.entries_offset < sizeof(header) || (header.entries_offset & 3) ||
		!file_span((unsigned long)file_size, header.entries_offset, header.entry_count, sizeof(struct tile_entry)) ||
		header.big_largest > 2048 ||
		!file_span((unsigned long)file_size, header.resident_offset, header.resident_size, 1) ||
		header.big_offset > (unsigned long)file_size)
		goto failed;
	table = header.entries_offset + header.entry_count * sizeof(struct tile_entry);
	if (header.resident_offset < table || header.big_offset < header.resident_offset + header.resident_size)
		goto failed;
	tiles.data = malloc(table);
	tiles.resident = memalign(16, header.resident_size ? header.resident_size : 16);
	tiles.batch_entry = malloc((level.header->batch_count ? level.header->batch_count : 1) * sizeof(int16_t));
	tiles.entry_slot = malloc(header.entry_count * sizeof(int16_t));
	tiles.entry_drawn = calloc(header.entry_count, sizeof(unsigned long));
	if (!tiles.data || !tiles.resident || !tiles.batch_entry || !tiles.entry_slot || !tiles.entry_drawn)
		goto failed;
	if (fseek(file, 0, SEEK_SET) || fread(tiles.data, 1, table, file) != table ||
		fseek(file, header.resident_offset, SEEK_SET) ||
		fread(tiles.resident, 1, header.resident_size, file) != header.resident_size)
		goto failed;
	tiles.entries = (struct tile_entry *)(tiles.data + header.entries_offset);
	for (int b = 0; b < level.header->batch_count; b++) tiles.batch_entry[b] = -1;
	for (int e = 0; e < header.entry_count; e++)
	{
		const struct tile_entry *entry = &tiles.entries[e];
		unsigned long small = tile_bytes(entry->size), big = tile_bytes(entry->big_size);
		if (entry->batch >= level.header->batch_count || tiles.batch_entry[entry->batch] >= 0 ||
			!small || entry->shift_s > 10 || entry->shift_t > 10 || (entry->offset & 15) ||
			!file_span(header.resident_size, entry->offset, small, 1) ||
			(entry->big_size && (!big || big > header.big_largest || entry->big_shift_s > 10 ||
			entry->big_shift_t > 10 || (entry->big_offset & 15) ||
			!file_span((unsigned long)file_size - header.big_offset, entry->big_offset, big, 1))))
			goto failed;
		tiles.batch_entry[entry->batch] = (int16_t)e;
		tiles.entry_slot[e] = -1;
	}
	/* Publish only complete metadata/pixels. Optional near-slot OOM keeps
	   the already validated resident tiles, as upstream intended. */
	tiles.header = (struct tiles_header *)tiles.data;
	data_cache_hit_writeback(tiles.resident, header.resident_size);
	/* (the tile in TMEM's second half: the detail map's level drawn under it
	-- 512 bytes, or 2 KB for a grain the texture picker chose, drawn whole:
	tools/n64/level.py detail_texture -- in the first) */
	tiles.tmem = 2048;
	tiles.near_squared = TILE_NEAR_UNITS * WORLD_SCALE * TILE_NEAR_UNITS * WORLD_SCALE;
	tiles.slot_size = (header.big_largest + 15) & ~15UL;
	for (tiles.slot_count = header.big_largest ? TILE_SLOTS : 0; tiles.slot_count >= 6; tiles.slot_count -= 6)
	{
		if (n64_heap_has(tiles.slot_count * tiles.slot_size + TILE_HEAP_MARGIN) &&
			(tiles.slots = memalign(16, tiles.slot_count * tiles.slot_size)) != NULL)
			break;
	}
	if (!tiles.slots) tiles.slot_count = 0;
	if (tiles.slot_count)
	{
		tiles.slot_entry = malloc(tiles.slot_count * sizeof(int16_t));
		if (!tiles.slot_entry)
		{
			free(tiles.slots); tiles.slots = NULL; tiles.slot_count = 0;
		}
	}
	for (int i = 0; i < tiles.slot_count; i++) tiles.slot_entry[i] = -1;
	if (tiles.slot_count) tiles.file = file;
	else fclose(file);
	debugf("n64: terrain tiles: %d (%lu KB in memory), %d slots of %lu bytes for the near ones\n",
		header.entry_count, (unsigned long)header.resident_size / 1024, tiles.slot_count, tiles.slot_size);
	return;
failed:
	debugf("n64: terrain tiles unavailable (invalid/short file or no memory)\n");
	fclose(file);
	unload_tiles();
}

static int compare_batch_centers(const void *a, const void *b)
{
	const struct level_batch *x = &level.batches[*(const uint16_t *)a], *y = &level.batches[*(const uint16_t *)b];

	return (x->minimum[group_axis] + x->maximum[group_axis]) - (y->minimum[group_axis] + y->maximum[group_axis]);
}

static __attribute__((cold)) void split_level_group(uint16_t *list, int count, int *group_count, int maximum_groups)
{
	int low[3] = {INT16_MAX, INT16_MAX, INT16_MAX}, high[3] = {INT16_MIN, INT16_MIN, INT16_MIN};

	for (int i = 0; i < count; i++)
	{
		const struct level_batch *batch = &level.batches[list[i]];

		for (int k = 0; k < 3; k++)
		{
			int center = batch->minimum[k] + batch->maximum[k];

			low[k] = center < low[k] ? center : low[k];
			high[k] = center > high[k] ? center : high[k];
		}
	}
	if (count > GROUP_BATCHES && *group_count + 2 <= maximum_groups)
	{
		int spread[3] = {high[0] - low[0], high[1] - low[1], high[2] - low[2]};

		group_axis = spread[0] >= spread[1] && spread[0] >= spread[2] ? 0 : spread[1] >= spread[2] ? 1 : 2;
		qsort(list, count, sizeof(list[0]), compare_batch_centers);
		split_level_group(list, count / 2, group_count, maximum_groups);
		split_level_group(list + count / 2, count - count / 2, group_count, maximum_groups);
		return;
	}
	{
		struct level_group *group = &level.groups[(*group_count)++];

		group->first = (uint16_t)(list - level.group_batches);
		group->count = (uint16_t)count;
		for (int k = 0; k < 3; k++)
		{
			group->minimum[k] = 1e9f;
			group->maximum[k] = -1e9f;
		}
		for (int i = 0; i < count; i++)
		{
			const struct level_batch *batch = &level.batches[list[i]];

			for (int k = 0; k < 3; k++)
			{
				group->minimum[k] = n64_min_f(group->minimum[k], batch->minimum[k] * (1.f / WORLD_SCALE));
				group->maximum[k] = n64_max_f(group->maximum[k], batch->maximum[k] * (1.f / WORLD_SCALE));
			}
		}
	}
}

/* each cluster's batches' box (none, or a cluster whose batches are not all
in the file -- its minimum past its maximum: every plane tested). (Made once
a level, kept small) */
static __attribute__((cold, noinline)) void build_cluster_boxes(void)
{
	int batch_count = level.header->batch_count, cluster_count = level.header->cluster_count;

	level.cluster_boxes = malloc((cluster_count ? cluster_count : 1) * sizeof(level.cluster_boxes[0]));
	for (int c = 0; level.cluster_boxes && c < cluster_count; c++)
	{
		struct level_cluster *cluster = &level.clusters[c];
		int16_t *box = level.cluster_boxes[c];

		box[0] = box[1] = box[2] = INT16_MAX;
		box[3] = box[4] = box[5] = INT16_MIN;
		for (int b = cluster->first_batch; cluster->first_batch + cluster->batch_count <= batch_count &&
			b < cluster->first_batch + cluster->batch_count; b++)
		{
			/* (read as draw_level reads them, halfwords) */
			const int16_t *minimum = level.batches[b].minimum, *maximum = level.batches[b].maximum;

			for (int k = 0; k < 3; k++)
			{
				box[k] = minimum[k] < box[k] ? minimum[k] : box[k];
				box[3 + k] = maximum[k] > box[3 + k] ? maximum[k] : box[3 + k];
			}
		}
	}
}

/* A level of many clusters (Timberland has 296, Ice Fields 224): a box about
each CLUSTER_RUN of them that follow each other in the file, those without
batches left out. The view leaves out most of them eight at once (draw_level).
24 bytes for eight clusters. Made once, with the level (not with one that is read
in chunks, level.stream): nothing changes a cluster's box or its count of batches
after that */
#define CLUSTER_RUN 8
#define CLUSTERS_MANY 128

/* (box_in_view reads a box as six numbers that follow each other) */
_Static_assert(offsetof(struct level_cluster, maximum) == offsetof(struct level_cluster, minimum) + 12 &&
	offsetof(struct level_group, maximum) == offsetof(struct level_group, minimum) + 12, "a box in world units");

static __attribute__((cold, noinline)) void build_cluster_runs(void)
{
	int cluster_count = level.header->cluster_count;

	if (cluster_count < CLUSTERS_MANY)
		return;
	level.cluster_runs = calloc((cluster_count + CLUSTER_RUN - 1) / CLUSTER_RUN, sizeof(level.cluster_runs[0]));
	if (!level.cluster_runs)
		return;
	for (int c = 0, any = 0; c < cluster_count; c++)
	{
		const struct level_cluster *cluster = &level.clusters[c];
		float *box = level.cluster_runs[c / CLUSTER_RUN];

		if (c % CLUSTER_RUN == 0)
			any = 0;
		if (!cluster->batch_count)
			continue;
		for (int k = 0; k < 3; k++)
		{
			box[k] = any ? n64_min_f(box[k], cluster->minimum[k]) : cluster->minimum[k];
			box[3 + k] = any ? n64_max_f(box[3 + k], cluster->maximum[k]) : cluster->maximum[k];
		}
		any = 1;
	}
}

static void build_level_groups(void)
{
	int batch_count = level.header->batch_count, cluster_count = level.header->cluster_count;
	int maximum_groups = batch_count / 4 + cluster_count + 1, group_count = 0;

	build_cluster_boxes();
	build_cluster_runs();
	level.groups = malloc(maximum_groups * sizeof(struct level_group));
	level.group_batches = malloc((batch_count ? batch_count : 1) * sizeof(uint16_t));
	level.cluster_first_group = calloc(cluster_count ? cluster_count : 1, sizeof(uint16_t));
	level.cluster_group_count = calloc(cluster_count ? cluster_count : 1, sizeof(uint16_t));
	if (!level.groups || !level.group_batches || !level.cluster_first_group || !level.cluster_group_count)
	{
		/* (no groups: every batch tested, as before) */
		free(level.groups);
		free(level.group_batches);
		free(level.cluster_first_group);
		free(level.cluster_group_count);
		level.groups = NULL;
		level.group_batches = level.cluster_first_group = level.cluster_group_count = NULL;
		return;
	}
	for (int c = 0; c < cluster_count; c++)
	{
		struct level_cluster *cluster = &level.clusters[c];
		int first_group = group_count;

		if (cluster->batch_count <= GROUPED_CLUSTER || cluster->first_batch + cluster->batch_count > batch_count)
			continue;
		for (int i = 0; i < cluster->batch_count; i++)
			level.group_batches[cluster->first_batch + i] = (uint16_t)(cluster->first_batch + i);
		split_level_group(level.group_batches + cluster->first_batch, cluster->batch_count, &group_count, maximum_groups);
		level.cluster_first_group[c] = (uint16_t)first_group;
		level.cluster_group_count[c] = (uint16_t)(group_count - first_group);
	}
	debugf("n64: level batches in %d groups\n", group_count);
}

/* the game's local players, before its level loads (load_model's tiers) */
void n64_render_set_players(int count)
{
	matrices_many_free();
	renderer.players = count;
}

__attribute__((cold)) int n64_render_load_level(const char *map_name, int low)
{
	char path[64];
	FILE *file = NULL;
	long size;

	n64_render_unload_level();
	n64_hud_release_spare();
	debugf("n64: loading level %s%s, %lu KB of heap left\n", map_name, low ? " (low)" : "", n64_heap_free() / 1024);
	if (low)
	{
		snprintf(path, sizeof(path), "rom:/levels/%s-low.lvl", map_name);
		file = open_direct(path);
	}
	if (!file)
	{
		snprintf(path, sizeof(path), "rom:/levels/%s.lvl", map_name);
		file = open_direct(path);
	}
	if (!file)
	{
		debugf("n64: no level geometry %s\n", path);
		return 0;
	}
	if (fseek(file, 0, SEEK_END) || (size = ftell(file)) < 0 || fseek(file, 0, SEEK_SET))
		n64_fatal("cannot seek native level geometry");
	struct level_header disk_header;
	if (size < (long)sizeof(disk_header) || fread(&disk_header, 1, sizeof(disk_header), file) != sizeof(disk_header) ||
		memcmp(disk_header.magic, "H64L", 4) || (disk_header.version != 4 && disk_header.version != 5) ||
		disk_header.vertices_offset < sizeof(disk_header) || disk_header.vertices_offset > (unsigned long)size ||
		disk_header.indices_offset > (unsigned long)size || disk_header.indices_size > (unsigned long)size - disk_header.indices_offset)
		n64_fatal("invalid native level geometry header");
	if (!file_span(disk_header.vertices_offset, disk_header.textures_offset, disk_header.texture_count, sizeof(struct level_texture)) ||
		!file_span(disk_header.vertices_offset, disk_header.materials_offset, disk_header.material_count, sizeof(struct level_material)) ||
		!file_span(disk_header.vertices_offset, disk_header.clusters_offset, disk_header.cluster_count, sizeof(struct level_cluster)) ||
		!file_span(disk_header.vertices_offset, disk_header.batches_offset, disk_header.batch_count, sizeof(struct level_batch)) ||
		!file_span(disk_header.vertices_offset, disk_header.owners_offset, disk_header.owner_total, sizeof(uint16_t)) ||
		!file_span((unsigned long)size, disk_header.vertices_offset, disk_header.vertices_size, 1))
		n64_fatal("invalid native level table ranges");
	/* Campaign v5 keeps upstream's chunk cache. Multiplayer v4 keeps the
	   reviewed PC 64KiB DMA cache only when the whole map would crowd heap. */
	int streamed = disk_header.version == 4 && (n64_heap_free() < 512 * 1024 || (unsigned long)size > n64_heap_free() - 512 * 1024);
	/* (where it would, the whole level goes in the end of the maps' home
	that the image leaves, if that has the room: none of the heap's) */
	uint8_t *held = streamed ? n64_map_held_take((unsigned long)size) : NULL;

	if (held)
		streamed = 0;
	unsigned long resident = streamed || disk_header.version == 5 ? disk_header.vertices_offset : (unsigned long)size;
	level.data = held ? held : memalign(16, resident);
	level.data_held = held != NULL;
	if (!level.data) n64_fatal("no memory for native level tables");
	if (fseek(file, 0, SEEK_SET) || fread(level.data, 1, resident, file) != resident) n64_fatal("short native level geometry read");
	/* the RSP reads the vertices by DMA */
	data_cache_hit_writeback_invalidate(level.data, resident);

	level.header = (struct level_header *)level.data;
	level.uv_shift = level.header->textures_offset < sizeof(struct level_header) ? 0 : level.header->uv_shift;
	if (level.header->version == 5)
	{
		if (!file_span(resident, level.header->stream_offset, 1, 4) ||
			!file_span(resident, level.header->stream_offset + 4, level.header->cluster_count, sizeof(struct level_cluster_chunks)))
			n64_fatal("invalid native campaign stream table");
		uint8_t *stream = level.data + level.header->stream_offset;

		level.stream = file;
		level.chunk_count = (int)*(uint32_t *)stream;
		level.cluster_chunks = (struct level_cluster_chunks *)(stream + 4);
		level.chunks = (struct level_chunk *)(stream + 4 + level.header->cluster_count * sizeof(struct level_cluster_chunks));
		unsigned long chunk_offset = level.header->stream_offset + 4 + level.header->cluster_count * sizeof(struct level_cluster_chunks);
		if (level.chunk_count < 0 || level.chunk_count > INT16_MAX ||
			!file_span(resident, chunk_offset, level.chunk_count, sizeof(struct level_chunk)))
			n64_fatal("invalid native campaign chunks");
		level.resident = calloc(level.chunk_count ? level.chunk_count : 1, sizeof(uint8_t *));
		level.resident_drawn = calloc(level.chunk_count ? level.chunk_count : 1, sizeof(unsigned long));
		level.batch_chunk = malloc((level.header->batch_count ? level.header->batch_count : 1) * sizeof(uint16_t));
		level.chunk_slot = malloc((level.chunk_count ? level.chunk_count : 1) * sizeof(int16_t));
		if (!level.resident || !level.resident_drawn || !level.batch_chunk || !level.chunk_slot)
			n64_fatal("no memory for campaign chunk tables");
		for (int k = 0; k < level.chunk_count; k++)
		{
			if (!file_span(level.header->vertices_size, level.chunks[k].vertex_offset, level.chunks[k].vertex_size, 1) ||
				!file_span(level.header->indices_size, level.chunks[k].index_offset, level.chunks[k].index_size, 1) ||
				level.chunks[k].first_batch + level.chunks[k].batch_count > level.header->batch_count ||
				level.chunks[k].vertex_size > ULONG_MAX - level.chunks[k].index_size - 15)
				n64_fatal("invalid native campaign chunk range");
			unsigned long chunk_size = level.chunks[k].vertex_size + level.chunks[k].index_size;

			if (chunk_size > level.slot_size)
				level.slot_size = chunk_size;
			level.chunk_slot[k] = -1;
		}
		/* the chunks' memory, before the models' cache can have it: as many
		slots as LEVEL_CACHE_BYTES holds, fewer if the heap has not got them
		(the model cache took what was free past its margin, and the chunks
		that found no room were never drawn: whole parts of a30 missing) */
		level.slot_size = (level.slot_size + 15) & ~15UL;
		for (level.slot_count = level.slot_size ? (int)(LEVEL_CACHE_BYTES / level.slot_size) : 0;
			level.slot_count >= 8; level.slot_count -= 4)
		{
			if (n64_heap_has(level.slot_count * level.slot_size + LEVEL_HEAP_MARGIN) &&
				(level.slots = memalign(16, level.slot_count * level.slot_size)) != NULL)
				break;
		}
		if (!level.slots)
			level.slot_count = 0;
		level.slot_chunk = malloc((level.slot_count ? level.slot_count : 1) * sizeof(int16_t));
		if (!level.slot_chunk) n64_fatal("no memory for campaign slot table");
		for (int i = 0; i < level.slot_count; i++)
			level.slot_chunk[i] = -1;
		debugf("n64: level streamed: %d chunks, %d slots of %lu bytes\n", level.chunk_count, level.slot_count,
			level.slot_size);
	}
	else
		fclose(file);
	/* (its terrain's tiles: before the models' cache takes the heap) */
	load_tiles(path);
	level.textures = (struct level_texture *)(level.data + level.header->textures_offset);
	level.materials = (struct level_material *)(level.data + level.header->materials_offset);
	level.clusters = (struct level_cluster *)(level.data + level.header->clusters_offset);
	level.owners = (uint16_t *)(level.data + level.header->owners_offset);
	level.batches = (struct level_batch *)(level.data + level.header->batches_offset);
	/* (the sliding textures' rates follow the batches) */
	level.slides = NULL;
	if (level.header->slide_count)
	{
		unsigned long slides_offset = level.header->batches_offset +
			(unsigned long)level.header->batch_count * sizeof(struct level_batch);

		if (!file_span(level.header->vertices_offset, slides_offset, level.header->slide_count, sizeof(struct texture_slide)))
			n64_fatal("invalid native level slide table");
		level.slides = (struct texture_slide *)(level.data + slides_offset);
	}
	if (level.stream)
	{
		memset(level.batch_chunk, 0xff, level.header->batch_count * sizeof(uint16_t));
		for (int k = 0; k < level.chunk_count; k++)
		{
			for (int b = level.chunks[k].first_batch; b < level.chunks[k].first_batch + level.chunks[k].batch_count; b++)
				level.batch_chunk[b] = (uint16_t)k;
		}
		for (int b = 0; b < level.header->batch_count; b++)
			if (level.batch_chunk[b] == UINT16_MAX) n64_fatal("unmapped native campaign batch");
	}
	else if (streamed)
	{
		level.geometry_rom = dfs_rom_addr(path + 5);
		level.geometry_cache = memalign(16, GEOMETRY_CACHE_BYTES);
		level.geometry_offsets = malloc(level.header->batch_count * sizeof(uint32_t));
		level.index_sizes = malloc(level.header->batch_count * sizeof(uint32_t));
		if (!level.geometry_rom || !level.geometry_cache || !level.geometry_offsets || !level.index_sizes)
			n64_fatal("no memory for the native geometry stream cache");
		memset(level.geometry_offsets, 0xff, level.header->batch_count * sizeof(uint32_t));
		for (int b = 0; b < level.header->batch_count; b++)
		{
			unsigned long next = b + 1 < level.header->batch_count ? level.batches[b + 1].index_offset : level.header->indices_size;
			if (next <= level.batches[b].index_offset || next > level.header->indices_size)
				n64_fatal("invalid native level strip order");
			level.index_sizes[b] = next - level.batches[b].index_offset;
		}
		debugf("n64: level geometry streamed: %lu KB tables, 64 KB cache\n", resident / 1024);
	}
	else
	{
		if (level.data_held)
			debugf("n64: level geometry whole in the maps' home: %lu KB\n", resident / 1024);
		level.vertices = (T3DVertPacked *)(level.data + level.header->vertices_offset);
		level.indices = level.data + level.header->indices_offset;
	}
	level.visible = malloc(level.header->batch_count * sizeof(uint16_t));
	level.sorted = malloc(level.header->batch_count * sizeof(uint16_t));
	/* (and the materials' order behind them) */
	level.material_starts = malloc((2 * level.header->material_count + 1) * sizeof(uint16_t));
	if (!level.visible || !level.sorted || !level.material_starts)
		n64_fatal("no memory for native level draw tables");
	/* (the level file in ROM: a mark's look at its panels, mark_on_batch) */
	level.rom = dfs_rom_addr(path + 5);
	link_nearer_materials();
	order_level_materials();
	/* (a streamed level is culled by its chunks instead) */
	if (!level.stream)
		build_level_groups();
	/* (its check is of the strips as they are in the file) */
	load_level_sight(path);
	/* the strips' indices made into tiny3d's vertex cache addresses, once
	(the RSP reads them by DMA: written back after) -- recorded blocks of
	the triangles cost Sidewinder 275 KB, the indices ~40 */
	for (int b = 0; b < level.header->batch_count && !level.stream && !streamed; b++)
	{
		unsigned long start = level.batches[b].index_offset;
		unsigned long end = b + 1 < level.header->batch_count ? level.batches[b + 1].index_offset : level.header->indices_size;
		if (end <= start || end > level.header->indices_size || !convert_level_strips(level.indices + start, end - start))
			n64_fatal("invalid resident level strip");
	}
	if (!level.stream && !streamed) data_cache_hit_writeback(level.indices, level.header->indices_size);
	debugf("n64: level strips ready, %lu KB of heap left\n", n64_heap_free() / 1024);
	load_level_horizon(path);
	glass_load(map_name);
	level.sprites = calloc(level.header->texture_count ? level.header->texture_count : 1, sizeof(sprite_t *));
	if (!level.sprites) n64_fatal("no memory for native level texture table");
	for (int i = 0; i < level.header->texture_count; i++)
	{
		snprintf(path, sizeof(path), "rom:/tex/%.24s.sprite", level.textures[i].name);
		level.sprites[i] = sprite_load(path);
	}
#if LEVEL_MISTS
	find_mist();
#endif
	/* the objects' models (with low, their lighter set): the set made with
	the view models' quality first, the plain one if there is none */
	{
		char name[48];

		/* (port.json flag "debug_view_model=<0-2>": the quality without
		the menu) */
		if (n64_debug_text("debug_view_model", name, sizeof(name)))
			n64_render_set_view_model_quality(atoi(name));
		if (view_model_quality)
		{
			snprintf(name, sizeof(name), "%s%s-fp%d", map_name, low ? "-low" : "", view_model_quality);
			load_models(name);
		}
		if (!models.data)
		{
			snprintf(name, sizeof(name), "%s%s", map_name, low ? "-low" : "");
			load_models(name);
		}
		if (!models.data)
			load_models(map_name);
	}
	standin_load(map_name);
	/* (its sky once the display is settled: space_sky_load_pending) */
	snprintf(space.pending, sizeof(space.pending), "%s", map_name);
	flare_veins_update();
	debugf("n64: level %s: %d clusters, %d batches, %lu KB, %lu KB of heap left\n", map_name,
		level.header->cluster_count, level.header->batch_count, (unsigned long)size / 1024,
		n64_heap_free() / 1024);
	return 1;
}

/* the tinted palettes made this frame (use_setup) */
static int palette_count;

/* the frame's z-buffer (the one attached with its colour buffer) */
static const surface_t *frame_zbuf;

static int debug_rdpq_logging;

static void debug_rdpq_mark(const char *what)
{
	if (debug_rdpq_logging)
		rdpq_debug_log_msg(what);
}

/* After a SYNC_FULL (rdpq_detach, rdpq_fence) the RSP holds back the RDP
commands that follow it, and the next block's buffer switch
(RSPQCmd_RdpSetBuffer) lets them go as soon as DP_STATUS_BUSY drops. On
consoles that came too soon: the crash screens of GitHub issues 6, 7, 11,
13 and 14 show the RDP stopped right after a SYNC_FULL, before its first
held command, with the next block's buffer pending -- the RDP hang
libdragon's SYNC_FULL handling is there to avoid. In a frame, this
renderer's SYNC_FULLs are its end (rdpq_detach_show) and the fences of
rspq_wait (its depth resets have none: clear_depth). rspq's TEST_WRITE_STATUS
(RSPQ_CMD_TEST_WRITE_STATUS, rspq_internal.h) makes the RSP wait until the
CPU has taken the SYNC_FULL's interrupt, as libdragon's own SYNC_FULL
command waits for the one before it. Emulators do not hang there */
#define RSPQ_CMD_TEST_WRITE_STATUS 0x08

void n64_render_wait_sync_full(void)
{
	rspq_write(0, RSPQ_CMD_TEST_WRITE_STATUS, 0, SP_STATUS_SIG_RDPSYNCFULL);
}

/* The depth reset where the RDP is drawing: a fill of the z-buffer, held
to the scissor (the whole screen at the frame's start, a view for its
first-person weapon). tiny3d's t3d_screen_clear_depth (rdpq_clear_z)
cleared the whole buffer with the RSP after an RDP fence -- the RSP waited
for the RDP to finish all it had been given first, and again in each view's
first person: four stalls and four full-screen clears a frame with four
views. The fill comes after what was drawn before it in the RDP's own
order, and needs no fence. Nor a SYNC_FULL: only the RDP writes and reads
the z-buffer here, and in its own order. A SYNC_PIPE before each change of
its target -- to the z-buffer as the colour image for the fill, and back
to the frame's colour image -- lets the primitive before it finish first,
as an N64 display list clears its z-buffer. The attach and detach this
used ended with a SYNC_FULL and the RSP's wait after it
(n64_render_wait_sync_full): one at the frame's start and one in each
view's first person, besides the frame's end, each followed by a restart
of the RDP, where its stops on the N64 were seen. The z image stays the
frame's z-buffer: a fill neither reads nor writes it.

A view narrower than the picture (the one- and two-view layouts' views are
full width) resets its depth with a 1-cycle rectangle instead (narrow). This
is a temporary workaround: one N64-compatible system (not the N64, where
these fills are exact) writes fill-mode rectangles whose scissor starts
mid-line past their scissor, each line running on into the next one (and,
in the bottom-right view, past the z-buffer's end). 1-cycle drawing under
the same scissor stays inside it. The colour is the fill's 0xFFFC, as PRIM;
the 16-bit image's last bit is the coverage, which a full rectangle sets, so
the z-buffer holds 0xFFFD: the same maximum depth (every z mode passes or
fails against it as before), with a delta-z of 2^7 that widens the RDP's
coverage-blend window ("farther": z + 8 x delta-z >= stored z) only to about
1,000 below the maximum, which no first-person fragment reaches. No dither,
blending, z test or z write; the view's scissor, as before. The cloaked and
glowing models set PRIM in their modes: the caller forgets the cached model
mode and opacity after it. */
static void clear_depth(int narrow)
{
	uint32_t old_config;

	if (!frame_zbuf)
	{
		t3d_screen_clear_depth();
		n64_render_wait_sync_full();
		return;
	}
	debug_rdpq_mark("clear_depth");
	old_config = rdpq_config_disable(RDPQ_CFG_AUTOSCISSOR);
	rdpq_sync_pipe();
	rdpq_set_color_image(frame_zbuf);
	rdpq_mode_push();
	if (narrow)
	{
		rdpq_set_other_modes_raw(SOM_CYCLE_1 | SOM_RGBDITHER_NONE | SOM_ALPHADITHER_NONE | SOM_COVERAGE_DEST_ZAP);
		rdpq_set_combiner_raw(RDPQ_COMBINER_FLAT);
		rdpq_set_prim_color(color_from_packed16(0xFFFC));
	}
	else
		rdpq_set_mode_fill(color_from_packed16(0xFFFC));
	rdpq_fill_rectangle(0, 0, frame_zbuf->width, frame_zbuf->height);
	rdpq_sync_pipe();
	rdpq_mode_pop();
	/* (the frame's colour image, as rdpq_detach set it again; and the RSP
	woken for what is queued, as rdpq_detach did) */
	rdpq_set_color_image(rdpq_get_attached());
	rdpq_config_set(old_config);
	rspq_flush();
}

/* The menu's next display buffer, the mixer fed during the wait. With two
buffers the CPU waits here until the frame before is shown (the RDP's
drawing, and the 640x480 display's fields shown in pairs). The menu fed the
mixer only twice a frame, close together (n64_render_view,
n64_render_frame_end). A feed queues at most two buffers in practice at
SOUND QUALITY CLEAN (mixer_try_play stops while the RSP mixes the ones
before) and one at CRUNCHY (three buffers, all but one filled): at most
92.9 ms of music a frame at either rate.
In the emulator (ares), with each frame held to stand in for the N64's
frame time, frames of six fields (100.1 ms NTSC) in a row ran dry for about
7 ms each (an estimate). A heavier title scene with the setup page can
take frames to six fields. Now the mixer is also fed during
the wait, whenever the audio queue has a buffer free; a display buffer
free at once takes no feed. display_get waits in the same kind of spin:
its kirq_wait returns at once without the kernel. The game's frames take
display_get as before */
static surface_t *menu_display_get(void)
{
	surface_t *surface = NULL;

	RSP_WAIT_LOOP(200)
	{
		if ((surface = display_try_get()))
			break;
		if (audio_get_queued_buffers() < audio_get_num_buffers())
			n64_sound_poll();
	}
	return surface;
}

/* the frame shows no world (n64_render_set_blank, before the frame begins;
until its end): black, and its views draw no sky, level or marks */
static int blank_frame;

void n64_render_set_blank(int blank)
{
	blank_frame = blank != 0;
}

int n64_render_is_blank(void)
{
	return blank_frame;
}

void n64_render_frame_begin(void)
{
	unsigned long before_display = TICKS_READ();

	renderer.chunky = renderer.want_chunky;
	renderer.unstretched = 0;
	/* the uncached blocks' reserve, if a block took it: room made for it
	(the model cache drops what it must) and taken again */
	if (n64_uncached_reserve_missing() && display_mode != DISPLAY_MENU)
	{
		n64_render_make_room(n64_uncached_reserve_bytes(), 1);
		if (n64_uncached_reserve_take())
			debugf("n64: the uncached blocks' reserve was spent (%d so far), taken again\n",
				n64_uncached_reserve_spent());
	}
	if ((want_high_detail || want_hud_detail) && display_mode == DISPLAY_GAME && !tried_high_detail && level.data)
	{
		try_high_detail();
		/* (the loading screen, where the display was made again, drawn once
		more into the new one -- from its z-buffer -- so that the screen is
		not black while this first frame is drawn: n64_loading.c) */
		n64_loading_map_open();
	}
	/* (and gone before the frame clears the z-buffer it is in) */
	n64_loading_end();
	if (hud3d.buffer)
	{
		/* (the HUD at 640x240: the 3D into hud3d first, and the display's
		buffer taken only for the HUD, hud_display_phase -- with two
		buffers, the last frame still waiting to be shown while this one's
		3D is drawn) */
		hud_display = NULL;
		renderer.surface = &hud3d;
		screen_width = hud3d.width;
		screen_height = hud3d.height;
		hud_on_display = 0;
		hud_views_doubled = 0;
		if (renderer.view_total != hud_cleared_views)
			hud_clear_frames = 2;
		hud_cleared_views = renderer.view_total;
	}
	else if (display_mode == DISPLAY_MENU)
		renderer.surface = menu_display_get();
	else
		renderer.surface = display_get();
	if (display_mode == DISPLAY_MENU)
		menu_pace_begin();
	render_wait_us = TICKS_TO_US(TICKS_READ() - before_display);
	render_start_ticks = TICKS_READ();
	frame_zbuf = menu_zbuf.buffer ? &menu_zbuf :
		(display_mode == DISPLAY_GAME || hud3d.buffer) && game_zbuf.buffer ? &game_zbuf : display_get_zbuf();
	/* (a z-buffer without memory is one at address 0, over the code: stop
	and say so instead) */
	if (!frame_zbuf || !frame_zbuf->buffer)
	{
		char pieces[200], message[300];
		unsigned long largest = n64_heap_describe(pieces, sizeof(pieces));

		snprintf(message, sizeof(message), "no memory for the z-buffer: %lu KB free, largest %lu KB; %s",
			n64_heap_free() / 1024, largest / 1024, pieces);
		n64_fatal(message);
	}
	/* (the hills given back for a display that then found no pieces: again,
	now that the one before is back, with its z-buffer) */
	if (display_hills && !level.horizon && display_mode == DISPLAY_GAME)
		load_level_horizon(NULL);
	display_hills = 0;
	/* (the map's display and level made, and the frame's z-buffer -- made
	when first asked for: the bytes the converter left out of its image
	are the heap's) */
	if (level.data && display_mode != DISPLAY_MENU && (tried_high_detail || !(want_high_detail || want_hud_detail)))
	{
		n64_map_give_back();
		space_sky_load_pending();
	}
	if (debug_rdpq_log_frame)
	{
		/* (rdpq_debug_log counts: on once, off once) */
		int logging = renderer.frame_index + 1 - debug_rdpq_log_frame < 2;

		if (logging != debug_rdpq_logging)
			rdpq_debug_log(logging);
		debug_rdpq_logging = logging;
	}
	rdpq_attach(renderer.surface, frame_zbuf);
	debug_rdpq_mark("frame begin");
	t3d_frame_start();
	/* past the draw distance: the fog's colour -- left out where the views
	cover the picture and each view's sky writes every pixel of it: the
	space sky's stars, or (one and two views) the sky gradient or an open
	map's sky, with its fill below the horizon (the clear's fill costs the RDP 0.7 to 1.2 ms a frame
	on the N64). Elsewhere nothing is known to write every pixel (the level
	ends at the draw distance): the clear stays */
	{
		int full_width = 0, tiled = display_mode != DISPLAY_MENU && views_tile_picture(&full_width);

		renderer.clear_left_out = blank_frame || !tiled ? 0 : space_sky_covers() ? CLEAR_BY_SPACE :
			full_width && renderer.fog && (sky_set || open_sky_shown()) ? CLEAR_BY_GRADIENT : 0;
	}
	renderer.view_bounds_count = 0;
	if (!renderer.clear_left_out)
		t3d_screen_clear_color(blank_frame ? RGBA32(0, 0, 0, 0xFF) : renderer.fog ? renderer.fog_color :
			renderer.clear_color);
	clear_depth(0);
	renderer.view_count = 0;
	renderer.frame_index++;
	level.stream_reads_this_frame = 0;
	level.stream_waited = level.stream_waiting;
	level.stream_waiting = 0;
	tiles.reads_this_frame = 0;
	models.missing_last = models.missing;
	models.missing = 0;
	/* (the heap looked at now and then: it takes a while) */
	if (horizon_bytes() && (renderer.horizon_unwanted || (!(renderer.frame_index & 15) && n64_heap_free() < HILLS_MODEL_HEAP_MARGIN)))
		hills_leave();
	renderer.horizon_unwanted = 0;
	tiles.big_drawn_last = tiles.big_drawn;
	tiles.waiting_last = tiles.waiting;
	tiles.big_drawn = tiles.waiting = 0;
	/* (a frame that filled most of its room: bigger blocks for the next, where
	the heap has them) */
	int crowded = renderer.matrix_count > MATRICES_PER_FRAME * 3 / 4 && display_mode != DISPLAY_MENU;

	renderer.matrix_count = 0;
	renderer.body_matrices_last = renderer.body_matrices;
	renderer.body_matrices = 0;
	if (crowded)
		n64_render_many_players();
	palette_count = 0;
#ifdef HALO_N64_CUSTOM_MAPS
	/* the view models first, before the world's take the heap -- after the
	HUD's critical sprites (view_models_give_way) */
	if (models.header && models.loaded && display_mode == DISPLAY_GAME)
	{
		view_models_give_way();
		for (int i = 0; i < models.header->model_count; i++)
		{
			if (first_person_model(i))
				load_model(i, N64_TIER_FIRST_PERSON, 0);
		}
	}
#endif
}

/* (once a material and level: the PC Expansion's program, short of room, has
it built for size) */
#ifdef HALO_N64_PC_EXPANSION
__attribute__((cold))
#endif
static void record_material(int index);

/* An object drawn moved as a whole (a body between its poses): its nodes'
matrices are as the game keeps them, and its motion is one matrix more, just
before them, which flush_draws puts under them on the RSP's stack. This bit
in the pointer to the nodes' matrices says so (a matrix starts at 8 bytes) */
#define MATRICES_MOVED 1u

static inline int matrices_moved(const T3DMat4FP *matrices)
{
	return ((uintptr_t)matrices & MATRICES_MOVED) != 0;
}

static inline T3DMat4FP *matrices_at(T3DMat4FP *matrices)
{
	return (T3DMat4FP *)((uintptr_t)matrices & ~(uintptr_t)MATRICES_MOVED);
}

#if MIST_ON_FEET
/* the bodies that stand in the ground mist in the current view, noted as they
are drawn (render_object) for draw_mist_feet: a body's matrices as it is drawn
with them, MATRICES_MOVED or not, how far away it is (squared), and its place
near a nearer panel (object_nearer_layer). room: for how many, 0 where none is
to be noted.
Their feet and shins as mist_feet_record made them of their model (its tag
index; -1: none yet): each leg's block, or NULL; its foot's node, and how high
that is over the floor in a body at rest */
#define MAXIMUM_FEET 24
static struct
{
	short count, room;
	int model;
	short nodes[2];
	float rest[2];
	rspq_block_t *mode, *legs[2];
	T3DVertPacked *corners;
	struct mist_body
	{
		T3DMat4FP *matrices;
		float distance_squared;
		int layer;
	} at[MAXIMUM_FEET];
} feet;
#endif

#if LEVEL_MISTS
/* a level's material that is its floor in a mist */
#define MIST_FLOOR(material) (level.mist_material >= 0 && !debug_untextured && MATERIAL_MISTY((material)->flags) && \
	((material)->flags & MATERIAL_SLIDE))

/* The mist on a floor. Halo's is the same everywhere on it and stands still;
near the eye there is none. Here its share is a soft pattern that drifts, and
that moves with the eye by MIST_MOVES of the eye's way, as a layer over the
floor does (0.1 over it for a player who stands there, 0.2 for one on the next
floor): so it reads as mist and not as paint. All in the floor's own two
cycles: no pixel more. The same share from every height: a share that became
less with the height would move the pattern by the eye's whole way from the
level's zero times that change, and the mist would rush in every jump. So the
pattern's place goes by the eye's and the game's tick alone: it stands still
in a pause, and one view of one match is one picture */
#define MIST_MOVES 0.2f
/* its drift, world units a second (30 ticks, n64_view.tick), and how much of
it across */
#define MIST_DRIFT 0.2f
#define MIST_DRIFT_ACROSS 0.45f
/* the pattern's texels in a world unit, and how many steps coarser they are
than the grain's (level_mist.py PATTERN_STEP; Halo's floor repeats its 64
texels 0.885 times in a unit) */
#define MIST_TEXELS 7.08f
#define MIST_STEP 3
/* how many steps finer than the grain's texels the floor's coordinates are
(level_mist.py FINER) */
#define MIST_FINER 1
/* its share at the player's feet: more than Halo's there, so that the floor
near the eye is not another one than the floor around it */
#define MIST_NEAR 0.38f

/* The floor's material: its colour (texel x light: the light doubled on the
vertices), then toward the mist's by the share: the pattern's texel (TILE1),
MIST_NEAR near the eye. Between the two goes the grain's (TILE0) LOD fraction,
as for the tiled terrain's detail (record_material). It goes by the
coordinates, so with MIST_FINER 0 is where one of its texels covers two pixels
or more, 1 where it covers one: about 1.1 and 1.6 units from a player's eye */
static void record_mist_floor(const struct level_material *material)
{
	surface_t grain = sprite_get_pixels(level.sprites[material->texture]);
	surface_t pattern = sprite_get_pixels(level.sprites[material->texture + 1]);
	rdpq_texparms_t parms = {.s.repeats = REPEAT_INFINITE, .t.repeats = REPEAT_INFINITE};
	const uint8_t *mist = level.header->mist;

	rdpq_sync_pipe();
	rdpq_sync_tile();
	rdpq_mode_begin();
	rdpq_set_mode_standard();
	rdpq_mode_zbuf(true, true);
	rdpq_mode_persp(true);
	rdpq_mode_filter(FILTER_BILINEAR);
	rdpq_mode_dithering(DITHER_SQUARE_SQUARE);
	rdpq_mode_combiner(RDPQ_COMBINER2((TEX0, 0, SHADE, 0), (TEX1, PRIM, LOD_FRAC, PRIM),
		(PRIM, COMBINED, COMBINED_ALPHA, COMBINED), (0, 0, 0, 1)));
	rdpq_mode_mipmap(MIPMAP_NONE, 0);
	__rdpq_mode_change_som(SOMX_NUMLODS_MASK, 1ULL << SOMX_NUMLODS_SHIFT);
	if (want_antialias)
		rdpq_mode_antialias(AA_STANDARD);
	rdpq_mode_end();
	rdpq_set_prim_color(RGBA32(mist[0], mist[1], mist[2], (int)(255.f * MIST_NEAR)));
	rdpq_tex_multi_begin();
	parms.s.scale_log = parms.t.scale_log = MIST_FINER;
	rdpq_tex_upload(TILE0, &grain, &parms);
	parms.s.scale_log = parms.t.scale_log = MIST_FINER + MIST_STEP;
	rdpq_tex_upload(TILE1, &pattern, &parms);
	rdpq_tex_multi_end();
	t3d_state_set_drawflags(T3D_FLAG_SHADED | T3D_FLAG_DEPTH | T3D_FLAG_TEXTURED |
		(debug_cull_front ? T3D_FLAG_CULL_FRONT : T3D_FLAG_CULL_BACK));
}

static void slide_mist(const struct level_material *material)
{
	/* the tile's origin in its 10.2 fixed point, with 16 bits more. Its sides
	are powers of two, so the drift goes on for ever without a jump: what
	leaves the 32 bits is whole patterns */
	const float unit = 4.f * MIST_TEXELS * 65536.f;
	const uint32_t drift_s = (uint32_t)(MIST_DRIFT / 30.f * unit + 0.5f);
	const uint32_t drift_t = (uint32_t)(MIST_DRIFT / 30.f * MIST_DRIFT_ACROSS * unit + 0.5f);
	int width = level.textures[material->texture + 1].width * 4, height = level.textures[material->texture + 1].height * 4;
	uint32_t tick = (uint32_t)renderer.tick;
	int s = (int)((-(uint32_t)(int32_t)(renderer.eye[0] * (MIST_MOVES * unit)) - tick * drift_s) >> 16) & (width - 1);
	int t = (int)(((uint32_t)(int32_t)(renderer.eye[1] * (MIST_MOVES * unit)) + tick * drift_t) >> 16) & (height - 1);

	rdpq_set_tile_size_fx(TILE1, s, t, s + width, t + height);
}

/* the fog blend for the materials in the mist (their vertices' own alpha),
and back */
static void set_mist_fog(int misty)
{
	const uint8_t *mist = level.header->mist;

	if (renderer.fog)
		t3d_fog_set_enabled(!misty);
	rdpq_sync_pipe();
	rdpq_set_fog_color(misty ? RGBA32(mist[0], mist[1], mist[2], 255) : renderer.fog_color);
}
#endif

/* a sliding texture (MATERIAL_SLIDE) after its setup -- a material's or a
model batch's recorded block, which uploaded it with its tile (a shield's
noise: TILE1) at 0: the tile's origin at its rates (texture_slide, 1/32 texel
a second) times the time, within the texture (its repeats wrap it) */
__attribute__((cold, noinline))
static void slide_tile(rdpq_tile_t tile, const struct texture_slide *slides, int count, int texture, int width,
	int height)
{
	for (int i = 0; slides && i < count; i++)
	{
		if (slides[i].texture != texture)
			continue;
		/* (in 10.2 fixed point: 1/32 texel a second x 4 / 1000 a ms) */
		int64_t ms = (int64_t)(get_ticks() / (TICKS_PER_SECOND / 1000));
		int s = (int)((slides[i].s_rate * ms / 8000) % (width * 4));
		int t = (int)((slides[i].t_rate * ms / 8000) % (height * 4));

		if (s < 0)
			s += width * 4;
		if (t < 0)
			t += height * 4;
		/* (as rdpq_tex_upload sets it: the far corner a texture on) */
		rdpq_set_tile_size_fx(tile, s, t, s + width * 4, t + height * 4);
		return;
	}
}

/* (a level material's: its texture drawn, MATERIAL_SLIDE; a ground mist's
floor: the mist's pattern) */
__attribute__((cold, noinline))
static void slide_level_material(int index)
{
#if LEVEL_MISTS
	if (MIST_FLOOR(&level.materials[index]))
	{
		slide_mist(&level.materials[index]);
		return;
	}
#endif
	int texture = level.materials[index].texture;

	if (texture >= 0 && level.sprites[texture] && !debug_untextured)
		slide_tile(TILE0, level.slides, level.header->slide_count, texture, level.textures[texture].width,
			level.textures[texture].height);
}

/* how many steps coarser a level material's texture tiles are taken: its
texture coordinates are so many steps finer than 1/32 texel (tools/n64/level.py
material_shift). Not the tiled terrain's, whose detail goes by the RDP's level
of detail, nor the triangles' that are too wide */
static int material_tile_shift(const struct level_material *material)
{
	return material->flags & (MATERIAL_TILED | MATERIAL_COARSE_UV) ? 0 : level.uv_shift;
}

/* a material's mode and texture: recorded the first time it is used (the
CPU's work of working out the RDP's modes and texture upload, once) */
static void set_material(int index)
{
	int fog = renderer.fog != 0;

	if (!level.material_blocks[fog])
		level.material_blocks[fog] = calloc(level.header->material_count, sizeof(rspq_block_t *));
	if (!level.material_blocks[fog])
	{
		/* Same native commands without a recording when its table cannot
		   be allocated. Never dereference the failed allocation. */
		record_material(index);
		if (level.materials[index].flags & MATERIAL_SLIDE)
			slide_level_material(index);
		return;
	}
	if (!level.material_blocks[fog][index])
	{
		rspq_block_begin();
		record_material(index);
		level.material_blocks[fog][index] = rspq_block_end();
	}
	rspq_block_run(level.material_blocks[fog][index]);
	if (level.materials[index].flags & MATERIAL_SLIDE)
		slide_level_material(index);
}

/* a natural material's detail map over what its own pass drew (that pass
brightened by the overlay's mean, tools/n64/level.py): the framebuffer
darkened by the texel, its mipmaps interpolated; on the same triangles,
compared as decals; with the fog it fades to nothing with distance */
/* TERRAIN DETAIL (the SETTINGS page): how much of the natural terrain's
detail is drawn -- 0 full: the tiled ground's detail at every distance
(MATERIAL_TILED), the other detail maps' mipmaps down to 16x16
(detail_upload), and rock and earth's detail drawn over them
(record_overlay); 1 high: the tiled ground's detail faded out a few units
away, before it would shimmer; 2 medium: high without the overlays (a
second pass of every rock and earth batch); 3 low: no detail maps, the
ground's colour alone. (The modes kept for tracking down the black smudges
consoles showed on distant detailed ground -- every mipmap, no mipmaps --
went with the user's choice of these four: HISTORY.md, 13-15 October) */
enum { TERRAIN_FULL, TERRAIN_HIGH, TERRAIN_MEDIUM, TERRAIN_LOW };
static int terrain_detail;

void n64_render_set_terrain_detail(int mode)
{
	terrain_detail = mode >= 0 && mode <= TERRAIN_LOW ? mode : 0;
}

/* The detail maps are I4, 64x64, with mipmaps down to 4x4 (mksprite's BOX);
rdpq_sprite_upload uploads them all and has the RDP sample down to 8x8. Its
8x8 level has rows of 4 bytes, half a TMEM word (16 texels fill one): such a
level is loaded as I8 by LOAD_TILE into rows padded to the word, and that is
the one odd case on the path the smudges took -- far away, where the small
levels are sampled, never up close. The levels are uploaded here down to
smallest texels a side only, the RDP told of those alone; returns how many
(rdpq_mode_mipmap's count, the base level with them).
The RDP takes the level of detail from the coordinates as they are, before a
tile's shift: with coordinates shift steps finer (material_tile_shift) it takes
a level so many further on. So the first level has shift tiles more, of the same
texels in TMEM, and each level is drawn where it was */
#define DETAIL_SMALLEST 16

static int detail_upload(sprite_t *sprite, int smallest, int shift)
{
	rdpq_texparms_t parms = {.s = {.repeats = REPEAT_INFINITE, .scale_log = shift},
		.t = {.repeats = REPEAT_INFINITE, .scale_log = shift}};
	surface_t pixels = sprite_get_pixels(sprite);
	int levels = 1;

	rdpq_tex_multi_begin();
	rdpq_tex_upload(TILE0, &pixels, &parms);
	for (int i = 1; i < 8; i++)
	{
		pixels = sprite_get_lod_pixels(sprite, i);
		if (!pixels.buffer || pixels.width < smallest || pixels.height < smallest)
			break;
		for (; levels <= shift; levels++)
			rdpq_tex_reuse((rdpq_tile_t)((TILE0 + levels) & 7), &parms);
		parms.s.scale_log++;
		parms.t.scale_log++;
		rdpq_tex_upload((rdpq_tile_t)((TILE0 + levels) & 7), &pixels, &parms);
		levels++;
	}
	rdpq_tex_multi_end();
	return levels;
}

/* the mipmaps' blending for a detail map uploaded with this many levels
(detail_upload): none for one alone */
static void detail_mipmap(int levels)
{
	if (levels > 1)
		rdpq_mode_mipmap(MIPMAP_INTERPOLATE, levels);
	else
		rdpq_mode_mipmap(MIPMAP_NONE, 0);
}

static void record_overlay(struct level_material *material)
{
	rdpq_sync_pipe();
	rdpq_sync_tile();
	rdpq_mode_begin();
	rdpq_set_mode_standard();
	rdpq_mode_zbuf(true, false);
	rdpq_mode_zmode(ZMODE_DECAL);
	rdpq_mode_persp(true);
	rdpq_mode_filter(FILTER_BILINEAR);
	/* (no alpha dither: the darkening is the alpha) */
	rdpq_mode_dithering(DITHER_SQUARE_NONE);
	if (n64_debug_flag("debug_overlay_alpha"))
	{
		/* (measuring: the overlay's fog alpha drawn as grey) */
		rdpq_mode_combiner(RDPQ_COMBINER1((1, 0, SHADE_ALPHA, 0), (0, 0, 0, 1)));
	}
	else
	{
		/* The darkening as the most ordinary of blends: black over the
		framebuffer at an alpha of 1 - texel (rdpq's multiply blender: the
		framebuffer times the texel), faded out by the fog (the shade's
		alpha is its visibility, 1 near). Real consoles drew black smudges
		on this pass away from the eye that no emulator shows (ares,
		parallel-RDP); it was a formula of its own (the framebuffer as the
		blender's first input, times the alpha) in two cycles (the mipmaps
		blended): both gone, in case either was the console's trouble */
		if (renderer.fog)
			rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, 0), (1, TEX0, SHADE, 0)));
		else
			rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, 0), (1, TEX0, ENV, 0)));
		rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	}
	rdpq_mode_end();
	rdpq_set_env_color(RGBA32(0, 0, 0, 255));
	/* the levels down to 16x16, blended (two cycles, as rdpq does with a
	sprite's mipmaps); an overlay of 4 KB (the texture picker's) has none */
	detail_mipmap(detail_upload(level.sprites[material->texture], DETAIL_SMALLEST, material_tile_shift(material)));
	t3d_state_set_drawflags(T3D_FLAG_SHADED | T3D_FLAG_DEPTH | T3D_FLAG_TEXTURED |
		(debug_cull_front ? T3D_FLAG_CULL_FRONT : T3D_FLAG_CULL_BACK));
}

/* a material drawn with its batches' terrain tiles (bind_tile) */
static int material_tiled(const struct level_material *material)
{
	return (material->flags & MATERIAL_TILED) && tiles.data && material->texture >= 0 &&
		level.sprites[material->texture] && !debug_untextured;
}

/* what the combiner adds to a level material's texel (struct texture_slide),
of 255: 0 but for a grey texture stretched from its darkest texel. Its vertices
carry the light doubled */
static int material_offset(const struct level_material *material)
{
	for (int i = 0; material->flags & MATERIAL_DOUBLE && level.slides && i < level.header->slide_count; i++)
	{
		if (level.slides[i].texture == material->texture)
			return level.slides[i].offset;
	}
	return 0;
}

static void record_material(int index)
{
	struct level_material *material = &level.materials[index];
	int tiled = material_tiled(material);
	int textured = tiled || (material->texture >= 0 && level.sprites[material->texture] && !debug_untextured &&
		/* (TERRAIN DETAIL low: the terrain's colour alone) */
		!(terrain_detail == TERRAIN_LOW && (material->flags & MATERIAL_DETAIL)));
#ifdef HALO_N64_PC_EXPANSION
	/* a pit's mist (tools/n64/level_mist.py: an untextured material that says
	"detail", the level's first): without depth or the distance's fog, the
	level over it. Only Gephyrophobia has one */
	int mist = !(~material->flags & (MATERIAL_UNTEXTURED | MATERIAL_DETAIL));
#else
	enum { mist = 0 };
#endif
	int offset = material_offset(material);
	/* (the feet of what stands in a ground mist: always the fog's blend) */
	int fog = (renderer.fog || MATERIAL_MISTY(material->flags)) && !mist;

#if LEVEL_MISTS
	if (MIST_FLOOR(material))
	{
		record_mist_floor(material);
		return;
	}
#endif
	if (material->flags & MATERIAL_OVERLAY)
	{
		if (textured)
			record_overlay(material);
		return;
	}
	rdpq_sync_pipe();
	rdpq_sync_tile();
	rdpq_mode_begin();
	rdpq_set_mode_standard();
	rdpq_mode_zbuf(debug_fog_test != 4 && !mist, !mist);
	rdpq_mode_persp(true);
	rdpq_mode_filter(FILTER_BILINEAR);
	rdpq_mode_dithering(DITHER_SQUARE_SQUARE);
	/* (rdpq keeps the shade's alpha, the fog, out of the standard
	combiners' alpha) */
	rdpq_mode_fog(fog ? RDPQ_FOG_STANDARD : 0);
	/* Halo's environment shader doubles texture x light; the converter
	doubled the textures, so one combiner cycle does */
	if (material->flags & (MATERIAL_WATER | MATERIAL_BLEND))
	{
		/* water, a teleporter's field: the vertices' colour at a constant
		opacity (the shade's alpha is the fog); textured, both by the
		texel's (the falls' streaks, the field's noise in its colour) */
		/* (a field's: its vertices' colour toward ENV, white, by the texel's
		intensity -- paler where its noise is strong -- at the texel's alpha) */
		if (textured && (material->flags & MATERIAL_BLEND))
			rdpq_mode_combiner(RDPQ_COMBINER1((ENV, SHADE, TEX0, SHADE), (TEX0, 0, ENV, 0)));
		else if (textured)
			rdpq_mode_combiner(RDPQ_COMBINER1((TEX0, 0, SHADE, 0), (TEX0, 0, ENV, 0)));
		else
			rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, SHADE), (0, 0, 0, ENV)));
	}
	else if (tiled)
	{
		/* tiled terrain: the batch's tile (TILE1, bind_tile: colour x
		light) x (0.5 + detail), the detail's texel (TILE0) faded to grey,
		0.5, by the LOD fraction: 0 where a detail texel covers a pixel or
		more, 1 where two share one. There are no mipmaps -- the RDP works
		the fraction out for a combiner that asks for it all the same, and
		with the triangles' max level 1 it rises once, over that octave
		(further on the detail would only shimmer): TERRAIN DETAIL high and
		medium. Full: the detail at every distance; low: the tile alone */
		if (terrain_detail == TERRAIN_LOW)
			rdpq_mode_combiner(RDPQ_COMBINER2((0, 0, 0, 0), (0, 0, 0, 1), (0, 0, 0, TEX1), (0, 0, 0, 1)));
		else if (terrain_detail == TERRAIN_FULL)
			rdpq_mode_combiner(RDPQ_COMBINER2((0, 0, 0, TEX0), (0, 0, 0, 1),
				(COMBINED, ENV, TEX1, TEX1), (0, 0, 0, 1)));
		else
			rdpq_mode_combiner(RDPQ_COMBINER2((ENV, TEX0, LOD_FRAC, TEX0), (0, 0, 0, 1),
				(COMBINED, ENV, TEX1, TEX1), (0, 0, 0, 1)));
		rdpq_mode_mipmap(MIPMAP_NONE, 0);
		if (terrain_detail == TERRAIN_HIGH || terrain_detail == TERRAIN_MEDIUM)
			__rdpq_mode_change_som(SOMX_NUMLODS_MASK, 1ULL << SOMX_NUMLODS_SHIFT);
	}
	else if (textured && (material->flags & MATERIAL_DETAIL))
	{
		/* terrain: light x (0.5 + detail), the detail map's mipmaps
		interpolated by rdpq in a first pass (they fade to grey in the
		distance) */
		rdpq_mode_combiner(RDPQ_COMBINER1((TEX0, ENV, SHADE, SHADE), (0, 0, 0, 1)));
	}
	else if (textured && offset)
		/* (light x (texel + offset): the offset in PRIM) */
		rdpq_mode_combiner(RDPQ_COMBINER2((TEX0, 0, SHADE, 0), (0, 0, 0, TEX0),
			(SHADE, 0, PRIM, COMBINED), (0, 0, 0, COMBINED)));
	else if (textured && (material->flags & MATERIAL_DOUBLE))
		rdpq_mode_combiner(RDPQ_COMBINER2((TEX0, 0, SHADE, 0), (0, 0, 0, TEX0),
			(COMBINED, 0, ENV, COMBINED), (0, 0, 0, COMBINED)));
	else if (textured && LEVEL_DECAL_ADD(material->flags))
		/* (an added decal: the vertices' colour at the texture's coverage) */
		rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, SHADE), (0, 0, 0, TEX0)));
	else if (textured)
		rdpq_mode_combiner(RDPQ_COMBINER_TEX_SHADE);
	else
		rdpq_mode_combiner(RDPQ_COMBINER_SHADE);
	if (material->flags & MATERIAL_TRANSPARENT)
	{
		rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
		rdpq_mode_zbuf(true, false);
	}
	else if (material->flags & MATERIAL_ALPHA_TEST)
	{
		rdpq_mode_alphacompare(128);
	}
	/* The fog in the blender's first pass. In two cycles (a detail map's
	mipmaps, the doubling combiner) rdpq put it in the second, alone, and
	there a console reads the shade's alpha -- the fog -- of the next pixel
	(libdragon's validator: a hardware bug no emulator shows; these are the
	materials real consoles smudged). With a second pass of its own -- the
	colour as it comes, in x 0 + in x 1 (in x a + in x (1 - a) encodes as
	all zeros, which rdpq_mode_blender takes for no blender) -- rdpq keeps the
	fog in the first. (Only where it is two cycles anyway: fog and a
	blender together are two cycles) */
	/* (Settings: ANTI-ALIASING, on the opaque surfaces: the blender's second
	step is then the anti-aliasing's, the fog kept in the first, so the
	pass-through below is not needed. Not a pit's mist: it has no depth to
	tell its edges by, and the level covers them) */
	int antialias = want_antialias && !mist && !(material->flags & (MATERIAL_TRANSPARENT | MATERIAL_WATER));

	if (antialias)
		rdpq_mode_antialias(AA_STANDARD);
	else if (fog && textured && !(material->flags & MATERIAL_TRANSPARENT) &&
		(material->flags & (MATERIAL_DOUBLE | MATERIAL_DETAIL)))
		rdpq_mode_blender(RDPQ_BLENDER((IN_RGB, ZERO, IN_RGB, ONE)));
	rdpq_mode_end();
	if (material->flags & (MATERIAL_WATER | MATERIAL_BLEND))
		rdpq_set_env_color(RGBA32(255, 255, 255, material->flags & MATERIAL_FALLS ? FALLS_ALPHA :
			material->flags & MATERIAL_BLEND ? (textured ? ENERGY_ALPHA : GLOW_ALPHA) : WATER_ALPHA));
	else if (textured && (material->flags & MATERIAL_DETAIL))
		rdpq_set_env_color(RGBA32(128, 128, 128, 255));
	else if (textured && offset)
		rdpq_set_prim_color(RGBA32(offset, offset, offset, 255));
	else if (textured && (material->flags & MATERIAL_DOUBLE))
		rdpq_set_env_color(RGBA32(255, 255, 255, 255));
	if (tiled)
	{
		/* the detail map's level the tiles are drawn under, in TMEM before
		them (bind_tile); a grain without mipmaps (the texture picker's) is
		drawn whole, the batches' coordinates in its texels */
		surface_t pixels = sprite_get_lod_pixels(level.sprites[material->texture], tiles.header->detail_level);

		if (!pixels.buffer)
			pixels = sprite_get_pixels(level.sprites[material->texture]);

		rdpq_tex_upload(TILE0, &pixels, &(rdpq_texparms_t){
			.s.repeats = REPEAT_INFINITE, .t.repeats = REPEAT_INFINITE,
		});
	}
	else if (textured && (material->flags & MATERIAL_DETAIL))
	{
		/* a detail map: its levels down to 16x16 (detail_upload), blended */
		detail_mipmap(detail_upload(level.sprites[material->texture], DETAIL_SMALLEST, material_tile_shift(material)));
	}
	else if (textured)
	{
		int shift = material_tile_shift(material);

		upload_sprite(level.sprites[material->texture], &(rdpq_texparms_t){
			.s = {.repeats = REPEAT_INFINITE, .scale_log = shift},
			.t = {.repeats = REPEAT_INFINITE, .scale_log = shift},
		});
	}
	t3d_state_set_drawflags(T3D_FLAG_SHADED | (mist ? 0 : T3D_FLAG_DEPTH) |
		(textured ? T3D_FLAG_TEXTURED : 0) |
		(debug_cull_front ? T3D_FLAG_CULL_FRONT : (material->flags & MATERIAL_TWO_SIDED) ? 0 : T3D_FLAG_CULL_BACK));
}

/* a box (world units) wholly past the fog's end, where it would be drawn
in the fog's colour alone */
static int beyond_fog(float x0, float y0, float z0, float x1, float y1, float z1)
{
	float dx, dy, dz;

	if (!renderer.fog || debug_fog_test == 1)
		return 0;
	dx = renderer.eye[0] < x0 ? x0 - renderer.eye[0] : renderer.eye[0] > x1 ? renderer.eye[0] - x1 : 0.f;
	dy = renderer.eye[1] < y0 ? y0 - renderer.eye[1] : renderer.eye[1] > y1 ? renderer.eye[1] - y1 : 0.f;
	dz = renderer.eye[2] < z0 ? z0 - renderer.eye[2] : renderer.eye[2] > z1 ? renderer.eye[2] - z1 : 0.f;
	return dx * dx + dy * dy + dz * dz > renderer.fog_end * renderer.fog_end;
}

/* a level batch: its vertices, then its strips (tiny3d reads their indices
by DMA into the vertex cache's free end: the converter leaves six slots) */
/* a streamed level's chunk made ready to draw: in memory already, or read
now (its strips converted for tiny3d) into a free slot if this frame may
still read one -- the chunk drawn longest ago gives its slot up when none is
free, unless it was drawn in the frames still in flight. 0: not this frame */
static int stream_chunk(int k)
{
	struct level_chunk *chunk = &level.chunks[k];
	unsigned long size = chunk->vertex_size + chunk->index_size;
	uint8_t *block;
	int slot = -1;

	if (level.resident[k])
	{
		level.resident_drawn[k] = renderer.frame_index;
		return 1;
	}
	if (!size || size > level.slot_size || level.stream_reads_this_frame >= LEVEL_READS_PER_FRAME)
		return 0;
	for (int i = 0; i < level.slot_count && slot < 0; i++)
	{
		if (level.slot_chunk[i] < 0)
			slot = i;
	}
	if (slot < 0)
	{
		int oldest = -1;

		for (int i = 0; i < level.slot_count; i++)
		{
			int other = level.slot_chunk[i];

			if (level.resident_drawn[other] + FRAMES_IN_FLIGHT < renderer.frame_index &&
				(oldest < 0 || level.resident_drawn[other] < level.resident_drawn[level.slot_chunk[oldest]]))
				oldest = i;
		}
		if (oldest < 0)
			return 0;
		slot = oldest;
		level.resident[level.slot_chunk[slot]] = NULL;
		level.chunk_slot[level.slot_chunk[slot]] = -1;
		level.resident_bytes -= level.slot_size;
		level.slot_chunk[slot] = -1;
	}
	block = level.slots + slot * level.slot_size;
	/* Count a failed read too: corrupt/unavailable media cannot make a
	   frame repeatedly retry unbounded chunks. Don't publish partial data. */
	level.stream_reads_this_frame++;
	/* (the slot may hold its last chunk in the CPU's data cache: the read
	is a DMA to RDRAM, and the conversion below must see the new data, as
	the geometry stream does before its dma_read) */
	data_cache_hit_writeback_invalidate(block, size);
	if (fseek(level.stream, level.header->vertices_offset + chunk->vertex_offset, SEEK_SET) ||
		fread(block, 1, chunk->vertex_size, level.stream) != chunk->vertex_size ||
		fseek(level.stream, level.header->indices_offset + chunk->index_offset, SEEK_SET) ||
		fread(block + chunk->vertex_size, 1, chunk->index_size, level.stream) != chunk->index_size)
		return 0;
	for (int b = chunk->first_batch; b < chunk->first_batch + chunk->batch_count; b++)
	{
		unsigned long start = level.batches[b].index_offset;
		unsigned long end = b + 1 < chunk->first_batch + chunk->batch_count ? level.batches[b + 1].index_offset : chunk->index_offset + chunk->index_size;
		if (start < chunk->index_offset || end <= start || end > chunk->index_offset + chunk->index_size)
			return 0;
		if (!convert_level_strips(block + chunk->vertex_size + start - chunk->index_offset, end - start))
			return 0;
	}
	/* (the RSP reads them by DMA) */
	data_cache_hit_writeback(block, size);
	level.resident[k] = block;
	level.resident_drawn[k] = renderer.frame_index;
	level.slot_chunk[slot] = (int16_t)k;
	level.chunk_slot[k] = (int16_t)slot;
	level.resident_bytes += level.slot_size;
	level.stream_reads++;
	return 1;
}

/* a terrain batch's big tile made ready: in a slot already, or read into
one now if this frame may (the one drawn longest ago gives its slot up,
unless it was drawn in the frames still in flight). NULL: not this frame */
static uint8_t *stream_tile(int e)
{
	const struct tile_entry *entry = &tiles.entries[e];
	unsigned long bytes = 2UL << ((entry->big_size >> 4) + (entry->big_size & 15));
	int slot = tiles.entry_slot[e];
	uint8_t *block;

	if (slot >= 0)
	{
		tiles.entry_drawn[e] = renderer.frame_index;
		return tiles.slots + slot * tiles.slot_size;
	}
	if (!tiles.slot_count || bytes > tiles.slot_size || tiles.reads_this_frame >= TILE_READS_PER_FRAME)
		return NULL;
	for (int i = 0; i < tiles.slot_count && slot < 0; i++)
	{
		if (tiles.slot_entry[i] < 0)
			slot = i;
	}
	if (slot < 0)
	{
		int oldest = -1;

		for (int i = 0; i < tiles.slot_count; i++)
		{
			int other = tiles.slot_entry[i];

			if (tiles.entry_drawn[other] + FRAMES_IN_FLIGHT < renderer.frame_index &&
				(oldest < 0 || tiles.entry_drawn[other] < tiles.entry_drawn[tiles.slot_entry[oldest]]))
				oldest = i;
		}
		if (oldest < 0)
			return NULL;
		slot = oldest;
		tiles.entry_slot[tiles.slot_entry[slot]] = -1;
		tiles.slot_entry[slot] = -1;
	}
	block = tiles.slots + slot * tiles.slot_size;
	tiles.reads_this_frame++;
	if (fseek(tiles.file, tiles.header->big_offset + entry->big_offset, SEEK_SET))
		return NULL;
	if (fread(block, 1, bytes, tiles.file) != bytes)
		return NULL;
	/* (the RDP reads it) */
	data_cache_hit_writeback(block, bytes);
	tiles.slot_entry[slot] = (int16_t)e;
	tiles.entry_slot[e] = (int16_t)slot;
	tiles.entry_drawn[e] = renderer.frame_index;
	return block;
}

/* a batch's box within TILE_NEAR_UNITS of the eye (the view's, in the
batch's own units: draw_level's fog_eye) */
static int fog_eye[3];

static inline int batch_near(const struct level_batch *batch)
{
	float d2 = 0.f;

	for (int k = 0; k < 3; k++)
	{
		int d = fog_eye[k] < batch->minimum[k] ? batch->minimum[k] - fog_eye[k] :
			fog_eye[k] > batch->maximum[k] ? fog_eye[k] - batch->maximum[k] : 0;

		d2 += (float)d * (float)d;
	}
	return d2 < tiles.near_squared;
}

/* a terrain tile into TMEM: rdpq_tex_upload's commands, in its order,
without its plans, which were most of the work (every batch of ground has a
tile of its own). A tile has 16 bits a texel, wraps on both axes, and its
sides are powers of two from 4 to 64, 2 KB at most (tile_bytes): for all of
these the general way is one LOAD_BLOCK through the next tile */
static void upload_tile(const uint8_t *pixels, int shift_s, int shift_t, int size)
{
	int width = 1 << (size >> 4), height = 1 << (size & 15), pitch = width * 2;

	rdpq_set_texture_image_raw(0, PhysicalAddr(pixels), FMT_RGBA16, width, height);
	rdpq_set_tile(TILE2, FMT_RGBA16, tiles.tmem, 0, NULL);
	rdpq_set_tile(TILE1, FMT_RGBA16, tiles.tmem, pitch, &(rdpq_tileparms_t){
		.s = {.mask = size >> 4, .shift = shift_s},
		.t = {.mask = size & 15, .shift = shift_t},
	});
	rdpq_load_block(TILE2, 0, 0, width * height, pitch);
	rdpq_set_tile_size_fx(TILE1, 0, 0, width * 4, height * 4);
}

/* a tiled terrain batch's tile into TMEM (TILE1, after the detail map's
level): its big one near the eye if it is in memory or can be read now,
else the small one -- each addressed by the batch's detail coordinates
shifted right, wrapping (tools/n64/terrain_tiles.py) */
static void bind_tile(int b)
{
	int e = tiles.batch_entry[b];
	const struct tile_entry *entry;
	uint8_t *pixels;
	int shift_s, shift_t, size;

	if (e < 0)
		return;
	entry = &tiles.entries[e];
	pixels = tiles.resident + entry->offset;
	shift_s = entry->shift_s;
	shift_t = entry->shift_t;
	size = entry->size;
	if (entry->big_size && batch_near(&level.batches[b]))
	{
		uint8_t *big = stream_tile(e);

		if (big)
		{
			pixels = big;
			shift_s = entry->big_shift_s;
			shift_t = entry->big_shift_t;
			size = entry->big_size;
			tiles.big_drawn++;
		}
		else
			tiles.waiting++;
	}
	upload_tile(pixels, shift_s, shift_t, size);
}

static struct
{
    unsigned long requests, hits, misses, wraps, bytes;
    unsigned long long dma_ticks, convert_ticks, wait_ticks;
} geometry_profile;
static int geometry_profile_enabled = -1;

/* The geometry stream cache (a version-4 level streamed from the cartridge,
level.geometry_*): 64 KB in GEOMETRY_REGIONS regions. Of the RSP and the RDP
only the RSP reads it, by DMA, in a batch's vertex load and strip commands: a
region may be filled again once the RSP has passed the last command queued
that reads it (a syncpoint; rspq_wait also waited for the RDP), and only its
batches are lost. A batch's entry: its place in 16-byte units and its region's
emptying count when it was read from the cartridge (another count: a miss). */
#define GEOMETRY_PLACE(entry) (((entry) & 0xFFF) << 4)
#define GEOMETRY_ENTRY(place, count) (((uint32_t)(count) << 12) | ((place) >> 4))
/* (only a count of 0xFFFFF, with the cache's last place, makes an entry NONE:
a region's count never gets there -- at GEOMETRY_COUNT_LAST its entries are
cleared and its count starts again at 0) */
#define GEOMETRY_COUNT_LAST 0xFFFFE
_Static_assert(GEOMETRY_REGIONS >= 2 && GEOMETRY_CACHE_BYTES % (GEOMETRY_REGIONS * 16) == 0 &&
	GEOMETRY_PLACE(0xFFFFFFFFu) >= GEOMETRY_CACHE_BYTES - 16, "the entry's 12-bit place must reach the cache's end");
/* the batch's place in the cache, or -1 (not read, or its region emptied
since) */
static long geometry_place(int b)
{
	uint32_t entry = level.geometry_offsets[b];
	unsigned long place = GEOMETRY_PLACE(entry);

	if (entry == 0xffffffff || (entry >> 12) != level.geometry_emptied[place / GEOMETRY_REGION_BYTES])
		return -1;
	return (long)place;
}

/* a batch's vertices, then its triangles: strips in tiny3d's form
(convert_level_strips) */
static void draw_vertices_and_strips(const T3DVertPacked *vertices, int vertex_count, uint8_t *chunk)
{
	t3d_vert_load(vertices, 0, vertex_count);
	/* (measuring, "debug_level_parts=1": the vertices alone) */
	while (debug_level_parts != 1)
	{
		uint16_t count = ((uint16_t *)chunk)[0], more = ((uint16_t *)chunk)[1];

		/* the last strip with the triangles' sync: tiny3d's strip command
		runs on into its sync command (T3DCmd_TriDraw_Strip), one RSP
		command fewer a batch */
		if (!more)
		{
			t3d_tri_draw_strip_and_sync((int16_t *)(chunk + 8), count);
			return;
		}
		t3d_tri_draw_strip((int16_t *)(chunk + 8), count);
		chunk += 8 + ((count * 2 + 7) & ~7);
	}
	t3d_tri_sync();
}

/* a region read by commands queued from now on (its syncpoint is made at
the next region change) */
static void geometry_region_read(int region)
{
	level.geometry_read_since[region] = 1;
	level.geometry_last_use[region] = ++level.geometry_uses;
}

/* the region being filled has no room for bytes: the one used longest ago
emptied for it, once the RSP has passed the commands that read it */
static void geometry_next_region(void)
{
	int read = 0, next = -1;

	for (int r = 0; r < GEOMETRY_REGIONS; r++)
		read |= level.geometry_read_since[r];
	if (read)
	{
		/* (one syncpoint after every command queued so far: the regions
		read since their last one take it) */
		rspq_syncpoint_t now = rspq_syncpoint_new();

		for (int r = 0; r < GEOMETRY_REGIONS; r++)
			if (level.geometry_read_since[r])
			{
				level.geometry_passed[r] = now;
				level.geometry_read_since[r] = 0;
			}
	}
	for (int r = 0; r < GEOMETRY_REGIONS; r++)
		if (r != level.geometry_region && (next < 0 || level.geometry_last_use[r] < level.geometry_last_use[next]))
			next = r;
	rspq_syncpoint_wait(level.geometry_passed[next]);
	if (++level.geometry_emptied[next] >= GEOMETRY_COUNT_LAST)
	{
		for (int b = 0; b < level.header->batch_count; b++)
			if (level.geometry_offsets[b] != 0xffffffff &&
				GEOMETRY_PLACE(level.geometry_offsets[b]) / GEOMETRY_REGION_BYTES == (unsigned long)next)
				level.geometry_offsets[b] = 0xffffffff;
		level.geometry_emptied[next] = 0;
	}
	level.geometry_used[next] = 0;
	level.geometry_region = next;
}

/* a batch's vertices and strips where they are in memory; 0: not there (a
level read as it is drawn) */
static int batch_in_memory(int b, const T3DVertPacked **vertices, const uint8_t **strips)
{
	const struct level_batch *batch = &level.batches[b];

	if (level.geometry_cache)
	{
		long place = geometry_place(b);

		if (place < 0)
			return 0;
		*vertices = (const T3DVertPacked *)(level.geometry_cache + place);
		*strips = (const uint8_t *)(*vertices + (batch->vertex_count + 1) / 2);
	}
	else if (level.stream)
	{
		int k = level.batch_chunk[b];
		const struct level_chunk *data = &level.chunks[k];

		if (!level.resident[k])
			return 0;
		*vertices = (const T3DVertPacked *)(level.resident[k] + batch->vertex_pair_offset * sizeof(T3DVertPacked) -
			data->vertex_offset);
		*strips = level.resident[k] + data->vertex_size + (batch->index_offset - data->index_offset);
	}
	else
	{
		*vertices = level.vertices + batch->vertex_pair_offset;
		*strips = level.indices + batch->index_offset;
	}
	return 1;
}

static void draw_batch(int b)
{
	const struct level_batch *batch = &level.batches[b];
	T3DVertPacked *vertices = NULL;
	uint8_t *chunk = NULL;

	if (level.geometry_cache)
	{
		unsigned long profile_start = 0;
		long place = geometry_place(b);
		if (geometry_profile_enabled < 0)
			geometry_profile_enabled = n64_debug_flag("debug_geometry_profile");
		if (geometry_profile_enabled)
		{
			geometry_profile.requests++;
			if (place >= 0) geometry_profile.hits++;
			else geometry_profile.misses++;
		}
		unsigned long vertex_bytes = ((batch->vertex_count + 1) / 2) * sizeof(T3DVertPacked);
		unsigned long index_bytes = level.index_sizes[b];
		unsigned long bytes = (vertex_bytes + index_bytes + 15) & ~15UL;
		if (bytes > GEOMETRY_REGION_BYTES) n64_fatal("native geometry batch exceeds stream cache");
		if (place < 0)
		{
			int region;

			if (level.geometry_used[level.geometry_region] + bytes > GEOMETRY_REGION_BYTES)
			{
				if (geometry_profile_enabled) profile_start = TICKS_READ();
				geometry_next_region();
				if (geometry_profile_enabled)
				{
					geometry_profile.wraps++;
					geometry_profile.wait_ticks += TICKS_READ() - profile_start;
				}
			}
			region = level.geometry_region;
			place = (long)(region * GEOMETRY_REGION_BYTES + level.geometry_used[region]);
			uint8_t *to = level.geometry_cache + place;
			data_cache_hit_writeback_invalidate(to, bytes);
			if (geometry_profile_enabled) profile_start = TICKS_READ();
			dma_read(to, level.geometry_rom + level.header->vertices_offset + batch->vertex_pair_offset * sizeof(T3DVertPacked), vertex_bytes);
			dma_read(to + vertex_bytes, level.geometry_rom + level.header->indices_offset + batch->index_offset, index_bytes);
			if (geometry_profile_enabled)
			{
				geometry_profile.bytes += vertex_bytes + index_bytes;
				geometry_profile.dma_ticks += TICKS_READ() - profile_start;
				profile_start = TICKS_READ();
			}
			if (!convert_level_strips(to + vertex_bytes, index_bytes))
				n64_fatal("invalid streamed level strip");
			data_cache_hit_writeback(to + vertex_bytes, index_bytes);
			if (geometry_profile_enabled) geometry_profile.convert_ticks += TICKS_READ() - profile_start;
			level.geometry_offsets[b] = GEOMETRY_ENTRY((unsigned long)place, level.geometry_emptied[region]);
			level.geometry_used[region] += bytes;
		}
		geometry_region_read((int)(place / GEOMETRY_REGION_BYTES));
		vertices = (T3DVertPacked *)(level.geometry_cache + place);
		chunk = (uint8_t *)vertices + vertex_bytes;
	}
	else if (level.stream)
	{
		int k = level.batch_chunk[b];
		struct level_chunk *data = &level.chunks[k];

		vertices = (T3DVertPacked *)(level.resident[k] + batch->vertex_pair_offset * sizeof(T3DVertPacked) -
			data->vertex_offset);
		chunk = level.resident[k] + data->vertex_size + (batch->index_offset - data->index_offset);
	}
	else
	{
		vertices = level.vertices + batch->vertex_pair_offset;
		chunk = level.indices + batch->index_offset;
	}
	draw_vertices_and_strips(vertices, batch->vertex_count, chunk);
}

#include "n64_horizon.h"

/* a box wholly inside the frustum (its corner nearest each plane's
outside within it) */
static int frustum_contains(const T3DFrustum *frustum, const T3DVec3 *minimum, const T3DVec3 *maximum)
{
	for (int i = 0; i < 6; i++)
	{
		const float *plane = frustum->planes[i].v;
		float d = plane[3];

		for (int k = 0; k < 3; k++)
			d += plane[k] * (plane[k] >= 0.f ? minimum->v[k] : maximum->v[k]);
		if (d < 0.f)
			return 0;
	}
	return 1;
}

/* a box wholly nearer than the fog's end (or no fog) */
static int within_fog(float x0, float y0, float z0, float x1, float y1, float z1)
{
	float dx, dy, dz;

	if (!renderer.fog || debug_fog_test == 1)
		return 1;
	dx = n64_max_f(fabsf(renderer.eye[0] - x0), fabsf(x1 - renderer.eye[0]));
	dy = n64_max_f(fabsf(renderer.eye[1] - y0), fabsf(y1 - renderer.eye[1]));
	dz = n64_max_f(fabsf(renderer.eye[2] - z0), fabsf(z1 - renderer.eye[2]));
	return dx * dx + dy * dy + dz * dz <= renderer.fog_end * renderer.fog_end;
}

/* beyond_fog for a batch, in the batch's own units (world units x
WORLD_SCALE, 16 bits): the eye's position in them made once a view
(draw_level; fog_eye, by bind_tile). The six conversions and products a
batch took to world units were 2% of a 4-player frame */
static float fog_end_squared_units;

static inline int batch_beyond_fog(const int16_t *minimum, const int16_t *maximum)
{
	int d[3];
	float dx, dy, dz;

	if (!renderer.fog || debug_fog_test == 1)
		return 0;
	for (int k = 0; k < 3; k++)
		d[k] = fog_eye[k] < minimum[k] ? minimum[k] - fog_eye[k] : fog_eye[k] > maximum[k] ? fog_eye[k] - maximum[k] : 0;
	dx = (float)d[0];
	dy = (float)d[1];
	dz = (float)d[2];
	return dx * dx + dy * dy + dz * dz > fog_end_squared_units;
}

/* The level past the fog's end is left out: the view was cleared to the
fog's colour. Not the opaque batches that meet the part of the view about a
painted sky's boxes (one rectangle about them all): the sky would show in
their place, and a wall would appear in it as the eye came near. They are
drawn with the level's own fog. Whether such a box (the batches' units) may
hold some, and whether a batch is one (overlays and glass so far off add
next to nothing) */
static int box_before_sky(const T3DVec3 *minimum, const T3DVec3 *maximum)
{
	return space.in_view && t3d_frustum_vs_aabb(&space.sight, minimum, maximum);
}

static int batch_before_sky(const struct level_batch *batch)
{
	return space.in_view && !(level.materials[batch->material].flags & (MATERIAL_TRANSPARENT | MATERIAL_OVERLAY)) &&
		t3d_frustum_vs_aabb_s16(&space.sight, batch->minimum, batch->maximum);
}

/* t3d_frustum_vs_aabb_s16 (tiny3d's t3dmath.c) for the far hills
(n64_horizon.h), at the planes that have no bit in inside (they give 0). Of the
box's eight corners only the one farthest inside a plane is asked, in the same
sums: the others pass only if it does. A box's minimum is never past its
maximum (the converter's floor and ceiling) */
static __attribute__((noinline)) int batch_in_frustum(const T3DFrustum *frustum, const int16_t min[3], const int16_t max[3], unsigned inside)
{
	for (int i = 0; i < 6; i++)
	{
		const float *plane = frustum->planes[i].v;

		if (inside & (1u << i))
			continue;
		float p0 = plane[0] * (plane[0] > 0.f ? max : min)[0];
		float p1 = plane[1] * (plane[1] > 0.f ? max : min)[1];

		if (!(p0 + p1 > -plane[3] - plane[2] * (plane[2] > 0.f ? max : min)[2]))
			return 0;
	}
	return 1;
}

/* A side of the view as the search for the level's batches asks it: the
frustum plane's numbers (least: less its fourth), and where in a box -- its
minimum, then its maximum -- the corner farthest inside of the plane is:
worked out once a view, not for each box. scale: WORLD_SCALE for boxes in world
units. It is a power of two, so the plane's numbers times it are exact, and each
product is the same number as the plane's own times a box in the level's units */
struct view_side
{
	float normal[3], least;
	uint8_t inner[3];
};

static void make_view_sides(const T3DFrustum *frustum, struct view_side sides[6], float scale)
{
	for (int i = 0; i < 6; i++)
	{
		const float *plane = frustum->planes[i].v;

		for (int k = 0; k < 3; k++)
		{
			sides[i].normal[k] = plane[k] * scale;
			sides[i].inner[k] = plane[k] > 0.f ? 3 + k : k;
		}
		sides[i].least = -plane[3];
	}
}

/* t3d_frustum_vs_aabb (tiny3d's t3dmath.c). Of the box's eight corners only
the one farthest inside a plane is asked, in the same sums: the others pass
only if it does (every product, sum and difference is rounded monotonically;
this file and the library are built without reassociation). A box's minimum
is never past its maximum */
static inline int box_in_view(const struct view_side sides[6], const float box[6])
{
	for (const struct view_side *side = sides; side < sides + 6; side++)
	{
		float p0 = side->normal[0] * box[side->inner[0]];
		float p1 = side->normal[1] * box[side->inner[1]];

		if (!(p0 + p1 > side->least - side->normal[2] * box[side->inner[2]]))
			return 0;
	}
	return 1;
}

/* The sides a box of batches does not lie wholly inside of, to ask its batches
about (the last NULL): inside a side the corner farthest outside passes, so
every corner of every batch in the box does too, by the same sums */
static void sides_to_ask(const struct view_side sides[6], const float box[6], const struct view_side *ask[7])
{
	for (const struct view_side *side = sides; side < sides + 6; side++)
	{
		float p0 = side->normal[0] * box[3 - side->inner[0]];
		float p1 = side->normal[1] * box[5 - side->inner[1]];

		if (!(p0 + p1 > side->least - side->normal[2] * box[7 - side->inner[2]]))
			*ask++ = side;
	}
	*ask = NULL;
}

/* t3d_frustum_vs_aabb_s16 for a batch, at the sides to ask. The one that it is
out at goes first in the list: it often leaves out the next batch as well, and
the order changes no answer */
static inline int batch_in_view(const struct view_side *ask[7], const struct level_batch *batch)
{
	const int16_t *box = (const int16_t *)((const uint8_t *)batch + offsetof(struct level_batch, minimum));

	for (int i = 0; ask[i]; i++)
	{
		const struct view_side *side = ask[i];
		float p0 = side->normal[0] * box[side->inner[0]];
		float p1 = side->normal[1] * box[side->inner[1]];

		if (!(p0 + p1 > side->least - side->normal[2] * box[side->inner[2]]))
		{
			ask[i] = ask[0];
			ask[0] = side;
			return 0;
		}
	}
	return 1;
}

/* A box of batches (their units) whose farthest place is within the fog's
end: batch_beyond_fog is true of none of them, whose nearest place is no
farther, by the same whole numbers and the same sums */
static int batches_within_fog(const float box[6])
{
	float d[3];

	if (!renderer.fog || debug_fog_test == 1)
		return 1;
	for (int k = 0; k < 3; k++)
		d[k] = n64_max_f(fabsf((float)fog_eye[k] - box[k]), fabsf(box[3 + k] - (float)fog_eye[k]));
	return d[0] * d[0] + d[1] * d[1] + d[2] * d[2] <= fog_end_squared_units;
}

#if LEVEL_MISTS
/* the level's floor in a mist, if it has one */
static void find_mist(void)
{
	level.mist_material = -1;
	level.mist_floor = 1000.f;
#if MIST_ON_FEET
	feet.model = -1;
#endif
	for (int m = level.header->material_count - 1; m >= 0 && level.mist_material < 0; m--)
	{
		int flags = level.materials[m].flags, texture = level.materials[m].texture;

		if (MATERIAL_MISTY(flags) && (flags & MATERIAL_SLIDE) && texture + 1 < level.header->texture_count &&
			level.sprites[texture] && level.sprites[texture + 1])
			level.mist_material = m;
	}
	for (int b = 0; level.mist_material >= 0 && b < level.header->batch_count; b++)
	{
		/* (a batch's box is rounded outward: a level floor's top is its height) */
		if (level.batches[b].material == level.mist_material && level.batches[b].maximum[2] / WORLD_SCALE < level.mist_floor)
			level.mist_floor = level.batches[b].maximum[2] / WORLD_SCALE;
	}
}
#endif

/* the layer of a panel that hides what is behind it. A blended one leaves its
wall's depth as it is: an object or a mark in front of it is drawn over it all
the same, and pulled nearer it would show through a wall that it is behind */
#define SOLID_LAYER(flags) ((flags) & MATERIAL_TRANSPARENT ? 0 : NEARER_LAYER(flags))

/* A nearer panel's material (MATERIAL_NEARER) is drawn right after the
material it copies -- the same texture and mode, so no change of material
between them, only of tiny3d's depth offset -- and alone (set_material)
when it copies none. Only a level that has such materials gets the table */
static void link_nearer_materials(void)
{
	int count = level.header->material_count, any = 0, hosts = 0;

	level.nearer = NULL;
	level.nearer_boxes = NULL;
	level.nearer_batch_count = level.nearer_run_count = 0;
	level.nearer_cache = NULL;
	level.nearer_trees = NULL;
	for (int m = 0; m < count; m++)
	{
		any |= level.materials[m].flags & MATERIAL_NEARER_LAYERS;
		hosts |= (level.materials[m].flags & (MATERIAL_DECAL_HOST | MATERIAL_TRANSPARENT)) == MATERIAL_DECAL_HOST;
	}
	if (!any)
		return;
	/* the batches drawn nearer, for the marks and the objects near them
	(nearer_layer_met): their boxes and layers in runs, in the level's
	order -- cluster by cluster, so a run's batches mostly lie near one
	another (Boarding Action: 157 batches, 20 runs) -- each run's box
	around theirs first: an object far from every panel costs a test a
	run. Copied out of the level's batches: 16 bytes each, read without a
	cache miss a batch. Without the memory every batch is tested (the
	panels are drawn nearer anyway) */
	int n = 0;

	for (int b = 0; b < level.header->batch_count; b++)
		n += SOLID_LAYER(level.materials[level.batches[b].material].flags) != 0;
	level.nearer_batch_count = level.header->batch_count;
	if (!n)
		level.nearer_batch_count = 0;
	else if ((level.nearer_boxes = malloc((n + (n + NEARER_RUN - 1) / NEARER_RUN) * sizeof(struct nearer_box))))
	{
		struct nearer_box *runs = level.nearer_boxes, *boxes;
		int i = 0;

		level.nearer_run_count = (n + NEARER_RUN - 1) / NEARER_RUN;
		level.nearer_batch_count = n;
		boxes = runs + level.nearer_run_count;
		for (int r = 0; r < level.nearer_run_count; r++)
		{
			runs[r].layer = 0;
			for (int k = 0; k < 3; k++)
			{
				runs[r].minimum[k] = INT16_MAX;
				runs[r].maximum[k] = INT16_MIN;
			}
		}
		for (int b = 0; b < level.header->batch_count; b++)
		{
			const struct level_batch *batch = &level.batches[b];
			int layer = SOLID_LAYER(level.materials[batch->material].flags);
			struct nearer_box *run = &runs[i / NEARER_RUN];

			if (!layer)
				continue;
			boxes[i].layer = (uint16_t)layer;
			boxes[i].batch = (uint16_t)b;
			if (layer > run->layer)
				run->layer = (uint16_t)layer;
			for (int k = 0; k < 3; k++)
			{
				boxes[i].minimum[k] = batch->minimum[k];
				boxes[i].maximum[k] = batch->maximum[k];
				if (batch->minimum[k] < run->minimum[k])
					run->minimum[k] = batch->minimum[k];
				if (batch->maximum[k] > run->maximum[k])
					run->maximum[k] = batch->maximum[k];
			}
			i++;
		}
		/* (an object standing still is not tested again: the same
		sphere, the same boxes meet it) */
		int cache = level.nearer_run_count >= NEARER_CACHE_RUNS ? NEARER_CACHE : NEARER_CACHE_SMALL;

		if ((level.nearer_cache = calloc(cache, sizeof(struct nearer_cached))))
		{
			level.nearer_cache_mask = (unsigned long)cache - 1;
			for (int c = 0; c < cache; c++)
				level.nearer_cache[c].radius = -1.f;
		}
		/* (no key in an entry yet: 0 is none; no pass in this frame) */
		level.nearer_trees = calloc(1, sizeof(struct nearer_trees));
		level.nearer_trees_frame = level.nearer_trees_full = renderer.frame_index - 1;
	}
	if (!(level.nearer = malloc(count * sizeof(struct level_nearer))))
		return;
	for (int m = 0; m < count; m++)
		level.nearer[m].base = level.nearer[m].first = level.nearer[m].next = -1;
	for (int m = count - 1; m >= 0; m--)
	{
		struct level_material *copy = &level.materials[m];

		/* (a blended picture on a wall that is drawn first is drawn after it, as a
		decal is, and not with the material it copies: order_level_materials) */
		if (!(copy->flags & MATERIAL_NEARER_LAYERS) || (hosts && (copy->flags & MATERIAL_TRANSPARENT)))
			continue;
		for (int b = 0; b < count; b++)
		{
			if (!(level.materials[b].flags & MATERIAL_NEARER_LAYERS) &&
				level.materials[b].texture == copy->texture &&
				level.materials[b].flags == (copy->flags & ~MATERIAL_NEARER_LAYERS))
			{
				level.nearer[m].base = (int16_t)b;
				level.nearer[m].next = level.nearer[b].first;
				level.nearer[b].first = (int16_t)m;
				break;
			}
		}
	}
}

/* The order the level's materials are drawn in: the opaque ones, then the
overlays over them (natural materials' detail), then the transparent ones. With
permanent decals the materials that decals lie on come first, then the decals,
then the other opaque ones -- a surface within a decal's nearer layer in front
of it, at a grazing angle, covers it as it should: drawn last, the decal showed
over it as a line. A pit's mist is before them all: it is drawn without depth.
A nearer copy has no place of its own: it is drawn with the material it copies */
static __attribute__((cold, noinline)) void order_level_materials(void)
{
	int count = level.header->material_count, n = 0;

	level.material_order = level.material_starts + count + 1;
	level.decals_baked = 0;
	for (int pass = 0; pass < 5; pass++)
	{
		if (pass == 3)
			level.order_opaque = n;
		for (int m = 0; m < count; m++)
		{
			int flags = level.materials[m].flags;
			int own = LEVEL_DECAL(flags) ? 1 : flags & MATERIAL_TRANSPARENT ? 4 :
				flags & MATERIAL_OVERLAY ? 3 : flags & MATERIAL_DECAL_HOST ||
				!(~flags & (MATERIAL_UNTEXTURED | MATERIAL_DETAIL)) ? 0 : 2;

			if (own != pass || (level.nearer && level.nearer[m].base >= 0))
				continue;
			level.decals_baked |= pass == 1;
			level.material_order[n++] = (uint16_t)m;
		}
	}
	level.order_count = n;
}

int n64_render_level_decals_baked(void)
{
	return level.data && level.decals_baked;
}

/* a mark lies on a panel's triangle when the triangle's vertices are on
the mark's plane to this (N64 units): a panel that is its collision surface
too is so to the 1/64 grid's rounding, half a unit; a wall behind a panel
is a unit or more away */
#define MARK_PLANE 0.75f

/* a strip index in memory (t3d_indexbuffer_convert's: the vertex's place in
the RSP's buffer, flags in the top two bits) as the vertex's number: its
place less the first's, over one vertex's room (both from converting 0, 1),
the division done as a multiplication by 65536 / room, rounded up (exact
for the 255 vertices a batch can have: the error stays under a unit) */
static int index_base, index_step, index_inverse;

static int vertex_number(uint16_t converted)
{
	if (!index_step)
	{
		int16_t probe[3] = { 0, 1, 2 };

		t3d_indexbuffer_convert(probe, 3);
		index_base = probe[0] & 0x3FFF;
		index_step = (probe[1] & 0x3FFF) - index_base;
		if (index_step <= 0)
			index_step = -1;
		else
			index_inverse = (65536 + index_step - 1) / index_step;
	}
	int place = (converted & 0x3FFF) - index_base;

	return index_step > 0 && place >= 0 ? (int)(((unsigned long)place * (unsigned long)index_inverse) >> 16) : -1;
}

/* A narrow view's first bit (n64_render_level_clear), from its eye and in N64
units: its far end's corners, the way to its middle and that squared, its four
sides' planes (inside: above 0), its box */
struct view_bit
{
	float eye[3], corner[4][3], way[3], far, side[4][3], low[3], high[3];
};

static int bit_box(const struct view_bit *bit, const float *minimum, const float *maximum, float scale)
{
	for (int k = 0; k < 3; k++)
	{
		if (minimum[k] * scale > bit->high[k] || maximum[k] * scale < bit->low[k])
			return 0;
	}
	return 1;
}

/* whether each of a batch's triangles is wholly past one of the bit's planes,
or has all of the bit on one side of its own */
static int bit_batch_clear(const struct view_bit *bit, int b)
{
	const struct level_batch *batch = &level.batches[b];
	const T3DVertPacked *pairs;
	const uint8_t *strips;
	unsigned char past[256], all = 0xFF;

	for (int k = 0; k < 3; k++)
	{
		if (batch->minimum[k] > bit->high[k] || batch->maximum[k] < bit->low[k])
			return 1;
	}
	if (!batch_in_memory(b, &pairs, &strips))
		return 0;
	for (int v = 0; v < batch->vertex_count; v++)
	{
		const int16_t *q = v & 1 ? pairs[v >> 1].posB : pairs[v >> 1].posA;
		float x = q[0] - bit->eye[0], y = q[1] - bit->eye[1], z = q[2] - bit->eye[2];
		float along = x * bit->way[0] + y * bit->way[1] + z * bit->way[2];

		past[v] = (along < 0.f ? 16 : 0) | (along > bit->far ? 32 : 0);
		for (int i = 0; i < 4; i++)
			past[v] |= (x * bit->side[i][0] + y * bit->side[i][1] + z * bit->side[i][2] < 0.f) << i;
		all &= past[v];
	}
	for (int more = !all; more; strips += 8 + ((((const uint16_t *)strips)[0] * 2 + 7) & ~7))
	{
		const uint16_t *strip = (const uint16_t *)(strips + 8);
		int count = ((const uint16_t *)strips)[0], run = 0, corner[3] = { 0, 0, 0 };

		more = ((const uint16_t *)strips)[1];
		/* (the strips as mark_on_batch reads them) */
		for (int i = 0; i < count; i++)
		{
			const int16_t *p[3];
			float n[3], u[3], w[3], eye;
			int front = 0;

			run = strip[i] & 0x8000 ? 1 : run + 1;
			corner[0] = corner[1];
			corner[1] = corner[2];
			corner[2] = vertex_number(strip[i]);
			if (corner[2] < 0 || corner[2] >= batch->vertex_count)
				return 0;
			if (run < 3 || (past[corner[0]] & past[corner[1]] & past[corner[2]]))
				continue;
			for (int k = 0; k < 3; k++)
				p[k] = corner[k] & 1 ? pairs[corner[k] >> 1].posB : pairs[corner[k] >> 1].posA;
			for (int k = 0; k < 3; k++)
			{
				u[k] = p[1][k] - p[0][k];
				w[k] = p[2][k] - p[0][k];
			}
			n[0] = u[1] * w[2] - u[2] * w[1];
			n[1] = u[2] * w[0] - u[0] * w[2];
			n[2] = u[0] * w[1] - u[1] * w[0];
			eye = n[0] * (bit->eye[0] - p[0][0]) + n[1] * (bit->eye[1] - p[0][1]) + n[2] * (bit->eye[2] - p[0][2]);
			for (int k = 0; k < 4; k++)
				front += (eye + n[0] * bit->corner[k][0] + n[1] * bit->corner[k][1] + n[2] * bit->corner[k][2]) * eye > 0.f;
			if (front < 4)
				return 0;
		}
	}
	return 1;
}

/* (a scope's near plane moves out only where this says yes: n64_render_game.c
scope_clear.) The level as it is drawn, not the game's collision: that does
not have what nobody can touch, a teleporter's field or a lamp's glow. A batch
of a level read as it is drawn that is not in memory counts by its box */
int n64_render_level_clear(const float eye[3], const float corners[4][3])
{
	static const unsigned char round[5] = { 0, 1, 3, 2, 0 };
	struct view_bit bit;

	if (!level.data)
		return 0;
	bit.far = 0.f;
	for (int k = 0; k < 3; k++)
	{
		bit.eye[k] = eye[k] * WORLD_SCALE;
		bit.way[k] = 0.f;
		bit.low[k] = bit.high[k] = bit.eye[k];
		for (int i = 0; i < 4; i++)
		{
			bit.corner[i][k] = corners[i][k] * WORLD_SCALE;
			bit.way[k] += bit.corner[i][k] * 0.25f;
			bit.low[k] = n64_min_f(bit.low[k], bit.eye[k] + bit.corner[i][k]);
			bit.high[k] = n64_max_f(bit.high[k], bit.eye[k] + bit.corner[i][k]);
		}
		bit.far += bit.way[k] * bit.way[k];
		/* (a vertex is on whole units, the boxes in floats are not) */
		bit.low[k] -= 1.f;
		bit.high[k] += 1.f;
	}
	for (int i = 0; i < 4; i++)
	{
		const float *a = bit.corner[round[i]], *c = bit.corner[round[i + 1]];
		float *n = bit.side[i], in;

		n[0] = a[1] * c[2] - a[2] * c[1];
		n[1] = a[2] * c[0] - a[0] * c[2];
		n[2] = a[0] * c[1] - a[1] * c[0];
		in = n[0] * bit.way[0] + n[1] * bit.way[1] + n[2] * bit.way[2];
		for (int k = 0; k < 3 && in < 0.f; k++)
			n[k] = -n[k];
	}
	for (int c = 0; c < level.header->cluster_count; c++)
	{
		const struct level_cluster *cluster = &level.clusters[c];

		if (!cluster->batch_count || !bit_box(&bit, cluster->minimum, cluster->maximum, WORLD_SCALE))
			continue;
		if (level.cluster_group_count && level.cluster_group_count[c])
		{
			for (int g = level.cluster_first_group[c]; g < level.cluster_first_group[c] + level.cluster_group_count[c]; g++)
			{
				const struct level_group *group = &level.groups[g];

				if (!bit_box(&bit, group->minimum, group->maximum, WORLD_SCALE))
					continue;
				for (int i = group->first; i < group->first + group->count; i++)
				{
					if (!bit_batch_clear(&bit, level.group_batches[i]))
						return 0;
				}
			}
			continue;
		}
		for (int b = cluster->first_batch; b < cluster->first_batch + cluster->batch_count; b++)
		{
			if (!bit_batch_clear(&bit, b))
				return 0;
		}
	}
	return 1;
}

/* whether a mark (its centre in N64 units, its plane's unit normal) lies
on one of level batch b's triangles: the three vertices on its plane
(MARK_PLANE), the centre inside the triangle (to a unit). A level in
memory is read where it is (its strips as tiny3d's: vertex_number); a
streamed one's batch is read from the level file in ROM (as written) into
a buffer freed after */
static int mark_on_batch(int b, const float centre[3], const float normal[3])
{
	const struct level_batch *batch = &level.batches[b];
	unsigned long next = b + 1 < level.header->batch_count ? level.batches[b + 1].index_offset : level.header->indices_size;
	unsigned long vertex_bytes = ((batch->vertex_count + 1) / 2) * sizeof(T3DVertPacked);
	unsigned long index_bytes = next - batch->index_offset;
	const T3DVertPacked *pairs;
	const uint8_t *chunk, *end;
	uint8_t *data = NULL;
	int on = 0, resident = !level.geometry_cache && !level.stream;

	if (next <= batch->index_offset || next > level.header->indices_size)
		return 0;
	if (resident)
	{
		pairs = level.vertices + batch->vertex_pair_offset;
		chunk = level.indices + batch->index_offset;
	}
	else
	{
		unsigned long bytes = (vertex_bytes + index_bytes + 15) & ~15UL;

		if (!level.rom || !(data = n64_hud_spare_memalign(16, bytes)))
			return 0;
		data_cache_hit_writeback_invalidate(data, bytes);
		dma_read(data, level.rom + level.header->vertices_offset + batch->vertex_pair_offset * sizeof(T3DVertPacked), vertex_bytes);
		dma_read(data + vertex_bytes, level.rom + level.header->indices_offset + batch->index_offset, index_bytes);
		pairs = (const T3DVertPacked *)data;
		chunk = data + vertex_bytes;
	}
	end = chunk + index_bytes;
	/* (first the vertices on the mark's plane: a batch with fewer than
	three there has no triangle on it -- most batches a mark meets) */
	unsigned char flat[256];
	int count_flat = 0;

	for (int v = 0; v < batch->vertex_count; v++)
	{
		const int16_t *q = v & 1 ? pairs[v >> 1].posB : pairs[v >> 1].posA;
		float height = (q[0] - centre[0]) * normal[0] + (q[1] - centre[1]) * normal[1] + (q[2] - centre[2]) * normal[2];

		flat[v] = fabsf(height) <= MARK_PLANE;
		count_flat += flat[v];
	}
	if (count_flat < 3)
		chunk = end;
	while (!on && chunk + 8 <= end)
	{
		uint16_t count = ((const uint16_t *)chunk)[0], more = ((const uint16_t *)chunk)[1];
		const uint16_t *strip = (const uint16_t *)(chunk + 8);
		int run = 0, corner[3] = { 0, 0, 0 };

		if (chunk + 8 + count * 2UL > end)
			break;
		/* (a strip: each index after the first two makes a triangle with the
		two before, every other one turned; the top bit starts a new strip) */
		for (int i = 0; i < count && !on; i++)
		{
			int index = resident ? vertex_number(strip[i]) : strip[i] & 0x7FFF;

			if (strip[i] & 0x8000)
				run = 0;
			if (index < 0 || index >= batch->vertex_count)
				break;
			corner[0] = corner[1];
			corner[1] = corner[2];
			corner[2] = index;
			if (++run < 3)
				continue;
			const int16_t *p[3];
			float edge[3][3];
			int k, odd = (run - 3) & 1;

			if (!flat[corner[0]] || !flat[corner[1]] || !flat[corner[2]])
				continue;
			for (k = 0; k < 3; k++)
			{
				int v = corner[k == 0 ? odd : k == 1 ? !odd : 2];

				p[k] = v & 1 ? pairs[v >> 1].posB : pairs[v >> 1].posA;
			}
			/* (the centre on the inner side of each edge: the edges' cross
			products with the centre along the normal, the triangle's own
			sign -- a mark's vertices follow its surface's edges, whichever
			way they run) */
			for (k = 0; k < 3; k++)
				for (int j = 0; j < 3; j++)
					edge[k][j] = (float)(p[(k + 1) % 3][j] - p[k][j]);
			float facing = (edge[0][1] * edge[1][2] - edge[0][2] * edge[1][1]) * normal[0] +
				(edge[0][2] * edge[1][0] - edge[0][0] * edge[1][2]) * normal[1] +
				(edge[0][0] * edge[1][1] - edge[0][1] * edge[1][0]) * normal[2];
			if (facing == 0.f)
				continue;
			for (k = 0; k < 3; k++)
			{
				float to[3] = { centre[0] - p[k][0], centre[1] - p[k][1], centre[2] - p[k][2] };
				float side = (edge[k][1] * to[2] - edge[k][2] * to[1]) * normal[0] +
					(edge[k][2] * to[0] - edge[k][0] * to[2]) * normal[1] +
					(edge[k][0] * to[1] - edge[k][1] * to[0]) * normal[2];
				float length = sqrtf(edge[k][0] * edge[k][0] + edge[k][1] * edge[k][1] + edge[k][2] * edge[k][2]);

				if ((facing > 0.f ? side : -side) < -length)
					break;
			}
			on = k == 3;
		}
		if (!more)
			break;
		chunk += 8 + ((count * 2 + 7) & ~7);
	}
	free(data);
	return on;
}

/* whether a nearer box meets low..high (N64 units, whole, both ends in) */
static inline int nearer_box_meets(const struct nearer_box *box, const int low[3], const int high[3])
{
	return low[0] <= box->maximum[0] && high[0] >= box->minimum[0] && low[1] <= box->maximum[1] &&
		high[1] >= box->minimum[1] && low[2] <= box->maximum[2] && high[2] >= box->minimum[2];
}

/* the highest layer of the nearer batches whose boxes meet low..high (N64
units, whole, both ends in): a run's box first, then its batches'; every
batch of the level while the boxes are missing (short memory); 0 in a
level without nearer panels */
static int nearer_layer_met(const int low[3], const int high[3])
{
	int layers = 0;

	if (!level.nearer_boxes)
	{
		for (int b = 0; b < level.nearer_batch_count; b++)
		{
			const struct level_batch *batch = &level.batches[b];
			int layer = SOLID_LAYER(level.materials[batch->material].flags), k;

			if (layer <= layers)
				continue;
			for (k = 0; k < 3; k++)
				if (low[k] > batch->maximum[k] || high[k] < batch->minimum[k])
					break;
			if (k == 3)
				layers = layer;
		}
		return layers;
	}
	const struct nearer_box *runs = level.nearer_boxes, *boxes = runs + level.nearer_run_count;

	for (int r = 0; r < level.nearer_run_count; r++)
	{
		int end = (r + 1) * NEARER_RUN < level.nearer_batch_count ? (r + 1) * NEARER_RUN : level.nearer_batch_count;

		if (runs[r].layer <= layers || !nearer_box_meets(&runs[r], low, high))
			continue;
		for (int i = r * NEARER_RUN; i < end; i++)
			if (boxes[i].layer > layers && nearer_box_meets(&boxes[i], low, high))
				layers = boxes[i].layer;
	}
	return layers;
}

/* x rounded down, up, to a whole number (floorf's and ceilf's result
without their calls: a nearer look-up's box, a few times an object) */
static inline int floor_whole(float x)
{
	int i = (int)x;

	return (float)i > x ? i - 1 : i;
}

static inline int ceil_whole(float x)
{
	int i = (int)x;

	return (float)i < x ? i + 1 : i;
}

/* A mark (bullet holes, blood, scorch marks, paint: n64_paint.c) lies on
the collision surface it hit and is pulled a few depth steps toward the
eye; a panel drawn two steps a layer nearer covers a mark on it. Most
panels are their collision surface too (to the 1/64 grid), so a mark that
lies on one (mark_on_batch: on a triangle of a nearer batch whose box holds
its centre) is pulled further by the steps of its layer. A mark beside a
panel, or on a wall a panel stands clearly in front of (one drawn but not
collided with, as Boarding Action's), lies on none: it is pulled as before
and stays behind the panel, as in Halo. Its centre in world units, its
plane's unit normal; 0 in a level without nearer panels. Once a mark: it
reads the triangles of the nearer batches whose boxes hold it */
int n64_render_level_nearer_steps(const float centre[3], const float normal[3])
{
	float at[3] = { centre[0] * WORLD_SCALE, centre[1] * WORLD_SCALE, centre[2] * WORLD_SCALE };
	int low[3], high[3], layers = 0;

	if (!level.nearer_batch_count)
		return 0;
	/* (the boxes are in N64 units, whole ones, floor and ceiling of the
	vertices': a unit of slack; the centre's ends rounded inward, then the
	slack added, so a whole-unit test is the same as the exact one) */
	for (int k = 0; k < 3; k++)
	{
		low[k] = ceil_whole(at[k]) - 1;
		high[k] = floor_whole(at[k]) + 1;
	}
	if (!level.nearer_boxes)
	{
		for (int b = 0; b < level.nearer_batch_count; b++)
		{
			const struct level_batch *batch = &level.batches[b];
			int layer = SOLID_LAYER(level.materials[batch->material].flags), k;

			if (layer <= layers)
				continue;
			for (k = 0; k < 3; k++)
				if (low[k] > batch->maximum[k] || high[k] < batch->minimum[k])
					break;
			if (k == 3 && mark_on_batch(b, at, normal))
				layers = layer;
		}
		return NEARER_STEPS * layers;
	}
	const struct nearer_box *runs = level.nearer_boxes, *boxes = runs + level.nearer_run_count;

	for (int r = 0; r < level.nearer_run_count; r++)
	{
		int end = (r + 1) * NEARER_RUN < level.nearer_batch_count ? (r + 1) * NEARER_RUN : level.nearer_batch_count;

		if (runs[r].layer <= layers || !nearer_box_meets(&runs[r], low, high))
			continue;
		for (int i = r * NEARER_RUN; i < end; i++)
			if (boxes[i].layer > layers && nearer_box_meets(&boxes[i], low, high) &&
				mark_on_batch(boxes[i].batch, at, normal))
				layers = boxes[i].layer;
	}
	return NEARER_STEPS * layers;
}

/* whether material m has batches in view (draw_level's material_starts) */
static int material_in_view(int m)
{
	return (m ? level.material_starts[m - 1] : 0) != level.material_starts[m];
}

/* whether what lies within a distance of the eye is all nearer than the fog
begins (a tenth less: tiny3d rounds the fog's range) */
static int before_fog(float distance)
{
	return renderer.fog && distance < renderer.fog_start * 0.9f;
}

/* material m's batches in view, all of them before_fog */
static int material_before_fog(int m)
{
	float most = 0.f;

	for (int i = m ? level.material_starts[m - 1] : 0; i < level.material_starts[m]; i++)
	{
		struct level_batch *batch = &level.batches[level.sorted[i]];
		float squared = 0.f;

		for (int k = 0; k < 3; k++)
		{
			float d = n64_max_f(fabsf(batch->minimum[k] - fog_eye[k]), fabsf(batch->maximum[k] - fog_eye[k]));

			squared += d * d;
		}
		most = n64_max_f(most, squared);
	}
	return before_fog(sqrtf(most) * (1.f / WORLD_SCALE));
}

/* material m's batches in view (draw_level's order), with tiny3d's depth
offset for its layer if it is a nearer copy; of a decal's those that are drawn
before the far hills, or after them */
static void draw_material_batches(int m, int tiled, int after_hills)
{
	int split = renderer.horizon && LEVEL_DECAL(level.materials[m].flags);
	int first = m ? level.material_starts[m - 1] : 0;
	int layers = NEARER_LAYER(level.materials[m].flags);

	if (!material_in_view(m))
		return;
	if (layers)
		t3d_state_set_depth_offset((int16_t)(-NEARER_STEPS * layers));
	for (int i = first; i < level.material_starts[m]; i++)
	{
		int b = level.sorted[i];

		if (split && horizon_decal_far(b) != after_hills)
			continue;
		if (tiled)
			bind_tile(b);
		/* (measuring, "debug_level_parts=2": the materials alone) */
		if (debug_level_parts != 2)
			draw_batch(b);
		renderer.triangles += level.batches[b].triangle_count;
		renderer.batches++;
	}
	if (layers)
		t3d_state_set_depth_offset(0);
}

/* the decals that are so far off that the wall under them can be the hills'
mesh: over the hills */
static __attribute__((noinline)) void draw_far_decals(void)
{
	for (int i = 0; i < level.order_opaque; i++)
	{
		int m = level.material_order[i], far = 0;

		if (!LEVEL_DECAL(level.materials[m].flags))
			continue;
		for (int k = m ? level.material_starts[m - 1] : 0; k < level.material_starts[m] && !far; k++)
			far = horizon_decal_far(level.sorted[k]);
		if (!far)
			continue;
		set_material(m);
		draw_material_batches(m, 0, 1);
	}
}

static void draw_level(T3DViewport *viewport, const struct n64_view *view)
{
	const uint8_t *sight;
	int visible_count = 0;
	int material_count;
	int tiled;
	const T3DFrustum *frustum = &viewport->viewFrustum;
	T3DFrustum past_fog;
	/* (for boxes in the batches' units, in world units) */
	struct view_side sides[6], world_sides[6];
	/* (for the batches of one group or cluster: the sides to ask, and whether
	the fog ends behind them all) */
	const struct view_side *ask[7];
	int within;
	static int no_level = -1;

	/* (a debug flag looked up once) */
	if (no_level < 0)
		no_level = n64_debug_flag("debug_no_level");
	if (!level.data || no_level)
		return;
	for (int k = 0; k < 3; k++)
		fog_eye[k] = (int)floorf(renderer.eye[k] * WORLD_SCALE + 0.5f);
	fog_end_squared_units = renderer.fog_end * WORLD_SCALE * renderer.fog_end * WORLD_SCALE;
	material_count = level.header->material_count;
	glass.clusters = view->visible_clusters;
	glass.cluster_count = view->cluster_count;
	/* (about a painted sky's boxes past the view's far plane, which lies at
	the fog's end: batch_before_sky) */
	if (space.in_view)
	{
		past_fog = *frustum;
		past_fog.planes[5] = space.sight.planes[5];
		frustum = &past_fog;
	}
	/* the batches in view (the eye's potentially visible set of clusters,
	the frustum), but those the level itself hides from the eye's place... */
	sight = level_sight_row(view);
	make_view_sides(frustum, sides, 1.f);
	make_view_sides(frustum, world_sides, WORLD_SCALE);
	for (int c = 0; c < level.header->cluster_count; c++)
	{
		struct level_cluster *cluster = &level.clusters[c];
		/* (in the batches' units: as the six numbers, as its two corners) */
		union { float at[6]; T3DVec3 corner[2]; } box;

		/* (a box out of the view has no cluster in the view: its corner
		farthest inside a side is no less far inside than theirs) */
		if (level.cluster_runs && c % CLUSTER_RUN == 0 && !box_in_view(world_sides, level.cluster_runs[c / CLUSTER_RUN]))
		{
			c += CLUSTER_RUN - 1;
			continue;
		}
		if (!cluster->batch_count)
			continue;
		/* out of the eye's potentially visible set: none of its owners in
		it (one past the BSP's own clusters counts as in it; surfaces no
		cluster listed have none and are always drawn) */
		if (view->visible_clusters && cluster->owner_count)
		{
			int seen = 0;

			for (int k = cluster->first_owner; k < cluster->first_owner + cluster->owner_count && !seen; k++)
			{
				int owner = level.owners[k];

				seen = owner >= view->cluster_count || (view->visible_clusters[owner >> 5] & (1UL << (owner & 31)));
			}
			if (!seen)
				continue;
		}
		if (!box_in_view(world_sides, (const float *)((const uint8_t *)cluster + offsetof(struct level_cluster, minimum))))
			continue;
		for (int k = 0; k < 3; k++)
		{
			box.at[k] = cluster->minimum[k] * WORLD_SCALE;
			box.at[3 + k] = cluster->maximum[k] * WORLD_SCALE;
		}
		if (beyond_fog(cluster->minimum[0], cluster->minimum[1], cluster->minimum[2],
				cluster->maximum[0], cluster->maximum[1], cluster->maximum[2]) && !box_before_sky(&box.corner[0], &box.corner[1]))
			continue;
		renderer.clusters++;
		/* a streamed level's cluster: its chunks in view (each in memory, or
		read now if it may be), their batches as a group's */
		if (level.stream)
		{
			struct level_cluster_chunks *own = &level.cluster_chunks[c];

			for (int k = own->first; k < own->first + own->count; k++)
			{
				struct level_chunk *chunk = &level.chunks[k];
				T3DVec3 chunk_minimum = {{chunk->minimum[0] * WORLD_SCALE, chunk->minimum[1] * WORLD_SCALE, chunk->minimum[2] * WORLD_SCALE}};
				T3DVec3 chunk_maximum = {{chunk->maximum[0] * WORLD_SCALE, chunk->maximum[1] * WORLD_SCALE, chunk->maximum[2] * WORLD_SCALE}};
				int inside;

				if (!t3d_frustum_vs_aabb(&viewport->viewFrustum, &chunk_minimum, &chunk_maximum) ||
					beyond_fog(chunk->minimum[0], chunk->minimum[1], chunk->minimum[2],
						chunk->maximum[0], chunk->maximum[1], chunk->maximum[2]))
					continue;
				if (!stream_chunk(k))
				{
					level.stream_waiting++;
					continue;
				}
				inside = frustum_contains(&viewport->viewFrustum, &chunk_minimum, &chunk_maximum) &&
					within_fog(chunk->minimum[0], chunk->minimum[1], chunk->minimum[2],
						chunk->maximum[0], chunk->maximum[1], chunk->maximum[2]);
				for (int b = chunk->first_batch; b < chunk->first_batch + chunk->batch_count; b++)
				{
					struct level_batch *batch = &level.batches[b];

					if (inside || (t3d_frustum_vs_aabb_s16(&viewport->viewFrustum, batch->minimum, batch->maximum) &&
						!batch_beyond_fog(batch->minimum, batch->maximum)))
						level.visible[visible_count++] = (uint16_t)b;
				}
			}
			continue;
		}
		/* a cluster wholly in view and in the fog's reach: its batches
		without a test each (those were 4% of a 4-player frame) */
		if (frustum_contains(frustum, &box.corner[0], &box.corner[1]) &&
			within_fog(cluster->minimum[0], cluster->minimum[1], cluster->minimum[2],
				cluster->maximum[0], cluster->maximum[1], cluster->maximum[2]))
		{
			for (int b = cluster->first_batch; b < cluster->first_batch + cluster->batch_count; b++)
				if (in_sight(sight, b))
					level.visible[visible_count++] = (uint16_t)b;
			continue;
		}
		/* a big cluster partly in view: its groups first, then the
		batches of those partly in view (build_level_groups) */
		if (level.cluster_group_count && level.cluster_group_count[c])
		{
			int first_group = level.cluster_first_group[c];

			for (int g = first_group; g < first_group + level.cluster_group_count[c]; g++)
			{
				struct level_group *group = &level.groups[g];
				uint16_t *list = level.group_batches + group->first;

				if (!box_in_view(world_sides, (const float *)((const uint8_t *)group + offsetof(struct level_group, minimum))))
					continue;
				for (int k = 0; k < 3; k++)
				{
					box.at[k] = group->minimum[k] * WORLD_SCALE;
					box.at[3 + k] = group->maximum[k] * WORLD_SCALE;
				}
				if (beyond_fog(group->minimum[0], group->minimum[1], group->minimum[2],
						group->maximum[0], group->maximum[1], group->maximum[2]) && !box_before_sky(&box.corner[0], &box.corner[1]))
					continue;
				if (frustum_contains(frustum, &box.corner[0], &box.corner[1]) &&
					within_fog(group->minimum[0], group->minimum[1], group->minimum[2],
						group->maximum[0], group->maximum[1], group->maximum[2]))
				{
					for (int i = 0; i < group->count; i++)
						if (in_sight(sight, list[i]))
							level.visible[visible_count++] = list[i];
					continue;
				}
				/* (the group's box is its batches' boxes together, exactly:
				split_level_group's quarters of a 64th) */
				sides_to_ask(sides, box.at, ask);
				within = batches_within_fog(box.at);
				for (int i = 0; i < group->count; i++)
				{
					if (!in_sight(sight, list[i]))
						continue;
					struct level_batch *batch = &level.batches[list[i]];

					if (batch_in_view(ask, batch) &&
						(within || !batch_beyond_fog(batch->minimum, batch->maximum) || batch_before_sky(batch)))
						level.visible[visible_count++] = list[i];
				}
			}
			continue;
		}
		/* (without the box that its batches make: each asked everything) */
		for (int i = 0; i < 6; i++)
			ask[i] = &sides[i];
		ask[6] = NULL;
		within = 0;
		if (level.cluster_boxes && level.cluster_boxes[c][0] <= level.cluster_boxes[c][3])
		{
			for (int k = 0; k < 6; k++)
				box.at[k] = level.cluster_boxes[c][k];
			sides_to_ask(sides, box.at, ask);
			within = batches_within_fog(box.at);
		}
		for (int b = cluster->first_batch; b < cluster->first_batch + cluster->batch_count; b++)
		{
			if (!in_sight(sight, b))
				continue;
			struct level_batch *batch = &level.batches[b];

			if (batch_in_view(ask, batch) &&
				(within || !batch_beyond_fog(batch->minimum, batch->maximum) || batch_before_sky(batch)))
				level.visible[visible_count++] = (uint16_t)b;
		}
	}
	/* (before the level's far hills the near ones of them) */
	if (renderer.horizon)
		visible_count = horizon_near_batches(level.horizon, visible_count);
	/* ...drawn a material at a time: changing material runs rdpq's RSP
	code in place of tiny3d's and back, which cost more than the batch
	itself when the materials alternated cluster by cluster */
	memset(level.material_starts, 0, (material_count + 1) * sizeof(uint16_t));
	for (int i = 0; i < visible_count; i++)
		level.material_starts[level.batches[level.visible[i]].material + 1]++;
	for (int m = 0; m < material_count; m++)
		level.material_starts[m + 1] += level.material_starts[m];
	for (int i = 0; i < visible_count; i++)
		level.sorted[level.material_starts[level.batches[level.visible[i]].material]++] = level.visible[i];
	/* (material m's batches end at material_starts[m] now), in the order of
	order_level_materials. The level's vertices are in the
	world's place: loaded under the camera's matrix as the viewport left it
	(an identity pushed on it made the same numbers on the RSP, its 16.16
	product by 1 and 0 exact, at a matrix push and pop a view) */
#if LEVEL_MISTS
	int misty = 0;
#endif
	for (int i = 0;; i++)
	{
		/* (the far hills behind all that is opaque) */
		if (i == level.order_opaque && renderer.horizon)
		{
			draw_horizon(level.horizon, viewport, sight);
			/* (then the decals on walls that are the hills' by now) */
			if (level.decals_baked)
				draw_far_decals();
		}
		if (i == level.order_count)
			break;

		int m = level.material_order[i];
		int flags = level.materials[m].flags;
		int any = material_in_view(m);

		/* (a nearer copy is drawn with the material it copies; that
		material is set when either has batches in view) */
		for (int c = level.nearer ? level.nearer[m].first : -1; c >= 0 && !any; c = level.nearer[c].next)
			any = material_in_view(c);
		if (!any)
			continue;
		if ((flags & MATERIAL_OVERLAY) && (debug_untextured || level.materials[m].texture < 0 ||
			!level.sprites[level.materials[m].texture] || n64_debug_flag("debug_no_overlay") ||
			terrain_detail == TERRAIN_MEDIUM || terrain_detail == TERRAIN_LOW))
			continue;
#if LEVEL_MISTS
		if (level.mist_material >= 0 && MATERIAL_MISTY(flags) != misty)
			set_mist_fog(misty = MATERIAL_MISTY(flags));
#endif
		set_material(m);
		if (ENERGY_FIELD(flags) && material_before_fog(m))
			rdpq_mode_fog(0);
		tiled = material_tiled(&level.materials[m]);
		draw_material_batches(m, tiled, 0);
		for (int c = level.nearer ? level.nearer[m].first : -1; c >= 0; c = level.nearer[c].next)
			draw_material_batches(c, tiled, 0);
	}
#if LEVEL_MISTS
	if (misty)
		set_mist_fog(0);
#endif
}

/* the world's far plane in the depth of what the CPU places, world units: as
good as none, as the RSP's (depth_from_w) */
#define NO_FAR_PLANE 1.0e6f

/* the current view as the particles and the paint project (n64_particles.c,
n64_paint.c): the world's, or the first-person weapon's */
static void particle_view(struct n64_particle_view *view, int first_person)
{
	short const *rect = renderer.rects[renderer.view_count - 1];

	for (int k = 0; k < 3; k++)
	{
		view->eye[k] = renderer.eye[k];
		view->right[k] = renderer.right[k];
		view->up[k] = renderer.up[k];
		view->forward[k] = renderer.forward[k];
	}
	view->pixels_per_unit = renderer.pixels_per_unit;
	/* (the pixels per unit are the height's; across, as wide as a pixel
	shows) */
	view->x_scale = 1.f / display_pixel_aspect();
	view->x0 = rect[0];
	view->y0 = rect[1];
	view->x1 = rect[2];
	view->y1 = rect[3];
	view->center_x = (rect[0] + rect[2]) * 0.5f;
	view->center_y = (rect[1] + rect[3]) * 0.5f;
	view->z_near = first_person ? 0.01171875f : renderer.z_near;
	view->z_far = first_person ? 16.f : NO_FAR_PLANE;
	view->z_most = first_person ? 16.f : renderer.z_far;
	/* (a view's near plane without a scope) */
	const float usual_near = 0.0625f;

	view->z_least = n64_min_f(view->z_near, usual_near) * 2.f;
	view->depth_pull = view->z_near > usual_near ? view->z_near * (1.f / (usual_near * 32768.f)) : 0.f;
	view->fog_start = renderer.fog && !first_person ? renderer.fog_start : 0.f;
	view->fog_end = renderer.fog && !first_person ? renderer.fog_end : 0.f;
	view->local_player = renderer.local_player;
	view->first_person = first_person;
	view->chunky = renderer.unstretched;
	view->chunky_scale = renderer.unstretched ?
		(float)chunky_width(rect[2] - rect[0]) / (float)(rect[2] - rect[0]) : 1.f;
}

/* The depth's row of the projection, with no far plane. With one (200 world
units), clip z was w times 1.0006 less twice the near plane, and the RSP cut
each term of that row's product with the camera to 1 / 65536: times a level
corner's place in the world, thousands of N64 units, z was some tenths of a
unit off against w. That moved the depth of the whole level by up to 13 steps
at 4 to 7 world units, and more nearer, against the objects', which stand near
their matrix's origin, and against what the CPU places: a boulder's foot was
seen through the cliff's edge before it, a teleporter's field through the lip
of its frame. Without a far plane the row is w's own, the RSP cuts z and w
alike, and z / w keeps only the near plane's term. (A triangle wholly past the
far plane was left out by the RSP. Now the CPU's culling alone says what is
too far, a whole box at a time.) */
static void depth_from_w(T3DViewport *viewport, float z_near)
{
	viewport->matProj.m[2][2] = viewport->matProj.m[2][3];
	viewport->matProj.m[3][2] = -2.f * z_near;
}

/* The projection's range. The RSP multiplies the projection by the camera,
and each vertex by their product, in tiny3d's 16.16 fixed point, which
saturates past +-32768. The level's vertices are in the world's place, so
that product's translation holds the eye's place in the world (N64 units)
times the projection's scale, 1 / the tangent of half the field of view:
across, 1.43 at Halo's 70 degrees, 3.17 in a 2x zoom, 13.1 in the sniper
rifle's 8x. It saturated wherever the eye was farther from the world's
origin across the view than 512 units / that scale (161 at 2x: Blood
Gulch's far end; 39 at 8x: most of that map), or up the view than 512 /
its scale up the view (a level high above the origin, a steep look in a
split screen), and the level slid against the objects (each drawn from the
eye, in range) by what was cut off: its floor gone from under them, its
motion the wrong way as the view turned; past the room left, no level at
all. Only such a view is changed: its projection is halved until the
translation fits (PROJECTION_RANGE: the float product and the RSP's fixed
one differ by less than a unit), and every other view reaches the RSP as
before. A scaled projection scales a vertex's x, y, z and w alike: the
RSP's clip tests (x and y against w), its divide by w and the depth (z / w)
are the same in exact arithmetic, and the w normalisation
(t3d_viewport_set_w_normalize) is scaled up by the same factor, so the w the
RSP inverts is the one it was, up to the rounding of tiny3d's 16-bit gain.
The fog, taken from this projection (apply_fog), keeps its band, but the
RSP reads it from the integer part of clip z, so its steps grow by the
factor. And each halving costs the product a bit of its fraction: a corner
of the level is that much nearer or farther, by its place in the world, in z
and w alike (depth_from_w) -- up to 6 depth steps at 4 to 7 units against an
object there, in a view the level was missing from before */
#define PROJECTION_RANGE 32766.f

static void fit_projection(T3DViewport *viewport, const struct n64_view *view)
{
	const T3DMat4 *m = &viewport->matCamProj;
	float reach = 0.f, scale = 1.f;

	if (!level.data)
		return;
	/* (the translation's four components) */
	for (int k = 0; k < 4; k++)
		reach = fmaxf(reach, fabsf(m->m[3][k]));
	while (reach * scale >= PROJECTION_RANGE && scale > 1.f / 256.f)
		scale *= 0.5f;
	if (scale == 1.f)
		return;
	for (int i = 0; i < 4; i++)
	{
		for (int k = 0; k < 4; k++)
			viewport->matProj.m[i][k] *= scale;
	}
	t3d_viewport_set_w_normalize(viewport, view->z_near * WORLD_SCALE * scale, view->z_far * WORLD_SCALE * scale);
}

/* tiny3d multiplies each vertex's clip w by 2 / (near + far) and keeps 16
fraction bits (t3d_viewport_set_w_normalize); its screen and depth scales
take the same factor, so the screen place (x / w) and the depth (z / w)
are the same. With the title's planes (0.02 and 200 world units, times its
scene's scale) a corner a few tenths of a unit from the eye had a few
hundred steps of w, and its place on the screen was as coarse. A view
whose scene spans far less than its planes asks for a smaller range here:
the same projection, only the RSP's rounding changes, the near w finer
and the far 1 / w coarser. 0: the planes' */
static float next_view_w_range;

void n64_render_next_view_w_range(float range)
{
	next_view_w_range = range > 0.f ? range * WORLD_SCALE : 0.f;
}

void n64_render_view(const struct n64_view *view)
{
	T3DViewport *viewport;
	T3DVec3 eye, target, up;
	uint8_t white[4] = {0xFF, 0xFF, 0xFF, 0xFF};
	float w_range = next_view_w_range;

	next_view_w_range = 0.f;

	/* (the audio fed between views: a 4-player frame is long) */
	n64_sound_poll();
	if (renderer.view_count >= MAXIMUM_VIEWS)
		return;
	flush_draws();
	stretch_view();
	hud_3d_phase();
	renderer.rects[renderer.view_count][0] = view->x0;
	renderer.rects[renderer.view_count][1] = view->y0;
	renderer.rects[renderer.view_count][2] = view->x1;
	renderer.rects[renderer.view_count][3] = view->y1;
	viewport = &renderer.viewports[renderer.view_count++];
	if (!(renderer.frame_index % 30) && n64_debug_flag("debug_stats"))
	{
		debugf("view %d: at %.2f %.2f %.2f forward %.2f %.2f %.2f up %.2f %.2f %.2f fov %.2f rect %d,%d-%d,%d\n",
			renderer.view_count - 1, view->position[0], view->position[1], view->position[2],
			view->forward[0], view->forward[1], view->forward[2], view->up[0], view->up[1], view->up[2],
			view->vertical_field_of_view, view->x0, view->y0, view->x1, view->y1);
	}
	t3d_viewport_set_area(viewport, view->x0, view->y0, chunky_width(view->x1 - view->x0), view->y1 - view->y0);
	renderer.unstretched = renderer.chunky != 0;
	/* the view's shape on the screen (in chunky mode drawn half as wide) */
	renderer.aspect = (float)(view->x1 - view->x0) / (float)(view->y1 - view->y0) * display_pixel_aspect();
	/* (the far plane stays the game's: tiny3d does not clip at it, so big
	triangles across a near far plane came and went as the eye moved; what
	lies wholly past the fog's end is left out instead, beyond_fog) */
	t3d_viewport_set_perspective(viewport, view->vertical_field_of_view, renderer.aspect,
		view->z_near * WORLD_SCALE, view->z_far * WORLD_SCALE);
	if (w_range > 0.f)
		t3d_viewport_set_w_normalize(viewport, 0.f, w_range);
	renderer.fov = view->vertical_field_of_view;
	renderer.z_near = view->z_near;
	renderer.z_far = view->z_far;
	renderer.local_player = view->local_player_index;
#if LEVEL_MISTS
	renderer.tick = view->tick;
#endif
	renderer.world_particles_drawn = 0;
	long_object_count = 0;
	renderer.eye[0] = view->position[0];
	renderer.eye[1] = view->position[1];
	renderer.eye[2] = view->position[2];
	level.objects_seen = NULL;
	renderer.pixels_per_unit = (view->y1 - view->y0) * 0.5f / tanf(view->vertical_field_of_view * 0.5f);
	eye = (T3DVec3){{view->position[0] * WORLD_SCALE, view->position[1] * WORLD_SCALE, view->position[2] * WORLD_SCALE}};
	target = (T3DVec3){{eye.v[0] + view->forward[0] * WORLD_SCALE, eye.v[1] + view->forward[1] * WORLD_SCALE,
		eye.v[2] + view->forward[2] * WORLD_SCALE}};
	up = (T3DVec3){{view->up[0], view->up[1], view->up[2]}};
	if (debug_overview && renderer.view_count == 1)
	{
		/* the first view looks down on the whole level from above */
		eye = (T3DVec3){{0, -12 * WORLD_SCALE, 30 * WORLD_SCALE}};
		target = (T3DVec3){{0, 0, 0}};
		up = (T3DVec3){{0, 0, 1}};
	}
	t3d_viewport_look_at(viewport, &eye, &target, &up);
	/* Paint and particles must project through the same orthonormal camera
	   as world geometry. Incoming forward/up need not be perpendicular
	   (notably pitched debug/chase views); Tiny3D corrects them here. */
	for (int k = 0; k < 3; k++)
	{
		renderer.right[k] = viewport->matCamera.m[k][0];
		renderer.up[k] = viewport->matCamera.m[k][1];
		renderer.forward[k] = -viewport->matCamera.m[k][2];
		renderer.eye[k] = eye.v[k] / WORLD_SCALE;
		renderer.cull_eye[k] = renderer.eye[k];
		renderer.cull_shift[k] = 0.f;
	}
#if MIST_ON_FEET
	/* (level.mist_material: only with a level. With three or four views legs
	are a few pixels long: the floor's mist alone) */
	feet.count = 0;
	feet.room = level.data && level.mist_material >= 0 && renderer.view_total < 3 ? MAXIMUM_FEET : 0;
#endif
	{
		/* the frustum's far plane from the eye and its direction: tiny3d
		takes it as the difference of two projection rows that agree to
		four digits with Halo's near plane, so in floats it landed anywhere
		and moved as the eye turned -- the distant level and objects came
		and went from frame to frame */
		float fx = target.v[0] - eye.v[0], fy = target.v[1] - eye.v[1], fz = target.v[2] - eye.v[2];
		float length = sqrtf(fx * fx + fy * fy + fz * fz);
		float far = (renderer.fog && renderer.fog_end < view->z_far ? renderer.fog_end : view->z_far) * WORLD_SCALE;

		if (length > 0.f)
		{
			fx /= length, fy /= length, fz /= length;
			viewport->viewFrustum.planes[5] = (T3DVec4){{-fx, -fy, -fz, fx * eye.v[0] + fy * eye.v[1] + fz * eye.v[2] + far}};
			if (view->z_near_game > 0.f)
				viewport->viewFrustum.planes[4] = (T3DVec4){{fx, fy, fz,
					-(fx * eye.v[0] + fy * eye.v[1] + fz * eye.v[2]) - view->z_near_game * WORLD_SCALE}};
		}
	}
	/* (after the frustum: it and matCamProj keep the unscaled projection,
	for the CPU's culling; matProj and the w normalisation carry the RSP's) */
	depth_from_w(viewport, view->z_near * WORLD_SCALE);
	fit_projection(viewport, view);
	t3d_viewport_attach(viewport);
	/* the vertex colours are the lighting: no lights, a white ambient --
	set with tiny3d's other settings for the view, before the RDP's (the
	fog's colour, the sky, the level's first material): each change between
	tiny3d's commands and rdpq's has the RSP swap the one's code and state
	for the other's */
	t3d_light_set_ambient(white);
	t3d_light_set_count(0);
	apply_fog();
	if (!blank_frame)
	{
		if (!open_sky_shown())
			draw_sky(view);
		draw_space_sky(view);
	}
	rdpq_set_env_color(RGBA32(0xFF, 0xFF, 0xFF, 0xFF));
	render_phase(PHASE_LEVEL);
	if (!blank_frame)
		draw_level(viewport, view);
	if (!blank_frame)
	{
		/* the game's decals (bullet holes, blood, scorch marks) and paint,
		on the level before the objects: n64_paint.c draws them a little
		toward the eye, and the objects in front of them then cover them
		(after the objects, the pull showed them over a player against the
		wall) */
		struct n64_particle_view marks, near_marks;

		particle_view(&marks, 0);
		/* (before a level's far hills they fade out where a view without
		those ends: a mark is a pixel there, and after a fight there are
		dozens) */
		near_marks = marks;
		if (renderer.horizon)
		{
			near_marks.fog_start = renderer.near_fog_start;
			near_marks.fog_end = renderer.visible_range;
		}
		n64_paint_draw(&near_marks);
		/* (SCREEN CHEAT: a shooter's shadow, its body unseen -- on the
		level, under whatever stands in front of it, as the decals) */
		if (n64_screen_cheat_shadows)
			n64_screen_cheat_shadows(&marks);
	}
	render_phase(PHASE_OBJECTS);
	renderer.first_person = 0;
	renderer.viewport = viewport;
	renderer.current_texture = -2;
}

/* models: textured, shaded by their baked sky light, one RDP cycle. Halo's
two-sided shaders (tools/n64/models.py) are drawn without back-face
culling. A player's colour is the upper half of a texture's palette times
that colour (Halo tints where the multipurpose map says): a palette of its
own, made for the draw, in a ring that lasts the frames in flight. */
#define PALETTES_PER_FRAME 256

static unsigned long current_color;
static uint16_t palettes[FRAMES_IN_FLIGHT][PALETTES_PER_FRAME][16] __attribute__((aligned(16)));

/* the shield's flash on the draw use_setup is given (0: none; 1 to 255,
the palette toward the flare's colour, flash_color: flush_draws) */
static unsigned setup_flash;
static unsigned long flash_color;

static uint16_t *tinted_palette(sprite_t *sprite, unsigned long color)
{
	uint16_t *source = sprite_get_palette(sprite), *palette;
	unsigned r = (color >> 16) & 0xFF, g = (color >> 8) & 0xFF, b = color & 0xFF;
	int flash = (int)((color >> 24) & 0xFF);

	if (!source || palette_count >= PALETTES_PER_FRAME)
		return NULL;
	palette = palettes[renderer.frame_index % FRAMES_IN_FLIGHT][palette_count++];
	for (int i = 0; i < 16; i++)
	{
		uint16_t c = source[i];

		if (i >= 8)
		{
			unsigned cr = n64_div255(((c >> 11) & 31) * r), cg = n64_div255(((c >> 6) & 31) * g);
			unsigned cb = n64_div255(((c >> 1) & 31) * b);

			c = (uint16_t)((cr << 11) | (cg << 6) | (cb << 1) | (c & 1));
		}
		if (flash)
		{
			int fr = (c >> 11) & 31, fg = (c >> 6) & 31, fb = (c >> 1) & 31;

			fr += ((int)((flash_color >> 19) & 31) - fr) * flash >> 8;
			fg += ((int)((flash_color >> 11) & 31) - fg) * flash >> 8;
			fb += ((int)((flash_color >> 3) & 31) - fb) * flash >> 8;
			c = (uint16_t)((fr << 11) | (fg << 6) | (fb << 1) | (c & 1));
		}
		palette[i] = c;
	}
	data_cache_hit_writeback(palette, sizeof(uint16_t) * 16);
	return palette;
}

/* a batch's render mode and texture, unless they are the ones in force; a
player's colour on a MATERIAL_CHANGE_COLOR texture (color 0xRRGGBB; white
leaves it as it is) */
static int current_model_mode = -1;
static int current_model_opacity = -1;
/* (the translucent glows' PRIM alpha in force: GLOW_ALPHA as their mode's
block sets it) */
static int current_glow_alpha = GLOW_ALPHA;
/* (the shield's colour in PRIM, with the shields' combiner in force over the
translucent glows' mode, SHIELD_SLIDES: the one with the sliding noise; -1:
that mode's own) */
#define SHIELD_SLIDES 0x1000000
static long current_shield_color = -1;

/* (with the map's models, load_models: the RSP done with them) */
static void free_tinted_glow_modes(void)
{
	for (int mode = MODEL_TINTED_GLOW; mode <= MODEL_TINTED_GLOW_FOG; mode++)
	{
		if (model_modes[mode])
			rspq_block_free(model_modes[mode]);
		model_modes[mode] = NULL;
	}
	current_model_mode = -1;
}

static void use_setup(struct loaded_model *loaded, int b, struct model_batch *batch, unsigned long color)
{
	/* (the texture and the flags: model batches use flags up to MATERIAL_BLEND) */
	int key = (batch->texture << 12) | (batch->flags & 0xFFF);
	sprite_t *sprite = debug_untextured || batch->texture < 0 ? NULL : models.sprites[batch->texture];
	unsigned char opacity = (unsigned char)(color >> 24);
	int mode = model_mode(batch->texture >= 0 ? sprite : NULL, batch->flags, opacity);
	int slides = sprite && (batch->flags & MATERIAL_SLIDE);
	/* (in the queue it stands where its mode with the fog does, after what is
	opaque) */
	if (ENERGY_FIELD(batch->flags) && (color & 0xFFFFFF) == 1 && mode == NUMBER_OF_MODEL_MODES + MODEL_MODE_BLEND)
		mode = MODEL_MODE_BLEND;
	long shield_color = batch->flags & MATERIAL_SHIELD ? (long)(color & 0xFFFFFF) | (slides ? SHIELD_SLIDES : 0) : -1;
	color &= 0xFFFFFF;

	if (!(batch->flags & MATERIAL_CHANGE_COLOR))
		color = 0xFFFFFF;
	if (setup_flash)
	{
		static unsigned long palette_flash_color;

		color |= (unsigned long)setup_flash << 24;
		/* (the palette's flash colour too: another body's may differ) */
		if ((flash_color & 0xFFFFFF) != palette_flash_color)
		{
			palette_flash_color = flash_color & 0xFFFFFF;
			current_color = 0xFFFFFFFF;
		}
	}
	if (renderer.current_texture == -2)
		current_model_mode = -1;
	/* (after a shield another glow takes its mode's combiner back) */
	if (mode != current_model_mode || (current_shield_color >= 0 && shield_color < 0))
	{
		rspq_block_run(model_modes[mode]);
		/* (the title's sky, its textured batches and its galaxy: sky_dither;
		the mode is the sky's alone, and the next mode's block sets the
		dither again) */
		if ((batch->flags & MATERIAL_SKY) && mode < MODEL_CLOAK_FIRST &&
			(mode % MODEL_MODES_WITH_DEPTH == MODEL_MODE_TEXTURED || mode % MODEL_MODES_WITH_DEPTH == MODEL_MODE_GLOW))
			rdpq_mode_dithering(sky_dither);
		current_shield_color = -1;
		current_model_mode = mode;
		current_model_opacity = -1;
		current_glow_alpha = GLOW_ALPHA;
	}
	if (mode >= MODEL_CLOAK_FIRST)
	{
		int alpha = batch->flags & MATERIAL_BLEND ? (opacity * GLOW_ALPHA + 127) / 255 : opacity;
		if (alpha != current_model_opacity)
		{
			rdpq_set_prim_color(RGBA32(255, 255, 255, alpha));
			current_model_opacity = alpha;
		}
	}
	else if (mode % MODEL_MODES_WITH_DEPTH == MODEL_MODE_BLEND && shield_color >= 0)
	{
		/* The glows' mode with a shield's combiner: from its colour (PRIM) to
		white by the texel's intensity, as Halo's added light is palest at the
		rim, at the texel's alpha. The noise that slides over it (TEX1) moves
		that intensity about its value, by 1 + the noise - its mean (SHADE,
		the vertices'), in a cycle more: past white, up to 1.5, it is clamped
		only at the end, so it is never the second cycle's factor (as that, 1
		and more would be read as less than 0). Set here and not recorded: a
		mode of its own would keep room on every map, where few draw a shield */
		if (current_shield_color < 0 || ((current_shield_color ^ shield_color) & SHIELD_SLIDES))
		{
			if (slides)
				rdpq_mode_combiner(RDPQ_COMBINER2((TEX1, SHADE, TEX0, TEX0), (0, 0, 0, TEX0),
					(ONE, COMBINED, PRIM, COMBINED), (0, 0, 0, COMBINED)));
			else
				rdpq_mode_combiner(RDPQ_COMBINER1((ONE, PRIM, TEX0, PRIM), (0, 0, 0, TEX0)));
		}
		if (shield_color != current_shield_color)
			rdpq_set_prim_color(RGBA32((shield_color >> 16) & 0xFF, (shield_color >> 8) & 0xFF, shield_color & 0xFF, 255));
		current_shield_color = shield_color;
	}
	else if (mode % MODEL_MODES_WITH_DEPTH == MODEL_MODE_BLEND)
	{
		/* (a teleporter's field at full alpha: its texture holds its opacity) */
		int alpha = batch->flags & MATERIAL_SLIDE ? ENERGY_ALPHA : GLOW_ALPHA;

		if (alpha != current_glow_alpha)
		{
			rdpq_set_prim_color(RGBA32(255, 255, 255, alpha));
			current_glow_alpha = alpha;
		}
	}
	if (key != renderer.current_texture || (color == 0xFFFFFF && current_color != 0xFFFFFF))
	{
		rspq_block_run(loaded->setups[b]);
		if (slides)
			slide_tile(batch->flags & MATERIAL_SHIELD ? TILE1 : TILE0, models.slides, models.header->slide_count,
				batch->texture, models.textures[batch->texture].width, models.textures[batch->texture].height);
		renderer.current_texture = key;
		current_color = 0xFFFFFF;
	}
	if (color != current_color && sprite)
	{
		uint16_t *palette = tinted_palette(sprite, color);

		if (palette)
		{
			rdpq_tex_upload_tlut(palette, 0, 16);
			/* (upload_sprite) */
			rdpq_sync_load();
		}
		current_color = color;
	}
}

#if MIST_ON_FEET
/* What a body's feet get of the ground mist: their own triangles, and their
shins', a second time over themselves in the mist's colour. The same corners
under the same matrices are the same pixels at the same depth: a step nearer
they pass over what they have drawn, and over nothing that is before it: no
floor, no wall, no ramp. (The decal test, with no step, lets more through: on
a floor seen flat, a line of it before a sole that is a little in it.)
FOOT_SHARE of the mist's colour at the sole and less with the height, none from
FOOT_TOP on (where the mist ends on what stands in it: level_mist.py TOP), as
Halo's; near the eye less, as Halo's, but not none: the floor beside it has its
mist there too.
The height is a corner's in a body at rest, once for all: what a step or a
ramp lifts a foot by makes the whole leg's colour weaker. Up to FOOT_NODE the
ankle is over the floor of one that stands; from there on, less, and none from
twice that.
Only bodies in the current view that are in the mist are noted, in games of
one and two players, and not where FOOT_TOP is under FOOT_LEAST pixels: on a
level without a mist, one test */
#define FOOT_TOP 0.225f
#define FOOT_SHARE 0.5f
#define FOOT_CLEAR 2.f
#define FOOT_NODE 0.1f
#define FOOT_LEAST 3.f

static void mist_feet_free(void)
{
	for (int k = 0; k < 2; k++)
	{
		if (feet.legs[k])
			rspq_block_free(feet.legs[k]);
		feet.legs[k] = NULL;
	}
	if (feet.mode)
		rspq_block_free(feet.mode);
	feet.mode = NULL;
	if (feet.corners)
		free_uncached(feet.corners);
	feet.corners = NULL;
	feet.model = -1;
}

/* The two legs of a body's model, from its loaded data: of the triangles that
lie wholly on a shin and its foot, the corners -- one each, where the model has
one for each texture place and normal --, their alpha the mist at their height
at rest, and a block that draws them. Once a level, at the first body in its
mist: the games' bodies are all of one model */
#define LEG_CORNERS 32
#define LEG_TRIANGLES 64

static __attribute__((noinline, cold)) void mist_feet_record(const struct n64_object *object, struct model_record *model)
{
	const struct loaded_model *loaded = &models.loaded[model - models.models];
	/* (a leg's corners by node: the shin's, then the foot's, where in the
	vertex cache each goes; its triangles by them) */
	struct { int16_t at[2][LEG_CORNERS][3]; int count[2], triangles; uint8_t corners[LEG_TRIANGLES][3]; } leg;
	struct n64_foot_node nodes[2][2];

	feet.model = object->model_tag_index;
	n64_render_body_feet(object->key, nodes);
	rspq_block_begin();
	rdpq_mode_begin();
	rdpq_set_mode_standard();
	/* (with a blender, the depth test of see-through things: only what is
	nearer passes, without the tolerance that solid ones have) */
	rdpq_mode_zbuf(true, false);
	rdpq_mode_dithering(DITHER_SQUARE_SQUARE);
	rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, PRIM), (PRIM, 0, SHADE, 0)));
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_mode_end();
	t3d_state_set_drawflags(T3D_FLAG_SHADED | T3D_FLAG_DEPTH | T3D_FLAG_CULL_BACK);
	/* (it would put its own alpha into the corners') */
	t3d_fog_set_enabled(false);
	feet.mode = rspq_block_end();
	/* (zero: the texture places and normals, which nothing here uses, and the
	second half of an odd last pair) */
	feet.corners = malloc_uncached(sizeof(T3DVertPacked) * 2 * LEG_CORNERS);
	if (feet.corners)
		memset(feet.corners, 0, sizeof(T3DVertPacked) * 2 * LEG_CORNERS);
	for (int k = 0; k < 2 && feet.corners; k++)
	{
		T3DVertPacked *pairs = feet.corners + k * LEG_CORNERS;
		float sole = 1000.f;

		leg.count[0] = leg.count[1] = leg.triangles = 0;
		if (nodes[k][0].node < 0 || nodes[k][1].node < 0)
			continue;
		for (int b = model->first_batch; b < model->first_batch + model->far_first; b++)
		{
			const struct model_batch *batch = &models.batches[b];
			const uint8_t *index = loaded->data + model->vertex_bytes + batch->index_offset;

			for (int i = 0; i < batch->triangle_count * 3; i += 3)
			{
				uint8_t corner[3];
				int found = 0;

				for (; found < 3; found++)
				{
					const struct model_segment *segment = &models.segments[batch->first_segment];
					const struct model_segment *end = segment + batch->segment_count;
					int part, slot = index[i + found], at;
					const int16_t *place;

					while (segment < end && (slot < segment->slot || slot >= segment->slot + segment->count))
						segment++;
					if (segment == end || (segment->node != nodes[k][0].node && segment->node != nodes[k][1].node))
						break;
					part = segment->node == nodes[k][1].node;
					slot -= segment->slot;
					place = (const int16_t *)((const T3DVertPacked *)loaded->data + segment->vertex_pair_offset + slot / 2) + (slot & 1) * 4;
					for (at = 0; at < leg.count[part] && memcmp(leg.at[part][at], place, sizeof(leg.at[part][at])); at++)
						;
					if (at == LEG_CORNERS)
						break;
					if (at == leg.count[part])
						memcpy(leg.at[part][leg.count[part]++], place, sizeof(leg.at[part][at]));
					corner[found] = (uint8_t)(part << 7 | at);
				}
				if (found == 3 && leg.triangles < LEG_TRIANGLES)
					memcpy(leg.corners[leg.triangles++], corner, 3);
			}
		}
		if (!leg.triangles)
			continue;
#define LEG_HEIGHT(part, at) (nodes[k][part].up[3] + (leg.at[part][at][0] * nodes[k][part].up[0] + \
	leg.at[part][at][1] * nodes[k][part].up[1] + leg.at[part][at][2] * nodes[k][part].up[2]) * (1.f / MODEL_SCALE))
		for (int at = 0; at < leg.count[1]; at++)
			sole = n64_min_f(sole, LEG_HEIGHT(1, at));
		for (int part = 0; part < 2; part++)
		{
			for (int at = 0; at < leg.count[part]; at++)
			{
				T3DVertPacked *pair = pairs + (part ? (leg.count[0] + 1) / 2 : 0) + at / 2;
				float share = 1.f - (LEG_HEIGHT(part, at) - sole) * (1.f / FOOT_TOP);
				uint32_t color = 0xFFFFFF00 | (int)(n64_max_f(0.f, n64_min_f(share, 1.f)) * 255.f);

				memcpy(at & 1 ? pair->posB : pair->posA, leg.at[part][at], sizeof(pair->posA));
				if (at & 1)
					pair->rgbaB = color;
				else
					pair->rgbaA = color;
			}
		}
		feet.nodes[k] = nodes[k][1].node;
		feet.rest[k] = nodes[k][1].up[3] - sole;
		rspq_block_begin();
		for (int part = 0, slot = 0; part < 2; part++)
		{
			t3d_matrix_set(t3d_segment_address(SEGMENT_NODE_MATRICES, (void *)(nodes[k][part].node * sizeof(T3DMat4FP))), true);
			t3d_vert_load(pairs + slot / 2, slot, (leg.count[part] + 1) & ~1);
			slot += (leg.count[part] + 1) & ~1;
		}
		for (int i = 0; i < leg.triangles; i++)
		{
			int slots[3];

			for (int c = 0; c < 3; c++)
				slots[c] = (leg.corners[i][c] & 127) + (leg.corners[i][c] >> 7 ? (leg.count[0] + 1) & ~1 : 0);
			t3d_tri_draw(slots[0], slots[1], slots[2]);
		}
		t3d_tri_sync();
		feet.legs[k] = rspq_block_end();
	}
}

/* how high a node is, world units (two reads: the matrices are not in the
cache) */
static inline float matrix_height(const T3DMat4FP *matrix)
{
	int32_t up = (int32_t)(*(const volatile uint16_t *)&matrix->m[3].i[2] << 16 | *(const volatile uint16_t *)&matrix->m[3].f[2]);

	return (float)up * (1.f / (65536.f * WORLD_SCALE));
}

/* (on its own: grown into its caller it moved what is in every frame off its
place in the program) */
static __attribute__((noinline, cold)) void draw_mist_feet(void)
{
	uint32_t mist = (uint32_t)level.header->mist[0] << 24 | (uint32_t)level.header->mist[1] << 16 | (uint32_t)level.header->mist[2] << 8;
	/* (tiny3d's matrix stack, past the camera's, and its depth offset: as
	flush_draws has them) */
	int stack = 0, current_offset = 0;

	rspq_block_run(feet.mode);
	for (const struct mist_body *body = feet.at, *end = body + feet.count; body < end; body++)
	{
		T3DMat4FP *matrices = matrices_at(body->matrices);
		int moved = matrices_moved(body->matrices), offset = 1, set = 0;
		float much = FOOT_SHARE * 255.f, near = body->distance_squared * (1.f / (FOOT_CLEAR * FOOT_CLEAR));

		if (near < 1.f)
			much *= n64_max_f(0.4f, near * (3.f - 2.f * sqrtf(near)));
		/* (the steps: the depths in the z-buffer are rounded, to a step at 16
		times the near plane's distance and to twice as much at half of it;
		from twice that far on one step, for a foot is nearer than its body) */
		for (float far = 1024.f * renderer.z_near * renderer.z_near; body->distance_squared < far && offset < 8; far *= 0.25f)
			offset *= 2;
		offset += NEARER_STEPS * body->layer;
		for (int k = 0; k < 2; k++)
		{
			float up, alpha = much;

			if (!feet.legs[k])
				continue;
			up = matrix_height(matrices + feet.nodes[k]) - level.mist_floor;
			if (moved)
				up += matrix_height(matrices - 1);
			if (up > feet.rest[k])
				alpha *= 1.f - (up - feet.rest[k]) * (1.f / FOOT_TOP);
			if (up > FOOT_NODE)
				alpha *= 2.f - up * (1.f / FOOT_NODE);
			if (up >= 2.f * FOOT_NODE || alpha < 1.f)
				continue;
			if (!set)
			{
				if (stack != 1)
					t3d_matrix_push_pos(1 - stack);
				stack = 1;
				if (moved)
				{
					t3d_matrix_set(matrices - 1, true);
					t3d_matrix_push_pos(1);
					stack = 2;
				}
				t3d_segment_set(SEGMENT_NODE_MATRICES, matrices);
				if (offset != current_offset)
				{
					current_offset = offset;
					t3d_state_set_depth_offset((int16_t)-offset);
				}
				set = 1;
			}
			rdpq_set_prim_color(color_from_packed32(mist | (int)alpha));
			rspq_block_run(feet.legs[k]);
		}
	}
	if (current_offset)
		t3d_state_set_depth_offset(0);
	if (stack)
		t3d_matrix_pop(stack);
	if (renderer.fog)
		t3d_fog_set_enabled(true);
	feet.count = 0;
}
#endif

/* the current view's particles: the world's (with the world's projection,
after its objects) or the first-person ones (after the weapon) */
static void draw_particles(int first_person)
{
	struct n64_particle_view view;

	if (!renderer.view_count)
		return;
	particle_view(&view, first_person);
#if MIST_ON_FEET
	if (feet.count && !first_person)
		draw_mist_feet();
#endif
	n64_particles_draw(&view);
	n64_weapon_details_draw(&view, renderer.frame_index);
	/* (their mode and TMEM -- the whole of it, the palettes' half too --
	are the models' no longer) */
	n64_render_forget_modes();
}

void n64_render_forget_modes(void)
{
	current_model_mode = -1;
	renderer.current_texture = -2;
	current_color = 0xFFFFFFFF;
}

/* the view's geometry that Halo builds each frame (n64_dynamic.c), after its
objects: they are drawn first, their depth under it; the models' mode, texture
and colour are the RDP's no longer after it */
int n64_render_dynamic_view(struct n64_particle_view *view, unsigned long *fog_rgba, unsigned long *frame)
{
	if (!renderer.view_count || renderer.first_person)
		return 0;
	particle_view(view, 0);
	*fog_rgba = color_to_packed32(renderer.horizon ? renderer.horizon_color : renderer.fog_color);
	*frame = renderer.frame_index;
	return 1;
}

void n64_render_dynamic_begin(void)
{
	flush_draws();
	long_objects_draw();
	current_model_mode = -1;
	renderer.current_texture = -2;
	current_color = 0xFFFFFFFF;
}

void n64_render_view_particles(void)
{
	flush_draws();
	if (!renderer.world_particles_drawn)
	{
		long_objects_draw();
		draw_particles(0);
		glass_draw();
		renderer.world_particles_drawn = 1;
	}
	else if (renderer.first_person)
		draw_particles(1);
	/* (its player burns: the last of the 3D, under the HUD) */
	if (renderer.view_count > 0)
	{
		short const *rect = renderer.rects[renderer.view_count - 1];

		n64_burn_edge_draw(renderer.local_player, rect[0], rect[1], rect[2], rect[3]);
	}
}

void n64_render_first_person_begin(void)
{
	T3DViewport *viewport = renderer.viewport;

	if (!viewport)
		return;
	/* the world's objects first, with the world's projection, its particles
	and its glass */
	flush_draws();
	if (!renderer.world_particles_drawn)
	{
		long_objects_draw();
		draw_particles(0);
		glass_draw();
		renderer.world_particles_drawn = 1;
	}
	/* the game's first-person near and far planes (rasterizer.c), and the
	weapon in front of whatever the world put in this view's depth */
	t3d_viewport_set_perspective(viewport, renderer.fov, renderer.aspect, 0.01171875f * WORLD_SCALE, 16.0f * WORLD_SCALE);
	{
		/* The models are drawn from the eye: the camera goes to the RSP
		without its translation, and convert_node_matrices takes the eye from
		each node's place. The RSP multiplies the camera by each node's
		matrix in tiny3d's 16.16 fixed point, and with both in the world's
		place the camera's rounded rotation times a place far from the
		world's origin (Blood Gulch's ends are thousands of N64 units out)
		put the gun a few pixels off, a different few each time the view
		turned by a fraction of a degree. The frustum stays the world's: the
		CPU culls with it */
		T3DMat4 world_camera = viewport->matCamera;

		viewport->matCamera.m[3][0] = 0.f;
		viewport->matCamera.m[3][1] = 0.f;
		viewport->matCamera.m[3][2] = 0.f;
		t3d_viewport_attach(viewport);
		viewport->matCamera = world_camera;
	}
	apply_fog();
	/* (the view's own rectangle: the viewport's scissor; a view narrower than
	the picture -- its rectangle, not the 3D's width, which the 3D
	resolution narrows in every layout -- as a 1-cycle rectangle, which sets
	PRIM: the cloaked and glowing models set theirs again) */
	if (frame_zbuf && renderer.view_count > 0 &&
		renderer.rects[renderer.view_count - 1][2] - renderer.rects[renderer.view_count - 1][0] < frame_zbuf->width)
	{
		clear_depth(1);
		current_model_mode = -1;
		current_model_opacity = -1;
	}
	else
		clear_depth(0);
	renderer.current_texture = -2;
	renderer.first_person = 1;
	render_phase(PHASE_FIRST_PERSON);
}

static void render_object(const struct n64_object *object);
static int standin_queue(const struct n64_object *object);

/* the node matrices converted this frame, by object */
#define CONVERTED_SLOTS 256
static struct converted_matrices
{
	unsigned long frame, key;
	T3DMat4FP *matrices;
} converted[CONVERTED_SLOTS];

/* the frame matrices in other blocks (matrices_many_free): no entry left
pointing into those before */
static void forget_converted_matrices(void)
{
	memset(converted, 0, sizeof(converted));
}

/* The view's first look at the frame's objects (n64_render_game.c). Most of
them are not in a view, and to find that out one by one cost each a call and
most of its record. Here it is one line of the data cache and a few products.
It leaves out only what render_object leaves out too: what is outside the
frustum, past the fog's end or smaller than a pixel and a half. Each test has a
margin of a unit, far more than the floats' rounding. Before far hills nothing
ends with the fog, and what stands past the game's range ends at more pixels than
that (horizon_least_pixels: 2.1 and up on the maps that have hills). The side of
the view that left out the last object is asked first: it often leaves out the
next as well, and the order changes no answer */
void n64_render_sift(const float *first, int stride, int count, unsigned long *kept)
{
	float planes[6][4];
	const float *order[6];
	/* (as render_object: from the eye the objects are culled from, and with the
	drawn eye's shift at the frustum, which is the drawn eye's) */
	float const eye_x = renderer.cull_eye[0], eye_y = renderer.cull_eye[1], eye_z = renderer.cull_eye[2];
	float const range = renderer.fog && !renderer.horizon ? renderer.fog_end + 1.f : 1e9f;
	/* (how many times its radius an object is away when it is that small) */
	float const reach = 2.0f * renderer.pixels_per_unit * (renderer.view_total > 2 ? 0.6f : 1.f) / 1.5f;
	unsigned long bits = 0;

	if (!renderer.viewport)
	{
		memset(kept, 0, (count + 31) / 32 * sizeof(*kept));
		return;
	}
	for (int p = 0; p < 6; p++)
	{
		const float *plane = renderer.viewport->viewFrustum.planes[p].v;

		planes[p][0] = plane[0];
		planes[p][1] = plane[1];
		planes[p][2] = plane[2];
		planes[p][3] = plane[0] * renderer.cull_shift[0] + plane[1] * renderer.cull_shift[1] + plane[2] * renderer.cull_shift[2] +
			(plane[3] + 8.0f) / WORLD_SCALE + 1.f;
		order[p] = planes[p];
	}
	for (int i = 0; i < count; i++, first = (const float *)((const char *)first + stride))
	{
		float const x = first[0], y = first[1], z = first[2], radius = first[3];
		int in = 1;

		for (int p = 0; p < 6; p++)
		{
			const float *plane = order[p];

			if (plane[0] * x + plane[1] * y + plane[2] * z + plane[3] + radius < 0.f)
			{
				in = 0;
				order[p] = order[0];
				order[0] = plane;
				break;
			}
		}
		if (in)
		{
			float const dx = x - eye_x, dy = y - eye_y, dz = z - eye_z;
			float const distance_squared = dx * dx + dy * dy + dz * dz;
			float const seen = radius * reach + 1.f;

			if (distance_squared > (range + radius) * (range + radius) ||
				(distance_squared > seen * seen && distance_squared > (radius + 1.f) * (radius + 1.f)))
				in = 0;
		}
		bits |= (unsigned long)in << (i & 31);
		if ((i & 31) == 31 || i == count - 1)
		{
			kept[i >> 5] = bits;
			bits = 0;
		}
	}
}

/* (render_object's culling passed: the object is in the view) */
static int object_in_view;
int n64_render_first_person_model;
unsigned long n64_render_first_person_matrices;
/* it stands past the game's range (n64_render_object_far) */
static int object_past_range;

/* Room in this frame's node matrices for count more, within a share of them
(1: all): render_object, the stand-ins and the flare's shell all ask here and
then take them (matrices_take). The room is renderer.matrix_room, or the hills'
for an object past the game's range. The views are drawn one after the other:
without a limit the scenery of the first took the room of the last one's own
weapon and arms, or of a player there. So everything but these and the vehicles
(body) leaves the room that those still to come took in the last frame. (Past the
range a body is a player alone) */
static int matrices_fit(int count, int share, int body)
{
	int kept = body ? 0 : renderer.body_matrices_last + BODY_MATRICES_SPARE - renderer.body_matrices;

	if (object_past_range)
		return horizon_matrices_fit(count, share, body);
	count += renderer.matrix_count;
	return count <= renderer.matrix_room / share && count + kept <= renderer.matrix_room;
}

/* count of this frame's node matrices, where they fit (matrices_fit) */
static T3DMat4FP *matrices_take(int count, int body)
{
	T3DMat4FP *taken;

	if (object_past_range)
		return horizon_matrices_take(count, body);
	taken = renderer.matrices[renderer.frame_index % FRAMES_IN_FLIGHT] + renderer.matrix_count;
	renderer.matrix_count += count;
	renderer.body_matrices += body ? count : 0;
	return taken;
}

/* an object's node matrices, if an earlier view of this frame made them */
static T3DMat4FP *matrices_made(unsigned long key)
{
	for (int probe = 0; key && probe < 8; probe++)
	{
		struct converted_matrices *entry = &converted[(key * 2654435761u + probe) % CONVERTED_SLOTS];

		if (entry->frame == renderer.frame_index && entry->key == key)
			return entry->matrices;
	}
	return NULL;
}

int n64_render_object_far(void)
{
	return object_past_range;
}

/* The objects whose model is longer than the vertices' 16 bits reach
(model_record.scale_shift: a beam emitter's pulse, 341 units long, that rises
1,089 units), kept for the end of the view's objects: before what writes no
depth (the hill's band, the particles), which a solid one would cover. Their
nodes' places pass the 512 units a matrix holds and their corners the clip
space's 16 bits, so they are drawn in a space 1 / 2^scale_shift as large about
the eye: the same picture, and with the near and far planes as much nearer the
same depth */
#define LONG_OBJECTS 12
static struct n64_object long_objects[LONG_OBJECTS];
/* those whose model was pushed out after they were kept and found no room
again: a bit each (render_object) */
static unsigned long long_refused;
/* those past the game's range */
static unsigned long long_far;

/* the view's space 1 / 2^shift as large about the eye; 0: as it is */
static void long_viewport_attach(int shift)
{
	T3DMat4FP *buffers = long_viewport._matFP;
	int index = long_viewport._bufferIdx, buffer_count = long_viewport._bufferCount;
	float scale = WORLD_SCALE / (float)(1 << shift);

	long_viewport = *renderer.viewport;
	long_viewport._matFP = buffers;
	long_viewport._bufferIdx = index;
	long_viewport._bufferCount = buffer_count;
	if (shift)
	{
		t3d_viewport_set_perspective(&long_viewport, renderer.fov, renderer.aspect, renderer.z_near * scale,
			renderer.z_far * scale);
		depth_from_w(&long_viewport, renderer.z_near * scale);
		for (int k = 0; k < 3; k++)
			long_viewport.matCamera.m[3][k] = 0.f;
	}
	t3d_viewport_attach(&long_viewport);
	if (renderer.fog)
		t3d_fog_set_range(renderer.fog_start * scale, renderer.fog_end * scale);
}

static void long_objects_draw(void)
{
	int count = long_object_count;

	long_object_count = 0;
	if (!count || !renderer.viewport)
		return;
	flush_draws();
	long_drawing = 1;
	long_refused = 0;
	for (int shift = 1; shift < 16; shift++)
	{
		int attached = 0;

		for (int i = 0; i < count; i++)
		{
			if (models.by_tag[long_objects[i].model_tag_index]->scale_shift != shift)
				continue;
			if (!attached)
				long_viewport_attach(shift);
			attached = 1;
			/* (each says anew whether it is past the game's range) */
			object_past_range = 0;
			render_object(&long_objects[i]);
		}
		if (attached)
			flush_draws();
	}
	long_drawing = 0;
	/* (the world's space and fog again, for what the view draws next) */
	long_viewport_attach(0);
	/* (an obstacle is always shown: by its stand-in) */
	if (long_refused)
	{
		for (int i = 0; i < count; i++)
		{
			object_past_range = long_far >> i & 1;
			if (long_refused & (1UL << i))
				standin_queue(&long_objects[i]);
		}
		flush_draws();
	}
}

int n64_render_object(const struct n64_object *object)
{
	object_past_range = 0;
	object_in_view = 0;
	render_object(object);
	return object_in_view;
}

int n64_render_object_flare_only(const struct n64_object *object)
{
	int in_view;

	flare_only = 1;
	in_view = n64_render_object(object);
	flare_only = 0;
	return in_view;
}

int n64_render_long_models;

int n64_render_model_long(int model_tag_index)
{
	return models.data && model_tag_index >= 0 && model_tag_index < models.tag_count &&
		models.by_tag[model_tag_index] && models.by_tag[model_tag_index]->scale_shift;
}

/* SCREEN CHEAT (n64_render_game.c): the model of what no view draws -- a
living player's body, what it holds -- kept loaded as a drawn actor's is,
not drawn, so that a body that dies and a weapon it drops show at once:
with three or four players no push-out makes room for a model (load_model) */
void n64_render_keep_model(int model_tag_index)
{
	struct model_record *model;

	if (models.data && model_tag_index >= 0 && model_tag_index < models.tag_count &&
		(model = models.by_tag[model_tag_index]) != NULL)
	{
		load_model(model - models.models, N64_TIER_ACTOR, 0);
	}
}

/* (the order render_object reads the node matrices in: NULL, their own) */
static const short *object_node_remap;

/* (the first-person models: their node matrices read through the model's
remapping table from the animation graph's, where the game copied them
into the model's order first, 52 bytes a node, a memcpy each, every frame,
for the renderer to read once) */
int n64_render_object_remapped(const struct n64_object *object, const short *node_remap)
{
	int in_view;

	object_node_remap = node_remap;
	in_view = n64_render_object(object);
	object_node_remap = NULL;
	return in_view;
}

static void render_phase(int phase)
{
	unsigned long now;

	gpu_time_sync();
	now = TICKS_READ();
	switch (renderer.phase)
	{
	case PHASE_LEVEL: renderer.level_ticks += now - renderer.phase_start; break;
	case PHASE_OBJECTS: renderer.object_ticks += now - renderer.phase_start; break;
	case PHASE_FIRST_PERSON: renderer.first_person_ticks += now - renderer.phase_start; break;
	case PHASE_HUD: renderer.hud_ticks += now - renderer.phase_start; break;
	}
	renderer.phase = phase;
	renderer.phase_start = now;
}

void n64_render_flush(void)
{
	flush_draws();
	stretch_view();
}

void n64_render_hud_phase(void)
{
	flush_draws();
	stretch_view();
	hud_display_phase();
	render_phase(PHASE_HUD);
}

/* A view's object batches are queued and drawn sorted by their render
mode, texture and colour (skies first): each change of mode or texture
runs rdpq's RSP code in place of tiny3d's and back, which cost more than
the batches themselves when every object changed it a few times. */
#define MAXIMUM_QUEUED_DRAWS 768

static struct queued_draw
{
	uint32_t order;
	uint32_t color;
	T3DMat4FP *matrices;
	/* batch: the model's batch, and above QUEUED_BATCH its object's nearer
	layer (object_nearer_layer; in bits a model's batch number never reaches,
	so the queue takes no more memory) */
	uint16_t model, batch;
} queued_draws[MAXIMUM_QUEUED_DRAWS];
static uint16_t queued_order[MAXIMUM_QUEUED_DRAWS];
static int queued_count;
/* the nearer layer of the object render_object is queueing (0: none) */
static int queued_layer;
/* (a draw whose model was dropped after it was queued: drop_queued_draws) */
#define DRAW_DROPPED 0xFFFF

static void flush_draws(void);
/* the obstacle render_object is queueing the draws of, in standin_pending
(NULL: none) */
static const struct n64_object *standin_queueing;
static void standin_pending_add(const struct n64_object *object, int model_index);

/* a model dropped with draws of it still queued in this frame (drop_model
flushes the queue first, so none should be): those draws are not drawn,
whatever the model's slot holds by the flush -- an obstacle's are its
stand-in (standin_pending) */
static void drop_queued_draws(int model_index)
{
	for (int i = 0; i < queued_count; i++)
	{
		if (queued_draws[i].model == model_index)
			queued_draws[i].model = DRAW_DROPPED;
	}
}

/* whether a draw of the model is queued (drop_model) */
static int queued_draws_of(int model_index)
{
	for (int i = 0; i < queued_count; i++)
	{
		if (queued_draws[i].model == model_index)
			return 1;
	}
	return 0;
}

/* the batches drawn from a run's first batch (global index): its run */
static inline int batch_run_length(int b)
{
	int length = models.runs ? models.runs[b] & RUN_LENGTH : 1;

	return length ? length : 1;
}

/* (the object being queued, n64_object.key: a shield's batch asks its colour) */
static unsigned long queueing_key;
/* (and its distance from the eye, squared, and its radius: an ENERGY_FIELD's
draw has for its colour whether it is before_fog) */
static float queueing_distance_squared, queueing_radius;

static void queue_draw(int model_index, int b, unsigned long color, T3DMat4FP *matrices)
{
	struct model_record *model = &models.models[model_index];
	struct model_batch *batch = &models.batches[model->first_batch + b];
	sprite_t *sprite = debug_untextured || batch->texture < 0 ? NULL : models.sprites[batch->texture];
	int mode = model_mode(batch->texture >= 0 ? sprite : NULL, batch->flags, (unsigned char)(color >> 24));
	struct queued_draw *draw;

	if (queued_count == MAXIMUM_QUEUED_DRAWS)
	{
		flush_draws();
		/* (the obstacle being queued is one the push-out may still drop in
		this view: kept in standin_pending past the flush, which emptied it) */
		if (standin_queueing)
			standin_pending_add(standin_queueing, model_index);
	}
	draw = &queued_draws[queued_count];
	draw->order = ((uint32_t)!(batch->flags & MATERIAL_SKY) << 31) | ((uint32_t)mode << 26) |
		((uint32_t)(batch->texture & 0xFFFF) << 10) | (batch->flags & 0x3FF);
	/* Alpha lives in the previously unused byte: no larger resident queue. */
	draw->color = (color & 0xFF000000u) |
		(batch->flags & MATERIAL_CHANGE_COLOR ? color & 0xFFFFFF :
		batch->flags & MATERIAL_SHIELD ? n64_shield_color(queueing_key) :
		ENERGY_FIELD(batch->flags) ? !renderer.first_person && before_fog(sqrtf(queueing_distance_squared) + queueing_radius) :
		0xFFFFFF);
	draw->matrices = matrices;
	draw->model = (uint16_t)model_index;
	draw->batch = (uint16_t)(b | queued_layer << QUEUED_LAYER_SHIFT);
	queued_order[queued_count] = (uint16_t)queued_count;
	queued_count++;
}

/* ---------- the shield's flare (Settings: SHIELD FLARE)

Halo draws a body whose shield was hit again through its plasma shader:
gold veins for 2 s, the strength the biped's own function (recent shield
damage, mapped by x^0.25), gone when the shield empties. The game's side
(n64_render_game.c) gives each body its strength (n64_object.flare) and its
colour (n64_render_set_flare_color). The tiers: SIMPLE, the body's
palettes flashed toward the colour (no second draw); STANDARD, the body's
batches drawn again with a scrolled vein texture on a shell, each piece
scaled out about its node and pulled toward the eye (wisps past the
outline, as Halo's pushed shell), or as a decal over the drawn body where
the frame's node matrices run short. A body too small for veins
(FLARE_VEIN_PIXELS), and every body with three or four views (bodies are
small there and a second draw costs the most), gets the flash. OFF: no
texture, nothing queued. */
static unsigned char shield_flare = N64_SHIELD_FLARE_OFF; /* (until a game's start gives it) */
static unsigned long next_flare_color = 0xFF8B3E;

/* a body this many pixels across (2 r ppu / distance) or more: veins; less:
the flash. Veins at least a pixel wide: the texture at half size (twice as
dense) on a body FLARE_DENSE_PIXELS across or more, at twice the size
under half that. The haze, the veins'
glow over the whole body where they blur: none at FLARE_HAZE_NONE pixels
and more, FLARE_HAZE (of 15) at FLARE_HAZE_FULL and less */
#define FLARE_VEIN_PIXELS 40.f
#define FLARE_DENSE_PIXELS 140.f
#define FLARE_HAZE_NONE 120.f
#define FLARE_HAZE_FULL 60.f
#define FLARE_HAZE 5
/* (the shells' share of the frame's node matrices: a half) */
#define FLARE_SHELL_SHARE 2

/* (the view's flashing bodies, by their node matrices, and their flash:
another view may draw the same body's veins, at another fog) */
#define FLASHES 16
static struct
{
	T3DMat4FP *matrices;
	unsigned long color;
} flashes[FLASHES];
static int flash_count;
static unsigned long flash_frame = ~0UL;

/* (the frame and its view) */
#define FLASH_VIEW (renderer.frame_index * 8 + (unsigned long)renderer.view_count)

static void flash_add(T3DMat4FP *matrices, unsigned strength, unsigned long color)
{
	if (flash_frame != FLASH_VIEW)
	{
		flash_frame = FLASH_VIEW;
		flash_count = 0;
	}
	for (int i = 0; i < flash_count; i++)
		if (flashes[i].matrices == matrices)
			return;
	if (flash_count < FLASHES)
	{
		flashes[flash_count].matrices = matrices;
		flashes[flash_count++].color = ((unsigned long)strength << 24) | color;
	}
}

/* (0 or the flash: its strength in the top byte, its colour below) */
static unsigned long flash_of(T3DMat4FP *matrices)
{
	if (flash_frame != FLASH_VIEW)
		return 0;
	for (int i = 0; i < flash_count; i++)
		if (flashes[i].matrices == matrices)
			return flashes[i].color;
	return 0;
}

/* the vein texture: 32x32 IA8, made at the map's load with STANDARD or
FULL -- bright where two smooth periodic noises are about equal, as Halo's
plasma shader makes its veins from two noises: the intensity a narrow core
(white), the alpha a wider glow (the colour) */
static surface_t flare_veins;

static void flare_veins_make(void)
{
	flare_veins = surface_alloc(FMT_IA8, 32, 32);
	if (!flare_veins.buffer)
		return;
	for (int y = 0; y < 32; y++)
	{
		uint8_t *row = (uint8_t *)flare_veins.buffer + y * flare_veins.stride;

		for (int x = 0; x < 32; x++)
		{
			float u = (float)x * (6.2831853f / 32.f), v = (float)y * (6.2831853f / 32.f);
			float a = sinf(u + 2.f * v) + 0.6f * sinf(3.f * u - v + 1.3f) + 0.4f * sinf(2.f * v - 4.f * u + 0.7f);
			float c = sinf(2.f * u - v + 2.1f) + 0.6f * sinf(u + 3.f * v + 0.4f) + 0.4f * sinf(5.f * u + 2.f * v + 2.9f);
			float d = fabsf(a - c), glow = 1.f - d * 1.25f, core = 1.f - d * 3.125f;

			glow = glow < 0.f ? 0.f : glow;
			core = core < 0.f ? 0.f : core;
			row[x] = (uint8_t)(((int)(core * 15.f + 0.5f) << 4) | (int)(sqrtf(glow) * 15.f + 0.5f));
		}
	}
	data_cache_hit_writeback(flare_veins.buffer, 32 * flare_veins.stride);
}

/* the texture with the tier and the level: made with a level loaded and
STANDARD, freed otherwise (the flare modes' blocks are recorded at the start
with the others and kept: record_model_modes) */
static void flare_veins_update(void)
{
	int wanted = level.data && shield_flare >= N64_SHIELD_FLARE_STANDARD;

	/* (the mode, texture and palette in force no longer known: set again by
	the next draw, as after the particles) */
	current_model_mode = -1;
	renderer.current_texture = -2;
	current_color = 0xFFFFFFFF;

	if (wanted && !flare_veins.buffer)
		flare_veins_make();
	else if (!wanted && flare_veins.buffer)
	{
		rspq_wait();
		surface_free(&flare_veins);
		flare_veins = (surface_t){0};
	}
}

void n64_render_set_shield_flare(int tier)
{
	shield_flare = (unsigned char)(tier < 0 ? 0 : tier > N64_SHIELD_FLARE_STANDARD ? N64_SHIELD_FLARE_STANDARD : tier);
	flash_count = 0;
	flare_veins_update();
}

int n64_render_shield_flare(void)
{
	return shield_flare;
}

void n64_render_set_flare_color(unsigned long rgb)
{
	next_flare_color = rgb & 0xFFFFFF;
}

/* a flare's draw: the batch again in its mode, coloured (0xAARRGGBB, the
strength in alpha), the texture's scale (-1 to 1, its scale_log) and the
haze (0 to 15) in the order's low bits */
static void queue_flare(int model_index, int b, unsigned long color, T3DMat4FP *matrices, int mode, int scale, int haze)
{
	struct queued_draw *draw;

	if (queued_count == MAXIMUM_QUEUED_DRAWS)
		flush_draws();
	draw = &queued_draws[queued_count];
	draw->order = (1UL << 31) | ((uint32_t)mode << 26) | ((uint32_t)haze << 4) | (uint32_t)(scale + 8);
	draw->color = color;
	draw->matrices = matrices;
	draw->model = (uint16_t)model_index;
	draw->batch = (uint16_t)(b | queued_layer << QUEUED_LAYER_SHIFT);
	queued_order[queued_count] = (uint16_t)queued_count;
	queued_count++;
}

/* the flare's mode, tiny3d's flags (textured, back faces culled, whatever
the batch before drew), the veins in TMEM (scrolled with time), the colour
(PRIM, its alpha the strength less the haze) and the haze (ENV's alpha) */
static uint32_t current_flare_color, current_flare_order;

static void flare_setup(int mode, unsigned long color, uint32_t order)
{
	int scale = (int)(order & 15) - 8;

	if (current_model_mode != mode || renderer.current_texture != -3 || (order & 15) != (current_flare_order & 15))
	{
		/* (scrolled 14.5 and 9 texels a second, wrapped at the 32-texel tile:
		the tile's origin stays in its 0 to 32 range) */
		float t = (float)(get_ticks() % (TICKS_PER_SECOND * 64)) / (float)TICKS_PER_SECOND;
		rdpq_texparms_t parms = {.s.repeats = REPEAT_INFINITE, .t.repeats = REPEAT_INFINITE,
			.s.translate = fmodf(t * 14.5f, 32.f), .t.translate = 32.f - fmodf(t * 9.f, 32.f),
			.s.scale_log = scale, .t.scale_log = scale};

		if (current_model_mode != mode || renderer.current_texture != -3)
		{
			rspq_block_run(model_modes[mode]);
			t3d_state_set_drawflags(T3D_FLAG_DEPTH | T3D_FLAG_TEXTURED | T3D_FLAG_CULL_BACK);
			current_model_mode = mode;
		}
		rdpq_tex_upload(TILE0, &flare_veins, &parms);
		renderer.current_texture = -3;
		current_color = 0xFFFFFFFF;
		current_flare_color = 0;
	}
	if (color != current_flare_color || (order & 0xF0) != (current_flare_order & 0xF0))
	{
		unsigned strength = (unsigned)(color >> 24), haze = (order >> 4) & 15;
		unsigned hazed = strength * haze / 15;

		rdpq_set_prim_color(RGBA32((color >> 16) & 0xFF, (color >> 8) & 0xFF, color & 0xFF, strength - hazed));
		rdpq_set_env_color(RGBA32(0xFF, 0xFF, 0xFF, hazed));
		current_flare_color = (uint32_t)color;
	}
	current_flare_order = order;
}

/* (SCREEN CHEAT: the flat flare's mode and colour, faint: the far haze's
share of the strength, 5/15, fading with it) */
static void flare_flat_setup(unsigned long color)
{
	if (current_model_mode != MODEL_FLARE_FLAT || renderer.current_texture != -3)
	{
		rspq_block_run(model_modes[MODEL_FLARE_FLAT]);
		t3d_state_set_drawflags(T3D_FLAG_DEPTH | T3D_FLAG_CULL_BACK);
		current_model_mode = MODEL_FLARE_FLAT;
		renderer.current_texture = -3;
		current_color = 0xFFFFFFFF;
		current_flare_color = 0;
	}
	if (color != current_flare_color)
	{
		rdpq_set_prim_color(RGBA32((color >> 16) & 0xFF, (color >> 8) & 0xFF, color & 0xFF,
			(color >> 24) * FLARE_HAZE / 15));
		current_flare_color = (uint32_t)color;
	}
}

/* x goes before y: by mode and texture, colour, then node matrices (an
object's batches together) */
static inline int draw_before(const struct queued_draw *x, const struct queued_draw *y)
{
	if (x->order != y->order)
		return x->order < y->order;
	/* (an object near a nearer panel with the others alike: fewer changes
	of tiny3d's depth offset, flush_draws) */
	if ((x->batch ^ y->batch) >> QUEUED_LAYER_SHIFT)
		return x->batch >> QUEUED_LAYER_SHIFT < y->batch >> QUEUED_LAYER_SHIFT;
	if (x->color != y->color)
		return x->color < y->color;
	return x->matrices < y->matrices;
}

/* The queue in that order: runs of eight by insertion, then merged (newlib's
qsort called its comparison through a pointer and swapped bytes at a time:
several hundred draws a view, sorted twice a view). Stable: draws alike
keep the order they were queued in. */
static void sort_draws(void)
{
	static uint16_t scratch[MAXIMUM_QUEUED_DRAWS];
	uint16_t *from = queued_order, *to = scratch;
	int n = queued_count;

	for (int start = 0; start < n; start += 8)
	{
		int end = start + 8 < n ? start + 8 : n;

		for (int i = start + 1; i < end; i++)
		{
			uint16_t index = from[i];
			const struct queued_draw *draw = &queued_draws[index];
			int j = i;

			while (j > start && draw_before(draw, &queued_draws[from[j - 1]]))
			{
				from[j] = from[j - 1];
				j--;
			}
			from[j] = index;
		}
	}
	for (int width = 8; width < n; width *= 2)
	{
		for (int low = 0; low < n; low += 2 * width)
		{
			int middle = low + width < n ? low + width : n;
			int high = low + 2 * width < n ? low + 2 * width : n;
			int a = low, b = middle, k = low;

			while (a < middle && b < high)
				to[k++] = draw_before(&queued_draws[from[b]], &queued_draws[from[a]]) ? from[b++] : from[a++];
			while (a < middle)
				to[k++] = from[a++];
			while (b < high)
				to[k++] = from[b++];
		}
		uint16_t *swap = from;

		from = to;
		to = swap;
	}
	if (from != queued_order)
		memcpy(queued_order, from, n * sizeof(queued_order[0]));
}

/* Obstacle stand-ins (tools/n64/standins.py): an obstacle -- scenery, a
machine, a control or a light fixture with a collision model -- whose model
has no room in the cache is drawn as hulls of its collision, in its
model's average colour, so that nothing a player runs into is unseen. A
hull per collision node and BSP (one per permutation of the node's region:
a boulder's five shapes), the one the object collides as; a tree's canopy
("leaves" surfaces) see-through, as it stops players, vehicles and shots
but not sight. Read with the level (levels/<map>.sti), freed with it. */
#define STANDIN_ALPHA 112
#define STANDIN_QUEUE 64
/* (the most parts a type has: a queued stand-in's parts are a 32-bit mask; tools/n64/standins.py writes no more) */
#define STANDIN_TYPE_PARTS 32
struct standin_type
{
	uint16_t definition, first_part, part_count, unused;
};
struct standin_part
{
	uint16_t first_pair, first_triangle;
	uint8_t node;
	int8_t region;
	uint8_t bsp, bsp_count, flags, vertex_count, triangle_count, unused;
};
static struct
{
	int type_count;
	const struct standin_type *types;
	const struct standin_part *parts;
	const T3DVertPacked *pairs;
	const uint8_t *triangles;
	void *block;
	unsigned long block_bytes;
} standins;
static struct
{
	short type, node_count;
	uint32_t parts;
	T3DMat4FP *matrices;
} standin_queued[STANDIN_QUEUE];
static int standin_queued_count;
/* (flush_draws is drawing: a full queue is drawn as it is) */
static int standin_flushing;
/* the obstacles whose models were drawn in this view, until the flush,
while the tiers' push-out can drop a model drawn in the frame: one whose
model it dropped after its draws were queued (its generation since moved
on) is drawn as its stand-in at the flush instead, once
(standin_pending_flush) */
static struct
{
	const struct n64_object *object;
	uint16_t model, generation;
} standin_pending[STANDIN_QUEUE];
static int standin_pending_count;

/* the CPU's draw queues emptied without drawing them (matrices_many_free,
before the frame matrices they point into are freed) */
static void forget_queued_draws(void)
{
	queued_count = 0;
	standin_queued_count = 0;
	standin_pending_count = 0;
	standin_pending_lost = 0;
}
static void standin_flush(void);

static unsigned long display_own_blocks(void)
{
	/* (and the model records' fields this branch adds after v0.6.7's, from
	texture_refused on) */
	return standins.block_bytes + (models.header && models.loaded ? (unsigned long)models.header->model_count *
		(sizeof(struct loaded_model) - offsetof(struct loaded_model, texture_refused)) : 0);
}

static void standin_unload(void)
{
	if (standins.block)
		rspq_wait(); /* (the RSP done with its vertices) */
	free(standins.block);
	memset(&standins, 0, sizeof(standins));
	standin_queued_count = 0;
}

static unsigned standin_u16(const uint8_t *p)
{
	return (p[0] << 8) | p[1];
}

/* (each type's parts, each part's vertices and triangles, and each
triangle's vertex numbers within the file's tables and tiny3d's vertex
cache) */
static int standin_valid(const uint8_t *type_table, const uint8_t *part_table, const uint8_t *triangle_table,
	int types, int parts, int vertices, int triangles)
{
	for (int t = 0; t < types; t++)
	{
		if (standin_u16(type_table + 8 * t + 4) > STANDIN_TYPE_PARTS ||
			standin_u16(type_table + 8 * t + 2) + standin_u16(type_table + 8 * t + 4) > parts)
			return 0;
	}
	for (int p = 0; p < parts; p++)
	{
		const uint8_t *e = part_table + 16 * p;
		int count = e[5], first_triangle = standin_u16(e + 10);

		if (count > T3D_VERTEX_CACHE_SIZE || standin_u16(e + 8) + count > vertices || first_triangle + e[6] > triangles)
			return 0;
		for (int k = 0; k < 3 * e[6]; k++)
		{
			if (triangle_table[3 * first_triangle + k] >= count)
				return 0;
		}
	}
	return 1;
}

/* OBSTACLE STAND-INS (SETTINGS, default on): off, standin_load reads no
map's stand-ins, so none is drawn and none takes the heap */
static int standins_on = 1;

void n64_render_set_standins(int on)
{
	standins_on = on != 0;
}

static void standin_load(const char *map_name)
{
	char path[64];
	FILE *file;
	long size;
	uint8_t *raw;

	standin_unload();
	if (!standins_on)
	{
		debugf("n64: stand-ins off (OBSTACLE STAND-INS)\n");
		return;
	}
	snprintf(path, sizeof(path), "rom:/levels/%s.sti", map_name);
	file = open_direct(path);
	if (!file)
		return;
	fseek(file, 0, SEEK_END);
	size = ftell(file);
	fseek(file, 0, SEEK_SET);
	raw = size >= 16 ? malloc(size) : NULL;
	if (!raw || fread(raw, 1, size, file) != (size_t)size || memcmp(raw, "H64S", 4) || standin_u16(raw + 4) != 1)
	{
		debugf("n64: %s left out: not this build's stand-ins (tools/n64/standins.py)\n", path);
		free(raw);
		fclose(file);
		return;
	}
	fclose(file);
	int types = standin_u16(raw + 6), parts = standin_u16(raw + 8), triangles = standin_u16(raw + 12);
	const uint8_t *type_table = raw + 16, *part_table = type_table + 8 * types;
	const uint8_t *vertex_table = part_table + 16 * parts, *triangle_table = vertex_table + 8 * standin_u16(raw + 10);
	int pairs = 0;

	/* (the tables within the file and consistent before any is read) */
	if ((long)(triangle_table + triangles * 3 - raw) > size ||
		!standin_valid(type_table, part_table, triangle_table, types, parts, standin_u16(raw + 10), triangles))
	{
		debugf("n64: %s left out: damaged\n", path);
		free(raw);
		return;
	}
	for (int p = 0; p < parts; p++)
		pairs += (part_table[16 * p + 5] + 1) / 2;
	/* one block: the types, the parts, the vertices as tiny3d loads them
	(16-byte aligned: a table that was not cost an emulated exception for
	each of its pointers), the triangles */
	unsigned long parts_at = (types * sizeof(struct standin_type) + 15) & ~15UL;
	unsigned long pairs_at = (parts_at + parts * sizeof(struct standin_part) + 15) & ~15UL;
	unsigned long bytes = pairs_at + pairs * sizeof(T3DVertPacked) + triangles * 3;
	uint8_t *block = memalign(16, bytes);

	if (!block)
	{
		free(block);
		free(raw);
		return;
	}
	struct standin_type *type = (struct standin_type *)block;
	struct standin_part *part = (struct standin_part *)(block + parts_at);
	T3DVertPacked *pair = (T3DVertPacked *)(block + pairs_at);
	uint8_t *triangle = block + pairs_at + pairs * sizeof(T3DVertPacked);
	int next_pair = 0;

	for (int t = 0; t < types; t++)
	{
		type[t].definition = standin_u16(type_table + 8 * t);
		type[t].first_part = standin_u16(type_table + 8 * t + 2);
		type[t].part_count = standin_u16(type_table + 8 * t + 4);
		type[t].unused = 0;
	}
	/* (in the order of their definitions: standin_type_of) */
	for (int t = 1; t < types; t++)
	{
		struct standin_type moved = type[t];
		int u = t;

		for (; u > 0 && type[u - 1].definition > moved.definition; u--)
			type[u] = type[u - 1];
		type[u] = moved;
	}
	for (int p = 0; p < parts; p++)
	{
		const uint8_t *e = part_table + 16 * p;
		const uint8_t *v = vertex_table + 8 * standin_u16(e + 8);
		int count = e[5];

		part[p] = (struct standin_part){
			.first_pair = (uint16_t)next_pair, .first_triangle = (uint16_t)standin_u16(e + 10), .node = e[0],
			.region = (int8_t)e[1], .bsp = e[2], .bsp_count = e[3], .flags = e[4], .vertex_count = (uint8_t)count,
			.triangle_count = e[6],
		};
		/* (vertices in 8 bytes, x y z and a shade, made tiny3d's 16 in
		pairs, coloured with the part's colour) */
		for (int k = 0; k < count; k++, v += 8)
		{
			T3DVertPacked *q = &pair[next_pair + k / 2];
			int16_t x = (int16_t)standin_u16(v), y = (int16_t)standin_u16(v + 2), z = (int16_t)standin_u16(v + 4);
			uint32_t rgba = ((uint32_t)(e[12] * v[6] / 255) << 24) | ((uint32_t)(e[13] * v[6] / 255) << 16) |
				((uint32_t)(e[14] * v[6] / 255) << 8) | 0xFF;

			if (k % 2 == 0)
			{
				*q = (T3DVertPacked){.posA = {x, y, z}, .rgbaA = rgba, .posB = {x, y, z}, .rgbaB = rgba};
			}
			else
			{
				q->posB[0] = x, q->posB[1] = y, q->posB[2] = z;
				q->rgbaB = rgba;
			}
		}
		next_pair += (count + 1) / 2;
	}
	memcpy(triangle, triangle_table, triangles * 3);
	data_cache_hit_writeback(block, bytes);
	free(raw);
	standins.block = block;
	standins.block_bytes = bytes;
	standins.types = type;
	standins.parts = part;
	standins.pairs = pair;
	standins.triangles = triangle;
	standins.type_count = types;
	debugf("n64: stand-ins for %d obstacle kinds: %d parts, %d triangles, %lu bytes\n", types, parts, triangles, bytes);
}

/* an obstacle kind's stand-in (n64_object's obstacle_definition); NULL: none
(no stand-ins for this map, or none for this kind) */
static const struct standin_type *standin_type_of(unsigned obstacle_definition)
{
	int low = 0, high = standins.type_count - 1;

	while (low <= high)
	{
		int middle = (low + high) / 2;
		unsigned definition = standins.types[middle].definition + 1u;

		if (definition == obstacle_definition)
			return standins.types[middle].part_count ? &standins.types[middle] : NULL;
		if (definition < obstacle_definition)
			low = middle + 1;
		else
			high = middle - 1;
	}
	return NULL;
}

/* the parts of an obstacle's stand-in that the object collides as (each
part's region's permutation pinned to the node's BSPs, as
collision_models.c does), one bit each, and the nodes they need; 0: none
(no stand-in for its kind, or no part for its permutations and nodes) */
static uint32_t standin_parts(const struct n64_object *object, const struct standin_type *type, int *node_total)
{
	uint32_t chosen = 0;
	int nodes = 0;

	for (int p = 0; type && p < type->part_count && p < STANDIN_TYPE_PARTS; p++)
	{
		const struct standin_part *part = &standins.parts[type->first_part + p];

		if (part->node >= object->node_count)
			continue;
		if (part->region >= 0)
		{
			int permutation = part->region < object->region_count ? object->region_permutations[part->region] : 0;

			if (permutation == 0xFF)
				continue;
			if (permutation >= part->bsp_count)
				permutation = part->bsp_count - 1;
			if (permutation != part->bsp)
				continue;
		}
		chosen |= 1UL << p;
		if (part->node + 1 > nodes)
			nodes = part->node + 1;
	}
	*node_total = nodes;
	return chosen;
}

/* (n64.h) the eye the view's objects are culled from (after n64_render_view):
the game's, where the drawn eye moved with a vehicle (n64_vehicle_smooth.c).
So a view draws the objects it would draw from the game's eye, and the game,
which counts what a view draws as seen (n64_object_recently_seen: unseen
Covenant, bodies and bots are updated less), counts the same; only where
they are drawn moves */
void n64_render_view_cull_eye(const float *eye)
{
	/* (a test's overview replaced the drawn eye: it culls from its own) */
	if (debug_overview && renderer.view_count == 1)
		return;
	for (int k = 0; k < 3; k++)
	{
		renderer.cull_eye[k] = eye[k];
		renderer.cull_shift[k] = renderer.eye[k] - eye[k];
	}
}

/* (n64.h) point p moved as a rider's point: a held group's move alone, else
turned about the pivot and moved */
void n64_motion_point(const struct n64_motion *motion, int group, const float *p, float *out)
{
	float q[3];

	if (group >= 0 && group < N64_MOTION_GROUPS)
	{
		for (int k = 0; k < 3; k++)
			out[k] = p[k] + motion->held_move[group][k];
		return;
	}
	for (int k = 0; k < 3; k++)
		q[k] = p[k] - motion->pivot[k];
	if (motion->turns)
	{
		const float *r = motion->turn;
		float x = q[0], y = q[1], z = q[2];

		q[0] = r[0] * x + r[1] * y + r[2] * z;
		q[1] = r[3] * x + r[4] * y + r[5] * z;
		q[2] = r[6] * x + r[7] * y + r[8] * z;
	}
	for (int k = 0; k < 3; k++)
		out[k] = q[k] + motion->pivot[k] + motion->move[k];
}

/* the object drawn now is drawn moved (n64.h n64_render_set_motion), or NULL */
static const struct n64_motion *object_motion;
static int object_motion_group;

/* (n64_render_find_motion's, until it is asked for) */
static const struct n64_motion *(*object_motion_find)(int number);
static int object_motion_number;

void n64_render_set_motion(const struct n64_motion *motion, int group)
{
	object_motion = motion;
	object_motion_group = group;
	object_motion_find = NULL;
}

void n64_render_find_motion(const struct n64_motion *(*find)(int number), int number, int group)
{
	object_motion = NULL;
	object_motion_group = group;
	object_motion_find = find;
	object_motion_number = number;
}

static void object_motion_found(void)
{
	if (object_motion_find)
		object_motion = object_motion_find(object_motion_number);
	object_motion_find = NULL;
}

/* a leg's joint gone on by itself, and the bone under it turned as far
(a small turn: each axis moved by its product with it) */
static const float *leg_node(const struct n64_leg_motion *legs, int node, const float *m, float *out)
{
	int i = 0;

	while (i < N64_LEG_NODES - 1 && legs->node[i] != node)
		i++;
	const float *on = legs->on[i], *bend = legs->bend[i];

	out[0] = m[0];
	for (int axis = 0; axis < 3; axis++)
	{
		const float *v = m + 1 + 3 * axis;
		float x = v[0], y = v[1], z = v[2];

		/* (an ankle has no bone under it: a foot is not turned) */
		if (i % 3 != 2)
		{
			x += bend[1] * v[2] - bend[2] * v[1];
			y += bend[2] * v[0] - bend[0] * v[2];
			z += bend[0] * v[1] - bend[1] * v[0];
		}
		out[1 + 3 * axis] = x;
		out[2 + 3 * axis] = y;
		out[3 + 3 * axis] = z;
	}
	for (int k = 0; k < 3; k++)
		out[10 + k] = m[10 + k] + on[k];
	return out;
}

/* whether a motion is one matrix under all of its object's nodes' (a body's:
the vertical's turn or none, no held turret) */
static int motion_is_level(const struct n64_motion *motion)
{
	return motion && motion->turns != 1 && object_motion_group < 0 && !motion->held_count;
}

/* node's matrix m as drawn when the object is drawn moved (object_motion:
n64_vehicle_smooth.c), written to out and returned: a held turret's node
moved only, every other node turned about the pivot and moved */
static const float *moved_node(int node, const float *m, float *out)
{
	const struct n64_motion *motion = object_motion;
	int group = object_motion_group;

	if (group == N64_MOTION_VEHICLE)
	{
		group = -1;
		for (int g = 0; g < motion->held_count && node >= 0 && node < 64; g++)
			if (motion->held_nodes[g][node >> 5] & (1UL << (node & 31)))
			{
				group = g;
				break;
			}
	}
	out[0] = m[0];
	if (motion->turns && !(group >= 0 && group < N64_MOTION_GROUPS))
	{
		const float *r = motion->turn;

		/* (the node's forward, left and up) */
		for (int axis = 0; axis < 3; axis++)
		{
			const float *v = m + 1 + 3 * axis;

			out[1 + 3 * axis] = r[0] * v[0] + r[1] * v[1] + r[2] * v[2];
			out[2 + 3 * axis] = r[3] * v[0] + r[4] * v[1] + r[5] * v[2];
			out[3 + 3 * axis] = r[6] * v[0] + r[7] * v[1] + r[8] * v[2];
		}
	}
	else
	{
		for (int k = 1; k < 10; k++)
			out[k] = m[k];
	}
	n64_motion_point(motion, group, m + 10, out + 10);
	return out;
}

/* an obstacle whose model was not drawn: its stand-in's parts that the
object collides as (standin_parts) queued with its nodes' matrices; 0: none */
static int standin_queue(const struct n64_object *object)
{
	const struct standin_type *type = standin_type_of(object->obstacle_definition);
	int nodes = 0;
	uint32_t chosen = standin_parts(object, type, &nodes);

	if (!chosen || !matrices_fit(nodes, 1, 0))
		return 0;
	/* (a full queue drawn first, with the models queued before it: in a
	flush, the models are drawn already) */
	if (standin_queued_count == STANDIN_QUEUE)
	{
		if (standin_flushing)
			standin_flush();
		else
			flush_draws();
		/* (the flush may have queued the pending stand-ins, whose matrices
		count: the room checked again) */
		if (!matrices_fit(nodes, 1, 0))
			return 0;
	}
	T3DMat4FP *matrices = matrices_take(nodes, 0);

	for (int n = 0; n < nodes; n++)
	{
		/* (as render_object converts a node's matrix; an obstacle is never
		drawn moved -- none rides a vehicle -- and its stand-in may be queued
		while another object is drawn: object_motion is not its) */
		const float *m = object->node_matrices + n * 13;
		float axes = m[0] * (WORLD_SCALE / MODEL_SCALE * 65536.0f);
		float rows[4][3] = {
			{m[1] * axes, m[2] * axes, m[3] * axes},
			{m[4] * axes, m[5] * axes, m[6] * axes},
			{m[7] * axes, m[8] * axes, m[9] * axes},
			{m[10] * (WORLD_SCALE * 65536.0f), m[11] * (WORLD_SCALE * 65536.0f), m[12] * (WORLD_SCALE * 65536.0f)},
		};

		for (int y = 0; y < 4; y++)
		{
			typedef uint64_t __attribute__((may_alias)) fixed_words;
			uint32_t fixed0 = (uint32_t)(int32_t)rows[y][0];
			uint32_t fixed1 = (uint32_t)(int32_t)rows[y][1];
			uint32_t fixed2 = (uint32_t)(int32_t)rows[y][2];
			uint64_t integers = (fixed0 & 0xFFFF0000) | (fixed1 >> 16);
			uint64_t fractions = (fixed0 << 16) | (fixed1 & 0xFFFF);

			integers <<= 32;
			integers |= (fixed2 & 0xFFFF0000) | (y == 3);
			fractions <<= 32;
			fractions |= fixed2 << 16;
			*(fixed_words *)matrices[n].m[y].i = integers;
			*(fixed_words *)matrices[n].m[y].f = fractions;
		}
	}
	standin_queued[standin_queued_count].type = (short)(type - standins.types);
	standin_queued[standin_queued_count].node_count = (short)nodes;
	standin_queued[standin_queued_count].parts = chosen;
	standin_queued[standin_queued_count].matrices = matrices;
	standin_queued_count++;
	return 1;
}

static void standin_pending_add(const struct n64_object *object, int model_index)
{
	if (standin_pending_count == STANDIN_QUEUE)
	{
		standin_pending_lost = 1;
		return;
	}
	standin_pending[standin_pending_count].object = object;
	standin_pending[standin_pending_count].model = (uint16_t)model_index;
	standin_pending[standin_pending_count].generation = models.loaded[model_index].generation;
	standin_pending_count++;
}

/* (the view's models drawn: an obstacle whose model was dropped after its
draws were queued, its stand-in) */
static void standin_pending_flush(void)
{
	int past_range = object_past_range;

	/* (none of them stands past the game's range: render_object; the one
	being drawn may) */
	object_past_range = 0;
	standin_flushing = 1;
	for (int i = 0; i < standin_pending_count; i++)
	{
		const struct loaded_model *loaded = &models.loaded[standin_pending[i].model];

		if (!loaded->data || loaded->generation != standin_pending[i].generation)
			standin_queue(standin_pending[i].object);
	}
	standin_flushing = 0;
	standin_pending_count = 0;
	standin_pending_lost = 0;
	object_past_range = past_range;
}

/* the queued stand-ins after the view's models: the solid parts, then the
see-through ones (depth tested, not written); the models' mode and texture
set again after them */
static void standin_flush(void)
{
	if (!standin_queued_count)
		return;
	record_model_modes(0);
	for (int see_through = 0; see_through < 2; see_through++)
	{
		int begun = 0;

		for (int i = 0; i < standin_queued_count; i++)
		{
			const struct standin_type *type = &standins.types[standin_queued[i].type];

			for (int p = 0; p < type->part_count && p < STANDIN_TYPE_PARTS; p++)
			{
				const struct standin_part *part = &standins.parts[type->first_part + p];

				if (!(standin_queued[i].parts & (1UL << p)) || (part->flags & 1) != see_through)
					continue;
				if (!begun)
				{
					rspq_block_run(model_modes[model_mode(NULL, 0, see_through ? STANDIN_ALPHA : 255)]);
					if (see_through)
						rdpq_set_prim_color(RGBA32(255, 255, 255, STANDIN_ALPHA));
					t3d_state_set_drawflags(T3D_FLAG_SHADED | T3D_FLAG_DEPTH);
					t3d_matrix_push_pos(1);
					begun = 1;
				}
				t3d_matrix_set(&standin_queued[i].matrices[part->node], true);
				t3d_vert_load(standins.pairs + part->first_pair, 0, part->vertex_count);
				for (int k = 0; k < part->triangle_count; k++)
				{
					const uint8_t *t = standins.triangles + 3 * (part->first_triangle + k);

					t3d_tri_draw(t[0], t[1], t[2]);
				}
				t3d_tri_sync();
				renderer.triangles += part->triangle_count;
			}
		}
		if (begun)
			t3d_matrix_pop(1);
	}
	standin_queued_count = 0;
	current_model_mode = -1;
	renderer.current_texture = -2;
	current_color = 0xFFFFFFFF;
}

static void flush_draws(void)
{
	T3DMat4FP *current_matrices = NULL;
	/* (tiny3d's matrix stack, past the camera's) */
	int stack = 0;

	if (!queued_count)
	{
		standin_pending_flush();
		standin_flush();
		return;
	}
	int flared = 0;
	int current_layer = 0;

	sort_draws();
	for (int i = 0; i < queued_count; i++)
	{
		struct queued_draw *draw = &queued_draws[queued_order[i]];

		if (draw->model == DRAW_DROPPED)
			continue;
		struct model_record *model = &models.models[draw->model];
		struct loaded_model *loaded = &models.loaded[draw->model];
		int b = draw->batch & QUEUED_BATCH, layer = draw->batch >> QUEUED_LAYER_SHIFT;
		struct model_batch *batch = &models.batches[model->first_batch + b];

		if (!loaded->blocks || !loaded->blocks[b])
			continue;
		/* rdpq's part first (the mode, the texture), then tiny3d's (the
		node matrices' segment, which only the batch's block reads, and the
		block): the first draw after rdpq's commands -- the paint's, the
		first person's depth reset -- no longer goes to tiny3d's code and
		back before them */
		int draw_mode = (int)((draw->order >> 26) & 31);

		if (draw_mode == MODEL_FLARE_FLAT)
		{
			/* (its mode's block is recorded at the start, record_model_modes) */
			flare_flat_setup(draw->color);
			flared = 1;
		}
		else if (draw_mode == MODEL_FLARE || draw_mode == MODEL_FLARE_DEPTH)
		{
			/* (the tier switched off since it was queued: none; the modes'
			blocks are recorded at the start, record_model_modes) */
			if (!flare_veins.buffer)
				continue;
			flare_setup(draw_mode, draw->color, draw->order);
			flared = 1;
		}
		else
		{
			if (flash_count && shield_flare && (flash_color = flash_of(draw->matrices)) != 0)
				setup_flash = (unsigned)(flash_color >> 24);
			use_setup(loaded, b, batch, draw->color);
			setup_flash = 0;
		}
		if (draw->matrices != current_matrices)
		{
			/* the blocks' place on tiny3d's matrix stack: one past the
			camera's (load_model), or past the motion's of an object drawn
			moved, which goes there; the camera's back in force after them */
			T3DMat4FP *matrices = matrices_at(draw->matrices);

			if (matrices_moved(draw->matrices))
			{
				if (stack != 1)
					t3d_matrix_push_pos(1 - stack);
				t3d_matrix_set(matrices - 1, true);
				t3d_matrix_push_pos(1);
				stack = 2;
			}
			else if (stack != 1)
			{
				t3d_matrix_push_pos(1 - stack);
				stack = 1;
			}
			t3d_segment_set(SEGMENT_NODE_MATRICES, matrices);
			current_matrices = draw->matrices;
		}
		/* (an object near a nearer panel: drawn as near as the panel) */
		if (layer != current_layer)
		{
			t3d_state_set_depth_offset((int16_t)(-NEARER_STEPS * layer));
			current_layer = layer;
		}
		rspq_block_run(loaded->blocks[b]);
		renderer.triangles += batch->triangle_count;
	}
	if (current_layer)
		t3d_state_set_depth_offset(0);
	if (stack)
		t3d_matrix_pop(stack);
	/* (the flare's haze took ENV's alpha: white again, as the views set it) */
	if (flared)
	{
		rdpq_set_env_color(RGBA32(0xFF, 0xFF, 0xFF, 0xFF));
		current_flare_color = 0;
	}
	queued_count = 0;
	standin_pending_flush();
	standin_flush();
}

/* (as t3d_mat4_to_fixed_3x4 packs them: the integer halves, then the
fractions, a row at a time; the last column 0, 0, 0, 1 -- written as words
that may alias the matrix's halves, which convert_node_matrices' copies of
matrices[0] read) */
static inline void fixed_matrix(T3DMat4FP *matrix, float rows[4][3])
{
	for (int y = 0; y < 4; y++)
	{
		typedef uint64_t __attribute__((may_alias)) fixed_words;
		uint32_t fixed0 = (uint32_t)(int32_t)rows[y][0];
		uint32_t fixed1 = (uint32_t)(int32_t)rows[y][1];
		uint32_t fixed2 = (uint32_t)(int32_t)rows[y][2];
		uint64_t integers = (fixed0 & 0xFFFF0000) | (fixed1 >> 16);
		uint64_t fractions = (fixed0 << 16) | (fixed1 & 0xFFFF);

		integers <<= 32;
		integers |= (fixed2 & 0xFFFF0000) | (y == 3);
		fractions <<= 32;
		fractions |= fixed2 << 16;
		*(fixed_words *)matrix->m[y].i = integers;
		*(fixed_words *)matrix->m[y].f = fractions;
	}
}

/* a level motion (motion_is_level) as the matrix under its object's nodes' */
static void convert_motion_matrix(const struct n64_motion *motion, T3DMat4FP *matrix)
{
	float rows[4][3] = {{65536.f, 0.f, 0.f}, {0.f, 65536.f, 0.f}, {0.f, 0.f, 65536.f},
		{motion->move[0], motion->move[1], motion->move[2]}};

	if (motion->turns)
	{
		/* (the turn as the fixed point has it, so that its pivot, far from
		the world's middle, stays where it is) */
		float c = (float)(int32_t)(motion->turn[0] * 65536.f), s = (float)(int32_t)(motion->turn[3] * 65536.f);

		rows[0][0] = rows[1][1] = c;
		rows[0][1] = s;
		rows[1][0] = -s;
		rows[3][0] += motion->pivot[0] - (c * motion->pivot[0] - s * motion->pivot[1]) * (1.f / 65536.f);
		rows[3][1] += motion->pivot[1] - (s * motion->pivot[0] + c * motion->pivot[1]) * (1.f / 65536.f);
	}
	for (int k = 0; k < 3; k++)
		rows[3][k] *= WORLD_SCALE * 65536.f;
	fixed_matrix(matrix, rows);
}

/* an object's node matrices in tiny3d's fixed point; shell: NULL, or the
flare's shell (render_object) */
static void convert_node_matrices(const struct n64_object *object, struct model_record *model, T3DMat4FP *matrices,
	int node_count, const float *shell)
{
	/* (an object drawn moved, object_motion: each node's matrix moved here,
	the game's left as they are; the big head's pivot moved once. One that is
	drawn moved as a whole has its motion before its matrices: only its legs
	go on here) */
	float moved[13], moved_head[13];
	const float *head = NULL;
	int whole = matrices_moved(matrices);

	matrices = matrices_at(matrices);
	object_motion_found();
	const struct n64_leg_motion *legs = whole && object_motion && object_motion_group == N64_MOTION_VEHICLE ?
		object_motion->legs : NULL;
	for (int n = 0; n < node_count; n++)
	{
		int game_node = object_node_remap ? object_node_remap[n] : n;
		const float *m = object->node_matrices + game_node * 13;

		if (whole)
		{
			if (legs && (legs->nodes[game_node >> 5] & (1UL << (game_node & 31))))
				m = leg_node(legs, game_node, m, moved);
		}
		else if (object_motion)
			m = moved_node(game_node, m, moved);
		/* The matrix in tiny3d's 16.16 fixed point: t3d_mat4_to_fixed_3x4
		multiplied each number by 65536 before truncating it; here that is in
		the scales already (the node's times WORLD_SCALE / MODEL_SCALE, the
		position's WORLD_SCALE). A power of two scales a float exactly and
		rounds with it, so each product is the same number as before, 12
		multiplications a node fewer (and its copy through the stack and the
		call): where a product had been too small for a float's exponent its
		fixed point is 0 either way */
		float axes = m[0] * (WORLD_SCALE / MODEL_SCALE * 65536.0f);
		float rows[4][3] = {
			{m[1] * axes, m[2] * axes, m[3] * axes},
			{m[4] * axes, m[5] * axes, m[6] * axes},
			{m[7] * axes, m[8] * axes, m[9] * axes},
			{m[10] * (WORLD_SCALE * 65536.0f), m[11] * (WORLD_SCALE * 65536.0f), m[12] * (WORLD_SCALE * 65536.0f)},
		};

		/* (a first-person model's place from the eye: its pass's camera has
		no translation, n64_render_first_person_begin) */
		if (renderer.first_person)
		{
			rows[3][0] = (m[10] - renderer.eye[0]) * (WORLD_SCALE * 65536.0f);
			rows[3][1] = (m[11] - renderer.eye[1]) * (WORLD_SCALE * 65536.0f);
			rows[3][2] = (m[12] - renderer.eye[2]) * (WORLD_SCALE * 65536.0f);
		}
		if (!renderer.first_person && n < 64 && object->head_node >= 0 && object->head_node < node_count &&
			(object->head_mask[n >> 5] & (1UL << (n & 31))))
		{
			/* Render-only 1.8x head hierarchy, about its animated pivot. Head
			and helmet vertices share the transform; gameplay matrices stay intact. */
			if (!head)
			{
				head = object->node_matrices + object->head_node * 13;
				if (object_motion && !whole)
					head = moved_node(object->head_node, head, moved_head);
			}
			for (int axis = 0; axis < 3; axis++)
			{
				for (int k = 0; k < 3; k++) rows[axis][k] *= 1.8f;
				rows[3][axis] = (head[10 + axis] + (m[10 + axis] - head[10 + axis]) * 1.8f) * (WORLD_SCALE * 65536.0f);
			}
		}
		/* (the flare's shell: each piece scaled about its own node by
		shell[0], then pulled toward the eye by shell[1..3], world units) */
		if (shell)
		{
			for (int k = 0; k < 3; k++)
			{
				rows[0][k] *= shell[0];
				rows[1][k] *= shell[0];
				rows[2][k] *= shell[0];
				rows[3][k] += shell[1 + k] * (WORLD_SCALE * 65536.0f);
			}
		}
		/* (long_objects_draw's space: smaller about the eye) */
		if (model->scale_shift && !renderer.first_person)
		{
			for (int k = 0; k < 3; k++)
				rows[3][k] = (m[10 + k] - renderer.eye[k]) *
					(WORLD_SCALE * 65536.0f / (float)(1 << model->scale_shift));
		}
		fixed_matrix(&matrices[n], rows);
	}
	/* nodes the game does not have (a model with more nodes than its
	animation drives) keep the first node's matrix */
	for (int n = node_count; n < model->node_count; n++)
		matrices[n] = matrices[0];
}

/* a body's flare in this view (render_object): its mode (0: none, its
flash only, or SIMPLE's), its matrices, colour, scale and haze */
struct flare_draw
{
	int mode, scale, haze;
	unsigned long color;
	T3DMat4FP *matrices;
};

static void flare_prepare(const struct n64_object *object, struct model_record *model, int node_count,
	T3DMat4FP *matrices, float distance_squared, struct flare_draw *flare)
{
	/* (the strength: Halo's 0 to 1 times 1.5, full for the flare's first 1.6
	s; faded by the fog at the body, as its draw is) */
	float strength = (float)object->flare * 1.5f, distance = sqrtf(distance_squared);
	float pixels = distance > 0.001f ? object->radius * 2.f * renderer.pixels_per_unit / distance : 1000.f;

	flare->mode = 0;
	flare->matrices = matrices;
	if (renderer.fog && distance > renderer.fog_start)
		strength *= distance >= renderer.fog_end ? 0.f :
			(renderer.fog_end - distance) / (renderer.fog_end - renderer.fog_start);
	if (strength > 255.f)
		strength = 255.f;
	if (strength < 1.f)
		return;
	flare->color = ((unsigned long)strength << 24) | next_flare_color;
	if (shield_flare == N64_SHIELD_FLARE_SIMPLE || pixels < FLARE_VEIN_PIXELS || !flare_veins.buffer ||
		renderer.view_total > 2)
	{
		flash_add(matrices, (unsigned)strength * 3 / 4, next_flare_color);
		return;
	}
	flare->mode = object->tint[3] == 255 ? MODEL_FLARE : MODEL_FLARE_DEPTH;
	flare->scale = pixels >= FLARE_DENSE_PIXELS ? -1 : pixels >= FLARE_DENSE_PIXELS / 2.f ? 0 : 1;
	flare->haze = pixels >= FLARE_HAZE_NONE ? 0 : pixels <= FLARE_HAZE_FULL ? FLARE_HAZE :
		(int)(FLARE_HAZE * (FLARE_HAZE_NONE - pixels) / (FLARE_HAZE_NONE - FLARE_HAZE_FULL) + 0.5f);
	/* (the shell -- each piece 1 + 0.2 x Halo's value squared about its
	node, as Halo pushes its shell by the value squared; all of it 0.04
	units toward the eye, so it covers its own body and the pieces' seams
	without a decal; node matrices from the frame's, only while those stay
	within FLARE_SHELL_SHARE of them, so no other object goes without:
	else the plain veins) */
	int moved = matrices_moved(matrices);

	if (distance > 0.001f && matrices_fit(model->node_count + moved, FLARE_SHELL_SHARE, 0))
	{
		float value = (float)object->flare * (1.f / 255.f), pull = 0.04f / distance;
		float shell[4] = {1.f + 0.2f * value * value, (renderer.eye[0] - object->center[0]) * pull,
			(renderer.eye[1] - object->center[1]) * pull, (renderer.eye[2] - object->center[2]) * pull};

		flare->matrices = matrices_take(model->node_count + moved, 0);
		/* (a body without room for its motion is drawn as posed: so is this) */
		object_motion_found();
		if (!moved && motion_is_level(object_motion))
			object_motion = NULL;
		if (moved)
		{
			/* (it goes with its body) */
			*flare->matrices = matrices_at(matrices)[-1];
			flare->matrices = (T3DMat4FP *)((uintptr_t)(flare->matrices + 1) | MATRICES_MOVED);
		}
		convert_node_matrices(object, model, flare->matrices, node_count, shell);
		flare->mode = MODEL_FLARE_DEPTH;
	}
}

/* An object near a nearer panel (an object standing or lying against it)
is drawn as many depth steps nearer as the panel: else, within those steps
in front of it (2 a layer: 0.4 unit 20 units away, 0.6 at 25), the panel
was drawn over it -- a player against Boarding Action's dark wall panels
was gone from about 20 units. Near: the object's sphere, an eighth of a
unit larger, meets a nearer batch's box (nearer_layer_met). Its highest
layer; 0 in a level without nearer panels (no test), in a view's first
person (its weapon and arms), and for the map's scenery and devices: set
into the level (a door in its frame among them), their edges behind the
frame were drawn over it. Bipeds, vehicles, what they carry, weapons,
equipment and garbage on the ground and projectiles are tested. On the
online cartridge only the player's own unit and what it carries: the
objects an online game sends come without their type (n64_online.c), and
a door must not be drawn over its frame; a remote player against a panel
stays as the panels alone draw it (a few pixels lost past 20 units). The
objects of one attachment tree (a vehicle, its riders, what they carry; a
body and its weapon) take the highest layer any of them meets
(n64_render_object_tree): a vehicle's sphere can meet a panel's box where
its riders' do not, and its seats, drawn nearer, then covered them */
static inline int object_pulled(const struct n64_object *object)
{
	return object->tier == N64_TIER_ACTOR || object->tier == N64_TIER_ITEM || object->lowest;
}

/* the highest layer an object's own sphere meets */
static int object_sphere_layer(const struct n64_object *object)
{
	struct nearer_cached *cached = NULL;
	int low[3], high[3], layer;

	/* (its last look-up, if it has not moved since: the weapons on their
	places, and every object in a frame's later views; the
	layer depends on the sphere alone, so the same sphere is the same
	answer, whichever object left it there) */
	if (level.nearer_cache)
	{
		cached = &level.nearer_cache[object->key & level.nearer_cache_mask];
		if (cached->radius >= 0.f && cached->radius == object->radius && cached->center[0] == object->center[0] &&
			cached->center[1] == object->center[1] && cached->center[2] == object->center[2])
			return (int)cached->layer;
	}
	for (int k = 0; k < 3; k++)
	{
		low[k] = ceil_whole((object->center[k] - object->radius - 0.125f) * WORLD_SCALE) - 1;
		high[k] = floor_whole((object->center[k] + object->radius + 0.125f) * WORLD_SCALE) + 1;
	}
	layer = nearer_layer_met(low, high);
	if (cached)
	{
		memcpy(cached->center, object->center, sizeof(cached->center));
		cached->radius = object->radius;
		cached->layer = (unsigned long)layer;
	}
	return layer;
}

/* a key's entry in this frame among count (power of two), or the free
entry it would take; NULL: neither (every entry taken by other keys) */
static struct nearer_slot *nearer_slot(struct nearer_slot *slots, unsigned long count, unsigned long key)
{
	for (unsigned long probe = 0; probe < count; probe++)
	{
		struct nearer_slot *slot = &slots[(key + probe) & (count - 1)];

		if (slot->key == key || !slot->key || slot->frame != renderer.frame_index)
			return slot;
	}
	return NULL;
}

void n64_render_object_tree(const struct n64_object *object, unsigned long tree)
{
	struct nearer_slot *slot;
	int layer;

	if (!level.nearer_trees || !tree || !object->key || !object_pulled(object))
		return;
	/* (this frame's pass: each object of a tree tested here, none again in
	the views, object_nearer_layer; the first of the frame clears the
	marks) */
	if (level.nearer_trees_frame != renderer.frame_index)
	{
		memset(level.nearer_trees->marked, 0, sizeof(level.nearer_trees->marked));
		level.nearer_trees_frame = renderer.frame_index;
	}
	/* (the object's tree, found by its key in the views) */
	if (!(slot = nearer_slot(level.nearer_trees->objects, NEARER_TREE_OBJECTS, object->key)))
	{
		/* (a table full: this frame's objects of trees are tested in the
		views, each with its own layer, as without trees) */
		level.nearer_trees_full = renderer.frame_index;
		return;
	}
	slot->key = object->key;
	slot->frame = renderer.frame_index;
	slot->value = tree;
	level.nearer_trees->marked[(object->key >> 5) & 7] |= (uint32_t)1 << (object->key & 31);
	if (!(layer = object_sphere_layer(object)))
		return;
	if (!(slot = nearer_slot(level.nearer_trees->trees, NEARER_TREES, tree)))
	{
		level.nearer_trees_full = renderer.frame_index;
		return;
	}
	if (slot->key != tree || slot->frame != renderer.frame_index)
	{
		slot->key = tree;
		slot->frame = renderer.frame_index;
		slot->value = 0;
	}
	if ((unsigned long)layer > slot->value)
		slot->value = (unsigned long)layer;
}

static int object_nearer_layer(const struct n64_object *object)
{
	/* (past the game's range the hills stand for the panel, at its own depth:
	an object inside a base would show through its wall) */
	if (object_past_range)
		return 0;
	if (!level.nearer_batch_count || renderer.first_person || !object_pulled(object))
		return 0;
	/* (an object of a tree, after this frame's pass, which tested each
	object of the frame's trees before the views: its tree's layer, 0 for a
	tree that met none; else, before the pass, its own) */
	if (level.nearer_trees && object->key && level.nearer_trees_frame == renderer.frame_index &&
		level.nearer_trees_full != renderer.frame_index && NEARER_MARKED(level.nearer_trees, object->key))
	{
		const struct nearer_slot *member = nearer_slot(level.nearer_trees->objects, NEARER_TREE_OBJECTS, object->key);

		if (member && member->key == object->key && member->frame == renderer.frame_index)
		{
			const struct nearer_slot *tree = nearer_slot(level.nearer_trees->trees, NEARER_TREES, member->value);

			return tree && tree->key == member->value && tree->frame == renderer.frame_index ? (int)tree->value : 0;
		}
	}
	return object_sphere_layer(object);
}

/* an object in the view that is not drawn: the frame has no room for its node
matrices. A body's count in the room that the next frame keeps, and the log
says so, once in sixty frames */
static __attribute__((cold, noinline)) void matrices_missing(const struct n64_object *object, int count, int body)
{
	static unsigned long said;
	int far = object_past_range;

	/* (a shot: its dot, n64_projectile_dot_next) */
	lowest_refused = object->lowest;
	if (!body || (far && !level.horizon))
		return;
	*(far ? &level.horizon->player_matrices : &renderer.body_matrices) += count;
	if (said && renderer.frame_index - said < 60)
		return;
	said = renderer.frame_index;
	debugf("n64: frame matrices full: model %d not drawn in view %d (%d of its %d wanted, %d in use)\n",
		object->model_tag_index, renderer.view_count, count,
		far ? level.horizon->matrix_room : renderer.matrix_room, far ? level.horizon->matrix_count : renderer.matrix_count);
}

static void render_object(const struct n64_object *object)
{
	struct model_record *model;
	T3DMat4FP *matrices;
	T3DVec3 center;
	int node_count;
	int far, hidden;
	float flare_distance_squared = 0.f;
	struct n64_object wide;
	float wide_nodes[HORIZON_BODY_NODES][13];
	/* (debug flags looked up once: asked for each object in each view) */
	static int no_objects = -1, first_person_far = -1;

	if (no_objects < 0)
	{
		no_objects = n64_debug_flag("debug_no_objects");
		/* (measuring, "debug_fp_far": the first-person models' far versions
		with three or four views) */
		first_person_far = n64_debug_flag("debug_fp_far");
	}
	if (no_objects)
		return;
	if (!models.data || !renderer.viewport || object->model_tag_index < 0 ||
		object->model_tag_index >= models.tag_count || !(model = models.by_tag[object->model_tag_index]))
		return;
	far = 0;
	if (renderer.first_person && first_person_far && renderer.view_total > 2)
		far = model->far_count != 0;
	if (!renderer.first_person)
	{
		/* smaller than a pixel and a half across (past the game's range:
		horizon_least_pixels): not drawn; smaller than
		FAR_PIXELS: its far version, if it has one -- its size in pixels,
		2 r ppu / distance, compared squared (no square root or division,
		for each object in each view) */
		float dx = object->center[0] - renderer.cull_eye[0], dy = object->center[1] - renderer.cull_eye[1];
		float dz = object->center[2] - renderer.cull_eye[2];
		float distance_squared = dx * dx + dy * dy + dz * dz;
		float radius = object->radius;

		flare_distance_squared = distance_squared;

		/* wholly past the fog's end (before the frustum: the cheaper test),
		where no far hills are */
		if (renderer.fog && distance_squared > (renderer.visible_range + radius) * (renderer.visible_range + radius))
		{
			if (!renderer.horizon)
				return;
			object_past_range = 1;
		}
		if (distance_squared > radius * radius)
		{
			/* (a quarter of the screen: the far versions sooner) */
			float size = radius * 2.0f * renderer.pixels_per_unit * (renderer.view_total > 2 ? 0.6f : 1.f);
			float far_pixels = FAR_PIXELS * (screen_height * (1.f / 240.f));
			float least = object_past_range ? horizon_least_pixels(object) : 1.5f;

			size *= size;
			if (size < least * least * distance_squared)
				return;
			far = model->far_cards ? horizon_far_tree(distance_squared) :
				model->far_count && size < far_pixels * far_pixels * distance_squared;
		}
	}
	/* (the frustum is the drawn eye's: the centre moved as far, so that the
	test is the culling eye's) */
	center = (T3DVec3){{(object->center[0] + renderer.cull_shift[0]) * WORLD_SCALE,
		(object->center[1] + renderer.cull_shift[1]) * WORLD_SCALE, (object->center[2] + renderer.cull_shift[2]) * WORLD_SCALE}};
	if (!t3d_frustum_vs_sphere(&renderer.viewport->viewFrustum, &center, object->radius * WORLD_SCALE + 8.0f))
		return;
	object_in_view = 1;
	/* (a lamp or a door that moved while nothing showed it) */
	if (n64_object_poses_wait && object->key)
		n64_object_pose_wanted((long)object->key);
	node_count = object->node_count < model->node_count ? object->node_count : model->node_count;
	standin_queueing = NULL;
	if (node_count <= 0)
		return;
	/* (one that an earlier view of this frame drew has its matrices) */
	int body = object_past_range ? object->biped : object->tier <= N64_TIER_ACTOR || renderer.first_person;

	if (!matrices_fit(model->node_count, 1, body) && (long_drawing || !matrices_made(object->key)))
	{
		matrices_missing(object, model->node_count, body);
		return;
	}
	/* (for the game it is in view all the same, and within its range its model
	is kept, as before) */
	hidden = object_hidden(object, model - models.models, model);
	if (object_past_range &&
		(hidden || (object->tier == N64_TIER_ACTOR && renderer.view_total == 1 && vehicle_hidden(object))))
		return;
	/* (the view models kept: the weapon, not the arms, n64_render_game.c;
	on the PC Expansion cartridge only the arms rank with decoration in a
	first-person view) */
	if (renderer.first_person && object->tier == N64_TIER_FIRST_PERSON)
	{
		models.loaded[model - models.models].first_person_drawn = renderer.frame_index;
		models.loaded[model - models.models].first_person_view = (unsigned char)(renderer.view_count - 1);
	}
#ifdef HALO_N64_CUSTOM_MAPS
	/* (on the custom cartridge the arms keep the first-person tier:
	n64_render_view_model_arms) */
	models.loaded[model - models.models].arms = renderer.first_person &&
		(object->tier == N64_TIER_DECORATION || (object->tier == N64_TIER_FIRST_PERSON && view_model_arms));
#else
	models.loaded[model - models.models].arms = renderer.first_person && object->tier == N64_TIER_DECORATION;
#endif
	int tier = object->tier;
#ifdef HALO_N64_PC_EXPANSION
	/* (an obstacle with no stand-in to show -- none for this map (the
	converter made none, or OBSTACLE STAND-INS is off: every obstacle then),
	none for its kind: no hull, or none the converter could make, or no part
	for the object's permutations and nodes -- ranks with the actors:
	pushed out, nothing would show it. With OBSTACLE STAND-INS on, no
	push-out drops its model, not the gun's, an actor's or the HUD's, and
	an obstacle is always shown. With the row off, which puts the gun
	first, the local player's view model's load may push it out, after
	decoration and items (gun_first, push_out_may; kept with the tier,
	load_model: not where a view drew the model as an actor in the frames
	in flight), and it is drawn as nothing until it loads again; no other
	push-out drops it, not an actor's, an item's or the HUD's. Its own load
	may push out items, obstacles and decoration, as an actor's) */
	int gun_first = 0;

	if (tier == N64_TIER_OBSTACLE)
	{
		int nodes;

		if (!standin_parts(object, standin_type_of(object->obstacle_definition), &nodes))
		{
			tier = N64_TIER_ACTOR;
			gun_first = !standins_on;
		}
	}
#else
	int gun_first = 0;
#endif
	loading_lowest = object->lowest;
	loading_far = object_past_range;
	int loaded_now = load_model(model - models.models, tier, gun_first);
	loading_lowest = loading_far = 0;
	if (!object_past_range)
	{
		models.far_bytes -= models.loaded[model - models.models].far_bytes;
		models.loaded[model - models.models].far_bytes = 0;
	}
	lowest_refused = object->lowest && !loaded_now;
	if (hidden)
		return;
	if (!loaded_now)
	{
		if (object->obstacle_definition && long_drawing)
			long_refused |= 1UL << (object - long_objects);
		else if (object->obstacle_definition)
			standin_queue(object);
		return;
	}
	/* (kept for the end of the view's world; one more than there is room
	for is not drawn) */
	if (model->scale_shift && !long_drawing && !renderer.first_person)
	{
		int place = long_object_count;

		/* (a nearer one has the place of one past the game's range) */
		if (place == LONG_OBJECTS && !object_past_range && long_far)
			place = __builtin_ctzl(long_far);
		if (place < LONG_OBJECTS && long_viewport._matFP)
		{
			long_objects[place] = *object;
			long_object_count += place == long_object_count;
			long_far = (long_far & ~(1UL << place)) | (unsigned long)object_past_range << place;
		}
		return;
	}
	if (object_past_range)
		object = horizon_widened(object, flare_distance_squared, &wide, wide_nodes);
	/* an object seen in an earlier view of this frame has its matrices */
	matrices = long_drawing ? NULL : matrices_made(object->key);
	/* (load_model's push-out may have flushed the queued draws, and the
	flush queued the pending stand-ins, whose matrices count: the room
	checked again, as above, before this object's draws are kept pending) */
	if (!matrices && !matrices_fit(model->node_count, 1, body))
	{
		matrices_missing(object, model->node_count, body);
		return;
	}
#ifdef HALO_N64_PC_EXPANSION
	/* (an obstacle whose model the tiers' push-out may yet drop in this
	frame, load_model; not one past the game's range, which could fill the
	table) */
	if (object->obstacle_definition && standins.type_count && renderer.players <= 2 && !long_drawing && !object_past_range)
	{
		standin_pending_add(object, model - models.models);
		standin_queueing = object;
	}
#endif
	if (matrices)
		goto converted_already;
	object_motion_found();
	/* (without room for one matrix more it is drawn where it was posed) */
	int moved = motion_is_level(object_motion) && !renderer.first_person;
	if (moved && !matrices_fit(model->node_count + 1, 1, body))
	{
		object_motion = NULL;
		moved = 0;
	}
	matrices = matrices_take(model->node_count + moved, body);
	if (moved)
	{
		convert_motion_matrix(object_motion, matrices);
		matrices = (T3DMat4FP *)((uintptr_t)(matrices + 1) | MATRICES_MOVED);
	}
	if (object->key && !long_drawing)
	{
		for (int probe = 0; probe < 8; probe++)
		{
			struct converted_matrices *entry = &converted[(object->key * 2654435761u + probe) % CONVERTED_SLOTS];

			/* (an object past the game's range keeps nobody's place) */
			if (entry->frame != renderer.frame_index || (!object_past_range && horizon_matrices_have(entry->matrices)))
			{
				entry->frame = renderer.frame_index;
				entry->key = object->key;
				entry->matrices = matrices;
				break;
			}
		}
	}
	convert_node_matrices(object, model, matrices, node_count, NULL);
	/* (what a display on the weapon needs: n64_weapon_details.c) */
	if (renderer.first_person)
	{
		n64_render_first_person_model = object->model_tag_index;
		n64_render_first_person_matrices = (unsigned long)matrices;
	}
converted_already:
	renderer.objects++;
	unsigned long color = ((unsigned long)object->tint[3] << 24) | ((unsigned long)object->tint[0] << 16) |
		((unsigned long)object->tint[1] << 8) | object->tint[2];
	struct flare_draw flare = {0};

	queueing_key = object->key;
	queueing_distance_squared = flare_distance_squared;
	queueing_radius = object->radius;
	if (object->flare && shield_flare && !renderer.first_person)
		flare_prepare(object, model, node_count, matrices, flare_distance_squared, &flare);
	/* (SCREEN CHEAT: no body; its veins with a plain depth test, or where the
	flash would be, its shape flat in the colour) */
	if (flare_only)
	{
		if (!flare.mode && !flare.color)
		{
			standin_queueing = NULL;
			return;
		}
		flare.mode = !flare.mode ? MODEL_FLARE_FLAT : MODEL_FLARE_DEPTH;
	}

	/* (its draws and its flare's, in this view: the panel's depth offset) */
	queued_layer = object_nearer_layer(object);
#if MIST_ON_FEET
	/* a body in the ground mist, for draw_mist_feet. Not one in camouflage, or
	with its flare alone: the mist would show the place. (In an online game the
	bodies come over the network, not marked as bipeds: none for them) */
	if (object->biped && feet.room && !renderer.first_person && object->tint[3] == 255 && !flare_only && !far &&
		object->center[2] - object->radius <= level.mist_floor + FOOT_NODE && object->center[2] >= level.mist_floor &&
		flare_distance_squared * (FOOT_LEAST * FOOT_LEAST) < renderer.pixels_per_unit * renderer.pixels_per_unit * (FOOT_TOP * FOOT_TOP))
	{
		if (__builtin_expect(feet.model < 0, 0))
			mist_feet_record(object, model);
		if (object->model_tag_index == feet.model)
		{
			feet.at[feet.count++] = (struct mist_body){matrices, flare_distance_squared, queued_layer};
			feet.room--;
		}
	}
#endif
	/* (a run of batches alike drawn as one: its first's block holds them
	all, mark_batch_runs) */
	if (far)
	{
		/* (a region whose permutation leaves its shield out: the far
		version's shield batches too -- the depleted stand's. There are
		any only where models.py convert_far keeps a stand's shield in its
		far version) */
		int no_shield = 0;

		for (int r = 0; r < model->region_count && r < object->region_count; r++)
		{
			struct region_record *region = &models.regions[model->first_region + r];
			int permutation = object->region_permutations[r];
			int geometry_index = permutation < region->permutation_count ?
				models.permutations[region->first_permutation + permutation] : -1;

			if (geometry_index >= 0 && (geometry_index & PERMUTATION_NO_SHIELD))
				no_shield = 1;
		}
		for (int b = model->far_first; b < model->far_first + model->far_count;
			b += batch_run_length(model->first_batch + b))
		{
			if (no_shield && (models.batches[model->first_batch + b].flags & MATERIAL_SHIELD))
				continue;
			if (!flare_only)
				queue_draw(model - models.models, b, color, matrices);
			if (flare.mode)
				queue_flare(model - models.models, b, flare.color, flare.matrices, flare.mode, flare.scale, flare.haze);
		}
		queued_layer = 0;
		standin_queueing = NULL;
		return;
	}
	for (int r = 0; r < model->region_count; r++)
	{
		struct region_record *region = &models.regions[model->first_region + r];
		int permutation = r < object->region_count ? object->region_permutations[r] : 0;
		int geometry_index, no_shield;
		struct geometry_record *geometry;

		if (!region->permutation_count)
			continue;
		if (permutation >= region->permutation_count)
			permutation = 0;
		geometry_index = models.permutations[region->first_permutation + permutation];
		if (geometry_index < 0)
			continue;
		no_shield = geometry_index & PERMUTATION_NO_SHIELD;
		geometry = &models.geometries[geometry_index & ~PERMUTATION_NO_SHIELD];
		for (int b = geometry->first_batch; b < geometry->first_batch + geometry->batch_count; b += batch_run_length(b))
		{
			/* (a run is one texture and flags: its first's) */
			if (no_shield && (models.batches[b].flags & MATERIAL_SHIELD))
				continue;
			if (!flare_only)
				queue_draw(model - models.models, b - model->first_batch, color, matrices);
			if (flare.mode)
				queue_flare(model - models.models, b - model->first_batch, flare.color, flare.matrices, flare.mode,
					flare.scale, flare.haze);
		}
	}
	queued_layer = 0;
	standin_queueing = NULL;
}

/* without the game's HUD (debug_no_hud), a crosshair in the middle of
each view; always the line between the views */
static void draw_crosshairs(void)
{
	rdpq_sync_pipe();
	rdpq_set_scissor(0, 0, SCREEN_WIDTH, SCREEN_HEIGHT);
	rdpq_set_mode_fill(RGBA32(0x60, 0xD0, 0xFF, 0xFF));
	for (int i = 0; i < renderer.view_count && n64_debug_flag("debug_no_hud"); i++)
	{
		int x0 = renderer.rects[i][0], y0 = renderer.rects[i][1], x1 = renderer.rects[i][2], y1 = renderer.rects[i][3];
		int x, y;

		n64_render_hud_rect(&x0, &y0, &x1, &y1);
		x = (x0 + x1) / 2;
		y = (y0 + y1) / 2;

		rdpq_fill_rectangle(x - 6, y, x - 2, y + 1);
		rdpq_fill_rectangle(x + 2, y, x + 6, y + 1);
		rdpq_fill_rectangle(x, y - 5, x + 1, y - 1);
		rdpq_fill_rectangle(x, y + 2, x + 1, y + 6);
	}
	/* (not over a pause screen: it covers both views, and the line would
	cross its text) */
	if (renderer.view_count == 2 && !pause_covers)
	{
		/* the line between the two views: two of the 3D's lines, in the
		display's pixels (n64_render_hud_rect) */
		int x0 = 0, y0 = renderer.rects[1][1] - 1, x1 = 0, y1 = renderer.rects[1][1] + 1;

		n64_render_hud_rect(&x0, &y0, &x1, &y1);
		rdpq_set_mode_fill(RGBA32(0, 0, 0, 0xFF));
		rdpq_fill_rectangle(0, y0, SCREEN_WIDTH, y1);
	}
	pause_covers = 0;
}

static void draw_counter(void)
{
	unsigned long long now = get_ticks();

	if (!renderer.fps_window_start)
		renderer.fps_window_start = now;
	renderer.fps_frames++;
	if (now - renderer.fps_window_start >= TICKS_PER_SECOND)
	{
		renderer.fps = (int)((unsigned long long)renderer.fps_frames * TICKS_PER_SECOND * 10 / (now - renderer.fps_window_start));
		renderer.fps_frames = 0;
		renderer.fps_window_start = now;
	}
	if (notice_high_detail_until && get_ticks() < notice_high_detail_until)
	{
		/* (high or ultra detail asked for, but the map left no room for it:
		6 seconds, centred and away from the crosshairs -- with one view in the
		upper fifth, with more on the line between them; the debug font's
		letters are 6 pixels wide) */
		const char *detail = want_high_detail == N64_DETAIL_ULTRA ? "ULTRA" : "HIGH";
		int width = 6 * (29 + (int)strlen(detail));

		rdpq_sync_pipe();
		rdpq_set_scissor(0, 0, SCREEN_WIDTH, SCREEN_HEIGHT);
		if (renderer.view_count > 1)
			n64_plain_text((SCREEN_WIDTH - width) / 2, SCREEN_HEIGHT / 2,
				"NOT ENOUGH MEMORY FOR %s DETAIL", detail);
		else
		{
			n64_plain_text((SCREEN_WIDTH - width) / 2, SCREEN_HEIGHT / 5,
				"NOT ENOUGH MEMORY FOR %s DETAIL", detail);
			n64_plain_text((SCREEN_WIDTH - 6 * 11) / 2, SCREEN_HEIGHT / 5 + 10,
				"ON THIS MAP");
		}
	}
	else
		notice_high_detail_until = 0;
	counter_bottom = 0;
	if (renderer.hide_counter)
		return;
	rdpq_sync_pipe();
	rdpq_set_scissor(0, 0, SCREEN_WIDTH, SCREEN_HEIGHT);
	n64_plain_text(8, 12, "%d.%d FPS tick %lu.%lu draw %lu.%lu wait %lu.%lu",
		renderer.fps / 10, renderer.fps % 10, n64_last_tick_us / 1000, (n64_last_tick_us % 1000) / 100,
		render_cpu_us / 1000, (render_cpu_us % 1000) / 100, render_wait_us / 1000, (render_wait_us % 1000) / 100);
	/* the 3D's resolution (narrower with medium and chunky: the screen's
	after it), 480 lines interlaced */
	if (hud3d.buffer)
		n64_plain_text(8, 22, "3D %dx%d, HUD %dx%d",
			chunky_width(hud3d.width), hud3d.height, SCREEN_WIDTH, SCREEN_HEIGHT);
	else if (chunky_width(SCREEN_WIDTH) != SCREEN_WIDTH)
		n64_plain_text(8, 22, "3D %dx%d ON %dx%d", chunky_width(SCREEN_WIDTH),
			SCREEN_HEIGHT, SCREEN_WIDTH, SCREEN_HEIGHT);
	else
		n64_plain_text(8, 22, "3D %dx%d%s", SCREEN_WIDTH, SCREEN_HEIGHT,
			SCREEN_HEIGHT > 240 ? " INTERLACED" : "");
	int line = 32;
	char text[80];

	/* a streamed level: its chunks in memory (of its slots), those in view
	but not in memory yet, the heap, the models' cache and the models that
	found no room (drawn as nothing) */
	if (level.stream)
	{
		int used = 0;

		for (int i = 0; i < level.slot_count; i++)
			used += level.slot_chunk[i] >= 0;
		n64_plain_text(8, line, "LEVEL %d/%d WAITING %d HEAP %lu KB", used,
			level.slot_count, level.stream_waited, n64_heap_free() / 1024);
		line += 10;
		n64_plain_text(8, line, "MODELS %lu KB MISSING %d",
			(models.loaded_bytes + models.texture_bytes) / 1024, models.missing_last);
		line += 10;
	}
	/* the terrain's tiles: big ones drawn (of the slots), near batches
	still waiting for theirs */
	if (tiles.data)
	{
		n64_plain_text(8, line, "GROUND TILES NEAR %d/%d WAITING %d",
			tiles.big_drawn_last, tiles.slot_count, tiles.waiting_last);
		line += 10;
	}
	/* the game's (a campaign's objects: n64_campaign.c) */
	if (n64_game_debug_line(text, sizeof(text)))
	{
		n64_plain_text(8, line, "%s", text);
		line += 10;
	}
	if (n64_game_debug_line_2(text, sizeof(text)))
	{
		n64_plain_text(8, line, "%s", text);
		line += 10;
	}
	/* (the last line's baseline is 10 above line: the line under it) */
	counter_bottom = line - 9;
}

void n64_profile_poll(void);

void n64_render_frame_end(void)
{
	/* (views given for a frame that had already begun: not the next one's) */
	renderer.view_bounds_count = 0;
	/* (a frame's own: the menu's and the loading screen's frames are never
	blank) */
	blank_frame = 0;
	n64_sound_poll();
	/* (measuring, "debug_fog_test=5": each frame's counts) */
	if (debug_fog_test == 5)
	{
		static unsigned long last_batches, last_objects, last_triangles;

		debugf("frame %lu: %lu batches, %lu objects, %lu triangles\n", renderer.frame_index,
			renderer.batches - last_batches, renderer.objects - last_objects, renderer.triangles - last_triangles);
		last_batches = renderer.batches;
		last_objects = renderer.objects;
		last_triangles = renderer.triangles;
	}
	flush_draws();
	stretch_view();
	hud_display_phase();
	render_phase(PHASE_NONE);
	n64_profile_poll();
	draw_crosshairs();
	draw_counter();
	debug_rdpq_mark("frame end");
	/* (the display shown: with the HUD at 640x240, not hud3d, attached) */
	if (hud3d.buffer)
		rdpq_detach_cb((void (*)(void *))display_show, hud_display);
	else if (display_mode == DISPLAY_MENU)
	{
		/* (the menu's pace: shown at its period's field, menu_pace) */
		menu_pace.show_at = menu_pace.start_field + menu_pace.period - 1;
		rdpq_detach_cb(menu_pace_rdp_done, renderer.surface);
	}
	else
		rdpq_detach_show();
	n64_render_wait_sync_full();
	/* (ZOOM SHADE AUTO's measure, the first frames') */
	if (!n64_render_blend_chosen)
		blend_frame();
	render_cpu_us = TICKS_TO_US(TICKS_READ() - render_start_ticks);
	renderer.draw_ticks += TICKS_READ() - render_start_ticks;
	if (!(renderer.frame_index % 120))
	{
		unsigned long n64_stack_used(void);
		heap_stats_t heap;
		unsigned long long now = get_ticks();

		/* (the statistics, with "debug_stats": formatting them, the heap's
		walk and the stack's scan cost the frame they were printed in) */
		int stats = n64_debug_flag("debug_stats");

		if (renderer.window_start && stats)
		{
			debugf("frames: %lu.%lu fps; per frame: draw %llu us (level %llu, objects %llu, first person %llu, hud %llu), tick %lu us\n",
				(unsigned long)(120ULL * TICKS_PER_SECOND * 10 / (now - renderer.window_start) / 10),
				(unsigned long)(120ULL * TICKS_PER_SECOND * 10 / (now - renderer.window_start) % 10),
				TICKS_TO_US(renderer.draw_ticks) / 120, TICKS_TO_US(renderer.level_ticks) / 120,
				TICKS_TO_US(renderer.object_ticks) / 120, TICKS_TO_US(renderer.first_person_ticks) / 120,
				TICKS_TO_US(renderer.hud_ticks) / 120, n64_last_tick_us);
		}
		renderer.window_start = now;
		renderer.draw_ticks = renderer.level_ticks = renderer.object_ticks = renderer.first_person_ticks = 0;
		renderer.hud_ticks = 0;
		if (stats)
		{
			extern unsigned long n64_exceptions_emulated;
			static unsigned long exceptions_before;

			sys_get_heap_stats(&heap);
			debugf("render: frame %lu, per frame %lu clusters, %lu batches, %lu objects, %lu triangles; heap %d KB free, stack %lu KB used; "
				"models %lu KB (%lu reads), textures %lu KB (%lu reads), %lu refused for a texture, %lu pushed out; "
				"%lu exceptions emulated\n",
				renderer.frame_index, renderer.clusters / 120, renderer.batches / 120, renderer.objects / 120,
				renderer.triangles / 120, heap.free / 1024, n64_stack_used() / 1024,
				models.loaded_bytes / 1024, models.reads, models.texture_bytes / 1024, models.texture_reads,
				models.texture_refusals, models.pushed_out, n64_exceptions_emulated - exceptions_before);
			if (level.stream)
				debugf("render: level clusters %lu KB in memory, %lu read\n", level.resident_bytes / 1024,
					level.stream_reads);
			exceptions_before = n64_exceptions_emulated;
		}
		if (geometry_profile_enabled > 0)
		{
			debugf("geometry/120frames: requests %lu hit %lu miss %lu wrap %lu bytes %lu; dma %llu us convert/writeback %llu us wrap-wait %llu us\n",
				geometry_profile.requests, geometry_profile.hits, geometry_profile.misses,
				geometry_profile.wraps, geometry_profile.bytes,
				TICKS_TO_US(geometry_profile.dma_ticks), TICKS_TO_US(geometry_profile.convert_ticks),
				TICKS_TO_US(geometry_profile.wait_ticks));
			memset(&geometry_profile, 0, sizeof(geometry_profile));
		}
		renderer.clusters = renderer.batches = renderer.triangles = renderer.objects = 0;
	}
}
