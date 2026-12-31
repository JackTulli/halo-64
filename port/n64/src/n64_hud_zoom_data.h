/* n64_hud_zoom_data.h: the zoomed views' tables, written by tools/n64/hudzoom/hud_zoom_gen.py from the art
(hud_zoom_art.py beside it). Do not edit: regenerate (with assets/hudzoom). */
#ifndef N64_HUD_ZOOM_DATA_H
#define N64_HUD_ZOOM_DATA_H

/* the texture files' tables id (in their head): a file from other tables is refused */
#define ZOOM_TABLES_ID 0x4806
/* a view's file: WIDESCREEN, 3-4 views; and its textures (_CORNER: 1-2 views' files only) */
#define ZOOM_FILE "rom:/hudzoom/zoom%d%d.bin"
enum { ZOOM_TEXTURE_ATLAS, ZOOM_TEXTURE_CIRCLE, ZOOM_TEXTURE_CORNER, ZOOM_TEXTURE_CORNER_SPLIT, ZOOM_TEXTURE_LADDER, ZOOM_TEXTURES };
/* the bitmaps whose items are drawn, by the hash of their tag's name (32-bit FNV-1a), and each one's kind */
enum { ZOOM_BITMAP_RETICLES, ZOOM_BITMAP_WARNINGS, ZOOM_BITMAP_SCOPE, ZOOM_BITMAP_LINES, ZOOM_BITMAP_LINES_SM, ZOOM_BITMAP_PISTOL_MASK, ZOOM_BITMAP_PISTOL_MASK_SPLIT, ZOOM_BITMAP_SNIPER_MASK, ZOOM_BITMAP_SNIPER_MASK_SPLIT };
#define ZOOM_NAMES 10
static const uint32_t zoom_names[ZOOM_NAMES] = {
	0x7CC296C8, /* ui\hud\bitmaps\combined\hud_reticles */
	0x8919E1B9, /* ui\hud\bitmaps\combined\hud_reticle_warnings */
	0xC75D673B, /* ui\hud\bitmaps\sniper\hud_reticles_scope */
	0x16570C8D, /* ui\hud\bitmaps\sniper\sniper_scope_crosshairs2 */
	0x2B618276, /* ui\hud\bitmaps\sniper\sniper_scope_crosshairs_sm */
	0x4C11EBCC, /* ui\hud\bitmaps\pistol\pistol_scope_mask */
	0xEA83845C, /* ui\hud\bitmaps\pistol\pistol_scope_mask split */
	0x334821C6, /* ui\hud\bitmaps\sniper\sniper_scope_mask2 */
	0xCF36FDC5, /* ui\hud\bitmaps\sniper\sniper_scope_mask_sm */
	0x7A2B2B6F, /* ui\hud\bitmaps\combined\hud_reticles\pc_expansion */
};
static const uint8_t zoom_name_kinds[ZOOM_NAMES] = {ZOOM_BITMAP_RETICLES, ZOOM_BITMAP_WARNINGS, ZOOM_BITMAP_SCOPE, ZOOM_BITMAP_LINES, ZOOM_BITMAP_LINES_SM, ZOOM_BITMAP_PISTOL_MASK, ZOOM_BITMAP_PISTOL_MASK_SPLIT, ZOOM_BITMAP_SNIPER_MASK, ZOOM_BITMAP_SNIPER_MASK_SPLIT, ZOOM_BITMAP_RETICLES};
enum { ZOOM_ART_ASSAULT_RIFLE, ZOOM_ART_PISTOL, ZOOM_ART_SNIPER_RIFLE, ZOOM_ART_ROCKET_LAUNCHER, ZOOM_ART_SHOTGUN, ZOOM_ART_PLASMA_RIFLE, ZOOM_ART_PLASMA_PISTOL, ZOOM_ART_NEEDLER, ZOOM_ART_UNARMED, ZOOM_ART_WARTHOG_GUNNER, ZOOM_ART_GHOST, ZOOM_ART_SCORPION, ZOOM_ART_BANSHEE, ZOOM_ART_WARTHOG_DRIVER, ZOOM_ART_DOTS, ZOOM_ART_FUEL_ROD, ZOOM_ART_ROCKET_WARTHOG, ZOOM_ART_LABEL_2X, ZOOM_ART_LABEL_10X, ZOOM_ARTS };
/* Halo's item (its bitmap, sequence, frames, offset in its tag) -> the art, its aim pixel this far from the
   view's */
