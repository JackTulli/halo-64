/*
N64_PROJECTILES_MODULE.H

The projectiles' module (rom:/projectiles.dso: port/n64/src/n64_projectiles.c)
and the program: the one symbol the module exports, n64_projectiles_entries,
its entry points. The program (n64_particles.c) loads the module only while
the setting is LIGHT, HEAVY or FULL and the heap has room for it, and gives it back
first when anything else needs memory; while it is out, each call is
skipped and no tracer or glow is drawn (the dots, the program's, still are).
*/

#ifndef N64_PROJECTILES_MODULE_H
#define N64_PROJECTILES_MODULE_H

#define N64_PROJECTILES_ENTRIES "n64_projectiles_entries"

struct n64_particle_view;

struct n64_projectiles_entries
{
	/* whether a projectile of the definition is drawn by its glow, not by
	its model (a needle's: its model is only a glow); the module finds a
	stuck one's place itself */
	int (*hides_model)(long projectile_index, long definition_index);
	/* the module's segments and looks new (after its load), the map's mode
	(1 LIGHT, 2 HEAVY, 3 FULL: its long trails the FULL part's, where the
	program loaded it, else HEAVY) and the frame time (n64_particles_update's,
	kept across the module's loads) */
	void (*begin)(int map_mode, float frame_time);
	/* a projectile's move of this tick, from from to to (source/items/
	projectiles.c): its definition, its owner (a player, or NONE), whether
	the round is a tracer */
	void (*moved)(long projectile_index, long definition_index, long owner_player_index, int tracer,
		const float *from, const float *to);
	/* a frame of dt seconds: the segments one frame older where it ticked, the
	trails' life from the frame time */
	void (*update)(float dt, float frame_time, int ticked);
	/* a view's segments: views the frame's views; *mode the RDP's mode set
	(the program's dots may have set it) */
	void (*draw)(const struct n64_particle_view *view, int views, int *mode);
};

/* the module's entry points while it is loaded, else NULL (n64_particles.c) */
extern const struct n64_projectiles_entries *n64_projectiles_entry;

/* this map's charged plasma shot (a projectile definition), or NONE
(n64_render_game.c; while the module does not draw it: a dot) */
extern long n64_charged_shot;

/* the glows' texture (n64_particles.c): a soft round falloff, the top left
quarter of 16x16 I4, mirrored in S and T where it is used; in the program,
so the RDP never reads it from a module given back while a frame is in
flight */
extern const unsigned char n64_projectile_glow_texels[32];

/* the charged shot's trail (n64_particles.c, the program's, as the glows'):
the upper half of a 32x16 IA8 picture, mirrored in T (how white, and how much of
it is laid on) */
extern const unsigned char n64_projectiles_charged_texels[256];

/* the sniper ribbon's I4 mask (n64_particles.c, the program's): the long
trails' too */
extern unsigned char n64_sniper_mask[32];

/* (inside the module: n64_projectiles.c's and n64_projectiles_game.c's; the
map's mode, 1 LIGHT, 2 HEAVY, 3 FULL) */
extern int n64_projectiles_map_mode;
void n64_projectiles_segment_record(const float *from, const float *to, unsigned long color, int radius, int opacity,
	int key, int charged);
void n64_projectiles_looks_clear(void);
/* a charged plasma shot's move, for its trail (key: as a segment's) */
void n64_projectiles_charged_moved(const float *from, const float *to, int key);
int n64_projectiles_hides_model(long projectile_index, long definition_index);
void n64_projectiles_segment_still(const float *at, unsigned long color, int radius, int opacity, int key);
int n64_projectiles_model_glow(void);
int n64_projectiles_segment_fresh(int key);
void n64_projectiles_moved(long projectile_index, long definition_index, long owner_player_index, int tracer,
	const float *from, const float *to);

/* PROJECTILES FULL's long contrails: a module of its own, rom:/projectiles_full.dso
(n64_projectiles_full.c), loaded by the program with the projectiles' module only at FULL and where the heap has its
room; its entry points while it is in (else NULL), for the projectiles' module */
#define N64_PROJECTILES_FULL_ENTRIES "n64_projectiles_full_entries"
struct n64_projectiles_full_entries
{
	/* a projectile's move of this tick (one with a look), its long trail's if it has one: its key (absolute
	index + 1) and its definition */
	void (*record)(const float *from, const float *to, int key, long definition_index);
	/* a frame of dt seconds */
	void (*update)(float dt);
	/* a view's long trails (*mode: the RDP's mode set, 3 its own) */
	void (*draw)(const struct n64_particle_view *view, int views, int *mode);
};
extern const struct n64_projectiles_full_entries *n64_projectiles_full_entry;

#endif
