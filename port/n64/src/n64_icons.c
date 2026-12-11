/*
N64_ICONS.C

The N64 controller's buttons where the menus' text names them: a byte in
the text (N64_ICON_*, n64.h) for each, drawn as a small picture of the
button in its own colour and shape, as Halo's own menus put the
controller's buttons in their prompts (ui_widget.c
draw_string_and_hack_in_icons). The N64 controller's: A a blue round
button, B a green one, START a red one with round ends; the D-pad a dark
grey cross on a light grey rim, the arms named white; Z an upright grey key
(the trigger under the middle grip), L and R wide grey keys with their
outer top corner round (the shoulder buttons); a C button a yellow round
button with a dark arrow; C buttons named together four yellow dots, the
named ones lit; the stick an octagon (its gate) with a light round top.
Their letters in white, in the line's font.

Each is drawn with filled rectangles, a row of the screen's pixels each:
no texture, no memory. Each row is a whole number of pixels either side of
the button's middle, so that the button is symmetric, and the button is
square on the screen at any display: px is the display's pixels across for
one of its lines down, squeeze the anamorphic picture's (3/4) or 1.
*/

#include <libdragon.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "n64.h"

#ifndef MAX
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#endif

/* (drawn only on the menus' screens and while a game is paused: compiled
for size) */
#define ICONS_CODE __attribute__((cold))

#define RIM 0xFFA0A0A0u
#define DARK 0xFF505050u
#define WHITE 0xFFFFFFFFu
#define C_YELLOW 0xFFF0C020u
#define C_UNLIT 0xFF6A5818u
#define C_ARROW 0xFF3A2A00u
#define STICK_TOP 0xFFC4C6D0u

/* the fade (0 to 255) the colours are drawn with (n64_icon_draw's
alpha; n64_icon_round's own colours have theirs) */
static unsigned long fade = 255;

/* the buttons' drawing recorded while the cache is on (n64_icon_cache, the
menu's CONTROLS and CONTROL STYLE pages, which draw the same buttons every
frame): each button's commands (its colours, rectangles and letter, from
its left and top) recorded the first time it is drawn at a size and fade,
and replayed after, without working its rows out again. Off (in a game),
nothing is recorded and the cache takes no memory */
struct icon_op
{
	unsigned char kind; /* 0 colour, 1 rectangle, 2 letter */
	unsigned long argb;
	float x0, x1, scale;
	int y0, y1;
	const char *text;
	const struct n64_font *font;
};
struct icon_entry
{
	const struct n64_font *font;
	int code, h, first, count;
	float px, squeeze, w;
	unsigned long fade;
};
#define ICON_OPS 1024
#define ICON_ENTRIES 64
static struct icon_op *icon_ops;
static struct icon_entry *icon_entries;
static int icon_op_count, icon_entry_count, recording;
static float rec_x;
static int rec_top;

ICONS_CODE void n64_icon_cache(int on)
{
	free(icon_ops);
	free(icon_entries);
	icon_ops = NULL;
	icon_entries = NULL;
	icon_op_count = icon_entry_count = 0;
	if (on)
	{
		icon_ops = malloc(ICON_OPS * sizeof(*icon_ops));
		icon_entries = malloc(ICON_ENTRIES * sizeof(*icon_entries));
		if (!icon_ops || !icon_entries)
			n64_icon_cache(0);
	}
}

/* a command recorded (while a button is recorded); a button with more than
the room left is not kept (recording 2) */
static ICONS_CODE void record(int kind, unsigned long argb, float x0, int y0, float x1, int y1, const char *text,
	const struct n64_font *font, float scale)
{
	struct icon_op *op;

	if (!recording)
		return;
	if (icon_op_count >= ICON_OPS)
	{
		recording = 2;
		return;
	}
	op = &icon_ops[icon_op_count++];
	op->kind = kind;
	op->argb = argb;
	op->x0 = x0 - rec_x;
	op->x1 = x1 - rec_x;
	op->y0 = y0 - rec_top;
	op->y1 = y1 - rec_top;
	op->text = text;
	op->font = font;
	op->scale = scale;
}

/* the font's own squeeze (n64.h): the pause screens' 240-line font for the
anamorphic picture is drawn three quarters as wide already, and the letters
on the buttons are not squeezed twice */
float n64_icon_font_squeeze = 1.f;

/* a button's letter, recorded too */
static ICONS_CODE void draw_letter(const struct n64_font *font, float x, int y, unsigned long argb, const char *text, float scale)
{
	record(2, argb, x, y, x, y, text, font, scale);
	n64_text_draw_scaled(font, x, y, argb, text, scale);
}

