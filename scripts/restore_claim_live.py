# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Run the restore claim's twelve checks against a node this build mined.

Stage one checked a claim against a written-down record of a chain. This is the
other half: a throwaway local ``monerod``, mined by this build, and the same
twelve checks asked of the node itself, through ``xzprv.chainfacts.DaemonChain``.
Nothing about the checks changes; what changes is where the chain facts come from.

What the run does, in order:

1. starts ``monerod --testnet --offline`` on loopback ports and a
   ``monero-wallet-rpc`` beside it, both from the pinned Monero binaries;
2. mines blocks to a throwaway wallet, so the wallet holds real receipts on a
   chain this build made;
3. reads the receipts from the wallet, the anchor height and its block hash from
   the node, and seals a claim that states both - the container carries a
   fingerprint of the seed, never the seed;
4. restores the wallet from its seed into a second wallet file, scans it, and
   builds the restore report the checks take;
5. runs the twelve checks against the node, then runs five negative controls, each
   of which must fail at the check named for it.

What it proves: the claim and the check work against a node, not only against a
record, and each control still fails at its own check on a live chain.

What it does not prove: anything about mainnet, a public network, a third party's
node, or the sealing time. The chain is a throwaway local chain, the wallet is
throwaway, and no coin exists.

Two chains, because a claim says something different on each:

* ``--chain testnet`` (the default) mines a chain on which amounts are visible, so
  every receipt in the claim carries an amount the chain itself shows.
* ``--chain ringct`` mines a regtest chain at hard-fork version 16, where RingCT is
  active, and has a second wallet pay the first one. That payment's amount is
  encrypted to the wallet's keys, so the claim records ``wallet-decryption`` for
  it: the chain shows the transaction and the block, not the amount. One more
  control runs there, and it is the point of the mode - a decrypted amount raised
  by one piconero is *not* caught by the chain, which has nothing to compare, and
  is caught by the restore comparison instead.

    python3 scripts/restore_claim_live.py --monero-bin /path/to/monero-binaries \
        --json-out evidence/restore-claim-live.json
    python3 scripts/restore_claim_live.py --monero-bin /path/to/monero-binaries \
        --chain ringct --json-out evidence/restore-claim-hidden.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from xzprv import attestation, restorecheck  # noqa: E402
from xzprv.backup import claim as claim_module  # noqa: E402
from xzprv.backup import container as container_module  # noqa: E402
from xzprv.backup import hybrid  # noqa: E402
from xzprv.backup import keys as key_file  # noqa: E402
from xzprv.chainfacts import DaemonChain  # noqa: E402
from xzprv.live.xmr_ringct import RingCtChain  # noqa: E402
from xzprv.live.xmr_testnet import LiveHarnessError, LocalMoneroChain  # noqa: E402

# Every address and every receipt in this run is made on a throwaway chain, and
# the payload is a fingerprint of the seed, never the seed.
PAYLOAD = b'{"format":"xzprv-restore-claim-live","note":"throwaway local-chain wallet"}'

# What the visible-amount run moves, in piconero. The wallet the claim is made over
# is funded by a fixed number of payments rather than by mining, because a testnet
# chain this build mines produces however many blocks the machine can mine before
# stop_mining lands: a claim that grows with the mining speed is a claim whose size
# nobody chose, and it crossed the format's 64 KiB bound on one run and not another.
CLAIMED_PAYMENTS = 5
PAYMENT_PICONERO = 1_000_000_000_000

# What the RingCT run moves, in piconero. A wallet will not use its own outputs as
# decoys, so a decoy wallet mines first; the change kept is what the paying wallet
# leaves behind; and the payment is the receipt whose amount the chain will not
# show.
DECOY_BLOCKS = 40
CHANGE_PICONERO = 500_000_000_000
PAID_PICONERO = 1_500_000_000_000
# How many blocks a spend waits before the wallet calls it spendable, and before
# the receiving wallet sees it as confirmed.
CONFIRMATIONS = 14


def rpc(port: int, method: str, params: dict | None = None, timeout: float = 120.0) -> dict:
    """One wallet or daemon RPC call.

    The harness keeps its own helper private, so this is the same three lines
    again rather than a second convention: POST a JSON-RPC body to loopback and
    read the result.
    """

    body = json.dumps({"jsonrpc": "2.0", "id": "0", "method": method, "params": params or {}}).encode()
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/json_rpc",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if payload.get("error"):
        raise LiveHarnessError(f"{method} refused: {payload['error']}")
    return payload.get("result") or {}


def rpc_plain(port: int, method: str, params: dict | None = None, timeout: float = 120.0) -> dict:
    """A daemon method that lives at its own path rather than under /json_rpc."""

    body = json.dumps(params or {}).encode()
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/{method}",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if payload.get("error"):
        raise LiveHarnessError(f"{method} refused: {payload['error']}")
    return payload


