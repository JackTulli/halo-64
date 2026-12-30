/*
N64_LIVE_SCORE.C

LIVE SCORE's module (port/n64/game/n64_live_score_module.h), the half that
draws: a view's score is two rows of a word, a number and a bar, recorded
once, and the recording drawn each frame until a number or the layout
changes. The letters are one texture, a file for each canvas
(rom:/score/<n>.bin, tools/n64/score_face.py), the bars rectangles.

It is laid out on a canvas of 320x240 pixels, or of 640x480 at 480 lines
with all distances doubled; at 640x240 a canvas pixel is two of the
screen's across, and only the letters are placed by the screen's.
*/

#include <libdragon.h>
#include <malloc.h>
#include <math.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>

#include "n64.h"
#include "../game/n64_live_score_module.h"

/* the bars: Halo's HUD blue, the other's a paler grey; under both the
empty bar, the blue at SLOT_ALPHA. The letters' edge */
#define BLUE 0x2896FF
#define PALE 0xA0B4C8
#define SLOT_ALPHA 68
#define BAR_ALPHA 230
#define NAVY 0x001430

/* distances in the canvas's pixels at 240 lines: the numbers' end from the
layout's right edge; the lower number's baseline from its bottom edge, the
upper's from the lower's; a bar from its baseline, its height, its columns
(WIDESCREEN's); a view's edge inside the screen */
#define RIGHT 1
#define BASE 4
#define ROW 12
#define BAR_DOWN 1
#define BAR_HEIGHT 2
#define BAR_COLUMNS (wide ? 10 : 13)
#define VIEW_EDGE 5
/* a view of three or four: Halo's motion tracker, on whose bottom line the
score stands -- its left and its bottom from the screen's edge or another
view's, its width -- and what the score keeps clear of it */
#define TRACKER_LEFT(outer) ((outer) ? 8 : 2)
#define TRACKER_BOTTOM(outer) ((outer) ? 6 : 2)
#define TRACKER_WIDTH 31
#define TRACKER_CLEAR (wide ? 6 : 8)

/* the letters' file (big-endian: as the N64 reads it) */
enum { MINUS = 10, COLON, YOU, FIRST, SECOND, CELLS };
struct face
{
	char magic[4];
	uint8_t version, rows, rise, gap, space, unused[3];
	uint32_t words, numbers;
	uint8_t width[20]; /* (CELLS of them) */
	uint8_t texels[];
};
#define FACE_VERSION 1
_Static_assert(offsetof(struct face, texels) == 40, "score_face.py HEAD");

#define VIEWS 4
/* the heap rspq's and rdpq's chunks for a recording take at most */
#define RECORDING_ROOM 2048
#define MAXIMUM_TEXT 16

static struct
{
	struct face *face;
	int which, width, height;
	surface_t sheet;
	struct view
	{
		rspq_block_t *recording;
		/* the heap it took, and the last one, that may still wait to be freed */
		unsigned long bytes, last;
		/* what it shows */
		struct shown
		{
			struct n64_live_score score;
			int inset, rect[4];
		} shown;
	} views[VIEWS];
} live;

void n64_live_score_release_face(void)
{
	if (live.face)
	{
		/* (the RSP and the RDP done with the recordings) */
		n64_render_park_rdp_output();
		rspq_wait();
	}
	for (int i = 0; i < VIEWS; i++)
	{
		if (live.views[i].recording)
			rspq_block_free(live.views[i].recording);
	}
	free(live.face);
	memset(&live, 0, sizeof(live));
}

int n64_live_score_prepare_face(unsigned long margin)
{
	char path[] = "rom:/score/0.bin";
	int w, h, which;
	unsigned long size;
	FILE *file;

	n64_render_hud_size(&w, &h);
	which = h >= 480 ? 4 : w > 320 ? 2 : 0;
	if (n64_render_hud_squeeze() != 1.f || (which && w < 640))
		which++;
	if (live.face && live.which == which && live.width == w && live.height == h)
		return 1;
	n64_live_score_release_face();
	path[11] += which;
	file = fopen(path, "rb");
	if (!file)
		return 0;
	fseek(file, 0, SEEK_END);
	size = (unsigned long)ftell(file);
	fseek(file, 0, SEEK_SET);
	if (n64_heap_has(size + 64) && n64_heap_free() >= size + margin)
		live.face = memalign(16, size);
	if (live.face && (fread(live.face, 1, size, file) != size || memcmp(live.face->magic, "H64S", 4) ||
		live.face->version != FACE_VERSION))
	{
		free(live.face);
		live.face = NULL;
	}
	fclose(file);
	if (!live.face)
		return 0;
	data_cache_hit_writeback(live.face, size);
	size = (size - sizeof(*live.face)) / live.face->rows;
	live.sheet = surface_make(live.face->texels, FMT_IA4, size * 2, live.face->rows, size);
	live.which = which;
	live.width = w;
	live.height = h;
	return 1;
}

