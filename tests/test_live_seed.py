# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Opt-in live check: the seed cycle against the real engine.

Skipped unless ``XZPRV_MONERO_BIN`` points at a directory holding the official
``monerod`` and ``monero-wallet-rpc`` binaries. The check starts its own
peerless stagenet chain, creates a wallet with a password, shows the seed once,
exports it, restores a second wallet from it, and reads the payment back out of
a block.

Nothing here touches mainnet, a public network, or funds, and the seed never
reaches the report this test reads.
"""

import json
import os
import unittest

from xzprv.live import xmr_seed

MONERO_BIN = os.environ.get("XZPRV_MONERO_BIN", "")


@unittest.skipUnless(MONERO_BIN, "set XZPRV_MONERO_BIN to run the live seed check")
class LiveSeedTests(unittest.TestCase):
    report = None

    @classmethod
    def setUpClass(cls):
        cls.report = xmr_seed.run(MONERO_BIN)

    def test_every_named_check_passes(self):
        self.assertTrue(self.report["pass"], self.report.get("checks_failed"))
        self.assertEqual(self.report["status"], "pass")
        self.assertEqual(self.report["checks_failed"], [])
        self.assertGreaterEqual(self.report["checks_total"], 15)

    def test_the_wallet_was_created_with_a_password(self):
        self.assertTrue(self.report["wallet"]["password_protected"])
        self.assertEqual(self.report["wallet"]["classifies_as"], "stagenet")

    def test_the_export_wrote_a_private_file(self):
        self.assertTrue(self.report["export"]["file_written"])
        self.assertEqual(self.report["export"]["file_mode"], "600")
        self.assertEqual(self.report["export"]["words_in_file"], xmr_seed.seed.SEED_WORDS)

    def test_the_restore_found_the_same_wallet(self):
        self.assertEqual(self.report["restore"]["address"], self.report["wallet"]["address"])
        self.assertEqual(self.report["restore"]["balance_piconero"], xmr_seed.AMOUNT_IN)
        self.assertGreaterEqual(self.report["restore"]["scanned_to"], self.report["restore"]["restore_height"])

    def test_the_payment_the_restore_found_is_in_a_block(self):
        self.assertGreater(self.report["payment"]["chain_height"], 0)

    def test_the_report_carries_no_seed(self):
        # The run checks this itself; this test holds the check to it.
        self.assertTrue(
            any(
                row["check"] == "the_report_carries_no_seed" and row["ok"]
                for row in self.report["checks"]
            )
        )
        text = json.dumps(self.report)
        self.assertNotIn("mnemonic", text)

    def test_nothing_was_left_behind(self):
        self.assertEqual(self.report["workdir"], "deleted")


if __name__ == "__main__":
    unittest.main()
