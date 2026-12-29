# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The shipped sealed backup: it round trips, an old container opens, and a
tampered one does not.

Three claims are the reason this file exists, and each has a test that can fail:

* a backup this build writes opens again, and says which format it is;
* a container written by the reference implementation before this code shipped
  still opens here, byte for byte, which is what backward compatibility means
  when the format did not change;
* a container that was altered does not open, including the case that matters:
  the classical half of the key agreement rewritten with an X25519 key whose
  secret the attacker holds.

The legacy container in ``tests/data/backup-v1-legacy.json`` was produced by
``xzprv_pq.vault.seal`` in xzprv-pq on the ``vault-ml-kem`` branch at commit
c134dfc. It is test data, never a real key, and it is not regenerated here: a
fixture that this code produced would prove nothing about the other
implementation.
"""

import builtins
import hashlib
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from xzprv import backup
from xzprv.backup import encoding, errors, format as container_format, hybrid, kems, keys
from xzprv.cli import main as cli_main

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import x25519
except ImportError:  # pragma: no cover - a checkout without the backup extra
    serialization = None
    x25519 = None

try:
    hybrid.libraries()
    _KEY_AGREEMENT_AVAILABLE = True
except backup.BackupUnavailable:  # pragma: no cover - a checkout without the extra
    _KEY_AGREEMENT_AVAILABLE = False

ROOT = Path(__file__).resolve().parent.parent
LEGACY = ROOT / "tests" / "data" / "backup-v1-legacy.json"

HAVE_LIBRARIES = x25519 is not None and _KEY_AGREEMENT_AVAILABLE
NEEDS_EXTRA = "needs the backup extra: python3 -m pip install 'xzprv[backup]'"

BACKUP_BYTES = bytes(range(256)) * 16
WALLET_BYTES = b'{"format":"xzprv-wallet-export","version":1,"address":"SYNTH-WALLET-0001"}'


def legacy_fixture() -> dict:
    return json.loads(LEGACY.read_text(encoding="utf-8"))


def legacy_secret_key() -> hybrid.KemSecretKey:
    data = legacy_fixture()["secret_key"]
    return hybrid.KemSecretKey(
        classical=bytes.fromhex(data["classical_hex"]),
        post_quantum=bytes.fromhex(data["post_quantum_hex"]),
        post_quantum_public=bytes.fromhex(data["post_quantum_public_hex"]),
    )


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class LegacyContainerTests(unittest.TestCase):
    """A container written before this code shipped still opens."""

    def setUp(self) -> None:
        self.fixture = legacy_fixture()
        self.container = bytes.fromhex(self.fixture["container_hex"])
        self.plaintext = bytes.fromhex(self.fixture["plaintext_hex"])
        self.secret_key = legacy_secret_key()

    def test_the_fixture_is_the_container_it_claims_to_be(self) -> None:
        self.assertEqual(len(self.container), self.fixture["container_bytes"])
        self.assertEqual(
            hashlib.sha256(self.container).hexdigest(), self.fixture["container_sha256"]
        )

    def test_an_old_backup_still_opens_byte_for_byte(self) -> None:
        recovered = backup.open_container(self.container, self.secret_key, backup.KIND_BACKUP)
        self.assertEqual(recovered, self.plaintext)

    def test_the_old_container_says_which_format_it_is(self) -> None:
        described = backup.describe(self.container)
        self.assertEqual(described["format"], "xzprv-sealed-v1")
        self.assertEqual(described["format_version"], 1)
        self.assertEqual(described["kind"], "backup")
        self.assertEqual(described["payload_bytes"], len(self.plaintext))

    def test_the_old_container_is_still_format_one_and_opens_unchanged(self) -> None:
        # Version 2 exists for a second key-agreement suite, but a container
        # written before it is still version 1, still parses as version 1, and
        # opens under the same reader: the new version is a branch on a header
        # byte, not a rewrite of the old one.
        self.assertEqual(
            backup.FORMATS, {1: "xzprv-sealed-v1", 2: "xzprv-sealed-v2"}
        )
        self.assertEqual(
            container_format.parse_header(self.container)["format"], backup.FORMAT_NAME
        )
        self.assertEqual(
            container_format.parse_header(self.container)["version"], backup.FORMAT_VERSION
        )

    def test_the_old_container_does_not_open_under_another_key(self) -> None:
        _, other = hybrid.kem_generate()
        with self.assertRaises(backup.BackupError):
            backup.open_container(self.container, other)

    def test_the_old_container_is_not_opened_as_a_wallet(self) -> None:
        with self.assertRaises(backup.BackupError) as caught:
            backup.open_container(self.container, self.secret_key, backup.KIND_WALLET)
        self.assertIn("holds a backup", str(caught.exception))

    def test_the_composite_encoding_from_the_reference_parses_and_reencodes(self) -> None:
        # The public key in the fixture was encoded by the reference implementation.
        # This parser has to read it and write back the same bytes, which is the
        # encoding compatibility the container rests on.
        raw = bytes.fromhex(self.fixture["public_key_composite_hex"])
        self.assertEqual(encoding.encode_kem_public(encoding.decode_kem_public(raw)), raw)

    def test_the_fixture_names_where_it_came_from(self) -> None:
        self.assertIn("xzprv-pq", self.fixture["produced_by"])
        self.assertIn("c134dfc", self.fixture["produced_by"])


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class RoundTripTests(unittest.TestCase):
    def setUp(self) -> None:
        self.public_key, self.secret_key = hybrid.kem_generate()

    def test_a_new_backup_round_trips_byte_for_byte(self) -> None:
        container = backup.seal(BACKUP_BYTES, self.public_key, backup.KIND_BACKUP)
        self.assertEqual(
            backup.open_container(container, self.secret_key, backup.KIND_BACKUP), BACKUP_BYTES
        )

    def test_a_new_container_records_its_format(self) -> None:
        container = backup.seal(BACKUP_BYTES, self.public_key, backup.KIND_BACKUP)
        self.assertEqual(container[8], backup.FORMAT_VERSION)
        described = backup.describe(container)
        self.assertEqual(described["format"], backup.FORMAT_NAME)
        self.assertEqual(described["format_version"], backup.FORMAT_VERSION)
        self.assertEqual(described["kind"], "backup")

    def test_the_version_the_writer_stamps_is_one_the_reader_lists(self) -> None:
        self.assertIn(backup.FORMAT_VERSION, backup.FORMATS)
        self.assertEqual(backup.FORMATS[backup.FORMAT_VERSION], backup.FORMAT_NAME)

    def test_an_empty_file_round_trips(self) -> None:
        container = backup.seal(b"", self.public_key, backup.KIND_BACKUP)
        self.assertEqual(backup.open_container(container, self.secret_key), b"")

    def test_a_wallet_file_round_trips(self) -> None:
        container = backup.seal(WALLET_BYTES, self.public_key, backup.KIND_WALLET)
        self.assertEqual(
            backup.open_container(container, self.secret_key, backup.KIND_WALLET), WALLET_BYTES
        )

    def test_the_container_carries_no_part_of_the_plaintext(self) -> None:
        container = backup.seal(WALLET_BYTES, self.public_key, backup.KIND_WALLET)
        self.assertNotIn(WALLET_BYTES, container)
        self.assertNotIn(b"SYNTH-WALLET-0001", container)

    def test_two_seals_of_one_file_are_different_containers(self) -> None:
        first = backup.seal(BACKUP_BYTES, self.public_key)
        second = backup.seal(BACKUP_BYTES, self.public_key)
        self.assertNotEqual(first, second)
        self.assertNotEqual(first[backup.HEADER_LENGTH :], second[backup.HEADER_LENGTH :])
        self.assertEqual(backup.open_container(first, self.secret_key), BACKUP_BYTES)
        self.assertEqual(backup.open_container(second, self.secret_key), BACKUP_BYTES)

    def test_the_overhead_is_the_documented_constant(self) -> None:
        container = backup.seal(BACKUP_BYTES, self.public_key)
        self.assertEqual(len(container), len(BACKUP_BYTES) + backup.overhead_bytes())
        self.assertEqual(backup.overhead_bytes(), 2412)
        self.assertEqual(backup.HEADER_LENGTH, 2396)

    def test_the_header_lengths_match_the_composite_encoding(self) -> None:
        self.assertEqual(
            backup.HEADER_LENGTH,
            8 + 4 + 4 + encoding.KEM_PUBLIC_LENGTH + 4 + encoding.KEM_CIPHERTEXT_LENGTH + 12,
        )
        self.assertEqual(len(encoding.encode_kem_public(self.public_key)), 1230)
        ciphertext, _ = hybrid.kem_encapsulate(self.public_key)
        self.assertEqual(len(encoding.encode_kem_ciphertext(ciphertext)), 1134)

    def test_a_sealed_file_on_disk_round_trips(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "wallet.backup.xzprv"
            written = backup.seal_file(path, BACKUP_BYTES, self.public_key, backup.KIND_BACKUP)
            self.assertEqual(written["plaintext_bytes"], len(BACKUP_BYTES))
            self.assertEqual(written["container_bytes"], path.stat().st_size)
            self.assertEqual(written["overhead_bytes"], backup.overhead_bytes())
            self.assertEqual(written["format"], backup.FORMAT_NAME)
            self.assertEqual(written["format_version"], backup.FORMAT_VERSION)
            self.assertEqual(backup.open_file(path, self.secret_key, backup.KIND_BACKUP), BACKUP_BYTES)

    def test_describe_reads_the_header_without_a_key(self) -> None:
        container = backup.seal(BACKUP_BYTES, self.public_key, backup.KIND_BACKUP)
        described = backup.describe(container)
        self.assertEqual(described["kind"], "backup")
        self.assertEqual(described["aead"], "AES-256-GCM")
        self.assertEqual(described["key_derivation"], "HKDF-SHA256")
        self.assertEqual(described["key_agreement"], "X25519 + ML-KEM-768")
        self.assertEqual(described["payload_bytes"], len(BACKUP_BYTES))
        self.assertEqual(described["container_bytes"], len(container))
        self.assertEqual(described["sealed_to"], backup.fingerprint(self.public_key))

    def test_a_wallet_container_is_not_opened_as_a_backup(self) -> None:
        container = backup.seal(WALLET_BYTES, self.public_key, backup.KIND_WALLET)
        with self.assertRaises(backup.BackupError) as caught:
            backup.open_container(container, self.secret_key, backup.KIND_BACKUP)
        self.assertIn("holds a wallet", str(caught.exception))

    def test_the_fingerprint_covers_both_halves(self) -> None:
        other_public, _ = hybrid.kem_generate()
        self.assertEqual(backup.fingerprint(self.public_key), backup.fingerprint(self.public_key))
        self.assertNotEqual(backup.fingerprint(self.public_key), backup.fingerprint(other_public))
        fingerprint = backup.fingerprint(self.public_key)
        self.assertEqual(len(fingerprint), 79)
        self.assertEqual(len(fingerprint.split(" ")), 16)
        self.assertEqual(fingerprint, fingerprint.upper())

    def test_the_fingerprint_is_the_hash_of_the_composite_encoding(self) -> None:
        expected = hashlib.sha256(encoding.encode_kem_public(self.public_key)).hexdigest().upper()
        self.assertEqual(backup.fingerprint(self.public_key), " ".join(
            expected[index : index + 4] for index in range(0, len(expected), 4)
        ))

    def test_the_payload_is_decrypted_through_a_view_and_not_a_copy(self) -> None:
        # A container carries up to 64 MiB, and slicing it to strip the header
        # copied the whole payload a second time before the tag was checked.
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM

        seen: dict = {}
        real = AESGCM.decrypt

        def spy(self_, nonce, data, associated_data):
            seen["data"] = data
            return real(self_, nonce, data, associated_data)

        container = backup.seal(BACKUP_BYTES, self.public_key, backup.KIND_BACKUP)
        with mock.patch.object(AESGCM, "decrypt", spy):
            self.assertEqual(
                backup.open_container(container, self.secret_key, backup.KIND_BACKUP), BACKUP_BYTES
            )
        self.assertIsInstance(seen["data"], memoryview)
        self.assertIs(seen["data"].obj, container)

    def test_a_file_larger_than_the_limit_is_refused(self) -> None:
        too_big = b"\x00" * (backup.MAX_PAYLOAD + 1)
        with self.assertRaises(backup.BackupError) as caught:
            backup.seal(too_big, self.public_key)
        self.assertIn("MiB", str(caught.exception))


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class RefusalTests(unittest.TestCase):
    def setUp(self) -> None:
        self.public_key, self.secret_key = hybrid.kem_generate()
        self.container = backup.seal(BACKUP_BYTES, self.public_key, backup.KIND_BACKUP)

    def _flip(self, offset: int) -> bytes:
        data = bytearray(self.container)
        data[offset] ^= 0x01
        return bytes(data)

    def test_a_flipped_ciphertext_byte_is_refused(self) -> None:
        with self.assertRaises(backup.BackupError):
            backup.open_container(self._flip(backup.HEADER_LENGTH + 100), self.secret_key)

    def test_a_flipped_tag_byte_is_refused(self) -> None:
        with self.assertRaises(backup.BackupError):
            backup.open_container(self._flip(len(self.container) - 1), self.secret_key)

    def test_a_flipped_nonce_is_refused(self) -> None:
        with self.assertRaises(backup.BackupError):
            backup.open_container(self._flip(backup.HEADER_LENGTH - 1), self.secret_key)

    def test_a_relabelled_kind_is_refused(self) -> None:
        data = bytearray(self.container)
        self.assertEqual(data[9], backup.KIND_BACKUP)
        data[9] = backup.KIND_WALLET
        with self.assertRaises(backup.BackupError):
            backup.open_container(bytes(data), self.secret_key)

    def test_a_truncated_container_is_refused(self) -> None:
        for cut in (1, backup.TAG_SIZE, backup.HEADER_LENGTH, len(self.container) - 1):
            with self.assertRaises(backup.BackupError, msg=f"cut at {cut}"):
                backup.open_container(self.container[:cut], self.secret_key)

    def test_extra_trailing_bytes_do_not_open(self) -> None:
        with self.assertRaises(backup.BackupError):
            backup.open_container(self.container + b"\x00", self.secret_key)

    def test_a_wrong_magic_is_refused(self) -> None:
        with self.assertRaises(backup.BackupError) as caught:
            backup.open_container(self._flip(0), self.secret_key)
        self.assertIn("magic", str(caught.exception))

    def test_an_unknown_version_is_refused_by_number(self) -> None:
        data = bytearray(self.container)
        data[8] = 0x03
        with self.assertRaises(backup.BackupError) as caught:
            backup.open_container(bytes(data), self.secret_key)
        self.assertIn("unsupported container version: 3", str(caught.exception))
        self.assertIn("xzprv-sealed-v1", str(caught.exception))

    def test_an_unknown_key_derivation_is_refused(self) -> None:
        data = bytearray(self.container)
        data[10] = 0x7F
        with self.assertRaises(backup.BackupError):
            backup.open_container(bytes(data), self.secret_key)

    def test_an_unknown_aead_identifier_is_refused(self) -> None:
        data = bytearray(self.container)
        data[11] = 0x7F
        with self.assertRaises(backup.BackupError):
            backup.open_container(bytes(data), self.secret_key)

    def test_an_unknown_kind_is_refused(self) -> None:
        data = bytearray(self.container)
        data[9] = 0x7F
        with self.assertRaises(backup.BackupError):
            backup.open_container(bytes(data), self.secret_key)

    def test_a_wrong_recipient_key_is_refused_with_a_clear_reason(self) -> None:
        _, other_secret = hybrid.kem_generate()
        with self.assertRaises(backup.BackupError) as caught:
            backup.open_container(self.container, other_secret)
        self.assertIn("different recipient key", str(caught.exception))

    def test_a_wrong_public_key_length_is_refused(self) -> None:
        data = bytearray(self.container)
        data[12:16] = (1229).to_bytes(4, "big")
        with self.assertRaises(backup.BackupError) as caught:
            backup.open_container(bytes(data), self.secret_key)
        self.assertIn("KEM public key length", str(caught.exception))

    def test_a_wrong_ciphertext_length_is_refused(self) -> None:
        data = bytearray(self.container)
        data[1246:1250] = (1133).to_bytes(4, "big")
        with self.assertRaises(backup.BackupError) as caught:
            backup.open_container(bytes(data), self.secret_key)
        self.assertIn("KEM ciphertext length", str(caught.exception))

    def test_a_mislabelled_algorithm_inside_the_encoding_is_refused(self) -> None:
        data = bytearray(self.container)
        # The first algorithm identifier inside the KEM ciphertext: relabel the
        # classical half as ML-KEM, which the parser must refuse.
        offset = 16 + encoding.KEM_PUBLIC_LENGTH + 4 + 2
        data[offset : offset + 2] = b"\x00\x02"
        with self.assertRaises(backup.BackupError):
            backup.open_container(bytes(data), self.secret_key)

    def test_a_container_whose_x25519_half_is_not_a_point_is_a_refusal(self) -> None:
        """An all-zero classical half is a well-formed encoding, so it gets through.

        The header parses, because the field is 32 bytes and the encoding is
        canonical; the key agreement is the first place that refuses it. That
        refusal used to escape as a ValueError, which the command line does not
        catch, so a file a stranger sent could end in a traceback rather than in
        a refusal.
        """

        parsed = container_format.parse_header(self.container)
        hostile = hybrid.KemCiphertext(
            classical=b"\x00" * hybrid.X25519_PUBLIC_LENGTH,
            post_quantum=parsed["kem_ciphertext"].post_quantum,
        )
        encoded = encoding.encode_kem_ciphertext(hostile)
        rebuilt = (
            self.container[: backup.HEADER_LENGTH - backup.NONCE_SIZE - len(encoded)]
            + encoded
            + self.container[backup.HEADER_LENGTH - backup.NONCE_SIZE :]
        )
        self.assertEqual(len(rebuilt), len(self.container))
        with self.assertRaises(backup.BackupError) as caught:
            backup.open_container(rebuilt, self.secret_key)
        self.assertIn("key agreement", str(caught.exception))

    def test_a_public_key_whose_x25519_half_is_not_a_point_is_a_refusal(self) -> None:
        # The same refusal on the sealing side, where the key came from a file
        # somebody sent: `seal` must say so rather than raise ValueError.
        hostile = hybrid.KemPublicKey(
            classical=b"\x00" * hybrid.X25519_PUBLIC_LENGTH,
            post_quantum=self.public_key.post_quantum,
        )
        with self.assertRaises(backup.BackupError) as caught:
            backup.seal(BACKUP_BYTES, hostile, backup.KIND_BACKUP)
        self.assertIn("X25519", str(caught.exception))

    def test_a_rewritten_classical_half_does_not_open(self) -> None:
        """The harvest-now-decrypt-later case, driven as an attacker would.

        An attacker with a quantum computer recovers the classical shared secret
        from any X25519 public key it likes, so it can replace the classical
        component of the ciphertext with a fresh key it holds the secret for.
        The result is still a valid encoding of the same length. It must still
        not open, because the key also needs the ML-KEM half the attacker cannot
        touch, and that half is inside the transcript the secret is derived from.
        """

        parsed = container_format.parse_header(self.container)
        attacker_key = x25519.X25519PrivateKey.generate()
        attacker_public = attacker_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        rewritten = hybrid.KemCiphertext(
            classical=attacker_public,
            post_quantum=parsed["kem_ciphertext"].post_quantum,
        )
        encoded = encoding.encode_kem_ciphertext(rewritten)
        rebuilt = (
            self.container[: backup.HEADER_LENGTH - backup.NONCE_SIZE - len(encoded)]
            + encoded
            + self.container[backup.HEADER_LENGTH - backup.NONCE_SIZE :]
        )
        self.assertEqual(len(rebuilt), len(self.container))
        self.assertEqual(container_format.parse_header(rebuilt)["kem_ciphertext"], rewritten)
        with self.assertRaises(backup.BackupError):
            backup.open_container(rebuilt, self.secret_key)

    def test_a_rewritten_classical_half_of_the_public_key_does_not_open(self) -> None:
        # The other place a classical half can be rewritten: the recipient key in
        # the header. The recipient check compares the ML-KEM half, so this gets
        # past it and has to be stopped by the key derivation and the tag.
        parsed = container_format.parse_header(self.container)
        attacker_key = x25519.X25519PrivateKey.generate()
        attacker_public = attacker_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        rewritten = hybrid.KemPublicKey(
            classical=attacker_public, post_quantum=parsed["kem_public"].post_quantum
        )
        encoded = encoding.encode_kem_public(rewritten)
        rebuilt = self.container[:16] + encoded + self.container[16 + len(encoded) :]
        self.assertEqual(len(rebuilt), len(self.container))
        with self.assertRaises(backup.BackupError):
            backup.open_container(rebuilt, self.secret_key)


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class KeyFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.public_key, self.secret_key = hybrid.kem_generate()

    def test_a_key_file_whose_public_half_is_not_its_own_is_refused_as_damaged(self) -> None:
        # Before this check the file was accepted, and the failure surfaced later
        # as "this container is sealed to a different recipient key" on a backup
        # that was sealed to exactly that key. The wrong diagnosis is the harm:
        # it sends the owner looking for another copy of a file that is fine.
        blob = bytearray(keys.encode_secret_key(self.secret_key))
        blob[-1] ^= 0x01
        with self.assertRaises(backup.BackupError) as caught:
            keys.decode_secret_key(bytes(blob))
        self.assertIn("damaged", str(caught.exception))

    def test_a_secret_key_whose_public_half_is_not_its_own_is_refused(self) -> None:
        other_public, _other_secret = hybrid.kem_generate()
        with self.assertRaises(ValueError):
            hybrid.KemSecretKey(
                classical=self.secret_key.classical,
                post_quantum=self.secret_key.post_quantum,
                post_quantum_public=other_public.post_quantum,
            )

    def test_the_public_key_a_key_file_yields_is_the_one_inside_its_secret(self) -> None:
        exported = hybrid.public_key_of(self.secret_key)
        self.assertEqual(exported.post_quantum, self.secret_key.post_quantum_public)
        self.assertEqual(
            exported.post_quantum,
            self.secret_key.post_quantum[
                hybrid.ML_KEM_768_EK_OFFSET : hybrid.ML_KEM_768_EK_OFFSET
                + hybrid.ML_KEM_768_PUBLIC_LENGTH
            ],
        )

    def test_a_key_file_round_trips(self) -> None:
        blob = keys.encode_secret_key(self.secret_key)
        read_back = keys.decode_secret_key(blob)
        self.assertEqual(read_back.suite_id, kems.SUITE_X25519_ML_KEM_768)
        self.assertEqual(read_back.classical, self.secret_key.classical)
        self.assertEqual(read_back.post_quantum, self.secret_key.post_quantum)
        self.assertEqual(read_back.post_quantum_public, self.secret_key.post_quantum_public)

    def test_the_key_file_is_the_documented_length(self) -> None:
        blob = keys.encode_secret_key(self.secret_key)
        self.assertEqual(len(blob), keys.SECRET_FILE_LENGTH)
        self.assertEqual(keys.SECRET_FILE_LENGTH, 3628)
        self.assertEqual(keys.SECRET_FILE_LENGTH, 11 + 1 + 32 + 2400 + 1184)

    def test_a_key_file_of_the_wrong_length_is_refused(self) -> None:
        blob = keys.encode_secret_key(self.secret_key)
        with self.assertRaises(backup.BackupError) as caught:
            keys.decode_secret_key(blob[:-1])
        self.assertIn("expected 3628 bytes", str(caught.exception))

    def test_a_key_file_with_the_wrong_magic_is_refused(self) -> None:
        blob = bytearray(keys.encode_secret_key(self.secret_key))
        blob[0] ^= 0x01
        with self.assertRaises(backup.BackupError):
            keys.decode_secret_key(bytes(blob))

    def test_a_key_file_from_a_future_version_is_refused(self) -> None:
        blob = bytearray(keys.encode_secret_key(self.secret_key))
        blob[len(keys.MAGIC)] = 0x03
        with self.assertRaises(backup.BackupError) as caught:
            keys.decode_secret_key(bytes(blob))
        self.assertIn("version 3", str(caught.exception))
        self.assertIn("versions 1 and 2", str(caught.exception))

    def test_the_public_key_text_form_round_trips(self) -> None:
        text = keys.export_public_key(self.public_key)
        self.assertTrue(text.startswith(keys.PUBLIC_KEY_HEADER + "\n"))
        self.assertEqual(keys.import_public_key(text), self.public_key)

    def test_a_bare_base64_body_is_accepted(self) -> None:
        text = keys.export_public_key(self.public_key).splitlines()[1]
        self.assertEqual(keys.import_public_key(text), self.public_key)

    def test_a_wrapped_base64_body_is_accepted(self) -> None:
        # base64 from a mail client, `base64`, or any tool that wraps at 64 or 76
        # columns is the same key; validate=True refused it as "not a public key".
        text = keys.export_public_key(self.public_key).splitlines()[1]
        wrapped = "\n".join(text[index : index + 64] for index in range(0, len(text), 64))
        self.assertIn("\n", wrapped)
        self.assertEqual(keys.import_public_key(wrapped), self.public_key)

    def test_the_raw_composite_encoding_is_accepted(self) -> None:
        raw = encoding.encode_kem_public(self.public_key)
        self.assertEqual(keys.import_public_key(raw), self.public_key)

    def test_a_public_key_that_is_not_a_key_is_refused(self) -> None:
        with self.assertRaises(backup.BackupError):
            keys.import_public_key("this is not a public key")
        with self.assertRaises(backup.BackupError):
            keys.import_public_key(b"")

    def test_a_truncated_public_key_is_refused(self) -> None:
        raw = encoding.encode_kem_public(self.public_key)[:-1]
        with self.assertRaises(backup.BackupError):
            keys.import_public_key(raw)


class DependencyTests(unittest.TestCase):
    def test_a_missing_library_names_the_extra_that_installs_it(self) -> None:
        real_import = builtins.__import__

        def refuse(name, *args, **kwargs):
            if name.startswith("pqcrypto"):
                raise ImportError("No module named 'pqcrypto'")
            return real_import(name, *args, **kwargs)

        with mock.patch.object(builtins, "__import__", refuse):
            with self.assertRaises(backup.BackupUnavailable) as caught:
                hybrid.libraries()
        self.assertIn("xzprv[backup]", str(caught.exception))
        self.assertIn("ML-KEM-768", str(caught.exception))

    def test_a_python_install_is_told_what_to_install(self) -> None:
        with mock.patch.object(sys, "frozen", False, create=True):
            hint = errors.install_hint()
        self.assertEqual(hint, "Install it with: python3 -m pip install 'xzprv[backup]'")
        self.assertNotIn("desktop build", hint)

    def test_a_frozen_build_is_not_told_to_install_anything(self) -> None:
        # The one-file desktop binary carries its own Python and never reads a
        # package installed on the machine, so `pip install` is advice its user
        # cannot follow. What it says instead has to be true of that build and
        # point at the route that does work.
        with mock.patch.object(sys, "frozen", True, create=True):
            hint = errors.install_hint()
        self.assertIn("desktop build does not carry the sealed backup", hint)
        self.assertIn("xzprv[backup]", hint)

    def test_the_missing_library_message_is_the_frozen_one_in_a_frozen_build(self) -> None:
        real_import = builtins.__import__

        def refuse(name, *args, **kwargs):
            if name.startswith("pqcrypto"):
                raise ImportError("No module named 'pqcrypto'")
            return real_import(name, *args, **kwargs)

        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(
            builtins, "__import__", refuse
        ):
            with self.assertRaises(backup.BackupUnavailable) as caught:
                hybrid.libraries()
        message = str(caught.exception)
        self.assertIn("desktop build does not carry the sealed backup", message)
        self.assertIn("ML-KEM-768", message)

    @unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
    def test_reading_a_header_needs_no_key_material(self) -> None:
        # A checkout without the extra can still say what a container is, which
        # is the check a person runs before installing anything.
        public_key, secret_key = hybrid.kem_generate()
        container = backup.seal(BACKUP_BYTES, public_key, backup.KIND_BACKUP)
        self.assertEqual(backup.describe(container)["format"], backup.FORMAT_NAME)


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class CommandLineTests(unittest.TestCase):
    def _run(self, argv):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli_main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_keygen_writes_a_key_file_and_a_public_key(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            key_path = Path(directory) / "backup.key"
            public_path = Path(directory) / "backup.pub"
            code, out, _ = self._run(
                ["backup", "keygen", "--out", str(key_path), "--public-out", str(public_path)]
            )
            self.assertEqual(code, 0)
            self.assertEqual(key_path.stat().st_size, keys.SECRET_FILE_LENGTH)
            self.assertIn(keys.PUBLIC_KEY_HEADER, public_path.read_text(encoding="utf-8"))
            self.assertIn("fingerprint", out)

    def test_keygen_refuses_to_replace_a_suite_two_key_file(self) -> None:
        """The guard used to recognise an existing key file by its length, and a
        suite 2 key file is not SECRET_FILE_LENGTH bytes. A default keygen then
        replaced one without --force, which orphans every container sealed to it.
        The file is recognised by its magic now, so it survives byte for byte."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key_path = root / "suite2.key"
            code, _, _ = self._run(
                ["backup", "keygen", "--out", str(key_path), "--suite", "x25519-hqc-128"]
            )
            self.assertEqual(code, 0)
            before = key_path.read_bytes()
            self.assertNotEqual(len(before), keys.SECRET_FILE_LENGTH)

            code, _, err = self._run(["backup", "keygen", "--out", str(key_path)])
            self.assertEqual(code, 1, err)
            self.assertIn("already holds a key file", err)
            self.assertEqual(key_path.read_bytes(), before)

            # --force is the way through, and only --force
            code, _, _ = self._run(["backup", "keygen", "--out", str(key_path), "--force"])
            self.assertEqual(code, 0)
            self.assertNotEqual(key_path.read_bytes(), before)

    def test_pubkey_prints_the_public_key_of_a_suite_two_key_file(self) -> None:
        """`keygen --suite` writes suite 2 key files, and `pubkey` read one with
        the suite 1 helper: it took the 2,241-byte HQC public half for a damaged
        ML-KEM-768 one and the command died with a ValueError traceback."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key_path, public_path = root / "suite2.key", root / "suite2.pub"
            code, _, _ = self._run(
                ["backup", "keygen", "--out", str(key_path), "--suite", "x25519-hqc-128"]
            )
            self.assertEqual(code, 0)
            code, out, _ = self._run(
                ["backup", "pubkey", "--key", str(key_path), "--out", str(public_path)]
            )
            self.assertEqual(code, 0)
            header = public_path.read_text(encoding="utf-8").splitlines()[0]
            self.assertTrue(header.startswith(keys.PUBLIC_KEY_HEADER_2), header)
            self.assertIn("suite=2", header)
            self.assertIn("x25519-hqc-128", header)
            self.assertIn("fingerprint", out)

    def test_seal_open_and_describe_through_the_command_line(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key_path, public_path = root / "backup.key", root / "backup.pub"
            source, container, recovered = root / "wallet.json", root / "wallet.xzprv", root / "out.json"
            self._run(["backup", "keygen", "--out", str(key_path), "--public-out", str(public_path)])
            source.write_bytes(WALLET_BYTES)

            code, out, _ = self._run(
                ["backup", "seal", "--to", str(public_path), "--in", str(source), "--out", str(container)]
            )
            self.assertEqual(code, 0)
            self.assertIn("xzprv-sealed-v1", out)

            code, out, _ = self._run(["backup", "describe", "--in", str(container), "--json"])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out)["format"], backup.FORMAT_NAME)

            code, _, _ = self._run(
                ["backup", "open", "--key", str(key_path), "--in", str(container), "--out", str(recovered)]
            )
            self.assertEqual(code, 0)
            self.assertEqual(recovered.read_bytes(), WALLET_BYTES)

    def test_the_command_line_refuses_a_tampered_container(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key_path, public_path = root / "backup.key", root / "backup.pub"
            container, recovered = root / "wallet.xzprv", root / "out.json"
            self._run(["backup", "keygen", "--out", str(key_path), "--public-out", str(public_path)])
            code, _, _ = self._run(
                [
                    "backup",
                    "seal",
                    "--to",
                    str(public_path),
                    "--in",
                    str(public_path),
                    "--out",
                    str(container),
                ]
            )
            self.assertEqual(code, 0)
            data = bytearray(container.read_bytes())
            data[backup.HEADER_LENGTH + 10] ^= 0x01
            container.write_bytes(bytes(data))
            code, _, err = self._run(
                ["backup", "open", "--key", str(key_path), "--in", str(container), "--out", str(recovered)]
            )
            self.assertEqual(code, 1)
            self.assertIn("refused", err)
            self.assertFalse(recovered.exists())

    def test_the_command_line_needs_a_subcommand(self) -> None:
        code, out, _ = self._run(["backup"])
        self.assertEqual(code, 2)
        self.assertIn("keygen", out)

    def test_the_command_line_lists_the_commands(self) -> None:
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit):
            cli_main(["backup", "--help"])


class WithoutTheExtraTests(unittest.TestCase):
    """What still works on a checkout that has not installed the extra.

    Reading a container's header and reading a key file are byte work, not key
    agreement: no library is needed, which is what makes "describe this before
    you install anything" a real answer.
    """

    def test_a_container_header_is_readable_with_no_key_material(self) -> None:
        container = bytes.fromhex(legacy_fixture()["container_hex"])
        described = backup.describe(container)
        self.assertEqual(described["format"], backup.FORMAT_NAME)
        self.assertEqual(described["kind"], "backup")
        self.assertEqual(described["payload_bytes"], len(bytes.fromhex(legacy_fixture()["plaintext_hex"])))

    def test_a_key_file_is_readable_with_no_key_material(self) -> None:
        # The stored public half has to be the one inside the ML-KEM secret key,
        # so this synthetic file carries it where FIPS 203 puts it rather than
        # three unrelated runs of bytes.
        public = b"\x03" * hybrid.ML_KEM_768_PUBLIC_LENGTH
        secret = (
            b"\x02" * hybrid.ML_KEM_768_EK_OFFSET
            + public
            + b"\x02" * (hybrid.ML_KEM_768_SECRET_LENGTH - hybrid.ML_KEM_768_EK_OFFSET - hybrid.ML_KEM_768_PUBLIC_LENGTH)
        )
        blob = b"".join(
            (
                keys.MAGIC,
                bytes([keys.VERSION]),
                b"\x01" * 32,
                secret,
                public,
            )
        )
        secret_key = keys.decode_secret_key(blob)
        self.assertEqual(len(secret_key.classical), 32)
        self.assertEqual(keys.encode_secret_key(secret_key), blob)

    def test_public_key_of_refuses_a_key_whose_parts_do_not_belong_together(self) -> None:
        """The suite's public key derivation skipped the check the key agreement
        makes, so a key with a half of the wrong length reached the X25519
        library and came back as a bare ValueError instead of this package's
        refusal."""
        secret_key = kems.SecretKey(
            suite_id=kems.SUITE_X25519_ML_KEM_768,
            classical=b"\x01" * 31,
            post_quantum=b"\x02" * hybrid.ML_KEM_768_SECRET_LENGTH,
            post_quantum_public=b"\x03" * hybrid.ML_KEM_768_PUBLIC_LENGTH,
        )
        with self.assertRaises(backup.BackupError) as caught:
            kems.public_key_of(secret_key)
        self.assertIn("X25519 secret key", str(caught.exception))

    def test_a_container_that_is_not_one_is_refused_with_no_key_material(self) -> None:
        with self.assertRaises(backup.BackupError):
            backup.describe(b"not a container")

    def test_the_old_secret_key_type_prints_no_key_material(self) -> None:
        """A frozen dataclass prints every field unless told not to, and this is
        the type the restore scripts and the container layer still use. Its repr
        used to carry the X25519 secret and the whole ML-KEM secret key, so a
        traceback or a log line was enough to print one."""
        secret_key = legacy_secret_key()
        printed = repr(secret_key)
        self.assertNotIn("classical=", printed)
        self.assertNotIn("post_quantum=", printed)
        self.assertIn("post_quantum_public=", printed)
        self.assertNotIn(repr(secret_key.classical), printed)
        self.assertNotIn(repr(secret_key.post_quantum), printed)
        self.assertNotIn(repr(secret_key.classical), str(secret_key))
        self.assertNotIn(repr(secret_key.post_quantum), f"{secret_key}")




if __name__ == "__main__":
    unittest.main()