/* a number as the letters' cells: a count as it is, below 0 too; a time in
seconds, from 1000 on as minutes:seconds; how many */
static int number_text(uint8_t *text, long value, int time)
{
	uint8_t digits[MAXIMUM_TEXT];
	unsigned long v = value < 0 ? 0UL - (unsigned long)value : (unsigned long)value;
	int k = 0, n = 0;

	if (time && value >= 1000)
	{
		digits[k++] = v % 60 % 10;
		digits[k++] = v % 60 / 10;
		digits[k++] = COLON;
		v /= 60;
	}
	do
		digits[k++] = v % 10;
	while (v /= 10);
	if (value < 0)
		text[n++] = MINUS;
	while (k)
		text[n++] = digits[--k];
	return n;
}

/* a text's width in the canvas's pixels, rounded up */
static int text_width(const uint8_t *text, int n, int xs)
{
	int width = live.face->gap * (n - 1) + xs - 1;

	while (n)
		width += live.face->width[text[--n]];
	return width / xs;
}

/* a text from x (the canvas's), its baseline at base */
static void letters(const uint8_t *text, int n, int x, int base, int xs)
{
	const struct face *f = live.face;

	x *= xs;
	for (int i = 0; i < n; i++)
	{
		int s = 0, w = f->width[text[i]];

		for (int k = 0; k < text[i]; k++)
			s += f->width[k] + 2;
		rdpq_texture_rectangle(TILE0, x - 1, base - f->rise, x + w + 1, base - f->rise + f->rows, s, 0);
		x += w + f->gap;
	}
}

/* the layout's margin from an edge of the screen: 3% of the canvas and HUD
INSET (in pixels of 320 across, 240 down), rounded, a half to even */
static int margin_of(int size, int inset, float across)
{
	float v = size * 0.03f + inset * size / across;
	int r = (int)floorf(v + 0.5f);

	return (float)r - v == 0.5f && (r & 1) ? r - 1 : r;
}

static void colour(uint32_t rgb, int alpha)
{
	rdpq_set_prim_color(color_from_packed32(rgb << 8 | alpha));
}

