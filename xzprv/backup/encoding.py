# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The canonical encoding of the two values a sealed container carries.

A composite value has to commit to what it is: which version, which algorithms,
which components, in which order. Otherwise the bytes are ambiguous and two
implementations can disagree while both "work". The layout is the one in the
xzprv-pq specification (section 2 of the prototype's ``docs/spec.md``, which is
not in this repository):

    version(1) | type(1) | (algorithm id(2) | length(4) | component) per component

with every integer big-endian, and a parser that rejects anything that is not
exactly canonical: an unknown version, an unknown or wrong type, an algorithm
identifier that is not the one this position requires, a component whose length
is not the one that algorithm requires, a zero-length component, a length that
runs past the end, and any trailing byte.

Only the two values a container carries are encoded here: the KEM public key and
the KEM ciphertext. The signature types the specification also defines are not
implemented in this repository, because signing happens inside the engine and
not in this repository's Python.
"""

from __future__ import annotations

from .hybrid import KemCiphertext, KemPublicKey

VERSION = 1

TYPE_KEM_PUBLIC = 0x01
TYPE_KEM_CIPHERTEXT = 0x02

ALG_X25519 = 0x0001
ALG_ML_KEM_768 = 0x0002

KEM_ALGORITHMS = (ALG_X25519, ALG_ML_KEM_768)

# The exact component length each identifier requires, per type. A parser that
# skipped this would accept a 31-byte key as canonical.
COMPONENT_LENGTHS = {
    (TYPE_KEM_PUBLIC, ALG_X25519): 32,
    (TYPE_KEM_PUBLIC, ALG_ML_KEM_768): 1184,
    (TYPE_KEM_CIPHERTEXT, ALG_X25519): 32,
    (TYPE_KEM_CIPHERTEXT, ALG_ML_KEM_768): 1088,
}

TYPE_NAMES = {
    TYPE_KEM_PUBLIC: "KEM public key",
    TYPE_KEM_CIPHERTEXT: "KEM ciphertext",
}

# 2 + 2*(2 + 4) + 32 + 1184, and 2 + 2*(2 + 4) + 32 + 1088.
KEM_PUBLIC_LENGTH = 1230
KEM_CIPHERTEXT_LENGTH = 1134


def algorithms_for(suite) -> tuple[int, int]:
    """The two component identifiers a suite's encoding carries, in order."""

    return (suite.classical_alg, suite.pq_alg)


def component_lengths(suite, value_type: int) -> tuple[int, int]:
    """The exact length each of a suite's components must have, per value type."""

    if value_type == TYPE_KEM_PUBLIC:
        return (32, suite.pq_public_length)
    if value_type == TYPE_KEM_CIPHERTEXT:
        return (32, suite.pq_ciphertext_length)
    raise ValueError(f"unknown composite type 0x{value_type:02x}")


def _pack_for(suite, value_type: int, parts: tuple[bytes, ...]) -> bytes:
    """One composite value, with the suite's identifiers and its own lengths.

    The layout does not change with the suite: version, type, then
    ``(algorithm id, length, component)`` twice. What changes is which identifiers
    appear and how long the components are, which is why a parser has to be told
    the suite before it can call a value canonical.
    """

    out = bytearray()
    out.append(VERSION)
    out.append(value_type)
    algorithms = algorithms_for(suite)
    lengths = component_lengths(suite, value_type)
    for algorithm, expected, part in zip(algorithms, lengths, parts):
        if not part:
            raise ValueError("a component may not be empty")
        if len(part) != expected:
            raise ValueError(
                f"{TYPE_NAMES[value_type]} component 0x{algorithm:04x} must be "
                f"{expected} bytes, got {len(part)}"
            )
        out += algorithm.to_bytes(2, "big")
        out += len(part).to_bytes(4, "big")
        out += part
    return bytes(out)


def _unpack_for(suite, data: bytes, value_type: int) -> tuple[bytes, bytes]:
    """Read one composite value back, refusing anything not canonical for the suite."""

    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("a composite encoding is bytes")
    data = bytes(data)
    if len(data) < 2:
        raise ValueError("too short to be a composite encoding")
    if data[0] != VERSION:
        raise ValueError(f"unknown encoding version {data[0]}")
    if data[1] != value_type:
        raise ValueError(
            f"expected a {TYPE_NAMES[value_type]} (type 0x{value_type:02x}), "
            f"found type 0x{data[1]:02x}"
        )
    algorithms = algorithms_for(suite)
    lengths = component_lengths(suite, value_type)
    offset = 2
    parts: list[bytes] = []
    for algorithm, expected in zip(algorithms, lengths):
        if offset + 6 > len(data):
            raise ValueError("truncated component header")
        found = int.from_bytes(data[offset : offset + 2], "big")
        if found != algorithm:
            raise ValueError(
                f"component expects algorithm 0x{algorithm:04x}, found 0x{found:04x}"
            )
        length = int.from_bytes(data[offset + 2 : offset + 6], "big")
        if length != expected:
            raise ValueError(
                f"{TYPE_NAMES[value_type]} component 0x{algorithm:04x} must be "
                f"{expected} bytes, got {length}"
            )
        offset += 6
        if offset + length > len(data):
            raise ValueError("truncated component")
        parts.append(data[offset : offset + length])
        offset += length
    if offset != len(data):
        raise ValueError("trailing bytes after the last component")
    return parts[0], parts[1]


