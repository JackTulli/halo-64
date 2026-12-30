/* The strength of the pictures that a flamethrower's hits keep alive (plain C:
also tests/test_n64_burn.py): the fire at a flame's end, which its explosions
keep (n64_particles.c), and the orange edge of a player who burns, which the
damage keeps (n64_burn.c). A flamethrower hits 15 times a second, and a picture
that followed its hits would flash as often: a danger for people with
photosensitive epilepsy. So:

- A hit never makes a whole picture brighter: it keeps it.
- One gate for all of them, whoever's and in whichever view: a picture gains
  strength only while the gate is open, for N64_BURN_RISE, and it opens at
  least N64_BURN_APART of real time after it last did. What waits for it rises
  together, and nothing fades meanwhile. So their strengths together grow at
  most twice in any second and a third time at its very end, whatever the hits
  and the game's speed do.
- A fire stands still while the explosions scatter about one place, moves no
  faster than FLAME_END_SPEED, and one that is left behind fades where it is:
  the new place is a new fire, which waits for the gate.
- A fire that the eye goes into grows clear at once, and comes back through
  the gate only, view by view.

The gate limits the strengths, not what movement does: like every lamp in the
game, a fire takes more of a view as the eye or the aim brings it nearer or
out from behind a wall. tests/test_n64_burn.py has a limit for that, and one
for the colours: red is less than 0.8 of their light (R / (R + G + B), linear)
at every strength. From there on WCAG 2.2 counts a flash as a red one. */

#ifndef N64_BURN_H
#define N64_BURN_H

#include <math.h>
#include <string.h>

/* seconds: from nothing to whole; held after the last hit; from whole to
nothing; from one opening of the gate to the next one, at least */
#define N64_BURN_RISE 0.07f
#define N64_BURN_HOLD 0.15f
#define N64_BURN_FALL 0.25f
#define N64_BURN_APART 0.5f
/* the most that one frame counts for the gate */
#define N64_BURN_FRAME 0.25f
/* the edge's colour, and its strength at the view's edge, of 255 */
#define N64_BURN_RED 255
#define N64_BURN_GREEN 142
#define N64_BURN_BLUE 20
#define N64_BURN_STRENGTH 216

/* (all 0: shut, and may open) */
struct n64_burn_gate
{
	float apart; /* seconds left until it may open */
	float left; /* seconds left of its being open */
	float part; /* how much of a whole rise this frame is; 0: shut */
	unsigned char wants; /* something waits for it */
	unsigned char opens, shuts; /* in this frame */
};

/* (n64_particles.c's) */
extern struct n64_burn_gate n64_burn_gate;

/* a frame, before everything that it lets rise: dt seconds of the game's, and
the real ones, by which the gate goes: a script can make the game faster (hs:
game_speed), and whoever looks at it sees real time. It stands still with the
game (dt 0), and a very long frame counts for less than it was: the gate may
open late, never early */
static inline void n64_burn_gate_step(struct n64_burn_gate *gate, float dt, float seconds)
{
	gate->part = 0.f;
	gate->opens = gate->shuts = 0;
	if (!(dt > 0.f && seconds > 0.f))
		return;
	if (seconds > N64_BURN_FRAME)
		seconds = N64_BURN_FRAME;
	gate->apart = gate->apart > seconds ? gate->apart - seconds : 0.f;
	if (gate->wants && gate->apart <= 0.f)
	{
		gate->wants = 0;
		gate->opens = 1;
		gate->apart = N64_BURN_APART;
		gate->left = N64_BURN_RISE;
	}
	if (gate->left > 0.f)
	{
		gate->part = seconds * (1.f / N64_BURN_RISE);
		gate->left -= seconds;
		gate->shuts = gate->left <= 0.f;
	}
}

/* everything gone, as at a map's start: but not the time since it last
opened, or a game begun again could flash */
static inline void n64_burn_gate_clear(struct n64_burn_gate *gate)
{
	gate->left = gate->part = 0.f;
	gate->wants = gate->opens = gate->shuts = 0;
}

/* (all 0: nothing shows) */
struct n64_burn
{
	float level; /* 0 to 1 */
	float hold; /* seconds left until it falls */
	unsigned char hit, waits, rises;
};

static inline void n64_burn_strike(struct n64_burn *burn, struct n64_burn_gate *gate)
{
	burn->hit = 1;
	if (burn->level < 1.f && !burn->rises)
		burn->waits = gate->wants = 1;
}

