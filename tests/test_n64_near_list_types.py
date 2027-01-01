"""A vehicle step's near list (source/physics/collisions.c, n64_collision_near_list_begin_types): a query that walks the listed objects
of a cluster, or none, finds what a walk of them all finds, in the same order. Random worlds of objects with children, siblings and
parts; the list's own functions, cut from the game's files, are compiled for this machine. And the question that leaves an object out
(collision_models.c, n64_collision_model_near): a model with a solid place in the sphere is near."""
import unittest

from tests import test_n64_collision_steps as steps
from tests.test_n64_collision_steps import CC, cut, text_of, whole_words

WORLD = r'''
enum { OBJECTS = 220, CLUSTERS = 7, PARTS = 3, TYPES = 12, LIST_TYPES = 1 << 6 | 1 << 7 };
struct part { real_point3d center; real radius; };
struct object_datum { struct { int type, first_child_object_index, next_object_index; real_point3d bounding_sphere_center; real bounding_sphere_radius; } object; int parent, model, parts; struct part part[PARTS]; };
struct object_header_datum { int type; struct object_datum *datum; };
static struct object_datum objects[OBJECTS]; static struct object_header_datum headers[OBJECTS]; static int object_total;
static struct object_datum *object_get(int index) { return &objects[index]; }
static struct object_header_datum *n64_object_header_lookup(int index) { headers[index].type = objects[index].object.type; headers[index].datum = &objects[index]; return &headers[index]; }
struct cluster_partition { int nothing; } collideable_object_cluster_partition;
static int members[CLUSTERS][OBJECTS + 1], walked;
static int n64_cluster_partition_first_reference(struct cluster_partition const *partition, short cluster) { return cluster*(OBJECTS + 1); }
static int n64_cluster_partition_next_datum(struct cluster_partition const *partition, int *reference) { return members[0][(*reference)++]; }
unsigned n64_cluster_partition_changes, n64_cluster_partition_changes_for_items; static int global_object_marker;
struct structure_leaf { short cluster_index; }; struct structure_bsp { struct tag_block leaves; };
static int n64_level_node_around(real_point3d const *center, real radius) { return 0; }
struct collision_model_instance { int object_index; };
static boolean collision_model_instance_new(struct collision_model_instance *instance, int index) { instance->object_index = index; return objects[index].model; }
static boolean sphere_meets(struct part const *part, real_point3d const *center, real radius) { real reach = part->radius + radius; return reach >= 0 && distance_squared3d(&part->center, center) < reach*reach; }
static boolean n64_collision_model_near(struct collision_model_instance const *instance, real_point3d const *center, real radius)
{
	struct object_datum const *object = &objects[instance->object_index]; int k;
	for (k = 0; k < object->parts; k++) if (sphere_meets(&object->part[k], center, radius)) return TRUE;
	return FALSE;
}
'''

