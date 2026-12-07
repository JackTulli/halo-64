/*
N64_SCREEN_CHEAT_DRAW.H

SCREEN CHEAT's shadows (port/n64/src/n64_screen_cheat_draw.c): inside its
module, rom:/screencheat.dso, between the game's side (port/n64/game/
n64_screen_cheat.c: who fired lately, where its ground is) and the RDP's.
*/

#ifndef N64_SCREEN_CHEAT_DRAW_H
#define N64_SCREEN_CHEAT_DRAW_H

struct n64_particle_view;

/* a shadow: the point on the ground under the shooter, the ground's
normal (unit length) and its opacity (0-1) */
struct n64_screen_cheat_shadow
{
	float centre[3], normal[3], alpha;
};

/* the shadows on a view, after the level's decals, before its objects */
void n64_screen_cheat_shadows_draw(const struct n64_particle_view *view, const struct n64_screen_cheat_shadow *shadows,
	int count);

#endif