struct zoom_item { uint8_t bitmap, sequence, frame0, frame1; int16_t ox, oy; uint8_t art; int8_t dx, dy; };
#define ZOOM_ITEMS 25
static const struct zoom_item zoom_items[ZOOM_ITEMS] = {
	{ZOOM_BITMAP_RETICLES, 0, 0, 0, 0, 0, ZOOM_ART_ASSAULT_RIFLE, 0, 0},
	{ZOOM_BITMAP_RETICLES, 1, 0, 0, 0, 0, ZOOM_ART_BANSHEE, 0, 0},
	{ZOOM_BITMAP_RETICLES, 2, 0, 0, 0, 0, ZOOM_ART_WARTHOG_GUNNER, 0, 0},
	{ZOOM_BITMAP_RETICLES, 3, 0, 0, 0, 0, ZOOM_ART_PLASMA_PISTOL, 0, 0},
	{ZOOM_BITMAP_RETICLES, 4, 0, 0, 0, 0, ZOOM_ART_PLASMA_RIFLE, 0, 0},
	{ZOOM_BITMAP_RETICLES, 6, 0, 0, 0, 0, ZOOM_ART_NEEDLER, 0, 0},
	{ZOOM_BITMAP_RETICLES, 7, 0, 0, 0, 0, ZOOM_ART_UNARMED, 0, 0},
	{ZOOM_BITMAP_RETICLES, 8, 0, 0, 0, 0, ZOOM_ART_PISTOL, 0, 0},
	{ZOOM_BITMAP_RETICLES, 9, 0, 0, 0, 0, ZOOM_ART_ROCKET_LAUNCHER, 0, 0},
	{ZOOM_BITMAP_RETICLES, 10, 0, 0, 0, 0, ZOOM_ART_SHOTGUN, 0, 0},
	{ZOOM_BITMAP_RETICLES, 11, 0, 0, 0, 0, ZOOM_ART_SCORPION, 0, 0},
	{ZOOM_BITMAP_RETICLES, 13, 0, 0, 0, 0, ZOOM_ART_GHOST, 0, 0},
	{ZOOM_BITMAP_RETICLES, 14, 0, 0, 0, -40, ZOOM_ART_WARTHOG_DRIVER, 0, -21},
	{ZOOM_BITMAP_RETICLES, 15, 0, 0, 0, 0, ZOOM_ART_FUEL_ROD, 0, 0},
	{ZOOM_BITMAP_RETICLES, 16, 0, 0, 0, 0, ZOOM_ART_ROCKET_WARTHOG, 0, 0},
	{ZOOM_BITMAP_SCOPE, 0, 0, 0, 0, 0, ZOOM_ART_SNIPER_RIFLE, 0, 0},
	{ZOOM_BITMAP_SCOPE, 1, 0, 0, 105, 105, ZOOM_ART_LABEL_2X, 52, 52},
	{ZOOM_BITMAP_SCOPE, 1, 0, 0, 67, 67, ZOOM_ART_LABEL_2X, 33, 33},
	{ZOOM_BITMAP_SCOPE, 1, 0, 0, 150, 104, ZOOM_ART_LABEL_2X, 75, 52},
	{ZOOM_BITMAP_SCOPE, 1, 1, 1, 150, 104, ZOOM_ART_LABEL_10X, 75, 52},
	{ZOOM_BITMAP_SCOPE, 1, 0, 0, 95, 60, ZOOM_ART_LABEL_2X, 47, 30},
	{ZOOM_BITMAP_SCOPE, 1, 1, 1, 95, 60, ZOOM_ART_LABEL_10X, 47, 30},
	{ZOOM_BITMAP_WARNINGS, 9, 0, 4, 0, 30, ZOOM_ART_DOTS, 0, 15},
	{ZOOM_BITMAP_WARNINGS, 9, 0, 4, 0, 15, ZOOM_ART_DOTS, 0, 8},
	{ZOOM_BITMAP_WARNINGS, 9, 0, 4, 0, 32, ZOOM_ART_DOTS, 0, 16},
};
/* an art in a set (full, split, full_ws, split_ws): its stored part's place in the atlas (texels), the aim
   pixel in the whole picture, how stored (ZOOM_WHOLE: as it is; _HALF: the left half, centre column
   included, drawn again mirrored; _QUARTER: the top-left quarter, drawn 4 times) */
