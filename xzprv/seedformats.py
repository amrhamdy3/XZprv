# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""What a seed phrase is, what it carries, and what it cannot tell you.

A Monero wallet can be restored from two formats today:

* a **legacy 25-word** Electrum-style mnemonic. It carries one thing: the key the
  wallet is derived from. The restore height and the passphrase that offsets the
  key are separate facts the user has to supply, and nothing in the phrase says
  whether one was used.
* a **polyseed 16-word** phrase. It carries a 150-bit secret, five feature bits
  and a wallet birthday, in 2048-word base with a BCH checksum, so the phrase
  knows when the wallet was made and whether it was encrypted with a passphrase.

This module reads those formats. It validates a phrase, reports the metadata a
phrase carries (kind, birthday, feature bits, whether it is encrypted) and says
whether a passphrase changes the secret behind it. It derives **no wallet key**,
encodes nothing a wallet could spend from, and never returns the secret itself:
the only thing it will tell you about a secret is a one-way fingerprint, enough
to compare two decodes and useless for a restore.

That limit is the point. A polyseed encrypted with a passphrase re-checksums
itself when it is decrypted, so a *wrong* passphrase produces a phrase that
still validates and a secret that is simply different. The format cannot tell
you that you typed it wrong. Only a comparison against the chain can.

Grounding, read 18 December 2026 rather than recalled:

* tevador/polyseed: ``include/polyseed.h`` (word count, coin flags, status
  codes), ``src/polyseed.c`` (word packing, crypt), ``src/gf.c`` (the BCH
  checksum over GF(2048)), ``src/storage.h`` (secret size, clear mask),
  ``src/birthday.h`` (epoch and step), ``src/lang_en.c`` (the wordlist).
* monero-project/monero master, ``src/mnemonics/polyseed/polyseed.cpp``: the
  restore strategy for a passphrase (decrypt when the encrypted bit is set,
  offset the key when it is not), and the birthday, which is why a polyseed
  restore does not ask for a height.
* monero-project/monero master, ``src/wallet/wallet2.cpp`` around
  ``generate_from_json``: a polyseed is detected from the phrase itself, its
  passphrase arrives in the same field a legacy seed offset uses, and the
  restore height is taken from the birthday rather than from the user.
