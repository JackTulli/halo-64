# The release builds

`.github/workflows/release.yml` makes `Halo64RomBuilder.zip` on GitHub's
machines with the scripts in this folder, from this repository and pinned
downloads. No map, picture or sound of Halo is used. The versions' rules, the notes and how to make
a release: [`port/n64/docs/RELEASING.md`](../../port/n64/docs/RELEASING.md).

| | When | What it makes |
|---|---|---|
| **Nightly** | every night (planned for 03:07 UTC, often hours later) if `main` changed, or by hand | a pre-release; "Latest" stays the last stable version |
| **Stable** | by hand | a draft release of `VERSION`, to edit and publish |
| **Trial** | either by hand, with **Publish it** off | the package and its notes, kept with the run for 7 days |
| **Pull request** that changes the build of a release | on each push | the same as a trial |

The nightlies are on since 29 December 2026. To stop them: Actions, **Release
builds**, **...**, **Disable workflow**; **Enable workflow** starts them again.
GitHub stops them by itself after 60 days without a change in the repository.

## On a PC

With Docker (the Linux steps, the same container as on GitHub):

```sh
tools/release/container.sh tests
tools/release/container.sh programs build/release/programs
tools/release/container.sh tools build/release/tools
python3 tools/release/sight_tables.py fetch nightly build/release/sight-tables
```

With Python 3.14 on Windows, then:

```powershell
tools/release/package_windows.ps1 build/release/programs build/release/tools build/release/package build/release/sight-tables
```

It also tries the packaged tools on files in a folder whose name has letters
that no Windows code page has (`check_tools.py`): a player's name may have them.

`python3 tools/release/notes.py nightly 0.9.0-nightly.20261228` prints a
nightly's notes, and `tests/test_n64_release.py` tests the scripts.

## The maps' sight tables

They say what part of a level can be seen from where, so the N64 draws less.
They are calculated from the game's maps, so GitHub cannot make them. The
package may have them, the repository does not. `sight_tables.txt` names a zip on
the release page `sight-tables`, with its SHA-256, the number of tables and the
converter's commit. While it says `zip: none`, the package has no tables, and its
notes say so. `sight_tables.py fetch` gets it and checks the hash before it
opens it, then takes only `<map>.vis` and `<map>-low.vis` of maps that the package
has, each a whole table. When a zip is named and does not come, or is not that
one, no build goes on. It warns when a file of the converter has changed since:
`sight_tables.py changed` names them. How to make new tables, and what to do when
they stop a build: [`RELEASING.md`](../../port/n64/docs/RELEASING.md#before-a-stable-version).

## What may be in the package

`check_package.py` compares each file of the zip with the ones that the Linux
steps and this repository made, or that `sight_tables.py` fetched, and takes of those only the names and kinds in
its list `OURS`: a file of a new kind needs a line there. Of what the packaging
on Windows adds, it takes only the folders, names and kinds in its list `MADE`. A new version of Python,
PyInstaller, Pillow, sv-ttk or tkinterdnd2 may add others: the check names them.
Look at each, then add its folder or kind to the list.

## When a pinned download changes

`sources.sh` pins every download by commit, version or hash
(`requirements.txt`: the Windows packages). A build stops when a file is
another one. Two need a hand now and then:

- **the MIPS toolchain**: libdragon replaces the file in its rolling release.
  Take the new hash, build, and compare how the game runs before you merge it.
  Until then GitHub's cache holds the old one, as long as builds use it at
  least once a week;
- **the online kit**: it is the one inside a published `Halo64RomBuilder.zip`.
  After a change to halo64-link, make a release with a new kit by hand, then
  name that release's zip here.
