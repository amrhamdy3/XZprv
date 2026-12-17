# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Run the wallet engine for one wallet file.

The application layer never holds keys. It starts the official
``monero-wallet-rpc``, which does, binds it to loopback, and talks to it there.

Two things this module decides, so no command has to:

* which network flag the engine gets, and whether that network is allowed at
  all (mainnet needs an explicit opt-in, see :mod:`xzprv.networks`);
* whether the daemon the wallet is pointed at is trusted. A trusted daemon is
  told things a stranger must not be told, so the flag is set only when the
  daemon is on this machine.
"""

from __future__ import annotations

import os
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .engines.xmr_rpc import LOOPBACK_HOSTS, MoneroWalletRpcEngine
from .errors import EngineError, XzprvError
from .networks import Network, NetworkProfile, profile, require_allowed

BINARY_ENV = "XZPRV_MONERO_BIN"
PASSWORD_ENV = "XZPRV_WALLET_PASSWORD"
DEFAULT_WALLET_NAME = "xzprv"


class WalletDaemonError(XzprvError):
    """The engine could not be started, or the wallet could not be opened."""


def binary_dir(explicit: str | Path | None = None) -> Path:
    """Where the official Monero binaries are. Never guessed."""

    raw = str(explicit) if explicit else os.environ.get(BINARY_ENV, "")
    if not raw.strip():
        raise WalletDaemonError(
            f"set {BINARY_ENV} (or pass --monero-bin) to the directory holding monero-wallet-rpc"
        )
    path = Path(raw).expanduser()
    if not (path / "monero-wallet-rpc").is_file():
        raise WalletDaemonError(f"no monero-wallet-rpc in {path}")
    return path


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def daemon_host(address: str) -> str:
    text = (address or "").strip()
    if not text:
        return ""
    host = text.rsplit(":", 1)[0] if ":" in text else text
    return host.strip("[]")


def is_loopback_daemon(address: str) -> bool:
    return daemon_host(address) in LOOPBACK_HOSTS


@dataclass(frozen=True)
class WalletSpec:
    """Everything the engine needs, and nothing secret."""

    network: Network
    wallet_dir: Path
    wallet_name: str = DEFAULT_WALLET_NAME
    daemon_address: str = ""
    monero_bin: str | Path | None = None
    rpc_port: int = 0
    log_dir: Path | None = None
    opt_in_mainnet: bool = False

    @property
    def resolved_daemon(self) -> str:
        """The daemon this wallet talks to: the one given, or loopback on this network."""

        text = (self.daemon_address or "").strip()
        return text or f"127.0.0.1:{profile(self.network).daemon_rpc_port}"

    @property
    def password(self) -> str:
        """The wallet file's password, from the environment only.

        It is never a command-line flag (visible in the process list), never a
        field in a config file this repository writes, and never printed.
        """

        return os.environ.get(PASSWORD_ENV, "")


def build_command(spec: WalletSpec, port: int) -> list[str]:
    """The exact argv the engine is started with, reviewable in one place."""

    prof: NetworkProfile = require_allowed(spec.network, opt_in=spec.opt_in_mainnet)
    command = [
        str(binary_dir(spec.monero_bin) / "monero-wallet-rpc"),
        "--rpc-bind-ip", "127.0.0.1",
        "--rpc-bind-port", str(port),
        "--daemon-address", spec.resolved_daemon,
        "--wallet-dir", str(spec.wallet_dir),
        # The RPC is bound to loopback and disabled login is what keeps it
        # usable without a password on a single-user machine; the port is
        # never exposed, and the process holds the keys.
        "--disable-rpc-login",
        "--non-interactive",
        "--log-level", "1",
    ]
    if prof.flag:
        command.append(prof.flag)
    if spec.log_dir:
        command += ["--log-file", str(Path(spec.log_dir) / "monero-wallet-rpc.log")]
    if is_loopback_daemon(spec.resolved_daemon):
        # Only a daemon on this machine is told what a trusted daemon is told.
        command.append("--trusted-daemon")
    return command


class WalletDaemon:
    """One ``monero-wallet-rpc`` process, and the engine client bound to it."""

    def __init__(self, spec: WalletSpec, *, timeout: float = 90.0) -> None:
        self.spec = spec
        self.timeout = timeout
        self.port = spec.rpc_port or free_port()
        self.process: subprocess.Popen | None = None
        self.engine: MoneroWalletRpcEngine | None = None
        self.console_log: Path | None = None

    def __enter__(self) -> MoneroWalletRpcEngine:
        """Hand back the engine client, ready to use."""

        return self.start()

    def __exit__(self, *exc_info) -> None:
        self.stop()

    def start(self) -> MoneroWalletRpcEngine:
        self.spec.wallet_dir.mkdir(parents=True, exist_ok=True)
        command = build_command(self.spec, self.port)
        log_dir = Path(self.spec.log_dir) if self.spec.log_dir else self.spec.wallet_dir
        log_dir.mkdir(parents=True, exist_ok=True)
        self.console_log = log_dir / "monero-wallet-rpc.console.log"
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=open(self.console_log, "wb"),
            stderr=subprocess.STDOUT,
        )
        engine = MoneroWalletRpcEngine(port=self.port, wallet_dir=self.spec.wallet_dir)
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise WalletDaemonError(
                    f"monero-wallet-rpc exited with {self.process.returncode}; see {self.console_log}"
                )
            usable, reason = engine.available()
            if usable:
                self.engine = engine
                return engine
            time.sleep(0.4)
        self.stop()
        raise WalletDaemonError(f"monero-wallet-rpc did not answer on port {self.port} in {self.timeout:.0f}s")

    def stop(self) -> None:
        if self.process is None:
            return
        if self.engine is not None:
            try:
                self.engine.stop_wallet()
            except Exception:  # shutting down anyway
                pass
        if self.process.poll() is None:
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=5)
        self.process = None


def ensure_wallet(engine: MoneroWalletRpcEngine, spec: WalletSpec, *, create: bool = False) -> str:
    """Open the wallet file, creating it only when the caller asked, and return its address."""

    password = spec.password
    try:
        engine.open_wallet(spec.wallet_name, password)
    except EngineError as exc:
        if not create:
            raise WalletDaemonError(
                f"no wallet file {spec.wallet_name!r} in {spec.wallet_dir} ({exc}); "
                "pass --create to make a new one"
            ) from exc
        engine.create_wallet(spec.wallet_name, password)
    return engine.address()


def watch_daemon(engine: MoneroWalletRpcEngine, spec: WalletSpec) -> tuple[bool, str]:
    """Whether the wallet's own address belongs to the network it was started for."""

    network = engine.network()
    wanted = profile(spec.network).label
    if network is None:
        return False, f"the wallet's address is not on a network this build knows, wanted {wanted}"
    if network is not spec.network:
        return False, f"the wallet's address is on {network.value}, but the engine was started for {wanted}"
    return True, f"the wallet's address is on {wanted}"
