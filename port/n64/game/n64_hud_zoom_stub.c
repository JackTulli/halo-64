/*
N64_HUD_ZOOM_STUB.C

HUD STYLE ORIGINAL's zoomed views, the resident part: the scope's picture
(the pistol's and the rocket launcher's circle, the sniper rifle's window:
what is outside darkened as ZOOM SHADE says), its reticle and labels, the
same as HUD STYLE 64's. Halo draws them with a screen effect and large
masks the N64's HUD does not have. The code is a module, rom:/hudzoom.dso
(port/n64/src/n64_hud_zoom.c): loaded, with its textures, by the first view
that zooms, only into room that leaves N64_HUD_SPARE_MARGIN free -- else
the view zooms as before, without the picture: no model is dropped for it --
and given back with the map, when HUD STYLE 64 takes the HUD, or where a
model or a HUD image finds the heap short (n64_hud.c
n64_hud_give_back_spare). And ZOOM SHADE's setting, for both styles.
*/

#include "cseries.h"

#include "math/real_math.h"

#include "bitmaps/bitmap_group.h"
#include "game/player_control.h"
#include "game/players.h"
#include "tag_files/tag_files.h"

#include "../src/n64.h"
#include "n64_hud_zoom_module.h"

#define ZOOM_MODULE "rom:/hudzoom.dso"
/* the heap the module and its textures take at most */
#define ZOOM_ROOM (12 * 1024)

/* (main.c's, libdragon's) */
extern short main_get_window_count(void);
extern void rspq_wait(void);
/* (n64_hud.c's) */
extern int n64_hud_sprite_redrawn(int number);

/* this view's scope drawn: hud_weapon.c gives its crosshairs to
n64_hud_zoom_crosshair first */
int n64_hud_zoom_on;
/* this view's scope is the sniper's window (either style's), whose side
frames stand for the weapon HUD's angle ticks: hud_weapon.c leaves those out */
int n64_hud_zoom_frames;

static void *module;
static const struct n64_hud_zoom_entries *entry;
/* the heap's bytes that the module and its first textures took */
static unsigned long module_bytes;
/* the view may draw its scope; the views (a bit each) whose zoom began
without the room */
static int ready, refused;

/* ---------- the setting (Settings: ZOOM SHADE; n64_menu.c) */

/* ZOOM SHADE AUTO's choice where the RDP blends slowly: one place, so that
another look can take it */
#define ZOOM_SHADE_SLOW N64_ZOOM_SHADE_DITHER

static int zoom_shade = N64_ZOOM_SHADE_AUTO;

/* (Settings: ZOOM SHADE, n64_menu.c; applied as a game starts) */
void n64_hud_set_zoom_shade(
	int shade)
{
	zoom_shade = shade >= N64_ZOOM_SHADE_AUTO && shade <= N64_ZOOM_SHADE_BLEND ? shade : N64_ZOOM_SHADE_AUTO;
	return;
}

/* AUTO's look: BLEND or the slow choice, by the system's speed
(n64_render_slow: the measure of the latest second of frames before the
first game; the menu shows it once made), made now if not yet */
int n64_hud_zoom_shade_auto(
	void)
{
	return n64_render_slow() ? ZOOM_SHADE_SLOW : N64_ZOOM_SHADE_BLEND;
}

/* (the module's, at each zoomed view) the setting, AUTO made its look: the
same all game */
int n64_hud_zoom_shade(
	void)
{
	return zoom_shade != N64_ZOOM_SHADE_AUTO ? zoom_shade : n64_hud_zoom_shade_auto();
}

/* ---------- the module */

/* the module and its textures given back (the map's end, HUD STYLE 64) */
void n64_hud_zoom_release(
	void)
{
	n64_hud_zoom_on = ready = refused = 0;
	if (!module)
		return;
	n64_hud_forget_recordings();
	rspq_wait();
	entry->release();
	entry = NULL;
	n64_module_free(module);
	module = NULL;
	return;
}

/* given back for a model's room: 1 if it was in. A zoom that goes on stays
without the picture until it ends: the hold refuses it (n64_hud_spare_hold) */
int n64_hud_zoom_give_back(
	void)
{
	if (!module)
		return 0;
	n64_hud_zoom_release();
	return 1;
}

/* the heap's bytes that giving it back frees */
unsigned long n64_hud_zoom_bytes(
	void)
{
	return module ? module_bytes : 0;
}

/* before a view's HUD, no recording open: whether the view is zoomed, and
its scope's module and textures in memory. A zoom that begins without the
room, the live score given back for it, stays without the picture until it
ends: the models keep theirs */
void n64_hud_zoom_prepare(
	short local_player_index)
{
	int view = 1 << (local_player_index & 3);
	unsigned long before;
	void *address;

	n64_hud_zoom_on = n64_hud_zoom_frames = ready = 0;
	if (player_control_get_zoom_level(local_player_index) == NONE)
	{
		refused &= ~view;
		return;
	}
	if (refused & view)
		return;
	do
	{
		before = 0;
		if (!module && !n64_hud_spare_hold && (before = n64_heap_free()) >= ZOOM_ROOM + N64_HUD_SPARE_MARGIN)
		{
			module = n64_module_load_spare(ZOOM_MODULE, N64_HUD_ZOOM_ENTRIES, N64_HUD_SPARE_MARGIN, &address);
			entry = module ? (const struct n64_hud_zoom_entries *)address : NULL;
		}
		ready = entry && entry->prepare(main_get_window_count() > 2, N64_HUD_SPARE_MARGIN);
		if (before)
			module_bytes = before - n64_heap_free();
	} while (!ready && (module || !n64_hud_spare_hold) && n64_live_score_give_way(module ? 0 : ZOOM_ROOM));
	if (!ready)
		refused |= view;
	return;
}

/* (interface.c: a zoomed view's screen effect, before its HUD) the scope
with this mask */
void n64_hud_zoom_scope(
	long mask_tag)
{
	int drawn = ready ? entry->scope(tag_get_name(mask_tag), local_player_count() > 1) : 0;

	n64_hud_zoom_on = drawn != 0;
	n64_hud_zoom_frames = drawn == 2;
	return;
}

/* (hud_weapon.c, with n64_hud_zoom_on) n64_hud64_game_crosshair's
arguments: TRUE if the item is drawn; not a map author's image under Halo's
name */
int n64_hud_zoom_crosshair(
	long bitmap_tag,
	short sequence,
	short frame,
	point2d const *offset,
	point2d const *placed,
	real scale,
	int red)
{
	struct bitmap_group *group = bitmap_group_get(bitmap_tag);
	struct bitmap_group_sequence *images = sequence < group->sequences.count ?
		TAG_BLOCK_GET_ELEMENT(&group->sequences, sequence, struct bitmap_group_sequence) : NULL;
	short image = images && frame < images->sprites.count ?
		TAG_BLOCK_GET_ELEMENT(&images->sprites, frame, struct bitmap_group_sprite)->bitmap_index : sequence;

	if (image < 0 || image >= group->bitmaps.count ||
		!n64_hud_sprite_redrawn((int)(TAG_BLOCK_GET_ELEMENT(&group->bitmaps, image, struct bitmap_data)->pixels_offset - 1)))
		return FALSE;
	return entry->reticle(tag_get_name(bitmap_tag), sequence, frame, offset->x, offset->y,
		(placed->x - offset->x) * scale, (placed->y - offset->y) * scale, local_player_count() > 1, red);
}
