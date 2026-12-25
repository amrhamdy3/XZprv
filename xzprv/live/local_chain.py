# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The process and RPC mechanics the local-chain harnesses share.

Two harnesses build a throwaway chain and read it back: one on ``--testnet``
(:mod:`xzprv.live.xmr_testnet`) and one on ``--regtest`` with RingCT active
(:mod:`xzprv.live.xmr_ringct`). The chains are different, and so is everything
each run concludes from them. What is the same is how a daemon and a wallet RPC
are started, talked to and shut down, and that is all this module holds.

What stays in each harness: what a chain's numbers mean, what a fixture should
expect, and what a run asserts. Only one of the two ever has an amount to hide,
and the module that hides it is the module that says so.

A failed call stays a failed call. :class:`RpcPolicy` is where a harness states
what a lost answer means, and no policy in this package lets a call that moves
money or changes a wallet be sent twice: the answer is gone, and a retry cannot
find out whether the call took effect.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import IO, Any, Mapping

from ..errors import XzprvError
from ..walletd import free_port

LOOPBACK = "127.0.0.1"
# How long a retried call waits before it is sent again.
RETRY_DELAY_SECONDS = 0.6


class LocalChainError(XzprvError):
    """A local chain could not be started, talked to or read."""


class RpcPolicy:
    """What one harness allows when a call's answer is lost.

    The sending lives in :func:`json_rpc` and :func:`plain_rpc`; a policy
    answers the questions around it. ``attempts`` is how many times a JSON-RPC
    method may be sent, ``plain_attempts`` the same for a daemon endpoint served
    outside ``/json_rpc``, ``lost`` what a failure means once the last attempt
    has failed, and the two ``result_of`` methods what a reply carries.

    The defaults here send everything once, let a failure out unchanged and read
    a reply the plain way, which is what a harness that has not thought about
    retries should get.
    """

    error: type[XzprvError] = LocalChainError

    def attempts(self, method: str) -> int:
        return 1

    def plain_attempts(self) -> int:
        return 1

    def lost(self, name: str, exc: Exception, attempts: int) -> Exception | None:
        """The failure to report for a lost answer, or None to raise the original."""

        return None

    def result_of(self, name: str, payload: Mapping[str, Any]) -> dict:
        """The result of a JSON-RPC reply, or the error it reports instead."""

        return payload["result"]

    def plain_result_of(self, name: str, payload: Mapping[str, Any]) -> dict:
        """The payload of a non-``json_rpc`` reply, or the failure it reports."""

        return payload


