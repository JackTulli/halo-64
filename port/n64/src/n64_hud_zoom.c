/*
N64_HUD_ZOOM.C

HUD STYLE ORIGINAL's zoomed views, the module rom:/hudzoom.dso
(port/n64/game/n64_hud_zoom_module.h; loaded by n64_hud_zoom_stub.c): HUD
STYLE 64's scopes and reticles (n64_hud64.c n64_hud64_scope and
n64_hud64_reticle: the same rectangles, modes and alphas) without that
style's module, which is ten times as large. The tables are the style's
(n64_hud64_data.h), the texels the end of its context files
(rom:/hud64/c*.bin: the reticles' and the scopes' textures, 1 to 3 KB).
*/

#include <libdragon.h>
#include <malloc.h>
#include <stdio.h>
#include <string.h>

#include "n64.h"
#include "n64_hud64_data.h"
#include "../game/n64_hud_zoom_module.h"

#define FIRST HUD64_TEX_RET_FIRST
#define TEXTURES (HUD64_TEXTURE_COUNT - FIRST)
/* a context file's header and its entries (16 bytes each) at most */
#define HEADER (8 + 16 * 64)

#define BLUE 0x2896FF
#define RED 0xFF0000

enum { MODE_NONE, MODE_CUT, MODE_DARK, MODE_TEXTURE, MODE_SOFT, MODE_STIPPLED = 8 };

