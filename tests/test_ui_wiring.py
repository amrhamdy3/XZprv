# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The console's wiring, checked without GTK.

The console module cannot be imported on a machine with no display, so these
tests read its source. They fail if a status line stops coming from the engine
it names, or if the headless path goes back to a raw traceback.
"""

import unittest
from pathlib import Path

SOURCE = (Path(__file__).resolve().parent.parent / "xzprv" / "ui" / "app.py").read_text(
    encoding="utf-8"
)


class ConsoleWiringTests(unittest.TestCase):
    def test_every_status_line_comes_from_the_engine_list(self) -> None:
        self.assertIn("for engine in all_engines():", SOURCE)
        self.assertIn("usable, reason = engine.available()", SOURCE)

    def test_no_status_line_is_hardcoded(self) -> None:
        for phrase in (
            "ZEC has no engine integrated yet",
            "librustzcash):",
            "needs a decision",
            "no ZEC engine",
            "not integrated - ",
        ):
            self.assertNotIn(phrase, SOURCE, f"hardcoded console text: {phrase}")

    def test_the_headless_path_prints_one_line_and_exits_2(self) -> None:
        self.assertIn("no display available", SOURCE)
        self.assertIn("return 2", SOURCE)

    def test_the_disclosure_section_is_still_printed(self) -> None:
        self.assertIn("console_lines(", SOURCE)


if __name__ == "__main__":
    unittest.main()
