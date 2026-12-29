/*
N64_MENU_PAGES.C

The main menu's CONTROLS and CONTROL STYLE pages (n64_menu.c draws the
rest of the menu): a module, rom:/menupages.dso (n64_menu_pages.h), which
the menu loads while one of these pages shows and gives back when it
leaves them, so that a game keeps none of their code. It draws with the
menu's own drawing, imported from the program.
*/

#include <libdragon.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "n64.h"
#include "n64_menu_pages.h"

/* (the campaign cartridge's grenades: HOLD gives speed) */
#ifdef HALO_N64_CAMPAIGN
#define CAMPAIGN_CARTRIDGE 1
#else
#define CAMPAIGN_CARTRIDGE 0
#endif

/* what the pages read of the menu's state, set at each call */
static struct
{
	struct n64_font *small, *large;
	int control_pad, layout_pad;
	const int *control_row;
} menu;

/* what each scheme is, in a line (the CONTROLS page's help, CONTROL
STYLE's), the N64 controller's buttons drawn (a GameCube controller's
named) */
static const char *const scheme_help[N64_SCHEME_GAMECUBE + 1] = {
	N64_TEXT_STICK " LOOKS, " N64_TEXT_C_BUTTONS " MOVE",
	"STANDARD, BUT " N64_TEXT_R " JUMPS AND " N64_TEXT_A " THROWS GRENADES",
	N64_TEXT_STICK " WALKS AND TURNS, " N64_TEXT_C_LEFT_RIGHT " STRAFE",
	N64_TEXT_STICK " WALKS AND STRAFES, " N64_TEXT_C_BUTTONS " LOOK",
	N64_TEXT_R " AIMS; " N64_TEXT_C_UP_DOWN " ZOOM; " N64_TEXT_DPAD_LEFT " THROWS GRENADES",
	N64_TEXT_STICK " LOOKS, " N64_TEXT_DPAD " MOVES",
	"2 CONTROLLERS: THE LEFT " N64_TEXT_STICK " MOVES, THE RIGHT ONE LOOKS",
	"2 CONTROLLERS: THE RIGHT " N64_TEXT_STICK " MOVES, THE LEFT ONE LOOKS",
	"2 CONTROLLERS: LEFT " N64_TEXT_STICK " WALKS AND TURNS, RIGHT STRAFES AND LOOKS",
	"2 CONTROLLERS: RIGHT " N64_TEXT_STICK " WALKS AND TURNS, LEFT STRAFES AND LOOKS",
	"THE MAIN STICK MOVES, THE C-STICK LOOKS, AS ON THE XBOX",
};

/* a port's scheme in a line */
static const char *scheme_line(int port)
{
	return scheme_help[n64_controls_scheme(port)];
}