/* it goes on without a hit: what shows, or waits to, stays; nothing begins */
static inline void n64_burn_keep_on(struct n64_burn *burn)
{
	burn->hit = burn->level > 0.f || burn->waits;
}

/* a frame of dt seconds of the game's (as the hits come by its time, so do the
hold and the fall): whether there is anything left to follow (0: all is as at
the start). A frame of none, the game standing still, changes nothing that
shows. Normally gone N64_BURN_HOLD + N64_BURN_FALL after the last hit. Where
another picture has just come it can be later: the hit's own then waits for the
gate, up to N64_BURN_APART, and a fall pauses while the gate is open */
static inline int n64_burn_step(struct n64_burn *burn, struct n64_burn_gate const *gate, float dt)
{
	burn->hold = burn->hit ? N64_BURN_HOLD : burn->hold - dt;
	burn->hit = 0;
	if (!(dt > 0.f))
		return 1;
	if (burn->waits && gate->opens)
	{
		burn->waits = 0;
		burn->rises = 1;
	}
	if (burn->rises)
	{
		burn->level += gate->part;
		if (burn->level >= 1.f || gate->shuts)
		{
			burn->level = 1.f;
			burn->rises = 0;
		}
	}
	else if (!burn->waits && burn->hold <= 0.f && gate->part <= 0.f)
	{
		burn->hold = 0.f;
		burn->level -= dt * (1.f / N64_BURN_FALL);
		if (burn->level < 0.f)
			burn->level = 0.f;
	}
	return burn->level > 0.f || burn->waits || burn->rises;
}

/* ---------- the fires at the flames' ends, one a stream (its shooter) */

#define FLAME_ENDS 16
#define FLAME_END_VIEWS 4
/* (the radius that the explosion hurts in: its damage effect's, the same in
all 13 maps) */
#define FLAME_END_RADIUS 0.4f
/* (RGBA. Its middle: a flame's particle's colour two thirds of its life on, as
strong. Towards its rim it goes over to the other: a flame's own, (200, 32, 0),
is too red; more green alone made it yellow beside the flame) */
#define FLAME_END_COLOR 0xFFBC5C00
#define FLAME_END_RIM 0xC85D3EFF
#define FLAME_END_STRENGTH (200.f / 255.f)
/* world units: the explosions scatter up to a quarter of one about the aim.
How far the fire stands from their middle before it moves; how far that middle
is behind the last one, at most; the fire's speed, a second; how far from the
middle it is given up, the fires clear of each other; how far the eye moves
before a view's fires move (n64_flame_ends_eye) */
#define FLAME_END_REST 0.1f
#define FLAME_END_LAG 0.3f
#define FLAME_END_SPEED 4.f
#define FLAME_END_PARTS 0.8f
#define FLAME_END_SHAKE 0.06f
/* (streams of shooters that nobody named, from this number on) */
#define FLAME_END_STRANGERS 0x10000

struct n64_flame_end
{
	float newest[3], middle[3], place[3]; /* the last explosion, their middle, the fire */
	long stream; /* (-1: given up, fading) */
	struct n64_burn burn;
	/* view by view, for an eye inside it: the strength, and the one that the
	eye's distance asks for (n64_flame_end_strength) */
	struct { float level, wanted; unsigned char rises; } near[FLAME_END_VIEWS];
};

struct n64_flame_ends
{
	struct n64_flame_end end[FLAME_ENDS];
	int count;
	unsigned short strangers;
	float eye[FLAME_END_VIEWS][3]; /* (n64_flame_ends_eye) */
};

/* the eye that a view's fires are seen from. Each hit shakes the eye of the
player who burns, by up to a twentieth of a unit: a fire right before it would
jump over the view. So it stays where it is until the eye is FLAME_END_SHAKE
away, and no farther behind than that */
static inline float const *n64_flame_ends_eye(struct n64_flame_ends *ends, int view, const float *eye)
{
	float *rest = ends->eye[view], away[3], far;

	for (int k = 0; k < 3; k++)
		away[k] = eye[k] - rest[k];
	far = sqrtf(away[0] * away[0] + away[1] * away[1] + away[2] * away[2]);
	if (far > FLAME_END_SHAKE)
		for (int k = 0; k < 3; k++)
			rest[k] += away[k] * (1.f - FLAME_END_SHAKE / far);
	return rest;
}

