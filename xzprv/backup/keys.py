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

from . import encoding, kems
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
VERSION_2 = 2

SECRET_FILE_LENGTH = (
    len(MAGIC) + 1 + X25519_SECRET_LENGTH + ML_KEM_768_SECRET_LENGTH + ML_KEM_768_PUBLIC_LENGTH
)

PUBLIC_KEY_HEADER = "xzprv-pq KEM public key v1"
# A public key beyond suite 1 says so on its own header line. A bare base64 or raw
# encoding of one cannot be told from another suite's by length alone in every
# case, and guessing the suite would be the kind of quiet wrong answer this
# project spends its time removing.
PUBLIC_KEY_HEADER_2 = "xzprv-pq KEM public key v2"


def encode_secret_key(secret_key) -> bytes:
    """The bytes of a key file for this secret key.

    Suite 1 writes version 1, byte-for-byte the file this build has always
    written and the one the Android build reads. Any other suite writes version 2,
    which is version 1 plus the suite identifier and the suite's own component
    lengths: a key file has to say which key agreement it belongs to, or a key of
    one suite would be read as a damaged key of another.
    """

    if isinstance(secret_key, KemSecretKey):
        suite = kems.suite_for(kems.SUITE_X25519_ML_KEM_768)
        classical = secret_key.classical
        post_quantum = secret_key.post_quantum
        post_quantum_public = secret_key.post_quantum_public
    elif isinstance(secret_key, kems.SecretKey):
        suite = kems.suite_for(secret_key.suite_id)
        classical = secret_key.classical
        post_quantum = secret_key.post_quantum
        post_quantum_public = secret_key.post_quantum_public
    else:
        raise TypeError("the secret key is a hybrid KEM secret key")
    if suite.suite_id == kems.SUITE_X25519_ML_KEM_768:
        return b"".join((MAGIC, bytes([VERSION]), classical, post_quantum, post_quantum_public))
    return b"".join(
        (MAGIC, bytes([VERSION_2, suite.suite_id]), classical, post_quantum, post_quantum_public)
    )


def decode_secret_key(data: bytes) -> "kems.SecretKey":
    """Read a key file. A wrong magic, version or length is a refusal.

    Returns the suite registry's secret key, which carries the suite it belongs to.
    A version 1 file is suite 1, because that is the only suite that existed when
    version 1 was the only version.
    """

    if not isinstance(data, (bytes, bytearray)):
        raise BackupError("a key file is bytes")
    data = bytes(data)
    if data[: len(MAGIC)] != MAGIC:
        raise BackupError("this is not an XZprv backup key file")
    if len(data) <= len(MAGIC):
        raise BackupError(
            "this key file stops after its magic: it carries no version byte, so it is "
            "truncated rather than a key of another version"
        )
    version = data[len(MAGIC)]
    if version == VERSION:
        if len(data) != SECRET_FILE_LENGTH:
            raise BackupError(
                f"this is not an XZprv backup key file: expected {SECRET_FILE_LENGTH} bytes, "
                f"found {len(data)}"
            )
        suite = kems.suite_for(kems.SUITE_X25519_ML_KEM_768)
        offset = len(MAGIC) + 1
    elif version == VERSION_2:
        if len(data) < len(MAGIC) + 2:
            raise BackupError("this key file is truncated")
        suite = kems.suite_for(data[len(MAGIC) + 1])
        expected = (
            len(MAGIC) + 2 + X25519_SECRET_LENGTH + suite.pq_secret_length + suite.pq_public_length
        )
        if len(data) != expected:
            raise BackupError(
                f"this key file says suite {suite.suite_id} ({suite.name}), which fixes "
                f"{expected} bytes, and it is {len(data)}"
            )
        offset = len(MAGIC) + 2
    else:
        raise BackupError(
            f"this key file is version {version}; this build reads versions {VERSION} and {VERSION_2}"
        )
    classical = data[offset : offset + X25519_SECRET_LENGTH]
    offset += X25519_SECRET_LENGTH
    post_quantum = data[offset : offset + suite.pq_secret_length]
    offset += suite.pq_secret_length
    post_quantum_public = data[offset : offset + suite.pq_public_length]
    try:
        secret_key = kems.SecretKey(
            suite_id=suite.suite_id,
            classical=classical,
            post_quantum=post_quantum,
            post_quantum_public=post_quantum_public,
        )
        kems.validate_secret_key(secret_key)
    except (ValueError, BackupError) as exc:
        raise BackupError(f"this key file is damaged: {exc}") from exc
    return secret_key


def export_public_key(public_key) -> str:
    """The public key as a small text file: one line saying what it is, then base64."""

    if isinstance(public_key, KemPublicKey):
        header = PUBLIC_KEY_HEADER
        encoded = encoding.encode_kem_public(public_key)
    elif isinstance(public_key, kems.PublicKey):
        suite = kems.suite_for(public_key.suite_id)
        if suite.suite_id == kems.SUITE_X25519_ML_KEM_768:
            header = PUBLIC_KEY_HEADER
        else:
            header = f"{PUBLIC_KEY_HEADER_2} suite={suite.suite_id} name={suite.name}"
        encoded = encoding.encode_public(public_key)
    else:
        raise TypeError("the public key is a hybrid KEM public key")
    body = base64.b64encode(encoded).decode("ascii")
    return f"{header}\n{body}\n"


def _import_public_key_v2(text: str) -> "kems.PublicKey":
    """A suite 2 or later public key: the header names the suite, the body is base64."""

    header, _, rest = text.partition("\n")
    fields = dict(
        part.split("=", 1) for part in header[len(PUBLIC_KEY_HEADER_2) :].split() if "=" in part
    )
    suite_id = fields.get("suite")
    # str.isdigit() accepts characters int() refuses, such as a superscript two, so
    # the check is for ASCII digits and the conversion cannot raise.
    if not suite_id or not all("0" <= character <= "9" for character in suite_id):
        raise BackupError(
            f"that public key says {header!r}, and a version 2 public key names its suite"
        )
    suite = kems.suite_for(int(suite_id))
    named = fields.get("name")
    if named and named != suite.name:
        raise BackupError(
            f"that public key names suite {suite_id} as {named!r}, and this build knows it as "
            f"{suite.name!r}"
        )
    body = "".join(rest.split())
    try:
        decoded = base64.b64decode(body, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise BackupError(f"that public key is not base64: {exc}") from exc
    try:
        return encoding.decode_public(decoded, suite.suite_id)
    except ValueError as exc:
        raise BackupError(f"that public key is not a valid encoding: {exc}") from exc


def import_public_key(data: bytes | str) -> KemPublicKey:
    """Read a public key from what someone sent.

    Accepted: the text form above, a bare base64 body (wrapped or not), or the
    raw 1,230-byte composite encoding. Anything else is a refusal, and the
    message says which of the three it was not.
    """

    if isinstance(data, str):
        text = data.strip()
        raw = None
        if text.startswith(PUBLIC_KEY_HEADER_2):
            return _import_public_key_v2(text)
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

    if text.startswith(PUBLIC_KEY_HEADER_2):
        return _import_public_key_v2(text)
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