/* the CONTROLS page: a panel for each controller (two by two), its own rows
chosen and changed with its own buttons, which its foot line names; each
row says what it is. A controller that is a two-controller player's second
one says so instead (its player's panel chooses it, SECOND PAD). Z: CONTROL
STYLE, the scheme drawn; Z and B on the page's foot line, what the last
controller to move chose in the page's head. Values that name buttons show them (the N64 controller's; a
GameCube controller's named): FIRE its button, LOOK the input that
looks before NORMAL or INVERTED; a look speed that does nothing in the
scheme (n64_look_speed_acts) a dim "-", kept as it is */
static void draw_controls(void)
{
	static const char *const labels[CONTROL_COUNT] = {
		"SCHEME", "CROUCH", "LOOK", "FIRE", "STICK SPEED", "C SPEED", "RUMBLE",
	};
	const struct n64_controls *chosen_controls = &n64_controls[menu.control_pad & 3];
	int chosen_dual = N64_SCHEME_IS_DUAL(n64_controls_scheme(menu.control_pad));
	int chosen_gamecube = n64_input_gamecube(menu.control_pad & 3);
	const char *help;
	char text[48], help_text[80];
	signed char pairs[4];
	int owner[4];

	controls_owners(pairs, owner);
	page("CONTROLS", NULL);
	for (int p = 0; p < 4; p++)
	{
		const struct n64_controls *controls = &n64_controls[p];
		int x = SAFE_LEFT + (p & 1) * 292, y = 84 + (p >> 1) * 176, w = 284, h = 166, center = x + w / 2;
		int connected = joypad_is_connected(p), dual = N64_SCHEME_IS_DUAL(n64_controls_scheme(p));
		int gamecube = n64_input_gamecube(p);

		panel(x, y, x + w, y + h, connected ? 0xA0102040 : 0x60000000);
		frame_line(x, y, x + w, y + h, connected ? FRAME_COLOR : 0x806080A0);
		if (connected && owner[p] >= 0)
		{
			/* (a two-controller player's second controller) */
			snprintf(text, sizeof(text), "PLAYER %d", owner[p] + 1);
			text_centered(menu.large, center, y + 28, TEXT_COLOR, text);
			panel(x + 14, y + 38, x + w - 14, y + 38 + LINE, 0x608CC0FF);
			text_centered(menu.small, center, y + 80, TEXT_BRIGHT, "SECOND CONTROLLER");
			text_centered(menu.small, center, y + 102, TEXT_COLOR, p > owner[p] ? "RIGHT HAND" : "LEFT HAND");
			snprintf(help_text, sizeof(help_text), "SET ON PLAYER %d'S PANEL", owner[p] + 1);
			text_centered(menu.small, center, y + 136, TEXT_DIM, help_text);
			continue;
		}
		snprintf(text, sizeof(text), "PLAYER %d", p + 1);
		text_centered(menu.large, center, y + 28, connected ? TEXT_BRIGHT : TEXT_DIM, text);
		if (!connected)
		{
			text_centered(menu.small, center, y + 96, TEXT_DIM, "NO CONTROLLER");
			continue;
		}
		panel(x + 14, y + 38, x + w - 14, y + 38 + LINE, 0x808CC0FF);
		for (int row = 0; row < CONTROL_COUNT; row++)
		{
			/* (seven rows: 14 apart, the panel's foot line under them) */
			int row_y = y + 55 + row * 14, selected = menu.control_row[p] == row;
			const char *value = text, *label = labels[row];
			int label_width, fixed = 0, unused = 0;

			switch (row)
			{
			/* (a GameCube controller: its one scheme, fixed; D-PAD MOVE with
			the D-pad drawn) */
			case CONTROL_SCHEME:
				value = n64_icon_names(n64_scheme_name(n64_controls_scheme(p)), text, sizeof(text));
				fixed = gamecube;
				break;
			case CONTROL_CROUCH: value = controls->toggle_crouch ? "TOGGLE" : "HOLD"; break;
			case CONTROL_LOOK:
				value = n64_look_input_text(p);
				snprintf(text, sizeof(text), "%s%s%s", value, *value ? " " : "", controls->inverted ? "INVERTED" : "NORMAL");
				value = text;
				break;
			/* (fire on the grenade's button when swapped) */
			case CONTROL_FIRE:
				value = gamecube ? n64_fire_button_name(p) : n64_icon_names(n64_fire_button_name(p), text, sizeof(text));
				break;
			case CONTROL_STICK_SPEED:
				if (gamecube)
					label = "C-STICK SPEED";
				if (!n64_look_speed_acts(p, 0))
					value = "-", fixed = unused = 1;
				else
					snprintf(text, sizeof(text), "%d", 5 + controls->stick_speed);
				break;
			case CONTROL_C_SPEED:
				/* (two controllers: the C buttons do not look; the row
				chooses the second controller. A GameCube controller has no
				C buttons) */
				if (gamecube)
					value = "-", fixed = 1;
				else if (dual)
				{
					label = "SECOND PAD";
					n64_input_partner_text(p, pairs[p], text, sizeof(text));
				}
				else if (!n64_look_speed_acts(p, 1))
					value = "-", fixed = unused = 1;
				else
					snprintf(text, sizeof(text), "%d", 5 + controls->c_speed);
				break;
			default: value = controls->no_rumble ? "OFF" : "ON"; break;
			}
			label_width = n64_text_width(menu.small, label) + 12;
			if (selected)
			{
				char arrows[56];

				chosen(x + 6, row_y - 12, x + w - 6, row_y + 2);
				snprintf(arrows, sizeof(arrows), fixed ? "%s" : "<  %s  >", value);
				menu_text(menu.small, x + 14, row_y, TEXT_BRIGHT, label);
				line_fit(menu.small, x + w - 14, row_y, 1, unused ? TEXT_DIM : TEXT_BRIGHT, arrows, w - 28 - label_width,
					ROW_BUTTON(menu.small));
			}
			else
			{
				menu_text(menu.small, x + 14, row_y, TEXT_DIM, label);
				line_fit(menu.small, x + w - 14, row_y, 1, unused ? TEXT_DIM : TEXT_COLOR, value, w - 28 - label_width,
					ROW_BUTTON(menu.small));
			}
		}
		/* (the controller's own buttons) */
		line_fit(menu.small, center, y + h - 7, 2, TEXT_DIM, N64_TEXT_DPAD_UP_DOWN " ROW   " N64_TEXT_DPAD_LEFT_RIGHT
			" CHANGE", w - 16, HINT_BUTTON(menu.small));
	}
	/* what the last controller to move chose */
	switch (menu.control_row[menu.control_pad & 3])
	{
	case CONTROL_SCHEME:
		help = scheme_line(menu.control_pad);
		break;
	case CONTROL_CROUCH:
		help = chosen_dual ? (chosen_controls->toggle_crouch ? N64_TEXT_C_DOWN " OR " N64_TEXT_DPAD_DOWN
			" (EITHER PAD) CROUCHES OR STANDS" : "HOLD " N64_TEXT_C_DOWN " OR " N64_TEXT_DPAD_DOWN " (EITHER PAD) TO CROUCH") :
			chosen_gamecube ? (chosen_controls->toggle_crouch ? "D-PAD DOWN CROUCHES OR STANDS" :
			"HOLD D-PAD DOWN TO CROUCH") : chosen_controls->toggle_crouch ? N64_TEXT_DPAD_DOWN " CROUCHES OR STANDS" :
			"HOLD " N64_TEXT_DPAD_DOWN " TO CROUCH";
		break;
	case CONTROL_LOOK:
		/* (the input that looks: pushed up, or C up pressed) */
		if (chosen_gamecube)
			help = chosen_controls->inverted ? "PUSH UP TO LOOK DOWN" : "PUSH UP TO LOOK UP";
		else
		{
			const char *look = n64_look_input_text(menu.control_pad);

			snprintf(help_text, sizeof(help_text), (unsigned char)look[0] & N64_ICON_C ? "%s" N64_TEXT_C_UP " TO LOOK %s" :
				"PUSH %s UP TO LOOK %s", (unsigned char)look[0] & N64_ICON_C ? "PRESS " : look,
				chosen_controls->inverted ? "DOWN" : "UP");
			help = help_text;
		}
		break;
	case CONTROL_FIRE:
		snprintf(help_text, sizeof(help_text), "%s FIRES, %s THROWS GRENADES",
			n64_fire_button_name(menu.control_pad), n64_grenade_button_name(menu.control_pad));
		help = chosen_gamecube ? help_text : n64_icon_names(help_text, help_text, sizeof(help_text));
		break;
	case CONTROL_STICK_SPEED:
		/* (NORTH: the C buttons turn) */
		help = !n64_look_speed_acts(menu.control_pad, 0) ? N64_TEXT_STICK " DOES NOT TURN YOU IN THIS SCHEME" :
			chosen_dual ? "HOW FAST THE STICKS TURN YOU (1-10)" : chosen_gamecube ? "HOW FAST THE STICK TURNS YOU (1-10)" :
			"HOW FAST " N64_TEXT_STICK " TURNS YOU (1-10)";
		break;
	case CONTROL_C_SPEED:
		/* (the C buttons turn in NORTH; in GOLDENEYE and GOLDEN STYLE they
		look up and down; elsewhere they move or do the D-pad's) */
		help = chosen_gamecube ? "A GAMECUBE CONTROLLER HAS NO C BUTTONS" :
			chosen_dual ? "THE CONTROLLER IN YOUR OTHER HAND (AUTO: PORTS 1+3, 2+4)" :
			!n64_look_speed_acts(menu.control_pad, 1) ? N64_TEXT_C_BUTTONS " DO NOT TURN YOU IN THIS SCHEME" :
			n64_controls_scheme(menu.control_pad) == N64_SCHEME_NORTH ? "HOW FAST " N64_TEXT_C_BUTTONS " TURN YOU (1-10)" :
			"HOW FAST " N64_TEXT_C_UP_DOWN " LOOK UP AND DOWN (1-10)";
		break;
	default:
		/* (a GameCube controller's own motor: only with the 5 V a
		passthrough cable may not carry) */
		help = chosen_gamecube ? (chosen_controls->no_rumble ? "THE CONTROLLER STAYS STILL" :
			"IT SHAKES ONLY IF ITS CABLE CARRIES 5 V") :
			!n64_input_rumble_present(menu.control_pad & 3) ? "NO RUMBLE PAK IN THIS CONTROLLER" :
			chosen_controls->no_rumble ? "THE RUMBLE PAK STAYS STILL" : "THE RUMBLE PAK SHAKES WITH SHOTS, HITS AND BLASTS";
		break;
	}
	if (owner[menu.control_pad & 3] >= 0)
	{
		snprintf(help_text, sizeof(help_text), "PLAYER %d'S SECOND CONTROLLER", owner[menu.control_pad & 3] + 1);
		help = help_text;
	}
	snprintf(text, sizeof(text), "PLAYER %d:", (menu.control_pad & 3) + 1);
	/* (as the page's note, at the head's right: narrowed to the room the
	title leaves) */
	{
		int label = n64_text_width(menu.small, text) + 8;
		int room = SAFE_RIGHT - 8 - (SAFE_LEFT + 8 + n64_text_width(menu.large, "CONTROLS") + 24) - label;
		float full = line(menu.small, 0.f, 60, 0, help, 1.f, HINT_BUTTON(menu.small), 0);
		int x = SAFE_RIGHT - 8 - label - (int)fminf(full, room);

		menu_text(menu.small, x, 60, TEXT_BRIGHT, text);
		line_fit(menu.small, x + label, 60, 0, TEXT_COLOR, help, room, HINT_BUTTON(menu.small));
	}
	hints("Z  SEE LAYOUT   B  BACK");
}

