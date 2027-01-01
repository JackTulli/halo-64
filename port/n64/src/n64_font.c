/*
N64_FONT.C

Halo's fonts (tools/n64/ui.py: rom:/fonts/<name>.sprite, an I8 atlas of
the glyphs' 8-bit coverage, and <name>.glyphs, where each glyph is), drawn
as Halo's draw_string does: a glyph at the cursor less its origin, the
cursor on the baseline, moved on by the glyph's width. An IA4 atlas (the
HUD's faces) has the letters' dark edge in it: its intensity goes from the
edge's colour to the text's, its alpha is the letter with its edge.
*/

#include <libdragon.h>
#include <malloc.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "n64.h"
#include "n64_text_glass.h"

#define FIRST_CHARACTER 32
#define CHARACTER_COUNT 95

struct glyph
{
	uint16_t x, y;
	uint8_t width, height;
	int8_t origin_x, origin_y;
	uint8_t advance;
	uint8_t present;
};

struct n64_font
{
	sprite_t *atlas;
	short ascent, descent;
	struct glyph glyphs[CHARACTER_COUNT];
};

struct n64_font *n64_font_load(const char *name)
{
	char path[64];
	struct n64_font *font;
	FILE *file;
	uint8_t header[10];

	font = n64_menu_alloc(sizeof(*font));
	if (!font)
		return NULL;
	memset(font, 0, sizeof(*font));
	snprintf(path, sizeof(path), "rom:/fonts/%s.sprite", name);
	font->atlas = n64_menu_sprite_load(path);
	snprintf(path, sizeof(path), "rom:/fonts/%s.glyphs", name);
	file = fopen(path, "rb");
	if (!font->atlas || !file || fread(header, 1, sizeof(header), file) != sizeof(header) || memcmp(header, "H64F", 4))
	{
		if (file)
			fclose(file);
		if (font->atlas)
			n64_menu_sprite_free(font->atlas);
		n64_menu_free(font);
		debugf("n64: no font %s\n", name);
		return NULL;
	}
	font->ascent = (int16_t)((header[4] << 8) | header[5]);
	font->descent = (int16_t)((header[6] << 8) | header[7]);
	for (int i = 0, count = (header[8] << 8) | header[9]; i < count; i++)
	{
		uint8_t raw[12];
		int code;

		if (fread(raw, 1, sizeof(raw), file) != sizeof(raw))
			break;
		code = (raw[0] << 8) | raw[1];
		if (code < FIRST_CHARACTER || code >= FIRST_CHARACTER + CHARACTER_COUNT)
			continue;
		struct glyph *g = &font->glyphs[code - FIRST_CHARACTER];

		g->x = (raw[2] << 8) | raw[3];
		g->y = (raw[4] << 8) | raw[5];
		g->width = raw[6];
		g->height = raw[7];
		g->origin_x = (int8_t)raw[8];
		g->origin_y = (int8_t)raw[9];
		g->advance = raw[10];
		g->present = 1;
	}
	fclose(file);
	return font;
}

void n64_font_free(struct n64_font *font)
{
	if (!font)
		return;
	n64_menu_sprite_free(font->atlas);
	n64_menu_free(font);
}

int n64_font_height(const struct n64_font *font)
{
	return font ? font->ascent + font->descent : 8;
}

int n64_font_ascent(const struct n64_font *font)
{
	return font ? font->ascent : 8;
}

/* how far a capital rises above the baseline (H's), less than the ascent,
which leaves room for accents */
int n64_font_cap_height(const struct n64_font *font)
{
	const struct glyph *h;

	if (!font)
		return 8;
	h = &font->glyphs['H' - FIRST_CHARACTER];
	return h->present && h->origin_y > 0 ? h->origin_y : font->ascent;
}

