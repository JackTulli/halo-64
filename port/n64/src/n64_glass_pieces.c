/*
N64_GLASS_PIECES.C

The pieces of a pane of glass that breaks, in the glass's module
(rom:/glass.dso, n64_glass.h). Halo makes them (breakable_surfaces.c); here
they fly, turn and are drawn. Their numbers and pictures are at the end of the
level's file (tools/n64/glass_pieces.py), and a level whose glass cannot break
has none.

They are display only: no random number of the game's, nothing that the game
asks for. A piece's place follows from the time since the pane broke, so a game
that pauses holds it still. As Halo's, it is gone where it meets the level:
each piece's way is looked ahead along, some of them each frame.

Halo's pieces face the eye and turn on the screen; these turn in space, each a
little folded along its middle, so that one of its halves shows when the other
is seen from its edge. A pane has a few ways of turning, which its pieces share.
The corners are made once a frame for all the views. The memory is taken as a
pane breaks and given back when its last piece is gone.
*/

#include <libdragon.h>
#include <malloc.h>
#include <math.h>
#include <string.h>

#include "n64.h"
#include "n64_glass.h"

/* (what runs in every frame that has pieces compiled for speed in the module's
-Os) */
#define HOT __attribute__((optimize("O2")))

/* a picture's texels a side, the pictures (two by two in one: I4);
glass_pieces.py SIDE, PICTURES */
#define PIECE_TEXELS 32
#define PIECE_PICTURES 4
#define PIECE_PICTURE_BYTES (2 * PIECE_TEXELS * PIECE_TEXELS)
/* the pieces that fly at once (Prisoner's two panes have 64 and 42 at the
most), the panes that they are of; the pieces that the RSP loads at once */
#define PIECES 128
#define PANES 4
#define PIECES_TOGETHER 16
/* a pane's ways of turning */
#define PIECE_TURNS 8
/* the game's */
#define PIECE_TICK (1.f / 30.f)
/* the heap that stays free besides them */
#define PIECES_MARGIN N64_HUD_SPARE_MARGIN
/* the level's vertices' units in one of Halo's */
#define PIECE_SCALE 64.f
/* the corners are summed in this much finer whole numbers (2 to the fourth) */
#define PIECE_FINER 4
/* how far its two halves are bent from a piece's middle plane: a corner's way
out of it over half the side (each half leans 26 degrees) */
#define PIECE_FOLD 0.35f
/* looking for the level in a piece's way: the seconds of one look, how far ahead
of the piece they stay; the looks that a pane has in any frame */
#define PIECE_WAY 0.35f
#define PIECE_AHEAD 0.25f
#define PIECE_WAYS 8
/* (source/effects/particles.c PARTICLE_SHARED_LIFESPAN: with more players the
part of a life over this is shared by them) */
#define PIECE_SHARED_LIFE 0.7f

/* the file's end, big endian as the N64 reads it: this, the colours, the
picture (glass_pieces.py HEAD) */
struct pieces_head
{
	char magic[4];
	uint16_t surfaces, spare;
	/* Halo's units a second a second; seconds; a piece's width over the view's
	height, and what is smaller is not drawn; half each picture's side over the
	piece's radius */
	float fall, life[2], fade, least, gone, half[PIECE_PICTURES];
};
_Static_assert(sizeof(struct pieces_head) == 48, "glass_pieces.py HEAD");

struct piece
{
	/* as the pane broke: its place and speed; how it lies on the pane, half its
	side over its radius long (the corners' finer units in one of Halo's) */
	float at[3], speed[3], cosine, sine;
	/* seconds: when it is gone, how far its way is known */
	float radius, life, known;
	uint8_t turn, picture; /* the picture: its number, mirrored across 4, up 8 */
	uint8_t meets; /* its life ends where it meets the level */
};
_Static_assert(sizeof(struct piece) == 48, "three lines of the cache");

/* a broken pane's */
struct pane_pieces
{
	long born; /* the game's ticks */
	unsigned long gone; /* the frame that found all of them gone; 0: some fly */
	uint32_t colour;
	int count, next, drawn;
	/* the middle and radius of those drawn, the level's units */
	float middle[3], radius;
	float age; /* (the last frame's) */
	/* the pane's own two directions; about what they turn with the pieces, and
	how fast (radians a second) */
	float across[3], up[3];
	struct { float axis[3], spin; } turns[PIECE_TURNS];
	int turned;
	T3DVertPacked *vertices; /* a frame's after the other's */
	struct piece pieces[];
};

