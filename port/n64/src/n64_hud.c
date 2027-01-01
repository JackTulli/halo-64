/*
N64_HUD.C

The HUD's drawing (n64.h): the game's own HUD code (interface/hud*.c,
motion_sensor.c, game_engine.c) lays out its bitmaps, meters, numbers and
text; port/n64/game/n64_hud_game.c hands each quad here. The bitmaps are
half-size sprites on the cartridge (tools/n64/hud.py), loaded on first use;
with the HUD 640 across (high detail's, HUD RESOLUTION's) the full-width set
beside them where there is room (n64_hud_set_wide), drawn a texel a pixel
across. The WIDESCREEN picture has sets of its own, three quarters as wide
(<map>-ws.list): each is Halo's art made for the pixels it is drawn on.
Halo's reticles are drawn a texel a pixel in all of them, and in split screen
from sprites of their own (tools/n64/hud_reticles.py). The one that a single
player sees is drawn from a sprite for the display's pixels at 480 lines and
between 320 and 640 across, and at 640x240 where the full-width set does not have
it (fine_quad).

An upright quad is a blit (rdpq handles bitmaps larger than TMEM by parts);
a rotated one is textured triangles. A meter's texture is made on the CPU,
only the part of the sprite the quad shows, and kept until its value or
colours change.

Halo's HUD code costs the N64 several milliseconds a view, so each view's
HUD is recorded (an rspq block) and the game draws it every other frame,
the views taking turns; in between the recording is shown again. Whatever
a recording uses stays in memory: the sprites until the next map, the
meters' textures in fixed slots. A recording is begun with room on the
heap, models dropped from the cache for it if need be; without it the view
is drawn as it goes, unrecorded, that frame.
*/

#include <libdragon.h>
#include <malloc.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "n64.h"

#define MAXIMUM_SPRITES 256
/* The PC maps' HUD: packed sprites (rom:/hud/<map>.subs), the meters'
places by size, the critical sprites first with a reserve on the heap and
the arena -- on the cartridges whose maps have HUD images larger than
256x256 for the converter to pack (tools/n64/hud.py): the PC Expansion's
and the Custom Edition's (the PC's HUD bitmaps); there, only on the maps
whose HUD the converter packed (n64_hud_packed). The Xbox maps -- every
cartridge's -- have none. On the other cartridges their HUD is v0.6.6's;
on these two a map with no packed sprite has v0.6.6's HUD but for one rule
(hud_sprite): a view whose recording left an image out is drawn live the
next time, and an image left out of a live view is asked for again
HUD_RETRY_VIEWS views later */
#if defined(HALO_N64_PC_EXPANSION) || defined(HALO_N64_CUSTOM_MAPS)
#define HUD_PACKING 1
#else
#define HUD_PACKING 0
#endif
/* packed sprites a map may have (rom:/hud/<map>.subs) */
#define MAXIMUM_PACKED_SPRITES 64
/* the panels' parts a map's lists place (tools/n64/hud_panels.py) */
#define MAXIMUM_PLACES 4
/* the parts of split screen's cards (n64_hud_card) */
#define MAXIMUM_CARD_PARTS 16
/* the reticles of a map's HUDs (Halo's sheets: 17) */
#define MAXIMUM_FINE 40
/* (v0.6.6's meter slots, without HUD_PACKING) */
#define METER_CACHE 12
#define MAXIMUM_VIEWS 4
#define HUD_INTERVAL 2
/* the meters' textures: RGBA16, at most 128x32 (the part of a meter
shown), each in a place of the meter block made at boot (n64_hud_reserve):
12 places of 8 KB, or with the half-size sprites places by size for the
most meter textures the player count's HUDs draw at once (meter_layout) */
#define METER_SLOT_WIDTH 128
#define METER_SLOT_HEIGHT 32
#define METER_BLOCK (12 * METER_SLOT_WIDTH * METER_SLOT_HEIGHT * 2)
#define MAXIMUM_METER_PLACES 36
#define BLIP_SIZE 16

#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
/* uploads of a sprite's rectangle kept as recordings (below) */
#define UPLOAD_BLOCKS 48
/* the heap a view's recording is begun with (n64_render_make_room), in
pieces to be had at once: the recording and the sprites and uploads it loads
come out of it. libdragon records into two chains of chunks, the RSP's
commands and the RDP's, each chunk twice the last from 256 bytes on: a
view's HUD takes 4 to 8 KB (chunks of up to 2 KB), with the scores of ten
players shown 16 KB (up to 4 KB), and pieces of 4.5 KB hold both chains that
far. A longer recording's 8 and 16 KB chunks come out of what larger pieces
there are or out of the uncached blocks' reserve (n64_main.c), as far as
n64_hud_recording_limit lets it grow */
#define RECORDING_ROOM_PIECE 4608
#define RECORDING_ROOM_PIECES 7
/* the pieces that hold rdpq's largest chunk (~16 KB) too: where the heap has
them, nothing else is looked for. On a full map its free room is in many
pieces and these were often not there, with 100 KB free: each view's HUD was
then drawn anew every frame (recording_room) */
#define RECORDING_LARGE_PIECE (18 * 1024)
#define RECORDING_LARGE_PIECES 3
/* the free heap under which the models fill it (they stop at 96 KB,
n64_render.c's MODEL_HEAP_MARGIN) */
#define RECORDING_FULL_HEAP (192 * 1024)
/* the most the views' recordings take together of what the uncached blocks'
reserve lends a full heap; the loan's other 8 KB are for the recordings just
replaced, whose memory comes back once the RSP is past them */
#define RECORDINGS_LENT (24 * 1024)
/* the largest image (the room asset_load takes for it, and 1 KB) that
decides on the whole heap's room: a 128x128 image at 2 bytes a texel -- its
texels, its sprite headers and the room left for decompressing it where it
lies, within 1 KB -- and 1 KB. A larger one, a 256x256 image of 64 or
128 KB, decides on the room the map had before the converter's savings
(n64_heap_has_held, n64_heap_free_held): those bytes are not counted for
it, as for the display's other choices. Smaller images keep the whole
heap's room: where the model cache has filled the bytes given back, the
free total less them leaves a small image no room that it has before
the savings (in a test match on a Custom Edition map, four of its 1 to
5 KB images) */
#define HUD_LARGE_IMAGE (128 * 128 * 2 + 1024 + 1024)
/* the heap a HUD sprite leaves free for the game besides its own bytes: for
the HUD's critical sprites (hud_n64_load_critical_first) the most the game
itself took in play with no HUD sprites at all, 27088 bytes (Death Island,
one player, eight bots, 2400 game frames), and at least 15% more; for the
rest of the HUD 8 KB more, so that a critical sprite asked for later finds
room the rest did not take. Without that much after it, a sprite is left
out, as without room -- except where a weapon's critical sprites take the
memory of the weapon they replace (swap_critical) */
#define HUD_HEAP_RESERVE (32 * 1024)
#define HUD_HEAP_RESERVE_REST (40 * 1024)
/* the HUD views after which a critical sprite left out is asked for again */
#define HUD_RETRY_VIEWS_CRITICAL 4
/* the HUD views after which a sprite left out for want of room is asked for
again */
#define HUD_RETRY_VIEWS 32
/* (the custom cartridge) the HUD views, from its first such try, for which
a critical sprite wanted and missing keeps the local player's view models
out where its last try did not find too few bytes free -- it was left out
of a recording, or found no piece its size -- (n64_hud_view_model_room);
the critical pass asks for it again every HUD_RETRY_VIEWS_CRITICAL views */
#define CRITICAL_HOLD_VIEWS (2 * HUD_RETRY_VIEWS)
/* the largest image (the room asset_load takes for it and 1 KB) for which a
view's HUD may push models out (n64_render_push_out_for_hud): a 128x128
image at 2 bytes a texel -- its texels, its sprite headers and the room left
for decompressing it where it lies, within 1 KB (the PC Expansion maps'
three such images take 32,938-32,961 bytes) -- and 1 KB. The HUD's 256x256
images (64 or 128 KB), which v0.6.6 too loads only where the heap has room
for them, do not: on Death Island the push-out dropped the ground weapons'
models again and again for them */
#define PUSH_OUT_LARGEST HUD_LARGE_IMAGE
/* the push-outs an image may ask for in a map, counted for the image across
its views, whatever each one did (an image whose push-out pushed models out
and still found no room asks no more) */
#define PUSH_OUT_TRIES 3

/* the float helpers the quads need, inline: newlib's fminf and fmaxf asked
__fpclassifyf about every argument, and floorf and ceilf were calls */
static inline float min_f(float a, float b) { return a < b ? a : b; }
static inline float max_f(float a, float b) { return a > b ? a : b; }
static inline int floor_int(float x) { int i = (int)x; return (float)i > x ? i - 1 : i; }
static inline int ceil_int(float x) { int i = (int)x; return (float)i < x ? i + 1 : i; }

enum
{
	_mode_none,
	_mode_over,      /* colour * texture over the framebuffer */
	_mode_meter,     /* a meter's texture (opaque or cut out) */
	_mode_meter_glow, /* a meter's texture, partly over (it keeps most of the framebuffer) */
	_mode_blip,      /* motion sensor blips */
	_mode_dense,     /* _mode_over with up to twice the texels' alpha (nav points) */
};

static struct
{
	char map_name[32];
	/* rom:/hud/<map>.list: 16 characters a sprite */
	char *names;
	int name_count;
	/* the sets for the WIDESCREEN picture in use (the map's: chosen as a
	game starts); the units from one digit to the
	next for the half-size set's hand-set digits (0: Halo's own); the sprites
	whose meters are blended by their shape (meter_blended), the averaged
	ones, not drawn again for the display and as wide as without WIDESCREEN
	(texels_across), and the rounds' empty slots, drawn from their meter's
	corner, a unit further left and some a unit higher (whole_texels), a bit
	each */
	int squeezed, digit_pitch;
	/* the sets' files: "-ws" or "" after the map's name (read_set) */
	const char *set;
	unsigned long blended[MAXIMUM_SPRITES / 32], averaged[MAXIMUM_SPRITES / 32];
	unsigned long slots[MAXIMUM_SPRITES / 32], higher[MAXIMUM_SPRITES / 32];
	/* split screen's own sprite of an image that it draws at half size, a
	texel of it a pixel (the reticles, tools/n64/hud_reticles.py); 0: none */
	unsigned char split_of[MAXIMUM_SPRITES];
	/* the one of them that this view wanted and that is not loaded (split_load
	at the view's end; 0: none), whether an image of the view was left out for
	want of room, hud.views at the last second sprite that found no spare room
	(+1; 0 none), and the heap's bytes in those that are loaded (0: none is) */
	unsigned char split_wanted, left_out;
	unsigned short split_refused_at;
	unsigned long split_loaded;
	/* one player: Halo's reticles, which have a sprite each for the pixels
	of 480 lines and others (tools/n64/hud_reticles.py FINE_SETS): the images
	that hold them, a bit each; each one's image, its rectangle in the
	half-size set's texels, and whether the full-width sheet has that drawing
	itself. The one sprite that is loaded, its set (fine_set), its reticle,
	its left column and top row from the rectangle's middle in pixels, the
	heap's bytes in it; the reticle that this view wanted (+1; 0 none:
	fine_load at the view's end), and whether the view drew it */
	unsigned long fine_images[MAXIMUM_SPRITES / 32];
	struct { unsigned char image, s0, t0, s1, t1, sheet; } fine_places[MAXIMUM_FINE];
	sprite_t *fine;
	unsigned long fine_bytes;
	signed char fine_x, fine_y;
	unsigned char fine_count, fine_is, fine_is_set, fine_wanted, fine_drawn;
	/* hud.views at the last that found no spare room (+1; 0 none) */
	unsigned short fine_refused_at;
	/* the panels' parts that stand elsewhere than Halo's units put them, or
	draw a sprite of their own (n64_hud_place): the half-size set's */
	struct { short x, y, across, sprite; } places[MAXIMUM_PLACES];
	int place_count;
	/* split screen's ammunition and grenade cards (tools/n64/hud_cards.py),
	the half-size set's and the full-width set's: the image a part stands
	for, its place in its HUD tag (-1 -1: wherever that image is), its texels
	on the cards' sprite (a digit's), the columns and rows from Halo's anchor
	of the ammunition's card, the columns from a digit to the next (0: no
	count, -1: a panel); and that sprite */
	struct card_part { short image, x, y; unsigned char s, t, width, height; signed char across, down, pitch; }
		cards[2][MAXIMUM_CARD_PARTS];
	int card_count[2], card_sprite;
	/* rom:/hud/<map>-wide.list, the full-width set (the same numbers),
	read when first asked for; the memory it all loads into (its first
	line); whether it is drawn from (n64_hud_set_wide) */
	char *wide_names;
	int wide_name_count;
	unsigned long wide_bytes;
	int wide;
	sprite_t *sprites[MAXIMUM_SPRITES];
	unsigned char missing[MAXIMUM_SPRITES];
	/* a loaded sprite's set: full width (twice the half-size set's texels
	across) */
	unsigned char sprite_wide[MAXIMUM_SPRITES];
	int x0, y0, x1, y1;
	int view_count;
	int mode;
	surface_t blip;
	rspq_block_t *recordings[MAXIMUM_VIEWS];
	/* the heap each view's last recording took (0: not known, asked again);
	what the uncached blocks had taken when the one under way began, and the
	bytes at which it is ended (n64_hud_recording_limit; 0: none); whether a
	full heap's large pieces were once missing on this map (recording_room);
	and the times a view found no room for a recording without the limit */
	unsigned long recorded_bytes[MAXIMUM_VIEWS], recorded_from, recorded_limit;
	int recorded_pieces;
	unsigned char recorded_refused[MAXIMUM_VIEWS];
	unsigned long view_frames[MAXIMUM_VIEWS];
	/* (whether a pause screen covered the view's last recording: its
	messages were left out) */
	unsigned char recorded_covered[MAXIMUM_VIEWS];
	/* (whether the view's HUD as last drawn has the scores' table in it:
	n64_hud_table_drawn) */
	unsigned char table[MAXIMUM_VIEWS];
	int view;      /* the view begun */
	int recording; /* the view being recorded, or -1 */
	int live;      /* the view drawn as it goes, unrecorded (no room for a recording) */
	/* statistics: microseconds in the HUD, its quads and meters, every 240
	views; one view's quads are logged at view 600 */
	unsigned long begin_ticks, ticks, quad_ticks, meter_ticks, quads, views;
	int dump;
	/* (a frame without a world: what its view shows, 0 while that changes, and
	what the last such frame showed: n64_hud_rest) */
	long rest, rested;
	/* what the last sprite quad left in TMEM (tile 0): its pixels and
	rectangle; NULL when anything else has been loaded since */
	const void *tmem_pixels;
	int tmem_s0, tmem_t0, tmem_s1, tmem_t1;
	/* statistics: quads drawn by the fast path, uploads it skipped */
	unsigned long fast_quads, skipped_uploads;
	/* the texture filter set: point sampling for the quads drawn at their
	sprite's own size, bilinear for the rest */
	int point;
	/* n64_hud_inset; -1 before it is first asked for */
	int inset;
	/* the teammates' markers being drawn (draw_markers): their sprite takes
	only room that is free, with HUD_HEAP_RESERVE_REST left besides it -- no
	model pushed out, no module given back for it -- and one left out is
	asked for again markers_retry views later (hud.views at that, +1; 0
	none; HUD_RETRY_VIEWS, or MARKERS_GIVEN_BACK_VIEWS after it was given
	back: n64_hud_give_back_markers); the sprite's number once loaded */
	int markers;
	unsigned short markers_refused_at, markers_retry;
	int marker_sprite;
	unsigned long marker_bytes;
	/* a view's markers' pass (draw_markers, n64_hud_marker_quad): 0 the
	sprite not asked for yet, 1 asked for and there, -1 not there; whether
	its mode is set and its texels loaded; its texels across for one of the
	game's; its pixels */
	int marker_state, marker_loaded;
	float marker_across;
	surface_t marker_surface;
	/* the smallest sprite (not the markers') refused while a view's HUD was
	recorded, where nothing can be given back (its bytes; 0 none): the
	markers' sprite given back at the next view's turn, before the
	recording, where its bytes would have held it (n64_hud_begin) */
	unsigned long markers_yield;
	/* by view, the room the last image without room asked for (hud_sprite),
	sought before that view's next recording (n64_render_push_out_for_hud),
	and the image's number; 0: none */
	unsigned long push_need[MAXIMUM_VIEWS], push_image[MAXIMUM_VIEWS];
	int push_pieces[MAXIMUM_VIEWS];
	int push_sprite[MAXIMUM_VIEWS];
	/* an image whose push-out pushed models out and still found no room, or
	that asked PUSH_OUT_TRIES times: not asked for again until the map's end
	(release_sprites); the push-outs it asked for */
	unsigned char push_gave_up[MAXIMUM_SPRITES];
	unsigned char push_tries[MAXIMUM_SPRITES];
#if HUD_PACKING
	/* hud.views when each sprite was last left out for want of room (+1,
	its low 16 bits; 0 never): asked for again HUD_RETRY_VIEWS views later */
	unsigned short refused_at[MAXIMUM_SPRITES];
	/* a view whose recording left a sprite out for want of room: drawn as it
	goes the next time, where the sprite needs no recording's room */
	unsigned char live_next[MAXIMUM_VIEWS];
	/* the critical pass under way (n64_hud_critical_pass), its number (0 to
	65534), and the pass each sprite was last asked for in (+1; 0
	never): a sprite asked for in this pass or the views' last is critical, kept
	with HUD_HEAP_RESERVE; the rest with HUD_HEAP_RESERVE_REST. The bytes
	each sprite loaded into, or wants (a critical sprite this pass left out
	for want of room: wanted); a swap under way (swap_critical), and
	hud.views at the last that failed (+1; 0 none). Patient: the nav
	points' arrows being asked for (n64_hud_ensure_sprites_patient) */
	int critical_pass;
	int patient;
	unsigned short pass;
	unsigned short asked[MAXIMUM_SPRITES];
	unsigned short held[MAXIMUM_SPRITES]; /* in 16 bytes */
	int wanted_count;
	int swapping;
	unsigned short swap_failed_at;
	/* each sprite's SPRITE_ flags: wanted (above), loaded into the arena
	(arena_load), decoration (the critical pass found it an outline or a
	meter's frame: the owner's tiers, the first given back for a critical
	one); and the sprite whose room in the arena the pass found taken by
	sprites no longer critical (+1: a refill at the pass's end,
	arena_refill) */
	unsigned char flags[MAXIMUM_SPRITES];
	int arena_refill;
	/* the critical pass each sprite was last marked in as a sprite of a
	weapon some player carries, held or not (+1; 0 never): never given back
	for another critical sprite */
	unsigned short carried[MAXIMUM_SPRITES];
	/* rom:/hud/<map>.subs (tools/n64/hud.py pack): sprites cropped to one
	sprite rectangle of a large image (in its half-size texels), and whether
	an image has any */
	struct { short image, sprite, s0, t0, s1, t1; } packed[MAXIMUM_PACKED_SPRITES];
	int packed_count;
	unsigned char has_packed[MAXIMUM_SPRITES];
	/* the packed sprite an image is drawn from whole (the digits', the
	motion sensor's: its box of what is not clear), +1; 0 none */
	unsigned char whole[MAXIMUM_SPRITES];
#ifdef HALO_N64_CUSTOM_MAPS
	/* the free bytes each sprite not loaded needs (in 16 bytes; 0: none)
	where a try left it out -- SPRITE_FREE_SHORT where the last found too
	few bytes free for it over its reserve -- and hud.views when it was
	first so (+1, its low 16 bits): the room the local player's view models
	leave the critical ones on a map whose HUD is packed
	(n64_hud_view_model_room) */
	unsigned short short_of[MAXIMUM_SPRITES];
	unsigned short short_at[MAXIMUM_SPRITES];
	/* a critical pass has run on this map (n64_hud_view_models_wait) */
	int passed;
#endif
} hud = {.inset = -1, .recording = -1, .marker_sprite = -1};

#define SPRITE_WANTED 1
#define SPRITE_IN_ARENA 2
#define SPRITE_DECORATION 4
#define SPRITE_FREE_SHORT 8
static inline int sprite_flag(int number, int flag) { return hud.flags[number] & flag; }
static inline void sprite_set(int number, int flag) { hud.flags[number] |= (unsigned char)flag; }
static inline void sprite_clear(int number, int flag) { hud.flags[number] &= (unsigned char)~flag; }
/* the bytes a sprite holds or wants (hud.held, in 16 bytes) */
static inline unsigned long held_bytes(int number) { return (unsigned long)hud.held[number] << 4; }
static inline void set_held(int number, unsigned long bytes) { hud.held[number] = (unsigned short)((bytes + 15) >> 4); }
/* a view whose recording left a sprite out: drawn live the next time */
static inline int live_next_pending(int view) { return hud.live_next[view]; }
static inline int live_next_take(int view)
{
	if (!hud.live_next[view])
		return 0;
	hud.live_next[view] = 0;
	return 1;
}
#else
} hud = {.inset = -1, .marker_sprite = -1};

#define live_next_pending(view) 0
#define live_next_take(view) 0
#endif

/* the teammates' markers' sprite not asked for again yet (hud.markers_retry
views after it was left out or given back) */
static int markers_waiting(void)
{
	return hud.markers_refused_at &&
		(unsigned short)(hud.views + 1 - hud.markers_refused_at) < (hud.markers_retry ? hud.markers_retry : HUD_RETRY_VIEWS);
}

/* the teammates' markers' sprite asked for: its number kept where it loaded,
the time noted where it did not */
static void markers_asked(int number, unsigned long bytes)
{
	if (hud.sprites[number])
	{
		hud.marker_sprite = number;
		/* (what the sprite holds: the bytes asked for less the 1 KB load
		margin of hud_sprite, which the sprite does not keep) */
		hud.marker_bytes = bytes > 1024 ? bytes - 1024 : bytes;
		hud.markers_refused_at = 0;
		hud.markers_retry = 0;
	}
	else
	{
		hud.markers_refused_at = (unsigned short)(hud.views + 1);
		hud.markers_retry = 0;
	}
}

/* the views after the teammates' markers' sprite was given back before it is
asked for again (about 15 seconds with four views at 17 frames a second): a
heap that wanted its room once is not asked to give it again every few
frames */
#define MARKERS_GIVEN_BACK_VIEWS 1024

/* (short of room for a recording, a HUD image, a model or its texture, a
critical sprite: wherever the projectiles' module is given back for room,
next) the teammates' markers' sprite given back, before any model or HUD
sprite, where its bytes could hold what is wanted -- want, the piece or the
shortfall wanted; 0 where that is not known: a recording's 18 KB pieces or
a large model cannot come from it, and it stays. Its quads are drawn as the
frame goes, never recorded, so once the RSP and the RDP are done with the
frames in flight nothing reads it. The projectiles' module and their
models, which take only room that is spare, get nothing given back. 1 if it
was given back. Not while a view's HUD is recorded, nor while the markers
draw */
int n64_hud_give_back_markers(unsigned long want)
{
	int number = hud.marker_sprite;

	if (number < 0 || number >= MAXIMUM_SPRITES || !hud.sprites[number] || hud.recording >= 0 || hud.markers ||
		want > hud.marker_bytes)
		return 0;
	rspq_wait();
	sprite_free(hud.sprites[number]);
	hud.sprites[number] = NULL;
	hud.sprite_wide[number] = 0;
#if HUD_PACKING
	hud.held[number] = 0;
#endif
	hud.tmem_pixels = NULL;
	hud.marker_sprite = -1;
	hud.markers_refused_at = (unsigned short)(hud.views + 1);
	hud.markers_retry = MARKERS_GIVEN_BACK_VIEWS;
	return 1;
}

/* the HUD's push-out requests let go: every view's (the views laid out
again: a view's request is for its own room), and with sprites set every
image's tries and give-up too (the map's end: the next map's image of that
number is another). Both HUD loaders' release_sprites and
n64_hud_set_view_count */
static void push_out_reset(int sprites)
{
	for (int i = 0; i < MAXIMUM_VIEWS; i++)
	{
		hud.push_need[i] = 0;
		hud.push_image[i] = 0;
		hud.push_pieces[i] = 0;
		hud.push_sprite[i] = 0;
	}
	if (sprites)
	{
		memset(hud.push_gave_up, 0, sizeof(hud.push_gave_up));
		memset(hud.push_tries, 0, sizeof(hud.push_tries));
	}
}

/* A quad's texture upload was rdpq_tex_upload_sub's work on the CPU every
time the HUD was recorded: the texture loader's plans and a dozen commands.
Each sprite rectangle uploaded is kept as a recording of its own (made once
the HUD's recording is done: blocks don't nest while recording) and called
from then on -- the same commands. They stay until the map ends
(n64_hud_release), with the HUD recordings that call them. */
static struct upload_block
{
	surface_t surface;
	int s0, t0, s1, t1;
	rspq_block_t *block; /* NULL until recorded */
} uploads[UPLOAD_BLOCKS];
static int upload_count;

#if HUD_PACKING
static struct meter_entry
{
	int sprite;
	int s0, t0, width, height, step;
	unsigned long minimum_color, maximum_color, flash_color, background_color, tint_color;
	surface_t surface;
	uint8_t *place; /* in the meter block (uncached) */
	unsigned long bytes; /* the place's */
	unsigned long last_used;
	unsigned long drawn; /* hud_frame when last drawn */
} meters[MAXIMUM_METER_PLACES];
static unsigned long meter_clock;
/* the HUD's frames (n64_hud_set_view_count, each frame); the meter block
(uncached), its places' layout (meter_layout's number, -1 none yet), how
many places, and the bytes they take from its start */
static unsigned long hud_frame;
static uint8_t *meter_block;
static int meter_layout_in_use = -1, meter_places;
static unsigned long meter_bytes;
/* a meter texture too large for the places by size: the 8 KB places for the
rest of the map */
static int meter_too_large;
/* The arena: the meter block past the meter places with one, two or three
players on a map whose large HUD images are packed (the PC maps) and the
half-size sprites, where the HUD's critical sprites load (arena_load) --
memory no game allocation takes, and none of the heap. With one player
the places leave 55296 bytes, with two 49152, with three 24576 (a fourth
player's places); the most the critical sprites need at once on the PC
maps is 51074 bytes with one player (the sniper rifle zoomed: its reticle
is 12 sprites), at most 40754 with two and 49674 with three (the players'
own unit HUDs and weapons, shared sprites once): with three the arena
holds what fits, the rest is drawn from the heap. Its
start and end (cached addresses), and the top of what is loaded */
static uint8_t *arena_start, *arena_end, *arena_top;
/* The places by size: the most meter textures one player's HUD draws at
once, over every weapon and every vehicle seat with every weapon it may
hold on the PC and Xbox maps, from their tags as hud_unit.c and
hud_weapon.c draw them -- the unit's shield (three layers with the
overshield), health and flashlight meters, a Warthog driver's two other
seats' health, the weapon's meters: 8 with one player, 9 a player in
split screen. With one player one of them may be larger than 4352 bytes
(rows of whole 8 bytes: the assault rifle's bullet row is 114x27, 6264
bytes; the sniper rifle's 107x22), the others are at most 4352 -- two
places of 6272 (a bullet row's new texture at each shot beside the one
still drawn) and 7 of 4352, a small texture taking a large place where
it is free; in split
screen each is at most 4096 bytes, at most 3 of a player's are over
2048, and at most 8 are not. With the full-width sprites (twice as wide),
the 12 places of 8 KB. 0: those; 1-4: the player count's */
static int meter_layout(void)
{
	int arena = hud.packed_count > 0 && hud.view_count <= 3;

	if (!hud.packed_count || hud.wide || meter_too_large || hud.view_count < 1 || hud.view_count > 4)
		return 0;
	return hud.view_count + (arena ? 8 : 0);
}

static void place_meters(int layout)
{
	static const struct { unsigned short bytes, count[5]; } kinds[] =
	{
		{8192, {12, 0, 0, 0, 0}},
		{6272, {0, 2, 0, 0, 0}},
		{4352, {0, 7, 0, 0, 0}},
		{4096, {0, 0, 6, 9, 12}},
		{2048, {0, 0, 12, 18, 24}},
	};
	uint8_t *at = meter_block;
	int places = layout & 7;

	meter_places = 0;
	for (unsigned k = 0; k < sizeof(kinds) / sizeof(kinds[0]); k++)
	{
		for (int i = 0; i < kinds[k].count[places] && meter_places < MAXIMUM_METER_PLACES; i++)
		{
			memset(&meters[meter_places], 0, sizeof(meters[0]));
			meters[meter_places].sprite = -1;
			meters[meter_places].place = at;
			meters[meter_places].bytes = kinds[k].bytes;
			at += kinds[k].bytes;
			meter_places++;
		}
	}
	meter_bytes = at - meter_block;
	meter_layout_in_use = layout;
	arena_start = arena_top = CachedAddr(meter_block + meter_bytes);
	arena_end = layout & 8 ? CachedAddr(meter_block + METER_BLOCK) : arena_start;
}
#else
static struct meter_entry
{
	int sprite;
	int s0, t0, width, height, step;
	unsigned long minimum_color, maximum_color, flash_color, background_color, tint_color;
	surface_t slot, surface;
	unsigned long last_used;
} meters[METER_CACHE];
static unsigned long meter_clock;
#endif

/* a soft round dot (Halo's blip bitmap is one), intensity 8 bits */
static void make_blip(void)
{
	hud.blip = surface_alloc(FMT_I8, BLIP_SIZE, BLIP_SIZE);
	for (int y = 0; y < BLIP_SIZE; y++)
	{
		uint8_t *row = (uint8_t *)hud.blip.buffer + y * hud.blip.stride;

		for (int x = 0; x < BLIP_SIZE; x++)
		{
			float dx = (x + 0.5f) / (BLIP_SIZE / 2) - 1.f, dy = (y + 0.5f) / (BLIP_SIZE / 2) - 1.f;
			float d = 1.f - sqrtf(dx * dx + dy * dy);

			row[x] = d <= 0.f ? 0 : d >= 0.5f ? 255 : (uint8_t)(d * 510.f);
		}
	}
	data_cache_hit_writeback(hud.blip.buffer, hud.blip.stride * BLIP_SIZE);
}