/* the glyphs' extents: the tallest one's top above the baseline, the
lowest one's bottom below it (a row of text needs both) */
void n64_font_extents(const struct n64_font *font, int *top, int *bottom)
{
	*top = font ? font->ascent : 8;
	*bottom = font ? font->descent : 0;
	if (!font)
		return;
	*top = *bottom = 0;
	for (int i = 0; i < CHARACTER_COUNT; i++)
	{
		const struct glyph *g = &font->glyphs[i];

		if (!g->present || !g->height)
			continue;
		if (g->origin_y > *top)
			*top = g->origin_y;
		if (g->height - g->origin_y > *bottom)
			*bottom = g->height - g->origin_y;
	}
}

/* a character's pixels from the cursor on the baseline: its left, its top,
its width and height (0: none) */
void n64_font_box(const struct n64_font *font, int c, int box[4])
{
	const struct glyph *g = &font->glyphs[c >= FIRST_CHARACTER && c < FIRST_CHARACTER + CHARACTER_COUNT ? c - FIRST_CHARACTER : 0];

	box[0] = -g->origin_x;
	box[1] = -g->origin_y;
	box[2] = g->width;
	box[3] = g->height;
}

/* where a text's first glyph's ink starts, in pixels right of the cursor:
its box's first column with a texel at least a quarter covered (the atlas
I8 or I4; IA4: a quarter of the way from the edge's colour to the text's), less
its origin; 0 without one */
__attribute__((cold)) int n64_font_ink_left(const struct n64_font *font, const char *text)
{
	const struct glyph *g;
	surface_t atlas;
	int c = (unsigned char)text[0], four;

	if (!font || c < FIRST_CHARACTER || c >= FIRST_CHARACTER + CHARACTER_COUNT)
		return 0;
	g = &font->glyphs[c - FIRST_CHARACTER];
	if (!g->present)
		return 0;
	atlas = sprite_get_pixels(font->atlas);
	four = TEX_FORMAT_BITDEPTH(surface_get_format(&atlas)) == 4;
	for (int i = 0; i < g->width; i++)
	{
		int x = g->x + i;

		for (int j = 0; j < g->height; j++)
		{
			const uint8_t *row = (const uint8_t *)atlas.buffer + (g->y + j) * atlas.stride;

			if (four ? ((row[x >> 1] >> ((x & 1) ? 0 : 4)) & 0xF) >= 4 : row[x] >= 64)
				return i - g->origin_x;
		}
	}
	return 0;
}

int n64_text_width(const struct n64_font *font, const char *text)
{
	int width = 0;

	if (!font)
		return (int)strlen(text) * 8;
	for (; *text; text++)
	{
		int c = (unsigned char)*text;

		if (c >= FIRST_CHARACTER && c < FIRST_CHARACTER + CHARACTER_COUNT)
			width += font->glyphs[c - FIRST_CHARACTER].advance;
	}
	return width;
}

/* text with its baseline at y; color 0xAARRGGBB */
void n64_text_draw(const struct n64_font *font, int x, int y, unsigned long color, const char *text)
{
	n64_text_draw_scaled(font, (float)x, y, color, text, 1.f);
}

/* the edge of an IA4 atlas's letters: a dark blue */
#define EDGE_COLOR 0x001430u

/* text squeezed across by x_scale (the anamorphic picture's 3/4: a wide
screen stretches it back), its glyphs filtered; at 1, as it always was */
void n64_text_draw_scaled(const struct n64_font *font, float x, int y, unsigned long color, const char *text,
	float x_scale)
{
	n64_text_draw_on(font, x, y, color, N64_NO_GROUND, text, x_scale, NULL);
}

