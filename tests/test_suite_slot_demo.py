#!/usr/bin/env python3
"""Tests for the suite-slot demo, which is what produces the evidence file.

The demo makes a claim in `evidence/suite-slot.json`, and until now nothing under
tests/ referenced the script at all: the digest comparison and the rule that two
suites agreeing on a failure is not a pass could both be reverted with the suite
still green. These tests hold them.

    python3 tests/test_suite_slot_demo.py
"""
from __future__ import annotations

import copy
import importlib.util
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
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

sys.path.insert(0, str(ROOT))

from xzprv import restorecheck  # noqa: E402
from xzprv.backup.errors import BackupUnavailable  # noqa: E402

DEMO_PATH = ROOT / "scripts" / "suite_slot_demo.py"
EVIDENCE_PATH = ROOT / "evidence" / "suite-slot.json"


def load_demo():
    """The script as a module: importing it runs its imports, not its main()."""

    spec = importlib.util.spec_from_file_location("suite_slot_demo", DEMO_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_demo(demo) -> dict:
    """One real run, read back from the file it wrote."""

    with tempfile.TemporaryDirectory() as directory:
        out = Path(directory) / "suite-slot.json"
        with redirect_stdout(StringIO()):
            code = demo.main(["--json-out", str(out)])
        evidence = json.loads(out.read_text(encoding="utf-8"))
    if code != 0:
        raise AssertionError("the demo exited %d: %s" % (code, evidence.get("verdict")))
    return evidence


@unittest.skipUnless(REPO_ONLY, REPO_ONLY_REASON)
class VerdictTests(unittest.TestCase):
    """What the verdict has to require, held one part at a time."""

    @classmethod
    def setUpClass(cls):
        cls.demo = load_demo()
        try:
            cls.evidence = run_demo(cls.demo)
        except BackupUnavailable as exc:
            raise unittest.SkipTest("needs the backup extra: %s" % exc)

    def doctored(self) -> dict:
        return copy.deepcopy(self.evidence)

    def test_a_real_run_passes(self) -> None:
        self.assertEqual(self.demo.verdict_of(self.evidence), "pass")

    def test_the_evidence_compares_claim_digests_and_not_lengths(self) -> None:
        """The claim is that the two containers carry the same claim, and two
        claims of the same length are not the same claim. The old comparison was
        of lengths, which agrees whenever the two happen to be the same size."""
        self.assertIn("claim_digests_identical_across_suites", self.evidence)
        self.assertNotIn("claim_bytes_identical_across_suites", self.evidence)
        digests = []
        for row in self.evidence["suites"]:
            self.assertRegex(row["claim_digest"], r"^[0-9a-f]{64}$")
            digests.append(row["claim_digest"])
        self.assertEqual(len(set(digests)), 1)
        # The lengths agree in this run too, so a length comparison would pass
        # here and prove nothing: what the verdict reads is the digest.
        self.assertEqual(len({row["claim_bytes"] for row in self.evidence["suites"]}), 1)

    def test_different_digests_of_the_same_length_are_not_a_pass(self) -> None:
        evidence = self.doctored()
        evidence["suites"][0]["claim_digest"] = "0" * 64
        evidence["suites"][1]["claim_digest"] = "1" * 64
        evidence["claim_digests_identical_across_suites"] = (
            len({row["claim_digest"] for row in evidence["suites"]}) == 1
        )
        self.assertEqual(len({row["claim_bytes"] for row in evidence["suites"]}), 1)
        self.assertEqual(self.demo.verdict_of(evidence), "fail")

    def test_two_suites_agreeing_on_a_failed_restore_is_not_a_pass(self) -> None:
        """Both suites failing the same way used to satisfy the verdict, because
        it only asked whether the two reports were identical."""
        evidence = self.doctored()
        for row in evidence["suites"]:
            row["restore_check_status"] = "fail"
            row["restore_check_checks"] = [
                (name, False if index == 0 else ok)
                for index, (name, ok) in enumerate(row["restore_check_checks"])
            ]
        self.assertTrue(evidence["restore_check_identical_across_suites"])
        self.assertEqual(self.demo.verdict_of(evidence), "fail")

    def test_a_restore_report_with_fewer_than_twelve_checks_is_not_a_pass(self) -> None:
        evidence = self.doctored()
        for row in evidence["suites"]:
            row["restore_check_checks"] = row["restore_check_checks"][:-1]
        self.assertEqual(len(evidence["suites"][0]["restore_check_checks"]),
                         len(restorecheck.CHECK_MEANINGS) - 1)
        self.assertEqual(self.demo.verdict_of(evidence), "fail")

    def test_one_restore_check_failing_is_not_a_pass(self) -> None:
        evidence = self.doctored()
        name, _ok = evidence["suites"][0]["restore_check_checks"][3]
        evidence["suites"][0]["restore_check_checks"][3] = (name, False)
        # The two reports are no longer identical, and the row is not a pass
        evidence["restore_check_identical_across_suites"] = False
        self.assertEqual(self.demo.verdict_of(evidence), "fail")

    def test_a_cross_suite_attempt_that_opened_is_not_a_pass(self) -> None:
        evidence = self.doctored()
        evidence["cross_suite_attempts"][0]["opened"] = True
        self.assertEqual(self.demo.verdict_of(evidence), "fail")

    def test_a_refusal_that_does_not_name_both_suites_is_not_a_pass(self) -> None:
        evidence = self.doctored()
        evidence["cross_suite_attempts"][1]["names_both_suites"] = False
        self.assertEqual(self.demo.verdict_of(evidence), "fail")


class CommittedEvidenceTests(unittest.TestCase):
    """The evidence file in the tree has to be the file a passing run writes."""

    def test_the_committed_evidence_is_a_pass_over_two_suites(self) -> None:
        evidence = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(evidence["verdict"], "pass")
        self.assertTrue(evidence["claim_digests_identical_across_suites"])
        self.assertEqual(len(evidence["suites"]), 2)
        self.assertEqual(len({row["suite_id"] for row in evidence["suites"]}), 2)

    def test_the_committed_evidence_carries_no_key_material(self) -> None:
        text = EVIDENCE_PATH.read_text(encoding="utf-8")
        self.assertNotIn("XZPVAULTKEY", text)
        evidence = json.loads(text)
        for row in evidence["suites"]:
            for field in row:
                self.assertNotIn("secret", field.lower())


if __name__ == "__main__":
    unittest.main()
