# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The disclosure warnings, including the cases where they must fire."""

import unittest
from pathlib import Path

from xzprv.exposure import (
    Severity,
    assess_address_export,
    assess_receipt,
    assess_view_key,
    console_lines,
    summarise,
)


class ReceiptTests(unittest.TestCase):
    def test_a_fresh_address_is_not_a_warning(self) -> None:
        items = assess_receipt("addr-new", ["addr-old"])
        self.assertEqual([item.severity for item in items], [Severity.INFO])

    def test_reuse_warns(self) -> None:
        items = assess_receipt("addr-old", ["addr-old"])
        self.assertEqual(items[0].severity, Severity.WARNING)
        self.assertEqual(items[0].kind, "address_reuse")

    def test_an_empty_address_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            assess_receipt("", [])


class AddressExportTests(unittest.TestCase):
    def test_exporting_an_address_with_history_warns(self) -> None:
        items = assess_address_export("addr", receipts=3)
        self.assertEqual(items[0].severity, Severity.WARNING)
        self.assertIn("3", items[0].message)

    def test_exporting_an_unused_address_is_informational(self) -> None:
        items = assess_address_export("addr", receipts=0)
        self.assertEqual(items[0].severity, Severity.INFO)


class ViewKeyTests(unittest.TestCase):
    def test_a_full_view_key_always_warns(self) -> None:
        items = assess_view_key("full")
        self.assertEqual(items[0].severity, Severity.WARNING)
        self.assertIn("every payment", items[0].message)

    def test_a_scoped_view_key_still_warns(self) -> None:
        items = assess_view_key("scoped")
        self.assertEqual(items[0].severity, Severity.WARNING)

    def test_an_unknown_scope_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            assess_view_key("half")


class SummaryTests(unittest.TestCase):
    def test_summary_counts_only_warnings(self) -> None:
        items = assess_receipt("addr-old", ["addr-old"]) + assess_address_export("a", receipts=0)
        summary = summarise(items)
        self.assertEqual(summary["warnings"], 1)
        self.assertEqual(len(summary["items"]), 2)




class ConsoleLineTests(unittest.TestCase):
    """The console's disclosure section, tested without GTK."""

    def test_a_fresh_address_is_reported_as_fresh(self) -> None:
        lines = console_lines(["addr-one"])
        text = "\n".join(lines)
        self.assertIn("info: a fresh address", text)

    def test_a_reused_address_produces_a_warning(self) -> None:
        lines = console_lines(["addr-one", "addr-one"])
        text = "\n".join(lines)
        self.assertIn("warning:", text)
        self.assertIn("already received a payment", text)

    def test_the_view_key_warning_always_fires(self) -> None:
        for addresses in (["addr-one"], ["addr-one", "addr-two"], []):
            with self.subTest(addresses=addresses):
                text = "\n".join(console_lines(addresses))
                self.assertIn("view key", text)
                self.assertIn("warning:", text)

    def test_an_address_with_history_is_flagged_before_export(self) -> None:
        lines = console_lines(["addr-one"], history_rows=3)
        text = "\n".join(lines)
        self.assertIn("history", text)

    def test_the_console_actually_prints_the_section(self) -> None:
        # The wiring test: the GTK module cannot be imported without GTK, so the
        # call site is checked in the source. Dropping the call breaks this.
        source = (Path(__file__).resolve().parent.parent / "xzprv" / "ui" / "app.py").read_text(encoding="utf-8")
        self.assertIn("console_lines(", source)


if __name__ == "__main__":
    unittest.main()