/* a see-through text's letters (N64_GLASS), the mode and the palette set:
band by band, a band's letters all before the next is loaded. top, bottom:
the band that TMEM holds already */
static void glass_letters(const struct n64_font *font, const surface_t *atlas, float x, int y, const char *text,
	int band_rows, int top, int bottom, const void **held)
{
	int first_top = top, first_bottom = bottom, done = 0;

	for (int band = 0;; band++)
	{
		int next = atlas->height;
		float pen = x;

		for (const char *t = text; *t; t++)
		{
			int c = (unsigned char)*t - FIRST_CHARACTER;
			const struct glyph *g;

			if (c < 0 || c >= CHARACTER_COUNT)
				continue;
			g = &font->glyphs[c];
			if (g->present && g->width && g->height && g->height <= band_rows && g->y + g->height > done &&
				!(band && g->y >= first_top && g->y + g->height <= first_bottom))
			{
				if (g->y >= top && g->y + g->height <= bottom)
					rdpq_texture_rectangle(TILE0, pen - g->origin_x, y - g->origin_y, pen - g->origin_x + g->width,
						y - g->origin_y + g->height, g->x, g->y);
				else if (g->y < next)
					next = g->y;
			}
			pen += g->advance;
		}
		if (next == atlas->height)
			return;
		if (band)
			done = bottom;
		/* (the whole atlas where it fits) */
		top = atlas->height <= band_rows ? 0 : next;
		bottom = top + band_rows < atlas->height ? top + band_rows : atlas->height;
		rdpq_tex_upload_sub(TILE0, atlas, NULL, 0, top, atlas->width, bottom);
		if (held)
			*held = (char *)atlas->buffer + top * atlas->stride;
	}
}

/* the band that `held` stands for: how many rows of the atlas it loaded, and
whether the palette stands above them */
static int held_rows, held_glass;

