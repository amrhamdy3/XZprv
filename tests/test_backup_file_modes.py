# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""What a file the backup commands write is allowed to be readable by.

A key file opens every container sealed to its key, and `open` writes the
plaintext back out, which for a wallet backup is the wallet. Both are written by
`Path.write_bytes`, which asks the operating system for the default mode: 0o666
minus the umask, so 0o644 on a normal machine, world-readable. On any machine
with a second account, that is a copy of the key or of the wallet for anyone who
can list the directory.

These tests fail while the default mode is used and pass once the file is
created readable by its owner only.
"""

import contextlib
import io
import os
import unittest
from pathlib import Path
from unittest import mock
from tempfile import TemporaryDirectory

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

OWNER_ONLY = 0o600


def _run(argv: list[str]) -> int:
    """Run one backup command with its own report kept out of the test output."""

    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return backup_cli.main(argv)


def _mode(path: Path) -> int:
    return path.stat().st_mode & 0o777


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class SecretFileModeTests(unittest.TestCase):
    def test_keygen_writes_a_key_file_only_its_owner_can_read(self):
        with TemporaryDirectory() as raw:
            target = Path(raw) / "vault.key"
            self.assertEqual(_run(["keygen", "--out", str(target), "--json"]), 0)
            self.assertEqual(
                _mode(target),
                OWNER_ONLY,
                f"the secret key file is mode {oct(_mode(target))}, not {oct(OWNER_ONLY)}",
            )

    def test_open_writes_the_recovered_file_only_its_owner_can_read(self):
        with TemporaryDirectory() as raw:
            root = Path(raw)
            key = root / "vault.key"
            public = root / "vault.pub"
            source = root / "wallet.backup"
            container = root / "wallet.sealed"
            recovered = root / "wallet.recovered"
            source.write_bytes(b"the file inside the container")
            self.assertEqual(
                _run(
                    ["keygen", "--out", str(key), "--public-out", str(public), "--json"]
                ),
                0,
            )
            self.assertEqual(
                _run(
                    ["seal", "--to", str(public), "--in", str(source), "--out", str(container), "--json"]
                ),
                0,
            )
            self.assertEqual(
                _run(
                    ["open", "--key", str(key), "--in", str(container), "--out", str(recovered), "--json"]
                ),
                0,
            )
            self.assertEqual(recovered.read_bytes(), source.read_bytes())
            self.assertEqual(
                _mode(recovered),
                OWNER_ONLY,
                f"the recovered file is mode {oct(_mode(recovered))}, not {oct(OWNER_ONLY)}",
            )

    def test_a_looser_file_that_already_exists_is_tightened(self):
        with TemporaryDirectory() as raw:
            target = Path(raw) / "vault.key"
            target.write_bytes(b"an older key file somebody left here")
            os.chmod(target, 0o644)
            self.assertEqual(_run(["keygen", "--out", str(target), "--json"]), 0)
            self.assertEqual(
                _mode(target),
                OWNER_ONLY,
                f"an existing key file stayed at mode {oct(_mode(target))}",
            )

    def test_a_platform_without_fchmod_still_writes_an_owner_only_file(self):
        """Windows has no os.fchmod, and a missing attribute is not an OSError.

        A handler that caught only OSError would let AttributeError out of the
        write, after O_TRUNC had already emptied the file that was here.
        """

        with TemporaryDirectory() as raw:
            target = Path(raw) / "vault.key"
            target.write_bytes(b"an older key file somebody left here")
            os.chmod(target, 0o644)
            with mock.patch.object(backup_cli.os, "fchmod", side_effect=AttributeError("no fchmod")):
                backup_cli._write_owner_only(target, b"the secret")
            self.assertEqual(target.read_bytes(), b"the secret")
            self.assertEqual(
                _mode(target),
                OWNER_ONLY,
                f"a platform without fchmod left the file at mode {oct(_mode(target))}",
            )

    def test_a_write_that_fails_when_fchmod_fails_leaves_the_old_file_untouched(self):
        """A refused fchmod stops the write before a byte of it reaches the target.

        The target keeps what it held before, at the mode it had, and the
        temporary the bytes would have gone to is gone: there is no path at which
        a partial secret sits readable.
        """

        with TemporaryDirectory() as raw:
            target = Path(raw) / "vault.key"
            target.write_bytes(b"an older key file somebody left here")
            os.chmod(target, 0o644)
            with mock.patch.object(backup_cli.os, "fchmod", side_effect=OSError("refused")):
                with self.assertRaises(TypeError):
                    backup_cli._write_owner_only(target, "not bytes")
            self.assertEqual(target.read_bytes(), b"an older key file somebody left here")
            self.assertEqual(
                sorted(path.name for path in Path(raw).iterdir()),
                ["vault.key"],
                "a failed write left a temporary file behind",
            )

    def test_a_write_that_stops_part_way_leaves_no_file_behind(self):
        """The secret goes to a temporary and is renamed only once it is all there.

        Written in place, a write that raised left a prefix of the secret at the
        path the user asked for, and over an older recovery it had already
        destroyed the good copy.
        """

        with TemporaryDirectory() as raw:
            target = Path(raw) / "vault.key"
            with self.assertRaises(TypeError):
                backup_cli._write_owner_only(target, "not bytes")
            self.assertFalse(target.exists(), "a failed write left a file at the target")
            self.assertEqual(
                list(Path(raw).iterdir()),
                [],
                "a failed write left a temporary file behind",
            )

    def test_a_failed_write_over_an_older_recovery_keeps_the_old_copy(self):
        """--force over a good recovery is a replace, not a truncate."""

        with TemporaryDirectory() as raw:
            target = Path(raw) / "recovered.bin"
            target.write_bytes(b"PREVIOUS-GOOD-COPY")
            with mock.patch.object(backup_cli.os, "fsync", side_effect=OSError("no space")):
                with self.assertRaises(OSError):
                    backup_cli._write_owner_only(target, b"the new recovery")
            self.assertEqual(target.read_bytes(), b"PREVIOUS-GOOD-COPY")



@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class KeyFileReplacementTests(unittest.TestCase):
    """A key file is not replaced without --force, and a stale file still is.

    Replacing a key file silently orphans every container sealed to it, and the
    container says only which key it was sealed to, never where the others are.
    A file that is not a key file is still replaced and tightened, which is the
    behaviour above and the reason this guard decodes before it refuses.
    """

    def test_keygen_refuses_to_replace_a_key_file_without_force(self):
        with TemporaryDirectory() as raw:
            target = Path(raw) / "vault.key"
            self.assertEqual(_run(["keygen", "--out", str(target), "--json"]), 0)
            first = target.read_bytes()
            code = _run(["keygen", "--out", str(target), "--json"])
            self.assertEqual(code, 1)
            self.assertEqual(target.read_bytes(), first, "the key file was replaced anyway")

    def test_keygen_replaces_it_when_force_is_given(self):
        with TemporaryDirectory() as raw:
            target = Path(raw) / "vault.key"
            self.assertEqual(_run(["keygen", "--out", str(target), "--json"]), 0)
            first = target.read_bytes()
            self.assertEqual(_run(["keygen", "--out", str(target), "--force", "--json"]), 0)
            self.assertNotEqual(target.read_bytes(), first)
            self.assertEqual(_mode(target), OWNER_ONLY)

    def test_the_refusal_names_the_flag_that_overrides_it(self):
        import contextlib as _contextlib
        import io as _io

        with TemporaryDirectory() as raw:
            target = Path(raw) / "vault.key"
            self.assertEqual(_run(["keygen", "--out", str(target), "--json"]), 0)
            err = _io.StringIO()
            with _contextlib.redirect_stderr(err), _contextlib.redirect_stdout(_io.StringIO()):
                code = backup_cli.main(["keygen", "--out", str(target)])
            self.assertEqual(code, 1)
            self.assertIn("--force", err.getvalue())

if __name__ == "__main__":
    unittest.main()
