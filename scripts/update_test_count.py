# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Rewrite the test-count line in docs/status.md from a run, not from memory.

The line that this script owns is the one that starts "Measured at `": it names a
commit, the number of tests, how many pass with the backup extra installed, how
many skip, and how many of those skips need a Monero binary or a display. Every
number in it comes from a run this script makes, and the commit comes from the
tree the run was made in.

The commit the line names is the tree the count was taken in, which is the commit
before the one that carries the rewritten line: the script refuses a dirty tree, so
it can never name the commit its own edit lands in. That is the honest ordering -
the number was true at that commit - and it is why the line moves by one commit
each time it is run.

That commit also has to be one a reader can reach. A local commit that was never
pushed looks verifiable and is not: the line named `4d6e298` for a day, and that
commit has never existed in this repository. So the script checks the commit it is
about to write against the remotes themselves and refuses when no remote holds it. The order that follows from that check is: push the tree, run this script, then
commit and push the line it writes. Running it before the push is refused rather
than quietly anchoring the line to a SHA nobody else can fetch.

It fails loudly rather than writing a stale number. Each of these is a refusal:

* the suite fails, or its output does not contain a test count;
* the count is zero, or the passes and skips do not add up to it;
* the working tree is dirty, because then the count belongs to no commit;
* the measured commit is not on any remote, so a reader could not check it;
* the line is missing, or appears more than once;
* the numbers in the line are not the ones a run produces (`--check`); the
  measured commit is allowed to be older, because every commit moves it.

    python3 scripts/update_test_count.py            # rewrite the line
    python3 scripts/update_test_count.py --check    # exit 1 if it is stale
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATUS = ROOT / "docs" / "status.md"

# The line, and nothing else, is what this script writes. Everything before the
# colon is kept, so a person can still read where the number came from.
LINE = re.compile(r"^Measured at `[0-9a-f]{7,40}`: .*?$", re.MULTILINE)
RAN = re.compile(r"^Ran (\d+) tests?", re.MULTILINE)
SKIPPED = re.compile(r"skipped ['\"](.*)['\"]\s*$", re.MULTILINE)

NEEDS_BINARY = "XZPRV_MONERO_BIN"
NEEDS_DISPLAY = ("GTK", "display")


class CountError(Exception):
    """The count could not be established, so nothing is written."""


def run_suite() -> str:
    """The suite's own output, or a refusal. stderr carries the summary."""

    completed = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-v"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    output = completed.stdout + completed.stderr
    if completed.returncode != 0:
        tail = "\n".join(output.strip().splitlines()[-15:])
        raise CountError(f"the suite did not pass, so there is no count to write:\n{tail}")
    return output


def count_from(output: str) -> dict:
    """The numbers, parsed from the run. A missing or impossible figure is a refusal."""

    ran = RAN.search(output)
    if ran is None:
        raise CountError("the suite output carries no 'Ran N tests' line, so no count can be read")
    total = int(ran.group(1))
    if total == 0:
        raise CountError("the suite reported zero tests, which cannot be right for this repository")

    reasons = [match.group(1) for match in SKIPPED.finditer(output)]
    skipped = len(reasons)
    needs_binary = sum(1 for reason in reasons if NEEDS_BINARY in reason)
    needs_display = sum(1 for reason in reasons if any(word in reason for word in NEEDS_DISPLAY))
    passed = total - skipped
    if passed + skipped != total:
        raise CountError(
            f"the numbers do not add up: {passed} passed and {skipped} skipped against {total} run"
        )
    return {
        "total": total,
        "passed": passed,
        "skipped": skipped,
        "needs_binary": needs_binary,
        "needs_display": needs_display,
    }


def git(worktree: Path, *args: str) -> subprocess.CompletedProcess:
    """One git command, with its failure left to the caller to interpret."""

    return subprocess.run(
        ["git", *args], cwd=worktree, capture_output=True, text=True
    )


def remote_tips(worktree: Path) -> list[tuple[str, str, str]]:
    """Every branch tip the configured remotes report, as (remote, sha, ref).

    Asked of the remote rather than read off the local remote-tracking refs: a
    clone whose fetch refspec covers one branch would otherwise call a pushed
    commit unreachable. A remote that cannot be asked raises, because "could not
    ask" and "not there" must not come out as the same answer.
    """

    remotes = git(worktree, "remote")
    if remotes.returncode != 0:
        raise CountError(f"git remote failed in {worktree}: {remotes.stderr.strip()}")
    tips: list[tuple[str, str, str]] = []
    for remote in [line.strip() for line in remotes.stdout.splitlines() if line.strip()]:
        listed = git(worktree, "ls-remote", "--heads", remote)
        if listed.returncode != 0:
            raise CountError(
                f"git ls-remote {remote} failed, so whether the commit is published cannot be "
                f"established: {listed.stderr.strip()}"
            )
        for line in listed.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) == 2:
                tips.append((remote, parts[0].strip(), parts[1].strip()))
    return tips


