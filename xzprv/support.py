# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The Support Monero panel: one address, shown, never spent.

What this is: the Monero project's **General Fund** address, published by the
Monero project itself. What it is not: this wallet author's address, and not a
feature of this wallet that moves money. The panel itself has no send, no
signing and no broadcast behind it, so it can only show an address and let the
reader pay from their own wallet.

Where the address comes from, and when it was checked:

* the Monero project's contributing page,
  ``www.getmonero.org/get-started/contributing/``, section "Donate", subsection
  "General Fund", which prints it as the Monero donation address; the same
  section prints a separate view-only primary address and view key, which this
  panel deliberately does not show;
* the Monero Community Crowdfunding System donation page,
  ``ccs.getmonero.org/donate/``, which prints the same address above the "Send!"
  step.

Both pages were read on 2026-12-15 and carried the same 95-character address.
If they ever disagree, the panel is wrong and the address must not be shown
until someone reads both pages again. The test file records the same date.

The address is a public donation address, not a key: publishing it discloses
nothing, and it cannot be spent from.
"""

from __future__ import annotations

import json
import textwrap
from typing import Sequence

from . import qr

ADDRESS = "888tNkZrPN6JsEgekjMnABU4TBzc2Dt29EPAvkRxbANsAnjyPbb3iQ1YBRk1UXcdRsiKc9dhwMVgN5S9cQUiyoogDavup3H"
FUND = "Monero General Fund"
SOURCES = (
    "www.getmonero.org/get-started/contributing/",
    "ccs.getmonero.org/donate/",
)
CHECKED_ON = "2026-12-15"

WHAT_IT_IS = (
    f"This is the {FUND} address, published by the Monero project itself. It is not "
    "this wallet's author's address: nothing sent here reaches the person who wrote "
    "XZprv, and this wallet takes no cut of it."
)
WHAT_IT_IS_NOT = (
    "This panel cannot pay it: it shows the address and can save its QR code, and "
    "nothing behind the panel sends, signs or broadcasts. Sending is its own "
    "command: xzprv send sends on stagenet by default, and mainnet needs "
    "--accept-mainnet-risk. Pay from your own wallet: scan the code, or copy the "
    "address below."
)


def panel_lines(show_qr: bool = True, indent: str = "  ", width: int = 78) -> list[str]:
    """The panel as plain lines, so the terminal and the console say the same thing."""

    lines = [
        "Support Monero",
        "",
    ]
    lines += textwrap.wrap(WHAT_IT_IS, width=width) + [""]
    lines += textwrap.wrap(WHAT_IT_IS_NOT, width=width) + [""]
    lines += [
        f"{FUND} address (checked {CHECKED_ON} against both pages named below):",
        "",
        f"{indent}{ADDRESS}",
        "",
    ]
    if show_qr:
        lines += [
            "The same address as a QR code:",
            "",
        ]
        lines += [f"{indent}{line}" if line else "" for line in qr.to_terminal(qr.encode(ADDRESS)).splitlines()]
        lines.append("")
    lines += [
        "Where this address comes from, so you can check it yourself:",
    ]
    lines += [f"{indent}{source}" for source in SOURCES]
    lines.append("")
    return lines


def write_qr_png(path: str, scale: int = 8) -> int:
    """Write the panel's QR code to ``path`` and return how many bytes landed."""

    return qr.write_png(path, qr.encode(ADDRESS), scale=scale)


def as_dict(png_path: str | None = None) -> dict:
    matrix = qr.encode(ADDRESS)
    payload = {
        "fund": FUND,
        "address": ADDRESS,
        "checked_on": CHECKED_ON,
        "sources": list(SOURCES),
        "what_it_is": WHAT_IT_IS,
        "what_it_is_not": WHAT_IT_IS_NOT,
        "can_send": False,
        "qr": qr.describe(matrix),
    }
    if png_path:
        payload["qr"]["png_path"] = png_path
    return payload


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="xzprv support",
        description=(
            "Show the Monero project's General Fund address, with a QR code. "
            "Display only: this command shows the address and cannot pay it."
        ),
    )
    parser.add_argument("--no-qr", action="store_true", help="print the address without the QR code")
    parser.add_argument("--png", default=None, help="also write the QR code to this PNG path")
    parser.add_argument(
        "--scale", type=qr.scale_type, default=8, help="pixels per module in the PNG (default 8)"
    )
    parser.add_argument("--json", action="store_true", help="emit JSON")
    args = parser.parse_args(argv)

    if args.png:
        written = qr.write_png(args.png, qr.encode(ADDRESS), scale=args.scale)
    else:
        written = 0

    if args.json:
        print(json.dumps(as_dict(args.png if args.png else None), indent=2))
    else:
        print("\n".join(panel_lines(show_qr=not args.no_qr)).rstrip())
        if args.png:
            print(f"\nQR code written to {args.png} ({written} bytes, {args.scale} pixels per module).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
