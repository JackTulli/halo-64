/*
N64_HUD_ZOOM.C

The zoomed views, the module rom:/hudzoom.dso
(port/n64/game/n64_hud_zoom_module.h; loaded by n64_hud_zoom_stub.c): their
scopes and reticles. The tables are n64_hud_zoom_data.h, the textures
rom:/hudzoom/zoom*.bin (1 to 3 KB a view), both written by
tools/n64/hudzoom/hud_zoom_gen.py.
*/

#include <libdragon.h>
#include <malloc.h>
#include <stdio.h>
#include <string.h>

#include "n64.h"
#include "n64_hud_zoom_data.h"
#include "../game/n64_hud_zoom_module.h"

/* a file: its head (its length, u32; the tables' id and the count of its
textures, u16 each), the textures' records, their texels (hud_zoom_gen.py
write_fs) */
#define HEAD 8
#define RECORD 16

#define BLUE 0x2896FF
#define RED 0xFF0000

enum { MODE_NONE, MODE_CUT, MODE_DARK, MODE_TEXTURE, MODE_SOFT, MODE_STIPPLED = 8 };

static struct
{
	void *data;
	int file; /* the file whose textures are in (load) */
	surface_t textures[ZOOM_TEXTURES];
	/* the display's grid */
	int xs, ws, canvas_w, canvas_h;
	/* the view: a grid pixel's canvas pixels, the aim pixel, the rectangle;
	the scope drawn in it (ZOOM_BITMAP_*) */
	int g, ax, ay, view[4], scope;
	int mode;
} zoom;

static void release(void)
{
	free(zoom.data);
	memset(&zoom, 0, sizeof(zoom));
}

static unsigned word(const uint8_t *p)
{
	return p[0] << 8 | p[1];
}

/* the count of the textures in a file of this length, from its head; 0: not a
file of these tables (it would draw the wrong texels), or not as long as it
says (cut short: what its records point at would be past its end) */
static int file_textures(const uint8_t *head, unsigned long length)
{
	int count = (int)word(head + 6);

	return ((unsigned long)word(head) << 16 | word(head + 2)) == length && word(head + 4) == ZOOM_TABLES_ID &&
		count <= ZOOM_TEXTURES ? count : 0;
}

/* a view's textures; without room that leaves margin bytes: 0 */
static int load(int wide, int many, unsigned long margin)
{
	static const tex_format_t formats[3] = {FMT_I4, FMT_IA4, FMT_I8};
	uint8_t header[HEAD + RECORD * ZOOM_TEXTURES];
	char path[32];
	unsigned long start, end, size;
	int count = 0;
	FILE *file;

	snprintf(path, sizeof(path), ZOOM_FILE, wide, many);
	file = fopen(path, "rb");
	if (!file)
		return 0;
	fseek(file, 0, SEEK_END);
	end = (unsigned long)ftell(file);
	fseek(file, 0, SEEK_SET);
	if (fread(header, 1, sizeof(header), file) == sizeof(header))
		count = file_textures(header, end);
	/* (the texels alone are kept) */
	start = HEAD + RECORD * count;
	size = end - start;
	if (count && n64_heap_has(size + 64) && n64_heap_free() >= size + margin)
		zoom.data = memalign(16, size);
	if (!zoom.data || fseek(file, start, SEEK_SET) || fread(zoom.data, 1, size, file) != size)
	{
		fclose(file);
		release();
		return 0;
	}
	fclose(file);
	data_cache_hit_writeback_invalidate(zoom.data, size);
	for (int i = 0; i < count; i++)
	{
		const uint8_t *e = header + HEAD + RECORD * i;
		unsigned long offset = (unsigned long)word(e + 12) << 16 | word(e + 14);

		if (word(e) < ZOOM_TEXTURES && e[2] < 3)
			zoom.textures[word(e)] = surface_make((uint8_t *)zoom.data + (offset - start), formats[e[2]], word(e + 4),
				word(e + 6), word(e + 8));
	}
	zoom.file = wide * 2 + many;
	return 1;
}

static int prepare(int many, unsigned long margin)
{
	int w, h, wide = n64_render_hud_squeeze() != 1.f, xs, ws;

	n64_render_hud_size(&w, &h);
	xs = h < 480 && w > 320 ? 2 : 1;
	ws = wide || (h >= 480 ? w != 640 : w > 320 && w < 640);
	if (!zoom.data || zoom.file != ws * 2 + many)
	{
		if (zoom.data)
		{
			n64_hud_forget_recordings();
			rspq_wait();
			release();
		}
		if (!load(ws, many, margin))
			return 0;
	}
	zoom.xs = xs;
	zoom.ws = ws;
	zoom.canvas_w = w / xs;
	zoom.canvas_h = h;
	return 1;
}

static const surface_t *texture(int id)
{
	return zoom.textures[id].width ? &zoom.textures[id] : NULL;
}