QUERIES = r'''
/* a query as the game walks it: a sphere (object_get_features_in_sphere) or a ray (object_test_vector), with what it meets in "met" */
static int met[2][4096], met_count[2], nothing_walked, ignored;
static real way_to(real_point3d const *point, real_vector3d const *vector, real_point3d const *center)
{
	real_vector3d to = {center->x - point->x, center->y - point->y, center->z - point->z}; real length = dot_product3d(vector, vector), t = length > 0 ? dot_product3d(&to, vector)/length : 0; real_point3d at;
	t = MAX(0, MIN(1, t)); point_from_line3d(point, vector, t, &at); return distance_squared3d(&at, center);
}
static void walk(int which, int index, unsigned flags, real_point3d const *point, real_vector3d const *vector, real radius)
{
	do
	{
		struct object_datum const *object = &objects[index]; boolean asked = TEST_FLAG(flags, object->object.type + _collision_test_objects_first_type_bit); int k; real reach = object->object.bounding_sphere_radius + radius;
		if (index != ignored && (vector ? asked && way_to(point, vector, &object->object.bounding_sphere_center) <= reach*reach : distance_squared3d(point, &object->object.bounding_sphere_center) <= reach*reach))
		{
			if (asked && object->model)
				for (k = 0; k < object->parts; k++)
					if (vector ? way_to(point, vector, &object->part[k].center) < object->part[k].radius*object->part[k].radius : sphere_meets(&object->part[k], point, radius))
						met[which][met_count[which]++] = index*PARTS + k;
			if (object->object.first_child_object_index != NONE) walk(which, object->object.first_child_object_index, flags, point, vector, radius);
		}
		index = object->object.next_object_index;
	}
	while (index != NONE);
}
static void query(int which, unsigned flags, real_point3d const *point, real_vector3d const *vector, real radius, struct structure_bsp const *bsp, int const *leaves, int leaf_count)
{
	boolean near_list = which && (vector ? n64_near_list_holds_vector(flags, point, vector) : n64_near_list_holds_sphere(flags, point, radius)); int k, reference, index; unsigned marked = 0; static char seen[OBJECTS];
	met_count[which] = 0;
	if (near_list && n64_near_list_meets_nothing(bsp, leaves, leaf_count)) { nothing_walked++; return; }
	if (!(flags & _collision_test_objects_all_types_flags)) flags |= _collision_test_objects_all_types_flags;
	memset(seen, 0, sizeof(seen));
	for (k = 0; k < leaf_count; k++)
	{
		int cluster = ((struct structure_leaf *)bsp->leaves.address)[leaves[k] & INT_MAX].cluster_index; short count = 0, at = 0; int const *listed;
		if (TEST_FLAG(marked, cluster)) continue;
		marked |= FLAG(cluster); listed = near_list ? n64_near_list_objects(cluster, &count) : NULL; reference = n64_cluster_partition_first_reference(&collideable_object_cluster_partition, cluster);
		while ((index = listed ? at < count ? listed[at++] : NONE : n64_cluster_partition_next_datum(&collideable_object_cluster_partition, &reference)) != NONE)
			if (!seen[index]) { seen[index] = 1; walked += which; walk(which, index, flags, point, vector, radius); }
	}
}
static real_point3d middle_of_places;
static void place(int index, real size)
{
	struct object_datum *object = &objects[index]; int k;
	object->object.bounding_sphere_center.x = middle_of_places.x + fr(-size, size); object->object.bounding_sphere_center.y = middle_of_places.y + fr(-size, size); object->object.bounding_sphere_center.z = fr(-2, 2); object->object.bounding_sphere_radius = rnd() % 4 ? fr(0.1f, 1.5f) : fr(1, 8);
	for (k = 0; k < object->parts; k++) /* (small beside the bounding sphere, as a tree's trunk) */
	{
		real_vector3d v = way(); real radius = object->object.bounding_sphere_radius;
		object->part[k].radius = radius*fr(0.05f, 0.4f); point_from_line3d(&object->object.bounding_sphere_center, &v, fr(0, radius - object->part[k].radius)*0.99f, &object->part[k].center);
	}
}
/* (the clusters hold the objects without a parent; the way down from a parent to its children is free of them) */
static void sort(int chance)
{
	int c, k;
	for (c = 0; c < CLUSTERS; c++) { int count = 0; for (k = 0; k < object_total; k++) if (objects[k].parent == NONE && (int)(rnd() % 100) < chance) members[c][count++] = k; members[c][count] = NONE; }
}
static struct { struct n64_near_list *near_list; } n64_step;
static void n64_vehicle_set_position(int index, int const *a, int const *b, int const *c) { place(index, 6); ++n64_cluster_partition_changes; }
static void own_move(int index)
{
	struct { int object_index; } it = {index}, *instance = &it; int position = 0, forward = 0, up = 0;
OWN_MOVE
}
int main(void)
{
	struct structure_leaf leaf[40]; struct structure_bsp bsp = {{40, leaf}}; int world, k, n, hits = 0, held = 0, kept = 0; static struct n64_near_list list; n64_step.near_list = &list;
	for (k = 0; k < 40; k++) leaf[k].cluster_index = rnd() % CLUSTERS;
	for (world = 0; world < WORLDS; world++)
	{
		real size = fr(3, 20); object_total = rnd() % 3 ? 10 + rnd() % 60 : 100 + rnd() % (OBJECTS - 100);
		for (k = 0; k < object_total; k++)
		{
			struct object_datum *object = &objects[k]; memset(object, 0, sizeof(*object)); object->parent = object->object.first_child_object_index = object->object.next_object_index = NONE;
			object->object.type = rnd() % 3 ? 6 + rnd() % 2 : rnd() % TYPES; object->model = rnd() % 8 != 0; object->parts = rnd() % (PARTS + 1); place(k, size);
			if (k > 4 && rnd() % 6 == 0) { int p = rnd() % k; object->parent = p; object->object.next_object_index = objects[p].object.first_child_object_index; objects[p].object.first_child_object_index = k; }
			else if (k > 4 && rnd() % 40 == 0) object->object.next_object_index = rnd() % k; /* (an object of a cluster with a sibling) */
		}
		objects[0].object.type = 1; ignored = 0; /* (the vehicle itself) */
		sort(rnd() % 2 ? 30 : 90); ++n64_cluster_partition_changes; n64_near_list = NULL; list.radius = -1;
		if (n64_collision_near_list_resume(&list, &objects[0].object.bounding_sphere_center, 0)) return printf("a list that was never begun is taken\n"), 1;
		for (n = 0; n < 60; n++)
		{
			real_point3d point; real_vector3d vector = way(), *ray = rnd() % 2 ? &vector : NULL; real radius = fr(0, 1.5f), length = fr(0, 3), room; int leaves[12], leaf_count = rnd() % 13, one = rnd() % CLUSTERS, moved;
			unsigned types = rnd() % 8 == 0 ? rnd() % 0x1000 : rnd() % 4 == 0 ? 1 << (6 + rnd() % 2) : LIST_TYPES; struct n64_near_list *was = n64_near_list;
			if (n % 10 == 0) { real_point3d middle = {fr(-size, size), fr(-size, size), fr(-1, 1)}; n64_collision_near_list_begin_types(&list, &middle, fr(0.5f, 6), rnd() % 8 ? LIST_TYPES : 1 << 7); }
			moved = rnd() % 8 == 0; if (moved) { middle_of_places = list.center; place(1 + rnd() % (object_total - 1), 2); ++n64_cluster_partition_changes; middle_of_places.x = middle_of_places.y = 0; } /* (a machine or a stone moves) */
			if (rnd() % (moved ? 2 : 12) == 0) { unsigned stamp = list.partition_changes == n64_cluster_partition_changes; own_move(0); kept += stamp; }
			if (rnd() % 6 == 0) { real_point3d middle = {list.center.x + fr(-1, 1), list.center.y + fr(-1, 1), list.center.z + fr(-1, 1)}; real reach = fr(0, 6); n64_collision_near_list_end(); if (!n64_collision_near_list_resume(&list, &middle, reach)) n64_collision_near_list_begin_types(&list, &middle, reach, LIST_TYPES);
				{ real_vector3d far = {middle.x - n64_near_list->center.x, middle.y - n64_near_list->center.y, middle.z - n64_near_list->center.z}; if (magnitude3d(&far) + reach > n64_near_list->radius*1.0001f) return printf("a list too small is taken\n"), 1; } }
			point.x = list.center.x + fr(-1, 1)*list.radius; point.y = list.center.y + fr(-1, 1)*list.radius; point.z = list.center.z + fr(-1, 1)*list.radius;
			vector.i *= length; vector.j *= length; vector.k *= length; if (ray) radius = 0;
			for (k = 0; k < leaf_count; k++) { do leaves[k] = rnd() % 40; while (rnd() % 8 && leaf[leaves[k]].cluster_index != one); if (rnd() % 2) leaves[k] |= INT_MIN; }
			query(0, types << _collision_test_objects_first_type_bit, &point, ray, radius, &bsp, leaves, leaf_count); query(1, types << _collision_test_objects_first_type_bit, &point, ray, radius, &bsp, leaves, leaf_count);
			k = ray ? n64_near_list_holds_vector(types << _collision_test_objects_first_type_bit, &point, ray) : n64_near_list_holds_sphere(types << _collision_test_objects_first_type_bit, &point, radius); held += k; hits += k && met_count[0] > 0;
			if (met_count[0] != met_count[1] || memcmp(met[0], met[1], met_count[0]*sizeof(int))) return printf("world %d query %d (%s): %d met, with the list %d\n", world, n, ray ? "ray" : "sphere", met_count[0], met_count[1]), 1;
		}
	}
	return printf("%d queries with the list, %d of them walk nothing; %d of them met something; %d lists kept over the vehicle's own move\n", held, nothing_walked, hits, kept), held < 60000 || nothing_walked < 10000 || hits < 5000 || kept < 10000 ? 2 : 0;
}
'''


