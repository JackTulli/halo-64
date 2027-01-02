"""_stricmp (port/n64/src/xdk_crt.c), by which the game finds the markers, seats and animations of a model, against a comparison of
every letter in lower case: each letter with each other one, and names by chance that are the same but for a few letters or
capitals. The program's own function is cut from its file and compiled for this machine. Faults put into it on purpose must be
found."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'port' / 'n64' / 'src' / 'xdk_crt.c'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

CHECKS = r'''
#include <ctype.h>
#include <stdio.h>
static int letters(const char *a, const char *b)
{
	for (;; a++, b++)
	{
		int x = tolower((unsigned char)*a), y = tolower((unsigned char)*b);

		if (x != y || !x)
			return x - y;
	}
}
static unsigned long long seed = 88172645463325252ull;
static unsigned rnd(void) { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return (unsigned)(seed >> 32); }
int main(void)
{
	char a[24], b[24]; int pairs = 0, names = 0, same = 0;

	for (int x = 0; x < 256; x++)
	{
		for (int y = 0; y < 256; y++)
		{
			for (int after = 0; after < 4; after++)
			{
				a[0] = (char)x; b[0] = (char)y; a[1] = "xX"[after & 1]; b[1] = "xy"[after >> 1]; a[2] = b[2] = 0;
				pairs += _stricmp(a, b) != letters(a, b);
			}
		}
	}
	for (int round = 0; round < 200000; round++)
	{
		int length = rnd() % 20;

		for (int k = 0; k < length; k++)
		{
			a[k] = b[k] = (char)(rnd() % 8 ? 'a' + rnd() % 26 : 1 + rnd() % 255);
			if (rnd() % 4 == 0)
				b[k] = (char)toupper((unsigned char)a[k]);
			if (rnd() % 40 == 0)
				b[k] = (char)(rnd() % 256);
		}
		a[length] = b[length] = 0;
		if (length && rnd() % 8 == 0)
			b[rnd() % length] = 0;
		names += _stricmp(a, b) != letters(a, b);
		same += !letters(a, b);
	}
	printf("%d pairs of letters, %d names are wrong; %d names were the same\n", pairs, names, same);
	return pairs || names ? 1 : same < 50000 ? 2 : 0;
}
'''

FAULTS = {
    'capitals of the first name count': ("			if (x - 'A' < 26)\n				x += 'a' - 'A';\n", ''),
    'capitals of the second name count': ("			if (y - 'A' < 26)\n				y += 'a' - 'A';\n", ''),
    'one letter more is a capital': ("x - 'A' < 26", "x - 'A' < 27"),
    'Z is no capital': ("y - 'A' < 26", "y - 'A' < 25"),
    'the order is turned round': ('(int)x - (int)y', '(int)y - (int)x'),
}


def code():
    text = SOURCE.read_text(encoding='latin-1').replace('\r\n', '\n')
    at = text.index('int _stricmp(')
    return text[at:text.index('\n}\n', at) + 3]


@unittest.skipIf(CC is None, 'no C compiler on this machine')
class NameCompareTests(unittest.TestCase):
    def run_of(self, text):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'names.c', Path(folder) / 'names'
            source.write_text(text + CHECKS)
            subprocess.run([CC, '-std=gnu11', '-O1', '-w', '-o', str(program), str(source)], check=True)
            return subprocess.run([str(program)], capture_output=True, text=True)

    def test_every_letter_and_names_by_chance(self):
        run = self.run_of(code())
        self.assertEqual(run.returncode, 0, run.stdout)

    def test_faults_are_found(self):
        for fault, (right, wrong) in FAULTS.items():
            with self.subTest(fault):
                self.assertEqual(code().count(right), 1)
                self.assertEqual(self.run_of(code().replace(right, wrong)).returncode, 1)


if __name__ == '__main__':
    unittest.main()
