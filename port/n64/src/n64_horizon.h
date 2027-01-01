/* A level's far hills (part of n64_render.c).

The level's horizon (rom:/levels/<map>.hzn, tools/n64/level_horizon.py): the
level simplified for the distance, so that a view shows all of it to its end, in
Halo's own fog (n64_render_set_horizon_fog), at about the cost of the part of it
that the N64's fog left. It is a mesh cut into cells: from HORIZON_FROM on a cell
stands for the level's own batches. A batch is drawn until every cell that it
lies in is that far, so what changes, changes whole and nothing is left open;
where both are drawn, side by side, they differ by less than the mesh's error.
Distances are the pixels that a world unit takes there, so they grow with a
scope's zoom as what it shows does. */

struct horizon_header
{
	char magic[4]; /* "H64H" */
	uint16_t version, batch_count;
	uint32_t check; /* the level it was made from (horizon_level_check) */
	uint16_t cell_count, mesh_batches, texture_count, ground_shift;
	uint32_t cells_offset, batches_offset, rows_offset, textures_offset, vertices_offset, strips_offset, dims_offset, pictures_offset;
	uint32_t skyline_offset; /* to the file's end (struct painted_skyline) */
	uint16_t two_views_pixels; /* with two views in place of HORIZON_OBJECT_PIXELS; 0: that */
	uint32_t mesh_check; /* of where the mesh is and what it stands for (struct sight_objects) */
};

struct horizon_cell
{
	int16_t minimum[3], maximum[3];
	uint16_t first_batch, batch_count;
};

struct horizon_batch
{
	uint16_t vertex_pair, strips; /* its strips / 8 */
	/* (surface: 0 the ground, its colours from the map of it from above; 1
	the vertices' colours alone; then the textures) */
	uint8_t vertex_count, surface, triangle_count, pad;
};

struct horizon_texture
{
	uint16_t width, height, levels, pad;
	uint32_t offset;
};

/* rows of level batches (a bit each, from each byte's top down): the mesh does
not stand for them (a force field); an overlay lies on them (the batch after)
that can be left out; those overlays; and by view, to work in, those that are
near (horizon_choose). Then the batches that each cell stands for, the words of
such a row that have one: by cell its first (16 bits each, and one past them, to
a multiple of 4 bytes), the words, and by word its place in the row (a byte) */
enum { HORIZON_ALONE, HORIZON_UNDER, HORIZON_OVER, HORIZON_NEAR, HORIZON_ROWS = HORIZON_NEAR + MAXIMUM_VIEWS };

/* (1 view of a 240-line picture, 228 pixels a unit one unit away: 30 units), but
never nearer than the mesh is made for, 18 units and a fifth more (from 18 on a
ridge of it, .3 pixel too high, hid the one pixel that showed of a vehicle behind
it), whatever the FIELD OF VIEW and the views */
#define HORIZON_FROM 0.1313f
#define HORIZON_LEAST 21.6f
/* from here on (20 units, 12 with two views) an overlay is left out, a second
pass of its batch's pixels: the batch is drawn darker by its mean instead */
#define HORIZON_OVERLAY 0.0875f
#define HORIZON_CELLS 255
#define HORIZON_TEXTURES 4
#define HORIZON_GROUND_SIDE 64
#define HORIZON_DIM_MODES 4
/* a view's choice of cells is made again when its eye has moved this far (half a
unit), or its zoom has changed */
#define HORIZON_STEP (WORLD_SCALE / 2)
/* a cell that has batches of the level drawn in it (one reaches over all the
cells that it lies in) is drawn deeper than it is, so many world units where
the mesh begins: the same picture, but the level stands before it (it is not
quite in the level's place, and showed on the level as patches). Not the others:
a player close behind them would show */
#define HORIZON_BEHIND .3f
/* the heap that must be left past it, the models' */
#define HORIZON_HEAP_MARGIN (256 * 1024)
/* (horizon_least_pixels) what Halo draws at any distance is drawn past the
game's range while it is as many pixels across, of 240 lines: vehicles in one
view, then those of two and the scenery and what lies on the ground, whose models
hold as many triangles at any size */
#define HORIZON_ACTOR_PIXELS 2.5f
#define HORIZON_OBJECT_PIXELS 5.f
/* (horizon_widened) how wide a body is on the mean, world units, and the least
that it is drawn, pixels of 240 lines */
#define HORIZON_BODY_WIDTH .17f
#define HORIZON_BODY_PIXELS 1.f
#define HORIZON_BODY_NODES 32
/* a tree of cards (model_record.far_cards) is drawn in its far version from so
many units a pixel a unit of 240 lines: 55 units, and 45 with two views */
#define HORIZON_TREES (55.f / 228.5f)
#define HORIZON_TREES_TWO (45.f / 134.5f)
/* vehicles that an answer is kept for (vehicle_hidden) */
#define HORIZON_VEHICLES 32
/* the frame's node matrices for what stands past the game's range (n64_render.c
MATRICES_PER_FRAME are those of the rest), 60 KB for all the frames in flight. And
42 KB on a level that leaves the heap less than HORIZON_HEAP_AMPLE past them: Ice
Fields, where at most 149 of them were taken in test games with five bots, and
where a model lacked 4 KB of the heap */
#define HORIZON_MATRICES 320
#define HORIZON_MATRICES_FEW 224
/* and of the room a player's, kept for one who was not past the range before */
#define HORIZON_PLAYER_MATRICES 20
#define HORIZON_HEAP_AMPLE (768 * 1024)
#define HORIZON_MATRICES_BYTES(count) (FRAMES_IN_FLIGHT * (count) * sizeof(T3DMat4FP))

