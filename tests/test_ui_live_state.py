# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The console's live-testnet state, driven without a person at the keyboard.

Two defects shipped in the v0.2.5 console: the ``--only-live`` path called the
run button without its argument, and the live result formatter read a key the
live run no longer returns. Both are behaviour, not text, so they are checked
here against the real methods with the chain stubbed out. The tests need GTK and
a display; without either they skip, which is how CI runs them.
"""

import os
import unittest

try:  # pragma: no cover - the import is the skip condition
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk  # noqa: F401

    HAVE_GTK = bool(os.environ.get("DISPLAY"))
except Exception:  # noqa: BLE001 - any failure here means "no console on this machine"
    HAVE_GTK = False


LIVE_RESULT = {
    "blocks_requested": 60,
    "nettype": "testnet",
    "daemon_version": "0.18.1.0-release",
    "chain_tip": 84,
    "coinbase_rows": 84,
    "chain_total_piconero": 1477693850273162,
    "spend": {
        "txid": "e440e8ba",
        "height": 68,
        "fee_piconero": 10115623110,
        "sent_piconero": 139736884376890,
        "change_piconero": 309000000000,
        "change_confirmed": True,
    },
    "expected": {
        "total_piconero": 1337946850273162,
        "spendable_piconero": 300052198556777,
        "history_rows": 85,
        "change_rows": 0,
        "out_rows": 1,
    },
    "report": {
        "engine_id": "monero-wallet-rpc",
        "engine_kind": "native",
        "fixture_id": "xmr-local-testnet-0002",
        "status": "pass",
        "reason": "",
        "checks": [
            {"name": "primary_address_recovered", "ok": True, "detail": "recovered"},
            {"name": "balance_total_matches", "ok": True, "detail": "matched"},
        ],
        "failed_checks": [],
    },
    "status": "pass",
    "negative_control": {"status": "fail", "failed_checks": ["balance_total_matches"]},
}


@unittest.skipUnless(HAVE_GTK, "the console needs GTK and a display")
class LiveStateTests(unittest.TestCase):
    def setUp(self) -> None:
        from xzprv.ui.app import TestConsole

        self.window = TestConsole()

    def tearDown(self) -> None:
        # The window's destroy handler is Gtk.main_quit, and there is no main
        # loop in a unittest run, so destroying the window directly prints
        # "gtk_main_quit: assertion 'main_loops != NULL' failed". Drop the
        # handler first; the assertions are what the tests are for.
        try:
            self.window.disconnect_by_func(Gtk.main_quit)
        except TypeError:
            pass
        self.window.destroy()

    def test_the_live_result_is_formatted_from_the_current_run_shape(self) -> None:
        """The formatter must read what the live run returns today."""

        from unittest import mock

        from xzprv.models import Asset

        with mock.patch.dict(os.environ, {"XZPRV_MONERO_BIN": "/nonexistent"}), \
                mock.patch("xzprv.live.xmr_testnet.run", return_value=LIVE_RESULT):
            text = self.window._collect(Asset.XMR, live=True)

        self.assertIn("primary_address_recovered", text)
        self.assertIn("expected spendable from the chain: 300052198556777 piconero", text)
        self.assertIn("verdict: PASS", text)

    def test_the_only_live_path_presses_the_run_button(self) -> None:
        """`--only-live` must call the button handler the way the button does."""

        from xzprv.ui import app as app_module

        calls = []

        def handler(_button):
            calls.append(True)

        self.window.on_run_clicked = handler
        self.window.only_live = True
        with mock_env(), mock_patch_timeout(app_module):
            self.window._auto_step(0)

        self.assertEqual(calls, [True])


def mock_env():
    from unittest import mock

    return mock.patch.dict(os.environ, {"XZPRV_MONERO_BIN": "/nonexistent"})


def mock_patch_timeout(app_module):
    from unittest import mock

    return mock.patch.object(app_module.GLib, "timeout_add", lambda *a, **k: 0)


if __name__ == "__main__":
    unittest.main()