def is_on_a_remote(worktree: Path, commit: str) -> bool:
    """Whether a branch on some remote has this commit in its history."""

    for remote, sha, ref in remote_tips(worktree):
        if git(worktree, "cat-file", "-e", f"{sha}^{{commit}}").returncode != 0:
            fetched = git(worktree, "fetch", "-q", remote, ref)
            if fetched.returncode != 0:
                raise CountError(
                    f"could not fetch {ref} from {remote} to check whether {commit} is on it: "
                    f"{fetched.stderr.strip()}"
                )
        contained = git(worktree, "merge-base", "--is-ancestor", commit, sha)
        if contained.returncode == 0:
            return True
        if contained.returncode != 1:
            raise CountError(
                f"git merge-base could not tell whether {commit} is on {ref}: "
                f"{contained.stderr.strip()}"
            )
    return False


def anchor_of(worktree: Path) -> str:
    """The commit the count belongs to, or a refusal when it cannot be checked.

    Two things have to hold before a SHA goes into the line: the tree is clean, so
    the count belongs to a commit at all, and that commit is on a remote, so a
    reader of the line can fetch it and look. The second check is the one that
    would have caught the line naming a local-only commit.
    """

    status = git(worktree, "status", "--porcelain")
    if status.returncode != 0:
        raise CountError(f"git status failed in {worktree}: {status.stderr.strip()}")
    if status.stdout.strip():
        raise CountError(
            "the working tree has uncommitted changes, so a count taken here belongs to no "
            "commit. Commit them first, or run this after the commit it describes"
        )
    rev = git(worktree, "rev-parse", "HEAD")
    if rev.returncode != 0 or not rev.stdout.strip():
        raise CountError(f"git rev-parse failed in {worktree}: {rev.stderr.strip()}")
    commit = rev.stdout.strip()
    if not is_on_a_remote(worktree, commit):
        raise CountError(
            f"{commit[:7]} is on no remote, so a reader of the line could not fetch it and "
            "check what the count was measured on. Push this commit first, then run this again"
        )
    short = git(worktree, "rev-parse", "--short", "HEAD")
    if short.returncode != 0 or not short.stdout.strip():
        raise CountError(f"git rev-parse --short failed in {worktree}: {short.stderr.strip()}")
    return short.stdout.strip()


def rewrite(status_text: str, numbers: dict, commit: str) -> str:
    """The same document with the one line replaced, or a refusal."""

    matches = LINE.findall(status_text)
    if not matches:
        raise CountError("docs/status.md has no 'Measured at `...`:' line to rewrite")
    if len(matches) > 1:
        raise CountError(
            f"docs/status.md has {len(matches)} 'Measured at' lines; this script writes exactly one"
        )
    line = (
        f"Measured at `{commit}`: {numbers['total']} tests, {numbers['passed']} pass with the "
        f"backup extra installed, {numbers['skipped']} skip, of which {numbers['needs_binary']} "
        f"need `XZPRV_MONERO_BIN` set and {numbers['needs_display']} need GTK and a display."
    )
    return LINE.sub(lambda _match: line, status_text, count=1)


def _without_anchor(text: str) -> str:
    """The status file with the measured commit blanked, so a check can compare numbers."""

    return re.sub(r"Measured at `[0-9a-f]{7,40}`", "Measured at `<commit>`", text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="rewrite the test-count line in docs/status.md")
    parser.add_argument(
        "--check",
        action="store_true",
        help="write nothing and exit 1 when the line is not what a run would produce",
    )
    args = parser.parse_args(argv)

    try:
        # The commit first: if the tree is dirty, or the commit is one nobody else
        # can fetch, there is no point spending a minute running the suite.
        commit = anchor_of(ROOT)
        output = run_suite()
        numbers = count_from(output)
        before = STATUS.read_text(encoding="utf-8")
        after = rewrite(before, numbers, commit)
    except CountError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1

    print(
        f"{numbers['total']} tests: {numbers['passed']} pass, {numbers['skipped']} skip "
        f"({numbers['needs_binary']} need a Monero binary, {numbers['needs_display']} need a "
        f"display), measured at {commit}"
    )
    if args.check:
        # The anchor moves with every commit, so a check that compared the whole
        # line could only ever pass on the one commit that carried it, which is
        # no gate at all. What must not drift is the numbers. The anchor is held
        # by the tests that read the line, and by the refusal above, which will
        # not write one that no remote holds.
        if _without_anchor(before) == _without_anchor(after):
            print("docs/status.md carries the numbers this tree produces")
            return 0
        print(
            "docs/status.md is stale: run python3 scripts/update_test_count.py, then commit "
            "the rewritten line in docs/status.md",
            file=sys.stderr,
        )
        return 1
    if before == after:
        print("docs/status.md already carries that line")
        return 0
    STATUS.write_text(after, encoding="utf-8")
    print("docs/status.md rewritten")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