static void draw(const struct shown *shown)
{
	const struct n64_live_score *score = &shown->score;
	const int *rect = shown->rect;
	int wide = live.which & 1, s = live.height >= 480 ? 2 : 1, xs = live.which >> 1 == 1 ? 2 : 1;
	int w = live.width / xs, h = live.height, inset = shown->inset;
	int x0 = rect[0] / xs, x1 = rect[2] / xs, y1 = rect[3];
	int right = (x1 >= w ? w - margin_of(w, inset, 320.f) : x1 - VIEW_EDGE * s) - RIGHT * s;
	int bottom = y1 >= h ? h - margin_of(h, inset, 240.f) : y1 - VIEW_EDGE * s;
	int column, words = 0, columns = BAR_COLUMNS, eights, base[2], count[2];
	uint8_t text[2][MAXIMUM_TEXT], names[2] = {YOU, score->leads ? FIRST : SECOND};

	/* the numbers' column: two digits, wider where the score to win is (its
	digits as 8s, the widest on the way there; none where no score ends the
	game), and wider still for a number past that: it never reaches its word.
	The bars stay under the column's last two digits */
	memset(text[0], 8, sizeof(text[0]));
	column = eights = text_width(text[0], 2, xs);
	for (int k = score->open ? 1 : 0; k < 3; k++)
	{
		int row = k == 2, n = number_text(text[row], k == 0 ? score->limit : k == 1 ? score->mine : score->other, score->time);
		int width;

		count[row] = n;
		for (int i = 0; k == 0 && i < n; i++)
			text[0][i] = text[0][i] < 10 ? 8 : text[0][i];
		width = text_width(text[row], n, xs);
		column = width > column ? width : column;
	}
	/* the words' column: the widest and a space */
	for (uint8_t name = YOU; name <= SECOND; name++)
	{
		int width = text_width(&name, 1, xs);

		words = width > words ? width : words;
	}
	words += (live.face->space + xs - 1) / xs;
	if (score->players > 2)
	{
		/* on the tracker's bottom line; no words where they would come near
		the tracker, nor where the zoom label ("2x") stands */
		float narrow = (float)w / (320 * s);
		int left = x0 + (int)ceilf((TRACKER_LEFT(x0 == 0) + inset + TRACKER_WIDTH * n64_render_hud_squeeze()) * s * narrow);

		bottom = y1 - (TRACKER_BOTTOM(y1 >= h) + inset) * s;
		if (score->zoomed || right - words - column < left + TRACKER_CLEAR * s)
			words = 0;
	}
	base[1] = bottom - BASE * s;
	base[0] = base[1] - ROW * s;

	rdpq_mode_push();
	rdpq_sync_pipe();
	rdpq_set_scissor(rect[0], rect[1], rect[2], rect[3]);
	/* the bars: rectangles in one colour, blended */
	rdpq_mode_begin();
	rdpq_set_mode_standard();
	rdpq_mode_combiner(RDPQ_COMBINER_FLAT);
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_mode_end();
	for (int k = 0; k < 2; k++)
	{
		int x = (right - eights) * xs, y = base[k] + BAR_DOWN * s, lit = 0;
		float ratio = score->limit > 0 ? (float)(k ? score->other : score->mine) / score->limit : 0.f;
		/* (empty below 0, full from 1; in 255ths) */
		int full = ratio <= 0.f ? 0 : ratio >= 1.f ? 255 : (int)(ratio * 255.f + 1e-3f);

		colour(BLUE, SLOT_ALPHA);
		rdpq_fill_rectangle(x, y, x + columns * s * xs, y + BAR_HEIGHT * s);
		/* (the first column from a 255th on) */
		while (lit < columns && (255 * (columns - lit) + columns - 1) / columns + full > 255)
			lit++;
		/* (full at the score to win alone) */
		if (ratio < 1.f && lit == columns)
			lit--;
		colour(k ? PALE : BLUE, BAR_ALPHA);
		if (lit)
			rdpq_fill_rectangle(x, y, x + lit * s * xs, y + BAR_HEIGHT * s);
	}
	/* the letters: opaque texels alone, from the edge's colour (intensity 0)
	to the letter's */
	rdpq_mode_begin();
	rdpq_set_mode_standard();
	rdpq_mode_combiner(RDPQ_COMBINER1((PRIM, ENV, TEX0, ENV), (TEX0, 0, PRIM, 0)));
	rdpq_mode_alphacompare(1);
	rdpq_mode_end();
	rdpq_tex_upload(TILE0, &live.sheet, NULL);
	rdpq_set_env_color(color_from_packed32(NAVY << 8 | 0xFF));
	if (words)
	{
		colour(live.face->words, 255);
		for (int k = 0; k < 2; k++)
			letters(&names[k], 1, right - column - words, base[k], xs);
	}
	colour(live.face->numbers, 255);
	for (int k = 0; k < 2; k++)
		letters(text[k], count[k], right - text_width(text[k], count[k], xs), base[k], xs);
	rdpq_mode_pop();
}

unsigned long n64_live_score_recordings(void)
{
	unsigned long bytes = 0;

	for (int i = 0; i < VIEWS; i++)
		bytes += live.views[i].bytes + live.views[i].last;
	return bytes;
}

int n64_live_score_recorded(int view)
{
	return live.views[view].recording != NULL;
}

void n64_live_score_record(int view, const struct n64_live_score *score)
{
	struct view *v = &live.views[view];
	struct shown now = {.score = *score, .inset = n64_hud_inset()};
	int room;

	n64_hud_view_rect(now.rect);
	v->last = 0;
	if (v->recording)
	{
		if (!memcmp(&now, &v->shown, sizeof(now)))
			return;
		/* (the last one may still be in the RSP's queue) */
		n64_render_park_rdp_output();
		rdpq_call_deferred((void (*)(void *))rspq_block_free, v->recording);
		v->recording = NULL;
		v->last = v->bytes, v->bytes = 0;
	}
	v->shown = now;
	/* (without room for a recording: drawn as it goes, and tried again at
	the next frame) */
	room = n64_heap_has(RECORDING_ROOM);
	if (room)
	{
		v->bytes = n64_uncached_taken();
		rspq_block_begin();
	}
	draw(&now);
	if (room)
	{
		v->recording = rspq_block_end();
		v->bytes = n64_uncached_taken() - v->bytes;
	}
}

void n64_live_score_show(int view)
{
	if (live.views[view].recording)
		rspq_block_run(live.views[view].recording);
}