struct level_horizon
{
	/* (the file, after this) */
	const struct horizon_header *header;
	const struct horizon_cell *cells;
	const struct horizon_batch *batches;
	uint32_t *rows; /* row_words each */
	const uint16_t *first_word;
	const uint32_t *words;
	const uint8_t *word_place;
	const struct horizon_texture *textures;
	const T3DVertPacked *vertices;
	const struct painted_skyline *skyline;
	int row_words;
	int own_bits; /* (horizon_own_bits) */
	/* by surface: its render mode and texture, recorded when first used; and
	those of the level's materials without their overlay */
	rspq_block_t *modes[2 + HORIZON_TEXTURES];
	struct
	{
		rspq_block_t *mode;
		uint16_t material;
		uint8_t dim;
	} dim_modes[HORIZON_DIM_MODES];
	/* the current view's batches drawn without their overlay: at the end of
	level.visible */
	int dimmed_count;
	/* by view: its cells to draw (horizon_choose) and for what it chose */
	struct horizon_choice
	{
		int made, eye[3];
		float pixels;
		uint8_t cells[HORIZON_CELLS];
		int count, beside; /* the first so many: HORIZON_BEHIND */
	} choices[MAXIMUM_VIEWS];
	/* (one view) parked vehicles past the game's range: whether the ground hid
	one, asked from `eye` (vehicle_hidden) */
	struct horizon_vehicle
	{
		uint32_t vehicle, frame; /* (its index: never 0) */
		float eye[3], at[3];
		int hidden, wait; /* (or drawn, for so many frames) */
	} vehicles[HORIZON_VEHICLES];
	uint32_t lines_frame;
	int lines; /* left in that frame */
	/* by frame in flight and view its projection, and the one for
	HORIZON_BEHIND */
	T3DMat4FP projections[FRAMES_IN_FLIGHT][MAXIMUM_VIEWS][2] __attribute__((aligned(16)));
	/* by frame in flight the node matrices of the objects past the game's range,
	matrix_room each, written past the cache (after the file); how many this
	frame has (matrix_frame) */
	T3DMat4FP *matrices;
	unsigned long matrix_frame;
	int matrix_count, matrix_room;
	/* those of the players in it, this frame and the last */
	int player_matrices, player_matrices_last;
	uint8_t file[] __attribute__((aligned(16)));
};

/* a texture's level's row (tools/n64/level_horizon.py: a narrower one is there
twice over, a word of the RDP's texture memory) */
static inline int horizon_level_width(const struct horizon_texture *texture, int l)
{
	return texture->width >> l < 8 ? 8 : texture->width >> l;
}

static inline uint8_t *horizon_row(const struct level_horizon *horizon, int row)
{
	return (uint8_t *)(horizon->rows + row * horizon->row_words);
}

static inline int horizon_bit(const uint8_t *row, int b)
{
	return row[b >> 3] >> (7 - (b & 7)) & 1;
}

static void free_horizon_modes(void)
{
	for (int i = 0; level.horizon && i < 2 + HORIZON_TEXTURES; i++)
	{
		if (level.horizon->modes[i])
			rspq_block_free(level.horizon->modes[i]);
		level.horizon->modes[i] = NULL;
	}
	for (int i = 0; level.horizon && i < HORIZON_DIM_MODES; i++)
	{
		if (level.horizon->dim_modes[i].mode)
			rspq_block_free(level.horizon->dim_modes[i].mode);
		level.horizon->dim_modes[i].mode = NULL;
	}
}

/* the heap that the hills hold */
static unsigned long horizon_bytes(void)
{
	return level.horizon ? malloc_usable_size(level.horizon) : 0;
}

/* The screen's resolution and the models come before the hills: what is so many
bytes short of its room, and their room is enough for, has it (the RSP is done
with them). The game goes on as in a level without. 1 if given */
static int horizon_give_way(unsigned long bytes)
{
	if (horizon_bytes() < bytes || !level.horizon)
		return 0;
	free_horizon_modes();
	free(level.horizon);
	level.horizon = NULL;
	/* (this frame's fog is asked for already: n64_render_set_horizon_fog) */
	if (renderer.horizon)
	{
		renderer.horizon = 0;
		renderer.fog_start = renderer.near_fog_start;
		renderer.fog_end = renderer.visible_range;
	}
	debugf("n64: horizon: given back, the heap is short\n");
	return 1;
}

/* tools/n64/level_horizon.py Surfaces.check: FNV-1a over the batch table */
static uint32_t horizon_level_check(void)
{
	const uint32_t *words = (const uint32_t *)level.batches;
	uint32_t check = 2166136261u;

	for (unsigned long i = 0; i < level.header->batch_count * sizeof(struct level_batch) / 4; i++)
		check = (check ^ words[i]) * 16777619u;
	return check;
}

/* where the cells' own bits begin in a row of a sight table's objects, or -1: it
has none, or those of other hills */
static int horizon_own_bits(const struct sight_objects *objects, const struct horizon_header *header)
{
	return objects && objects->hill_count == header->cell_count && objects->hill_check == header->mesh_check ?
		objects->piece_count + objects->ground_count : -1;
}

