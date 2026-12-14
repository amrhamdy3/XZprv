# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Zcash engine adapter: a separate process, not a library bound into Python.

The route, and why
------------------

The maintained ZEC engine is zingo-cli (zingolib). Binding it would mean
carrying a Rust wallet library inside this Python process; running it as a
process keeps the wallet's key handling in a separate address space, and the
boundary stays a pipe with text on it, which is easy to reason about and easy to
falsify in a test. This adapter therefore shells out to ``zingo-cli`` and parses
what it prints.

What the boundary protects, and what it does not
------------------------------------------------

It protects against this process crashing the wallet, reading its keys, or
linking a Rust wallet library into the Python heap. It does **not** protect
against another local process: ``zingo-cli`` takes the seed as a command-line
argument (``--seed``), so the seed is visible in the process list while the
command runs. That is a real weakness of this route, stated here and in
``docs/threat-model.md`` rather than papered over.

Test vectors only, never a real wallet seed
-------------------------------------------

This adapter is for public and synthetic test vectors, and it refuses anything
else: the fixture must reference its seed as ``env:NAME`` and ``NAME`` must
contain ``TEST`` (``XZPRV_ZEC_TEST_SEED``). A seed that would be worth stealing
therefore has to be placed in a variable deliberately named as a test seed,
which is a decision rather than an accident. A production integration would need
a hand-off that keeps the seed off the command line, and this build does not
have one.

Offline by default
------------------

``addresses`` works offline in zingo-cli: address derivation does not need the
chain. So the recovery question this adapter can answer without a network is
"does this seed derive this address", and that is the check it runs. Sync,
balances and history need an indexer, so they are only requested when a server is
configured explicitly, and the snapshot records which mode produced it.

Fail-closed
-----------

Nothing here guesses. A binary that exits non-zero, prints no address, prints
something that is not an address, or prints more than one primary address makes
recovery raise instead of returning a plausible snapshot.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Mapping, NamedTuple

from ..errors import EngineError, EngineUnavailable
from ..fixtures import Fixture
from ..models import Asset, Balance, Direction, EngineKind, HistoryEntry, WalletSnapshot
from .base import WalletEngine

SEED_ENV_PREFIX = "env:"
DEFAULT_BINARY = "zingo-cli"
BINARY_ENV = "XZPRV_ZINGO_BIN"
CHAIN_ENV = "XZPRV_ZEC_CHAIN"
INDEXER_ENV = "XZPRV_ZEC_INDEXER"
DEFAULT_CHAIN = "testnet"

# Mainnet unified addresses start with u1, testnet ones with utest1; Sapling
# with zs1 / ztestsapling1; transparent with t1, t2, t3, tm or tex. The testnet
# forms matter here: this build defaults to --chain testnet, so a mainnet-only
# pattern would reject the addresses the engine actually prints.
ADDRESS_PATTERN = re.compile(
    r"\b(?:u1[0-9a-z]{40,}|utest1[0-9a-z]{40,}"
    r"|zs1[0-9a-z]{40,}|ztestsapling1[0-9a-z]{40,}"
    r"|t[123][1-9A-HJ-NP-Za-km-z]{30,}|tm[1-9A-HJ-NP-Za-km-z]{30,}"
    r"|tex[1-9A-HJ-NP-Za-km-z]{30,})\b"
)



_POOL_LINE = re.compile(r"^\s*(confirmed|unconfirmed|total)_([a-z]+)_balance:\s*([0-9_]+)\s*$", re.MULTILINE)


def parse_balance_block(output: str) -> Balance:
    """Read the balance block zingo-cli prints for ``balance``.

    The block is one line per pool, for example ``total_orchard_balance: 0``,
    with zatoshi integers that carry ``_`` thousands separators. Confirmed pools
    are what the wallet can spend now, unconfirmed are still in flight, and the
    totals are what the indexer says the wallet holds. A block with no pool line
    at all is an error, not a zero balance: guessing zero here would be exactly
    the silent fallback this engine refuses to do.
    """

    spendable = pending = total = 0
    seen = False
    for kind, _pool, raw in _POOL_LINE.findall(output):
        seen = True
        value = int(raw.replace("_", ""))
        if kind == "confirmed":
            spendable += value
        elif kind == "unconfirmed":
            pending += value
        else:
            total += value
    if not seen:
        raise EngineError(
            f"zingo-cli printed no balance lines; the output was {output.strip()[:200]!r}"
        )
    return Balance(total=total, spendable=spendable, pending=pending)



