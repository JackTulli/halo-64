/*
 * Code that runs at boot, in the menus, at a map's load or on the crash
 * screen, not in a game's frames, kept apart from the code that does:
 * port/n64/halo64.ld places it with the cold code, so that a change here
 * moves nothing of a game's frames in the caches.
 */
#include <stdio.h>

#include "n64.h"

int n64_read_numbers(const char *text, int *numbers, int max)
{
	int count = sscanf(text, "%d %d %d %d %d %d %d", &numbers[0], &numbers[1], &numbers[2], &numbers[3],
		&numbers[4], &numbers[5], &numbers[6]);

	return count < max ? count : max;
}
