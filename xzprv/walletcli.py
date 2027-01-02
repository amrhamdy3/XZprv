# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The three commands a wallet needs: show an address, receive, send.

They share one shape: take the network, start the engine through
:mod:`xzprv.walletd`, open the wallet file, check that the wallet's own address
belongs to the network that was asked for, and then do the one thing the
command is for. Nothing here holds a key, builds a transaction or signs.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
from pathlib import Path
from typing import Iterator

from . import chainstate, networks, qr, receive, seed, send, walletd
from .engines.xmr_rpc import MoneroWalletRpcEngine
from .errors import EngineError, XzprvError
from .networks import NetworkProfile, NetworkRefused

WALLET_DIR_ENV = "XZPRV_WALLET_DIR"

COMMANDS = ("address", "receive", "send", "new", "export-seed", "restore", "set-password")


def _default_wallet_dir() -> Path:
    raw = os.environ.get(WALLET_DIR_ENV, "").strip()
    return Path(raw).expanduser() if raw else Path.home() / ".xzprv" / "wallets"


def add_wallet_options(parser) -> None:
    """The options every wallet command shares."""

    parser.add_argument(
        "--network",
        default=networks.DEFAULT_NETWORK.value,
        choices=[item.value for item in networks.Network],
        help="stagenet (default), testnet, or mainnet with an explicit opt-in",
    )
    parser.add_argument(
        "--monero-bin",
        default=None,
        help=f"directory holding monero-wallet-rpc (default: ${walletd.BINARY_ENV})",
    )
    parser.add_argument(
        "--wallet-dir",
        default=None,
        help=f"directory holding the wallet file (default: ${WALLET_DIR_ENV} or ~/.xzprv/wallets)",
    )
    parser.add_argument("--wallet", default=walletd.DEFAULT_WALLET_NAME, help="wallet file name")
    parser.add_argument(
        "--daemon-address",
        default="",
        help="HOST:PORT of the node to use (default: loopback on this network's port)",
    )
    parser.add_argument("--create", action="store_true", help="create the wallet file if it is missing")
    parser.add_argument(
        "--accept-mainnet-risk",
        action="store_true",
        help="the explicit opt-in mainnet needs; read the warning it prints",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON")


def add_address_parser(subparsers):
    parser = subparsers.add_parser(
        "address", help="show the wallet's address for a network, with a QR code"
    )
    add_wallet_options(parser)
    parser.add_argument("--no-qr", action="store_true", help="print the address without the QR code")
    parser.add_argument("--png", default=None, help="also write the QR code to this PNG path")
    parser.add_argument("--scale", type=qr.scale_type, default=6, help="pixels per module in the PNG")
    parser.set_defaults(wallet_command="address")
    return parser


def add_receive_parser(subparsers):
    parser = subparsers.add_parser(
        "receive", help="show the wallet's address, and with --watch wait for a payment"
    )
    add_wallet_options(parser)
    parser.add_argument("--no-qr", action="store_true", help="print the address without the QR code")
    parser.add_argument("--watch", action="store_true", help="wait for an incoming payment")
    parser.add_argument("--expect", default=None, help="the amount you expect, in XMR")
    parser.add_argument("--timeout", type=float, default=600.0, help="seconds to wait (default 600)")
    parser.add_argument(
        "--confirmations",
        type=int,
        default=0,
        help="wait until the payment has this many confirmations (default 0: report as soon as it is seen)",
    )
    parser.set_defaults(wallet_command="receive")
    return parser


def add_send_parser(subparsers):
    parser = subparsers.add_parser(
        "send", help="send XMR: build and sign in the engine, relay only with --yes"
    )
    add_wallet_options(parser)
    parser.add_argument("--to", required=True, help="destination address")
    parser.add_argument("--amount", required=True, help="amount in XMR, for example 0.25")
    parser.add_argument(
        "--priority", type=int, default=0, choices=(0, 1, 2, 3), help="0 slowest fee to 3 fastest"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="build and sign, then stop: nothing is broadcast"
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help=(
            "relay the signed transaction; without it the transaction is signed and kept in the "
            "wallet, and this build never relays it afterwards"
        ),
    )
    parser.add_argument(
        "--confirm-address",
        default="",
        help="the destination typed again, exactly; a relay is refused unless it matches --to",
    )
    parser.add_argument(
        "--wait", type=int, default=0, help="wait for this many confirmations after relaying"
    )
    parser.set_defaults(wallet_command="send")
    return parser


def add_new_parser(subparsers):
    parser = subparsers.add_parser(
        "new", help="create a wallet and show its seed once, with the warning"
    )
    add_wallet_options(parser)
    parser.add_argument(
        "--no-confirm",
        action="store_true",
        help="do not ask for the phrase that confirms you wrote the seed down (for scripts)",
    )
    parser.add_argument(
        "--no-password",
        action="store_true",
        help="create the wallet with no password (not recommended: export-seed will refuse until one is set)",
    )
    parser.set_defaults(wallet_command="new")
    return parser


def add_export_seed_parser(subparsers):
    parser = subparsers.add_parser(
        "export-seed", help="print the wallet's seed; needs the wallet password"
    )
    add_wallet_options(parser)
    parser.add_argument(
        "--out", default=None, help="also write the seed to this new file (mode 0600, never overwritten)"
    )
    parser.set_defaults(wallet_command="export-seed")
    return parser


def add_restore_parser(subparsers):
    parser = subparsers.add_parser(
        "restore", help="restore a wallet from a seed and the block height it was created at"
    )
    add_wallet_options(parser)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--seed-file", default=None, help="file holding the seed (mode 0600)")
    source.add_argument("--seed-stdin", action="store_true", help="read the seed from standard input")
    parser.add_argument(
        "--height",
        type=int,
        required=True,
        help="the block height the wallet was created at; 0 scans the whole chain",
    )
    parser.add_argument("--no-password", action="store_true", help="restore without a wallet password")
    offset = parser.add_mutually_exclusive_group()
    offset.add_argument(
        "--seed-offset",
        default="",
        help=(
            "the passphrase the wallet was created with, if it had one. It is secret material and is "
            "passed to the engine only; a wallet restored without it is a different wallet. An argv "
            "value is visible to every local user through /proc/<pid>/cmdline while this command "
            "runs, and it lands in your shell history: prefer --seed-offset-file or "
            "--seed-offset-stdin"
        ),
    )
    offset.add_argument(
        "--seed-offset-file",
        default=None,
        help="a file holding the passphrase, read once (mode 0600, and not left in argv)",
    )
    offset.add_argument(
        "--seed-offset-stdin",
        action="store_true",
        help="read the passphrase from standard input, before the seed is read",
    )
    parser.add_argument(
        "--expect-address",
        default="",
        help=(
            "the address this wallet should have, as you know it from a payment you received or a "
            "backup. A restore that derives any other address is a different wallet, and is reported "
            "as a failure naming both, not as a success with a zero balance"
        ),
    )
    parser.set_defaults(wallet_command="restore")
    return parser


def add_set_password_parser(subparsers):
    parser = subparsers.add_parser("set-password", help="set or change the wallet file's password")
    add_wallet_options(parser)
    parser.set_defaults(wallet_command="set-password")
    return parser


def _gate(args) -> NetworkProfile:
    """The network this command may use, or a refusal that costs nothing.

    A mainnet request without the opt-in prints the warning and stops before any
    process is started, so the warning is always read before the money network
    is reachable.
    """

    try:
        prof = networks.require_allowed(args.network, opt_in=args.accept_mainnet_risk)
    except NetworkRefused as exc:
        print("WARNING, mainnet is real money:")
        for line in networks.MAINNET_WARNING:
            print(f"  - {line}")
        print(f"refused: {exc}")
        raise SystemExit(2) from exc
    if prof.requires_opt_in:
        print("WARNING, mainnet is real money:")
        for line in networks.MAINNET_WARNING:
            print(f"  - {line}")
        print("opt-in accepted with --accept-mainnet-risk")
        print()
    return prof


def _spec(args, prof: NetworkProfile) -> walletd.WalletSpec:
    """The engine's configuration for this command, built once."""

    wallet_dir = Path(args.wallet_dir).expanduser() if args.wallet_dir else _default_wallet_dir()
    return walletd.WalletSpec(
        network=prof.network,
        wallet_dir=wallet_dir,
        wallet_name=args.wallet,
        daemon_address=args.daemon_address,
        monero_bin=args.monero_bin,
        log_dir=wallet_dir / "logs",
        opt_in_mainnet=args.accept_mainnet_risk,
    )


@contextlib.contextmanager
def _session(args) -> Iterator[tuple[MoneroWalletRpcEngine, walletd.WalletSpec, str]]:
    prof = _gate(args)
    spec = _spec(args, prof)
    with walletd.WalletDaemon(spec) as engine:
        address = walletd.ensure_wallet(engine, spec, create=args.create)
        on_network, why = walletd.watch_daemon(engine, spec)
        if not on_network:
            raise walletd.WalletDaemonError(f"refusing to use this wallet: {why}")
        yield engine, spec, address


def _address_lines(card: receive.AddressCard, spec: walletd.WalletSpec, *, show_qr: bool) -> list[str]:
    trusted = " (trusted: on this machine)" if walletd.is_loopback_daemon(spec.resolved_daemon) else ""
    lines = [
        f"network: {networks.profile(spec.network).label}",
        f"node: {spec.resolved_daemon}{trusted}",
        f"wallet file: {spec.wallet_dir / spec.wallet_name}",
        "",
    ]
    lines += list(card.lines())
    if show_qr:
        lines.append("")
        lines += qr.to_terminal(qr.encode(card.address)).splitlines()
    return lines


def _address_command(args) -> int:
    with _session(args) as (engine, spec, _address):
        card = receive.address_card(engine, spec.network)
        if args.png:
            qr.write_png(args.png, qr.encode(card.address), scale=args.scale)
        if args.json:
            print(
                json.dumps(
                    {
                        "address": card.address,
                        "network": card.network.value if card.network else None,
                        "matches_network": card.matches_network,
                        "wallet_file": str(spec.wallet_dir / spec.wallet_name),
                        "node": spec.resolved_daemon,
                        "disclosures": [item.as_dict() for item in card.disclosures],
                        "png": args.png,
                    },
                    indent=2,
                )
            )
            return 0 if card.matches_network else 1
        print("\n".join(_address_lines(card, spec, show_qr=not args.no_qr)).rstrip())
        if args.png:
            print(f"\nQR code written to {args.png}")
        return 0 if card.matches_network else 1


def _receive_command(args) -> int:
    with _session(args) as (engine, spec, address):
        card = receive.address_card(engine, spec.network)
        expect = receive.parse_xmr(args.expect) if args.expect else None
        if not args.json:
            print("\n".join(_address_lines(card, spec, show_qr=not args.no_qr)).rstrip())
            print()
        if not args.watch:
            if args.json:
                print(
                    json.dumps(
                        {
                            "address": card.address,
                            "network": card.network.value if card.network else None,
                            "matches_network": card.matches_network,
                            "watching": False,
                        },
                        indent=2,
                    )
                )
            else:
                print("nothing is being watched; pass --watch to wait for a payment")
            return 0

        known = receive.receipts_from_transfers(engine.incoming(), address=address, network=spec.network)
        if not args.json:
            print(
                "watching for a payment to this address"
                + (f" of exactly {args.expect} XMR" if args.expect else "")
                + f", for up to {args.timeout:.0f}s ({len(known)} earlier payment(s) ignored)"
            )
        try:
            receipts = receive.watch(
                engine,
                address=address,
                network=spec.network,
                seen=[item.key() for item in known],
                expect=expect,
                min_confirmations=max(0, args.confirmations),
                timeout=args.timeout,
            )
        except receive.ReceiveTimeout as exc:
            if args.json:
                print(
                    json.dumps(
                        {
                            "address": card.address,
                            "network": spec.network.value,
                            "received": [],
                            "timeout_seconds": args.timeout,
                            "saw_unmatched": [item.as_dict() for item in exc.receipts],
                        },
                        indent=2,
                    )
                )
            else:
                print(f"no matching payment arrived: {exc}")
                for item in exc.receipts:
                    print("  saw " + " / ".join(line.strip() for line in item.lines()))
                print("the address is still valid; run the command again to keep waiting")
            return 3

        if args.json:
            print(
                json.dumps(
                    {
                        "address": card.address,
                        "network": spec.network.value,
                        "received": [item.as_dict() for item in receipts],
                    },
                    indent=2,
                )
            )
            return 0
        for item in receipts:
            print("\n".join(item.lines()))
            print()
        print(f"{len(receipts)} payment(s) received")
        return 0


def _confirm_destination(args, destination: str) -> None:
    """The destination, typed again, before anything is built or started.

    A relay is the one irreversible thing this command does, and the address on
    screen is the thing worth checking. Every other check here compares the
    destination with itself: the network, the length, the balance. A paste or a
    clipboard that substituted an address of the same network passes all of them.
    Typing it again compares it with what the person meant.

    Two routes, so a script has one and a person has one: ``--confirm-address``
    carries the address typed again, and a terminal asks for it. Neither present
    is a refusal rather than a silent relay.
    """

    typed = (getattr(args, "confirm_address", "") or "").strip()
    if not typed:
        if not sys.stdin.isatty():
            raise send.SendRefused(
                "a relay needs the destination typed again, and this is not a terminal: pass "
                "--confirm-address with the same address as --to. Nothing was built."
            )
        typed = input("retype the destination address to confirm it: ").strip()
    if typed != destination:
        raise send.SendRefused(
            "the address typed again is not the one this send would pay: "
            f"{typed or '(nothing)'} against {destination}. Nothing was built, and nothing was sent."
        )


def _send_command(args) -> int:
    relay = bool(args.yes) and not args.dry_run
    amount = receive.parse_xmr(args.amount)
    if relay:
        # Before the engine is started: a substituted address costs no process.
        _confirm_destination(args, args.to.strip())
    with _session(args) as (engine, spec, _address):
        request = send.SendRequest(
            destination=args.to,
            amount=amount,
            network=spec.network,
            priority=args.priority,
            opt_in_mainnet=args.accept_mainnet_risk,
            relay=relay,
        )
        summary = send.preflight(engine, request)
        if not args.json:
            print(f"network: {summary['network']}")
            print(f"from:    {summary['own_address']}")
            print(f"to:      {summary['destination']} ({summary['destination_network']} address)")
            print(
                f"amount:  {receive.format_xmr(request.amount)} XMR ({request.amount} piconero), "
                f"spendable {receive.format_xmr(summary['spendable_piconero'])} XMR"
            )
            for note in summary["notes"]:
                print(f"note:    {note}")
        result = send.send(engine, request)
        # The transfer call has returned, so a transaction exists from here on and
        # it is reported before anything waits on it. A wait that runs out must not
        # be the reason the person never sees the id of a payment that is already
        # on the network, or the reason a timeout reads as nothing having happened.
        if not args.json:
            print()
            print("\n".join(result.lines()))
            if result.relayed:
                print(
                    "the transaction is relayed; it cannot be recalled, and it is not confirmed "
                    "until a block contains it"
                )
            else:
                print(
                    "nothing was broadcast: this transaction is signed and kept in the wallet, "
                    "which can still relay it"
                )
        confirmations = None
        if result.relayed and args.wait:
            status = send.confirm(engine, result.txid, want=args.wait, timeout=600.0)
            confirmations = status["confirmations"]
        if args.json:
            payload = result.as_dict()
            payload["confirmations"] = confirmations
            payload["dry_run"] = bool(args.dry_run)
            print(json.dumps(payload, indent=2))
            return 0
        if confirmations is not None:
            print(f"{confirmations} confirmation(s)")
        return 0


@contextlib.contextmanager
def _raw_session(args, *, prof: NetworkProfile | None = None, spec: walletd.WalletSpec | None = None):
    """Start the engine without opening a wallet: the command owns the password."""

    prof = prof or _gate(args)
    spec = spec or _spec(args, prof)
    with walletd.WalletDaemon(spec) as engine:
        yield engine, spec, prof


def _wallet_file(spec: walletd.WalletSpec) -> Path:
    return spec.wallet_dir / spec.wallet_name


def _wallet_path(args) -> Path:
    wallet_dir = Path(args.wallet_dir).expanduser() if args.wallet_dir else _default_wallet_dir()
    return wallet_dir / args.wallet


def _refuse_existing_path(target: Path) -> None:
    """Refuse before a process is started, so a refusal costs nothing."""

    if target.exists() or Path(str(target) + ".keys").exists():
        raise seed.SeedError(
            f"{target} already exists; this command never overwrites a wallet file"
        )


def _wallet_password() -> str:
    """The wallet password: from the environment when set, otherwise asked for."""

    from_env = os.environ.get(walletd.PASSWORD_ENV, "")
    return from_env if from_env else seed.password_from("wallet passphrase: ")


def _new_password() -> str:
    """A new wallet password, asked for twice, never echoed and never stored."""

    from_env = os.environ.get(walletd.PASSWORD_ENV, "")
    if from_env:
        return from_env
    first = seed.password_from(f"new wallet passphrase (at least {seed.MIN_PASSWORD_LENGTH} characters): ")
    second = seed.password_from("again: ")
    if first != second:
        raise seed.SeedError("the two passwords do not match; nothing was changed")
    if len(first) < seed.MIN_PASSWORD_LENGTH:
        raise seed.SeedError(f"a wallet password must be at least {seed.MIN_PASSWORD_LENGTH} characters")
    return first


def _birth_height(spec: walletd.WalletSpec, prof: NetworkProfile):
    """The height this wallet is made at, or a refusal when there is no node.

    A height is only a chain fact when a node reported it. The engine will answer
    a height question without one, from its hard-fork table, and on mainnet that
    number looks like the tip: a wallet recorded at such a height restores from
    the wrong place and scans history that is not its own, or misses its own.
    So on mainnet there is no wallet without a node, and elsewhere the height is
    recorded as missing rather than invented.
    """

    try:
        return chainstate.probe_chain(spec.resolved_daemon, prof.network)
    except chainstate.NoReachableNode as exc:
        if prof.requires_opt_in:
            print(f"refused: {exc}")
            raise SystemExit(2) from exc
        print(f"note: {exc}")
        return None


def _new_command(args) -> int:
    _refuse_existing_path(_wallet_path(args))
    prof = _gate(args)
    spec = _spec(args, prof)
    chain = _birth_height(spec, prof)
    with _raw_session(args, prof=prof, spec=spec) as (engine, spec, prof):
        password = "" if args.no_password else _new_password()
        confirm = None if args.no_confirm else input
        result = seed.new_wallet(
            engine,
            wallet_name=spec.wallet_name,
            network=prof.network,
            password=password,
            confirm=confirm,
            birth_height=chain.height if chain else None,
            birth_height_source=chain.source
            if chain
            else f"no node answered at {spec.resolved_daemon}, so no height was recorded",
        )
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print(f"wallet file: {_wallet_file(spec)}")
            print(f"address: {result['address']}")
            if not result["password_protected"]:
                print("no password was set: `xzprv export-seed` will refuse until you set one")
        return 0


def _export_seed_command(args) -> int:
    with _raw_session(args) as (engine, spec, _prof):
        password = _wallet_password()
        engine.open_wallet(spec.wallet_name, password)
        result = seed.export_seed(engine, password=password, out=args.out)
        if args.json:
            print(json.dumps(result, indent=2))
        return 0


def _expected_address(args) -> str:
    """The address the person says this wallet should have, checked before a node starts."""

    expected = (args.expect_address or "").strip()
    if not expected:
        return ""
    kind = networks.classify_address(expected)
    if kind is None:
        raise seed.SeedError(
            "--expect-address is not a Monero address this build knows; nothing was restored"
        )
    wanted = networks.Network(args.network)
    if kind is not wanted:
        raise seed.SeedError(
            f"--expect-address is a {networks.profile(kind).label} address and this restore is on "
            f"{networks.profile(wanted).label}; nothing was restored"
        )
    return expected


def _read_seed_offset(args) -> str:
    """The passphrase the wallet was created with, from wherever it was given.

    ``--seed-offset`` keeps working for the scripts that use it, but an argv
    value is readable by every local user through /proc while the command runs
    and is kept by the shell's history file, so the file and stdin routes are
    the ones the help points at.
    """

    if getattr(args, "seed_offset_file", None):
        path = Path(args.seed_offset_file).expanduser()
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise seed.SeedError(f"{path}: cannot read the passphrase file: {exc}") from exc
        return text.rstrip("\r\n")
    if getattr(args, "seed_offset_stdin", False):
        import sys

        return sys.stdin.readline().rstrip("\r\n")
    return args.seed_offset or ""


def _restore_command(args) -> int:
    _refuse_existing_path(_wallet_path(args))
    expected = _expected_address(args)
    seed_offset = _read_seed_offset(args)
    if args.seed_file:
        text = seed.read_seed_file(args.seed_file)
    else:
        import sys

        text = sys.stdin.read()
    # A seed that cannot be restored is refused before a node is started.
    seed.validate_seed(text)
    with _raw_session(args) as (engine, spec, prof):
        password = "" if args.no_password else _new_password()
        result = seed.restore_wallet(
            engine,
            wallet_name=spec.wallet_name,
            seed=text,
            restore_height=args.height,
            password=password,
            network=prof.network,
            seed_offset=seed_offset,
            expect_address=expected,
        )
        text = ""
        if result["address_matches_expected"] is False:
            # A different wallet is a failure, not a restore with a zero balance.
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print("\n".join(seed.wrong_wallet_lines(result, expected)))
            return 1
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print("\n".join(seed.restore_lines(result)))
        return 0


def _set_password_command(args) -> int:
    with _raw_session(args) as (engine, spec, _prof):
        current = _current_wallet_password(engine, spec)
        # The replacement is always asked for. Reading it from the environment
        # as well would mean one variable named both passwords, and the command
        # would silently set the password to the one the wallet already has.
        replacement = _asked_password()
        engine.change_password(current, replacement)
        print(f"the password on {_wallet_file(spec)} was changed; the seed and the address are unchanged")
        return 0


def _current_wallet_password(engine, spec) -> str:
    """The password the wallet has now: the environment's, or none at all."""

    from_env = os.environ.get(walletd.PASSWORD_ENV, "")
    if from_env:
        engine.open_wallet(spec.wallet_name, from_env)
        return from_env
    try:
        engine.open_wallet(spec.wallet_name, "")
    except EngineError:
        # It has a password this command was not told; ask for it.
        asked = seed.password_from("wallet passphrase: ")
        engine.open_wallet(spec.wallet_name, asked)
        return asked
    return ""


def _asked_password() -> str:
    """A new wallet password, asked for twice, never echoed, never from the environment."""

    first = seed.password_from(
        f"new wallet passphrase (at least {seed.MIN_PASSWORD_LENGTH} characters): "
    )
    second = seed.password_from("again: ")
    if first != second:
        raise seed.SeedError("the two passwords do not match; nothing was changed")
    if len(first) < seed.MIN_PASSWORD_LENGTH:
        raise seed.SeedError(f"a wallet password must be at least {seed.MIN_PASSWORD_LENGTH} characters")
    return first


def run(args) -> int:
    """Dispatch one parsed wallet command, turning every refusal into a message."""

    command = getattr(args, "wallet_command", "")
    handlers = {
        "address": _address_command,
        "receive": _receive_command,
        "send": _send_command,
        "new": _new_command,
        "export-seed": _export_seed_command,
        "restore": _restore_command,
        "set-password": _set_password_command,
    }
    if command not in handlers:
        print(f"xzprv: unknown wallet command {command!r}")
        return 2
    try:
        return handlers[command](args)
    except send.SendUncertain as exc:
        # A transfer call was made. Whatever else is true, "nothing was sent" is
        # not something this command can say, so it does not say it.
        print(f"xzprv {command}: {exc}")
        print(
            "state unknown: a transfer call was made and its result was not a transaction this "
            "command can name, so it may already be on the network. Check the wallet's history "
            "before sending again; nothing here retries it."
        )
        return 2
    except send.SendTimeout as exc:
        # The wait ran out after a relay. "nothing was sent" is the one thing this
        # cannot say: the transaction was broadcast before the wait began.
        print(f"xzprv {command}: {exc}")
        print(
            "the transaction is relayed and may still confirm: it was broadcast before this wait "
            "began and it cannot be recalled. Check the wallet's history before sending again."
        )
        return 2
    except XzprvError as exc:
        print(f"xzprv {command}: {exc}")
        # Only a refusal means no transfer call was made. Every other error can
        # arrive after the engine was asked, so this does not claim otherwise.
        if command == "send" and isinstance(exc, send.SendRefused):
            print("nothing was sent")
        return 2
