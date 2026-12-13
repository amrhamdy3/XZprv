# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

import unittest

from xzprv.models import Balance, Direction, ExpectedWallet, HistoryEntry, ModelError


class BalanceTests(unittest.TestCase):
    def test_accepts_a_split_that_adds_up(self):
        balance = Balance(total=100, spendable=60, pending=40)
        self.assertEqual(balance.total, 100)

    def test_rejects_a_split_that_does_not_add_up(self):
        with self.assertRaises(ModelError):
            Balance(total=100, spendable=60, pending=30)

    def test_rejects_negative_amounts(self):
        with self.assertRaises(ModelError):
            Balance(total=-1, spendable=-1, pending=0)

    def test_rejects_floats(self):
        with self.assertRaises(ModelError):
            Balance(total=1.5, spendable=1.5, pending=0)


class HistoryEntryTests(unittest.TestCase):
    def test_accepts_a_normal_row(self):
        row = HistoryEntry(txid="t1", direction=Direction.IN, amount=10, confirmations=1)
        self.assertFalse(row.is_change)

    def test_rejects_a_zero_amount(self):
        with self.assertRaises(ModelError):
            HistoryEntry(txid="t1", direction=Direction.IN, amount=0, confirmations=1)

    def test_rejects_an_empty_txid(self):
        with self.assertRaises(ModelError):
            HistoryEntry(txid="", direction=Direction.IN, amount=10, confirmations=1)


class ExpectedWalletTests(unittest.TestCase):
    def test_primary_address_must_be_listed(self):
        with self.assertRaises(ModelError):
            ExpectedWallet(
                primary_address="A",
                addresses=("B",),
                balance=Balance(total=0, spendable=0, pending=0),
                history=(),
            )

    def test_unknown_reconciliation_rule_is_rejected(self):
        with self.assertRaises(ModelError):
            ExpectedWallet(
                primary_address="A",
                addresses=("A",),
                balance=Balance(total=0, spendable=0, pending=0),
                history=(),
                reconciliation_rule="trust_me",
            )


if __name__ == "__main__":
    unittest.main()
