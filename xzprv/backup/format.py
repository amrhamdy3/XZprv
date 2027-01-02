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
FORMAT_VERSION_2 = 2
FORMAT_NAME_2 = "xzprv-sealed-v2"

# Every container version this build opens, and the name it goes by. Version 2 adds
# a key-agreement suite byte and reads its key-material lengths from the file, so a
# second KEM is a new suite identifier rather than a new format.
FORMATS = {FORMAT_VERSION: FORMAT_NAME, FORMAT_VERSION_2: FORMAT_NAME_2}


def overhead_bytes() -> int:
    """How much larger a container is than the file it carries."""

    return HEADER_LENGTH + TAG_SIZE


def maximum_header_length() -> int:
    """The largest header any container this build opens can carry.

    A version 1 header is one fixed length. A version 2 header is a fixed part
    plus the key material of the suite it names, and the suites carry different
    amounts of it, so the bound that covers every container this build can open
    is the largest of them: 6,799 bytes with the HQC-128 suite, against the 2,396
    a version 1 header takes.

    This is the bound a size guard has to use before it has parsed anything, and
    that is why it is the largest header rather than the header in hand. A guard
    that used the version 1 length refused a suite 2 container this same build
    had just sealed, 4,403 bytes before the end of what seal can produce.
    """

    # Imported here because kems reads this module: at module level the two would
    # import each other.
    from . import kems

    fixed = len(MAGIC) + 4 + 1 + 4 + 4 + NONCE_SIZE
    lengths = [HEADER_LENGTH]
    for suite in kems.SUITES.values():
        lengths.append(
            fixed
            + encoding.encoded_length(suite, encoding.TYPE_KEM_PUBLIC)
            + encoding.encoded_length(suite, encoding.TYPE_KEM_CIPHERTEXT)
        )
    return max(lengths)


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


def build_header_v2(
    kind: int,
    suite_id: int,
    recipient,
    ciphertext,
    nonce: bytes,
) -> bytes:
    """The header for a container whose suite is named in the header itself.

    Version 2 is version 1 plus a suite byte, and its two key-material lengths are
    read from the file rather than fixed by the format: a suite brings its own
    component lengths, and the composite encoding inside already carries them. What
    stays fixed is the order, the identifiers this build accepts, and the rule that
    the two encodings must be exactly as long as the suite says.
    """

    from . import kems

    require_kind(kind)
    suite = kems.suite_for(suite_id)
    encoded_public = encoding.encode_public(recipient)
    encoded_ciphertext = encoding.encode_ciphertext(ciphertext)
    expected_public = encoding.encoded_length(suite, encoding.TYPE_KEM_PUBLIC)
    expected_ciphertext = encoding.encoded_length(suite, encoding.TYPE_KEM_CIPHERTEXT)
    if len(encoded_public) != expected_public or len(encoded_ciphertext) != expected_ciphertext:
        raise BackupError(
            f"suite {suite.suite_id} ({suite.name}) fixes {expected_public} and "
            f"{expected_ciphertext} bytes of key material, and this is "
            f"{len(encoded_public)} and {len(encoded_ciphertext)}"
        )
    if len(nonce) != NONCE_SIZE:
        raise BackupError(f"a nonce must be {NONCE_SIZE} bytes")
    return b"".join(
        (
            MAGIC,
            bytes([FORMAT_VERSION_2, kind, KDF_HKDF_SHA256, AEAD_AES_256_GCM, suite.suite_id]),
            len(encoded_public).to_bytes(4, "big"),
            encoded_public,
            len(encoded_ciphertext).to_bytes(4, "big"),
            encoded_ciphertext,
            nonce,
        )
    )


