"""The nightly builds' and releases' scripts (tools/release) and the
workflow's own check of a commit, on a small repository made here: its
versions, notes, publishing (gh is a stub), the sight tables (made up) and the
check of a package. Nothing is downloaded or built."""
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO / "tools" / "release"), str(REPO)]
import check_package  # noqa: E402
import check_tools  # noqa: E402
import notes  # noqa: E402
import sight_tables  # noqa: E402
import versions  # noqa: E402
from tools import n64_build
from tools.n64 import level_sight, program_modules, rombuilder, rombuilder_unix  # noqa: E402

VERSION_PY = (REPO / "tools" / "n64" / "version.py").read_bytes().decode("utf-8")


class Repository(unittest.TestCase):
    """main: the release v0.8.0, then pull requests 1 (merged), 2 (squashed) and a commit without one"""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name) / "repo"
        (self.repo / "tools" / "n64").mkdir(parents=True)
        self.version_file = self.repo / "tools" / "n64" / "version.py"
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "A Tester")
        self.git("config", "user.email", "tester@example.com")
        self.git("config", "core.autocrlf", "false")
        self.write_version("0.8.0")
        self.commit("version 0.8.0")
        self.git("tag", "v0.8.0")
        self.git("checkout", "-q", "-b", "one")
        self.commit("work on one")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "one", "-m", "Merge pull request #1 from someone/one", "-m", "N64: first title")
        self.commit("N64 bots: second title (#2)")
        self.commit("a commit of its own")

    def git(self, *arguments):
        return versions.git(*arguments, repo=self.repo)

    def write_version(self, version):
        self.version_file.write_bytes(versions.VERSION_LINE.sub(f'VERSION = "{version}"', VERSION_PY).encode("utf-8"))
        self.git("add", ".")

    def commit(self, message, *more):
        (self.repo / f"{self.git('rev-list', '--all', '--count')}.txt").write_text(message)
        self.git("add", ".")
        self.git("commit", "-q", "-m", message, *more)

    def commit_version(self, version):
        """a release's own commit: the version and its history"""
        self.write_version(version)
        history = self.repo / "port" / "n64" / "HISTORY.md"
        history.parent.mkdir(parents=True, exist_ok=True)
        history.write_text(version)
        self.git("add", ".")
        self.git("commit", "-q", "-m", f"version {version}")

    def release(self, version, start):
        """a stable version on a branch from a commit, tagged, as port/n64/docs/RELEASING.md says"""
        self.git("checkout", "-q", "-B", "release", start)
        self.commit_version(version)
        plan = versions.plan("stable", version=version, repo=self.repo)
        self.git("tag", "v" + version)
        self.git("checkout", "-q", "main")
        return plan

    def nightly(self, day, commit="HEAD"):
        """a nightly published as tools/release/publish.sh does: a stamp on top of main's commit, tagged"""
        build, version, commit = versions.plan("nightly", commit, day=day, repo=self.repo)
        self.git("checkout", "-q", "--detach", commit)
        versions.stamp(version, self.repo)
        self.git("commit", "-q", "-a", "-m", version)
        self.git("tag", "v" + version)
        self.git("checkout", "-q", "main")
        return build, version


class VersionTests(Repository):
    def test_a_nightly_leads_to_the_next_minor_version(self):
        build, version, commit = versions.plan("nightly", day="20261228", repo=self.repo)
        self.assertEqual((build, version), (True, "0.9.0-nightly.20261228"))
        self.assertEqual(commit, self.git("rev-parse", "main"))

    def test_a_nightly_leads_to_a_raised_version_without_a_tag(self):
        self.commit_version("1.0.0")
        self.assertEqual(versions.plan("nightly", day="20261228", repo=self.repo)[1], "1.0.0-nightly.20261228")

    def test_the_next_stable_number(self):
        tags = ["v0.8.0", "v0.9.0", "v0.10.0-nightly.20270101"]
        for version, more, number in (("0.8.0", [], "0.10.0"), ("0.9.0", [], "0.10.0"), ("0.9.0", ["v0.9.1"], "0.10.0"),
                                      ("0.9.1", [], "0.10.0"), ("0.10.0", [], "0.10.0"), ("1.0.0", [], "1.0.0"),
                                      ("1.0.0", ["v1.0.0"], "1.1.0")):
            self.assertEqual(versions.next_stable(version, tags + more), number, (version, more))

    def test_a_nightly_becomes_stable_while_main_goes_on(self):
        self.nightly("20261228")
        self.commit("newer work")
        build, version, commit = self.release("0.9.0", "v0.9.0-nightly.20261228~1")
        self.assertEqual((build, version), (True, "0.9.0"))
        tags = self.git("tag").split()
        self.assertEqual(versions.nightly_of(commit, tags, self.repo), "v0.9.0-nightly.20261228")
        self.assertIsNone(versions.nightly_of("main", tags, self.repo))
        self.assertEqual(self.nightly("20261230"), (True, "0.10.0-nightly.20261230"))

    def test_no_nightly_without_a_change(self):
        self.assertEqual(self.nightly("20261228"), (True, "0.9.0-nightly.20261228"))
        self.assertFalse(versions.plan("nightly", day="20261229", repo=self.repo)[0])
        self.commit("another")
        self.assertTrue(versions.plan("nightly", day="20261229", repo=self.repo)[0])

    def test_no_nightly_of_a_release(self):
        self.release("0.9.0", "main")
        self.assertFalse(versions.plan("nightly", repo=self.repo)[0])
        self.commit_version("0.9.0")
        self.assertFalse(versions.plan("nightly", repo=self.repo)[0])

    def test_a_second_nightly_on_a_day(self):
        self.nightly("20261228")
        self.commit("another")
        self.assertEqual(self.nightly("20261228"), (True, "0.9.0-nightly.20261228.2"))
        self.assertEqual(versions.last_tag(versions.NIGHTLY_TAG, self.git("tag").split()), "v0.9.0-nightly.20261228.2")

    def test_the_last_tag_goes_by_number(self):
        tags = ["v0.9.0", "v0.10.0", "v0.2.0", "v0.11.0-nightly.20270101", "something"]
        self.assertEqual(versions.last_tag(versions.STABLE_TAG, tags), "v0.10.0")
        self.assertIsNone(versions.last_tag(versions.NIGHTLY_TAG, ["v0.9.0"]))

    def test_a_release_is_version_and_new(self):
        with self.assertRaisesRegex(SystemExit, "raise it first"):
            versions.plan("stable", version="0.9.0", repo=self.repo)
        with self.assertRaisesRegex(SystemExit, "already"):
            versions.plan("stable", version="0.8.0", repo=self.repo)
        self.commit_version("0.9.0")
        self.assertEqual(versions.plan("stable", version="0.9.0", repo=self.repo)[:2], (True, "0.9.0"))

    def test_the_stamp_changes_the_version_alone(self):
        versions.stamp("0.9.0-nightly.20261228", self.repo)
        self.assertEqual(self.version_file.read_bytes().decode("utf-8"),
                         VERSION_PY.replace(f'VERSION = "{versions.VERSION_LINE.search(VERSION_PY)[1]}"',
                                            'VERSION = "0.9.0-nightly.20261228"'))