/* a view's draws begun: the aim pixel in it, no mode set */
static void begin(void)
{
	n64_hud_view_rect(zoom.view);
	zoom.g = zoom.canvas_h >= 480 ? 2 : 1;
	zoom.ax = (zoom.view[0] + zoom.view[2]) / 2 / zoom.xs;
	zoom.ay = (zoom.view[1] + zoom.view[3]) / 2;
	zoom.mode = MODE_NONE;
}

/* MODE_CUT: a texture's texels opaque in the primitive's colour; the rest
the primitive's colour (black, its alpha) over the picture -- MODE_DARK all
of it, MODE_TEXTURE times a texture's intensity, MODE_SOFT that filtered;
MODE_STIPPLED besides: as an ordered stipple, the picture not read (alphas
in eighths) */
static void set_mode(int mode)
{
	int kind = mode & ~MODE_STIPPLED;

	if (zoom.mode == mode)
		return;
	zoom.mode = mode;
	rdpq_sync_pipe();
	rdpq_mode_begin();
	rdpq_set_mode_standard();
	rdpq_mode_filter(kind == MODE_SOFT ? FILTER_BILINEAR : FILTER_POINT);
	if (kind == MODE_DARK)
		rdpq_mode_combiner(RDPQ_COMBINER_FLAT);
	else
		rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, PRIM), (TEX0, 0, PRIM, 0)));
	if (kind == MODE_CUT)
		rdpq_mode_alphacompare(1);
	else if (mode & MODE_STIPPLED)
	{
		rdpq_mode_dithering(DITHER_NONE_BAYER);
		__rdpq_mode_change_som(SOM_ALPHACOMPARE_MASK | SOMX_ALPHACOMPARE, SOM_ALPHACOMPARE_THRESHOLD | SOMX_ALPHACOMPARE);
		rdpq_set_blend_color(RGBA32(0, 0, 0, 8));
	}
	else
		rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_mode_end();
}

static void dark(int alpha)
{
	rdpq_set_prim_color(RGBA32(0, 0, 0, alpha));
}

/* a texture's mirrored rectangles, w x h canvas
pixels each: from x, y; from r mirrored across; those again from b mirrored
down */
static void mirrored(int count, int x, int y, int r, int b, int w, int h, int s0, int t0, int sw, int th)
{
	for (int i = 0; i < count; i++)
	{
		int px = i & 1 ? r : x, py = i & 2 ? b : y, qx = i & 1 ? r - w : x + w, qy = i & 2 ? b - h : y + h;

		rdpq_texture_rectangle_scaled(TILE0, px * zoom.xs, py, qx * zoom.xs, qy, s0, t0, s0 + sw, t0 + th);
	}
}

/* a bitmap tag's kind (ZOOM_BITMAP_*), by its name's hash; -1: none */
static int bitmap_kind(const char *name)
{
	uint32_t h = 2166136261u;

	while (name && *name)
		h = (h ^ (uint8_t)*name++) * 16777619u;
	for (int i = 0; i < ZOOM_NAMES; i++)
	{
		if (zoom_names[i] == h)
			return zoom_name_kinds[i];
	}
	return -1;
}

/* (n64_hud_zoom_module.h) */
static int reticle(const char *bitmap, int sequence, int frame, int ox, int oy, float gx, float gy, int split, int red)
{
	const struct zoom_item *it = NULL;
	const struct zoom_art *a;
	const surface_t *t = texture(ZOOM_TEXTURE_ATLAS);
	int kind = bitmap_kind(bitmap), g, x, y, w;

	if (kind < 0)
		return 0;
	/* (the sniper's dark lines: the scope drew them) */
	if (kind == ZOOM_BITMAP_LINES || kind == ZOOM_BITMAP_LINES_SM)
		return zoom.scope >= ZOOM_BITMAP_SNIPER_MASK;
	for (int i = 0; i < ZOOM_ITEMS && !it; i++)
	{
		const struct zoom_item *k = &zoom_items[i];

		if (k->bitmap == kind && k->sequence == sequence && frame >= k->frame0 && frame <= k->frame1 && k->ox == ox &&
			k->oy == oy)
			it = k;
	}
	if (!it || !t)
		return 0;
	begin();
	g = zoom.g;
	a = &zoom_arts[split + 2 * zoom.ws][it->art];
	w = a->w;
	/* (the overheat dots: frame k, k dots; none at 0) */
	if (it->art == ZOOM_ART_DOTS && (w = 4 * frame - 1) <= 0)
		return 1;
	set_mode(MODE_CUT);
	rdpq_set_prim_color(color_from_packed32((red ? RED : BLUE) << 8 | 0xFF));
	rdpq_tex_upload(TILE0, t, NULL);
	x = zoom.ax + ((int)(it->dx * (zoom.ws ? 0.75f : 1.f)) - a->cx) * g +
		(int)(gx * zoom.canvas_w * (1.f / 640.f) * n64_render_hud_squeeze());
	y = zoom.ay + (it->dy - a->cy) * g + (int)(gy * zoom.canvas_h * (1.f / 480.f));
	mirrored(a->how == ZOOM_QUARTER ? 4 : a->how == ZOOM_HALF ? 2 : 1, x, y, x + (2 * a->cx + 1) * g,
		y + (2 * a->cy + 1) * g, w * g, a->h * g, a->s, a->t, w, a->h);
	n64_hud_state_lost();
	return 1;
}

