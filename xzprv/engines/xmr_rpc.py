# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Monero engine adapter: official monero-wallet-rpc over JSON-RPC.

The official Monero wallet RPC is the desktop route in the architecture brief
(BSD-3, Monero v0.18.5.5 at the time of the brief). This adapter is a thin,
loopback-only client: it recovers a wallet from a seed the caller supplies
through the environment, reads back what that wallet sees, and carries the two
operations a wallet actually needs - receiving and sending.

Boundaries this adapter keeps:

* it never derives keys, encodes an address, builds a transaction or signs;
  the engine does all four inside its own process, and this file only calls it;
* a send is one engine call that builds, signs and relays inside the engine's
  own process, or the same call with the relay withheld, which builds and signs
  and returns the fee without broadcasting; the network gate in
  :mod:`xzprv.send` runs before either, so a network the caller has not opted
  into costs no call at all;
* it never stores or prints the seed. It returns one only from
  :meth:`reveal_seed`, which exists for the commands whose whole purpose is to
  show it to the person who asked (``xzprv new``, ``xzprv export-seed``), and
  :meth:`restore_wallet` takes one for the command that restores from it;
  :mod:`xzprv.seed` is the only module that calls either;
* it deletes the throwaway wallet file it created before returning;
* the fixture may only *reference* a seed (``"seed_ref": "env:NAME"``), never
  contain one, and the adapter refuses anything else.

No wallet RPC is contacted unless someone calls one of its methods explicitly,
and the endpoint must be a loopback address.

The client talks to that endpoint and to nothing else. It speaks HTTP over
``http.client`` directly, so a proxy named in the environment is never consulted
and a redirect is never followed; the request carries digest authentication with
the credential the engine wrote for this run.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import secrets
import urllib.error
import urllib.parse
import uuid
from pathlib import Path
from typing import Any, Mapping

from ..errors import EngineError, EngineStateUnknown, EngineUnavailable
from ..fixtures import Fixture
from ..models import AddressBalance, Asset, Balance, Direction, EngineKind, HistoryEntry, WalletSnapshot
from ..networks import Network, classify_address
from .. import seed as seed_module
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

# The calls this client may repeat when the connection drops under it. Everything
# else is single-shot: a `transfer` whose reply was lost may already be relayed,
# and repeating it builds and relays a second transaction for the same money.
RETRY_SAFE_METHODS = frozenset(
    {
        "get_version",
        "get_info",
        "get_height",
        "get_balance",
        "get_address",
        "get_transfers",
        "get_transfer_by_txid",
        "query_key",
        "refresh",
    }
)

