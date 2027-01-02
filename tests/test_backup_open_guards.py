# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""What `backup open` and `open_file` refuse before they write or read anything.

Four guards, and each one is a way a backup file stops being the copy that
survives: opening a container that was not the one you expected, opening over
the top of an older recovery, opening a file whose size says it is not one of
ours, and reading a file a stranger sent before its size is known. None of them
changes what a container is or how it is decrypted; they decide only whether the
command goes ahead.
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


def structurally_valid_secret_key() -> backup.hybrid.KemSecretKey:
    """A secret key of the right shape, built without a key-agreement library.

    The size guards below refuse a file before they look at the key, so the key
    only has to satisfy the constructor; it embeds the public half where FIPS 203
    puts it, which is what the constructor checks.
    """

    public = b"\x11" * backup.hybrid.ML_KEM_768_PUBLIC_LENGTH
    secret = (
        b"\x22" * backup.hybrid.ML_KEM_768_EK_OFFSET
        + public
        + b"\x22"
        * (
            backup.hybrid.ML_KEM_768_SECRET_LENGTH
            - backup.hybrid.ML_KEM_768_EK_OFFSET
            - backup.hybrid.ML_KEM_768_PUBLIC_LENGTH
        )
    )
    return backup.hybrid.KemSecretKey(
        classical=b"\x44" * backup.hybrid.X25519_SECRET_LENGTH,
        post_quantum=secret,
        post_quantum_public=public,
    )


def _oversized_container(directory: Path) -> Path:
    """A sparse file one byte over the limit: no disk, and no reading it."""

    path = directory / "huge.xzprv"
    with path.open("wb") as handle:
        handle.truncate(backup.container.MAX_CONTAINER_SIZE + 1)
    return path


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

    def test_a_container_path_that_is_a_directory_is_refused_not_raised(self):
        """The key path is read under an OSError guard; the container path was not.

        A directory, or a file this user cannot read, came out of `backup open` as
        a traceback from a command whose job is to say no.
        """

        target = self.dir / "recovered.bin"
        errors = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
            code = backup_cli.main(
                ["open", "--key", str(self.key), "--in", str(self.dir), "--out", str(target)]
            )
        self.assertEqual(code, 1)
        self.assertIn("cannot read the container", errors.getvalue())
        self.assertNotIn("Traceback", errors.getvalue())
        self.assertFalse(target.exists())

    def test_seal_refuses_an_oversized_source_before_reading_it(self):
        # The payload check inside seal() runs after the file is in memory, so a
        # 10 GB file was read and then refused. The size comes from the directory
        # entry now, and the read is bounded.
        huge = self.dir / "huge.bin"
        with huge.open("wb") as handle:
            handle.truncate(backup.container.MAX_PAYLOAD + 1)
        target = self.dir / "never.sealed"
        real_read_bytes = Path.read_bytes

        def refuse_to_read_the_source(path):
            if path == huge:
                raise AssertionError("the source file was read")
            return real_read_bytes(path)

        with mock.patch.object(Path, "read_bytes", refuse_to_read_the_source):
            code, _ = _run(["seal", "--to", str(self.public), "--in", str(huge), "--out", str(target)])
        self.assertEqual(code, 1)
        self.assertFalse(target.exists())

    def test_describe_refuses_an_oversized_file_without_reading_it(self):
        # `describe` is the command someone runs first on a file a stranger sent,
        # and it used to read the whole file before looking at its size.
        huge = _oversized_container(self.dir)
        with mock.patch.object(
            Path, "read_bytes", side_effect=AssertionError("the file was read")
        ):
            code, _ = _run(["describe", "--in", str(huge)])
        self.assertEqual(code, 1)


class OpenFileGuardTests(unittest.TestCase):
    """The library entry point that takes a path, not just the command line.

    The oversized case below runs without the backup extra on purpose: it is the
    test that proves the size check happens before the key-agreement libraries are
    asked for, so it must not skip when they are missing. The case that gets past
    the size check and into the container does need them, and skips without them.
    """

    def test_open_file_refuses_an_oversized_file_without_reading_it(self) -> None:
        with TemporaryDirectory() as tmp:
            huge = _oversized_container(Path(tmp))
            with mock.patch.object(
                Path, "read_bytes", side_effect=AssertionError("the file was read")
            ):
                with self.assertRaises(backup.BackupError) as caught:
                    backup.open_file(huge, structurally_valid_secret_key())
        self.assertIn("MiB", str(caught.exception))

    @unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
    def test_open_file_still_reads_a_file_inside_the_limit(self) -> None:
        # The guard must not refuse what it was not aimed at: a short file that is
        # not a container gets the refusal for not being one, not for its size.
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "small.xzprv"
            path.write_bytes(b"not a container")
            with self.assertRaises(backup.BackupError) as caught:
                backup.open_file(path, structurally_valid_secret_key())
        self.assertIn("too short", str(caught.exception))




class UnreadableKeyFileTests(unittest.TestCase):
    """A key file the user cannot read is a refusal, not a traceback.

    The command's whole job is to say yes or no about a backup; a
    PermissionError out of `read_bytes` used to escape it.
    """

    def test_a_key_file_that_cannot_be_read_is_refused_with_its_path(self):
        args = mock.Mock()
        args.key = "/keys/that/cannot/be/read.bin"
        args.source = "/backups/one.xzprv"
        with mock.patch.object(Path, "read_bytes", side_effect=PermissionError("denied")):
            with self.assertRaises(backup.BackupError) as caught:
                backup_cli._open(args)
        self.assertIn(args.key, str(caught.exception))
        self.assertIn("cannot read the key file", str(caught.exception))


class SizeBoundTests(unittest.TestCase):
    """The open-side bound covers every container this build can seal.

    The bound added the version 1 header to the payload for every version, and a
    suite 2 header is 4,403 bytes larger, so a suite 2 container this build had
    just sealed at the top of the range was refused on opening, and the refusal
    blamed the payload, which was under the limit.
    """

    def test_the_bound_is_the_largest_header_any_suite_carries(self):
        self.assertEqual(backup.format.maximum_header_length(), 6799)
        self.assertEqual(
            backup.container.MAX_CONTAINER_SIZE,
            backup.MAX_PAYLOAD + backup.format.maximum_header_length() + backup.TAG_SIZE,
        )

    @unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
    def test_a_suite_2_container_at_the_top_of_the_range_opens(self):
        public, secret = backup.kems.keygen(backup.kems.SUITE_X25519_HQC_128)
        payload = bytes(backup.MAX_PAYLOAD)
        sealed = backup.seal(payload, public, backup.KIND_BACKUP)
        self.assertEqual(
            len(sealed),
            backup.container.MAX_CONTAINER_SIZE,
            "seal produced a container the open-side bound does not cover",
        )
        self.assertEqual(backup.open_container(sealed, secret, backup.KIND_BACKUP), payload)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