def versions(binary: Path) -> dict:
    out = {}
    for name in ("monerod", "monero-wallet-rpc"):
        completed = subprocess.run(
            [str(binary / name), "--version"], capture_output=True, text=True, timeout=30
        )
        out[name] = (completed.stdout or completed.stderr).strip().splitlines()[0]
    return out


def address_of(chain, minor: int) -> str:
    """The wallet's address at an index.

    ``get_address`` takes the indices as a list and answers them under
    ``addresses``. Passing a bare integer is accepted and ignored, which returns
    the primary address for every index: a claim made that way names one address
    twice, and its own self-consistency check is what refused it.
    """

    result = rpc(
        chain.wallet_port, "get_address", {"account_index": 0, "address_index": [int(minor)]}
    )
    rows = result.get("addresses") or []
    if rows:
        return str(rows[0]["address"])
    if int(minor) == 0:
        return str(result["address"])
    raise LiveHarnessError(f"the wallet has no address at index {minor}")


def refresh_wallet(chain) -> int:
    """Rescan the open wallet from the start of the chain."""

    rpc(chain.wallet_port, "refresh", {"start_height": 0}, timeout=600)
    return int(rpc(chain.wallet_port, "get_height")["height"])


def quiesce(chain: LocalMoneroChain, seconds: float = 4.0, timeout: float = 60.0) -> int:
    """Wait until the chain stops growing, then say where its tip is.

    A daemon that was just told to stop mining can still land a block, and a block
    that pays this wallet would arrive after the claim was sealed: the claim would
    then be a true statement about the anchor and the restore would hold more than
    it says. Waiting for the tip to stand still for a few seconds is what makes the
    claim and the restore describe the same chain, and it is a fact about this run
    rather than a hope.
    """

    deadline = time.time() + timeout
    last = int(rpc(chain.daemon_port, "get_info")["height"])
    stable_since = time.time()
    while time.time() < deadline:
        time.sleep(0.5)
        height = int(rpc(chain.daemon_port, "get_info")["height"])
        if height != last:
            last = height
            stable_since = time.time()
            continue
        if time.time() - stable_since >= seconds:
            return last
    raise LiveHarnessError("the chain kept growing; no tip to anchor a claim to")


def heights_by_txid(chain) -> dict[str, int]:
    """Every transaction the wallet lists, with the block it landed in.

    The wallet's own output list does not carry a height, and a claim needs one:
    the height is what the anchoring check asks the chain about. The transfer
    lists carry it, and change is in there too, under the transaction that spent
    the coins.
    """

    found: dict[str, int] = {}
    for key in ("in", "out", "pending", "pool"):
        payload = rpc(chain.wallet_port, "get_transfers", {key: True})
        for entry in payload.get(key) or []:
            if not isinstance(entry, dict):
                continue
            txid = str(entry.get("txid", ""))
            height = entry.get("height")
            if txid and isinstance(height, int) and height > 0:
                found.setdefault(txid, height)
    return found


def receipts_of(chain) -> tuple[list[dict], int]:
    """The outputs the wallet holds, as receipts a claim can carry.

    The source is the wallet's own output list rather than its transfer history,
    and the difference is not academic. A transfer list says what arrived; a claim
    says what the wallet holds. On a wallet that has spent, the two disagree twice
    over: a spent receipt is still in the transfer history and is no longer held,
    and the change from a spend is held and never appears as an incoming transfer.
    A claim built from the transfer list therefore overstates the spent outputs and
    misses the change, and the balance check fails on both. That is how this run
    found it, on the first claim ever made over a wallet that had spent.

    ``index`` is the position among the wallet's own outputs in that transaction,
    which is what the wallet knows and what a restore can be compared on. The
    wallet RPC does not expose an output's position in the transaction's ``vout``,
    and the report says so rather than implying otherwise.
    """

    result = rpc(chain.wallet_port, "incoming_transfers", {"transfer_type": "all"})
    transfers = [entry for entry in (result.get("transfers") or []) if isinstance(entry, dict)]
    if not transfers:
        return [], 0
    if not any("spent" in entry for entry in transfers):
        raise LiveHarnessError(
            "the wallet answered incoming_transfers without saying which outputs are spent, so "
            "this run cannot tell a receipt it still holds from one it has already spent"
        )
    held = [entry for entry in transfers if entry.get("spent") is False]
    left_out = len(transfers) - len(held)
    heights = heights_by_txid(chain)
    receipts = []
    per_transaction: dict[str, int] = {}
    for entry in held:
        txid = str(entry.get("tx_hash", ""))
        height = heights.get(txid)
        if height is None:
            raise LiveHarnessError(
                f"the wallet holds an output from transaction {txid}, and none of its transfer "
                "lists puts that transaction in a block: a receipt with no height cannot be anchored"
            )
        index = per_transaction.get(txid, 0)
        per_transaction[txid] = index + 1
        subaddr = entry.get("subaddr_index") or {}
        receipts.append(
            {
                "txid": txid,
                "index": index,
                "height": height,
                "amount_piconero": int(entry.get("amount", 0)),
                "minor": int(subaddr.get("minor", 0)),
                "txid_short": txid[:16],
            }
        )
    receipts.sort(key=lambda item: (item["height"], item["txid"], item["index"]))
    return receipts, left_out


