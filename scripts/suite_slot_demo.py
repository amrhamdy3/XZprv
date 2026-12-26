# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Show the key agreement as a slot: two suites, one reader, one claim.

What this records, and what it is careful not to:

* two containers over the same claim, one per suite, each opened by the same
  reader, with the claim's bytes identical inside both;
* the restore check reporting the same twelve checks for both;
* a refusal when one suite's key is offered the other suite's container.

It records **no secret**: keys are generated, used and thrown away inside the run,
and the file carries a fingerprint, lengths, versions and check names. Suite 2 is
not a recommendation; it is there to show the slot is a slot.

    python3 scripts/suite_slot_demo.py --json-out evidence/suite-slot.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from xzprv import restorecheck  # noqa: E402
from xzprv.backup import claim as claim_module  # noqa: E402
from xzprv.backup import container as container_module  # noqa: E402
from xzprv.backup import format as container_format, kems, keys  # noqa: E402
from xzprv.backup.errors import BackupError  # noqa: E402

TX1 = "1" * 64
TX2 = "2" * 64
ANCHOR_HASH = "a" * 64
WALLET_BYTES = b'{"format":"xzprv-wallet-export","version":1,"address":"SYNTH-WALLET-0001"}'


def claim_document() -> dict:
    return {
        "schema": claim_module.SCHEMA,
        "network": "testnet",
        "software": "xzprv suite_slot_demo",
        "anchor": {"height": 75, "hash": ANCHOR_HASH},
        "sealed_at": "2026-12-26T08:00:00Z",
        "addresses": [
            {
                "index": 0,
                "address": "SYNTH-PRIMARY-0001",
                "outputs": [
                    {"txid": TX1, "index": 0, "height": 60, "amount_piconero": 500,
                     "amount_source": claim_module.AMOUNT_VISIBLE}
                ],
            }
        ],
    }


def restored_document() -> dict:
    return {
        "network": "testnet",
        "scanned_height": 80,
        "addresses": [
            {
                "index": 0,
                "address": "SYNTH-PRIMARY-0001",
                "balance_piconero": 500,
                "outputs": [
                    {"txid": TX1, "index": 0, "height": 60, "amount_piconero": 500,
                     "amount_source": claim_module.AMOUNT_VISIBLE}
                ],
            }
        ],
    }


def chain_document() -> dict:
    return {
        "network": "testnet",
        "blocks": {
            "60": {"hash": "b" * 64, "txids": [TX1]},
            "75": {"hash": ANCHOR_HASH, "txids": [TX2]},
        },
    }


