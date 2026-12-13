"""Subaddress recovery on the same isolated RingCT chain.

The gap this closes
-------------------

Every earlier run in this project used one address per wallet, so the recovery
check could only compare a primary address and a total. A wallet that receives
to subaddresses has to come back from its seed with the same subaddress set and
the same balance behind each of them, and that is a different question.

What this run does, on the local ``monerod --regtest --offline`` chain (nettype
``fakechain``, no peers, no route off the machine):

1. mines to a decoy wallet (RingCT rings need foreign decoys) and then to the
   wallet under test;
2. creates two subaddresses with labels, and spends into the **first** one, so
   the money sits on a derived address rather than the primary one;
3. reads the wallet's own view: the subaddress set, the balance behind each
   subaddress, and the total;
4. restores the same seed into a fresh wallet file and reads the same view
   back;
5. compares the two views: address set, per-subaddress balance, total, and
   which subaddress the payment actually landed on;
6. runs two negative controls that must fail: an expectation one piconero too
   high on the funded subaddress, and an expectation that the payment landed on
   the second subaddress instead of the first.

What it proves, and what it does not
------------------------------------

It proves the official wallet engine derives the same subaddress set from the
seed and attributes the same balance to each one. It does not prove that
subaddress **labels** survive a restore: labels are wallet-file metadata, not
part of the seed, so a restored wallet has the same addresses with no labels.
The run checks that too and reports it rather than papering over it.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from ..acceptance import FAIL, PASS, run_acceptance
from ..engines.xmr_rpc import MoneroWalletRpcEngine
from ..errors import XzprvError
from ..live.xmr_ringct import (
    SEED_ENV,
    RingCtChain,
    RingCtHarnessError,
    _rpc,
    build_fixture,
)

# How much is sent into the funded subaddress, in piconero (5 XMR).
SUBADDRESS_AMOUNT = 5 * 10**12


def wallet_view(chain: RingCtChain) -> dict:
    """The wallet's own picture of its addresses and the balance behind each."""

    raw = _rpc(chain.wallet_port, "get_balance", {"account_index": 0}, timeout=60)
    per_address = {}
    addresses = {}
    for row in raw.get("per_subaddress") or []:
        index = int(row.get("address_index", 0))
        per_address[index] = int(row.get("balance", 0))
        addresses[index] = str(row.get("address", ""))
    primary = str(_rpc(chain.wallet_port, "get_address").get("address", ""))
    return {
        "primary": primary,
        "addresses": addresses,
        "balances": per_address,
        "total": int(raw.get("balance", 0)),
        "unlocked": int(raw.get("unlocked_balance", 0)),
    }


def incoming_by_subaddress(chain: RingCtChain) -> dict[int, int]:
    """How many incoming transfers the wallet records per subaddress."""

    raw = _rpc(
        chain.wallet_port,
        "get_transfers",
        {"in": True, "pending": False, "failed": False, "pool": False},
        timeout=60,
    )
    counts: dict[int, int] = {}
    for row in raw.get("in") or []:
        subaddr = row.get("subaddr_index") or {}
        index = int(subaddr.get("minor", 0))
        counts[index] = counts.get(index, 0) + 1
    return counts


def compare_views(
    before: dict,
    after: dict,
    *,
    funded_index: int = 1,
    offset: int = 0,
    payment_index: int | None = None,
) -> dict[str, bool]:
    """Compare two wallet views. The negative controls run through here too."""

    expected_payment_index = funded_index if payment_index is None else payment_index
    before_addresses = {int(k): v for k, v in before["addresses"].items()}
    after_addresses = {int(k): v for k, v in after["addresses"].items()}
    expected_balances = {int(k): int(v) for k, v in before["balances"].items()}
    expected_balances[funded_index] = expected_balances.get(funded_index, 0) + offset
    got_balances = {int(k): int(v) for k, v in after["balances"].items()}

    return {
        "primary_address_matches": before["primary"] == after["primary"],
        "subaddress_set_matches": before_addresses == after_addresses,
        "subaddress_count_matches": len(before_addresses) == len(after_addresses),
        "per_subaddress_balances_match": expected_balances == got_balances,
        "funded_subaddress_holds_the_payment": got_balances.get(funded_index, 0) > 0,
        "total_matches": before["total"] + offset == after["total"],
        "payment_is_on_the_expected_subaddress": (
            got_balances.get(expected_payment_index, 0) > 0
            and got_balances.get(funded_index, 0) > 0
            if expected_payment_index == funded_index
            else got_balances.get(expected_payment_index, 0) > 0
        ),
    }


