"""The notes of a nightly build or a release, from the merged pull requests.

    python3 tools/release/notes.py nightly|stable <version> [--commit <commit>]
        [--zip <Halo64RomBuilder.zip>] [--pulls <file>] > notes.md

One line a pull request: what its text says after "Players notice:", else its
title. The lines are grouped by the pull request's label, or its text's
"Area:" line (.github/pull_request_template.md): GROUPS, else Other. A commit
made on main without a pull request is listed with its subject. Whoever wrote a
line, it is shown as plain text of at most LONGEST characters.

A nightly's notes list what is new since the last nightly, then everything
since the last release; a release's, everything since the last one, for its
maker to edit, and the nightly that has the same code. The titles, texts and
labels are read from GitHub (GH_TOKEN, if set, is used; none is needed) or from
--pulls: a JSON list of pull requests as GitHub's API gives them, or [] for the
titles in the history.
"""

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sight_tables  # noqa: E402
from versions import NIGHTLY_TAG, STABLE_TAG, git, last_tag, main_commit, nightly_of  # noqa: E402

REPOSITORY = os.environ.get("GITHUB_REPOSITORY", "JackTulli/halo-64")
URL = f"https://github.com/{REPOSITORY}"
GROUPS = ("Performance", "Authenticity", "Bots", "HUD and menus", "Maps", "Campaign", "Online", "Fixes", "Tools")
OTHER = "Other"
# GitHub's own label for a fault
LABELS = {**{group.lower(): group for group in GROUPS}, "bug": "Fixes"}
NO_NOTICE = ("nothing", "none", "no", "n/a", "-")
LONGEST = 200
# (the characters for each of a text's lists: GitHub takes 125,000 for a release)
ROOM = 50_000


def said(field, text):
    """what a pull request's text says after "<field>:" at the start of a line, or None"""
    match = re.search(rf"^[ \t>*_-]*{field}[*_]*:[*_]*[ \t]*(\S.*)$", text or "", re.I | re.M)
    answer = re.sub(r"<!--.*?-->", "", match[1]).strip() if match else ""
    return answer if answer and answer.lower().rstrip(".") not in NO_NOTICE else None


def tidy(line):
    """a title or a notice as one line of a list, without "N64: ", in plain text: anybody can write one"""
    line = " ".join("".join(c if c.isprintable() else " " for c in line).split())
    line = re.sub(r"^N64( HUD| menu| bots?)?: *", "", line).rstrip(".")
    line = line[:1].upper() + line[1:]
    if len(line) > LONGEST:
        line = line[:LONGEST - 3].rstrip() + "..."
    # Markdown's own characters, and what starts a list
    line = re.sub(r"([\\`*_\[\]<>|~#&$!])", r"\\\1", line)
    line = re.sub(r"^(\d*)([-+=.)])", r"\1\\\2", line)
    # what GitHub makes a link of by itself: an address, @somebody, #1 (a space without width keeps it from that)
    return re.sub(r"(@|#|:(?=//)|www(?=\.)|\bGH-(?=\d))", "\\1\u200b", line, flags=re.I) or "(no title)"


def merged(start, end):
    """what is new in one commit since another, oldest first; not the repairs that a release's branch took from main"""
    there = {number for number, _, _ in changes_between(end, start)} - {None}
    return [change for change in changes_between(start, end) if change[0] not in there]


def changes_between(start, end):
    """main's changes from one commit to another, oldest first: (pull request's number or None, title, commit)

    Of a pull request's merge, made by GitHub or by hand, only main's side is read. Of another merge, both are: the one
    that "git pull" makes can have main's pull requests on either."""
    # (four texts a commit, with the one character between them that no message can have)
    texts = git("log", "--topo-order", "--reverse", "--format=%H%x00%P%x00%s%x00%b%x00", f"{start}..{end}").split("\0")
    commits = {texts[i].strip(): texts[i + 1:i + 4] for i in range(0, len(texts) - 1, 4)}
    found, seen, numbers, waiting = {}, set(), set(), [git("rev-parse", f"{end}^{{commit}}")]
    while waiting:
        commit = waiting.pop()
        if commit in seen or commit not in commits:
            continue
        seen.add(commit)
        parents, subject, body = commits[commit]
        parents = parents.split()
        merge = re.match(r"Merge pull request #(\d+) from ", subject)
        squash = re.fullmatch(r"(.*) \(#(\d+)\)", subject)
        if merge or squash:
            parents = parents[:1]
            number = int(merge[1] if merge else squash[2])
            if number not in numbers:
                found[commit] = (number, squash[1] if squash else body.strip().split("\n")[0] or subject, commit)
            numbers.add(number)
        elif len(parents) < 2:
            found[commit] = (None, subject, commit)
        waiting += parents
    return [found[commit] for commit in commits if commit in found]


