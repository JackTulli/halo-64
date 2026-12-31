/* Private-data-free host test of a painted sky's file checks and of its
   windows' boxes.
   cc -std=gnu99 -Wall -Iport/n64/src tests/test_n64_painted_sky.c -lm -o test-painted-sky */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "n64_painted_sky.h"

/* a file made in this machine's byte order: windows square openings, one
piece of four corners, one 16x4 texture */
static struct
{
	struct painted_header header;
	uint32_t pad;
	struct painted_piece piece, second;
	struct painted_texture texture;
	struct painted_window windows[12];
	float corners[17 * 4 * 3];
	uint16_t numbers[64 + 16];
	uint8_t vertices[64];
	uint16_t indices[8];
	uint8_t texels[4160];
} sky __attribute__((aligned(16)));

static void make(int windows)
{
	uint8_t *start = (uint8_t *)&sky;
	const uint16_t strip[4] = {0, 1, 2, 3};

	memset(&sky, 0, sizeof(sky));
	memcpy(sky.header.magic, "H64K", 4);
	sky.header.version = 5;
	sky.header.piece_count = sky.header.texture_count = 1;
	sky.header.window_count = windows;
	sky.header.corner_count = windows * 4;
	sky.header.number_count = 64 + 16;
	sky.header.pieces = (uint8_t *)&sky.piece - start;
	sky.header.textures = (uint8_t *)&sky.texture - start;
	sky.header.windows = (uint8_t *)sky.windows - start;
	sky.header.corners = (uint8_t *)sky.corners - start;
	sky.header.numbers = (uint8_t *)sky.numbers - start;
	sky.header.vertices = (uint8_t *)sky.vertices - start;
	sky.header.indices = (uint8_t *)sky.indices - start;
	sky.header.texels = (uint8_t *)sky.texels - start;
	sky.header.vertex_bytes = sizeof(sky.vertices);
	sky.header.index_bytes = sizeof(sky.indices);
	sky.header.cover[3] = 2.f;
	sky.piece.cone[0] = sky.piece.cone[3] = 1.f;
	sky.piece.vertex_count = sky.piece.index_count = 4;
	sky.piece.outline_count = 4;
	sky.second = sky.piece;
	sky.second.indices = sizeof(strip);
	memcpy(sky.indices, strip, sizeof(strip));
	memcpy(sky.indices + 4, strip, sizeof(strip));
	sky.texture.stride = 8;
	sky.texture.width = 16;
	sky.texture.height = 4;
	sky.texture.picture = 255;
	/* (the windows' corners, then their clusters) */
	for (int i = 0; i < 64 + 16; i++)
		sky.numbers[i] = i < 64 ? i : i - 64;
}

/* window i: a square 2 a side about (x, y, z), across the x axis, seen from
smaller x */
static void square(int i, float x, float y, float z)
{
	const float side[4][2] = {{-1, -1}, {1, -1}, {1, 1}, {-1, 1}};
	struct painted_window *w = &sky.windows[i];

	w->plane[0] = -1.f;
	w->plane[3] = -x;
	w->bent = 0.001f;
	w->corner = i * 4;
	w->corner_count = 4;
	w->owner = 64 + i;
	w->owner_count = 1;
	for (int k = 0; k < 4; k++)
	{
		float *c = &sky.corners[(i * 4 + k) * 3];

		c[0] = x, c[1] = y + side[k][0], c[2] = z + side[k][1];
	}
}

/* from the origin along x: y to the left, 90 degrees across a 320x240 view */
static struct painted_view ahead(void)
{
	struct painted_view v = {.right = {0, -1, 0}, .up = {0, 0, 1}, .forward = {1, 0, 0}, .scale_x = 160.f,
		.scale_y = 160.f, .x1 = 320, .y1 = 240};

	return v;
}

#define TURN 6.2831853f

/* as ahead, the view of one of 1 to 4 players (of 3: the first, as wide as
the screen): FIELD OF VIEW's degrees, WIDESCREEN, and the camera's own angle:
70, less with a zoom, at most 90 (source/main/main.c, set_window_camera_
values; source/camera/observer.c) */
static struct painted_view screen(int players, int degrees, int wide, float camera)
{
	struct painted_view v = ahead();
	float upright = 0.75f * tanf(degrees * TURN / 720.f) / tanf(70 * TURN / 720.f) * tanf(camera * TURN / 720.f);

	if (players == 2)
		upright *= 0.85f;
	v.x1 = players == 4 ? 160 : 320;
	v.y1 = players == 1 ? 240 : 120;
	v.scale_y = v.y1 * 0.5f / upright;
	v.scale_x = wide ? v.scale_y * 0.75f : v.scale_y;
	return v;
}

/* FIELD OF VIEW 60 to 110 in steps of 5; a first person's angle, two zooms',
and the camera's limit */
#define FOR_EACH_SCREEN(v) \
	for (int players = 1; players <= 4; players++) \
		for (int degrees = 60; degrees <= 110; degrees += 5) \
			for (int wide = 0; wide < 2; wide++) \
				for (int camera = 0; camera < 4; camera++) \
					for (struct painted_view v = screen(players, degrees, wide, (const float[]){70, 35, 8.75f, 90}[camera]), \
						*once = &v; once; once = NULL)

/* how far a ray in a view's corner goes as it goes forward by 1 */
static float corner_ray(const struct painted_view *v)
{
	float across = v->x1 * 0.5f / v->scale_x, upright = v->y1 * 0.5f / v->scale_y;

	return sqrtf(1.f + across * across + upright * upright);
}

/* the view turned about its eye until the ray x, y of its corner (-1 to 1 from
its middle to its sides) goes along d, and about d by turn */
static void aim(struct painted_view *v, float x, float y, const float d[3], float turn)
{
	float ray[3] = {1.f, x * v->x1 * 0.5f / v->scale_x, y * v->y1 * 0.5f / v->scale_y}, n = 1.f / sqrtf(painted_dot(ray, ray));
	float *own[3] = {v->forward, v->right, v->up}, side[2][3], across = 1.f / sqrtf(d[0] * d[0] + d[1] * d[1]);
	const float level[3] = {-d[1] * across, d[0] * across, 0.f};
	const float over[3] = {-d[2] * level[1], d[2] * level[0], (d[0] * d[0] + d[1] * d[1]) * across};

	for (int k = 0; k < 3; k++)
	{
		ray[k] *= n;
		side[0][k] = cosf(turn) * level[k] + sinf(turn) * over[k];
		side[1][k] = cosf(turn) * over[k] - sinf(turn) * level[k];
	}
	/* (three unit vectors at right angles that make d of the ray's parts) */
	for (int k = 0; k < 3; k++)
	{
		float past = ray[1] * side[0][k] + ray[2] * side[1][k];

		own[0][k] = ray[0] * d[k] + past;
		for (int i = 1; i < 3; i++)
			own[i][k] = ray[i] * d[k] - side[i - 1][k] + ray[i] / (1.f + ray[0]) * past;
	}
}

#define RANDOM(low, high) ((low) + ((high) - (low)) * (rand() / (float)RAND_MAX))

/* (as the renderer asks: a room's windows, or an open map under its skyline) */
static int boxes_under(const struct painted_view *v, const struct painted_skyline *line, struct painted_box *boxes)
{
	return sky.header.window_count ? painted_sky_boxes(&sky.header, v, boxes) : painted_open_box(line, v, boxes);
}

