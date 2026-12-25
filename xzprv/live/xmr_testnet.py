# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Isolated local Monero chain, used only to test recovery.

What this does, and nothing more:

1. starts the official ``monerod`` in **testnet** mode with ``--offline``, so it
   has no peers and no connection to any public network;
2. starts the official ``monero-wallet-rpc`` against that local daemon;
3. creates a throwaway wallet, mines blocks to its address through the daemon
   console (``start_mining``), so the chain has real coinbase outputs;
4. spends from that wallet to a second throwaway wallet **on this local chain**,
   which produces a real outgoing transfer and a real change output;
5. reads the coinbase outputs and the spend transaction from the **chain**, not
   from the wallet under test, and builds a fixture whose expected address,
   balance, split and history come from those chain facts, change output
   included;
6. hands that fixture to :class:`xzprv.engines.xmr_rpc.MoneroWalletRpcEngine`,
   which restores the wallet from the seed in a fresh wallet file and reads it
   back; the acceptance harness then compares the two;
7. runs a negative control (a fixture with one piconero more than the chain
   paid) to show the same check fails on live data;
8. deletes every wallet file and the whole data directory.

The spend is submitted to this peerless local daemon and nothing else: no
mainnet, no public testnet, no peers, no real funds, no broadcast to any
network. The seed exists only in this process and in the throwaway wallet
files, which are removed before the run returns.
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

# Monero locks a mined output for this many blocks, counted from its own block.
COINBASE_UNLOCK_BLOCKS = 60
# A normal output is spendable after this many confirmations.
TRANSFER_UNLOCK_BLOCKS = 10
# How much the harness sends to the second wallet, in piconero (1 XMR).
SPEND_AMOUNT = 10**12


class LiveHarnessError(XzprvError):
    """The local chain could not be brought up or read."""


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _rpc(port: int, method: str, params: Mapping[str, Any] | None = None, timeout: float = 20.0) -> dict:
    body = json.dumps({"jsonrpc": "2.0", "id": "0", "method": method, "params": dict(params or {})})
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/json_rpc",
        data=body.encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if "error" in payload:
        raise LiveHarnessError(f"{method}: {payload['error']}")
    return payload.get("result", {})


def _rpc_plain(port: int, path: str, params: Mapping[str, Any] | None = None, timeout: float = 20.0) -> dict:
    """Call a daemon method that is served outside /json_rpc."""

    body = json.dumps(dict(params or {}))
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/{path}",
        data=body.encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if payload.get("status") not in (None, "OK"):
        raise LiveHarnessError(f"{path}: {payload.get('status')}")
    return payload


def _wait_for(what: str, check, timeout: float, interval: float = 0.5):
    deadline = time.time() + timeout
    last: Exception | None = None
    while time.time() < deadline:
        try:
            value = check()
        except Exception as exc:  # retried until the deadline
            last = exc
        else:
            if value:
                return value
        time.sleep(interval)
    raise LiveHarnessError(f"timed out waiting for {what}" + (f": {last}" if last else ""))


@dataclass
class ChainFacts:
    nettype: str
    tip: int
    coinbase: list[dict] = field(default_factory=list)
    daemon_version: str = ""

    @property
    def total(self) -> int:
        return sum(int(row["amount"]) for row in self.coinbase)

    def unlocked_heights(self, tip: int) -> list[int]:
        """Coinbase heights the chain has unlocked at this tip."""

        return [
            int(row["height"])
            for row in self.coinbase
            if tip - int(row["height"]) + 1 >= COINBASE_UNLOCK_BLOCKS
        ]

    def unlocked_sum(self, tip: int) -> int:
        return sum(self.amount_at(h) for h in self.unlocked_heights(tip))

    def amount_at(self, height: int) -> int:
        for row in self.coinbase:
            if int(row["height"]) == height:
                return int(row["amount"])
        raise LiveHarnessError(f"no coinbase output at height {height}")

    def spendable_at(self, tip: int, spent_heights: set[int], change: int, change_height: int | None) -> int:
        unlocked = sum(self.amount_at(h) for h in self.unlocked_heights(tip) if h not in spent_heights)
        if change_height is not None and tip - change_height + 1 >= TRANSFER_UNLOCK_BLOCKS:
            unlocked += change
        return unlocked


