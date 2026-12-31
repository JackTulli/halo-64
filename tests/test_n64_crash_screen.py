"""The crash screen while the menu holds a frame for its pace (n64_render.c, menu_pace). libdragon's crash screen closes the
display with the interrupts off, forgets its frames, and as it waits for the blank it calls the blank's handlers itself: the held
frame must be forgotten by then, or showing it is an assertion inside the crash screen, which stays blank. The game's own lines
are compiled for this machine."""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PORT = Path(__file__).resolve().parents[1] / "port/n64"
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

PROGRAM = r"""
#include <stdio.h>
#include <stddef.h>
typedef struct { int number; } surface_t;
static int open = 1;
static void display_show(surface_t *surface) { printf(open ? "shown%d " : "ASSERTION%d ", surface->number); }
PACE
/* libdragon's (display.c, vi.c vi_wait_vblank) */
void __real_display_close(void) { open = 0; menu_pace_field(NULL); printf("closed "); }
CLOSE
int main(void)
{
	static surface_t held = {5};

	menu_pace.held = &held, menu_pace.show_at = 2;
	menu_pace_field(NULL), printf("held%d ", menu_pace.held != NULL);
	menu_pace_field(NULL), printf("held%d ", menu_pace.held != NULL);
	menu_pace.held = &held;
	__wrap_display_close();
	menu_pace_field(NULL);
	return 0;
}
"""


class CrashScreen(unittest.TestCase):
    @unittest.skipUnless(CC, "no C compiler")
    def test_a_held_menu_frame_is_forgotten(self):
        text = (PORT / "src/n64_render.c").read_text(encoding="latin-1")
        cut = lambda first, last: text[text.index(first):text.index(last, text.index(first))]
        program = PROGRAM.replace("PACE", re.search(r"^static struct\n\{(?:(?!\n\}).)*\n\} menu_pace;\n", text, re.S | re.M)[0] +
                                  cut("static void menu_pace_field(", "static void menu_pace_rdp_done(")).replace(
            "CLOSE", cut("void __wrap_display_close(void)\n{", "/* (at a menu frame's start"))
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "crash.c"
            source.write_text(program, encoding="latin-1")
            subprocess.run([CC, "-std=gnu11", "-w", "-o", str(source.with_suffix("")), str(source)], check=True)
            said = subprocess.run([str(source.with_suffix(""))], check=True, capture_output=True, text=True).stdout.split()
        self.assertEqual(said, ["held1", "shown5", "held0", "closed"])

    def test_the_link_wraps_it(self):
        """in every cartridge's program: without the flag the crash screen calls libdragon's own"""
        self.assertIn("-Wl,--wrap,display_close", json.loads((PORT / "port.json").read_text())["ldflags"])


if __name__ == "__main__":
    unittest.main()
