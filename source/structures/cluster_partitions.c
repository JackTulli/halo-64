/*
CLUSTER_PARTITIONS.C

symbols in this file:
00180C10 0080:
	_reference_list_remove (0000)
00180C90 00c0:
	_reference_list_copy (0000)
00180D50 00d0:
	_cluster_partition_new (0000)
00180E20 0030:
	_cluster_partition_make_valid (0000)
00180E50 0030:
	_cluster_partition_make_invalid (0000)
00180E80 0030:
	_cluster_partition_delete (0000)
00180EB0 0030:
	_cluster_partition_get_next_datum (0000)
00180EE0 0040:
	_cluster_partition_get_first_cluster (0000)
00180F20 0030:
	_cluster_partition_get_next_cluster (0000)
00180F50 0050:
	_cluster_partition_copy (0000)
00180FA0 0050:
	_code_00180fa0 (0000)
00180FF0 0200:
	_cluster_partition_reconnect (0000)
001811F0 00b0:
	_cluster_partition_disconnect (0000)
001812A0 0080:
	_cluster_partition_get_first_datum (0000)
002A0A94 003a:
	??_C@_0DK@NMKBPPFN@attempt?5to?5remove?5invalid?5elemen@ (0000)
002A0AD0 001d:
	??_C@_0BN@NFEHOLIC@?4?4?2objects?2reference_lists?4h?$AA@ (0000)
002A0AF0 002d:
	??_C@_0CN@HMHOKAKO@result?9?$DOmaximum_count?$DN?$DNsource?9?$DOm@ (0000)
002A0B20 001b:
	??_C@_0BL@LCCDAOLG@result?9?$DOsize?$DN?$DNsource?9?$DOsize?$AA@ (0000)
002A0B3C 002f:
	??_C@_0CP@NPCAPMLK@couldn?8t?5allocate?5?$CFs?5cluster?5par@ (0000)
002A0B6C 000b:
	??_C@_0L@LMJLHDGO@?$CFs?5cluster?$AA@ (0000)
002A0B78 000b:
	??_C@_0L@FHNEJCED@cluster?5?$CFs?$AA@ (0000)
002A0B84 0013:
	??_C@_0BD@HGMPGNNE@cluster?5references?$AA@ (0000)
002A0B98 004d:
	??_C@_0EN@JKAMLONC@cluster_index?$DO?$DN0?5?$CG?$CG?5cluster_inde@ (0000)
002A0BE8 002f:
	??_C@_0CP@DHFJNEOJ@c?3?2halo?2SOURCE?2structures?2cluste@ (0000)
002A0C18 0028:
	??_C@_0CI@IEBPGENP@an?5object?5or?5light?5spanned?5?$CFd?5cl@ (0000)
002A0C40 001f:
	??_C@_0BP@ELGEMBFB@?$CKfirst_cluster_reference?$DN?$DNNONE?$AA@ (0000)
002A0C60 0018:
	??_C@_0BI@INKNBGDF@first_cluster_reference?$AA@ (0000)
002A0C78 000a:
	??_C@_09IKAEIPAD@partition?$AA@ (0000)
*/

/* ---------- headers */

#include "cseries/cseries.h"
#include "cseries/errors.h"
#include "memory/data.h"
#include "objects/objects.h"
#include "objects/reference_lists.h"
#include "saved games/game_state.h"
#include "scenario/scenario.h"
#include "cluster_partitions.h"
#include "structure_bsp_definitions.h"
#include "structures/structures.h"

/* ---------- constants */

/* ---------- macros */

/* ---------- structures */

/* ---------- prototypes */

void reference_list_remove(
	struct data_array *array,
	long *first_reference_index,
	long datum_index);
void reference_list_copy(
	struct data_array *result,
	struct data_array *source);

static long *code_00180fa0(
	struct cluster_partition *partition,
	short cluster_index);

/* ---------- globals */

#ifdef HALO_N64
extern struct cluster_partition light_cluster_partition;
unsigned long n64_cluster_partition_changes;
unsigned long n64_cluster_partition_changes_for_items;

static void n64_cluster_partition_changed(
	struct cluster_partition const *partition,
	long datum_index)
{
	if (partition != &collideable_object_cluster_partition)
		return;
	n64_cluster_partition_changes++;
	if (!TEST_FLAG(FLAG(_object_type_weapon) | FLAG(_object_type_equipment), object_header_get(datum_index)->type))
		n64_cluster_partition_changes_for_items++;
}
#endif

