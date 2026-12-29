/*
N64_LOADING_DRAW.C

The loading screen's module, rom:/loading.dso (n64_loading_module.h): one
drawing of Halo's loading screen. The original (source/interface/
progress_bar.c; the retail game has the same constants) draws, each frame,
its last frame back slightly larger (1/128 of the screen more on each side)
at 90%, and over it the image through a soft mask -- a column 128 of the
screen's 640 units wide at progress x 768 - 128, the sine across it, the
sine to the power 0.75 down it -- tinted blue and as bright as
sin(progress x pi) to the power 0.9: the glow fades in, sweeps from left to
right and fades out, and the kept frames stream outward behind it, building
the lit lines up to white. The N64 keeps no frame. Each drawing here:

1. the image, faint, over the whole screen (the trail's faint ring), from
   the half-size copy, magnified;
2. the glow at 4 earlier places (3, 6, 10 and 15 of the original's 60 Hz
   frames ago, from the drawings' history), from the half-size image
   (softer, as the original's zoomed trail), each 0.9 times dimmer and
   zoomed as the original's for each of those frames;
3. the glow now, from a palette 4 times as bright as the tint, clamped (the
   white the original's build-up gives the brightest lines).

The trail's and the glow's layers are drawn in bands of lines (what TMEM
holds) as texture rectangles in two cycles: the image (its palette) and the
mask, a small texture of on and off texels magnified 16 times across and 64
times down by its tile's shift, whose alpha the bilinear filter makes a ramp
on each side (the original's sines, approximated); the layer is laid over
the picture by that alpha (not added: the RDP's sum is not clamped). A
drawing loads TMEM at most 22 times: the palettes, the mask and 20 bands of
the image (the faint image's blit 6, each trail copy 2, the glow 6); it
draws at most 14 rectangles, and the blit 12 triangles.
*/

#include <libdragon.h>
#include <math.h>

#include "n64.h"
#include "n64_loading_module.h"

#define PI 3.14159265f
/* the original's kept frame, a frame: 1/128 overscan each way, its texture
coordinates 3 to 637 of 640 across */
#define TRAIL_ZOOM_X 1.0173f
#define TRAIL_ZOOM_Y 1.0078f
/* the faint whole image (the original's mask is 5/255 outside the column,
summed by its trail), and the least of it: the image shows at once, before
the glow has faded in */
#define FAINT 0.07f
#define FAINT_LEAST 0.6f

/* a layer: the image (or its half size), the glow's place (the progress as
shown), its strength (0 to 1), its zoom about the screen's middle; the
picture's pixels for one of 320x240 (a display made in more detail) */
struct layer
{
	const uint8_t *image;
	int half;
	float place, strength, zoom_x, zoom_y;
	float scale_x, scale_y;
};

/* the mask: 5 x 5 texels, the middle 3 x 3 on (palette 2: index 0
transparent, 1 opaque), in TMEM after the image's band; magnified 16 times
across (the column's 64 pixels: 4 texels) and 64 times down (4 texels for
the 240 lines, 8 lines above), the bilinear filter ramps its alpha from 0 to
1 over the outer texel on each side */
#define MASK_TMEM 1920
static const uint8_t mask_texels[5 * 8] __attribute__((aligned(8))) = {
	0, 0, 0, 0, 0, 0, 0, 0,
	0x01, 0x11, 0, 0, 0, 0, 0, 0,
	0x01, 0x11, 0, 0, 0, 0, 0, 0,
	0x01, 0x11, 0, 0, 0, 0, 0, 0,
	0, 0, 0, 0, 0, 0, 0, 0};
/* (the texture coordinates offset so that the mask's tile never starts
left of 0: S = the image's x + 128 pixels, T = its y + 8 lines) */
#define OFFSET_S 128
#define OFFSET_T 8

/* 5 bits of a colour channel (0 to 1, clamped) */
static unsigned channel(float value)
{
	return (unsigned)(fminf(value, 1.f) * 31.f + 0.5f);
}

static void make_palette(uint16_t *palette, float gain)
{
	for (int i = 0; i < 16; i++)
	{
		/* (the original's tint of a level: red a quarter, green a half;
		RGBA 5551) */
		float level = i * 16 / 255.f * gain;

		palette[i] = channel(level * 0.25f) << 11 | channel(level * 0.5f) << 6 | channel(level) << 1 | 1;
	}
}