# Where the engine writes the throwaway wallet it restores. The adapter has to
# know this directory to delete the file afterwards, so it can be given as the
# constructor argument or through this variable, and a recovery without it is
# refused rather than leaving a wallet behind.
WALLET_DIR_ENV = "XZPRV_WALLET_RPC_DIR"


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
        send_timeout: float = 300.0,
        rpc_user: str = "",
        rpc_password: str = "",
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
        # Building a transaction can take a while on a wallet with many outputs.
        self.send_timeout = send_timeout
        # The engine's own RPC credential for this run. The wallet RPC asks for
        # HTTP digest authentication; without it every call is answered 401.
        self.rpc_user = rpc_user
        self.rpc_password = rpc_password
        # Monero binds its digest nonce to the TCP connection, so the challenge
        # and the authenticated request have to travel on the same one.
        self._challenge_text: str | None = None
        self._connection: http.client.HTTPConnection | None = None

    @property
    def url(self) -> str:
        host = "127.0.0.1" if self.host == "localhost" else self.host
        if ":" in host:
            host = f"[{host}]"
        return f"http://{host}:{self.port}/json_rpc"

    # -- the RPC credential -------------------------------------------------
    def _digest(self, challenge: str, method: str, uri: str) -> str:
        """The Authorization header for one request, from the server's challenge.

        Monero answers with two challenges, MD5 and MD5-sess. This builds the
        plain MD5 one, which is what its own tools use.
        """

        params = {
            key.lower(): value
            for key, quoted, bare in re.findall(r'(\w+)=(?:"([^"]*)"|([^,\s]*))', challenge)
            for value in [quoted or bare]
        }
        realm = params.get("realm", "monero-rpc")
        nonce = params.get("nonce", "")
        qop = params.get("qop", "")
        algorithm = params.get("algorithm", "MD5")
        cnonce = secrets.token_hex(8)
        nc = 1
        ha1 = hashlib.md5(f"{self.rpc_user}:{realm}:{self.rpc_password}".encode()).hexdigest()
        if algorithm.lower() == "md5-sess":
            ha1 = hashlib.md5(f"{ha1}:{nonce}:{cnonce}".encode()).hexdigest()
        ha2 = hashlib.md5(f"{method}:{uri}".encode()).hexdigest()
        if qop:
            response = hashlib.md5(
                f"{ha1}:{nonce}:{nc:08x}:{cnonce}:auth:{ha2}".encode()
            ).hexdigest()
        else:
            response = hashlib.md5(f"{ha1}:{nonce}:{ha2}".encode()).hexdigest()
        parts = [
            f'username="{self.rpc_user}"',
            f'realm="{realm}"',
            f'nonce="{nonce}"',
            f'uri="{uri}"',
            f'response="{response}"',
            f"algorithm={algorithm}",
        ]
        if qop:
            parts += [f"qop=auth", f"nc={nc:08x}", f'cnonce="{cnonce}"']
        return "Digest " + ", ".join(parts)

    def _connect(self) -> http.client.HTTPConnection:
        if self._connection is None:
            self._connection = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        return self._connection

    def _exchange(self, body: bytes, authorization: str = "") -> tuple[int, bytes, str]:
        """One request on the kept-alive connection. Returns status, body, challenge."""

        headers = {"Content-Type": "application/json"}
        if authorization:
            headers["Authorization"] = authorization
        path = urllib.parse.urlsplit(self.url).path
        connection = self._connect()
        connection.request("POST", path, body=body, headers=headers)
        response = connection.getresponse()
        payload = response.read()
        return int(response.status), payload, response.getheader("WWW-Authenticate") or ""

    def _require_a_challenge(self) -> None:
        """Ask for the credential before sending anything that carries a secret.

        The first request on a connection carries no body and no header. A
        server that answers it with anything but 401 and a challenge is not an
        engine that was started with this run's credential, so nothing more is
        sent to it: not the wallet password, and not a seed.
        """

        status, _payload, challenge = self._exchange(b"", "")
        if status != 401 or not challenge:
            raise EngineError(
                f"the endpoint at {self.url} answered a request that carried no credential with "
                f"HTTP {status} instead of asking for one; it is not the engine this process "
                "started, so nothing was sent to it"
            )
        self._challenge_text = challenge

    def _call(
        self,
        method: str,
        params: Mapping[str, Any] | None = None,
        timeout: float | None = None,
    ) -> dict:
        body = json.dumps(
            {"jsonrpc": "2.0", "id": "0", "method": method, "params": dict(params or {})}
        ).encode("utf-8")
        path = urllib.parse.urlsplit(self.url).path
        try:
            return self._call_once(method, body, path)
        except (http.client.HTTPException, OSError) as exc:
            self.close()
            if method not in RETRY_SAFE_METHODS:
                # The request left this process and the answer did not come back.
                # It may have been carried out. Saying so is the only honest
                # report; retrying it is how one payment becomes two.
                raise EngineStateUnknown(
                    f"{method} did not complete ({exc.__class__.__name__}), so its outcome is not "
                    "known: the request reached the engine and no answer came back. This client "
                    "does not repeat a call that changes the wallet, because a repeated transfer "
                    "is a second payment. Check the wallet before trying again."
                ) from exc
            # A dropped connection is retried once on a fresh one, which asks
            # for a challenge again because the nonce belongs to a connection.
            try:
                return self._call_once(method, body, path)
            except (http.client.HTTPException, OSError) as second:
                raise EngineError(f"{method} failed: {second}") from second

    def _call_once(self, method: str, body: bytes, path: str) -> dict:
        if self.rpc_user and self._challenge_text is None:
            self._require_a_challenge()
        authorization = ""
        if self.rpc_user and self._challenge_text:
            authorization = self._digest(self._challenge_text, "POST", path)
        status, payload, challenge = self._exchange(body, authorization)
        if status == 401:
            if not challenge or not self.rpc_user:
                raise EngineError(
                    "the engine asked for a credential this client does not have; it is started "
                    "with one per run, so this means it was not the engine this process started"
                )
            self._challenge_text = challenge
            status, payload, _ = self._exchange(body, self._digest(challenge, "POST", path))
            if status == 401:
                raise EngineError("the engine refused this run's credential")
        if status != 200:
            raise EngineError(f"{method} failed: HTTP {status}")
        try:
            decoded = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            # A 200 with HTML, an empty body, or something that is not JSON at all
            # is an impostor or a broken engine, not an answer.
            raise EngineError(
                f"{method} answered with something that is not JSON ({exc.__class__.__name__}): "
                f"{payload[:120]!r}"
            ) from exc
        if not isinstance(decoded, dict):
            raise EngineError(
                f"{method} answered with a JSON {type(decoded).__name__}, not a JSON-RPC object"
            )
        if "error" in decoded:
            raise EngineError(f"{method} failed: {decoded['error']}")
        result = decoded.get("result", {})
        if not isinstance(result, dict):
            raise EngineError(
                f"{method} answered without a JSON-RPC result object: {result!r}"
            )
        return result

    def close(self) -> None:
        if self._connection is not None:
            try:
                self._connection.close()
            finally:
                self._connection = None
                self._challenge_text = None

    def capabilities(self) -> Mapping[str, bool]:
        return {
            "probe": True,
            "recover": True,
            "address_derivation": True,
            "chain_scan": True,
            "receive": True,
            "sign": True,
            "broadcast": True,
        }

    def available(self) -> tuple[bool, str]:
        try:
            result = self._call("get_version")
        except (urllib.error.URLError, OSError, ValueError, EngineError, http.client.HTTPException) as exc:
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
                "subaddresses are enumerated here and compared by the harness; the amount behind "
                "each one comes from the wallet, not from the chain",
            ),
        )

    # -- the wallet a product actually uses --------------------------------
    #
    # Everything below is one RPC call, and every one of them is something the
    # engine does inside its own process. Nothing here computes a key, an
    # address or a transaction; the Python layer only asks and reads.

    def open_wallet(self, filename: str, password: str = "") -> None:
        """Open a wallet file that already exists in the engine's wallet dir."""

        if not filename or "/" in filename or "\\" in filename:
            raise EngineError(f"refusing a wallet name that is a path: {filename!r}")
        self._call("open_wallet", {"filename": filename, "password": password})

    def create_wallet(self, filename: str, password: str = "", language: str = "English") -> None:
        """Ask the engine to make a new wallet. The seed is generated and kept there."""

        if not filename or "/" in filename or "\\" in filename:
            raise EngineError(f"refusing a wallet name that is a path: {filename!r}")
        self._call("create_wallet", {"filename": filename, "password": password, "language": language})

    def stop_wallet(self) -> None:
        self._call("stop_wallet")

    def address(self, account_index: int = 0) -> str:
        """The wallet's primary address, as the engine derived it."""

        result = self._call("get_address", {"account_index": int(account_index)})
        address = str(result.get("address", ""))
        if not address:
            raise EngineError("the engine returned an empty address")
        return address

    def network(self) -> Network | None:
        """Which network this wallet's own address belongs to.

        A guard, not a decoder: it is what stops a stagenet wallet being asked
        to send to mainnet, or a mainnet engine being driven as if it were
        stagenet.
        """

        return classify_address(self.address())

    def height(self) -> int:
        return int(self._call("get_height").get("height", 0))

    def refresh(self) -> int:
        """Scan for new blocks from where this wallet stopped, and report its height."""

        self._call("refresh", {}, timeout=max(self.timeout, 120.0))
        return self.height()

    def balance(self) -> Balance:
        raw = self._call("get_balance")
        total = int(raw.get("balance", 0))
        spendable = int(raw.get("unlocked_balance", 0))
        if spendable > total:
            raise EngineError(f"engine reported unlocked_balance {spendable} above balance {total}")
        return Balance(total=total, spendable=spendable, pending=total - spendable)

    def incoming(self) -> list[dict]:
        """Every incoming transfer the wallet knows about, with its bucket.

        ``pool`` is a payment that has been seen in the mempool and is not in a
        block yet; ``in`` is in a block; ``pending`` is in a block the wallet
        cannot spend from yet. The bucket is carried on the row so a caller can
        say which of those it is looking at.
        """

        payload = self._call(
            "get_transfers",
            {"in": True, "pool": True, "pending": True},
            timeout=max(self.timeout, 120.0),
        )
        rows: list[dict] = []
        for bucket in ("pool", "pending", "in"):
            for entry in payload.get(bucket) or []:
                if isinstance(entry, dict) and entry.get("txid"):
                    rows.append({**entry, "bucket": bucket})
        return rows

    def outgoing(self) -> list[dict]:
        payload = self._call(
            "get_transfers",
            {"out": True, "pending": True, "failed": True},
            timeout=max(self.timeout, 120.0),
        )
        rows: list[dict] = []
        for bucket in ("pending", "out", "failed"):
            for entry in payload.get(bucket) or []:
                if isinstance(entry, dict) and entry.get("txid"):
                    rows.append({**entry, "bucket": bucket})
        return rows

    def transfer(
        self,
        destination: str,
        amount: int,
        *,
        priority: int = 0,
        do_not_relay: bool = False,
        account_index: int = 0,
    ) -> dict:
        """Build, sign, and relay unless the caller withholds the relay.

        The engine does all of it inside its own process. This method returns
        the engine's own numbers for the transaction: ``txid``, ``fee``,
        ``amount`` and ``weight``. The amount and fee are never this layer's
        arithmetic.

        With ``do_not_relay`` the same build and sign happens and nothing is
        broadcast, which is what a dry run is; the engine keeps the signed
        transaction in the wallet and this build never relays it afterwards.
        """

        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            raise EngineError(f"a transfer needs a positive integer piconero amount, not {amount!r}")
        if not isinstance(destination, str) or not destination.strip():
            raise EngineError("a transfer needs a destination address")
        if priority not in (0, 1, 2, 3):
            raise EngineError(f"priority must be 0-3, not {priority!r}")
        result = self._call(
            "transfer",
            {
                "destinations": [{"amount": int(amount), "address": destination.strip()}],
                "account_index": int(account_index),
                "priority": int(priority),
                "do_not_relay": bool(do_not_relay),
                "get_tx_key": False,
            },
            timeout=self.send_timeout,
        )
        txid = str(result.get("tx_hash", ""))
        if not txid:
            raise EngineError("the engine built a transaction but returned no tx_hash")
        return {
            "txid": txid,
            "fee": int(result.get("fee", 0)),
            "amount": int(result.get("amount", 0)),
            "relayed": not do_not_relay,
            "weight": int(result.get("weight", 0) or 0),
        }

    # -- the calls that touch key material, and only these ------------------
    #
    # Two of them carry a seed across the boundary: reveal_seed hands one back,
    # restore_wallet takes one in. Both exist because a person asked for them by
    # name, both are called from xzprv.seed alone, and neither logs, prints or
    # keeps what it handles.

    def reveal_seed(self) -> str:
        """Ask the engine for this wallet's mnemonic, for the command that shows it."""

        result = self._call("query_key", {"key_type": "mnemonic"})
        seed = str(result.get("key", "")).strip()
        if not seed:
            raise EngineError("the engine returned no seed for this wallet")
        return seed

    def change_password(self, current: str, new: str) -> None:
        """Change the wallet file's password. The old one is required by the engine."""

        if not new:
            raise EngineError("a new wallet password must not be empty")
        if len(new) < seed_module.MIN_PASSWORD_LENGTH:
            raise EngineError(
                f"a wallet password must be at least {seed_module.MIN_PASSWORD_LENGTH} characters"
            )
        self._call("change_wallet_password", {"old_password": current, "new_password": new})

    def restore_wallet(
        self,
        filename: str,
        seed: str,
        restore_height: int,
        password: str = "",
        language: str = "English",
        seed_offset: str = "",
    ) -> None:
        """Restore a wallet file from a seed, starting the scan at a block height.

        ``seed_offset`` is the passphrase a wallet was created with, which the
        engine XORs into the key it derives. It is secret material: it is passed
        to the engine and never returned, logged or put in an error message. An
        empty offset is not sent at all, so the engine's own default applies.
        """

        if not filename or "/" in filename or "\\" in filename:
            raise EngineError(f"refusing a wallet name that is a path: {filename!r}")
        if not isinstance(seed, str) or not seed.strip():
            raise EngineError("a restore needs a seed")
        if isinstance(restore_height, bool) or not isinstance(restore_height, int) or restore_height < 0:
            raise EngineError(f"a restore height must be a non-negative block height, not {restore_height!r}")
        if not isinstance(seed_offset, str):
            raise EngineError("a seed offset must be text")
        params = {
            "restore_height": int(restore_height),
            "filename": filename,
            "password": password,
            "seed": seed.strip(),
            "language": language,
        }
        if seed_offset:
            params["seed_offset"] = seed_offset
        self._call("restore_deterministic_wallet", params, timeout=self.send_timeout)

    def transfer_status(self, txid: str) -> dict:
        """Where one transaction stands, by its id."""

        if not txid or not isinstance(txid, str):
            raise EngineError("transfer_status needs a txid")
        result = self._call("get_transfer_by_txid", {"txid": txid}, timeout=max(self.timeout, 60.0))
        row = result.get("transfer") or {}
        if not row:
            raise EngineError(f"the wallet knows no transfer with txid {txid}")
        height = row.get("height")
        return {
            "txid": str(row.get("txid", txid)),
            "confirmations": int(row.get("confirmations", 0) or 0),
            "height": int(height) if height else None,
            "in_pool": bool(row.get("in_pool", False)),
            "amount": int(row.get("amount", 0) or 0),
            "fee": int(row.get("fee", 0) or 0),
            "type": str(row.get("type", "")),
        }
