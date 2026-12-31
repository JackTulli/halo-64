#ifdef HALO_N64_PC_EXPANSION
#include "n64_pc_content.h"
#endif
/*
N64.H

The bridge between the two halves of the N64 platform layer. Units compiled
with the game's ABI and the XDK declarations (xdk_*.c, the game itself)
cannot include libdragon's headers (both declare the same names), so the
libdragon-facing units (n64_*.c) export what the game side needs through
these plain-C declarations.
*/

#ifndef __HALO_N64_H
#define __HALO_N64_H

/* min and max of two floats, inline: newlib's fminf and fmaxf ask
__fpclassifyf about both arguments, calls in per-particle and per-object
loops (no NaNs come here) */
static inline float n64_min_f(float a, float b) { return a < b ? a : b; }
static inline float n64_max_f(float a, float b) { return a > b ? a : b; }

#ifdef __cplusplus
extern "C" {
#endif

/* ---------- system (n64_main.c) */

/* debug output, one line per call (no newline needed) */
void n64_log(const char *text);
/* a fatal error: shows the message on screen and stops */
void n64_fatal(const char *text) __attribute__((noreturn));
/* prints the call stack to the debug output */
void n64_backtrace(void);
/* the CPU's count register: 46.875 MHz, wraps every 91 s */
unsigned long n64_ticks(void);
/* the same counter in 64 bits, never wrapping */
unsigned long long n64_ticks64(void);
#define N64_TICKS_PER_SECOND 46875000
/* microseconds since boot, 64 bits */
unsigned long long n64_microseconds(void);
/* busy-waits */
void n64_wait_microseconds(unsigned long microseconds);
/* memory left on the heap, and the largest free block */
unsigned long n64_heap_free(void);
/* the bytes the uncached blocks' allocator asks memalign for (n64_main.c) */
unsigned long n64_heap_uncached_asked(int align, unsigned long size);
/* x / 255 for x up to 255 x 255, exactly, in four simple operations (GCC
makes a division by 255 a 64-bit multiply and shifts: the multiply and its
result's wait are most of a dozen cycles) */
static inline unsigned n64_div255(unsigned x)
{
	return (x + 1 + (x >> 8)) >> 8;
}
unsigned long n64_heap_describe(char *text, unsigned long size);
int n64_heap_pieces(unsigned long *sizes, int max, unsigned long least);
/* up to max whole numbers of text: how many were read, as sscanf's
"%d %d ..." counts them (n64_cold.c) */
int n64_read_numbers(const char *text, int *numbers, int max);
unsigned long n64_heap_top(char **start);
unsigned long n64_heap_if_freed(void *block, unsigned long *largest);
unsigned n64_rdram_banks(const void *start, unsigned long size);
extern unsigned n64_surface_banks;
int n64_display_home_has(const void *block);
void *n64_uncached_block(int align, unsigned long size, int reserve);
int n64_heap_has(unsigned long size);
/* n64_heap_has and n64_heap_free without the bytes the map gave the heap
(n64_map_given) */
int n64_heap_has_held(unsigned long size);
unsigned long n64_heap_free_held(void);
/* whether realloc(block, size) grows block where it is */
int n64_heap_grows_in_place(void *block, unsigned long size);
int n64_heap_has_pieces(unsigned long first, int count, unsigned long each);
int n64_heap_window(void *const *blocks, int count, unsigned long size, unsigned char *chosen);
void n64_heap_dump(const char *tag, const void *start);
/* the maps' home (n64_game.c) and the display buffers lent from it
(n64_main.c, n64_render.c) */
void n64_map_home_reserve(void);
void *n64_map_home_free_part(unsigned long *size);
void n64_map_give_back(void);
/* bytes of the maps' home that the map's image no longer takes, for the
level's geometry (n64_game.c); NULL if there are not so many */
void *n64_map_held_take(unsigned long size);
/* ... and for the bots' module and path memory, after it (n64_bots_stub.c) */
void *n64_map_held_bots(unsigned long *size, int last);
void n64_map_held_bots_keep(unsigned long size);
/* the bytes of the maps' home that the map's image left out, for the display's
buffers: how many there are, and taken from or given back to them (n64_game.c) */
unsigned long n64_map_held(void);
void n64_map_held_lend(long size);
void n64_map_take_back(int last);
void *n64_map_given(unsigned long *size);
void n64_display_set_home(void *start, unsigned long size);
void n64_display_lend(void *start, unsigned long size);
void n64_display_set_room(void **starts, const unsigned long *sizes, const char *whole, int count);
void n64_display_lend_room(int on);
int n64_render_home_in_use(void);
int n64_render_view_models_hidden(void);
/* a reserve for libdragon's uncached blocks (n64_main.c); the part of it lent
to a full heap for the HUD's recordings; and the heap's bytes uncached blocks
took so far */
#define N64_UNCACHED_RESERVE (64 * 1024)
#define N64_UNCACHED_RESERVE_LENT (32 * 1024)
int n64_uncached_reserve_take(void);
void n64_uncached_reserve_lend(void);
unsigned long n64_uncached_reserve_bytes(void);
unsigned long n64_uncached_taken(void);
void n64_uncached_reserve_release(void);
void n64_uncached_reserve_settle(void);
int n64_uncached_reserve_missing(void);
int n64_uncached_reserve_spent(void);

/* the test flags: n64_debug_flag, n64_debug_text (left out of release
programs) */
#include "n64_debug_flags.h"
/* the profiler samples only inside a zone with the flag profile_zone */
extern volatile int n64_profile_zone;

/* ---------- cartridge files (n64_files.c): DragonFS, read-only */

/* "rom:/" (n64_romfs.c), instead of libdragon's dfs_init: its table of files
is read where it is, not kept in the heap */
#define N64_ROMFS_CARTRIDGE 0
#ifdef HALO_N64_MAP_PACKS
#define N64_ROMFS_PACK 1 /* a map pack's (n64_pack.h), in the cart's memory */
#define N64_ROMFS_IMAGES 2
#else
#define N64_ROMFS_IMAGES 1
#endif
void n64_romfs_start(void);
/* a DragonFS image's files made "rom:/" files (address 0: no longer): 1 if
there is one at that address */
int n64_romfs_mount(int number, unsigned long address);
/* map packs (n64_pack.c), by the menu's list of maps: whether the cartridge has
the map's files (0) or a pack has them, and how that is (n64_pack.h); the room
the image of a pack's map needs, 0 without one; a map's files made ready, 1
(at once, where the cartridge has them) or 0. Only the program built with
HALO_N64_MAP_PACKS has any of it (port.json "map_packs") */
#ifdef HALO_N64_MAP_PACKS
int n64_pack_state(int map);
unsigned long n64_pack_image_bytes(int map);
int n64_pack_load(int map, void (*progress)(float));
#else
#define n64_pack_state(map) 0
#define n64_pack_image_bytes(map) 0UL
#define n64_pack_load(map, progress) 1
#endif

/* returns a handle (>= 0) or -1 */
long n64_file_open(const char *path);
long n64_file_size(long handle);
long n64_file_read(long handle, void *buffer, long size);
long n64_file_seek(long handle, long offset);
void n64_file_close(long handle);

/* ---------- animation frames streamed from the cartridge (n64_anim.c) */

void n64_animation_open(const char *map_name);
void n64_animation_rests(void);
void *n64_animation_frame(long data_offset, long data_size, short frame_index, short frame_size);

/* ---------- controllers (n64_input.c) */

struct n64_pad
{
	unsigned char connected;
	/* N64_PAD_N64, or N64_PAD_GAMECUBE: a GameCube controller on a passive
	adapter (libdragon's JOYPAD_STYLE_GCN), whose C-stick, analog triggers
	and X and Y are below; 0 on an N64 controller */
	unsigned char style;
	unsigned char travel_l, travel_r; /* 0 let go, about 200 all the way in (from the trigger's origin), 255 clicked */
	signed char stick_x, stick_y;
	/* N64_BUTTON_* (a GameCube controller's L and R: the triggers' clicks):
	buttons, for what a press does: down now or pressed since the last frame
	(n64_presses.h); held, for what goes on while a button is down (walking,
	looking): down in the newest read */
	unsigned short buttons, held;
	signed char cstick_x, cstick_y; /* about -76 to 76, from the C-stick's origin */
};

enum { N64_PAD_N64, N64_PAD_GAMECUBE };

enum
{
	N64_BUTTON_A = 1 << 0,
	N64_BUTTON_B = 1 << 1,
	N64_BUTTON_Z = 1 << 2,
	N64_BUTTON_START = 1 << 3,
	N64_BUTTON_D_UP = 1 << 4,
	N64_BUTTON_D_DOWN = 1 << 5,
	N64_BUTTON_D_LEFT = 1 << 6,
	N64_BUTTON_D_RIGHT = 1 << 7,
	N64_BUTTON_L = 1 << 8,
	N64_BUTTON_R = 1 << 9,
	N64_BUTTON_C_UP = 1 << 10,
	N64_BUTTON_C_DOWN = 1 << 11,
	N64_BUTTON_C_LEFT = 1 << 12,
	N64_BUTTON_C_RIGHT = 1 << 13,
	/* a GameCube controller's (libdragon's C buttons from its C-stick are
	in C_UP to C_RIGHT too) */
	N64_BUTTON_X = 1 << 14,
	N64_BUTTON_Y = 1 << 15,
};

/* what is kept from the first map on, made at boot, at the heap's bottom
(n64_main.c): the animation cache, the HUD's meters, blip and font, the
explosions' fireball */
void n64_animation_reserve(void);
void n64_hud_reserve(void);
void n64_particles_reserve(void);
void n64_hud_release(void);
void n64_particles_release(void);

/* a game's frame: what n64_input_get gives until the next, each press since
the last frame given once (xdk_input.c alone asks: once a frame) */
void n64_input_frame(void);
/* the newest read, for the sticks and n64_input_get's held, and the presses
up to now (a frame's buttons stay as they are) */
void n64_input_poll(void);
void n64_input_get(int port, struct n64_pad *pad);
/* a GameCube controller in a port (on a passive adapter: the game reads it
itself) */
int n64_input_gamecube(int port);
/* the scheme a port plays: N64_SCHEME_GAMECUBE with a GameCube controller,
else its N64 scheme */
int n64_controls_scheme(int port);
/* the buttons pressed on a port since this was last asked, for the menus
(N64_BUTTON_*; n64_input_take_raw: as libdragon's joypad_buttons_t), and every
press that nobody has been given yet forgotten, the game's too (made while
nobody could act: a loading screen, a pause) */
unsigned short n64_input_take_pressed(int port);
unsigned short n64_input_take_raw(int port);
void n64_input_clear_pressed(void);
/* the game's gamepads read as untouched (xdk_input.c): while the pause
menu is up, and as N64_INPUT_LOADING from a map's load to its first frame */
extern int n64_input_blocked;
#define N64_INPUT_LOADING 2
/* the Rumble Pak (n64_input.c): a frame's motor speeds (0-1, Halo's heavy
and light motors), from XInputSetState; whether a port has one; the
menu's buzz (frames) and its frame (every motor off but that) */
void n64_input_rumble(int port, float left, float right);
int n64_input_rumble_present(int port);
void n64_input_rumble_pulse(int port, int frames);
void n64_input_rumble_menu_frame(void);

/* each controller port's controls, chosen on the menu's CONTROLS page and
read by xdk_input.c (all zero: the standard scheme, crouch held, look not
inverted) */
enum
{
	N64_SCHEME_STANDARD,      /* the stick looks, the C buttons move */
	N64_SCHEME_BUMPER_JUMPER, /* the standard one, R jumping and A throwing grenades */
	N64_SCHEME_GOLDENEYE,     /* the stick turns and walks, C left and right strafe, C up and down look */
	N64_SCHEME_NORTH,         /* the stick walks and strafes, the C buttons look */
	N64_SCHEME_GOLDEN_STYLE,  /* optional free aim, held R and threshold turning */
	N64_SCHEME_DPAD,          /* the stick looks, the D-pad moves, the C buttons do the D-pad's */
	/* two controllers, one in each hand (GoldenEye's and Perfect Dark's 2.x
	styles; xdk_input.c's dual_pads): */
	N64_SCHEME_DUAL_MODERN,       /* the left stick walks and strafes, the right one looks */
	N64_SCHEME_DUAL_MODERN_LEFT,  /* the same with the hands swapped */
	N64_SCHEME_DUAL_CLASSIC,      /* the left stick walks and turns, the right one strafes and looks up and down */
	N64_SCHEME_DUAL_CLASSIC_LEFT, /* the same with the hands swapped */
	N64_SCHEME_COUNT
};

/* a GameCube controller's scheme: its two sticks as Halo's own Xbox
controls (xdk_input.c's gamecube_pad). A port's controller chooses the
set: an N64 controller plays its N64 scheme (n64_controls.scheme, kept),
a GameCube controller this one, which is never kept (the only one of its
set) */
#define N64_SCHEME_GAMECUBE N64_SCHEME_COUNT

#define N64_SCHEME_IS_DUAL(scheme) ((scheme) >= N64_SCHEME_DUAL_MODERN && (scheme) <= N64_SCHEME_DUAL_CLASSIC_LEFT)
/* the left hand aims (fires with its Z), the right one moves */
#define N64_SCHEME_DUAL_LEFT_AIMS(scheme) ((scheme) == N64_SCHEME_DUAL_MODERN_LEFT || (scheme) == N64_SCHEME_DUAL_CLASSIC_LEFT)
/* the moving stick turns and the aiming one strafes */
#define N64_SCHEME_DUAL_TURNS(scheme) ((scheme) == N64_SCHEME_DUAL_CLASSIC || (scheme) == N64_SCHEME_DUAL_CLASSIC_LEFT)

struct n64_controls
{
	unsigned char scheme;        /* N64_SCHEME_* */
	unsigned char toggle_crouch; /* crouch toggled by its button, not held */
	unsigned char inverted;      /* pushing up looks down */
	unsigned char swap_fire;     /* fire on the grenade's button, grenades on Z */
	/* look speeds, the stick's and the C buttons': the menu's 1-10 less 5
	(all zero: 5), 1.25 times faster a step */
	signed char stick_speed, c_speed;
	/* (xdk_input.c's) the toggled crouch */
	unsigned char crouched;
	/* the Rumble Pak turned off on the CONTROLS page (n64_input.c) */
	unsigned char no_rumble;
	/* a two-controller scheme's second controller: 0 automatic (n64_input_pairs),
	else its port + 1 */
	unsigned char partner;
	/* the player's colour, chosen on the pause menu's COLOR page: 0 none
	(the player's place's colour), else a Halo colour (N64_COLOURS) + 1 */
	unsigned char colour;
	/* the player's name, chosen on the game setup page (C-left / C-right):
	0 none (PLAYER and its port's number), else the index of a name of the
	bots' name list (n64_player_name) + 1 */
	unsigned short name;
	/* (xdk_input.c's) the buttons last read */
	unsigned short last_buttons;
};

extern struct n64_controls n64_controls[4];

/* the schemes' names, as the menus show them; the buttons that fire and
throw grenades with a port's controls ("Z", "R", "A", "D-LEFT", "LEFT Z",
"RIGHT Z": as xdk_input.c's pad_to_gamepad has them) */
const char *n64_scheme_name(int scheme);
const char *n64_fire_button_name(int port);
const char *n64_grenade_button_name(int port);
/* the button of a port's scheme for one that Halo names, 0-15 in its order
(A B X Y, black, white, the left and right triggers, the D-pad, Start, Back,
the sticks' clicks): 'A' 'B' 'Z' 'L' 'R', a GameCube controller's 'X' 'Y',
'S' for START, the C buttons '^' 'v' '<' '>', the D-pad 'u' 'd' 'l' 'r';
0: none */
int n64_player_button(int port, int number);
/* what moves and looks in it: "the C buttons", "the Control Stick" (the
campaign's) */
const char *n64_player_stick_name(int port, int look);
/* the second controllers of the two-controller players (n64_input.c):
partner[port] = the port of that player's other controller, or -1 (not a
two-controller player, or no controller to be had). players: a bit each for
the ports that are players' own controllers, or -1 on the menu's CONTROLS
page (every controller a player's but those taken as an earlier port's
second). A player's chosen port, else (automatic) Perfect Dark's pairs --
1 and 3, 2 and 4 -- else the first other free one; a controller is taken
once, by the lowest port first, never one that is a player's own */
void n64_input_pairs(int players, signed char partner[4]);
/* a SECOND PAD row's value: "AUTO: PORT 3", "PORT 3", "AUTO: NONE FREE",
"PORT 3 (NO PAD)" (resolved: the port n64_input_pairs found, or -1) */
void n64_input_partner_text(int port, int resolved, char *text, int size);
/* the next SECOND PAD choice: automatic, then each other port */
void n64_input_partner_step(int port, int step);
/* in a game (xdk_input.c): the second controllers found at the last poll
(the players being the game's), and whose second controller a port is (its
player's port, or -1) */
extern signed char n64_input_partners[4];
int n64_input_partner_of(int port);
/* the game's players, the first of n64_gamepad_ports (port/n64/game/n64_game.c) */
extern int n64_gamepad_players;

/* Shared by title Controls and the in-game, per-port Controls panels. */
enum { CONTROL_SCHEME, CONTROL_CROUCH, CONTROL_LOOK, CONTROL_FIRE, CONTROL_STICK_SPEED, CONTROL_C_SPEED,
	CONTROL_RUMBLE, CONTROL_COUNT };
void n64_controls_step(int port, int row, int step, int cycle);
void n64_controls_save(void);

/* a local player's look speeds across and up and down (xdk_input.c; Halo's
turning rates times them, source/game/player_control.c): the sensitivity of
whichever turns that way in the player's scheme, the stick or the C buttons */
void n64_look_speed(int local_player_index, float *yaw, float *pitch);
/* whether a port's look speed for the stick (or with c_buttons, for the C
buttons) turns the player in its scheme: the stick's but in NORTH, the C
buttons' only where they look (NORTH, GOLDENEYE, GOLDEN STYLE) */
int n64_look_speed_acts(int port, int c_buttons);
int n64_golden_raw(int local_player_index, float *x, float *y, int *aim);
int n64_golden_selected(int local_player_index);
int n64_golden_active(int local_player_index);
int n64_golden_manual(int local_player_index);
void n64_golden_update(int local, float dt, float *yaw, float *pitch, float *forward, float *strafe);
void n64_golden_reset(void);
void n64_golden_ray(int local_player_index, float *direction);
void n64_golden_move(int local, float *forward, float *strafe);
void n64_golden_weapon_axes(int local, float *forward, float *up);
int n64_golden_projectile(long player_index, const float *position, float *direction, long *target_object_index);
unsigned short n64_golden_buttons(int local);
int n64_golden_zoom(int local, long weapon_index);
void n64_golden_cursor(int local_player_index, float *x, float *y);
void n64_modifiers_set(int big_head, int paintball);
int n64_big_head_enabled(void);
int n64_paint_enabled(void);
struct n64_paint_vertex { float position[3], uv[2]; };
#define N64_PAINT_VERTICES 12
void n64_paint_submit(const struct n64_paint_vertex *vertices, int count, int pattern);
void n64_paint_reset(const char *map_name);
void n64_decal_submit(const struct n64_paint_vertex *vertices, int count, const char *name,
    float lifetime, float fade, const unsigned char color[4]);
void n64_paint_update(float dt);
struct n64_particle_view;
void n64_paint_draw(const struct n64_particle_view *view);
/* the depth steps a mark (its centre in world units, its plane's unit
normal) needs past its own pull when it lies on one of the
level's nearer panels: they are drawn that much nearer; 0 in a level
without them, or off them (n64_render.c) */
int n64_render_level_nearer_steps(const float centre[3], const float normal[3]);
/* the level has its permanent decals laid in it (tools/n64/level_decals.py) */
int n64_render_level_decals_baked(void);
/* SCREEN CHEAT's shadows on a view, after the decals (its module's, while
it is loaded; else NULL: port/n64/game/n64_screen_cheat_stub.c) */
extern void (*n64_screen_cheat_shadows)(const struct n64_particle_view *view);
/* Settings: DECALS -- the game's own (bullet holes, blood, scorch marks) on
or off; paintball's paint is the game setup's */
void n64_paint_set_decals(int on);
/* Shared immutable ink art and palette; no per-view mark search. */
const unsigned char *n64_paint_mask(int pattern);
const unsigned char *n64_paint_color(int color);
int n64_paint_next_color(void);
int n64_paint_effect(const char *name);
void n64_paint_splash(const float position[3], float radius, int color);


/* ---------- the renderer (n64_render.c)

A frame is n64_render_frame_begin, one n64_render_view per player's view,
then n64_render_frame_end, which shows it. Positions are the game's world
units; the views' rectangles are pixels of the screen: the game's 320x240,
the menu's 640x480 (n64_render_set_menu_display). */

struct n64_view
{
	float position[3];
	float forward[3];
	float up[3];
	float vertical_field_of_view;
	float z_near, z_far;
	/* 0, or in a scope the game's own near plane, where z_near is farther out:
	what is in view is asked with it, because the game goes by that (a bot's
	pose rate, a body at rest) */
	float z_near_game;
	short x0, y0, x1, y1;
	short local_player_index;
	/* the level's clusters seen from the eye's (Halo's potentially visible
	set: a bit per cluster), or NULL for all of them */
	short cluster_count;
	const unsigned long *visible_clusters;
	/* the game's time in ticks: a ground mist drifts by it, so that it stands
	still when the game does */
	long tick;
	/* the drawn eye and all about it that the near plane may cut is open air
	(only asked for with a level that has a sight table:
	n64_render_level_has_sight): the table holds from there */
	short eye_open;
};

/* An object drawn away from where the game keeps it (n64_vehicle_smooth.c:
a vehicle between its physics steps, and what rides it). Each node is
turned by turn (rows; only if turns) about pivot, then moved by move. The
vehicle's own nodes in held_nodes[g] (a gunned turret, held on its aim)
are moved by held_move[g] alone. Draw only: the game's matrices stay as
they are. A body between its poses (n64_body_smooth.c) is turned about the
vertical alone (turns N64_MOTION_LEVEL), and its legs' joints first go on
by themselves (legs) */
#define N64_MOTION_GROUPS 4
#define N64_MOTION_LEVEL 2
#define N64_LEG_NODES 6
struct n64_leg_motion
{
	/* hip, knee, ankle of each leg: a bit each, the nodes, how far each goes
	on, and the small turn (an axis as long as its angle) of the bone under it */
	unsigned long nodes[2];
	signed char node[N64_LEG_NODES];
	float on[N64_LEG_NODES][3], bend[N64_LEG_NODES][3];
};
struct n64_motion
{
	float turn[9], pivot[3], move[3];
	int turns;
	const struct n64_leg_motion *legs;
	int held_count;
	unsigned long held_nodes[N64_MOTION_GROUPS][2];
	float held_move[N64_MOTION_GROUPS][3];
};
/* a motion's group for one object (n64_render_set_motion): the vehicle
itself (its held nodes moved alone, the rest turned and moved); a rider
(every node turned and moved); 0 and up, every node moved by that held
group's move alone (a gunner on a held turret) */
#define N64_MOTION_VEHICLE (-1)
#define N64_MOTION_RIDER (-2)
/* the objects drawn next (n64_render_object and the others) drawn moved
by motion, by group's rule, until NULL: set around one object's draw. The
game's matrices are not changed; its bounding sphere stays the game's (a
view culls by the game's places and eye, n64_render_view_cull_eye) */
void n64_render_set_motion(const struct n64_motion *motion, int group);
/* the same with a motion that find gives for its number, asked for only if
the object is drawn: one out of the view costs nothing */
void n64_render_find_motion(const struct n64_motion *(*find)(int number), int number, int group);
/* point p (world units) moved as a rider's point by motion (group: a held
group's move alone, else turned and moved) */
void n64_motion_point(const struct n64_motion *motion, int group, const float *p, float *out);

/* an object to draw in the current view: its model (the model tag's index),
its node matrices as the game keeps them (real_matrix4x3: scale, forward,
left, up, position; world units), the permutation of each region, and its
bounding sphere */
struct n64_object
{
	/* (first, 16 bytes together: all that n64_render_sift reads) */
	float center[3];
	float radius;
	short model_tag_index;
	short node_count;
	const float *node_matrices;
	const unsigned char *region_permutations;
	unsigned char region_count; /* (at most MAXIMUM_REGIONS_PER_OBJECT, 8) */
	/* the shield's flare: its strength, 0 (none) to 255 -- Halo's own value
	for a biped whose plasma modifier shader glows (n64_render_game.c), its
	colour given just before (n64_render_set_flare_color) */
	unsigned char flare;
	signed char head_node; /* -1: unchanged; renderer only, collision never changes */
	/* Halo's own end for its model: left out under so many pixels of Halo's
	640x480 picture (its tag's lowest cutoff); 0: none */
	unsigned char least_pixels;
	unsigned long head_mask[2];
	/* a player's colour (where the model's textures take it), else white */
	unsigned char tint[4];
	/* the object (non-zero, the same in every view of a frame: its node
	matrices are converted once a frame), or 0 */
	unsigned long key;
	/* an obstacle -- scenery, a machine, a control or a light fixture with
	a collision model: its definition's absolute tag index + 1, its stand-in
	drawn where its model is not (levels/<map>.sti); 0: none */
	unsigned short obstacle_definition;
	/* its model's tier for the model cache (n64_render.c load_model), most
	wanted first: N64_TIER_FIRST_PERSON the local player's own view models,
	N64_TIER_ACTOR bipeds, vehicles and what a unit carries,
	N64_TIER_ITEM weapons, equipment and garbage on the ground (nothing
	shows them where their model has no room), N64_TIER_OBSTACLE scenery and
	devices that collide (their stand-ins show them where their model has no
	room; one with no stand-in to show is drawn at N64_TIER_ACTOR,
	n64_render.c), N64_TIER_DECORATION scenery and devices that do not
	collide, projectiles, and the rest */
	unsigned char tier;
	/* a projectile's (a rocket, a needle, a grenade in flight): its model
	loaded only into room no other model and no margin uses, never by
	dropping another model (n64_render.c load_model) */
	unsigned char lowest : 1;
	/* a biped: its feet show the ground mist it stands in (n64_render.c
	draw_mist_feet), and from afar it is what is hardest to see (n64_horizon.h
	horizon_widened) */
	unsigned char biped : 1;
	/* scenery, a device, or a weapon, equipment or garbage that nobody holds:
	alone what the sight table's pieces may hide (n64_render.c object_hidden).
	0 where that is not known: in an online game, in the menu */
	unsigned char still : 1;
};
#define N64_TIER_FIRST_PERSON 0
#define N64_TIER_ACTOR 1
#define N64_TIER_ITEM 2
#define N64_TIER_OBSTACLE 3
#define N64_TIER_DECORATION 4

void n64_render_initialize(void);
/* ZOOM SHADE AUTO's measure (n64_render.c): the CPU counter's ticks
(TICKS_PER_SECOND) the RDP took to darken a 320x240 picture with the
blender at the start, the longest of a few tries; 1 if BLEND is too slow
(from the RDP's clock over the latest second of frames before the first
game); 1 once the choice is made. n64_render_blend_choose makes it (once:
the first game's start) and returns n64_render_blend_slow */
extern unsigned long n64_render_blend_ticks;
extern int n64_render_blend_slow, n64_render_blend_chosen;
int n64_render_blend_choose(void);
/* the system's speed as the Settings' AUTO rows read it (ZOOM SHADE,
ARMS): 1 where the system draws at about the N64's speed, 0 where it
draws faster. It is the measure above, made once, as the first game starts
(made at once if asked before), and kept until the power is off;
n64_render_speed_known: whether it is made yet */
int n64_render_slow(void);
int n64_render_speed_known(void);
/* loads rom:/levels/<map>.lvl and its textures (with low, the lighter
<map>-low.lvl where there is one); FALSE if there is none */
/* the game's local players (before its level loads: the model cache's tiers) */
void n64_render_set_players(int count);
/* a game of more than 12 players, before a frame's first object */
void n64_render_many_players(void);
int n64_render_load_level(const char *map_name, int low);
/* the level loaded has a sight table: the batches that open air sees, by
place (tools/n64/level_sight.py) */
int n64_render_level_has_sight(void);
void n64_render_frame_begin(void);
/* the next frame shows no world (a game's end after its views, Halo's
render_nonplayer_frame): black; n64_render_view draws no sky, level or
marks then (the game draws nothing else of the world in such a view).
Set before the frame begins; the frame's end clears it */
void n64_render_set_blank(int blank);
int n64_render_is_blank(void);
/* what such a frame's view shows, before n64_hud_begin (n64_hud.c): a number,
the same as long as that rests, 0 while it changes */
void n64_hud_rest(long shown);
/* before n64_render_view: the next view's w normalisation from this depth
range (world units, near + far) instead of its planes' (the title's scene,
n64_menu.c) */
void n64_render_next_view_w_range(float range);
void n64_render_view(const struct n64_view *view);
/* the eye the view's objects are culled from, if not the drawn eye (after
n64_render_view: n64_render.c) */
void n64_render_view_cull_eye(const float *eye);
/* how much wider than the picture tiny3d draws triangles before it cuts them */
#define N64_GUARD_BAND 2
/* whether nothing of the level as it is drawn is in a narrow view's first bit:
its eye and, from there, the four corners of the bit's far end (the lower two,
the upper two), in the world's units; 0 in doubt */
int n64_render_level_clear(const float eye[3], const float corners[4][3]);
/* after n64_render_view: objects in that view */
/* a view's first look at many objects, before n64_render_object: a bit in
kept[] (32 an element, the first the lowest) for each that may be in the view;
one without it is not. first: the first one's center and radius, 16 bytes in a
row; stride: bytes to the next one's */
void n64_render_sift(const float *first, int stride, int count, unsigned long *kept);
/* returns whether it is in the view (not culled) */
int n64_render_object(const struct n64_object *object);
/* before a frame's views draw its objects, each object of an attachment
tree -- one that rides, is carried or carries something (a seated unit, a
held weapon, a vehicle with riders, a body with its weapon) -- with its
tree, the key of the tree's root (its ultimate parent): every object of the
tree is then drawn as near as the nearest of them, beside a wall panel
drawn nearer (n64_render.c; nothing is kept on a level without them) */
void n64_render_object_tree(const struct n64_object *object, unsigned long tree);
void n64_render_keep_model(int model_tag_index);
/* devices whose parts moved and whose pose waits until a view shows them
(source/objects/objects.c): whether the map has had one, and the pose made for
an object that is in the view (its n64_object.key) */
extern int n64_object_poses_wait;
void n64_object_pose_wanted(long object_index);
/* the empty vehicle at rest that an object (n64_object.key) is or is a part
of, and its sphere: its index, or NONE (-1) */
long n64_parked_vehicle(long object_index, float *center, float *radius);
/* whether the level stands between two points */
int n64_level_between(const float *from, const float *to);
/* whether a model is longer than its vertices' 16 bits reach (n64_render.c, long_objects) */
int n64_render_model_long(int model_tag_index);
/* the model tags of the objects in the world, each once (n64_render_game.c) */
int n64_render_game_world_models(short *tags, int most);
/* n64_render_object for an object whose node matrices are in another order:
node n's matrix is node_matrices[node_remap[n]] (a first-person model's,
which are its animation graph's) */
int n64_render_object_remapped(const struct n64_object *object, const short *node_remap);
/* the first-person model drawn last (its tag's index), and its matrices as the
RSP has them (n64_render.c; MATRICES_MOVED in the lowest bit) */
extern int n64_render_first_person_model;
extern unsigned long n64_render_first_person_matrices;
/* the menu: a scene's models without a level (levels/<name>.mdl; NULL:
none), the colour a frame is cleared to (0xRRGGBB) */
void n64_render_load_scene(const char *name);
/* the title's stars: a module, rom:/titlestars.dso (n64_title_stars.c),
its one export the entries below; loaded by the menu with the title's scene
and given back with it (n64_menu.c). The stars' file (ui/stars.bin) loaded
(returns the count, 0 without them), freed; drawn after the sky's batches
are queued and before the ring's (the queued sky is drawn first; returns
the stars drawn) */
#define N64_TITLE_STARS_MODULE "rom:/titlestars.dso"
#define N64_TITLE_STARS_ENTRIES "n64_title_stars_entries"
struct n64_title_stars_entries
{
	int (*load)(const char *path);
	void (*free)(void);
	int (*draw)(void);
};
void n64_render_unload_level(void);
void n64_render_set_clear_color(unsigned long rgb);
/* how far the views see (world units): fog from start, the colour (0xRRGGBB)
reached at end, nothing drawn past it (the frame cleared to the colour);
end 0: no fog, the views' own far planes */
void n64_render_set_fog(unsigned long rgb, float start, float end);
/* after n64_render_set_fog: Halo's own fog, for a level with its far hills in
memory (rom:/levels/<map>.hzn, n64_horizon.h), whose views then show all of it;
for any other nothing. What the game reckons its views show stays
n64_render_set_fog's (n64_render_visible_range) */
void n64_render_set_horizon_fog(unsigned long rgb, float start, float end);
/* whether the last object drawn (n64_render_object) stands past that */
int n64_render_object_far(void);
/* the sky behind the views, while there is fog: its colours (0xRRGGBB) at
0, 15, 30, 50 and 90 degrees above the horizon (N64_SKY_STOPS), or NULL:
the fog's colour alone */
#define N64_SKY_STOPS 5
void n64_render_set_sky(const unsigned long *colors);
/* the FPS counter's line of the game's own (n64_campaign.c), 0 for none */
int n64_game_debug_line(char *text, int size);
int n64_game_debug_line_2(char *text, int size);
/* the views this frame: small views draw objects' far versions sooner */
void n64_render_set_view_count(int count);
/* the next frame's views, before it begins: count x (x0, y0, x1, y1) in the
game's 640x480 layout, as render_frame places them (the frame's colour
clear is left out where a sky writes every pixel of views that cover the
picture) */
void n64_render_set_view_bounds(const short *bounds, int count);
/* then the first-person weapon: its own near plane, drawn over the world */
void n64_render_first_person_begin(void);
void n64_render_frame_end(void);
/* draws the objects queued so far (n64_render_object queues them, sorted
by texture): before 2D drawn over them */
void n64_render_flush(void);
/* n64_render_flush, then the 2D over the views (the HUD's phase of the counter) */
void n64_render_hud_phase(void);
/* a view's HUD drawn: the next view's 3D may follow (HUD RESOLUTION HIGH
DETAIL) */
void n64_render_hud_end(void);
/* (n64_hud_end, each frame for each view) whether the view's teammates'
markers are drawn, and drawn: outside the view's HUD recording, which is
shown again between its turns (n64_render_game.c) */
int n64_render_hud_markers_wanted(void);
/* TEAMMATE MARKERS on or off (n64_render_game.c; the menu's CONTENT
OPTIONS, the online cartridge's SETTINGS) */
void n64_render_set_markers(int on);
void n64_render_hud_markers(void);
/* (short of room, after the projectiles' module) the teammates' markers'
sprite given back, before any model or HUD sprite, where its bytes could
hold want (the piece or shortfall wanted; 0: not known): 1 if it was given
back (n64_hud.c) */
int n64_hud_give_back_markers(unsigned long want);
/* a view's rectangle, laid out in the 3D's pixels, in the pixels its HUD
is drawn in: the same, but twice as wide where the HUD is at 640x240 over
the 3D's 320x240 (n64_render_set_hud_detail) */
void n64_render_hud_rect(int *x0, int *y0, int *x1, int *y1);
/* chunky mode (the menu's settings): from the next frame on, the views'
3D is drawn half as wide and its pixels doubled across (the HUD and text
stay at full width) */
void n64_render_set_chunky(int level); /* 0 off, 1 medium (4/5 width), 2 chunky (half) */
/* the view models' quality (the menu's settings), for the next level
loaded: 0 low, 1 medium, 2 high -- the first-person weapons and arms at
1.25 or 2 times the triangles (levels/<map>-fp1.mdl, -fp2) */
void n64_render_set_view_model_quality(int quality);
/* ARMS (Settings): the first-person arms, the hands model the weapon is
held in. AUTO leaves them out where the system draws at about the N64's
speed (n64_render_slow); ON draws them; OFF leaves them out. The weapon is
drawn as ever. Set as a game starts; n64_render_arms_hidden: whether this
game leaves them out (n64_render_game.c) */
enum { N64_ARMS_AUTO, N64_ARMS_ON, N64_ARMS_OFF };
void n64_render_set_arms(int arms);
int n64_render_arms_hidden(void);
/* (the custom cartridge) the first-person model handed to the renderer
next is the arms, on: they keep the model cache's whole margin, the weapon
a smaller one (n64_render.c load_model) */
void n64_render_view_model_arms(int on);
/* the FPS counter in the corner (off in the menu) */
void n64_render_show_counter(int on);
/* the line below the FPS counter's last line at the last frame (0: none
drawn): the pause screens keep below it */
int n64_render_counter_bottom(void);
/* a pause screen covers this frame's picture (n64_hud.c): the line between
two views, drawn after the HUD, is left out of it */
void n64_render_pause_covers(void);
/* whether a pause screen covers this frame, from the game's pause input
before the views are drawn (n64_game.c): Halo's HUD leaves its messages out
under it (hud.c hud_draw_screen) */
void n64_render_set_pause_covered(int on);
int n64_render_pause_covered(void);
/* the menu's display, 640x480 interlaced (two buffers and a z-buffer of
that size), or back to the game's 320x240: the old display's memory freed
first, the game's buffers where they were before the menu */
void n64_render_set_menu_display(int on);
int n64_render_screen_width(void);
/* Settings: the game in more detail, tried once the map is in -- level 1,
HIGH DETAIL: 640x240 at 240p (Perfect Dark's high resolution), else 520x240
or 480x240 where the map leaves less room; level 2, ULTRA DETAIL: 480i
(640x480, else 512x480), else as high detail; else 320x240 and a word on
the screen. 0: off. The anamorphic picture (16:9 squeezed into 4:3: a wider
view across, the HUD squeezed about each view's middle) */
#define N64_DETAIL_HIGH 1
#define N64_DETAIL_ULTRA 2
void n64_render_set_high_detail(int level);
/* Settings: HUD RESOLUTION HIGH DETAIL -- the HUD and text at 640x240 at
240p, as high detail draws them, over the 3D's 320x240 picture (medium and
chunky widen theirs to it first; each of its pixels shown twice across),
tried once the map is in; else as without it (no word on the screen, only a
line in the debug log). Nothing with high or ultra detail: their HUD is at
their own resolution already. 0 (STANDARD): the HUD 320 across, as before */
void n64_render_set_hud_detail(int on);
void n64_render_set_anamorphic(int on);
/* Settings: ANTI-ALIASING (the RDP's coverage on opaque surfaces, the VI's
filter smoothing their edges) and DEDITHER (the VI rebuilding colour from
the dither: from the next display made) */
void n64_render_set_antialias(int on);
void n64_render_set_dedither(int on);
/* Settings: HIGH DETAIL VIDEO STANDARD (1) or SAFE (0, the default): a
temporary workaround, n64_render.c's want_standard_video; from the next
display made */
void n64_render_set_standard_video(int on);
/* the N64's pixels for one of the game's units (it lays the views and the
HUD out on a 640x480 screen), across and down; the HUD's squeeze */
float n64_render_layout_scale_x(void);
float n64_render_layout_scale_y(void);
float n64_render_hud_squeeze(void);
int n64_render_screen_height(void);

/* ---------- sound (n64_sound.c): the main menu's music, the game's
sounds (port/n64/game/n64_sound_game.c) */

/* SOUND QUALITY (Settings): the rate the sound is mixed at, set once, at
start-up, before the sound is made (n64_main.c), from the settings record
(n64_menu_sound_crunchy): CLEAN 22,050 Hz, the samples' own; CRUNCHY
11,025 Hz, a rougher sound with half the samples mixed; AUTO CRUNCHY where
the last session's speed measure (ZOOM SHADE AUTO's, kept in the record)
found the system at about the N64's speed, else CLEAN. A change applies at
the next start. n64_sound_set_crunchy: before n64_sound_initialize;
n64_sound_crunchy: whether 11,025 Hz is in force */
enum { N64_SOUND_QUALITY_AUTO, N64_SOUND_QUALITY_CLEAN, N64_SOUND_QUALITY_CRUNCHY };
void n64_sound_set_crunchy(int crunchy);
int n64_sound_crunchy(void);
int n64_menu_sound_crunchy(void);
void n64_sound_initialize(void);
void n64_sound_reserve(void);
/* the mixer fed (every frame's end, and between ticks and views) and the
music's next track started */
void n64_sound_poll(void);
/* the title music from its start (not again while it plays), and off */
void n64_music_start(void);
void n64_music_stop(void);
/* the map's sounds: rom:/snd/<map>.ofs, the offsets in the sound bank of
the files of the map's sound list (FALSE: none) */
int n64_sound_load_map(const char *map_name);
void n64_sound_unload_map(void);
/* plays file `file` of the map's list on a voice (a free one, or the
cheapest of no higher priority, 0-255): its volume 0-1, pan -1 (left) to 1
(right), pitch (a rate: 1 as recorded), looping or once; returns the voice
(>= 0) or -1 */
long n64_voice_play(int file, float volume, float pan, float pitch, int priority, int loop);
void n64_voice_set(long voice, float volume, float pan, float pitch);
void n64_voice_stop(long voice);
/* FALSE once it has ended, been stopped or been stolen */
int n64_voice_playing(long voice);
void n64_voice_stop_all(void);
/* the game's voices silent while the game is paused (they play on
unheard), and heard again */
void n64_sound_pause(int paused);
/* a round's sounds unheard until its first frame is shown (n64_game.c) */
void n64_sound_hold(int held);
void n64_sound_statistics(unsigned long *started, unsigned long *stolen, unsigned long *refused);

/* ---------- particles (n64_particles.c): what effects make, simply */

/* an effect's particle emitter, as tools/n64/effects.py writes it */
struct n64_fx_emitter
{
	unsigned char location;
	unsigned char flags; /* camera mode (0-1), attached (2), additive (3) */
	unsigned char cell, distribution;
	unsigned char count_min, count_max, violence;
	signed char gravity; /* world units/s^2, x8 */
	unsigned short life_min, life_max, fade_in, fade_out; /* ms */
	float velocity_min, velocity_max, cone_angle;
	float radius_min, radius_max;
	float distribution_min, distribution_max;
	float offset[3], direction[3];
	unsigned char tint_lower[4], tint_upper[4]; /* RGBA */
	unsigned char drag; /* per second, /16 */
	unsigned char end_scale; /* /32 */
	unsigned char pad[2];
};

#define N64_FX_ADDITIVE 0x08

enum
{
	N64_PARTICLE_FIRST_PERSON = 1, /* in its local player's camera space */
	N64_PARTICLE_THIRD_PERSON_ONLY = 2, /* not in its local player's view */
	N64_PARTICLE_ADDITIVE = 4, /* its colour's alpha left out */
	N64_PARTICLE_FLAME = 8, /* source cloud-fire shape, hot core and warm edge */
	/* a shield pop's particle drawn with its own picture (SHIELD FLARE on:
	n64_pop_part); its cell holds the picture, the frame it starts on, the
	way it runs, its mirroring */
	N64_PARTICLE_POP = 16,
	N64_PARTICLE_ALONG = 32, /* (a pop's) drawn along its motion, not facing the screen */
};

struct n64_particle_spawn
{
	/* world units; first person: along the camera's right, up, forward */
	float position[3];
	float velocity[3]; /* per second, the same way */
	float radius, end_scale;
	float life, fade_in, fade_out; /* seconds */
	unsigned long color; /* RGBA */
	float gravity, drag;
	unsigned char cell, flags;
	signed char local_player; /* -1: none */
	unsigned char pad;
};

/* a view's camera, for drawing (n64_render.c) */
struct n64_particle_view
{
	float eye[3], right[3], up[3], forward[3];
	float pixels_per_unit, center_x, center_y;
	/* across: x scale of the pixels per unit (a pixel wider than tall:
	512x480, the anamorphic picture) */
	float x_scale;
	float x0, y0, x1, y1;
	float z_near, z_far; /* world units, this pass's depth */
	float z_most; /* farther than this no trail or beam is drawn, fog or none:
	the level ends there too */
	float z_least; /* nearer than this no effect is drawn; also where a scope's
	view has its near plane farther off (what is before that has depth 0) */
	float depth_pull; /* 0, or in such a view: how much nearer an effect's depth
	is, as much as the coarse steps without it hid (the wall a glow sits on
	cut it) */
	float fog_start, fog_end; /* 0: no fog */
	int local_player, first_person, chunky;
	/* chunky's or medium's: the drawn width over the view's (1/2, 4/5) */
	float chunky_scale;
};

/* the geometry Halo builds each frame (n64_dynamic.c): King of the Hill's
band, the flags' cloth. Their looks (rom:/fx/<map>.dyn) of one kind read as a
game that draws them starts (the number read), and room for a frame's
vertices made then (0: none), all given back with the map */
#define N64_DYNAMIC_HILL 1
#define N64_DYNAMIC_FLAG 2
int n64_dynamic_load(const char *map_name, int kind);
int n64_dynamic_reserve(int vertices);
void n64_dynamic_release(void);
/* a grid of world points (columns of rows, each point's x y z floats stride
bytes after the one before, a column's after the column before) drawn in the
view with the shader's look: u across its texture's width at each column
(in widths), v down its height at each row (0 to 1), each cell's two
triangles or as cells says (flags.c's tesselations; NULL: both), the look's
animations at seconds; rgba the colour where the shader has no look. key
names the grid in its frame (its vertices are made once a frame) */
void n64_dynamic_grid(unsigned long key, long shader_index, const float *points, int stride, int columns, int rows,
	const float *u, const float *v, const short *cells, float seconds, unsigned long rgba);
/* the grids drawn next are an object's that is drawn moved (its motion and
group, n64_render_set_motion: a flag's cloth that a rider carries), until
NULL */
void n64_dynamic_motion(const struct n64_motion *motion, int group);
/* the view's camera for that, its fog's colour (RGBA) and the frame's
number (n64_render.c); 0: no view. n64_render_dynamic_begin then draws the
view's objects first, before a grid is drawn */
int n64_render_dynamic_view(struct n64_particle_view *view, unsigned long *fog_rgba, unsigned long *frame);
void n64_render_dynamic_begin(void);

/* the displays that Halo draws on some weapons apart from their models
(n64_weapon_details_stub.c, its module n64_weapon_details.c). The one on the
view's own weapon: the weapon just drawn (its model tag's index; -1: none), its
nodes, its function values, Halo's time (s) for what moves on it, its opacity,
and whether its animation turns it out of its place */
extern struct n64_weapon_display
{
	int model;
	const float *node_matrices;
	const short *node_remap;
	/* the same as the RSP has them, a model's node each
	(n64_render_first_person_matrices) */
	unsigned long matrices;
	const float *functions;
	float seconds;
	/* how far from its matrices the model is drawn (n64_render_set_motion: a
	passenger's, with its vehicle) */
	float moved[3];
	unsigned char opacity, turned;
} n64_weapon_display;
/* whether a first-person model, by its name, may have one */
int n64_weapon_has_display(int model, const char *name);
/* a glow in the view that is drawn, at a place of the world: a charging
weapon's, or a thrown plasma grenade's */
struct n64_weapon_glow
{
	float at[3];
	/* the weapon's charge, 0 to 1; the grenade's: 0 in flight, and on its fuse
	(lying, or stuck to someone) how far its glow has grown, to 1 */
	float grown;
	/* the grenade's colour (0xRRGGBB); 0: a weapon's */
	unsigned long color;
	/* the grenade's: another number with each tick on its fuse (0 to 65535);
	whether it lies on something that would cut its glow off */
	unsigned short turn;
	unsigned char lies;
};
/* 1: taken (a view holds N64_WEAPON_GLOWS) and the module that draws it is in */
int n64_weapon_glow(const struct n64_weapon_glow *glow);
int n64_weapon_details_in(void);
/* (the module's) the room of a display's data, at the heap's end */
void *n64_weapon_details_take(unsigned long bytes);
/* whether an object is a grenade whose star the module draws, in place of its
effects' particles (n64_render_game.c) */
int n64_grenade_starred(long object_index);
/* a view's, after its particles, the world's or the first-person ones */
void n64_weapon_details_draw(const struct n64_particle_view *view, unsigned long frame);
/* the module given back: before other memory is looked for (1 if it was in);
with the map */
int n64_weapon_details_give_back(void);
void n64_weapon_details_release(void);
/* the heap's bytes that it holds with its data */
unsigned long n64_weapon_details_bytes(void);
/* the map's name (n64_cache_files.c) */
const char *n64_loaded_map_name(void);
/* a box (least and greatest x, y and z) that the current view can show even
in part (n64_dynamic.c): King's band tests it before it does anything else */
int n64_dynamic_in_view(const float *low, const float *high);

/* the map's particles: rom:/fx/<map>.fx */
void n64_particles_load(const char *map_name);
/* an effect's event's emitters (by the effect's tag index), or NULL; valid
until the next call */
const struct n64_fx_emitter *n64_fx_event(int effect_tag_index, int event_index, int *count);
void n64_particle_spawn(const struct n64_particle_spawn *spawn);
/* a shield pop's emitter's picture (the map's, from the converter: its
bipeds' shield depleted effects; read at the first pop with SHIELD FLARE
on): 1 and how it plays, or 0 (none: drawn as the other particles) */
enum { N64_POP_BACKWARDS = 1, N64_POP_RANDOM_START = 2, N64_POP_MIRROR_ACROSS = 4, N64_POP_MIRROR_UP = 8,
	N64_POP_ONCE = 16 /* its frames played once, then it is gone */ };
struct n64_pop_part
{
	unsigned char picture, frames, flags, along;
	float fps_low, fps_high; /* frames a second */
};
int n64_pop_part(int effect_tag_index, int event_index, int emitter_index, struct n64_pop_part *part);
void n64_flame_trail(const float *position, const float *velocity);
/* a flame of an Xbox map ended in the air, where Halo's explosion hurts: the
fire there, one a stream (its shooter; -1: not known), that the next ones keep */
void n64_flame_end(long stream, const float *position);
/* whether this program's maps can have the PC version's flame: 0 leaves its
code and its list out */
#if defined(HALO_N64_PC_EXPANSION) || defined(HALO_N64_CUSTOM_MAPS)
#define N64_PC_FLAMES 1
#else
#define N64_PC_FLAMES 0
#endif
/* The PC version's flames (n64_particles.c): each enters once, on its first
tick, with its shooter (an object's number, -1: none); n64_flame_of holds, by
its number's low bits (an object's place, of HALO_PORT_MAXIMUM_OBJECTS_PER_MAP),
the high half of the last that entered (0: a new object, projectile_new) */
#define N64_FLAME_OBJECTS 512
extern unsigned short n64_flame_of[N64_FLAME_OBJECTS];
void n64_flame(long projectile_index, const float *position, long shooter, long tick);
/* where it is and its velocity a tick, or 0 when it is gone or sticks to
somebody (projectiles.c) */
int n64_flame_place(long projectile_index, float *position, float *velocity);
/* it struck something or its time is up, between two frames: its place in the
world and its velocity there, and the part of this tick that it has flown. Then
it is deleted, or it flies on (it bounced), or burns on where it is (it sticks to
the map); stuck: it sticks to a body, and its fire ends here whatever becomes of
that body */
void n64_flame_stops(long projectile_index, const float *position, const float *velocity, long tick, float part, int stuck);
/* A sniper round's move this tick, visual only: joined into its ribbon from
the muzzle (n64_particles.c). */
void n64_sniper_ribbon(const float *start, const float *end);
/* PROJECTILES (SETTINGS): 0 off, 1 light, 2 heavy, 3 full; from the next map's load
(n64_particles.c: bullets' tracers and bolts' glows, from
source/items/projectiles.c) */
void n64_projectiles_set_mode(int mode);
/* SHIELD FLARE (SETTINGS): Halo's gold veins over a body whose shield was
hit, for 2 s; the texture made at the map's load (n64_render.c) */
enum { N64_SHIELD_FLARE_OFF, N64_SHIELD_FLARE_SIMPLE, N64_SHIELD_FLARE_STANDARD };
void n64_render_set_shield_flare(int tier);
int n64_render_shield_flare(void);
/* the colour (0xRRGGBB) of the next object's flare, before
n64_render_object */
void n64_render_set_flare_color(unsigned long rgb);
/* (the game's: of a body's left and right leg the shin's node and the foot's,
for the mist on them; -1: none; up: a place p in the node is up[0] x p.x +
up[1] x p.y + up[2] x p.z + up[3] high in the model at rest; key: its
n64_object.key) */
struct n64_foot_node { short node; float up[4]; };
void n64_render_body_feet(unsigned long key, struct n64_foot_node nodes[2][2]);

/* (the game's: a Covenant shield's colour now, 0xRRGGBB, asked for where a
view draws one; object_index: n64_object.key) */
unsigned long n64_shield_color(unsigned long object_index);
/* SCREEN CHEAT: a hidden body's flare alone, no body drawn
(n64_render_object's result) */
int n64_render_object_flare_only(const struct n64_object *object);
/* the projectiles' module given back, before a model's or a HUD image's
room is looked for (n64_render.c, n64_hud.c): 1 if it was in */
int n64_projectiles_give_back(void);
/* (with it) HUD STYLE ORIGINAL's text face, its zoomed views' module and
split screen's own reticles given back (n64_hud.c): 1 if one was in. They
take only room that leaves N64_HUD_SPARE_MARGIN free (n64_render.c's
MODEL_HEAP_MARGIN), and none while n64_hud_spare_hold counts views down */
#define N64_HUD_SPARE_MARGIN (96 * 1024)
extern unsigned short n64_hud_spare_hold;
int n64_hud_give_back_spare(void);
/* (of it the live score alone, before a display on a weapon) */
int n64_hud_give_back_score(void);
/* the heap's bytes that giving them back frees */
unsigned long n64_hud_spare_bytes(void);
/* (without that hold: before the heap is counted for a display or a level) */
void n64_hud_release_spare(void);
/* memalign and n64_module_load_spare, once more after they are given back */
void *n64_hud_spare_memalign(unsigned long align, unsigned long size);
void *n64_hud_spare_module(const char *path, const char *name, unsigned long margin, void **address);
/* the frame's objects gathered again for its later views (n64_render_game.c) */
void n64_render_gather_again(void);
/* whether bytes more fit in the heap beside everything the map shows: every
model of its objects, loaded yet or not, the cache's margin and what play
adds (hud_detail_models_room: the rule of the HUD at 640x240): 1 or 0; -1
before the map's first frame has loaded a model */
int n64_render_room_beside_models(unsigned long bytes);
/* a projectile definition's look, found by the projectiles' module
(n64_projectiles_game.c) and kept in it, N64_PROJECTILE_LOOKS of them by
definition */
struct n64_projectile_look
{
	/* its definition's absolute tag index + 1 (0: none) */
	unsigned short definition;
	/* bit 0 a trail, bit 1 a glow (bits 2-3 free); bits 4-7 the glow's
	opacity: the light volume's far alpha in 1/20, at most 14 (15: solid,
	alpha 1) */
	unsigned char parts;
	/* the glow's radius, 1/256 world units */
	unsigned char radius;
	/* RGB; the glow's length in 1/8 world units in bits 26-28 (at most
	0.875; the longest stock one is 0.75); bit 29: its model is only a glow
	(a needle's), drawn by the glow, a bright one (bit 30 the module's: the
	glow drawn for the model now); bit 31: a light is attached (a bright
	glow) */
	unsigned long color;
};
#define N64_PROJECTILE_LOOKS 16
/* a projectile definition's light volume's first frame, else NULL; a colour
(0 to 1) as 0xRRGGBB, orange where near black (projectiles.c: the glow's and
the dot's) */
struct light_volume_frame;
struct light_volume_frame const *n64_projectile_volume(long definition_index);
unsigned long n64_projectile_rgb(float red, float green, float blue);
/* the view's dots, drawn in its world pass whatever the module and the
setting: the next projectile from *cursor (0 first) whose model had no room
in the view (n64_render_game.c, n64_render_lowest_refused), its place and
its colour (N64_DOT_LARGE: a plasma grenade's, that stands in for its star:
larger); 0: none left. And as it the next charged plasma shot, which has no
model: larger too, only while the projectiles' module does not draw it */
#define N64_DOT_LARGE (1UL << 24)
int n64_projectile_dot_next(int *cursor, float position[3], unsigned long *color);
int n64_charged_shot_next(int *cursor, float position[3], unsigned long *color);
/* whether the last object drawn was a projectile's whose model had no room
(n64_render.c; cleared by asking) */
int n64_render_lowest_refused(void);
/* explosions: the N64's own flash, fireball and smoke for the effects the
converter marks (tools/n64/effects.py EXPLOSIONS), started by the effect
code (source/effects/effects.c, HALO_N64) where the effect begins */
enum
{
	N64_EXPLOSION_FRAG,
	N64_EXPLOSION_PLASMA,
	N64_EXPLOSION_ROCKET,
	N64_EXPLOSION_SHELL,
	N64_EXPLOSION_NEEDLER,
	N64_EXPLOSION_FUEL_ROD,
	N64_EXPLOSION_KINDS
};
/* the kind of explosion an effect is (by its tag index), or -1 */
int n64_explosion_kind(int effect_tag_index);
void n64_explosion(const float position[3], int kind);
void n64_particles_update(float dt);
/* the menu's setting: none made when off */
void n64_particles_set_enabled(int on);
void n64_particles_set_enhanced(int on);
int n64_particles_enhanced(void);
/* the views drawn (more views: fewer particles made) */
void n64_particles_set_view_count(int views);
void n64_particles_draw(const struct n64_particle_view *view);
void n64_particles_statistics(unsigned long *spawned, unsigned long *drawn, unsigned long *reads, int *live);
/* the view's 3D done (n64_render_game.c, after the first-person weapon):
its particles drawn */
void n64_render_view_particles(void);
/* a local player hurt by fire (source/objects/damage.c): the orange edge of
their view (n64_burn.c), a frame of dt seconds of it, and it drawn in the view's
rectangle (n64_render_view_particles) */
void n64_burn_hit(int local_player);
void n64_burn_keep(int local_player);
void n64_burn_reset(void);
void n64_burn_update(float dt);
void n64_burn_edge_draw(int local_player, int x0, int y0, int x1, int y1);
/* the RDP's mode, texture and colour were set by others */
void n64_render_forget_modes(void);

/* ---------- Halo's fonts (n64_font.c): rom:/fonts/<name>.* from
tools/n64/ui.py (large, small, interstate) */

/* the pause screens' 240-line font (n64_hud.c) freed: late 1 at the
pause's end, once the RDP has drawn the frames queued (no wait on the CPU);
0 at once, after rspq_wait (before the menu) (n64_game.c) */
void n64_hud_pause_font_release(int late);

struct n64_font;
struct n64_font *n64_font_load(const char *name);
void n64_font_free(struct n64_font *font);
int n64_font_height(const struct n64_font *font);
int n64_font_ascent(const struct n64_font *font);
int n64_font_cap_height(const struct n64_font *font);
int n64_text_width(const struct n64_font *font, const char *text);
void n64_font_extents(const struct n64_font *font, int *top, int *bottom);
/* where a text's first glyph's ink starts, in pixels right of the cursor
(its first column at least a quarter covered, less its origin; 0 without
one) */
int n64_font_ink_left(const struct n64_font *font, const char *text);
/* text with its baseline at y; color 0xAARRGGBB */
void n64_text_draw(const struct n64_font *font, int x, int y, unsigned long color, const char *text);
/* text squeezed across (x_scale, the anamorphic picture's 3/4), filtered */
void n64_text_draw_scaled(const struct n64_font *font, float x, int y, unsigned long color, const char *text,
	float x_scale);
/* the same on a ground of one colour, 0xRRGGBB: without an IA4 atlas's edge
(N64_NO_GROUND: with it). held: the texels TMEM holds from the text before,
left as this text leaves them, so that a text after another in the same rows
of the atlas loads nothing (the HUD's hud.tmem_pixels); NULL: not known */
#define N64_NO_GROUND 0xFFFFFFFFu
/* (as a ground: with the edge, the letters see-through as Halo's notices are,
n64_text_glass.h; an atlas without an edge: whole) */
#define N64_GLASS 0xFFFFFFFEu
void n64_text_draw_on(const struct n64_font *font, float x, int y, unsigned long color, unsigned long ground,
	const char *text, float x_scale, const void **held);
/* a character's left, top, width and height from the cursor on the baseline */
void n64_font_box(const struct n64_font *font, int c, int box[4]);

/* ---------- the controller's buttons in the menus' text (n64_icons.c):
a byte in a line of text each, drawn as a small picture of the N64
controller's button (A, B, START, Z, L, R, the stick), or of its D-pad or C
buttons with the ones named lit (N64_ICON_DPAD or N64_ICON_C with
N64_ICON_UP...); as text, N64_TEXT_* */
#define N64_ICON_A 0x01
#define N64_ICON_B 0x02
#define N64_ICON_START 0x03
#define N64_ICON_Z 0x04
#define N64_ICON_L 0x05
#define N64_ICON_R 0x06
#define N64_ICON_STICK 0x07
#define N64_ICON_UP 1
#define N64_ICON_DOWN 2
#define N64_ICON_LEFT 4
#define N64_ICON_RIGHT 8
#define N64_ICON_DPAD 0x10
#define N64_ICON_C 0x80
#define N64_IS_ICON(c) (((unsigned char)(c) >= N64_ICON_A && (unsigned char)(c) <= N64_ICON_STICK) || \
	((unsigned char)(c) & 0xF0) == N64_ICON_DPAD || ((unsigned char)(c) & 0xF0) == N64_ICON_C)
