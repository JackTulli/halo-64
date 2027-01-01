/*
DATA_REFERENCE.H

an element of a reference list (reference_lists.h), and the step from one to
the next.
*/

#ifndef __DATA_REFERENCE_H
#define __DATA_REFERENCE_H
#pragma once

/* ---------- headers */

#include "memory/data.h"

/* ---------- structures */

struct data_reference
{
	short identifier;
	word pad;
	long datum_index;
	long next_reference_index;
};

#ifdef HALO_N64
typedef char n64_data_reference_size_assert[sizeof(struct data_reference) == 12 ? 1 : -1];
#endif

/* ---------- public code */

#ifdef HALO_N64
/* the step of reference_list_get_next_datum_index, always inline: for that
function, and for a loop that walks a cluster's objects and should not call it
for each (n64_cluster_partition_next_datum, cluster_partitions.h) */
static __inline__ __attribute__((always_inline)) long n64_reference_list_next(
	struct data_array const *array,
	long *reference_index)
{
	long result;
	struct data_reference const *reference;

	if (*reference_index!=NONE)
	{
		/* datum_get's tests, inline and without its multiply: every
		reference list is reference_list_new's, an array of
		sizeof(struct data_reference) elements. A cluster's objects are
		walked through here for each collision query (a reference and a call
		to datum_get for each object in the clusters it reaches). As in
		objects.h's object lookups, one unsigned compare of the index's low
		half stands for "not negative, below the count"; an index that is no
		reference's reads through NULL, as datum_get's did. */
		long index = *reference_index;
		unsigned long absolute_index = (unsigned short)index;
		long identifier = index >> 16;

		reference = NULL;
		if (absolute_index < (unsigned long)(unsigned short)array->count)
		{
			reference = (struct data_reference const *)array->data + absolute_index;
			if (identifier ? reference->identifier != identifier : !reference->identifier)
				reference = NULL;
		}
		*reference_index = reference->next_reference_index;
		result = reference->datum_index;
	}
	else
	{
		result = NONE;
	}

	return result;
}
#endif

#endif // __DATA_REFERENCE_H
