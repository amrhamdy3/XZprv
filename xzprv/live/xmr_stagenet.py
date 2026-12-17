# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""End to end on stagenet: receive a real payment, then send one.

What this run does, in order:

1. starts the official ``monerod`` in **stagenet** mode with ``--offline`` and a
   fixed difficulty of one, so it is a real stagenet node with real stagenet
   rules, its own address format and its own chain, on this machine and with no
   peers;
2. mines to a payer wallet, so the chain has spendable coins;
3. starts the wallet the product actually uses - ``monero-wallet-rpc`` through
   :mod:`xzprv.walletd`, not a test double - creates its wallet file and reads
   the address it derives;
4. has the payer pay that address, mines the block, and waits with
   :func:`xzprv.receive.watch` for the payment to appear. The receipt's
   transaction id, amount and address are compared against what the payer
   submitted, and the transaction is read back out of a block through the
   daemon, so the money is proven to be on the chain and not only in a wallet's
   memory;
5. sends from the wallet under test with :func:`xzprv.send.send`, mines, and
   checks that the payer sees the payment, that the sender's balance is exactly
   what the chain arithmetic says, and that the transaction confirms;
6. tries the two things that must be refused - mainnet without the opt-in, and
   a destination on another network - and proves the mainnet refusal happened
   before any RPC call at all;
7. builds a transaction without relaying it, and checks the daemon's pool to
   prove nothing was broadcast.

What this is not: it is not the public stagenet network. The chain is local and
peerless, exactly like the testnet run, so the run proves the wallet's receive
and send paths against a real node on stagenet rules, not against a network
other people are using. ``--public-node`` adds a separate, read-only check that
the same wallet code opens and scans against a real public stagenet node; no
payment is made there, because this run does not hold coins on that network.
"""

from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from .. import receive, send as send_path
from ..engines.xmr_rpc import MoneroWalletRpcEngine
from ..errors import XzprvError
from ..networks import ADDRESS_LENGTH, Network, NetworkRefused, classify_address
from ..walletd import WalletDaemon, WalletSpec, ensure_wallet, free_port
from .xmr_testnet import LocalMoneroChain, _rpc, _rpc_plain

# What the payer sends in, and what the wallet under test sends back out.
AMOUNT_IN = 3 * 10**12
AMOUNT_OUT = 10**12
# Coinbase outputs unlock after 60 blocks; 75 leaves room to spend.
BLOCKS_BEFORE_PAYMENT = 75
BLOCKS_AFTER_SEND = 12

def shaped_address(initial: str) -> str:
    """An address-shaped string on the network with this initial.

    It is not an address: the body is not base58 and no key hashes to it. It
    exists so a send can be refused for its network, and nothing is ever built
    for one.
    """

    return initial + ("NotARealAddress" * 8)[: ADDRESS_LENGTH - 1]


MAINNET_SHAPED = shaped_address("4")
TESTNET_SHAPED = shaped_address("9")


class Checks:
    """Named checks, each one thing this run claims to have established."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def record(self, name: str, ok: bool, detail: str = "") -> bool:
        self.rows.append({"check": name, "ok": bool(ok), "detail": detail})
        return bool(ok)

    @property
    def passed(self) -> int:
        return sum(1 for row in self.rows if row["ok"])

    @property
    def failed(self) -> list[str]:
        return [row["check"] for row in self.rows if not row["ok"]]


def _counted(engine: MoneroWalletRpcEngine) -> dict:
    """Wrap the engine so the run can count RPC calls, to prove a refusal is free."""

    counter = {"calls": 0}
    original = engine._call

    def counting(method, params=None, timeout=None):
        counter["calls"] += 1
        return original(method, params, timeout=timeout)

    engine._call = counting  # type: ignore[assignment]
    return counter


def _pool_hashes(daemon_port: int) -> set[str]:
    payload = _rpc_plain(daemon_port, "get_transaction_pool_hashes", {}, timeout=60)
    return {str(item) for item in payload.get("tx_hashes") or []}


def public_node_check(daemon_address: str, monero_bin: str | Path, workdir: Path) -> dict:
    """Open a wallet against a real public stagenet node and scan it.

    Read-only in the sense that matters: the wallet is created here, holds
    nothing, and nothing is sent. It proves the wallet code path reaches a node
    that is not this machine and reads its chain.
    """

    directory = workdir / "public-node"
    spec = WalletSpec(
        network=Network.STAGENET,
        wallet_dir=directory,
        wallet_name="public-probe",
        daemon_address=daemon_address,
        monero_bin=monero_bin,
        rpc_port=free_port(),
        log_dir=directory,
    )
    report: dict[str, Any] = {"daemon_address": daemon_address}
    started = time.time()
    with WalletDaemon(spec, timeout=120.0) as engine:
        address = ensure_wallet(engine, spec, create=True)
        height = engine.refresh()
        report.update(
            {
                "address": address,
                "address_classifies_as": (
                    classify_address(address).value if classify_address(address) else None
                ),
                "wallet_height_after_scan": height,
                "trusted_daemon": False,
                "seconds": round(time.time() - started, 1),
                "sent_anything": False,
            }
        )
    report["ok"] = report["address_classifies_as"] == "stagenet" and report["wallet_height_after_scan"] > 0
    return report