#define N64_TEXT_A "\x01"
#define N64_TEXT_B "\x02"
#define N64_TEXT_Z "\x04"
#define N64_TEXT_L "\x05"
#define N64_TEXT_R "\x06"
#define N64_TEXT_STICK "\x07"
#define N64_TEXT_DPAD "\x10"
#define N64_TEXT_DPAD_DOWN "\x12"
#define N64_TEXT_DPAD_UP_DOWN "\x13"
#define N64_TEXT_DPAD_LEFT "\x14"
#define N64_TEXT_DPAD_RIGHT "\x18"
#define N64_TEXT_DPAD_LEFT_RIGHT "\x1C"
#define N64_TEXT_C_UP "\x81"
#define N64_TEXT_C_DOWN "\x82"
#define N64_TEXT_C_UP_DOWN "\x83"
#define N64_TEXT_C_LEFT_RIGHT "\x8C"
#define N64_TEXT_C_BUTTONS "\x8F"
/* the N64's colours: A blue, B green, START red */
#define N64_ICON_A_COLOR 0xFF3C6CE0u
#define N64_ICON_B_COLOR 0xFF30A048u
#define N64_ICON_START_COLOR 0xFFD03838u
/* a button (code) h lines high from x (in the screen's pixels), its top at
top, square on the screen (px: the display's pixels across for a line
down; squeeze: the anamorphic picture's, else 1), its letters in font;
alpha (0 to 1) fades it. Its width in the screen's pixels; with draw 0,
only that */
float n64_icon_draw(const struct n64_font *font, int code, float x, int top, int h, float px, float squeeze,
	float alpha, int draw);
