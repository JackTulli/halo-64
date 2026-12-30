/*
N64_INPUT.C

The four controller ports (libdragon's joypad module) for the XDK-facing
gamepad layer (xdk_input.c), and their Rumble Paks.

Halo drives two motors at any speed (its rumble: player_rumble.c, sent
through XInputSetState once a frame); the Rumble Pak's one motor is on or
off. A strength is made of the two speeds (the heavy motor's whole, the
light one's three quarters) and the motor switched on for that share of
the frames, spread evenly: each frame the strength is added up, and the
motor is on in a frame where the sum passes a whole frame's worth -- on
throughout at full strength, a buzz every few frames for a weak one, off
below a floor. Libdragon finds the Rumble Pak itself
(joypad_get_rumble_supported); a player can turn it off on the CONTROLS
page (n64_controls.no_rumble).
*/

#include <libdragon.h>
#include <stdio.h>
#include <string.h>

#include "n64.h"
#include "n64_presses.h"

struct n64_controls n64_controls[4];

/* ---------- the reads

libdragon reads the controllers at every vertical blank (joypad.c), the
answer comes in an interrupt soon after. Its joybus_exec_async is wrapped (the
linker's --wrap, port.json), so that each answer is looked at as it comes
(n64_presses.h: what a frame gets of them): only the buttons, a few
microseconds. libdragon's own parsing of an answer (joypad_poll) runs once a
frame, as before: at every blank it costs ten times as much */

static struct n64_presses presses[4];
static struct n64_looks looks;
/* the newest read as the frame has it: taken by n64_input_poll, so that
nothing moves under who reads it */
static struct
{
	joypad_inputs_t inputs;
	joypad_style_t style;
	unsigned short held;
} newest[4];
/* the triggers' travel given with a frame's buttons (left, right) */
static unsigned char travel_given[4][2];
/* libdragon's own end of a read, which copies the answer for joypad_poll */
static joybus_callback_t read_done;

/* a GameCube controller's trigger counts as pulled from here on: the travel
from which xdk_input.c passes it to the game as a press (gamecube_trigger) */
#define TRIGGER_PULLED 48

/* (a trigger's click: all the way in, whatever its travel says) */
static unsigned char trigger_travel(int analog, int click)
{
	return (unsigned char)(click ? 255 : analog);
}

/* the answer looked at through libdragon: with a GameCube controller, whose
triggers go by the origin that libdragon keeps */
static void look_parsed(void)
{
	int silent = 0;

	joypad_poll();
	for (int port = 0; port < 4; port++)
		silent |= !joypad_is_connected(port) << port;
	silent = n64_presses_silent(&looks, silent);
	for (int port = 0; port < 4; port++)
	{
		joypad_inputs_t inputs = joypad_get_inputs(port);
		unsigned long held = inputs.btn.raw;
		unsigned char left = 0, right = 0;

		if (silent >> port & 1)
			continue;
		if (joypad_get_style(port) == JOYPAD_STYLE_GCN)
		{
			left = trigger_travel(inputs.analog_l, inputs.btn.l);
			right = trigger_travel(inputs.analog_r, inputs.btn.r);
			held |= (left >= TRIGGER_PULLED ? N64_PULL_L : 0) | (right >= TRIGGER_PULLED ? N64_PULL_R : 0);
		}
		n64_presses_read(&presses[port], held, left, right);
	}
}

/* an answer has come (in the interrupt): libdragon's own part of it, then ours */
static void read_look(uint64_t *answer, void *context)
{
	read_done(answer, context);
	if (!n64_presses_look(presses, &looks, (const unsigned char *)answer))
		look_parsed();
}

void __real_joybus_exec_async(const void *input, joybus_callback_t callback, void *context);
void __wrap_joybus_exec_async(const void *input, joybus_callback_t callback, void *context) __attribute__((used));

/* (the controllers' reads are joypad.c's alone; the others -- which
controller a port has, a pak, the EEPROM -- go on as they are) */
void __wrap_joybus_exec_async(const void *input, joybus_callback_t callback, void *context)
{
	if (callback && n64_presses_is_read(input, callback == read_done))
	{
		read_done = callback;
		callback = read_look;
	}
	__real_joybus_exec_async(input, callback, context);
}

