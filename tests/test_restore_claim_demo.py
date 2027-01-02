# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The demonstration has to demonstrate something.

`scripts/restore_claim_demo.py` writes `evidence/restore-claim-demo.json`, the
file a stranger would check the restore claim against. It used to exit 0
whatever the cases did, and nothing tested either the script or the file, so the
evidence could keep saying "pass" after the thing it describes stopped being
true. These tests run it and read what it wrote.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "restore_claim_demo.py"
EVIDENCE = ROOT / "evidence" / "restore-claim-demo.json"
# A source archive carries the package and its tests, not the repository's docs,
# scripts, requirements or workflows. The tests below read those, so they skip in
# an unpacked sdist rather than failing on a file the archive never had.
REPO_ONLY = (ROOT / "docs").is_dir() and (ROOT / "scripts").is_dir()
REPO_ONLY_REASON = "reads files a source archive does not carry"


try:  # the demonstration seals a container, so it needs the backup extra
    from xzprv import backup

    backup.hybrid.libraries()
    HAVE_LIBRARIES = True
except Exception:  # noqa: BLE001 - any failure here means "no backup extra"
    HAVE_LIBRARIES = False

NEEDS_EXTRA = "needs the backup extra: python3 -m pip install 'xzprv[backup]'"


def run_demo(destination: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--json-out", str(destination)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=180,
    )


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
@unittest.skipUnless(REPO_ONLY, REPO_ONLY_REASON)
class DemoRunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.output = Path(cls._tmp.name) / "evidence.json"
        cls.completed = run_demo(cls.output)
        cls.evidence = json.loads(cls.output.read_text(encoding="utf-8")) if cls.output.exists() else {}

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_the_run_says_it_verified_itself(self):
        self.assertEqual(self.completed.returncode, 0, self.completed.stderr)
        self.assertTrue(self.evidence.get("verified"), self.evidence.get("surprises"))
        self.assertEqual(self.evidence.get("surprises"), [])

    def test_the_agreeing_restore_passes_with_nothing_failed(self):
        case = self.evidence["cases"]["agreeing_restore"]
        self.assertEqual(case["exit_code"], 0)
        self.assertEqual(case["report"]["status"], "pass")
        self.assertEqual(case["report"]["failed_checks"], [])

    def test_a_tampered_container_fails_at_the_container_check(self):
        case = self.evidence["cases"]["tampered_container"]
        self.assertNotEqual(case["exit_code"], 0)
        self.assertEqual(case["report"]["failed_checks"], ["container_authenticates"])

    def test_a_wrong_offset_fails_at_the_recovery_checks(self):
        case = self.evidence["cases"]["wrong_offset_restore"]
        self.assertNotEqual(case["exit_code"], 0)
        self.assertEqual(
            case["report"]["failed_checks"],
            ["addresses_recovered", "outputs_recovered", "restored_balances_match_claim"],
        )

    def test_an_unlisted_balance_fails_at_the_check_named_for_it(self):
        case = self.evidence["cases"]["unlisted_balance"]
        self.assertNotEqual(case["exit_code"], 0)
        self.assertEqual(case["report"]["failed_checks"], ["no_unclaimed_balance"])

    def test_a_container_with_no_claim_is_reported_rather_than_passed(self):
        case = self.evidence["cases"]["container_without_claim"]
        self.assertNotEqual(case["exit_code"], 0)
        self.assertEqual(case["report"]["failed_checks"], ["claim_present"])


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
@unittest.skipUnless(REPO_ONLY, REPO_ONLY_REASON)
class CommittedEvidenceTests(unittest.TestCase):
    """The committed file is a real run, not a claim about one."""

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        output = Path(cls._tmp.name) / "evidence.json"
        cls.completed = run_demo(output)
        cls.fresh = json.loads(output.read_text(encoding="utf-8")) if output.exists() else {}
        cls.committed = json.loads(EVIDENCE.read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_the_committed_evidence_says_it_verified_itself(self):
        self.assertTrue(self.committed.get("verified"), self.committed.get("surprises"))
        self.assertEqual(self.committed.get("surprises"), [])

    def test_the_committed_evidence_matches_a_fresh_run_case_for_case(self):
        def shape(evidence):
            return {
                name: (case["exit_code"], tuple(case["report"]["failed_checks"]))
                for name, case in evidence["cases"].items()
            }

        self.assertEqual(self.completed.returncode, 0, self.completed.stderr)
        self.assertEqual(shape(self.committed), shape(self.fresh))

    def test_every_meaning_in_the_committed_evidence_is_the_catalogue_s(self):
        # The committed file is presented as a verbatim capture, so its prose has
        # to be the prose the code prints today. It drifted once - the catalogue
        # changed on 26 Dec and the file kept the older wording - and nothing
        # compared these strings, only exit codes and failed check names.
        from xzprv.restorecheck import CHECK_MEANINGS

        stale = []
        for case_name, case in self.committed["cases"].items():
            for check in case["report"]["checks"]:
                expected = CHECK_MEANINGS.get(check["name"])
                if expected is not None and check["meaning"] != expected:
                    stale.append((case_name, check["name"]))
        self.assertEqual(stale, [], "the committed evidence carries prose the code no longer prints")

    def test_the_committed_evidence_still_says_no_node_was_contacted(self):
        self.assertTrue(self.committed["synthetic"])
        self.assertFalse(self.committed["node_contacted"])
        self.assertFalse(self.committed["monero_binaries_used"])
        self.assertEqual(self.committed["steps"], {"keygen": 0, "seal": 0, "open": 0})


if __name__ == "__main__":
    unittest.main()