"""

from __future__ import annotations

import hashlib
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .errors import XzprvError

LEGACY_WORDS = 25
POLYSEED_WORDS = 16
LEGACY_KIND = "legacy-25"
POLYSEED_KIND = "polyseed-16"
SEED_KINDS = (LEGACY_KIND, POLYSEED_KIND)

# polyseed format constants, from src/storage.h, src/gf.h and src/birthday.h.
_WORD_BITS = 11
_SECRET_BITS = 150
_SECRET_SIZE = 19  # ceil(150 / 8)
_SECRET_CLEAR_MASK = 0x3F  # the last byte carries 6 bits, the top 2 stay zero
_FEATURE_BITS = 5
_DATE_BITS = 10
_DATE_MASK = (1 << _DATE_BITS) - 1
_ENCRYPTED_BIT = 1 << 4
_USER_FEATURE_MASK = 0b111
_RESERVED_KDF_BIT = 1 << 3
_MUL2_TABLE = (5, 7, 1, 3, 13, 15, 9, 11)
_KDF_ITERATIONS = 10000
# 16 bytes, not 15: upstream is uint8_t salt[16] = "POLYSEED mask" with
# salt[14] = salt[15] = 0xff, so byte 13 is the string's NUL and it is
# part of what PBKDF2 is given (src/polyseed.c, polyseed_crypt).
_MASK_SALT = b"POLYSEED mask\x00\xff\xff"
_BIRTHDAY_EPOCH = 1635768000  # 1 Nov 2021 12:00 UTC
_BIRTHDAY_STEP = 2629746  # 1/12 of the mean Gregorian year, in seconds
_PREFIX_CHARS = 4
POLYSEED_COIN_MONERO = 0
POLYSEED_COIN_NAMES = {0: "monero", 1: "aeon", 2: "wownero", 3: "beldex"}

_WORDLIST_PATH = Path(__file__).with_name("data") / "polyseed-english.txt"


class SeedFormatError(XzprvError):
    """A phrase could not be read as a seed. Never carries seed material."""


class NotASeed(SeedFormatError):
    """The text is not a seed of any format this build knows."""


class PolyseedWordError(SeedFormatError):
    """A word in a polyseed phrase is not in the list, or is ambiguous."""


class PolyseedChecksumError(SeedFormatError):
    """The phrase fails its own checksum: it is not a valid polyseed."""


class PolyseedFeatureError(SeedFormatError):
    """The phrase asks for a feature this build does not implement."""


class PolyseedPassphraseRequired(SeedFormatError):
    """The phrase is encrypted and no passphrase was given."""


class PolyseedPassphraseNotNeeded(SeedFormatError):
    """A passphrase was given for a phrase that is not encrypted."""


@dataclass(frozen=True)
class PolyseedInfo:
    """What a polyseed phrase says about itself, and nothing more."""

    words: int
    birthday_index: int
    birthday_month: str
    features: int
    encrypted: bool
    user_features: int
    secret_fingerprint: str
    passphrase_applied: bool

    @property
    def needs_the_chain(self) -> bool:
        """True when the phrase alone cannot prove which wallet it is.

        Always true for a phrase that took a passphrase: decryption re-checksums
        the phrase, so a wrong passphrase is indistinguishable here.
        """

        return self.passphrase_applied


@dataclass(frozen=True)
class SeedReading:
    """The answer to "what did the user hand us?"."""

    kind: str
    words: int
    polyseed: PolyseedInfo | None = None


def _load_words() -> tuple[str, ...]:
    lines = _WORDLIST_PATH.read_text(encoding="utf-8").splitlines()
    words = tuple(line.strip() for line in lines if line.strip() and not line.startswith("#"))
    if len(words) != 1 << _WORD_BITS:
        raise SeedFormatError(
            f"the polyseed wordlist has {len(words)} words; the format needs {1 << _WORD_BITS}"
        )
    return words


WORDS = _load_words()


def normalise(text: str) -> str:
    """One space between words, no leading or trailing whitespace."""

    return " ".join((text or "").split())


def word_count(text: str) -> int:
    return len(normalise(text).split())


def classify(text: str) -> str:
    """The seed format of this text, or a refusal that never quotes it."""

    count = word_count(text)
    if count == LEGACY_WORDS:
        return LEGACY_KIND
    if count == POLYSEED_WORDS:
        return POLYSEED_KIND
    raise NotASeed(
        f"this is {count} words. A legacy Monero seed is {LEGACY_WORDS} and a polyseed is "
        f"{POLYSEED_WORDS}; nothing here can restore {count} words, and nothing was restored."
    )


def normalise_passphrase(passphrase: str) -> str:
    """The passphrase as the format uses it: NFKD, exactly as polyseed does.

    polyseed runs the passphrase through Unicode compatibility decomposition
    before deriving the mask (``UTF8_DECOMPOSE`` in ``polyseed_crypt``), and
    Monero's binding injects utf8proc for it. An implementation that skips this
    step derives a different mask for the same typed passphrase whenever the
    passphrase has an accent or a compatibility character, which is the
    cake_wallet#3722 defect: the same phrase and the same passphrase restore a
    different wallet in one app and the right one in another.
    """

    return unicodedata.normalize("NFKD", passphrase)


def passphrase_mask(passphrase: str) -> bytes:
    """The 32-byte mask polyseed XORs into the secret for this passphrase."""

    normalised = normalise_passphrase(passphrase)
    return hashlib.pbkdf2_hmac(
        "sha256", normalised.encode("utf-8"), _MASK_SALT, _KDF_ITERATIONS, 32
    )


def _mul2(value: int) -> int:
    """Multiply by x in GF(2048), the field the checksum lives in."""

    if value < 1024:
        return 2 * value
    return _MUL2_TABLE[value % 8] + 16 * ((value - 1024) // 8)


def _poly_eval(coeffs: list[int]) -> int:
    """Evaluate the phrase polynomial at x = 2 by Horner's method."""

    result = coeffs[-1]
    for coeff in reversed(coeffs[:-1]):
        result = _mul2(result) ^ coeff
    return result


