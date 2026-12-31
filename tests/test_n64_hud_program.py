"""HUD STYLE ORIGINAL's program parts that need no display, built for this
computer from the port's own source: its text face and its scope's module give
way to all that finds the heap short, before it is refused, and come back later;
a font that the cartridge does not have stops nothing; a map converted before the redrawn sets
shows its averaged one in every picture and style; the button a prompt names is
the one the game reads, with a two-controller scheme's second controller and
without it; a long pickup prompt or message is broken into lines inside the
view, and a message that has no line there runs out all the same."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tools.n64 import hud

ROOT = Path(__file__).resolve().parents[1]
COMPILER = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
HUD, HEADER, INPUT, PAD, FONT, MENU_MEMORY, PARTICLES, RENDER = (
    (ROOT / "port/n64/src" / name).read_text(encoding="utf-8")
    for name in ("n64_hud.c", "n64.h", "n64_input.c", "xdk_input.c", "n64_font.c", "n64_menu_memory.c", "n64_particles.c", "n64_render.c"))
MESSAGING = (ROOT / "source/interface/hud_messaging.c").read_text(encoding="utf-8")
COLLISIONS = (ROOT / "source/physics/collisions.c").read_text(encoding="utf-8")
ZOOM, GAME, SCORE = ((ROOT / "port/n64/game" / name).read_text(encoding="utf-8")
                     for name in ("n64_hud_zoom_stub.c", "n64_hud_game.c", "n64_live_score_stub.c"))

COMMON = r"""
#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define EXPECT(condition) ((condition) ? (void)0 : (printf("line %d: %s\n", __LINE__, #condition), exit(1)))
#line 1
"""


def functions(source, *names):
    """functions of a C source by name, in the order given"""
    out = []
    for name in names:
        found = re.search(r"^[^\n;#/{}]*\b" + name + r"\([^;{]*\)\s*\n\{.*?\n\}\n", source, re.S | re.M)
        assert found, name
        out.append(re.sub(r"__attribute__\(\((cold|noinline)\)\) ?", "", found.group(0)))
    return "".join(out)


def between(source, first, last):
    """a source's text from first up to last"""
    start = source.index(first)
    return source[start:source.index(last, start)]


def define(source, name):
    return re.search(rf"^#define {name}\b.*$", source, re.M).group(0) + "\n"


def write_lists(folder, new, count):
    """the lists of a map with so many HUD images as the converter writes them now, or as version 0.9.0's did"""
    names, wide = [f"{k:016x}" for k in range(count)], [f"{k + 16:016x}" for k in range(count)]
    (folder / "hud").mkdir()
    if new:
        exporter = hud.HudExporter(None, None, "a", folder)
        exporter.count = count
        exporter.names = {kind: wide if "wide" in kind else names for kind, *_ in hud.SETS}
        exporter.bytes = {kind: 77 if count else 0 for kind in exporter.names}
        exporter.art, exporter.meters = ({0: ("shape", ()), 1: ("meter", ()), 3: ("reticles", (), None)}, {1}) if count else ({}, set())
        exporter.write_lists()
    else:
        (folder / "hud/a.list").write_text("".join(f"{n}\n" for n in names))
        (folder / "hud/a-wide.list").write_text(f"#{77 if count else 0}\n" + "".join(f"{n}\n" for n in wide))
    (folder / "hud/a.subs").write_text("0 2 0 0 8 8\n" if count else "")


# the program's part that reads a map's HUD lists, from the folder that write_lists wrote them in
LISTS = r"""
#define MAXIMUM_SPRITES 256
#define MAXIMUM_PLACES 8
#define MAXIMUM_PACKED_SPRITES 8
static const char *folder;
static int style;
static float squeeze = 1.f;
static struct
{
	char map_name[32], *names, *wide_names;
	const char *set;
	int name_count, squeezed, style64, digit_pitch, place_count, packed_count, wide_name_count;
	unsigned long wide_bytes, blended[8], averaged[8], slots[8], higher[8];
	unsigned char split_of[MAXIMUM_SPRITES];
	struct { short x, y, across, sprite; } places[MAXIMUM_PLACES];
	unsigned char sprite_wide[MAXIMUM_SPRITES], has_packed[MAXIMUM_SPRITES], whole[MAXIMUM_SPRITES];
	struct { short image, sprite, s0, t0, s1, t1; } packed[MAXIMUM_PACKED_SPRITES];
} hud;
static int n64_hud_style(void) { return style; }
static float n64_render_hud_squeeze(void) { return squeeze; }
static int n64_read_numbers(const char *line, int *numbers, int count)
{
	return sscanf(line, "%d %d %d %d %d %d", numbers, numbers + 1, numbers + 2, numbers + 3, numbers + 4, numbers + 5);
}
static FILE *open_rom(const char *path, const char *mode)
{
	char name[512];

	snprintf(name, sizeof(name), "%s%s", folder, path + 4);
	return fopen(name, mode);
}
#define fopen open_rom
"""