static void ink_raw(unsigned long argb);

/* the colour the rows after it are filled with, faded (and recorded) */
static ICONS_CODE void ink(unsigned long argb)
{
	unsigned long a = (argb >> 24) * fade / 255;

	record(0, (argb & 0xFFFFFFu) | a << 24, 0.f, 0, 0.f, 0, NULL, NULL, 0.f);
	ink_raw((argb & 0xFFFFFFu) | a << 24);
}

/* a colour, as it is (faded already) */
static ICONS_CODE void ink_raw(unsigned long argb)
{
	unsigned long a = argb >> 24;

	rdpq_sync_pipe();
	rdpq_set_mode_standard();
	rdpq_mode_combiner(RDPQ_COMBINER_FLAT);
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_set_prim_color(RGBA32((argb >> 16) & 0xFF, (argb >> 8) & 0xFF, argb & 0xFF, a));
}

static ICONS_CODE void fill(float x0, int y0, float x1, int y1)
{
	if (x1 > x0 && y1 > y0)
	{
		record(1, 0, x0, y0, x1, y1, NULL, NULL, 0.f);
		rdpq_fill_rectangle(x0, y0, x1, y1);
	}
}

/* a round spot of radius r lines about middle, cy (cy a line's top edge or
middle, as the button's), each row's half num / den pixels a line (round
on the screen), longer by extra pixels on the right (a button with round
ends) */
static ICONS_CODE void spot(float middle, float cy, float r, float num, float den, float extra)
{
	for (int j = (int)floorf(cy - r); j < (int)ceilf(cy + r); j++)
	{
		float dy = j + 0.5f - cy;
		int half = r * r > dy * dy ? (int)(sqrtf(r * r - dy * dy) * num / den + 0.5f) : 0;

		fill(middle - half, j, middle + extra + half, j + 1);
	}
}

ICONS_CODE float n64_icon_round(const struct n64_font *font, float x, int top, int h, float across, const char *label,
	float scale, unsigned long argb, unsigned long label_argb)
{
	int cap = n64_font_cap_height(font);
	float r = h * 0.5f, text = label ? n64_text_width(font, label) * scale : 0.f;
	float w = (label && label[1] ? text : 0.f) + 2.f * across;

	ink(argb);
	spot(x + across, top + r, r, across, r, w - 2.f * across);
	if (label)
		draw_letter(font, x + (w - text) * 0.5f, top + (h - cap) / 2 + cap, label_argb, label, scale);
	return w;
}

/* how far a row is in from a round corner's side, in whole pixels: the
corner's radius r in lines (round on the screen: across pixels a line), the
row's middle y lines from the corner's edge */
static ICONS_CODE int corner(float r, float y, float across)
{
	float dy = r - y;

	return y >= r ? 0 : (int)((r - sqrtf(MAX(0.f, r * r - dy * dy))) * across + 0.5f);
}

/* a key: w pixels by h lines from x, top, its corners round (the top left's
radius tl, the top right's tr, the bottom ones' r, in lines); or with cut,
an octagon, its corners cut cut lines in (45 degrees on the screen) */
static ICONS_CODE void key(float x, int top, float w, int h, float across, float tl, float tr, float r, float cut)
{
	for (int j = 0; j < h; j++)
	{
		float y = j + 0.5f, below = h - y;
		int left = MAX(corner(tl, y, across), corner(r, below, across));
		int right = MAX(corner(tr, y, across), corner(r, below, across));

		if (cut > 0.f)
			left = right = (int)(MAX(0.f, MAX(cut - y, cut - below)) * across + 0.5f);
		fill(x + left, top + j, x + w - right, top + j + 1);
	}
}

/* an arrow: the triangle in x0 to x1 pixels, y0 to y1 lines, pointing up,
down, left or right (N64_ICON_UP...), its base the far side; up and down
its rows' widths odd or even as the box's (symmetric) */
static ICONS_CODE __attribute__((noinline)) void triangle(float x0, int y0, float x1, int y1, int direction)
{
	int lines = y1 - y0, most = (int)(x1 - x0 + 0.5f);

	for (int k = 0; k < lines; k++)
	{
		int j = direction & N64_ICON_DOWN ? y1 - 1 - k : y0 + k;

		if (direction & (N64_ICON_UP | N64_ICON_DOWN))
		{
			/* (k rows from its tip) */
			int w = (int)((float)most * (k + 1) / lines + 0.5f);

			w -= (most - w) & 1;
			fill((x0 + x1 - w) * 0.5f, j, (x0 + x1 + w) * 0.5f, j + 1);
		}
		else
		{
			int in = (int)((x1 - x0) * fabsf(k + 0.5f - lines * 0.5f) * 2.f / lines + 0.5f);

			if (direction & N64_ICON_LEFT)
				fill(x0 + in, j, x1, j + 1);
			else
				fill(x0, j, x1 - in, j + 1);
		}
	}
}

