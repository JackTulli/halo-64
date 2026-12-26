"""The HUD's art at its own size: Halo PC's "use high res scale" halving (pc_prepare._normalize_hud) left out for
elements drawn from the Xbox's images (Custom Edition's Xbox stand-ins, the PC maps' Xbox HUD images), and the
PC maps' four 2x HUD images replaced by the Xbox's (pc_prepare._xbox_hud_images). Synthetic tag files; no game
data or external tools. The layouts are Invader's definitions (INVADER_DEFINITIONS); without them the tests are
skipped."""

import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.n64 import ce_prepare
from tools.n64 import pc_prepare as prepare
from tools.n64.tagdefs import DEFINITIONS, TagDefinitions
from tools.n64.tagfile import Block, TagFile

from tests.test_n64_ce_repairs import struct_bytes, tag_file

XBOX = "ui\\hud\\bitmaps\\combined\\hud_unit_meters"
AUTHOR = "custom\\hud\\author_meters"


def fake_invoke(values, calls):
    """invader-edit as _normalize_hud runs it: -G (values, by key; a flag 0 where not given), -C (values), -S"""
    def invoke(tool, *arguments):
        calls.append((tool, arguments))
        if "-C" in arguments:
            return str(values.get(arguments[arguments.index("-C") + 1], 0))
        if "-G" in arguments:
            key = arguments[arguments.index("-G") + 1]
            return str(values.get(key, "0" if key.endswith("use_high_res_scale") else "1"))
        return ""
    return invoke


@unittest.skipUnless(DEFINITIONS.is_dir(), "Invader's tag definitions (INVADER_DEFINITIONS) not found")
class NormalizeTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.tags = Path(self.work.name)

    def normalize(self, name, values, one_to_one):
        path = self.tags / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"tag")
        calls = []
        changes = prepare._normalize_hud(self.tags, fake_invoke(values, calls), one_to_one)
        edits = {}
        for tool, arguments in calls:
            if tool == "edit" and "-S" in arguments:
                pairs = arguments[arguments.index("-S"):]
                edits.update(zip(pairs[1::3], pairs[2::3]))
        gets = [a[a.index("-G") + 1] for t, a in calls if "-G" in a]
        return changes, edits, gets

    def test_unit_hud_xbox_art_kept_author_art_and_no_art_halved(self):
        values = {
            "shield_panel_meter_scaling_flags.use_high_res_scale": "1",
            "shield_panel_meter_meter_bitmap": XBOX.replace("\\", "/") + ".bitmap",
            "health_panel_meter_scaling_flags.use_high_res_scale": "1",
            "health_panel_meter_meter_bitmap": AUTHOR.replace("\\", "/") + ".bitmap",
            "health_panel_meter_width_scale": "0.8",
            "motion_sensor_center_scaling_flags.use_high_res_scale": "1",
            "meters": 1,
            "meters[0].meter_scaling_flags.use_high_res_scale": "1",
            "meters[0].meter_meter_bitmap": XBOX + ".bitmap",
        }
        changes, edits, _ = self.normalize("ui/hud/cyborg.unit_hud_interface", values,
                                           frozenset({prepare.bitmap_key(XBOX)}))
        scales = {c["flag"]: c["scale"] for c in changes}
        self.assertEqual(scales, {"shield_panel_meter_scaling_flags.use_high_res_scale": "kept",
                                  "health_panel_meter_scaling_flags.use_high_res_scale": "half",
                                  "motion_sensor_center_scaling_flags.use_high_res_scale": "half",
                                  "meters[0].meter_scaling_flags.use_high_res_scale": "kept"})
        # (every flag cleared; the scales of the Xbox art's elements left as they are)
        self.assertTrue(all(edits[c["flag"]] == "0" for c in changes))
        self.assertNotIn("shield_panel_meter_width_scale", edits)
        self.assertNotIn("meters[0].meter_height_scale", edits)
        self.assertEqual(edits["health_panel_meter_width_scale"], "0.4")
        self.assertEqual(edits["health_panel_meter_height_scale"], "0.5")
        self.assertEqual(edits["motion_sensor_center_width_scale"], "0.5")

    def test_crosshair_overlay_drawn_from_its_crosshairs_bitmap(self):
        values = {"crosshairs": 2, "crosshairs[0].crosshair_overlays": 1, "crosshairs[1].crosshair_overlays": 1,
                  "crosshairs[0].crosshair_bitmap": XBOX + ".bitmap",
                  "crosshairs[1].crosshair_bitmap": AUTHOR + ".bitmap",
                  "crosshairs[0].crosshair_overlays[0].scaling_flags.use_high_res_scale": "1",
                  "crosshairs[1].crosshair_overlays[0].scaling_flags.use_high_res_scale": "1"}
        changes, edits, _ = self.normalize("weapons/w/w.weapon_hud_interface", values,
                                           frozenset({prepare.bitmap_key(XBOX)}))
        self.assertEqual([c["scale"] for c in changes], ["kept", "half"])
        self.assertNotIn("crosshairs[0].crosshair_overlays[0].width_scale", edits)
        self.assertEqual(edits["crosshairs[1].crosshair_overlays[0].width_scale"], "0.5")

    def test_without_xbox_art_every_flagged_element_halved_and_no_bitmap_read(self):
        values = {"shield_panel_meter_scaling_flags.use_high_res_scale": "1",
                  "shield_panel_meter_meter_bitmap": XBOX + ".bitmap"}
        changes, edits, gets = self.normalize("ui/hud/cyborg.unit_hud_interface", values, frozenset())
        self.assertEqual([c["scale"] for c in changes], ["half"])
        self.assertEqual(edits["shield_panel_meter_width_scale"], "0.5")
        self.assertFalse(any(g.endswith("bitmap") for g in gets))

    def test_bitmap_key_forms_compare_equal(self):
        for text in (XBOX, XBOX + ".bitmap", XBOX.replace("\\", "/") + ".bitmap", XBOX.upper()):
            self.assertEqual(prepare.bitmap_key(text), "ui/hud/bitmaps/combined/hud_unit_meters.bitmap")


