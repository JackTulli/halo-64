"""A projectile's links to its clusters, made when they are read (source/objects/objects.c): the lists that a reader
sees are those of links made at each move. The game's own functions, taken from the source, in a small model of the
clusters: rooms in a row, a door between each two. Needs a C compiler."""
import os, re, shutil, subprocess, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OBJECTS = ROOT / "source/objects/objects.c"
GAME_STATE = ROOT / "source/saved games/game_state.c"
NOTES = ("/* The links of a projectile that has a model,", "\n#endif\n")
LINKS = ("/* Projectiles that lie in one cluster,", "\n/* object_translate for a projectile")
STILL = ("enum\n{\n\tNUMBER_OF_N64_STILL_OBJECTS", "\nvoid n64_object_translate_in_place(")
PROCEDURES = ("static game_state_before_save_proc before_save_procs[]", "\n/* ---------- public code */")
READERS = ("cluster_get_first_noncollideable_object", "cluster_get_next_noncollideable_object",
    "cluster_get_first_collideable_object", "cluster_get_next_collideable_object")
CONNECTIONS = ("object_disconnect_from_map", "object_reconnect_to_map", "object_get_first_cluster", "object_get_next_cluster",
    "objects_in_clusters_by_indices", "objects_in_sphere", "objects_disconnect_from_structure_bsp",
    "objects_reconnect_to_structure_bsp", "objects_initialize_for_new_map")
MOVES = ("n64_projectile_translate_in_clusters", "n64_object_reconnect_moved", "object_translate", "n64_object_translate_in_place")
SAVES = ("game_state_call_before_save_procs", "game_state_call_before_load_procs", "game_state_call_after_load_procs",
    "game_state_save", "game_state_revert")
COMPILER = os.environ.get("CC") or shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

