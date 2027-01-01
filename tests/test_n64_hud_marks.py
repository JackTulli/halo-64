"""The HUD's critical pass (port/n64/src/n64_hud.c): what a walk over a HUD's tags asked for is kept and done again
without the walk (n64_hud_marks_again). The functions themselves, compiled, against walks that are always made. And
the text of the three walks: their keys as they are here, and the functions that they call."""
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

WORLD = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define HUD_PACKING 1
#define MAXIMUM_SPRITES 256
#define SPRITE_DECORATION 4
struct card_part { int image; };
static struct
{
	int view_count, wide, card_count[2], card_sprite, packed_count;
	struct card_part cards[2][8];
	struct { short image, sprite, s0, t0, s1, t1; } packed[40];
	unsigned char has_packed[MAXIMUM_SPRITES], whole[MAXIMUM_SPRITES], flags[MAXIMUM_SPRITES];
	unsigned short pass, carried[MAXIMUM_SPRITES];
} hud;
static unsigned map_generation;
static int asked[4000], asked_count;
static inline void sprite_set(int number, int flag) { hud.flags[number] |= (unsigned char)flag; }
static void *hud_sprite(int number) { if (number >= 0 && number < MAXIMUM_SPRITES) asked[asked_count++] = number; return number & 1 ? &hud : NULL; }
"""

PLAY = r"""
static unsigned seed;
static int any(int most) { seed = seed * 1103515245u + 12345; return (int)((seed >> 12) % (unsigned)most); }
/* a walk: what a tag asks for, by the tag and the conditions alone */
static void walk(int tag, int conditions)
{
	unsigned kept = seed; int count;

	seed = (unsigned)(tag * 131 + conditions * 7919 + map_generation * 104729 + hud.wide * 31337 + 5); count = tag % 9 == 8 ? 20 + any(20) : any(15);
	while (count--)
	{
		int number = any(20) ? any(40) : any(2) ? -1 : 300; float s = (float)any(64), t = (float)any(64);

		switch (any(4)) { case 0: n64_hud_ensure_sprite(number); break; case 1: n64_hud_ensure_sprite_at(number, s, t); break; case 2: n64_hud_mark_carried_at(number, s, t); break; default: n64_hud_mark_decoration_at(number, s, t); }
	}
	seed = kept;
}
static void map(void)
{
	memset(&hud, 0, sizeof(hud)); map_generation++; hud.view_count = 1 + any(4); hud.card_count[0] = any(3) * 2; hud.card_sprite = 200; hud.packed_count = any(40);
	for (int i = 0; i < 8; i++) hud.cards[0][i].image = any(40);
	for (int i = 0; i < hud.packed_count; i++)
	{
		hud.packed[i].image = any(40); hud.packed[i].sprite = 100 + i; hud.packed[i].s0 = any(50); hud.packed[i].s1 = hud.packed[i].s0 + any(30); hud.packed[i].t0 = any(50); hud.packed[i].t1 = hud.packed[i].t0 + any(30);
		hud.has_packed[hud.packed[i].image] = 1; if (!any(3)) hud.whole[hud.packed[i].image] = i + 1;
	}
}
int main(void)
{
	static int first[4000]; static unsigned short carried[MAXIMUM_SPRITES]; static unsigned char flags[MAXIMUM_SPRITES];
	long walks = 0, again = 0;

	seed = 4711;
	for (int world = 0; world < 300; world++)
	{
		map();
		for (int pass = 0; pass < 300; pass++)
		{
			int tag = 1 + any(world % 3 ? 7 : 24), conditions = any(4), count;

			if (!any(60)) hud.view_count = 1 + any(4);
			if (!any(90)) hud.wide = !hud.wide;
			hud.pass++; walks++;
			/* (always made) */
			memset(hud.carried, 0, sizeof(hud.carried)); memset(hud.flags, 0, sizeof(hud.flags)); asked_count = 0;
			walk(tag, conditions); count = asked_count; memcpy(first, asked, sizeof(first)); memcpy(carried, hud.carried, sizeof(carried)); memcpy(flags, hud.flags, sizeof(flags));
			/* (and as the game does) */
			memset(hud.carried, 0, sizeof(hud.carried)); memset(hud.flags, 0, sizeof(hud.flags)); asked_count = 0;
			if (n64_hud_marks_again(N64_HUD_MARKS(1, tag, conditions))) again++; else { walk(tag, conditions); n64_hud_marks_end(); }
			if (count != asked_count || memcmp(first, asked, count * sizeof(int)) || memcmp(carried, hud.carried, sizeof(carried)) || memcmp(flags, hud.flags, sizeof(flags)))
				return printf("DIFFERS world %d pass %d tag %d\n", world, pass, tag), 0;
		}
	}
	printf("same %ld walks, %ld from a list\n", walks, again);
	return 0;
}
"""


def function(text, name):
    return re.search(rf"^[a-z][^;{{}}#/]*\b{name}\([^;{{]*\)\n\{{.*?\n\}}\n", text, re.S | re.M).group(0)


@unittest.skipUnless(CC, "no C compiler")
class HudMarks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        text = (ROOT / "port/n64/src/n64_hud.c").read_text(encoding="latin-1")
        header = (ROOT / "port/n64/src/n64.h").read_text(encoding="latin-1")
        lists = text[text.index("#define MARKS_LISTS"):text.index("#else\n#define mark_keep(")]
        cls.functions = (re.search(r"#define N64_HUD_MARKS\(.*?[^\\]\n", header, re.S).group(0) + function(text, "card_sprite") +
                         function(text, "packed_sprite") + lists + "".join(function(text, name) for name in (
                             "n64_hud_ensure_sprite", "n64_hud_ensure_sprite_at", "n64_hud_mark_carried_at", "n64_hud_mark_decoration_at")))

    def play(self, functions):
        with tempfile.TemporaryDirectory() as folder:
            source = pathlib.Path(folder) / "marks.c"
            source.write_text(WORLD + functions + PLAY, encoding="latin-1")
            subprocess.run([CC, "-std=gnu99", "-O1", "-w", "-o", folder + "/marks", source], check=True)
            return subprocess.run([folder + "/marks"], capture_output=True, text=True, timeout=120).stdout

    def test_a_list_does_what_its_walk_does(self):
        said = self.play(self.functions)
        self.assertRegex(said, r"^same \d+ walks, \d+ from a list")
        walks, again = map(int, re.findall(r"\d+", said))
        self.assertGreater(again, walks // 3)

    def test_it_finds_faults(self):
        for old, new in (
                # (split screen's cards, the full-width sprites)
                (" | (hud.view_count > 1) << 1 |", " |"),
                (" | (hud.wide != 0);", ";"),
                # (a new map)
                ("	if (marks.generation != map_generation)", "	if (0)"),
                # (a walk too long for a list)
                ("		else\n			marks.making = 0;\n", ""),
                # (the kinds of marks)
                ("	mark_keep(number, MARK_CARRIED);", "	mark_keep(number, 0);"),
                ("	mark_keep(number, MARK_DECORATION);", ""),
                # (a packed sprite)
                ("	mark_keep(hud.packed[packed].sprite, 0);\n", ""),
                # (the caller's conditions)
                ("(unsigned long)(conditions) << 16 |", "")):
            self.assertEqual(self.functions.count(old), 1, old)
            self.assertRegex(self.play(self.functions.replace(old, new)), "^DIFFERS ", old)

    def test_the_keys_and_what_the_walks_call(self):
        """(the walks read more than this test can follow. Whoever lets one ask for something new must put it in its
        key: then these lists change, too)"""
        keys = []
        for name in ("hud_weapon.c", "hud_unit.c"):
            text = (ROOT / "source/interface" / name).read_text(encoding="latin-1")
            keys += [" ".join(key.split()) for key in re.findall(r"N64_HUD_MARKS\((N64_HUD_MARKS_.*?)\)\)\)?\n", text, re.S)]
        self.assertEqual(keys, [
            "N64_HUD_MARKS_WEAPON, hud_index, (map_type_flags & 7) | (crosshairs_only != 0) << 3 | (crosshair != 0) << 4 | "
            "(mark != 0) << 5 | (!mark && zoom < 0) << 6 | (!mark && zoom > 0) << 7",
            "N64_HUD_MARKS_GRENADE, grenade_hud, 0",
            "N64_HUD_MARKS_UNIT, hud_index, (shield != 0) | (health != 0) << 1 | (motion_sensor != 0) << 2 | "
            "(local_player_count() > 1) << 3"])
        tags = {"TAG_BLOCK_GET_ELEMENT", "TEST_FLAG", "tag_get_name", "strstr", "if", "for", "while", "sizeof"}
        marks = {"hud_draw_n64_mark_sequence_carried", "hud_draw_n64_mark_sequence_decoration", "hud_draw_n64_load_sequence_first",
                 "hud_draw_n64_load_overlays_first", "n64_load_panel_first", "n64_weapon_sequence", "n64_load_first"}
        allowed = {
            ("hud_weapon.c", 0): {"weapon_hud_interface_definition_get", "weapon_hud_element_shown", "bitmap_group_get",
                                  "n64_hud_ensure_sprite", "n64_hud_mark_carried_at"},
            ("hud_weapon.c", 1): {"grenade_hud_interface_definition_get"},
            # (local_player_count() > 1 is in its key)
            ("hud_unit.c", 0): {"unit_hud_interface_definition_get", "local_player_count"}}
        seen = {}
        for name in ("hud_weapon.c", "hud_unit.c"):
            text = re.sub(r"/\*.*?\*/", "", (ROOT / "source/interface" / name).read_text(encoding="latin-1"), flags=re.S)
            walks = re.findall(r"n64_hud_marks_again\(.*?\)\)\)\n(.*?)n64_hud_marks_end\(\);", text, re.S)
            self.assertEqual(len(walks), text.count("n64_hud_marks_again("))
            for i, walk in enumerate(walks):
                seen[name, i] = set(re.findall(r"\b([A-Za-z_]\w*)\(", walk)) - tags - marks
                self.assertNotRegex(walk, r"script_flags|player->|unit->|\bstatic\b|_globals\b(?!->damage_indicators)", name)
                # (the zoom only as the key says it)
                self.assertEqual(set(re.findall(r"\bzoom\b[^)]*", walk)) - {"zoom <= 0", "zoom != 0"}, set(), name)
        self.assertEqual(seen, allowed)


if __name__ == "__main__":
    unittest.main()
