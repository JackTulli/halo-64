/*
SIGHT_TABLE.C

Which batches of a level can be seen from where people get to: a bit a batch
for each cell (8 x 8 units wide, 2 high) of the level, for load_level_sight
(port/n64/src/n64_render.c). Made and read by tools/n64/level_sight.py.

	sight_table [--keep <file> <key>] [--from <table>] [--refine <minutes>] [--least <cost>]
		<in> <out> <cell xy> <cell z> <rows> <threads> [seed [targets]]

A batch is left out of a cell only when it is PROVEN hidden:

1. Rays from random open air places of the cell to random points of the
   batch. One that arrives: the batch is seen. (A place within NEAR_SOLID of
   the solid does not count, here and below: the game does not ask there.)
2. For the others, a proof for the whole cell and the whole batch, halved
   until it holds: every segment from the cell's part to the batch's part
   - ends on the back of its triangle (has_back), or
   - passes, at one same fraction of its length, a box that lies wholly in
     the level's solid (Halo's collision BSP), with no place before it where
     the solid's surface is not under a drawn, opaque, front facing triangle
     (a "hole": an invisible wall, the sky, glass), or
   - crosses drawn surfaces of one plane that cover the whole shaft.
3. Neither seen nor proven at the smallest parts: drawn.

What is drawn lies within COVER of the collision's surface (the cover test;
its corners are rounded to 1/64 of a unit), so solid counts from SLACK deep,
and a plane's surfaces cover a shaft only with SLACK to spare on all sides.

Cells that nobody gets to have no row: everything is drawn there.

With targets, the level's last so many batches are boxes of air
(level_sight.py ObjectsLevel): only they are looked for, and <out> is then
no table but, by cell, the bits of those that are not proven hidden
(write_targets).

With --keep each finished cell goes to <file>, and a start again with the same
<key> goes on from there. A cell's row depends on nothing but the level and
the settings (make_row has its own random numbers), so the table is the same
whether the work was stopped or not. The key stands for all of that: the
caller makes it (level_sight.py run_tool).

With --refine what is neither seen nor proven is tried again with smaller
parts (refine_cell), for so many minutes, the cells first where that costs a
player the most: such batches x how much of the cell's floor people get to.
Nothing else is taken out of a row, so the table is right whenever the time is
up. It ends sooner on SIGTERM or SIGINT, after the cells it is at, and with
--least when the last LAST_CELLS cells gained less than that on average
(triangles and 11 for each batch: not_proven_cost). With --from it begins with
a table that was made from the same level and cells: what that one hides stays
hidden, and no cell of it is proven anew. The kept cells have only what this
tool proved or saw, not what came from that table (TAKEN). The rows are joined
again, so a cell that shares one can draw more than before, up to MORE of its
cost (join_rows).
*/

#include <float.h>
#include <math.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define COVER .06
#define SLACK .07f
/* the game does not ask for an eye that is within .11 of the solid (eye_open,
n64_render_game.c: all is drawn there); a little less, for the rounding */
#define NEAR_SOLID .108f
/* what a corner of the level is rounded to (level.py) */
#define ROUNDED (1. / 64)
#ifndef VOXEL
#define VOXEL .25f
#endif
#define RAYS 64
#define EYES 2048
/* the smallest part of a cell and of a triangle */
#ifndef SMALLEST
#define SMALLEST .25f
#endif
/* how often a refined cell halves that, at most (as long as it gains) */
#define FINEST 3
/* the chance looks before a refined proof */
#define PROBES 300
/* ... and its steps: twice this the first time, twice as many each time after */
#define REFINE_STEPS 10000L
#define LAST_CELLS 20
/* so many times what a cell cost in the table of --from it costs at most when
the rows are joined again, as long as that leaves few enough rows. Without this one place of Damnation in 400 went
from 19 to 37 ms, and the mean gained only 4 % more */
#define MORE 1.2
/* the exact box test (solid_box) for parts up to this half size */
#define EXACT_SIZE .51f
/* steps of the proof for a group of batches, a batch's first try, and its
last */
#define GROUP_STEPS 300
#define FIRST_STEPS 1000
#define BATCH_STEPS 60000
/* people: a floor's air from here to there above it (crouched, to above a
jump with a camera behind) */
#define FLOOR_STEP .5f
#define AIR_LOW .25f
#define AIR_HIGH 2.6f
/* of this air where the eye is when it stands, and from crouched (0.35) to the
top of a jump (0.62 + 0.69, by the biped's jump velocity and the gravity): what
a cell without these costs is hardly ever drawn (cell_use). A ladder, a lift, a
teleporter's exit or a push can take an eye higher: the row there is a safe one
too, it only hides less */
#define EYE .62f
#define EYE_LOW .3f
#define EYE_HIGH 1.4f
#define CLIMB 1.f

enum
{
	FLAG_TWO_SIDED = 2,
	FLAG_OVERLAY = 512,
	/* not an opaque cover: cut out, blended, overlays, additive, water */
	FLAGS_NOT_COVER = 1 | 4 | 512 | 1024 | 2048 | 8192
};

enum
{
	HIDDEN,
	SEEN,
	NOT_PROVEN,
	/* hidden only because the table of --from says so */
	TAKEN
};

/* the input (tools/n64/level_sight.py write_input) */
static int triangle_count, batch_count, node_count, plane_count, leaf_count, start_count;
static float (*triangles)[9];
static uint16_t *triangle_batch, *batch_flags;
static int16_t (*batch_box)[6];
static int32_t (*nodes)[3];
static float (*planes)[4];
static float (*starts)[3];
/* the solid's surfaces as triangles, the sky's last; each one's plane * 2,
+ 1 when it faces the other way */
static int surface_count, sky_count;
static float (*surfaces)[9];
static int32_t *surface_plane;
static uint8_t *surface_bare;
static uint32_t level_check;

static void *allocate(
	size_t size)
{
	void *memory = calloc(size + 16, 1);

	if (!memory)
	{
		fprintf(stderr, "sight_table: out of memory\n");
		exit(1);
	}
	return memory;
}

static void *read_block(
	FILE *file,
	size_t size)
{
	void *memory = allocate(size);

	if (fread(memory, 1, size, file) != size)
	{
		fprintf(stderr, "sight_table: the input is too short\n");
		exit(1);
	}
	return memory;
}

static void read_input(
	const char *path)
{
	FILE *file = fopen(path, "rb");
	int32_t *head;

	if (!file)
	{
		perror(path);
		exit(1);
	}
	head = read_block(file, 10 * 4);
	if (memcmp(head, "SGT1", 4))
	{
		fprintf(stderr, "%s: not a level for this tool\n", path);
		exit(1);
	}
	level_check = (uint32_t)head[1];
	triangle_count = head[2];
	batch_count = head[3];
	node_count = head[4];
	plane_count = head[5];
	leaf_count = head[6];
	start_count = head[7];
	surface_count = head[8];
	sky_count = head[9];
	triangles = read_block(file, triangle_count * sizeof(*triangles));
	triangle_batch = read_block(file, triangle_count * sizeof(*triangle_batch));
	batch_flags = read_block(file, batch_count * sizeof(*batch_flags));
	batch_box = read_block(file, batch_count * sizeof(*batch_box));
	nodes = read_block(file, node_count * sizeof(*nodes));
	planes = read_block(file, plane_count * sizeof(*planes));
	starts = read_block(file, start_count * sizeof(*starts));
	surfaces = read_block(file, surface_count * sizeof(*surfaces));
	surface_plane = read_block(file, surface_count * sizeof(*surface_plane));
	fclose(file);
}

/* ---------- random numbers (pcg32) */

struct random
{
	uint64_t state;
};

static uint32_t random_bits(
	struct random *random)
{
	uint64_t x;
	uint32_t shifted, turn;

	random->state = random->state * 6364136223846793005ULL + 1442695040888963407ULL;
	x = random->state;
	shifted = (uint32_t)(((x >> 18) ^ x) >> 27);
	turn = x >> 59;
	return (shifted >> turn) | (shifted << ((-turn) & 31));
}

static double random_unit(
	struct random *random)
{
	return (random_bits(random) + .5) / 4294967296.;
}

/* ---------- geometry */

static int in_solid(
	const float *point)
{
	int node = 0;

	while (node >= 0)
	{
		const float *plane = planes[nodes[node][0]];

		node = point[0] * plane[0] + point[1] * plane[1] + point[2] * plane[2] - plane[3] >= 0 ? nodes[node][2] :
			nodes[node][1];
	}
	return node == -1;
}

/* the game asks for no eye in this box: all of it is within NEAR_SOLID, by the
planes, of one same leaf of the solid (eye_open's walk, for a whole box) */
static int not_asked(
	const float *centre,
	const float *half,
	int node)
{
	const float *plane;
	float distance, reach;

	if (node < 0)
		return node == -1;
	plane = planes[nodes[node][0]];
	distance = centre[0] * plane[0] + centre[1] * plane[1] + centre[2] * plane[2] - plane[3];
	reach = fabsf(plane[0]) * half[0] + fabsf(plane[1]) * half[1] + fabsf(plane[2]) * half[2];
	return (distance + reach <= NEAR_SOLID && not_asked(centre, half, nodes[node][1])) ||
		(distance - reach >= -NEAR_SOLID && not_asked(centre, half, nodes[node][2]));
}

static void triangle_box(
	const float *triangle,
	float *low,
	float *high)
{
	for (int k = 0; k < 3; k++)
	{
		low[k] = fminf(triangle[k], fminf(triangle[3 + k], triangle[6 + k]));
		high[k] = fmaxf(triangle[k], fmaxf(triangle[3 + k], triangle[6 + k]));
	}
}

static void triangle_normal(
	const float *triangle,
	double *normal)
{
	double e1[3], e2[3];

	for (int k = 0; k < 3; k++)
	{
		e1[k] = triangle[3 + k] - triangle[k];
		e2[k] = triangle[6 + k] - triangle[k];
	}
	normal[0] = e1[1] * e2[2] - e1[2] * e2[1];
	normal[1] = e1[2] * e2[0] - e1[0] * e2[2];
	normal[2] = e1[0] * e2[1] - e1[1] * e2[0];
}

/* a triangle against a cube of half size h (separating axes) */
static int triangle_meets_cube(
	const double *centre,
	double h,
	const float *triangle)
{
	double v[3][3], e[3][3], n[3];

	for (int i = 0; i < 3; i++)
		for (int k = 0; k < 3; k++)
			v[i][k] = triangle[i * 3 + k] - centre[k];
	for (int k = 0; k < 3; k++)
		if (fmin(v[0][k], fmin(v[1][k], v[2][k])) > h || fmax(v[0][k], fmax(v[1][k], v[2][k])) < -h)
			return 0;
	for (int i = 0; i < 3; i++)
		for (int k = 0; k < 3; k++)
			e[i][k] = v[(i + 1) % 3][k] - v[i][k];
	n[0] = e[0][1] * e[1][2] - e[0][2] * e[1][1];
	n[1] = e[0][2] * e[1][0] - e[0][0] * e[1][2];
	n[2] = e[0][0] * e[1][1] - e[0][1] * e[1][0];
	if (fabs(n[0] * v[0][0] + n[1] * v[0][1] + n[2] * v[0][2]) > h * (fabs(n[0]) + fabs(n[1]) + fabs(n[2])))
		return 0;
	for (int i = 0; i < 3; i++)
	{
		for (int k = 0; k < 3; k++)
		{
			int k1 = (k + 1) % 3, k2 = (k + 2) % 3;
			double a1 = -e[i][k2], a2 = e[i][k1], low = 1e30, high = -1e30, reach = h * (fabs(a1) + fabs(a2));

			for (int j = 0; j < 3; j++)
			{
				double q = a1 * v[j][k1] + a2 * v[j][k2];

				low = fmin(low, q);
				high = fmax(high, q);
			}
			if (low > reach || high < -reach)
				return 0;
		}
	}
	return 1;
}

/* ---------- trees of boxes over triangles */

struct box_node
{
	float low[3], high[3];
	/* count 0: children first, first + 1; else that many of the order */
	int first, count;
};

