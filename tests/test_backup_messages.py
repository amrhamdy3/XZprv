# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Refusals that name what is actually wrong.

Every one of these fails closed already. What they have in common is the message:
each named a cause that was not the cause, and a refusal is what a user has to act
on, so a message that sends them to the wrong place costs them the recovery.
"""

import unittest

from xzprv import backup

try:
    from cryptography.hazmat.primitives.asymmetric import x25519
except ImportError:  # pragma: no cover - a checkout without the backup extra
    x25519 = None

try:
    backup.hybrid.libraries()
    _KEY_AGREEMENT_AVAILABLE = True
except backup.BackupUnavailable:  # pragma: no cover - a checkout without the extra
    _KEY_AGREEMENT_AVAILABLE = False

HAVE_LIBRARIES = x25519 is not None and _KEY_AGREEMENT_AVAILABLE
NEEDS_EXTRA = "needs the backup extra: python3 -m pip install 'xzprv[backup]'"

BACKUP_BYTES = b"this stands in for a wallet file" * 4


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class VersionByteTests(unittest.TestCase):
    """A version byte that was altered is not a file naming a suite."""

    def setUp(self) -> None:
        self.public_key, self.secret_key = backup.hybrid.kem_generate()
        self.container = backup.seal(BACKUP_BYTES, self.public_key, backup.KIND_BACKUP)

    def test_a_version_1_container_relabelled_as_version_2_names_the_version_byte(self):
        data = bytearray(self.container)
        data[8] = backup.format.FORMAT_VERSION_2
        with self.assertRaises(backup.BackupError) as caught:
            backup.open_container(bytes(data), self.secret_key)
        message = str(caught.exception)
        self.assertIn("version byte", message)
        self.assertIn("altered", message)


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class Version2TruncationTests(unittest.TestCase):
    """A cut inside the key material is not a cut inside the nonce."""

    def setUp(self) -> None:
        self.public_key, self.secret_key = backup.kems.keygen(backup.kems.SUITE_X25519_HQC_128)
        self.container = backup.seal(BACKUP_BYTES, self.public_key, backup.KIND_BACKUP)
        self.header_length = backup.format.parse_header(self.container)["header_length"]

    def _refusal(self, cut: int) -> str:
        with self.assertRaises(backup.BackupError) as caught:
            backup.open_container(self.container[:cut], self.secret_key)
        return str(caught.exception)

    def test_a_cut_inside_the_public_key_says_truncated_key_material(self):
        message = self._refusal(12 + 1 + 4 + 100)
        self.assertIn("truncated key material", message)
        self.assertNotIn("truncated nonce", message)

    def test_a_cut_inside_the_ciphertext_says_truncated_key_material(self):
        message = self._refusal(self.header_length - 100)
        self.assertIn("truncated key material", message)
        self.assertNotIn("truncated nonce", message)

    def test_a_cut_inside_the_nonce_still_says_truncated_nonce(self):
        message = self._refusal(self.header_length - 4)
        self.assertIn("truncated", message)


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class Suite2KeyFileTests(unittest.TestCase):
    """Suite 2 cannot tell another key from a damaged one, and says so."""

    def test_a_suite_2_container_opened_with_another_key_names_both_causes(self):
        public, _ = backup.kems.keygen(backup.kems.SUITE_X25519_HQC_128)
        _, other_secret = backup.kems.keygen(backup.kems.SUITE_X25519_HQC_128)
        container = backup.seal(BACKUP_BYTES, public, backup.KIND_BACKUP)
        with self.assertRaises(backup.BackupError) as caught:
            backup.open_container(container, other_secret, backup.KIND_BACKUP)
        message = str(caught.exception)
        self.assertIn("different recipient key", message)
        self.assertIn("damaged", message)

    def test_a_suite_1_container_opened_with_another_key_names_only_the_key(self):
        public, _ = backup.hybrid.kem_generate()
        _, other_secret = backup.hybrid.kem_generate()
        container = backup.seal(BACKUP_BYTES, public, backup.KIND_BACKUP)
        with self.assertRaises(backup.BackupError) as caught:
            backup.open_container(container, other_secret, backup.KIND_BACKUP)
        message = str(caught.exception)
        self.assertIn("different recipient key", message)
        self.assertNotIn("damaged", message)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