/* ---------- public code */

void reference_list_remove(
	struct data_array *array,
	long *first_reference_index,
	long datum_index)
{
	long *reference_index = first_reference_index;
	struct data_reference *reference;

	while (*reference_index != NONE)
	{
		reference = (struct data_reference *)datum_get(array, *reference_index);
		if (reference->datum_index == datum_index)
		{
			datum_delete(array, *reference_index);
			*reference_index = reference->next_reference_index;

			return;
		}

		reference_index = &reference->next_reference_index;
	}

	match_vassert(
		"..\\objects\\reference_lists.h",
		0x6d,
		FALSE,
		csprintf(temporary, "attempt to remove invalid element %ld from reference list", datum_index));

	return;
}

/* The initialization and cursor-advance order preserve January's coalescing
 * of the source cursor into EBX and the loop index into ESI. */
void reference_list_copy(
	struct data_array *result,
	struct data_array *source)
{
	short absolute_index;
	struct data_reference *source_reference;
	struct data_reference *result_reference;

	match_assert("..\\objects\\reference_lists.h", 0x88, result->size==source->size);
	match_assert("..\\objects\\reference_lists.h", 0x89, result->maximum_count==source->maximum_count);
	absolute_index = 0;
	result_reference = result->data;
	source_reference = source->data;
	while (absolute_index < result->maximum_count)
	{
		if (source_reference->identifier)
		{
			*result_reference = *source_reference;
		}
		else if (result_reference->identifier)
		{
			datum_delete(result, absolute_index);
		}

		absolute_index++;
		source_reference++;
		result_reference++;
	}

	return;
}

void cluster_partition_new(
	struct cluster_partition *partition,
	char const *name)
{
	char cluster_name[256];
	short maximum_count = 2048;

#if defined(HALO_LINUX) || defined(HALO_N64)
	maximum_count = HALO_PORT_MAXIMUM_CLUSTER_REFERENCES;
#endif
#ifdef HALO_N64
	if (partition == &collideable_object_cluster_partition)
		maximum_count = HALO_PORT_MAXIMUM_COLLIDEABLE_OBJECT_CLUSTER_REFERENCES;
	else if (partition == &light_cluster_partition)
		maximum_count = HALO_PORT_MAXIMUM_LIGHT_CLUSTER_REFERENCES;
#endif

	partition->cluster_first_data_references = game_state_malloc(
		name,
		"cluster references",
		MAXIMUM_CLUSTERS_PER_STRUCTURE * sizeof(*partition->cluster_first_data_references));

	sprintf(cluster_name, "cluster %s", name);
	partition->data_reference_data = reference_list_new(cluster_name, maximum_count);

	sprintf(cluster_name, "%s cluster", name);
	partition->cluster_reference_data = reference_list_new(cluster_name, maximum_count);

	if (!partition->cluster_first_data_references ||
		!partition->cluster_reference_data ||
		!partition->data_reference_data)
	{
		error(_error_immediate, "couldn't allocate %s cluster partition globals", name);
	}

	return;
}

void cluster_partition_make_valid(
	struct cluster_partition *partition)
{
	csmemset(
		partition->cluster_first_data_references,
		NONE,
		MAXIMUM_CLUSTERS_PER_STRUCTURE * sizeof(*partition->cluster_first_data_references));
	data_make_valid(partition->cluster_reference_data);
	data_make_valid(partition->data_reference_data);

	return;
}

void cluster_partition_make_invalid(
	struct cluster_partition *partition)
{
	if (partition->cluster_reference_data->valid)
		data_make_invalid(partition->cluster_reference_data);

	if (partition->data_reference_data->valid)
		data_make_invalid(partition->data_reference_data);

	return;
}

void cluster_partition_delete(
	struct cluster_partition *partition)
{
	if (partition->cluster_first_data_references)
		partition->cluster_first_data_references = NULL;

	if (partition->cluster_reference_data)
		partition->cluster_reference_data = NULL;

	if (partition->data_reference_data)
		partition->data_reference_data = NULL;

	return;
}

