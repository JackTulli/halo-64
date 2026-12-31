"""The reticles' second sprites, split screen's (port/n64/src/n64_hud.c split_of), without a console: the program's
whole HUD file, built for this computer as each cartridge builds it (with and without the packed HUD), draws quads
through n64_hud_quad. The heap is counted here. A small reticle is drawn from its image's second sprite once that is
loaded, and from the first until then or without room; the second comes from spare room alone, after the view's other
sprites: nothing is given back, pushed out or swapped for it, and it goes first where a sprite that the HUD needs, or a
model, wants its room. The lists' marks that are no sprite's number are ignored."""
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "port/n64/src"
COMPILER = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
# what the compiler checks in the running program, where it can: every index within its table
CHECKS = ("-fsanitize=undefined", "-fno-sanitize-recover=all")
BUILDS = {"Multiplayer": (), "PC Expansion": ("-DHALO_N64_PC_EXPANSION",), "Custom Edition": ("-DHALO_N64_CUSTOM_MAPS",)}

LIBDRAGON = r"""
#pragma once
#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef enum { FMT_NONE, FMT_I8, FMT_IA8, FMT_IA16, FMT_RGBA16 } tex_format_t;
#define TEX_FORMAT_PIX2BYTES(f, n) ((f) >= FMT_IA16 ? (n) * 2 : (n))
typedef struct { uint16_t flags, width, height, stride; void *buffer; } surface_t;
#define surface_get_format(s) ((tex_format_t)(s)->flags)
#define surface_make(b, f, w, h, s) ((surface_t){f, w, h, s, b})
#define surface_make_sub(s, x, y, w, h) (*(s))
#define surface_alloc(f, w, h) surface_make(calloc((w) * (h), 2), f, w, h, TEX_FORMAT_PIX2BYTES(f, w))
typedef struct { uint16_t width, height, flags, number; uint8_t texels[]; } sprite_t;
#define SPRITE_FLAGS_OWNEDBUFFER 1
#define sprite_get_format(s) FMT_IA8
#define sprite_get_pixels(s) surface_make((s)->texels, FMT_IA8, (s)->width, (s)->height, (s)->width)
typedef uint32_t color_t;
#define RGBA32(r, g, b, a) ((color_t)(r) << 24 | (g) << 16 | (b) << 8 | (a))
#define RGBA16 RGBA32
#define color_from_packed32(c) ((color_t)(c))
typedef struct { int number; } rspq_block_t;
typedef struct rdpq_font_s rdpq_font_t;
typedef struct { int style_id, width, height, align, valign, wrap; } rdpq_textparms_t;
typedef struct { int s0, t0, width, height, flip_x, flip_y; float scale_x, scale_y; } rdpq_blitparms_t;
enum { TILE0, FILTER_POINT, FILTER_BILINEAR, FONT_BUILTIN_DEBUG_MONO };
static int TRIFMT_TEX, TRIFMT_SHADE;
#define RDPQ_COMBINER1(...) 0
#define RDPQ_COMBINER2(...) 0
#define RDPQ_COMBINER_TEX 0
#define RDPQ_COMBINER_FLAT 0
#define RDPQ_COMBINER_SHADE 0
#define RDPQ_BLENDER_MULTIPLY 0
#define RDPQ_BLENDER_MULTIPLY_CONST 0
#define NOTHING ((void)0)
#define rdpq_mode_push() NOTHING
#define rdpq_mode_pop() NOTHING
#define rdpq_mode_begin() NOTHING
#define rdpq_mode_end() NOTHING
#define rdpq_mode_filter(x) NOTHING
#define rdpq_mode_combiner(x) NOTHING
#define rdpq_mode_blender(x) NOTHING
#define rdpq_mode_alphacompare(x) NOTHING
#define rdpq_mode_dithering(x) NOTHING
#define rdpq_sync_pipe() NOTHING
#define rdpq_set_mode_standard() NOTHING
#define rdpq_set_scissor(a, b, c, d) NOTHING
#define rdpq_set_prim_color(c) NOTHING
#define rdpq_set_fog_color(c) NOTHING
#define rdpq_fill_rectangle(a, b, c, d) NOTHING
#define rdpq_triangle(...) NOTHING
#define rdpq_text_print(...) NOTHING
#define rdpq_sprite_blit(...) NOTHING
#define rspq_wait() NOTHING
#define rspq_block_begin() NOTHING
rspq_block_t *rspq_block_end(void);
void rspq_block_run(rspq_block_t *block);
#define rspq_block_free free
#define rdpq_call_deferred(function, argument) (function)(argument)
#define data_cache_hit_writeback(p, n) NOTHING
#define data_cache_hit_writeback_invalidate(p, n) NOTHING
#define data_cache_hit_invalidate(p, n) NOTHING
#define CachedAddr(p) ((void *)(p))
#define malloc_uncached_aligned(a, n) calloc(1, n)
#define TICKS_READ() 0ul
#define TICKS_TO_US(t) (t)
#define debugf(...) NOTHING
void rdpq_tex_upload_sub(int tile, const surface_t *s, const void *parms, int s0, int t0, int s1, int t1);
void rdpq_tex_upload(int tile, const surface_t *s, const void *parms);
void rdpq_tex_blit(const surface_t *s, float x, float y, const rdpq_blitparms_t *parms);
void rdpq_texture_rectangle_scaled(int tile, float x0, float y0, float x1, float y1, float s0, float t0, float s1, float t1);
sprite_t *sprite_load(const char *path);
sprite_t *sprite_load_buf(void *buffer, int size);
void sprite_free(sprite_t *sprite);
void *asset_loadf_into(FILE *file, int *size, void *buffer, int *buffer_size);
FILE *cartridge_open(const char *path);
#define fopen(path, how) cartridge_open(path)
"""