/* the HUD's own font (Halo's small one, for its text) */
static struct n64_font *hud_font;
static int hud_font_loaded;

/* The HUD's text: Halo's own HUD font as pixels of the HUD's display
(tools/n64/ui.py export_hud_faces: large and small, 320 and 640 across, 640
at 480 lines, WIDESCREEN), the one the game draws with now.
text_face_is: which, a bit each; -1 none asked for */
static struct n64_font *text_face;
static int text_face_is = -1;
/* the heap's bytes that it took */
static unsigned long text_face_bytes;
/* the heap a face takes at most (its atlas and its glyphs' places; one for
480 lines, one for 240): only into room that leaves N64_HUD_SPARE_MARGIN free.
Without it, or without the face's file, Halo's text keeps hud_font */
#define TEXT_FACE_ROOM(full) ((full) ? 10 * 1024 : 7 * 1024)

/* the face, the scope's module (n64_hud_zoom_stub.c), LIVE SCORE's
(n64_live_score_stub.c), split screen's second sprites (split_load) and one
player's fine reticle (fine_load) are spare: given back where the heap is short
(n64_hud_give_back_spare), and asked for again, as a face that found no room,
after so many views (about 34 seconds with one view at 30 frames a second),
doubled with each give-back in a map. The fine reticle has a hold of its own:
where it alone went, the others are not held back */
#define SPARE_GIVEN_BACK_VIEWS 1024
unsigned short n64_hud_spare_hold;
static unsigned short fine_hold;
/* spare_asked: asked back while a view's HUD was recorded, which may draw
with them: given at the next view's start */
static unsigned char spare_gives, spare_asked;

static __attribute__((cold)) void free_text_face(void)
{
	n64_hud_forget_recordings();
	rspq_wait();
	n64_font_free(text_face);
	text_face = NULL;
	hud.tmem_pixels = NULL;
}

/* the fine reticle's sprite, the RSP and the RDP done with it (or it was never
drawn) */
static __attribute__((cold)) void fine_free(void)
{
	if (hud.fine)
		sprite_free(hud.fine);
	hud.fine = NULL;
	hud.fine_bytes = 0;
	hud.fine_wanted = hud.fine_drawn = 0;
	hud.fine_refused_at = 0;
}

/* split screen's second sprites and one player's fine reticle, the RSP and the
RDP done with the recordings and the uploads made from them first: 1 if one
was in. The first sprites are drawn until they are in again */
static __attribute__((cold)) int free_second_sprites(void)
{
	if (!hud.split_loaded && !hud.fine)
		return 0;
	n64_hud_forget_recordings();
	for (int k = 0; k < upload_count; k++)
	{
		if (uploads[k].block)
			rdpq_call_deferred((void (*)(void *))rspq_block_free, uploads[k].block);
	}
	upload_count = 0;
	hud.tmem_pixels = NULL;
	rspq_wait();
	fine_free();
	for (int i = 0; hud.split_loaded && i < MAXIMUM_SPRITES; i++)
	{
		int split = hud.split_of[i];

		if (!split || !hud.sprites[split])
			continue;
		sprite_free(hud.sprites[split]);
		hud.sprites[split] = NULL;
		hud.sprite_wide[split] = 0;
#if HUD_PACKING
		hud.held[split] = 0;
#endif
	}
	hud.split_loaded = 0;
	return 1;
}

/* the HUD's own of what n64_hud_give_back_spare gives back */
static __attribute__((cold)) int give_back_own_spare(void)
{
	int split = hud.split_loaded != 0, reticle = hud.fine != NULL;
	int given = n64_hud_zoom_give_back() | n64_live_score_give_back() | split;

	free_second_sprites();
	if (reticle)
		fine_hold = SPARE_GIVEN_BACK_VIEWS;
	if (text_face)
	{
		free_text_face();
		given = 1;
	}
	if (given)
	{
		text_face_is = -1;
		n64_hud_spare_hold = SPARE_GIVEN_BACK_VIEWS << spare_gives;
		if (spare_gives < 4)
			spare_gives++;
	}
	return given | reticle;
}

/* the heap short, for a model, its texture, a HUD image, a recording, a
module, an effect: the text's face, the scope, the live score, split screen's
second sprites and the fine reticle given back before anything is dropped or
refused, with the projectiles' module (n64_projectiles_give_back) or, for what
that module does not give way to, alone. The text is hud_font's until the hold
is over, and a zoom that goes on has no picture. 1 if one was in. While a
view's HUD is recorded, not until the next view's (spare_asked). The displays on
the weapons with them at once, not with the next view's: they have a hold of
their own (n64_weapon_details_stub.c) */
__attribute__((cold)) int n64_hud_give_back_spare(void)
{
	int displays = n64_weapon_details_give_back();

	if (hud.recording >= 0)
	{
		spare_asked = 1;
		return displays;
	}
	return give_back_own_spare() | displays;
}

/* the heap's bytes that they hold: free to what ranks above them */
__attribute__((cold)) unsigned long n64_hud_spare_bytes(void)
{
	return (text_face ? text_face_bytes : 0) + n64_hud_zoom_bytes() + n64_live_score_bytes() + hud.split_loaded +
		hud.fine_bytes + n64_weapon_details_bytes();
}

/* the live score alone, the last of them: before a display on a weapon goes,
or stays out, for want of its room (n64_render.c, n64_weapon_details_stub.c).
1 if it was in */
__attribute__((cold)) int n64_hud_give_back_score(void)
{
	return hud.recording < 0 && n64_live_score_give_way(0);
}

/* room for the face or a second sprite, N64_HUD_SPARE_MARGIN free besides it:
the live score goes for them */
static __attribute__((cold)) int spare_room(unsigned long bytes)
{
	do
	{
		if (n64_heap_has(bytes) && n64_heap_free() >= bytes + N64_HUD_SPARE_MARGIN)
			return 1;
	} while (n64_live_score_give_way(bytes));
	return 0;
}

/* memalign, and a module's load into spare room (n64_module.c), once more
after they are given back */
__attribute__((cold)) void *n64_hud_spare_memalign(unsigned long align, unsigned long size)
{
	void *block = memalign(align, size);

	return block || !n64_hud_give_back_spare() ? block : memalign(align, size);
}

__attribute__((cold)) void *n64_hud_spare_module(const char *path, const char *name, unsigned long margin, void **address)
{
	void *module = n64_module_load_spare(path, name, margin, address);

	return module || !n64_hud_give_back_spare() ? module : n64_module_load_spare(path, name, margin, address);
}

/* before a view's HUD, no recording open: the face for Halo's large (0) or
small (1) HUD font in memory, or none (-1: the map's end; a display neither
320 nor 640 across, which hud_font fits as it is). At 480 lines (ULTRA
DETAIL's 640x480 interlaced) the letters are Halo's own, pixel for pixel,
with the edge. A face that no longer fits the display is given back first,
the RSP and the RDP done with the recordings that draw it */
__attribute__((cold)) void n64_hud_set_text_face(int small)
{
	int width, height, face, full;
	char name[24];

	/* (cleared after it: before the first map's first recording hud.recording is
	0, not none. The displays on the weapons went when it was asked, or go with
	their next draw: the others in now came after it) */
	if (spare_asked)
		give_back_own_spare();
	spare_asked = 0;
	if (n64_hud_spare_hold)
		n64_hud_spare_hold--;
	if (fine_hold)
		fine_hold--;
	n64_render_hud_size(&width, &height);
	full = height >= 480;
	face = small < 0 || (width != 640 && (width != 320 || full)) ? -1 :
		small | (width == 640) << 1 | hud.squeezed << 2 | full << 3;
	if (face == text_face_is)
		return;
	if (text_face)
		free_text_face();
	text_face_is = -1;
	if (face < 0 || n64_hud_spare_hold)
		return;
	if (!spare_room(TEXT_FACE_ROOM(full)))
	{
		n64_hud_spare_hold = SPARE_GIVEN_BACK_VIEWS;
		return;
	}
	/* (a face that the cartridge does not have is not looked for again) */
	text_face_is = face;
	snprintf(name, sizeof(name), "hud-%s-%d%s", small ? "small" : "large", full ? height : width,
		hud.squeezed ? "-ws" : "");
	text_face_bytes = n64_heap_free();
	text_face = n64_font_load(name);
	text_face_bytes -= n64_heap_free();
}

/* the map's end, and before a choice that counts the heap (a display, a level
of the campaign): all given back, and the next view asks for them at once */
void n64_hud_release_spare(void)
{
	spare_asked = 0;
	n64_weapon_details_release();
	n64_hud_set_text_face(-1);
	n64_hud_zoom_release();
	n64_live_score_release();
	free_second_sprites();
	n64_hud_spare_hold = fine_hold = 0;
	spare_gives = 0;
}

/* Halo's text's face, NULL where the text is hud_font's */
const struct n64_font *n64_hud_text_face(void)
{
	return text_face;
}

/* 1 while Halo's message lines draw (hud_messaging.c): letters see-through */
int n64_hud_text_see_through;

/* text in it, its line's top at y */
void n64_hud_face_text(int x, int y, unsigned long color, const char *text)
{
	n64_hud_recording_limit();
	hud.mode = _mode_none;
	n64_text_draw_on(text_face, (float)x, y + n64_font_ascent(text_face), color,
		n64_hud_text_see_through ? N64_GLASS : N64_NO_GROUND, text, 1.f,
		&hud.tmem_pixels);
}

/* the rows of a button's disc in one colour, in the mode of n64_hud_fill,
wider at both ends by `more`: reach[j], how far row j reaches to the right of
the middle; to the left: the row as far from the other end */
__attribute__((cold, noinline)) static void button_rows(const signed char *reach, int height, int x, int y, int body,
	int more)
{
	for (int j = 0; j < height; j++)
		rdpq_fill_rectangle(x - reach[height - 1 - j] - more, y + j, x + reach[j] + body + more, y + j + 1);
}

/* a button in the HUD's text (n64_player_button's), on the line
whose top is at y, its left at x: Halo's leaning disc -- 10 wide and 13 high
at 320x240, an eighth of its height over to the right at its foot; 11 high
beside the small font -- with the text's dark edge, in the colour the button
has on the player's controller, as the menus have it, its letter white on a
dark colour and dark on a light one. START is a capsule. Drawn as rows, all
of a colour together: nothing of it in memory. Its width; without draw only
that */
__attribute__((cold)) int n64_hud_text_button(int x, int y, int button, int gamecube, int small, int draw)
{
	/* (A, B, START, the N64's Z L R, its C buttons; a GameCube controller's
	Z, its others; the first byte: a white letter) */
	static const unsigned long colors[2][5] = {{0x013C6CE0, 0x28B450, 0x01D03838, 0xA0A0A0, 0xF0C020},
		{0x28B450, 0x01E03C3C, 0xB4B4BC, 0xB49CFF, 0xA0A0A0}};
	static const char order[] = "ABSZLR";
	const char *place = strchr(order, button);
	const unsigned long edge = 0x001430;
	const struct n64_font *font;
	/* (240 or 480 lines, and pixels across for one down) */
	float lines = n64_render_layout_scale_y() * 2.f, squeeze, across;
	int kind = !place ? 4 : place - order < 4 ? place - order : 3 + gamecube;
	int height, top, reach = 0, body = 0, left, right, j, box[4];
	signed char row[32];
	char label[8] = {(char)button, 0};
	unsigned long fill = colors[gamecube][kind], ink = fill >> 24 ? 0xFFFFFFFFu : 0xFF000000u | edge;
	const void *held;

	if (!text_face && !hud_font_loaded)
		n64_hud_text(0, 0, 0, "");
	font = text_face ? text_face : hud_font;
	if (!font)
		return 0;
	squeeze = n64_render_hud_squeeze();
	across = n64_render_layout_scale_x() / n64_render_layout_scale_y() * squeeze;
	if (text_face)
		squeeze = 1.f;
	fill &= 0xFFFFFF;
	if (button == 'S')
	{
		strcpy(label, "START");
		body = (int)(n64_text_width(font, label) * squeeze + 0.5f);
	}
	height = (int)((small ? 11 : 13) * lines + 0.5f);
	for (j = 0; j < height; j++)
	{
		float down = (2 * j + 1 - height) / (float)height;

		row[j] = (signed char)((int)((sqrtf(1.f - down * down) * (5.f / 13.f) + down * 0.125f) * height * across + 32.5f) -
			32);
		if (row[j] > reach)
			reach = row[j];
	}
	if (!draw)
		return 2 * reach + body;
	/* (here, not first in the fill: it may forget what TMEM holds) */
	n64_hud_recording_limit();
	held = hud.tmem_pixels;
	/* (the disc's middle. Halo hangs it a little under the middle of the
	capitals, here H without its edge) */
	x += reach;
	y += n64_font_ascent(font);
	top = y - (n64_font_cap_height(font) - (text_face != NULL) + height) / 2 + (int)(lines + 0.5f);
	left = x - row[height - 1];
	right = x + row[0] + body;
	/* (fills leave the letters in TMEM) */
	n64_hud_fill(left, top - 1, right, top, 0xFF000000u | edge);
	hud.tmem_pixels = held;
	button_rows(row, height, x, top, body, 1);
	rdpq_fill_rectangle(x - row[0], top + height, x + row[height - 1] + body, top + height + 1);
	/* (the row above it: soft, as over the letters) */
	rdpq_set_prim_color(color_from_packed32(fill << 8 | 0x49));
	rdpq_fill_rectangle(left, top - 1, right, top);
	rdpq_set_prim_color(color_from_packed32(fill << 8 | 0xFF));
	button_rows(row, height, x, top, body, 0);
	if (body)
		n64_text_draw_on(font, x, y, ink, fill, label, squeeze, &hud.tmem_pixels);
	else
	{
		n64_font_box(font, button, box);
		n64_text_draw_on(font, (int)(x + (1.f - box[2] * squeeze) * 0.5f) - box[0] * squeeze,
			top + (height - box[3]) / 2 - box[1], ink, fill, label, squeeze, &hud.tmem_pixels);
	}
	return 2 * reach + body;
}

#if HUD_PACKING
/* what the HUD keeps from its first map on -- the meters' texture slots
(96 KB), the blip, its font -- made at boot (n64_main.c), at the heap's
bottom: made with the first map, above its image, they split the heap a
later, bigger map needs in one piece (n64_anim.c) */
void n64_hud_reserve(void)
{
	if (!meter_block)
	{
		meter_block = malloc_uncached_aligned(64, METER_BLOCK);
		if (meter_block)
			place_meters(0);
	}
	if (!hud.blip.buffer)
		make_blip();
	if (!hud_font_loaded)
	{
		hud_font = n64_font_load("small");
		hud_font_loaded = 1;
	}
}

/* what the HUD made for its map -- the sprites, the recordings and their
uploads, the sprites' names -- given back (the slots, the blip and the font
stay): at the end of a game (n64_game_free_map), so that none of it is left
above the memory the next map's image wants in one piece, and before a new
map's. The RSP and the RDP done with them first, their recordings freed
before it returns */
static void drop_made(void);
static void check_layout(void);
static int is_critical(int number);

static void release_sprites(void)
{
	rspq_wait();
	for (int i = 0; i < MAXIMUM_SPRITES; i++)
	{
		if (hud.sprites[i])
			sprite_free(hud.sprites[i]);
		hud.sprites[i] = NULL;
		hud.missing[i] = 0;
		hud.refused_at[i] = 0;
		hud.sprite_wide[i] = 0;
		hud.asked[i] = 0;
		hud.held[i] = 0;
		hud.flags[i] = 0;
		hud.carried[i] = 0;
#ifdef HALO_N64_CUSTOM_MAPS
		hud.short_of[i] = 0;
		hud.short_at[i] = 0;
#endif
	}
	memset(hud.live_next, 0, sizeof(hud.live_next));
#ifdef HALO_N64_CUSTOM_MAPS
	hud.passed = 0;
#endif
	hud.recorded_pieces = 0;
	push_out_reset(1);
	hud.split_wanted = hud.split_loaded = 0;
	hud.split_refused_at = 0;
	fine_free();
	hud.marker_sprite = -1;
	hud.marker_bytes = 0;
	hud.markers_refused_at = 0;
	hud.markers_retry = 0;
	hud.markers_yield = 0;
	hud.swap_failed_at = 0;
	arena_top = arena_start;
	hud.arena_refill = 0;
	drop_made();
}

/* what the HUD made from its sprites -- the views' recordings, the
uploads, the meters' textures -- given back (made again as the HUD is
drawn); the RSP and the RDP done with them */
static void drop_made(void)
{
	for (int i = 0; i < MAXIMUM_VIEWS; i++)
	{
		if (hud.recordings[i])
			rdpq_call_deferred((void (*)(void *))rspq_block_free, hud.recordings[i]);
		hud.recordings[i] = NULL;
		hud.recorded_bytes[i] = 0;
	}
	for (int i = 0; i < upload_count; i++)
	{
		if (uploads[i].block)
			rdpq_call_deferred((void (*)(void *))rspq_block_free, uploads[i].block);
	}
	upload_count = 0;
	for (int i = 0; i < meter_places; i++)
	{
		meters[i].sprite = -1;
		meters[i].last_used = 0;
	}
	hud.tmem_pixels = NULL;
	/* (the deferred frees made) */
	rspq_wait();
}

/* drop_made in play -- a swap, an arena refill, a new meter layout: the
RDP's output parked first (n64_render_park_rdp_output), so that no
recording freed is still where the RSP writes (the map change's
release_sprites frees them as v0.6.6 did) */
static void drop_made_in_play(void)
{
	n64_render_park_rdp_output();
	drop_made();
}

/* the arena's sprites from at up forgotten (they own no memory of the
heap: sprite_load_buf), the top back to at; what was made from them given
back first (drop_made). Laid out as meter places again, the arena's
cache lines are written back and dropped (the places are written
uncached) */
static void forget_arena(uint8_t *at)
{
	for (int i = 0; i < MAXIMUM_SPRITES; i++)
	{
		if (!sprite_flag(i, SPRITE_IN_ARENA) || (uint8_t *)hud.sprites[i] < at)
			continue;
		hud.sprites[i] = NULL;
		hud.sprite_wide[i] = 0;
		hud.held[i] = 0;
		sprite_clear(i, SPRITE_IN_ARENA);
	}
	if (arena_end > arena_start)
		data_cache_hit_writeback_invalidate(at, arena_top - at);
	arena_top = at;
}

/* a critical sprite of the half-size set loaded into the arena, where it
fits: the asset's in-place buffer (asset_loadf_into: the compressed data
read in at its end and unpacked over it), then sprite_load_buf over the
same memory, which writes the data cache back for the RDP. 1 if loaded */
static int arena_load(int number)
{
	char path[64];
	int sz, size;
	FILE *file;

	if (arena_end <= arena_start || !hud.names || number >= hud.name_count || hud.wide)
		return 0;
	snprintf(path, sizeof(path), "rom:/hud/%.16s.sprite", hud.names + number * 16);
	file = fopen(path, "rb");
	if (!file)
		return 0;
	/* (sz in: the file's size, which the asset header is checked against) */
	{
		struct stat st;

		sz = fstat(fileno(file), &st) == 0 ? (int)st.st_size : -1;
	}
	size = (int)(arena_end - arena_top);
	if (sz <= 0 || !asset_loadf_into(file, &sz, arena_top, &size))
	{
		fclose(file);
		return 0;
	}
	fclose(file);
	/* (the sprite keeps its unpacked bytes, sz: the in-place margin past
	them is free again) */
	hud.sprites[number] = sprite_load_buf(arena_top, sz);
	hud.sprite_wide[number] = 0;
	sprite_set(number, SPRITE_IN_ARENA);
	size = (sz + 15) & ~15;
	set_held(number, (unsigned long)size);
	arena_top += size;
	return 1;
}

/* whether the arena holds a sprite no view's last pass asked for */
static int arena_stale(void)
{
	for (int i = 0; i < MAXIMUM_SPRITES; i++)
	{
		if (sprite_flag(i, SPRITE_IN_ARENA) && !is_critical(i))
			return 1;
	}
	return 0;
}

/* The arena refilled at the critical pass's end, where a critical sprite
found no room in it while it held sprites no view's last pass asked for
(a weapon's that was replaced): those from the lowest of them up are
forgotten -- with the critical sprites above it -- and every critical
sprite not loaded is loaded again, in number order. One that still does
not fit is drawn from the heap (hud_sprite). The RSP and the RDP are done
with what was made from them first (drop_made) */
static void arena_refill(void)
{
	uint8_t *lowest = arena_top;
	unsigned long start = TICKS_READ(), bytes = 0;
	int forgotten = 0, loaded = 0, cause = hud.arena_refill - 1;

	hud.arena_refill = 0;
	for (int i = 0; i < MAXIMUM_SPRITES; i++)
	{
		if (sprite_flag(i, SPRITE_IN_ARENA) && !is_critical(i) && (uint8_t *)hud.sprites[i] < lowest)
			lowest = (uint8_t *)hud.sprites[i];
	}
	if (lowest == arena_top)
		return;
	drop_made_in_play();
	for (int i = 0; i < MAXIMUM_SPRITES; i++)
		forgotten += sprite_flag(i, SPRITE_IN_ARENA) && (uint8_t *)hud.sprites[i] >= lowest;
	forget_arena(lowest);
	for (int i = 0; i < MAXIMUM_SPRITES; i++)
	{
		if (hud.sprites[i] || hud.missing[i] || !is_critical(i))
			continue;
		if (arena_load(i))
			loaded++, bytes += held_bytes(i);
	}
	debugf("n64: HUD arena refill (s%d found no room): %d sprites forgotten, %d loaded (%lu B), %lu us\n", cause,
		forgotten, loaded, bytes, (unsigned long)TICKS_TO_US(TICKS_READ() - start));
}


/* the meter places laid out again where the player count or the sprite set
changed them (meter_layout): what was made from the old ones given back
first, the RSP and the RDP done with it */
static void check_layout(void)
{
	int layout = meter_layout();

	if (!meter_block || layout == meter_layout_in_use)
		return;
	drop_made_in_play();
	forget_arena(arena_start);
	place_meters(layout);
}

/* the passes since a mark was made (hud.pass + 1 then: 1 to 65535; the
pass wraps at 65535, so that no mark is 0, "never") */
static unsigned pass_age(unsigned short mark)
{
	unsigned now = hud.pass + 1u;

	return now >= mark ? now - mark : now + 65535u - mark;
}

/* a sprite asked for in this critical pass or in one of the views' last
(a pass a view) */
static int is_critical(int number)
{
	return hud.asked[number] && pass_age(hud.asked[number]) <= (unsigned)(hud.view_count > 1 ? hud.view_count : 1);
}

/* a sprite of a weapon a player carries, marked in this critical pass or
one of the views' last */
static int is_carried(int number)
{
	return hud.carried[number] && pass_age(hud.carried[number]) <= (unsigned)(hud.view_count > 1 ? hud.view_count : 1);
}

/* whether the heap has a sprite's room: its bytes in one piece and, while
a recording is open, the recording's room, with the reserve besides. On the
PC Expansion cartridge an image of at most PUSH_OUT_LARGEST has the whole
heap's room, the given bytes too, and the recording's room is looked for
as the pieces n64_render_make_room begins it with, besides the image's
piece: its chunks are made one at a time. With the view model kept on the
big maps the free room is seldom one piece: on Infinity, in one program
layout, the HUD's small images found none for 2,400 frames. A larger image,
which the HUD's push-out does not serve either, decides on the room the
map had before the converter's savings (n64_heap_has_held,
n64_heap_free_held), on every cartridge; a small image on the other
cartridges keeps the one-piece test on the whole heap */
static unsigned long hud_free(unsigned long bytes)
{
#ifdef HALO_N64_PC_EXPANSION
	if (bytes <= PUSH_OUT_LARGEST)
		return n64_heap_free();
#else
	if (bytes <= HUD_LARGE_IMAGE)
		return n64_heap_free();
#endif
	return n64_heap_free_held();
}

static int hud_room_now(unsigned long bytes, unsigned long reserve)
{
	int pieces = hud.recording >= 0 ? RECORDING_ROOM_PIECES : 0;

#ifdef HALO_N64_PC_EXPANSION
	if (bytes <= PUSH_OUT_LARGEST)
		return n64_heap_has_pieces(bytes, pieces, RECORDING_ROOM_PIECE) && n64_heap_free() >= bytes + reserve;
#else
	if (bytes <= HUD_LARGE_IMAGE)
		return n64_heap_has(bytes + (unsigned long)pieces * RECORDING_ROOM_PIECE) && n64_heap_free() >= bytes + reserve;
#endif
	return n64_heap_has_held(bytes + (unsigned long)pieces * RECORDING_ROOM_PIECE) && n64_heap_free_held() >= bytes + reserve;
}

/* (where there is none, with the projectiles' module given back first,
n64_particles.c, then the teammates' markers' sprite,
n64_hud_give_back_markers: a call of hud_room_now after each; neither for
the markers' own sprite) */
static int hud_room(unsigned long bytes, unsigned long reserve)
{
	unsigned long want;

	if (hud_room_now(bytes, reserve))
		return 1;
	if (hud.markers)
		return 0;
	if (n64_projectiles_give_back() && hud_room_now(bytes, reserve))
		return 1;
	/* (no heap probe for the markers' sprite where it has not loaded on
	this map: TEAMMATE MARKERS OFF, a game without teams) */
	if (!hud.marker_bytes)
		return 0;
	/* (what the teammates' markers' sprite would have to give: the reserve's
	shortfall where the image itself has room, by hud_room_now's own measure,
	else the image) */
	want = hud_room_now(bytes, 0) ? bytes + reserve - hud_free(bytes) : bytes;
	return n64_hud_give_back_markers(want) && hud_room_now(bytes, reserve);
}

static sprite_t *hud_sprite(int number);

/* (a critical sprite refused while a view's HUD was recorded) what the
teammates' markers' sprite would have to give for it outside a recording:
the image's bytes where no piece holds it, else the shortfall of the heap's
free bytes under the image and the reserve; 0 where it has its room outside
a recording -- it was short of the recording's own pieces only */
static unsigned long markers_yield_want(unsigned long bytes, unsigned long reserve)
{
	unsigned long free_now;

	if (!(bytes > HUD_LARGE_IMAGE ? n64_heap_has_held(bytes) : n64_heap_has(bytes)))
		return bytes;
	free_now = hud_free(bytes);
	return free_now >= bytes + reserve ? 0 : bytes + reserve - free_now;
}

/* (swap_critical's need: the bytes wanted over the heap's room beyond
HUD_HEAP_RESERVE; all of them where a wanted sprite finds no piece large
enough, though the heap's total has room) */
static unsigned long swap_need(unsigned long wanted)
{
	unsigned long free_bytes = n64_heap_free();
	unsigned long room = free_bytes > HUD_HEAP_RESERVE ? free_bytes - HUD_HEAP_RESERVE : 0;
	unsigned long need = wanted > room ? wanted - room : 0;

	for (int i = 0; i < MAXIMUM_SPRITES && need < wanted; i++)
	{
		if (sprite_flag(i, SPRITE_WANTED) && !n64_heap_has(held_bytes(i)))
			need = wanted;
	}
	return need;
}

/* Critical sprites the heap has no room for (too few bytes over
HUD_HEAP_RESERVE, or no piece large enough), while the HUD holds sprites
of the heap that are not critical, take their memory: first those of
weapons no player carries any more (critical once, asked for in none of
the views' last passes, carried by none), then decoration, then the rest
of the HUD (the owner's tiers), each tier in sprite number order, until
they give the bytes wanted; never a
sprite of a weapon a player carries, held or not. Those are given back and the new ones loaded in
their place with no reserve -- the HUD then holds no more than it did,
or no more than the heap has over HUD_HEAP_RESERVE. In a swap a sprite
is loaded by swap_load, with no 1 KB margin, and no retry window holds
it back (hud_sprite). If any new one does not load, the new ones are given
back and the old ones loaded again, the largest first, and no swap is
tried again for HUD_RETRY_VIEWS views. An old one loads again only where
its piece and about 40 bytes beside it are free (memalign(16) asks malloc
for the sprite + 32 bytes): where small allocations took the slack beside
it, it stays out until it is asked for again (it is not critical). The RSP and the RDP are done
with what was made from them first (drop_made_in_play) */
static void swap_critical(void)
{
	unsigned char old[MAXIMUM_SPRITES];
	unsigned long freed = 0, wanted = 0, need;
	int count = 0, loaded = 0, reloaded = 0, failed = 0, markers_given = 0, retry_held;

	/* (the projectiles' module given back first, n64_particles.c, then the
	teammates' markers' sprite where its bytes cover the need,
	n64_hud_give_back_markers) */
	n64_projectiles_give_back();
	for (int i = 0; i < MAXIMUM_SPRITES; i++)
	{
		old[i] = 0;
		wanted += sprite_flag(i, SPRITE_WANTED) ? held_bytes(i) : 0;
	}
	/* (no give-back while a failed swap's retry window holds: the swap does
	not run then; where the markers' sprite covers the need, the wanted
	sprites load with no other sprite given back) */
	retry_held = hud.swap_failed_at && (unsigned short)(hud.views + 1 - hud.swap_failed_at) < HUD_RETRY_VIEWS;
	need = swap_need(wanted);
	if (need && !retry_held && n64_hud_give_back_markers(need))
	{
		markers_given = 1;
		need = swap_need(wanted);
	}
	for (int tier = 0; tier < 3 && freed < need; tier++)
	{
		for (int i = 0; i < MAXIMUM_SPRITES && freed < need; i++)
		{
			if (!hud.sprites[i] || sprite_flag(i, SPRITE_IN_ARENA | SPRITE_WANTED) || is_critical(i) || is_carried(i) ||
				old[i] || (tier == 0 && !hud.asked[i]) ||
				(tier == 1 && (hud.asked[i] || !sprite_flag(i, SPRITE_DECORATION))))
				continue;
			old[i] = 1;
			freed += held_bytes(i);
			count++;
		}
	}
	/* (with no other sprite to give back, the wanted sprites are still
	tried where the markers' sprite was given back: a load that fails rolls
	back and holds the swap off, as any failed swap) */
	if (retry_held || (count ? freed < need : !markers_given))
		return;
	rspq_wait();
	drop_made_in_play();
	for (int i = 0; i < MAXIMUM_SPRITES; i++)
	{
		if (!old[i])
			continue;
		sprite_free(hud.sprites[i]);
		hud.sprites[i] = NULL;
		hud.sprite_wide[i] = 0;
	}
	hud.swapping = 1;
	for (int i = 0; i < MAXIMUM_SPRITES; i++)
	{
		if (!sprite_flag(i, SPRITE_WANTED))
			continue;
		hud.refused_at[i] = 0;
		/* (a new one that loads is no longer wanted: old[i] = 3 marks it,
		for the rollback) */
		if (hud_sprite(i))
		{
			loaded++;
			old[i] = 3;
		}
		else
			failed = 1;
	}
	if (failed)
	{
		for (int i = 0; i < MAXIMUM_SPRITES; i++)
		{
			if (old[i] != 3 || !hud.sprites[i])
				continue;
			sprite_free(hud.sprites[i]);
			hud.sprites[i] = NULL;
			hud.sprite_wide[i] = 0;
			hud.held[i] = 0;
			hud.refused_at[i] = (unsigned short)(hud.views + 1);
		}
		/* the old ones loaded again (each keeps its bytes in hud.held until
		then), the largest first, so that a smaller one does not take the
		piece a larger one left; one that finds no room is left out */
		for (int left = count; left > 0; left--)
		{
			int best = -1;

			for (int i = 0; i < MAXIMUM_SPRITES; i++)
			{
				if (old[i] == 1 && (best < 0 || hud.held[i] > hud.held[best]))
					best = i;
			}
			old[best] = 2;
			if (hud_sprite(best))
				reloaded++;
			else
				hud.held[best] = 0;
		}
		hud.swap_failed_at = (unsigned short)(hud.views + 1);
	}
	else
	{
		for (int i = 0; i < MAXIMUM_SPRITES; i++)
		{
			if (old[i] == 1)
				hud.held[i] = 0;
		}
	}
	hud.swapping = 0;
	if (failed)
		debugf("n64: HUD swap: %d sprites (%lu B) given back for %d (%lu B), %d loaded: %d of the %d old ones loaded again\n",
			count, freed, hud.wanted_count, wanted, loaded, reloaded, count);
	else
		debugf("n64: HUD swap: %d sprites (%lu B) given back for %d (%lu B), %d loaded\n", count, freed, hud.wanted_count,
			wanted, loaded);
}

