/*
N64_GLASS.H

A level's panes of glass (levels/<map>.glass, made by tools/n64/glass.py,
whose text says what is drawn and what is in the file): what the program and
the module, rom:/glass.dso (n64_glass.c), tell each other. The program loads
the module with a level that has glass (n64_render.c glass_load), and a level
without costs no heap.
*/

#ifndef __N64_GLASS_H__
#define __N64_GLASS_H__

#include <stdio.h>
#include <t3d/t3d.h>

#include "n64.h"

#define N64_GLASS_MODULE "rom:/glass.dso"
#define N64_GLASS_ENTRIES "n64_glass_entries"
/* the glass is loaded only where this much of the heap is free beside its code */
#define N64_GLASS_HEAP_FREE (256 * 1024)
/* (n64_render.c's FRAMES_IN_FLIGHT) */
#define N64_GLASS_FRAMES 3

/* a view; its distances in the level's vertices' units (1/64 of Halo's) */
struct n64_glass_view
{
	const T3DFrustum *frustum;
	float eye[3], fog_end; /* (0: no fog) */
	float fov; /* its angle up, radians */
	unsigned long frame;
	int view, views; /* the frame's which, from 1, of how many */
	/* the clusters that it can see; NULL: all */
	const unsigned long *clusters;
	int cluster_count;
};

struct n64_glass_entries
{
	/* the open file's glass; 0: none (no room, or another version's file) */
	int (*load)(FILE *file);
	/* (the RSP has finished with it) */
	void (*unload)(void);
	/* the panes in view, after the view's world, with the world's projection */
	void (*draw)(const struct n64_glass_view *view);
	/* (source/physics/breakable_surfaces.c; n64.h) */
	struct n64_glass_break breaks;
};

/* (the module's other parts: n64_glass_pieces.c; load: the file is open where
the shapes end) */
void n64_glass_pieces_load(FILE *file);
void n64_glass_pieces_unload(void);
void n64_glass_pieces_draw(const struct n64_glass_view *view);
int n64_glass_pieces_begin(int surface);
void n64_glass_pieces_add(const float position[3], const float velocity[3], const float normal[3], float turned, float spin,
	float radius);
void n64_glass_pieces_end(void);
/* (the module's half that asks the game: port/n64/game/n64_glass_game.c) the
game's time in ticks; the share of the step from a place at which the level
stops what flies there, 1: nothing does. Halo's units */
long n64_glass_time(void);
float n64_glass_way(const float from[3], const float step[3]);

#endif