PROGRAM = r"""
#include "n64_hud.c"
#undef fopen
#include <stdarg.h>
/* the heap: the bytes free, the largest piece; what the HUD did to it and the others */
static long heap_free = 1 << 20, heap_piece = 1 << 20;
static int given_back, pushed_out, freed[256], drawn = -1, drawn_wide, pixels, uploaded, not_there, looked;
unsigned long n64_heap_free(void) { return heap_free; }
unsigned long n64_heap_free_held(void) { return heap_free; }
int n64_heap_has(unsigned long size) { return (long)size <= heap_piece && (long)size <= heap_free; }
int n64_heap_has_held(unsigned long size) { return n64_heap_has(size); }
int n64_heap_has_pieces(unsigned long first, int count, unsigned long each)
{
	return n64_heap_has(first) && (long)(first + count * each) <= heap_free;
}
int n64_projectiles_give_back(void) { given_back++; return n64_hud_give_back_spare(); }
int n64_render_push_out_for_hud(unsigned long a, int b, unsigned long c) { pushed_out++; return 0; }
static int room_asked;
int n64_render_make_room(unsigned long a, int b) { return room_asked++, heap_free > 0; }
unsigned long n64_uncached_reserve_bytes(void) { return N64_UNCACHED_RESERVE; }
unsigned long n64_uncached_taken(void) { return 0; }
int n64_uncached_reserve_missing(void) { return 0; }
void n64_uncached_reserve_lend(void) {}
FILE *cartridge_open(const char *path)
{
	FILE *file = fopen(path + strlen("rom:/"), "rb");

	not_there += !file && strstr(path, ".sprite");
	looked += strstr(path, "/5555") != NULL;
	return file;
}
void *asset_loadf_into(FILE *file, int *size, void *buffer, int *buffer_size)
{
	int fits = buffer && *buffer_size >= *size;

	*buffer_size = *size;
	return fits && fread(buffer, 1, *size, file) == (size_t)*size ? buffer : NULL;
}
void *memalign(size_t alignment, size_t size)
{
	if (!n64_heap_has(size))
		return NULL;
	heap_free -= size;
	return malloc(size);
}
/* (a recording that only loads a texture, n64_hud.c uploads: the sprite) */
/* (a frame without a world; the blocks made) */
static int blank, made, begun;
int n64_render_is_blank(void) { return blank; }
rspq_block_t *rspq_block_end(void)
{
	made++;
	rspq_block_t *block = malloc(sizeof(*block));

	block->number = uploaded;
	return block;
}
void rspq_block_run(rspq_block_t *block) { uploaded = block->number; }
sprite_t *sprite_load_buf(void *buffer, int size) { return buffer; }
sprite_t *sprite_load(const char *path)
{
	FILE *file = cartridge_open(path);
	long size;
	sprite_t *sprite;

	fseek(file, 0, SEEK_END);
	size = ftell(file);
	rewind(file);
	sprite = memalign(16, size);
	fread(sprite, 1, size, file);
	fclose(file);
	sprite->flags = SPRITE_FLAGS_OWNEDBUFFER;
	return sprite;
}
void sprite_free(sprite_t *sprite)
{
	/* (an arena's sprite owns no memory) */
	if (!(sprite->flags & SPRITE_FLAGS_OWNEDBUFFER))
		return;
	freed[sprite->number]++;
	heap_free += sizeof(sprite_t) + sprite->width * sprite->height;
	free(sprite);
}
static void bounds(const surface_t *s, int s0, int t0, int s1, int t1)
{
	unsigned sum = 0;

	for (int t = t0; t < t1; t++)
		for (int i = s0; i < s1; i++)
			sum += ((volatile uint8_t *)s->buffer)[t * s->stride + i];
	if (s0 < 0 || t0 < 0 || s1 > s->width || t1 > s->height || sum != (unsigned)(s1 - s0) * (t1 - t0))
		printf("outside the sprite: %d %d %d %d of %dx%d\n", s0, t0, s1, t1, s->width, s->height), exit(1);
	uploaded = ((sprite_t *)((char *)s->buffer - offsetof(sprite_t, texels)))->number;
}
void rdpq_tex_upload_sub(int tile, const surface_t *s, const void *parms, int s0, int t0, int s1, int t1)
{
	bounds(s, s0, t0, s1, t1);
}
void rdpq_tex_upload(int tile, const surface_t *s, const void *parms) { bounds(s, 0, 0, s->width, s->height); }
/* (every quad here is a square, of texels and of pixels: -1, one that is not) */
static void drew(int wide, int high, int across, int down)
{
	drawn = uploaded, drawn_wide = wide == high ? wide : -1, pixels = across == down ? across : -1;
}
void rdpq_tex_blit(const surface_t *s, float x, float y, const rdpq_blitparms_t *p)
{
	bounds(s, p->s0, p->t0, p->s0 + p->width, p->t0 + p->height);
	drew(p->width, p->height, (int)(p->width * p->scale_x), (int)(p->height * p->scale_y));
}
void rdpq_texture_rectangle_scaled(int tile, float x0, float y0, float x1, float y1, float s0, float t0, float s1, float t1)
{
	drew((int)(s1 - s0), (int)(t1 - t0), (int)(x1 - x0), (int)(y1 - y0));
}
float n64_render_hud_squeeze(void) { return 1.f; }
float n64_render_layout_scale_x(void) { return 1.f; }
float n64_render_layout_scale_y(void) { return 1.f; }
volatile int n64_profile_zone;
int n64_read_numbers(const char *text, int *numbers, int max)
{
	return sscanf(text, "%d %d %d %d %d %d", numbers, numbers + 1, numbers + 2, numbers + 3, numbers + 4, numbers + 5);
}

static void quad(int sprite, float size)
{
	struct n64_hud_quad in;

	memset(&in, 0, sizeof(in));
	in.sprite = sprite;
	in.x[1] = in.x[2] = in.y[2] = in.y[3] = size;
	in.s[1] = in.s[2] = in.t[2] = in.t[3] = 32;
	drawn = -1, drawn_wide = pixels = 0;
	n64_hud_quad(&in);
}
/* one view's HUD as the game draws it: on a packed map the critical pass, then (every view recorded or live) an image
that the HUD needs, or none, and the reticle */
static void view(int number, int needed, int reticle, float size)
{
	n64_hud_set_text_face(-1);
#if HUD_PACKING
	if (n64_hud_packed())
	{
		n64_hud_critical_pass(1);
		n64_hud_ensure_sprite_at(reticle, 1, 1);
		n64_hud_mark_carried_at(reticle, 1, 1);
		if (needed >= 0)
			n64_hud_ensure_sprite_at(needed, 1, 1);
		n64_hud_critical_pass(0);
	}
#endif
	hud.view_frames[number] = 0;
	n64_hud_begin(number, 0, 0, 320, 240);
	if (needed >= 0)
		quad(needed, 64);
	quad(reticle, size);
	n64_hud_end();
}
static void asked_nothing(void)
{
	given_back = pushed_out = 0;
	memset(freed, 0, sizeof(freed));
}
static void say(const char *name)
{
	int other = 0;

	for (int i = 0; i < MAXIMUM_SPRITES; i++)
		other += hud.sprites[i] != NULL && i != SECOND;
	printf("%s: drawn %d, %d texels on %d pixels; second %s, others %d; room asked %d, pushed out %d, freed", name, drawn, drawn_wide, pixels,
		hud.sprites[SECOND] ? "loaded" : "out", other, given_back, pushed_out);
	for (int i = 0; i < 256; i++)
		freed[i] ? printf(" %d", i) : 0;
	printf("\n");
	asked_nothing();
}
static void start(int players, long bytes, long piece)
{
	n64_hud_set_map("map");
	n64_hud_set_view_count(players);
	hud.views = 100, heap_free = bytes, heap_piece = piece;
	hud.marker_sprite = MARKER, hud.sprites[MARKER] = calloc(1, sizeof(sprite_t)), hud.marker_bytes = 60000;
	hud.sprites[MARKER]->number = MARKER, hud.sprites[MARKER]->flags = SPRITE_FLAGS_OWNEDBUFFER;
	asked_nothing();
#if HUD_PACKING
	set_held(MARKER, 60000);
#endif
}
int main(void)
{
	const long file = sizeof(sprite_t) + 16 * 16, all = 1 << 20, spare = file + 1024 + N64_HUD_SPARE_MARGIN;

	n64_hud_reserve();
	start(2, all, all);
	for (int i = 0; i < MAXIMUM_SPRITES; i++)
		if (hud.split_of[i])
			printf("mark %d %d\n", i, hud.split_of[i]);
	/* another map's list, without marks of its own: none of the first's is left */
	n64_hud_set_map("bare");
	for (int i = 0; i < MAXIMUM_SPRITES; i++)
		if (hud.split_of[i])
			printf("mark left %d %d\n", i, hud.split_of[i]);
	start(2, all, all);
	/* a list whose last line has no end: its mark counts */
	{
		char *names;
		unsigned long number;

		hud.split_of[0] = 0;
		strcpy(hud.map_name, "last");
		printf("last %d", read_list(".list", &names, &number));
		printf(" %d\n", hud.split_of[0]);
		free(names);
		start(2, all, all);
	}
	/* no sprite's number: nothing is drawn, nothing read past the tables */
	for (int i = 0; i < 3; i++)
	{
		hud.view_frames[0] = 0;
		n64_hud_begin(0, 0, 0, 320, 240);
		quad(-1, 32), quad(MAXIMUM_SPRITES, 32), quad(255, 32), quad(-32768, 32);
		n64_hud_end();
	}
	say("no sprite");
	printf("files looked for in vain %d\n", not_there);

	view(0, -1, 0, 32), say("first view");
	view(1, -1, 0, 32), say("next view");
	view(0, -1, 0, 64), say("large");
	view(0, IMAGE, 0, 32), say("beside a needed one");

	start(1, all, all);
	view(0, -1, 0, 32), view(0, -1, 0, 32), say("one player");

	/* the first loaded, then the heap a byte short of the second's room, and with it */
	start(2, all, all);
	view(0, -1, 0, 64);
	heap_free = spare - 1, looked = 0;
	for (int i = 0; i < 40; i++)
		view(i & 1, -1, 0, 32);
	say("a byte short");
	printf("the second looked for %d times in 40 views\n", looked);
	heap_free = spare;
	for (int i = 0; i < 40; i++)
		view(i & 1, -1, 0, 32);
	say("spare room");
	start(2, all, all);
	view(0, -1, 0, 64);
	heap_piece = file + 1023;
	for (int i = 0; i < 40; i++)
		view(i & 1, -1, 0, 32);
	say("no piece");

	/* a needed sprite left out in the view: the second waits */
	start(2, all, all);
	view(0, -1, 0, 64);
	heap_piece = file + 1024, hud.marker_bytes = 0, hud.marker_sprite = -1;
	sprite_free(hud.sprites[MARKER]), hud.sprites[MARKER] = NULL;
#if HUD_PACKING
	arena_top = arena_end;
#endif
	view(0, LARGE, 0, 32), say("a needed one left out");
	/* a model short of room: the second goes, while a view is recorded at the next view's start, and is loaded again
	after the hold */
	start(2, all, all);
	view(0, -1, 0, 32), view(1, -1, 0, 32), say("before a model");
	/* (a view recorded with it: its recording goes too) */
	hud.recordings[0] = hud.recordings[0] ? hud.recordings[0] : rspq_block_end();
	long counted = n64_hud_spare_bytes(), free_before = heap_free;
	printf("given back %d\n", n64_hud_give_back_spare()), say("a model");
	printf("counted %d\n", counted > 0 && heap_free - free_before == counted && !n64_hud_spare_bytes());
	printf("recordings kept %d, uploads kept %d\n", hud.recordings[0] || hud.recordings[1], upload_count);
	for (int i = 0; i < SPARE_GIVEN_BACK_VIEWS - 1; i++)
		view(i & 1, -1, 0, 32);
	say("in the hold");
	for (int i = 0; i < 2; i++)
		view(i & 1, -1, 0, 32);
	say("after the hold");
	hud.view_frames[0] = 0, n64_hud_begin(0, 0, 0, 320, 240);
	printf("given back in a recording %d\n", n64_hud_give_back_spare()), quad(0, 32), say("recorded");
	n64_hud_end();
	view(1, -1, 0, 32), say("the next view");
	/* (and before the heap is counted for a display, without a hold) */
	start(2, all, all);
	view(0, -1, 0, 32), n64_hud_release_spare(), say("a display");
	view(0, -1, 0, 32), view(1, -1, 0, 32), say("on that display");
#if HUD_PACKING
	/* the arena full (its top at its end), the heap short: the second is no critical sprite, and nothing is swapped */
	start(2, all, all);
	view(0, -1, 0, 64);
	printf("arena %ld, the first in it %d\n", (long)(arena_end - arena_start), sprite_flag(0, SPRITE_IN_ARENA) != 0);
	arena_top = arena_end, heap_free = spare - 1;
	view(0, -1, 0, 32), view(1, -1, 0, 32), say("full arena, a byte short");
	hud.split_refused_at = 0, heap_free = spare;
	view(0, -1, 0, 32), view(1, -1, 0, 32), say("full arena, spare room");
	printf("the second in the arena %d, critical %d\n", sprite_flag(SECOND, SPRITE_IN_ARENA) != 0, is_critical(SECOND));
	/* a critical sprite short of the second's bytes: the second goes, nothing else */
	hud.sprites[OLD] = calloc(1, sizeof(sprite_t) + 256), hud.sprites[OLD]->number = OLD, set_held(OLD, 2048), hud.asked[OLD] = 1;
	hud.sprites[OLD]->flags = SPRITE_FLAGS_OWNEDBUFFER, hud.sprites[OLD]->width = 256, hud.sprites[OLD]->height = 1;
	hud.marker_bytes = 0, hud.marker_sprite = -1;
	heap_free = sizeof(sprite_t) + 64 * 64 + 1024 + HUD_HEAP_RESERVE - 100;
	view(0, IMAGE, 0, 32), say("a needed one in its room");
	printf("needed %s, old %s\n", hud.sprites[NEEDED] ? "loaded" : "out", hud.sprites[OLD] ? "kept" : "gone");
#endif
	/* a view recorded; frames without a world, by what they show (0: it changes); a view again */
	start(1, all, all);
	static const int shown[] = {-1, 0, 0, 5, 5, 5, 6, 6, 0, 0, 7, 7, 7, -1, 7, 7, -1};
	for (int k = 0; k < sizeof(shown) / sizeof(shown[0]); k++)
	{
		blank = shown[k] >= 0, made = 0, drawn = -1, uploaded = -1;
		n64_hud_rest(shown[k] > 0 ? shown[k] : 0);
#if HUD_PACKING
		/* (what a player's view left for its next frame is not the report's) */
		if (k == 2)
			hud.live_next[0] = 1;
#endif
		hud.view_frames[0] = 0, begun = n64_hud_begin(0, 0, 0, 320, 240);
		if (begun)
			quad(0, 32);
		n64_hud_end();
		printf("shown %d: made %d, recorded %d, kept %d\n", shown[k], begun, made > 0, hud.recordings[0] != NULL);
	}
	/* no room for a recording: drawn as it goes, asked for once */
	heap_free = 0, blank = 1, room_asked = 0;
	for (int k = 0; k < 3; k++)
	{
		n64_hud_rest(9), begun = n64_hud_begin(0, 0, 0, 320, 240), n64_hud_end();
		printf("no room: made %d, kept %d, asked %d\n", begun, hud.recordings[0] != NULL, room_asked);
	}
	return 0;
}
"""
# the sprites: 0 a reticle's image, 1 an image that the packed HUD draws from sprite 2, 3 a large one, 4 a
# replaced weapon's, 5 the first's second; then marks: 255's has no file, the others are none
LIST = ("0" * 16, "1" * 16, "2" * 16, "3" * 16, "4" * 16, "5" * 16 + "/0", "g" * 16 + "/256", "6" * 16 + "/-1", "7" * 16 + "/",
        "8" * 16 + "/255", "9" * 16 + "/1junk", "a" * 16 + "/-4294967294", "b" * 16 + "/4294967299", "c" * 16 + "/ 5",
        "d" * 16 + "/+6", "e" * 16 + "/0x7", "f" * 16 + "/" + "0" * 50 + "1")
