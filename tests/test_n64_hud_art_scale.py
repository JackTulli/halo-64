"""The HUD's art at its own size: Halo PC's "use high res scale" halving (pc_prepare._normalize_hud) left out for
elements drawn from the Xbox's images (Custom Edition's Xbox stand-ins). Synthetic tag files; no game data or
external tools. The layouts are Invader's definitions (INVADER_DEFINITIONS); without them the tests are
skipped."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.n64 import ce_prepare
from tools.n64 import pc_prepare as prepare
from tools.n64.tagdefs import DEFINITIONS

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
                    mock.patch.object(ce_prepare.pc_prepare, "validate_xbox_map"):
                ce_prepare.prepare_ce_map(root / "test.map", root / "xbox", root / "tools", root / "work",
                                          log=log.append)
        self.assertEqual(seen["one_to_one"], frozenset({"ui/hud/bitmaps/combined/hud_unit_meters.bitmap"}))
        self.assertIn("normalized: 2 HUD scales (1 kept: the Xbox's art)", "\n".join(log))


if __name__ == "__main__":
    unittest.main()
