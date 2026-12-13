# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The harness has to have teeth.

These tests take a passing mock run and then break exactly one thing at a time,
the way a buggy restore would, and check that the harness reports a failure on
the check that should catch it.
"""

import dataclasses
import unittest
from pathlib import Path

from xzprv.acceptance import FAIL, PASS, run_acceptance, run_checks, run_suite, summarise
from xzprv.engines.mock import MockRecoveryEngine
from xzprv.engines.registry import mock_engines
from xzprv.fixtures import load_fixture, load_fixtures
from xzprv.models import Asset

FIXTURE_DIR = Path(__file__).parent / "fixtures"


class TamperingEngine(MockRecoveryEngine):
    """Replays a fixture, then damages the snapshot the way a real bug would."""

    def __init__(self, asset, damage):
        super().__init__(asset)
        self.engine_id = f"mock-tampered://{asset.value.lower()}"
        self._damage = damage

    def recover(self, fixture):
        return self._damage(super().recover(fixture))


def drop_change_rows(snapshot):
    return dataclasses.replace(
        snapshot, history=tuple(row for row in snapshot.history if not row.is_change)
    )


def wrong_address(snapshot):
    return dataclasses.replace(snapshot, primary_address="SYNTH-WRONG-ADDRESS")


def wrong_balance(snapshot):
    # Keeps spendable + pending == total so the failure comes from the
    # comparison with the fixture, not from the model's own invariant.
    balance = dataclasses.replace(
        snapshot.balance,
        total=snapshot.balance.total - 1,
        pending=snapshot.balance.pending - 1,
    )
    return dataclasses.replace(snapshot, balance=balance)


def claim_not_synthetic(snapshot):
    return dataclasses.replace(snapshot, synthetic=False)


def truncate_history(snapshot):
    return dataclasses.replace(snapshot, history=snapshot.history[:1])


class AcceptanceHappyPathTests(unittest.TestCase):
    def test_mock_passes_for_both_assets(self):
        reports = run_suite(mock_engines(), load_fixtures(FIXTURE_DIR))
        self.assertEqual(len(reports), 2)
        for report in reports:
            self.assertEqual(report.status, PASS, report.as_dict())
            self.assertEqual(report.failed_checks, [])

    def test_summary_counts_mock_passes_only(self):
        reports = run_suite(mock_engines(), load_fixtures(FIXTURE_DIR))
        summary = summarise(reports)
        self.assertEqual(summary["mock_pass"], 2)
        self.assertEqual(summary["native_pass"], 0)

    def test_reconciliation_check_runs_when_the_fixture_declares_it(self):
        fixture = load_fixture(FIXTURE_DIR / "xmr-synthetic-0001.json")
        snapshot = MockRecoveryEngine(Asset.XMR).recover(fixture)
        checks = {check.name: check for check in run_checks(fixture, snapshot)}
        self.assertIn("history_reconciles_to_balance", checks)
        self.assertNotIn("not applicable", checks["history_reconciles_to_balance"].detail)

    def test_reconciliation_check_is_skipped_honestly_for_zec(self):
        fixture = load_fixture(FIXTURE_DIR / "zec-synthetic-0001.json")
        snapshot = MockRecoveryEngine(Asset.ZEC).recover(fixture)
        checks = {check.name: check for check in run_checks(fixture, snapshot)}
        self.assertTrue(checks["history_reconciles_to_balance"].ok)
        self.assertIn("not applicable", checks["history_reconciles_to_balance"].detail)


class AcceptanceCatchesBugsTests(unittest.TestCase):
    def setUp(self):
        self.xmr = load_fixture(FIXTURE_DIR / "xmr-synthetic-0001.json")

    def _report(self, damage):
        return run_acceptance(TamperingEngine(Asset.XMR, damage), self.xmr)

    def test_dropped_change_outputs_fail(self):
        report = self._report(drop_change_rows)
        self.assertEqual(report.status, FAIL)
        self.assertIn("change_outputs_present", report.failed_checks)
        self.assertIn("history_count_matches", report.failed_checks)

    def test_wrong_address_fails(self):
        report = self._report(wrong_address)
        self.assertEqual(report.status, FAIL)
        self.assertIn("primary_address_recovered", report.failed_checks)

    def test_wrong_balance_fails(self):
        report = self._report(wrong_balance)
        self.assertEqual(report.status, FAIL)
        self.assertIn("balance_total_matches", report.failed_checks)
        self.assertIn("history_reconciles_to_balance", report.failed_checks)

    def test_mock_output_claiming_to_be_real_fails(self):
        report = self._report(claim_not_synthetic)
        self.assertEqual(report.status, FAIL)
        self.assertIn("mock_output_labelled_synthetic", report.failed_checks)

    def test_truncated_history_fails(self):
        report = self._report(truncate_history)
        self.assertEqual(report.status, FAIL)
        self.assertIn("history_count_matches", report.failed_checks)
        self.assertIn("change_outputs_present", report.failed_checks)

    def test_failure_report_names_the_check_not_just_a_status(self):
        report = self._report(drop_change_rows)
        payload = report.as_dict()
        self.assertEqual(payload["status"], FAIL)
        self.assertTrue(payload["failed_checks"])
        self.assertTrue(all("detail" in check for check in payload["checks"]))


if __name__ == "__main__":
    unittest.main()