/* the same on a ground of one colour, 0xRRGGBB: an IA4 atlas's letters
without their edge, their soft pixels toward the ground's colour; held: the
band's first texels, if TMEM holds one from the text before */
void n64_text_draw_on(const struct n64_font *font, float x, int y, unsigned long color, unsigned long ground,
	const char *text, float x_scale, const void **held)
{
	surface_t atlas;
	int squeezed = x_scale != 1.f, edged, glass;

	if (!font)
	{
		n64_plain_text(x, y, "%s", text);
		return;
	}
	atlas = sprite_get_pixels(font->atlas);
	edged = surface_get_format(&atlas) == FMT_IA4;
	/* (a face drawn as it is: only such a one has an edge) */
	glass = edged && !squeezed && ground == N64_GLASS;
	if (ground == N64_GLASS)
		ground = N64_NO_GROUND;
	/* (as I4 the texel's intensity is its alpha too: the edge is under 0x60) */
	if (glass || (edged && ground != N64_NO_GROUND))
		atlas = surface_make(atlas.buffer, glass ? FMT_CI4 : FMT_I4, atlas.width, atlas.height, atlas.stride);
	rdpq_sync_pipe();
	/* (one batch of mode changes: the RSP works the render mode out once) */
	rdpq_mode_begin();
	rdpq_set_mode_standard();
	/* the colour, the glyph's coverage as alpha; with the edge, the colour
	from the edge's to the text's, and nothing to blend at full strength */
	if (edged)
		rdpq_mode_combiner(RDPQ_COMBINER1((PRIM, ENV, TEX0, ENV), (TEX0, 0, PRIM, 0)));
	else
		rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, PRIM), (TEX0, 0, PRIM, 0)));
	if (edged && (glass || color >> 24 == 0xFF))
		rdpq_mode_alphacompare(ground == N64_NO_GROUND ? 1 : 0x60);
	if (!edged || glass || color >> 24 != 0xFF)
		rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	if (glass)
		rdpq_mode_tlut(TLUT_IA16);
	rdpq_mode_filter(squeezed ? FILTER_BILINEAR : FILTER_POINT);
	rdpq_mode_end();
	rdpq_set_prim_color(RGBA32((color >> 16) & 0xFF, (color >> 8) & 0xFF, color & 0xFF, color >> 24));
	if (edged)
	{
		if (ground == N64_NO_GROUND)
			ground = EDGE_COLOR;
		rdpq_set_env_color(RGBA32((ground >> 16) & 0xFF, (ground >> 8) & 0xFF, ground & 0xFF, 0xFF));
	}
	/* rdpq_tex_blit loaded each glyph on its own, the texture loader's work
	on the CPU per character. A band of the atlas's rows (as many as TMEM
	holds) is loaded instead, and each glyph in it drawn as the blit drew
	it -- the same rectangle and texels, point sampled at whole pixels --
	the next band loaded when a glyph lies outside it */
	int pitch = (TEX_FORMAT_PIX2BYTES(surface_get_format(&atlas), atlas.width) + 7) & ~7;
	int band_rows = (glass ? 2048 : 4096) / pitch;
	int band_top = -1, band_bottom = -1;

	/* (the band of the text before: the tile alone set again, for the
	letters are read as IA4 or as I4) */
	if (held && *held >= atlas.buffer && (char *)*held < (char *)atlas.buffer + atlas.height * atlas.stride)
	{
		band_top = ((char *)*held - (char *)atlas.buffer) / atlas.stride;
		band_bottom = band_top + (band_rows < held_rows ? band_rows : held_rows);
		if (band_bottom > atlas.height)
			band_bottom = atlas.height;
		rdpq_set_tile(TILE0, surface_get_format(&atlas), 0, pitch, NULL);
	}
	if (glass)
	{
		if (band_top < 0 || !held_glass)
			text_glass_load();
		held_rows = band_rows;
		held_glass = 1;
		glass_letters(font, &atlas, x, y, text, band_rows, band_top, band_bottom, held);
		return;
	}
	for (; *text; text++)
	{
		int c = (unsigned char)*text;
		const struct glyph *g;

		if (c < FIRST_CHARACTER || c >= FIRST_CHARACTER + CHARACTER_COUNT)
			continue;
		g = &font->glyphs[c - FIRST_CHARACTER];
		if (g->present && g->width && g->height)
		{
			if (g->height > band_rows)
			{
				band_top = band_bottom = -1;
				if (held)
					*held = NULL;
				rdpq_tex_blit(&atlas, x - g->origin_x * x_scale, y - g->origin_y, &(rdpq_blitparms_t){
					.s0 = g->x, .t0 = g->y, .width = g->width, .height = g->height,
					.scale_x = squeezed ? x_scale : 0.f,
				});
			}
			else
			{
				if (g->y < band_top || g->y + g->height > band_bottom)
				{
					/* (the whole atlas where it fits) */
					band_top = atlas.height <= band_rows ? 0 : g->y;
					band_bottom = band_top + band_rows < atlas.height ? band_top + band_rows : atlas.height;
					rdpq_tex_upload_sub(TILE0, &atlas, NULL, 0, band_top, atlas.width, band_bottom);
					held_rows = band_rows;
					held_glass = 0;
					if (held)
						*held = (char *)atlas.buffer + band_top * atlas.stride;
				}
				if (squeezed)
					rdpq_texture_rectangle_scaled(TILE0, x - g->origin_x * x_scale, y - g->origin_y,
						x + (g->width - g->origin_x) * x_scale, y - g->origin_y + g->height,
						g->x, g->y, g->x + g->width, g->y + g->height);
				else
					rdpq_texture_rectangle(TILE0, x - g->origin_x, y - g->origin_y,
						x - g->origin_x + g->width, y - g->origin_y + g->height, g->x, g->y);
			}
		}
		x += g->advance * x_scale;
	}
}

/* ---------- plain text: the FPS counter's lines, and a text whose own font
is not there. libdragon's built-in font (monogram by datagoblin, CC0: 6
pixels across), drawn with the commands that its rdpq_text_printf gives for
a line of ASCII without a style, width or wrapping; its text, paragraph and
font code (17 KB more, for any font and layout) is not in the program. Only
the font's data is linked: its file's (libdragon's rdpq_font_internal.h,
version 11) fixed places are read here */
extern unsigned char __fontdb_monogram[];
#define PLAIN_GLYPHS 0x70 /* the glyphs from the space on */
#define PLAIN_ATLAS 0x580 /* the sprite: CI4, a letter in each two bits */
#define PLAIN_ATLAS_BYTES 1832
#define PLAIN_ASCENT 11
#define PLAIN_DESCENT (-2)