def dependency(block, name, path):
    """a dependency field of a Block set to a bitmap path"""
    offset = block.layout[name][0]
    struct.pack_into(">I", block.raw, offset, int.from_bytes(b"bitm", "big"))
    struct.pack_into(">I", block.raw, offset + 8, len(path))
    block.tails[offset] = path.encode("latin1") + b"\0"


@unittest.skipUnless(DEFINITIONS.is_dir(), "Invader's tag definitions (INVADER_DEFINITIONS) not found")
class XboxImageTests(unittest.TestCase):
    def setUp(self):
        self.defs = TagDefinitions()
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        root = Path(self.work.name)
        self.tags, self.staging = root / "tags", root / "staging"
        self.tags.mkdir()
        self.staging.mkdir()

    def weapon_hud(self, elements):
        """a weapon HUD tag: static elements [(bitmap, sequence)]"""
        path = self.tags / "weapons/w/w.weapon_hud_interface"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(tag_file(self.defs, "WeaponHUDInterface", b"wphi", {}, b""))
        tag = TagFile(path, self.defs)
        blocks = []
        for bitmap, sequence in elements:
            block = Block(self.defs, "WeaponHUDInterfaceStaticElement",
                          struct_bytes(self.defs, "WeaponHUDInterfaceStaticElement", {"sequence index": sequence}))
            dependency(block, "interface bitmap", bitmap)
            blocks.append(block)
        tag.root.tails[tag.root.layout["static elements"][0]] = blocks
        tag.save()

    def bitmap(self, folder, name, sequences):
        path = folder / (name.replace("\\", "/") + ".bitmap")
        path.parent.mkdir(parents=True, exist_ok=True)
        children = b"".join(struct_bytes(self.defs, "BitmapGroupSequence", {}) for _ in range(sequences))
        path.write_bytes(tag_file(self.defs, "Bitmap", b"bitm", {"bitmap group sequence": sequences}, children))
        return path

    def replace(self):
        calls, log = [], []
        replaced = prepare._xbox_hud_images(self.tags, self.staging, Path("bloodgulch.map"),
                                            lambda *a: calls.append(a) or "", log.append)
        return replaced, calls, log

    def test_images_with_every_used_sequence_replaced_others_kept(self):
        alphas, meters = prepare.XBOX_HUD_IMAGES[2], prepare.XBOX_HUD_IMAGES[1]
        self.weapon_hud([(alphas, 7), (meters, 8), (alphas, 1)])
        for name, pc_count, xbox_count in ((alphas, 9, 8), (meters, 9, 9)):
            self.bitmap(self.tags, name, pc_count)
            self.bitmap(self.staging, name, xbox_count)
        replaced, calls, _ = self.replace()
        self.assertEqual(replaced, frozenset({prepare.bitmap_key(alphas), prepare.bitmap_key(meters)}))
        self.assertEqual(calls[0][0], "extract")
        self.assertEqual(sum(a == "-s" for a in calls[0]), 4)
        for name in (alphas, meters):
            path = name.replace("\\", "/") + ".bitmap"
            self.assertEqual((self.tags / path).read_bytes(), (self.staging / path).read_bytes())

    def test_a_sequence_only_halo_pcs_image_has_keeps_it(self):
        alphas = prepare.XBOX_HUD_IMAGES[2]
        self.weapon_hud([(alphas, 8)])
        pc = self.bitmap(self.tags, alphas, 9).read_bytes()
        self.bitmap(self.staging, alphas, 8)
        replaced, _, log = self.replace()
        self.assertEqual(replaced, frozenset())
        self.assertEqual((self.tags / (alphas.replace("\\", "/") + ".bitmap")).read_bytes(), pc)
        self.assertIn("Halo PC's image kept", log[0])

    def test_an_image_no_hud_names_is_left_alone(self):
        self.weapon_hud([("ui\\hud\\bitmaps\\combined\\hud_reticles", 0)])
        self.bitmap(self.staging, prepare.XBOX_HUD_IMAGES[0], 8)
        replaced, _, _ = self.replace()
        self.assertEqual(replaced, frozenset())
        self.assertFalse((self.tags / "ui").exists())

    def test_none_sequence_index_is_no_sequence(self):
        meters = prepare.XBOX_HUD_IMAGES[0]
        self.weapon_hud([(meters, 0xFFFF)])
        self.assertEqual(prepare._hud_sequences(self.tags, {prepare.bitmap_key(meters)}),
                         {prepare.bitmap_key(meters): -1})