def claim_from_chain(chain, receipts: list[dict], network: str, anchor: int, anchor_hash: str, facts: DaemonChain):
    """The claim: addresses, receipts, and the block the statement is anchored to.

    Each receipt's ``amount_source`` is answered by the chain adapter, not by this
    script: on a chain where the amount is in the clear it is ``visible-on-chain``,
    and where it is encrypted to the wallet's keys it is ``wallet-decryption``.
    """

    by_minor: dict[int, list[dict]] = {}
    for receipt in receipts:
        by_minor.setdefault(receipt["minor"], []).append(receipt)
    addresses = []
    for minor in sorted(by_minor):
        outputs = []
        for receipt in by_minor[minor]:
            visible = facts.output_amount_visible(receipt["txid"], receipt["index"])
            outputs.append(
                {
                    "txid": receipt["txid"],
                    "index": receipt["index"],
                    "height": receipt["height"],
                    "amount_piconero": receipt["amount_piconero"],
                    "amount_source": (
                        claim_module.AMOUNT_VISIBLE if visible else claim_module.AMOUNT_WALLET
                    ),
                }
            )
        addresses.append({"index": minor, "address": address_of(chain, minor), "outputs": outputs})
    document = {
        "schema": claim_module.SCHEMA,
        "network": network,
        "software": "xzprv restore_claim_live",
        "anchor": {"height": anchor, "hash": anchor_hash},
        "sealed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "addresses": addresses,
    }
    return claim_module.Claim.from_dict(document)


def restore_report(chain: LocalMoneroChain, network: str, receipts: list[dict]) -> dict:
    """Restore the wallet from its seed and report what came back."""

    rpc(chain.wallet_port, "close_wallet")
    rpc(
        chain.wallet_port,
        "restore_deterministic_wallet",
        {
            "filename": "restored",
            "seed": chain.seed,
            "restore_height": 0,
            "password": "",
            "language": "English",
        },
        timeout=600,
    )
    rpc(chain.wallet_port, "refresh", {"start_height": 0}, timeout=600)
    scanned = int(rpc(chain.wallet_port, "get_height")["height"])
    by_minor: dict[int, list[dict]] = {}
    for receipt in receipts:
        by_minor.setdefault(receipt["minor"], []).append(receipt)
    addresses = []
    for minor in sorted(by_minor):
        # The balance behind one address, not the account's total. get_balance
        # answers both, and reading "balance" when a subaddress was asked about
        # returns the same total for every address: with one address the two
        # numbers are equal, and with two the claim's per-address sums can never
        # match. That is how this run found it.
        balance = rpc(
            chain.wallet_port, "get_balance", {"account_index": 0, "address_indices": [minor]}
        )
        per_address = [
            row
            for row in (balance.get("per_subaddress") or [])
            if int(row.get("address_index", -1)) == int(minor)
        ]
        if per_address:
            behind_this_address = int(per_address[0].get("balance", 0))
        elif int(minor) == 0:
            behind_this_address = int(balance.get("balance", 0))
        else:
            raise LiveHarnessError(
                f"the restored wallet answered get_balance without a per-address row for index "
                f"{minor}, so there is no balance behind that address to compare"
            )
        outputs = [
            {
                "txid": receipt["txid"],
                "index": receipt["index"],
                "height": receipt["height"],
                "amount_piconero": receipt["amount_piconero"],
                "amount_source": claim_module.AMOUNT_WALLET,
            }
            for receipt in by_minor[minor]
        ]
        addresses.append(
            {
                "index": minor,
                "address": address_of(chain, minor),
                "balance_piconero": behind_this_address,
                "outputs": outputs,
            }
        )
    return {"network": network, "scanned_height": scanned, "addresses": addresses}


def retotal(document: dict) -> dict:
    """Keep a claim's stated total in step with the receipts it lists.

    A claim that states a total its own receipts do not add up to is refused when
    it is parsed, which is the point of that check; a control that edits a
    receipt has to edit the total with it.
    """

    document["total_piconero"] = sum(
        int(output.get("amount_piconero", 0))
        for entry in document.get("addresses", [])
        for output in entry.get("outputs", [])
    )
    return document