static int prepare(struct n64_loading_state *state, uint8_t *data, unsigned long room)
{
	long file;
	int read;

	if (room < N64_LOADING_FILE_BYTES + N64_LOADING_PALETTE_BYTES + 16 || (file = n64_file_open(N64_LOADING_IMAGE)) < 0)
		return 0;
	read = n64_file_read(file, data, N64_LOADING_FILE_BYTES) == N64_LOADING_FILE_BYTES;
	n64_file_close(file);
	/* (what the RDP reads: in memory, not only in the data cache) */
	data_cache_hit_writeback(data, N64_LOADING_FILE_BYTES);
	if (!read || ((uint32_t *)data)[0] != N64_LOADING_MAGIC ||
		((uint32_t *)data)[1] != ((N64_LOADING_WIDTH << 16) | N64_LOADING_HEIGHT))
		return 0;
	state->image = data + 16;
	state->half = state->image + N64_LOADING_IMAGE_BYTES;
	/* (written uncached: no line of what this memory held before left in
	the data cache to be written over them later) */
	data_cache_hit_invalidate(data + ((N64_LOADING_FILE_BYTES + 15) & ~15UL), N64_LOADING_PALETTE_BYTES);
	state->palettes = UncachedAddr(data + ((N64_LOADING_FILE_BYTES + 15) & ~15UL));
	/* palette 0 the tint (the faint image), palette 1 four times as bright,
	palette 2 the mask's */
	make_palette(state->palettes, 1.f);
	make_palette(state->palettes + 16, 4.f);
	for (int i = 0; i < 16; i++)
		state->palettes[32 + i] = i ? 0xFFFF : 0;
	return 1;
}

/* (rdpq_mode_tlut's and rdpq_set_tile_size_fx's, without the copies of them
the program would keep for the module) */
static void mode_tlut(void)
{
	__rdpq_mode_change_som(SOM_TLUT_MASK, (uint64_t)TLUT_RGBA16 << SOM_TLUT_SHIFT);
}

static void tile_size(rdpq_tile_t tile, unsigned s0, unsigned t0, unsigned s1, unsigned t1)
{
	extern void __rdpq_write8_syncchange(uint32_t, uint32_t, uint32_t, uint32_t);

	__rdpq_write8_syncchange(RDPQ_CMD_SET_TILE_SIZE, (s0 & 0xFFF) << 12 | (t0 & 0xFFF),
		(tile & 7) << 24 | ((s1 - 4) & 0xFFF) << 12 | ((t1 - 4) & 0xFFF), AUTOSYNC_TILE(tile));
}

/* the glow's place and strength at a time before the latest drawing (ticks
ago), from the drawings: 0 when none is that old */
static int earlier(const struct n64_loading_state *state, unsigned long ago, float *place, float *strength)
{
	for (int i = 0; i + 1 < state->drawings; i++)
	{
		/* (how long before the latest drawing this one and the one before
		it were) */
		unsigned long near = TICKS_DISTANCE(state->times[i], state->times[0]),
			far = TICKS_DISTANCE(state->times[i + 1], state->times[0]);

		if (ago >= near && ago <= far)
		{
			float f = far > near ? (float)(ago - near) / (float)(far - near) : 0.f;

			*place = state->places[i] + (state->places[i + 1] - state->places[i]) * f;
			*strength = state->glows[i] + (state->glows[i + 1] - state->glows[i]) * f;
			return 1;
		}
	}
	return 0;
}

