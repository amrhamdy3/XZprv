# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The restore claim: what a sealed backup says the wallet held.

A sealed container on its own says nothing about its contents. It opens, or it
does not. This module adds the missing sentence to a container's payload: a
structured, authenticated statement of what the wallet held when the container
was sealed - its addresses, the receipts the wallet knew about, the chain height
the statement was written against, and that block's hash.

Why it lives inside the payload rather than in the container header: the format
in ``format.py`` is version 1 of a container that other implementations write and
read, and adding a field to it would be a new version of a reviewed format. The
claim instead travels as an envelope around the plaintext, sealed by the same
AEAD, so a container written by any implementation still opens here and is
reported as carrying no claim, and a container written with a claim is version 1
on the wire. A changed claim is a container that does not authenticate.

What a claim is not: it is not proof. It is the sealer's statement, made with
the key that sealed the container, and the verifier in ``xzprv.restorecheck``
checks it against a chain and against a restored wallet. A claim that says the
wallet held something the chain does not show is a claim that fails.

Layout of an envelope, all integers big-endian:

    offset  field                                  bytes
    0       magic "XZPRVCLM1"                         9
    9       envelope version, 0x01                    1
    10      claim length                              4
    14      claim, canonical JSON (UTF-8)
    14+n    payload, the bytes the container would otherwise hold
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from .errors import BackupError

MAGIC = b"XZPRVCLM1"
ENVELOPE_VERSION = 1
SCHEMA = "xzprv-restore-claim-v1"
SCHEMA_2 = "xzprv-restore-claim-v2"
SCHEMAS = (SCHEMA, SCHEMA_2)

# Which protocol generation a receipt belongs to. A RingCT receipt and an FCMP++
# receipt are not the same kind of object: the second carries the proof that the
# first does not, and a restore that compares one against the other compares two
# different things. The names are the ones the project already uses, and the set is
# closed so a claim cannot invent a generation nobody can check.
PROTOCOL_RINGCT = "ringct"
PROTOCOL_FCMP = "fcmp++"
PROTOCOL_JAMTIS = "jamtis"
PROTOCOLS = (PROTOCOL_RINGCT, PROTOCOL_FCMP, PROTOCOL_JAMTIS)

# A claim is a description of a wallet, not a transcript of its history: a few
# hundred addresses and receipts. The bound exists so a hostile container cannot
# make this module parse a megabyte of JSON before deciding anything.
MAX_CLAIM_BYTES = 64 * 1024

NETWORKS = ("mainnet", "stagenet", "testnet", "regtest")

# Where an amount came from. The verifier never reports an amount as a chain
# fact unless the chain itself shows it, which on a mature chain it does not.
AMOUNT_WALLET = "wallet-decryption"
AMOUNT_VISIBLE = "visible-on-chain"
AMOUNT_SOURCES = (AMOUNT_WALLET, AMOUNT_VISIBLE)

_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise BackupError(message)


def _hex64(value: Any, what: str) -> str:
    _require(isinstance(value, str) and bool(_HEX64.match(value)), f"{what} is 64 lower-case hex characters")
    return value


def _amount(value: Any, what: str) -> int:
    _require(isinstance(value, int) and not isinstance(value, bool) and value >= 0, f"{what} is a whole number of piconero, not negative")
    return value


@dataclass(frozen=True)
class Output:
    """One receipt the wallet knew about: a transaction output, at a height."""

    txid: str
    index: int
    height: int
    amount_piconero: int
    amount_source: str = AMOUNT_WALLET
    # The protocol generation this receipt came from, or None in a version 1 claim,
    # which had no field for it. A version 1 claim is read as it was written and is
    # never given a generation it did not state.
    protocol: str | None = None

    def as_dict(self) -> dict:
        carried = {
            "txid": self.txid,
            "index": self.index,
            "height": self.height,
            "amount_piconero": self.amount_piconero,
            "amount_source": self.amount_source,
        }
        if self.protocol is not None:
            carried["protocol"] = self.protocol
        return carried

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], schema: str | None = SCHEMA) -> "Output":
        _require(isinstance(data, Mapping), "an output is an object")
        protocol = data.get("protocol")
        if schema is None:
            # A restored wallet's report: the generation belongs to the wallet, not
            # to each receipt, so a receipt may carry one or not, and one that is
            # carried has to be a generation this build knows.
            _require(
                protocol is None or protocol in PROTOCOLS,
                f"a receipt's protocol, when stated, is one of {', '.join(PROTOCOLS)}",
            )
        elif schema == SCHEMA:
            _require(
                protocol is None,
                "a version 1 claim has no protocol field, and a receipt that carries one is a "
                "version 2 claim wearing a version 1 name",
            )
        else:
            _require(
                protocol in PROTOCOLS,
                f"a version 2 receipt names its protocol generation, one of {', '.join(PROTOCOLS)}",
            )
        amount_source = data.get("amount_source", AMOUNT_WALLET)
        _require(amount_source in AMOUNT_SOURCES, f"an output's amount_source is one of {', '.join(AMOUNT_SOURCES)}")
        index = data.get("index")
        height = data.get("height")
        _require(isinstance(index, int) and not isinstance(index, bool) and index >= 0, "an output index is a whole number, not negative")
        _require(isinstance(height, int) and not isinstance(height, bool) and height >= 0, "an output height is a whole number, not negative")
        return cls(
            txid=_hex64(data.get("txid"), "an output txid"),
            index=index,
            height=height,
            amount_piconero=_amount(data.get("amount_piconero"), "an output amount"),
            amount_source=amount_source,
            protocol=protocol,
        )


