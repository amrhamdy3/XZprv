# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Demonstrate a restore attestation: signed once, checked by someone else.

This is the third stage's showable artifact and, like the other demos here, it
says what it is in its own fields: synthetic, no funds, no node, no wallet. What
it shows is the shape of the claim that a stranger can check - an attestation, the
signer's public key, and a chain - and the ways it fails when any of the three is
not what it says.

Two of the cases are the ones worth reading:

* ``stranger_with_only_the_attestation`` runs the verifier with no claim and no
  expected key, which is what a third party has. It passes, and its notes say
  exactly which checks did not run, so nobody can read it as more than it is.
* ``research_scheme`` puts a scheme this build does not implement into the
  document. It is refused with the reason ``xzprv.crypto`` gives for that scheme,
  not with a new opinion invented here.

    python3 scripts/restore_attestation_demo.py --json-out evidence/restore-attestation-demo.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from xzprv import attestation, restorecheck  # noqa: E402
from xzprv.backup import claim as claim_module  # noqa: E402
from xzprv.backup import container as container_module  # noqa: E402
from xzprv.backup import hybrid  # noqa: E402

TX1 = "1" * 64
TX2 = "2" * 64
TX3 = "3" * 64
BLOCK60 = "b" * 64
BLOCK70 = "c" * 64
ANCHOR_HASH = "a" * 64

WALLET_BYTES = b'{"format":"xzprv-wallet-export","version":1,"address":"SYNTH-WALLET-0001"}'


def claim_document() -> dict:
    return {
        "schema": claim_module.SCHEMA,
        "network": "testnet",
        "software": "xzprv restore_attestation_demo",
        "anchor": {"height": 75, "hash": ANCHOR_HASH},
        "sealed_at": "2026-12-25T22:00:00Z",
        "addresses": [
            {
                "index": 0,
                "address": "SYNTH-PRIMARY-0001",
                "outputs": [
                    {"txid": TX1, "index": 0, "height": 60, "amount_piconero": 500,
                     "amount_source": claim_module.AMOUNT_VISIBLE}
                ],
            },
            {
                "index": 1,
                "address": "SYNTH-SUBADDRESS-0001-1",
                "outputs": [
                    {"txid": TX2, "index": 0, "height": 70, "amount_piconero": 300,
                     "amount_source": claim_module.AMOUNT_WALLET}
                ],
            },
        ],
    }


def chain_document() -> dict:
    return {
        "network": "testnet",
        "blocks": {
            "60": {"hash": BLOCK60, "txids": [TX1]},
            "70": {"hash": BLOCK70, "txids": [TX2]},
            "75": {"hash": ANCHOR_HASH, "txids": [TX3]},
        },
    }


