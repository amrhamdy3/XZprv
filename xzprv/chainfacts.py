# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The chain a restore check is checked against, asked of a node.

``xzprv.restorecheck`` needs two facts from a chain and nothing else: the hash of
the block at a height, and the transactions that block carries. This module gets
them from a ``monerod`` over its JSON-RPC interface, and is the live half of the
restore claim: with it the twelve checks run against a node instead of against a
written-down record.

Not to be confused with ``ChainFacts`` in ``xzprv/live/xmr_testnet.py``, which is
the arithmetic of a chain this build mined (coinbase amounts, unlock heights).
This module is a client; that one is a ledger read off a throwaway node.

Four rules, each of them a refusal rather than a guess:

* **Loopback by default.** A node somebody else runs can answer anything, and the
  whole point of the check is that the answer does not come from the wallet. A
  remote node is opt-in, named as such by the caller.
* **The node's own network is the network.** ``get_info`` reports ``nettype``, and
  that string is what the checks compare a claim against. A node that reports a
  network this build does not know is refused with the value it gave.
* **A block's transactions include its coinbase.** monerod answers the ordinary
  transactions in ``tx_hashes`` and the coinbase in ``miner_tx_hash``, so the two
  are put back together here; a mined receipt is a coinbase output, and a block
  reported without it would make every one of them look unanchored.
* **A block that is not there is not an empty block.** ``block_hash`` returns
  ``None`` for the one answer that means the height is past the tip, and raises
  ``ChainUnavailable`` for every other error, so "the node could not answer" can
  never read as "there is no such block".
* **Nothing is cached across a question it could have changed the answer to.**
  A hash and a transaction list for a height are stable once a block is buried, so
  they are cached. Absence is not cached, and neither is ``get_info``: a height
  past the tip becomes a block as the chain grows, and the tip moves.

No wallet, no key and no secret is involved: this asks a node about blocks.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from xzprv.errors import XzprvError
from xzprv.restorecheck import ChainUnavailable
from xzprv.walletd import is_loopback_daemon

# What a node's ``nettype`` may say, and what this build calls that network. The
# claim's vocabulary is the one on the right; anything else is refused rather
# than mapped to the nearest thing.
NETWORK_BY_NETTYPE = {
    "mainnet": "mainnet",
    "testnet": "testnet",
    "stagenet": "stagenet",
    "regtest": "regtest",
}

# The one error a block lookup may return without being a refusal: the height is
# past the tip, so there is no block there. monerod answers -2 for it.
HEIGHT_PAST_THE_TIP = -2


class NodeRefused(XzprvError):
    """The node was asked something this build will not ask it."""


@dataclass(frozen=True)
class NodeInfo:
    """What a node says about itself, read once per question that needs it."""

    address: str
    nettype: str
    network: str
    height: int
    version: str
    synchronized: bool

    @property
    def tip_height(self) -> int:
        """``get_info`` reports a block count, so the top height is one less."""

        return self.height - 1

    def as_dict(self) -> dict:
        return {
            "address": self.address,
            "nettype": self.nettype,
            "network": self.network,
            "height": self.height,
            "tip_height": self.tip_height,
            "version": self.version,
            "synchronized": self.synchronized,
        }


