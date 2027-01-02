#!/usr/bin/env python3
# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Decode a 16-word polyseed phrase into Monero keys and an address.

This is XZprv's own polyseed decoder. It is written from the polyseed format
documents and the reference implementation, and it derives the wallet keys here
rather than asking a wallet engine for them, so the restore matrix can compare an
engine's restore against something that is not the engine. It is not an
independent audit of polyseed: it is one more implementation, ours, and the
matrix's proof is only as good as the day its outputs and the engine's agree.

What it does, in the order the format defines:

  words -> 16 coefficients over GF(2048)
        -> checksum (Horner at x = 2, with the coin flag XORed into the second
           coefficient first, so a phrase from another coin fails)
        -> 150-bit secret, 5 feature bits, 10 birthday bits
        -> optional passphrase: the polyseed "encrypted" feature bit means the
           passphrase is the decryption key, and the secret is XORed with
           PBKDF2-HMAC-SHA256 of it; on a *plain* seed a passphrase is Monero's
           non-standard offset instead, and the spend key has
           cn_slow_hash(passphrase) subtracted from it as a scalar
        -> 32-byte key: PBKDF2-HMAC-SHA256 over the secret, salted with the coin,
           the birthday and the features
        -> spend key = sc_reduce32(key), view key = sc_reduce32(keccak256(spend))
        -> address = base58(network byte, spend public key, view public key,
           first four bytes of keccak256 of those)

Standard library only, on purpose: keccak-256 and the ed25519 base point are
implemented here instead of pulled in, so the decoder has no dependency the
package or the release gate has to install and nothing to go stale. Its vectors
are the reference implementation's own, and its primitives are checked against
Monero's published ones; ``tests/test_polyseed_decoder.py`` holds both.

    python3 scripts/polyseed_decode.py \
        --phrase "raven tail swear infant grief assist regular lamp duck valid
                  someone little harsh puppy airport language" --json

Exit 0 with the keys and the address; exit 2 with an "error" field when the
phrase is not a polyseed, so a caller never reads a half-decoded phrase.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import unicodedata
from pathlib import Path

# --- the format's constants, each from the reference implementation ----------
#
# tevador/polyseed, src/gf.h (GF_BITS, POLY_NUM_CHECK_DIGITS), src/storage.h
# (SECRET_BITS, SECRET_SIZE, CLEAR_BITS), src/features.h (FEATURE_BITS,
# ENCRYPTED_MASK, USER_FEATURES_MASK), src/birthday.h (EPOCH, TIME_STEP,
# DATE_BITS) and src/polyseed.c (KDF_NUM_ITERATIONS, both PBKDF2 salts).

NUM_WORDS = 16
WORD_BITS = 11
GF_SIZE = 1 << WORD_BITS
GF_MASK = GF_SIZE - 1
NUM_CHECK_DIGITS = 1
DATA_WORDS = NUM_WORDS - NUM_CHECK_DIGITS
# gf_elem_mul2 uses this table for x >= 1024: multiplication by x in GF(2^11)
# modulo x^11 + x^2 + 1, the field polyseed's checksum is defined over.
MUL2_TABLE = (5, 7, 1, 3, 13, 15, 9, 11)

SECRET_BITS = 150
SECRET_SIZE = 19  # ceil(150 / 8)
CLEAR_MASK = 0x3F  # the top two bits of the 19th byte are not part of the secret
SECRET_BUFFER_SIZE = 32  # the secret is zero-padded to this for the KDF

FEATURE_BITS = 5
DATE_BITS = 10
DATE_MASK = (1 << DATE_BITS) - 1
ENCRYPTED_MASK = 1 << 4  # the "encrypted with a passphrase" feature bit
USER_FEATURES_MASK = 0x07
RESERVED_FEATURES = (1 << FEATURE_BITS) - 1 ^ ENCRYPTED_MASK

EPOCH = 1635768000  # 1 November 2021 12:00 UTC
TIME_STEP = 2629746  # 1/12 of the mean Gregorian year, in seconds

