# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""What an operation would disclose before it happens.

A wallet cannot make a chain post-quantum, and it cannot undo the privacy a
payment gives away once it is on chain. What it can do is refuse to stay quiet
about the two disclosures that are entirely in the user's hands: reusing an
address, and handing a view key to someone. Both are cheap to warn about and
expensive to get wrong, because the exposure is retroactive: everything already
paid to an address stays linked to it, and a view key keeps reading payments
made after it was shared.

This module only produces warnings. It never blocks an operation, and it never
touches key material: the checks are about what would be disclosed, not about
the keys themselves.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"


@dataclass(frozen=True)
class Disclosure:
    """One thing an operation would reveal, and why it matters."""

    kind: str
    severity: Severity
    message: str

    def as_dict(self) -> dict:
        return {"kind": self.kind, "severity": self.severity.value, "message": self.message}


def assess_receipt(address: str, previous_receipts: list[str]) -> list[Disclosure]:
    """Warn when an address has already been paid to.

    Reuse is the one privacy mistake that compounds: every payment to the same
    address is linked to the others by the address alone, and no future upgrade
    can unlink them.
    """

    if not address:
        raise ValueError("address must not be empty")
    if address in previous_receipts:
        return [
            Disclosure(
                kind="address_reuse",
                severity=Severity.WARNING,
                message=(
                    "this address has already received a payment; every payment to it is linked "
                    "to the others by the address alone. Use a fresh subaddress for each receipt"
                ),
            )
        ]
    return [
        Disclosure(
            kind="fresh_address",
            severity=Severity.INFO,
            message="a fresh address for this receipt keeps it unlinked from earlier payments",
        )
    ]


def assess_address_export(address: str, receipts: int = 0) -> list[Disclosure]:
    """Warn when publishing an address that already has history."""

    if not address:
        raise ValueError("address must not be empty")
    if receipts > 0:
        return [
            Disclosure(
                kind="address_export_with_history",
                severity=Severity.WARNING,
                message=(
                    f"this address already has {receipts} payment(s); publishing it publishes that "
                    "history and invites more payments to be linked to it"
                ),
            )
        ]
    return [
        Disclosure(
            kind="address_export",
            severity=Severity.INFO,
            message="publishing an unused address reveals only that the address exists",
        )
    ]


def assess_view_key(scope: str = "full") -> list[Disclosure]:
    """A view key always discloses, so this always warns.

    A view key cannot spend, which is exactly why it gets shared too casually:
    whoever holds it reads every payment to the wallet and its balance, now and
    for as long as the key is valid. There is no version of that which is free.
    """

    if scope not in ("full", "scoped"):
        raise ValueError(f"unknown view key scope {scope!r}")
    if scope == "scoped":
        return [
            Disclosure(
                kind="view_key_shared_scoped",
                severity=Severity.WARNING,
                message=(
                    "a scoped view key discloses every payment to the addresses it covers, "
                    "including payments made after it was shared"
                ),
            )
        ]
    return [
        Disclosure(
            kind="view_key_shared_full",
            severity=Severity.WARNING,
            message=(
                "a full view key discloses every payment this wallet has received, its balance, "
                "and every payment it receives while the key is in someone else's hands"
            ),
        )
    ]


def summarise(disclosures: list[Disclosure]) -> dict:
    """A compact shape a UI or a CLI can print."""

    warnings = [item for item in disclosures if item.severity is Severity.WARNING]
    return {
        "warnings": len(warnings),
        "items": [item.as_dict() for item in disclosures],
    }


def console_lines(addresses: list[str], history_rows: int = 0) -> tuple[str, ...]:
    """The disclosure section the test console prints under a run.

    Pure, so it can be tested without GTK: the console hands it the addresses it
    is about to display and the number of history rows behind them.
    """

    lines: list[str] = ["DISCLOSURE CHECK (what sharing these addresses would reveal)"]
    seen: set[str] = set()

    def add(disclosures: list[Disclosure]) -> None:
        for item in disclosures:
            if item.message in seen:
                continue
            seen.add(item.message)
            lines.append(f"  {item.severity.value}: {item.message}")

    counts: dict[str, int] = {}
    for address in addresses:
        counts[address] = counts.get(address, 0) + 1
    reused = [address for address, count in counts.items() if count > 1]
    if reused:
        for address in reused:
            add(assess_receipt(address, [address]))
    elif addresses:
        add(assess_receipt(addresses[0], []))
    if addresses:
        add(assess_address_export(addresses[0], receipts=history_rows))
    add(assess_view_key())
    return tuple(lines)