# what the links' code and the functions that call it need, and a second set of lists: links made at once
BEFORE = r"""
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define HALO_N64 1
#define HALO_LINUX 1
#define NONE (-1)
#define TRUE 1
#define FALSE 0
#define NUMBEROF(a) ((int)(sizeof(a) / sizeof(*(a))))
#define TEST_FLAG(flags, bit) (((flags) >> (bit)) & 1)
#define SET_FLAG(flags, bit, on) ((flags) = (on) ? (flags) | (1UL << (bit)) : (flags) & ~(1UL << (bit)))
#define BIT_VECTOR_TEST_FLAG(bits, bit) TRUE
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(i) ((i) & 0xffff)
#define TAG_BLOCK_GET_ELEMENT(block, i, type) ((type *)(block)->address + (i))
#define match_assert(file, line, condition)
#define match_assert_valid_real_point3d(file, line, point)
#define csmemset memset
#define csmemcmp memcmp
#define MAXIMUM_OBJECTS_PER_MAP 256
#define MAXIMUM_CLUSTERS_PER_STRUCTURE 64
typedef unsigned char boolean, byte;
typedef float real;
typedef struct { real x, y, z; } real_point3d;
struct location { long leaf_index; short cluster_index; };
enum { _object_type_equipment = 3, _object_type_projectile = 5, _object_mask_all = -1 };
enum { _object_connected_to_map_bit, _object_has_collision_model_bit, _object_outside_of_map_bit, _object_deleted_when_deactivated_bit };
enum { _object_header_automatically_deactivate_bit, _object_header_child_bit, _object_header_connected_to_map_bit };
struct object_datum { struct { unsigned long flags; short type; long parent_object_index, first_child_object_index, magic_number;
	struct location location; real_point3d position, bounding_sphere_center; real bounding_sphere_radius; long first_cluster_reference_index; } object; };
struct object_header_datum { unsigned long flags; short type, cluster_index; long index; struct object_datum *datum; };
enum { ROOMS = 12, OBJECTS = 90, ROOM = 10, HEADERS = 8192 };
struct data_array { int actual_count, maximum_count; };
struct cluster_partition { long list[ROOMS][OBJECTS]; int count[ROOMS]; struct data_array pool, *cluster_reference_data, *data_reference_data; };
struct object_cluster_iterator { struct cluster_partition *cluster_partition; long reference_index; };
struct object_iterator { long index; int next; };
struct collision_bsp_test_sphere_result { int leaf_count; long leaf_indices[1]; };
struct structure_leaf { short cluster_index; };
static struct bsp { struct { struct structure_leaf *address; } leaves; struct { long count; } clusters; } *global_structure_bsp_get(void)
{
	static struct bsp bsp = {{NULL}, {ROOMS}};

	return &bsp;
}

/* the game state: what a save writes and a load reads */
static struct game
{
	struct object_header_datum headers[HEADERS];
	struct { long index; int projectile; struct object_datum object; } things[OBJECTS];
	struct cluster_partition collideable, noncollideable, at_once;
	long made;
	short structure_bsp_index;
} game, saved;
#define headers game.headers
#define things game.things
#define at_once game.at_once
#define collideable_object_cluster_partition game.collideable
#define noncollideable_object_cluster_partition game.noncollideable
static short global_structure_bsp_index;
static struct { long last_active_cluster_bits[1], active_cluster_bits[1], pvs_activation_type, first_garbage_object_index,
	active_garbage_object_count, last_garbage_warn_time; boolean object_marker_initialized; } the_globals, *object_globals = &the_globals;
static long global_object_marker, different, extra, places, calls;
static int *object_header_data;

static struct object_header_datum *object_header_get(long object_index)
{
	static struct object_datum nothing;
	static struct object_header_datum none;
	struct object_header_datum *header = &headers[DATUM_INDEX_TO_ABSOLUTE_INDEX(object_index) % HEADERS];

	if (header->datum && header->index == object_index)
		return header;
	different++; /* there is no such object */
	none.datum = &nothing;
	return &none;
}
static struct object_datum *object_get(long object_index) { return object_header_get(object_index)->datum; }
static long object_get_ultimate_parent(long object_index) { return object_index; }
static void object_add_to_list(long *first, long object_index) { (void)first; (void)object_index; }
static void object_remove_from_list(long *first, long object_index) { (void)first; (void)object_index; }
static void object_activate(long object_index) { (void)object_index; }
static void object_deactivate(long object_index) { (void)object_index; }
static void object_delete(long object_index) { (void)object_index; }
static void object_type_disconnect_from_structure_bsp(long object_index) { (void)object_index; }
static boolean n64_object_unpartitioned(struct object_header_datum const *header) { (void)header; calls++; return FALSE; }
static void object_marker_begin(void) { global_object_marker++; }
static void object_marker_end(void) {}
static struct object_header_datum *n64_object_header_lookup(long object_index) { return object_header_get(object_index); }
static boolean n64_object_mark(struct object_datum *object)
{
	if (object->object.magic_number == global_object_marker) return FALSE;
	object->object.magic_number = global_object_marker;
	return TRUE;
}
static boolean object_mark_function(long object_index) { return n64_object_mark(object_get(object_index)); }
static void all_objects_asked(void);
static void object_iterator_new(struct object_iterator *iterator, long types, byte flags) { (void)types; (void)flags; iterator->next = 0; all_objects_asked(); }
static void *object_iterator_next(struct object_iterator *iterator)
{
	while (iterator->next < HEADERS)
	{
		struct object_header_datum *header = &headers[iterator->next++];

		if (header->datum) { iterator->index = header->index; return header->datum; }
	}
	return NULL;
}
static void damage_initialize_for_new_map(void) {}
static void widgets_initialize_for_new_map(void) {}
static void object_types_initialize_for_new_map(void) {}
static void lights_initialize_for_new_map(void) {}
static void object_name_list_clear(void) {}
static void data_make_valid(int *data) { (void)data; memset(headers, 0, sizeof(headers)); }
static void cluster_partition_make_valid(struct cluster_partition *p) { memset(p, 0, sizeof(*p)); p->pool.maximum_count = POOL; p->cluster_reference_data = p->data_reference_data = &p->pool; }

static real distance_squared3d(real_point3d const *a, real_point3d const *b) { real x = a->x - b->x, y = a->y - b->y, z = a->z - b->z; return x*x + y*y + z*z; }
static boolean point_in_sphere(real_point3d const *p, real_point3d const *c, real r) { return distance_squared3d(p, c) <= r*r; }
/* (the doors of the second structure BSP are elsewhere) */
static real door(int room) { return room * ROOM + (global_structure_bsp_index && room > 0 && room < ROOMS ? 4.f : 0.f); }
static short room_of(real x) { short room = 0; while (room < ROOMS - 1 && x >= door(room + 1)) room++; return room; }
static void scenario_location_from_point(struct location *location, real_point3d const *p) { location->leaf_index = 0; location->cluster_index = room_of(p->x); }
static void *global_collision_bsp_get(void) { return NULL; }
static void collision_bsp_test_sphere(void *bsp, long flags, void *breakable, real_point3d const *c, real radius, struct collision_bsp_test_sphere_result *result) { result->leaf_count = 0; }
/* the rooms that a sphere touches, the given one first */
static short structure_clusters_in_sphere(short room, real_point3d const *c, real radius, short maximum, short *rooms)
{
	short count = 0;

	if (count < maximum) rooms[count] = room;
	count++;
	for (short i = 0; i < ROOMS; i++)
		if (i != room && c->x + radius >= door(i) && c->x - radius <= door(i + 1)) { if (count < maximum) rooms[count] = i; count++; }
	return count;
}
static real n64_cluster_portal_distance(short room, real_point3d const *c, real radius)
{
	real a = room ? c->x - door(room) : 1000.f, b = room < ROOMS - 1 ? door(room + 1) - c->x : 1000.f;

	(void)radius;
	return a < b ? a : b;
}
static void take_out(struct cluster_partition *p, int room, long object_index)
{
	for (int i = 0; i < p->count[room]; i++)
		if (p->list[room][i] == object_index) { memmove(&p->list[room][i], &p->list[room][i + 1], (p->count[room] - i - 1) * sizeof(long)); p->count[room]--; p->pool.actual_count--; return; }
}
static void cluster_partition_disconnect(struct cluster_partition *p, long object_index, long *first)
{
	for (int room = 0; room < ROOMS; room++) take_out(p, room, object_index);
	*first = NONE;
}
static long left_out, waited;
static boolean put_first(struct cluster_partition *p, int room, long object_index)
{
	if (p->pool.actual_count == p->pool.maximum_count) { left_out += p == &at_once; return FALSE; }
	if (p->count[room] == OBJECTS) { different++; return FALSE; }
	p->pool.actual_count++;
	memmove(&p->list[room][1], &p->list[room][0], p->count[room] * sizeof(long)); p->list[room][0] = object_index; p->count[room]++;
	return TRUE;
}
static void cluster_partition_reconnect(struct cluster_partition *p, long object_index, long *first, real_point3d const *c, real radius, struct location const *location)
{
	short rooms[ROOMS + 1], count = structure_clusters_in_sphere(location->cluster_index, c, radius, ROOMS, rooms);

	*first = NONE;
	for (int i = 0; i < count; i++) if (put_first(p, rooms[i], object_index)) *first = object_index;
}
static boolean n64_cluster_partition_reconnect_in_place(struct cluster_partition *p, long object_index, long first, short const *rooms, short count)
{
	int in = 0, same = 0;

	(void)first;
	for (int room = 0; room < ROOMS; room++)
		for (int i = 0; i < p->count[room]; i++)
			if (p->list[room][i] == object_index) { in++; for (int k = 0; k < count; k++) same += rooms[k] == room; }
	if (in != count || same != count) return FALSE;
	for (int k = 0; k < count; k++) { take_out(p, rooms[k], object_index); put_first(p, rooms[k], object_index); }
	places++;
	return TRUE;
}
static long cluster_partition_get_next_datum(struct cluster_partition *p, long *reference)
{
	int room = (int)(*reference / 1000), i = (int)(*reference % 1000);

	(*reference)++;
	return i < p->count[room] ? p->list[room][i] : NONE;
}
static long cluster_partition_get_first_datum(struct cluster_partition *p, long *reference, short room) { *reference = room * 1000; return cluster_partition_get_next_datum(p, reference); }
static long n64_cluster_partition_first_reference(struct cluster_partition *p, short room) { return room * 1000; }
static long n64_cluster_partition_next_datum(struct cluster_partition *p, long *reference) { return cluster_partition_get_next_datum(p, reference); }
/* (tests/test_n64_object_reach.py asks the box) */
struct n64_reach_box { real_point3d center; real radius; };
static void n64_reach_box_from_sphere(struct n64_reach_box *box, real_point3d const *center, real radius) { box->center = *center; box->radius = radius; }
static boolean n64_object_out_of_box(long object_index, struct n64_reach_box const *box) { (void)object_index; (void)box; return FALSE; }
static long asked;
static short cluster_partition_get_next_cluster(struct cluster_partition *p, long *reference)
{
	for (; *reference < ROOMS; (*reference)++)
		for (int i = 0; i < p->count[*reference]; i++)
			if (p->list[*reference][i] == asked) return (short)(*reference)++;
	return NONE;
}
static short cluster_partition_get_first_cluster(struct cluster_partition *p, long *reference, long first)
{
	*reference = first == NONE ? ROOMS : 0;
	asked = first;
	return cluster_partition_get_next_cluster(p, reference);
}
/* (the game's own keeps the references of an object that stays in its clusters: the lists are the same) */
static void n64_cluster_partition_move(struct cluster_partition *p, long object_index, long *first, real_point3d const *c, real radius, struct location const *location)
{
	cluster_partition_disconnect(p, object_index, first);
	cluster_partition_reconnect(p, object_index, first, c, radius, location);
}
static void n64_cluster_partition_refresh(struct cluster_partition *p, long object_index, long first)
{
	(void)first;
	for (int room = 0; room < ROOMS; room++)
		for (int i = 0; i < p->count[room]; i++)
			if (p->list[room][i] == object_index) { take_out(p, room, object_index); put_first(p, room, object_index); break; }
}
unsigned long n64_object_map_connections;
static void n64_objects_of_type_make(void) {}
static void n64_resting_objects_forget(void) {}
static void n64_object_poses_forget(void) {}
static void n64_object_reaches_forget(void) {}
static void n64_render_forget_objects(void) {}
#define n64_object_unlist(object_index) ((void)0)
static void n64_rider_poses_make(void) {}
static void n64_change_colors_forget(void) {}
void n64_objects_seen_reset(void) {}
int n64_view_total;
static void n64_clustered_projectiles_forget(void);
void n64_projectile_links_make(void);
void object_disconnect_from_map(long object_index);
void object_reconnect_to_map(long object_index, struct location const *location);
"""

