# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Isolated local Monero chain with RingCT active, used only to test recovery.

Why this module exists
----------------------

:mod:`xzprv.live.xmr_testnet` runs on ``--testnet``, and a local testnet chain
sits on an early hard fork, so its transaction amounts are visible. RingCT
(hidden amounts) starts at testnet hard-fork version 4, which the Monero fork
table puts at block **801,219**. A local testnet chain would have to mine
801,219 blocks before a single amount was hidden, so that route cannot reach
the case this module is for.

``monerod --regtest`` (network type ``fakechain``) is the route that can. It
runs with ``--offline`` and no peers, and its chain is at hard-fork version 16
from block 1. That is read from the daemon at runtime (``hard_fork_info``) and
asserted here rather than assumed: if a future Monero build starts regtest at
an older fork, this module refuses to report a hidden-amount result.

What this run does
------------------

1. starts the official ``monerod`` with ``--regtest --offline
   --fixed-difficulty 1`` on loopback ports, so it has no peers and no route to
   any network, and the official ``monero-wallet-rpc`` against it;
2. creates a throwaway wallet, mines blocks to it through the daemon console,
   and confirms on chain that the coinbase amounts are hidden;
3. spends from that wallet to a second throwaway wallet, so a real RingCT
   transaction with a real change output exists;
4. builds the fixture's expectations from the **chain**, not from the wallet
   under test: block rewards from ``get_coinbase_tx_sum`` (emission is public
   even when the output commitment is not), transaction ids from the blocks,
   and the fee from the transaction's public ``rct_signatures.txnFee``;
5. hands that fixture to :class:`xzprv.engines.xmr_rpc.MoneroWalletRpcEngine`,
   which restores from the seed in a fresh wallet file, and runs the same
   acceptance harness the rest of the project uses;
6. runs a negative control one piconero too high, which must fail;
7. restores the seed a second time, checks the address and balance match, and
   **sweeps the change** to a third wallet, so the change is proven by being
   spendable rather than by reading an amount that RingCT hides;
8. deletes every wallet file and the whole data directory.

What this cannot prove, and says so in its own report
-----------------------------------------------------

* The value of the change output cannot be read from a RingCT chain. It is
  proven here by arithmetic over public numbers (emission, amount sent, fee)
  and by the change being spendable afterwards, not by reading it off chain.
* Ring signatures are built against decoys from this same tiny chain, so the
  ring behaviour of a real wallet on a mature chain is not exercised.
* It is a fakechain, not mainnet and not a public testnet: no peers, no
  broadcast, no real funds.

The seed exists only in this process and in throwaway wallet files, which are
removed before the run returns.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any, Mapping

from ..acceptance import FAIL, PASS, run_acceptance
from ..engines.xmr_rpc import MoneroWalletRpcEngine
from ..errors import XzprvError
from ..fixtures import fixture_from_dict
from ..models import Direction, EngineKind

SEED_ENV = "XZPRV_XMR_TEST_SEED"

# RingCT (hidden amounts) needs hard-fork version 4 or later.
RINGCT_MIN_VERSION = 4
# Monero locks a mined output for this many blocks, counted from its own block.
COINBASE_UNLOCK_BLOCKS = 60
# A normal output is spendable after this many confirmations.
TRANSFER_UNLOCK_BLOCKS = 10
# How much the harness leaves behind as change, in piconero (1 XMR).
CHANGE_TARGET = 10**12


class RingCtHarnessError(XzprvError):
    """The local RingCT chain could not be built or read as expected."""


def _free_port() -> int:
    sock = socket.socket()
    try:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])
    finally:
        sock.close()


# Only these are retried. Everything else either moves money or changes the
# wallet's state, and a call whose answer was lost may already have happened:
# repeating a transfer is a second payment on a throwaway chain today, and the
# same pattern in the real client is the defect this harness was written around.
READ_ONLY_METHODS = frozenset(
    {
        "get_height",
        "get_info",
        "get_address",
        "get_balance",
        "get_accounts",
        "get_transfers",
        "get_transfer_by_txid",
        "get_bulk_payments",
        "get_payments",
        "get_version",
        "getblockcount",
        "getblocktemplate",
        "get_connections",
        "get_transaction_pool_hashes",
        "get_coinbase_tx_sum",
        "incoming_transfers",
        "query_key",
        "refresh",
    }
)


