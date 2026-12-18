# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The wrong-offset demonstration, end to end, on a peerless local stagenet chain.

One command, five steps, and one refusal. The question it answers is the one a
stranger should not have to take on trust: *when a person restores a wallet and
forgets the seed offset it was made with, does this tool notice, or does it
print a zero balance and call it a restore?*

1. **A wallet with a seed offset.** The official engine makes a wallet from a
   fresh throwaway seed, and the same seed restored with an offset derives a
   different address. The offset is not in the 25 words.
2. **It is funded.** A second wallet on the same local chain mines, then pays
   the wallet that has the offset, so the chain holds something the wallet
   should own.
3. **The mistake.** The same 25 words are restored again without the offset,
   through this build's own ``restore`` command, with the address the payment
   went to named as the one to expect.
4. **The tool catches it.** It prints both addresses, says they are two
   different wallets, says this one will never receive the payment, says to
   restore again with ``--seed-offset``, and exits non-zero. It does not print
   "restored, 0 XMR".
5. **The fix.** The same restore with the offset returns the wallet the chain
   paid, and the balance is read back from the chain rather than taken from the
   tool's own words.

Nothing here is a claim to trust: every amount and transaction id is read from
the daemon or printed by the tool, the seed exists only in this process and in
a file with mode 0600 inside the run's temporary directory, and the whole
directory - chain, wallets, seed file - is deleted before the run returns.

No mainnet, no peers, no funds: the daemon runs with ``--offline`` and
``--fixed-difficulty 1``, and the only money on the chain is mined by it.

``docs/demo-wrong-offset.md`` is the transcript of this run for a reader, and
``tests/test_demo_wrong_offset.py`` fails if that document stops matching what
this module prints.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

from .. import seed as seedmod
from ..errors import XzprvError
from .xmr_testnet import LocalMoneroChain, LiveHarnessError, _rpc

# What the payer sends. Small, and gone with the chain at the end of the run.
AMOUNT = 3 * 10**12
# Coinbase outputs unlock after 60 blocks; 75 leaves room to spend.
BLOCKS_BEFORE_PAYMENT = 75
# A transfer is spendable after 10 confirmations.
BLOCKS_AFTER_PAYMENT = 10
# The offset every run uses. A published constant, not secret material: the
# wallet it protects was made from a seed that exists only inside one run.
DEMO_OFFSET = "demo-offset-not-a-secret"

REPO_ROOT = Path(__file__).resolve().parents[2]


class DemoError(XzprvError):
    """The demonstration did not behave the way the document says it does."""


def fingerprint(text: str) -> str:
    """A one-way name for secret material, so a report can name it safely."""

    import hashlib

    return hashlib.sha256(b"xzprv demo fingerprint" + text.encode("utf-8")).hexdigest()[:16]


# -- engine calls ------------------------------------------------------------


def _binary_version(binary: Path) -> str:
    """The release a binary reports, without starting it as a daemon."""

    completed = subprocess.run(
        [str(binary), "--version"], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL
    )
    match = re.search(r"v(\d+\.\d+\.\d+\.\d+-release)", completed.stdout + completed.stderr)
    return match.group(1) if match else ""


def _create(chain: LocalMoneroChain, name: str) -> str:
    _rpc(chain.wallet_port, "create_wallet", {"filename": name, "password": "", "language": "English"})
    return str(_rpc(chain.wallet_port, "get_address")["address"])


def _mnemonic(chain: LocalMoneroChain) -> str:
    return str(_rpc(chain.wallet_port, "query_key", {"key_type": "mnemonic"})["key"])


def _close(chain: LocalMoneroChain) -> None:
    try:
        _rpc(chain.wallet_port, "close_wallet", {})
    except Exception:  # nothing open, or already closed: both are fine here
        pass


def _open(chain: LocalMoneroChain, name: str) -> None:
    _rpc(chain.wallet_port, "open_wallet", {"filename": name, "password": ""}, timeout=120)


def _refresh(chain: LocalMoneroChain) -> None:
    _rpc(chain.wallet_port, "refresh", {"start_height": 0}, timeout=300)


