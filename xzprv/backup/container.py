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
from . import hybrid, kems
from .errors import BackupError, BackupUnavailable, install_hint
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
#
# The header is the largest one any suite can carry, not the version 1 length: a
# version 2 header is 6,799 bytes with HQC-128 against 2,396 for version 1, so
# the version 1 length refused a suite 2 container this build had just sealed,
# 4,403 bytes before the end of what seal can produce. The bound is the worst
# case because it has to hold before the header is parsed; once the header is
# parsed, the payload itself is checked against MAX_PAYLOAD below.
MAX_HEADER_LENGTH = container_format.maximum_header_length()
MAX_CONTAINER_SIZE = MAX_PAYLOAD + MAX_HEADER_LENGTH + TAG_SIZE


def _too_large(what: str, size: int) -> BackupError:
    return BackupError(
        f"this build opens containers up to {MAX_PAYLOAD // (1024 * 1024)} MiB of payload; "
        f"{what} is {size} bytes"
    )


def read_container_file(path: Path) -> bytes:
    """Read a container from a path, refusing an oversized file before reading it.

    Public because a caller that needs the container's bytes rather than the file
    inside it - the restore check does - must go through the same guard, and a
    second copy of the guard is a second place for it to drift.

    ``read_bytes`` allocates the whole file and only then meets the size check in
    ``open_container``, so a file of any size that reached this machine would be
    read into memory before being refused. The directory entry gives the size for
    the price of a stat, so a hostile file costs a stat rather than its own length
    in memory. The bounded read after it is the second line of defence: it covers
    a file that grows between the two calls, and a path that is not a regular file
    and so has no size of its own.
    """

    # A missing file raises FileNotFoundError, as it did from read_bytes: that is
    # the caller's path being wrong, not the container being refused.
    size = path.stat().st_size
    if size > MAX_CONTAINER_SIZE:
        raise _too_large("that file", size)
    with path.open("rb") as stream:
        data = stream.read(MAX_CONTAINER_SIZE + 1)
    if len(data) > MAX_CONTAINER_SIZE:
        raise BackupError(
            f"this file grew past the {MAX_CONTAINER_SIZE}-byte limit while it was "
            "being read; nothing was opened"
        )
    return data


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
            f"HKDF-SHA256, and it is not installed. {install_hint()}"
        ) from exc
    return AESGCM, HKDF, hashes, InvalidTag


def _derive_key(secret: bytes, kind: int, version: int = FORMAT_VERSION) -> bytes:
    _, HKDF, hashes, _ = aead_library()
    info = KDF_LABEL + bytes([version, kind, AEAD_AES_256_GCM])
    return HKDF(
        algorithm=hashes.SHA256(),
        length=KEY_SIZE,
        salt=b"",
        info=info,
    ).derive(secret)


def _as_public(recipient) -> "kems.PublicKey":
    """A public key as the suite registry sees it, whichever type was handed in.

    ``hybrid.KemPublicKey`` is the suite 1 type every caller uses today; a suite
    beyond it hands in ``kems.PublicKey``. Both are accepted here so the container
    code has one path, and a key of any other kind is a type error rather than a
    later attribute error.
    """

    if isinstance(recipient, hybrid.KemPublicKey):
        return kems.PublicKey(
            suite_id=kems.SUITE_X25519_ML_KEM_768,
            classical=recipient.classical,
            post_quantum=recipient.post_quantum,
        )
    if isinstance(recipient, kems.PublicKey):
        return recipient
    raise TypeError("the recipient is a hybrid KEM public key")


def _as_secret(recipient) -> "kems.SecretKey":
    if isinstance(recipient, hybrid.KemSecretKey):
        return kems.SecretKey(
            suite_id=kems.SUITE_X25519_ML_KEM_768,
            classical=recipient.classical,
            post_quantum=recipient.post_quantum,
            post_quantum_public=recipient.post_quantum_public,
        )
    if isinstance(recipient, kems.SecretKey):
        return recipient
    raise TypeError("the recipient is a hybrid KEM secret key")


def seal(
    plaintext: bytes,
    recipient: hybrid.KemPublicKey,
    kind: int = KIND_WALLET,
) -> bytes:
    """Encrypt a wallet file or a backup to a hybrid public key."""

    if not isinstance(plaintext, (bytes, bytearray)):
        raise TypeError("the plaintext is bytes")
    recipient = _as_public(recipient)
    container_format.require_kind(kind)
    if len(plaintext) > MAX_PAYLOAD:
        raise BackupError(
            f"this build seals files up to {MAX_PAYLOAD // (1024 * 1024)} MiB; "
            f"that file is {len(plaintext)} bytes"
        )
    AESGCM, _, _, _ = aead_library()
    try:
        ciphertext, secret = kems.encapsulate(recipient)
    except ValueError as exc:
        # An all-zero or low-order X25519 half is a well-formed key of the right
        # length, so it reaches the key agreement and is refused there. That is a
        # refusal of this public key, not a crash, and it belongs in the one error
        # type this package documents.
        raise BackupError(
            "that public key cannot be used to seal: its X25519 half is not a point "
            "this build accepts"
        ) from exc
    nonce = os.urandom(NONCE_SIZE)
    if recipient.suite_id == kems.SUITE_X25519_ML_KEM_768:
        # Suite 1 keeps writing version 1: a container this build seals today has
        # to open in the implementations that already read it, so the new version
        # is written only by a suite those implementations never had.
        header = build_header(kind, recipient, ciphertext, nonce)
        version = FORMAT_VERSION
    else:
        header = container_format.build_header_v2(
            kind, recipient.suite_id, recipient, ciphertext, nonce
        )
        version = container_format.FORMAT_VERSION_2
    sealed = AESGCM(_derive_key(secret, kind, version)).encrypt(nonce, bytes(plaintext), header)
    return header + sealed