def _post(address: str, method: str, params: Mapping[str, Any] | None, timeout: float) -> dict:
    """One JSON-RPC call, with the transport failures turned into refusals."""

    body = json.dumps({"jsonrpc": "2.0", "id": "0", "method": method, "params": dict(params or {})}).encode(
        "utf-8"
    )
    request = urllib.request.Request(
        f"http://{address}/json_rpc",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        # A JSON-RPC error comes back as a 200 with an error object, so an HTTP
        # error status is the transport, not the chain. Read it anyway: some
        # proxies put the node's own message in the body.
        try:
            raw = exc.read()
        except Exception:  # pragma: no cover - the body is already gone
            raise ChainUnavailable(f"the node at {address} answered HTTP {exc.code}") from exc
        if not raw:
            raise ChainUnavailable(f"the node at {address} answered HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ChainUnavailable(f"no node answered at {address}: {exc}") from exc
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ChainUnavailable(f"the node at {address} answered something that is not JSON: {exc}") from exc
    if not isinstance(payload, dict):
        raise ChainUnavailable(f"the node at {address} answered a {type(payload).__name__}, not an object")
    return payload


class DaemonChain:
    """A chain read from a ``monerod``, for ``xzprv.restorecheck``.

    The object is the ``ChainFacts`` the checks take: ``network``, ``block_hash``
    and ``block_txids``. Everything it cannot answer is ``ChainUnavailable``.
    """

    def __init__(
        self,
        address: str,
        *,
        timeout: float = 10.0,
        allow_remote: bool = False,
    ) -> None:
        text = (address or "").strip()
        if not text:
            raise NodeRefused(
                "no node address was given, so there is no chain to check against. "
                "Start monerod and pass its loopback address, such as 127.0.0.1:38081."
            )
        if not allow_remote and not is_loopback_daemon(text):
            raise NodeRefused(
                f"{text} is not a loopback address. A restore check compares a wallet against "
                "a node, and a node another machine runs can answer anything; pass "
                "--allow-remote-daemon only when you mean to trust that machine."
            )
        self.address = text
        self.timeout = timeout
        self._hashes: dict[int, str | None] = {}
        self._txids: dict[int, tuple[str, ...]] = {}

    # -- what the checks use ------------------------------------------------
    @property
    def network(self) -> str:
        return self.info().network

    def block_hash(self, height: int) -> str | None:
        height = int(height)
        if height < 0:
            raise ChainUnavailable(f"a block height cannot be negative, and {height} is")
        if height in self._hashes:
            return self._hashes[height]
        payload = self._call(
            "get_block_header_by_height", {"height": height}, absent_is_none=True
        )
        if payload is None:
            # Not cached on purpose: a height past the tip becomes a block as the
            # chain grows, and a cached None would keep answering "no such block"
            # for the rest of this object's life.
            return None
        header = payload.get("block_header")
        if not isinstance(header, dict):
            raise ChainUnavailable(
                f"the node at {self.address} answered a block header that is not an object"
            )
        value = header.get("hash")
        if not isinstance(value, str) or not value:
            raise ChainUnavailable(f"the node at {self.address} answered a block header with no hash")
        # A header for another height is the node answering a question that was not
        # asked; trusting it would anchor a claim to a block it does not name.
        reported = header.get("height")
        if isinstance(reported, int) and reported != height:
            raise ChainUnavailable(
                f"the node at {self.address} answered height {reported} when asked for {height}"
            )
        self._hashes[height] = value
        return value

    def block_txids(self, height: int) -> Sequence[str]:
        height = int(height)
        if height < 0:
            raise ChainUnavailable(f"a block height cannot be negative, and {height} is")
        if height in self._txids:
            return self._txids[height]
        payload = self._call("get_block", {"height": height}, absent_is_none=True)
        if payload is None:
            # Not cached, for the same reason as a missing header: absence here is
            # a fact about the tip, and the tip moves.
            return ()
        raw = payload.get("json")
        if not isinstance(raw, str):
            raise ChainUnavailable(
                f"the node at {self.address} answered block {height} without its json body"
            )
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ChainUnavailable(
                f"the node at {self.address} answered block {height} with a body that is not JSON: {exc}"
            ) from exc
        # JSON that parses but is not an object - null, a list, a number - has no
        # tx_hashes to read, and .get on it would raise AttributeError out of a
        # refusal path that promises ChainUnavailable.
        if not isinstance(parsed, dict):
            raise ChainUnavailable(
                f"the node at {self.address} answered block {height} with a "
                f"{type(parsed).__name__}, not an object"
            )
        hashes = parsed.get("tx_hashes")
        if not isinstance(hashes, list):
            raise ChainUnavailable(
                f"the node at {self.address} answered block {height} without a list of transactions"
            )
        # monerod lists the block's ordinary transactions in tx_hashes and its
        # coinbase apart, in miner_tx_hash. A block's transactions include its
        # coinbase - that is where a mined receipt lives - so leaving it out here
        # would report every coinbase receipt as unanchored.
        txids = tuple(str(item) for item in hashes)
        coinbase = payload.get("miner_tx_hash")
        if isinstance(coinbase, str) and coinbase and coinbase not in txids:
            txids = (coinbase,) + txids
        self._txids[height] = txids
        return txids

    def info(self) -> NodeInfo:
        payload = self._call("get_info", {})
        nettype = payload.get("nettype")
        if not isinstance(nettype, str) or not nettype:
            raise ChainUnavailable(f"the node at {self.address} answered no nettype")
        network = NETWORK_BY_NETTYPE.get(nettype)
        if network is None:
            raise ChainUnavailable(
                f"the node at {self.address} reports nettype {nettype!r}, which this build does not "
                f"know; it knows {', '.join(sorted(NETWORK_BY_NETTYPE))}"
            )
        height = payload.get("height")
        if not isinstance(height, int) or isinstance(height, bool) or height < 0:
            raise ChainUnavailable(f"the node at {self.address} answered no usable height")
        return NodeInfo(
            address=self.address,
            nettype=nettype,
            network=network,
            height=height,
            version=str(payload.get("version", "")),
            synchronized=bool(payload.get("synchronized", False)),
        )

    # -- plumbing -----------------------------------------------------------
    def _call(self, method: str, params: Mapping[str, Any], *, absent_is_none: bool = False) -> dict | None:
        payload = _post(self.address, method, params, self.timeout)
        error = payload.get("error")
        if error:
            code = error.get("code") if isinstance(error, dict) else None
            message = error.get("message") if isinstance(error, dict) else str(error)
            if absent_is_none and code == HEIGHT_PAST_THE_TIP:
                return None
            raise ChainUnavailable(
                f"the node at {self.address} refused {method}: {code} {message}"
            )
        result = payload.get("result")
        if not isinstance(result, dict):
            raise ChainUnavailable(
                f"the node at {self.address} answered {method} without a result object"
            )
        return result


__all__ = [
    "DaemonChain",
    "HEIGHT_PAST_THE_TIP",
    "NETWORK_BY_NETTYPE",
    "NodeInfo",
    "NodeRefused",
]
