"""The versions of the builds that .github/workflows/release.yml makes.

    python3 tools/release/versions.py plan nightly [--commit <commit>]
    python3 tools/release/versions.py plan stable --version 0.9.0 [--commit <commit>]
    python3 tools/release/versions.py stamp <version>

The rules are in port/n64/docs/RELEASING.md. A stable version is VERSION
(tools/n64/version.py), raised by hand, with the tag v0.9.0. A nightly is the
next stable number and its day: 0.9.0-nightly.20261228 (a second one that day:
0.9.0-nightly.20261228.2), which version numbers' rules (semver.org) sort
after 0.8.0 and before 0.9.0. Its tag is a commit of its own on top of main's,
which only stamps the version, so that a checkout of the tag is of the
package's version, as tools/n64/rombuilder_unix.py wants it.

plan prints what the workflow's jobs need, as name=value lines: build (false
when main has the code of the last nightly or stable version), version and
commit. Tags tell what was made: publish.sh pushes a nightly's tag only when
its release is on GitHub with its zip.
"""

import argparse
import datetime
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
VERSION_FILE = "tools/n64/version.py"
# (what a release changes in a nightly's files)
NOT_CODE = (VERSION_FILE, "port/n64/HISTORY.md")
VERSION_LINE = re.compile(r'^VERSION = "([^"]*)"$', re.M)
STABLE_TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
NIGHTLY_TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)-nightly\.(\d{8})(?:\.(\d+))?")


def git(*arguments, repo=REPO):
    return subprocess.run(["git", "-C", str(repo), *arguments], check=True, capture_output=True, text=True).stdout.strip()


def last_tag(pattern, tags):
    """the highest version among the tags of that form, or None"""
    numbers = {tag: [int(n or 1) for n in match.groups()] for tag in tags if (match := pattern.fullmatch(tag))}
    return max(numbers, key=numbers.get, default=None)


def next_stable(version, tags):
    """the stable number that the nightlies lead to: the minor version after VERSION or the last tag, whichever is
    higher; VERSION itself once it is raised to a new minor or major version"""
    last = last_tag(STABLE_TAG, [*tags, f"v{version}"])
    major, minor, patch = map(int, STABLE_TAG.fullmatch(last).groups())
    return f"{major}.{minor + 1}.0" if patch or last in tags else version


def nightly_version(version, tags, day):
    """a nightly's version, with VERSION, the tags there are and the day (YYYYMMDD)"""
    version = next_stable(version, tags)
    name, count = f"{version}-nightly.{day}", 1
    while f"v{name}" in tags:
        count += 1
        name = f"{version}-nightly.{day}.{count}"
    return name


def main_commit(tag, repo=REPO):
    """the commit of main that a tag's build is of: a nightly's is under its stamp"""
    return git("rev-parse", f"{tag}^1" if NIGHTLY_TAG.fullmatch(tag) else f"{tag}^{{commit}}", repo=repo)


def same_code(one, other, repo=REPO):
    """the same files but for the version and the history?"""
    return not git("diff", "--name-only", one, other, "--", ".", *(f":(exclude){name}" for name in NOT_CODE), repo=repo)


def nightly_of(commit, tags, repo=REPO):
    """the newest nightly that has a commit's code, or None"""
    return last_tag(NIGHTLY_TAG, [tag for tag in tags if NIGHTLY_TAG.fullmatch(tag) and same_code(tag, commit, repo)])


def version_at(commit, repo=REPO):
    return VERSION_LINE.search(git("show", f"{commit}:{VERSION_FILE}", repo=repo))[1]


def plan(kind, commit="HEAD", version=None, day=None, repo=REPO):
    """(build, version, commit): what a run of the workflow makes"""
    commit = git("rev-parse", f"{commit}^{{commit}}", repo=repo)
    tags = git("tag", "--list", repo=repo).split()
    current = version_at(commit, repo)
    if kind == "stable":
        if version != current:
            raise SystemExit(f"{VERSION_FILE} says {current} at {commit[:8]}, not {version}: raise it first (port/n64/docs/RELEASING.md)")
        if f"v{version}" in tags:
            raise SystemExit(f"there is a tag v{version} already")
        return True, version, commit
    last = [tag for tag in (last_tag(NIGHTLY_TAG, tags), last_tag(STABLE_TAG, tags)) if tag]
    day = day or datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d")
    return not any(same_code(tag, commit, repo) for tag in last), nightly_version(current, tags, day), commit


def stamp(version, repo=REPO):
    path = Path(repo) / VERSION_FILE
    text, count = VERSION_LINE.subn(f'VERSION = "{version}"', path.read_bytes().decode("utf-8"))
    if count != 1:
        raise SystemExit(f"{VERSION_FILE} has no VERSION line")
    path.write_bytes(text.encode("utf-8"))


def main():
    parser = argparse.ArgumentParser(description="the versions of nightly builds and releases")
    commands = parser.add_subparsers(dest="command", required=True)
    planning = commands.add_parser("plan")
    planning.add_argument("kind", choices=("nightly", "stable"))
    planning.add_argument("--commit", default="HEAD")
    planning.add_argument("--version", help="a stable release's: must be VERSION at the commit")
    stamping = commands.add_parser("stamp")
    stamping.add_argument("version")
    args = parser.parse_args()
    if args.command == "stamp":
        stamp(args.version)
        return
    build, version, commit = plan(args.kind, args.commit, args.version)
    print(f"build={str(build).lower()}\nversion={version}\ncommit={commit}")
    print(f"{args.kind} {version} of {commit[:8]}" + ("" if build else ": nothing new since the last one"), file=sys.stderr)


if __name__ == "__main__":
    main()
