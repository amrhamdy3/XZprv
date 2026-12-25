# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Run the sealed-claim restore check end to end and write down what happened.

This is a demonstration, not a proof, and the evidence file says so in its own
fields: the wallet is synthetic, the chain is a record of what a node would have
answered, no funds exist, and no node was contacted. What it shows is the shape
of the first milestone - a container that carries a statement of what the wallet
held, a restore, a chain, and a check that passes when they agree and fails, at
the check named for it, when any one of them disagrees.

    python3 scripts/restore_claim_demo.py --json-out evidence/restore-claim-demo.json
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TX1 = "1" * 64
TX2 = "2" * 64
TX3 = "3" * 64
BLOCK60 = "b" * 64
BLOCK70 = "c" * 64
ANCHOR_HASH = "a" * 64

WALLET_BYTES = b'{"format":"xzprv-wallet-export","version":1,"address":"SYNTH-WALLET-0001"}'


def claim_document() -> dict:
    return {
        "schema": "xzprv-restore-claim-v1",
        "network": "stagenet",
        "software": "xzprv 0.4.3 (synthetic demo)",
        "anchor": {"height": 75, "hash": ANCHOR_HASH},
        "sealed_at": "2026-12-24T21:00:00Z",
        "addresses": [
            {
                "index": 0,
                "address": "SYNTH-PRIMARY-0001",
                "outputs": [
                    {"txid": TX1, "index": 0, "height": 60, "amount_piconero": 500,
                     "amount_source": "visible-on-chain"}
                ],
            },
            {
                "index": 1,
                "address": "SYNTH-SUBADDRESS-0001-1",
                "outputs": [
                    {"txid": TX2, "index": 0, "height": 70, "amount_piconero": 300,
                     "amount_source": "wallet-decryption"}
                ],
            },
        ],
    }


def chain_document() -> dict:
    return {
        "network": "stagenet",
        "blocks": {
            "60": {"hash": BLOCK60, "txids": [TX1]},
            "70": {"hash": BLOCK70, "txids": [TX2]},
            "75": {"hash": ANCHOR_HASH, "txids": [TX3]},
        },
    }


def restored_document() -> dict:
    return {
        "network": "stagenet",
        "scanned_height": 75,
        "addresses": [
            {"index": 0, "address": "SYNTH-PRIMARY-0001", "balance_piconero": 500,
             "outputs": [{"txid": TX1, "index": 0, "height": 60, "amount_piconero": 500}]},
            {"index": 1, "address": "SYNTH-SUBADDRESS-0001-1", "balance_piconero": 300,
             "outputs": [{"txid": TX2, "index": 0, "height": 70, "amount_piconero": 300}]},
        ],
    }


def wrong_offset_restore() -> dict:
    """The quiet failure: the right words, the wrong offset, a different wallet."""

    return {
        "network": "stagenet",
        "scanned_height": 75,
        "addresses": [
            {"index": 0, "address": "SYNTH-PRIMARY-OTHER", "balance_piconero": 0},
            {"index": 1, "address": "SYNTH-SUBADDRESS-OTHER-1", "balance_piconero": 0},
        ],
    }


def restore_hiding_a_funded_address() -> dict:
    """A claim that lists one address while the restore shows money in another."""

    return {
        "network": "stagenet",
        "scanned_height": 75,
        "addresses": [
            {"index": 0, "address": "SYNTH-PRIMARY-0001", "balance_piconero": 500,
             "outputs": [{"txid": TX1, "index": 0, "height": 60, "amount_piconero": 500}]},
            {"index": 1, "address": "SYNTH-SUBADDRESS-0001-1", "balance_piconero": 300,
             "outputs": [{"txid": TX2, "index": 0, "height": 70, "amount_piconero": 300}]},
            {"index": 2, "address": "SYNTH-UNLISTED-0002", "balance_piconero": 7_000},
        ],
    }


# What each case must do for the demonstration to have demonstrated anything.
# The agreeing restore passes; every other case must fail, at the check named for
# it. A run that does not match this is a run that says nothing.
EXPECTED_CASES: dict[str, tuple[int, tuple[str, ...]]] = {
    "agreeing_restore": (0, ()),
    "tampered_container": (1, ("container_authenticates",)),
    "wrong_offset_restore": (
        1,
        ("addresses_recovered", "outputs_recovered", "restored_balances_match_claim"),
    ),
    "unlisted_balance": (1, ("no_unclaimed_balance",)),
    "container_without_claim": (1, ("claim_present",)),
}


def surprises(cases: dict) -> list[str]:
    """Every way this run did not do what the demonstration is supposed to show."""

    problems: list[str] = []
    for name, (expected_code, expected_failed) in EXPECTED_CASES.items():
        case = cases.get(name) or {}
        report = case.get("report") or {}
        if case.get("exit_code") != expected_code:
            problems.append(f"{name}: exited {case.get('exit_code')}, expected {expected_code}")
        failed = tuple(report.get("failed_checks") or ())
        if failed != expected_failed:
            problems.append(f"{name}: failed checks {failed}, expected {list(expected_failed)}")
    return problems