void cluster_partition_copy(
	struct cluster_partition *result,
	struct cluster_partition const *source)
{
	csmemcpy(
		result->cluster_first_data_references,
		source->cluster_first_data_references,
		global_structure_bsp_get()->clusters.count * sizeof(*result->cluster_first_data_references));
	reference_list_copy(
		result->cluster_reference_data,
		source->cluster_reference_data);
	reference_list_copy(
		result->data_reference_data,
		source->data_reference_data);

	return;
}

long cluster_partition_get_next_datum(
	struct cluster_partition const *partition,
	long *reference_index)
{
	return reference_list_get_next_datum_index(partition->data_reference_data, reference_index);
}

long cluster_partition_get_first_cluster(
	struct cluster_partition const *partition,
	long *reference_index,
	long first_cluster_reference)
{
	*reference_index = first_cluster_reference;

	return reference_list_get_next_datum_index(partition->cluster_reference_data, reference_index);
}

long cluster_partition_get_next_cluster(
	struct cluster_partition const *partition,
	long *reference_index)
{
	return reference_list_get_next_datum_index(partition->cluster_reference_data, reference_index);
}

#ifdef HALO_N64
/* A disconnect and reconnect of a datum whose clusters stay the same: its
reference goes to the head of each cluster's list, where the reconnect would
have put a new one. cluster_indices: as structure_clusters_in_sphere lists
them. FALSE, and nothing changed: the datum is in other clusters. */
boolean n64_cluster_partition_reconnect_in_place(
	struct cluster_partition *partition,
	long datum_index,
	long first_cluster_reference,
	short const *cluster_indices,
	short cluster_count)
{
	struct data_array *references = partition->data_reference_data;
	long cluster_reference_index;
	long cluster_index;

	/* (the references of a connection: its last cluster first) */
	for (cluster_index = cluster_partition_get_first_cluster(partition, &cluster_reference_index, first_cluster_reference);
		cluster_index != NONE;
		cluster_index = cluster_partition_get_next_cluster(partition, &cluster_reference_index))
	{
		if (cluster_count == 0 || cluster_indices[--cluster_count] != cluster_index)
			return FALSE;
	}
	if (cluster_count != 0)
		return FALSE;

	for (cluster_index = cluster_partition_get_first_cluster(partition, &cluster_reference_index, first_cluster_reference);
		cluster_index != NONE;
		cluster_index = cluster_partition_get_next_cluster(partition, &cluster_reference_index))
	{
		long *first_reference_index = code_00180fa0(partition, (short)cluster_index);
		long *reference_index = first_reference_index;

		while (*reference_index != NONE)
		{
			struct data_reference *reference = (struct data_reference *)datum_get(references, *reference_index);

			if (reference->datum_index == datum_index)
			{
				if (reference_index != first_reference_index)
				{
					long const moved_index = *reference_index;

					*reference_index = reference->next_reference_index;
					reference->next_reference_index = *first_reference_index;
					*first_reference_index = moved_index;
				}
				break;
			}
			reference_index = &reference->next_reference_index;
		}
	}

	return TRUE;
}
#endif

void cluster_partition_reconnect(
	struct cluster_partition *partition,
	long datum_index,
	long *first_cluster_reference,
	real_point3d const *position,
	float radius,
	struct location const *location)
{
	short cluster_indices[64];
	short cluster_count;
	short cluster_index_index;

	match_assert("c:\\halo\\SOURCE\\structures\\cluster_partitions.c", 0x6f, partition);
	match_assert("c:\\halo\\SOURCE\\structures\\cluster_partitions.c", 0x70, first_cluster_reference);
	match_assert("c:\\halo\\SOURCE\\structures\\cluster_partitions.c", 0x71, *first_cluster_reference==NONE);
	match_assert("c:\\halo\\SOURCE\\structures\\cluster_partitions.c", 0x72, position);
	match_assert("c:\\halo\\SOURCE\\structures\\cluster_partitions.c", 0x73, location);

#ifdef HALO_N64
	n64_cluster_partition_changed(partition, datum_index);
#endif
	cluster_count = structure_clusters_in_sphere(
		location->cluster_index,
		position,
		radius,
		NUMBEROF(cluster_indices),
		cluster_indices);

	if (cluster_count > 64)
	{
		error(_error_silent, "an object or light spanned %d clusters.", cluster_count);
		cluster_count = NUMBEROF(cluster_indices);
	}