/* whether this map's HUD is packed: the critical pass (n64_render_game.c),
and with it the reserve, the swap and the meter places by size, only there;
a map with no packed sprite -- the Xbox maps, on every cartridge, and the
Custom Edition maps the converter did not pack -- has v0.6.6's HUD, but for
live_next and the HUD_RETRY_VIEWS window (hud_sprite; it has no critical
pass) */
int n64_hud_packed(void)
{
	return hud.packed_count > 0;
}

#ifdef HALO_N64_CUSTOM_MAPS
/* HUD first (the HUD's tiers: the critical readouts before every model),
on a map whose HUD is packed -- where the critical pass loads the critical
sprites before the rest of the HUD: the free bytes the critical sprites
wanted and missing need -- each sprite asked for in the critical pass that
is not loaded and that a try left out (short_of): where the last try found
too few bytes free for it, until it loads; else (it was left out of a
recording, or found no piece its size) for CRITICAL_HOLD_VIEWS -- of those
that need at most limit. The local player's view models leave them free
(n64_render.c load_model) and give way for them (view_models_give_way) */
unsigned long n64_hud_view_model_room(unsigned long limit)
{
	unsigned long room = 0;

	for (int i = 0; i < MAXIMUM_SPRITES; i++)
	{
		unsigned long need = (unsigned long)hud.short_of[i] << 4;

		if (need && need <= limit && !hud.sprites[i] && !hud.missing[i] && is_critical(i) &&
			(sprite_flag(i, SPRITE_FREE_SHORT) || (unsigned short)(hud.views + 1 - hud.short_at[i]) < CRITICAL_HOLD_VIEWS))
			room += need;
	}
	return room;
}

/* whether no critical pass has run on this map yet: the first comes after
the first-person weapon's models are asked for, and the local player's
view models wait for it (n64_render.c load_model) */
int n64_hud_view_models_wait(void)
{
	return !hud.passed;
}

/* a view model gave way for the critical sprites wanted and missing: they
are asked for again in the views' next HUD, not HUD_RETRY_VIEWS later, and
keep the view models out for CRITICAL_HOLD_VIEWS from now at least -- a
recording that leaves one out does not answer for the view models */
void n64_hud_view_models_gave_way(void)
{
	for (int i = 0; i < MAXIMUM_SPRITES; i++)
	{
		if (hud.short_of[i] && !hud.sprites[i] && is_critical(i))
		{
			hud.refused_at[i] = 0;
			hud.short_at[i] = (unsigned short)(hud.views + 1);
		}
	}
}
#endif

/* (the critical pass, hud.c) the sprites asked for meanwhile are critical;
at its end, those it left out for want of room swapped in for a replaced
weapon's (swap_critical) */
void n64_hud_critical_pass(int on)
{
	hud.critical_pass = on;
#ifdef HALO_N64_CUSTOM_MAPS
	hud.passed |= on;
#endif
	if (on)
	{
		check_layout();
		if (++hud.pass == 65535)
			hud.pass = 0;
		return;
	}
	if (hud.arena_refill)
		arena_refill();
	if (hud.wanted_count)
		swap_critical();
	for (int i = 0; hud.wanted_count && i < MAXIMUM_SPRITES; i++)
	{
		if (sprite_flag(i, SPRITE_WANTED) && !hud.sprites[i])
			hud.held[i] = 0;
		sprite_clear(i, SPRITE_WANTED);
	}
	hud.wanted_count = 0;
}

void n64_hud_release(void)
{
	release_sprites();
	free(hud.names);
	hud.names = NULL;
	hud.name_count = 0;
	free(hud.wide_names);
	hud.wide_names = NULL;
	hud.wide_name_count = 0;
	hud.wide_bytes = 0;
	hud.wide = 0;
	n64_hud_release_spare();
	hud.packed_count = 0;
	memset(hud.has_packed, 0, sizeof(hud.has_packed));
	memset(hud.whole, 0, sizeof(hud.whole));
}
#else
/* The meters' slots are one block (meter_block, uncached), each slot a part
of it. Without the block (no room at boot) each slot is its own surface */
#define METER_SLOT_BYTES (METER_SLOT_WIDTH * METER_SLOT_HEIGHT * 2)
static uint8_t *meter_block;

static void meter_slots_from_block(void)
{
	for (int i = 0; i < METER_CACHE; i++)
	{
		memset(&meters[i], 0, sizeof(meters[i]));
		meters[i].sprite = -1;
		meters[i].slot = surface_make(meter_block + i * METER_SLOT_BYTES, FMT_RGBA16, METER_SLOT_WIDTH,
			METER_SLOT_HEIGHT, METER_SLOT_WIDTH * 2);
	}
}

/* what the HUD keeps from its first map on -- the meters' texture slots
(96 KB), the blip, its font -- made at boot (n64_main.c), at the heap's
bottom: made with the first map, above its image, they split the heap a
later, bigger map needs in one piece (n64_anim.c) */
void n64_hud_reserve(void)
{
	if (!meter_block)
	{
		/* (whole cache lines, none in the data cache: n64_main.c's
		malloc_uncached_aligned) */
		meter_block = malloc_uncached_aligned(64, METER_CACHE * METER_SLOT_BYTES);
		if (meter_block)
			meter_slots_from_block();
	}
	for (int i = 0; i < METER_CACHE; i++)
	{
		if (!meters[i].slot.buffer && !meter_block)
			meters[i].slot = surface_alloc(FMT_RGBA16, METER_SLOT_WIDTH, METER_SLOT_HEIGHT);
		meters[i].sprite = -1;
	}
	if (!hud.blip.buffer)
		make_blip();
	if (!hud_font_loaded)
	{
		hud_font = n64_font_load("small");
		hud_font_loaded = 1;
	}
}

/* what the HUD made for its map -- the sprites, the recordings and their
uploads, the sprites' names -- given back (the slots, the blip and the font
stay): at the end of a game (n64_game_free_map), so that none of it is left
above the memory the next map's image wants in one piece, and before a new
map's. The RSP and the RDP done with them first, their recordings freed
before it returns */
static void release_sprites(void)
{
	rspq_wait();
	for (int i = 0; i < MAXIMUM_SPRITES; i++)
	{
		if (hud.sprites[i])
			sprite_free(hud.sprites[i]);
		hud.sprites[i] = NULL;
		hud.missing[i] = 0;
		hud.sprite_wide[i] = 0;
	}
	hud.recorded_pieces = 0;
	push_out_reset(1);
	hud.split_wanted = hud.split_loaded = 0;
	hud.split_refused_at = 0;
	fine_free();
	hud.marker_sprite = -1;
	hud.marker_bytes = 0;
	hud.markers_refused_at = 0;
	hud.markers_retry = 0;
	hud.markers_yield = 0;
	for (int i = 0; i < MAXIMUM_VIEWS; i++)
	{
		if (hud.recordings[i])
			rdpq_call_deferred((void (*)(void *))rspq_block_free, hud.recordings[i]);
		hud.recordings[i] = NULL;
		hud.recorded_bytes[i] = 0;
	}
	for (int i = 0; i < upload_count; i++)
	{
		if (uploads[i].block)
			rdpq_call_deferred((void (*)(void *))rspq_block_free, uploads[i].block);
	}
	upload_count = 0;
	for (int i = 0; i < METER_CACHE; i++)
	{
		surface_t slot = meters[i].slot;

		memset(&meters[i], 0, sizeof(meters[i]));
		meters[i].sprite = -1;
		meters[i].slot = slot;
	}
	hud.tmem_pixels = NULL;
	/* (the deferred frees made) */
	rspq_wait();
}

void n64_hud_release(void)
{
	release_sprites();
	free(hud.names);
	hud.names = NULL;
	hud.name_count = 0;
	free(hud.wide_names);
	hud.wide_names = NULL;
	hud.wide_name_count = 0;
	hud.wide_bytes = 0;
	hud.wide = 0;
	n64_hud_release_spare();
}

/* (the meter places by size: the PC maps' cartridges only) */
static inline void check_layout(void)
{
}
#endif

/* a file of the map's set (hud.set): rom:/hud/<map><kind>, the WIDESCREEN
picture's <map>-ws<kind> */
static __attribute__((cold)) void set_path(char path[64], const char *kind)
{
	snprintf(path, 64, "rom:/hud/%s%s%s", hud.map_name, hud.set, kind);
}

/* a list of the map's sprite names, 16 characters a line, read into names;
the count. After a name: "*" its meters are blended by their shape, "+" it is
averaged, "-" or "=" it is the rounds' empty slots, "/<image>" it is split
screen's own sprite of that image (hud.split_of), "<" it is the one of split
screen's cards. A first line "#<number>" into number: the full-width set's
bytes, the half-size set's digit pitch (~0 without that line: every image is
averaged); before it the lines "#><x> <y> <pixels> <sprite>" of the half-size
set, the panels' parts (hud.places), and in both sets "#<" and ten numbers,
the cards' (hud.cards) */
static __attribute__((cold)) int read_list(const char *kind, char **names, unsigned long *number)
{
	char path[64], line[64];
	int count = 0, wide = names == &hud.wide_names;
	FILE *file;

	hud.card_count[wide] = 0;
	*names = NULL;
	*number = ~0ul;
	set_path(path, kind);
	file = fopen(path, "r");
	if (!file)
		return 0;
	*names = malloc(MAXIMUM_SPRITES * 16);
	while (*names && count < MAXIMUM_SPRITES && fgets(line, sizeof(line), file))
	{
		if (line[0] == '#' && line[1] == '>')
		{
			char *at = line + 2;

			if (hud.place_count < MAXIMUM_PLACES)
			{
				hud.places[hud.place_count].x = strtol(at, &at, 10);
				hud.places[hud.place_count].y = strtol(at, &at, 10);
				hud.places[hud.place_count].across = strtol(at, &at, 10);
				hud.places[hud.place_count++].sprite = strtol(at, &at, 10);
			}
		}
		else if (line[0] == '#' && line[1] == '<')
		{
			int n[10];
			char *at = line + 2;

			for (int i = 0; i < 10; i++)
				n[i] = strtol(at, &at, 10);
			if (hud.card_count[wide] < MAXIMUM_CARD_PARTS)
				hud.cards[wide][hud.card_count[wide]++] =
					(struct card_part){n[0], n[1], n[2], n[3], n[4], n[5], n[6], n[7], n[8], n[9]};
		}
		else if (line[0] == '#')
			*number = strtoul(line + 1, NULL, 10);
		else if (strlen(line) >= 16)
		{
			if (line[16] == '*')
				hud.blended[count / 32] |= 1ul << count % 32;
			else if (line[16] == '+')
				hud.averaged[count / 32] |= 1ul << count % 32;
			else if (line[16] == '-' || line[16] == '=')
				hud.slots[count / 32] |= 1ul << count % 32;
			else if (line[16] == '/')
			{
				/* (digits alone up to the line's end, the file's too, or no
				mark) */
				const char *at = line + 17;
				int image = 0;

				while (*at >= '0' && *at <= '9' && image < MAXIMUM_SPRITES)
					image = image * 10 + *at++ - '0';
				if (at > line + 17 && (*at == '\n' || (!*at && feof(file))) && image < MAXIMUM_SPRITES)
					hud.split_of[image] = (unsigned char)count;
			}
			if (line[16] == '=')
				hud.higher[count / 32] |= 1ul << count % 32;
			if (line[16] == '<')
				hud.card_sprite = count;
			memcpy(*names + 16 * count++, line, 16);
		}
	}
	fclose(file);
	/* (the names' own bytes kept, not the most a map may have; of a list
	without names nothing: the callers read another one in its place) */
	if (count)
	{
		char *kept = realloc(*names, count * 16);

		*names = kept ? kept : *names;
	}
	else
	{
		free(*names);
		*names = NULL;
	}
	return count;
}

/* rom:/hud/<map>-fine.list (tools/n64/hud_reticles.py fine_sprites), or NULL */
static __attribute__((cold)) FILE *open_fine(void)
{
	char path[64];

	snprintf(path, sizeof(path), "rom:/hud/%s-fine.list", hud.map_name);
	return fopen(path, "r");
}

/* its first lines, the map's reticles: "#<image> <s0> <t0> <s1> <t1> <whether
the full-width sheet has the fine drawing>" each */
static __attribute__((cold)) void read_fine(void)
{
	FILE *file = open_fine();
	char line[64];
	int n[6];

	hud.fine_count = 0;
	memset(hud.fine_images, 0, sizeof(hud.fine_images));
	if (!file)
		return;
	while (hud.fine_count < MAXIMUM_FINE && fgets(line, sizeof(line), file) && line[0] == '#')
	{
		char *at = line + 1;

		for (int i = 0; i < 6; i++)
			n[i] = strtol(at, &at, 10);
		if (n[0] < 0 || n[0] >= MAXIMUM_SPRITES)
			break;
		hud.fine_images[n[0] / 32] |= 1ul << n[0] % 32;
		hud.fine_places[hud.fine_count].image = n[0];
		hud.fine_places[hud.fine_count].s0 = n[1];
		hud.fine_places[hud.fine_count].t0 = n[2];
		hud.fine_places[hud.fine_count].s1 = n[3];
		hud.fine_places[hud.fine_count].t1 = n[4];
		hud.fine_places[hud.fine_count++].sheet = n[5];
	}
	fclose(file);
}

/* the map's half-size set, for the picture the game starts with */
static __attribute__((cold)) void read_set(const char *map_name)
{
	unsigned long pitch;

	snprintf(hud.map_name, sizeof(hud.map_name), "%s", map_name);
	hud.squeezed = n64_render_hud_squeeze() < 1.f;
	hud.set = hud.squeezed ? "-ws" : "";
	memset(hud.blended, 0, sizeof(hud.blended));
	memset(hud.averaged, 0, sizeof(hud.averaged));
	memset(hud.slots, 0, sizeof(hud.slots));
	memset(hud.higher, 0, sizeof(hud.higher));
	memset(hud.split_of, 0, sizeof(hud.split_of));
	hud.place_count = 0;
	hud.name_count = read_list(".list", &hud.names, &pitch);
	/* (a map converted before these sets, version 0.9.0's or older: one set,
	averaged, for every picture) */
	if (!hud.name_count && *hud.set)
	{
		hud.set = "";
		hud.name_count = read_list(".list", &hud.names, &pitch);
	}
	if (pitch == ~0ul)
	{
		memset(hud.averaged, 0xFF, sizeof(hud.averaged));
		pitch = 0;
	}
	hud.digit_pitch = (int)pitch;
	read_fine();
}

/* the units from one digit of Halo's numbers to the next, for its own
width: with the half-size set the hand-set digits' whole pixels -- 5 at 320
across, 4 in WIDESCREEN -- where Halo's 9 units are 4.5 and 3.4 (the digits
touched) */
int n64_hud_digit_pitch(int width)
{
	return hud.digit_pitch && !hud.wide ? hud.digit_pitch : width;
}

/* a panel's part -- a count or a type glyph, by its place in its HUD tag
(its anchor offset) -- with the half-size set: the pixels it moves right,
and in sprite the sprite drawn in its image's place, -1 its own */
__attribute__((noinline)) int n64_hud_place(int x, int y, int *sprite)
{
	*sprite = -1;
	for (int i = 0; !hud.wide && i < hud.place_count; i++)
	{
		if (hud.places[i].x == x && hud.places[i].y == y)
		{
			*sprite = hud.places[i].sprite;
			return hud.places[i].across;
		}
	}
	return 0;
}

/* (split screen) the part of the cards that image number is at a place in its
HUD tag, + 1, 0 none: the image is not drawn then, but that part
(n64_hud_card_draw). Both sets have the same parts in the same order */
int n64_hud_card(int number, int x, int y)
{
	for (int i = 0; hud.view_count > 1 && i < hud.card_count[0]; i++)
	{
		const struct card_part *part = &hud.cards[0][i];

		if (part->image == number && part->x == x && part->y == y)
			return i + 1;
	}
	return 0;
}

/* split screen's cards: the least width of a view's window (Halo's units) in
which the shield's stand clear of the grenades', 0 without the cards. The small
views of 3 and 4 players have 300 less twice HUD INSET on either side, 220 at
its largest, where the shield covered the grenades' count */
int n64_hud_cards_width(void)
{
	return hud.view_count > 1 && hud.card_count[0] ? 236 : 0;
}

/* the sprite that image number is drawn from: in split screen the cards',
for each image of theirs. (Halo's own images are then not asked for with the
critical sprites, also where the cards' has found no room: they are four times
its bytes) */
static int card_sprite(int number)
{
	for (int i = 0; hud.view_count > 1 && i < hud.card_count[0]; i++)
	{
		if (hud.cards[0][i].image == number)
			return hud.card_sprite;
	}
	return number;
}

#if HUD_PACKING
/* the packed sprites (hud.packed), a line "<image> <sprite> <s0> <t0> <s1>
<t1> [<whole>]" each, where the map has them */
static void read_packed(void)
{
	char line[64];
	FILE *file;

	set_path(line, ".subs");
	file = fopen(line, "r");

	while (file && hud.packed_count < MAXIMUM_PACKED_SPRITES && fgets(line, sizeof(line), file))
	{
		int numbers[7] = {0}, count = n64_read_numbers(line, numbers, 7);
		int image = numbers[0], sprite = numbers[1], s0 = numbers[2], t0 = numbers[3], s1 = numbers[4],
			t1 = numbers[5], whole = numbers[6];

		if (count < 6 ||
			image < 0 || image >= hud.name_count || sprite < 0 || sprite >= hud.name_count ||
			s1 <= s0 || t1 <= t0)
			continue;
		hud.packed[hud.packed_count].image = image;
		hud.packed[hud.packed_count].sprite = sprite;
		hud.packed[hud.packed_count].s0 = s0;
		hud.packed[hud.packed_count].t0 = t0;
		hud.packed[hud.packed_count].s1 = s1;
		hud.packed[hud.packed_count].t1 = t1;
		hud.packed_count++;
		hud.has_packed[image] = 1;
		if (whole)
			hud.whole[image] = (unsigned char)hud.packed_count;
	}
	if (file)
		fclose(file);
}

/* the packed sprite of image number holding its half-size texels s0..s1,
t0..t1, or -1 */
static int packed_sprite(int number, float s0, float t0, float s1, float t1)
{
	if (number < 0 || number >= MAXIMUM_SPRITES || !hud.has_packed[number])
		return -1;
	for (int i = 0; i < hud.packed_count; i++)
	{
		if (hud.packed[i].image == number &&
			s0 >= hud.packed[i].s0 - 0.01f && s1 <= hud.packed[i].s1 + 0.01f &&
			t0 >= hud.packed[i].t0 - 0.01f && t1 <= hud.packed[i].t1 + 0.01f)
			return i;
	}
	return -1;
}

/* (a map's sprite numbers: n64_hud_sprite_at's answers hold until the next
map) */
static unsigned map_generation;

unsigned n64_hud_map_generation(void)
{
	return map_generation;
}

void n64_hud_set_map(const char *map_name)
{
	n64_hud_release();
	map_generation++;
	meter_too_large = 0;
	if (!meter_block)
	{
		meter_block = malloc_uncached_aligned(64, METER_BLOCK);
		if (meter_block)
			place_meters(0);
	}
	if (!hud.blip.buffer)
		make_blip();
	/* the sprites' names, in number order (tools/n64/hud.py) */
	read_set(map_name);
	read_packed();
}
#else
void n64_hud_set_map(const char *map_name)
{
	n64_hud_release();
	for (int i = 0; i < METER_CACHE; i++)
	{
		/* (the block's slots are there) */
		if (!meters[i].slot.buffer && !meter_block)
			meters[i].slot = surface_alloc(FMT_RGBA16, METER_SLOT_WIDTH, METER_SLOT_HEIGHT);
	}
	if (!hud.blip.buffer)
		make_blip();
	/* the sprites' names, in number order (tools/n64/hud.py) */
	read_set(map_name);
}
#endif

/* The HUD's sprites for a display 640 across (on): the full-width set,
where the map has one and room is at least the memory all of it loads into
(the caller's room check, as the display's: the heap less the models'
room), else the half-size set as at 320 across. The sprites loaded so far,
and all made from them, are given back when the set changes */
void n64_hud_set_wide(int on, unsigned long room)
{
	if (on && !hud.wide_names && hud.name_count)
		hud.wide_name_count = read_list("-wide.list", &hud.wide_names, &hud.wide_bytes);
	on = on && hud.wide_name_count == hud.name_count && hud.card_count[1] == hud.card_count[0] &&
		hud.wide_bytes && hud.wide_bytes != ~0ul && room;
	if (!on && hud.wide_names)
	{
		free(hud.wide_names);
		hud.wide_names = NULL;
		hud.wide_name_count = 0;
		hud.wide_bytes = 0;
	}
	if (on == hud.wide)
		return;
	release_sprites();
	hud.wide = on;
	debugf("n64: HUD sprites %s (%lu KB past the models' room)\n", on ? "full width" : "half size", room / 1024);
}

/* the memory a sprite file loads into: a compressed asset's header
(libdragon's "DCA5": its flags, then the compressed size, the original size
and the in-place margin as LEB128 varints) gives it, else the file's size */
static unsigned long sprite_bytes(FILE *file)
{
	uint8_t header[16];
	unsigned long fields[3] = {0, 0, 0};

	if (fread(header, 1, sizeof(header), file) == sizeof(header) && !memcmp(header, "DCA", 3))
	{
		const uint8_t *p = header + 5;

		for (int f = 0; f < 3; f++)
		{
			for (int shift = 0; p < header + sizeof(header); shift += 7)
			{
				uint8_t b = *p++;

				fields[f] |= (unsigned long)(b & 0x7F) << shift;
				if (!(b & 0x80))
					break;
			}
		}
		return fields[1] + fields[2];
	}
	fseek(file, 0, SEEK_END);
	return (unsigned long)ftell(file);
}

#if HUD_PACKING
/* a sprite loaded in a swap (swap_critical), or in the critical pass where
only the 1 KB margin keeps it out (hud_sprite): its buffer allocated first,
of the size the asset says it needs (asset_loadf_into with no buffer),
then the file read into it, as the arena's (arena_load); the sprite owns
the buffer, as sprite_load's. memalign answers NULL where the heap has no
piece for it -- asset_load would stop the game -- so no margin is kept
for it; memalign(16) itself asks malloc for the sprite + 32 bytes. No
stdio buffer: the file is not read through it. NULL where there is no
room */
static sprite_t *swap_load(const char *path)
{
	FILE *file = fopen(path, "rb");
	struct stat st;
	int sz, size = 0;
	void *buf = NULL;
	sprite_t *sprite = NULL;

	if (!file)
		return NULL;
	sz = fstat(fileno(file), &st) == 0 ? (int)st.st_size : -1;
	if (sz > 0 && !asset_loadf_into(file, &sz, NULL, &size) && size > 0 && (buf = memalign(16, size)) &&
		lseek(fileno(file), 0, SEEK_SET) == 0 && asset_loadf_into(file, &sz, buf, &size))
	{
		sprite = sprite_load_buf(buf, sz);
		if ((void *)sprite != buf)
			free(buf);
		else
			sprite->flags |= SPRITE_FLAGS_OWNEDBUFFER;
	}
	else if (buf)
		free(buf);
	fclose(file);
	return sprite;
}

static sprite_t *hud_sprite(int number)
{
	char path[64];

	if (number < 0 || number >= MAXIMUM_SPRITES || hud.missing[number])
		return NULL;
	if (!hud.sprites[number] && hud.markers && markers_waiting())
		return NULL;
	/* (a sprite left out for want of room as the HUD was drawn live is
	asked for again only HUD_RETRY_VIEWS views later: each ask opens its
	files and walks the heap's totals; one left out while a recording was
	made, at its view's next drawing, live) */
	if (hud.critical_pass)
		hud.asked[number] = (unsigned short)(hud.pass + 1);
	if (!hud.sprites[number] && hud.refused_at[number] && !hud.swapping &&
		(unsigned short)(hud.views + 1 - hud.refused_at[number]) <
		(hud.critical_pass && !hud.patient ? HUD_RETRY_VIEWS_CRITICAL : HUD_RETRY_VIEWS))
		return NULL;
	/* (a critical sprite asked for in the critical pass, outside a
	recording: the arena's, where it fits; where sprites no longer critical
	hold its room, loaded at the pass's end (arena_refill); else the heap's) */
	if (!hud.sprites[number] && hud.critical_pass && hud.recording < 0 && arena_end > arena_start)
	{
		if (arena_load(number))
			return hud.sprites[number];
		if (arena_stale())
		{
			if (!hud.arena_refill)
				hud.arena_refill = number + 1;
			return NULL;
		}
	}
	if (!hud.sprites[number])
	{
		int found = 0, critical = is_critical(number);
		unsigned long asked = 0;
		int asked_pieces = hud.recording >= 0 ? RECORDING_ROOM_PIECES : 0;

		/* the full-width set's sprite where it is in use, else -- or
		without room for it -- the half-size set's */
		for (int wide = hud.wide; wide >= 0 && !hud.sprites[number]; wide--)
		{
			const char *names = wide ? hud.wide_names : hud.names;
			FILE *file;
			unsigned long bytes, reserve;
			int room, exact;

			if (!names || number >= (wide ? hud.wide_name_count : hud.name_count))
				continue;
			snprintf(path, sizeof(path), "rom:/hud/%.16s.sprite", names + number * 16);
			file = fopen(path, "rb");
			if (!file)
				continue;
			found = 1;
			/* (asset_load doesn't check its allocation: the sprite's room
			is looked for first, its quads left out until there is some --
			and the room a recording began with kept for it: its chunks are
			made as it goes; and HUD_HEAP_RESERVE left on the heap besides
			the sprite. In a swap the file is closed first -- its stdio buffer
			(1 KB, from sprite_bytes' read) can sit in the very piece a sprite
			given back left -- and the sprite is loaded by swap_load, whose
			own allocation is the check. So is a critical sprite asked for in
			the critical pass, outside a recording, that the heap's free bytes
			have room for over the reserve where no piece of its size + 1 KB
			is free: the 1 KB is for asset_load's unchecked allocation. The
			room is the map's before the converter's savings: the bytes its
			image left out, the heap's once the map's display is made, are not
			counted (n64_heap_has_held, n64_heap_free_held): the HUD is part of
			the display) */
			bytes = sprite_bytes(file) + 1024;
			if (hud.swapping)
			{
				fclose(file);
				file = NULL;
			}
			reserve = hud.markers ? HUD_HEAP_RESERVE_REST : !hud.packed_count ? 0 : critical ? HUD_HEAP_RESERVE :
				HUD_HEAP_RESERVE_REST;
			asked = bytes;
			room = hud.swapping ? hud.recording < 0 : hud_room(bytes, reserve);
			/* (not the teammates' markers' sprite while a critical sprite is
			wanted, for swap_critical: the readouts first) */
			if (room && hud.markers && hud.wanted_count)
				room = 0;
			exact = !room && !hud.swapping && critical && hud.critical_pass && hud.recording < 0 &&
				hud_free(bytes) >= bytes + reserve;
			if (file)
				fclose(file);
			if (exact)
				room = (hud.sprites[number] = swap_load(path)) != NULL;
			/* (a critical sprite left out in the critical pass, outside a
			recording: wanted, for swap_critical at the pass's end) */
			if (!room && critical && hud.critical_pass && hud.recording < 0 && !sprite_flag(number, SPRITE_WANTED) &&
				!hud.swapping)
			{
				sprite_set(number, SPRITE_WANTED);
				hud.wanted_count++;
				set_held(number, bytes);
			}
			if (!room)
				continue;
			if (!hud.sprites[number])
				hud.sprites[number] = hud.swapping ? swap_load(path) : sprite_load(path);
			hud.sprite_wide[number] = wide && hud.sprites[number];
			set_held(number, hud.sprites[number] ? bytes : 0);
			if (hud.sprites[number])
				hud.refused_at[number] = 0;
		}
		if (!found)
		{
			hud.missing[number] = 1;
			return NULL;
		}
		if (hud.sprites[number] && sprite_flag(number, SPRITE_WANTED))
		{
			sprite_clear(number, SPRITE_WANTED);
			hud.wanted_count--;
		}
		if (hud.markers)
			markers_asked(number, held_bytes(number));
		/* (a critical sprite refused in a recording: the markers' sprite given
		back at the next view's turn, where its bytes would cover what it is
		short of outside a recording -- not where only the recording's own
		pieces were short, which the markers' sprite cannot give; the rest of
		the HUD's sprites, the decoration among them, come after the markers
		here) */
		else if (!hud.sprites[number] && hud.recording >= 0 && is_critical(number) && asked && hud.marker_bytes)
		{
			unsigned long want = markers_yield_want(asked, HUD_HEAP_RESERVE);

			if (want && (!hud.markers_yield || want < hud.markers_yield))
				hud.markers_yield = want;
		}
		/* (none had room: the smallest set's room asked for before this
		view's next recording, n64_hud_begin -- of the images refused, the
		one that asks least, which the push-out may make room for where a
		larger one could not; only an image of at most PUSH_OUT_LARGEST) */
		if (!hud.sprites[number] && asked && asked <= PUSH_OUT_LARGEST && !hud.push_gave_up[number] && !hud.swapping &&
			!hud.markers && hud.view >= 0 && hud.view < MAXIMUM_VIEWS &&
			(!hud.push_need[hud.view] || asked + (unsigned long)asked_pieces * RECORDING_ROOM_PIECE < hud.push_need[hud.view]))
		{
			hud.push_need[hud.view] = asked + (unsigned long)asked_pieces * RECORDING_ROOM_PIECE;
			hud.push_image[hud.view] = asked;
			hud.push_pieces[hud.view] = asked_pieces;
			hud.push_sprite[hud.view] = number;
		}
		/* (left out of the view's recording: the view drawn live the next
		time, where the image needs no recording's room; left out of a live
		view: asked for again HUD_RETRY_VIEWS views later, in a packed map's
		critical pass HUD_RETRY_VIEWS_CRITICAL. On every map: with the room the
		map image's savings leave, a view's recording finds its room where
		v0.6.7 drew the view live, and an image beside that room seldom finds
		its own -- on the Custom Edition cartridge the image and the
		recording's room in one piece, on the PC Expansion cartridge the
		image's piece and the recording's pieces besides it (hud_room)) */
		if (!hud.sprites[number] && hud.recording >= 0 && hud.recording < MAXIMUM_VIEWS)
			hud.live_next[hud.recording] = 1;
		else if (!hud.sprites[number])
			hud.refused_at[number] = (unsigned short)(hud.views + 1);
#ifdef HALO_N64_CUSTOM_MAPS
		/* (the bytes it was left out for, and whether for too few bytes
		free -- a live try's answer: a recording's keeps the last -- the room
		the view models leave it, n64_hud_view_model_room) */
		if (hud.sprites[number] || !asked)
		{
			hud.short_of[number] = hud.short_at[number] = 0;
			sprite_clear(number, SPRITE_FREE_SHORT);
		}
		else if (!hud.swapping)
		{
			hud.short_of[number] = (unsigned short)((asked + 15) >> 4);
			if (!hud.short_at[number])
				hud.short_at[number] = (unsigned short)(hud.views + 1);
			if (hud.recording < 0)
			{
				sprite_clear(number, SPRITE_FREE_SHORT);
				if (hud_free(asked) < asked + (critical ? HUD_HEAP_RESERVE : HUD_HEAP_RESERVE_REST))
					sprite_set(number, SPRITE_FREE_SHORT);
			}
		}
#endif
		if (hud.sprites[number] && n64_debug_flag("debug_hud_sprites"))
			debugf("hud sprite %d: %dx%d format %d%s\n", number, hud.sprites[number]->width,
				hud.sprites[number]->height, (int)sprite_get_format(hud.sprites[number]),
				hud.sprite_wide[number] ? " (full width)" : "");
	}
	return hud.sprites[number];
}

