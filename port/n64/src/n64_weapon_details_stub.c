/*
N64_WEAPON_DETAILS_STUB.C

The details that Halo draws on some weapons apart from their models -- the
displays of the assault, sniper and plasma rifles, of the plasma pistol, the
flamethrower and the fuel rod gun, the glow of a charged pistol and of a thrown
plasma grenade -- are a module, rom:/weapons.dso (n64_weapon_details.c). Here,
the program's part: what the game has to draw in a view, and the module, loaded
when a view first shows such a weapon in its player's hands, or a glow, only
into room the heap has besides the model cache's margin. When no view drew a detail for a while, all
of it is given back; and at once when anything else needs memory (a model that
finds no room: first of all, n64_render.c model_give_way; the rest: with the
HUD's text face, n64_hud_give_back_spare). While it is out nothing is drawn but a plasma grenade's dot; the next detail asks for it again, after a
while (DETAILS_AWAY).
*/

#include <libdragon.h>
#include <string.h>

#include "n64.h"
#include "n64_weapon_details_module.h"

/* (compiled for size, as n64_dynamic.c is) */
#define SMALL __attribute__((optimize("Os")))

#define WEAPON_DETAILS_MODULE "rom:/weapons.dso"
/* (as the projectiles', n64_particles.c) */
#define DETAILS_HEAP_FREE (96 * 1024)
/* what it keeps of the heap, at most: its resident part, a display's data */
#define DETAILS_ROOM (23 * 1024)
/* the frames without a detail after which the module is given back, and those
after a give-back or a refusal before it is asked for again */
#define DETAILS_IDLE 300
#define DETAILS_HOLD 120
/* the milliseconds that a detail stays away at least once a player saw it go:
twice as long with every time in a map, to 80 s, so that none comes and goes */
#define DETAILS_AWAY 10000
#define DETAILS_AWAY_TIMES 3
/* and those before the live score goes for one again after a try that was no
use: twice as long with every time in a map, to 8 minutes */
#define SCORE_VAIN 60000
#define SCORE_VAIN_TIMES 3
/* the piece of the heap that must be free beside the live score and the display
before the score goes for it: to come back it is linked again, which takes the
program's symbols (9.4 KB, n64_module.c) besides its own room */
#define SCORE_LINK_ROOM (16 * 1024)
/* the frames after which the RDP is surely done with what one drew */
#define DETAILS_DRAWN 8

struct n64_weapon_display n64_weapon_display = {.model = -1};

static const struct n64_weapon_details_entries *entry;
static void *module;
/* the last frame with a detail in it, the last that drew one */
static unsigned long drawn, shown, hold, back;
static int gone, owed;
/* the HUD's spare does not lie at the heap's end */
static int elsewhere;
/* the tries of the live score's room that were no use, and when it may go again */
static unsigned long vain_until;
static int vain;
/* the frame, and the reads of the cartridge it may still make: one a frame (the
module, its file's list, a display), so that no frame waits for all three */
static unsigned long reading;
static int reads;
/* the last models that n64_weapon_has_display was asked about (their index
and 1), and whether they may have a display in this map */
static struct { unsigned short model, display; } known[8];
/* the view's glows, asked for as its objects are drawn */
static struct n64_weapon_glow glows[N64_WEAPON_GLOWS];
static int glow_count, star_count;

SMALL int n64_weapon_details_give_back(void)
{
	int seen = reading - shown < DETAILS_DRAWN;

	if (!module)
		return 0;
	/* (asked for in a recording, the HUD's: the RSP cannot be waited for
	there. Given back by the next view instead, n64_weapon_details_draw) */
	owed = seen && rspq_block_is_recording();
	if (owed)
		return 0;
	entry->end(seen);
	n64_heap_end_give();
	module = NULL;
	hold = drawn + DETAILS_HOLD;
	if (seen)
	{
		back = get_ticks_ms() + (DETAILS_AWAY << gone);
		if (gone < DETAILS_AWAY_TIMES)
			gone++;
	}
	return 1;
}

SMALL void n64_weapon_details_release(void)
{
	n64_weapon_details_give_back();
	hold = back = gone = elsewhere = 0;
	vain = 0;
	memset(known, 0, sizeof(known));
}

SMALL unsigned long n64_weapon_details_bytes(void)
{
	return module ? n64_heap_end_taken() : 0;
}

/* whether the live score, gone for a display, could come back: that piece is
there, whatever the display takes at the heap's end */
SMALL static int score_could_return(void)
{
	unsigned long end = n64_heap_end_room();

	/* (malloc's own bytes for the first: the end is whole pages) */
	return end < SCORE_LINK_ROOM ? n64_heap_has(SCORE_LINK_ROOM) :
		n64_heap_has_pieces((end < DETAILS_ROOM ? end : DETAILS_ROOM) - 64, 1, SCORE_LINK_ROOM);
}

