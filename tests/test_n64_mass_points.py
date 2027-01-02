"""physics_compute_new (source/physics/physics.c) with mass points that hold what other calls have left on the stack, against the
same with mass points that are all zero, as Halo clears them before: the forces, and all that the rest of a vehicle's step reads
of a mass point, must be the same to the bit. Random vehicles on the ground, in the air and in water, with every friction type
and with one that does not exist. The game's own functions, cut and compiled as in test_n64_vehicle_step.py. Faults put into the
code on purpose must be found."""
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import test_n64_vehicle_step as vehicle_step

NO_WATER = '{ (void)location; (void)point; return 0.f; }'
WATER = '{ (void)location; return water - point->z; }'

CHECKS = r'''
static int differs(char const *what, void const *a, void const *b, size_t size, int round)
{
	if (!memcmp(a, b, size))
		return 0;
	printf("round %d: %s is another\n", round, what);
	return 1;
}
int main(void)
{
	int round, k, on_ground = 0, wet = 0, neither = 0, hovering = 0;

	for (round = 0; round < 30000; round++)
	{
		struct physics_instance instance; real_vector3d force[2], torque[2]; struct mass_point_datum zero[8]; struct powered_mass_point_datum *used = rnd(5) ? powered : NULL; int wrong = 0;

		set_real_vector3d(&ground.n, between(-0.4f, 0.4f), between(-0.4f, 0.4f), 1.f); normalize3d(&ground.n); ground.d = between(-3.f, 3.f);
		ground_material = rnd(4) ? 3 : NONE; a_vehicle(0); a_place(0, rnd(2) ? between(0.4f, 1.5f) : between(0.1f, 0.35f), 0.12f, 0.02f);
		water = vehicles[0].object.position.z + between(-1.5f, 1.f); designs[0].water_friction = between(0.f, 0.05f); designs[0].water_depth = rnd(4) ? between(0.1f, 0.5f) : 0.f; designs[0].water_density = between(0.5f, 2.f);
		for (k = 0; k < 8; k++)
		{
			points[0][k].friction_type = (short)rnd(6); points[0][k].density = rnd(3) ? between(0.5f, 2.f) : 0.f; powers[0][k].flags = rnd(128);
			memset(&powered[k], 0, sizeof(powered[k])); powered[k].ground_friction_velocity = between(-0.2f, 0.2f); powered[k].water_friction_velocity = between(-0.2f, 0.2f); powered[k].air_friction_velocity = between(-0.2f, 0.2f);
			powered[k].water_lift_ratio = between(0.f, 0.02f); powered[k].air_lift_ratio = between(0.f, 0.02f); powered[k].thrust_fraction = between(0.f, 0.003f); powered[k].antigrav_fraction = between(0.f, 1.f);
			for (int axis = 0; axis < 3; axis++) ((real *)&powered[k].rotation_matrix.forward)[axis * 4] = 1.f;
			powered[k].rotation_matrix.scale = 1.f;
		}
		n64_step.ticks = (short)(1 + rnd(4)); n64_step.tick = 0; n64_step.near_list = &near_list; physics_instance_new(&instance, 0); physics_step_begin(&instance);
		memset(masses, 0, sizeof(masses)); physics_compute_new(&instance, used, masses, &force[0], &torque[0]);
		memcpy(zero, masses, sizeof(zero));
		for (k = 0; k < (int)(sizeof(masses) / sizeof(real)); k++) ((real *)masses)[k] = 48.5f;
		physics_compute_new(&instance, used, masses, &force[1], &torque[1]);
		wrong += differs("the force", &force[0], &force[1], sizeof(force[0]), round) + differs("the torque", &torque[0], &torque[1], sizeof(torque[0]), round);
		for (k = 0; k < 8; k++)
		{
			struct mass_point_datum const *a = &zero[k], *b = &masses[k];
#define SAME(field) wrong += differs(#field, &a->field, &b->field, sizeof(a->field), round)
			SAME(flags); SAME(position); SAME(forward); SAME(up); SAME(radius); SAME(velocity); SAME(ground_plane); SAME(ground_material_type); SAME(ground_depth); SAME(water_depth);
			SAME(normal_force); SAME(ground_friction.friction); SAME(water_pressure); SAME(water_friction.friction); SAME(air_friction.friction); SAME(powered_force); SAME(force); SAME(torque);
			if (TEST_FLAG(a->flags, _point_on_ground_bit)) SAME(velocity_relative_to_ground);
			on_ground += TEST_FLAG(a->flags, _point_on_ground_bit); wet += TEST_FLAG(a->flags, _point_in_water_bit); hovering += TEST_FLAG(a->flags, _point_antigraving_bit);
			neither += !TEST_FLAG(a->flags, _point_on_ground_bit) && !TEST_FLAG(a->flags, _point_in_water_bit);
		}
		if (wrong) return 1;
	}
	printf("mass points on the ground %d, in water %d, in neither %d, hovering %d\n", on_ground, wet, neither, hovering);
	return on_ground < 10000 || wet < 10000 || neither < 10000 || hovering < 10000 ? 2 : 0;
}
'''

ZERO = '0.0f, 0.0f, 0.0f);'
UNKNOWN = f'\t\tset_real_vector3d(&friction->parallel, {ZERO}\n\t\tset_real_vector3d(&friction->perpendicular, {ZERO}\n'
FAULTS = (
    *((f'set_real_vector3d(&mass_point->{field}, {ZERO}', '') for field in (
        'normal_force', 'ground_friction.friction', 'water_pressure', 'water_friction.friction', 'powered_force')),
    (UNKNOWN, UNKNOWN.split('\n')[0] + '\n'),
    (UNKNOWN, UNKNOWN.split('\n')[1] + '\n'),
)


@unittest.skipUnless(vehicle_step.CC, 'no C compiler on this machine')
class MassPointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        vehicle_step.VehicleStepTests.setUpClass()
        before, cls.step = vehicle_step.VehicleStepTests.before, vehicle_step.VehicleStepTests.step
        assert before.count(NO_WATER) == 1
        cls.before = before.replace('static real scenario_location_water_depth', 'static real water;\nstatic real scenario_location_water_depth').replace(NO_WATER, WATER)
        cls.cases = vehicle_step.CASES[:vehicle_step.CASES.index('static __attribute__((noinline)) void a_tick')]

    def run_c(self, step):
        code = re.sub(r'\blong\b', 'int', '\n'.join([self.before, step, self.cases, CHECKS]))  # (the N64's long is 32 bits)
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'program'
            made = subprocess.run([vehicle_step.CC, '-std=gnu11', '-O2', '-w', '-fms-extensions', '-fno-strict-aliasing', '-ffp-contract=off', '-x', 'c', '-', '-o', str(program), '-lm'],
                                  input=code, text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:4000])
            return subprocess.run([str(program)], text=True, capture_output=True)

    def test_what_the_stack_holds_does_not_matter(self):
        ran = self.run_c(self.step)
        self.assertEqual(ran.returncode, 0, ran.stdout)

    def test_faults_are_found(self):
        for right, wrong in FAULTS:
            with self.subTest(right + wrong):
                self.assertEqual(self.step.count(right), 1)
                self.assertEqual(self.run_c(self.step.replace(right, wrong)).returncode, 1)


if __name__ == '__main__':
    unittest.main()
