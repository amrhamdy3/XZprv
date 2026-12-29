# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The key agreement is a slot: a suite identifier, not a choice.

The container's hybrid half is X25519 combined with a post-quantum KEM. Which KEM
is not decided anywhere - Monero's research has not picked one, and this
repository does not pick one for it. So the KEM sits behind a suite identifier:

    suite 1  X25519 + ML-KEM-768    the suite the shipped container uses today
    suite 2  X25519 + HQC-128       a different family, to prove the slot is real

Suite 1 is byte-for-byte what ``xzprv.backup.hybrid`` already wrote, so every
container sealed before this module existed still opens, and the label it hashes
into its transcript is unchanged. Suite 2 exists to show that a second KEM is a
new identifier and a new format version rather than a change to the claim, the
check or the reader above it. **Neither suite is a claim.** HQC is not "chosen"
by being implemented here; a suite is a number in a header and a name in a
document, and ``docs/backup-format.md`` says so.

What a suite must keep, whichever it is: the combined secret goes through one
transcript hash that covers both shared secrets, both ciphertexts and both public
keys, with the suite's own label. A suite with a different label cannot produce a
secret that another suite's container accepts, which is what stops a downgrade
from being a silent one.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from .errors import BackupError, BackupUnavailable, install_hint

CLASSICAL_ALG_X25519 = 0x0001
ALG_ML_KEM_768 = 0x0002
ALG_HQC_128 = 0x0003

SUITE_X25519_ML_KEM_768 = 1
SUITE_X25519_HQC_128 = 2


@dataclass(frozen=True)
class Suite:
    """One hybrid key agreement: a classical half, a post-quantum half, a label."""

    suite_id: int
    name: str
    display: str
    classical_alg: int
    pq_alg: int
    label: bytes
    pq_module: str
    pq_public_length: int
    pq_secret_length: int
    pq_ciphertext_length: int
    pq_secret_carries_public: bool
    # None when the secret key carries no public key, so there is nothing in it to
    # check a stored public key against.
    pq_secret_public_offset: int | None
    status: str
    note: str

    def module(self):
        """The post-quantum KEM module, or a refusal naming what to install."""

        try:
            import importlib

            return importlib.import_module(self.pq_module)
        except ImportError as exc:
            raise BackupUnavailable(
                f"suite {self.suite_id} ({self.name}) needs {self.pq_module} and it is not "
                f"installed. {install_hint()}"
            ) from exc


SUITES: dict[int, Suite] = {
    SUITE_X25519_ML_KEM_768: Suite(
        suite_id=SUITE_X25519_ML_KEM_768,
        name="x25519-ml-kem-768",
        display="X25519 + ML-KEM-768",
        classical_alg=CLASSICAL_ALG_X25519,
        pq_alg=ALG_ML_KEM_768,
        label=b"xzprv-pq-hybrid-kem-v1",
        pq_module="pqcrypto.kem.ml_kem_768",
        pq_public_length=1184,
        pq_secret_length=2400,
        pq_ciphertext_length=1088,
        pq_secret_carries_public=True,
        pq_secret_public_offset=2400 - 1184 - 64,
        status="the suite the shipped container uses",
        note=(
            "FIPS 203 ML-KEM-768. The standard's name here is the library's label "
            "plus key and ciphertext lengths that match it; this build does not check "
            "them against NIST's vectors, and cannot through this API, because keygen "
            "takes no seed. It is what the container writes today, not a statement "
            "that Monero will use it: research-lab #171 argues against Kyber on patent "
            "grounds and #167 argues for isogenies."
        ),
    ),
    SUITE_X25519_HQC_128: Suite(
        suite_id=SUITE_X25519_HQC_128,
        name="x25519-hqc-128",
        display="X25519 + HQC-128",
        classical_alg=CLASSICAL_ALG_X25519,
        pq_alg=ALG_HQC_128,
        label=b"xzprv-pq-hybrid-kem-hqc128-v1",
        pq_module="pqcrypto.kem.hqc_128",
        pq_public_length=2241,
        pq_secret_length=2321,
        pq_ciphertext_length=4433,
        pq_secret_carries_public=False,
        pq_secret_public_offset=None,
        status="a second suite, carried to prove the slot is a slot",
        note=(
            "HQC-128 is code-based, not lattice-based, and it is here to show that a "
            "different family plugs in without touching the claim or the check. It is "
            "not chosen, not reviewed here, and not recommended. HQC has no published "
            "standard either: NIST selected it on 11 March 2025 as the backup KEM "
            "(IR 8545) and has published no FIPS for it, so the 'FIPS 207' label the "
            "library gives it is a reserved number, not a standard. Its secret key "
            "does not carry the public key and this build knows no offset for one, so "
            "suite 2 has no key-file damage check: a mismatched key file fails when "
            "the container does not authenticate, not up front. That is deliberate."
        ),
    ),
}

