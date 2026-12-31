/*
HORIZON.C

A level simplified for its distance: one mesh joined within a given error of it
(steps 2 and 4 then sink parts of it further), cut into cells, for load_level_horizon (port/n64/src/n64_horizon.h). Made and read
by tools/n64/level_horizon.py.

	horizon <in> <out>

1. Edges collapse into one of their ends, the cheapest first. Every corner of
   the level stays a sample: it must lie within the error of the new surface,
   and points of each new triangle within 1.1 times it of the level's. An edge between
   two kinds of surface, or an open one, only shortens along itself.
2. The mesh, which players stand behind, sinks wherever it lies above the
   level's ground: a dip filled in would hide who stands in it. No error bounds
   how far a corner sinks; the program prints it. Then its
   triangles are halved into cells.
3. Triangles that nobody sees from the mesh's distance are left out (rays from
   places where people are, some of them flown up), and structure pieces that
   nobody sees in the level itself: they stand inside its rock, and a
   simplified cliff would let them out.
4. Where a cell's border stands before the level's own surface that may be
   drawn beside it (its edges span the dips), its corners sink under that
   surface: else a view along the ground passes below the edge and shows what
   is behind the level.
5. The corners take the light that comes nearest to the level's own over all of
   its surface: a piece of the level is drawn beside the mesh, and where the
   mesh is a little darker the piece shows as a patch.

A piece of the level that is drawn as it is must reach under the mesh beside
it: a batch belongs to every cell that a point of it, or a point `reach` away
from one, is nearest to.

Last, how low the sky is seen: from the places of each block of SKY_CELL x
SKY_CELL x SKY_RISE units, in each of SKY_SECTORS directions.
*/

#include <math.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* a triangle's kinds (level_horizon.py): its own texture from 0 */
#define KIND_PLAIN -1
#define KIND_GROUND -2
#define MAXIMUM_NEIGHBOURS 256
#define MAXIMUM_CORNERS 600
/* a triangle may turn this far at most in one step (cosine) */
#define LEAST_TURN .35
/* the surface test's points: this far apart, and their slack (squared) */
#define TEST_STEP .7
#define TEST_MOST 14
#define TEST_SLACK 1.21
#define COLOUR_WEIGHT .6
#define LENGTH_WEIGHT 1e-3
/* parts of the level smaller than this many errors are left out */
#define SMALL_PART 1.4
#define PLACES 4000
#define EYE_HEIGHT .62
/* a share of the places is flown up to this high */
#define FLOWN .4
#define FLOWN_HEIGHT 40.
/* a structure's piece counts as seen in the level from this far */
#define PIECE_DISTANCE 9.
#define PIECE_SEEN .3
#define CELL_TRIANGLES 110
/* the mesh may lie this far above the level's ground; its floors are
steeper than this up (a normal's height); so many rounds bring it down */
#define ABOVE_GROUND .04
#define GROUND_SLOPE .7
#define SETTLE_ROUNDS 400
/* a border is compared with the level's surface at points this far apart, and
sinks this much under it */
#define BORDER_STEP .5
#define BORDER_DEPTH .03
/* the light is compared at points of the level this far apart, so many a side
of a triangle at most, and the corners' brought nearer so often */
#define LIGHT_STEP .8
#define LIGHT_MOST 12
#define LIGHT_ROUNDS 150
/* the skyline's blocks, the places looked from in one at most, and how many
that change nothing are enough, the rays in one of its sectors, and how far
past a row's height a ray must still meet the level (degrees: places between,
and the mesh's own outline) */
#define SKY_CELL 16.
#define SKY_RISE 1.
#define SKY_PLACES 256
#define SKY_SAME 48
#define SKY_TRIES 60000
/* one in so many is flown up, this high at most */
#define SKY_FLOWN 2
#define SKY_FLOWN_HEIGHT 9.
/* one walks so far to the next place, and jumps so high */
#define SKY_STEP 1.
#define SKY_JUMP .8
#define SKY_SECTORS 16
#define SKY_RAYS 8
#define SKY_MARGIN 1.5
#define SKY_CRACK (.3 * M_PI / 180)

struct corner
{
	double uv[2];
	double colour[3];
};

struct list
{
	int *items;
	int count, room;
};

struct settings
{
	/* the error, and for structures; how far a texture's seam may move;
	the cells' size; the least distance that the mesh is seen from; how far
	a batch reaches into the cells beside its own; how far the light on the
	mesh may be off (the ground takes its colours from its map) */
	double error, piece_error, seam, cell, distance, reach, light;
};

/* the input (level_horizon.py write_input) */
static struct settings settings;
static int triangle_count, batch_count, start_count, sky_count;
static double (*triangles)[3][3];
static struct corner (*corners)[3];
/* what the level's corners look like on the screen, as a colour of the mesh's */
static double (*tones)[3][3];
static int32_t *kinds, *batches, *structure;
static float (*starts)[3];
/* the sky that stops who flies, three points a triangle */
static double (*skies)[3];

static void *allocate(
	size_t size)
{
	void *memory = calloc(size + 16, 1);

	if (!memory)
	{
		fprintf(stderr, "horizon: out of memory\n");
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
		fprintf(stderr, "horizon: the input is too short\n");
		exit(1);
	}
	return memory;
}

static void append(
	struct list *list,
	int item)
{
	if (list->count == list->room)
	{
		list->room = list->room ? list->room * 2 : 6;
		list->items = realloc(list->items, list->room * sizeof(int));
		if (!list->items)
			exit(1);
	}
	list->items[list->count++] = item;
}

static void discard(
	struct list *list,
	int item)
{
	for (int i = 0; i < list->count; i++)
	{
		if (list->items[i] == item)
		{
			list->items[i] = list->items[--list->count];
			return;
		}
	}
}

/* ---------- random numbers (pcg32) */

static uint64_t random_state;

static double random_unit(
	void)
{
	uint64_t x;
	uint32_t shifted, turn;

	random_state = random_state * 6364136223846793005ULL + 1442695040888963407ULL;
	x = random_state;
	shifted = (uint32_t)(((x >> 18) ^ x) >> 27);
	turn = x >> 59;
	return (((shifted >> turn) | (shifted << ((-turn) & 31))) + .5) / 4294967296.;
}

static double random_spread(
	double deviation)
{
	return deviation * sqrt(-2 * log(random_unit())) * cos(2 * M_PI * random_unit());
}

/* ---------- geometry */