/* a horizon's file made ready: checked, its strips' indices made into tiny3d's
form. After it (to 16 bytes) `matrices` for each frame in flight. 0: another
level's, or not whole */
static __attribute__((cold)) int horizon_open(struct level_horizon *horizon, unsigned long size, int matrices)
{
	const struct horizon_header *header = (const struct horizon_header *)horizon->file;
	int count = level.header->batch_count;
	unsigned long lists;
	int listed = 0;

	memset(horizon, 0, sizeof(*horizon));
	if (size < sizeof(*header) || memcmp(header->magic, "H64H", 4) || header->version != 3 || header->batch_count != count ||
		header->check != horizon_level_check())
		return 0;
	horizon->row_words = (count + 31) / 32;
	lists = header->rows_offset + HORIZON_ROWS * (unsigned long)horizon->row_words * sizeof(uint32_t);
	/* (each part on 16 bytes, as written. mesh_batches: draw_horizon lists them
	in the level's table, each once) */
	if (header->cell_count > HORIZON_CELLS || header->texture_count > HORIZON_TEXTURES || header->mesh_batches > count ||
		((header->cells_offset | header->batches_offset | header->rows_offset | header->textures_offset |
			header->vertices_offset | header->strips_offset | header->dims_offset | header->pictures_offset) & 15) ||
		!file_span(size, header->cells_offset, header->cell_count, sizeof(struct horizon_cell)) ||
		!file_span(size, header->batches_offset, header->mesh_batches, sizeof(struct horizon_batch)) ||
		!file_span(size, header->rows_offset, HORIZON_ROWS * (unsigned long)horizon->row_words, sizeof(uint32_t)) ||
		!file_span(size, lists, (header->cell_count + 2) / 2, sizeof(uint32_t)) ||
		!file_span(size, header->textures_offset, header->texture_count, sizeof(struct horizon_texture)) ||
		!file_span(header->strips_offset, header->vertices_offset, 1, 1) ||
		!file_span(header->dims_offset, header->strips_offset, 1, 1) ||
		!file_span(header->pictures_offset, header->dims_offset, level.header->material_count, 1) ||
		!file_span(size, header->pictures_offset, HORIZON_GROUND_SIDE * HORIZON_GROUND_SIDE / 2 + 32, 1) ||
		/* (the skyline last, past the rows and the strips, which are written) */
		(header->skyline_offset & 15) || header->skyline_offset > size || header->skyline_offset < lists ||
		header->skyline_offset < header->pictures_offset + HORIZON_GROUND_SIDE * HORIZON_GROUND_SIDE / 2 + 32 ||
		!painted_skyline_check((const struct painted_skyline *)(horizon->file + header->skyline_offset), size - header->skyline_offset))
		return 0;
	horizon->header = header;
	horizon->own_bits = horizon_own_bits(level.objects, header);
	horizon->cells = (const struct horizon_cell *)(horizon->file + header->cells_offset);
	horizon->batches = (const struct horizon_batch *)(horizon->file + header->batches_offset);
	horizon->rows = (uint32_t *)(horizon->file + header->rows_offset);
	horizon->first_word = (const uint16_t *)(horizon->file + lists);
	horizon->words = (const uint32_t *)(horizon->first_word + ((header->cell_count + 2) & ~1));
	if (!file_span(size, (const uint8_t *)horizon->words - horizon->file, horizon->first_word[header->cell_count], sizeof(uint32_t) + 1))
		return 0;
	horizon->word_place = (const uint8_t *)(horizon->words + horizon->first_word[header->cell_count]);
	for (int c = 0; c < header->cell_count; c++)
	{
		const struct horizon_cell *cell = &horizon->cells[c];

		/* (one cell's batches after the other's) */
		if (horizon->first_word[c] > horizon->first_word[c + 1] || (cell->batch_count && cell->first_batch != listed) ||
			(listed += cell->batch_count) > header->mesh_batches)
			return 0;
	}
	for (int w = 0; w < horizon->first_word[header->cell_count]; w++)
		if (horizon->word_place[w] >= horizon->row_words)
			return 0;
	horizon->textures = (const struct horizon_texture *)(horizon->file + header->textures_offset);
	horizon->vertices = (const T3DVertPacked *)(horizon->file + header->vertices_offset);
	horizon->skyline = (const struct painted_skyline *)(horizon->file + header->skyline_offset);
	for (int i = 0; i < header->texture_count; i++)
	{
		const struct horizon_texture *texture = &horizon->textures[i];
		unsigned long bytes = 0;

		for (int l = 0; l < texture->levels; l++)
			bytes += horizon_level_width(texture, l) * (texture->height >> l);
		if ((texture->offset & 7) || !texture->levels || texture->levels > 4 || bytes > 4096 ||
			!file_span(size, texture->offset, bytes, 1))
			return 0;
	}
	for (int i = 0; i < header->mesh_batches; i++)
	{
		const struct horizon_batch *batch = &horizon->batches[i];
		unsigned long start = header->strips_offset + batch->strips * 8UL;
		unsigned long end = i + 1 < header->mesh_batches ? header->strips_offset + batch[1].strips * 8UL : header->dims_offset;

		if (batch->vertex_count > 64 || batch->surface >= 2 + header->texture_count ||
			!file_span(header->strips_offset - header->vertices_offset, batch->vertex_pair * sizeof(T3DVertPacked),
				(batch->vertex_count + 1) / 2, sizeof(T3DVertPacked)) ||
			start >= end || end > header->dims_offset || !convert_level_strips(horizon->file + start, end - start))
			return 0;
	}
	/* (the RSP and the RDP read it) */
	data_cache_hit_writeback(horizon->file, size);
	horizon->matrices = (T3DMat4FP *)(horizon->file + ((size + 15) & ~15UL));
	horizon->matrix_room = matrices;
	data_cache_hit_writeback_invalidate(horizon->matrices, HORIZON_MATRICES_BYTES(matrices));
	return 1;
}

/* whether this game shows a level's far hills: as the setting says, or with AUTO
where its frame has the time. One view always does. At the N64's speed
(n64_render_slow) three and four never do, and two not where they cost the N64 the
most: 11 to 21 ms at the longest views of these maps, by the map and its vehicles,
and at most 4 on the others. A faster machine leaves them out with four views at 640
pixels across alone */
static int horizon_wanted(const char *level_path)
{
	if (n64_far_hills != N64_FAR_HILLS_AUTO)
		return n64_far_hills == N64_FAR_HILLS_ON;
	if (renderer.players < 2 ||
		(renderer.players == 2 && !strstr(level_path, "/sidewinder") && !strstr(level_path, "/bloodgulch")))
		return 1;
	return !n64_render_slow() && !(renderer.players > 3 && want_high_detail);
}

