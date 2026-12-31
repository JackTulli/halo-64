/*
N64_MODULE_IMPORTS.C

The game's functions the modules call under other names (n64_module_imports.h
says why).
*/

#include "cseries.h"

#include "objects/objects.h"
#include "tag_files/tag_files.h"
#include "tag_files/tag_groups.h"

void *n64_import_object(
	long object_index,
	unsigned long valid_type_flags)
{
	return object_get_and_verify_type(object_index, valid_type_flags);
}

void *n64_import_tag(
	long group_tag,
	long tag_index)
{
	return tag_get(group_tag, tag_index);
}

char *n64_import_tag_name(
	long tag_index)
{
	return tag_get_name(tag_index);
}