/* ---------- the CONTROL STYLE page (Z on CONTROLS): a controller's scheme
drawn as GoldenEye's and Perfect Dark's control pages drew theirs -- the
N64 controller (two of them, one in each hand, for a two-controller scheme)
and what each of its buttons does; left and right step through the
schemes */

#define PAD_BODY 0xFF9A9CA6u
#define PAD_GONE 0xFF343846u
#define PAD_SHADOW 0xFF060C1Au
#define PAD_DARK 0xFF4E505Au

/* the flat colour the shapes after it are filled with (opaque: a shape's
triangles share edges) */
static void flat_color(unsigned long argb)
{
	rdpq_sync_pipe();
	rdpq_set_mode_standard();
	rdpq_mode_combiner(RDPQ_COMBINER_FLAT);
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_set_prim_color(RGBA32((argb >> 16) & 0xFF, (argb >> 8) & 0xFF, argb & 0xFF, argb >> 24));
}

/* a convex polygon (count x, y pairs about its own origin, in order),
scaled and placed at x, y */
static void fan(const float *points, int count, float x, float y, float scale)
{
	float first[2] = {squeezed_x(x + points[0] * scale), y + points[1] * scale};

	for (int i = 1; i + 1 < count; i++)
	{
		float b[2] = {squeezed_x(x + points[i * 2] * scale), y + points[i * 2 + 1] * scale};
		float c[2] = {squeezed_x(x + points[i * 2 + 2] * scale), y + points[i * 2 + 3] * scale};

		rdpq_triangle(&TRIFMT_FILL, first, b, c);
	}
}