/* the far hills of the level just loaded, if it has them and this game shows them
(horizon_wanted). For the whole game: they are not loaded where they are not drawn,
nor where the models would not keep HORIZON_HEAP_MARGIN, whatever the setting; such a
level is drawn as one without. NULL: those of the level last asked for, again */
static __attribute__((cold)) void load_level_horizon(const char *level_path)
{
	static char path[64];
	FILE *file;
	int stored, size = 0, matrices = HORIZON_MATRICES;
	unsigned long bytes;

	/* (a streamed level's heap is its geometry's) */
	if (level.geometry_rom || level.stream || n64_debug_flag("debug_no_horizon") || (level_path && !horizon_wanted(level_path)))
		return;
	if (level_path)
		snprintf(path, sizeof(path), "%.*shzn", (int)strlen(level_path) - 3, level_path);
	if (!(file = fopen(path, "rb")))
		return;
	fseek(file, 0, SEEK_END);
	stored = (int)ftell(file);
	rewind(file);
	/* (its size alone, then all of it) */
	asset_loadf_into(file, &stored, NULL, &size);
	rewind(file);
	bytes = sizeof(*level.horizon) + ((size + 15) & ~15);
	if (n64_heap_free() < bytes + HORIZON_MATRICES_BYTES(matrices) + HORIZON_HEAP_AMPLE)
		matrices = HORIZON_MATRICES_FEW;
	bytes += HORIZON_MATRICES_BYTES(matrices);
	if (size > 0 && n64_heap_has_pieces(bytes + 32, 1, HORIZON_HEAP_MARGIN))
		level.horizon = memalign(32, bytes);
	if (level.horizon && (!asset_loadf_into(file, &stored, level.horizon->file, &size) || !horizon_open(level.horizon, size, matrices)))
	{
		free(level.horizon);
		level.horizon = NULL;
	}
	fclose(file);
	debugf("n64: horizon: %d bytes, %d matrices%s\n", size, matrices, level.horizon ? "" : ", not used");
}

void n64_render_set_horizon_fog(unsigned long rgb, float start, float end)
{
	if (!level.horizon || !renderer.fog)
		return;
	renderer.horizon = 1;
	renderer.horizon_color = RGBA32((rgb >> 16) & 0xFF, (rgb >> 8) & 0xFF, rgb & 0xFF, 0xFF);
	renderer.fog_start = start;
	renderer.fog_end = end;
}

/* ---------- a view's hills */

static __attribute__((noinline)) int batch_in_frustum(const T3DFrustum *frustum, const int16_t min[3], const int16_t max[3], unsigned inside);

static float horizon_box_distance_squared(const int16_t *minimum, const int16_t *maximum)
{
	float square = 0.f;

	for (int k = 0; k < 3; k++)
	{
		float d = (float)(fog_eye[k] < minimum[k] ? minimum[k] - fog_eye[k] : fog_eye[k] > maximum[k] ? fog_eye[k] - maximum[k] : 0);

		square += d * d;
	}
	return square;
}

/* how many pixels a unit takes one unit away, of 240 lines, times a distance's
factor: that distance in world units */
static inline float horizon_distance(float factor)
{
	return renderer.pixels_per_unit * 240.f / screen_height * factor;
}

static inline float horizon_from(void)
{
	return n64_max_f(horizon_distance(HORIZON_FROM), HORIZON_LEAST);
}

/* chooses a view's cells and the level's own batches that are near: where a cell
is too near to stand for them */
static void horizon_choose(struct level_horizon *horizon, struct horizon_choice *choice, uint32_t *near)
{
	float from = horizon_from() * WORLD_SCALE;

	choice->count = choice->beside = 0;
	memcpy(near, horizon_row(horizon, HORIZON_ALONE), horizon->row_words * sizeof(uint32_t));
	for (int c = 0; c < horizon->header->cell_count; c++)
	{
		if (horizon_box_distance_squared(horizon->cells[c].minimum, horizon->cells[c].maximum) >= from * from)
			choice->cells[choice->count++] = (uint8_t)c;
		else
			for (int w = horizon->first_word[c]; w < horizon->first_word[c + 1]; w++)
				near[horizon->word_place[w]] |= horizon->words[w];
	}
	for (int i = 0; i < choice->count; i++)
	{
		uint8_t c = choice->cells[i];
		int w = horizon->first_word[c], end = horizon->first_word[c + 1];

		while (w < end && !(horizon->words[w] & near[horizon->word_place[w]]))
			w++;
		if (w == end)
			continue;
		choice->cells[i] = choice->cells[choice->beside];
		choice->cells[choice->beside++] = c;
	}
}