/* a darkened arrow on a lit arm of the D-pad (arm: x0, y0, x1, y1, in
pixels and lines), pointing that way, the arm white around it: a pixel
either side and two lines at its base for up and down (the last of them
where the arm meets the cross's middle), a pixel at either end for left
and right. Only where the arm is big enough for an arrow of 2 rows and 3
pixels or more (else the arm is lit alone: the smaller sizes) */
static ICONS_CODE void arm_arrow(const float *arm, int direction)
{
	int y0 = (int)arm[1], y1 = (int)arm[3], lines = y1 - y0;

	if ((direction & (N64_ICON_UP | N64_ICON_DOWN)) && lines >= 4 && arm[2] - arm[0] >= 5.f)
		triangle(arm[0] + 1.f, direction & N64_ICON_UP ? y0 : y0 + 2, arm[2] - 1.f, direction & N64_ICON_UP ? y1 - 2 : y1,
			direction);
	else if ((direction & (N64_ICON_LEFT | N64_ICON_RIGHT)) && lines >= 3 && arm[2] - arm[0] >= 5.f)
		triangle(arm[0] + 1.f, y0, arm[2] - 1.f, y1, direction);
}

ICONS_CODE float n64_icon_draw(const struct n64_font *font, int code, float x, int top, int h, float px,
	float squeeze, float alpha, int draw)
{
	/* (a line down, across on the screen; the rim's width across, a line's
	in whole pixels of the screen; the round buttons' radius across, in
	whole pixels of the screen, so that no row is wider than the button) */
	float across = px * squeeze, rim = MAX(1, (int)(px + 0.5f));
	float radius = MAX(1, (int)(h * 0.5f * across + 0.5f)), w = 2.f * radius, middle;
	int lit, cap = n64_font_cap_height(font), several;
	unsigned long white;
	const char *letter = NULL;

	code &= 0xFF;
	lit = code & 15;
	several = (code & 0xF0) == N64_ICON_C && (lit & (lit - 1));
	if (code == N64_ICON_START)
		w += n64_text_width(font, "START") * squeeze / n64_icon_font_squeeze;
	else if ((code & 0xF0) == N64_ICON_DPAD)
		w = h * across;
	else if (code == N64_ICON_Z)
		/* (the trigger: upright, at least its letter and 3 lines beside it) */
		w = 2 * (int)(MAX(0.72f * h * px, n64_text_width(font, "Z") / n64_icon_font_squeeze + 3.5f * px) * 0.5f + 0.5f) *
			squeeze;
	else if (code == N64_ICON_L || code == N64_ICON_R)
		w = 2 * (int)(0.65f * h * px + 0.5f) * squeeze;
	if (!draw)
		return w;
	if (icon_ops)
	{
		unsigned long f = (unsigned long)(255.f * MAX(0.f, MIN(alpha, 1.f)));

		for (int i = 0; i < icon_entry_count; i++)
		{
			const struct icon_entry *e = &icon_entries[i];

			if (e->font == font && e->code == code && e->h == h && e->px == px && e->squeeze == squeeze && e->fade == f)
			{
				for (int k = e->first; k < e->first + e->count; k++)
				{
					const struct icon_op *op = &icon_ops[k];

					if (op->kind == 0)
						ink_raw(op->argb);
					else if (op->kind == 1)
						rdpq_fill_rectangle(x + op->x0, top + op->y0, x + op->x1, top + op->y1);
					else
						n64_text_draw_scaled(op->font, x + op->x0, top + op->y0, op->argb, op->text, op->scale);
				}
				return e->w;
			}
		}
		if (icon_entry_count < ICON_ENTRIES)
		{
			recording = 1;
			rec_x = x;
			rec_top = top;
			icon_entries[icon_entry_count] = (struct icon_entry){font, code, h, icon_op_count, 0, px, squeeze, w, f};
		}
	}
	middle = x + w * 0.5f;
	fade = (unsigned long)(255.f * MAX(0.f, MIN(alpha, 1.f)));
	white = (WHITE & 0xFFFFFFu) | fade << 24;
	if (code == N64_ICON_A || code == N64_ICON_B || code == N64_ICON_START)
		n64_icon_round(font, x, top, h, radius, code == N64_ICON_A ? "A" : code == N64_ICON_B ? "B" : "START",
			squeeze / n64_icon_font_squeeze, code == N64_ICON_A ? N64_ICON_A_COLOR : code == N64_ICON_B ? N64_ICON_B_COLOR :
			N64_ICON_START_COLOR, white);
	else if ((code & 0xF0) == N64_ICON_DPAD)
	{
		/* (the arms t lines thick, t and h even: the cross symmetric; a lit
		arm white with a darkened arrow pointing its way) */
		int t = (h * 2 / 5 + 1) & ~1, a = top + h / 2 - t / 2, b = a + t;
		float c = x + w * 0.5f, half = t * across * 0.5f, x1 = x + w;
		const float arms[4][4] = {{c - half + rim, top + 1, c + half - rim, a + 1}, {c - half + rim, b - 1, c + half - rim,
			top + h - 1}, {x + rim, a + 1, c - half + rim, b - 1}, {c + half - rim, a + 1, x1 - rim, b - 1}};

		ink(RIM);
		fill(c - half, top, c + half, top + h);
		fill(x, a, x1, b);
		ink(DARK);
		fill(c - half + rim, a + 1, c + half - rim, b - 1);
		for (int k = 0; k < 4; k++)
		{
			ink(lit & (1 << k) ? WHITE : DARK);
			fill(arms[k][0], (int)arms[k][1], arms[k][2], (int)arms[k][3]);
			if (lit & (1 << k))
			{
				ink(DARK);
				arm_arrow(arms[k], 1 << k);
			}
		}
	}
	else if (code == N64_ICON_STICK)
	{
		/* (the gate, its corners cut at 45 degrees; the stick's top a quarter
		of the button high either side of its middle) */
		ink(RIM);
		key(x, top, w, h, across, 0.f, 0.f, 0.f, 0.2929f * h);
		ink(DARK);
		key(x + rim, top + 1, w - 2 * rim, h - 2, across, 0.f, 0.f, 0.f, 0.2929f * (h - 2));
		ink(STICK_TOP);
		spot(middle, top + h * 0.5f, 0.25f * h, across, 1.f, 0.f);
	}
	else if (code >= N64_ICON_Z && code <= N64_ICON_R)
	{
		/* (L's top left corner round, R's top right: the shoulders' outer
		ends, the letter a little towards the square side) */
		float big = 0.6f * h, small = 0.12f * h, shift = code == N64_ICON_Z ? 0.f : 0.08f * h * across;
		float tl = code == N64_ICON_L ? big : small, tr = code == N64_ICON_R ? big : small;

		letter = code == N64_ICON_Z ? "Z" : code == N64_ICON_L ? "L" : "R";
		ink(RIM);
		key(x, top, w, h, across, tl, tr, small, 0.f);
		ink(DARK);
		key(x + rim, top + 1, w - 2 * rim, h - 2, across, MAX(0.f, tl - 1), MAX(0.f, tr - 1), MAX(0.f, small - 1), 0.f);
		draw_letter(font, x + (w - n64_text_width(font, letter) * squeeze / n64_icon_font_squeeze) * 0.5f +
			(code == N64_ICON_L ? shift : -shift), top + (h - cap) / 2 + cap, white, letter, squeeze / n64_icon_font_squeeze);
	}
	else if (several)
	{
		/* (several C buttons: the four, apart, the named ones lit; up and
		down whole lines over and under the middle, left and right as far
		either side in whole pixels, inside the button) */
		float r = 0.18f * h, off = (int)(0.3f * h + 0.5f), cy = top + h * 0.5f;
		float side = MIN((int)(off * px * squeeze + 0.5f), floorf(radius - (int)(r * across + 0.5f)));

		for (int pass = 0; pass < 2; pass++)
		{
			ink(pass ? C_YELLOW : C_UNLIT);
			if (!(lit & N64_ICON_UP) == !pass)
				spot(middle, cy - off, r, across, 1.f, 0.f);
			if (!(lit & N64_ICON_DOWN) == !pass)
				spot(middle, cy + off, r, across, 1.f, 0.f);
			if (!(lit & N64_ICON_LEFT) == !pass)
				spot(middle - side, cy, r, across, 1.f, 0.f);
			if (!(lit & N64_ICON_RIGHT) == !pass)
				spot(middle + side, cy, r, across, 1.f, 0.f);
		}
	}
	else if ((code & 0xF0) == N64_ICON_C)
	{
		/* (one C button, its arrow in it: half the button long, up and down
		from half its length over the middle to 0.4 of it under it, as wide
		as it is long) */
		float s = 0.5f * h, cy = top + h * 0.5f;

		n64_icon_round(font, x, top, h, radius, NULL, squeeze, C_YELLOW, 0);
		ink(C_ARROW);
		if (lit & (N64_ICON_UP | N64_ICON_DOWN))
			triangle(middle - s * 0.5f * across, (int)floorf(cy + (lit & N64_ICON_UP ? -0.5f : -0.4f) * s + 0.5f),
				middle + s * 0.5f * across, (int)floorf(cy + (lit & N64_ICON_UP ? 0.4f : 0.5f) * s + 0.5f), lit);
		else
			triangle(middle + (lit & N64_ICON_LEFT ? -0.5f : -0.4f) * s * across, (int)floorf(cy - s * 0.5f + 0.5f),
				middle + (lit & N64_ICON_LEFT ? 0.4f : 0.5f) * s * across, (int)floorf(cy + s * 0.5f + 0.5f), lit);
	}
	fade = 255;
	if (recording == 1)
	{
		icon_entries[icon_entry_count].count = icon_op_count - icon_entries[icon_entry_count].first;
		icon_entry_count++;
	}
	else if (recording == 2)
		icon_op_count = icon_entries[icon_entry_count].first;
	recording = 0;
	return w;
}