/* a round button (A, B; label NULL: none), or one with round ends and its
label between them (START): h lines high, its ends' radius across pixels,
its label scale times the font's width; its width */
float n64_icon_round(const struct n64_font *font, float x, int top, int h, float across, const char *label,
	float scale, unsigned long argb, unsigned long label_argb);
/* text naming buttons as the controls do ("Z", "LEFT Z", "D-LEFT", "C UP /
DOWN", "L / C LEFT", "R (HOLD)", "STICK" ...: n64_fire_button_name, the
CONTROL STYLE page's), each name as its byte, into out */
const char *n64_icon_names(const char *text, char *out, int size);
/* the font's own squeeze across (1, or 3/4 for the pause screens' font for
the anamorphic picture, n64_hud.c): the letters on the buttons not squeezed
twice */
extern float n64_icon_font_squeeze;
/* the input that looks in a port's scheme, as text with its button: the
stick, C up and down (GOLDENEYE, GOLDEN STYLE), the C buttons (NORTH), a
two-controller scheme's LEFT or RIGHT stick; "" for a GameCube
controller's */
const char *n64_look_input_text(int port);
/* the buttons' drawing recorded and replayed while on (n64_icons.c): the
menu's CONTROLS and CONTROL STYLE pages turn it on while they show; off, its
memory given back */
void n64_icon_cache(int on);

