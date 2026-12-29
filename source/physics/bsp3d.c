/*
BSP3D.C

symbols in this file:
00136600 0080:
	_bsp3d_test_point (0000)
00136680 0280:
	_bsp3d_clip_line_to_leaves (0000)
00136900 02d0:
	_code_00136900 (0000)
00136BD0 0030:
	_bsp3d_clip_polygon_to_leaves (0000)
0028AF28 000f:
	??_C@_0P@HJMKGDLK@t?$DO0?4f?5?$CG?$CG?5t?$DM1?4f?$AA@ (0000)
0028AF38 001f:
	??_C@_0BP@OECNNHLF@c?3?2halo?2SOURCE?2physics?2bsp3d?4c?$AA@ (0000)
0028AF58 0004:
	__real@39800000 (0000)
0028AF5C 0004:
	__real@b9800000 (0000)
0028AF60 0033:
	??_C@_0DD@IKBLKABF@clipped_counts?$FL0?$FN?$CB?$DNNONE?5?$CG?$CG?5clipp@ (0000)
0028AF94 0032:
	??_C@_0DC@PNNMCKKO@vertex_count?$DMMAXIMUM_VERTICES_PE@ (0000)
0028AFC8 002e:
	??_C@_0CO@JLDBGGIN@vertex_count?$DO?$DNNUMBER_OF_VERTICES@ (0000)
*/

/* ---------- headers */

#include "cseries.h"
#include "bsp3d.h"

/* ---------- constants */

enum
{
	MAXIMUM_VERTICES_PER_CLIPPED_POLYGON = 64
};

#define CLIP_LINE_EPSILON (1.0f / 4096.0f)

/* ---------- macros */

/* ---------- structures */

typedef void (*bsp3d_line_leaf_proc)(
	real_point3d const *point0,
	real_point3d const *point1,
	long leaf_index,
	void *context);

typedef void (*bsp3d_polygon_leaf_proc)(
	real_point3d const *vertices,
	short vertex_count,
	long leaf_index,
	long plane_designator,
	void *context);

/* ---------- prototypes */

short convex_polygon3d_clip_to_plane(
	short vertex_count,
	real_point3d const *vertices,
	real_plane3d const *plane,
	short maximum_vertex_count,
	real_point3d *clipped_vertices,
	short *vertex_indices,
	real epsilon,
	boolean keep_degenerate);

long bsp3d_clip_polygon_to_leaves_recursive(
	struct bsp3d const *bsp,
	long node_index,
	long plane_designator,
	real_point3d const *vertices,
	short vertex_count,
	real epsilon,
	bsp3d_polygon_leaf_proc proc,
	void *context);

static __inline real bsp3d_plane_distance_to_point(
	real_plane3d const *plane,
	real_point3d const *point)
{
	return point->x*plane->n.i + point->y*plane->n.j + point->z*plane->n.k - plane->d;
}

static __inline real bsp3d_polygon_plane_distance_to_point(
	real_plane3d const *plane,
	real_point3d const *point)
{
	return plane->n.i*point->x + plane->n.j*point->y + plane->n.k*point->z - plane->d;
}

/* ---------- globals */

extern long node_count;

/* ---------- public code */

long bsp3d_test_point(
	struct bsp3d const *bsp,
	long node_index,
	union real_point3d const *point)
{
	do
	{
		struct bsp3d_node const *node = TAG_BLOCK_GET_ELEMENT(
			&bsp->nodes,
			node_index,
			struct bsp3d_node);
		real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(
			&bsp->planes,
			node->plane_designator,
			real_plane3d);

#ifdef HALO_N64
		/* (plane3d_distance_to_point's operations in place, in its order: on
		the N64 it is two calls a node) */
		node_index = BSP_FLAGGED_INDEX(node->children[
			point->x*plane->n.i + point->y*plane->n.j + point->z*plane->n.k - plane->d >= 0.f]);
#else
		node_index = BSP_FLAGGED_INDEX(node->children[plane3d_distance_to_point(plane, point) >= 0.f]);
#endif
	}
	while (!(node_index & LONG_MIN));

