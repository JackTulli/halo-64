"""tools/n64/toolpaths.py run(): a tool that does not start, or fails, is named with its own words."""

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.n64 import toolpaths


class RunTests(unittest.TestCase):
    def test_a_tool_that_does_not_start_is_named(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(FileNotFoundError, r"mksprite\.exe did not start"):
                toolpaths.run([str(Path(folder) / "mksprite.exe"), "-o", "out"], check=True, capture_output=True)

    def test_a_failing_tool_s_words_are_in_the_log(self):
        log = io.StringIO()
        with contextlib.redirect_stdout(log), self.assertRaises(subprocess.CalledProcessError):
            toolpaths.run([sys.executable, "-c", "import sys; sys.exit('cannot open C:/???/a.png')"], check=True,
                          capture_output=True)
        self.assertIn(f"{Path(sys.executable).name} said: cannot open C:/???/a.png", log.getvalue())

    def test_a_failure_that_is_not_checked_is_the_caller_s(self):
        self.assertEqual(toolpaths.run([sys.executable, "-c", "raise SystemExit(3)"], capture_output=True).returncode, 3)


if __name__ == "__main__":
    unittest.main()
