# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Headless ZEC balance and history reads.

``xzprv zec balance`` and ``xzprv zec history`` read a wallet through a
lightwalletd indexer with no display attached, so a server, a headless machine
and CI can all check that sync works. They need three things and say which one
is missing rather than printing a number they did not read:

* ``zingo-cli`` with ``nym-proxy`` beside it (this zingolib build refuses a
  connected session without the mixnet proxy);
* an indexer, through ``--server`` or ``XZPRV_ZEC_INDEXER``;
* a seed, through ``--seed-env`` or ``--seed-file``.

Exit codes: 0 read, 2 no indexer, 3 engine unavailable, 4 sync failed,
5 no seed. Nothing here signs or broadcasts.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from .engines.zec_process import ZecProcessEngine
from .errors import EngineError, EngineUnavailable

EXIT_OK = 0
EXIT_NO_INDEXER = 2
EXIT_NO_ENGINE = 3
EXIT_SYNC_FAILED = 4
EXIT_NO_SEED = 5

DEFAULT_SEED_ENV = "XZPRV_ZEC_TEST_SEED"


def _resolve_seed(args) -> tuple[str, str]:
    """Return the seed, or ("", reason). Never echoes it back."""

    if getattr(args, "seed_file", None):
        path = Path(args.seed_file)
        try:
            seed = path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            return "", f"{path} could not be read: {exc}"
        if not seed:
            return "", f"{path} is empty"
        return seed, ""
    name = getattr(args, "seed_env", None) or DEFAULT_SEED_ENV
    seed = os.environ.get(name, "").strip()
    if not seed:
        return "", (
            f"no seed: set {name}, or pass --seed-file. zingo-cli needs a wallet seed "
            "before it can read a balance"
        )
    return seed, ""


def _row(entry) -> dict:
    return {
        "txid": entry.txid,
        "direction": getattr(entry.direction, "value", str(entry.direction)),
        "amount": entry.amount,
        "confirmations": entry.confirmations,
        "height": entry.height,
        "is_change": entry.is_change,
    }


def run(args) -> int:
    server = (getattr(args, "server", None) or os.environ.get("XZPRV_ZEC_INDEXER", "")).strip()
    if not server:
        print(
            "xzprv zec: no indexer configured. Pass --server or set XZPRV_ZEC_INDEXER; "
            "a balance cannot be read without one and this build will not print zero instead.",
            file=sys.stderr,
        )
        return EXIT_NO_INDEXER

    seed, reason = _resolve_seed(args)
    if not seed:
        print(f"xzprv zec: {reason}", file=sys.stderr)
        return EXIT_NO_SEED

    engine = ZecProcessEngine(
        binary=getattr(args, "zingo_bin", None),
        chain=getattr(args, "chain", None),
        server=server,
        timeout=float(getattr(args, "timeout", 900.0)),
    )

    try:
        read = engine.live_read(seed=seed, birthday=int(getattr(args, "birthday", 0) or 0),
                                data_dir=getattr(args, "data_dir", None))
    except EngineUnavailable as exc:
        print(f"xzprv zec: {exc}", file=sys.stderr)
        return EXIT_NO_ENGINE
    except EngineError as exc:
        print(f"xzprv zec: {exc}", file=sys.stderr)
        return EXIT_SYNC_FAILED
    finally:
        seed = ""

    if getattr(args, "json", False):
        payload = {
            "server": read.server,
            "chain": read.chain,
            "balance": {
                "total": read.balance.total,
                "spendable": read.balance.spendable,
                "pending": read.balance.pending,
            },
            "balance_block": read.balance_text.strip(),
            "history_state": read.history_state,
            "history": [_row(entry) for entry in read.history],
        }
        print(json.dumps(payload, indent=2))
        return EXIT_OK

    print(f"server: {read.server}")
    print(f"chain:  {read.chain}")
    print()
    print("balance:")
    print(read.balance_text.strip())
    print()
    print(f"total {read.balance.total} zatoshi: spendable {read.balance.spendable}, "
          f"pending {read.balance.pending}")
    print()
    if getattr(args, "zec_command", "") == "history":
        if read.history_state == "read":
            print(f"history: {len(read.history)} row(s)")
            for entry in read.history:
                direction = getattr(entry.direction, "value", str(entry.direction))
                print(
                    f"  {direction:<9} {entry.amount:>16}  height {entry.height:<9} "
                    f"{entry.confirmations:>4} conf  {'change' if entry.is_change else '      '}  {entry.txid}"
                )
        else:
            print(f"history: {read.history_state}")
            print("the session printed transactions this build cannot read yet:")
            print(read.transactions_text.strip())
    else:
        if read.history_state == "read":
            print(f"history: {len(read.history)} row(s); run `xzprv zec history` to list them")
        else:
            print(f"history: {read.history_state}")
    return EXIT_OK