#if HUD_PACKING
/* What a walk over the HUD's tags asked for. In each frame, for each view,
hud_weapon.c and hud_unit.c walk the tags of the player's HUD and of every
weapon that the player carries, to ask for the critical sprites and to mark the
others. On one map the same tags give the same sprites in the same order, so a
walk is made once, what it asked for is kept under its key, and from then on only
that is done. A key says all that a walk depends on: the HUD's tag and the
caller's own conditions (its part of the key), whether there are more views than
one (card_sprite), and whether the sprites are full-width (n64_hud_place). A new
map empties the lists. A walk that asks for more than MARKS_MOST is made every
time */
#define MARKS_LISTS 16
#define MARKS_MOST 15
#define MARK_CARRIED 0x100
#define MARK_DECORATION 0x200

static struct
{
	unsigned generation;
	/* the list being made (+1; 0 none), its key, and the list made next */
	int making, next;
	unsigned long key;
	unsigned long keys[MARKS_LISTS]; /* 0: none */
	struct { short count; short marks[MARKS_MOST]; } lists[MARKS_LISTS];
} marks;

static void mark_keep(int number, int kind)
{
	if (marks.making && number >= 0 && number < MAXIMUM_SPRITES)
	{
		if (marks.lists[marks.making - 1].count < MARKS_MOST)
			marks.lists[marks.making - 1].marks[marks.lists[marks.making - 1].count++] = (short)(number | kind);
		else
			marks.making = 0;
	}
}

/* a walk made again from its list: 1. Else 0: the caller makes the walk, and
calls n64_hud_marks_end after it. key: not 0, below 1 << 30 */
int n64_hud_marks_again(unsigned long key)
{
	int i, j;

	if (marks.generation != map_generation)
	{
		memset(marks.keys, 0, sizeof(marks.keys));
		marks.generation = map_generation;
	}
	key = key << 2 | (hud.view_count > 1) << 1 | (hud.wide != 0);
	for (i = 0; i < MARKS_LISTS; i++)
	{
		if (marks.keys[i] != key)
			continue;
		for (j = 0; j < marks.lists[i].count; j++)
		{
			int number = marks.lists[i].marks[j] & 0xFF;

			if (marks.lists[i].marks[j] & MARK_CARRIED)
				hud.carried[number] = (unsigned short)(hud.pass + 1);
			else if (marks.lists[i].marks[j] & MARK_DECORATION)
				sprite_set(number, SPRITE_DECORATION);
			else
				hud_sprite(number);
		}
		return 1;
	}
	marks.making = marks.next + 1;
	marks.key = key;
	marks.keys[marks.making - 1] = 0;
	marks.lists[marks.making - 1].count = 0;
	return 0;
}

void n64_hud_marks_end(void)
{
	if (marks.making)
	{
		marks.keys[marks.making - 1] = marks.key;
		marks.next = marks.making % MARKS_LISTS;
	}
	marks.making = 0;
}
#else
#define mark_keep(number, kind) ((void)0)
#endif

/* Acquire through the existing per-map shared cache. A successful
   preflight and subsequent draw reuse one sprite allocation and owner. */
int n64_hud_ensure_sprite(int number)
{
	number = card_sprite(number);
	/* (an image drawn whole from its packed box: that sprite) */
	if (number >= 0 && number < MAXIMUM_SPRITES && hud.whole[number])
		number = hud.packed[hud.whole[number] - 1].sprite;
	mark_keep(number, 0);
	return hud_sprite(number) != NULL;
}

/* the sprite a quad of image number at its half-size texel (s, t) draws
from -- the packed sprite holding the point, where there is one -- loaded
where there is room (the HUD's critical sprites, hud.c) */
int n64_hud_ensure_sprite_at(int number, float s, float t)
{
	int packed;

	number = card_sprite(number);
	packed = packed_sprite(number, s, t, s, t);
	if (packed < 0)
		return n64_hud_ensure_sprite(number);
	mark_keep(hud.packed[packed].sprite, 0);
	return hud_sprite(hud.packed[packed].sprite) != NULL;
}

/* the sprite n64_hud_ensure_sprite_at (or, without a point, n64_hud_ensure_sprite)
would load for image number, found once: the answer holds for the map
(n64_hud_map_generation) */
int n64_hud_sprite_at(int number, int at, float s, float t)
{
	int packed = at ? packed_sprite(number, s, t, s, t) : -1;

	if (packed >= 0)
		return hud.packed[packed].sprite;
	if (number >= 0 && number < MAXIMUM_SPRITES && hud.whole[number])
		return hud.packed[hud.whole[number] - 1].sprite;
	return number;
}

/* sprites (n64_hud_sprite_at's) asked for as n64_hud_ensure_sprite_at asks:
marked asked in the critical pass and loaded where there is room -- a
loaded one only marked, as hud_sprite does, without the call; one left out
asked for again only HUD_RETRY_VIEWS views later, not
HUD_RETRY_VIEWS_CRITICAL (each try opens its file and walks the heap) */
void n64_hud_ensure_sprites_patient(const short *sprites, int count)
{
	for (int i = 0; i < count; i++)
	{
		int number = sprites[i];

		if (number >= 0 && number < MAXIMUM_SPRITES && hud.sprites[number] && !hud.missing[number])
		{
			if (hud.critical_pass)
				hud.asked[number] = (unsigned short)(hud.pass + 1);
			continue;
		}
		hud.patient = 1;
		hud_sprite(number);
		hud.patient = 0;
	}
}

/* the sprite a quad of image number at (s, t) draws from marked a carried
weapon's (the critical pass: swap_critical never gives it back) */
void n64_hud_mark_carried_at(int number, float s, float t)
{
	int packed;

	number = card_sprite(number);
	packed = packed_sprite(number, s, t, s, t);
	if (packed >= 0)
		number = hud.packed[packed].sprite;
	else if (number >= 0 && number < MAXIMUM_SPRITES && hud.whole[number])
		number = hud.packed[hud.whole[number] - 1].sprite;
	mark_keep(number, MARK_CARRIED);
	if (number >= 0 && number < MAXIMUM_SPRITES)
		hud.carried[number] = (unsigned short)(hud.pass + 1);
}

/* the sprite a quad of image number at (s, t) draws from marked decoration
(the critical pass: swap_critical gives it back first) */
void n64_hud_mark_decoration_at(int number, float s, float t)
{
	int packed = packed_sprite(number, s, t, s, t);

	/* (a card's frame is on the sprite of its digits) */
	if (card_sprite(number) != number)
		return;
	if (packed >= 0)
		number = hud.packed[packed].sprite;
	else if (number >= 0 && number < MAXIMUM_SPRITES && hud.whole[number])
		number = hud.packed[hud.whole[number] - 1].sprite;
	mark_keep(number, MARK_DECORATION);
	if (number >= 0 && number < MAXIMUM_SPRITES)
		sprite_set(number, SPRITE_DECORATION);
}

/* a quad drawn upright, its texels along its edges (s across, t down) */
static int axis_aligned(const struct n64_hud_quad *q)
{
	return fabsf(q->y[0] - q->y[1]) < 0.5f && fabsf(q->y[2] - q->y[3]) < 0.5f &&
		fabsf(q->x[0] - q->x[3]) < 0.5f && fabsf(q->x[1] - q->x[2]) < 0.5f &&
		fabsf(q->s[0] - q->s[3]) < 0.01f && fabsf(q->s[1] - q->s[2]) < 0.01f &&
		fabsf(q->t[0] - q->t[1]) < 0.01f && fabsf(q->t[2] - q->t[3]) < 0.01f &&
		fabsf(q->s[1] - q->s[0]) > 0.01f && fabsf(q->t[3] - q->t[0]) > 0.01f;
}

/* an axis-aligned quad cut to the texels s0..s1, t0..t1 of its image, in
those texels' own (from s0, t0); 0 where none of it is inside */
static int cut_quad(const struct n64_hud_quad *in, struct n64_hud_quad *out, float s0, float t0, float s1, float t1)
{
	float sa = in->s[0], sb = in->s[1], ta = in->t[0], tb = in->t[3];
	float slo = max_f(min_f(sa, sb), s0), shi = min_f(max_f(sa, sb), s1);
	float tlo = max_f(min_f(ta, tb), t0), thi = min_f(max_f(ta, tb), t1);
	float na, nb, ma, mb;

	if (shi <= slo || thi <= tlo)
		return 0;
	na = sa < sb ? slo : shi;
	nb = sa < sb ? shi : slo;
	ma = ta < tb ? tlo : thi;
	mb = ta < tb ? thi : tlo;
	*out = *in;
	out->x[0] = out->x[3] = in->x[0] + (na - sa) / (sb - sa) * (in->x[1] - in->x[0]);
	out->x[1] = out->x[2] = in->x[0] + (nb - sa) / (sb - sa) * (in->x[1] - in->x[0]);
	out->y[0] = out->y[1] = in->y[0] + (ma - ta) / (tb - ta) * (in->y[3] - in->y[0]);
	out->y[2] = out->y[3] = in->y[0] + (mb - ta) / (tb - ta) * (in->y[3] - in->y[0]);
	out->s[0] = out->s[3] = na - s0;
	out->s[1] = out->s[2] = nb - s0;
	out->t[0] = out->t[1] = ma - t0;
	out->t[2] = out->t[3] = mb - t0;
	return 1;
}
#else
static sprite_t *hud_sprite(int number)
{
	char path[64];

	if (number < 0 || number >= MAXIMUM_SPRITES || hud.missing[number])
		return NULL;
	if (!hud.sprites[number] && hud.markers && markers_waiting())
		return NULL;
	if (!hud.sprites[number])
	{
		int found = 0;
		unsigned long need = 0, image = 0;
		unsigned long recording_room = hud.recording >= 0 ? RECORDING_ROOM_PIECE * RECORDING_ROOM_PIECES : 0;

		/* the full-width set's sprite where it is in use, else -- or
		without room for it -- the half-size set's */
		for (int wide = hud.wide; wide >= 0 && !hud.sprites[number]; wide--)
		{
			const char *names = wide ? hud.wide_names : hud.names;
			FILE *file;
			int room;

			if (!names || number >= (wide ? hud.wide_name_count : hud.name_count))
				continue;
			snprintf(path, sizeof(path), "rom:/hud/%.16s.sprite", names + number * 16);
			file = fopen(path, "rb");
			if (!file)
				continue;
			found = 1;
			/* (asset_load doesn't check its allocation: the sprite's room
			is looked for first, its quads left out until there is some --
			and the room a recording began with kept for it: its chunks are
			made as it goes. For an image larger than HUD_LARGE_IMAGE the
			room is the map's before the converter's savings: the bytes its
			image left out, the heap's once the map's display is made, are not
			counted (n64_heap_has_held)) */
			image = sprite_bytes(file) + 1024;
			need = image + recording_room;
			room = image > HUD_LARGE_IMAGE ? n64_heap_has_held(need) : n64_heap_has(need);
			/* (the teammates' markers' sprite where the heap keeps
			HUD_HEAP_RESERVE_REST free besides it, as the PC maps' cartridges
			keep it for every sprite that is not critical: the readouts asked
			for after it, in the next views or later, find their room) */
			if (room && hud.markers && n64_heap_free() < need + HUD_HEAP_RESERVE_REST)
				room = 0;
			/* (the projectiles' module given back first, n64_particles.c,
			then the teammates' markers' sprite, n64_hud_give_back_markers;
			neither for the markers' own sprite) */
			if (!room && !hud.markers && n64_projectiles_give_back())
				room = image > HUD_LARGE_IMAGE ? n64_heap_has_held(need) : n64_heap_has(need);
			if (!room && !hud.markers && n64_hud_give_back_markers(need))
				room = image > HUD_LARGE_IMAGE ? n64_heap_has_held(need) : n64_heap_has(need);
			fclose(file);
			if (!room)
				continue;
			hud.sprites[number] = sprite_load(path);
			hud.sprite_wide[number] = wide && hud.sprites[number];
		}
		if (!found)
		{
			hud.missing[number] = 1;
			return NULL;
		}
		/* (none had room: the smallest set's room asked for before this
		view's next recording, n64_hud_begin -- of the images refused, the
		one that asks least, which the push-out may make room for where a
		larger one could not; only an image of at most PUSH_OUT_LARGEST) */
		if (!hud.sprites[number] && need - recording_room <= PUSH_OUT_LARGEST && !hud.push_gave_up[number] &&
			!hud.markers && hud.view >= 0 && hud.view < MAXIMUM_VIEWS &&
			(!hud.push_need[hud.view] || need < hud.push_need[hud.view]))
		{
			hud.push_need[hud.view] = need;
			hud.push_image[hud.view] = image;
			hud.push_pieces[hud.view] = recording_room ? RECORDING_ROOM_PIECES : 0;
			hud.push_sprite[hud.view] = number;
		}
		/* (a sprite refused in a recording: the markers' sprite given back at
		the next view's turn where the image alone found no piece -- not
		where only the recording's own pieces were short, which the
		markers' sprite cannot give) */
		if (hud.markers)
			markers_asked(number, image);
		else if (!hud.sprites[number] && hud.recording >= 0 && image && hud.marker_bytes &&
			!(image > HUD_LARGE_IMAGE ? n64_heap_has_held(image) : n64_heap_has(image)) &&
			(!hud.markers_yield || image < hud.markers_yield))
			hud.markers_yield = image;
		if (hud.sprites[number] && n64_debug_flag("debug_hud_sprites"))
			debugf("hud sprite %d: %dx%d format %d%s\n", number, hud.sprites[number]->width,
				hud.sprites[number]->height, (int)sprite_get_format(hud.sprites[number]),
				hud.sprite_wide[number] ? " (full width)" : "");
	}
	return hud.sprites[number];
}

/* Acquire through the existing per-map shared cache. A successful
   preflight and subsequent draw reuse one sprite allocation and owner. */
int n64_hud_ensure_sprite(int number)
{
	return hud_sprite(card_sprite(number)) != NULL;
}
#endif

/* whether an image was drawn again for the display's pixels, not averaged */
int n64_hud_sprite_redrawn(int number)
{
	return number >= 0 && number < hud.name_count && !(hud.averaged[number / 32] >> number % 32 & 1);
}

void n64_render_hud_phase(void);
static void draw_under(void);

/* a module drew with its own RDP modes, colours and TMEM loads
(n64_hud_zoom.c): the render state this file keeps (set_state, the TMEM's
pixels) no longer holds -- anything drawn after it in the view sets it
again */
void n64_hud_state_lost(void)
{
	hud.mode = _mode_none;
	hud.tmem_pixels = NULL;
}

/* the recordings of the views from first on dropped, each recorded again the
next time its view is drawn */
static void forget_recordings(int first)
{
	n64_render_park_rdp_output();
	for (int i = first; i < MAXIMUM_VIEWS; i++)
	{
		if (hud.recordings[i])
			rdpq_call_deferred((void (*)(void *))rspq_block_free, hud.recordings[i]);
		hud.recordings[i] = NULL;
		hud.recorded_bytes[i] = 0;
	}
}

/* (the display changed size: high detail) */
void n64_hud_forget_recordings(void)
{
	forget_recordings(0);
}

/* the count of views changed: the views there are no more keep no recording */
static void view_count_changed(int count)
{
	push_out_reset(0);
	/* (one player's: of no use to more) */
	if (hud.fine && count > 1)
		free_second_sprites();
	if (count >= 0 && count < hud.view_count)
		forget_recordings(count);
}

#if HUD_PACKING
/* (each frame, render_frame) */
void n64_hud_set_view_count(int count)
{
	if (count != hud.view_count)
		view_count_changed(count);
	hud.view_count = count;
	hud_frame++;
}
#else
void n64_hud_set_view_count(int count)
{
	if (count != hud.view_count)
		view_count_changed(count);
	hud.view_count = count;
}
#endif

void n64_hud_set_inset(int pixels)
{
	hud.inset = pixels < 0 ? 0 : pixels;
}

int n64_hud_inset(void)
{
	if (hud.inset < 0)
	{
		char text[16];

		hud.inset = n64_debug_text("debug_hud_inset", text, sizeof(text)) ? atoi(text) : 0;
		if (hud.inset < 0)
			hud.inset = 0;
	}
	return hud.inset;
}

/* the heap the views' recordings take, view's as much as its last */
static unsigned long recordings_bytes(int view)
{
	unsigned long bytes = 0;

	for (int i = 0; i < MAXIMUM_VIEWS; i++)
		bytes += i == view || hud.recordings[i] ? hud.recorded_bytes[i] : 0;
	return bytes;
}

/* what the reserve lent the heap that the models do not count as free
(n64_render.c's load_model), so that they find the room they had before
there was a loan: all of it while the heap still has large pieces (a
recording then came out of the models' room), and, once it has not (the HUD
was then drawn anew each frame), what no recording has */
unsigned long n64_hud_recordings_room(void)
{
	unsigned long lent = N64_UNCACHED_RESERVE - n64_uncached_reserve_bytes(), bytes = hud.recorded_pieces ? recordings_bytes(-1) : 0;

	return lent > bytes ? lent - bytes : 0;
}

/* room made for the view's recording; 0: there is none. On a heap with much
free, large pieces. From the first recording on a full heap to the map's end
the uncached blocks' reserve lends the heap a part, and small pieces will do
while the views' recordings take no more than RECORDINGS_LENT. Past it (the
scores of many players shown in several views) large pieces again, one more
for the lent part, or no recording: a view that finds none is taken for small
again after HUD_RETRY_VIEWS */
static int recording_room(int view)
{
	hud.recorded_from = n64_uncached_taken();
	hud.recorded_limit = 0;
	/* (no loan yet; a heap with RECORDING_FULL_HEAP in one piece has both the
	pieces and the room, and is not counted: that takes 0.4 ms) */
	if (n64_uncached_reserve_bytes() == N64_UNCACHED_RESERVE)
	{
		if (n64_heap_has(RECORDING_FULL_HEAP))
		{
			hud.recorded_pieces = 0;
			return 1;
		}
		hud.recorded_pieces = !n64_heap_has_pieces(RECORDING_LARGE_PIECE, RECORDING_LARGE_PIECES - 1, RECORDING_LARGE_PIECE);
		if (!hud.recorded_pieces && n64_heap_free() >= RECORDING_FULL_HEAP)
			return 1;
	}
	n64_uncached_reserve_lend();
	if (!hud.recorded_pieces)
		hud.recorded_pieces = !n64_heap_has_pieces(RECORDING_LARGE_PIECE, RECORDING_LARGE_PIECES, RECORDING_LARGE_PIECE);
	if (!n64_uncached_reserve_missing() && recordings_bytes(view) <= RECORDINGS_LENT)
	{
		hud.recorded_limit = RECORDINGS_LENT + 1 - recordings_bytes(-1);
		return n64_render_make_room(RECORDING_ROOM_PIECE, RECORDING_ROOM_PIECES);
	}
	if (n64_render_make_room(RECORDING_LARGE_PIECE, RECORDING_LARGE_PIECES + 1))
		return 1;
	if (++hud.recorded_refused[view] >= HUD_RETRY_VIEWS)
		hud.recorded_refused[view] = hud.recorded_bytes[view] = 0;
	return 0;
}

static void draw_under(void);

/* (each quad, text and fill, before it is recorded, and at the view's end) a
recording made in small pieces is ended
once the views' recordings take more than RECORDINGS_LENT, or the reserve is
spent: shown this once, its memory back when the RSP is past it, the rest of
the view's HUD drawn as it goes. So such a recording
cannot run out of memory, which halts the game: with at most 24 KB taken one
of its two chains at most has its 8 KB chunk and none a larger one, and what
is recorded between two calls (a quad, a line of text) needs at most a 16 KB
chunk in the one and an 8 KB chunk in the other: the reserve's 32 KB hold
both where the heap has no piece for them */
void n64_hud_recording_limit(void)
{
	rspq_block_t *recording;

	if (hud.recording < 0 || !hud.recorded_limit ||
		(n64_uncached_taken() - hud.recorded_from < hud.recorded_limit && !n64_uncached_reserve_missing()))
		return;
	recording = rspq_block_end();
	hud.recorded_bytes[hud.recording] = RECORDINGS_LENT + 1;
	hud.recording = -1;
	hud.live = 1;
	draw_under();
	rspq_block_run(recording);
	n64_render_park_rdp_output();
	rdpq_call_deferred((void (*)(void *))rspq_block_free, recording);
	n64_hud_state_lost();
}

/* (before n64_hud_begin, in a frame without a world: a game's end, its report)
a number for what the view shows, the same as long as that rests; 0 while it
changes */
void n64_hud_rest(long shown)
{
	hud.rest = shown;
}

int n64_hud_begin(int view, int x0, int y0, int x1, int y1)
{
	int live = 0;

	n64_render_hud_phase();
	/* (the view laid out in the 3D's pixels, its HUD in the display's) */
	n64_render_hud_rect(&x0, &y0, &x1, &y1);
	hud.x0 = x0;
	hud.y0 = y0;
	hud.x1 = x1;
	hud.y1 = y1;
	hud.mode = _mode_none;
	hud.tmem_pixels = NULL;
	hud.begin_ticks = TICKS_READ();
	hud.recording = -1;
	hud.live = 0;
	hud.view = view;
	if (view < 0 || view >= MAXIMUM_VIEWS)
		return 0;
	check_layout();
	/* a frame without a world: recorded once when it comes to rest, and that
	recording shown again until it changes. Recorded anew every second frame,
	it asked so little of the RSP that libdragon freed the recordings replaced
	later than new ones came: with 16 players seven of 47 KB each waited. What
	changes with each frame (the prompt fading in) is drawn as it goes, and so
	is what found no room for its recording */
	if (n64_render_is_blank())
	{
		int same = hud.rest && hud.rest == hud.rested;

		/* (the players' views' own, gone) */
		(void)live_next_take(view);
		if (same && hud.recordings[view])
			return 0;
		live = !hud.rest || same;
		hud.rested = hud.rest;
	}
	/* with three or four views, each view's every sixth frame (the user's
	choice: the HUD's code is ~5 ms a recording, and four views made one a
	frame), the views' turns spread over the six (four views: frames 0, 1,
	3 and 4 of each six, not four in a row); with two, each view's every
	third */
	else
	{
		int interval = n64_golden_selected(view) ? 1 : hud.view_count > 2 ? 6 : hud.view_count == 2 ? 3 : HUD_INTERVAL;
		int turn = hud.view_count > 0 ? view * interval / hud.view_count : view;
		/* (a pause screen come or gone since the view's last recording: the
		view recorded again now, with its messages or without them --
		hud_draw_screen leaves them out under a pause screen) */
		int covered = n64_render_pause_covered();

		/* (a view drawn live for live_next keeps its turn) */
		if (hud.recordings[view] && live_next_pending(view))
			hud.view_frames[view]++;
		if (hud.recordings[view] && !live_next_pending(view) && (hud.view_frames[view]++ + turn) % interval &&
			hud.recorded_covered[view] == covered)
			return 0;
		hud.recorded_covered[view] = (unsigned char)covered;
		hud.rested = 0;
	}
	/* the view's last recording let go first (its memory back once the RSP
	is past it), then room made for the new one: the model cache fills the
	heap down to its margin, and a recording that ran out of memory halted
	the game ("Out of memory" in __rdpq_block_next_buffer). Without room the
	view's HUD is drawn as it goes this time, unrecorded (and then nothing
	would move the RSP's RDP output off the old recording: parked) */
	if (hud.recordings[view])
	{
		n64_render_park_rdp_output();
		rdpq_call_deferred((void (*)(void *))rspq_block_free, hud.recordings[view]);
		hud.recordings[view] = NULL;
	}
	hud.dump = hud.views == 600 || hud.views == 601;
	n64_profile_zone = 1;
	/* (a sprite refused in a recording since the last turn that the
	teammates' markers' sprite would have held: that sprite given back
	first, and, given back or not loaded, held back for
	MARKERS_GIVEN_BACK_VIEWS again, while such refusals go on) */
	if (hud.markers_yield)
	{
		unsigned long want = hud.markers_yield;

		hud.markers_yield = 0;
		if (n64_hud_give_back_markers(want) || (hud.marker_sprite < 0 && hud.marker_bytes && want <= hud.marker_bytes))
		{
			hud.markers_refused_at = (unsigned short)(hud.views + 1);
			hud.markers_retry = MARKERS_GIVEN_BACK_VIEWS;
		}
	}
	/* (an image that found no room in this view's last recording: room for
	it made now, lower-tier models pushed out where they may be, before this
	one begins) */
	if (hud.push_need[view])
	{
		int sprite = hud.push_sprite[view];

		if (n64_render_push_out_for_hud(hud.push_image[view], hud.push_pieces[view], RECORDING_ROOM_PIECE) < 0 ||
			++hud.push_tries[sprite] >= PUSH_OUT_TRIES)
			hud.push_gave_up[sprite] = 1;
		hud.push_need[view] = 0;
	}
	if (live || live_next_take(view))
		hud.live = 1;
	else if (recording_room(view))
	{
		hud.recording = view;
		rspq_block_begin();
	}
	else
		hud.live = 1;
	/* (drawn as it goes: the teammates' markers first, under it, as Halo
	draws them; a recording's view draws them at n64_hud_end, before the
	recording) */
	if (hud.live)
		draw_under();
	hud.table[view] = 0;
	rdpq_sync_pipe();
	rdpq_set_scissor(x0, y0, x1, y1);
	return 1;
}

/* (the zoomed views' and the live score's modules) the view's rectangle */
void n64_hud_view_rect(int rect[4])
{
	rect[0] = hud.x0;
	rect[1] = hud.y0;
	rect[2] = hud.x1;
	rect[3] = hud.y1;
}

/* the view's teammates' markers, drawn each frame outside its recording, in
modes they set (and the next quad sets its own again), under the view's HUD
as Halo draws them first: before its recording is drawn or shown again
(n64_hud_end), or before a HUD drawn as it goes (no room for a recording,
n64_hud_begin). Their sprite is the last the view asks for, and takes only
free room with the reserve of the sprites that are not critical
(hud.markers): the HUD's readouts and the models keep theirs */
static void draw_markers(void)
{
	if (hud.view < 0 || hud.view >= MAXIMUM_VIEWS || !n64_render_hud_markers_wanted())
		return;
	/* (their sprite left out or given back, and not asked for again yet:
	none could be drawn, and none is worked out) */
	if (markers_waiting())
		return;
	hud.mode = _mode_none;
	hud.tmem_pixels = NULL;
	rdpq_sync_pipe();
	rdpq_set_scissor(hud.x0, hud.y0, hud.x1, hud.y1);
	hud.markers = 1;
	hud.marker_state = 0;
	hud.marker_loaded = 0;
	/* (the RDP's mode as it was before the pass, again after it: what the
	frame draws after the view's HUD keeps the mode it set -- with the
	markers' mode left in force, the RDP validator found triangles drawn
	later in the frame without their perspective, depth, palette or
	mipmaps, at HUD 640) */
	rdpq_mode_push();
	n64_render_hud_markers();
	rdpq_mode_pop();
	hud.markers = 0;
	hud.mode = _mode_none;
	hud.tmem_pixels = NULL;
}