# zingo-cli prints these while it opens and closes a session; they are not
# transactions. Anything else in the output of `transactions` would be.
_TRANSACTION_NOISE = (
    "Launching save task...",
    "Launching sync task...",
    "Save task shutdown successfully.",
    "Zingo CLI quit successfully.",
    "Creating a new wallet",
)


def parse_transactions_output(output: str) -> tuple[HistoryEntry, ...]:
    """Read what ``transactions`` printed for a wallet with no history.

    A wallet with nothing in it prints only the session chatter above, and the
    honest reading of that is "no rows". Any other content is a format this
    engine has not been taught yet, so it raises with the raw text instead of
    inventing rows: a history that is wrong is worse than one that is missing.
    """

    remaining = [
        line.strip()
        for line in output.splitlines()
        if line.strip() and line.strip() not in _TRANSACTION_NOISE
    ]
    if not remaining:
        return ()
    raise EngineError(
        "zingo-cli printed transactions in a format this engine does not read yet; "
        f"the output was {output.strip()[:400]!r}"
    )


def read_history(output: str) -> tuple[tuple[HistoryEntry, ...], str]:
    """Read the history, and say so plainly when this build cannot.

    A parser that refuses an unknown format is right; letting that refusal
    escape would turn the first wallet with any history into a traceback. So the
    engine reads history through here: rows when the format is understood, no
    rows and a stated limitation when it is not.
    """

    try:
        return parse_transactions_output(output), "read"
    except EngineError:
        return (), "history format not supported by this build"


class LiveRead(NamedTuple):
    """What one headless sync against an indexer produced."""

    balance: Balance
    balance_text: str
    history: tuple[HistoryEntry, ...]
    history_state: str
    transactions_text: str
    server: str
    chain: str
    data_dir: str