enum { ZOOM_WHOLE, ZOOM_HALF, ZOOM_QUARTER };
struct zoom_art { uint8_t s, t, w, h, cx, cy, how; };
static const struct zoom_art zoom_arts[4][ZOOM_ARTS] = {
	{ /* full */
		{16, 69, 14, 14, 13, 13, 2}, /* assault_rifle */
		{13, 110, 7, 13, 6, 6, 1}, /* pistol */
		{26, 29, 3, 3, 2, 2, 2}, /* sniper_rifle */
		{0, 69, 16, 16, 15, 15, 2}, /* rocket_launcher */
		{16, 83, 14, 14, 13, 13, 2}, /* shotgun */
		{20, 110, 12, 12, 11, 11, 2}, /* plasma_rifle */
		{0, 35, 13, 22, 12, 14, 1}, /* plasma_pistol */
		{15, 123, 14, 5, 13, 4, 2}, /* needler */
		{29, 29, 2, 2, 1, 1, 2}, /* unarmed */
		{0, 85, 14, 14, 13, 13, 2}, /* warthog_gunner */
		{13, 35, 14, 17, 13, 11, 1}, /* ghost */
		{14, 97, 13, 13, 12, 12, 2}, /* scorpion */
		{13, 52, 12, 17, 11, 10, 1}, /* banshee */
		{21, 29, 5, 3, 4, 1, 1}, /* warthog_driver */
		{13, 32, 15, 2, 7, 1, 0}, /* dots */
		{0, 123, 15, 12, 14, 11, 2}, /* fuel_rod */
		{0, 99, 13, 13, 12, 12, 2}, /* rocket_warthog */
		{0, 16, 13, 7, 6, 3, 0}, /* label_2x */
		{7, 9, 16, 7, 8, 3, 0}, /* label_10x */
	},
	{ /* split */
		{23, 8, 7, 7, 6, 6, 2}, /* assault_rifle */
		{27, 22, 4, 7, 3, 3, 1}, /* pistol */
		{26, 29, 3, 3, 2, 2, 2}, /* sniper_rifle */
		{21, 0, 8, 8, 7, 7, 2}, /* rocket_launcher */
		{23, 15, 7, 7, 6, 6, 2}, /* shotgun */
		{7, 29, 6, 6, 5, 5, 2}, /* plasma_rifle */
		{0, 0, 7, 11, 6, 7, 1}, /* plasma_pistol */
		{13, 29, 8, 3, 7, 2, 2}, /* needler */
		{29, 29, 2, 2, 1, 1, 2}, /* unarmed */
		{13, 16, 7, 7, 6, 6, 2}, /* warthog_gunner */
		{7, 0, 8, 9, 7, 6, 1}, /* ghost */
		{20, 22, 7, 7, 6, 6, 2}, /* scorpion */
		{15, 0, 6, 9, 5, 5, 1}, /* banshee */
		{21, 29, 5, 3, 4, 1, 1}, /* warthog_driver */
		{13, 32, 15, 2, 7, 1, 0}, /* dots */
		{7, 23, 8, 6, 7, 5, 2}, /* fuel_rod */
		{0, 23, 7, 7, 6, 6, 2}, /* rocket_warthog */
		{0, 16, 13, 7, 6, 3, 0}, /* label_2x */
		{7, 9, 16, 7, 8, 3, 0}, /* label_10x */
	},
	{ /* full_ws */
		{0, 63, 11, 14, 10, 13, 2}, /* assault_rifle */
		{22, 73, 5, 13, 4, 6, 1}, /* pistol */
		{28, 25, 3, 3, 2, 2, 2}, /* sniper_rifle */
		{10, 47, 12, 16, 11, 15, 2}, /* rocket_launcher */
		{11, 63, 11, 14, 10, 13, 2}, /* shotgun */
		{23, 86, 9, 12, 8, 11, 2}, /* plasma_rifle */
		{0, 30, 10, 22, 9, 14, 1}, /* plasma_pistol */
		{0, 91, 11, 5, 10, 4, 2}, /* needler */
		{28, 28, 2, 2, 1, 1, 2}, /* unarmed */
		{0, 77, 11, 14, 10, 13, 2}, /* warthog_gunner */
		{10, 30, 11, 17, 10, 11, 1}, /* ghost */
		{22, 47, 10, 13, 9, 12, 2}, /* scorpion */
		{21, 30, 9, 17, 8, 10, 1}, /* banshee */
		{24, 25, 4, 3, 3, 1, 1}, /* warthog_driver */
		{13, 28, 15, 2, 7, 1, 0}, /* dots */
		{11, 86, 12, 12, 11, 11, 2}, /* fuel_rod */
		{22, 60, 10, 13, 9, 12, 2}, /* rocket_warthog */
		{0, 15, 13, 7, 6, 3, 0}, /* label_2x */
		{11, 8, 16, 7, 8, 3, 0}, /* label_10x */
	},
	{ /* split_ws */
		{13, 15, 6, 7, 5, 6, 2}, /* assault_rifle */
		{10, 22, 3, 7, 2, 3, 1}, /* pistol */
		{28, 25, 3, 3, 2, 2, 2}, /* sniper_rifle */
		{11, 0, 6, 8, 5, 7, 2}, /* rocket_launcher */
		{0, 22, 5, 7, 4, 6, 2}, /* shotgun */
		{19, 22, 5, 6, 4, 5, 2}, /* plasma_rifle */
		{0, 0, 5, 11, 4, 7, 1}, /* plasma_pistol */
		{24, 22, 6, 3, 5, 2, 2}, /* needler */
		{28, 28, 2, 2, 1, 1, 2}, /* unarmed */
		{19, 15, 6, 7, 5, 6, 2}, /* warthog_gunner */
		{5, 0, 6, 9, 5, 6, 1}, /* ghost */
		{5, 22, 5, 7, 4, 6, 2}, /* scorpion */
		{17, 0, 5, 8, 4, 5, 1}, /* banshee */
		{24, 25, 4, 3, 3, 1, 1}, /* warthog_driver */
		{13, 28, 15, 2, 7, 1, 0}, /* dots */
		{13, 22, 6, 6, 5, 5, 2}, /* fuel_rod */
		{25, 15, 6, 7, 5, 6, 2}, /* rocket_warthog */
		{0, 15, 13, 7, 6, 3, 0}, /* label_2x */
		{11, 8, 16, 7, 8, 3, 0}, /* label_10x */
	},
};
/* a scope, at 1 player and 2-4 players, 4:3 and WIDESCREEN (hud_zoom_art.py zoom_view), in grid pixels from
   the aim pixel: the sniper window's outline rectangle (exclusive), its corner squares' size (the corner
   texture drawn into them), the rectangles darkened (x0, y0, x1, y1 exclusive; the outline's alpha 1, the
   dark lines' 2), the side frames' bar across, the ladder's half height and texel rows a line; the circle's
   half size */
