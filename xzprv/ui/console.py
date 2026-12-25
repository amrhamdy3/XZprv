# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The console's decisions and formatting, with no GTK in the way.

``app.py`` is the GTK shell: it builds widgets, connects signals and paints what
this module hands it. Everything that decides *what* the console says or shows
lives here, in plain Python, so the console can be imported and checked on a
machine with no display. That is the seam: a change in what the console reports
is a change in this module, and the tests call it instead of reading the shell's
source.

What the console is, and is not, still holds here:

* it never asks for a seed, a key or a password;
* it shows fixture and chain values as *test* values, never as a real balance;
* it has no send, receive or sign control;
* an engine that is not integrated is shown as unavailable, with the reason.

It runs the same acceptance harness the command line uses, so what the window
shows is the harness's own verdict, not a friendlier restatement of it.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping

from .. import support
from ..acceptance import format_report, run_acceptance
from ..engines.base import WalletEngine
from ..engines.mock import MockRecoveryEngine
from ..engines.registry import all_engines
from ..engines.xmr_rpc import MoneroWalletRpcEngine
from ..exposure import console_lines
from ..fixtures import Fixture, load_fixture, shipped_fixtures_dir
from ..models import Asset

# The fixtures come from the package, not from the source tree: an installed
# wheel has no tests/ directory, and a console that looked there reported every
# engine as missing its fixture.
FIXTURES = {
    Asset.XMR: "xmr-synthetic-0001.json",
}

WINDOW_TITLE = "XZprv - test prototype"

WARNING = (
    "Test build. No funds of its own, and it sends on stagenet by default; "
    "mainnet needs --accept-mainnet-risk. Every number below is a test value."
)

ASSET_LABEL = "Asset: Monero (XMR)"
RUN_LABEL = "Run recovery check"
LIVE_LABEL = "Also run the local testnet check (slow, ~1 min)"
LIVE_TOOLTIP = (
    "Set XZPRV_MONERO_BIN to the folder with monerod and monero-wallet-rpc to enable this."
)

FRAME_ENGINE_STATUS = "Engine status"
FRAME_RESULTS = "Recovery check results"
FRAME_SUPPORT = "Support Monero"

QR_DIALOG_TITLE = "Save the Monero General Fund QR code"
QR_FILENAME = "monero-general-fund-qr.png"

INITIAL_TEXT = (
    "Press \"Run recovery check\" to run the acceptance harness.\n\n"
    "What it does: loads the synthetic fixture for the chosen asset, runs the\n"
    "synthetic engine through the harness, and reports the native engine's real\n"
    "state. With the local testnet box ticked it also starts a throwaway Monero\n"
    "testnet daemon on this machine, mines a throwaway wallet, and checks that the\n"
    "official engine recovers the same address, balance and history the chain shows.\n"
)

FOOTER = (
    "Not a wallet. No seed, key or password field exists on this screen, and this "
    "screen cannot send or sign; xzprv send can, on stagenet by default and on "
    "mainnet only behind --accept-mainnet-risk. Nothing here is a guarantee of "
    "safety. XMR recovery is proven on a throwaway local chain."
)

# What `main` exits with when there is no display to draw on.
NO_DISPLAY_EXIT = 2


def engines() -> list[WalletEngine]:
    """The engines the console lists, in the order it lists them."""

    return all_engines()


def status_placeholder(engine: WalletEngine) -> str:
    """The line a status row carries before the first refresh."""

    return f"{engine.asset.value}  {engine.engine_id}: ..."


def status_line(engine: WalletEngine) -> str:
    """One status row, from the engine it names and from nothing else."""

    usable, reason = engine.available()
    return (
        f"{engine.asset.value}  {engine.engine_id} ({engine.kind.value}): "
        + ("available - " + reason if usable else "unavailable - " + reason)
    )


def status_lines(engines_now: Iterable[WalletEngine] | None = None) -> dict[str, str]:
    """Every status row, keyed by engine id. One row per engine, no more."""

    listed = all_engines() if engines_now is None else list(engines_now)
    return {engine.engine_id: status_line(engine) for engine in listed}


def live_available(environ: Mapping[str, str] | None = None) -> bool:
    """Whether the slow local testnet run can be offered at all."""

    env = os.environ if environ is None else environ
    return bool(env.get("XZPRV_MONERO_BIN"))


def fixture_path(asset: Asset) -> Path:
    """Where the fixture for an asset is read from: the installed package."""

    return shipped_fixtures_dir() / FIXTURES[asset]


def running_text(asset: Asset) -> str:
    return f"running the {asset.value} recovery check...\n"


def failure_text(exc: BaseException) -> str:
    """A failed run as one line the window can show, never a raw traceback."""

    return f"the check did not finish: {exc.__class__.__name__}: {exc}\n"


def announce_text(state: str) -> str:
    """The line that says a state is on screen, for an outside process to photograph."""

    return f"[ui] ready {state}"


