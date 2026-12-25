# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The container format: what a sealed backup records about itself.

The format is version 1 of the sealed container defined in
the xzprv-pq prototype's ``docs/vault.md``, unchanged. That document is not in
this repository; ``docs/backup-format.md`` is its in-repo description. Every container states its version, its
kind, the key derivation and the AEAD it uses in the header, and the header is
the AEAD's associated data, so a container that was relabelled or edited does
not open. ``FORMATS`` is the list of versions this build opens; a version that is
not in it is refused with its number in the message rather than guessed at.

Why the shipped writer does not invent a version 2: a version number that names
the same fields, the same algorithms and the same layout would claim a change
that did not happen, and a reader that accepted it would be accepting a format
nobody reviewed. A future change gets a new number here and a new entry in
``FORMATS``, and containers written today keep opening because the reader
dispatches on the number.

All integers are big-endian. The header, and the AEAD's associated data with it:

    offset  field                                        bytes
    0       magic "XZPQVLT1"                               8
    8       version, 0x01                                  1
    9       kind: 0x01 wallet, 0x02 backup                 1
    10      key derivation: 0x01 HKDF-SHA256               1
    11      AEAD: 0x01 AES-256-GCM                         1
    12      KEM public key length, 1230                    4
    16      KEM public key, composite encoding          1230
    1246    KEM ciphertext length, 1134                    4
    1250    KEM ciphertext, composite encoding          1134
    2384    nonce, random                                12
    2396    ciphertext, then the 16-byte GCM tag
