/*
COLLISION_BSP_DEFINITIONS.H

header included in hcex build.
*/

#ifndef __COLLISION_BSP_DEFINITIONS_H
#define __COLLISION_BSP_DEFINITIONS_H
#pragma once


/* ---------- headers */

#include "bsp2d.h"
#include "bsp3d.h"

#include "math/real_math.h"

/* ---------- constants */

enum
{
	MAXIMUM_BSP2D_REFERENCES_PER_COLLISION_BSP = 131072,
	MAXIMUM_SURFACES_PER_COLLISION_BSP = 131072,
	MAXIMUM_EDGES_PER_COLLISION_BSP = 262144,
	MAXIMUM_VERTICES_PER_COLLISION_BSP = 131072,
	MAXIMUM_VERTICES_PER_COLLISION_SURFACE = 8,
	MAXIMUM_EDGES_PER_COLLISION_SURFACE = 8,
};

/* ---------- macros */

/* ---------- structures */

struct collision_surface
{
	long plane_designator;
	long first_edge_index;
	byte flags;
	byte breakable_surface_index;
	short material_index;
};

#ifdef HALO_N64
/* (16-bit indices, NONE -1 as before -- an edge's are plain indices, read
into longs unchanged; bsp3d.h) */
struct collision_edge
{
	short vertex_indices[2];
	short edge_indices[2];
	short surface_indices[2];
};
#else
struct collision_edge
{
	long vertex_indices[2];
	long edge_indices[2];
	long surface_indices[2];
};
#endif

struct collision_vertex
{
	real_point3d point;
	long first_edge_index;
};

typedef char collision_surface_size_assert[
	sizeof(struct collision_surface) == 0x0C ? 1 : -1];
typedef char collision_surface_first_edge_index_offset_assert[
	offsetof(struct collision_surface, first_edge_index) == 0x04 ? 1 : -1];
typedef char collision_surface_material_index_offset_assert[
	offsetof(struct collision_surface, material_index) == 0x0A ? 1 : -1];
#ifdef HALO_N64
typedef char collision_edge_size_assert[
	sizeof(struct collision_edge) == 0x0C ? 1 : -1];
#else
typedef char collision_edge_size_assert[
	sizeof(struct collision_edge) == 0x18 ? 1 : -1];
typedef char collision_edge_edge_indices_offset_assert[
	offsetof(struct collision_edge, edge_indices) == 0x08 ? 1 : -1];
typedef char collision_edge_surface_indices_offset_assert[
	offsetof(struct collision_edge, surface_indices) == 0x10 ? 1 : -1];
#endif
typedef char collision_vertex_size_assert[
	sizeof(struct collision_vertex) == 0x10 ? 1 : -1];
typedef char collision_vertex_first_edge_index_offset_assert[
	offsetof(struct collision_vertex, first_edge_index) == 0x0C ? 1 : -1];

struct collision_bsp
{
	struct bsp3d bsp3d;
	struct tag_block leaves;
	struct tag_block bsp2d_references;
	struct bsp2d bsp2d;
	struct tag_block surfaces;			// collision_surface
	struct tag_block edges;				// collision_edge
	struct tag_block vertices;			// collision_vertex
};

#ifdef HALO_N64
/* The ball around an object's BSP, its surfaces and its solid space, in the
model's place (tools/n64/collision_ball.py). The converter writes it in the
words of the first four blocks that hold their definition elsewhere. radius
0: none (a map converted before it) */
#define N64_BSP_BALL(bsp, block) (((union n64_ball_word const *)&(bsp)->block.definition)->value)
#define N64_BSP_BALL_X(bsp) N64_BSP_BALL(bsp, bsp3d.nodes)
#define N64_BSP_BALL_Y(bsp) N64_BSP_BALL(bsp, bsp3d.planes)
#define N64_BSP_BALL_Z(bsp) N64_BSP_BALL(bsp, leaves)
#define N64_BSP_BALL_RADIUS(bsp) N64_BSP_BALL(bsp, bsp2d_references)

union n64_ball_word
{
	struct tag_block_definition *definition;
	real value;
};

/* The box around the same surfaces and solid space, along the node's axes: the low
and the high end of each in 256ths, in the next three blocks. The ball around a
tall tree's trunk is a hundred times as large. Both 0: none (a BSP without a ball,
or a map converted before it) */
#define N64_BSP_BOX(bsp, block) (((union n64_box_word const *)&(bsp)->block.definition)->ends)
#define N64_BSP_BOX_X(bsp) N64_BSP_BOX(bsp, bsp2d.nodes)
#define N64_BSP_BOX_Y(bsp) N64_BSP_BOX(bsp, surfaces)
#define N64_BSP_BOX_Z(bsp) N64_BSP_BOX(bsp, edges)
#define N64_BSP_BOX_UNIT (1.f/256.f)

union n64_box_word
{
	struct tag_block_definition *definition;
	short ends[2];
};

/* The level's BSP with the few 3D nodes around a falling body (collision_bsp.c,
n64_near_bsp_begin). The body's relaxation keeps it on its stack. */
enum
{
	MAXIMUM_N64_NEAR_BSP_NODES = 128,
};

struct n64_near_bsp
{
	struct collision_bsp bsp; /* the level's, but for the nodes */
	real_point3d center;
	real radius;
	real slop;
	short node_count;
	boolean full;
	struct bsp3d_node nodes[MAXIMUM_N64_NEAR_BSP_NODES];
};
#endif

struct collision_node
{
	char name[32];
	short region_index;
	short parent_node_index;
	short next_sibling_node_index;
	short first_child_node_index;
	long unused[2];
	word pad;
	short runtime_damage_part;
	struct tag_block bsps;
};

/* ---------- prototypes/COLLISION_BSP_DEFINITIONS.C */

/* ---------- globals */

extern struct tag_field global_collision_bsp_fields[9];

/* ---------- public code */

#endif // __COLLISION_BSP_DEFINITIONS_H
