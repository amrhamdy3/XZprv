# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The key file this build writes, and the text form of a public key.

The container format deliberately defines no encoding for a secret key: a format
for secret material needs its own review, and publishing one early invites
implementations to invent incompatible ones. So the secret key lives in a file
that names itself as this application's, and the public key travels in the
specification's own composite encoding wrapped in one line of text that says
what it is.

    secret key file = magic "XZPVAULTKEY" | version 0x01
                    | X25519 secret (32) | ML-KEM-768 secret (2400)
                    | ML-KEM-768 public (1184)

3,628 bytes. The ML-KEM public key is carried beside the secret key because the
decapsulator needs it to rebuild the same transcript, which is why the
specification says a decapsulator keeps it with the secret key.

The layout is the one the Android build writes
(``android/app/src/main/java/io/github/amrhamdy3/xzprv/vault/core/KeyFile.java``
on the ``android-vault`` branch): the same magic, the same version byte and the
same three fields in the same order. The public key text form is that build's
form too, header line included, which is what makes a public key a file someone
can send. Reading a key file across the two builds is not tested in this
repository, because testing it needs the other build.
"""

from __future__ import annotations

import base64
import binascii

from . import encoding
from .errors import BackupError
from .hybrid import (
    ML_KEM_768_PUBLIC_LENGTH,
    ML_KEM_768_SECRET_LENGTH,
    X25519_SECRET_LENGTH,
    KemPublicKey,
    KemSecretKey,
)

MAGIC = b"XZPVAULTKEY"
VERSION = 1

SECRET_FILE_LENGTH = (
    len(MAGIC) + 1 + X25519_SECRET_LENGTH + ML_KEM_768_SECRET_LENGTH + ML_KEM_768_PUBLIC_LENGTH
)

PUBLIC_KEY_HEADER = "xzprv-pq KEM public key v1"


def encode_secret_key(secret_key: KemSecretKey) -> bytes:
    """The bytes of a key file for this secret key."""

    if not isinstance(secret_key, KemSecretKey):
        raise TypeError("the secret key is a hybrid KEM secret key")
    return b"".join(
        (
            MAGIC,
            bytes([VERSION]),
            secret_key.classical,
            secret_key.post_quantum,
            secret_key.post_quantum_public,
        )
    )


def decode_secret_key(data: bytes) -> KemSecretKey:
    """Read a key file. A wrong magic, version or length is a refusal."""

    if not isinstance(data, (bytes, bytearray)):
        raise BackupError("a key file is bytes")
    data = bytes(data)
    if len(data) != SECRET_FILE_LENGTH:
        raise BackupError(
            f"this is not an XZprv backup key file: expected {SECRET_FILE_LENGTH} bytes, "
            f"found {len(data)}"
        )
    if data[: len(MAGIC)] != MAGIC:
        raise BackupError("this is not an XZprv backup key file")
    version = data[len(MAGIC)]
    if version != VERSION:
        raise BackupError(
            f"this key file is version {version}; this build reads version {VERSION}"
        )
    offset = len(MAGIC) + 1
    classical = data[offset : offset + X25519_SECRET_LENGTH]
    offset += X25519_SECRET_LENGTH
    post_quantum = data[offset : offset + ML_KEM_768_SECRET_LENGTH]
    offset += ML_KEM_768_SECRET_LENGTH
    post_quantum_public = data[offset : offset + ML_KEM_768_PUBLIC_LENGTH]
    try:
        return KemSecretKey(
            classical=classical,
            post_quantum=post_quantum,
            post_quantum_public=post_quantum_public,
        )
    except ValueError as exc:
        raise BackupError(f"this key file is damaged: {exc}") from exc


def export_public_key(public_key: KemPublicKey) -> str:
    """The public key as a small text file: one line saying what it is, then base64."""

    if not isinstance(public_key, KemPublicKey):
        raise TypeError("the public key is a hybrid KEM public key")
    body = base64.b64encode(encoding.encode_kem_public(public_key)).decode("ascii")
    return f"{PUBLIC_KEY_HEADER}\n{body}\n"


def import_public_key(data: bytes | str) -> KemPublicKey:
    """Read a public key from what someone sent.

    Accepted: the text form above, a bare base64 body (wrapped or not), or the
    raw 1,230-byte composite encoding. Anything else is a refusal, and the
    message says which of the three it was not.
    """

    if isinstance(data, str):
        text = data.strip()
        raw = None
    elif isinstance(data, (bytes, bytearray)):
        raw = bytes(data)
        if not raw:
            raise BackupError("that file is empty")
        if len(raw) == encoding.KEM_PUBLIC_LENGTH:
            try:
                return encoding.decode_kem_public(raw)
            except ValueError as exc:
                raise BackupError(f"that public key is not a valid encoding: {exc}") from exc
        text = raw.decode("utf-8", errors="replace").strip()
    else:
        raise BackupError("a public key is text or bytes")

    if text.startswith(PUBLIC_KEY_HEADER):
        text = text[len(PUBLIC_KEY_HEADER) :].strip()
    # A base64 body arrives wrapped at 64 or 76 columns from most tools that
    # produce one, and `validate=True` refuses the newlines. Whitespace carries
    # no information in base64, so it is dropped before the strict decode.
    text = "".join(text.split())
    try:
        decoded = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise BackupError(
            "that file is not a public key: it is neither the "
            f"{encoding.KEM_PUBLIC_LENGTH}-byte composite encoding nor the text form "
            f"({exc})"
        ) from exc
    if len(decoded) != encoding.KEM_PUBLIC_LENGTH:
        raise BackupError(
            f"that public key is {len(decoded)} bytes; this format fixes "
            f"{encoding.KEM_PUBLIC_LENGTH}"
        )
    try:
        return encoding.decode_kem_public(decoded)
    except ValueError as exc:
        raise BackupError(f"that public key is not a valid encoding: {exc}") from exc