/* (a view's end, its recording closed) the second sprite that the view
wanted (split_quad), after all that its HUD needs and from spare room alone:
N64_HUD_SPARE_MARGIN stays free besides it, nothing but the live score is given
back or pushed out for it (spare_room), and not while an image of the view is
left out for want of room, nor while n64_hud_spare_hold counts down. Without
that room the first sprite goes on being drawn, and it is tried again
HUD_RETRY_VIEWS views later. It is never one of the critical sprites, and it
goes before anything is refused (n64_hud_give_back_spare) */
static __attribute__((noinline)) void split_load(void)
{
	int number = hud.split_wanted, found = 0;

	hud.split_wanted = 0;
	if (hud.left_out || n64_hud_spare_hold)
		return;
	if (hud.split_refused_at && (unsigned short)(hud.views + 1 - hud.split_refused_at) < HUD_RETRY_VIEWS)
		return;
	/* (the full-width set's where it is in use, else the half-size set's) */
	for (int wide = hud.wide; wide >= 0 && !hud.sprites[number]; wide--)
	{
		const char *names = wide ? hud.wide_names : hud.names;
		char path[64];
		unsigned long bytes;
		FILE *file;

		if (!names || number >= (wide ? hud.wide_name_count : hud.name_count))
			continue;
		snprintf(path, sizeof(path), "rom:/hud/%.16s.sprite", names + number * 16);
		file = fopen(path, "rb");
		if (!file)
			continue;
		found = 1;
		bytes = sprite_bytes(file) + 1024;
		fclose(file);
		if (!spare_room(bytes))
			continue;
		hud.split_loaded += n64_heap_free();
		hud.sprites[number] = sprite_load(path);
		hud.split_loaded -= n64_heap_free();
		hud.sprite_wide[number] = wide && hud.sprites[number];
#if HUD_PACKING
		set_held(number, hud.sprites[number] ? bytes : 0);
#endif
	}
	hud.missing[number] = !found;
	hud.split_refused_at = hud.sprites[number] || !found ? 0 : (unsigned short)(hud.views + 1);
}

/* the sprites drawn for the display's pixels (tools/n64/hud_reticles.py
FINE_SETS), by their set's letter; 0: none, the HUD's own sprites are (320
across, or more than one player). Between 320 and 640 across a unit of the
layout is 0.75 to 0.81 pixels: WIDESCREEN's of 640, three quarters; in
WIDESCREEN it is 0.56 to 0.61 there, and none has that shape */
static int fine_set(void)
{
	int width, height;

	if (hud.view_count > 1 || !hud.fine_count)
		return 0;
	n64_render_hud_size(&width, &height);
	if (width > 320 && width < 640)
		return hud.squeezed ? 0 : height >= 480 ? 'w' : 'm';
	return height >= 480 ? (hud.squeezed ? 'w' : 'f') : width == 640 && hud.wide ? (hud.squeezed ? 'x' : 'h') : 0;
}

/* whether an image holds reticles that have such sprites */
static inline int fine_image(int image)
{
	return image >= 0 && image < MAXIMUM_SPRITES && hud.fine_images[image / 32] >> image % 32 & 1;
}

/* the reticle (+1) whose rectangle in this image has the point (s, t), texels
of the half-size set; 0: none */
static int fine_reticle(int image, float s, float t)
{
	for (int i = 0; fine_image(image) && i < hud.fine_count; i++)
	{
		if (hud.fine_places[i].image == image && s >= hud.fine_places[i].s0 && s < hud.fine_places[i].s1 &&
			t >= hud.fine_places[i].t0 && t < hud.fine_places[i].t1)
			return i + 1;
	}
	return 0;
}

/* whether that reticle's sprite is in; if not, it is noted for the view's end
(fine_load), the first that the view asks for */
static int fine_ready(int reticle, int set)
{
	if (hud.fine && hud.fine_is == reticle && hud.fine_is_set == set)
		return 1;
	if (!hud.fine_wanted)
		hud.fine_wanted = (unsigned char)reticle;
	return 0;
}

/* (n64_hud_zoom_stub.c) whether the HUD draws the reticle at this place of an
image for the display's pixels: a zoomed view then shows that one too, not the
scope module's 320x240 drawing, and nothing changes as a player zooms */
int n64_hud_reticle_is_fine(int image, float s, float t)
{
	int set = fine_set(), reticle = set ? fine_reticle(image, s, t) : 0;

	if (!reticle)
		return 0;
	if ((set == 'h' || set == 'x') && hud.fine_places[reticle - 1].sheet)
		return hud_sprite(image) && hud.sprite_wide[image];
	return fine_ready(reticle, set);
}

/* what the live score or the zoomed views' scope takes at most (SCORE_ROOM,
ZOOM_ROOM): both matter more than the fine reticle */
#define FINE_BESIDE (12 * 1024)

/* (a view's end, its recording closed) the sprite that the view's reticle
wanted, in the place of the last one's: one is held, for the reticle that is
shown (of two in one view the one that is in stays). From spare room alone; it
goes with split screen's second sprites (split_load) before anything
is refused (n64_hud_give_back_spare), and its image's sprite is under it all
the while. The view is recorded again in the next frame, with it */
static __attribute__((noinline)) void fine_load(void)
{
	int reticle = hud.fine_wanted, drawn = hud.fine_drawn, set = fine_set(), dropped = hud.fine != NULL;
	char line[64], path[64];
	unsigned long bytes, before;
	FILE *file;

	hud.fine_wanted = hud.fine_drawn = 0;
	if (!reticle || drawn || !set)
		return;
	if (hud.fine_refused_at && (unsigned short)(hud.views + 1 - hud.fine_refused_at) < HUD_RETRY_VIEWS)
		return;
	/* (the last reticle's: this view's recording is without it. Freed once
	the RSP and the RDP are past the frames that have it) */
	if (dropped)
	{
		const void *pixels = sprite_get_pixels(hud.fine).buffer;

		for (int i = 0; i < upload_count; i++)
		{
			if (uploads[i].surface.buffer != pixels)
				continue;
			if (uploads[i].block)
				rdpq_call_deferred((void (*)(void *))rspq_block_free, uploads[i].block);
			uploads[i--] = uploads[--upload_count];
		}
		rdpq_call_deferred((void (*)(void *))sprite_free, hud.fine);
		hud.fine = NULL;
		hud.fine_bytes = 0;
		hud.tmem_pixels = NULL;
	}
	if (hud.left_out || n64_hud_spare_hold || fine_hold || !(file = open_fine()))
		return;
	path[0] = 0;
	while (fgets(line, sizeof(line), file))
	{
		/* (16 characters, "/", the set, the reticle, its place) */
		if (line[0] != '#' && strlen(line) > 18 && line[17] == set)
		{
			char *at = line + 18;

			if (strtol(at, &at, 10) == reticle - 1)
			{
				hud.fine_x = strtol(at, &at, 10);
				hud.fine_y = strtol(at, &at, 10);
				snprintf(path, sizeof(path), "rom:/hud/%.16s.sprite", line);
				break;
			}
		}
	}
	fclose(file);
	file = path[0] ? fopen(path, "rb") : NULL;
	/* (without it: not asked for at each view) */
	hud.fine_refused_at = (unsigned short)(hud.views + 1);
	if (!file)
		return;
	bytes = sprite_bytes(file) + 1024;
	fclose(file);
	/* (not spare_room: the live score does not go for this, and at its load
	FINE_BESIDE is left for that or for a scope) */
	if (!n64_heap_has(bytes) || n64_heap_free() < bytes + N64_HUD_SPARE_MARGIN + FINE_BESIDE)
	{
		/* (the last one's room comes back within a frame or two) */
		if (dropped)
			hud.fine_refused_at = 0;
		return;
	}
	before = n64_heap_free();
	hud.fine = sprite_load(path);
	if (!hud.fine)
		return;
	hud.fine_bytes = before - n64_heap_free();
	hud.fine_is = (unsigned char)reticle;
	hud.fine_is_set = (unsigned char)set;
	hud.fine_refused_at = 0;
	hud.view_frames[hud.view] = 0;
}

/* (n64_hud_game.c) the scores' table is drawn in this view's HUD */
void n64_hud_table_drawn(void)
{
	hud.table[hud.view] = 1;
}

/* the live score (a recording of its own, n64_live_score.c, which leaves the
RDP's mode as it was) is drawn over the view's HUD, so that a zoomed view's
shade does not darken it, but under the scores' table */
static int score_is_under(void)
{
	return hud.view >= 0 && hud.view < MAXIMUM_VIEWS && hud.table[hud.view];
}

/* what is drawn each frame under the view's HUD, outside its recording: the
teammates' markers, and the live score where the table is over it */
static void draw_under(void)
{
	draw_markers();
	if (score_is_under())
		n64_live_score_draw(hud.view);
}

void n64_hud_end(void)
{
	n64_profile_zone = 0;
	n64_hud_recording_limit();
	if (hud.recording >= 0)
	{
		rspq_block_t *recording = rspq_block_end();

		/* the last recording may still be in the RSP's queue */
		if (hud.recordings[hud.recording])
			rdpq_call_deferred((void (*)(void *))rspq_block_free, hud.recordings[hud.recording]);
		hud.recordings[hud.recording] = recording;
		hud.recorded_bytes[hud.recording] = n64_uncached_taken() - hud.recorded_from;
		hud.recording = -1;
		draw_under();
		rspq_block_run(recording);
		/* the uploads this recording made directly, recorded for the next
		(while the heap has room for one: else at a later recording) */
		for (int i = 0; i < upload_count; i++)
		{
			if (!uploads[i].block)
			{
				if (!n64_heap_has(2048))
					break;
				rspq_block_begin();
				rdpq_tex_upload_sub(TILE0, &uploads[i].surface, NULL, uploads[i].s0, uploads[i].t0, uploads[i].s1, uploads[i].t1);
				uploads[i].block = rspq_block_end();
			}
		}
		hud.tmem_pixels = NULL;
	}
	else if (hud.live)
	{
		/* (drawn already, the teammates' markers first: n64_hud_begin;
		recorded at the view's next frame, room allowing) */
		hud.live = 0;
		hud.tmem_pixels = NULL;
	}
	else
	{
		draw_under();
		if (hud.view >= 0 && hud.view < MAXIMUM_VIEWS && hud.recordings[hud.view])
			rspq_block_run(hud.recordings[hud.view]);
	}
	if (!score_is_under())
		n64_live_score_draw(hud.view);
	if (hud.split_wanted)
		split_load();
	if (hud.fine_wanted || hud.fine_drawn)
		fine_load();
	hud.left_out = 0;
	hud.ticks += TICKS_READ() - hud.begin_ticks;
	if (!(++hud.views % 240))
	{
		extern unsigned long n64_emulated_count;
		static unsigned long emulated;

		if (n64_debug_flag("debug_stats"))
		{
			debugf("hud: %lu fast quads, %lu uploads skipped\n", hud.fast_quads, hud.skipped_uploads);
			debugf("hud: %lu us per view (quads %lu, meters %lu), %lu quads; %lu emulated instructions per view\n",
				TICKS_TO_US(hud.ticks) / 240, TICKS_TO_US(hud.quad_ticks) / 240, TICKS_TO_US(hud.meter_ticks) / 240,
				hud.quads / 240, (n64_emulated_count - emulated) / 240);
		}
		hud.fast_quads = hud.skipped_uploads = 0;
		emulated = n64_emulated_count;
		hud.ticks = hud.quad_ticks = hud.meter_ticks = hud.quads = 0;
	}
	n64_render_hud_end();
}

static unsigned channel(unsigned long color, int shift)
{
	return (color >> shift) & 0xFF;
}

/* (the mode's changes one batch, rdpq_mode_begin's: the RSP works the render
mode out once, at the end, where each change did it again, every time a
recording is shown -- the same mode in the end) */
static void set_mode(int mode)
{
	if (hud.mode == mode)
		return;
	rdpq_sync_pipe();
	rdpq_mode_begin();
	rdpq_set_mode_standard();
	rdpq_mode_filter(hud.point ? FILTER_POINT : FILTER_BILINEAR);
	switch (mode)
	{
	case _mode_over:
		rdpq_mode_combiner(RDPQ_COMBINER1((TEX0, 0, PRIM, 0), (TEX0, 0, PRIM, 0)));
		rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
		break;
	case _mode_meter:
		rdpq_mode_combiner(RDPQ_COMBINER_TEX);
		rdpq_mode_alphacompare(1);
		break;
	case _mode_meter_glow:
		rdpq_mode_combiner(RDPQ_COMBINER_TEX);
		rdpq_mode_alphacompare(1);
		rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY_CONST);
		break;
	case _mode_blip:
		/* the dot's intensity times the blip's as alpha */
		rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, PRIM), (TEX0, 0, PRIM, 0)));
		rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
		break;
	case _mode_dense:
		/* (texture alpha a as 1 - (1 - a)^2, then times prim alpha in
		the second cycle: one quad denser where _mode_over's is faint, the
		colour as _mode_over's. No sum above 1: a first try at about four
		times drew the middle of large glyphs empty, as the combiner's
		sums wrap past 1.5) */
		rdpq_mode_combiner(RDPQ_COMBINER2((TEX0, 0, PRIM, 0), (1, TEX0, TEX0, TEX0),
			(0, 0, 0, COMBINED), (COMBINED, 0, PRIM, 0)));
		rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
		break;
	}
	rdpq_mode_end();
	if (mode == _mode_meter_glow)
		rdpq_set_fog_color(RGBA32(0, 0, 0, 0xB0));
	hud.mode = mode;
}

/* point sampling for a quad drawn at its sprite's own size: the HUD's pixels
as they are (bilinear filtering at 1:1 blurred them by half a texel and mixed
in the transparent texels around each shape: dark fringes); bilinear for a
scaled or rotated one */
static void set_filter(int point)
{
	if (hud.point == point)
		return;
	hud.point = point;
	if (hud.mode != _mode_none)
	{
		rdpq_sync_pipe();
		rdpq_mode_filter(point ? FILTER_POINT : FILTER_BILINEAR);
	}
}

/* a quad's mode and filter: a new mode is set with the filter the quad wants
(set after the mode, a filter that changed as well was a second pipe sync and
render mode change, nothing drawn in between) */
static __attribute__((noinline)) void set_state(int mode, int point)
{
	if (hud.mode == mode)
	{
		set_filter(point);
		return;
	}
	hud.point = point;
	set_mode(mode);
}

/* the quads drawn while set use _mode_dense instead of _mode_over (the nav
points, hud_nav_points.c) */
int n64_hud_dense;

/* a colour Halo adds (colour * texture + framebuffer * (1 - alpha * texture
alpha)) as one the RDP blends over the framebuffer (its additive blending
wraps around): mostly opaque colours keep their alpha (the colour brightened
by 1 / alpha, so that colour * alpha is Halo's); mostly transparent ones, a
glow, take their brightest channel as alpha (the colour brightened to full) */
static color_t over_color(unsigned long argb)
{
	unsigned a = argb >> 24, r = channel(argb, 16), g = channel(argb, 8), b = channel(argb, 0);

	if (a < 0x80)
	{
		a = r > g ? r : g;
		a = a > b ? a : b;
	}
	if (!a)
		return RGBA32(0, 0, 0, 0);
	return RGBA32(MIN(255u, r * 255 / a), MIN(255u, g * 255 / a), MIN(255u, b * 255 / a), a);
}

/* the part of a meter's sprite a quad shows, as Halo's meter shader colours
it (n64.h), in RGBA16. Halo adds it to the framebuffer times the tint's
alpha (full texels) or the background's (empty ones): a meter keeping half
or more of the framebuffer is drawn partly over it, the rest opaque; an
empty part keeping half or more is cut out, as is the outside of the shape.
RGBA16 has one bit of alpha, and Halo's shape is the meter's opacity as well
as its outline (the shield's ~0.4-0.7): a texel of at least half the meter's
own strongest is drawn, at least three quarters as bright as that, the rest
cut out (Halo's colour times the shape, opaque, drew the faint edges as dark
rims) but coloured all the same, for the bilinear filtering of a scaled
meter */
/* (n64_div255: a meter's texture made again -- its level changed -- has
nine of them a texel) */
#define div255 n64_div255

/* a meter of one colour, not flashing, whose empty part is clear -- the
rounds, the health's cells -- from art made for the display's pixels:
blended by its shape, as Halo's shader blends it. Its texture is the shape
in the alpha (IA16), its colour and strength the primitive colour's
(_mode_over) */
static int meter_blended(const struct n64_hud_quad *quad)
{
	return hud.blended[quad->sprite / 32] >> quad->sprite % 32 & 1 &&
		!((quad->minimum_color ^ quad->maximum_color) & 0xFFFFFF) && !(quad->flash_color & 0xFFFFFF) &&
		quad->background_color >> 24 >= 0x80;
}

/* such a meter's texture, from its sprite's texels (IA16), every step-th */
static __attribute__((noinline)) void blend_meter(surface_t *texture, const surface_t *source, int s0, int t0, int width,
	int height, int step, unsigned maximum_alpha)
{
	*texture = surface_make(texture->buffer, FMT_IA16, width, height, texture->stride);
	for (int y = 0; y < height; y++)
	{
		const uint8_t *in = (const uint8_t *)source->buffer + (t0 + y) * source->stride + s0 * 2;
		uint16_t row[METER_SLOT_WIDTH] __attribute__((aligned(8)));

		for (int x = 0; x < width; x++, in += step * 2)
			row[x] = in[0] < maximum_alpha ? 0xFF00 | in[1] : 0xFF00;
		memcpy((uint8_t *)texture->buffer + y * texture->stride, row, width * sizeof(*row));
	}
	data_cache_hit_writeback(texture->buffer, texture->stride * texture->height);
}

static surface_t *meter_surface(const struct n64_hud_quad *quad, sprite_t *sprite, int s0, int t0, int width, int height,
	int step)
{
#if HUD_PACKING
	struct meter_entry *entry = NULL;
	surface_t source = sprite_get_pixels(sprite);
	unsigned long need;
	unsigned minimum_alpha = quad->minimum_color >> 24, maximum_alpha = quad->flash_color >> 24;
	unsigned scale = channel(quad->tint_color, 0);
	unsigned empty_alpha = quad->background_color >> 24;
	unsigned strongest = 0;
	uint16_t empty;

	meter_clock++;
	for (int i = 0; i < meter_places; i++)
	{
		struct meter_entry *m = &meters[i];

		if (m->sprite == quad->sprite && m->s0 == s0 && m->t0 == t0 && m->width == width && m->height == height &&
			m->step == step &&
			m->minimum_color == quad->minimum_color && m->maximum_color == quad->maximum_color &&
			m->flash_color == quad->flash_color && m->background_color == quad->background_color &&
			m->tint_color == quad->tint_color)
		{
			m->last_used = meter_clock;
			m->drawn = hud_frame;
			return &m->surface;
		}
	}
	/* A new texture goes in a place no view still draws -- not drawn within
	the views' recording interval and a frame more -- the smallest such that
	it fits (rows of whole 8 bytes), the least recently used of those; a
	small texture takes a larger place where the small ones are all drawn
	still. Only where every place it fits is still drawn, the least recently
	used of them. None fits: the 8 KB places from the next view on
	(meter_layout), the meter left out until then */
	width = MIN(width, METER_SLOT_WIDTH);
	height = MIN(height, METER_SLOT_HEIGHT);
	need = (unsigned long)((width * 2 + 7) & ~7) * height;
	{
		unsigned long window = (unsigned long)(hud.view_count > 2 ? 6 : hud.view_count == 2 ? 3 : HUD_INTERVAL) + 1;
		struct meter_entry *oldest = NULL;

		for (int i = 0; i < meter_places; i++)
		{
			struct meter_entry *m = &meters[i];

			if (m->bytes < need)
				continue;
			if (!oldest || m->last_used < oldest->last_used)
				oldest = m;
			if ((m->sprite < 0 || hud_frame - m->drawn > window) && (!entry || m->bytes < entry->bytes ||
				(m->bytes == entry->bytes && m->last_used < entry->last_used)))
				entry = m;
		}
		if (!entry || !hud.packed_count)
			entry = oldest;
	}
	if (!entry)
	{
		if (meter_layout_in_use)
			meter_too_large = 1;
		return NULL;
	}
	entry->surface = surface_make(entry->place, FMT_RGBA16, width, height, (width * 2 + 7) & ~7);
	entry->drawn = hud_frame;
#else
	struct meter_entry *entry, *oldest = &meters[0];
	surface_t source = sprite_get_pixels(sprite);
	unsigned minimum_alpha = quad->minimum_color >> 24, maximum_alpha = quad->flash_color >> 24;
	unsigned scale = channel(quad->tint_color, 0);
	unsigned empty_alpha = quad->background_color >> 24;
	unsigned strongest = 0;
	uint16_t empty;

	meter_clock++;
	for (int i = 0; i < METER_CACHE; i++)
	{
		struct meter_entry *m = &meters[i];

		if (m->sprite == quad->sprite && m->s0 == s0 && m->t0 == t0 && m->width == width && m->height == height &&
			m->step == step &&
			m->minimum_color == quad->minimum_color && m->maximum_color == quad->maximum_color &&
			m->flash_color == quad->flash_color && m->background_color == quad->background_color &&
			m->tint_color == quad->tint_color)
		{
			m->last_used = meter_clock;
			return &m->surface;
		}
		/* (only an entry with a slot) */
		if (m->slot.buffer && (!oldest->slot.buffer || m->last_used < oldest->last_used))
			oldest = m;
	}
	entry = oldest;
	if (!entry->slot.buffer)
		return NULL;
	width = MIN(width, METER_SLOT_WIDTH);
	height = MIN(height, METER_SLOT_HEIGHT);
	entry->surface = surface_make_sub(&entry->slot, 0, 0, width, height);
#endif
	entry->sprite = quad->sprite;
	entry->s0 = s0;
	entry->t0 = t0;
	entry->width = width;
	entry->height = height;
	entry->step = step;
	entry->minimum_color = quad->minimum_color;
	entry->maximum_color = quad->maximum_color;
	entry->flash_color = quad->flash_color;
	entry->background_color = quad->background_color;
	entry->tint_color = quad->tint_color;
	entry->last_used = meter_clock;
	if (meter_blended(quad))
	{
		blend_meter(&entry->surface, &source, s0, t0, width, height, step, maximum_alpha);
		return &entry->surface;
	}
	/* the empty part: the background where it covers (its alpha is what
	the framebuffer keeps), else nothing */
	if (empty_alpha < 0x80)
	{
		unsigned r = div255(channel(quad->background_color, 16) * scale);
		unsigned g = div255(channel(quad->background_color, 8) * scale);
		unsigned b = div255(channel(quad->background_color, 0) * scale);

		empty = ((r >> 3) << 11) | ((g >> 3) << 6) | ((b >> 3) << 1) | 1;
	}
	else
		empty = 0;
	for (int y = 0; y < height; y++)
	{
		const uint8_t *in = (const uint8_t *)source.buffer + (t0 + y) * source.stride + s0 * 2;

		for (int x = 0; x < width; x++)
			strongest = in[x * step * 2 + 1] > strongest ? in[x * step * 2 + 1] : strongest;
	}
	/* A texel's colour depends on its order and shape alone (the quad's
	colours, the strongest and the scale are the meter's): a texel the same
	as the one before it, or the one above it, takes that one's colour, and a
	meter's texels are runs of a few (a bar's order changes along it, its
	shape at its edges) -- worked out once each, not nine divisions a texel.
	A row is made in cached memory, then copied into the place (uncached)
	whole words at a time, its width exactly */
	{
		typedef uint16_t __attribute__((may_alias)) texel_pair;
		uint16_t rows[2][METER_SLOT_WIDTH] __attribute__((aligned(8)));
		const texel_pair *above = NULL;

		for (int y = 0; y < height; y++)
		{
			const uint8_t *in = (const uint8_t *)source.buffer + (t0 + y) * source.stride + s0 * 2;
			const texel_pair *pairs = (const texel_pair *)in;
			uint16_t *made = rows[y & 1], *made_above = rows[(y & 1) ^ 1];
			uint16_t *out = (uint16_t *)((uint8_t *)entry->surface.buffer + y * entry->surface.stride);
			unsigned last = 0x10000, last_made = 0;
			int x;

			for (x = 0; x < width; x++)
			{
				unsigned pair = pairs[x * step];

				if (pair == last)
				{
					made[x] = last_made;
					continue;
				}
				last = pair;
				if (above && above[x * step] == pair)
				{
					made[x] = last_made = made_above[x];
					continue;
				}
				{
					unsigned order = in[x * step * 2], shape = in[x * step * 2 + 1];
					int covered = shape && shape * 2 >= strongest;
					unsigned k = div255((shape * 4 >= strongest * 3 ? shape : strongest * 3 / 4) * scale);

					if (covered && order >= maximum_alpha)
						made[x] = empty;
					else
					{
						unsigned r = div255(channel(quad->minimum_color, 16) * (255 - order) + channel(quad->maximum_color, 16) * order);
						unsigned g = div255(channel(quad->minimum_color, 8) * (255 - order) + channel(quad->maximum_color, 8) * order);
						unsigned b = div255(channel(quad->minimum_color, 0) * (255 - order) + channel(quad->maximum_color, 0) * order);

						if (order >= minimum_alpha)
						{
							r = MIN(255u, r + channel(quad->flash_color, 16));
							g = MIN(255u, g + channel(quad->flash_color, 8));
							b = MIN(255u, b + channel(quad->flash_color, 0));
						}
						r = div255(r * k);
						g = div255(g * k);
						b = div255(b * k);
						made[x] = ((r >> 3) << 11) | ((g >> 3) << 6) | ((b >> 3) << 1) | (covered && order < maximum_alpha);
					}
					last_made = made[x];
				}
			}
			memcpy(out, made, width * sizeof(*made));
			above = pairs;
		}
	}
	data_cache_hit_writeback(entry->surface.buffer, entry->surface.stride * entry->surface.height);
	return &entry->surface;
}

/* a rotated quad: textured triangles, the bitmap loaded into TMEM in strips
of rows (with a row more on both sides for the filtering), each strip drawn
as the part of the quad its rows cover (the quad maps the bitmap affinely).
Only the quad's own texels are loaded, and the filter repeats their edge: the
texels past it can be another sprite's (the split screen's damage arrow, a row
below the full screen's, left two loose dots beside that). The RDP takes a
triangle's texture coordinates at a pixel's top left corner and its filter
counts from a texel's: both moved to the centres, or a quad turned about lies
a texel off, one edge lost and the other repeated */
static void draw_rotated(const struct n64_hud_quad *quad, const surface_t *surface)
{
	tex_format_t format = surface_get_format(surface);
	float ds = quad->s[1] - quad->s[0], dt = quad->t[3] - quad->t[0];
	float t_low = min_f(quad->t[0], quad->t[3]), t_high = max_f(quad->t[0], quad->t[3]);
	/* (an edge a rounding error past a texel's is that texel's) */
	int s0 = floor_int(max_f(min_f(quad->s[0], quad->s[1]) + 0.02f, 0));
	int s1 = ceil_int(min_f(max_f(quad->s[0], quad->s[1]) - 0.02f, surface->width));
	int top = floor_int(max_f(t_low + 0.02f, 0)), bottom = ceil_int(min_f(t_high - 0.02f, surface->height));
	float across_x = quad->x[1] - quad->x[0], across_y = quad->y[1] - quad->y[0];
	float down_x = quad->x[3] - quad->x[0], down_y = quad->y[3] - quad->y[0];
	float area = across_x * down_y - across_y * down_x, shift_s, shift_t;
	int strip;

	if (s1 <= s0 || fabsf(dt) < 1e-3f || fabsf(ds) < 1e-3f || fabsf(area) < 1e-3f)
		return;
	strip = 4096 / ((TEX_FORMAT_PIX2BYTES(format, s1 - s0) + 7) & ~7) - 2;
	if (strip < 1)
		return;
	shift_s = 0.5f * ds * (down_y - down_x) / area - 0.5f;
	shift_t = 0.5f * dt * (across_x - across_y) / area - 0.5f;
	for (int t0 = top; t0 < bottom; t0 += strip)
	{
		int t1 = MIN(t0 + strip, bottom);
		/* the strip's rows as fractions along the quad's left edge (v0 to v3) */
		float a = (max_f(t0, t_low) - quad->t[0]) / dt, b = (min_f(t1, t_high) - quad->t[0]) / dt;
		float v[4][5];

		rdpq_tex_upload_sub(TILE0, surface, NULL, s0, MAX(t0 - 1, top), s1, MIN(t1 + 1, bottom));
		for (int i = 0; i < 4; i++)
		{
			/* corners 0 and 3 on the left edge (v0 to v3), 1 and 2 on the
			right (v1 to v2); 0 and 1 at fraction a, 2 and 3 at b */
			float f = i < 2 ? a : b;
			int from = i == 0 || i == 3 ? 0 : 1, to = from ? 2 : 3;

			v[i][0] = quad->x[from] + (quad->x[to] - quad->x[from]) * f;
			v[i][1] = quad->y[from] + (quad->y[to] - quad->y[from]) * f;
			v[i][2] = quad->s[from] + (quad->s[to] - quad->s[from]) * f + shift_s;
			v[i][3] = quad->t[from] + (quad->t[to] - quad->t[from]) * f + shift_t;
			v[i][4] = 1.0f;
		}
		rdpq_triangle(&TRIFMT_TEX, v[0], v[1], v[2]);
		rdpq_triangle(&TRIFMT_TEX, v[0], v[2], v[3]);
	}
}

