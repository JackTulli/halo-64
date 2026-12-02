/*
N64_SCREEN_CHEAT_MODULE.H

SCREEN CHEAT and TEAM SCREEN CHEAT (the game types: port/n64/src/n64_menu.c):
Slayer and Team Slayer in which no player sees another. The program keeps the
mode and what must never fail (port/n64/game/n64_screen_cheat_stub.c: which
bodies no view draws, n64_render_game.c; what aim leaves alone, aim_assist.c,
game_engine.c); its module, rom:/screencheat.dso (port/n64/game/
n64_screen_cheat.c), draws a shooter's shadow and keeps what the bots noticed
(port/n64/game/n64_bots.c). The program loads the module for a Screen Cheat
game, before the level, and gives it back with the map: any other game keeps
none of it. After cseries.h and math/real_math.h.
*/

#ifndef N64_SCREEN_CHEAT_MODULE_H
#define N64_SCREEN_CHEAT_MODULE_H

#define N64_SCREEN_CHEAT_ENTRIES "n64_screen_cheat_entries"

struct n64_particle_view;

struct n64_screen_cheat_entries
{
	/* a game's start (its records cleared) */
	void (*begin)(void);
	/* the shadows of the players who fired lately, on a view (n64_render.c,
	after the level's decals, before its objects) */
	void (*draw_shadows)(const struct n64_particle_view *view);
	/* whether a bot (its unit) does not know of a player's unit so far away
	(horizontally): an enemy it knows of is noted as noticed, where it is
	now (a teammate is not) */
	boolean (*bot_unseen)(long bot_unit, long unit_index, real distance, boolean enemy);
	/* where a bot (its unit) that knows of no enemy goes: the place it last
	noticed one, for a while, else a player's spawn point now and then;
	FALSE: none */
	boolean (*bot_goal)(long bot_unit, real_point3d const *position, real_point3d *goal);
	/* whether an effect on an object (its owner given) makes no particles in
	the world: on a hidden body or what it holds, driven neither by its shot,
	its charge or its throw, nor by a hit (effects.c) */
	boolean (*effect_hidden)(long object_index, long owner_object_index);
};

/* the game's mode (n64_screen_cheat_stub.c): TRUE in a Screen Cheat game */
extern unsigned char n64_screen_cheat;
/* the module's entry points while it is loaded, else NULL */
extern const struct n64_screen_cheat_entries *n64_screen_cheat_entry;

/* a game set up (n64_game.c, before its map): TRUE for Screen Cheat */
void n64_screen_cheat_begin(int on);
/* the map in, its level not yet (n64_render_game.c): the module */
void n64_screen_cheat_map_begin(void);
/* the map given back (n64_game.c): the module with it */
void n64_screen_cheat_module_end(void);
/* whether a unit is a living player's body (a bot's too), which no view
draws in Screen Cheat; and an object (a body, or what a body holds) */
boolean n64_screen_cheat_hidden_unit(long object_index);
struct object_datum;
boolean n64_screen_cheat_hidden_object(struct object_datum *object);

#endif
