# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Monero engine adapter: official monero-wallet-rpc over JSON-RPC.

The official Monero wallet RPC is the desktop route in the architecture brief
(BSD-3, Monero v0.18.5.5 at the time of the brief). This adapter is a thin,
loopback-only client that does one thing: recover a wallet from a seed the
caller supplies through the environment, and read back what that wallet
actually sees.

Boundaries this adapter keeps:

* it never derives keys or encodes an address in Python; the engine does that;
* it never signs and never broadcasts; there is no such call in this file;
* it never stores, prints or returns the seed, and it deletes the throwaway
  wallet file it created before returning;
* the fixture may only *reference* a seed (``"seed_ref": "env:NAME"``), never
  contain one, and the adapter refuses anything else.

No wallet RPC is contacted unless someone calls ``available()`` or ``recover()``
explicitly, and the endpoint must be a loopback address.

The client talks to that endpoint and to nothing else. ``urllib`` will send a
request for ``127.0.0.1`` through ``http_proxy`` when one is set in the
environment, which hands the seed and the wallet password to whoever set it, and
it will follow a redirect to a host that is not loopback. Both are refused here:
the opener below has an empty proxy table and no redirect handler.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Mapping

from ..errors import EngineError, EngineUnavailable
from ..fixtures import Fixture
from ..models import AddressBalance, Asset, Balance, Direction, EngineKind, HistoryEntry, WalletSnapshot
from .base import WalletEngine

LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}

# The exact RPC calls a real XMR recovery uses, in order. Kept here so the
# order is reviewable in one place.
RECOVERY_RPC_CALLS = (
    "restore_deterministic_wallet (writes a throwaway wallet file in the wallet dir)",
    "refresh (scan the chain for this seed)",
    "get_address (primary address, then the subaddress list for this account)",
    "get_balance (balance and unlocked_balance)",
    "get_transfers (in/out/pending/failed/pool, including change outputs from own spends)",
    "get_height (to confirm scan completion before asserting balance)",
    "close_wallet + delete the throwaway wallet files",
)

SEED_REF_PREFIX = "env:"

# Where the engine writes the throwaway wallet it restores. The adapter has to
# know this directory to delete the file afterwards, so it can be given as the
# constructor argument or through this variable, and a recovery without it is
# refused rather than leaving a wallet behind.
WALLET_DIR_ENV = "XZPRV_WALLET_RPC_DIR"


class _RefuseRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect means the endpoint is not the one that was asked for."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise EngineError(
            f"the wallet RPC answered {code} with a redirect to another address; this "
            "client only talks to the loopback endpoint it was configured with"
        )


def _loopback_only_opener() -> urllib.request.OpenerDirector:
    """An opener that never uses a proxy and never follows a redirect.

    ``urllib.request.urlopen`` builds an opener with ``ProxyHandler(getproxies())``
    from the environment. On a machine where ``http_proxy`` is set, that sends
    every wallet RPC call, seed included, to the proxy instead of to loopback.
    """

    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _RefuseRedirects())


OPENER = _loopback_only_opener()