/* the buttons' names (as the controls name them: n64_fire_button_name,
the CONTROL STYLE page's; the menus' hints' LEFT/RIGHT, the D-pad's), each
with the byte drawn for it */
static const struct
{
	const char *name;
	unsigned char code;
} button_names[] = {
	{"LEFT/RIGHT", N64_ICON_DPAD | N64_ICON_LEFT | N64_ICON_RIGHT},
	{"LEFT, RIGHT", N64_ICON_DPAD | N64_ICON_LEFT | N64_ICON_RIGHT},
	{"C UP / DOWN", N64_ICON_C | N64_ICON_UP | N64_ICON_DOWN},
	{"C LEFT / RIGHT", N64_ICON_C | N64_ICON_LEFT | N64_ICON_RIGHT},
	{"C BUTTONS", N64_ICON_C | 15},
	{"C UP", N64_ICON_C | N64_ICON_UP},
	{"C DOWN", N64_ICON_C | N64_ICON_DOWN},
	{"C LEFT", N64_ICON_C | N64_ICON_LEFT},
	{"C RIGHT", N64_ICON_C | N64_ICON_RIGHT},
	{"D-PAD", N64_ICON_DPAD},
	{"D-UP", N64_ICON_DPAD | N64_ICON_UP},
	{"D-DOWN", N64_ICON_DPAD | N64_ICON_DOWN},
	{"D-LEFT", N64_ICON_DPAD | N64_ICON_LEFT},
	{"D-RIGHT", N64_ICON_DPAD | N64_ICON_RIGHT},
	{"STICK", N64_ICON_STICK},
	{"START", N64_ICON_START},
	{"A", N64_ICON_A},
	{"B", N64_ICON_B},
	{"Z", N64_ICON_Z},
	{"L", N64_ICON_L},
	{"R", N64_ICON_R},
};