def pulls_from_github(numbers):
    """the pull requests of those numbers, by number, from the lists of the last changed ones"""
    found, page = {}, 1
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "halo-64-release-notes"}
    if os.environ.get("GH_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GH_TOKEN']}"
    while not numbers <= found.keys():
        address = (f"https://api.github.com/repos/{REPOSITORY}/pulls"
                   f"?state=closed&sort=updated&direction=desc&per_page=100&page={page}")
        with urllib.request.urlopen(urllib.request.Request(address, headers=headers), timeout=60) as answer:
            pulls = json.load(answer)
        if not pulls:
            break
        found.update({pull["number"]: pull for pull in pulls})
        page += 1
    return found


def group_of(pull):
    names = [label["name"] for label in pull.get("labels", [])] + [said("Area", pull.get("body")) or ""]
    groups = {LABELS.get(name.lower()) for name in names}
    return next((group for group in GROUPS if group in groups), OTHER)


def listed(changes, pulls, since, until):
    """the changes in Markdown, grouped; the newest of them when there is no room for all"""
    lines, room = [], ROOM
    for number, title, commit in reversed(changes):
        pull = pulls.get(number, {})
        line = tidy(said("Players notice", pull.get("body")) or pull.get("title") or title)
        link = f"[#{number}]({URL}/pull/{number})" if number else f"[{commit[:8]}]({URL}/commit/{commit})"
        room -= len(line) + len(link) + 6
        if room < 0:
            break
        lines.append((group_of(pull), f"- {line} ({link})"))
    texts = [f"### {group}\n\n" + "\n".join(line for its, line in reversed(lines) if its == group)
             for group in (*GROUPS, OTHER) if group in {its for its, _ in lines}]
    if len(lines) < len(changes):
        texts.append(f"And {len(changes) - len(lines)} older changes: [all of them]({URL}/compare/{since}...{until}).")
    return "\n\n".join(texts)


NIGHTLY = """\
A nightly build: what `main` was at [`{short}`]({url}/commit/{commit}), built automatically. **Nobody has played it.** \
It has the newest changes and may have new faults; the last release is [{stable}]({url}/releases/tag/{stable}).

> **No pictures, sounds, models or maps of Halo come with this download.** The builder converts the maps from your own \
Xbox copy on your computer.
{tables}
## New since {previous}

{new}
{everything}
## Using it

- **Windows:** unzip `Halo64RomBuilder.zip` into a new folder and run `Halo64RomBuilder.exe` \
([how]({url}/blob/{tag}/README.md#building)).
- **macOS and Linux:** the [ROM Builder from the repository]({url}/blob/{tag}/README.md#the-rom-builder-on-macos-and-linux), at this tag:

  ```sh
  git clone --branch {tag} {url} && cd {folder}
  python3 -m tools.n64.rombuilder_unix --release ~/Downloads/Halo64RomBuilder.zip <disc image or maps folder> -o <folder>
  ```

The title page shows this version, `V{version}`. Please name it when you [report a fault]({url}/issues).

**Back to the release:** make your ROMs again with [{stable}'s ROM Builder]({url}/releases/tag/{stable}). Your saved \
settings are kept both ways: a version ignores what it does not know in them, and a setting it cannot read starts at \
its default.
"""

STABLE = """\
<!-- A draft made by .github/workflows/release.yml from {short}: edit it, then publish it. Publishing makes the tag {tag}. -->

> **No pictures, sounds, models or maps of Halo come with this download.** The builder converts the maps from your own \
Xbox copy on your computer.
{tables}
{same}## New in {tag}

{new}
"""
TABLES = """
**Sight tables:** for {count} of the {maps} multiplayer maps: numbers calculated from the game's maps, so that the console \
does not draw what a hill or a wall hides.
"""
NO_TABLES = """
**Sight tables:** none in this build. The game looks the same, but the console draws more of a level than it has to.
"""
SAME = "The same code as the nightly build [{nightly}]({url}/releases/tag/{nightly}).\n\n"


def tables_in(package):
    """the line about the package's sight tables"""
    with zipfile.ZipFile(package) as archive:
        count = sight_tables.maps_of(name.rpartition("/")[2] for name in archive.namelist() if "/payload/sight_tables/" in name)
    return TABLES.format(count=count, maps=len(sight_tables.maps())) if count else NO_TABLES


def notes(kind, version, commit="HEAD", pulls=None, package=None):
    commit = git("rev-parse", f"{commit}^{{commit}}")
    tags = [tag for tag in git("tag", "--list").split() if tag != f"v{version}"]
    stable, nightly = last_tag(STABLE_TAG, tags), last_tag(NIGHTLY_TAG, tags)
    since_stable = merged(main_commit(stable), commit)
    # (a nightly from before the last release has nothing to add to it)
    recent = kind == "nightly" and nightly and main_commit(nightly) in git("rev-list", f"{main_commit(stable)}..{commit}").split()
    new = merged(main_commit(nightly), commit) if recent else since_stable
    if pulls is None:
        pulls = pulls_from_github({change[0] for change in since_stable} - {None})
    everything = ""
    if recent:
        everything = (f"\n<details>\n<summary><b>Everything since {stable}</b> ({len(since_stable)} changes)</summary>\n\n"
                      f"{listed(since_stable, pulls, stable, commit)}\n\n</details>\n")
    proven = nightly_of(commit, tags) if kind == "stable" else None
    text = (NIGHTLY if kind == "nightly" else STABLE).format(
        url=URL, folder=REPOSITORY.split("/")[1], version=version, tag=f"v{version}", stable=stable,
        commit=commit, short=commit[:8], previous=nightly if recent else stable, everything=everything,
        new=listed(new, pulls, nightly if recent else stable, commit) or "Nothing.",
        tables=tables_in(package) if package else "",
        same=SAME.format(url=URL, nightly=proven) if proven else "")
    if package:
        text += f"\n`{package.name}` SHA-256: `{hashlib.sha256(package.read_bytes()).hexdigest()}`\n"
    return text


def main():
    parser = argparse.ArgumentParser(description="the notes of a nightly build or a release")
    parser.add_argument("kind", choices=("nightly", "stable"))
    parser.add_argument("version")
    parser.add_argument("--commit", default="HEAD", help="the commit of main it is built from")
    parser.add_argument("--zip", type=Path, help="the package, for its SHA-256 and its sight tables")
    parser.add_argument("--pulls", type=Path, help="the pull requests, from a file and not from GitHub")
    args = parser.parse_args()
    pulls = {pull["number"]: pull for pull in json.loads(args.pulls.read_text("utf-8"))} if args.pulls else None
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    print(notes(args.kind, args.version, args.commit, pulls, args.zip), end="")


if __name__ == "__main__":
    main()
