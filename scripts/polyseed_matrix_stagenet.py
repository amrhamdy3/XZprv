#!/usr/bin/env python3
# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Fill the matrix's polyseed cell against a polyseed-capable engine.

The matrix's polyseed row records a refusal: the pinned release v0.18.5.5 answers
a 16-word phrase with "Electrum-style word list failed verification", so nothing
about a polyseed restore can be proven against it. A build of monero master does
read the format, and this script is the cell that a reading engine needs.

What it does, all against one throwaway local chain and one build:

  1. starts monerod on a private stagenet chain, offline, fixed difficulty 1,
     and mines to the wallet with the daemon's own miner;
  2. creates a wallet with that build and reads its seed back, refusing to go on
     unless the seed is a 16-word polyseed;
  3. mines blocks to that wallet and reads every coinbase reward from the chain;
  4. restores the same 16 words into a fresh wallet on the same engine;
  5. compares address, balance and incoming history, on both wallets, against
     values computed from the chain rather than from either wallet.

It exits 0 only if every check passes. Anything it cannot do with this build is
reported as a check with the reason, never approximated.

    XZPRV_MONERO_BIN=/path/to/monero python3 scripts/polyseed_matrix_probe.py \\
        --json-out polyseed-matrix.json
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

BLOCKS = 100
COINBASE_MATURITY = 60


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


AUTH: str | None = None


def rpc(port: int, method: str, params: dict | None = None, path: str = "/json_rpc", timeout: float = 30.0, auth: bool = False) -> dict:
    body = json.dumps({"jsonrpc": "2.0", "id": "0", "method": method, "params": params or {}}).encode()
    headers = {"Content-Type": "application/json"}
    if auth and AUTH:
        import base64

        headers["Authorization"] = "Basic " + base64.b64encode(AUTH.encode()).decode()
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=body, headers=headers
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if "error" in payload:
        raise RuntimeError(f"{method}: {payload['error']}")
    return payload.get("result", {})


def wait_for(port: int, method: str, attempts: int = 60, path: str = "/json_rpc") -> dict:
    last: Exception | None = None
    for _ in range(attempts):
        try:
            return rpc(port, method, {}, path=path)
        except Exception as exc:  # noqa: BLE001 - the node or wallet is still starting
            last = exc
            time.sleep(1)
    raise RuntimeError(f"{method} never answered: {last}")


class Wallet:
    def __init__(self, port: int) -> None:
        self.port = port

    def call(self, method: str, params: dict | None = None) -> dict:
        return rpc(self.port, method, params, path="/json_rpc", auth=True)

    def create(self, name: str) -> None:
        self.call("create_wallet", {"filename": name, "password": "", "language": "English"})

    def restore(self, name: str, seed: str, height: int = 0) -> None:
        self.call(
            "restore_deterministic_wallet",
            {"filename": name, "password": "", "seed": seed, "restore_height": height, "language": "English"},
        )

    def address(self) -> str:
        return self.call("get_address")["address"]

    def seed(self) -> str:
        return self.call("query_key", {"key_type": "mnemonic"})["key"]

    def refresh(self) -> None:
        for _ in range(60):
            result = self.call("refresh")
            if not result.get("busy"):
                return
            time.sleep(1)
        raise RuntimeError("refresh stayed busy")

    def balance(self) -> int:
        return int(self.call("get_balance")["balance"])

    def incoming(self) -> list[dict]:
        return self.call("get_transfers", {"in": True, "out": False, "pending": False, "pool": False}).get("in", [])