def run_check(container: bytes, key, report: dict, chain: DaemonChain) -> dict:
    result = restorecheck.check_container(
        container, key, restorecheck.RestoredWallet.from_dict(report), chain
    )
    return result


def open_wallet(chain, name: str) -> None:
    """Switch the wallet RPC to a wallet file that already exists."""

    rpc(chain.wallet_port, "open_wallet", {"filename": name, "password": ""})
    rpc(chain.wallet_port, "refresh", {"start_height": 0}, timeout=600)


def prepare_testnet(chain: LocalMoneroChain, blocks: int) -> dict:
    """Put a wallet on this chain holding a fixed number of receipts.

    The claim is made over a wallet that only receives. Mining to the claimed wallet
    was the previous shape, and it made the claim's size a property of the machine:
    the run asks the daemon to stop mining, and a fast runner lands however many
    blocks it can before the stop takes effect. Those blocks are receipts, so the
    claim grew with the mining speed and passed the format's 64 KiB bound on one run
    and not on another. A receiving wallet holds exactly what this script pays it,
    whatever the miner did.
    """

    miner = chain.create_wallet("miner")
    chain.mine(miner, blocks)
    refresh_wallet(chain)
    miner_outputs = len(rpc(chain.wallet_port, "incoming_transfers", {"transfer_type": "all"}).get("transfers") or [])

    recipient = chain.create_wallet("recipient")
    open_wallet(chain, "miner")
    spendable = int(rpc(chain.wallet_port, "get_balance")["unlocked_balance"])
    if spendable < CLAIMED_PAYMENTS * PAYMENT_PICONERO:
        raise LiveHarnessError(
            f"the mining wallet holds {spendable} unlocked piconero, which is not enough for "
            f"{CLAIMED_PAYMENTS} payments of {PAYMENT_PICONERO}: mine more blocks"
        )
    txids = []
    for _ in range(CLAIMED_PAYMENTS):
        payment = chain.transfer(recipient, PAYMENT_PICONERO)
        txids.append(str(payment.get("tx_hash", "")))
        # One block each, so the receipts sit at distinct heights and the height
        # lookup is exercised on more than one answer.
        chain.mine(miner, 1)
    open_wallet(chain, "recipient")
    return {
        "claimed_payments": CLAIMED_PAYMENTS,
        "paid_piconero": PAYMENT_PICONERO,
        "payment_txids": txids,
        "miner_outputs_not_claimed": miner_outputs,
        "why_the_miner_is_not_claimed": (
            "the claim is about the wallet that received these payments; the mining wallet's "
            "outputs belong to it and are not part of this claim"
        ),
    }