def encode_public(key) -> bytes:
    """A suite's public key, encoded with that suite's identifiers."""

    from . import kems

    return _pack_for(kems.suite_for(key.suite_id), TYPE_KEM_PUBLIC, (key.classical, key.post_quantum))


def decode_public(data: bytes, suite_id: int):
    from . import kems

    suite = kems.suite_for(suite_id)
    classical, post_quantum = _unpack_for(suite, data, TYPE_KEM_PUBLIC)
    return kems.PublicKey(suite_id=suite.suite_id, classical=classical, post_quantum=post_quantum)


def encode_ciphertext(value) -> bytes:
    from . import kems

    return _pack_for(
        kems.suite_for(value.suite_id), TYPE_KEM_CIPHERTEXT, (value.classical, value.post_quantum)
    )


def decode_ciphertext(data: bytes, suite_id: int):
    from . import kems

    suite = kems.suite_for(suite_id)
    classical, post_quantum = _unpack_for(suite, data, TYPE_KEM_CIPHERTEXT)
    return kems.Ciphertext(suite_id=suite.suite_id, classical=classical, post_quantum=post_quantum)


def encoded_length(suite, value_type: int) -> int:
    """How many bytes a suite's composite value occupies, header included."""

    return 2 + 2 * (2 + 4) + sum(component_lengths(suite, value_type))


def _pack(value_type: int, parts: tuple[bytes, ...]) -> bytes:
    out = bytearray()
    out.append(VERSION)
    out.append(value_type)
    for algorithm, part in zip(KEM_ALGORITHMS, parts):
        if not part:
            raise ValueError("a component may not be empty")
        expected = COMPONENT_LENGTHS[(value_type, algorithm)]
        if len(part) != expected:
            raise ValueError(
                f"{TYPE_NAMES[value_type]} component 0x{algorithm:04x} must be "
                f"{expected} bytes, got {len(part)}"
            )
        out += algorithm.to_bytes(2, "big")
        out += len(part).to_bytes(4, "big")
        out += part
    return bytes(out)


def _unpack(data: bytes, value_type: int) -> tuple[bytes, bytes]:
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("a composite encoding is bytes")
    data = bytes(data)
    if len(data) < 2:
        raise ValueError("too short to be a composite encoding")
    if data[0] != VERSION:
        raise ValueError(f"unknown encoding version {data[0]}")
    if data[1] != value_type:
        raise ValueError(
            f"expected a {TYPE_NAMES[value_type]} (type 0x{value_type:02x}), "
            f"found type 0x{data[1]:02x}"
        )
    offset = 2
    parts: list[bytes] = []
    for algorithm in KEM_ALGORITHMS:
        if offset + 6 > len(data):
            raise ValueError("truncated component header")
        found = int.from_bytes(data[offset : offset + 2], "big")
        if found != algorithm:
            raise ValueError(
                f"component expects algorithm 0x{algorithm:04x}, found 0x{found:04x}"
            )
        length = int.from_bytes(data[offset + 2 : offset + 6], "big")
        expected = COMPONENT_LENGTHS[(value_type, algorithm)]
        if length != expected:
            raise ValueError(
                f"{TYPE_NAMES[value_type]} component 0x{algorithm:04x} must be "
                f"{expected} bytes, got {length}"
            )
        offset += 6
        if offset + length > len(data):
            raise ValueError("truncated component")
        parts.append(data[offset : offset + length])
        offset += length
    if offset != len(data):
        raise ValueError("trailing bytes after the last component")
    return parts[0], parts[1]


def encode_kem_public(key: KemPublicKey) -> bytes:
    return _pack(TYPE_KEM_PUBLIC, (key.classical, key.post_quantum))


def decode_kem_public(data: bytes) -> KemPublicKey:
    classical, post_quantum = _unpack(data, TYPE_KEM_PUBLIC)
    return KemPublicKey(classical=classical, post_quantum=post_quantum)


def encode_kem_ciphertext(value: KemCiphertext) -> bytes:
    return _pack(TYPE_KEM_CIPHERTEXT, (value.classical, value.post_quantum))


def decode_kem_ciphertext(data: bytes) -> KemCiphertext:
    classical, post_quantum = _unpack(data, TYPE_KEM_CIPHERTEXT)
    return KemCiphertext(classical=classical, post_quantum=post_quantum)
