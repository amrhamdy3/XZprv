# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The test console's GTK shell.

Everything this window decides or prints comes from ``xzprv.ui.console``, which
imports no GTK and can be imported on a machine with no display. This module
builds widgets, connects signals and paints what that module hands it; it holds
no text of its own and no decision about what a run reports.

The console is deliberately a test console, not a wallet:

* it never asks for a seed, a key or a password;
* it shows fixture and chain values as *test* values, never as a real balance;
* it has no send, receive or sign control;
* an engine that is not integrated is shown as unavailable, with the reason.
"""

from __future__ import annotations

import threading

import gi


gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")

from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from ..models import Asset  # noqa: E402
from . import console  # noqa: E402


class TestConsole(Gtk.Window):
    def __init__(self, live: bool = False, auto: bool = False, only_live: bool = False) -> None:
        super().__init__(title=console.WINDOW_TITLE)
        self.set_default_size(880, 790)
        self.set_border_width(12)
        self.live = live
        self.only_live = only_live
        self.busy = False
        self.support = console.support_panel()

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.add(outer)

        banner = Gtk.Label(label=console.WARNING)
        banner.set_line_wrap(True)
        banner.set_xalign(0)
        banner.get_style_context().add_class("warning")
        outer.pack_start(banner, False, False, 0)

        # -- asset ----------------------------------------------------------
        # One asset. There used to be a second button; the project serves
        # Monero only, so this line states what the run below will check.
        asset_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        asset_box.pack_start(Gtk.Label(label=console.ASSET_LABEL), False, False, 0)
        outer.pack_start(asset_box, False, False, 0)

        # -- actions --------------------------------------------------------
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.run_button = Gtk.Button(label=console.RUN_LABEL)
        self.run_button.connect("clicked", self.on_run_clicked)
        actions.pack_start(self.run_button, False, False, 0)

        self.live_check = Gtk.CheckButton(label=console.LIVE_LABEL)
        self.live_check.set_active(live)
        if not console.live_available():
            self.live_check.set_sensitive(False)
            self.live_check.set_tooltip_text(console.LIVE_TOOLTIP)
        actions.pack_start(self.live_check, False, False, 0)
        outer.pack_start(actions, False, False, 0)

        # -- engine status --------------------------------------------------
        status_frame = Gtk.Frame(label=console.FRAME_ENGINE_STATUS)
        status_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        status_box.set_border_width(8)
        status_frame.add(status_box)
        # One line per engine, built from the engine list itself: a line can
        # never claim more than the engine behind it reports, and a new engine
        # appears here without anyone editing this file.
        self.status_labels = {}
        for engine in console.engines():
            label = Gtk.Label(label=console.status_placeholder(engine))
            label.set_xalign(0)
            label.set_line_wrap(True)
            self.status_labels[engine.engine_id] = label
            status_box.pack_start(label, False, False, 0)
        outer.pack_start(status_frame, False, False, 0)

        # -- results --------------------------------------------------------
        results_frame = Gtk.Frame(label=console.FRAME_RESULTS)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.set_min_content_height(140)
        self.view = Gtk.TextView()
        self.view.set_editable(False)
        self.view.set_cursor_visible(False)
        self.view.set_monospace(True)
        self.view.set_wrap_mode(Gtk.WrapMode.WORD)
        self.view.get_buffer().set_text(console.INITIAL_TEXT)
        scroller.add(self.view)
        results_frame.add(scroller)
        outer.pack_start(results_frame, True, True, 0)

        # -- support panel --------------------------------------------------
        # Display only. This panel has no send behind it, so it can show the
        # Monero project's address, let it be copied, and save the QR code as a
        # file. Nothing here can pay it.
        outer.pack_start(self._build_support_panel(), False, False, 0)

        footer = Gtk.Label(label=console.FOOTER)
        footer.set_line_wrap(True)
        footer.set_xalign(0)
        outer.pack_start(footer, False, False, 0)

        self.refresh_status()
        self.connect("destroy", Gtk.main_quit)
        if auto:
            GLib.timeout_add(900, self._auto_step, 0)

    def _build_support_panel(self) -> Gtk.Frame:
        frame = Gtk.Frame(label=console.FRAME_SUPPORT)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(8)
        frame.add(box)

        note = Gtk.Label(label=self.support.note)
        note.set_line_wrap(True)
        note.set_xalign(0)
        note.set_selectable(True)
        box.pack_start(note, False, False, 0)

        # The entry spans the panel on its own row so the whole 95-character
        # address is on screen: a copy button is convenient, but a reader who
        # wants to compare it against the Monero project's page has to see all
        # of it, not an ellipsis.
        self.support_entry = Gtk.Entry()
        self.support_entry.set_text(self.support.address)
        # Read-only but selectable: the address can be copied out and cannot be
        # typed over, so what is on screen is always the verified constant.
        self.support_entry.set_editable(self.support.address_editable)
        self.support_entry.set_width_chars(len(self.support.address))
        box.pack_start(self.support_entry, False, False, 0)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        copy_button = Gtk.Button(label=self.support.buttons[0])
        copy_button.connect("clicked", self._on_copy_address)
        row.pack_start(copy_button, False, False, 0)
        save_button = Gtk.Button(label=self.support.buttons[1])
        save_button.connect("clicked", self._on_save_qr)
        row.pack_start(save_button, False, False, 0)
        box.pack_start(row, False, False, 0)

        self.support_status = Gtk.Label(label=self.support.status)
        self.support_status.set_line_wrap(True)
        self.support_status.set_xalign(0)
        box.pack_start(self.support_status, False, False, 0)
        return frame

    def _on_copy_address(self, _button) -> None:
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clipboard.set_text(self.support.address, -1)
        clipboard.store()
        self.support_status.set_text(console.copied_message())

    def _on_save_qr(self, _button) -> None:
        dialog = Gtk.FileChooserDialog(
            title=console.QR_DIALOG_TITLE,
            action=Gtk.FileChooserAction.SAVE,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_SAVE, Gtk.ResponseType.OK
        )
        dialog.set_do_overwrite_confirmation(True)
        dialog.set_current_name(console.QR_FILENAME)
        try:
            if dialog.run() == Gtk.ResponseType.OK and dialog.get_filename():
                path = dialog.get_filename()
                written = console.write_qr_png(path)
                self.support_status.set_text(console.qr_saved_message(path, written))
        finally:
            dialog.destroy()

    # -- helpers -----------------------------------------------------------
    def write(self, text: str) -> None:
        self.view.get_buffer().set_text(text)

    def refresh_status(self) -> None:
        """Every line comes from the engine it names, never from a guess here."""

        for engine_id, line in console.status_lines().items():
            label = self.status_labels.get(engine_id)
            if label is None:
                continue
            label.set_text(line)

    def _collect(self, asset: Asset, live: bool) -> str:
        return console.collect(asset, live)

    # -- run ---------------------------------------------------------------
    def on_run_clicked(self, _button) -> None:
        if self.busy:
            return
        asset = Asset.XMR
        live = self.live_check.get_active() and self.live_check.get_sensitive()
        self.busy = True
        self.run_button.set_sensitive(False)
        self.write(console.running_text(asset))
        thread = threading.Thread(target=self._worker, args=(asset, live), daemon=True)
        thread.start()

    def _worker(self, asset: Asset, live: bool) -> None:
        try:
            text = self._collect(asset, live)
        except Exception as exc:  # noqa: BLE001 - surfaced in the window
            text = console.failure_text(exc)
        GLib.idle_add(self._finish, text)

    def _finish(self, text: str) -> bool:
        self.write(text)
        self.refresh_status()
        self.run_button.set_sensitive(True)
        self.busy = False
        return False

    def _run_sync(self, asset: Asset, live: bool) -> None:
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
        print(console.announce_text(state), flush=True)

    def _auto_step(self, step: int) -> bool:
        self._pump()
        if self.only_live:
            # Only the slow state, and in the worker thread the button uses, so the
            # window keeps drawing while the throwaway chain is mined and spent.
            if step == 0 and console.live_available():
                self.live_check.set_active(True)
                # The handler is a Gtk button callback: the button it takes is
                # unused, but it still has to be passed.
                self.on_run_clicked(None)
                GLib.timeout_add(1000, self._auto_step, 1)
                return False
            if self.busy:
                GLib.timeout_add(1000, self._auto_step, step)
                return False
            self.announce("3-xmr-local-testnet")
            Gtk.main_quit()
            return False
        if step == 0:
            self.announce("1-initial")
            self._run_sync(Asset.XMR, live=False)
            self.announce("2-xmr-check")
        elif step == 1:
            if console.live_available():
                self._run_sync(Asset.XMR, live=True)
                self.announce("3-xmr-local-testnet")
        elif step == 2:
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
        for line in console.no_display_message(exc):
            print(line)
        return console.NO_DISPLAY_EXIT
    window.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