/* of the current view's batches (level.visible) those that are drawn before the
hills: the near ones. Overlays that are far enough are left out; what they lie on
goes to the table's end, for draw_horizon_dimmed. Returns their count */
static int horizon_near_batches(struct level_horizon *horizon, int visible_count)
{
	struct horizon_choice *choice = &horizon->choices[renderer.view_count - 1];
	const uint8_t *near = horizon_row(horizon, HORIZON_NEAR + renderer.view_count - 1);
	const uint8_t *over = horizon_row(horizon, HORIZON_OVER), *under = horizon_row(horizon, HORIZON_UNDER);
	float overlay = horizon_distance(HORIZON_OVERLAY) * WORLD_SCALE;
	int count = 0, moved = 0;

	for (int k = 0; k < 3; k++)
		moved |= abs(fog_eye[k] - choice->eye[k]) > HORIZON_STEP;
	if (!choice->made || moved || choice->pixels != renderer.pixels_per_unit)
	{
		choice->made = 1;
		choice->pixels = renderer.pixels_per_unit;
		memcpy(choice->eye, fog_eye, sizeof(choice->eye));
		horizon_choose(horizon, choice, (uint32_t *)near);
	}
	/* (TERRAIN DETAIL medium and low draw no overlay at all) */
	if (terrain_detail == TERRAIN_MEDIUM || terrain_detail == TERRAIN_LOW)
		overlay = 1e9f;
	horizon->dimmed_count = 0;
	for (int i = 0; i < visible_count; i++)
	{
		int b = level.visible[i];

		if (!horizon_bit(near, b))
			continue;
		/* (an overlay and what it lies on have the same box) */
		if ((horizon_bit(over, b) || horizon_bit(under, b)) &&
			horizon_box_distance_squared(level.batches[b].minimum, level.batches[b].maximum) >= overlay * overlay)
		{
			if (horizon_bit(under, b))
				level.sorted[horizon->dimmed_count++] = (uint16_t)b;
			continue;
		}
		level.visible[count++] = (uint16_t)b;
	}
	/* (as many entries as the level has batches: both fit) */
	memcpy(level.visible + level.header->batch_count - horizon->dimmed_count, level.sorted,
		horizon->dimmed_count * sizeof(*level.visible));
	return count;
}

/* whether a permanent decal's batch b is so far off that the hills may stand for
the wall it lies on: they do where a whole cell is horizon_from away, and what lies
in the cell is no nearer. A unit less, because the cells are chosen again only when
the eye has moved (HORIZON_STEP on each axis) */
static int horizon_decal_far(int b)
{
	float from = (horizon_from() - 1.f) * WORLD_SCALE;

	return horizon_box_distance_squared(level.batches[b].minimum, level.batches[b].maximum) >= from * from;
}

/* a mode's start, one of the hills' or of a dimmed material's (record_material's,
for an opaque texture) */
static void begin_horizon_mode(void)
{
	rdpq_sync_pipe();
	rdpq_sync_tile();
	rdpq_mode_begin();
	rdpq_set_mode_standard();
	rdpq_mode_zbuf(true, true);
	rdpq_mode_persp(true);
	rdpq_mode_filter(FILTER_BILINEAR);
	rdpq_mode_dithering(DITHER_SQUARE_SQUARE);
	rdpq_mode_fog(RDPQ_FOG_STANDARD);
	if (want_antialias)
		rdpq_mode_antialias(AA_STANDARD);
}

/* the hills' render mode and texture for a surface: a cycle a pixel, under the
fog */
static void record_horizon_mode(const struct level_horizon *horizon, int surface)
{
	begin_horizon_mode();
	if (surface == 0)
	{
		rdpq_mode_tlut(TLUT_RGBA16);
		rdpq_mode_combiner(RDPQ_COMBINER1((0, 0, 0, TEX0), (0, 0, 0, 1)));
	}
	else if (surface == 1)
		rdpq_mode_combiner(RDPQ_COMBINER_SHADE);
	else
	{
		rdpq_mode_combiner(RDPQ_COMBINER1((TEX0, 0, SHADE, 0), (0, 0, 0, 1)));
		rdpq_mode_mipmap(MIPMAP_NEAREST, horizon->textures[surface - 2].levels - 1);
	}
	rdpq_mode_end();
	if (surface == 0)
	{
		uint8_t *texels = (uint8_t *)horizon->file + horizon->header->pictures_offset;
		surface_t map = surface_make(texels, FMT_CI4, HORIZON_GROUND_SIDE, HORIZON_GROUND_SIDE, HORIZON_GROUND_SIDE / 2);

		rdpq_tex_upload_tlut((uint16_t *)(texels + HORIZON_GROUND_SIDE * HORIZON_GROUND_SIDE / 2), 0, 16);
		/* (upload_sprite) */
		rdpq_sync_load();
		rdpq_tex_upload(TILE0, &map, &(rdpq_texparms_t){
			.s.scale_log = horizon->header->ground_shift, .t.scale_log = horizon->header->ground_shift,
		});
	}
	else if (surface >= 2)
	{
		const struct horizon_texture *texture = &horizon->textures[surface - 2];
		uint8_t *texels = (uint8_t *)horizon->file + texture->offset;

		rdpq_tex_multi_begin();
		for (int l = 0; l < texture->levels; l++)
		{
			int width = horizon_level_width(texture, l), height = texture->height >> l;
			surface_t pixels = surface_make(texels, FMT_I8, width, height, width);

			rdpq_tex_upload((rdpq_tile_t)(TILE0 + l), &pixels, &(rdpq_texparms_t){
				.s.repeats = REPEAT_INFINITE, .t.repeats = REPEAT_INFINITE, .s.scale_log = l, .t.scale_log = l,
			});
			texels += width * height;
		}
		rdpq_tex_multi_end();
	}
	t3d_state_set_drawflags(T3D_FLAG_SHADED | T3D_FLAG_DEPTH | T3D_FLAG_CULL_BACK | (surface == 1 ? 0 : T3D_FLAG_TEXTURED));
}

