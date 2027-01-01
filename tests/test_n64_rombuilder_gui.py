"""The ROM Builder's window, step 3: the ROMs saved on this computer, on an
SD card or both, with a folder played as a card (test_n64_sd_card.py) and a
builder that only writes files. Needs Tk and a display (else skipped):

    xvfb-run python3 -m unittest tests.test_n64_rombuilder_gui
"""

import gc
import io
import os
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_n64_sd_card import A, B, C, D, CardTest, pack, rom
from tools.n64 import rombuilder as rb
from tools.n64 import sd_card as sd


class WindowTests(CardTest):
    def setUp(self):
        try:
            import tkinter as tk
        except ImportError as error:  # (no Tk here)
            self.skipTest(f"tkinter: {error}")
        from tools.n64 import rombuilder_gui as gui
        self.gui, self.app, self.boxes = gui, None, []
        try:
            self.root_window = gui.TkinterDnD.Tk() if gui.TkinterDnD is not None else tk.Tk()
        except tk.TclError as error:  # (no display)
            self.skipTest(f"Tk: {error}")
        self.addCleanup(self.close)
        super().setUp()
        self.settings, self.volumes, self.asked, self.answer, self.folder = {}, [], [], True, ""
        self.calls, self.boxes, self.words, self.work = [], [], [], self.root / "work"
        self.looked, self.short = [], ""
        self.act = lambda box: box.close(False)
        test = self

        class Builder:
            """the ROMs without a build"""
            def __init__(self, source, output, cartridges, **more):
                self.call = (output, list(cartridges), more)
                self.output, self.notes, self.source = Path(output), [], io.BytesIO()
                self.beside = dict(test.beside)

            not_for_card = rb.RomBuilder.not_for_card

            def short_of_room(self):
                test.looked.append(self.call)
                if isinstance(test.short, Exception):
                    raise test.short
                return test.short

            def run(self):
                test.calls.append(self.call)
                if test.fault:
                    raise rb.BuildError(test.fault)
                test.write(self.output, test.new())
                return [self.output / name for name in test.new() if name.endswith(".z64")]

        class Box(gui.OldFiles):
            def answer(self):
                test.boxes.append(self)
                test.words.append(self.delete_button.cget("text"))
                self.box.after(60, lambda: test.act(self))
                return super().answer()

        def said(kind):
            def one(title, text, **more):
                test.asked.append((kind, text))
                test.default = more.get("default")
                return test.answer
            return one

        self.fault, self.beside = "", {}
        for name, value in (("RomBuilder", Builder), ("OldFiles", Box), ("load_settings", lambda: dict(self.settings)),
                            ("save_settings", self.settings.update), ("payload_root", lambda: None),
                            ("default_work_folder", lambda: self.work)):
            self.patch(gui, name, value)
        self.patch(sd, "default_work_folder", lambda: self.work)
        self.patch(sd, "cards", lambda: list(self.volumes))
        self.patch(gui.filedialog, "askdirectory", lambda **more: str(self.folder))
        for name in ("showinfo", "showwarning", "showerror", "askyesno"):
            self.patch(gui.messagebox, name, said(name))
        self.start()

    def patch(self, where, name, value):
        changed = patch.object(where, name, value)
        changed.start()
        self.addCleanup(changed.stop)

    def no_timers(self):
        for after in self.root_window.tk.splitlist(self.root_window.tk.call("after", "info")):
            self.root_window.after_cancel(after)

    def close(self):
        if self.root_window is not None:
            self.no_timers()
            self.root_window.destroy()
            self.root_window = self.app = None
            self.boxes = []
            # (Tk's variables may only go on this thread, not whenever a later test's thread tidies up)
            gc.collect()

    def start(self, **ticks):
        """the program started (again)"""
        for child in self.root_window.winfo_children():
            child.destroy()
        self.no_timers()
        self.app = app = self.gui.App(self.root_window)
        app.source = "Halo.iso"
        app.output.set(str(self.root / "out"))
        for key, var in app.choice.items():
            var.set(ticks.get(key, key in ("multiplayer", "sd_maps")))
        app.toggle_pc_inputs()
        self.pump()

    def pump(self, until=lambda: True, seconds=20):
        end = time.time() + seconds
        while True:
            self.root_window.update()
            if until():
                return
            self.assertLess(time.time(), end, "it takes too long")
            time.sleep(0.005)

    def done(self):
        """the build or the copy, with its questions, to its end"""
        self.pump(lambda: not self.app.busy() and self.app.messages.empty() and str(self.app.cancel_button.cget("state")) == "disabled")
        self.pump()
        return self.app.step.cget("text")

    def put_in(self, chosen=True):
        """the card is in, and chosen in the list"""
        self.volumes = [sd.Volume(self.top, "HALO", "exfat", "1")]
        self.app.on_card.set(True)
        self.app.card_ticked()
        if chosen:
            self.app.card_list.current(0)
            self.app.card_chosen()
            self.pump(lambda: self.app.card_seen is not None)

    def only_card(self):
        self.app.on_computer.set(False)
        self.app.show_places()

    def shown(self):
        """step 3's inputs that show"""
        app = self.app
        parts = {"folder": app.computer_panel, "card": app.card_panel, "check": app.check_button, "ROMs in": app.card_folders["card_roms"][1][1],
                 "Maps in": app.card_folders["card_maps"][1][1]}
        self.root_window.update()
        return {name for name, part in parts.items() if part.winfo_viewable()}

    def off(self):
        """why the build is off, or "": it is on"""
        off = str(self.app.build_button.cget("state")) == "disabled"
        self.assertEqual(off, bool(self.app.off))
        if off:
            self.assertEqual(self.app.step.cget("text"), self.app.off)
        return self.app.off

    # ---------- what shows

    def test_an_input_shows_only_when_it_is_needed(self):
        app = self.app
        self.assertEqual((self.shown(), self.off(), app.step.cget("text")), ({"folder"}, "", self.gui.FIRST_STEP))
        app.on_computer.set(False)
        app.show_places()
        self.assertEqual(self.shown(), set())
        self.assertIn("Tick where to save the ROMs", self.off())
        app.on_card.set(True)
        app.card_ticked()
        self.assertEqual((self.shown(), app.card_name.get()), ({"card"}, "Put the card in"))
        self.assertEqual(self.off(), "Put the card in, or untick \"On an SD card\".")
        self.put_in(chosen=False)
        self.assertEqual((self.shown(), app.card_name.get()), ({"card"}, "Choose your card"))
        self.assertEqual(self.off(), "Choose your card, or untick \"On an SD card\".")
        self.put_in()
        self.assertEqual((self.shown(), self.off()), ({"card", "check", "ROMs in", "Maps in"}, ""))
        self.assertEqual(app.step.cget("text"), self.gui.FIRST_STEP)
        app.choice["sd_maps"].set(False)
        app.toggle_pc_inputs()
        self.assertEqual((self.shown(), self.off()), ({"card", "check", "ROMs in"}, ""))
        app.choice["online"].set(True)
        app.toggle_pc_inputs()
        self.assertIn("The Online cartridge needs \"On this computer\"", self.off())
        app.on_computer.set(True)
        app.show_places()
        self.assertEqual((self.shown(), self.off()), ({"folder", "card", "check", "ROMs in"}, ""))
        app.on_card.set(False)
        app.card_ticked()
        self.assertEqual((self.shown(), self.off()), ({"folder"}, ""))

    def test_a_card_put_in_shows_by_itself(self):
        self.app.on_card.set(True)
        self.app.card_ticked()
        self.volumes = [sd.Volume(self.top, "HALO", "exfat", "1")]
        self.app.watch_cards()
        self.assertEqual(self.app.card_name.get(), "Choose your card")
        self.assertIn("HALO", self.app.card_list.cget("values")[0])

    def test_a_folder_on_the_card_chosen_as_the_card(self):
        """the card itself is taken, and that folder for the ROMs; the maps stay at its top"""
        (self.top / "ROMs" / "Ports").mkdir(parents=True)
        volume = sd.Volume(self.top, "HALO", "exfat", "1")
        self.patch(sd, "volume_at", lambda folder, mark=True: volume if Path(folder) == self.top else None)
        self.patch(sd, "disk_of", lambda folder: self.top)
        app, self.folder = self.app, self.top / "ROMs" / "Ports"
        app.on_card.set(True)
        app.card_ticked()
        self.assertEqual(list(app.card_list.cget("values"))[-1], self.gui.OTHER_FOLDER)
        app.card_list.current(len(app.card_list.cget("values")) - 1)
        app.card_chosen()
        self.pump(lambda: app.card_seen is not None)
        self.assertEqual((app.card_top, app.card_name.get()), (self.top, volume.label()))
        self.assertEqual([app.card_folders[key][0].get() for key in ("card_roms", "card_maps")], [str(self.folder), str(self.top / "HALO64")])
        app.build()
        self.assertIn("Your card is ready", self.done())
        self.assertEqual(self.there(), {"ROMs/Ports/" * name.endswith(".z64") + name: data for name, data in self.new().items()})

    def test_the_ticks_are_remembered_and_the_card_is_not(self):
        self.put_in()
        self.only_card()
        self.app.card_folders["card_maps"][0].set(str(self.top / "Games" / "HALO64"))
        self.app.remember()
        self.assertEqual({key: self.settings[key] for key in ("on_computer", "on_card", "card_roms", "card_maps")},
                         {"on_computer": False, "on_card": True, "card_roms": "", "card_maps": "Games/HALO64"})
        self.assertNotIn(str(self.top), str(self.settings))
        self.volumes = []
        self.start()
        self.assertEqual((self.shown(), self.app.card_name.get()), ({"card"}, "Put the card in"))
        self.put_in()
        self.assertEqual(self.app.card_folders["card_maps"][0].get(), str(self.top / "Games" / "HALO64"))

    def test_an_error_that_nobody_expects_ends_the_work(self):
        self.put_in()
        with patch.object(sd.Card, "check_writable", side_effect=RuntimeError("?")):
            self.app.build()
            self.assertIn("RuntimeError", self.done())
        self.assertEqual((self.off(), self.calls), ("", []))

    def test_a_full_card_is_told_before_the_build(self):
        self.put_in()
        with patch.object(sd, "disk_sizes", return_value=(1 << 30, 100 << 20)):
            self.app.build()
            self.assertIn("The card has 100.0 MB free. The new files need up to", self.done())
        self.assertEqual(self.calls, [])

    def test_the_computers_folder_is_on_the_card(self):
        self.put_in()
        self.app.output.set(str(self.top / "ROMs"))
        self.app.build()
        self.assertIn("is on the card", self.done())
        self.assertEqual((self.calls, self.there()), ([], {}))
        self.only_card()
        self.app.build()
        self.assertIn("Your card is ready", self.done())

    def test_a_folder_that_is_not_on_the_card(self):
        self.put_in()
        self.app.card_folders["card_maps"][0].set(str(self.root / "made"))
        self.app.look_at_card()
        self.pump(lambda: "✖" in self.app.card_state.cget("text"))
        self.app.build()
        self.done()
        self.assertEqual((self.calls, self.there()), ([], {}))

    # ---------- builds

    def test_without_a_card_as_before(self):
        self.app.build()
        self.assertIn("Your ROMs are ready", self.done())
        ((output, cartridges, more),) = self.calls
        self.assertEqual((output, cartridges), (str(self.root / "out"), ["multiplayer", "sd_maps"]))
        self.assertEqual(set(more), {"log", "progress", "cancel", "pc_source", "custom_maps", "ce_tools"})
        self.assertEqual((self.there(), self.asked), ({}, []))
        self.assertFalse(self.work.exists())

    def test_a_disk_that_may_be_too_full_is_a_question(self):
        self.short, self.answer = "The disk may be too full: 3 GB", False
        self.app.build()
        self.assertEqual((self.app.busy(), self.calls), (False, []))
        (kind, text), = self.asked
        self.assertEqual((kind, text.split("\n\n")[0], self.default), ("askyesno", self.short, "no"))
        ((output, cartridges, more),) = self.looked
        self.assertEqual((output, cartridges, more["custom_maps"]), (str(self.root / "out"), ["multiplayer", "sd_maps"], None))
        # (for a card alone the ROMs wait in the work folder)
        self.answer = True
        self.put_in()
        self.only_card()
        self.app.build()
        self.assertIn("Your card is ready", self.done())
        self.assertEqual((len(self.calls), self.looked[-1][0]), (1, self.work))
        # (what is wrong with the maps is told by the build)
        self.short, self.asked = rb.BuildError("no maps"), []
        self.app.build()
        self.done()
        self.assertEqual((len(self.calls), self.asked), (2, []))

    def test_both_places(self):
        self.write(self.top, self.own)
        self.put_in()
        self.app.build()
        self.assertIn("Your card is ready", self.done())
        self.assertEqual(self.there(), {**self.own, **self.new()})
        self.assertTrue((self.root / "out" / "halo-sd.z64").is_file())
        self.assertEqual(self.calls[0][2]["maps_folder"], "HALO64")
        self.assertEqual((sd.kept_builds(), self.asked, self.boxes), ([], [], []))

    def test_the_card_alone(self):
        self.put_in()
        self.only_card()
        self.app.build()
        self.assertIn("Your card is ready", self.done())
        self.assertEqual(self.there(), self.new())
        self.assertFalse((self.root / "out").exists())
        self.assertEqual(list(self.work.glob("kept-*")), [])
        self.assertEqual(self.app.open_button.winfo_manager(), "")

    def test_a_build_that_fails_keeps_nothing(self):
        self.put_in()
        self.only_card()
        self.fault = "a map cannot be read"
        self.app.build()
        self.assertIn("The build failed", self.done())
        self.assertEqual((self.there(), list(self.work.glob("kept-*")), self.app.waiting), ({}, [], None))

    def test_an_old_rom_is_not_copied_to_the_card(self):
        """the emulator has halo-n64.z64 open: the new one is beside it, and the copy would take the old one"""
        self.put_in()
        self.beside = {"halo-n64.z64": self.root / "out" / "halo-n64 (2).z64"}
        self.app.build()
        said = self.done()
        self.assertIn("The ROMs are finished, but nothing was copied to the SD card: the copy would take the old halo-n64.z64.", said)
        self.assertIn("First give each new ROM its usual name. Then \"Check card…\" copies them.", said)
        self.assertEqual((self.there(), self.app.waiting, [kind for kind, _ in self.asked]), ({}, None, ["showerror"]))
        # (to the folder, where the player renames it)
        self.assertEqual(self.app.open_button.winfo_manager(), "grid")

    def copy_fails(self):
        """a build whose copy fails: the card is taken out before it"""
        self.put_in()
        run = self.gui.RomBuilder.run

        def pulled(builder):
            made = run(builder)
            self.top.rename(self.root / "pulled")
            return made
        with patch.object(self.gui.RomBuilder, "run", pulled):
            self.app.build()
            return self.done()

    def back(self):
        (self.root / "pulled").rename(self.top)

    def buttons(self):
        self.root_window.update()
        app = self.app
        return [b.cget("text") for b in (app.again_button, app.save_button, app.drop_button) if b.winfo_viewable()]

    def test_the_copy_fails_and_the_roms_are_saved_nowhere_else(self):
        """they stay, at the next start too; again, save, or give up"""
        self.only_card()
        text = self.copy_fails()
        self.assertIn("Not on the card: ", text)
        self.assertIn("The finished ROMs are kept until you copy or save them", text)
        self.assertEqual(self.buttons(), ["Try again", "Save on this computer…", "Delete them"])
        ((kept, roms),) = sd.kept_builds()
        self.assertEqual({p.relative_to(kept).as_posix() for p in kept.rglob("*.*")} - {sd.LIST}, set(self.new()))
        self.settings.update(on_computer=False, on_card=True)
        self.start()
        self.assertEqual(self.buttons(), ["Try again", "Save on this computer…", "Delete them"])
        # give up: only after a yes to the names
        self.answer = False
        self.app.drop_waiting()
        self.assertIn("Delete halo-n64.z64 and halo-sd.z64 with 2 map files?", self.asked[-1][1])
        self.assertTrue(kept.is_dir())
        # (nor does another build delete them without one)
        self.back()
        self.put_in()
        self.app.build()
        self.assertIn("halo-sd.z64", self.asked[-1][1])
        self.assertEqual((len(self.calls), kept.is_dir()), (1, True))
        # (nor with one, when the card then stops the build, or the player does at the question)
        self.answer = True
        self.write(self.top, {"halo-n64.z64": b"mine"})
        self.app.build()
        self.assertIn("is not a ROM of Halo 64", self.done())
        (self.top / "halo-n64.z64").unlink()
        self.write(self.top, {f"HALO64/{C}.h64": pack(C)})
        self.patch(self.gui.App, "roms", lambda app: (["halo-sd.z64", "halo-n64.z64"], [A, B]))
        self.act = lambda box: box.cancel_button.invoke()
        self.app.build()
        self.assertEqual(self.done(), "Stopped. Nothing was changed.")
        (self.top / "HALO64" / f"{C}.h64").unlink()
        self.assertEqual((len(self.calls), kept.is_dir(), self.buttons()),
                         (1, True, ["Try again", "Save on this computer…", "Delete them"]))
        # again
        self.app.check_card()
        self.assertIn("Your card is ready", self.done())
        self.assertEqual((self.there(), sd.kept_builds(), kept.exists(), self.buttons()), (self.new(), [], False, []))

    def test_the_kept_roms_saved_or_given_up(self):
        self.only_card()
        self.copy_fails()
        ((kept, _),) = sd.kept_builds()
        self.folder = self.root / "saved"
        self.app.save_waiting()
        self.assertIn("Your ROMs are saved in", self.done())
        self.assertEqual({p.relative_to(self.folder).as_posix(): p.read_bytes() for p in self.folder.rglob("*") if p.is_file()}, self.new())
        self.assertEqual((kept.exists(), self.buttons()), (False, []))
        # (nothing is built, or copied to a card, from "On this computer" where the ROMs of another build wait)
        other = sd.new_kept(self.work, ["halo-n64.z64", "halo-sd.z64"])
        self.write(other, self.new())
        there, calls = {p: p.read_bytes() for p in other.rglob("*") if p.is_file()}, len(self.calls)
        self.back()
        self.app.on_computer.set(True)
        self.app.choice["sd_maps"].set(False)
        self.app.output.set(str(other))
        for press in (self.app.build, self.app.check_card):
            self.asked.clear()
            press()
            self.assertIn("is a folder where finished ROMs wait", self.asked[-1][1])
        self.app.on_computer.set(False)
        self.app.check_card()
        self.assertIn("The card is good", self.done())
        self.assertEqual(({p: p.read_bytes() for p in other.rglob("*") if p.is_file()}, len(self.calls), self.there()), (there, calls, {}))
        self.app.choice["sd_maps"].set(True)
        sd.drop_kept(other)
        self.only_card()
        self.copy_fails()
        ((kept, _),) = sd.kept_builds()
        self.app.drop_waiting()
        self.assertEqual((kept.exists(), self.buttons(), self.app.waiting), (False, [], None))

    def test_only_the_roms_that_the_yes_was_for_go(self):
        """a build's last message can come when the next one has begun"""
        self.only_card()
        self.copy_fails()
        ((first, roms),) = sd.kept_builds()
        self.back()
        other = sd.new_kept(self.work, roms)
        self.write(other, self.new())
        sd.keep(other)
        self.app.build()
        self.app.wait_for_card(other, roms, True, "late")
        self.assertIn("Your card is ready", self.done())
        self.assertEqual(([folder for folder, _ in sd.kept_builds()], first.exists()), ([other], False))
        self.assertEqual((other / "halo-sd.z64").read_bytes(), self.new()["halo-sd.z64"])

    def test_the_copy_fails_and_the_roms_are_on_the_computer(self):
        text = self.copy_fails()
        self.assertIn("The ROMs are saved on this computer. \"Try again\" or \"Check card…\" copies them.", text)
        self.assertEqual((self.buttons(), sd.kept_builds()), (["Try again"], []))
        self.back()
        self.app.check_card()
        self.assertIn("Your card is ready", self.done())
        self.assertEqual(self.there(), self.new())
        self.assertTrue((self.root / "out" / "halo-sd.z64").is_file())

    # ---------- the question

    def old_files(self):
        old = {f"HALO64/{C}.h64": pack(C, "old"), f"HALO64/{D}.h64": pack(D, "old")[:90000], "HALO64/my copy.h64": pack(C)}
        self.write(self.top, {**self.own, **old, "halo-sd.z64": rom({A: "old", B: "old"})})
        # (a build with these two maps alone)
        self.patch(self.gui.App, "roms", lambda app: (["halo-sd.z64", "halo-n64.z64"], [A, B]))
        self.put_in()
        return old

    def test_return_keeps_and_the_button_deletes(self):
        old = self.old_files()

        def press(key):
            def act(box):
                box.box.focus_force()
                box.box.update()
                box.box.event_generate(key)
            return act

        self.act = press("<Return>")
        self.app.build()
        self.done()
        self.assertEqual(self.there(), {**self.own, **old, **self.new()})
        (box,) = self.boxes
        self.assertEqual(box.ticks, [True, True, False])
        self.act = press("<Escape>")
        self.app.build()
        self.assertEqual(self.done(), "Stopped. Nothing was changed.")
        self.assertEqual(len(self.calls), 1)
        self.act = lambda box: box.delete_button.invoke()
        self.app.build()
        self.done()
        self.assertEqual(self.there(), {**self.own, **self.new(), "HALO64/my copy.h64": old["HALO64/my copy.h64"]})
        self.assertIn("Delete 2 files", self.words[-1])

    def test_another_roms_maps_stay(self):
        """the new ROM is built to look in a folder of its own; what a ROM needs cannot be ticked"""
        old = {**self.own, "Old/halo-sd.z64": rom({A: "old", C: "old"}), f"HALO64/{A}.h64": pack(A, "old"),
               f"HALO64/{C}.h64": pack(C, "old"), f"HALO64/{D}.h64": pack(D, "old")}
        self.write(self.top, old)
        self.patch(self.gui.App, "roms", lambda app: (["halo-sd.z64", "halo-n64.z64"], [A, B]))
        self.put_in()
        self.assertIn("HALO64-2, a second maps folder", self.app.card_text.cget("text"))
        run = self.gui.RomBuilder.run

        def told(builder):
            self.write(self.made, {"halo-sd.z64": rom({A: "new", B: "new"}, builder.call[2]["maps_folder"])})
            return run(builder)

        def act(box):
            box.box.update()
            for i, row in enumerate(box.rows):
                if row.held:
                    x, y, _, height = box.table.bbox(str(i))
                    box.table.event_generate("<Button-1>", x=x + 5, y=y + height // 2)
            box.delete_button.invoke()

        self.act = act
        with patch.object(self.gui.RomBuilder, "run", told):
            self.app.build()
            self.assertRegex(self.done(), "Your card is ready.*HALO64-2 is a second maps folder.*so leave both")
        (box,) = self.boxes
        self.assertEqual({name.replace(os.sep, "/"): tick for name, tick in zip(box.names, box.ticks)},
                         {f"HALO64/{C}.h64": False, f"HALO64/{A}.h64": False, f"HALO64/{D}.h64": True})
        del old[f"HALO64/{D}.h64"]
        self.assertEqual(self.there(), {**old, **{n.replace("HALO64/", "HALO64-2/"): d for n, d in self.new().items()}})

    def test_not_all_of_the_card_was_read(self):
        self.write(self.top, {f"HALO64/{A}.h64": pack(A, "old")})
        self.patch(self.gui.sd_card, "LOOK_SECONDS", -1)
        self.put_in()
        self.app.check_card()
        self.assertIn("Not all of the card could be read, so there may be old ones", self.done())

    def test_check_card(self):
        """without a build: the good ones counted, the old ones asked about, the computer's ROMs copied"""
        self.write(self.top, self.own)
        self.put_in()
        self.app.check_card()
        self.assertIn("The card is good: 0 map files checked", self.done())
        self.write(self.root / "out", self.new())
        self.app.check_card()
        self.assertIn("4 files copied to the card", self.done())
        self.assertEqual((self.there(), self.calls), ({**self.own, **self.new()}, []))
        path = self.top / "HALO64" / f"{A}.h64"
        path.write_bytes(path.read_bytes()[:-1] + b"?")
        self.app.check_card()
        self.assertIn("1 file copied to the card, 3 were there and good", self.done())
        self.assertEqual(self.there(), {**self.own, **self.new()})

    def test_check_card_without_roms_and_the_card_is_taken_out(self):
        """only an old file to delete: no ROMs wait after it, and the next check copies those of the computer"""
        old = {f"HALO64/{A}.h64": pack(A, "old")}
        self.write(self.top, old)
        self.put_in()

        def act(box):
            self.top.rename(self.root / "pulled")
            box.delete_button.invoke()

        self.act = act
        self.app.check_card()
        said = self.done()
        self.assertIn("The card is no longer there", said)
        self.assertNotIn("saved on this computer", said)
        self.assertEqual((self.app.waiting, self.buttons()), (None, []))
        self.back()
        self.assertEqual(self.there(), old)
        self.write(self.root / "out", self.new())
        self.act = lambda box: box.delete_button.invoke()
        self.app.check_card()
        self.assertIn("4 files copied to the card", self.done())
        self.assertEqual(self.there(), self.new())


if __name__ == "__main__":
    unittest.main()