@dataclass
class SpendFacts:
    """One spend on the local chain, with everything read from the chain."""

    txid: str
    height: int
    fee: int
    inputs: int
    sent: int
    spent_heights: list[int]
    change: int
    precondition_holds: bool
    total_in: int = 0
    change_confirmed: bool = False

    def as_dict(self) -> dict:
        return {
            "txid": self.txid,
            "height": self.height,
            "fee_piconero": self.fee,
            "inputs": self.inputs,
            "sent_piconero": self.sent,
            "spent_coinbase_heights": self.spent_heights,
            "change_piconero": self.change,
            "spent_inputs_piconero": self.total_in,
            "change_confirmed": self.change_confirmed,
            "precondition_engine_unlocked_equals_chain_sum": self.precondition_holds,
        }


class SecondWallet:
    """A throwaway recipient wallet, so the spend has a real destination."""

    def __init__(self, monero_bin: Path, workdir: Path, daemon_port: int, network: str = "testnet") -> None:
        self.bin = monero_bin
        self.dir = workdir / "dest-wallet"
        self.daemon_port = daemon_port
        self.network = network
        self.port = _free_port()
        self.process: subprocess.Popen | None = None
        self._console_log: IO[bytes] | None = None

    def __enter__(self) -> "SecondWallet":
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.dir, 0o700)
        self._console_log = (self.dir.parent / "dest-wallet.console.log").open("wb")
        self.process = subprocess.Popen(
            [
                str(self.bin / "monero-wallet-rpc"),
                f"--{self.network}",
                "--rpc-bind-port", str(self.port),
                "--daemon-address", f"127.0.0.1:{self.daemon_port}",
                "--trusted-daemon",
                "--wallet-dir", str(self.dir),
                "--disable-rpc-login",
                "--log-file", str(self.dir.parent / "dest-wallet-rpc.log"),
                "--log-level", "1",
                "--non-interactive",
            ],
            stdin=subprocess.DEVNULL,
            stdout=self._console_log,
            stderr=subprocess.STDOUT,
        )
        _wait_for("destination wallet rpc", lambda: _rpc(self.port, "get_version"), timeout=90)
        _rpc(self.port, "create_wallet", {"filename": "dest", "password": "", "language": "English"})
        return self

    def __exit__(self, *exc_info) -> None:
        try:
            _rpc(self.port, "stop_wallet", timeout=5)
        except Exception:  # shutting down anyway
            pass
        if self.process is not None and self.process.poll() is None:
            try:
                self.process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.process.kill()
                # kill() only sends the signal: without this wait the child stays
                # a zombie until this process exits.
                self.process.wait(timeout=15)
        self._close_console()

    def _close_console(self) -> None:
        """Close the console log this wallet opened, so a run leaves no handle behind."""

        if self._console_log is not None:
            try:
                self._console_log.close()
            finally:
                self._console_log = None

    @property
    def address(self) -> str:
        return str(_rpc(self.port, "get_address")["address"])


