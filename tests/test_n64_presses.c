/* port/n64/src/n64_presses.h outside the emulator (a controller's buttons
between two frames):
cc -std=gnu99 -Wall -Wextra -Iport/n64/src tests/test_n64_presses.c -o presses && ./presses */
#include "n64_presses.h"
#include <stdio.h>

#define A 0x8000UL
#define B 0x4000UL

static int failed;

static void is(char const *what, unsigned long got, unsigned long want)
{
	if (got != want)
		failed++, printf("FAILED %s: %lx, not %lx\n", what, got, want);
}

/* the reads since the last frame ('1' A down, '0' up, '|' a frame), and what
each frame gets: want has one digit a frame */
static void run(char const *what, char const *reads, char const *want)
{
	struct n64_presses presses = {0};
	unsigned char travel[2] = {0, 0};
	int frame = 0;

	for (; *reads; reads++)
	{
		if (*reads != '|')
		{
			n64_presses_read(&presses, *reads == '1' ? A : 0, 0, 0);
			continue;
		}
		is(what, n64_presses_frame(&presses, travel), want[frame++] == '1' ? A : 0);
	}
	is("the frames", want[frame], 0);
}

/* every tap at every place against frames of every length: seen once, never
twice; a held button in every frame from its first to its last read */
static void sweep(void)
{
	for (int reads = 1; reads <= 8; reads++)
		for (int length = 1; length <= 24; length++)
			for (int start = 0; start < reads; start++)
			{
				struct n64_presses presses = {0};
				unsigned char travel[2] = {0, 0};
				int edges = 0, last = 0, frames_down = 0, sampled = 0;

				for (int read = 0; read < 64; read++)
				{
					int held = read >= start && read < start + length;

					n64_presses_read(&presses, held ? A : 0, 0, 0);
					if (read % reads == reads - 1)
					{
						int down = n64_presses_frame(&presses, travel) == A;

						edges += down && !last;
						frames_down += down;
						sampled += held;
						last = down;
						/* (down at the frame's own read: down for the frame) */
						if (held)
							is("held", down, 1);
					}
				}
				is("one press", edges, 1);
				/* (no longer than it was held: one frame for a tap over
				before its first frame's own read) */
				is("the frames down", frames_down, sampled + (start + length <= reads - 1));
			}
}

/* the answers: four controllers, each its own buttons; a port without one; one
that does not answer; a GameCube controller; a block with bytes 0xFF between */
static void answers(void)
{
	static unsigned char const four[64] = {
		1, 4, 0x01, 0x80, 0x00, 5, 250,  1, 4, 0x01, 0x40, 0x00, 0, 0,
		1, 4, 0x01, 0x10, 0xE5, 0, 0,    1, 4, 0x01, 0x08, 0x10, 127, 0,  0xFE};
	static unsigned char const gaps[64] = {
		0,  1, 4 | 0x80, 0x01, 0xFF, 0xFF, 0xFF, 0xFF,  0,  1, 4, 0x01, 0x20, 0x01, 0, 0,  0xFE};
	static unsigned char const none[64] = {0, 0, 0, 0, 0xFE};
	static unsigned char const up[64] = {
		1, 4, 0x01, 0, 0, 0, 0,  1, 4, 0x01, 0, 0, 0, 0,  1, 4, 0x01, 0, 0, 0, 0,  1, 4, 0x01, 0, 0, 0, 0,  0xFE};
	static unsigned char const gamecube[64] = {
		1, 4, 0x01, 0x80, 0x00, 0, 0,  3, 8, 0x40, 3, 0, 1, 128, 128, 128, 128, 128, 0, 0,  0, 0, 0xFE};
	static unsigned char const padded[64] = {0xFF, 1, 4, 0x01, 0x80, 0x00, 0, 0, 0xFF, 1, 4, 0x01, 0, 0, 0, 0};
	static unsigned char const identify[64] = {1, 3, 0x00, 5, 0, 2, 1, 3, 0x00, 5, 0, 2, 0xFE};
	unsigned short held[4];

	is("four's command", n64_presses_command(four), N64_READ);
	is("four", (unsigned long)n64_presses_answer(four, held), 0);
	is("port 1", held[0], 0x8000);
	is("port 2", held[1], 0x4000);
	/* (the two bits that are not buttons left out) */
	is("port 3", held[2], 0x1025);
	is("port 4", held[3], 0x0810);
	is("gaps' command", n64_presses_command(gaps), N64_READ);
	is("gaps", (unsigned long)n64_presses_answer(gaps, held), 7);
	is("no controller", held[0], 0);
	is("no answer", held[1], 0);
	is("no controller between", held[2], 0);
	is("the one after them", held[3], 0x2001);
	is("none", (unsigned long)n64_presses_answer(none, held), 15);
	is("none's", held[0] | held[1] | held[2] | held[3], 0);
	is("none's command", (unsigned long)n64_presses_command(none), (unsigned long)-1);
	is("GameCube", (unsigned long)n64_presses_answer(gamecube, held), (unsigned long)-1);
	is("padded's command", (unsigned long)n64_presses_command(padded), N64_READ);
	is("padded", (unsigned long)n64_presses_answer(padded, held), (unsigned long)-1);
	is("not a read", n64_presses_command(identify), 0);

	/* looked at: an equal read changes nothing, a changed one every port's; a
	GameCube controller's read between two (its part of the presses is not
	made here) and the next is looked at whatever it holds */
	{
		struct n64_presses presses[4] = {{0}};
		struct n64_looks looks = {0};

		is("looked at", n64_presses_look(presses, &looks, four), 1);
		is("port 4's press", presses[3].pressed, 0x0810);
		n64_presses_forget(&presses[3]);
		is("the same", n64_presses_look(presses, &looks, four), 1);
		is("no press again", presses[3].pressed, 0);
		is("still down", presses[3].held, 0x0810);
		n64_presses_look(presses, &looks, none);
		n64_presses_look(presses, &looks, none);
		is("all let go", presses[0].held | presses[1].held | presses[2].held | presses[3].held, 0);
		n64_presses_look(presses, &looks, four);
		is("GameCube", n64_presses_look(presses, &looks, gamecube), 0);
		n64_presses_read(&presses[2], N64_PULL_R | 0x8000, 0, 200);
		is("after it", n64_presses_look(presses, &looks, up), 1);
		is("let go", presses[2].held | presses[3].held, 0);
		n64_presses_look(presses, &looks, gamecube);
		n64_presses_read(&presses[2], 0x8000, 0, 0);
		n64_presses_look(presses, &looks, up);
		is("let go again", presses[2].held, 0);
	}
}

