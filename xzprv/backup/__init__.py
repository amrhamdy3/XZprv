# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Sealed backups: a wallet file or a backup, encrypted to a hybrid key.

The threat this answers, stated so the claim can be checked. A backup that
leaves the machine is a ciphertext somebody else may keep. If it opens with
X25519 alone, a machine running Shor's algorithm recovers the recipient key from
the public key the container itself carries, and reads the backup years later
without the owner ever learning it happened. Sealing to X25519 **and**
ML-KEM-768 removes that: the container opens only when both halves are broken.

What this does not answer, stated because it is what people assume it says:

* it is not a post-quantum wallet. Monero mainnet authorises spends with
  Ed25519 and rejects a post-quantum signature, so no wallet can spend with one
  today, and nothing here changes that;
* a file encrypted from a passphrase gains nothing here. That key is attacked by
  guessing the passphrase, and AES-256 keeps roughly 128 bits against Grover, so
  the post-quantum half has nothing to add on that path. The gain is specific to
  a backup sealed to a public key and stored where another party can copy it;
* it hides the file, not the fact of the file. The container's length reveals
  the plaintext length to within a byte, and nothing here hides when a backup
  was made.

The format is version 1 of the sealed container specified by the xzprv-pq
prototype's ``docs/vault.md``, byte for byte, so a container written by that
prototype before this code shipped opens here, and a container written here
opens there. That document is not part of this repository; ``docs/backup-format.md``
describes the same format in full, with the tests that hold it.

Two libraries are needed for the key agreement and the cipher: ``cryptography``
for X25519, HKDF-SHA256 and AES-256-GCM, and ``pqcrypto`` for ML-KEM-768. They
are an optional extra, because the rest of this build has no third-party
dependencies and must keep running without them::

    python3 -m pip install 'xzprv[backup]'

Without them this package still imports, still reads a container's header and
still reads and writes a key file; the operations that touch key material raise
``BackupUnavailable`` and say which packages are missing.
"""

from __future__ import annotations

from .container import (
    MAX_PAYLOAD,
    open_container,
    open_file,
    seal,
    seal_file,
)
from .errors import BackupError, BackupUnavailable
from .format import (
    FORMAT_NAME,
    FORMAT_VERSION,
    FORMATS,
    HEADER_LENGTH,
    KINDS,
    KIND_BACKUP,
    KIND_WALLET,
    NONCE_SIZE,
    TAG_SIZE,
    describe,
    fingerprint,
    overhead_bytes,
)
from .hybrid import (
    KemCiphertext,
    KemPublicKey,
    KemSecretKey,
    kem_decapsulate,
    kem_encapsulate,
    kem_generate,
    public_key_of,
)
from .keys import (
    PUBLIC_KEY_HEADER,
    SECRET_FILE_LENGTH,
    decode_secret_key,
    encode_secret_key,
    export_public_key,
    import_public_key,
)

__all__ = [
    "BackupError",
    "BackupUnavailable",
    "FORMATS",
    "FORMAT_NAME",
    "FORMAT_VERSION",
    "HEADER_LENGTH",
    "KINDS",
    "KIND_BACKUP",
    "KIND_WALLET",
    "KemCiphertext",
    "KemPublicKey",
    "KemSecretKey",
    "MAX_PAYLOAD",
    "NONCE_SIZE",
    "PUBLIC_KEY_HEADER",
    "SECRET_FILE_LENGTH",
    "TAG_SIZE",
    "decode_secret_key",
    "describe",
    "encode_secret_key",
    "export_public_key",
    "fingerprint",
    "import_public_key",
    "kem_decapsulate",
    "kem_encapsulate",
    "kem_generate",
    "public_key_of",
    "open_container",
    "open_file",
    "overhead_bytes",
    "seal",
    "seal_file",
]
