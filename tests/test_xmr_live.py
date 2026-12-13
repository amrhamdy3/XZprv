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
        self.assertGreater(self.report["chain_spendable_piconero"], 0)
        self.assertLess(self.report["chain_spendable_piconero"], self.report["chain_total_piconero"])

    def test_negative_control_failed_as_expected(self):
        control = self.report["negative_control"]
        self.assertTrue(control["behaved"], control)
        self.assertIn("balance_total_matches", control["failed_checks"])

    def test_no_wallet_state_was_left_behind(self):
        self.assertEqual(self.report["workdir"], "deleted")
        self.assertNotIn(xmr_testnet.SEED_ENV, os.environ)


if __name__ == "__main__":
    unittest.main()
