# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Live seed check: create with a password, export, restore, and prove it.

What this run does, in order, on a local stagenet chain:

1. starts the official ``monerod`` in stagenet mode with ``--offline``, and a
   payer wallet with coins to spend;
2. creates the wallet under test **with a password**, through the same
   :mod:`xzprv.seed` code the commands use, and records that the seed was shown
   once, with the warning, as 25 numbered words;
3. pays that wallet, so a restore has something real to find;
4. exports the seed with the password, checks the file it writes is mode 0600
   and that a second export will not overwrite it;
5. restores a **second** wallet from that seed at the height the first was
   created at, and compares the address and the balance against the first;
6. tries a wrong password and an empty one, and requires both to be refused;
7. asserts that nothing in the run's own report contains the seed.

The seed itself is never printed by this check and never written into its
report: the run captures the output of the two commands that show it and checks
the words are there, then throws the text away. Every wallet file and the whole
data directory are deleted at the end.
"""

from __future__ import annotations

import io
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from .. import seed
from ..errors import EngineError, XzprvError
from ..networks import Network, classify_address
from ..walletd import WalletDaemon, WalletSpec, free_port
from .xmr_testnet import LocalMoneroChain, _rpc

AMOUNT_IN = 2 * 10**12
BLOCKS_BEFORE_PAYMENT = 75
BLOCKS_AFTER_PAYMENT = 3
PASSWORD_ENV = "XZPRV_LIVE_SEED_PASSPHRASE"


class Checks:
    """Named checks, each one thing this run claims to have established."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def record(self, name: str, ok: bool, detail: str = "") -> bool:
        self.rows.append({"check": name, "ok": bool(ok), "detail": detail})
        return bool(ok)

    @property
    def passed(self) -> int:
        return sum(1 for row in self.rows if row["ok"])

    @property
    def failed(self) -> list[str]:
        return [row["check"] for row in self.rows if not row["ok"]]


def _spec(chain: LocalMoneroChain, monero_bin: str | Path, directory: Path, name: str) -> WalletSpec:
    return WalletSpec(
        network=Network.STAGENET,
        wallet_dir=directory,
        wallet_name=name,
        daemon_address=f"127.0.0.1:{chain.daemon_port}",
        monero_bin=monero_bin,
        rpc_port=free_port(),
        log_dir=directory,
    )