DEFAULT_SUITE = SUITE_X25519_ML_KEM_768

SHARED_SECRET_LENGTH = 32
CLASSICAL_PUBLIC_LENGTH = 32
CLASSICAL_SECRET_LENGTH = 32


def suite_for(suite_id: int) -> Suite:
    """A suite by identifier, or a refusal that lists the ones this build has."""

    suite = SUITES.get(int(suite_id))
    if suite is None:
        raise BackupError(
            f"unknown key-agreement suite {suite_id!r}; this build knows "
            + ", ".join(f"{s.suite_id} ({s.name})" for s in SUITES.values())
        )
    return suite


def suite_by_name(name: str) -> Suite:
    for suite in SUITES.values():
        if suite.name == name:
            return suite
    raise BackupError(
        f"unknown key-agreement suite {name!r}; this build knows "
        + ", ".join(s.name for s in SUITES.values())
    )


@dataclass(frozen=True)
class PublicKey:
    suite_id: int
    classical: bytes
    post_quantum: bytes

    @property
    def suite(self) -> Suite:
        return suite_for(self.suite_id)


@dataclass(frozen=True)
class SecretKey:
    """A secret key whose secret halves never appear in a repr.

    A frozen dataclass prints its fields by default, and these fields are the two
    secrets a backup is sealed to: a traceback or a log line would carry them. The
    public half stays in the repr, because it is public and it is what a person
    reading the message needs to tell two keys apart.
    """

    suite_id: int
    classical: bytes = field(repr=False)
    post_quantum: bytes = field(repr=False)
    post_quantum_public: bytes = field(default=b"")

    @property
    def suite(self) -> Suite:
        return suite_for(self.suite_id)


@dataclass(frozen=True)
class Ciphertext:
    suite_id: int
    classical: bytes
    post_quantum: bytes

    @property
    def suite(self) -> Suite:
        return suite_for(self.suite_id)


def _x25519():
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import x25519
    except ImportError as exc:  # pragma: no cover - exercised by the missing-dependency test
        raise BackupUnavailable(
            "the sealed backup needs the cryptography library for X25519 and it is not "
            f"installed. {install_hint()}"
        ) from exc
    return x25519, serialization


def _combine(suite: Suite, *parts: bytes) -> bytes:
    digest = hashlib.sha256()
    digest.update(suite.label)
    for part in parts:
        digest.update(len(part).to_bytes(4, "big"))
        digest.update(part)
    return digest.digest()


def _require_length(value: bytes, length: int, what: str) -> None:
    if len(value) != length:
        raise BackupError(f"a {what} is {length} bytes, and this is {len(value)}")


def validate_secret_key(secret_key) -> None:
    """Refuse a secret key whose parts do not belong together.

    The post-quantum half of a suite that stores its public key inside the secret
    key is checked against the copy carried beside it: a mismatch derives a secret
    that never matches the sealer's, and the container then fails to open with
    "wrong key" as the reason, which is the wrong reason. Refusing it here makes
    that a refusal of the key file.
    """

    suite = suite_for(secret_key.suite_id)
    _require_length(secret_key.classical, CLASSICAL_SECRET_LENGTH, "X25519 secret key")
    _require_length(secret_key.post_quantum, suite.pq_secret_length, f"{suite.name} secret key")
    _require_length(
        secret_key.post_quantum_public, suite.pq_public_length, f"{suite.name} public key"
    )
    if suite.pq_secret_carries_public:
        offset = suite.pq_secret_public_offset
        stored = secret_key.post_quantum[offset : offset + suite.pq_public_length]
        if stored != secret_key.post_quantum_public:
            raise BackupError(
                "the post-quantum public key stored beside this secret key is not the one "
                "inside the secret key"
            )


def keygen(suite_id: int = DEFAULT_SUITE) -> tuple[PublicKey, SecretKey]:
    """One X25519 keypair and one post-quantum keypair for this suite."""

    suite = suite_for(suite_id)
    x25519, serialization = _x25519()
    module = suite.module()
    classical_sk = x25519.X25519PrivateKey.generate()
    classical_pk = classical_sk.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
    )
    pq_pk, pq_sk = module.keygen()
    pq_pk, pq_sk = bytes(pq_pk), bytes(pq_sk)
    if suite.pq_secret_carries_public:
        offset = suite.pq_secret_public_offset
        stored = pq_sk[offset : offset + suite.pq_public_length]
        if stored != pq_pk:
            raise BackupError(
                f"suite {suite.suite_id}: the public key beside the secret key is not the one "
                "inside it, which would derive a secret that never matches"
            )
    return (
        PublicKey(suite_id=suite.suite_id, classical=classical_pk, post_quantum=pq_pk),
        SecretKey(
            suite_id=suite.suite_id,
            classical=classical_sk.private_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PrivateFormat.Raw,
                encryption_algorithm=serialization.NoEncryption(),
            ),
            post_quantum=pq_sk,
            post_quantum_public=pq_pk,
        ),
    )