static float (*sorted_triangles)[9];
static int sort_axis;

static int by_centre(
	const void *a,
	const void *b)
{
	const float *p = sorted_triangles[*(const int *)a], *q = sorted_triangles[*(const int *)b];
	float x = p[sort_axis] + p[3 + sort_axis] + p[6 + sort_axis], y = q[sort_axis] + q[3 + sort_axis] + q[6 + sort_axis];

	return x < y ? -1 : x > y;
}

static void build_tree(
	struct box_node *tree,
	int *used,
	int at,
	float (*source)[9],
	int *order,
	int first,
	int count)
{
	struct box_node *node = &tree[at];
	float centre_low[3] = {FLT_MAX, FLT_MAX, FLT_MAX}, centre_high[3] = {-FLT_MAX, -FLT_MAX, -FLT_MAX};
	int axis = 0, child;

	for (int k = 0; k < 3; k++)
	{
		node->low[k] = FLT_MAX;
		node->high[k] = -FLT_MAX;
	}
	for (int i = first; i < first + count; i++)
	{
		float low[3], high[3];

		triangle_box(source[order[i]], low, high);
		for (int k = 0; k < 3; k++)
		{
			node->low[k] = fminf(node->low[k], low[k]);
			node->high[k] = fmaxf(node->high[k], high[k]);
			centre_low[k] = fminf(centre_low[k], low[k] + high[k]);
			centre_high[k] = fmaxf(centre_high[k], low[k] + high[k]);
		}
	}
	if (count <= 4)
	{
		node->first = first;
		node->count = count;
		return;
	}
	for (int k = 1; k < 3; k++)
		if (centre_high[k] - centre_low[k] > centre_high[axis] - centre_low[axis])
			axis = k;
	sorted_triangles = source;
	sort_axis = axis;
	qsort(order + first, count, sizeof(int), by_centre);
	child = *used;
	*used += 2;
	node->first = child;
	node->count = 0;
	build_tree(tree, used, child, source, order, first, count / 2);
	build_tree(tree, used, child + 1, source, order, first + count / 2, count - count / 2);
}

/* the drawn, opaque triangles: a corner, two edges, the normal */
static struct box_node *cover_tree;
static int *cover_order;
static double (*cover)[12];
static uint8_t *cover_two_sided;
/* the solid's surfaces */
static struct box_node *surface_tree;
static int *surface_order;
static float (*surface_sorted)[9];

static void build_trees(
	void)
{
	int count = 0, used = 1;

	cover_order = allocate(triangle_count * sizeof(int));
	for (int i = 0; i < triangle_count; i++)
		if (!(batch_flags[triangle_batch[i]] & FLAGS_NOT_COVER))
			cover_order[count++] = i;
	cover_tree = allocate((2 * count + 2) * sizeof(*cover_tree));
	build_tree(cover_tree, &used, 0, triangles, cover_order, 0, count);
	cover = allocate(count * sizeof(*cover));
	cover_two_sided = allocate(count);
	for (int i = 0; i < count; i++)
	{
		const float *triangle = triangles[cover_order[i]];
		double *c = cover[i];

		for (int k = 0; k < 3; k++)
		{
			c[k] = triangle[k];
			c[3 + k] = triangle[3 + k] - triangle[k];
			c[6 + k] = triangle[6 + k] - triangle[k];
		}
		c[9] = c[4] * c[8] - c[5] * c[7];
		c[10] = c[5] * c[6] - c[3] * c[8];
		c[11] = c[3] * c[7] - c[4] * c[6];
		cover_two_sided[i] = (batch_flags[triangle_batch[cover_order[i]]] & FLAG_TWO_SIDED) != 0;
	}
	used = 1;
	surface_order = allocate(surface_count * sizeof(int));
	for (int i = 0; i < surface_count; i++)
		surface_order[i] = i;
	surface_tree = allocate((2 * surface_count + 2) * sizeof(*surface_tree));
	build_tree(surface_tree, &used, 0, surfaces, surface_order, 0, surface_count);
	surface_sorted = allocate(surface_count * sizeof(*surface_sorted));
	for (int i = 0; i < surface_count; i++)
		memcpy(surface_sorted[i], surfaces[surface_order[i]], sizeof(*surface_sorted));
}

/* the part of a segment in a node's box? */
static int segment_meets(
	const struct box_node *node,
	const double *point,
	const double *inverse,
	double t0,
	double t1)
{
	for (int k = 0; k < 3; k++)
	{
		double x = (node->low[k] - 1e-4 - point[k]) * inverse[k], y = (node->high[k] + 1e-4 - point[k]) * inverse[k];

		if (x > y)
		{
			double z = x;

			x = y;
			y = z;
		}
		if (x > t0)
			t0 = x;
		if (y < t1)
			t1 = y;
	}
	return t0 <= t1;
}

/* a drawn, opaque front face on point + t * direction, t0 < t < t1: its
triangle, or -1; the nearest one when *nearest is asked for */
static int cover_hit(
	const double *point,
	const double *direction,
	double t0,
	double t1,
	double *nearest)
{
	int stack[64], depth = 0, best = -1;
	double inverse[3];

	for (int k = 0; k < 3; k++)
		inverse[k] = 1 / (fabs(direction[k]) < 1e-12 ? (direction[k] < 0 ? -1e-12 : 1e-12) : direction[k]);
	stack[depth++] = 0;
	while (depth)
	{
		const struct box_node *node = &cover_tree[stack[--depth]];

		if (!segment_meets(node, point, inverse, t0, t1))
			continue;
		if (!node->count)
		{
			stack[depth++] = node->first;
			stack[depth++] = node->first + 1;
			continue;
		}
		for (int i = node->first; i < node->first + node->count; i++)
		{
			const double *c = cover[i];
			double facing = direction[0] * c[9] + direction[1] * c[10] + direction[2] * c[11], s[3], q[3], t, u, v;

			if (facing >= 0 && !(cover_two_sided[i] && facing > 0))
				continue;
			for (int k = 0; k < 3; k++)
				s[k] = point[k] - c[k];
			t = -(s[0] * c[9] + s[1] * c[10] + s[2] * c[11]) / facing;
			if (!(t > t0 && t < t1))
				continue;
			q[0] = s[1] * direction[2] - s[2] * direction[1];
			q[1] = s[2] * direction[0] - s[0] * direction[2];
			q[2] = s[0] * direction[1] - s[1] * direction[0];
			u = -(q[0] * c[6] + q[1] * c[7] + q[2] * c[8]) / facing;
			v = (q[0] * c[3] + q[1] * c[4] + q[2] * c[5]) / facing;
			if (u < -1e-9 || v < -1e-9 || u + v > 1 + 1e-9)
				continue;
			if (!nearest)
				return cover_order[i];
			best = cover_order[i];
			*nearest = t1 = t;
		}
	}
	return best;
}

/* ---------- voxels: how deep in the solid, how far from air and holes */

enum
{
	VOXEL_UNKNOWN,
	VOXEL_SURFACE,
	VOXEL_SOLID,
	VOXEL_AIR,
	VOXEL_HOLE
};

static float voxel_origin[3];
static int voxel_count[3];
/* distances in voxels (the larger of the axes'): 0 outside the kind; k: all
voxels nearer than k are of the kind (solid, air) or are not (hole) */
static uint8_t *solid_depth, *air_depth, *hole_distance;

static size_t voxel_index(
	int x,
	int y,
	int z)
{
	return ((size_t)x * voxel_count[1] + y) * voxel_count[2] + z;
}

/* in a line: each place's smallest, over all places j, of the larger of
in[j] and the way to j. Forward, then back: from a place to the next it grows
by one at most, and it stays where a place with such a value lies near
enough. last: by value, the last place with it */
static void spread_line(
	uint8_t *line,
	uint8_t *in,
	size_t step,
	int count)
{
	for (int k = 0; k < count; k++)
		in[k] = line[step * k] < 250 ? line[step * k] : 250;
	for (int back = 0; back < 2; back++)
	{
		int last[252], best = 250, near = -1000;

		for (int v = 0; v < 252; v++)
			last[v] = -1000;
		for (int k = 0; k < count; k++)
		{
			int at = back ? count - 1 - k : k, value = in[at];

			/* (near: the last place whose value is best or less) */
			if (best < 250 && k - near > best)
			{
				best++;
				near = last[best] > near ? last[best] : near;
			}
			if (value <= best)
			{
				best = value;
				near = k;
			}
			last[value] = k;
			if (!back || best < line[step * at])
				line[step * at] = best;
		}
	}
}

/* 0 at a set, 255 elsewhere -> the distance to it, 250 at most */
static void spread_distance(
	uint8_t *field)
{
	size_t step[3] = {(size_t)voxel_count[1] * voxel_count[2], (size_t)voxel_count[2], 1};

	for (int axis = 2; axis >= 0; axis--)
	{
		int a = (axis + 1) % 3, b = (axis + 2) % 3;
		uint8_t *in = allocate(voxel_count[axis]);

		for (int i = 0; i < voxel_count[a]; i++)
			for (int j = 0; j < voxel_count[b]; j++)
				spread_line(field + step[a] * i + step[b] * j, in, step[axis], voxel_count[axis]);
		free(in);
	}
}

/* the voxels that a surface's box meets */
static void surface_voxels(
	const float *triangle,
	int *first,
	int *last)
{
	float low[3], high[3];

	triangle_box(triangle, low, high);
	for (int k = 0; k < 3; k++)
	{
		first[k] = (int)floorf((low[k] - voxel_origin[k]) / VOXEL - 1e-3f);
		last[k] = (int)floorf((high[k] - voxel_origin[k]) / VOXEL + 1e-3f);
		if (first[k] < 0)
			first[k] = 0;
		if (last[k] >= voxel_count[k])
			last[k] = voxel_count[k] - 1;
	}
}

static void mark_surface(
	uint8_t *state,
	const float *triangle,
	int mark)
{
	int a[3], b[3];

	surface_voxels(triangle, a, b);
	for (int x = a[0]; x <= b[0]; x++)
	{
		for (int y = a[1]; y <= b[1]; y++)
		{
			for (int z = a[2]; z <= b[2]; z++)
			{
				uint8_t *voxel = &state[voxel_index(x, y, z)];
				double centre[3] = {voxel_origin[0] + (x + .5) * VOXEL, voxel_origin[1] + (y + .5) * VOXEL,
					voxel_origin[2] + (z + .5) * VOXEL};

				if (*voxel != mark && triangle_meets_cube(centre, VOXEL * .5 + 1e-3, triangle))
					*voxel = mark;
			}
		}
	}
}

