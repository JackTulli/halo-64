# Versions and releases

The nightlies are on since 29 December 2026: what is merged into `main` goes to
players with the next one, if it builds and its tests pass.

## The three kinds

- **Nightly**, `0.9.0-nightly.20261228`: the next stable number and the day
  (UTC). It is made at night (09:23 UTC), only when `main` has changed. Code
  builds and tests it; nobody has played it. On GitHub it is a pre-release, so
  "Latest" stays the stable version. A second one on the same day ends in `.2`.
- **Stable**, `0.9.0`: a nightly that has proven itself. It is the same code
  with the stable number. A nightly has proven itself when
  1. a test round on an N64 has passed,
  2. some days have gone by without a new report of a serious fault,
  3. no known crash is open.
- **Repair**, `0.9.1`: repairs to the last stable version, no new features.

**The next stable number** is the minor version after `VERSION`
(`tools/n64/version.py`) or the last stable tag, whichever is higher: with
0.8.0 it is 0.9.0, and once 0.9.0 is out, the nightlies are
`0.10.0-nightly...`. A nightly needs no change of `VERSION`. For another number,
such as 1.0.0, raise `VERSION` on `main`: the nightlies lead to it from then on.

A nightly's tag is one commit on top of `main`'s that only stamps the version.
`main` itself is not changed. The tag comes after the draft with the zip, so a
tag always means a complete release. A publishing that fails or is cancelled
takes both away again, and the next night builds the same code. What it cannot
take away, the run names, with the command that does it.

## The notes

`tools/release/notes.py` writes them from the merged pull requests. Each gives
one line with its link: what its text says after `Players notice:`, else its
title. The lines are grouped by a label with a group's name (Performance,
Authenticity, Bots, HUD and menus, Maps, Campaign, Online, Fixes, Tools; `bug`
counts as Fixes), or by the text's `Area:` line, else under Other. A nightly
lists what is new since the last nightly, then everything since the last stable
version. A stable version lists everything since the last one.

Anybody can write a title, so a line is shown as plain text, without links,
pictures or mentions, and ends after 200 characters. When a
list is too long for GitHub, its oldest lines give way to a link to the
comparison. A pull request counts when it is on `main` as a merge with GitHub's
words (`Merge pull request #12 from ...`, by the button or by hand) or as one
commit that ends in `(#12)`, also behind the merge that `git pull` makes. One
that was merged only into another pull request's branch has no line of its own: it
came to `main` with that one. Any other commit has a line of its own.

## What may be built

Only a state that this repository's `main` has had, for a stable version also
one of a branch `release-...`; not a commit from inside a merged pull request.
The workflow checks this before it runs anything of the code, because the next
nightly uses what the builds leave in GitHub's cache. Only `main`'s workflow
publishes. To try other code, open a pull request: it gets the same build with a
cache of its own.

## Before a stable version

Two things are made on a PC with the game's maps, and get old when the code
changes. Neither changes what the game does, only how fast it draws. Make them
last, in this order, and merge nothing else into `main` until the nightly with
both is out: that nightly is the candidate.

1. **The maps' sight tables** (`port/n64/NOTES.md`, "Sight tables"). A map's
   table fits only the level that it was made from. `tools/release/sight_tables.txt`
   names the zip with the tables and the commit whose converter made the levels.
   When it names none, make them all. Else, has the converter changed since?

   ```sh
   git diff --stat <converter's commit> main -- tools/n64/level.py 'tools/n64/level_*.py' tools/n64/convert.py
   ```

   If so, get the tables that there are (`python3 tools/release/sight_tables.py
   fetch nightly sight_tables`) and convert the maps: `convert.py` says "left out"
   for each that does not fit any more. Make those again in the same folder, then
   the zip from all of them, old and new:

   ```sh
   python3 tools/release/sight_tables.py make sight_tables main
   gh release upload sight-tables sight-tables-<first 8 of its SHA-256>.zip
   ```

   Bring the changed `sight_tables.txt` to `main` with a pull request. The tables
   themselves never go into the repository. Leave the older zips on their page:
   older commits name them.
2. **The order of the program's functions**, once `main` has the tool for it
   (`tools/n64/function_order.py`). It is last, because every change to the
   program makes it older.

The candidate's notes must say for how many maps it has sight tables, and its run
must have no warning about them.

The page `sight-tables` is a pre-release that holds only those zips. It is made
once:

```sh
gh release create sight-tables --target main --prerelease --title "Sight tables" \
  --notes "For the release builds. Not a download for players: the ROM Builder has them already."
```

When no zip is named, or GitHub does not hand it out, a nightly is built without
tables and says so. A stable version stops then, unless **Without the maps' sight
tables** is ticked. A zip that is not the one named always stops the build.

## A nightly becomes stable

1. Choose the nightly and check the three points above. It must be from after
   "Before a stable version".
2. Make a branch from its code. `~1` leaves out the stamp:

   ```sh
   git fetch --tags
   git switch -c release-0.9 v0.9.0-nightly.20261228~1
   ```
3. Raise `VERSION` to `0.9.0`, write the entry in `port/n64/HISTORY.md`, commit
   both and push the branch. Change nothing else.
4. On GitHub: Actions, **Release builds**, **Run workflow** (from `main`), with
   `stable`, the version `0.9.0` and the commit `release-0.9`. It makes a draft
   release.
5. The draft's notes must say "The same code as the nightly build ..." with the
   nightly from step 1. If they do not, something else has changed: stop.
6. Edit the notes and publish the draft. That makes the tag `v0.9.0`.
7. Bring the commit of step 3 to `main` too, with a pull request.

A release made by hand, as `README.md` describes, works as well. The next
nightly counts from its tag.

## A repair, when main already has newer work

1. Merge the repair into `main` as always, so that the nightlies have it.
2. Take it over to the stable version's branch, with its merge commit:

   ```sh
   git switch release-0.9        # or: git switch -c release-0.9 v0.9.0
   git cherry-pick -x -m 1 <merge commit>
   ```
3. Go on as above from step 3, with `0.9.1`. It has the sight tables that the
   branch names: when the repair changes the converter, make those anew that do not
   fit, and name them on the branch too. The notes list only the repairs
   and name no nightly. Do the test round with the draft's package, before
   you publish it.

## A bad version

**A nightly:**

1. Hide it: `gh release edit v0.9.0-nightly.20261228 --draft`. Keep its tag.
   Without the tag, the next night builds the same code again.
2. Repair `main`, or revert the pull request. The next night makes a good one.
   `nightly` by hand (Run workflow) makes it at once. While a nightly is being
   made, GitHub keeps only the newest of the nightlies that wait.
3. If the repair takes longer, stop the nightlies until then: Actions,
   **Release builds**, **...**, **Disable workflow**.

**A stable version:** make a repair. Until it is out, point players to the one
before: `gh release edit v0.8.0 --latest`, and say why in the notes of the bad
one. Never move a tag or use it again.
