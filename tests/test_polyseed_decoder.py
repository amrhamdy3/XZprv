# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The decoder, held against published vectors rather than against itself.

Layer: the decoder is the second implementation the restore matrix needs, so it
is only worth anything if something other than this tree says what it should
produce. Three kinds of anchor are used here, and every one of them is a value
somebody else published:

* the reference implementation's own test vectors, tevador/polyseed
  ``tests/tests.c``: the phrase ``g_phrase_en1`` and the 19-byte secret it is
  encoded from (``rand_bytes1``), the two phrases that must not decode
  (``g_phrase_en3``, ``g_phrase_en4``), the four-letter-prefix phrase
  (``g_phrase_en2``) and the trailing-space phrase (``g_phrase_en5``), the
  serialized seed ``g_store_long_phrase`` with its published checksum, and the
  exact PBKDF2 password and salt the reference asserts at its key derivation
  (``pbkdf2_dummy1`` for Monero, ``pbkdf2_dummy3`` for the encrypted AEON seed);
* Monero's own test data: ``tests/crypto/tests.txt`` for ``hash_to_scalar``
  (keccak-256 and the scalar reduction) and ``secret_key_to_public_key`` (the
  ed25519 base point), and ``tests/unit_tests/base58.cpp`` for a serialized key
  pair and the mainnet address Monero encodes it to;
* tevador's published polyseed key for the Jamtis-383 phrase, and the addresses
  the reference build produced for two phrases, which that build checked against
  monero-python and against a mainnet address from Monero's own tests.

