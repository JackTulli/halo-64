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
};

#endif
