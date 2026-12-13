# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The command line wires the pieces together and runs without a wallet."""

import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from xzprv.cli import build_parser, main

FIXTURE_DIR = Path(__file__).parent / "fixtures"


class CommandLineTests(unittest.TestCase):
    def test_parser_exposes_the_four_commands(self):
        parser = build_parser()
        for command in ("checks", "acceptance", "live-xmr", "ui"):
            with self.subTest(command=command):
                args = parser.parse_args([command])
                self.assertEqual(args.command, command)

    def test_checks_command_lists_every_check(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(main(["checks"]), 0)
        output = buffer.getvalue()
        self.assertIn("balance_total_matches", output)
        self.assertIn("named checks", output)

    def test_checks_command_json_is_machine_readable(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(main(["checks", "--json"]), 0)
        catalogue = json.loads(buffer.getvalue())
        self.assertIn("recovery_is_repeatable", catalogue)

    def test_acceptance_command_runs_the_mock_suite(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = main(["acceptance", "--fixtures", str(FIXTURE_DIR), "--only-mock"])
        self.assertEqual(code, 0)
        self.assertIn("summary: mock 2 pass / 0 fail", buffer.getvalue())

    def test_unknown_command_is_rejected(self):
        with self.assertRaises(SystemExit):
            main(["nonsense"])


if __name__ == "__main__":
    unittest.main()