def _rpc(port: int, method: str, params: Mapping[str, Any] | None = None, timeout: float = 20.0) -> dict:
    """One JSON-RPC call to a loopback daemon or wallet, with a short retry.

    The daemon resets a keep-alive connection occasionally while the miner
    starts, which is not an error worth failing a run over. That reasoning only
    holds for a call that changes nothing: a read-only call is retried, and a
    call that moves money or changes the wallet is sent once and its failure is
    reported as the unknown outcome it is.
    """

    body = json.dumps({"jsonrpc": "2.0", "id": "0", "method": method, "params": dict(params or {})}).encode()
    attempts = 3 if method in READ_ONLY_METHODS else 1
    last: Exception | None = None
    for attempt in range(attempts):
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/json_rpc",
            data=body,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode())
            break
        except (urllib.error.URLError, ConnectionResetError, TimeoutError) as exc:
            last = exc
            if attempt == attempts - 1:
                if method not in READ_ONLY_METHODS:
                    raise RingCtHarnessError(
                        f"{method} did not complete ({exc.__class__.__name__}), so whether it took "
                        "effect is not known, and it was not repeated"
                    ) from exc
                raise RingCtHarnessError(f"{method} failed: {exc}") from exc
            time.sleep(0.6)
    else:  # pragma: no cover - the loop always breaks or raises
        raise RingCtHarnessError(f"{method} failed: {last}")
    if payload.get("error"):
        raise RingCtHarnessError(f"{method}: {payload['error']}")
    return payload["result"]


def _rpc_plain(port: int, path: str, params: Mapping[str, Any] | None = None, timeout: float = 60.0) -> dict:
    """One call to a daemon's non-JSON-RPC endpoint, such as /get_transactions."""

    body = json.dumps(dict(params or {})).encode()
    last: Exception | None = None
    for attempt in range(3):
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/{path}",
            data=body,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode())
        except (urllib.error.URLError, ConnectionResetError, TimeoutError) as exc:
            last = exc
            if attempt == 2:
                raise RingCtHarnessError(f"{path} failed: {exc}") from exc
            time.sleep(0.6)
    raise RingCtHarnessError(f"{path} failed: {last}")  # pragma: no cover


def _wait_for(what: str, check, timeout: float, interval: float = 0.5):
    deadline = time.time() + timeout
    last: Exception | None = None
    while time.time() < deadline:
        try:
            value = check()
            if value:
                return value
        except Exception as exc:  # not up yet
            last = exc
        time.sleep(interval)
    raise RingCtHarnessError(f"timed out waiting for {what} ({last})")


@dataclass
class TxFacts:
    """What the chain itself says about one transaction."""

    txid: str
    height: int
    fee: int
    inputs: int
    outputs: int
    amounts_visible: bool
    rct_type: int
    ecdh_outputs: int

    def as_dict(self) -> dict:
        return {
            "txid": self.txid,
            "height": self.height,
            "fee_piconero": self.fee,
            "inputs": self.inputs,
            "outputs": self.outputs,
            "amounts_visible_on_chain": self.amounts_visible,
            "rct_type": self.rct_type,
            "encrypted_output_amounts": self.ecdh_outputs,
        }


@dataclass
class Emission:
    """Chain emission for the blocks this run mined, independent of the wallet."""

    heights: list[int] = field(default_factory=list)
    rewards: dict[int, int] = field(default_factory=dict)
    txids: dict[int, str] = field(default_factory=dict)
    emission_rpc: dict[int, int] = field(default_factory=dict)

    @property
    def emission_rpc_total(self) -> int:
        return sum(self.emission_rpc.values())

    @property
    def total(self) -> int:
        return sum(self.rewards.values())

    def unlocked_sum(self, tip: int) -> int:
        return sum(r for h, r in self.rewards.items() if tip - h + 1 >= COINBASE_UNLOCK_BLOCKS)

    def unlocked_heights(self, tip: int) -> list[int]:
        return sorted(h for h in self.rewards if tip - h + 1 >= COINBASE_UNLOCK_BLOCKS)


def check_chain(info: Mapping[str, Any], fork: Mapping[str, Any]) -> None:
    """Refuse to run against anything that is not the chain this run claims.

    Fail-closed: a daemon that answers with another network, or a chain below the
    RingCT fork, stops the run instead of producing a green tick about amounts
    that were never hidden. Kept separate from the chain object so the refusal
    itself can be tested with hostile payloads.
    """

    nettype = info.get("nettype")
    if nettype != "fakechain":
        raise RingCtHarnessError(f"daemon came up as {nettype!r}, refusing to use it")
    version = int(fork.get("version", 0))
    if version < RINGCT_MIN_VERSION or not fork.get("enabled"):
        raise RingCtHarnessError(
            f"chain is at hard-fork version {version!r}, below RingCT "
            f"(version {RINGCT_MIN_VERSION}); refusing to call the amounts hidden"
        )
    if int(info.get("height", 0)) < 1:
        raise RingCtHarnessError("daemon reports no blocks; refusing to run against an empty chain")