/* a loose plug: port 1's reads, '1' A down, '0' up, 'x' no answer, '|' a
frame, and what each frame gets; port 2 holds B and always answers */
static void loose(char const *what, char const *reads, char const *want)
{
	struct n64_presses presses[4] = {{0}};
	struct n64_looks looks = {0};
	unsigned char travel[2] = {0, 0};
	int frame = 0;

	for (; *reads; reads++)
	{
		unsigned char answer[64] = {1, 4, 0x01, 0, 0, 0, 0, 1, 4, 0x01, 0x40, 0, 0, 0, 0, 0, 0xFE};

		if (*reads == '|')
		{
			is(what, n64_presses_frame(&presses[0], travel), want[frame++] == '1' ? A : 0);
			is("the other port", n64_presses_frame(&presses[1], travel), B);
			continue;
		}
		if (*reads == 'x')
			answer[1] |= 0x80, answer[3] = answer[4] = 0xFF;
		else if (*reads == '1')
			answer[3] = 0x80;
		n64_presses_look(presses, &looks, answer);
	}
	is("the frames", want[frame], 0);
}

/* the only controller pulled out: port 1's reads as in loose, 'e' a read of
four empty ports (libdragon, once a second, has seen that nothing is there: its
block has no command from then on, and only its end says that it is a read) */
static void pulled_out(char const *what, char const *reads, char const *want)
{
	struct n64_presses presses[4] = {{0}};
	struct n64_looks looks = {0};
	unsigned char travel[2] = {0, 0};
	int frame = 0, known = 0;

	for (; *reads; reads++)
	{
		unsigned char answer[64] = {1, 4, 0x01, 0, 0, 0, 0, 0, 0, 0, 0xFE};
		static unsigned char const empty[64] = {0, 0, 0, 0, 0xFE};

		if (*reads == '|')
		{
			is(what, n64_presses_frame(&presses[0], travel), want[frame++] == '1' ? A : 0);
			/* (kept: n64_input_poll leaves the stick as it was) */
			is("the stick kept", looks.kept & 1, want[frame++] == 'k');
			continue;
		}
		if (*reads == 'x')
			answer[1] |= 0x80, answer[3] = answer[4] = 0xFF;
		else if (*reads == '1')
			answer[3] = 0x80;
		/* (the block as it is sent: before the answer) */
		if (n64_presses_is_read(*reads == 'e' ? empty : answer, known))
		{
			known = 1;
			n64_presses_look(presses, &looks, *reads == 'e' ? empty : answer);
		}
	}
	is("the frames", want[frame], 0);
}