# game_state.c's own procedures, save and load; the game state is copied in memory
STATE = r"""
typedef void (*game_state_before_load_proc)(void);
typedef void (*game_state_after_load_proc)(void);
typedef void (*game_state_before_save_proc)(void);
static struct { boolean saved_game_valid; } game_state_globals;
static boolean recover_saved_games_hack;
static void main_reset_map(void) {}
static void main_stop_time(void) {}
static void main_start_time(void) {}
static boolean game_state_write_to_file(void) { saved = game; return TRUE; }
static boolean game_state_read_from_file(void) { game = saved; return TRUE; }
static void link_all_at_once(void);
static boolean connecting;
/* the objects' part of scenario_switch_structure_bsp */
static void switch_structure_bsp(short index)
{
	objects_disconnect_from_structure_bsp();
	global_structure_bsp_index = game.structure_bsp_index = index;
	connecting = TRUE;
	objects_reconnect_to_structure_bsp();
	connecting = FALSE;
	link_all_at_once();
}
/* no note of the old structure BSP is left when its objects are connected again */
static void all_objects_asked(void) { extra += connecting && n64_projectile_link_note_count; }
/* (it loads the saved game's structure BSP and connects no object again: their links are saved, too) */
static void scenario_reload_structure_bsp_if_necessary(void)
{
	short index = game.structure_bsp_index;

	if (index == global_structure_bsp_index) return;
	if (LOAD_CONNECTS_AGAIN) switch_structure_bsp(index);
	global_structure_bsp_index = index;
}
"""

