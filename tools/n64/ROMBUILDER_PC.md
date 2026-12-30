# The PC Expansion cartridge in the ROM Builder

What players need and get is in the [README](../../README.md) ("The PC maps
cartridge"). This page is for work on the builder.

## The inputs

The PC data is an installed retail Halo PC's `MAPS` folder, its parent game folder, or an ISO9660 disc that has the map files loose. Its maps are of version 7; Custom Edition's and the Xbox's maps are refused in the PC field. The retail disc itself has the maps in an installer's archives, which the builder does not open: install the game first. The builder never runs anything from the media that was chosen. An ISO is read without mounting it, by its ISO9660 primary names.

Needed are Danger Canyon, Death Island, Gephyrophobia, Ice Fields, Infinity, Timberland and `ui.map` (the menu's pictures of them). `bitmaps.map` and `sounds.map` are taken along when they are there. The Xbox maps are the ones the cartridge has (`port.json`, `pc_expansion.maps`), `ui`, `a30` (Firefight's Covenant) and `bloodgulch` (four HUD images). Ticking **Custom Edition maps** shows the PC field too: the Custom Edition cartridge takes from the PC data the shared textures that no Xbox map has.

PC inputs are not read for a build without either cartridge. All inputs are read-only.

## The maps that fit

A ROM is at most 64 MiB, and all nineteen maps do not fit. `port.json` names twelve: the six PC maps and six of the Xbox's. If their ROM still passes 64 MiB (another edition of the game, a newer converter), the builder leaves out the last Xbox map of that list, packs again and says so when it is done; the PC maps and one Xbox map always stay. The program lists the maps its cartridge has (`n64_menu.c`, `cartridge_maps`), so one program does for any choice.

## The tools

One folder has the tools of the PC maps and of Custom Edition's: `invader-extract`, `-convert`, `-refactor`, `-bludgeon`, `-edit`, `-sound`, `-build`, and `ogg2wav` or, in its place, `ffmpeg`, each with or without `.exe` (`tools/n64/invader_tools.py`). `tools/n64/invader_lite/build.sh` builds them for Windows, Linux and macOS. A package has them in its payload (`ce-tools`); from the repository the folder is `--ce-tools`, the window's **Local conversion tools**, or `N64_CE_TOOLS`. Nothing is downloaded. `N64_TOOLS` is the folder of libdragon's tools with `mkasset`, and `INVADER_DEFINITIONS` Invader's `src/tag/hek/definition`.

```sh
python3 -m tools.n64.rombuilder <Xbox maps> -o <folder> --pc-expansion --pc-source <Halo PC>/MAPS --ce-tools <the tools>
```

The program is `ninja -f build/n64/build.ninja pc-expansion` after `tools/n64_build.py --programs-only`: it needs no Halo data.

## What the builder does

1. The PC maps are checked, copied and hashed. `pc_prepare.py` makes them Xbox maps with Invader's tools (its Ogg Vorbis sounds with `ogg2wav`), in the build's own work folder.
2. Each map is converted (`convert.py --pc-expansion --pc-maps`) and compressed (`compress_map.py`, which checks that the map decoded again is the same).
3. What the maps share is packed, files that no map uses are removed (`prune.py`), and equal effect records are kept once (`fx_pool.py`, in a new folder; the source tree stays as it is).
4. The ROM's size is checked before it takes the place of an older one. A build that fails leaves the older ROM and removes its own temporary file.

The work folder's inputs, tags and sounds are removed at the end, also after a failure. The logs stay there, and `receipts/<run>/` has the hashes of the PC inputs, the tools and the outputs.

## The package

```powershell
python tools/n64/package_rombuilder.py --tools <libdragon's tools for Windows> --elf build/n64 --invader <Invader's source> --out dist --custom-elf build/n64/custom --pc-expansion-elf build/n64/pc-expansion --ce-tools <invader-lite for Windows>
```

`--ce-tools` goes with `--custom-elf`, `--pc-expansion-elf` or both. Without the program or the tools the window's box is greyed out. The release's scripts (`tools/release`) pass all three. No Halo maps, tags, pictures or ROMs go into a package.
