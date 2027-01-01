"""n64_object_stands (source/objects/objects.c): objects_update passes over an object whose update would change nothing. Scenery,
equipment at rest and the sounds of a map are such, also when they ask for their lights, as every item does: the N64 connects
none. Each thing that makes an update do something keeps the object from standing."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'source'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

PRELUDE = r'''
#include <stdio.h>
#include <string.h>
#define HALO_N64
typedef unsigned char boolean, byte;
typedef float real;
typedef struct { real x, y, z; } real_point3d;
typedef struct { real i, j, k; } real_vector3d;
enum { FALSE, TRUE, NONE = -1 };
enum { _object_type_biped, _object_type_vehicle, _object_type_weapon, _object_type_equipment, _object_type_garbage, _object_type_projectile,
	_object_type_scenery, _object_type_machine, _object_type_control, _object_type_light_fixture, _object_type_placeholder, _object_type_sound_scenery };
enum { _object_garbage_bit = 3, _object_dynamic_lighting_recompute_bit, _object_do_not_recompute_node_matrices_bit };
enum { _object_shield_charging_bit, _object_die_act_of_god_bit, _object_die_act_of_god_silent_bit, _object_die_act_of_god_no_statistics_bit };
enum { _object_runtime_scaled_change_colors_bit = 2 };
#define FLAG(bit) (1U << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define DATUM_INDEX_NEW(index, identifier) ((int)((unsigned)(identifier) << 16 | (index)))
struct object_datum { long definition_index; struct { unsigned flags; real_point3d position; real_vector3d forward, up; real scale, maximum_shield_vitality; int shield_damage_decay_timer, body_damage_decay_timer;
	unsigned damage_flags; int first_child_object_index, parent_object_index; struct { int interpolation_frame_count, animation_graph_index; } animation; } object; };
struct scenery_datum { struct object_datum object; unsigned flags; };
struct item_datum { struct object_datum object; unsigned moves; };
struct object_header_datum { short identifier; byte flags, type; struct object_datum *datum; };
struct object_definition { struct { struct { int count; } functions; short function_modes[4]; unsigned runtime_flags; struct { int index; } animation_graph; } object; } kind;
struct n64_last_pose { int object_index; real_point3d position; real_vector3d forward, up; real scale; } n64_last_poses[256];
#define object_definition_get(index) (&kind)
static boolean n64_item_stands(struct item_datum const *item) { return !item->moves; }
static boolean n64_same_words(void const *a, void const *b, int count) { return !memcmp(a, b, count * 4); }
'''

MAIN = r'''
static struct { struct object_datum object; unsigned more; } it;
static struct object_header_datum header;
static void still(int type)
{
	struct n64_last_pose *last = &n64_last_poses[300 & 255];
	memset(&it, 0, sizeof(it)); memset(&kind, 0, sizeof(kind));
	header = (struct object_header_datum){7, 0, type, &it.object};
	it.object.object.position = last->position = (real_point3d){1, 2, 3}; it.object.object.forward = last->forward = (real_vector3d){1, 0, 0};
	it.object.object.up = last->up = (real_vector3d){0, 0, 1}; it.object.object.scale = last->scale = 1; last->object_index = DATUM_INDEX_NEW(300, 7);
	it.object.object.shield_damage_decay_timer = it.object.object.body_damage_decay_timer = it.object.object.first_child_object_index = it.object.object.parent_object_index = NONE;
	it.object.object.animation.animation_graph_index = kind.object.animation_graph.index = NONE;
}
#define KEEPS(what) do { still(type); what; if (n64_object_stands(&header, 300)) return printf("type %d stands with %s\n", type, #what), 1; } while (0)
int main(void)
{
	static int const types[3] = {_object_type_scenery, _object_type_equipment, _object_type_sound_scenery}; int k, type;
	for (type = 0; type < 12; type++)
	{
		still(type);
		if (n64_object_stands(&header, 300) != (type == types[0] || type == types[1] || type == types[2])) return printf("type %d\n", type), 1;
	}
	for (k = 0; k < 3; k++)
	{
		type = types[k];
		/* (an item asks for its lights for ever) */
		still(type); it.object.object.flags = FLAG(_object_dynamic_lighting_recompute_bit);
		if (!n64_object_stands(&header, 300)) return printf("type %d does not stand with its lights\n", type), 1;
		KEEPS(it.object.object.flags = FLAG(_object_garbage_bit)); KEEPS(it.object.object.flags = FLAG(_object_do_not_recompute_node_matrices_bit));
		KEEPS(it.object.object.maximum_shield_vitality = 1); KEEPS(it.object.object.damage_flags = FLAG(_object_shield_charging_bit)); KEEPS(it.object.object.damage_flags = FLAG(_object_die_act_of_god_bit));
		KEEPS(it.object.object.damage_flags = FLAG(_object_die_act_of_god_silent_bit)); KEEPS(it.object.object.damage_flags = FLAG(_object_die_act_of_god_no_statistics_bit));
		KEEPS(it.object.object.body_damage_decay_timer = 4); KEEPS(it.object.object.shield_damage_decay_timer = -60); KEEPS(it.object.object.first_child_object_index = 5); KEEPS(it.object.object.parent_object_index = 5);
		KEEPS(it.object.object.animation.interpolation_frame_count = 3); KEEPS(it.object.object.animation.animation_graph_index = 9); KEEPS(kind.object.animation_graph.index = 9);
		KEEPS(kind.object.functions.count = 1); KEEPS(kind.object.function_modes[3] = 1); KEEPS(kind.object.runtime_flags = FLAG(_object_runtime_scaled_change_colors_bit));
		KEEPS(it.object.object.position.z = 3.5f); KEEPS(it.object.object.forward.j = 0.1f); KEEPS(it.object.object.up.i = 0.1f); KEEPS(it.object.object.scale = 2); KEEPS(header.identifier = 8);
		if (k < 2) KEEPS(it.more = 1); /* (a script animates it; the item moves) */
	}
	return 0;
}
'''


def text_of(path):
    return (SOURCE / path).read_text(encoding='latin-1').replace('\r\n', '\n')


def function(text, start):
    first = text.index(start)
    return text[first:text.index('\n}\n', first) + 3]


class ObjectStandsTests(unittest.TestCase):
    @unittest.skipUnless(CC, 'no C compiler on this machine')
    def test_what_stands(self):
        code = function(text_of('objects/objects.c'), 'static boolean n64_object_stands(\n\tstruct object_header_datum const *header,\n\tshort absolute_index)\n{')
        for rule, fault in ((None, None), ('FLAG(_object_garbage_bit) | ', ''), ('!definition->object.functions.count &&', ''), ('last->scale == object->object.scale &&', ''),
                            ('header->type != _object_type_sound_scenery &&', '')):
            if rule:
                self.assertEqual(code.count(rule), 1, rule)
            with self.subTest(rule=rule), tempfile.TemporaryDirectory() as folder:
                program = Path(folder) / 'stands'
                made = subprocess.run([CC, '-std=gnu11', '-w', '-x', 'c', '-', '-o', str(program)], input=PRELUDE + (code.replace(rule, fault) if rule else code) + MAIN, text=True, capture_output=True)
                self.assertEqual(made.returncode, 0, made.stderr[:3000])
                ran = subprocess.run([str(program)], text=True, capture_output=True)
                self.assertEqual(ran.returncode, 1 if rule else 0, ran.stdout + ran.stderr)

    def test_the_rest_of_the_update(self):
        """why the lights do not count: the N64 connects none; and why a sound of the map stands: its type has no update"""
        lights = function(text_of('objects/objects.c'), 'static void object_connect_lights(\n\tlong object_index,\n\tboolean disconnect,\n\tboolean reconnect)\n{')
        self.assertRegex(lights, r'\)\n\{\n#ifdef HALO_N64\n\s*/\*[^*]*\*/\n\treturn;\n#endif\n')
        prefix = (SOURCE.parent / 'port/n64/include/halo_n64_prefix.h').read_text()
        self.assertRegex(prefix, r'\n#define HALO_N64 1\n')  # (every source file of every cartridge)
        readers = []
        for folder in (SOURCE, SOURCE.parent / 'port/n64'):
            for path in sorted(folder.rglob('*.[ch]')):
                text = path.read_text(encoding='latin-1').replace('\r\n', '\n')
                for found in re.finditer(r'TEST_FLAG\([^;{]*?_object_dynamic_lighting_recompute_bit\).*?\{(.*?)\}', text, re.S):
                    readers.append((path.name, found[1].strip()))
        self.assertEqual(readers, [('objects.c', 'object_connect_lights(object_index, TRUE, TRUE);')] * 2)
        types = text_of('objects/object_types.c')
        for name in ('sound_scenery', 'equipment'):
            fields = re.sub(r'\s', '', types[types.index(f'struct object_type_definition {name}_data_definition =\n'):].split('{', 1)[1].split('{', 1)[0]).split(',')
            self.assertEqual(fields[0], f'"{name}"')
            # the name, the group and the four numbers, four for the map, then adjust, new, place, delete, update, the values to export
            self.assertEqual(fields[14:16], ['NULL', 'NULL'], name)


if __name__ == '__main__':
    unittest.main()
