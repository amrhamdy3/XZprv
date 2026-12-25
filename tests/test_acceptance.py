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
    # A different wallet, not a self-contradictory snapshot: the primary address
    # and the address list move together, which is what a wrong derivation looks
    # like. WalletSnapshot refuses the contradictory shape on purpose.
    return dataclasses.replace(
        snapshot,
        primary_address="SYNTH-WRONG-ADDRESS",
        addresses=tuple(
            "SYNTH-WRONG-ADDRESS" if item == snapshot.primary_address else item
            for item in snapshot.addresses
        ),
    )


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


class LiveNotesEngine(MockRecoveryEngine):
    """An adapter that writes a live chain reading into ``notes``.

    The XMR adapter does exactly this ("chain height after scan: N"), so two
    recoveries of one wallet differ in ``notes`` as soon as a block arrives
    between them.
    """

    def __init__(self, asset):
        super().__init__(asset)
        self.engine_id = "mock-live-notes://xmr"
        self._calls = 0

    def recover(self, fixture):
        self._calls += 1
        return dataclasses.replace(
            super().recover(fixture),
            notes=(f"monero-wallet-rpc v0.18.1.0 at http://127.0.0.1:1", f"chain height after scan: {3312044 + self._calls}"),
        )


class DriftingEngine(MockRecoveryEngine):
    """A second recovery that comes back with a different balance."""

    def __init__(self, asset):
        super().__init__(asset)
        self.engine_id = "mock-drifting://xmr"
        self._calls = 0

    def recover(self, fixture):
        snapshot = super().recover(fixture)
        self._calls += 1
        if self._calls == 1:
            return snapshot
        # spendable + pending must still equal total, so the check that fails is
        # repeatability, not the model's own invariant.
        balance = dataclasses.replace(
            snapshot.balance,
            total=snapshot.balance.total + 1,
            pending=snapshot.balance.pending + 1,
        )
        return dataclasses.replace(snapshot, balance=balance)


class RepeatabilityTests(unittest.TestCase):
    """``recovery_is_repeatable`` must fail for a wallet that recovered twice
    differently, and only for that.

    A live adapter's notes carry the chain height, so the check used to go red
    on a perfectly good recovery whenever a block arrived in between.
    """

    def setUp(self):
        self.fixture = load_fixture(FIXTURE_DIR / "xmr-synthetic-0001.json")

    def _check(self, engine):
        report = run_acceptance(engine, self.fixture)
        return {check.name: check for check in report.checks}["recovery_is_repeatable"]

    def test_a_changing_live_reading_does_not_fail_the_check(self):
        check = self._check(LiveNotesEngine(self.fixture.asset))
        self.assertTrue(check.ok, check.detail)

    def test_a_wallet_that_recovers_differently_still_fails_the_check(self):
        check = self._check(DriftingEngine(self.fixture.asset))
        self.assertFalse(check.ok, check.detail)


class AcceptanceHappyPathTests(unittest.TestCase):
    def test_mock_passes_for_the_shipped_fixture(self):
        reports = run_suite(mock_engines(), load_fixtures(FIXTURE_DIR))
        self.assertEqual(len(reports), 1)
        for report in reports:
            self.assertEqual(report.status, PASS, report.as_dict())
            self.assertEqual(report.failed_checks, [])

    def test_summary_counts_mock_passes_only(self):
        reports = run_suite(mock_engines(), load_fixtures(FIXTURE_DIR))
        summary = summarise(reports)
        self.assertEqual(summary["mock_pass"], 1)
        self.assertEqual(summary["native_pass"], 0)

    def test_reconciliation_check_runs_when_the_fixture_declares_it(self):
        fixture = load_fixture(FIXTURE_DIR / "xmr-synthetic-0001.json")
        snapshot = MockRecoveryEngine(Asset.XMR).recover(fixture)
        checks = {check.name: check for check in run_checks(fixture, snapshot)}
        self.assertIn("history_reconciles_to_balance", checks)
        self.assertNotIn("not applicable", checks["history_reconciles_to_balance"].detail)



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