def _post(port: int, path: str, body: Mapping[str, Any], timeout: float) -> dict:
    request = urllib.request.Request(
        f"http://{LOOPBACK}:{port}/{path}",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _send(
    policy: RpcPolicy,
    port: int,
    path: str,
    body: Mapping[str, Any],
    timeout: float,
    name: str,
    attempts: int,
) -> dict:
    """POST once, and send it again only as far as the policy allows."""

    last: Exception | None = None
    for attempt in range(attempts):
        try:
            return _post(port, path, body, timeout)
        except (urllib.error.URLError, ConnectionResetError, TimeoutError) as exc:
            last = exc
            if attempt == attempts - 1:
                reported = policy.lost(name, exc, attempts)
                if reported is None:
                    raise
                raise reported from exc
            time.sleep(RETRY_DELAY_SECONDS)
    raise policy.error(f"{name} failed: {last}")  # pragma: no cover - the loop returns or raises


def json_rpc(
    policy: RpcPolicy,
    port: int,
    method: str,
    params: Mapping[str, Any] | None = None,
    timeout: float = 20.0,
) -> dict:
    """One JSON-RPC call to a loopback daemon or wallet."""

    body = {"jsonrpc": "2.0", "id": "0", "method": method, "params": dict(params or {})}
    payload = _send(policy, port, "json_rpc", body, timeout, method, policy.attempts(method))
    return policy.result_of(method, payload)


def plain_rpc(
    policy: RpcPolicy,
    port: int,
    path: str,
    params: Mapping[str, Any] | None = None,
    timeout: float = 60.0,
) -> dict:
    """One call to a daemon endpoint served outside /json_rpc."""

    payload = _send(policy, port, path, dict(params or {}), timeout, path, policy.plain_attempts())
    return policy.plain_result_of(path, payload)


def wait_for(
    what: str,
    check,
    timeout: float,
    interval: float = 0.5,
    *,
    error: type[XzprvError] = LocalChainError,
    detail=None,
):
    """Wait for a process to answer, or say which one never did.

    ``detail`` renders the last failure for the timeout message. The two
    harnesses have always worded that line differently, and a report a person
    reads is not something a shared seam should reword.
    """

    deadline = time.time() + timeout
    last: Exception | None = None
    while time.time() < deadline:
        try:
            value = check()
        except Exception as exc:  # not up yet
            last = exc
        else:
            if value:
                return value
        time.sleep(interval)
    raise error(f"timed out waiting for {what}{detail(last) if detail else ''}")


class LocalChain:
    """A throwaway local chain: one daemon, one wallet RPC, both on loopback.

    A subclass says what to start and what to check about it. The start order,
    the readiness waits, the 0700 wallet directory, the console pipe and the
    bounded shutdown are here, because they are the same on either chain.
    """

    error: type[XzprvError] = LocalChainError

    def __init__(self, monero_bin: str | Path, workdir: str | Path | None = None, *, prefix: str) -> None:
        self.bin = Path(monero_bin)
        self.workdir = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix=prefix))
        self._owns_workdir = workdir is None
        self.daemon: subprocess.Popen | None = None
        self.wallet: subprocess.Popen | None = None
        self.daemon_port = 0
        self.wallet_port = 0
        self.wallet_dir = self.workdir / "wallet"
        self.seed = ""
        self._daemon_log: IO[bytes] | None = None
        self._wallet_log: IO[bytes] | None = None

    # -- what the subclass says about its own chain ------------------------
    def daemon_network_args(self) -> list[str]:
        """The flag that puts the daemon on this harness's chain."""

        raise NotImplementedError

    def wallet_network_args(self) -> list[str]:
        """The same flag for the wallet, when the wallet takes one."""

        return []

    def wallet_extra_args(self) -> list[str]:
        """Anything else this chain needs the wallet started with."""

        return []

    def check_daemon(self) -> None:
        """Refuse to go on with a daemon that is not the chain this run claims."""

        raise NotImplementedError

    # -- lifecycle ---------------------------------------------------------
    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc_info) -> None:
        self.stop()

    def rpc(self, port: int, method: str, params=None, timeout: float = 20.0) -> dict:
        """This harness's own RPC call, with this harness's policy."""

        raise NotImplementedError

    def start(self) -> None:
        self._daemon_log = (self.workdir / "monerod.console.log").open("wb")
        self._wallet_log = (self.workdir / "wallet-rpc.console.log").open("wb")
        for name in ("monerod", "monero-wallet-rpc"):
            if not (self.bin / name).is_file():
                raise self.error(f"{name} not found in {self.bin}")
        # 0700, because the daemon refuses a wallet directory other local users can
        # enter and a throwaway wallet still holds throwaway keys.
        self.wallet_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.wallet_dir, 0o700)
        self.daemon_port, zmq_port, p2p_port, self.wallet_port = (
            free_port(),
            free_port(),
            free_port(),
            free_port(),
        )
        # --non-interactive stays OFF: the daemon only reads mining commands
        # from its console while the interactive console is running.
        self.daemon = subprocess.Popen(
            [
                str(self.bin / "monerod"),
                *self.daemon_network_args(),
                "--offline",
                "--fixed-difficulty",
                "1",
                "--data-dir",
                str(self.workdir / "chain"),
                "--rpc-bind-port",
                str(self.daemon_port),
                "--zmq-rpc-bind-port",
                str(zmq_port),
                "--p2p-bind-port",
                str(p2p_port),
                "--p2p-bind-ip",
                LOOPBACK,
                "--rpc-bind-ip",
                LOOPBACK,
                "--no-igd",
                "--hide-my-port",
                "--log-file",
                str(self.workdir / "monerod.log"),
                "--log-level",
                "1",
            ],
            stdin=subprocess.PIPE,
            stdout=self._daemon_log,
            stderr=subprocess.STDOUT,
        )
        wait_for(
            "monerod RPC",
            lambda: self.rpc(self.daemon_port, "get_info")["height"] >= 0,
            timeout=90,
            error=self.error,
            detail=self.timeout_detail,
        )
        self.check_daemon()

        self.wallet = subprocess.Popen(
            [
                str(self.bin / "monero-wallet-rpc"),
                *self.wallet_network_args(),
                "--rpc-bind-port",
                str(self.wallet_port),
                "--daemon-address",
                f"{LOOPBACK}:{self.daemon_port}",
                "--trusted-daemon",
                "--wallet-dir",
                str(self.wallet_dir),
                "--disable-rpc-login",
                *self.wallet_extra_args(),
                "--log-file",
                str(self.workdir / "wallet-rpc.log"),
                "--log-level",
                "1",
                "--non-interactive",
            ],
            stdin=subprocess.DEVNULL,
            stdout=self._wallet_log,
            stderr=subprocess.STDOUT,
        )
        wait_for(
            "monero-wallet-rpc",
            lambda: self.rpc(self.wallet_port, "get_version"),
            timeout=90,
            error=self.error,
            detail=self.timeout_detail,
        )

    def stop(self) -> None:
        """Shut the throwaway chain down, bounded: ask nicely, then insist."""

        for process, quit_rpc in ((self.wallet, "stop_wallet"), (self.daemon, None)):
            if process is None or process.poll() is not None:
                continue
            try:
                if quit_rpc:
                    self.rpc(self.wallet_port, quit_rpc, timeout=3)
                else:
                    self._console("exit")
            except Exception:  # shutting down anyway
                pass
            try:
                process.wait(timeout=6)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=4)
        self.seed = ""
        for handle in (self._daemon_log, self._wallet_log):
            if handle is not None:
                try:
                    handle.close()
                except OSError:  # shutting down anyway
                    pass
        self._daemon_log = None
        self._wallet_log = None
        if self._owns_workdir:
            shutil.rmtree(self.workdir, ignore_errors=True)

    # -- console -----------------------------------------------------------
    def _console(self, line: str) -> None:
        if self.daemon is None or self.daemon.stdin is None:
            raise self.error("daemon console is not available")
        self.daemon.stdin.write((line + "\n").encode())
        self.daemon.stdin.flush()

    def timeout_detail(self, last: Exception | None) -> str:
        """How this harness words the last failure in a timeout message.

        Nothing by default: a harness that wants that failure named in the
        message says so itself.
        """

        return ""