def run_cli(*args: str) -> tuple[int, dict | None]:
    completed = subprocess.run(
        [sys.executable, "-m", "xzprv", *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    payload = None
    if "--json" in args:
        try:
            payload = json.loads(completed.stdout)
        except json.JSONDecodeError:
            payload = None
    return completed.returncode, payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="demonstrate the sealed-claim restore check")
    parser.add_argument("--json-out", default=None, help="write the evidence here")
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        key = work / "backup.key"
        public = work / "backup.pub"
        wallet = work / "wallet.json"
        container = work / "wallet.xzprv"
        claim_file = work / "claim.json"
        opened = work / "wallet.recovered.json"
        opened_claim = work / "claim.out.json"
        chain_file = work / "chain.json"
        restored_file = work / "restored.json"

        wallet.write_bytes(WALLET_BYTES)
        claim_file.write_text(json.dumps(claim_document(), indent=2), encoding="utf-8")
        chain_file.write_text(json.dumps(chain_document(), indent=2), encoding="utf-8")
        restored_file.write_text(json.dumps(restored_document(), indent=2), encoding="utf-8")

        steps: dict[str, object] = {}
        steps["keygen"] = run_cli("backup", "keygen", "--out", str(key), "--public-out", str(public), "--json")[0]
        seal_code, seal_json = run_cli(
            "backup", "seal", "--to", str(public), "--in", str(wallet), "--out", str(container),
            "--kind", "backup", "--claim", str(claim_file), "--json",
        )
        steps["seal"] = seal_code
        open_code, open_json = run_cli(
            "backup", "open", "--key", str(key), "--in", str(container), "--out", str(opened),
            "--claim-out", str(opened_claim), "--json",
        )
        steps["open"] = open_code

        cases = {}
        pass_code, pass_json = run_cli(
            "backup", "restore-check", "--container", str(container), "--key", str(key),
            "--restored", str(restored_file), "--chain", str(chain_file), "--json",
        )
        cases["agreeing_restore"] = {"exit_code": pass_code, "report": pass_json}

        tampered = work / "wallet.tampered.xzprv"
        data = bytearray(container.read_bytes())
        data[-1] ^= 0x01
        tampered.write_bytes(bytes(data))
        code, payload = run_cli(
            "backup", "restore-check", "--container", str(tampered), "--key", str(key),
            "--restored", str(restored_file), "--chain", str(chain_file), "--json",
        )
        cases["tampered_container"] = {"exit_code": code, "report": payload}

        wrong = work / "restored.wrong-offset.json"
        wrong.write_text(json.dumps(wrong_offset_restore(), indent=2), encoding="utf-8")
        code, payload = run_cli(
            "backup", "restore-check", "--container", str(container), "--key", str(key),
            "--restored", str(wrong), "--chain", str(chain_file), "--json",
        )
        cases["wrong_offset_restore"] = {"exit_code": code, "report": payload}

        hidden = work / "restored.unlisted-balance.json"
        hidden.write_text(json.dumps(restore_hiding_a_funded_address(), indent=2), encoding="utf-8")
        code, payload = run_cli(
            "backup", "restore-check", "--container", str(container), "--key", str(key),
            "--restored", str(hidden), "--chain", str(chain_file), "--json",
        )
        cases["unlisted_balance"] = {"exit_code": code, "report": payload}

        no_claim = work / "wallet.no-claim.xzprv"
        run_cli(
            "backup", "seal", "--to", str(public), "--in", str(wallet), "--out", str(no_claim),
            "--kind", "backup", "--json",
        )
        code, payload = run_cli(
            "backup", "restore-check", "--container", str(no_claim), "--key", str(key),
            "--restored", str(restored_file), "--chain", str(chain_file), "--json",
        )
        cases["container_without_claim"] = {"exit_code": code, "report": payload}

        problems = surprises(cases)
        evidence = {
            "what": "the sealed restore claim, checked against a restore and a recorded chain",
            "verified": not problems,
            "surprises": problems,
            "synthetic": True,
            "funds": "none: every address and receipt here is made up",
            "chain": "a record of what a node would answer, not a node: no network was contacted",
            "node_contacted": False,
            "monero_binaries_used": False,
            "steps": steps,
            "container": {
                "format": (seal_json or {}).get("format"),
                "format_version": (seal_json or {}).get("format_version"),
                "container_bytes": (seal_json or {}).get("container_bytes"),
                "plaintext_bytes": (seal_json or {}).get("plaintext_bytes"),
            },
            "open": {
                "exit_code": open_code,
                "recovered_bytes": (open_json or {}).get("recovered_bytes"),
                "claim": {
                    key: (value if key != "claim_file" else (Path(value).name if value else None))
                    for key, value in ((open_json or {}).get("claim") or {}).items()
                } or None,
                "recovered_matches_the_sealed_file": opened.read_bytes() == WALLET_BYTES
                if opened.exists()
                else False,
            },
            "cases": cases,
            "claims": {
                "what_it_proves": [
                    "the container opens only under its key, and the claim inside it is the claim that was sealed",
                    "the restored wallet derives the claimed addresses and reports the claimed receipts",
                    "each claimed receipt's transaction sits in the block the chain shows at the claimed height",
                ],
                "what_it_does_not_prove": [
                    "when the container was sealed: the anchor proves which block the claim is about, not when it was written",
                    "an amount on a mature chain: amounts there are the wallet's decryption, and the report says so",
                    "that the wallet held nothing else, beyond the check that the restore reports no balance outside the claim",
                    "anything about a live node: the chain here is a record",
                ],
            },
        }

        text = json.dumps(evidence, indent=2)
        if args.json_out:
            Path(args.json_out).write_text(text, encoding="utf-8")
        print(text)
        if problems:
            # The evidence is written either way, so a failed run leaves behind
            # what actually happened; the exit code is what says it failed.
            for problem in problems:
                print(f"this run did not demonstrate what it says it does: {problem}", file=sys.stderr)
            return 1
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
