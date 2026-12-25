# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""A birth height is only a chain fact if a node said so.

A new wallet records the height it was made at, and that number is what a
restore scans from later. The wallet RPC will happily answer a height question
when there is no node behind it: it falls back to a height from its hard-fork
table, which looks like a block height and is not one. On mainnet that number is
close enough to the tip to look plausible, which is the worst kind of wrong.

So this module asks the node itself, before anything is created, and reports
what it found and where it came from. No node, no chain fact.
"""

from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass

from xzprv.errors import XzprvError
from xzprv.networks import Network, profile


class NoReachableNode(XzprvError):
    """No node answered, so no height can be called a chain fact."""


@dataclass(frozen=True)
class ChainHeight:
    """A height a node reported, with the network it reported it for."""

    height: int
    nettype: str
    synchronized: bool
    address: str

    @property
    def source(self) -> str:
        """One sentence a person can read, saying where the number came from."""

        state = "synchronised" if self.synchronized else "still syncing"
        return f"read from the node at {self.address}, height {self.height}, {state}"


def daemon_port(address: str) -> int:
    text = (address or "").strip()
    if ":" not in text:
        return 0
    try:
        return int(text.rsplit(":", 1)[1])
    except ValueError:
        return 0


def probe_chain(address: str, network: Network, *, timeout: float = 5.0) -> ChainHeight:
    """Ask the node at this address for its height, or raise :class:`NoReachableNode`.

    Only a node that answers, for the network we expect, with a non-negative
    height, produces a :class:`ChainHeight`. Everything else is a refusal that
    says what was missing.
    """

    wanted = profile(network)
    if not address:
        raise NoReachableNode(
            f"no node address was given for {wanted.label}, so there is no height to read. "
            f"Start monerod and pass --daemon-address HOST:PORT, or use the default "
            f"127.0.0.1:{wanted.daemon_rpc_port}."
        )
    body = json.dumps({"jsonrpc": "2.0", "id": "0", "method": "get_info"}).encode("utf-8")
    request = urllib.request.Request(
        f"http://{address}/json_rpc",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, socket.timeout, OSError, ValueError) as exc:
        raise NoReachableNode(
            f"no node answered at {address} for {wanted.label} ({exc.__class__.__name__}), so there "
            f"is no height to record. Start monerod on that address, or pass --daemon-address "
            f"HOST:PORT; without one, a wallet's birth height would come from the engine's own "
            f"hard-fork table and would not be a chain fact."
        ) from exc
    if not isinstance(payload, dict):
        raise NoReachableNode(
            f"the node at {address} answered with a JSON {type(payload).__name__}, not a JSON-RPC "
            "object, so there is no height to record. Point --daemon-address at a monerod."
        )
    result = payload.get("result")
    if not isinstance(result, dict):
        raise NoReachableNode(
            f"the node at {address} answered without a JSON-RPC result object, so there is no "
            "height to record. Check that it is a monerod and that it has finished starting."
        )
    nettype = str(result.get("nettype", "") or "")
    height = result.get("height")
    if not isinstance(height, int) or height < 0:
        raise NoReachableNode(
            f"the node at {address} answered without a usable height, so there is nothing to record. "
            f"Check that it is a monerod and that it has finished starting."
        )
    if not nettype:
        # A node that does not say which network it is on cannot have its height
        # recorded as a fact about this one: an impostor that answered without a
        # nettype used to be trusted, which is the confusion this module exists
        # to prevent.
        raise NoReachableNode(
            f"the node at {address} did not say which network it is on, so its height cannot be "
            f"called a fact about {wanted.label}. Point --daemon-address at a {wanted.label} node."
        )
    if nettype != wanted.network.value:
        raise NoReachableNode(
            f"the node at {address} is on {nettype}, not {wanted.network.value}: its height would be "
            f"a fact about another chain. Point --daemon-address at a {wanted.label} node."
        )
    return ChainHeight(
        height=height,
        nettype=nettype,
        synchronized=bool(result.get("synchronized", False)),
        address=address,
    )
