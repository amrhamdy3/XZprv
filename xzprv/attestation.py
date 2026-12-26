# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""A restore attestation: what a wallet held, signed, so someone else can check it.

A sealed container is private by design: only the key holder can open it, so only
the key holder can check it. This module is the other half of that trade. It takes
a restore claim, hashes its canonical bytes, and signs a short document naming the
digest, the anchor and what the wallet held - receipts included - so a person with
the attestation, the signer's public key and a node can check the statement
without the container, the wallet, or the secret key.

Three things this is, stated so nobody has to infer them:

* **It is detached.** The container stays private and unshared; the attestation is
  a separate file that says what the container's claim said, and the digest ties
  the two together. Whoever holds both can check that they match; whoever holds
  only the attestation can still check the signature and the anchoring.
* **It is a signature, not a proof of identity.** It proves that the key in the
  file signed these bytes. Whether that key is the person you think it is, is a
  question about how you got the key, and nothing here answers it.
* **It is Ed25519 today.** That is the one scheme this build implements, and it is
  the scheme Monero's spend authorisation already uses. The document names its
  scheme, so a post-quantum scheme can sign the same shape later without changing
  the verifier's job; until one is implemented here, an attestation is exactly as
  strong as Ed25519 and no stronger. The names of the research schemes, and the
  reasons they are research, come from ``xzprv.crypto``, which refuses them here
  with its own text rather than a new opinion.

The document is canonical JSON with the signature left out, signed, then carried
in a ``signature`` field; the verifier rebuilds the same bytes. Nothing in it is
trusted because it is in the file: every field that can be checked against a chain
is checked against a chain, and the checks say what each one proves.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Protocol, Sequence

from .backup import claim as claim_module
from .crypto import SCHEMES, Asset
from .errors import XzprvError

SCHEMA = "xzprv-restore-attestation-v1"
SIGNATURE_FIELD = "signature"

# The one scheme this build can actually sign and verify with. The seam in
# xzprv/crypto carries the metadata for every scheme it knows; the code that makes
# bytes lives here, because the seam holds no cryptography on purpose.
IMPLEMENTED_SCHEMES = ("ed25519",)

KEY_MAGIC = b"XZPRVATT1"
KEY_VERSION = 1
KEY_SECRET = 1
KEY_PUBLIC = 2
KEY_LENGTH = 32
KEY_FILE_LENGTH = len(KEY_MAGIC) + 2 + KEY_LENGTH

SECRET_FILE_MODE = 0o600

# The checks a verifier runs, and what each one proves. The test suite fails if a
# check runs without a sentence here or a sentence outlives its check, the rule
# the restore check already holds.
CHECK_MEANINGS: dict[str, str] = {
    "attestation_well_formed": (
        "the document parses as a version 1 attestation: known schema, a digest, an anchor, "
        "addresses, receipts, a scheme, a public key and a signature, each of the right kind"
    ),
    "scheme_is_implemented_here": (
        "the scheme the document names is one this build can verify; a research scheme is "
        "refused with the reason xzprv.crypto gives for it, not with a new opinion"
    ),
    "signature_verifies": (
        "the signature checks out over the canonical bytes of the document with the signature "
        "left out, under the public key the document carries"
    ),
    "public_key_is_the_expected_one": (
        "the key that signed is the key the verifier was told to expect; without this, a valid "
        "signature only says that some key signed"
    ),
    "claim_digest_matches": (
        "the claim the verifier was handed hashes to the digest in the attestation, so the two "
        "describe the same statement"
    ),
    "claim_summary_matches": (
        "the addresses and receipts in the attestation are the ones in the claim, so a signed "
        "summary cannot be a different summary from the claim it names"
    ),
    "anchor_block_is_on_chain": (
        "the chain shows a block at the height the attestation is anchored to"
    ),
    "anchor_hash_matches": (
        "the hash the chain reports at that height is the hash the attestation names"
    ),
    "receipts_are_anchored": (
        "each attested receipt's transaction is in the block the chain shows at the height the "
        "attestation gives it"
    ),
}

PASS = "pass"
FAIL = "fail"


class AttestationError(XzprvError):
    """A refusal on the attestation path: a key, a document, or a scheme."""


class AttestationUnavailable(AttestationError):
    """The library the signature needs is not installed."""


class ChainFacts(Protocol):
    """What the verifier needs from a chain: the same two facts the restore check asks."""

    network: str

    def block_hash(self, height: int) -> str | None: ...

    def block_txids(self, height: int) -> Sequence[str]: ...


