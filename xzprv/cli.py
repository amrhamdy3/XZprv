# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The command line for XZprv.

One entry point, and every command below is also importable:

* ``checks``     list the named acceptance checks and what each one proves;
* ``acceptance`` run the recovery acceptance harness over every known engine;
* ``live-xmr``   build a throwaway local Monero testnet chain, spend on it, and
                 check that the official engine recovers the wallet the chain
                 describes;
* ``live-ringct`` the same check on a local chain where RingCT is active, so the
                 amounts are hidden and the change has to be proven by spending
                 it;
* ``address``    show the wallet's own address, with a QR code;
* ``receive``    show the address, and with --watch wait for a payment to arrive;
* ``send``       send XMR through the engine, on stagenet, or on mainnet only
                 with an explicit opt-in and its warning;
* ``new``        create a wallet and show its seed once, with the warning;
* ``export-seed`` print the wallet's seed, for a wallet that has a password;
* ``restore``    restore a wallet from a seed and the height it was created at;
* ``set-password`` set or change the wallet file's password;
* ``live-stagenet`` receive a real payment and send one on a local stagenet chain;
* ``live-seed``  create a wallet with a password, export its seed, restore from it;
* ``support``    show the Monero project's General Fund address, with a QR code,
                 for anyone who wants to support Monero research; display only;
* ``scheme``     show which signature scheme Monero mainnet accepts today, and
                 why a post-quantum one is refused (``xzprv/crypto``);
* ``backup``     seal a backup or a wallet file to a hybrid key (X25519 with
                 ML-KEM-768), and open one again; needs the optional extra;
* ``ui``         open the test console.

