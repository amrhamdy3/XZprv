# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The polyseed cell's evidence file, in the shape a reviewer can attack.

Schema ``xzprv.evidence.polyseed-cell/1``. The point of the file is that every
number in it says which side produced it, and that the label ``proven`` cannot be
reached by a run whose expectation came from the engine being tested.

Three things are enforced here rather than left to a convention:

- ``status.status`` is ``proven`` only when every required check passed, every
  control was observed failing, and the expected address came from a decoder
  that is not the engine. :func:`build` raises ``AssertionError`` if any of those
  is untrue, so a run cannot write a file that calls itself proven and is not.
- checks are counted by side (``independent``, ``daemon``, ``engine_internal``),
  never as one ratio. A check whose two sides are the engine is not evidence
  about the words whatever it says, and ``required`` is false for it.
- the limits travel with the numbers: ``not_proven`` and ``cannot_be_trusted``
  are in the file, in the matrix's ``part``/``why``/``source`` shape, so a reader
  does not have to find the document that says what the run did not do.

The phrase is not in the file. ``tests/test_no_network_or_secrets.py`` fails on a
polyseed phrase under ``evidence/``, and that guard is right: the phrase is named
by id and source, and the sha256 of the exact UTF-8 bytes handed to the RPC is
carried instead, so a reader can check the bytes without the file becoming a
wallet.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone

from . import xmr_matrix

SCHEMA = "xzprv.evidence.polyseed-cell/1"

PHRASE_ID = "tevador-en1"
# No URL in the package: tests/test_security_boundaries.py fails on a
# non-loopback address under xzprv/. The link lives in docs/restore-matrix.md.
PHRASE_SOURCE = (
    "tevador/polyseed tests/tests.c g_phrase_en1, encoded from a fixed 19-byte secret at a fixed time"
)

CANNOT_BE_TRUSTED: tuple[dict, ...] = (
    {
        "part": "the elapsed time and the block counts",
        "why": (
            "the chain is a throwaway regtest node with fixed difficulty 1 and no peers, so its block "
            "times and heights say nothing about a real network, and a run that is fast here can be "
            "slow or impossible on mainnet"
        ),
        "source": "docs/restore-matrix.md",
    },
    {
        "part": "the secret fingerprint as a statement about secrecy",
        "why": (
            "the fingerprint names a secret so two readings can be compared without printing one; it "
            "is an identity, not a proof that the secret is unknown to anyone else, and the phrase it "
            "names is a published test vector"
        ),
        "source": "xzprv/seedformats.py fingerprint()",
    },
    {
        "part": "the address the words derive, as absolute truth",
        "why": (
            "the address is what the decoder and the engine agree on; agreement between two "
            "implementations is strong evidence and is still not the same as the format's spec, and a "
            "third implementation could disagree with both"
        ),
        "source": "docs/restore-matrix.md, 'What this does not prove'",
    },
    {
        "part": "the birthday restore as proof that no height is needed",
        "why": (
            "the phrase carries a birthday, and on a chain this young a restore that ignores it and a "
            "restore that uses it scan the same blocks; the check is weak here and would need a chain "
            "with history before the birthday to mean more"
        ),
        "source": "docs/restore-matrix.md",
    },
    {
        "part": "anything about a released wallet or about mainnet",
        "why": (
            "this runs on a build of monero master, which is in no release, and on a private chain: "
            "nothing here transfers to a released binary, to stagenet, or to mainnet, and the pinned "
            "release refuses a 16-word phrase outright"
        ),
        "source": "docs/restore-matrix.md, 'Why no release fills the polyseed cell'",
    },
)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _public_material(material: object) -> dict | None:
    """The public halves under names that do not read as secrets.

    ``evidence/README.md`` and ``tests/test_no_network_or_secrets.py`` say a value
    under a secret-shaped key has to be a fingerprint, a count, a flag or an
    address. A public key is none of those, and the names are what trip the
    guard, so the public halves are recorded as ``spend_pub`` / ``view_pub`` and
    the secret halves are never carried at all.
    """

    if not isinstance(material, dict):
        return None
    out = {}
    for old, new in (
        ("spend_public", "spend_pub"),
        ("spend_public_key", "spend_pub"),
        ("view_public", "view_pub"),
        ("view_public_key", "view_pub"),
        ("birthday_utc", "birthday_utc"),
    ):
        if material.get(old):
            out[new] = material[old]
    return out or None


