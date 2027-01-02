# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Opt-in live check: the restore matrix on a throwaway local stagenet chain.

Skipped unless ``XZPRV_MONERO_BIN`` points at a directory holding the official
``monerod`` and ``monero-wallet-rpc`` binaries. The run mines its own peerless
stagenet chain, pays wallets it created, restores each kind of seed and compares
the restore against what the daemon says the chain holds.

Nothing here touches mainnet, a public network, or funds.
"""

import os
import unittest

from tests.test_security_boundaries import seed_shaped_windows
from xzprv import seedformats
from xzprv.live import xmr_matrix

MONERO_BIN = os.environ.get("XZPRV_MONERO_BIN", "")


@unittest.skipUnless(MONERO_BIN, "set XZPRV_MONERO_BIN to run the live restore matrix")
class LiveRestoreMatrixTests(unittest.TestCase):
    report = None

    @classmethod
    def setUpClass(cls):
        cls.report = xmr_matrix.run(MONERO_BIN)

    def test_every_check_passes(self):
        # This used to assert `report["status"] == "pass"`, full stop. That can
        # only hold on an engine that reads a 16-word phrase: the pinned release
        # v0.18.5.5 refuses one, so the polyseed cell is a recorded refusal and
        # xmr_matrix.cell_status() calls the whole report "incomplete" by design.
        # The assertion never ran anywhere - every run of this module was skipped
        # for want of XZPRV_MONERO_BIN - so it was dead, not merely wrong. It now
        # asks for the status the engine in this run can actually produce, and
        # still requires every check that ran to have passed.
        polyseed = next(cell for cell in self.report["cells"] if cell["id"] == "polyseed-16")
        if polyseed["detail"]["engine_reads_polyseed"]:
            self.assertEqual(self.report["status"], "pass", self.report.get("summary"))
        else:
            self.assertEqual(self.report["status"], "incomplete", self.report.get("summary"))
            self.assertEqual(polyseed["status"], "refusal recorded")
        failed = [row for cell in self.report["cells"] for row in cell["checks"] if not row["ok"]]
        self.assertEqual(failed, [])

    def test_every_cell_that_can_be_proven_is_proven(self):
        statuses = {cell["id"]: cell["status"] for cell in self.report["cells"]}
        self.assertEqual(statuses["legacy-25"], "proven")
        # Was "proven", which the matrix cannot say about this cell: nothing
        # independent derives the offset wallet, so its checks show the engine
        # agreeing with itself and cell_status() labels it "engine
        # self-consistent" (Cell.self_consistent_only). The label is the
        # module's own documented answer, and like the assertion above this one
        # had never run, so nothing ever contradicted it.
        self.assertEqual(statuses["seed-offset"], "engine self-consistent")
        self.assertEqual(statuses["wallet-password"], "proven")

    def test_the_polyseed_cell_is_proven_only_when_the_engine_reads_the_format(self):
        """The pinned release refuses a 16-word phrase, and that refusal is not a
        restore. The cell says which of the two it did, so this test asks the
        report rather than assuming the answer: a run with the pinned binaries
        must record a refusal, and a run with a build that reads polyseed must
        prove the restore.
        """

        cell = next(item for item in self.report["cells"] if item["id"] == "polyseed-16")
        if cell["detail"]["engine_reads_polyseed"]:
            self.assertEqual(cell["status"], "proven")
            names = [row["check"] for row in cell["checks"]]
            self.assertIn("polyseed_restore_returns_the_address_the_chain_paid", names)
        else:
            self.assertEqual(cell["status"], "refusal recorded")

    def test_the_node_was_a_stagenet_node(self):
        self.assertEqual(self.report["daemon"]["nettype"], "stagenet")
        self.assertEqual(self.report["daemon"]["peers"], 0)

    def test_a_missing_offset_is_reported_as_a_different_wallet(self):
        cell = next(item for item in self.report["cells"] if item["id"] == "seed-offset")
        row = next(
            item for item in cell["checks"] if item["check"] == "a_missing_offset_is_reported_as_a_different_wallet"
        )
        self.assertTrue(row["ok"])
        self.assertIn("two different wallets", row["detail"])

    def test_the_polyseed_refusal_came_from_the_engine(self):
        cell = next(item for item in self.report["cells"] if item["id"] == "polyseed-16")
        if cell["detail"]["engine_reads_polyseed"]:
            self.assertEqual(cell["detail"]["engine_refusal"], "")
        else:
            self.assertIn("word list", cell["detail"]["engine_refusal"])

    def test_the_report_carries_no_seed_and_no_offset(self):
        text = repr(self.report)
        # Any 25 consecutive wordlist words, not the literal string "word word
        # word...": the old form could not catch a seed that was really there.
        self.assertFalse(seed_shaped_windows(text), "the report carries a seed-shaped phrase")
        for secret in (xmr_matrix.SEED_OFFSET, xmr_matrix.WRONG_OFFSET, xmr_matrix.FILE_SECRET):
            self.assertNotIn(secret, text)

    def test_the_unproven_parts_are_listed(self):
        text = " ".join(
            item["cell"] + " " + item["part"] + " " + item["why"] for item in self.report["unproven"]
        )
        self.assertIn("polyseed", text)
        self.assertIn("mainnet", text)


class ReportScanTests(unittest.TestCase):
    """The no-seed assertion, held to a report that really does carry a seed.

    The live class above is skipped without the Monero binaries, so this proves
    the scan itself, on a phrase built from the wordlist the engines use.
    """

    def test_the_scan_finds_a_seed_in_a_report(self):
        phrase = " ".join(seedformats.WORDS[:25])
        self.assertTrue(seed_shaped_windows(repr({"detail": phrase})))

    def test_the_scan_stays_quiet_on_a_report_without_one(self):
        self.assertFalse(
            seed_shaped_windows(repr({"status": "pass", "cells": [{"id": "legacy-25", "status": "proven"}]}))
        )


if __name__ == "__main__":
    unittest.main()