void n64_input_poll(void)
{
	disable_interrupts();
	joypad_poll();
	for (int port = 0; port < 4; port++)
	{
		newest[port].held = (unsigned short)presses[port].held;
		/* (silent in one read: there still, as it was) */
		if (looks.kept >> port & 1)
			continue;
		newest[port].inputs = joypad_get_inputs(port);
		newest[port].style = joypad_get_style(port);
	}
	enable_interrupts();
}

void n64_input_frame(void)
{
	disable_interrupts();
	n64_input_poll();
	for (int port = 0; port < 4; port++)
	{
		const joypad_inputs_t *inputs = &newest[port].inputs;

		travel_given[port][0] = trigger_travel(inputs->analog_l, inputs->btn.l);
		travel_given[port][1] = trigger_travel(inputs->analog_r, inputs->btn.r);
		n64_presses_frame(&presses[port], travel_given[port]);
	}
	enable_interrupts();
}

/* libdragon's buttons as N64_BUTTON_* */
static unsigned short button_bits(unsigned long raw)
{
	joypad_buttons_t in = {.raw = (uint16_t)raw};
	unsigned short buttons = 0;

	if (in.a) buttons |= N64_BUTTON_A;
	if (in.b) buttons |= N64_BUTTON_B;
	if (in.z) buttons |= N64_BUTTON_Z;
	if (in.start) buttons |= N64_BUTTON_START;
	if (in.d_up) buttons |= N64_BUTTON_D_UP;
	if (in.d_down) buttons |= N64_BUTTON_D_DOWN;
	if (in.d_left) buttons |= N64_BUTTON_D_LEFT;
	if (in.d_right) buttons |= N64_BUTTON_D_RIGHT;
	if (in.l) buttons |= N64_BUTTON_L;
	if (in.r) buttons |= N64_BUTTON_R;
	if (in.c_up) buttons |= N64_BUTTON_C_UP;
	if (in.c_down) buttons |= N64_BUTTON_C_DOWN;
	if (in.c_left) buttons |= N64_BUTTON_C_LEFT;
	if (in.c_right) buttons |= N64_BUTTON_C_RIGHT;
	if (in.x) buttons |= N64_BUTTON_X;
	if (in.y) buttons |= N64_BUTTON_Y;
	return buttons;
}

unsigned short n64_input_take_raw(int port)
{
	unsigned short pressed;

	disable_interrupts();
	pressed = (unsigned short)presses[port & 3].menus;
	presses[port & 3].menus = 0;
	enable_interrupts();
	return pressed;
}

unsigned short n64_input_take_pressed(int port)
{
	return button_bits(n64_input_take_raw(port));
}

void n64_input_clear_pressed(void)
{
	disable_interrupts();
	for (int port = 0; port < 4; port++)
		n64_presses_forget(&presses[port]);
	enable_interrupts();
}

/* ---------- the schemes, and the two-controller players' second controllers */

const char *n64_scheme_name(int scheme)
{
	static const char *const names[N64_SCHEME_GAMECUBE + 1] = {"STANDARD", "BUMPER JUMPER", "GOLDENEYE", "NORTH",
		"GOLDEN STYLE", "D-PAD MOVE", "DUAL MODERN", "DUAL MODERN LEFT", "DUAL CLASSIC", "DUAL CLASSIC LEFT",
		"GAMECUBE"};

	return names[scheme >= 0 && scheme <= N64_SCHEME_GAMECUBE ? scheme : 0];
}

const char *n64_fire_button_name(int port)
{
	const struct n64_controls *controls = &n64_controls[port & 3];
	int scheme = n64_controls_scheme(port);

	/* (two controllers: the aiming hand's Z, or the other's when swapped) */
	if (N64_SCHEME_IS_DUAL(scheme))
		return !N64_SCHEME_DUAL_LEFT_AIMS(scheme) != !controls->swap_fire ? "LEFT Z" : "RIGHT Z";
	/* (a GameCube controller: its triggers, R firing) */
	if (scheme == N64_SCHEME_GAMECUBE)
		return !controls->swap_fire ? "R" : "L";
	return !controls->swap_fire ? "Z" : scheme == N64_SCHEME_BUMPER_JUMPER ? "A" :
		scheme == N64_SCHEME_GOLDEN_STYLE ? "D-LEFT" : "R";
}

