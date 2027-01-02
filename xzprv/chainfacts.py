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
* **An amount the chain does not show is not an amount the chain shows.** On a
  RingCT transaction every output carries an amount of zero and the real value
  lives in ``rct_signatures``, which only the wallet's own keys open. A coinbase
  output is the exception: its amount is in the clear at every fork. The adapter
  answers which of the two an output is, so a claim's ``amount_source`` is decided
  by the module that owns chain facts rather than by whoever wrote the caller.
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
    # monerod calls a regtest chain a fakechain: that is the string it reports for
    # --regtest, and the claim's vocabulary calls the same chain regtest. Without
    # this line a claim sealed on a regtest chain could never be checked against
    # the node that made it, which is how the live run found it.
    "fakechain": "regtest",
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
    return _exchange(f"http://{address}/json_rpc", body, timeout, address)


def _post_plain(address: str, method: str, params: Mapping[str, Any] | None, timeout: float) -> dict:
    """A daemon method served at its own path instead of under ``/json_rpc``.

    ``get_transactions`` is one: monerod answers it at ``/get_transactions`` with
    the parameters as the whole body, and posting a JSON-RPC envelope to that path
    gets an answer that carries no transactions at all.
    """

    body = json.dumps(dict(params or {})).encode("utf-8")
    return _exchange(f"http://{address}/{method}", body, timeout, address)


def _exchange(url: str, body: bytes, timeout: float, address: str) -> dict:
    """POST one body, and turn every transport failure into a refusal."""

    request = urllib.request.Request(
        url,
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
        self._transactions: dict[str, Mapping[str, Any]] = {}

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

    def transaction_json(self, txid: str) -> Mapping[str, Any]:
        """One transaction's body, decoded by the node.

        This is the third question the claim asks of a chain, and the only one
        about a transaction rather than a block: an output's amount is either in
        the clear in ``vout`` or it is not, and which one it is decides whether a
        claim may call an amount a chain fact.

        Cached per txid. A transaction's bytes are fixed once it is in a block, so
        the only thing a second read could return is the same answer.
        """

        txid = str(txid)
        cached = self._transactions.get(txid)
        if cached is not None:
            return cached
        payload = _post_plain(
            self.address,
            "get_transactions",
            {"txs_hashes": [txid], "decode_as_json": True, "split_transactions": False},
            self.timeout,
        )
        error = payload.get("error")
        if error:
            code = error.get("code") if isinstance(error, dict) else None
            message = error.get("message") if isinstance(error, dict) else str(error)
            raise ChainUnavailable(
                f"the node at {self.address} refused get_transactions: {code} {message}"
            )
        txs = payload.get("txs")
        if not isinstance(txs, list):
            raise ChainUnavailable(
                f"the node at {self.address} answered get_transactions without a list of transactions"
            )
        if not txs:
            # An empty list is the node saying it does not have this transaction.
            # That is not an output with no amount: it is nothing to read.
            raise ChainUnavailable(
                f"the node at {self.address} does not have transaction {txid}, so it shows "
                "nothing about that transaction's outputs"
            )
        entry = txs[0]
        if not isinstance(entry, Mapping):
            raise ChainUnavailable(
                f"the node at {self.address} answered transaction {txid} as a "
                f"{type(entry).__name__}, not an object"
            )
        raw = entry.get("as_json")
        if not isinstance(raw, str):
            raise ChainUnavailable(
                f"the node at {self.address} answered transaction {txid} without its json body"
            )
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ChainUnavailable(
                f"the node at {self.address} answered transaction {txid} with a body that is not "
                f"JSON: {exc}"
            ) from exc
        if not isinstance(parsed, dict):
            raise ChainUnavailable(
                f"the node at {self.address} answered transaction {txid} with a "
                f"{type(parsed).__name__}, not an object"
            )
        self._transactions[txid] = parsed
        return parsed

    def output_amount_visible(self, txid: str, index: int) -> bool:
        """Whether the chain itself shows the amount of this output.

        On a chain before RingCT an output carries its amount in the clear, and a
        coinbase output carries it in the clear at every fork, because a miner has
        to be able to add up what it was paid. A RingCT output carries zero there
        and its real amount in ``rct_signatures``, encrypted to the wallet's own
        keys: the chain shows that the output exists and who can open it, not what
        it holds.

        False therefore means "the chain does not show this amount", which is the
        conservative answer and the one a claim records as ``wallet-decryption``.
        It never means "this output is worth nothing".
        """

        index = int(index)
        if index < 0:
            raise ChainUnavailable(f"an output index cannot be negative, and {index} is")
        body = self.transaction_json(txid)
        vout = body.get("vout")
        if not isinstance(vout, list):
            raise ChainUnavailable(
                f"the node at {self.address} answered transaction {txid} without a vout array"
            )
        if index >= len(vout):
            raise ChainUnavailable(
                f"transaction {txid} has {len(vout)} output(s), and the receipt names output "
                f"{index}: the chain cannot show an amount for an output that is not there"
            )
        entry = vout[index]
        if not isinstance(entry, Mapping):
            raise ChainUnavailable(
                f"the node at {self.address} answered output {index} of transaction {txid} as a "
                f"{type(entry).__name__}, not an object"
            )
        amount = entry.get("amount")
        return isinstance(amount, int) and not isinstance(amount, bool) and amount > 0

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
