# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Recovery acceptance harness.

The rule this harness encodes, from a 13 Dec 2026 finding in Cake Wallet:
a restore is not accepted because the same address appeared. It is accepted
when the recovered wallet returns the expected balance and the expected
history, including the change outputs from earlier spends.

The harness only asserts what a fixture declares. When a fixture declares no
balance-from-history rule, the harness says so instead of inventing one.

Run: python3 -m xzprv.acceptance   (or pass --fixtures DIR to use another set)
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from typing import Iterable, Sequence

from .engines.base import WalletEngine
from .engines.registry import all_engines, mock_engines
from .errors import EngineError, EngineUnavailable
from .fixtures import Fixture, load_fixtures, shipped_fixtures_dir
from .models import Direction, EngineKind, WalletSnapshot

PASS = "pass"
FAIL = "fail"
UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str

    def as_dict(self) -> dict:
        return {"name": self.name, "ok": self.ok, "detail": self.detail}


@dataclass(frozen=True)
class EngineReport:
    engine_id: str
    engine_kind: str
    fixture_id: str
    status: str
    reason: str
    checks: tuple[Check, ...] = ()

    @property
    def failed_checks(self) -> list[str]:
        return [check.name for check in self.checks if not check.ok]

    def as_dict(self) -> dict:
        return {
            "engine_id": self.engine_id,
            "engine_kind": self.engine_kind,
            "fixture_id": self.fixture_id,
            "status": self.status,
            "reason": self.reason,
            "checks": [check.as_dict() for check in self.checks],
            "failed_checks": self.failed_checks,
        }


def _row_key(entry) -> tuple:
    return (
        entry.txid,
        entry.direction.value,
        entry.amount,
        entry.confirmations,
        entry.height,
        entry.is_change,
        entry.label,
    )


def run_checks(fixture: Fixture, snapshot: WalletSnapshot) -> list[Check]:
    expected = fixture.expected
    checks: list[Check] = []

    checks.append(
        Check(
            "asset_matches",
            snapshot.asset is fixture.asset,
            f"snapshot asset {snapshot.asset.value}, fixture asset {fixture.asset.value}",
        )
    )

    if snapshot.engine_kind is EngineKind.MOCK:
        checks.append(
            Check(
                "mock_output_labelled_synthetic",
                snapshot.synthetic is True,
                "a mock snapshot must be marked synthetic so it cannot pass as a real recovery",
            )
        )
    else:
        checks.append(
            Check(
                "native_output_not_synthetic",
                snapshot.synthetic is False,
                "a native snapshot must not claim synthetic data",
            )
        )

    checks.append(
        Check(
            "primary_address_recovered",
            snapshot.primary_address == expected.primary_address,
            f"got {snapshot.primary_address!r}, expected {expected.primary_address!r}",
        )
    )
    checks.append(
        Check(
            "address_set_matches",
            set(snapshot.addresses) == set(expected.addresses),
            f"got {len(snapshot.addresses)} addresses, expected {len(expected.addresses)}",
        )
    )
    checks.append(
        Check(
            "primary_address_listed",
            snapshot.primary_address in snapshot.addresses,
            "the primary address must appear in the recovered address list",
        )
    )
    checks.append(
        Check(
            "addresses_unique",
            len(set(snapshot.addresses)) == len(snapshot.addresses),
            "a recovered address list must not repeat an address",
        )
    )

    expected_by_address = {item.address: item.balance for item in expected.address_balances}
    got_by_address = {item.address: item.balance for item in snapshot.address_balances}
    if not expected_by_address:
        checks.append(
            Check(
                "address_balances_match",
                True,
                "not applicable: the fixture declares no per-address balances",
            )
        )
    else:
        disagree = [
            address
            for address, want in expected_by_address.items()
            if address not in got_by_address
            or (got_by_address[address].total, got_by_address[address].spendable)
            != (want.total, want.spendable)
        ]
        checks.append(
            Check(
                "address_balances_match",
                not disagree,
                f"all {len(expected_by_address)} declared addresses match on total and spendable"
                if not disagree
                else f"{len(disagree)} of {len(expected_by_address)} declared addresses disagree: "
                + ", ".join(sorted(disagree)[:3]),
            )
        )

    checks.append(
        Check(
            "balance_total_matches",
            snapshot.balance.total == expected.balance.total,
            f"got {snapshot.balance.total}, expected {expected.balance.total} "
            f"{snapshot.asset.atomic_unit}",
        )
    )
    checks.append(
        Check(
            "balance_split_matches",
            (snapshot.balance.spendable, snapshot.balance.pending)
            == (expected.balance.spendable, expected.balance.pending),
            f"got spendable={snapshot.balance.spendable} pending={snapshot.balance.pending}, "
            f"expected spendable={expected.balance.spendable} pending={expected.balance.pending}",
        )
    )
    checks.append(
        Check(
            "balance_split_adds_up",
            snapshot.balance.spendable + snapshot.balance.pending == snapshot.balance.total,
            "spendable + pending must equal total",
        )
    )

    checks.append(
        Check(
            "history_count_matches",
            len(snapshot.history) == len(expected.history),
            f"got {len(snapshot.history)} rows, expected {len(expected.history)}",
        )
    )
    checks.append(
        Check(
            "history_rows_match",
            tuple(_row_key(row) for row in snapshot.history)
            == tuple(_row_key(row) for row in expected.history),
            "rows must match on txid, direction, amount, confirmations, height, change flag",
        )
    )
    checks.append(
        Check(
            "history_txids_match",
            {row.txid for row in snapshot.history} == {row.txid for row in expected.history},
            "the recovered history must cover the same transactions",
        )
    )
    keys = [row.key() for row in snapshot.history]
    checks.append(
        Check(
            "history_rows_unique",
            len(set(keys)) == len(keys),
            "a recovered history must not contain the same row twice",
        )
    )

    expected_change = [row for row in expected.history if row.is_change]
    actual_change = [row for row in snapshot.history if row.is_change]
    checks.append(
        Check(
            "change_outputs_present",
            len(actual_change) == len(expected_change),
            f"got {len(actual_change)} change rows, expected {len(expected_change)}; "
            "a restore that drops change outputs returns a plausible but wrong history",
        )
    )
    if expected_change:
        expected_change_keys = {row.key() for row in expected_change}
        recovered_change_keys = {row.key() for row in actual_change}
        checks.append(
            Check(
                "change_outputs_match",
                recovered_change_keys == expected_change_keys,
                "change rows must match the expected change outputs exactly",
            )
        )

    rule = expected.reconciliation_rule
    if rule == "in_minus_out":
        incoming = sum(
            row.amount
            for row in snapshot.history
            if row.direction is Direction.IN and not row.is_change
        )
        outgoing = sum(
            row.amount for row in snapshot.history if row.direction is Direction.OUT
        )
        checks.append(
            Check(
                "history_reconciles_to_balance",
                incoming - outgoing == snapshot.balance.total,
                f"incoming {incoming} - outgoing {outgoing} = {incoming - outgoing}, "
                f"reported total {snapshot.balance.total}",
            )
        )
    elif rule is None:
        checks.append(
            Check(
                "history_reconciles_to_balance",
                True,
                "not applicable: the fixture declares no balance-from-history rule",
            )
        )
    else:
        checks.append(
            Check(
                "history_reconciles_to_balance",
                False,
                f"unknown reconciliation rule {rule!r}",
            )
        )

    return checks


