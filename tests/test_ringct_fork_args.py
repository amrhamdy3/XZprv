# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The RingCT harness asks its wallet for the fork-version flag, and never guesses.

The flag exists in v0.18.5.5 and not in v0.18.1.0, and passing an option a binary
does not know is fatal to that binary. So the harness asks. What these tests hold
is the failure mode: a wallet that cannot answer must stop the run, because a
quiet "no" would leave the harness pointed at a wallet that refuses the chain and
the resulting red would be read as the chain's fault.
"""

import tempfile
import unittest
from pathlib import Path

from xzprv.live.xmr_ringct import RingCtHarnessError, _fork_check_args


def _stub(directory: str, body: str) -> None:
    script = Path(directory) / "monero-wallet-rpc"
    script.write_text("#!/bin/sh\n" + body + "\n")
    script.chmod(0o755)


class ForkCheckArgsTests(unittest.TestCase):
    def test_the_flag_is_passed_when_the_wallet_lists_it(self):
        with tempfile.TemporaryDirectory() as workdir:
            _stub(
                workdir,
                "echo 'General options:'\n"
                "echo '  --allow-mismatched-daemon-version  Allow communicating with a daemon that uses a different version'",
            )
            self.assertEqual(_fork_check_args(Path(workdir)), ["--allow-mismatched-daemon-version"])

    def test_no_flag_when_the_wallet_does_not_list_it(self):
        with tempfile.TemporaryDirectory() as workdir:
            _stub(workdir, "echo 'General options:'\necho '  --help  Produce help message'")
            self.assertEqual(_fork_check_args(Path(workdir)), [])

    def test_a_wallet_that_cannot_be_asked_is_an_error_not_a_quiet_no(self):
        with tempfile.TemporaryDirectory() as workdir:
            _stub(workdir, "exit 3")
            with self.assertRaises(RingCtHarnessError):
                _fork_check_args(Path(workdir))

    def test_a_missing_wallet_binary_is_an_error(self):
        with tempfile.TemporaryDirectory() as workdir:
            with self.assertRaises(RingCtHarnessError):
                _fork_check_args(Path(workdir))

    def test_a_wallet_that_writes_its_listing_to_stderr_still_counts(self):
        with tempfile.TemporaryDirectory() as workdir:
            _stub(workdir, "echo '  --allow-mismatched-daemon-version' >&2")
            self.assertEqual(_fork_check_args(Path(workdir)), ["--allow-mismatched-daemon-version"])