static int boxes_of(const struct painted_view *v, struct painted_box *boxes)
{
	assert(painted_sky_check(&sky, sizeof(sky)) == &sky.header);
	return boxes_under(v, NULL, boxes);
}

static void test_check(void)
{
	make(1);
	square(0, 10, 0, 0);
	assert(painted_sky_check(&sky, sizeof(sky)) == &sky.header);
	/* (the loader tells it from a space map's by the version's two bytes) */
	{
		uint8_t file[6] = {'H', '6', '4', 'K', sky.header.version >> 8, sky.header.version & 0xFF};

		assert(painted_sky_file(file));
		file[4] = 0, file[5] = 2;
		assert(!painted_sky_file(file));
	}
#define BAD(field, value) do { \
		make(1); square(0, 10, 0, 0); field = value; assert(!painted_sky_check(&sky, sizeof(sky))); } while (0)
	BAD(sky.header.magic[0], 'X');
	BAD(sky.header.version, 4);
	BAD(sky.header.piece_count, 0);
	BAD(sky.header.piece_count, 0xFFFF);
	BAD(sky.header.pieces, 8);
	BAD(sky.header.pieces, 0xFFFFFFF0u);
	BAD(sky.header.texture_count, 0xFFFF);
	BAD(sky.header.window_count, 0xFFFF);
	BAD(sky.header.corner_count, 0xFFFF);
	BAD(sky.header.corner_count, 3);
	BAD(sky.header.number_count, 0);
	BAD(sky.header.texels, sizeof(sky) + 16);
	BAD(sky.header.vertex_bytes, 0xFFFFFFFFu);
	BAD(sky.header.vertex_bytes, 32);
	BAD(sky.header.index_bytes, 6);
	/* (the indices are changed in place: on nothing else) */
	BAD(sky.header.indices, sky.header.numbers);
	BAD(sky.header.numbers, sky.header.corners);
	BAD(sky.header.texels, sky.header.indices);
	BAD(sky.piece.texture, 1);
	BAD(sky.piece.texture, -2);
	BAD(sky.piece.vertex_count, 71);
	BAD(sky.piece.vertex_count, 3);
	BAD(sky.piece.outline_count, 5);
	BAD(sky.piece.outline_count, 2);
	BAD(sky.piece.vertices, 16);
	BAD(sky.piece.vertices, 0xFFFFFFE0u);
	BAD(sky.piece.indices, 4);
	BAD(sky.piece.indices, 0xFFFFFFF8u);
	BAD(sky.piece.index_count, 9);
	BAD(sky.piece.index_count, 2);
	BAD(sky.piece.index_count, 0);
	BAD(sky.indices[3], 0x0004);
	/* (a strip started by the last index, or by the first: there is one) */
	BAD(sky.indices[3], 0x8003);
	BAD(sky.indices[0], 0x8000);
	BAD(sky.texture.width, 0);
	BAD(sky.texture.width, 18);
	BAD(sky.texture.first, 1);
	BAD(sky.texture.first, 2);
	BAD(sky.texture.stride, 12);
	BAD(sky.texture.height, 521);
	/* (in the file, more than the texture memory) */
	BAD(sky.texture.height, 513);
	BAD(sky.texture.height, 0xFFFF);
	BAD(sky.texture.texels, 4136);
	BAD(sky.texture.texels, 0xFFFFFFF8u);
	BAD(sky.windows[0].corner_count, 2);
	BAD(sky.windows[0].corner, 1);
	BAD(sky.windows[0].corner, 64 + 16 - 3);
	BAD(sky.windows[0].owner, 64 + 16);
	BAD(sky.numbers[1], 4);
	/* (a corner farther before its window's plane than it says) */
	BAD(sky.corners[0], 9.75f);
	BAD(sky.corners[0], NAN);
	BAD(sky.windows[0].bent, -0.001f);
	BAD(sky.windows[0].bent, NAN);
	/* (the stars' tile repeats: a square, a power of two a side) */
	BAD(sky.texture.picture, 0);
	make(1), square(0, 10, 0, 0);
	sky.texture.picture = 0, sky.texture.height = 16;
	assert(painted_sky_check(&sky, sizeof(sky)) == &sky.header);
	sky.texture.width = sky.texture.height = 12;
	assert(!painted_sky_check(&sky, sizeof(sky)));
#undef BAD
	/* (a good piece, but on the header's last bytes) */
	make(1);
	square(0, 10, 0, 0);
	sky.header.pieces = 64;
	memmove((uint8_t *)&sky + 64, &sky.piece, sizeof(sky.piece));
	assert(!painted_sky_check(&sky, sizeof(sky)));
	/* (two pieces: the second's indices past the first's) */
	make(1);
	square(0, 10, 0, 0);
	sky.header.piece_count = 2;
	assert(painted_sky_check(&sky, sizeof(sky)) == &sky.header);
	sky.second.indices = 0;
	assert(!painted_sky_check(&sky, sizeof(sky)));
	/* (strips of three indices or more, to the last) */
	{
		static const struct { uint16_t count, index[8], good; } strips[] = {
			{6, {0, 1, 2, 0x8001, 2, 3}, 1}, {7, {0, 1, 2, 3, 0x8001, 2, 3}, 1}, {5, {0, 1, 2, 0x8001, 2}, 0},
			{5, {0, 1, 0x8001, 2, 3}, 0}, {8, {0, 1, 2, 0x8001, 2, 0x8003, 0, 1}, 0}, {7, {0, 1, 2, 0x8001, 2, 3, 0x8000}, 0},
		};

		for (unsigned i = 0; i < sizeof(strips) / sizeof(strips[0]); i++)
		{
			make(1);
			square(0, 10, 0, 0);
			sky.piece.index_count = strips[i].count;
			memcpy(sky.indices, strips[i].index, sizeof(sky.indices));
			assert(!painted_sky_check(&sky, sizeof(sky)) == !strips[i].good);
		}
	}
	/* (columns to the last a tile may have, and past it) */
	make(1);
	square(0, 10, 0, 0);
	sky.texture.stride = 520;
	sky.texture.height = 1;
	sky.texture.first = 1008;
	assert(painted_sky_check(&sky, sizeof(sky)) == &sky.header);
	sky.texture.first = 1024;
	assert(!painted_sky_check(&sky, sizeof(sky)));
	/* (as many corners as a view's places hold) */
	make(12);
	for (int i = 0; i < 12; i++)
		square(i, 10, 0, 0);
	sky.header.corner_count = PAINTED_CORNERS;
	assert(painted_sky_check(&sky, sizeof(sky)) == &sky.header);
	sky.header.corner_count = PAINTED_CORNERS + 1;
	assert(!painted_sky_check(&sky, sizeof(sky)));
}

