# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""X25519 with ML-KEM-768, combined into one 32-byte secret.

The rule a hybrid key agreement has to keep: the combined secret is at least as
strong as its stronger half, and a break of either half does not hand over the
whole secret on its own. So both shared secrets, both ciphertexts and both
public keys go into one transcript hash, which is the CFRG hybrid-KEM / X-Wing
shape and the construction section 3 of the xzprv-pq prototype's ``docs/spec.md``
fixes (not in this repository; ``docs/backup-format.md`` describes it here). The label
and the layout below are byte-for-byte the ones that specification defines, so a
container sealed by the prototype or by the Android build opens here.

What this does not do, stated because it is what people assume it says: it is
not a post-quantum wallet. Monero mainnet authorises spends with Ed25519 and
rejects a post-quantum signature, so nothing in this repository signs anything.
The gain here is narrow and real: a backup that leaves the machine is sealed to
a key whose classical half alone no longer opens it.

The two libraries are imported when a key operation is asked for, not when this
module is imported. A checkout without them can still read a container's header,
describe it, and read and write a key file; only the operations that touch key
material need them, and they say so by raising ``BackupUnavailable``.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from .errors import BackupUnavailable

KEM_LABEL = b"xzprv-pq-hybrid-kem-v1"

X25519_PUBLIC_LENGTH = 32
X25519_SECRET_LENGTH = 32
ML_KEM_768_PUBLIC_LENGTH = 1184
ML_KEM_768_SECRET_LENGTH = 2400
ML_KEM_768_CIPHERTEXT_LENGTH = 1088
SHARED_SECRET_LENGTH = 32
# FIPS 203 stores the public key inside a decapsulation key as
# dkPKE || ek || H(ek) || z, so the copy a key file carries beside the secret can
# be checked against the one inside it rather than trusted.
ML_KEM_768_EK_OFFSET = ML_KEM_768_SECRET_LENGTH - ML_KEM_768_PUBLIC_LENGTH - 64

INSTALL_HINT = "python3 -m pip install 'xzprv[backup]'"


def libraries():
    """The two packages the key agreement needs, or a refusal that names them."""

    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import x25519
        from pqcrypto.kem import ml_kem_768
    except ImportError as exc:  # pragma: no cover - exercised by the missing-dependency test
        raise BackupUnavailable(
            "the sealed backup needs two libraries that are not installed: "
            "cryptography (X25519) and pqcrypto (ML-KEM-768). Install them with: "
            f"{INSTALL_HINT}"
        ) from exc
    return x25519, serialization, ml_kem_768


@dataclass(frozen=True)
class KemPublicKey:
    classical: bytes
    post_quantum: bytes

    def __post_init__(self) -> None:
        if len(self.classical) != X25519_PUBLIC_LENGTH:
            raise ValueError(
                f"the X25519 public key must be {X25519_PUBLIC_LENGTH} bytes, "
                f"got {len(self.classical)}"
            )
        if len(self.post_quantum) != ML_KEM_768_PUBLIC_LENGTH:
            raise ValueError(
                f"the ML-KEM-768 public key must be {ML_KEM_768_PUBLIC_LENGTH} bytes, "
                f"got {len(self.post_quantum)}"
            )


@dataclass(frozen=True)
class KemSecretKey:
    # The two secrets never appear in a repr: a frozen dataclass prints every
    # field by default, so a traceback or a log line carrying one of these would
    # carry the key a backup is sealed to. The public half stays, because it is
    # public and it is what tells two keys apart in a message.
    classical: bytes = field(repr=False)
    post_quantum: bytes = field(repr=False)
    post_quantum_public: bytes

    def __post_init__(self) -> None:
        if len(self.classical) != X25519_SECRET_LENGTH:
            raise ValueError(
                f"the X25519 secret key must be {X25519_SECRET_LENGTH} bytes, "
                f"got {len(self.classical)}"
            )
        if len(self.post_quantum) != ML_KEM_768_SECRET_LENGTH:
            raise ValueError(
                f"the ML-KEM-768 secret key must be {ML_KEM_768_SECRET_LENGTH} bytes, "
                f"got {len(self.post_quantum)}"
            )
        if len(self.post_quantum_public) != ML_KEM_768_PUBLIC_LENGTH:
            raise ValueError(
                f"the ML-KEM-768 public key must be {ML_KEM_768_PUBLIC_LENGTH} bytes, "
                f"got {len(self.post_quantum_public)}"
            )
        # The stored public half is what the transcript uses, so a copy that is
        # not the one inside the secret key derives a secret that never matches
        # the sealer's. Nothing raises at that point: the container simply does
        # not open, and the reason given is the wrong key. Refusing the mismatch
        # here is what turns that into a refusal of the key file.
        stored = self.post_quantum[
            ML_KEM_768_EK_OFFSET : ML_KEM_768_EK_OFFSET + ML_KEM_768_PUBLIC_LENGTH
        ]
        if stored != self.post_quantum_public:
            raise ValueError(
                "the ML-KEM public key stored beside this secret key is not the one "
                "inside the ML-KEM secret key"
            )


