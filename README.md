# Halo 64: Halo CE multiplayer on the Nintendo 64

![The title screen](port/n64/screenshots/title.png)

Halo: Combat Evolved's multiplayer on a Nintendo 64 with the Expansion Pak,
split screen for up to four players, with bots and a Firefight mode. It is
Halo's own game code (the decompiled source of the [halo-ce-universal](https://github.com/cybersecurity/halo-ce-universal) project:
objects, physics, collision, weapons, game types, the HUD, first-person
weapons, Halo's pathfinding) compiled for the N64's VR4300, with a new
renderer, menu, HUD drawing and sound on [libdragon](https://github.com/DragonMinded/libdragon)
and [tiny3d](https://github.com/HailToDodongo/tiny3d), and the maps
converted from the Xbox game's files.

> **You need your own copy of the Xbox game.** The build converts its
> maps; nothing from the retail game is in this repository. A ROM you build
> contains data converted from the game: keep it to yourself.

[`port/n64/HISTORY.md`](port/n64/HISTORY.md) is the development log (what
changed when, and why) and [`port/n64/NOTES.md`](port/n64/NOTES.md) the
working notebook.

## Screenshots

| | |
|---|---|
| ![Blood Gulch with seven bots](port/n64/screenshots/bloodgulch-bots.png) | ![Battle Creek, four players](port/n64/screenshots/beavercreek-4p.png) |
| Blood Gulch, one player and seven bots | Battle Creek, four-player split screen |
| ![Hang 'em High, two players](port/n64/screenshots/hangemhigh-2p.png) | ![Firefight on Blood Gulch](port/n64/screenshots/firefight.png) |
| Hang 'em High, two players | Firefight: the Covenant in waves on Blood Gulch |

(Taken in the ares emulator.)

## What's in it

- **All 13 multiplayer maps**: Battle Creek, Sidewinder, Damnation, Rat
  Race, Prisoner, Hang 'em High, Chill Out, Derelict, Boarding Action,
  Blood Gulch, Wizard, Chiron TL-34 and Longest, with their vehicles,
  weapons, teleporters and water.
- **1 to 4 players** in split screen, each on their own controller, each
  joining a team or playing free for all.
- **Game types**: Slayer, Team Slayer, Slayer Pro and Team Slayer Pro
  (everyone starts with a pistol and an assault rifle), Capture the Flag,
  King of the Hill, Oddball and Race (each also as a team game), with the
  score to win chosen in the menu.
- **Bots**: up to 15 AI players at four skill levels (easy to legendary),
  as many as fit beside the players in Halo's 16 (8 are slow; from 9 the
  menu warns that your console will burn).
  They fight, pick up better weapons, find their way with Halo's own
  pathfinding and play on teams. Each game they take names at random from
  a list of about 300 Mario, Zelda, GoldenEye and Rare N64 characters.
- **A pause menu** (START): the game stops and a scoreboard shows every
  player and bot (up to 12) with score, kills and deaths, and a button
  back to the main menu.
- **Firefight**: Grunts, Jackals and Elites attack in waves on the
  multiplayer maps; 1 to 4 players, shared lives, four difficulties.
- **Halo's HUD** (shields, health, ammunition, motion sensor, messages,
  scores), Halo's weapon and vehicle sounds, the main menu's music, and the
  N64's own explosions and particles.
- **A main menu at 640x480** (interlaced) over the scene behind Halo's own
  title, the ring in space, with the HALO 64 logo.
- **Controls for each player**: six schemes (standard, bumper jumper,
  GoldenEye, north, Golden Style, D-pad move), toggle or hold crouch,
  inverted look, fire and grenade swapped, and separate look speeds for the
  stick and the C buttons.
- **Rumble Pak**: Halo's own rumble (shots, hits, explosions, vehicles)
  on the Rumble Pak, each player's on or off.
- **Settings** for the picture and speed (below). Settings and controls are
  saved on the cartridge (EEPROM).
- **The ground in colour**: the natural ground's colour map in tiles of
  its own, read from the cartridge as you come near (a megatexture: the
  grass, dirt and paths of Halo's maps), and Blood Gulch's blue sky.
- **A campaign cartridge** (`halo-campaign.z64`, a ROM of its own): the
  level "Halo" with its Covenant driven by the N64's simplified AI
  (Firefight's; no Marines), squads and waves placed as you come near and
  put away when you have gone far on, checkpoints, four difficulties, a
  warthog by the Marine base, and lighter scenery. No cutscenes or scripts
  yet, and the level's second half (its other structure BSP) is not on it
  yet.
- **Online play** (an online cartridge, `halo-online.z64`; in progress):
  join ChupathingyCE's and OpenCE's games (the Link follows ChupathingyCE's
  main: 0.9.0-nightly.48; the list says whose each game is) -- the
  internet's and the local network's -- through a computer beside the N64
  running [Halo 64 Link](https://github.com/JackTulli/halo64-link), wired
  by a SummerCart64's USB port (or, with no flashcart, a patched ares'
  emulated one). The N64 plays its own player at once and the Link, which
  plays the real game, corrects it. Below: "The online cartridge".

## Building

### The easy way: Halo 64 ROM Builder (Windows)

`Halo64RomBuilder.exe` makes the ROMs without any of the tools below: drop
your Halo: Combat Evolved **Xbox** disc image (`.iso`, trimmed or whole) or
its `maps` folder on its window, tick the cartridges (multiplayer and the
campaign's "Halo"), choose where they go and press **Build ROMs**. It
converts your maps on your PC (a first build takes a while: every sound is
converted once, then kept for the next) and writes `halo-n64.z64` and
`halo-campaign.z64`. Its **Online** box makes the online cartridge,
`halo-online.z64`, and a `Halo64Online` folder beside it with everything a
PC needs to play online through a SummerCart64 ("The online cartridge"
below). It needs about 3 GB of free memory and 2 GB of disk, most of it for
its work folder (`%LOCALAPPDATA%\Halo64RomBuilder`); the PC maps, map packs
and Custom Edition maps need more. If the disk may be too full, it says so
before the build, with what each cartridge takes, and you decide. If the
earlier ROM is open in an emulator when a build ends, the new one is saved
beside it, for example as `halo-n64 (2).z64`, and the builder tells you
(**Maps on the SD card** stops instead, and says why). No
pictures, sounds, models or maps of Halo come with it: it carries the game's
program, built from this repository, and the tools that turn your maps into
the cartridge's files. It can also carry sight tables: numbers calculated
from the game's maps, which say what part of a level can be seen from where
(`tools/n64/level_sight.py`).

**Nightly builds.** The [releases](https://github.com/JackTulli/halo-64/releases)
page also has pre-releases such as `v0.9.0-nightly.20261228`: the same builder
with the newest changes of `main`, made automatically at night and not played
by anyone yet. Each says what is new in it. The release marked **Latest** is
the stable one, and your saved settings work in both. The rules:
[`port/n64/docs/RELEASING.md`](port/n64/docs/RELEASING.md).

**Custom Edition maps.** Tick **Custom Edition maps** and add Halo Custom
Edition multiplayer maps: their `.map` files, or the `.zip` files maps
sites give them in (or drag them onto the window). They go on a cartridge
of their own, `halo-custom-edition.z64`, up to 24 of them, with the same
menu, game types, bots and Firefight as the multiplayer cartridge. Each map
is first made an Xbox map (`tools/n64/ce_prepare.py`, with Invader's tools:
`tools/n64/invader_lite`): the tags it shares with Custom Edition's
`bitmaps.map`, `sounds.map` and `loc.map` come from your Xbox maps, so the
Xbox disc is still needed. What only Custom Edition has is stood in for:
the rocket warthog and the PC weapons take the nearest Xbox textures and
sounds, other missing pictures are white and other missing sounds silent.
With your Halo PC data (the PC panel, `--pc-source`), the shared pictures
that no Xbox map has come from it instead.
Maps their authors protected against being taken apart can't be converted,
and the builder says so. Big maps fill the cartridge quickly: the builder
stops if the ROM would pass 64 MB.

**The PC maps.** Tick **PC Expansion** and choose your installed Halo PC's
`MAPS` folder: "The PC maps cartridge" below.

**One ROM with every map.** Tick **Maps on the SD card**: "Maps on the SD
card" below.

**Straight to your SD card.** Step 3 of the window saves the ROMs **On this
computer**, **On an SD card**, or both. For the card, choose it in the list
(or its top folder, if the list does not show it) and, if you like, the
folders on it for the ROMs (`ROMs/Ports`, say) and for the maps' files. The
builder copies each file under another name, reads it back from the card and
compares it, and only then gives it its name: until then the earlier ROM and
its maps stay as they are. If the copy fails, the finished ROMs are kept
until you copy or save them. Before the build it lists the old, damaged and
unfinished map files on the card and asks before it deletes one. It never
touches a file that is not Halo 64's, and it never replaces or deletes a map
file that another ROM on the card needs: the new files then get a second maps
folder (`HALO64-2`), where the new ROM looks, while the older ROM keeps
`HALO64`, so leave both on the card. **Check card...** does the same without
a build. When it is done, eject the card before you take it out.

How it is made: `tools/n64/rombuilder.py` runs the same conversions as the
ninja build below with each cartridge's prebuilt program (the build's
`halo.elf.stripped` and `halo.elf.sym`), `tools/n64/xiso.py` reads the disc
image, `tools/n64/rombuilder_gui.py` is the window, `tools/n64/
build_windows_tools.sh` builds libdragon's mksprite, audioconv64, mkdfs,
n64tool and ed64romconfig, and this repository's `horizon` (it simplifies a
level for the distance), for Windows (MinGW-w64, in WSL or on Linux) and
`tools/n64/package_rombuilder.py`, run with a Windows Python that has
`pillow tkinterdnd2 sv-ttk pyinstaller`, packages it all with PyInstaller.
The Custom Edition and PC Expansion cartridges' programs are `ninja -f
build/n64/build.ninja custom pc-expansion map-packs` (not built by default;
`pc-expansion` after `tools/n64_build.py --programs-only`; `map-packs` is the
one for maps on an SD card) and the Windows tools of the first two
come from `tools/n64/invader_lite/build.sh <Invader's source> <build folder>
windows` (packaged with `--custom-elf build/n64/custom --pc-expansion-elf
build/n64/pc-expansion --map-packs-elf build/n64/map-packs --ce-tools <the
tools' folder>`).
From the repository the builder makes them too: `python3 -m
tools.n64.rombuilder <Xbox maps> -o <folder> --custom-edition <maps or
zips> --ce-tools <invader-lite's build, with ogg2wav or ffmpeg>`.
On Linux the builder runs from the repository too:
`python3 -m tools.n64.rombuilder <disc image or maps folder> -o <folder>`.

### The ROM Builder on macOS and Linux

The same builder runs from this repository on a Mac or a Linux PC, with the
release's prebuilt game programs: the same game code as the Windows
builder's. It needs no N64 toolchain: it builds the few tools it runs from
their sources (libdragon's, and invader-lite for the PC maps and Custom
Edition maps),
without fused multiply-add, so that arm64 (Apple silicon) and x86-64
machines make the same ROMs from the same disc (on the systems tested).

| | What you need |
|---|---|
| macOS | the command line developer tools (`xcode-select --install`: git, make, a C and C++ compiler) and Python 3.12 or later with Pillow (the `python3` that comes with macOS is too old; Homebrew's refuses `pip install`, so use a venv: `python3 -m venv ~/halo-64-venv && ~/halo-64-venv/bin/pip install pillow`, then run the command below with `~/halo-64-venv/bin/python3`) |
| Linux | Python 3.12 or later (Ubuntu 24.04's): `sudo apt install build-essential git python3-pil` |
| PC maps or Custom Edition maps | macOS: also `~/halo-64-venv/bin/pip install cmake ninja`; Linux: also `sudo apt install cmake ninja-build zlib1g-dev libsamplerate0-dev` |

Download `Halo64RomBuilder.zip` from the release (or keep the folder your
browser unpacked it to) and check out the same release's tag. The builder
stops if the release is of another version: it reads the version from the
release's `version.txt` or, for v0.6.9, which has none, from its
multiplayer program's SHA-256, and it compares the release's `port.json`
with the repository's.

```sh
git clone --branch vX.Y.Z https://github.com/JackTulli/halo-64 && cd halo-64
python3 -m tools.n64.rombuilder_unix --release ~/Downloads/Halo64RomBuilder.zip \
    <disc image or maps folder> -o <folder>
```

It writes `halo-n64.z64` and `halo-campaign.z64` (`--multiplayer` or
`--campaign` for one of them). `--pc-expansion --pc-source <Halo PC's MAPS
folder>` makes `halo-pc-expansion.z64` and `--custom-edition <maps or zips>`
`halo-custom-edition.z64`. The first steps fetch libdragon and Invader at the commits named
in `tools/n64/rombuilder_unix.py` and build their tools (a minute or two;
invader-lite a few more), one compiler for each CPU at a time and at most
two for invader-lite (`JOBS=1` in front of the command builds with one).
`--tools <folder>` keeps the tools in two folders of their own inside it,
for the next run. Everything else goes in a folder in `TMPDIR` (about
2 GB; the builder says so if there may be too little room), removed at the
end, and on Ctrl-C; a failed build leaves its logs in
the output folder (with `--sd-only`, in the builder's work folder,
`~/.cache/halo64-rombuilder`). Where `/tmp` is in memory (tmpfs), that folder
takes memory too: `TMPDIR=~/halo-64-tmp` in front of the command (an existing
folder) puts it on disk.

`--sd-card <the card's top folder>` copies the ROMs to an SD card too, as the
window does ("Straight to your SD card" above); `--sd-only` saves them there
alone, without `-o`. `--sd-rom-folder` and `--sd-maps-folder` choose other
folders on the card. `python3 -m tools.n64.sd_card <folder with the ROMs>
<the card's top folder>` copies finished ROMs, or puts damaged map files
right, without a build.

Memory: Multiplayer and Campaign were built in 4 GB with `--jobs 2`, and a
Custom Edition cartridge with `--jobs 1`. With the default (up to three
conversions at a time) one process took about 4 GB on a Mac. The biggest
Custom Edition map we tried needs about 5 GB. `--jobs 1` converts one map
at a time, with the least memory.

### From the sources

The build runs on Linux (or on Windows in WSL, below). It takes ~10 minutes
the first time (13 maps are converted) and makes `build/n64/halo.z64`, about
63 MB.

### What you need

Everything except the repository and Ubuntu's packages lives in `~/n64` (only the
packages need root):

| What | Where | How |
|---|---|---|
| libdragon's MIPS toolchain | `~/n64/toolchain` (`N64_INST`) | the `gcc-toolchain-mips64-x86_64.deb` from libdragon's [`toolchain-continuous-prerelease`](https://github.com/DragonMinded/libdragon/releases/tag/toolchain-continuous-prerelease) release, unpacked with `dpkg-deb -x` and its `opt/libdragon` moved to `~/n64/toolchain`. That file is replaced from time to time: `tools/release/sources.sh` has the SHA-256 of the one that the releases are built with |
| libdragon, `preview` branch | `~/n64/libdragon` | at the commit of the releases and with this repository's three patches applied (`git checkout` and `git apply`, below), then `make -j install tools-install`. `libdragon-rspq-buffer.patch` makes the RSP queue's buffer size a variable that the game sets. `pc-expansion-libdragon-stability.patch` keeps a recording's memory small: without it the HUD's recordings ask for 32 KB at a time, and a full match can end with "Out of memory". `libdragon-audioconv64-stat.patch` makes audioconv64 look whether a file is there: without it, on Linux, the conversion of a map's sounds stops with "cannot create file" |
| tiny3d | `~/n64/tiny3d` (`TINY3D`) | at the commit of the releases (below): `make -j` (the build links `build/libt3d.a`) |
| Invader | `~/n64/invader` (`INVADER_DEFINITIONS`: its folder `src/tag/hek/definition`) | only its tag definitions are read (`src/tag/hek/definition/*.json`), at the commit of the releases (below) |
| The Xbox game's maps | `build/xbox/disc/maps/` in this repository | from your own disc: the 13 multiplayer maps, `ui.map` (the menu) and `a30.map` (the Covenant for Firefight) |
| Python 3 with Pillow, ninja, git, make and a C and C++ compiler | | `sudo apt install python3-pil ninja-build git build-essential` |
| *Optional:* the fan-made Halo font | `~/n64/fonts/Halo.ttf` (`HALO_FONT`) | Will Turnbow's "Halo" from dafont.com: the logo's 64 is drawn in it; without it the title shows Halo's own logo |

The maps (`*.map`) are in the `maps` folder of the Xbox disc. Copy an
image of your disc with your own tools and extract it (for example with
`extract-xiso`).

### Linux

```sh
git clone https://github.com/JackTulli/halo-64 ~/halo-64
export N64_INST=~/n64/toolchain INVADER_DEFINITIONS=~/n64/invader/src/tag/hek/definition
mkdir -p ~/n64 && cd ~/n64

# the toolchain (see the table for the .deb)
dpkg-deb -x gcc-toolchain-mips64-x86_64.deb toolchain-deb && mv toolchain-deb/opt/libdragon toolchain

# libdragon, patched, into the toolchain
git clone -b preview https://github.com/DragonMinded/libdragon
cd libdragon
git checkout 39d0d6096130836a65710da6730290701d060272
git apply ~/halo-64/port/n64/devtools/libdragon-rspq-buffer.patch
git apply ~/halo-64/port/n64/devtools/pc-expansion-libdragon-stability.patch
git apply ~/halo-64/port/n64/devtools/libdragon-audioconv64-stat.patch
make -j install tools-install
cd ..

# tiny3d and Invader's tag definitions
git clone https://github.com/HailToDodongo/tiny3d
git -C tiny3d checkout f2eccc3998967f1915be58d52f1c5bb6d5598a8c
make -C tiny3d -j
git clone https://github.com/SnowyMouse/invader
git -C invader checkout 696830ff80af227e84e7237c2ef26eb2301ed110

# the maps, then the ROM
mkdir -p ~/halo-64/build/xbox/disc/maps
cp /path/to/your/xbox/maps/*.map ~/halo-64/build/xbox/disc/maps/
cd ~/halo-64
python3 tools/n64_build.py              # writes build/n64/build.ninja
ninja -f build/n64/build.ninja          # build/n64/halo.z64
```

The build converts the maps listed in `port/n64/port.json` ("maps"),
compiles the game and the platform layer, links, and packs the ROM with the
converted data on its file system. Later builds only redo what changed.
Converting maps and linking take a lot of memory: on a machine with less
than 16 GB, run ninja with `-j 4` or so.

`port/n64/devtools/build.sh` does the same two steps in a memory-capped
scope (9 GB, through `systemd-run`, so that a heavy build can't freeze the
machine) and prints the errors or the ROM.

### Windows (WSL)

The same build runs in WSL 2 (Ubuntu 24.04 is what it's built on):

1. Install WSL and Ubuntu (`wsl --install -d Ubuntu` in an administrator
   PowerShell), open Ubuntu and `sudo apt install git python3-pil
   ninja-build build-essential`.
2. Clone the repository **inside** WSL's own file system (not under
   `/mnt/c`: building there is many times slower) and follow the Linux
   steps above.
3. Copy the maps in from Windows: your C: drive is `/mnt/c` in WSL.
4. Copy the ROM out to Windows to play it, for example
   `cp build/n64/halo.z64 /mnt/c/Users/<you>/n64/roms/`.

WSL gets half the PC's memory by default; the map conversion wants ~8 GB
(set `memory=` in `%UserProfile%\.wslconfig` if the build is killed).

### The PC maps cartridge (optional)

`halo-pc-expansion.z64` has the six maps that came with Halo PC (Danger
Canyon, Death Island, Gephyrophobia, Ice Fields, Infinity and Timberland)
and six of the Xbox's: Blood Gulch, Hang 'Em High, Battle Creek, Damnation,
Prisoner and Sidewinder. All nineteen don't fit in a cartridge's 64 MB. It
is newer and less tested than the other two.

What you need:

- your Xbox disc image or its `maps` folder, as for the other cartridges;
- the `MAPS` folder of an installed **retail Halo PC** (any patch), with the
  six maps, `ui.map`, `bitmaps.map` and `sounds.map`. The game's disc has
  them packed in its installer, so install the game first. Custom Edition's
  maps don't work here.

In the ROM Builder, tick **PC Expansion** and choose that folder. On macOS
and Linux, add `--pc-expansion --pc-source <MAPS folder>` to the command.
The builder first makes the PC maps Xbox maps (about 3 minutes), then the
cartridge. If your maps' ROM would still pass 64 MB, it leaves out the last
of the Xbox maps and says which.

More on what this cartridge adds, and how to build it with the N64
toolchain: [`port/n64/PC_EXPANSION_INTEGRATION.md`](port/n64/PC_EXPANSION_INTEGRATION.md).

### Maps on the SD card (optional)

One ROM, `halo-sd.z64`, plays all thirteen Xbox maps, and Halo PC's six too
when you have them. Each map is a file on your flash cart's SD card, read
when its game starts (half a second to a second more; nothing is read during
a game). It is an extra choice: the other cartridges need no SD card and are
made as before.

**It was tried on a SummerCart64 only.** An EverDrive 64 was not tested.

1. In the ROM Builder, tick **Maps on the SD card**. For Halo PC's maps,
   choose their folder too, as for "The PC maps cartridge" above. On macOS
   and Linux, add `--sd-maps` (and `--pc-source <MAPS folder>`).
2. Tick **On an SD card** too and choose your card (on macOS and Linux:
   `--sd-card`). The builder puts everything in its place.
   To do it yourself, copy `halo-sd.z64` and the folder `HALO64` to the SD
   card **together**. `HALO64` goes to the top of the card, not into another
   folder. The card is FAT32 or exFAT.

The maps can be in another folder of the card: choose it in **Maps in** before
the build (`--sd-maps-folder`), and the ROM looks there first, then in
`HALO64`. Use plain letters and numbers, 100 at most with the folders above it.

After each new build, copy both again. A map's file goes with the ROM it was
made with, and the game does not start one that belongs to another. It checks
the whole file each time it reads it; a map whose file is damaged does not
start. The title says how many maps it found. A map that cannot be played is
in the list with the reason:

| The menu says | What to do |
|---|---|
| `NOT ON THE SD CARD` | copy the file named there, from the same build |
| `FOR ANOTHER VERSION` | copy the maps' folder of the same build as the ROM |
| `DAMAGED: COPY IT AGAIN` | copy the file again |
| `TOO LARGE FOR THIS CART` | this flash cart has too little memory for the map |
| `NO SD CARD`, `THE SD CARD CANNOT BE READ` | switch off, put the card in again |
| `THE SD CARD MUST BE FAT32 OR EXFAT` | save the card's files, format it, copy them back |
| `NO FLASH CART WITH AN SD CARD` | the ROM found no SD card reader that it knows |

### The online cartridge (optional)

`halo-online.z64` plays online (its own build of the game: port.json
"online", `HALO_N64_ONLINE`, with the multiplayer cartridge's maps).

**The easy way**: tick **Online** in the ROM Builder. Beside the cartridge
it writes a `Halo64Online` folder for a Windows PC with a SummerCart64:
Halo 64 Link and a test server (Linux programs that run in WSL 2, with
nothing to install in Ubuntu), the maps from your disc that the Link plays,
the SummerCart64 bridge, the cartridge again and `play-sc64.bat`, which
starts it all. Its `README.txt` says how to play. The next build replaces
only the files that an earlier build wrote there (`kit-files.txt` lists
them); your own files stay, and the builder names them.

From the sources, once the build above works:

```sh
ninja -f build/n64/build.ninja online   # build/n64/halo-online.z64
```

Playing it needs three more things (the ROM Builder's folder has them all):

| What | Where |
|---|---|
| **Halo 64 Link**, on Linux or in WSL 2 on Windows | [JackTulli/halo64-link](https://github.com/JackTulli/halo64-link): `ninja link-x86` (its `link/README.md`) |
| **The same Xbox maps** (`ui.map` and the 13 multiplayer maps) | `build/xbox/disc/maps`: the cartridge's maps are converted from them and the Link names everything by their tag indices, so they must be the same files |
| **The cable** | a SummerCart64 and halo64-link's bridge (`link/sc64/`); with no flashcart, ares built with halo64-link's `link/ares/ares-usb.patch` |

On Windows with a SummerCart64, halo64-link's `link/sc64/make-kit.sh` packs
the cartridge, the Link, the maps and the bridge into the same folder the
ROM Builder writes, from your own builds. The whole guide --
building each part, running it, playing, and how it works -- is
[`port/n64/docs/online/README.md`](port/n64/docs/online/README.md).

## Playing

The game needs the **Expansion Pak** (8 MB). Without it, the game shows one
page that says so and how to put it in. It is developed and tested in
the [ares](https://ares-emu.net) emulator (v148):

- Turn the Expansion Pak on in ares (its `Nintendo64/ExpansionPak`
  setting) and load `halo.z64` as a Nintendo 64 game. The game's settings
  are saved to the cartridge's EEPROM (4 kbit, declared in the ROM's
  header), which ares keeps next to the ROM.
- On Windows, from a command prompt:
  `ares.exe --system "Nintendo 64" --setting Nintendo64/ExpansionPak=true halo.z64`
- On Linux, with ares from Flathub:
  `flatpak run dev.ares.ares --system "Nintendo 64" --setting Nintendo64/ExpansionPak=true build/n64/halo.z64`
- Music, but a black picture in ares: ares cannot use Vulkan, which it needs
  to draw N64 games (its log says `Vulkan init failed: No RDP rendering
  support`). Install the newest driver of your graphics card. On a card
  without Vulkan, ares cannot show the game.
- Project64 did not run the game: 3.0.1 and the test version 4.0.0-6988
  stopped before the title when tried in December 2026 (on a Mac, through
  a Windows compatibility layer), and a small libdragon program stopped
  there too. The game needs an emulator that runs libdragon homebrew.

At the title, **MULTIPLAYER** sets up a game: each controller presses A to
join (Z changes team in team games, B leaves), then the game type, the map,
the score and the bots (left and right for how many, A for their skill),
and START. **FIREFIGHT** is the same with a difficulty instead of a game
type. After the scores, A goes back to the menu.

**SCREEN CHEAT** and **TEAM SCREEN CHEAT** (the last game types) are Slayer
and Team Slayer in which no player sees another, teammates included: no
view draws a living player's body or what it holds, and there is no motion
sensor and no teammates' marker. Apart from the red reticle over an enemy
and the vehicle a player rides, a player shows itself only by firing -- its
weapon's flash, charge, tracers and projectiles (IMPACT FX and PROJECTILES),
and a shadow under it for a moment -- and by what hits it; its body appears
when it dies. Its other effects (a pilot light, a shield's recharge, a
powerup's) show nothing while the player is idle. Where the reticle is red,
your shot bends toward the enemy under it, as in every other game (a bot's
shot does not, and no shot does with GOLDEN STYLE). Nothing else helps the
aim (no magnetism, no homing, no name, no range). Bots notice a player only
by its shots, a vehicle it rides, or up close. Looking at the other views is
the screen cheat the name allows.

During a game, any player's **START** pauses it: the scoreboard (every
player and bot, the best first, the leading team's first in a team game)
with one button, **MAIN MENU** (A), back to the title. START or B goes on
with the game.

**Online** (`halo-online.z64`, with Halo 64 Link running: "The online
cartridge" above): the title's **ONLINE** lists the games the Link finds; R
sets your player name, Z refreshes the list, A joins a game. In a game
START shows the players and scores without pausing (MAIN MENU leaves the
game), and START and Z together leave at once.

### Controls

The standard scheme (each player can choose another on the CONTROLS page):

| N64 | Halo |
|---|---|
| Stick | look and turn |
| C buttons | move (up/down) and strafe (left/right) |
| Z | fire |
| R | throw a grenade |
| A | jump |
| B | reload, action (pick up, enter a vehicle) |
| L | melee |
| D-pad up | switch weapons |
| D-pad down | crouch |
| D-pad left | zoom |
| D-pad right | switch grenades (hold: flashlight; on the campaign cartridge the hold steps your speed) |
| START | pause: the scoreboard, and MAIN MENU |

The other schemes:

- **Bumper jumper**: R jumps, A throws a grenade.
- **GoldenEye**: the stick turns and walks, C left/right strafe, C up/down look.
- **North**: the stick walks and strafes, the C buttons look.
- **Golden Style**: R held aims freely; C up/down zoom; D-pad left throws a
  grenade.
- **D-pad move**: the standard scheme with the D-pad and the C buttons
  swapped, as GoldenEye and Perfect Dark can be held: the stick looks, the
  D-pad walks and strafes; C up switches weapons, C down crouches, C left
  zooms, C right switches grenades (held: flashlight).

**Two controllers** (dual analogue, as GoldenEye's and Perfect Dark's 2.x
styles): one controller in each hand, each held by its middle grip. The
second controller is the one in socket 3 for the player in socket 1 and in
socket 4 for the player in socket 2, as in Perfect Dark (a player alone
with controllers in sockets 1 and 2 gets the second one too), or the one
the player chooses (SECOND PAD on the CONTROLS page). The lower-numbered
socket is the left hand. On the game's setup page the second controller's
card shows whose it is, and it cannot join as a player of its own.

| Style | Left stick | Right stick |
|---|---|---|
| **Dual modern** | walk and strafe | look and turn |
| **Dual modern left** | look and turn | walk and strafe |
| **Dual classic** (GoldenEye's way of turning) | walk and turn | strafe and look up/down |
| **Dual classic left** | strafe and look up/down | walk and turn |

The aiming hand's Z fires and the other hand's Z throws a grenade (the
FIRE row swaps them). Every other button works on either
controller: A jumps, B reloads, R throws a grenade, L and C left are melee,
C up and D-pad up switch weapons, C down and D-pad down crouch, C right and
D-pad left zoom, D-pad right switches grenades (held: flashlight), START
pauses. Both Rumble Paks shake. Without the second controller the first
plays the standard scheme. In an emulator, two controllers can be mapped
onto one modern gamepad (one to its left stick, the other to its right) for
dual-stick play.

**GameCube controller** (two sticks on one controller, as Halo's own
Xbox controls): a GameCube controller plays the **GameCube** style, its own
scheme, and never an N64 scheme; an N64 controller never sees it. The game
reads the controller itself, so it needs a passthrough cable or adapter that
connects the GameCube controller to the N64 port without converting its
protocol. An adapter that turns a GameCube controller into an N64 controller
(raphnet's GameCube to N64 adapter, for example) sends only what an N64
controller has (one analog stick; its C-stick can be mapped to the C buttons)
and plays as an N64 controller.

The cable to use: raphnet's
[GameCube controller to N64 passthrough](https://www.raphnet-tech.com/products/gc_to_n64_passthrough/index.php),
a plain cable that joins the GameCube controller's 3.3 V, ground and data to
the N64 port's (the wiring table on that page). The N64 port has no 5 V, so the
controller does not rumble through it, and a controller that needs 5 V to work
at all (some third-party ones, as that page and
[HayBox](https://github.com/JonnyHaystack/HayBox) say) does not work. raphnet
lists Nintendo's own controllers as tested.

A home-made cable joins a GameCube extension cable's socket end to an N64
extension cable's plug end, wired as raphnet's table:

| GameCube socket | N64 plug |
|---|---|
| pin 2 (data) | middle pin (data) |
| pin 6 (3.43 V) | 3.3 V pin |
| pins 3 and 4 (ground), pin 7 or the braid (shield) | ground pin |
| pin 1 (5 V) and pin 5 | nothing: insulate each one |

Sources for the pins:

- GameCube: [int03's pinout](https://www.int03.co.uk/crema/hardware/gamecube/gc-control.html),
  counted looking into the socket, turned so its outline matches int03's
  drawing: top row 1, 2, 3 from left to right, bottom row 4, 5, 6. The
  controller's plug is the mirror image; do not count from it. int03 also
  gives pins 3 and 4 as ground, pin 7 as the shield ("usually common ground
  with pin 3"), and pin 5 as not connected. The same numbers, with the wire
  colours that differ between cables:
  [NicoHood's wiki](https://github.com/NicoHood/Nintendo/wiki/Gamecube).
- N64 port: [ConsoleMods](https://consolemods.org/wiki/N64:Connector_Pinouts),
  looking into a port on the front of the N64: 3.3 V on the left, data in the
  middle, ground on the right.
- N64 plug: [Instructables](https://www.instructables.com/Use-an-Arduino-with-an-N64-controller/)
  (step 1), looked at from its pin end and held the way it goes into the N64:
  ground on the left, data in the middle, 3.3 V on the right (the mirror image
  of the port).

Wire colours differ from cable to cable: with both cables unplugged, find each
wire from its pin with a continuity meter. Before plugging it in, check that no
two wires touch and that 3.3 V and ground are not swapped: a swap or a short can
damage the controller or the N64.

The main stick walks and strafes and the C-stick looks; R fires and L throws a
grenade, both analog; A jumps, B reloads, X is melee, Y switches weapons, Z
zooms, and the D-pad and START do what they do in the standard scheme.
CONTROL STYLE (Z on the CONTROLS page) shows the whole layout.

FIRE swaps R and L; C-STICK SPEED (the STICK SPEED row) sets how fast
the C-stick turns; crouch, look and rumble are as for an N64 controller,
and the port's N64 scheme is kept for when an N64 controller is back. A
GameCube controller is never a two-controller scheme's second controller. Its
own motor needs 5 V, which the N64 port does not have: through a passthrough
it does not rumble (the game asks for it all the same; with no 5 V, the motor
gets no power).

<!-- Other systems and controllers: a table of what works where goes here. -->

On the CONTROLS page, **Z** opens **CONTROL STYLE**: the scheme drawn, the
controller (or both controllers) and what each button does, with left and
right stepping through the schemes.

Each player also chooses: crouch held or toggled, look normal or inverted,
fire on Z or R (grenades on the other), the look speed of the stick and of
the C buttons (1-10; with two controllers the C row chooses the second
controller instead), and the Rumble Pak on or off (it buzzes when turned
on, to show it's there).

**Rumble Pak.** A controller with a Rumble Pak shakes with Halo's own
rumble: firing, taking hits, explosions, vehicles. Halo drove two motors at
any speed; the Rumble Pak has one that is on or off, so it is switched on
for a share of the frames as strong as Halo's rumble. In ares, choose the
Rumble Pak as the controller's pak (it passes the rumble on to a PC
gamepad that has motors).

### Settings

| Setting | What it does |
|---|---|
| 3D RESOLUTION | chunky (160 wide, each pixel doubled; the HUD stays sharp), medium (the 3D drawn 256 wide and widened), standard (320 wide), high detail (640x240 at 240p, twice the pixels across as Perfect Dark's high resolution; 520 or 480 across on maps without the memory for 640) or ultra detail (480i on the maps with the memory for it, else as high detail). Lower is faster. |
| HUD RESOLUTION | high detail (the default): the HUD and text at 640x240 at 240p, as high detail draws them, over the 3D's 320x240 picture (each of its pixels shown twice across; medium and chunky draw theirs narrower and widen it first), on the maps that leave the memory for it, else as standard. Standard: the HUD at 320x240, as before (with medium and chunky too). With high or ultra detail as the 3D RESOLUTION the HUD is at that resolution already, and the row shows SAME AS 3D. Not on the Campaign cartridge: its level leaves no room for it after the menu |
| FIELD OF VIEW | how wide you see in first person, 60 to 110 degrees across in steps of 5 (70, Halo's, by default; scopes zoom from it). Wider draws more of the level: slower |
| WIDESCREEN | off, or anamorphic 16:9 for a television that stretches the picture |
| ANIMATIONS | full or half rate: half poses the characters, vehicles and your gun every other tick (halved again with 3 or 4 players), and the bots think less often. Faster. |
| PARTICLES | muzzle flashes, sparks, dust and blood on or off |
| DECALS | bullet holes, blood and scorch marks on walls and floors on or off |
| VIEW MODEL | your gun and arms in low, medium or high detail, or off in split (low, and not drawn with 3 or 4 players: the biggest saving there) |
| TERRAIN DETAIL | full (the detail maps everywhere: the ground's at every distance, rock and earth's drawn over them), high (the ground's detail fades out a few steps away, before it can shimmer), medium (high without rock and earth's second pass) or low (no detail maps: the ground's colour alone). Lower is faster. |
| FAR HILLS | auto (the default), on or off: whether some open maps (Blood Gulch, Sidewinder, Danger Canyon, Ice Fields) are seen to their end under Halo's own sky, the land past the N64's range simplified, or end in fog. Auto leaves the hills out where they cost the most: at the N64's drawing speed with 3 or 4 players on all of these maps and with 2 on Blood Gulch and Sidewinder; on a faster system only with 4 players and 3D RESOLUTION at high or ultra detail. On shows them with any number of players, slower; off is the fastest. A game without the memory for them keeps the fog. Not on the Campaign and Custom Edition cartridges, whose maps have none |
| ANTI-ALIASING | the N64's own anti-aliasing on walls, ground and objects (the RDP's coverage, smoothed by the video filter): smoother edges, slower. Off by default |
| DEDITHER | the N64's video filter that rebuilds the colours from the 16-bit picture's dither. Off by default; it takes effect from the next game |
| HUD INSET | moves the HUD in from the edges, for televisions that cut them off |
| FPS COUNTER | frames a second and timings at the top of the screen |

A multiplayer game's **CONTENT OPTIONS** page (game setup) has three
groups. RULES: the WEAPONS players and bots start with, the VEHICLES (map
default, or none at all), SHIELDS (on, or off: Halo's own no-shields
option, in every game type; hits take health at once, only health packs
heal, and the HUD shows the health alone) and FRIENDLY FIRE (on, or off:
in a game with teams a teammate's shots, grenades, blows and vehicles take
nothing; your own still hurt you). UI: TEAMMATE MARKERS (on, or
off: no marker over a teammate), MOTION TRACKER (on, or off: Halo's own
"other players on radar" option off; no player or bot shows on a tracker,
and the menu's game types then draw no tracker; the bots lose their
tracker sense too) and LIVE SCORE (on, or off: your score and the best
other's at the lower right, each over a bar that fills to the score to
win). EXTRAS: IMPACT FX (enhanced or original; PARTICLES
OFF in SETTINGS turns every particle off), BIG HEAD and PAINTBALL. The UI
group is saved with the settings. The RULES and EXTRAS groups stay as
chosen for the session: a new session starts with shields and friendly
fire on. Firefight has no content options: its games keep the shields,
friendly fire (the players can hurt each other), the motion tracker
and the teammates' markers, and have no live score. The online cartridge
has TEAMMATE MARKERS in its SETTINGS, no MOTION TRACKER row and no LIVE
SCORE row.

## Editing the campaign level

`tools/n64/campaign_editor.html` shows the campaign level from above: its
ground, the Covenant squads, the weapons, pickups, vehicles and scenery the
cartridge keeps, and the ones it leaves out. Drag them to move them (a
squad's points one at a time, or the whole squad with Shift), delete them,
or keep one again. Points high above the ground or under it are ringed in
orange.

1. Make the level's data from your own map (it holds the level's
   geometry: keep it to yourself, out of the repository):

   ```sh
   python3 -m tools.n64.campaign_editor build/xbox/disc/maps/a30.map -o ~/a30-level.json
   ```

2. Open `tools/n64/campaign_editor.html` in a browser and **Load level…**
   that file.
3. **Save edits** as `campaign_edits/a30.json` in the repository. Its
   changes are placements and squads by name, moved, deleted or kept
   again; `tools/n64/campaign.py` applies them when the campaign is
   converted (`N64_CAMPAIGN_EDITS` names another folder).
4. Rebuild (`~/n64/tools/build.sh`).

## How it runs on an N64

The N64 has a 93.75 MHz CPU and 8 MB of memory with the Expansion Pak;
the Xbox had a 733 MHz CPU and 64 MB. What it takes to fit:

- **Memory.** Each map is converted to a big-endian image of only the tags
  the game needs, relocated at load. The game state is trimmed to what it
  uses, models and textures are streamed from the cartridge into a cache,
  animations are streamed, and textures are mostly 4-bit (CI4/I4) with
  mipmaps and detail textures where they matter. Each level texture's
  format -- 16 colours, greyscale (tinted on the vertices, or not) or 15-bit
  colour, and its size -- was picked by eye, texture by texture, from the
  cartridge's real texels side by side (`tools/n64/texture_choices.json`,
  read by `tools/n64/level.py` and `models.py`; the pages are made from
  your maps by `tools/n64/texture_picker/`). Ultra detail's 480i needs 1.8 MB for its
  buffers, so it is only used where the map leaves room; elsewhere it is
  high detail's 640x240 at 240p (1.2 MB).
- **Drawing.** The level is drawn from tiny3d batches with the light baked
  into the vertices, culled by Halo's own potentially visible set and the
  view; objects are skinned from Halo's node matrices; draws are sorted by
  material; each view's HUD is recorded once and replayed for a few frames.
- **The game's ticks.** Halo runs at 30 ticks a second whatever the frame
  rate. Objects that can't change (items at rest, still scenery) update
  every fourth tick; poses of far, unseen or bot characters every second
  or third; vehicle physics every other tick; bots and Covenant think
  every few ticks and find paths a slice at a time; effects no one can see
  or hear aren't made.

The frame rate depends on the map, the number of views and the bots: the
FPS COUNTER setting shows it.

## How it is put together

- `tools/n64_build.py`: the ninja file. Game sources (`source/`) are the
  decomp project's own (its `config/config.json`: the sources, defines and
  include folders), less what `port.json` leaves out (Halo's actor AI except
  its pathfinding, networking, scripts, Halo's sound engine, the Xbox
  renderer and menus). `tools/n64_stubs.py` writes stand-ins for what the
  rest still calls (`port/n64/game/n64_stubs_generated.c`, regenerate with
  `devtools/restub.sh`); `tools/n64_link_check.py` fails a link where a
  call to a missing inline body would go to address 0.
- `port/n64/order/<cartridge>.ld`: a place in the instruction cache (16 KB,
  direct mapped) for each function a frame runs, included by
  `port/n64/halo64.ld`. `tools/n64/function_order.py` makes the file from a
  few snapshots of games on the built ROM, in about five minutes; its text
  says how. Names the program no longer has are passed over, and a cartridge
  without the file builds as well, in the linker's own order. After adding
  or removing one, run `tools/n64_build.py` again, as for a source file.
  Make it again when a release's code is final; its `check` fails where
  fewer than 95 % of an order's functions are on their place. `refill` fits
  an old order to a changed program, from a build alone. `check` passes
  after it, but it is no new order.
- `port/include/`, `port/linux/` (two files and their headers) and
  `port/third_party/musl-math`: what the N64 build shares with the decomp
  project's PC ports (the Xbox SDK's headers, the MSVC string functions,
  the linker's common symbols, musl's maths).
- `port/n64/include/halo_n64_prefix.h`: the MSVC/Xbox environment for gcc
  (big-endian MIPS, 32-bit pointers and longs, 16-bit wchar_t). Changes to
  Halo's own code are under `#ifdef HALO_N64`.
- `tools/n64/`: the map converter. `convert.py` repacks the tags into one
  big-endian image with relocations (layouts from Invader's definitions)
  and streams animation frames to `maps/<map>.anim`; `level.py` converts
  the BSP's render geometry into tiny3d batches lit from each material's
  lighting summary; `models.py` converts the objects' models (and the
  first-person ones) into skinned batches; `hud.py` exports the HUD's
  bitmaps as half-size sprites; `bitmaps.py` decodes the Xbox textures;
  `effects.py` the particle emitters and explosions; `soundbank.py` and
  `music.py` the sounds and the menu's music; `merge.py` brings the
  Covenant from `a30.map` into the multiplayer maps for Firefight; `ui.py`
  takes the menu's things from `ui.map` (the sky, the ring, the camera
  path, Halo's fonts, the logo and the pictures); `prune.py` drops shared
  files no map uses any more.
- `port/n64/src/`: the platform layer. `xdk_*.c` implement the Xbox SDK
  calls (files, time, XInput over the N64 pads, with the control schemes)
  with the game's ABI; `n64_*.c` are libdragon code: `n64_render.c` (the
  renderer), `n64_hud.c` (the HUD's quads, meters, text and blips),
  `n64_particles.c` (particles and explosions), `n64_sound.c` (the mixer's
  voices), `n64_anim.c` (animation streaming), `n64_menu.c` (the menu, a
  module that a game does not keep; `n64_menu_store.c` has its settings and
  its lists of maps and game types), `n64_font.c` (Halo's fonts), `n64_exceptions.c` (x86 behaviour the game
  relies on: unaligned access, NaN arithmetic, float-to-integer overflow),
  `n64_profile.c` (a sampling profiler). `n64_main.c` gives the game a
  deeper stack (112 KB, below the heap's top) than libdragon's 64 KB.
- `port/n64/game/`: game-side glue: `n64_game.c` (the menu's choices made
  into a game; map loading, memory), `n64_render_game.c` (the renderer as
  the game sees it), `n64_hud_game.c` (the rasterizer calls Halo's HUD code
  makes), `n64_sound_game.c` (Halo's sound calls on the N64's voices),
  `n64_bots.c` (the bots) and `n64_firefight.c` (Firefight's waves and the
  Covenant's behaviour).

## Debugging

Cartridge flags are files on the ROM's file system, listed in `port.json`
"flags" (keep it `[]` for a ROM to play). Release programs, the ones the ROM
Builder carries, are built without them: `python3 tools/n64_build.py
--release` folds each flag to its value with no flag file
(`port/n64/include/n64_debug_flags.h`) and leaves the code it guards out,
62 to 80 KB a cartridge that the game then has as heap
(`tools/n64/package_rombuilder.py` refuses a program built without it, unless
`--allow-test-flags`). Leave `--release` off to use the flags below:

- Straight into a game, without the menu: `debug_map=<map>` (with
  `debug_players=<1-4>`, `debug_bots=<n>`, `debug_bot_skill=<0-3>`,
  `debug_game_type=<n>` (the game type's position in the menu's GAME TYPE
  list, 0 = SLAYER), `debug_firefight=<difficulty>`), `autotest`
  (scripted controllers), `debug_menu=<script>` (drives the menu: a press
  every 20 frames, `u d l r a b z s` on port 1, upper case on port 2, `.`
  none), `debug_title_time=<seconds>` (the title's camera path from there),
  `debug_cycle=<seconds>` (after so many seconds a game goes back to the
  menu, which starts the next map by itself: every map in turn, through the
  menu), `debug_high_detail`, `debug_ultra_detail` (3D RESOLUTION high or
  ultra detail without the menu), `debug_hud_detail` (HUD RESOLUTION high
  detail in the games `debug_map` and `debug_cycle` start),
  `debug_view_model=<0-3>`, `debug_no_counter` (no frames-a-second counter
  in a game `debug_map` starts), `debug_no_shields` (the session starts
  with SHIELDS OFF: games the menu starts and games `debug_map` starts),
  `debug_no_tracker` (MOTION TRACKER OFF in a game `debug_map` starts),
  `debug_no_friendly_fire` (FRIENDLY FIRE OFF, as `debug_no_shields`).
- Drawing: `debug_chase` (view 1 follows its player), `debug_overview`,
  `debug_untextured`, `debug_no_level`, `debug_no_objects`,
  `debug_no_first_person`, `debug_no_hud` (a plain crosshair instead),
  `debug_nav_halo` (the objectives' nav points as Halo draws them: half size
  far away, fainter), `debug_hud_inset=<pixels>`,
  `debug_gpu_time` (each render phase waits for the RSP/RDP: their times),
  `debug_cull_front`, `debug_level_parts=<1|2>`,
  `debug_explosions`, `debug_fp_nodraw` (the first-person weapon posed, not
  drawn), `debug_rdpq` (libdragon's RDP validator: slow; it names the
  commands that would hang or misdraw on a console), with it
  `debug_rdpq_log=<frame>` (that frame's and the next one's RDP commands in
  the log, with their addresses and markers at the frame's start, its depth
  resets and its end).
- Memory: `debug_dirty_memory[=<seed>]` (the free RAM filled with garbage
  at boot, as a console's is: emulators start with it zeroed),
  `debug_poison_free` (freed uncached blocks filled with an invalid RDP
  command and held a while; any written after its free is logged),
  `debug_no_park` (the RDP output not moved off a recording before it is
  freed).
- Measuring: `debug_stats` (frame, tick, render, HUD and object timings in
  the log), `profile` (samples at the vertical blank from 20 to 80 s;
  `tools/n64_profile.py <log> build/n64/halo.elf`), `profile_zone`,
  `debug_ray_callers`, `debug_sound`, `debug_no_sound`, `profile_sound`,
  `debug_game_state` (Halo's game-state allocations at boot),
  `debug_firefight_log`, `debug_bots`, `debug_heap_dump` (each block in use
  past the maps' home when the menu comes back: what a game left behind).
  The log also names each FPU instruction the port had to emulate
  ("emulated ... at pc"): a NaN or a denormal, thousands of cycles each.

`devtools/n64_timing.c` times chosen game functions through `--wrap`.
`devtools/ares-run.sh` and `ares-shots.sh` run a ROM in ares on a hidden
Xvfb display (`:97`) with the debug log captured; `ares-gdb.sh` and
`rsp.py` read the CPU's state through ares' GDB server. In WSL,
`devtools/bench-wsl.sh <label> <seconds> <scenes>` builds and runs the
benchmark scenes, `bench-summary.py` adds the game's speed and the stack's
depth. A crash shows libdragon's inspector with a backtrace: the ROM keeps
its symbols.

## Credits

- The [halo-ce-universal](https://github.com/cybersecurity/halo-ce-universal)
  decompilation of Halo: Combat Evolved, which this port is built on.
- [libdragon](https://github.com/DragonMinded/libdragon) and
  [tiny3d](https://github.com/HailToDodongo/tiny3d), the N64 libraries it
  runs on.
- [Invader](https://github.com/SnowyMouse/invader)'s tag definitions, read
  by the map converter.
- [ares](https://ares-emu.net), the emulator it is developed in.
- [musl](https://musl.libc.org)'s maths functions (`port/third_party/musl-math`,
  MIT licence).
- Will Turnbow's fan-made Halo font, used (optionally) for the logo's 64.

## Licence and legal

The code is under CC0 (`LICENSE.md`), as the decompilation project's is;
`port/third_party/musl-math` keeps musl's MIT licence (`COPYRIGHT`) and
`tools/ninja_syntax.py` its Apache 2.0 licence (in the file).

This is a fan project, not affiliated with or endorsed by Microsoft,
Bungie or 343 Industries. Halo is a trademark of Microsoft. No game data is
included: building it needs your own copy of the Xbox game, and the ROM it
makes contains data converted from that game, so don't share it.