def _word_index(word: str) -> int:
    """The 11-bit value a word carries.

    polyseed accepts any unambiguous prefix of four characters or more, so a
    phrase copied by hand can be restored from its first four letters.
    """

    candidate = word.strip().lower()
    if not candidate:
        raise PolyseedWordError("a polyseed phrase cannot contain an empty word")
    matches = [
        index
        for index, listed in enumerate(WORDS)
        if listed == candidate or (len(candidate) >= _PREFIX_CHARS and listed.startswith(candidate))
    ]
    if not matches:
        raise PolyseedWordError(
            f"word {WORDS.index(candidate) + 1 if candidate in WORDS else '?'} is not in the polyseed "
            "list and is not a prefix of a word in it; nothing was restored"
        )
    if len(matches) > 1:
        raise PolyseedWordError(
            f"a word beginning {candidate[:4]!r} matches {len(matches)} words in the list; "
            "spell it out; nothing was restored"
        )
    return matches[0]


def _decode_words(text: str) -> list[int]:
    words = normalise(text).split()
    if len(words) != POLYSEED_WORDS:
        raise NotASeed(f"a polyseed is {POLYSEED_WORDS} words, not {len(words)}")
    return [_word_index(word) for word in words]


def _bits_to_int(bits: list[int]) -> int:
    value = 0
    for bit in bits:
        value = (value << 1) | bit
    return value


def _secret_from_coeffs(coeffs: list[int]) -> bytes:
    """Rebuild the 150-bit secret from the 15 data words."""

    bits: list[int] = []
    for coeff in coeffs[1:]:
        payload = coeff >> 1
        for shift in range(9, -1, -1):
            bits.append((payload >> shift) & 1)
    if len(bits) != _SECRET_BITS:
        raise SeedFormatError(f"a polyseed carries {len(bits)} secret bits, not {_SECRET_BITS}")
    # The first 18 bytes are full; the nineteenth carries the last six bits in
    # its low positions and the two high bits are cleared (src/storage.h).
    head = _bits_to_int(bits[: (_SECRET_SIZE - 1) * 8]).to_bytes(_SECRET_SIZE - 1, "big")
    tail = _bits_to_int(bits[(_SECRET_SIZE - 1) * 8 :]).to_bytes(1, "big")
    return head + bytes([tail[0] & _SECRET_CLEAR_MASK])


def _extra_from_coeffs(coeffs: list[int]) -> int:
    """Rebuild the 15 extra bits: five feature bits then ten birthday bits."""

    return _bits_to_int([coeff & 1 for coeff in coeffs[1:]])


def _coeffs_from_secret(secret: bytes, extra: int) -> list[int]:
    """The inverse of :func:`_secret_from_coeffs` and :func:`_extra_from_coeffs`."""

    if len(secret) != _SECRET_SIZE:
        raise SeedFormatError(f"a polyseed secret is {_SECRET_SIZE} bytes, not {len(secret)}")
    bits = [
        (byte >> shift) & 1
        for byte in secret[: _SECRET_SIZE - 1]
        for shift in range(7, -1, -1)
    ]
    bits += [(secret[-1] >> shift) & 1 for shift in range(5, -1, -1)]
    coeffs = [0]
    for index in range(POLYSEED_WORDS - 1):
        payload = _bits_to_int(bits[index * 10 : index * 10 + 10])
        extra_bit = (extra >> (14 - index)) & 1
        coeffs.append((payload << 1) | extra_bit)
    return coeffs


def _birthday_month(index: int) -> str:
    moment = datetime.fromtimestamp(_BIRTHDAY_EPOCH, tz=timezone.utc) + timedelta(
        seconds=index * _BIRTHDAY_STEP
    )
    return moment.strftime("%Y-%m")


def fingerprint(secret: bytes) -> str:
    """A one-way name for a secret, so two decodes can be compared safely."""

    return hashlib.sha256(b"xzprv seed fingerprint" + secret).hexdigest()[:16]


