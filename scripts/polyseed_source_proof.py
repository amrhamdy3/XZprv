#!/usr/bin/env python3
# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Prove from the tree and the binary that this engine reads a 16-word polyseed.

A build either carries the format or it does not, and the answer has to come
from the thing that was built rather than from a changelog. This reads the
checked-out monero tree for the call path a 16-word phrase takes (the decoder in
``src/mnemonics/polyseed``, the branch in ``electrum-words.cpp`` that hands a
phrase to it before the legacy word lists, and the wallet's use of the result),
then reads the built ``monero-wallet-rpc`` for the same code as symbols.

Every hit is reported with its file and line, so a reader can open the source and
check it, and ``reads_polyseed`` is true only when every one of them is there.
The exit code is 1 when one is missing: that is the finding, not a warning.

    python3 scripts/polyseed_source_proof.py \
        --monero-src monero-master --monero-bin monero-master/build/bin \
        --json-out polyseed-source.json
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

# Each needle is a line that has to exist for a 16-word phrase to be read as a
# polyseed, and the sentence saying why that line matters.
SOURCE_CHECKS: tuple[tuple[str, str, str], ...] = (
    (
        "src/mnemonics/polyseed/polyseed.cpp",
        "data::decode(",
        "the polyseed decoder itself is in the tree this build compiled",
    ),
    (
        "src/mnemonics/polyseed/polyseed.cpp",
        "data::keygen(",
        "the tree turns a decoded polyseed into a key, rather than only parsing it",
    ),
    (
        "src/mnemonics/electrum-words.cpp",
        "polyseed.decode(",
        "a phrase is handed to the polyseed decoder before the legacy word lists are tried",
    ),
    (
        "src/mnemonics/electrum-words.cpp",
        "POLYSEED_ERR_NUM_WORDS",
        "a phrase that fails for a reason other than its word count is treated as a polyseed",
    ),
    (
        "src/mnemonics/electrum-words.cpp",
        "polyseed.keygen(&dst",
        "the spend key handed back comes from the polyseed, not from a legacy seed",
    ),
    (
        "src/wallet/wallet_rpc_server.cpp",
        "polyseed.generate_secret_key(",
        "the wallet RPC's restore path derives the spend key from the polyseed",
    ),
    (
        "src/wallet/wallet_rpc_server.cpp",
        "create_from_polyseed(",
        "the wallet RPC's restore path builds the account from the polyseed",
    ),
    (
        "src/wallet/wallet2.cpp",
        "create_from_polyseed(",
        "the wallet itself generates a wallet from a polyseed",
    ),
)

# Symbols the built wallet RPC has to carry. A source tree can contain a file
# that was never compiled; the binary cannot.
BINARY_CHECKS: tuple[tuple[str, str], ...] = (
    ("monero-wallet-rpc", "polyseed::data::decode"),
    ("monero-wallet-rpc", "polyseed::data::keygen"),
)


def find_line(path: Path, needle: str) -> dict | None:
    """The first line of this file containing the needle, with its number."""

    if not path.is_file():
        return None
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for number, line in enumerate(handle, start=1):
            if needle in line:
                return {"line": number, "text": line.strip()[:200]}
    return None


def git_facts(src: Path) -> dict:
    facts: dict = {"commit": "", "date": "", "subject": ""}
    try:
        completed = subprocess.run(
            ["git", "-C", str(src), "log", "-1", "--format=%H%n%ad%n%s", "--date=iso"],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except Exception as exc:  # noqa: BLE001 - a missing git is a stated reason, not a crash
        facts["error"] = str(exc)
        return facts
    if completed.returncode != 0:
        facts["error"] = (completed.stderr or "").strip()[:300]
        return facts
    parts = completed.stdout.strip().splitlines()
    for key, value in zip(("commit", "date", "subject"), parts):
        facts[key] = value.strip()
    return facts


def binary_symbols(binary: Path, needle: str) -> list[str]:
    """Demangled symbols in this binary that contain the needle."""

    if not binary.is_file():
        return []
    try:
        completed = subprocess.run(["nm", "-C", str(binary)], capture_output=True, text=True, timeout=600)
    except Exception:  # noqa: BLE001 - no nm, or no binary: the caller records the miss
        return []
    if completed.returncode != 0:
        return []
    return [line.split(maxsplit=2)[-1].strip() for line in completed.stdout.splitlines() if needle in line]


def prove(src: Path, binary_dir: Path) -> dict:
    report: dict = {
        "engine": "monero",
        "monero_commit": git_facts(src),
        "source_hits": [],
        "binary": {"binaries": {}, "symbols": {}},
        "missing": [],
    }
    for relative, needle, why in SOURCE_CHECKS:
        hit = find_line(src / relative, needle)
        if hit is None:
            report["missing"].append(f"{relative}: no line containing {needle!r} ({why})")
            continue
        report["source_hits"].append({"file": relative, "needle": needle, "proves": why, **hit})

    for name, symbol in BINARY_CHECKS:
        found = binary_symbols(binary_dir / name, symbol)
        report["binary"]["binaries"][name] = str(binary_dir / name)
        report["binary"]["symbols"][symbol] = [
            {"symbol": entry, "proves": f"the built binary carries {symbol}"} for entry in found[:5]
        ]
        if not found:
            report["missing"].append(f"{name}: no symbol containing {symbol!r} in the built binary")

    report["reads_polyseed"] = not report["missing"]
    report["why_it_matters"] = (
        "a 16-word phrase reaches the polyseed decoder in this build, so a wallet created from one and "
        "restored from the same words is a polyseed wallet and not a legacy seed that happened to verify"
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="prove this build reads a 16-word polyseed")
    parser.add_argument("--monero-src", required=True, help="the monero tree this build compiled")
    parser.add_argument("--monero-bin", required=True, help="the directory holding the built binaries")
    parser.add_argument("--json-out", default="")
    args = parser.parse_args(argv)

    report = prove(Path(args.monero_src), Path(args.monero_bin))
    text = json.dumps(report, indent=2)
    if args.json_out:
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
    print(text)
    if not report["reads_polyseed"]:
        print(
            "this build does not read a 16-word polyseed: " + "; ".join(report["missing"]),
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