class NotesTests(Repository):
    def setUp(self):
        super().setUp()
        patch.object(notes, "git", self.git).start()
        patch.object(notes, "main_commit", lambda tag: versions.main_commit(tag, self.repo)).start()
        patch.object(notes, "nightly_of", lambda commit, tags: versions.nightly_of(commit, tags, self.repo)).start()
        self.addCleanup(patch.stopall)

    @staticmethod
    def pull(number, title, body="", *labels):
        return {number: {"number": number, "title": title, "body": body, "labels": [{"name": name} for name in labels]}}

    def test_the_history_alone(self):
        text = notes.notes("nightly", "0.9.0-nightly.20261228", pulls={})
        self.assertIn("## New since v0.8.0\n\n### Other\n\n- First title ([#1](", text)
        self.assertIn("- Second title ([#2](", text)
        self.assertRegex(text, r"- A commit of its own \(\[[0-9a-f]{8}\]\(")
        self.assertNotIn("work on one", text)
        self.assertNotIn("<details>", text)

    def test_notices_labels_and_areas(self):
        pulls = {**self.pull(1, "N64: a title", "Text.\r\n\r\n**Players notice:** bots aim better, says @someone.\r\n", "bots"),
                 **self.pull(2, "N64: another title", "Players notice: nothing\nArea: Performance\n")}
        text = notes.notes("stable", "0.9.0", pulls=pulls)
        self.assertLess(text.index("### Performance\n\n- Another title ([#2]("),
                        text.index("### Bots\n\n- Bots aim better, says @\u200bsomeone ([#1]("))
        self.assertLess(text.index("### Bots"), text.index("### Other"))

    def test_the_template_left_as_it_is_says_nothing(self):
        template = (REPO / ".github" / "pull_request_template.md").read_text("utf-8")
        text = notes.notes("stable", "0.9.0", pulls=self.pull(1, "N64: a title", template))
        self.assertIn("### Other\n\n- A title ([#1](", text)

    def test_a_line_by_anybody_is_plain_text(self):
        for line, plain in {
                "[free](https://example.com) ![x](http://a.b/c.png)":
                    r"\[free\](https:~//example.com) \!\[x\](http:~//a.b/c.png)".replace("~", "\u200b"),
                "<img src=x> &lt; </details>": r"\<img src=x\> \&lt; \</details\>",
                "`code` **bold** _i_ ~~no~~ a|b $x$": r"\`code\` \*\*bold\*\* \_i\_ \~\~no\~\~ A\|b \$x\$".replace("A", "a"),
                "www.example.com, @team, #12, GH-12": r"Www~.example.com, @~team, \#~12, GH-~12".replace("~", "\u200b"),
                "- [x] done": r"\- \[x\] done", "1. one": r"1\. one", "\\[a\\](b)": r"\\\[a\\\](b)",
                "a\u202eb\x00\x1b[31m\nc": r"A b \[31m c", " \u200b ": "(no title)"}.items():
            self.assertEqual(notes.tidy(line), plain)
        self.assertEqual(notes.tidy("x" * 201), "X" + "x" * 196 + "...")
        self.assertEqual(notes.tidy("x" * 200), "X" + "x" * 199)
        text = notes.notes("stable", "0.9.0", pulls=self.pull(1, "a title", "Players notice: </details> [now](//a.b)\n## Big\n"))
        self.assertIn("\n- \\</details\\> \\[now\\](//a.b) ([#1](", text)
        self.assertNotIn("Big", text)

    def test_the_text_fits_a_release(self):
        self.nightly("20261228")
        self.commit("the newest")
        many = [(number, "*" * 300, "0" * 40) for number in range(1, 1500)]
        with patch.object(notes, "merged", lambda start, end: many):
            text = notes.notes("nightly", "0.9.0-nightly.20261229", pulls={})
        self.assertLess(len(text), 125_000)
        self.assertEqual(text.count("[#1499]("), 2)
        self.assertNotIn("[#1](", text)
        self.assertRegex(text, r"And \d+ older changes: \[all of them\]\(\S+/compare/v0\.9\.0-nightly\.20261228\.\.\.[0-9a-f]{40}\)")
        self.assertRegex(text, r"And \d+ older changes: \[all of them\]\(\S+/compare/v0\.8\.0\.\.\.")

    def test_pull_requests_behind_a_pull_merge(self):
        """work of one's own, then "git pull" of main with new pull requests, then a push"""
        self.git("checkout", "-q", "-b", "mine")
        self.commit("my own work")
        self.git("checkout", "-q", "main")
        self.git("checkout", "-q", "-b", "three")
        self.commit("work on three")
        self.git("checkout", "-q", "main")
        # (a merge by hand, with GitHub's words and no title)
        self.git("merge", "-q", "--no-ff", "three", "-m", "Merge pull request #3 from someone/three")
        self.commit("the fourth title (#4)")
        self.git("checkout", "-q", "mine")
        self.git("merge", "-q", "--no-ff", "main", "-m", "Merge branch 'main' of github.com:someone/halo-64")
        self.git("checkout", "-q", "-B", "main")
        self.assertEqual([(number, title) for number, title, _ in notes.merged("v0.8.0", "main")][:3],
                         [(1, "N64: first title"), (2, "N64 bots: second title"), (None, "a commit of its own")])
        self.assertEqual(sorted((number or 0, title) for number, title, _ in notes.merged("v0.8.0", "main"))[1:],
                         [(0, "my own work"), (1, "N64: first title"), (2, "N64 bots: second title"),
                          (3, "Merge pull request #3 from someone/three"), (4, "the fourth title")])

    def test_the_package_s_sight_tables(self):
        package = self.repo.parent / "Halo64RomBuilder.zip"
        for names, line in (([], "none in this build."), (["wizard.vis", "wizard-low.vis", "prisoner.vis"], "for 2 of the 19 multiplayer maps")):
            with zipfile.ZipFile(package, "w") as archive:
                archive.writestr("Halo64RomBuilder/elsewhere/carousel.vis", b"")
                for name in names:
                    archive.writestr(f"Halo64RomBuilder/_internal/payload/sight_tables/{name}", b"")
            for kind in ("nightly", "stable"):
                self.assertIn(f"\n\n**Sight tables:** {line}", notes.notes(kind, "0.9.0", pulls={}, package=package))

    def test_a_nightly_lists_the_new_then_everything(self):
        self.nightly("20261228")
        self.commit("the newest")
        text = notes.notes("nightly", "0.9.0-nightly.20261229", pulls={})
        new, everything = text.split("<details>")
        self.assertIn("## New since v0.9.0-nightly.20261228", new)
        self.assertIn("The newest", new)
        self.assertNotIn("First title", new)
        self.assertIn("Everything since v0.8.0</b> (4 changes)", everything)
        self.assertIn("First title", everything)

    def test_after_a_release_no_older_nightly_counts(self):
        self.nightly("20261228")
        self.release("0.9.0", "main")
        self.commit("the newest")
        text = notes.notes("nightly", "0.10.0-nightly.20261230", pulls={})
        self.assertIn("## New since v0.9.0\n", text)
        self.assertNotIn("First title", text)

    def test_a_release_names_the_nightly_with_its_code(self):
        self.nightly("20261228")
        self.commit("newer work")
        self.release("0.9.0", "v0.9.0-nightly.20261228~1")
        text = notes.notes("stable", "0.9.0", "v0.9.0", pulls={})
        self.assertIn("The same code as the nightly build [v0.9.0-nightly.20261228](", text)
        self.assertIn("First title", text)
        self.assertNotIn("Newer work", text)
        self.assertNotIn("The same code", notes.notes("stable", "0.9.0", "main", pulls={}))

    def test_a_repair_of_a_release(self):
        self.release("0.9.0", "main")
        self.commit("newer work")
        self.commit("Merge pull request #7 from someone/repair", "-m", "N64: the repair")
        repair = self.git("rev-parse", "main")
        self.git("checkout", "-q", "release")
        self.git("cherry-pick", "-x", repair)
        self.release("0.9.1", "release")
        text = notes.notes("stable", "0.9.1", "v0.9.1", pulls={})
        self.assertIn("The repair ([#7](", text)
        self.assertNotIn("Newer work", text)
        self.assertNotIn("First title", text)
        # (main's own copy of the repair is not new in the next nightly)
        text = notes.notes("nightly", "0.10.0-nightly.20261230", "main", pulls={})
        self.assertIn("## New since v0.9.1\n", text)
        self.assertIn("Newer work", text)
        self.assertNotIn("The repair", text)