# the last line's mark, without a line's end after it: a sprite of its own list
LAST = "0" * 16 + "\n" + "5" * 16 + "/0"
SIZES = {0: 32, 1: 64, 2: 64, 3: 120, 5: 16}
# (what is drawn: the sprite, its texels across)
FIRST, SECOND = (0, 32), (5, 16)
NUMBERS = {"SECOND": 5, "NEEDED": 2, "IMAGE": 1, "LARGE": 3, "MARKER": 200, "OLD": 4}


def program(folder, flags):
    """the test program built in folder, its cartridge: Path"""
    (folder / "libdragon.h").write_text(LIBDRAGON)
    (folder / "malloc.h").write_text("#include <stdlib.h>\nvoid *memalign(size_t alignment, size_t size);\n")
    (folder / "n64_debug_flags.h").write_text((ROOT / "port/n64/include/n64_debug_flags.h").read_text(encoding="utf-8"))
    text = PROGRAM
    for name, number in NUMBERS.items():
        text = text.replace(name, str(number))
    (folder / "split.c").write_text(text)
    # (the rest of the program: what the HUD's file calls there answers 0, what it reads there is 0)
    hud_file = (SOURCE / "n64_hud.c").read_text(encoding="utf-8")
    (folder / "others.c").write_text("".join(
        f"__attribute__((weak)) long {name}{'() { return 0; }' if f'{name}(' in hud_file else '[64];'}\n"
        for name in sorted(set(re.findall(r"\bn64_\w+", hud_file)))))
    build = [COMPILER, "-std=gnu11", "-O1", "-w", *flags, "-I", folder, "-I", SOURCE, "-o", folder / "split",
             folder / "split.c", folder / "others.c", "-lm"]
    if subprocess.run([*build, *CHECKS], capture_output=True).returncode:
        subprocess.run(build, check=True)
    hud = folder / "hud"
    hud.mkdir()
    (hud / "map.list").write_text("#9\n" + "".join(f"{line}\n" for line in LIST))
    (hud / "last.list").write_text(LAST)
    (hud / "bare.list").write_text("#9\n" + "0" * 16 + "\n")
    (hud / "map.subs").write_text("1 2 0 0 32 32\n")
    for number, size in SIZES.items():
        (hud / f"{LIST[number][:16]}.sprite").write_bytes(struct.pack("=HHHH", size, size, 0, number) + bytes([1]) * size ** 2)
    return folder / "split"