/* a round button or a prong's end: twelve sides */
static void disc(float x, float y, float radius)
{
	static float unit[24];

	if (unit[0] == 0.f)
		for (int i = 0; i < 12; i++)
		{
			unit[i * 2] = cosf(i * (6.2831853f / 12.f));
			unit[i * 2 + 1] = sinf(i * (6.2831853f / 12.f));
		}
	fan(unit, 12, x, y, radius);
}

static void bar(float x, float y, float scale, float x0, float y0, float x1, float y1)
{
	float points[8] = {x0, y0, x1, y0, x1, y1, x0, y1};

	fan(points, 4, x, y, scale);
}

/* an N64 controller seen from above, its stick at x, y (scale 1: 200
across, 52 over the stick to 91 under it); a controller not there is a dark
shape */
static void draw_pad(float x, float y, float s, int present)
{
	static const float top[] = {-100, 4, -100, -14, -86, -40, -40, -48, 40, -48, 86, -40, 100, -14, 100, 4};
	static const float left[] = {-100, 0, -54, 0, -60, 58, -94, 58};
	static const float middle[] = {-22, 0, 22, 0, 17, 74, -17, 74};
	static const float right[] = {54, 0, 100, 0, 94, 58, 60, 58};

	for (int pass = 0; pass < 2; pass++)
	{
		/* (its shadow, down and to the right; then the shoulder buttons,
		behind it; then the controller) */
		float ox = pass ? x : x + 3.f * s, oy = pass ? y : y + 4.f * s;

		if (pass && present)
		{
			flat_color(PAD_DARK);
			bar(x, y, s, -90, -54, -52, -44);
			bar(x, y, s, 52, -54, 90, -44);
		}
		flat_color(!pass ? PAD_SHADOW : present ? PAD_BODY : PAD_GONE);
		fan(top, 8, ox, oy, s);
		fan(left, 4, ox, oy, s);
		fan(middle, 4, ox, oy, s);
		fan(right, 4, ox, oy, s);
		disc(ox - 77.f * s, oy + 58.f * s, 17.f * s);
		disc(ox, oy + 74.f * s, 17.f * s);
		disc(ox + 77.f * s, oy + 58.f * s, 17.f * s);
	}
	if (!present)
		return;
	flat_color(PAD_DARK);
	/* the D-pad, the trigger under the middle grip (Z), the stick's well */
	bar(x, y, s, -84, -22, -60, -14);
	bar(x, y, s, -76, -30, -68, -6);
	bar(x, y, s, -7, 34, 7, 54);
	disc(x, y - 12.f * s, 15.f * s);
	flat_color(0xFFC4C6D0u);
	disc(x, y - 12.f * s, 9.f * s);
	flat_color(0xFFD83C3Cu);
	disc(x, y - 36.f * s, 5.f * s);
	flat_color(0xFF2EA052u);
	disc(x + 36.f * s, y - 26.f * s, 7.f * s);
	flat_color(0xFF3262DCu);
	disc(x + 48.f * s, y - 12.f * s, 8.5f * s);
	flat_color(0xFFF0C820u);
	disc(x + 74.f * s, y - 36.f * s, 5.f * s);
	disc(x + 74.f * s, y - 16.f * s, 5.f * s);
	disc(x + 64.f * s, y - 26.f * s, 5.f * s);
	disc(x + 84.f * s, y - 26.f * s, 5.f * s);
}