/* a texel as the RDP reads it: the part loaded into TMEM, then the tile's
column of a corner's texel number */
static void test_tile(void)
{
	static const uint16_t parts[][2] = {{0, 136}, {128, 136}, {256, 136}, {384, 136}, {0, 64}, {2, 30}};
	uint8_t texels[48 * 264], tmem[PAINTED_TMEM];

	for (unsigned i = 0; i < sizeof(texels); i++)
		texels[i] = (uint8_t)(i * 167 + (i >> 8) * 59);
	for (unsigned p = 0; p < sizeof(parts) / sizeof(parts[0]); p++)
	{
		struct painted_texture t = {.stride = 264, .height = 48, .first = parts[p][0], .width = parts[p][1]};
		struct painted_tile tile = painted_texture_tile(&t);

		assert(!(tile.pitch & 7) && tile.pitch * t.height <= PAINTED_TMEM);
		assert(tile.load_end - tile.load_first <= tile.pitch && tile.load_end <= t.stride);
		memset(tmem, 0, sizeof(tmem));
		for (int y = 0; y < t.height; y++)
			memcpy(tmem + y * tile.pitch, texels + y * t.stride + tile.load_first, tile.load_end - tile.load_first);
		for (int y = 0; y < t.height; y++)
		{
			for (int s = t.first; s < t.first + t.width; s++)
			{
				/* (a tile holds its columns between its ends) */
				int column = (s < tile.first ? tile.first : s >= tile.end ? tile.end - 1 : s) - tile.first;
				uint8_t drawn = tmem[y * tile.pitch + column / 2], file = texels[y * t.stride + s / 2];

				assert((column & 1 ? drawn & 15 : drawn >> 4) == (s & 1 ? file & 15 : file >> 4));
			}
		}
	}
}

static void test_boxes(void)
{
	struct painted_view v = ahead();
	struct painted_box b[PAINTED_BOXES];
	unsigned long clusters[1] = {0};

	/* ten units ahead: 16 pixels each way, and the margin */
	make(1);
	square(0, 10, 0, 0);
	assert(boxes_of(&v, b) == 1);
	assert(b[0].x0 == 142 && b[0].x1 == 178 && b[0].y0 == 102 && b[0].y1 == 138);
	/* above the view's middle, and to its left */
	square(0, 10, 3, 4);
	assert(boxes_of(&v, b) == 1);
	assert(b[0].x0 == 94 && b[0].x1 == 130 && b[0].y0 == 38 && b[0].y1 == 74);
	square(0, 10, 0, 0);
	/* a view in the picture's corner, its pixels half as wide */
	v.x0 = 160, v.y0 = 120, v.x1 = 240, v.scale_x = 40.f, v.scale_y = 80.f;
	assert(boxes_of(&v, b) == 1);
	assert(b[0].x0 == 194 && b[0].x1 == 206 && b[0].y0 == 170 && b[0].y1 == 190);
	v = ahead();
	/* its clusters not in view, one in view, none kept, a number past the
	set */
	v.clusters = clusters;
	v.cluster_count = 8;
	assert(boxes_of(&v, b) == 0);
	clusters[0] = 1;
	assert(boxes_of(&v, b) == 1);
	clusters[0] = 0;
	sky.windows[0].owner_count = 0;
	assert(boxes_of(&v, b) == 1);
	sky.windows[0].owner = 64 + 9;
	sky.windows[0].owner_count = 1;
	assert(boxes_of(&v, b) == 1);
	v = ahead();
	/* far off (past any fog: Halo's sky has none), at its back, behind the
	eye, beside the view */
	square(0, 1000, 0, 0);
	assert(boxes_of(&v, b) == 1);
	square(0, 10, 0, 0);
	v.eye[0] = 11.f;
	assert(boxes_of(&v, b) == 0);
	v.forward[0] = -1.f, v.right[1] = 1.f;
	assert(boxes_of(&v, b) == 0);
	square(0, -5, 0, 0);
	sky.windows[0].plane[0] = 1.f, sky.windows[0].plane[3] = -5.f;
	v = ahead();
	assert(boxes_of(&v, b) == 0);
	square(0, 10, 30, 0);
	assert(boxes_of(&v, b) == 0);
	/* across the near plane: to the view's side */
	make(1);
	square(0, 10, 0, 0);
	sky.corners[0] = sky.corners[9] = -10.f;
	sky.corners[1] = sky.corners[4] = sky.corners[7] = sky.corners[10] = 5.f;
	sky.corners[2] = sky.corners[5] = -1.f, sky.corners[8] = sky.corners[11] = 1.f;
	sky.windows[0].plane[0] = 0.f, sky.windows[0].plane[1] = -1.f, sky.windows[0].plane[3] = -5.f;
	assert(boxes_of(&v, b) == 1 && b[0].x0 == 0 && b[0].x1 > 130 && b[0].x1 < 150 && b[0].y0 == 0 && b[0].y1 == 240);
	/* (one above the eye does not reach the view's foot, one below it not its
	top) */
	for (int k = 0; k < 4; k++)
		sky.corners[k * 3 + 2] += 3.f;
	assert(boxes_of(&v, b) == 1 && b[0].y0 == 0 && b[0].y1 < 240);
	for (int k = 0; k < 4; k++)
		sky.corners[k * 3 + 2] -= 6.f;
	assert(boxes_of(&v, b) == 1 && b[0].y0 > 0 && b[0].y1 == 240);
	/* its foot rises toward the eye: the box ends where the near plane cuts
	it */
	sky.corners[2] = 0.4849f, sky.corners[5] = -0.5f, sky.corners[8] = sky.corners[11] = 1.f;
	assert(boxes_of(&v, b) == 1 && b[0].y0 == 0 && b[0].y1 > 190 && b[0].y1 < 215);
	/* from behind the eye to before it, but past the view's side (its near
	edge's grain is not the whole window's) */
	for (int k = 0; k < 4; k++)
		sky.corners[k * 3] = k == 0 || k == 3 ? -10.f : 4.f, sky.corners[k * 3 + 1] = 5.f;
	assert(boxes_of(&v, b) == 0);
	/* close under the eye, from behind it to before it: from the far edge to
	the view's foot, and the whole view when the foot's rays may meet it
	before the near plane (at 0.0375 under the eye, and the grain) */
	for (int near = 0; near < 2; near++)
	{
		float z = near ? -0.05f : -0.053f;

		for (int k = 0; k < 4; k++)
		{
			sky.corners[k * 3] = k == 0 || k == 3 ? -1.f : 3.f;
			sky.corners[k * 3 + 1] = k < 2 ? -1.f : 1.f;
			sky.corners[k * 3 + 2] = z;
		}
		sky.windows[0].plane[1] = 0.f, sky.windows[0].plane[2] = 1.f, sky.windows[0].plane[3] = z;
		assert(boxes_of(&v, b) == 1 && b[0].y1 == 240 && (near ? b[0].y0 == 0 : b[0].y0 > 60 && b[0].y0 < 120));
	}
	/* the eye all but in the window's plane: straight at it, along it, away
	from it, and beside the window */
	make(1);
	square(0, 0.02f, 0, 0);
	assert(boxes_of(&v, b) == 1 && b[0].x0 == 0 && b[0].y0 == 0 && b[0].x1 == 320 && b[0].y1 == 240);
	for (int side = -1; side < 2; side += 2)
	{
		v.forward[0] = v.right[1] = 0.f, v.forward[1] = v.right[0] = side;
		v.eye[1] = 0.f;
		assert(boxes_of(&v, b) == 1 && b[0].x0 == 0 && b[0].y0 == 0 && b[0].x1 == 320 && b[0].y1 == 240);
		/* (beside it, seen from its edge as a line; past an edge, but no
		farther than a ray goes before the near plane; past it) */
		v.eye[1] = -1.2f * side;
		assert(boxes_of(&v, b) == 1 && b[0].x0 > 80 && b[0].x1 < 240);
		v.eye[1] = -1.05f * side;
		assert(boxes_of(&v, b) == 1 && b[0].x0 == 0 && b[0].x1 == 320);
		v.eye[1] = 1.1f * side;
		assert(boxes_of(&v, b) == 0);
	}
	v = ahead();
	v.forward[0] = -1.f, v.right[1] = 1.f;
	assert(boxes_of(&v, b) == 0);
	/* a window of two surfaces, its middle corners 0.15 before the plane of
	the others: the eye 0.01 before them */
	v = ahead();
	square(0, 10, 0, 0);
	sky.windows[0].bent = 0.151f;
	sky.corners[3] = sky.corners[6] = 9.85f;
	v.eye[0] = 9.84f, v.eye[1] = 0.9f;
	assert(boxes_of(&v, b) == 1 && b[0].x0 == 0 && b[0].y0 == 0 && b[0].x1 == 320 && b[0].y1 == 240);
	/* two players, WIDESCREEN and 110 degrees, the eye 0.11 from the window's
	plane and from its side, looking away from it: the view's right side
	meets it before the near plane (at 0.047) */
	v = screen(2, 110, 1, 70);
	make(1);
	square(0, 10, 0, 0);
	v.eye[0] = 9.89f, v.eye[1] = 0.89f;
	v.forward[0] = -0.461779f, v.forward[1] = 0.886995f;
	v.right[0] = 0.886995f, v.right[1] = 0.461779f;
	assert(boxes_of(&v, b) == 1 && b[0].x0 == 0 && b[0].y0 == 0 && b[0].x1 == 320 && b[0].y1 == 120);
	/* (one player at 70 degrees from there: no ray of the view does) */
	{
		struct painted_view narrow = screen(1, 70, 0, 70);

		v.x1 = narrow.x1, v.y1 = narrow.y1, v.scale_x = narrow.scale_x, v.scale_y = narrow.scale_y;
	}
	assert(boxes_of(&v, b) == 0);
	v = ahead();
	/* the windows' corners in another order: each is placed for the first
	window that asks (another view between, whose places are not taken) */
	{
		struct painted_view other = ahead();
		struct painted_box first;

		make(12);
		for (int i = 0; i < 12; i++)
			square(i, 10, 0, i == 0 ? 3.f : -40.f);
		assert(boxes_of(&v, b) == 1);
		first = b[0];
		for (int i = 0; i < 48; i++)
			sky.numbers[i] = 47 - i;
		other.eye[1] = 2.f;
		assert(boxes_of(&other, b) == 1 && memcmp(&first, b, sizeof(first)));
		assert(boxes_of(&v, b) == 1 && !memcmp(&first, b, sizeof(first)));
	}
	/* no windows: the view down to the horizon */
	make(0);
	assert(boxes_of(&v, b) == 1 && b[0].x0 == 0 && b[0].y0 == 0 && b[0].x1 == 320 && b[0].y1 >= 120 && b[0].y1 <= 122);
}

