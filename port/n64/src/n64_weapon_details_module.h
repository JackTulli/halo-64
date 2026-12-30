/*
N64_WEAPON_DETAILS_MODULE.H

The weapons' details' module (rom:/weapons.dso: port/n64/src/
n64_weapon_details.c) and the program (port/n64/src/
n64_weapon_details_stub.c, which loads it where the heap has its room, and
gives it back first when anything else needs memory): the one symbol the
module exports, its entry points.
*/

#ifndef N64_WEAPON_DETAILS_MODULE_H
#define N64_WEAPON_DETAILS_MODULE_H

#define N64_WEAPON_DETAILS_ENTRIES "n64_weapon_details_entries"

/* the most glows in a view: grenades' stars (the others are dots), and of all
(the weapons of 16 players) */
#define N64_GRENADE_STARS 12
#define N64_WEAPON_GLOWS (N64_GRENADE_STARS + 16)

struct n64_weapon_details_entries
{
	/* the display on the view's own weapon just drawn (n64_weapon_display);
	reads: how many reads of the cartridge it may still make in this frame.
	1: drawn; -1: not yet, without a read that it needs; 0: this map has none
	for that model */
	int (*display)(const struct n64_particle_view *view, int *reads);
	/* a view's glows, the world's or the player's own; 1: one was drawn */
	int (*glows)(const struct n64_particle_view *view, const struct n64_weapon_glow *glows, int count);
	/* what the module read given back; wait: the RDP may still use it */
	void (*end)(int wait);
};

#endif
