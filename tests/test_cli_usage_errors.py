# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""A wrong argument is a usage error with one line, not a traceback.

Three of the commands took an argument they did not like and answered with a
ValueError, a FixtureError or a getpass traceback and exit 1. Each of those is
the caller's mistake, and the shell is entitled to tell it apart from a failing
check: exit 2, one line, nothing that looks like a crash.
"""

from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from xzprv import seed
from xzprv.cli import main


class UsageErrorTests(unittest.TestCase):
    def test_a_view_key_scope_that_is_not_full_or_scoped_exits_2(self) -> None:
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as raised:
                main(["exposure", "--receipt", "ADDR", "--view-key", "bogus"])
        self.assertEqual(raised.exception.code, 2)
        message = err.getvalue()
        self.assertIn("unknown view key scope 'bogus'", message)
        # argparse's own usage error, not a traceback: no exception class name.
        self.assertNotIn("Traceback", message)
        self.assertNotIn("ValueError", message)

    def test_a_fixture_directory_that_is_not_there_exits_2_with_one_line(self) -> None:
        missing = Path(tempfile.gettempdir()) / "xzprv-no-such-fixture-dir"
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            code = main(["acceptance", "--fixtures", str(missing), "--only-mock"])
        self.assertEqual(code, 2)
        lines = [line for line in err.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, err.getvalue())
        self.assertTrue(lines[0].startswith("refused: "), lines[0])
        self.assertIn(str(missing), lines[0])
        self.assertNotIn("Traceback", err.getvalue())

    def test_an_empty_fixture_directory_exits_2_with_one_line(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            err = io.StringIO()
            with redirect_stderr(err), redirect_stdout(io.StringIO()):
                code = main(["acceptance", "--fixtures", directory, "--only-mock"])
            self.assertEqual(code, 2)
            lines = [line for line in err.getvalue().splitlines() if line.strip()]
            self.assertEqual(len(lines), 1, err.getvalue())
            self.assertTrue(lines[0].startswith("refused: "), lines[0])


class NoTerminalTests(unittest.TestCase):
    """A password prompt with no terminal is a refusal, not an EOFError."""

    def _refused(self, raised: BaseException) -> seed.SeedError:
        with mock.patch("getpass.getpass", side_effect=raised):
            with self.assertRaises(seed.SeedError) as caught:
                seed.password_from()
        return caught.exception

    def test_no_input_on_stdin_is_a_refusal(self) -> None:
        # EOFError is what getpass raises for a pipe that ends with no input.
        message = str(self._refused(EOFError()))
        self.assertIn("no terminal", message)
        self.assertIn("terminal", message)

    def test_no_terminal_to_put_in_raw_mode_is_a_refusal(self) -> None:
        # termios raises OSError when stdin is not a terminal at all.
        message = str(self._refused(OSError(25, "Inappropriate ioctl for device")))
        self.assertIn("no terminal", message)

    def test_the_refusal_is_the_one_the_wallet_commands_print(self) -> None:
        # walletcli catches XzprvError and prints it as one line with exit 2, so a
        # SeedError is enough for export-seed and set-password to stop crashing.
        from xzprv.errors import XzprvError

        self.assertTrue(issubclass(seed.SeedError, XzprvError))
        with mock.patch("getpass.getpass", side_effect=EOFError()):
            with self.assertRaises(seed.SeedError) as caught:
                seed.password_from("wallet passphrase: ")
        self.assertNotIn("Traceback", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
