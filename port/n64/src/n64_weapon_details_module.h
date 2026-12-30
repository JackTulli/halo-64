/*
N64_WEAPON_DETAILS_MODULE.H

The weapons' displays' module (rom:/weapons.dso: port/n64/src/
n64_weapon_details.c) and the program (port/n64/src/
n64_weapon_details_stub.c, which loads it where the heap has its room, and
gives it back first when anything else needs memory): the one symbol the
module exports, its entry points.
*/

#ifndef N64_WEAPON_DETAILS_MODULE_H
#define N64_WEAPON_DETAILS_MODULE_H

#define N64_WEAPON_DETAILS_ENTRIES "n64_weapon_details_entries"

struct n64_weapon_details_entries
{
	/* the display on the view's own weapon just drawn (n64_weapon_display);
	reads: how many reads of the cartridge it may still make in this frame.
	1: drawn; -1: not yet, without a read that it needs; 0: this map has none
	for that model */
	int (*display)(const struct n64_particle_view *view, int *reads);
	/* what the module read given back; wait: the RDP may still use it */
	void (*end)(int wait);
};

#endif