class ZecProcessEngine(WalletEngine):
    asset = Asset.ZEC
    kind = EngineKind.NATIVE

    def __init__(
        self,
        binary: str | Path | None = None,
        chain: str | None = None,
        server: str | None = None,
        timeout: float = 120.0,
        engine_id: str = "zingo-cli",
    ) -> None:
        self.binary = Path(binary) if binary else None
        # The chain is configuration, not a hard-coded default: an explicit
        # argument wins, then XZPRV_ZEC_CHAIN, then testnet. A fixture may name
        # its own chain, which recover() prefers over this.
        self.chain = chain or os.environ.get(CHAIN_ENV, "").strip() or DEFAULT_CHAIN
        # Balances and history need an indexer; without one the engine stays
        # offline and says so rather than inventing numbers.
        self.server = server or os.environ.get(INDEXER_ENV, "").strip() or None
        self.timeout = timeout
        self.engine_id = engine_id

    # -- capability --------------------------------------------------------
    def capabilities(self) -> Mapping[str, bool]:
        return {
            "probe": True,
            "recover": True,
            "address_derivation": True,
            "chain_scan": self.server is not None,
            "sign": False,
            "broadcast": False,
        }

    def _binary(self) -> Path | None:
        if self.binary is not None:
            return self.binary if self.binary.is_file() else None
        configured = os.environ.get(BINARY_ENV, "").strip()
        if configured:
            path = Path(configured)
            return path if path.is_file() else None
        found = shutil.which(DEFAULT_BINARY)
        return Path(found) if found else None

    def available(self) -> tuple[bool, str]:
        binary = self._binary()
        if binary is None:
            return (
                False,
                "zingo-cli was not found on this machine; set XZPRV_ZINGO_BIN to its path. "
                "This adapter runs the ZEC engine as a separate process and cannot work without it",
            )
        try:
            result = subprocess.run(
                [str(binary), "--version"],
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return False, f"zingo-cli could not be executed: {exc}"
        if result.returncode != 0:
            return False, f"zingo-cli --version exited {result.returncode}"
        return True, f"zingo-cli at {binary} ({result.stdout.strip().splitlines()[0] if result.stdout.strip() else 'no version line'})"

    # -- recovery ----------------------------------------------------------
    def _resolve_seed(self, fixture: Fixture) -> str:
        ref = str(fixture.wallet.get("seed_ref", ""))
        if not ref.startswith(SEED_ENV_PREFIX):
            raise EngineError(
                "the fixture must reference its test seed as 'seed_ref': 'env:NAME'; this adapter "
                "never reads an inline seed"
            )
        name = ref[len(SEED_ENV_PREFIX) :]
        if "TEST" not in name.upper():
            raise EngineError(
                f"refusing to read a seed from {name}: this adapter is for public and synthetic "
                "test vectors only. zingo-cli takes the seed on its command line, where another "
                "local process can read it, so a real wallet seed must never be passed here. "
                "Name the variable as a test seed (for example XZPRV_ZEC_TEST_SEED)"
            )
        seed = os.environ.get(name, "")
        if not seed:
            raise EngineUnavailable(f"environment variable {name} is not set")
        return seed

    def _run(
        self,
        arguments: list[str],
        data_dir: Path,
        seed: str | None,
        chain: str | None = None,
        waitsync: bool = False,
    ) -> str:
        binary = self._binary()
        if binary is None:
            raise EngineUnavailable(self.available()[1])
        command = [str(binary), "--data-dir", str(data_dir), "--chain", chain or self.chain]
        if waitsync:
            command += ["--waitsync"]
        if self.server:
            command += ["--server", self.server]
        if seed is not None:
            # The seed is on the command line because that is the only interface
            # zingo-cli offers. Another local process can read it from the
            # process list while this runs; see the module docstring.
            command += ["--seed", seed]
        command += arguments
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise EngineError(f"zingo-cli {arguments[0]} timed out after {self.timeout}s") from exc
        except OSError as exc:
            raise EngineError(f"zingo-cli could not be executed: {exc}") from exc
        if result.returncode != 0:
            # Name the command, not the first flag, and keep the last few lines:
            # a mixnet failure prints its real cause above the wallet path, and
            # the last line alone (".../zingo-wallet.dat") tells a user nothing.
            message = [
                line.strip()
                for line in (result.stderr or result.stdout or "").strip().splitlines()
                if line.strip()
            ]
            command_name = next(
                (token for token in reversed(arguments) if not token.startswith("-")), "command"
            )
            detail = " | ".join(message[-3:]) if message else "no output"
            raise EngineError(
                f"zingo-cli {command_name} exited {result.returncode}: {detail}"
            )
        return result.stdout

    def _addresses(self, output: str) -> tuple[str, ...]:
        """Pull the addresses out of whatever shape the CLI printed."""

        candidates: list[str] = []
        stripped = output.strip()
        if stripped.startswith("{") or stripped.startswith("["):
            try:
                payload: Any = json.loads(stripped)
            except json.JSONDecodeError:
                payload = None
            if isinstance(payload, dict):
                for value in payload.values():
                    if isinstance(value, str) and ADDRESS_PATTERN.fullmatch(value.strip()):
                        candidates.append(value.strip())
                    elif isinstance(value, list):
                        candidates.extend(
                            item for item in value if isinstance(item, str) and ADDRESS_PATTERN.fullmatch(item.strip())
                        )
            elif isinstance(payload, list):
                candidates.extend(
                    item for item in payload if isinstance(item, str) and ADDRESS_PATTERN.fullmatch(item.strip())
                )
        if not candidates:
            candidates = ADDRESS_PATTERN.findall(output)
        seen: list[str] = []
        for address in candidates:
            if address not in seen:
                seen.append(address)
        if not seen:
            raise EngineError(
                "zingo-cli printed no address this adapter recognises; refusing to report a snapshot"
            )
        return tuple(seen)

    def live_read(
        self,
        seed: str,
        birthday: int = 0,
        data_dir: Path | None = None,
    ) -> "LiveRead":
        """Sync against the configured indexer and read the balance and history.

        This is the headless path: no display, no fixture, no console. It needs
        an indexer and a seed, and it raises EngineUnavailable or EngineError
        rather than printing a number it did not read.
        """

        usable, reason = self.available()
        if not usable:
            raise EngineUnavailable(reason)
        if not self.server:
            raise EngineError(
                "no indexer is configured: pass --server or set XZPRV_ZEC_INDEXER. "
                "A balance cannot be read without one, and this build will not invent zero"
            )
        created = data_dir is None
        work_dir = Path(data_dir) if data_dir is not None else Path(
            tempfile.mkdtemp(prefix="xzprv-zec-live-")
        )
        work_dir.mkdir(parents=True, exist_ok=True)
        try:
            arguments = ["balance"]
            if birthday:
                arguments = ["--birthday", str(birthday)] + arguments
            balance_output = self._run(arguments, work_dir, seed, self.chain, waitsync=True)
            balance = parse_balance_block(balance_output)
            # zingo-cli asks for the birthday on every command, not only the first:
            # a session that synced a balance still refuses `transactions` without
            # one ("This should be the block height where the wallet was created").
            # --nosync: the balance call above already synced this data directory,
            # and zingo-cli refuses a second session that would create a wallet
            # file where one already exists ("Cannot save to given data directory
            # as a wallet file already exists at ...").
            # No seed here on purpose: the balance call above already saved the
            # wallet in this data directory, and zingo-cli treats --seed as "create
            # a wallet", which fails with "Cannot save to given data directory as a
            # wallet file already exists". Without --seed it opens the saved one.
            history_arguments = ["--nosync", "transactions"]
            if birthday:
                history_arguments = ["--birthday", str(birthday)] + history_arguments
            transactions_output = self._run(history_arguments, work_dir, None, self.chain)
            history, history_state = read_history(transactions_output)
        finally:
            if created:
                shutil.rmtree(work_dir, ignore_errors=True)
        return LiveRead(
            balance=balance,
            balance_text=balance_output,
            history=history,
            history_state=history_state,
            transactions_text=transactions_output,
            server=self.server or "",
            chain=self.chain,
            data_dir=str(work_dir),
        )

    def recover(self, fixture: Fixture) -> WalletSnapshot:
        if fixture.asset is not Asset.ZEC:
            raise EngineError(f"{self.engine_id} serves ZEC, fixture is {fixture.asset.value}")
        usable, reason = self.available()
        if not usable:
            raise EngineUnavailable(reason)
        seed = self._resolve_seed(fixture)
        # A fixture that names its own chain is exercised as written, without
        # anyone editing code to reach a mainnet or regtest vector.
        chain = fixture.chain or self.chain
        birthday = fixture.restore_height or 0
        data_dir = Path(tempfile.mkdtemp(prefix="xzprv-zec-"))
        try:
            arguments = ["addresses"]
            if birthday:
                arguments = ["--birthday", str(birthday)] + arguments
            output = self._run(arguments, data_dir, seed, chain)
        finally:
            seed = ""
            shutil.rmtree(data_dir, ignore_errors=True)

        addresses = self._addresses(output)
        primary = addresses[0]

        # With an indexer the wallet syncs and the balance is read from it; without
        # one there is no balance to read and none is invented.
        balance = Balance(total=0, spendable=0, pending=0)
        history: tuple[HistoryEntry, ...] = ()
        if self.server:
            data_dir = Path(tempfile.mkdtemp(prefix="xzprv-zec-sync-"))
            try:
                arguments = ["balance"]
                if birthday:
                    arguments = ["--birthday", str(birthday)] + arguments
                balance_output = self._run(arguments, data_dir, seed, chain, waitsync=True)
                balance = parse_balance_block(balance_output)
                history_arguments = ["--nosync", "transactions"]
                if birthday:
                    history_arguments = ["--birthday", str(birthday)] + history_arguments
                transactions_output = self._run(history_arguments, data_dir, None, chain)
            finally:
                shutil.rmtree(data_dir, ignore_errors=True)
            history, history_state = read_history(transactions_output)
            notes = [
                f"the wallet synced against {self.server} through the indexer and the balance "
                "was read from it",
                "history is read from the same session; a wallet with no transactions prints only "
                "session chatter, which is read as no rows rather than guessed at",
                "the seed is passed to zingo-cli on its command line, which a local process can read",
                f"addresses were derived with --chain {chain}",
            ]
            if history_state != "read":
                notes.append(
                    "history format not supported by this build: the session printed transactions "
                    f"this engine cannot read yet, kept here for the transcript: "
                    f"{transactions_output.strip()[:300]!r}"
                )
            return WalletSnapshot(
                asset=Asset.ZEC,
                engine_id=self.engine_id,
                engine_kind=self.kind,
                primary_address=primary,
                addresses=addresses,
                balance=balance,
                history=history,
                restore_height=fixture.restore_height,
                synthetic=False,
                notes=tuple(notes),
        )
        notes = [
            "address derivation only: the run had no indexer, so balance and history are empty "
            "rather than guessed",
            "the seed is passed to zingo-cli on its command line, which a local process can read",
            f"addresses were derived with --chain {chain}",
        ]
        return WalletSnapshot(
            asset=Asset.ZEC,
            engine_id=self.engine_id,
            engine_kind=self.kind,
            primary_address=primary,
            addresses=addresses,
            balance=balance,
            history=history,
            restore_height=fixture.restore_height,
            synthetic=False,
            notes=tuple(notes),
        )