def run(
    monero_bin: str | Path,
    blocks: int = 70,
    decoy_blocks: int = 40,
    blocks_after_spend: int = 14,
    amount: int = SUBADDRESS_AMOUNT,
    workdir: str | Path | None = None,
    keep_workdir: bool = False,
) -> dict:
    """Run the subaddress check and return a JSON-ready report."""

    started = time.time()
    timings: dict[str, float] = {}

    def note(stage: str) -> None:
        print(f"[subaddr] {stage}: {time.time() - started:.1f}s", file=sys.stderr, flush=True)

    chain = RingCtChain(monero_bin, workdir=workdir)
    report: dict[str, Any] = {"amount_piconero": amount}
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
            "daemon_version": str(_rpc(chain.daemon_port, "get_info").get("version", "")),
        }

        t0 = time.time()
        decoy_address = chain.create_wallet("decoy")
        chain.mine(decoy_address, decoy_blocks)
        address = chain.create_wallet("miner")
        chain.seed = chain.seed_phrase()
        first_height = chain.tip() + 1
        chain.mine(address, blocks)
        tip = chain.tip()
        timings["mine"] = round(time.time() - t0, 2)
        note(f"mined to tip {tip}")

        t0 = time.time()
        created = []
        for label in ("invoice-1", "invoice-2"):
            row = _rpc(chain.wallet_port, "create_address", {"account_index": 0, "label": label})
            created.append({"label": label, "address": str(row["address"]), "index": int(row["address_index"])})
        report["created_subaddresses"] = created
        funded = created[0]["index"]

        # The payment comes from the decoy wallet, not from the wallet under
        # test: paying yourself is a self-spend, and the point here is an
        # ordinary external receipt landing on a derived address.
        chain.open_wallet("decoy")
        transfer = chain.transfer(created[0]["address"], amount)
        txid = str(transfer.get("tx_hash", ""))
        chain.open_wallet("miner")
        chain.mine(address, blocks_after_spend)
        chain.refresh()
        timings["spend_to_subaddress"] = round(time.time() - t0, 2)
        note(f"decoy wallet paid into subaddress {funded}")

        tip_after = chain.tip()
        emission = chain.emission(list(range(first_height, tip_after + 1)))
        tx = chain.tx_facts(txid)
        before = wallet_view(chain)
        before_incoming = incoming_by_subaddress(chain)
        report["wallet_before_restore"] = before
        report["incoming_before_restore"] = before_incoming
        report["spend"] = tx.as_dict()
        report["spend"]["txid"] = txid
        report["emission"] = {"blocks": len(emission.heights), "total_piconero": emission.total}
        report["payment"] = {"txid": txid, "height": tx.height, "amount_piconero": amount, "fee_piconero": tx.fee}
        report["labels_before_restore"] = [row["label"] for row in created]

        t0 = time.time()
        restored_address = chain.restore_wallet("restored", chain.seed)
        after = wallet_view(chain)
        after_incoming = incoming_by_subaddress(chain)
        timings["restore"] = round(time.time() - t0, 2)
        note("restored from seed")
        report["restored_primary_address"] = restored_address
        report["wallet_after_restore"] = after
        report["incoming_after_restore"] = after_incoming

        report["checks"] = compare_views(before, after, funded_index=funded)
        report["checks"]["incoming_transfers_landed_on_the_funded_subaddress"] = (
            before_incoming == after_incoming and after_incoming.get(funded, 0) >= 1
        )
        report["checks"]["funded_subaddress_is_not_the_primary_one"] = created[0]["address"] != address

        # Labels are wallet-file metadata, not part of the seed. Report what the
        # restore actually shows instead of assuming it kept them.
        report["labels_after_restore"] = sorted(
            str(row.get("label", "")) for row in (_rpc(chain.wallet_port, "get_address", {"account_index": 0}).get("addresses") or [])
            if isinstance(row, dict)
        )

        wrong_amount = compare_views(before, after, funded_index=funded, offset=1)
        wrong_index = compare_views(before, after, funded_index=funded, payment_index=funded + 1)
        report["negative_control"] = {
            "one_piconero_too_high": {
                "failed": [name for name, ok in wrong_amount.items() if not ok],
                "behaved": not all(wrong_amount.values()),
            },
            "payment_expected_on_the_wrong_subaddress": {
                "failed": [name for name, ok in wrong_index.items() if not ok],
                "behaved": not all(wrong_index.values()),
            },
        }

        # The same wallet, through the project's own engine adapter, so the
        # fixture-level checks run too.
        fixture = build_fixture(
            emission,
            address,
            tip=tip_after,
            sent=0,
            fee=0,
            spend_txid="",
            spend_height=0,
            extra_incoming=[(txid, amount, tx.height)],
        )
        engine = MoneroWalletRpcEngine(port=chain.wallet_port, timeout=240.0, wallet_dir=chain.wallet_dir)
        os.environ[SEED_ENV] = chain.seed
        try:
            t0 = time.time()
            engine_report = run_acceptance(engine, fixture)
            timings["acceptance"] = round(time.time() - t0, 2)
        finally:
            os.environ.pop(SEED_ENV, None)
        report["report"] = engine_report.as_dict()
        report["status"] = engine_report.status
        report["failed_checks"] = engine_report.failed_checks

        report["pass"] = (
            all(report["checks"].values())
            and all(item["behaved"] for item in report["negative_control"].values())
            and engine_report.status == PASS
        )
        report["proven"] = [
            "the restored wallet derives the same subaddress set from the seed: same count, same "
            "addresses, index for index",
            "the balance behind the funded subaddress and the total both match after the restore",
            "the payment is attributed to the subaddress it was sent to, not to the primary address",
            "the project's own engine adapter, restoring the same seed, reproduces the total and the "
            "spend row through the acceptance harness",
            "two negative controls fail as they should: a balance one piconero too high, and a "
            "payment expected on the wrong subaddress",
        ]
        report["not_proven"] = [
            "subaddress labels do not survive a restore: they live in the wallet file, not in the "
            "seed, so the restored wallet has the same addresses and no labels",
            "the engine adapter still reports only the primary address in its snapshot, so the "
            "harness's address-set check does not cover subaddresses; the subaddress checks above "
            "are made through the wallet RPC directly",
            "this is a fakechain with RingCT from block 1: no mainnet history, no real funds, and "
            "ring decoys come from this same tiny chain",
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
        description="Subaddress recovery check on a local chain with RingCT active"
    )
    parser.add_argument(
        "--monero-bin",
        default=os.environ.get("XZPRV_MONERO_BIN", ""),
        help="directory holding monerod and monero-wallet-rpc (v0.18.1.0 wallet, see docs/status.md)",
    )
    parser.add_argument("--blocks", type=int, default=70)
    parser.add_argument("--decoy-blocks", type=int, default=40)
    parser.add_argument("--json-out", default=None)
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args(argv)

    if not args.monero_bin:
        print("set --monero-bin or XZPRV_MONERO_BIN to the directory with the Monero binaries")
        return 2

    report = run(
        args.monero_bin,
        blocks=args.blocks,
        decoy_blocks=args.decoy_blocks,
        workdir=None,
        keep_workdir=args.keep,
    )
    text = json.dumps(report, indent=2)
    if args.json_out:
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report.get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