@dataclass(frozen=True)
class AddressEntry:
    """One address of the wallet, with the receipts the wallet attributes to it."""

    index: int
    address: str
    outputs: tuple[Output, ...] = ()

    @property
    def total_piconero(self) -> int:
        return sum(output.amount_piconero for output in self.outputs)

    def as_dict(self) -> dict:
        return {
            "index": self.index,
            "address": self.address,
            "outputs": [output.as_dict() for output in self.outputs],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any], schema: str = SCHEMA) -> "AddressEntry":
        _require(isinstance(data, Mapping), "an address entry is an object")
        index = data.get("index")
        _require(isinstance(index, int) and not isinstance(index, bool) and index >= 0, "an address index is a whole number, not negative")
        address = data.get("address")
        _require(isinstance(address, str) and 1 <= len(address) <= 128, "an address is a string of 1 to 128 characters")
        raw_outputs = data.get("outputs", [])
        _require(isinstance(raw_outputs, Sequence) and not isinstance(raw_outputs, (str, bytes)), "an address entry's outputs are a list")
        return cls(
            index=index,
            address=address,
            outputs=tuple(Output.from_dict(item, schema) for item in raw_outputs),
        )


@dataclass(frozen=True)
class Claim:
    """What the wallet held when the container was sealed, as the sealer states it."""

    network: str
    software: str
    anchor_height: int
    anchor_hash: str
    sealed_at: str
    addresses: tuple[AddressEntry, ...] = field(default_factory=tuple)
    schema: str = SCHEMA

    @property
    def total_piconero(self) -> int:
        return sum(entry.total_piconero for entry in self.addresses)

    @property
    def outputs(self) -> tuple[Output, ...]:
        return tuple(output for entry in self.addresses for output in entry.outputs)

    def address_set(self) -> tuple[str, ...]:
        return tuple(entry.address for entry in self.addresses)

    def as_dict(self) -> dict:
        return {
            "schema": self.schema,
            "network": self.network,
            "software": self.software,
            "anchor": {"height": self.anchor_height, "hash": self.anchor_hash},
            "sealed_at": self.sealed_at,
            "total_piconero": self.total_piconero,
            "addresses": [entry.as_dict() for entry in self.addresses],
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Claim":
        _require(isinstance(data, Mapping), "a claim is an object")
        schema = data.get("schema")
        _require(
            schema in SCHEMAS,
            f"a claim's schema is one of {', '.join(SCHEMAS)}, not {schema!r}",
        )
        network = data.get("network")
        _require(network in NETWORKS, f"a claim's network is one of {', '.join(NETWORKS)}")
        software = data.get("software")
        _require(isinstance(software, str) and 1 <= len(software) <= 120, "a claim names the software that wrote it")
        sealed_at = data.get("sealed_at")
        _require(isinstance(sealed_at, str) and 1 <= len(sealed_at) <= 64, "a claim carries the time the sealer wrote down")
        anchor = data.get("anchor")
        _require(isinstance(anchor, Mapping), "a claim carries an anchor object")
        height = anchor.get("height")
        _require(isinstance(height, int) and not isinstance(height, bool) and height >= 0, "the anchor height is a whole number, not negative")
        anchor_hash = _hex64(anchor.get("hash"), "the anchor block hash")
        raw_addresses = data.get("addresses", [])
        _require(isinstance(raw_addresses, Sequence) and not isinstance(raw_addresses, (str, bytes)), "a claim's addresses are a list")
        addresses = tuple(AddressEntry.from_dict(item, schema) for item in raw_addresses)
        claim = cls(
            schema=schema,
            network=network,
            software=software,
            anchor_height=height,
            anchor_hash=anchor_hash,
            sealed_at=sealed_at,
            addresses=addresses,
        )
        claim.validate()
        stated = data.get("total_piconero")
        if stated is not None:
            # as_dict() writes the total, so a document that carries one and
            # disagrees with its own receipts is a claim that contradicts
            # itself. Silently recomputing it hid a hand-written claim's error
            # from the person who wrote it.
            _require(
                isinstance(stated, int) and not isinstance(stated, bool),
                "a claim's total_piconero is a whole number of piconero",
            )
            _require(
                stated == claim.total_piconero,
                f"the claim states {stated} piconero but its receipts add up to {claim.total_piconero}",
            )
        return claim

    def validate(self) -> None:
        """Refuse a claim that contradicts itself.

        The two rules that matter: an address or an output appears once, and no
        receipt is newer than the block the claim is anchored to. A receipt above
        the anchor could not have been in the statement the anchor describes, so
        it is a claim written later than it says.
        """

        seen_index: set[int] = set()
        seen_address: set[str] = set()
        seen_output: set[tuple[str, int]] = set()
        for entry in self.addresses:
            _require(entry.index not in seen_index, f"address index {entry.index} appears twice in the claim")
            seen_index.add(entry.index)
            _require(entry.address not in seen_address, "the same address appears twice in the claim")
            seen_address.add(entry.address)
            for output in entry.outputs:
                key = (output.txid, output.index)
                _require(key not in seen_output, f"output {output.txid}:{output.index} appears twice in the claim")
                seen_output.add(key)
                _require(
                    output.height <= self.anchor_height,
                    f"an output at height {output.height} is newer than the anchor height {self.anchor_height}",
                )


def encode_claim(claim: Claim) -> bytes:
    """The canonical bytes of a claim: sorted keys, no whitespace, UTF-8."""

    claim.validate()
    text = json.dumps(claim.as_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    encoded = text.encode("utf-8")
    if len(encoded) > MAX_CLAIM_BYTES:
        raise BackupError(
            f"a claim is at most {MAX_CLAIM_BYTES} bytes of JSON; this one is {len(encoded)}. "
            "A claim lists addresses and receipts, not the wallet's whole history."
        )
    return encoded


def wrap(payload: bytes, claim: Claim) -> bytes:
    """Put a claim in front of a payload, inside what the container seals."""

    if not isinstance(payload, (bytes, bytearray)):
        raise TypeError("the payload is bytes")
    encoded = encode_claim(claim)
    return MAGIC + bytes([ENVELOPE_VERSION]) + len(encoded).to_bytes(4, "big") + encoded + bytes(payload)


def unwrap(envelope: bytes) -> tuple[Claim | None, bytes]:
    """Split a sealed payload into its claim and its bytes.

    A payload with no claim is returned unchanged, with ``None`` for the claim,
    so every container written before this module existed opens the same way it
    did. A payload that starts with the magic and then fails to parse is a
    refusal, not a file: a truncated or edited claim must not be mistaken for
    wallet bytes.
    """

    if not isinstance(envelope, (bytes, bytearray)):
        raise TypeError("the sealed payload is bytes")
    data = bytes(envelope)
    if not data.startswith(MAGIC):
        return None, data
    if len(data) < len(MAGIC) + 5:
        raise BackupError("this payload starts like a restore claim but is too short to hold one")
    version = data[len(MAGIC)]
    if version != ENVELOPE_VERSION:
        raise BackupError(f"restore claim envelope version {version} is not one this build reads ({ENVELOPE_VERSION})")
    length = int.from_bytes(data[len(MAGIC) + 1 : len(MAGIC) + 5], "big")
    if length > MAX_CLAIM_BYTES:
        raise BackupError(f"a claim is at most {MAX_CLAIM_BYTES} bytes; this envelope declares {length}")
    start = len(MAGIC) + 5
    end = start + length
    if len(data) < end:
        raise BackupError("this envelope declares a claim longer than the payload it sits in")
    try:
        decoded = json.loads(data[start:end].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BackupError(f"the restore claim is not readable JSON: {exc}") from exc
    return Claim.from_dict(decoded), data[end:]


def describe_envelope(envelope: bytes) -> dict:
    """What a sealed payload says about itself, without a key and without a chain."""

    claim, payload = unwrap(envelope)
    if claim is None:
        return {"claim": None, "payload_bytes": len(payload)}
    return {
        "claim": {
            "schema": claim.schema,
            "network": claim.network,
            "software": claim.software,
            "anchor_height": claim.anchor_height,
            "anchor_hash": claim.anchor_hash,
            "sealed_at": claim.sealed_at,
            "addresses": len(claim.addresses),
            "outputs": len(claim.outputs),
            "total_piconero": claim.total_piconero,
        },
        "payload_bytes": len(payload),
    }


def claim_from_json(text: str) -> Claim:
    """Read a claim from a JSON document, for a sealer that builds one itself."""

    try:
        decoded = json.loads(text)
    except json.JSONDecodeError as exc:
        raise BackupError(f"the claim file is not readable JSON: {exc}") from exc
    return Claim.from_dict(decoded)


__all__ = [
    "AMOUNT_SOURCES",
    "AMOUNT_VISIBLE",
    "AMOUNT_WALLET",
    "AddressEntry",
    "Claim",
    "ENVELOPE_VERSION",
    "MAGIC",
    "MAX_CLAIM_BYTES",
    "NETWORKS",
    "Output",
    "SCHEMA",
    "SCHEMA_2",
    "SCHEMAS",
    "PROTOCOLS",
    "claim_from_json",
    "describe_envelope",
    "encode_claim",
    "unwrap",
    "wrap",
]