static struct
{
	struct pieces_head *head;
	const uint32_t *colours;
	rspq_block_t *mode;
	struct pane_pieces *panes[PANES], *open;
	/* the open one's: where it goes, its room, the pieces that Halo made */
	int slot, room, made;
	unsigned long frame;
	uint32_t random;
	/* the last frame's eyes; their angles up; the height that fills a view at a
	distance of 1 */
	struct { float at[3], fov, high; } eyes[4];
	/* each picture's first and last place across and up (10.5; a texel's middle
	is at its whole number), mirrored too */
	int16_t places[PIECE_PICTURES * 4][4];
	int views;
} flying;

/* 0 to 1 (the module's own numbers: a pane that breaks changes none of the
game's) */
static float chance(void)
{
	flying.random ^= flying.random << 13;
	flying.random ^= flying.random >> 17;
	flying.random ^= flying.random << 5;
	return (flying.random >> 8) * (1.f / 16777216.f);
}

static void pane_free(struct pane_pieces **pane)
{
	if (*pane)
		free((*pane)->vertices);
	free(*pane);
	*pane = NULL;
}

void n64_glass_pieces_unload(void)
{
	for (int i = 0; i < PANES; i++)
		pane_free(&flying.panes[i]);
	pane_free(&flying.open);
	if (flying.mode)
		rspq_block_free(flying.mode);
	free(flying.head);
	memset(&flying, 0, sizeof(flying));
}

static rspq_block_t *record_mode(const uint8_t *texels)
{
	surface_t surface = surface_make_linear((void *)texels, FMT_I4, 2 * PIECE_TEXELS, 2 * PIECE_TEXELS);

	rspq_block_begin();
	rdpq_sync_pipe();
	rdpq_sync_tile();
	rdpq_sync_load();
	rdpq_mode_begin();
	rdpq_set_mode_standard();
	rdpq_mode_persp(true);
	rdpq_mode_filter(FILTER_BILINEAR);
	rdpq_mode_zbuf(true, false);
	rdpq_mode_blender(RDPQ_BLENDER_MULTIPLY);
	rdpq_mode_dithering(DITHER_SQUARE_SQUARE);
	/* (the shade's alpha: the view's fog) */
	rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, PRIM), (TEX0, 0, SHADE, 0)));
	rdpq_mode_end();
	rdpq_tex_upload(TILE0, &surface, NULL);
	t3d_state_set_drawflags(T3D_FLAG_DEPTH | T3D_FLAG_SHADED | T3D_FLAG_TEXTURED);
	return rspq_block_end();
}

/* the open file's end, where its shapes end; a file without one, or no room:
a pane that breaks is gone at once */
void n64_glass_pieces_load(FILE *file)
{
	struct pieces_head head;
	unsigned long rest, size;

	if (fread(&head, 1, sizeof(head), file) != sizeof(head) || memcmp(head.magic, "H64P", 4))
		return;
	/* (the picture at a multiple of 16) */
	rest = (head.surfaces * sizeof(uint32_t) + 15) & ~15UL;
	size = sizeof(head) + rest + PIECE_PICTURE_BYTES;
	flying.head = memalign(16, size);
	if (!flying.head)
		return;
	*flying.head = head;
	flying.colours = (const uint32_t *)(flying.head + 1);
	if (fread(flying.head + 1, sizeof(uint32_t), head.surfaces, file) != head.surfaces ||
		fread((uint8_t *)(flying.head + 1) + rest, 1, PIECE_PICTURE_BYTES, file) != PIECE_PICTURE_BYTES)
	{
		n64_glass_pieces_unload();
		return;
	}
	data_cache_hit_writeback_invalidate(flying.head, size);
	flying.mode = record_mode((const uint8_t *)(flying.head + 1) + rest);
	flying.random = 0x9E3779B9;
	flying.views = 1;
	for (int i = 0; i < PIECE_PICTURES * 4; i++)
		for (int k = 0; k < 2; k++)
		{
			int mirrored = i >> (2 + k) & 1, first = PIECE_TEXELS * (k ? i >> 1 & 1 : i & 1);

			flying.places[i][2 * k + mirrored] = (int16_t)(first * 32);
			flying.places[i][2 * k + !mirrored] = (int16_t)((first + PIECE_TEXELS - 1) * 32);
		}
}

/* ---------- a pane breaks (n64.h struct n64_glass_break) */

