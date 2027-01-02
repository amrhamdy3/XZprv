# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The count line has to be checkable by the person reading it.

`scripts/update_test_count.py` writes one line into `docs/status.md` naming a
commit and a set of numbers. For a day that line named `4d6e298`, a commit that
has never existed in this repository: the numbers were real, the anchor was not,
and the result looked verifiable while being impossible to check. These tests
are what stops that happening again.

Three claims, tested separately:

* the commit named in the file that is on main right now is a commit this
  repository actually holds, and a remote holds it too when the clone knows one;
* the script refuses to anchor the line to a commit no remote carries, so the
  local-only case cannot be written in the first place;
* the same script accepts a commit once it has been pushed, so the refusal is a
  check and not a wall.

The git fixtures here are local: a bare repository on disk stands in for the
remote. Nothing in this file contacts GitHub.
"""

import importlib.util
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "update_test_count.py"
# A source archive carries the package and its tests, not the repository's docs,
# scripts, requirements or workflows. The tests below read those, so they skip in
# an unpacked sdist rather than failing on a file the archive never had.
REPO_ONLY = (
    (ROOT / "docs").is_dir()
    and (ROOT / "scripts").is_dir()
    and (ROOT / "requirements").is_dir()
    and (ROOT / ".github" / "workflows").is_dir()
)
REPO_ONLY_REASON = "reads files a source archive does not carry"

STATUS = ROOT / "docs" / "status.md"
ANCHOR = re.compile(r"^Measured at `([0-9a-f]{7,40})`", re.MULTILINE)


def load_script():
    """The script as a module, so its refusals can be tested directly."""

    spec = importlib.util.spec_from_file_location("update_test_count", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(worktree: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=str(worktree), capture_output=True, text=True)


def deepen(worktree: Path) -> bool:
    """Full history, or False when this clone is shallow and cannot be deepened.

    CI checks out one commit, so the commit the line names is not in the clone at
    all and neither ancestry check below can say anything. Fetching the history is
    what makes these tests mean something there; where that is impossible the tests
    skip rather than fail, because a shallow clone is not evidence of a bad anchor.
    """

    shallow = git(worktree, "rev-parse", "--is-shallow-repository")
    if shallow.returncode != 0:
        return False
    if shallow.stdout.strip() != "true":
        return True
    return git(worktree, "fetch", "--quiet", "--unshallow").returncode == 0


def commit_a_file(worktree: Path, name: str = "a.txt", text: str = "one\n") -> None:
    (worktree / name).write_text(text, encoding="utf-8")
    git(worktree, "add", name)
    committed = git(
        worktree,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-q",
        "-m",
        f"add {name}",
    )
    if committed.returncode != 0:
        raise AssertionError(f"could not commit in the fixture: {committed.stderr}")


class ThePublishedAnchorTest(unittest.TestCase):
    """What is written in the file, read as a reader would read it."""

    def setUp(self):
        if not deepen(ROOT):
            self.skipTest("this clone is shallow and could not be deepened to check the anchor")
        self.anchors = ANCHOR.findall(STATUS.read_text(encoding="utf-8"))
        self.assertEqual(
            len(self.anchors), 1, "docs/status.md should carry exactly one 'Measured at' line"
        )
        self.anchor = self.anchors[0]

    def test_the_anchor_is_in_this_repositorys_history(self):
        # Objects can linger in a clone after the commits that used them are
        # unreachable, so existing is not the claim: the anchor has to be on the
        # history a reader of main can walk.
        found = git(ROOT, "merge-base", "--is-ancestor", self.anchor, "HEAD")
        self.assertEqual(
            found.returncode,
            0,
            f"docs/status.md names {self.anchor}, which is not in this repository's history. "
            "A reader cannot check what the count was measured on.",
        )

    def test_the_anchor_is_published_when_the_remote_can_be_asked(self):
        # The stronger claim, and the one the bug was about. It needs the remote
        # to answer, so a machine without network skips rather than fails: the
        # local history check above still runs everywhere.
        remotes = [line.strip() for line in git(ROOT, "remote").stdout.splitlines() if line.strip()]
        if not remotes:
            self.skipTest("this clone has no remote to check the anchor against")
        tips = []
        for remote in remotes:
            listed = git(ROOT, "ls-remote", "--heads", remote)
            if listed.returncode != 0:
                self.skipTest(f"could not reach {remote} to check the anchor")
            for line in listed.stdout.splitlines():
                parts = line.split("\t")
                if len(parts) == 2:
                    tips.append(parts[0].strip())
        self.assertTrue(tips, "the remotes reported no branch tips")
        for tip in tips:
            if git(ROOT, "merge-base", "--is-ancestor", self.anchor, tip).returncode == 0:
                return
        self.fail(
            f"docs/status.md names {self.anchor}, which no branch on any remote contains. "
            "Push the commit the count was measured on, then measure again."
        )


@unittest.skipUnless(REPO_ONLY, REPO_ONLY_REASON)
class TheAnchorRefusalTest(unittest.TestCase):
    """The script's own check, exercised on repositories built for the test."""

    def setUp(self):
        self.module = load_script()
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "work"
        self.root.mkdir()
        initialized = git(self.root, "init", "-q", "-b", "main")
        self.assertEqual(initialized.returncode, 0, initialized.stderr)

    def test_a_commit_on_no_remote_is_refused(self):
        commit_a_file(self.root)
        with self.assertRaises(self.module.CountError) as caught:
            self.module.anchor_of(self.root)
        self.assertIn("is on no remote", str(caught.exception))

    def test_a_commit_is_accepted_once_a_remote_holds_it(self):
        origin = Path(self.temporary.name) / "origin.git"
        created = git(self.root, "init", "-q", "--bare", str(origin))
        self.assertEqual(created.returncode, 0, created.stderr)
        commit_a_file(self.root)
        added = git(self.root, "remote", "add", "origin", str(origin))
        self.assertEqual(added.returncode, 0, added.stderr)
        pushed = git(self.root, "push", "-q", "origin", "main")
        self.assertEqual(pushed.returncode, 0, pushed.stderr)
        fetched = git(self.root, "fetch", "-q", "origin")
        self.assertEqual(fetched.returncode, 0, fetched.stderr)

        anchor = self.module.anchor_of(self.root)

        head = git(self.root, "rev-parse", "--short", "HEAD").stdout.strip()
        self.assertEqual(anchor, head)
        self.assertNotEqual(anchor, "")

    def test_a_dirty_tree_is_refused(self):
        origin = Path(self.temporary.name) / "origin.git"
        git(self.root, "init", "-q", "--bare", str(origin))
        commit_a_file(self.root)
        git(self.root, "remote", "add", "origin", str(origin))
        git(self.root, "push", "-q", "origin", "main")
        git(self.root, "fetch", "-q", "origin")
        (self.root / "a.txt").write_text("changed\n", encoding="utf-8")

        with self.assertRaises(self.module.CountError) as caught:
            self.module.anchor_of(self.root)
        self.assertIn("uncommitted changes", str(caught.exception))

    def test_the_written_line_names_the_commit_it_was_given(self):
        numbers = {
            "total": 820,
            "passed": 773,
            "skipped": 47,
            "needs_binary": 45,
            "needs_display": 2,
        }
        document = "Measured at `abc1234`: old numbers.\n"
        written = self.module.rewrite(document, numbers, "def5678")
        self.assertIn("Measured at `def5678`: 820 tests", written)
        self.assertNotIn("abc1234", written)


if __name__ == "__main__":
    unittest.main()