/* an open map's skyline: 2 x 1 columns of blocks from (-16, 0), of two blocks
from height -1 and of one at 3 */
static union
{
	struct painted_skyline line;
	struct
	{
		uint8_t head[sizeof(struct painted_skyline)];
		struct painted_column columns[2];
		uint8_t rows[3][8];
	};
} skyline;

static void make_skyline(int row)
{
	memset(&skyline, 0, sizeof(skyline));
	skyline.line.low[0] = -1;
	skyline.line.count[0] = 2, skyline.line.count[1] = 1;
	skyline.columns[0].low = -1, skyline.columns[0].end = 2;
	skyline.columns[1].low = 3, skyline.columns[1].end = 3;
	memset(skyline.rows, row * 0x11, sizeof(skyline.rows));
}

static void test_skyline(void)
{
	static const float heights[16] = {0, 1, 2, 3, 4, 5.5f, 7, 9, 11, 14, 18, 23, 30, 38, 48, 90};
	struct painted_view v = ahead();
	struct painted_box b[PAINTED_BOXES];
	int seen = 0, whole = 0, views = 0;
	double slack = 0.;

	for (int i = 0; i < 15; i++)
		assert(fabsf(painted_heights[i][0] - sinf(heights[i] * TURN / 360.f)) < 1e-5f &&
			fabsf(painted_heights[i][1] - cosf(heights[i] * TURN / 360.f)) < 1e-5f);
	/* the file's part: whole, cut off, its ends out of order, nothing in it */
	make_skyline(5);
	assert(painted_skyline_check(&skyline.line, sizeof(skyline)));
	assert(!painted_skyline_check(&skyline.line, sizeof(skyline) - 1));
	assert(!painted_skyline_check(&skyline.line, 12));
	assert(!painted_skyline_check(&skyline.line, 4));
	skyline.columns[0].end = 4;
	assert(!painted_skyline_check(&skyline.line, sizeof(skyline)));
	skyline.line.count[0] = 0;
	assert(!painted_skyline_check(&skyline.line, sizeof(skyline)));
	/* a place's block, and places beside, under and over the blocks */
	make_skyline(5);
	for (int i = 0; i < 9; i++)
	{
		static const float places[9][3] = {{-15.f, 1.f, -0.5f}, {-0.1f, 15.f, 0.9f}, {0.1f, 1.f, 3.5f}, {-15.f, 1.f, 1.1f},
			{-15.f, 1.f, -1.1f}, {0.1f, 1.f, 2.9f}, {0.1f, 1.f, 4.1f}, {-17.f, 1.f, 0.f}, {1.f, -1.f, 3.5f}};

		assert(painted_skyline_rows(&skyline.line, places[i]) == (i < 3 ? skyline.rows[i] : NULL));
	}
	/* an open map: the view down to its hills' height all round, 4 degrees,
	and a pixel or two; nothing where no sky is seen; to the horizon from a
	place of no block, with no skyline, and with a sector open to it */
	make(0);
	make_skyline(4);
	v.eye[0] = -8.f, v.eye[1] = 8.f, v.eye[2] = 0.5f;
	assert(boxes_under(&v, &skyline.line, b) == 1);
	assert(b[0].x0 == 0 && b[0].x1 == 320 && b[0].y0 == 0 && b[0].y1 >= 110 && b[0].y1 <= 112);
	v.eye[2] = 9.f;
	assert(boxes_under(&v, &skyline.line, b) == 1 && b[0].y1 >= 120 && b[0].y1 <= 122);
	assert(boxes_under(&v, NULL, b) == 1 && b[0].y1 >= 120 && b[0].y1 <= 122);
	v.eye[2] = 0.5f;
	make_skyline(15);
	assert(boxes_under(&v, &skyline.line, b) == 0);
	skyline.rows[1][0] = 0x0F;
	assert(boxes_under(&v, &skyline.line, b) == 1 && b[0].y1 >= 120 && b[0].y1 <= 122);
	/* (a room's windows are its sky's, whatever the skyline) */
	make(1);
	square(0, 10, 0, 0);
	v = ahead();
	assert(boxes_under(&v, &skyline.line, b) == 1 && b[0].y0 == 102);

	/* views at random: every direction over its sector's height is in the
	box */
	srand(5);
	make(0);
	FOR_EACH_SCREEN(view)
	{
		for (int i = 0; i < 400; i++)
		{
			float turn = RANDOM(-3.14f, 3.14f), tilt = RANDOM(-1.5f, 1.5f), roll = i % 8 ? 0.f : RANDOM(-0.5f, 0.5f) * (rand() & 1 ? 0.02f : 1.f);
			const float d[3] = {cosf(tilt) * cosf(turn), cosf(tilt) * sinf(turn), sinf(tilt)};
			int count, lowest = 0;

			for (int k = 0; k < 8; k++)
				skyline.rows[1][k] = rand();
			if (i & 1)
				memset(skyline.rows[1], rand() % 15 * 0x11, 8);
			aim(&view, 0.f, 0.f, d, (i % 16 ? TURN / 2.f : 0.f) + roll);
			view.eye[0] = -8.f, view.eye[1] = 8.f, view.eye[2] = 0.5f;
			count = boxes_under(&view, &skyline.line, b);
			for (int y = 0; y < view.y1; y += 4)
			{
				for (int x = 0; x <= view.x1; x += 8)
				{
					float across = (x - view.x1 * 0.5f) / view.scale_x, up = (view.y1 * 0.5f - y) / view.scale_y, ray[3];
					int sector, row;

					for (int k = 0; k < 3; k++)
						ray[k] = view.forward[k] + across * view.right[k] + up * view.up[k];
					sector = (int)floorf(atan2f(ray[1], ray[0]) * PAINTED_SECTORS / TURN) & (PAINTED_SECTORS - 1);
					row = sector & 1 ? skyline.rows[1][sector / 2] & 15 : skyline.rows[1][sector / 2] >> 4;
					if (row == 15 || atan2f(ray[2], hypotf(ray[0], ray[1])) * 360.f / TURN < heights[row])
						continue;
					assert(count == 1 && y < b[0].y1);
					lowest = y;
					seen++;
				}
			}
			if (i % 8 && lowest && i & 1)
			{
				views++;
				whole += b[0].y1 == view.y1 && lowest < view.y1 - 8;
				slack += (b[0].y1 - lowest) / (double)view.y1;
			}
		}
	}
	/* (the same height all round: the box ends close under the sky) */
	printf("skyline: %d rays in their boxes; %d of %d views whole, %.1f %% of a view too low\n", seen, whole, views, slack / views * 100.);
	assert(slack / views < 0.12);
}