/* each point of a surface (every COVER) must lie under a drawn, opaque front
face: the segment through it from COVER before to COVER behind. A point beside
an edge may miss both faces by the vertices' rounding to 1/64: one of five
segments .02 apart must be blocked */
static void mark_holes(
	uint8_t *state,
	int surface)
{
	const float *triangle = surfaces[surface];
	double e1[3], e2[3], n[3], u[3], w[3], length, l1, longest = 0;
	int steps;

	triangle_normal(triangle, n);
	length = sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
	if (length < 1e-9)
		return;
	for (int k = 0; k < 3; k++)
	{
		n[k] /= length;
		e1[k] = triangle[3 + k] - triangle[k];
		e2[k] = triangle[6 + k] - triangle[k];
		longest = fmax(longest, fmax(fabs(e1[k]), fmax(fabs(e2[k]), fabs(e1[k] - e2[k]))));
	}
	l1 = sqrt(e1[0] * e1[0] + e1[1] * e1[1] + e1[2] * e1[2]);
	for (int k = 0; k < 3; k++)
		u[k] = e1[k] / l1;
	w[0] = n[1] * u[2] - n[2] * u[1];
	w[1] = n[2] * u[0] - n[0] * u[2];
	w[2] = n[0] * u[1] - n[1] * u[0];
	steps = (int)ceil(longest * 1.8 / COVER) + 1;
	if (steps > 4000)
		steps = 4000;
	for (int x = 0; x <= steps; x++)
	{
		for (int y = 0; x + y <= steps; y++)
		{
			double p[3], inward[3], away = 0, move;
			int covered = 0;

			/* (a little inward: an edge belongs to its neighbour too) */
			for (int k = 0; k < 3; k++)
			{
				p[k] = triangle[k] + e1[k] * x / steps + e2[k] * y / steps;
				inward[k] = triangle[k] + (e1[k] + e2[k]) / 3 - p[k];
				away += inward[k] * inward[k];
			}
			away = sqrt(away);
			move = away < .06 ? .5 : .03 / away;
			for (int k = 0; k < 3; k++)
				p[k] += inward[k] * move;
			for (int q = 0; q < 5 && !covered; q++)
			{
				double from[3], direction[3];

				for (int k = 0; k < 3; k++)
				{
					double beside = q == 1 ? .02 * u[k] : q == 2 ? -.02 * u[k] : q == 3 ? .02 * w[k] : q == 4 ?
						-.02 * w[k] : 0;

					from[k] = p[k] + beside + n[k] * COVER;
					direction[k] = -n[k] * 2 * COVER;
				}
				covered = cover_hit(from, direction, 0, 1, NULL) >= 0;
			}
			if (covered)
				continue;
			surface_bare[surface] = 1;
			for (int q = 0; q < 8; q++)
			{
				int at[3], inside = 1;

				for (int k = 0; k < 3; k++)
				{
					at[k] = (int)floor((p[k] + ((q >> k & 1) ? .06 : -.06) - voxel_origin[k]) / VOXEL);
					inside &= at[k] >= 0 && at[k] < voxel_count[k];
				}
				if (inside)
					state[voxel_index(at[0], at[1], at[2])] = VOXEL_HOLE;
			}
		}
	}
}

static void make_voxels(
	const float *low,
	const float *high)
{
	size_t total = 1;
	uint8_t *state;

	for (int k = 0; k < 3; k++)
	{
		voxel_origin[k] = floorf(low[k] / VOXEL) * VOXEL - 2 * VOXEL;
		voxel_count[k] = (int)ceilf((high[k] - voxel_origin[k]) / VOXEL) + 2;
		total *= voxel_count[k];
	}
	state = allocate(total);
	surface_bare = allocate(surface_count);
	for (int i = 0; i < surface_count; i++)
		mark_surface(state, surfaces[i], VOXEL_SURFACE);
	for (int x = 0; x < voxel_count[0]; x++)
	{
		for (int y = 0; y < voxel_count[1]; y++)
		{
			int kind = VOXEL_UNKNOWN;

			for (int z = 0; z < voxel_count[2]; z++)
			{
				uint8_t *voxel = &state[voxel_index(x, y, z)];

				if (*voxel == VOXEL_SURFACE)
				{
					kind = VOXEL_UNKNOWN;
					continue;
				}
				if (kind == VOXEL_UNKNOWN)
				{
					float centre[3] = {voxel_origin[0] + (x + .5f) * VOXEL, voxel_origin[1] + (y + .5f) * VOXEL,
						voxel_origin[2] + (z + .5f) * VOXEL};

					kind = in_solid(centre) ? VOXEL_SOLID : VOXEL_AIR;
				}
				*voxel = kind;
			}
		}
	}
	/* solid beside air with no surface between them: holes, both */
	for (int x = 0; x + 1 < voxel_count[0]; x++)
	{
		for (int y = 0; y + 1 < voxel_count[1]; y++)
		{
			for (int z = 0; z + 1 < voxel_count[2]; z++)
			{
				size_t here = voxel_index(x, y, z), next[3] = {voxel_index(x + 1, y, z), voxel_index(x, y + 1, z), here + 1};

				for (int k = 0; k < 3; k++)
				{
					if ((state[here] == VOXEL_SOLID && state[next[k]] == VOXEL_AIR) ||
						(state[here] == VOXEL_AIR && state[next[k]] == VOXEL_SOLID))
						state[here] = state[next[k]] = VOXEL_HOLE;
				}
			}
		}
	}
	/* the sky's surfaces are never drawn */
	for (int i = surface_count - sky_count; i < surface_count; i++)
		mark_surface(state, surfaces[i], VOXEL_HOLE);
	for (int i = 0; i < surface_count - sky_count; i++)
		mark_holes(state, i);
	solid_depth = allocate(total);
	air_depth = allocate(total);
	hole_distance = allocate(total);
	for (size_t i = 0; i < total; i++)
	{
		solid_depth[i] = state[i] == VOXEL_SOLID ? 255 : 0;
		air_depth[i] = state[i] == VOXEL_AIR ? 255 : 0;
		hole_distance[i] = state[i] == VOXEL_HOLE ? 0 : 255;
	}
	spread_distance(solid_depth);
	spread_distance(air_depth);
	spread_distance(hole_distance);
	free(state);
}

/* ---------- the batches: a tree over all, then over each one's triangles */

struct part
{
	float centre[3], half[3];
	/* the children; triangle >= 0: a leaf; batch -1: several */
	int a, b, batch, triangle;
};

static struct part *parts;
static int part_count, all_parts;
static int *batch_part, **batch_triangles, *batch_size;
/* an overlay is drawn where the batch before it is: it takes that one's bit
(1); a batch without triangles (2) */
static uint8_t *batch_follows;
static int box_axis;

static int by_box(
	const void *a,
	const void *b)
{
	const int16_t *p = batch_box[*(const int *)a], *q = batch_box[*(const int *)b];

	return (p[box_axis] + p[3 + box_axis]) - (q[box_axis] + q[3 + box_axis]);
}

static int split_triangles(
	int *list,
	int count,
	int batch)
{
	int me = part_count++, axis = 0;
	struct part part = {.a = -1, .b = -1, .batch = batch, .triangle = -1};
	float low[3] = {FLT_MAX, FLT_MAX, FLT_MAX}, high[3] = {-FLT_MAX, -FLT_MAX, -FLT_MAX};

	for (int i = 0; i < count; i++)
	{
		float l[3], h[3];

		triangle_box(triangles[list[i]], l, h);
		for (int k = 0; k < 3; k++)
		{
			low[k] = fminf(low[k], l[k]);
			high[k] = fmaxf(high[k], h[k]);
		}
	}
	for (int k = 0; k < 3; k++)
	{
		part.centre[k] = (low[k] + high[k]) / 2;
		part.half[k] = (high[k] - low[k]) / 2;
	}
	if (count == 1)
		part.triangle = list[0];
	else
	{
		for (int k = 1; k < 3; k++)
			if (part.half[k] > part.half[axis])
				axis = k;
		sorted_triangles = triangles;
		sort_axis = axis;
		qsort(list, count, sizeof(int), by_centre);
		part.a = split_triangles(list, count / 2, batch);
		part.b = split_triangles(list + count / 2, count - count / 2, batch);
	}
	parts[me] = part;
	return me;
}

static int split_batches(
	int *list,
	int count)
{
	int me, axis = 0, low[3] = {99999, 99999, 99999}, high[3] = {-99999, -99999, -99999};
	struct part part = {.batch = -1, .triangle = -1};

	if (count == 1)
		return batch_part[list[0]];
	me = part_count++;
	for (int i = 0; i < count; i++)
	{
		for (int k = 0; k < 3; k++)
		{
			int centre = batch_box[list[i]][k] + batch_box[list[i]][3 + k];

			low[k] = centre < low[k] ? centre : low[k];
			high[k] = centre > high[k] ? centre : high[k];
		}
	}
	for (int k = 1; k < 3; k++)
		if (high[k] - low[k] > high[axis] - low[axis])
			axis = k;
	box_axis = axis;
	qsort(list, count, sizeof(int), by_box);
	part.a = split_batches(list, count / 2);
	part.b = split_batches(list + count / 2, count - count / 2);
	for (int k = 0; k < 3; k++)
	{
		const struct part *a = &parts[part.a], *b = &parts[part.b];
		float l = fminf(a->centre[k] - a->half[k], b->centre[k] - b->half[k]);
		float h = fmaxf(a->centre[k] + a->half[k], b->centre[k] + b->half[k]);

		part.centre[k] = (l + h) / 2;
		part.half[k] = (h - l) / 2;
	}
	parts[me] = part;
	return me;
}

static void make_parts(
	void)
{
	int *list = allocate(batch_count * sizeof(int)), count = 0;

	parts = allocate((2 * triangle_count + 2 * batch_count + 4) * sizeof(*parts));
	batch_part = allocate(batch_count * sizeof(int));
	batch_size = allocate(batch_count * sizeof(int));
	batch_triangles = allocate(batch_count * sizeof(int *));
	batch_follows = allocate(batch_count);
	for (int i = 0; i < triangle_count; i++)
		batch_size[triangle_batch[i]]++;
	for (int b = 0; b < batch_count; b++)
	{
		batch_triangles[b] = allocate(batch_size[b] * sizeof(int));
		batch_size[b] = 0;
	}
	for (int i = 0; i < triangle_count; i++)
		batch_triangles[triangle_batch[i]][batch_size[triangle_batch[i]]++] = i;
	for (int b = 0; b < batch_count; b++)
	{
		int *own;

		batch_part[b] = -1;
		if ((batch_flags[b] & FLAG_OVERLAY) && b && batch_size[b] == batch_size[b - 1] &&
			!memcmp(batch_box[b], batch_box[b - 1], sizeof(*batch_box)))
		{
			batch_follows[b] = 1;
			continue;
		}
		if (!batch_size[b])
		{
			batch_follows[b] = 2;
			continue;
		}
		own = allocate(batch_size[b] * sizeof(int));
		memcpy(own, batch_triangles[b], batch_size[b] * sizeof(int));
		batch_part[b] = split_triangles(own, batch_size[b], b);
		free(own);
		list[count++] = b;
	}
	all_parts = split_batches(list, count);
	free(list);
}

/* ---------- the proofs */

/* a box, SLACK larger, that no surface of the solid meets and whose middle is
solid: wholly solid */
static int solid_box(
	const float *centre,
	const float *half)
{
	static const double middle[3] = {0, 0, 0};
	int stack[64], depth = 0;
	float size[3] = {half[0] + SLACK, half[1] + SLACK, half[2] + SLACK};

	if (!in_solid(centre))
		return 0;
	stack[depth++] = 0;
	while (depth)
	{
		const struct box_node *node = &surface_tree[stack[--depth]];
		int apart = 0;

		for (int k = 0; k < 3; k++)
			apart |= node->low[k] > centre[k] + size[k] || node->high[k] < centre[k] - size[k];
		if (apart)
			continue;
		if (!node->count)
		{
			stack[depth++] = node->first;
			stack[depth++] = node->first + 1;
			continue;
		}
		for (int i = node->first; i < node->first + node->count; i++)
		{
			float scaled[9];

			/* (scaled, so that the box is a cube) */
			for (int v = 0; v < 9; v++)
				scaled[v] = (surface_sorted[i][v] - centre[v % 3]) / size[v % 3];
			if (triangle_meets_cube(middle, 1, scaled))
				return 0;
		}
	}
	return 1;
}

/* the drawn surfaces of one plane, a group: laid flat on the plane's largest
axis */
static int group_count, *group_first, *surface_group;
static double (*group_plane)[4], (*flat_triangle)[6];
static float (*flat_box)[4];
static uint8_t *group_axis;

static int by_plane(
	const void *a,
	const void *b)
{
	int p = *(const int *)a, q = *(const int *)b;

	return surface_plane[p] != surface_plane[q] ? (surface_plane[p] < surface_plane[q] ? -1 : 1) : p - q;
}