int n64_glass_pieces_begin(int surface)
{
	unsigned long size;
	int room = PIECES, slot = -1;

	if (!flying.head || flying.open || surface < 0 || surface >= flying.head->surfaces)
		return 0;
	for (int i = 0; i < PANES; i++)
	{
		if (!flying.panes[i])
			slot = i;
		else if (!flying.panes[i]->gone)
			room -= flying.panes[i]->count;
	}
	if (slot < 0 || room <= 0)
		return 0;
	size = sizeof(struct pane_pieces) + room * sizeof(struct piece);
	if (n64_heap_free() < size + room * 2 * sizeof(T3DVertPacked) * N64_GLASS_FRAMES + PIECES_MARGIN)
		return 0;
	flying.open = malloc(size);
	if (!flying.open)
		return 0;
	memset(flying.open, 0, sizeof(*flying.open));
	flying.open->colour = flying.colours[surface];
	flying.open->born = n64_glass_time();
	flying.slot = slot;
	flying.room = room;
	flying.made = 0;
	return 1;
}

static void cross(float out[3], const float a[3], const float b[3])
{
	out[0] = a[1] * b[2] - a[2] * b[1];
	out[1] = a[2] * b[0] - a[0] * b[2];
	out[2] = a[0] * b[1] - a[1] * b[0];
}

static void unit(float v[3])
{
	float length = sqrtf(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);

	length = length > 1e-6f ? 1.f / length : 0.f;
	for (int k = 0; k < 3; k++)
		v[k] *= length;
}

void n64_glass_pieces_add(const float position[3], const float velocity[3], const float normal[3], float turned, float spin,
	float radius)
{
	const struct pieces_head *head = flying.head;
	struct pane_pieces *pane = flying.open;
	struct piece *piece;
	float half, c, s;
	int at = pane->count;

	if (!flying.made)
	{
		const float steep[3] = {fabsf(normal[2]) > 0.9f, 0.f, fabsf(normal[2]) <= 0.9f};

		/* (the first face's: a bent pane's others lie almost so) */
		cross(pane->across, normal, steep);
		unit(pane->across);
		cross(pane->up, normal, pane->across);
	}
	/* (the first pieces' spins are the pane's) */
	if (flying.made < PIECE_TURNS)
	{
		for (int k = 0; k < 3; k++)
			pane->turns[flying.made].axis[k] = 2.f * chance() - 1.f;
		unit(pane->turns[flying.made].axis);
		pane->turns[flying.made].spin = spin;
		pane->turned++;
	}
	/* (more than there is room for: a choice by chance, every piece alike, so
	that what is left comes from the whole pane) */
	flying.made++;
	if (at == flying.room)
	{
		at = (int)(chance() * flying.made);
		if (at >= flying.room)
			return;
	}
	else
		pane->count++;
	piece = &pane->pieces[at];
	memcpy(piece->at, position, sizeof(piece->at));
	memcpy(piece->speed, velocity, sizeof(piece->speed));
	piece->turn = (uint8_t)((flying.made - 1) % PIECE_TURNS);
	piece->picture = (uint8_t)(chance() * (PIECE_PICTURES * 4));
	half = head->half[piece->picture % PIECE_PICTURES] * (PIECE_SCALE * (1 << PIECE_FINER));
	fm_sincosf(turned, &s, &c);
	piece->cosine = c * half;
	piece->sine = s * half;
	piece->radius = radius;
	piece->known = 0.f;
	piece->meets = 0;
	piece->life = head->life[0] + (head->life[1] - head->life[0]) * chance();
	if (piece->life > PIECE_SHARED_LIFE)
		piece->life = (piece->life - PIECE_SHARED_LIFE) / flying.views + PIECE_SHARED_LIFE;
}

void n64_glass_pieces_end(void)
{
	struct pane_pieces *pane = flying.open;
	void *fits;

	if (!pane)
		return;
	if (pane->count)
	{
		fits = realloc(pane, sizeof(*pane) + pane->count * sizeof(struct piece));
		if (fits)
			flying.open = pane = fits;
		pane->vertices = memalign(16, pane->count * 2 * sizeof(T3DVertPacked) * N64_GLASS_FRAMES);
	}
	if (!pane->vertices)
	{
		pane_free(&flying.open);
		return;
	}
	flying.panes[flying.slot] = pane;
	flying.open = NULL;
}

/* ---------- a frame */

static inline void piece_place(const struct piece *piece, float fall, float age, float out[3])
{
	for (int k = 0; k < 3; k++)
		out[k] = piece->at[k] + piece->speed[k] * age;
	/* (as Halo's ticks sum it: the speed falls first, then the place) */
	out[2] -= 0.5f * fall * age * (age + PIECE_TICK);
}