/* views at random about a window, of every player count, FIELD OF VIEW,
WIDESCREEN and camera: a ray through it is in a box, wherever the level's
grain has moved the window's edge, and a window outside the view costs none */
static void test_rays(void)
{
	struct painted_box b[PAINTED_BOXES];
	int hits = 0, early = 0, none = 0;
	float widest = 0.f;

	srand(2);
	make(1);
	square(0, 10, 0, 0);
	FOR_EACH_SCREEN(v)
	{
		widest = painted_more(widest, corner_ray(&v));
		for (int i = 0; i < 2000; i++)
		{
			float turn = RANDOM(-3.2f, 3.2f), tilt = RANDOM(-1.55f, 1.55f), c = cosf(turn), s = sinf(turn);
			const float *from = &sky.corners[rand() % 4 * 3], *to = &sky.corners[rand() % 4 * 3];
			float part = i & 1 ? RANDOM(0, 1) : 0.f, away = expf(RANDOM(-6.f, 1.8f)), at[3], d[3], n;
			int count;

			/* (2 units a side or 0.008; its middle corners before its plane
			in half the views) */
			for (int k = 0; k < 4; k++)
			{
				float side = i & 32 ? 0.004f : 1.f;

				sky.windows[0].bent = i & 4 ? PAINTED_BENT : 0.001f;
				sky.corners[k * 3] = i & 4 && (k == 1 || k == 2) ? 10.f - PAINTED_BENT * 0.99f : 10.f;
				sky.corners[k * 3 + 1] = k == 1 || k == 2 ? side : -side;
				sky.corners[k * 3 + 2] = k > 1 ? side : -side;
			}
			for (int k = 0; k < 3; k++)
				at[k] = from[k] + (to[k] - from[k]) * part;
			/* (from 0.002 to 6 units before the point, as many at each
			scale; half of them no farther than that to its sides) */
			v.eye[0] = at[0] - away;
			for (int k = 1; k < 3; k++)
				v.eye[k] = i & 2 ? RANDOM(at[k] - away, at[k] + away) : RANDOM(-1.8f, 1.8f);
			v.right[0] = s, v.right[1] = -c, v.right[2] = 0.f;
			v.forward[0] = c * cosf(tilt), v.forward[1] = s * cosf(tilt), v.forward[2] = sinf(tilt);
			v.up[0] = -c * sinf(tilt), v.up[1] = -s * sinf(tilt), v.up[2] = cosf(tilt);
			/* (or a corner of the view about at the point, the eye up to 0.4
			units from it, in half of these most of that to its side; never at
			the point, where there is no direction to it) */
			if (i & 8)
			{
				away = RANDOM(0.0001f, 0.4f);
				turn = i & 16 ? RANDOM(-3.2f, 3.2f) : rand() % 4 * 1.5707963f;
				v.eye[0] = at[0] - away * RANDOM(0.02f, i & 64 ? 0.3f : 3.f);
				v.eye[1] = at[1] + away * cosf(turn);
				v.eye[2] = at[2] + away * sinf(turn);
				for (int k = 0; k < 3; k++)
					d[k] = at[k] - v.eye[k];
				n = sqrtf(painted_dot(d, d));
				for (int k = 0; k < 3; k++)
					d[k] /= n;
				aim(&v, RANDOM(0.95f, 1.05f) * (rand() & 1 ? 1.f : -1.f), RANDOM(0.95f, 1.05f) * (rand() & 1 ? 1.f : -1.f),
					d, RANDOM(-3.2f, 3.2f));
			}
			count = boxes_under(&v, NULL, b);
			none += !count;
			/* a corner of it, a point of a side or of a diagonal: there, and
			at the eight ends of its grain */
			for (int end = -1; end < 8; end++)
			{
				float depth, x, y;
				int held = 0;

				for (int k = 0; k < 3; k++)
				{
					d[k] = at[k] - v.eye[k];
					if (end >= 0)
						d[k] += (end >> k & 1 ? 1.f : -1.f) / 128.f;
				}
				depth = painted_dot(d, v.forward);
				if (d[0] <= 0.f || depth < 1e-5f)
					continue;
				x = v.x1 * 0.5f + painted_dot(d, v.right) / depth * v.scale_x;
				y = v.y1 * 0.5f - painted_dot(d, v.up) / depth * v.scale_y;
				if (x < 0 || x >= v.x1 || y < 0 || y >= v.y1)
					continue;
				for (int k = 0; k < count; k++)
					held |= x >= b[k].x0 && x <= b[k].x1 && y >= b[k].y0 && y <= b[k].y1;
				assert(held);
				hits++;
				early += depth < PAINTED_NEAR;
			}
		}
	}
	assert(hits > 500000 && early > 50000 && none > 50000);
	/* (the widest first person's view of any setting: 4.08; the camera's
	limit: 5.75) */
	{
		struct painted_view v = screen(3, 110, 1, 70);

		assert(fabsf(corner_ray(&v) - 4.0806f) < 1e-3f && widest > 5.7f);
	}
}

