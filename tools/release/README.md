# The release builds

`.github/workflows/release.yml` makes `Halo64RomBuilder.zip` on GitHub's
machines with the scripts in this folder, from this repository and pinned
downloads. No Halo data is used. The versions' rules, the notes and how to make
a release: [`port/n64/docs/RELEASING.md`](../../port/n64/docs/RELEASING.md).

| | When | What it makes |
|---|---|---|
| **Nightly** | every night (09:23 UTC) if `main` changed, or by hand | a pre-release; "Latest" stays the last stable version |
| **Stable** | by hand | a draft release of `VERSION`, to edit and publish |
| **Trial** | either by hand, with **Publish it** off | the package and its notes, kept with the run for 7 days |
| **Pull request** that changes the build of a release | on each push | the same as a trial |

## On a PC

With Docker (the Linux steps, the same container as on GitHub):

```sh
tools/release/container.sh tests
tools/release/container.sh programs build/release/programs
tools/release/container.sh tools build/release/tools
```

With Python 3.14 on Windows, then:

```powershell
tools/release/package_windows.ps1 build/release/programs build/release/tools build/release/package
```

`python3 tools/release/notes.py nightly 0.9.0-nightly.20261228` prints a
nightly's notes, and `tests/test_n64_release.py` tests the scripts.

## What may be in the package

`check_package.py` compares each file of the zip with the ones that the Linux
steps and this repository made, and takes of those only the names and kinds in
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