def _balance(chain: LocalMoneroChain) -> dict:
    payload = _rpc(chain.wallet_port, "get_balance", {"account_index": 0})
    return {
        "total": int(payload.get("balance", 0) or 0),
        "unlocked": int(payload.get("unlocked_balance", 0) or 0),
    }


def _incoming_txids(chain: LocalMoneroChain) -> list[str]:
    payload = _rpc(chain.wallet_port, "get_transfers", {"in": True, "pool": False}, timeout=120)
    return [str(row.get("txid", "")) for row in payload.get("in") or []]


def _restore_with_offset(chain: LocalMoneroChain, name: str, mnemonic: str, offset: str) -> str:
    """A wallet made by the official engine from a seed and a seed offset."""

    _rpc(
        chain.wallet_port,
        "restore_deterministic_wallet",
        {
            "filename": name,
            "password": "",
            "seed": mnemonic,
            "restore_height": 0,
            "language": "English",
            "seed_offset": offset,
        },
        timeout=300,
    )
    _refresh(chain)
    return str(_rpc(chain.wallet_port, "get_address")["address"])


# -- the tool's own command --------------------------------------------------


def _tool_command(
    *,
    monero_bin: Path,
    daemon_port: int,
    wallet_dir: Path,
    wallet_name: str,
    seed_file: Path,
    expected: str,
    offset: str = "",
) -> list[str]:
    """The command a person runs, with this run's loopback node and files."""

    command = [
        sys.executable,
        "-m",
        "xzprv",
        "restore",
        "--network",
        "stagenet",
        "--monero-bin",
        str(monero_bin),
        "--daemon-address",
        f"127.0.0.1:{daemon_port}",
        "--wallet-dir",
        str(wallet_dir),
        "--wallet",
        wallet_name,
        "--height",
        "0",
        "--no-password",
        "--seed-file",
        str(seed_file),
        "--expect-address",
        expected,
    ]
    if offset:
        command += ["--seed-offset", offset]
    return command


def _run_tool(command: list[str]) -> dict:
    """Run the tool as a person would, and keep what it printed."""

    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    completed = subprocess.run(
        command,
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=900,
        stdin=subprocess.DEVNULL,
    )
    return {
        "command": command,
        "exit_code": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    }


def _check_refusal(lines: list[str], expected: str) -> str:
    """The four lines the tool must print, checked one by one.

    Each line is one of the four things the demo exists to show: the address the
    restore derived, the address the payment went to, the plain statement that
    they are different wallets and this one will never be paid, and the flag
    that fixes it. Anything else is a demonstration that has stopped working.
    """

    prefix = "the restored wallet derives "
    if not lines[0].startswith(prefix):
        raise DemoError(f"the tool's first line is not the derived address: {lines[0]!r}")
    derived = lines[0][len(prefix) :].strip()
    if lines[1] != f"the address you expected is {expected}":
        raise DemoError(f"the tool did not name the address that was expected: {lines[1]!r}")
    statement = re.fullmatch(
        r"those are two different wallets: this one holds (\d+) piconero and will never receive the payment",
        lines[2],
    )
    if not statement:
        raise DemoError(f"the tool did not say the two wallets are different: {lines[2]!r}")
    if int(statement.group(1)) != 0:
        raise DemoError(f"the wallet the restore derived holds {statement.group(1)} piconero, not nothing")
    if lines[3] != "restore again with --seed-offset and the passphrase this wallet was made with":
        raise DemoError(f"the tool did not name the flag that fixes it: {lines[3]!r}")
    return derived


def _display(command: list[str], *, workdir: Path, monero_bin: Path, port: int) -> str:
    """The command as the document shows it: this run's paths, shortened."""

    text = " ".join(command).replace(sys.executable, "python3", 1)
    return (
        text.replace(str(monero_bin), "<monero-bin>")
        .replace(str(workdir), "<workdir>")
        .replace(f"127.0.0.1:{port}", "127.0.0.1:<port>")
    )


# -- the run -----------------------------------------------------------------


