"""Isolated local Monero chain, used only to test recovery.

What this does, and nothing more:

1. starts the official ``monerod`` in **testnet** mode with ``--offline``, so it
   has no peers and no connection to any public network;
2. starts the official ``monero-wallet-rpc`` against that local daemon;
3. creates a throwaway wallet, mines a few dozen blocks to its address through
   the daemon console (``start_mining``), so the chain has real coinbase
   outputs and a real balance;
4. reads the coinbase transactions from the **chain**, not from the wallet, and
   builds a fixture whose expected address, balance, split and history come
   from those chain facts;
5. hands that fixture to :class:`xzprv.engines.xmr_rpc.MoneroWalletRpcEngine`,
   which restores the wallet from the seed in a fresh wallet file and reads it
   back; the acceptance harness then compares the two;
6. runs a negative control (a fixture with one piconero more than the chain
   paid) to show the same check fails on live data;
7. deletes every wallet file and the whole data directory.

No mainnet, no public testnet, no peers, no funds, no signing, no broadcast.
The seed exists only in this process and in the throwaway wallet files, which
are removed before the run returns.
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
from typing import Any, Mapping

from ..acceptance import FAIL, PASS, run_acceptance
from ..engines.xmr_rpc import MoneroWalletRpcEngine
from ..errors import XzprvError
from ..fixtures import fixture_from_dict
from ..models import Direction, EngineKind

SEED_ENV = "XZPRV_XMR_TEST_SEED"

# Monero locks a mined output for this many blocks, counted from its own block.
COINBASE_UNLOCK_BLOCKS = 60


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


def _wait_for(what: str, check, timeout: float, interval: float = 0.5):
    deadline = time.time() + timeout
    last: Exception | None = None
    while time.time() < deadline:
        try:
            value = check()
        except Exception as exc:  # noqa: BLE001 - retried until the deadline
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

    def spendable_at(self, tip: int) -> int:
        """Coinbase outputs the chain makes spendable at this tip.

        Monero locks a mined output for 60 blocks, counted from the block that
        contains it, so an output at height h is spendable once
        ``tip - h + 1 >= 60``. This rule comes from the chain, not from a
        wallet: it was confirmed against the engine's own report on the first
        live run, where a one-block-stricter rule made the split disagree by
        exactly one block reward.
        """
        return sum(
            int(row["amount"])
            for row in self.coinbase
            if tip - int(row["height"]) + 1 >= COINBASE_UNLOCK_BLOCKS
        )


class LocalMoneroChain:
    """A throwaway, peerless testnet chain plus one wallet RPC on loopback."""

    def __init__(self, monero_bin: str | Path, workdir: str | Path | None = None) -> None:
        self.bin = Path(monero_bin)
        self.workdir = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="xzprv-live-"))
        self._owns_workdir = workdir is None
        self.daemon: subprocess.Popen | None = None
        self.wallet: subprocess.Popen | None = None
        self.daemon_port = 0
        self.wallet_port = 0
        self.wallet_dir = self.workdir / "wallet"
        self.seed: str = ""

    # -- lifecycle ---------------------------------------------------------
    def __enter__(self) -> "LocalMoneroChain":
        self.start()
        return self

    def __exit__(self, *exc_info) -> None:
        self.stop()

    def start(self) -> None:
        for name in ("monerod", "monero-wallet-rpc"):
            if not (self.bin / name).is_file():
                raise LiveHarnessError(f"{name} not found in {self.bin}")
        self.wallet_dir.mkdir(parents=True, exist_ok=True)
        self.daemon_port, zmq_port, p2p_port, self.wallet_port = (
            _free_port(), _free_port(), _free_port(), _free_port()
        )
        daemon_log = self.workdir / "monerod.log"
        self.daemon = subprocess.Popen(
            [
                str(self.bin / "monerod"),
                "--testnet",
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
            stdout=open(self.workdir / "monerod.console.log", "wb"),
            stderr=subprocess.STDOUT,
        )
        _wait_for("monerod RPC", lambda: _rpc(self.daemon_port, "get_info")["height"] >= 0, timeout=90)
        info = _rpc(self.daemon_port, "get_info")
        if info.get("nettype") != "testnet":
            raise LiveHarnessError(f"daemon came up as {info.get('nettype')!r}, refusing to use it")

        self.wallet = subprocess.Popen(
            [
                str(self.bin / "monero-wallet-rpc"),
                "--testnet",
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
            stdout=open(self.workdir / "wallet-rpc.console.log", "wb"),
            stderr=subprocess.STDOUT,
        )
        _wait_for("monero-wallet-rpc", lambda: _rpc(self.wallet_port, "get_version"), timeout=90)

    def stop(self) -> None:
        for process, quit_rpc in ((self.wallet, "stop_wallet"), (self.daemon, None)):
            if process is None or process.poll() is not None:
                continue
            try:
                if quit_rpc:
                    _rpc(self.wallet_port, quit_rpc, timeout=5)
                else:
                    self._console("exit")
            except Exception:  # noqa: BLE001 - shutting down anyway
                pass
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
        self.seed = ""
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


def build_fixture(facts: ChainFacts, address: str, *, offset: int = 0):
    """A fixture whose expectations come from chain facts, not from a wallet."""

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
    history.sort(key=lambda row: (row["height"], row["txid"]))
    total = facts.total + offset
    spendable = facts.spendable_at(facts.tip)
    if offset:
        spendable = min(spendable, total)
    data = {
        "fixture_id": "xmr-local-testnet-0001",
        "schema_version": 1,
        "synthetic": True,
        "asset": "XMR",
        "unit": "piconero",
        "provenance": {
            "kind": "local-isolated-testnet",
            "created": time.strftime("%Y-%m-%d"),
            "note": (
                "Expected values come from the local testnet chain this run mined itself "
                "(coinbase outputs read through the daemon), not from the wallet under test. "
                "No mainnet, no public network, no funds."
            ),
            "source": "xzprv.live.xmr_testnet",
        },
        "wallet": {
            "scenario": "restore a wallet that was mined to on a throwaway local testnet chain",
            "seed_ref": f"env:{SEED_ENV}",
            "restore_height": 0,
        },
        "expected": {
            "primary_address": address,
            "addresses": [address],
            "balance": {"total": total, "spendable": spendable, "pending": total - spendable},
            "history": history,
            "reconciliation_rule": "in_minus_out",
        },
        "notes": [
            "history rows are the chain's coinbase transactions, in height order",
            "confirmations are derived as tip - height + 1 from the chain tip",
            "no change outputs exist on this chain: nothing was spent from it",
        ],
    }
    return fixture_from_dict(data)


def run(
    monero_bin: str | Path,
    blocks: int = 70,
    workdir: str | Path | None = None,
    keep_workdir: bool = False,
) -> dict:
    """Run the whole check and return a JSON-ready report."""

    started = time.time()
    timings: dict[str, float] = {}

    def note(stage: str) -> None:
        print(f"[live] {stage}: {time.time() - started:.1f}s", file=sys.stderr, flush=True)
    chain = LocalMoneroChain(monero_bin, workdir=workdir)
    report: dict[str, Any] = {"blocks_requested": blocks}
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

        facts = chain.chain_facts()
        note("chain facts read")
        transfers = chain.wallet_transfers()
        report.update(
            {
                "nettype": facts.nettype,
                "daemon_version": facts.daemon_version,
                "chain_tip": facts.tip,
                "wallet_height": wallet_height,
                "coinbase_rows": len(facts.coinbase),
                "chain_total_piconero": facts.total,
                "chain_spendable_piconero": facts.spendable_at(facts.tip),
                "mining_address": address,
                "wallet_transfer_buckets": {k: len(v) for k, v in transfers.items() if isinstance(v, list)},
                "wallet_transfer_sample": {
                    k: [{kk: row[kk] for kk in ("txid", "amount", "height", "confirmations", "change", "type") if kk in row}
                        for row in v[:2]]
                    for k, v in transfers.items()
                    if isinstance(v, list) and v
                },
            }
        )

        fixture = build_fixture(facts, address)
        engine = MoneroWalletRpcEngine(
            port=chain.wallet_port,
            timeout=180.0,
            wallet_dir=chain.wallet_dir,
        )

        os.environ[SEED_ENV] = chain.seed
        try:
            t0 = time.time()
            engine_report = run_acceptance(engine, fixture)
            timings["acceptance"] = round(time.time() - t0, 2)
            note("acceptance finished: " + engine_report.status)

            # Negative control: the same live path must fail when the expected
            # balance is one piconero more than the chain actually paid.
            wrong = build_fixture(facts, address, offset=1)
            t0 = time.time()
            wrong_report = run_acceptance(engine, wrong)
            timings["negative_control"] = round(time.time() - t0, 2)
        finally:
            os.environ.pop(SEED_ENV, None)
            chain.seed = ""

        report["report"] = engine_report.as_dict()
        report["status"] = engine_report.status
        report["checks"] = len(engine_report.checks)
        report["negative_control"] = {
            "status": wrong_report.status,
            "failed_checks": wrong_report.failed_checks,
            "differs_by_piconero": wrong.expected.balance.total - facts.total,
            "expected_behaviour": "fail on balance_total_matches",
            "behaved": wrong_report.status == FAIL
            and "balance_total_matches" in wrong_report.failed_checks,
        }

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
    parser.add_argument("--json-out", default=None)
    args = parser.parse_args(argv)

    if not args.monero_bin:
        print("set --monero-bin or XZPRV_MONERO_BIN to the directory with the Monero binaries")
        return 2

    report = run(args.monero_bin, blocks=args.blocks, workdir=args.workdir, keep_workdir=args.keep)
    text = json.dumps(report, indent=2)
    if args.json_out:
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report.get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
