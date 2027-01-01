"""An object's colours (source/objects/objects.c, n64_change_color_interpolate): the answer that is kept is the one that
rgb_colors_interpolate gives, to the bit, also where that leaves the colour as it was. The game's own functions, cut from its files,
are compiled for this machine; no map is needed."""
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
#include <stdlib.h>
#include <string.h>
typedef unsigned char boolean;
typedef float real;
enum { FALSE, TRUE, NONE = -1 };
#define HALO_N64
#define csmemset memset
#define NUMBEROF(array) (sizeof(array)/sizeof((array)[0]))
#define TEST_FLAG(flags, bit) (((flags) & (1U << (bit))) != 0)
#define match_assert_valid_real_rgb_color(file, line, color)
#define display_assert(what, file, line, fatal)
#define system_exit exit
typedef union real_rgb_color { real n[3]; struct { real red, green, blue; }; } real_rgb_color;
typedef union real_hsv_color { real n[3]; struct { real hue, saturation, value; }; } real_hsv_color;
struct tag_block { int count; void *address; void *definition; };
enum { _rgb_color_interpolation_hsv_bit, _rgb_color_interpolation_hsv_reverse_bit };
'''

MAIN = r'''
static uint64_t seed = 88172645463325252ull;
static unsigned rnd(void) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return seed >> 32; }
static real part(void) { return rnd() % 4 ? rnd() / 4294967296.f : (real)(rnd() % 2); }
enum { DEFINITIONS = 24 };
int main(void)
{
	static struct object_change_color_definition definitions[DEFINITIONS];
	static real factors[DEFINITIONS];
	long n, same = 0, unchanged = 0; int k, map;

	for (map = 0; map < 200; map++)
	{
		/* (the same places in memory hold another map's definitions) */
		for (n = 0; n < DEFINITIONS; n++)
		{
			definitions[n].scale_flags = rnd() & 3;
			for (k = 0; k < 3; k++) { definitions[n].color_lower_bound.n[k] = part(); definitions[n].color_upper_bound.n[k] = part(); }
			if (n % 6 == 0) definitions[n].color_upper_bound = definitions[n].color_lower_bound;
			factors[n] = part();
		}
		n64_change_colors_forget();
		for (n = 0; n < 4000; n++)
		{
			struct object_change_color_definition const *definition = &definitions[rnd() % DEFINITIONS];
			real factor = rnd() % 8 ? factors[definition - definitions] : rnd() % 3 ? part() : (rnd() % 400 - 200) / 50.f;
			real_rgb_color was, old, new;

			for (k = 0; k < 3; k++) was.n[k] = part();
			old = new = was;
			rgb_colors_interpolate(&old, definition->scale_flags, &definition->color_lower_bound, &definition->color_upper_bound, factor);
			n64_change_color_interpolate(&new, definition, factor);
			if (memcmp(&old, &new, sizeof(old)))
				return printf("map %d, factor %g: %g %g %g is not %g %g %g\n", map, factor, new.red, new.green, new.blue, old.red, old.green, old.blue), 1;
			unchanged += !memcmp(&old, &was, sizeof(old));
			same++;
		}
	}
	return printf("%ld the same, %ld left as they were\n", same, unchanged), unchanged < 100;
}
'''


def text_of(path):
    return (SOURCE / path).read_text(encoding='latin-1').replace('\r\n', '\n')


def cut(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first + len(start)) + len(end)]


@unittest.skipUnless(CC, 'no C compiler on this machine')
class ChangeColorTests(unittest.TestCase):
    def run_c(self, change=lambda text: text):
        code, colors = text_of('objects/objects.c'), text_of('bitmaps/bitmap_utilities.c')
        text = cut(text_of('objects/object_definitions.h'), 'struct object_change_color_definition\n', '};\n')
        for name in ('union real_hsv_color *real_rgb_color_to_real_hsv_color(\n\tunion real_rgb_color const *rgb,\n\tunion real_hsv_color *hsv)\n{',
                     'union real_rgb_color *real_hsv_color_to_real_rgb_color(\n\tunion real_hsv_color *hsv,\n\tunion real_rgb_color *rgb)\n{',
                     'static void n64_hsv_bounds(\n', 'union real_rgb_color *rgb_colors_interpolate(\n'):
            text += cut(colors, name, '\n}\n')
        text += change(cut(code, 'static struct\n{\n\tstruct object_change_color_definition const *definition;', 'n64_change_colors[32];\n') +
                       cut(code, 'static void n64_change_colors_forget(\n\tvoid)\n{', '\n}\n') + cut(code, 'static void n64_change_color_interpolate(\n', '\n}\n'))
        # (the N64's long is 32 bits; a definition's address is not)
        text = re.sub(r'\blong\b', 'int', text.replace('(unsigned long)definition', '(unsigned)(uintptr_t)definition'))
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'colors'
            made = subprocess.run([CC, '-std=gnu11', '-O2', '-w', '-fno-strict-aliasing', '-ffp-contract=off', '-x', 'c', '-', '-o', str(program), '-lm'],
                                  input=PRELUDE + text + MAIN, text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:3000])
            return subprocess.run([str(program)], text=True, capture_output=True)

    def test_kept_is_made(self):
        ran = self.run_c()
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)

    def test_faults_are_found(self):
        """an answer kept for another value, another definition, another map, or for a hue outside the circle"""
        for rule, fault in ((' || n64_change_colors[slot].factor != bits', ''), ('n64_change_colors[slot].definition != definition || ', ''),
                            ('\tcsmemset(n64_change_colors, 0, sizeof(n64_change_colors));\n', ''), ('\t\t\treturn;\n\t\tn64_change_colors', '\t\t\t;\n\t\tn64_change_colors')):
            def change(text):
                self.assertEqual(text.count(rule), 1, rule)
                return text.replace(rule, fault)
            with self.subTest(rule=rule):
                self.assertIn('is not', self.run_c(change).stdout)

    def test_a_new_map_forgets(self):
        start = cut(text_of('objects/objects.c'), 'void objects_initialize_for_new_map(\n', '\n}\n')
        self.assertIn('n64_change_colors_forget();', start)


if __name__ == '__main__':
    unittest.main()
