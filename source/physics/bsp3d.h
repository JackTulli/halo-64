/*
BSP3D.H

header included in hcex build.
*/

#ifndef __BSP3D_H
#define __BSP3D_H
#pragma once


/* ---------- headers */

#include "tag_files/tag_groups.h"
#include "math/real_math.h"

/* ---------- constants */

/* ---------- macros */

#ifdef HALO_N64
/* The N64's collision is two thirds the size (tools/n64/collision.py): 16-bit
indices, in two stored forms, told apart by their type. BSP_FLAGGED_INDEX gives
the 32-bit form the rest of the code reads for both (the flag in bit 31).
- bsp_flagged_index: a 2D root (a node or a surface) and a reference's plane
  designator (flipped or not) keep their flag in bit 15 and NONE is 0xFFFF.
- bsp_child_index: a 3D node's child (a node, a leaf, NONE: solid) is one
  signed number, stored BSP_CHILD_BIAS below itself: a node from 0 up, NONE
  -1, a leaf from -2 down. So a level may have 45,056 nodes and 20,479 leaves
  (Infinity: 38,962 and 19,389), and a walk down the nodes adds the bias and
  tests the sign, no more. */
typedef unsigned short bsp_flagged_index;
typedef short bsp_child_index;
#define BSP_CHILD_BIAS 0x3000
/* (in place always: as a call it costs a node more than the smaller data
saves) */
#define BSP_INDEX_INLINE static __inline __attribute__((always_inline))
BSP_INDEX_INLINE long bsp_flagged_index_unpack(long value)
{
	if (value >= 0)
		return value;

	return value == NONE ? NONE : (long)(value & (LONG_MIN | 0x7FFF));
}
BSP_INDEX_INLINE long bsp_child_index_unpack(long child)
{
	child += BSP_CHILD_BIAS;
	if (child >= 0)
		return child;

	return child == NONE ? NONE : (long)(LONG_MIN | (-2 - child));
}
/* (and the stored child from the 32-bit form) */
#define BSP_CHILD_FROM_INDEX(index) \
	((bsp_child_index)(((index) >= 0 || (index) == NONE ? (index) : -2 - ((index) & LONG_MAX)) - BSP_CHILD_BIAS))
#define BSP_FLAGGED_INDEX(value) \
	(__builtin_types_compatible_p(__typeof__(value), bsp_child_index) ? \
		bsp_child_index_unpack(value) : \
		bsp_flagged_index_unpack((short)(value)))
#else
typedef long bsp_flagged_index;
typedef long bsp_child_index;
#define BSP_FLAGGED_INDEX(value) ((long)(value))
#endif

/* ---------- structures */

struct bsp3d
{
	struct tag_block nodes;
	struct tag_block planes;
};

#ifdef HALO_N64
struct bsp3d_node
{
	short plane_designator;
	bsp_child_index children[2];
};

typedef char bsp3d_node_size_check[
	sizeof(struct bsp3d_node) == 0x6 ? 1 : -1];
#else
struct bsp3d_node
{
	long plane_designator;
	long children[2];
};

typedef char bsp3d_node_size_check[
	sizeof(struct bsp3d_node) == 0xC ? 1 : -1];
#endif

/* ---------- prototypes/BSP3D.C */

long bsp3d_test_point(struct bsp3d const *bsp, long node_index, union real_point3d const *point);
#ifdef HALO_N64
real n64_bsp3d_skip_solid(struct bsp3d const *bsp, union real_point3d const *point, union real_vector3d const *vector, real t, real step);
#endif

/* ---------- globals */

/* ---------- public code */

__inline real_plane3d *bsp3d_get_plane_from_designator(
	struct bsp3d const *bsp,
	long plane_designator,
	real_plane3d *result)
{
	real_plane3d* plane = TAG_BLOCK_GET_ELEMENT(&bsp->planes, plane_designator & LONG_MAX, real_plane3d);

	if (plane_designator & LONG_MIN)
	{
		plane3d_negate(plane, result);
	}
	else
	{
		*result = *plane;
	}

	return result;
}

#endif // __BSP3D_H