@unittest.skipIf(COMPILER is None, "no C compiler")
class SplitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lines = {}
        for name, flags in BUILDS.items():
            with tempfile.TemporaryDirectory() as folder:
                run = subprocess.run([program(Path(folder), flags)], cwd=folder, capture_output=True, text=True)
            if run.returncode:
                raise AssertionError(f"{name}: {run.stdout}{run.stderr}")
            cls.lines[name] = run.stdout.splitlines()

    def shown(self, *cases, builds=BUILDS):
        """each build says of each case: the sprite drawn last, the texels across, the second sprite, the others held,
        the times that room was asked of others and models pushed out, the sprites freed"""
        for build in builds:
            lines = self.lines[build]
            said = dict(line.split(": ", 1) for line in lines if ": " in line)
            for name, drawn, second, others, asked, freed in cases:
                size = 0 if drawn[0] < 0 else 64 if name == "large" else 32
                with self.subTest(build, case=name):
                    self.assertEqual(said[name], f"drawn {drawn[0]}, {drawn[1]} texels on {size} pixels; second {second}, "
                                                 f"others {others}; room asked {asked}, pushed out 0, freed{freed}")

    def test_a_mark_that_is_no_number_is_ignored(self):
        for build, lines in self.lines.items():
            with self.subTest(build):
                self.assertEqual([line for line in lines if line.startswith("mark")], ["mark 0 5", "mark 255 9"])
                self.assertIn("last 2 1", lines)

    def test_a_quad_without_a_sprite_draws_nothing(self):
        self.shown(("no sprite", (-1, 0), "out", 1, 0, ""))
        for build, lines in self.lines.items():
            with self.subTest(build):
                self.assertIn("files looked for in vain 1", lines)

    def test_the_second_sprite_is_drawn_once_it_is_loaded(self):
        """the first until then; and where the reticle is large, or one player plays"""
        self.shown(("first view", FIRST, "loaded", 2, 0, ""), ("next view", SECOND, "loaded", 2, 0, ""),
                   ("large", FIRST, "loaded", 2, 0, ""), ("beside a needed one", SECOND, "loaded", 3, 0, ""),
                   ("one player", FIRST, "out", 2, 0, ""))

    def test_from_spare_room_alone(self):
        """a byte short, or no piece: the first is drawn and nothing is asked of the others, though the teammates'
        markers' sprite could give the room; and it is not tried again at each view"""
        self.shown(("a byte short", FIRST, "out", 2, 0, ""), ("spare room", SECOND, "loaded", 2, 0, ""),
                   ("no piece", FIRST, "out", 2, 0, ""))
        for build, lines in self.lines.items():
            with self.subTest(build):
                self.assertIn("the second looked for 2 times in 40 views", lines)

    def test_a_model_takes_its_room(self):
        self.shown(("before a model", SECOND, "loaded", 2, 0, ""), ("a model", SECOND, "out", 2, 0, " 5"),
                   ("in the hold", FIRST, "out", 2, 0, ""), ("after the hold", SECOND, "loaded", 2, 0, ""),
                   ("recorded", SECOND, "loaded", 2, 0, ""), ("the next view", FIRST, "out", 2, 0, " 5"),
                   ("a display", FIRST, "out", 2, 0, " 5"), ("on that display", SECOND, "loaded", 2, 0, ""))
        for build, lines in self.lines.items():
            with self.subTest(build):
                self.assertIn("given back 1", lines)
                # (n64_hud_spare_bytes: as many as the heap got back)
                self.assertIn("counted 1", lines)
                self.assertIn("recordings kept 0, uploads kept 0", lines)
                self.assertIn("given back in a recording 0", lines)

    def test_after_the_sprites_that_the_view_needs(self):
        """an image of the view found no piece: the second sprite, for which there is one, waits"""
        for build in self.lines:
            said = next(line for line in self.lines[build] if line.startswith("a needed one left out"))
            with self.subTest(build):
                self.assertIn("drawn 0, 32 texels on 32 pixels; second out, others 1;", said)

    def test_a_frame_without_a_world_is_recorded_once(self):
        """the carnage report: recorded once for all that it shows, and shown again as long as it rests; drawn as it
        goes while it changes, and where a recording has no room; the last view's recording let go"""
        for build, lines in self.lines.items():
            with self.subTest(build):
                new, again, goes = "made 1, recorded 1, kept 1", "made 0, recorded 0, kept 1", "made 1, recorded 0, kept 0"
                self.assertEqual([line for line in lines if line.startswith("shown")], [f"shown {n}: {what}" for n, what in (
                    (-1, new), (0, goes), (0, goes), (5, new), (5, again), (5, again), (6, new), (6, again), (0, goes),
                    (0, goes), (7, new), (7, again), (7, again), (-1, new), (7, new), (7, again), (-1, new))])
                self.assertEqual([line for line in lines if line.startswith("no room")],
                                 [f"no room: made 1, kept 0, asked 1"] * 3)

    def test_a_full_arena(self):
        """the packed HUD: the second sprite takes none of the arena, is no critical one, and is the first to go"""
        cases = [("full arena, a byte short", FIRST, "out", 2, 0, ""), ("full arena, spare room", SECOND, "loaded", 2, 0, ""),
                 ("a needed one in its room", FIRST, "out", 4, 1, " 5")]
        packed = ("PC Expansion", "Custom Edition")
        self.shown(*cases, builds=packed)
        for build in packed:
            with self.subTest(build):
                for line in ("arena 49152, the first in it 1", "the second in the arena 0, critical 0", "needed loaded, old kept"):
                    self.assertIn(line, self.lines[build])


if __name__ == "__main__":
    unittest.main()