"""

from __future__ import annotations

import hashlib

from . import encoding
from .errors import BackupError
from .hybrid import KemCiphertext, KemPublicKey

MAGIC = b"XZPQVLT1"

FORMAT_VERSION = 1
FORMAT_NAME = "xzprv-sealed-v1"

KIND_WALLET = 0x01
KIND_BACKUP = 0x02
KINDS = {KIND_WALLET: "wallet", KIND_BACKUP: "backup"}

KDF_HKDF_SHA256 = 0x01
AEAD_AES_256_GCM = 0x01

KDF_LABEL = b"xzprv-pq-vault-v1"
NONCE_SIZE = 12
TAG_SIZE = 16
KEY_SIZE = 32

KEM_PUBLIC_LENGTH = encoding.KEM_PUBLIC_LENGTH
KEM_CIPHERTEXT_LENGTH = encoding.KEM_CIPHERTEXT_LENGTH
HEADER_LENGTH = (
    len(MAGIC) + 4 + 4 + KEM_PUBLIC_LENGTH + 4 + KEM_CIPHERTEXT_LENGTH + NONCE_SIZE
)

# Every container version this build opens, and the name it goes by.
FORMATS = {FORMAT_VERSION: FORMAT_NAME}


def overhead_bytes() -> int:
    """How much larger a container is than the file it carries."""

    return HEADER_LENGTH + TAG_SIZE


def require_kind(kind: int) -> int:
    if kind not in KINDS:
        raise BackupError(f"unknown container kind: {kind!r}")
    return kind


def build_header(
    kind: int,
    recipient: KemPublicKey,
    ciphertext: KemCiphertext,
    nonce: bytes,
) -> bytes:
    """The header for one container, with every field this format fixes."""

    require_kind(kind)
    encoded_public = encoding.encode_kem_public(recipient)
    encoded_ciphertext = encoding.encode_kem_ciphertext(ciphertext)
    if len(encoded_public) != KEM_PUBLIC_LENGTH or len(encoded_ciphertext) != KEM_CIPHERTEXT_LENGTH:
        raise BackupError(
            "the encoded key material is not the length this container format fixes"
        )
    if len(nonce) != NONCE_SIZE:
        raise BackupError(f"a nonce must be {NONCE_SIZE} bytes")
    return b"".join(
        (
            MAGIC,
            bytes([FORMAT_VERSION, kind, KDF_HKDF_SHA256, AEAD_AES_256_GCM]),
            len(encoded_public).to_bytes(4, "big"),
            encoded_public,
            len(encoded_ciphertext).to_bytes(4, "big"),
            encoded_ciphertext,
            nonce,
        )
    )


def parse_header(container: bytes) -> dict:
    """Read the header without a key. Every field is checked, not assumed."""

    if not isinstance(container, (bytes, bytearray)):
        raise BackupError("a container is bytes")
    data = bytes(container)
    if len(data) < HEADER_LENGTH + TAG_SIZE:
        raise BackupError(
            f"too short to be a container: {len(data)} bytes, at least "
            f"{HEADER_LENGTH + TAG_SIZE} needed"
        )
    if data[: len(MAGIC)] != MAGIC:
        raise BackupError("not a sealed XZprv container: the magic does not match")
    version, kind, kdf, aead = data[8], data[9], data[10], data[11]
    if version not in FORMATS:
        raise BackupError(
            f"unsupported container version: {version}. This build opens "
            f"version {', '.join(str(number) for number in sorted(FORMATS))} "
            f"({', '.join(FORMATS[number] for number in sorted(FORMATS))})"
        )
    if kind not in KINDS:
        raise BackupError(f"unknown container kind: {kind}")
    if kdf != KDF_HKDF_SHA256:
        raise BackupError(f"unknown key derivation identifier: {kdf}")
    if aead != AEAD_AES_256_GCM:
        raise BackupError(f"unknown AEAD identifier: {aead}")

    position = 12
    public_length = int.from_bytes(data[position : position + 4], "big")
    position += 4
    if public_length != KEM_PUBLIC_LENGTH:
        raise BackupError(
            f"the KEM public key length is {public_length}, this format fixes {KEM_PUBLIC_LENGTH}"
        )
    encoded_public = data[position : position + public_length]
    position += public_length
    ciphertext_length = int.from_bytes(data[position : position + 4], "big")
    position += 4
    if ciphertext_length != KEM_CIPHERTEXT_LENGTH:
        raise BackupError(
            f"the KEM ciphertext length is {ciphertext_length}, this format fixes "
            f"{KEM_CIPHERTEXT_LENGTH}"
        )
    encoded_ciphertext = data[position : position + ciphertext_length]
    position += ciphertext_length
    nonce = data[position : position + NONCE_SIZE]
    position += NONCE_SIZE
    if position != HEADER_LENGTH:  # pragma: no cover - the arithmetic above is fixed
        raise BackupError("the header is not the length this format fixes")

    # The encodings are parsed, not merely carried: a component of the wrong
    # algorithm or length is refused here rather than at decapsulation.
    try:
        public_key = encoding.decode_kem_public(encoded_public)
        kem_ciphertext = encoding.decode_kem_ciphertext(encoded_ciphertext)
    except ValueError as exc:
        raise BackupError(f"the key material is not a valid composite encoding: {exc}") from exc

    return {
        "format": FORMATS[version],
        "version": version,
        "kind": kind,
        "kind_name": KINDS[kind],
        "kdf": kdf,
        "aead": aead,
        "kem_public": public_key,
        "kem_ciphertext": kem_ciphertext,
        "nonce": nonce,
        "header": data[:HEADER_LENGTH],
        "header_length": HEADER_LENGTH,
        "payload_length": len(data) - HEADER_LENGTH - TAG_SIZE,
    }


def fingerprint(public_key: KemPublicKey) -> str:
    """SHA-256 of the composite encoding, as 16 groups of four hex characters.

    This is the string two people compare out of band, and the one the Android
    build prints for the same key. It covers both halves, so a key whose
    classical half was swapped for another is a different fingerprint.
    """

    digest = hashlib.sha256(encoding.encode_kem_public(public_key)).hexdigest().upper()
    return " ".join(digest[index : index + 4] for index in range(0, len(digest), 4))


def describe(container: bytes) -> dict:
    """What a container says about itself, without a key and without opening it.

    Nothing here is authenticated. The header is the AEAD's associated data, so a
    field this reports cannot be changed without the container failing to open,
    but until it opens the header is only what the file claims: a tampered
    container can say it is a wallet backup and name any recipient. Show this as
    what the file says, not as what it is.
    """

    parsed = parse_header(container)
    return {
        "format": parsed["format"],
        "format_version": parsed["version"],
        "kind": parsed["kind_name"],
        "key_derivation": "HKDF-SHA256",
        "aead": "AES-256-GCM",
        "key_agreement": "X25519 + ML-KEM-768",
        "sealed_to": fingerprint(parsed["kem_public"]),
        "payload_bytes": parsed["payload_length"],
        "container_bytes": len(bytes(container)),
        "overhead_bytes": overhead_bytes(),
    }