/* the level in the pieces' ways: a piece is gone where it meets it. A quarter of
the pane's pieces a frame, or half as many again as the time since the last
frame asks for, so that a piece whose known way ends in four frames is looked
for in time; others only while few are */
static void pane_ways(struct pane_pieces *pane, float age)
{
	const float fall = flying.head->fall, passed = age - pane->age, soon = age + 4.f * passed, asked = passed * (1.5f / PIECE_WAY);
	int most = (int)(pane->count * (asked > 0.25f ? asked : 0.25f)) + 1;

	pane->age = age;
	for (int looked = 0, ways = 0; looked < pane->count && (ways < most || ways < PIECE_WAYS); looked++)
	{
		struct piece *piece = &pane->pieces[pane->next];
		float from[3], step[3], share;

		pane->next = pane->next + 1 < pane->count ? pane->next + 1 : 0;
		if (piece->known >= piece->life || piece->known > (ways < PIECE_WAYS && soon < age + PIECE_AHEAD ? age + PIECE_AHEAD : soon))
			continue;
		ways++;
		piece_place(piece, fall, piece->known, from);
		piece_place(piece, fall, piece->known + PIECE_WAY, step);
		for (int k = 0; k < 3; k++)
			step[k] -= from[k];
		share = n64_glass_way(from, step);
		if (share < 1.f && piece->life > piece->known + PIECE_WAY * share)
		{
			piece->life = piece->known + PIECE_WAY * share;
			piece->meets = 1;
		}
		piece->known += PIECE_WAY;
	}
}

static void turn(float out[3], const float v[3], const float axis[3], float c, float s)
{
	float along = (v[0] * axis[0] + v[1] * axis[1] + v[2] * axis[2]) * (1.f - c);

	out[0] = v[0] * c + (axis[1] * v[2] - axis[2] * v[1]) * s + axis[0] * along;
	out[1] = v[1] * c + (axis[2] * v[0] - axis[0] * v[2]) * s + axis[1] * along;
	out[2] = v[2] * c + (axis[0] * v[1] - axis[1] * v[0]) * s + axis[2] * along;
}

/* the corners of a pane's pieces for this frame; 0: all are gone */
static HOT int pane_corners(struct pane_pieces *pane, float age, unsigned long frame)
{
	const struct pieces_head *head = flying.head;
	T3DVertPacked *first = &pane->vertices[pane->count * 2 * (frame % N64_GLASS_FRAMES)], *to = first;
	struct { float across[3], up[3], out[3]; } turned[PIECE_TURNS];
	const int fine = 1 << PIECE_FINER;
	int low[3] = {INT32_MAX, INT32_MAX, INT32_MAX}, high[3] = {INT32_MIN, INT32_MIN, INT32_MIN}, left = 0;

	for (int i = 0; i < pane->turned; i++)
	{
		float c, s;

		fm_sincosf(pane->turns[i].spin * age, &s, &c);
		turn(turned[i].across, pane->across, pane->turns[i].axis, c, s);
		turn(turned[i].up, pane->up, pane->turns[i].axis, c, s);
		cross(turned[i].out, turned[i].across, turned[i].up);
	}
	pane->drawn = 0;
	for (int i = 0; i < pane->count; i++)
	{
		const struct piece *piece = &pane->pieces[i];
		const float *across = turned[piece->turn].across, *up = turned[piece->turn].up, *out = turned[piece->turn].out;
		const int16_t *places = flying.places[piece->picture];
		float place[3], far = 1e30f, radius = piece->radius, c, s, o;

		if (age >= piece->life)
			continue;
		left++;
		piece_place(piece, head->fall, age, place);
		/* (its size follows the eye that sees it largest) */
		for (int v = 0; v < flying.views; v++)
		{
			const float *eye = flying.eyes[v].at;
			float d[3] = {place[0] - eye[0], place[1] - eye[1], place[2] - eye[2]};
			float high = (d[0] * d[0] + d[1] * d[1] + d[2] * d[2]) * flying.eyes[v].high * flying.eyes[v].high;

			if (high < far)
				far = high;
		}
		far = sqrtf(far) * 0.5f;
		if (radius < far * head->gone)
			continue;
		if (radius < far * head->least)
			radius = far * head->least;
		/* (Halo's fades in its last moments; the fog has the corners' alpha) */
		if (!piece->meets && piece->life - age < head->fade)
			radius *= (piece->life - age) / head->fade;
		c = piece->cosine * radius;
		s = piece->sine * radius;
		o = head->half[piece->picture % PIECE_PICTURES] * (PIECE_SCALE * (1 << PIECE_FINER) * PIECE_FOLD) * radius;
		for (int k = 0; k < 3; k++)
		{
			int middle = (int)(place[k] * (PIECE_SCALE * (1 << PIECE_FINER))) + fine / 2;
			int a = (int)(across[k] * c + up[k] * s), u = (int)(up[k] * c - across[k] * s), bent = (int)(out[k] * o);

			/* (the fold: from the second corner to the third) */
			to[0].posA[k] = (int16_t)((middle - a + u + bent) >> PIECE_FINER);
			to[0].posB[k] = (int16_t)((middle + a + u - bent) >> PIECE_FINER);
			to[1].posA[k] = (int16_t)((middle - a - u - bent) >> PIECE_FINER);
			to[1].posB[k] = (int16_t)((middle + a - u + bent) >> PIECE_FINER);
			low[k] = middle < low[k] ? middle : low[k];
			high[k] = middle > high[k] ? middle : high[k];
		}
		for (int row = 0; row < 2; row++)
		{
			to[row].normA = to[row].normB = 0;
			to[row].rgbaA = to[row].rgbaB = 0xFFFFFFFF;
			to[row].stA[0] = places[0];
			to[row].stB[0] = places[1];
			to[row].stA[1] = to[row].stB[1] = places[2 + row];
		}
		to += 2;
		pane->drawn++;
	}
	if (pane->drawn)
	{
		float most = 0.f;

		data_cache_hit_writeback(first, (to - first) * sizeof(T3DVertPacked));
		for (int k = 0; k < 3; k++)
		{
			float side = high[k] - low[k];

			pane->middle[k] = (low[k] + high[k]) * (0.5f / fine);
			most += side * side;
		}
		/* (a piece's own size besides: generous) */
		pane->radius = sqrtf(most) * (0.5f / fine) + PIECE_SCALE;
	}
	return left;
}