def parse_header_v2(data: bytes) -> dict:
    """Read a version 2 header, with the suite deciding what the key material is."""

    from . import kems

    position = 12
    if len(data) < position + 1:
        raise BackupError("too short to be a version 2 container")
    suite_id = data[position]
    position += 1
    suite = kems.suite_for(suite_id)
    if position + 4 > len(data):
        raise BackupError("truncated public key length")
    public_length = int.from_bytes(data[position : position + 4], "big")
    position += 4
    expected_public = encoding.encoded_length(suite, encoding.TYPE_KEM_PUBLIC)
    if public_length != expected_public:
        raise BackupError(
            f"the KEM public key length is {public_length}, and suite {suite.suite_id} "
            f"({suite.name}) fixes {expected_public}"
        )
    if position + public_length > len(data):
        raise BackupError(
            f"truncated key material: the header declares {public_length} bytes of "
            f"public key and the file ends {position + public_length - len(data)} "
            "bytes short of it"
        )
    encoded_public = data[position : position + public_length]
    position += public_length
    if position + 4 > len(data):
        raise BackupError("truncated ciphertext length")
    ciphertext_length = int.from_bytes(data[position : position + 4], "big")
    position += 4
    expected_ciphertext = encoding.encoded_length(suite, encoding.TYPE_KEM_CIPHERTEXT)
    if ciphertext_length != expected_ciphertext:
        raise BackupError(
            f"the KEM ciphertext length is {ciphertext_length}, and suite {suite.suite_id} "
            f"({suite.name}) fixes {expected_ciphertext}"
        )
    if position + ciphertext_length > len(data):
        raise BackupError(
            f"truncated key material: the header declares {ciphertext_length} bytes "
            f"of ciphertext and the file ends "
            f"{position + ciphertext_length - len(data)} bytes short of it"
        )
    encoded_ciphertext = data[position : position + ciphertext_length]
    position += ciphertext_length
    nonce = data[position : position + NONCE_SIZE]
    if len(nonce) != NONCE_SIZE:
        raise BackupError("truncated nonce")
    position += NONCE_SIZE
    if len(data) < position + TAG_SIZE:
        raise BackupError(
            f"too short to be a version {FORMAT_VERSION_2} container: {len(data)} bytes, at "
            f"least {position + TAG_SIZE} needed for the header and the tag"
        )
    try:
        public_key = encoding.decode_public(encoded_public, suite.suite_id)
        kem_ciphertext = encoding.decode_ciphertext(encoded_ciphertext, suite.suite_id)
    except ValueError as exc:
        raise BackupError(f"the key material is not a valid composite encoding: {exc}") from exc
    return {
        "format": FORMATS[FORMAT_VERSION_2],
        "version": FORMAT_VERSION_2,
        "kind": data[9],
        "kind_name": KINDS[data[9]],
        "kdf": data[10],
        "aead": data[11],
        "suite_id": suite.suite_id,
        "suite_name": suite.name,
        "kem_public": public_key,
        "kem_ciphertext": kem_ciphertext,
        "nonce": nonce,
        "header": data[:position],
        "header_length": position,
        "payload_length": len(data) - position - TAG_SIZE,
    }


def parse_header(container: bytes) -> dict:
    """Read the header without a key. Every field is checked, not assumed."""

    if not isinstance(container, (bytes, bytearray)):
        raise BackupError("a container is bytes")
    data = bytes(container)
    if len(data) < len(MAGIC) + 4 + TAG_SIZE:
        raise BackupError(
            f"too short to be a container: {len(data)} bytes, at least "
            f"{len(MAGIC) + 4 + TAG_SIZE} needed"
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

    if version == FORMAT_VERSION_2:
        try:
            return parse_header_v2(data)
        except BackupError as exc:
            # A version 1 header whose version byte was flipped to 2 reads as a
            # version 2 header whose suite byte is the first byte of the old
            # public-key length field, which is 0. The refusal is correct either
            # way, but "unknown key-agreement suite 0" sends the reader looking
            # for a suite when what they have is an altered file.
            if "unknown key-agreement suite" not in str(exc):
                raise
            raise BackupError(
                "this container's version byte says format "
                f"{FORMAT_VERSION_2}, but the byte after it does not name a suite "
                f"this build carries ({exc}). A version 1 container whose version "
                "byte was altered reads exactly like this."
            ) from exc
    if len(data) < HEADER_LENGTH + TAG_SIZE:
        raise BackupError(
            f"too short to be a version {FORMAT_VERSION} container: {len(data)} bytes, at least "
            f"{HEADER_LENGTH + TAG_SIZE} needed"
        )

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
    if position + ciphertext_length > len(data):
        raise BackupError(
            f"truncated key material: the header declares {ciphertext_length} bytes "
            f"of ciphertext and the file ends "
            f"{position + ciphertext_length - len(data)} bytes short of it"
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


def fingerprint(public_key) -> str:
    """SHA-256 of the composite encoding, as 16 groups of four hex characters.

    This is the string two people compare out of band, and the one the Android
    build prints for the same key. It covers both halves, so a key whose
    classical half was swapped for another is a different fingerprint.
    """

    if isinstance(public_key, KemPublicKey):
        encoded = encoding.encode_kem_public(public_key)
    else:
        encoded = encoding.encode_public(public_key)
    digest = hashlib.sha256(encoded).hexdigest().upper()
    return " ".join(digest[index : index + 4] for index in range(0, len(digest), 4))


def _suite_display(parsed: dict) -> str:
    """How the container's key agreement is named in a human-readable report.

    Version 1 has one suite, so its string is the one this build has always
    printed; version 2 names the suite the header carries rather than assuming
    the only one that existed when the format was written.
    """

    from . import kems

    return kems.suite_for(parsed.get("suite_id", kems.DEFAULT_SUITE)).display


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
        "key_agreement": _suite_display(parsed),
        "sealed_to": fingerprint(parsed["kem_public"]),
        "payload_bytes": parsed["payload_length"],
        "container_bytes": len(bytes(container)),
        "overhead_bytes": len(bytes(container)) - parsed["payload_length"],
    }
