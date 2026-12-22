# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Sealing a file to a hybrid key, and opening it again.

``seal`` is bytes in and a container out; ``open_container`` is a container and a
secret key in and bytes out. ``seal_file`` and ``open_file`` are the same two
operations over a path. Nothing here knows what a wallet is: the caller decides
what goes into the container, and this layer decides only how the container is
built and when it refuses to open.

The key is HKDF-SHA256 over the hybrid shared secret, with the format version,
the kind and the AEAD in the info string, so a container relabelled from wallet
to backup derives a different key as well as failing authentication. A fresh
ephemeral X25519 key and a fresh ML-KEM encapsulation are made for every seal, so
every container has its own key and the random nonce cannot repeat under a key
that is never reused.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Union

from . import format as container_format
from . import hybrid
from .errors import BackupError, BackupUnavailable
from .format import (
    AEAD_AES_256_GCM,
    FORMAT_VERSION,
    KDF_LABEL,
    KEY_SIZE,
    KIND_BACKUP,
    KIND_WALLET,
    KINDS,
    NONCE_SIZE,
    TAG_SIZE,
    build_header,
    parse_header,
)

MAX_PAYLOAD = 64 * 1024 * 1024
# A container is a header, a ciphertext and a tag. Nothing this build opens can
# be larger than that plus the largest payload it seals, and saying so before
# parsing means a hostile file is refused by its size instead of by its content.
MAX_CONTAINER_SIZE = MAX_PAYLOAD + container_format.HEADER_LENGTH + TAG_SIZE


def aead_library():
    """AES-256-GCM, HKDF and the tag exception, or a refusal that names them."""

    try:
        from cryptography.exceptions import InvalidTag
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    except ImportError as exc:  # pragma: no cover - exercised by the missing-dependency test
        raise BackupUnavailable(
            "the sealed backup needs the cryptography library for AES-256-GCM and "
            f"HKDF-SHA256, and it is not installed. Install it with: {hybrid.INSTALL_HINT}"
        ) from exc
    return AESGCM, HKDF, hashes, InvalidTag


def _derive_key(secret: bytes, kind: int) -> bytes:
    _, HKDF, hashes, _ = aead_library()
    info = KDF_LABEL + bytes([FORMAT_VERSION, kind, AEAD_AES_256_GCM])
    return HKDF(
        algorithm=hashes.SHA256(),
        length=KEY_SIZE,
        salt=b"",
        info=info,
    ).derive(secret)


def seal(
    plaintext: bytes,
    recipient: hybrid.KemPublicKey,
    kind: int = KIND_WALLET,
) -> bytes:
    """Encrypt a wallet file or a backup to a hybrid public key."""

    if not isinstance(plaintext, (bytes, bytearray)):
        raise TypeError("the plaintext is bytes")
    if not isinstance(recipient, hybrid.KemPublicKey):
        raise TypeError("the recipient is a hybrid KEM public key")
    container_format.require_kind(kind)
    if len(plaintext) > MAX_PAYLOAD:
        raise BackupError(
            f"this build seals files up to {MAX_PAYLOAD // (1024 * 1024)} MiB; "
            f"that file is {len(plaintext)} bytes"
        )
    AESGCM, _, _, _ = aead_library()
    ciphertext, secret = hybrid.kem_encapsulate(recipient)
    nonce = os.urandom(NONCE_SIZE)
    header = build_header(kind, recipient, ciphertext, nonce)
    sealed = AESGCM(_derive_key(secret, kind)).encrypt(nonce, bytes(plaintext), header)
    return header + sealed


def open_container(
    container: bytes,
    recipient: hybrid.KemSecretKey,
    expect_kind: int | None = None,
) -> bytes:
    """Recover the file inside a container. Any alteration is a refusal."""

    if not isinstance(recipient, hybrid.KemSecretKey):
        raise TypeError("the recipient is a hybrid KEM secret key")
    if len(container) > MAX_CONTAINER_SIZE:
        raise BackupError(
            f"this build opens containers up to {MAX_PAYLOAD // (1024 * 1024)} MiB of payload; "
            f"that container is {len(container)} bytes"
        )
    AESGCM, _, _, InvalidTag = aead_library()
    parsed = parse_header(container)
    if expect_kind is not None and parsed["kind"] != expect_kind:
        raise BackupError(
            f"this container holds a {parsed['kind_name']}, not a "
            f"{KINDS.get(expect_kind, expect_kind)}"
        )
    if parsed["kem_public"].post_quantum != recipient.post_quantum_public:
        raise BackupError("this container is sealed to a different recipient key")
    secret = hybrid.kem_decapsulate(recipient, parsed["kem_ciphertext"])
    key = _derive_key(secret, parsed["kind"])
    try:
        return AESGCM(key).decrypt(
            parsed["nonce"],
            bytes(container)[parsed["header_length"] :],
            parsed["header"],
        )
    except InvalidTag as exc:
        raise BackupError(
            "the container did not authenticate: it was altered, or it was sealed to "
            "another key"
        ) from exc


def seal_file(
    path: Union[str, Path],
    plaintext: bytes,
    recipient: hybrid.KemPublicKey,
    kind: int = KIND_WALLET,
) -> dict:
    """Write a sealed container to a path and report what was written."""

    container = seal(plaintext, recipient, kind)
    target = Path(path)
    target.write_bytes(container)
    return {
        "path": str(target),
        "format": container_format.FORMATS[FORMAT_VERSION],
        "format_version": FORMAT_VERSION,
        "kind": KINDS[kind],
        "plaintext_bytes": len(plaintext),
        "container_bytes": len(container),
        "overhead_bytes": len(container) - len(plaintext),
    }


def open_file(
    path: Union[str, Path],
    recipient: hybrid.KemSecretKey,
    expect_kind: int | None = None,
) -> bytes:
    """Read a sealed container from a path and recover the file inside."""

    return open_container(Path(path).read_bytes(), recipient, expect_kind)


__all__ = [
    "MAX_PAYLOAD",
    "TAG_SIZE",
    "KIND_BACKUP",
    "KIND_WALLET",
    "open_container",
    "open_file",
    "seal",
    "seal_file",
]