struct plain_glyph
{
	uint8_t advance;
	int8_t left, top, right, bottom; /* from the cursor on the baseline */
	uint8_t s, t;
	uint8_t atlas : 6, tile : 2; /* (one atlas; the two bits' tile) */
};
_Static_assert(sizeof(struct plain_glyph) == 8, "a glyph of libdragon's fonts");

/* the font's mode and texture, recorded once */
static rspq_block_t *plain_setup;

__attribute__((cold)) void n64_plain_text_load(void)
{
	sprite_t *sprite;
	surface_t atlas;

	assertf(!memcmp(__fontdb_monogram, "FNT\v", 4), "libdragon's built-in font has changed (n64_font.c)");
	sprite = sprite_load_buf(__fontdb_monogram + PLAIN_ATLAS, PLAIN_ATLAS_BYTES);
	atlas = sprite_get_pixels(sprite);
	rspq_block_begin();
	rdpq_mode_begin();
		rdpq_set_mode_standard();
		rdpq_mode_combiner(RDPQ_COMBINER1((PRIM,ENV,TEX0,ENV), (TEX0,0,PRIM,0)));
		rdpq_mode_antialias(AA_REDUCED);
		rdpq_mode_tlut(TLUT_IA16);
	rdpq_mode_end();
	/* (the alpha times the coverage: what is clear in the texture stays so) */
	rdpq_change_other_modes_raw(SOM_BLALPHA_MASK, SOM_BLALPHA_CVG_TIMES_CC);
	rdpq_tex_upload_tlut(sprite_get_palette(sprite), 0, 32);
	rdpq_tex_multi_begin();
	rdpq_tex_upload(TILE0, &atlas, NULL);
	rdpq_tex_reuse(TILE1, &(rdpq_texparms_t){.palette = 1});
	rdpq_tex_multi_end();
	rdpq_sync_load();
	plain_setup = rspq_block_end();
}

static const struct plain_glyph *plain_glyph(char c)
{
	return c >= FIRST_CHARACTER && c < FIRST_CHARACTER + CHARACTER_COUNT ?
		(const struct plain_glyph *)(__fontdb_monogram + PLAIN_GLYPHS) + (c - FIRST_CHARACTER) : NULL;
}

/* a line of text from x on, y its baseline */
__attribute__((cold)) void n64_plain_text(float x, float y, const char *format, ...)
{
	char text[128];
	va_list arguments;
	int cursor = 0, left = 0, right = 0, letters = 0;

	va_start(arguments, format);
	vsnprintf(text, sizeof(text), format, arguments);
	va_end(arguments);
	for (const char *c = text; *c; c++)
	{
		const struct plain_glyph *g = plain_glyph(*c);

		if (!g)
			continue;
		if (g->right) /* (the space has none) */
		{
			if (!letters++)
				left = cursor + g->left;
			right = cursor + g->right;
		}
		cursor += g->advance;
	}
	if (!letters)
		return;
	/* (behind the text a box that changes only the coverage, so that the
	VI's anti-aliasing takes no pixel of it) */
	rdpq_mode_begin();
		rdpq_set_mode_standard();
		rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
		rdpq_mode_combiner(RDPQ_COMBINER1((0,0,0,0), (0,0,0,0)));
	rdpq_mode_end();
	rdpq_fill_rectangle(x + left - 3, y - PLAIN_ASCENT - 1, x + right + 6, y - PLAIN_DESCENT + 1 + 2);
	rspq_block_run(plain_setup);
	rdpq_set_env_color(RGBA32(0x40, 0x40, 0x40, 0x40));
	rdpq_set_prim_color(RGBA32(0xFF, 0xFF, 0xFF, 0xFF));
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	cursor = 0;
	for (const char *c = text; *c; c++)
	{
		const struct plain_glyph *g = plain_glyph(*c);

		if (!g)
			continue;
		if (g->right)
		{
			float at = x + (cursor + g->left), top = y + g->top;

			rdpq_texture_rectangle((rdpq_tile_t)g->tile, at, top, at + (g->right - g->left), top + (g->bottom - g->top),
				g->s, g->t);
		}
		cursor += g->advance;
	}
}