def case(name: str, report: attestation.Report, expect: str) -> dict:
    """One case, with the checks that ran and whether the outcome is the expected one."""

    return {
        "case": name,
        "expected": expect,
        "status": report.status,
        "failed_checks": report.failed,
        "checks_run": [check.name for check in report.checks],
        "as_expected": report.status == expect,
        "notes": list(report.notes),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="demonstrate a restore attestation")
    parser.add_argument("--json-out", default=None, help="write the evidence here")
    args = parser.parse_args(argv)

    started = time.time()
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        claim = claim_module.Claim.from_dict(claim_document())
        chain = restorecheck.RecordedChain.from_dict(chain_document())

        public_key, secret_key = hybrid.kem_generate()
        container = container_module.seal(
            claim_module.wrap(WALLET_BYTES, claim), public_key, container_module.KIND_BACKUP
        )
        (work / "wallet.xzprv").write_bytes(container)
        # The claim the attestation is about is read back out of the sealed container
        # file that was just written, not out of the bytes still in memory, so the
        # path a real user takes is the path this demo takes.
        written = container_module.read_container_file(work / "wallet.xzprv")
        sealed_claim = attestation.claim_from_container(written, secret_key)

        signing_secret = os.urandom(attestation.KEY_LENGTH)
        signing_public = attestation.public_key_of(signing_secret)
        other_public = attestation.public_key_of(os.urandom(attestation.KEY_LENGTH))
        document = attestation.attest(
            sealed_claim,
            signing_secret,
            software=f"xzprv {__import__('xzprv').__version__} (synthetic demo)",
            created_at="2026-12-25T22:05:00Z",
        )
        (work / "attestation.json").write_text(json.dumps(document, indent=2, sort_keys=True), encoding="utf-8")

        cases = []
        cases.append(
            case(
                "everything_supplied",
                attestation.verify(document, expect_public_key=signing_public, claim=sealed_claim, chain=chain),
                attestation.PASS,
            )
        )
        cases.append(
            case(
                "the_container_holds_the_attested_claim",
                attestation.verify(document, expect_public_key=signing_public, claim=claim, chain=chain),
                attestation.PASS,
            )
        )
        cases.append(
            case(
                "stranger_with_only_the_attestation",
                attestation.verify(document, chain=chain),
                attestation.PASS,
            )
        )

        tampered = json.loads(json.dumps(document))
        signature = bytearray.fromhex(tampered["signature"])
        signature[0] ^= 0x01
        tampered["signature"] = bytes(signature).hex()
        cases.append(
            case(
                "tampered_signature",
                attestation.verify(tampered, expect_public_key=signing_public, claim=claim, chain=chain),
                attestation.FAIL,
            )
        )

        moved = json.loads(json.dumps(document))
        moved["anchor"] = {"height": 75, "hash": "d" * 64}
        cases.append(
            case(
                "anchor_of_another_block",
                attestation.verify(moved, expect_public_key=signing_public, claim=claim, chain=chain),
                attestation.FAIL,
            )
        )

        bigger = json.loads(json.dumps(document))
        bigger["receipts"][0]["amount_piconero"] = 5000
        cases.append(
            case(
                "amount_changed",
                attestation.verify(bigger, expect_public_key=signing_public, claim=claim, chain=chain),
                attestation.FAIL,
            )
        )

        cases.append(
            case(
                "signed_by_another_key",
                attestation.verify(document, expect_public_key=other_public, claim=claim, chain=chain),
                attestation.FAIL,
            )
        )

        research = json.loads(json.dumps(document))
        research["scheme"] = "ml-dsa-65"
        cases.append(
            case(
                "research_scheme",
                attestation.verify(research, expect_public_key=signing_public, claim=claim, chain=chain),
                attestation.FAIL,
            )
        )

        other_network = restorecheck.RecordedChain.from_dict({**chain_document(), "network": "mainnet"})
        cases.append(
            case(
                "chain_of_another_network",
                attestation.verify(document, expect_public_key=signing_public, claim=claim, chain=other_network),
                attestation.FAIL,
            )
        )

        other_claim = claim_module.Claim.from_dict(
            {**claim_document(), "sealed_at": "2026-12-25T22:30:00Z"}
        )
        cases.append(
            case(
                "a_claim_that_is_not_the_one_attested",
                attestation.verify(document, expect_public_key=signing_public, claim=other_claim, chain=chain),
                attestation.FAIL,
            )
        )

        evidence = {
            "what": "a restore attestation, signed once and checked without the wallet",
            "synthetic": True,
            "funds": "none: every address and receipt here is made up",
            "chain": "a record of what a node would answer, not a node: no network was contacted",
            "node_contacted": False,
            "scheme": document["scheme"],
            "scheme_note": "the one scheme this build implements is Ed25519; an attestation is exactly that strong",
            "canonical_bytes_signed": len(attestation.canonical_bytes(document)),
            "claim_digest_fingerprint": document["claim_digest"][:16],
            "public_key_fingerprint": signing_public.hex()[:16],
            "claim_read_from_container": True,
            "attestation_bytes": len((work / "attestation.json").read_bytes()),
            "cases": cases,
            "cases_as_expected": all(item["as_expected"] for item in cases),
            "seconds": round(time.time() - started, 2),
            "claims": {
                "what_it_proves": [
                    "the key that signed the document signed exactly these bytes: digest, anchor, addresses and receipts",
                    "the claim the attestation is about was read back out of the sealed container, and the claim the verifier is handed is the one the attestation names",
                    "each attested receipt's transaction is in the block the chain shows at its height",
                    "a third party with the attestation, the public key and a chain can check all of that without the container or the wallet",
                ],
                "what_it_does_not_prove": [
                    "who the key belongs to: a signature proves a key signed, not that the key is the person you think",
                    "that the wallet held nothing else, beyond the check that the restore reported no balance outside the claim",
                    "when the container was sealed, or when the attestation was made: created_at is the signer's own note",
                    "an amount on a chain where amounts are hidden, which stays the wallet's decryption",
                    "anything post-quantum: the signature is Ed25519, and this build implements no post-quantum scheme",
                ],
            },
        }
        evidence["verdict"] = "pass" if evidence["cases_as_expected"] else "fail"

    text = json.dumps(evidence, indent=2)
    if args.json_out:
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
    print(json.dumps({key: evidence[key] for key in ("verdict", "scheme", "canonical_bytes_signed", "seconds", "cases_as_expected")}, indent=2))
    for item in evidence["cases"]:
        print(f"  {item['case']}: {item['status']} failed={item['failed_checks']} as_expected={item['as_expected']}")
    return 0 if evidence["verdict"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
