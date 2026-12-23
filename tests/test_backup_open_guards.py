# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""What `backup open` refuses before it writes anything.

Three guards, and each one is a way a backup file stops being the copy that
survives: opening a container that was not the one you expected, opening over
the top of an older recovery, and opening a file whose size says it is not one
of ours. None of them changes what a container is or how it is decrypted; they
decide only whether the command goes ahead.
"""

import contextlib
import io
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from xzprv import backup
from xzprv.backup import cli as backup_cli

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

WALLET_BYTES = b"this stands in for a wallet file" * 8


def _run(argv: list[str]) -> tuple[int, str]:
    """Run one backup command and keep its report for the assertion."""

    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = backup_cli.main(argv)
    return code, out.getvalue()


def _mode(path: Path) -> int:
    return path.stat().st_mode & 0o777


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class OpenGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.key = self.dir / "key.xzprv"
        self.public = self.dir / "key.pub"
        self.container = self.dir / "wallet.xzprv"
        self.source = self.dir / "wallet.bin"
        self.source.write_bytes(WALLET_BYTES)
        self.assertEqual(
            _run(["keygen", "--out", str(self.key), "--public-out", str(self.public)])[0], 0
        )
        self.assertEqual(
            _run(
                [
                    "seal",
                    "--to",
                    str(self.public),
                    "--in",
                    str(self.source),
                    "--out",
                    str(self.container),
                    "--kind",
                    "wallet",
                ]
            )[0],
            0,
        )
        described = json.loads(_run(["describe", "--in", str(self.container), "--json"])[1])
        self.fingerprint = described["sealed_to"]

    def open_to(self, target: Path, *extra: str) -> int:
        return _run(
            ["open", "--key", str(self.key), "--in", str(self.container), "--out", str(target), *extra]
        )[0]

    def test_the_expected_fingerprint_opens_and_is_reported(self):
        target = self.dir / "recovered.bin"
        code, report = _run(
            [
                "open",
                "--key",
                str(self.key),
                "--in",
                str(self.container),
                "--out",
                str(target),
                "--expect-fingerprint",
                self.fingerprint,
            ]
        )
        self.assertEqual(code, 0)
        self.assertEqual(target.read_bytes(), WALLET_BYTES)
        self.assertEqual(_mode(target), 0o600)
        self.assertIn(self.fingerprint, report)

    def test_a_different_fingerprint_refuses_and_writes_nothing(self):
        target = self.dir / "recovered.bin"
        code, _ = _run(
            [
                "open",
                "--key",
                str(self.key),
                "--in",
                str(self.container),
                "--out",
                str(target),
                "--expect-fingerprint",
                "0" * 16,
            ]
        )
        self.assertEqual(code, 1)
        self.assertFalse(target.exists())

    def test_an_existing_output_is_not_overwritten_without_force(self):
        target = self.dir / "recovered.bin"
        target.write_bytes(b"an older recovery")
        self.assertEqual(self.open_to(target), 1)
        self.assertEqual(target.read_bytes(), b"an older recovery")
        self.assertEqual(self.open_to(target, "--force"), 0)
        self.assertEqual(target.read_bytes(), WALLET_BYTES)

    def test_a_container_over_the_size_bound_is_refused_before_it_is_read(self):
        target = self.dir / "recovered.bin"
        with mock.patch.object(backup.container, "MAX_CONTAINER_SIZE", 8):
            code = self.open_to(target)
        self.assertEqual(code, 1)
        self.assertFalse(target.exists())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