struct zoom_scope { int8_t box[4], corner[2], rects[10][5], bar, top, step, circle[2]; };
static const struct zoom_scope zoom_scopes[2][2] = {
	{{{-98, -61, 99, 62}, {8, 8}, {{-90, -61, 91, -60, 1}, {-90, 61, 91, 62, 1}, {-98, -53, -97, 54, 1}, {98, -53, 99, 54, 1}, {-78, -1, -57, 2, 2}, {58, -1, 79, 2, 2}, {-57, 0, -33, 1, 2}, {34, 0, 58, 1, 2}, {0, 13, 1, 37, 2}, {-1, 37, 2, 61, 2}}, 93, 50, 1, {64, 64}},
		{{-74, -61, 75, 62}, {6, 8}, {{-68, -61, 69, -60, 1}, {-68, 61, 69, 62, 1}, {-74, -53, -73, 54, 1}, {74, -53, 75, 54, 1}, {-59, -1, -43, 2, 2}, {44, -1, 60, 2, 2}, {-43, 0, -25, 1, 2}, {26, 0, 44, 1, 2}, {0, 13, 1, 37, 2}, {-1, 37, 2, 61, 2}}, 70, 50, 1, {48, 64}}},
	{{{-49, -31, 50, 32}, {5, 5}, {{-44, -31, 45, -30, 1}, {-44, 31, 45, 32, 1}, {-49, -26, -48, 27, 1}, {49, -26, 50, 27, 1}, {-39, -1, -28, 2, 2}, {29, -1, 40, 2, 2}, {-28, 0, -16, 1, 2}, {17, 0, 29, 1, 2}, {0, 6, 1, 18, 2}, {-1, 18, 2, 31, 2}}, 44, 25, 2, {32, 32}},
		{{-37, -31, 38, 32}, {4, 5}, {{-33, -31, 34, -30, 1}, {-33, 31, 34, 32, 1}, {-37, -26, -36, 27, 1}, {37, -26, 38, 27, 1}, {-29, -1, -21, 2, 2}, {22, -1, 30, 2, 2}, {-21, 0, -12, 1, 2}, {13, 0, 22, 1, 2}, {0, 6, 1, 18, 2}, {-1, 18, 2, 31, 2}}, 33, 25, 2, {24, 32}}},
};
/* the scopes' alphas: the circle's outside (its texture's outer value as the combiner gives it, the texel
   times the primitive's 255: the RDP's (a x b + 128) >> 8), the sniper's outside, its window's outline, its
   dark lines (Halo's) */
#define ZOOM_ALPHA_CIRCLE_OUT 135
#define ZOOM_ALPHA_SNIPER_OUT 128
#define ZOOM_ALPHA_SNIPER_OUTLINE 178
#define ZOOM_ALPHA_SNIPER_LINES 120

#endif