/* windows gathered as one, up to 1.1 before their plane: five to eight
corners at random; a ray to any point of any triangle of three of them is in a
box, from before the plane and from behind it, in every view */
static void test_gathered(void)
{
	struct painted_box b[PAINTED_BOXES];
	int hits = 0, early = 0, none = 0, across = 0, back = 0;

	srand(4);
	make(2);
	square(0, 10, 0, 0);
	sky.header.window_count = 1;
	sky.windows[0].bent = 1.101f;
	FOR_EACH_SCREEN(v)
	{
		for (int i = 0; i < 2000; i++)
		{
			int count = 5 + rand() % 4, behind = 0, boxes;
			float turn = RANDOM(-3.2f, 3.2f), tilt = RANDOM(-1.55f, 1.55f), c = cosf(turn), s = sinf(turn);
			float size = i & 1 ? 1.5f : 12.f;

			sky.windows[0].corner_count = count;
			for (int k = 0; k < count; k++)
			{
				sky.corners[k * 3] = k ? 10.f - RANDOM(0.f, 1.1f) : 10.f;
				sky.corners[k * 3 + 1] = RANDOM(-size, size);
				sky.corners[k * 3 + 2] = RANDOM(-size, size);
			}
			v.eye[0] = i & 2 ? RANDOM(8.8f, 10.5f) : RANDOM(-5.f, 10.f);
			v.eye[1] = RANDOM(-size, size), v.eye[2] = RANDOM(-size, size);
			/* (or close to a point between two corners) */
			for (int k = 0; k < 3 && i & 4; k++)
				v.eye[k] = (sky.corners[k] + sky.corners[3 + k]) * 0.5f + RANDOM(-0.15f, 0.15f);
			v.right[0] = s, v.right[1] = -c, v.right[2] = 0.f;
			v.forward[0] = c * cosf(tilt), v.forward[1] = s * cosf(tilt), v.forward[2] = sinf(tilt);
			v.up[0] = -c * sinf(tilt), v.up[1] = -s * sinf(tilt), v.up[2] = cosf(tilt);
			boxes = boxes_under(&v, NULL, b);
			none += !boxes;
			for (int point = 0; point < 8; point++)
			{
				float part[3] = {RANDOM(0, 1), RANDOM(0, 1), RANDOM(0, 1)}, all, d[3] = {0}, depth, x, y;
				int held = 0;

				/* (half on the line of two; the first two's middle, or
				about there) */
				if (point & 1)
					part[2] = 0.f;
				if (point > 5)
					part[0] = part[1] = 1.f, part[2] = 0.f;
				all = part[0] + part[1] + part[2];
				for (int j = 0; j < 3; j++)
				{
					const float *corner = &sky.corners[(point > 5 ? j : rand() % count) * 3];
					float ahead = 0.f;

					for (int k = 0; k < 3; k++)
					{
						d[k] += (corner[k] - v.eye[k]) * part[j] / all;
						ahead += (corner[k] - v.eye[k]) * v.forward[k];
					}
					behind |= ahead < 0.f;
				}
				depth = painted_dot(d, v.forward);
				if (depth < 1e-4f)
					continue;
				x = v.x1 * 0.5f + painted_dot(d, v.right) / depth * v.scale_x;
				y = v.y1 * 0.5f - painted_dot(d, v.up) / depth * v.scale_y;
				if (x < 0 || x >= v.x1 || y < 0 || y >= v.y1)
					continue;
				for (int k = 0; k < boxes; k++)
					held |= x >= b[k].x0 && x <= b[k].x1 && y >= b[k].y0 && y <= b[k].y1;
				assert(held);
				hits++;
				early += depth < PAINTED_NEAR;
				across += behind;
				back += v.eye[0] > 10.f;
			}
		}
	}
	assert(hits > 500000 && early > 1000 && none > 50000 && across > 50000 && back > 10000);
	/* (its box is no wider than its corners and the near plane ask: five
	corners ahead and above, one more behind the eye and to its left) */
	{
		static const float at[6][3] = {{10, 1, 5}, {10, -1, 5}, {9.5f, 0, 4}, {10, -1, 3}, {10, 1, 3}, {-10, 9, 4}};
		struct painted_view v = ahead();

		memcpy(sky.corners, at, sizeof(at));
		sky.windows[0].corner_count = 5;
		sky.windows[0].bent = 0.501f;
		assert(boxes_of(&v, b) == 1 && b[0].x0 == 142 && b[0].x1 == 178 && b[0].y0 == 38 && b[0].y1 == 74);
		sky.windows[0].corner_count = 6;
		sky.windows[0].bent = 20.001f;
		sky.windows[0].plane[3] = -10.f;
		assert(boxes_under(&v, NULL, b) == 1);
		/* (the grain of its nearest edge, at the near plane: 62 pixels) */
		assert(b[0].x0 == 0 && b[0].x1 > 230 && b[0].x1 < 245 && b[0].y0 == 0 && b[0].y1 > 125 && b[0].y1 < 140);
	}
}

static void test_join(void)
{
	struct painted_view v = ahead();
	struct painted_box b[PAINTED_BOXES];
	int count;

	/* side by side: one box; far apart: two */
	make(2);
	square(0, 10, 1, 0);
	square(1, 10, -1.2f, 0);
	assert(boxes_of(&v, b) == 1 && b[0].x0 == 126 && b[0].x1 == 197);
	square(1, 10, -8, 5);
	assert(boxes_of(&v, b) == 2);
	/* on one row, 36 pixels each: 7,920 pixels between them, and 8,604 */
	square(0, 10, 8, 0);
	square(1, 10, -8, 0);
	assert(boxes_of(&v, b) == 1 && b[0].x0 == 14 && b[0].x1 == 306);
	/* a third that joins with one, and the two with the other */
	make(3);
	square(0, 10, 8.6f, 0);
	square(1, 10, -8.6f, 0);
	assert(sky.header.window_count == 3 && (sky.header.window_count = 2, boxes_of(&v, b)) == 2);
	sky.header.window_count = 3;
	square(2, 10, 3, 0);
	assert(boxes_of(&v, b) == 1 && b[0].x0 == 5 && b[0].x1 == 315);
	/* more windows than boxes: each still inside one */
	v.scale_x = v.scale_y = 2000.f;
	v.x1 = v.y1 = 4000;
	make(12);
	for (int i = 0; i < 12; i++)
		square(i, 20, (i % 4 - 1.5f) * 9, (i / 4 - 1) * 12);
	count = boxes_of(&v, b);
	assert(count >= 1 && count <= PAINTED_BOXES);
	for (int i = 0; i < 12; i++)
	{
		int x = 2000 - (int)((i % 4 - 1.5f) * 900), y = 2000 - (i / 4 - 1) * 1200, held = 0;

		for (int k = 0; k < count; k++)
			held |= b[k].x0 < x - 100 && b[k].x1 > x + 100 && b[k].y0 < y - 100 && b[k].y1 > y + 100;
		assert(held);
	}
}