/* (n64_hud_zoom_module.h; a mask without art, a Custom Edition map's own: the
circle) */
static int scope(const char *mask, int split)
{
	static const uint8_t alphas[3] = {ZOOM_ALPHA_SNIPER_OUT, ZOOM_ALPHA_SNIPER_OUTLINE, ZOOM_ALPHA_SNIPER_LINES};
	int kind = bitmap_kind(mask);
	int circle = kind < ZOOM_BITMAP_SNIPER_MASK, soft = circle && !split;
	int stippled = n64_hud_zoom_shade() == N64_ZOOM_SHADE_DITHER ? MODE_STIPPLED : 0;
	int alpha = circle ? ZOOM_ALPHA_CIRCLE_OUT : ZOOM_ALPHA_SNIPER_OUT;
	const struct zoom_scope *z = &zoom_scopes[split][zoom.ws];
	const surface_t *t = texture(circle ? ZOOM_TEXTURE_CIRCLE : split ? ZOOM_TEXTURE_CORNER_SPLIT : ZOOM_TEXTURE_CORNER);
	const surface_t *ladder = texture(ZOOM_TEXTURE_LADDER);
	int g, x0, y0, x1, y1;

	if (!t || !ladder)
		return 0;
	begin();
	g = zoom.g;
	x0 = zoom.ax + (circle ? -z->circle[0] : z->box[0]) * g;
	y0 = zoom.ay + (circle ? -z->circle[1] : z->box[1]) * g;
	x1 = zoom.ax + (circle ? z->circle[0] : z->box[2]) * g;
	y1 = zoom.ay + (circle ? z->circle[1] : z->box[3]) * g;
	/* the circle: its quarter from the middle outward, twice as large and
	filtered at 1 player; the window: its corners */
	set_mode((soft ? MODE_SOFT : MODE_TEXTURE) | stippled);
	dark(stippled ? 8 : 255);
	rdpq_tex_upload(TILE0, t, NULL);
	if (circle)
		mirrored(4, zoom.ax, zoom.ay, zoom.ax, zoom.ay, x0 - zoom.ax, y0 - zoom.ay, 0, 0, t->width, t->height);
	else
		mirrored(4, x0, y0, x1, y1, z->corner[0] * g, z->corner[1] * g, 0, 0, t->width, t->height);
	/* the rest of the view outside: four bands to its edges */
	set_mode(MODE_DARK | stippled);
	dark(stippled ? (alpha * 8 + 128) >> 8 : alpha);
	{
		const int *v = zoom.view;
		int l = x0 * zoom.xs, r = x1 * zoom.xs;
		const int bands[4][4] = {{v[0], v[1], v[2], y0}, {v[0], y1, v[2], v[3]}, {v[0], y0, l, y1}, {r, y0, v[2], y1}};

		for (int i = 0; i < 4; i++)
		{
			if (bands[i][0] < bands[i][2] && bands[i][1] < bands[i][3])
				rdpq_fill_rectangle(bands[i][0], bands[i][1], bands[i][2], bands[i][3]);
		}
	}
	if (!circle)
	{
		/* the outline's edges and the dark lines, blended either way (a
		stipple breaks a 1-pixel line into dots) */
		set_mode(MODE_DARK);
		for (int i = 0; i < 10; i++)
		{
			const int8_t *q = z->rects[i];

			dark(alphas[q[4]]);
			rdpq_fill_rectangle((zoom.ax + q[0] * g) * zoom.xs, zoom.ay + q[1] * g, (zoom.ax + q[2] * g) * zoom.xs,
				zoom.ay + q[3] * g);
		}
		/* the side frames: the ladder's one period, wrapped down them */
		set_mode(MODE_TEXTURE);
		dark(ZOOM_ALPHA_SNIPER_LINES);
		rdpq_tex_upload(TILE0, ladder, &(rdpq_texparms_t){.t.repeats = REPEAT_INFINITE});
		mirrored(2, zoom.ax - z->bar * g, zoom.ay - z->top * g, zoom.ax + (z->bar + 1) * g, 0, 4 * g,
			(2 * z->top + 1) * g, 0, 0, 4, (2 * z->top + 1) * z->step);
	}
	zoom.scope = kind;
	n64_hud_state_lost();
	return circle ? 1 : 2;
}

const struct n64_hud_zoom_entries n64_hud_zoom_entries = {prepare, release, scope, reticle};