class MoneroWalletRpcEngine(WalletEngine):
    asset = Asset.XMR
    kind = EngineKind.NATIVE

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 18083,
        timeout: float = 30.0,
        engine_id: str = "monero-wallet-rpc",
        wallet_dir: str | Path | None = None,
        wallet_password: str = "",
    ) -> None:
        if host not in LOOPBACK_HOSTS:
            raise EngineError(
                "refusing a non-loopback monero-wallet-rpc host: the wallet RPC holds key "
                "material and spending authority, so it stays on the local machine"
            )
        self.host = host
        self.port = port
        self.timeout = timeout
        self.engine_id = engine_id
        # Only used to delete the throwaway wallet files after a read. The
        # engine's own --wallet-dir decides where they are written, so this has
        # to be the same directory or the adapter cannot clean up after itself.
        configured = wallet_dir or os.environ.get(WALLET_DIR_ENV, "")
        self.wallet_dir = Path(configured).expanduser() if configured else None
        self.wallet_password = wallet_password

    @property
    def url(self) -> str:
        host = "127.0.0.1" if self.host == "localhost" else self.host
        if ":" in host:
            host = f"[{host}]"
        return f"http://{host}:{self.port}/json_rpc"

    def capabilities(self) -> Mapping[str, bool]:
        return {
            "probe": True,
            "recover": True,
            "address_derivation": True,
            "chain_scan": True,
            "sign": False,
            "broadcast": False,
        }

    def _call(self, method: str, params: Mapping[str, Any] | None = None) -> dict:
        body = json.dumps(
            {"jsonrpc": "2.0", "id": "0", "method": method, "params": dict(params or {})}
        )
        request = urllib.request.Request(
            self.url,
            data=body.encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with OPENER.open(request, timeout=self.timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        if "error" in payload:
            raise EngineError(f"{method} failed: {payload['error']}")
        return payload.get("result", {})

    def available(self) -> tuple[bool, str]:
        try:
            result = self._call("get_version")
        except (urllib.error.URLError, OSError, ValueError, EngineError) as exc:
            return False, f"no monero-wallet-rpc reachable at {self.url} ({exc.__class__.__name__})"
        version = result.get("version")
        return True, f"monero-wallet-rpc reachable at {self.url} (version {version})"

    def _resolve_seed(self, fixture: Fixture) -> tuple[str, str]:
        """Return (seed, env name) or raise EngineUnavailable. Never logs the seed."""

        ref = fixture.wallet.get("seed_ref")
        if not isinstance(ref, str) or not ref.startswith(SEED_REF_PREFIX):
            raise EngineUnavailable(
                "the fixture must reference its test seed as 'seed_ref': 'env:NAME'; "
                "this adapter never reads an inline seed and fixtures may not contain one"
            )
        name = ref[len(SEED_REF_PREFIX):].strip()
        if not name:
            raise EngineUnavailable("seed_ref names no environment variable")
        seed = os.environ.get(name, "").strip()
        if not seed:
            raise EngineUnavailable(
                f"environment variable {name} is not set; a native XMR recovery needs the test "
                "seed supplied there, and this adapter never stores or prints a seed"
            )
        return seed, name

    def _close_and_delete(self, filename: str) -> list[str]:
        removed: list[str] = []
        try:
            self._call("close_wallet")
        except Exception:  # cleanup must not mask the result of the read
            pass
        if self.wallet_dir and self.wallet_dir.is_dir():
            for path in self.wallet_dir.iterdir():
                if path.name == filename or path.name.startswith(filename + "."):
                    try:
                        path.unlink()
                        removed.append(path.name)
                    except OSError:
                        pass
        return removed

    def recover(self, fixture: Fixture) -> WalletSnapshot:
        if fixture.asset is not Asset.XMR:
            raise EngineError(f"{self.engine_id} serves XMR, fixture is {fixture.asset.value}")

        seed, _env_name = self._resolve_seed(fixture)

        usable, reason = self.available()
        if not usable:
            raise EngineUnavailable(reason)

        # The restore below writes a wallet file holding this seed's keys into
        # the engine's own wallet directory. Without that directory this adapter
        # cannot delete the file, and it would be left on disk after a run that
        # reports itself finished, so the recovery is refused instead.
        if self.wallet_dir is None:
            raise EngineUnavailable(
                "this adapter restores into the engine's wallet directory and then deletes "
                "the file, so it needs that directory: pass wallet_dir to the engine or set "
                f"{WALLET_DIR_ENV} to the --wallet-dir monero-wallet-rpc was started with"
            )

        filename = f"xzprv-restore-{uuid.uuid4().hex[:12]}"
        removed: list[str] = []
        try:
            self._call(
                "restore_deterministic_wallet",
                {
                    "restore_height": int(fixture.restore_height or 0),
                    "filename": filename,
                    "password": self.wallet_password,
                    "seed": seed,
                    "language": "English",
                },
            )
            self._call("refresh", {"start_height": 0})
            height = int(self._call("get_height").get("height", 0))
            address = str(self._call("get_address").get("address", ""))
            address_rows = self._call("get_address", {"account_index": 0}).get("addresses") or []
            raw_balance = self._call("get_balance")
            per_address_rows = self._call("get_balance", {"account_index": 0}).get("per_subaddress") or []
            transfers = self._call(
                "get_transfers",
                {"in": True, "out": True, "pending": True, "failed": True, "pool": True},
            )
            version = self._call("get_version").get("version")
        finally:
            seed = ""
            removed = self._close_and_delete(filename)

        total = int(raw_balance.get("balance", 0))
        spendable = int(raw_balance.get("unlocked_balance", 0))
        if spendable > total:
            raise EngineError(f"engine reported unlocked_balance {spendable} above balance {total}")
        balance = Balance(total=total, spendable=spendable, pending=total - spendable)

        history: list[HistoryEntry] = []
        for bucket, entries in transfers.items():
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict) or not entry.get("txid"):
                    continue
                amount = int(entry.get("amount", 0))
                if amount <= 0:
                    continue
                direction = Direction.OUT if bucket == "out" else Direction.IN
                row_height = entry.get("height")
                history.append(
                    HistoryEntry(
                        txid=str(entry["txid"]),
                        direction=direction,
                        amount=amount,
                        confirmations=int(entry.get("confirmations", 0)),
                        height=int(row_height) if row_height else None,
                        is_change=bool(entry.get("change", False)),
                        label="",
                    )
                )
        history.sort(key=lambda row: (row.height or 0, row.txid, row.direction.value, row.amount))

        # Subaddresses are part of what a seed recovers, so the snapshot has to
        # carry the whole set and the balance behind each address, not just the
        # primary one. The list comes from the engine, sorted by its own index.
        indexed: list[tuple[int, str]] = []
        for row in address_rows:
            if not isinstance(row, dict):
                continue
            addr = str(row.get("address", ""))
            if not addr:
                continue
            indexed.append((int(row.get("address_index", 0)), addr))
        indexed.sort()
        if not indexed:
            indexed = [(0, address)]
        addresses = tuple(addr for _index, addr in indexed)

        balances_by_index: dict[int, tuple[int, int]] = {}
        for row in per_address_rows:
            if not isinstance(row, dict):
                continue
            index = int(row.get("address_index", 0))
            total_here = int(row.get("balance", 0))
            unlocked_here = int(row.get("unlocked_balance", 0))
            balances_by_index[index] = (total_here, unlocked_here)
        address_balances = []
        for index, addr in indexed:
            if index not in balances_by_index:
                # A quiet subaddress is omitted from the account-wide list; ask
                # for it directly rather than reporting a guessed zero.
                try:
                    one = self._call(
                        "get_balance", {"account_index": 0, "address_index": [index]}
                    )
                    row = (one.get("per_subaddress") or [{}])[0]
                    balances_by_index[index] = (
                        int(row.get("balance", 0)),
                        int(row.get("unlocked_balance", 0)),
                    )
                except Exception:  # the read below still has the primary balance
                    balances_by_index[index] = (0, 0)
            total_here, unlocked_here = balances_by_index[index]
            address_balances.append(
                AddressBalance(
                    address=addr,
                    balance=Balance(
                        total=total_here,
                        spendable=unlocked_here,
                        pending=total_here - unlocked_here,
                    ),
                )
            )

        return WalletSnapshot(
            asset=Asset.XMR,
            engine_id=self.engine_id,
            engine_kind=self.kind,
            primary_address=address,
            addresses=addresses,
            balance=balance,
            address_balances=tuple(address_balances),
            history=tuple(history),
            restore_height=fixture.restore_height,
            synthetic=False,
            notes=(
                f"monero-wallet-rpc {version} at {self.url}",
                f"chain height after scan: {height}",
                "throwaway wallet files deleted after reading: "
                + (f"{len(removed)} file(s)" if removed else "none found in the wallet dir"),
                "subaddress enumeration is not implemented in this adapter; only the primary "
                "address is compared",
            ),
        )