static void make_groups(
	void)
{
	int count = 0, *order = allocate(surface_count * sizeof(int));

	surface_group = allocate(surface_count * sizeof(int));
	for (int i = 0; i < surface_count; i++)
	{
		surface_group[i] = -1;
		if (i < surface_count - sky_count && !surface_bare[i])
			order[count++] = i;
	}
	qsort(order, count, sizeof(int), by_plane);
	group_first = allocate((count + 2) * sizeof(int));
	group_plane = allocate((count + 1) * sizeof(*group_plane));
	group_axis = allocate(count + 1);
	flat_triangle = allocate((count + 1) * sizeof(*flat_triangle));
	flat_box = allocate((count + 1) * sizeof(*flat_box));
	for (int i = 0; i < count; i++)
	{
		int surface = order[i], u, v;
		double *flat = flat_triangle[i], area;
		float *box = flat_box[i];

		if (!i || surface_plane[surface] != surface_plane[order[i - 1]])
		{
			const float *plane = planes[surface_plane[surface] >> 1];
			double side = surface_plane[surface] & 1 ? -1 : 1, x = fabs(plane[0]), y = fabs(plane[1]), z = fabs(plane[2]);

			group_first[group_count] = i;
			for (int k = 0; k < 4; k++)
				group_plane[group_count][k] = side * plane[k];
			group_axis[group_count] = z >= x && z >= y ? 2 : y >= x ? 1 : 0;
			group_count++;
		}
		surface_group[surface] = group_count - 1;
		u = (group_axis[group_count - 1] + 1) % 3;
		v = (group_axis[group_count - 1] + 2) % 3;
		box[0] = box[1] = FLT_MAX;
		box[2] = box[3] = -FLT_MAX;
		for (int k = 0; k < 3; k++)
		{
			double p = surfaces[surface][k * 3 + u], q = surfaces[surface][k * 3 + v];

			flat[k * 2] = p;
			flat[k * 2 + 1] = q;
			box[0] = fminf(box[0], p);
			box[1] = fminf(box[1], q);
			box[2] = fmaxf(box[2], p);
			box[3] = fmaxf(box[3], q);
		}
		area = (flat[2] - flat[0]) * (flat[5] - flat[1]) - (flat[4] - flat[0]) * (flat[3] - flat[1]);
		if (area < 0)
		{
			for (int k = 0; k < 2; k++)
			{
				double swap = flat[2 + k];

				flat[2 + k] = flat[4 + k];
				flat[4 + k] = swap;
			}
		}
	}
	group_first[group_count] = count;
	free(order);
}

static int by_place(
	const void *a,
	const void *b)
{
	const double *p = a, *q = b;

	return p[0] < q[0] ? -1 : p[0] > q[0] ? 1 : p[1] < q[1] ? -1 : p[1] > q[1];
}

static int turns_right(
	double (*hull)[2],
	int count,
	const double *point)
{
	const double *a = hull[count - 2], *b = hull[count - 1];

	return (b[0] - a[0]) * (point[1] - a[1]) - (b[1] - a[1]) * (point[0] - a[0]) <= 0;
}

/* the points' convex outline, counterclockwise; the last is the first */
static int convex_hull(
	double (*points)[2],
	int count,
	double (*hull)[2])
{
	int size = 0, lower;

	qsort(points, count, sizeof(*points), by_place);
	for (int i = 0; i < count; i++)
	{
		while (size >= 2 && turns_right(hull, size, points[i]))
			size--;
		memcpy(hull[size++], points[i], sizeof(*hull));
	}
	lower = size + 1;
	for (int i = count - 2; i >= 0; i--)
	{
		while (size >= lower && turns_right(hull, size, points[i]))
			size--;
		memcpy(hull[size++], points[i], sizeof(*hull));
	}
	return size - 1;
}

/* twice the area of a convex outline's part in a triangle */
static double shared_area(
	double (*outline)[2],
	int count,
	const double *triangle,
	const double *origin)
{
	double clipped[2][200][2], area = 0;
	int now = 0;

	memcpy(clipped[0], outline, count * sizeof(*outline));
	for (int e = 0; e < 3 && count > 2; e++)
	{
		const double *a = triangle + e * 2, *b = triangle + (e + 1) % 3 * 2;
		double (*out)[2] = clipped[1 - now];
		int kept = 0;

		for (int k = 0; k < count; k++)
		{
			const double *p = clipped[now][k], *q = clipped[now][(k + 1) % count];
			double dp = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]);
			double dq = (b[0] - a[0]) * (q[1] - a[1]) - (b[1] - a[1]) * (q[0] - a[0]);

			if (dp >= 0)
			{
				out[kept][0] = p[0];
				out[kept++][1] = p[1];
			}
			if ((dp >= 0) != (dq >= 0))
			{
				double t = dp / (dp - dq);

				out[kept][0] = p[0] + (q[0] - p[0]) * t;
				out[kept++][1] = p[1] + (q[1] - p[1]) * t;
			}
		}
		count = kept;
		now = 1 - now;
	}
	if (count < 3)
		return 0;
	for (int k = 0; k < count; k++)
	{
		const double *p = clipped[now][k], *q = clipped[now][(k + 1) % count];

		area += (p[0] - origin[0]) * (q[1] - origin[1]) - (q[0] - origin[0]) * (p[1] - origin[1]);
	}
	return area;
}

/* a cell's part wholly before a group's plane, a batch's part wholly behind
it, and every crossing between them on the group's surfaces. What is drawn may
stand SLACK before the plane or behind it, where a flat segment is far from
its crossing with the plane itself: so the outline is of the segments' whole
way from SLACK before the plane to SLACK behind it (the 64 between the
corners), and SLACK wider */
static int group_covers(
	int group,
	const float *from,
	const float *from_half,
	const float *to,
	const float *to_half)
{
	const double *plane = group_plane[group];
	double a = -plane[3], b = -plane[3], ra = 0, rb = 0, area = 0, sum = 0;
	double corner_a[8][3], corner_b[8][3], da[8], db[8], points[256][2], hull[520][2];
	double low[2] = {1e30, 1e30}, high[2] = {-1e30, -1e30};
	int u = (group_axis[group] + 1) % 3, v = (group_axis[group] + 2) % 3, count = 0, corners;

	for (int k = 0; k < 3; k++)
	{
		a += plane[k] * from[k];
		b += plane[k] * to[k];
		ra += fabs(plane[k]) * from_half[k];
		rb += fabs(plane[k]) * to_half[k];
	}
	if (a - ra <= SLACK || b + rb >= -SLACK)
		return 0;
	for (int i = 0; i < 8; i++)
	{
		da[i] = db[i] = -plane[3];
		for (int k = 0; k < 3; k++)
		{
			corner_a[i][k] = from[k] + ((i >> k & 1) ? from_half[k] : -from_half[k]);
			corner_b[i][k] = to[k] + ((i >> k & 1) ? to_half[k] : -to_half[k]);
			da[i] += plane[k] * corner_a[i][k];
			db[i] += plane[k] * corner_b[i][k];
		}
	}
	for (int side = -1; side <= 1; side += 2)
	{
		for (int i = 0; i < 8; i++)
		{
			for (int j = 0; j < 8; j++)
			{
				double t = (da[i] + side * (double)SLACK) / (da[i] - db[j]);

				points[count][0] = corner_a[i][u] + (corner_b[j][u] - corner_a[i][u]) * t;
				points[count++][1] = corner_a[i][v] + (corner_b[j][v] - corner_a[i][v]) * t;
			}
		}
	}
	corners = convex_hull(points, count, hull);
	if (corners < 3 || corners > 60)
		return 0;
	count = 0;
	for (int i = 0; i < corners; i++)
	{
		for (int k = 0; k < 4; k++)
		{
			points[count][0] = hull[i][0] + (k & 1 ? SLACK : -SLACK);
			points[count++][1] = hull[i][1] + (k & 2 ? SLACK : -SLACK);
		}
	}
	count = convex_hull(points, count, hull);
	for (int i = 0; i < count; i++)
	{
		const double *p = hull[i], *q = hull[(i + 1) % count];

		area += p[0] * q[1] - q[0] * p[1];
		for (int k = 0; k < 2; k++)
		{
			low[k] = fmin(low[k], p[k]);
			high[k] = fmax(high[k], p[k]);
		}
	}
	if (area <= 1e-12)
		return 0;
	for (int i = group_first[group]; i < group_first[group + 1] && sum < area; i++)
	{
		const float *box = flat_box[i];

		if (box[0] < high[0] && box[2] > low[0] && box[1] < high[1] && box[3] > low[1])
			sum += shared_area(hull, count, flat_triangle[i], low);
	}
	return sum >= area * (1 - 1e-6) - 1e-12;
}

/* one of the groups that the middle segment enters covers the shaft */
static int plane_covers(
	const float *from,
	const float *from_half,
	const float *to,
	const float *to_half)
{
	int stack[64], depth = 0, tried[12], tries = 0;
	double point[3], direction[3], inverse[3];

	for (int k = 0; k < 3; k++)
	{
		point[k] = from[k];
		direction[k] = to[k] - from[k];
		inverse[k] = 1 / (fabs(direction[k]) < 1e-12 ? 1e-12 : direction[k]);
	}
	stack[depth++] = 0;
	while (depth)
	{
		const struct box_node *node = &surface_tree[stack[--depth]];

		if (!segment_meets(node, point, inverse, 0, 1))
			continue;
		if (!node->count)
		{
			stack[depth++] = node->first;
			stack[depth++] = node->first + 1;
			continue;
		}
		for (int i = node->first; i < node->first + node->count; i++)
		{
			int group = surface_group[surface_order[i]], u, v, k;
			const double *plane;
			const float *triangle = surface_sorted[i];
			double facing, t, x, y, side[3];

			if (group < 0)
				continue;
			plane = group_plane[group];
			facing = direction[0] * plane[0] + direction[1] * plane[1] + direction[2] * plane[2];
			if (facing >= 0)
				continue;
			for (k = 0; k < tries && tried[k] != group; k++)
				;
			if (k < tries)
				continue;
			t = -(point[0] * plane[0] + point[1] * plane[1] + point[2] * plane[2] - plane[3]) / facing;
			if (t <= 0 || t >= 1)
				continue;
			u = (group_axis[group] + 1) % 3;
			v = (group_axis[group] + 2) % 3;
			x = point[u] + direction[u] * t;
			y = point[v] + direction[v] * t;
			for (int e = 0; e < 3; e++)
			{
				const float *a = triangle + e * 3, *b = triangle + (e + 1) % 3 * 3;

				side[e] = (b[u] - a[u]) * (y - a[v]) - (b[v] - a[v]) * (x - a[u]);
			}
			if (!((side[0] >= 0 && side[1] >= 0 && side[2] >= 0) || (side[0] <= 0 && side[1] <= 0 && side[2] <= 0)))
				continue;
			if (group_covers(group, from, from_half, to, to_half))
				return 1;
			if (tries == 12)
				return 0;
			tried[tries++] = group;
		}
	}
	return 0;
}

