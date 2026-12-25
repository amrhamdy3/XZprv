# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Who can read what the engine leaves behind.

The wallet directory holds the wallet files, and the engine's console log
records every request the engine served. Both used to be created with the
system default: a directory at 0o755, so any account on the machine can list it,
and a log at 0o644, so any account can read it. These tests hold both to
owner-only, including under a umask that would otherwise strip the mode away.

No process is started here. `start` is exercised with Popen replaced, so the
files it creates are made and the engine is never launched.
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from xzprv import walletd
from xzprv.networks import Network

PERMISSIVE_UMASK = 0o777


def _mode(path: Path) -> int:
    return path.stat().st_mode & 0o777


def spec(wallet_dir: Path, **overrides) -> walletd.WalletSpec:
    base = dict(network=Network.STAGENET, wallet_dir=wallet_dir, monero_bin="/tmp/bin")
    base.update(overrides)
    return walletd.WalletSpec(**base)


class Umask:
    """Set a umask for the duration of a block, and put it back."""

    def __init__(self, mask: int) -> None:
        self.mask = mask

    def __enter__(self) -> None:
        self.previous = os.umask(self.mask)

    def __exit__(self, *exc_info) -> None:
        os.umask(self.previous)


class OwnerOnlyModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def test_a_new_directory_is_owner_only_even_under_a_permissive_umask(self):
        target = self.dir / "wallets"
        with Umask(PERMISSIVE_UMASK):
            walletd._owner_only_dir(target)
        self.assertTrue(target.is_dir())
        self.assertEqual(_mode(target), 0o700)

    def test_a_directory_the_user_pointed_at_is_refused_not_changed(self):
        """A path someone chose may be shared on purpose.

        Changing its permissions behind their back is worse than refusing: the
        wallet file inside holds the keys, so a directory other local users can
        enter is a refusal that names the mode and the one command that fixes it.
        """

        target = self.dir / "shared"
        target.mkdir()
        os.chmod(target, 0o755)
        with self.assertRaises(walletd.WalletDaemonError) as caught:
            walletd._owner_only_dir(target)
        self.assertIn("0755", str(caught.exception))
        self.assertIn("chmod 700", str(caught.exception))
        self.assertEqual(_mode(target), 0o755)

    def test_a_directory_inside_the_default_root_is_tightened(self):
        root = self.dir / ".xzprv"
        target = root / "wallets"
        target.mkdir(parents=True)
        os.chmod(target, 0o755)
        with mock.patch.object(walletd, "DEFAULT_WALLET_ROOT", root):
            walletd._owner_only_dir(target)
        self.assertEqual(_mode(target), 0o700)

    def test_an_owner_only_directory_the_user_pointed_at_is_used_as_it_is(self):
        target = self.dir / "private"
        target.mkdir()
        os.chmod(target, 0o700)
        walletd._owner_only_dir(target)
        self.assertEqual(_mode(target), 0o700)

    def test_the_console_log_is_owner_only_even_under_a_permissive_umask(self):
        target = self.dir / "engine.console.log"
        with Umask(PERMISSIVE_UMASK):
            handle = walletd._owner_only_log(target)
        self.addCleanup(handle.close)
        self.assertEqual(_mode(target), 0o600)

    def test_a_log_left_by_an_earlier_run_is_tightened(self):
        target = self.dir / "engine.console.log"
        target.write_text("an older run\n", encoding="utf-8")
        os.chmod(target, 0o644)
        handle = walletd._owner_only_log(target)
        self.addCleanup(handle.close)
        self.assertEqual(_mode(target), 0o600)

    def test_starting_the_engine_makes_both_owner_only(self):
        binary = self.dir / "bin"
        binary.mkdir()
        (binary / "monero-wallet-rpc").write_text("#!/bin/sh\n", encoding="utf-8")
        wallets = self.dir / "wallets"
        daemon = walletd.WalletDaemon(spec(wallets, monero_bin=binary))
        with mock.patch.object(walletd.subprocess, "Popen", side_effect=OSError("no engine here")):
            with self.assertRaises(OSError):
                daemon.start()
        self.assertEqual(_mode(wallets), 0o700)
        self.assertEqual(_mode(wallets / "monero-wallet-rpc.console.log"), 0o600)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