const char *n64_grenade_button_name(int port)
{
	const struct n64_controls *controls = &n64_controls[port & 3];
	int scheme = n64_controls_scheme(port);

	if (N64_SCHEME_IS_DUAL(scheme))
		return !N64_SCHEME_DUAL_LEFT_AIMS(scheme) != !controls->swap_fire ? "RIGHT Z" : "LEFT Z";
	if (scheme == N64_SCHEME_GAMECUBE)
		return controls->swap_fire ? "R" : "L";
	return controls->swap_fire ? "Z" : scheme == N64_SCHEME_BUMPER_JUMPER ? "A" :
		scheme == N64_SCHEME_GOLDEN_STYLE ? "D-LEFT" : "R";
}

/* the scheme that a port plays now: the standard one where its two-controller
scheme has no second controller (pad_to_gamepad) */
static int scheme_in_use(int port)
{
	int scheme = n64_controls_scheme(port);

	return N64_SCHEME_IS_DUAL(scheme) && n64_input_partners[port & 3] < 0 ? N64_SCHEME_STANDARD : scheme;
}

/* (pad_to_gamepad the other way round: xdk_input.c) */
__attribute__((cold)) int n64_player_button(int port, int number)
{
	/* A B X Y, black, white, LT, RT and the sticks' clicks: STANDARD,
	BUMPER JUMPER, GOLDEN STYLE (R aims, C up zooms while it is held, D-left
	throws), D-PAD MOVE, two controllers, GAMECUBE */
	static const char buttons[6][11] = {"ALBurrRZdl", "RLBurrAZdl", "ALBurrlZd^", "ALB^>>RZv<", "A<B^rrRZv>", "AXBYrrLRdZ"};
	static const unsigned char rows[N64_SCHEME_GAMECUBE + 1] = {0, 1, 0, 0, 2, 3, 4, 4, 4, 4, 5};
	int scheme = scheme_in_use(port);

	/* (the D-pad's own: Halo's words) */
	if ((unsigned)number > 15 || (number & 12) == 8)
		return 0;
	if (number > 11)
		return number < 14 ? 'S' : buttons[rows[scheme]][number - 6];
	/* (fire and grenades swapped; two controllers: a Z fires still, and R
	throws the grenade beside the other Z) */
	if (n64_controls[port & 3].swap_fire && !N64_SCHEME_IS_DUAL(scheme) && number > 5)
		number ^= 1;
	return buttons[rows[scheme]][number];
}

#ifdef HALO_N64_CAMPAIGN
__attribute__((cold)) const char *n64_player_stick_name(int port, int look)
{
	int scheme = scheme_in_use(port);

	if (N64_SCHEME_IS_DUAL(scheme))
		return N64_SCHEME_DUAL_LEFT_AIMS(scheme) != !look ? "the left stick" : "the right stick";
	if (scheme == N64_SCHEME_GAMECUBE)
		return look ? "the C Stick" : "the Control Stick";
	if (scheme == N64_SCHEME_GOLDENEYE || scheme == N64_SCHEME_GOLDEN_STYLE || (scheme == N64_SCHEME_NORTH) != !!look)
		return "the Control Stick";
	return scheme == N64_SCHEME_DPAD ? "the D-pad" : "the C buttons";
}
#endif

void n64_input_pairs(int players, signed char partner[4])
{
	/* (the CONTROLS page: each port a player in turn unless taken already) */
	int every = players < 0, taken = every ? 0 : players & 0xF;

	for (int port = 0; port < 4; port++)
		partner[port] = -1;
	for (int port = 0; port < 4; port++)
	{
		const struct n64_controls *controls = &n64_controls[port];
		int order[3], count = 0;

		if (every)
		{
			if ((taken & (1 << port)) || !newest[port].style)
				continue;
			taken |= 1 << port;
		}
		else if (!(players & (1 << port)))
			continue;
		/* (a GameCube controller plays its own scheme, never a
		two-controller one) */
		if (!N64_SCHEME_IS_DUAL(n64_controls_scheme(port)))
			continue;
		if (controls->partner)
			order[count++] = (controls->partner - 1) & 3;
		else
		{
			/* (Perfect Dark's pairs, then the other ports in order) */
			order[count++] = port ^ 2;
			for (int other = 0; other < 4; other++)
				if (other != port && other != (port ^ 2))
					order[count++] = other;
		}
		for (int i = 0; i < count; i++)
		{
			int other = order[i];

			/* (a GameCube controller is never a second controller) */
			if (other == port || (taken & (1 << other)) || !newest[other].style || n64_input_gamecube(other))
				continue;
			partner[port] = (signed char)other;
			taken |= 1 << other;
			break;
		}
	}
}

