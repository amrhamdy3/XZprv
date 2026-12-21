#!/usr/bin/env python3
# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Does this engine read a polyseed at all?

The restore matrix records what the pinned release does with a 16-word phrase:
v0.18.5.5 answers "Electrum-style word list failed verification". An engine built
from master is expected to answer differently, and this probe is the smallest
check that says which one you have. It is deliberately not a restore check: a
polyseed restore has to be compared against a chain a wallet was paid on, which
is a bigger run.

    XZPRV_MONERO_BIN=/path/to/build/bin python3 scripts/polyseed_engine_probe.py

Exit 0 means the engine parsed the phrase (a wallet file was created, or the
error is not about the word list). Exit 1 means it still refuses a polyseed.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

# tevador/polyseed tests/tests.c g_phrase_en1: a published test vector, not a wallet.
PHRASE = (
    "raven tail swear infant grief assist regular lamp "
    "duck valid someone little harsh puppy airport language"
)


def free_port() -> int:
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def rpc(port: int, method: str, params: dict | None = None, timeout: float = 60.0) -> dict:
    body = json.dumps({"jsonrpc": "2.0", "id": "0", "method": method, "params": params or {}}).encode()
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/json_rpc", data=body, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def wait_for(what: str, check, timeout: float = 90.0):
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        try:
            if check():
                return
        except Exception as exc:  # not up yet
            last = str(exc)
        time.sleep(1)
    raise SystemExit(f"{what} never came up ({last})")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="does this monero build read a polyseed?")
    parser.add_argument("--monero-bin", default=os.environ.get("XZPRV_MONERO_BIN", ""))
    parser.add_argument("--json-out", default="")
    args = parser.parse_args(argv)
    binary = Path(args.monero_bin)
    if not (binary / "monerod").is_file() or not (binary / "monero-wallet-rpc").is_file():
        print("point --monero-bin at a directory holding monerod and monero-wallet-rpc")
        return 2
    workdir = Path("/tmp/xzprv-polyseed-probe")
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / "wallet").mkdir(exist_ok=True)
    daemon_port, wallet_port = free_port(), free_port()
    daemon = subprocess.Popen(
        [str(binary / "monerod"), "--stagenet", "--offline", "--data-dir", str(workdir / "chain"),
         "--rpc-bind-port", str(daemon_port), "--p2p-bind-port", str(free_port()), "--no-igd",
         "--hide-my-port", "--log-level", "1", "--non-interactive",
         "--rpc-bind-ip", "127.0.0.1", "--p2p-bind-ip", "127.0.0.1"],
        stdout=open(workdir / "monerod.log", "wb"), stderr=subprocess.STDOUT,
    )
    wallet = None
    try:
        wait_for("monerod", lambda: rpc(daemon_port, "get_info")["result"]["height"] >= 0)
        wallet = subprocess.Popen(
            [str(binary / "monero-wallet-rpc"), "--stagenet", "--rpc-bind-port", str(wallet_port),
             "--daemon-address", f"127.0.0.1:{daemon_port}", "--trusted-daemon",
             "--wallet-dir", str(workdir / "wallet"), "--disable-rpc-login",
             "--log-level", "1", "--non-interactive"],
            stdout=open(workdir / "wallet.log", "wb"), stderr=subprocess.STDOUT,
        )
        wait_for("monero-wallet-rpc", lambda: rpc(wallet_port, "get_version"))
        error = ""
        address = ""
        payload = rpc(wallet_port, "restore_deterministic_wallet",
                      {"filename": "probe", "password": "", "seed": PHRASE,
                       "restore_height": 1, "language": "English"}, timeout=180)
        if payload.get("error"):
            error = json.dumps(payload["error"])
        else:
            address = str(rpc(wallet_port, "get_address")["result"]["address"])
        reads_polyseed = bool(address) or ("word list" not in error.lower())
        report = {
            "engine": str(binary),
            "reads_polyseed": reads_polyseed,
            "address": address,
            "error": error[:600],
        }
        text = json.dumps(report, indent=2)
        if args.json_out:
            Path(args.json_out).write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0 if reads_polyseed else 1
    finally:
        for process, method in ((wallet, "stop_wallet"), (daemon, None)):
            if process is None or process.poll() is not None:
                continue
            try:
                if method:
                    rpc(wallet_port, method, timeout=3)
                else:
                    process.terminate()
            except Exception:
                pass
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()


if __name__ == "__main__":
    raise SystemExit(main())