/* ---------- the menu (n64_menu.c): split screen multiplayer's setup */

/* the CONTENT page's IMPACT FX (n64_menu_choice.enhanced_fx): the weapons',
grenades' and impacts' particles enhanced, or as Halo has them (none at
all: SETTINGS' PARTICLES OFF) */
enum n64_impact_fx
{
	N64_IMPACT_FX_ORIGINAL = 0,
	N64_IMPACT_FX_ENHANCED = 1
};

enum n64_vehicle_selection
{
	N64_VEHICLES_MAP_DEFAULT = 0,
	N64_VEHICLES_ROCKET_HOGS = 1,
	N64_VEHICLES_ALL_MAP = 2,
	N64_VEHICLES_ALL_ROCKET = 3,
	/* none at all (every cartridge: Halo's own game variant vehicle set 1) */
	N64_VEHICLES_NONE = 4,
	N64_VEHICLES_COUNT
};

/* the most bots beside so many players on the controllers: the menu's limit
and the game's */
#define N64_MAXIMUM_BOTS 15
#define N64_GAME_PLAYERS 16 /* Halo's */

static inline int n64_most_bots(int players)
{
	int most = N64_GAME_PLAYERS - (players > 1 ? players : 1);

	return most < N64_MAXIMUM_BOTS ? most : N64_MAXIMUM_BOTS;
}

