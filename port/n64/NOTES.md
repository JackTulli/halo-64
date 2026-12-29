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
  1.09, its structures .01 and .70.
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
  two views); scenery and items from 5. A body there is never drawn narrower than
  a pixel: half a pixel wide it came and went as it moved.
- Three and four players get the hills only on a machine that draws faster than
  the N64 (`n64_render_slow`), four not at 640 pixels across.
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
- The models come before them too. A body past the old range loads its model into
  spare heap only (`FAR_MODEL_MARGIN`), pushes nothing out, and what it loaded does
  not count in the models' byte budget for anything nearer (`models.far_bytes`): a
  grenade had found the budget full of vehicles far away. Where something nearer
  finds no heap all the same, the hills give theirs back at the next frame's start.
- An object past the old range has its node matrices in a room of the hills' own
  (`HORIZON_MATRICES`, in their block), not in the frame's 640. Those are for all
  views and are given in the order of drawing: with the far objects among them they
  could run out, and an object that finds none is left out whole, a player beside
  the eye or the gun in the hand of the second view. When the hills' room is full
  the far object is left out. In the other tables of a frame, too, nothing far
  keeps a place from anything near: `converted`, `long_objects`,
  `standin_pending`.
- Marks (bullet holes, scorch, blood) fade out where a view without hills ends:
  past it each is a pixel or two, and a fight leaves dozens.
- "debug_no_horizon": the level without its hills.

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
  drew as white noise) and numeric displays are left out; the rest are
  cut-out RGBA16 glows, unlit.
- Models and their textures are read from the cartridge when first drawn
  (the models file keeps per-model data after its tables) and dropped
  least recently drawn first past 256 KB / 192 KB: the heap went from
  145 KB free to ~770 KB.
- Debugging: port.json flag "debug_weapon=<weapon tag>" makes it the
  spawn weapon (n64_files.c n64_debug_text reads name=value settings).

## Level lighting from the lightmap (October 2026)

- The level's vertex colours were the materials' lighting summaries (ambient
  + two distant lights, clamped), which blew the centre out to white. They
  are now Halo's lightmap: each lightmap vertex (8 bytes after the 32-byte
  rendered vertices: a compressed normal, then u and v over 32767) samples
  its page of the BSP's lightmap bitmap (r5g6b5), averaging the texels
  within a texel and a half and skipping the fill (pure yellow and pure
  red) that pads the pages. The level textures stay doubled (Halo's
  lightmaps are half intensity).
- Triangles are split where the lightmap changes across them (an edge over
  2 texels whose middle differs from its ends by more than 0.06, up to 3
  times; decisions shared per edge so no crack opens): Wizard goes from
  2,972 to 5,090 triangles. N64_LIGHTMAP_SPLIT_DEPTH=0 turns it off.
- The teleporters' portals are a scenery model (teleporter_shield) with a
  transparent shader whose first map is a white energy mask: a glow whose
  map is grey takes the shader's emitted light colour, solid (green).
- Debugging: "debug_spin=x y z [yaw]" stands the first view there, turning
  or facing yaw degrees. Without objects Wizard's centre draws at ~30 fps:
  the objects (first-person models included) are the larger cost.

## Sound (October 2026)

- Xbox ADPCM is IMA ADPCM in 36-byte blocks a channel: a 4-byte header
  (predictor, step index) that is not a sample, then 64 samples. ffmpeg's
  IMA WAV decoder (0x69) outputs the header as a 65th sample: decode it
  ourselves (tools/n64/sounds.py, table-driven).
- audioconv64's VADPCM is Huffman-packed by default; libdragon undoes that
  on the CPU and reads such files synchronously. With a few voices it was
  a quarter of the CPU in ares: `--wav-compress vadpcm,huffman=false`
  (12% bigger) streams plain frames by DMA for the RSP to decode.
- DragonFS keeps a lookup table of every file in RAM (16 bytes each): a
  thousand sound files would cost 16 KB, so they are one bank file read at
  offsets (libdragon's `wav64_loadfd` takes an open file at its position;
  declared in wav64_internal.h only).
- A stereo wav64 takes two mixer channels (the music: 0 and 1).
- `mixer_ch_alloc` plans a voice: a free one, else the lowest priority,
  quietest, oldest; `mixer_ch_play` resets the priority, so set it after.
- Halo's code that reads sound definitions directly: the announcer's queue
  and unit speech (longest permutation length: patched to ask
  n64_sound_definition_length), predicted resources (off on the N64).
- The Covenant's dialogue tags are 4 KB each (209 vocalization
  references); their animation graphs reference dialogue too (sleeping,
  retreating), which merge.py follows.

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
- The decompiled code's square_root/sine/cosine were double precision
  (cvt + sqrt.d), its fmod(x, 1) a double library call; on the N64 they are
  float (no lockstep netplay to keep bit-identical).
- Halo updates and poses every object every tick: parked vehicles, plants
  and far AI bipeds now skip what cannot have changed or is not seen.
- Nothing draws particles, contrails or widgets on the N64: their
  creators return NONE (Halo's callers already handle a full pool).
- What is left at four players is the game itself: bipeds (~3 ms each a
  tick, a third of it biped_update_physics), projectiles (~0.4 ms each:
  a ray and a map reconnect a tick), Halo's HUD code (~5 ms a recording).