# -- the scheme ---------------------------------------------------------------


def ed25519_library():
    """Ed25519 from the ``cryptography`` library, or a refusal that names it."""

    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey,
            Ed25519PublicKey,
        )
    except ImportError as exc:  # pragma: no cover - exercised by the missing-dependency test
        raise AttestationUnavailable(
            "signing an attestation needs the cryptography library for Ed25519, and it is not "
            "installed. Install it with: python3 -m pip install 'xzprv[backup]'"
        ) from exc
    return Ed25519PrivateKey, Ed25519PublicKey, InvalidSignature


class Ed25519Scheme:
    """The seam's interface, implemented for the one scheme this build can sign with.

    ``xzprv.crypto.authorise`` takes any object with these five members and checks
    the signature it produces, so signing goes through the same call a future
    scheme would use rather than through a second path.
    """

    scheme_id = "ed25519"
    name = "Ed25519 (the curve Monero's spend authorisation uses)"
    signature_bytes = 64

    def sign(self, message: bytes, secret_key: bytes) -> bytes:
        Ed25519PrivateKey, _, _ = ed25519_library()
        if len(secret_key) != KEY_LENGTH:
            raise AttestationError(f"an Ed25519 secret key is {KEY_LENGTH} bytes, and this is {len(secret_key)}")
        return Ed25519PrivateKey.from_private_bytes(bytes(secret_key)).sign(bytes(message))

    def verify(self, message: bytes, signature: bytes, public_key: bytes) -> bool:
        Ed25519PrivateKey, Ed25519PublicKey, InvalidSignature = ed25519_library()
        if len(public_key) != KEY_LENGTH:
            return False
        try:
            Ed25519PublicKey.from_public_bytes(bytes(public_key)).verify(bytes(signature), bytes(message))
        except InvalidSignature:
            return False
        return True


def scheme_for(scheme_id: str):
    """The implementation for a scheme id, or a refusal carrying the seam's own reason."""

    if scheme_id in IMPLEMENTED_SCHEMES:
        return Ed25519Scheme()
    known = SCHEMES.get(scheme_id)
    if known is None:
        raise AttestationError(
            f"unknown signature scheme {scheme_id!r}; this build knows "
            f"{', '.join(sorted(SCHEMES))} and implements {', '.join(IMPLEMENTED_SCHEMES)}"
        )
    raise AttestationError(
        f"{known.name} is {known.status} and this build does not implement it, so it cannot sign "
        f"or check an attestation here: {known.note} Source: {known.source}"
    )


def public_key_of(secret_key: bytes) -> bytes:
    Ed25519PrivateKey, _, _ = ed25519_library()
    return Ed25519PrivateKey.from_private_bytes(bytes(secret_key)).public_key().public_bytes_raw()


# -- key files ----------------------------------------------------------------


def encode_key(key: bytes, *, public: bool) -> bytes:
    """A key file: magic, version, kind, then the 32 bytes. Nothing else."""

    if len(key) != KEY_LENGTH:
        raise AttestationError(f"a signing key is {KEY_LENGTH} bytes, and this is {len(key)}")
    return KEY_MAGIC + bytes([KEY_VERSION, KEY_PUBLIC if public else KEY_SECRET]) + bytes(key)


def decode_key(data: bytes, *, public: bool | None = None) -> bytes:
    """Read a key file, refusing anything that is not one this build wrote."""

    if len(data) != KEY_FILE_LENGTH:
        raise AttestationError(
            f"this is not an attestation key file: expected {KEY_FILE_LENGTH} bytes, found {len(data)}"
        )
    if data[: len(KEY_MAGIC)] != KEY_MAGIC:
        raise AttestationError("this is not an attestation key file")
    version, kind = data[len(KEY_MAGIC)], data[len(KEY_MAGIC) + 1]
    if version != KEY_VERSION:
        raise AttestationError(f"this key file is version {version}; this build reads version {KEY_VERSION}")
    if kind not in (KEY_SECRET, KEY_PUBLIC):
        raise AttestationError(f"this key file is kind {kind}, which is neither a secret nor a public key")
    if public is True and kind != KEY_PUBLIC:
        raise AttestationError("this is a secret key file, and a public key file was asked for")
    if public is False and kind != KEY_SECRET:
        raise AttestationError("this is a public key file, and a secret key file was asked for")
    return data[len(KEY_MAGIC) + 2 :]