struct n64_menu_choice
{
	int game_type; /* n64_menu_game_variant */
	int map; /* n64_menu_map_folder */
	int score; /* to win: kills, flags, minutes or laps */
	/* the players: each one's controller port, team (0 red, 1 blue) and
	Halo colour index */
	int player_count;
	int ports[4], teams[4], colors[4];
	/* Firefight (port/n64/game/n64_firefight.c) instead of multiplayer:
	the map, the difficulty (0 easy to 3 legendary) */
	int firefight;
	int difficulty;
	/* multiplayer's bots (port/n64/game/n64_bots.c): how many, their
	skill (0 easy to 3 legendary) */
	int bots;
	int bot_skill;
	/* the next menu opens on its title (the pause menu's MAIN MENU), not
	the game's setup; cleared there */
	int to_title;
	/* a campaign level (the campaign cartridge, HALO_N64_CAMPAIGN): the
	map, the difficulty */
	int campaign;
	/* Session-only expansion choices; EEPROM v1 remains unchanged. */
	int weapon_set;
	int vehicle_set; /* enum n64_vehicle_selection; session only */
	int enhanced_fx; /* enum n64_impact_fx */
	int big_head;
	int paintball;
	/* SHIELDS OFF: Halo's own no-shields game option, for the whole game
	(0, the default: shields on) */
	int no_shields;
	/* FRIENDLY FIRE OFF: in a game with teams a teammate's hits take nothing
	(0, the default: on, as Halo's games are) */
	int no_friendly_fire;
	/* MOTION TRACKER OFF: Halo's OTHER PLAYERS ON RADAR off, for the whole
	game (0, the default: on). The menu's CONTENT OPTIONS, kept with the
	settings; not on the online cartridge */
	int no_tracker;
	/* an online game (the online cartridge, HALO_N64_ONLINE): the Link's
	game played, the map its; whether it has teams and the player's team.
	to_online: the next menu opens on ONLINE */
	int online;
	int online_teams, online_team;
	int to_online;
};
/* the score to win of a game that no score ends (an online game, Firefight:
port/n64/game/n64_game.c) */
#define N64_SCORE_TO_WIN_NONE 9999
void n64_menu_memory_begin(void);
void n64_map_boot_complete(void);
void n64_render_prepare_map_image(void);
void n64_render_finish_map_image(void);
/* the game's z-buffer (high and ultra detail: the display's), cached, and
its bytes: nothing uses it from the moment it is made until a frame clears
it (the loading screen's room: n64_loading.c); NULL where there is none */
void *n64_render_zbuf_home(unsigned long *size);
/* the loading screen's own 320x240 display (two pictures in room, size
bytes) while the map is read, the game's closed; with room NULL, closed:
1 where it is made */
int n64_render_loading_display(void *room, unsigned long size);