AFTER = r"""
static long questions, found, moves, loads, loads_of_another_bsp;
static unsigned long seed = 1;
static unsigned roll(unsigned n) { seed = (seed * 1103515245UL + 12345UL) & 0x7fffffffUL; return (unsigned)(seed >> 8) % n; }
static void link_at_once(long object_index)
{
	struct object_datum const *o = object_get(object_index);
	long first;

	cluster_partition_disconnect(&at_once, object_index, &first);
	cluster_partition_reconnect(&at_once, object_index, &first, &o->object.bounding_sphere_center, o->object.bounding_sphere_radius, &o->object.location);
}
static void link_all_at_once(void)
{
	cluster_partition_make_valid(&at_once);
	for (int i = 0; i < HEADERS; i++) if (headers[i].datum) link_at_once(headers[i].index);
}
static void move(int i, real x)
{
	struct object_datum *o = &things[i].object;
	real_point3d position = {x < 0.f ? 0.f : x > ROOMS * ROOM - 0.01f ? ROOMS * ROOM - 0.01f : x, (real)roll(100) * 0.05f, 0.f};
	struct location location;
	long before = calls;

	scenario_location_from_point(&location, &position);
	object_translate(things[i].index, &position, things[i].projectile ? &location : NULL);
	/* a projectile's move takes the short way (but one that the full pool left out) */
	if (things[i].projectile && !left_out) extra += calls != before;
	link_at_once(things[i].index);
	waited += n64_projectile_link_note_count != 0;
	/* (object_compute_node_matrices, after the links) */
	o->object.bounding_sphere_center = position;
	moves++;
}
/* (a platform that stands: object_translate to its own place, every tick) */
static void stand(int i)
{
	n64_object_translate_in_place(things[i].index);
	link_at_once(things[i].index);
}
static void take_away(int i)
{
	long first;

	object_disconnect_from_map(things[i].index);
	cluster_partition_disconnect(&at_once, things[i].index, &first);
	headers[DATUM_INDEX_TO_ABSOLUTE_INDEX(things[i].index)].datum = NULL;
}
static void make_new(int i, int projectile)
{
	struct object_datum *o = &things[i].object;
	struct object_header_datum *header;

	/* (a place of the object table is used again with another salt) */
	things[i].index = ((++game.made) << 16) | (i * CROWDED + (CROWDED > 1 ? 0 : roll(3) * 512));
	things[i].projectile = projectile;
	header = &headers[DATUM_INDEX_TO_ABSOLUTE_INDEX(things[i].index)];
	memset(header, 0, sizeof(*header));
	memset(o, 0, sizeof(*o));
	header->index = things[i].index;
	header->datum = o;
	header->type = o->object.type = projectile ? _object_type_projectile : _object_type_equipment;
	SET_FLAG(header->flags, _object_header_automatically_deactivate_bit, TRUE);
	o->object.parent_object_index = o->object.first_child_object_index = o->object.first_cluster_reference_index = NONE;
	o->object.bounding_sphere_radius = projectile ? 0.5f : 1.f + roll(POOL < 1000 ? 60 : 3);
	o->object.position.x = o->object.bounding_sphere_center.x = (real)roll(ROOMS * ROOM * 10) * 0.1f;
	object_reconnect_to_map(things[i].index, NULL);
	link_at_once(things[i].index);
}
static void new_map(void)
{
	game.made = 0;
	game.structure_bsp_index = global_structure_bsp_index = 0;
	objects_initialize_for_new_map();
	cluster_partition_make_valid(&at_once);
	for (int i = 0; i < OBJECTS; i++) make_new(i, i >= 12);
}
/* a whole list of each cluster (an actor, a view) */
static void whole_lists(void)
{
	questions++;
	for (short room = 0; room < ROOMS; room++)
	{
		long reference, other = cluster_get_first_noncollideable_object(&reference, room);

		for (int i = 0; i < at_once.count[room]; i++, other = cluster_get_next_noncollideable_object(&reference))
			if (other != at_once.list[room][i]) { different++; break; }
		if (other != NONE) different++;
	}
}
static void explosion(void)
{
	static long a[OBJECTS], b[OBJECTS];
	real_point3d c = {(real)roll(ROOMS * ROOM * 10) * 0.1f, 2.f, 0.f};
	real radius = 0.5f + roll(4);
	short rooms[ROOMS + 1], count = structure_clusters_in_sphere(room_of(c.x), &c, radius, ROOMS, rooms);
	struct location location;
	int n, m = 0;
	short notes = n64_projectile_link_note_count;

	scenario_location_from_point(&location, &c);
	n = objects_in_sphere(0, 0, &location, &c, radius, a, OBJECTS);
	/* the links that are not near go on waiting */
	extra += n64_projectile_link_note_count != notes;
	for (int k = 0; k < count; k++)
		for (int i = 0; i < at_once.count[rooms[k]]; i++)
		{
			struct object_datum *o = object_get(at_once.list[rooms[k]][i]);
			int j;

			if (!point_in_sphere(&c, &o->object.bounding_sphere_center, o->object.bounding_sphere_radius + radius)) continue;
			for (j = 0; j < m && b[j] != at_once.list[rooms[k]][i]; j++) {}
			if (j == m) b[m++] = at_once.list[rooms[k]][i];
		}
	questions++; found += m;
	if (n != m || memcmp(a, b, n * sizeof(long))) different++;
}
static void clusters_of(long object_index)
{
	struct object_cluster_iterator iterator;
	short room = object_get_first_cluster(&iterator, object_index);

	questions++;
	for (int k = 0; k < ROOMS; k++)
	{
		int in = 0;

		for (int i = 0; i < at_once.count[k]; i++) in += at_once.list[k][i] == object_index;
		if (in != (room == k)) { different++; break; }
		if (in) room = object_get_next_cluster(&iterator, object_index);
	}
}
int main(void)
{
	/* (here, too: a test leaves out the call of a new map) */
	n64_projectile_links_forget();
	new_map();
	for (long step = 0; step < 60000; step++)
	{
		int i = roll(OBJECTS), what = roll(400);

		if (step % 7000 == 6999) new_map();
		else if (step % 2000 == 400 || step % 3000 == 950) switch_structure_bsp(!global_structure_bsp_index);
		else if (step % 1000 == 100) game_state_save();
		else if (step % 1000 == 900)
		{
			loads++; loads_of_another_bsp += saved.structure_bsp_index != global_structure_bsp_index;
			game_state_revert();
			whole_lists();
			for (int n = 0; n < 40; n++, whole_lists())
			{
				i = 12 + roll(OBJECTS - 12);
				move(i, things[i].object.object.bounding_sphere_center.x + (real)((int)roll(3) - 1) * 0.1f);
			}
		}
		else if (what < 4) { take_away(i); make_new(i, things[i].projectile); }
		else if (what < 6) explosion();
		else if (what < 8) clusters_of(things[i].index);
		else if (what < 9) whole_lists();
		else if (what < 20) stand(i % 12);
		else if (things[i].projectile || roll(200) == 0)
			move(i, things[i].object.object.bounding_sphere_center.x + (real)((int)roll(21) - 10) * 0.1f);
	}
	printf("%ld %ld %ld %ld %ld %ld %ld %ld %ld %ld\n", different, extra, questions, found, moves, places, loads, loads_of_another_bsp, left_out, waited);
	return 0;
}
"""