static void test_cones(void)
{
	struct painted_view v = ahead();
	struct painted_box all = {0, 0, 320, 240}, middle = {150, 110, 170, 130}, corner = {310, 0, 320, 10};
	float cone[5], front[4] = {1, 0, 0, 0.99f}, back[4] = {-1, 0, 0, 0.99f}, wide[4] = {1, 0, 0, 0.7f};
	float none[4] = {0, 0, 1, 2.f};

	painted_box_cone(&v, &all, cone);
	assert(painted_cones_meet(front, cone) && !painted_cones_meet(back, cone) && !painted_cone_inside(wide, cone));
	painted_box_cone(&v, &middle, cone);
	assert(painted_cones_meet(front, cone) && painted_cone_inside(wide, cone) && painted_cone_inside(front, cone));
	assert(!painted_cone_inside(none, cone) && !painted_cone_inside(back, cone));
	painted_box_cone(&v, &corner, cone);
	assert(!painted_cones_meet(front, cone) && !painted_cone_inside(front, cone));
	/* cones a little nearer and farther than touching, and than inside */
	painted_box_cone(&v, &middle, cone);
	for (int i = 0; i < 8; i++)
	{
		float half = 0.2f + i * 0.1f, own = acosf(cone[3]), out[4] = {0, 0, 0, cosf(half)};

		for (int k = 0; k < 4; k++)
		{
			float angle = k < 2 ? half + own + (k ? 0.02f : -0.02f) : half - own + (k == 3 ? 0.02f : -0.02f);

			out[0] = cosf(angle), out[1] = sinf(angle);
			assert(painted_cones_meet(out, cone) == (k != 1));
			assert(painted_cone_inside(out, cone) == (k == 2));
		}
	}
	/* every direction through a box lies in its cone, in every view, and a
	piece's cone that holds it, the rest of the piece past it, meets the box's
	(half the directions in the middle of a side of the box) */
	srand(1);
	FOR_EACH_SCREEN(view)
	{
		for (int i = 0; i < 2000; i++)
		{
			struct painted_box b = {rand() % (view.x1 - 20), rand() % (view.y1 - 20), 0, 0};
			float d[3] = {1.f}, n, x, y, to[3], half = RANDOM(0.05f, 0.8f), piece[4] = {0, 0, 0, cosf(half)};

			b.x1 = b.x0 + 1 + rand() % (view.x1 - b.x0);
			b.y1 = b.y0 + 1 + rand() % (view.y1 - b.y0);
			/* (the box whose corner is farthest from its middle: a quarter
			of the view left out at two sides) */
			if (i < 40)
				b = (struct painted_box){view.x1 / 4, view.y1 / 4, view.x1, view.y1};
			/* (a cone of over 90 degrees need not hold what its corners span) */
			painted_box_cone(&view, &b, cone);
			assert(cone[3] > -1e-6f);
			x = i & 1 ? RANDOM(b.x0, b.x1) : i & 2 ? (b.x0 + b.x1) * 0.5f : rand() & 1 ? b.x0 : b.x1;
			y = i & 1 ? RANDOM(b.y0, b.y1) : i & 2 ? (rand() & 1 ? b.y0 : b.y1) : (b.y0 + b.y1) * 0.5f;
			d[1] = -(x - view.x1 * 0.5f) / view.scale_x;
			d[2] = (view.y1 * 0.5f - y) / view.scale_y;
			n = sqrtf(painted_dot(d, d));
			for (int k = 0; k < 3; k++)
				d[k] /= n;
			assert(painted_dot(d, cone) >= cone[3] - 1e-5f);
			/* (from the cone's axis through the direction and on) */
			for (int k = 0; k < 3; k++)
				to[k] = d[k] * painted_dot(d, cone) - cone[k];
			n = sqrtf(painted_dot(to, to));
			if (n < 1e-3f)
				continue;
			for (int k = 0; k < 3; k++)
				piece[k] = d[k] * cosf(half * 0.99f) + to[k] / n * sinf(half * 0.99f);
			assert(painted_cones_meet(piece, cone));
		}
	}
}

/* a piece's corners as tiny3d packs them */
static void pack(int16_t *to, int i, const float at[3])
{
	for (int k = 0; k < 3; k++)
		to[i / 2 * 16 + i % 2 * 4 + k] = (int16_t)floorf(at[k] * 16384.f + 0.5f);
}

/* the pieces left out of a box: past one of its sides, and never one that
holds a direction through it */
static void test_sides(void)
{
	struct painted_view v = ahead();
	const struct painted_box middle = {150, 110, 170, 130};
	int16_t corners[4 * 16];
	float sides[4][4];
	int met = 0, beside = 0;

	/* three corners 10 pixels apart, a pixel past each side of the box and a
	pixel inside it; and behind the eye */
	painted_box_sides(&v, &middle, 0.f, sides);
	for (int i = 0; i < 8; i++)
	{
		float past = i & 4 ? -1.f : 1.f;

		for (int k = 0; k < 3; k++)
		{
			float off = 10.f + past + (k == 1) * 10.f, along = k * 10.f - 10.f;
			float x = i & 2 ? along : i & 1 ? off : -off, y = i & 2 ? (i & 1 ? off : -off) : along;

			memset(corners + k / 2 * 16 + k % 2 * 4, 0x7F, 8);
			pack(corners, k, (float[]){0.5f, -x / 320.f, -y / 320.f});
		}
		assert(painted_piece_beside(corners, 3, sides) == (past > 0.f));
		/* (one more corner on the box's other side: across it) */
		pack(corners, 3, (float[]){0.5f, i & 2 ? 0.f : (i & 1 ? 15.f : -15.f) / 320.f, i & 2 ? (i & 1 ? 15.f : -15.f) / 320.f : 0.f});
		assert(!painted_piece_beside(corners, 4, sides));
	}
	/* (wider by 2 pixels: the ones a pixel past it too) */
	painted_box_sides(&v, &middle, 2.f, sides);
	for (int k = 0; k < 3; k++)
		pack(corners, k, (float[]){0.5f, (11.f + (k == 1) * 10.f) / 320.f, (k * 10.f - 10.f) / 320.f});
	assert(!painted_piece_beside(corners, 3, sides));
	/* a direction through the box, and a piece of three to eight corners
	round it, up to 0.05 to 1.2 off (at a distance of 1) */
	srand(3);
	FOR_EACH_SCREEN(view)
	{
		for (int i = 0; i < 2000; i++)
		{
			struct painted_box b = {rand() % (view.x1 - 1), rand() % (view.y1 - 1), 0, 0};
			float turn = RANDOM(-3.2f, 3.2f), tilt = RANDOM(-1.55f, 1.55f), c = cosf(turn), s = sinf(turn);
			float x, y, d[3], across[3], over[3], at[3], n, wide = RANDOM(0.05f, 1.2f), start = RANDOM(0.f, 6.f);
			int count = 3 + rand() % 6, hidden;

			view.right[0] = s, view.right[1] = -c, view.right[2] = 0.f;
			view.forward[0] = c * cosf(tilt), view.forward[1] = s * cosf(tilt), view.forward[2] = sinf(tilt);
			view.up[0] = -c * sinf(tilt), view.up[1] = -s * sinf(tilt), view.up[2] = cosf(tilt);
			b.x1 = b.x0 + 1 + rand() % (view.x1 - b.x0);
			b.y1 = b.y0 + 1 + rand() % (view.y1 - b.y0);
			/* (half of them in the box's corners) */
			x = i & 1 ? RANDOM(b.x0, b.x1) : i & 2 ? b.x0 : b.x1;
			y = i & 1 ? RANDOM(b.y0, b.y1) : i & 4 ? b.y0 : b.y1;
			for (int k = 0; k < 3; k++)
				d[k] = view.forward[k] + view.right[k] * (x - view.x1 * 0.5f) / view.scale_x +
					view.up[k] * (view.y1 * 0.5f - y) / view.scale_y;
			n = 1.f / sqrtf(painted_dot(d, d));
			for (int k = 0; k < 3; k++)
				d[k] *= n;
			n = 1.f / sqrtf(d[0] * d[0] + d[1] * d[1]);
			across[0] = -d[1] * n, across[1] = d[0] * n, across[2] = 0.f;
			over[0] = -d[2] * across[1], over[1] = d[2] * across[0], over[2] = d[0] * across[1] - d[1] * across[0];
			/* (its corners round the direction, under half a turn between
			two: it lies inside them) */
			for (int k = 0; k < count; k++)
			{
				float angle = start + (k + RANDOM(-0.2f, 0.2f)) * TURN / count, far = wide * RANDOM(0.2f, 1.f);

				for (int j = 0; j < 3; j++)
					at[j] = d[j] + (across[j] * cosf(angle) + over[j] * sinf(angle)) * far;
				n = 0.99f / sqrtf(painted_dot(at, at));
				for (int j = 0; j < 3; j++)
					at[j] *= n;
				pack(corners, k, at);
			}
			painted_box_sides(&view, &b, 0.5f, sides);
			assert(!painted_piece_beside(corners, count, sides));
			met++;
			/* (the piece turned to where the box is not: the reckoning by
			hand of each corner's place agrees) */
			for (int k = 0; k < count; k++)
			{
				int16_t *p = corners + k / 2 * 16 + k % 2 * 4;

				p[0] = (int16_t)-p[0], p[1] = (int16_t)-p[1];
			}
			hidden = 15;
			for (int k = 0; k < count; k++)
			{
				const int16_t *p = corners + k / 2 * 16 + k % 2 * 4;
				float q[3] = {p[0], p[1], p[2]}, z = painted_dot(q, view.forward);
				float px = painted_dot(q, view.right) * view.scale_x + z * view.x1 * 0.5f;
				float py = z * view.y1 * 0.5f - painted_dot(q, view.up) * view.scale_y;

				hidden &= (px < z * (b.x0 - 0.5f)) | (px > z * (b.x1 + 0.5f)) << 1 | (py < z * (b.y0 - 0.5f)) << 2 |
					(py > z * (b.y1 + 0.5f)) << 3;
			}
			assert(painted_piece_beside(corners, count, sides) == (hidden != 0));
			beside += hidden != 0;
		}
	}
	assert(met == 704000 && beside > 100000);
}

