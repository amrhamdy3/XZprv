# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The receive path: show an address, then notice a payment arriving.

The address is the engine's own, derived from the wallet's keys inside the
engine; this module only displays it and checks which network it belongs to.

Noticing a payment is a loop over two engine calls: ``refresh`` (scan from where
the wallet stopped) and ``incoming`` (what the wallet now sees). A payment is
reported when its transaction id and receiving address index have not been seen
before, so the same payment is never reported twice, and a payment that is still
in the mempool is reported as such rather than as confirmed money.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Iterable, Mapping, Sequence

from . import exposure
from .errors import XzprvError
from .networks import Network, classify_address, profile


class ReceiveError(XzprvError):
    """The receive path could not be set up or read."""


class ReceiveTimeout(ReceiveError):
    """No payment arrived inside the window that was asked for."""

    def __init__(self, message: str, receipts: Sequence["Receipt"] = ()) -> None:
        super().__init__(message)
        self.receipts = tuple(receipts)


@dataclass(frozen=True)
class Receipt:
    """One incoming payment the wallet can see."""

    address: str
    network: Network | None
    txid: str
    amount: int
    confirmations: int
    height: int | None
    in_pool: bool
    address_index: int = 0

    def __post_init__(self) -> None:
        if not self.txid or not isinstance(self.txid, str):
            raise ReceiveError("a receipt needs a transaction id")
        if not self.address:
            raise ReceiveError("a receipt needs the address it was paid to")
        if isinstance(self.amount, bool) or not isinstance(self.amount, int) or self.amount <= 0:
            raise ReceiveError(f"a receipt's amount must be a positive piconero integer, not {self.amount!r}")
        if self.confirmations < 0:
            raise ReceiveError("confirmations cannot be negative")

    def key(self) -> tuple[str, int]:
        """Identity of a payment: its transaction and the address that received it."""

        return (self.txid, self.address_index)

    @property
    def settled(self) -> bool:
        return not self.in_pool and self.confirmations > 0

    def as_dict(self) -> dict:
        return {
            "txid": self.txid,
            "address": self.address,
            "address_index": self.address_index,
            "amount_piconero": self.amount,
            "confirmations": self.confirmations,
            "height": self.height,
            "in_pool": self.in_pool,
            "network": self.network.value if self.network else None,
        }

    def lines(self) -> tuple[str, ...]:
        state = "in the mempool, not in a block yet" if self.in_pool else (
            f"{self.confirmations} confirmation(s)" + (f", block {self.height}" if self.height else "")
        )
        return (
            f"received {self.amount} piconero ({format_xmr(self.amount)} XMR)",
            f"  transaction {self.txid}",
            f"  to address {self.address}" + (f" (index {self.address_index})" if self.address_index else ""),
            f"  {state}",
        )


@dataclass(frozen=True)
class AddressCard:
    """What the wallet shows a payer, and what showing it would disclose."""

    address: str
    network: Network | None
    matches_network: bool
    disclosures: tuple[exposure.Disclosure, ...] = ()

    def lines(self) -> tuple[str, ...]:
        label = profile(self.network).label if self.network else "unknown network"
        rows = [f"address ({label}): {self.address}"]
        if not self.matches_network:
            rows.append(
                "  WARNING: this address is not on the network this wallet was started for; do not use it"
            )
        for item in self.disclosures:
            rows.append(f"  {item.severity.value}: {item.message}")
        return tuple(rows)


def format_xmr(piconero: int) -> str:
    """A piconero amount as XMR, without floating point."""

    whole, fraction = divmod(int(piconero), 10**12)
    if not fraction:
        return str(whole)
    return f"{whole}.{fraction:012d}".rstrip("0")


