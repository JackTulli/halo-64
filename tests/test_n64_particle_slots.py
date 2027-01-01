"""Which particles live is kept in a bit for each (port/n64/src/n64_particles.c, fx.living); the loops that age and draw them go from one
that lives to the next. They must find the particles that a look at each of the 128 finds, in the same order. The program's own code, cut
from its file, is compiled for this machine. Faults put into it on purpose must be found."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PARTICLES = Path(__file__).resolve().parents[1] / 'port/n64/src/n64_particles.c'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

PRELUDE = r"""
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define MAXIMUM_PARTICLES 128
#define N64_PARTICLE_FIRST_PERSON 1
#define N64_PARTICLE_POP 16
struct n64_particle_spawn { float position[3], velocity[3]; float life, fade_in, fade_out, radius, end_scale, gravity, drag; uint32_t color; uint8_t cell, flags; int8_t local_player; };
struct n64_particle_view { int first_person, local_player; };
struct drawn { int unused; };
static int enhanced_fx, aged[128], aged_count, listed[128], listed_count;
PARTICLE
static struct { struct particle particles[MAXIMUM_PARTICLES]; uint32_t living[MAXIMUM_PARTICLES / 32]; int next, live, disabled; float tokens; unsigned long spawned, refused; } fx;
"""

MAIN = r"""
static void age(float dt)
{
	int popping = 0;

	aged_count = 0;
AGE
}
static void list(const struct n64_particle_view *view)
{
	static struct drawn drawn[1];
	int count = 0;

	listed_count = 0;
LIST
		listed[listed_count++] = i;
	}
}
static uint64_t seed = 88172645463325252ull;
static uint32_t rnd(void) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return seed >> 32; }
static int differ(const char *what, int n) { printf("%s, step %d\n", what, n); return 1; }
int main(void)
{
	/* (each one's life, kept apart) */
	static int live[128];
	long most = 0, none = 0, all = 0;

	for (int n = 0; n < 60000; n++)
	{
		int wanted[128], count = 0, calm = n / 300 % 3;
		struct n64_particle_spawn spawn = {0};
		float dt = rnd() % 100 / 1000.f;

		if (rnd() % 2000 == 0)
			particles_forget(), memset(live, 0, sizeof(live));
		/* (a quiet time, a fight, a fight that fills all 128) */
		for (int s = calm == 0 ? rnd() % 40 == 0 : rnd() % (calm == 1 ? 8 : 40); s > 0; s--)
		{
			spawn.flags = rnd() % 32;
			spawn.life = rnd() % 1000 / 800.f;
			fx.tokens = rnd() % 50 ? 10.f : 0.f;
			if (fx.tokens >= 1.f)
				live[fx.next] = 1;
			n64_particle_spawn(&spawn);
		}
		for (int i = 0; i < 128; i++)
			if (live[i])
				wanted[count++] = i;
		if (count != fx.live)
			return differ("the count", n);
		most += count > 120, none += !count, all += count;
		for (int first = 0; first < 2; first++)
		{
			struct n64_particle_view view = {first};
			int k = 0;

			list(&view);
			for (int i = 0; i < count; i++)
				if ((fx.particles[wanted[i]].flags & 1) == first && (k >= listed_count || listed[k++] != wanted[i]))
					return differ("a view's particles", n);
			if (k != listed_count)
				return differ("a particle too many", n);
		}
		for (int i = 0; i < 128; i++)
			if (live[i] && fx.particles[i].age + dt >= fx.particles[i].life)
				live[i] = 0;
		age(dt);
		if (aged_count != count || memcmp(aged, wanted, count * sizeof(int)))
			return differ("the particles that age", n);
	}
	printf("%ld %ld %ld\n", most, none, all);
	return most < 1000 || none < 1000;
}
"""


@unittest.skipIf(CC is None, 'no C compiler')
class ParticleSlotTests(unittest.TestCase):
    def setUp(self):
        self.code = PARTICLES.read_text(encoding='latin-1').replace('\r\n', '\n')
        cut = lambda start, end: self.code[self.code.index(start):self.code.index(end, self.code.index(start)) + len(end)]
        ways = cut('static void particles_forget(', '\n}\n') + cut('static inline int next_living(', '\n}\n') + cut('void n64_particle_spawn(', '\n}\n')
        loop = '\tfor (int i = next_living(0); i < MAXIMUM_PARTICLES; i = next_living(i + 1))\n\t{\n\t\tstruct particle '
        age = cut(loop + '*p', '\n\t}\n').replace('\t\tp->age += dt;\n', '\t\taged[aged_count++] = i;\n\t\tp->age += dt;\n')
        draw = self.code[self.code.index('static void draw_particles('):]
        draw = draw[draw.index(loop):draw.index('\t\tif (p->flags & N64_PARTICLE_POP)')]
        self.program = PRELUDE.replace('PARTICLE\n', cut('struct particle\n{', '};\n'), 1) + ways + MAIN.replace('AGE', age, 1).replace('LIST\n', draw, 1)

    def run_c(self, source):
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'program'
            made = subprocess.run([CC, '-std=gnu11', '-O1', '-w', '-x', 'c', '-', '-o', str(program)], input=source, text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:4000])
            ran = subprocess.run([str(program)], text=True, capture_output=True)
            return ran.returncode, ran.stdout

    def test_the_same_particles_in_the_same_order(self):
        code, text = self.run_c(self.program)
        self.assertEqual(code, 0, text)

    def test_every_loop_goes_by_the_bits(self):
        """no loop looks at all 128, and the particles are cleared in one place, with their bits"""
        self.assertNotRegex(self.code, r'for \(int i = 0; i < MAXIMUM_PARTICLES')
        self.assertEqual(self.code.count('for (int i = next_living(0); i < MAXIMUM_PARTICLES; i = next_living(i + 1))'), 3)
        self.assertEqual(len(re.findall(r'memset\(fx\.particles\b', self.code)), 1)

    def test_faults_are_found(self):
        for right, wrong in (
                ('\tfx.living[slot >> 5] |= bit;\n', ''),                                        # a new one's bit
                ('\t\t\tfx.living[i >> 5] &= ~(1u << (i & 31));\n', ''),                          # a dead one's
                ('\tmemset(fx.living, 0, sizeof(fx.living));\n', ''),                            # the bits kept when all are forgotten
                ('i = (i | 31) + 1)', 'i = (i | 31) + 2)'),                                       # the first of the next 32 left out
                ('fx.living[i >> 5] >> (i & 31);', 'fx.living[i >> 5] >> (i & 15);')):
            with self.subTest(fault=wrong):
                self.assertEqual(self.program.count(right), 1, right)
                self.assertNotEqual(self.run_c(self.program.replace(right, wrong))[0], 0)


if __name__ == '__main__':
    unittest.main()