	if (node_index != NONE)
		return node_index & LONG_MAX;

	return NONE;
}

#ifdef HALO_N64
/* A walk back along a ray (point + vector*t) from t to 0, a step at a time,
asks at each place whether it is in a leaf, until one is. Inside solid ground
that can be 500,000 places. The answer: the t from which the walk can go on
without a change, as every place that it leaves out is solid.

The ray's part from 0 to t goes down the tree in one piece, cut where it
crosses a plane, its upper end first: so the first leaf on the way is the
highest. A place is asked for in rounded numbers, so a cut is not sharp: up to
"doubt" from a plane both of its sides are looked at. All the rounding of a
place and of its distance from a plane, here and in bsp3d_test_point, comes to
less than 32/2^24 of the coordinates' sum; the doubt is twice that, and 1/512
unit more.

(Rarely run: kept out of the ray's own code, which runs all the time.) */
__attribute__((cold, noinline)) real n64_bsp3d_skip_solid(
	struct bsp3d const *bsp,
	real_point3d const *point,
	real_vector3d const *vector,
	real t,
	real step)
{
	/* the parts that wait for the one above them: at most one for each node
	on the way down */
	struct
	{
		long node_index;
		real t0, t1;
	} waiting[64], part = { 0, 0.f, t };
	short waiting_count = 0;
	real open_t = -1.f;
	real doubt = 1.f/512 + (fabsf(point->x) + fabsf(point->y) + fabsf(point->z) +
		(fabsf(vector->i) + fabsf(vector->j) + fabsf(vector->k))*t)/(1 << 18);

	/* (an endless ray has a step of 0: its walk would never end) */
	if (t - step == t)
		return 0.f;
	/* (not a number, or hundreds of miles away: a step at a time) */
	if (!(doubt < 1.f))
		return t;

	for (;;)
	{
		struct bsp3d_node const *node = TAG_BLOCK_GET_ELEMENT(
			&bsp->nodes,
			part.node_index,
			struct bsp3d_node);
		real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(
			&bsp->planes,
			node->plane_designator,
			real_plane3d);
		real distance = point->x*plane->n.i + point->y*plane->n.j + point->z*plane->n.k - plane->d;
		real rate = vector->i*plane->n.i + vector->j*plane->n.j + vector->k*plane->n.k;
		real distance0 = distance + rate*part.t0;
		real distance1 = distance + rate*part.t1;
		short side = distance1 > distance0;

		if (distance0 > doubt && distance1 > doubt)
		{
			side = 1;
		}
		else if (distance0 < -doubt && distance1 < -doubt)
		{
			side = 0;
		}
		else
		{
			if (waiting_count == NUMBEROF(waiting))
				return t;
			waiting[waiting_count] = part;
			waiting[waiting_count].node_index = BSP_FLAGGED_INDEX(node->children[!side]);
			if (fabsf(distance0) > doubt || fabsf(distance1) > doubt)
			{
				real crossing = -distance/rate;
				real room = 2.f*doubt/fabsf(rate);

				part.t0 = MAX(part.t0, crossing - room);
				waiting[waiting_count].t1 = MIN(part.t1, crossing + room);
			}
			waiting_count++;
		}
		part.node_index = BSP_FLAGGED_INDEX(node->children[side]);

		while (part.node_index & LONG_MIN)
		{
			if (part.node_index != NONE)
				open_t = part.t1;
			/* (a part that ends below a leaf already found is of no use) */
			do
			{
				if (!waiting_count)
					goto done;
				part = waiting[--waiting_count];
			}
			while (part.t1 <= open_t);
		}
	}

done:
	if (open_t < 0.f)
		return 0.f;

	/* Down to open_t by the walk's own subtractions, so that t is the same to
	the bit. Between two powers of two a float is a whole number of units, and
	the same step takes the same number of them each time (of two equally near
	numbers the even one is taken: from the first step on it is always the same
	side). So the steps that stay there are one division. */
	while (t - step > open_t)
	{
		union { real value; long bits; } from, to, lowest;

		from.value = t -= step;
		to.value = t - step;
		lowest.value = open_t;
		if (to.bits == from.bits)
			return 0.f;
		if (!((from.bits ^ to.bits) >> 23))
		{
			lowest.bits = MAX(lowest.bits, from.bits & (0xFF << 23)) + 1;
			if (from.bits > lowest.bits)
			{
				from.bits -= (from.bits - lowest.bits)/(from.bits - to.bits)*(from.bits - to.bits);
				t = from.value;
			}
		}
	}

	return t;
}
#endif