class CustomEditionTests(unittest.TestCase):
    def test_the_xbox_bitmaps_found_keep_their_scale(self):
        found = {("bitm", XBOX): Path("bloodgulch.map"), ("snd!", "sound\\x"): Path("bloodgulch.map")}
        seen = {}

        def normalize(tags, invoke, one_to_one=frozenset()):
            seen["one_to_one"] = one_to_one
            return [{"scale": "kept"}, {"scale": "half"}]

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "xbox").mkdir()
            (root / "xbox" / "bloodgulch.map").write_bytes(b"map")
            output = root / "built.map"
            log = []
            with mock.patch.object(ce_prepare, "read_ce_map", return_value=("test", "levels\\t\\t", [])), \
                    mock.patch.object(ce_prepare, "find_tools", return_value={}), \
                    mock.patch.object(ce_prepare, "resource_sources", return_value=(found, {})), \
                    mock.patch.object(ce_prepare, "extract"), \
                    mock.patch.object(ce_prepare.Workspace, "invoke", return_value=""), \
                    mock.patch.object(ce_prepare.pc_prepare, "_normalize_hud", normalize), \
                    mock.patch.object(ce_prepare.pc_prepare, "_normalize_vorbis", return_value=[]), \
                    mock.patch.object(ce_prepare, "apply_standins"), \
                    mock.patch.object(ce_prepare, "keep_one_bsp"), \
                    mock.patch.object(ce_prepare, "build", return_value=output), \
                    mock.patch.object(ce_prepare, "map_game_types", return_value=[], create=True), \
                    mock.patch.object(ce_prepare.pc_prepare, "validate_xbox_map"):
                ce_prepare.prepare_ce_map(root / "test.map", root / "xbox", root / "tools", root / "work",
                                          log=log.append)
        self.assertEqual(seen["one_to_one"], frozenset({"ui/hud/bitmaps/combined/hud_unit_meters.bitmap"}))
        self.assertIn("normalized: 2 HUD scales (1 kept: the Xbox's art)", "\n".join(log))


if __name__ == "__main__":
    unittest.main()
