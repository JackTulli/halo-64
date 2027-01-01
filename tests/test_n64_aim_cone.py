"""The aim assist's first question (source/game/aim_assist.c, n64_aim_assist_body_in_cone): if it finds nobody, the search through
the clusters' objects finds no target either. Both are the game's own functions, cut from its file and compiled for this machine,
with small random crowds: on foot, in vehicles, dead, out of sight, half and wholly camouflaged, friends and enemies."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'source'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

PRELUDE = r'''
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef unsigned char boolean, byte;
typedef float real;
enum { FALSE, TRUE, NONE = -1 };
#define HALO_N64
#define MAX(a,b) ((a)>(b)?(a):(b))
#define FLAG(bit) (1U << (bit))
#define TEST_FLAG(flags, bit) (((flags) & FLAG(bit)) != 0)
#define match_assert(file, line, what)
#define match_vassert(file, line, what, text)
#define sine sinf
#define cosine cosf
typedef union { real n[3]; struct { real x, y, z; }; } real_point3d;
typedef union { real n[3]; struct { real i, j, k; }; } real_vector3d;
static void vector_from_points3d(real_point3d const *a, real_point3d const *b, real_vector3d *v) { v->i = b->x - a->x; v->j = b->y - a->y; v->k = b->z - a->z; }
enum { _object_type_biped, _object_type_vehicle, _object_type_weapon, _object_dead_bit = 2, _object_invisible_bit = 0, _unit_ignored_by_autoaiming_bit = 3 };
enum { _object_mask_biped = 1, _object_mask_unit = 3, OBJECTS = 24 };
struct object_datum { int definition_index; struct { int type, flags, damage_flags, first_child_object_index, next_object_index; short owner_team_index; real_point3d bounding_sphere_center; real bounding_sphere_radius; } object; struct { real active_camouflage; } unit; };
#define unit_datum object_datum
static struct object_datum objects[OBJECTS]; static int object_count;
#define object_get(index) (&objects[index])
#define unit_get(index) (&objects[index])
struct biped_definition { struct { int flags; } unit; };
static struct biped_definition bipeds[2] = {{{0}}, {{FLAG(_unit_ignored_by_autoaiming_bit)}}};
#define biped_definition_get(index) (&bipeds[index])
static boolean game_team_is_enemy(short a, short b) { return a != b; }
struct object_iterator { int types, at, index; };
static void object_iterator_new(struct object_iterator *iterator, unsigned types, byte flags) { iterator->types = types; iterator->at = 0; iterator->index = NONE; }
static void *object_iterator_next(struct object_iterator *iterator)
{
	while (iterator->at < object_count)
	{
		int index = iterator->at++;
		if (TEST_FLAG(iterator->types, objects[index].object.type)) { iterator->index = index; return &objects[index]; }
	}
	return NULL;
}
struct aim_assist_target { int object_index; };
/* (every body that gets this far is a target) */
static boolean aim_assist_compute_target(struct aim_assist_parameters const *parameters, int object_index, real_point3d const *position, real_vector3d const *direction, struct aim_assist_target *target) { target->object_index = object_index; return TRUE; }
'''

MAIN = r'''
static uint64_t seed = 88172645463325252ull;
static unsigned rnd(void) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return seed >> 32; }
static real fr(double a, double b) { return a + (b - a)*(rnd() / 4294967296.); }
int main(void)
{
	long n, none = 0, found = 0, aboard = 0, no_need = 0;

	for (n = 0; n < 400000; n++)
	{
		struct aim_assist_parameters parameters = {0};
		struct aim_assist_target targets[64];
		real_point3d position = {{fr(-5, 5), fr(-5, 5), fr(-2, 2)}}; real_vector3d direction = {{fr(-1, 1), fr(-1, 1), fr(-.5, .5)}};
		real l = sqrtf(direction.i*direction.i + direction.j*direction.j + direction.k*direction.k), distance, angle;
		int k, count = 0, self, team = rnd() % 2, top[OBJECTS], tops = 0; boolean any;

		if (l < 0.01f) continue;
		direction.i /= l; direction.j /= l; direction.k /= l;
		parameters.autoaim_distance = fr(0, 40); parameters.magnetism_distance = fr(0, 40);
		parameters.autoaim_angle = rnd() % 20 ? fr(0.005, 0.3) : 0; parameters.magnetism_angle = rnd() % 20 ? fr(0.005, 0.3) : 0;
		object_count = 2 + rnd() % (OBJECTS - 2);
		for (k = 0; k < object_count; k++)
		{
			struct object_datum *o = &objects[k]; int parent = k && rnd() % 3 == 0 ? rnd() % k : NONE;
			memset(o, 0, sizeof(*o));
			o->object.type = rnd() % 3; o->definition_index = rnd() % 5 == 0;
			o->object.flags = rnd() % 6 == 0 ? FLAG(_object_invisible_bit) : rnd() & ~1;
			o->object.damage_flags = rnd() % 4 == 0 ? rnd() : rnd() & ~FLAG(_object_dead_bit);
			o->object.owner_team_index = rnd() % 2; o->unit.active_camouflage = rnd() % 3 ? 0 : rnd() % 2 ? 1.f : fr(0, 1);
			o->object.bounding_sphere_center.x = fr(-20, 20); o->object.bounding_sphere_center.y = fr(-20, 20); o->object.bounding_sphere_center.z = fr(-5, 5);
			o->object.bounding_sphere_radius = fr(0.1, 3);
			o->object.first_child_object_index = o->object.next_object_index = NONE;
			if (parent == NONE) top[tops++] = k;
			else
			{
				o->object.bounding_sphere_center = objects[parent].object.bounding_sphere_center;
				o->object.next_object_index = objects[parent].object.first_child_object_index; objects[parent].object.first_child_object_index = k;
			}
		}
		self = rnd() % object_count;
		distance = MAX(parameters.autoaim_distance, parameters.magnetism_distance); angle = MAX(parameters.autoaim_angle, parameters.magnetism_angle);
		if (distance > 0.f && angle > 0.f)
			for (k = 0; k < tops; k++)
				count += find_aim_assist_targets_recursive(&parameters, top[k], &position, &direction, distance, sinf(angle), cosf(angle), self, team, 64 - count, &targets[count]);
		any = n64_aim_assist_body_in_cone(&parameters, &position, &direction, self, team);
		if (count && !any)
			return printf("crowd %ld: %d targets, and nobody was found\n", n, count), 1;
		for (k = 0; k < count; k++) { int i; for (i = 0; i < tops && top[i] != targets[k].object_index; i++); aboard += i == tops; }
		none += !any; found += count > 0; no_need += any && !count;
	}
	return printf("%ld with targets (%ld of them aboard), %ld with nobody, %ld asked for nothing\n", found, aboard, none, no_need), found < 1000 || aboard < 100 || none < 1000;
}
'''


def text_of(path):
    return (SOURCE / path).read_text(encoding='latin-1').replace('\r\n', '\n')


def cut(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first + len(start)) + len(end)]


@unittest.skipUnless(CC, 'no C compiler on this machine')
class AimConeTests(unittest.TestCase):
    def run_c(self, change=lambda text: text):
        code = text_of('game/aim_assist.c')
        parameters = cut(text_of('game/aim_assist.h'), 'struct aim_assist_parameters\n{', '\n};\n')
        text = cut(text_of('math/real_math.c'), 'boolean sphere_intersects_cone3d(\n', '\n}\n')
        text += cut(code, 'static short find_aim_assist_targets_recursive(\n', ';\n')
        body = code.index('/* ---------- code')
        text += cut(code[body:], 'static short find_aim_assist_targets_recursive(\n', '\n}\n')
        text += change(cut(code, 'static boolean n64_aim_assist_body_in_cone(\n', '\n}\n'))
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'cone'
            made = subprocess.run([CC, '-std=gnu11', '-O2', '-w', '-ffp-contract=off', '-x', 'c', '-', '-o', str(program), '-lm'],
                                  input=PRELUDE.replace('struct aim_assist_target {', parameters + 'struct aim_assist_target {', 1) + re.sub(r'\blong\b', 'int', text) + MAIN,
                                  text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:3000])
            return subprocess.run([str(program)], text=True, capture_output=True)

    def test_nobody_is_no_target(self):
        ran = self.run_c()
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)

    def test_a_question_too_strict_is_found(self):
        for rule, fault in (('active_camouflage<1.f', 'active_camouflage<=0.f'), ('position, direction, distance,', 'position, direction, distance*0.9f,'),
                            ('game_team_is_enemy(', '!game_team_is_enemy('), ('_object_mask_biped, 0', '0, 0')):
            def change(text):
                self.assertEqual(text.count(rule), 1, rule)
                return text.replace(rule, fault)
            with self.subTest(rule=rule):
                self.assertIn('nobody was found', self.run_c(change).stdout)


if __name__ == '__main__':
    unittest.main()
