"""Which projectiles are drawn as a charged plasma shot (a ball of its true size, a flare, a trail), and those shots' trails: the
game's side gives a projectile its look by its tag (look_find, n64_projectiles_moved, port/n64/game/n64_projectiles_game.c), the
renderer's reads it out of the segment (glow, port/n64/src/n64_projectiles.c). And that every view shows it, by its ball or, while
the module that draws that is out, by a dot (port/n64/game/n64_render_game.c, port/n64/src/n64_particles.c). The game's own lines,
cut from the files, are compiled for this machine."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GAME = ROOT / 'port/n64/game/n64_projectiles_game.c'
DRAWN = ROOT / 'port/n64/src/n64_projectiles.c'
FRAME = ROOT / 'port/n64/game/n64_render_game.c'
PARTICLES = ROOT / 'port/n64/src/n64_particles.c'
CC = shutil.which('cc') or shutil.which('gcc') or shutil.which('clang')

HARNESS = r'''
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define HOT
#define NONE (-1)
#define PIN(x, low, high) ((x) < (low) ? (low) : (x) > (high) ? (high) : (x))
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(index) ((index) & 0xFFFF)
#define TAG_BLOCK_GET_ELEMENT(block, i, type) (&((type *)(block)->elements)[i])
#define csmemset memset
enum { CONTRAIL_DEFINITION_TAG = 'cont', LIGHT_DEFINITION_TAG = 'ligh' };
typedef float real;
typedef uint16_t word;
struct block { int count; void *elements; };
struct tag_reference { unsigned long group_tag; long index; };
struct object_attachment_definition { struct tag_reference type; };
struct projectile_definition { struct { struct block attachments; struct tag_reference model; } object; };
struct light_volume_frame { real length, radius_yon; struct { real alpha, red, green, blue; } color_yon; };
struct model { struct block shaders; };
struct shader { struct { int type; } base; };
struct player_datum { short local_player_index; };
struct n64_projectile_look { unsigned short definition; unsigned char parts, radius; uint32_t color; };
struct n64_particle_view { float eye[3], right[3], up[3], forward[3]; };
struct n64_projectiles_full { void (*record)(const float *, const float *, int, long); };
#define N64_PROJECTILE_LOOKS 16
static int n64_projectiles_map_mode = 1;
static const struct n64_projectiles_full *n64_projectiles_full_entry;

/* the projectiles' tags, as Halo's maps hold them: name, far alpha, a light, a trail, its model's shader (0 none, 1 solid,
2 see-through) */
static const struct { const char *name; float alpha, radius; int light, trail, model; } tags[] = { TAGS };
static long n64_charged_shot = CHARGED_TAG;
static struct player_datum *player_try_and_get(long player) { static struct player_datum it; return player ? NULL : &it; }
static const char *tag_get_name(long tag) { return tags[tag].name; }
static struct projectile_definition *projectile_definition_get(long tag)
{
	static struct object_attachment_definition attached[2];
	static struct projectile_definition it;

	it.object.attachments.elements = attached;
	it.object.attachments.count = 0;
	if (tags[tag].light)
		attached[it.object.attachments.count++].type.group_tag = LIGHT_DEFINITION_TAG;
	if (tags[tag].trail)
		attached[it.object.attachments.count++].type.group_tag = CONTRAIL_DEFINITION_TAG;
	it.object.model.index = tags[tag].model ? tag : NONE;
	return &it;
}
static struct light_volume_frame *n64_projectile_volume(long tag)
{
	static struct light_volume_frame it;

	it = (struct light_volume_frame){ .7f, tags[tag].radius, { tags[tag].alpha, .4f, 1.f, .4f } };
	return tags[tag].radius > 0.f ? &it : NULL;
}
static unsigned long n64_projectile_rgb(float r, float g, float b) { return (int)(r * 255) << 16 | (int)(g * 255) << 8 | (int)(b * 255); }
static struct { struct { struct tag_reference shader; short permutation; word pad; long unused[3]; } shader; } model_shader;
static struct model *model_definition_get(long tag)
{
	static struct model it;

	model_shader.shader.shader.index = tag;
	it.shaders = (struct block){ 1, &model_shader };
	return &it;
}
static struct shader *shader_definition_get(long tag) { static struct shader it; it.base.type = tags[tag].model; return &it; }
static int shader_type_is_transparent(int type) { return type == 2; }

/* the segment that a move leaves for the renderer */
static struct projectile_segment { uint32_t color; int radius, opacity, key, charged; } segment;
static int recorded;
#define PROJECTILE_BOLT_FRAMES 8
#define PROJECTILE_BOLT_SECONDS 0.125f
static struct { struct projectile_segment segments[8]; short slot[8]; int next; } block;
static int bolt_life;
static void n64_projectiles_segment_record(const float *from, const float *to, unsigned long color, int radius, int opacity, int key,
	int charged)
{
	segment = (struct projectile_segment){ color, radius, opacity, key, charged };
	recorded++;
}
TRAIL
LOOK
MOVED
BEGIN
/* 1: drawn as a charged shot; 2: solid where its shooter sees it, wider than a see-through glow gets there; 4: solid in
another's view */
static int drawn_as(void)
{
	const struct projectile_segment *segment_ = &segment;
	uint32_t parts = segment_->color >> 24;
	float full = PROJECTILE_GLOW_SEE + 1.f;
	int all = 0;

	for (int own = 0; own < 2; own++)
	{
		SHOT
		SOLID
		all |= !!shot | (solid ? own ? 2 : 4 : 0);
	}
	return all;
}
/* a shot's tick: from its place, by its step */
static void fly(float at[3], float x, float y, int key)
{
	float to[3] = { at[0] + x, at[1] + y, at[2] };

	n64_projectiles_charged_moved(at, to, key);
	memcpy(at, to, sizeof(to));
}
/* the places kept of the trail of the shot with the key that is at the place (0: it has none) */
static int kept(const float at[3], int key)
{
	for (int k = 0; k < CHARGED_TRAILS; k++)
		if (charged[k].count && charged[k].key == key && !memcmp(charged[k].head, at, sizeof(charged[k].head)))
			return charged[k].count;
	return 0;
}
int main(int argc, char **argv)
{
	/* every tag twice (its look found, then kept), at the bolt's speed, at LIGHT and at HEAVY: its name, whether it is drawn, how,
	with a trail, with a bolt's line */
	for (int i = 0; i < 4 * (int)(sizeof(tags) / sizeof(tags[0])); i++)
	{
		int tag = i / 4, trails = 0;
		float from[3] = { 0.f, 0.f, 0.f }, to[3] = { .5f, 0.f, 0.f };

		memset(charged, 0, sizeof(charged));
		n64_projectiles_map_mode = 1 + (i & 1);
		recorded = 0;
		n64_projectiles_moved(40, tag, 0, 1, from, to);
		for (int k = 0; k < CHARGED_TRAILS; k++)
			trails += charged[k].count > 0;
		printf("look|%s|%d|%d|%d|%d|%d\n", tags[tag].name, n64_projectiles_map_mode, recorded, recorded ? drawn_as() : 0, trails,
			(int)(segment.color >> 24 & N64_LOOK_STREAK));
	}
	/* the charged shot of a map author, its light volume see-through */
	n64_charged_shot = FAINT_TAG;
	n64_projectiles_looks_clear();
	n64_projectiles_moved(40, n64_charged_shot, 0, 1, (float[3]){ 0.f, 0.f, 0.f }, (float[3]){ .5f, 0.f, 0.f });
	printf("own|%d|%d\n", drawn_as(), segment.key >> 13);
	/* two shots side by side, 15 units a second, 30 ticks a second, for 2 seconds; the first then hits. Its trail's places at three
	ages, and how far behind the shot they lie */
	struct n64_particle_view view = { { 0.f, 0.f, 0.f }, { 0.f, 1.f, 0.f }, { 0.f, 0.f, 1.f }, { 1.f, 0.f, 0.f } };

	memset(charged, 0, sizeof(charged));
	for (int tick = 0; tick < 100; tick++)
	{
		float from[3] = { tick * .5f, 0.f, 0.f }, to[3] = { tick * .5f + .5f, 0.f, 0.f };
		float beside[3] = { tick * .5f, 9.f, 0.f }, besides[3] = { tick * .5f + .5f, 9.f, 0.f };

		if (tick < 60)
			n64_projectiles_charged_moved(from, to, 7);
		n64_projectiles_charged_moved(beside, besides, 8);
		for (int k = 0; k < CHARGED_TRAILS && (tick == 3 || tick == 59 || tick == 80 || tick == 99); k++)
			if (charged[k].count && charged[k].key == 7)
			{
				float at[3][4];

				charged_place(&view, &charged[k], 0.f, at[0]);
				charged_place(&view, &charged[k], .5f, at[1]);
				charged_place(&view, &charged[k], CHARGED_LIFE, at[2]);
				printf("trail|%d|%.3f|%.3f|%.3f|%.3f|%.3f\n", tick, at[0][2], at[1][2], at[1][3], at[2][2], at[2][3]);
			}
		charged_update(1.f / 30.f);
	}
	/* a shot that turns a corner after 1.5 s: how far its trail lies from the way it flew, at the most */
	float way[90][3], shot[3] = { 0.f, 0.f, 0.f }, most = 0.f;

	begin(1, 1.f / 30.f);
	for (int tick = 0; tick < 80; tick++)
	{
		fly(shot, tick < 45 ? .5f : 0.f, tick < 45 ? 0.f : .5f, 7);
		memcpy(way[tick], shot, sizeof(shot));
		for (int back = 0; back <= 31 && back <= tick && tick >= 45; back++)
			for (int k = 0; k < CHARGED_TRAILS; k++)
				if (charged[k].count)
				{
					float at[4];

					charged_place(&view, &charged[k], back / 30.f, at);
					most = fmaxf(most, hypotf(at[2] - way[tick - back][0], at[0] - way[tick - back][1]));
				}
		charged_update(1.f / 30.f);
	}
	printf("turn|%.3f\n", most);
	/* it hits, and the next shot has the same key: a trail of its own */
	float next[3] = { 0.f, 20.f, 0.f };

	fly(next, .5f, 0.f, 7);
	printf("again|%d|%d\n", kept(next, 7), kept(shot, 7));
	/* the module new: no trail */
	begin(1, 1.f / 30.f);
	int left = 0;
	for (int k = 0; k < CHARGED_TRAILS; k++)
		left += charged[k].count;
	printf("begun|%d\n", left);
	/* eight shots that hit one after another, the first one first; a ninth (key 20): whose trail is gone, by keys (a bit each) */
	float at[9][3] = {{0.f}};

	for (int tick = 0; tick < 25; tick++)
	{
		for (int i = 0; i < 8; i++)
		{
			at[i][2] = i;
			if (tick < 3 + i)
				fly(at[i], .5f, 0.f, i + 1);
		}
		charged_update(1.f / 30.f);
	}
	fly(at[8], .5f, 0.f, 20);
	for (int i = left = 0; i < 8; i++)
		left |= !kept(at[i], i + 1) << i;
	printf("ninth|%d|%d\n", kept(at[8], 20), left);
	/* eight in flight for a second, and a ninth that moves before them in each tick; after 1 s one hits: the trails that began
	anew, then the ninth's places before and after */
	int anew = 0, before = 0, after = 0;

	begin(1, 1.f / 30.f);
	memset(at, 0, sizeof(at));
	for (int tick = 0; tick < 50; tick++)
	{
		if (tick >= 15)
			fly(at[8], .5f, 0.f, 1);
		for (int i = 0; i < 8; i++)
		{
			at[i][2] = i + 1;
			if (i != 3 || tick < 30)
				fly(at[i], .5f, 0.f, i + 2);
			anew += tick >= 15 && (i != 3 || tick < 30) && kept(at[i], i + 2) < 2;
		}
		if (tick < 30)
			before |= kept(at[8], 1);
		after = kept(at[8], 1);
		charged_update(1.f / 30.f);
	}
	printf("full|%d|%d|%d\n", anew, before, after);
	return 0;
}
'''
# (Halo's: name, the light volume's far alpha and radius, a light, a contrail, its model's shader)
TAGS = {
    'weapons\\plasma rifle\\charged bolt': (1, .135, 1, 1, 0),
    'weapons\\plasma pistol\\bolt': (.35, .045, 1, 0, 0),
    'weapons\\plasma rifle\\bolt': (.35, .09, 1, 0, 0),
    'vehicles\\ghost\\ghost bolt': (.35, .09, 1, 0, 0),
    'vehicles\\banshee\\mp_banshee fuel rod': (1, .1, 1, 1, 1),
    'weapons\\plasma_cannon\\plasma_cannon': (1, .1, 1, 1, 1),
    'weapons\\needler\\mp_needle': (.35, .06, 0, 1, 2),
    'weapons\\rocket launcher\\rocket': (.35, .065, 0, 1, 1),
    'weapons\\pistol\\bullet': (0, 0, 0, 1, 0),
    'a map author\\ball': (1, .1, 1, 1, 2),
}
LOOKALIKE = 'a map author\\ball'
CHARGED = 'weapons\\plasma rifle\\charged bolt'

# a game of charged shots and bolts: what each view shows of each charged shot, while the projectiles' module comes and goes
SEEN = r'''
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define HOT
#define NONE (-1)
#define DATUM_INDEX_TO_ABSOLUTE_INDEX(index) ((index) & 0xFFFF)
#define N64_DOT_LARGE (1UL << 24)
enum { CHARGED = 7, OBJECTS = 128, _object_mask_projectile = 32 };
typedef struct { float x, y, z; } real_point3d;
struct object_datum { long definition_index; struct { real_point3d position; } object; };
/* (definition 0: none there) */
static struct object_datum objects[OBJECTS];
struct object_iterator { unsigned long type_flags; unsigned char flags; short absolute_index; };
static void object_iterator_new(struct object_iterator *it, unsigned long types, unsigned char flags)
{
	*it = (struct object_iterator){ types, flags };
}
static void *object_iterator_next(struct object_iterator *it)
{
	while (it->absolute_index < OBJECTS)
		if (objects[it->absolute_index++].definition_index && it->type_flags == _object_mask_projectile)
			return &objects[it->absolute_index - 1];
	return NULL;
}
static struct projectile_definition { struct { struct { long index; } model; } object; } definition = { { { NONE } } };
static struct projectile_definition *projectile_definition_get(long tag) { return &definition; }
static unsigned long n64_projectile_dot_color(long tag) { return 0x100 + tag; }
static long n64_charged_shot = CHARGED;
DOTS

/* the module: its memory, its choice of what a view draws */
struct n64_particle_view { int number; float z_far, z_near, depth_pull, fog_start, fog_end; };
struct projectile_glow { float head[2], alpha, scale; uint16_t z; uint8_t at; };
struct n64_projectiles_entries { void (*begin)(int, float); void (*update)(float, float, int);
	void (*draw)(const struct n64_particle_view *, int, int *); };
static const struct n64_projectiles_full { void (*update)(float); void (*draw)(const struct n64_particle_view *, int, int *); }
	*n64_projectiles_full_entry;
static struct { float depth_a, depth_b, fog_start, fog_per; } projectile_view;
static int projectile_prim_set;
static uint32_t projectile_z;
static struct { int count; } charged[1];
static int seen[OBJECTS];
static void n64_projectiles_looks_clear(void) {}
static void charged_update(float dt) {}
static void charged_draw(const struct n64_particle_view *view, int *mode) {}
static void projectile_glow_begin(int *mode) {}
static void projectile_set_depth(uint16_t z) {}
static int projectile_place(const struct n64_particle_view *view, const float *point, struct projectile_glow *glow) { return 1; }
static int trail(const struct n64_particle_view *view, const float *a, const float *b, float c, float d, float e, float f,
	uint32_t g, int *mode, int *bars) { *bars = 1; return 1; }
SEGMENTS
RECORD
static int wrong, replaced[OBJECTS];
static void glow(const struct n64_particle_view *view, struct projectile_segment const *segment, const struct projectile_glow *g)
{
	int shot = (segment->key & 0x1FFF) - 1;

	/* (one that hit in the frame's second tick is drawn once more, where it was) */
	if (replaced[shot] && segment->end[0] != objects[shot].object.position.x)
		return;
	/* (where the shot is, and no other's look) */
	wrong += segment->charged != (objects[shot].definition_index == CHARGED) ||
		(segment->charged && segment->end[0] != objects[shot].object.position.x);
	seen[shot] += segment->charged;
}
DRAW
static const struct n64_projectiles_entries module = { begin, update, draw }, *n64_projectiles_entry;

/* the program: when it loads the module, what it draws itself */
#define N64_PROJECTILES_ENTRIES 0
#define N64_PROJECTILES_FULL_ENTRIES 0
#define PROJECTILES_MODULE 0
#define PROJECTILES_FULL_MODULE 0
#define PROJECTILE_HEAP_FREE 0
#define PROJECTILE_REFUSED_FRAMES 3
static int projectile_map_mode, projectile_map_live = 1, projectile_first, projectile_frame, projectile_hold, room;
static void *projectile_module, *projectile_full_module;
static float projectile_frame_time = 1.f / 30.f;
static float n64_min_f(float a, float b) { return a < b ? a : b; }
static float n64_max_f(float a, float b) { return a > b ? a : b; }
static void projectiles_module_first(void) {}
static void *n64_hud_spare_module(int name, int entries, int free, void **address)
{
	*address = (void *)&module;
	return name == PROJECTILES_MODULE && room ? &room : NULL;
}
NEW
START
static long now;
long game_time_get(void) { return now; }
static void n64_particles_update(float dt)
{
	FRAME
}
static int n64_projectile_dot_next(int *cursor, float *position, unsigned long *color) { return 0; }
static void draw_view(int views)
{
	struct n64_particle_view view = { 0, 100.f, .1f, 0.f, 10.f, 90.f };
	float position[3];
	unsigned long color;
	int mode = 0;

	FROM
	{
		int shot = (int)position[1];

		wrong += color != (0x100 | CHARGED | N64_DOT_LARGE) || objects[shot].definition_index != CHARGED ||
			position[0] != objects[shot].object.position.x;
		seen[shot]++;
	}
	if (n64_projectiles_entry)
		n64_projectiles_entry->draw(&view, views, &mode);
}
static int chance(int of) { static uint32_t n = 1; n = n * 1103515245 + 12345; return (n >> 16) % of; }
static void give_back(void) { if (n64_projectiles_entry && !chance(12)) n64_projectiles_entry = NULL, projectile_module = NULL; }
/* (a new object in the place, at most so many charged shots and bolts; one in four where the last one was) */
static void place(struct object_datum *object, int i, int shots, int bolts, int serial)
{
	real_point3d at = { serial * 100.f, i, 0.f };

	if (object->definition_index && !chance(4))
		at = object->object.position;
	object->definition_index = 0;
	for (int k = 0; k < OBJECTS; k++)
		shots -= objects[k].definition_index == CHARGED, bolts -= objects[k].definition_index == 3;
	*object = (struct object_datum){ shots > 0 && (bolts <= 0 || !chance(3)) ? CHARGED : bolts > 0 ? 3 : 0, { at } };
}
/* frames of a game: how many times a view did not show a charged shot, or showed it twice; how many it did, with a dot and in all */
static void game(const char *name, int mode, int shots, int bolts, int views, int goes)
{
	int missed = 0, twice = 0, all = 0, most = 0, made = 0;

	memset(objects, 0, sizeof(objects));
	n64_projectiles_entry = NULL, projectile_module = NULL;
	projectile_map_mode = mode, projectile_hold = wrong = 0, room = 1;
	for (int frame = 0; frame < 3000; frame++)
	{
		/* (some without a tick, and some of those at a pause) */
		int ticks = chance(8) ? 1 + !chance(3) : 0, pause = !ticks && chance(2);

		if (ticks)
			memset(replaced, 0, sizeof(replaced));
		for (int tick = 0; tick < ticks; tick++)
			for (int i = 0; i < OBJECTS; i++)
			{
				float from[3], to[3];

				if (goes)
					give_back();
				/* (one that hit; a new one in its place) */
				if (!chance(objects[i].definition_index ? 20 : 200))
					replaced[i] = 1, place(&objects[i], i, shots, bolts, made++);
				if (!objects[i].definition_index)
					continue;
				memcpy(from, &objects[i].object.position, sizeof(from));
				objects[i].object.position.x += .5f;
				memcpy(to, &objects[i].object.position, sizeof(to));
				if (n64_projectiles_entry)
					n64_projectiles_segment_record(from, to, 0x82000000, 9, 7, i + 1, objects[i].definition_index == CHARGED);
			}
		if (goes)
			room = !chance(3);
		now += ticks;
		n64_particles_update(pause ? 0.f : (ticks + !ticks) / 30.f);
		for (int view = 0; view < views; view++)
		{
			if (goes)
				give_back();
			memset(seen, 0, sizeof(seen));
			draw_view(views);
			for (int i = 0; i < OBJECTS; i++)
				if (objects[i].definition_index == CHARGED)
					missed += !seen[i], twice += seen[i] > 1, all++;
		}
		most += n64_projectiles_entry != NULL;
	}
	printf("%s|%d|%d|%d|%d|%d\n", name, all, missed, twice, wrong, most);
}
/* a frame with as many charged shots as the module's memory holds, then a bolt and one more: how many views' balls, whose */
static void full(void)
{
	struct n64_particle_view view = { 0, 100.f, .1f, 0.f, 10.f, 90.f };
	int mode = 0, shown = 0, others = 0;

	memset(objects, 0, sizeof(objects));
	memset(replaced, 0, sizeof(replaced));
	memset(seen, 0, sizeof(seen));
	begin(2, 1.f / 30.f);
	for (int i = wrong = 0; i < PROJECTILE_SEGMENTS + 2; i++)
	{
		float from[3] = { i * 100.f, i, 0.f }, to[3] = { i * 100.f + .5f, i, 0.f };

		objects[i] = (struct object_datum){ i == PROJECTILE_SEGMENTS ? 3 : CHARGED, { { to[0], i, 0.f } } };
		n64_projectiles_segment_record(from, to, 0x82000000, 9, 7, i + 1, objects[i].definition_index == CHARGED);
	}
	update(1.f / 30.f, 1.f / 30.f, 1);
	draw(&view, 1, &mode);
	for (int i = 0; i < OBJECTS; i++)
		shown += i < PROJECTILE_SEGMENTS && seen[i] == 1, others += i >= PROJECTILE_SEGMENTS && seen[i];
	printf("full|%d|%d|%d\n", shown, others, wrong);
}
int main(void)
{
	full();
	game("some", 1, 3, 10, 1, 0);
	game("goes", 1, 20, 10, 4, 1);
	game("storm", 2, 5, 100, 1, 0);
	game("storm in four views", 2, 12, 100, 4, 1);
	game("many", 1, 48, 78, 1, 0);
	game("off", 0, 5, 10, 1, 1);
	/* a map author's charged shot that has a model */
	definition.object.model.index = 5;
	game("model", 1, 5, 10, 1, 1);
	n64_charged_shot = NONE, definition.object.model.index = NONE;
	game("none", 1, 0, 10, 1, 1);
	return 0;
}
'''


def cut(text, start, end):
    """the lines from start to before end"""
    first = text.index(start)
    return text[first:text.index(end, first)]


@unittest.skipUnless(CC, 'no C compiler')
class ChargedShot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        game, drawn = (path.read_text(encoding='latin-1') for path in (GAME, DRAWN))
        frame = FRAME.read_text(encoding='latin-1')
        # (the map's charged shot: the name that the program looks for)
        name = re.search(r"n64_charged_shot = tag_loaded\('proj', \"([^\"]*)\"\)", frame).group(1).replace('\\\\', '\\')
        parts = {
            'CHARGED_TAG': str(list(TAGS).index(name)),
            'FAINT_TAG': str(list(TAGS).index('weapons\\plasma pistol\\bolt')),
            'TAGS': ', '.join('{ "%s", %.3ff, %.3ff, %d, %d, %d }' % (name.replace('\\', '\\\\'), *tag) for name, tag in TAGS.items()),
            'LOOK': cut(game, '#define N64_LOOK_STREAK', 'typedef char projectile_look_size_check') +
                    cut(game, '/* x (0 to 1) as 0 to scale', '/* the looks new') + cut(game, '/* a definition\'s look: two', '/* whether the projectile'),
            'MOVED': cut(game, 'void n64_projectiles_moved(', '\n}\n') + '\n}\n',
            'TRAIL': cut(drawn, '#define CHARGED_TRAILS', '/* the segments new, after'),
            'BEGIN': cut(game, 'void n64_projectiles_looks_clear(', '/* a definition') +
                     cut(drawn, 'static void begin(', '\n}\n') + '\n}\n' +
                     re.search('#define PROJECTILE_GLOW_SEE .*', drawn).group(0),
            'SHOT': re.search(r'^\tint shot = segment->charged, .*$', drawn, re.M).group(0).replace('segment->', 'segment_->'),
            'SOLID': re.search(r'^\tint solid = .*$', drawn, re.M).group(0).replace('segment->', 'segment_->'),
        }
        source = HARNESS
        for name, text in parts.items():
            source = re.sub(rf'\b{name}\b', lambda _: text, source, count=1)
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        path = Path(folder.name) / 'charged.c'
        path.write_text(source, encoding='latin-1')
        subprocess.run([CC, '-std=gnu11', '-O1', '-w', '-o', str(path.with_suffix('')), str(path), '-lm'], check=True)
        lines = [line.split('|') for line in subprocess.run([str(path.with_suffix(''))], check=True, capture_output=True,
                                                            text=True).stdout.splitlines()]
        cls.looks = [(name, *map(int, rest)) for kind, name, *rest in lines if kind == 'look']
        cls.trails = {int(tick): tuple(map(float, rest)) for kind, tick, *rest in lines if kind == 'trail'}
        cls.others = {kind: tuple(map(float, rest)) for kind, *rest in lines if kind not in ('look', 'trail')}

    def test_only_the_charged_shot_looks_charged(self):
        self.assertEqual(len(self.looks), 4 * len(TAGS))
        for name, mode, drawn, look, trails, line in self.looks:
            with self.subTest(name, mode=mode):
                self.assertEqual((drawn, look & 1, trails), (1, 1, 1) if name == CHARGED else (1, 0, 0))

    def test_only_the_charged_shot_is_solid_for_its_shooter(self):
        for name, mode, drawn, look, trails, line in self.looks:
            with self.subTest(name, mode=mode):
                self.assertEqual(look & 6, 6 if name == CHARGED else 4 if TAGS[name][0] == 1 else 0)

    def test_a_map_authors_own_charged_shot_and_one_that_only_looks_so(self):
        # (its light volume see-through: a charged shot all the same, and it knows its shooter, local player 1; another projectile
        # with a solid volume and a see-through model: none)
        self.assertEqual(self.others['own'], (7, 1))
        self.assertEqual({look[3] for look in self.looks if look[0] == LOOKALIKE}, {4})

    def test_no_bolts_line_under_the_charged_shots_trail(self):
        for name, mode, drawn, look, trails, line in self.looks:
            with self.subTest(name, mode=mode):
                glow = TAGS[name][1] > 0
                self.assertEqual(line, name != CHARGED and TAGS[name][3] and (mode == 2 or not glow))

    def test_the_trail_follows_the_way_flown(self):
        # (shot at 2 units: its places 0, .5 s and a life ago; it is no longer than it has flown)
        head, middle, age, end, last = self.trails[3]
        self.assertAlmostEqual(head, 2.0, places=2)
        self.assertAlmostEqual(end, 0.0, places=2)
        head, middle, age, end, last = self.trails[59]
        self.assertAlmostEqual(head, 30.0, places=2)
        self.assertAlmostEqual(middle, 30.0 - .5 * 15, delta=.05)
        self.assertAlmostEqual(end, 30.0 - 1.05 * 15, delta=.05)

    def test_the_trail_of_a_shot_that_hit_fades_where_it_is(self):
        head, middle, age, end, last = self.trails[80]
        self.assertAlmostEqual(head, 30.0, places=2)
        self.assertAlmostEqual(last, 1.05, places=2)
        self.assertNotIn(99, self.trails)

    def test_the_trail_of_a_shot_that_turned(self):
        # (a place kept each .3 s: the corner between two of them is cut)
        most, = self.others['turn']
        self.assertLess(most, 1.8)

    def test_a_shot_with_the_key_of_one_that_hit(self):
        self.assertEqual(self.others['again'], (1, 5))

    def test_no_trail_after_begin(self):
        self.assertEqual(self.others['begun'], (0,))

    def test_a_ninth_shot_takes_the_trail_gone_longest(self):
        self.assertEqual(self.others['ninth'], (1, 1))

    def test_a_ninth_shot_in_flight_leaves_the_eight_their_trails(self):
        anew, before, after = self.others['full']
        self.assertEqual((anew, before), (0, 0))
        self.assertGreater(after, 0)


@unittest.skipUnless(CC, 'no C compiler')
class ChargedShotSeen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        drawn, frame, particles = (path.read_text(encoding='latin-1') for path in (DRAWN, FRAME, PARTICLES))
        source = SEEN
        for name, text in {
            'DOTS': cut(frame, 'int n64_charged_shot_next(', "/* the view's dots"),
            'SEGMENTS': cut(drawn, '#define PROJECTILE_SEGMENTS', "/* ---------- the charged plasma shot's trail"),
            'RECORD': cut(drawn, 'static void begin(', '/* ---------- the drawing'),
            'DRAW': cut(drawn, 'HOT static void draw(', 'const struct n64_projectiles_entries'),
            'NEW': re.search(r'^static uint8_t projectile_unmoved;$', particles, re.M).group(0),
            'START': cut(particles, 'static void projectiles_module_start(', 'static void make_fireball'),
            'FRAME': re.sub(r'(?s)for \(int i = 0; i < N64_SNIPER_RIBBONS.*?;\n(?=\t\tprojectile_frame_time)', '',
                            cut(particles, '	if (isfinite(dt) && dt > 0.f)\n	{\n		for (int i = 0; i < N64_SNIPER', '	static float log_time;')),
            'FROM': cut(particles, '	int shots = projectile_map_mode', '	{\n		float d[3], z, per_z, s, x, y, half'),
        }.items():
            source = re.sub(rf'^\s*{name}$', lambda _: '\n' + text, source, count=1, flags=re.M)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'seen.c'
            path.write_text(source, encoding='latin-1')
            subprocess.run([CC, '-std=gnu11', '-O1', '-w', '-o', str(path.with_suffix('')), str(path), '-lm'], check=True)
            run = subprocess.run([str(path.with_suffix(''))], check=True, capture_output=True, text=True)
        cls.games = {name: tuple(map(int, rest)) for name, *rest in (line.split('|') for line in run.stdout.splitlines())}

    def test_every_view_shows_every_shot_once(self):
        # (each frame, by its ball or by its dot, whatever takes the module's memory and whenever; with a hundred bolts in the air;
        # in frames without a tick, at a pause; with three charged shots in the air for each of 16 players)
        for name in ('some', 'goes', 'storm', 'storm in four views', 'many'):
            with self.subTest(name):
                shown, missed, twice, wrong, frames_in = self.games[name]
                self.assertGreater(shown, 5000)
                self.assertGreater(frames_in, 200)
                self.assertEqual((missed, twice, wrong), (0, 0, 0))

    def test_a_full_memory_refuses_the_next(self):
        self.assertEqual(self.games['full'], (64, 0, 0))

    def test_nothing_at_off(self):
        shown, missed, twice, wrong, frames_in = self.games['off']
        self.assertEqual((missed, twice, wrong, frames_in), (shown, 0, 0, 0))

    def test_no_dot_over_a_map_authors_model(self):
        # (only its ball, while the module is in)
        shown, missed, twice, wrong, frames_in = self.games['model']
        self.assertEqual((twice, wrong), (0, 0))
        self.assertGreater(missed, 0)

    def test_a_map_without_the_shot(self):
        self.assertEqual(self.games['none'][:4], (0, 0, 0, 0))


if __name__ == '__main__':
    unittest.main()