KDF_ITERATIONS = 10000
KEY_SALT_PREFIX = b"POLYSEED key\x00\xff\xff\xff"  # 16 bytes: 12 chars, NUL, 3 * 0xff
MASK_SALT = b"POLYSEED mask\x00\xff\xff"  # 16 bytes: 13 chars, NUL, 2 * 0xff

COINS = {"monero": 0, "aeon": 1, "wownero": 2, "beldex": 3}
# Monero's address network bytes. mainnet is what the matrix's fakechain uses.
NETWORK_PREFIX = {"mainnet": 18, "stagenet": 24, "testnet": 53}

WORDLIST_PATH = Path(__file__).resolve().parent.parent / "xzprv" / "data" / "polyseed-english.txt"


class PolyseedError(Exception):
    """A phrase that is not a polyseed, with the reason the format gives."""


class WordCountError(PolyseedError):
    pass


class WordError(PolyseedError):
    pass


class ChecksumError(PolyseedError):
    pass


class PassphraseRequired(PolyseedError):
    pass


class PassphraseNotNeeded(PolyseedError):
    """Kept for callers that catch it; the decoder no longer raises it.

    A plain polyseed phrase with a passphrase used to be refused here, because
    the offset needs cn_slow_hash. scripts/cn_slow_hash.py is in this tree now,
    so derive_address applies the offset instead.
    """

    pass


