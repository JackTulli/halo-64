"""The host tests in C of three of the N64's headers, compiled for this machine and run: the effects' files
(test_n64_fx_format.c), PC Halo's items and vehicles (test_n64_pc_content.c) and the buttons between two frames
(test_n64_presses.c). And no C test in this folder is left that nobody runs"""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')
# by C test: its header, and there a line and the fault that it must find
TESTS = {
    'fx_format': ('n64_fx_format.h', 'return offset <= bytes && size <= bytes - offset;', 'return offset <= bytes && size <= bytes;'),
    'pc_content': ('n64_pc_content.h', '(vehicles == 2 || vehicles == 3)', '(vehicles >= 2)'),
    'presses': ('n64_presses.h', 'presses->pressed = again;', 'presses->pressed = 0;'),
}


class CTests(unittest.TestCase):
    @unittest.skipIf(CC is None, 'no C compiler')
    def test_programs(self):
        for name, (header, right, wrong) in TESTS.items():
            text = (ROOT / 'port/n64/src' / header).read_text(encoding='latin-1').replace('\r\n', '\n')
            with self.subTest(name):
                self.assertEqual(text.count(right), 1, header)
                code, said = self.run_c(name, header, text)
                self.assertEqual(code, 0, said)
                self.assertNotEqual(self.run_c(name, header, text.replace(right, wrong))[0], 0, 'the planted fault is not found')

    def run_c(self, name, header, text):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / header).write_text(text, encoding='latin-1')
            program = Path(folder) / 'program'
            made = subprocess.run([CC, '-std=gnu99', '-Wall', '-UNDEBUG', '-I', folder, '-I', str(ROOT / 'port/n64/include'), '-o', str(program),
                                   str(ROOT / f'tests/test_n64_{name}.c'), '-lm'], text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:4000])
            ran = subprocess.run([str(program)], text=True, capture_output=True, timeout=300)
            return ran.returncode, ran.stdout[-2000:] + ran.stderr[-2000:]

    def test_no_test_is_forgotten(self):
        """each C test here is named by a Python test"""
        said = ''.join(path.read_text(encoding='utf-8') for path in ROOT.glob('tests/test_*.py') if path != Path(__file__).resolve())
        run = {f'test_n64_{name}.c' for name in TESTS}
        self.assertEqual([path.name for path in sorted(ROOT.glob('tests/test_*.c')) if path.name not in run and path.name not in said], [])


if __name__ == '__main__':
    unittest.main()
