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

from gi.repository import GLib, Gtk  # noqa: E402

from ..acceptance import format_report, run_acceptance  # noqa: E402
from ..exposure import console_lines
from ..engines.mock import MockRecoveryEngine  # noqa: E402
from ..engines.registry import native_engines  # noqa: E402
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
        self.set_default_size(880, 720)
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
        self.status_labels = {}
        for key, text in (
            ("xmr_mock", "XMR  synthetic engine (mock)"),
            ("xmr_native", "XMR  native engine (monero-wallet-rpc)"),
            ("zec_mock", "ZEC  synthetic engine (mock)"),
            ("zec_native", "ZEC  native engines"),
        ):
            label = Gtk.Label(label=f"{text}: ...")
            label.set_xalign(0)
            label.set_line_wrap(True)
            self.status_labels[key] = label
            status_box.pack_start(label, False, False, 0)
        outer.pack_start(status_frame, False, False, 0)

        # -- results --------------------------------------------------------
        results_frame = Gtk.Frame(label="Recovery check results")
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.set_min_content_height(320)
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

        footer = Gtk.Label(
            label=(
                "Not a wallet. No seed, key or password field exists here, and nothing on this "
                "screen can send or sign. ZEC has no engine integrated yet."
            )
        )
        footer.set_line_wrap(True)
        footer.set_xalign(0)
        outer.pack_start(footer, False, False, 0)

        self.refresh_status()
        self.connect("destroy", Gtk.main_quit)
        if auto:
            GLib.timeout_add(900, self._auto_step, 0)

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
        xmr_usable, xmr_reason = MoneroWalletRpcEngine(timeout=1.0).available()
        self.status_labels["xmr_mock"].set_text(
            "XMR  synthetic engine (mock): available - replays fixture values, recovers nothing"
        )
        self.status_labels["xmr_native"].set_text(
            "XMR  native engine (monero-wallet-rpc): "
            + ("available - " + xmr_reason if xmr_usable else "unavailable - " + xmr_reason)
        )
        self.status_labels["zec_mock"].set_text(
            "ZEC  synthetic engine (mock): available - replays fixture values, recovers nothing"
        )
        # Driven by the engine list, so a new ZEC engine shows up here without
        # anyone editing this file: zingo-cli is the chosen route, and the
        # librustzcash stub stays visible beside it as the alternative.
        parts = []
        for engine in native_engines():
            if engine.asset is not Asset.ZEC:
                continue
            usable, reason = engine.available()
            parts.append(f"{engine.engine_id}: " + ("available - " + reason if usable else "unavailable - " + reason))
        self.status_labels["zec_native"].set_text("ZEC  native engines: " + ("; ".join(parts) or "none configured"))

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
                chunks.append("  expected spendable from the chain: {} piconero".format(
                    result["chain_spendable_piconero"]))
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
                self.on_run_clicked()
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