/* ---------- the loading screen (n64_loading.c): Halo's own, from the
menu's end until the round's first frame */

/* the menu's end, the menu's loading picture drawn on the game's display:
the screen up (it is drawn from the map's read), 1 where the cartridge has
it */
int n64_loading_begin(int widescreen);
/* n64_map_load's: before the game's display closes for the map's read; once
the maps' home is grown for the image (its own display and block); after
the read, before the game's display is made again; after it (the game's
z-buffer). The first and the last also where the round's first frame makes
the display again in more detail (n64_render.c) */
void n64_loading_map_close(void);
void n64_loading_read_begin(void);
void n64_loading_read_end(void);
void n64_loading_map_open(void);
/* a map pack's read (n64_pack.h), between n64_loading_begin and the map's
load: the screen up for it, 1 where it shows; it moves through part of the
progress (0 to 1), the map's load through the rest */
#ifdef HALO_N64_MAP_PACKS
int n64_loading_pack(float part);
void n64_loading_pack_step(float progress);
#endif
/* whether it shows now (the loader then reads in steps) */
int n64_loading_shown(void);
/* the load's progress (0 to 1): a drawing at most every 50 ms; in the
round's held ticks, every tick */
void n64_loading_step(float progress);
void n64_loading_held_tick(float progress);
/* the round's first frame (n64_render_frame_begin), or the menu: gone */
void n64_loading_end(void);
/* the progress at the level's setup's end (n64_render_game.c); the round's
held ticks take it to 1 */
#define N64_LOAD_SETUP_PROGRESS 0.7f
void n64_menu_memory_end(void);
void *n64_menu_alloc(unsigned long size);
void n64_menu_free(void *p);
void *n64_menu_sprite_load(const char *path);
void n64_menu_sprite_free(void *p);

/* runs the menu until a game is chosen (after a Firefight game's end, its
results page first: lines of text; after any other game's end, its setup);
the choice keeps what was chosen last time */
int n64_menu_run(struct n64_menu_choice *choice, const char *const *results, int result_count);
/* One stable automatic bot roster is shared by lobby previews and spawn. */
void n64_bots_prepare_lobby(void);
const char *n64_bot_lobby_name(int index, int bot_count);
int n64_bot_lobby_team(int index, const int *human_teams, int human_count);
const char *n64_bots_display_name(long player_index);
/* World-pose and movement cadence; non-bot units keep native single ticks. */
int n64_bot_pose_interval(long unit_index);
int n64_bot_move_interval(long unit_index);
const char *n64_menu_map_folder(int map);
int n64_menu_map_count(void);
const char *n64_menu_map_name(int map);
int n64_menu_map_from_folder(const char *folder);
const char *n64_menu_game_variant(int game_type);
int n64_menu_game_teams(int game_type);
/* Halo's colours for multiplayer players (saved games/player_profile.c's
profile_color_table, the ui's colors_list names; port/n64/game/n64_game.c):
0x00RRGGBB, the name. N64_PLAYER_COLOURS: the players' colours on the pause
menu and in the settings record at all -- not on the campaign cartridge (a
campaign of one player) nor the online cartridge (online games only), whose
programs leave that code out */
#if defined(HALO_N64_CAMPAIGN) || defined(HALO_N64_ONLINE)
#define N64_PLAYER_COLOURS 0
#else
#define N64_PLAYER_COLOURS 1
#endif
#define N64_COLOURS 18
extern const long n64_profile_color_table[N64_COLOURS];
extern const char n64_colour_names[N64_COLOURS][7];
/* the players' names: the bots' list (port/n64/game/n64_bot_names.h), up
to 11 letters (the most a Halo player's name holds). N64_PLAYER_NAMES:
chosen on the game setup page, kept in the EEPROM, the players' in local
games -- not on the campaign and online cartridges, as the colours. The
list's count, the index-th name (n64_bots_stub.c) */
#define N64_PLAYER_NAMES N64_PLAYER_COLOURS
int n64_player_name_count(void);
const char *n64_player_name(int index);
/* whether a player of the game being set up or played holds the index-th
name: then no bot takes it (n64_game.c) */
int n64_game_name_held(int index);
/* the name the index-th player on the controllers chose, in the list's
case; NULL: none (PLAYER and the port's number), an online game, a
campaign (n64_game.c) */
const char *n64_game_player_name(long index);
/* a colour, 0xRRGGBB, as the k-th player after the first who share it in
a game without teams has it (k 0: as it is): its hue turned +20, -20, +40
degrees; white, black and gray, whose hue cannot move, a step lighter or
darker (n64_game.c). The players' Spartans (n64_game_player_shade), their
setup cards and the pause scoreboard's swatches */
unsigned long n64_colour_shade(unsigned long rgb, int k);

/* ---------- the HUD (n64_hud.c): drawn by the game's own HUD code
(port/n64/game/n64_hud_game.c passes its quads, text and blips on).
Positions are pixels of the 320x240 frame, texture coordinates texels of
the half-size HUD sprite. */

struct n64_hud_quad
{
	short sprite;
	short pad;
	float x[4], y[4];
	float s[4], t[4];
	/* ARGB; the sprites are stored straight (not premultiplied): an opaque
	colour blends over, a transparent one adds (Halo's HUD blends
	premultiplied, colour + framebuffer * (1 - alpha)) */
	unsigned long color;
	/* a meter (Halo's meter shader, rasterizer_xbox_dynavobgeom.c): the
	sprite's intensity is each texel's fill order f, its alpha the shape.
	Texels with f under the flash colour's alpha are full, coloured from
	minimum_color to maximum_color by f (plus the flash colour where f is at
	least the minimum colour's alpha), the rest background_color; all scaled
	by the tint's intensity, over the framebuffer times the tint's alpha
	(full) or the background's (empty) */
	int meter;
	unsigned long minimum_color, maximum_color, flash_color, background_color, tint_color;
};

