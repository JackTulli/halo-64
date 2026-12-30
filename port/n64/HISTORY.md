# Halo 64: development history

The running log of the N64 port's state, newest first, as it was kept in
`README.md` while the port was being written (the README now covers
building and playing). Each entry says what changed and why; the
technical detail (functions, files, measurements) is here.

30 December: version 0.9.0, one hundred and four pull requests by jz-k,
#93 to #197 (details, tests and measurements in each pull request's
description).

- The maps' look: Blood Gulch's far hills, the whole valley in view with one
  or two players (#189); the skies of Boarding Action, Derelict, Wizard, Hang
  'Em High and Battle Creek (#96, #105); walls and floors as bright as Halo's
  (#177), Battle Creek's bases in their own light colour (#140); the ground
  mist of Chill Out (#163) and Gephyrophobia (#175); the right team symbols
  (#142); sliding textures for teleporters, shields and falls (#97), animated
  lights and Infinity's beams (#132, #135); the Covenant shields' colours and
  their return after 7 seconds (#139), and at a distance (#94).
- Weapons and vehicles: first-person models with fewer holes (#128), steady
  while the view turns slowly (#125), magazines whole in the reload (#181);
  the Xbox maps' flamethrower hurts (#180), has its HUD (#182) and its bearer
  walks (#193); the PC maps' flame ends as its tag says (#195); vehicles and
  bodies drawn between their steps (#98, #166); finer depth in a scope (#183).
- Menus and HUD: names on the game setup page (#114), Halo's loading screen
  (#119), the pause menus (#107, #117), one word set, named groups and MOTION
  TRACKER (#116), the N64 controller's buttons in their colours (#109, #110);
  the title's sky, ring, camera and music (#103, #104, #111, #112, #115); the
  PC and Custom Edition HUDs' meters whole (#144).
- Input and bots: a press between two frames counts (#179), a short press of
  the action button stays short in a slow game (#123); bots that stand still
  far less (#129) and jump again (#122).
- Memory: equal tables stored once (#159), smaller collision data (#133), a
  smaller stack and program (#100, #101, #102, #147, #148), object memory by
  the match (#187).
- Speed: the sight tables, what the level itself hides is not drawn (#173,
  their tables #194, the package #190); a fixed order of the functions a frame
  runs (#136, `port/n64/order/`); z-buffer and picture in separate banks
  (#145); collision, physics, object searches, poses and drawing with the same
  results for less work (#124, #130, #150, #151, #152, #155, #158, #162, #168
  to #172, #174, #176, #178). Full games on six maps with one player and five
  bots, on an N64-compatible machine at the N64's clock speed: a frame's mean
  74.8 ms with 0.8.0, 57.3 with 0.9.0; the 99th percentile 145.5 and 113.6.
- Custom Edition: start places (#153), maps without objectives (#156, #157),
  object memory (#154), the converter's own memory (#191).
- Releases: nightly builds and draft releases made by GitHub (#186), as
  `port/n64/docs/RELEASING.md` describes; the ROM Builder stops when a full
  disk cuts a ROM short (#197).

7 December: version 0.8.0, forty pull requests by jz-k, #53 to #92
(details, tests and measurements in each pull request's description).

- Settings and options: the GAMECUBE control style, a GameCube controller's
  two sticks (#53); HUD STYLE 64's own reticles and its ZOOM SHADE row
  (#55); ARMS, the first-person arms AUTO, ON or OFF (#58); SOUND QUALITY,
  the mixing rate AUTO, CLEAN or CRUNCHY (#62); TEAMMATE MARKERS in team
  games (#85, with the objectives' nav points of #78); HIGH DETAIL VIDEO,
  SAFE by default (#87, a temporary workaround); SHIELD FLARE, Halo's gold
  flare on a hit shield and its pop, OFF, SIMPLE or STANDARD (#90, merged
  with #91); each player's colour on the pause menu (#61); SHIELDS, a
  content option for every game type (#89).
- Game types: SCREEN CHEAT and TEAM SCREEN CHEAT, in which no player sees
  another (#88), a hidden player's shield flare shown alone (#91); BOT
  MATCH removed, SLAYER with bots plays the same game (#77). The bots' and
  SCREEN CHEAT's code are modules of their own, `bots.dso` and
  `screencheat.dso` (`tools/n64_build.py`, `tools/n64/rombuilder.py`
  MODULES), and SCREEN CHEAT's game type picture is
  `assets/gametype/screen-cheat.png` (the ROM Builder's payload carries it).
- Bots: they pick up and switch weapons, throw grenades, fire the plasma
  pistol at Halo's pace, see riders and respect active camouflage (#54);
  drive vehicles and ride with a teammate driver (#72); play the
  objectives of Capture the Flag, King of the Hill, Oddball and Race (#79).
- The HUD: the sniper rifle's angle ticks and range readouts where the Xbox
  has them with HUD STYLE ORIGINAL (#56); HUD STYLE 64's 3-4 player shield
  bar in WIDESCREEN (#68) and its score (#81); the scores' table at a game's
  end (#83); King of the Hill's hill band and the CTF flags' cloth (#80);
  the pickup prompt names the flamethrower and the energy sword (#67).
- Drawing: zoomed views keep the level in the RSP's fixed-point range
  (#64); a seated Spartan keeps its armour colour (#65) and the Warthog's
  driver no longer shakes (#66); the VI's resample filter alone with
  ANTI-ALIASING and DEDITHER off (#60); one full RDP sync a frame (#86);
  four-player depth resets as 1-cycle rectangles (#92, a temporary
  workaround for the Analogue 3D); the frame's matrix room checked after a
  flush and smaller on a short heap (#69); the animation cache in 1 KB
  chunks (#57); the path state's heap sized to the search (#75).
- Maps: Damnation's and Timberland's waterfalls as water (#82); Death
  Island's shore waves and Gephyrophobia's light strips unlit, not dark
  (#84); Custom Edition: room for a player's respawn (#63), a model's
  identical geometries stored once (#59), no black squares round additive
  reticles (#70), the campaign maps given to the conversion (#71), flat
  base maps drawn with their detail maps (#73), shared textures from the
  Halo PC data (#74). The README's debug_game_type (#76).
- Merged in one go in the order the descriptions give (#54, #72, #69, #79,
  #77, #88; #55 before #56, #58 and #62; #78 before #85; #91 bringing #90).
  The conflicts were resolved as the descriptions say: every new Settings
  row kept; the settings record's byte 14 holds TERRAIN DETAIL in bits 0-5,
  HIGH DETAIL VIDEO in bit 6 and TEAMMATE MARKERS in bit 7, byte 8 VIEW
  MODEL and SHIELD FLARE in bits 6-7, byte 13 the Rumble Paks and SOUND
  QUALITY; `n64_menu_game_bots` gone with BOT MATCH; HUD STYLE 64's
  generated header and context files made again by
  `tools/n64/hud64/hud64_gen.py` on the merged sources (it reproduces both
  sides' files exactly); `MATRICES_FIT` reads `renderer.matrix_room` (#69's
  smaller room on a short heap); `clear_depth(int narrow)` with #86's
  comment and #92's.

18 November: version 0.7.0: the two-controller schemes below, the ROM
Builder on macOS and Linux (pull request 52 by jz-k:
`tools/n64/rombuilder_unix.py` takes the release's programs from its
`Halo64RomBuilder.zip` -- whose payload now carries `version.txt` -- and
builds libdragon's tools and invader-lite from their sources without fused
multiply-add, so that arm64 and x86-64 make the same ROMs) and an ares
installer script for Snap (`ares_snap.sh`, pull request 51 by grimfervor).

18 November: two-controller (dual analogue) schemes, as GoldenEye's and
Perfect Dark's 2.x styles.

- Four schemes after D-PAD MOVE (`N64_SCHEME_DUAL_*`, n64.h): DUAL MODERN
  (left stick walks and strafes, right stick looks), DUAL CLASSIC (left
  walks and turns, right strafes and looks up and down) and their LEFT
  versions with the hands swapped. A saved record from an earlier version
  has none of them (its schemes read as before); an earlier version reads
  these as STANDARD.
- The second controller (`n64_input_pairs`, n64_input.c): the player's
  choice (`n64_controls.partner`, EEPROM byte 42, two bits a controller as
  the other port xor the own, 0 automatic), else Perfect Dark's pairs
  (sockets 1 and 3, 2 and 4: its manual's own words for its two-controller
  styles), else the first other free controller; a controller is taken
  once, by the lowest port first, never a player's own. In a game
  (xdk_input.c) the pairs are found again at each poll with the game's
  players (`n64_gamepad_players`, set by n64_game.c); on the setup page
  with the joined players; on CONTROLS every connected controller is a
  player's but those an earlier port took.
- The two pads as one gamepad (`dual_pads`, xdk_input.c): the lower port is
  the left hand; the sticks as the style has them; the buttons as the
  standard scheme's on either controller but the triggers (the aiming
  hand's Z fires, the other's throws a grenade, swapped by FIRE BUTTON) and
  the C buttons (C up = D-pad up, C down = D-pad down, C left = L, C right =
  D-pad left). A second controller's own gamepad reads as untouched; both
  Rumble Paks get the player's rumble; its START pauses. Without a second
  controller the scheme plays as STANDARD. Look speed: the stick's for
  both sticks; the C BUTTON SPEED row becomes SECOND PAD.
- Menus: the CONTROLS page names a second controller's panel by its
  player and hand; Z opens CONTROL STYLE, a new page that draws the N64
  controller (two for a two-controller scheme, with each hand's port or
  where to plug it in) in filled triangles and lists what every button
  does, left and right stepping the scheme; the setup page's cards show a
  two-controller player's other port (or that it is missing) and the
  second controller's card, whose A no longer joins. The pause menu's
  panels show both ports and the SECOND PAD row. The scheme names and the
  fire and grenade buttons' names are shared (`n64_scheme_name`,
  `n64_fire_button_name`, `n64_grenade_button_name`).
- HUD STYLE 64's grenade letter now reads the local player's own port's
  controls (it read the controls of the port numbered as the local player).

17 November: version 0.6.9, five pull requests by jz-k (details and
measurements in each pull request's description) and one by grimfervor.

- The level's geometry stream (pull request 42): its cache waits for the
  RSP per region, not for the whole queue, and empties a quarter of itself
  at a time; a higher frame rate where a level is streamed (the PC maps
  Death Island and Infinity, the Custom Edition maps Yoyorast Island, H2
  Coagulation and Mystic), most in split screen, with the same pictures.
- Release programs (pull request 43): `tools/n64_build.py --release`
  defines `N64_STRIP_TEST_FLAGS` for every unit, so each test flag read
  (`n64_debug_flag`, `n64_debug_text`, `port/n64/include/n64_debug_flags.h`)
  folds to its value with no flag file and the code only a set flag
  reaches is left out: 62 to 80 KB more heap on every cartridge. Its ROMs
  carry no port.json flag files. The ROM Builder's package takes only such
  programs (it checks the build folder's halo.elf for `n64_debug_flag`;
  `--allow-test-flags` for a test package).
- Projectiles (pull request 44): a Settings row, PROJECTILES, OFF, LIGHT
  (the default), HEAVY or FULL: bullets' tracers, the glows of plasma
  bolts, needles and rockets as Halo's light volumes, the sniper rifle's
  trail as Halo's contrail, HEAVY's short trails and FULL's long contrails,
  and a dot for a projectile whose model has no room. The drawing is a
  second module, `rom:/projectiles.dso` (FULL's contrails a third,
  `projectiles_full.dso`), loaded only while wanted and where the heap has
  room; the build, the ROM Builder and its package carry any number of
  modules (`check_module_files`).
- Custom Edition surfaces (pull request 45): alpha-tested environment
  shaders without a bump map drawn whole (Hyrule Field's ground),
  transparent level shaders in their colours, Rainbow Road against black.
  Only the Custom Edition cartridge's conversion changes.
- Split-screen crosshairs (pull request 46): `hud_calculate_point` puts
  centre-anchored HUD items at the middle of the view's viewport, where
  the 3D's projection and the shots' aim are, not the middle of its
  title-safe window (up to 3 pixels off at 320 across).
- `ares_installer.sh` (pull request 48, grimfervor): installs Flatpak and
  ares from Flathub on Debian or Ubuntu.

11 November: version 0.6.8, nine pull requests by jz-k (details and
measurements in each pull request's description).

- Closing a display (pull request 32): `game_display_close` runs
  `display_close` with the CPU's interrupts off, so `vi_wait_vblank` makes
  the pending VI writes itself and its `cfg_pending == 0` assertion holds
  (a rare stop as the menu ended or a map's first frame made the display
  again).
- Display modes and the models' room (pull request 33): the HUD at 640,
  high and ultra detail and the full-width HUD images are taken only where
  the heap left after the display holds the map's models at its start, a
  margin and a headroom, decided on the heap's totals, so a map no longer
  chooses its HUD width by where a few small blocks lie.
- Models where memory is short (pull request 35): models are admitted by
  tier (the first-person weapon first, obstacles below items), a weapon
  switch shows the new gun at once, a texture that finds no room refuses
  its model, the map image leaves out data the game never reads, and an
  obstacle whose model has no room is drawn as a shape made from its
  collision (`levels/<map>.sti`, `tools/n64/standins.py`; Settings row
  OBSTACLE STAND-INS, on by default, EEPROM byte 15 bit 5 for off). A HUD
  image a recording leaves out is drawn live.
- Infinity's first-person textures (pull request 36): half-size in its
  lighter model sets (`SMALL_FIRST_PERSON_TEXTURE_MAPS`), so the gun loads
  again after a respawn there.
- Custom Edition repairs (pull request 37): `ce_prepare.py` repairs (with
  the new `tools/n64/tagfile.py` and `tests/test_n64_ce_repairs.py`) so that
  13 more of the most downloaded Custom Edition maps convert.
- HUD STYLE 64 (pull request 38): a Settings row, HUD STYLE, ORIGINAL by
  default (EEPROM byte 15 bit 4; older saves read as ORIGINAL) or 64:
  Halo's HUD readouts redrawn as N64 pixel art with larger numerals and
  text. The style is a module, `rom:/hud64.dso`, linked when it loads
  against the program's symbols (`halo.msym`, `port/n64/src/n64_module.c`)
  and in memory only while a map is played with 64; its textures are
  `assets/hud64/c*.bin`, made with `tools/n64/hud64/hud64_gen.py`. About
  200 KB of ROM and 5.8 KB of program on each cartridge. The ROM Builder
  carries each cartridge's module and symbols.
- A first-person seat (pull request 39): the Warthog's passenger seat and
  the Scorpion's rider seats no longer draw the player's own body and a
  second copy of the gun.
- Custom Edition HUD meters and Yoyorast Island's gun (pull request 40):
  the Custom Edition cartridge's HUD meter images are packed, and the
  custom cartridge's weapon margin comes after the HUD's critical images,
  so Yoyorast Island draws the rifle and the shield and health meters.
- The PC rocket Warthog's seat HUDs (pull request 41): `merge.py` keeps
  the unit HUD interfaces of the rocket Warthog copied into the Xbox maps.

5 November: version 0.6.7, six pull requests by jz-k (details and
measurements in each pull request's description), the ROM Builder's
window, and the online list's kinds.

- Models on a cut-up heap (pull request 26): `load_model` counted the heap
  as short only when the total free was less than the model needs, but a
  model's data is one `memalign` block; with the total there and no piece
  that large, the model was drawn as nothing frame after frame (the PC
  cartridge's rocket launcher, 38-43 KB). It now also needs
  `n64_heap_has(size + 40)` (the chunk `memalign(16, size)` takes) and
  drops models by age until it has it.
- High and ultra detail on a map without room (pull request 27): where no
  high mode fits, `try_high_detail` makes the 320x240 display again in
  two steps: first the same allocations as before, held and lent to
  libdragon (`game_room_trial`, `n64_display_lend_room`); where that fails,
  the room the closed display left (`game_room_take`: the heap's free
  chunks of a surface or more, the room above the heap's top, or the top
  chunk and that room as one block). A high mode without a z-buffer gives
  way to the next one down. The "NOT ENOUGH MEMORY" notice moves off the
  crosshair. Infinity (PC) and Yoyorast Island (Custom Edition) stopped
  at their first frame; they now play at 320x240.
- A projectile whose owner is gone (pull request 28):
  `get_player_index_from_object_or_parents` walks with
  `object_try_and_get` and stops at an index that is no longer an object
  (the N64's `object_get` read through NULL: a dead flamethrower user's
  flames).
- The PC maps' meters (pull request 29): their bitmaps keep the fill
  order in alpha and the shape in colour, the reverse of the Xbox maps';
  `tools/n64/hud.py` `meter_channels` swaps them for formats other than
  A8Y8/AY8/Y8. The Xbox maps' HUD files are unchanged.
- The PC maps' large HUD images (pull request 30, on 29): the converter
  packs the sprite rectangles of images over 256x256 into sprites of
  their own (`rom:/hud/<map>.subs`), and on those maps the HUD loads its
  critical sprites first (the meters, the motion sensor, the damage
  arrows, the counts, the held weapon's crosshairs and meters) with a
  reserve, a meter block arena and a swap for sprites no longer needed.
  Compiled only for the PC and Custom Edition cartridges
  (`HUD_PACKING`), and acting only on maps the converter packed.
- The maps' home (pull request 31): the RDP output's park block and the
  models' render modes (recorded again in their own blocks when
  ANTI-ALIASING changes) are made at the renderer's start, so that no
  block made in a game sits in the home's tail the menu gives back
  ("no memory to resize map arena" on the PC cartridge's bigger maps).
- The ROM Builder's window: with every cartridge and its inputs shown,
  the window was taller than many screens (1,134 pixels against an 864
  pixel screen here) and cut off the Build button and the progress bar.
  Sections 1-3 now scroll; the buttons, the progress bar and the status
  line stay under them, and the status line shows the share done and
  roughly the time left.
- The online list: the Link may send each game's kind after the list
  (`N64_LINK_GAMES`: LAN, ChupathingyCE, OpenCE, or either); the ONLINE
  screen shows it first in each row (LAN, CHUPA, OPENCE, CH-OCE, as
  halo-dos's list does), and an older Link's list shows as before.

29 October: version 0.6.6, four pull requests by jz-k (details and
measurements in each pull request's description).

- HUD state messages (pull request 20, issue 6's garbled "Press ... to
  enter" prompt): the text drawer honours `draw_string`'s first-line
  indent (`draw_string_initial_indent`), so a message laid out piece by
  piece continues where the last piece ended as drawn, and adds the view's
  corner to Halo's view-relative bounds (views 2-4 drew inside view 1 and
  were cut by their own scissor). A piece past the view's right edge
  wraps under the last one.
- HUD RESOLUTION (pull request 22): a Settings row after 3D RESOLUTION,
  HIGH DETAIL by default (byte 15 bit 3 set for STANDARD, so older records
  read as HIGH DETAIL). The display is 640x240 at 240p while the 3D stays
  320x240 in a surface of its own (`hud3d`, with `game_zbuf`); before each
  view's HUD the views drawn since are doubled across into the display
  (`hud_display_phase`, point sampled), and the HUD and text are drawn
  there. The display buffer is taken at the first HUD phase, not at the
  frame's start. `hud_detail_may_fit` checks the total memory before
  anything is closed; where the map leaves no room the normal display is
  kept (a debug line only). `tools/n64/hud.py` also makes each HUD sprite
  at full width and half height (`hud/<map>-wide.list`, first line
  `#<bytes>` for the room check, kept by `prune.py`); `n64_hud_set_wide`
  draws from that set when the HUD is 640 across and the heap less
  `ROOM_FOR_MODELS` holds all of it, which covers 3D HIGH DETAIL and ULTRA
  DETAIL at 640x480 too. Not on the Campaign cartridge (971 KB free at the
  check). About +5 KB of program, +80 KB of ROM.
- The Banshee (pull request 23): `update_alien_fighter_physics_new`'s
  steering torque is a one-tick correction toward the wanted spin, and
  `physics_update` gave it the step's two (or four) ticks of effect, so
  each step overshot by more than the error and the Banshee flipped about
  two seconds after its pilot got in. The torque is divided by
  `n64_vehicle_physics_step()`.
- Empty tag references (pull request 24): the PC expansion's rocket
  Warthog, copied onto the original maps, has seat HUD references whose
  tag (`unhi`) was left out, written with a NULL name; `tag_loaded`
  compared it in `_stricmp` when a player took the driver's seat. A NULL
  name now returns NONE.

27 October: an optimisation pass that changes nothing the game does or
draws -- every change gives the same numbers and the same pixels, checked
against the code it replaces (host tests of the rewritten arithmetic, about
590 million cases, no difference) -- and leaves 5.7 KB more of the heap
free. Not measured on hardware or in ares: the estimates are from
instruction counts and the October profiles.

- The models' matrices (4-player is limited by the RSP): each part of a
  model loaded its vertices between a matrix push and a pop, a matrix
  read back, multiplied and normalised on the RSP each, ~800 a frame for
  four first-person views. `flush_draws` now moves tiny3d's stack up once
  and each node is set there (`t3d_matrix_set(m, true)`, tiny3d's own
  pattern, the same microcode path), once per node change. The level's
  identity push and pop went (the camera times an identity is the camera
  in 16.16), the lights moved next to the viewport's other tiny3d
  settings, a batch's last strip carries the triangles' sync.
- Node matrices go to 16.16 in one step (`render_object`: the scales are
  powers of two, so folding 65536 into them changes no number), the first
  person's read straight from the animation graph through the remapping
  table (no 52-byte copy a node a frame).
- Object lookups: the object header array's element is 12 bytes, so a
  header is found by shifts, not `mult`; one unsigned compare stands for
  "not negative, below the count"; `object_get` and friends do the lookup
  in themselves (one leaf call); repeated lookups of the same object in a
  function share one; `datum_get` and the reference lists' walks take the
  same shorter tests. `objects_update` clears the "don't update" bit only
  where it is set (a store dirtied every header's cache line every tick).
- The generated stand-ins that return a number return 0 (53 of them had
  been merged into one body that called memset to clear a byte, from
  `game_in_editor` and the like, per object per tick).
- Collision: the BSP walks work out plane distances in place (two calls a
  node), a cluster portal and a pill's objects are tested first in place
  for the common miss before the full test is called.
- Animation and math: `quaternions_multiply` without its copies (memcpy
  calls at -Os), the animation stream cache's hit search without the LRU
  compare, a node's matrix made from its orientation and multiplied in one
  (`matrix4x3_multiply_orientation`), sine/cosine pairs reducing the angle
  once, the last two vectors' euler angles and the last four colour
  bounds' HSV kept (pure functions of their inputs).
- HUD, text and particles batch their render mode changes
  (`rdpq_mode_begin/end`: one recompute on the RSP); the HUD sets a quad's
  mode and filter together; meter texels equal to their neighbour reuse
  its colour; explosion puffs set ENV only when it changes.
- Decals: each vertex's plane distance once, no copies between the
  clipping planes, a mark wholly behind the eye left out before its
  clipping (exact: the depth pull scales a vertex by 0.5-1), the combiner
  and texture set again only when they change.
- Dead per-frame work: a vblank debug string formatted every frame into a
  full buffer and a 984-byte profile history copy, both read only by
  displays and dumps the N64 cannot turn on. The 5-second tick summary
  is logged only with `debug_stats` (it cost a few ms in the tick it fell
  in). `csmemset`/`csmemcpy` are the compiler's builtins (each was a call
  to a jump to libc's). Models, the level, its streamed chunks, its tiles
  and the decal bank are read without stdio's 1 KB buffer (one DMA a read
  instead of 1 KB pieces copied on).
- Tried and left out: the tiny vector helpers as GNU extern inlines
  (the -Os build stopped inlining them on 15 October): every call went,
  but the code grew 19.5 KB -- too much of the heap. `-mno-memcpy` (+8.6
  KB) likewise.

26 October: a FIELD OF VIEW setting, the menus redrawn, the level pictures
the size of their frames, and the sniper rifle's two white bars gone.

- FIELD OF VIEW (Settings, after 3D RESOLUTION): 60 to 110 degrees across
  a 4:3 view in steps of 5, 70 (Halo's) by default, kept in the settings
  record's byte 40 (0 in older records: the default). `main.c`
  `set_window_camera_values` scales a first-person view's tangent by
  tan(fov/2) / tan(35 degrees); zoom levels follow it, cutscenes, vehicles
  and dead views stay as they were. The two-player views keep the Xbox's
  adjusted tangent, so at 70 nothing changes.
- The menus: the page backdrop darker (the ring's bright side behind text
  made it hard to read), groups in framed boxes (`box`), and every page's
  buttons on a band at its foot with the keys bright and what they do
  dimmer (`hints`: groups three spaces apart, "KEY  WHAT" two). Settings
  is a framed list of eight rows that scrolls, with a bar showing where,
  and its help in a box under it. Game setup: the map's picture fills the
  right column (scaled to fit, its shape kept), the game type's picture as
  an emblem in its corner, a line under them ("TEAMS - 3 FLAGS TO WIN");
  campaign and Firefight describe the game where the score, bots and
  options rows would be.
- The level pictures looked small in their frame because Halo's
  `mp_map_grafix` and `game_type_grafix` bitmaps are 256x128 with the
  picture in their top left 140x114 (the rest pads to a power of two;
  Halo's menus showed that corner). `ui.py` now cuts that corner
  (`MENU_PICTURE`, `menu_picture`) and makes the maps' 256x208 and the game
  types' 92x75; the PC maps' pictures (`pc_thumbnails.py`) the same.
- The sniper rifle's two white bars: its HUD's `angle_ticks_black` static
  elements are multitexture overlays -- a white fading strip (map 0)
  multiplying tick marks (map 1) whose offset scrolls with the aim and
  whose fade is 0 until zoomed. The N64's HUD draws one bitmap a quad and
  drew the strip alone, so two bars stood on the screen zoomed or not.
  `n64_hud_game.c` `draw_masked_map` now draws map 1 through the strip's
  quad, scrolled, scaled and faded as Halo has it, in two pieces where it
  passes its bitmap's end; unzoomed it draws nothing.
- The ROM Builder on Windows could stop a few minutes in with
  "PermissionError: [WinError 5] Access is denied" moving a converted
  sound into its cache. Maps are converted several at a time and share the
  sound cache and the texture, model and animation folders, whose files
  are named by their contents; two conversions making the same file each
  replaced it whole, which Windows refuses while the other (or a virus
  scanner) has it open. `toolpaths.replace_shared` keeps the file already
  there (the same contents) and tries again when there is none yet; used
  by `sounds.py` and `level.py` `share_file`.

26 October: 3-4 player games on Battle Creek, Blood Gulch and Sidewinder
start again (issue 15; pull request 17 by jz-k).

- With 3-4 players (or under 1 MB of heap) the game loads a map's lighter
  level, `<map>-low.lvl`, and stopped at its first missing texture:
  "error opening file rom:/tex/<name>.sprite". `convert.py` wrote
  `tex/<map>.list` from the full level's and the model sets' textures, and
  `prune.py` deletes every texture no list names. On the maps with terrain
  tiles the two levels' detail maps differ -- the full level's are made
  without mipmaps beside the tiles (`level.py`, `mipmapped = not
  self.colour_tiles`), the lighter level's with them -- so their names
  differ, and the lighter level's two were deleted: 6 textures on the
  multiplayer and online cartridges, none on the campaign's. The list now
  takes the lighter level's textures too.

25 October: the consoles' RDP crash traced to the RDP being restarted too
soon after a SYNC_FULL; the version on the title page and the builder.

- v0.6.1 did not help (issues 6, 13, 14: EverDrive v2 and X7,
  SummerCart64; campaign, Firefight, multiplayer and online). The new
  photos are sharp enough to read every register. In each RDP crash the RDP
  sits 0x50 bytes into a dynamic RDP buffer (`DP_CURRENT`) with its DMA
  busy, a block's static buffer of 0x60 bytes pending (`DP_START`/`DP_END`)
  and the RSP in `RSPQCmd_RdpSetBuffer`'s wait, called from the triangle
  code's buffer switch (`a0` = `a1` = the other dynamic buffer). The dynamic
  buffers' addresses (0x1C7380 and 0x1D73A0 on the multiplayer cartridge)
  are the ones an ares run has, so a frame's RDP commands logged there
  (`debug_rdpq_log=<frame>`, new) show what precedes: the renderer's depth
  resets (the frame's start and each view's first person) end with
  `rdpq_detach`'s SYNC_FULL, the commands after it are held back by the RSP,
  and the next block (the level's first material, 0x60 bytes) restarts
  them when its buffer is scheduled. The RDP stopped exactly there, before
  fetching the first held command.
- libdragon holds those commands to avoid a known hardware hang: new RDP
  DMA while a SYNC_FULL is in progress. `RDPQCmd_SyncFull` waits for the
  CPU to have taken the previous SYNC_FULL's interrupt before letting the
  held commands go; `RSPQCmd_RdpSetBuffer` waits only for
  `DP_STATUS_BUSY` to drop, which (the likeliest reading of the photos)
  comes before the SYNC_FULL has quite finished. The renderer's mid-frame
  SYNC_FULLs put the RSP in that wait right as they end. Now `n64_render_wait_sync_full()` queues rspq's
  `TEST_WRITE_STATUS` (as `rspq_syncpoint_new` does) to hold the RSP until
  the CPU has cleared `SIG_RDPSYNCFULL`: after each depth reset, after the
  frame's `rdpq_detach_show`, and after every `rspq_wait` (the link wraps
  it: its fence is a SYNC_FULL too). The same wait in libdragon's
  microcode itself would be 16 bytes more of the shared code, and the H.264
  decoder's microcode had 8 to spare. Emulators do not have the hang, so
  consoles will tell; ares runs the same as before.
- The release on the title page (bottom right) and in the ROM Builder's
  title: `tools/n64/version.py`, compiled into `n64_menu.c` alone.
- Online aim assist (issue 12). The Link's shots already had Halo's
  autoaim (`player_aim_projectile` on its own targets), but the N64's look
  had no magnetism: the other players are drawn from the Link's frames, not
  objects of the N64's game. The Link now keeps its aim assist target's
  motion across the view (`link_target_angular_velocity`, halo64-link
  4859235) and ends its HUD message with the magnetism level and that
  motion; `n64_online_game_magnetism` gives them to player_control.c's
  magnetism, played with the cartridge's own (stronger) friction and
  adhesion. Cartridges and Links of either version still work together
  (the N64 reads them only when the message carries them). The GoldenEye
  schemes' hip cursor, which needs the target's place, has none online
  yet.

23 October: a guard against one cause of the consoles' RDP crashes, and
tests for them.

- The crash screens in issues 6, 7 and 11 (EverDrive and SummerCart64,
  campaign and Firefight) are mostly "RDP CRASHED" with the RDP stopped
  0x50 bytes into a fresh dynamic buffer and a block's buffer queued behind
  it; the others are the RSP halted in rsp_rdpq, the CPU executing data and
  a NULL object definition. Players say SummerCart64's "Clear RDRAM on
  boot" helps and that a soft reset crashes again. Memory freed while the
  RSP or RDP still uses it would explain all of them; it is not proven.
- After a block runs, libdragon writes the RDP commands that follow into
  the unused end of the block's RDP buffer (`__rdpq_block_end`).
  `rspq_wait()` moves that writing back to libdragon's own buffers before
  anything is freed; `rdpq_call_deferred`, which the model cache and the
  HUD free their recordings with, does not. If nothing else moved it, the
  RSP could go on writing into a freed recording. The HUD can leave it so:
  `n64_hud_begin` lets the old recording go, and when no room can be made
  for a new one the HUD is drawn as it goes, with no block after it.
  `n64_render_park_rdp_output()` now runs a block of its own (one
  SYNC_PIPE, made once and never freed) before those frees, so that the
  writing goes into its room instead.
- Tests (port.json flags): `debug_dirty_memory` (or
  `debug_dirty_memory=<seed>`) fills the free RAM with garbage at boot, a
  word in four an address in RAM, as a console's RAM is after power-on;
  `debug_poison_free` fills freed uncached blocks with an invalid RDP
  command and keeps the last 16 of them a while, logging any that was
  written after its free; `debug_no_park` leaves the guard out. In ares,
  with the rdpq validator, ten minutes each of two-player Firefight on
  Battle Creek with forced explosions and of the campaign, with and
  without the guard: no crash, no freed block read or written, the
  validator's only complaint the alpha compare of fogged cut-out
  materials in 2-cycle mode (accuracy only). ares does not reproduce the
  consoles' crash, so the guard is a precaution until players say.
- tiny3d updated to f2eccc3 (no mode change when the material does not
  change).

22 October: Battle Creek warmer; the textures picked map by map, some
dithered more.

- Battle Creek's lightmaps are a little green and blue beside Blood Gulch's
  (red over green 0.94-0.99, blue over green 0.84-0.87; Blood Gulch's 1.0
  and 0.79), and its rocks and ground looked cold. `level.py` LIGHT_TINTS
  warms a map's light, (1.08, 1.0, 0.86) for Battle Creek, on every lightmap
  sample of its level and in the terrain tiles (`terrain_tiles.py`, lit
  from the same samples).
- A third texture picker (`tools/n64/texture_picker/make_picker3.py`) shows
  every texture the converter can store more than one way -- the levels',
  the objects' in third person, the ground's grain and overlays (205) --
  with a choice for each map, and "more dithering" for the 16 colours and
  the 16- and 8-shade greys: each texel's rounding error spread to its
  neighbours (Floyd-Steinberg, `tools/n64/dither.py`, on the converter's own
  palettes: the player's half, the cut-out entry), the bands between shades
  a fine pattern the RDP's filter softens. The picks are
  `texture_choices.json`'s "maps" section, each map's over the shared ones
  (which Custom Edition and PC maps keep); 11-13 objects on each
  multiplayer map went to tinted greys, and 264 textures across the maps
  are dithered.
 Battle Creek's rocks back to their colour; the team colour
back on the first-person hands; the game's decals whole; the maps'
ambient sounds.

- The maps had no ambience: since the first sounds (8 October) the
  converter left out Halo's environment classes. `tools/n64/sounds.py`
  now keeps the ambience (nature, machinery, computers) and the devices'
  steady hums (force fields, Covenant computers), not doors, machinery (the
  alert lights' klaxon on Wizard) or music: every multiplayer map's
  background loop, Battle Creek's stream and Damnation's falls (sound scenery, which
  was placed all along, silent), Damnation's Covenant uplink and Rat Race's
  shield generator -- 5.5 MB more in the multiplayer cartridges' sound
  bank. The background sound is the BSP's, of the cluster the first local
  player's camera is in (`n64_sound_game.c` `update_background`), an
  unattached looping sound, unspatialized, changed as the player crosses
  into a cluster of another; Halo chose it through the clusters' sound
  environments, which the N64 does not keep (no reverb).
- The ROM Builder compresses every cartridge's maps now, as the ninja build
  does (`compress_map.py`, LZ4 by libdragon's `mkasset`, which the package
  carries as a sixth tool): uncompressed, its multiplayer cartridge was ~62
  of the 64 MiB a cartridge may be, with no room for the ambience.

- Blood, bullet holes, scorch and plasma marks were still broken while
  paintball's paint looked right, though both are drawn alike
  (`n64_paint.c`). The difference was the textures: the paint's are I4
  masks, sixteen levels of coverage; the decals' (`tools/n64/decal_bank.py`)
  were CI4 with one bit of alpha, dithered, so blood came out as a scatter
  of dots and a bullet hole as two to ten black ones. And the bank used the
  texture's alpha in Halo's multiply modes, where Halo's Xbox shader
  (`rasterizer_xbox_decals.c`) darkens by the colour alone -- plasma burns
  and the sniper's mark, alpha 0 where they darken, were all but empty --
  after a premultiplied resize had turned their colour black where the
  alpha was 0. The bank (version 2) is now IA8 32x32 (brightness and
  coverage, sixteen levels each) with the ink's tint and whether it darkens
  (a darkening decal's colour sets how strongly, as in Halo); the colour and
  the alpha are resized apart. The renderer keeps eight of them, not four
  (a plasma shot alone takes three: the burn and its two glows; each new
  kind of mark threw one out with every mark using it and waited for the
  RDP), and gives up the one fewest marks still use.

- Battle Creek's cliffs and boulders, tinted greys since the texture
  picker, came out lime green. A doubled material's vertex colour stops at
  191 (past it the RDP's doubling wraps to black), and it was clipped a
  channel at a time: under Battle Creek's bright, slightly green light the
  tan tint's red (1.2) reached the limit on a quarter of the cliffs'
  vertices and three quarters of the boulders' while green kept rising, so
  red over green fell from the texture's 1.23 to 1.15 on average and to
  yellow-green in the sun. `fit_shade` (`tools/n64/level.py`) now scales
  the three channels down together past the limit (1.27 and 1.25 now;
  Blood Gulch's redder cliffs hardly move), and the models' tinted greys do
  the same at white (`models.py` `pack_pair`).
- The hands picked grey lost the player's colour, as the picker warned. A
  first-person atlas whose shader has a change colour now keeps its 16
  colours, the palette's upper half the player's, whatever was picked
  (`models.py` `texture_windows`); the hands' other shader, without one,
  stays grey.

20 October: the level textures' formats picked by eye; decals that hold;
DECALS, ANTI-ALIASING and DEDITHER settings.

- The game's decals (bullet holes, blood, scorch marks) and paintball's
  paint came and went with the angle, pieces of them missing: they were
  drawn in the RDP's decal mode, which passes only where the mark's depth
  equals the wall's, but a mark lies on the exact plane while the wall was
  drawn from vertices at 1/64 of a unit, and the depth buffer tells
  surfaces apart only by about d^2 / (near x 32768) at d units (5 cm at
  10, Halo's near plane being 1/16). `n64_paint.c` now draws each mark a
  little toward the eye along its vertices' rays (the same place on the
  screen; 0.012 units, past the vertices' rounding, plus three of the depth
  buffer's steps at its distance) with an ordinary depth test, and
  `n64_render.c` draws the marks right after the level, before the
  objects, which then cover a mark they stand in front of.
- SETTINGS: DECALS on or off (`n64_paint_set_decals`: no new marks, the
  old ones gone; paintball's paint is the game setup's); ANTI-ALIASING (the
  RDP's coverage on the opaque level and model surfaces, the blender's
  second step taking the pass-through's place so the fog stays in the
  first, `n64_render_set_antialias`, the recorded modes re-recorded); and
  DEDITHER (the VI's filter: `FILTERS_RESAMPLE_ANTIALIAS_DEDITHER`, the only
  dedithering libdragon takes at 320 across, from the next display made).
  Saved in the settings record's byte 15, a bit each.

- A page showed every non-terrain level texture of the 13 multiplayer maps
  and the campaign level (59) as the cartridge would hold it in six
  formats -- full colour (RGBA16) 32x64, 16 colours (CI4) 64x64, greyscale
  (I4; IA4 cut out) of 4096 or 8192 texels, and those greys tinted --
  each made by mksprite and decoded back. The format picked for each is
  `tools/n64/texture_choices.json`, which `tools/n64/level.py` reads
  (`texture_choices`, by bitmap name; a texture without a choice is chosen
  as before). Most are now tinted greys: twice a 16-colour texture's texels
  with the colour back on the vertices (`material_tint`, times the light;
  the tint is the least-squares fit of the original's colours over its
  greys), so Chill Out's purple metal, the Covenant's blues and the cliffs'
  reds keep their colour at greyscale's sharpness. A few keep 16 colours,
  and three are full colour 32x64 (the Covenant's metal, two lights).
- A second page did the same for the objects (154 textures: weapons held
  and on the ground, vehicles, characters, scenery) and the terrain (6
  ground grains, 4 rock and snow overlays); its sections are in the same
  file (`objects`, `grain`, `overlays`). 47 objects are now tinted greys,
  their tint and the grey's stretch multiplied into the models' baked
  vertex light (`models.py` `texture_colour`; no player's colour on them,
  as the page said: the tree leaves and the first-person hands); a
  first-person atlas picked grey is cut into windows of 128x64 I4 from a
  256 atlas, one stretch over the whole. The ground grain beside the colour
  tiles is now drawn whole -- 64x64 I4 with the micro detail map's grain
  multiplied in, or 64x32 I8 -- the tile moved to TMEM's second half and
  the batches' coordinates in the grain's own texels (`Texture.mipmapped`);
  elsewhere (3-4 players, the campaign) the same grains keep mipmaps. The
  four overlays are 128x64 I4 without mipmaps (4 KB: `detail_mipmap`), and
  `fit_detail_scales` lets a wider texture's triangles span as many repeats
  as a 64 one's.

19-20 October: Halo 64 Online, and the ROM Builder makes it; ULTRA
DETAIL.

- 3D RESOLUTION has a fifth step: HIGH DETAIL is now Perfect Dark's high
  resolution alone, 640x240 at 240p (520x240, 480x240 where the map leaves
  less room), and ULTRA DETAIL the old high detail, 480i where the map
  leaves the memory, else as high detail (`try_high_detail` starts its
  list of modes at 480i or at 640x240, `n64_render_set_high_detail`'s
  level). A record saved with the old high detail (3, byte 9 set) reads as
  ultra detail, as it was.
- Online: leaving a game from the pause menu (or START + Z) left Halo 64
  Link in the game's map, waiting for a main menu that never came, so it
  answered none of the N64's requests after; the Link now goes back to the
  main menu as the game's own Quit does (halo64-link's `link_director.c`).

- A separate online cartridge (`halo-online.z64`, port.json "online",
  `HALO_N64_ONLINE`) plays ChupathingyCE v0.7.5d's games -- the internet's
  list and the local network's -- through Halo 64 Link, ChupathingyCE built
  headless as the N64's computer side (JackTulli/halo64-link), over a
  flashcart's USB port (ares gets an emulated one). The N64 plays its own
  unit at once and the Link's state corrects it (link protocol 2:
  CONTROL each tick, the unit's state in each frame); the rest is drawn
  from the Link's frames and its events replayed: effects, sounds, the
  announcer, hits, HUD messages, the scoreboard, the HUD's view of the game
  (port/n64/docs/online/README.md).
- The ROM Builder's **Online** box: the multiplayer cartridge's files with
  the online program, and the `Halo64Online` folder for a Windows PC with a
  SummerCart64 (`write_online_kit` in `tools/n64/rombuilder.py`): the
  package carries halo64-link's kit (`link/sc64/make-kit.sh --template`:
  the Link and a test server static on musl, built `--portable` in an
  Alpine x86 chroot, the bridge packaged with PyInstaller, launchers,
  licences) and the builder adds the cartridge and the Xbox maps it was made
  from (the Link names everything by their tag indices).

16 October: the PC expansion merged, its crashes fixed, a VEHICLES
setting, and the campaign level tuned.

- kaboggs' PC expansion (pull request 1): an optional third cartridge with
  the six PC maps, Content options (BIG HEAD, PAINTBALL, IMPACT FX), the
  GOLDEN STYLE controls, Halo's own bot names, shared effect records and
  compressed maps (the multiplayer ROM 63.8 -> 43.4 MB), and safer
  converters. Three crashes followed on the cartridges it was not tested
  on. The multiplayer cartridge could not start a game ("no memory to
  resize map arena: 2664 -> 3072 KB"): the arena was made at least 3 MB at
  load, past the largest image (2.6 MB) reserved at boot -- it now never
  grows past the boot reservation. The campaign stopped at boot in
  effects_initialize: the game state ceiling had come down to the
  multiplayer pools' 0x70000 -- the campaign keeps 1 MiB. And the campaign
  level could not load ("3072 -> 3145 KB"): the arena trimmed to 3 MB after
  boot, the title left a block in the freed tail -- the campaign no longer
  trims.
- VEHICLES on every cartridge's Content screen: MAP DEFAULT or NONE (the
  PC cartridge's ROCKET HOGS, ALL MAP and ALL + ROCKET besides). NONE is
  Halo's own game variant vehicle set 1, so no map vehicle is placed (Race
  has its own "none"); Firefight keeps its own.
- The campaign level (a30), after the user's play: its trees and boulders
  thinned in the scenario's order (`tools/n64/campaign.py`
  SCENERY_THINNING: one pine in four, one large boulder in four, one
  gigantic in two, no small ones -- 293 scenery placements -> about 80);
  the Covenant alone (no Marine squads or placed Marines,
  CAMPAIGN_ALLIES); no squad that comes in a vehicle the N64 has not (the
  Banshee pilots stood where their Banshees would be, outside the map;
  DROPPED_SQUAD_WORDS) and each squad only at its starting locations inside
  the map; one warthog, moved beside the Marine base's squad on flat
  ground with no ledge near (CAMPAIGN_WARTHOG_BESIDE; a first try near the
  start went over a cliff); its rivers and waterfalls (chicago shaders, a
  mask their first map) drawn as Battle Creek's water is, and blue (a30's
  water tints are grey: Halo's blue is the sky in its reflection); and an
  actor 55 units from every player, not fighting, put away -- its squad
  comes again when a player is back near (everything placed had kept
  running after the players moved on, each biped ~3 ms of a tick).
  `tools/n64/repack.py` gained override_bytes for a field of any size (the
  moved warthog's position).

15 October, late: libdragon's RSP crash screen given room. On the user's
console a game stopped at "Out of memory" in display_init, under
console_init, under __rsp_crash, under display_get: the CPU had waited
200 ms for a frame buffer (the RSP or the RDP stuck on the frame before),
and the crash screen, which makes a 640x240 display of its own (600 KB),
found none of the memory free -- the model cache fills the heap and the
display's buffers are lent from the map's home -- so the screen showed its
own failure instead of the RSP's and RDP's state. The link now wraps
console_init (only the crash screen calls it; `port.json`'s ldflags):
the map's whole home is lent to the display and the uncached reserve
freed first. The hang itself is not found yet: the new terrain tiles are
16-byte aligned (the RDP hangs loading from an address 1-7 bytes into a
16-byte line, which emulators don't model) and the sky draws in the
standard mode; the next crash screen will say more.

15 October, night, later: a bot's movement every other tick with four
bots or more (the user's ask, after the profile of the 14th: with 2
players and 4 bots on Blood Gulch the tick was 22 ms against 6.4 alone,
~10% of the frame collision and physics, ~13% posing, ~20% Halo's object
bookkeeping, ~3% the bots' own thinking, 0.6% projectiles -- so no hitscan
for their shots). bipeds.c biped_update runs a bot's biped_update_moving
(its physics with it) on every other tick, staggered by the biped's index,
with n64_biped_step 2: collision_move_pill sweeps the pill the whole two
ticks' way (so it stops at walls as before), the acceleration limits and
gravity count both ticks, the velocity it keeps is a tick's; between, the
last animation state is held (by the biped's absolute index, one each; an
off tick with none held moves a tick's way, so the distance is always
right). In the air or landing, and dead, every tick. n64_bots.c
n64_bot_move_interval says which bipeds (bots, four or more).

15 October, night: bots by their level of detail (the user: optimise the
bots, large counts especially). A bot's own thinking was already cheap
(staggered, its rays and searches rationed); each biped's tick (~2.7 ms,
its pose the dearest part) is what grows with the count, and a bot's pose
rate came from the count alone (every tick, every other with 4 to 6, every
third past) whether any view showed it. n64_bots.c bot_detail now works
out each bot's level once a tick: full in a view lately
(n64_object_recently_seen) and within 15 units of a player, least out of
view and 30 or more from every player, reduced between. Its pose
(objects.c n64_far_ai_biped -> n64_bot_pose_interval): the count's rate at
full, one tick more at reduced (every other at least), twice it at least
(every fourth at least) -- Firefight's AI rule, now for bots of any count
-- and the count's rate whatever the level while it fires (a trigger, a
grenade, a melee: its shots come from its weapon's markers). Its thoughts:
each bot on a clock of its own (last_think, next_think; its timers count
the ticks since its last thought), twice as far apart at least
(n64_bots_examine_turn asks that clock). Its shots: the pauses between
bursts by the count (x1 up to 3 bots, x1.5 to 6, x2 to 8, x2.5 to 10, x3
past; half again at least detail) rather than by the think step, and
bursts a quarter shorter past 8 bots -- each shot is an object with a ray
a tick.

15 October, evening: the Halo 64 ROM Builder, a Windows program for
players (the user: drag and drop the Halo ISO or the maps folder, build
the ROM, no build process). tools/n64/rombuilder.py runs what
tools/n64_build.py's ninja build runs for each cartridge's files -- the
maps (convert.py, three at a time, each in a process of its own: ~800 MB
each), the menu (ui.py), the title music (music.py, once for both
cartridges), the sound bank, prune, mkdfs -- and makes the ROM with the
cartridge's prebuilt program (the build's compressed, stripped ELF and
its symbols: code, no Halo data), n64tool and ed64romconfig.
tools/n64/xiso.py reads an Xbox disc image (XDVDFS: the volume descriptor
32 sectors into the game partition -- at 0 in a trimmed image, 0x18300000
in a whole disc's -- and each directory a binary tree of entries); the maps
are copied out of it to the work folder (%LOCALAPPDATA%\Halo64RomBuilder)
and deleted after, the sounds' cache kept. tools/n64/rombuilder_gui.py is
the window (tkinter, tkinterdnd2's drag and drop, sv-ttk's look): drop
zone, the two cartridges, the output folder, Build, progress, the log.
libdragon's mksprite, audioconv64, mkdfs, n64tool and ed64romconfig are
built for Windows with MinGW-w64, statically
(tools/n64/build_windows_tools.sh); tools/n64/package_rombuilder.py
packages it all with PyInstaller (~27 MB zipped), the converters running
as the program itself ("--worker <module>", their output in log files: a
windowed program has no console). For Windows the converters call the
tools through tools/n64/toolpaths.py: their folder (N64_TOOLS, else
$N64_INST/bin), .exe, paths with forward slashes (mksprite names its
output after the input's part past the last /: with backslashes it wrote
"<folder>/C:\\...") and no console window (one each, from a windowed
parent: slow, flashing, and now and then 0xC0000142). The title music is
resampled by audioconv64 (libsamplerate) instead of ffmpeg. Checked: from
the Xbox disc image, in WSL, both cartridges in 16.7 minutes with cold
caches, their files byte for byte the ninja build's but the title music's
four (the resampler).

15 October, afternoon: the campaign's Covenant, memory and warthog (the
user: barely any enemies spawn, out-of-memory errors, a warthog belongs by
the base, the "dropships" are invisible but solid). Halo places a level's
objects at the start; a30's half on the cartridge has ~435, of them ~300
trees and boulders, ~230 KB of the 256 KB of object memory the N64 gives
Halo, and the encounters' actors (a biped ~7 KB with its nodes) found no
room: object_new failed ("OUT OF OBJECTS" on the console, which Halo prints
on the screen) and n64_campaign.c counted each such actor as placed and
down, so whole squads and waves never came. Now the scenery and ambient
sounds are left out of the start's placing (tools/n64/campaign.py
STREAMED_PLACEMENTS: "not placed" bit 0 set) and n64_campaign.c
stream_scenery makes them with Halo's object_new_from_scenario within 58
units of a player (past the fog's end) and deletes them past 66; an actor
with no room is tried again two seconds later instead of being counted
down (and one whose weapon found no room is not placed without it); four
bodies are kept, not twelve; the campaign's object memory is 288 KB. The
converter keeps only placements in the open space of the BSP on the
cartridge (campaign.py Placements, its collision's test_point), leaves out
Halo's particle emitters (objects with nothing else to them on the N64),
the cutscenes' props and -- at the user's word -- a30's crashed lifepods:
the "invisible dropships" were these, their insides' model at the highest
level of detail finding no room in the models' cache once the ground's
tiles took ~85 KB of the campaign's heap (~0.67 MB beside the 3.2 MB map
image). The campaign has no colour tiles (the ground's vertex colours with
the detail maps' tint), and its encounter table only the squads that can
start on the cartridge's BSP (31 of 78). The warthog: the vehicles' blocks
are kept, and a vehicle of CAMPAIGN_VEHICLES (a30's warthog by the marines'
base, at (-132, -31)) is placed at the start; the image grows ~75 KB for
it, ~30 KB less for the lifepods. The FPS counter has two more lines on a
campaign level: MODELS (the cache's KB, the models that found no room and
were drawn as nothing) and the game's objects, the share of their memory
in use, the actors and the scenery made.

15 October, later: Blood Gulch's sky and fog as the original's (the user:
the reddish-brown fog looked like a dust storm). No sky was drawn in a
game: past the draw distance the frame was cleared to the fog's colour,
the sky's outdoor fog, Blood Gulch's pale peach (1.0, 0.90, 0.77) -- in
Halo a light haze (at most 40% dense, 3 to 100 units: a fifth at the
N64's 55), here opaque where the level ends, over a peach sky. Its sky,
"clear afternoon", is a dome under a radial gradient seen from above,
deep blue overhead (0, 0, 143) to pale blue at the rim (180, 202, 224),
the radius the cosine of the height, under light grey puffy clouds.
n64_render.c draw_sky now fills each view from the horizon up with
strips whose rows take the sky's colour at their height (five stops,
0-90 degrees: n64_render_set_sky), the fog the sky's colour at the
horizon, so the level fades into it; n64_render_game.c's n64_skies table
gives Blood Gulch's colours (each stop a third of the way to the clouds')
and its fog a later start (0.6 of the draw distance, from 0.5). Other
maps are as they were.

15 October: the natural ground's colour map in tiles, a megatexture (the
user: Blood Gulch's ground was not as vibrant as the original's). Halo
lays one colour map over its natural ground (Blood Gulch's 512x512 spans
the map) under detail maps repeating every metre or two; the RDP samples
two textures a pixel and the detail map's mipmaps took both, so the
colour went on the vertices, 64x64 seven units apart -- grass, dirt and
paths blurred to beige. tools/n64/terrain_tiles.py gives each terrain
batch of a level (the 1-2 player levels and the campaign's; the 3-4
player levels keep their vertex colours) its own RGBA16 tile of the map,
at most 1024 texels and no finer than the map, the light baked in from
the lightmap under each texel (the terrain's triangles in the map's
coordinates), addressed with the batch's own detail coordinates shifted
right and wrapped (a texel stored at its coordinate mod the tile's
width): rom:/levels/<map>.tiles. Tiles over 256 texels are read when
their batch comes within 18 units (24 slots of 2 KB, 2 reads a frame,
the least recently drawn first), a copy of at most 8x8 staying in memory
for the distance. n64_render.c (MATERIAL_TILED) draws tile x (0.5 +
detail) in two cycles: the detail map's 32x32 level faded to grey by the
LOD fraction, which the RDP works out for a combiner that asks for it
without mipmapping -- with the triangles' max level 1 (SOMX_NUMLODS, which
tiny3d copies into its triangles) it rises from 0 to 1 as two detail
texels come to share a pixel, a few units away on flat ground. TERRAIN
DETAIL is now four levels (the user's ask): full (the ground's detail at
every distance, the default), high (faded), medium (high without rock and
earth's overlays), low (no detail maps); the smudge hunt's modes (every
mipmap, no mipmaps) are gone.
Blood Gulch: 103 tiles, 16 KB in memory, 176 KB on the cartridge;
checked offline by drawing the converted files top-down as the RDP
addresses them. The first build doubled colour x light as the level's
other textures are, and the user found it blown out: Halo's detail
functions do the doubling (twice the detail texel), and Blood Gulch's
grass detail is green, so the tiles (and the vertex colours of the
untiled ground) take the colour map times its detail maps' average
colours (level.py detail_tint: the primary's where the map's alpha is
high, the secondary's where low, then the micro detail's) times the
light. PIL scales RGBA premultiplied, which had blackened the map where
its alpha is 0 (the grass): colour and alpha are scaled apart.

14 October, afternoon: the powerups in their colours (the user: they were
all grey). The overshield and active camouflage are a metal frame
("powerup edge"), a few glass panels and an energy orb, a transparent
generic shader of grey noise maps (the jackal shield's) whose colour comes
from its seven combiner stages -- red for one, blue-green for the other,
added to the frame -- while the converter drew its first map alone as a
grey cut-out, and the glass as a cut-out of its grey reflection cube.
(Bungie's names are crossed: the overshield equipment uses the "active
camoflage" model, red, and active camouflage the "over shield" model, blue-green.)
tools/n64/stages.py evaluates a transparent generic shader's stages texel
by texel (maps where they lie, the objects' functions 0 -- neither
equipment exports any -- muxes on scratch alpha 0, output scale and bias,
-1..1 clamps); models.py stages_texture makes the energy's 32x32 RGBA16 of
it, brightened 2.25 times (the blend's 112 of 255 for Halo's addition),
texels under 20 transparent, drawn MATERIAL_BLEND; the "powerup glass"
panels (near clear in Halo) are left out. MODEL_MODE_BLEND now takes the
texture's alpha times GLOW_ALPHA (the other blended textures are opaque:
unchanged). Previews of the evaluated orbs were checked as images, not in
ares.

14 October, midday: a pause menu and named bots (the user's ask: the
scoreboard with up to 12 players, 4 on the controllers and 8 bots; one
button back to the main menu; bots named at random from Mario, Zelda,
GoldenEye and Rare N64 characters).

Pause. Halo's own pause UI is not in the N64 build, so START reached the
game and did nothing. n64_game.c's n64_game_pause_frame, run by
render_frame_present before each frame is shown: any port's START (the
presses gathered at every n64_input_poll, n64_input_take_pressed, so a
quick press between two slow frames is not lost) stops the game's clock
with game_time_set_paused -- main_loop goes on drawing a paused game, and
Halo's own code already holds the rumble, the motion sensor and player
control while paused. Meanwhile the game's gamepads read as untouched
(xdk_input.c n64_input_blocked), the game's voices are muted
(n64_sound_pause: they play on unheard, their volumes kept) and the Rumble
Paks are off. No pause at a game's end (n64_game_engine_postgame_state,
game_engine.c) or in its first ticks. START or B goes back to the game;
A, MAIN MENU, unpauses and calls main_goto_main_menu with
n64_quit_to_title set: n64_game_results gives no results and the menu
opens on its title (n64_menu_choice.to_title; FIREFIGHT chosen if that
was the game), the players still joined. The gamepads stay untouched until
the next game starts, so the A is not also a jump.

Scoreboard. n64_score_rows: every player (the controllers' as PLAYER n,
the bots by name) with Halo's own formatted score
(game_engine->format_player_score), kills and deaths, sorted by the
leading team (team games), then score (get_player_score), kills, fewest
deaths. n64_hud_pause (n64_hud.c) draws it over the frame: the picture
darkened, a panel in the menu's colours with the title, a note (team
scores in Slayer and CTF, who leads in the timed games, Firefight's wave
line, else the map), the columns sized to their widest text, a team square
per row, the controllers' players on a band, then MAIN MENU and "START
RESUME". Halo's small font: its capitals are 10 pixels (the 14-pixel
ascent leaves room for accents, n64_font_cap_height), so rows 12 apart fit
12 rows in 240 lines; the widest bot name (HUMBA WUMBA, 110 pixels) makes
a 299-pixel panel. Squeezed like the HUD with the anamorphic setting. The
results after a game use the same rows (sorted now, the bots by name, up
to 12: a taller panel past 8).

Bot names. n64_bots.c bot_names: 302 names of 11 letters at most (a
player's name holds 11), each bot a different one drawn with the bots'
random number (seeded at each game's start); kept across a bot's lives
(bot.name_index). Halo shows them in its kill messages too.

14 October, overnight (the user asked for a night of optimisations and
fixes, every map tested each time; runs in ares on a hidden display, the
scripts in WSL's /root/n64/overnight): numbers are ares's, one player
unless said.

Testing. Port.json flags for unattended runs: `debug_cycle=<seconds>`
(after so many seconds a game goes back to the menu, which starts the next
map by itself: every map in turn through the menu, as a player goes),
`debug_high_detail`, `debug_heap_dump` (every block in use past the maps'
home at the menu, its size and first words: what a game left behind),
`debug_rdpq` (libdragon's RDP validator), `debug_fp_nodraw`.

Memory. The HUD's recording ran out on Blood Gulch in high detail (its
sprites, loaded while it recorded, took the room it began with): a 64 KB
reserve for libdragon's uncached blocks, given back when one cannot be had
and taken again the next frame (and settled where the heap has room at a
game's end); the HUD's sprites leave a recording its room. The maps' home
made the menu run out after Sidewinder and Prisoner: freeing the image gave
nothing back, and the old level and its models were still loaded when the
menu loaded its logo -- n64_game_free_map unloads them. What each game and
the menu left behind, found by diffing the heap dumps from game to game,
is made at boot instead: the mixer's channel rings (made on a channel's
first play: n64_sound_reserve plays and stops a sound on each), the sound
bank's open file, libdragon's EEPROM cache, the models' render-mode blocks,
and newlib's float-printing big numbers (dtoa keeps them on lists of its
own for good). Now nothing is left: 74 blocks at every menu.

The CPU. Two hidden costs found in the profiles: the FPU trapped on NaNs
(the port emulates the instruction, thousands of cycles each) -- units.c's
aiming change divided 0 by 0 for every unit with no aiming limit, every
tick, and the HUD's flash colour took fmod by a zero period for every
coloured element; both give x86's answers now without the NaN. Firefight
on Blood Gulch: tick 17.1 -> 11.6 ms, 28.2 -> 29.7 fps (its lows 21.9 ->
27.5); two players and six bots on Wizard 10.5 -> 12.1 fps. Then: the
aiming change's angle from the chord (no arc cosine); Firefight's Covenant
unseen and over 30 units from every player posed one tick in four; a level
batch's fog test in its own 16-bit units (level 9.3 -> 8.2 ms with four
views); the depth reset by an RDP fill held to the scissor instead of
tiny3d's whole-buffer RSP clear behind an RDP fence (at the frame's start
and in each view's first person); debug flags looked up once where they were
asked for on every ray, effect, sound and AI biped; the HUD's unturned
bitmaps without a sine and cosine, its meters' colour sums without
divisions, and the multiplayer "player under the crosshair" casting its
rays only to units within its angle and range. Four players on Blood Gulch
16.4 -> 16.8 fps: that case waits on the RSP/RDP, and the first-person
models were found its dearest part (16.8 fps drawn, 24.6 posed but not
drawn): VIEW MODEL has a fourth value, OFF IN SPLIT (the low models, not
drawn with three or four views; still posed, the game takes a player's shots
from its weapon's markers).

The console's smudges: the RDP validator showed the mipmapped detail
terrain (any mipmapping is two cycles in rdpq, nearest too) and the
doubling materials with rdpq's fog alone in the blender's second pass, where
a console reads the shade's alpha -- the fog -- of the next pixel (a
hardware bug the validator names; no emulator shows it), and TERRAIN
DETAIL OFF, the one setting without smudges, was the one-cycle case. Those
materials now have a second pass of their own (the colour as it comes, in x
0 + in x 1: in x a + in x (1 - a) encodes as all zeros, which
rdpq_mode_blender takes for no blender), so rdpq keeps the fog in the first:
the validator's warnings on Blood Gulch 15499 -> 0, the picture unchanged.
ALL MIPS keeps the old way for the comparison. Firefight on Sidewinder in
high detail ran 25 minutes under the validator without an RDP hang.

The final code went round every map through the menu again and again: four
players (37 maps loaded), two players and six bots (56), Firefight (36),
high detail with two players (29) -- nothing went wrong, and no FPU
instruction needed emulating. (Rarely, the breakable surfaces' bit vector,
at an odd address, is still read a long at a time: emulated, correct.)

13 October, night: on a console, TERRAIN DETAIL "no overlay" took the
black smudges off the cliffs but not the ground, and "off" took them all:
the detail maps themselves, sampled far away, are the trouble. They are I4,
64x64, with mipmaps down to 4x4, and the RDP was told to sample down to
8x8 -- a level whose rows are half a TMEM word, loaded as I8 into padded
rows, the one odd case on that path and only reached in the distance (on
the ground at a glance, on the cliffs further off). FULL now uploads the
levels down to 16x16 only (detail_upload) and blends them in two cycles,
the overlay too; ALL MIPS is the old way, for the comparison on a console,
and NO MIPS samples the first level alone. High detail tries 520x240 and
480x240 after 640x240, and the FPS counter shows the 3D's resolution under
it (the screen's too when medium or chunky draw it narrower).

13 October, late: the DISPLAY setting (240p or 480i) is gone into 3D
RESOLUTION as its highest value, HIGH DETAIL (chunky, medium, standard,
high detail; right is higher). High detail is 480i where the map leaves the
memory (640x480, else 512x480, as before), else Perfect Dark's high
resolution: 640x240 shown at 240p, twice the pixels across and the same
lines (three buffers, else two: 1.2 MB with the z-buffer, where 320x240
took 600 KB), else 320x240 and a word on the screen (try_high_detail). The
buffers go in the maps' home past a smaller map's image where they fit.
A saved 480i (byte 9) reads as high detail.

13 October, late: those fixes were not enough -- the heap's map on the
console's screen showed 3973 KB free in four pieces (150, 1097, 521 and
2189 KB), split by a 40-byte block (libdragon's list of display buffers,
made when the game's display came back after the menu) and 44 small blocks
(19 KB) at the top of what the menu had used, with the rest of the menu's
memory free around them. Chasing each block left behind would never be
sure, so the maps' images now have a home of their own: made at boot from
the heap's bottom (n64_map_home_reserve, n64_game.c), the size of the
largest map the menu offers (Sidewinder's 2.8 MB), never freed; every image
is loaded into it and nothing else is made there, so that nothing can split
it. Between games it is lent to the menu's display (its two 640x480 buffers
and its own z-buffer, 1.8 MB, which were the heap's), and in a game the part
past a smaller map's image to the 480i buffers: while a loan is open the
surfaces libdragon makes come from it (the link wraps
malloc_uncached_aligned; freeing them is nothing). Smaller maps leave the
game the heap Sidewinder does (up to 1 MB less than before).

13 October, night: Sidewinder and Blood Gulch stopped with "no memory
for the map" (2811 and 2686 KB needed, 3947 KB free) when started from the
menu, never when loaded directly. The screen's "3931 KB in one piece" was
false: the halving probe's malloc, freed unused, was dropped by the
compiler, which then took every probe for a success -- and the HUD's room
checks (a sprite's, an upload's) had been dropped the same way and never
looked. What split the memory: the sound's buffers and mixer were made with
the title's music, after the menu's 640x480 buffers (1.2 MB), and stayed in
the middle once the menu was gone (about 1.4 MB under them, 2.4 MB over);
the mixer's VADPCM decoder states (malloc_uncached, made again for each
sound started) stayed wherever the last ones went; and a game's HUD
sprites, recordings and uploads and its effects' cache and atlas were only
given back when the next map was set up, after its image. Now the sound is
made at boot (n64_main.c, with the reserves); blocks of 64 bytes or fewer
from malloc_uncached come from a pool of their own (the link wraps
libdragon's malloc_uncached and free_uncached: port.json); the HUD's and
the effects' per-map memory is given back when a game ends
(n64_hud_release, n64_particles_release, from n64_game_free_map); the room
checks go through n64_heap_has (the block kept in a volatile). The failure
screen walks newlib's heap instead (n64_heap_describe): the largest piece,
and each free piece of 64 KB or more with the blocks in use between them,
so that if it happens again it says what stood in the way.

13 October, evening: the console's black smudges are on terrain drawn
with two textures (a colour pass, then the detail overlay darkening it).
Nothing like it is reported for tiny3d or libdragon, and neither ares nor
anything else here reproduces it (mupen64plus with angrylion-rdp-plus
cannot boot libdragon's IPL3; CEN64, with the user's PIF ROM and three
local patches, boots but hangs silently). The overlay pass is made as
ordinary as it can be: rdpq's multiply blender (black at an alpha of
1 - texel, the fog fading it) instead of a formula with the framebuffer as
the blender's first input, its mipmaps chosen (MIPMAP_NEAREST: one cycle)
instead of blended in two cycles, no alpha dither; and the converter's
overlay texels never darker than 5/15 (OVERLAY_FLOOR_LEVEL), so that
whatever the console does there, it cannot smear black. TERRAIN DETAIL
stays, to tell which part it was if the smudges remain.

13 October, later: two reports from a real console. (1) Sidewinder
stopped with "no memory for the map" after another game had been played:
the animation cache (48 blocks of 4 KB), the HUD's meter slots (96 KB),
its blip and font and the explosions' fireball were made with the first
map, above its image, and kept: with that map gone they split the heap,
and Sidewinder's image (2.8 MB, the largest) found no piece big enough.
They are made at boot now (n64_animation_reserve, n64_hud_reserve,
n64_particles_reserve from n64_main.c), at the heap's bottom; the message
now gives the size needed, the heap free and the largest piece. (2) Black
smudges on the natural terrain with detail textures, away from the eye,
on the console only (not in ares). Not reproducible here, so SETTINGS has
TERRAIN DETAIL to find the part at fault on the console: FULL (as before),
NO OVERLAY (the rock and earth overlays left out), NEAREST MIPS (the detail
and overlay maps' mipmaps chosen, not blended: MIPMAP_NEAREST), OFF (the
terrain's light alone, no overlays); kept in the EEPROM record's byte 14.

13 October: Rumble Pak. Halo's rumble (player_rumble.c, two motors at any
speed) reached XInputSetState through input_flush_rumble on a thread the
N64 never runs: on HALO_N64 input_vertical_blank_interrupt (called by
render_frame_present after each frame) flushes it instead. XInputSetState
hands the speeds to n64_input_rumble (n64_input.c), which makes one
strength (the heavy motor's, or three quarters of the light one's) and
switches the pak's motor on for that share of the frames (a running sum:
on in a frame where it passes 1), off below 0.08; libdragon finds the pak
(joypad_get_rumble_supported) and the motor is only told of changes. The
CONTROLS page has a RUMBLE row (on by default; a 12-frame buzz when turned
on; the rows 17 pixels apart to fit seven), kept in the EEPROM record's
byte 13 as a bit a controller with it off (records from before read as
on). In the menu every motor is held off (n64_input_rumble_menu_frame).

12 October, later (built, not yet measured): a crash out of memory while
the HUD recorded a view (`__rdpq_block_next_buffer`): the model cache fills
the heap down to its margin and what is allocated after it (HUD recordings
and upload blocks, sprites, the bots' paths) ran out.
`n64_render_make_room` drops the models drawn longest ago until the room
can be had in one piece; the HUD makes room before it records a view, or
draws it unrecorded that frame. Then a round of CPU savings for bots and
split screen, found by reading the code (nothing measured yet):

- Bots and Covenant: Halo's path search no longer clears its 47 KB state
  each time, has a smaller hash table and nodes, smooths from the end, ends
  when its node list is full, is weighted (the distance to go counts 1.5
  times: far fewer surfaces opened around obstacles), is bounded (2.5 times
  the straight line plus 15) and runs a slice a tick (40 surfaces) instead
  of all at once; a straight walk to the target is tested first and needs
  no search where it's clear. Sight rays are skipped where the clusters'
  potentially visible set rules the pair out, and stop at the level when
  it is in the way. A bot looks over the objects around it only before a
  tick it thinks. Firefight's per-Covenant log is a debug flag.
- Objects: a holstered weapon has its full update every fourth tick (its
  weapon update every tick: a holstered plasma weapon picked up at rest
  cooled at a quarter speed); bullets and bolts without a model stay out
  of the cluster partitions; a shot's pellets share one test that keeps
  them inside the level, the shooter left out of it; bodies settle one a
  tick, unseen ones not at all; nothing makes dynamic lights (nothing
  drew them); a kept biped pose keeps its held weapon's pose and doesn't
  put its IK on again; ray and pill tests reject object types they don't
  test by the object's header.
- Effects made of nothing but sounds, particles, decals and lights are not
  made farther from every player than they can be seen or heard. A sound
  started again reuses its file loaded in a stopped voice.
- Drawing: a model's batches alike in a row are one draw; big level
  clusters are tested in groups of 16 batches before their batches; the
  vehicle and death cameras cast 4 bisection rays, not 10; aim assist
  looks the eye's leaf up once and skips rays the PVS rules out.
- The motion sensor steps every tick: with three or four views it stepped
  only when view 0's HUD was recorded, and its scan seldom ran.
- Firefight with two or more players ended as it began (the end-of-game
  camera, one view): Halo ends a game when only one team is alive, and
  since the morning's team fix Firefight's players are all red.
  game_engine_should_end_game leaves Firefight to end its own game.

12 October: the game keeps to real time below 15 frames a second. The
Xbox's main_update_time let a frame run two ticks at most (it never fell
below 15), so on the N64 three or four views, Firefight and bots slowed
the whole game down; HALO_N64 lets a frame run up to 7 (game_time_update's
limit for a local game): real time down to ~4 frames a second, fewer frames
where a tick is dear. With three or four views every biped's pose (the
players' too) is made every other tick, staggered (objects.c; a living
biped's camera is its sight position, not a node's). SLAYER PRO and TEAM
SLAYER PRO: slayer with everyone starting with a pistol (in hand) and an
assault rifle (n64_game.c `n64_game_pro_weapons`, called from
game_engine_postspawn_player_update). Up to 8 bots whatever the players. With 4 to 6 bots each thinks and has
its pose made every other tick, with 7 or 8 every third, staggered
(`n64_bots_update_interval`): between thoughts a bot's last action is held
(stick, aim, a held trigger) without its presses (jump, grenade, melee,
reload, action, swap); its timers, turning and grenade chances count by the
interval, so it plays the same, a little slower to react.

Then the user found bots far slower since the real-time change: a frame
could run 7 ticks, and where a tick costs more than a thirtieth of a
second (many bots) the frame rate sank (35 ms ticks: ~4 frames a second at
90% speed). A frame runs 4 ticks at most now (real time down to 7.5 frames
a second; 6.5 at 86% there). The bots and the Covenant spend less: a path
(the dearest thing an AI does) is found at most every 3 ticks among the
bots and every 2 among the Covenant, kept 5 s and found again when the
target has moved 7 units (3 s, 4); sight every 10 ticks for a bot (6) and
none past 50 units, every 12 for a Covenant (8); a bot looks for weapons
every 45 ticks (20) with two lines of sight at most; with 4 to 6 bots
their pauses between bursts are half as long again, with 7 or 8 twice
(fewer shots in the air: each projectile an object updated every tick);
the Covenant think every third tick with five or more up or three or four
players (every second), turning as fast a tick.

12 October: vehicles' physics every other tick, every fourth with
ANIMATIONS HALF RATE (the user's ask; physics.c physics_update,
n64_vehicle_physics_turn): a vehicle's forces are worked out and its
movement made on its turn only, staggered; the rest of vehicle_update runs
every tick (controls, seats, timers, animations keep time). Each step
covers the ticks since the vehicle's last (at most the interval,
n64_physics_step): the worked-out and control forces are scaled to that
many ticks' impulse, the velocity carries it that far, the turning that
much (both the new and the old physics paths); what other objects pushed it
with meanwhile counts once. Coarser steps: the suspension and contacts are
worked out half or a quarter as often, so vehicles may bounce or settle
differently, most at a quarter; a driver's view moves in those steps.
The first build crashed (the user's screenshot: effect_set_event from
create_slipping_effects): physics_update returned early on the off ticks,
but vehicle_update's mass points are a stack array the step fills, and the
slipping, suspension, crashing and airborne updates (and the Ghost's hover)
read it uninitialised. Now vehicle_update asks n64_vehicle_physics_turn and
leaves out the whole physics block on the off ticks; the crash test takes
the velocity change per tick and the airborne/on-ground counts add the
step's ticks (n64_vehicle_physics_step). With ANIMATIONS HALF RATE the bots
and Firefight's Covenant also think every fourth tick (n64_bots_update_
interval; the bots' pose keeps n64_bots_pose_interval; think_interval, the
turn over four ticks 0.84).

12 October: the settings are kept (the user's ask): the SETTINGS page and
each controller's CONTROLS in the cartridge's EEPROM (the ROM's header now
declares a 4 kbit one: ed64romconfig --savetype eeprom4k, header byte 0x3F
0x1E; ares keeps it in a save file). A 48-byte record (n64_menu.c
settings_pack: "H64S", version 1, each value, a checksum) read when the menu
first runs (settings_load; a missing or damaged one leaves the defaults,
each value range-checked) and written when the SETTINGS or CONTROLS page is
left and when a game starts, only if it changed (settings_save). The game
setup (type, map, score, bots) is not kept. And CHUNKY MODE became 3D
RESOLUTION: STANDARD, MEDIUM (new: the 3D drawn at four fifths of each
view's width, 256 of 320, and widened by a quarter in place, point sampled)
or CHUNKY (half, as before; n64_render_set_chunky takes the level,
chunky_width, stretch_view widens by the ratio, particles squash by
n64_particle_view.chunky_scale).

12 October: Settings ANIMATIONS FULL RATE / HALF RATE (the user's ask).
Half: a parentless biped's, vehicle's, scenery's or device's pose (node
matrices, and a biped's function values) is made on its every other tick
only, staggered, and the existing rules count their turns on a clock that
runs at half speed on those ticks (objects.c n64_pose_clock): what was every
tick is every other, three or four views' every other is every fourth,
unseen AI's every fourth, bots' every second or third every fourth or
sixth. Held weapons and riders still follow their parent every tick;
projectiles and items keep the full rate. n64_half_animation_rate
(n64_menu.c). Then the first-person gun too (the user's ask): its pose's
orientations (keyframes, overlays, sway) are worked out every other frame,
the views taking turns, a new weapon's at once; in between the last ones are
placed at the camera as it is now, so the gun stays in the view's hand
(first_person_weapons.c first_person_weapon_build_node_matrices).
Settings rows are 28 pixels apart now (eight and BACK).

12 October, three of the user's asks (untested here). The HUD is recorded
every sixth frame with three or four views (was fourth), the views' turns
spread over the six (n64_hud_begin). Settings has two rows more: DISPLAY
240P/480I and WIDESCREEN OFF/ANAMORPHIC. 480i in the game
(n64_render_set_480i, try_480i): once the map is in, the 320x240 display is
closed, the model cache emptied (it refills), and 640x480 tried, then
512x480 (stretched to the same 4:3 by the VI), each only if two buffers, the
z-buffer and 448 KB for the models fit (display_fits allocates and frees
them); else 320x240 again and "NOT ENOUGH MEMORY FOR 480I ON THIS MAP" for
five seconds. Shown as both fields per frame (INTERLACE_FULL, two buffers,
as the menu). Memory decides: at level load the small maps leave 2.1-2.4 MB
(Wizard, Chill Out, Prisoner, Hang 'em High, Rat Race, Longest, Carousel),
the middle ones ~1.8 MB, Blood Gulch 1.05-1.1 and Sidewinder 1.3 -- 640x480
needs 1.8 MB of display where 320x240 took 0.6, so in practice 512x480 on
the small maps and 240p on the big ones. The game's 640x480 layout is now
scaled by n64_render_layout_scale_x/_y (views, HUD quads, text, blips; half
at 320x240, to the bit as before), the 3D's aspect by the pixel's shape
(display_pixel_aspect), the far versions' pixel threshold by the lines,
HUD sprites point sampled at the screen's whole multiple (2 at 640x480).
The anamorphic picture: a 16:9 view squeezed into the 4:3 one (the 3D's
aspect a third wider at the same vertical field of view; particles
squeezed across, n64_particle_view.x_scale); the HUD squeezed by 3/4 about
each view's middle (n64_render_hud_squeeze), so it keeps its shape in a
4:3 area in the middle and the game's own screen projections (nav points)
land where the wider 3D puts them; a scope's mask leaves the sides open.
Then the menu too (the user's ask): with WIDESCREEN on, its scene is drawn
wide and its 2D (panels, frames, pictures, text) squeezed by 3/4 about the
screen's middle (n64_menu.c squeeze, squeezed_x, menu_text), the pages'
full-screen backdrops still full width; toggling the setting shows at once.
Text squeezed across is drawn filtered (n64_text_draw_scaled, the HUD's
text too); at 1 it is drawn as before.

12 October, the HUD and whatever else could be found, without runs (the
user tests), from the 8-9 October profiles, the disassembly and a research
pass on the VR4300 and ares (ares charges the CPU for instructions, FPU and
divide latencies and cache misses: a data line 40 cycles, a code line 48;
it does not seem to model the RDP's memory traffic, so the CPU is what
counts). The HUD: each sprite rectangle a quad uploads is kept as a
recording of its own, made after the HUD's recording and called from then
on (rdpq_tex_upload_sub's work on the CPU every quad: 48 of them, freed with
the map); motion sensor blips upload the dot once for all of them and draw
plain scaled rectangles (rdpq_tex_blit's planning per blip); text loads its
atlas a band of 32 rows at a time and draws each glyph from it (a load per
character before) -- the same commands, texels and order. The maths: on
the N64 the game's sin, cos, atan2, acos, pow and exp are single precision
(port/include/halo_math.h: musl's double ones existed for lockstep network
play, which split screen doesn't have; bipeds, vehicles and projectiles
called them every tick); fast_ftol, fast_ftol_C and colour packing round by
the VR4300's conversion (cvt.w.s/cvt.w.d: rint on a double was a library
call); the animations' keyframe floors and the objects' function value
floor and fmods are float ones, to the bit (n64_floorf, n64_fraction,
fmodf); bots and Covenant use square_root. fminf/fmaxf/floorf/ceilf in the
HUD, particles and fog tests are inline (newlib's asked __fpclassifyf).
Teleporter checks (every player, every tick) read only the map's flags of
their type (game_engine.c find_netgame_flags, listed once a map). A
debug flag name at a second address is cached as well (it compared names
on every call). The periodic statistics (every 30, 120 and 240 frames: float
formatting, a heap walk, a scan of the 192 KB stack) print only with
`debug_stats`. Code generation (tools/n64_build.py CODE_FLAGS): -mno-fix4300
(the toolchain's default -mfix4300 put a nop after each of 8,179 floating
point multiplies, for a multiplier bug of the first consoles' CPUs that
ares does not have -- a real early console could get rare wrong products),
no 8-byte padding of loops, jumps and labels; error(), display_assert and
halt_and_catch_fire are cold. 43 KB less code (1.30 MB). Tried and left
out: libdragon with NDEBUG (it also takes out its crash screen and debug
channel) and without its pattern-initialised locals (two instructions in
the texture loader).

12 October, the bipeds' movement physics, again without runs (about 1 ms
a biped a tick, measured 9 October: one collision_move_pill each, which
gathers the level's geometry around the pill -- a walk down the collision
BSP, every nearby surface's edges -- then runs the pill's move against the
features). Each biped keeps the level around it: a list of the vertices,
edges and surfaces (and their clusters) of a sphere 0.25 units wider than
its pill's, and while the sphere it needs stays inside, the features come
from the list -- vertices and edges by the walk's own sphere tests,
surfaces by bounding spheres, objects gathered fresh from the kept clusters
-- so a running biped walks the BSP about one tick in four and a standing
one not at all (collisions.c `n64_pill_features_in_sphere`; 12 lists, 23
KB; dropped with the map, a BSP switch or a broken surface; where the
level is too busy for a list the margin halves, down to 0.1, then the walk
for a second; `debug_no_pill_cache` turns it off). The walk itself
(collision_bsp.c): its lists of vertices, edges and surfaces found an entry
by reading the whole list (a few thousand compares for a pill), now a
hash; a surface reached again from another leaf is not walked again (it
lists nothing new); the lists come out the same. The move: a prism facing
away from the move is passed over before its test, whose hit would have
been dropped (collision_features.c). The same features but for their
order, which only decides between two at exactly the same distance.
Unmeasured.

12 October, an optimisation round without runs (the user tests the
builds), from the 9 October measurements: idle objects -- an item lying at
rest, an empty vehicle at rest, scenery that does not animate -- are
updated every fourth tick (objects.c `n64_object_idle`; on Blood Gulch they
were ~4 ms of a 21 ms 4-player tick: 15 weapons 1.9, 19 equipment 0.8, 45
scenery 1.8, 2 vehicles 1.2; pickups are the players' side, item physics
waits for whatever clears the at-rest flag); a bot no view drew (or far
from every player) has its pose and function values made every other
tick, as the Covenant; the object header lookups are inline (objects.h:
datum_get was 6-7% of the processor, mostly object lookups); sine, cosine,
atan2 and acos are Cephes' single precision routines (real_math.c; newlib's
sinf reduced every angle past pi/4 through __ieee754_rem_pio2f; within
3e-7 of libm's). +7 KB of code. Next, with measurements: the bipeds'
movement physics (collision_move_pill, ~1.3 ms a biped a tick, a quarter
of the tick) and the HUD's recordings (5-8 ms a frame with 2-4 views).

12 October: bots in multiplayer (`port/n64/game/n64_bots.c`; the setup's
BOTS row: left/right how many, A their skill; players and bots at most 8).
A bot is a player of the game like the ones on the controllers --
`player_new` on a machine of its own (a machine holds four), spawned by the
game engine in the player biped, scored, respawned, on a team -- whose
action (stick, aim, buttons) comes from here: `update_client_dequeue`
(HALO_N64) hands each tick's actions to `n64_bots_actions`, and
`players_update_before_game` applies them as it does a controller's, so the
action button picks weapons up, swaps them and gets out of vehicles, and
the rules are the players' own. The fighting is the Firefight Covenant's:
the nearest enemy (another team's player in a team game), Halo's paths
while out of sight, the weapon's range and strafing in sight, bursts (held
for automatic weapons, pressed shot by shot for the rest, explosives never
up close), aim error by skill, grenades, melee, unsticking; a better weapon
lying near is picked up when no fight is in sight; reload and swap when
empty. No shot without a clear line (teammates block it). Objectives (flag,
hill, ball, race) are not played: bots fight. Team games now keep the team
each player chose (the menu's Z): the game engine dealt teams out in turn
(`game_engine_player_added`, HALO_N64). Flags: `debug_bots=<n>`,
`debug_bot_skill=<0-3>`, `debug_game_type=<n>`. Built, not tested by me
(the user tests the builds).

11 October: the menu runs at 640x480 interlaced, the game at 320x240 as
before. `n64_render_set_menu_display` (`n64_render.c`) closes libdragon's
display and opens the other: the menu's is two 640x480 16-bit buffers shown
as both fields (`INTERLACE_FULL`) and a 640x480 z-buffer (1.8 MB), the
game's three 320x240 buffers; while the menu runs a block of the game
buffers' size holds their place, so a game's heap is laid out as before.
`n64_menu_run` switches on entry and, once a game is chosen, back to
320x240, where it draws the loading screen once more (shown while the map
loads). After a game, `main_menu_load` (`source/main/main.c`, HALO_N64)
unloads the old map before the menu, not after it, and frees its image
(`n64_game_free_map`): the menu's display needs the memory, and the next
game reads its map again. Every screen is laid out on 640x480 with Halo's
fonts and pictures at their own size, as on the Xbox's menus (text half as
big against the screen as before), inside a ~5% safe area, lines two
pixels thick (a one-pixel line flickers on an interlaced television); the
logo is exported 560 pixels wide (RGBA32), the maps' pictures at 256x128
and the game types' at 192x96 (`tools/n64/ui.py` PICTURES); one map
picture and one game type picture are kept loaded at a time. CONTROLS and
SETTINGS rows are a name on the left and the value on the right. Heap in a
game (one player, Battle Creek): 1845 -> 1843 KB after the map, 1626 ->
1623 KB after the level. Flag `debug_game_ticks=<n>`: a game ends after n
ticks (testing the way back to the menu).

11 October, memory and the CPU (built, not run here: the user tests):

- The heap has ~0.8 MB more in a game. Halo's game state was the 1 MB
  ceiling the port began with (`HALO_PORT_GAME_STATE_CPU_SIZE`), of which
  the N64's pools took ~640 KB; when the first map locks it, the buffer is
  shrunk in place to what was allocated (`n64_game_state_trim`,
  `port/n64/game/n64_game.c`; the log says "n64: game state N KB of 1024 KB
  used, M KB given back", and an allocation after the lock stops the game
  with a message rather than overrunning). The pools of what the N64 never
  makes are tokens: decals (2048, 112 KB -- none are made now,
  `decals_enabled`: nothing drew them, and every bullet impact cast a ray
  and clipped a decal against the level's surfaces), glows (512 particles,
  50 KB), Halo's own particles, particle systems and contrails, the other
  widgets (flags, antennas, light volumes, lightning): ~404 KB used, ~620 KB
  given back (counted from the allocation calls in the ELF). The program
  image is 134 KB smaller: the render globals' 128 rendered clusters (one
  now: the Xbox renderer's visibility pass filled them, 52 KB), the
  profiler's 150 tick timers in each of its nine frames (eight, 32 KB), the
  decal clipping buffer (30 KB), and the code (below). The game runs on
  libdragon's own 64 KB main stack made 192 KB deep by lowering the heap's
  top under it (`sbrk_top`, as the display does for the Z buffer, which
  stays in the last megabyte): 128 KB of heap instead of a 192 KB stack of
  its own (`port/n64/src/n64_main.c`). Firefight's heap low point (~90 KB)
  was under the model cache's margin (96 KB): a model load there first
  dropped others and waited for the RSP to finish with them.
- Small data: the game and the platform layer are compiled with `-G8`
  (port.json `small_data`; libdragon's own default): globals of up to 8
  bytes in `.sdata`/`.sbss`, read from `$gp` in one instruction instead of
  `lui` and a load. 2.3% fewer instructions in the program (306,788 ->
  299,715; `lui` 13,446 -> 8,824), 28 KB less code; in ares an instruction
  is a cycle and an instruction-cache line refill 48.
- A view's object draws are sorted by a merge sort written out (newlib's
  `qsort` called its comparison through a pointer and swapped two-byte
  entries a byte at a time, twice a view), to the same order (checked
  against a stable reference sort on the host).
- The "free half megabyte" (Kaze Emanuar, December 2024) is RDRAM's ninth
  bits: 0.5 MB per 4 MB that only the RDP and VI use (coverage, the Z
  buffer's slopes). The CPU reaches them only in the MIPS interface's EBus
  test mode, uncached, four bits per 32-bit word, and any ordinary write to
  a byte resets its ninth bit; ares v148 (the user's) does not emulate that
  access at all (its hidden-bit support came in July 2026), so data kept
  there would read back as garbage. Not used; the game state above is the
  half megabyte this ROM had idle.
- `tools/n64_build.py`: `game_optimisation` (the game's own level, e.g.
  `-Os` -- not used: an earlier -Os build crashed, untested since),
  `small_data`, and `source_flags` patterns (`source/physics/*.c`). GCC
  keeps each function's own -O level through LTO.
11 October, Sidewinder ("completely bugged, horrible artifacting and
missing models"), found from the converter's data:

- Its snow pines' needles were solid cards, as were Blood Gulch's shrubs,
  ferns and broadleaf plants: Halo's model shaders test the base map's
  alpha (at 0x7F) unless marked "not alpha tested", and blend alpha-blended
  decals by it. The converter ignored both, and mksprite's CI4 quantizer
  drops alpha anyway. Such textures now keep a transparent palette entry of
  their own (`tools/n64/level.py` cutout_palette; split_palette for the
  colour-change ones, as the needles are), their batches carry
  MATERIAL_ALPHA_TEST and the renderer draws them cut out at half alpha
  (MODEL_MODE_CUTOUT). The weapons' decals (rocket launcher, sniper rifle,
  shotgun, frag grenade, flamethrower) and the ammo boxes are cut out too.
  Far versions keep cut-out parts textured and leave decals out; one with
  cut-out parts no lighter than the near version is dropped (the pines are
  cards the simplifier cannot merge: 15 KB a pine, not 30).
- Holes in the ground, cliffs and base walls: a surface several BSP
  clusters list (it crosses between them) went to the first of them, and
  Sidewinder's potentially visible sets are tight (a cluster sees 7-17 of
  its 35): from where another of them was visible and the first was not,
  the surface was not drawn (258 surfaces; Blood Gulch 189). level.py
  surface_homes gives it to one of them that every eye seeing any of them
  sees too, else to a group drawn when any of them is visible: the level
  file (version 4) lists each cluster's owners. Clusters: Sidewinder 35 ->
  43, Battle Creek 29 -> 48, Blood Gulch 30 -> 37 (a few more batches).
- Objects were drawn by their own cluster alone: a player, vehicle or tree
  near a portal vanished from places that see only the cluster beside it.
  Now any cluster the object's sphere reaches (Halo's cluster partitions,
  object_get_first_cluster) in the eye's set draws it
  (`port/n64/game/n64_render_game.c`).
- The teleporters' energy (one emitted colour on a grey mask) was an opaque
  green slab: translucent now (MATERIAL_BLEND, MODEL_MODE_BLEND at
  GLOW_ALPHA, no depth written).
- Smeared trims: a level batch's texture coordinates started at its lowest
  whole repeat, and a lone 1,229-texel trim triangle passed s10.5's 1,024
  (clamped). Level and model batches are centred on 0 now, and a model
  part spanning more than s10.5 holds is batched within 1,792 texels
  (Blood Gulch's trees: 21 clamped vertices -> 4). Damnation, Boarding
  Action and Hang 'em High still have single level triangles too long for
  s10.5 (63, 57 and 6; were 107, 180 and 52): they would need splitting.

9 October, afternoon (on the user's Windows PC, in WSL):

- Water (Battle Creek's creek, Halo's `swat`): one flat colour, blended
  (`MATERIAL_WATER`, `tools/n64/level.py` water_colour; the renderer's
  `WATER_ALPHA`): untextured, its vertices the shader's perpendicular and
  parallel tints' mean x0.7. Before, its base map's ~0.2 alpha was lost in
  CI4's one-bit palette alpha and, with no lightmap and no light of its own,
  the surface drew opaque black over the creek bed -- and cost ~6 ms of
  draw in view of it.
- The HUD's black pixels: its bitmaps were halved with Lanczos (its
  undershoot, divided by a small alpha when unpremultiplied, left dark
  texels along every thin outline), their transparent texels black
  (bilinear filtering mixed them in), every quad filtered at 1:1 (half a
  texel of blur), and meters' edge texels darkened by their coverage, opaque.
  Now `tools/n64/hud.py` halves by box filter and bleeds the edges' colour
  into the transparent texels; quads at their sprite's size are point
  sampled; meter texels of at least half the meter's own strongest opacity
  are drawn at least three quarters as bright, the rest cut out.
- Settings: HUD INSET (0-20 pixels, by 4: Halo's window bounds shrink by it
  while the HUD lays out -- corners, messages, scores, nav points; flag
  `debug_hud_inset=<pixels>`) and FPS COUNTER (off unless turned on; a
  `debug_map` game still shows it).
- CONTROLS (the title's new entry): per controller, the scheme, crouch held
  or toggled (a jump stands back up) and look inverted
  (`n64_controls`, n64.h; `xdk_input.c`).
- Aim assist stronger (HALO_N64): the weapons' autoaim and magnetism cones
  x1.75, their reach x1.25 (`source/game/aim_assist.c`); magnetism friction
  0.6 -> 0.75 and adhesion 0.7 -> 0.95 (`source/game/player_control.c`).

9 October: particles again, simply (`port/n64/src/n64_particles.c`): what
effects make -- muzzle flashes, sparks, dust, blood, smoke, explosions --
as a pool of 128 soft glows in each particle's colour, flying straight
(gravity and drag) and fading out within a third of a second (a tenth on
your own gun; anything Halo meant to linger -- smoke, debris -- is left
out, it hung in the air), drawn as
z-tested rectangles facing the camera with the depth
tiny3d gives its triangles; first-person ones (a muzzle flash on your own
gun) stay in the camera's space and are drawn after the weapon.
`tools/n64/effects.py` writes each map's effect particle lists as compact
emitter records on the cartridge (`fx/<map>.fx`, ~160 KB; read when an
effect plays) with a 32-cell 16x16 I4 atlas of the particles' pictures and
each cell's colour; `source/effects/effects.c` (HALO_N64) counts and places
them as Halo did, but one particle each from an event's two largest
emitters, drawn half again as large (up to 20 pixels a half): fewer,
larger. A budget (~300 new a second, half with 3-4 views), looping effects
thinned; Settings turns them off. The
`part`/`pctl`/`cont`/`ant!`/`flag`/`glw!` tag groups are no longer kept
(~50 KB of RAM). Also: the 1- and 3-4-player views see Halo's full 70
degrees (the Xbox narrowed every view by 0.85 for TV overscan; the wide
2-player views are unchanged), and Firefight takes a fallen Covenant's
body away five seconds later.

Level textures from the larger original images (`tools/n64/level.py`), on
every map. A texture without colour of its own (`needs_colour`: mean
saturation under 38, its mean colour within 25 of grey -- the Human and
Forerunner metal, Sidewinder's snow cliffs) is greyscale (`grey_texture`):
I4 (IA4 cut out) with no palette fills all 4 KB of TMEM, 8192 texels --
128x64 or 64x128, whichever keeps more of the picture -- against a colour
texture's 64x64, its greys stretched to the full sixteen, the stretch undone
on the vertices and Halo's doubling of texture x light in a second combiner
cycle (in the texture it turned bright textures white, on the vertices
bright light dark). The Covenant's purples and blues, tinted metal, rock and
earth keep their colour. Natural terrain -- an environment shader with
detail maps whose base map spans 40 units or more, Blood Gulch's, Battle
Creek's, Sidewinder's ground (`terrain_materials`) -- has the base map's
colour on its vertices (sampled 64 a side, edges split where it changes)
and Halo's own detail map as the texture: greyscale 64x64 with mipmaps
(they fade it to grey with distance), drawn light x (0.5 + detail), the
map Halo's blend picks by the base map's alpha (sand or grass) chosen per
triangle. Batches of these may span 832 texels.

The level's triangles are tiny3d strips now (`strip_chunks`, read by DMA
into the vertex cache's free end: batches are 64 vertices), not recorded
rspq blocks (8 bytes a triangle, and each block's chunks): Sidewinder's
level cost 590 KB of heap and the game ran out of memory looking across the
map; ~340 KB now. Heap after the level: Sidewinder 699 -> 918 KB, Damnation
1084 -> 1486, Blood Gulch 1096 -> 1223.

Rock, earth, snow and wood (Halo's material types; `overlay_material`) with
a detail map have it drawn over them in a second pass: one pass cannot
take a colour texture, a detail texture and the vertices' light (three
products, two combiner cycles). The overlay is the same batches (the same
culling) compared as decals, its mipmapped I4 texel darkening the
framebuffer (the RDP's blender wraps brighter); the material's own pass is
brightened by the overlay's mean (0.88: at 0.75 bright rock saturated and
went grey). With fog it fades away: the shade's alpha is the fog's
visibility, 1 near (rdpq's fog blends IN by it). Not in the lighter level
of 3-4 player games.

The black slabs on many maps were Halo's additive light volumes (green
lights, "black lights", cone and space lights: black textures, invisible
added) drawn blended; glass was drawn with its dark reflection cube. The
N64 cannot add (the blender wraps), so additive transparent level shaders
and glass are left out (`dropped_shader`), the light cones with them; only
alpha-blended ones (Damnation's waterfall) and water are drawn.

Settings: VIEW MODEL LOW / MEDIUM / HIGH -- the first-person weapons and
arms at their triangle budget, 1.25 or 2 times it (`levels/<map>-fp1.mdl`,
`-fp2`, made beside the plain set; `n64_render_set_view_model_quality`,
flag `debug_view_model=<0-2>`).

Firefight: a jackal cost ~1 ms of a tick more than a grunt (its longer
skeleton and its shield's function values). A Covenant no view drew in the
last frames (or far from every player) has its pose and function values
made every other tick. The HUD's line of sight to a teammate's nav point is
tested again every six ticks, not every recording; with two views each
view's HUD is recorded every third frame. Levels draw a cluster wholly in
view and in the fog's reach without a test per batch. The rspq buffer is
4096 words (with the strips 2048 kept the CPU waiting on the RSP).
Flags: `debug_firefight_kind=<0-2>` (every Covenant a grunt, jackal or
elite), `debug_firefight_wave=<n>`, `debug_no_overlay`,
`debug_overlay_alpha` (the overlay's fog alpha as grey). The emulated
float exceptions are counted in the render statistics (~15 a frame).

A build dropped only debug flags it knew by name, so new ones lingered in
later builds (a benchmark ran at wave 8): every unrequested file at the
cartridge's root is removed now.

Builds are memory-capped: thirteen map conversions (~800 MB each) beside
a 16-job LTO link froze a 15 GB machine. Map conversions run three at a
time (a ninja pool), the link with four jobs, and `devtools/build.sh` runs
ninja inside `systemd-run --user --scope -p MemoryMax=9G` (the test
scripts cap ares at 4 GB): call it, not ninja.

8 October, a deep optimisation round (`devtools/bench-set.sh`: eight
scenes, scripted players; ares, fps before -> after):

| scene | 1 player | 2 players | 4 players |
|---|---|---|---|
| Wizard | 29.9 -> 30.0 | 26.2 -> 29.2 | 10.7 -> 18.3 |
| Blood Gulch | 29.8 -> 29.9 | 16.6 -> 26.9 | 8.6 -> 14.0 |
| Firefight, Blood Gulch | 23.4 -> 25.2 | | 5.9 -> 8.4 |

What did it, largest first: the debug flag cache held 16 names and the
rest opened a cartridge file on every call, one of them per object per
view; the RSP command queue's buffers at 2048 words (libdragon patched:
the CPU waited for the RSP mid-frame, now it runs the next ticks while
the RSP draws); link-time optimisation of the game; single precision
square root and trigonometry, fmod(x, 1) as an exact float fraction,
matrix4x3_multiply written out; parked vehicles keep their node matrices,
far Covenant pose every other tick, swaying plants too; the N64 makes no
particles, particle systems, contrails or widgets (nothing draws them;
their point physics cast ~1,500 rays a second in Firefight); the 3-4
player models' first-person weapons from one 64-texel atlas; the unit and
biped vector diagnostics off; HUD quads without rdpq_tex_blit where their
rectangle fits TMEM; tag block element access inline; the drawable
objects gathered once a frame for all views. At 4 players the game's
ticks are the limit now (a biped's movement, biped_update_physics, is
~1 ms of its ~3 ms a tick); Firefight with four players still runs below
real time. -Os and -O3 do not fit: the bigger code leaves too little
heap, -Os crashed.

8 October, the game's sounds: weapons (fire, reload, ready, charge,
overheat), impacts and explosions, footsteps, vehicles (their engines'
loops follow the vehicle's speed), the shields' and health's HUD sounds,
pickups, the announcer, the players' and the Covenant's pain and death
cries, and the Covenant's lines in Firefight (spotting a player, throwing
a grenade, taunts, melee, a player killed, a grunt panicking when its
elite falls). Halo's sound code stays left out: the calls the game makes
into it are `port/n64/game/n64_sound_game.c`'s, after Halo's sound manager
(random permutation not played lately, pitch and gain from the scale,
pitch ranges, skip fractions; the nearest player hears a sound, full
within its minimum distance, then minimum / distance, nothing past its
maximum; panned to the camera's left or right; a class's limits of the
same sound at once and on one object). Sound tags are kept as records of
the N64's own (`tools/n64/sounds.py`; 27 KB for Blood Gulch), the
environment's (ambience, devices, music) left out; each choosable
permutation is decoded from Xbox ADPCM, made mono 22 kHz VADPCM without
Huffman packing (that was undone by the CPU: a quarter of it) and packed
with every map's into one bank, `snd/sounds.bank` (`tools/n64/
soundbank.py`, 12 MB, 1005 sounds; a map's `snd/<map>.ofs` says where its
sounds are), streamed from the cartridge on 12 voices
(`port/n64/src/n64_sound.c`; a new sound takes a free voice or the
cheapest of no higher priority). Firefight's Covenant bring their
dialogue from a30 (`merge.py`: the vocalizations Firefight plays, three
lines each at most; not their animations' foley). The mixer is fed between
ticks and views as well as at the frame's end (150 ms of audio queued).
ROM 57 MB. In ares sound costs ~8% of the CPU (Blood Gulch Firefight,
one player); the heap's low point there is ~90 KB (was ~118).

8 October, sound starts: the main menu plays Halo's title music
(`tools/n64/music.py`: ui.map's title1 looping sound, its chains of Xbox
ADPCM permutations decoded -- 64 samples a 36-byte block, as
`port/linux/src/dsound_sdl.c`; ffmpeg's IMA WAV decoder adds a 65th --
resampled to 22 kHz and compressed to VADPCM wav64 by audioconv64, 5 MB;
`port/n64/src/n64_sound.c`: libdragon's audio and mixer, the start once
then a random loop version after another, streamed from the cartridge;
the mixer fed at every frame's end). Halo's `profile_dump` is renamed on
the N64 (libdragon's audio brings its own).

8 October, Firefight (`port/n64/game/n64_firefight.c`): the title's
FIREFIGHT entry, 1-4 players, a map and a difficulty, against waves of
the campaign's grunts, jackals and elites (imported into every
multiplayer map from a30 by `tools/n64/merge.py`, at their lowest level
of detail, their bitmaps read from a30's file). Their AI is the N64's
own, through `unit_control()`, thinking at 15 Hz (half of them each
tick); they find their way with Halo's own pathfinding
(`source/ai/path*.c`, one search a tick at most, obstacle avoidance off:
it needs the AI's object records). Units must be kept active
(`object_set_automatic_deactivation`) and actively controlled
(`unit_set_actively_controlled`), or Halo freezes them out of sight and
resets their throttles. Shared lives, waves of five a set, results on
the menu. ares: Wizard ~28 fps with one player, Blood Gulch ~21, Wizard
four players ~9 (each Covenant biped costs ~3.4 ms of a tick, like a
player).

8 October, performance: the views see 55 world units (one player), 45
(two) or 32 (three or four) into fog of the map's own colour (its sky's
outdoor fog), nothing wholly past it (left out by distance); three or
four players get lighter levels
(`<map>-low.lvl`, no lightmap splitting) and models (`<map>-low.mdl`: the
objects at half their triangles, first-person views at 350); the level's
visible batches are drawn a material at a time and the objects' batches
sorted by mode and texture (switching between rdpq's and tiny3d's RSP code
was costly); each level material's mode and texture are recorded once (the
CPU worked them out every change, ~7 ms a frame with four views); objects
whose node matrices cannot have changed keep them (scenery too: half of
Blood Gulch's tick); with three or four views each view's HUD code runs
every fourth frame. In ares: Wizard 30 / 27 / 11 fps with 1 / 2 / 4
players, Blood Gulch 30 / 18 / 9 (were 30 / 19 / 8 and 27 / 12 / 6). Four
players also crashed in the motion sensor (a decompiled array sized for
two players), fixed.

Distant terrain flashing in and out (worse on big maps) was a race: the
viewports were tiny3d's unbuffered kind, one copy of the camera and
projection matrices overwritten by every attach, and once the CPU ran
ahead of the RSP the world's later batches and objects were drawn with the
first-person weapon's (16-unit far plane). They are buffered now (two
attaches a frame for each frame in flight). The frustum's far plane is
also made from the eye and its direction: tiny3d's, the difference of two
projection rows equal to four digits, moved about in floats. Measuring:
`debug_spin_period=<ticks>`, `debug_far`, `debug_no_pvs`,
`debug_fog_test=<1-5>`.

8 October: the menu and all 13 multiplayer maps (Battle Creek, Sidewinder,
Damnation, Rat Race, Prisoner, Hang 'em High, Chill Out, Derelict, Boarding
Action, Blood Gulch, Wizard, Chiron TL-34, Longest) in Slayer, Team Slayer,
CTF, King of the Hill, Team King, Oddball, Team Oddball, Race and Team
Race; 10-25 fps in ares depending on the map and the view. Chunky mode
draws each view's 3D at half width and doubles its pixels in place before
the HUD (the RDP's fill halves; ares hardly charges for fill, so there it
looks chunkier more than it runs faster).

Wizard, 2 players: level, players, weapons, first-person view, Halo's own
HUD (shields, health, ammo, motion sensor, crosshairs, messages). 13-20 fps
in ares; a game tick costs ~16 ms. The HUD's own code costs ~7 ms a view
when it runs (every other frame per view). Text uses libdragon's debug font,
not Halo's.
