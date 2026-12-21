#!/usr/bin/env python3
# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Derive one legacy seed twice, in two implementations that share no code.

The matrix compares one engine against the chain. That cannot catch a defect the
engine and its own command-line tool share, and the offset pair showed exactly
that: monero-wallet-cli and monero-wallet-rpc are one codebase, so their
agreement is not independence.

This script derives the same 25 words twice: once through monero-wallet-rpc, the
engine this build pins, and once through monero-python, which decodes the
mnemonic, derives the keys, and encodes the address with its own keccak and
base58 code. The offset is applied the way Monero's `decrypt_key` does it,
`sc_sub(spend_key, cn_slow_hash(passphrase))`, using pycryptonight for the hash
and monero-python for everything after it.

It is a one-off, not a CI job: it needs the official Monero binaries, the
`monero` and `pycryptonight` packages, and a seed that nobody has funded.

    XZPRV_MONERO_BIN=/path/to/monero python3 scripts/two_wallet_check.py \\
        --seed-stdin --offset 'a throwaway offset' --json-out evidence/two-wallet-legacy.json

The report carries the seed and the offset as SHA-256 fingerprints, never as
text.
"""

from __future__ import annotations

import argparse
import binascii
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from monero.seed import Seed  # noqa: E402  (a third-party implementation on purpose)
import pycryptonight  # noqa: E402

from xzprv import walletd  # noqa: E402
from xzprv.networks import Network  # noqa: E402

# The order of the ed25519 group, so the offset subtraction reduces like sc_sub.
GROUP_ORDER = 2**252 + 27742317777372353535851937790883648493


def fingerprint(text: str) -> str:
    return hashlib.sha256(b"xzprv matrix fingerprint" + text.encode("utf-8")).hexdigest()[:16]


def daemon_height(port: int, timeout: float = 5.0) -> dict:
    body = json.dumps({"jsonrpc": "2.0", "id": "0", "method": "get_info"}).encode()
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/json_rpc", data=body, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))["result"]


def free_port() -> int:
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def run(monero_bin: str, seed_phrase: str, offset: str, workdir: Path) -> dict:
    report: dict = {
        "run": "two-wallet comparison, legacy 25-word seed",
        "when": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "independent": {
            "implementation": (
                "monero-python (mnemonic, keys, base58 address) with pycryptonight for the offset hash"
            ),
            "seed_fingerprint": fingerprint(seed_phrase),
            "offset_fingerprint": fingerprint(offset),
        },
        "engine": {"wallet_rpc": "the pinned release", "seed_fingerprint": fingerprint(seed_phrase)},
    }

    seed = Seed(seed_phrase)
    spend = bytes.fromhex(seed.secret_spend_key())
    offset_hash = pycryptonight.cn_slow_hash(offset.encode("utf-8"), 0)
    difference = (
        int.from_bytes(spend, "little") - int.from_bytes(offset_hash, "little")
    ) % GROUP_ORDER
    offset_spend = difference.to_bytes(32, "little")
    report["independent"]["plain_address"] = str(seed.public_address())
    report["independent"]["offset_address"] = str(
        Seed(binascii.hexlify(offset_spend).decode()).public_address()
    )

    port = free_port()
    daemon = subprocess.Popen(
        [
            str(Path(monero_bin) / "monerod"), "--offline",
            "--data-dir", str(workdir / "chain"),
            "--rpc-bind-port", str(port), "--p2p-bind-port", str(free_port()),
            "--no-igd", "--hide-my-port", "--log-level", "1", "--non-interactive",
            "--rpc-bind-ip", "127.0.0.1", "--p2p-bind-ip", "127.0.0.1",
        ],
        stdout=open(workdir / "monerod.log", "wb"),
        stderr=subprocess.STDOUT,
    )
    try:
        info: dict = {}
        for _ in range(30):
            try:
                info = daemon_height(port)
                break
            except Exception:
                time.sleep(1)
        report["engine"].update(
            {"daemon_height": info.get("height"), "nettype": info.get("nettype")}
        )
        wallets = workdir / "wallets"
        wallets.mkdir(parents=True, exist_ok=True)
        spec = walletd.WalletSpec(
            network=Network.MAINNET,
            wallet_dir=wallets,
            wallet_name="w",
            daemon_address=f"127.0.0.1:{port}",
            monero_bin=monero_bin,
            log_dir=wallets / "logs",
            opt_in_mainnet=True,
        )
        with walletd.WalletDaemon(spec) as engine:
            engine.restore_wallet("plain", seed_phrase, 0, "")
            report["engine"]["plain_address"] = engine.address()
            engine.close()
            engine.restore_wallet("offset", seed_phrase, 0, "", seed_offset=offset)
            report["engine"]["offset_address"] = engine.address()
            engine.close()
    finally:
        daemon.terminate()
        try:
            daemon.wait(timeout=10)
        except subprocess.TimeoutExpired:
            daemon.kill()

    report["checks"] = {
        "plain_agrees": report["independent"]["plain_address"] == report["engine"]["plain_address"],
        "offset_agrees": report["independent"]["offset_address"] == report["engine"]["offset_address"],
        "offset_changes_the_wallet": (
            report["engine"]["plain_address"] != report["engine"]["offset_address"]
        ),
    }
    report["status"] = "pass" if all(report["checks"].values()) else "fail"
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="derive one legacy seed in two implementations")
    parser.add_argument("--monero-bin", default=os.environ.get("XZPRV_MONERO_BIN", ""))
    parser.add_argument("--seed-stdin", action="store_true", help="read the 25 words from stdin")
    parser.add_argument("--seed-file", default="", help="read the 25 words from this file")
    parser.add_argument("--offset", default="", help="the seed offset, if the wallet had one")
    parser.add_argument("--json-out", default="")
    parser.add_argument("--workdir", default="")
    args = parser.parse_args(argv)
    if not args.monero_bin:
        print("set XZPRV_MONERO_BIN to the directory holding monerod and monero-wallet-rpc")
        return 2
    if args.seed_file:
        phrase = Path(args.seed_file).read_text(encoding="utf-8")
    else:
        phrase = sys.stdin.read() if args.seed_stdin else ""
    phrase = " ".join(phrase.split())
    if len(phrase.split()) != 25:
        print("this check needs a legacy 25-word seed")
        return 2
    workdir = Path(args.workdir) if args.workdir else Path("/tmp/xzprv-two-wallet")
    workdir.mkdir(parents=True, exist_ok=True)
    report = run(args.monero_bin, phrase, args.offset, workdir)
    text = json.dumps(report, indent=2)
    if args.json_out:
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
        print(f"written to {args.json_out}")
    else:
        print(text)
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