/* every segment from a cell's part to a batch's part passes a wholly solid
box before any hole: a walk along the middle segment, in voxels, by the
distances (the box there is as wide as both parts' boxes, by its fraction) */
static int solid_blocks(
	const float *from,
	const float *from_half,
	const float *to,
	const float *to_half,
	int exact)
{
	float try_at[4], try_depth[4], last_try = -1, t = 0;
	float start[3], step[3], half[3], grow[3], length = 0, widest = 0, reach;
	int tries = 0;
	/* the segments are in the air here, or have been in it since the last
	hole (the eye is) */
	int clean = 1;

	for (int k = 0; k < 3; k++)
	{
		start[k] = (from[k] - voxel_origin[k]) / VOXEL;
		step[k] = (to[k] - from[k]) / VOXEL;
		half[k] = from_half[k] / VOXEL;
		grow[k] = (to_half[k] - from_half[k]) / VOXEL;
		length = fmaxf(length, fabsf(step[k]));
		widest = fmaxf(widest, fabsf(grow[k]));
	}
	reach = fmaxf(length + widest, 1e-3f);
	for (;;)
	{
		int at[3];
		float radius = 0, hole, move;
		size_t voxel;

		for (int k = 0; k < 3; k++)
		{
			at[k] = (int)floorf(start[k] + step[k] * t);
			if (at[k] < 0 || at[k] >= voxel_count[k])
				return 0;
			radius = fmaxf(radius, half[k] + grow[k] * t);
		}
		voxel = voxel_index(at[0], at[1], at[2]);
		hole = hole_distance[voxel] - 1 - radius;
		if (hole < .5f)
		{
			clean = 0;
			move = .5f;
		}
		else
		{
			if (!clean && air_depth[voxel] - 1 >= radius)
				clean = 1;
			if (!clean)
				move = fmaxf(.5f, fminf(radius - (air_depth[voxel] - 1), hole));
			else
			{
				float missing;

				if (solid_depth[voxel])
				{
					missing = radius + SLACK / VOXEL - (solid_depth[voxel] - 1);
					if (missing <= 0)
						return 1;
					if (exact)
					{
						/* the four deepest places, for the exact test */
						int slot = -1;

						if (tries && (t - last_try) * reach < 1.5f)
						{
							if (-missing > try_depth[tries - 1])
								slot = tries - 1;
						}
						else if (tries < 4)
							slot = tries++;
						else
						{
							slot = 0;
							for (int q = 1; q < 4; q++)
								if (try_depth[q] < try_depth[slot])
									slot = q;
							if (try_depth[slot] >= -missing)
								slot = -1;
						}
						if (slot >= 0)
						{
							try_at[slot] = t;
							try_depth[slot] = -missing;
						}
						last_try = t;
						if (missing > 1)
							missing = 1;
					}
				}
				else
				{
					missing = radius + air_depth[voxel];
					if (exact)
						missing = fminf(missing, fmaxf(.5f, air_depth[voxel]));
				}
				move = fminf(fmaxf(missing, .5f), hole);
			}
		}
		if (t >= 1)
			break;
		t += move / reach;
		if (t > 1)
			t = 1;
	}
	for (int q = 0; q < tries; q++)
	{
		float centre[3], size[3];

		for (int k = 0; k < 3; k++)
		{
			centre[k] = from[k] + (to[k] - from[k]) * try_at[q];
			size[k] = from_half[k] + (to_half[k] - from_half[k]) * try_at[q];
		}
		if (solid_box(centre, size))
			return 1;
	}
	return 0;
}

/* has a triangle a back, a side from which it is never seen?  Not one of a
two-sided material.  And not one that is no wider than its corners are rounded:
the side that it faces is chance, or it has no area and faces nowhere.  A
converted level has such ones, thin triangles of the map with their corners
rounded, above all where a long edge meets several short ones, and the N64 can
draw their pixels from either side. */
static int has_back(
	const float *triangle,
	int batch)
{
	double normal[3], longest = 0;

	if (batch_flags[batch] & FLAG_TWO_SIDED)
		return 0;
	triangle_normal(triangle, normal);
	for (int i = 0; i < 3; i++)
	{
		double length = 0;

		for (int k = 0; k < 3; k++)
		{
			double q = triangle[(i + 1) % 3 * 3 + k] - triangle[i * 3 + k];

			length += q * q;
		}
		longest = fmax(longest, length);
	}
	/* (the normal's length is the longest side by the width) */
	return normal[0] * normal[0] + normal[1] * normal[1] + normal[2] * normal[2] > longest * ROUNDED * ROUNDED;
}

/* a cell's part wholly behind a triangle */
static int behind(
	const float *centre,
	const float *half,
	const float *triangle)
{
	double normal[3], distance = 0, reach = 0;

	triangle_normal(triangle, normal);
	for (int k = 0; k < 3; k++)
	{
		distance += normal[k] * (centre[k] - triangle[k]);
		reach += fabs(normal[k]) * half[k];
	}
	return distance + reach <= 0;
}

/* a part of the batches' tree, or a piece of one triangle, proven hidden from
a cell's part; both are halved, *steps times at most. With probing it goes on
with one of the halves alone, by chance: a 0 then is a 0 of the whole too, found
long before the whole search comes to it */
static _Thread_local float smallest = SMALLEST;
static _Thread_local struct random *probing;

static int prove(
	const float *centre,
	const float *half,
	int part_index,
	const float *triangle,
	int back,
	long *steps)
{
	const struct part *part = triangle ? NULL : &parts[part_index];
	const float *whole = triangle;
	float to[3], to_half[3], cell_size, part_size;

	if ((*steps)-- <= 0)
		return 0;
	if (part)
	{
		memcpy(to, part->centre, sizeof(to));
		memcpy(to_half, part->half, sizeof(to_half));
		if (part->triangle >= 0)
		{
			triangle = triangles[part->triangle];
			back = has_back(triangle, part->batch);
		}
	}
	else
	{
		float low[3], high[3];

		triangle_box(triangle, low, high);
		for (int k = 0; k < 3; k++)
		{
			to[k] = (low[k] + high[k]) / 2;
			to_half[k] = (high[k] - low[k]) / 2;
		}
	}
	if (triangle && back && behind(centre, half, triangle))
		return 1;
	cell_size = fmaxf(half[0], fmaxf(half[1], half[2]));
	part_size = fmaxf(to_half[0], fmaxf(to_half[1], to_half[2]));
	if (solid_blocks(centre, half, to, to_half, fmaxf(cell_size, part_size) <= EXACT_SIZE) ||
		plane_covers(centre, half, to, to_half) || not_asked(centre, half, 0))
		return 1;
	if (cell_size <= smallest && part_size <= smallest)
		return 0;
	if ((cell_size > part_size && cell_size > smallest) || part_size <= smallest)
	{
		float c[3] = {centre[0], centre[1], centre[2]}, h[3] = {half[0], half[1], half[2]};
		int axis = 0;

		for (int k = 1; k < 3; k++)
			if (half[k] > half[axis])
				axis = k;
		h[axis] *= .5f;
		if (probing)
		{
			c[axis] = centre[axis] + (random_bits(probing) >> 20 & 1 ? h[axis] : -h[axis]);
			return prove(c, h, part_index, whole, back, steps);
		}
		c[axis] = centre[axis] + h[axis];
		if (!prove(c, h, part_index, whole, back, steps))
			return 0;
		c[axis] = centre[axis] - h[axis];
		return prove(c, h, part_index, whole, back, steps);
	}
	if (!triangle && probing)
		return prove(centre, half, random_bits(probing) >> 20 & 1 ? part->a : part->b, NULL, 0, steps);
	if (!triangle)
		return prove(centre, half, part->a, NULL, 0, steps) && prove(centre, half, part->b, NULL, 0, steps);
	{
		/* the triangle in two at its longest edge's middle */
		float a[9], b[9], middle[3], longest = -1;
		int edge = 0, next;

		for (int i = 0; i < 3; i++)
		{
			float length = 0;

			for (int k = 0; k < 3; k++)
			{
				float q = triangle[((i + 1) % 3) * 3 + k] - triangle[i * 3 + k];

				length += q * q;
			}
			if (length > longest)
			{
				longest = length;
				edge = i;
			}
		}
		next = (edge + 1) % 3;
		for (int k = 0; k < 3; k++)
			middle[k] = (triangle[edge * 3 + k] + triangle[next * 3 + k]) / 2;
		memcpy(a, triangle, sizeof(a));
		memcpy(b, triangle, sizeof(b));
		memcpy(a + next * 3, middle, sizeof(middle));
		memcpy(b + edge * 3, middle, sizeof(middle));
		if (probing)
			return prove(centre, half, 0, random_bits(probing) >> 20 & 1 ? a : b, back, steps);
		return prove(centre, half, 0, a, back, steps) && prove(centre, half, 0, b, back, steps);
	}
}

/* ---------- the cells */

static float cell_origin[3], cell_size[3];
static int cell_count[3];
/* by cell: the floors that people get to with this cell's air above them */
static int32_t *cell_floors;
/* how much of the time people look from it: by the floors under it */
static double *cell_use;
static uint8_t *cell_rows, *cell_open;
static int *cell_list, cells_listed, next_cell;
static uint64_t seed = 1;
/* the first of the boxes of air (batch_count: none) */
static int first_target;
static pthread_mutex_t next_lock = PTHREAD_MUTEX_INITIALIZER;

/* floors by column of FLOOR_STEP: heights, and how level (the normal's z) */
struct floors
{
	int width, depth, count, room;
	int *first, *column;
	float *height, *level;
};

static void find_floors(
	struct floors *floors)
{
	static const double down[3] = {0, 0, -1};
	float top = cell_origin[2] + cell_count[2] * cell_size[2] - .01f, bottom = cell_origin[2] - .01f;

	floors->width = cell_count[0] * (int)(cell_size[0] / FLOOR_STEP);
	floors->depth = cell_count[1] * (int)(cell_size[1] / FLOOR_STEP);
	floors->first = allocate((floors->width * floors->depth + 1) * sizeof(int));
	floors->room = 1 << 16;
	floors->height = allocate(floors->room * sizeof(float));
	floors->level = allocate(floors->room * sizeof(float));
	for (int i = 0; i < floors->width * floors->depth; i++)
	{
		double point[3] = {cell_origin[0] + (i / floors->depth + .5f) * FLOOR_STEP + .013,
			cell_origin[1] + (i % floors->depth + .5f) * FLOOR_STEP + .017, top};

		floors->first[i] = floors->count;
		for (int k = 0; k < 40 && point[2] > bottom; k++)
		{
			double t, z, normal[3];
			int triangle = cover_hit(point, down, 0, point[2] - bottom, &t);
			float above[3];

			if (triangle < 0)
				break;
			z = point[2] - t;
			above[0] = point[0];
			above[1] = point[1];
			above[2] = z + .3f;
			if (!in_solid(above))
			{
				if (floors->count == floors->room)
				{
					floors->room *= 2;
					floors->height = realloc(floors->height, floors->room * sizeof(float));
					floors->level = realloc(floors->level, floors->room * sizeof(float));
				}
				triangle_normal(triangles[triangle], normal);
				floors->height[floors->count] = z;
				floors->level[floors->count++] = fabs(normal[2]) /
					sqrt(normal[0] * normal[0] + normal[1] * normal[1] + normal[2] * normal[2]);
			}
			point[2] = z - .05;
		}
	}
	floors->first[floors->width * floors->depth] = floors->count;
	floors->column = allocate((floors->count + 1) * sizeof(int));
	for (int i = 0; i < floors->width * floors->depth; i++)
		for (int k = floors->first[i]; k < floors->first[i + 1]; k++)
			floors->column[k] = i;
}

/* a step from a floor to one beside it: up CLIMB at most and only onto what
can be walked on (45 degrees), down any drop, with no wall between */
static int can_step(
	const struct floors *floors,
	int from,
	int to)
{
	static const double down[3] = {0, 0, -1};
	int x = floors->column[from] / floors->depth, y = floors->column[from] % floors->depth;
	int dx = floors->column[to] / floors->depth - x, dy = floors->column[to] % floors->depth - y;
	float low = floors->height[from], high = floors->height[to], z = fmaxf(low, high) + .35f;
	double a[3] = {cell_origin[0] + (x + .5f) * FLOOR_STEP + .013, cell_origin[1] + (y + .5f) * FLOOR_STEP + .017, z};
	double there[3] = {dx * FLOOR_STEP, dy * FLOOR_STEP, 0}, back[3] = {-there[0], -there[1], 0};
	double b[3] = {a[0] + there[0], a[1] + there[1], z};

	if (high > low + CLIMB || (high > low + .02f && floors->level[to] < .7f))
		return 0;
	if (cover_hit(a, there, 0, 1, NULL) >= 0 || cover_hit(b, back, 0, 1, NULL) >= 0)
		return 0;
	return !(high < low - .4f && cover_hit(b, down, 0, z - high - .05, NULL) >= 0);
}

