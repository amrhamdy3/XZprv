# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The console must find its fixture in the installed package.

It used to build the path from ``Path(__file__).parents[2] / "tests" / "fixtures"``,
which does not exist in an installed wheel: every engine in the window then
reported a missing fixture. The check runs the console's own fixture lookup, and
a whole run through it, instead of reading ``app.py``'s source.
"""

import unittest

from xzprv.engines.mock import MockRecoveryEngine
from xzprv.fixtures import SHIPPED_FIXTURES, shipped_fixtures_dir
from xzprv.models import Asset
from xzprv.ui import console


class ConsoleFixtureTests(unittest.TestCase):
    def test_the_console_does_not_look_for_a_source_tree(self):
        path = console.fixture_path(Asset.XMR)
        self.assertEqual(path.parent, shipped_fixtures_dir())
        self.assertTrue(path.is_file(), path)
        self.assertNotIn("tests", path.parts)

    def test_every_fixture_the_console_names_ships_in_the_package(self):
        self.assertTrue(console.FIXTURES, "the console names no fixture at all")
        self.assertEqual(set(console.FIXTURES.values()) - set(SHIPPED_FIXTURES), set())

    def test_a_run_loads_the_fixture_from_the_package(self):
        text = console.collect(Asset.XMR, live=False, native_engine=MockRecoveryEngine(Asset.XMR))
        self.assertIn("xmr-synthetic-0001", text)
        self.assertNotIn("fixture is missing", text)

    def test_the_shipped_directory_holds_them(self):
        directory = shipped_fixtures_dir()
        for name in SHIPPED_FIXTURES:
            self.assertTrue((directory / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()
