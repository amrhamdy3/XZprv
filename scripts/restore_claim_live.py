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
node, an amount the chain cannot show, or the sealing time. The chain is a
throwaway local testnet chain, the wallet is throwaway, and no coin exists.

    python3 scripts/restore_claim_live.py --monero-bin /path/to/monero-binaries \
        --json-out evidence/restore-claim-live.json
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
from xzprv.live.xmr_testnet import LiveHarnessError, LocalMoneroChain  # noqa: E402

# Every address and every receipt in this run is made on a throwaway chain, and
# the payload is a fingerprint of the seed, never the seed.
PAYLOAD = b'{"format":"xzprv-restore-claim-live","note":"throwaway testnet wallet"}'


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


def address_of(chain: LocalMoneroChain, minor: int) -> str:
    return str(rpc(chain.wallet_port, "get_address", {"account_index": 0, "address_index": minor})["address"])


def amount_is_visible(chain: LocalMoneroChain, txid: str, index: int) -> bool:
    """Whether the chain itself shows this output's amount.

    On a young chain a coinbase output carries its amount in the clear, so the
    chain can show it. Where it cannot, the claim says the amount is the wallet's
    decryption and the report says so too.
    """

    detail = rpc_plain(
        chain.daemon_port,
        "get_transactions",
        {"txs_hashes": [txid], "decode_as_json": True, "split_transactions": False},
    )
    txs = detail.get("txs") or []
    if not txs:
        return False
    decoded = json.loads(txs[0]["as_json"])
    vout = decoded.get("vout") or []
    if index >= len(vout):
        return False
    return bool(int(vout[index].get("amount", 0) or 0))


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


def receipts_of(chain: LocalMoneroChain) -> list[dict]:
    """What the wallet says it received, with the output index the claim needs."""

    incoming = chain.wallet_transfers().get("in") or []
    receipts = []
    for entry in incoming:
        subaddr = entry.get("subaddr_index") or {}
        receipts.append(
            {
                "txid": str(entry["txid"]),
                "index": 0,  # a coinbase transaction on this chain has one output
                "height": int(entry["height"]),
                "amount_piconero": int(entry["amount"]),
                "minor": int(subaddr.get("minor", 0)),
                "txid_short": str(entry["txid"])[:16],
            }
        )
    receipts.sort(key=lambda item: (item["height"], item["txid"]))
    return receipts


def claim_from_chain(chain: LocalMoneroChain, receipts: list[dict], network: str, anchor: int, anchor_hash: str):
    """The claim: addresses, receipts, and the block the statement is anchored to."""

    by_minor: dict[int, list[dict]] = {}
    for receipt in receipts:
        by_minor.setdefault(receipt["minor"], []).append(receipt)
    addresses = []
    for minor in sorted(by_minor):
        outputs = []
        for receipt in by_minor[minor]:
            visible = amount_is_visible(chain, receipt["txid"], receipt["index"])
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
        balance = rpc(
            chain.wallet_port, "get_balance", {"account_index": 0, "address_indices": [minor]}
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
                "balance_piconero": int(balance["balance"]),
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="run the restore claim's checks against a local node")
    parser.add_argument("--monero-bin", required=True, help="directory holding monerod and monero-wallet-rpc")
    parser.add_argument("--blocks", type=int, default=70, help="blocks to mine before the claim is sealed")
    parser.add_argument("--json-out", default=None, help="write the evidence here")
    parser.add_argument("--workdir", default=None, help="where the throwaway chain lives")
    args = parser.parse_args(argv)

    binary = Path(args.monero_bin).expanduser().resolve()
    started = time.time()
    evidence: dict[str, Any] = {
        "what": "the restore claim's twelve checks, against a node this build mined",
        "synthetic": True,
        "funds": "none: a throwaway local testnet chain and a throwaway wallet",
        "network": "testnet",
        "public_network_contacted": False,
        "monero_binaries": versions(binary),
    }

    with tempfile.TemporaryDirectory(prefix="xzprv-claim-") as scratch:
        workdir = args.workdir or scratch
        with LocalMoneroChain(binary, workdir) as chain:
            address = chain.create_wallet("miner")
            tip_count = chain.mine(address, args.blocks)
            # Let the miner finish before anything is read: a block that lands
            # after the claim is sealed would make the restore hold more than the
            # claim says, and the run would fail on its own race.
            quiesce(chain)
            chain.refresh_wallet()
            receipts = receipts_of(chain)
            if not receipts:
                raise LiveHarnessError("the wallet received nothing, so there is no claim to make")

            facts = DaemonChain(f"127.0.0.1:{chain.daemon_port}")
            info = facts.info()
            anchor = info.tip_height
            anchor_hash = facts.block_hash(anchor)
            if anchor_hash is None:
                raise LiveHarnessError(f"the node has no block at its own tip {anchor}")

            claim = claim_from_chain(chain, receipts, info.network, anchor, anchor_hash)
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
                chain.refresh_wallet()
                receipts = receipts_of(chain)
                claim = claim_from_chain(chain, receipts, info.network, anchor, anchor_hash)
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
            evidence["claim"] = claim.as_dict()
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
                else "fail"
            )
            evidence["claims"] = {
                "what_it_proves": [
                    "the twelve checks run against a node, not only against a written-down record",
                    "a detached attestation of the same claim verifies against the node that mined the chain, with no recorded file in the way",
                    "an attestation whose anchor is another block's fails against the node, and one signed by a key the verifier was not told to expect fails on the pin",
                    "the claim's receipts are anchored in blocks the node shows, at the heights claimed",
                    "each negative control still fails at the check named for it on a live chain",
                ],
                "what_it_does_not_prove": [
                    "anything about mainnet or a public network: this chain is a local testnet chain",
                    "an amount the chain cannot show: every amount says whether the chain shows it",
                    "when the container was sealed",
                    "that the wallet held nothing else, beyond the check that the restore reports no balance outside the claim",
                ],
            }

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
