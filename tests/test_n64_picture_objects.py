"""A picture's list of objects (n64_render_game.c gather_frame_objects) keeps what it knows of an object from the picture before. The
game's own functions, cut from their file, are compiled for this machine with a small world of objects that come and go, move, take
each other up, hide and get other places in memory. After each picture the list must be the one that is made with nothing kept."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GAME = ROOT / "port/n64/game/n64_render_game.c"
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

PROGRAM = r"""
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int boolean; typedef float real; typedef unsigned char byte; typedef unsigned short word;
enum { FALSE, TRUE, NONE = -1 };
enum { _object_type_biped, _object_type_vehicle, _object_type_weapon, _object_type_equipment, _object_type_garbage, _object_type_projectile,
	_object_type_scenery, _object_type_machine, _object_type_control, _object_type_light_fixture, _object_type_placeholder, _object_type_sound_scenery, TYPES };
#define FLAG(bit) (1UL << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define _object_mask_unit (FLAG(_object_type_biped) | FLAG(_object_type_vehicle))
#define _object_mask_weapon FLAG(_object_type_weapon)
#define _object_mask_projectile FLAG(_object_type_projectile)
#define _object_mask_scenery FLAG(_object_type_scenery)
#define _object_mask_device (FLAG(_object_type_machine) | FLAG(_object_type_control) | FLAG(_object_type_light_fixture))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define PIN(a, low, high) ((a) < (low) ? (low) : (a) > (high) ? (high) : (a))
#define csmemset memset
#define DATUM_INDEX_NEW(absolute, identifier) ((int)((unsigned)(unsigned short)(identifier) << 16 | (unsigned short)(absolute)))
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(index) ((index) & 0xFFFF)
#define MAXIMUM_REGIONS_PER_OBJECT 8
#define TAG_BLOCK_GET_ELEMENT(block, index, type) ((type *)(block)->address + (index))
enum { _object_header_active_bit, _object_header_visible_bit };
enum { _object_change_color_a, NUMBER_OF_OBJECT_CHANGE_COLORS = 4 };
typedef struct { real x, y, z; } real_point3d;
typedef struct { real red, green, blue; } real_rgb_color;
struct tag_block { int count; void *address; };
struct tag_reference { long index; };
struct model_node { char name[32]; short parent_node_index; };
struct model { struct tag_block nodes; real detail_cutoff_pixels[5]; };
struct object_definition { struct { struct tag_reference model, collision_model; real render_bounding_radius; } object; };
struct object_datum
{
	long definition_index;
	struct
	{
		real_point3d bounding_sphere_center; real bounding_sphere_radius; short type; struct { short cluster_index; } location;
		long parent_object_index, first_child_object_index, first_widget_index;
		byte region_permutations[MAXIMUM_REGIONS_PER_OBJECT]; real_rgb_color base_change_colors[NUMBER_OF_OBJECT_CHANGE_COLORS];
		struct { short size, offset; } node_matrices;
	} object;
};
struct unit_datum { long definition_index; __typeof__(((struct object_datum *)0)->object) object; struct { real active_camouflage; } unit; };
struct object_header_datum { short identifier; byte flags, type; short cluster_index, data_size; struct object_datum *datum; };
#define OBJECTS 512
static struct object_header_datum headers[OBJECTS];
static struct { short count; void *data; } header_data = {0, headers}, *object_header_data = &header_data;
static struct { int actual_count; } players, *player_data = &players;
static struct { long frame_index; } render;
#define DEFINITIONS 24
static struct object_definition definitions[DEFINITIONS];
static struct model models[DEFINITIONS];
static struct model_node nodes[DEFINITIONS][6];
#define object_definition_get(index) (&definitions[index])
#define model_definition_get(index) (&models[index])
static struct object_datum *object_get(long index) { return headers[DATUM_INDEX_TO_ABSOLUTE_INDEX(index)].datum; }
static struct object_datum *object_try_and_get(long index) { return object_get(index); }
static long object_get_ultimate_parent(long index) { while (object_get(index)->object.parent_object_index != NONE) index = object_get(index)->object.parent_object_index; return index; }
enum { N64_TIER_FIRST_PERSON, N64_TIER_ACTOR, N64_TIER_ITEM, N64_TIER_OBSTACLE, N64_TIER_DECORATION, N64_SHIELD_FLARE_OFF = 0 };
N64_OBJECT
static int big_head, shield_flare_on, n64_screen_cheat, trees, tree_sum;
static int n64_big_head_enabled(void) { return big_head; }
static int n64_render_shield_flare(void) { return shield_flare_on; }
static void n64_render_many_players(void) { }
static void n64_log(const char *text) { }
static int n64_screen_cheat_hidden_object(struct object_datum *object) { while (!TEST_FLAG(_object_mask_unit, object->object.type) && object->object.parent_object_index != NONE) object = object_get(object->object.parent_object_index); return object->object.type == _object_type_biped; }
static int n64_render_long_models = 1;
#define MAXIMUM_OBJECTS_PER_MAP 512
static unsigned long n64_objects_listed[MAXIMUM_OBJECTS_PER_MAP / 32];
static unsigned long n64_memory_pool_moves;
#define NUMBEROF(array) (sizeof(array) / sizeof((array)[0]))
/* (untold: a game that forgets to take the marks away) */
static int untold;
#define n64_object_unlist(index) (n64_objects_listed[((index) & 511) >> 5] &= untold ? ~0UL : ~(1UL << ((index) & 31)))
static int n64_render_model_long(int tag) { return tag % 7 == 3; }
static void n64_render_object_tree(const struct n64_object *object, unsigned long tree) { trees++; tree_sum += (int)object->key * 3 + (int)tree; }
static unsigned char shield_flare_of(struct object_datum const *object, struct object_definition const *definition) { return (int)fabsf(object->object.bounding_sphere_center.x) % 3; }
static boolean weapon_can_glow(struct object_datum const *object) { return object->definition_index == 14; }
static signed char object_glow(struct object_datum const *object) { return object->object.type == _object_type_projectile || weapon_can_glow(object) ? (object->object.base_change_colors[1].red > 0.f) - 1 : NONE; }
static void n64_vehicle_smooth_object(long object_index, long parent, signed char *motion, signed char *group) { *motion = object_index % 3; *group = parent % 5; }
static unsigned char camouflage_opacity(float camouflage) { return (unsigned char)(255.f - 200.f * camouflage); }
static int hides(long object_index, long definition_index) { return definition_index % 4 == 1; }
static struct { int (*hides_model)(long, long); } projectiles = {hides}, *n64_projectiles_entry = &projectiles;
#define MAXIMUM_FRAME_OBJECTS 64
FRAME_OBJECT
FUNCTIONS
static unsigned int seed;
static int any(int many) { seed = seed * 1103515245u + 12345u; return (int)(seed >> 8) % many; }
/* (as the game: a new sphere, a new place, a birth, an end, another visibility and an object that is hung on another one take the marks away) */
static void place(struct object_datum *object, int slot)
{
	n64_object_unlist(slot);
	object->object.bounding_sphere_center = (real_point3d){any(900) - 450.f, any(900) - 450.f, any(90) * .5f};
	object->object.bounding_sphere_radius = any(40) * .25f;
	object->object.location.cluster_index = any(12) - 1;
}
/* (a quiet world: scenery alone, all of it shown, and little happens) */
static int quiet;
static void birth(int slot)
{
	static short next = 1; struct object_header_datum *header = &headers[slot]; struct object_datum *object = calloc(1, sizeof(struct unit_datum) + 64);
	int definition = quiet ? 6 + any(2) * 12 : any(DEFINITIONS);

	header->identifier = next; next = next == 32767 ? 1 : next + 1;
	header->flags = quiet || any(9) ? FLAG(_object_header_visible_bit) : 0; header->datum = object; header->type = object->object.type = definition % TYPES;
	object->definition_index = definition; object->object.parent_object_index = object->object.first_child_object_index = NONE; object->object.first_widget_index = quiet || any(9) ? NONE : 7;
	object->object.node_matrices.offset = sizeof(struct unit_datum); place(object, slot);
	if (slot >= header_data.count) header_data.count = slot + 1;
}
static int children(long index) { int n = 0; for (int i = 0; i < header_data.count; i++) n += headers[i].identifier && headers[i].datum->object.parent_object_index == index; return n; }
static long index_of(int slot) { return DATUM_INDEX_NEW(slot, headers[slot].identifier); }
static void part(int slot)
{
	struct object_datum *object = headers[slot].datum; long parent = object->object.parent_object_index;

	object->object.parent_object_index = NONE;
	if (parent != NONE && !children(parent)) object_get(parent)->object.first_child_object_index = NONE;
}
static void death(int slot)
{
	for (int i = 0; i < header_data.count; i++) if (headers[i].identifier && headers[i].datum->object.parent_object_index == index_of(slot)) part(i);
	part(slot); headers[slot].identifier = 0; n64_object_unlist(slot);
	/* (where nothing is told its entry can still be asked for its type) */
	if (!untold) free(headers[slot].datum), headers[slot].datum = NULL;
	while (header_data.count && !headers[header_data.count - 1].identifier) header_data.count--;
}
static void forget_all(void) { n64_render_forget_objects(); memset(frame_objects, 0xEE, sizeof(frame_objects)); memset(n64_objects_listed, 0, sizeof(n64_objects_listed)); }
/* (a saved game: other objects in the same slots, some with the same identifier and at the same address, and no word of it) */
static void load(int most)
{
	for (int i = 0; i < most; i++) if (headers[i].identifier && any(2))
	{
		short identifier = headers[i].identifier; struct object_datum *at = headers[i].datum; static unsigned long listed[sizeof(n64_objects_listed) / sizeof(*n64_objects_listed)];

		memcpy(listed, n64_objects_listed, sizeof(listed)); death(i); birth(i); memcpy(n64_objects_listed, listed, sizeof(listed));
		if (any(2)) headers[i].identifier = identifier;
	}
	n64_render_forget_objects();
}
static int same(const struct frame_object *a, const struct frame_object *b)
{
#define S(f) if (memcmp(&a->f, &b->f, sizeof(a->f))) return 0;
#define E(f) if (a->f != b->f) return 0;
	S(object_index) S(ultimate_parent) S(cluster) S(hidden) S(widgets) S(glow) S(n64.model_tag_index) S(n64.flare)
	if (b->hidden && !b->n64.flare) return 1;
	S(motion) if (b->motion) S(motion_group)
	S(n64.center) S(n64.radius) S(n64.node_count) S(n64.node_matrices) S(n64.region_permutations) S(n64.region_count) S(n64.head_node) S(n64.least_pixels)
	S(n64.head_mask) S(n64.tint) S(n64.key) S(n64.obstacle_definition) S(n64.tier) E(n64.lowest) E(n64.biped) E(n64.still)
	return 1;
}
/* nothing is told: how many pictures does an answer that is wrong last? */
static int untold_worlds(void)
{
	static struct frame_object mine[MAXIMUM_FRAME_OBJECTS]; static unsigned long listed[MAXIMUM_OBJECTS_PER_MAP / 32], had[MAXIMUM_OBJECTS_PER_MAP / 32]; long wrong_pictures = 0, longest = 0, full = 0;

	for (int world = 0; world < 40; world++)
	{
		/* (every second pair of worlds has more than the list holds) */
		int live = 0, since = 0, most = world & 2 ? 130 : 45;

		quiet = world & 1; seed = world * 7919 + 1; untold = 0;
		/* (in all the table's words) */
		for (int i = 0; i < most - 5; i++) { int slot = any(MAXIMUM_OBJECTS_PER_MAP); if (!headers[slot].identifier) birth(slot), live++; }
		untold = 1;
		for (int picture = 0; picture < 800; picture++, since++)
		{
			int count, wrong, turn, filled;

			for (int event = picture % 40 < 3 ? 4 : 0; event > 0; event--)
			{
				int slot = any(MAXIMUM_OBJECTS_PER_MAP); struct object_header_datum *header;

				if (any(4)) for (int k = 0; k < MAXIMUM_OBJECTS_PER_MAP && !headers[slot].identifier; k++) slot = (slot + 1) % MAXIMUM_OBJECTS_PER_MAP;
				header = &headers[slot]; since = 0;
				if (!header->identifier) { if (live < most) birth(slot), live++; continue; }
				switch (any(5))
				{
				case 0: death(slot); live--; break;
				case 1: case 2: header->flags ^= FLAG(_object_header_visible_bit); break;
				case 3: place(header->datum, slot); break;
				case 4: { struct object_datum *moved = malloc(sizeof(struct unit_datum) + 64); memcpy(moved, header->datum, sizeof(struct unit_datum)); free(header->datum); header->datum = moved; } break;
				}
			}
			render.frame_index++; gather_frame_objects(); count = frame_object_count; turn = frame_objects_turn; filled = frame_objects_full; full += filled;
			memcpy(mine, frame_objects, sizeof(mine)); memcpy(listed, n64_objects_listed, sizeof(listed)); memcpy(had, frame_objects_had, sizeof(had));
			forget_all(); gather_frame_objects(); wrong = count != frame_object_count;
			for (int i = 0; i < count && !wrong; i++) wrong = !same(&mine[i], &frame_objects[i]);
			if (wrong) { wrong_pictures++; if (since + 1 > longest) longest = since + 1; }
			memcpy(frame_objects, mine, sizeof(mine)); frame_object_count = count; memcpy(n64_objects_listed, listed, sizeof(listed)); memcpy(frame_objects_had, had, sizeof(had)); frame_objects_full = filled; frame_objects_turn = turn;
		}
		untold = 0;
		for (int i = 0; i < MAXIMUM_OBJECTS_PER_MAP; i++) if (headers[i].identifier) death(i);
		n64_render_forget_objects(); header_data.count = 0;
	}
	printf("longest %ld pictures, %ld pictures wrong, %ld full lists\n", longest, wrong_pictures, full);
	return 0;
}
int main(int argc, char **argv)
{
	static struct frame_object mine[MAXIMUM_FRAME_OBJECTS]; static unsigned long stars[MAXIMUM_FRAME_OBJECTS / 32], listed[MAXIMUM_OBJECTS_PER_MAP / 32], had[MAXIMUM_OBJECTS_PER_MAP / 32]; long entries = 0, full = 0;

	for (int i = 0; i < DEFINITIONS; i++)
	{
		definitions[i].object.model.index = i % 11 == 10 ? NONE : i; definitions[i].object.collision_model.index = i % 3 ? 5 : NONE;
		definitions[i].object.render_bounding_radius = i * 9.f; models[i].nodes.count = 1 + i % 6; models[i].nodes.address = nodes[i]; models[i].detail_cutoff_pixels[0] = i * 20.f;
		for (int k = 0; k < 6; k++) { snprintf(nodes[i][k].name, 32, k == 2 ? "head" : "bone"); nodes[i][k].parent_node_index = k - 1; }
	}
	if (argc > 1) return untold_worlds();
	for (int world = 0; world < 120; world++)
	{
		int most = 20 + any(world % 4 ? 50 : 300);

		quiet = world % 8 == 4; if (quiet) most = 33 + any(MAXIMUM_FRAME_OBJECTS - 32);
		seed = world * 7919 + 1; big_head = any(4) == 0; shield_flare_on = any(3) > 0; n64_screen_cheat = any(4) == 0;
		for (int i = 0; i < most; i++) birth(i);
		for (int picture = 0; picture < 400; picture++)
		{
			int count, sum, seen, filled, turn;

			for (int event = quiet && any(9) ? 0 : any(6); event > 0; event--)
			{
				int slot = any(most); struct object_header_datum *header = &headers[slot];

				if (!header->identifier) { if (any(3)) birth(slot); continue; }
				switch (any(8))
				{
				case 0: if (!any(3)) death(slot); break;
				case 1: header->flags ^= FLAG(_object_header_visible_bit); n64_object_unlist(slot); break;
				case 2: case 3: place(header->datum, slot); break;
				/* (a place of its own in memory again) */
				case 4: { struct object_datum *moved = malloc(sizeof(struct unit_datum) + 64); memcpy(moved, header->datum, sizeof(struct unit_datum)); free(header->datum); header->datum = moved; n64_memory_pool_moves += !untold; } break;
				case 5:
				{
					/* (on another one that hangs on none itself) */
					int to = any(most);

					if (to != slot && headers[to].identifier && headers[to].datum->object.parent_object_index == NONE && !children(index_of(slot)) && header->datum->object.parent_object_index == NONE)
						header->datum->object.parent_object_index = index_of(to), headers[to].datum->object.first_child_object_index = index_of(slot), n64_object_unlist(slot), n64_object_unlist(to);
				} break;
				case 6: part(slot); break;
				/* (a charge; a body's color and camouflage) */
				case 7: header->datum->object.base_change_colors[1].red = any(3); if (TEST_FLAG(_object_mask_unit, header->type)) { ((struct unit_datum *)header->datum)->unit.active_camouflage = any(5) * .25f; header->datum->object.base_change_colors[0].red = any(5) * .25f; } break;
				}
			}
			if (!any(80)) load(most);
			if (!any(150)) big_head = !big_head;
			if (!any(90)) shield_flare_on = !shield_flare_on;
			render.frame_index++; trees = tree_sum = 0;
			gather_frame_objects(); count = frame_object_count; sum = tree_sum; seen = trees;
			memcpy(mine, frame_objects, sizeof(mine)); memcpy(stars, frame_object_stars, sizeof(stars)); memcpy(listed, n64_objects_listed, sizeof(listed)); memcpy(had, frame_objects_had, sizeof(had)); filled = frame_objects_full; turn = frame_objects_turn;
			forget_all(); trees = tree_sum = 0; gather_frame_objects(); full += count == MAXIMUM_FRAME_OBJECTS; entries += count;
			if (count != frame_object_count || sum != tree_sum || seen != trees || memcmp(stars, frame_object_stars, sizeof(stars))) { printf("LIST world %d picture %d: %d and %d\n", world, picture, count, frame_object_count); return 0; }
			for (int i = 0; i < count; i++) if (!same(&mine[i], &frame_objects[i])) { printf("ENTRY world %d picture %d entry %d of %d, type %d\n", world, picture, i, count, headers[mine[i].object_index & 0xFFFF].type); return 0; }
			memcpy(frame_objects, mine, sizeof(mine)); frame_object_count = count; memcpy(n64_objects_listed, listed, sizeof(listed)); memcpy(frame_objects_had, had, sizeof(had)); frame_objects_full = filled; frame_objects_turn = turn;
		}
		for (int i = 0; i < most; i++) if (headers[i].identifier) death(i);
		n64_render_forget_objects(); header_data.count = 0;
	}
	printf("same %ld entries, %ld full lists, %ld kept, %ld not touched\n", entries, full, kept_entries, untouched_entries);
	return 0;
}
"""


def function(text, name):
    return re.search(rf"^[a-z][^;{{}}#/]*\b{name}\([^;{{]*\)\n\{{.*?\n\}}\n", text, re.S | re.M).group(0)


# the functions that write an object's place in the level or hang one on another, and whether each takes the mark
WRITERS = {
    ("items.c", "item_in_unit_inventory", True),
    ("objects.c", "object_new", True),
    ("objects.c", "object_reconnect_to_map", True),
    ("objects.c", "n64_object_reconnect_moved", True),
    # (a shot's: no shot has the mark)
    ("objects.c", "n64_projectile_translate_in_clusters", False),
    # (it gives each object to object_reconnect_to_map)
    ("objects.c", "objects_reconnect_to_structure_bsp", False)}


@unittest.skipUnless(CC, "no C compiler")
class PictureObjects(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.text = GAME.read_text(encoding="latin-1")
        header = (ROOT / "port/n64/src/n64.h").read_text(encoding="latin-1")
        self.entry = re.search(r"^static struct __attribute__\(\(aligned\(16\)\)\) frame_object\n\{.*?^\} frame_objects\[.*?\];\n.*?(?=^static long frame_objects_frame)",
                               self.text, re.S | re.M).group(0) + "static long frame_objects_frame = -1;\nstatic unsigned char frame_objects_stale;\nstatic long kept_entries, untouched_entries;\n"
        self.object = re.search(r"^struct n64_object\n\{.*?^\};\n", header, re.S | re.M).group(0)
        self.functions = "".join(function(self.text, name) for name in (
            "object_tint_unit", "frame_objects_make_place", "frame_object_place", "frame_objects_standing", "frame_objects_had_set", "gather_frame_objects", "n64_render_forget_objects"))
        self.assertEqual(self.functions.count("			frame_object_place(n64, object);\n"), 1)
        self.functions = self.functions.replace("			frame_object_place(n64, object);\n", "			kept_entries++;\n			frame_object_place(n64, object);\n")
        self.assertEqual(self.functions.count("			frame_object_count += entries;\n"), 1)
        self.functions = self.functions.replace("			frame_object_count += entries;\n", "			frame_object_count += entries;\n			untouched_entries += entries;\n")

    def play(self, functions, *arguments):
        source = Path(self.folder.name) / "list.c"
        source.write_text(PROGRAM.replace("N64_OBJECT\n", self.object).replace("FRAME_OBJECT\n", self.entry).replace("FUNCTIONS\n", functions), encoding="latin-1")
        subprocess.run([CC, "-std=gnu11", "-O1", "-w", "-o", str(source.with_suffix("")), str(source)], check=True)
        # (a fault can end the program: then it is found, too)
        played = subprocess.run([str(source.with_suffix("")), *arguments], capture_output=True, text=True)
        return played.stdout if not played.returncode else f"ENDED {played.returncode}"

    def test_a_kept_list_is_the_one_made_anew(self):
        told = re.match(r"same (\d+) entries, (\d+) full lists, (\d+) kept, (\d+) not touched", self.play(self.functions))
        self.assertIsNotNone(told)
        entries, full, kept, untouched = map(int, told.groups())
        self.assertGreater(entries, 1000000)
        self.assertGreater(full, 1000)
        self.assertGreater(kept, entries // 50)
        self.assertGreater(untouched, entries // 10)

    def test_faults_are_found(self):
        for old, new in (
                # (an entry of an object that is at another place in memory now)
                (" && n64->region_permutations == object->object.region_permutations;", ";"),
                # (an object that moved in memory, and one that stands elsewhere in the list now)
                ("frame_objects_full || moves != n64_memory_pool_moves ?", "frame_objects_full ?"),
                ("		if (frame_object_count == last)\n", ""),
                # (32 at once, and one by one)
                ("count += (had + (had >> 16)) & 0x3F;", "count += (had + (had >> 16)) & 0x1F;"),
                ("			count += (had & bit) != 0;\n", "			count++;\n"),
                # (after a full list its entries are not where they were)
                ("frame_objects_full || moves", "moves"),
                # (who had an entry)
                ("	*bits = (*bits & ~(1UL << (absolute_index & 31))) |", "	*bits = *bits |"),
                # (whoever stood there)
                ("kept = entry->object_index == object_index &&", "kept ="),
                # (an object with two entries, one past the list's end)
                ("absolute_index < last_count; absolute_index++)", "absolute_index < 0; absolute_index++)"),
                # (one with something on it, with a widget, with a glow)
                ("			else if (!entry->widgets &&", "			if (!entry->widgets &&"),
                (" && (type != _object_type_weapon || !weapon_can_glow(object)))", ")"),
                # (an object that hung on another one in the last picture)
                ("if (kept && alone && entry->ultimate_parent == object_index &&", "if (kept && alone &&"),
                # (the marks of the objects before a saved game was loaded)
                ("	csmemset(n64_objects_listed, 0, sizeof(n64_objects_listed));\n", ""),
                # (an object that did not move)
                ("			kept_entries++;\n			frame_object_place(n64, object);\n", "			kept_entries++;\n"),
                ("			entry->cluster = object->object.location.cluster_index;\n			entry->widgets", "			entry->widgets")):
            self.assertEqual(self.functions.count(old), 1, old)
            self.assertRegex(self.play(self.functions.replace(old, new)), "^(LIST|ENTRY|ENDED) ", old)

    def longest_wrong(self, functions):
        told = re.match(r"longest (\d+) pictures, (\d+) pictures wrong, (\d+) full lists", self.play(functions, "untold"))
        self.assertIsNotNone(told)
        return tuple(map(int, told.groups()))

    def test_what_is_not_told_heals(self):
        """(a game that never takes a mark away: each picture forgets the marks of 32 slots in turn, so the 16th picture after a change is right)"""
        words = 512 // 32
        longest, wrong, full = self.longest_wrong(self.functions)
        self.assertGreater(wrong, 1000)
        self.assertGreater(full, 1000)
        self.assertGreater(longest, 5)
        self.assertLess(longest, words)
        forget = "	n64_objects_listed[frame_objects_turn++ % NUMBEROF(n64_objects_listed)] = 0;\n"
        self.assertEqual(self.functions.count(forget), 1)
        for fault in ("", forget.replace("turn++", "turn"), forget.replace("frame_objects_turn++", "(frame_objects_turn += 2)"),
                      forget.replace("NUMBEROF(n64_objects_listed)", "(NUMBEROF(n64_objects_listed) - 1)"), forget.replace("] = 0;", "] &= ~0xFFUL;"),
                      # (only where the last list is trusted)
                      "	if (last >= 0)\n" + forget, "	if (!frame_objects_full)\n" + forget):
            self.assertGreaterEqual(self.longest_wrong(self.functions.replace(forget, fault))[0], words, fault)

    def test_shown_is_written_with_its_mark(self):
        """(an object whose header says that it is shown is not invisible: gather_frame_objects asks the header alone)"""
        found = []
        for file in sorted((ROOT / "source").rglob("*.c")) + sorted((ROOT / "port/n64/game").glob("*.c")):
            for line in file.read_text(encoding="latin-1").split("\n"):
                if re.search(r"SET_FLAG\([^,]*, _object_(header_visible|invisible)_bit|(\|=|&=|[^=!<>]=)[^=;]*FLAG\(_object_(header_visible|invisible)_bit", line):
                    found.append((file.name, line.strip()))
        self.assertEqual(found, [("objects.c", "SET_FLAG(object->object.flags, _object_invisible_bit, !visible_flag);"),
                                 ("objects.c", "SET_FLAG(header->flags, _object_header_visible_bit, visible_flag);")])

    def test_an_object_keeps_its_definition(self):
        """(and its type, and the place of its matrices in it: written at its birth alone)"""
        objects = (ROOT / "source/objects/objects.c").read_text(encoding="latin-1")
        birth = re.search(r"^long object_new\(.*?^\}\n", objects, re.S | re.M).group(0)
        for write in (r"object->definition_index *= [^=]", r"object->object\.type *= [^=]", r"\bobject_header_block_allocate\("):
            every = len(re.findall(r"(?<!boolean )" + write, objects))
            self.assertGreater(every, 0, write)
            self.assertEqual(every, len(re.findall(write, birth)), write)
        for file in sorted((ROOT / "source").rglob("*.c")) + sorted((ROOT / "port/n64/game").glob("*.c")):
            if file.name != "objects.c":
                text = file.read_text(encoding="latin-1")
                self.assertNotRegex(text, r"\bobject_header_block_allocate\(", file.name)
                self.assertNotRegex(text, r"->object\.type *= [^=]", file.name)

    def test_what_changes_an_entry_takes_its_mark(self):
        """(the bounding sphere: tests/test_n64_object_reach.py finds every place that writes it without n64_object_reach_set)"""
        objects = (ROOT / "source/objects/objects.c").read_text(encoding="latin-1")
        mark = "n64_object_unlist("
        for name in ("n64_object_reach_set", "object_reconnect_to_map", "n64_object_reconnect_moved", "object_new", "object_header_delete", "object_set_visibility"):
            self.assertIn(mark + "object_index);", function(objects, name), name)
        self.assertEqual(len(re.findall(r"object_add_to_list\(&parent_object->object\.first_child_object_index, object_index\);\n#ifdef HALO_N64\n\t\t" +
                                        re.escape(mark + "object->object.parent_object_index);"), objects)), 1)
        # (an attachment takes it itself: an object that is not connected to the map is not connected again)
        self.assertIn(mark + "child_object_index);", function(objects, "object_attach_to_node"))
        # (every function that gives an object another parent, or none. A unit in a seat was attached before: units.c; no unit that is shown has the mark)
        parents = {}
        for file in sorted((ROOT / "source").rglob("*.c")) + sorted((ROOT / "port/n64/game").glob("*.c")):
            text = file.read_text(encoding="latin-1")
            for write in re.finditer(r"->object\.parent_object_index *= *[^=]", text):
                head = [m for m in re.finditer(r"^[a-z][^;{}#=]*?\b(\w+)\([^;{}]*\)\n\{", text[:write.start()], re.M)][-1]
                body = text[write.start():text.index("\n}\n", write.start())]
                parents[file.name, head[1]] = mark in body or "	object_reconnect_to_map(" in body
        self.assertEqual(parents, {("objects.c", "object_attach_to_node"): True, ("objects.c", "object_detach"): True, ("objects.c", "object_new"): True,
                                   ("units.c", "unit_enter_seat"): False})
        # (every function that writes the place in the level)
        writers = set()
        for file in sorted((ROOT / "source").rglob("*.c")) + sorted((ROOT / "port/n64/game").glob("*.c")):
            text = file.read_text(encoding="latin-1")
            for write in re.finditer(r"object\.location(?:\.cluster_index)? *= *[^=]|object_add_to_list\(&[^;]*first_child", text):
                head = [m for m in re.finditer(r"^[a-z][^;{}#=]*?\b(\w+)\([^;{}]*\)\n\{", text[:write.start()], re.M)][-1]
                body = text[head.start():text.index("\n}\n", write.start())]
                writers.add((file.name, head[1], mark in body))
        self.assertEqual(writers, WRITERS)

    def test_an_empty_slot_and_a_move_are_told(self):
        """(a slot that is empty has no entry, and its mark says that this stands: every end of an object takes it; what moves
        in memory is counted by the pool, and a block that grows is an object at its birth, test_an_object_keeps_its_definition)"""
        objects = (ROOT / "source/objects/objects.c").read_text(encoding="latin-1")
        # (the first one is an object that got no memory: its slot had none before)
        self.assertEqual(re.findall(r"\bdatum_delete\(data, (\w+)\);", objects), ["index", "object_index", "i"])
        # (and its header's flags are emptied there alone)
        self.assertEqual(len(re.findall(r"header->flags *= *[^=]", objects)), 2)
        for file in sorted((ROOT / "source").rglob("*.c")) + sorted((ROOT / "port/n64/game").glob("*.c")):
            self.assertNotRegex(file.read_text(encoding="latin-1"), r"\bdatum_delete\(\s*object_header_data\b", file.name)
        self.assertIn("	n64_object_unlist(object_index);\n#endif\n	datum_delete(data, object_index);\n", function(objects, "object_header_delete"))
        self.assertIn("			datum_delete(data, i);\n#ifdef HALO_N64\n			n64_object_unlist(i);\n", objects)
        self.assertEqual(len(re.findall(r"\b(?:game_state_)?data_new\(\"object\"", objects)), 3)
        pool = (ROOT / "source/memory/memory_pool.c").read_text(encoding="latin-1")
        self.assertRegex(pool, r"\*block->reference = block\+1;\n#ifdef HALO_N64\n\t+n64_memory_pool_moves\+\+;\n")
        self.assertEqual(len(re.findall(r"\bcsmem(?:move|cpy)\(", pool)), 2)

    def test_widgets_come_with_their_object(self):
        found = [(file.name, line.strip()) for file in sorted((ROOT / "source").rglob("*.c")) for line in
                 file.read_text(encoding="latin-1").split("\n") if re.search(r"^\s+(?:n64_)?widgets_(?:new|delete)\(", line)]
        self.assertEqual([name for name, _ in found], ["objects.c"] * 2, found)

    def test_a_new_map_and_a_loaded_game_forget_it(self):
        objects = (ROOT / "source/objects/objects.c").read_text(encoding="latin-1")
        self.assertIn("	n64_render_forget_objects();\n", re.search(r"^void objects_initialize_for_new_map\(.*?^\}\n", objects, re.S | re.M).group(0))
        state = (ROOT / "source/saved games/game_state.c").read_text(encoding="latin-1")
        self.assertIn("	n64_render_forget_objects,\n", re.search(r"after_load_procs\[\] =\n\{.*?^\};\n", state, re.S | re.M).group(0))


if __name__ == "__main__":
    unittest.main()