# keeps its releases in a file each beside itself, "draft" or "public"; GH_FAILS is the command that fails
GH = r"""#!/bin/bash
cd "$(dirname "$0")/releases"
echo "$*" >> ../said
[ "$2" != "${GH_FAILS-}" ] || exit 1
case $2 in
view) [ -f "$3" ] && if [ "$(cat "$3")" = draft ]; then echo true; else echo false; fi;;
create) [ ! -f "$3" ] && if [[ " $* " = *" --draft "* ]]; then echo draft; else echo public; fi > "$3";;
edit) [ -f "$3" ] && if [[ " $* " = *" --draft=false "* ]]; then echo public > "$3"; fi;;
delete) [ -f "$3" ] && /bin/rm "$3";;
esac
"""
NIGHTLY = "0.9.0-nightly.20261228"


@unittest.skipIf(sys.platform == "win32", "publish.sh runs on Linux and macOS")
class PublishTests(Repository):
    def setUp(self):
        super().setUp()
        self.origin = self.repo.parent / "origin.git"
        self.git("clone", "-q", "--bare", ".", str(self.origin))
        self.git("remote", "add", "origin", str(self.origin))
        shutil.copytree(REPO / "tools" / "release", self.repo / "tools" / "release",
                        ignore=shutil.ignore_patterns("__pycache__"))
        self.gh = self.repo.parent / "bin" / "gh"
        (self.gh.parent / "releases").mkdir(parents=True)
        self.gh.write_text(GH)
        self.gh.chmod(0o755)

    def publish(self, kind, version, fails=""):
        """publish.sh in the repository; its code (and its text, self.text)"""
        run = subprocess.run(["bash", str(self.repo / "tools" / "release" / "publish.sh"), kind, version, "a.zip", "notes.md"],
                             env={**os.environ, "PATH": f"{self.gh.parent}:{os.environ['PATH']}", "GH_FAILS": fails},
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.text = run.stdout
        return run.returncode

    def there(self):
        """GitHub's tags and releases"""
        return (versions.git("tag", repo=self.origin).split(),
                {path.name: path.read_text().strip() for path in (self.gh.parent / "releases").iterdir()})

    def test_a_nightly_is_a_pre_release_of_a_stamped_tag(self):
        main, tag = self.git("rev-parse", "main"), "v" + NIGHTLY
        self.assertEqual(self.publish("nightly", NIGHTLY), 0)
        self.assertEqual(self.there(), (["v0.8.0", tag], {tag: "public"}))
        said = (self.gh.parent / "said").read_text().splitlines()
        self.assertRegex(said[-2], "^release create .* a.zip --draft --prerelease ")
        self.assertRegex(said[-1], "^release edit .* --prerelease --latest=false")
        self.assertEqual(versions.main_commit(tag, self.origin), main)
        self.assertEqual(versions.version_at(tag, self.origin), NIGHTLY)
        self.assertEqual(versions.git("rev-parse", "main", repo=self.origin), main)
        self.assertEqual(versions.git("diff", "--name-only", main, tag, repo=self.origin), versions.VERSION_FILE)
        # what is complete stays, whatever comes after
        self.publish("undo", NIGHTLY)
        self.assertNotEqual(self.publish("nightly", NIGHTLY), 0)
        self.publish("undo", NIGHTLY)
        self.assertEqual(self.there(), (["v0.8.0", tag], {tag: "public"}))

    def test_a_nightly_cut_off_is_built_again(self):
        main = self.git("rev-parse", "main")
        for fails, tags in (("create", 1), ("edit", 2)):
            self.assertNotEqual(self.publish("nightly", NIGHTLY, fails), 0)
            # (a tag never without its release)
            self.assertEqual(len(self.there()[0]), tags)
            self.assertEqual(self.there()[1], {} if fails == "create" else {"v" + NIGHTLY: "draft"})
            self.assertEqual(self.publish("undo", NIGHTLY), 0)
            self.assertEqual(self.there(), (["v0.8.0"], {}))
            self.git("checkout", "-q", "-f", main)
            if fails == "edit":
                self.git("tag", "-d", "v" + NIGHTLY)
        # a draft left without a tag is in nobody's way
        (self.gh.parent / "releases" / f"v{NIGHTLY}").write_text("draft")
        self.assertEqual(self.publish("nightly", NIGHTLY), 0)
        self.assertEqual(self.there()[1], {"v" + NIGHTLY: "public"})

    def test_undo_names_what_stays(self):
        tag = "v" + NIGHTLY
        self.publish("nightly", NIGHTLY, "edit")
        refuses = self.origin / "hooks" / "pre-receive"
        refuses.parent.mkdir(exist_ok=True)
        refuses.write_text("#!/bin/sh\nexit 1\n")
        refuses.chmod(0o755)
        self.assertNotEqual(self.publish("undo", NIGHTLY), 0)
        self.assertRegex(self.text, f"::error::The tag {tag} .* only if git ls-remote origin refs/tags/{tag} shows .* gh release edit {tag} "
                                    f"--draft=false .* gh release delete {tag} --cleanup-tag")
        # (the draft stays with its tag: it can still be published)
        self.assertEqual(self.there(), (["v0.8.0", tag], {tag: "draft"}))
        refuses.unlink()
        self.assertNotEqual(self.publish("undo", NIGHTLY, "delete"), 0)
        self.assertRegex(self.text, f"::error::A draft of {tag} stays, .* gh release delete {tag}")
        self.assertEqual(self.there(), (["v0.8.0"], {tag: "draft"}))

    def test_undo_takes_only_what_the_run_made(self):
        tag = "v" + NIGHTLY
        release = self.gh.parent / "releases" / tag
        # cut off while it sent the zip: a draft that nobody has seen complete is named, not taken
        self.publish("nightly", NIGHTLY, "create")
        release.write_text("draft")
        self.assertNotEqual(self.publish("undo", NIGHTLY), 0)
        self.assertRegex(self.text, f"::error::A draft of {tag} stays")
        self.assertEqual(self.there()[1], {tag: "draft"})
        # somebody else's tag of that name came first: the push fails, and their tag stays
        self.git("push", "-q", "origin", f"main:refs/tags/{tag}")
        self.git("checkout", "-q", "-f", "main")
        made = self.repo / "build" / "release" / f"{tag}.made"
        made.write_text(f"draft\ntag {self.git('rev-parse', 'main~1')}\n")
        self.assertEqual(self.publish("undo", NIGHTLY), 0)
        self.assertEqual(self.there(), (["v0.8.0", tag], {}))
        # made public, but the answer was lost: it is complete
        release.write_text("public")
        made.write_text(f"draft\ntag {self.git('rev-parse', 'main')}\n")
        self.assertEqual(self.publish("undo", NIGHTLY), 0)
        self.assertEqual(self.there(), (["v0.8.0", tag], {tag: "public"}))

    def test_no_answer_is_not_no_tag(self):
        tag = "v" + NIGHTLY
        (self.gh.parent / "releases" / tag).write_text("public")
        self.git("remote", "set-url", "origin", str(self.repo.parent / "nowhere.git"))
        for kind in ("nightly", "stable", "undo"):
            self.assertEqual(self.publish(kind, NIGHTLY) == 0, kind == "undo")
        self.assertEqual(self.there()[1], {tag: "public"})
        self.assertFalse((self.gh.parent / "said").exists())

    def test_a_release_is_a_draft_without_a_tag(self):
        self.assertEqual(self.publish("stable", "0.9.0"), 0)
        self.assertEqual(self.there(), (["v0.8.0"], {"v0.9.0": "draft"}))
        self.assertIn(f"--draft --target {self.git('rev-parse', 'main')} ", (self.gh.parent / "said").read_text())
        # its maker may have edited it: neither a second run nor a cancelled one takes it away
        self.assertNotEqual(self.publish("stable", "0.9.0"), 0)
        self.publish("undo", "0.9.0")
        self.assertEqual(self.there()[1], {"v0.9.0": "draft"})


@unittest.skipIf(sys.platform == "win32", "the workflow's first job runs on Linux")
class WorkflowTests(Repository):
    """the workflow's own check, before anything of a commit runs"""

    def setUp(self):
        super().setUp()
        workflow = (REPO / ".github" / "workflows" / "release.yml").read_text("utf-8")
        step = workflow.split("      - name: The commit is main's or a release's\n")[1].split("\n      - ")[0]
        self.script = "\n".join(line[10:] for line in step.split("        run: |\n")[1].splitlines())
        self.assertLess(workflow.index("- name: The commit is main's"), workflow.index("tools/release/versions.py plan"))
        for branch, start in (("release-0.9", "main"), ("another", "main"), ("behind", "main~1")):
            self.git("checkout", "-q", "-B", branch, start)
            self.commit("work on " + branch)
            self.git("update-ref", "refs/remotes/origin/" + branch, branch)
        self.git("checkout", "-q", "main")
        self.git("update-ref", "refs/remotes/origin/main", "main")

    def allowed(self, commit, kind="nightly", publish="true", ref="refs/heads/main"):
        self.git("checkout", "-q", commit)
        return subprocess.run(["bash", "-e", "-c", self.script], cwd=self.repo, capture_output=True,
                              env={**os.environ, "KIND": kind, "PUBLISH": publish, "GITHUB_REF": ref}).returncode == 0

    def test_only_code_of_main_or_a_release(self):
        self.assertTrue(self.allowed("main"))
        self.assertTrue(self.allowed("main~2"))
        self.assertTrue(self.allowed("main", "stable"))
        self.assertTrue(self.allowed("release-0.9", "stable"))
        self.assertFalse(self.allowed("release-0.9"))
        for publish in ("true", "false"):
            for commit in ("another", "behind"):
                self.assertFalse(self.allowed(commit, "stable", publish))
                self.assertFalse(self.allowed(commit, "nightly", publish))
        # what was only inside a merged pull request, and a nightly's stamp
        self.nightly("20261228", "main")
        for kind in ("nightly", "stable"):
            self.assertFalse(self.allowed("main~2^2", kind))
            self.assertFalse(self.allowed("v0.9.0-nightly.20261228", kind))
        self.assertTrue(self.allowed("v0.9.0-nightly.20261228~1"))
        # a branch here with the right name that origin does not have
        self.git("branch", "release-1.0", "another")
        self.assertFalse(self.allowed("release-1.0", "stable"))

    def test_only_main_publishes(self):
        self.assertFalse(self.allowed("main", ref="refs/heads/another"))
        self.assertTrue(self.allowed("main", ref="refs/heads/another", publish="false"))


class ProgramsTests(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32", "programs.sh runs on Linux")
    def test_an_old_order_of_the_functions_stops_no_build(self):
        """the line of programs.sh, on a build folder with no program at all, and with a tool that fails"""
        script = (REPO / "tools" / "release" / "programs.sh").read_text("utf-8")
        line, = re.findall(r"^python3 -m tools\.n64\.function_order .*$", script, re.M)
        self.assertLess(script.index("map-packs\n", script.index("logged ninja")), script.index(line))
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "campaign").mkdir()
            shutil.copy(REPO / "port" / "n64" / "order" / "campaign.ld", Path(folder) / "campaign" / "function_order.ld")
            for tool, said in ("", r"\n::warning title=.*, campaign: not checked \(.*halo\.elf"), (
                    "python3() { false; }; ", "^::warning::the order of the functions was not checked"):
                done = subprocess.run(["bash", "-euo", "pipefail", "-c", f"{tool}{line}\necho goes on"], cwd=REPO, check=True,
                                      capture_output=True, text=True, env={**os.environ, "BUILD": folder, "PYTHONDONTWRITEBYTECODE": "1"})
                self.assertRegex(done.stdout, said)
                self.assertTrue(done.stdout.endswith("goes on\n"))

    def test_the_programs_need_no_maps(self):
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run([sys.executable, "-B", str(REPO / "tools" / "n64_build.py"), "--release", "--programs-only",
                            "--build-dir", folder], check=True, capture_output=True,
                           env={**os.environ, "N64_INST": "/nowhere/toolchain", "TINY3D": "/nowhere/tiny3d"})
            graph = " ".join((Path(folder) / "build.ninja").read_text("utf-8").replace("$\n", " ").split())
        for rule in ("convert_map", "loading_image", "z64", "mkdfs"):
            self.assertNotIn(f": {rule} ", graph)
        self.assertEqual(graph.count(": program "), 6)
        # (the list by which a missing module is named)
        built = {name: set() for name in check_package.PROGRAMS}
        for program, module in re.findall(rf"/(?:({'|'.join(built)})/)?(\w+\.dso): dso ", graph):
            built[program or "multiplayer"].add(module)
        self.assertEqual({name: set(modules) for name, modules in program_modules.MODULES.items()}, built)
        self.assertEqual(set().union(*built.values()), set(rombuilder.MODULES))
        # (a line in the list converts no map again)
        self.assertFalse(n64_build.converter_source(Path(program_modules.__file__)))

    @unittest.skipIf(sys.platform == "win32", "programs.sh runs on Linux")
    def test_libdragon_has_all_its_patches(self):
        """each libdragon patch here is the programs' (tools/release/programs.sh) or the converter's tools'; the README's
        steps, whose libdragon makes both, have all; the script of the Windows tools has the tools' or says why not; and
        GitHub makes its kept libdragon again when a patch of the programs changes"""
        folder = REPO / "port" / "n64" / "devtools"
        script, tools = (REPO / "tools" / "release" / "programs.sh").read_text("utf-8"), rombuilder_unix.LIBDRAGON_PATCHES
        line = re.search(r"^PATCHES=.*$", script, re.M).group()
        programs = [Path(name) for name in subprocess.run(["bash", "-euc", line + '; printf "%s\\n" "${PATCHES[@]}"'], cwd=REPO,
                                                          check=True, capture_output=True, text=True).stdout.splitlines()]
        self.assertEqual(sorted([path.name for path in programs] + [name.rpartition("/")[2] for name in tools]),
                         sorted(path.name for path in folder.glob("*libdragon*.patch")))
        self.assertTrue(all(path.is_file() for path in programs))
        self.assertIn('git -C "$SDK/libdragon" apply "${PATCHES[@]}"\n', script)
        self.assertRegex(script, r'\nFROM=".*\$\(cat "\$\{PATCHES\[@\]\}" \| sha256sum\)"\n')
        windows = (REPO / "tools" / "n64" / "build_windows_tools.sh").read_text("utf-8")
        for name in tools:
            self.assertIn(name.rpartition("/")[2], windows)
        # (what programs.sh looks for in each finished program)
        mark = re.search(r'grep -aq (\w+) "\$OUT/\$cartridge/halo\.elf" \|\| \{ .*exit 1; \}\n', script).group(1)
        self.assertEqual([path.name for path in programs if mark in path.read_text("utf-8")], ["pc-expansion-libdragon-stability.patch"])
        self.assertFalse([path for path in (REPO / "port" / "n64").glob("[gs]*/**/*.[ch]") if mark in path.read_text("utf-8", "replace")])
        readme = (REPO / "README.md").read_text("utf-8")
        named = re.findall(r"^git apply ~/halo-64/(\S+)$", readme, re.M)
        self.assertEqual(named, [str(path.relative_to(REPO)) for path in programs] + list(tools))
        workflow = (REPO / ".github" / "workflows" / "release.yml").read_text("utf-8")
        key = re.search(r"^ +key: sdk-\$\{\{ hashFiles\((.*)\) \}\}$", workflow, re.M).group(1).replace("'", "").split(", ")
        for path in programs:
            for patterns in (key, re.findall(r"^      - (port/n64/devtools/\S+)$", workflow, re.M)):
                self.assertTrue(any(path.relative_to(REPO).match(pattern) for pattern in patterns), path.name)

    @unittest.skipIf(sys.platform == "win32", "the README's steps are Linux's")
    def test_the_readme_s_steps(self):
        """its shell lines, run with stand-ins that only say where they were called: the releases' versions and all patches,
        each in its folder before the build of it, and a build that finds them"""
        steps = re.search(r"^### Linux\n\n```sh\n(.*?)```$", (REPO / "README.md").read_text("utf-8"), re.M | re.S).group(1)
        sources = (REPO / "tools" / "release" / "sources.sh").read_text("utf-8")
        tiny3d, tiny3d_commit = (re.search(rf"^TINY3D_{what}=(\S+)$", sources, re.M).group(1) for what in ("URL", "COMMIT"))
        unix = rombuilder_unix
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder).resolve() / "home"
            (home.parent / "bin").mkdir()
            home.mkdir()
            for name, more in (("git", 'if [ "$1" = clone ]; then for last; do :; done; mkdir "$(basename "$last")" 2> /dev/null || true; fi'),
                               ("dpkg-deb", 'mkdir -p "$3/opt/libdragon"'), ("make", 'echo "$N64_INST" >> "$LOG"'), ("cp", ""), ("ninja", ""),
                               ("python3", 'echo "$N64_INST $INVADER_DEFINITIONS" >> "$LOG"')):
                stand_in = home.parent / "bin" / name
                stand_in.write_text(f'#!/bin/bash\necho "${{PWD#$HOME/}}: {name} $*" >> "$LOG"\n{more}\n')
                stand_in.chmod(0o755)
            (home / "halo-64").mkdir()
            log = home.parent / "log"
            subprocess.run(["bash", "-euc", steps], cwd=home, check=True, capture_output=True,
                           env={"PATH": f"{home.parent / 'bin'}:/usr/bin:/bin", "HOME": str(home), "LOG": str(log)})
            said = [line.replace(str(home), "~") for line in log.read_text().splitlines()]
            self.assertTrue((home / "halo-64" / "build" / "xbox" / "disc" / "maps").is_dir())
            self.assertTrue((home / "n64" / "toolchain").is_dir())
        patches = [path.relative_to(REPO) for path in (REPO / "port" / "n64" / "devtools").glob("*libdragon*.patch")]
        applied = [line for line in said if " git apply " in line]
        self.assertEqual(sorted(applied), sorted(f"n64/libdragon: git apply ~/halo-64/{path.as_posix()}" for path in patches))
        self.assertEqual([line for line in said if line not in applied], [
            "~: git clone https://github.com/JackTulli/halo-64 ~/halo-64",
            "n64: dpkg-deb -x gcc-toolchain-mips64-x86_64.deb toolchain-deb",
            f"n64: git clone -b preview {unix.LIBDRAGON_URL}", f"n64/libdragon: git checkout {unix.LIBDRAGON_COMMIT}",
            "n64/libdragon: make -j install tools-install", "~/n64/toolchain",
            f"n64: git clone {tiny3d}", f"n64: git -C tiny3d checkout {tiny3d_commit}", "n64: make -C tiny3d -j", "~/n64/toolchain",
            f"n64: git clone {unix.INVADER_URL}", f"n64: git -C invader checkout {unix.INVADER_COMMIT}",
            "n64: cp /path/to/your/xbox/maps/*.map ~/halo-64/build/xbox/disc/maps/",
            "halo-64: python3 tools/n64_build.py", "~/n64/toolchain ~/n64/invader/src/tag/hek/definition",
            "halo-64: ninja -f build/n64/build.ninja"])
        self.assertLess(max(map(said.index, applied)), said.index("n64/libdragon: make -j install tools-install"))
        self.assertGreater(min(map(said.index, applied)), said.index(f"n64/libdragon: git checkout {unix.LIBDRAGON_COMMIT}"))


