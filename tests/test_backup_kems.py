# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The key agreement is a suite slot: two suites, one reader, no shared secret.

What these tests hold:

* suite 1 derives byte-for-byte the secret ``xzprv.backup.hybrid`` derived before
  the slot existed, so a container sealed before it still opens;
* suite 2, a different post-quantum family, seals and opens through the same
  reader, with the suite named in the header;
* a key of one suite never opens a container of another, and the refusal says
  which two suites it was looking at;
* the claim and the restore check are byte-identical across the two suites,
  because a suite changes the key agreement and nothing above it.

Suite 2 is not a recommendation. It is here to prove the slot is a slot.
"""

from __future__ import annotations

import unittest

from xzprv import restorecheck
from xzprv.backup import claim as claim_module
from xzprv.backup import container as container_module
from xzprv.backup import encoding, format as container_format, hybrid, kems, keys
from xzprv.backup.errors import BackupError
from xzprv.backup.errors import BackupUnavailable

try:
    kems.keygen(kems.SUITE_X25519_ML_KEM_768)
    HAVE_LIBRARIES = True
except BackupUnavailable:  # pragma: no cover - a checkout without the backup extra
    HAVE_LIBRARIES = False

NEEDS_EXTRA = "needs the backup extra: python3 -m pip install 'xzprv[backup]'"

SUITE_1 = kems.SUITE_X25519_ML_KEM_768
SUITE_2 = kems.SUITE_X25519_HQC_128

TX1 = "1" * 64
TX2 = "2" * 64
ANCHOR_HASH = "a" * 64


def a_claim() -> claim_module.Claim:
    return claim_module.Claim.from_dict(
        {
            "schema": claim_module.SCHEMA,
            "network": "testnet",
            "software": "xzprv kems test",
            "anchor": {"height": 75, "hash": ANCHOR_HASH},
            "sealed_at": "2026-12-26T00:00:00Z",
            "addresses": [
                {
                    "index": 0,
                    "address": "SYNTH-PRIMARY-0001",
                    "outputs": [
                        {
                            "txid": TX1,
                            "index": 0,
                            "height": 60,
                            "amount_piconero": 500,
                            "amount_source": claim_module.AMOUNT_VISIBLE,
                        }
                    ],
                }
            ],
        }
    )


def a_chain() -> restorecheck.RecordedChain:
    return restorecheck.RecordedChain.from_dict(
        {"network": "testnet", "blocks": {"60": {"hash": "b" * 64, "txids": [TX1]},
                                          "75": {"hash": ANCHOR_HASH, "txids": [TX2]}}}
    )


class SuiteRegistryTests(unittest.TestCase):
    def test_the_two_suites_are_different_agreements_and_different_families(self):
        first = kems.suite_for(SUITE_1)
        second = kems.suite_for(SUITE_2)
        self.assertNotEqual(first.name, second.name)
        self.assertNotEqual(first.pq_alg, second.pq_alg)
        self.assertEqual(first.display, "X25519 + ML-KEM-768")
        self.assertEqual(second.display, "X25519 + HQC-128")
        self.assertIn("not chosen", second.note)

    def test_an_unknown_suite_is_refused_by_number(self):
        with self.assertRaises(BackupError) as caught:
            kems.suite_for(99)
        self.assertIn("unknown key-agreement suite 99", str(caught.exception))

    def test_a_suite_is_found_by_name(self):
        self.assertEqual(kems.suite_by_name("x25519-hqc-128").suite_id, SUITE_2)
        with self.assertRaises(BackupError):
            kems.suite_by_name("kyber")


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class CompatibilityTests(unittest.TestCase):
    """Suite 1 has to keep doing exactly what it did before the slot existed."""

    def test_suite_1_derives_the_same_secret_as_the_old_hybrid_path(self):
        public_key, secret_key = hybrid.kem_generate()
        ciphertext, secret = hybrid.kem_encapsulate(public_key)
        through_the_slot = kems.decapsulate(
            kems.SecretKey(
                suite_id=SUITE_1,
                classical=secret_key.classical,
                post_quantum=secret_key.post_quantum,
                post_quantum_public=secret_key.post_quantum_public,
            ),
            kems.Ciphertext(
                suite_id=SUITE_1,
                classical=ciphertext.classical,
                post_quantum=ciphertext.post_quantum,
            ),
        )
        self.assertEqual(through_the_slot, secret)

    def test_a_suite_1_container_is_still_written_as_version_1(self):
        public_key, secret_key = kems.keygen(SUITE_1)
        container = container_module.seal(b"wallet bytes", public_key, container_module.KIND_BACKUP)
        parsed = container_format.parse_header(container)
        self.assertEqual(parsed["version"], container_format.FORMAT_VERSION)
        self.assertEqual(parsed["format"], "xzprv-sealed-v1")
        self.assertEqual(container_module.open_container(container, secret_key), b"wallet bytes")

    def test_a_version_1_key_file_is_suite_1(self):
        public_key, secret_key = hybrid.kem_generate()
        encoded = keys.encode_secret_key(secret_key)
        self.assertEqual(len(encoded), keys.SECRET_FILE_LENGTH)
        read_back = keys.decode_secret_key(encoded)
        self.assertEqual(read_back.suite_id, SUITE_1)
        self.assertEqual(read_back.post_quantum, secret_key.post_quantum)


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class SecondSuiteTests(unittest.TestCase):
    def test_suite_2_seals_and_opens_through_the_same_reader(self):
        public_key, secret_key = kems.keygen(SUITE_2)
        container = container_module.seal(b"wallet bytes", public_key, container_module.KIND_BACKUP)
        parsed = container_format.parse_header(container)
        self.assertEqual(parsed["version"], container_format.FORMAT_VERSION_2)
        self.assertEqual(parsed["suite_id"], SUITE_2)
        self.assertEqual(parsed["suite_name"], "x25519-hqc-128")
        self.assertEqual(container_module.open_container(container, secret_key), b"wallet bytes")

    def test_describe_names_the_suite_the_header_carries(self):
        public_key, _ = kems.keygen(SUITE_2)
        container = container_module.seal(b"wallet bytes", public_key, container_module.KIND_BACKUP)
        described = container_format.describe(container)
        self.assertEqual(described["key_agreement"], "X25519 + HQC-128")
        self.assertEqual(described["format_version"], 2)
        self.assertEqual(described["overhead_bytes"], len(container) - len(b"wallet bytes"))

    def test_a_suite_2_key_file_says_which_suite_it_belongs_to(self):
        public_key, secret_key = kems.keygen(SUITE_2)
        encoded = keys.encode_secret_key(secret_key)
        self.assertEqual(encoded[len(keys.MAGIC)], keys.VERSION_2)
        self.assertEqual(encoded[len(keys.MAGIC) + 1], SUITE_2)
        read_back = keys.decode_secret_key(encoded)
        self.assertEqual(read_back.suite_id, SUITE_2)
        self.assertEqual(read_back.post_quantum_public, public_key.post_quantum)

    def test_a_suite_2_public_key_says_which_suite_it_belongs_to(self):
        public_key, _ = kems.keygen(SUITE_2)
        text = keys.export_public_key(public_key)
        self.assertTrue(text.startswith(keys.PUBLIC_KEY_HEADER_2))
        self.assertIn("suite=2", text.splitlines()[0])
        read_back = keys.import_public_key(text)
        self.assertEqual(read_back.suite_id, SUITE_2)
        self.assertEqual(read_back.post_quantum, public_key.post_quantum)


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class CrossSuiteTests(unittest.TestCase):
    def test_a_suite_2_key_does_not_open_a_suite_1_container(self):
        public_key_1, _ = kems.keygen(SUITE_1)
        _, secret_key_2 = kems.keygen(SUITE_2)
        container = container_module.seal(b"wallet bytes", public_key_1, container_module.KIND_BACKUP)
        with self.assertRaises(BackupError) as caught:
            container_module.open_container(container, secret_key_2)
        message = str(caught.exception)
        self.assertIn("x25519-ml-kem-768", message)
        self.assertIn("x25519-hqc-128", message)

    def test_a_suite_1_key_does_not_open_a_suite_2_container(self):
        public_key_2, _ = kems.keygen(SUITE_2)
        _, secret_key_1 = kems.keygen(SUITE_1)
        container = container_module.seal(b"wallet bytes", public_key_2, container_module.KIND_BACKUP)
        with self.assertRaises(BackupError):
            container_module.open_container(container, secret_key_1)

    def test_a_ciphertext_of_one_suite_never_decapsulates_under_another(self):
        _, secret_key_2 = kems.keygen(SUITE_2)
        public_key_1, _ = kems.keygen(SUITE_1)
        ciphertext, _ = kems.encapsulate(public_key_1)
        with self.assertRaises(BackupError):
            kems.decapsulate(secret_key_2, ciphertext)

    def test_an_unknown_suite_in_a_key_file_is_refused(self):
        public_key, secret_key = kems.keygen(SUITE_2)
        encoded = bytearray(keys.encode_secret_key(secret_key))
        encoded[len(keys.MAGIC) + 1] = 0x09
        with self.assertRaises(BackupError) as caught:
            keys.decode_secret_key(bytes(encoded))
        self.assertIn("unknown key-agreement suite 9", str(caught.exception))

    def test_an_unknown_suite_in_a_container_header_is_refused(self):
        public_key, _ = kems.keygen(SUITE_2)
        container = bytearray(
            container_module.seal(b"wallet bytes", public_key, container_module.KIND_BACKUP)
        )
        container[12] = 0x09
        with self.assertRaises(BackupError) as caught:
            container_format.parse_header(bytes(container))
        self.assertIn("unknown key-agreement suite 9", str(caught.exception))


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class RefusalTests(unittest.TestCase):
    """The refusals a reviewer asked for, each held by a test."""

    def test_a_secret_key_repr_does_not_print_its_secrets(self):
        _public_key, secret_key = kems.keygen(SUITE_1)
        printed = repr(secret_key)
        self.assertNotIn("classical=", printed)
        self.assertNotIn("post_quantum=", printed)
        self.assertIn("post_quantum_public=", printed)
        # The secret bytes themselves are not in the text either.
        self.assertNotIn(secret_key.classical.decode("latin-1"), printed)

    def test_a_key_file_that_stops_after_its_magic_is_refused_not_crashed(self):
        with self.assertRaises(BackupError) as caught:
            keys.decode_secret_key(keys.MAGIC)
        self.assertIn("truncated", str(caught.exception))

    def test_a_suite_number_with_a_non_ascii_digit_is_refused(self):
        text = keys.PUBLIC_KEY_HEADER_2 + " suite=\u00b2 name=x\nAAAA\n"
        with self.assertRaises(BackupError):
            keys.import_public_key(text)

    def test_a_version_1_container_cut_short_of_its_tag_is_refused(self):
        public_key, _ = kems.keygen(SUITE_1)
        container = container_module.seal(b"wallet bytes", public_key, container_module.KIND_BACKUP)
        with self.assertRaises(BackupError) as caught:
            container_format.parse_header(container[:-16])
        self.assertIn("too short", str(caught.exception))

    def test_a_version_2_container_cut_short_of_its_tag_is_refused(self):
        public_key, _ = kems.keygen(SUITE_2)
        container = container_module.seal(b"wallet bytes", public_key, container_module.KIND_BACKUP)
        with self.assertRaises(BackupError) as caught:
            container_format.parse_header(container[:-16])
        self.assertIn("too short", str(caught.exception))

    def test_a_zero_x25519_ciphertext_half_is_a_refusal_not_a_crash(self):
        public_key, secret_key = kems.keygen(SUITE_1)
        ciphertext, _ = kems.encapsulate(public_key)
        broken = kems.Ciphertext(
            suite_id=SUITE_1, classical=b"\x00" * 32, post_quantum=ciphertext.post_quantum
        )
        with self.assertRaises(BackupError):
            kems.decapsulate(secret_key, broken)

    def test_decapsulate_refuses_a_key_whose_stored_public_half_is_not_its_own(self):
        public_key, secret_key = kems.keygen(SUITE_1)
        ciphertext, _ = kems.encapsulate(public_key)
        other_public, _ = kems.keygen(SUITE_1)
        broken = kems.SecretKey(
            suite_id=SUITE_1,
            classical=secret_key.classical,
            post_quantum=secret_key.post_quantum,
            post_quantum_public=other_public.post_quantum,
        )
        with self.assertRaises(BackupError):
            kems.decapsulate(broken, ciphertext)


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class ConformanceTests(unittest.TestCase):
    """One vector per suite: the identifiers and lengths its encoding must carry."""

    VECTORS = {
        SUITE_1: {
            "algorithms": (0x0001, 0x0002),
            "public_length": 1230,
            "ciphertext_length": 1134,
            "container_version": 1,
        },
        SUITE_2: {
            "algorithms": (0x0001, 0x0003),
            "public_length": 2287,
            "ciphertext_length": 4479,
            "container_version": 2,
        },
    }

    def test_each_suite_encodes_the_identifiers_and_lengths_its_vector_fixes(self):
        for suite_id, vector in self.VECTORS.items():
            with self.subTest(suite=suite_id):
                suite = kems.suite_for(suite_id)
                public_key, secret_key = kems.keygen(suite_id)
                ciphertext, _ = kems.encapsulate(public_key)
                encoded_public = encoding.encode_public(public_key)
                encoded_ciphertext = encoding.encode_ciphertext(ciphertext)
                self.assertEqual(len(encoded_public), vector["public_length"])
                self.assertEqual(len(encoded_ciphertext), vector["ciphertext_length"])
                self.assertEqual(encoding.algorithms_for(suite), vector["algorithms"])
                # The identifiers are in the bytes, not only in the table.
                self.assertEqual(
                    int.from_bytes(encoded_public[2:4], "big"), vector["algorithms"][0]
                )
                self.assertEqual(
                    int.from_bytes(encoded_public[40:42], "big"), vector["algorithms"][1]
                )
                container = container_module.seal(
                    b"wallet bytes", public_key, container_module.KIND_BACKUP
                )
                self.assertEqual(
                    container_format.parse_header(container)["version"],
                    vector["container_version"],
                )
                self.assertEqual(container_module.open_container(container, secret_key), b"wallet bytes")


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class NothingAboveTheSuiteMovesTests(unittest.TestCase):
    def test_the_claim_is_byte_identical_inside_both_suites(self):
        claim = a_claim()
        blobs = []
        for suite_id in (SUITE_1, SUITE_2):
            public_key, secret_key = kems.keygen(suite_id)
            container = container_module.seal(
                claim_module.wrap(b"wallet bytes", claim), public_key, container_module.KIND_BACKUP
            )
            envelope = container_module.open_container(container, secret_key)
            read_back, _payload = claim_module.unwrap(envelope)
            blobs.append(claim_module.encode_claim(read_back))
        self.assertEqual(blobs[0], blobs[1])
        self.assertEqual(blobs[0], claim_module.encode_claim(claim))

    def test_the_restore_check_reports_the_same_thing_for_both_suites(self):
        claim = a_claim()
        restored = restorecheck.RestoredWallet.from_dict(
            {
                "network": "testnet",
                "scanned_height": 80,
                "addresses": [
                    {
                        "index": 0,
                        "address": "SYNTH-PRIMARY-0001",
                        "balance_piconero": 500,
                        "outputs": [
                            {
                                "txid": TX1,
                                "index": 0,
                                "height": 60,
                                "amount_piconero": 500,
                                "amount_source": claim_module.AMOUNT_VISIBLE,
                            }
                        ],
                    }
                ],
            }
        )
        reports = []
        for suite_id in (SUITE_1, SUITE_2):
            public_key, secret_key = kems.keygen(suite_id)
            container = container_module.seal(
                claim_module.wrap(b"wallet bytes", claim), public_key, container_module.KIND_BACKUP
            )
            report = restorecheck.check_container(container, secret_key, restored, a_chain())
            reports.append(
                (report.status, [(check.name, check.ok) for check in report.checks])
            )
        self.assertEqual(reports[0], reports[1])
        self.assertEqual(reports[0][0], restorecheck.PASS)


if __name__ == "__main__":
    unittest.main()