def run(
    monero_bin: str | Path,
    workdir: str | Path | None = None,
    keep_workdir: bool = False,
    public_node: str = "",
) -> dict:
    """The whole stagenet receive-then-send run, as a JSON-ready report."""

    started = time.time()
    checks = Checks()
    report: dict[str, Any] = {
        "run": "stagenet receive and send",
        "network": "stagenet",
        "amount_in_piconero": AMOUNT_IN,
        "amount_out_piconero": AMOUNT_OUT,
        "blocks_before_payment": BLOCKS_BEFORE_PAYMENT,
    }
    chain = LocalMoneroChain(monero_bin, workdir=workdir, network="stagenet")
    timings: dict[str, float] = {}

    def note(stage: str) -> None:
        print(f"[stagenet] {stage}: {time.time() - started:.1f}s", file=sys.stderr, flush=True)

    try:
        t0 = time.time()
        chain.start()
        timings["chain_start"] = round(time.time() - t0, 2)
        info = _rpc(chain.daemon_port, "get_info")
        report["daemon"] = {
            "nettype": info.get("nettype"),
            "version": info.get("version"),
            "height": info.get("height"),
            "offline": True,
            "peers": 0,
        }
        checks.record(
            "daemon_is_a_stagenet_node",
            info.get("nettype") == "stagenet",
            f"nettype {info.get('nettype')!r}, version {info.get('version')}",
        )

        payer_address = chain.create_wallet("payer")
        checks.record(
            "payer_is_a_stagenet_address",
            classify_address(payer_address) is Network.STAGENET,
            payer_address,
        )
        t0 = time.time()
        tip = chain.mine(payer_address, BLOCKS_BEFORE_PAYMENT)
        timings["mine_payer"] = round(time.time() - t0, 2)
        chain.refresh_wallet()
        payer_balance = _rpc(chain.wallet_port, "get_balance")
        report["payer"] = {
            "address": payer_address,
            "balance_piconero": int(payer_balance.get("balance", 0)),
            "spendable_piconero": int(payer_balance.get("unlocked_balance", 0)),
            "chain_tip": tip,
        }
        checks.record(
            "payer_has_spendable_coins",
            int(payer_balance.get("unlocked_balance", 0)) > AMOUNT_IN,
            f"{payer_balance.get('unlocked_balance')} piconero unlocked at height {tip}",
        )
        note(f"payer funded at tip {tip}")

        product_dir = chain.workdir / "product"
        spec = WalletSpec(
            network=Network.STAGENET,
            wallet_dir=product_dir,
            wallet_name="xzprv",
            daemon_address=f"127.0.0.1:{chain.daemon_port}",
            monero_bin=monero_bin,
            rpc_port=free_port(),
            log_dir=product_dir,
        )
        t0 = time.time()
        with WalletDaemon(spec) as engine:
            timings["wallet_daemon_start"] = round(time.time() - t0, 2)
            counter = _counted(engine)
            address = ensure_wallet(engine, spec, create=True)
            note("wallet under test created")

            # -- the address the wallet shows a payer ----------------------
            card = receive.address_card(engine, Network.STAGENET)
            report["receive_address"] = {
                "address": card.address,
                "classifies_as": card.network.value if card.network else None,
                "matches_stagenet": card.matches_network,
                "length": len(card.address),
                "disclosures": [item.as_dict() for item in card.disclosures],
            }
            checks.record(
                "displayed_address_is_a_stagenet_address",
                card.network is Network.STAGENET and card.matches_network and len(card.address) == 95,
                card.address,
            )
            checks.record(
                "displayed_address_is_the_engine_derived_one",
                card.address == engine.address(),
                "the address shown is the one the engine derives, not a copy kept here",
            )

            baseline = receive.receipts_from_transfers(
                engine.incoming(), address=address, network=Network.STAGENET
            )
            checks.record(
                "no_payment_before_the_payment",
                baseline == [],
                f"{len(baseline)} receipt(s) before the payer paid",
            )

            # -- receive: a real payment from a real wallet ---------------
            t0 = time.time()
            paid = chain.transfer(address, AMOUNT_IN)
            txid_in = str(paid.get("tx_hash", ""))
            chain.mine(payer_address, 1)
            note(f"payer paid {txid_in[:16]}")
            receipts = receive.watch(
                engine,
                address=address,
                network=Network.STAGENET,
                seen=[item.key() for item in baseline],
                expect=AMOUNT_IN,
                timeout=180.0,
                interval=1.0,
            )
            timings["receive_detect"] = round(time.time() - t0, 2)
            receipt = receipts[0]
            report["receipt"] = receipt.as_dict()
            checks.record(
                "payment_detected",
                receipt.txid == txid_in and receipt.amount == AMOUNT_IN,
                f"{receipt.txid} for {receipt.amount} piconero",
            )
            checks.record(
                "payment_went_to_the_displayed_address",
                receipt.address == address,
                receipt.address,
            )
            mined_in = chain.find_tx(txid_in)
            report["receipt"]["chain"] = {
                "height": mined_in["height"],
                "fee_piconero": mined_in["fee"],
                "outputs": mined_in["outputs"],
            }
            checks.record(
                "payment_is_in_a_block_on_the_chain",
                mined_in["height"] > 0,
                f"block {mined_in['height']}, read through the daemon, not the wallet",
            )

            chain.mine(payer_address, 10)
            engine.refresh()
            status_in = engine.transfer_status(txid_in)
            balance_after_receive = engine.balance()
            report["wallet_after_receive"] = {
                "balance_piconero": balance_after_receive.total,
                "spendable_piconero": balance_after_receive.spendable,
                "confirmations": status_in["confirmations"],
            }
            checks.record(
                "payment_confirms",
                status_in["confirmations"] >= 1 and status_in["height"] == mined_in["height"],
                f"{status_in['confirmations']} confirmation(s) at height {status_in['height']}",
            )
            checks.record(
                "payment_credited_in_the_wallet",
                balance_after_receive.total == AMOUNT_IN,
                f"wallet balance {balance_after_receive.total} piconero, paid {AMOUNT_IN}",
            )

            # -- refusals, before the real send --------------------------
            calls_before = counter["calls"]
            refused_mainnet = ""
            try:
                send_path.send(
                    engine,
                    send_path.SendRequest(
                        destination=MAINNET_SHAPED,
                        amount=AMOUNT_OUT,
                        network=Network.MAINNET,
                        relay=True,
                    ),
                )
            except NetworkRefused as exc:
                refused_mainnet = str(exc)
            calls_after = counter["calls"]
            report["mainnet_refusal"] = {
                "refused": bool(refused_mainnet),
                "message": refused_mainnet,
                "rpc_calls_during_refusal": calls_after - calls_before,
            }
            checks.record(
                "mainnet_is_refused_without_the_opt_in",
                bool(refused_mainnet),
                refused_mainnet,
            )
            checks.record(
                "mainnet_refusal_costs_no_rpc_call",
                calls_after == calls_before,
                f"{calls_after - calls_before} RPC call(s) during the refusal",
            )

            refused_network = ""
            try:
                send_path.send(
                    engine,
                    send_path.SendRequest(
                        destination=TESTNET_SHAPED,
                        amount=AMOUNT_OUT,
                        network=Network.STAGENET,
                        relay=True,
                    ),
                )
            except send_path.SendRefused as exc:
                refused_network = str(exc)
            checks.record(
                "a_destination_on_another_network_is_refused",
                "testnet" in refused_network and "stagenet" in refused_network,
                refused_network,
            )

            refused_amount = ""
            try:
                send_path.send(
                    engine,
                    send_path.SendRequest(
                        destination=payer_address,
                        amount=AMOUNT_IN * 1000,
                        network=Network.STAGENET,
                        relay=True,
                    ),
                )
            except send_path.SendRefused as exc:
                refused_amount = str(exc)
            checks.record(
                "more_than_the_balance_is_refused",
                bool(refused_amount),
                refused_amount,
            )

            # -- send: build, sign, relay --------------------------------
            request = send_path.SendRequest(
                destination=payer_address,
                amount=AMOUNT_OUT,
                network=Network.STAGENET,
                relay=True,
            )
            summary = send_path.preflight(engine, request)
            report["send_preflight"] = summary
            checks.record(
                "preflight_names_stagenet_and_the_payer",
                summary["network"] == "stagenet" and summary["destination"] == payer_address,
                f"{summary['network']} -> {summary['destination']}",
            )
            t0 = time.time()
            result = send_path.send(engine, request)
            timings["send"] = round(time.time() - t0, 2)
            report["send"] = result.as_dict()
            checks.record(
                "send_relayed_a_transaction",
                result.relayed and len(result.txid) == 64,
                f"{result.txid}, fee {result.fee} piconero",
            )
            note(f"sent {result.txid[:16]}")

            chain.mine(payer_address, BLOCKS_AFTER_SEND)
            mined_out = chain.find_tx(result.txid)
            report["send"]["chain"] = {
                "height": mined_out["height"],
                "fee_piconero": mined_out["fee"],
                "inputs": mined_out["inputs"],
                "outputs": mined_out["outputs"],
                "amounts_visible": mined_out["amounts_visible"],
            }
            checks.record(
                "sent_transaction_is_in_a_block",
                mined_out["height"] > 0,
                f"block {mined_out['height']} read through the daemon",
            )

            chain.refresh_wallet()
            payer_in = _rpc(chain.wallet_port, "get_transfers", {"in": True}, timeout=60)
            rows = [row for row in payer_in.get("in") or [] if row.get("txid") == result.txid]
            report["payer_sees"] = {
                "rows": len(rows),
                "amount_piconero": int(rows[0]["amount"]) if rows else 0,
                "height": rows[0].get("height") if rows else None,
            }
            checks.record(
                "the_payer_sees_the_payment",
                len(rows) == 1 and int(rows[0]["amount"]) == AMOUNT_OUT,
                f"{len(rows)} row(s), {report['payer_sees']['amount_piconero']} piconero",
            )

            engine.refresh()
            after_send = engine.balance()
            expected = AMOUNT_IN - AMOUNT_OUT - result.fee
            report["wallet_after_send"] = {
                "balance_piconero": after_send.total,
                "expected_piconero": expected,
                "fee_piconero": result.fee,
            }
            checks.record(
                "sender_balance_is_the_chain_arithmetic",
                after_send.total == expected,
                f"{after_send.total} piconero, expected {AMOUNT_IN} - {AMOUNT_OUT} - {result.fee} = {expected}",
            )
            status_out = send_path.confirm(engine, result.txid, want=1, timeout=180.0, interval=1.0)
            report["send"]["confirmations"] = status_out["confirmations"]
            checks.record(
                "sent_transaction_confirms",
                status_out["confirmations"] >= 1,
                f"{status_out['confirmations']} confirmation(s) at height {status_out['height']}",
            )

            # -- a built transaction is not a broadcast one --------------
            dry = send_path.send(engine, replace(request, relay=False))
            report["dry_run"] = dry.as_dict()
            pool = _pool_hashes(chain.daemon_port)
            checks.record(
                "an_unrelayed_transaction_is_not_in_the_pool",
                dry.txid not in pool and not dry.relayed,
                f"built {dry.txid}, not relayed, {len(pool)} transaction(s) in the pool",
            )

            # -- the same wallet code against a real public node --------
            if public_node:
                try:
                    report["public_node"] = public_node_check(public_node, monero_bin, chain.workdir)
                except XzprvError as exc:
                    report["public_node"] = {"daemon_address": public_node, "ok": False, "error": str(exc)}
                checks.record(
                    "public_stagenet_node_reachable_and_scanned",
                    bool(report["public_node"].get("ok")),
                    json.dumps(report["public_node"], sort_keys=True)[:400],
                )
    finally:
        t0 = time.time()
        if keep_workdir:
            chain._owns_workdir = False
        chain.stop()
        timings["teardown"] = round(time.time() - t0, 2)
        report["workdir"] = str(chain.workdir) if keep_workdir else "deleted"

    report["checks"] = checks.rows
    report["checks_passed"] = checks.passed
    report["checks_failed"] = checks.failed
    report["checks_total"] = len(checks.rows)
    report["status"] = "pass" if not checks.failed else "fail"
    report["pass"] = not checks.failed
    report["timings_seconds"] = timings
    report["total_seconds"] = round(time.time() - started, 1)
    report["addresses_are_throwaway"] = (
        "every wallet file and the whole data directory are deleted at the end of the run"
    )
    return report


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Stagenet receive-then-send check against a real monerod and monero-wallet-rpc"
    )
    parser.add_argument(
        "--monero-bin",
        default=os.environ.get("XZPRV_MONERO_BIN", ""),
        help="directory holding monerod and monero-wallet-rpc",
    )
    parser.add_argument("--workdir", default=None)
    parser.add_argument("--keep", action="store_true", help="keep the throwaway data directory")
    parser.add_argument(
        "--public-node",
        default="",
        help="also open the wallet against this public stagenet daemon (HOST:PORT) and scan it",
    )
    parser.add_argument("--json-out", default=None)
    args = parser.parse_args(argv)

    if not args.monero_bin:
        print("set --monero-bin or XZPRV_MONERO_BIN to the directory with the Monero binaries")
        return 2

    report = run(
        args.monero_bin,
        workdir=args.workdir,
        keep_workdir=args.keep,
        public_node=args.public_node,
    )
    text = json.dumps(report, indent=2)
    if args.json_out:
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report.get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