/* a material whose overlay is left out (level_horizon.py can_dim: one opaque
texture times the light), darker by the overlay's mean, of 255 */
static void record_dimmed_material(int index, int dim)
{
	const struct level_material *material = &level.materials[index];
	int offset = material_offset(material);
	/* (texel x light twice, but not all of the second time) */
	int doubled = material->flags & MATERIAL_DOUBLE, again = doubled ? 2 * dim - 255 : dim;
	int shift = material_tile_shift(material);

	begin_horizon_mode();
	if (offset)
	{
		/* (light x (texel + offset) x dim: can_dim keeps the bracket's part
		under the 1.5 that a cycle can hold) */
		rdpq_mode_combiner(RDPQ_COMBINER2((TEX0, 0, ENV, PRIM), (0, 0, 0, TEX0),
			(COMBINED, 0, SHADE, 0), (0, 0, 0, COMBINED)));
		rdpq_set_prim_color(RGBA32(offset * dim / 255, offset * dim / 255, offset * dim / 255, 255));
		again = dim;
	}
	else if (doubled)
		rdpq_mode_combiner(RDPQ_COMBINER2((TEX0, 0, SHADE, 0), (0, 0, 0, TEX0),
			(COMBINED, 0, ENV, COMBINED), (0, 0, 0, COMBINED)));
	else
		rdpq_mode_combiner(RDPQ_COMBINER2((TEX0, 0, SHADE, 0), (0, 0, 0, TEX0),
			(COMBINED, 0, ENV, 0), (0, 0, 0, COMBINED)));
	/* (the fog in the blender's first pass: record_material) */
	if (!want_antialias)
		rdpq_mode_blender(RDPQ_BLENDER((IN_RGB, ZERO, IN_RGB, ONE)));
	rdpq_mode_end();
	again = again < 0 ? 0 : again;
	rdpq_set_env_color(RGBA32(again, again, again, 255));
	upload_sprite(level.sprites[material->texture], &(rdpq_texparms_t){
		.s = {.repeats = REPEAT_INFINITE, .scale_log = shift},
		.t = {.repeats = REPEAT_INFINITE, .scale_log = shift},
	});
	t3d_state_set_drawflags(T3D_FLAG_SHADED | T3D_FLAG_DEPTH | T3D_FLAG_TEXTURED |
		(material->flags & MATERIAL_TWO_SIDED ? 0 : T3D_FLAG_CULL_BACK));
}

/* the level's batches whose overlay is left out, darker by its mean, a material
at a time */
static void draw_horizon_dimmed(struct level_horizon *horizon)
{
	const uint8_t *dims = horizon->file + horizon->header->dims_offset;
	uint16_t *dimmed = level.visible + level.header->batch_count - horizon->dimmed_count;

	for (int left = horizon->dimmed_count; left;)
	{
		int material = level.batches[dimmed[0]].material;
		int dim = dims[level.batches[dimmed[0] + 1].material], others = 0, m = 0;

		while (m < HORIZON_DIM_MODES && horizon->dim_modes[m].mode &&
			(horizon->dim_modes[m].material != material || horizon->dim_modes[m].dim != dim))
			m++;
		/* (more than there is room for, which no level has, and a texture that
		did not load: undimmed) */
		if (m == HORIZON_DIM_MODES || level.materials[material].texture < 0 || !level.sprites[level.materials[material].texture])
			set_material(material);
		else
		{
			if (!horizon->dim_modes[m].mode)
			{
				rspq_block_begin();
				record_dimmed_material(material, dim);
				horizon->dim_modes[m].mode = rspq_block_end();
				horizon->dim_modes[m].material = (uint16_t)material;
				horizon->dim_modes[m].dim = (uint8_t)dim;
			}
			rspq_block_run(horizon->dim_modes[m].mode);
		}
		for (int i = 0; i < left; i++)
		{
			int b = dimmed[i];

			if (level.batches[b].material != material || dims[level.batches[b + 1].material] != dim)
			{
				dimmed[others++] = (uint16_t)b;
				continue;
			}
			draw_batch(b);
			renderer.triangles += level.batches[b].triangle_count;
			renderer.batches++;
		}
		left = others;
	}
}

/* how low the views of a level with its hills see the sky (draw_painted_sky) */
static const struct painted_skyline *horizon_skyline(void)
{
	return level.horizon->skyline;
}

/* whether the level hides a cell from the eye's place: by the cell's own bit, where
the table has them, or every batch that the cell stands for (seen: level_sight_row's,
or NULL). A row may end in the middle of a word: the cell has no batch past that, and
the last row has the bytes after it (load_level_sight) */
static int horizon_cell_hidden(const struct level_horizon *horizon, int c, const uint8_t *seen)
{
	if (!seen)
		return 0;
	if (horizon->own_bits >= 0 && !in_sight(level.objects_seen, horizon->own_bits + c))
		return 1;
	for (int w = horizon->first_word[c]; w < horizon->first_word[c + 1]; w++)
	{
		uint32_t bits;

		memcpy(&bits, seen + horizon->word_place[w] * sizeof(bits), sizeof(bits));
		if (bits & horizon->words[w])
			return 0;
	}
	return 1;
}

/* another projection for the view's own matrix, the stack's */
static void horizon_project(const T3DMat4FP *projection)
{
	t3d_matrix_set_proj(projection);
	t3d_matrix_push_pos(1);
	t3d_matrix_pop(1);
}