/* a GameCube controller seen from above, as draw_pad draws the N64 one,
from a list of shapes (scale 1: about 240 across, 48 over its middle to 83
under it): each a kind -- 1 a convex polygon (its corner count, then x, y
each), 2 a disc (x, y, twice its radius), 3 a bar (x0, y0, x1, y1) -- and a
colour (gamecube_colors; 0 the body, drawn with its shadow, 1 the shoulder
buttons, behind it), ending in 0: the shoulders, the body (a middle, two
round lobes and short, thick grips angled down and out with round ends),
then Z, the main
stick's gate and top, the D-pad, START, the C-stick's gate and top, A, B,
and X and Y, each a bean around A (three segments of an arc, round ends) */
static const signed char gamecube_shapes[] = {
	3, 1, -86, -46, -46, -34, 3, 1, 46, -46, 86, -34, 1, 0, 8, -42, -38, 42, -38, 50, -28, 48, 24, 33, 36, -33, 36,
	-48, 24, -50, -28, 1, 0, 12, -24, -8, -29, 10, -42, 23, -60, 28, -78, 23, -91, 10, -96, -8, -91, -26, -78, -39,
	-60, -44, -42, -39, -29, -26, 1, 0, 4, -96, -6, -48, 16, -76, 66, -114, 54, 2, 0, -95, 62, 42, 1, 0, 12, 29, -26,
	42, -39, 60, -44, 78, -39, 91, -26, 96, -8, 91, 10, 78, 23, 60, 28, 42, 23, 29, 10, 24, -8, 1, 0, 4, 114, 54, 76,
	66, 48, 16, 96, -6, 2, 0, 95, 62, 42, 3, 5, 52, -43, 84, -36, 1, 3, 8, -41, -3, -51, 7, -65, 7, -75, -3, -75, -17,
	-65, -27, -51, -27, -41, -17, 2, 4, -58, -10, 20, 3, 2, -41, 17, -27, 23, 3, 2, -37, 13, -31, 27, 2, 4, 0, -8, 9,
	1, 3, 8, 43, 29, 37, 35, 27, 35, 21, 29, 21, 19, 27, 13, 37, 13, 43, 19, 2, 6, 32, 24, 15, 2, 7, 56, -8, 25, 2, 8,
	38, 6, 13, 1, 9, 4, 69, -15, 80, -21, 83, -10, 71, -9, 1, 9, 4, 71, -9, 83, -10, 82, 1, 70, -3, 1, 9, 4, 70, -3,
	82, 1, 76, 10, 67, 2, 2, 9, 75, -18, 12, 2, 9, 72, 6, 12, 1, 9, 4, 46, -20, 38, -28, 46, -33, 50, -22, 1, 9, 4, 50,
	-22, 46, -33, 55, -34, 55, -23, 1, 9, 4, 55, -23, 55, -34, 64, -33, 61, -23, 2, 9, 42, -24, 11, 2, 9, 62, -28, 11,
	0
};

static const unsigned long gamecube_colors[] = {PAD_BODY, 0xFFB4B6C0u, PAD_DARK, 0xFF343640u, 0xFFC4C6D0u,
	0xFF8A70D8u, 0xFFF0C820u, 0xFF2EA052u, 0xFFD83C3Cu, 0xFFE4E6EEu};