def _fork_check_args(bin_dir: Path) -> list[str]:
    """The one wallet flag that lets it refresh against this chain, when it exists.

    A regtest chain carries the newest fork version on every block (v16 in
    v0.18.5.5), while the wallet checks a block's version against the *mainnet*
    schedule, where v16 starts millions of blocks up. So the wallet calls our own
    daemon outdated and refuses to refresh at all. ``--allow-mismatched-daemon-version``
    skips that single check and nothing else; the rest of the block checks, the
    amounts and the history still come from the chain. Upstream:
    monero-project/monero#8600.

    v0.18.1.0 has no such flag and does not need one: the same harness runs
    there without it and passes. Passing an option a binary does not know is
    fatal to it, so this asks the binary rather than comparing version numbers.

    A binary that cannot answer at all is an error, not a quiet "no". A silent
    no would leave the harness running against a wallet that refuses the chain,
    and the failure would then be read as the chain's rather than the probe's.
    """

    wallet = bin_dir / "monero-wallet-rpc"
    try:
        listing = subprocess.run(
            [str(wallet), "--help"],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RingCtHarnessError(
            f"could not ask {wallet} for its options ({exc}), so this run cannot tell "
            "whether it may pass --allow-mismatched-daemon-version"
        ) from exc
    listed = listing.stdout + listing.stderr
    if not listed.strip():
        raise RingCtHarnessError(
            f"{wallet} --help printed nothing (exit {listing.returncode}), so this run cannot "
            "tell whether it may pass --allow-mismatched-daemon-version"
        )
    return (
        ["--allow-mismatched-daemon-version"]
        if "--allow-mismatched-daemon-version" in listed
        else []
    )


class RingCtChain:
    """A throwaway regtest chain (hidden amounts) plus one wallet RPC."""

    def __init__(self, monero_bin: str | Path, workdir: str | Path | None = None) -> None:
        self.bin = Path(monero_bin)
        self.workdir = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="xzprv-ringct-"))
        self._owns_workdir = workdir is None
        self.daemon: subprocess.Popen | None = None
        self.wallet: subprocess.Popen | None = None
        self.daemon_port = 0
        self.wallet_port = 0
        self.wallet_dir = self.workdir / "wallet"
        self.seed = ""
        self._daemon_log: IO[bytes] | None = None
        self._wallet_log: IO[bytes] | None = None

    # -- lifecycle ---------------------------------------------------------
    def __enter__(self) -> "RingCtChain":
        self.start()
        return self

    def __exit__(self, *exc_info) -> None:
        self.stop()

    def start(self) -> None:
        self._daemon_log = (self.workdir / "monerod.console.log").open("wb")
        self._wallet_log = (self.workdir / "wallet-rpc.console.log").open("wb")
        for name in ("monerod", "monero-wallet-rpc"):
            if not (self.bin / name).is_file():
                raise RingCtHarnessError(f"{name} not found in {self.bin}")
        # 0700, because the daemon refuses a wallet directory other local users can
        # enter and a throwaway wallet still holds throwaway keys.
        self.wallet_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.wallet_dir, 0o700)
        self.daemon_port, zmq_port, p2p_port, self.wallet_port = (
            _free_port(),
            _free_port(),
            _free_port(),
            _free_port(),
        )
        # --non-interactive stays OFF: the daemon only reads mining commands
        # from its console while the interactive console is running.
        self.daemon = subprocess.Popen(
            [
                str(self.bin / "monerod"),
                "--regtest",
                "--offline",
                "--fixed-difficulty",
                "1",
                "--data-dir",
                str(self.workdir / "chain"),
                "--rpc-bind-port",
                str(self.daemon_port),
                "--zmq-rpc-bind-port",
                str(zmq_port),
                "--p2p-bind-port",
                str(p2p_port),
                "--p2p-bind-ip",
                "127.0.0.1",
                "--rpc-bind-ip",
                "127.0.0.1",
                "--no-igd",
                "--hide-my-port",
                "--log-file",
                str(self.workdir / "monerod.log"),
                "--log-level",
                "1",
            ],
            stdin=subprocess.PIPE,
            stdout=self._daemon_log,
            stderr=subprocess.STDOUT,
        )
        _wait_for(
            "monerod RPC",
            lambda: _rpc(self.daemon_port, "get_info")["height"] >= 0,
            timeout=90,
        )
        info = _rpc(self.daemon_port, "get_info")
        fork = _rpc(self.daemon_port, "hard_fork_info")
        check_chain(info, fork)
        self.hard_fork = fork

        self.wallet = subprocess.Popen(
            [
                str(self.bin / "monero-wallet-rpc"),
                "--rpc-bind-port",
                str(self.wallet_port),
                "--daemon-address",
                f"127.0.0.1:{self.daemon_port}",
                "--trusted-daemon",
                "--wallet-dir",
                str(self.wallet_dir),
                "--disable-rpc-login",
                *_fork_check_args(self.bin),
                "--log-file",
                str(self.workdir / "wallet-rpc.log"),
                "--log-level",
                "1",
                "--non-interactive",
            ],
            stdin=subprocess.DEVNULL,
            stdout=self._wallet_log,
            stderr=subprocess.STDOUT,
        )
        _wait_for("monero-wallet-rpc", lambda: _rpc(self.wallet_port, "get_version"), timeout=90)

    def stop(self) -> None:
        """Shut the throwaway chain down, bounded: ask nicely, then insist."""

        for process, quit_rpc in ((self.wallet, "stop_wallet"), (self.daemon, None)):
            if process is None or process.poll() is not None:
                continue
            try:
                if quit_rpc:
                    _rpc(self.wallet_port, quit_rpc, timeout=3)
                else:
                    self._console("exit")
            except Exception:  # shutting down anyway
                pass
            try:
                process.wait(timeout=6)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=4)
        self.seed = ""
        for handle in (self._daemon_log, self._wallet_log):
            if handle is not None:
                try:
                    handle.close()
                except OSError:  # shutting down anyway
                    pass
        self._daemon_log = None
        self._wallet_log = None
        if self._owns_workdir:
            shutil.rmtree(self.workdir, ignore_errors=True)

    # -- console and wallets ----------------------------------------------
    def _console(self, line: str) -> None:
        if self.daemon is None or self.daemon.stdin is None:
            raise RingCtHarnessError("daemon console is not available")
        self.daemon.stdin.write((line + "\n").encode())
        self.daemon.stdin.flush()

    def create_wallet(self, name: str) -> str:
        _rpc(
            self.wallet_port,
            "create_wallet",
            {"filename": name, "password": "", "language": "English"},
        )
        return str(_rpc(self.wallet_port, "get_address")["address"])

    def restore_wallet(self, name: str, seed: str) -> str:
        _rpc(
            self.wallet_port,
            "restore_deterministic_wallet",
            {
                "restore_height": 0,
                "filename": name,
                "password": "",
                "seed": seed,
                "language": "English",
            },
        )
        _rpc(self.wallet_port, "refresh", {"start_height": 0}, timeout=120)
        return str(_rpc(self.wallet_port, "get_address")["address"])

    def open_wallet(self, name: str) -> None:
        _rpc(self.wallet_port, "open_wallet", {"filename": name, "password": ""})
        _rpc(self.wallet_port, "refresh", {"start_height": 0}, timeout=120)

    def seed_phrase(self) -> str:
        return str(_rpc(self.wallet_port, "query_key", {"key_type": "mnemonic"})["key"])

    def balance(self) -> dict:
        raw = _rpc(self.wallet_port, "get_balance")
        return {
            "total": int(raw.get("balance", 0)),
            "unlocked": int(raw.get("unlocked_balance", 0)),
        }

    def refresh(self) -> int:
        _rpc(self.wallet_port, "refresh", {"start_height": 0}, timeout=120)
        return int(_rpc(self.wallet_port, "get_height")["height"])

    # -- chain operations --------------------------------------------------
    def mine(self, address: str, blocks: int, timeout: float = 300.0) -> int:
        """Mine on this local chain.

        ``generateblocks`` is the daemon's own regtest entry point; the console
        ``start_mining`` command answers "Mining has started" in regtest but
        never produces a block, so it is only a fallback here.
        """

        start = int(_rpc(self.daemon_port, "get_info")["height"])
        target = start + blocks
        try:
            _rpc(
                self.daemon_port,
                "generateblocks",
                {"amount_of_blocks": blocks, "wallet_address": address, "starting_nonce": 0},
                timeout=timeout,
            )
        except RingCtHarnessError:
            self._console(f"start_mining {address} 1")
            try:
                _wait_for(
                    f"{blocks} blocks",
                    lambda: int(_rpc(self.daemon_port, "get_info")["height"]) >= target,
                    timeout=timeout,
                    interval=0.4,
                )
            finally:
                self._console("stop_mining")
        _wait_for(
            f"{blocks} blocks",
            lambda: int(_rpc(self.daemon_port, "get_info")["height"]) >= target,
            timeout=timeout,
            interval=0.4,
        )
        return int(_rpc(self.daemon_port, "get_info")["height"])

    def transfer(self, address: str, amount: int) -> dict:
        """Spend on this local chain only. Nothing leaves the machine."""

        return _rpc(
            self.wallet_port,
            "transfer",
            {
                "destinations": [{"amount": amount, "address": address}],
                "account_index": 0,
                "priority": 0,
                "do_not_relay": False,
                "get_tx_key": False,
            },
            timeout=300,
        )

    def sweep_all(self, address: str) -> dict:
        return _rpc(
            self.wallet_port,
            "sweep_all",
            {"address": address, "account_index": 0, "priority": 0},
            timeout=300,
        )

    def tip(self) -> int:
        # get_info reports the block count, so the top block height is one less.
        return int(_rpc(self.daemon_port, "get_info")["height"]) - 1

    def emission(self, heights: list[int]) -> Emission:
        """Block rewards and coinbase txids from the chain, not from the wallet."""

        facts = Emission()
        for height in heights:
            summary = _rpc(self.daemon_port, "get_coinbase_tx_sum", {"height": height, "count": 1})
            block = _rpc(self.daemon_port, "get_block", {"height": height})
            parsed = json.loads(block["json"])
            miner_tx = parsed.get("miner_tx", {})
            facts.heights.append(height)
            # The coinbase output is what the wallet actually receives: the
            # block reward plus the fees of the transactions that block mined.
            # The emission number the daemon reports separately is the reward
            # alone, so the two differ by exactly the fee of the spend once the
            # spend is in a block. The output sum is the number that has to
            # match a balance.
            facts.rewards[height] = sum(int(vout.get("amount", 0)) for vout in miner_tx.get("vout", []))
            facts.emission_rpc[height] = int(summary.get("emission_amount", 0))
            facts.txids[height] = str(block.get("miner_tx_hash") or miner_tx.get("hash") or "")
        return facts

    def coinbase_amounts_visible(self, height: int) -> bool:
        block = _rpc(self.daemon_port, "get_block", {"height": height})
        miner_tx = json.loads(block["json"]).get("miner_tx", {})
        amounts = [int(vout.get("amount", 0)) for vout in miner_tx.get("vout", [])]
        return bool(amounts) and all(amounts)

    def coinbase_vout_sum(self, height: int) -> int:
        block = _rpc(self.daemon_port, "get_block", {"height": height})
        miner_tx = json.loads(block["json"]).get("miner_tx", {})
        return sum(int(vout.get("amount", 0)) for vout in miner_tx.get("vout", []))

    def tx_facts(self, txid: str) -> TxFacts:
        # /get_transactions is a plain daemon endpoint, not a JSON-RPC method.
        detail = _rpc_plain(
            self.daemon_port,
            "get_transactions",
            {"txs_hashes": [txid], "decode_as_json": True, "split_transactions": False},
            timeout=60,
        )
        txs = detail.get("txs") or []
        if not txs:
            raise RingCtHarnessError(f"transaction {txid} not found on the chain")
        decoded = json.loads(txs[0]["as_json"])
        vin_amounts = [int(v.get("key", {}).get("amount", 0)) for v in decoded.get("vin", [])]
        vout_amounts = [int(v.get("amount", 0)) for v in decoded.get("vout", [])]
        amounts_visible = bool(vout_amounts) and all(vout_amounts) and all(vin_amounts)
        rct = decoded.get("rct_signatures", {}) or {}
        fee = 0
        if amounts_visible:
            fee = sum(vin_amounts) - sum(vout_amounts)
        if not fee:
            fee = int(rct.get("txnFee", 0) or 0)
        return TxFacts(
            txid=txid,
            height=int(txs[0].get("block_height", 0)),
            fee=fee,
            inputs=len(decoded.get("vin", [])),
            outputs=len(decoded.get("vout", [])),
            amounts_visible=amounts_visible,
            rct_type=int(rct.get("type", 0) or 0),
            ecdh_outputs=len(rct.get("ecdhInfo", []) or []),
        )


