"""FAR HILLS (SETTINGS): which games show a level's far hills (port/n64/src/n64_horizon.h horizon_wanted), and what load_level_horizon
then reads and asks of the heap. Cut from the files and compiled for this machine; no map is needed. Faults put into the code on purpose
must be found."""
import itertools
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tools.n64 import level_horizon, sky

SOURCES = Path(__file__).resolve().parents[1] / 'port/n64/src'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')
AUTO, ON, OFF = range(3)
MAPS = 'sidewinder', 'bloodgulch', 'dangercanyon', 'icefields', 'prisoner'

PRELUDE = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
@setting@
#include "n64_painted_sky.h"
#define __attribute__(x)
#define FRAMES_IN_FLIGHT 3
#define T3DMat4FP struct { char bytes[64]; }
#define debugf(...) ((void)0)
#define fopen open_file
#define fseek(...) ((void)0)
#define ftell(file) 1000
#define rewind(file) ((void)0)
#define fclose(file) ((void)0)
#define memalign(alignment, size) malloc(size)
struct level_horizon { int header; unsigned char file[1]; };
static struct { void *geometry_rom; int stream; struct level_horizon *horizon; } level;
static struct { int players; } renderer;
static int want_high_detail, slow, asked_slow;
static unsigned long heap;
static char opened[64];
int n64_far_hills;
int n64_render_slow(void) { asked_slow++; return slow; }
int n64_debug_flag(const char *name) { return 0; }
unsigned long n64_heap_free(void) { return heap; }
int n64_heap_has_pieces(unsigned long size, int count, unsigned long past) { return heap >= size * count + past; }
static FILE *open_file(const char *path, const char *mode) { snprintf(opened, sizeof(opened), "%s", path); return stdin; }
static int asset_loadf_into(FILE *file, int *stored, void *to, int *size) { *size = 100000; return 1; }
static int horizon_open(struct level_horizon *horizon, unsigned long size, int matrices) { return 1; }
'''

# a line a game: what was opened, whether the hills are there, the same once the display took them (NULL), Halo's sky on an open map and
# on one with windows; then whether the speed was asked for
MAIN = r'''
int main(int count, char **a)
{
	char path[64];
	int players, sharp, short_of;
	static const struct painted_header open_map = {.window_count = 0}, windows = {.window_count = 3, .few_players = 1};

	while (scanf("%d %63s %d %d %d %d", &n64_far_hills, path, &players, &slow, &sharp, &short_of) == 6)
	{
		int shown, again;

		want_high_detail = sharp, renderer.players = players, opened[0] = 0, asked_slow = 0;
		heap = 100000 + sizeof(struct level_horizon) + 3 * 224 * 64 + 32 + 256 * 1024 - short_of;
		heap += short_of ? 0 : 1 << 20;
		level.horizon = NULL;
		load_level_horizon(path);
		shown = level.horizon != NULL;
		printf("%s %d", opened[0] ? opened : "-", shown);
		level.horizon = NULL;
		if (shown)
			load_level_horizon(NULL);
		again = level.horizon != NULL;
		printf(" %d %d %d %d\n", again, painted_sky_shown(&open_map, players, slow, shown),
			painted_sky_shown(&windows, players, slow, shown), asked_slow != 0);
	}
	return 0;
}
'''


# the frame's bigger matrix blocks: players, the heap, the hills' bytes (0: none), the sky's -> the room, whether the hills stand, the heap after
MATRICES = r'''
#include <stdio.h>
#define __attribute__(x)
#define debugf(...) ((void)0)
#define memcpy(to, from, size) ((void)0)
@defines@
typedef struct { char bytes[64]; } T3DMat4FP;
static struct { int matrices_many_asked, matrix_count, players, matrix_room; T3DMat4FP *matrices[3], *matrices_usual[3]; } renderer;
static struct { void *horizon; } level;
static struct { unsigned long bytes; } space;
static unsigned long heap, hills;
static unsigned long n64_heap_free(void) { return heap; }
static unsigned long n64_hud_spare_bytes(void) { return 1000; }
static int n64_hud_give_back_spare(void) { return 0; }
static unsigned long horizon_bytes(void) { return hills; }
static void *malloc_uncached(unsigned long size) { heap -= size; return &heap; }
static void free_uncached(void *block) {}
static void hills_leave(void) { heap += hills + space.bytes; hills = space.bytes = 0; level.horizon = NULL; }
@code@
int main(void)
{
	while (scanf("%d %lu %lu %lu", &renderer.players, &heap, &hills, &space.bytes) == 4)
	{
		level.horizon = hills ? &level : NULL;
		renderer.matrix_room = MATRICES_PER_FRAME, renderer.matrices_many_asked = 0;
		n64_render_many_players();
		n64_render_many_players();
		printf("%d %d %lu\n", renderer.matrix_room, level.horizon != NULL, heap);
	}
	return 0;
}
'''


def between(name, first, last):
    text = (SOURCES / name).read_text(encoding='latin-1').replace('\r\n', '\n')
    start = text.index(first)
    return text[start:text.index(last, start) + len(last)]


def rule(setting, name, players, slow, sharp):
    """the rule as it was ordered"""
    if setting != AUTO:
        return setting == ON
    if players == 1:
        return True
    if players == 2:
        return not (slow and name in ('sidewinder', 'bloodgulch'))
    return not slow and not (players == 4 and sharp)


def before(players, slow, sharp):
    """and as it was before the row"""
    return not (players > 2 and (slow or (players > 3 and sharp)))


@unittest.skipIf(CC is None, 'no C compiler')
class FarHillsTests(unittest.TestCase):
    GAMES = list(itertools.product((AUTO, ON, OFF), MAPS, (1, 2, 3, 4), (0, 1), (0, 1, 2)))

    def setUp(self):
        text = (SOURCES / 'n64_horizon.h').read_text(encoding='latin-1')
        self.defines = '\n'.join(line for line in text.splitlines() if line.startswith((
            '#define HORIZON_HEAP_', '#define HORIZON_MATRICES')))
        self.setting = between('n64.h', 'enum { N64_FAR_HILLS_AUTO', ';')
        self.code = between('n64_horizon.h', 'static int horizon_wanted(', '\n}\n') + between(
            'n64_horizon.h', 'static __attribute__((cold)) void load_level_horizon(', '\n}\n')

    def run_c(self, code, games):
        """{game: [opened, shown, again, sky on an open map, sky on one with windows, whether the speed was asked for]}"""
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'program'
            made = subprocess.run([CC, '-std=gnu11', '-w', '-I', str(SOURCES), '-x', 'c', '-', '-o', str(program), '-lm'],
                                  input=PRELUDE.replace('@setting@', self.setting) + self.defines + '\n' + code + MAIN, text=True, capture_output=True)
            self.assertEqual(made.returncode, 0, made.stderr[:4000])
            lines = ''.join(f'{setting} rom:/levels/{name}.lvl {players} {slow} {sharp} {short}\n'
                            for setting, name, players, slow, sharp, short in games)
            out = subprocess.run([str(program)], input=lines, text=True, capture_output=True, check=True).stdout.splitlines()
        self.assertEqual(len(out), len(games))
        return dict(zip(games, (line.split() for line in out)))

    def wrong(self, code):
        """the games whose hills, file or sky are not as the rule says"""
        games = [(setting, name + low, *rest, 0) for setting, name, *rest in self.GAMES for low in ('', '-low')]
        bad = []
        for game, (opened, shown, again, over_open, over_windows, _) in self.run_c(code, games).items():
            setting, name, players, slow, sharp, _ = game
            hills = rule(setting, name.removesuffix('-low'), players, slow, sharp)
            if (opened, shown, again, over_open) != ((f'rom:/levels/{name}.hzn', '1', '1', '1') if hills else ('-', '0', '0', '0')) or \
                    over_windows != str(int(players < 3 or not slow)):
                bad.append(game)
        return bad

    def test_rule(self):
        """with OFF no file is opened; an open map's sky goes with its hills; a map with windows keeps its own rule"""
        self.assertEqual(self.wrong(self.code), [])

    def test_what_auto_changed(self):
        self.assertEqual({(name, players, slow) for _, name, players, slow, sharp in self.GAMES
                          if rule(AUTO, name, players, slow, sharp) != before(players, slow, sharp)},
                         {('sidewinder', 2, 1), ('bloodgulch', 2, 1)})

    def test_speed_is_asked_only_where_it_decides(self):
        """n64_render_slow's first answer holds from then on"""
        out = self.run_c(self.code, [(*game, 0) for game in self.GAMES])
        for (setting, name, players, *_), line in out.items():
            self.assertEqual(line[5] == '1', setting == AUTO and (players > 2 or players == 2 and name in MAPS[:2]), (setting, name, players))

    def test_the_models_room_comes_first(self):
        """one byte short of the heap that the models keep: no hills, whatever the setting"""
        games = [(setting, name, players, 0, 0, short) for setting, name, players, short in
                 itertools.product((AUTO, ON), MAPS, (1, 4), (1, 0))]
        for game, line in self.run_c(self.code, games).items():
            self.assertEqual(line[1], str(int(not game[5])), game)

    def test_faults_are_found(self):
        for right, wrong in (('/sidewinder', '/sidewinger'), ('/bloodgulch', '/bloodgulsh'), ('players < 2', 'players < 1'),
                             ('players == 2', 'players <= 3'), ('players > 3', 'players > 2'), ('!n64_render_slow()', 'n64_render_slow()'),
                             ('&& want_high_detail', '&& !want_high_detail'), ('== N64_FAR_HILLS_ON', '!= N64_FAR_HILLS_ON'),
                             ('(level_path && !horizon_wanted(level_path))', '0'), ('!= N64_FAR_HILLS_AUTO', '== N64_FAR_HILLS_OFF')):
            with self.subTest(wrong=wrong):
                self.assertEqual(self.code.count(right), 1)
                self.assertTrue(self.wrong(self.code.replace(right, wrong)))

    def matrices(self, code):
        """what comes out wrong, by players, what the heap is short of and the hills"""
        text = (SOURCES / 'n64_render.c').read_text(encoding='latin-1')
        defines = '\n'.join(line for line in text.splitlines() if line.startswith(('#define MATRICES_', '#define FRAMES_IN_FLIGHT')))
        blocks, hills, sky_bytes = 1152 * 64 * 3, 80000, 30000
        # (without hills the sky is that of a map with windows, which keeps it)
        games = [(players, short, there) for players in (1, 2, 3, 4) for short in (0, 1, hills + sky_bytes, hills + sky_bytes + 1) for there in (0, 1)]
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'program'
            subprocess.run([CC, '-std=gnu11', '-w', '-x', 'c', '-', '-o', str(program), '-lm'], check=True, text=True,
                           input=MATRICES.replace('@defines@', defines).replace('@code@', code))
            out = subprocess.run([str(program)], text=True, capture_output=True, check=True, input=''.join(
                f'{players} {blocks + (1 << 20) - 1000 - short} {hills * there} {sky_bytes}\n' for players, short, there in games)).stdout.split('\n')
        bad = []
        for (players, short, there), line in zip(games, out):
            heap = blocks + (1 << 20) - 1000 - short
            leave = players > 2 and there and 0 < short <= hills + sky_bytes
            many = players > 1 and (not short or leave)
            if line != f'{1152 if many else 640} {int(there and not leave)} {heap + (hills + sky_bytes) * leave - blocks * many}':
                bad.append((players, short, there, line))
        return bad

    def test_matrices_come_first(self):
        """a game of more than 12 players with three or four views: the hills go if what they hold is what the bigger blocks are short of, and
        only then; with one view or two they stay"""
        code = between('n64_render.c', '__attribute__((cold)) void n64_render_many_players(', '\n}\n')
        self.assertEqual(self.matrices(code), [])
        for right, wrong in (('renderer.players < 3', 'renderer.players < 2'), ('renderer.players < 3', 'renderer.players < 4'), ('!level.horizon ||', ''),
                             ('+ space.bytes', ''), ('lack > horizon_bytes()', 'lack >= horizon_bytes()'), ('hills_leave();', ''), ('lack > 0', 'lack > 1'),
                             ('- n64_hud_spare_bytes()', '')):
            with self.subTest(wrong=wrong):
                self.assertEqual(code.count(right), 1)
                self.assertTrue(self.matrices(code.replace(right, wrong)))
        # (asked before a view is drawn: the hills and the sky are in no list of this frame)
        game = (SOURCES.parent / 'game/n64_render_game.c').read_text(encoding='latin-1')
        self.assertEqual(game.count('n64_render_many_players();'), 1)
        frame = game[game.index('\nvoid render_frame('):]
        self.assertLess(frame.index('render_frame_begin();'), frame.index('n64_render_many_players();'))
        self.assertLess(frame.index('n64_render_many_players();'), frame.index('for (window_index = 0;', frame.index('render_frame_begin();')))

    def test_maps(self):
        """the maps with hills are the open ones, whose skies have no rule of their own for three and four players; AUTO's two are of them"""
        self.assertEqual(level_horizon.LEVELS, set(sky.OPEN_MAPS))
        self.assertFalse(level_horizon.LEVELS & set(sky.FEW_PLAYERS))
        self.assertLess({name for name in MAPS if f'"/{name}"' in self.code}, level_horizon.LEVELS)

    def test_cartridges(self):
        """the row is where a map has hills: not in the campaign, nor in Custom Edition (tools/n64/convert.py)"""
        cartridge = between('n64_menu_store.h', '#ifdef HALO_N64_CAMPAIGN\n', '#define TRACKER_ROW')
        row = between('n64_menu_store.h', '/* FAR HILLS\' row', '#endif\n')
        for defines, shown in (((), 1), (('HALO_N64_CAMPAIGN',), 0), (('HALO_N64_ONLINE',), 1), (('HALO_N64_CUSTOM_MAPS',), 0),
                               (('HALO_N64_PC_EXPANSION',), 1), (('HALO_N64_PC_EXPANSION', 'HALO_N64_MAP_PACKS'), 1)):
            out = subprocess.run([CC, '-E', '-P', '-x', 'c', *(f'-D{name}' for name in defines), '-'], text=True, capture_output=True, check=True,
                                 input=cartridge.rsplit('#define', 1)[0] + row + '#if FAR_HILLS_ROW\nshown\n#endif\n').stdout
            self.assertEqual('shown' in out, bool(shown), defines)

    def test_row(self):
        """the menu's own lines: what A, right and left do to the value, the names, and that a game gets it before its level loads"""
        menu = (SOURCES / 'n64_menu.c').read_text(encoding='latin-1')
        step = between('n64_menu.c', 'if (setting == SETTING_FAR_HILLS', ';')
        value = between('n64_menu.c', 'case SETTING_FAR_HILLS:', 'break;')
        code = self.setting + r'''