/* where people get to, from the start places over the drawn floors */
static void find_reached(
	void)
{
	struct floors floors = {0};
	uint8_t *reached;
	int *queue, head = 0, tail = 0, cells = 0, total = cell_count[0] * cell_count[1] * cell_count[2];

	find_floors(&floors);
	reached = allocate(floors.count + 1);
	queue = allocate((floors.count + 1) * sizeof(int));
	for (int s = 0; s < start_count; s++)
	{
		for (int d = 0; d < 9; d++)
		{
			int x = (starts[s][0] - cell_origin[0]) / FLOOR_STEP + d / 3 - 1;
			int y = (starts[s][1] - cell_origin[1]) / FLOOR_STEP + d % 3 - 1;

			if (x < 0 || y < 0 || x >= floors.width || y >= floors.depth)
				continue;
			for (int k = floors.first[x * floors.depth + y]; k < floors.first[x * floors.depth + y + 1]; k++)
			{
				if (!reached[k] && fabsf(floors.height[k] - starts[s][2]) < 1)
				{
					reached[k] = 1;
					queue[tail++] = k;
				}
			}
		}
	}
	while (head < tail)
	{
		int from = queue[head++], x = floors.column[from] / floors.depth, y = floors.column[from] % floors.depth;

		for (int d = 0; d < 9; d++)
		{
			int there_x = x + d / 3 - 1, there_y = y + d % 3 - 1, column = there_x * floors.depth + there_y;

			if (d == 4 || there_x < 0 || there_y < 0 || there_x >= floors.width || there_y >= floors.depth)
				continue;
			for (int to = floors.first[column]; to < floors.first[column + 1]; to++)
			{
				if (!reached[to] && can_step(&floors, from, to))
				{
					reached[to] = 1;
					queue[tail++] = to;
				}
			}
		}
	}
	cell_floors = allocate(total * sizeof(*cell_floors));
	cell_use = allocate(total * sizeof(*cell_use));
	for (int k = 0; k < floors.count; k++)
	{
		int x = (floors.column[k] / floors.depth) / (int)(cell_size[0] / FLOOR_STEP);
		int y = (floors.column[k] % floors.depth) / (int)(cell_size[1] / FLOOR_STEP);
		int low = floorf((floors.height[k] + AIR_LOW - cell_origin[2]) / cell_size[2]);
		int high = floorf((floors.height[k] + AIR_HIGH - cell_origin[2]) / cell_size[2]);

		if (!reached[k])
			continue;
		for (int z = low < 0 ? 0 : low; z <= high && z < cell_count[2]; z++)
		{
			int cell = (x * cell_count[1] + y) * cell_count[2] + z;
			float under = cell_origin[2] + z * cell_size[2] - floors.height[k], over = under + cell_size[2];

			cell_floors[cell]++;
			cell_use[cell] += under <= EYE && over > EYE ? 1. : under < EYE_HIGH && over > EYE_LOW ? .1 : .01;
		}
	}
	cell_list = allocate(total * sizeof(int));
	for (int i = 0; i < total; i++)
		if (cell_floors[i])
			cell_list[cells++] = i;
	cells_listed = cells;
	free(floors.first);
	free(floors.column);
	free(floors.height);
	free(floors.level);
	free(reached);
	free(queue);
}

/* a ray from an eye to a random point of a batch (one in four at a corner) */
static int ray_sees(
	struct random *random,
	const double *eye,
	int batch)
{
	const float *triangle = triangles[batch_triangles[batch][random_bits(random) % batch_size[batch]]];
	double u = random_unit(random), v = random_unit(random), direction[3], length;

	if (u + v > 1)
	{
		u = 1 - u;
		v = 1 - v;
	}
	if (!(random_bits(random) & 3))
	{
		double weight[3];
		int corner;

		u *= .02;
		v *= .02;
		corner = random_bits(random) % 3;
		weight[0] = 1 - u - v;
		weight[1] = u;
		weight[2] = v;
		u = weight[corner];
		v = weight[(corner + 1) % 3];
	}
	for (int k = 0; k < 3; k++)
		direction[k] = triangle[k] * (1 - u - v) + triangle[3 + k] * u + triangle[6 + k] * v - eye[k];
	if (has_back(triangle, batch))
	{
		double normal[3];

		triangle_normal(triangle, normal);
		if (normal[0] * direction[0] + normal[1] * direction[1] + normal[2] * direction[2] >= 0)
			return 0;
	}
	length = sqrt(direction[0] * direction[0] + direction[1] * direction[1] + direction[2] * direction[2]);
	if (length < 1e-3)
		return 1;
	return cover_hit(eye, direction, 1e-6, 1 - 2e-3 / length, NULL) < 0;
}

static int any_unseen(
	int part_index,
	const uint8_t *row)
{
	const struct part *part = &parts[part_index];

	return part->batch >= 0 ? row[part->batch] != SEEN : any_unseen(part->a, row) || any_unseen(part->b, row);
}

/* the batches of a part of their tree that no ray saw: proven together, else
each half, else each batch, with more rays before its last try */
static void prove_batches(
	const float *centre,
	const float *half,
	int part_index,
	uint8_t *row,
	struct random *random,
	double (*eyes)[3],
	int eye_count,
	int top)
{
	const struct part *part = &parts[part_index];
	long steps;

	if (part->batch >= 0)
	{
		if (row[part->batch] == SEEN)
			return;
		steps = FIRST_STEPS;
		if (prove(centre, half, part_index, NULL, 0, &steps))
			return;
		for (int i = 0; i < RAYS * 24; i++)
		{
			if (ray_sees(random, eyes[random_bits(random) % eye_count], part->batch))
			{
				row[part->batch] = SEEN;
				return;
			}
		}
		if (steps <= 0)
		{
			steps = BATCH_STEPS;
			if (prove(centre, half, part_index, NULL, 0, &steps))
				return;
		}
		row[part->batch] = NOT_PROVEN;
		return;
	}
	if (!any_unseen(part_index, row))
		return;
	steps = GROUP_STEPS;
	if (!top && prove(centre, half, part_index, NULL, 0, &steps))
		return;
	prove_batches(centre, half, part->a, row, random, eyes, eye_count, 0);
	prove_batches(centre, half, part->b, row, random, eyes, eye_count, 0);
}

/* a cell's middle, half its size and up to EYES places of its open air; how
many */
static int cell_eyes(
	int cell,
	struct random *random,
	float *centre,
	float *half,
	double (*eyes)[3])
{
	int at[3] = {cell / (cell_count[1] * cell_count[2]), cell / cell_count[2] % cell_count[1], cell % cell_count[2]};
	static const float point_half[3] = {0, 0, 0};
	float low[3];
	int eye_count = 0;

	for (int k = 0; k < 3; k++)
	{
		low[k] = cell_origin[k] + at[k] * cell_size[k];
		centre[k] = low[k] + cell_size[k] / 2;
		/* (a little wider, for the game's rounding at a cell's side) */
		half[k] = cell_size[k] / 2 + .002f;
	}
	for (int i = 0; i < EYES * 8 && eye_count < EYES && (i <= 4000 || eye_count); i++)
	{
		double eye[3];
		float point[3];

		for (int k = 0; k < 3; k++)
			point[k] = eye[k] = low[k] + random_unit(random) * cell_size[k];
		if (!not_asked(point, point_half, 0))
			memcpy(eyes[eye_count++], eye, sizeof(eye));
	}
	return eye_count;
}

static void make_row(
	int cell)
{
	struct random random = {seed * 1000003 + cell * 7919ULL + 1};
	uint8_t *row = cell_rows + (size_t)cell * batch_count;
	double (*eyes)[3] = allocate(EYES * sizeof(*eyes));
	float centre[3], half[3];
	int eye_count;

	for (int i = 0; i < 4; i++)
		random_bits(&random);
	eye_count = cell_eyes(cell, &random, centre, half, eyes);
	if (eye_count)
	{
		cell_open[cell] = 1;
		/* (as if seen: nothing is proven for them) */
		for (int b = 0; b < first_target && first_target < batch_count; b++)
			row[b] = SEEN;
		for (int b = 0; b < batch_count; b++)
			for (int i = 0; i < RAYS && !batch_follows[b] && row[b] != SEEN; i++)
				if (ray_sees(&random, eyes[random_bits(&random) % eye_count], b))
					row[b] = SEEN;
		prove_batches(centre, half, all_parts, row, &random, eyes, eye_count, 1);
		for (int b = 0; b < batch_count; b++)
			if (batch_follows[b] == 1)
				row[b] = row[b - 1];
	}
	free(eyes);
}

/* ---------- the finished cells in a file: a line with the key, then for each
its number, whether it is open + 2 x cell_refined, its row and a
sum of these. What a stop cut off, and all after it, is written anew. A cell's
last record counts; those refined only with --refine */

#define COUNT_SECONDS 30

static FILE *keep;
static uint8_t *cell_done;
static int cells_done;
/* --refine: how often each cell went through refine_cell, and what the next
time is worth (-1: not known yet) */
static uint8_t *cell_refined;
static double *cell_worth, refine_seconds = -1;
/* --from: what each cell may cost once the rows are joined */
static double *cell_most;
static time_t count_said;

static uint32_t record_sum(
	const uint8_t *record)
{
	uint32_t sum = 2166136261u;

	for (int i = 0; i < 5 + batch_count; i++)
		sum = (sum ^ record[i]) * 16777619u;
	return sum;
}

static void open_keep(
	const char *path,
	const char *key,
	size_t total)
{
	size_t size = 4 + 1 + batch_count + 4, length = strlen(key) + 1;
	uint8_t *record = allocate(size > length ? size : length);
	long good = length;

	keep = fopen(path, "r+b");
	if (keep && fread(record, 1, length, keep) == length && !memcmp(record, key, length - 1) && record[length - 1] == '\n')
	{
		while (fread(record, 1, size, keep) == size)
		{
			int32_t cell;
			uint32_t sum;

			memcpy(&cell, record, 4);
			memcpy(&sum, record + 5 + batch_count, 4);
			if (sum != record_sum(record) || cell < 0 || (size_t)cell >= total)
				break;
			good += size;
			if (record[4] > 1 && refine_seconds < 0)
				continue;
			/* (what an earlier run took from its table is not proven: this
			run's may be another one, made because that one was wrong) */
			for (int b = 0; b < batch_count; b++)
				if (record[5 + b] == TAKEN)
					record[5 + b] = NOT_PROVEN;
			cells_done += !cell_done[cell];
			cell_done[cell] = 1;
			cell_open[cell] = record[4] & 1;
			cell_refined[cell] = record[4] >> 1;
			memcpy(cell_rows + (size_t)cell * batch_count, record + 5, batch_count);
		}
		fprintf(stderr, "sight_table: goes on from %d of %d cells\n", cells_done, cells_listed);
	}
	else
	{
		if (keep)
			fclose(keep);
		keep = fopen(path, "wb");
		if (keep)
			fprintf(keep, "%s\n", key);
	}
	if (!keep || fflush(keep) || fseek(keep, good, SEEK_SET))
	{
		perror(path);
		exit(1);
	}
	free(record);
}

/* (under next_lock) */
static void keep_cell(
	int cell)
{
	if (keep)
	{
		size_t size = 4 + 1 + batch_count + 4;
		uint8_t *record = allocate(size);
		int32_t number = cell;
		uint32_t sum;

		memcpy(record, &number, 4);
		record[4] = cell_open[cell] | cell_refined[cell] << 1;
		memcpy(record + 5, cell_rows + (size_t)cell * batch_count, batch_count);
		sum = record_sum(record);
		memcpy(record + 5 + batch_count, &sum, 4);
		if (fwrite(record, 1, size, keep) != size || fflush(keep))
		{
			perror("sight_table: no more cells are kept");
			fclose(keep);
			keep = NULL;
		}
		free(record);
	}
}

/* (under next_lock) */
static void finish_cell(
	int cell)
{
	time_t now = time(NULL);

	keep_cell(cell);
	cells_done++;
	if (now - count_said >= COUNT_SECONDS)
	{
		fprintf(stderr, "sight_table: %d of %d cells\n", cells_done, cells_listed);
		count_said = now;
	}
}

static void *make_rows(
	void *unused)
{
	int cell = -1;

	for (;;)
	{
		pthread_mutex_lock(&next_lock);
		if (cell >= 0)
			finish_cell(cell);
		while (next_cell < cells_listed && cell_done[cell_list[next_cell]])
			next_cell++;
		cell = next_cell < cells_listed ? cell_list[next_cell++] : -1;
		pthread_mutex_unlock(&next_lock);
		if (cell < 0)
			return unused;
		make_row(cell);
	}
}

/* ---------- the file: at most so many rows, the most alike ones joined
(a joined row draws what either did) */

/* ---------- --from and --refine */