def prepare_ringct(chain: RingCtChain, blocks: int) -> dict:
    """Put one wallet on this chain holding a receipt whose amount the chain hides.

    Three things have to be true before that receipt exists, and each of them is
    something this chain will refuse rather than do quietly:

    * Mining alone would not do it. A coinbase output carries its amount in the
      clear at every fork, because a miner has to be able to add up what it was
      paid, so a claim made only of mined receipts would never record
      ``wallet-decryption`` even on a chain that hides amounts. The hidden receipt
      has to be a payment.
    * A RingCT ring needs decoys, and a wallet will not use its own outputs as
      decoys, so a first wallet mines before the wallet under test exists. Without
      it the engine refuses the spend with "not enough outputs to use".
    * A mined output is locked for 60 blocks, so what the first wallet can send is
      its unlocked balance minus the change it keeps, not a number picked in
      advance.
    """

    decoy = chain.create_wallet("decoy")
    chain.mine(decoy, DECOY_BLOCKS)

    miner = chain.create_wallet("miner")
    chain.seed = chain.seed_phrase()
    chain.mine(miner, blocks)
    chain.refresh()

    payer = chain.create_wallet("payer")
    chain.open_wallet("miner")
    spendable = int(rpc(chain.wallet_port, "get_balance")["unlocked_balance"])
    sent = spendable - CHANGE_PICONERO
    if sent <= 0:
        raise LiveHarnessError(
            f"the mining wallet holds {spendable} unlocked piconero, which is not enough to fund a "
            f"second wallet and keep {CHANGE_PICONERO} of change: mine more blocks"
        )
    funding = chain.transfer(payer, sent)
    chain.mine(miner, CONFIRMATIONS)
    chain.refresh()

    chain.open_wallet("payer")
    chain.refresh()
    funded = int(rpc(chain.wallet_port, "get_balance")["unlocked_balance"])
    if funded < PAID_PICONERO:
        raise LiveHarnessError(
            f"the paying wallet holds {funded} unlocked piconero, which is not enough to send "
            f"{PAID_PICONERO}: the funding transaction {funding.get('tx_hash')} never became spendable"
        )

    chain.open_wallet("miner")
    subaddress = str(
        rpc(chain.wallet_port, "create_address", {"account_index": 0, "label": "hidden"})["address"]
    )
    chain.open_wallet("payer")
    payment = chain.transfer(subaddress, PAID_PICONERO)
    chain.mine(miner, CONFIRMATIONS)
    chain.open_wallet("miner")
    chain.refresh()
    return {
        "decoy_blocks": DECOY_BLOCKS,
        "funding_txid": str(funding.get("tx_hash", "")),
        "funded_piconero": sent,
        "payment_txid": str(payment.get("tx_hash", "")),
        "paid_piconero": PAID_PICONERO,
        "payment_fee_piconero": int(payment.get("fee", 0) or 0),
        "subaddress": subaddress,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="run the restore claim's checks against a local node")
    parser.add_argument("--monero-bin", required=True, help="directory holding monerod and monero-wallet-rpc")
    parser.add_argument("--blocks", type=int, default=70, help="blocks to mine before the claim is sealed")
    parser.add_argument("--json-out", default=None, help="write the evidence here")
    parser.add_argument("--workdir", default=None, help="where the throwaway chain lives")
    parser.add_argument(
        "--chain",
        choices=("testnet", "ringct"),
        default="testnet",
        help=(
            "testnet mines a chain whose amounts are visible; ringct mines a regtest chain at "
            "hard-fork version 16 and has a second wallet pay the first, so the claim holds a "
            "receipt whose amount only the wallet can decrypt"
        ),
    )
    args = parser.parse_args(argv)

    binary = Path(args.monero_bin).expanduser().resolve()
    ringct = args.chain == "ringct"
    started = time.time()
    evidence: dict[str, Any] = {
        "what": (
            "the restore claim's twelve checks, against a node this build mined, where the chain "
            "does not show every amount the claim states"
            if ringct
            else "the restore claim's twelve checks, against a node this build mined"
        ),
        "synthetic": True,
        "funds": "none: a throwaway local chain and throwaway wallets",
        "network": "regtest" if ringct else "testnet",
        "public_network_contacted": False,
        "monero_binaries": versions(binary),
    }

    with tempfile.TemporaryDirectory(prefix="xzprv-claim-") as scratch:
        workdir = args.workdir or scratch
        chain_class = RingCtChain if ringct else LocalMoneroChain
        with chain_class(binary, workdir) as chain:
            if ringct:
                evidence["hidden_amount_payment"] = prepare_ringct(chain, args.blocks)
            else:
                evidence["visible_amount_payments"] = prepare_testnet(chain, args.blocks)
            # Let the miner finish before anything is read: a block that lands
            # after the claim is sealed would make the restore hold more than the
            # claim says, and the run would fail on its own race.
            quiesce(chain)
            refresh_wallet(chain)
            receipts, spent_left_out = receipts_of(chain)
            if not receipts:
                raise LiveHarnessError("the wallet received nothing, so there is no claim to make")

            facts = DaemonChain(f"127.0.0.1:{chain.daemon_port}")
            info = facts.info()
            anchor = info.tip_height
            anchor_hash = facts.block_hash(anchor)
            if anchor_hash is None:
                raise LiveHarnessError(f"the node has no block at its own tip {anchor}")

            claim = claim_from_chain(chain, receipts, info.network, anchor, anchor_hash, facts)
            # Look at the tip again after reading the wallet: if it moved, the claim
            # was written against a chain that has already changed, so the anchor
            # and the receipts are read again together - and the chain is waited
            # for again, because the second read can race the same way the first
            # one did. Three attempts, then a refusal rather than a claim nobody
            # can stand behind.
            for _attempt in range(3):
                if quiesce(chain) == info.height:
                    break
                info = facts.info()
                anchor = info.tip_height
                anchor_hash = facts.block_hash(anchor)
                if anchor_hash is None:
                    raise LiveHarnessError(f"the node has no block at its own tip {anchor}")
                refresh_wallet(chain)
                receipts, spent_left_out = receipts_of(chain)
                claim = claim_from_chain(chain, receipts, info.network, anchor, anchor_hash, facts)
            else:
                raise LiveHarnessError(
                    "the chain kept moving while the claim was being sealed; there is no settled "
                    "anchor to write down, so this run refuses rather than claiming one"
                )
            public_key, secret_key = hybrid.kem_generate()
            body = claim_module.wrap(PAYLOAD, claim)
            container = container_module.seal(body, public_key, container_module.KIND_BACKUP)
            report = restore_report(chain, info.network, receipts)

            evidence["chain"] = {
                **info.as_dict(),
                "blocks_mined": args.blocks,
                "anchor_height": anchor,
                "anchor_hash": anchor_hash,
                "receipts": len(receipts),
                "receipt_heights": [receipt["height"] for receipt in receipts],
            }
            if spent_left_out:
                # A claim lists what the wallet holds, not its whole history: these
                # are the receipts it has already spent, left out on purpose.
                evidence["chain"]["spent_receipts_left_out"] = spent_left_out
            evidence["claim"] = claim.as_dict()
            evidence["claim"]["canonical_bytes"] = len(claim_module.encode_claim(claim))
            evidence["container"] = {
                "format": "xzprv-sealed-v1",
                "bytes": len(container),
                "payload_bytes": len(body),
                "overhead_bytes": len(container) - len(body),
            }
            evidence["restore"] = {
                "scanned_height": report["scanned_height"],
                "addresses": len(report["addresses"]),
                "balance_piconero": sum(entry["balance_piconero"] for entry in report["addresses"]),
            }

            passing = run_check(container, secret_key, report, facts)
            evidence["pass_case"] = passing.as_dict()

            # What the chain can and cannot confirm about the amounts in the claim.
            # On the testnet chain every receipt is in the clear; on the regtest
            # chain the payment is not, and this block is where a reader can see
            # which receipts the chain had nothing to compare for.
            sources: dict[str, int] = {}
            hidden = []
            for entry in claim.addresses:
                for output in entry.outputs:
                    sources[output.amount_source] = sources.get(output.amount_source, 0) + 1
                    if output.amount_source == claim_module.AMOUNT_WALLET:
                        hidden.append(
                            {
                                "txid": output.txid,
                                "claimed_index": output.index,
                                "vout_outputs": len(facts.transaction_json(output.txid).get("vout") or []),
                                "height": output.height,
                                "amount_piconero": output.amount_piconero,
                            }
                        )
            evidence["amount_sources"] = sources
            evidence["amounts_the_chain_does_not_show"] = hidden
            if ringct and not hidden:
                raise LiveHarnessError(
                    "this run was meant to hold a receipt whose amount the chain cannot show, and "
                    "every receipt in the claim carries an amount the chain shows: the payment did "
                    "not land, so there is nothing here about hidden amounts"
                )

            # The attestation, against the same live node. Stage three checked it
            # against a recorded chain only, which left the one claim nobody had
            # tested: that a stranger with the attestation, the public key and a
            # node can check it. Here the chain facts come from the node that
            # mined the chain, not from a file.
            signing_secret = os.urandom(attestation.KEY_LENGTH)
            signing_public = attestation.public_key_of(signing_secret)
            other_public = attestation.public_key_of(os.urandom(attestation.KEY_LENGTH))
            document = attestation.attest(
                claim,
                signing_secret,
                software="xzprv restore_claim_live",
                created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            )
            attested = attestation.verify(
                document, expect_public_key=signing_public, claim=claim, chain=facts
            )
            evidence["attestation"] = {
                "status": attested.status,
                "checks_run": [check.name for check in attested.checks],
                "checks_ok": [check.name for check in attested.checks if check.ok],
                "failed_checks": attested.failed,
                "notes": list(attested.notes),
                "canonical_bytes": len(attestation.canonical_bytes(document)),
                "receipts": len(document["receipts"]),
                "anchor_height": document["anchor"]["height"],
            }

            # The command a stranger runs, rather than the library call above.
            # Everything so far checked the verifier in-process; this runs the
            # CLI a reader would type, with the same live node behind it, which
            # is the path nobody had exercised against a node.
            cli_dir = Path(workdir) / "attestation-cli"
            cli_dir.mkdir(parents=True, exist_ok=True)
            attestation_path = cli_dir / "attestation.json"
            public_key_path = cli_dir / "public.key"
            attestation_path.write_text(json.dumps(document, indent=2), encoding="utf-8")
            public_key_path.write_bytes(attestation.encode_key(signing_public, public=True))
            cli_command = [
                sys.executable,
                "-m",
                "xzprv",
                "backup",
                "verify-attestation",
                "--attestation",
                str(attestation_path),
                "--public-key",
                str(public_key_path),
                "--chain-daemon",
                f"127.0.0.1:{chain.daemon_port}",
                "--json",
            ]
            cli = subprocess.run(cli_command, capture_output=True, text=True, timeout=300)
            cli_status = None
            cli_checks: list[str] = []
            try:
                parsed = json.loads(cli.stdout) if cli.stdout.strip() else {}
            except json.JSONDecodeError:
                parsed = {}
            if isinstance(parsed, dict):
                cli_status = parsed.get("status")
                cli_checks = [check.get("name", "") for check in parsed.get("checks", [])]
            evidence["attestation_via_cli"] = {
                "command": " ".join(
                    part.replace(str(Path(workdir)), "<workdir>") for part in cli_command
                ),
                "exit_code": cli.returncode,
                "status": cli_status,
                "checks": cli_checks,
                "stderr": cli.stderr.strip()[-800:],
                "as_expected": cli.returncode == 0 and cli_status == attestation.PASS,
            }

            # The same command for the owner rather than a stranger: with the
            # container and its key the CLI can compare the claim summary too, so
            # the digest check runs as well. Two paths, one command, and both
            # against the node that mined the chain.
            container_path = cli_dir / "container.xzb"
            key_path = cli_dir / "container.key"
            container_path.write_bytes(bytes(container))
            key_path.write_bytes(key_file.encode_secret_key(secret_key))
            key_path.chmod(0o600)
            owner_command = cli_command + ["--container", str(container_path), "--key", str(key_path)]
            owner = subprocess.run(owner_command, capture_output=True, text=True, timeout=300)
            owner_status = None
            owner_checks: list[str] = []
            try:
                owner_parsed = json.loads(owner.stdout) if owner.stdout.strip() else {}
            except json.JSONDecodeError:
                owner_parsed = {}
            if isinstance(owner_parsed, dict):
                owner_status = owner_parsed.get("status")
                owner_checks = [check.get("name", "") for check in owner_parsed.get("checks", [])]
            evidence["attestation_via_cli_with_the_container"] = {
                "command": " ".join(
                    part.replace(str(Path(workdir)), "<workdir>") for part in owner_command
                ),
                "exit_code": owner.returncode,
                "status": owner_status,
                "checks": owner_checks,
                "stderr": owner.stderr.strip()[-800:],
                "as_expected": owner.returncode == 0 and owner_status == attestation.PASS,
            }

            # Two attestation controls against the node: an anchor of another
            # block, and a signature by a key the verifier was not told to expect.
            attestation_controls = []

            moved_anchor = json.loads(json.dumps(document))
            other_hash = facts.block_hash(anchor - 1) or ("0" * 64)
            moved_anchor["anchor"]["hash"] = other_hash
            moved_result = attestation.verify(
                moved_anchor, expect_public_key=signing_public, claim=claim, chain=facts
            )
            attestation_controls.append(
                {
                    "control": "attestation_of_another_block",
                    "expected_failures": ["signature_verifies", "claim_summary_matches", "anchor_hash_matches"],
                    "status": moved_result.status,
                    "failed_checks": moved_result.failed,
                    "as_expected": {"anchor_hash_matches", "signature_verifies"}.issubset(
                        set(moved_result.failed)
                    ),
                }
            )

            unpinned = attestation.verify(
                document, expect_public_key=other_public, claim=claim, chain=facts
            )
            attestation_controls.append(
                {
                    "control": "attestation_signed_by_another_key",
                    "expected_failures": ["public_key_is_the_expected_one"],
                    "status": unpinned.status,
                    "failed_checks": unpinned.failed,
                    "as_expected": "public_key_is_the_expected_one" in unpinned.failed,
                }
            )

            evidence["attestation_controls"] = attestation_controls
            evidence["attestation_controls_as_expected"] = all(
                item["as_expected"] for item in attestation_controls
            )

            # Five controls. Each changes one thing and must fail at the check
            # named for it; a control that stops failing fails this run.
            controls = []

            def control(name: str, container_bytes: bytes, claim_document: dict | None, report_doc: dict, expect: list[str]):
                if claim_document is not None:
                    container_bytes = container_module.seal(
                        claim_module.wrap(PAYLOAD, claim_module.Claim.from_dict(claim_document)),
                        public_key,
                        container_module.KIND_BACKUP,
                    )
                result = run_check(container_bytes, secret_key, report_doc, facts)
                controls.append(
                    {
                        "control": name,
                        "expected_failures": expect,
                        "status": result.status,
                        "failed_checks": result.failed,
                        "as_expected": set(expect).issubset(set(result.failed)),
                    }
                )

            base = claim.as_dict()

            # 1. The anchor names another block's hash.
            lying = json.loads(json.dumps(base))
            other = facts.block_hash(anchor - 1)
            lying["anchor"]["hash"] = other or ("0" * 64)
            control("anchor_hash_of_another_block", b"", lying, report, ["anchor_hash_matches"])

            # 2. A receipt is claimed at a height its transaction is not in.
            moved = json.loads(json.dumps(base))
            target = moved["addresses"][0]["outputs"][0]
            target["height"] = target["height"] + 1
            control("receipt_at_the_wrong_height", b"", moved, report, ["receipts_are_anchored"])

            # 3. The claim omits the last receipt the wallet holds.
            short = json.loads(json.dumps(base))
            if short["addresses"][0]["outputs"]:
                short["addresses"][0]["outputs"].pop()
            retotal(short)
            control("claim_omits_a_receipt", b"", short, report, ["restored_balances_match_claim"])

            # 4. The claim names another network.
            elsewhere = json.loads(json.dumps(base))
            elsewhere["network"] = "stagenet" if base["network"] != "stagenet" else "testnet"
            control("claim_on_another_network", b"", elsewhere, report, ["network_agrees"])

            # 5. One byte of the container is flipped.
            tampered = bytearray(container)
            tampered[-1] ^= 0x01
            control("tampered_container", bytes(tampered), None, report, ["container_authenticates"])

            # 6. On a chain that hides the amount: one piconero added to a receipt
            # the chain cannot read. The transaction is still in the block at the
            # right height and the block is still right, so the anchor check has
            # nothing to fail on; the restore is what catches it, by decrypting the
            # output with the wallet's own keys. This is the limit of the whole
            # idea, measured rather than asserted.
            if hidden:
                high = json.loads(json.dumps(base))
                target_output = None
                for entry in high["addresses"]:
                    for output in entry["outputs"]:
                        if output["amount_source"] == claim_module.AMOUNT_WALLET:
                            target_output = output
                            break
                    if target_output is not None:
                        break
                target_output["amount_piconero"] = int(target_output["amount_piconero"]) + 1
                retotal(high)
                raised = run_check(
                    container_module.seal(
                        claim_module.wrap(PAYLOAD, claim_module.Claim.from_dict(high)),
                        public_key,
                        container_module.KIND_BACKUP,
                    ),
                    secret_key,
                    report,
                    facts,
                )
                controls.append(
                    {
                        "control": "a_decrypted_amount_one_piconero_high",
                        "expected_failures": ["outputs_recovered", "restored_balances_match_claim"],
                        "status": raised.status,
                        "failed_checks": raised.failed,
                        "as_expected": {
                            "outputs_recovered",
                            "restored_balances_match_claim",
                        }.issubset(set(raised.failed)),
                        # The finding, in one field: the chain did not catch it.
                        "the_chain_did_not_catch_it": "receipts_are_anchored" not in raised.failed,
                    }
                )

            evidence["controls"] = controls
            evidence["controls_as_expected"] = all(item["as_expected"] for item in controls)
            evidence["seconds"] = round(time.time() - started, 1)
            evidence["verdict"] = (
                "pass"
                if passing.status == restorecheck.PASS
                and evidence["controls_as_expected"]
                and attested.status == attestation.PASS
                and evidence["attestation_controls_as_expected"]
                and evidence["attestation_via_cli"]["as_expected"]
                and evidence["attestation_via_cli_with_the_container"]["as_expected"]
                and all(item.get("the_chain_did_not_catch_it", True) for item in evidence["controls"])
                else "fail"
            )
            proves = [
                "the twelve checks run against a node, not only against a written-down record",
                "a detached attestation of the same claim verifies against the node that mined the chain, with no recorded file in the way",
                "an attestation whose anchor is another block's fails against the node, and one signed by a key the verifier was not told to expect fails on the pin",
                "the claim's receipts are anchored in blocks the node shows, at the heights claimed",
                "each negative control still fails at the check named for it on a live chain",
            ]
            does_not = [
                "anything about mainnet or a public network: this chain is a local "
                + ("regtest chain" if ringct else "testnet chain"),
                "an amount the chain cannot show: every amount says whether the chain shows it",
                "when the container was sealed",
                "that the wallet held nothing else, beyond the check that the restore reports no balance outside the claim",
            ]
            if ringct:
                proves.append(
                    "on a chain where RingCT is active, a receipt whose amount is encrypted to the "
                    "wallet's keys is anchored by its transaction and its block, and the claim records "
                    "that amount as wallet-decryption rather than as a chain fact"
                )
                proves.append(
                    "a decrypted amount raised by one piconero is not caught by the chain, which has "
                    "nothing to compare, and is caught by the restore comparison"
                )
                does_not.append(
                    "that the chain confirms an amount on this chain: on it, the amount in a RingCT "
                    "output is the wallet's decryption, and the check that a wrong one fails is the "
                    "restore, not the node"
                )
            evidence["claims"] = {"what_it_proves": proves, "what_it_does_not_prove": does_not}

    # One space of indentation, not two: the evidence file is written through an
    # editor that collapses runs of spaces, and a file whose bytes survive the
    # round trip is worth more than a wider margin.
    text = json.dumps(evidence, indent=1)
    if args.json_out:
        # One trailing newline, so a run's output is byte-for-byte the file a
        # commit carries: the GitHub editor adds one to every file it saves, and
        # without this the committed evidence differed from a fresh run by a byte.
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
    print(json.dumps({key: evidence[key] for key in ("verdict", "chain", "restore", "seconds", "controls_as_expected")}, indent=2))
    for control_item in evidence["controls"]:
        print(
            f"  {control_item['control']}: {control_item['status']} "
            f"failed={control_item['failed_checks']} as_expected={control_item['as_expected']}"
        )
    return 0 if evidence["verdict"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