static struct
{
	void *data;
	int group; /* the context whose textures are in (load) */
	surface_t textures[TEXTURES];
	/* the display's grid, as n64_hud64.c's current_mode */
	int xs, ws, canvas_w, canvas_h;
	/* the view: a grid pixel's canvas pixels, the aim pixel, the rectangle;
	the scope drawn in it (HUD64_RETB_*) */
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

/* the reticles' and scopes' textures of a context: the last in its file,
read alone */
static int load(int group, unsigned long margin)
{
	static const tex_format_t formats[4] = {FMT_I4, FMT_IA4, FMT_I8, FMT_IA8};
	uint8_t header[HEADER];
	char path[40];
	unsigned long start = 0, end, size;
	int count = 0;
	FILE *file;

	snprintf(path, sizeof(path), HUD64_CONTEXT_FILE, group / 4, (group / 2) & 1, group & 1);
	file = fopen(path, "rb");
	if (!file)
		return 0;
	if (fread(header, 1, sizeof(header), file) == sizeof(header) && !memcmp(header, "H64T", 4) &&
		word(header + 4) == HUD64_TABLES_ID)
		count = word(header + 6);
	fseek(file, 0, SEEK_END);
	end = (unsigned long)ftell(file);
	for (int i = 0; i < count && i < 64; i++)
	{
		const uint8_t *e = header + 8 + 16 * i;
		int id = (int)word(e) - FIRST;
		unsigned long offset = (unsigned long)word(e + 12) << 16 | word(e + 14);

		if (id < 0 || id >= TEXTURES || e[2] > 3)
			continue;
		if (!start)
			start = offset;
		zoom.textures[id] = surface_make((void *)(offset - start), formats[e[2]], word(e + 4), word(e + 6), word(e + 8));
	}
	size = end - start;
	if (start && n64_heap_has(size + 64) && n64_heap_free() >= size + margin)
		zoom.data = memalign(16, size);
	if (!zoom.data || fseek(file, start, SEEK_SET) || fread(zoom.data, 1, size, file) != size)
	{
		fclose(file);
		release();
		return 0;
	}
	fclose(file);
	data_cache_hit_writeback_invalidate(zoom.data, size);
	for (int i = 0; i < TEXTURES; i++)
	{
		if (zoom.textures[i].width)
			zoom.textures[i].buffer = (uint8_t *)zoom.data + (uintptr_t)zoom.textures[i].buffer;
	}
	zoom.group = group;
	return 1;
}

static int prepare(int many, unsigned long margin)
{
	int w, h, wide = n64_render_hud_squeeze() != 1.f, group, xs, ws;

	n64_render_hud_size(&w, &h);
	xs = h < 480 && w > 320 ? 2 : 1;
	ws = wide || (h >= 480 ? w != 640 : w > 320 && w < 640);
	group = ((h >= 480 ? HUD64_SET_480 : HUD64_SET_240) + (ws ? HUD64_SET_240WS : 0)) * 4 +
		(xs - 1) * 2 + many;
	if (!zoom.data || zoom.group != group)
	{
		if (zoom.data)
		{
			n64_hud_forget_recordings();
			rspq_wait();
			release();
		}
		if (!load(group, margin))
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
	return zoom.textures[id - FIRST].width ? &zoom.textures[id - FIRST] : NULL;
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
in eighths, n64_hud64.c stipple_mode) */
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

/* (n64_hud64.c ret_mirrored) a texture's mirrored rectangles, w x h canvas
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

/* a bitmap tag's kind (HUD64_RETB_*), by its name's hash; -1: none */
static int bitmap_kind(const char *name)
{
	uint32_t h = 2166136261u;

	while (name && *name)
		h = (h ^ (uint8_t)*name++) * 16777619u;
	for (int i = 0; i < HUD64_RET_NAMES; i++)
	{
		if (hud64_ret_names[i] == h)
			return hud64_ret_name_kind[i];
	}
	return -1;
}

/* (n64_hud64.c n64_hud64_reticle) */
static int reticle(const char *bitmap, int sequence, int frame, int ox, int oy, float gx, float gy, int split, int red)
{
	const struct hud64_ret_item *it = NULL;
	const struct hud64_ret_art *a;
	const surface_t *t;
	int kind = bitmap_kind(bitmap), g, x, y, w;

	if (kind < 0)
		return 0;
	if (kind == HUD64_RETB_LINES || kind == HUD64_RETB_LINES_SM)
		return zoom.scope >= HUD64_RETB_SNIPER_MASK;
	for (int i = 0; i < HUD64_RET_ITEMS && !it; i++)
	{
		const struct hud64_ret_item *k = &hud64_ret_items[i];

		if (k->bitmap == kind && k->sequence == sequence && frame >= k->frame0 && frame <= k->frame1 && k->ox == ox &&
			k->oy == oy)
			it = k;
	}
	if (!it || (!(t = texture(hud64_ret_atlas[zoom.ws][0])) && !(t = texture(hud64_ret_atlas[zoom.ws][1]))))
		return 0;
	begin();
	g = zoom.g;
	a = &hud64_ret_arts[split + 2 * zoom.ws][it->art];
	w = a->w;
	/* (the overheat dots: frame k, k dots; none at 0) */
	if (it->art == HUD64_RETA_DOTS && (w = 4 * frame - 1) <= 0)
		return 1;
	set_mode(MODE_CUT);
	rdpq_set_prim_color(color_from_packed32((red ? RED : BLUE) << 8 | 0xFF));
	rdpq_tex_upload(TILE0, t, NULL);
	x = zoom.ax + ((int)(it->dx * (zoom.ws ? 0.75f : 1.f)) - a->cx) * g +
		(int)(gx * zoom.canvas_w * (1.f / 640.f) * n64_render_hud_squeeze());
	y = zoom.ay + (it->dy - a->cy) * g + (int)(gy * zoom.canvas_h * (1.f / 480.f));
	mirrored(a->how == HUD64_RET_QUARTER ? 4 : a->how == HUD64_RET_HALF ? 2 : 1, x, y, x + (2 * a->cx + 1) * g,
		y + (2 * a->cy + 1) * g, w * g, a->h * g, a->s, a->t, w, a->h);
	n64_hud_state_lost();
	return 1;
}

/* (n64_hud64.c n64_hud64_scope; a mask the style has no art for, a Custom
Edition map's own: the circle) */
static int scope(const char *mask, int split)
{
	static const uint8_t alphas[3] = {HUD64_ALPHA_SNIPER_OUT, HUD64_ALPHA_SNIPER_OUTLINE, HUD64_ALPHA_SNIPER_LINES};
	int kind = bitmap_kind(mask);
	int circle = kind < HUD64_RETB_SNIPER_MASK, soft = circle && !split;
	int stippled = n64_hud_zoom_shade() == N64_ZOOM_SHADE_DITHER ? MODE_STIPPLED : 0;
	int alpha = circle ? HUD64_ALPHA_CIRCLE_OUT : HUD64_ALPHA_SNIPER_OUT;
	const struct hud64_zoom *z = &hud64_zoom[split][zoom.ws];
	const surface_t *t = texture(circle ? HUD64_TEX_SCOPE_CIRCLE : hud64_scope_corner[split]);
	const surface_t *ladder = texture(HUD64_TEX_SCOPE_LADDER);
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
		dark(HUD64_ALPHA_SNIPER_LINES);
		rdpq_tex_upload(TILE0, ladder, &(rdpq_texparms_t){.t.repeats = REPEAT_INFINITE});
		mirrored(2, zoom.ax - z->bar * g, zoom.ay - z->top * g, zoom.ax + (z->bar + 1) * g, 0, 4 * g,
			(2 * z->top + 1) * g, 0, 0, 4, (2 * z->top + 1) * z->step);
	}
	zoom.scope = kind;
	n64_hud_state_lost();
	return circle ? 1 : 2;
}

const struct n64_hud_zoom_entries n64_hud_zoom_entries = {prepare, release, scope, reticle};
