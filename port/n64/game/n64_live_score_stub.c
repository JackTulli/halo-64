/*
N64_LIVE_SCORE_STUB.C

LIVE SCORE, the resident part: at the lower right of each view, in a game
played to a score, "You" with the player's score or their team's and "1st"
or "2nd" with the best other's, a bar under each that fills to the score to
win. The rest is a module, rom:/score.dso (port/n64/game/
n64_live_score_game.c, port/n64/src/n64_live_score.c): in memory, with its
letters (rom:/score/<n>.bin), only in such a game and only with LIVE SCORE
on, so that OFF takes no memory and draws nothing; only into room that leaves
N64_HUD_SPARE_MARGIN free, and given back where the heap is short, with the
rest of the HUD's spare (n64_hud.c n64_hud_give_back_spare), and alone for
another part of that spare or a display on a weapon (n64_live_score_give_way). Not on the campaign
cartridge, nor on the online one: an online game's scores are the Link's
(n64_online_scores), the game here has only its own player's.
*/

#include "cseries.h"

#include "game/game_engine.h"
#include "render/render.h"

#include "../src/n64.h"
#include "n64_live_score_module.h"

/* CONTENT OPTIONS > LIVE SCORE (n64_menu.c) */
int n64_live_score_on = 1;

#if !defined(HALO_N64_CAMPAIGN) && !defined(HALO_N64_ONLINE)
#define SCORE_MODULE "rom:/score.dso"
/* the heap the module and its letters take at most; the views between two
tries */
#define SCORE_ROOM (12 * 1024)
#define TRY_VIEWS 120

extern int n64_firefight_active(void);

static void *module;
static const struct n64_live_score_entries *entry;
/* the heap's bytes that the module and its letters took */
static unsigned long module_bytes;
static int ready, wait;
/* what the next load must leave free */
static unsigned long margin = N64_HUD_SPARE_MARGIN;

/* given back for something else's room: 1 if it was in */
int n64_live_score_give_back(
	void)
{
	ready = 0;
	if (!module)
		return FALSE;
	entry->release();
	entry = NULL;
	n64_module_free(module);
	module = NULL;
	return TRUE;
}

/* the heap's bytes that giving it back frees */
unsigned long n64_live_score_bytes(
	void)
{
	return module ? module_bytes + entry->recordings() : 0;
}

/* before another of the HUD's spare parts is refused room (need: the heap it
takes; 0, not known): given back for it, where that can make the room, and
tried again TRY_VIEWS views later. 1 if it was in */
int n64_live_score_give_way(
	unsigned long need)
{
	unsigned long room = n64_heap_free();

	if (!module || (need && ((n64_heap_has(need) && room >= need + N64_HUD_SPARE_MARGIN) ||
		room + n64_live_score_bytes() < need + N64_HUD_SPARE_MARGIN)))
		return FALSE;
	wait = TRY_VIEWS;
	return n64_live_score_give_back();
}

/* (a try for a display on a weapon was no use, n64_weapon_details_stub.c) in
again with the next view's HUD, into the room that it had a moment ago */
void n64_live_score_return(
	void)
{
	wait = 0;
	margin = 0;
	return;
}

/* all of it given back (the map's end, LIVE SCORE off) */
void n64_live_score_release(
	void)
{
	wait = 0;
	margin = N64_HUD_SPARE_MARGIN;
	n64_live_score_give_back();
	return;
}

/* before a view's HUD, no recording open: whether the view shows a score,
the module and its letters in memory */
void n64_live_score_prepare(
	void)
{
	unsigned long before = 0;
	void *address;

	ready = 0;
	if (!n64_live_score_on || n64_hud_style())
	{
		n64_live_score_release();
		return;
	}
	if (!game_engine || render.local_player_index == NONE || n64_firefight_active() ||
		(!module && (n64_hud_spare_hold || (wait && --wait))))
		return;
	if (!module && (before = n64_heap_free()) >= SCORE_ROOM + margin)
	{
		module = n64_module_load_spare(SCORE_MODULE, N64_LIVE_SCORE_ENTRIES, margin, &address);
		entry = module ? (const struct n64_live_score_entries *)address : NULL;
	}
	ready = entry && entry->prepare(margin);
	margin = N64_HUD_SPARE_MARGIN;
	if (before)
		module_bytes = before - n64_heap_free();
	if (!ready)
	{
		/* (nothing kept for a score that is not shown) */
		n64_live_score_give_back();
		wait = TRY_VIEWS;
	}
	return;
}

/* (n64_hud.c) over the view's HUD, or under it where the scores' table is
in it, no recording open */
void n64_live_score_draw(
	int view)
{
	if (ready)
		entry->draw(view);
	return;
}
#else
int n64_live_score_give_back(
	void)
{
	return FALSE;
}

int n64_live_score_give_way(
	unsigned long need)
{
	(void)need;
	return FALSE;
}

void n64_live_score_release(
	void)
{
	return;
}

void n64_live_score_return(
	void)
{
	return;
}

unsigned long n64_live_score_bytes(
	void)
{
	return 0;
}

void n64_live_score_prepare(
	void)
{
	return;
}

void n64_live_score_draw(
	int view)
{
	(void)view;
	return;
}
#endif