def verdict_of(evidence: dict) -> str:
    """Whether every part of the claim holds, from the evidence alone.

    Every part has to hold on its own: the payload, the claim read back, the same
    digest in both containers, a passing restore check of exactly twelve checks in
    both, and both cross-suite attempts refused. Two suites agreeing on a failure
    is not a pass, which is why each row's check status is required and not merely
    the agreement between the two.

    A function rather than an expression at the bottom of main() so the verdict
    can be tested without generating two key pairs and two containers: it is the
    part that decides whether the evidence file says pass.
    """

    suites = evidence["suites"]
    cross = evidence["cross_suite_attempts"]
    return (
        "pass"
        if all(row["payload_is_the_wallet"] and row["claim_read_back_is_the_original"] for row in suites)
        and evidence["claim_digests_identical_across_suites"]
        and evidence["restore_check_identical_across_suites"]
        and all(
            row["restore_check_status"] == restorecheck.PASS
            and len(row["restore_check_checks"]) == len(restorecheck.CHECK_MEANINGS)
            and all(ok for _name, ok in row["restore_check_checks"])
            for row in suites
        )
        and all(not item["opened"] and item.get("names_both_suites") for item in cross)
        else "fail"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="demonstrate the key-agreement slot")
    parser.add_argument("--json-out", default=None)
    args = parser.parse_args(argv)

    started = time.time()
    claim = claim_module.Claim.from_dict(claim_document())
    restored = restorecheck.RestoredWallet.from_dict(restored_document())
    chain = restorecheck.RecordedChain.from_dict(chain_document())

    suites = []
    keys_by_suite = {}
    containers = {}
    for suite_id in (kems.SUITE_X25519_ML_KEM_768, kems.SUITE_X25519_HQC_128):
        suite = kems.suite_for(suite_id)
        public_key, secret_key = kems.keygen(suite_id)
        keys_by_suite[suite_id] = secret_key
        container = container_module.seal(
            claim_module.wrap(WALLET_BYTES, claim), public_key, container_module.KIND_BACKUP
        )
        containers[suite_id] = container
        parsed = container_format.parse_header(container)
        envelope = container_module.open_container(container, secret_key)
        read_back, payload = claim_module.unwrap(envelope)
        report = restorecheck.check_container(container, secret_key, restored, chain)
        key_file = keys.encode_secret_key(secret_key)
        suites.append(
            {
                "suite_id": suite_id,
                "suite": suite.name,
                "agreement": suite.display,
                "status": suite.status,
                "container_version": parsed["version"],
                "container_format": parsed["format"],
                "container_bytes": len(container),
                "overhead_bytes": len(container) - len(WALLET_BYTES),
                "key_file_bytes": len(key_file),
                "key_file_version": key_file[len(keys.MAGIC)],
                "sealed_to_fingerprint": container_format.fingerprint(public_key),
                "payload_is_the_wallet": payload == WALLET_BYTES,
                "claim_bytes": len(claim_module.encode_claim(read_back)),
                "claim_digest": hashlib.sha256(claim_module.encode_claim(read_back)).hexdigest(),
                "claim_read_back_is_the_original": claim_module.encode_claim(read_back)
                == claim_module.encode_claim(claim),
                "restore_check_status": report.status,
                "restore_check_checks": [(check.name, check.ok) for check in report.checks],
            }
        )

    cross = []
    for opener, container_suite in (
        (kems.SUITE_X25519_HQC_128, kems.SUITE_X25519_ML_KEM_768),
        (kems.SUITE_X25519_ML_KEM_768, kems.SUITE_X25519_HQC_128),
    ):
        try:
            container_module.open_container(containers[container_suite], keys_by_suite[opener])
            cross.append({"opened": True, "key_suite": opener, "container_suite": container_suite})
        except BackupError as exc:
            reason = str(exc)
            # The claim is that the refusal names both suites, so the check is that
            # it does, not merely that something refused.
            cross.append(
                {
                    "opened": False,
                    "key_suite": opener,
                    "container_suite": container_suite,
                    "reason": reason,
                    "names_both_suites": str(opener) in reason and str(container_suite) in reason,
                }
            )

    claim_digests = {row["claim_digest"] for row in suites}
    checks = {tuple(row["restore_check_checks"]) for row in suites}
    evidence = {
        "what": "the key agreement as a suite slot: two suites, one reader, one claim",
        "synthetic": True,
        "funds": "none: every address and receipt here is made up",
        "node_contacted": False,
        "suites": suites,
        "cross_suite_attempts": cross,
        "claim_digests_identical_across_suites": len(claim_digests) == 1,
        "restore_check_identical_across_suites": len(checks) == 1,
        "seconds": round(time.time() - started, 2),
        "claims": {
            "what_it_proves": [
                "a second post-quantum key agreement plugs in as a suite identifier and a container version, without changing the reader above it",
                "the claim inside the container is byte-identical whichever suite sealed it, and the twelve restore checks report the same result for both",
                "a key from one suite does not open a container from another, and the refusal names both suites",
                "containers written for suite 1 are still version 1, so the implementations that read them today are unaffected",
            ],
            "what_it_does_not_prove": [
                "that HQC-128, or ML-KEM-768, is safe, reviewed, or chosen: a suite is a number in a header and a name in a document",
                "anything about Monero's protocol: no wallet, no chain and no network is involved",
                "that a third party implementation reads version 2: only this build is tested",
                "that a post-quantum key agreement makes a wallet post-quantum, which it does not",
            ],
        },
    }
    evidence["verdict"] = verdict_of(evidence)

    text = json.dumps(evidence, indent=2)
    if args.json_out:
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
    print(json.dumps({key: evidence[key] for key in ("verdict", "claim_digests_identical_across_suites", "restore_check_identical_across_suites", "seconds")}, indent=2))
    for row in suites:
        print(
            f"  suite {row['suite_id']} {row['suite']}: container v{row['container_version']}, "
            f"{row['container_bytes']} bytes, {row['restore_check_status']}"
        )
    for item in cross:
        print(f"  cross: key {item['key_suite']} -> container {item['container_suite']}: opened={item['opened']}")
    return 0 if evidence["verdict"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