def run(
    monero_bin: str | Path,
    *,
    workdir: str | Path | None = None,
    echo: Callable[[str], None] | None = None,
) -> dict:
    """Run the demonstration and return the report, with the transcript in it."""

    say = echo or (lambda _line: None)
    binary_dir = Path(monero_bin).expanduser().resolve()
    started = time.time()
    lines: list[str] = []
    report: dict = {
        "run": "wrong offset demo",
        "when": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "network": "stagenet",
        "offline": True,
        "peerless": True,
        "offset": {
            "value": DEMO_OFFSET,
            "note": "a published constant in xzprv/live/xmr_demo.py; the seed it protects exists only inside one run",
        },
        "steps": [],
        "status": "fail",
    }

    def out(line: str = "") -> None:
        lines.append(line)
        say(line)

    keep = workdir is not None
    mnemonic = ""
    chain = LocalMoneroChain(binary_dir, workdir=workdir, network="stagenet")
    try:
        chain.start()
        daemon = _rpc(chain.daemon_port, "get_info")
        if daemon.get("nettype") != "stagenet":
            raise DemoError(f"the daemon came up as {daemon.get('nettype')!r}, refusing to use it")
        wallet_rpc_version = _binary_version(binary_dir / "monero-wallet-rpc")
        report["daemon"] = {
            "version": str(daemon.get("version", "")),
            "nettype": str(daemon.get("nettype", "")),
            "peers": 0,
        }
        report["monero"] = {
            "release": binary_dir.name,
            "monerod_version": str(daemon.get("version", "")),
            "wallet_rpc_version": wallet_rpc_version,
        }
        report["reproduce"] = (
            "XZPRV_MONERO_BIN=<the release directory> python3 -m xzprv demo-wrong-offset "
            "--json-out evidence/wrong-offset-demo.json"
        )

        out("xzprv demo-wrong-offset")
        out("network stagenet, peerless: the daemon runs with --offline and --fixed-difficulty 1")
        out(f"monero monerod {daemon.get('version', '')}, monero-wallet-rpc {wallet_rpc_version}")
        out()

        # -- step 1: a wallet with a seed offset ---------------------------
        plain = _create(chain, "seed-source")
        mnemonic = _mnemonic(chain)
        _close(chain)
        offset_address = _restore_with_offset(chain, "demo-offset", mnemonic, DEMO_OFFSET)
        _close(chain)
        if offset_address == plain:
            raise DemoError("the offset did not change the derived address, so the demo proves nothing")
        report["seed"] = {"words": len(mnemonic.split()), "fingerprint": fingerprint(mnemonic)}
        report["steps"].append(
            {
                "step": 1,
                "does": "create a wallet with a seed offset",
                "address_without_offset": plain,
                "address_with_offset": offset_address,
                "addresses_differ": True,
            }
        )
        out("step 1  create a wallet with a seed offset")
        out(f"  the same 25 words, no offset        {plain}")
        out(f"  the same 25 words, with the offset  {offset_address}")
        out("  one phrase, two different addresses: the offset is not in the 25 words")
        out()

        # -- step 2: fund it ----------------------------------------------
        payer = _create(chain, "payer")
        chain.mine(payer, BLOCKS_BEFORE_PAYMENT)
        _refresh(chain)  # the mined coinbase outputs are only spendable once seen
        sent = chain.transfer(offset_address, AMOUNT)
        txid = str(sent["tx_hash"])
        chain.mine(payer, BLOCKS_AFTER_PAYMENT)
        _close(chain)
        _open(chain, "demo-offset")
        _refresh(chain)
        funded = _balance(chain)
        funded_txids = _incoming_txids(chain)
        _close(chain)
        if funded["total"] != AMOUNT or funded["unlocked"] != AMOUNT:
            raise DemoError(
                f"the funded wallet reports {funded['total']} piconero "
                f"({funded['unlocked']} spendable), not the {AMOUNT} that was paid"
            )
        if txid not in funded_txids:
            raise DemoError("the funded wallet's history does not contain the payment transaction")
        report["steps"].append(
            {
                "step": 2,
                "does": "fund the wallet the chain will pay",
                "blocks_mined_before_payment": BLOCKS_BEFORE_PAYMENT,
                "blocks_mined_after_payment": BLOCKS_AFTER_PAYMENT,
                "txid": txid,
                "amount_piconero": AMOUNT,
                "balance_piconero": funded["total"],
                "spendable_piconero": funded["unlocked"],
            }
        )
        out("step 2  fund the wallet the chain will pay")
        out(f"  the payer mined {BLOCKS_BEFORE_PAYMENT} blocks to itself")
        out(
            f"  the payer paid {seedmod.format_xmr(AMOUNT)} XMR to {offset_address} in {txid}"
        )
        out(f"  the payer mined {BLOCKS_AFTER_PAYMENT} more blocks, so the payment is spendable")
        out(
            f"  that wallet holds {seedmod.format_xmr(funded['total'])} XMR, "
            f"spendable {seedmod.format_xmr(funded['unlocked'])} XMR"
        )
        out()

        # -- step 3 and 4: the mistake, and the catch ----------------------
        seed_file = seedmod.write_seed_file(chain.workdir / "demo-seed.txt", mnemonic)
        wrong_command = _tool_command(
            monero_bin=binary_dir,
            daemon_port=chain.daemon_port,
            wallet_dir=chain.wallet_dir,
            wallet_name="demo-wrong",
            seed_file=seed_file,
            expected=offset_address,
        )
        report["steps"].append(
            {
                "step": 3,
                "does": "restore the same seed without the offset",
                "offset_given": False,
                "command": _display(
                    wrong_command, workdir=chain.workdir, monero_bin=binary_dir, port=chain.daemon_port
                ),
            }
        )
        out("step 3  restore the same 25 words without the offset: the mistake")
        out("  the 25 words are the same; the offset was left out")
        out(
            "  "
            + _display(wrong_command, workdir=chain.workdir, monero_bin=binary_dir, port=chain.daemon_port)
        )
        out()

        wrong = _run_tool(wrong_command)
        wrong_lines = [line for line in wrong["stdout"].splitlines() if line.strip()]
        if wrong["exit_code"] == 0:
            raise DemoError(
                "the tool called a restore of a different wallet a success: it printed "
                f"{wrong['stdout'].strip()!r} and exited 0"
            )
        if "restored demo-wrong" in wrong["stdout"]:
            raise DemoError("the tool printed its success block for a wallet it should have refused")
        if len(wrong_lines) != 4:
            raise DemoError(
                f"the tool printed {len(wrong_lines)} lines where the document shows four: {wrong_lines!r}"
            )
        derived = _check_refusal(wrong_lines, offset_address)
        if derived == offset_address:
            raise DemoError("the restore without the offset derived the funded wallet, so nothing was caught")
        if derived != plain:
            raise DemoError(
                "the restore without the offset did not derive the wallet the seed alone makes: "
                f"{derived} is neither {offset_address} nor {plain}"
            )

        report["steps"].append(
            {
                "step": 4,
                "does": "the tool refuses to call it a success",
                "exit_code": wrong["exit_code"],
                "lines": wrong_lines,
                "stdout": wrong["stdout"],
                "stderr": wrong["stderr"],
                "derived_address": derived,
            }
        )
        out("step 4  the tool refuses to call it a success")
        out(f"  the tool printed, and exited {wrong['exit_code']}:")
        out()
        for line in wrong_lines:
            out(line)
        out()
        out(f"  exit code {wrong['exit_code']}")
        out()

        # -- step 5: the fix ----------------------------------------------
        right_command = _tool_command(
            monero_bin=binary_dir,
            daemon_port=chain.daemon_port,
            wallet_dir=chain.wallet_dir,
            wallet_name="demo-right",
            seed_file=seed_file,
            expected=offset_address,
            offset=DEMO_OFFSET,
        )
        right = _run_tool(right_command)
        if right["exit_code"] != 0:
            raise DemoError(
                "the restore with the offset did not succeed: "
                f"{right['stdout'].strip() or right['stderr'].strip()!r}"
            )
        _open(chain, "demo-right")
        _refresh(chain)
        recovered = _balance(chain)
        recovered_txids = _incoming_txids(chain)
        recovered_address = str(_rpc(chain.wallet_port, "get_address")["address"])
        _close(chain)
        if recovered_address != offset_address or recovered["total"] != AMOUNT:
            raise DemoError(
                "the restore with the offset did not return the wallet the chain paid: "
                f"address {recovered_address}, balance {recovered['total']}"
            )
        report["steps"].append(
            {
                "step": 5,
                "does": "the same restore with the offset returns the wallet the chain paid",
                "exit_code": right["exit_code"],
                "command": _display(
                    right_command, workdir=chain.workdir, monero_bin=binary_dir, port=chain.daemon_port
                ),
                "address": recovered_address,
                "balance_piconero": recovered["total"],
                "spendable_piconero": recovered["unlocked"],
                "txids": recovered_txids,
                "stdout": right["stdout"],
            }
        )
        out("step 5  the same restore with the offset returns the wallet the chain paid")
        out(
            "  "
            + _display(right_command, workdir=chain.workdir, monero_bin=binary_dir, port=chain.daemon_port)
        )
        out(f"  address {recovered_address}")
        out(
            f"  balance {recovered['total']} piconero "
            f"({seedmod.format_xmr(recovered['total'])} XMR), "
            f"spendable {recovered['unlocked']} piconero"
        )
        out(f"  exit code {right['exit_code']}")
        out("  the same wallet file, opened in the engine and read back from the chain")
        out()

        report["chain"] = {
            "blocks_mined": BLOCKS_BEFORE_PAYMENT + 1 + BLOCKS_AFTER_PAYMENT,
            "tip": int(_rpc(chain.daemon_port, "get_info")["height"]) - 1,
            "peers": 0,
        }
    finally:
        mnemonic = ""
        chain.stop()

    workdir_path = Path(chain.workdir)
    report["workdir_deleted"] = not workdir_path.exists()
    wallet_dir = workdir_path / "wallet"
    report["wallet_files_left"] = (
        sorted(path.name for path in wallet_dir.glob("*")) if wallet_dir.is_dir() else []
    )
    if keep:
        out(f"the chain and wallets were kept in {workdir_path} (--workdir was given)")
    else:
        if not report["workdir_deleted"]:
            raise DemoError(f"the run's directory was not deleted: {workdir_path}")
        out("the chain is gone: the data directory, every wallet file and the seed file were deleted")

    report["elapsed_seconds"] = round(time.time() - started, 1)
    report["transcript"] = _normalise(lines, report)
    by_step = {row["step"]: row for row in report["steps"]}
    report["summary"] = {
        "steps": len(report["steps"]),
        "the_tool_caught_it": by_step[4]["exit_code"] != 0,
        "the_fix_worked": by_step[5]["exit_code"] == 0 and by_step[5]["balance_piconero"] == AMOUNT,
    }
    report["status"] = (
        "pass"
        if report["summary"]["the_tool_caught_it"] and report["summary"]["the_fix_worked"]
        else "fail"
    )
    return report


