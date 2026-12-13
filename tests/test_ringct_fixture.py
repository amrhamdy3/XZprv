# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The hidden-amount fixture's arithmetic, without starting a chain."""

from __future__ import annotations

import unittest

from xzprv.live.xmr_ringct import COINBASE_UNLOCK_BLOCKS, Emission, build_fixture
from xzprv.models import Direction


def emission() -> Emission:
    facts = Emission()
    for height, reward in ((41, 100), (42, 200)):
        facts.heights.append(height)
        facts.rewards[height] = reward
        facts.txids[height] = f"coinbase-{height}"
        facts.emission_rpc[height] = reward
    return facts


class BuildFixtureTests(unittest.TestCase):
    def test_total_is_coinbase_minus_sent_minus_fee(self) -> None:
        fixture = build_fixture(
            emission(),
            "addr",
            tip=110,
            sent=50,
            fee=5,
            spend_txid="spend-1",
            spend_height=100,
        )
        self.assertEqual(fixture.expected.balance.total, 300 - 50 - 5)

    def test_change_is_what_is_left_of_the_unlocked_coinbase(self) -> None:
        fixture = build_fixture(
            emission(),
            "addr",
            tip=110,
            sent=50,
            fee=5,
            spend_txid="spend-1",
            spend_height=100,
        )
        self.assertEqual(fixture.expected.balance.spendable, 300 - 50 - 5)

    def test_an_offset_changes_only_the_total(self) -> None:
        plain = build_fixture(
            emission(), "addr", tip=110, sent=50, fee=5, spend_txid="spend-1", spend_height=100
        )
        wrong = build_fixture(
            emission(),
            "addr",
            tip=110,
            sent=50,
            fee=5,
            spend_txid="spend-1",
            spend_height=100,
            offset=1,
        )
        self.assertEqual(wrong.expected.balance.total - plain.expected.balance.total, 1)

    def test_history_carries_every_coinbase_and_the_spend(self) -> None:
        fixture = build_fixture(
            emission(), "addr", tip=110, sent=50, fee=5, spend_txid="spend-1", spend_height=100
        )
        rows = fixture.expected.history
        self.assertEqual(len(rows), 3)
        self.assertEqual(sum(1 for row in rows if row.direction is Direction.OUT), 1)
        self.assertEqual(sum(1 for row in rows if row.direction is Direction.IN), 2)

    def test_change_is_not_spendable_before_it_has_confirmations(self) -> None:
        fixture = build_fixture(
            emission(),
            "addr",
            tip=101,
            sent=50,
            fee=5,
            spend_txid="spend-1",
            spend_height=100,
        )
        self.assertEqual(fixture.expected.balance.spendable, 0)

    def test_provenance_says_the_amounts_are_hidden(self) -> None:
        fixture = build_fixture(
            emission(), "addr", tip=110, sent=50, fee=5, spend_txid="spend-1", spend_height=100
        )
        self.assertEqual(fixture.provenance["kind"], "local-isolated-ringct-chain")
        self.assertIn("hidden", fixture.provenance["note"].lower())

    def test_unlock_window_is_the_monero_coinbase_lock(self) -> None:
        facts = emission()
        # An output mined at height 41 unlocks when the tip is 59 blocks above it.
        self.assertEqual(facts.unlocked_heights(41 + COINBASE_UNLOCK_BLOCKS - 2), [])
        self.assertEqual(facts.unlocked_heights(41 + COINBASE_UNLOCK_BLOCKS - 1), [41])


if __name__ == "__main__":
    unittest.main()