static double dot(
	const double *a,
	const double *b)
{
	return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

static void subtract(
	const double *a,
	const double *b,
	double *out)
{
	for (int k = 0; k < 3; k++)
		out[k] = a[k] - b[k];
}

static void cross(
	const double *a,
	const double *b,
	double *out)
{
	out[0] = a[1] * b[2] - a[2] * b[1];
	out[1] = a[2] * b[0] - a[0] * b[2];
	out[2] = a[0] * b[1] - a[1] * b[0];
}

static void triangle_normal(
	const double *a,
	const double *b,
	const double *c,
	double *out)
{
	double u[3], v[3];

	subtract(b, a, u);
	subtract(c, a, v);
	cross(u, v, out);
}

/* the squared distance of a point to a triangle, and the nearest point's
weights */
static double triangle_distance(
	const double *point,
	const double *a,
	const double *b,
	const double *c,
	double *weights)
{
	double ab[3], ac[3], ap[3], bp[3], cp[3], v = 0, w = 0, sum = 0;
	double d1, d2, d3, d4, d5, d6, va, vb, vc;

	subtract(b, a, ab);
	subtract(c, a, ac);
	subtract(point, a, ap);
	subtract(point, b, bp);
	subtract(point, c, cp);
	d1 = dot(ab, ap), d2 = dot(ac, ap), d3 = dot(ab, bp), d4 = dot(ac, bp), d5 = dot(ab, cp), d6 = dot(ac, cp);
	va = d3 * d6 - d5 * d4, vb = d5 * d2 - d1 * d6, vc = d1 * d4 - d3 * d2;
	if (d1 <= 0 && d2 <= 0)
		v = w = 0;
	else if (d3 >= 0 && d4 <= d3)
		v = 1;
	else if (vc <= 0 && d1 >= 0 && d3 <= 0)
		v = d1 / (d1 - d3 + 1e-30);
	else if (d6 >= 0 && d5 <= d6)
		w = 1;
	else if (vb <= 0 && d2 >= 0 && d6 <= 0)
		w = d2 / (d2 - d6 + 1e-30);
	else if (va <= 0 && d4 - d3 >= 0 && d5 - d6 >= 0)
	{
		w = (d4 - d3) / (d4 - d3 + d5 - d6 + 1e-30);
		v = 1 - w;
	}
	else
	{
		double scale = 1 / (va + vb + vc + 1e-30);

		v = vb * scale;
		w = vc * scale;
	}
	weights[0] = 1 - v - w;
	weights[1] = v;
	weights[2] = w;
	for (int k = 0; k < 3; k++)
	{
		double d = a[k] + ab[k] * v + ac[k] * w - point[k];

		sum += d * d;
	}
	return sum;
}

static double segment_distance(
	const double *point,
	const double *a,
	const double *b)
{
	double ab[3], ap[3], t, sum = 0;

	subtract(b, a, ab);
	subtract(point, a, ap);
	t = dot(ap, ab) / (dot(ab, ab) + 1e-30);
	t = t < 0 ? 0 : t > 1 ? 1 : t;
	for (int k = 0; k < 3; k++)
	{
		double d = a[k] + t * ab[k] - point[k];

		sum += d * d;
	}
	return sum;
}

/* ---------- triangles by columns of the ground */

struct columns
{
	const double (*points)[3];
	const int (*faces)[3];
	int face_count;
	double low[2], size;
	int count[2];
	struct list *lists;
};

static struct columns *make_columns(
	const double (*points)[3],
	const int (*faces)[3],
	int face_count,
	double size,
	double grown)
{
	struct columns *columns = allocate(sizeof(*columns));
	double high[2] = { -1e18, -1e18 };

	columns->points = points;
	columns->faces = faces;
	columns->face_count = face_count;
	columns->size = size;
	columns->low[0] = columns->low[1] = 1e18;
	for (int i = 0; i < face_count * 3; i++)
	{
		for (int k = 0; k < 2; k++)
		{
			columns->low[k] = fmin(columns->low[k], points[faces[i / 3][i % 3]][k] - 1);
			high[k] = fmax(high[k], points[faces[i / 3][i % 3]][k] + 1);
		}
	}
	for (int k = 0; k < 2; k++)
		columns->count[k] = face_count ? (int)((high[k] - columns->low[k]) / size) + 1 : 1;
	columns->lists = allocate((size_t)columns->count[0] * columns->count[1] * sizeof(struct list));
	for (int i = 0; i < face_count; i++)
	{
		int from[2], to[2];

		for (int k = 0; k < 2; k++)
		{
			double a = points[faces[i][0]][k], b = points[faces[i][1]][k], c = points[faces[i][2]][k];

			from[k] = (int)((fmin(a, fmin(b, c)) - grown - columns->low[k]) / size);
			to[k] = (int)((fmax(a, fmax(b, c)) + grown - columns->low[k]) / size);
			from[k] = from[k] < 0 ? 0 : from[k];
			to[k] = to[k] >= columns->count[k] ? columns->count[k] - 1 : to[k];
		}
		for (int y = from[1]; y <= to[1]; y++)
		{
			for (int x = from[0]; x <= to[0]; x++)
				append(&columns->lists[y * columns->count[0] + x], i);
		}
	}
	return columns;
}

static void free_columns(
	struct columns *columns)
{
	for (int i = 0; i < columns->count[0] * columns->count[1]; i++)
		free(columns->lists[i].items);
	free(columns->lists);
	free(columns);
}

static const struct list *column_at(
	const struct columns *columns,
	double x,
	double y)
{
	int i = (int)floor((x - columns->low[0]) / columns->size), j = (int)floor((y - columns->low[1]) / columns->size);

	if (i < 0 || j < 0 || i >= columns->count[0] || j >= columns->count[1])
		return NULL;
	return &columns->lists[j * columns->count[0] + i];
}

/* where a line meets a triangle: the fraction of `along`, -1 for nowhere (or,
fronts_only, where it comes from behind) */
static double line_meets(
	const struct columns *columns,
	int face,
	const double *from,
	const double *along,
	int fronts_only)
{
	const double *a = columns->points[columns->faces[face][0]];
	double e1[3], e2[3], h[3], s[3], q[3], det, u, v;

	subtract(columns->points[columns->faces[face][1]], a, e1);
	subtract(columns->points[columns->faces[face][2]], a, e2);
	cross(along, e2, h);
	det = dot(e1, h);
	if (fabs(det) < 1e-12 || (fronts_only && det < 0))
		return -1;
	subtract(from, a, s);
	u = dot(s, h) / det;
	if (u < 0 || u > 1)
		return -1;
	cross(s, e1, q);
	v = dot(along, q) / det;
	if (v < 0 || u + v > 1)
		return -1;
	return dot(e2, q) / det;
}

/* something stands between two points (fronts_only: that is drawn there; a
surface has no picture from behind, and from the air one sees through the back
of a ridge) */
static int blocked(
	const struct columns *columns,
	const double *from,
	const double *to,
	int fronts_only)
{
	double along[3];
	int steps, last = -1;

	subtract(to, from, along);
	steps = (int)(sqrt(along[0] * along[0] + along[1] * along[1]) / columns->size * 3) + 2;
	for (int i = 0; i <= steps; i++)
	{
		double t = (double)i / steps;
		const struct list *list = column_at(columns, from[0] + along[0] * t, from[1] + along[1] * t);

		if (!list || list - columns->lists == last)
			continue;
		last = (int)(list - columns->lists);
		for (int j = 0; j < list->count; j++)
		{
			double at = line_meets(columns, list->items[j], from, along, fronts_only);

			if (at > 1e-4 && at < .999)
				return 1;
		}
	}
	return 0;
}

/* the highest surface under a point: its height, and how much it faces up (1:
level; 0: none there, or one that faces down) */
static double floor_under(
	const struct columns *columns,
	const double *point,
	double *height)
{
	static const double down[3] = { 0, 0, -1 };
	const struct list *list = column_at(columns, point[0], point[1]);
	double best = 1e18, normal[3];
	int face = -1;

	for (int j = 0; list && j < list->count; j++)
	{
		double at = line_meets(columns, list->items[j], point, down, 0);

		if (at >= 0 && at < best)
		{
			best = at;
			face = list->items[j];
		}
	}
	if (face < 0)
		return 0;
	triangle_normal(columns->points[columns->faces[face][0]], columns->points[columns->faces[face][1]],
		columns->points[columns->faces[face][2]], normal);
	*height = point[2] - best;
	return fmax(normal[2], 0) / sqrt(dot(normal, normal));
}

/* ---------- the mesh that is simplified */

static int point_count, face_count, corner_count, corner_room;
static double (*points)[3];
static double *point_weight; /* on its squared error */
static int (*faces)[3], (*face_corners)[3], *face_kind, *face_source;
static struct corner *mesh_corners;
static char *face_left;
static struct list *point_faces, *face_samples;
static double (*sample_colour)[3];
static double error_squared, seam_squared, worst_light;
/* the level's surface, for the points of new triangles */
static int (*level_faces)[3];
static struct columns *level_columns;

/* the samples of an edge between two kinds, or an open one: the corners it
stands for */
struct chain
{
	int a, b, used;
	struct list samples;
};
static struct chain *chains;
static unsigned chain_room;

static struct chain *find_chain(
	int a,
	int b,
	int make)
{
	unsigned at;

	if (a > b)
	{
		int swap = a;

		a = b;
		b = swap;
	}
	at = ((unsigned)a * 73856093u ^ (unsigned)b * 19349663u) % chain_room;
	while (chains[at].used)
	{
		if (chains[at].a == a && chains[at].b == b)
			return &chains[at];
		at = (at + 1) % chain_room;
	}
	if (!make)
		return NULL;
	chains[at].used = 1;
	chains[at].a = a;
	chains[at].b = b;
	return &chains[at];
}

static int place_in_face(
	int face,
	int point)
{
	for (int k = 0; k < 3; k++)
	{
		if (faces[face][k] == point)
			return k;
	}
	return -1;
}

enum
{
	EDGE_INNER,
	EDGE_BETWEEN_KINDS,
	EDGE_OPEN
};

static int edge_type(
	int a,
	int b)
{
	int count = 0, kind = 0, mixed = 0;

	for (int i = 0; i < point_faces[a].count; i++)
	{
		int face = point_faces[a].items[i];

		if (place_in_face(face, b) < 0)
			continue;
		if (!count++)
			kind = face_kind[face];
		else if (face_kind[face] != kind)
			mixed = 1;
	}
	return count != 2 ? EDGE_OPEN : mixed ? EDGE_BETWEEN_KINDS : EDGE_INNER;
}

static int neighbours(
	int point,
	int *out)
{
	int count = 0;

	for (int i = 0; i < point_faces[point].count; i++)
	{
		for (int k = 0; k < 3; k++)
		{
			int other = faces[point_faces[point].items[i]][k], known = other == point;

			for (int j = 0; j < count && !known; j++)
				known = out[j] == other;
			if (!known && count < MAXIMUM_NEIGHBOURS - 1)
				out[count++] = other;
		}
	}
	return count;
}

/* a point lies within the error of the level's surface */
static int on_level(
	const double *point,
	double squared)
{
	const struct list *list = column_at(level_columns, point[0], point[1]);
	double reach = sqrt(squared), weights[3];

	for (int i = list ? list->count - 1 : -1; i >= 0; i--)
	{
		const int *face = level_faces[list->items[i]];
		const double *a = points[face[0]], *b = points[face[1]], *c = points[face[2]];

		if (point[2] < fmin(a[2], fmin(b[2], c[2])) - reach || point[2] > fmax(a[2], fmax(b[2], c[2])) + reach)
			continue;
		if (triangle_distance(point, a, b, c, weights) <= squared)
			return 1;
	}
	return 0;
}

/* a collapse's new corners: what each corner of the point that goes becomes,
an existing corner or (-1) a new one */
static int old_corner[MAXIMUM_CORNERS], new_corner[MAXIMUM_CORNERS], changed_corners;
static struct corner made_corner[MAXIMUM_CORNERS];

static const struct corner *corner_after(
	int face,
	int place,
	int gone)
{
	int corner = face_corners[face][place];

	if (faces[face][place] == gone)
	{
		for (int i = 0; i < changed_corners; i++)
		{
			if (old_corner[i] == corner)
				return new_corner[i] >= 0 ? &mesh_corners[new_corner[i]] : &made_corner[i];
		}
	}
	return &mesh_corners[corner];
}

/* the corner of a face at the point that goes, taken to the point that stays:
the corner that shares it across a face of both; else the face's own texture
carried on, over a short way only, in the light that falls there (the nearest
to its own, where the light has an edge). False: not possible */
static int carry_corner(
	int face,
	int place,
	int gone,
	int stays,
	double length_squared)
{
	int corner = face_corners[face][place], to = -1;

	for (int i = 0; i < changed_corners; i++)
	{
		if (old_corner[i] == corner)
			return 1;
	}
	if (changed_corners == MAXIMUM_CORNERS)
		return 0;
	for (int i = 0; i < point_faces[gone].count && to < 0; i++)
	{
		int other = point_faces[gone].items[i], at = place_in_face(other, stays);

		if (at >= 0 && face_corners[other][place_in_face(other, gone)] == corner && face_kind[other] == face_kind[face])
			to = face_corners[other][at];
	}
	if (to < 0)
	{
		const int next = (place + 1) % 3, last = (place + 2) % 3;
		const double *a = points[faces[face][next]], *b = points[faces[face][last]];
		const struct corner *from[3] = { &mesh_corners[corner], &mesh_corners[face_corners[face][next]],
			&mesh_corners[face_corners[face][last]] };
		double normal[3], x[3], y[3], part[3], weight[3], squared, nearest = 1e18;

		if (length_squared > seam_squared)
			return 0;
		triangle_normal(points[gone], a, b, normal);
		squared = dot(normal, normal);
		if (squared < 1e-12)
			return 0;
		subtract(a, points[stays], x);
		subtract(b, points[stays], y);
		cross(x, y, part);
		weight[0] = dot(part, normal) / squared;
		subtract(points[gone], points[stays], x);
		cross(y, x, part);
		weight[1] = dot(part, normal) / squared;
		weight[2] = 1 - weight[0] - weight[1];
		made_corner[changed_corners] = *from[0];
		for (int k = 0; k < 2; k++)
			made_corner[changed_corners].uv[k] = weight[0] * from[0]->uv[k] + weight[1] * from[1]->uv[k] + weight[2] * from[2]->uv[k];
		for (int i = 0; i < point_faces[stays].count; i++)
		{
			int other = point_faces[stays].items[i];
			const double *light = mesh_corners[face_corners[other][place_in_face(other, stays)]].colour;
			double off = 0;

			if (face_kind[other] == KIND_GROUND)
				continue;
			for (int k = 0; k < 3; k++)
				off += fabs(light[k] - from[0]->colour[k]);
			if (off < nearest)
			{
				nearest = off;
				memcpy(made_corner[changed_corners].colour, light, sizeof(made_corner->colour));
			}
		}
	}
	old_corner[changed_corners] = corner;
	new_corner[changed_corners++] = to;
	return 1;
}

/* the cost of taking a point into a neighbour (and the corners that change);
-1 when it may not go there. chain: the point lies on an edge between kinds or
an open one */
static double collapse_cost(
	int gone,
	int stays,
	int *chain)
{
	int around[MAXIMUM_NEIGHBOURS], count = neighbours(gone, around);
	int beside[MAXIMUM_NEIGHBOURS], beside_count = neighbours(stays, beside);
	int ends[MAXIMUM_NEIGHBOURS], end_count = 0, moved[MAXIMUM_NEIGHBOURS], moved_count = 0;
	int opposite[8], opposite_count = 0;
	double weight = point_weight[gone], length[3], length_squared, worst = 0, worst_colour = 0;

	*chain = 0;
	for (int i = 0; i < count; i++)
	{
		if (edge_type(gone, around[i]) != EDGE_INNER)
			ends[end_count++] = around[i];
	}
	if (end_count)
	{
		int other;

		if (end_count != 2 || (ends[0] != stays && ends[1] != stays) || edge_type(gone, ends[0]) != edge_type(gone, ends[1]))
			return -1;
		*chain = 1;
		other = ends[0] == stays ? ends[1] : ends[0];
		if (segment_distance(points[gone], points[other], points[stays]) * weight > error_squared)
			return -1;
		for (int k = 0; k < 2; k++)
		{
			const struct chain *part = find_chain(gone, k ? stays : other, 0);

			for (int i = 0; part && i < part->samples.count; i++)
			{
				int sample = part->samples.items[i];

				if (segment_distance(points[sample], points[other], points[stays]) * point_weight[sample] > error_squared)
					return -1;
			}
		}
	}
	/* the two share only the corners across their edge, or the surface would
	fold onto itself */
	for (int i = 0; i < point_faces[gone].count; i++)
	{
		int face = point_faces[gone].items[i];

		if (place_in_face(face, stays) < 0)
			continue;
		for (int k = 0; k < 3; k++)
		{
			if (faces[face][k] != gone && faces[face][k] != stays && opposite_count < 8)
				opposite[opposite_count++] = faces[face][k];
		}
	}
	for (int i = 0; i < count; i++)
	{
		int shared = 0, across = around[i] == stays;

		for (int j = 0; j < beside_count && !shared; j++)
			shared = beside[j] == around[i];
		for (int j = 0; j < opposite_count && !across; j++)
			across = opposite[j] == around[i];
		if (shared && !across)
			return -1;
	}
	subtract(points[stays], points[gone], length);
	length_squared = dot(length, length);
	changed_corners = 0;
	for (int i = 0; i < point_faces[gone].count; i++)
	{
		int face = point_faces[gone].items[i], place = place_in_face(face, gone);
		const double *a, *b;
		double before[3], after[3], size_before, size_after;

		if (place_in_face(face, stays) >= 0)
			continue;
		if (moved_count == MAXIMUM_NEIGHBOURS)
			return -1;
		moved[moved_count++] = face;
		a = points[faces[face][(place + 1) % 3]];
		b = points[faces[face][(place + 2) % 3]];
		triangle_normal(points[gone], a, b, before);
		triangle_normal(points[stays], a, b, after);
		size_before = sqrt(dot(before, before));
		size_after = sqrt(dot(after, after));
		if (size_after < 1e-7 || (size_before > 1e-4 && dot(before, after) < LEAST_TURN * size_before * size_after))
			return -1;
		if (!carry_corner(face, place, gone, stays, length_squared))
			return -1;
	}
	if (!moved_count)
		return -1;
	/* the level's corners lie on the new surface, their colour near its */
	for (int i = 0; i < point_faces[gone].count; i++)
	{
		const struct list *samples = &face_samples[point_faces[gone].items[i]];

		for (int s = 0; s < samples->count; s++)
		{
			int sample = samples->items[s], best_face = -1;
			double best = 1e18, best_weights[3] = { 0, 0, 0 }, difference = 0;

			for (int j = 0; j < moved_count; j++)
			{
				const int *face = faces[moved[j]];
				double weights[3], distance = triangle_distance(points[sample], points[face[0] == gone ? stays : face[0]],
					points[face[1] == gone ? stays : face[1]], points[face[2] == gone ? stays : face[2]], weights);

				if (distance < best)
				{
					best = distance;
					best_face = moved[j];
					memcpy(best_weights, weights, sizeof(weights));
				}
			}
			best *= point_weight[sample];
			if (best > error_squared)
				return -1;
			worst = fmax(worst, best);
			for (int k = 0; k < 3; k++)
			{
				double colour = 0;

				for (int j = 0; j < 3; j++)
					colour += best_weights[j] * corner_after(best_face, j, gone)->colour[k];
				difference += fabs(colour - sample_colour[sample][k]);
			}
			worst_colour = fmax(worst_colour, difference / 3);
			if (best_face >= 0 && face_kind[best_face] != KIND_GROUND && difference / 3 > worst_light)
				return -1;
		}
	}
	/* and the new surface on the level */
	for (int i = 0; i < moved_count; i++)
	{
		const double *corner[3];
		double longest = 0;
		int steps;

		for (int k = 0; k < 3; k++)
			corner[k] = points[faces[moved[i]][k] == gone ? stays : faces[moved[i]][k]];
		for (int k = 0; k < 3; k++)
		{
			double edge[3];

			subtract(corner[k], corner[(k + 1) % 3], edge);
			longest = fmax(longest, dot(edge, edge));
		}
		steps = (int)ceil(sqrt(longest) / TEST_STEP);
		steps = steps < 2 ? 2 : steps > TEST_MOST ? TEST_MOST : steps;
		for (int a = 0; a <= steps; a++)
		{
			for (int b = 0; b <= steps - a; b++)
			{
				int c = steps - a - b;
				double point[3];

				if (a == steps || b == steps || c == steps)
					continue;
				for (int k = 0; k < 3; k++)
					point[k] = (a * corner[0][k] + b * corner[1][k] + c * corner[2][k]) / steps;
				if (!on_level(point, error_squared / weight * TEST_SLACK))
					return -1;
			}
		}
	}
	return sqrt(worst) + COLOUR_WEIGHT * worst_colour + LENGTH_WEIGHT * sqrt(length_squared);
}

/* ---------- the collapses, the cheapest first */

struct collapse
{
	int gone, stays, version;
	double cost;
};
static struct collapse *heap;
static int heap_count, heap_room, *versions;

static void push(
	int gone,
	int stays)
{
	int chain, i;
	struct collapse collapse = { gone, stays, versions[gone] + versions[stays], collapse_cost(gone, stays, &chain) };

	if (collapse.cost < 0)
		return;
	if (heap_count == heap_room)
	{
		heap_room = heap_room ? heap_room * 2 : 1 << 16;
		heap = realloc(heap, heap_room * sizeof(*heap));
		if (!heap)
			exit(1);
	}
	for (i = heap_count++; i && heap[(i - 1) / 2].cost > collapse.cost; i = (i - 1) / 2)
		heap[i] = heap[(i - 1) / 2];
	heap[i] = collapse;
}

static struct collapse pop(
	void)
{
	struct collapse top = heap[0], last = heap[--heap_count];
	int i = 0, child;

	while ((child = 2 * i + 1) < heap_count)
	{
		if (child + 1 < heap_count && heap[child + 1].cost < heap[child].cost)
			child++;
		if (heap[child].cost >= last.cost)
			break;
		heap[i] = heap[child];
		i = child;
	}
	heap[i] = last;
	return top;
}

static void take_samples(
	struct chain *chain,
	struct list *out)
{
	for (int i = 0; chain && i < chain->samples.count; i++)
		append(out, chain->samples.items[i]);
	if (chain)
		chain->samples.count = 0;
}

/* what collapse_cost has just allowed */
static void collapse_edge(
	int gone,
	int stays,
	int chain)
{
	int map[MAXIMUM_CORNERS], around[MAXIMUM_NEIGHBOURS], count = neighbours(gone, around);
	struct list samples = { 0 }, old = point_faces[gone];
	int moved[MAXIMUM_NEIGHBOURS], moved_count = 0;

	for (int i = 0; i < changed_corners; i++)
	{
		if (new_corner[i] < 0)
		{
			if (corner_count == corner_room)
			{
				corner_room *= 2;
				mesh_corners = realloc(mesh_corners, corner_room * sizeof(*mesh_corners));
				if (!mesh_corners)
					exit(1);
			}
			mesh_corners[corner_count] = made_corner[i];
			map[i] = corner_count++;
		}
		else
		{
			map[i] = new_corner[i];
		}
	}
	if (chain)
	{
		int other = -1;

		for (int i = 0; i < count; i++)
		{
			if (around[i] != stays && edge_type(gone, around[i]) != EDGE_INNER)
				other = around[i];
		}
		if (other >= 0)
		{
			struct list along = { 0 };
			struct chain *joined;

			take_samples(find_chain(gone, other, 0), &along);
			take_samples(find_chain(gone, stays, 0), &along);
			append(&along, gone);
			joined = find_chain(other, stays, 1);
			for (int i = 0; i < along.count; i++)
				append(&joined->samples, along.items[i]);
			free(along.items);
		}
	}
	memset(&point_faces[gone], 0, sizeof(point_faces[gone]));
	for (int i = 0; i < old.count; i++)
	{
		int face = old.items[i], place = place_in_face(face, gone);

		for (int s = 0; s < face_samples[face].count; s++)
			append(&samples, face_samples[face].items[s]);
		face_samples[face].count = 0;
		if (place_in_face(face, stays) >= 0)
		{
			face_left[face] = 0;
			for (int k = 0; k < 3; k++)
			{
				if (faces[face][k] != gone)
					discard(&point_faces[faces[face][k]], face);
			}
			continue;
		}
		for (int j = 0; j < changed_corners; j++)
		{
			if (old_corner[j] == face_corners[face][place])
			{
				face_corners[face][place] = map[j];
				break;
			}
		}
		faces[face][place] = stays;
		append(&point_faces[stays], face);
		moved[moved_count++] = face;
	}
	free(old.items);
	for (int s = 0; s < samples.count; s++)
	{
		double best = 1e18, weights[3];
		int best_face = moved[0];

		for (int j = 0; j < moved_count; j++)
		{
			const int *face = faces[moved[j]];
			double distance = triangle_distance(points[samples.items[s]], points[face[0]], points[face[1]], points[face[2]], weights);

			if (distance < best)
			{
				best = distance;
				best_face = moved[j];
			}
		}
		append(&face_samples[best_face], samples.items[s]);
	}
	free(samples.items);
}

static void simplify(
	void)
{
	char *taken = allocate(point_count);

	level_faces = allocate(face_count * sizeof(*level_faces));
	memcpy(level_faces, faces, face_count * sizeof(*level_faces));
	level_columns = make_columns((const double (*)[3])points, (const int (*)[3])level_faces, face_count, 1.5,
		sqrt(error_squared) * 1.1);
	point_faces = allocate(point_count * sizeof(*point_faces));
	face_samples = allocate(face_count * sizeof(*face_samples));
	sample_colour = allocate(point_count * sizeof(*sample_colour));
	face_left = allocate(face_count);
	memset(face_left, 1, face_count);
	chain_room = face_count * 8 + 64;
	chains = allocate(chain_room * sizeof(*chains));
	versions = allocate(point_count * sizeof(int));
	for (int i = 0; i < face_count * 3; i++)
	{
		int point = faces[i / 3][i % 3];

		append(&point_faces[point], i / 3);
		if (!taken[point])
		{
			taken[point] = 1;
			append(&face_samples[i / 3], point);
			memcpy(sample_colour[point], mesh_corners[face_corners[i / 3][i % 3]].colour, sizeof(*sample_colour));
		}
	}
	heap_count = 0;
	for (int i = 0; i < point_count; i++)
	{
		int around[MAXIMUM_NEIGHBOURS], count = neighbours(i, around);

		for (int j = 0; j < count; j++)
			push(i, around[j]);
	}
	while (heap_count)
	{
		struct collapse next = pop();
		int around[MAXIMUM_NEIGHBOURS], count, chain;
		double cost;

		if (!point_faces[next.gone].count || !point_faces[next.stays].count ||
			next.version != versions[next.gone] + versions[next.stays])
			continue;
		cost = collapse_cost(next.gone, next.stays, &chain);
		if (cost < 0)
			continue;
		collapse_edge(next.gone, next.stays, chain);
		count = neighbours(next.stays, around);
		versions[next.stays]++;
		for (int i = 0; i < count; i++)
			versions[around[i]]++;
		for (int i = 0; i < count; i++)
		{
			int second[MAXIMUM_NEIGHBOURS], second_count = neighbours(around[i], second);

			push(next.stays, around[i]);
			for (int j = 0; j < second_count; j++)
			{
				int near = second[j] == next.stays;

				push(around[i], second[j]);
				for (int k = 0; k < count && !near; k++)
					near = around[k] == second[j];
				if (!near)
					push(second[j], around[i]);
			}
		}
	}
	free(taken);
	for (unsigned i = 0; i < chain_room; i++)
		free(chains[i].samples.items);
	for (int i = 0; i < point_count; i++)
		free(point_faces[i].items);
	for (int i = 0; i < face_count; i++)
		free(face_samples[i].items);
	free(chains);
	free(point_faces);
	free(face_samples);
	free(sample_colour);
	free(versions);
	free_columns(level_columns);
	free(level_faces);
}

/* ---------- the level as a mesh */

static int by_place(
	const void *left,
	const void *right)
{
	return memcmp(left, right, 4 * sizeof(int32_t));
}

struct corner_key
{
	int32_t point, kind, uv[2], colour[3], index;
};

static int by_corner(
	const void *left,
	const void *right)
{
	const struct corner_key *a = left, *b = right;
	int difference = memcmp(a, b, offsetof(struct corner_key, index));

	return difference ? difference : a->index - b->index;
}

static int root_of(
	int *parent,
	int point)
{
	while (parent[point] != point)
		point = parent[point] = parent[parent[point]];
	return point;
}

/* the level's triangles with their corners joined: places to 1/64 unit; a
part of the level too small to be seen at the mesh's distance is left out */
static void load_mesh(
	void)
{
	double weight = settings.error / fmin(settings.piece_error, settings.error);
	int32_t (*places)[4] = allocate(triangle_count * 3 * sizeof(*places));
	struct corner_key *keys = allocate(triangle_count * 3 * sizeof(*keys));
	double (*low)[3], (*high)[3];
	int *at = allocate(triangle_count * 3 * sizeof(int)), *parent;

	points = allocate(triangle_count * 3 * sizeof(*points));
	for (int i = 0; i < triangle_count * 3; i++)
	{
		for (int k = 0; k < 3; k++)
			places[i][k] = (int32_t)lrint(triangles[i / 3][i % 3][k] * 64);
		places[i][3] = i;
	}
	qsort(places, triangle_count * 3, sizeof(*places), by_place);
	point_count = 0;
	for (int i = 0; i < triangle_count * 3; i++)
	{
		if (!i || memcmp(places[i], places[i - 1], 3 * sizeof(int32_t)))
		{
			for (int k = 0; k < 3; k++)
				points[point_count][k] = places[i][k] / 64.;
			point_count++;
		}
		at[places[i][3]] = point_count - 1;
	}
	parent = allocate(point_count * sizeof(int));
	low = allocate(point_count * sizeof(*low));
	high = allocate(point_count * sizeof(*high));
	for (int i = 0; i < point_count; i++)
	{
		parent[i] = i;
		for (int k = 0; k < 3; k++)
			low[i][k] = 1e18, high[i][k] = -1e18;
	}
	for (int i = 0; i < triangle_count * 3; i++)
		parent[root_of(parent, at[i])] = root_of(parent, at[i / 3 * 3]);
	for (int i = 0; i < triangle_count * 3; i++)
	{
		int root = root_of(parent, at[i]);

		for (int k = 0; k < 3; k++)
		{
			low[root][k] = fmin(low[root][k], points[at[i]][k]);
			high[root][k] = fmax(high[root][k], points[at[i]][k]);
		}
	}
	faces = allocate(triangle_count * sizeof(*faces));
	face_corners = allocate(triangle_count * sizeof(*face_corners));
	face_kind = allocate(triangle_count * sizeof(int));
	face_source = allocate(triangle_count * sizeof(int));
	point_weight = allocate(point_count * sizeof(double));
	for (int i = 0; i < point_count; i++)
		point_weight[i] = 1;
	face_count = 0;
	for (int i = 0; i < triangle_count; i++)
	{
		const int *corner = &at[i * 3];
		int root = root_of(parent, corner[0]);
		double size[3], longest, shortest;

		subtract(high[root], low[root], size);
		longest = fmax(size[0], fmax(size[1], size[2]));
		shortest = fmin(size[0], fmin(size[1], size[2]));
		if (corner[0] == corner[1] || corner[1] == corner[2] || corner[0] == corner[2] ||
			longest < 2 * SMALL_PART * settings.error ||
			size[0] + size[1] + size[2] - longest - shortest < SMALL_PART * settings.error)
			continue;
		for (int k = 0; k < 3; k++)
		{
			const struct corner *from = &corners[i][k];
			struct corner_key *key = &keys[face_count * 3 + k];

			faces[face_count][k] = key->point = corner[k];
			key->kind = kinds[i];
			for (int j = 0; j < 2; j++)
				key->uv[j] = (int32_t)lrint(from->uv[j] * 512);
			for (int j = 0; j < 3; j++)
				key->colour[j] = (int32_t)lrint(from->colour[j] * 63);
			key->index = face_count * 3 + k;
			if (structure[i])
				point_weight[corner[k]] = weight * weight;
		}
		face_kind[face_count] = kinds[i];
		face_source[face_count++] = i;
	}
	qsort(keys, face_count * 3, sizeof(*keys), by_corner);
	corner_room = face_count * 6 + 64;
	corner_count = 0;
	mesh_corners = allocate(corner_room * sizeof(*mesh_corners));
	for (int i = 0; i < face_count * 3; i++)
	{
		if (!i || memcmp(&keys[i], &keys[i - 1], offsetof(struct corner_key, index)))
			mesh_corners[corner_count++] = corners[face_source[keys[i].index / 3]][keys[i].index % 3];
		face_corners[keys[i].index / 3][keys[i].index % 3] = corner_count - 1;
	}
	free(places);
	free(keys);
	free(at);
	free(parent);
	free(low);
	free(high);
}

/* ---------- who sees it */

static double (*eyes)[3];

/* `wanted` places where people are (fewer when it does not find them), the
first `flown` of them flown up, as high as `high` at most */
static int make_places(
	const struct columns *level,
	double (*places)[3],
	int wanted,
	int flown,
	double high)
{
	double lowest = 1e18;
	int count = 0, (*soup)[3] = allocate(sky_count * sizeof(*soup));
	struct columns *sky;

	for (int i = 0; i < sky_count * 3; i++)
		soup[i / 3][i % 3] = i;
	sky = make_columns((const double (*)[3])skies, (const int (*)[3])soup, sky_count, 3, 0);
	for (int i = 0; i < start_count; i++)
		lowest = fmin(lowest, starts[i][2]);
	for (int tries = 0; count < wanted && start_count && tries < wanted * 1000; tries++)
	{
		const float *a = starts[(int)(random_unit() * start_count)], *b = starts[(int)(random_unit() * start_count)];
		double point[3], height, t = random_unit();
		int beside = random_unit() < .4;

		for (int k = 0; k < 3; k++)
			point[k] = beside ? a[k] : a[k] + (b[k] - a[k]) * t;
		point[0] += random_spread(beside ? 2 : 3);
		point[1] += random_spread(beside ? 2 : 3);
		point[2] += beside ? 1 : 4;
		if (!floor_under(level, point, &height) || fabs(height - point[2]) > 8 || height < lowest - 4)
			continue;
		point[2] = height + EYE_HEIGHT;
		if (count < flown)
		{
			const double ground[3] = { point[0], point[1], point[2] };

			/* (not into the rock over a tunnel, nor through the sky) */
			point[2] += random_unit() * high;
			if (blocked(level, ground, point, 0) || blocked(sky, ground, point, 0))
				continue;
		}
		memcpy(places[count++], point, sizeof(point));
	}
	free_columns(sky);
	free(soup);
	return count;
}

static void make_eyes(
	const struct columns *level)
{
	eyes = allocate(PLACES * sizeof(*eyes));
	random_state = 4;
	if (make_places(level, eyes, PLACES, (int)(PLACES * FLOWN), FLOWN_HEIGHT) < PLACES)
	{
		fprintf(stderr, "horizon: no places for people\n");
		exit(1);
	}
}

/* seven points of a triangle */
static const double face_weights[7][3] = { { 1. / 3, 1. / 3, 1. / 3 }, { .8, .1, .1 }, { .1, .8, .1 }, { .1, .1, .8 },
	{ .45, .45, .1 }, { .1, .45, .45 }, { .45, .1, .45 } };

/* which faces an eye farther than `distance` sees: some of seven points each */
static char *seen_faces(
	const double (*of_points)[3],
	const int (*of_faces)[3],
	int count,
	double distance)
{
	struct columns *columns = make_columns(of_points, of_faces, count, 3, 0);
	char *seen = allocate(count);

	for (int i = 0; i < count; i++)
	{
		const double *corner[3] = { of_points[of_faces[i][0]], of_points[of_faces[i][1]], of_points[of_faces[i][2]] };
		double normal[3], size;

		triangle_normal(corner[0], corner[1], corner[2], normal);
		size = sqrt(dot(normal, normal)) + 1e-12;
		for (int e = 0; e < PLACES && !seen[i]; e++)
		{
			double away[3];

			for (int k = 0; k < 3; k++)
				away[k] = eyes[e][k] - (corner[0][k] + corner[1][k] + corner[2][k]) / 3;
			if (dot(away, away) <= distance * distance || dot(away, normal) <= 0)
				continue;
			for (int s = 0; s < 7 && !seen[i]; s++)
			{
				double point[3];

				for (int k = 0; k < 3; k++)
					point[k] = face_weights[s][0] * corner[0][k] + face_weights[s][1] * corner[1][k] + face_weights[s][2] * corner[2][k] +
						normal[k] / size * .02;
				seen[i] = !blocked(columns, eyes[e], point, 1);
			}
		}
	}
	free_columns(columns);
	return seen;
}

/* the nearest of some triangles to a point (candidates: NULL, all of them),
and the nearest point of it */
static int nearest_triangle(
	const double *point,
	const double (*of_points)[3],
	const int (*of_faces)[3],
	const int *candidates,
	int count,
	double *place)
{
	double best = 1e18, weights[3];
	int nearest = -1;

	for (int i = 0; i < count; i++)
	{
		const int *face = of_faces[candidates ? candidates[i] : i];
		const double *corner[3] = { of_points[face[0]], of_points[face[1]], of_points[face[2]] };
		double least = 0, distance;

		for (int k = 0; k < 3; k++)
		{
			double low = fmin(corner[0][k], fmin(corner[1][k], corner[2][k])) - point[k];
			double high = point[k] - fmax(corner[0][k], fmax(corner[1][k], corner[2][k]));
			double d = low > 0 ? low : high > 0 ? high : 0;

			least += d * d;
		}
		if (least >= best)
			continue;
		distance = triangle_distance(point, corner[0], corner[1], corner[2], weights);
		if (distance < best)
		{
			best = distance;
			nearest = candidates ? candidates[i] : i;
			for (int k = 0; place && k < 3; k++)
				place[k] = weights[0] * corner[0][k] + weights[1] * corner[1][k] + weights[2] * corner[2][k];
		}
	}
	return nearest;
}

static int nearest_face(
	const double *point,
	const int *candidates,
	int count)
{
	return nearest_triangle(point, (const double (*)[3])points, (const int (*)[3])faces, candidates, count, NULL);
}

/* ---------- cells */

static double *cell_key;

static int by_key(
	const void *left,
	const void *right)
{
	int a = *(const int *)left, b = *(const int *)right;

	return cell_key[a] < cell_key[b] ? -1 : cell_key[a] > cell_key[b] ? 1 : a - b;
}

static double face_middle(
	int face,
	int axis)
{
	return (points[faces[face][0]][axis] + points[faces[face][1]][axis] + points[faces[face][2]][axis]) / 3;
}

static void split_cells(
	int *list,
	int count,
	double size,
	int *cells,
	int *cell_count)
{
	double low[3] = { 1e18, 1e18, 1e18 }, high[3] = { -1e18, -1e18, -1e18 }, middle;
	int axis = 0, cut = 0;

	for (int i = 0; i < count; i++)
	{
		for (int k = 0; k < 3; k++)
		{
			low[k] = fmin(low[k], face_middle(list[i], k));
			high[k] = fmax(high[k], face_middle(list[i], k));
		}
	}
	for (int k = 1; k < 3; k++)
	{
		if (high[k] - low[k] > high[axis] - low[axis])
			axis = k;
	}
	if (count < 3 || (high[axis] - low[axis] <= size && count <= CELL_TRIANGLES))
	{
		for (int i = 0; i < count; i++)
			cells[list[i]] = *cell_count;
		++*cell_count;
		return;
	}
	for (int i = 0; i < count; i++)
		cell_key[list[i]] = face_middle(list[i], axis);
	qsort(list, count, sizeof(int), by_key);
	middle = (low[axis] + high[axis]) / 2;
	while (cut < count && cell_key[list[cut]] < middle)
		cut++;
	cut = cut < 1 ? 1 : cut > count - 1 ? count - 1 : cut;
	split_cells(list, cut, size, cells, cell_count);
	split_cells(list + cut, count - cut, size, cells, cell_count);
}

/* ---------- links */

static const double link_weights[7][3] = { { 1. / 3, 1. / 3, 1. / 3 }, { .94, .03, .03 }, { .03, .94, .03 },
	{ .03, .03, .94 }, { .49, .49, .02 }, { .02, .49, .49 }, { .49, .02, .49 } };

/* marks the cells that a triangle lies in: those nearest to seven points of it
and to its corners moved by the reach */
static void link_triangle(
	const double *const corner[3],
	const int *candidates,
	int count,
	const int *cells,
	char *out)
{
	for (int move = 0; move < 7; move++)
	{
		for (int s = 0; s < (move ? 3 : 7); s++)
		{
			double point[3];

			for (int k = 0; k < 3; k++)
			{
				point[k] = move ? corner[s][k] : link_weights[s][0] * corner[0][k] + link_weights[s][1] * corner[1][k] +
					link_weights[s][2] * corner[2][k];
				if (move && (move - 1) / 2 == k)
					point[k] += (move - 1) % 2 ? -settings.reach : settings.reach;
			}
			out[cells[nearest_face(point, candidates, count)]] = 1;
		}
	}
}

/* ---------- the cells' borders */

/* moves the mesh's points down where its floors lie above the level's ground
(level_points, level_mesh), each as little as it can: above what is as level as
a floor -- where a floor of the mesh juts out over a cliff it would follow the
cliff down, and the ridge with it */
static void settle(
	const int *kept,
	int kept_count,
	const double (*level_points)[3],
	const int (*level_mesh)[3],
	int level_count)
{
	double error = sqrt(error_squared), most = 0, sum = 0;
	struct columns *ground = make_columns(level_points, level_mesh, level_count, 1.5, 0);
	int moved = 0, round, above = 1;

	for (round = 0; round < SETTLE_ROUNDS && above; round++)
	{
		above = 0;
		for (int i = 0; i < kept_count; i++)
		{
			double *corner[3], normal[3], longest = 0;
			int steps;

			for (int k = 0; k < 3; k++)
				corner[k] = points[faces[kept[i]][k]];
			triangle_normal(corner[0], corner[1], corner[2], normal);
			if (normal[2] < GROUND_SLOPE * sqrt(dot(normal, normal)))
				continue;
			for (int k = 0; k < 3; k++)
			{
				double edge[3];

				subtract(corner[k], corner[(k + 1) % 3], edge);
				longest = fmax(longest, dot(edge, edge));
			}
			steps = (int)ceil(sqrt(longest) / TEST_STEP);
			steps = steps < 2 ? 2 : steps > TEST_MOST * 2 ? TEST_MOST * 2 : steps;
			for (int a = 0; a <= steps; a++)
			{
				for (int b = 0; b <= steps - a; b++)
				{
					double weight[3] = { (double)a / steps, (double)b / steps, (double)(steps - a - b) / steps };
					double point[3], height, over;

					for (int k = 0; k < 3; k++)
						point[k] = weight[0] * corner[0][k] + weight[1] * corner[1][k] + weight[2] * corner[2][k];
					/* (the level's surface here: at most the error away,
					along a slope that is more in height) */
					over = point[2];
					point[2] += error;
					if (floor_under(ground, point, &height) < GROUND_SLOPE)
						continue;
					over -= height;
					if (over <= ABOVE_GROUND || over > error)
						continue;
					above |= over > ABOVE_GROUND * 1.5;
					over = (over - ABOVE_GROUND) / dot(weight, weight);
					for (int k = 0; k < 3; k++)
						corner[k][2] -= over * weight[k];
				}
			}
		}
	}
	free_columns(ground);
	for (int i = 0; i < point_count; i++)
	{
		double depth = level_points[i][2] - points[i][2];

		moved += depth > 0;
		sum += depth;
		most = fmax(most, depth);
	}
	printf("ground: %d corners sunk %.2f on average, %.2f at most, %d rounds\n", moved, moved ? sum / moved : 0, most, round);
}

/* sinks the corners of the mesh's borders under the level's surface */
static void sink_borders(
	const int *kept,
	int kept_count,
	const int *cells,
	const int (*soup)[3])
{
	double (*normals)[3] = allocate(point_count * sizeof(*normals)), *depth = allocate(point_count * sizeof(double));
	double most = 0, sum = 0;
	int sunk = 0;

	for (int i = 0; i < kept_count; i++)
	{
		const int *face = faces[kept[i]];
		double normal[3];

		triangle_normal(points[face[0]], points[face[1]], points[face[2]], normal);
		for (int k = 0; k < 9; k++)
			normals[face[k / 3]][k % 3] += normal[k % 3];
	}
	for (int i = 0; i < point_count; i++)
	{
		double size = sqrt(dot(normals[i], normals[i]));

		for (int k = 0; k < 3 && size > 0; k++)
			normals[i][k] /= size;
	}
	for (int i = 0; i < kept_count; i++)
	{
		for (int side = 0; side < 3; side++)
		{
			int a = faces[kept[i]][side], b = faces[kept[i]][(side + 1) % 3], border = 0, steps;
			double edge[3], out = -1;

			for (int j = 0; j < kept_count && !border; j++)
				border = cells[kept[j]] != cells[kept[i]] && place_in_face(kept[j], a) >= 0 && place_in_face(kept[j], b) >= 0;
			if (!border)
				continue;
			subtract(points[b], points[a], edge);
			steps = (int)ceil(sqrt(dot(edge, edge)) / BORDER_STEP) + 1;
			for (int step = 0; step <= steps; step++)
			{
				double t = (double)step / steps, point[3], place[3], normal[3];

				for (int k = 0; k < 3; k++)
				{
					point[k] = points[a][k] + t * edge[k];
					normal[k] = (1 - t) * normals[a][k] + t * normals[b][k];
				}
				nearest_triangle(point, (const double (*)[3])triangles, soup, NULL, triangle_count, place);
				subtract(point, place, place);
				out = fmax(out, dot(place, normal));
			}
			out += BORDER_DEPTH;
			depth[a] = fmax(depth[a], out);
			depth[b] = fmax(depth[b], out);
		}
	}
	for (int i = 0; i < point_count; i++)
	{
		if (depth[i] <= 0)
			continue;
		for (int k = 0; k < 3; k++)
			points[i][k] -= normals[i][k] * depth[i];
		sunk++;
		sum += depth[i];
		most = fmax(most, depth[i]);
	}
	printf("borders: %d corners sunk %.2f on average, %.2f at most\n", sunk, sunk ? sum / sunk : 0, most);
	free(normals);
	free(depth);
}

/* ---------- the light */

struct light_sample
{
	int corner[3];
	double weight[3], tone[3], area;
};

struct side
{
	double low[3], high[3], normal[3];
};

static void take_side(
	const double *a,
	const double *b,
	const double *c,
	struct side *side)
{
	triangle_normal(a, b, c, side->normal);
	for (int k = 0; k < 3; k++)
	{
		side->low[k] = fmin(a[k], fmin(b[k], c[k]));
		side->high[k] = fmax(a[k], fmax(b[k], c[k]));
	}
}

/* the triangle nearest to a point (closer than `best`, squared) of those of a
kind that face the same way: its number, or -1, and the point's weights in it.
kept: the mesh's triangles, or NULL: the level's */
static int nearest_side(
	const double *point,
	const double *normal,
	int kind,
	const struct side *sides,
	const int *kept,
	int count,
	double best,
	double *weights)
{
	int nearest = -1;

	for (int i = 0; i < count; i++)
	{
		const double *a, *b, *c;
		double least = 0, found[3], distance;

		if ((kept ? face_kind[kept[i]] : kinds[i]) != kind)
			continue;
		for (int k = 0; k < 3; k++)
		{
			double d = fmax(0, fmax(sides[i].low[k] - point[k], point[k] - sides[i].high[k]));

			least += d * d;
		}
		if (least >= best || dot(sides[i].normal, normal) <= 0)
			continue;
		a = kept ? points[faces[kept[i]][0]] : triangles[i][0];
		b = kept ? points[faces[kept[i]][1]] : triangles[i][1];
		c = kept ? points[faces[kept[i]][2]] : triangles[i][2];
		distance = triangle_distance(point, a, b, c, found);
		if (distance < best)
		{
			best = distance;
			nearest = i;
			memcpy(weights, found, sizeof(found));
		}
	}
	return nearest;
}

/* by corner of the mesh, its light: the least squares over the level's
surface, in rounds from the level's light at the corner itself (a corner that
no point of the level is near keeps it). The ground has its own colours */
static double (*fit_light(
	const int *kept,
	int kept_count))[3]
{
	double (*light)[3] = allocate(corner_count * sizeof(*light));
	double (*step)[4] = allocate(corner_count * sizeof(*step));
	char *lit = allocate(corner_count);
	struct side *mesh = allocate(kept_count * sizeof(*mesh)), *level = allocate(triangle_count * sizeof(*level));
	struct light_sample *samples = NULL;
	int count = 0, room = 0;

	for (int i = 0; i < kept_count; i++)
		take_side(points[faces[kept[i]][0]], points[faces[kept[i]][1]], points[faces[kept[i]][2]], &mesh[i]);
	for (int i = 0; i < triangle_count; i++)
		take_side(triangles[i][0], triangles[i][1], triangles[i][2], &level[i]);
	for (int i = 0; i < kept_count * 3; i++)
	{
		int face = kept[i / 3], corner = face_corners[face][i % 3], from;
		double weights[3];

		if (face_kind[face] == KIND_GROUND || lit[corner])
			continue;
		lit[corner] = 1;
		from = nearest_side(points[faces[face][i % 3]], mesh[i / 3].normal, face_kind[face], level, NULL, triangle_count, 1e18,
			weights);
		for (int k = 0; k < 3; k++)
			light[corner][k] = from < 0 ? mesh_corners[corner].colour[k] :
				weights[0] * tones[from][0][k] + weights[1] * tones[from][1][k] + weights[2] * tones[from][2][k];
	}
	for (int i = 0; i < triangle_count; i++)
	{
		double longest = 0, area = sqrt(dot(level[i].normal, level[i].normal)) / 2;
		int steps;

		if (kinds[i] == KIND_GROUND || area <= 0)
			continue;
		for (int k = 0; k < 3; k++)
		{
			double edge[3];

			subtract(triangles[i][k], triangles[i][(k + 1) % 3], edge);
			longest = fmax(longest, dot(edge, edge));
		}
		steps = (int)fmin(LIGHT_MOST, ceil(sqrt(longest) / LIGHT_STEP));
		/* (the middles of its steps^2 like triangles) */
		for (int a = 0; a < steps; a++)
		{
			for (int b = 0; b < 2 * (steps - a) - 1; b++)
			{
				double weight[3], point[3];
				struct light_sample *sample;
				int found;

				weight[0] = (a + (b % 2 ? 2. : 1.) / 3) / steps;
				weight[1] = (b / 2 + (b % 2 ? 2. : 1.) / 3) / steps;
				weight[2] = 1 - weight[0] - weight[1];
				for (int k = 0; k < 3; k++)
					point[k] = weight[0] * triangles[i][0][k] + weight[1] * triangles[i][1][k] + weight[2] * triangles[i][2][k];
				if (count == room)
				{
					room = room ? room * 2 : 4096;
					samples = realloc(samples, room * sizeof(*samples));
					if (!samples)
						exit(1);
				}
				sample = &samples[count];
				found = nearest_side(point, level[i].normal, kinds[i], mesh, kept, kept_count, 4 * error_squared, sample->weight);
				if (found < 0)
					continue;
				sample->area = area / (steps * steps);
				for (int k = 0; k < 3; k++)
				{
					sample->corner[k] = face_corners[kept[found]][k];
					sample->tone[k] = weight[0] * tones[i][0][k] + weight[1] * tones[i][1][k] + weight[2] * tones[i][2][k];
				}
				count++;
			}
		}
	}
	for (int round = 0; round < LIGHT_ROUNDS; round++)
	{
		memset(step, 0, corner_count * sizeof(*step));
		for (int i = 0; i < count; i++)
		{
			const struct light_sample *sample = &samples[i];

			for (int k = 0; k < 3; k++)
			{
				double off = sample->tone[k];

				for (int j = 0; j < 3; j++)
					off -= sample->weight[j] * light[sample->corner[j]][k];
				for (int j = 0; j < 3; j++)
					step[sample->corner[j]][k] += sample->area * sample->weight[j] * off;
			}
			for (int j = 0; j < 3; j++)
				step[sample->corner[j]][3] += sample->area * sample->weight[j];
		}
		for (int i = 0; i < corner_count; i++)
		{
			for (int k = 0; step[i][3] > 0 && k < 3; k++)
				light[i][k] = fmin(1, fmax(0, light[i][k] + step[i][k] / step[i][3]));
		}
	}
	free(samples);
	free(step);
	free(lit);
	free(mesh);
	free(level);
	return light;
}

/* ---------- output */

static void put(
	FILE *file,
	const void *data,
	size_t size)
{
	if (fwrite(data, 1, size, file) != size)
	{
		perror("horizon");
		exit(1);
	}
}

static void put_number(
	FILE *file,
	int number)
{
	int32_t value = number;

	put(file, &value, sizeof(value));
}

/* ---------- the mesh made */

static void read_level(
	const char *path)
{
	FILE *file = fopen(path, "rb");
	int32_t *head;

	if (!file)
	{
		perror(path);
		exit(1);
	}
	head = read_block(file, 5 * 4);
	if (memcmp(head, "HZN2", 4))
	{
		fprintf(stderr, "%s: not a level for this tool\n", path);
		exit(1);
	}
	triangle_count = head[1];
	batch_count = head[2];
	start_count = head[3];
	sky_count = head[4];
	memcpy(&settings, read_block(file, sizeof(settings)), sizeof(settings));
	triangles = read_block(file, triangle_count * sizeof(*triangles));
	corners = read_block(file, triangle_count * sizeof(*corners));
	tones = read_block(file, triangle_count * sizeof(*tones));
	kinds = read_block(file, triangle_count * sizeof(*kinds));
	structure = read_block(file, triangle_count * sizeof(*structure));
	batches = read_block(file, triangle_count * sizeof(*batches));
	starts = read_block(file, start_count * sizeof(*starts));
	skies = read_block(file, sky_count * 3 * sizeof(*skies));
	fclose(file);
}

/* which of the mesh's triangles are drawn: those that someone sees, and a
structure's only where someone sees it in the level too (level_points,
level_mesh: the level as a mesh; piece_seen: by its triangle) */
static char *drawn_faces(
	const int *kept,
	int kept_count,
	const double (*level_points)[3],
	const int (*level_mesh)[3],
	int level_count,
	const char *piece_seen)
{
	int (*kept_faces)[3] = allocate(kept_count * sizeof(*kept_faces));
	int *pieces = allocate(level_count * sizeof(int)), piece_count = 0;
	char *drawn;

	for (int i = 0; i < level_count; i++)
	{
		if (kinds[face_source[i]] == KIND_PLAIN)
			pieces[piece_count++] = i;
	}
	for (int i = 0; i < kept_count; i++)
		memcpy(kept_faces[i], faces[kept[i]], sizeof(*kept_faces));
	drawn = seen_faces((const double (*)[3])points, (const int (*)[3])kept_faces, kept_count, settings.distance * .9);
	for (int i = 0; i < kept_count; i++)
	{
		const int *face = kept_faces[i];
		int found = 0;

		if (!drawn[i] || face_kind[kept[i]] != KIND_PLAIN)
			continue;
		for (int s = 0; s < 7; s++)
		{
			double point[3];

			for (int k = 0; k < 3; k++)
				point[k] = face_weights[s][0] * points[face[0]][k] + face_weights[s][1] * points[face[1]][k] +
					face_weights[s][2] * points[face[2]][k];
			found += piece_seen[face_source[nearest_triangle(point, level_points, level_mesh, pieces, piece_count, NULL)]];
		}
		drawn[i] = found >= PIECE_SEEN * 7;
	}
	free(kept_faces);
	free(pieces);
	return drawn;
}

/* the mesh for level_horizon.py's Mesh: the drawn triangles', the cells' and
the batches' numbers; the cells' boxes; by triangle its corners (their places,
texture's places, the light that joined them to others, their light), the
level's triangle that it comes from and its cell; by batch and cell whether
the batch lies in it */
static void write_mesh(
	FILE *file,
	const int *kept,
	int kept_count,
	const int *cells,
	int cell_count,
	const char *drawn,
	const double (*light)[3],
	const char *links)
{
	int written = 0;

	for (int i = 0; i < kept_count; i++)
		written += drawn[i];
	put_number(file, written);
	put_number(file, cell_count);
	put_number(file, batch_count);
	for (int c = 0; c < cell_count; c++)
	{
		double box[6] = { 1e18, 1e18, 1e18, -1e18, -1e18, -1e18 };

		for (int i = 0; i < kept_count * 3; i++)
		{
			for (int k = 0; cells[kept[i / 3]] == c && k < 3; k++)
			{
				box[k] = fmin(box[k], points[faces[kept[i / 3]][i % 3]][k]);
				box[3 + k] = fmax(box[3 + k], points[faces[kept[i / 3]][i % 3]][k]);
			}
		}
		put(file, box, sizeof(box));
	}
	for (int i = 0; i < kept_count; i++)
	{
		const int face = kept[i];
		double record[33];

		if (!drawn[i])
			continue;
		for (int k = 0; k < 3; k++)
		{
			const struct corner *corner = &mesh_corners[face_corners[face][k]];

			memcpy(&record[k * 3], points[faces[face][k]], 3 * sizeof(double));
			memcpy(&record[9 + k * 2], corner->uv, 2 * sizeof(double));
			memcpy(&record[15 + k * 3], corner->colour, 3 * sizeof(double));
			memcpy(&record[24 + k * 3], light[face_corners[face][k]], 3 * sizeof(double));
		}
		put(file, record, sizeof(record));
		put_number(file, face_source[face]);
		put_number(file, cells[face]);
	}
	put(file, links, (size_t)batch_count * cell_count);
	printf("mesh: %d triangles of %d, %d drawn, %d cells\n", kept_count, triangle_count, written, cell_count);
}

/* ---------- how low the sky is seen */

/* the rows' heights, degrees: the sky is seen above one, the last: nowhere
(n64_painted_sky.h painted_heights) */
#define SKY_ROWS 16
static const double sky_heights[SKY_ROWS] = { 0, 1, 2, 3, 4, 5.5, 7, 9, 11, 14, 18, 23, 30, 38, 48, 90 };

/* how far the nearest surface is from a place in a direction, in its lengths; -1:
none. (Every column of the ground on the way: blocked() steps over corners of
them) */
static double first_surface(
	const struct columns *level,
	const double *from,
	const double *along,
	int fronts_only)
{
	double next[2], nearest = 1e18;
	int at[2];

	for (int k = 0; k < 2; k++)
	{
		at[k] = (int)floor((from[k] - level->low[k]) / level->size);
		next[k] = fabs(along[k]) < 1e-9 ? 1e18 : (level->low[k] + (at[k] + (along[k] > 0)) * level->size - from[k]) / along[k];
	}
	while (at[0] >= 0 && at[1] >= 0 && at[0] < level->count[0] && at[1] < level->count[1])
	{
		const struct list *list = &level->lists[at[1] * level->count[0] + at[0]];
		int k = next[1] < next[0];

		for (int j = 0; j < list->count; j++)
		{
			double distance = line_meets(level, list->items[j], from, along, fronts_only);

			if (distance > .01 && distance < nearest)
				nearest = distance;
		}
		if (nearest <= next[k] || next[k] > 1e17)
			break;
		at[k] += along[k] > 0 ? 1 : -1;
		next[k] += level->size / fabs(along[k]);
	}
	return nearest < 1e17 ? nearest : -1;
}

/* a place inside the level's rock or a wall: some of the rays up and level from it
meet a surface from behind first, or one down from it meets none */
static int in_the_rock(
	const struct columns *level,
	const double *place)
{
	int behind = 0;

	for (int r = 0; r < 25; r++)
	{
		double turn = r * M_PI / 4, along[3] = { r ? cos(turn) : 0, r ? sin(turn) : 0, r < 9 ? 1 : r < 17 ? 0 : -.6 };
		double front = first_surface(level, place, along, 1), any = first_surface(level, place, along, 0);
		int back = any > 0 && (front < 0 || any < front - 1e-6);

		if ((back && !r) || (r > 16 && front < 0))
			return 1;
		behind += back;
	}
	return behind > 2;
}

/* whether the sky shows from a place in a direction, and about it (not through
a crack between the level's triangles) */
static int sees_sky(
	const struct columns *level,
	const double *place,
	double turn,
	double up)
{
	for (int i = 0; i < 4; i++)
	{
		double t = turn + (i & 1) * SKY_CRACK / cos(up), u = up + (i >> 1) * SKY_CRACK;
		double along[3] = { cos(u) * cos(t), cos(u) * sin(t), sin(u) };

		if (first_surface(level, place, along, 1) > 0)
			return 0;
	}
	return 1;
}

/* keeps the places that somebody walks to from where the game starts players: a
step or a jump from one to another whose floor is not too steep. (The hills
about a level are thin: from their tops one looks out of it.) The count left */
static int walk_places(
	const struct columns *level,
	double (*places)[3],
	int count)
{
	const int side = 1024;
	int *next = allocate(count * sizeof(*next)), *first = allocate(side * side * sizeof(*first));
	int *queue = allocate(count * sizeof(*queue)), waiting = 0, kept = 0;
	char *state = allocate(count); /* 1: to stand on; 2: walked to */

	memset(first, -1, side * side * sizeof(*first));
	for (int i = 0; i < count; i++)
	{
		int cell = ((int)floor(places[i][0]) & (side - 1)) * side + ((int)floor(places[i][1]) & (side - 1));
		double height;

		state[i] = floor_under(level, places[i], &height) >= GROUND_SLOPE;
		next[i] = first[cell];
		first[cell] = i;
		for (int k = 0; k < start_count && state[i] == 1; k++)
		{
			if (hypot(starts[k][0] - places[i][0], starts[k][1] - places[i][1]) < SKY_STEP &&
				fabs(starts[k][2] + EYE_HEIGHT - places[i][2]) < SKY_STEP)
			{
				state[i] = 2;
				queue[waiting++] = i;
			}
		}
	}
	while (waiting)
	{
		const double *from = places[queue[--waiting]];

		for (int c = 0; c < 9; c++)
		{
			int cell = (((int)floor(from[0]) + c / 3 - 1) & (side - 1)) * side + (((int)floor(from[1]) + c % 3 - 1) & (side - 1));

			for (int i = first[cell]; i >= 0; i = next[i])
			{
				if (state[i] != 1 || hypot(places[i][0] - from[0], places[i][1] - from[1]) > SKY_STEP ||
					places[i][2] - from[2] > SKY_JUMP)
					continue;
				state[i] = 2;
				queue[waiting++] = i;
			}
		}
	}
	for (int i = 0; i < count; i++)
	{
		if (state[i] == 2)
			memcpy(places[kept++], places[i], sizeof(*places));
	}
	free(next);
	free(first);
	free(queue);
	free(state);
	return kept;
}

/* the corner and the count of the columns of blocks, west to east, then south to
north; for each its lowest block (from height 0) and how many go up from there;
and for each of those, by sector of the compass from east to north on, its row.
A block between with no place in it: row 0 */
static void put_skyline(
	FILE *file,
	const struct columns *level)
{
	double (*places)[3] = allocate(SKY_TRIES * sizeof(*places));
	int count, low[3] = { 1 << 20, 1 << 20, 1 << 20 }, high[3] = { -(1 << 20), -(1 << 20), -(1 << 20) }, size[3], *looked, *same;
	uint8_t *rows;

	random_state = 9;
	count = walk_places(level, places, make_places(level, places, SKY_TRIES, 0, 0));
	if (!count)
	{
		fprintf(stderr, "no place to look at the sky from\n");
		exit(1);
	}
	/* (every other one a little up: a jump, a vehicle's camera, a block's top) */
	for (int i = 0; i < count; i += 2)
	{
		double up[3] = { places[i][0], places[i][1], places[i][2] + random_unit() * SKY_RISE };

		if (!blocked(level, places[i], up, 0))
			places[i][2] = up[2];
	}
	for (int i = 0; i < count * 3; i++)
	{
		int at = (int)floor(places[i / 3][i % 3] / (i % 3 < 2 ? SKY_CELL : SKY_RISE));

		low[i % 3] = at < low[i % 3] ? at : low[i % 3];
		high[i % 3] = at > high[i % 3] ? at : high[i % 3];
	}
	for (int k = 0; k < 3; k++)
		size[k] = high[k] - low[k] + 1;
	looked = allocate(size[0] * size[1] * size[2] * sizeof(*looked));
	same = allocate(size[0] * size[1] * size[2] * sizeof(*same));
	rows = allocate(size[0] * size[1] * size[2] * SKY_SECTORS);
	memset(looked, 0, size[0] * size[1] * size[2] * sizeof(*looked));
	memset(same, 0, size[0] * size[1] * size[2] * sizeof(*same));
	memset(rows, 0, size[0] * size[1] * size[2] * SKY_SECTORS);
	for (int i = 0; i < count + count / SKY_FLOWN; i++)
	{
		int from = i < count ? i : (i - count) * SKY_FLOWN;
		double place[3] = { places[from][0], places[from][1], places[from][2] };
		int block;
		uint8_t *row;

		/* (then some in the air over lower ground of a block that has a
		place: a body thrown up, a Banshee. Not of a block without one: its
		row is 0) */
		if (i >= count)
		{
			place[2] = fmin(place[2] + random_unit() * SKY_FLOWN_HEIGHT, (high[2] + 1) * SKY_RISE - .01);
			if (blocked(level, places[from], place, 0))
				continue;
		}
		block = (int)floor(place[2] / SKY_RISE) - low[2] + size[2] * ((int)floor(place[0] / SKY_CELL) - low[0] +
			size[0] * ((int)floor(place[1] / SKY_CELL) - low[1]));
		row = rows + block * SKY_SECTORS;
		if ((i < count ? looked[block] >= SKY_PLACES || same[block] >= SKY_SAME : !looked[block]) || in_the_rock(level, place))
			continue;
		if (!looked[block]++)
			memset(row, SKY_ROWS - 1, SKY_SECTORS);
		same[block]++;
		for (int r = 0; r < SKY_SECTORS * SKY_RAYS; r++)
		{
			double turn = (r + random_unit()) * 2 * M_PI / (SKY_SECTORS * SKY_RAYS);

			for (int h = 1; h <= row[r / SKY_RAYS]; h++)
			{
				double height = h == SKY_ROWS - 1 ? 70 : sky_heights[h] + SKY_MARGIN;

				if (sees_sky(level, place, turn, height * M_PI / 180))
					row[r / SKY_RAYS] = h - 1, same[block] = 0;
			}
		}
	}
	put_number(file, low[0]);
	put_number(file, low[1]);
	put_number(file, size[0]);
	put_number(file, size[1]);
	for (int c = 0; c < size[0] * size[1]; c++)
	{
		int first = 0, last = size[2] - 1;

		while (first < size[2] && !looked[c * size[2] + first])
			first++;
		while (last >= first && !looked[c * size[2] + last])
			last--;
		put_number(file, low[2] + first);
		put_number(file, last - first + 1);
		put(file, rows + (c * size[2] + first) * SKY_SECTORS, (last - first + 1) * SKY_SECTORS);
	}
	free(looked);
	free(same);
	free(rows);
	free(places);
}

int main(
	int argument_count,
	char **arguments)
{
	FILE *file;
	int (*soup)[3], (*level_mesh)[3], level_count, kept_count = 0, cell_count = 0, *kept, *order, *cells;
	double (*level_points)[3], (*light)[3];
	struct columns *level;
	char *piece_seen, *links, *drawn;

	if (argument_count != 3)
	{
		fprintf(stderr, "horizon <in> <out>\n");
		return 1;
	}
	read_level(arguments[1]);
	soup = allocate(triangle_count * sizeof(*soup));
	for (int i = 0; i < triangle_count * 3; i++)
		soup[i / 3][i % 3] = i;
	level = make_columns((const double (*)[3])triangles, (const int (*)[3])soup, triangle_count, 3, 0);
	make_eyes(level);
	piece_seen = seen_faces((const double (*)[3])triangles, (const int (*)[3])soup, triangle_count, PIECE_DISTANCE);

	load_mesh();
	level_count = face_count;
	level_mesh = allocate(face_count * sizeof(*level_mesh));
	memcpy(level_mesh, faces, face_count * sizeof(*level_mesh));
	error_squared = settings.error * settings.error;
	seam_squared = settings.seam * settings.seam;
	worst_light = settings.light;
	simplify();
	kept = allocate(face_count * sizeof(int));
	order = allocate(face_count * sizeof(int));
	cells = allocate(face_count * sizeof(int));
	cell_key = allocate(face_count * sizeof(double));
	for (int i = 0; i < face_count; i++)
	{
		if (face_left[i])
			order[kept_count] = kept[kept_count] = i, kept_count++;
	}
	level_points = allocate(point_count * sizeof(*level_points));
	memcpy(level_points, points, point_count * sizeof(*level_points));
	settle(kept, kept_count, (const double (*)[3])level_points, (const int (*)[3])level_mesh, level_count);
	split_cells(order, kept_count, settings.cell, cells, &cell_count);
	light = fit_light(kept, kept_count);
	links = allocate((size_t)batch_count * cell_count);
	for (int i = 0; i < triangle_count; i++)
	{
		const double *corner[3] = { triangles[i][0], triangles[i][1], triangles[i][2] };

		link_triangle(corner, kept, kept_count, cells, links + (size_t)batches[i] * cell_count);
	}
	sink_borders(kept, kept_count, cells, (const int (*)[3])soup);
	drawn = drawn_faces(kept, kept_count, (const double (*)[3])level_points, (const int (*)[3])level_mesh, level_count,
		piece_seen);
	file = fopen(arguments[2], "wb");
	if (!file)
	{
		perror(arguments[2]);
		return 1;
	}
	write_mesh(file, kept, kept_count, cells, cell_count, drawn, (const double (*)[3])light, links);
	put_skyline(file, level);
	if (fclose(file))
	{
		perror(arguments[2]);
		return 1;
	}
	return 0;
}