def block(text, ends):
    start = text.index(ends[0])
    return text[start:text.index(ends[1], start)]


def function(text, name):
    return re.search(r"\n(?:static |const )*[a-z_0-9]+ \*?" + name + r"\([^;{]*?\)\n\{.*?\n\}\n", text, re.S)[0]


@unittest.skipUnless(COMPILER, "no C compiler")
class ProjectileLinksTests(unittest.TestCase):
    def run_model(self, crowded=1, change=None, load_connects_again=False, pool=2048):
        """change: (a part of the code, text in it, the new text)"""
        objects = OBJECTS.read_text(encoding="utf-8", errors="replace")
        state = GAME_STATE.read_text(encoding="utf-8", errors="replace")
        parts = {name: function(objects, name) for name in READERS + CONNECTIONS + MOVES}
        parts.update({name: function(state, name) for name in SAVES})
        parts.update(still=block(objects, STILL), notes=block(objects, NOTES), links=block(objects, LINKS), procedures=block(state, PROCEDURES))
        if change:
            name, old, new = change
            self.assertIn(old, parts[name])
            parts[name] = parts[name].replace(old, new)
        others = sorted(set(re.findall(r"\n\t(\w+),?(?=\n)", parts["procedures"])))
        others = "".join(f"static void {name}(void) {{}}\n" for name in others
            if not name.startswith("n64_") and name != "scenario_reload_structure_bsp_if_necessary")
        code = "\n".join([f"#define POOL {pool}\n#define CROWDED {crowded}\n#define LOAD_CONNECTS_AGAIN {int(load_connects_again)}", BEFORE, parts["still"], parts["notes"],
            *(parts[name] for name in READERS + CONNECTIONS), parts["links"], *(parts[name] for name in MOVES),
            STATE, others, parts["procedures"], *(parts[name] for name in SAVES), AFTER])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path / "links.c").write_text(code, encoding="utf-8")
            subprocess.run([COMPILER, "-std=gnu11", "-O1", "-w", "-o", str(path / "links"), str(path / "links.c")], check=True)
            out = subprocess.run([str(path / "links")], check=True, capture_output=True, text=True, timeout=60).stdout.split()
        different, extra, questions, found, moves, places, loads, loads_of_another_bsp, left_out, waited = map(int, out)
        self.assertGreater(questions, 500)
        self.assertGreater(moves, 30000)
        self.assertEqual(loads, 60)
        self.assertEqual(loads_of_another_bsp, 30)
        if pool < 512:
            self.assertGreater(left_out, 100)
        else:
            self.assertEqual(left_out, 0)
        if not change:
            self.assertGreater(waited, 10000 if pool >= 512 else 1000)
            self.assertGreater(found, 1000)
            self.assertGreater(places, 1000)
        return different, extra

    def test_readers_see_the_lists_of_links_made_at_once(self):
        self.assertEqual(self.run_model(), (0, 0))

    def test_objects_that_share_the_places_of_the_table(self):
        # 78 projectiles whose numbers all fall into a few places: the table is full all the time
        self.assertEqual(self.run_model(crowded=64), (0, 0))
        self.assertEqual(self.run_model(crowded=16), (0, 0))

    def test_a_pool_that_has_no_room_for_all_links(self):
        # clusters are left out: the same ones, in the same order, as with links made at once
        room = "if (references->actual_count + n64_projectile_links_waiting * global_structure_bsp_get()->clusters.count > references->maximum_count)"
        for pool in (150, 155, 165):
            for crowded in (1, 16):
                with self.subTest(pool=pool, crowded=crowded):
                    self.assertEqual(self.run_model(crowded, pool=pool), (0, 0))
                    self.assertGreater(self.run_model(crowded, ("notes", room, "if (FALSE)"), pool=pool)[0], 0)

    def test_every_call_is_needed(self):
        # each call of the links' code, left out: another answer
        later = "n64_projectile_link_later(object_index, object);"
        for change in (
            ("cluster_get_first_noncollideable_object", "n64_projectile_links_make();", ";"),
            ("objects_initialize_for_new_map", "n64_projectile_links_forget();", ";"),
            ("object_disconnect_from_map", "link->object_index = NONE;", ";"),
            ("object_get_first_cluster", "n64_projectile_link_make(link);", ";"),
            ("object_reconnect_to_map", later, ";"),
            ("object_reconnect_to_map", "n64_projectile_links_make();", ";"),
            ("objects_in_sphere", "n64_projectile_links_make_in_sphere(center, radius);", ";"),
            ("n64_object_reconnect_moved", "n64_projectile_links_make();", ";"),
            ("n64_object_translate_in_place", "n64_projectile_links_make();", ";"),
            ("n64_projectile_translate_in_clusters", later, ";"),
            ("notes", "n64_clustered_projectiles_forget();", ";"),
            ("procedures", "\tn64_projectile_links_make,\n", ""),
            ("procedures", "\tn64_projectile_links_forget,\n", ""),
        ):
            with self.subTest(left_out=change[:2]):
                self.assertGreater(self.run_model(change=change)[0], 0)

    def test_every_call_that_saves_work_is_needed(self):
        # each of these, left out: the same answers, with work that nobody asked for
        for change in (
            ("objects_reconnect_to_structure_bsp", "n64_projectile_links_forget();", ";"),
            ("n64_projectile_translate_in_clusters", " &&\n\t\t\t!n64_projectile_link_find(object_index, object_index)", ""),
        ):
            with self.subTest(left_out=change[:2]):
                different, extra = self.run_model(change=change)
                self.assertEqual(different, 0)
                self.assertGreater(extra, 0)

    def test_the_notes_are_dropped_before_a_load(self):
        # a load that connects the objects again makes new notes: they stay
        self.assertEqual(self.run_model(load_connects_again=True), (0, 0))
        after = ("procedures", "\tscripted_hud_messages_clear\n", "\tn64_projectile_links_forget,\n\tscripted_hud_messages_clear\n")
        self.assertGreater(self.run_model(load_connects_again=True, change=after)[0], 0)

    def test_the_model_sees_a_fault(self):
        # every note of an object made, not its last one only
        self.assertGreater(self.run_model(change=("links", " && link->note == note", ""))[0], 0)


if __name__ == "__main__":
    unittest.main()
