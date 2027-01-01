# N64 port: working notes

Findings that steer the port (from reading the game's code, October 2026).
`port/n64/README.md` will describe the finished design; this file is the
running notebook. Paths are relative to `source/`.

## Starting a split-screen game without the menus

- Xbox split screen is a real network game (server + client over loopback).
  The N64 does not need that: `_game_connection_local` supports up to 4
  local players, and the game engine runs whenever
  `game_variant_global.game_engine_index != 0`.
- Before `main_setup_connection` (main.c `main_loop` prologue, after
  `game_initialize`/`console_startup`): `game_set_game_variant_from_name`
  ("slayer", "team_slayer", "ctf", ...; game.c:1087), `player_spawn_count = N`,
  `main_set_map_name("levels\\test\\wizard\\wizard")` (clears
  want_to_be_at_main_menu), then `main_disallow_persistent_storage()`
  (main_set_map_name turns it on). `main_menu_scenario_loaded` must be FALSE.
- `create_local_players` (main.c:752): local player index = controller
  index, players in ascending controller order; names empty (NULL network
  player). Team games: round robin; FFA under HALO_LINUX: team = datum.
- Engine table: 1 ctf, 2 slayer, 3 oddball, 4 king, 5 race.
- Local time cap: dt capped at 1/15 s (main.c:2195), at most 7 ticks; the
  game slows down below 15 fps.
- Postgame on a local connection jumps to state 3; the loop must notice
  `game_engine_force_single_screen()` and `main_reset_map()`.
- TRAP: `scenario_switch_structure_bsp` (every map load) does
  `main_stop_time`/`main_start_time`; the end of `main_loop`'s frame resets
  `halt_time_scale`. Keep the game's own `main_loop` (main.c), hook it with
  `#ifdef HALO_N64`.
- Nothing draws before game time 3 when an engine runs (main.c:3297).

## What the game needs from the (excluded) renderer

- No simulation reads render results. Required anyway:
  - `render.frame_index` incremented per frame; particles die when
    `frame_index - last_rendered_frame_index > 15` (the particle renderer
    must refresh it).
  - `render.camera`/`render.frustum` per window (`render_camera_build_frustum`,
    keep render/render_cameras.c: pure maths), `render.local_player_index`.
  - `first_person_weapon_render_update()` per window (builds the FP node
    matrices effects attach to).
  - `interface_draw_screen()` per window: motion sensor, HUD sounds,
    pickup prompts, message timers, target-name hold all advance inside it.
  - `rasterizer_globals`: screen_bounds 0,0,640,480 / frame_bounds
    48,36,592,444 (compute_window_bounds builds the views from them),
    near/far clip 0.0625/1024, the vblank callback
    (`rasterizer_set_vblank_callback`) incrementing
    `frame_and_vertical_blank_index` (main_rasterizer_throttle spins on it).
  - `rasterizer_debug_options` defaults: debug_model_lod (0x08) = NONE,
    draw_first_person_weapon_first (0x0E) = TRUE, dynamic_screen_geometry
    (0x22) = TRUE, zoffset (0x58) = 1/256.
  - `_texture_cache_bitmap_get_hardware_format` returning NULL skips a HUD
    element.
- Keep: render/render_cameras.c, rasterizer/rasterizer_geometry.c (lightmap
  sampling for unit illumination), rasterizer/rasterizer_swizzle.c,
  shaders/*.c, text/draw_string.c.
- HUD primitive: `rasterizer_psuedo_dynamic_screen_quad_draw(params, v[4])`;
  text: `draw_string`/`draw_unicode_string` with a glyph callback.
- Node matrices: computed on the tick (objects.c `object_compute_node_matrices`),
  read with `object_get_node_matrices`. Skinning:
  `node_matrices[i] * node->runtime_default_inverse_matrix` (models.c:818).
  LOD in `render_model` (models.c:838): detail_cutoff_pixels.

## Map data (tools/n64)

- Xbox MP map tag data ~7 MB; 2.9 MB of it is Xbox model geometry.
  Converted Chill Out: 4.13 MB (antr 1.74 MB, effe 0.57 MB, sbsp 0.34 MB,
  coll 0.21 MB). All 345 animations uncompressed (layout per node:
  rotation 4 x int16, translation 3 floats, scale float; animated ones per
  frame, the rest in default data).
- Bitmap pixels and sound samples are outside the tag data (in the file).
- Layouts from Invader's definitions (~/n64/invader, GPL-3, read at run
  time). The sbsp tag instance must have no address and the BSP header
  signature 'sbsp' (cache_files.c asserts).

## The HUD (October 2026)

- The HUD's bitmaps are premultiplied: Halo blends them as colour +
  framebuffer * (1 - alpha) (`_shader_framebuffer_blend_function_alpha_multiply_add`).
  The RDP's additive blending wraps around (libdragon says so; it drew dark
  boxes over bright walls), so the sprites are stored straight and a mostly
  transparent quad colour (a glow) blends with its brightest channel as
  alpha.
- Meter bitmaps hold the fill order in their colour and the shape in alpha.
  Halo's meter shader (decoded from the register combiner words in
  `rasterizer_xbox_dynavobgeom.c`): texels with order < flash colour alpha
  are full, coloured min to max colour by order (+ flash colour where order
  >= min colour alpha); the rest take the background; alpha kill outside the
  shape; the framebuffer keeps tint alpha (full) or background alpha
  (empty).
- Damage indicators are rotated 128x128 bitmaps: more than TMEM, drawn in
  strips.
- Slayer looks up "ui\\multiplayer_game_text" by name every frame:
  `tag_loaded` remembers recent answers on the N64.
- The stack: Halo needs ~97 KB of stack; libdragon keeps 64 KB above the
  heap, so the heap's top was being overwritten (seen as z-buffer values in
  pointers once the HUD's allocations reached that far). The game now runs
  on its own 256 KB stack.

## Far hills (December 2026)

- `levels/<map>.hzn` is a level's horizon (`tools/n64/level_horizon.py`, which
  has the file's format): the same level simplified for the distance. With it a
  view shows all of the level, in Halo's own fog and not in ours. The converter
  makes it with the map, for the maps of `LEVELS`; without a C compiler, or where
  the program that makes the mesh fails, it says why and the level has none. The
  game's side is `port/n64/src/n64_horizon.h`.
- The mesh's triangles are joined within .45 unit of the level (.08 for
  structures), and then the ground sinks wherever it lies above the level's, which
  would hide who stands there. So .45 does not bound the finished mesh: in Blood
  Gulch its ground is .22 units off on the mean and 1.09 at most, its rock .06 and
  1.09, its structures .01 and .70. Sidewinder's and Ice Fields' structures are
  joined within .24 (`ROUGHER`): a third and a quarter fewer triangles, 50 and 43 KB
  that their HUD at 640x240 is short of.
- The level's own batches are drawn near the eye, the mesh from 30 units on (21.6
  with two views, and nearer with fewer pixels a unit, never under 21.6). The
  mesh is cut into cells; a batch is drawn until every cell that it lies in is far
  enough, so a piece changes whole and no gap opens. Side by side both are drawn:
  there the mesh has .3 unit more depth and the same place on the screen, so that
  the level stands before it.
- From 20 units on (12 with two views) an overlay is left out, a second pass over
  its batch's pixels: the batch is drawn darker by its mean instead.
- The game does not know of it. `n64_render_visible_range` and the objects that
  count as seen are those of the fog without hills; what is drawn past that is only
  drawn (`n64_render_object_far`): players to 90 units (45 with two
  views), as Halo's own cutoff in pixels has it; vehicles from 2.5 pixels (5 with
  two views); scenery and items from 5. On Sidewinder, Ice Fields and Danger Canyon
  vehicles, scenery and items end at 8 with two views (`TWO_VIEWS_PIXELS`). A body
  there is never drawn narrower than a pixel: half a pixel wide it came and went as
  it moved.
- FAR HILLS in SETTINGS decides which games have them (`horizon_wanted`), once, as
  the level loads. OFF: none, and the file is not read. ON: with any number of
  players, where there is room. AUTO: one player always; at the N64's drawing speed
  (`n64_render_slow`) two players, but not on Sidewinder and Blood Gulch, where they
  took 11 to 21 ms at the longest views (at most 4 on the other two maps), and three
  and four never; on a faster machine any number, but four not at 640 pixels across.
  The sky and Halo's fog go with the hills. A test program that starts a game without
  the menu has measured no frame: the speed reads as the N64's from then on.
- The hills are loaded only where 256 KB of the heap stay free past them
  (`HORIZON_HEAP_MARGIN`). That is asked right after the level's geometry, before
  its textures and the models are loaded, so it does not say what the models have in
  the match: the rules below do.
- The screen's resolution comes before them: a display that has too little room
  because of them alone has theirs (`horizon_give_way`). That goes by the heap's
  total. Where the display then finds no piece large enough, and the game keeps its
  320x240, the hills are loaded again (`display_hills`); where a smaller one of the
  high detail modes is made instead, they stay away for the match. A level without
  them, or with a file of another level, is drawn as before.
- The HUD at 640x240 leaves the models their room and 240 KB of headroom
  (`HUD_DETAIL_HEADROOM`). Of the headroom 176 KB may be the hills'
  (`HILLS_IN_HEADROOM`): they give them back in the match when a model needs them,
  by the next rule. Where a surface then finds no piece large enough, the HUD is
  tried once more without them.
- The models come before them too. A body past the old range loads its model into
  spare heap only (`FAR_MODEL_MARGIN`), pushes nothing out, and what it loaded does
  not count in the models' byte budget for anything nearer (`models.far_bytes`): a
  grenade had found the budget full of vehicles far away. Where something nearer
  finds no heap, such a model goes first. Where that is not enough, the hills give
  theirs back at the next frame's start, and what was held back for want of room is
  asked for again. But a view that jumps (a new life) has the models of two places in
  the frames in flight, and Ice Fields lost its hills so in the first seconds. So a
  shortage must last (`model_missing`). A body, a gun or an item may drop what
  neither its frame nor the last one drew (`load_model`, `idle`), so it has room in
  the frame after the jump; is there none, the hills go. Scenery without room takes
  them when that lasts longer than the frames in flight, and a push-out of a lower
  tier's model alone does not. The arms, pushed out in such a jump, are asked for
  again once those frames are done, not after `ARMS_HOLD_FRAMES`: are they pushed out
  again within a third of that time, the hills go for them (`push_out_drop`). While
  the hills are there their memory is the reserve: a near model's load leaves 64 KB
  free in place of 96 (`HILLS_MODEL_HEAP_MARGIN`), and the hills go too once less than
  that is free.
- An object past the old range has its node matrices in a room of the hills' own
  (`HORIZON_MATRICES`, in their block), not in the frame's 640. Those are for all
  views and are given in the order of drawing: with the far objects among them they
  could run out, and an object that finds none is left out whole, a player beside
  the eye or the gun in the hand of the second view. When the hills' room is full
  the far object is left out, and everything but the players leaves the room that
  the players past the range took in the last frame. A level that leaves the heap
  less than 768 KB past them, as Ice Fields does, gets 224 of them, not 320
  (`HORIZON_MATRICES_FEW`, 18 KB less). In the other tables of a frame, too, nothing
  far keeps a place from anything near: `converted`, `long_objects`,
  `standin_pending`.
- A game of more than 12 players, or a frame that nearly filled the 640, asks for
  bigger blocks of frame matrices (`n64_render_many_players`). With three or four
  views the hills and their sky go if what they hold is what those blocks are short
  of: on Ice Fields, 4 players and 12 bots in one place took 677. With two views they
  stay: 2 players and 14 bots got the blocks on three of the four maps with the hills
  and without (Sidewinder just so), on Ice Fields in neither case.
- A sight table (`level_sight.py`) and the hills work together: the table leaves
  out batches and objects of the level, and a cell of the mesh when it hides every
  batch that the cell stands for (`horizon_cell_hidden`), or when it hides the cell
  itself: one large batch in sight often shows nothing of a cell. For that
  `level_sight.py objects` gives each cell a bit of its own. It proves hidden the
  mesh's triangles there and those of the level that the cell stands for
  (`sight_targets`): the mesh lies now over the level, now under it. The level's file
  is the same with hills and without, so the table's check takes it; the cells' bits
  hold for one mesh only (`mesh_check`: its triangles' places, not its light, which
  may differ a little from one computer to another) and are not used with another;
  the converter then says so. (Light that differs by more can make another mesh: it
  has a part in which edges the simplifier takes away.)
- With one view an empty vehicle at rest past the old range is not drawn while the
  ground hides it (`vehicle_hidden`): six lines through the level's collision, to
  its highest point, its middle, both sides and halfway to them, asked again when the
  eye has moved far enough for any of it to come out. Whatever is not known is drawn,
  and so is a vehicle that moves or has somebody on it. While the eye moves so fast
  that an answer holds for a few frames only, the vehicle is drawn, and asked about
  once a second.
- The pines of Sidewinder, Ice Fields and Danger Canyon are cards, which the
  simplifier cannot join. Over the hills, from 55 units on (45 with two views, 32
  with three or four: where a view without hills ends), they are a quarter of their
  triangles: some of their own cards, most of them larger (`tools/n64/far_cards.py`,
  picked by their picture and kept as a list). A model has the mark in its record's
  region count (its top bit). Such a tree is hidden as its near version is, whose box
  the sight table's pieces hold. The models' files for three and four players have them
  too, for the machines that show the hills there; elsewhere they are a few KB that
  nobody sees.
- Over the hills there is Halo's own sky (`tools/n64/sky.py`, `OPEN_MAPS`): the dome,
  the clouds, Threshold, Basis and the ring, in the model's order, for Halo draws
  them so and without depth. Its stars are a small tile that repeats and is added to
  the dome's colours; a view narrower than `PAINTED_STARS_ANGLE` (a scope)
  has none, as their texels would be squares there. The sky needs the hills: without
  them it would show where the level is cut off, so then Blood Gulch has its gradient
  and the others their haze, as before.
- The sky is painted down to the skyline, the last part of the hills' file: by block of
  16 x 16 x 1 units where eyes are, in each sixteenth of the compass, how high the hills
  hide it (`horizon.c put_skyline`, by rays from the places that a player can walk
  to; `n64_painted_sky.h painted_skyline`). From a place of no block it goes down to
  the horizon. The frame's clear is left out, and the rows under the sky are filled.
- Marks (bullet holes, scorch, blood) fade out where a view without hills ends:
  past it each is a pixel or two, and a fight leaves dozens.
- "debug_no_horizon": the level without its hills.

## Panes of glass (December 2026)

- `levels/<map>.glass` is a level's glass (`tools/n64/glass.py`, which has the
  file's format). Of the Xbox multiplayer maps Derelict, Chill Out and Prisoner have
  some; the campaign's levels have some that is not written and not drawn yet;
  the level's own file leaves glass out as before, so it and its sight table are
  the same with this file and without.
- The code is a module, rom:/glass.dso (`port/n64/src/n64_glass.c`), loaded right
  after the level's geometry where there is such a file and 256 KB of the heap are
  free beside it (`N64_GLASS_HEAP_FREE`). Else the level is drawn as before. With its
  file and its blocks it then takes 10 to 45 KB. (The least of the heap in Yoyorast's
  games: 489 KB with it and 507 KB without, 1 player and 11 bots, the same models drawn.)
- The maps of `LOOKS` in `glass.py` have Halo's tint and its reflection; any other
  map's glass is thin panes in one colour. A reflecting pane is drawn alone, for its
  texture coordinates follow the eye and the farthest must be first. Thin panes are
  drawn up to 60 vertices at once, whichever way they face: Yoyorast's 380 triangles
  are 16 batches.
- Custom Edition maps draw signs and stripes with a glass shader too: what reflects
  nothing and lies on a wall is left out (`without_signs`). H2 Zanzibar's grates stay,
  as thin panes: they stop players.
- They are the last of a view's world, after its particles: a body, an item, a shot
  or a camouflaged player behind a pane is seen through it. What writes no depth
  (smoke, a glow, a shot, a camouflaged player) is tinted before a pane too, as if it
  were behind it. A pane's opacity goes with the view's fog (the shade's alpha), or it
  would stand alone in the fog where the walls about it have faded.
- A pane is drawn from the side that its triangles face, as in Halo: nothing shows from
  behind Chill Out's window and a sixth of Yoyorast's glass. A shader's "two sided" flag
  is not read, for the maps that have it have both sides' triangles (H2 Zanzibar).

### The pieces of a pane that breaks

- Halo makes them in `breakable_surface_effect` (`source/physics/breakable_surfaces.c`):
  places, number, speeds, spin and radius from its globals and the damage's own tag,
  which the cartridge has. There the module takes them over (`n64_glass_breaking`) in
  place of `particle_new`, which the N64 leaves at once. What the particle's tag says
  (life, fall, least size, picture) is the end of the level's file
  (`tools/n64/glass_pieces.py`). Of Halo's multiplayer maps only Prisoner has panes
  that break: two, of 32 to 42 and 48 to 64 pieces (by chance). Some of the campaign's
  levels have such panes, whose glass is not drawn yet.
- They are not `n64_particle_spawn`'s: its allowance (64 at once, 32 with three or four
  views) is the muzzle flash's and the impact's of the same shot too. The module has its
  own room, 128 pieces, taken from the heap as a pane breaks (8 to 16 KB on Prisoner)
  and given back when the last one is gone. Of a pane with more (Immure's have about
  690) as many are kept as have room, by chance.
- Display only. The game's shared random numbers are not asked for, and the local ones go
  on as if nothing had been made.
- Halo's pieces face the eye and turn on the screen, drawn where they are brighter than
  what is behind them, which at 320x240 is next to nothing. These turn in space, so that
  their corners are made once for all views, and are blended by an opacity
  (`glass_pieces.py STRENGTH`). Each is bent along its middle: a flat one that turns its
  edge to the eye is a line that comes and goes.
- A view's fog takes the corners' alpha, so a piece whose life ends in the air shrinks in
  its last moments, where Halo's fades.
- A piece is gone where it meets the level, as Halo's: its way is looked ahead along, a
  third of a second at a time, up to a quarter of a pane's pieces a frame, or 8 (more when a
  frame takes longer than 58 ms). Halo's sound of each piece and its dust there are not
  made.
- Their code makes the module 7 KB larger in memory on every level with glass.

## Simplified models (October 2026)

- Each part of a model (one per shader: glove, hand, gun body...) is
  simplified on its own, so a vertex on an open edge must not move: the
  first versions let part edges and the seams between rigidly skinned nodes
  drift, which opened holes in the first-person hands and weapons (the
  plasma pistol went from 20 open edges to 167). Locked now, and a collapse
  is also refused when it turns a triangle more than 60 degrees (a fold
  faces away and is culled) or breaks the link condition. Checked with a
  script that counts open edges and same-direction edges per model.
- The first-person models are simplified whole instead, over the poses of
  their animations (first_person.py): with 37 nodes nearly every vertex of
  the hands was locked here. A model without animations still goes part by
  part, and so do some of a Custom Edition map's:
- Custom Edition weapons are made of many open shapes, and some came out
  worse that way at the same number of triangles (a needler left 1,437
  pixels open, not 1,004). So on those maps each model is tried both
  ways first (first_person_choices, in converters of their own): the new
  one may leave at most half a pixel more open (the mean of every 8th
  frame of the weapon's animations, of 320x240) on a 4:3 and on a wide
  screen (of the triangles alone, on 240x135 points: a texture's
  transparent texels count as solid), need no more memory as the game
  counts it (data, textures, 768 bytes a batch for the recorded
  commands), and have at most an eighth, or one, more batches. The hands
  come last and are compared in the whole view, with each weapon: alone
  they looked better with a pair of SMGs, but the part-by-part hands had
  their holes behind the weapon and the view had more. Where the hands
  stay part by part, a weapon that opens a hole beside them goes back
  too. The overlays' own poses (walking, sway, recoil: small moves of
  the idle one) are not looked at: the idle pose counts once more for
  each of their frames, or it weighs too little. The number of triangles
  goes up or down for all that, seven tries a search at most (the hands
  are searched again after a weapon went back); else a model goes part
  by part. 5 to 8 minutes of processor time a map; Halo's own maps do
  not need that comparison (all six sets of each were compared), but in
  Infinity's sets for 3-4 players, with their smaller first-person
  textures, a model that would need more memory stays part by part
  (first_person_checked: the skull at LOW, 558 bytes).
- A weapon is looked at without the hands too, as ARMS on AUTO shows it
  on the N64 (close_gaps, every map): held still, in four frames of its
  idle animation, the largest gap in it may be 5 pixels larger (of
  320x240) than part by part. A gap is background within the source's
  outline that the model closes round, or closes with the screen's sides
  and bottom (gaps). The mean of all frames hides one: the fuel rod
  gun's handle opened by 142 pixels at LOW for 3-4 players. More
  triangles do not close it (the skull had 26 to 34 pixels from 316 to
  640 triangles): the edges beside a gap show few pixels, so their
  collapse is cheap. The source's triangles that cover the gap are held
  as they are instead (Shape.hold), on top of the number of triangles
  (within it the fuel rod gun lost the knob at its front), and the model
  is made again, six times at most; part by part where that does not
  help or needs more memory. Two more faults count as gaps and are closed
  the same way. A light behind its cover (light_spot): the fuel rod gun
  showed 35 to 62 green pixels beside its handle, the glowing rod behind
  opaque triangles that were gone; only what glows (MATERIAL_GLOW) is
  looked at, for a dark part behind a dark one does not show. And a piece
  of the outline that the model made part by part has and this one lacks
  (lump), 5 pixels thick and over 100 in all: the fuel rod gun's knob, the
  rocket launcher's front grip on Custom Edition maps.
- Model shaders can be two-sided (shader_model flags bit 1; transparent
  shaders bit 2, meters bit 1): those batches draw without back-face
  culling. In Wizard only the needler's core is.
- The near models are Halo's low level, which Halo draws only when small on
  the screen. The Warthogs' low level folds the air intake on the hood to a
  spike (one front corner for two), so that piece alone is the medium
  level's (unfold.py: 3 triangles more, in the lighter set too).

## The level's depth against the objects' (December 2026)

- The RSP multiplies the projection by the camera in 16.16 and cuts the low
  bits. With a far plane the depth's row was the camera's times 1.0006, cut
  apart from w's row; times a level corner's place in the world (up to 10,000
  N64 units), the level's depth was up to 13 steps off at 4 to 7 units, by the
  place and the look, while the objects, near their own origin, were right.
  Decals and particles, placed by the CPU, were right too, so all of these
  stood in the level or off it.
- The world's projection now has no far plane (`depth_from_w`): both rows are
  cut alike, and a corner of the level has the depth of an object at that place
  (tests/test_n64_level_depth.py does the RSP's sums). With a projection made
  smaller (`fit_projection`, a scope far from the map's middle) they are still
  up to 6 steps apart at 4 to 7 units; it was 26. What the CPU places has the
  same depth (`NO_FAR_PLANE`). The fog, the CPU's culling and the first-person
  weapon are as before.
- What stays, for the level and the objects: tiny3d multiplies w by a gain of
  10 / 65536 and cuts it, so each vertex can be up to 5 steps too far at 5
  units, 1 at 25. A panel 2 steps nearer than its wall (`NEARER_STEPS`) can
  lose to it by that.
- Depth no longer ends at 200 units: the RSP left out each triangle wholly past
  that. Now the CPU's culling alone sets the limit, at 200 units or the fog's
  end if that is nearer, and a box that crosses it is drawn whole. Of 20 places
  on each map only Infinity's beam came in, seen from far off. Trails and beams
  end at the CPU's limit too (`z_most` of the effects' view), so none shows
  where the level does not.

## A scope's depth (December 2026)

- tiny3d rounds each corner's depth to a whole step, distance^2 / (32768 x the
  near plane's distance): .4 unit at 30 with Halo's plane, .0625 unit off. So
  far off a thin wall shares a step with what stands behind it, and a scope
  makes it large enough to see: Blood Gulch's teleporters showed the green
  inside of their frame through its back.
- A scope's view now has its near plane farther out (`scope_near`: 1.15 units at
  8 times, or .58 or .29; .28 at 2 times, or .14; .19 at 2 times with two
  players), but only while nothing stands in that narrow view up to there:
  objects by their spheres, King of the Hill's band, the level by its triangles
  as they are drawn (`n64_render_level_clear`, which says no in doubt: a level
  read as it is drawn has a batch that is not in memory by its box only). Not by
  the collision tree: that does not have what nobody can touch (water, a lamp's
  glow).
- tiny3d has no near clip, it cuts at the eye. A corner nearer than the plane
  gets depth 0, and its triangle a wrong depth all over, too far off: with the
  plane beyond a part of King of the Hill's band, a stripe of the band was
  missing on a body behind it. Corners are drawn as far out as the guard band
  (`N64_GUARD_BAND`, twice the picture), so the question is as wide as that.
- Effects before the plane are drawn as before, in front of everything
  (`z_least`; a sniper's trail in two parts), and marks and glows as far nearer
  than their surface as without the scope (`depth_pull`).

## First-person textures (October 2026)

- A weapon's first-person texture is one 512x512 atlas; squeezed into one
  64x64 CI4 texture it turned to coloured noise. First-person parts are now
  cut into windows of the atlas at 256x256 (models.py texture_windows),
  each its own 64x64-or-smaller CI4 texture with its own palette.
  first_person.py packs the pieces in use into fewer windows.
- The simplifier must not move a vertex on a texture seam either: a
  triangle could take its corner's texture coordinate from another island
  of the atlas.
- Halo doubles a model's colour against half-intensity lighting; the baked
  sky light here is whole, so model textures are no longer doubled (they
  saturated to white).
- Colour change (shader_model "change color source", the multipurpose map's
  blue on the Xbox): the texture's 16 colours are split, 0-7 outside the
  mask, 8-15 inside (level.py split_palette; mksprite keeps a paletted PNG's
  palette), and the renderer uploads a palette with 8-15 times the player's
  colour. No second RDP cycle for players any more.
- Transparent model shaders: meters (the plasma rifle's heat gauge, which
  drew as white noise) and numeric displays are left out (those on the
  player's own weapon are drawn apart: below); the rest are
  cut-out RGBA16 glows, unlit.
- Models and their textures are read from the cartridge when first drawn
  (the models file keeps per-model data after its tables) and dropped
  least recently drawn first past 256 KB / 192 KB: the heap went from
  145 KB free to ~770 KB.
- Debugging: port.json flag "debug_weapon=<weapon tag>" makes it the
  spawn weapon (n64_files.c n64_debug_text reads name=value settings).

## The displays and glows on the weapons (December 2026)

- The assault rifle's rounds and compass and the sniper rifle's trace and
  dial are parts of Halo's models whose shaders pick a bitmap's frame from
  the weapon's function values, or mix several maps that move with the
  time. A batch of a model is a recorded block and can do neither, so
  those parts are left out of the model and written apart
  (tools/n64/displays.py: fx/<map>.dsp, and their data in fx/dsp-<CRC-32>.bin,
  which the maps share) and drawn on the weapon after it,
  in the same depth. The rifle's faint line pattern is left out.
- The plasma rifle's heat gauge and the plasma pistol's ring of charge are
  meters in Halo: each texel of their map
  has a level, and the texels under the weapon's function value are lit, from
  green to red. Its picture has 16 colours, which stand for groups of levels,
  and a palette for each of 32 values: a new value loads another palette, and
  the gauge is one pass over its pixels at any value. Its mesh is drawn by
  tiny3d with the node matrices of the weapon just drawn, with no work for a
  point on the CPU, and has 8 triangles of Halo's 19: a point goes where no
  lit texel moves by more than a hundredth of the gauge's size. A texel is
  shown or not (alpha compare), its edge mixed with the weapon's colour in
  the palette, so that the RDP reads no pixel back. The gauge follows the
  function, not the heat: Halo's plasma rifle never shows less than a tenth.
  The pistol's ring is two triangles.
  In the emulator (ares) all of it takes 0.14 ms of the CPU in one view and a
  view of split screen; its triangles take about 0.2 ms of the RDP in one view
  and 0.1 in a view of four (calculated).
- The flamethrower's screen: the Xbox maps' has three meters (heat, firing,
  fuel in four blocks) on one map, so three palettes in one picture; the words
  under them (C, PSI) are mixed into their colours, for the bars lie over them.
  The PC maps' has a red bar that Halo's map moves with 1 - heat (it fills
  with the heat, from its foot) and three digits of the fuel. The bar is made
  as a meter; a digit's ten values are ten palettes of one picture, whose 32
  colours stand for the texels that are lit by the same values. In one view of
  240 lines a digit has 7 rows: there the digits are the rifle's 4x6 ones,
  upright on whole pixels, and at 480 lines Halo's own on the screen. In
  views of two and four they would have 3 rows, which nobody can read: they
  are left out there, the bar stays (the HUD has the count).
  The program looks at a display's data once, as it reads it: where the file
  is of another version of the converter, cut short, or points outside
  itself, the weapon has no display. The converter leaves
  one out, with a line, where a map's own weapon lacks a bitmap or a map of
  its shader, and halves a picture that has no room beside its palettes (2 KB:
  8 bits a texel with two meters). The function values are held to 0 to 1, as
  Halo's numeric shaders hold their counts.
  The bars are drawn 14 of tiny3d's depth steps before the gun, for the glass
  is not quite flat in the N64's model.
- The PC maps' fuel rod gun has two bars whose maps Halo slides and adds to the
  weapon's light: the battery's, green, goes back to the left with the weapon's
  age, and the heat's comes from the right, blue to red. They were static glows
  of the model: the battery always full, the heat always dark. Now they are two
  meters of one mesh (9 and 12 triangles of Halo's, 5 and 8 here) and one
  picture. The battery takes two palettes, 30 colours: it has a white middle
  and a green edge. A texel without light at a value is open there. The bars
  lie in a hollow of the housing. The N64's housing has fewer triangles, which
  go across the hollow in front of them, so they are drawn 60 steps of depth
  nearer (4 to 5 mm on the gun). With 45 and more nothing lit was hidden in
  the full model, with 55 in the smallest one of split screen. The PC
  Expansion's maps, and most Custom Edition maps, have this gun, so the list
  of a map's displays may have a sixth entry, and is 20 bytes longer then. A
  map without the gun, with five displays or fewer, keeps its files.
- A charged plasma pistol's glow is a lens flare of a light attached to
  the weapon in Halo, which the N64 has no lights for: a star drawn at the
  light's marker, as large as Halo's, on the player's own weapon without
  the part that is weaker than a tenth, and where a view has more pixels
  than one of 320x240 its middle alone (the white, a narrow green rim). Its
  pictures are of one byte a texel, the strength s; the RDP's combiner makes
  the colour for each pixel, (s - ENV) s + PRIM, so that the white has a
  smooth edge though it climbs within a few pixels. (One picture for all, of
  24x24 texels, how white and how strong, had teeth there: a texel was 10 to
  20 pixels of the own weapon's, and the RDP filters three texels.)
- A thrown plasma grenade is, in Halo, a light with a lens flare and a few
  clouds on its way; on its fuse, the two seconds that it lies still or sticks
  to someone, 80 clouds, 60 flashes and 60 bolts, added up. Here the same star
  stands for all of it, in the light's colour: 0.2 units on its way, on the
  fuse grown to 0.35 in a quarter second (the clouds' size) and turned with
  each tick; its light stays the same, so that it does not flicker. It is drawn
  where the grenade is drawn (a smoothed vehicle's), tested against the depth,
  its lower corners up to 0.4 units nearer from the grenade's first touch of a
  floor, which would cut it in half. Unzoomed, at most 26 pixels of a view of
  240 rows from its middle, 18 once the view shows three and 15 once it shows
  five. Where only its middle is drawn (a view with more pixels, a raised
  scope) that is 1.15 times as large, which over dark ground gives as much
  light in all as with its outer part. Its effects' own particles are left out
  while it is drawn. Found by what makes one -- a projectile whose fuse runs
  when it lies still, with a light and no contrail -- so custom maps' are found
  too, blue where a map's light is. A player it sticks to does not see it in
  the first-person view.
- A charged plasma shot is another projectile than a bolt: a ball about three
  times as wide, 15 units a second against 25, with a lens flare of radius
  half a unit and a contrail (half a unit wide at the shot, gone after 1.1 to
  1.3 s). The projectiles' module (src/n64_projectiles.c) draws the ball at
  its true size in its shooter's own view too (8 to 22 pixels of the picture;
  other views: 13 to 22, as before), the flare as a faint square around it,
  and the contrail as one ribbon of 6 triangles along its last second's way,
  sent as a strip; it is known by the tag's name. The ribbon fades within 2.5
  units of the eye: its shooter sees the ball, everybody else the trail. Eight
  shots have one at a time: a ninth in flight has none until one is free.
  The star at the muzzle (above) and the shot follow each other without a gap
  and are never in one picture: the tick that makes the shot ends the charge
  and moves the shot already (objects_update's second pass). The shot has no
  model, as in Halo: a view draws it past its share of glows, and where the
  module is out, or came in after the last tick, a dot of 3 to 6 pixels in its
  green stands for it (n64_charged_shot_next).
- They are a module, rom:/weapons.dso (src/n64_weapon_details.c), loaded when
  a view first shows such a weapon in its player's hands, or a glow, only if
  96 KB stay free besides, and given back 300 frames after the last one was
  shown. It is given back at once when other memory is short
  (src/n64_weapon_details_stub.c), before any model is refused or pushed out
  for want of room, a projectile's and one past the game's range included --
  with the next view if the HUD asks for it in a recording: the RSP cannot be
  waited for in one. While it is out nothing is drawn (the glass of the rifle
  is then empty) but a dot of 3 to 6 pixels for a plasma grenade, in its
  light's colour. To a model it gives way first and alone, LIVE SCORE alone
  before it (n64_hud_give_back_score); to all else with the HUD's text face,
  scope, live score, split screen reticles and one player's fine reticle
  (n64_hud_give_back_spare; its bytes count with theirs as free,
  n64_hud_spare_bytes). To the module those five are free in their turn:
  where its room is there, 96 KB besides, or at the heap's end, only with
  them, they go, the live score first and alone. The score goes as a try,
  since only that shows what joins the heap's end; if it was no use, the
  score is in again in the same view, and the next try comes after a minute,
  then 2, 4 and 8. The module comes back once 96 KB stay free besides it
  again, at the earliest 10 seconds after a player saw it go, 20, 40 and 80
  the next times: it does not come and go.
  The cartridge is read once a frame (the module, its file's list, a display's
  pictures).
- The module and the displays' data lie at the end of the heap (n64_main.c
  n64_heap_end_take, libdragon's sbrk_top), under the game's stack or
  z-buffer, and all of it goes back at once. In a free piece of the heap,
  taken in the middle of a game, they would leave two; what is loaded around
  them stays after them, and a model that needs one piece could then find
  none. Where the room above malloc's top chunk is too small, the chunk's
  whole pages go back to it first; if it is still too small there is no
  display. What is left of the room joins the chunk (whole pages), and so does
  what is given back: malloc extends the chunk by a request's whole size,
  whatever it holds, so the two apart are two pieces. Nothing of theirs is
  recorded: a recorded block would be malloc's, in the middle of the heap.
  The game's display is only closed once they are gone, for its blocks at the
  heap's end go back in their order.
- The rifle's rounds are its first function value times 60, the compass
  the fourth in eighths of a turn, both rounded, as Halo's numeric shaders
  do.
- Where the weapon is drawn moved with a vehicle (n64_vehicle_smooth.c: a
  passenger's own, another rider's) its details are moved as far.
- A digit is 10 pixels high in one view of 240 lines and 5 to 6 with two
  to four views. A filtered one less than about 8 pixels high, or as
  narrow (one view of 320 or 256 pixels in WIDESCREEN), cannot be read
  while the weapon moves (of 140 digits in 14 poses 7 to 69 were read
  wrong by a program, most of them an 8 as a 9 or a 6 as a 5), so digits
  drawn for that size are set on whole pixels (none wrong).
  They stand upright; while the weapon's animation turns it (a reload, a
  melee attack, a grenade, a change of weapon) the filtered ones lie on
  it. By the animation's state, not an angle: they cannot flicker.
- Which of them: by the room in the glass, height and width, with the
  weapon at rest (WIDESCREEN draws it a quarter narrower, a field of view
  or a coarser 3D resolution smaller). Two 4x6 digits need 9 pixels, two
  3x5 ones 7; under about 5 the filtered ones lie on the weapon again.
- A tile of the RDP shows only the first 256 rows of its texture (T's low 8
  bits), though 4 KB hold 512 of 16 I4 texels: the large digits' sheet (344
  rows) needs a second tile. A test checks that every picture is in one.
- What the displays cost is the program's time, not pixels: each is one
  upload, one mode and few vertices. The corners go to the view by one
  matrix a node, a fan sends each corner once, digits on whole pixels are
  texture rectangles, and the sniper's layers of one combiner are drawn
  together.
- Halo adds a display's light to the glass, and the flare's to the picture. The
  RDP's blender wraps past white, so the colours are blended by their own
  strength.
- The glass under the rifle's display is lit by itself in Halo. Its
  texture is stretched and tinted by the texels it uses with that light
  (models.py lit_grey): the tint of the whole bitmap left it grey. The
  six PC maps' files hold an empty map of that light: there it is as much
  as the glass has on average in Halo's own maps.

## Level lighting from the lightmap (October 2026)

- The level's vertex colours were the materials' lighting summaries (ambient
  + two distant lights, clamped), which blew the centre out to white. They
  are now Halo's lightmap: each lightmap vertex (8 bytes after the 32-byte
  rendered vertices: a compressed normal, then u and v over 32767) samples
  its page of the BSP's lightmap bitmap (r5g6b5), averaging the texels
  within a texel and a half and skipping the fill (pure yellow and pure
  red) that pads the pages.
- Texture x light is doubled only as far as Halo doubles it. There that is the
  shader's detail maps' work ("double/biased multiply" about their grey), and a
  wall without one shows texture x light. The converter doubled all of them, so
  such walls were twice too bright: Wizard's level 1.87 times Halo's mean
  brightness, now 1.34. `level.py` DETAIL_LIGHT has each map's share: the whole
  step on 16 maps, half on the three where players would be hard to see before the
  darker walls. It changes the vertices' colours and what a texture is multiplied
  by before its palette is made: no byte more, and as many batches. (Chill Out's
  whole level alone has other triangles: the cut at its mist's height joins
  neighbours by their light, level_mist.py Cut. So its sight table is made after
  this.) The mist in Chill Out's light looks as before. The campaign's and Custom
  Edition's maps keep the doubling.
- Two more parts of Halo's light are on the vertices (`level_light.py`, a switch
  each), as the Xbox's renderer has them (rasterizer_xbox_environment.c and its
  shaders). DIRECTION: a lightmap's vertex has the vector of its light, and what is
  lit from the side is darker than its lightmap: Blood Gulch by about a sixth.
  REFLECTION: a shader's cube map, its mean over the
  ways to see the surface, for the N64 draws one texture a surface: Damnation's
  and Chill Out's violet. It does not move with the view as Halo's does, so the
  bright sheet on Blood Gulch's bases is not there. With both the walls are .90 to
  1.04 times as bright as Halo's on the 16 maps of the whole step (v0.8.0: 1.09 to
  1.95; computed from the map's own data for 48 views from the starts).
- Triangles are split where the lightmap changes across them (an edge over
  2 texels whose middle differs from its ends by more than 0.06, up to 3
  times; decisions shared per edge so no crack opens): Wizard goes from
  2,972 to 5,090 triangles. N64_LIGHTMAP_SPLIT_DEPTH=0 turns it off.
- The teleporters' portals are a scenery model (teleporter_shield) with a
  transparent shader whose first map is a white energy mask: a glow whose
  map is grey takes the shader's emitted light colour, solid (green).
- Halo's sheet for them is 0.91 x 1.2 units. On Sidewinder, Gephyrophobia and
  Carousel the frame's opening is smaller, and the sheet's edges stand in the
  stone (on Sidewinder the top edge even comes out of the lintel, in Halo too).
  From some way off the depth's steps let them through as green lines. The
  converter cuts the sheet 0.03 inside the stone, by the map's own collision
  (tools/n64/teleporter_fields.py); the texture stays where it was. The other
  maps' sheets, and the fields that are part of a level, fit their frames.
- A field, or a receiver's cone, is drawn without the fog's blend while all of
  it is nearer than the fog begins (before_fog): the fog adds nothing there, but
  with it the RDP takes two cycles a pixel, not one. It can cover the whole
  view just there.
- Debugging: "debug_spin=x y z [yaw]" stands the first view there, turning
  or facing yaw degrees. Without objects Wizard's centre draws at ~30 fps:
  the objects (first-person models included) are the larger cost.

## Ground mist (December 2026)

- Halo's second fog is a plane with mist under it (the structure's fog
  planes). What lies under it takes the mist's colour by depth under the
  plane and by distance. The N64 draws no second fog;
  tools/n64/level_mist.py puts two maps' mist into the level file.
- Chill Out (`MAPS`, lay): the lower floor has a material of its own
  (MATERIAL_MISTY | MATERIAL_SLIDE, record_mist_floor): one pass of two cycles
  over the same pixels, Halo's texture x light, then toward the mist's colour
  by a second texture, the mist's share. Most of that floor is seen from
  further than the mist's distance, 2 units, and from there on Halo's share
  depends on the place alone. Halo's is even and stands still; drawn so it
  looked like paint. So the share is a soft pattern that drifts and that moves
  with the eye, as a layer over the floor does. Its place goes by the eye and
  the game's tick alone (slide_mist): it stands still in a pause. Near the eye
  the share is even (MIST_NEAR); the pattern begins by the RDP's level of
  detail, at 1.1 to 1.6 units, because this floor's coordinates are twice
  finer than its texels (FINER; else at 1.6 to 2.2). The floor and
  the walls' feet take no distance fog. That begins at 27.5 units with one
  view, 22.5 with two and 16 with three or four; the longest line of sight to
  that floor is about 18.5.
- What stands in that mist (cut): a wall is cut at the mist's top, and the part
  under it has a misty copy of its material, whose vertices' alpha is what is
  left of the wall: the distance's fog blend, in the mist's colour
  (set_mist_fog). The level file of 3-4 player games has the floor alone; a
  slope has the mist in its vertices' light there (bake).
  A corner within one step of the file (1/64) of the mist's top is on it, for
  each triangle that has it, and a cut's point goes by the corners' places in
  the file: so neighbours keep the edge that they share (side_of). Else the
  background shows through between them, a pale line on a ramp.
- What moves in that mist (draw_mist_feet, MIST_ON_FEET): in games of one and
  two players the feet and shins of a body take its colour, half of it at the
  sole and none at the knee, about as in Halo. The first-person weapon takes
  none, and neither does a body in camouflage or one that Screen Cheat hides:
  the mist would show the place. In an online game no body takes it: they come
  over the network, not marked as bipeds (n64_object.biped). A body's own
  triangles are drawn a second time over themselves, in the mist's colour. The
  same corners under the same matrices give the same depth. A depth step nearer
  (more near the eye, where the z-buffer is coarser) they pass over what they
  have drawn, but not over a floor, wall or ramp before them. (The decal test
  lets more through: a line of the floor before a sole that is a little in it.)
  At the first body in the mist mist_feet_record takes these triangles out of
  the loaded model, 86 of them (43 a leg), into 2 KB and three recorded blocks
  (about 2 KB more), once a level and only in such a mist. Each corner's alpha
  is the mist at its height in a body at rest (the model's pose at rest is in
  its tag), so no corner is worked out in a frame; a foot that is lifted makes
  its whole leg's share smaller.
- All of it is left out of the Custom Edition's and the campaign's programs
  (LEVEL_MISTS): none of their maps has such a mist.
- Gephyrophobia (`PITS`, pit): the level ends a little under the plane; the
  353 triangles wholly below that height are left out. A room of 88 takes
  their place: walls from the level's colour into the mist's, a floor where
  the mist is whole, a pier. Its material is the level's first, so
  draw_level draws it first, untextured, without depth, anti-aliasing and
  the distance's fog (record_material); its boxes in the file hold every eye,
  so it is drawn at any distance. For a sight table and the panels it covers
  nothing and is no ground (level.py is_mist).
- Not taken: Battle Creek's lies in low tunnels, where Halo shows the floor
  at the player's feet without it: in the light it was further from Halo's
  picture than none. Damnation's fills the bottom of a deep shaft, seen from
  few places.

## Sound (October 2026)

- Xbox ADPCM is IMA ADPCM in 36-byte blocks a channel: a 4-byte header
  (predictor, step index) that is not a sample, then 64 samples. ffmpeg's
  IMA WAV decoder (0x69) outputs the header as a 65th sample: decode it
  ourselves (tools/n64/sounds.py, table-driven).
- audioconv64's VADPCM is Huffman-packed by default; libdragon undoes that
  on the CPU and reads such files synchronously. With a few voices it was
  a quarter of the CPU in ares: `--wav-compress vadpcm,huffman=false`
  (12% bigger) streams plain frames by DMA for the RSP to decode.
- Map packs (n64_pack.h): a cartridge can hold more maps than its 64 MB, as
  files in the folder HALO64 of the flash cart's SD card, or first in the one
  that maps/pack.base names in its last line. tools/n64/map_pack.py takes
  the maps out of a finished file tree. Only the program map-packs
  (HALO_N64_MAP_PACKS) has the code for it. The menu lists a map without its
  pack and does not start it.
- A pack's key (map_pack.py pack_key) is a hash of its own files and of what
  its map takes from the cartridge; maps/pack.base has each map's. The packs
  that must be copied again after a change: the program, the menu's or the
  title's files: none. One map's level, textures or sounds that no other map
  uses: that map's. A texture, model or sound that maps share: those maps'.
  The effects' shared records, a converter's change that touches every map,
  or another set of maps (Halo PC's six added): all.
- libdragon's dfs_init keeps a lookup table of every file in RAM (16 bytes
  each: 40 KB for the PC cartridge's 2,480 files); n64_romfs.c searches it
  on the cartridge instead. A thousand sound files more would still make
  each search longer, so they are one bank file read at offsets (libdragon's `wav64_loadfd` takes an open file at its position;
  declared in wav64_internal.h only).
- The asset loader unpacks a map's image from reads of 128 bytes, each a DMA
  that it waited for (15,000 for Infinity). n64_romfs.c reads the maps' files
  ahead, 1 KB at a time in two blocks: Infinity's image in 1.73 s instead of
  2.06 to 2.25 in the emulator (ares), for 2 KB of heap while the file is
  open.
- A stereo wav64 takes two mixer channels (the music: 0 and 1).
- Opening a wav64 reads its header and tables from the cartridge and makes
  its decoder's state. The files of the last sounds stay open (n64_sound.c,
  `KEPT_COUNT`, fewer where little heap is free), and a voice reads its first
  samples when the mixer is fed, not in the tick that starts it.
- `mixer_ch_alloc` plans a voice: a free one, else the lowest priority,
  quietest, oldest; `mixer_ch_play` resets the priority, so set it after.
- Halo's code that reads sound definitions directly: the announcer's queue
  and unit speech (longest permutation length: patched to ask
  n64_sound_definition_length), predicted resources (off on the N64).
- The Covenant's dialogue tags are 4 KB each (209 vocalization
  references); their animation graphs reference dialogue too (sleeping,
  retreating), which merge.py follows.

## Sight tables (December 2026)

Halo's own visible clusters leave much of an open level in view: its BSP
has few clusters outdoors, and a hill hides nothing. A sight table
(`rom:/levels/<map>.vis`) has a bit a batch for each cell of 8 x 8 x 2 units
(4 x 4 x 2 on small levels): 0 where the level itself stands before the whole
batch from every place in the cell. `tools/n64/level_sight.py` makes it, the
renderer tests the bit before a batch's box (`in_sight`, n64_render.c), and
frustum, far limit and clusters work as before.

- A bit is 0 only by proof (`level_sight/sight_table.c`), never by samples:
  what neither a ray sees nor the proof hides is drawn.
- That proof is of the level's faces, not of the picture's pixels. Where two
  batches meet, the N64 can leave single pixels that neither draws, and what lies
  behind them shows there. With a table a few of these pixels get the sky's
  colour, and others lose something hidden that shone through a closed wall.
- A converted level has triangles without area, or no wider than the corners'
  rounding, 1/64 unit: thin ones of the map, above all where a long edge meets
  several short ones. The side that these face is chance, so they have no back
  (`has_back`), and only what stands before them hides them.
- A table fits one conversion of one level: it has a check of what the level's
  file has of the proof (`level_check`): the batches, the materials' flags,
  where the vertices are and the strips. (The solid is the map's own.) The game
  and `convert.py` leave out a table with another check, and the game one that is
  not whole. So a shader that becomes a cut-out needs a new table; new light or
  another texture does not.
- A level without a table, a cell that people do not get to, and an eye within
  0.11 unit of the level's solid (`eye_open`, n64_render_game.c: the near
  plane may cut through the wall there) draw everything.
  The tool leaves those eyes out too (`NEAR_SOLID` in sight_table.c, a little
  less for the rounding): what is seen from there alone is hidden.
- Objects (`object_hidden`), in a table with the second part that
  `level_sight.py objects` adds (`struct sight_objects`): a bit for the box
  about each piece of the map's scenery, each of its lamps and each place where
  a weapon or other item lies; one for each 12 x 12 units of ground with the 1.4
  units of air over it, for what moves (none with `--still`); one for each cell of
  the level's far hills, where the file tree has them; a row for each cell. An
  object is left out when the true box about its model, with its pose
  and what it holds, lies wholly in places proven hidden. The box of a piece
  hides only scenery, devices, and weapons, equipment and garbage that nobody
  holds (`still`, `struct n64_object`: n64_render_game.c sets it; the objects of
  an online game and the menu's have it 0). A body, a vehicle and a projectile
  are left out only over the ground's squares: with `--still`, never. From a
  cell that a box lies in or touches it counts as seen (`boxes_about`): the
  proof is of its faces, not of what is in it. In the air above, across a square
  without ground, seen from a cell without a row: it is drawn. The game does not
  know of it: only the drawing is left out.
- Levels streamed from the cartridge have none.
- Cells that see alike share a row; joining more of them saves bytes and only
  adds batches (`--rows`).
- `make --fine` has cells of 2 x 2 x 2 units and proves with solids of half the
  size, for a level of small rooms with doorways. On Chill Out a cell hides 38 %
  of the level's batches on average, with the cells of 4 x 4 x 2 units 25 %. It
  holds for both of a map's levels, the lighter one of 3 and 4 players too;
  `--rows 0` or `--low-rows 0` leaves one of the two out.
- `convert.py` packs a table with the second part: the rows (`packed`), each as
  what differs from a row before it, half the bytes in memory; and no edges of
  the grid where no cell has a row (`cropped`): people get to a small part of
  some levels' box, and an eye out of the grid has no row either. The game makes
  a view's own again when its eye enters another cell (`sight_unpack`). A table
  without that part goes in as it is.
- To make them: build once, then `python -m tools.n64.level_sight make <map
  file> build/n64/filesystem sight_tables`, then `objects --still` with the same
  three (and once more with `--low`), then write the build's rules and build
  again. Where only a level's far hills changed, `objects` alone is enough. `convert.py` takes what fits the level from the repository's
  `sight_tables` (not in git: they are made from the game's maps), in the build
  and when the ROM Builder runs from the repository. The ROM Builder's package
  carries tables only with `package_rombuilder.py --sight-tables <folder>`; the
  builder takes them from it on Windows, macOS and Linux. On one core a small
  map takes about 5 minutes, Damnation's full level 35, and all 13 maps several
  hours.
- Not every map gains. A table's own work was about 0.24 ms a frame with four
  views in release 0.9.0 (whether each eye stands free, its cell and its row), in
  ares, and a level whose clusters do well already gave back no more than that. So
  Wizard, Battle Creek, Prisoner, Derelict, Longest, Chiron TL-34 and Chill Out
  have no table in release 0.9.0 (measured with 1, 2 and 4 views through the eyes
  of bots, the table on for two seconds and off for two, in one game). A map
  without a table is no error.
- That work is about 0.1 ms since the answers are kept. Nearly all of it was
  waiting for memory: code and data that each view touches once. `eye_places`
  (n64_render_game.c) keeps the eye's cluster as long as the eye has gone less
  than its last walk down the BSP came near to a plane, and `eye_open` as long as
  it has gone less than that walk came near to 0.11 unit from one;
  `sight_places` (n64_render.c) keeps the row as long as the eye is in the cell.
- `refine <map file> build/n64/filesystem sight_tables <minutes>` makes a finished
  table hide more: what a cell draws though no ray sees it is tried again with
  parts of 1/8, 1/16 and 1/32 unit (`make` stops at 1/4), the cells first where
  that costs a player the most (triangles and 11 a batch, x the floor in the
  cell). What it leaves out is proven as `make`'s is, so the table is right
  whenever it stops: when the time is up, on Ctrl-C, or when the last 20 cells
  gained little (`--least`). A refined cell needs a row of its own: with more than
  `--rows` (give the number that the table was made with) the most alike are
  joined again, and a cell where people's eyes hardly get can draw up to a fifth
  more than in the table that the run began with (`MORE`). It writes over its
  table: keep a copy of `make`'s one, and go on another time from that with the
  same `--keep <folder>`, because a run on a refined table can add a fifth to the
  fifth. The objects' part stays as it is.
- `carry <old file tree> build/n64/filesystem <old tables> sight_tables` takes
  tables over to the same levels cut into other batches, in seconds: the proof
  is of triangles, not of batches. A new batch is left out where each of its
  triangles was; the objects' part goes along as it is. It compares the corners'
  places, their order round and what the proof reads of a material's flags
  (`PROOF_FLAGS`). A triangle that the old level has not is drawn, with its
  batch, from everywhere. A triangle that stands in several old batches counts
  as seen where one of these is; only a batch that is unchanged as a whole keeps
  its own bits, so the same level gets the same table. A cover that moved or is
  gone, or a material of another kind, refuses. The old levels' files must be there still. So, when a
  converter changed: light, a texture or its place on the ground (without other
  batches), or the horizon alone: nothing to do; other batches: `carry`; places
  or materials' kinds: `make`.
- Pictures of the running game with and without a table are the last check. Let
  the player stand still (the `autotest` player shoots on a real-time clock, so
  its marks land elsewhere in each run) and wait some 20 pictures at each eye
  (the terrain's big tiles are read two a picture). What the table hides asks
  for no big tile, so where more are near than there is room for (`TILE_SLOTS`)
  the two pictures can keep different ones: compare without big tiles there.
  Then look at each pixel that still differs: name the batch that is left out,
  and see whether it has pixels in the place. Two kinds are no fault of the
  table, some 20 pixels in 1,300
  pictures: a hidden triangle seen edge-on, that the RDP draws through the wall
  in front (at a partly covered pixel its depth test allows the triangle's own
  step), and a crack between two drawn walls, that shows what lies behind.
- Options that paid (December 2026): Damnation `make --fine --low-rows 0`, and
  its lighter level `make --rows 0`, without `--fine`; both levels of Hang 'Em
  High and Rat Race, `--rows 128 --low-rows 128`; the others `make` as it is.
  `objects` without `--still` on Ice Fields and Danger Canyon, where bodies and
  vehicles behind hills cost 2 ms a frame and more.

## Performance (October 2026, the deep round)

- Measure first: `devtools/bench-set.sh <label> [seconds] [scenes]`;
  `profile` (+`profile_zone` with `profile_tick`/`profile_sound`, or the
  HUD alone) and `tools/n64_profile.py`; `profile_stack` adds rough call
  chains (MIPS stack scanning misses many frames); `debug_stage_type=<n>`
  splits an object type's update by stage and part; `debug_ray_callers`
  counts collision_test_vector by caller; `debug_gpu_time` waits for the
  RSP/RDP after each phase.
- rspq_next_buffer near the top of a profile means the CPU is waiting for
  the RSP: the low-priority queue's buffers were 512 words; at 2048 the CPU
  queues a whole frame and goes on to the ticks.
- `n64_debug_flag` must be cheap: it is called per object, per ray, per
  sound. Its cache (64 names, a pointer slot in front) once held 16 and
  every other flag opened a file each call.
- libdragon's `sys_get_heap_stats` walks every block of the heap, some
  0.4 ms in a match. `n64_heap_free` has the same number without a walk: the
  linker's wraps of `_malloc_r`, `_free_r` and `_realloc_r` (port.json) count
  the used bytes, and only where the heap grew past a piece that somebody
  else took with `sbrk` is it walked once.
- The decompiled code's square_root/sine/cosine were double precision
  (cvt + sqrt.d), its fmod(x, 1) a double library call; on the N64 they are
  float (no lockstep netplay to keep bit-identical).
- Halo updates and poses every object every tick: parked vehicles, plants
  and far AI bipeds now skip what cannot have changed or is not seen.
  Behind the carnage report, which shows no world, no object is updated
  (`n64_game_report_stands`). Halo kills every player as it begins, but who
  had not died in the match is born again at once, and bots play on there: 10
  of 16 took some 28 ms a tick. They rest from its second tick on:
  `unit_kill` only marks a unit, its update kills it.
- Nothing draws particles, contrails or widgets on the N64: their
  creators return NONE (Halo's callers already handle a full pool).
- What is left at four players is the game itself: bipeds (~3 ms each a
  tick, a third of it biped_update_physics), projectiles (~0.4 ms each:
  a ray and a map reconnect a tick), Halo's HUD code (~5 ms a recording).