static void draw_layer(const struct n64_loading_state *state, const struct layer *layer)
{
	static const rdpq_tileparms_t mask_full = {.palette = 2, .s = {.clamp = true, .shift = 4}, .t = {.clamp = true,
		.shift = 6}};
	static const rdpq_tileparms_t mask_half = {.palette = 2, .s = {.clamp = true, .shift = 3}, .t = {.clamp = true,
		.shift = 5}};
	/* the column, in the image's pixels (320 across): its mask's 64, cut to
	the image; its bands of lines (1640 or 1464 bytes of TMEM) */
	float left = (layer->place * 768.f - 128.f) * 0.5f;
	int from = (int)fmaxf(0.f, floorf(left)), to = (int)fminf((float)N64_LOADING_WIDTH, ceilf(left + 64.f));
	int scale = layer->half ? 2 : 1, texels_across = N64_LOADING_WIDTH / scale, texels_down = N64_LOADING_HEIGHT / scale;
	int band = layer->half ? 60 : 40;
	surface_t texture = surface_make((void *)layer->image, FMT_CI4, texels_across, texels_down, texels_across / 2);
	/* (a column x, y of the image on the screen: squeezed to 240 across for
	a 16:9 television, zoomed about the screen's middle, scaled to the
	picture) */
	float screen_from = state->widescreen ? 40.f + from * 0.75f : from, screen_to = state->widescreen ? 40.f + to * 0.75f : to;
	float x0 = (160.f + (screen_from - 160.f) * layer->zoom_x) * layer->scale_x,
		x1 = (160.f + (screen_to - 160.f) * layer->zoom_x) * layer->scale_x;

	if (layer->strength < 1.f / 255.f || to <= from)
		return;
	/* (the mask's place: its first texel at the column's left, in quarter
	texels) */
	uint16_t mask_s = (uint16_t)((left + OFFSET_S) / 16.f * 4.f + 0.5f);

	rdpq_set_prim_color(RGBA32(255, 255, 255, (uint8_t)(fminf(layer->strength, 1.f) * 255.f + 0.5f)));
	for (int top = 0; top < texels_down; top += band)
	{
		/* (4-bit texels load in pairs: the band from an even texel, as
		rdpq_tex_upload_sub sets its tile) */
		int s0 = (from / scale) & ~1, s1 = (to + scale - 1) / scale + 1, bottom = top + band < texels_down ? top + band : texels_down,
			last = bottom + 1 < texels_down ? bottom + 1 : texels_down;
		float y0 = (120.f + (top * scale - 120.f) * layer->zoom_y) * layer->scale_y,
			y1 = (120.f + (bottom * scale - 120.f) * layer->zoom_y) * layer->scale_y;

		if (s1 > texels_across)
			s1 = texels_across;
		rdpq_tex_upload_sub(TILE0, &texture, &(rdpq_texparms_t){.palette = 1}, s0, top, s1, last);
		/* (the image's tile at the offset coordinates the mask's share; the
		mask's tile set again after each band, whose load used TILE1) */
		tile_size(TILE0, (s0 + OFFSET_S / scale) * 4, (top + OFFSET_T / scale) * 4,
			(((s1 + 1) & ~1) + OFFSET_S / scale) * 4, (last + OFFSET_T / scale) * 4);
		rdpq_set_tile(TILE1, FMT_CI4, MASK_TMEM, 8, layer->half ? &mask_half : &mask_full);
		tile_size(TILE1, mask_s, 0, mask_s + 5 * 4, 5 * 4);
		rdpq_texture_rectangle_scaled(TILE0, x0, y0, x1, y1,
			(float)from / scale + OFFSET_S / scale, (float)top + OFFSET_T / scale,
			(float)to / scale + OFFSET_S / scale, (float)bottom + OFFSET_T / scale);
	}
}

