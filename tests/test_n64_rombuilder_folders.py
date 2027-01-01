"""The folders that the ROM Builder writes in: Halo 64 Online's, where files of
the player's may lie, the work folder, where a killed build leaves its files,
and the room on their disks. Without a conversion (test_n64_rombuilder_pc.py's
builder)."""

import contextlib
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tests import test_n64_rombuilder_pc as pc
from tests.test_n64_toolpaths import Windows
from tools.n64 import rombuilder as rb

ROM = "halo-online.z64"
KIT = {"play-sc64.bat": b"start", "README.txt": b"how", "link/halo64-link": b"the Link", "link/licenses/a.txt": b"terms",
       "sc64/sc64_bridge.py": b"the bridge"}


def write(folder, files):
    for name, data in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def read(folder):
    """{name: bytes} of all files; a link's is where it leads"""
    return {path.relative_to(folder).as_posix(): os.readlink(path).encode() if path.is_symlink() else path.read_bytes()
            for path in folder.rglob("*") if path.is_symlink() or path.is_file()}


class FolderTests(unittest.TestCase):
    def setUp(self):
        pc.BuilderTests.setUp(self)
        self.template, self.out, self.work = self.root / "kit", self.root / "out", self.root / "work"
        write(self.template, KIT)
        patch.object(rb, "online_kit_folder", lambda: self.template).start()
        self.kit = self.out / "Halo64Online"

    def link(self, link, target, folder=False):
        try:
            link.symlink_to(target, folder)
        except OSError as error:  # (Windows, without the right to make links)
            self.skipTest(f"links: {error}")
        if not link.is_symlink():  # (Wine says yes and makes none)
            self.skipTest("no links")

    def build(self, cartridges=("online",), **more):
        self.log = []
        builder = pc.RecordingBuilder(self.xbox, self.out, cartridges, work=self.work, jobs=1, log=self.log.append, **more)
        self.made = builder.run()
        return builder

    # ---------- Halo 64 Online's folder

    def whole(self, kit=KIT):
        """what the folder holds after a build, without the list"""
        return {**kit, **{f"maps/{name}.map": (self.xbox / f"{name}.map").read_bytes() for name in ["ui", *pc.BASE]},
                ROM: (self.out / ROM).read_bytes()}

    def there(self):
        files = read(self.kit)
        files.pop(rb.KIT_LIST)
        return files

    def test_the_first_kit(self):
        builder = self.build()
        self.assertEqual((self.there(), builder.notes), (self.whole(), []))
        self.assertEqual(sorted(rb.kit_list(self.kit)), sorted([*self.whole(), rb.KIT_COPY]))
        self.assertIn(self.kit, self.made)

    def test_a_kit_with_a_list_leaves_all_other_files(self):
        self.build()
        mine = {"maps/deathisland.map": b"mine", "link/notes.txt": b"mine", "sc64/old/a.log": b"mine", "x.txt": b"mine"}
        write(self.kit, {**mine, "data/link.log": b"a log"})
        # (the next kit: a file less, a file more, one changed)
        (self.template / "link/licenses/a.txt").unlink()
        kit = {**{name: data for name, data in KIT.items() if "licenses" not in name}, "link/b.txt": b"new", "README.txt": b"how 2"}
        write(self.template, kit)
        pc.cache(self.xbox / "bloodgulch.map", salt=9)
        builder = self.build()
        self.assertEqual(self.there(), {**self.whole(kit), **mine, "data/link.log": b"a log"})
        self.assertFalse((self.kit / "link/licenses").exists())
        self.assertEqual(sorted(rb.kit_list(self.kit)), sorted([*self.whole(kit), rb.KIT_COPY]))
        self.assertEqual(builder.notes, ["Halo64Online also holds 4 files that the builder did not write: link/notes.txt, "
                                         "maps/deathisland.map, sc64/old/a.log, x.txt. They stay there"])

    def test_a_folder_that_still_holds_files_is_not_waited_for(self):
        write(self.template, {"old.bat": b"old", "link/old/a.txt": b"old"})
        self.build()
        for name in ("old.bat", "link/old/a.txt"):
            (self.template / name).unlink()
        with Windows(tries=10 ** 6) as system:
            self.build()
        self.assertEqual((self.there(), system.slept, (self.kit / "link/old").exists()), (self.whole(), [], False))

    def test_a_kit_gets_the_new_rom_when_the_old_one_is_open(self):
        write(self.out, {ROM: b"old"})
        # (the stand-in goes by names, and the kit's ROM has the same one: closed after the builder gave up)
        with Windows(tries=62) as system:
            system.held.add(ROM)
            builder = self.build()
        self.assertEqual((self.out / ROM).read_bytes(), b"old")
        new = (self.out / "halo-online (2).z64").read_bytes()
        self.assertNotEqual(new, b"old")
        self.assertEqual((self.there(), builder.beside), ({**self.whole(), ROM: new}, {ROM: self.out / "halo-online (2).z64"}))

    def test_a_kit_without_a_list_goes_by_the_names(self):
        write(self.kit, {**dict.fromkeys(self.names(), b"old"), "link/older.txt": b"?"})
        builder = self.build()
        self.assertEqual(self.there(), {**self.whole(), "link/older.txt": b"?"})
        self.assertEqual(builder.notes, ["Halo64Online also holds 1 file that the builder did not write: link/older.txt. "
                                         "It stays there"])

    def names(self):
        return [*KIT, ROM, *(f"maps/{name}.map" for name in ["ui", *pc.BASE])]

    def test_many_files_that_stay_are_one_short_line(self):
        self.build()
        write(self.kit, {f"maps/{n}.txt": b"mine" for n in range(9)})
        note, = self.build().notes
        self.assertIn("9 files that the builder did not write: maps/0.txt, ", note)
        self.assertTrue(note.endswith("maps/5.txt and 3 more. They stay there"), note)

    def test_a_players_file_with_a_name_that_the_kit_needs_now(self):
        self.build()
        write(self.kit, {"link/b.txt": b"mine", "link/b (2).txt": b"mine too"})
        write(self.template, {"link/b.txt": b"new"})
        self.build()
        self.assertEqual([(self.kit / f"link/{name}.txt").read_bytes() for name in ("b", "b (2)", "b (3)")],
                         [b"new", b"mine too", b"mine"])

    def test_a_list_that_leads_out_of_the_folder(self):
        self.build()
        outside = self.out / "mine.txt"
        write(self.out, {"mine.txt": b"mine", "far/mine.txt": b"mine"})
        with (self.kit / rb.KIT_LIST).open("a") as stream:
            for name in ("../mine.txt", "link/../../mine.txt", str(outside), "", ".", "link", "link\\..\\..\\mine.txt"):
                stream.write(name + "\n")
            stream.write("C:x.txt\n")
        self.assertEqual(sorted(rb.kit_list(self.kit)), sorted([*self.names(), rb.KIT_COPY, "link"]))
        self.build()
        self.assertEqual((outside.read_bytes(), self.there()), (b"mine", self.whole()))

    def test_a_list_that_is_not_ours_is_none(self):
        self.build()
        write(self.kit, {"x.txt": b"mine", rb.KIT_LIST: b"x.txt\n", rb.KIT_COPY: b"mine too"})
        self.build()
        self.assertEqual(self.there(), {**self.whole(), "x.txt": b"mine", "kit-files (2).txt": b"x.txt\n",
                                        "kit-copy (2).tmp": b"mine too"})

    def test_a_folder_that_is_a_link_stops_before_the_build(self):
        far = self.root / "far"
        write(far, {"ui.map": b"mine", "bloodgulch.map": b"mine"})
        self.kit.mkdir(parents=True)
        self.link(self.kit / "maps", far, True)
        with self.assertRaisesRegex(rb.BuildError, r"maps is in the way of Halo 64 Online's files. Rename it"):
            self.build()
        self.assertEqual((read(far), self.log), ({"ui.map": b"mine", "bloodgulch.map": b"mine"}, []))

    def test_an_old_file_behind_a_link_stays(self):
        write(self.template, {"link/lib32/libc.so": b"old"})
        self.build()
        shutil.rmtree(self.template / "link/lib32")
        shutil.rmtree(self.kit / "link/lib32")
        write(self.root / "far", {"libc.so": b"mine"})
        self.link(self.kit / "link/lib32", self.root / "far", True)
        self.build()
        self.assertEqual(read(self.root / "far"), {"libc.so": b"mine"})

    def test_a_link_with_a_files_name_is_replaced_not_followed(self):
        self.build()
        write(self.out, {"mine.txt": b"mine"})
        (self.kit / "README.txt").unlink()
        self.link(self.kit / "README.txt", self.out / "mine.txt")
        (self.kit / "maps/ui.map").unlink()
        self.link(self.kit / "maps/ui.map", self.out / "gone.map")
        # (one to a file that is the same today)
        (self.kit / "maps/bloodgulch.map").unlink()
        self.link(self.kit / "maps/bloodgulch.map", self.xbox / "bloodgulch.map")
        self.build()
        self.assertEqual(((self.out / "mine.txt").read_bytes(), self.there()), (b"mine", self.whole()))
        self.assertFalse([path for path in self.kit.rglob("*") if path.is_symlink()])

    def test_a_folder_or_a_file_in_the_way(self):
        for name in ("README.txt/a.txt", "maps/ui.map/a.txt", f"{rb.KIT_LIST}/a.txt", f"{rb.KIT_COPY}/a.txt"):
            with self.subTest(name):
                write(self.kit, {name: b"mine"})
                with self.assertRaisesRegex(rb.BuildError, f"{Path(name).parent.name} is in the way"):
                    self.build()
                shutil.rmtree((self.kit / name).parent)
        write(self.kit, {"link": b"mine"})
        with self.assertRaisesRegex(rb.BuildError, "link is in the way"):
            self.build()
        self.assertEqual(read(self.kit), {"link": b"mine"})

    def test_a_kit_that_is_cut_off_leaves_no_file_without_a_name(self):
        self.build()
        write(self.template, {"link/b.txt": b"new", "sc64/c.txt": b"new"})
        copy, copied = shutil.copy2, []

        def full(source, target):
            if self.kit in Path(target).parents:
                copied.append(target)
                if len(copied) == 2:
                    Path(target).write_bytes(b"a part")
                    raise OSError(28, "No space left on device")
            return copy(source, target)

        with patch.object(rb.shutil, "copy2", full), self.assertRaisesRegex(rb.BuildError, "No space left"):
            self.build()
        self.assertEqual(set(self.there()) - set(rb.kit_list(self.kit)), set())
        self.assertNotIn(b"a part", self.there().values())
        # (the next build has another kit again: both new files go, as the builder's)
        (self.template / "link/b.txt").unlink()
        (self.template / "sc64/c.txt").unlink()
        self.assertEqual((self.build().notes, self.there()), ([], self.whole()))

    def test_a_read_only_kit_is_written_as_files_that_can_be_replaced(self):
        (self.template / "README.txt").chmod(0o444)
        with patch.object(rb.toolpaths, "WINDOWS", True):
            self.build()
        self.assertTrue((self.kit / "README.txt").stat().st_mode & 0o200)

    def test_a_full_disk_leaves_the_earlier_file_whole(self):
        self.build()
        write(self.template, {"README.txt": b"how 2"})

        def full(source, target):
            Path(target).write_bytes(b"a part")
            raise OSError(28, "No space left on device")

        with patch.object(rb.shutil, "copy2", full), self.assertRaisesRegex(rb.BuildError, "No space left"):
            self.build()
        self.assertEqual(self.there()["README.txt"], KIT["README.txt"])
        self.assertFalse((self.kit / rb.KIT_COPY).exists())
        with patch.object(Path, "write_text", lambda path, *_, **__: full(None, path)), \
                self.assertRaisesRegex(rb.BuildError, "No space left"):
            self.build()
        self.assertEqual((sorted(self.there()), rb.kit_list(self.kit) is None), (sorted(self.whole()), False))
        # (killed in the middle of a copy: the list has its name, so it goes)
        write(self.kit, {rb.KIT_COPY: b"a part"})
        self.assertEqual((self.build().notes, self.there()), ([], self.whole({**KIT, "README.txt": b"how 2"})))

    def test_two_builds_do_not_write_the_kit_at_once(self):
        """(they share the name of the copy that is not finished)"""
        copy, held = shutil.copy2, []

        def look(source, target):
            if self.kit in Path(target).parents:
                door = rb.hold(self.work / "kit.lock")
                held.append(door is None)
                if door:
                    door.close()
            return copy(source, target)

        with patch.object(rb.shutil, "copy2", look):
            self.build()
        self.assertEqual(set(held), {True})
        with rb.hold(self.work / "kit.lock") as door:
            self.assertTrue(door)

    def test_an_old_file_that_cannot_be_removed_goes_the_next_time(self):
        write(self.template, {"link/old.exe": b"runs"})
        self.build()
        (self.template / "link/old.exe").unlink()
        unlink = Path.unlink

        def in_use(path, **more):
            if path.name == "old.exe":
                raise PermissionError(13, "in use")
            return unlink(path, **more)

        with patch.object(Path, "unlink", in_use), self.assertRaisesRegex(rb.BuildError, "in use"):
            self.build()
        self.assertEqual((self.build().notes, self.there()), ([], self.whole()))

    @unittest.skipUnless(os.name == "nt", "only Windows keeps a file that is open")
    def test_a_file_in_use_stops_before_the_build(self):
        self.build()
        with (self.kit / "link/halo64-link").open("rb"), self.assertRaisesRegex(rb.BuildError, "Close Halo 64 Online"):
            self.build()
        self.assertEqual(self.there(), self.whole())

    # ---------- the work folder

    def left(self, name="inputs-abcdefgh", mark=True, days=0.0, receipts=True):
        """the folder of a build that was killed"""
        folder = self.work / name
        write(folder, {"xbox/ui.map": b"copy", **({rb.INPUTS_MARK: b""} if mark else {})})
        if receipts:
            (self.work / "receipts" / name).mkdir(parents=True)
        for path in (*folder.rglob("*"), folder):
            os.utime(path, (time.time() - days * 86400,) * 2)
        return folder

    def stages(self):
        return sorted(path.name for path in self.work.glob("inputs-*"))

    def test_a_killed_builds_folder_goes_at_the_next_start(self):
        self.left()
        self.build(["multiplayer"])
        self.assertEqual(self.stages(), [])
        self.assertIn("removing inputs-abcdefgh: the work files of an earlier build that was cut off", self.log)

    def test_only_old_folders_of_a_builder_without_the_mark_go(self):
        self.left("inputs-old", mark=False, days=2.1)
        self.left("inputs-young", mark=False, days=1.9)
        self.left("inputs-mine", mark=False, days=99, receipts=False)
        for name, days in (("inputs-empty", 2.1), ("inputs-new", 1.9)):
            (self.work / name).mkdir()
            os.utime(self.work / name, (time.time() - days * 86400,) * 2)
        working = self.left("inputs-working", mark=False, days=99)
        (working / "xbox/new.map").write_bytes(b"just now")
        write(self.work, {"inputs-file": b"mine", "other/ui.map": b"mine"})
        self.build(["multiplayer"])
        self.assertEqual(self.stages(), ["inputs-file", "inputs-mine", "inputs-new", "inputs-working", "inputs-young"])
        self.assertTrue((self.work / "other/ui.map").is_file())

    def test_a_link_to_a_folder_is_not_followed(self):
        far = self.root / "far"
        write(far, {"ui.map": b"mine", rb.INPUTS_MARK: b""})
        self.work.mkdir()
        self.link(self.work / "inputs-link", far, True)
        self.build(["multiplayer"])
        self.assertEqual((sorted(read(far)), self.stages()), ([rb.INPUTS_MARK, "ui.map"], ["inputs-link"]))
        self.assertFalse([line for line in self.log if "inputs-link" in line])

    @contextlib.contextmanager
    def other_builder(self):
        """a build of another process that waits in the middle: (the process, its folder)"""
        script = ("import sys, time\nfrom pathlib import Path\nfrom tools.n64 import rombuilder as rb\n"
                  "class Waiting(rb.RomBuilder):\n    def check(self): pass\n"
                  "    def provide_maps(self):\n        (self.input_stage / 'ui.map').write_bytes(b'copy')\n"
                  "        print(self.input_stage.name, flush=True)\n        time.sleep(60)\n"
                  "rb.port_config = lambda: {'maps': [], 'campaign': {'maps': []}}\n"
                  "Waiting(*sys.argv[1:3], ['multiplayer'], work=sys.argv[3], jobs=1, log=lambda text: None).run()\n")
        process = subprocess.Popen([sys.executable, "-B", "-c", script, str(self.xbox), str(self.root / "out2"), str(self.work)],
                                   cwd=rb.REPO, stdout=subprocess.PIPE, text=True)
        try:
            yield process, process.stdout.readline().strip()
        finally:
            process.kill()
            process.wait()
            process.stdout.close()

    def test_the_folder_of_a_build_that_runs_stays_until_it_is_killed(self):
        with self.other_builder() as (process, name):
            self.assertTrue(name.startswith("inputs-"), name)
            self.build(["multiplayer"])
            self.assertEqual((process.poll(), self.stages()), (None, [name]))
            self.assertEqual((self.work / name / "ui.map").read_bytes(), b"copy")
            process.kill()
            process.wait()
            self.build(["multiplayer"])
            self.assertEqual(self.stages(), [])

    def test_two_builds_of_one_program(self):
        builder = pc.RecordingBuilder(self.xbox, self.out, ["multiplayer"], work=self.work, jobs=1, log=lambda text: None)
        provide = builder.provide_maps
        during = []

        def and_another():
            maps = provide()
            pc.RecordingBuilder(self.xbox, self.root / "out2", ["multiplayer"], work=self.work, jobs=1, log=lambda text: None).run()
            during.append(sorted(read(maps)))
            return maps

        builder.provide_maps = and_another
        builder.run()
        self.assertEqual((during, self.stages()), ([sorted(f"{name}.map" for name in ["ui", "a30", *pc.BASE])], []))

    def test_where_files_cannot_be_locked_nothing_goes(self):
        self.left()
        self.left("inputs-older", mark=False, days=99)
        with patch.object(rb, "hold", lambda path, wait=False: None):
            self.build(["multiplayer"])
        self.assertEqual(self.stages(), ["inputs-abcdefgh", "inputs-older"])

    def test_a_failed_build_leaves_nothing(self):
        with patch.object(pc.RecordingBuilder, "provide_maps", side_effect=OSError("full")), self.assertRaises(rb.BuildError):
            self.build(["multiplayer"])
        self.assertEqual(self.stages(), [])

    # ---------- the room

    def room(self, free, cartridges, other_disk=False, **more):
        """what the builder says with so many GB free (work, output)"""
        def disk_of(folder):
            output = other_disk and self.out in (folder, *Path(folder).parents)
            return int(output), int(free[output] * (1 << 30))
        builder = pc.RecordingBuilder(self.xbox, self.out, cartridges, work=self.work, jobs=1, log=lambda text: None, **more)
        with patch.object(rb, "disk_of", disk_of):
            return builder.short_of_room()

    def test_enough_room_says_nothing(self):
        self.assertEqual(self.room([50], list(rb.CARTRIDGES)), "")

    def test_too_little_room_names_each_cartridge(self):
        maps = {name: 1 << 30 for name in ("ui", "a30", *pc.BASE)}
        with patch.object(rb.MapSource, "size", lambda source, name: maps[name]):
            words = self.room([16.5], ["multiplayer", "campaign", "online"])
            self.assertEqual(self.room([32], ["multiplayer", "campaign", "online"]), "")
        self.assertRegex(words, r"^The disk may be too full: the build needs about 29\.\d GB in .*work \(Halo's maps 15.0 GB, "
                         r"Multiplayer 0\.\d GB, Campaign 0\.\d GB, Online 0\.1 GB, the finished ROMs 14\.\d GB\), and 16\.5 GB are "
                         r"free there\.$")

    def test_a_look_at_the_room_removes_nothing_and_counts_what_will_go(self):
        self.left("inputs-old", mark=False, days=99)
        folder = self.left()
        with (folder / "xbox/ui.map").open("r+b") as stream:
            stream.truncate(700 << 20)
        self.assertEqual(self.room([0], ["multiplayer"]), "")
        self.assertEqual(self.stages(), ["inputs-abcdefgh", "inputs-old"])
        with rb.hold(folder / rb.INPUTS_MARK):
            self.assertIn("0.0 GB are free there", self.room([0], ["multiplayer"]))
        # (nor does it wait for a builder that is removing them)
        with rb.hold(self.work / "inputs.lock"):
            self.assertIn("0.0 GB are free there", self.room([0], ["multiplayer"]))

    def test_two_disks_are_two_sentences(self):
        words = self.room([0, 0.01], ["multiplayer"], other_disk=True)
        self.assertRegex(words, r"^The disk may be too full: .*work \(Halo's maps 0.0 GB, Multiplayer 0\.\d GB\), and 0.0 GB are free "
                         r"there\. The disk may be too full: .*out \(halo-n64.z64 0.1 GB\), and 0.0 GB are free there\.$")
        self.assertNotIn(str(self.work) + " (", self.room([50, 0.01], ["multiplayer"], other_disk=True))

    def test_the_pc_and_custom_maps_count(self):
        sizes = {**{name: 1 << 30 for name in pc.PC_MAPS}, "ui": 1 << 20, "bitmaps": 3 << 30, "sounds": 2 << 30}
        for name in ("bitmaps", "sounds"):
            (self.pc / f"{name}.map").write_bytes(b"x")
        with patch("tools.n64.pc_input.PCMapSource.size", lambda source, name: sizes[name]):
            self.assertIn("Halo PC's maps 35.0 GB", self.room([0], ["pc_expansion"], pc_source=self.pc))
            self.assertIn("Halo PC's maps 35.0 GB", self.room([0], ["sd_maps"], pc_source=self.pc))
            custom = self.root / "a.map"
            with custom.open("wb") as stream:
                stream.truncate(1 << 30)
            words = self.room([0], ["custom"], pc_source=self.pc, custom_maps=[custom])
        self.assertRegex(words, r"Custom Edition 13\.\d GB")
        self.assertNotIn("Halo PC's maps", words)
        # (data that is not Halo PC's is the build's to tell)
        self.assertIn("Custom Edition 4.", self.room([0], ["custom"], pc_source=self.root / "none", custom_maps=[custom]))

    def test_a_full_disk_is_told_and_does_not_stop_the_build(self):
        with patch.object(rb, "disk_of", lambda folder: (1, 1 << 20)):
            self.build(["multiplayer"])
        self.assertTrue((self.out / "halo-n64.z64").is_file())
        said, = [line for line in self.log if line.startswith("The disk may be too full")]
        self.assertLess(self.log.index(said), len(self.log) - 1)

    def test_a_disk_that_does_not_tell_its_room_stops_no_build(self):
        with patch.object(rb.shutil, "disk_usage", side_effect=OSError(1, "Incorrect function")):
            self.build(["multiplayer"])
        self.assertTrue((self.out / "halo-n64.z64").is_file())

    def test_the_look_at_the_room_comes_before_the_builds_own_folder(self):
        """(a lock on NFS opens when its own process looks at the file)"""
        seen, short = [], rb.RomBuilder.short_of_room
        with patch.object(pc.RecordingBuilder, "short_of_room", lambda builder: seen.append(self.stages()) or short(builder)):
            self.build(["multiplayer"])
        self.assertEqual(seen, [[]])

    def test_the_room_of_a_folder_that_is_not_there_yet(self):
        self.assertEqual(rb.disk_of(self.root / "a/b/c")[0], self.root.stat().st_dev)
        self.assertGreater(rb.disk_of(self.root / "a/b/c")[1], 0)


if __name__ == "__main__":
    unittest.main()