int main(void)
{
	struct n64_presses presses = {0};
	unsigned char travel[2] = {0, 0};

	run("a tap between two frames", "0|0110|0000|0000|", "0100");
	run("a tap over a frame", "0|0111|0000|0000|", "0100");
	run("held", "0|0111|1111|1111|0000|", "01110");
	run("nothing", "0|0000|0000|", "000");
	/* two taps: two presses, the button up between them */
	run("a double tap over a frame", "0|0011|0011|1111|0000|", "01010");
	run("a double tap, the second short", "0|0110|0110|0000|0000|", "01010");
	run("a second tap held", "0|0110|0111|1111|1111|0000|", "010110");
	run("a tap in every frame", "0|0110|0110|0110|0110|0000|0000|", "0101010");
	sweep();
	answers();
	/* a button held through one read without an answer: held, no new press,
	wherever the read falls; through two: let go, and pressed again */
	loose("one miss", "0|0111|11x1|1111|0000|", "01110");
	loose("one miss at the frame", "0|0111|111x|1111|0000|", "01110");
	loose("a miss, an answer, a miss", "0|0111|x1x1|x11x|1111|0000|", "011110");
	loose("two in a row", "0|0111|1xx1|1111|0000|", "01010");
	loose("pulled out", "0|0111|111x|xxxx|xxxx|", "01100");
	loose("a tap, then a miss", "0|011x|0000|0000|", "0100");
	loose("up, a miss", "0|000x|0000|", "000");
	/* the last controller out: let go, however many reads miss before
	libdragon stops asking for it */
	pulled_out("out, seen at once", "0|0111|111e|eeee|eeee|", "0-1-1k0-0-");
	pulled_out("out, after one miss", "0|0111|111x|eeee|eeee|", "0-1-1k0-0-");
	pulled_out("out, after two", "0|0111|11xx|eeee|eeee|", "0-1-0-0-0-");
	pulled_out("out and in again", "0|0111|11xe|eeee|0000|0110|0000|", "0-1-0-0-0-1-0-");
	pulled_out("never one", "e|eeee|0000|0110|0000|", "0-0-0-1-0-");

	/* two buttons apart: B's tap does not move A's hold */
	n64_presses_read(&presses, A, 0, 0);
	is("A", n64_presses_frame(&presses, travel), A);
	n64_presses_read(&presses, A | B, 0, 0);
	n64_presses_read(&presses, A, 0, 0);
	is("A and B's tap", n64_presses_frame(&presses, travel), A | B);
	n64_presses_read(&presses, A, 0, 0);
	is("A still", n64_presses_frame(&presses, travel), A);

	/* the same read twice, as at a blank and again for the frame */
	n64_presses_read(&presses, A | B, 0, 0);
	n64_presses_read(&presses, A | B, 0, 0);
	is("a read twice", n64_presses_frame(&presses, travel), A | B);
	n64_presses_read(&presses, 0, 0, 0);
	is("let go", n64_presses_frame(&presses, travel), 0);

	/* made while nobody could act: forgotten, a button held is down */
	n64_presses_read(&presses, A | B, 0, 0);
	n64_presses_read(&presses, B, 0, 0);
	n64_presses_forget(&presses);
	is("forgotten", n64_presses_frame(&presses, travel), B);
	is("the menus' too", presses.menus, 0);

	/* the menus' presses are not the game's: neither takes the other's */
	n64_presses_read(&presses, 0, 0, 0);
	n64_presses_read(&presses, A, 0, 0);
	n64_presses_read(&presses, 0, 0, 0);
	is("the menus' press", presses.menus, A);
	is("the game's", n64_presses_frame(&presses, travel), A);
	is("the menus' still", presses.menus, A);

	/* a trigger pulled and let go between two frames: as deep as it was */
	n64_presses_forget(&presses);
	n64_presses_read(&presses, N64_PULL_R, 0, 120);
	n64_presses_read(&presses, N64_PULL_R, 0, 190);
	n64_presses_read(&presses, 0, 0, 12);
	travel[0] = 0, travel[1] = 12;
	is("a short pull", n64_presses_frame(&presses, travel), N64_PULL_R);
	is("its depth", travel[1], 190);
	n64_presses_read(&presses, 0, 0, 0);
	travel[1] = 0;
	is("let go", n64_presses_frame(&presses, travel), 0);
	is("no depth", travel[1], 0);
	/* held: the newest read's travel, as ever */
	n64_presses_read(&presses, N64_PULL_R, 0, 150);
	n64_presses_read(&presses, N64_PULL_R, 0, 100);
	travel[1] = 100;
	is("a pull held", n64_presses_frame(&presses, travel), N64_PULL_R);
	is("where it is", travel[1], 100);
	/* let go and pulled again: let go for one frame */
	n64_presses_read(&presses, 0, 0, 0);
	n64_presses_read(&presses, N64_PULL_R, 0, 180);
	travel[1] = 180;
	is("pulled again", n64_presses_frame(&presses, travel), 0);
	is("up between", travel[1], 0);
	n64_presses_read(&presses, 0, 0, 0);
	travel[1] = 0;
	is("the second pull", n64_presses_frame(&presses, travel), N64_PULL_R);
	is("its depth too", travel[1], 180);

	printf(failed ? "%d FAILED\n" : "presses: all right\n", failed);
	return failed != 0;
}