static void draw(struct n64_loading_state *state, surface_t *picture, unsigned long now)
{
	static const float trail_ages[4] = {15.f, 10.f, 6.f, 3.f};
	float seconds = state->drawings ? TICKS_DISTANCE(state->times[0], now) / (float)TICKS_PER_SECOND : 0.f;
	float strength, faint, scale_x = picture->width / (float)N64_LOADING_WIDTH,
		scale_y = picture->height / (float)N64_LOADING_HEIGHT;
	/* (the faint image from the half-size copy, magnified: a quarter of the
	texture loads, and softer, as the original's trail smears it) */
	surface_t half = surface_make((void *)state->half, FMT_CI4, N64_LOADING_WIDTH / 2, N64_LOADING_HEIGHT / 2,
		N64_LOADING_WIDTH / 4);

	/* the glow follows the progress as the original's does at 60 Hz (a
	fifth of the way a frame, with a wobble of 0.05 at 0.01 a frame), by
	the time since the last drawing */
	if (seconds > 0.5f)
		seconds = 0.5f;
	state->wobble += 0.6f * seconds;
	state->shown += (state->progress + sinf(state->wobble) * 0.05f - state->shown) * (1.f - powf(0.8f, 60.f * seconds));
	state->shown = fminf(fmaxf(state->shown, 0.f), 1.f);
	strength = powf(fmaxf(sinf(state->shown * PI), 0.f), 0.9f);
	for (int i = N64_LOADING_HISTORY - 1; i > 0; i--)
	{
		state->times[i] = state->times[i - 1];
		state->places[i] = state->places[i - 1];
		state->glows[i] = state->glows[i - 1];
	}
	state->times[0] = now;
	state->places[0] = state->shown;
	state->glows[0] = strength;
	if (state->drawings < N64_LOADING_HISTORY)
		state->drawings++;

	rdpq_attach(picture, NULL);
	/* 1. the faint image, opaque (and black beside it on a 16:9 television) */
	rdpq_set_mode_standard();
	mode_tlut();
	rdpq_mode_dithering(DITHER_SQUARE_SQUARE);
	rdpq_mode_filter(FILTER_BILINEAR);
	rdpq_mode_combiner(RDPQ_COMBINER1((TEX0, ZERO, PRIM, ZERO), (ZERO, ZERO, ZERO, ONE)));
	rdpq_tex_upload_tlut(state->palettes, 0, 48);
	faint = FAINT * fmaxf(strength, FAINT_LEAST) * 255.f;
	rdpq_set_prim_color(RGBA32((uint8_t)faint, (uint8_t)faint, (uint8_t)faint, 255));
	rdpq_tex_blit(&half, (state->widescreen ? 40.f : 0.f) * scale_x, 0.f, &(rdpq_blitparms_t){
		.scale_x = (state->widescreen ? 1.5f : 2.f) * scale_x, .scale_y = 2.f * scale_y, .filtering = true});
	if (state->widescreen)
	{
		/* (black beside it) */
		static const rdpq_trifmt_t flat = {.pos_offset = 0, .shade_offset = -1, .tex_offset = -1, .z_offset = -1};
		float w = picture->width, h = picture->height, left = 40 * scale_x, right = 280 * scale_x;

		rdpq_mode_combiner(RDPQ_COMBINER_FLAT);
		rdpq_set_prim_color(RGBA32(0, 0, 0, 255));
		rdpq_triangle(&flat, (float[]){0, 0}, (float[]){left, 0}, (float[]){left, h});
		rdpq_triangle(&flat, (float[]){0, 0}, (float[]){left, h}, (float[]){0, h});
		rdpq_triangle(&flat, (float[]){right, 0}, (float[]){w, 0}, (float[]){w, h});
		rdpq_triangle(&flat, (float[]){right, 0}, (float[]){w, h}, (float[]){right, h});
		rdpq_set_scissor(left, 0, right, picture->height);
	}
	/* 2. and 3. the trail, the oldest first, then the glow: laid over the
	picture by the mask's alpha */
	rdpq_set_mode_standard();
	mode_tlut();
	rdpq_mode_dithering(DITHER_SQUARE_SQUARE);
	rdpq_mode_filter(FILTER_BILINEAR);
	rdpq_mode_combiner(RDPQ_COMBINER1((ZERO, ZERO, ZERO, TEX0), (TEX1, ZERO, PRIM, ZERO)));
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	{
		surface_t mask = surface_make((void *)mask_texels, FMT_CI4, 16, 5, 8);

		rdpq_tex_upload(TILE2, &mask, &(rdpq_texparms_t){.tmem_addr = MASK_TMEM, .palette = 2});
	}
	for (int i = 0; i < 4; i++)
	{
		float place, glow, age = trail_ages[i];

		if (earlier(state, TICKS_FROM_US((unsigned long)(age * 1e6f / 60.f)), &place, &glow))
			draw_layer(state, &(struct layer){.image = state->half, .half = 1, .place = place,
				.strength = glow * powf(0.9f, age), .zoom_x = powf(TRAIL_ZOOM_X, age),
				.zoom_y = powf(TRAIL_ZOOM_Y, age), .scale_x = scale_x, .scale_y = scale_y});
	}
	draw_layer(state, &(struct layer){.image = state->image, .place = state->shown, .strength = strength,
		.zoom_x = 1.f, .zoom_y = 1.f, .scale_x = scale_x, .scale_y = scale_y});
	if (state->widescreen)
		rdpq_set_scissor(0, 0, picture->width, picture->height);
}

static void step(struct n64_loading_state *state, float progress, unsigned long gap)
{
	unsigned long now = TICKS_READ();

	if (progress > state->progress)
		state->progress = progress;
	if (state->drawings && TICKS_DISTANCE(state->times[0], now) < (int32_t)TICKS_FROM_MS(gap))
		return;
	draw(state, display_get(), now);
	rdpq_detach_show();
}

const struct n64_loading_entries n64_loading_entries = {prepare, step};
