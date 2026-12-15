# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Minimal desktop UI for the XZprv test prototype.

This is deliberately a test console, not a wallet:

* it never asks for a seed, a key or a password;
* it shows fixture and chain values as *test* values, never as a real balance;
* it has no send, receive or sign control;
* an engine that is not integrated is shown as unavailable, with the reason.

It runs the same acceptance harness the command line uses, so what the window
shows is the harness's own verdict, not a friendlier restatement of it.
"""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

import gi


gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")

from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from ..acceptance import format_report, run_acceptance  # noqa: E402
from .. import support  # noqa: E402
from ..exposure import console_lines
from ..engines.mock import MockRecoveryEngine  # noqa: E402
from ..engines.registry import all_engines, native_engines  # noqa: E402
from ..engines.xmr_rpc import MoneroWalletRpcEngine  # noqa: E402
from ..engines.zec_native import LibrustzcashEngine  # noqa: E402
from ..fixtures import load_fixture  # noqa: E402
from ..models import Asset  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = REPO_ROOT / "tests" / "fixtures"
FIXTURES = {
    Asset.XMR: FIXTURE_DIR / "xmr-synthetic-0001.json",
    Asset.ZEC: FIXTURE_DIR / "zec-synthetic-0001.json",
}

WARNING = (
    "Test-only build. No real wallets, no keys, no funds, no sending. "
    "Every number below is a test value."
)


class TestConsole(Gtk.Window):
    def __init__(self, live: bool = False, auto: bool = False, only_live: bool = False) -> None:
        super().__init__(title="XZprv - test prototype")
        self.set_default_size(880, 790)
        self.set_border_width(12)
        self.live = live
        self.only_live = only_live
        self.busy = False

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.add(outer)

        banner = Gtk.Label(label=WARNING)
        banner.set_line_wrap(True)
        banner.set_xalign(0)
        banner.get_style_context().add_class("warning")
        outer.pack_start(banner, False, False, 0)

        # -- asset choice ---------------------------------------------------
        asset_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.btn_xmr = Gtk.ToggleButton(label="Monero (XMR)")
        self.btn_zec = Gtk.ToggleButton(label="Zcash (ZEC)")
        # Toggle buttons rather than radio buttons: the pressed state is drawn
        # across the whole button, so the chosen asset is as obvious in a
        # screenshot as it is on screen.
        linked = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        linked.get_style_context().add_class("linked")
        linked.pack_start(self.btn_xmr, False, False, 0)
        linked.pack_start(self.btn_zec, False, False, 0)
        self.btn_xmr.set_active(True)
        self.btn_xmr.connect("toggled", self._on_asset_toggled, self.btn_zec)
        self.btn_zec.connect("toggled", self._on_asset_toggled, self.btn_xmr)
        asset_box.pack_start(Gtk.Label(label="Asset:"), False, False, 0)
        asset_box.pack_start(linked, False, False, 0)
        outer.pack_start(asset_box, False, False, 0)

        # -- actions --------------------------------------------------------
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.run_button = Gtk.Button(label="Run recovery check")
        self.run_button.connect("clicked", self.on_run_clicked)
        actions.pack_start(self.run_button, False, False, 0)

        self.live_check = Gtk.CheckButton(label="Also run the local testnet check (slow, ~1 min)")
        self.live_check.set_active(live)
        if not os.environ.get("XZPRV_MONERO_BIN"):
            self.live_check.set_sensitive(False)
            self.live_check.set_tooltip_text(
                "Set XZPRV_MONERO_BIN to the folder with monerod and monero-wallet-rpc to enable this."
            )
        actions.pack_start(self.live_check, False, False, 0)
        outer.pack_start(actions, False, False, 0)

        # -- engine status --------------------------------------------------
        status_frame = Gtk.Frame(label="Engine status")
        status_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        status_box.set_border_width(8)
        status_frame.add(status_box)
        # One line per engine, built from the engine list itself: a line can
        # never claim more than the engine behind it reports, and a new engine
        # appears here without anyone editing this file.
        self.status_labels = {}
        for engine in all_engines():
            label = Gtk.Label(label=f"{engine.asset.value}  {engine.engine_id}: ...")
            label.set_xalign(0)
            label.set_line_wrap(True)
            self.status_labels[engine.engine_id] = label
            status_box.pack_start(label, False, False, 0)
        outer.pack_start(status_frame, False, False, 0)

        # -- results --------------------------------------------------------
        results_frame = Gtk.Frame(label="Recovery check results")
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.set_min_content_height(140)
        self.view = Gtk.TextView()
        self.view.set_editable(False)
        self.view.set_cursor_visible(False)
        self.view.set_monospace(True)
        self.view.set_wrap_mode(Gtk.WrapMode.WORD)
        self.view.get_buffer().set_text(
            "Press \"Run recovery check\" to run the acceptance harness.\n\n"
            "What it does: loads the synthetic fixture for the chosen asset, runs the\n"
            "synthetic engine through the harness, and reports the native engine's real\n"
            "state. With the local testnet box ticked it also starts a throwaway Monero\n"
            "testnet daemon on this machine, mines a throwaway wallet, and checks that the\n"
            "official engine recovers the same address, balance and history the chain shows.\n"
        )
        scroller.add(self.view)
        results_frame.add(scroller)
        outer.pack_start(results_frame, True, True, 0)

        # -- support panel --------------------------------------------------
        # Display only. There is no send, no signing and no broadcast anywhere in
        # this build, so this panel can show the Monero project's address, let it
        # be copied, and save the QR code as a file. Nothing here can pay it.
        outer.pack_start(self._build_support_panel(), False, False, 0)

        footer = Gtk.Label(
            label=(
                "Not a wallet. No seed, key or password field exists here, and nothing on this "
                "screen can send or sign. XMR recovery is proven on a throwaway local chain; ZEC "
                "address derivation is proven through zingo-cli as a separate process, and ZEC "
                "balances and history are not, because they need an indexer."
            )
        )
        footer.set_line_wrap(True)
        footer.set_xalign(0)
        outer.pack_start(footer, False, False, 0)

        self.refresh_status()
        self.connect("destroy", Gtk.main_quit)
        if auto:
            GLib.timeout_add(900, self._auto_step, 0)

    def _build_support_panel(self) -> Gtk.Frame:
        frame = Gtk.Frame(label="Support Monero")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(8)
        frame.add(box)

        note = Gtk.Label(label=f"{support.WHAT_IT_IS} {support.WHAT_IT_IS_NOT}")
        note.set_line_wrap(True)
        note.set_xalign(0)
        note.set_selectable(True)
        box.pack_start(note, False, False, 0)

        # The entry spans the panel on its own row so the whole 95-character
        # address is on screen: a copy button is convenient, but a reader who
        # wants to compare it against the Monero project's page has to see all
        # of it, not an ellipsis.
        self.support_entry = Gtk.Entry()
        self.support_entry.set_text(support.ADDRESS)
        # Read-only but selectable: the address can be copied out and cannot be
        # typed over, so what is on screen is always the verified constant.
        self.support_entry.set_editable(False)
        self.support_entry.set_width_chars(len(support.ADDRESS))
        box.pack_start(self.support_entry, False, False, 0)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        copy_button = Gtk.Button(label="Copy address")
        copy_button.connect("clicked", self._on_copy_address)
        row.pack_start(copy_button, False, False, 0)
        save_button = Gtk.Button(label="Save QR code as PNG")
        save_button.connect("clicked", self._on_save_qr)
        row.pack_start(save_button, False, False, 0)
        box.pack_start(row, False, False, 0)

        self.support_status = Gtk.Label(
            label=(
                f"Address published by the Monero project at {' and '.join(support.SOURCES)}, "
                f"checked {support.CHECKED_ON}."
            )
        )
        self.support_status.set_line_wrap(True)
        self.support_status.set_xalign(0)
        box.pack_start(self.support_status, False, False, 0)
        return frame

    def _on_copy_address(self, _button) -> None:
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clipboard.set_text(support.ADDRESS, -1)
        clipboard.store()
        self.support_status.set_text("Address copied to the clipboard. Nothing was sent anywhere.")

    def _on_save_qr(self, _button) -> None:
        dialog = Gtk.FileChooserDialog(
            title="Save the Monero General Fund QR code",
            action=Gtk.FileChooserAction.SAVE,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_SAVE, Gtk.ResponseType.OK
        )
        dialog.set_do_overwrite_confirmation(True)
        dialog.set_current_name("monero-general-fund-qr.png")
        try:
            if dialog.run() == Gtk.ResponseType.OK and dialog.get_filename():
                path = dialog.get_filename()
                written = support.write_qr_png(path)
                self.support_status.set_text(f"QR code saved to {path} ({written} bytes).")
        finally:
            dialog.destroy()

    # -- helpers -----------------------------------------------------------
    def _on_asset_toggled(self, button, other) -> None:
        # Keep exactly one asset selected.
        if button.get_active() and other.get_active():
            other.set_active(False)

    def set_asset(self, asset: Asset) -> None:
        self.btn_xmr.set_active(asset is Asset.XMR)
        self.btn_zec.set_active(asset is Asset.ZEC)
        self.btn_xmr.queue_draw()
        self.btn_zec.queue_draw()

    def selected_asset(self) -> Asset:
        return Asset.ZEC if self.btn_zec.get_active() else Asset.XMR

    def write(self, text: str) -> None:
        self.view.get_buffer().set_text(text)

    def refresh_status(self) -> None:
        """Every line comes from the engine it names, never from a guess here."""

        for engine in all_engines():
            label = self.status_labels.get(engine.engine_id)
            if label is None:
                continue
            usable, reason = engine.available()
            label.set_text(
                f"{engine.asset.value}  {engine.engine_id} ({engine.kind.value}): "
                + ("available - " + reason if usable else "unavailable - " + reason)
            )

    def _collect(self, asset: Asset, live: bool) -> str:
        fixture = load_fixture(FIXTURES[asset])
        chunks: list[str] = []

        if asset is Asset.XMR:
            native = MoneroWalletRpcEngine(timeout=5.0)
        else:
            native = LibrustzcashEngine()

        if live and asset is Asset.XMR:
            chunks.append("LOCAL TESTNET CHECK (real engine, throwaway local chain)")
            binary = os.environ.get("XZPRV_MONERO_BIN", "")
            if not binary:
                chunks.append("  unavailable: XZPRV_MONERO_BIN is not set")
            else:
                from ..live import xmr_testnet

                result = xmr_testnet.run(binary, blocks=60, verify_control=False)
                chunks.append(
                    "  chain: {} daemon {} tip {} with {} coinbase outputs, {} piconero total"
                    .format(
                        result["nettype"],
                        result["daemon_version"],
                        result["chain_tip"],
                        result["coinbase_rows"],
                        result["chain_total_piconero"],
                    )
                )
                # The live run reports the chain-derived expectation as a
                # block; chain_spendable_piconero was the older flat key and
                # no longer exists, so read the value where it lives now.
                chunks.append("  expected spendable from the chain: {} piconero".format(
                    result["expected"]["spendable_piconero"]))
                spend = result.get("spend") or {}
                if spend:
                    chunks.append(
                        "  spend: {} piconero sent, fee {} from the chain, change {} back to the wallet".format(
                            spend.get("sent_piconero"),
                            spend.get("fee_piconero"),
                            spend.get("change_piconero"),
                        )
                    )
                checks = result.get("report", {}).get("checks", [])
                for check in checks:
                    mark = "ok  " if check["ok"] else "FAIL"
                    chunks.append(f"  {mark} {check['name']}: {check['detail']}")
                control = result.get("negative_control", {})
                chunks.append(
                    "  negative control (expected balance +1 piconero): {} -> {}".format(
                        control.get("status"), control.get("failed_checks")
                    )
                )
                chunks.append(f"  verdict: {result['status'].upper()}")
            chunks.append("")
        else:
            native_report = run_acceptance(native, fixture)
            chunks.append("NATIVE ENGINE")
            chunks.append(format_report([native_report]).rstrip())
            chunks.append("")
            if asset is Asset.ZEC:
                names = ", ".join(
                    engine.engine_id for engine in native_engines() if engine.asset is Asset.ZEC
                )
                chunks.append(
                    f"ZEC engines known to this build: {names}. The chosen route runs zingo-cli as a "
                    "separate process; address derivation is proven against the real binary, balances "
                    "and history are not, because they need an indexer. No signing, no broadcasting, "
                    "no mainnet, test-only."
                )
            chunks.append("")

        mock = MockRecoveryEngine(asset)
        mock_report = run_acceptance(mock, fixture)
        chunks.append("SYNTHETIC ENGINE (replays the fixture, recovers nothing)")
        chunks.append(format_report([mock_report]).rstrip())
        chunks.append("")
        chunks.extend(console_lines(list(fixture.expected.addresses), len(fixture.expected.history)))
        return "\n".join(chunks).strip() + "\n"

    # -- run ---------------------------------------------------------------
    def on_run_clicked(self, _button) -> None:
        if self.busy:
            return
        asset = self.selected_asset()
        live = self.live_check.get_active() and self.live_check.get_sensitive()
        self.busy = True
        self.run_button.set_sensitive(False)
        self.write(f"running the {asset.value} recovery check...\n")
        thread = threading.Thread(target=self._worker, args=(asset, live), daemon=True)
        thread.start()

    def _worker(self, asset: Asset, live: bool) -> None:
        try:
            text = self._collect(asset, live)
        except Exception as exc:  # noqa: BLE001 - surfaced in the window
            text = f"the check did not finish: {exc.__class__.__name__}: {exc}\n"
        GLib.idle_add(self._finish, text)

    def _finish(self, text: str) -> bool:
        self.write(text)
        self.refresh_status()
        self.run_button.set_sensitive(True)
        self.busy = False
        return False

    def _run_sync(self, asset: Asset, live: bool) -> None:
        self.set_asset(asset)
        self.write(self._collect(asset, live))
        self.view.get_buffer().place_cursor(self.view.get_buffer().get_start_iter())
        self.refresh_status()
        self._pump()

    @staticmethod
    def _pump(limit: int = 400) -> None:
        """Let GTK draw before a state is photographed, with a hard bound.

        A bare ``while Gtk.events_pending()`` can spin forever when the window
        keeps queueing redraws, which would hang the run instead of showing it.
        """

        for _ in range(limit):
            if not Gtk.events_pending():
                return
            Gtk.main_iteration()

    def announce(self, state: str) -> None:
        """Say that a state is on screen, so an outside process can photograph it.

        The UI does not read its own pixels: on this cairo build a Gdk pixbuf
        capture aborts the process. ``scripts/capture_ui.sh`` watches these lines
        and dumps the X root window instead.
        """

        self._pump()
        print(f"[ui] ready {state}", flush=True)

    def _auto_step(self, step: int) -> bool:
        self._pump()
        if self.only_live:
            # Only the slow state, and in the worker thread the button uses, so the
            # window keeps drawing while the throwaway chain is mined and spent.
            if step == 0 and os.environ.get("XZPRV_MONERO_BIN"):
                self.set_asset(Asset.XMR)
                self.live_check.set_active(True)
                # The handler is a Gtk button callback: the button it takes is
                # unused, but it still has to be passed.
                self.on_run_clicked(None)
                GLib.timeout_add(1000, self._auto_step, 1)
                return False
            if self.busy:
                GLib.timeout_add(1000, self._auto_step, step)
                return False
            self.announce("4-xmr-local-testnet")
            Gtk.main_quit()
            return False
        if step == 0:
            self.announce("1-initial")
            self._run_sync(Asset.XMR, live=False)
            self.announce("2-xmr-check")
        elif step == 1:
            self._run_sync(Asset.ZEC, live=False)
            self.announce("3-zec-check")
        elif step == 2:
            if os.environ.get("XZPRV_MONERO_BIN"):
                self._run_sync(Asset.XMR, live=True)
                self.announce("4-xmr-local-testnet")
        elif step == 3:
            Gtk.main_quit()
            return False
        GLib.timeout_add(400, self._auto_step, step + 1)
        return False


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="XZprv test console")
    parser.add_argument("--auto", action="store_true", help="walk the states and quit")
    parser.add_argument("--live", action="store_true", help="tick the local testnet box at start")
    parser.add_argument(
        "--only-live", action="store_true", help="run only the local testnet state, then quit"
    )
    args = parser.parse_args(argv)

    try:
        window = TestConsole(live=args.live, auto=args.auto, only_live=args.only_live)
    except RuntimeError as exc:
        print(f"xzprv ui: no display available ({exc}).")
        print("The console needs GTK 3 and a display: run it on a desktop session, or under Xvfb")
        print("(see `make capture-ui`, which drives it headless and photographs the states).")
        return 2
    window.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