What this file cannot prove: that the composition of these primitives is right
for a phrase nobody has published an address for. That is what the matrix's
cell is for, and it is why the cell compares the decoder's address with an
engine's restore instead of with another run of this decoder.
"""

from __future__ import annotations

import ast
import datetime
import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "polyseed_decode.py"
WORDLIST = ROOT / "xzprv" / "data" / "polyseed-english.txt"
REQUIREMENTS = ROOT / "scripts" / "requirements-polyseed-decoder.txt"

REPO_ONLY_REASON = (
    "scripts/ is not shipped in the source archive, and the vectors here are the "
    "decoder's own: without the script there is nothing to check"
)
REPO_ONLY = SCRIPT.is_file() and WORDLIST.is_file()

# --- tevador/polyseed tests/tests.c ----------------------------------------
#
# g_phrase_en1 is encoded from rand_bytes1 at SEED_TIME1 (Dec 2021, birthday
# index 1), so its secret is rand_bytes1 with the top two bits of the last byte
# cleared (0xf3 -> 0x33).
TEVADOR_EN1 = (
    "raven tail swear infant grief assist regular lamp duck valid someone little harsh puppy airport language"
)
TEVADOR_EN1_SECRET = "dd76e7359a0ded37cd0ff0f3c829a5ae016733"
# The same seed written with four-letter prefixes (g_phrase_en2) and with a
# trailing space (g_phrase_en5).
TEVADOR_EN2 = "rave tail swea infan grie assi regul lamp duck vali some litt hars pupp airp langua"
TEVADOR_EN5 = TEVADOR_EN1 + " "
# g_phrase_en3: a word that is not the start of any wordlist word.
TEVADOR_EN3 = "ravexxx tail swea infan grie assi regul lamp duck vali some litt hars pupp airp langua"
# g_phrase_en4: a word longer than the wordlist word it starts.
TEVADOR_EN4 = "raven tail swear infantile grief assist regular lamp duck valid someone little harsh puppy airport language"
# pbkdf2_dummy1 asserts exactly these bytes at polyseed_keygen for g_phrase_en1.
TEVADOR_EN1_KDF_PASSWORD = TEVADOR_EN1_SECRET + "00" * 13
TEVADOR_EN1_KDF_SALT = "504f4c5953454544206b657900ffffff00000000010000000000000000000000"
# g_store_long_phrase: a published serialized seed (header, birthday and feature
# bits, the 19-byte secret, 0xff, the footer with the checksum in its low bits).
TEVADOR_STORAGE = bytes.fromhex(
    "504f4c5953454544" "0800" "c6cc79603922f1b9608b22c390e7790e4c7039" "ff" "3676"
)
TEVADOR_STORAGE_SECRET = "c6cc79603922f1b9608b22c390e7790e4c7039"
TEVADOR_STORAGE_BIRTHDAY = 8
TEVADOR_STORAGE_CHECKSUM = 0x636

# --- the encrypted vector ---------------------------------------------------
#
# Built by the reference implementation itself, compiled from the same file: the
# seed is rand_bytes3 at SEED_TIME3 (Jun 2106, birthday index 1015) with feature
# bit 1 enabled, encrypted with the passphrase "password" (polyseed_crypt) and
# encoded for AEON. pbkdf2_dummy3 in tests.c asserts the password and salt the
# reference then derives the key from, and both are checked below.
ENCRYPTED_PHRASE = "stuff used jungle avoid gift salmon spring now squirrel trim kick try math harvest focus museum"
ENCRYPTED_PASSPHRASE = "password"
ENCRYPTED_COIN = "aeon"
ENCRYPTED_SECRET = "67b936dfa4da6ae8d3b3cdb3b937f4027b0e3b"
ENCRYPTED_KDF_PASSWORD = ENCRYPTED_SECRET + "00" * 13
ENCRYPTED_KDF_SALT = "504f4c5953454544206b657900ffffff01000000f70300000100000000000000"

# --- the Jamtis-383 phrase, feature bit 1 set ------------------------------
#
# tevador's published polyseed key for this phrase. Feature bit 1 is set, so a
# Monero wallet refuses it; the key derivation is still the format's, and this is
# the one published value that pins it end to end.
JAMTIS_PHRASE = "light fringe purity catch select coffee phone space relax tackle arm rocket busy fat spoil wire"
JAMTIS_KEY = "40be31feca534be6106d3bcdd3887337342c922a856d79909ce9ab92c923fc88"

# --- Monero's functional tests --------------------------------------------
#
# tests/functional_tests/wallet.py asserts this address for this phrase on every
# Monero CI run, so it is Monero's own number and not this repository's. The
# second value is the spend secret for the same phrase as the reference build
# reported it: it is NOT reduced (it is larger than the group order), while the
# decoder returns the reduced scalar a wallet stores, so the test compares the
# two modulo the group order and the address, not the two strings.
MONERO_FUNCTIONAL_PHRASE = (
    "pulse tone truth head invite orphan sock wet crumble oven price corn pilot antenna luxury strategy"
)
MONERO_FUNCTIONAL_ADDRESS = (
    "455jFA8HBVzH6nMt2AnNXGR77VR3BypYJXYiYCRkHmTY6XtqebWpu9RhA8gv6q68fC9cuSg2NUX49Wtgtr9Az5ynGgogCzt"
)
# The same phrase with passphrase "abc", which Monero's functional tests also
# assert: tests/functional_tests/wallet.py restores this phrase with that
# passphrase. It is the one published value that pins the plain-seed offset,
# which the decoder applies through this tree's cn_slow_hash.
MONERO_FUNCTIONAL_PASSPHRASE = "abc"
MONERO_FUNCTIONAL_ADDRESS_ABC = (
    "49PemLZHxP1hCUsbcRZVrAJWBjn7dYi9UQGEqTVAo3hWY1a8PD14Mdcf2fNC5QN3iM6XahTc9qdMi2W3i75C2KU5B7ZDiqn"
)
MONERO_FUNCTIONAL_SPEND_UNREDUCED = (
    "65074f82f608601d9cd8f470b4cb5bc7609ac3bcd4bd6385a0ff3c6f8718539e"
)

# --- monero master's own wallet -------------------------------------------
#
# A phrase monero master (a9f6afe1) created a wallet from and restored, on a
# regtest chain: the keys below are the engine's own output, which is the one
# anchor here that comes from the software a user actually runs. The engine's
# chain used the stagenet network byte; the address recorded is the mainnet one
# for the same key material, because the network byte is not part of the key.
ENGINE_PHRASE = "rescue spoil hammer stand demise excuse armed tent blind ready very miracle muffin rail thrive clever"
ENGINE_SPEND_KEY = "379c30e26f9aa8dee5ce9a94ea41abcdd0e7cbd174686392645a62a22447280e"
ENGINE_VIEW_KEY = "fd2195eba3204573dfd27152b72d5ee8b341ed94706f9c33370c7372fa586f06"
ENGINE_BIRTHDAY = 1798812252
ENGINE_MAINNET_ADDRESS = (
    "49BhfcAuh1xfMqDPiSwvSyf8iogtdJ6LR2ri39TZ928QAZHfeVYj493NMPSXf5wn62cw3MuRg91o4DXBxZEkF2oa4EnQWmN"
)

# --- addresses --------------------------------------------------------------
#
# The reference build's addresses for these two phrases, which it checked against
# monero-python and against a mainnet address from Monero's own tests. The second
# phrase carries birthday 2027-01-01, which is what a local chain wants.
FRESH_PHRASE = "rocket elegant reform wish drum envelope head tooth earn crowd cherry sadness bus cricket badge eyebrow"
ADDRESSES = {
    TEVADOR_EN1: {
        "mainnet": "47AjPj7DVPQVGGXJXbbTMZWcKQDejGHYZChVkeujy8qPLjKkgdsxge4DzvkRMgU4sDUigGLuBN9stKBMowhuXH2HJHWAuRf",
        "stagenet": "57NmUa2B8zWVGGXJXbbTMZWcKQDejGHYZChVkeujy8qPLjKkgdsxge4DzvkRMgU4sDUigGLuBN9stKBMowhuXH2HJHWgu2N",
        "testnet": "9xiGsymUmkWVGGXJXbbTMZWcKQDejGHYZChVkeujy8qPLjKkgdsxge4DzvkRMgU4sDUigGLuBN9stKBMowhuXH2HJJLpcoP",
    },
    FRESH_PHRASE: {
        "mainnet": "44PqxPe2f1X4PvyMgb4YqN8LZSSkn8uVmSWZYviiH3ayeuvn3h8ZAR4LFFcfeeg4WJPBskpiystYX9BzSftgtZzA14RZys9",
        "stagenet": "54bt3EYzJcd4PvyMgb4YqN8LZSSkn8uVmSWZYviiH3ayeuvn3h8ZAR4LFFcfeeg4WJPBskpiystYX9BzSftgtZzA13Sr5Cm",
    },
}

# --- Monero's own test data ------------------------------------------------
#
# tests/crypto/tests.txt: hash_to_scalar <data> <scalar>, and
# secret_key_to_public_key <secret> <valid> <public>.
HASH_TO_SCALAR = (
    ("59d28aeade98016722948bf596af0b7deb5dd641f1aa2a906bd4e1",
     "7d0b25809fc4032a81dd5b0f721a2b21f7f68157c834374f580876f5d91f7409"),
    ("60d9a4b96951481ab458",
     "b0955682b297dbcae4a5c1b6f21addb211d6180632b538472045b5d592c38109"),
    ("7d535b4896ddc350a5fdff",
     "7bb1a59783be93ada537801f31ef52b0d2ea135a084c47cbad9a7c6b0d2c990f"),
)
SECRET_KEY_TO_PUBLIC_KEY = (
    ("b2f420097cd63cdbdf834d090b1e604f08acf0af5a3827d0887863aaa4cc4406",
     "d764c19d6c14280315d81eb8f2fc777582941047918f52f8dcef8225e9c92c52"),
    ("f264699c939208870fecebc013b773b793dd18ea39dbe1cb712a19a692fdb000",
     "bcb483f075d37658b854d4b9968fafae976e5532ca99879479c85ef5da1deead"),
    ("bd65eb76171bb9b9542a6e06b9503c09fd4a9290fe51828ed766e5aeb742dc02",
     "1dec6cc63ff1984ee46a70a46687877a87fcc1e790562da73b33b1a8fd8cad37"),
)
# tests/unit_tests/base58.cpp: the serialized spend and view public keys, and the
# mainnet address Monero encodes them to.
MONERO_SERIALIZED_KEYS = bytes.fromhex(
    "f724bc5c6cfbb9d97602c300423a2f28641874513a035778a0c1778d833201e9"
    "220939689edf1abd5bc1d031f73ecd6c993add66d6808870456afeb8e7eeb68d"
)
MONERO_ADDRESS = (
    "4AzKEX4gXdJdNeM6dfiBFL7kqund3HYGvMBF3ttsNd9SfzgYB6L7ep1Yg1osYJzLdaKAYSLVh6e6jKnAuzj3bw1oGy9kXCb"
)
# Widely published keccak-256 digests (Ethereum's, among others): the empty
# string and "abc". They pin the padding, which SHA3-256 does not share.
KECCAK_EMPTY = "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"
KECCAK_ABC = "4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45"


def load_decoder():
    spec = importlib.util.spec_from_file_location("polyseed_decode_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(REPO_ONLY, REPO_ONLY_REASON)
class PublishedVectorTests(unittest.TestCase):
    """Layer: the reference implementation's own vectors, and what they publish."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.pd = load_decoder()
        cls.words = cls.pd.load_wordlist()

    def derive(self, phrase: str, **kwargs):
        return self.pd.derive_address(phrase, words=self.words, **kwargs)

    def test_the_published_phrase_decodes_to_the_published_secret(self) -> None:
        for phrase in (TEVADOR_EN1, TEVADOR_EN2, TEVADOR_EN5):
            derived = self.derive(phrase)
            self.assertEqual(
                derived["secret_hex"],
                TEVADOR_EN1_SECRET,
                f"the reference encodes g_phrase_en1 from {TEVADOR_EN1_SECRET}; {phrase!r} decoded to "
                f"{derived['secret_hex']}",
            )
            self.assertEqual(derived["birthday_index"], 1, "SEED_TIME1 is birthday index 1")
            self.assertEqual(derived["features"], 0)

    def test_the_published_key_derivation_inputs_are_reproduced(self) -> None:
        derived = self.derive(TEVADOR_EN1)
        key = self.pd.keygen(bytes.fromhex(derived["secret_hex"]), derived["birthday_index"],
                             derived["features"], "monero")
        self.assertEqual(
            (bytes.fromhex(derived["secret_hex"]) + bytes(13)).hex(),
            TEVADOR_EN1_KDF_PASSWORD,
            "the reference asserts this exact PBKDF2 password at polyseed_keygen",
        )
        self.assertEqual(derived["key_hex"], key.hex())
        # The salt the reference asserts, rebuilt from the birthday it decoded.
        self.assertEqual(
            self.pd.KEY_SALT_PREFIX.hex()
            + (0).to_bytes(4, "little").hex()
            + derived["birthday_index"].to_bytes(4, "little").hex()
            + derived["features"].to_bytes(4, "little").hex()
            + "00000000",
            TEVADOR_EN1_KDF_SALT,
        )

    def test_a_phrase_that_is_not_the_start_of_a_word_is_rejected(self) -> None:
        for phrase in (TEVADOR_EN3, TEVADOR_EN4):
            with self.assertRaises(self.pd.WordError, msg=f"{phrase!r} must not decode"):
                self.derive(phrase)

    def test_a_phrase_from_another_coin_fails_its_checksum(self) -> None:
        with self.assertRaises(self.pd.ChecksumError):
            self.derive(TEVADOR_EN1, coin="aeon")

    def test_the_published_storage_vector_reproduces_its_checksum(self) -> None:
        blob = TEVADOR_STORAGE
        extra = int.from_bytes(blob[8:10], "little")
        secret = blob[10:29]
        checksum = int.from_bytes(blob[30:32], "little") & self.pd.GF_MASK
        self.assertEqual(secret.hex(), TEVADOR_STORAGE_SECRET)
        self.assertEqual(extra & self.pd.DATE_MASK, TEVADOR_STORAGE_BIRTHDAY)
        self.assertEqual(extra >> self.pd.DATE_BITS, 0)
        self.assertEqual(checksum, TEVADOR_STORAGE_CHECKSUM)
        coeffs = self.pd.seed_to_coeffs(secret, TEVADOR_STORAGE_BIRTHDAY, 0)
        self.assertEqual(
            self.pd.poly_encode(coeffs)[0],
            checksum,
            "the published serialized seed carries the checksum the format computes for it",
        )
        self.assertEqual(self.pd.poly_eval([checksum] + coeffs[1:]), 0)
        self.assertEqual(self.pd.coeffs_to_seed(coeffs), (secret, TEVADOR_STORAGE_BIRTHDAY, 0))

    def test_the_encrypted_vector_decodes_to_the_published_secret(self) -> None:
        derived = self.derive(ENCRYPTED_PHRASE, passphrase=ENCRYPTED_PASSPHRASE, coin=ENCRYPTED_COIN)
        self.assertTrue(derived["encrypted"])
        self.assertEqual(derived["features_encoded"], 17, "feature bit 1 plus the encrypted bit")
        self.assertEqual(derived["secret_hex"], ENCRYPTED_SECRET)
        self.assertEqual(derived["features"], 1)
        self.assertEqual(derived["birthday_index"], 1015)
        self.assertEqual(bytes.fromhex(derived["secret_hex"]) + bytes(13), bytes.fromhex(ENCRYPTED_KDF_PASSWORD))
        self.assertEqual(
            self.pd.KEY_SALT_PREFIX.hex()
            + (1).to_bytes(4, "little").hex()
            + derived["birthday_index"].to_bytes(4, "little").hex()
            + derived["features"].to_bytes(4, "little").hex()
            + "00000000",
            ENCRYPTED_KDF_SALT,
        )

    def test_a_wrong_passphrase_derives_a_different_wallet(self) -> None:
        right = self.derive(ENCRYPTED_PHRASE, passphrase=ENCRYPTED_PASSPHRASE, coin=ENCRYPTED_COIN)
        wrong = self.derive(ENCRYPTED_PHRASE, passphrase=ENCRYPTED_PASSPHRASE + "x", coin=ENCRYPTED_COIN)
        self.assertNotEqual(wrong["secret_hex"], right["secret_hex"])
        self.assertNotEqual(wrong["address"], right["address"])
        self.assertNotEqual(wrong["spend_secret_key"], right["spend_secret_key"])
        self.assertTrue(
            wrong["warnings"],
            "the format cannot detect a wrong passphrase, so the decoder says the feature bits are not the "
            "ones an encrypted seed decodes to",
        )

    def test_an_encrypted_phrase_without_a_passphrase_is_refused(self) -> None:
        with self.assertRaises(self.pd.PassphraseRequired):
            self.derive(ENCRYPTED_PHRASE, coin=ENCRYPTED_COIN)

    def test_a_plain_phrase_with_a_passphrase_takes_moneros_offset(self) -> None:
        # Monero's functional test restores this phrase with passphrase "abc" and
        # expects this address. The offset is decrypt_key: the reduced polyseed
        # spend key minus cn_slow_hash(passphrase), as a scalar. It reproduces
        # only if both this tree's cn_slow_hash and the decoder are right.
        derived = self.derive(MONERO_FUNCTIONAL_PHRASE, passphrase=MONERO_FUNCTIONAL_PASSPHRASE)
        self.assertEqual(derived["address"], MONERO_FUNCTIONAL_ADDRESS_ABC)
        self.assertFalse(derived["encrypted"], "a plain seed stays plain when a passphrase offsets it")

    def test_the_offset_is_a_different_wallet_from_the_phrase_alone(self) -> None:
        plain = self.derive(MONERO_FUNCTIONAL_PHRASE)
        offset = self.derive(MONERO_FUNCTIONAL_PHRASE, passphrase=MONERO_FUNCTIONAL_PASSPHRASE)
        self.assertNotEqual(plain["spend_secret_key"], offset["spend_secret_key"])
        self.assertNotEqual(plain["address"], offset["address"])

    def test_word_counts_are_enforced(self) -> None:
        for phrase in ("raven tail", " ".join(["xxx"] * 120)):
            with self.assertRaises(self.pd.WordCountError):
                self.derive(phrase)

    def test_moneros_functional_test_phrase_reproduces_its_address(self) -> None:
        derived = self.derive(MONERO_FUNCTIONAL_PHRASE)
        self.assertEqual(derived["address"], MONERO_FUNCTIONAL_ADDRESS)
        self.assertEqual(derived["birthday_utc"], "2026-07-02T23:09:36Z", "the phrase's own birthday")
        unreduced = int.from_bytes(bytes.fromhex(MONERO_FUNCTIONAL_SPEND_UNREDUCED), "little")
        reduced = int.from_bytes(bytes.fromhex(derived["spend_secret_key"]), "little")
        self.assertLess(reduced, self.pd._L, "the decoder returns the reduced scalar, as a wallet stores it")
        self.assertEqual(
            reduced,
            unreduced % self.pd._L,
            "the reported spend secret and the decoder's are the same scalar; one is not reduced",
        )

    def test_the_engine_phrase_derives_the_engines_keys(self) -> None:
        derived = self.derive(ENGINE_PHRASE)
        self.assertEqual(derived["spend_secret_key"], ENGINE_SPEND_KEY)
        self.assertEqual(derived["view_secret_key"], ENGINE_VIEW_KEY)
        stamp = datetime.datetime.strptime(derived["birthday_utc"], "%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(int(stamp.replace(tzinfo=datetime.timezone.utc).timestamp()), ENGINE_BIRTHDAY)
        self.assertEqual(derived["address"], ENGINE_MAINNET_ADDRESS)
        # The same key material under another network byte is a different string
        # and the same wallet: the cell compares key material, not addresses.
        self.assertNotEqual(self.derive(ENGINE_PHRASE, network="stagenet")["address"], ENGINE_MAINNET_ADDRESS)
        self.assertEqual(self.derive(ENGINE_PHRASE, network="stagenet")["spend_secret_key"], ENGINE_SPEND_KEY)

    def test_the_jamtis_phrase_gives_tevardors_published_key(self) -> None:
        derived = self.derive(JAMTIS_PHRASE)
        self.assertEqual(derived["key_hex"], JAMTIS_KEY)
        self.assertEqual(derived["features"], 1, "the phrase carries feature bit 1, which a wallet refuses")

    def test_the_published_phrase_addresses_on_each_network(self) -> None:
        for network, expected in ADDRESSES[TEVADOR_EN1].items():
            self.assertEqual(self.derive(TEVADOR_EN1, network=network)["address"], expected, network)

    def test_a_fresh_phrase_with_a_2027_birthday(self) -> None:
        derived = self.derive(FRESH_PHRASE)
        self.assertEqual(derived["birthday_utc"][:10], "2027-01-01")
        for network, expected in ADDRESSES[FRESH_PHRASE].items():
            self.assertEqual(derived["address"] if network == "mainnet" else
                             self.derive(FRESH_PHRASE, network=network)["address"], expected, network)


@unittest.skipUnless(REPO_ONLY, REPO_ONLY_REASON)
class PrimitiveVectorTests(unittest.TestCase):
    """Layer: the primitives the decoder builds on, against Monero's own values."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.pd = load_decoder()

    def test_keccak256_matches_published_digests(self) -> None:
        self.assertEqual(self.pd.keccak256(b"").hex(), KECCAK_EMPTY)
        self.assertEqual(self.pd.keccak256(b"abc").hex(), KECCAK_ABC)

    def test_hash_to_scalar_matches_monero(self) -> None:
        for data, expected in HASH_TO_SCALAR:
            self.assertEqual(self.pd.sc_reduce32(self.pd.keccak256(bytes.fromhex(data))).hex(), expected)

    def test_secret_key_to_public_key_matches_monero(self) -> None:
        for secret, expected in SECRET_KEY_TO_PUBLIC_KEY:
            self.assertEqual(self.pd.public_key(bytes.fromhex(secret)).hex(), expected)

    def test_the_monero_address_vector_round_trips(self) -> None:
        address = self.pd.address_from_keys(MONERO_SERIALIZED_KEYS[:32], MONERO_SERIALIZED_KEYS[32:])
        self.assertEqual(address, MONERO_ADDRESS)


@unittest.skipUnless(REPO_ONLY, REPO_ONLY_REASON)
class DecoderContractTests(unittest.TestCase):
    """Layer: what the restore matrix's cell is allowed to depend on."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.pd = load_decoder()
        cls.words = cls.pd.load_wordlist()

    def run_cli(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args], capture_output=True, text=True, check=False
        )

    def test_the_wordlist_is_the_one_the_format_indexes(self) -> None:
        self.assertEqual(len(self.words), 2048)
        self.assertEqual(len(set(self.words)), 2048)
        self.assertEqual(self.words, sorted(self.words), "polyseed indexes the wordlist in sorted order")
        self.assertEqual((self.words[0], self.words[-1]), ("abandon", "zoo"))

    def test_the_cli_prints_the_fields_the_cell_reads(self) -> None:
        finished = self.run_cli("--phrase", FRESH_PHRASE, "--json")
        self.assertEqual(finished.returncode, 0, finished.stderr)
        payload = json.loads(finished.stdout)
        for field in ("address", "spend_secret_key", "view_secret_key", "secret_hex", "encrypted",
                      "features", "passphrase"):
            self.assertIn(field, payload, field)
        self.assertEqual(payload["address"], ADDRESSES[FRESH_PHRASE]["mainnet"])
        self.assertEqual(payload["address"][0], "4", "mainnet addresses start with 4")
        self.assertFalse(payload["encrypted"])
        self.assertIsNone(payload["passphrase"])

    def test_the_cli_carries_a_passphrase_through(self) -> None:
        finished = self.run_cli("--phrase", ENCRYPTED_PHRASE, "--passphrase", ENCRYPTED_PASSPHRASE,
                                "--coin", ENCRYPTED_COIN, "--json")
        self.assertEqual(finished.returncode, 0, finished.stderr)
        payload = json.loads(finished.stdout)
        self.assertTrue(payload["encrypted"])
        self.assertEqual(payload["passphrase"], ENCRYPTED_PASSPHRASE)
        self.assertEqual(payload["secret_hex"], ENCRYPTED_SECRET)

    def test_the_cli_refuses_a_phrase_that_is_not_a_polyseed(self) -> None:
        finished = self.run_cli("--phrase", "raven tail", "--json")
        self.assertEqual(finished.returncode, 2, "a refusal is a non-zero exit, never a half-decoded phrase")
        payload = json.loads(finished.stdout)
        self.assertIn("error", payload)
        self.assertNotIn("address", payload)

    def test_the_decoder_is_standard_library_only(self) -> None:
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                imported.add(node.module.split(".")[0])
        # A script beside this one is part of this tree, not a package to install:
        # the passphrase offset needs cn_slow_hash, which lives in scripts/ and is
        # held to Monero's vectors by tests/test_cn_slow_hash.py. Anything else
        # would be a third-party import, and the decoder has none.
        outside = sorted(
            name for name in imported
            if name not in sys.stdlib_module_names and not (SCRIPT.parent / f"{name}.py").is_file()
        )
        self.assertEqual(
            outside, [],
            f"the decoder imports {outside}, which is neither the standard library nor a script in this tree",
        )

    def test_the_requirements_file_is_installed_by_nothing(self) -> None:
        self.assertTrue(REQUIREMENTS.is_file(), "the decoder's dependency surface is stated in its own file")
        specs = [
            line for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        self.assertEqual(specs, [], "the decoder needs no third-party package, and this file says so")
        gate = [ROOT / "pyproject.toml", ROOT / "Makefile"]
        gate += sorted((ROOT / ".github" / "workflows").glob("*.yml"))
        for path in gate:
            if not path.is_file():
                continue
            self.assertNotIn(
                REQUIREMENTS.name,
                path.read_text(encoding="utf-8"),
                f"{path.relative_to(ROOT)} installs the decoder's requirements, which the package and the "
                "release gate must never do",
            )


if __name__ == "__main__":
    unittest.main()