/* a flame of the stream ended in the air (stream -1: of a shooter that nobody
named: the one whose last flame ended nearest, or a new one) */
static inline void n64_flame_ends_strike(struct n64_flame_ends *ends, struct n64_burn_gate *gate, long stream,
	const float *position)
{
	struct n64_flame_end *end = ends->end;
	int i = 0;

	if (stream < 0)
	{
		float nearest = FLAME_END_PARTS * FLAME_END_PARTS;

		stream = FLAME_END_STRANGERS + ends->strangers;
		for (int k = 0; k < ends->count; k++)
		{
			float const *at = ends->end[k].newest;
			float x = position[0] - at[0], y = position[1] - at[1], z = position[2] - at[2];

			if (ends->end[k].stream >= FLAME_END_STRANGERS && x * x + y * y + z * z < nearest)
			{
				nearest = x * x + y * y + z * z;
				stream = ends->end[k].stream;
			}
		}
		if (stream == FLAME_END_STRANGERS + ends->strangers)
			ends->strangers++;
	}
	while (i < ends->count && end->stream != stream)
		i++, end++;
	if (i == ends->count)
	{
		if (i == FLAME_ENDS)
			return;
		ends->count++;
		memset(end, 0, sizeof(*end));
		end->stream = stream;
		memcpy(end->middle, position, sizeof(end->middle));
		memcpy(end->place, position, sizeof(end->place));
		for (int v = 0; v < FLAME_END_VIEWS; v++)
			end->near[v].level = end->near[v].wanted = 1.f;
	}
	memcpy(end->newest, position, sizeof(end->newest));
	n64_burn_strike(&end->burn, gate);
}

/* the middle of the explosions followed, and the fire after it: 0 where it is
left behind */
static inline int n64_flame_end_follow(struct n64_flame_end *end, float dt)
{
	float away[3], far, part = dt * 6.f < 1.f ? dt * 6.f : 1.f;

	for (int k = 0; k < 3; k++)
		away[k] = end->newest[k] - end->middle[k];
	far = sqrtf(away[0] * away[0] + away[1] * away[1] + away[2] * away[2]);
	if (far * (1.f - part) > FLAME_END_LAG)
		part = 1.f - FLAME_END_LAG / far;
	for (int k = 0; k < 3; k++)
	{
		end->middle[k] += away[k] * part;
		away[k] = end->middle[k] - end->place[k];
	}
	far = sqrtf(away[0] * away[0] + away[1] * away[1] + away[2] * away[2]);
	if (far > FLAME_END_REST)
	{
		part = far - FLAME_END_REST;
		if (part > dt * FLAME_END_SPEED)
			part = dt * FLAME_END_SPEED;
		for (int k = 0; k < 3; k++)
			end->place[k] += away[k] * (part / far);
		far -= part;
	}
	return far <= FLAME_END_PARTS;
}

/* a frame of dt seconds, after the gate's */
static inline void n64_flame_ends_step(struct n64_flame_ends *ends, struct n64_burn_gate *gate, float dt)
{
	for (int i = ends->count - 1; i >= 0; i--)
	{
		struct n64_flame_end *end = &ends->end[i];

		if (dt > 0.f && end->stream >= 0 && !n64_flame_end_follow(end, dt))
		{
			/* (its next explosion begins another) */
			end->stream = -1;
			end->burn.hit = end->burn.waits = 0;
			end->burn.hold = 0.f;
		}
		if (!n64_burn_step(&end->burn, gate, dt))
		{
			/* (the last one takes its place) */
			*end = ends->end[--ends->count];
			continue;
		}
		for (int v = 0; v < FLAME_END_VIEWS; v++)
		{
			float wanted = end->near[v].wanted;

			if (gate->opens && wanted > end->near[v].level)
				end->near[v].rises = 1;
			if (end->near[v].rises)
			{
				end->near[v].level += gate->part;
				end->near[v].rises = !gate->shuts;
			}
			if (end->near[v].level > wanted)
				end->near[v].level = wanted;
		}
	}
}

/* its strength in a view whose eye is that far from its middle: clear where
the eye is in it (nearer than least: nothing), whole at its edge */
static inline float n64_flame_end_strength(struct n64_flame_end *end, struct n64_burn_gate *gate, int view, float distance,
	float least)
{
	float wanted = distance >= FLAME_END_RADIUS ? 1.f : distance <= least ? 0.f : (distance - least) / (FLAME_END_RADIUS - least);

	end->near[view].wanted = wanted;
	if (wanted > end->near[view].level + 0.02f)
		gate->wants = 1;
	return end->burn.level * (wanted < end->near[view].level ? wanted : end->near[view].level);
}

#endif
