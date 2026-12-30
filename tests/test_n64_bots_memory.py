"""The bots' module and their path search's memory where the map leaves the heap short (port/n64/game/n64_bots_stub.c): in the end of the
maps' home that the map's image leaves (port/n64/game/n64_game.c), after the level's geometry, instead of last in the heap -- Infinity's
Capture the Flag with 4 players and 8 bots had 49 KB left after them. The functions, cut from their files, are compiled for this machine
with a heap that is only counted; each fault planted in them must be found; no map is needed."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

GAME = Path(__file__).resolve().parents[1] / 'port' / 'n64' / 'game'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

STUBS = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
typedef unsigned char byte, boolean;
enum { FALSE, TRUE, NONE = -1 };
#define PIN(x, a, b) ((x) < (a) ? (a) : (x) > (b) ? (b) : (x))
#define N64_BOTS_ENTRIES "entries"
#define BOTS_MODULE "slayer"
#define BOTS_OBJECTIVES_MODULE "objectives"
#define MAXIMUM_BOTS 15
enum { game_engine_slayer = 2 };
struct player_action { int unused; };
struct variant { int game_engine_index; } variant = { 1 };
static struct variant *game_engine_get_variant(void) { return &variant; }
static int n64_screen_cheat;
struct { int path_disable_obstacle_avoidance; } ai_debug;
static int bot_lobby_prepared = 1;
static void n64_bots_prepare_lobby(void) {}
static unsigned long long n64_microseconds(void) { return 0; }
static char lines[4096];
static void n64_log(const char *line) { strcat(lines, line); strcat(lines, "\n"); }
static void n64_fatal(const char *line) { printf("FATAL %s\n", line); exit(1); }
static void n64_display_set_home(void *start, unsigned long size) {}
#define EXPECT(what) do { if (!(what)) { printf("line %d: %s\n%s", __LINE__, #what, lines); exit(1); } } while (0)

/* the heap: only its free bytes; the spare that the HUD gives back */
static long heap_free, heap_spare;
#define BLOCK 16
static void *heap_take(size_t size)
{
	char *block;
	if ((long)size > heap_free) return NULL;
	heap_free -= size;
	block = malloc(size + BLOCK); *(size_t *)block = size;
	return block + BLOCK;
}
static byte arena[5 << 20] __attribute__((aligned(64)));
static void heap_give(void *block)
{
	if (!block) return;
	if ((byte *)block >= arena && (byte *)block < arena + sizeof(arena)) { printf("the home freed to the heap\n%s", lines); exit(1); }
	heap_free += *(size_t *)((char *)block - BLOCK); free((char *)block - BLOCK);
}
static void *home_cut(void *home, size_t size) { return home; } /* (libc's realloc of the home: smaller, where it is) */
static int n64_hud_give_back_spare(void) { long had = heap_spare; heap_free += had; heap_spare = 0; return had != 0; }

/* the level's paths, the module's file */
static long path_bytes = 27000, module_bytes = 83088, names_bytes = 13000;
static long path_state_long_size(void) { return path_bytes; }
static void *module_home;
static void n64_module_forget(void *module) { if (module && module == module_home) module_home = NULL; }
static void n64_module_free(void *module) { if (module && module != module_home) heap_give(module); if (module == module_home) module_home = NULL; }
static void *n64_module_load_into(const char *path, const char *name, unsigned long margin, void **address, void *home, unsigned long size,
	unsigned long *resident);

/* the players' messages */
static int players_here = 1, told[4];
static long local_player_get_player_index(short index) { return index < players_here ? index : NONE; }
static void hud_print_message(short index, wchar_t const *text) { EXPECT(wcslen(text) > 8 && wcslen(text) < 32); told[index]++; }
'''

MODULE = r'''
/* the module: as n64_bots.c's begin, create_players and stop take and give the path search's memory and the bots' records */
static void *path_state, *records;
static int made, records_bytes = 4000;
static int module_begin(int count, int skill, int teams) { return (records = heap_take(records_bytes)) != NULL; }
static void module_stop(void)
{
	if (path_state && path_state != n64_bots_path_room) heap_give(path_state);
	path_state = NULL; heap_give(records); records = NULL; made = 0;
}
static void module_create(void)
{
	if (!path_state) path_state = n64_bots_path_room ? n64_bots_path_room : heap_take(path_state_long_size());
	if (path_state) memset(path_state, 0x77, path_state_long_size());
	made = bots_count;
}
static void module_actions(struct player_action *actions) {}
static const struct n64_bots_entries table = { module_begin, module_stop, module_create, module_actions };
static void *n64_module_load_into(const char *path, const char *name, unsigned long margin, void **address, void *home, unsigned long size,
	unsigned long *resident)
{
	void *place;
	*resident = module_bytes; *address = NULL;
	if (home && (module_bytes > (long)size || (uintptr_t)home & 31)) home = NULL;
	if (home) { if (heap_free < names_bytes) return NULL; place = module_home = home; }
	else if (heap_free < module_bytes + names_bytes || !(place = heap_take(module_bytes))) return NULL;
	memset(place, 0x55, module_bytes);
	*address = (void *)&table;
	return place;
}
static int all(const byte *at, int value, long size) { while (size-- > 0) if (*at++ != value) return 0; return 1; }

enum { KB = 1024 };
static byte *level;
static long level_bytes;
/* a map in the home, its level's geometry where the heap is short (n64_render_load_level) */
static void map(long home_kb, long image_kb, long left_out_kb, long level_kb, long heap_kb)
{
	memset(&n64_map, 0, sizeof(n64_map)); memset(arena, 0, sizeof(arena)); lines[0] = 0; memset(told, 0, sizeof(told));
	n64_map.home = n64_map.image = arena; n64_map.home_size = n64_map.home_reserved = home_kb * KB; n64_map.image_size = image_kb * KB;
	n64_map.held = left_out_kb * KB; memset(arena, 0x11, image_kb * KB);
	heap_free = heap_kb * KB; heap_spare = 0;
	level = NULL; level_bytes = level_kb * KB - 40;
	if (level_kb) { level = n64_map_held_take(level_bytes); EXPECT(level); memset(level, 0x22, level_bytes); }
}
static void whole(long image_kb) { EXPECT(all(arena, 0x11, image_kb * KB)); if (level) EXPECT(all(level, 0x22, level_bytes)); }
static void game(int count) { n64_bots_begin(count, 1, 1); n64_bots_create_players(); }
static void play(void) { struct player_action actions[16]; for (int i = 0; i < 3; i++) n64_bots_actions(actions); }

int main(void)
{
	unsigned long size, before;
	void *place;

	/* Infinity, 4 players: 1325 KB held, 551 of them the level's; the heap as it was there, and 100 and 130 KB less */
	for (int less = 0; less <= 150; less += 50)
	{
		map(4471, 3145, 1325, 551, 160 - less); before = heap_free; players_here = 4;
		n64_map_home_free_part(&size); place = (void *)size;
		game(8);
		if (less == 150) { EXPECT(!made && !entry); play(); EXPECT(told[0] == 1 && told[3] == 1); n64_bots_module_end(); continue; }
		EXPECT(made == 8 && path_state && !module && heap_free == (long)before - records_bytes); whole(3145);
		EXPECT(n64_map.bots >= (unsigned long)(module_bytes + path_bytes) && (byte *)path_state == level + 551 * KB + ((module_bytes + 63) & ~63));
		EXPECT(!((uintptr_t)path_state & 63) && all(level + 551 * KB, 0x55, module_bytes) && !module_home);
		n64_map_home_free_part(&size); EXPECT(size == (unsigned long)place); /* (the display's part as it was) */
		/* (the first frame: the rest to the heap, none of it theirs) */
		size = n64_map.held; n64_map_give_back();
		EXPECT(size == 1325 * KB - 551 * KB - n64_map.bots && (byte *)path_state + path_bytes <= n64_map.home + n64_map.home_size);
		/* (the map begun again: the level in its place, the bots in theirs; a larger level is not put over them) */
		EXPECT(n64_map_held_take(level_bytes) == level && !n64_map_held_take(551 * KB + 64)); n64_bots_create_players(); EXPECT(made == 8);
		play(); EXPECT(!told[0]);
		n64_bots_module_end(); EXPECT(heap_free == (long)before && !n64_bots_path_room && !path_state);
		/* (a game with no bots on the map still there, then one with bots: their bytes again) */
		game(0); EXPECT(!made && !entry && heap_free == (long)before); play(); EXPECT(!told[0]);
		game(8); EXPECT(made == 8 && heap_free == (long)before - records_bytes); whole(3145); n64_bots_module_end();
	}

	/* a map that leaves the heap room, its level in the heap: the bots there too, and what is held stays the 640 HUD's */
	map(4471, 2331, 830, 0, 894); before = heap_free;
	game(8); EXPECT(made == 8 && module && path_state && path_state != n64_bots_path_room && !n64_map.bots && n64_map_held() == 830 * KB);
	EXPECT(heap_free == (long)before - module_bytes - path_bytes - records_bytes); n64_bots_module_end(); EXPECT(heap_free == (long)before);
	/* ... no bots: nothing taken */
	lines[0] = 0; game(0); EXPECT(heap_free == (long)before && !n64_map.bots && n64_map.held == 830 * KB && !lines[0]); play(); EXPECT(!told[0]);

	/* such a map with the heap used up: the HUD's spare goes first, then the held end, and the 640 HUD does not count it */
	map(4471, 2331, 830, 0, 20); heap_spare = 200 * KB;
	game(8); EXPECT(made == 8 && module && !heap_spare && !n64_map.bots); n64_bots_module_end();
	map(4471, 2331, 830, 0, 100); before = heap_free;
	game(8); EXPECT(made == 8 && !module && path_state && n64_map.bots && !n64_map_held() && heap_free == (long)before - records_bytes); whole(2331);
	n64_bots_module_end(); EXPECT(heap_free == (long)before);

	/* nothing held: bots without paths before no bots; no bots: said to each player, once */
	map(4471, 4471, 0, 0, 110); game(8); EXPECT(made == 8 && module && !path_state); n64_bots_module_end();
	map(4471, 4471, 0, 0, 60); before = heap_free; players_here = 2;
	game(8); EXPECT(!made && !entry && heap_free == (long)before && !told[0]);
	play(); EXPECT(told[0] == 1 && told[1] == 1 && !told[2]); n64_bots_actions(NULL); EXPECT(told[0] == 1);
	/* ... and of the next game, which had none to begin with, nothing */
	game(8); game(0); play(); EXPECT(told[0] == 1);
	/* the held end too small for them both: the heap */
	map(4471, 3145, 640, 551, 200); game(8); EXPECT(made == 8 && module && path_state && !n64_map.bots); whole(3145); n64_bots_module_end();
	/* no room for the records: as no module, all given back */
	map(4471, 3145, 1325, 551, 60); before = heap_free; records_bytes = 70 * KB;
	game(8); EXPECT(!made && !entry && heap_free == (long)before); play(); EXPECT(told[0] == 1);
	printf("fine\n");
	return 0;
}
'''


def cut(text, start, end):
    at = text.index(start)
    return text[at:text.index(end, at) + len(end)]


def function(text, name):
    found = re.search(r'^(?:static )?(?:__attribute__\(\(.*?\)\) )?[\w ]+[ *]' + name + r'\([^;{]*\)\n\{.*?^\}\n', text, re.M | re.S)
    assert found, name
    return found.group(0)


def program(plant=None):
    game, stub, module = ((GAME / name).read_text(encoding='latin-1') for name in ('n64_game.c', 'n64_bots_stub.c', 'n64_bots_module.h'))
    if plant:
        old, new = plant
        assert (game + stub).count(old) == 1, old
        game, stub = game.replace(old, new), stub.replace(old, new)
    home = 'struct n64_map_header { unsigned long image_size; };\n' + cut(game, 'static struct\n{\n\tchar name[32];', '} n64_map;\n')
    home += ''.join(function(game, name) for name in ('n64_map_home_free_part', 'n64_map_give_back', 'n64_map_held_take', 'n64_map_held_bots',
                                                      'n64_map_held_bots_keep', 'n64_map_held')).replace('(realloc)', 'home_cut')
    bots = cut(module, 'struct n64_bots_entries\n', '};\n') + 'void *n64_bots_path_room;\n'
    bots += cut(stub, '/* the module while it is loaded', 'static boolean bots_left_out;\n')
    code = ''.join(function(stub, name) for name in ('n64_bots_module_end', 'held_module', 'n64_bots_begin', 'n64_bots_create_players',
                                                     'tell_left_out', 'n64_bots_actions'))
    code = re.sub(r'\bmalloc\(', 'heap_take(', re.sub(r'\bfree\(', 'heap_give(', code))
    return STUBS + home + bots + code + MODULE


@unittest.skipUnless(CC, 'no C compiler')
class BotsMemory(unittest.TestCase):
    def play(self, plant=None):
        with tempfile.TemporaryDirectory() as folder:
            source, binary = Path(folder) / 'bots.c', Path(folder) / 'bots'
            source.write_text(program(plant), encoding='latin-1')
            built = subprocess.run([CC, '-std=gnu11', '-w', '-g', '-O1', '-o', str(binary), str(source)], capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr[:3000])
            return subprocess.run([str(binary)], capture_output=True, text=True, timeout=60)

    def test_the_bots_have_their_memory(self):
        done = self.play()
        self.assertEqual((done.returncode, done.stdout), (0, 'fine\n'), done.stderr)

    def test_the_module_is_gone_before_its_place_is_written(self):
        """the bots' module ends before the map's image goes there, and before the home counts its bytes as free"""
        def ends_first(game):
            load, free = (function(game, name) for name in ('n64_map_load', 'n64_game_free_map'))
            end = 'n64_bots_module_end();'
            return (end in load and load.index(end) < load.index('n64_map.image = NULL;') and
                    end in free and free.index(end) < min(free.index(text) for text in ('n64_map.bots = 0;', 'n64_map_take_back(', 'n64_map.image = NULL;')))

        game = (GAME / 'n64_game.c').read_text(encoding='latin-1')
        self.assertTrue(ends_first(game))
        parts = game.split('\tn64_bots_module_end();\n')
        self.assertEqual(len(parts), 3)
        for left_out in (0, 1):
            self.assertFalse(ends_first(parts[0] + ('' if left_out == 0 else '\tn64_bots_module_end();\n') + parts[1] +
                                        ('' if left_out == 1 else '\tn64_bots_module_end();\n') + parts[2]))

    def test_planted_faults_are_found(self):
        for name, plant in {
            'the level counts as if the bots were not after it':
                ('return n64_map.home + n64_map.home_size - n64_map.held - n64_map.bots - n64_map.level;',
                 'return n64_map.home + n64_map.home_size - n64_map.held - n64_map.level;'),
            'a larger level is put over the bots':
                ('size > n64_map.level + (n64_map.bots ? 0 : n64_map.held)', 'size > n64_map.level + n64_map.bots + n64_map.held'),
            'the display gets the bots\' bytes':
                ('kept = n64_map.level + n64_map.bots + n64_map.held;', 'kept = n64_map.level + n64_map.held;'),
            'the bytes stay held and go to the heap':
                ('\t\tn64_map.held -= size - n64_map.bots;\n', ''),
            'the 640 HUD counts them where the bots lie before':
                ('!n64_map.level && !n64_map.bots ? n64_map.held : 0', '!n64_map.level ? n64_map.held : 0'),
            'every map\'s bots in the held end':
                ('|| !(n64_map.level || last))', ')'),
            'the path memory over the module':
                ('n64_bots_path_room = home + size;', 'n64_bots_path_room = home + path;'),
            'the path memory not kept':
                ('n64_map_held_bots_keep(size + path);', 'n64_map_held_bots_keep(size);'),
            'the home freed with the module':
                ('\t/* (the home is the map\'s: nothing for n64_module_free) */\n\tn64_module_forget(found);\n', '\tmodule = found;\n\tn64_module_forget(found);\n'),
            'the held end never the last way':
                ('found = held_module(file, &address, &resident, TRUE);', 'found = NULL;'),
            'the held end not the first way':
                ('found = held_module(file, &address, &resident, FALSE);', 'found = NULL;'),
            'nothing said without the module':
                ('no bots");\n\t\t\tbots_count = 0;\n\t\t\tbots_left_out = TRUE;\n\t\t\treturn;\n\t\t}\n\t\tentry =', 'no bots");\n\t\t\tbots_count = 0;\n\t\t\treturn;\n\t\t}\n\t\tentry ='),
            'said again each tick':
                ('\tbots_left_out = FALSE;\n\tfor (i = 0; i < 4; i++)', '\tfor (i = 0; i < 4; i++)'),
            'said of a game with none asked for':
                ('\tn64_bots_path_room = NULL;\n\tbots_left_out = FALSE;\n', '\tn64_bots_path_room = NULL;\n'),
        }.items():
            with self.subTest(name):
                self.assertNotEqual(self.play(plant).returncode, 0)


if __name__ == '__main__':
    unittest.main()