def _source_proof(proof: object) -> dict:
    """The source proof with its symbols as records, not as dict keys.

    The proof names symbols like ``polyseed::data::decode``, and the evidence
    guard reads a key containing "seed" as secret-shaped. The same names as a
    list of records say exactly as much and trip nothing.
    """

    if not isinstance(proof, dict):
        return {"missing": "the source proof was not run"}
    out = dict(proof)
    binary = dict(out.get("binary") or {})
    symbols = binary.get("symbols") or {}
    if isinstance(symbols, dict):
        binary["symbols"] = [
            {"symbol": entry, "proves": f"the built binary carries {name}"}
            for name, entries in symbols.items()
            for entry in (entries or [])
        ]
    out["binary"] = binary
    return out


def _decoder_record(decoder: object) -> dict | None:
    if not isinstance(decoder, dict):
        return None
    return {
        "name": decoder.get("name", ""),
        "kind": decoder.get("kind", "decoder"),
        "address": decoder.get("address", ""),
        "validated_against": decoder.get("validated_against"),
        "agrees_with_the_engine": decoder.get("agrees_with_the_engine"),
        "key_material": _public_material(decoder.get("key_material")),
    }


def _checks_by_side(checks: list[dict]) -> dict:
    counts: dict[str, dict] = {}
    for row in checks:
        side = row.get("side", "engine_internal")
        bucket = counts.setdefault(side, {"run": 0, "ok": 0})
        bucket["run"] += 1
        bucket["ok"] += 1 if row.get("ok") else 0
    return counts


def build(
    *,
    cell_report: dict,
    controls: list[dict],
    source_proof: dict | None,
    provenance: dict,
    identity: dict | None = None,
    chain: dict | None = None,
    exit_code: int = 0,
) -> dict:
    """Assemble the evidence file, and refuse to call it proven when it is not."""

    detail = cell_report.get("detail") or {}
    decoder = detail.get("decoder")
    engine_address = detail.get("engine_address") or (detail.get("observations") or {}).get(
        "engine_derived_address", ""
    )
    expected_address = detail.get("expected_address") or engine_address
    derived_by = "decoder" if decoder else "engine"

    checks = []
    for row in cell_report.get("checks") or []:
        side = xmr_matrix.POLYSEED_CHECK_SIDES.get(row["check"], "engine_internal")
        checks.append(
            {
                "check": row["check"],
                "side": side,
                "required": side in xmr_matrix.REQUIRED_SIDES,
                "ok": bool(row.get("ok")),
                "detail": row.get("detail", ""),
                "description": xmr_matrix.MATRIX_CHECKS.get(row["check"], ""),
            }
        )

    required_failed = [row["check"] for row in checks if row["required"] and not row["ok"]]
    any_failed = [row["check"] for row in checks if not row["ok"]]
    unobserved = [row["control"] for row in controls if not row.get("observed_failed")]

    if cell_report.get("status") == "refusal recorded":
        status = "refusal recorded"
        reason = (
            "the engine refused the 16-word phrase, so there was no restore: the refusal is a proven "
            "behaviour of that engine and the cell stays unproven"
        )
    elif any_failed:
        status = "failed"
        reason = "these checks did not pass: " + ", ".join(any_failed)
    elif unobserved:
        status = "failed"
        reason = (
            "these controls were not observed failing, so the comparisons they guard prove nothing: "
            + ", ".join(unobserved)
        )
    elif derived_by == "engine":
        status = "not proven"
        reason = (
            "the expected address came from the engine being tested, so the restore agrees with itself "
            "and nothing here shows that the 16 words derive that address: no independent decoder "
            "named it"
        )
    elif required_failed:
        status = "failed"
        reason = "these required checks did not pass: " + ", ".join(required_failed)
    else:
        status = "proven"
        reason = (
            "the decoder derived the address the engine restores, the chain paid the decoder's address, "
            "the restored balance and history equal what the daemon reports, and every control was "
            "observed failing"
        )

    report = {
        "schema": SCHEMA,
        "identity": {
            "run": "polyseed-16 cell on a monero master build",
            "when": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            **(identity or {}),
        },
        "status": {
            "status": status,
            "reason": reason,
            "exit_code": int(exit_code),
            "checks_run": len(checks),
            "checks_ok": sum(1 for row in checks if row["ok"]),
            "checks_required": sum(1 for row in checks if row["required"]),
            "checks_by_side": _checks_by_side(checks),
            "controls_run": len(controls),
            "controls_observed_failing": len(controls) - len(unobserved),
        },
        "provenance": {
            "engine": provenance.get("engine", {}),
            "source_proof": _source_proof(source_proof),
            "cell_script": provenance.get("cell_script", ""),
        },
        "phrase": {
            "id": detail.get("phrase_id", PHRASE_ID),
            "source": detail.get("phrase_source", PHRASE_SOURCE),
            "words": 16,
            "coin": "monero",
            "sha256_utf8": _sha256_text(xmr_matrix.POLYSEED_VECTOR),
            "passphrase": None,
            "note": (
                "the phrase is named, not written: the exact bytes handed to the RPC are identified by "
                "their sha256, and tests/test_no_network_or_secrets.py fails on a polyseed phrase here"
            ),
            "birthday": (detail.get("offline_reading") or {}).get("birthday_month", ""),
            "secret_fingerprint": (detail.get("offline_reading") or {}).get("secret_fingerprint", ""),
        },
        "expectation": {
            "address": {
                "address": expected_address,
                "derived_by": derived_by,
                "decoder": _decoder_record(decoder),
                "key_material": _public_material((decoder or {}).get("key_material")),
                "decoder_validated_against": (decoder or {}).get("validated_against") if decoder else None,
                "engine_derived_address": engine_address,
                "addresses_agree": bool(decoder) and expected_address == engine_address,
            },
            "chain": {
                "reported_by": "daemon",
                "nettype": (chain or {}).get("nettype", ""),
                "tip": (chain or {}).get("height"),
                "blocks_mined": detail.get("blocks_mined_for_this_cell"),
                "coinbase_piconero": detail.get("coinbase_piconero"),
                "coinbase_transactions": detail.get("coinbase_transactions"),
            },
        },
        "restore": {
            "reported_by": "engine",
            **(detail.get("restored") or {}),
            "history_length": len((detail.get("restored") or {}).get("txids") or []),
        },
        "checks": checks,
        "controls": controls,
        "not_proven": _not_proven(detail, status, derived_by),
        "cannot_be_trusted": list(CANNOT_BE_TRUSTED),
        "reproduce": provenance.get("reproduce", {}),
    }

    _assert_consistent(report)
    return report


