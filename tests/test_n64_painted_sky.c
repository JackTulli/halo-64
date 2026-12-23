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
	uint32_t pad[2];
	struct painted_piece piece;
	struct painted_texture texture;
	struct painted_window windows[12];
	float corners[16 * 4 * 3];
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
	sky.header.version = 3;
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
	memcpy(sky.indices, strip, sizeof(strip));
	sky.texture.stride = 8;
	sky.texture.width = 16;
	sky.texture.height = 4;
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

static int boxes_of(const struct painted_view *v, struct painted_box *boxes)
{
	assert(painted_sky_check(&sky, sizeof(sky)) == &sky.header);
	return painted_sky_boxes(&sky.header, v, boxes);
}

static void test_check(void)
{
	make(1);
	square(0, 10, 0, 0);
	assert(painted_sky_check(&sky, sizeof(sky)) == &sky.header);
#define BAD(field, value) do { \
		make(1); square(0, 10, 0, 0); field = value; assert(!painted_sky_check(&sky, sizeof(sky))); } while (0)
	BAD(sky.header.magic[0], 'X');
	BAD(sky.header.version, 2);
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
	BAD(sky.piece.texture, 1);
	BAD(sky.piece.texture, -2);
	BAD(sky.piece.vertex_count, 71);
	BAD(sky.piece.vertex_count, 3);
	BAD(sky.piece.vertices, 16);
	BAD(sky.piece.vertices, 0xFFFFFFE0u);
	BAD(sky.piece.indices, 4);
	BAD(sky.piece.indices, 0xFFFFFFF8u);
	BAD(sky.piece.index_count, 9);
	BAD(sky.indices[3], 0x8004);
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
#undef BAD
	/* (as many corners as a view's places hold) */
	make(12);
	for (int i = 0; i < 12; i++)
		square(i, 10, 0, 0);
	sky.header.corner_count = PAINTED_CORNERS;
	assert(painted_sky_check(&sky, sizeof(sky)) == &sky.header);
	sky.header.corner_count = PAINTED_CORNERS + 1;
	sky.header.corners = (uint8_t *)&sky.texels - (uint8_t *)&sky;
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
	sky.corners[1] = sky.corners[10] = 5.f;
	sky.corners[2] = -1.f, sky.corners[11] = 1.f;
	sky.windows[0].plane[0] = 0.f, sky.windows[0].plane[1] = -1.f, sky.windows[0].plane[3] = -5.f;
	assert(boxes_of(&v, b) == 1 && b[0].x0 == 0 && b[0].x1 > 170 && b[0].y0 == 0 && b[0].y1 == 240);
	/* (one above the eye does not reach the view's foot, one below it not its
	top) */
	for (int k = 0; k < 4; k++)
		sky.corners[k * 3 + 2] += 3.f;
	assert(boxes_of(&v, b) == 1 && b[0].y0 == 0 && b[0].y1 < 240);
	for (int k = 0; k < 4; k++)
		sky.corners[k * 3 + 2] -= 6.f;
	assert(boxes_of(&v, b) == 1 && b[0].y0 > 0 && b[0].y1 == 240);
	/* from behind the eye to before it, but past the view's side (its near
	edge's grain is not the whole window's) */
	for (int k = 0; k < 4; k++)
		sky.corners[k * 3] = k == 0 || k == 3 ? -10.f : 4.f, sky.corners[k * 3 + 1] = 5.f;
	assert(boxes_of(&v, b) == 0);
	/* close under the eye, from behind it to before it: the box ends where
	the near plane cuts it, not at the view's foot */
	for (int k = 0; k < 4; k++)
	{
		sky.corners[k * 3] = k == 0 || k == 3 ? -1.f : 3.f;
		sky.corners[k * 3 + 1] = k < 2 ? -1.f : 1.f;
		sky.corners[k * 3 + 2] = -0.01f;
	}
	sky.windows[0].plane[1] = 0.f, sky.windows[0].plane[2] = 1.f, sky.windows[0].plane[3] = -0.01f;
	assert(boxes_of(&v, b) == 1 && b[0].y0 > 60 && b[0].y0 < 120 && b[0].y1 > 150 && b[0].y1 < 230);
	/* the eye all but in the window's plane */
	make(1);
	square(0, 0.01f, 0, 0);
	assert(boxes_of(&v, b) == 0 || (b[0].x0 == 0 && b[0].x1 == 320));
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
	/* no windows: the whole view */
	make(0);
	assert(boxes_of(&v, b) == 1 && b[0].x0 == 0 && b[0].y0 == 0 && b[0].x1 == 320 && b[0].y1 == 240);
}

