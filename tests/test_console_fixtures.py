# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The console must find its fixture in the installed package.

It used to build the path from ``Path(__file__).parents[2] / "tests" / "fixtures"``,
which does not exist in an installed wheel: every engine in the window then
reported a missing fixture. The check reads the module's source because
importing the console needs GTK, which the unit suite does not have.
"""

import re
import unittest
from pathlib import Path

import xzprv
from xzprv.fixtures import SHIPPED_FIXTURES, shipped_fixtures_dir

APP = Path(xzprv.__file__).parent / "ui" / "app.py"


class ConsoleFixtureTests(unittest.TestCase):
    def setUp(self):
        self.source = APP.read_text(encoding="utf-8")

    def test_the_console_does_not_look_for_a_source_tree(self):
        self.assertNotIn("REPO_ROOT", self.source)
        self.assertIn("shipped_fixtures_dir()", self.source)

    def test_every_fixture_the_console_names_ships_in_the_package(self):
        names = set(re.findall(r'"([\w.-]+\.json)"', self.source))
        self.assertTrue(names, "the console names no fixture at all")
        self.assertEqual(names - set(SHIPPED_FIXTURES), set())

    def test_the_shipped_directory_holds_them(self):
        directory = shipped_fixtures_dir()
        for name in SHIPPED_FIXTURES:
            self.assertTrue((directory / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