@dataclass(frozen=True)
class KemCiphertext:
    classical: bytes
    post_quantum: bytes

    def __post_init__(self) -> None:
        if len(self.classical) != X25519_PUBLIC_LENGTH:
            raise ValueError(
                f"the X25519 half of a ciphertext must be {X25519_PUBLIC_LENGTH} bytes, "
                f"got {len(self.classical)}"
            )
        if len(self.post_quantum) != ML_KEM_768_CIPHERTEXT_LENGTH:
            raise ValueError(
                "the ML-KEM-768 half of a ciphertext must be "
                f"{ML_KEM_768_CIPHERTEXT_LENGTH} bytes, got {len(self.post_quantum)}"
            )


def _combine(*parts: bytes) -> bytes:
    digest = hashlib.sha256()
    digest.update(KEM_LABEL)
    for part in parts:
        digest.update(len(part).to_bytes(4, "big"))
        digest.update(part)
    return digest.digest()


def kem_generate() -> tuple[KemPublicKey, KemSecretKey]:
    """One X25519 keypair and one ML-KEM-768 keypair."""

    x25519, serialization, ml_kem_768 = libraries()
    classical_sk = x25519.X25519PrivateKey.generate()
    classical_pk = classical_sk.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
    )
    pq_pk, pq_sk = ml_kem_768.keygen()
    return (
        KemPublicKey(classical=classical_pk, post_quantum=bytes(pq_pk)),
        KemSecretKey(
            classical=classical_sk.private_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PrivateFormat.Raw,
                encryption_algorithm=serialization.NoEncryption(),
            ),
            post_quantum=bytes(pq_sk),
            post_quantum_public=bytes(pq_pk),
        ),
    )


def kem_encapsulate(public_key: KemPublicKey) -> tuple[KemCiphertext, bytes]:
    """Encapsulate to both halves and combine them into one 32-byte secret."""

    x25519, serialization, ml_kem_768 = libraries()
    ephemeral = x25519.X25519PrivateKey.generate()
    classical_ss = ephemeral.exchange(
        x25519.X25519PublicKey.from_public_bytes(public_key.classical)
    )
    classical_ct = ephemeral.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
    )
    pq_ct, pq_ss = ml_kem_768.encaps(public_key.post_quantum)
    ciphertext = KemCiphertext(classical=classical_ct, post_quantum=bytes(pq_ct))
    secret = _combine(
        classical_ss,
        bytes(pq_ss),
        ciphertext.classical,
        ciphertext.post_quantum,
        public_key.classical,
        public_key.post_quantum,
    )
    return ciphertext, secret


def public_key_of(secret_key: KemSecretKey) -> KemPublicKey:
    """The public key that belongs to this secret key.

    The X25519 half is derived from the X25519 secret; the ML-KEM half is the
    public key the secret key carries, which is why the key file stores it. The
    constructor has already refused a stored copy that is not the one inside the
    ML-KEM secret key, so what this returns is the key's own public key.
    """

    x25519, serialization, _ = libraries()
    private = x25519.X25519PrivateKey.from_private_bytes(secret_key.classical)
    classical = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
    )
    return KemPublicKey(classical=classical, post_quantum=secret_key.post_quantum_public)


def kem_decapsulate(secret_key: KemSecretKey, ciphertext: KemCiphertext) -> bytes:
    """Recover the same combined secret.

    ML-KEM rejects implicitly: a tampered post-quantum half decapsulates to a
    different secret rather than raising. That is why the caller never treats
    this output as success on its own; the container's AEAD tag is what decides,
    and it fails closed.
    """

    x25519, serialization, ml_kem_768 = libraries()
    classical_sk = x25519.X25519PrivateKey.from_private_bytes(secret_key.classical)
    classical_ss = classical_sk.exchange(
        x25519.X25519PublicKey.from_public_bytes(ciphertext.classical)
    )
    pq_ss = ml_kem_768.decaps(secret_key.post_quantum, ciphertext.post_quantum)
    classical_pk = classical_sk.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
    )
    return _combine(
        classical_ss,
        bytes(pq_ss),
        ciphertext.classical,
        ciphertext.post_quantum,
        classical_pk,
        secret_key.post_quantum_public,
    )