/* the planes about a view's boxes: what they hold is what the picture shows
between the boxes' outer edges (the walls drawn before the sky) */
static void test_planes(void)
{
	struct painted_view v = {.eye = {3, -2, 1}, .right = {0.6f, -0.8f, 0}, .up = {0, 0, 1}, .forward = {0.8f, 0.6f, 0},
		.scale_x = 80.f, .scale_y = 160.f, .x0 = 160, .y0 = 120, .x1 = 320, .y1 = 240};
	const struct painted_box b[2] = {{200, 130, 230, 150}, {260, 140, 290, 170}};
	float planes[4][4];
	int inside = 0;

	painted_boxes_planes(&v, b, 2, 64.f, planes);
	for (int i = 0; i < 4000; i++)
	{
		/* a pixel's middle (a grid over more than the view), at a depth;
		one behind the eye */
		float x = 140.5f + (i * 7) % 200, y = 100.5f + (i * 13) % 160, depth = (i % 50 + 1) * (i % 5 ? 1.f : -1.f), at[3];
		int held = 1, shown = depth > 0.f && x > 200 && x < 290 && y > 130 && y < 170;

		for (int k = 0; k < 3; k++)
			at[k] = 64.f * (v.eye[k] + depth * (v.forward[k] + v.right[k] * (x - 240.f) / 80.f + v.up[k] * (180.f - y) / 160.f));
		for (int k = 0; k < 4; k++)
			held &= painted_dot(planes[k], at) + planes[k][3] > 0.f;
		assert(held == shown);
		inside += held;
	}
	assert(inside > 100);
}

/* a space map's sky: a part of four corners and two triangles, whole and
damaged */
static void test_space_part(void)
{
	uint8_t body[4 * 20 + 8 + 4];
	const uint8_t numbers[6] = {0, 1, 2, 1, 3, 2}, *end = body + 4 * 20 + 8;

	memset(body, 0xFF, sizeof(body));
	memcpy(body + 4 * 20, numbers, sizeof(numbers));
	/* (whole; with more after it; without a triangle) */
	assert(space_part_end(body, end, 4, 2) == end);
	assert(space_part_end(body, end + 4, 4, 2) == end);
	assert(space_part_end(body, end, 4, 0) == body + 4 * 20);
	/* (the file ends inside its triangles, its corners, or before it) */
	assert(!space_part_end(body, end - 1, 4, 2));
	assert(!space_part_end(body, body + 4 * 20 - 1, 4, 0));
	assert(!space_part_end(body, body, 4, 2));
	assert(!space_part_end(body, end, 4, 0xFFFF));
	/* (a corner that is not there: the last one, one far off) */
	body[4 * 20 + 4] = 4;
	assert(!space_part_end(body, end, 4, 2));
	body[4 * 20 + 4] = 0xFF;
	assert(!space_part_end(body, end, 4, 2));
	/* (more corners than tiny3d holds at once, or none) */
	{
		static uint8_t many[(PAINTED_CACHE + 1) * 20 + 4];

		assert(space_part_end(many, many + sizeof(many), PAINTED_CACHE, 1) == many + PAINTED_CACHE * 20 + 4);
		assert(!space_part_end(many, many + sizeof(many), PAINTED_CACHE + 1, 1));
		assert(!space_part_end(many, many + sizeof(many), 0, 1));
		assert(!space_part_end(many, many + sizeof(many), 0xFFFF, 1));
	}
}

/* a map may leave the sky out with three and four players at the N64's speed;
an open map's is shown over its far hills alone */
static void test_shown(void)
{
	make(1);
	for (int i = 0; i < 2 * 2 * 4; i++)
	{
		int slow = i & 1, few = i >> 1 & 1, players = 1 + (i >> 2);

		sky.header.few_players = few;
		for (int hills = 0; hills < 2; hills++)
		{
			sky.header.window_count = 1;
			assert(painted_sky_shown(&sky.header, players, slow, hills) == !(few && slow && players > 2));
			sky.header.window_count = 0;
			assert(painted_sky_shown(&sky.header, players, slow, hills) == (hills && !(few && slow && players > 2)));
		}
	}
}

int main(void)
{
	test_shown();
	assert(sizeof(struct painted_header) == 76 && sizeof(struct painted_piece) == 32);
	assert(sizeof(struct painted_texture) == 16 && sizeof(struct painted_window) == 28);
	test_check();
	test_space_part();
	test_skyline();
	test_tile();
	test_boxes();
	test_rays();
	test_gathered();
	test_join();
	test_planes();
	test_cones();
	test_sides();
	puts("painted sky: ok");
	return 0;
}