RECOVERY_FIELDS = (
    "asset",
    "engine_id",
    "engine_kind",
    "primary_address",
    "addresses",
    "balance",
    "history",
    "restore_height",
    "synthetic",
    "address_balances",
)


def recovery_identity(snapshot: WalletSnapshot) -> tuple[object, ...]:
    """The part of a snapshot that a second recovery is required to reproduce.

    ``notes`` is deliberately not part of it. An adapter writes live facts into
    its notes ("chain height after scan: 3312044"), so comparing whole snapshots
    made ``recovery_is_repeatable`` fail whenever a block arrived between the two
    recoveries, on a wallet that had recovered perfectly. A red check on a good
    wallet is worse than no check: it teaches whoever reads the report to
    discount the ones that are real.
    """

    return tuple(getattr(snapshot, name) for name in RECOVERY_FIELDS)


def run_acceptance(engine: WalletEngine, fixture: Fixture) -> EngineReport:
    """Run the full acceptance suite for one engine against one fixture."""

    base = {
        "engine_id": engine.engine_id,
        "engine_kind": engine.kind.value,
        "fixture_id": fixture.fixture_id,
    }

    if engine.asset is not fixture.asset:
        return EngineReport(
            **base,
            status=UNAVAILABLE,
            reason=f"engine serves {engine.asset.value}, fixture is {fixture.asset.value}",
        )

    usable, reason = engine.available()
    if not usable:
        return EngineReport(**base, status=UNAVAILABLE, reason=reason)

    try:
        snapshot = engine.recover(fixture)
    except EngineUnavailable as exc:
        return EngineReport(**base, status=UNAVAILABLE, reason=str(exc))
    except EngineError as exc:
        return EngineReport(**base, status=FAIL, reason=f"engine error: {exc}")

    checks = run_checks(fixture, snapshot)

    try:
        second = engine.recover(fixture)
    except (EngineError, EngineUnavailable) as exc:
        checks.append(Check("recovery_is_repeatable", False, f"second recovery failed: {exc}"))
    else:
        checks.append(
            Check(
                "recovery_is_repeatable",
                recovery_identity(second) == recovery_identity(snapshot),
                "recovering the same wallet twice must give the same snapshot",
            )
        )

    status = PASS if all(check.ok for check in checks) else FAIL
    return EngineReport(**base, status=status, reason="", checks=tuple(checks))