/* whether a meter's texture slot holds this part of its sprite: no wider, or
clear past the slot's width (the shotgun's rounds at 640 across: 130 texels,
the last one drawn the 112th) */
static int slot_holds(const surface_t *surface, int s0, int t0, int width, int height)
{
	if (width > METER_SLOT_WIDTH && surface_get_format(surface) != FMT_IA16)
		return 0;
	for (int t = t0; t < t0 + height; t++)
	{
		for (int s = s0 + METER_SLOT_WIDTH; s < s0 + width; s++)
		{
			if (((const uint8_t *)surface->buffer)[t * surface->stride + s * 2 + 1])
				return 0;
		}
	}
	return 1;
}

/* a loaded sprite's texels across for one of the half-size set's, the
game's: twice as many in the full-width set, three quarters of either in
WIDESCREEN's but for an averaged image */
static inline float texels_across(int number)
{
	return (hud.sprite_wide[number] ? 2.f : 1.f) *
		(hud.squeezed && !(hud.averaged[number / 32] >> number % 32 & 1) ? 0.75f : 1.f);
}

/* an upright quad of an image drawn again, at a whole number of pixels a
texel: whole texels on whole pixels, from the texel (s0, t0) its corner lies
in, as many as it holds -- never a row or a column of the image beside it,
nor one of its own twice: 1, that quad in full (quad may be the same) and the
end of its texels in s1, t1. Else 0 (a meter that no slot holds: every other
column, n64_hud_quad) */
static __attribute__((noinline)) int whole_texels(const struct n64_hud_quad *quad, struct n64_hud_quad *full,
	const surface_t *surface, int s0, int t0, int *s1, int *t1)
{
	int flip_x = quad->s[0] > quad->s[2], flip_y = quad->t[0] > quad->t[2];
	float left = quad->s[flip_x ? 2 : 0], top = quad->t[flip_y ? 2 : 0];
	float right = quad->s[flip_x ? 0 : 2], bottom = quad->t[flip_y ? 0 : 2];
	float across, down;
	int kx, ky, w, h;

	if (!(right > left && bottom > top))
		return 0;
	across = (quad->x[1] - quad->x[0]) / (right - left);
	down = (quad->y[2] - quad->y[1]) / (bottom - top);
	kx = floor_int(across + 0.5f);
	ky = floor_int(down + 0.5f);
	w = floor_int(right - max_f(left, 0) + 0.02f);
	h = floor_int(bottom - max_f(top, 0) + 0.02f);
	w = MIN(MAX(w, 1), surface->width - s0);
	h = MIN(MAX(h, 1), surface->height - t0);
	if (kx < 1 || ky < 1 || fabsf(across - kx) >= 0.02f * kx || fabsf(down - ky) >= 0.02f * ky ||
		(quad->meter && !slot_holds(surface, s0, t0, w, h)))
		return 0;
	if (quad->meter)
		w = MIN(w, METER_SLOT_WIDTH);
	*s1 = s0 + w;
	*t1 = t0 + h;
	*full = *quad;
	if (hud.slots[full->sprite / 32] >> full->sprite % 32 & 1)
	{
		full->x[0] -= n64_render_layout_scale_x() * n64_render_hud_squeeze();
		if (hud.higher[full->sprite / 32] >> full->sprite % 32 & 1)
			full->y[0] -= n64_render_layout_scale_y();
	}
	full->x[0] = full->x[3] = floor_int(full->x[0] + 0.5f);
	full->x[1] = full->x[2] = full->x[0] + w * kx;
	full->y[0] = full->y[1] = floor_int(full->y[0] + 0.5f);
	full->y[2] = full->y[3] = full->y[0] + h * ky;
	full->s[0] = full->s[3] = flip_x ? *s1 : s0;
	full->s[1] = full->s[2] = flip_x ? s0 : *s1;
	full->t[0] = full->t[1] = flip_y ? *t1 : t0;
	full->t[2] = full->t[3] = flip_y ? t0 : *t1;
	return 1;
}

/* a blended meter's colour, over the picture as strongly as
_mode_meter_glow and _mode_meter */
static __attribute__((noinline)) color_t blended_color(const struct n64_hud_quad *quad)
{
	unsigned scale = channel(quad->tint_color, 0);

	return RGBA32(div255(channel(quad->minimum_color, 16) * scale), div255(channel(quad->minimum_color, 8) * scale),
		div255(channel(quad->minimum_color, 0) * scale), quad->tint_color >> 24 >= 0x80 ? 0xB0 : 0xFF);
}

/* split screen: a quad under three quarters of its image's size from the
image's second sprite (hud.split_of), half as large (made in halved); another,
or while that sprite is not loaded, as it is. The second sprite is one the HUD
can do without: it is not asked for here but noted for the view's end
(split_load) */
static __attribute__((noinline)) const struct n64_hud_quad *split_quad(const struct n64_hud_quad *in, struct n64_hud_quad *halved)
{
	int split = in->sprite >= 0 && in->sprite < MAXIMUM_SPRITES ? hud.split_of[in->sprite] : 0;

	if (!split || hud.missing[split] || in->y[2] - in->y[1] >= (in->t[2] - in->t[1]) * 1.5f * n64_render_layout_scale_y())
		return in;
	if (!hud.sprites[split])
	{
		hud.split_wanted = (unsigned char)split;
		return in;
	}
	*halved = *in;
	halved->sprite = (short)split;
	for (int i = 0; i < 4; i++)
	{
		halved->s[i] *= 0.5f;
		halved->t[i] *= 0.5f;
	}
	return halved;
}

/* a rectangle of a sprite that fits TMEM into it, from its recording (none
when the last quad's is still there) */
static __attribute__((noinline)) void load_texels(const surface_t *surface, int s0, int t0, int s1, int t1)
{
	struct upload_block *upload = NULL;

	if (hud.tmem_pixels == surface->buffer && hud.tmem_s0 == s0 && hud.tmem_t0 == t0 &&
		hud.tmem_s1 == s1 && hud.tmem_t1 == t1)
	{
		hud.skipped_uploads++;
		return;
	}
	for (int i = 0; i < upload_count; i++)
	{
		if (uploads[i].surface.buffer == surface->buffer && uploads[i].s0 == s0 && uploads[i].t0 == t0 &&
			uploads[i].s1 == s1 && uploads[i].t1 == t1)
		{
			upload = &uploads[i];
			break;
		}
	}
	if (upload && upload->block)
		rspq_block_run(upload->block);
	else
	{
		rdpq_tex_upload_sub(TILE0, surface, NULL, s0, t0, s1, t1);
		if (!upload && upload_count < UPLOAD_BLOCKS && hud.recording >= 0)
		{
			upload = &uploads[upload_count++];
			upload->surface = *surface;
			upload->s0 = s0;
			upload->t0 = t0;
			upload->s1 = s1;
			upload->t1 = t1;
			upload->block = NULL;
		}
	}
	hud.tmem_pixels = surface->buffer;
	hud.tmem_s0 = s0;
	hud.tmem_t0 = t0;
	hud.tmem_s1 = s1;
	hud.tmem_t1 = t1;
}

/* a panel's colour as split screen has it: Halo's light blue, and the orange
of few rounds left, deep enough for the light digits (40, 150, 255 is 16, 83,
178), and not see-through but by the panel's texels */
static unsigned long deep_color(unsigned long argb)
{
	unsigned long deep = 0xFF000000;

	for (int shift = 0; shift < 24; shift += 8)
	{
		unsigned c = channel(argb, shift);

		deep |= (unsigned long)(c * (255 + c) * 7 / 5100) << shift;
	}
	return deep;
}

/* (split screen) a part of the cards (n64_hud_card), so many columns and rows
from the pixel that Halo's anchor of the ammunition's card (left, top) lies in,
a texel a pixel at 640 and at 320 across. The sprite is loaded into TMEM whole, once for all of
them. place, digit: a count's place from the left and its digit. 0 without the
sprite: the caller draws Halo's own image */
int n64_hud_card_draw(int card, float left, float top, int place, int digit, unsigned long color)
{
	sprite_t *sprite = hud_sprite(hud.card_sprite);
	unsigned long start = TICKS_READ();
	const struct card_part *part;
	surface_t surface;
	float across, down;
	int wide, column, x, y, s;

	n64_hud_recording_limit();
	if (!sprite)
		return 0;
	/* (without room for the full-width set's, the half-size set's twice as
	wide, its places with it) */
	wide = hud.sprite_wide[hud.card_sprite];
	part = &hud.cards[wide][card - 1];
	/* (a panel, frame or sign: not the digit drawn last, which may be a nav
	point's distance's) */
	if (part->pitch <= 0)
		place = digit = 0;
	/* (512, 520 or 480 pixels across: a texel is more than one, and each
	part's edges are on whole pixels) */
	across = n64_render_layout_scale_x() * (wide ? 1.f : 2.f);
	down = n64_render_layout_scale_y() * 2.f;
	column = part->across + part->pitch * place;
	x = floor_int(left + 0.5f);
	y = floor_int(top + 0.5f);
	s = part->s + part->width * digit;
	surface = sprite_get_pixels(sprite);
	set_state(_mode_over, 1);
	rdpq_set_prim_color(over_color(part->pitch < 0 ? deep_color(color) : color));
	load_texels(&surface, 0, 0, surface.width, surface.height);
	rdpq_texture_rectangle_scaled(TILE0, x + floor_int(across * column + 0.5f), y + floor_int(down * part->down + 0.5f),
		x + floor_int(across * (column + part->width) + 0.5f), y + floor_int(down * (part->down + part->height) + 0.5f),
		s, part->t, s + part->width, part->t + part->height);
	hud.quads++;
	hud.fast_quads++;
	hud.quad_ticks += TICKS_READ() - start;
	return 1;
}

/* one player: an upright quad of a reticle, drawn at its image's size, from the
reticle's own sprite for the display's pixels, a texel a pixel about the quad's
middle: 1. Else, or until that sprite is loaded, 0: from its image's, as every
quad */
static __attribute__((noinline)) int fine_quad(const struct n64_hud_quad *in)
{
	int set = fine_set(), reticle, x, y;
	surface_t surface;

	if (!set || in->meter)
		return 0;
	reticle = fine_reticle(in->sprite, (in->s[0] + in->s[2]) * 0.5f, (in->t[0] + in->t[2]) * 0.5f);
	if (!reticle || ((set == 'h' || set == 'x') && hud.fine_places[reticle - 1].sheet) ||
		fabsf(in->y[0] - in->y[1]) >= 0.5f || in->x[1] <= in->x[0] || in->s[1] <= in->s[0] || in->t[2] <= in->t[1] ||
		fabsf(in->y[2] - in->y[1] - (in->t[2] - in->t[1]) * 2.f * n64_render_layout_scale_y()) >= 1.f ||
		fabsf(in->x[1] - in->x[0] - (in->s[1] - in->s[0]) * 2.f * n64_render_layout_scale_x() *
			n64_render_hud_squeeze()) >= 1.f)
		return 0;
	if (!fine_ready(reticle, set))
		return 0;
	surface = sprite_get_pixels(hud.fine);
	x = floor_int((in->x[0] + in->x[1]) * 0.5f + 0.5f) + hud.fine_x;
	y = floor_int((in->y[1] + in->y[2]) * 0.5f + 0.5f) + hud.fine_y;
	set_state(n64_hud_dense ? _mode_dense : _mode_over, 1);
	rdpq_set_prim_color(over_color(in->color));
	load_texels(&surface, 0, 0, surface.width, surface.height);
	rdpq_texture_rectangle_scaled(TILE0, x, y, x + surface.width, y + surface.height, 0, 0, surface.width,
		surface.height);
	hud.fine_drawn = 1;
	hud.quads++;
	hud.fast_quads++;
	return 1;
}

void n64_hud_quad(const struct n64_hud_quad *in)
{
	struct n64_hud_quad halved;

	n64_hud_recording_limit();
	if (hud.view_count > 1)
		in = split_quad(in, &halved);
#if HUD_PACKING
	struct n64_hud_quad cropped;
	int packed = in->sprite >= 0 && in->sprite < MAXIMUM_SPRITES && hud.has_packed[in->sprite] ?
		packed_sprite(in->sprite,
			min_f(min_f(in->s[0], in->s[1]), min_f(in->s[2], in->s[3])),
			min_f(min_f(in->t[0], in->t[1]), min_f(in->t[2], in->t[3])),
			max_f(max_f(in->s[0], in->s[1]), max_f(in->s[2], in->s[3])),
			max_f(max_f(in->t[0], in->t[1]), max_f(in->t[2], in->t[3]))) : -1;

	/* (a quad inside a packed sprite's rectangle drawn from it, in its own
	texels) */
	if (packed >= 0)
	{
		cropped = *in;
		cropped.sprite = hud.packed[packed].sprite;
		for (int i = 0; i < 4; i++)
		{
			cropped.s[i] -= hud.packed[packed].s0;
			cropped.t[i] -= hud.packed[packed].t0;
		}
		in = &cropped;
	}
	/* (an image drawn whole from its packed box: an upright quad cut to the
	box, the rest of it clear; a turned one from the image's own sprite) */
	else if (in->sprite >= 0 && in->sprite < MAXIMUM_SPRITES && hud.whole[in->sprite] && axis_aligned(in))
	{
		int box = hud.whole[in->sprite] - 1;

		if (!cut_quad(in, &cropped, hud.packed[box].s0, hud.packed[box].t0, hud.packed[box].s1, hud.packed[box].t1))
			return;
		cropped.sprite = hud.packed[box].sprite;
		in = &cropped;
	}
#endif
	sprite_t *sprite = hud_sprite(in->sprite);
	/* (the image's sprite stays in memory under it) */
	if (hud.view_count <= 1 && fine_image(in->sprite) && fine_quad(in))
		return;
	unsigned long start = TICKS_READ();
	const struct n64_hud_quad *quad = in;
	struct n64_hud_quad full;
	surface_t surface;
	float s0, t0, s1, t1;
	int is0, it0, is1, it1;
	int upright, drawn_upright;
	int mode = _mode_over, point = hud.point, whole = 0;
	int averaged = sprite && !n64_hud_sprite_redrawn(in->sprite);
	/* (how far the picture's top is moved to a whole row) */
	float scale_x = 0.f, scale_y = 0.f, down = 0.f;

	if (n64_hud_dense)
		mode = _mode_dense;

	/* (the game addresses the half-size set's texels; the full-width set
	has twice as many across, WIDESCREEN's three quarters) */
	if (sprite && (scale_x = texels_across(in->sprite)) != 1.f)
	{
		full = *in;
		for (int i = 0; i < 4; i++)
			full.s[i] *= scale_x;
		quad = &full;
	}

	hud.quads++;
	if (hud.dump)
		debugf("hud quad %d: %d,%d %d,%d %d,%d %d,%d st %d,%d-%d,%d color %08lx meter %d %08lx %08lx %08lx %08lx %08lx%s\n",
			quad->sprite, (int)quad->x[0], (int)quad->y[0], (int)quad->x[1], (int)quad->y[1],
			(int)quad->x[2], (int)quad->y[2], (int)quad->x[3], (int)quad->y[3],
			(int)quad->s[0], (int)quad->t[0], (int)quad->s[2], (int)quad->t[2], quad->color, quad->meter,
			quad->minimum_color, quad->maximum_color, quad->flash_color, quad->background_color, quad->tint_color,
			sprite ? "" : " (missing)");
	if (!sprite)
	{
		/* (no room for it, or no such image) */
		hud.left_out |= in->sprite >= 0 && in->sprite < MAXIMUM_SPRITES && !hud.missing[in->sprite];
		return;
	}
	surface = sprite_get_pixels(sprite);

	/* v0 top left, v1 top right, v2 bottom right, v3 bottom left */
	upright = fabsf(quad->y[0] - quad->y[1]) < 0.5f && fabsf(quad->x[1] - quad->x[2]) < 0.5f &&
		quad->x[1] > quad->x[0] && quad->y[2] > quad->y[1];
	s0 = min_f(quad->s[0], quad->s[2]);
	s1 = max_f(quad->s[0], quad->s[2]);
	t0 = min_f(quad->t[0], quad->t[2]);
	t1 = max_f(quad->t[0], quad->t[2]);
	is0 = floor_int(max_f(s0, 0));
	it0 = floor_int(max_f(t0, 0));
	is1 = ceil_int(min_f(s1, surface.width));
	it1 = ceil_int(min_f(t1, surface.height));
	if (is1 <= is0 || it1 <= it0)
		return;
	if (upright && !averaged && whole_texels(quad, &full, &surface, is0, it0, &is1, &it1))
	{
		quad = &full;
		s0 = is0, s1 = is1;
		t0 = it0, t1 = it1;
		whole = 1;
	}
	/* (3D RESOLUTION's 512, 520 or 480 across, where a texel is no whole
	number of pixels: the top on a whole row, as whole_texels has it) */
	else if (upright && !averaged &&
		n64_render_layout_scale_x() * 2 != floor_int(n64_render_layout_scale_x() * 2))
	{
		/* (the RDP leaves out a row that a rectangle begins inside of, at 240
		lines an odd line of 480, but counts the texels from it: the image's
		first row lost, its last there twice. A higher slot: the row above) */
		down = floor_int(quad->y[0] + (hud.higher[quad->sprite / 32] >> quad->sprite % 32 & 1 ? 0.f : 0.5f)) -
			quad->y[0];
		/* (a meter: as many rows as whole_texels takes -- the next one in its
		sheet is another meter's) */
		if (quad->meter)
			it1 = MIN(it1, it0 + MAX(1, floor_int(t1 - max_f(t0, 0) + 0.02f)));
	}
	if (quad->meter)
	{
		unsigned long meter_start = TICKS_READ();

		/* the meter's own texture holds just the part shown (a full-width
		part wider than a slot: every other column, the half-size set's) */
		int step = is1 - is0 > METER_SLOT_WIDTH ? 2 : 1;
		surface_t *meter = meter_surface(quad, sprite, is0, it0, (is1 - is0) / step, it1 - it0, step);

		if (!meter)
			return;
		surface = *meter;
		hud.meter_ticks += TICKS_READ() - meter_start;
		s0 = (s0 - is0) / step;
		s1 = (s1 - is0) / step;
		t0 -= it0;
		t1 -= it0;
		is1 = MIN(is1 - is0, surface.width);
		it1 = MIN(it1 - it0, surface.height);
		is0 = it0 = 0;
		mode = surface_get_format(&surface) == FMT_IA16 ? _mode_over :
			quad->tint_color >> 24 >= 0x80 ? _mode_meter_glow : _mode_meter;
	}

	/* the filter the quad wants, set with its mode (set_state); a rotated
	quad's bilinear, a meter not drawn keeping the one in force. (Point
	sampled where whole texels are on whole pixels; an averaged image at the
	screen's own multiple of its size) */
	drawn_upright = upright && s1 > s0 && t1 > t0;
	if (drawn_upright)
	{
		scale_x = (quad->x[1] - quad->x[0]) / (s1 - s0);
		scale_y = (quad->y[2] - quad->y[1]) / (t1 - t0);
		point = whole;
		if (averaged)
		{
			float native_x = n64_render_layout_scale_x() * (hud.sprite_wide[quad->sprite] ? 1.f : 2.f);
			float native_y = n64_render_layout_scale_y() * 2.f;

			point = native_x == (float)(int)native_x &&
				fabsf(scale_x - native_x) < 0.02f && fabsf(scale_y - native_y) < 0.02f;
		}
	}
	else if (!quad->meter)
		point = 0;
	set_state(mode, point);
	if (!quad->meter)
		rdpq_set_prim_color(over_color(quad->color));
	else if (mode == _mode_over)
		rdpq_set_prim_color(blended_color(quad));

	if (drawn_upright)
	{
		int width = is1 - is0, height = it1 - it0;
		int flip_x = quad->s[0] > quad->s[2], flip_y = quad->t[0] > quad->t[2];
		int row_bytes = (TEX_FORMAT_PIX2BYTES(surface_get_format(&surface), width) + 7) & ~7;
		float top = quad->y[0] + down;

		/* a rectangle of the sprite that fits TMEM, unflipped: one upload
		(none when the last quad's is still there) and one scaled rectangle
		-- rdpq_tex_blit planned its strips on the CPU for every quad */
		if (!flip_x && !flip_y && !quad->meter && row_bytes * height <= 4096)
		{
			load_texels(&surface, is0, it0, is1, it1);
			rdpq_texture_rectangle_scaled(TILE0, quad->x[0], top,
				quad->x[0] + width * scale_x, top + height * scale_y, is0, it0, is1, it1);
			hud.fast_quads++;
		}
		else
		{
			hud.tmem_pixels = NULL;
			rdpq_tex_blit(&surface, quad->x[0], top, &(rdpq_blitparms_t){
				.s0 = is0, .t0 = it0, .width = width, .height = height,
				.scale_x = scale_x, .scale_y = scale_y, .flip_x = flip_x, .flip_y = flip_y,
			});
		}
	}
	else if (!quad->meter)
	{
		hud.tmem_pixels = NULL;
		draw_rotated(quad, &surface);
	}
	hud.quad_ticks += TICKS_READ() - start;
}

/* the teammates' markers' tint (tools/n64/hud.py MARKER_TINT): their IA8
sprite's intensity times Halo's outline green (16, 219, 0) at full green;
an RGBA16 one (a map's marker bitmap of other colours) in its own colours */
#define MARKER_TINT RGBA32(19, 255, 0, 255)
#define MARKER_TINT_ARGB 0xFF13FF00UL

/* a teammate's marker (n64_hud_game.c n64_hud_game_marker): drawn as
n64_hud_quad draws an upright, unflipped quad of its sprite -- the same
corners, texels, filter and colour mode -- but with the sprite asked for,
the mode set and the sprite loaded into TMEM once a view's pass
(draw_markers), then one rectangle a marker. A sprite that one TMEM load
cannot hold goes through n64_hud_quad */
void n64_hud_marker_quad(const struct n64_hud_quad *quad)
{
	float s0, t0, s1, t1, scale_x, scale_y;
	int is0, it0, is1, it1;
	surface_t *surface = &hud.marker_surface;

	if (hud.marker_state < 0)
		return;
	if (!hud.marker_state)
	{
		sprite_t *sprite = hud_sprite(quad->sprite);

		if (!sprite)
		{
			hud.marker_state = -1;
			return;
		}
		hud.marker_surface = sprite_get_pixels(sprite);
		hud.marker_across = texels_across(quad->sprite);
		hud.marker_state = 1;
	}
	/* (TMEM's rows are 8-byte aligned, as n64_hud_quad's row_bytes; a sprite
	larger than one load: the generic quad, with the tint as its colour) */
	if (((TEX_FORMAT_PIX2BYTES(surface_get_format(surface), surface->width) + 7) & ~7) * surface->height > 4096)
	{
		struct n64_hud_quad tinted = *quad;

		if (surface_get_format(surface) == FMT_IA8)
			tinted.color = MARKER_TINT_ARGB;
		n64_hud_quad(&tinted);
		hud.marker_loaded = 0;
		return;
	}
	/* (the game addresses the half-size set's texels) */
	s0 = quad->s[0] * hud.marker_across;
	s1 = quad->s[2] * hud.marker_across;
	t0 = quad->t[0];
	t1 = quad->t[2];
	is0 = floor_int(max_f(s0, 0));
	it0 = floor_int(max_f(t0, 0));
	is1 = ceil_int(min_f(s1, surface->width));
	it1 = ceil_int(min_f(t1, surface->height));
	if (is1 <= is0 || it1 <= it0 || !(s1 > s0) || !(t1 > t0))
		return;
	scale_x = (quad->x[1] - quad->x[0]) / (s1 - s0);
	scale_y = (quad->y[2] - quad->y[1]) / (t1 - t0);
	if (!hud.marker_loaded)
	{
		/* (point sampled at the screen's own multiple of the sprite's size,
		as n64_hud_quad: whole texels to whole pixels) */
		float native_x = n64_render_layout_scale_x() * n64_render_hud_squeeze() * 2.f / hud.marker_across;
		float native_y = n64_render_layout_scale_y() * 2.f;

		set_state(_mode_over, native_x == (float)(int)native_x &&
			fabsf(scale_x - native_x) < 0.02f && fabsf(scale_y - native_y) < 0.02f);
		rdpq_set_prim_color(surface_get_format(surface) == FMT_IA8 ? MARKER_TINT : RGBA32(255, 255, 255, 255));
		rdpq_tex_upload(TILE0, surface, NULL);
		hud.tmem_pixels = NULL;
		hud.marker_loaded = 1;
	}
	rdpq_texture_rectangle_scaled(TILE0, quad->x[0], quad->y[0],
		quad->x[0] + (is1 - is0) * scale_x, quad->y[0] + (it1 - it0) * scale_y, is0, it0, is1, it1);
}

void n64_hud_text(int x, int y, unsigned long color, const char *text)
{
	struct n64_font *font;

	n64_hud_recording_limit();
	if (hud.dump)
		debugf("hud text %d,%d: %s\n", x, y, text);
	hud.mode = _mode_none;
	hud.tmem_pixels = NULL;
	/* Halo's small font (the menu's), from the top of the text's box */
	if (!hud_font_loaded)
	{
		hud_font = n64_font_load("small");
		hud_font_loaded = 1;
	}
	font = hud_font;
	if (!font)
	{
		rdpq_sync_pipe();
		n64_plain_text(x, y + 8, "%s", text);
		return;
	}
	/* (squeezed across with the anamorphic picture, as the rest of the HUD) */
	n64_text_draw_scaled(font, (float)x, y + n64_font_ascent(font), color, text, n64_render_hud_squeeze());
}

/* The same small-font advance used by the existing HUD text renderer.
   Call after n64_hud_text so its existing lazy font load has completed. */
float n64_hud_text_width(const char *text)
{
	return hud_font ? n64_text_width(hud_font, text) * n64_render_hud_squeeze() :
		(int)strlen(text) * 8;
}

/* the HUD font's ascent, and its glyphs' extents: the tallest one's top
above the baseline (top), the lowest one's bottom below it (descent), in
pixels; 1 if it is there (0: the built-in font, which cannot be squeezed) */
int n64_hud_text_metrics(int *ascent, int *descent, int *top)
{
	*ascent = 8;
	*descent = 0;
	*top = 8;
	if (!hud_font)
		return 0;
	*ascent = n64_font_ascent(hud_font);
	n64_font_extents(hud_font, top, descent);
	return 1;
}

/* where a text's first glyph's ink starts, right of where it is drawn from
(squeezed as n64_hud_text_width) */
__attribute__((cold)) float n64_hud_text_ink(const char *text)
{
	return hud_font ? n64_font_ink_left(hud_font, text) * n64_render_hud_squeeze() : 0.f;
}

/* text squeezed across by scale (the anamorphic picture's included), from
the top of its box; its width */
float n64_hud_text_squeezed(int x, int y, unsigned long color, const char *text, float scale)
{
	if (!hud_font_loaded)
		n64_hud_text(0, 0, 0, "");
	/* (no font: the built-in one, as n64_hud_text has it) */
	if (!hud_font)
	{
		n64_hud_text(x, y, color, text);
		return n64_hud_text_width(text);
	}
	n64_hud_recording_limit();
	hud.mode = _mode_none;
	hud.tmem_pixels = NULL;
	n64_text_draw_scaled(hud_font, (float)x, y + n64_font_ascent(hud_font), color, text, n64_render_hud_squeeze() * scale);
	return n64_text_width(hud_font, text) * n64_render_hud_squeeze() * scale;
}

/* a rectangle of one colour, 0xAARRGGBB blended, over the HUD */
void n64_hud_fill(float x0, float y0, float x1, float y1, unsigned long argb)
{
	n64_hud_recording_limit();
	hud.mode = _mode_none;
	hud.tmem_pixels = NULL;
	rdpq_sync_pipe();
	rdpq_set_mode_standard();
	rdpq_mode_combiner(RDPQ_COMBINER_FLAT);
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_set_prim_color(RGBA32((argb >> 16) & 0xFF, (argb >> 8) & 0xFF, argb & 0xFF, argb >> 24));
	rdpq_fill_rectangle(x0, y0, x1, y1);
}

/* a rectangle shaded from top's colour (0xRRGGBB) at y0 to bottom's at y1,
opaque, dithered as the sky's gradient: two triangles */
__attribute__((cold)) void n64_hud_gradient(float x0, float y0, float x1, float y1, unsigned long top, unsigned long bottom)
{
	float r0 = ((top >> 16) & 0xFF) / 255.f, g0 = ((top >> 8) & 0xFF) / 255.f, b0 = (top & 0xFF) / 255.f;
	float r1 = ((bottom >> 16) & 0xFF) / 255.f, g1 = ((bottom >> 8) & 0xFF) / 255.f, b1 = (bottom & 0xFF) / 255.f;
	float v0[6] = {x0, y0, r0, g0, b0, 1.f}, v1[6] = {x1, y0, r0, g0, b0, 1.f};
	float v2[6] = {x0, y1, r1, g1, b1, 1.f}, v3[6] = {x1, y1, r1, g1, b1, 1.f};

	n64_hud_recording_limit();
	hud.mode = _mode_none;
	hud.tmem_pixels = NULL;
	rdpq_sync_pipe();
	rdpq_set_mode_standard();
	rdpq_mode_combiner(RDPQ_COMBINER_SHADE);
	rdpq_mode_dithering(DITHER_SQUARE_SQUARE);
	rdpq_triangle(&TRIFMT_SHADE, v0, v1, v2);
	rdpq_triangle(&TRIFMT_SHADE, v1, v3, v2);
}

/* ---------- the carnage report's header (n64.h): Halo's own picture,
converted by tools/n64/ui.py (--carnage) from ui.map's report background, for
each display: ui/carnage320.sprite (276x27 for 320x240), carnage640 (552x27,
640x240), carnage480 (552x54, 480 lines) -- CI4, opaque, the picture over
black. Loaded when the report first draws it, only where the heap has
REPORT_HEADER_SPARE free and a REPORT_HEADER_PIECE piece (else the report
writes the header as text), and freed with the map
(n64_hud_report_header_release) */
#define REPORT_HEADER_SPARE (48 * 1024)
#define REPORT_HEADER_PIECE (16 * 1024)
static sprite_t *report_header;
static int report_header_kind = -1;
/* (the report took the pause screens' font: n64_hud_report_font) */
static int report_font;