The wallet commands talk to a node, because a wallet has to: stagenet by
default, mainnet only when the caller passes the opt-in and sees the warning.
Every send is built and signed inside the engine, relayed only when the caller
asked for it, and nothing here derives a key or signs. See
``docs/security-model.md`` for the boundaries this build keeps.
"""

from __future__ import annotations

import argparse
import sys
from typing import Sequence

from . import __version__, acceptance, exposure, walletcli
from .errors import FixtureError
from .engines.registry import all_engines
from .live import xmr_ringct, xmr_subaddress, xmr_testnet


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--fixtures",
        default=None,
        help="directory of fixture JSON files (default: the fixtures shipped in the package)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="xzprv",
        description=(
            "XZprv: a self-custody XMR wallet prototype. It restores a wallet, shows "
            "an address, receives and sends. Stagenet is the default network; mainnet "
            "is reachable only with an explicit opt-in and its warning. Test-only: no "
            "release claims, and no funds are handled by this build."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command")

    checks = subparsers.add_parser("checks", help="list the named acceptance checks")
    checks.add_argument("--json", action="store_true", help="emit JSON")

    acc = subparsers.add_parser("acceptance", help="run the acceptance harness")
    _add_common(acc)
    acc.add_argument("--json", action="store_true", help="emit JSON instead of a table")
    acc.add_argument("--only-mock", action="store_true", help="skip native engine adapters")

    live = subparsers.add_parser(
        "live-xmr", help="recover a wallet on a throwaway local Monero testnet chain"
    )
    live.add_argument(
        "--monero-bin",
        default=None,
        help="directory holding monerod and monero-wallet-rpc (default: $XZPRV_MONERO_BIN)",
    )
    live.add_argument("--blocks", type=int, default=70, help="blocks to mine before the spend")
    live.add_argument("--no-spend", action="store_true", help="skip the spend")
    live.add_argument("--json-out", default=None, help="write the full report here")
    live.add_argument("--keep", action="store_true", help="keep the throwaway data directory")

    matrix = subparsers.add_parser(
        "restore-matrix",
        help="restore four kinds of seed and check each against a throwaway local chain",
    )
    matrix.add_argument(
        "--monero-bin",
        default=None,
        help="directory holding monerod and monero-wallet-rpc (default: $XZPRV_MONERO_BIN)",
    )
    matrix.add_argument("--blocks", type=int, default=75, help="blocks to mine before the payments")
    matrix.add_argument("--json-out", default=None, help="write the full report here")
    matrix.add_argument("--workdir", default=None, help="where to keep the throwaway chain")

    demo = subparsers.add_parser(
        "demo-wrong-offset",
        help="restore a wallet without its seed offset and watch the tool catch it, on a local chain",
    )
    demo.add_argument(
        "--monero-bin",
        default=None,
        help="directory holding monerod and monero-wallet-rpc (default: $XZPRV_MONERO_BIN)",
    )
    demo.add_argument("--json-out", default=None, help="write the full report here")
    demo.add_argument(
        "--workdir",
        default=None,
        help="keep the throwaway chain and wallets here instead of deleting a temporary directory",
    )

    hidden = subparsers.add_parser(
        "live-ringct",
        help="recover a wallet on a local chain with RingCT active (hidden amounts)",
    )
    hidden.add_argument(
        "--monero-bin",
        default=None,
        help=(
            "directory holding monerod and monero-wallet-rpc (default: $XZPRV_MONERO_BIN); "
            "the wallet must be v0.18.5.5, see docs/status.md"
        ),
    )
    hidden.add_argument("--blocks", type=int, default=70, help="blocks to mine to the wallet under test")
    hidden.add_argument("--decoy-blocks", type=int, default=40, help="blocks mined to a second wallet, for ring decoys")
    hidden.add_argument("--json-out", default=None, help="write the full report here")
    hidden.add_argument("--keep", action="store_true", help="keep the throwaway data directory")

    sub = subparsers.add_parser(
        "live-subaddress",
        help="check subaddress recovery on the same local RingCT chain",
    )
    sub.add_argument(
        "--monero-bin",
        default=None,
        help=(
            "directory holding monerod and monero-wallet-rpc (default: $XZPRV_MONERO_BIN); "
            "the wallet must be v0.18.5.5, see docs/status.md"
        ),
    )
    sub.add_argument("--blocks", type=int, default=70, help="blocks to mine to the wallet under test")
    sub.add_argument("--decoy-blocks", type=int, default=40, help="blocks mined to the paying wallet")
    sub.add_argument("--json-out", default=None, help="write the full report here")
    sub.add_argument("--keep", action="store_true", help="keep the throwaway data directory")

    walletcli.add_address_parser(subparsers)
    walletcli.add_receive_parser(subparsers)
    walletcli.add_send_parser(subparsers)
    walletcli.add_new_parser(subparsers)
    walletcli.add_export_seed_parser(subparsers)
    walletcli.add_restore_parser(subparsers)
    walletcli.add_set_password_parser(subparsers)

    stagenet = subparsers.add_parser(
        "live-stagenet",
        help="receive a real payment and send one on a local stagenet chain",
    )
    stagenet.add_argument(
        "--monero-bin",
        default=None,
        help="directory holding monerod and monero-wallet-rpc (default: $XZPRV_MONERO_BIN)",
    )
    stagenet.add_argument("--workdir", default=None, help="where to build the throwaway chain")
    stagenet.add_argument("--keep", action="store_true", help="keep the throwaway data directory")
    stagenet.add_argument(
        "--public-node",
        default="",
        help="also open the wallet against this public stagenet daemon (HOST:PORT) and scan it",
    )
    stagenet.add_argument("--json-out", default=None, help="write the full report here")

    live_seed = subparsers.add_parser(
        "live-seed",
        help="create a wallet with a password, export its seed and restore from it, on a local stagenet chain",
    )
    live_seed.add_argument(
        "--monero-bin",
        default=None,
        help="directory holding monerod and monero-wallet-rpc (default: $XZPRV_MONERO_BIN)",
    )
    live_seed.add_argument("--workdir", default=None, help="where to build the throwaway chain")
    live_seed.add_argument("--keep", action="store_true", help="keep the throwaway data directory")
    live_seed.add_argument("--json-out", default=None, help="write the full report here")

    exp = subparsers.add_parser(
        "exposure",
        help="what an operation would disclose: address reuse, address export, a view key",
    )
    exp.add_argument("--receipt", default=None, help="an address you are about to be paid to")
    exp.add_argument(
        "--previous-receipt",
        action="append",
        default=[],
        help="an address that has already received a payment (repeatable)",
    )
    exp.add_argument("--export", dest="export_address", default=None, help="an address you are about to publish")
    exp.add_argument("--receipts", type=int, default=0, help="how many payments the exported address has")
    exp.add_argument("--view-key", dest="view_key_scope", default=None, help="'full' or 'scoped'")
    exp.add_argument("--json", action="store_true", help="emit JSON")

    support = subparsers.add_parser(
        "support",
        help="show the Monero project's General Fund address, with a QR code",
    )
    support.add_argument("--no-qr", action="store_true", help="print the address without the QR code")
    support.add_argument("--png", default=None, help="also write the QR code to this PNG path")
    from . import qr as _qr

    support.add_argument(
        "--scale", type=_qr.scale_type, default=8, help="pixels per module in the PNG (default 8)"
    )
    support.add_argument("--json", action="store_true", help="emit JSON")

    scheme = subparsers.add_parser(
        "scheme",
        help="show which signature scheme Monero mainnet accepts, and why a post-quantum one is refused",
    )
    scheme.add_argument("--json", action="store_true", help="emit JSON")
    backup = subparsers.add_parser(
        "backup",
        help="seal a backup or a wallet file to a hybrid key, and open it again",
    )
    backup.add_argument(
        "backup_args",
        nargs=argparse.REMAINDER,
        help="one of: keygen, suites, pubkey, seal, open, describe, restore-check, attest-keygen, attest, verify-attestation (run `xzprv backup --help`)",
    )

    ui = subparsers.add_parser("ui", help="open the test console (GTK 3)")
    ui.add_argument("--auto", action="store_true", help="walk the states, then quit")
    ui.add_argument("--live", action="store_true", help="tick the local testnet box at start")
    ui.add_argument(
        "--only-live", action="store_true", help="run only the local testnet state, then quit"
    )

    return parser



def _identity() -> tuple[str, str]:
    """The version, and the commit the build was stamped with, if it was."""

    version, _, commit = __version__.partition("+")
    return version, commit or "unknown"


def report() -> int:
    """What a stranger sees when they run this with no arguments.

    No network, no wallet, no external binaries required: the engine lines say
    what is missing instead of pretending, and the harness runs against the
    engines this machine actually has.
    """

    version, commit = _identity()
    print(f"XZprv {version} (build commit {commit})")
    print("stagenet by default; mainnet only with an explicit opt-in; test-only prototype")
    print()
    print("engines on this machine:")
    width = max(len(engine.engine_id) for engine in all_engines())
    for engine in all_engines():
        available, reason = engine.available()
        state = "available  " if available else "unavailable"
        print(f"  {engine.asset.value:<4} {engine.engine_id:<{width}}  {state}  {reason}")
    print()
    print(f"{len(acceptance.CHECK_CATALOGUE)} named checks are catalogued; run `xzprv checks` to read them.")
    print()
    return acceptance.main([])


def _forward_live_args(args: argparse.Namespace) -> list[str]:
    """Build the arguments for a live harness in its existing option order."""

    order = {
        "restore-matrix": ("monero_bin", "workdir", "blocks", "json_out"),
        "demo-wrong-offset": ("monero_bin", "workdir", "json_out"),
        "live-stagenet": ("monero_bin", "workdir", "keep", "public_node", "json_out"),
        "live-seed": ("monero_bin", "workdir", "keep", "json_out"),
        "live-xmr": ("monero_bin", "blocks", "no_spend", "json_out", "keep"),
        "live-ringct": ("monero_bin", "blocks", "decoy_blocks", "json_out", "keep"),
        "live-subaddress": ("monero_bin", "blocks", "decoy_blocks", "json_out", "keep"),
    }[args.command]
    flags = {
        "monero_bin": "--monero-bin",
        "workdir": "--workdir",
        "blocks": "--blocks",
        "decoy_blocks": "--decoy-blocks",
        "json_out": "--json-out",
        "keep": "--keep",
        "no_spend": "--no-spend",
        "public_node": "--public-node",
    }
    booleans = {"keep", "no_spend"}
    counts = {"blocks", "decoy_blocks"}
    forwarded = []
    for name in order:
        value = getattr(args, name)
        if name in booleans:
            if value:
                forwarded.append(flags[name])
        elif name in counts:
            if value is not None:
                forwarded.extend((flags[name], str(value)))
        elif value:
            forwarded.extend((flags[name], value))
    return forwarded


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command is None:
        return report()

    if args.command in walletcli.COMMANDS:
        return walletcli.run(args)

    if args.command == "restore-matrix":
        from .live import xmr_matrix

        return xmr_matrix.main(_forward_live_args(args))

    if args.command == "demo-wrong-offset":
        from .live import xmr_demo

        return xmr_demo.main(_forward_live_args(args))

    if args.command == "live-stagenet":
        from .live import xmr_stagenet

        return xmr_stagenet.main(_forward_live_args(args))

    if args.command == "live-seed":
        from .live import xmr_seed

        return xmr_seed.main(_forward_live_args(args))

    if args.command == "checks":
        return acceptance.list_checks(as_json=args.json)

    if args.command == "acceptance":
        forwarded: list[str] = ["--fixtures", args.fixtures] if args.fixtures else []
        if args.json:
            forwarded.append("--json")
        if args.only_mock:
            forwarded.append("--only-mock")
        try:
            return acceptance.main(forwarded)
        except FixtureError as exc:
            # A typo in --fixtures, an empty directory, a malformed file: a usage
            # error about the argument, which exits 2 with one line.
            print(f"refused: {exc}", file=sys.stderr)
            return 2

    if args.command == "live-xmr":
        return xmr_testnet.main(_forward_live_args(args))

    if args.command == "live-ringct":
        return xmr_ringct.main(_forward_live_args(args))

    if args.command == "live-subaddress":
        return xmr_subaddress.main(_forward_live_args(args))

    if args.command == "exposure":
        items = []
        if args.receipt:
            items += exposure.assess_receipt(args.receipt, args.previous_receipt)
        if args.export_address:
            items += exposure.assess_address_export(args.export_address, args.receipts)
        if args.view_key_scope:
            try:
                items += exposure.assess_view_key(args.view_key_scope)
            except ValueError as exc:
                # The help says 'full' or 'scoped'; anything else is a usage error
                # and exits 2 like every other one, not a ValueError out of a
                # command that only prints warnings.
                parser.error(str(exc))
        if not items:
            parser.error("exposure needs --receipt, --export or --view-key")
        summary = exposure.summarise(items)
        if args.json:
            import json

            print(json.dumps(summary, indent=2))
        else:
            for item in summary["items"]:
                print(f"[{item['severity']}] {item['kind']}: {item['message']}")
            print(f"\n{summary['warnings']} warning(s)")
        return 0

    if args.command == "support":
        from . import support as support_panel

        forwarded = []
        if args.no_qr:
            forwarded.append("--no-qr")
        if args.png:
            forwarded += ["--png", args.png]
        forwarded += ["--scale", str(args.scale)]
        if args.json:
            forwarded.append("--json")
        return support_panel.main(forwarded)

    if args.command == "scheme":
        from . import crypto

        if args.json:
            import json

            print(
                json.dumps(
                    {
                        "schemes": [item.as_dict() for item in crypto.all_schemes()],
                        "plug_in_point": crypto.plug_in_point(),
                    },
                    indent=2,
                )
            )
            return 0
        for line in crypto.describe():
            print(line)
        return 0
    if args.command == "backup":
        from .backup import cli as backup_cli

        return backup_cli.main(args.backup_args)

    if args.command == "ui":
        try:
            from .ui.app import main as ui_main
        except ImportError as exc:
            # The console needs GTK through PyGObject, which the harness does not.
            # A missing module is a missing display stack, not a crash: say so in
            # one line, the same way a missing display is reported.
            print(f"xzprv ui: the console needs GTK 3 through PyGObject, which is not installed ({exc}).")
            print("The harness and the CLI need nothing beyond Python 3.11; only the console needs GTK.")
            print("On Debian/Ubuntu: apt install python3-gi gir1.2-gtk-3.0")
            return 2

        forwarded = []
        if args.auto:
            forwarded.append("--auto")
        if args.live:
            forwarded.append("--live")
        if args.only_live:
            forwarded.append("--only-live")
        return ui_main(forwarded)

    parser.error(f"unknown command {args.command!r}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
