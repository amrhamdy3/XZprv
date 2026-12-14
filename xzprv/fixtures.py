# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Loading and validation of recovery fixtures.

A fixture is the only input the acceptance harness trusts. Stage 0 fixtures are
synthetic: hand-built values with placeholder addresses that are not valid
mainnet addresses. A fixture is rejected outright if it carries secret
material, claims to be non-synthetic, or uses an unknown schema version.
"""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from importlib import resources

from .errors import FixtureError
from .models import AddressBalance, Asset, Balance, Direction, ExpectedWallet, HistoryEntry

SCHEMA_VERSION = 1

ALLOWED_TOP_KEYS = {
    "fixture_id",
    "schema_version",
    "synthetic",
    "asset",
    "unit",
    "provenance",
    "wallet",
    "expected",
    "notes",
}

# The wallet block may reference a seed, never contain one.
ALLOWED_WALLET_KEYS = {
    "scenario",
    "seed_ref",
    "chain",
    "wallet_file_ref",
    "restore_height",
}

FORBIDDEN_KEYS = {
    "seed",
    "seed_phrase",
    "seedphrase",
    "mnemonic",
    "mnemonics",
    "private_key",
    "privatekey",
    "spend_key",
    "view_key",
    "secret",
    "passphrase",
    "password",
    "key",
    "keys",
}


@dataclass(frozen=True)
class Fixture:
    fixture_id: str
    asset: Asset
    synthetic: bool
    provenance: Mapping[str, Any]
    wallet: Mapping[str, Any]
    expected: ExpectedWallet
    path: Path | None = None

    @property
    def restore_height(self) -> int | None:
        value = self.wallet.get("restore_height")
        return value if isinstance(value, int) else None

    @property
    def scenario(self) -> str:
        return str(self.wallet.get("scenario", ""))

    @property
    def chain(self) -> str | None:
        value = self.wallet.get("chain")
        return value.strip() if isinstance(value, str) and value.strip() else None


def _find_forbidden_keys(node: Any, trail: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            here = f"{trail}.{key}" if trail else str(key)
            if str(key).strip().lower() in FORBIDDEN_KEYS:
                found.append(here)
            found.extend(_find_forbidden_keys(value, here))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            found.extend(_find_forbidden_keys(value, f"{trail}[{index}]"))
    return found


def _require(mapping: Mapping[str, Any], key: str, where: str) -> Any:
    if key not in mapping:
        raise FixtureError(f"{where}: missing required key {key!r}")
    return mapping[key]


def _as_int(value: Any, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise FixtureError(f"{where}: expected an integer atomic amount, got {type(value).__name__}")
    return value


def _parse_history(raw: Any, where: str) -> tuple[HistoryEntry, ...]:
    if not isinstance(raw, list):
        raise FixtureError(f"{where}: history must be a list")
    entries: list[HistoryEntry] = []
    for index, item in enumerate(raw):
        spot = f"{where}.history[{index}]"
        if not isinstance(item, dict):
            raise FixtureError(f"{spot}: entry must be an object")
        try:
            direction = Direction(str(_require(item, "direction", spot)))
        except ValueError as exc:
            raise FixtureError(f"{spot}: direction must be 'in' or 'out'") from exc
        height = item.get("height")
        if height is not None:
            height = _as_int(height, f"{spot}.height")
        try:
            entries.append(
                HistoryEntry(
                    txid=str(_require(item, "txid", spot)),
                    direction=direction,
                    amount=_as_int(_require(item, "amount", spot), f"{spot}.amount"),
                    confirmations=_as_int(_require(item, "confirmations", spot), f"{spot}.confirmations"),
                    height=height,
                    is_change=bool(item.get("is_change", False)),
                    label=str(item.get("label", "")),
                )
            )
        except (ValueError, TypeError) as exc:
            raise FixtureError(f"{spot}: {exc}") from exc
    return tuple(entries)


def fixture_from_dict(data: Mapping[str, Any], path: Path | None = None) -> Fixture:
    where = str(path) if path else "<fixture>"
    if not isinstance(data, dict):
        raise FixtureError(f"{where}: fixture root must be an object")

    unknown = set(data) - ALLOWED_TOP_KEYS
    if unknown:
        raise FixtureError(f"{where}: unknown top-level keys {sorted(unknown)}")

    forbidden = _find_forbidden_keys(data)
    if forbidden:
        raise FixtureError(
            f"{where}: fixture carries what looks like secret material at {forbidden}; "
            "fixtures may only reference a synthetic seed, never contain one"
        )

    version = _as_int(_require(data, "schema_version", where), f"{where}.schema_version")
    if version != SCHEMA_VERSION:
        raise FixtureError(f"{where}: unsupported schema_version {version}, expected {SCHEMA_VERSION}")

    if data.get("synthetic") is not True:
        raise FixtureError(
            f"{where}: only synthetic fixtures are allowed at this stage; "
            "a real wallet export must never be committed to the repo"
        )

    raw_asset = str(_require(data, "asset", where))
    try:
        asset = Asset(raw_asset)
    except ValueError as exc:
        raise FixtureError(f"{where}: unsupported asset {raw_asset!r}") from exc

    wallet = _require(data, "wallet", where)
    if not isinstance(wallet, dict):
        raise FixtureError(f"{where}.wallet: must be an object")
    unknown_wallet = set(wallet) - ALLOWED_WALLET_KEYS
    if unknown_wallet:
        raise FixtureError(f"{where}.wallet: unknown keys {sorted(unknown_wallet)}")

    expected_raw = _require(data, "expected", where)
    if not isinstance(expected_raw, dict):
        raise FixtureError(f"{where}.expected: must be an object")

    balance_raw = _require(expected_raw, "balance", f"{where}.expected")
    if not isinstance(balance_raw, dict):
        raise FixtureError(f"{where}.expected.balance: must be an object")
    try:
        balance = Balance(
            total=_as_int(_require(balance_raw, "total", f"{where}.expected.balance"), "total"),
            spendable=_as_int(_require(balance_raw, "spendable", f"{where}.expected.balance"), "spendable"),
            pending=_as_int(_require(balance_raw, "pending", f"{where}.expected.balance"), "pending"),
        )
    except ValueError as exc:
        raise FixtureError(f"{where}.expected.balance: {exc}") from exc

    addresses_raw = _require(expected_raw, "addresses", f"{where}.expected")
    if not isinstance(addresses_raw, list) or not addresses_raw:
        raise FixtureError(f"{where}.expected.addresses: must be a non-empty list")

    per_address_raw = expected_raw.get("address_balances") or []
    if not isinstance(per_address_raw, list):
        raise FixtureError(f"{where}.expected.address_balances: must be a list")
    address_balances = []
    for position, item in enumerate(per_address_raw):
        spot = f"{where}.expected.address_balances[{position}]"
        if not isinstance(item, dict):
            raise FixtureError(f"{spot}: must be an object")
        try:
            address_balances.append(
                AddressBalance(
                    address=str(_require(item, "address", spot)),
                    balance=Balance(
                        total=_as_int(_require(item, "total", spot), f"{spot}.total"),
                        spendable=_as_int(_require(item, "spendable", spot), f"{spot}.spendable"),
                        pending=_as_int(_require(item, "pending", spot), f"{spot}.pending"),
                    ),
                )
            )
        except ValueError as exc:
            raise FixtureError(f"{spot}: {exc}") from exc

    try:
        expected = ExpectedWallet(
            primary_address=str(_require(expected_raw, "primary_address", f"{where}.expected")),
            addresses=tuple(str(item) for item in addresses_raw),
            balance=balance,
            history=_parse_history(expected_raw.get("history", []), f"{where}.expected"),
            reconciliation_rule=expected_raw.get("reconciliation_rule"),
            address_balances=tuple(address_balances),
        )
    except ValueError as exc:
        raise FixtureError(f"{where}.expected: {exc}") from exc

    return Fixture(
        fixture_id=str(_require(data, "fixture_id", where)),
        asset=asset,
        synthetic=True,
        provenance=dict(data.get("provenance", {})),
        wallet=dict(wallet),
        expected=expected,
        path=path,
    )


def load_fixture(path: str | Path) -> Fixture:
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise FixtureError(f"{path}: not valid JSON: {exc}") from exc
    return fixture_from_dict(raw, path)


SHIPPED_FIXTURES: Mapping[str, str] = {
    "xmr-synthetic-0001.json": """{
  "fixture_id": "xmr-synthetic-0001",
  "schema_version": 1,
  "synthetic": true,
  "asset": "XMR",
  "unit": "piconero",
  "provenance": {
    "kind": "synthetic",
    "created": "2026-12-13",
    "note": "Hand-built placeholder values. The addresses are SYNTH- placeholders and are not valid Monero addresses. Nothing here comes from a real wallet, a live chain or a public test vector.",
    "source": "xzprv scaffold, docs/acceptance-plan.md stage 0"
  },
  "wallet": {
    "scenario": "recover a wallet that has a change output from an earlier spend",
    "seed_ref": "env:XZPRV_XMR_TEST_SEED",
    "wallet_file_ref": "synthetic-wallet-file-0001",
    "restore_height": 3100000
  },
  "expected": {
    "primary_address": "SYNTH-XMR-PRIMARY-0001",
    "addresses": [
      "SYNTH-XMR-PRIMARY-0001",
      "SYNTH-XMR-SUB-0002"
    ],
    "balance": {
      "total": 2500000000000,
      "spendable": 2100000000000,
      "pending": 400000000000
    },
    "history": [
      {
        "txid": "SYNTH-XMR-TX-0001",
        "direction": "in",
        "amount": 2000000000000,
        "confirmations": 240,
        "height": 3100000,
        "is_change": false,
        "label": "first deposit"
      },
      {
        "txid": "SYNTH-XMR-TX-0002",
        "direction": "out",
        "amount": 500000000000,
        "confirmations": 120,
        "height": 3100500,
        "is_change": false,
        "label": "payment"
      },
      {
        "txid": "SYNTH-XMR-TX-0002",
        "direction": "in",
        "amount": 480000000000,
        "confirmations": 120,
        "height": 3100500,
        "is_change": true,
        "label": "change returned from the payment"
      },
      {
        "txid": "SYNTH-XMR-TX-0003",
        "direction": "in",
        "amount": 1000000000000,
        "confirmations": 30,
        "height": 3101000,
        "is_change": false,
        "label": "second deposit, not yet unlocked"
      }
    ],
    "reconciliation_rule": "in_minus_out"
  },
  "notes": [
    "in_minus_out holds here because the fixture was built so that non-change incoming minus outgoing equals the declared total",
    "the change row is what a naive restore is most likely to drop, so it is the row this fixture is built to catch"
  ]
}
""",
    "zec-synthetic-0001.json": """{
  "fixture_id": "zec-synthetic-0001",
  "schema_version": 1,
  "synthetic": true,
  "asset": "ZEC",
  "unit": "zatoshi",
  "provenance": {
    "kind": "synthetic",
    "created": "2026-12-13",
    "note": "Hand-built placeholder values. The addresses are SYNTH- placeholders and are not valid Zcash addresses. Nothing here comes from a real wallet, a live chain or a public test vector.",
    "source": "xzprv scaffold, docs/acceptance-plan.md stage 0"
  },
  "wallet": {
    "scenario": "recover a wallet with a shielded receipt, a transparent receipt and a change note",
    "seed_ref": "env:XZPRV_ZEC_TEST_SEED",
    "wallet_file_ref": "synthetic-wallet-file-0002",
    "restore_height": 3400000
  },
  "expected": {
    "primary_address": "SYNTH-ZEC-U-0001",
    "addresses": [
      "SYNTH-ZEC-U-0001",
      "SYNTH-ZEC-T-0002"
    ],
    "balance": {
      "total": 2800000000,
      "spendable": 1800000000,
      "pending": 1000000000
    },
    "history": [
      {
        "txid": "SYNTH-ZEC-TX-0001",
        "direction": "in",
        "amount": 2500000000,
        "confirmations": 90,
        "height": 3400000,
        "is_change": false,
        "label": "shielded receipt"
      },
      {
        "txid": "SYNTH-ZEC-TX-0002",
        "direction": "out",
        "amount": 500000000,
        "confirmations": 60,
        "height": 3400050,
        "is_change": false,
        "label": "payment to a shielded address"
      },
      {
        "txid": "SYNTH-ZEC-TX-0002",
        "direction": "in",
        "amount": 200000000,
        "confirmations": 60,
        "height": 3400050,
        "is_change": true,
        "label": "change note returned from the payment"
      },
      {
        "txid": "SYNTH-ZEC-TX-0003",
        "direction": "in",
        "amount": 800000000,
        "confirmations": 20,
        "height": 3400100,
        "is_change": false,
        "label": "transparent receipt, still confirming"
      }
    ],
    "reconciliation_rule": null
  },
  "notes": [
    "no balance-from-history rule is declared: pool accounting across transparent and shielded value is not modelled in this scaffold yet",
    "the amounts happen to add up, but the harness is not allowed to assume that"
  ]
}
""",
}

_SHIPPED_DIR: Path | None = None


def shipped_fixtures_dir() -> Path:
    """Return a directory holding the fixtures that ship inside the package.

    An installed wheel has no source checkout, so the default fixtures cannot be
    a relative path like ``tests/fixtures``. The fixtures live in this module and
    are written to a temporary directory once per process, so a wheel install can
    run the acceptance harness with nothing else on disk.
    """

    global _SHIPPED_DIR
    if _SHIPPED_DIR is not None and _SHIPPED_DIR.is_dir():
        return _SHIPPED_DIR
    target = Path(tempfile.mkdtemp(prefix="xzprv-fixtures-"))
    for name, text in SHIPPED_FIXTURES.items():
        (target / name).write_text(text, encoding="utf-8")
    _SHIPPED_DIR = target
    return target


def load_fixtures(directory: str | Path) -> list[Fixture]:
    directory = Path(directory)
    fixtures = [load_fixture(path) for path in sorted(directory.glob("*.json"))]
    if not fixtures:
        raise FixtureError(f"{directory}: no fixture files found")
    return fixtures
