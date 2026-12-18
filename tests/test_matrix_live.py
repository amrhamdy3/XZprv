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

from xzprv.live import xmr_matrix

MONERO_BIN = os.environ.get("XZPRV_MONERO_BIN", "")


@unittest.skipUnless(MONERO_BIN, "set XZPRV_MONERO_BIN to run the live restore matrix")
class LiveRestoreMatrixTests(unittest.TestCase):
    report = None

    @classmethod
    def setUpClass(cls):
        cls.report = xmr_matrix.run(MONERO_BIN)

    def test_every_check_passes(self):
        self.assertEqual(self.report["status"], "pass", self.report.get("summary"))
        failed = [row for cell in self.report["cells"] for row in cell["checks"] if not row["ok"]]
        self.assertEqual(failed, [])

    def test_every_cell_that_can_be_proven_is_proven(self):
        statuses = {cell["id"]: cell["status"] for cell in self.report["cells"]}
        self.assertEqual(statuses["legacy-25"], "proven")
        self.assertEqual(statuses["seed-offset"], "proven")
        self.assertEqual(statuses["wallet-password"], "proven")
        self.assertEqual(statuses["polyseed-16"], "proven")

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
        self.assertIn("word list", cell["detail"]["engine_refusal"])

    def test_the_report_carries_no_seed_and_no_offset(self):
        text = repr(self.report)
        self.assertNotIn(" ".join(["word"] * 25), text)
        for secret in (xmr_matrix.SEED_OFFSET, xmr_matrix.WRONG_OFFSET, xmr_matrix.FILE_SECRET):
            self.assertNotIn(secret, text)

    def test_the_unproven_parts_are_listed(self):
        text = " ".join(
            item["cell"] + " " + item["part"] + " " + item["why"] for item in self.report["unproven"]
        )
        self.assertIn("polyseed", text)
        self.assertIn("mainnet", text)


if __name__ == "__main__":
    unittest.main()