static void draw_gamecube_pad(float x, float y, float s)
{
	/* (the body's shadow; the shoulders, then the body; then the rest) */
	for (int pass = 0; pass < 3; pass++)
	{
		const signed char *at = gamecube_shapes;
		float ox = pass ? x : x + 3.f * s, oy = pass ? y : y + 4.f * s;
		int last = -1;

		while (*at)
		{
			int kind = at[0], color = at[1], corners = kind == 1 ? at[2] : 0;
			const signed char *v = at + (kind == 1 ? 3 : 2);
			int shown = !pass ? color == 0 : pass == 1 ? color <= 1 : color > 1;

			at = v + (kind == 1 ? 2 * corners : kind == 2 ? 3 : 4);
			if (!shown)
				continue;
			if (color != last)
				flat_color(!pass ? PAD_SHADOW : gamecube_colors[color]);
			last = color;
			if (kind == 1)
			{
				float points[24];

				for (int k = 0; k < 2 * corners && k < 24; k++)
					points[k] = v[k];
				fan(points, corners, ox, oy, s);
			}
			else if (kind == 2)
				disc(ox + v[0] * s, oy + v[1] * s, v[2] * 0.5f * s);
			else
				bar(ox, oy, s, v[0], v[1], v[2], v[3]);
		}
	}
}

struct layout_entry
{
	const char *button, *action;
};

/* a GameCube controller's button's name in its own colour: A green, B red,
C-stick yellow and Z purple (the N64 controller's are drawn: entry_button) */
static unsigned long button_color(const char *button)
{
	return button[0] == 'A' && !button[1] ? 0xFF6CD890u : button[0] == 'B' && !button[1] ? 0xFFFF7C7Cu :
		button[0] == 'C' ? 0xFFF4D24Cu : button[0] == 'Z' ? 0xFFB49CFFu : TEXT_BRIGHT;
}

/* what a controller's buttons do with its scheme (as xdk_input.c's
pad_to_gamepad has it): a two-controller scheme's buttons on both
controllers, its sticks and triggers apart (draw_layout) */
static int layout_entries(int port, struct layout_entry *entries)
{
	const struct n64_controls *controls = &n64_controls[port & 3];
	int scheme = n64_controls_scheme(port), count = 0;
	const char *crouch = controls->toggle_crouch ? "CROUCH (TOGGLE)" : "CROUCH";
	const char *grenades = CAMPAIGN_CARTRIDGE ? "GRENADES; HOLD: SPEED" : "GRENADES; HOLD: LIGHT";

#define ENTRY(b, a) (entries[count].button = (b), entries[count].action = (a), count++)
	/* (a GameCube controller's) */
	if (scheme == N64_SCHEME_GAMECUBE)
	{
		ENTRY("MAIN STICK", "WALK AND STRAFE");
		ENTRY("C-STICK", "LOOK AND TURN");
		ENTRY(controls->swap_fire ? "L" : "R", "FIRE");
		ENTRY(controls->swap_fire ? "R" : "L", "THROW A GRENADE");
		ENTRY("A", "JUMP");
		ENTRY("B", "RELOAD / ACTION");
		ENTRY("X", "MELEE");
		ENTRY("Y / D-UP", "SWITCH WEAPON");
		ENTRY("Z / D-LEFT", "ZOOM");
		ENTRY("D-DOWN", crouch);
		ENTRY("D-RIGHT", grenades);
		ENTRY("START", "PAUSE");
		return count;
	}
	if (N64_SCHEME_IS_DUAL(scheme))
	{
		ENTRY("A", "JUMP");
		ENTRY("B", "RELOAD / ACTION");
		ENTRY("R", "THROW A GRENADE");
		ENTRY("L / C LEFT", "MELEE");
		ENTRY("START", "PAUSE");
		ENTRY("C UP / D-UP", "SWITCH WEAPON");
		ENTRY("C DOWN / D-DOWN", crouch);
		ENTRY("C RIGHT / D-LEFT", "ZOOM");
		ENTRY("D-RIGHT", grenades);
		return count;
	}
	switch (scheme)
	{
	case N64_SCHEME_GOLDENEYE:
		ENTRY("STICK", "WALK AND TURN");
		ENTRY("C UP / DOWN", "LOOK UP AND DOWN");
		ENTRY("C LEFT / RIGHT", "STRAFE");
		break;
	case N64_SCHEME_GOLDEN_STYLE:
		ENTRY("STICK", "WALK AND TURN");
		ENTRY("R (HOLD)", "AIM FREELY");
		ENTRY("C UP / DOWN", "LOOK; AIMING: ZOOM");
		ENTRY("C LEFT / RIGHT", "STRAFE");
		break;
	case N64_SCHEME_NORTH:
		ENTRY("STICK", "WALK AND STRAFE");
		ENTRY("C BUTTONS", "LOOK AND TURN");
		break;
	case N64_SCHEME_DPAD:
		ENTRY("STICK", "LOOK AND TURN");
		ENTRY("D-PAD", "WALK AND STRAFE");
		break;
	default:
		ENTRY("STICK", "LOOK AND TURN");
		ENTRY("C UP / DOWN", "WALK");
		ENTRY("C LEFT / RIGHT", "STRAFE");
		break;
	}
	ENTRY(n64_fire_button_name(port), "FIRE");
	ENTRY(n64_grenade_button_name(port), "THROW A GRENADE");
	ENTRY(scheme == N64_SCHEME_BUMPER_JUMPER ? "R" : "A", "JUMP");
	ENTRY("B", "RELOAD / ACTION");
	ENTRY("L", "MELEE");
	if (scheme == N64_SCHEME_DPAD)
	{
		ENTRY("C UP", "SWITCH WEAPON");
		ENTRY("C DOWN", crouch);
		ENTRY("C LEFT", "ZOOM");
		ENTRY("C RIGHT", grenades);
	}
	else
	{
		ENTRY("D-UP", "SWITCH WEAPON");
		ENTRY("D-DOWN", crouch);
		if (scheme != N64_SCHEME_GOLDEN_STYLE)
			ENTRY("D-LEFT", "ZOOM");
		ENTRY("D-RIGHT", grenades);
	}
	ENTRY("START", "PAUSE");
#undef ENTRY
	return count;
}