def read_polyseed(text: str, passphrase: str | None = None) -> PolyseedInfo:
    """Read a polyseed phrase and report what it carries.

    With no passphrase an encrypted phrase is refused: it cannot be read without
    one, and pretending otherwise would be the silent wrong wallet this module
    exists to prevent. With a passphrase the phrase is decrypted exactly as
    ``polyseed_crypt`` does it, which means a wrong passphrase is *not* detected
    here; ``needs_the_chain`` says so on the result.
    """

    coeffs = _decode_words(text)
    coeffs[1] ^= POLYSEED_COIN_MONERO
    if _poly_eval(coeffs) != 0:
        raise PolyseedChecksumError(
            "this phrase fails its own checksum, so it is not a valid polyseed: one word is wrong, "
            "or it was written for another coin. Nothing was restored."
        )
    extra = _extra_from_coeffs(coeffs)
    features = extra >> _DATE_BITS
    birthday_index = extra & _DATE_MASK

    if features & (_USER_FEATURE_MASK | _RESERVED_KDF_BIT):
        raise PolyseedFeatureError(
            f"this phrase sets feature bits 0x{features:02x}, which this build does not implement. "
            "Restoring it anyway could derive a different wallet, so nothing was restored."
        )

    encrypted = bool(features & _ENCRYPTED_BIT)
    secret = _secret_from_coeffs(coeffs)
    applied = False
    if encrypted:
        if not passphrase:
            raise PolyseedPassphraseRequired(
                "this polyseed is encrypted with a passphrase. It cannot be read without one, and a "
                "wrong one produces a valid-looking phrase for a different wallet. Nothing was restored."
            )
        mask = passphrase_mask(passphrase)
        secret = bytes(a ^ b for a, b in zip(secret, mask))
        secret = secret[:-1] + bytes([secret[-1] & _SECRET_CLEAR_MASK])
        features ^= _ENCRYPTED_BIT
        applied = True
    elif passphrase:
        raise PolyseedPassphraseNotNeeded(
            "this polyseed is not encrypted, so a passphrase is not a decryption key for it. Monero "
            "treats a passphrase on an unencrypted polyseed as a seed offset instead, which is a "
            "different operation with a different result. Nothing was restored."
        )

    return PolyseedInfo(
        words=POLYSEED_WORDS,
        birthday_index=birthday_index,
        birthday_month=_birthday_month(birthday_index),
        features=features,
        encrypted=encrypted,
        user_features=features & _USER_FEATURE_MASK,
        secret_fingerprint=fingerprint(secret),
        passphrase_applied=applied,
    )


def read(text: str, passphrase: str | None = None) -> SeedReading:
    """What the user handed us: which format, how many words, what it carries."""

    kind = classify(text)
    if kind == LEGACY_KIND:
        # A legacy passphrase is a seed offset: it is applied by the engine to the
        # key it derives and changes nothing about the phrase itself, so the
        # reading is the same whether one was given or not. Nothing in the phrase
        # records that an offset was used, so the only way to tell a right offset
        # from a wrong one is the chain.
        return SeedReading(kind=kind, words=LEGACY_WORDS)
    return SeedReading(kind=kind, words=POLYSEED_WORDS, polyseed=read_polyseed(text, passphrase))


def describe(reading: SeedReading) -> tuple[str, ...]:
    """Lines a person can read, saying what was recognised and what it proves."""

    if reading.kind == LEGACY_KIND:
        return (
            f"a legacy seed: {reading.words} words",
            "  the phrase carries the wallet key and nothing else: no birthday, no record of a",
            "  passphrase or a seed offset. The restore height and any passphrase have to come",
            "  from the person restoring, and the phrase cannot confirm either one",
        )
    info = reading.polyseed
    assert info is not None
    lines = [
        f"a polyseed: {reading.words} words",
        f"  birthday index {info.birthday_index} ({info.birthday_month}), which is the month the "
        "wallet was made",
        f"  features 0x{info.features:02x}, encrypted {'yes' if info.encrypted else 'no'}, "
        f"secret fingerprint {info.secret_fingerprint}",
    ]
    if info.passphrase_applied:
        lines.append(
            "  a passphrase was applied. The phrase re-checksums itself when decrypted, so a wrong "
            "passphrase produces a phrase that still validates: only a comparison against the chain "
            "can tell you whether this is your wallet"
        )
    else:
        lines.append(
            "  no passphrase was applied, so this is the secret the phrase carries as written"
        )
    return tuple(lines)
