# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Every pip install this repository runs is hash-pinned.

The defect these tests hold shut: `ci.yml` and `release.yml` installed
cryptography, pqcrypto, build and pyinstaller from version ranges, so each run
resolved them to whatever was newest that morning and nothing recorded which
bytes had been tested. `requirements/*.txt` now carry an exact version and a
SHA-256 for every file, and the workflows install from them with
`--require-hashes`.

Two things can quietly undo that, so both are checked here: a workflow that goes
back to a range, and a pin file that nothing references, which rots without
failing anything. The scan itself is exercised on text that should fail it, so a
broken scan cannot pass by finding nothing.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW_DIR = ROOT / ".github" / "workflows"
REQUIREMENTS_DIR = ROOT / "requirements"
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


RANGE_OPERATORS = (">=", "<=", "~=", "!=", ">", "<")
HASH_LINE = re.compile(r"--hash=sha256:[0-9a-f]{64}\b")
PIP_INSTALL = re.compile(r"\bpip3? install\b")
PRINTING = ("echo ", "printf ", "#")


def unpinned_installs(text: str) -> list[str]:
    """The lines of a workflow that run pip without --require-hashes."""

    offenders = []
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        # A line that prints the command is not running it: the archive README
        # tells a reader how to install the extra, and that is advice for them,
        # not an install this workflow performs.
        if stripped.startswith(PRINTING):
            continue
        if not PIP_INSTALL.search(line):
            continue
        if "--require-hashes" in line:
            continue
        offenders.append(f"line {number}: {stripped}")
    return offenders


def logical_lines(text: str) -> list[str]:
    """Requirements-file lines with the backslash continuations joined."""

    joined, pending = [], ""
    for line in text.splitlines():
        if line.rstrip().endswith("\\"):
            pending += line.rstrip()[:-1] + " "
            continue
        joined.append(pending + line)
        pending = ""
    if pending:
        joined.append(pending)
    return joined


def requirement_part(spec: str) -> str:
    """The version spec, without the environment marker that follows a semicolon.

    A marker carries comparison operators of its own - `python_version < "3.11"`
    - so a range check that reads the whole line would fire on every marked pin.
    """

    return spec.split(";", 1)[0].strip()


def pins(text: str) -> list[str]:
    """The requirement specs in a requirements file, comments and options gone."""

    specs = []
    for line in logical_lines(text):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("--"):
            continue
        specs.append(stripped)
    return specs


@unittest.skipUnless(REPO_ONLY, REPO_ONLY_REASON)
class TheWorkflowsTest(unittest.TestCase):
    """Layer: CI installs what the pin files say, and nothing else."""

    def workflows(self) -> list[Path]:
        found = sorted(WORKFLOW_DIR.glob("*.yml")) + sorted(WORKFLOW_DIR.glob("*.yaml"))
        self.assertTrue(found, "no workflow files were found, so this test proves nothing")
        return found

    def test_every_pip_install_is_hash_pinned(self) -> None:
        offenders = []
        for path in self.workflows():
            for problem in unpinned_installs(path.read_text(encoding="utf-8")):
                offenders.append(f"{path.relative_to(ROOT)}: {problem}")
        self.assertEqual(
            offenders,
            [],
            "these installs resolve to whatever is newest and record no hash: "
            f"{offenders}. Install from requirements/*.txt with --require-hashes.",
        )

    def test_the_scan_sees_a_range_install(self) -> None:
        text = "run: python -m pip install 'cryptography>=50.0.0,<52'"
        self.assertEqual(len(unpinned_installs(text)), 1)
        pinned = "run: python -m pip install --require-hashes -r requirements/backup.txt"
        self.assertEqual(unpinned_installs(pinned), [])
        printed = 'echo "needs the Python install: python3 -m pip install xzprv[backup]"'
        self.assertEqual(unpinned_installs(printed), [])

    def test_every_pin_file_is_installed_by_a_workflow(self) -> None:
        workflows = "\n".join(
            path.read_text(encoding="utf-8") for path in self.workflows()
        )
        files = sorted(REQUIREMENTS_DIR.glob("*.txt"))
        self.assertTrue(files, "requirements/ holds no pin file")
        orphans = [
            str(path.relative_to(ROOT))
            for path in files
            if f"requirements/{path.name}" not in workflows
        ]
        self.assertEqual(
            orphans,
            [],
            f"these pin files are installed by nothing, so they can rot: {orphans}",
        )


@unittest.skipUnless(REPO_ONLY, REPO_ONLY_REASON)
class ThePinFilesTest(unittest.TestCase):
    """Layer: each pin is an exact version with a hash for every file."""

    def pin_files(self) -> list[Path]:
        files = sorted(REQUIREMENTS_DIR.glob("*.txt"))
        self.assertTrue(files, "requirements/ holds no pin file")
        return files

    def test_every_pin_is_an_exact_version(self) -> None:
        loose = []
        for path in self.pin_files():
            for spec in pins(path.read_text(encoding="utf-8")):
                requirement = requirement_part(spec)
                if "==" not in requirement or any(op in requirement for op in RANGE_OPERATORS):
                    loose.append(f"{path.relative_to(ROOT)}: {spec[:60]}")
        self.assertEqual(loose, [], f"these pins are not exact versions: {loose}")

    def test_every_pin_carries_a_sha256(self) -> None:
        unhashed = []
        for path in self.pin_files():
            for spec in pins(path.read_text(encoding="utf-8")):
                if not HASH_LINE.search(spec):
                    unhashed.append(f"{path.relative_to(ROOT)}: {spec[:60]}")
        self.assertEqual(
            unhashed,
            [],
            f"these pins carry no SHA-256, so --require-hashes cannot check them: {unhashed}",
        )

    def test_the_pin_scan_sees_a_range_with_a_hash(self) -> None:
        text = "cryptography>=50.0.0,<52 \\\n    --hash=sha256:" + "0" * 64 + "\n"
        self.assertIn("<", requirement_part(pins(text)[0]))
        exact = "cryptography==51.0.1 \\\n    --hash=sha256:" + "0" * 64 + "\n"
        self.assertFalse(any(op in requirement_part(pins(exact)[0]) for op in RANGE_OPERATORS))

    def test_a_marker_is_not_read_as_a_range(self) -> None:
        spec = 'tomli==2.5.0 ; python_version < "3.11"'
        self.assertEqual(requirement_part(spec), "tomli==2.5.0")

    def test_a_pin_file_is_not_empty(self) -> None:
        for path in self.pin_files():
            self.assertTrue(
                pins(path.read_text(encoding="utf-8")),
                f"{path.relative_to(ROOT)} holds no requirement at all",
            )


if __name__ == "__main__":
    unittest.main()