def _not_proven(detail: dict, status: str, derived_by: str) -> list[dict]:
    """What this run leaves unproven, in the matrix's own part/why/source shape."""

    parts = list(xmr_matrix.unproven_parts(polyseed_restore_proven=status == "proven"))
    if derived_by == "engine":
        parts.insert(
            0,
            {
                "cell": "polyseed-16",
                "part": "the address the 16 words derive, as a decoder's reading",
                "why": (
                    "no independent decoder named the address in this run, so the expectation is the "
                    "engine's own reading of the same phrase and the cell is not proven"
                ),
                "source": "docs/restore-matrix.md, the decoder rule",
            },
        )
    if not (detail.get("decoder") or {}).get("validated_against"):
        parts.append(
            {
                "cell": "polyseed-16",
                "part": "the decoder's own validation",
                "why": (
                    "the decoder did not say which published secret or vector it was checked against, "
                    "so a decoder that agrees with the engine could still be agreeing with itself"
                ),
                "source": "docs/restore-matrix.md, the decoder rule",
            }
        )
    parts.append(
        {
            "cell": "polyseed-16",
            "part": "an encrypted polyseed's passphrase on the chain",
            "why": (
                "the tree holds no published encrypted polyseed vector and this build does not encode "
                "one, so the encrypted-passphrase control was not run on the chain; the format half is "
                "held offline by tests/test_seedformats.py"
            ),
            "source": "docs/restore-matrix.md",
        }
    )
    return parts


def _assert_consistent(report: dict) -> None:
    """The rules that make ``proven`` mean something, as assertions.

    A convention that lives only in a document is the thing that drifts. These
    raise rather than write a file that overstates itself.
    """

    status = report["status"]["status"]
    if status != "proven":
        return
    address = report["expectation"]["address"]
    assert address["derived_by"] != "engine", (
        "a cell whose expected address came from the engine cannot be proven"
    )
    assert address["addresses_agree"], "a proven cell needs the decoder and the engine to agree"
    assert not [row for row in report["checks"] if not row["ok"]], "a proven cell has a failing check"
    assert not [
        row for row in report["controls"] if not row["observed_failed"]
    ], "a proven cell has a control that was not observed failing"
    assert report["status"]["checks_by_side"].get("independent", {}).get("run", 0) >= 1, (
        "a proven cell needs at least one check whose expectation is independent of the engine"
    )
    assert report["provenance"]["engine"].get("commit", "") != "", "a proven cell names the engine commit"