long bsp3d_clip_line_to_leaves(
	struct bsp3d const *bsp,
	long node_index,
	real_point3d const *p0,
	real_point3d const *p1,
	bsp3d_line_leaf_proc handler,
	void *user_data)
{
	real_point3d intersection;
	boolean p0_flags[2];
	boolean p1_flags[2];
	short child_index;

	long intersected_leaf_count = 0;
	struct bsp3d_node const *node = TAG_BLOCK_GET_ELEMENT(&bsp->nodes, node_index, struct bsp3d_node);
	real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(&bsp->planes, node->plane_designator, real_plane3d);
	real p0_d = bsp3d_plane_distance_to_point(plane, p0);
	real p1_d = bsp3d_plane_distance_to_point(plane, p1);

	if (!node_index)
	{
		node_count = 0;
	}

	++node_count;

	p0_flags[0] = p0_d < -CLIP_LINE_EPSILON;
	p0_flags[1] = p0_d > CLIP_LINE_EPSILON;
	p1_flags[0] = p1_d < -CLIP_LINE_EPSILON;
	p1_flags[1] = p1_d > CLIP_LINE_EPSILON;

	if (p0_flags[0] && p1_flags[1] || p0_flags[1] && p1_flags[0])
	{
		real_vector3d p0p1;
		real t;

		vector_from_points3d(p0, p1, &p0p1);
		t = vector_intersect_plane3d(p0, &p0p1, plane);

		match_assert(
			"c:\\halo\\SOURCE\\physics\\bsp3d.c",
			73,
			t>0.f && t<1.f);

		point_from_line3d(p0, &p0p1, t, &intersection);
	}

	for (child_index = 0; child_index < 2; child_index++)
	{
		if (p0_flags[child_index] || p1_flags[child_index] ||
			!p0_flags[child_index==0] && !p1_flags[child_index==0])
		{
			real_point3d const *c0 = p0_flags[child_index == 0] ? &intersection : p0;
			real_point3d const *c1 = p1_flags[child_index == 0] ? &intersection : p1;
			long child = BSP_FLAGGED_INDEX(node->children[child_index]);

			if (child & LONG_MIN)
			{
				if (child != NONE)
				{
					if (handler)
					{
						handler(c0, c1, child & LONG_MAX, user_data);
					}

					++intersected_leaf_count;
				}
			}
			else
			{
				intersected_leaf_count += bsp3d_clip_line_to_leaves(bsp, child, c0, c1, handler, user_data);
			}
		}
	}

	return intersected_leaf_count;
}

long bsp3d_clip_polygon_to_leaves(
	struct bsp3d const *bsp,
	long node_index,
	real_point3d const *vertices,
	short vertex_count,
	real epsilon,
	bsp3d_polygon_leaf_proc proc,
	void *context)
{
	long result = bsp3d_clip_polygon_to_leaves_recursive(
		bsp,
		node_index,
		NONE,
		vertices,
		vertex_count,
		epsilon,
		proc,
		context);

	return result;
}

/* ---------- private code */

