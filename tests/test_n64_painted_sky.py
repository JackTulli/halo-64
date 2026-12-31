"""The host test of a painted sky's file checks and of its boxes (test_n64_painted_sky.c), compiled for this machine and run"""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')


@unittest.skipIf(CC is None, 'no C compiler')
class PaintedSkyProgramTests(unittest.TestCase):
    def run_c(self, header):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'n64_painted_sky.h').write_text(header, encoding='latin-1')
            program = Path(folder) / 'program'
            made = subprocess.run([CC, '-std=gnu99', '-Wall', '-O2', '-I', folder, '-o', str(program),
                                   str(ROOT / 'tests/test_n64_painted_sky.c'), '-lm'], text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:4000])
            ran = subprocess.run([str(program)], text=True, capture_output=True, timeout=300)
            return ran.returncode, ran.stdout[-2000:] + ran.stderr[-2000:]

    def setUp(self):
        self.header = (ROOT / 'port/n64/src/n64_painted_sky.h').read_text(encoding='latin-1').replace('\r\n', '\n')

    def test_program(self):
        code, text = self.run_c(self.header)
        self.assertEqual(code, 0, text)

    def test_a_fault_is_found(self):
        """a skyline seen one row of heights too high"""
        right = 'low = painted_less(low, (painted_heights[row][0] * level'
        self.assertEqual(self.header.count(right), 1)
        self.assertNotEqual(self.run_c(self.header.replace(right, 'low = painted_less(low, (painted_heights[row + (row < 14)][0] * level'))[0], 0)


if __name__ == '__main__':
    unittest.main()