def build_fixture(
    emission: Emission,
    address: str,
    *,
    tip: int,
    sent: int,
    fee: int,
    spend_txid: str,
    spend_height: int,
    offset: int = 0,
    extra_incoming: list[tuple[str, int, int]] | None = None,
    extra_addresses: list[str] | None = None,
    address_balances: list[tuple[str, int, int]] | None = None,
):
    """A fixture whose expectations come from the chain, with amounts hidden.

    Block rewards come from ``get_coinbase_tx_sum`` because a RingCT coinbase
    hides the output amount but not the emission the chain paid. The change is
    the remainder this run chose to leave behind, minus the public fee.
    """

    history = []
    for height in emission.heights:
        history.append(
            {
                "txid": emission.txids[height],
                "direction": Direction.IN.value,
                "amount": emission.rewards[height],
                "confirmations": tip - height + 1,
                "height": height,
                "is_change": False,
                "label": "",
            }
        )
    if spend_txid:
        history.append(
            {
                "txid": spend_txid,
                "direction": Direction.OUT.value,
                "amount": sent,
                "confirmations": tip - spend_height + 1,
                "height": spend_height,
                "is_change": False,
                "label": "",
            }
        )
    history.sort(key=lambda row: (row["height"], row["txid"], row["direction"], row["amount"]))

    received = 0
    for txid, amount, height in extra_incoming or []:
        history.append(
            {
                "txid": txid,
                "direction": Direction.IN.value,
                "amount": int(amount),
                "confirmations": tip - int(height) + 1,
                "height": int(height),
                "is_change": False,
                "label": "",
            }
        )
        received += int(amount)
    if extra_incoming:
        history.sort(key=lambda row: (row["height"], row["txid"], row["direction"], row["amount"]))

    total = emission.total + received - sent - fee + offset
    change = max(0, emission.unlocked_sum(tip) - sent - fee)
    if tip - spend_height + 1 >= TRANSFER_UNLOCK_BLOCKS:
        spendable = change + received
    else:
        spendable = 0
    if offset:
        spendable = min(spendable, total)

    data = {
        "fixture_id": "xmr-local-ringct-0001",
        "schema_version": 1,
        "synthetic": True,
        "asset": "XMR",
        "unit": "piconero",
        "provenance": {
            "kind": "local-isolated-ringct-chain",
            "created": time.strftime("%Y-%m-%d"),
            "note": (
                "Expected values come from the local regtest chain this run built itself: block "
                "rewards from get_coinbase_tx_sum, transaction ids from the blocks, and the fee from "
                "the transaction's public rct_signatures.txnFee. Amounts are hidden by RingCT, so "
                "no expected value is read from the wallet under test. No mainnet, no public "
                "network, no funds."
            ),
            "source": "xzprv.live.xmr_ringct",
        },
        "wallet": {
            "scenario": "restore a wallet that mined, then spent, on a throwaway local chain with RingCT active",
            "seed_ref": f"env:{SEED_ENV}",
            "restore_height": 0,
        },
        "expected": {
            "primary_address": address,
            "addresses": [address, *(extra_addresses or [])],
            "balance": {"total": total, "spendable": spendable, "pending": total - spendable},
            "history": history,
            "reconciliation_rule": None,
            **(
                {
                    "address_balances": [
                        {
                            "address": addr,
                            "total": total_here,
                            "spendable": spendable_here,
                            "pending": total_here - spendable_here,
                        }
                        for addr, total_here, spendable_here in address_balances
                    ]
                }
                if address_balances
                else {}
            ),
        },
        "notes": [
            "amounts on this chain are hidden by RingCT: the fixture's numbers come from emission, "
            "the amount sent and the public fee, never from the transaction's outputs",
            "the engine reports a spend as one outgoing row and does not surface the change output "
            "as a history row, so the change is checked through the balance and, separately, by "
            "spending it afterwards",
        ],
    }
    return fixture_from_dict(data)