long bsp3d_clip_polygon_to_leaves_recursive(
	struct bsp3d const *bsp,
	long node_index,
	long plane_designator,
	real_point3d const *vertices,
	short vertex_count,
	real epsilon,
	bsp3d_polygon_leaf_proc proc,
	void *context)
{
	real_point3d clipped_polygon_storage[2][MAXIMUM_VERTICES_PER_CLIPPED_POLYGON];
	real_point3d const *clipped_polygons[2];
	short clipped_counts[2];

	short vertex_index;
	short child_index;

	long intersected_leaf_count = 0;
	struct bsp3d_node const *node = TAG_BLOCK_GET_ELEMENT(
		&bsp->nodes,
		node_index,
		struct bsp3d_node);
	real_plane3d const *plane = TAG_BLOCK_GET_ELEMENT(
		&bsp->planes,
		node->plane_designator,
		real_plane3d);

	match_assert(
		"c:\\halo\\SOURCE\\physics\\bsp3d.c",
		149,
		vertex_count>=NUMBER_OF_VERTICES_PER_TRIANGLE);
	match_assert(
		"c:\\halo\\SOURCE\\physics\\bsp3d.c",
		151,
		vertex_count<MAXIMUM_VERTICES_PER_CLIPPED_POLYGON);

	for (vertex_index = 0; vertex_index < vertex_count; vertex_index++)
	{
		if (!(fabs(bsp3d_polygon_plane_distance_to_point(plane, &vertices[vertex_index])-0.0f) < epsilon))
		{
			break;
		}
	}

	if (vertex_index == vertex_count)
	{
		real_vector3d p0p2;
		real_vector3d p0p1;
		real_vector3d n;
		boolean facing;
		real_vector3d *edge2 = &p0p2;

		vector_from_points3d(&vertices[0], &vertices[1], &p0p1);
		vector_from_points3d(&vertices[0], &vertices[2], edge2);
		cross_product3d(edge2, &p0p1, &n);

		facing = dot_product3d(&n, &plane->n) > 0.0f;
		clipped_polygons[facing] = vertices;
		clipped_counts[facing] = vertex_count;
		clipped_counts[!facing] = 0;

		if (facing)
		{
			plane_designator = LONG_MIN | node_index & LONG_MAX;
		}
		else
		{
			plane_designator = node_index & LONG_MAX;
		}
	}
	else
	{
		real_plane3d back_plane;

		plane3d_negate(plane, &back_plane);
		clipped_counts[0] = convex_polygon3d_clip_to_plane(
			vertex_count,
			vertices,
			&back_plane,
			NUMBEROF(clipped_polygon_storage[0]),
			clipped_polygon_storage[0],
			NULL,
			epsilon,
			FALSE);
		clipped_counts[1] = convex_polygon3d_clip_to_plane(
			vertex_count,
			vertices,
			plane,
			NUMBEROF(clipped_polygon_storage[1]),
			clipped_polygon_storage[1],
			NULL,
			epsilon,
			FALSE);
		match_assert(
			"c:\\halo\\SOURCE\\physics\\bsp3d.c",
			185,
			clipped_counts[0]!=NONE && clipped_counts[1]!=NONE);

		clipped_polygons[0] = clipped_polygon_storage[0];
		clipped_polygons[1] = clipped_polygon_storage[1];
	}

	for (child_index = 0; child_index < NUMBEROF(clipped_counts); child_index++)
	{
		if (clipped_counts[child_index])
		{
			if (BSP_FLAGGED_INDEX(node->children[child_index]) & LONG_MIN)
			{
				if (BSP_FLAGGED_INDEX(node->children[child_index]) != NONE)
				{
					if (proc)
					{
						proc(
							clipped_polygons[child_index],
							clipped_counts[child_index],
							BSP_FLAGGED_INDEX(node->children[child_index]) & LONG_MAX,
							plane_designator,
							context);
					}

					intersected_leaf_count++;
				}
			}
			else
			{
				intersected_leaf_count += bsp3d_clip_polygon_to_leaves_recursive(
					bsp,
					BSP_FLAGGED_INDEX(node->children[child_index]),
					plane_designator,
					clipped_polygons[child_index],
					clipped_counts[child_index],
					epsilon,
					proc,
					context);
			}
		}
	}

	return intersected_leaf_count;
}