def write_secret_key(path: str | Path, secret_key: bytes) -> None:
    """Write a new secret key file only its owner can read, and never replace one.

    Two things this holds, both of them about the window between the write and the
    permission change: the mode is set on the open descriptor before a byte is
    written, so a file that existed with a wider mode never holds the key while
    someone else can read it; and ``O_EXCL`` means an existing file is refused
    rather than truncated, because a signing key that is replaced takes every
    attestation it signed out of reach.
    """

    target = Path(path)
    try:
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, SECRET_FILE_MODE)
    except FileExistsError:
        raise AttestationError(
            f"{target} already exists, and this will not replace a signing key: every attestation "
            "that key signed could no longer be checked against it. Move it aside or name another path"
        ) from None
    try:
        os.fchmod(descriptor, SECRET_FILE_MODE)
    except (AttributeError, OSError):
        # Windows has no fchmod, and a filesystem can refuse one. The file was
        # created by this call with the restrictive mode, so there is nothing to
        # tighten here: O_EXCL means it cannot have been anyone else's file.
        pass
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(encode_key(secret_key, public=False))


# -- the document -------------------------------------------------------------


def claim_digest(claim: claim_module.Claim) -> str:
    """SHA-256 over the claim's canonical bytes: the tie between claim and attestation."""

    return hashlib.sha256(claim_module.encode_claim(claim)).hexdigest()


def canonical_bytes(document: Mapping[str, Any]) -> bytes:
    """The bytes a signature covers: the document without its signature, sorted, compact."""

    body = {key: value for key, value in document.items() if key != SIGNATURE_FIELD}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def summary_of(claim: claim_module.Claim) -> dict:
    """What the attestation says the wallet held, in the claim's own terms."""

    return {
        "network": claim.network,
        "anchor": {"height": claim.anchor_height, "hash": claim.anchor_hash},
        "addresses": [
            {"index": entry.index, "address": entry.address, "total_piconero": entry.total_piconero}
            for entry in claim.addresses
        ],
        "receipts": [output.as_dict() for output in claim.outputs],
        "total_piconero": claim.total_piconero,
    }


def attest(
    claim: claim_module.Claim,
    secret_key: bytes,
    *,
    software: str,
    created_at: str,
    scheme_id: str = "ed25519",
) -> dict:
    """Sign a claim into an attestation somebody else can check."""

    if not isinstance(claim, claim_module.Claim):
        raise AttestationError("a claim is what gets attested")
    scheme = scheme_for(scheme_id)
    public_key = public_key_of(secret_key)
    document: dict[str, Any] = {
        "schema": SCHEMA,
        "scheme": scheme_id,
        "public_key": public_key.hex(),
        "claim_digest": claim_digest(claim),
        "software": software,
        "created_at": created_at,
        **summary_of(claim),
    }
    message = canonical_bytes(document)
    try:
        from .crypto import authorise
    except ImportError as exc:  # pragma: no cover - the module is in this package
        raise AttestationError(f"the signature seam could not be loaded: {exc}") from exc
    authorised = authorise(scheme, message, secret_key, public_key)
    document[SIGNATURE_FIELD] = authorised.signature.hex()
    return document


def claim_from_container(container: bytes, key) -> claim_module.Claim:
    """The claim inside a sealed container, or a refusal."""

    from .backup import container as container_module

    envelope = container_module.open_container(container, key)
    claim, _payload = claim_module.unwrap(envelope)
    if claim is None:
        raise AttestationError("this container carries no restore claim, so there is nothing to attest")
    return claim


# -- the verifier -------------------------------------------------------------


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    detail: str

    @property
    def meaning(self) -> str:
        return CHECK_MEANINGS[self.name]

    def as_dict(self) -> dict:
        return {"name": self.name, "ok": self.ok, "detail": self.detail, "meaning": self.meaning}


@dataclass(frozen=True)
class Report:
    status: str
    checks: tuple[CheckResult, ...]
    document: dict | None = None
    notes: tuple[str, ...] = ()

    @property
    def failed(self) -> list[str]:
        return [check.name for check in self.checks if not check.ok]

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "checks": [check.as_dict() for check in self.checks],
            "failed_checks": self.failed,
            "document": self.document,
            "notes": list(self.notes),
        }


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise AttestationError(message)


def _hex64(value: Any, what: str) -> str:
    text = str(value or "")
    if len(text) != 64 or any(char not in "0123456789abcdef" for char in text):
        raise AttestationError(f"{what} is 64 lower-case hex characters")
    return text