/* the picture alone (the font stays: a display's other picture) */
static __attribute__((cold)) void report_header_free(void)
{
	if (report_header)
	{
		/* (the RDP done with it first: the map's unload, no frame lost) */
		rspq_wait();
		sprite_free(report_header);
		report_header = NULL;
	}
	report_header_kind = -1;
}

__attribute__((cold)) int n64_hud_report_header_draw(int kind, float x, float y, float scale_x)
{
	static const char *const paths[3] = {"rom:/ui/carnage320.sprite", "rom:/ui/carnage640.sprite",
		"rom:/ui/carnage480.sprite"};
	int filter = scale_x != 1.f;

	if (kind < 0 || kind > 2)
		return 0;
	if (kind != report_header_kind)
	{
		long file;

		report_header_free();
		report_header_kind = kind;
		file = n64_file_open(paths[kind]);
		if (file >= 0)
		{
			unsigned long before = n64_heap_free();

			n64_file_close(file);
			if (before >= REPORT_HEADER_SPARE && n64_heap_has(REPORT_HEADER_PIECE))
				report_header = sprite_load(paths[kind]);
			debugf("n64: report header %s %s, heap %lu B free before, %lu after\n", paths[kind] + 8,
				report_header ? "loaded" : "not loaded", before, n64_heap_free());
		}
	}
	if (!report_header)
		return 0;
	n64_hud_recording_limit();
	hud.mode = _mode_none;
	hud.tmem_pixels = NULL;
	rdpq_sync_pipe();
	rdpq_set_mode_standard();
	rdpq_mode_combiner(RDPQ_COMBINER_TEX);
	rdpq_mode_filter(filter ? FILTER_BILINEAR : FILTER_POINT);
	rdpq_sprite_blit(report_header, x, y, &(rdpq_blitparms_t){ .scale_x = scale_x, .filtering = filter });
	return 1;
}

__attribute__((cold)) void n64_hud_report_header_release(void)
{
	report_header_free();
	/* (and the font the report took: its release waits for the RDP too) */
	if (report_font)
		n64_hud_pause_font_release(0);
	report_font = 0;
}

int n64_hud_text_height(void)
{
	return hud_font ? n64_font_height(hud_font) : 8;
}

void n64_hud_blip(float x, float y, float width, float height, unsigned long color)
{
	float scale_x = width / BLIP_SIZE, scale_y = height / BLIP_SIZE;

	if (hud.dump)
		debugf("hud blip %d,%d size %d color %08lx\n", (int)x, (int)y, (int)width, color);
	if (!(color & 0xF0F0F0) || !hud.blip.buffer)
		return;
	n64_hud_recording_limit();
	set_state(_mode_blip, 0);
	rdpq_set_prim_color(over_color(color & 0xFFFFFF));
	/* what rdpq_tex_blit drew (its one strip: the dot's upload, then the
	scaled rectangle), the dot uploaded once for all the blips in a row */
	if (hud.tmem_pixels != hud.blip.buffer)
	{
		rdpq_tex_upload(TILE0, &hud.blip, NULL);
		hud.tmem_pixels = hud.blip.buffer;
		hud.tmem_s0 = hud.tmem_t0 = 0;
		hud.tmem_s1 = hud.tmem_t1 = BLIP_SIZE;
	}
	rdpq_texture_rectangle_scaled(TILE0, x - width * 0.5f, y - height * 0.5f,
		x - width * 0.5f + BLIP_SIZE * scale_x, y - height * 0.5f + BLIP_SIZE * scale_y, 0, 0, BLIP_SIZE, BLIP_SIZE);
}

/* ---------- the pause menu (n64.h): its scoreboard, and the CONTROLS and
COLOR pages, over the frame in the menu's colours, as wide as their content
needs within a room (pause_room), with Halo's small font (every row's name
measured) and the controller's buttons drawn where the text names them; the
text squeezed with the anamorphic picture as the HUD is.

Laid out in the units of the 320x240 display (a unit across and a line
down, square on the screen), whatever the display is (pause_begin): the
screens take the same share of the picture across and down at HUD
RESOLUTION STANDARD (320 across) and HIGH DETAIL (640 across), at 240 lines
and at 480, their sizes worked out from the font as the 320x240 display
shows it (pause_tw's standard). Their text keeps the display's own pixels
(half as wide on the screen at 640 across, half as high at 480 lines), and
the room that leaves goes to the spaces around it: the columns' gaps, the
padding.

The screens follow the main menu's rules: its tinted backdrop and a fuller
card (the scene shows 5 % through the card, not 14 %); its head (the title
at the left, its note at the right, a rule under them); one word for each
act; one selection style (a band in a frame); text from whole pixels; rows
never closer than a capital and 3 lines (more rows scroll). The CONTROLS and
COLOR pages open inside a card as wide as the pause card, each player's own
buttons on the foot line of the player's panel, the page's buttons on the
card's edge */

#define PAUSE_BACKDROP 0x90000818u
#define PAUSE_PANEL 0xE0001028u
/* (the players' panels inside a page's card, and their frames) */
#define PAUSE_INSET 0x60081830u
#define PAUSE_INSET_FRAME 0x906080A0u
/* (the head's rule and the headings' rule) */
#define PAUSE_RULE 0x808CC0FFu
#define PAUSE_FRAME 0xFF8CC0FFu
#define PAUSE_CHOSEN 0xA0306CB8u
#define PAUSE_HUMAN 0x40306CB8u
#define PAUSE_TEXT 0xFF8CC0FFu
#define PAUSE_BRIGHT 0xFFFFFFFFu
#define PAUSE_DIM 0xC05880B0u
#define PAUSE_TAB 0xFF00081Cu
/* (the pause screens run only while a game is paused: compiled for size) */
#define PAUSE_CODE __attribute__((cold))

static const unsigned long pause_team_colors[2] = { 0xFFD03838u, 0xFF3C6CE0u };

/* (pause_begin: the layout's middle and the anamorphic squeeze; the
display's pixels across for a unit, its lines for a line; a unit across in
whole pixels, for the upright lines) */
static float pause_middle, pause_squeeze, pause_sx;
static int pause_sy, pause_unit_px;
/* (the card's sides at its last frame: a page opened from it is as wide,
so that the menu keeps its width) */
static float pause_card_x0, pause_card_x1;
/* (the CONTROLS page's rows: shorter names than the main menu's, for a
player's panel: FIRE for its FIRE BUTTON, C SPEED for its C BUTTON SPEED) */
static const char *const pause_row_names[CONTROL_COUNT] = {"SCHEME", "CROUCH", "LOOK", "FIRE", "STICK SPEED",
	"C SPEED", "RUMBLE"};
/* (the schemes' short names, for a panel too narrow for the long ones at
the font's own width: in the order of n64_scheme_name's) */
static const char *const pause_scheme_short[N64_SCHEME_GAMECUBE + 1] = {"STANDARD", "BUMPER J.", "GOLDENEYE", "NORTH",
	"GOLDEN ST.", "D-PAD MOVE", "DUAL MOD.", "DUAL MOD. L", "DUAL CLAS.", "DUAL CLAS. L", "GAMECUBE"};

/* The pause screens' fonts: at HIGH DETAIL's 640x240, a 240-line font made
by the converter from Halo's large font (tools/n64/font240.py: a 7-line
capital, solid rows, the main menu's widths; pause640, and pause640w three
quarters as wide for the anamorphic picture, drawn without a filter); at
STANDARD (320x240) and ULTRA DETAIL (480 lines) Halo's small font, the HUD's
(it reads better there: at 320 pixels across the large font's letters are
blockier). The 240-line font (6.3 KB of the heap; pause640w 5.3 KB) is
loaded when a pause screen first needs it and freed when the pause ends
(n64_game.c) or the display no longer uses it -- the carnage report's text
too (n64_hud_report_font), freed with the map; only where the heap has
PAUSE_FONT_SPARE free and a PAUSE_FONT_PIECE piece, else the small font for
that pause. A report of more than 12 players at 320x240, whose rows would
touch in the small font (a 10-line capital), has the HUD text's face of
Halo's large font there (hud-large-320, a 7-line capital; -ws for the
anamorphic picture), in the same way. pause_small: the small font;
pause_font_pre: the font's own squeeze (3/4 for the two made for the
anamorphic picture, else 1) */
#define PAUSE_FONT_SPARE (48 * 1024)
#define PAUSE_FONT_PIECE (16 * 1024)
static struct n64_font *pause_font, *pause_small;
static int pause_font_kind = -1;
static float pause_font_pre = 1.f;

/* (a late free: the RDP has drawn every frame queued before it) */
static void pause_font_free_late(void *font)
{
	n64_font_free(font);
	debugf("n64: pause font freed, heap %lu B free\n", n64_heap_free());
}

void n64_hud_pause_font_release(int late)
{
	/* (the frames still queued may read its atlas. With late, at the
	pause's end, it is freed when the RDP has drawn them, the CPU not
	waiting: the callback frees this font, never one loaded after it.
	Without, the CPU waits for the RDP first (rspq_wait): at a display
	change while paused, so that the other font has its room, and before
	the menu, where a stall costs no frame of the game) */
	if (pause_font && late)
		rdpq_call_deferred(pause_font_free_late, pause_font);
	else if (pause_font)
	{
		rspq_wait();
		n64_font_free(pause_font);
	}
	pause_font = NULL;
	pause_font_kind = -1;
}

static PAUSE_CODE __attribute__((noinline)) void pause_font_in(int many)
{
	static const char *const names[4] = {"pause640", "pause640w", "hud-large-320", "hud-large-320-ws"};
	float squeeze = n64_render_hud_squeeze();
	int kind = (n64_render_screen_width() < 640 ? 2 : 0) + (squeeze < 1.f ? 1 : 0);

	if (!hud_font_loaded)
	{
		hud_font = n64_font_load("small");
		hud_font_loaded = 1;
	}
	pause_small = hud_font;
	pause_font_pre = 1.f;
	if (!hud_font || (kind >= 2 && !many) || n64_render_screen_height() >= 480)
	{
		n64_hud_pause_font_release(0);
		return;
	}
	if (kind != pause_font_kind)
	{
		unsigned long before = n64_heap_free();

		n64_hud_pause_font_release(0);
		if (!(before >= PAUSE_FONT_SPARE && n64_heap_has(PAUSE_FONT_PIECE)) && n64_hud_give_back_spare())
			before = n64_heap_free();
		if (before >= PAUSE_FONT_SPARE && n64_heap_has(PAUSE_FONT_PIECE))
			pause_font = n64_font_load(names[kind]);
		pause_font_kind = kind;
		debugf("n64: pause font %s %s, heap %lu B free before, %lu after\n", names[kind], pause_font ? "loaded" :
			"not loaded", before, n64_heap_free());
	}
	if (!pause_font)
		return;
	hud_font = pause_font;
	pause_font_pre = kind & 1 ? squeeze : 1.f;
	n64_icon_font_squeeze = pause_font_pre;
}

/* after a pause screen: the HUD's font again */
static PAUSE_CODE void pause_font_out(void)
{
	hud_font = pause_small;
	pause_font_pre = 1.f;
	n64_icon_font_squeeze = 1.f;
}

/* the carnage report's font (n64.h): the pause screens' (pause_font_in),
kept until the report's header goes (n64_hud_report_header_release) */
__attribute__((cold)) float n64_hud_report_font(int on)
{
	if (!on)
	{
		pause_font_out();
		return 1.f;
	}
	pause_font_in(on > 1);
	report_font = 1;
	return pause_font_pre;
}

/* the display's pixels from its left for x units from the layout's left */
static float pause_x(float x)
{
	return (pause_middle + (x - pause_middle) * pause_squeeze) * pause_sx;
}

/* n pixels across on the display in units (more with the anamorphic
squeeze): an upright line or a gap of whole pixels, which the squeeze would
make three quarters of a pixel, often none */
static float pause_px(int n)
{
	return n / (pause_sx * pause_squeeze);
}

/* (hot for size, not speed: it runs only while a game is paused, but its
callers are cold, and without it GCC made out-of-line copies of libdragon's
inline rdpq calls for it, 488 bytes more) */
static __attribute__((hot)) void pause_fill(float x0, float y0, float x1, float y1, unsigned long argb)
{
	rdpq_sync_pipe();
	rdpq_set_mode_standard();
	rdpq_mode_combiner(RDPQ_COMBINER_FLAT);
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_set_prim_color(RGBA32((argb >> 16) & 0xFF, (argb >> 8) & 0xFF, argb & 0xFF, argb >> 24));
	rdpq_fill_rectangle(x0, y0, x1, y1);
}

/* a box, x0 to x1 in units, y0 to y1 in lines */
static void pause_box(float x0, int y0, float x1, int y1, unsigned long argb)
{
	pause_fill(pause_x(x0), y0 * pause_sy, pause_x(x1), y1 * pause_sy, argb);
}

/* a frame's four sides (not overlapping: they are blended), each a line
thick, the upright ones a unit's whole pixels */
static void pause_frame(float x0, int y0, float x1, int y1, unsigned long argb)
{
	float w = pause_px(pause_unit_px);

	pause_box(x0, y0, x1, y0 + 1, argb);
	pause_box(x0, y1 - 1, x1, y1, argb);
	pause_box(x0, y0 + 1, x0 + w, y1 - 1, argb);
	pause_box(x1 - w, y0 + 1, x1, y1 - 1, argb);
}

enum { PAUSE_LEFT, PAUSE_RIGHT, PAUSE_CENTRE };

/* a text's width in units: on this display (in its pixels, the font's own
squeeze undone), or with standard as the 320x240 display shows it in the
small font (what the screens' sizes are worked out from: the same at every
HUD RESOLUTION, whichever font draws) */
static float pause_tw(const char *text, int standard)
{
	if (standard)
		return n64_text_width(pause_small ? pause_small : hud_font, text);
	return n64_text_width(hud_font, text) / (pause_sx * pause_font_pre);
}

/* the display's line for a baseline at y: the capitals where the 320x240
display has them (centred there at 480 lines, where they are half as high
on the screen) */
static int pause_base(int y)
{
	int cap = n64_font_cap_height(hud_font);

	return y * pause_sy - (cap * pause_sy - cap) / 2;
}

/* text from x, ending at x or about x; y its baseline; scale: narrower
across (1: the font's own width). From a whole pixel of the display (as the
main menu's text): a glyph started between two pixels is sampled across
both, and its upright strokes go soft */
static void pause_text_scaled(float x, int y, int align, unsigned long color, const char *text, float scale)
{
	float width = pause_tw(text, 0) * scale;

	if (align == PAUSE_RIGHT)
		x -= width;
	else if (align == PAUSE_CENTRE)
		x -= width * 0.5f;
	n64_text_draw_scaled(hud_font, floorf(pause_x(x) + 0.5f), pause_base(y), color, text,
		pause_squeeze * scale / pause_font_pre);
}

/* Condense a long preset name inside its own column, using the same font. */
static void pause_text_fit(float x, int y, int align, unsigned long color, const char *text, float maximum)
{
	float width = pause_tw(text, 0);

	pause_text_scaled(x, y, align, color, text, width > maximum && width > 0.f ? maximum / width : 1.f);
}

/* a colour's swatch, w units by h lines at x (its left), its top at y:
framed, so that a dark colour shows on the panel */
static PAUSE_CODE void pause_swatch(float x, int y, float w, int h, unsigned long argb)
{
	float side = pause_px(pause_unit_px);

	pause_box(x - side, y - 1, x + w + side, y + h + 1, PAUSE_TEXT);
	pause_box(x, y, x + w, y + h, 0xFF000000u | argb);
}

/* a scroll bar down a box's right side, a unit in from its frame (x1: the
frame's outer edge; the frame's side, the gap and the bar whole pixels on
the display): a dim track, 2 units wide, and a white thumb over the part
shown (first and shown of count) */
#define PAUSE_BAR_LEFT(x1) ((x1) - pause_px(4 * pause_unit_px))

static PAUSE_CODE void pause_scroll_bar(float x1, int y, int length, int first, int shown, int count)
{
	float x = PAUSE_BAR_LEFT(x1), w = pause_px(2 * pause_unit_px);

	pause_box(x, y, x + w, y + length, PAUSE_DIM);
	pause_box(x, y + length * first / count, x + w, y + length * (first + shown) / count, PAUSE_BRIGHT);
}

/* The room the pause screens may fill (they are as wide and as tall as
their content needs, within it), in units across (the anamorphic picture
squeezes them about the middle: the room is widened by as much, to its
wider screen's), lines down: the share of the picture that the largest HUD
INSET leaves (Settings, for a television's overscan: 20 of the 320x240
display's pixels on every side), a sixteenth of the width in from either
side, a twelfth of the height from the top and the bottom, or the inset
where it is further in; with FPS COUNTER on, below its lines (n64_render.c
draws them after the pause screen). With the anamorphic picture (squeeze
under 1; with hud, as the screens have it), across no further than the
HUD's elements reach, from the motion tracker to the weapon
panel, with HUD INSET and the views as they are (n64_hud_elements_window),
centred: the nearer of the two sets it; with one view (hud 2, the screens)
PAUSE_ONE_VIEW_ACROSS of that, inside the elements: one view's card, with
its few columns, reads better with less empty room around its table */
#define PAUSE_ONE_VIEW_ACROSS 0.91f
struct pause_room
{
	float x0, x1;
	int y0, y1;
};

static PAUSE_CODE void pause_room_at(struct pause_room *room, float squeeze, int hud)
{
	int inset = n64_hud_inset();
	int across = MAX(320 / 16, inset), down = MAX(240 / 12, inset), views;
	float left, right;

	room->x0 = pause_middle - (pause_middle - across) / squeeze;
	room->x1 = pause_middle + (pause_middle - across) / squeeze;
	room->y0 = MAX(down, (n64_render_counter_bottom() + pause_sy - 1) / pause_sy);
	room->y1 = 240 - down;
	if (hud && squeeze < 1.f && (views = n64_hud_elements_window(squeeze, &left, &right)) > 0)
	{
		float half = MIN(pause_middle - left, right - pause_middle) / squeeze * (hud > 1 && views == 1 ?
			PAUSE_ONE_VIEW_ACROSS : 1.f);

		room->x0 = MAX(room->x0, pause_middle - half);
		room->x1 = MIN(room->x1, pause_middle + half);
	}
}

static PAUSE_CODE void pause_room(struct pause_room *room)
{
	pause_room_at(room, pause_squeeze, 2);
}

/* a pause screen's start: the layout for the display (the units of the
320x240 display, squeezed with the anamorphic picture), the line between
two views left out of the frame, the game behind darkened (the whole
picture, wide or not) */
static PAUSE_CODE void pause_begin(void)
{
	int width = n64_render_screen_width(), height = n64_render_screen_height();

	if (!hud_font_loaded)
	{
		hud_font = n64_font_load("small");
		hud_font_loaded = 1;
	}
	hud.mode = _mode_none;
	hud.tmem_pixels = NULL;
	pause_middle = 160.f;
	pause_squeeze = n64_render_hud_squeeze();
	pause_sx = width / 320.f;
	pause_sy = height >= 480 ? 2 : 1;
	pause_unit_px = MAX(1, (int)(pause_sx + 0.5f));
	n64_render_pause_covers();
	rdpq_sync_pipe();
	rdpq_set_scissor(0, 0, width, height);
	pause_fill(0, 0, width, height, PAUSE_BACKDROP);
}

/* the prompts' buttons (n64_icons.c n64_icon_round: A a blue round
button, B a green one, START a red one with round ends, its name on it in
white): PAUSE_START_HEIGHT lines high */
#define PAUSE_START_HEIGHT(cap) ((cap) + 4)

PAUSE_CODE float n64_hud_button(float x, int y, int top, int bottom, const char *label, float alpha, int draw)
{
	unsigned long argb = label[0] == 'A' ? N64_ICON_A_COLOR : label[0] == 'B' ? N64_ICON_B_COLOR :
		N64_ICON_START_COLOR;
	unsigned long a = (unsigned long)(255.f * MAX(0.f, MIN(alpha, 1.f))) << 24;
	float squeeze = n64_render_hud_squeeze(), wide = n64_render_screen_width() * 0.75f / n64_render_screen_height();
	int cap, margin, across;

	if (!hud_font)
		return 0.f;
	cap = n64_font_cap_height(hud_font);
	margin = MAX(0, MIN(2, MIN(y - cap - top, bottom - y)));
	/* (each end's radius across, rounded once to whole pixels, round on the
	screen) */
	across = (int)((cap + 2 * margin) * 0.5f * wide * squeeze + 0.5f);
	if (!draw)
		return (label[1] ? n64_text_width(hud_font, label) * squeeze : 0.f) + 2 * across;
	n64_hud_recording_limit();
	hud.mode = _mode_none;
	hud.tmem_pixels = NULL;
	return n64_icon_round(hud_font, x, y - cap - margin, cap + 2 * margin, across, label, squeeze, (argb & 0xFFFFFFu) | a,
		0xFFFFFFu | a);
}

/* a line of text with the controller's buttons in it (N64_ICON_*,
n64_icons.c): its text scale times the font's width, its buttons g of the
display's lines high (centred on the capitals) and square on the screen.
Its width in units (with standard, as the 320x240 display shows it); with
draw, drawn from x, its baseline at y */
static PAUSE_CODE float pause_line(float x, int y, unsigned long color, const char *text, float scale, int g, int draw,
	int standard)
{
	char part[48];
	/* (the display's pixels across for a line, the squeeze; a unit's pixels
	across) */
	float from = x, px = standard ? 1.f : pause_sx / pause_sy, squeeze = standard ? 1.f : pause_squeeze;
	float unit = standard ? 1.f : pause_sx * pause_squeeze;
	int top = pause_base(y) - (n64_font_cap_height(hud_font) + g) / 2, n;

	while (*text)
	{
		if (N64_IS_ICON(*text))
		{
			x += n64_icon_draw(hud_font, (unsigned char)*text++, pause_x(x), top, g, px, squeeze, 1.f, draw) / unit;
			continue;
		}
		for (n = 0; text[n] && !N64_IS_ICON(text[n]) && n < (int)sizeof(part) - 1; n++)
			part[n] = text[n];
		part[n] = 0;
		text += n;
		if (draw)
			pause_text_scaled(x, y, PAUSE_LEFT, color, part, scale);
		x += pause_tw(part, standard) * scale;
	}
	return x - from;
}

/* the line from x, or ending at x, or centred on it (align); its text
narrower where the line would be wider than maximum (its buttons keep their
size) */
static PAUSE_CODE void pause_line_fit(float x, int y, int align, unsigned long color, const char *text, float maximum,
	int g)
{
	float buttons = pause_line(0.f, 0, 0, text, 0.f, g, 0, 0), words = pause_line(0.f, 0, 0, text, 1.f, g, 0, 0) - buttons;
	float scale = buttons + words > maximum && words > 0.f ? MAX(0.f, maximum - buttons) / words : 1.f;

	if (align == PAUSE_RIGHT)
		x -= buttons + words * scale;
	else if (align == PAUSE_CENTRE)
		x -= (buttons + words * scale) * 0.5f;
	pause_line(x, y, color, text, scale, g, 1, 0);
}

/* the prompts under a screen: each a button and what it does (START TO
RESUME: the Start button, then TO RESUME), on a tab centred on x, its top at
ty, opaque over what is under it, no wider than room (the text narrower
where it must be); the tab PAUSE_TAB_HEIGHT lines high. The buttons extend
two of the display's lines above and two below the capitals, their ends
round on the screen, centred down the tab */
struct pause_prompt
{
	const char *button, *does;
	unsigned long argb;
};

#define PAUSE_TAB_HEIGHT(cap) (PAUSE_START_HEIGHT(cap) + 7)

/* (the pages': B BACK, START TO RESUME, on their card's edge; what A and
the D-pad do is each player's, on the foot line of the player's panel) */
static const struct pause_prompt pause_back[2] = {{"B", " BACK", N64_ICON_B_COLOR},
	{"START", " TO RESUME", N64_ICON_START_COLOR}};

/* a button's end's radius across in the display's pixels (rounded once to
whole pixels), for a button h of its lines high: round on the screen */
static int pause_button_across(int h)
{
	return (int)(h * 0.5f * pause_sx / pause_sy + 0.5f);
}

/* the room the prompts want at the font's own width, in units (with
standard, as the 320x240 display shows them; text: their text's part) */
static PAUSE_CODE float pause_prompts_need(const struct pause_prompt *prompts, int count, int standard, float *text)
{
	int h = PAUSE_START_HEIGHT(n64_font_cap_height(standard && pause_small ? pause_small : hud_font)), i;
	float across = standard ? (int)(h * 0.5f + 0.5f) : pause_button_across(h) / pause_sx;

	*text = (count - 1) * pause_tw("  ", standard);
	for (i = 0; i < count; i++)
		*text += (prompts[i].button[1] ? pause_tw(prompts[i].button, standard) : 0.f) + pause_tw(prompts[i].does, standard);
	return 2 * across * count + *text + 2 * 6;
}

static PAUSE_CODE void pause_prompts(const struct pause_prompt *prompts, int count, float x, int ty, float room)
{
	int cap = n64_font_cap_height(hud_font), h = PAUSE_START_HEIGHT(cap), across = pause_button_across(h), i;
	int top = ty * pause_sy + (PAUSE_TAB_HEIGHT(cap) * pause_sy - h + 1) / 2, y = top + (h - cap) / 2 + cap;
	float space = pause_tw("  ", 0), text, scale = 1.f, w, ends = 2.f * across / pause_sx * count;

	if (pause_prompts_need(prompts, count, 0, &text) > room)
		scale = MAX(0.5f, (room - 2 * 6 - ends) / text);
	w = ends + text * scale;
	pause_box(x - w * 0.5f - 6, ty, x + w * 0.5f + 6, ty + PAUSE_TAB_HEIGHT(cap), PAUSE_TAB);
	pause_frame(x - w * 0.5f - 6, ty, x + w * 0.5f + 6, ty + PAUSE_TAB_HEIGHT(cap), PAUSE_FRAME);
	x -= w * 0.5f;
	for (i = 0; i < count; i++)
	{
		float bw = n64_icon_round(hud_font, pause_x(x), top, h, across * pause_squeeze, prompts[i].button,
			pause_squeeze * scale / pause_font_pre, prompts[i].argb, PAUSE_BRIGHT) / (pause_sx * pause_squeeze);

		n64_text_draw_scaled(hud_font, floorf(pause_x(x + bw) + 0.5f), y, PAUSE_DIM, prompts[i].does,
			pause_squeeze * scale / pause_font_pre);
		x += bw + (pause_tw(prompts[i].does, 0) + space) * scale;
	}
}

/* the panels' foot lines: what a player's D-pad (or stick) does on the
page, on the player's own panel (A changes a row's value too) */
#define PAUSE_FOOT_CONTROLS N64_TEXT_DPAD_UP_DOWN " ROW  " N64_TEXT_DPAD_LEFT_RIGHT " CHANGE"
#define PAUSE_FOOT_COLOR N64_TEXT_DPAD_LEFT_RIGHT " CHANGE"

/* the padding between a box's frame and its text, down and as much across
(units and lines are square on the screen): where the room allows, a
capital's height and three fifths (PAUSE_PAD_MOST: UI design guides put
about that between a box's edge and its text, and Halo's own menus a little
more); where it is tighter, less, down to a capital's height (PAUSE_PAD:
there the rows come closer first), then down to 6 units. The rows' pitch
(PAUSE_PITCH): the main menu's, 13 lines of 240 (11 at 3 or 4 players,
where the panels are half as tall), at least a capital and 4 lines; where
the room is lower, closer, down to a capital and 3 lines (PAUSE_PITCH_LEAST);
then fewer rows shown, scrolled */
#define PAUSE_PAD_LEAST 6
#define PAUSE_PAD(cap) MAX((cap), PAUSE_PAD_LEAST)
#define PAUSE_PAD_MOST(cap) MAX((cap) * 8 / 5, PAUSE_PAD_LEAST)
#define PAUSE_PITCH(cap) MAX((cap) + 4, n64_gamepad_players > 2 ? 11 : 13)
#define PAUSE_PITCH_LEAST(cap) ((cap) + 3)

/* A row's band (the chosen row's: framed, the menu's one selection style):
around the row whose capitals' top is at y, as many lines above the
capitals as below them, (pitch - cap) / 2 each (PAUSE_BAND_MARGIN, whole
lines: the text centred down the band to the line, at 240 lines and at
480, with either font), from x0 to x1. A band stays inside its row's pitch
(a pitch's odd line is under the band), and no band comes nearer than
PAUSE_CLEAR lines to anything else on the screen: the rows start that far
under a heading or a rule, and a panel's foot line, the options and the
card's notice start that far under the last row's pitch */
#define PAUSE_BAND_MARGIN(pitch, cap) (((pitch) - (cap)) / 2)
#define PAUSE_CLEAR 3

static PAUSE_CODE void pause_band(float x0, int y, float x1, int pitch, unsigned long argb, int framed)
{
	int cap = n64_font_cap_height(hud_font), m = PAUSE_BAND_MARGIN(pitch, cap);

	pause_box(x0, y - m, x1, y + cap + m, argb);
	if (framed)
		pause_frame(x0, y - m, x1, y + cap + m, PAUSE_FRAME);
}

/* a panel's foot line (its buttons a line above the capitals and a line
under them), and its height */
#define PAUSE_FOOT(cap) ((cap) + 2)

/* a CONTROLS or COLOR panel's content across, in units (with standard, as
the 320x240 display shows it): its rows' widest name and widest value (the
longest scheme name, which may be three quarters as wide: the longest are
rare two-controller schemes, which have short names) 8 units apart (4 units
more beside a scroll bar, at 3 or 4 players), its heading, its foot line */
static PAUSE_CODE float pause_panel_need(int standard)
{
	static const char *const more[2] = {"C-STICK", "2ND PAD"};
	float name = 0.f, value = 0.f;
	int i;

	for (i = 0; i < CONTROL_COUNT + 2; i++)
		name = MAX(name, pause_tw(i < CONTROL_COUNT ? pause_row_names[i] : more[i - CONTROL_COUNT], standard));
	/* (as text: D-PAD MOVE's button is narrower than its name) */
	for (i = 0; i <= N64_SCHEME_GAMECUBE; i++)
		value = MAX(value, pause_tw(n64_scheme_name(i), standard));
	name = MAX(8 + name + (int)(value * 0.75f) + (n64_gamepad_players > 2 ? 4 : 0), pause_tw("PLAYER 1  -  PORT 1",
		standard));
	return MAX(name, pause_line(0.f, 0, 0, PAUSE_FOOT_CONTROLS, 1.f, PAUSE_FOOT(n64_font_cap_height(standard &&
		pause_small ? pause_small : hud_font)) & ~1, 0, standard));
}

