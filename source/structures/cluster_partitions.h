/*
CLUSTER_PARTITIONS.H

header included in hcex build.
*/

#ifndef __CLUSTER_PARTITIONS_H
#define __CLUSTER_PARTITIONS_H
#pragma once

/* ---------- headers */

#include "math/real_math.h"
#include "memory/data.h"
#ifdef HALO_N64
#include "objects/data_reference.h"
#endif

/* ---------- constants */

/* ---------- macros */

/* ---------- structures */

struct cluster_partition
{
	long *cluster_first_data_references;
	struct data_array *data_reference_data;
	struct data_array *cluster_reference_data;
};

/* ---------- prototypes/CLUSTER_PARTITIONS.C */

void cluster_partition_new(
	struct cluster_partition *partition,
	char const *name);
void cluster_partition_make_valid(
	struct cluster_partition *partition);
void cluster_partition_make_invalid(
	struct cluster_partition *partition);
void cluster_partition_delete(
	struct cluster_partition *partition);
void cluster_partition_copy(
	struct cluster_partition *result,
	struct cluster_partition const *source);
void cluster_partition_reconnect(
	struct cluster_partition *partition,
	long datum_index,
	long *first_cluster_reference,
	real_point3d const *position,
	float radius,
	struct location const *location);
void cluster_partition_disconnect(
	struct cluster_partition *partition,
	long datum_index,
	long *first_cluster_reference);
#ifdef HALO_N64
boolean n64_cluster_partition_reconnect_in_place(
	struct cluster_partition *partition,
	long datum_index,
	long first_cluster_reference,
	short const *cluster_indices,
	short cluster_count);
#endif
long cluster_partition_get_first_datum(
	struct cluster_partition const *partition,
	long *reference_index,
	short cluster_index);
long cluster_partition_get_next_datum(
	struct cluster_partition const *partition,
	long *reference_index);
long cluster_partition_get_first_cluster(
	struct cluster_partition const *partition,
	long *reference_index,
	long first_cluster_reference);
long cluster_partition_get_next_cluster(
	struct cluster_partition const *partition,
	long *reference_index);
#ifdef HALO_N64
void n64_cluster_partition_refresh(
	struct cluster_partition *partition,
	long datum_index,
	long first_cluster_reference);
#endif


#ifdef HALO_N64
void n64_cluster_partition_move(
	struct cluster_partition *partition,
	long datum_index,
	long *first_cluster_reference,
	real_point3d const *position,
	float radius,
	struct location const *location);
#endif

/* ---------- globals */

#ifdef HALO_N64
/* counts the reconnects and disconnects of collideable objects: when it has
moved, a vehicle step's near list and the projectiles' list (collisions.c)
drop their cluster lists at their next lookup */
extern unsigned long n64_cluster_partition_changes;
/* counts the reconnects and disconnects of collideable objects other than
weapons and equipment, which a falling item's ray does not test: an item
list (collisions.c) drops its cluster lists when it has moved */
extern unsigned long n64_cluster_partition_changes_for_items;
#endif

/* ---------- public code */

#ifdef HALO_N64
/* cluster_partition_get_first_datum and cluster_partition_get_next_datum, always
inline: the same references in the same order. For the loops that walk every
object of a cluster for each ray, pill or place they are asked about: on a large
level most of these objects are out of reach, and the calls for each were a good
part of its cost. The first datum is the next one from the first reference, so
that a loop holds the code once:

	for (reference_index = n64_cluster_partition_first_reference(partition, cluster_index);
		(datum_index = n64_cluster_partition_next_datum(partition, &reference_index)) != NONE;) */
static __inline__ __attribute__((always_inline)) long n64_cluster_partition_first_reference(
	struct cluster_partition const *partition,
	short cluster_index)
{
	return partition->cluster_first_data_references[cluster_index];
}

static __inline__ __attribute__((always_inline)) long n64_cluster_partition_next_datum(
	struct cluster_partition const *partition,
	long *reference_index)
{
	return n64_reference_list_next(partition->data_reference_data, reference_index);
}
#endif

#endif // __CLUSTER_PARTITIONS_H