def made_up(seed, objects=False, batches=20, hills=0):
    """a sight table of no level, with the objects' part or without, as tools/n64/level_sight.py makes one; hills: the far
    hills' cells in that part"""
    cells, rows, row_bytes = (2, 3, 2), 3, (batches + 7) // 8
    table = struct.pack(">4s2HI6f6H", b"H64V", 1, batches, seed, *[0.0] * 3, *[0.25] * 3, *cells, rows, row_bytes, 0)
    table += bytes(cell % (rows + 1) for cell in range(12)) + bytes([seed]) * (rows * row_bytes)
    if not objects:
        return table
    table = table[:4] + b"\0\2" + table[6:]
    pieces, ground = [[0, 0, 0, 64, 64, 64]] * 3, {(0, 0): [0, 0, 0, 768, 768, 90], (1, 2): [768, 1536, 0, 1536, 2304, 90]}
    raw = struct.pack("<5i3f", *cells, len(pieces) + len(ground) + hills, 2, *[0.0] * 3) + b"".join(
        struct.pack("<i", cell) + bytes([seed]) * ((len(pieces) + len(ground) + hills + 7) // 8) for cell in (1, 7))
    return table + bytes(-len(table) % 4) + level_sight.objects_part(raw, table, pieces, (0.0, 0.0), (2, 3), ground,
                                                                    hills=(0x89ABCDEF, [([0, 0, 0, 64, 64, 64], [])] * hills))


CURL = r"""#!/bin/bash
# GitHub's release page: this file's folder
case " $* " in *" --proto =https "*" -- https://github.com/"*/releases/download/*) ;; *) echo "curl: not so: $*" >&2; exit 2 ;; esac
while [ "$1" != -- ]; do [ "$1" = -o ] && out=$2; shift; done
page=$(dirname "$0")/page/${2##*/}
[ -f "$page" ] || { printf 'a line\ncurl: (22) The requested URL returned error: 404\n' >&2; exit 22; }
cp "$page" "$out"
"""


class SightTableTests(Repository):
    """made-up tables: nothing here comes from a map"""
    TABLES = {"wizard.vis": made_up(1, True), "wizard-low.vis": made_up(2), "prisoner.vis": made_up(3, True, batches=900)}

    def setUp(self):
        super().setUp()
        self.addCleanup(patch.stopall)
        self.folder = self.repo.parent
        self.pinned, self.out = self.folder / "sight_tables.txt", self.folder / "fetched"
        shutil.copy(sight_tables.PINNED, self.pinned)
        patch.object(sight_tables, "PINNED", self.pinned).start()
        self.page = self.folder / "bin" / "page"
        self.page.mkdir(parents=True)
        curl = self.page.parent / "curl"
        curl.write_text(CURL)
        curl.chmod(0o755)
        patch.object(sight_tables, "git", self.git).start()
        patch.dict(os.environ, {"GITHUB_ACTIONS": "true", "PATH": f"{curl.parent}:{os.environ['PATH']}"}).start()
        (self.repo / "tools" / "n64" / "level.py").write_text("the converter")
        self.commit("a converter")

    def make(self, tables=None):
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        for name, data in (tables or self.TABLES).items():
            (folder / name).write_bytes(data)
        with contextlib.redirect_stderr(io.StringIO()) as said:
            path = sight_tables.make(folder, "main", self.page)
        return path, said.getvalue()

    def pin(self, entries, files=None):
        """a zip with any entries, named rightly in the text"""
        self.make()
        path = self.page / "planted.zip"
        with zipfile.ZipFile(path, "w") as archive:
            for name, data in entries:
                with warnings.catch_warnings(action="ignore"):
                    archive.writestr(name, data)
        lines = {"zip": f"{sight_tables.PAGE}/{path.name}", "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                 "files": files or len(entries), "converter": self.git("rev-parse", "main")}
        self.pinned.write_text("".join(f"{name}: {value}\n" for name, value in lines.items()))

    def fetch(self, kind="nightly", without=False):
        """(maps with a table, or None when the build stops; what was said)"""
        shutil.rmtree(self.out, ignore_errors=True)
        with contextlib.redirect_stderr(io.StringIO()) as said:
            try:
                maps = sight_tables.fetch(kind, self.out, without)
            except SystemExit as stop:
                self.assertTrue(stop.code)
                maps = None
        if not maps:
            self.assertFalse(self.out.exists())
        return maps, said.getvalue()

    def stops(self, wrong):
        """a zip that is named stops every build, whatever is ticked, and the run says what to repair"""
        for kind, without in (("nightly", False), ("stable", False), ("stable", True)):
            maps, said = self.fetch(kind, without)
            self.assertIsNone(maps)
            self.assertRegex(said, "^::error::sight tables: .*\n$")
            self.assertIn(wrong, said)
            self.assertIn('until tools/release/sight_tables.txt names a right zip or says "zip: none"', said)

    def test_what_the_repository_names_is_well_formed(self):
        with patch.object(sight_tables, "PINNED", REPO / "tools" / "release" / "sight_tables.txt"):
            sight_tables.pinned()

    def test_made_uploaded_and_fetched(self):
        path, _ = self.make()
        checksum = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertEqual(path.name, f"sight-tables-{checksum[:8]}.zip")
        self.assertEqual(sight_tables.pinned(), {"zip": f"{sight_tables.PAGE}/{path.name}", "sha256": checksum, "files": "3",
                                                 "converter": self.git("rev-parse", "main")})
        self.assertTrue(self.pinned.read_text().startswith("# "))
        for kind in ("nightly", "stable"):
            self.assertEqual(self.fetch(kind), (2, ""))
            self.assertEqual({file.name: file.read_bytes() for file in self.out.iterdir()}, self.TABLES)
        # the same tables make the same zip; it goes beside their folder
        self.assertEqual(self.make()[0], path)
        self.assertEqual(sight_tables.make(self.out, "main"), self.folder.resolve() / path.name)

    def test_what_does_not_go_into_a_zip(self):
        # (the PC maps' too: their cartridge is in the package)
        self.make({**self.TABLES, "icefields.vis": made_up(4)})
        self.assertEqual(self.fetch()[0], 3)
        for name, data in (("bloodgulch.map", b"daeh"), ("nowhere.vis", made_up(1)), ("wizard.vis", b"daeh")):
            with self.subTest(name), self.assertRaises(SystemExit):
                self.make({name: data})

    def test_a_whole_table(self):
        """its own numbers give its length"""
        for table in (*self.TABLES.values(), made_up(4, True, hills=81)):
            self.assertTrue(sight_tables.whole(table))
            for wrong in (table + b"\0", table[:-1], table[:46], b"", b"H64T" + table[4:],
                          # (as convert.py puts it on a cartridge)
                          table[:4] + b"\0\3" + table[6:],
                          # fewer batches, more cells, a cell with a row that is not there
                          table[:6] + b"\0\1" + table[8:], table[:37] + b"\3" + table[38:], table[:50] + b"\4" + table[51:]):
                self.assertFalse(sight_tables.whole(wrong))
        table = made_up(1, True)
        part = len(made_up(1)) + 3 & ~3
        for at in (1, 3, 5, 7, 20, 21, 23):
            self.assertFalse(sight_tables.whole(table[:part + at] + bytes([table[part + at] + 9]) + table[part + at + 1:]))
        # (a count of the hills' cells that the rows have no room for, or too much)
        table = made_up(4, True, hills=81)
        for wrong in 0, 72, 90, 65535:
            self.assertFalse(sight_tables.whole(table[:part + 22] + struct.pack(">H", wrong) + table[part + 24:]))

    def test_no_tables_named(self):
        self.pinned.write_text("# nothing yet\nzip: none\n")
        for kind, without in (("nightly", False), ("stable", True)):
            maps, said = self.fetch(kind, without)
            self.assertEqual(maps, 0)
            self.assertRegex(said, "^::warning::.*names no sight tables: built without")
        maps, said = self.fetch("stable")
        self.assertIsNone(maps)
        self.assertRegex(said, "^::error::.*A stable version needs them")

    def test_a_zip_that_cannot_be_fetched(self):
        self.make()[0].unlink()
        self.stops("cannot be fetched (curl: (22) The requested URL returned error: 404)")

    def test_a_zip_that_is_too_large(self):
        path, _ = self.make()
        with patch.object(sight_tables, "LARGEST_ZIP", path.stat().st_size - 1):
            self.stops("is too large")

    def test_an_address_elsewhere(self):
        self.make()
        right = self.pinned.read_text()
        for address in ("http://github.com/a/b/releases/download/c/d.zip", "https://github.com.example.com/a/b/releases/download/c/d.zip",
                        "https://example.com/https://github.com/a/b/releases/download/c/d.zip", "https://github.com/a/b/raw/main/d.zip",
                        "https://github.com/a/b/releases/download/../../../d.zip", "file:///etc/hosts", "-o/tmp/a"):
            self.pinned.write_text(re.sub("(?m)^zip: .*$", f"zip: {address}", right))
            with patch.object(sight_tables, "download", side_effect=AssertionError("asked for it")):
                self.stops("is no file of a release page on GitHub")

    def test_another_file_stops_every_build(self):
        path, _ = self.make()
        path.write_bytes(path.read_bytes() + b"\n")
        with patch.object(sight_tables, "unpacked", side_effect=AssertionError("unpacked before its hash was right")):
            self.stops("another SHA-256")

    def test_a_wrong_text_stops_every_build(self):
        self.make()
        right = self.pinned.read_text()
        for line, wrong in (("files: 3", "files: many"), ("files: 3", ""), ("sha256: ", "sha256: 0"), ("converter: ", "converter: main ")):
            self.pinned.write_text(right.replace(line, wrong))
            self.stops("is not as sight_tables.py make writes it")

    def test_a_zip_with_other_files_stops_every_build(self):
        table = made_up(1)
        for entries, files, wrong in (
                ([("../wizard.vis", table)], 1, "is not <map>"), ([("maps/wizard.vis", table)], 1, "is not <map>"),
                ([("/wizard.vis", table)], 1, "is not <map>"), ([("wizard.vis\n", table)], 1, "is not <map>"),
                ([("wizard.map", b"daeh")], 1, "is not <map>"), ([("nowhere.vis", table)], 1, "is of no map"),
                ([("wizard.vis", b"daeh")], 1, "is not a whole sight table"), ([("wizard.vis", table + b"\0")], 1, "is not a whole sight table"),
                ([("wizard.vis", table), ("prisoner.vis", table), ("carousel.vis", table)], 1, "3 files for 1"),
                ([("wizard.vis", table), ("wizard.vis", table)], 2, "is there twice"),
                ([("wizard.vis", table), ("prisoner.vis", table)], 1, "2 tables, not 1"), ([("wizard.vis", table)], 2, "1 tables, not 2")):
            with self.subTest(entries[0][0], files=files):
                self.pin(entries, files)
                self.stops(wrong)
        self.pin([("wizard.vis", table)])
        self.assertEqual(self.fetch()[0], 1)
        with patch.object(sight_tables, "LARGEST", len(table) - 1):
            self.stops("is not a whole sight table")

    def test_the_converter_is_what_level_py_imports(self):
        files = sight_tables.converter()
        for name in ("level", "level_panels", "level_sight", "convert", "decimate", "terrain_tiles", "xboxmap"):
            self.assertIn(f"tools/n64/{name}.py", files)
        # (only convert.py's)
        self.assertNotIn("tools/n64/sounds.py", files)

    def test_a_converter_that_changed_since(self):
        def changed():
            with contextlib.redirect_stdout(io.StringIO()) as said, patch.object(sys, "argv", ["sight_tables.py", "changed"]):
                sight_tables.main()
            return said.getvalue().splitlines()

        self.make()
        (self.repo / "tools" / "n64" / "sounds.py").write_text("no part of it")
        self.commit("something else")
        self.assertEqual(self.fetch(), (2, ""))
        self.assertEqual(changed(), ["nothing: the tables fit"])
        (self.repo / "tools" / "n64" / "decimate.py").write_text("another part of it")
        self.commit("the converter")
        maps, said = self.fetch("stable")
        self.assertEqual(maps, 2)
        self.assertRegex(said, r"^::warning::.*tools/n64/decimate\.py changed")
        self.assertEqual(changed(), ["tools/n64/decimate.py"])
        self.pinned.write_text(self.pinned.read_text().replace(self.git("rev-parse", "main~2"), "0" * 40))
        self.assertRegex(self.fetch()[1], "^::warning::.*nobody knows what changed")
        self.assertRegex(changed()[0], "a commit that is not here: make them all")
        self.pinned.write_text("zip: none")
        self.assertRegex(changed()[0], "names no tables: make them all")

    def test_their_page_is_no_version(self):
        """the release page's own tag"""
        before = versions.plan("nightly", day="20261229", repo=self.repo)
        self.git("tag", "sight-tables", "main")
        self.assertEqual(versions.plan("nightly", day="20261229", repo=self.repo), before)
        with patch.object(notes, "git", self.git), patch.object(notes, "main_commit", lambda tag: versions.main_commit(tag, self.repo)):
            self.assertIn("## New since v0.8.0\n", notes.notes("nightly", before[1], pulls={}))


class PackageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.programs, self.tools = self.folder / "programs", self.folder / "tools"
        for place in check_package.PROGRAMS.values():
            for name, start in {"halo.elf": "", "halo.elf.stripped": "\x7fELF", "halo.elf.sym": "SYMT", "halo.msym": "MSYM",
                                "bots.dso": "DSO1"}.items():
                self.write(self.programs / place / name, f"{start}\0{place} {name}")
        for name in (*check_package.package.TOOLS, *getattr(check_package.package, "OWN_TOOLS", ())):
            self.write(self.tools / "tools" / f"{name}.exe", "MZ\0" + name)
        for name in check_package.package.CE_TOOLS:
            self.write(self.tools / "ce-tools" / f"{name}.exe", "MZ\0" + name)
        for name in ("tools/libdragon-LICENSE.md", "invader/LICENSE.md", "invader/src/tag/hek/definition/actor.json",
                     "online-kit/README.txt", "online-kit/link/licenses/a-LICENSE.txt"):
            self.write(self.tools / name, name)
        self.write(self.tools / "invader/src/bitmap/p8/p8_palette", "\0" * 1024)
        self.write(self.tools / "online-kit/link/halo64-link", "\x7fELF\0")
        self.version = check_package.unix.VERSION
        library = io.BytesIO()
        with zipfile.ZipFile(library, "w") as archive:
            archive.writestr("os.pyc", b"\0")
        self.files = {**check_package.expected(self.programs, self.tools, self.version),
                      "Halo64RomBuilder.exe": b"MZ\0", "README.txt": b"read", "_internal/base_library.zip": library.getvalue(),
                      "_internal/python314.dll": b"MZ\0", "_internal/_tcl_data/tzdata/Europe/Oslo": b"text",
                      "_internal/sv_ttk/theme/dark.png": b"\x89PNG\r\n\x1a\n\0", "_internal/sv_ttk/py.typed": b""}

    @staticmethod
    def write(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def check(self, version=None, tables=None):
        path = self.folder / "Halo64RomBuilder.zip"
        with zipfile.ZipFile(path, "w") as archive:
            for name, data in self.files.items():
                archive.writestr(f"Halo64RomBuilder/{name}", data)
        return check_package.check(path, self.programs, self.tools, version or self.version, tables)

    def test_a_right_package(self):
        self.assertEqual(self.check(), [])

    def test_a_file_that_is_not_on_the_list(self):
        rom = bytes.fromhex("37804012") + bytes(60)
        inner = io.BytesIO()
        with zipfile.ZipFile(inner, "w") as archive:
            archive.writestr("bloodgulch.map", b"daeh")
        for name, data in {"_internal/payload/maps/bloodgulch.map": b"cut", "_internal/halo.xiso": b"x", "halo.txt": b"x",
                           "_internal/payload/online-kit/halo-online.v64": rom, "_internal/payload/art/hudzoom/more.bin": rom,
                           "_internal/payload/maps.zip": inner.getvalue(), "_internal/base_library.zip": inner.getvalue(),
                           "_internal/_tk_data/images/logo.gif": rom, "_internal/PIL/_imaging.pyd": rom,
                           "_internal/_tcl_data/tzdata/Europe/Oslo": rom, "../outside.dll": b"MZ",
                           # (the right name and kind, but nothing that was built)
                           "_internal/payload/elf/online/more.dso": b"DSO1", "_internal/payload/online-kit/more.txt": b"x"}.items():
            with self.subTest(name), patch.dict(self.files, {name: data}):
                self.assertEqual(len(self.check()), 1)
                self.assertIn(name, self.check()[0])

    def test_a_map_or_a_rom_in_our_own_folders(self):
        """built, committed or in the kit, so the same in both, but nothing that belongs there"""
        rom, disc = bytes.fromhex("80371240") + bytes(60), bytes(64)
        expected = check_package.expected
        for name, data in {"art/hudzoom/bloodgulch.map": b"daeh", "art/hudzoom/zoom20.bin": rom, "art/gametype/more.png": rom,
                           "invader/src/tag/hek/definition/more.json": disc, "invader/src/bitmap/p8/p8_palette": rom,
                           "online-kit/halo-online.z64": rom, "online-kit/maps/a.txt": rom, "online-kit/link/halo64-link": rom,
                           "online-kit/more.iso": disc, "elf/online/more.dso": rom, "elf/online/maps.zip": b"PK\3\4"}.items():
            name = "_internal/payload/" + name
            with (self.subTest(name), patch.dict(self.files, {name: data}),
                  patch.object(check_package, "expected", lambda *a, extra={name: data}: {**expected(*a), **extra})):
                self.assertEqual(len(self.check()), 1)
                self.assertRegex(self.check()[0], f"{name} is not (on the list|what its name says)")

    def test_another_program_tool_version_or_port_json(self):
        for name in ("elf/online/halo.elf.sym", "bin/mkasset.exe", "invader/src/bitmap/p8/p8_palette", "port.json"):
            name = "_internal/payload/" + name
            with patch.dict(self.files, {name: self.files[name] + b"\n"}):
                self.assertIn(f"{name} is not the one that was built", self.check())
        with patch.dict(self.files, {"_internal/payload/version.txt": b"0.1.0\n"}):
            self.assertIn("0.1.0", self.check()[-1])
        self.assertIn("not 9.9.9", self.check("9.9.9")[-1])

    def test_the_campaign_s_edits(self):
        """without them campaign.py goes on, and the level has other squads: wanted, and the ones of this repository"""
        name = "_internal/campaign_edits/a30.json"
        self.assertEqual(self.files[name], (check_package.REPO / "campaign_edits" / "a30.json").read_bytes())
        with patch.dict(self.files, {name: b"{}"}):
            self.assertEqual(self.check(), [f"{name} is not the one that was built"])
        del self.files[name]
        self.assertEqual(self.check(), [f"no {name}"])

    def test_a_tool_of_our_own(self):
        """package_rombuilder.py's OWN_TOOLS, which it copies beside libdragon's: wanted, and the one that was built"""
        name = "_internal/payload/bin/a-tool.exe"
        self.write(self.tools / "tools" / "a-tool.exe", "MZ\0a tool")
        with patch.dict(self.files, {name: b"MZ\0a tool"}):
            self.assertEqual(self.check(), [f"{name} is not on the list of what may be in the package"])
            own = (*getattr(check_package.package, "OWN_TOOLS", ()), "a-tool")
            with patch.object(check_package.package, "OWN_TOOLS", own, create=True):
                self.assertEqual(self.check(), [])
                self.files[name] += b"\n"
                self.assertEqual(self.check(), [f"{name} is not the one that was built"])
                del self.files[name]
                self.assertEqual(self.check(), [f"no {name}"])

    def test_sight_tables(self):
        """only the ones that were fetched, and all of them"""
        tables, where = self.folder / "tables", "_internal/payload/sight_tables/"
        fetched = {where + name: made_up(seed, True) for seed, name in enumerate(("wizard.vis", "wizard-low.vis"))}
        tables.mkdir()
        with patch.dict(self.files, fetched):
            self.assertEqual(self.check(tables=tables), [f"{name} is not on the list of what may be in the package" for name in fetched])
        for name, data in fetched.items():
            (tables / name.rpartition("/")[2]).write_bytes(data)
        self.assertEqual(self.check(tables=tables), [f"no {name}" for name in sorted(fetched)])
        with patch.dict(self.files, fetched):
            self.assertEqual(self.check(tables=tables), [])
            with patch.dict(self.files, {where + "prisoner.vis": made_up(5)}):
                self.assertEqual(self.check(tables=tables), [f"{where}prisoner.vis is not on the list of what may be in the package"])
            with patch.dict(self.files, {where + "wizard.vis": made_up(6, True)}):
                self.assertEqual(self.check(tables=tables), [f"{where}wizard.vis is not the one that was built"])
        # (one that was fetched, and should not have been)
        for name, data, wrong in (("wizard.map", b"daeh", "on the list"), ("wizard.vis", made_up(7)[:-1], "what its name says")):
            (tables / name).write_bytes(data)
            with patch.dict(self.files, {**fetched, where + "wizard.vis": (tables / "wizard.vis").read_bytes(), where + name: data}):
                self.assertRegex("\n".join(self.check(tables=tables)), f"{name} is not {wrong}")
            (tables / name).unlink()

    def test_a_missing_file(self):
        for name in ("_internal/payload/bin/mkasset.exe", "Halo64RomBuilder.exe"):
            with patch.dict(self.files):
                del self.files[name]
                self.assertEqual(self.check(), [f"no {name}"])


@unittest.skipIf(sys.platform == "win32", "the stand-ins are scripts")
class WindowsToolsTests(unittest.TestCase):
    """a user's name with any letters is in the paths that the tools get"""

    # a tool as Windows starts it: without the manifest (the file beside it) its paths come in the code page
    TOOL = """import os, sys
from pathlib import Path
tool, arguments = Path(sys.argv[0]), sys.argv[1:]
if not tool.with_suffix(".manifest").exists():
    arguments = [a.encode("cp1252", "replace").decode("cp1252") for a in arguments]
last = Path(arguments[-1])
if tool.name == "horizon":
    sys.exit(f"{arguments[0]}: " + ("not a level for this tool" if Path(arguments[0]).is_file() else "Invalid argument"))
if not last.exists():
    sys.exit(f"cannot open {last}")
made = {"mksprite": ".sprite", "audioconv64": ".wav64", "mkasset": ".bin"}
if tool.name in made:
    (Path(arguments[arguments.index("-o") + 1]) / last.name).with_suffix(made[tool.name]).write_bytes(b"made")
elif tool.name == "mkdfs":
    Path(arguments[0]).write_bytes(b"files")
elif tool.name == "n64tool":
    Path(arguments[arguments.index("--output") + 1]).write_bytes(b"rom")
else:
    last.write_bytes(last.read_bytes() + b"!")
"""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()
        self.names = (*check_package.package.TOOLS, *check_package.package.OWN_TOOLS)

    def stand_in(self, path, code):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code)
        path.chmod(0o755)

    def test_a_tool_that_reads_the_code_page_alone_is_found(self):
        for name in self.names:
            self.stand_in(self.folder / name, f"#!{sys.executable}\n{self.TOOL}")
            (self.folder / f"{name}.manifest").touch()
        self.assertEqual(check_tools.check(self.folder), [])
        for name in self.names:
            (self.folder / f"{name}.manifest").unlink()
            with self.subTest(name):
                # (ed64romconfig's ROM is n64tool's, which needs the files of mkdfs)
                self.assertRegex(check_tools.check(self.folder)[0], f"^{name} did not do its work in .*Łukasz")
            (self.folder / f"{name}.manifest").touch()
        self.stand_in(self.folder / "mksprite", "#!/bin/sh\n")
        self.assertRegex(check_tools.check(self.folder)[0], "^mksprite did not do its work")
        (self.folder / "mkdfs").unlink()
        self.assertIn("mkdfs did not start", " ".join(check_tools.check(self.folder)))

    def test_the_build_gives_each_tool_the_manifest(self):
        """build_windows_tools.sh with stand-ins for the compilers, which link what they are given"""
        source, bin_ = self.folder / "libdragon", self.folder / "bin"
        for name in ("tools/manifest.rc", "include/a.h", "src/a.c", "LICENSE.md"):
            (source / name).parent.mkdir(parents=True, exist_ok=True)
            (source / name).write_text("manifest" if name.endswith(".rc") else "")
        # (left there by a build on this system)
        (source / "tools" / "manifest.o").write_text("old")
        self.stand_in(bin_ / "x86_64-w64-mingw32-windres", '#!/bin/sh\ncat "$1" > "$5"\n')
        self.stand_in(bin_ / "nproc", "#!/bin/sh\necho 1\n")
        link = 'for a; do case "$a" in *.o) cat "$a" ;; esac; done'
        self.stand_in(bin_ / "x86_64-w64-mingw32-gcc", f'#!/bin/sh\nfor a; do [ "$b" = -o ] && out=$a; b=$a; done\n{{ {link}; }} > "$out"\n')
        # (make MANIFEST=<file> tool...: each tool's own folder, but for two)
        self.stand_in(bin_ / "make", """#!/bin/sh
for a; do case "$a" in
MANIFEST=*) manifest=${a#*=} ;;
n64tool | ed64romconfig) cat /dev/null $manifest > $a.exe ;;
*=* | -*) ;;
*) mkdir -p $a; cat /dev/null $manifest > $a/$a.exe ;;
esac; done
""")
        subprocess.run(["bash", str(REPO / "tools" / "n64" / "build_windows_tools.sh"), str(source), str(self.folder / "out")],
                       check=True, capture_output=True, env={**os.environ, "PATH": f"{bin_}{os.pathsep}{os.environ['PATH']}"})
        self.assertEqual({path.stem: path.read_text() for path in (self.folder / "out").glob("*.exe")}, dict.fromkeys(self.names, "manifest"))

    def test_the_release_tries_the_tools_of_its_package(self):
        script = (REPO / "tools" / "release" / "package_windows.ps1").read_text("utf-8")
        self.assertRegex(script, r'(?m)^python tools/release/check_tools\.py "\$Out/Halo64RomBuilder/_internal/payload/bin"\nif \(\$LASTEXITCODE\) \{ throw ')


if __name__ == "__main__":
    unittest.main()