def parse_xmr(text: str) -> int:
    """An XMR amount as an exact piconero integer.

    Refuses anything that is not an exact number of piconero: a wallet that
    rounds an amount the user typed is a wallet that sends a different amount.
    """

    from decimal import Decimal, InvalidOperation

    raw = (text or "").strip().replace("_", "")
    if not raw:
        raise ReceiveError("an amount is required")
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise ReceiveError(f"{text!r} is not an amount") from exc
    if not value.is_finite():
        # Decimal accepts "Infinity", "-Infinity" and "NaN". None of them is an
        # amount, and int() of an infinity raises OverflowError out of a command
        # that promised a refusal.
        raise ReceiveError(f"{text!r} is not an amount: it has no finite value")
    if value <= 0:
        raise ReceiveError("an amount must be greater than zero")
    scaled = value * Decimal(10**12)
    if scaled != scaled.to_integral_value():
        raise ReceiveError(f"{text!r} is more precise than a piconero; XMR has 12 decimal places")
    return int(scaled)


def _is_count(value) -> bool:
    """Whether a value is a non-negative whole number an engine could mean."""

    return not isinstance(value, bool) and isinstance(value, int) and value >= 0


def receipts_from_transfers(
    rows: Iterable[Mapping],
    *,
    address: str,
    network: Network | None,
) -> list[Receipt]:
    """Turn the engine's incoming rows into receipts, dropping anything unusable."""

    receipts: list[Receipt] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        txid = str(row.get("txid") or "")
        amount = row.get("amount")
        if not txid or isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            # A malformed row is not a payment. Skipping it here means a broken
            # engine row can never be shown to a user as money received.
            continue
        index = 0
        subaddr = row.get("subaddr_index")
        if isinstance(subaddr, Mapping):
            minor = subaddr.get("minor", 0)
            if not _is_count(minor):
                # A row whose subaddress index is not a number cannot be keyed,
                # and this function's contract is to drop what it cannot use.
                continue
            index = minor
        confirmations = row.get("confirmations", 0)
        if not _is_count(confirmations):
            continue
        height = row.get("height")
        if height is not None and not _is_count(height):
            continue
        paid_to = str(row.get("address") or address)
        bucket = str(row.get("bucket") or "")
        receipts.append(
            Receipt(
                address=paid_to,
                network=classify_address(paid_to) or network,
                txid=txid,
                amount=amount,
                confirmations=confirmations,
                height=height,
                in_pool=bucket == "pool" or bool(row.get("in_pool", False)),
                address_index=index,
            )
        )
    receipts.sort(key=lambda item: (item.height or 10**9, item.txid))
    return receipts


def unseen(seen: Iterable[tuple[str, int]], receipts: Iterable[Receipt]) -> list[Receipt]:
    known = set(seen)
    return [item for item in receipts if item.key() not in known]


def address_card(
    engine,
    network: Network,
    *,
    previous_receipts: Sequence[str] = (),
) -> AddressCard:
    """The wallet's own address, with the network check and the disclosure lines."""

    address = engine.address()
    found = classify_address(address)
    disclosures = tuple(exposure.assess_receipt(address, list(previous_receipts)))
    return AddressCard(
        address=address,
        network=found,
        matches_network=found == network,
        disclosures=disclosures,
    )


def watch(
    engine,
    *,
    address: str,
    network: Network,
    seen: Iterable[tuple[str, int]] = (),
    expect: int | None = None,
    min_confirmations: int = 0,
    timeout: float = 600.0,
    interval: float = 2.0,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> list[Receipt]:
    """Wait for a payment the wallet has not seen before.

    Returns every new payment that meets the caller's conditions, oldest first.
    Raises :class:`ReceiveTimeout` when the window closes, carrying whatever
    arrived and did not match, so a wrong amount is visible rather than silent.
    """

    if timeout <= 0:
        raise ReceiveError("a watch needs a positive timeout")
    if expect is not None and (isinstance(expect, bool) or not isinstance(expect, int) or expect <= 0):
        raise ReceiveError(f"expect must be a positive piconero amount, not {expect!r}")

    deadline = clock() + timeout
    while True:
        engine.refresh()
        rows = engine.incoming()
        receipts = receipts_from_transfers(rows, address=address, network=network)
        fresh = unseen(seen, receipts)
        ready = [
            item
            for item in fresh
            if item.confirmations >= min_confirmations and (expect is None or item.amount == expect)
        ]
        if ready:
            return ready
        if clock() >= deadline:
            raise ReceiveTimeout(
                f"no matching payment to {address} within {timeout:.0f}s",
                fresh,
            )
        sleep(interval)
