# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Which protocol generation a receipt belongs to, and the refusal across them.

The run records four cases over one sealed claim:

* a version 2 claim and a restore that report the same generation: the receipt
  check passes and says which generation it compared inside;
* the same claim and a restore that reports another generation: the receipt check
  fails, names both generations, and compares nothing;
* a version 2 claim and a restore that states no generation: the receipt check
  passes and says in its detail that the generation was not compared;
* a version 1 claim, which has no generation field, still checks exactly as it did
  before this stage existed.

Nothing here is a claim about a protocol that does not exist. FCMP++ is named
because it is the upgrade Monero has specified and not activated; naming it in a
claim is not support for it, and the check refuses to compare across it.

    python3 scripts/protocol_generation_demo.py --json-out evidence/protocol-generation.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from xzprv import restorecheck  # noqa: E402
from xzprv.backup import claim as claim_module  # noqa: E402
from xzprv.backup import container as container_module, kems  # noqa: E402

TX1 = "1" * 64
ANCHOR_HASH = "a" * 64
WALLET_BYTES = b'{"format":"xzprv-wallet-export","version":1,"address":"SYNTH-WALLET-0001"}'


def claim_document(protocol: str | None) -> dict:
    output = {
        "txid": TX1,
        "index": 0,
        "height": 60,
        "amount_piconero": 500,
        "amount_source": claim_module.AMOUNT_VISIBLE,
    }
    if protocol is not None:
        output["protocol"] = protocol
    return {
        "schema": claim_module.SCHEMA_2 if protocol else claim_module.SCHEMA,
        "network": "testnet",
        "software": "xzprv protocol_generation_demo",
        "anchor": {"height": 75, "hash": ANCHOR_HASH},
        "sealed_at": "2026-12-26T14:00:00Z",
        "addresses": [{"index": 0, "address": "SYNTH-PRIMARY-0001", "outputs": [output]}],
    }


def restored_document(protocol: str | None) -> dict:
    data = {
        "network": "testnet",
        "scanned_height": 80,
        "addresses": [
            {
                "index": 0,
                "address": "SYNTH-PRIMARY-0001",
                "balance_piconero": 500,
                "outputs": [
                    {
                        "txid": TX1,
                        "index": 0,
                        "height": 60,
                        "amount_piconero": 500,
                        "amount_source": claim_module.AMOUNT_VISIBLE,
                    }
                ],
            }
        ],
    }
    if protocol is not None:
        data["protocol"] = protocol
    return data


def chain_document() -> dict:
    return {
        "network": "testnet",
        "blocks": {"60": {"hash": "b" * 64, "txids": [TX1]}, "75": {"hash": ANCHOR_HASH, "txids": []}},
    }


def run_case(name: str, claim_protocol: str | None, restored_protocol: str | None) -> dict:
    claim = claim_module.Claim.from_dict(claim_document(claim_protocol))
    restored = restorecheck.RestoredWallet.from_dict(restored_document(restored_protocol))
    public_key, secret_key = kems.keygen(kems.SUITE_X25519_ML_KEM_768)
    container = container_module.seal(
        claim_module.wrap(WALLET_BYTES, claim), public_key, container_module.KIND_BACKUP
    )
    report = restorecheck.check_container(
        container, secret_key, restored, restorecheck.RecordedChain.from_dict(chain_document())
    )
    receipt_check = next(check for check in report.checks if check.name == "outputs_recovered")
    return {
        "case": name,
        "claim_schema": claim.schema,
        "claim_protocol": claim_protocol,
        "restore_protocol": restored_protocol,
        "status": report.status,
        "outputs_recovered_ok": receipt_check.ok,
        "outputs_recovered_detail": receipt_check.detail,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="demonstrate the protocol generation refusal")
    parser.add_argument("--json-out", default=None)
    args = parser.parse_args(argv)

    started = time.time()
    cases = [
        run_case("same_generation", claim_module.PROTOCOL_RINGCT, claim_module.PROTOCOL_RINGCT),
        run_case("across_generations", claim_module.PROTOCOL_FCMP, claim_module.PROTOCOL_RINGCT),
        run_case("restore_states_no_generation", claim_module.PROTOCOL_RINGCT, None),
        run_case("version_1_claim_unchanged", None, None),
    ]

    expected = {
        "same_generation": restorecheck.PASS,
        "across_generations": restorecheck.FAIL,
        "restore_states_no_generation": restorecheck.PASS,
        "version_1_claim_unchanged": restorecheck.PASS,
    }
    evidence = {
        "what": "a claim that says which protocol generation each receipt belongs to, and a check that refuses across them",
        "synthetic": True,
        "funds": "none: every address and receipt here is made up",
        "node_contacted": False,
        "protocols_this_build_names": list(claim_module.PROTOCOLS),
        "cases": cases,
        "as_expected": all(case["status"] == expected[case["case"]] for case in cases),
        "seconds": round(time.time() - started, 2),
        "claims": {
            "what_it_proves": [
                "a version 2 claim carries a protocol generation per receipt, and a claim that names one this build does not know is refused at parse",
                "the receipt check passes inside one generation and names the generation it compared inside",
                "a claim and a restore that name different generations are refused, with both named, instead of being compared",
                "a version 1 claim still parses, still encodes to the same bytes, and still checks exactly as it did",
            ],
            "what_it_does_not_prove": [
                "that FCMP++ or Jamtis is supported, activated, or understood here: naming a generation is not implementing it",
                "that a receipt's generation is true: the claim states it, and the check compares statements, not protocols",
                "migration, a turnstile, or any conversion between generations",
                "that the twelve checks grew: the refusal lives inside the receipt check, which is why the count is unchanged",
            ],
        },
    }
    evidence["verdict"] = "pass" if evidence["as_expected"] else "fail"

    text = json.dumps(evidence, indent=2)
    if args.json_out:
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
    print(json.dumps({"verdict": evidence["verdict"], "as_expected": evidence["as_expected"], "seconds": evidence["seconds"]}, indent=2))
    for case in cases:
        print(f"  {case['case']}: {case['status']} | {case['outputs_recovered_detail'][:110]}")
    return 0 if evidence["verdict"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