MODELS = r'''
/* models of up to 4 nodes with up to 3 BSPs; each BSP is a cloud of 8 places with the ball and the box that the converter writes around them */
int main(void)
{
	static struct collision_bsp bsps[4][3]; static struct collision_node nodes[4]; static real_matrix4x3 matrices[4]; static real_point3d places[4][3][8]; struct collision_model model; struct collision_model_instance instance; long n, near = 0, far = 0, only = 0;
	for (n = 0; n < 600000; n++)
	{
		int a, b, c, k, met = 0, said; real_point3d center = {fr(-3, 3), fr(-3, 3), fr(-3, 3)}; real radius = fr(0.05f, 2);
		memset(bsps, 0, sizeof(bsps)); memset(nodes, 0, sizeof(nodes)); model.nodes.count = 1 + rnd() % 4; model.nodes.address = nodes; instance.model = &model; instance.matrices = matrices;
		for (a = 0; a < model.nodes.count; a++)
		{
			real_matrix4x3 *m = &matrices[a]; real_vector3d f = way(), s = way(); real l = f.i*s.i + f.j*s.j + f.k*s.k;
			s.i -= l*f.i; s.j -= l*f.j; s.k -= l*f.k; l = sqrtf(s.i*s.i + s.j*s.j + s.k*s.k); if (l < 0.05f) { f.i = s.j = 1; f.j = f.k = s.i = s.k = 0; l = 1; }
			s.i /= l; s.j /= l; s.k /= l; m->forward = f; m->left = s; m->scale = rnd() % 3 ? 1.f : fr(0.3f, 3);
			m->up.i = f.j*s.k - f.k*s.j; m->up.j = f.k*s.i - f.i*s.k; m->up.k = f.i*s.j - f.j*s.i; m->position.x = fr(-3, 3); m->position.y = fr(-3, 3); m->position.z = fr(-3, 3);
			nodes[a].region_index = rnd() % 5 ? 0 : NONE; nodes[a].bsps.count = rnd() % 4; nodes[a].bsps.address = bsps[a];
			for (b = 0; b < nodes[a].bsps.count; b++)
			{
				struct collision_bsp *bsp = &bsps[a][b]; union n64_ball_word ball[4]; union n64_box_word box[3]; real low[3], high[3], size[3] = {fr(0.02f, 1), fr(0.02f, 1), fr(0.02f, 1)}, at[3] = {fr(-1, 1), fr(-1, 1), fr(-1, 1)}, r = 0;
				bsp->bsp3d.nodes.count = rnd() % 8 ? 1 : 0;
				for (k = 0; k < 8; k++)
				{
					real *place = &places[a][b][k].x; real_point3d world;
					for (c = 0, l = 0; c < 3; c++) { place[c] = at[c] + fr(-1, 1)*size[c]; l += (place[c] - at[c])*(place[c] - at[c]); if (!k || place[c] < low[c]) low[c] = place[c]; if (!k || place[c] > high[c]) high[c] = place[c]; }
					if (sqrtf(l) > r) r = sqrtf(l);
					matrix4x3_transform_point(m, &places[a][b][k], &world);
					if (bsp->bsp3d.nodes.count && nodes[a].region_index != NONE && distance_squared3d(&world, &center) < radius*radius*0.999f) met = 1;
				}
				for (c = 0; c < 3; c++) ball[c].value = at[c], box[c].ends[0] = floorf(low[c]*256.f - 4.f), box[c].ends[1] = ceilf(high[c]*256.f + 4.f);
				ball[3].value = r*1.016f + 1.f/64; if (rnd() % 8 == 0) ball[3].value = 0; if (rnd() % 8 == 0) for (c = 0; c < 3; c++) box[c].ends[0] = box[c].ends[1] = 0; /* (a map without them) */
				bsp->bsp3d.nodes.definition = ball[0].definition; bsp->bsp3d.planes.definition = ball[1].definition; bsp->leaves.definition = ball[2].definition; bsp->bsp2d_references.definition = ball[3].definition;
				bsp->bsp2d.nodes.definition = box[0].definition; bsp->surfaces.definition = box[1].definition; bsp->edges.definition = box[2].definition;
			}
		}
		said = n64_collision_model_near(&instance, &center, radius);
		if (met && !said) return printf("model %ld has a place in the sphere, said to be far\n", n), 1;
		near += met; far += !said; only += said && !met;
	}
	return printf("%ld near, %ld far, %ld for nothing\n", near, far, only), near < 50000 || far < 50000 || only > far ? 2 : 0;
}
'''