/* the live score given back for a display: as a try, or where that is sure to
help. If it was no use, the score is in again with this view's HUD, and the next
try comes after a minute, then two, four and eight */
SMALL static int score_try(int sure)
{
	return (sure || ((!vain || (long)(get_ticks_ms() - vain_until) >= 0) && score_could_return())) &&
		n64_hud_give_back_score();
}

SMALL static void score_no_use(void)
{
	vain_until = get_ticks_ms() + (SCORE_VAIN << vain);
	vain += vain < SCORE_VAIN_TIMES;
	n64_live_score_return();
}

/* the HUD's text face, scope and split screen's reticles are free to the
module, as to all that is not theirs (n64_hud_spare_bytes): given back
where it has its room, in all and at the heap's end, only with them. Whether
they lie at the end shows once they are gone: if not, not again in this map.
The live score goes with them: not where it could not come back.
The live score, the last of them, goes first and alone, wherever it lies: what
is free beside it may join the end with it */
SMALL static void spare_out_of_the_way(void)
{
	unsigned long free = n64_heap_free(), end = n64_heap_end_room(), spare = n64_hud_spare_bytes();

	if (free >= DETAILS_ROOM + DETAILS_HEAP_FREE && end >= DETAILS_ROOM)
		return;
	if (free + spare >= DETAILS_ROOM + DETAILS_HEAP_FREE &&
		score_try(end >= DETAILS_ROOM && free + n64_live_score_bytes() >= DETAILS_ROOM + DETAILS_HEAP_FREE))
	{
		free = n64_heap_free(), end = n64_heap_end_room();
		if (free >= DETAILS_ROOM + DETAILS_HEAP_FREE && end >= DETAILS_ROOM)
			return;
		score_no_use();
	}
	spare = n64_hud_spare_bytes() - (vain ? n64_live_score_bytes() : 0);
	if (elsewhere || free + spare < DETAILS_ROOM + DETAILS_HEAP_FREE || end + spare < DETAILS_ROOM ||
		(n64_live_score_bytes() && !score_could_return()))
		return;
	n64_hud_give_back_spare();
	elsewhere = n64_heap_end_room() < DETAILS_ROOM;
}

/* (the module's) the room of a display's data, at the heap's end; NULL without */
SMALL void *n64_weapon_details_take(unsigned long bytes)
{
	void *place = n64_heap_end_take(bytes);

	if (!place && score_try(0) && !(place = n64_heap_end_take(bytes)))
		score_no_use();
	return place;
}

/* (the names once a model, not once a view: the weapons without a display
cost least) */
SMALL int n64_weapon_has_display(int model, const char *name)
{
	/* (those that the converter makes: tools/n64/displays.py; "plasma ": the
	rifle and the pistol) */
	static const char names[][16] = {"assault rifle", "sniper rifle", "plasma ", "plasma_cannon", "flamethrower"};
	int k = model & 7;

	if (known[k].model != model + 1)
	{
		known[k].model = model + 1;
		known[k].display = 0;
		for (int i = 0; i < (int)(sizeof(names) / sizeof(names[0])); i++)
			known[k].display |= strstr(name, names[i]) != NULL;
	}
	return known[k].display;
}

/* (one that is given back with the next view draws nothing more) */
int n64_weapon_details_in(void)
{
	return module && !owed;
}

SMALL int n64_weapon_glow(const struct n64_weapon_glow *glow)
{
	if (glow_count == N64_WEAPON_GLOWS || (glow->color && star_count == N64_GRENADE_STARS))
		return 0;
	star_count += glow->color != 0;
	glows[glow_count++] = *glow;
	return n64_weapon_details_in();
}

SMALL void n64_weapon_details_draw(const struct n64_particle_view *view, unsigned long frame)
{
	int display = view->first_person && n64_weapon_display.model >= 0;
	int wanted = display || glow_count, made;
	void *address;

	if (owed)
		n64_weapon_details_give_back();
	if (reading != frame)
		reads = 1;
	reading = frame;
	if (wanted)
		drawn = frame;
	if (!module && wanted && frame >= hold && (!gone || (long)(get_ticks_ms() - back) >= 0))
	{
		reads = 0;
		spare_out_of_the_way();
		module = n64_module_load_end(WEAPON_DETAILS_MODULE, N64_WEAPON_DETAILS_ENTRIES, DETAILS_HEAP_FREE, &address);
		entry = address;
		hold = frame + DETAILS_HOLD;
		shown = frame - DETAILS_DRAWN;
	}
	if (module && wanted)
	{
		if (glow_count && entry->glows(view, glows, glow_count))
			shown = frame;
		if (display)
		{
			made = entry->display(view, &reads);
			if (made > 0)
				shown = frame;
			/* (none in this map: not asked for again) */
			else if (!made)
				known[n64_weapon_display.model & 7].display = 0;
		}
	}
	else if (module && frame - drawn > DETAILS_IDLE)
		n64_weapon_details_give_back();
	if (view->first_person)
		n64_weapon_display.model = -1;
	glow_count = star_count = 0;
}
