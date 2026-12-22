# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The send path: check everything that can be checked, then let the engine sign.

Order matters here, and it is the whole design:

1. the network gate runs first, before the engine is touched, so mainnet without
   the explicit opt-in costs no RPC call and moves no money;
2. the amount and the destination are checked before the engine is asked for
   anything, so a typo or a destination on another network stops the send;
3. the wallet's own address has to belong to the network the caller named, so a
   mainnet engine cannot be driven as if it were stagenet;
4. only then is the engine asked to build and sign - and to relay, or to hold
   the relay back when the caller asked for a dry run;
5. what comes back is the engine's own transaction id, amount and fee, and a
   transaction id that is not a transaction id is refused rather than reported
   as sent.

This layer never computes a fee, never picks an output and never signs. The
engine does all three inside its own process.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from .errors import XzprvError
from .networks import Network, NetworkProfile, classify_address, profile, require_allowed


class SendRefused(XzprvError):
    """This send was not attempted, and why."""


class SendTimeout(XzprvError):
    """A transaction was relayed but did not reach the confirmations asked for."""


@dataclass(frozen=True)
class SendRequest:
    destination: str
    amount: int
    network: Network
    priority: int = 0
    opt_in_mainnet: bool = False
    relay: bool = True

    def __post_init__(self) -> None:
        if isinstance(self.amount, bool) or not isinstance(self.amount, int) or self.amount <= 0:
            raise SendRefused(f"an amount must be a positive piconero integer, not {self.amount!r}")
        if self.priority not in (0, 1, 2, 3):
            raise SendRefused(f"priority must be 0-3, not {self.priority!r}")


@dataclass(frozen=True)
class SendResult:
    """What actually happened, in the engine's own numbers."""

    destination: str
    amount: int
    fee: int
    network: Network
    txid: str
    relayed: bool
    weight: int = 0

    def as_dict(self) -> dict:
        return {
            "destination": self.destination,
            "amount_piconero": self.amount,
            "fee_piconero": self.fee,
            "network": self.network.value,
            "txid": self.txid,
            "relayed": self.relayed,
            "weight": self.weight,
        }

    def lines(self) -> tuple[str, ...]:
        from .receive import format_xmr

        head = "relayed" if self.relayed else "signed, not relayed (nothing left this machine)"
        return (
            f"{head}: {format_xmr(self.amount)} XMR ({self.amount} piconero) on {profile(self.network).label}",
            f"  to {self.destination}",
            f"  fee {format_xmr(self.fee)} XMR ({self.fee} piconero), transaction weight {self.weight}",
            f"  transaction {self.txid}",
        )


def preflight(engine, request: SendRequest) -> dict:
    """Everything that can be refused before a transaction is built.

    Returns a summary for the user; raises :class:`SendRefused` otherwise. The
    first check touches no engine at all.
    """

    prof: NetworkProfile = require_allowed(request.network, opt_in=request.opt_in_mainnet)

    destination = (request.destination or "").strip()
    if not destination:
        raise SendRefused("a destination address is required")
    destination_network = classify_address(destination)
    if destination_network is None:
        raise SendRefused(
            f"{destination[:12]}... is not an address this build can place on a network: a Monero "
            f"address is 95 characters (a standard address or a subaddress) or 106 (an integrated "
            f"address), and this one is {len(destination)}. Nothing was built."
        )
    if destination_network is not request.network:
        raise SendRefused(
            f"the destination is a {profile(destination_network).label} address, but this send is "
            f"on {prof.label}; nothing was built"
        )

    own_address = engine.address()
    own_network = classify_address(own_address)
    if own_network is not request.network:
        raise SendRefused(
            "this wallet's own address is "
            + (profile(own_network).label if own_network else "not on a network this build knows")
            + f", but the send was requested on {prof.label}; refusing to drive the wrong network"
        )

    balance = engine.balance()
    if request.amount > balance.spendable:
        raise SendRefused(
            f"the amount {request.amount} piconero is more than the spendable balance "
            f"{balance.spendable} piconero (total {balance.total}, "
            f"{balance.pending} still locked); nothing was built"
        )

    notes: list[str] = []
    if destination == own_address:
        notes.append("the destination is this wallet's own address: the money comes back, minus the fee")
    if request.amount == balance.spendable:
        notes.append("this spends the whole spendable balance, so the fee comes out of the change")

    return {
        "network": prof.label,
        "network_requires_opt_in": prof.requires_opt_in,
        "destination": destination,
        "destination_network": profile(destination_network).label,
        "own_address": own_address,
        "amount_piconero": request.amount,
        "spendable_piconero": balance.spendable,
        "total_piconero": balance.total,
        "notes": notes,
        "will_relay": request.relay,
    }


def is_txid(text: str) -> bool:
    """Whether a string looks like a Monero transaction id: 32 bytes, in hex."""

    return isinstance(text, str) and len(text) == 64 and all(
        character in "0123456789abcdef" for character in text.lower()
    )


def send(engine, request: SendRequest) -> SendResult:
    """Preflight, then one engine call that builds, signs and (unless withheld) relays."""

    preflight(engine, request)
    built = engine.transfer(
        request.destination.strip(),
        request.amount,
        priority=request.priority,
        do_not_relay=not request.relay,
    )
    if int(built.get("amount", 0)) != request.amount:
        raise SendRefused(
            f"the engine built {built.get('amount')} piconero, not the {request.amount} that was "
            "asked for; nothing is reported as sent"
        )
    txid = str(built.get("txid", ""))
    if not is_txid(txid):
        raise SendRefused(f"the engine returned {txid!r}, which is not a transaction id; nothing is reported as sent")
    return SendResult(
        destination=request.destination.strip(),
        amount=request.amount,
        fee=int(built.get("fee", 0)),
        network=request.network,
        txid=txid,
        relayed=bool(built.get("relayed", request.relay)),
        weight=int(built.get("weight", 0) or 0),
    )


def confirm(
    engine,
    txid: str,
    *,
    want: int = 1,
    timeout: float = 300.0,
    interval: float = 2.0,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> dict:
    """Wait until the wallet reports ``want`` confirmations for ``txid``.

    A freshly relayed transaction is unknown to the wallet until it refreshes,
    so an engine error early in the window is retried rather than fatal.
    """

    if want < 1:
        raise SendRefused("want at least one confirmation")
    deadline = clock() + timeout
    last = ""
    while True:
        try:
            engine.refresh()
            status = engine.transfer_status(txid)
        except XzprvError as exc:
            last = str(exc)
        else:
            if int(status.get("confirmations", 0)) >= want:
                return status
            last = f"{status.get('confirmations', 0)} confirmation(s)"
        if clock() >= deadline:
            raise SendTimeout(f"{txid} did not reach {want} confirmation(s) within {timeout:.0f}s ({last})")
        sleep(interval)