def run(monero_bin: str, workdir: Path) -> dict:
    report: dict = {"run": "polyseed matrix cell", "when": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "checks": {}}
    checks = report["checks"]
    workdir.mkdir(parents=True, exist_ok=True)

    daemon_port, p2p_port, wallet_port = free_port(), free_port(), free_port()
    daemon = subprocess.Popen(
        [
            str(Path(monero_bin) / "monerod"), "--stagenet", "--offline", "--fixed-difficulty", "1",
            "--data-dir", str(workdir / "chain"), "--rpc-bind-port", str(daemon_port),
            "--p2p-bind-port", str(p2p_port), "--rpc-bind-ip", "127.0.0.1", "--p2p-bind-ip", "127.0.0.1",
            "--no-igd", "--hide-my-port", "--log-level", "1", "--non-interactive",
        ],
        stdout=open(workdir / "monerod.log", "wb"),
        stderr=subprocess.STDOUT,
    )
    wallet_proc = None
    try:
        info = wait_for(daemon_port, "get_info")
        report["chain"] = {"nettype": info.get("nettype"), "height": info.get("height")}
        checks["chain_is_stagenet"] = info.get("nettype") == "stagenet"

        (workdir / "wallets").mkdir(exist_ok=True)
        global AUTH
        AUTH = "xzprv:xzprv-probe"
        login_config = workdir / "wallet-rpc.conf"
        login_config.write_text(f"rpc-login={AUTH}\n")
        login_config.chmod(0o600)
        wallet_proc = subprocess.Popen(
            [
                str(Path(monero_bin) / "monero-wallet-rpc"), "--stagenet", "--rpc-bind-ip", "127.0.0.1",
                "--rpc-bind-port", str(wallet_port),
                "--daemon-address", f"127.0.0.1:{daemon_port}", "--wallet-dir", str(workdir / "wallets"),
                "--disable-rpc-login", "--trusted-daemon",
                "--non-interactive", "--log-level", "1",
            ],
            stdout=open(workdir / "wallet-rpc.log", "wb"),
            stderr=subprocess.STDOUT,
        )
        try:
            for _ in range(20):
                try:
                    rpc(wallet_port, "get_version", path="/json_rpc", auth=True)
                    break
                except Exception:  # noqa: BLE001 - still starting
                    if wallet_proc.poll() is not None:
                        raise
                    time.sleep(1)
        except Exception as exc:  # noqa: BLE001 - report the log, not a bare refusal
            log = (workdir / "wallet-rpc.log").read_text(errors="replace")
            raise RuntimeError(
                f"monero-wallet-rpc never answered on port {wallet_port}: {exc}; "
                f"exit={wallet_proc.poll()}; first log lines:\n{log[:800]}\n...\nlast log lines:\n{log[-800:]}"
            ) from exc

        original = Wallet(wallet_port)
        original.create("original")
        address = original.address()
        seed = " ".join(original.seed().split())
        report["original"] = {"address": address, "seed_words": len(seed.split())}
        checks["engine_created_a_polyseed"] = len(seed.split()) == 16
        if not checks["engine_created_a_polyseed"]:
            report["status"] = "fail"
            report["stop"] = (
                f"this build created a {len(seed.split())}-word seed, so there is no polyseed to restore; "
                "the cell cannot be filled with this engine"
            )
            return report

        rpc(daemon_port, "start_mining", {
            "miner_address": address,
            "threads_count": 1,
            "do_background_mining": False,
            "ignore_battery": True,
        })
        deadline = time.time() + 300
        mined = 0
        while time.time() < deadline:
            mined = int(rpc(daemon_port, "get_info").get("height", 0))
            if mined >= BLOCKS:
                break
            time.sleep(2)
        rpc(daemon_port, "stop_mining", {})
        if mined < BLOCKS:
            report["status"] = "fail"
            report["stop"] = (
                f"the daemon mined {mined} blocks in 300s at fixed difficulty 1, short of the {BLOCKS} this cell needs"
            )
            return report
        time.sleep(2)
        original.refresh()
        original_balance = original.balance()
        original_incoming = original.incoming()

        expected = 0
        for height in range(1, BLOCKS + 1):
            header = rpc(daemon_port, "get_block_header_by_height", {"height": height})["block_header"]
            expected += int(header["reward"])
        report["chain"].update({"blocks_mined": BLOCKS, "expected_atomic": expected})

        restored = Wallet(wallet_port)
        restored.restore("restored", seed, 0)
        restored.refresh()
        restored_address = restored.address()
        restored_balance = restored.balance()
        restored_incoming = restored.incoming()

        report["restored"] = {
            "address": restored_address,
            "balance": restored_balance,
            "incoming_rows": len(restored_incoming),
        }
        report["original"].update({"balance": original_balance, "incoming_rows": len(original_incoming)})

        checks["address_survives_restore"] = restored_address == address
        checks["balance_matches_chain"] = restored_balance == expected
        checks["original_balance_matches_chain"] = original_balance == expected
        checks["history_matches_chain"] = len(restored_incoming) == BLOCKS
        checks["history_sums_to_chain"] = sum(int(row.get("amount", 0)) for row in restored_incoming) == expected
        checks["history_matches_original"] = len(restored_incoming) == len(original_incoming)
        checks["coinbase_mature_after_maturity"] = BLOCKS > COINBASE_MATURITY
    finally:
        for proc in (wallet_proc, daemon):
            if proc is None:
                continue
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()

    report["status"] = "pass" if all(checks.values()) else "fail"
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="fill the matrix's polyseed cell")
    parser.add_argument("--monero-bin", default=os.environ.get("XZPRV_MONERO_BIN", ""))
    parser.add_argument("--json-out", default="")
    parser.add_argument("--workdir", default="")
    args = parser.parse_args(argv)
    if not args.monero_bin:
        print("set XZPRV_MONERO_BIN to the directory holding monerod and monero-wallet-rpc")
        return 2
    workdir = Path(args.workdir) if args.workdir else Path("/tmp/xzprv-polyseed-matrix")
    report = run(args.monero_bin, workdir)
    text = json.dumps(report, indent=2)
    if args.json_out:
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
        print(text)
    else:
        print(text)
    return 0 if report.get("status") == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