def no_display_message(exc: BaseException) -> tuple[str, ...]:
    """What the console prints when it cannot open a display."""

    return (
        f"xzprv ui: no display available ({exc}).",
        "The console needs GTK 3 and a display: run it on a desktop session, or under Xvfb",
        "(see `make capture-ui`, which drives it headless and photographs the states).",
    )


def _live_chunks(result: Mapping[str, object]) -> list[str]:
    """The local testnet section, formatted from what the live run returns."""

    chunks = [
        "LOCAL TESTNET CHECK (real engine, throwaway local chain)",
        "  chain: {} daemon {} tip {} with {} coinbase outputs, {} piconero total".format(
            result["nettype"],
            result["daemon_version"],
            result["chain_tip"],
            result["coinbase_rows"],
            result["chain_total_piconero"],
        ),
        # The live run reports the chain-derived expectation as a block;
        # chain_spendable_piconero was the older flat key and no longer exists,
        # so read the value where it lives now.
        "  expected spendable from the chain: {} piconero".format(
            result["expected"]["spendable_piconero"]
        ),
    ]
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
    return chunks


def collect(
    asset: Asset,
    live: bool,
    *,
    environ: Mapping[str, str] | None = None,
    native_engine: WalletEngine | None = None,
    live_runner: Callable[..., Mapping[str, object]] | None = None,
) -> str:
    """The whole report the window shows for one run, as text.

    The engine and the live run can be passed in so the formatting is checked
    without a chain or a wallet; the window passes neither and gets the real
    ones.
    """

    env = os.environ if environ is None else environ
    fixture: Fixture = load_fixture(fixture_path(asset))
    chunks: list[str] = []

    if live:
        chunks.append("LOCAL TESTNET CHECK (real engine, throwaway local chain)")
        binary = env.get("XZPRV_MONERO_BIN", "")
        if not binary:
            chunks.append("  unavailable: XZPRV_MONERO_BIN is not set")
        else:
            if live_runner is None:
                from ..live import xmr_testnet

                live_runner = xmr_testnet.run
            result = live_runner(binary, blocks=60, verify_control=False)
            chunks.extend(_live_chunks(result))
        chunks.append("")
    else:
        native = native_engine if native_engine is not None else MoneroWalletRpcEngine(timeout=5.0)
        native_report = run_acceptance(native, fixture)
        chunks.append("NATIVE ENGINE")
        chunks.append(format_report([native_report]).rstrip())
        chunks.append("")

    mock = MockRecoveryEngine(asset)
    mock_report = run_acceptance(mock, fixture)
    chunks.append("SYNTHETIC ENGINE (replays the fixture, recovers nothing)")
    chunks.append(format_report([mock_report]).rstrip())
    chunks.append("")
    chunks.extend(console_lines(list(fixture.expected.addresses), len(fixture.expected.history)))
    return "\n".join(chunks).strip() + "\n"


def support_sources_line() -> str:
    """The footer of the panel: whose address it is and when it was checked."""

    return (
        f"Address published by the Monero project at {' and '.join(support.SOURCES)}, "
        f"checked {support.CHECKED_ON}."
    )


@dataclass(frozen=True)
class SupportPanel:
    """The support panel's contents, decided here and painted by the shell."""

    note: str
    address: str
    status: str
    buttons: tuple[str, ...]
    address_editable: bool


def support_panel() -> SupportPanel:
    """The panel read from ``xzprv.support``, never a copy of the address."""

    return SupportPanel(
        note=f"{support.WHAT_IT_IS} {support.WHAT_IT_IS_NOT}",
        address=support.ADDRESS,
        status=support_sources_line(),
        buttons=("Copy address", "Save QR code as PNG"),
        address_editable=False,
    )


def copied_message() -> str:
    return "Address copied to the clipboard. Nothing was sent anywhere."


def write_qr_png(path: str) -> int:
    """Save the panel's QR code, through the module that owns it."""

    return support.write_qr_png(path)


def qr_saved_message(path: str, written: int) -> str:
    return f"QR code saved to {path} ({written} bytes)."


__all__ = [
    "FIXTURES",
    "WINDOW_TITLE",
    "WARNING",
    "ASSET_LABEL",
    "RUN_LABEL",
    "LIVE_LABEL",
    "LIVE_TOOLTIP",
    "FRAME_ENGINE_STATUS",
    "FRAME_RESULTS",
    "FRAME_SUPPORT",
    "QR_DIALOG_TITLE",
    "QR_FILENAME",
    "INITIAL_TEXT",
    "FOOTER",
    "NO_DISPLAY_EXIT",
    "SupportPanel",
    "announce_text",
    "collect",
    "copied_message",
    "engines",
    "failure_text",
    "fixture_path",
    "live_available",
    "no_display_message",
    "qr_saved_message",
    "running_text",
    "status_line",
    "status_lines",
    "status_placeholder",
    "support_panel",
    "support_sources_line",
    "write_qr_png",
]