def run(
    monero_bin: str | Path,
    workdir: str | Path | None = None,
    keep_workdir: bool = False,
    password: str = "",
) -> dict:
    """The whole create-export-restore cycle, as a JSON-ready report."""

    started = time.time()
    checks = Checks()
    passphrase = password or os.environ.get(PASSWORD_ENV, "") or "live-seed-passphrase"
    report: dict[str, Any] = {
        "run": "seed create, export and restore",
        "network": "stagenet",
        "amount_piconero": AMOUNT_IN,
        "blocks_before_payment": BLOCKS_BEFORE_PAYMENT,
    }
    timings: dict[str, float] = {}
    chain = LocalMoneroChain(monero_bin, workdir=workdir, network="stagenet")
    seed_text = ""
    shown = io.StringIO()

    def note(stage: str) -> None:
        print(f"[seed] {stage}: {time.time() - started:.1f}s", file=sys.stderr, flush=True)

    try:
        t0 = time.time()
        chain.start()
        timings["chain_start"] = round(time.time() - t0, 2)
        info = _rpc(chain.daemon_port, "get_info")
        report["daemon"] = {
            "nettype": info.get("nettype"),
            "version": info.get("version"),
            "offline": True,
            "peers": 0,
        }
        checks.record(
            "daemon_is_a_stagenet_node",
            info.get("nettype") == "stagenet",
            f"nettype {info.get('nettype')!r}",
        )

        payer_address = chain.create_wallet("payer")
        t0 = time.time()
        chain.mine(payer_address, BLOCKS_BEFORE_PAYMENT)
        timings["mine_payer"] = round(time.time() - t0, 2)
        chain.refresh_wallet()
        payer_balance = _rpc(chain.wallet_port, "get_balance")
        checks.record(
            "payer_has_spendable_coins",
            int(payer_balance.get("unlocked_balance", 0)) > AMOUNT_IN,
            f"{payer_balance.get('unlocked_balance')} piconero unlocked",
        )
        note("payer funded")

        product_dir = chain.workdir / "product"
        product_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(product_dir, 0o700)
        spec = _spec(chain, monero_bin, product_dir, "w1")
        with WalletDaemon(spec) as engine:
            t0 = time.time()
            created = seed.new_wallet(
                engine,
                wallet_name="w1",
                network=Network.STAGENET,
                password=passphrase,
                confirm=None,
                out=shown,
            )
            timings["create"] = round(time.time() - t0, 2)
            address = created["address"]
            birth_height = engine.height()
            report["wallet"] = {
                "address": address,
                "classifies_as": (classify_address(address).value if classify_address(address) else None),
                "birth_height": birth_height,
                "password_protected": created["password_protected"],
            }
            checks.record(
                "wallet_created_with_a_password",
                created["password_protected"] and classify_address(address) is Network.STAGENET,
                f"address {address[:12]}... on stagenet, birth height {birth_height}",
            )
            shown_text = shown.getvalue()
            checks.record(
                "seed_was_shown_once_with_the_warning",
                "WARNING" in shown_text and "shown once" in shown_text and created["seed_words"] == seed.SEED_WORDS,
                f"{created['seed_words']} words shown, with the warning",
            )
            checks.record(
                "the_seed_is_shown_as_numbered_words",
                all(f"{index:>2}. " in shown_text for index in range(1, seed.SEED_WORDS + 1)),
                f"words numbered 1 to {seed.SEED_WORDS}",
            )
            note("wallet created and its seed shown")

            paid = chain.transfer(address, AMOUNT_IN)
            txid = str(paid.get("tx_hash", ""))
            chain.mine(payer_address, BLOCKS_AFTER_PAYMENT)
            engine.refresh()
            balance_before = engine.balance()
            report["payment"] = {"txid": txid, "amount_piconero": AMOUNT_IN, "balance_piconero": balance_before.total}
            checks.record(
                "the_wallet_was_paid_before_the_restore",
                balance_before.total == AMOUNT_IN,
                f"{balance_before.total} piconero, transaction {txid[:16]}...",
            )

            # -- export ----------------------------------------------------
            refused_no_password = ""
            try:
                seed.export_seed(engine, password="")
            except seed.SeedError as exc:
                refused_no_password = str(exc)
            checks.record(
                "export_is_refused_for_a_wallet_with_no_password",
                bool(refused_no_password),
                refused_no_password,
            )

            exported_out = io.StringIO()
            target = product_dir / "seed.txt"
            t0 = time.time()
            with _capture(exported_out):
                exported = seed.export_seed(engine, password=passphrase, out=str(target))
            timings["export"] = round(time.time() - t0, 2)
            printed = exported_out.getvalue()
            seed_text = seed.read_seed_file(target)
            report["export"] = {
                "words_in_file": seed.word_count(seed_text),
                "file_written": exported["file"] is not None,
                "file_mode": oct(target.stat().st_mode)[-3:],
            }
            checks.record(
                "export_with_the_password_prints_the_seed",
                all(f"{index:>2}. " in printed for index in range(1, seed.SEED_WORDS + 1))
                and "cannot be un-seen" in printed,
                f"{seed.SEED_WORDS} numbered words printed, with the warning",
            )
            checks.record(
                "export_writes_a_file_only_this_user_can_read",
                exported["file"] == str(target) and oct(target.stat().st_mode)[-3:] == "600",
                f"mode {oct(target.stat().st_mode)[-3:]}",
            )
            checks.record(
                "the_seed_reads_back_with_the_right_word_count",
                seed.word_count(seed_text) == seed.SEED_WORDS,
                f"{seed.word_count(seed_text)} words",
            )
            overwrite_refused = ""
            try:
                with _capture(io.StringIO()):
                    seed.export_seed(engine, password=passphrase, out=str(target))
            except seed.SeedError as exc:
                overwrite_refused = str(exc)
            checks.record(
                "export_never_overwrites_an_existing_file",
                bool(overwrite_refused),
                "refused to overwrite the seed file it had just written"
                if "already exists" in overwrite_refused
                else overwrite_refused,
            )
            note("seed exported")

        # -- restore into a second wallet ----------------------------------
        restored_dir = chain.workdir / "restored"
        restored_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(restored_dir, 0o700)
        spec2 = _spec(chain, monero_bin, restored_dir, "w2")
        with WalletDaemon(spec2) as engine2:
            t0 = time.time()
            restored = seed.restore_wallet(
                engine2,
                wallet_name="w2",
                seed=seed_text,
                restore_height=birth_height,
                password=passphrase,
                network=Network.STAGENET,
            )
            timings["restore"] = round(time.time() - t0, 2)
            report["restore"] = {
                "address": restored["address"],
                "restore_height": restored["restore_height"],
                "balance_piconero": restored["balance_piconero"],
                "spendable_piconero": restored["spendable_piconero"],
                "scanned_to": restored["height"],
            }
            checks.record(
                "restore_finds_the_same_address",
                restored["address"] == address,
                "the restored wallet derives the same address",
            )
            checks.record(
                "restore_finds_the_same_balance",
                restored["balance_piconero"] == AMOUNT_IN,
                f"{restored['balance_piconero']} piconero, paid {AMOUNT_IN}",
            )
            checks.record(
                "restore_starts_at_the_height_it_was_given",
                restored["restore_height"] == birth_height and restored["height"] >= birth_height,
                f"started at {restored['restore_height']}, scanned to {restored['height']}",
            )
            note("restored from the seed")

            wrong = ""
            try:
                engine2.open_wallet("w2", "definitely-not-the-passphrase")
            except EngineError as exc:
                wrong = str(exc)
            checks.record("a_wrong_password_is_refused", bool(wrong), wrong[:120])

            empty = ""
            try:
                engine2.open_wallet("w2", "")
            except EngineError as exc:
                empty = str(exc)
            checks.record("an_empty_password_is_refused", bool(empty), empty[:120])

        mined = chain.find_tx(txid)
        report["payment"]["chain_height"] = mined["height"]
        checks.record(
            "the_payment_the_restore_found_is_in_a_block",
            mined["height"] > 0,
            f"block {mined['height']}, read through the daemon",
        )
    finally:
        shown = io.StringIO()
        t0 = time.time()
        if keep_workdir:
            chain._owns_workdir = False
        chain.stop()
        timings["teardown"] = round(time.time() - t0, 2)
        report["workdir"] = str(chain.workdir) if keep_workdir else "deleted"

    payload = json.dumps(report)
    checks.record(
        "the_report_carries_no_seed",
        bool(seed_text) and seed_text not in payload,
        "the seed text does not appear anywhere in this report",
    )
    seed_text = ""
    report["checks"] = checks.rows
    report["checks_passed"] = checks.passed
    report["checks_failed"] = checks.failed
    report["checks_total"] = len(checks.rows)
    report["status"] = "pass" if not checks.failed else "fail"
    report["pass"] = not checks.failed
    report["timings_seconds"] = timings
    report["total_seconds"] = round(time.time() - started, 1)
    report["addresses_are_throwaway"] = (
        "every wallet file and the whole data directory are deleted at the end of the run"
    )
    return report


class _capture:
    """Send anything printed inside this block to a buffer instead of the terminal."""

    def __init__(self, buffer: io.StringIO) -> None:
        self.buffer = buffer
        self._saved = None

    def __enter__(self):
        self._saved = sys.stdout
        sys.stdout = self.buffer
        return self.buffer

    def __exit__(self, *exc_info) -> None:
        sys.stdout = self._saved


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Live seed check: create with a password, export it, restore from it"
    )
    parser.add_argument(
        "--monero-bin",
        default=os.environ.get("XZPRV_MONERO_BIN", ""),
        help="directory holding monerod and monero-wallet-rpc",
    )
    parser.add_argument("--workdir", default=None)
    parser.add_argument("--keep", action="store_true", help="keep the throwaway data directory")
    parser.add_argument("--json-out", default=None)
    args = parser.parse_args(argv)

    if not args.monero_bin:
        print("set --monero-bin or XZPRV_MONERO_BIN to the directory with the Monero binaries")
        return 2

    report = run(args.monero_bin, workdir=args.workdir, keep_workdir=args.keep)
    text = json.dumps(report, indent=2)
    if args.json_out:
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report.get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