def parse_document(document: Mapping[str, Any]) -> dict:
    """Check the shape of an attestation and return it, or refuse it."""

    _require(isinstance(document, Mapping), "an attestation is an object")
    _require(document.get("schema") == SCHEMA, f"an attestation's schema is {SCHEMA!r}")
    _require(isinstance(document.get("scheme"), str) and document["scheme"], "an attestation names its scheme")
    _require(isinstance(document.get("software"), str) and document["software"], "an attestation names what wrote it")
    _require(isinstance(document.get("created_at"), str) and document["created_at"], "an attestation carries a time")
    _require(isinstance(document.get("public_key"), str) and len(document["public_key"]) == 64, "the public key is 32 bytes of hex")
    _hex64(document.get("claim_digest"), "the claim digest")
    anchor = document.get("anchor")
    _require(isinstance(anchor, Mapping), "an attestation carries an anchor object")
    height = anchor.get("height")
    _require(isinstance(height, int) and not isinstance(height, bool) and height >= 0, "the anchor height is a whole number")
    _hex64(anchor.get("hash"), "the anchor block hash")
    addresses = document.get("addresses")
    _require(isinstance(addresses, list) and addresses, "an attestation lists the addresses the claim did")
    for position, entry in enumerate(addresses):
        _require(isinstance(entry, Mapping), f"address {position} is an object")
        index = entry.get("index")
        _require(
            isinstance(index, int) and not isinstance(index, bool) and index >= 0,
            f"address {position}'s index is a whole number, not negative",
        )
        _require(
            isinstance(entry.get("address"), str) and entry["address"],
            f"address {position} names the address it is about",
        )
        total = entry.get("total_piconero")
        _require(
            isinstance(total, int) and not isinstance(total, bool) and total >= 0,
            f"address {position}'s total is a whole number of piconero, not negative",
        )
    _require(isinstance(document.get("receipts"), list), "an attestation lists receipts, even when there are none")
    for position, receipt in enumerate(document["receipts"]):
        _require(isinstance(receipt, Mapping), f"receipt {position} is an object")
        _hex64(receipt.get("txid"), f"receipt {position}'s transaction id")
        for field in ("height", "index", "amount_piconero"):
            value = receipt.get(field)
            _require(
                isinstance(value, int) and not isinstance(value, bool) and value >= 0,
                f"receipt {position}'s {field} is a whole number, not negative",
            )
        _require(
            isinstance(receipt.get("amount_source"), str) and receipt["amount_source"],
            f"receipt {position} says where its amount came from",
        )
    total = document.get("total_piconero")
    _require(isinstance(total, int) and not isinstance(total, bool) and total >= 0, "the total is a whole number of piconero")
    _require(isinstance(document.get("signature"), str) and document["signature"], "an attestation carries a signature")
    return dict(document)


