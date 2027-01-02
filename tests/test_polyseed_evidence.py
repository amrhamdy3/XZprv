# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The polyseed evidence file, offline: the rules that make ``proven`` mean something.

The file is the artefact a reviewer reads instead of watching the run, so the
label in it has to be computed from what happened and not chosen. These tests
build it from a report shaped like the cell's and check the three ways it can be
wrong: an expectation that came from the engine, a control that never failed, and
a check that did not pass.
"""

import unittest

from xzprv import seedformats
from xzprv.live import polyseed_evidence, xmr_matrix


def cell_report(*, decoder: bool = True, failing: str = "", status: str = "proven") -> dict:
    names = sorted(xmr_matrix.CELL_CHECK_SETS["polyseed-16"])
    if not decoder:
        names = [name for name in names if name != "polyseed_decoder_derives_the_address_the_engine_restores"]
    checks = [{"check": name, "ok": name != failing, "detail": "scripted"} for name in names]
    address = "47AjPj7DVPQVGGXJXbbTMZWcKQDejGHYZChVkeujy8qPLjKkgdsxge4DzvkRMgU4sDUigGLuBN9stKBMowhuXH2HJHWAuRf"
    return {
        "id": "polyseed-16",
        "status": status,
        "checks": checks,
        "detail": {
            "decoder": (
                {"name": "a scripted decoder", "address": address, "agrees_with_the_engine": True}
                if decoder
                else None
            ),
            "expected_address": address,
            "engine_address": address,
            "blocks_mined_for_this_cell": 20,
            "coinbase_piconero": 12 * 10**12,
            "coinbase_transactions": 20,
            "restored": {"address": address, "balance": 12 * 10**12, "txids": ["a" * 64]},
            "offline_reading": {"birthday_month": "2021-12", "secret_fingerprint": "dc51500026ba23d7"},
        },
    }


def controls(*, failing: str = "") -> list[dict]:
    return [
        {"control": name, "must_fail": True, "observed_failed": name != failing, "observed": "x"}
        for name in sorted(xmr_matrix.CONTROL_DESCRIPTIONS)
    ]


PROVENANCE = {
    "engine": {
        "name": "monero",
        "commit": "a" * 40,
        "binaries": {"monerod": {"sha256": "b" * 64}},
    }
}


class BuildTests(unittest.TestCase):
    def build(self, **kwargs):
        return polyseed_evidence.build(
            cell_report=kwargs.pop("report", cell_report()),
            controls=kwargs.pop("controls", controls()),
            source_proof={"reads_polyseed": True, "source_hits": []},
            provenance=kwargs.pop("provenance", PROVENANCE),
            chain={"nettype": "fakechain", "height": 21},
        )

    def test_a_full_run_with_a_decoder_is_proven(self):
        evidence = self.build()
        self.assertEqual(evidence["schema"], "xzprv.evidence.polyseed-cell/1")
        self.assertEqual(evidence["status"]["status"], "proven")
        self.assertEqual(evidence["expectation"]["address"]["derived_by"], "decoder")

    def test_an_engine_derived_expectation_is_not_proven_whatever_the_checks_say(self):
        evidence = self.build(report=cell_report(decoder=False))
        self.assertEqual(evidence["status"]["status"], "not proven")
        self.assertIn("engine", evidence["status"]["reason"])
        self.assertTrue(
            any("decoder" in item["why"] for item in evidence["not_proven"]),
            evidence["not_proven"],
        )

    def test_a_control_that_did_not_fail_makes_the_run_failed(self):
        evidence = self.build(controls=controls(failing="the_balance_comparison_fails_on_a_balance_alone"))
        self.assertEqual(evidence["status"]["status"], "failed")
        self.assertIn("balance", evidence["status"]["reason"])

    def test_a_failing_check_makes_the_run_failed(self):
        evidence = self.build(report=cell_report(failing="polyseed_restore_balance_equals_the_chain_coinbase"))
        self.assertEqual(evidence["status"]["status"], "failed")

    def test_checks_are_counted_by_side_and_not_as_one_ratio(self):
        evidence = self.build()
        by_side = evidence["status"]["checks_by_side"]
        self.assertGreaterEqual(by_side["independent"]["run"], 1)
        self.assertGreaterEqual(by_side["daemon"]["run"], 1)
        self.assertGreaterEqual(by_side["engine_internal"]["run"], 1)
        required = [row for row in evidence["checks"] if row["required"]]
        self.assertTrue(required)
        self.assertTrue(all(row["side"] in xmr_matrix.REQUIRED_SIDES for row in required))

    def test_the_phrase_is_named_and_never_written(self):
        evidence = self.build()
        words = set(seedformats.WORDS)
        text = repr(evidence)
        tokens = text.split()
        self.assertFalse(
            any(len(chunk.split()) == 16 and all(word in words for word in chunk.split()) for chunk in tokens)
        )
        self.assertEqual(evidence["phrase"]["words"], 16)
        self.assertEqual(len(evidence["phrase"]["sha256_utf8"]), 64)

    def test_the_limits_travel_with_the_numbers(self):
        evidence = self.build()
        self.assertTrue(evidence["not_proven"])
        self.assertTrue(evidence["cannot_be_trusted"])
        for item in evidence["cannot_be_trusted"]:
            self.assertTrue(item["part"] and item["why"] and item["source"])


class AssertionTests(unittest.TestCase):
    """``proven`` is enforced, not documented."""

    def report(self, **overrides):
        evidence = polyseed_evidence.build(
            cell_report=cell_report(),
            controls=controls(),
            source_proof=None,
            provenance=PROVENANCE,
            chain={"nettype": "fakechain", "height": 21},
        )
        evidence.update(overrides)
        return evidence

    def test_a_proven_file_whose_expectation_came_from_the_engine_is_refused(self):
        evidence = self.report()
        evidence["expectation"]["address"]["derived_by"] = "engine"
        with self.assertRaises(AssertionError):
            polyseed_evidence._assert_consistent(evidence)

    def test_a_proven_file_with_an_unobserved_control_is_refused(self):
        evidence = self.report()
        evidence["controls"][0]["observed_failed"] = False
        with self.assertRaises(AssertionError):
            polyseed_evidence._assert_consistent(evidence)

    def test_a_proven_file_without_an_engine_commit_is_refused(self):
        evidence = self.report()
        evidence["provenance"]["engine"] = {"commit": ""}
        with self.assertRaises(AssertionError):
            polyseed_evidence._assert_consistent(evidence)


if __name__ == "__main__":
    unittest.main()