@unittest.skipUnless(CC, 'no C compiler on this machine')
class NearListTests(unittest.TestCase):
    run_c = steps.CollisionStepTests.run_c

    def parts(self, change=lambda text: text):
        code, header = text_of('physics/collisions.c'), text_of('physics/collisions.h')
        own_move = cut(text_of('physics/physics.c'), '\t\t\t\tunsigned long const changes = n64_cluster_partition_changes;\n', '#else\n')
        found = '\n'.join((cut(header, 'enum\n{\n\tN64_NEAR_LIST_CLUSTERS', 'void n64_collision_near_list_begin('),
                           cut(code, 'static struct n64_near_list *n64_near_list;', '/* An item on the map, with no parent'),
                           cut(code, '/* TRUE when the sphere lies wholly inside the near list', '#endif\nboolean debug_collision_skip_vectors')))
        queries = QUERIES.replace('OWN_MOVE', own_move)
        types = '#define _collision_test_objects_first_type_bit 8\n#define _collision_test_objects_all_types_flags 0xfff00u\nenum { _object_type_weapon = 2, _object_type_equipment = 3, _collision_test_objects_weapons_bit = 10, _collision_test_objects_equipment_bit = 11 };\n#define WORLDS 5000\n'
        return types, WORLD, whole_words(change(found + queries))

    def test_the_list_hides_nothing(self):
        self.run_c(*self.parts())

    def test_a_model_in_reach(self):
        models, definitions, matrices = text_of('physics/collision_models.c'), text_of('physics/collision_bsp_definitions.h'), text_of('math/matrix_math.c')
        out_of = 'static __attribute__((hot, optimize("O2"))) boolean n64_bsp_out_of_reach('
        structures = (steps.CollisionStepTests.bsp_structures(self), cut(definitions, '#define N64_BSP_BALL(', '};', True), cut(definitions, '#define N64_BSP_BOX(', '};', True),
                      'typedef unsigned short word;', whole_words(cut(definitions, 'struct collision_node\n', '};', True)), 'struct collision_model { struct tag_block nodes; };\nstruct collision_model_instance { struct collision_model const *model; real_matrix4x3 const *matrices; };',
                      cut(matrices, 'void matrix4x3_inverse(\n', '\n}\n', True), cut(matrices, 'real_point3d *matrix4x3_transform_point(\n', '\n}\n', True),
                      whole_words(cut(models, out_of, '\n}\n', True) + cut(models, '__attribute__((hot, optimize("O2"))) boolean n64_bsp_box_out_of_sphere(', '\n}\n', True)))
        near = whole_words(cut(models, 'boolean n64_collision_model_near(\n', '\n}\n', True))
        self.run_c(*structures, near, MODELS)
        for right, wrong in (('node_index = 0;', 'node_index = 1;'), ('bsp_index < node->bsps.count;', 'bsp_index < 1 && bsp_index < node->bsps.count;'), ('inverted_matrix.scale * radius', 'radius'),
                             ('matrix, center, NULL, radius)', 'matrix, center, NULL, radius*0.5f)'), ('&instance->matrices[node_index]', '&instance->matrices[0]'), ('\t\t\tcontinue;', '\t\t\tbreak;')):
            with self.subTest(fault=wrong):
                self.assertEqual(near.count(right), 1)
                self.run_c(*structures, near.replace(right, wrong), MODELS, answer=1)

    def test_faults_are_found(self):
        for right, wrong in (('\tfor (child_index = object->object.first_child_object_index;', '\tfor (child_index = NONE;'),  # (what an object carries)
                             ('(flags && !(flags & ~(list->types << _collision_test_objects_first_type_bit)))', 'flags'),  # (a query for other types)
                             ('&list->center, list->radius + list->slop);', '&list->center, list->radius*0.8f);'),  # (a part at the sphere's edge)
                             ('if (list->types && object->object.next_object_index == NONE &&', 'if (list->types &&'),  # (a sibling)
                             ('\t\tlist->cluster_count = 0;\n\t}\n', '\t}\n'),  # (something has moved)
                             ('\t\t\t\tlist->clusters[entry_index].object_count = NONE;\n\t\t\t\treturn NULL;', '\t\t\t\tbreak;'),  # (more than the list holds)
                             ('|| object_count > 0)', ')'),  # ("nothing to meet")
                             ('if (!(room >= 0.0f && distance_squared3d(center, &list->center) <= room*room &&', 'if (!(room >= 0.0f &&'),  # (a list taken again for a place outside it)
                             ('if (n64_step.near_list->partition_changes == changes)', 'if (TRUE)')):  # (the vehicle's own move hides another's)
            with self.subTest(fault=wrong):
                def fault(text):
                    self.assertEqual(text.count(right), 1)
                    return text.replace(right, wrong)
                self.run_c(*self.parts(fault), answer=1)


if __name__ == '__main__':
    unittest.main()
