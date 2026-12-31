"""tools/n64/toolpaths.py: a tool that does not start, or fails, is named with its own words; files that Windows refuses."""

import contextlib
import errno
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.n64 import rombuilder, toolpaths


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


class Windows:
    """os.replace, rename, unlink and rmdir as Windows has them: a file that is
    open (held, by name) or read-only is refused, and so is a new name for a
    folder with an open file. An open file that was deleted is still there for a
    folder's end (going, the folder's name). All are closed after so many tries"""

    def __init__(self, tries=2):
        self.held, self.going, self.tries, self.refused, self.slept = set(), set(), tries, 0, []
        real = {name: getattr(os, name) for name in ("replace", "rename", "unlink", "rmdir")}

        def refuse(error):
            self.refused += 1
            if self.refused >= self.tries:
                self.held.clear()
                self.going.clear()
            raise error

        def act(name):
            def do(*paths, **options):
                for path in map(Path, paths):
                    inside = {file.name for file in path.rglob("*")} if name == "rename" else set()
                    if {path.name, *inside} & self.held:
                        refuse(PermissionError(13, "Access is denied", str(path)))
                if name == "rmdir" and (path.name in self.going or any(path.iterdir())):
                    error = OSError(errno.ENOTEMPTY, "The directory is not empty", str(path))
                    error.winerror = 145
                    refuse(error)
                if name in ("replace", "unlink") and path.is_file() and not path.stat().st_mode & stat.S_IWUSR:
                    raise PermissionError(13, "Access is denied", str(path))
                return real[name](*paths, **options)
            return do
        self.patches = [patch.object(os, name, act(name)) for name in real]
        # (and the way of rmtree that Windows has: by paths, not by folders held open)
        self.patches += [patch.object(shutil, "_use_fd_functions", False), patch.object(toolpaths, "WINDOWS", True),
                         patch.object(toolpaths.time, "sleep", self.slept.append), patch.object(toolpaths, "given_up", [])]

    def __enter__(self):
        for each in self.patches:
            each.start()
        return self

    def __exit__(self, *_):
        for each in reversed(self.patches):
            each.stop()


class RefusedFileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def file(self, name, data=b"x", mode=0o644):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(mode)
        return path

    def temporary(self, **options):
        """a temporary folder's end, as level_horizon.py's and compress_map.py's"""
        with tempfile.TemporaryDirectory(dir=self.root, **options) as work:
            (Path(work) / "mesh").write_bytes(b"made")
        return Path(work)

    def test_a_scanner_s_moment_does_not_end_a_converter(self):
        with Windows() as system:
            system.held.add("mesh")
            with self.assertRaises(PermissionError):
                self.temporary()
        with Windows() as system, toolpaths.patient_files():
            system.held.add("mesh")
            self.assertFalse(self.temporary().exists())
            system.held.add("map")
            os.replace(self.file("new", b"new"), self.file("map"))
            self.assertEqual((self.root / "map").read_bytes(), b"new")

    def test_a_folder_with_an_open_file_gets_its_name(self):
        """(as fx_pool.py puts its finished folder in place)"""
        with Windows() as system, toolpaths.patient_files():
            self.file("work/fx/wizard.fx")
            system.held.add("wizard.fx")
            (self.root / "work").rename(self.root / "packed")
        self.assertTrue((self.root / "packed/fx/wizard.fx").is_file())

    def test_a_folder_waits_for_a_deleted_file_that_is_still_open(self):
        with Windows() as system, toolpaths.patient_files():
            self.file("work/mesh")
            system.going.add("work")
            shutil.rmtree(self.root / "work")
        self.assertEqual((system.refused, (self.root / "work").exists()), (2, False))

    def test_the_read_only_mark_goes_before_a_file_is_replaced_or_deleted(self):
        with Windows(), toolpaths.patient_files():
            self.file("old", mode=0o444).unlink()
            self.file("new", b"new").replace(self.file("map", mode=0o444))
        self.assertEqual([p.name for p in self.root.iterdir()], ["map"])

    def test_a_work_folder_goes_with_its_read_only_files(self):
        with Windows():
            for name, remove, stays in (("inputs-1", lambda folder: shutil.rmtree(folder, ignore_errors=True), True),
                                        ("inputs-2", rombuilder.remove, False)):
                self.file(f"{name}/xbox/a30.map", mode=0o444)
                remove(self.root / name)
                self.assertEqual((self.root / name).exists(), stays)

    def test_a_file_that_stays_refused_is_named(self):
        with Windows(tries=1000) as system, toolpaths.patient_files(), self.assertRaisesRegex(PermissionError, "mesh"):
            system.held.add("mesh")
            self.file("mesh").unlink()
        self.assertEqual(sum(system.slept), 15)

    def test_a_file_that_was_given_up_costs_its_time_once(self):
        """neither the folders around it nor a second try wait again"""
        deep = "work/a/b/c/mesh"
        for act in (lambda: shutil.rmtree(self.file(deep).parents[3], ignore_errors=True),
                    lambda: self.temporary(ignore_cleanup_errors=True)):
            with Windows(tries=1000) as system, toolpaths.patient_files():
                system.held.add("mesh")
                act()
                self.assertEqual(sum(system.slept), 15)

    def test_a_build_waits_a_minute_at_most_in_vain(self):
        with Windows(tries=1000) as system:
            with toolpaths.patient_files():
                # (what is refused for a moment only does not count)
                for i in range(20):
                    system.tries = system.refused + 2
                    system.held.add("moment")
                    self.file("moment").unlink()
                del system.slept[:]
                system.tries = 1000
                system.held.add("mesh")
                for i in range(20):
                    self.file(f"work/{i}/mesh")
                shutil.rmtree(self.root / "work", ignore_errors=True)
                self.assertEqual(sum(system.slept), 60)
            # (the next build in the same window waits again)
            with toolpaths.patient_files(), self.assertRaises(PermissionError):
                (self.root / "work/0/mesh").unlink()
            self.assertEqual(sum(system.slept), 75)

    def test_the_system_s_functions_come_back(self):
        def functions():
            return os.replace, os.rename, os.unlink, os.rmdir
        before = functions()
        with patch.object(toolpaths, "WINDOWS", True), toolpaths.patient_files():
            inside = functions()
            self.assertFalse(set(inside) & set(before))
            # (a converter in the builder's own process: one wait, not one in another)
            with toolpaths.patient_files():
                self.assertEqual(functions(), inside)
            self.assertEqual(functions(), inside)
        self.assertEqual(functions(), before)

    def test_other_systems_are_as_they_were(self):
        before = os.replace, os.rename, os.unlink, os.rmdir
        with patch.object(toolpaths, "WINDOWS", False), toolpaths.patient_files():
            self.assertEqual((os.replace, os.rename, os.unlink, os.rmdir), before)
            toolpaths.writable(self.file("map", mode=0o444))
        self.assertFalse((self.root / "map").stat().st_mode & 0o200)

    def test_a_shared_file_that_is_there_needs_no_wait(self):
        with Windows(tries=1000) as system, toolpaths.patient_files():
            system.held.add("shared")
            toolpaths.replace_shared(self.file("made"), self.file("shared"))
            self.assertEqual((system.refused, system.slept), (1, []))
        self.assertFalse((self.root / "made").exists())

    def test_a_shared_file_that_is_not_there_yet_waits_as_long_as_any(self):
        for patient in (toolpaths.patient_files, contextlib.nullcontext):
            with Windows(tries=59) as system, patient():
                system.held.add("made")
                toolpaths.replace_shared(self.file("made", b"made"), self.root / "shared")
            self.assertEqual((self.root / "shared").read_bytes(), b"made")
            (self.root / "shared").unlink()


if __name__ == "__main__":
    unittest.main()