def open_container(
    container: bytes,
    recipient: hybrid.KemSecretKey,
    expect_kind: int | None = None,
) -> bytes:
    """Recover the file inside a container. Any alteration is a refusal."""

    recipient = _as_secret(recipient)
    if len(container) > MAX_CONTAINER_SIZE:
        raise _too_large("that container", len(container))
    AESGCM, _, _, InvalidTag = aead_library()
    parsed = parse_header(container)
    # The file-size guard above is the worst case over every version and suite.
    # This is the same bound against the header this container actually carries,
    # so the refusal names the payload, which is the thing that is too large.
    if parsed["payload_length"] > MAX_PAYLOAD:
        raise _too_large("that container's payload", parsed["payload_length"])
    if expect_kind is not None and parsed["kind"] != expect_kind:
        raise BackupError(
            f"this container holds a {parsed['kind_name']}, not a "
            f"{KINDS.get(expect_kind, expect_kind)}"
        )
    container_suite = parsed.get("suite_id", kems.SUITE_X25519_ML_KEM_768)
    if container_suite != recipient.suite_id:
        raise BackupError(
            f"this container is suite {container_suite} "
            f"({kems.suite_for(container_suite).name}) and the key is suite "
            f"{recipient.suite_id} ({kems.suite_for(recipient.suite_id).name}): a key from "
            "one suite never opens a container from another"
        )
    if parsed["kem_public"].post_quantum != recipient.post_quantum_public:
        suite = kems.suite_for(container_suite)
        if not suite.pq_secret_carries_public:
            # Suite 2's secret key does not carry the public half, and this build
            # knows no offset for one, so a damaged key file and another
            # recipient's key reach this line looking the same. Naming only the
            # wrong key sends the reader looking for a key they do not have.
            raise BackupError(
                "this container is sealed to a different recipient key, or this key "
                f"file is damaged: suite {suite.suite_id} ({suite.name}) keeps no "
                "public half in its secret key, so the two cannot be told apart here"
            )
        raise BackupError("this container is sealed to a different recipient key")
    ciphertext = parsed["kem_ciphertext"]
    if not isinstance(ciphertext, kems.Ciphertext):
        # A version 1 header parses to the suite 1 types the format module has
        # always produced; the key agreement wants the registry's, which carries
        # the suite it belongs to.
        ciphertext = kems.Ciphertext(
            suite_id=container_suite,
            classical=ciphertext.classical,
            post_quantum=ciphertext.post_quantum,
        )
    try:
        secret = kems.decapsulate(recipient, ciphertext)
    except ValueError as exc:
        # The X25519 half of a ciphertext is checked nowhere before this point: an
        # all-zero or low-order point is a valid encoding of the right length. The
        # key agreement refuses it with a ValueError, and a caller of this package
        # is promised BackupError for every refusal on the path.
        raise BackupError(
            "the key agreement refused this container's key material: the container "
            "was altered, or the key file is damaged"
        ) from exc
    key = _derive_key(secret, parsed["kind"], parsed["version"])
    try:
        return AESGCM(key).decrypt(
            parsed["nonce"],
            # A view, not a copy: slicing the bytes would duplicate a payload of up
            # to 64 MiB before the tag that decides whether it is worth keeping.
            memoryview(container)[parsed["header_length"] :],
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
    # The version is read back out of the header that was just written rather than
    # assumed: which version a container gets depends on the suite it was sealed
    # to, and reporting the wrong one is the sort of small untruth this project
    # keeps having to remove.
    written = container_format.parse_header(container)
    return {
        "path": str(target),
        "format": written["format"],
        "format_version": written["version"],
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
    """Read a sealed container from a path and recover the file inside.

    The file's size is checked before it is read, so a container a stranger sent
    cannot cost this process more memory than the limit in ``MAX_CONTAINER_SIZE``.
    """

    return open_container(read_container_file(Path(path)), recipient, expect_kind)


__all__ = [
    "MAX_PAYLOAD",
    "TAG_SIZE",
    "KIND_BACKUP",
    "KIND_WALLET",
    "open_container",
    "open_file",
    "read_container_file",
    "seal",
    "seal_file",
]
