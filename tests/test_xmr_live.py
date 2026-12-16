# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Opt-in live check: native XMR recovery against a throwaway local chain.

Skipped unless ``XZPRV_MONERO_BIN`` points at a directory holding the official
``monerod`` and ``monero-wallet-rpc`` binaries. The check starts its own
peerless testnet daemon, mines a throwaway wallet, and compares what the
engine recovers against values read from the chain, not from the wallet.

Nothing here touches mainnet, a public network, or funds.
"""

import os
import unittest

from xzprv.live import xmr_testnet

MONERO_BIN = os.environ.get("XZPRV_MONERO_BIN", "")


@unittest.skipUnless(MONERO_BIN, "set XZPRV_MONERO_BIN to run the live local testnet check")
class LiveXmrRecoveryTests(unittest.TestCase):
    report = None

    @classmethod
    def setUpClass(cls):
        cls.report = xmr_testnet.run(MONERO_BIN, blocks=65)

    def test_recovery_matches_chain_facts(self):
        self.assertTrue(self.report["pass"], self.report.get("failed_checks"))
        self.assertEqual(self.report["status"], "pass")
        self.assertEqual(self.report["failed_checks"], [])

    def test_chain_was_isolated_and_had_value_to_find(self):
        self.assertEqual(self.report["nettype"], "testnet")
        self.assertGreaterEqual(self.report["coinbase_rows"], 60)
        self.assertGreater(self.report["chain_total_piconero"], 0)
        # The chain-derived expectation lives in the expected block; the flat
        # chain_spendable_piconero key this used to read no longer exists.
        spendable = self.report["expected"]["spendable_piconero"]
        self.assertGreater(spendable, 0)
        self.assertLess(spendable, self.report["chain_total_piconero"])

    def test_negative_control_failed_as_expected(self):
        control = self.report["negative_control"]
        self.assertTrue(control["behaved"], control)
        self.assertIn("balance_total_matches", control["failed_checks"])

    def test_the_run_spent_and_verified_change_against_the_chain(self):
        spend = self.report["spend"]
        self.assertTrue(spend["precondition_engine_unlocked_equals_chain_sum"], spend)
        self.assertTrue(spend["chain_amounts_visible"], spend)
        self.assertGreater(spend["fee_piconero"], 0)
        self.assertGreater(spend["change_piconero"], 0)
        self.assertTrue(spend["change_confirmed"], spend)
        # The engine reports a spend as one outgoing row and does not surface the
        # change as its own history row; that is why change is checked through
        # the balance here.
        self.assertEqual(self.report["expected"]["out_rows"], 1)
        self.assertEqual(self.report["expected"]["change_rows"], 0)

    def test_no_wallet_state_was_left_behind(self):
        self.assertEqual(self.report["workdir"], "deleted")
        self.assertNotIn(xmr_testnet.SEED_ENV, os.environ)


if __name__ == "__main__":
    unittest.main()