ICONS_CODE const char *n64_icon_names(const char *text, char *out, int size)
{
	int n = 0;

	for (const char *at = text; *at && n < size - 1;)
	{
		int i, k = 0;

		/* (a name only as whole words: after the start, a space, / or (,
		and before the end, a space, /, ) or a comma) */
		if (at == text || at[-1] == ' ' || at[-1] == '/' || at[-1] == '(')
			for (i = 0; i < (int)(sizeof(button_names) / sizeof(button_names[0])); i++)
			{
				k = strlen(button_names[i].name);
				if (!strncmp(at, button_names[i].name, k) && (!at[k] || strchr(" /),", at[k])))
					break;
			}
		else
			i = (int)(sizeof(button_names) / sizeof(button_names[0]));
		if (i < (int)(sizeof(button_names) / sizeof(button_names[0])))
		{
			out[n++] = (char)button_names[i].code;
			at += k;
		}
		else
			out[n++] = *at++;
	}
	out[n] = 0;
	return out;
}

ICONS_CODE const char *n64_look_input_text(int port)
{
	int scheme = n64_controls_scheme(port);

	if (N64_SCHEME_IS_DUAL(scheme))
		return N64_SCHEME_DUAL_LEFT_AIMS(scheme) ? "LEFT " N64_TEXT_STICK : "RIGHT " N64_TEXT_STICK;
	switch (scheme)
	{
	case N64_SCHEME_GOLDENEYE:
	case N64_SCHEME_GOLDEN_STYLE: return N64_TEXT_C_UP_DOWN;
	case N64_SCHEME_NORTH: return N64_TEXT_C_BUTTONS;
	case N64_SCHEME_GAMECUBE: return "";
	default: return N64_TEXT_STICK;
	}
}