/* a new map: its sprites are rom:/hud/<map>/<n>.sprite */
void n64_hud_set_map(const char *map_name);
/* a view's HUD: 1 when the game should draw it now (it is recorded and
shown until the view's next one), 0 when the last one is shown again (the
game's HUD code runs for each view every other frame) */
int n64_hud_begin(int view, int x0, int y0, int x1, int y1);
void n64_hud_end(void);
/* the views this frame (more views: each one's HUD code runs less often) */
void n64_hud_set_view_count(int count);
/* the HUD's sprites for a display 640 across (on): the full-width set
(tools/n64/hud.py) where the map has one and room is not 0 (the renderer's
word that the models keep their room: n64_render.c's hud_sprite_room), else
the half-size set */
void n64_hud_set_wide(int on, unsigned long room);
/* the units from one digit of Halo's numbers to the next, for Halo's own */
int n64_hud_digit_pitch(int width);
/* a panel's count or type glyph, by its place in its HUD tag: the pixels it
moves right with the half-size set, and the sprite in its image's place, or
-1 (n64_hud.c; n64_hud_game.c n64_hud_game_place) */
int n64_hud_place(int x, int y, int *sprite);
/* HUD STYLE ORIGINAL's text in Halo's own HUD font, made for the HUD's
display: the large (0) or small (1) face in memory before a view's HUD, or
none (-1); it, NULL where the text is the N64's; text in it, its line's top
at y, 0xAARRGGBB */
struct n64_font;
void n64_hud_set_text_face(int small);
const struct n64_font *n64_hud_text_face(void);
void n64_hud_face_text(int x, int y, unsigned long color, const char *text);
/* one of its buttons (n64_player_button's), on the text line whose top is at
y, its left at x; its width; without draw only that */
int n64_hud_text_button(int x, int y, int button, int gamecube, int small, int draw);
/* its zoomed views (port/n64/game/n64_hud_zoom_stub.c): the scope's module
in memory before a zoomed view's HUD, and given back */
void n64_hud_zoom_prepare(short local_player_index);
void n64_hud_zoom_release(void);
int n64_hud_zoom_give_back(void);
unsigned long n64_hud_zoom_bytes(void);
/* LIVE SCORE (port/n64/game/n64_live_score_stub.c): on or off; before a
view's HUD, its module in memory; the view's score drawn over its HUD, but
under the scores' table; all of it given back (n64_hud_give_back_spare: 1 if
it was in; for another of the HUD's spare parts, of need bytes; the map's
end), and the heap's bytes that frees */
extern int n64_live_score_on;
void n64_live_score_prepare(void);
void n64_live_score_draw(int view);
/* the scores' table is in this view's HUD: the score is drawn under it */
void n64_hud_table_drawn(void);
void n64_live_score_release(void);
int n64_live_score_give_back(void);
int n64_live_score_give_way(unsigned long need);
unsigned long n64_live_score_bytes(void);
/* (its room was no use to a display on a weapon) in again with the next view */
void n64_live_score_return(void);
/* the three, before each view's HUD, no recording open (n64_hud_game.c) */
void n64_hud_game_prepare(void);
/* the views' HUD recordings dropped (the display changed size) */
void n64_hud_forget_recordings(void);
/* the room lent for them that is not the models', and the check that ends a
recording before it can run out of memory (n64_hud.c) */
unsigned long n64_hud_recordings_room(void);
void n64_hud_recording_limit(void);
/* room on the heap for count blocks of size bytes at once, models dropped
from the cache for it; 0 if it can't be made (n64_render.c; not while
recording a block) */
int n64_render_make_room(unsigned long size, int count);
/* room on the heap for need bytes in one piece, for a HUD image: on the PC
Expansion cartridge with one or two players, item, obstacle and decoration
models pushed out for it (n64_render.c; not while recording a block). 1:
room; 0: none, nothing pushed out; -1: none, though models were pushed out */
int n64_render_push_out_for_hud(unsigned long image, int pieces, unsigned long piece);
/* room for size bytes in one block that still leaves margin bytes of the
heap free, models dropped from the cache for it if short; 1 if there is
(n64_render.c; HUD STYLE 64's module and textures) */
int n64_render_room_leaving(unsigned long size, unsigned long margin);
/* the RSP's RDP output moved off every block's buffer, before a block is
freed with rdpq_call_deferred (n64_render.c; not while recording a block) */
void n64_render_park_rdp_output(void);
/* the RSP held after a SYNC_FULL until the CPU has taken its interrupt, so
that no buffer switch restarts the RDP too soon (n64_render.c; after
rdpq_detach, rdpq_fence and every rspq_wait: n64_main.c wraps it) */
void n64_render_wait_sync_full(void);
/* TERRAIN DETAIL (SETTINGS): 0 full, 1 no overlays, 2 nearest mipmaps, 3
none (n64_render.c) */
void n64_render_set_terrain_detail(int mode);
/* OBSTACLE STAND-INS (SETTINGS): off, no map's stand-ins are read; from the
next map's load (n64_render.c) */
void n64_render_set_standins(int on);
/* the HUD's inset from each view's edges in pixels, for a television's
overscan (Settings: HUD INSET; port.json flag "debug_hud_inset=<pixels>") */
void n64_hud_set_inset(int pixels);
int n64_hud_inset(void);
/* the original-style HUD's elements' window across, over all the views, in
the 320x240 display's units, the views' HUD squeezed by squeeze (0.75 with
the anamorphic picture); the views' count, 0 without a view (n64_hud_game.c;
the pause menu's width) */
int n64_hud_elements_window(float squeeze, float *x0, float *x1);
void n64_hud_quad(const struct n64_hud_quad *quad);
/* a teammate's marker (n64_hud.c; n64_hud_game.c n64_hud_game_marker) */
void n64_hud_marker_quad(const struct n64_hud_quad *quad);
void n64_hud_text(int x, int y, unsigned long color, const char *text);
float n64_hud_text_width(const char *text);
int n64_hud_text_height(void);
int n64_hud_text_metrics(int *ascent, int *descent, int *top);
/* where a text's first glyph's ink starts, in pixels right of where it is
drawn from (squeezed with the HUD, as n64_hud_text_width; 0 without the HUD
font) */
float n64_hud_text_ink(const char *text);
float n64_hud_text_squeezed(int x, int y, unsigned long color, const char *text, float scale);
/* the controller's button named label (A, B or START) as the pause screens
draw it (n64_icons.c n64_icon_round: A a blue round button, B a green
one, START a red one with round ends, its name on it in white), in the
screen's pixels from x, around the capitals of HUD text whose baseline is at
y, up to 2 lines over and under them but inside the lines top to bottom;
alpha (0 to 1) fades it. Its width on the screen; with draw 0, only that (0 without the
HUD font: no button) */
float n64_hud_button(float x, int y, int top, int bottom, const char *label, float alpha, int draw);
void n64_hud_fill(float x0, float y0, float x1, float y1, unsigned long argb);
/* a rectangle shaded down from top's colour to bottom's (0xRRGGBB),
opaque and dithered */
void n64_hud_gradient(float x0, float y0, float x1, float y1, unsigned long top, unsigned long bottom);
/* the carnage report's header picture (kind 0: 320x240's, 1: 640x240's, 2:
480 lines'), Halo's, from x, y, scaled across by scale_x (its rows 1:1):
loaded when first drawn (n64_hud.c: where the heap has room), freed with
the map (release). 0: not drawn (no picture, no room) */
int n64_hud_report_header_draw(int kind, float x, float y, float scale_x);
/* the report's text in the pause screens' font while on (at 640x240 the
240-line font, loaded when first wanted where the heap has room, freed with
the header; else the HUD's; on 2, more than 12 players: a lower one at
320x240 too), the HUD's after it (off). Its own squeeze
across (3/4: the anamorphic picture's, built in; else 1) */
float n64_hud_report_font(int on);
void n64_hud_report_header_release(void);
int n64_hud_ensure_sprite(int number);
int n64_hud_ensure_sprite_at(int number, float s, float t);
int n64_hud_sprite_redrawn(int number);
/* (the PC maps' cartridges) the sprite those would load, found once a map
(n64_hud_map_generation), and such sprites asked for (a refused one asked
for again later than other critical sprites) */
int n64_hud_sprite_at(int number, int at, float s, float t);
void n64_hud_ensure_sprites_patient(const short *sprites, int count);
unsigned n64_hud_map_generation(void);
void n64_hud_mark_decoration_at(int number, float s, float t);
void n64_hud_mark_carried_at(int number, float s, float t);
void n64_hud_critical_pass(int on);
/* whether this map's HUD is packed (rom:/hud/<map>.subs): its HUD runs the critical pass */
int n64_hud_packed(void);
/* (the custom cartridge) the free bytes the critical HUD sprites wanted and
missing need, of those that need at most limit: the room the local
player's view models leave them; and a view model gave way for them */
unsigned long n64_hud_view_model_room(unsigned long limit);
int n64_hud_view_models_wait(void);
void n64_hud_view_models_gave_way(void);
/* a motion sensor blip: centre in pixels, position and size in pixels */
void n64_hud_blip(float x, float y, float width, float height, unsigned long color);
/* the view's rectangle (n64_hud_begin's), x0 y0 x1 y1 (HUD STYLE 64's module) */
void n64_hud_view_rect(int rect[4]);

