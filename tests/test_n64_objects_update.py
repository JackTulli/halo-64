"""objects_update's two bits for each object (source/objects/objects.c, n64_objects_still and n64_objects_marked): the same objects are
updated and deleted, in the same order, as without them. The game's own loops, cut from its file, are compiled for this machine
twice, as they are and without the lines that ask the bits, and play the same random objects: new ones, some made or deleted or
attached while another one is updated, scenery with and without an animation or a shield, items that come to rest."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'source'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

PRELUDE = r'''
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define HALO_N64
typedef unsigned char boolean, byte;
typedef float real;
enum { FALSE, TRUE, NONE = -1, CLUSTERS = 40, MAXIMUM_OBJECTS_PER_MAP = 128 };
enum { _object_type_biped, _object_type_vehicle, _object_type_weapon, _object_type_equipment, _object_type_scenery, NUMBER_OF_OBJECT_TYPES };
enum { _object_mask_unit = 3, _object_mask_item = 12 };
enum { _object_header_active_bit, _object_header_automatically_deactivate_bit, _object_header_child_bit, _object_header_connected_to_map_bit,
	_object_header_being_created_bit, _object_header_being_deleted_bit, _object_header_do_not_update_bit };
enum { _object_at_rest_bit, _object_deleted_when_deactivated_bit, _item_attached_to_unit_bit = 0 };
#define FLAG(bit) (1U << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define SET_FLAG(flags, bit, value) ((value) ? ((flags) |= FLAG(bit)) : ((flags) &= ~FLAG(bit)))
#define BIT_VECTOR_SIZE_IN_LONGS(bits) (((bits) + 31) >> 5)
#define BIT_VECTOR_SIZE_IN_BYTES(bits) (4 * BIT_VECTOR_SIZE_IN_LONGS(bits))
#define BIT_VECTOR_TEST_FLAG(vector, bit) (((vector)[(bit) >> 5] & FLAG((bit) & 31)) != 0)
#define DATUM_INDEX_NEW(index, identifier) ((int)((unsigned)(identifier) << 16 | (index)))
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(index) ((index) & 0xFFFF)
#define csmemcmp memcmp
#define csmemset memset
#define n64_object_rests(header, index) 0
#define match_assert(file, line, what)
struct profile_section { char const *name; int a, b; };
#define profile_enter(section) ((void)(section))
#define profile_exit(section)
struct object_datum { struct { unsigned flags; int parent_object_index, first_child_object_index, next_object_index; real maximum_shield_vitality, shield_vitality;
	int shield_damage_decay_timer; struct { int animation_graph_index; } animation; } object; struct { unsigned flags; } item; struct { int player_index; } unit; };
#define item_datum object_datum
struct object_header_datum { short identifier; byte flags, type; short cluster_index; struct object_datum *datum; };
struct data_array { short count; void *data; };
struct n64_near_list { int none; };
struct structure_bsp { struct { int count; } clusters; };
static struct structure_bsp level = {{CLUSTERS}};
static struct structure_bsp *global_structure_bsp_get(void) { return &level; }
/* two games: one with the bits, one without */
struct globals { unsigned last_active_cluster_bits[2], active_cluster_bits[2]; int active_garbage_object_count; };
static struct game
{
	struct object_header_datum headers[MAXIMUM_OBJECTS_PER_MAP]; struct object_datum objects[MAXIMUM_OBJECTS_PER_MAP]; struct data_array data; struct globals globals;
	unsigned still[4], marked[4], seen[2]; int time, next, count; unsigned notes[40000], seed; long asked;
} games[2], *game;
#define object_header_data (&game->data)
#define object_globals (&game->globals)
#define n64_objects_still game->still
#define n64_objects_marked game->marked
static uint64_t rnd_state = 88172645463325252ull;
static unsigned rnd(void) { rnd_state ^= rnd_state << 13; rnd_state ^= rnd_state >> 7; rnd_state ^= rnd_state << 17; return rnd_state >> 32; }
/* (chance inside a game: its own, so that both have the same) */
static unsigned chance(void) { game->seed = game->seed * 1664525u + 1013904223u; return game->seed >> 8; }
static void note(int what, int index) { if (game->count < 40000) game->notes[game->count++] = what << 28 ^ index; }
static int game_time_get(void) { return game->time; }
static boolean game_players_are_double_speed(void) { return FALSE; }
int n64_game_report_stands(void) { return 0; }
int n64_objects_settling; unsigned long n64_object_type_time[16], n64_object_type_count[16];
unsigned long n64_ticks(void) { return 0; }
static int n64_objects_timed(void) { return 0; }
static unsigned *players_get_combined_pvs(void) { return game->seen; }
static void structure_decals_update(unsigned *last, unsigned *now, short count) {}
static void n64_collision_item_list_hold(struct n64_near_list *list) {}
static short n64_object_list_kind(short type, short last) { note(1, type); return type; }
static boolean n64_shield_scenery = TRUE;
static struct object_header_datum *object_header_get(int index) { return &game->headers[index & 0xFFFF]; }
static struct object_datum *object_get(int index) { return object_header_get(index)->datum; }
#define unit_get object_get
static byte object_get_type(int index) { return object_header_get(index)->type; }
static boolean n64_object_stands(struct object_header_datum const *header, short i) { note(2, i); return header->type == _object_type_scenery && i % 3 == 0; }
static void object_type_update(int index) { note(3, index); }
static void n64_object_mark_header(int object_index);
static void object_activate(int i) { SET_FLAG(game->headers[i].flags, _object_header_active_bit, TRUE); note(4, i); }
static void object_deactivate(int i) { SET_FLAG(game->headers[i].flags, _object_header_active_bit, FALSE); note(5, i); }
static void object_delete_initial_recursive(int index, boolean siblings)
{
	SET_FLAG(object_header_get(index)->flags, _object_header_being_deleted_bit, TRUE);
	n64_object_mark_header(index);
}
static void object_delete_recursive(int index, boolean siblings)
{
	struct object_header_datum *header = object_header_get(index); int k;
	note(6, index);
	for (k = 0; k < object_header_data->count; k++) /* (its children go with it) */
		if (game->headers[k].identifier && game->headers[k].datum->object.parent_object_index == index) game->headers[k].identifier = 0, game->headers[k].flags = 0;
	header->identifier = 0; header->flags = 0;
	while (object_header_data->count && !game->headers[object_header_data->count - 1].identifier) object_header_data->count--;
}
static void object_new(void)
{
	struct object_header_datum *header; struct object_datum *object; int i, type = chance() % NUMBER_OF_OBJECT_TYPES;
	for (i = 0; i < MAXIMUM_OBJECTS_PER_MAP && game->headers[i].identifier; i++);
	if (i == MAXIMUM_OBJECTS_PER_MAP) return;
	if (i >= object_header_data->count) object_header_data->count = i + 1;
	header = &game->headers[i]; object = header->datum = &game->objects[i];
	header->identifier = ++game->next & 0x7FFF; if (!header->identifier) header->identifier = ++game->next & 0x7FFF;
	header->flags = 0; header->type = type; header->cluster_index = chance() % CLUSTERS;
	memset(object, 0, sizeof(*object));
	SET_FLAG(header->flags, _object_header_being_created_bit, TRUE);
	n64_object_mark_header(DATUM_INDEX_NEW(i, header->identifier));
	SET_FLAG(header->flags, _object_header_automatically_deactivate_bit, chance() % 3); SET_FLAG(header->flags, _object_header_connected_to_map_bit, chance() % 5);
	SET_FLAG(header->flags, _object_header_active_bit, chance() % 6);
	object->object.flags = chance() & 1; SET_FLAG(object->object.flags, _object_deleted_when_deactivated_bit, chance() % 8 == 0);
	object->object.parent_object_index = object->object.first_child_object_index = object->object.next_object_index = NONE;
	object->object.maximum_shield_vitality = chance() % 4 ? 0.f : 1.f; object->object.shield_vitality = object->object.maximum_shield_vitality; object->object.shield_damage_decay_timer = NONE;
	object->object.animation.animation_graph_index = chance() % 4 ? NONE : 7; object->unit.player_index = NONE; object->item.flags = chance() % 4 == 0;
}
static void attach(int index)
{
	/* (to another object that has no parent, and off again) */
	struct object_header_datum *header = object_header_get(index); int k = chance() % object_header_data->count;
	if (header->datum->object.parent_object_index != NONE) { header->datum->object.parent_object_index = NONE; SET_FLAG(header->flags, _object_header_active_bit, TRUE); SET_FLAG(header->flags, _object_header_child_bit, FALSE); return; }
	if (!game->headers[k].identifier || k == (index & 0xFFFF) || game->headers[k].datum->object.parent_object_index != NONE) return;
	for (int j = 0; j < object_header_data->count; j++) if (game->headers[j].identifier && game->headers[j].datum->object.parent_object_index == index) return;
	header->datum->object.parent_object_index = DATUM_INDEX_NEW(k, game->headers[k].identifier);
	SET_FLAG(header->flags, _object_header_active_bit, FALSE); SET_FLAG(header->flags, _object_header_child_bit, TRUE);
	SET_FLAG(header->flags, _object_header_do_not_update_bit, TRUE);
	n64_object_mark_header(index);
}
/* something happens to one object */
static void event(int i)
{
	struct object_header_datum *header = &game->headers[i]; int index = DATUM_INDEX_NEW(i, header->identifier);
	if (!header->identifier) return;
	switch (chance() % 8)
	{
	case 0: object_delete_initial_recursive(index, FALSE); break;
	case 1: case 2: attach(index); break;
	case 3: header->datum->object.flags ^= FLAG(_object_at_rest_bit); break;
	case 4: header->datum->object.shield_damage_decay_timer = header->datum->object.shield_damage_decay_timer == NONE ? 3 : NONE; break;
	case 5: header->datum->item.flags ^= 1; break;
	case 6: SET_FLAG(header->flags, _object_header_active_bit, header->datum->object.parent_object_index == NONE && chance() % 4); break;
	case 7: if (header->type == _object_type_scenery) { header->datum->object.animation.animation_graph_index = 7; n64_object_mark_header(index); } break; /* (a script animates it) */
	}
}
static void object_update(int index)
{
	note(7, index << 4 | object_header_get(index)->flags >> 4);
	if (chance() % 40 == 0) object_new();
	if (chance() % 12 == 0) event(chance() % object_header_data->count);
}
static void objects_garbage_collection(void) { note(8, object_header_data->count); }
'''

MAIN = r'''
int main(void)
{
	long tick, updates = 0, still = 0; int round, k, i;
	for (round = 0; round < 120; round++)
	{
		unsigned seed = rnd(), count = 1 + rnd() % 110;
		for (k = 0; k < 2; k++)
		{
			game = &games[k]; memset(game, 0, sizeof(*game)); game->data.data = game->headers; game->seed = seed; game->time = seed & 7;
			memset(game->marked, 0xFF, sizeof(game->marked));
			for (i = 0; i < (int)count; i++) object_new();
		}
		for (tick = 0; tick < 300; tick++)
		{
			for (k = 0; k < 2; k++)
			{
				game = &games[k]; game->count = 0; game->time++;
				if (chance() % 9 == 0) { game->seen[0] = chance() | chance() << 9; game->seen[1] = chance(); }
				if (chance() % 3 == 0) object_new();
				if (object_header_data->count && chance() % 2) event(chance() % object_header_data->count);
				if (k) objects_update_plain(); else objects_update();
			}
			for (i = 0; i < 4; i++) for (k = 0; k < 32; k++) still += games[0].still[i] >> k & 1;
			if (games[0].count != games[1].count || memcmp(games[0].notes, games[1].notes, games[0].count * 4))
				return printf("round %d, tick %ld: not the same updates (%d, %d)\n", round, tick, games[0].count, games[1].count), 1;
			for (i = 0; i < MAXIMUM_OBJECTS_PER_MAP; i++)
				if (games[0].headers[i].identifier != games[1].headers[i].identifier || games[0].headers[i].flags != games[1].headers[i].flags)
					return printf("round %d, tick %ld: object %d is not the same\n", round, tick, i), 1;
			updates += games[0].count;
		}
	}
	return printf("%ld notes, %ld times still\n", updates, still), still < 10000;
}
'''


def text_of(path):
    return (SOURCE / path).read_text(encoding='latin-1').replace('\r\n', '\n')


def function(text, start):
    first = text.index(start)
    return text[first:text.index('\n}\n', first) + 3]


@unittest.skipUnless(CC, 'no C compiler on this machine')
class ObjectsUpdateTests(unittest.TestCase):
    def run_c(self, change=lambda text: text):
        code = text_of('objects/objects.c')
        update = function(code, 'void objects_update(\n\tvoid)\n{')
        # without the bits: the lines that ask them, cut out
        plain, cuts = re.subn(r'#ifdef HALO_N64\n(?:(?!#endif).)*?n64_objects_(?:still|marked)(?:(?!#endif).)*#endif\n', '', update, flags=re.S)
        self.assertEqual(cuts, 2)
        self.assertNotRegex(plain, 'n64_objects_(?:still|marked)')
        asks = ''.join(function(code, 'static boolean ' + name) for name in ('n64_object_holstered(\n\tstruct object_header_datum *header)\n{', 'n64_object_idle(\n\tstruct object_header_datum *header,\n\tshort absolute_index)\n{'))
        text = 'static ' + function(code, 'void n64_object_mark_header(\n') + asks + update + plain.replace('void objects_update(', 'void objects_update_plain(')
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'update'
            made = subprocess.run([CC, '-std=gnu11', '-O1', '-w', '-x', 'c', '-', '-o', str(program)],
                                  input=PRELUDE + re.sub(r'\blong\b', 'int', change(text)).replace('unsigned int n64_ticks', 'unsigned long n64_ticks').replace('extern unsigned int n64_object_type', 'extern unsigned long n64_object_type') + MAIN,
                                  text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:3000])
            return subprocess.run([str(program)], text=True, capture_output=True)

    def test_the_same_updates(self):
        ran = self.run_c()
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)

    def test_faults_are_found(self):
        """a new object that is taken for the one before it in its slot, one that is not marked, a shield or an animation that is overlooked"""
        for rule, fault in (('\tn64_objects_still[absolute_index >> 5] &= ~(1UL << (absolute_index & 31));\n', ''),
                            ('\tn64_objects_marked[absolute_index >> 5] |= 1UL << (absolute_index & 31);\n', ''),
                            ('if (object->object.maximum_shield_vitality <= 0.f)\n', 'if (TRUE)\n'),
                            ('n64_objects_marked[i >> 5] &= ~(1UL << (i & 31));', 'n64_objects_marked[i >> 5] = 0;'),
                            ('((now + i) & 3) && (n64_objects_still', '((now + i) & 7) && (n64_objects_still')):
            def change(text):
                self.assertEqual(text.count(rule), 1, rule)
                return text.replace(rule, fault)
            with self.subTest(rule=rule):
                self.assertIn('not the same', self.run_c(change).stdout)

    def test_who_sets_a_flag_marks_the_object(self):
        """every place that sets one of the three flags calls n64_object_mark_header next"""
        sets, after = [], re.compile(r'\s*(?:\}\s*)?#ifdef HALO_N64\n\s*n64_object_mark_header\(\w+\);\n#endif\n')
        for folder in (SOURCE, SOURCE.parent / 'port/n64'):
            for path in sorted(folder.rglob('*.[ch]')):
                text = path.read_text(encoding='latin-1').replace('\r\n', '\n')
                for found in re.finditer(r'SET_FLAG\([^;]*?(_object_header_(?:being_created|being_deleted|do_not_update)_bit),\s*TRUE\);', text):
                    sets.append(found[1])
                    self.assertTrue(after.match(text, found.end()), f'{path.name}: {found[0]}')
        self.assertEqual(sorted(sets), ['_object_header_being_created_bit', '_object_header_being_deleted_bit', '_object_header_do_not_update_bit'])

    def test_who_animates_scenery_wakes_it(self):
        """scenery that is given an animation after it was made (object_new and scenery_new come before any update) is not still"""
        text = text_of('objects/scenery.c')
        gives = [found for found in re.finditer(r'->object\.object\.animation\.animation_graph_index = \w+;\n', text)]
        self.assertEqual(len(gives), 2)
        new = function(text, 'boolean scenery_new(\n\tlong object_index)\n{')
        self.assertIn(gives[0][0], new)
        self.assertTrue(text[gives[1].end():].startswith('#ifdef HALO_N64\n\t\t\tn64_object_mark_header(object_index);\n#endif\n'))


if __name__ == '__main__':
    unittest.main()
