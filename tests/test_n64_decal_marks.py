"""Host test of a decal mark's texture coordinates, without retail data: the port's own clip_uv (n64_modifiers.c) and
keep_vertices (n64_paint.c), compiled with the host's C compiler.

Run from the repository root: python -m unittest discover -s tests -p test_n64_decal_marks.py
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

PORT = Path(__file__).resolve().parent.parent / 'port' / 'n64'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

MAIN = r'''
static int outside;
static void check(struct n64_paint_vertex *v, int count)
{
	struct paint_mark mark;

	for (int a = 0; a < 2 && count >= 3; a++)
	{
		count = clip_uv(v, count, a, 0.f, 1);
		count = clip_uv(v, count, a, 1.f, -1);
	}
	if (count < 3) return;
	keep_vertices(&mark, v, count);
	assert(mark.count == count);
	for (int i = 0; i < count; i++)
		for (int k = 0; k < 2; k++)
		{
			float uv = v[i].uv[k], kept = mark.v[i].uv[k] * (1.f / PAINT_UV_ONE);

			if (uv > 1.00005f) outside++;
			assert(fabsf(kept - uv) < 1.01f / PAINT_UV_ONE);
		}
}

int main(void)
{
	/* a surface far larger than its mark: clip_uv leaves a corner at 1.00006 */
	struct n64_paint_vertex large[N64_PAINT_VERTICES] =
		{{{0}, {1369.75977f, -786.25708f}}, {{0}, {-525.79834f, 1719.88379f}}, {{0}, {-1836.20557f, -1019.40845f}}};
	unsigned seed = 2463534242u;

	check(large, 3);
	assert(outside > 0);
	/* and any triangle round the mark, from small to large */
	for (int n = 0; n < 1000000; n++)
	{
		struct n64_paint_vertex v[N64_PAINT_VERTICES] = {0};
		float size = (float)(1 << (n % 14));

		for (int i = 0; i < 3; i++)
			for (int k = 0; k < 2; k++)
			{
				seed ^= seed << 13; seed ^= seed >> 17; seed ^= seed << 5;
				v[i].uv[k] = ((seed >> 8) / 16777216.f - 0.5f) * size + 0.5f;
			}
		check(v, 3);
	}
	return 0;
}
'''


def cut(text, start, end):
    first = text.index(start)
    return text[first:text.index(end, first) + len(end)]


@unittest.skipUnless(CC, 'no C compiler on this machine')
class DecalMarkTests(unittest.TestCase):
    def test_texture_coordinates_are_kept(self):
        paint = (PORT / 'src' / 'n64_paint.c').read_text()
        header = (PORT / 'src' / 'n64.h').read_text()
        clip = cut((PORT / 'game' / 'n64_modifiers.c').read_text(), 'static int clip_uv(', '\n}\n')
        source = '\n'.join([
            '#include <assert.h>\n#include <math.h>\n#include <string.h>',
            *re.findall(r'^#define N64_PAINT_VERTICES .*$', header, re.M),
            cut(header, 'struct n64_paint_vertex', '};'),
            *re.findall(r'^#define PAINT_UV_ONE .*$', paint, re.M),
            cut(paint, 'static struct paint_mark\n', '} marks[PAINT_MARKS];').replace('marks[PAINT_MARKS]', 'marks[1]'),
            clip, cut(paint, 'static __attribute__((cold, noinline)) void keep_vertices(', '\n}\n'), MAIN])
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'marks'
            # (the N64's CPU has no fused multiply-add)
            made = subprocess.run([CC, '-std=gnu11', '-O1', '-ffp-contract=off', '-x', 'c', '-', '-o', str(program), '-lm'],
                                  input=source, text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr)
            ran = subprocess.run([str(program)], text=True, capture_output=True)
            self.assertEqual(ran.returncode, 0, ran.stderr)


if __name__ == '__main__':
    unittest.main()
