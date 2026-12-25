# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Core data models shared by the application layer and wallet engines.

Amounts are always integer atomic units exactly as an engine reports them:
piconero for XMR (1 XMR = 10**12).
This layer never uses floating point for amounts.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class ModelError(ValueError):
    """A model was constructed with values that cannot describe a wallet."""


class Asset(str, Enum):
    XMR = "XMR"

    @property
    def atomic_unit(self) -> str:
        return "piconero"


class EngineKind(str, Enum):
    """Where a snapshot came from.

    Every result carries this so a synthetic pass can never be mistaken for a
    real wallet. MOCK replays a fixture and never touches a wallet or a node.
    NATIVE drives a real engine (RPC or FFI).
    """

    MOCK = "mock"
    NATIVE = "native"


class Direction(str, Enum):
    IN = "in"
    OUT = "out"


@dataclass(frozen=True)
class Balance:
    """Balance split as the acceptance harness compares it.

    Engines map their own fields onto this: monero-wallet-rpc balance plus
    unlocked_balance map to total and spendable. ``spendable + pending ==
    total`` is enforced here so an adapter cannot report a split that does not
    add up.
    """

    total: int
    spendable: int
    pending: int

    def __post_init__(self) -> None:
        for name in ("total", "spendable", "pending"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int):
                raise ModelError(f"{name} must be an integer atomic amount")
            if value < 0:
                raise ModelError(f"{name} must not be negative")
        if self.spendable + self.pending != self.total:
            raise ModelError(
                "spendable + pending must equal total "
                f"({self.spendable} + {self.pending} != {self.total})"
            )


@dataclass(frozen=True)
class HistoryEntry:
    """One wallet-level transfer row.

    ``is_change`` marks a change output returned to the wallet in the same
    transaction as an outgoing transfer. Change rows are part of a correct
    recovery: a restore that silently drops them returns a plausible history
    that is not the real one.
    """

    txid: str
    direction: Direction
    amount: int
    confirmations: int
    height: int | None = None
    is_change: bool = False
    label: str = ""

    def __post_init__(self) -> None:
        if not self.txid or not isinstance(self.txid, str):
            raise ModelError("txid must be a non-empty string")
        if isinstance(self.amount, bool) or not isinstance(self.amount, int) or self.amount <= 0:
            raise ModelError("amount must be a positive integer atomic amount")
        if (
            isinstance(self.confirmations, bool)
            or not isinstance(self.confirmations, int)
            or self.confirmations < 0
        ):
            raise ModelError("confirmations must be a non-negative integer")
        if self.height is not None and (
            isinstance(self.height, bool) or not isinstance(self.height, int) or self.height < 0
        ):
            raise ModelError("height must be a non-negative integer or None")

    def key(self) -> tuple:
        """Identity of a row for set comparison, ignoring confirmations."""
        return (self.txid, self.direction.value, self.amount, self.is_change)


@dataclass(frozen=True)
class AddressBalance:
    """The balance an engine reports behind one address."""

    address: str
    balance: Balance

    def __post_init__(self) -> None:
        if not self.address:
            raise ModelError("address must not be empty")


@dataclass(frozen=True)
class ExpectedWallet:
    """What a recovered wallet must produce, as declared by a fixture."""

    primary_address: str
    addresses: tuple[str, ...]
    balance: Balance
    history: tuple[HistoryEntry, ...]
    reconciliation_rule: str | None = None
    address_balances: tuple[AddressBalance, ...] = ()

    def __post_init__(self) -> None:
        if not self.primary_address:
            raise ModelError("primary_address must not be empty")
        if not self.addresses:
            raise ModelError("addresses must not be empty")
        if self.primary_address not in self.addresses:
            raise ModelError("primary_address must appear in addresses")
        if self.reconciliation_rule not in (None, "in_minus_out"):
            raise ModelError(f"unknown reconciliation_rule {self.reconciliation_rule!r}")
        for item in self.address_balances:
            if item.address not in self.addresses:
                raise ModelError(f"address_balances names {item.address!r}, which is not in addresses")


@dataclass(frozen=True)
class WalletSnapshot:
    """A wallet as an engine reports it, normalised for the harness."""

    asset: Asset
    engine_id: str
    engine_kind: EngineKind
    primary_address: str
    addresses: tuple[str, ...]
    balance: Balance
    history: tuple[HistoryEntry, ...]
    restore_height: int | None = None
    synthetic: bool = False
    notes: tuple[str, ...] = ()
    address_balances: tuple[AddressBalance, ...] = ()

    def __post_init__(self) -> None:
        # The same invariants ExpectedWallet holds, because a snapshot that
        # contradicts itself compares wrong downstream and the harness reports
        # the wrong check as the failure.
        if not self.primary_address:
            raise ModelError("a snapshot's primary_address must not be empty")
        if not self.addresses:
            raise ModelError("a snapshot must list at least one address")
        if self.primary_address not in self.addresses:
            raise ModelError("a snapshot's primary_address must appear in its addresses")
        for item in self.address_balances:
            if item.address not in self.addresses:
                raise ModelError(
                    f"a snapshot's address_balances names {item.address!r}, which is not in addresses"
                )