/* where the entries go in two columns, rows to a column, inside the box
(SAFE_LEFT to SAFE_RIGHT, 16 in from each side and 16 between the columns):
each column's names as wide as its widest (at most 124), the first column
as wide as its names and widest action (leaving the second 128 or more),
the second in the rest; an action wider than its room condensed. The
names as the N64 controller's buttons (entry_button; a GameCube
controller's named) */
static const char *entry_button(const char *button, int gamecube, char *out, int size)
{
	return gamecube ? button : n64_icon_names(button, out, size);
}

#define ENTRIES_ROOM (SAFE_RIGHT - SAFE_LEFT - 48)

struct entries_columns
{
	int x[2], name[2], action[2];
};

static void entries_place(const struct layout_entry *entries, int count, int rows, int gamecube,
	struct entries_columns *at)
{
	int actions[2] = {0, 0}, first;

	at->name[0] = at->name[1] = 0;
	for (int k = 0; k < count && k < 2 * rows; k++)
	{
		char text[24];
		int c = k / rows, width = (int)ceilf(line(menu.small, 0.f, 0, 0, entry_button(entries[k].button, gamecube, text,
			sizeof(text)), 1.f, HINT_BUTTON(menu.small), 0));

		width = width < 124 ? width : 124;
		at->name[c] = width > at->name[c] ? width : at->name[c];
		width = n64_text_width(menu.small, entries[k].action);
		actions[c] = width > actions[c] ? width : actions[c];
	}
	first = at->name[0] + 10 + actions[0];
	if (first > ENTRIES_ROOM - 128)
		first = ENTRIES_ROOM - 128;
	at->x[0] = SAFE_LEFT + 16;
	at->x[1] = at->x[0] + first + 16;
	for (int c = 0; c < 2; c++)
	{
		at->action[c] = (c ? ENTRIES_ROOM - first : first) - at->name[c] - 10;
		if (at->action[c] < 0)
			at->action[c] = 0;
	}
}

/* the entries in two columns, rows apart from top (a GameCube controller's
buttons in its own colours) */
static void draw_entries(const struct layout_entry *entries, int count, int top, int rows, int spacing, int gamecube)
{
	struct entries_columns at;

	entries_place(entries, count, rows, gamecube, &at);
	for (int i = 0; i < count; i++)
	{
		int c = (i / rows) & 1, y = top + (i % rows) * spacing;
		char text[24];

		line_fit(menu.small, at.x[c], y, 0, gamecube ? button_color(entries[i].button) : TEXT_BRIGHT,
			entry_button(entries[i].button, gamecube, text, sizeof(text)), at.name[c], HINT_BUTTON(menu.small));
		text_fit(menu.small, at.x[c] + at.name[c] + 10, y, TEXT_COLOR, entries[i].action, at.action[c]);
	}
}

/* a button (drawn) and what it does, centred on center */
static void pair_centered(int center, int y, const char *button, const char *action)
{
	char text[24];
	int key = (int)ceilf(line(menu.small, 0.f, y, 0, n64_icon_names(button, text, sizeof(text)), 1.f,
		HINT_BUTTON(menu.small), 0));
	int width = key + 10 + n64_text_width(menu.small, action);
	int x = center - (width < 270 ? width : 270) / 2;

	line(menu.small, x, y, TEXT_BRIGHT, text, 1.f, HINT_BUTTON(menu.small), 1);
	text_fit(menu.small, x + key + 10, y, TEXT_COLOR, action, 270 - key - 10);
}

