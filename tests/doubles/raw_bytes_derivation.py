# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Reproduces a defect on purpose: derives the polyseed mask from the bytes as typed.

This must never be used to derive a real key, and it is not used to derive one
here. It exists so that ``tests/test_seedformats.py`` can show the difference
between a passphrase normalised the way polyseed specifies (NFKD) and the same
passphrase taken byte for byte.

The defect it reproduces is cake_wallet#3722: an implementation that hashes the
passphrase as typed derives a different mask from the same passphrase whenever
the passphrase contains an accent or a compatibility character, because the
composed and decomposed forms of, say, "é" are different bytes. The phrase then
decrypts to a different secret with a *valid* checksum, so the wallet opens and
is simply not the user's wallet. Monero's binding normalises (``utf8_nfkd`` in
src/mnemonics/polyseed/polyseed.cpp); the reference library normalises
(``UTF8_DECOMPOSE`` in src/polyseed.c); this function does not, on purpose.

It is a test double in the sense the security model gives the word: it lives in
the test tree, it says in its first line what it is, and the build does not
package it.
"""

from __future__ import annotations

import hashlib

MASK_SALT = b"POLYSEED mask\x00\xff\xff"
KDF_ITERATIONS = 10000


def mask_without_normalisation(passphrase: str) -> bytes:
    """The wrong mask: PBKDF2 over the passphrase bytes exactly as given."""

    return hashlib.pbkdf2_hmac(
        "sha256", passphrase.encode("utf-8"), MASK_SALT, KDF_ITERATIONS, 32
    )
