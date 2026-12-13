# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The subaddress comparison, without starting a chain."""

from __future__ import annotations

import unittest

from xzprv.live.xmr_subaddress import compare_views


def view(balances: dict[int, int], addresses: dict[int, str] | None = None) -> dict:
    return {
        "primary": "addr-0",
        "addresses": addresses if addresses is not None else {0: "addr-0", 1: "addr-1"},
        "balances": balances,
        "total": sum(balances.values()),
        "unlocked": sum(balances.values()),
    }


class CompareViewsTests(unittest.TestCase):
    def test_identical_views_pass_every_check(self) -> None:
        before = view({0: 1000, 1: 500})
        checks = compare_views(before, view({0: 1000, 1: 500}))
        self.assertTrue(all(checks.values()), checks)

    def test_one_piconero_too_high_fails(self) -> None:
        before = view({0: 1000, 1: 500})
        checks = compare_views(before, view({0: 1000, 1: 500}), offset=1)
        self.assertFalse(checks["per_subaddress_balances_match"])
        self.assertFalse(checks["total_matches"])

    def test_a_payment_on_the_wrong_subaddress_fails(self) -> None:
        before = view({0: 1000, 1: 500})
        checks = compare_views(before, view({0: 1000, 1: 500}), payment_index=2)
        self.assertFalse(checks["payment_is_on_the_expected_subaddress"])

    def test_a_missing_subaddress_fails(self) -> None:
        before = view({0: 1000, 1: 500})
        checks = compare_views(before, view({0: 1500}, addresses={0: "addr-0"}))
        self.assertFalse(checks["subaddress_set_matches"])
        self.assertFalse(checks["per_subaddress_balances_match"])

    def test_a_different_subaddress_fails_even_at_the_same_balance(self) -> None:
        before = view({0: 1000, 1: 500})
        checks = compare_views(before, view({0: 1000, 1: 500}, addresses={0: "addr-0", 1: "addr-9"}))
        self.assertFalse(checks["subaddress_set_matches"])
        self.assertTrue(checks["per_subaddress_balances_match"])


if __name__ == "__main__":
    unittest.main()