def run_suite(engines: Iterable[WalletEngine], fixtures: Sequence[Fixture]) -> list[EngineReport]:
    reports: list[EngineReport] = []
    for fixture in fixtures:
        for engine in engines:
            if engine.asset is not fixture.asset:
                continue
            # A synthetic fixture carries placeholder addresses, so a native
            # engine cannot produce evidence from it: it is reported unavailable
            # rather than failed, and the engine stays visible in the summary.
            if fixture.synthetic and engine.kind is EngineKind.NATIVE:
                reports.append(
                    EngineReport(
                        engine_id=engine.engine_id,
                        engine_kind=engine.kind.value,
                        fixture_id=fixture.fixture_id,
                        status=UNAVAILABLE,
                        reason="synthetic fixture: placeholder addresses are not evidence for a native engine",
                    )
                )
                continue
            reports.append(run_acceptance(engine, fixture))
    return reports


def summarise(reports: Sequence[EngineReport]) -> dict:
    def count(kind: str, status: str) -> int:
        return sum(1 for r in reports if r.engine_kind == kind and r.status == status)

    return {
        "mock_pass": count(EngineKind.MOCK.value, PASS),
        "mock_fail": count(EngineKind.MOCK.value, FAIL),
        "native_pass": count(EngineKind.NATIVE.value, PASS),
        "native_fail": count(EngineKind.NATIVE.value, FAIL),
        "native_unavailable": count(EngineKind.NATIVE.value, UNAVAILABLE),
        "total": len(reports),
    }


def format_report(reports: Sequence[EngineReport]) -> str:
    lines: list[str] = []
    for report in reports:
        lines.append(f"[{report.status.upper():11}] {report.engine_kind:6} {report.engine_id} <- {report.fixture_id}")
        if report.reason:
            lines.append(f"    reason: {report.reason}")
        for check in report.checks:
            mark = "ok  " if check.ok else "FAIL"
            lines.append(f"    {mark} {check.name}: {check.detail}")
        lines.append("")
    summary = summarise(reports)
    lines.append(
        "summary: mock {mock_pass} pass / {mock_fail} fail; "
        "native {native_pass} pass / {native_fail} fail / {native_unavailable} unavailable".format(**summary)
    )
    lines.append(
        "a mock pass exercises the harness, the models and the reporting path; "
        "it is not evidence that XMR recovery works"
    )
    return "\n".join(lines)


# What each named check proves. Kept next to the checks themselves so a new
# check cannot ship without a stated meaning: tests/test_checks.py fails if the
# catalogue and the checks drift apart.
CHECK_CATALOGUE: dict[str, str] = {
    "asset_matches": "the engine served the asset the fixture describes",
    "mock_output_labelled_synthetic": "a replayed snapshot is marked synthetic, so it cannot pass as a real recovery",
    "native_output_not_synthetic": "a native snapshot does not claim to be synthetic data",
    "primary_address_recovered": "the recovered primary address equals the expected one",
    "address_set_matches": "the recovered address set equals the expected set",
    "primary_address_listed": "the primary address appears in the recovered address list",
    "addresses_unique": "the recovered address list repeats nothing",
    "address_balances_match": "the balance behind each declared address matches, when the fixture declares per-address balances",
    "balance_total_matches": "the recovered total equals the expected total, in atomic units",
    "balance_split_matches": "the recovered spendable and pending split equals the expected split",
    "balance_split_adds_up": "spendable plus pending equals the total the engine reported",
    "history_count_matches": "the recovered history has the expected number of rows",
    "history_rows_match": "every recovered row matches on txid, direction, amount, confirmations, height and change flag",
    "history_txids_match": "the recovered history covers exactly the expected transactions",
    "history_rows_unique": "no row appears twice",
    "change_outputs_present": "the number of change rows matches what the fixture expects",
    "change_outputs_match": "every change row matches exactly",
    "history_reconciles_to_balance": "incoming minus outgoing equals the reported total, when the fixture declares that rule",
    "recovery_is_repeatable": "recovering the same wallet twice gives the same snapshot",
}


def list_checks(as_json: bool = False) -> int:
    """Print the named checks and what each one proves."""

    if as_json:
        print(json.dumps(CHECK_CATALOGUE, indent=2, sort_keys=True))
        return 0
    width = max(len(name) for name in CHECK_CATALOGUE)
    for name in sorted(CHECK_CATALOGUE):
        print(f"{name:<{width}}  {CHECK_CATALOGUE[name]}")
    print(f"\n{len(CHECK_CATALOGUE)} named checks")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="XZprv recovery acceptance harness")
    parser.add_argument(
        "--fixtures",
        default=None,
        help="directory of fixture JSON files (default: the fixtures shipped in the package)",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    parser.add_argument("--only-mock", action="store_true", help="skip native engine adapters")
    args = parser.parse_args(argv)

    fixtures = load_fixtures(args.fixtures or shipped_fixtures_dir())
    engines = mock_engines() if args.only_mock else all_engines()
    reports = run_suite(engines, fixtures)

    if args.json:
        print(json.dumps({"reports": [r.as_dict() for r in reports], "summary": summarise(reports)}, indent=2))
    else:
        print(format_report(reports))

    if any(r.status == FAIL for r in reports):
        return 1
    if any(r.engine_kind == EngineKind.MOCK.value and r.status != PASS for r in reports):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