def encapsulate(public_key: PublicKey) -> tuple[Ciphertext, bytes]:
    """Encapsulate to both halves and combine them into one 32-byte secret."""

    suite = suite_for(public_key.suite_id)
    _require_length(public_key.classical, CLASSICAL_PUBLIC_LENGTH, "X25519 public key")
    _require_length(public_key.post_quantum, suite.pq_public_length, f"{suite.name} public key")
    x25519, serialization = _x25519()
    module = suite.module()
    ephemeral = x25519.X25519PrivateKey.generate()
    try:
        classical_ss = ephemeral.exchange(
            x25519.X25519PublicKey.from_public_bytes(public_key.classical)
        )
    except ValueError as exc:
        raise BackupError(
            "that public key cannot be used to seal: its X25519 half is not a point this "
            "build accepts"
        ) from exc
    classical_ct = ephemeral.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
    )
    pq_ct, pq_ss = module.encaps(public_key.post_quantum)
    ciphertext = Ciphertext(
        suite_id=suite.suite_id, classical=classical_ct, post_quantum=bytes(pq_ct)
    )
    secret = _combine(
        suite,
        classical_ss,
        bytes(pq_ss),
        ciphertext.classical,
        ciphertext.post_quantum,
        public_key.classical,
        public_key.post_quantum,
    )
    return ciphertext, secret


def public_key_of(secret_key: SecretKey) -> PublicKey:
    """The public key that belongs to this secret key, for any suite.

    The key is validated first, for the same reason decapsulate validates it: a
    key whose parts do not belong together is a damaged key, and the caller gets
    this package's own refusal rather than whatever the X25519 library raises
    when it is handed a half of the wrong length.
    """

    suite = suite_for(secret_key.suite_id)
    validate_secret_key(secret_key)
    x25519, serialization = _x25519()
    private = x25519.X25519PrivateKey.from_private_bytes(secret_key.classical)
    classical = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
    )
    if suite.pq_secret_carries_public:
        offset = suite.pq_secret_public_offset
        stored = secret_key.post_quantum[offset : offset + suite.pq_public_length]
        if stored != secret_key.post_quantum_public:
            raise BackupError(
                "the post-quantum public key stored beside this secret key is not the one "
                "inside the secret key"
            )
    return PublicKey(
        suite_id=suite.suite_id,
        classical=classical,
        post_quantum=secret_key.post_quantum_public,
    )


def decapsulate(secret_key: SecretKey, ciphertext: Ciphertext) -> bytes:
    """Recover the same combined secret.

    A suite whose post-quantum half rejects implicitly returns a different secret
    rather than raising, so the caller never treats this output as success: the
    container's AEAD tag decides, and it fails closed.
    """

    if secret_key.suite_id != ciphertext.suite_id:
        raise BackupError(
            f"this ciphertext is suite {ciphertext.suite_id} ({ciphertext.suite.name}) and the "
            f"key is suite {secret_key.suite_id} ({secret_key.suite.name}): a secret from one "
            "suite never opens a container from another"
        )
    validate_secret_key(secret_key)
    suite = suite_for(secret_key.suite_id)
    _require_length(ciphertext.classical, CLASSICAL_PUBLIC_LENGTH, "X25519 ciphertext half")
    _require_length(
        ciphertext.post_quantum, suite.pq_ciphertext_length, f"{suite.name} ciphertext"
    )
    x25519, _ = _x25519()
    module = suite.module()
    classical_sk = x25519.X25519PrivateKey.from_private_bytes(secret_key.classical)
    try:
        classical_ss = classical_sk.exchange(
            x25519.X25519PublicKey.from_public_bytes(ciphertext.classical)
        )
    except ValueError as exc:
        raise BackupError(
            "the key agreement refused this container's key material: its X25519 half is not "
            "a point this build accepts, so the container was altered or the key is damaged"
        ) from exc
    pq_ss = module.decaps(secret_key.post_quantum, ciphertext.post_quantum)
    classical_pk = classical_sk.public_key().public_bytes_raw()
    return _combine(
        suite,
        classical_ss,
        bytes(pq_ss),
        ciphertext.classical,
        ciphertext.post_quantum,
        classical_pk,
        secret_key.post_quantum_public,
    )


def catalogue() -> list[dict]:
    """Every suite this build knows, for a caller that wants to list them."""

    return [
        {
            "suite_id": suite.suite_id,
            "name": suite.name,
            "display": suite.display,
            "status": suite.status,
            "note": suite.note,
            "post_quantum_public_length": suite.pq_public_length,
            "post_quantum_ciphertext_length": suite.pq_ciphertext_length,
        }
        for suite in SUITES.values()
    ]
