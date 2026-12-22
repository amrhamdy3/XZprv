# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Which Monero network a wallet talks to, and what each one permits.

Stagenet is the default. Mainnet is not one flag away: it needs an explicit
opt-in, and the warning that goes with it is printed by the command that takes
it, so nobody reaches mainnet by copy-pasting a line they did not read.

The address check here is one character wide on purpose. It does not decode or
encode an address; it reads the base58 initial that a network's own addresses
start with, so a destination on another network is refused before the engine is
asked to build anything. The live stagenet run asserts the engine's own address
classifies as stagenet, which is what keeps this table honest.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .errors import XzprvError


class NetworkRefused(XzprvError):
    """A network was asked for without the opt-in that network requires."""


class Network(str, Enum):
    STAGENET = "stagenet"
    TESTNET = "testnet"
    MAINNET = "mainnet"


@dataclass(frozen=True)
class NetworkProfile:
    """One Monero network, and what a wallet on it may do."""

    network: Network
    flag: str
    label: str
    initials: tuple[str, ...]
    daemon_rpc_port: int
    wallet_rpc_port: int
    requires_opt_in: bool
    what_it_is: str
    where_funds_come_from: str


# A Monero address this build can be handed is one of two lengths: 95 base58
# characters for a standard address or a subaddress, and 106 for an integrated
# address, which is the same keys plus an 8-byte payment id. The initial
# character is the network's own configuration: 4 and 8 on mainnet (standard,
# then subaddress), 5 and 7 on stagenet, 9, A and B on testnet. An integrated
# address starts with the same initial as the standard address on its network.
ADDRESS_LENGTH = 95
ADDRESS_LENGTH_INTEGRATED = 106
ADDRESS_LENGTHS = (ADDRESS_LENGTH, ADDRESS_LENGTH_INTEGRATED)

PROFILES: dict[Network, NetworkProfile] = {
    Network.STAGENET: NetworkProfile(
        network=Network.STAGENET,
        flag="--stagenet",
        label="stagenet",
        initials=("5", "7"),
        daemon_rpc_port=38081,
        wallet_rpc_port=38083,
        requires_opt_in=False,
        what_it_is=(
            "the Monero project's public staging network: the same rules as mainnet, "
            "coins that are worth nothing"
        ),
        where_funds_come_from="a stagenet faucet, or a node you mine on yourself",
    ),
    Network.TESTNET: NetworkProfile(
        network=Network.TESTNET,
        flag="--testnet",
        label="testnet",
        initials=("9", "A", "B"),
        daemon_rpc_port=28081,
        wallet_rpc_port=28083,
        requires_opt_in=False,
        what_it_is="the Monero project's older public test network, kept for its own test cases",
        where_funds_come_from="a testnet faucet, or a node you mine on yourself",
    ),
    Network.MAINNET: NetworkProfile(
        network=Network.MAINNET,
        flag="",
        label="mainnet",
        initials=("4", "8"),
        daemon_rpc_port=18081,
        wallet_rpc_port=18083,
        requires_opt_in=True,
        what_it_is="the Monero network, where the coins are worth money",
        where_funds_come_from="money you already own",
    ),
}

DEFAULT_NETWORK = Network.STAGENET

# Printed by the command that takes the opt-in, before it does anything. Kept as
# lines so a caller can print them, and a test can hold the text to the four
# things it has to say.
MAINNET_WARNING: tuple[str, ...] = (
    "mainnet is real money.",
    "There is no undo: a transaction that has been broadcast cannot be recalled, and its fee is spent either way.",
    "A wrong address or a wrong amount sends real XMR to someone who will not give it back.",
    "This build's send path has been tested on stagenet only, and it is not audited.",
)


def profile(network: Network | str) -> NetworkProfile:
    """The profile for a network, by value or by name."""

    try:
        key = network if isinstance(network, Network) else Network(str(network).strip().lower())
    except ValueError as exc:
        raise NetworkRefused(f"unknown network {network!r}") from exc
    return PROFILES[key]


def require_allowed(network: Network | str, *, opt_in: bool = False) -> NetworkProfile:
    """The profile, if this build may use that network at all.

    Called before anything is started, opened or signed, so a refusal here costs
    no engine process and no RPC call.
    """

    prof = profile(network)
    if prof.requires_opt_in and not opt_in:
        raise NetworkRefused(
            f"{prof.label} needs an explicit opt-in: pass --accept-mainnet-risk after "
            f"reading the warning, or stay on {DEFAULT_NETWORK.value} (the default)"
        )
    return prof


def warning_lines(network: Network | str) -> tuple[str, ...]:
    """What the user has to be told before this network is used."""

    return MAINNET_WARNING if profile(network).requires_opt_in else ()


def classify_address(address: str) -> Network | None:
    """Which network an address belongs to, by its first character.

    Returns None when the string cannot be an address on any network this build
    knows. This is a guard, not a decoder: it never proves an address is valid,
    only that it is not obviously for somewhere else.
    """

    text = (address or "").strip()
    if len(text) not in ADDRESS_LENGTHS:
        return None
    initial = text[0]
    for prof in PROFILES.values():
        if initial in prof.initials:
            return prof.network
    return None


def describe_address_network(address: str) -> str:
    network = classify_address(address)
    if network is None:
        return f"{len((address or '').strip())}-character string, not an address on a network this build knows"
    kind = " address (integrated)" if len((address or "").strip()) == ADDRESS_LENGTH_INTEGRATED else " address"
    return f"{profile(network).label}{kind}"