@unittest.skipUnless(COMPILER, "needs a C compiler")
class ProgramTest(unittest.TestCase):
    def run_program(self, code, *arguments):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder, "test.c"), Path(folder, "test")
            source.write_text(COMMON + code, encoding="utf-8")
            built = subprocess.run([COMPILER, "-w", "-O1", "-std=gnu99", "-o", program, source, "-lm"], capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr[:4000])
            ran = subprocess.run([program, *map(str, arguments)], capture_output=True, text=True, timeout=60)
            self.assertEqual(ran.returncode, 0, ran.stdout[-2000:] + ran.stderr[-2000:])
            return ran.stdout

    def test_the_face_and_the_scope_give_way_to_a_model(self):
        self.run_program(r"""
/* a heap by its free bytes alone. (The scope's module has the one loader here
that drops no model: n64_module_load_spare) */
#define NONE -1
static long heap = 300 * 1024;
static int faces, modules, dropped, zoomed = 1, projectiles, style64;
#define MAXIMUM_SPRITES 256
static struct
{
	int recording, squeezed;
	const void *tmem_pixels;
	unsigned char split_of[MAXIMUM_SPRITES], sprite_wide[MAXIMUM_SPRITES];
	unsigned long split_loaded;
	unsigned short held[MAXIMUM_SPRITES];
	void *sprites[MAXIMUM_SPRITES];
} hud;
#define HUD_PACKING 1
typedef void rspq_block_t;
static struct { rspq_block_t *block; } uploads[4];
static int upload_count, blocks, seconds;
static void rspq_block_free(rspq_block_t *block) { blocks--; }
#define rdpq_call_deferred(function, argument) (function)(argument)
/* (split screen's second sprites, of 2 KB, of images 7 and 9; 8 is a sprite that the HUD needs) */
static void sprite_free(void *sprite) { EXPECT(sprite != &hud.sprites[8] && !blocks); seconds--, heap += 2 * 1024; }
static void load_seconds(void)
{
	hud.split_of[7] = 255, hud.split_of[9] = 1, hud.sprites[8] = &hud.sprites[8], hud.split_loaded = 4 * 1024;
	hud.sprites[255] = hud.sprites[1] = &hud, seconds = 2, heap -= 4 * 1024;
	upload_count = 3, blocks = 2, uploads[0].block = uploads[2].block = &hud;
}
/* (the live score's module and letters, 9 KB, and its recordings, 3 KB) */
static int score, score_wait;
static void load_score(void) { score = 1, heap -= 12 * 1024; }
static int n64_live_score_give_back(void) { return score ? score = 0, heap += 12 * 1024, 1 : 0; }
static void n64_live_score_release(void) { n64_live_score_give_back(); }
static unsigned long n64_live_score_bytes(void) { return score * 12 * 1024; }
struct n64_font { int bytes; };
static struct n64_font a_face;
static struct n64_font *text_face;
static int text_face_is = -1;
static unsigned long text_face_bytes;
static long n64_heap_free(void) { return heap; }
static int n64_heap_has(unsigned long size) { return heap >= (long)size; }
#define TRY_VIEWS 120
#define FALSE 0
""" + define(HEADER, "N64_HUD_SPARE_MARGIN") + define(SCORE, "SCORE_ROOM") +
            functions(SCORE, "n64_live_score_give_way").replace("module", "score").replace("wait", "score_wait") + r"""
static void n64_hud_forget_recordings(void) { dropped++; }
static void rspq_wait(void) {}
static int tried, no_file;
static struct n64_font *n64_font_load(const char *name)
{
	tried++;
	if (no_file)
		return NULL;
	faces++, heap -= 9 * 1024;
	return &a_face;
}
static void n64_font_free(struct n64_font *font) { faces--; heap += 9 * 1024; }
static void n64_render_hud_size(int *w, int *h) { *w = 640; *h = 240; }
/* (the scope's textures: 1 KB, in the module's first view) */
static int textures;
static int scope_prepare(int many, unsigned long margin) { heap -= textures ? 0 : 1024, textures = 1; return 1; }
static void scope_release(void) { heap += 1024, textures = 0; }
struct n64_hud_zoom_entries { int (*prepare)(int, unsigned long); void (*release)(void); };
static const struct n64_hud_zoom_entries scope_entries = {scope_prepare, scope_release};
static void *n64_module_load_spare(const char *path, const char *name, unsigned long margin, void **address)
{
	if (heap < 11 * 1024 + (long)margin)
		return NULL;
	modules++, heap -= 11 * 1024;
	*address = (void *)&scope_entries;
	return &modules;
}
static void n64_module_free(void *module)
{
	if (module == &projectiles)
		projectiles = 0, heap += 7 * 1024;
	else
		modules--, heap += 11 * 1024;
}
/* (the displays on the weapons, a module of 17 KB with a hold of its own) */
static int displays;
static int n64_weapon_details_give_back(void) { return displays ? displays = 0, heap += 17 * 1024, 1 : 0; }
static unsigned long n64_weapon_details_bytes(void) { return displays ? 17 * 1024 : 0; }
static void n64_weapon_details_release(void) { n64_weapon_details_give_back(); }
static int main_get_window_count(void) { return 1; }
static int player_control_get_zoom_level(short player) { return zoomed ? 0 : NONE; }
static int n64_hud64_scope_frames, n64_hud_zoom_on, ready, refused;
static void *module;
static const struct n64_hud_zoom_entries *entry;
static unsigned long module_bytes;
#define ZOOM_MODULE "zoom"
#define N64_HUD_ZOOM_ENTRIES "entries"
""" + define(ZOOM, "ZOOM_ROOM") + functions(ZOOM, "n64_hud_zoom_release", "n64_hud_zoom_give_back", "n64_hud_zoom_bytes") +
            define(HUD, "TEXT_FACE_ROOM") + between(HUD, "#define SPARE_GIVEN_BACK_VIEWS", "static __attribute__((cold)) void free_text_face") +
            functions(HUD, "free_text_face", "free_split_sprites", "give_back_own_spare", "n64_hud_give_back_spare", "n64_hud_spare_bytes",
                      "spare_room", "n64_hud_give_back_score", "n64_hud_set_text_face", "n64_hud_release_spare") +
            functions(ZOOM, "n64_hud_zoom_prepare") + r"""
static void *projectile_module, *projectile_full_module;
static const void *n64_projectiles_entry, *n64_projectiles_full_entry;
static unsigned long projectile_hold, projectile_frame;
static int projectile_gives;
static void n64_render_gather_again(void) {}
""" + define(PARTICLES, "PROJECTILE_HOLD_FRAMES") + functions(PARTICLES, "n64_projectiles_give_back") + r"""
static void view(void)
{
	n64_hud_set_text_face(style64 ? -1 : 0);
	if (style64)
		n64_hud_zoom_release();
	else
		n64_hud_zoom_prepare(0);
}
/* a model as the loader does it: what is optional first, else refused */
static int model(long size)
{
	while (heap < size + N64_HUD_SPARE_MARGIN)
		if (!n64_projectiles_give_back())
			return 0;
	return 1;
}
int main(void)
{
	long whole = heap, size;

	/* (a map's load gives the projectiles' module back, and nothing of the HUD
	was recorded yet: hud.recording is 0) */
	n64_projectiles_give_back();
	EXPECT(!n64_hud_spare_bytes());
	/* (the displays on the weapons, loaded since, stay in: the first view's
	late give-back is not theirs) */
	displays = 1, heap -= 17 * 1024;
	view(), hud.recording = -1, view();
	EXPECT(displays);
	displays = 0, heap += 17 * 1024;
	EXPECT(faces == 1 && modules == 1 && text_face && n64_hud_zoom_on == 0 && ready);
	/* (what giving them back frees) */
	EXPECT(n64_hud_spare_bytes() == whole - heap && whole - heap == 21 * 1024);
	/* (the room has them still; a model that fits beside them leaves them) */
	EXPECT(model(heap - N64_HUD_SPARE_MARGIN) && faces == 1 && modules == 1);
	/* (while a view's HUD is recorded nothing it draws with goes) */
	hud.recording = 0;
	size = heap - N64_HUD_SPARE_MARGIN + 1;
	EXPECT(!model(size) && faces == 1 && modules == 1);
	hud.recording = -1;
	/* (but at the start of the next view's) */
	dropped = 0, view();
	EXPECT(faces == 0 && modules == 0 && dropped && heap == whole);
	n64_hud_release_spare(), view();
	EXPECT(faces == 1 && modules == 1);
	dropped = 0;
	EXPECT(model(size) && faces == 0 && modules == 0 && !text_face && !entry && !ready && dropped);
	EXPECT(heap == whole && !n64_hud_spare_bytes());
	/* (neither is back in the next views, though there is room: a hold) */
	for (int i = 0; i < SPARE_GIVEN_BACK_VIEWS - 1; i++)
	{
		if (i == 5)
			zoomed = 0;
		if (i == 9)
			zoomed = 1;
		view();
		EXPECT(faces == 0 && modules == 0 && !ready);
	}
	view();
	EXPECT(faces == 1 && modules == 0 && n64_hud_spare_bytes() == whole - heap);
	zoomed = 0, view(), zoomed = 1, view();
	EXPECT(faces == 1 && modules == 1 && ready);
	/* (the projectiles' module goes in the same call; the hold is longer) */
	projectile_module = &projectiles, projectiles = 1, heap -= 7 * 1024;
	/* (split screen's second sprites too, what was made from them first, and the
	live score; not while a view's HUD is recorded) */
	load_seconds(), load_score(), dropped = 0;
	hud.recording = 1;
	EXPECT(!n64_hud_give_back_spare() && seconds == 2 && spare_asked && n64_hud_spare_bytes() == whole - heap - 7 * 1024);
	/* (the displays on the weapons count with them, and wait for no HUD) */
	displays = 1, heap -= 17 * 1024;
	EXPECT(n64_hud_spare_bytes() == whole - heap - 7 * 1024 && n64_hud_give_back_spare() && !displays && seconds == 2);
	hud.recording = -1, spare_asked = 0;
	EXPECT(n64_projectiles_give_back() && !projectiles && !faces && !modules && !seconds && !score && dropped && heap == whole);
	EXPECT(!upload_count && !hud.split_loaded && !hud.sprites[1] && !hud.sprites[255] && hud.sprites[8]);
	EXPECT(n64_hud_spare_hold == 2 * SPARE_GIVEN_BACK_VIEWS);
	EXPECT(!n64_projectiles_give_back());
	/* (the live score alone, for a display; not while a view's HUD is recorded) */
	load_score(), hud.recording = 1;
	EXPECT(!n64_hud_give_back_score() && score);
	hud.recording = -1;
	EXPECT(n64_hud_give_back_score() && !score && score_wait == TRY_VIEWS && heap == whole && !n64_hud_give_back_score());
	EXPECT(n64_hud_spare_hold == 2 * SPARE_GIVEN_BACK_VIEWS);
	/* (the displays alone: the others' hold is as it was) */
	displays = 1, heap -= 17 * 1024;
	EXPECT(n64_projectiles_give_back() && heap == whole && n64_hud_spare_hold == 2 * SPARE_GIVEN_BACK_VIEWS);
	displays = 1, heap -= 17 * 1024;
	/* (another map: at once; a heap at the margin: none, and none is dropped) */
	load_seconds(), load_score(), n64_hud_release_spare();
	EXPECT(!seconds && !score && heap == whole && !n64_hud_spare_hold);
	view();
	EXPECT(faces == 1 && modules == 1);
	style64 = 1, view();
	EXPECT(faces == 0 && modules == 0 && heap == whole);
	/* (a cartridge without the face's file: looked for once, and the scope is there) */
	style64 = 0, no_file = 1, tried = 0, n64_hud_release_spare();
	for (int i = 0; i < 9; i++)
		view();
	EXPECT(tried == 1 && faces == 0 && modules == 1 && ready);
	n64_hud_release_spare(), no_file = 0;
	heap = N64_HUD_SPARE_MARGIN + 1024;
	for (int i = 0; i < 3 * SPARE_GIVEN_BACK_VIEWS; i++)
		view();
	EXPECT(faces == 0 && modules == 0 && heap == N64_HUD_SPARE_MARGIN + 1024);
	/* (the live score in memory before the face or before the zoom: the face, the scope and a second sprite of 2 KB
	get what they get without it, in every heap; it stays where they fit beside it) */
	int kept = 0, gone = 0;
	for (long room = N64_HUD_SPARE_MARGIN - 1024; room < N64_HUD_SPARE_MARGIN + 48 * 1024; room += 256)
	{
		int got[3][3];

		for (int with = 0; with < 3; with++)
		{
			n64_hud_release_spare(), heap = room, score_wait = zoomed = 0;
			for (int step = 1; step < 4; step++)
			{
				if (step == with && !n64_hud_spare_hold && heap >= 12 * 1024 + N64_HUD_SPARE_MARGIN)
					load_score();
				zoomed = step > 1;
				if (step < 3)
					view();
			}
			got[with][0] = faces, got[with][1] = modules && ready, got[with][2] = spare_room(2 * 1024);
			EXPECT(!memcmp(got[0], got[with], sizeof(got[0])));
			kept += score, gone += score_wait == TRY_VIEWS;
		}
	}
	EXPECT(kept && gone);
	return 0;
}
""")

    def test_nothing_is_refused_room_while_they_are_in(self):
        # (load_model as far as its textures: a projectile's model, one past the game's range, an actor's)
        start = RENDER.index("static int load_model(int index, int tier, int gun_first)\n")
        end = "\t\t\trefuse_model_load(index, b);\n\t\t\treturn 0;\n\t\t}\n"
        load = RENDER[start:RENDER.index(end, start)] + end + "\t}\n\treturn 1;\n}\n"
        code = r"""
#include <sys/stat.h>
typedef struct { int bytes; } sprite_t;
typedef struct { int count; } rspq_block_t;
struct model_record { unsigned long vertex_bytes, index_bytes; int far_first, far_count, first_batch; char data_name[16]; };
struct model_batch { int texture, flags; };
struct loaded_model
{
	unsigned char *data;
	rspq_block_t **setups, **blocks;
	unsigned long last_drawn, texture_refused, far_refused, far_bytes, tier_drawn, push_held;
	unsigned char tier, arms, gun_first;
};
static struct
{
	struct { int model_count, texture_count; } *header;
	struct model_record *models;
	struct model_batch *batches;
	struct loaded_model *loaded;
	sprite_t **sprites;
	unsigned long *texture_size, loaded_bytes, texture_bytes, far_bytes, reads, first_pass_wait, give_way_held;
	unsigned char *runs;
	int missing;
} models;
static struct { unsigned long frame_index; int players, horizon_unwanted; } renderer = {1000, 1};
enum { N64_TIER_FIRST_PERSON, N64_TIER_ACTOR, N64_TIER_ITEM, N64_TIER_OBSTACLE };
#define RUN_HEAD 0x80
#define MODEL_CACHE_BYTES (4 << 20)
#define PROJECTILE_CACHE_BYTES 0
#define debugf(...) ((void)0)
/* a heap by its free bytes, none of its pieces larger than piece; the face and
the scope in it (spare), the displays on the weapons (displays), the module of
the projectiles (tracers) */
static long heap, piece, need_texture;
static int spare, displays, score, tracers, holds, refusals, not_tried, dropped, loading_lowest, loading_far;
#define SPARE (21 * 1024)
#define TRACERS (12 * 1024)
#define DISPLAYS (17 * 1024)
#define SCORE (10 * 1024)
static unsigned long n64_heap_free(void) { return heap; }
static int n64_heap_has(unsigned long size) { return heap >= (long)size && piece >= (long)size; }
static int n64_weapon_details_give_back(void)
{
	return displays ? heap += DISPLAYS, piece += DISPLAYS, displays = 0, 1 : 0;
}
static int n64_hud_give_back_score(void)
{
	return score ? heap += SCORE, piece += SCORE, score = 0, 1 : 0;
}
static int n64_hud_give_back_spare(void)
{
	n64_hud_give_back_score();
	if (!spare)
		return n64_weapon_details_give_back();
	n64_weapon_details_give_back();
	heap += SPARE, piece += SPARE, spare = 0, holds++;
	return 1;
}
static int n64_projectiles_give_back(void)
{
	int given = n64_hud_give_back_spare();

	if (tracers)
		heap += TRACERS, piece += TRACERS, tracers = 0, given = 1;
	return given;
}
static void *room(size_t size)
{
	if (heap < (long)size || piece < (long)size)
		return NULL;
	heap -= size;
	return calloc(1, size);
}
static void *memalign(size_t align, size_t size) { return room(size); }
static int n64_hud_give_back_markers(unsigned long size) { return 0; }
static unsigned long n64_hud_recordings_room(void) { return 0; }
static unsigned long n64_hud_view_model_room(unsigned long free) { return heap < 20 * 1024 ? 8 * 1024 : 0; }
static int n64_hud_view_models_wait(void) { return 0; }
static int n64_hud_packed(void) { return 1; }
static int first_person_model(int index) { return 0; }
static int lowest_held(int index) { return 0; }
static unsigned long hills;
static unsigned long horizon_bytes(void) { return hills; }
static void drop_model(int index);
static void push_out_drop(int index) { dropped++; }
static int push_out_can(int index, int tier, unsigned long needed) { return 0; }
static int push_out_may(int i, int index, int tier, int queued) { return 0; }
static int push_out_before(int i, int oldest) { return 0; }
static int push_out_choice(int index, int tier) { return -1; }
static int push_out_for_piece(int index, int tier, unsigned long size) { return 0; }
static int switched_view_model(int index) { return -1; }
static void model_missing(int out_of_heap, int tier)
{
	refusals++;
	if (out_of_heap)
		renderer.horizon_unwanted = 1;
}
static void model_not_tried(int index) { not_tried++; }
static void refuse_model_load(int index, int failed) { refusals++; }
static void rspq_wait(void) {}
static void data_cache_hit_writeback_invalidate(void *data, unsigned long size) {}
static FILE *open_direct(const char *path) { return fopen("/dev/zero", "rb"); }
static unsigned long model_texture_allocation(int texture) { return 0; }
static sprite_t *acquire_texture(int texture)
{
	if (!models.sprites[texture] && (models.sprites[texture] = room(need_texture)))
		models.texture_size[texture] = need_texture;
	return models.sprites[texture];
}
#define calloc(count, size) room((count) * (size))
""" + "".join(define(RENDER, name) for name in ("MODEL_HEAP_MARGIN", "HILLS_MODEL_HEAP_MARGIN", "PROJECTILE_MODEL_MARGIN", "FAR_MODEL_MARGIN", "PUSH_HOLD_FRAMES",
            "FRAMES_IN_FLIGHT", "FIRST_PASS_FRAMES", "VIEW_MODEL_HEAP_MARGIN", "CUSTOM_VIEW_MODEL_HEAP_MARGIN")) + functions(RENDER, "model_allocation", "model_give_way", "texture_give_way", "far_only_model") + load + r"""
#undef calloc
static struct { int model_count, texture_count; } header = {1, 1};
static struct model_record model = {24 * 1024, 6 * 1024, 1, 0, 0, "a"}, pair[2] = {{24 * 1024, 6 * 1024, 1, 0, 0, "a"}, {24 * 1024, 6 * 1024, 1, 0, 0, "b"}};
static struct model_batch batch;
static struct loaded_model loaded, both[2];
static void drop_model(int index)
{
	dropped++;
	models.loaded[index].data = NULL, models.loaded[index].far_bytes = 0;
	heap += 30 * 1024, piece += 30 * 1024;
}
static sprite_t *sprite;
static unsigned long texture;
/* the heap free for a model that needs all of it but `under` bytes */
static int load_beside(int tier, long under, long largest, int beside)
{
	loading_lowest = tier == -1, loading_far = tier == -2;
	memset(&loaded, 0, sizeof(loaded));
	models.header = (void *)&header, models.models = &model, models.batches = &batch, models.loaded = &loaded;
	sprite = NULL, models.sprites = &sprite, models.texture_size = &texture, models.loaded_bytes = models.texture_bytes = 0;
	heap = model_allocation(&model, MODEL_HEAP_MARGIN + (loading_lowest ? PROJECTILE_MODEL_MARGIN : 0) +
		(loading_far ? FAR_MODEL_MARGIN : 0)) - under;
	piece = largest ? largest : heap;
	spare = 1, displays = beside & 1, score = beside >> 1, tracers = holds = refusals = not_tried = 0;
	return load_model(0, tier < 0 ? N64_TIER_OBSTACLE : tier, 0);
}
static int load(int tier, long under, long largest) { return load_beside(tier, under, largest, 0); }
/* a near model that is `under` bytes short of its room, the margin for a level
with hills or without, beside a model drawn in this frame: by an object past the
game's range alone (its bytes: far) or by a near one */
static int load_at(int tier, int hills_there, long under, unsigned long far, int age)
{
	load_beside(N64_TIER_OBSTACLE, 0, 0, 0);
	memset(both, 0, sizeof(both));
	header.model_count = 2, models.models = pair, models.loaded = both;
	both[1].data = (void *)&batch, both[1].last_drawn = renderer.frame_index - age, both[1].far_bytes = far;
	sprite = NULL, models.loaded_bytes = models.texture_bytes = 0;
	hills = hills_there ? 100 * 1024 : 0, renderer.horizon_unwanted = dropped = refusals = 0;
	heap = model_allocation(&model, hills ? HILLS_MODEL_HEAP_MARGIN : MODEL_HEAP_MARGIN) - under;
	piece = heap, spare = displays = score = tracers = 0;
	int in = load_model(0, tier, 0);
	header.model_count = 1, hills = 0;
	return in;
}
static int load_with(int hills_there, long under, unsigned long far) { return load_at(N64_TIER_OBSTACLE, hills_there, under, far, 0); }
int main(void)
{
	need_texture = 2048;
	/* (far hills there: the smaller margin; without them the whole one) */
	EXPECT(MODEL_HEAP_MARGIN - HILLS_MODEL_HEAP_MARGIN == 32 * 1024);
	EXPECT(load_with(1, 0, 0) == 1 && !dropped && !renderer.horizon_unwanted);
	EXPECT(load_with(0, 0, 0) == 1 && !dropped && !renderer.horizon_unwanted);
	EXPECT(load_with(0, 1, 0) == 0 && !dropped && refusals == 1);
	/* (a byte short: a model that only far objects have goes, and the hills stay) */
	EXPECT(load_with(1, 1, 30 * 1024) == 1 && dropped == 1 && !refusals && !renderer.horizon_unwanted);
	/* (still short after it: the hills are asked for) */
	EXPECT(load_with(1, 30 * 1024 + 1, 30 * 1024) == 0 && dropped == 1 && refusals == 1 && renderer.horizon_unwanted);
	/* (a model that the last frame drew, and one of the frame before: only the second goes, only for a body, and only over hills) */
	for (int k = 0; k < 8; k++)
	{
		int hills_there = k & 1, body = k >> 1 & 1, age = 1 + (k >> 2);

		EXPECT(load_at(body ? N64_TIER_ACTOR : N64_TIER_OBSTACLE, hills_there, 1, 0, age) == (k == 7) && dropped == (k == 7));
	}
	EXPECT(load_at(N64_TIER_OBSTACLE, 0, 1, 0, FRAMES_IN_FLIGHT + 1) == 1 && dropped == 1);
	/* (the other one is a near object's too: it stays, and the hills go) */
	EXPECT(load_with(1, 1, 0) == 0 && !dropped && refusals == 1 && renderer.horizon_unwanted);
	dropped = renderer.horizon_unwanted = 0;
	for (int tier = -2; tier <= N64_TIER_OBSTACLE; tier++)
	{
		if (!tier)
			continue;
		need_texture = 2048;
		/* (room beside them: they stay) */
		EXPECT(load(tier, 0, 0) == 1 && spare && !refusals);
		/* (a byte short, and 21 KB: they go, and the model is in) */
		EXPECT(load(tier, 1, 0) == 1 && !spare && holds == 1 && !refusals && !not_tried);
		EXPECT(load(tier, SPARE, 0) == 1 && !spare && !refusals);
		/* (no use: refused, after them) */
		EXPECT(load(tier, SPARE + 1, 0) == 0 && !spare && refusals == 1);
		/* (the displays on the weapons first: alone where they are enough) */
		EXPECT(load_beside(tier, 0, 0, 1) == 1 && spare && displays);
		EXPECT(load_beside(tier, 1, 0, 1) == 1 && spare && !displays && !refusals);
		EXPECT(load_beside(tier, DISPLAYS, 0, 1) == 1 && spare && !displays && !refusals);
		EXPECT(load_beside(tier, DISPLAYS + 1, 0, 1) == 1 && !spare && !displays && !refusals);
		EXPECT(load_beside(tier, DISPLAYS + SPARE + 1, 0, 1) == 0 && !spare && !displays && refusals == 1);
		/* (the live score before the displays, alone where it is enough) */
		EXPECT(load_beside(tier, 0, 0, 3) == 1 && spare && displays && score);
		EXPECT(load_beside(tier, 1, 0, 3) == 1 && spare && displays && !score && !refusals);
		EXPECT(load_beside(tier, SCORE, 0, 3) == 1 && spare && displays && !score && !refusals);
		EXPECT(load_beside(tier, SCORE + 1, 0, 3) == 1 && spare && !displays && !score && !refusals);
		EXPECT(load_beside(tier, SCORE + DISPLAYS + 1, 0, 3) == 1 && !spare && !displays && !score && !refusals);
		/* (the total has the room, no piece has) */
		EXPECT(load(tier, 0, 20 * 1024) == 1 && !spare && !refusals);
		/* (the model's own room, not its texture's) */
		need_texture = 110 * 1024;
		EXPECT(load(tier, 0, 109 * 1024) == 1 && !spare && !refusals);
	}
	EXPECT(!dropped);
	return 0;
}
"""
        for cartridge in ("", "#define HALO_N64_PC_EXPANSION\n", "#define HALO_N64_PC_EXPANSION\n#define HALO_N64_CUSTOM_MAPS\n"):
            with self.subTest(cartridge=cartridge):
                self.run_program(cartridge + code)

    def test_the_hills_stay_when_a_view_jumps(self):
        """the far hills give their memory back for a body, a gun or an item without room in the second frame in a row, for
        scenery when that lasts longer than the frames in flight, for arms that are pushed out twice"""
        code = r"""
static struct { struct loaded_model { int arms; unsigned long texture_refused; } *loaded; int missing, pushed_out; } models;
static struct { unsigned long frame_index, short_first, short_last; int horizon_unwanted; } renderer = {1000};
static int loading_far, dropped;
static unsigned long hills = 1;
enum { N64_TIER_FIRST_PERSON, N64_TIER_ACTOR, N64_TIER_ITEM, N64_TIER_OBSTACLE, N64_TIER_DECORATION };
static unsigned long horizon_bytes(void) { return hills; }
static void drop_model(int index) { dropped++; }
""" + "".join(define(RENDER, name) for name in ("FRAMES_IN_FLIGHT", "ARMS_HOLD_FRAMES")) + functions(RENDER, "model_missing", "push_out_drop") + r"""
/* something without room in so many frames in a row: whether the hills go */
static int without_room(int tier, int frames)
{
	renderer.frame_index += 10, renderer.horizon_unwanted = 0;
	for (int i = 0; i < frames; i++, renderer.frame_index++)
		model_missing(1, tier), model_missing(1, tier);
	return renderer.horizon_unwanted;
}
/* the arms pushed out so many frames after the last time: whether the hills go; how long they are not asked for */
static int arms(int later, int *held)
{
	static struct loaded_model loaded[2] = {{1}, {0}};

	models.loaded = loaded, renderer.frame_index += later, renderer.horizon_unwanted = 0;
	push_out_drop(1), push_out_drop(0);
	*held = loaded[0].texture_refused - renderer.frame_index;
	return renderer.horizon_unwanted;
}
int main(void)
{
	int held;

	for (int tier = 0; tier <= N64_TIER_DECORATION; tier++)
	{
		renderer.frame_index += 10, renderer.horizon_unwanted = 0;
		model_missing(0, tier), EXPECT(!renderer.horizon_unwanted);
		loading_far = 1, model_missing(1, tier), loading_far = 0, EXPECT(!renderer.horizon_unwanted);
		model_missing(1, tier), model_missing(1, tier), EXPECT(!renderer.horizon_unwanted && models.missing == 3 * (tier + 1));
	}
	/* (what the frames in flight drew is droppable in the frame after them, for the first three tiers one frame after it) */
	for (int tier = 0; tier <= N64_TIER_DECORATION; tier++)
	{
		int frames = tier <= N64_TIER_ITEM ? 1 : FRAMES_IN_FLIGHT + 2;

		EXPECT(!without_room(tier, 1) && !without_room(tier, frames) && without_room(tier, frames + 1) && !without_room(tier, 1));
	}
	/* (a body after scenery that already waits) */
	EXPECT(!without_room(N64_TIER_OBSTACLE, 2)), model_missing(1, N64_TIER_ACTOR), EXPECT(renderer.horizon_unwanted);
	/* (every other frame is no shortage that lasts) */
	renderer.horizon_unwanted = 0;
	for (int i = 0; i < 60; i++)
		renderer.frame_index += 2, model_missing(1, N64_TIER_OBSTACLE);
	EXPECT(!renderer.horizon_unwanted);
	/* (the arms: back after the frames in flight; two players' in one jump are one time; again within 100 frames: the hills go) */
	EXPECT(!arms(0, &held) && held == FRAMES_IN_FLIGHT + 2 && !arms(1, &held) && arms(20, &held));
	EXPECT(!arms(ARMS_HOLD_FRAMES / 3, &held) && arms(ARMS_HOLD_FRAMES / 3 - 1, &held) && !arms(5000, &held));
	/* (no hills: as without them) */
	hills = 0, arms(5000, &held), EXPECT(held == ARMS_HOLD_FRAMES && dropped == 2 * 7);
	return 0;
}
"""
        self.run_program(code)
        for wrong in (("renderer.short_last + 1 <", "0 &&"), (": FRAMES_IN_FLIGHT + 1)", ": FRAMES_IN_FLIGHT)"),
                      ("tier <= N64_TIER_ITEM ? 0 :", ""), ("? 0 : F", "? 1 : F"), ("before && since > FRAMES_IN_FLIGHT + 2 &&", "before &&"),
                      ("horizon_bytes() ? FRAMES_IN_FLIGHT + 2 :", "")):
            with self.subTest(wrong=wrong):
                self.assertIn(wrong[0], code)
                with self.assertRaises(AssertionError):
                    self.run_program(code.replace(*wrong))

    def test_nothing_else_is_refused_room_while_they_are_in(self):
        self.run_program(r"""
#define debugf(...) ((void)0)
struct n64_font { int bytes; };
static struct n64_font a_font;
static long heap;
static int spare, view_models = 1, asked = 1;
static unsigned long n64_heap_free(void) { return heap; }
static int n64_heap_has(unsigned long size) { return heap >= (long)size; }
static int n64_hud_give_back_spare(void) { return spare ? spare = 0, heap += 21 * 1024, 1 : 0; }
static unsigned long n64_hud_spare_bytes(void) { return spare ? 21 * 1024 : 0; }
static void *memalign(size_t align, size_t size) { return heap >= (long)size ? calloc(1, size) : NULL; }
/* the pause screens' font */
static int hud_font_loaded = 1, pause_font_kind = -1;
static struct n64_font *hud_font = &a_font, *pause_font, *pause_small;
static float pause_font_pre, n64_icon_font_squeeze;
static float n64_render_hud_squeeze(void) { return 1.f; }
static int n64_render_screen_width(void) { return 640; }
static int n64_render_screen_height(void) { return 240; }
static struct n64_font *n64_font_load(const char *name) { return &a_font; }
static void n64_hud_pause_font_release(int late) { pause_font = NULL; }
#define PAUSE_CODE
/* the projectiles' module */
#define PROJECTILES_MODULE "a"
#define PROJECTILES_FULL_MODULE "b"
#define N64_PROJECTILES_ENTRIES "c"
#define N64_PROJECTILES_FULL_ENTRIES "d"
struct n64_projectiles_entries { void (*begin)(int, float); };
struct n64_projectiles_full_entries { int none; };
static void begin(int mode, float time) {}
static const struct n64_projectiles_entries entries = {begin};
static const struct n64_projectiles_entries *n64_projectiles_entry;
static const struct n64_projectiles_full_entries *n64_projectiles_full_entry;
static void *projectile_module, *projectile_full_module;
static int projectile_map_mode = 3, projectile_first;
static unsigned long projectile_frame, projectile_hold;
static float projectile_frame_time;
static void *n64_module_load_spare(const char *path, const char *name, unsigned long margin, void **address)
{
	if (heap < 8 * 1024 + (long)margin)
		return NULL;
	heap -= 8 * 1024;
	*address = (void *)&entries;
	return &heap;
}
/* the view models, which give way to the HUD's critical images */
static struct
{
	struct { int model_count; } *header;
	struct { void *data; } *loaded;
	unsigned long give_way_held, loaded_bytes, texture_bytes;
} models;
static unsigned long n64_hud_view_model_room(unsigned long free) { return asked; }
/* what the map's models need, those that are in counted */
#define DISPLAY_MENU 0
static struct { void *data; } level = {&heap};
static int display_mode = 1;
static long need = 500 * 1024;
static unsigned long hud_detail_models_room(void) { return need; }
static unsigned long display_own_blocks(void) { return 0; }
/* four more lists of what is near a biped, of 9 KB */
struct n64_pill_cache { char bytes[9 * 256]; };
enum { N64_PILL_CACHES = 12, N64_PILL_CACHES_MORE = 4, N64_PILL_CACHES_SPARE = 48 * 1024, TRUE = 1 };
static struct n64_pill_cache *n64_pill_caches_more;
static int n64_pill_caches_more_asked;
static struct { int actual_count; } players = {16}, *player_data = &players;
static void n64_pill_caches_empty(struct n64_pill_cache *caches, int count) {}
""" + "".join(define(PARTICLES, name) for name in ("PROJECTILE_HEAP_FREE", "PROJECTILE_HOLD_FRAMES", "PROJECTILE_REFUSED_FRAMES", "PROJECTILE_MODULE_ROOM")) +
            "".join(define(HUD, name) for name in ("PAUSE_FONT_SPARE", "PAUSE_FONT_PIECE")) +
            functions(HUD, "n64_hud_spare_memalign", "n64_hud_spare_module", "pause_font_in").replace("PAUSE_CODE ", "") +
            define(RENDER, "MATRICES_MANY") + define(RENDER, "MATRICES_MANY_SPARE") + r"""
/* a crowded level's frame matrices: three blocks of 72 KB, 1 MB beside them */
typedef struct { char bytes[64]; } T3DMat4FP;
enum { FRAMES_IN_FLIGHT = 3 };
static struct
{
	unsigned long frame_index;
	T3DMat4FP *matrices[FRAMES_IN_FLIGHT], *matrices_usual[FRAMES_IN_FLIGHT];
	int matrices_many_asked, matrix_count, players, matrix_room;
} renderer = {.players = 4, .matrix_room = 640};
static int whole_pieces, blocks_held;
/* (the spare's place gives one piece more) */
static void *malloc_uncached(size_t size)
{
	if (blocks_held >= whole_pieces + !spare)
		return NULL;
	blocks_held++;
	return &renderer;
}
static void free_uncached(void *block) { blocks_held--; }
""" + functions(RENDER, "n64_render_room_beside_models", "n64_render_many_players") + functions(PARTICLES, "projectiles_module_first", "projectiles_module_start") + r"""
static void lists(void)
{
""" + between(COLLISIONS, "\tif (!n64_pill_caches_more_asked", "\tif (n64_pill_caches_more)\n\t{\n\t\tfor (") + r"""
}
/* a map's first frames, with its models' room and the module's but `under`
bytes free: the frames until the module is in */
static int first_frames(int scope, long under)
{
	int frames = 0;

	projectile_module = projectile_full_module = NULL;
	spare = scope, projectile_first = 1, projectile_hold = projectile_frame + PROJECTILE_HOLD_FRAMES;
	models.loaded_bytes = 0, models.texture_bytes = 1024;
	heap = 1024 * 1024;
	/* (before the first model is in: asked again) */
	projectiles_module_start();
	EXPECT(!projectile_module && projectile_first && spare == scope);
	models.loaded_bytes = 40 * 1024;
	heap = need + PROJECTILE_MODULE_ROOM - models.loaded_bytes - models.texture_bytes - under;
	for (; !projectile_module; projectile_frame++, frames++)
		projectiles_module_start();
	EXPECT(!projectile_first);
	return frames;
}
static void view_models_give_way(void)
""" + functions(RENDER, "view_models_give_way").partition("\n")[2].partition("\tfor (")[0] + r"""
	view_models--;
}
int main(void)
{
	spare = 1, heap = 3000;
	EXPECT(n64_hud_spare_memalign(16, 3000) && spare && n64_hud_spare_memalign(16, 3001) && !spare && !n64_hud_spare_memalign(16, 1 << 20));
	spare = 1, heap = PAUSE_FONT_SPARE - 1, pause_font_in(0);
	EXPECT(pause_font && !spare);
	spare = 1, heap = PROJECTILE_HEAP_FREE + 8 * 1024 - 1, projectiles_module_start();
	EXPECT(projectile_module && !spare && projectile_full_module && !projectile_hold);
	projectile_module = projectile_full_module = NULL;
	spare = 1, heap = PROJECTILE_HEAP_FREE + 16 * 1024 - 1, projectiles_module_start();
	EXPECT(projectile_module && !spare && projectile_full_module);
	/* (the map's first frames. Room beside every model: at once, and they stay) */
	EXPECT(first_frames(1, 0) == 1 && spare && first_frames(0, 0) == 1);
	/* (they alone in its way: they go, and it comes as early) */
	EXPECT(first_frames(1, 1) == 1 && !spare && first_frames(1, 21 * 1024) == 1 && !spare);
	/* (no use: they stay, and it waits) */
	EXPECT(first_frames(1, 21 * 1024 + 1) == PROJECTILE_HOLD_FRAMES + 1 && spare);
	EXPECT(first_frames(0, 1) == PROJECTILE_HOLD_FRAMES + 1);
	/* (more than 12 players: a frame's matrices, or objects are left out. The font and the scope count as free) */
	#define MANY (sizeof(T3DMat4FP) * MATRICES_MANY * FRAMES_IN_FLIGHT + MATRICES_MANY_SPARE)
	#define ASK (renderer.matrix_room = 640, renderer.matrices_many_asked = blocks_held = 0, n64_render_many_players(), renderer.matrix_room)
	spare = 1, whole_pieces = 3, heap = MANY - 21 * 1024;
	EXPECT(ASK == MATRICES_MANY && spare && blocks_held == 3);
	heap--;
	EXPECT(ASK == 640 && spare && !blocks_held);
	spare = 0, heap = MANY - 1;
	EXPECT(ASK == 640 && !blocks_held);
	/* (no piece for the third: once more without them) */
	spare = 1, whole_pieces = 2, heap = MANY;
	EXPECT(ASK == MATRICES_MANY && !spare && blocks_held == 3);
	spare = 1, whole_pieces = 1;
	EXPECT(ASK == 640 && !spare && !blocks_held);
	/* (the lists of a game with more than 12 players) */
	spare = 1, heap = 9 * 1024 + N64_PILL_CACHES_SPARE, lists();
	EXPECT(n64_pill_caches_more && spare);
	n64_pill_caches_more = NULL, n64_pill_caches_more_asked = 0, heap--, lists();
	EXPECT(n64_pill_caches_more && !spare);
	n64_pill_caches_more = NULL, n64_pill_caches_more_asked = 0, heap = 9 * 1024 + N64_PILL_CACHES_SPARE - 1, lists();
	EXPECT(!n64_pill_caches_more && n64_pill_caches_more_asked);
	spare = 1, view_models_give_way();
	EXPECT(!spare && view_models == 1);
	view_models_give_way();
	EXPECT(view_models == 0);
	return 0;
}
""")
        # (the effects' records and pictures, a mark's triangles)
        for source, name in ((PARTICLES, "fx_record"), (PARTICLES, "pop_pictures_load"), (RENDER, "mark_on_batch")):
            with self.subTest(name=name):
                self.assertEqual(re.findall(r"(\w*)memalign\(", functions(source, name)), ["n64_hud_spare_"])
        # (a display and a level are chosen by a heap without them)
        for name, counted in (("try_high_detail", "hud_detail_may_fit()"), ("n64_render_load_level", "n64_heap_free()")):
            with self.subTest(name=name):
                body = functions(RENDER, name)
                self.assertLess(body.index("n64_hud_release_spare();"), body.index(counted))

    def test_the_hud_at_640_and_the_far_hills(self):
        """the hills go where the HUD's surfaces need their room, and only there"""
        self.run_program(r"""
#define debugf(...) ((void)0)
#define DISPLAY_GAME_HIGH 2
#define DEPTH_16_BPP 2
#define GAMMA_NONE 0
#define FMT_RGBA16 0
#define INTERLACE_OFF 0
typedef struct { int width, height, interlaced; } resolution_t;
typedef struct { void *buffer; int stride, height; } surface_t;
typedef struct { int free; } heap_stats_t;
static surface_t hud3d, game_zbuf;
static int screen_width, screen_height, hud_scale_x, hud_scale_y, hud_clear_frames, display_mode, home_in_use;
static struct { void *horizon; } level;
/* a heap by its free bytes, none of its pieces larger than piece; the hills in it */
static long heap, piece, hills;
static const long need = 500 * 1024;
static int given;
static unsigned long n64_heap_free(void) { return heap; }
static unsigned long display_own_blocks(void) { return 0; }
static unsigned long hud_detail_models_room(void) { return need; }
static void *n64_map_home_free_part(unsigned long *size) { return *size = 0, NULL; }
static unsigned long n64_map_held(void) { return 0; }
static void n64_map_held_lend(long bytes) {}
static void n64_display_lend(void *home, unsigned long size) {}
static unsigned long horizon_bytes(void) { return level.horizon ? hills : 0; }
static int horizon_give_way(unsigned long bytes)
{
	if (!level.horizon || horizon_bytes() < bytes)
		return 0;
	heap += hills, piece = heap, level.horizon = NULL, given++;
	return 1;
}
static void *heap_piece(size_t size)
{
	if (heap < (long)size || piece < (long)size)
		return NULL;
	return malloc(1);
}
static int wide_display_filters(int width, int interlaced) { return 0; }
static void display_init(resolution_t size, int depth, int buffers, int gamma, int filters) {}
static surface_t surface_alloc(int format, int width, int height) { return (surface_t){&heap, width * 2, height}; }
static void game_display_close(void) {}
static int n64_rdram_banks(void *at, unsigned long size) { return 0; }
static void zbuf_apart(int banks, int other) {}
static void n64_hud_forget_recordings(void) {}
static unsigned long hud_sprite_room(int rows, unsigned long more) { return 0; }
static void n64_hud_set_wide(int on, unsigned long room) {}
static void sys_get_heap_stats(heap_stats_t *stats) { stats->free = heap; }
""" + between(RENDER, "static const unsigned long hud_surfaces[4]", "/* what they take from the heap") + define(RENDER, "HILLS_IN_HEADROOM") +
            functions(RENDER, "hud_surfaces_on_heap", "hud_detail_held") + "#define malloc heap_piece\n" +
            functions(RENDER, "try_hud_detail") + r"""
/* `over` bytes past what the surfaces and the models need, the largest piece, hills
of so many bytes: 1 the HUD at 640x240, and 2 the hills are there still */
static int choice(long over, long largest, long bytes)
{
	unsigned long none = 0;

	heap = hud_surfaces_on_heap(&none) + need + over, piece = largest ? largest : heap;
	hills = bytes, level.horizon = bytes ? &hills : NULL, given = 0;
	int made = try_hud_detail();
	return made + (level.horizon ? 2 : 0);
}
int main(void)
{
	/* (room beside them, or short by no more than the hills' part of the headroom) */
	EXPECT(choice(0, 0, 0) == 1 && choice(-1, 0, 0) == 0);
	EXPECT(choice(0, 0, 150 * 1024) == 3 && choice(-150 * 1024, 0, 150 * 1024) == 3);
	EXPECT(choice(-HILLS_IN_HEADROOM, 0, HILLS_IN_HEADROOM + 1024) == 3);
	/* (short by more: they go where that is enough, and only there) */
	EXPECT(choice(-HILLS_IN_HEADROOM - 1, 0, HILLS_IN_HEADROOM + 1024) == 1 && given == 1);
	EXPECT(choice(-150 * 1024 - 1, 0, 150 * 1024) == 2 && !given);
	/* (no piece for a surface, with room in all or without: once more without them) */
	EXPECT(choice(0, 200 * 1024, 150 * 1024) == 1 && given == 1);
	EXPECT(choice(-1024, 200 * 1024, 150 * 1024) == 1 && given == 1);
	EXPECT(choice(0, 200 * 1024, 0) == 0 && !given);
	return 0;
}
""")

    def test_a_missing_font_stops_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            fonts = Path(folder, "fonts")
            fonts.mkdir()
            glyphs = b"H64F" + bytes((0, 9, 0, 3, 0, 1)) + bytes((0, 65, 0, 2, 0, 4, 5, 6, 0, 6, 7, 1))
            for name, sprite, places in (("whole", b"atlas", glyphs), ("no-sprite", None, glyphs), ("no-glyphs", b"atlas", None)):
                for kind, data in (("sprite", sprite), ("glyphs", places)):
                    if data:
                        (fonts / f"{name}.{kind}").write_bytes(data)
            self.run_program(r"""
typedef struct { char bytes[4]; int flags; } sprite_t;
#define SPRITE_FLAGS_OWNEDBUFFER 1
#define debugf(...) ((void)0)
#define assertf(condition, ...) EXPECT(condition)
static const char *folder;
static int short_of_heap, held;
static FILE *open_rom(const char *path, const char *mode)
{
	char name[512];

	EXPECT(!strncmp(path, "rom:", 4));
	snprintf(name, sizeof(name), "%s%s", folder, path + 4);
	return fopen(name, mode);
}
static void *memalign(size_t align, size_t size)
{
	void *p = NULL;

	EXPECT(align >= 16);
	return !short_of_heap && !posix_memalign(&p, align, size) ? held++, p : NULL;
}
static void *take(size_t size) { return short_of_heap > 1 ? NULL : (held++, malloc(size)); }
static void give(void *p) { held -= p != NULL; free(p); }
/* (libdragon's: it stops the game without the file) */
static sprite_t *sprite_load(const char *path)
{
	FILE *file = open_rom(path, "rb");
	sprite_t *sprite = memalign(16, 64);

	EXPECT(file && sprite);
	fread(sprite, 1, 5, file);
	fclose(file);
	sprite->flags = 0;
	return sprite;
}
static sprite_t *sprite_load_buf(void *buffer, int size) { return buffer; }
static void sprite_free(sprite_t *sprite) { EXPECT(!(sprite->flags & SPRITE_FLAGS_OWNEDBUFFER)); }
static int asset_loadf_into(FILE *file, int *size, void *buffer, int *needed)
{
	*needed = 64;
	return buffer && fread(buffer, 1, *size, file) == (size_t)*size;
}
static uint8_t *n64_map_home_free_part(unsigned long *size) { return NULL; }
#define fopen open_rom
#define malloc take
#define free give
""" + MENU_MEMORY[MENU_MEMORY.index("struct block"):] + between(FONT, "#define FIRST_CHARACTER", "int n64_font_height") + r"""
int main(int count, char **a)
{
	struct n64_font *font;

	folder = a[1];
	font = n64_font_load("whole");
	EXPECT(font && font->ascent == 9 && font->glyphs['A' - 32].advance == 7 && !memcmp(font->atlas, "atla", 4) && held == 2);
	n64_font_free(font);
	EXPECT(held == 0);
	EXPECT(!n64_font_load("no-sprite") && !n64_font_load("no-glyphs") && !n64_font_load("neither") && held == 0);
	for (short_of_heap = 1; short_of_heap < 3; short_of_heap++)
		EXPECT(!n64_font_load("whole") && held == 0);
	return 0;
}
""", folder)

    def test_a_map_converted_before_the_redrawn_sets(self):
        code = LISTS + functions(HUD, "set_path", "read_list", "read_set", "read_packed", "texels_across", "n64_hud_sprite_redrawn") + r"""
int main(int count, char **a)
{
	folder = a[1], style = atoi(a[2]), squeeze = atof(a[3]);
	read_set("a");
	read_packed();
	printf("%d %d", hud.name_count, hud.packed_count);
	for (int i = 0; i < hud.name_count; i++)
		printf(" %.2f%c", texels_across(i), n64_hud_sprite_redrawn(i) ? 'r' : 'a');
	hud.wide_name_count = read_list("-wide.list", &hud.wide_names, &hud.wide_bytes);
	printf(" %d %lu %c", hud.wide_name_count, hud.wide_bytes, hud.wide_names ? hud.wide_names[14] : '-');
	return 0;
}
"""
        # (sprites, packed ones, each sprite's texels across and whether it is redrawn, the full-width set. The last is
        # the reticles': redrawn in HUD STYLE 64's set too)
        same = "4 1 1.00a 1.00a 1.00a 1.00a 4 77 1"
        style64 = "4 1 1.00a 1.00a 1.00a 1.00r 4 77 1"
        for new, style, squeeze, expected in (
                (False, 0, 1.0, same), (False, 0, 0.75, same), (False, 1, 1.0, same), (False, 1, 0.75, same),
                (True, 1, 1.0, style64), (True, 1, 0.75, style64), (True, 0, 1.0, "4 1 1.00r 1.00r 1.00a 1.00r 4 77 1"),
                (True, 0, 0.75, "4 0 0.75r 0.75r 1.00a 0.75r 4 77 1")):
            with self.subTest(new=new, style64=style, squeeze=squeeze), tempfile.TemporaryDirectory() as folder:
                write_lists(Path(folder), new, 4)
                self.assertEqual(self.run_program(code, folder, style, squeeze), expected)

    def test_the_starts_of_a_map_leave_the_heap_as_it_was(self):
        # (a map without HUD images, a Custom Edition's: its lists have no names, and the fallback reads a second one)
        code = r"""
static int held;
static void *take(void *block, size_t size) { held += !block; return realloc(block, size); }
static void give(void *block) { held -= block != NULL; free(block); }
#define malloc(size) take(NULL, size)
#define realloc take
#define free give
#define METER_BLOCK 0
#define debugf(...) ((void)0)
static struct { void *buffer; } blip;
static void *meter_block = &blip;
static unsigned map_generation;
static int meter_too_large;
static void *malloc_uncached_aligned(int align, int size) { return NULL; }
static void place_meters(int first) {}
static void make_blip(void) {}
static void release_sprites(void) {}
static void n64_hud_release_spare(void) {}
static void n64_hud64_release(void) {}
""" + LISTS.replace("} hud;", "\tstruct { void *buffer; } blip;\n\tint wide;\n} hud;") + functions(
            HUD, "set_path", "read_list", "read_set", "read_packed", "n64_hud_release", "n64_hud_set_map", "n64_hud_set_wide") + r"""
int main(int count, char **a)
{
	int images = atoi(a[4]);

	folder = a[1], style = atoi(a[2]), squeeze = atof(a[3]);
	for (int start = 0; start < 10; start++)
	{
		n64_hud_set_map("a");
		EXPECT(hud.name_count == images && held == (images > 0) && !hud.names == !images);
		/* (a display 640 across, refused, taken, and given back) */
		n64_hud_set_wide(1, 0);
		EXPECT(!hud.wide && held == (images > 0));
		n64_hud_set_wide(1, 1);
		EXPECT(hud.wide == (images > 0) && held == 2 * (images > 0));
		if (start & 1)
			n64_hud_set_wide(0, 0);
	}
	n64_hud_release();
	EXPECT(!held && !hud.names && !hud.wide_names);
	return 0;
}
"""
        for new in (False, True):
            for style in (0, 1):
                for squeeze in (1.0, 0.75):
                    for images in (0, 3):
                        with self.subTest(new=new, style64=style, squeeze=squeeze, images=images), \
                                tempfile.TemporaryDirectory() as folder:
                            write_lists(Path(folder), new, images)
                            self.run_program(code, folder, style, squeeze, images)

    def test_a_prompt_names_the_button_the_game_reads(self):
        before = PAD[:PAD.index("static void pad_to_gamepad(")]
        helpers = before[before.index("static SHORT stick("):]
        names = re.findall(r"^static [^\n;=]*?\b(\w+)\([^;{]*\)\s*\n\{", helpers, re.M)
        out = self.run_program(r"""
typedef short SHORT;
typedef struct { unsigned short wButtons; unsigned char bAnalogButtons[8]; SHORT sThumbLX, sThumbLY, sThumbRX, sThumbRY; } XINPUT_GAMEPAD;
enum { XINPUT_GAMEPAD_A, XINPUT_GAMEPAD_B, XINPUT_GAMEPAD_X, XINPUT_GAMEPAD_Y, XINPUT_GAMEPAD_BLACK, XINPUT_GAMEPAD_WHITE,
	XINPUT_GAMEPAD_LEFT_TRIGGER, XINPUT_GAMEPAD_RIGHT_TRIGGER };
#define XINPUT_GAMEPAD_START 0x10
#define XINPUT_GAMEPAD_LEFT_THUMB 0x40
#define XINPUT_GAMEPAD_RIGHT_THUMB 0x80
""" + between(HEADER, "struct n64_pad\n", "/* what is kept from the first map on") +
            HEADER[HEADER.rindex("enum", 0, HEADER.index("N64_SCHEME_STANDARD,")):HEADER.index("extern struct n64_controls n64_controls[4];")] + r"""
struct n64_controls n64_controls[4];
signed char n64_input_partners[4] = {-1, -1, -1, -1};
static struct n64_pad pads[4];
void n64_input_get(int port, struct n64_pad *pad) { *pad = pads[port]; }
int n64_controls_scheme(int port) { return pads[port].style == N64_PAD_GAMECUBE ? N64_SCHEME_GAMECUBE : n64_controls[port].scheme; }
""" + "".join(line + "\n" for line in re.findall(r"^#define (?!INCL)[A-Z_]+ .*$", before, re.M)) +
            "".join(line + "\n" for line in re.findall(r"^static (?:unsigned char|struct n64_pad|int|short|float)[^\n(]*;$", before, re.M)) +
            functions(before, *names) + functions(PAD, "pad_to_gamepad") +
            (functions(INPUT, "scheme_in_use") if "scheme_in_use" in INPUT else "") +
            functions(INPUT, "n64_player_button", "n64_player_stick_name") + r"""
static int button(int c)
{
	static const char names[] = "ABZLRXYS^v<>udlr";
	static const int buttons[] = {N64_BUTTON_A, N64_BUTTON_B, N64_BUTTON_Z, N64_BUTTON_L, N64_BUTTON_R, N64_BUTTON_X, N64_BUTTON_Y,
		N64_BUTTON_START, N64_BUTTON_C_UP, N64_BUTTON_C_DOWN, N64_BUTTON_C_LEFT, N64_BUTTON_C_RIGHT, N64_BUTTON_D_UP,
		N64_BUTTON_D_DOWN, N64_BUTTON_D_LEFT, N64_BUTTON_D_RIGHT};

	return buttons[strchr(names, c) - names];
}
/* whether the game's button of that number is down in what it reads */
static int down(const XINPUT_GAMEPAD *g, int number)
{
	return number < 8 ? g->bAnalogButtons[number] > 0 : g->wButtons & (number == 12 ? 0x10 : number == 14 ? 0x40 : 0x80);
}
static void connect(int gamecube)
{
	memset(pads, 0, sizeof(pads));
	pads[0].connected = pads[1].connected = 1;
	pads[0].style = gamecube ? N64_PAD_GAMECUBE : 0;
}
int main(void)
{
	int wrong = 0, named = 0;

	for (int scheme = 0; scheme <= N64_SCHEME_COUNT; scheme++)
		for (int swap = 0; swap < 2; swap++)
			for (int partner = N64_SCHEME_IS_DUAL(scheme) ? 0 : 1; partner < 2; partner++)
				for (int number = 0; number < 16; number++)
				{
					int gamecube = scheme == N64_SCHEME_COUNT, dual = N64_SCHEME_IS_DUAL(scheme) && partner, c, read = 0;

					memset(n64_controls, 0, sizeof(n64_controls));
					n64_controls[0].scheme = gamecube ? 0 : scheme;
					n64_controls[0].swap_fire = swap;
					n64_input_partners[0] = dual ? 1 : -1;
					connect(gamecube);
					c = n64_player_button(0, number);
					/* (BACK is START's pause screen; GOLDEN STYLE zooms in n64_golden.c) */
					if (!c || number == 13 || (number == 15 && scheme == N64_SCHEME_GOLDEN_STYLE))
						continue;
					for (int pad = 0; pad <= dual; pad++)
						for (int frame = 0; frame < 40; frame++)
						{
							XINPUT_GAMEPAD g;

							connect(gamecube);
							/* (white: a press, let go) */
							pads[pad].buttons = number == 4 && frame > 1 ? 0 : button(c);
							pads[0].travel_l = gamecube && c == 'L' ? 200 : 0;
							pads[0].travel_r = gamecube && c == 'R' ? 200 : 0;
							memset(&g, 0, sizeof(g));
							pad_to_gamepad(0, &pads[0], n64_input_partners[0], &g);
							read |= down(&g, number) != 0;
						}
					named++;
					if (!read)
						wrong++, printf("scheme %d, swap %d, second controller %d: button %d is not %c\n", scheme, swap, partner, number, c);
				}
	for (int scheme = N64_SCHEME_DUAL_MODERN; scheme <= N64_SCHEME_DUAL_CLASSIC_LEFT; scheme++)
	{
		connect(0);
		n64_controls[0].scheme = scheme, n64_input_partners[0] = -1;
		if (strcmp(n64_player_stick_name(0, 1), "the Control Stick") || strcmp(n64_player_stick_name(0, 0), "the C buttons"))
			wrong++, printf("scheme %d alone looks with %s\n", scheme, n64_player_stick_name(0, 1));
	}
	EXPECT(named > 200);
	return wrong != 0;
}
""")
        self.assertEqual(out, "")

    def test_a_long_prompt_or_message_is_broken_inside_the_view(self):
        self.run_program(r"""
typedef unsigned long pixel32;
typedef float real;
typedef unsigned char boolean;
typedef unsigned short word;
typedef struct { short x0, y0, x1, y1; } rectangle2d;
typedef struct { short x, y; } point2d;
typedef struct { real alpha; } real_argb_color;
#define TRUE 1
#define FALSE 0
#define NONE -1
#define SHORT_MIN -32768
#define SHORT_MAX 32767
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#define PIN(x, a, b) ((x) < (a) ? (a) : (x) > (b) ? (b) : (x))
#define NUMBEROF(x) (sizeof(x) / sizeof(*(x)))
#define TICKS_PER_SECOND 30
#define __cdecl
#define HALO_N64
#define N64_SCHEME_GAMECUBE 10
static struct { int local_player_index; struct { rectangle2d viewport_bounds, window_bounds; } camera; } render;
static int n64_gamepad_ports[4];
static char drawn[512];
static int lowest, furthest, buttons;
static int no_face, n64_hud64_active;
static short sensor_top = SHORT_MAX;
static const void *n64_hud_text_face(void) { return no_face ? NULL : drawn; }
static pixel32 n64_hud_game_text_color(pixel32 color) { return color; }
static int n64_player_button(int port, int number) { return number == 2 ? 'B' : 0; }
static int n64_controls_scheme(int port) { return 0; }
static int local_player_count(void) { return 4; }
static real text_width(const char *text) { return 6.f * strlen(text); }
static int text_height(void) { return 9; }
static real hud_x(real x) { return x * 0.5f; }
static real hud_y(real y) { return y * 0.5f; }
static real n64_render_layout_scale_x(void) { return 0.5f; }
static real n64_render_layout_scale_y(void) { return 0.5f; }
static real n64_render_hud_squeeze(void) { return 1.f; }
static int n64_hud64_game_collect_string(const wchar_t *text) { return n64_hud64_active; }
static int n64_hud64_game_prompt(const char *name, int swap) { return 0; }
static void n64_hud64_game_collect(int kind, real alpha) {}
static void draw_string_get_color(real_argb_color *color) {}
static pixel32 real_argb_color_to_pixel32(const real_argb_color *color) { return 0; }
static short draw_string_initial_indent(void) { return 0; }
static void draw_text(const rectangle2d *bounds, const char *text) { EXPECT(!"a message drawn unbroken"); }
static void offset_rectangle2d(rectangle2d *bounds, int x, int y) {}
static int n64_hud_text_button(int x, int y, int button, int gamecube, int small, int draw) { buttons += draw; return 10; }
static void n64_hud_face_text(int x, int y, unsigned long color, const char *text)
{
	if (y > lowest)
		lowest = y, strcat(drawn, "|");
	if (x + (int)text_width(text) > furthest)
		furthest = x + (int)text_width(text);
	strcat(drawn, text);
}
#define n64_hud_text n64_hud_face_text
""" + define(GAME, "BUTTON_ACTION") + functions(GAME, "line_pitch", "button_text", "n64_hud_game_message_fits") +
            between(GAME, "static struct { short x, y, dy, button; } text_pen", "\n") + "\n" +
            functions(GAME, "state_line", "n64_hud_text_pen_reset", "n64_hud_text_pen_wrapped") + "static boolean message_line;\n" +
            between(GAME, "static struct { char name[48];", "\n") + "\n" +
            functions(GAME, "n64_hud_game_message_line", "n64_hud_game_weapon_prompt", "rasterizer_draw_unicode_string") + r"""
/* Halo's list of messages, as hud_messaging_update draws it */
struct hud_message_definition
{
	boolean valid;
	long time, item_definition_index;
	char message_offset;
	short quantity, magic_number;
	wchar_t text[64];
};
static struct { struct hud_message_definition messages[4]; } list, *datum = &list;
static struct { real_argb_color text_color; real up_time, fade_time, spacing; } settings = {{1}, 4, 1, 1}, *hud_msg_def = &settings;
struct item_definition { struct { short hud_message_index, hud_message_value_scale; } item; } an_item;
static long now_time;
static int n64_hud_text_see_through, font_index;
enum { _text_justification_left };
static long game_time_get(void) { return now_time; }
static struct item_definition *item_definition_get(long index) { return &an_item; }
static const wchar_t *hud_get_item_string(short index) { return L"Picked up %d rounds"; }
static void usprintf(wchar_t *out, const wchar_t *text, int number) { while ((*out++ = *text++)); }
static void draw_string_set_draw_mode(int font, int style, int justification, int flags, const real_argb_color *color) {}
""" + functions(MESSAGING, "compare_messages") + r"""
static void messages(int maximum_message_count, short line_top)
{
	const short line_height = 20;
	const point2d screen_point = {16, 0};
	short message_index;
	int local_player_index = 0;

	render.camera.viewport_bounds.x0 = 320;
	render.camera.window_bounds = (rectangle2d){320, 0, 640, 240};
	drawn[0] = 0, lowest = 0, furthest = 0;
""" + re.sub(r"^\t\textern .*\n", "", between(MESSAGING[MESSAGING.index("line_top += n64_wrapped;\n#endif\n"):], "\t\tqsort(",
                                            "\t\tn64_hud_text_see_through = 0;"), flags=re.M) + r"""
#endif
	EXPECT(furthest <= (640 - 16) / 2 || !printf("%s\n", drawn));
}
static void message(int i, long time, const wchar_t *text)
{
	list.messages[i] = (struct hud_message_definition){TRUE, time, NONE, 0, 0};
	usprintf(list.messages[i].text, text, 0);
}
/* a prompt in the upper right of four views, its line's left end and the
window's edges in Halo's units */
static const char *line(int left, int inset, const char *text)
{
	render.camera.viewport_bounds.x0 = 320;
	render.camera.window_bounds = (rectangle2d){320 + inset, inset, 640 - inset, 240 - inset};
	drawn[0] = 0, lowest = 0, furthest = 0, buttons = 0;
	state_line(left + inset, 60, 0, 0, text);
	EXPECT(furthest <= (640 - inset - left) / 2 && buttons == 1);
	return drawn;
}
int main(void)
{
	EXPECT(!strcmp(line(16, 0, "Hold " BUTTON_ACTION " to pick up Axe"), "|Hold  to pick up Axe") || !printf("%s\n", drawn));
	EXPECT(text_pen.dy == 0);
	EXPECT(!strcmp(line(16, 0, "Hold " BUTTON_ACTION " to pick up Plasma Cannon Of The Covenant"),
		"|Hold  to pick up| Plasma Cannon Of The|Covenant") || !strcmp(drawn, "|Hold  to pick up|Plasma Cannon Of The|Covenant") ||
		!printf("%s\n", drawn));
	/* (two lines more, of 9 rows and one between, in Halo's units) */
	EXPECT(text_pen.dy == 40);
	/* (HUD INSET: less room; a name of one word: broken, nothing of it lost) */
	line(16, 48, "Hold " BUTTON_ACTION " to swap for Plasma Cannon Of The Covenant");
	EXPECT(text_pen.dy > 40);
	line(16, 48, "Hold " BUTTON_ACTION " to pick up Superlongexperimentalweaponname");
	{
		char *to = drawn;

		for (const char *from = drawn; *from; from++)
			if (*from != '|' && *from != ' ')
				*to++ = *from;
		*to = 0;
	}
	EXPECT(!strcmp(drawn, "HoldtopickupSuperlongexperimentalweaponname") || !printf("%s\n", drawn));
	/* (a message: its lines, those under it lower by as many; short ones as they are) */
	now_time = 100;
	message(0, 90, L"Hunter died"), message(1, 95, L"WWWWWWWWWWW was killed by WWWWWWWWWWW"), message(2, 80, L"Agent died");
	messages(3, 40);
	EXPECT(!strcmp(drawn, "|WWWWWWWWWWW was killed|by WWWWWWWWWWW|Hunter died|Agent died") || !printf("%s\n", drawn));
	EXPECT(lowest == 20 + 10 + 10 + 10);
	/* (none over the motion sensor, not even a last line) */
	sensor_top = 79, messages(3, 40);
	EXPECT(!drawn[0] || !printf("%s\n", drawn));
	sensor_top = 80, messages(3, 40);
	EXPECT(!strcmp(drawn, "|WWWWWWWWWWW was killed|by WWWWWWWWWWW") || !printf("%s\n", drawn));
	/* (those without a line run out as the drawn ones do) */
	sensor_top = 0, now_time = 95 + 149, messages(3, 40);
	EXPECT(!drawn[0] && list.messages[0].valid && list.messages[0].time == 95 && !list.messages[1].valid && !list.messages[2].valid);
	now_time++, messages(3, 40);
	EXPECT(!list.messages[0].valid && list.messages[0].time == NONE);
	/* (nor does the fourth of a full list wait for a line) */
	sensor_top = SHORT_MAX, now_time = 200;
	for (int i = 0; i < 4; i++)
		message(i, 100 - 60 * (i == 2), L"Agent died");
	messages(2, 40);
	EXPECT(list.messages[1].valid && list.messages[2].valid && !list.messages[3].valid);
	/* (a control byte is no button) */
	message(0, 200, L"Agent\3died"), buttons = 0, messages(1, 40);
	EXPECT(!strcmp(drawn, "|Agent died") && !buttons);
	/* (HUD STYLE 64 has the words: no line of its is moved) */
	n64_hud64_active = 1, message(0, 200, L"WWWWWWWWWWW was killed by WWWWWWWWWWW"), messages(1, 40), n64_hud64_active = 0;
	EXPECT(!drawn[0]);
	/* (without the face: the N64's font, each line inside the view, the last where it is with a short name) */
	no_face = 1;
	for (int narrow = 0; narrow < 137; narrow += 136)
	{
		render.camera.viewport_bounds = (rectangle2d){320 + narrow, 0, 640, 240};
		drawn[0] = 0, lowest = 0, furthest = 0, buttons = 0, sensor_top = SHORT_MAX;
		n64_hud_game_weapon_prompt("PLASMA RIFLE", 1);
		EXPECT(!strcmp(drawn, "|HOLD  TO SWAP FOR|PLASMA RIFLE") || narrow || !printf("%s\n", drawn));
		EXPECT(lowest == 92 && furthest < 320 && buttons == 1 && (narrow ? sensor_top < 153 : sensor_top == 153) && (!narrow || !strcmp(drawn, "|HOLD  TO|SWAP FOR|PLASMA RIFLE") || !printf("%s\n", drawn)));
		drawn[0] = 0, lowest = 0, furthest = 0, buttons = 0, sensor_top = SHORT_MAX;
		n64_hud_game_weapon_prompt("PLASMA CANNON OF THE COVENANT FLEET", 1);
		EXPECT(strstr(drawn, "PLASMA CANNON") && strstr(drawn, "FLEET") && furthest < 320 && lowest == 92 &&
			buttons == 1);
		/* (the messages end above them) */
		EXPECT(sensor_top <= 153 - 14);
	}
	EXPECT(!strcmp(line(16, 0, "Hold " BUTTON_ACTION " to pick up Axe"), "|Hold  to pick up Axe"));
	return 0;
}
""")


if __name__ == "__main__":
    unittest.main()