def verify(
    document: Mapping[str, Any],
    *,
    expect_public_key: bytes | None = None,
    claim: claim_module.Claim | None = None,
    chain: ChainFacts | None = None,
) -> Report:
    """Check an attestation: its shape, its scheme, its signature, and what it claims.

    Everything that can be checked is checked, and a check that was not asked for is
    not recorded as a pass: a verifier with no chain gets no anchoring verdict, and
    the report says so in its notes.
    """

    checks: list[CheckResult] = []

    def record(name: str, ok: bool, detail: str) -> None:
        checks.append(CheckResult(name=name, ok=ok, detail=detail))

    def report(parsed: dict | None, notes: Sequence[str] = ()) -> Report:
        status = PASS if all(check.ok for check in checks) else FAIL
        return Report(status=status, checks=tuple(checks), document=parsed, notes=tuple(notes))

    try:
        parsed = parse_document(document)
    except AttestationError as exc:
        record("attestation_well_formed", False, str(exc))
        return report(None, ("nothing was checked, because the document is not an attestation",))
    record(
        "attestation_well_formed",
        True,
        f"schema {parsed['schema']}, scheme {parsed['scheme']}, anchored at height {parsed['anchor']['height']}",
    )

    try:
        scheme = scheme_for(parsed["scheme"])
        record("scheme_is_implemented_here", True, f"{parsed['scheme']} is implemented in this build")
    except AttestationError as exc:
        record("scheme_is_implemented_here", False, str(exc))
        return report(parsed, ("the signature cannot be checked, so nothing else was",))

    try:
        signature = bytes.fromhex(parsed["signature"])
        public_key = bytes.fromhex(parsed["public_key"])
    except ValueError as exc:
        record("signature_verifies", False, f"the signature or the key is not hex: {exc}")
        return report(parsed)
    try:
        ok = scheme.verify(canonical_bytes(parsed), signature, public_key)
    except AttestationError as exc:
        record("signature_verifies", False, f"the signature could not be checked here: {exc}")
        return report(
            parsed,
            ("the signature scheme is unavailable in this environment, so the signature was not checked and nothing after it was",),
        )
    record(
        "signature_verifies",
        ok,
        f"{scheme.scheme_id} signature of {len(signature)} bytes over {len(canonical_bytes(parsed))} canonical bytes",
    )

    notes: list[str] = []
    if expect_public_key is not None:
        record(
            "public_key_is_the_expected_one",
            bytes(public_key) == bytes(expect_public_key),
            f"the document's key is {public_key.hex()[:16]}..., the expected key is {bytes(expect_public_key).hex()[:16]}...",
        )
    else:
        notes.append("no expected public key was given, so the check that the signer is the key you meant was not run")

    if claim is not None:
        digest = claim_digest(claim)
        record(
            "claim_digest_matches",
            digest == parsed["claim_digest"],
            f"claim digest {digest[:16]}..., attestation {str(parsed['claim_digest'])[:16]}...",
        )
        summary = summary_of(claim)
        same = (
            summary["anchor"] == parsed["anchor"]
            and summary["addresses"] == parsed["addresses"]
            and summary["receipts"] == parsed["receipts"]
            and summary["total_piconero"] == parsed["total_piconero"]
            and summary["network"] == parsed.get("network")
        )
        record(
            "claim_summary_matches",
            same,
            "the attestation's anchor, addresses, receipts and total are the claim's"
            if same
            else "the attestation's summary differs from the claim it names",
        )
    else:
        notes.append("no claim was supplied, so the digest and the summary were not compared with one")

    if chain is not None:
        chain_network = getattr(chain, "network", None)
        if chain_network is not None and chain_network != parsed.get("network"):
            record(
                "anchor_block_is_on_chain",
                False,
                f"the chain is {chain_network} and the attestation is about {parsed.get('network')}: "
                "nothing is compared across networks",
            )
            return report(
                parsed,
                (*notes, "the chain belongs to another network, so the anchor and the receipts were not checked against it"),
            )
        anchor_hash = chain.block_hash(int(parsed["anchor"]["height"]))
        record(
            "anchor_block_is_on_chain",
            anchor_hash is not None,
            f"the chain {'shows' if anchor_hash is not None else 'does not show'} a block at height {parsed['anchor']['height']}",
        )
        if anchor_hash is not None:
            record(
                "anchor_hash_matches",
                anchor_hash == parsed["anchor"]["hash"],
                f"chain hash {anchor_hash}, attestation hash {parsed['anchor']['hash']}",
            )
        unanchored = []
        for receipt in parsed["receipts"]:
            if receipt.get("txid") not in chain.block_txids(int(receipt.get("height", -1))):
                unanchored.append(f"{receipt.get('txid')} is not in the block at height {receipt.get('height')}")
        record(
            "receipts_are_anchored",
            not unanchored,
            "every attested receipt's transaction is in the block the chain shows at its height"
            if not unanchored
            else "; ".join(unanchored[:5]) + (" ..." if len(unanchored) > 5 else ""),
        )
    else:
        notes.append("no chain was supplied, so the anchor and the receipts were not checked against one")

    notes.append(
        "the signature is Ed25519: an attestation is exactly as strong as that scheme, and this build "
        "implements no post-quantum one"
    )
    return report(parsed, notes)


def catalogue() -> list[tuple[str, str]]:
    """Every check and what it proves, in the order the verifier runs them."""

    return list(CHECK_MEANINGS.items())


__all__ = [
    "AttestationError",
    "AttestationUnavailable",
    "CHECK_MEANINGS",
    "ChainFacts",
    "CheckResult",
    "Ed25519Scheme",
    "IMPLEMENTED_SCHEMES",
    "KEY_FILE_LENGTH",
    "KEY_MAGIC",
    "PASS",
    "FAIL",
    "Report",
    "SCHEMA",
    "SIGNATURE_FIELD",
    "attest",
    "canonical_bytes",
    "catalogue",
    "claim_digest",
    "claim_from_container",
    "decode_key",
    "encode_key",
    "parse_document",
    "public_key_of",
    "scheme_for",
    "summary_of",
    "verify",
    "write_secret_key",
]