/* ---------- HUD STYLE 64 (Settings; n64_hud64.c): the HUD redrawn as N64
pixel art from tables, the game's HUD code handing over its values
(port/n64/game/n64_hud64_game.c). 0 ORIGINAL (the game's own HUD), 1 64 */
void n64_hud_set_style(int style);
int n64_hud_style(void);
/* ZOOM SHADE (Settings; HUD STYLE 64's zoomed views: what is outside the
scope): the setting's values, as the settings keep them. AUTO: BLEND where
the RDP runs fast, else the slow choice (n64_hud64_stub.c), from the measure
made once, as the first game starts, from the latest second of frames
(n64_render.c). DITHER: an ordered stipple, written without reading the
picture; BLEND: darkened by the blender, which reads every pixel */
enum { N64_ZOOM_SHADE_AUTO, N64_ZOOM_SHADE_DITHER, N64_ZOOM_SHADE_BLEND };
void n64_hud_set_zoom_shade(int shade);
/* the look drawn: DITHER or BLEND (AUTO's choice made); AUTO's choice */
int n64_hud_zoom_shade(void);
int n64_hud_zoom_shade_auto(void);
#define N64_HUD64_MESSAGES 4
enum { N64_HUD64_ROUNDS, N64_HUD64_BATTERY, N64_HUD64_NO_AMMO };
/* (the motion tracker is Halo's own with either style: the player keeps
the tracker they know. The reticles are the style's own art, drawn as Halo
hands its items over: n64_hud64.c) */
struct n64_hud64_state
{
	unsigned char show_ammo, show_grenades, show_shield, show_sensor, show_score;
	unsigned char ammo_kind; /* N64_HUD64_* */
	/* unlimited: a weapon no player holds (a vehicle's), which Halo spends
	no rounds or battery of -- a lemniscate in the count's place, no round
	grid */
	unsigned char ammo_infinite;
	short total;             /* the number: rounds in reserve, or the battery's percent */
	short loaded, loaded_max; /* the magazine's rounds, of 60 (the grid's ticks) */
	/* a battery weapon's heat (0-1) and whether it shows one, red from the
	weapon HUD's flash cutoff (or overheated) */
	unsigned char show_heat, heat_hot;
	float heat;
	short frags, plasmas;
	signed char grenade_type; /* the selected type: 0 frag, 1 plasma (-1 none) */
	/* the grenade panel's fill and rim as Halo colours its own for the
	selected type's state: blue and rim, flashing at its flash cutoff,
	Halo's warning colour with none left (0: the design's) */
	unsigned long grenade_fill, grenade_edge;
	/* the slots lit white now in a double flash: 1 frag, 2 plasma (a type
	ran out, a switch to it or a throw with none: n64_hud64_game.c); 4 the
	whole panel too (a switch or a throw with both types out) */
	unsigned char grenade_flash;
	/* the seat's secondary function in the grenade panel's place: a seat
	whose weapon has "secondary trigger overrides grenades" (the grenade
	button fires its second trigger -- the Banshee's
	fuel rod, the Scorpion's machine gun); its icon (0 a charge: the trigger
	draws from a magazine; 1 a round: it does not), the part of its recharge
	gone (0-255, 255 ready) and the grenade button's letter in the player's
	controls */
	unsigned char show_secondary, secondary_icon, secondary_fill;
	char secondary_button;
	/* an unlimited weapon whose main trigger draws from a magazine (the
	Scorpion's cannon, the rocket Warthog's gun, the Multiplayer Ghost's)
	shows its recharge under its card, in Halo's blue, filling to ready: the
	part gone, 0-255, 255 when it can fire */
	unsigned char show_cooldown, cooldown_fill;
	/* shield 0-1, above 1 the overshield (Halo's overcharge levels, to 5);
	health 0-1 */
	float shield, health;
	/* a game with no shields (Halo's no-shields game option: the game
	setup's SHIELDS OFF): the health gauge drawn alone, in its place, as
	Halo's hud_unit.c draws the health meter and no shield meter then */
	unsigned char health_alone;
	/* the health's colour as Halo picks it (its unit HUD's cutoffs: the
	middle colour, the low one), 0xRRGGBB with the top byte set; 0: the
	design's */
	unsigned long health_colour;
	/* (Halo's own flashes, the factor its get_flash_color blends by,
	0-255, and the tag's flashing colour: HUD 64 blends its own colours
	toward that colour by the factor) the health panel's (1 player's tag
	only: the unit's shield-depleted flag) */
	unsigned char health_flash;
	unsigned long health_flash_colour;
	/* the shield panel's low-shield blink (under 25%: its background, the
	frame's outline and tray here) */
	unsigned char shield_flash;
	unsigned long shield_flash_colour;
	/* the damage ghost: the shield value Halo holds after a drop
	(last_shield_vitality), the factor its flash colour adds by (0: none),
	and that colour (the meter's) */
	float shield_held;
	unsigned char shield_ghost;
	unsigned long shield_ghost_colour;
	/* yours, the best other's (team games: the teams'), the game's score to
	win: kills, flags, laps, or seconds (score_time: King of the Hill,
	Oddball); score_open: no score ends the game (N64_SCORE_TO_WIN_NONE) */
	long score, other, limit;
	unsigned char other_leads, score_time, score_open;
	/* the pickup prompt: the weapon's name in capitals ("" none), SWAP FOR */
	char prompt[28];
	unsigned char prompt_swap;
	/* another prompt the game shows (to enter a vehicle...): as the
	messages' text, '\2' the action button */
	char state_text[72];
	/* the game's messages, oldest first: capitals, '\1' before and after a
	name (drawn in the numbers' colour), their fade (0-255) */
	short message_count;
	struct { char text[72]; unsigned char alpha; } messages[N64_HUD64_MESSAGES];
};
/* the display the HUD is drawn in (n64_render.c): with HUD RESOLUTION
HIGH DETAIL 640x240, not the 3D's, which the screen is until the HUD's phase */
void n64_render_hud_size(int *width, int *height);
/* before a view's HUD, not while it is recorded: 1 if the style is 64 and
the textures it draws with this many views are in memory (else the game
draws its own HUD) */
/* (n64_hud64_stub.c: the module, rom:/hud64.dso, loaded by the first of
these in a map with the style at 64; given back with the map) */
void n64_hud64_module_end(void);
int n64_hud64_prepare(int views);
/* the next draws kept in a rectangle (the module's own scissor) */
void n64_hud64_scissor(int x0, int y0, int x1, int y1);
/* a view's HUD, its rectangle in the HUD's pixels (after n64_hud_begin) */
void n64_hud64_draw(const struct n64_hud64_state *state, int x0, int y0, int x1, int y1, int views);
/* the style's move of Halo's motion tracker in a view (its rectangle in the
HUD's pixels, n64_hud_view_rect): whole pixels across and down */
void n64_hud64_tracker_shift(const int rect[4], int views, int *dx, int *dy);
/* (HUD STYLE 64's module) the start of Halo's struct unit_hud_state
(hud_unit.c, which checks that the two match): the view's unit HUD state
the style reads and sets as Halo's own drawing would -- the shield's value
held after a drop and its fade, the panels' flash start ticks */
struct n64_hud64_unit_state
{
	float last_shield_vitality, last_body_vitality, fade_time;
	long last_shield_hit_time, last_shield_flash_time, last_health_flash_time;
};
/* (n64_hud.c: its kept render state dropped, after HUD STYLE 64 drew) */
void n64_hud_state_lost(void);
/* (HUD STYLE 64's module, n64_hud64.c) its reticles: a view's begun, a
bitmap tag's kind by its name, an item the style draws at some frame, a
crosshair item drawn from the style's art (1) or not (0), a scope's mask */
void n64_hud64_reticle_view(void);
int n64_hud64_reticle_bitmap(const char *name);
int n64_hud64_reticle_taken(int bitmap, int sequence, int ox, int oy);
int n64_hud64_reticle(int bitmap, int sequence, int frame, int ox, int oy, float gx, float gy, int split, int red);
void n64_hud64_scope(int bitmap, int split);
/* the textures given back (n64_hud_release); their bytes in memory */
void n64_hud64_release(void);
unsigned long n64_hud64_resident_bytes(void);
/* the heap HUD STYLE 64 leaves free when it loads its module and its
textures; without that room, the game's own HUD on that map
(n64_hud64_stub.c) */
unsigned long n64_hud64_heap_margin(void);

/* a module of code and data in the ROM (n64_module.c; libdragon's DSO
format, n64dso -c 0) loaded and linked: its memory, given back with
n64_module_free (libc's free: in the game's units free is cseries.h's
debug_free); in *address the value of its export name. NULL without the
file, an import the program lacks, or the room for it that leaves margin
bytes of the heap free (n64_render_room_leaving) */
void *n64_module_load(const char *path, const char *name, unsigned long margin, void **address);
void *n64_module_load_into(const char *path, const char *name, unsigned long margin, void **address, void *home,
	unsigned long size, unsigned long *resident);
/* HUD STYLE 64's borrowed meter slots and the memory after its module in them (n64_hud.c, n64_hud64_stub.c) */
void *n64_hud_lend_slots(int keep, unsigned long *bytes);
void n64_hud_return_slots(void);
void *n64_hud64_arena_take(unsigned long size);
void n64_uncached_arena_begin(void);
void n64_uncached_arena_end(void);
int n64_hud64_arena_owns(const void *block);
void n64_hud64_arena_give_back(void *block);
void n64_module_free(void *module);
/* a module given a home of the caller's (n64_module_load_into) let go of
with its home, which is the caller's to reuse: nothing freed */
void n64_module_forget(void *module);
/* as n64_module_load, but only into room the heap has: nothing is dropped
or given back for it (the projectiles' module, which gives way to all) */
void *n64_module_load_spare(const char *path, const char *name, unsigned long margin, void **address);
/* the same, at the heap's end (n64_heap_end_take): given back with
n64_heap_end_give, not with n64_module_free */
void *n64_module_load_end(const char *path, const char *name, unsigned long margin, void **address);
/* bytes from the heap's end, at a multiple of 64 (NULL: not there); all that
were taken given back at once (n64_main.c). Only the weapons' details take
them */
unsigned long n64_heap_end_room(void);
void *n64_heap_end_take(unsigned long bytes);
void n64_heap_end_give(void);
unsigned long n64_heap_end_taken(void);
/* the room at the heap's end for sbrk_top's other users */
void n64_heap_end_part(void);

/* the pause menu (START in a game, port/n64/game/n64_game.c): the
scoreboard over the frame's views, every player and bot a row, sorted --
and its one button, MAIN MENU */
struct n64_score_row
{
	char name[16];
	char score[12];
	short kills, deaths;
	signed char team; /* 0 red, 1 blue; -1 without teams */
	unsigned char human;
	/* without teams, the Spartan's colour: Halo's colour + 1 (0 none), and
	its shade (n64_colour_shade's k) */
	unsigned char colour, shade;
};

#define N64_SCORE_ROWS 16

struct n64_pause_screen
{
	const char *title;
	const char *note; /* under the title: the teams' scores, Firefight's wave */
	const struct n64_score_row *rows;
	int row_count;
	int selected; /* 0 Controls, then Color (with 3 options), the last Main Menu */
	/* (3: the options are Controls, Color and Main Menu, selected 0 to 2;
	else 2: Controls and Main Menu) */
	int options;
	/* where the rows don't all fit, the first row shown, counted from the
	row of the first player on a controller (n64_hud_pause keeps it in range
	and writes it back; N64_PAUSE_ROW_START: as far down as shows that row) */
	int *row_scroll;
};

#define N64_PAUSE_ROW_START (-1000)

/* the scoreboard; the rows that did not fit (0: all shown) */
int n64_hud_pause(const struct n64_pause_screen *screen);
void n64_hud_pause_controls(const int *ports, int count, const int *selected_rows);
/* the COLOR page: each player's panel, its colour (a Halo colour) */
void n64_hud_pause_colours(const int *ports, int count, const signed char *colours);

/* ---------- online games (HALO_N64_ONLINE; port/n64/docs/online): the
cartridge plays its player's own unit in a local game of the Link's map --
moving, aiming, firing, its first-person weapon and HUD at once -- and Halo
64 Link plays the same control in the real game (n64_online_send_control
each tick), whose state of that unit (n64_online_self) corrects the local
one (port/n64/game/n64_online_game.c); everything else in the game is drawn
as the Link sends it (n64_online.c) */

/* the Link's state of a local player's own unit, as of its latest frame */
struct n64_online_weapon
{
	int definition; /* the weapon's tag index, -1: none in the slot */
	int loaded, total;
	float age;
};

struct n64_online_self
{
	unsigned long serial; /* one more each frame from the Link */
	/* the N64 tick whose control the Link last played (a local tick's
	predicted state is compared with this), 0xFFFFFFFF: none yet */
	unsigned long applied_tick;
	int alive, in_vehicle, action_target;
	float position[3], velocity[3];
	float yaw, pitch;
	int respawn_ticks, team;
	float health, shields;
	int frags, plasmas;
	int current_weapon; /* the slot, -1 none */
	struct n64_online_weapon weapons[4];
};

/* a tick's control of a local player's unit, to the Link */
struct n64_online_control
{
	unsigned long tick;
	int local_player;
	unsigned long flags;
	float yaw, pitch, throttle[2], trigger;
	int weapon, grenade, zoom;
};

/* an online game begins (its map loading; the player's controller port),
and ends */
void n64_online_begin(int port);
void n64_online_end(void);
int n64_online_active(void);
/* each frame: the cable read, the Link told a frame was drawn; 0 when the
game is over or was left (Start and Z together) */
int n64_online_update(void);
void n64_online_send_control(const struct n64_online_control *control);
/* the Link's state of a local player's unit (NULL: none yet) */
const struct n64_online_self *n64_online_self(int local_player_index);
/* the Link's camera for a local player (its vehicle's) put in view: 1, else 0 */
int n64_online_view(int local_player_index, struct n64_view *view);
/* the Link's objects, in the current view */
void n64_online_draw_objects(void);
/* a message the Link's game printed on a local player's HUD, the oldest not
yet taken (UTF-16, ended by a 0): 1, else 0 */
int n64_online_take_message(int *local_player_index, unsigned short *text, int size);

/* the game the Link joined: its players, about once a second (its lobby's
before it begins), the best first (n64_link.c, SCORES) */
struct n64_online_scores
{
	int valid, joined, teams, in_game;
	long red, blue;
	char game[24], map[32], game_type[24];
	int count, total; /* the rows kept, the players in all */
	struct n64_score_row rows[N64_SCORE_ROWS];
	unsigned long serial;
};

const struct n64_online_scores *n64_online_scores(void);

/* what happens in the Link's game, made again by the N64's
(n64_online_game.c): an effect begun, a sound (or the announcer's), a hit
the player takes; each taken once, the oldest first */
struct n64_online_effect
{
	int definition; /* the tag's absolute index */
	float point[3], forward[3];
	float scale_a, scale_b;
};

struct n64_online_sound
{
	int definition; /* the tag's absolute index; the announcer's: its sound */
	int announcer;
	float point[3];
	float scale;
};

struct n64_online_damage
{
	int local_player_index;
	int definition; /* the damage effect's tag's absolute index */
	float direction[3];
	float scale, total;
	int has_attacker;
	float attacker[3];
};

int n64_online_take_effect(struct n64_online_effect *effect);
int n64_online_take_sound(struct n64_online_sound *sound);
int n64_online_take_damage(struct n64_online_damage *damage);

/* the HUD's view of the Link's game, a local player's, as of its latest
frame: the autoaim level (the crosshair red at 1), the name the crosshair
shows ("" none) and whether an enemy's, the state message (UTF-16; empty
none), how goals are shown (the variant's goal_radar), the goals the player
sees, the motion sensor's blips, and the aim's magnetism (0-1) with its
target's motion across the view (yaw and pitch, radians a tick; a Link
before v0.6.2 sends none: 0) */
#define N64_ONLINE_GOALS 16
#define N64_ONLINE_BLIPS 16
/* the target's motion on the cable: s16 over +-this many radians a tick
(the Link's link_export.c has the same) */
#define N64_ONLINE_ANGULAR_RANGE 0.5f

struct n64_online_hud
{
	unsigned long serial;
	float autoaim;
	char target[16];
	int target_enemy;
	unsigned short state[64];
	int goal_radar;
	int goal_count;
	struct { float position[3]; short nav_point; } goals[N64_ONLINE_GOALS];
	int blip_count;
	struct { float position[3]; signed char type, size; } blips[N64_ONLINE_BLIPS];
	float magnetism;
	float target_velocity[2];
};

const struct n64_online_hud *n64_online_hud(int local_player_index);

#ifdef __cplusplus
}
#endif

#endif /* __HALO_N64_H */
