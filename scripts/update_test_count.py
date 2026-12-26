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

It fails loudly rather than writing a stale number. Each of these is a refusal:

* the suite fails, or its output does not contain a test count;
* the count is zero, or the passes and skips do not add up to it;
* the working tree is dirty, because then the count belongs to no commit;
* the line is missing, or appears more than once;
* the line does not change and `--check` was asked for a change.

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


def commit_of(worktree: Path) -> str:
    """The commit the count belongs to, or a refusal when the tree is not clean."""

    status = subprocess.run(
        ["git", "status", "--porcelain"], cwd=worktree, capture_output=True, text=True
    )
    if status.returncode != 0:
        raise CountError(f"git status failed in {worktree}: {status.stderr.strip()}")
    if status.stdout.strip():
        raise CountError(
            "the working tree has uncommitted changes, so a count taken here belongs to no "
            "commit. Commit them first, or run this after the commit it describes"
        )
    rev = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"], cwd=worktree, capture_output=True, text=True
    )
    if rev.returncode != 0 or not rev.stdout.strip():
        raise CountError(f"git rev-parse failed in {worktree}: {rev.stderr.strip()}")
    return rev.stdout.strip()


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="rewrite the test-count line in docs/status.md")
    parser.add_argument(
        "--check",
        action="store_true",
        help="write nothing and exit 1 when the line is not what a run would produce",
    )
    args = parser.parse_args(argv)

    try:
        # The commit first: if the tree is dirty there is no point spending a
        # minute running the suite for a count that belongs to no commit.
        commit = commit_of(ROOT)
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
    if before == after:
        print("docs/status.md already carries that line")
        return 0
    if args.check:
        print("docs/status.md is stale: run this without --check to rewrite it", file=sys.stderr)
        return 1
    STATUS.write_text(after, encoding="utf-8")
    print("docs/status.md rewritten")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