	for (cluster_index_index = 0; cluster_index_index < cluster_count; cluster_index_index++)
	{
		short const cluster_index = cluster_indices[cluster_index_index];

		reference_list_add(
			partition->cluster_reference_data,
			first_cluster_reference,
			cluster_index);

		reference_list_add(
			partition->data_reference_data,
			code_00180fa0(partition, cluster_index),
			datum_index);
	}

	return;
}

void cluster_partition_disconnect(
	struct cluster_partition *partition,
	long datum_index,
	long *first_cluster_reference)
{
	long cluster_reference_index = *first_cluster_reference;

#ifdef HALO_N64
	n64_cluster_partition_changed(partition, datum_index);
#endif
	while (cluster_reference_index != NONE)
	{
		struct data_reference *cluster_reference = (struct data_reference *)datum_get(
			partition->cluster_reference_data,
			cluster_reference_index);
		short const cluster_index = (short)cluster_reference->datum_index;

		datum_delete(partition->cluster_reference_data, cluster_reference_index);

		reference_list_remove(
			partition->data_reference_data,
			code_00180fa0(partition, cluster_index),
			datum_index);

		cluster_reference_index = cluster_reference->next_reference_index;
	}

	*first_cluster_reference = NONE;

	return;
}

#ifdef HALO_N64
/* a disconnect and reconnect of a datum whose clusters stay the same: its
reference goes to the head of each cluster's list, where the reconnect would
have put a new one */
void n64_cluster_partition_refresh(
	struct cluster_partition *partition,
	long datum_index,
	long first_cluster_reference)
{
	struct data_array *references = partition->data_reference_data;
	long cluster_reference_index;
	long cluster_index;

	for (cluster_index = cluster_partition_get_first_cluster(partition, &cluster_reference_index, first_cluster_reference);
		cluster_index != NONE;
		cluster_index = cluster_partition_get_next_cluster(partition, &cluster_reference_index))
	{
		long *first_reference_index = code_00180fa0(partition, (short)cluster_index);
		long *reference_index = first_reference_index;

		while (*reference_index != NONE)
		{
			struct data_reference *reference = (struct data_reference *)datum_get(references, *reference_index);

			if (reference->datum_index == datum_index)
			{
				if (reference_index != first_reference_index)
				{
					long moved_index = *reference_index;

					*reference_index = reference->next_reference_index;
					reference->next_reference_index = *first_reference_index;
					*first_reference_index = moved_index;
				}
				break;
			}
			reference_index = &reference->next_reference_index;
		}
	}

	return;
}
#endif

#ifdef HALO_N64
/* cluster_partition_disconnect and cluster_partition_reconnect of a datum that
has moved. Most stay in the clusters that they were in, and then their
references stay too: two of them for each cluster were given back and taken
anew at every move */
void n64_cluster_partition_move(
	struct cluster_partition *partition,
	long datum_index,
	long *first_cluster_reference,
	real_point3d const *position,
	float radius,
	struct location const *location)
{
	short cluster_indices[64];
	short cluster_count = structure_clusters_in_sphere(
		location->cluster_index,
		position,
		radius,
		NUMBEROF(cluster_indices),
		cluster_indices);

	if (cluster_count <= NUMBEROF(cluster_indices) &&
		n64_cluster_partition_reconnect_in_place(
			partition,
			datum_index,
			*first_cluster_reference,
			cluster_indices,
			cluster_count))
	{
		n64_cluster_partition_changed(partition, datum_index);
		return;
	}
	cluster_partition_disconnect(partition, datum_index, first_cluster_reference);
	cluster_partition_reconnect(partition, datum_index, first_cluster_reference, position, radius, location);

	return;
}
#endif

long cluster_partition_get_first_datum(
	struct cluster_partition const *partition,
	long *reference_index,
	short cluster_index)
{
	*reference_index = *code_00180fa0((struct cluster_partition *)partition, cluster_index);

	return reference_list_get_next_datum_index(partition->data_reference_data, reference_index);
}

/* ---------- private code */

static long *code_00180fa0(
	struct cluster_partition *partition,
	short cluster_index)
{
	match_assert(
		"c:\\halo\\SOURCE\\structures\\cluster_partitions.c",
		0xd5,
		cluster_index>=0 && cluster_index<global_structure_bsp_get()->clusters.count);

	return &partition->cluster_first_data_references[cluster_index];
}