/* the view's hills after the level's opaque materials, which stand before them:
its cells in view, a surface at a time, but those that the level itself hides
(sight: level_sight_row's) */
static void draw_horizon(struct level_horizon *horizon, const T3DViewport *viewport, const uint8_t *sight)
{
	const struct horizon_header *header = horizon->header;
	const struct horizon_choice *choice = &horizon->choices[renderer.view_count - 1];
	uint32_t surfaces = 0;
	/* (the view's batches are in level.sorted by now: this table is free) */
	uint16_t *list = level.visible;
	T3DMat4FP *projections = horizon->projections[renderer.frame_index % FRAMES_IN_FLIGHT][renderer.view_count - 1];
	int count = 0, beside = 0;

	draw_horizon_dimmed(horizon);
	for (int i = 0; i < choice->count; i++)
	{
		const struct horizon_cell *cell = &horizon->cells[choice->cells[i]];

		if (!batch_in_frustum(&viewport->viewFrustum, cell->minimum, cell->maximum, 0) ||
			horizon_cell_hidden(horizon, choice->cells[i], sight))
			continue;
		for (int b = cell->first_batch; b < cell->first_batch + cell->batch_count; b++)
		{
			list[count++] = (uint16_t)b;
			surfaces |= 1UL << horizon->batches[b].surface;
		}
		if (i < choice->beside)
			beside = count;
	}
	if (beside)
	{
		/* (in the depth alone. With a matrix that also moved them, the
		corners of two cells side by side could round to different pixels,
		and the sky showed between them) */
		T3DMat4 projection = viewport->matProj;

		t3d_mat4_to_fixed(&projections[0], &projection);
		projection.m[3][2] /= 1.f + HORIZON_BEHIND / horizon_from();
		t3d_mat4_to_fixed(&projections[1], &projection);
		data_cache_hit_writeback(projections, 2 * sizeof(*projections));
	}
	for (int surface = 0; surface < 2 + header->texture_count; surface++)
	{
		if (!(surfaces & 1UL << surface))
			continue;
		if (!horizon->modes[surface])
		{
			rspq_block_begin();
			record_horizon_mode(horizon, surface);
			horizon->modes[surface] = rspq_block_end();
		}
		rspq_block_run(horizon->modes[surface]);
		if (beside)
			horizon_project(&projections[1]);
		for (int i = 0; i < count; i++)
		{
			const struct horizon_batch *batch = &horizon->batches[list[i]];

			if (beside && i == beside)
				horizon_project(&projections[0]);
			if (batch->surface != surface)
				continue;
			draw_vertices_and_strips(horizon->vertices + batch->vertex_pair, batch->vertex_count,
				horizon->file + header->strips_offset + batch->strips * 8);
			renderer.triangles += batch->triangle_count;
			renderer.batches++;
		}
		if (beside && beside == count)
			horizon_project(&projections[0]);
	}
}

/* ---------- what stands before them */

/* room for count more in this frame's node matrices for what stands past the
game's range, within a share of them, and those taken: a room of their own, so
that nothing far takes the place of anything near. All but the players leave the
room that those took in the last frame (as matrices_fit) */
static int horizon_matrices_fit(int count, int share, int player)
{
	struct level_horizon *horizon = level.horizon;
	int kept;

	if (!horizon)
		return 0;
	if (horizon->matrix_frame != renderer.frame_index)
	{
		horizon->matrix_frame = renderer.frame_index;
		horizon->matrix_count = 0;
		horizon->player_matrices_last = horizon->player_matrices;
		horizon->player_matrices = 0;
	}
	kept = player ? 0 : horizon->player_matrices_last + HORIZON_PLAYER_MATRICES - horizon->player_matrices;
	count += horizon->matrix_count;
	return count <= horizon->matrix_room / share && count + kept <= horizon->matrix_room;
}

static T3DMat4FP *horizon_matrices_take(int count, int player)
{
	struct level_horizon *horizon = level.horizon;
	T3DMat4FP *taken = (T3DMat4FP *)UncachedAddr(horizon->matrices) +
		renderer.frame_index % FRAMES_IN_FLIGHT * horizon->matrix_room + horizon->matrix_count;

	horizon->matrix_count += count;
	horizon->player_matrices += player ? count : 0;
	return taken;
}

static int horizon_matrices_have(const T3DMat4FP *matrices)
{
	const T3DMat4FP *first = level.horizon ? (const T3DMat4FP *)UncachedAddr(level.horizon->matrices) : NULL;

	return first && matrices >= first && matrices < first + FRAMES_IN_FLIGHT * level.horizon->matrix_room;
}

/* how small an object past the distance that the game asked for (visible_range)
is still drawn: as far as Halo drew it, in the pixels of its picture -- twice our
240 lines, and all but two players' views seen .85 as wide (main.c
set_window_camera_values), so they grow with a scope's zoom. What Halo always
draws, scenery and vehicles most of all, ends at sizes of our own */
static float horizon_least_pixels(const struct n64_object *object)
{
	float pixels = object->tier <= N64_TIER_ACTOR && renderer.view_total == 1 ? HORIZON_ACTOR_PIXELS : HORIZON_OBJECT_PIXELS;

	if (renderer.view_total == 2 && level.horizon->header->two_views_pixels)
		pixels = level.horizon->header->two_views_pixels;
	if (object->least_pixels)
		pixels = object->least_pixels * (renderer.view_total == 2 ? 0.5f : 0.5f * 0.85f);
	return pixels * screen_height * (1.f / 240.f);
}

/* whether a tree of cards (model_record.far_cards) that far away is drawn as some
of its own cards: only over far hills, and no nearer than a view without them
ends, where it is whole */
static int horizon_far_tree(float distance_squared)
{
	float from = renderer.pixels_per_unit * 240.f / screen_height *
		(renderer.view_total == 2 ? HORIZON_TREES_TWO : HORIZON_TREES);

	if (from < renderer.visible_range)
		from = renderer.visible_range;
	return renderer.horizon && distance_squared >= from * from;
}

/* A parked vehicle past the game's range that the ground hides is not drawn: a
dozen of them behind a ridge cost a frame over 4 ms in ares (one view alone: two
views' end sooner, horizon_least_pixels, and gained nothing). It is hidden when
the level stands before its highest point and both its sides, each
VEHICLE_MARGIN farther out than it reaches, its middle and halfway to both sides,
and stays so while the eye has moved too little for any of it to come out. Else it
is asked again at once, and drawn where nothing is known or the frame has fewer
lines left than it may take. (Six points are no proof for all of it: through a gap
between them one vehicle in 400 that showed was left out on Sidewinder, two pixels
of it; with four points it was one in 200, and six pixels.) Where the last answer
held for fewer than VEHICLE_HELD_FRAMES (the eye drives) it is drawn for a second:
the lines cost more than they save. One that moves or that somebody is on is always
drawn: new lines in every frame take longer than it does (.8 ms for three against
.4), and a rider must not vanish.
Only ground from HIDDEN_BY units on is asked: the nearer it is, the more of
what is behind it comes out as the eye moves. */
#define VEHICLE_MARGIN .6f
#define HIDDEN_BY 30.f
/* a frame's lines, and what one vehicle may take of them: with fewer left it is
drawn */
#define VEHICLE_LINES 8
#define VEHICLE_POINTS 6
/* one in sight is drawn: asked again so many frames later; and one whose answer
held for fewer than so many, so many later */
#define VEHICLE_SEEN_FRAMES 8
#define VEHICLE_HELD_FRAMES 6
#define VEHICLE_WAIT_FRAMES 30