static uint32_t get_bits(
	const uint8_t *from,
	int bytes)
{
	uint32_t value = 0;

	while (bytes--)
		value = value << 8 | *from++;
	return value;
}

/* the rows of a table that write_table made from the same level and grid: what
it draws is not proven */
static void read_table(
	const char *path)
{
	int total = cell_count[0] * cell_count[1] * cell_count[2], row_bytes = (batch_count + 7) / 8, rows, taken = 0;
	FILE *file = fopen(path, "rb");
	uint8_t head[48], *data;
	size_t size;

	if (!file || fread(head, 1, sizeof(head), file) != sizeof(head))
	{
		fprintf(stderr, "sight_table: %s: no table\n", path);
		exit(1);
	}
	rows = get_bits(head + 42, 2);
	size = total + (size_t)rows * row_bytes;
	data = allocate(size);
	if (memcmp(head, "H64V", 4) || get_bits(head + 6, 2) != (uint32_t)batch_count || get_bits(head + 8, 4) != level_check ||
		get_bits(head + 44, 2) != (uint32_t)row_bytes)
	{
		fprintf(stderr, "sight_table: %s: made from another level\n", path);
		exit(1);
	}
	for (int k = 0; k < 3; k++)
	{
		uint32_t origin, per_unit;
		float own = 1 / cell_size[k];

		memcpy(&origin, &cell_origin[k], 4);
		memcpy(&per_unit, &own, 4);
		if (get_bits(head + 12 + k * 4, 4) != origin || get_bits(head + 24 + k * 4, 4) != per_unit ||
			get_bits(head + 36 + k * 2, 2) != (uint32_t)cell_count[k])
		{
			fprintf(stderr, "sight_table: %s: made with other cells\n", path);
			exit(1);
		}
	}
	if (fread(data, 1, size, file) != size)
	{
		fprintf(stderr, "sight_table: %s: cut off\n", path);
		exit(1);
	}
	fclose(file);
	for (int i = 0; i < cells_listed; i++)
	{
		int cell = cell_list[i], row = data[cell] - 1;

		if (row < 0 || row >= rows)
			continue;
		/* (a kept cell has what was proven and what a ray saw; one that was
		kept as without open air has nothing) */
		for (int b = 0; b < batch_count; b++)
		{
			uint8_t *state = &cell_rows[(size_t)cell * batch_count + b];

			if (!cell_open[cell])
				*state = NOT_PROVEN;
			if (*state == NOT_PROVEN && !(data[total + (size_t)row * row_bytes + (b >> 3)] & 0x80 >> (b & 7)))
				*state = TAKEN;
		}
		cell_most[cell] = 0;
		for (int b = 0; b < batch_count; b++)
			if (data[total + (size_t)row * row_bytes + (b >> 3)] & 0x80 >> (b & 7))
				cell_most[cell] += (batch_size[b] + 11) * MORE;
		cells_done += !cell_done[cell];
		cell_open[cell] = cell_done[cell] = 1;
		taken++;
	}
	free(data);
	fprintf(stderr, "sight_table: %d of %d cells from %s\n", taken, cells_listed, path);
}

/* what the batches that are not proven cost in a cell: about their triangles,
and 11 for each batch (join_rows' measure) */
static double not_proven_cost(
	int cell)
{
	const uint8_t *row = cell_rows + (size_t)cell * batch_count;
	double cost = 0;

	for (int b = 0; b < batch_count; b++)
		if (row[b] == NOT_PROVEN && !batch_follows[b])
			cost += batch_size[b] + 11;
	return cost;
}

/* prove, but with PROBES looks first at what stops it most of the time */
static int prove_refined(
	const float *centre,
	const float *half,
	int part_index,
	struct random *random,
	long steps)
{
	int found = 1;

	probing = random;
	for (int i = 0; i < PROBES && found; i++)
	{
		long few = steps;

		found = prove(centre, half, part_index, NULL, 0, &few);
	}
	probing = NULL;
	return found && prove(centre, half, part_index, NULL, 0, &steps);
}

/* a cell's batches that are not proven once more: the first time those that
rays find are seen (--from says only what is hidden); then the others are
proven again, each time with parts of half the size. The cost of those that it
hides (not_proven_cost's) */
static double refine_cell(
	int cell)
{
	struct random random = {seed * 1000003 + cell * 7919ULL + 1 + (cell_refined[cell] + 1) * 104729ULL};
	uint8_t *row = cell_rows + (size_t)cell * batch_count;
	double (*eyes)[3] = allocate(EYES * sizeof(*eyes));
	float centre[3], half[3];
	double hidden = 0;
	int eye_count;

	for (int i = 0; i < 4; i++)
		random_bits(&random);
	eye_count = cell_eyes(cell, &random, centre, half, eyes);
	smallest = SMALLEST / (1 << cell_refined[cell]);
	for (int b = 0; b < batch_count && eye_count; b++)
	{
		if (row[b] != NOT_PROVEN || batch_follows[b])
			continue;
		if (cell_refined[cell] && prove_refined(centre, half, batch_part[b], &random, REFINE_STEPS << cell_refined[cell]))
		{
			row[b] = HIDDEN;
			hidden += batch_size[b] + 11;
		}
		for (int i = 0; i < RAYS && row[b] == NOT_PROVEN; i++)
			if (ray_sees(&random, eyes[random_bits(&random) % eye_count], b))
				row[b] = SEEN;
	}
	for (int b = 1; b < batch_count; b++)
		if (batch_follows[b] == 1)
			row[b] = row[b - 1];
	smallest = SMALLEST;
	cell_refined[cell]++;
	free(eyes);
	return hidden;
}

static time_t refine_end;
static int refined_cells, look_cell;
static double refined_cost, least_cost, last_costs[LAST_CELLS];
static long refinings;
static volatile sig_atomic_t stopped;

static void stop(
	int unused)
{
	(void)unused;
	stopped = 1;
}

/* the first time of the cells that had none */
static void *look_rows(
	void *unused)
{
	for (;;)
	{
		int cell = -1;

		pthread_mutex_lock(&next_lock);
		if (look_cell < cells_listed && !stopped)
			cell = cell_list[look_cell++];
		pthread_mutex_unlock(&next_lock);
		if (cell < 0)
			return unused;
		if (!cell_open[cell] || cell_refined[cell])
			continue;
		refine_cell(cell);
		pthread_mutex_lock(&next_lock);
		keep_cell(cell);
		pthread_mutex_unlock(&next_lock);
	}
}

/* then always the cell that is worth the most, till the time is up; none is
worth anything after a time without a gain */
static void *refine_rows(
	void *unused)
{
	/* (what a cell gained in an earlier run is not kept: about so much of
	what is not proven comes with each time) */
	static const double again[4] = {1, .3, .05, .02};

	for (;;)
	{
		int cell = -1;
		double gain;

		pthread_mutex_lock(&next_lock);
		if (time(NULL) < refine_end && !stopped)
		{
			for (int i = 0; i < cells_listed; i++)
			{
				int other = cell_list[i];

				if (cell_worth[other] < 0)
					cell_worth[other] = cell_open[other] ? not_proven_cost(other) * cell_use[other] * again[cell_refined[other] < 3 ? cell_refined[other] : 3] : 0;
				if (cell_worth[other] > 0 && (cell < 0 || cell_worth[other] > cell_worth[cell]))
					cell = other;
			}
		}
		if (cell >= 0)
			cell_worth[cell] = 0;
		pthread_mutex_unlock(&next_lock);
		if (cell < 0)
			return unused;
		gain = refine_cell(cell);
		pthread_mutex_lock(&next_lock);
		refined_cells += cell_refined[cell] == 2;
		refined_cost += gain;
		last_costs[refinings++ % LAST_CELLS] = gain;
		if (refinings >= LAST_CELLS)
		{
			double last = 0;

			for (int i = 0; i < LAST_CELLS; i++)
				last += last_costs[i];
			if (last < least_cost * LAST_CELLS)
				stopped = 1;
		}
		keep_cell(cell);
		/* (as much again, at most: what the smaller parts gave this time) */
		if (cell_refined[cell] <= FINEST)
			cell_worth[cell] = fmin(gain, not_proven_cost(cell)) * cell_use[cell];
		if (time(NULL) - count_said >= COUNT_SECONDS)
		{
			fprintf(stderr, "sight_table: %d cells refined, cost hidden %.0f\n", refined_cells, refined_cost);
			count_said = time(NULL);
		}
		pthread_mutex_unlock(&next_lock);
	}
}

/* ---------- the rows joined */

static int row_width;

static int by_row(
	const void *a,
	const void *b)
{
	return memcmp(*(uint8_t *const *)a, *(uint8_t *const *)b, row_width);
}

/* the triangles that joining two rows adds, by how much each row is used; no
end of them if the joined row costs more than most */
static double joining_cost(
	const uint8_t *a,
	const uint8_t *b,
	double weight_a,
	double weight_b,
	double most,
	const double *batch_cost)
{
	double added_a = 0, added_b = 0, both = 0;

	for (int i = 0; i < batch_count; i++)
	{
		if (b[i] && !a[i])
			added_a += batch_cost[i];
		else if (a[i] && !b[i])
			added_b += batch_cost[i];
		else if (a[i])
			both += batch_cost[i];
	}
	return both + added_a + added_b > most ? INFINITY : weight_a * added_a + weight_b * added_b;
}

/* sorts out equal rows, joins the rest down to limit; row_of: each listed
cell's row. Returns the rows' count, the rows first in *rows */
static int join_rows(
	uint8_t **rows,
	int *row_of,
	int limit)
{
	uint8_t **sorted = allocate(cells_listed * sizeof(*sorted));
	double *weight = allocate(cells_listed * sizeof(double)), *cost, *batch_cost = allocate(batch_count * sizeof(double));
	double *most = allocate(cells_listed * sizeof(double)), *own = allocate(cells_listed * sizeof(double));
	int *joined = allocate(cells_listed * sizeof(int)), count = 0, alive, kept = 0, passed = 0;
	double worst = 0;

	for (int b = 0; b < batch_count; b++)
		batch_cost[b] = batch_size[b] + 11;
	memcpy(sorted, rows, cells_listed * sizeof(*sorted));
	row_width = batch_count;
	qsort(sorted, cells_listed, sizeof(*sorted), by_row);
	for (int i = 0; i < cells_listed; i++)
		if (!count || memcmp(sorted[count - 1], sorted[i], batch_count))
			sorted[count++] = sorted[i];
	for (int i = 0; i < count; i++)
		most[i] = INFINITY;
	for (int i = 0; i < cells_listed; i++)
	{
		int low = 0, high = count - 1;

		while (low < high)
		{
			int middle = (low + high) / 2;

			if (memcmp(sorted[middle], rows[i], batch_count) < 0)
				low = middle + 1;
			else
				high = middle;
		}
		row_of[i] = low;
		weight[low] += cell_use[cell_list[i]];
		most[low] = own[low] = fmin(most[low], cell_most[cell_list[i]]);
	}
	/* (copies: the cells' own rows stay) */
	for (int i = 0; i < count; i++)
	{
		uint8_t *copy = allocate(batch_count);

		memcpy(copy, sorted[i], batch_count);
		sorted[i] = copy;
		joined[i] = i;
	}
	cost = allocate((size_t)count * count * sizeof(double));
	for (int i = 0; i < count; i++)
		for (int j = 0; j < count; j++)
			cost[(size_t)i * count + j] = i == j ? INFINITY :
				joining_cost(sorted[i], sorted[j], weight[i], weight[j], fmin(most[i], most[j]), batch_cost);
	for (alive = count; alive > limit; alive--)
	{
		size_t best = 0;
		int a, b;

		for (size_t i = 1; i < (size_t)count * count; i++)
			if (cost[i] < cost[best])
				best = i;
		a = best / count;
		b = best % count;
		if (isinf(cost[best]))
		{
			/* (each two cost too much, and the rows' number counts more: one
			pair by weight alone, and the limit stays for the others) */
			double least = INFINITY, both = 0;

			for (int i = 0; i < count; i++)
				for (int j = i + 1; j < count; j++)
				{
					double added = joined[i] == i && joined[j] == j ?
						joining_cost(sorted[i], sorted[j], weight[i], weight[j], INFINITY, batch_cost) : INFINITY;

					if (added < least)
					{
						least = added;
						a = i;
						b = j;
					}
				}
			for (int i = 0; i < batch_count; i++)
				if (sorted[a][i] || sorted[b][i])
					both += batch_cost[i];
			worst = fmax(worst, both / fmin(own[a], own[b]) * MORE);
			most[a] = most[b] = both;
			passed++;
		}
		for (int i = 0; i < batch_count; i++)
			sorted[a][i] |= sorted[b][i];
		weight[a] += weight[b];
		most[a] = fmin(most[a], most[b]);
		own[a] = fmin(own[a], own[b]);
		for (int i = 0; i < count; i++)
		{
			if (joined[i] == b)
				joined[i] = a;
			cost[(size_t)b * count + i] = cost[(size_t)i * count + b] = INFINITY;
		}
		for (int i = 0; i < count; i++)
			if (i != a && joined[i] == i)
				cost[(size_t)a * count + i] = cost[(size_t)i * count + a] =
					joining_cost(sorted[a], sorted[i], weight[a], weight[i], fmin(most[a], most[i]), batch_cost);
	}
	for (int i = 0; i < count; i++)
	{
		if (joined[i] != i)
			continue;
		rows[kept] = sorted[i];
		/* (kept <= i: a row's new number never meets one still to come) */
		for (int c = 0; c < cells_listed; c++)
			if (row_of[c] >= 0 && joined[row_of[c]] == i)
				row_of[c] = -1 - kept;
		kept++;
	}
	for (int c = 0; c < cells_listed; c++)
		row_of[c] = -1 - row_of[c];
	if (passed)
		fprintf(stderr, "sight_table: too few rows: %d joined that cost more than %.1f times what they did, up to %.2f\n", passed, MORE, worst);
	free(cost);
	free(weight);
	free(most);
	free(own);
	free(joined);
	free(sorted);
	free(batch_cost);
	return kept;
}

