# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Opt-in live check: receive a real payment and send one, on stagenet.

Skipped unless ``XZPRV_MONERO_BIN`` points at a directory holding the official
``monerod`` and ``monero-wallet-rpc`` binaries. The check starts its own
peerless stagenet daemon, runs the wallet the product actually uses, is paid by
a second wallet, sends back, and reads the chain through the daemon to check
that both transactions are really in blocks.

Nothing here touches mainnet, a public network, or funds.
"""

import os
import unittest

from xzprv.live import xmr_stagenet

MONERO_BIN = os.environ.get("XZPRV_MONERO_BIN", "")


@unittest.skipUnless(MONERO_BIN, "set XZPRV_MONERO_BIN to run the live stagenet receive and send check")
class LiveStagenetTests(unittest.TestCase):
    report = None

    @classmethod
    def setUpClass(cls):
        cls.report = xmr_stagenet.run(MONERO_BIN)

    def test_every_named_check_passes(self):
        self.assertTrue(self.report["pass"], self.report.get("checks_failed"))
        self.assertEqual(self.report["status"], "pass")
        self.assertEqual(self.report["checks_failed"], [])
        self.assertGreaterEqual(self.report["checks_total"], 20)

    def test_the_node_was_a_stagenet_node(self):
        self.assertEqual(self.report["daemon"]["nettype"], "stagenet")

    def test_the_address_the_wallet_showed_was_a_stagenet_address(self):
        address = self.report["receive_address"]
        self.assertTrue(address["matches_stagenet"])
        self.assertEqual(address["classifies_as"], "stagenet")
        self.assertEqual(address["length"], 95)
        self.assertTrue(address["address"].startswith("5"))

    def test_the_payment_arrived_at_that_address_and_is_in_a_block(self):
        receipt = self.report["receipt"]
        self.assertEqual(receipt["amount_piconero"], xmr_stagenet.AMOUNT_IN)
        self.assertEqual(receipt["address"], self.report["receive_address"]["address"])
        self.assertFalse(receipt["in_pool"])
        self.assertGreater(receipt["chain"]["height"], 0)
        self.assertEqual(receipt["height"], receipt["chain"]["height"])
        self.assertEqual(self.report["wallet_after_receive"]["balance_piconero"], xmr_stagenet.AMOUNT_IN)

    def test_the_send_was_relayed_and_the_payer_saw_it(self):
        sent = self.report["send"]
        self.assertTrue(sent["relayed"])
        self.assertEqual(sent["amount_piconero"], xmr_stagenet.AMOUNT_OUT)
        self.assertEqual(len(sent["txid"]), 64)
        self.assertGreater(sent["chain"]["height"], 0)
        self.assertEqual(self.report["payer_sees"]["rows"], 1)
        self.assertEqual(self.report["payer_sees"]["amount_piconero"], xmr_stagenet.AMOUNT_OUT)

    def test_the_sender_balance_is_the_chain_arithmetic(self):
        after = self.report["wallet_after_send"]
        self.assertEqual(
            after["balance_piconero"],
            xmr_stagenet.AMOUNT_IN - xmr_stagenet.AMOUNT_OUT - after["fee_piconero"],
        )

    def test_mainnet_was_refused_and_the_refusal_cost_no_rpc_call(self):
        refusal = self.report["mainnet_refusal"]
        self.assertTrue(refusal["refused"])
        self.assertEqual(refusal["rpc_calls_during_refusal"], 0)
        self.assertIn("--accept-mainnet-risk", refusal["message"])

    def test_an_unrelayed_transaction_never_reached_the_pool(self):
        self.assertFalse(self.report["dry_run"]["relayed"])
        self.assertTrue(
            any(
                row["check"] == "an_unrelayed_transaction_is_not_in_the_pool" and row["ok"]
                for row in self.report["checks"]
            )
        )

    def test_nothing_was_left_behind(self):
        self.assertEqual(self.report["workdir"], "deleted")


if __name__ == "__main__":
    unittest.main()