/* how wide the CONTROLS and COLOR pages want the menu, as the 320x240
display shows them (pad: the card's padding across; their panels' is half
as much where two stand side by side, but at least 4 units): their panels
(two side by side for 2 to 4 players), 8 units apart; the notice on its
tab */
static PAUSE_CODE float pause_pages_need(int pad)
{
	int columns = n64_gamepad_players > 1 ? 2 : 1;
	float panel = pause_panel_need(1) + 2 * MAX(4, pad / columns), text;

	panel = columns * (panel + 8) - 8;
	return MAX(panel, pause_prompts_need(pause_back, 2, 1, &text) + 1);
}

/* the card's width in a room room units wide: as wide as its content
(content: its widest line's) and the CONTROLS and COLOR pages need with its
padding across (*across: PAUSE_PAD_MOST where the room allows, less where
it does not, down to its least; from the small font's capital, as the
content's widths: the card as wide in either font), at most the room */
static PAUSE_CODE float pause_card_across(float content, float room, int *across)
{
	float need;

	for (*across = PAUSE_PAD_MOST(n64_font_cap_height(pause_small ? pause_small : hud_font));; (*across)--)
	{
		need = MAX(content + 2 * *across, pause_pages_need(*across));
		if (need <= room || *across <= PAUSE_PAD_LEAST)
			break;
	}
	return MIN(need, room);
}

/* a card's head (the main menu's page head): its title at the left,
bright, and its note at the right, dim, their capitals' top at y, a rule
under them 2 lines down; the head's height (to under the rule) */
#define PAUSE_HEAD(cap) ((cap) + 2 + 1)

static PAUSE_CODE void pause_head(float x0, float x1, int y, const char *title, const char *note)
{
	int cap = n64_font_cap_height(hud_font);
	float room = x1 - x0, title_w = MIN(pause_tw(title, 0), note ? room * 0.5f : room);

	pause_text_fit(x0, y + cap, PAUSE_LEFT, PAUSE_BRIGHT, title, note ? room * 0.5f : room);
	if (note)
		pause_text_fit(x1, y + cap, PAUSE_RIGHT, PAUSE_DIM | 0xFF000000u, note, room - title_w - 12);
	pause_box(x0, y + cap + 2, x1, y + cap + 3, PAUSE_RULE);
}

/* the scoreboard's columns' widths in units (w: the name, the score, the
kills, the deaths), each its widest text's, with its heading: on this
display, or with standard as the 320x240 display shows them in the small
font */
static PAUSE_CODE void pause_columns(const struct n64_pause_screen *screen, int rows, int standard, float *w)
{
	static const char *const headings[4] = {"NAME", "SCORE", "KILLS", "DEATHS"};
	char number[12];
	int i;

	for (i = 0; i < 4; i++)
		w[i] = pause_tw(headings[i], standard);
	for (i = 0; i < rows; i++)
	{
		const struct n64_score_row *row = &screen->rows[i];

		w[0] = MAX(w[0], pause_tw(row->name, standard));
		w[1] = MAX(w[1], pause_tw(row->score, standard));
		snprintf(number, sizeof(number), "%d", row->kills);
		w[2] = MAX(w[2], pause_tw(number, standard));
		snprintf(number, sizeof(number), "%d", row->deaths);
		w[3] = MAX(w[3], pause_tw(number, standard));
	}
}

static PAUSE_CODE int pause_card(const struct n64_pause_screen *screen)
{
	const int gap = 8;
	int pad, across, rows = screen->row_count, cap, pitch, fixed, avail, shown, first, mine, total, inner;
	int marker, swatch;
	int box_height, footer, hang, top, y, i, button_pad, rows_top;
	/* (Color between Controls and Main Menu: three options, else two) */
	int options = N64_PLAYER_COLOURS && screen->options > 2 ? 3 : 2;
	float x0, x1, left, name_x, score_x, kills_x, deaths_x, spacing, fit, text, content, need, place, room_for;
	/* (the columns' widths on this display, and as the 320x240 display
	shows them in the small font: the card's size) */
	float w[4], standard[4], button_width;
	struct pause_room room;
	char number[12];

	pause_begin();
	pause_room(&room);
	if (rows > N64_SCORE_ROWS)
		rows = N64_SCORE_ROWS;

	/* the columns at least as wide as their widest text: the names (the
	colour shows on the swatch before each), the numbers under their
	headings */
	cap = n64_font_cap_height(hud_font);
	pause_columns(screen, rows, 0, w);
	pause_columns(screen, rows, 1, standard);
	/* (each row's swatch a capital high on the display and square on the
	screen, 3 units before its name) */
	swatch = cap / pause_sy;
	marker = swatch + 3;
	text = marker + w[0] + w[1] + w[2] + w[3];
	/* the card as wide as its content needs, as the 320x240 display shows
	it in the small font, not as the room is (content spread wider reads
	worse): its columns 16 units apart, its options side by side, its head
	(the title and its note on one line, 24 units apart at least), with the
	padding either side, and what the CONTROLS and COLOR pages need (they
	open as wide as the card: the menu keeps its width); with WIDESCREEN as
	wide on the screen as without it. Never wider than the room: there the
	padding narrower, down to its least, then the columns' gaps, down to 8
	units, then the text */
	button_width = pause_tw("MAIN MENU", 1);
	content = MAX(n64_font_cap_height(pause_small) + 3 + standard[0] + standard[1] + standard[2] + standard[3] + 3 * 16,
		options * (button_width + 2 * 6) + (options - 1) * gap);
	content = MAX(content, pause_tw(screen->title, 1) + pause_tw(screen->note ? screen->note : "", 1) + 24);
	/* Without the anamorphic picture, narrower by the share that the HUD's
	elements take off the card with it (pause_room), for the same content:
	the menu narrowed alike in either picture */
	if (pause_squeeze == 1.f)
	{
		struct pause_room wide;
		float width, unbounded;

		pause_room_at(&wide, 0.75f, 0);
		unbounded = pause_card_across(content, wide.x1 - wide.x0, &across);
		pause_room_at(&wide, 0.75f, 1);
		width = pause_card_across(content, room.x1 - room.x0, &across) *
			pause_card_across(content, wide.x1 - wide.x0, &across) / unbounded;
		room.x0 = pause_middle - width * 0.5f;
		room.x1 = pause_middle + width * 0.5f;
	}
	need = pause_card_across(content, room.x1 - room.x0, &across);
	inner = (int)need - 2 * across;
	x0 = pause_card_x0 = pause_middle - inner * 0.5f - across;
	x1 = pause_card_x1 = pause_middle + inner * 0.5f + across;
	/* (every option in a place of its own, as the 320x240 display has them,
	their margins narrower where the room is narrow: with 2 units each, the
	three fit in the narrowest room, 320 across; the chosen one's box the
	display's text and those margins) */
	for (button_pad = 6; button_pad > 2 && options * (button_width + 2 * button_pad) + (options - 1) * gap > inner;
		button_pad--)
		;
	place = button_width + 2 * button_pad;

	/* from the top, under the padding: the head (the title and its note
	over a rule), 2 lines under it the columns' headings over a rule, the
	rows PAUSE_CLEAR lines under that, the options PAUSE_CLEAR lines under
	the last row's pitch, and under them, the padding and 2 lines apart,
	START TO RESUME on a tab over the bottom frame line (footer: its upper
	part; hang: its lower half, below the card). The card as tall as that
	needs (the room's height is only the limit): the rows PAUSE_PITCH apart,
	the padding PAUSE_PAD_MOST; where the room is lower, the padding less,
	down to PAUSE_PAD, then the rows closer, down to PAUSE_PITCH_LEAST, then
	the padding less, down to its least; where they still don't fit, as many
	as do, and a bar beside them (and the lines they leave back to the
	padding, up to PAUSE_PAD), at the widest pitch that shows as many. An
	option's box: its text centred, 3 lines above the capitals and 3 under
	them */
	hang = (PAUSE_START_HEIGHT(cap) + 1) / 2 + 3;
	footer = 2 + PAUSE_TAB_HEIGHT(cap) - hang;
	box_height = cap + 6;
	avail = room.y1 - room.y0;
	for (pitch = PAUSE_PITCH(cap), pad = PAUSE_PAD_MOST(cap);;)
	{
		fixed = pad + PAUSE_HEAD(cap) + 2 + cap + 2 + 1 + 2 * PAUSE_CLEAR + box_height + pad + footer;
		if (fixed + rows * pitch + hang <= avail)
			break;
		if (pad > PAUSE_PAD(cap))
			pad--;
		else if (pitch > PAUSE_PITCH_LEAST(cap))
			pitch--;
		else if (pad > PAUSE_PAD_LEAST)
			pad--;
		else
			break;
	}
	shown = rows;
	if (fixed + rows * pitch + hang > avail)
	{
		int more, p, fit;

		/* (as many rows as fit, at the widest pitch that shows as many) */
		for (shown = 0, p = PAUSE_PITCH(cap); p >= PAUSE_PITCH_LEAST(cap); p--)
		{
			fit = (avail - fixed - hang) / p;
			if (fit > shown)
				shown = fit, pitch = p;
		}
		shown = MIN(rows, MAX(1, shown));
		/* (the lines that the rows shown leave, back to the padding) */
		more = MAX(0, MIN(PAUSE_PAD(cap) - pad, (avail - fixed - shown * pitch - hang) / 2));
		pad += more;
		fixed += 2 * more;
	}
	/* the table, in the display's text, centred, its columns' gaps the
	card's room for them, at most so far apart that the table is 1.6 times
	as wide as at 16 units (Halo's own score table moves its tab stops out
	about as far in a view wider than 320: game_engine.c,
	rasterize_in_game_score_draw_line); the room left over its padding (on
	a display 640 across the text is half as wide on the screen). Beside a
	scroll bar, its numbers end at least 2 units before it */
	room_for = shown < rows ? MIN((float)inner, 2.f * (PAUSE_BAR_LEFT(x1) - 2 - pause_middle)) : inner;
	/* (beside the table at least the padding above and below it: the
	columns' gaps give way first, down to 16 units, then that padding) */
	room_for = MIN(room_for, MAX(x1 - x0 - 2 * pad, text + 3 * 16));
	fit = 1.f;
	spacing = (room_for - text) / 3.f;
	if (spacing < gap)
	{
		spacing = gap;
		fit = (room_for - marker - 3 * gap) / (text - marker);
	}
	spacing = MIN(spacing, ((text + 3 * 16) * 1.6f - text) / 3.f);
	left = pause_middle - (marker + (text - marker) * fit + 3 * spacing) * 0.5f;
	name_x = left + marker;
	score_x = name_x + (w[0] + w[1]) * fit + spacing;
	kills_x = score_x + w[2] * fit + spacing;
	deaths_x = kills_x + w[3] * fit + spacing;
	/* (the first row shown: the game's scroll, counted from the row of the
	first player on a controller (the first row without one), so that the
	view follows that player as an online game's rows re-sort; at the start,
	as far down as shows that row. Kept in range and written back; left at
	the start until there are rows, as an online game's scores may come
	later) */
	for (mine = i = 0; i < rows; i++)
		if (screen->rows[i].human)
		{
			mine = i;
			break;
		}
	first = *screen->row_scroll == N64_PAUSE_ROW_START ? mine - shown + 1 : mine + *screen->row_scroll;
	first = MAX(0, MIN(first, rows - shown));
	if (rows)
		*screen->row_scroll = first - mine;
	total = fixed + shown * pitch;
	top = room.y0 + MAX(0, (avail - total - hang) / 2);
	pause_box(x0, top, x1, top + total, PAUSE_PANEL);
	pause_frame(x0, top, x1, top + total, PAUSE_FRAME);
	y = top + pad;
	pause_head(x0 + across, x1 - across, y, screen->title, screen->note);
	y += PAUSE_HEAD(cap) + 2;

	pause_text_scaled(name_x, y + cap, PAUSE_LEFT, PAUSE_DIM, "NAME", fit);
	pause_text_scaled(score_x, y + cap, PAUSE_RIGHT, PAUSE_DIM, "SCORE", fit);
	pause_text_scaled(kills_x, y + cap, PAUSE_RIGHT, PAUSE_DIM, "KILLS", fit);
	pause_text_scaled(deaths_x, y + cap, PAUSE_RIGHT, PAUSE_DIM, "DEATHS", fit);
	y += cap + 2;
	pause_box(left, y, deaths_x, y + 1, PAUSE_RULE);
	rows_top = y + 1 + PAUSE_CLEAR;

	/* (the bar in the card's right margin, beside the rows shown; the
	players' bands then a unit clear of it) */
	if (shown < rows)
		pause_scroll_bar(x1, rows_top, shown * pitch, first, shown, rows);
	for (i = first; i < first + shown; i++)
	{
		const struct n64_score_row *row = &screen->rows[i];
		unsigned long color = row->human ? PAUSE_BRIGHT : PAUSE_TEXT;
		/* (the row's capitals centred down its band) */
		int ry = rows_top + (i - first) * pitch + PAUSE_BAND_MARGIN(pitch, cap);
		/* (the swatch centred on the capitals' place) */
		int sy = ry + (cap - swatch) / 2;

		/* (the players on the controllers on a band of their own) */
		if (row->human)
			pause_band(left - 2, ry, shown < rows ? MIN(deaths_x + 2, PAUSE_BAR_LEFT(x1) - pause_px(pause_unit_px)) :
				deaths_x + 2, pitch, PAUSE_HUMAN, 0);
		if (row->team >= 0)
			pause_box(left, sy, left + swatch, sy + swatch, pause_team_colors[row->team & 1]);
		/* (without teams, the Spartan's colour in the team's place; no name
		of either colour after the player's: the swatch shows it) */
		else if (N64_PLAYER_COLOURS && row->colour)
			pause_swatch(left, sy, swatch, swatch, n64_colour_shade((unsigned long)n64_profile_color_table[row->colour - 1],
				row->shade));
		pause_text_scaled(name_x, ry + cap, PAUSE_LEFT, color, row->name, fit);
		pause_text_scaled(score_x, ry + cap, PAUSE_RIGHT, color, row->score, fit);
		snprintf(number, sizeof(number), "%d", row->kills);
		pause_text_scaled(kills_x, ry + cap, PAUSE_RIGHT, color, number, fit);
		snprintf(number, sizeof(number), "%d", row->deaths);
		pause_text_scaled(deaths_x, ry + cap, PAUSE_RIGHT, color, number, fit);
	}
	y = rows_top + shown * pitch + PAUSE_CLEAR;

	/* The native blue buttons now expose Controls without leaving the match. */
	{
		/* (every option in a place of its own, centred, the row no wider
		than the table: the places narrower, and an option wider than its
		place less 2 units either side drawn narrower, as the table's text
		-- at HUD RESOLUTION standard in the narrowest cards) */
		float from, box;

		place = MIN(place, (deaths_x - left - (options - 1) * gap) / options);
		from = pause_middle - (options * place + (options - 1) * gap) * 0.5f;
		box = MIN(place, pause_tw("MAIN MENU", 0) + 2 * button_pad);

		for (i = 0; i < options; i++)
		{
			float bx = from + i * (place + gap) + place * 0.5f;

			if (screen->selected == i)
			{
				pause_box(bx - box * 0.5f, y, bx + box * 0.5f, y + box_height, PAUSE_CHOSEN);
				pause_frame(bx - box * 0.5f, y, bx + box * 0.5f, y + box_height, PAUSE_FRAME);
			}
			pause_text_fit(bx, y + (box_height + cap) / 2, PAUSE_CENTRE, screen->selected == i ? PAUSE_BRIGHT : PAUSE_TEXT,
				i == options - 1 ? "MAIN MENU" : i ? "COLOR" : "CONTROLS", place - 4);
		}
	}
	/* START TO RESUME on its tab: centred, its text on the frame line's
	middle, opaque over the line */
	{
		static const struct pause_prompt resume = {"START", " TO RESUME", N64_ICON_START_COLOR};

		pause_prompts(&resume, 1, pause_middle, y + box_height + pad + 2, x1 - x0);
	}
	hud.tmem_pixels = NULL;
	return rows - shown;
}

/* a CONTROLS row's name (*name) and value (in text where it is made up;
short: the scheme's short name), *unused for a look speed that does nothing
in the player's scheme (drawn dim) */
static PAUSE_CODE const char *pause_row_text(int port, int r, int short_scheme, const char **name, char *text, int size,
	int *unused)
{
	const struct n64_controls *controls = &n64_controls[port];
	int scheme = n64_controls_scheme(port);
	const char *value = text;

	*name = pause_row_names[r];
	*unused = 0;
	switch (r)
	{
	case CONTROL_SCHEME: value = short_scheme ? pause_scheme_short[scheme] : n64_scheme_name(scheme); break;
	case CONTROL_CROUCH: value = controls->toggle_crouch ? "TOGGLE" : "HOLD"; break;
	/* (LOOK: the input that looks in the scheme, then NORMAL or INVERTED) */
	case CONTROL_LOOK:
		value = n64_look_input_text(port);
		snprintf(text, size, "%s%s%s", value, *value ? " " : "", controls->inverted ? "INVERTED" : "NORMAL");
		value = text;
		break;
	case CONTROL_FIRE: value = n64_fire_button_name(port); break;
	case CONTROL_STICK_SPEED:
		/* (a GameCube controller: the C-stick's) */
		if (scheme == N64_SCHEME_GAMECUBE)
			*name = "C-STICK";
		if (!n64_look_speed_acts(port, 0))
			value = "-", *unused = 1;
		else
			snprintf(text, size, "%d", 5 + controls->stick_speed);
		break;
	case CONTROL_C_SPEED:
		/* (two controllers: the C buttons do not look; the row chooses the
		second controller. A GameCube controller has no C buttons) */
		if (N64_SCHEME_IS_DUAL(scheme))
		{
			*name = "2ND PAD";
			n64_input_partner_text(port, n64_input_partners[port], text, size);
		}
		else if (!n64_look_speed_acts(port, 1))
			value = "-", *unused = 1;
		else
			snprintf(text, size, "%d", 5 + controls->c_speed);
		break;
	default: value = controls->no_rumble ? "OFF" : "ON"; break;
	}
	return value;
}

/* the CONTROLS page, or with colours the COLOR page, inside a card as wide
as the pause card (6 units wider either side where the room allows; the
menu keeps its width), its head the page's name over a rule; under it the
players' panels (two side by side for 2 to 4 players), 8 units apart across
and 3 down, with their own padding across (as the card's: PAUSE_PAD_MOST
where their content leaves room for it, less where it does not, down to 6
units, 4 where two panels stand side by side); B BACK and START TO RESUME
on a tab on the card's bottom edge (the head 3 lines from its frame and the
panels, not 4, at 3 or 4 players). A panel: under the padding, its heading
(the player and the port), PAUSE_CLEAR lines under it the rows (PAUSE_PITCH
apart) or the player's colour (a framed swatch four letters high, less where
the panel is lower, square on the screen, BLACK showing, and its name), and
PAUSE_CLEAR lines under the last row's pitch, the player's own buttons on a
foot line, then the padding. All of it as tall as it needs (the room's
height is only the limit) and centred in the room (below the FPS counter's
lines when it is on); where the room is lower, the padding less, down to its
least (6 lines, 4 where two panels stand side by side), then the rows
closer, down to PAUSE_PITCH_LEAST, then the swatch lower; where the rows
still don't fit, as many as do, at the widest pitch that shows as many,
scrolled so that the chosen row shows, with a bar beside them (and the lines
they leave back to the padding). Each column squeezed
once for the whole panel, not row by row: the names' scale, then the
values' in the room the names leave, a scheme's short name first where its
long one does not fit (a heading or foot line too long is drawn narrower) */
static PAUSE_CODE void pause_page(const int *ports, int count, const int *selected_rows, const signed char *colours)
{
	const int cpad = 6;
	int cap, i, r, columns = count > 1 ? 2 : 1, rows = count > 2 ? 2 : 1;
	int top, most, panel, pitch, pad, across, size, shown, head, hang, footer, foot, card_bottom, ty, m;
	int edge = rows > 1 ? 3 : 4, least = columns > 1 ? 4 : PAUSE_PAD_LEAST;
	float left, span, inside, content, cx0, cx1;
	struct pause_room room;

	if (count < 1 || count > 4) return;
	pause_begin();
	pause_room(&room);
	cap = n64_font_cap_height(hud_font);
	hang = (PAUSE_START_HEIGHT(cap) + 1) / 2 + 3;
	footer = 2 + PAUSE_TAB_HEIGHT(cap) - hang;
	foot = PAUSE_FOOT(cap);
	head = edge + PAUSE_HEAD(cap) + edge;
	cx0 = pause_card_x0;
	cx1 = pause_card_x1;
	/* (no card drawn yet: the room) */
	if (cx1 <= cx0)
	{
		cx0 = room.x0;
		cx1 = room.x1;
	}
	cx0 = MAX(room.x0, cx0 - cpad);
	cx1 = MIN(room.x1, cx1 + cpad);
	left = cx0 + cpad;
	span = cx1 - cx0 - 2 * cpad + 8;
	inside = span / columns - 8;
	content = pause_panel_need(0);
	for (across = PAUSE_PAD_MOST(cap); across > (columns > 1 ? 4 : PAUSE_PAD_LEAST) && content + 2 * across > inside;
		across--)
		;
	most = (room.y1 - room.y0 - head - (rows - 1) * 3 - 4 - footer - hang) / rows;
	for (pitch = PAUSE_PITCH(cap), pad = PAUSE_PAD_MOST(cap), size = 4 * cap;;)
	{
		panel = 2 * pad + cap + (colours ? 5 + size + 4 + cap + PAUSE_CLEAR : 2 * PAUSE_CLEAR + CONTROL_COUNT * pitch) +
			foot;
		if (panel <= most)
			break;
		if (pad > least)
			pad--;
		else if (!colours && pitch > PAUSE_PITCH_LEAST(cap))
			pitch--;
		else if (colours && size > cap)
			size--;
		else
			break;
	}
	shown = CONTROL_COUNT;
	if (!colours && panel > most)
	{
		int p, fit;

		/* (as many rows as fit, at the widest pitch that shows as many) */
		for (shown = 0, p = PAUSE_PITCH(cap); p >= PAUSE_PITCH_LEAST(cap); p--)
		{
			fit = (most - 2 * pad - cap - 2 * PAUSE_CLEAR - foot) / p;
			if (fit > shown)
				shown = fit, pitch = p;
		}
		shown = MAX(1, MIN(CONTROL_COUNT - 1, shown));
		/* (the lines that the rows shown leave, back to the padding) */
		pad = MAX(pad, MIN(PAUSE_PAD(cap), (most - cap - 2 * PAUSE_CLEAR - foot - shown * pitch) / 2));
		panel = 2 * pad + cap + 2 * PAUSE_CLEAR + shown * pitch + foot;
	}
	m = PAUSE_BAND_MARGIN(pitch, cap);
	card_bottom = head + rows * panel + (rows - 1) * 3 + 4 + footer;
	top = room.y0 + MAX(0, (room.y1 - room.y0 - card_bottom - hang) / 2);
	card_bottom += top;
	ty = card_bottom - PAUSE_TAB_HEIGHT(cap) + hang;
	pause_box(cx0, top, cx1, card_bottom, PAUSE_PANEL);
	pause_frame(cx0, top, cx1, card_bottom, PAUSE_FRAME);
	pause_head(cx0 + cpad + 2, cx1 - cpad - 2, top + edge, colours ? "COLOR" : "CONTROLS", NULL);
	for (i = 0; i < count; i++)
	{
		int port = ports[i];
		float x0 = left + (i % columns) * span / columns, x1 = left + (i % columns + 1) * span / columns - 8;
		int y0 = top + head + (i / columns) * (panel + 3), y1 = y0 + panel, first = 0;
		/* (the rows' first pitch, under the heading) */
		int rows_top = y0 + pad + cap + PAUSE_CLEAR;
		char text[48], line[48];
		int scheme, g, unused, short_scheme = 0;
		float name_scale = 1.f, value_scale = 1.f, most_name, right;
		const char *name, *value;

		if (port < 0 || port > 3) continue;
		scheme = n64_controls_scheme(port);
		pause_box(x0, y0, x1, y1, PAUSE_INSET);
		pause_frame(x0, y0, x1, y1, PAUSE_INSET_FRAME);
		/* (a two-controller player: both ports, the second as found now) */
		if (N64_SCHEME_IS_DUAL(scheme) && n64_input_partners[port] >= 0)
			snprintf(text, sizeof(text), "PLAYER %d  -  PORTS %d + %d", i + 1, port + 1, n64_input_partners[port] + 1);
		else
			snprintf(text, sizeof(text), "PLAYER %d  -  PORT %d", i + 1, port + 1);
		pause_text_fit((x0 + x1) * 0.5f, y0 + pad + cap, PAUSE_CENTRE, PAUSE_BRIGHT, text, x1 - x0 - 2 * across);
		/* (the player's own buttons, on the panel's foot line) */
		pause_line_fit((x0 + x1) * 0.5f, y1 - pad - 1, PAUSE_CENTRE, PAUSE_DIM | 0xFF000000u, colours ?
			PAUSE_FOOT_COLOR : PAUSE_FOOT_CONTROLS, x1 - x0 - 2 * across, foot & ~1);
		if (N64_PLAYER_COLOURS && colours)
		{
			/* (under the heading) */
			int y = y0 + pad + cap + 5;

			pause_swatch((x0 + x1 - size) * 0.5f, y, size, size, (unsigned long)n64_profile_color_table[colours[i]]);
			pause_text_fit((x0 + x1) * 0.5f, y + size + 4 + cap, PAUSE_CENTRE, PAUSE_BRIGHT,
				n64_colour_names[colours[i]], x1 - x0 - 2 * across);
			continue;
		}
		/* (the values end at the padding; with a bar, at least 3 units clear
		of it, the band a unit) */
		right = x1 - across + 2;
		if (shown < CONTROL_COUNT)
		{
			first = MAX(0, MIN(selected_rows[port] - shown / 2, CONTROL_COUNT - shown));
			pause_scroll_bar(x1, rows_top, shown * pitch, first, shown, CONTROL_COUNT);
			right = MIN(right, PAUSE_BAR_LEFT(x1) - pause_px(pause_unit_px));
		}
		/* (a button in a row: a display line above the capitals and one below
		them, or less where the rows are closer) */
		g = MIN(cap + 2, pitch * pause_sy - 1) & ~1;
		/* (the names at most half the panel's inside; the values, the buttons
		they name drawn (a GameCube controller's named), up to 8 units from
		the names: one scale for each column) */
		most_name = (x1 - x0 - 2 * across - 4) / 2;
		for (r = first; r < first + shown; r++)
		{
			float nw;

			pause_row_text(port, r, 0, &name, text, sizeof(text), &unused);
			nw = pause_tw(name, 0);
			if (nw > most_name)
				name_scale = MIN(name_scale, most_name / nw);
		}
		for (r = first; r < first + shown; r++)
		{
			float buttons, words, room_left;

			value = pause_row_text(port, r, short_scheme, &name, text, sizeof(text), &unused);
			value = scheme == N64_SCHEME_GAMECUBE ? value : n64_icon_names(value, line, sizeof(line));
			buttons = pause_line(0.f, 0, 0, value, 0.f, g, 0, 0);
			words = pause_line(0.f, 0, 0, value, 1.f, g, 0, 0) - buttons;
			room_left = right - 2 - x0 - across - 8 - pause_tw(name, 0) * name_scale;
			if (words <= 0.f || buttons + words <= room_left)
				continue;
			/* (the scheme's short name where its long one does not fit: the
			row measured again) */
			if (r == CONTROL_SCHEME && !short_scheme)
			{
				short_scheme = 1;
				r--;
				continue;
			}
			value_scale = MIN(value_scale, MAX(0.f, room_left - buttons) / words);
		}
		for (r = first; r < first + shown; r++)
		{
			int y = rows_top + (r - first) * pitch + m, selected = selected_rows[port] == r;
			float buttons, words;

			if (selected)
				pause_band(x0 + across - 2, y, right, pitch, PAUSE_CHOSEN, 1);
			value = pause_row_text(port, r, short_scheme, &name, text, sizeof(text), &unused);
			pause_text_scaled(x0 + across, y + cap, PAUSE_LEFT, selected ? PAUSE_BRIGHT : PAUSE_TEXT, name, name_scale);
			value = scheme == N64_SCHEME_GAMECUBE ? value : n64_icon_names(value, line, sizeof(line));
			buttons = pause_line(0.f, 0, 0, value, 0.f, g, 0, 0);
			words = pause_line(0.f, 0, 0, value, 1.f, g, 0, 0) - buttons;
			pause_line(right - 2 - buttons - words * value_scale, y + cap, unused ? PAUSE_DIM : selected ? PAUSE_BRIGHT :
				PAUSE_TEXT, value, value_scale, g, 1, 0);
		}
	}
	pause_prompts(pause_back, 2, (cx0 + cx1) * 0.5f, ty, cx1 - cx0 - 8);
	hud.tmem_pixels = NULL;
}

/* each pause screen in the font for this display (pause_font_in), the
HUD's after it */
PAUSE_CODE int n64_hud_pause(const struct n64_pause_screen *screen)
{
	int hidden;

	pause_font_in(0);
	hidden = pause_card(screen);
	pause_font_out();
	return hidden;
}

void n64_hud_pause_controls(const int *ports, int count, const int *selected_rows)
{
	pause_font_in(0);
	pause_page(ports, count, selected_rows, NULL);
	pause_font_out();
}

#if N64_PLAYER_COLOURS
void n64_hud_pause_colours(const int *ports, int count, const signed char *colours)
{
	pause_font_in(0);
	pause_page(ports, count, NULL, colours);
	pause_font_out();
}
#endif
