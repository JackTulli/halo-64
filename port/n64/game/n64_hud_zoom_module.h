/*
N64_HUD_ZOOM_MODULE.H

A zoomed view (n64_hud_zoom_stub.c): the interface of its module,
rom:/hudzoom.dso (port/n64/src/n64_hud_zoom.c). Both halves include this; no
other header needed.
*/

#ifndef N64_HUD_ZOOM_MODULE_H
#define N64_HUD_ZOOM_MODULE_H

#define N64_HUD_ZOOM_ENTRIES "n64_hud_zoom_entries"

struct n64_hud_zoom_entries
{
	/* before a zoomed view's HUD, no recording open: its textures for the
	display in memory (many: 3 or 4 views), leaving margin bytes free; 0
	without */
	int (*prepare)(int many, unsigned long margin);
	/* the textures given back; the RSP and the RDP done with them */
	void (*release)(void);
	/* the scope with this mask (its bitmap tag's name) drawn, under the
	view's HUD; split: 2 to 4 players. 0 without art for it; else 1, and 2
	where its side frames stand for the weapon HUD's angle ticks */
	int (*scope)(const char *mask, int split);
	/* a crosshair item drawn, with the scope drawn before it in this view:
	its bitmap tag's name, its sequence and frame, its offset in its tag, how
	far from that it is placed (the layout's units, scaled), 2 to 4 players,
	over an enemy. 0: Halo's own quad */
	int (*reticle)(const char *bitmap, int sequence, int frame, int ox, int oy, float gx, float gy, int split, int red);
};

#endif