static int point_hidden(float x, float y, float z)
{
	float to[3] = {x, y, z}, from[3], way[3], distance, part;

	for (int k = 0; k < 3; k++)
		way[k] = to[k] - renderer.cull_eye[k];
	distance = sqrtf(way[0] * way[0] + way[1] * way[1] + way[2] * way[2]);
	part = distance <= HIDDEN_BY ? 0.f : HIDDEN_BY / distance;
	for (int k = 0; k < 3; k++)
		from[k] = renderer.cull_eye[k] + way[k] * part;
	return n64_level_between(from, to);
}

static int vehicle_hidden(const struct n64_object *object)
{
	struct level_horizon *horizon = level.horizon;
	struct horizon_vehicle *answers = horizon->vehicles, *answer = NULL, *oldest = answers;
	float center[3], radius, way[3], flat, distance, moved = 0.f;
	long vehicle = object->key ? n64_parked_vehicle((long)object->key, center, &radius) : -1;
	int was_hidden;

	if (vehicle == -1)
		return 0;
	if (horizon->lines_frame != renderer.frame_index)
	{
		horizon->lines_frame = renderer.frame_index;
		horizon->lines = VEHICLE_LINES;
	}
	for (int i = 0; i < HORIZON_VEHICLES && !answer; i++)
	{
		if (answers[i].vehicle == (uint32_t)vehicle)
			answer = &answers[i];
		else if (renderer.frame_index - answers[i].frame > renderer.frame_index - oldest->frame)
			oldest = &answers[i];
	}
	for (int k = 0; k < 3; k++)
		way[k] = center[k] - renderer.cull_eye[k];
	flat = way[0] * way[0] + way[1] * way[1];
	distance = sqrtf(flat + way[2] * way[2]);
	flat = sqrtf(flat);
	if (distance <= HIDDEN_BY + radius)
		return 0;
	was_hidden = answer && answer->hidden && !memcmp(answer->at, center, sizeof(answer->at));
	if (was_hidden)
	{
		for (int k = 0; k < 3; k++)
			moved += (renderer.cull_eye[k] - answer->eye[k]) * (renderer.cull_eye[k] - answer->eye[k]);
		if (sqrtf(moved) * (distance + radius - HIDDEN_BY) <= VEHICLE_MARGIN * HIDDEN_BY)
			return 1;
		if (renderer.frame_index - answer->frame < VEHICLE_HELD_FRAMES)
		{
			answer->hidden = 0;
			answer->wait = VEHICLE_WAIT_FRAMES;
			return 0;
		}
	}
	else if (answer && !answer->hidden && renderer.frame_index - answer->frame < (uint32_t)answer->wait)
		return 0;
	if (horizon->lines < VEHICLE_POINTS || flat <= 0.f)
		return 0;
	if (!answer)
		answer = oldest;
	answer->vehicle = (uint32_t)vehicle;
	answer->frame = renderer.frame_index;
	memcpy(answer->eye, renderer.cull_eye, sizeof(answer->eye));
	memcpy(answer->at, center, sizeof(answer->at));
	answer->wait = VEHICLE_SEEN_FRAMES;
	answer->hidden = point_hidden(center[0], center[1], center[2] + radius + VEHICLE_MARGIN);
	horizon->lines--;
	if (answer->hidden)
	{
		answer->hidden = point_hidden(center[0], center[1], center[2]);
		horizon->lines--;
	}
	for (int i = 0; i < 4 && answer->hidden; i++)
	{
		float out = (i < 2 ? radius + VEHICLE_MARGIN : radius * .5f) / (i & 1 ? flat : -flat);

		answer->hidden = point_hidden(center[0] + way[1] * out, center[1] - way[0] * out, center[2] + radius * .5f);
		horizon->lines--;
	}
	return answer->hidden;
}

/* A body past the game's range is half a pixel wide: its triangles missed the
pixels in many pictures, and it came and went as it moved. It is drawn as wide as
HORIZON_BODY_PIXELS there, about its middle, and as tall as it is: *widened, with
its nodes in `nodes`; or the object as it is */
static const struct n64_object *horizon_widened(const struct n64_object *object, float distance_squared,
	struct n64_object *widened, float (*nodes)[13])
{
	float wider = HORIZON_BODY_PIXELS * sqrtf(distance_squared) / horizon_distance(HORIZON_BODY_WIDTH);

	if (!object->biped || wider <= 1.f || object->node_count > HORIZON_BODY_NODES)
		return object;
	for (int n = 0; n < object->node_count; n++)
	{
		memcpy(nodes[n], object->node_matrices + n * 13, sizeof(nodes[n]));
		for (int k = 0; k < 2; k++)
		{
			for (int axis = 1; axis < 10; axis += 3)
				nodes[n][axis + k] *= wider;
			nodes[n][10 + k] = object->center[k] + (nodes[n][10 + k] - object->center[k]) * wider;
		}
	}
	*widened = *object;
	widened->node_matrices = nodes[0];
	/* (its matrices are for this view's distance alone) */
	widened->key = 0;
	return widened;
}