static void draw_layout(void)
{
	int port = menu.layout_pad & 3;
	const struct n64_controls *controls = &n64_controls[port];
	struct layout_entry entries[16];
	int count = layout_entries(port, entries), scheme = n64_controls_scheme(port), gamecube = scheme == N64_SCHEME_GAMECUBE;
	signed char pairs[4];
	int owner[4];
	char text[48];

	controls_owners(pairs, owner);
	snprintf(text, sizeof(text), "PLAYER %d", port + 1);
	page("CONTROL STYLE", text);
	/* (a GameCube controller: its set's one scheme, no stepping) */
	snprintf(text, sizeof(text), gamecube ? "%s" : "<  %s  >", n64_scheme_name(scheme));
	text_centered(menu.large, SCREEN_W / 2, 100, pulsing(), text);
	line_fit(menu.small, SCREEN_W / 2, 121, 2, TEXT_COLOR, scheme_line(port), SAFE_RIGHT - SAFE_LEFT, HINT_BUTTON(menu.small));
	if (gamecube)
	{
		draw_gamecube_pad(SCREEN_W / 2, 192, 0.95f);
		box(SAFE_LEFT, 286, SAFE_RIGHT, 428);
		draw_entries(entries, count, 307, 7, 18, 1);
		hints("B  BACK");
		return;
	}
	if (!N64_SCHEME_IS_DUAL(scheme))
	{
		draw_pad(SCREEN_W / 2, 186, 0.95f, 1);
		box(SAFE_LEFT, 286, SAFE_RIGHT, 428);
		draw_entries(entries, count, 307, 7, 18, 0);
	}
	else
	{
		/* (the second controller: the one found, else the one wanted --
		chosen, or Perfect Dark's pair -- to say where to plug it in) */
		int partner = pairs[port];
		int wanted = partner >= 0 ? partner : controls->partner ? (controls->partner - 1) & 3 : port ^ 2;
		int own_left = wanted > port;
		int left_aims = N64_SCHEME_DUAL_LEFT_AIMS(scheme), turns = N64_SCHEME_DUAL_TURNS(scheme);

		for (int hand = 0; hand < 2; hand++)
		{
			int own = (hand == 0) == own_left, pad_port = own ? port : wanted;
			int present = own || partner >= 0, aims = hand ? !left_aims : left_aims, center = hand ? 464 : 176;
			const char *stick = aims ? (turns ? "STRAFE AND LOOK" : "LOOK AND TURN") :
				(turns ? "WALK AND TURN" : "WALK AND STRAFE");

			if (present)
			{
				snprintf(text, sizeof(text), "%s HAND  -  PORT %d", hand ? "RIGHT" : "LEFT", pad_port + 1);
				text_centered(menu.small, center, 143, TEXT_BRIGHT, text);
			}
			else
			{
				snprintf(text, sizeof(text), "%s HAND  -  NO CONTROLLER", hand ? "RIGHT" : "LEFT");
				text_centered(menu.small, center, 143, TEXT_WARNING, text);
			}
			draw_pad(center, 194, 0.75f, present);
			if (present)
			{
				pair_centered(center, 282, "STICK", stick);
				pair_centered(center, 300, "Z", aims != !!controls->swap_fire ? "FIRE" : "THROW A GRENADE");
			}
			else
			{
				snprintf(text, sizeof(text), joypad_is_connected(pad_port) ? "PORT %d IS ANOTHER PLAYER'S" :
					"PLUG A CONTROLLER INTO PORT %d", pad_port + 1);
				text_centered_fit(menu.small, center, 282, TEXT_WARNING, text, 270);
				text_centered_fit(menu.small, center, 300, TEXT_DIM, "UNTIL THEN: THE STANDARD SCHEME", 270);
			}
		}
		box(SAFE_LEFT, 310, SAFE_RIGHT, 428);
		text_centered(menu.small, SCREEN_W / 2, 328, TEXT_DIM, "EITHER CONTROLLER");
		draw_entries(entries, count, 347, 5, 18, 0);
	}
	hints("LEFT/RIGHT  CHANGE   B  BACK");
}

static void pages_controls(struct n64_font *small, struct n64_font *large, int control_pad, const int *control_row)
{
	menu.small = small;
	menu.large = large;
	menu.control_pad = control_pad;
	menu.control_row = control_row;
	draw_controls();
}

static void pages_layout(struct n64_font *small, struct n64_font *large, int layout_pad)
{
	menu.small = small;
	menu.large = large;
	menu.layout_pad = layout_pad;
	draw_layout();
}

const struct n64_menu_pages_entries n64_menu_pages_entries = {pages_controls, pages_layout};