def load_wordlist(path: Path = WORDLIST_PATH) -> list[str]:
    """The 2048 words, in the order the format indexes them.

    The file ships with the package (``xzprv/data/polyseed-english.txt``) and
    carries its own header, so comment lines are skipped rather than counted.
    """
    words = [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if len(words) != GF_SIZE:
        raise PolyseedError(f"the polyseed wordlist has {len(words)} words; the format needs {GF_SIZE}")
    if len(set(words)) != len(words):
        raise PolyseedError("the polyseed wordlist repeats a word, so an index is ambiguous")
    return words


# --- the checksum: a polynomial over GF(2^11) -------------------------------


def _mul2(value: int) -> int:
    if value < 1024:
        return 2 * value
    return MUL2_TABLE[value % 8] + 16 * ((value - 1024) // 8)


def poly_eval(coeffs: list[int]) -> int:
    """Evaluate the polynomial at x = 2, highest coefficient first (Horner)."""
    result = coeffs[-1]
    for coeff in reversed(coeffs[:-1]):
        result = _mul2(result) ^ coeff
    return result


def poly_encode(coeffs: list[int]) -> list[int]:
    """Return the coefficients with the checksum written into the first one."""
    out = list(coeffs)
    out[0] = 0
    out[0] = poly_eval(out)
    return out


# --- data <-> coefficients -------------------------------------------------


def seed_to_coeffs(secret: bytes, birthday: int, features: int) -> list[int]:
    """Pack a secret, a birthday and feature bits into 16 coefficients.

    Word 1 holds the checksum, words 2-6 hold ten secret bits each plus one
    feature bit, words 7-16 hold ten secret bits each plus one birthday bit.
    The extra bits are read most significant first, so word 2 carries the top
    feature bit.
    """
    if len(secret) != SECRET_SIZE:
        raise PolyseedError(f"a polyseed secret is {SECRET_SIZE} bytes, not {len(secret)}")
    # The 150 secret bits are a bit stream packed big-endian into the 19 bytes:
    # the first byte holds the highest eight, and the last byte carries the lowest
    # six in its low bits, so the two unused bits are the top two of the last byte
    # (storage.h: SECRET_BITS, CLEAR_BITS, CLEAR_MASK).
    if secret[-1] & 0xC0:
        raise PolyseedError("the secret has bits set above the 150 the format carries")
    secret_int = (int.from_bytes(secret[:SECRET_SIZE - 1], "big") << 6) | (secret[-1] & CLEAR_MASK)
    if not 0 <= birthday <= DATE_MASK:
        raise PolyseedError(f"a polyseed birthday is 10 bits; {birthday} does not fit")
    if not 0 <= features <= (1 << FEATURE_BITS) - 1:
        raise PolyseedError(f"a polyseed carries 5 feature bits; {features} does not fit")
    extra = (features << DATE_BITS) | birthday
    coeffs = [0] * NUM_WORDS
    for i in range(DATA_WORDS):
        secret_part = (secret_int >> (SECRET_BITS - 10 * (i + 1))) & 0x3FF
        extra_bit = (extra >> (FEATURE_BITS + DATE_BITS - 1 - i)) & 1
        coeffs[NUM_CHECK_DIGITS + i] = (secret_part << 1) | extra_bit
    return coeffs


def coeffs_to_seed(coeffs: list[int]) -> tuple[bytes, int, int]:
    """Unpack 16 coefficients into (secret, birthday, features)."""
    secret_int = 0
    extra = 0
    for coeff in coeffs[NUM_CHECK_DIGITS:]:
        extra = (extra << 1) | (coeff & 1)
        secret_int = (secret_int << 10) | (coeff >> 1)
    secret = (secret_int >> 6).to_bytes(SECRET_SIZE - 1, "big") + bytes([secret_int & CLEAR_MASK])
    birthday = extra & DATE_MASK
    features = extra >> DATE_BITS
    return secret, birthday, features


def coeffs_from_words(phrase: str, words: list[str], coin: str = "monero") -> list[int]:
    """Turn the phrase into coefficients, applying the coin flag.

    The coin is XORed into the second coefficient before the checksum is
    checked, which is how the format keeps one coin's phrases from restoring in
    another. A word may be given in full, or as a prefix of at least four
    characters that matches exactly one word, as the reference implementation
    accepts.
    """
    if coin not in COINS:
        raise PolyseedError(f"unknown coin {coin!r}; known: {', '.join(sorted(COINS))}")
    tokens = [token for token in phrase.split(" ") if token]
    if len(tokens) != NUM_WORDS:
        raise WordCountError(
            f"a polyseed is {NUM_WORDS} words; this phrase is {len(tokens)}"
        )
    index_of = {word: i for i, word in enumerate(words)}
    coeffs: list[int] = []
    for position, token in enumerate(tokens, start=1):
        index = index_of.get(token)
        if index is None:
            if len(token) < 4:
                raise WordError(f"word {position} ({token!r}) is not in the wordlist")
            matches = [i for i, word in enumerate(words) if word.startswith(token)]
            if not matches:
                raise WordError(f"word {position} ({token!r}) is not the start of any wordlist word")
            if len(matches) > 1:
                raise WordError(f"word {position} ({token!r}) is the start of {len(matches)} wordlist words")
            index = matches[0]
        coeffs.append(index)
    coeffs[NUM_CHECK_DIGITS] ^= COINS[coin]
    if poly_eval(coeffs) != 0:
        raise ChecksumError(
            "the phrase fails its own checksum: it is not a polyseed for "
            f"{coin} (a word may be wrong, or it may belong to another coin)"
        )
    return coeffs


# --- the passphrase --------------------------------------------------------


def _nfkd(text: str) -> bytes:
    """The passphrase as polyseed uses it: compatibility decomposition first."""
    return unicodedata.normalize("NFKD", text).encode("utf-8")


def decryption_mask(passphrase: str) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", _nfkd(passphrase), MASK_SALT, KDF_ITERATIONS, 32)


def crypt(secret: bytes, features: int, passphrase: str) -> tuple[bytes, int]:
    """XOR the secret with the passphrase mask, and flip the encrypted bit.

    The reference does the same operation for encrypting and decrypting
    (``polyseed_crypt``), so this function is both.
    """
    mask = decryption_mask(passphrase)
    out = bytearray(secret)
    for i in range(SECRET_SIZE):
        out[i] ^= mask[i]
    out[SECRET_SIZE - 1] &= CLEAR_MASK
    return bytes(out), features ^ ENCRYPTED_MASK


# --- the key and the address ----------------------------------------------


def keygen(secret: bytes, birthday: int, features: int, coin: str = "monero", key_size: int = 32) -> bytes:
    """The 32-byte polyseed key: PBKDF2 over the secret, domain-separated.

    The salt is ``POLYSEED key`` + NUL + 3 * 0xff, then the coin, the birthday
    and the features, each as four little-endian bytes (``polyseed_keygen``).
    """
    # 32 bytes: the 16-byte prefix, then the coin, the birthday and the features
    # as four little-endian bytes each, then four zero bytes (the reference
    # declares uint8_t salt[32] and fills only the first 28).
    salt = bytearray(KEY_SALT_PREFIX)
    salt += COINS[coin].to_bytes(4, "little")
    salt += birthday.to_bytes(4, "little")
    salt += features.to_bytes(4, "little")
    salt += bytes(4)
    password = bytes(secret) + bytes(SECRET_BUFFER_SIZE - len(secret))
    return hashlib.pbkdf2_hmac("sha256", password, bytes(salt), KDF_ITERATIONS, key_size)


# Keccak-256, the hash Monero uses, which is not SHA3-256: the padding differs.
_KECCAK_RC = (
    0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000,
    0x000000000000808B, 0x0000000080000001, 0x8000000080008081, 0x8000000000008009,
    0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
    0x000000008000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003,
    0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
    0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008,
)
_KECCAK_ROT = (
    (0, 36, 3, 41, 18),
    (1, 44, 10, 45, 2),
    (62, 6, 43, 15, 61),
    (28, 55, 25, 21, 56),
    (27, 20, 39, 8, 14),
)
_MASK64 = (1 << 64) - 1


def _rotl(value: int, shift: int) -> int:
    return ((value << shift) | (value >> (64 - shift))) & _MASK64 if shift else value


def _keccak_f1600(lanes: list[int]) -> None:
    for rc in _KECCAK_RC:
        c = [lanes[x] ^ lanes[x + 5] ^ lanes[x + 10] ^ lanes[x + 15] ^ lanes[x + 20] for x in range(5)]
        d = [c[(x - 1) % 5] ^ _rotl(c[(x + 1) % 5], 1) for x in range(5)]
        for x in range(5):
            for y in range(5):
                lanes[x + 5 * y] ^= d[x]
        b = [0] * 25
        for x in range(5):
            for y in range(5):
                b[y + 5 * ((2 * x + 3 * y) % 5)] = _rotl(lanes[x + 5 * y], _KECCAK_ROT[x][y])
        for x in range(5):
            for y in range(5):
                lanes[x + 5 * y] = b[x + 5 * y] ^ ((~b[(x + 1) % 5 + 5 * y]) & b[(x + 2) % 5 + 5 * y])
        lanes[0] ^= rc


def keccak256(data: bytes) -> bytes:
    """Keccak-256 (the pre-NIST padding, 0x01, rate 136)."""
    rate = 136
    padded = bytearray(data)
    padded.append(0x01)
    while len(padded) % rate:
        padded.append(0x00)
    padded[-1] ^= 0x80
    lanes = [0] * 25
    for offset in range(0, len(padded), rate):
        block = padded[offset:offset + rate]
        for i in range(rate // 8):
            lanes[i] ^= int.from_bytes(block[8 * i:8 * i + 8], "little")
        _keccak_f1600(lanes)
    out = b"".join(lanes[i].to_bytes(8, "little") for i in range(4))
    return out[:32]


# The ed25519 curve, from the RFC 8032 reference code.
_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = -121665 * pow(121666, _P - 2, _P) % _P
_I = pow(2, (_P - 1) // 4, _P)


def _recover_x(y: int) -> int:
    xx = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P)
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P != 0:
        x = (x * _I) % _P
    if x % 2 != 0:
        x = _P - x
    return x


_BY = 4 * pow(5, _P - 2, _P) % _P
_B = (_recover_x(_BY), _BY)


def _edwards_add(p: tuple[int, int], q: tuple[int, int]) -> tuple[int, int]:
    x1, y1 = p
    x2, y2 = q
    denom = _D * x1 * x2 * y1 * y2
    x3 = (x1 * y2 + x2 * y1) * pow(1 + denom, _P - 2, _P)
    y3 = (y1 * y2 + x1 * x2) * pow(1 - denom, _P - 2, _P)
    return x3 % _P, y3 % _P


def _scalarmult_base(scalar: int) -> tuple[int, int]:
    result = (0, 1)
    addend = _B
    while scalar:
        if scalar & 1:
            result = _edwards_add(result, addend)
        addend = _edwards_add(addend, addend)
        scalar >>= 1
    return result


def _encode_point(point: tuple[int, int]) -> bytes:
    x, y = point
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def sc_reduce32(value: bytes) -> bytes:
    """Reduce a 32-byte little-endian integer modulo the ed25519 group order."""
    return (int.from_bytes(value, "little") % _L).to_bytes(32, "little")


def sc_sub(a: bytes, b: bytes) -> bytes:
    """a - b modulo the ed25519 group order, on 32-byte little-endian scalars."""
    return ((int.from_bytes(a, "little") - int.from_bytes(b, "little")) % _L).to_bytes(32, "little")


def public_key(secret: bytes) -> bytes:
    return _encode_point(_scalarmult_base(int.from_bytes(secret, "little")))


_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
_B58_BLOCK_CHARS = (0, 2, 3, 5, 6, 7, 9, 10, 11)


def base58_encode(data: bytes) -> str:
    """Monero's base58: eight-byte blocks, eleven characters each."""
    out: list[str] = []
    for offset in range(0, len(data), 8):
        block = data[offset:offset + 8]
        size = len(block)
        value = int.from_bytes(block, "big")
        chars = 11 if size == 8 else _B58_BLOCK_CHARS[size]
        digits = ["1"] * chars
        for i in range(chars - 1, -1, -1):
            digits[i] = _B58[value % 58]
            value //= 58
        if size == 8 and value:
            raise PolyseedError("an eight-byte block overflowed eleven base58 characters")
        out.append("".join(digits))
    return "".join(out)


def address_from_keys(spend_public: bytes, view_public: bytes, network: str = "mainnet") -> str:
    if network not in NETWORK_PREFIX:
        raise PolyseedError(f"unknown network {network!r}; known: {', '.join(sorted(NETWORK_PREFIX))}")
    payload = bytes([NETWORK_PREFIX[network]]) + spend_public + view_public
    return base58_encode(payload + keccak256(payload)[:4])


def cn_slow_hash(passphrase: bytes) -> bytes:
    """Monero's CryptoNight v0 hash, from the script beside this one.

    scripts/cn_slow_hash.py is this tree's own implementation, held to Monero's
    published vectors by tests/test_cn_slow_hash.py. It is imported lazily
    because only the plain-seed-with-a-passphrase path needs it, and loading it
    builds the AES and Groestl tables.
    """
    try:
        from cn_slow_hash import cn_slow_hash as _hash
    except ImportError:  # loaded by path, as the tests do
        import importlib.util
        from pathlib import Path

        path = Path(__file__).resolve().with_name("cn_slow_hash.py")
        spec = importlib.util.spec_from_file_location("cn_slow_hash", path)
        if spec is None or spec.loader is None:
            raise PolyseedError(f"cannot load {path}, which the passphrase offset needs") from None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _hash = module.cn_slow_hash
    return _hash(passphrase)


def derive_address(phrase: str, passphrase: str | None = None, coin: str = "monero", network: str = "mainnet",
                   words: list[str] | None = None) -> dict:
    """Decode a phrase and derive everything the wallet needs from it."""
    words = words if words is not None else load_wordlist()
    coeffs = coeffs_from_words(phrase, words, coin)
    secret, birthday, features = coeffs_to_seed(coeffs)
    encrypted = bool(features & ENCRYPTED_MASK)
    encoded_features = features
    offset = False
    warnings: list[str] = []
    if features & RESERVED_FEATURES:
        # The format reserves three bits for the library that made the seed. They
        # are inputs to the key derivation, so a decoder can carry them through
        # and say so; what it cannot know is whether that wallet meant something
        # else by them, and the warning says that rather than refusing the phrase.
        warnings.append(
            f"the phrase carries user feature bits {features & RESERVED_FEATURES}, which the wallet that "
            "made it defined; they are used here exactly as the format uses them, as part of the key "
            "derivation's salt"
        )
    if encrypted:
        if not passphrase:
            raise PassphraseRequired(
                "this phrase is encrypted with a passphrase: decode it again with --passphrase"
            )
        secret, features = crypt(secret, features, passphrase)
        if features & RESERVED_FEATURES:
            # A valid encrypted seed decodes to features 0, so this is the format's
            # own undetectable failure: a wrong passphrase produces a seed that
            # still validates and derives a different wallet. The address is
            # still derived, and the warning says what the bits mean, because a
            # decoder that refused here could not be used as that control.
            warnings.append(
                f"the decrypted seed carries feature bits {features & RESERVED_FEATURES}: the passphrase is "
                "wrong, or the seed was made with a feature this build does not know. The keys below are "
                "what this phrase and this passphrase derive; the format cannot tell you they are the "
                "seed's own"
            )
    elif passphrase:
        # A plain seed with a passphrase is Monero's own non-standard offset, not
        # the format's: polyseed.cpp's generate_secret_key sends it through
        # cryptonote::decrypt_key, and that is sc_sub(key, cn_slow_hash(passphrase))
        # with the passphrase's bytes exactly as typed. Applied below, to the
        # reduced spend key, which is the same scalar.
        offset = True
    key = keygen(secret, birthday, features, coin)
    spend_secret = sc_reduce32(key)
    if offset:
        spend_secret = sc_sub(spend_secret, cn_slow_hash(passphrase.encode("utf-8")))
    view_secret = sc_reduce32(keccak256(spend_secret))
    spend_public = public_key(spend_secret)
    view_public = public_key(view_secret)
    return {
        "phrase": " ".join(phrase.split()),
        "passphrase": passphrase,
        "coin": coin,
        "network": network,
        "words": NUM_WORDS,
        "birthday_index": birthday,
        "birthday_utc": _iso(EPOCH + birthday * TIME_STEP),
        "features": features,
        "features_encoded": encoded_features,
        "features_supported": not (features & RESERVED_FEATURES),
        "encrypted": encrypted,
        "secret_hex": secret.hex(),
        "key_hex": key.hex(),
        "spend_secret_key": spend_secret.hex(),
        "view_secret_key": view_secret.hex(),
        "spend_public_key": spend_public.hex(),
        "view_public_key": view_public.hex(),
        "address": address_from_keys(spend_public, view_public, network),
        "warnings": warnings,
    }


def _iso(timestamp: int) -> str:
    import datetime

    return datetime.datetime.fromtimestamp(timestamp, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Decode a 16-word polyseed phrase into a Monero spend key, view key and address.",
    )
    parser.add_argument("--phrase", required=True, help="the 16 words, separated by single spaces")
    parser.add_argument("--passphrase", default=None, help="the passphrase, when the phrase is encrypted with one")
    parser.add_argument("--coin", default="monero", choices=sorted(COINS), help="the coin the phrase belongs to")
    parser.add_argument("--network", default="mainnet", choices=sorted(NETWORK_PREFIX), help="which address prefix")
    parser.add_argument("--json", action="store_true", help="print one JSON object instead of lines")
    args = parser.parse_args(argv)

    try:
        derived = derive_address(args.phrase, args.passphrase, args.coin, args.network)
    except PolyseedError as exc:
        if args.json:
            print(json.dumps({"error": type(exc).__name__, "message": str(exc), "phrase": args.phrase}))
        else:
            print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(derived, indent=2, sort_keys=True))
    else:
        print(f"address           {derived['address']}")
        print(f"spend secret key  {derived['spend_secret_key']}")
        print(f"view secret key   {derived['view_secret_key']}")
        print(f"birthday          {derived['birthday_utc']} (index {derived['birthday_index']})")
        print(f"features          {derived['features']}{' (encrypted)' if derived['encrypted'] else ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
