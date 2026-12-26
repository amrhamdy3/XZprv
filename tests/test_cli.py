# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The command line wires the pieces together and runs without a wallet."""

import io
import json
import re
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from xzprv.cli import build_parser, main

FIXTURE_DIR = Path(__file__).parent / "fixtures"
PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"


def requires_python_floor() -> str:
    """The floor pyproject declares, so a message can be held to it."""
    text = PYPROJECT.read_text(encoding="utf-8")
    match = re.search(r'^requires-python\s*=\s*">=([0-9][0-9.]*)"', text, re.MULTILINE)
    if match is None:
        raise AssertionError("pyproject.toml declares no requires-python floor")
    return match.group(1)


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
        self.assertIn("summary: mock 1 pass / 0 fail", buffer.getvalue())

    def test_ui_command_names_the_real_python_floor_when_gtk_is_missing(self):
        """The GTK failure message is where a user reads the floor, so it is
        held to pyproject's requires-python instead of drifting back."""
        floor = requires_python_floor()
        buffer = io.StringIO()
        with mock.patch.dict(sys.modules, {"xzprv.ui.app": None}):
            with redirect_stdout(buffer):
                code = main(["ui"])
        self.assertEqual(code, 2)
        output = buffer.getvalue()
        self.assertIn(
            f"need nothing beyond Python {floor}; only the console needs GTK", output
        )
        self.assertIn("xzprv ui: the console needs GTK 3 through PyGObject", output)
        self.assertIn("apt install python3-gi gir1.2-gtk-3.0", output)

    def test_unknown_command_is_rejected(self):
        with self.assertRaises(SystemExit):
            main(["nonsense"])


if __name__ == "__main__":
    unittest.main()
