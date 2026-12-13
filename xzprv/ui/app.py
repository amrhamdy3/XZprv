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

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")

from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from ..acceptance import format_report, run_acceptance  # noqa: E402
from ..engines.mock import MockRecoveryEngine  # noqa: E402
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
    def __init__(self, shot_dir: str | None = None, live: bool = False, auto: bool = False) -> None:
        super().__init__(title="XZprv - test prototype")
        self.set_default_size(880, 720)
        self.set_border_width(12)
        self.shot_dir = Path(shot_dir) if shot_dir else None
        self.live = live
        self.busy = False

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.add(outer)

        banner = Gtk.Label(label=WARNING)
        banner.set_line_wrap(True)
        banner.set_xalign(0)
        banner.get_style_context().add_class("warning")
        outer.pack_start(banner, False, False, 0)

        # -- asset choice ---------------------------------------------------
        asset_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18)
        self.radio_xmr = Gtk.RadioButton.new_with_label_from_widget(None, "Monero (XMR)")
        self.radio_zec = Gtk.RadioButton.new_with_label_from_widget(self.radio_xmr, "Zcash (ZEC)")
        self.radio_xmr.set_active(True)
        asset_box.pack_start(Gtk.Label(label="Asset:"), False, False, 0)
        asset_box.pack_start(self.radio_xmr, False, False, 0)
        asset_box.pack_start(self.radio_zec, False, False, 0)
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
            ("zec_native", "ZEC  native engine (librustzcash)"),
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
        if auto and self.shot_dir:
            GLib.timeout_add(900, self._auto_step, 0)

    # -- helpers -----------------------------------------------------------
    def selected_asset(self) -> Asset:
        return Asset.ZEC if self.radio_zec.get_active() else Asset.XMR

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
        zec_usable, zec_reason = LibrustzcashEngine().available()
        self.status_labels["zec_native"].set_text(
            "ZEC  native engine (librustzcash): "
            + ("available - " + zec_reason if zec_usable else "not integrated - " + zec_reason)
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

                result = xmr_testnet.run(binary, blocks=65)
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
                chunks.append(
                    "ZEC next step: no Python binding for librustzcash is verified for this project, "
                    "so the ZEC route needs a decision (bind the Rust library, or run it as a "
                    "separate engine process) before any recovery can be tested."
                )
            chunks.append("")

        mock = MockRecoveryEngine(asset)
        mock_report = run_acceptance(mock, fixture)
        chunks.append("SYNTHETIC ENGINE (replays the fixture, recovers nothing)")
        chunks.append(format_report([mock_report]).rstrip())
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
        if asset is Asset.ZEC:
            self.radio_zec.clicked()
        else:
            self.radio_xmr.clicked()
        self.write(self._collect(asset, live))
        self.view.get_buffer().place_cursor(self.view.get_buffer().get_start_iter())
        self.refresh_status()
        self._pump()

    @staticmethod
    def _pump() -> None:
        for _ in range(40):
            while Gtk.events_pending():
                Gtk.main_iteration()

    def capture(self, name: str) -> None:
        """Save a PNG of the window.

        The screenshot is taken from the X server with ImageMagick's ``import``
        rather than through Gdk: capturing a Gdk pixbuf while GTK is mid-redraw
        trips a cairo assertion in this environment, and a crash is worse
        evidence than a slightly wider frame.
        """
        if not self.shot_dir:
            return
        self.shot_dir.mkdir(parents=True, exist_ok=True)
        target = str(self.shot_dir / name)
        import shutil
        import subprocess

        window = self.get_window()
        if window is None:
            return
        width, height = window.get_width(), window.get_height()
        pixbuf = Gdk.pixbuf_get_from_window(window, 0, 0, width, height)
        if pixbuf is not None:
            pixbuf.savev(target, "png", [], [])

    def _auto_step(self, step: int) -> bool:
        self._pump()
        if step == 0:
            self.capture("01-initial.png")
            self._run_sync(Asset.XMR, live=False)
            self.capture("02-xmr-check.png")
        elif step == 1:
            self._run_sync(Asset.ZEC, live=False)
            self.capture("03-zec-check.png")
        elif step == 2:
            if os.environ.get("XZPRV_MONERO_BIN"):
                self._run_sync(Asset.XMR, live=True)
                self.capture("04-xmr-local-testnet.png")
        elif step == 3:
            Gtk.main_quit()
            return False
        GLib.timeout_add(400, self._auto_step, step + 1)
        return False


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="XZprv test console")
    parser.add_argument("--screenshot-dir", default=None, help="capture PNGs of each state here")
    parser.add_argument("--auto", action="store_true", help="walk the states and quit")
    parser.add_argument("--live", action="store_true", help="tick the local testnet box at start")
    args = parser.parse_args(argv)

    window = TestConsole(shot_dir=args.screenshot_dir, live=args.live, auto=args.auto)
    window.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
