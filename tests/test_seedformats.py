# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The seed-format reader, held to published vectors.

Every expectation here comes from ``tests/data/restore-matrix-vectors.json``,
and every vector there names its source. The point of the file is that the
polyseed half of the restore matrix is not taken on trust: the reader either
reproduces the reference implementation's own test vectors or this suite fails.
"""

import json
import unittest
from pathlib import Path

from tests.doubles import raw_bytes_derivation
from xzprv import seedformats

VECTORS = json.loads((Path(__file__).parent / "data" / "restore-matrix-vectors.json").read_text())


def vector(vector_id):
    for item in VECTORS["polyseed_phrases"]:
        if item["id"] == vector_id:
            return item
    raise AssertionError(f"no vector {vector_id}")


def mask_vector(vector_id):
    for item in VECTORS["passphrase_masks"]:
        if item["id"] == vector_id:
            return item
    raise AssertionError(f"no mask vector {vector_id}")


class WordlistTests(unittest.TestCase):
    def test_the_list_is_the_polyseed_size(self):
        self.assertEqual(len(seedformats.WORDS), 2048)

    def test_the_list_is_sorted_and_unique(self):
        self.assertEqual(list(seedformats.WORDS), sorted(set(seedformats.WORDS)))

    def test_the_list_starts_and_ends_where_bip39_does(self):
        self.assertEqual(seedformats.WORDS[0], "abandon")
        self.assertEqual(seedformats.WORDS[-1], "zoo")


class ClassificationTests(unittest.TestCase):
    def test_a_25_word_phrase_is_a_legacy_seed(self):
        phrase = " ".join(["word"] * 25)
        self.assertEqual(seedformats.classify(phrase), seedformats.LEGACY_KIND)

    def test_a_16_word_phrase_is_a_polyseed(self):
        self.assertEqual(seedformats.classify(vector("tevador-en1")["phrase"]), seedformats.POLYSEED_KIND)

    def test_any_other_count_is_refused(self):
        for count in (0, 12, 24, 26):
            with self.assertRaises(seedformats.NotASeed) as caught:
                seedformats.classify(" ".join(["word"] * count))
            self.assertIn(str(count), str(caught.exception))

    def test_a_refusal_never_quotes_the_phrase(self):
        phrase = " ".join(["secretive"] * 24)
        with self.assertRaises(seedformats.NotASeed) as caught:
            seedformats.classify(phrase)
        self.assertNotIn("secretive", str(caught.exception))


class PublishedVectorTests(unittest.TestCase):
    def test_the_reference_phrase_decodes_to_the_reference_secret(self):
        item = vector("tevador-en1")
        info = seedformats.read_polyseed(item["phrase"])
        expect = item["expect"]
        self.assertEqual(info.birthday_index, expect["birthday_index"])
        self.assertEqual(info.birthday_month, expect["birthday_month"])
        self.assertEqual(info.features, expect["features"])
        self.assertFalse(info.encrypted)
        self.assertEqual(info.secret_fingerprint, expect["secret_fingerprint"])
        self.assertEqual(
            info.secret_fingerprint, seedformats.fingerprint(bytes.fromhex(expect["secret_hex"]))
        )

    def test_four_letter_prefixes_decode_to_the_same_secret(self):
        item = vector("tevador-en2")
        info = seedformats.read_polyseed(item["phrase"])
        self.assertEqual(info.secret_fingerprint, item["expect"]["secret_fingerprint"])

    def test_trailing_whitespace_changes_nothing(self):
        item = vector("tevador-en5")
        info = seedformats.read_polyseed(item["phrase"])
        self.assertEqual(info.secret_fingerprint, item["expect"]["secret_fingerprint"])

    def test_a_wrong_prefix_is_refused(self):
        item = vector("tevador-en3")
        with self.assertRaises(seedformats.PolyseedWordError):
            seedformats.read_polyseed(item["phrase"])

    def test_a_word_longer_than_its_prefix_is_refused(self):
        item = vector("tevador-en4")
        with self.assertRaises(seedformats.PolyseedWordError):
            seedformats.read_polyseed(item["phrase"])

    def test_one_wrong_word_fails_the_checksum(self):
        words = vector("tevador-en1")["phrase"].split()
        words[6] = "abandon" if words[6] != "abandon" else "ability"
        with self.assertRaises(seedformats.PolyseedChecksumError) as caught:
            seedformats.read_polyseed(" ".join(words))
        self.assertIn("checksum", str(caught.exception))

    def test_the_birthday_is_a_month_the_phrase_carries(self):
        info = seedformats.read_polyseed(vector("tevador-en1")["phrase"])
        self.assertRegex(info.birthday_month, r"^\d{4}-\d{2}$")


class PassphraseTests(unittest.TestCase):
    def test_the_mask_matches_an_independent_implementation(self):
        item = mask_vector("mask-password")
        self.assertEqual(seedformats.passphrase_mask(item["passphrase"]).hex(), item["mask_hex"])

    def test_nfkd_makes_the_composed_and_decomposed_forms_one_passphrase(self):
        item = mask_vector("mask-cafe-composed")
        self.assertEqual(seedformats.passphrase_mask(item["passphrase"]).hex(), item["mask_hex"])
        self.assertEqual(
            seedformats.passphrase_mask(item["nfkd_form"]).hex(), item["mask_hex"]
        )

    def test_the_defect_double_reproduces_the_cake_bug(self):
        item = mask_vector("mask-cafe-composed")
        wrong = raw_bytes_derivation.mask_without_normalisation(item["passphrase"]).hex()
        self.assertEqual(wrong, item["raw_bytes_mask_hex"])
        self.assertNotEqual(wrong, item["mask_hex"])

    def test_the_defect_is_invisible_for_a_plain_ascii_passphrase(self):
        item = mask_vector("mask-password")
        self.assertEqual(
            raw_bytes_derivation.mask_without_normalisation(item["passphrase"]).hex(),
            item["mask_hex"],
        )

    def _encrypted_phrase(self, passphrase="password"):
        """The published vector, encrypted the way polyseed_crypt encrypts."""

        coeffs = seedformats._decode_words(vector("tevador-en1")["phrase"])
        secret = seedformats._secret_from_coeffs(coeffs)
        extra = seedformats._extra_from_coeffs(coeffs)
        mask = seedformats.passphrase_mask(passphrase)
        encrypted = bytes(a ^ b for a, b in zip(secret, mask))
        encrypted = encrypted[:-1] + bytes([encrypted[-1] & seedformats._SECRET_CLEAR_MASK])
        coeffs = seedformats._coeffs_from_secret(encrypted, extra ^ (seedformats._ENCRYPTED_BIT << seedformats._DATE_BITS))
        coeffs[0] = seedformats._poly_eval(coeffs)
        return " ".join(seedformats.WORDS[value] for value in coeffs)

    def test_the_right_passphrase_recovers_the_published_secret(self):
        info = seedformats.read_polyseed(self._encrypted_phrase(), "password")
        self.assertEqual(info.secret_fingerprint, vector("tevador-en1")["expect"]["secret_fingerprint"])
        self.assertTrue(info.passphrase_applied)
        self.assertTrue(info.needs_the_chain)

    def test_a_wrong_passphrase_produces_a_phrase_that_still_validates(self):
        phrase = self._encrypted_phrase()
        wrong = seedformats.read_polyseed(phrase, "Password")
        self.assertNotEqual(wrong.secret_fingerprint, vector("tevador-en1")["expect"]["secret_fingerprint"])
        self.assertEqual(wrong.features & 0x10, 0, "the decrypt clears the encrypted bit either way")
        self.assertTrue(wrong.needs_the_chain, "a phrase that took a passphrase always needs the chain")

    def test_an_encrypted_phrase_without_a_passphrase_is_refused(self):
        with self.assertRaises(seedformats.PolyseedPassphraseRequired):
            seedformats.read_polyseed(self._encrypted_phrase())

    def test_a_passphrase_on_an_unencrypted_phrase_is_refused(self):
        with self.assertRaises(seedformats.PolyseedPassphraseNotNeeded) as caught:
            seedformats.read_polyseed(vector("tevador-en1")["phrase"], "password")
        self.assertIn("offset", str(caught.exception))

    def test_a_refusal_never_carries_the_phrase(self):
        phrase = self._encrypted_phrase()
        with self.assertRaises(seedformats.SeedFormatError) as caught:
            seedformats.read_polyseed(phrase)
        self.assertNotIn(phrase.split()[0], str(caught.exception))


class ReadingTests(unittest.TestCase):
    def test_a_legacy_reading_is_the_same_with_or_without_a_passphrase(self):
        """The passphrase is a seed offset: it changes the wallet, not the phrase.

        The two branches used to be written out twice with identical bodies. One
        body and a comment saying why is the honest shape.
        """

        phrase = " ".join(["abandon"] * 25)
        self.assertEqual(seedformats.read(phrase), seedformats.read(phrase, "an offset"))
        self.assertEqual(seedformats.read(phrase).kind, seedformats.LEGACY_KIND)

    def test_a_legacy_reading_says_what_the_phrase_cannot_tell_you(self):
        reading = seedformats.read(" ".join(["word"] * 25))
        self.assertEqual(reading.kind, seedformats.LEGACY_KIND)
        text = " ".join(seedformats.describe(reading))
        self.assertIn("no birthday", text)

    def test_a_polyseed_reading_names_the_birthday_and_the_limit(self):
        reading = seedformats.read(self._encrypted(), "password")
        text = " ".join(seedformats.describe(reading))
        self.assertIn("birthday index", text)
        self.assertIn("only a comparison against the chain", text)

    def _encrypted(self):
        return PassphraseTests._encrypted_phrase(self)




class MaskSaltTests(unittest.TestCase):
    """The PBKDF2 salt polyseed encrypts its mask with is 16 bytes, not 15.

    Upstream builds it as `uint8_t salt[16] = "POLYSEED mask"; salt[14] = 0xff;
    salt[15] = 0xff;` (src/polyseed.c, polyseed_crypt), so byte 13 is the NUL
    that terminates the string and it is part of what PBKDF2 is given. Dropping
    it still produces a stable mask, so every mask this build derived and every
    mask recorded in tests/data/restore-matrix-vectors.json agreed with each
    other while agreeing with the wrong salt. This test is the one that fails
    when it drifts again.
    """

    def test_the_salt_is_sixteen_bytes_with_the_nul_at_thirteen(self):
        salt = seedformats._MASK_SALT
        self.assertEqual(len(salt), 16, salt)
        self.assertEqual(salt[:13], b"POLYSEED mask")
        self.assertEqual(salt[13], 0x00)
        self.assertEqual(salt[14:], b"\xff\xff")

    def test_the_mask_matches_the_published_construction(self):
        import hashlib

        expected = hashlib.pbkdf2_hmac(
            "sha256", b"password", b"POLYSEED mask\x00\xff\xff", 10000, 32
        )
        self.assertEqual(seedformats.passphrase_mask("password"), expected)


if __name__ == "__main__":
    unittest.main()