static void put_bits(
	FILE *file,
	uint32_t value,
	int bytes)
{
	while (bytes--)
		fputc(value >> (bytes * 8) & 0xFF, file);
}

static void put_float(
	FILE *file,
	float value)
{
	uint32_t bits;

	memcpy(&bits, &value, sizeof(bits));
	put_bits(file, bits, 4);
}

/* (big-endian: port/n64/src/n64_render.c struct level_sight) */
static void write_table(
	const char *path,
	int limit)
{
	int total = cell_count[0] * cell_count[1] * cell_count[2], row_bytes = (batch_count + 7) / 8, count = 0, rows;
	uint8_t **list = allocate(cells_listed * sizeof(*list)), *grid = allocate(total);
	int *row_of = allocate(cells_listed * sizeof(int));
	FILE *file;

	/* (cells without open air: no row) */
	for (int i = 0; i < cells_listed; i++)
		if (cell_open[cell_list[i]])
			cell_list[count++] = cell_list[i];
	cells_listed = count;
	for (int i = 0; i < count; i++)
	{
		list[i] = cell_rows + (size_t)cell_list[i] * batch_count;
		for (int b = 0; b < batch_count; b++)
			list[i][b] = list[i][b] != HIDDEN && list[i][b] != TAKEN;
	}
	rows = join_rows(list, row_of, limit);
	for (int i = 0; i < count; i++)
		grid[cell_list[i]] = row_of[i] + 1;
	file = fopen(path, "wb");
	if (!file)
	{
		perror(path);
		exit(1);
	}
	fwrite("H64V", 1, 4, file);
	put_bits(file, 1, 2);
	put_bits(file, batch_count, 2);
	put_bits(file, level_check, 4);
	for (int k = 0; k < 3; k++)
		put_float(file, cell_origin[k]);
	for (int k = 0; k < 3; k++)
		put_float(file, 1 / cell_size[k]);
	for (int k = 0; k < 3; k++)
		put_bits(file, cell_count[k], 2);
	put_bits(file, rows, 2);
	put_bits(file, row_bytes, 2);
	put_bits(file, 0, 2);
	fwrite(grid, 1, total, file);
	for (int i = 0; i < rows; i++)
	{
		uint8_t *bits = allocate(row_bytes);

		for (int b = 0; b < batch_count; b++)
			if (list[i][b])
				bits[b >> 3] |= 0x80 >> (b & 7);
		fwrite(bits, 1, row_bytes, file);
		free(bits);
	}
	if (fclose(file))
	{
		perror(path);
		exit(1);
	}
	printf("%d cells, %d rows, %d bytes", count, rows, 48 + total + rows * row_bytes);
}

/* the cells' own rows of the boxes of air: the grid (three counts, the boxes,
the rows), its origin; then a cell's number and its bits, from each byte's top
down */
static void write_targets(
	const char *path)
{
	int targets = batch_count - first_target, bytes = (targets + 7) / 8, rows = 0;
	FILE *file = fopen(path, "wb");

	for (int i = 0; i < cells_listed; i++)
		rows += cell_open[cell_list[i]];
	int32_t head[5] = {cell_count[0], cell_count[1], cell_count[2], targets, rows};

	if (!file)
	{
		perror(path);
		exit(1);
	}
	fwrite(head, 4, 5, file);
	fwrite(cell_origin, 4, 3, file);
	for (int i = 0; i < cells_listed; i++)
	{
		const uint8_t *row = cell_rows + (size_t)cell_list[i] * batch_count + first_target;
		uint8_t *bits;
		int32_t cell = cell_list[i];

		if (!cell_open[cell])
			continue;
		bits = allocate(bytes);
		for (int b = 0; b < targets; b++)
			if (row[b])
				bits[b >> 3] |= 0x80 >> (b & 7);
		fwrite(&cell, 4, 1, file);
		fwrite(bits, 1, bytes, file);
		free(bits);
	}
	if (fclose(file))
	{
		perror(path);
		exit(1);
	}
	printf("%d cells, %d boxes", rows, targets);
}

/* the level's box: its solid's, no further than a unit around what is drawn
(4 above it), in whole cells */
static void make_grid(
	void)
{
	float low[3] = {FLT_MAX, FLT_MAX, FLT_MAX}, high[3] = {-FLT_MAX, -FLT_MAX, -FLT_MAX};
	float drawn_low[3] = {FLT_MAX, FLT_MAX, FLT_MAX}, drawn_high[3] = {-FLT_MAX, -FLT_MAX, -FLT_MAX}, l[3], h[3];

	for (int i = 0; i < surface_count; i++)
	{
		triangle_box(surfaces[i], l, h);
		for (int k = 0; k < 3; k++)
		{
			low[k] = fminf(low[k], l[k]);
			high[k] = fmaxf(high[k], h[k]);
		}
	}
	for (int i = 0; i < triangle_count; i++)
	{
		if (triangle_batch[i] >= first_target)
			continue;
		triangle_box(triangles[i], l, h);
		for (int k = 0; k < 3; k++)
		{
			drawn_low[k] = fminf(drawn_low[k], l[k]);
			drawn_high[k] = fmaxf(drawn_high[k], h[k]);
		}
	}
	for (int k = 0; k < 3; k++)
	{
		low[k] = fmaxf(low[k], drawn_low[k] - 1);
		high[k] = fminf(high[k], drawn_high[k] + (k == 2 ? 4 : 1));
		cell_origin[k] = floorf(low[k] / cell_size[k]) * cell_size[k];
		cell_count[k] = (int)ceilf((high[k] - cell_origin[k]) / cell_size[k]);
		high[k] = cell_origin[k] + cell_count[k] * cell_size[k];
	}
	make_voxels(cell_origin, high);
}

int main(
	int argument_count,
	char **arguments)
{
	pthread_t threads[16];
	int limit, thread_count;
	const char *keep_path = NULL, *key = NULL, *from_path = NULL;
	size_t total;

	for (int taken; argument_count > 3 && !strncmp(arguments[1], "--", 2); argument_count -= taken, arguments += taken)
	{
		taken = 2;
		if (!strcmp(arguments[1], "--keep"))
		{
			keep_path = arguments[2];
			key = arguments[3];
			taken = 3;
		}
		else if (!strcmp(arguments[1], "--from"))
			from_path = arguments[2];
		else if (!strcmp(arguments[1], "--refine"))
			refine_seconds = fmax(atof(arguments[2]), 0) * 60;
		else if (!strcmp(arguments[1], "--least"))
			least_cost = atof(arguments[2]);
		else
			argument_count = 0;
	}
	if (argument_count < 7)
	{
		fprintf(stderr, "usage: sight_table [--keep <file> <key>] [--from <table>] [--refine <minutes>] [--least <cost>] <in> <out> <cell xy> <cell z> <rows> <threads> [seed [targets]]\n");
		return 2;
	}
	if (refine_seconds >= 0)
	{
		signal(SIGTERM, stop);
		signal(SIGINT, stop);
	}
	cell_size[0] = cell_size[1] = atof(arguments[3]);
	cell_size[2] = atof(arguments[4]);
	limit = atoi(arguments[5]);
	thread_count = atoi(arguments[6]);
	if (argument_count > 7)
		seed = strtoull(arguments[7], NULL, 0);
	if (cell_size[0] < 1 || cell_size[2] < 1 || limit < 1 || limit > 255 || thread_count < 1 || thread_count > 16)
	{
		fprintf(stderr, "sight_table: a cell of 1 unit or more, 1 to 255 rows, 1 to 16 threads\n");
		return 2;
	}
	read_input(arguments[1]);
	first_target = batch_count - (argument_count > 8 ? atoi(arguments[8]) : 0);
	if (first_target < 0)
		return 2;
	build_trees();
	make_parts();
	make_grid();
	make_groups();
	find_reached();
	total = (size_t)cell_count[0] * cell_count[1] * cell_count[2];
	cell_rows = allocate(total * batch_count);
	cell_open = allocate(total);
	cell_done = allocate(total);
	cell_refined = allocate(total);
	cell_worth = allocate(total * sizeof(double));
	cell_most = allocate(total * sizeof(double));
	for (size_t i = 0; i < total; i++)
		cell_most[i] = INFINITY;
	if (keep_path)
		open_keep(keep_path, key, total);
	count_said = time(NULL);
	if (from_path)
		read_table(from_path);
	for (int i = 0; i < thread_count; i++)
		pthread_create(&threads[i], NULL, make_rows, NULL);
	for (int i = 0; i < thread_count; i++)
		pthread_join(threads[i], NULL);
	if (refine_seconds >= 0)
	{
		double left = 0;

		for (int i = 0; i < cells_listed; i++)
			cell_worth[cell_list[i]] = cell_refined[cell_list[i]] > FINEST ? 0 : -1;
		for (int k = 0; k < 2; k++)
		{
			refine_end = time(NULL) + (time_t)refine_seconds;
			for (int i = 0; i < thread_count; i++)
				pthread_create(&threads[i], NULL, k ? refine_rows : look_rows, NULL);
			for (int i = 0; i < thread_count; i++)
				pthread_join(threads[i], NULL);
		}
		for (int i = 0; i < cells_listed; i++)
			left += not_proven_cost(cell_list[i]);
		printf("%d cells refined, cost hidden %.0f, not proven %.0f; ", refined_cells, refined_cost, left);
	}
	{
		long hidden = 0, not_proven = 0, all = 0;

		for (int i = 0; i < cells_listed; i++)
		{
			for (int b = 0; b < batch_count; b++)
			{
				int state = cell_rows[(size_t)cell_list[i] * batch_count + b];

				if (batch_follows[b] || !cell_open[cell_list[i]] || (b < first_target && first_target < batch_count))
					continue;
				all++;
				hidden += state == HIDDEN || state == TAKEN;
				not_proven += state == NOT_PROVEN;
			}
		}
		if (first_target < batch_count)
			write_targets(arguments[2]);
		else
			write_table(arguments[2], limit);
		printf(", %.1f %% hidden, %.1f %% not proven\n", all ? 100. * hidden / all : 0., all ? 100. * not_proven / all : 0.);
	}
	return 0;
}