#include <stdio.h>
enum { SETTING_FAR_HILLS = 7 };
static struct { int far_hills; } menu;
int main(void)
{
	struct { int left, right; struct { int a; } pressed; } pads[4] = {{.right = 1}, {.left = 1}, {.pressed.a = 1}}, *pad = pads;
	int size = 20;

	for (; pad < pads + 4; pad++)
		for (int i = 0; i < 4; i++)
		{
			int setting = i < 3 ? SETTING_FAR_HILLS : 8, s = SETTING_FAR_HILLS;
			char value[20];
			const char *label;

			''' + step + ' switch (s) { ' + value + r''' }
			printf("%s %s\n", label, value);
		}
	return 0;
}
'''
        with tempfile.TemporaryDirectory() as folder:
            program = Path(folder) / 'program'
            subprocess.run([CC, '-std=gnu11', '-w', '-x', 'c', '-', '-o', str(program), '-lm'], input=code, text=True, check=True)
            out = subprocess.run([str(program)], text=True, capture_output=True, check=True).stdout.splitlines()
        self.assertEqual(out, [f'FAR HILLS {name}' for name in
                               'ON OFF AUTO AUTO OFF ON AUTO AUTO ON OFF AUTO AUTO AUTO AUTO AUTO AUTO'.split()])
        shown = between('n64_menu.c', 'static int setting_shown(', '\n}\n')
        for row in 0, 1:
            code = f'''enum {{ SETTING_HUD, SETTING_MARKERS, SETTING_TERRAIN, SETTING_FAR_HILLS, SETTING_STANDINS }};
#define CAMPAIGN_CARTRIDGE 0
#define ONLINE_CARTRIDGE 1
#define FAR_HILLS_ROW {row}
{shown}
int main(void) {{ int all = 0; for (int s = 0; s < 5; s++) all |= (setting_shown(s) != 0) << s; return all; }}'''
            with tempfile.TemporaryDirectory() as folder:
                program = Path(folder) / 'program'
                subprocess.run([CC, '-std=gnu11', '-w', '-x', 'c', '-', '-o', str(program), '-lm'], input=code, text=True, check=True)
                self.assertEqual(subprocess.run([str(program)]).returncode, 0b10111 | row << 3)
        # (the speed is measured first, and the map loads after the menu)
        start = menu[menu.index('n64_render_slow();'):]
        self.assertLess(start.index('n64_far_hills = menu.far_hills;'), start.index('return 1;'))
        self.assertEqual(menu.count('n64_far_hills ='), 1)


if __name__ == '__main__':
    unittest.main()
