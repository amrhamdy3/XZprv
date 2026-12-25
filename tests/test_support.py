# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The Support Monero panel: one verified address, shown, never spent.

The address is a constant, so the test that matters is the one that holds it to
the string the Monero project publishes. It was read on 2026-12-15 from both
pages named in ``xzprv/support.py``; if this test ever fails, someone has edited
the constant, and the two pages have to be read again before it is put back.
"""

import io
import json
import socket
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from xzprv import qr, support
from xzprv.cli import build_parser, main
from xzprv.ui import console

ROOT = Path(__file__).resolve().parent.parent

# Read from the "General Fund" subsection of the Monero project's contributing
# page and from the CCS donation page on 2026-12-15. Both printed this string.
VERIFIED_ADDRESS = (
    "888tNkZrPN6JsEgekjMnABU4TBzc2Dt29EPAvkRxbANsAnjyPbb3iQ1YBRk1UXcdRsiKc9dhwMVgN5S9cQUiyoogDavup3H"
)


class AddressTests(unittest.TestCase):
    def test_the_constant_is_the_verified_address(self) -> None:
        self.assertEqual(support.ADDRESS, VERIFIED_ADDRESS)

    def test_the_address_is_a_95_character_mainnet_donation_address(self) -> None:
        self.assertEqual(len(support.ADDRESS), 95)
        self.assertTrue(support.ADDRESS.startswith("888t"), support.ADDRESS[:8])
        # A view-only primary address is a different string and must never be
        # substituted for the donation address.
        self.assertNotEqual(
            support.ADDRESS,
            "44AFFq5kSiGBoZ4NMDwYtN18obc8AemS33DBLWs3H7otXft3XjrpDtQGv7SqSsaBYBb98uNbr2VBBEt7f2wfn3RVGQBEP3A",
        )

    def test_the_provenance_is_recorded_with_the_address(self) -> None:
        self.assertEqual(support.CHECKED_ON, "2026-12-15")
        self.assertEqual(support.FUND, "Monero General Fund")
        self.assertIn("www.getmonero.org/get-started/contributing/", support.SOURCES)
        self.assertIn("ccs.getmonero.org/donate/", support.SOURCES)
        for source in support.SOURCES:
            self.assertIn(source, support.__doc__, f"{source} is not recorded in the module")

    def test_the_address_lives_in_exactly_one_module(self) -> None:
        holders = [
            str(path.relative_to(ROOT))
            for path in (ROOT / "xzprv").rglob("*.py")
            if support.ADDRESS in path.read_text(encoding="utf-8")
        ]
        self.assertEqual(holders, ["xzprv/support.py"])


class PanelTextTests(unittest.TestCase):
    def setUp(self) -> None:
        self.lines = support.panel_lines(show_qr=False)
        self.text = "\n".join(self.lines)
        # The panel wraps its prose, so the sentences are checked unwrapped.
        self.prose = " ".join(" ".join(self.lines).split())

    def test_the_panel_prints_the_address_exactly(self) -> None:
        self.assertEqual(self.text.count(support.ADDRESS), 1)
        self.assertIn(f"  {support.ADDRESS}", self.text)

    def test_the_panel_says_whose_address_it_is(self) -> None:
        self.assertIn("Monero General Fund", self.prose)
        self.assertIn("published by the Monero project itself", self.prose)

    def test_the_panel_says_it_is_not_the_authors_address(self) -> None:
        self.assertIn("not this wallet's author's address", self.prose)
        self.assertIn("takes no cut", self.prose)

    def test_the_panel_says_it_cannot_pay_the_address(self) -> None:
        # The panel is display only. The build itself can send now, so the claim
        # it makes is about the panel, and this test holds it to that.
        self.assertIn("cannot pay it", self.prose)
        self.assertIn("nothing behind the panel sends", self.prose)
        self.assertIn("pay from your own wallet", self.prose.lower())

    def test_the_panel_names_both_sources_so_a_reader_can_check_it(self) -> None:
        for source in support.SOURCES:
            self.assertIn(source, self.text)

    def test_the_json_form_says_the_panel_cannot_send(self) -> None:
        payload = support.as_dict()
        self.assertFalse(payload["can_send"])
        self.assertEqual(payload["address"], VERIFIED_ADDRESS)
        self.assertEqual(payload["checked_on"], "2026-12-15")
        self.assertEqual(payload["qr"]["version"], 5)
        self.assertEqual(payload["qr"]["ecc_level"], "L")


# A public name carrying any of these could be a way to move money out of the
# panel. "transfer" was missing, so a future transfer_to_fund() passed the guard.
FORBIDDEN_NAME_PARTS = ("send", "sign", "broadcast", "spend", "submit", "pay", "transfer")


def names_that_could_move_funds(names) -> list[str]:
    return [
        name
        for name in names
        if not name.startswith("_") and any(part in name.lower() for part in FORBIDDEN_NAME_PARTS)
    ]


class DisplayOnlyTests(unittest.TestCase):
    """Nothing here may grow a way to move money."""

    def test_the_panel_has_no_sending_api(self) -> None:
        offenders = names_that_could_move_funds(dir(support))
        self.assertEqual(offenders, [], f"names that could move funds: {offenders}")

    def test_the_guard_refuses_a_transfer_by_name(self) -> None:
        self.assertEqual(
            names_that_could_move_funds(["panel_lines", "write_qr_png", "transfer_to_fund"]),
            ["transfer_to_fund"],
        )

    def test_the_command_takes_no_address_or_amount(self) -> None:
        parser = build_parser()
        args = parser.parse_args(["support"])
        self.assertEqual(args.command, "support")
        for flag in ("--to", "--amount", "--address", "--broadcast", "--sign"):
            with self.subTest(flag=flag), self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                parser.parse_args(["support", flag, "x"])

    def test_the_panel_opens_no_network_connection(self) -> None:
        def blocked(*args, **kwargs):
            raise AssertionError("the support panel opened a network connection")

        with mock.patch.object(socket.socket, "connect", blocked), mock.patch.object(
            socket, "create_connection", blocked
        ):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(support.main([]), 0)


class CommandTests(unittest.TestCase):
    def run_command(self, argv):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = main(argv)
        return code, buffer.getvalue()

    def test_the_command_prints_the_panel_and_the_qr_code(self) -> None:
        code, output = self.run_command(["support"])
        self.assertEqual(code, 0)
        self.assertIn(VERIFIED_ADDRESS, output)
        self.assertIn("\u2588", output)  # the QR code itself, not a placeholder
        self.assertIn("Support Monero", output)

    def test_no_qr_prints_the_address_without_the_code(self) -> None:
        code, output = self.run_command(["support", "--no-qr"])
        self.assertEqual(code, 0)
        self.assertIn(VERIFIED_ADDRESS, output)
        self.assertNotIn("\u2588", output)

    def test_json_output_is_machine_readable(self) -> None:
        code, output = self.run_command(["support", "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(output)
        self.assertEqual(payload["address"], VERIFIED_ADDRESS)
        self.assertFalse(payload["can_send"])

    def test_the_png_is_written_and_reads_back_as_the_same_code(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fund.png"
            code, output = self.run_command(["support", "--no-qr", "--png", str(path), "--scale", "4"])
            self.assertEqual(code, 0)
            self.assertTrue(path.exists())
            self.assertIn(str(path), output)
            from tests.test_qr import read_png_modules

            self.assertEqual(read_png_modules(path.read_bytes(), scale=4, quiet=4), qr.encode(VERIFIED_ADDRESS))


class ConsoleWiringTests(unittest.TestCase):
    """What the console shows in the panel, checked by behaviour, without GTK."""

    def setUp(self) -> None:
        self.panel = console.support_panel()

    def test_the_console_shows_the_panel_from_the_module(self) -> None:
        self.assertEqual(self.panel.address, VERIFIED_ADDRESS)
        self.assertIn(support.WHAT_IT_IS, self.panel.note)
        self.assertIn(support.WHAT_IT_IS_NOT, self.panel.note)
        self.assertIn(support.CHECKED_ON, self.panel.status)
        for source in support.SOURCES:
            self.assertIn(source, self.panel.status)

    def test_the_panel_reads_the_address_instead_of_carrying_a_copy(self) -> None:
        # A copy of the address inside the console would not follow this.
        with mock.patch.object(support, "ADDRESS", "4" + "A" * 94):
            self.assertEqual(console.support_panel().address, "4" + "A" * 94)

    def test_the_console_offers_copy_and_a_saved_png(self) -> None:
        self.assertIn("Copy address", self.panel.buttons)
        self.assertIn("Save QR code as PNG", self.panel.buttons)
        self.assertIn("Address copied", console.copied_message())
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "fund.png")
            written = console.write_qr_png(path)
            self.assertTrue(Path(path).exists())
            message = console.qr_saved_message(path, written)
            self.assertIn(path, message)
            self.assertIn(f"{written} bytes", message)

    def test_the_address_field_cannot_be_edited(self) -> None:
        self.assertFalse(self.panel.address_editable)


class ScaleTests(unittest.TestCase):
    """`--scale 0` used to reach png_bytes and raise ValueError out of the command."""

    def test_a_scale_below_one_is_refused_by_the_parser(self) -> None:
        for value in ("0", "-3"):
            with self.subTest(value=value), self.assertRaises(SystemExit):
                build_parser().parse_args(["support", "--scale", value])

    def test_a_scale_that_is_not_a_number_is_refused_by_the_parser(self) -> None:
        with self.assertRaises(SystemExit):
            build_parser().parse_args(["support", "--scale", "big"])


if __name__ == "__main__":
    unittest.main()
