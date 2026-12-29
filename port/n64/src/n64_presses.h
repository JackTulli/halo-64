/* A controller's buttons between two frames, for n64_input.c (plain C: also
tests/test_n64_presses.c).

The controllers are read 60 times a second; the game asks once a frame. Asked
only for what is down at that moment, it never saw a button pressed and let go
between two frames: at 12 frames a second more than half of the 30 ms taps, a
jump that did not come. So every read is looked at, and a button that went
down in any read since the last frame is down for this frame.

One tap is one press: the frame after, the button is up, or down only if it is
still held. A button that the last frame had down and that was let go and
pressed again since is up for one frame and down in the next: the game sees
the second press too. A button held is down in every frame, as ever. */

#ifndef N64_PRESSES_H
#define N64_PRESSES_H

#include <stdint.h>

/* (a GameCube controller's triggers pulled past the point where the game
counts a press: the two bits after libdragon's sixteen buttons) */
#define N64_PULL_L (1UL << 16)
#define N64_PULL_R (1UL << 17)

struct n64_presses
{
	unsigned long held;    /* down in the newest read */
	unsigned long pressed; /* went down since the last frame, not given to it */
	unsigned long given;   /* what the last frame was given */
	unsigned long menus;   /* went down since the menus last asked */
	unsigned char deepest[2]; /* the triggers' (left, right) deepest pull since the last frame */
};

/* a read: the buttons down in it, the triggers' travel (0 to 255) */
static inline void n64_presses_read(struct n64_presses *presses, unsigned long held, unsigned char left, unsigned char right)
{
	unsigned long down = held & ~presses->held;

	presses->held = held;
	presses->pressed |= down;
	presses->menus |= down;
	if (left > presses->deepest[0])
		presses->deepest[0] = left;
	if (right > presses->deepest[1])
		presses->deepest[1] = right;
}

/* a frame: the buttons it gets, and in travel (the newest read's on entry)
the triggers' travel to go with them */
static inline unsigned long n64_presses_frame(struct n64_presses *presses, unsigned char travel[2])
{
	unsigned long again = presses->pressed & presses->given;

	presses->given = (presses->held | presses->pressed) & ~again;
	presses->pressed = again;
	for (int side = 0; side < 2; side++)
	{
		unsigned long pull = side ? N64_PULL_R : N64_PULL_L;

		/* (let go already: as deep as it was; let go and pulled again: let
		go for this frame) */
		if ((presses->given & pull) && !(presses->held & pull))
			travel[side] = presses->deepest[side];
		else if (again & pull)
			travel[side] = 0;
		if (!(again & pull))
			presses->deepest[side] = 0;
	}
	return presses->given;
}

/* the presses not yet given to anyone forgotten: those made while nobody
could act (a loading screen, a pause). A button still held stays down */
static inline void n64_presses_forget(struct n64_presses *presses)
{
	presses->pressed = presses->menus = 0;
	presses->deepest[0] = presses->deepest[1] = 0;
}

/* ---------- a read's answer, as the joybus gives it (64 bytes): each port in
turn, its two lengths, the bytes sent (the command first) and those received,
or one byte 0 for a port not asked */

enum { N64_READ = 0x01, N64_READ_GAMECUBE = 0x40 };
enum { N64_READ_SENT, N64_READ_RECEIVED, N64_READ_COMMAND };

/* the first command of a block to the joybus, -1 without one */
static inline int n64_presses_command(const unsigned char *part)
{
	/* (bytes 0xFF, which do nothing, before a command: libdragon's blocks
	where sys_bbplayer()) */
	while (*part == 0xFF)
		part++;
	for (int port = 0; port < 4; port++, part++)
		if (part[N64_READ_SENT])
			return part[N64_READ_COMMAND];
	return -1;
}

/* whether a block is the controllers' read, ours to look at: one of its
commands is; or it has the read's own end (own_end), which only libdragon's
reads have. A block for four empty ports has no command: with the last
controller pulled out it is the only sign that its buttons are up */
static inline int n64_presses_is_read(const unsigned char *block, int own_end)
{
	int command = n64_presses_command(block);

	return own_end || command == N64_READ || command == N64_READ_GAMECUBE;
}

/* the buttons down on each port (libdragon's joypad_buttons_t). Returns the
silent ports, a bit each (no controller there, or no answer from it: 0 in
held); -1, held not to be used, where not every command is an N64
controller's read (a GameCube controller's; a block with bytes 0xFF) */
static inline int n64_presses_answer(const unsigned char *part, unsigned short held[4])
{
	int silent = 0;

	for (int port = 0; port < 4; port++)
	{
		held[port] = 0;
		if (!part[N64_READ_SENT])
		{
			silent |= 1 << port;
			part++;
			continue;
		}
		if (part[N64_READ_COMMAND] != N64_READ)
			return -1;
		/* (0x80 in the length: no answer. The first two bytes of one are the
		buttons, in the order of libdragon's own, but for two bits that are not
		buttons) */
		if (part[N64_READ_RECEIVED] & 0x80)
			silent |= 1 << port;
		else
			held[port] = (unsigned short)((part[N64_READ_COMMAND + 1] << 8 | part[N64_READ_COMMAND + 2]) & 0xFF3F);
		part += N64_READ_COMMAND + part[N64_READ_SENT] + (part[N64_READ_RECEIVED] & 0x3F);
	}
	return silent;
}

/* what one read leaves for the next (start with 0) */
struct n64_looks
{
	uint64_t before;       /* the buttons of all four ports */
	unsigned char silent;  /* the ports that were silent, a bit each */
	unsigned char kept;    /* those of them that keep what they had */
};

/* a read's silent ports: one that answered the read before keeps its buttons
(a loose plug's single miss would else let a held button go and press it
again); one silent twice in a row has let go. Returns those kept */
static inline int n64_presses_silent(struct n64_looks *looks, int silent)
{
	looks->kept = (unsigned char)(silent & ~looks->silent);
	looks->silent = (unsigned char)silent;
	return looks->kept;
}

/* an answer looked at, for all four ports (most change nothing). Returns 0,
nothing done, where n64_presses_answer returns -1 */
static inline int n64_presses_look(struct n64_presses presses[4], struct n64_looks *looks, const unsigned char *answer)
{
	int silent;
	union
	{
		unsigned short ports[4];
		uint64_t all;
	} held;

	silent = n64_presses_answer(answer, held.ports);
	if (silent < 0)
	{
		/* (no N64 controllers' read has all bits: the next one is looked at) */
		looks->before = UINT64_MAX;
		return 0;
	}
	silent = n64_presses_silent(looks, silent);
	for (int port = 0; silent; port++, silent >>= 1)
		if (silent & 1)
			held.ports[port] = (unsigned short)presses[port].held;
	if (held.all != looks->before)
	{
		looks->before = held.all;
		for (int port = 0; port < 4; port++)
			n64_presses_read(&presses[port], held.ports[port], 0, 0);
	}
	return 1;
}

#endif
