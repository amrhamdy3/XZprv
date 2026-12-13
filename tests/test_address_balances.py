# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The per-address balance check, driven through a mock engine."""

from __future__ import annotations

import unittest

from xzprv.acceptance import run_checks
from xzprv.engines.mock import MockRecoveryEngine as MockEngine
from xzprv.fixtures import fixture_from_dict
from xzprv.models import AddressBalance, Asset, Balance


def fixture(address_balances=None):
    data = {
        "fixture_id": "subaddress-test",
        "schema_version": 1,
        "synthetic": True,
        "asset": "XMR",
        "unit": "piconero",
        "wallet": {"scenario": "test", "seed_ref": "env:XZPRV_TEST_SEED", "restore_height": 0},
        "expected": {
            "primary_address": "addr-0",
            "addresses": ["addr-0", "addr-1"],
            "balance": {"total": 1500, "spendable": 1500, "pending": 0},
            "history": [],
            "reconciliation_rule": None,
        },
    }
    if address_balances is not None:
        data["expected"]["address_balances"] = address_balances
    return fixture_from_dict(data)


class AddressBalanceCheckTests(unittest.TestCase):
    def names(self, checks) -> dict[str, bool]:
        return {check.name: check.ok for check in checks}

    def test_not_applicable_without_per_address_expectations(self) -> None:
        engine = MockEngine(Asset.XMR)
        report = engine.recover(fixture())
        checks = self.names(run_checks(fixture(), report))
        self.assertTrue(checks["address_balances_match"])

    def test_matching_per_address_balances_pass(self) -> None:
        expected = [
            {"address": "addr-0", "total": 1000, "spendable": 1000, "pending": 0},
            {"address": "addr-1", "total": 500, "spendable": 500, "pending": 0},
        ]
        engine = MockEngine(Asset.XMR)
        report = engine.recover(fixture(expected))
        checks = self.names(run_checks(fixture(expected), report))
        self.assertTrue(checks["address_balances_match"])

    def test_one_piconero_out_on_one_address_fails(self) -> None:
        expected = [
            {"address": "addr-0", "total": 1000, "spendable": 1000, "pending": 0},
            {"address": "addr-1", "total": 501, "spendable": 501, "pending": 0},
        ]
        engine = MockEngine(Asset.XMR)
        # Recover the correct wallet, then check it against an expectation that
        # is one piconero out on one address.
        report = engine.recover(
            fixture(
                [
                    {"address": "addr-0", "total": 1000, "spendable": 1000, "pending": 0},
                    {"address": "addr-1", "total": 500, "spendable": 500, "pending": 0},
                ]
            )
        )
        checks = self.names(run_checks(fixture(expected), report))
        self.assertFalse(checks["address_balances_match"])

    def test_an_address_the_engine_did_not_report_fails(self) -> None:
        expected = [
            {"address": "addr-0", "total": 1000, "spendable": 1000, "pending": 0},
            {"address": "addr-1", "total": 500, "spendable": 500, "pending": 0},
        ]
        data = {
            "fixture_id": "subaddress-test",
            "schema_version": 1,
            "synthetic": True,
            "asset": "XMR",
            "unit": "piconero",
            "wallet": {"scenario": "test", "seed_ref": "env:XZPRV_TEST_SEED", "restore_height": 0},
            "expected": {
                "primary_address": "addr-0",
                "addresses": ["addr-0", "addr-1", "addr-2"],
                "balance": {"total": 1500, "spendable": 1500, "pending": 0},
                "history": [],
                "reconciliation_rule": None,
                "address_balances": expected
                + [{"address": "addr-2", "total": 0, "spendable": 0, "pending": 0}],
            },
        }
        wrong = fixture_from_dict(data)
        engine = MockEngine(Asset.XMR)
        # The mock reports only the addresses the expectation lists, so drop
        # addr-2 from the snapshot's list by recovering the plain fixture first.
        report = engine.recover(fixture(expected))
        checks = self.names(run_checks(wrong, report))
        self.assertFalse(checks["address_balances_match"])
        self.assertFalse(checks["address_set_matches"])


if __name__ == "__main__":
    unittest.main()