/* views at random about a window: a ray through it is in a box, and one that
passes a window outside the view costs none */
static void test_rays(void)
{
	struct painted_box b[PAINTED_BOXES];
	int hits = 0, none = 0;

	srand(2);
#define RANDOM(low, high) ((low) + ((high) - (low)) * (rand() / (float)RAND_MAX))
	for (int i = 0; i < 40000; i++)
	{
		struct painted_view v = ahead();
		float turn = RANDOM(-3.2f, 3.2f), tilt = RANDOM(-1.5f, 1.5f), c = cosf(turn), s = sinf(turn), d[3];
		int count, held = 0;

		v.eye[0] = RANDOM(-4, 9.99f), v.eye[1] = RANDOM(-4, 4), v.eye[2] = RANDOM(-4, 4);
		v.right[0] = s, v.right[1] = -c, v.right[2] = 0.f;
		v.forward[0] = c * cosf(tilt), v.forward[1] = s * cosf(tilt), v.forward[2] = sinf(tilt);
		v.up[0] = -c * sinf(tilt), v.up[1] = -s * sinf(tilt), v.up[2] = cosf(tilt);
		if (i & 1)
			v.scale_x = v.scale_y = 900.f;
		make(1);
		square(0, 10, 0, 0);
		count = boxes_of(&v, b);
		none += !count;
		/* a point of the window: where the view shows it */
		d[0] = 10 - v.eye[0], d[1] = RANDOM(-1, 1) - v.eye[1], d[2] = RANDOM(-1, 1) - v.eye[2];
		if (painted_dot(d, v.forward) > PAINTED_NEAR)
		{
			float x = 160 + painted_dot(d, v.right) / painted_dot(d, v.forward) * v.scale_x;
			float y = 120 - painted_dot(d, v.up) / painted_dot(d, v.forward) * v.scale_y;

			if (x < 0 || x >= 320 || y < 0 || y >= 240)
				continue;
			for (int k = 0; k < count; k++)
				held |= x >= b[k].x0 && x <= b[k].x1 && y >= b[k].y0 && y <= b[k].y1;
			assert(held);
			hits++;
		}
	}
#undef RANDOM
	assert(hits > 2000 && none > 20000);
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
	/* a third that joins with one, and the two with the other */
	make(3);
	square(0, 10, 6, 0);
	square(1, 10, -2.5f, 0);
	assert(sky.header.window_count == 3 && (sky.header.window_count = 2, boxes_of(&v, b)) == 2);
	sky.header.window_count = 3;
	square(2, 10, 3, 0);
	assert(boxes_of(&v, b) == 1 && b[0].x0 == 46 && b[0].x1 == 218);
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
	/* every direction through a box lies in its cone */
	srand(1);
	for (int i = 0; i < 20000; i++)
	{
		struct painted_box b = {rand() % 300, rand() % 220, 0, 0};
		float d[3] = {1.f}, n;

		b.x1 = b.x0 + 1 + rand() % (320 - b.x0);
		b.y1 = b.y0 + 1 + rand() % (240 - b.y0);
		painted_box_cone(&v, &b, cone);
		d[1] = -(b.x0 + (b.x1 - b.x0) * (rand() / (float)RAND_MAX) - 160.f) / 160.f;
		d[2] = (120.f - b.y0 - (b.y1 - b.y0) * (rand() / (float)RAND_MAX)) / 160.f;
		n = sqrtf(painted_dot(d, d));
		assert(painted_dot(d, cone) / n >= cone[3] - 1e-5f);
	}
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

int main(void)
{
	assert(sizeof(struct painted_header) == 72 && sizeof(struct painted_piece) == 32);
	assert(sizeof(struct painted_texture) == 16 && sizeof(struct painted_window) == 24);
	test_check();
	test_tile();
	test_boxes();
	test_rays();
	test_join();
	test_planes();
	test_cones();
	puts("painted sky: ok");
	return 0;
}
