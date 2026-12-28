"""An object's root matrix (source/objects/objects.c, n64_object_root_matrix) against the matrix products that it
stands for, on random places, turns and parents, zeros of both signs among them: every bit must be the same. The game's own functions
are cut from its files and compiled for this machine; no map is needed. Faults put into the code on purpose must be found."""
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
#define HALO_N64
typedef float real; typedef int boolean;
enum { FALSE, TRUE, NONE = -1 };
#define TEST_FLAG(flags, bit) (((flags) & (1U << (bit))) != 0)
enum { _object_mirrored_bit };
'''

TYPES = r'''
struct object_datum
{
	int definition_index;
	struct
	{
		unsigned flags; real_point3d position; real_vector3d forward, up; int parent_object_index;
	} object;
};
struct object_definition { struct { real_point3d origin_offset; struct { int index; } physics; } object; };
struct physics_definition { real_point3d center_of_mass; };
static struct object_datum parent_object; static real_matrix4x3 parent_node; static struct physics_definition physics;
static struct object_datum *object_get(int index) { (void)index; return &parent_object; }
static struct physics_definition *physics_definition_get(int index) { (void)index; return &physics; }
#define ocnm_parent_matrix_custom(file, line, matrix, text)
'''

PLAIN = r'''
static void plain_root(struct object_datum *object, struct object_definition *object_definition, real_matrix4x3 *object_node_matrix, real_orientation *node_orientations, real_matrix4x3 *object_nodes)
{
	real_matrix4x3 node_matrix, object_translation_matrix, object_rotation_matrix, center_matrix, offset_matrix, parent_node_matrix_no_scale_no_mirror; real_point3d center;
	int const world_relative = FALSE, node_stack_index = 0;
'''

CASES = r'''
static uint64_t seed = 88172645463325252ull;
static unsigned rnd(unsigned count) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return (unsigned)(seed >> 32) % count; }
static real some(void) { static real const values[] = { 0.f, -0.f, 0.f, -0.f, 1.f, -1.f, 0.6f, -0.8f }; return rnd(3) ? values[rnd(8)] : ((int)rnd(2000001) - 1000000) / 997000.f; }
static real any(void) { real value = some(); return value == 0.f ? 0.25f : value; }
static real zero(void) { return rnd(2) ? 0.f : -0.f; }
int main(void)
{
	int round, k, quick[2] = {0}, slow[2] = {0};
	for (round = 0; round < 4000000; round++)
	{
		struct object_datum object; struct object_definition definition; real_orientation orientation; real_matrix4x3 whole, root;
		int const held = round & 1, odd = !rnd(8), still = rnd(2); real *element = parent_node.n[0];
		memset(&object, 0, sizeof(object)); memset(&definition, 0, sizeof(definition)); memset(&whole, 0x33, sizeof(whole)); memset(&root, 0x55, sizeof(root));
		object.object.position.x = some() * 40.f; object.object.position.y = some() * 40.f; object.object.position.z = some() * 9.f;
		object.object.forward.i = some(); object.object.forward.j = some(); object.object.forward.k = some();
		object.object.up.i = some(); object.object.up.j = some(); object.object.up.k = some();
		for (k = 0; k < 12; k++) element[k] = rnd(4) ? any() : some();
		parent_node.scale = odd && !rnd(4) ? 0.5f : 1.f; parent_object.object.flags = odd && !rnd(4); object.object.flags = odd && !rnd(4);
		object.object.parent_object_index = held ? 7 : NONE;
		definition.object.physics.index = odd && !rnd(4) ? 3 : NONE; physics.center_of_mass.x = 0.1f; physics.center_of_mass.y = physics.center_of_mass.z = 0.f;
		definition.object.origin_offset.x = odd && !rnd(4) ? 0.2f : zero();
		definition.object.origin_offset.y = odd && !rnd(4) ? 0.2f : zero(); definition.object.origin_offset.z = odd && !rnd(4) ? 0.2f : zero();
		orientation.rotation.v.i = still ? zero() : some(); orientation.rotation.v.j = still ? zero() : some(); orientation.rotation.v.k = still ? zero() : some(); orientation.rotation.w = still ? 1.f : some();
		orientation.translation.x = still ? zero() : some(); orientation.translation.y = still ? zero() : some(); orientation.translation.z = still ? zero() : some();
		orientation.scale = still || rnd(3) ? 1.f : 0.75f;
		plain_root(&object, &definition, held ? &parent_node : NULL, &orientation, &whole);
		/* (as the pose of an object with nodes uses it) */
		if (n64_object_root_matrix(&object, &definition, held ? &parent_node : NULL, &root))
		{
			matrix4x3_multiply_orientation(&root, &orientation, &root); quick[held]++;
			if (memcmp(&root, &whole, sizeof(root))) return printf("round %d: the root differs, %s\n", round, held ? "held" : "free"), 1;
		}
		else slow[held]++;
	}
	printf("free: %d quick, %d in full; held: %d, %d\n", quick[0], slow[0], quick[1], slow[1]);
	for (k = 0; k < 2; k++) if (quick[k] < 50000 || slow[k] < 50000) return 2;
	return 0;
}
'''


def text_of(path):
    return (SOURCE / path).read_text(encoding='latin-1').replace('\r\n', '\n')


def cut(text, start, end, past=False):
    first = text.index(start)
    last = text.index(end, first + len(start))
    return text[first:last + (len(end) if past else 0)]


@unittest.skipUnless(CC, 'no C compiler on this machine')
class RootMatrixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        objects, header, matrices = text_of('objects/objects.c'), text_of('math/real_math.h'), text_of('math/matrix_math.c')
        types = [cut(header, 'union real_point2d\n', 'union real_vector4d\n'), cut(header, 'struct real_matrix4x3\n', 'typedef struct real_matrix4x3 real_matrix4x3;', True)]
        for name in ('real_quaternion', 'real_orientation'):
            if f'struct {name}\n{{' not in types[0]:
                types.append(cut(header, f'struct {name}\n', '};\n', True) + f'typedef struct {name} {name};\n')
        small = [re.search(rf'^__inline \w+ \*?{name}\([^;{{]*\{{.*?^\}}\n', header, re.M | re.S)[0].replace('__inline', 'static', 1)
                 for name in ('set_real_point3d', 'set_real_vector3d', 'cross_product3d', 'negate_vector3d')]
        products = ['static ' + cut(matrices, f'void matrix4x3_{name}(\n', '\n}\n', True)
                    for name in ('translation', 'rotation_from_quaternion', 'from_orientation', 'rotation_from_vectors', 'multiply', 'multiply_orientation')]
        cls.quick = cut(objects, 'static boolean n64_object_root_matrix(\n', '\n}\n', True)
        # the products as object_compute_node_matrices has them, up to the checks that follow
        plain = cut(objects, '\t\t\t\tmatrix4x3_from_orientation(&node_matrix, node_orientations);\n', '#ifndef HALO_N64')
        cls.before, cls.after = '\n'.join([PRELUDE, *types, *small, *products, TYPES]), PLAIN + plain + '}\n' + CASES

    def run_c(self, quick):
        code = re.sub(r'\blong\b', 'int', self.before + quick + self.after)  # (the N64's long is 32 bits)
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'program'
            made = subprocess.run([CC, '-std=gnu11', '-O2', '-w', '-fms-extensions', '-fno-strict-aliasing', '-ffp-contract=off', '-x', 'c', '-', '-o', str(program), '-lm'],
                                  input=code, text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:4000])
            return subprocess.run([str(program)], text=True, capture_output=True)

    def test_the_same_matrix(self):
        ran = self.run_c(self.quick)
        self.assertEqual(ran.returncode, 0, ran.stdout)

    def test_faults_are_found(self):
        for right, wrong in (
                ('parent_node_matrix->scale != 1.f ||', ''),
                ('object_definition->object.origin_offset.x != 0.f ||', ''),
                ('object_definition->object.origin_offset.y != 0.f ||', ''),
                ('object_definition->object.origin_offset.z != 0.f ||', ''),
                ('object_definition->object.physics.index != NONE ||', ''),
                ('if (element[element_index] == 0.f)', 'if (0)'),
                ('if (bits[(element_index + 3) % 9] < 0 && bits[(element_index + 6) % 9] < 0)', 'if (0)'),
                ('for (; element_index < 12; element_index++)', 'for (; element_index < 11; element_index++)')):
            with self.subTest(fault=right):
                self.assertEqual(self.quick.count(right), 1)
                self.assertEqual(self.run_c(self.quick.replace(right, wrong)).returncode, 1)


if __name__ == '__main__':
    unittest.main()