class LocalMoneroChain:
    """A throwaway, peerless testnet chain plus one wallet RPC on loopback."""

    def __init__(
        self,
        monero_bin: str | Path,
        workdir: str | Path | None = None,
        network: str = "testnet",
    ) -> None:
        self.bin = Path(monero_bin)
        self.network = network
        self.workdir = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="xzprv-live-"))
        self._owns_workdir = workdir is None
        self.daemon: subprocess.Popen | None = None
        self.wallet: subprocess.Popen | None = None
        self.daemon_port = 0
        self.wallet_port = 0
        self.wallet_dir = self.workdir / "wallet"
        self.seed: str = ""
        self._daemon_log: IO[bytes] | None = None
        self._wallet_log: IO[bytes] | None = None

    # -- lifecycle ---------------------------------------------------------
    def __enter__(self) -> "LocalMoneroChain":
        self.start()
        return self

    def __exit__(self, *exc_info) -> None:
        self.stop()

    def start(self) -> None:
        self._daemon_log = (self.workdir / "monerod.console.log").open("wb")
        self._wallet_log = (self.workdir / "wallet-rpc.console.log").open("wb")
        for name in ("monerod", "monero-wallet-rpc"):
            if not (self.bin / name).is_file():
                raise LiveHarnessError(f"{name} not found in {self.bin}")
        # 0700, because the daemon refuses a wallet directory other local users can
        # enter and a throwaway wallet still holds throwaway keys.
        self.wallet_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.wallet_dir, 0o700)
        self.daemon_port, zmq_port, p2p_port, self.wallet_port = (
            _free_port(), _free_port(), _free_port(), _free_port()
        )
        daemon_log = self.workdir / "monerod.log"
        # --non-interactive must stay OFF: the daemon only reads mining
        # commands from its console when the interactive console is running.
        self.daemon = subprocess.Popen(
            [
                str(self.bin / "monerod"),
                f"--{self.network}",
                "--offline",
                "--fixed-difficulty", "1",
                "--data-dir", str(self.workdir / "chain"),
                "--rpc-bind-port", str(self.daemon_port),
                "--zmq-rpc-bind-port", str(zmq_port),
                "--p2p-bind-port", str(p2p_port),
                "--p2p-bind-ip", "127.0.0.1",
                "--rpc-bind-ip", "127.0.0.1",
                "--no-igd",
                "--hide-my-port",
                "--log-file", str(daemon_log),
                "--log-level", "1",
            ],
            stdin=subprocess.PIPE,
            stdout=self._daemon_log,
            stderr=subprocess.STDOUT,
        )
        _wait_for("monerod RPC", lambda: _rpc(self.daemon_port, "get_info")["height"] >= 0, timeout=90)
        info = _rpc(self.daemon_port, "get_info")
        if info.get("nettype") != self.network:
            raise LiveHarnessError(f"daemon came up as {info.get('nettype')!r}, refusing to use it")

        self.wallet = subprocess.Popen(
            [
                str(self.bin / "monero-wallet-rpc"),
                f"--{self.network}",
                "--rpc-bind-port", str(self.wallet_port),
                "--daemon-address", f"127.0.0.1:{self.daemon_port}",
                "--trusted-daemon",
                "--wallet-dir", str(self.wallet_dir),
                "--disable-rpc-login",
                "--log-file", str(self.workdir / "wallet-rpc.log"),
                "--log-level", "1",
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

    # -- chain and wallet operations --------------------------------------
    def _console(self, line: str) -> None:
        if self.daemon is None or self.daemon.stdin is None:
            raise LiveHarnessError("daemon console is not available")
        self.daemon.stdin.write((line + "\n").encode())
        self.daemon.stdin.flush()

    def create_wallet(self, name: str = "miner") -> str:
        _rpc(self.wallet_port, "create_wallet", {"filename": name, "password": "", "language": "English"})
        self.seed = str(_rpc(self.wallet_port, "query_key", {"key_type": "mnemonic"})["key"])
        return str(_rpc(self.wallet_port, "get_address")["address"])

    def mine(self, address: str, blocks: int, timeout: float = 300.0) -> int:
        _rpc(self.wallet_port, "refresh", {"start_height": 0})
        start = int(_rpc(self.daemon_port, "get_info")["height"])
        target = start + blocks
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
        return int(_rpc(self.daemon_port, "get_info")["height"])

    def refresh_wallet(self) -> int:
        _rpc(self.wallet_port, "refresh", {"start_height": 0}, timeout=120)
        return int(_rpc(self.wallet_port, "get_height")["height"])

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

    def find_tx(self, txid: str, timeout: float = 180.0) -> dict:
        """Wait for a transaction to be mined, then read it from the chain."""

        deadline = time.time() + timeout
        last_error = ""
        while time.time() < deadline:
            tip = int(_rpc(self.daemon_port, "get_info")["height"]) - 1
            for height in range(tip, 0, -1):
                block = _rpc(self.daemon_port, "get_block", {"height": height})
                parsed = json.loads(block["json"])
                hashes = [str(item) for item in parsed.get("tx_hashes", [])]
                if txid not in hashes:
                    continue
                detail = _rpc_plain(
                    self.daemon_port,
                    "get_transactions",
                    {"txs_hashes": [txid], "decode_as_json": True, "split_transactions": False},
                    timeout=60,
                )
                txs = detail.get("txs") or []
                if not txs:
                    last_error = "transaction detail came back empty"
                    break
                decoded = json.loads(txs[0]["as_json"])
                # A young chain still sits on an early hard fork, where amounts are
                # visible in the transaction. When they are, fee and change come
                # straight from the chain; when they are hidden (RingCT), the fee
                # falls back to the number the wallet reported.
                vin_amounts = [int(v.get("key", {}).get("amount", 0)) for v in decoded.get("vin", [])]
                vout_amounts = [int(v.get("amount", 0)) for v in decoded.get("vout", [])]
                amounts_visible = bool(vout_amounts) and all(vout_amounts) and all(vin_amounts)
                fee = 0
                if amounts_visible:
                    fee = sum(vin_amounts) - sum(vout_amounts)
                if not fee:
                    fee = int(decoded.get("rct_signatures", {}).get("txnFee", 0) or 0)
                return {
                    "height": height,
                    "fee": fee,
                    "inputs": len(decoded.get("vin", [])),
                    "outputs": len(decoded.get("vout", [])),
                    "amounts_visible": amounts_visible,
                    "total_out": sum(vout_amounts),
                    "total_in": sum(vin_amounts),
                }
            time.sleep(1)
        raise LiveHarnessError(f"transaction {txid} was not found in a block ({last_error})")

    def chain_facts(self) -> ChainFacts:
        info = _rpc(self.daemon_port, "get_info")
        # get_info reports the block count, so the top block height is one less.
        tip = int(info["height"]) - 1
        facts = ChainFacts(
            nettype=str(info["nettype"]),
            tip=tip,
            daemon_version=str(info.get("version", "")),
        )
        for height in range(1, tip + 1):
            block = _rpc(self.daemon_port, "get_block", {"height": height})
            raw = block.get("json")
            if not isinstance(raw, str):
                raise LiveHarnessError(f"block {height} came back without json")
            parsed = json.loads(raw)
            miner_tx = parsed.get("miner_tx", {})
            amount = sum(int(vout.get("amount", 0)) for vout in miner_tx.get("vout", []))
            facts.coinbase.append(
                {
                    "height": height,
                    "txid": str(block.get("miner_tx_hash") or miner_tx.get("hash") or ""),
                    "amount": amount,
                    "unlock_time": int(miner_tx.get("unlock_time", 0)),
                }
            )
        return facts

    def wallet_transfers(self) -> dict:
        return _rpc(
            self.wallet_port,
            "get_transfers",
            {"in": True, "out": True, "pending": True, "failed": True, "pool": True},
            timeout=60,
        )


def build_fixture(facts: ChainFacts, address: str, *, offset: int = 0, spend: SpendFacts | None = None):
    """A fixture whose expectations come from chain facts, not from a wallet."""

    spent = set(spend.spent_heights) if spend and spend.precondition_holds else set()
    history = []
    for row in facts.coinbase:
        history.append(
            {
                "txid": row["txid"],
                "direction": Direction.IN.value,
                "amount": int(row["amount"]),
                "confirmations": facts.tip - int(row["height"]) + 1,
                "height": int(row["height"]),
                "is_change": False,
                "label": "",
            }
        )
    change_height = spend.height if spend and spend.precondition_holds else None
    if spend and spend.precondition_holds:
        history.append(
            {
                "txid": spend.txid,
                "direction": Direction.OUT.value,
                "amount": spend.sent,
                "confirmations": facts.tip - spend.height + 1,
                "height": spend.height,
                "is_change": False,
                "label": "",
            }
        )
    history.sort(key=lambda row: (row["height"], row["txid"], row["direction"], row["amount"]))

    total = facts.total + offset
    if spend and spend.precondition_holds:
        total -= spend.sent + spend.fee
    if spend and spend.precondition_holds and spend.total_in:
        # What the chain says the spend consumed, taken out of the outputs the
        # chain has unlocked now, plus the change once it has enough
        # confirmations. Nothing here guesses which outputs the wallet picked.
        spendable = max(0, facts.unlocked_sum(facts.tip) - spend.total_in)
        if spend.change_confirmed:
            spendable += spend.change
    else:
        spendable = facts.spendable_at(facts.tip, spent, spend.change if spend else 0, change_height)
    if offset:
        spendable = min(spendable, total)

    data = {
        "fixture_id": "xmr-local-testnet-0002" if spend else "xmr-local-testnet-0001",
        "schema_version": 1,
        "synthetic": True,
        "asset": "XMR",
        "unit": "piconero",
        "provenance": {
            "kind": "local-isolated-testnet",
            "created": time.strftime("%Y-%m-%d"),
            "note": (
                "Expected values come from the local testnet chain this run built itself "
                "(coinbase outputs and the spend transaction read through the daemon), not from "
                "the wallet under test. No mainnet, no public network, no funds."
            ),
            "source": "xzprv.live.xmr_testnet",
        },
        "wallet": {
            "scenario": (
                "restore a wallet that mined, then spent, on a throwaway local testnet chain"
                if spend
                else "restore a wallet that was mined to on a throwaway local testnet chain"
            ),
            "seed_ref": f"env:{SEED_ENV}",
            "restore_height": 0,
        },
        "expected": {
            "primary_address": address,
            "addresses": [address],
            # A daemon that reports more spendable than total would otherwise
            # make Balance refuse, and the harness would report a fixture error
            # instead of the disagreement it is looking at.
            "balance": {"total": total, "spendable": spendable, "pending": max(0, total - spendable)},
            "history": history,
            "reconciliation_rule": None if spend and spend.precondition_holds else "in_minus_out",
        },
        "notes": [
            "history rows are the chain's coinbase transactions plus, when the run spends, the "
            "spend's outgoing row",
            "confirmations are derived as tip - height + 1 from the chain tip",
            "the engine reports a spend as one outgoing row and does not surface the change "
            "output as a history row, so the change is checked through the balance, which the "
            "chain arithmetic reproduces exactly (chain total minus amount sent minus fee)",
        ],
    }
    return fixture_from_dict(data)


def run(
    monero_bin: str | Path,
    blocks: int = 70,
    workdir: str | Path | None = None,
    keep_workdir: bool = False,
    spend: bool = True,
    change_target: int = SPEND_AMOUNT,
    blocks_after_spend: int = 14,
    verify_control: bool = True,
) -> dict:
    """Run the whole check and return a JSON-ready report."""

    started = time.time()
    timings: dict[str, float] = {}

    def note(stage: str) -> None:
        print(f"[live] {stage}: {time.time() - started:.1f}s", file=sys.stderr, flush=True)

    chain = LocalMoneroChain(monero_bin, workdir=workdir)
    report: dict[str, Any] = {"blocks_requested": blocks, "spend_requested": spend}
    try:
        t0 = time.time()
        chain.start()
        timings["start"] = round(time.time() - t0, 2)
        note("chain and wallet rpc up")

        t0 = time.time()
        address = chain.create_wallet()
        timings["wallet_create"] = round(time.time() - t0, 2)
        note("throwaway wallet created")

        t0 = time.time()
        tip = chain.mine(address, blocks)
        timings["mine"] = round(time.time() - t0, 2)
        note(f"mined to tip {tip}")

        t0 = time.time()
        wallet_height = chain.refresh_wallet()
        timings["wallet_refresh"] = round(time.time() - t0, 2)
        note("wallet refreshed")

        facts_before = chain.chain_facts()
        note("chain facts read")

        spend_facts: SpendFacts | None = None
        if spend:
            unlocked = facts_before.unlocked_heights(facts_before.tip)
            if not unlocked:
                raise LiveHarnessError("no unlocked coinbase output to spend")
            # The engine's own unlocked view can be one output behind the chain's
            # arithmetic at the boundary. Ask it, then drop the boundary outputs
            # from the set the spend may consume, so the consumed set stays known.
            wallet_unlocked = int(_rpc(chain.wallet_port, "get_balance")["unlocked_balance"])
            chain_unlocked_sum = sum(facts_before.amount_at(h) for h in unlocked)
            dropped: list[int] = []
            remaining = list(unlocked)
            while remaining and chain_unlocked_sum > wallet_unlocked:
                newest = remaining.pop()
                chain_unlocked_sum -= facts_before.amount_at(newest)
                dropped.append(newest)
            unlocked = remaining
            report["unlocked_before_spend"] = {
                "tip": facts_before.tip,
                "heights": unlocked,
                "amount_piconero": chain_unlocked_sum,
                "engine_unlocked_piconero": wallet_unlocked,
                "dropped_boundary_heights": dropped,
            }
            t0 = time.time()
            with SecondWallet(chain.bin, chain.workdir, chain.daemon_port) as dest:
                report["destination_address"] = dest.address
                unlocked_sum = chain_unlocked_sum
                # Send everything except a chosen remainder, so the wallet has to
                # consume every unlocked output and the change is exactly
                # (remainder - fee) whatever order it picks them in.
                sent = unlocked_sum - change_target
                if sent <= 0:
                    raise LiveHarnessError("unlocked balance is too small for this spend")
                result = chain.transfer(dest.address, sent)
                txid = str(result.get("tx_hash", ""))
                note(f"spend submitted: {txid[:16]}")
                chain.mine(address, blocks_after_spend)
                chain.refresh_wallet()
                mined = chain.find_tx(txid)
            timings["spend_and_mine"] = round(time.time() - t0, 2)
            note(f"spend mined at height {mined['height']}")

            # The engine's unlocked balance must equal the chain's sum of unlocked
            # coinbase outputs after the boundary adjustment. Only then is the set
            # the spend consumes exactly known, and only then is the change
            # (remainder minus fee) a chain-derived number.
            precondition = chain_unlocked_sum == wallet_unlocked
            if mined.get("amounts_visible"):
                # Straight from the chain: what the outputs sum to, minus what
                # was sent, is the change that came back to this wallet.
                change = int(mined["total_out"]) - sent
            else:
                change = chain_unlocked_sum - sent - mined["fee"]
            spend_facts = SpendFacts(
                txid=txid,
                height=int(mined["height"]),
                fee=int(mined["fee"]),
                inputs=int(mined["inputs"]),
                sent=int(sent),
                spent_heights=unlocked,
                change=int(change),
                precondition_holds=precondition,
                total_in=int(mined.get("total_in", 0)) if mined.get("amounts_visible") else 0,
                change_confirmed=(
                    int(_rpc(chain.daemon_port, "get_info")["height"]) - 1 - int(mined["height"]) + 1
                    >= TRANSFER_UNLOCK_BLOCKS
                ),
            )
            report["spend"] = spend_facts.as_dict()
            report["spend"]["rpc_reported_fee"] = int(result.get("fee", 0))
            report["spend"]["chain_amounts_visible"] = bool(mined.get("amounts_visible"))
            report["spend"]["chain_total_out"] = int(mined.get("total_out", 0))
            report["spend"]["chain_total_in"] = int(mined.get("total_in", 0))

        facts = chain.chain_facts()
        wallet_height = chain.refresh_wallet()
        transfers = chain.wallet_transfers()
        report.update(
            {
                "nettype": facts.nettype,
                "daemon_version": facts.daemon_version,
                "chain_tip": facts.tip,
                "wallet_height": wallet_height,
                "coinbase_rows": len(facts.coinbase),
                "chain_total_piconero": facts.total,
                "mining_address": address,
                "wallet_transfer_buckets": {k: len(v) for k, v in transfers.items() if isinstance(v, list)},
                "wallet_transfer_sample": {
                    k: [
                        {kk: row[kk] for kk in ("txid", "amount", "height", "confirmations", "change", "type") if kk in row}
                        for row in v[:3]
                    ]
                    for k, v in transfers.items()
                    if isinstance(v, list) and v
                },
            }
        )

        fixture = build_fixture(facts, address, spend=spend_facts)
        report["expected"] = {
            "total_piconero": fixture.expected.balance.total,
            "spendable_piconero": fixture.expected.balance.spendable,
            "history_rows": len(fixture.expected.history),
            "change_rows": sum(1 for row in fixture.expected.history if row.is_change),
            "out_rows": sum(1 for row in fixture.expected.history if row.direction is Direction.OUT),
        }
        engine = MoneroWalletRpcEngine(
            port=chain.wallet_port,
            timeout=240.0,
            wallet_dir=chain.wallet_dir,
        )

        os.environ[SEED_ENV] = chain.seed
        try:
            t0 = time.time()
            engine_report = run_acceptance(engine, fixture)
            timings["acceptance"] = round(time.time() - t0, 2)
            note("acceptance finished: " + engine_report.status)

            if verify_control:
                wrong = build_fixture(facts, address, offset=1, spend=spend_facts)
                t0 = time.time()
                wrong_report = run_acceptance(engine, wrong)
                timings["negative_control"] = round(time.time() - t0, 2)
        finally:
            os.environ.pop(SEED_ENV, None)
            chain.seed = ""

        report["report"] = engine_report.as_dict()
        report["status"] = engine_report.status
        report["checks"] = len(engine_report.checks)
        report["negative_control"] = (
            {
                "status": wrong_report.status,
                "failed_checks": wrong_report.failed_checks,
                "differs_by_piconero": wrong.expected.balance.total - facts.total,
                "expected_behaviour": "fail on balance_total_matches",
                "behaved": wrong_report.status == FAIL
                and "balance_total_matches" in wrong_report.failed_checks,
            }
            if verify_control
            else {"skipped": "negative control not requested for this run"}
        )

        leftover = sorted(p.name for p in chain.wallet_dir.iterdir()) if chain.wallet_dir.is_dir() else []
        report["wallet_files_left_after_recovery"] = leftover
        report["engine_kind"] = EngineKind.NATIVE.value
        report["pass"] = engine_report.status == PASS
        report["failed_checks"] = engine_report.failed_checks
        if engine_report.status not in (PASS, FAIL):
            report["pass"] = False
    finally:
        t0 = time.time()
        keep = keep_workdir
        if keep:
            chain._owns_workdir = False
        chain.stop()
        timings["teardown"] = round(time.time() - t0, 2)
        report["workdir"] = str(chain.workdir) if keep else "deleted"
        report["timings_seconds"] = timings
        report["total_seconds"] = round(time.time() - started, 1)
    return report


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Local isolated Monero testnet recovery check")
    parser.add_argument(
        "--monero-bin",
        default=os.environ.get("XZPRV_MONERO_BIN", ""),
        help="directory holding monerod and monero-wallet-rpc",
    )
    parser.add_argument("--blocks", type=int, default=70)
    parser.add_argument("--workdir", default=None)
    parser.add_argument("--keep", action="store_true", help="keep the throwaway data dir for inspection")
    parser.add_argument("--no-spend", action="store_true", help="skip the spend, so no change output is created")
    parser.add_argument("--json-out", default=None)
    args = parser.parse_args(argv)

    if not args.monero_bin:
        print("set --monero-bin or XZPRV_MONERO_BIN to the directory with the Monero binaries")
        return 2

    report = run(
        args.monero_bin,
        blocks=args.blocks,
        workdir=args.workdir,
        keep_workdir=args.keep,
        spend=not args.no_spend,
    )
    text = json.dumps(report, indent=2)
    if args.json_out:
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report.get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