/* a frame's first view: the pieces' new places; the memory of a pane whose
pieces are gone given back once the RSP has drawn them */
static void pieces_frame(unsigned long frame)
{
	long now = n64_glass_time();

	for (int v = 0; v < flying.views; v++)
	{
		float s, c;

		fm_sincosf(flying.eyes[v].fov * 0.5f, &s, &c);
		flying.eyes[v].high = 2.f * s / c;
	}
	for (int i = 0; i < PANES; i++)
	{
		struct pane_pieces *pane = flying.panes[i];
		float age;

		if (!pane)
			continue;
		if (pane->gone)
		{
			if (frame - pane->gone > N64_GLASS_FRAMES)
				pane_free(&flying.panes[i]);
			continue;
		}
		age = (now - pane->born) * PIECE_TICK;
		/* (before it broke: another game) */
		if (age < 0.f || !pane_corners(pane, age, frame))
		{
			pane->drawn = 0;
			pane->gone = frame ? frame : 1;
			continue;
		}
		pane_ways(pane, age);
	}
}

void n64_glass_pieces_draw(const struct n64_glass_view *view)
{
	int which = view->view - 1, set = 0, any = 0;

	if (!flying.head || which < 0 || which >= 4)
		return;
	/* (kept though nothing flies: the first corners of a pane's pieces are made
	before the frame's other views are known) */
	for (int k = 0; k < 3; k++)
		flying.eyes[which].at[k] = view->eye[k] * (1.f / PIECE_SCALE);
	flying.eyes[which].fov = view->fov;
	flying.views = view->views < 4 ? view->views : 4;
	for (int i = 0; i < PANES; i++)
		any |= flying.panes[i] != NULL;
	if (!any)
		return;
	if (flying.frame != view->frame)
	{
		flying.frame = view->frame;
		pieces_frame(view->frame);
	}
	for (int i = 0; i < PANES; i++)
	{
		const struct pane_pieces *pane = flying.panes[i];
		const T3DVertPacked *corners;

		if (!pane || !pane->drawn || !t3d_frustum_vs_sphere(view->frustum, (const T3DVec3 *)pane->middle, pane->radius))
			continue;
		corners = &pane->vertices[pane->count * 2 * (view->frame % N64_GLASS_FRAMES)];
		if (!set)
			rspq_block_run(flying.mode);
		else
			rdpq_sync_pipe();
		set = 1;
		rdpq_set_prim_color(color_from_packed32(pane->colour));
		for (int k = 0; k < pane->drawn; k += PIECES_TOGETHER)
		{
			int count = pane->drawn - k < PIECES_TOGETHER ? pane->drawn - k : PIECES_TOGETHER;

			t3d_vert_load(&corners[2 * k], 0, 4 * count);
			t3d_quad_draw_unindexed(0, count);
			t3d_tri_sync();
		}
	}
	if (set)
		n64_render_forget_modes();
}