void n64_input_partner_text(int port, int resolved, char *text, int size)
{
	int chosen = n64_controls[port & 3].partner;

	if (!chosen)
		snprintf(text, size, resolved >= 0 ? "AUTO: PORT %d" : "AUTO: NONE FREE", resolved + 1);
	else if (resolved == ((chosen - 1) & 3))
		snprintf(text, size, "PORT %d", chosen);
	else if (n64_input_gamecube((chosen - 1) & 3))
		snprintf(text, size, "PORT %d (GAMECUBE)", chosen);
	else
		snprintf(text, size, joypad_is_connected((chosen - 1) & 3) ? "PORT %d (IN USE)" : "PORT %d (NO PAD)", chosen);
}

void n64_input_partner_step(int port, int step)
{
	/* the choices: automatic, then the other three ports in order */
	unsigned char choices[4];
	int count = 0, at = 0;
	struct n64_controls *controls = &n64_controls[port & 3];

	choices[count++] = 0;
	for (int other = 0; other < 4; other++)
		if (other != (port & 3))
			choices[count++] = (unsigned char)(other + 1);
	for (int i = 0; i < count; i++)
		if (choices[i] == controls->partner)
			at = i;
	controls->partner = choices[(at + count + (step < 0 ? -1 : 1)) % count];
}

int n64_input_gamecube(int port)
{
	return port >= 0 && port < 4 && newest[port].style == JOYPAD_STYLE_GCN;
}

int n64_controls_scheme(int port)
{
	return n64_input_gamecube(port) ? N64_SCHEME_GAMECUBE : n64_controls[port & 3].scheme;
}

void n64_input_get(int port, struct n64_pad *pad)
{
	const joypad_inputs_t *inputs = &newest[port & 3].inputs;

	memset(pad, 0, sizeof(*pad));
	if (!newest[port & 3].style)
		return;
	pad->connected = 1;
	pad->stick_x = inputs->stick_x;
	pad->stick_y = inputs->stick_y;
	pad->buttons = button_bits(presses[port & 3].given);
	pad->held = button_bits(newest[port & 3].held);
	/* (a GameCube controller's own inputs; libdragon gives an N64
	controller's made up from its C buttons and L and R, left at 0 here,
	and its X and Y are never down) */
	if (n64_input_gamecube(port))
	{
		pad->style = N64_PAD_GAMECUBE;
		pad->cstick_x = inputs->cstick_x;
		pad->cstick_y = inputs->cstick_y;
		pad->travel_l = travel_given[port & 3][0];
		pad->travel_r = travel_given[port & 3][1];
	}
}

/* ---------- the Rumble Paks */

/* a strength below this: off (a motor barely turning is felt as nothing) */
#define RUMBLE_FLOOR 0.08f

static struct
{
	float sum;   /* the strength added up, frame by frame */
	int on;      /* as last set */
	int pulse;   /* frames of the menu's buzz still to come */
} rumble[4];

static void rumble_switch(int port, int on)
{
	if (on == rumble[port].on)
		return;
	rumble[port].on = on;
	if (joypad_is_connected(port) && joypad_get_rumble_supported(port))
		joypad_set_rumble_active(port, on != 0);
}

void n64_input_rumble(int port, float left, float right)
{
	float strength;

	if (port < 0 || port >= 4)
		return;
	strength = left > right * 0.75f ? left : right * 0.75f;
	if (n64_controls[port].no_rumble || strength < RUMBLE_FLOOR)
	{
		rumble[port].sum = 0.f;
		rumble_switch(port, 0);
		return;
	}
	rumble[port].sum += strength > 1.f ? 1.f : strength;
	if (rumble[port].sum >= 1.f)
	{
		rumble[port].sum -= 1.f;
		rumble_switch(port, 1);
	}
	else
		rumble_switch(port, 0);
}

int n64_input_rumble_present(int port)
{
	return port >= 0 && port < 4 && joypad_is_connected(port) && joypad_get_rumble_supported(port);
}

void n64_input_rumble_pulse(int port, int frames)
{
	if (port >= 0 && port < 4)
		rumble[port].pulse = frames;
}

/* once a frame outside a game (the menu): every motor off, but for the buzz
a player gets turning it on */
void n64_input_rumble_menu_frame(void)
{
	for (int port = 0; port < 4; port++)
	{
		rumble[port].sum = 0.f;
		rumble_switch(port, rumble[port].pulse > 0);
		if (rumble[port].pulse > 0)
			rumble[port].pulse--;
	}
}