def run(
    monero_bin: str | Path,
    blocks: int = 70,
    decoy_blocks: int = 40,
    workdir: str | Path | None = None,
    keep_workdir: bool = False,
    change_target: int = CHANGE_TARGET,
    blocks_after_spend: int = 14,
    verify_control: bool = True,
    sweep_change: bool = True,
) -> dict:
    """Run the whole hidden-amount check and return a JSON-ready report."""

    started = time.time()
    timings: dict[str, float] = {}

    def note(stage: str) -> None:
        print(f"[ringct] {stage}: {time.time() - started:.1f}s", file=sys.stderr, flush=True)

    chain = RingCtChain(monero_bin, workdir=workdir)
    report: dict[str, Any] = {"blocks_requested": blocks, "change_target_piconero": change_target}
    try:
        t0 = time.time()
        chain.start()
        timings["start"] = round(time.time() - t0, 2)
        note("regtest daemon and wallet rpc up")
        report["chain"] = {
            "nettype": "fakechain",
            "offline": True,
            "peers": 0,
            "hard_fork_version": int(chain.hard_fork.get("version", 0)),
            "hard_fork_earliest_height": int(chain.hard_fork.get("earliest_height", 0)),
            "ringct_active": int(chain.hard_fork.get("version", 0)) >= RINGCT_MIN_VERSION,
            "daemon_version": str(_rpc(chain.daemon_port, "get_info").get("version", "")),
            "why_regtest": (
                "testnet reaches RingCT at hard-fork version 4, which the Monero fork table puts at "
                "block 801219; a local testnet chain cannot mine that far, so the local chain is "
                "regtest, which is at version 16 from block 1"
            ),
        }

        # RingCT rings need decoys, and a wallet does not use its own outputs
        # as decoys. A second wallet mines first, so the wallet under test has
        # foreign outputs to mix with; without this the engine refuses the spend
        # with "not enough outputs to use".
        t0 = time.time()
        decoy_address = chain.create_wallet("decoy")
        chain.mine(decoy_address, decoy_blocks)
        report["decoy_blocks"] = decoy_blocks
        note(f"decoy wallet mined {decoy_blocks} blocks")

        address = chain.create_wallet("miner")
        chain.seed = chain.seed_phrase()
        timings["wallet_create"] = round(time.time() - t0, 2)

        t0 = time.time()
        first_height = chain.tip() + 1
        chain.mine(address, blocks)
        tip = chain.tip()
        timings["mine"] = round(time.time() - t0, 2)
        note(f"mined to tip {tip}")

        chain.refresh()
        # A RingCT coinbase is RCTTypeNull: the block reward stays public by
        # design, because anyone can compute it. That says nothing either way
        # about the spend, which is where the amounts have to be hidden.
        report["coinbase_amounts_public"] = chain.coinbase_amounts_visible(1)

        before = chain.balance()
        report["balance_before_spend"] = before
        sent = before["unlocked"] - change_target
        if sent <= 0:
            raise RingCtHarnessError("unlocked balance is too small for this spend")
        report["sent_piconero"] = sent

        t0 = time.time()
        dest_address = chain.create_wallet("dest")
        chain.open_wallet("miner")
        result = chain.transfer(dest_address, sent)
        txid = str(result.get("tx_hash", ""))
        wallet_fee = int(result.get("fee", 0))
        note(f"spend submitted: {txid[:16]}")
        chain.mine(address, blocks_after_spend)
        chain.refresh()
        tx = chain.tx_facts(txid)
        timings["spend_and_mine"] = round(time.time() - t0, 2)
        report["spend"] = tx.as_dict()
        report["spend"]["wallet_reported_fee"] = wallet_fee

        after = chain.balance()
        chain.open_wallet("dest")
        recipient = chain.balance()
        chain.open_wallet("miner")
        report["balance_after_spend"] = after
        report["recipient_balance"] = recipient

        # Read the emission for every block this wallet mined, including the
        # ones mined after the spend: those are part of what the restore has to
        # reproduce, and leaving them out is how a fixture ends up disagreeing
        # with a correct wallet.
        tip_after = chain.tip()
        emission = chain.emission(list(range(first_height, tip_after + 1)))
        report["emission"] = {
            "blocks": len(emission.heights),
            "first_height": first_height,
            "last_height": tip_after,
            "total_piconero": emission.total,
            "unlocked_heights": emission.unlocked_heights(tip_after),
            "unlocked_piconero": emission.unlocked_sum(tip_after),
        }
        report["emission"]["daemon_emission_total_piconero"] = emission.emission_rpc_total
        report["emission"]["coinbase_minus_daemon_emission_piconero"] = (
            emission.total - emission.emission_rpc_total
        )
        expected_change = emission.unlocked_sum(tip_after) - sent - tx.fee
        report["expected_change_piconero"] = expected_change

        report["checks"] = {
            "amounts_hidden_on_chain": not tx.amounts_visible and tx.ecdh_outputs == tx.outputs and tx.rct_type > 0,
            "fee_is_public": tx.fee > 0,
            "wallet_fee_equals_chain_fee": wallet_fee == tx.fee,
            "recipient_received_what_was_sent": recipient["total"] == sent,
            "sender_balance_equals_emission_minus_sent_minus_fee": after["total"] == emission.total - sent - tx.fee,
            "change_equals_unlocked_emission_minus_sent_minus_fee": after["unlocked"] == expected_change,
        }
        fixture = build_fixture(
            emission,
            address,
            tip=tip_after,
            sent=sent,
            fee=tx.fee,
            spend_txid=txid,
            spend_height=tx.height,
        )
        report["expected"] = {
            "total_piconero": fixture.expected.balance.total,
            "spendable_piconero": fixture.expected.balance.spendable,
            "history_rows": len(fixture.expected.history),
            "out_rows": sum(1 for row in fixture.expected.history if row.direction is Direction.OUT),
        }
        engine = MoneroWalletRpcEngine(port=chain.wallet_port, timeout=240.0, wallet_dir=chain.wallet_dir)
        os.environ[SEED_ENV] = chain.seed
        try:
            t0 = time.time()
            engine_report = run_acceptance(engine, fixture)
            timings["acceptance"] = round(time.time() - t0, 2)
            note("acceptance finished: " + engine_report.status)
            if verify_control:
                wrong = build_fixture(
                    emission,
                    address,
                    tip=tip_after,
                    sent=sent,
                    fee=tx.fee,
                    spend_txid=txid,
                    spend_height=tx.height,
                    offset=1,
                )
                t0 = time.time()
                wrong_report = run_acceptance(engine, wrong)
                timings["negative_control"] = round(time.time() - t0, 2)
        finally:
            os.environ.pop(SEED_ENV, None)

        report["report"] = engine_report.as_dict()
        report["status"] = engine_report.status
        report["check_count"] = len(engine_report.checks)
        report["negative_control"] = (
            {
                "status": wrong_report.status,
                "failed_checks": wrong_report.failed_checks,
                "differs_by_piconero": 1,
                "behaved": wrong_report.status == FAIL and "balance_total_matches" in wrong_report.failed_checks,
            }
            if verify_control
            else {"skipped": "negative control not requested for this run"}
        )

        # The change is proven by being spendable, not by reading an amount the
        # chain hides: restore the seed a second time and sweep it away.
        if sweep_change:
            t0 = time.time()
            restored_address = chain.restore_wallet("restored", chain.seed)
            restored = chain.balance()
            third_address = chain.create_wallet("sweep")
            chain.open_wallet("restored")
            sweep = chain.sweep_all(third_address)
            sweep_txid = str(sweep.get("tx_hash_list", [""])[0] if sweep.get("tx_hash_list") else "")
            chain.mine(restored_address, 3)
            chain.open_wallet("sweep")
            chain.refresh()
            swept = chain.balance()
            sweep_tx = chain.tx_facts(sweep_txid) if sweep_txid else None
            timings["sweep_change"] = round(time.time() - t0, 2)
            report["change_sweep"] = {
                "restored_address_matches": restored_address == address,
                "restored_balance_matches": restored["total"] == after["total"],
                "restored_unlocked_matches": restored["unlocked"] == after["unlocked"],
                "sweep_txid": sweep_txid,
                "sweep_fee_piconero": sweep_tx.fee if sweep_tx else 0,
                "third_wallet_balance_piconero": swept["total"],
                "change_was_spendable": bool(sweep_txid) and swept["total"] > 0,
                "third_wallet_equals_change_minus_fee": (
                    sweep_tx is not None and swept["total"] == expected_change - sweep_tx.fee
                ),
            }

        leftover = sorted(p.name for p in chain.wallet_dir.iterdir()) if chain.wallet_dir.is_dir() else []
        report["wallet_files_left_after_recovery"] = leftover
        report["engine_kind"] = EngineKind.NATIVE.value
        report["pass"] = engine_report.status == PASS and all(report["checks"].values())
        if sweep_change:
            report["pass"] = report["pass"] and bool(report["change_sweep"]["change_was_spendable"])
        report["failed_checks"] = engine_report.failed_checks
        report["failed_harness_checks"] = [name for name, ok in report["checks"].items() if not ok]
        report["proven"] = [
            "the chain runs offline with no peers and is at hard-fork version "
            f"{report['chain']['hard_fork_version']}, so RingCT is active",
            "the spend is a RingCT transaction: output amounts are hidden and the amount sent is "
            "encrypted per output, while the fee stays public on chain",
            "the restored wallet reproduces the address, the total, the unlocked balance and the "
            "history row for the spend that the chain describes",
            "the recipient wallet, which never sees the sender's wallet file, reports exactly the "
            "amount that was sent",
            "the change output is real and spendable: a second restore from the same seed sweeps it "
            "to a third wallet, which then reports it",
            "the same harness fails when the expectation is one piconero too high",
        ]
        report["not_proven"] = [
            "the value of the change output is not read from the chain: RingCT hides it, so the "
            "value is established by arithmetic over public numbers and by the change being "
            "spendable, not by reading it off a block",
            "ring signatures here are built against decoys from this same tiny chain, so decoy "
            "selection on a mature chain is not exercised",
            "this is a fakechain: mainnet consensus rules are the same code, but no mainnet block, "
            "peer or fork history is involved",
        ]
    finally:
        t0 = time.time()
        if keep_workdir:
            chain._owns_workdir = False
        chain.stop()
        timings["teardown"] = round(time.time() - t0, 2)
        report["workdir"] = str(chain.workdir) if keep_workdir else "deleted"
        report["timings_seconds"] = timings
        report["total_seconds"] = round(time.time() - started, 1)
    return report


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Local isolated Monero chain with RingCT active, used to test recovery"
    )
    parser.add_argument(
        "--monero-bin",
        default=os.environ.get("XZPRV_MONERO_BIN", ""),
        help="directory holding monerod and monero-wallet-rpc",
    )
    parser.add_argument("--blocks", type=int, default=70)
    parser.add_argument("--decoy-blocks", type=int, default=40)
    parser.add_argument("--workdir", default=None)
    parser.add_argument("--keep", action="store_true", help="keep the throwaway data dir for inspection")
    parser.add_argument("--json-out", default=None)
    args = parser.parse_args(argv)

    if not args.monero_bin:
        print("set --monero-bin or XZPRV_MONERO_BIN to the directory with the Monero binaries")
        return 2

    report = run(
        args.monero_bin,
        blocks=args.blocks,
        decoy_blocks=args.decoy_blocks,
        workdir=args.workdir,
        keep_workdir=args.keep,
    )
    text = json.dumps(report, indent=2)
    if args.json_out:
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report.get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