def _normalise(lines: list[str], report: dict) -> str:
    """The transcript with this run's own values replaced by their roles.

    The document shows these placeholders, so a reader knows which numbers are
    theirs and which are the tool's words, and a test can compare a fresh run
    to the document without knowing its addresses.
    """

    steps = {row["step"]: row for row in report["steps"]}
    text = "\n".join(lines)
    replacements = [
        (steps[1]["address_with_offset"], "<paid>"),
        (steps[1]["address_without_offset"], "<plain>"),
        (steps[2]["txid"], "<txid>"),
    ]
    for value, placeholder in replacements:
        if value:
            text = text.replace(value, placeholder)
    return text


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="XZprv wrong-offset demo, on a throwaway local stagenet chain"
    )
    parser.add_argument("--monero-bin", default=os.environ.get("XZPRV_MONERO_BIN", ""))
    parser.add_argument("--json-out", default="")
    parser.add_argument("--workdir", default="")
    args = parser.parse_args(argv)
    if not args.monero_bin:
        print("set XZPRV_MONERO_BIN to the directory holding monerod and monero-wallet-rpc")
        return 2
    try:
        report = run(args.monero_bin, workdir=args.workdir or None, echo=print)
    except (DemoError, LiveHarnessError) as exc:
        print(f"demo-wrong-offset: {exc}", file=sys.stderr)
        return 1
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"\nwritten to {args.json_out}")
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
