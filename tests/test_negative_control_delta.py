# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The negative control reports the difference it actually injects.

The control builds the same fixture with the seed offset shifted by one, so the
two expectations differ by one piconero and the run must fail on the balance
check. The number the report carries used to be the wrong fixture's expectation
minus the pre-spend chain total, which printed the whole spend as the delta:
a run that passed for the right reason reported a number that meant nothing.
"""

from __future__ import annotations

import unittest
from pathlib import Path

from xzprv.live.xmr_testnet import ChainFacts, build_fixture

ADDRESS = "5" + "A" * 94


def chain_facts(amount: int = 1_000_000_000_000) -> ChainFacts:
    return ChainFacts(
        nettype="stagenet",
        tip=10,
        coinbase=[
            {"height": 1, "txid": "a" * 64, "amount": amount, "unlock_time": 0},
        ],
    )


class NegativeControlDeltaTests(unittest.TestCase):
    def test_the_delta_is_the_offset_the_control_injects(self) -> None:
        facts = chain_facts()
        right = build_fixture(facts, ADDRESS)
        wrong = build_fixture(facts, ADDRESS, offset=1)
        delta = wrong.expected.balance.total - right.expected.balance.total
        self.assertEqual(delta, 1)

    def test_the_delta_is_not_computed_against_the_pre_spend_chain_total(self) -> None:
        # With a spend in the facts the two expressions differ by the whole spend,
        # so the arithmetic has to be between the two expectations. This reads the
        # source because the wrong expression is only wrong when a spend is in the
        # fixture, and building one here would need a second wallet's facts.
        from xzprv.live import xmr_testnet

        source = Path(xmr_testnet.__file__).read_text(encoding="utf-8")
        self.assertIn("wrong.expected.balance.total - fixture.expected.balance.total", source)
        self.assertNotIn("wrong.expected.balance.total - facts.total", source)

    def test_with_no_offset_the_two_expectations_agree(self) -> None:
        facts = chain_facts()
        right = build_fixture(facts, ADDRESS)
        same = build_fixture(facts, ADDRESS, offset=0)
        self.assertEqual(right.expected.balance.total, same.expected.balance.total)


if __name__ == "__main__":
    unittest.main()
