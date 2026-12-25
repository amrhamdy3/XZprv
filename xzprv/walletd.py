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

import atexit
import ctypes
import os
import secrets
import signal
import stat
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Callable

from .engines.xmr_rpc import LOOPBACK_HOSTS, MoneroWalletRpcEngine
from .errors import EngineError, XzprvError
from .networks import Network, NetworkProfile, profile, require_allowed

BINARY_ENV = "XZPRV_MONERO_BIN"
PASSWORD_ENV = "XZPRV_WALLET_PASSWORD"
DEFAULT_WALLET_NAME = "xzprv"
# The wallet directory holds wallet files and the engine's console log, and the
# log records every request the engine served. Both are created readable by
# their owner only. A umask can clear bits from these modes but never add any.
OWNER_ONLY_DIR_MODE = 0o700
OWNER_ONLY_FILE_MODE = 0o600
# The RPC credential this process makes up for each run. The user name is fixed
# so it is recognisable in a log; the password is fresh every time.
RPC_USER = "xzprv"
RPC_PASSWORD_BYTES = 24
LOGIN_CONFIG_NAME = "rpc-login.conf"
# Linux: SIGTERM this process when its parent dies, however the parent dies.
PR_SET_PDEATHSIG = 1


def die_with_parent() -> None:
    """Ask the kernel to kill the engine when the process that started it dies.

    Runs in the child between fork and exec, so a SIGKILL of the parent cannot
    leave ``monero-wallet-rpc`` running on a port with a live credential. The
    parent id is read first: if the parent died in the moment between fork and
    this call, the kernel's signal is already gone, and the child exits instead
    of outliving it.
    """

    parent = os.getppid()
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        libc.prctl(PR_SET_PDEATHSIG, int(signal.SIGTERM), 0, 0, 0)
    except Exception:  # not Linux, or no libc: the ppid check below still holds
        pass
    if os.getppid() != parent:
        os._exit(1)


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


# What listening_socket_owner returns where the platform has no /proc to read.
OWNER_UNKNOWN = -1
TCP_LISTEN = "0A"


def listening_socket_owner(port: int) -> int | None:
    """The pid holding the listening socket on 127.0.0.1:port.

    ``None`` means nothing is listening there, or nothing this user can see.
    ``OWNER_UNKNOWN`` means this platform has no /proc to read, which is how a
    caller tells "nobody holds it" apart from "this machine cannot say".

    Linux only, and it reads two files rather than asking the kernel for
    anything privileged: the listening socket's inode from /proc/net/tcp, then
    the process whose file-descriptor table holds that inode.
    """

    if not Path("/proc/net/tcp").exists():
        return OWNER_UNKNOWN
    inode = _listening_inode(port)
    if inode is None:
        return None
    return _socket_owner_pid(inode)


def _listening_inode(port: int) -> str | None:
    """The inode of the LISTEN socket on 127.0.0.1:port, from /proc/net/tcp."""

    try:
        rows = Path("/proc/net/tcp").read_text(encoding="utf-8").splitlines()[1:]
    except OSError:
        return None
    wanted = f"0100007F:{port:04X}"  # 127.0.0.1 as the kernel prints it
    for row in rows:
        fields = row.split()
        if len(fields) > 9 and fields[1] == wanted and fields[3] == TCP_LISTEN:
            return fields[9]
    return None


def _socket_owner_pid(inode: str) -> int | None:
    """The pid whose file-descriptor table holds this socket inode."""

    target = f"socket:[{inode}]"
    try:
        entries = list(Path("/proc").iterdir())
    except OSError:
        return None
    for entry in entries:
        if not entry.name.isdigit():
            continue
        try:
            handles = list((entry / "fd").iterdir())
        except OSError:  # another user's process, or it exited
            continue
        for handle in handles:
            try:
                if os.readlink(handle) == target:
                    return int(entry.name)
            except OSError:
                continue
    return None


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


# The wallet directory this tool makes for itself. A directory under here is
# ours to tighten; anything else is a path the user pointed at.
DEFAULT_WALLET_ROOT = Path.home() / ".xzprv"


def _is_owner_only(path: Path) -> bool:
    return stat.S_IMODE(path.stat().st_mode) & 0o077 == 0


def _inside_default_root(path: Path) -> bool:
    try:
        Path(path).resolve().relative_to(DEFAULT_WALLET_ROOT.resolve())
    except (ValueError, OSError):
        return False
    return True


def _owner_only_dir(path: Path) -> None:
    """Create a directory only its owner can enter, or refuse one that is not.

    A directory this process creates is made owner-only. One that was already
    there is only tightened when it sits inside this tool's own default root
    (``~/.xzprv``): a path the user pointed at may be shared on purpose, and
    changing its permissions behind their back is worse than refusing it. The
    wallet file inside it holds the keys to whatever funds the wallet holds, so
    a directory other local users can enter is refused rather than used.
    """

    if path.exists():
        if _is_owner_only(path):
            return
        if _inside_default_root(path):
            os.chmod(path, OWNER_ONLY_DIR_MODE)
            return
        mode = stat.S_IMODE(path.stat().st_mode)
        raise WalletDaemonError(
            f"{path} is mode {mode:04o}, so other local users can enter it, and it holds this "
            f"wallet's files. It is not inside {DEFAULT_WALLET_ROOT}, so this tool will not change "
            f"a directory you pointed it at: run `chmod 700 {path}` and start again"
        )
    path.mkdir(parents=True, exist_ok=True, mode=OWNER_ONLY_DIR_MODE)
    # mkdir's mode is masked by the umask; this makes it exactly owner-only.
    os.chmod(path, OWNER_ONLY_DIR_MODE)


def _owner_only_log(path: Path) -> IO[bytes]:
    """Open the engine's console log readable by its owner only."""

    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, OWNER_ONLY_FILE_MODE)
    # os.open's mode applies only to a file it creates, so a log left by an
    # earlier run keeps its old mode until it is set here.
    os.chmod(path, OWNER_ONLY_FILE_MODE)
    return os.fdopen(descriptor, "wb")


def build_command(spec: WalletSpec, port: int, login_config: Path) -> list[str]:
    """The exact argv the engine is started with, reviewable in one place.

    The RPC credential is not in here. It is written to a file only this user
    can read, and the engine is pointed at that file, because anything in argv
    is readable by every process on the machine.
    """

    prof: NetworkProfile = require_allowed(spec.network, opt_in=spec.opt_in_mainnet)
    command = [
        str(binary_dir(spec.monero_bin) / "monero-wallet-rpc"),
        "--rpc-bind-ip", "127.0.0.1",
        "--rpc-bind-port", str(port),
        "--daemon-address", spec.resolved_daemon,
        "--wallet-dir", str(spec.wallet_dir),
        "--config-file", str(login_config),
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
        # Fresh for this run, never reused, never in argv, never in a log.
        self.rpc_password = secrets.token_urlsafe(RPC_PASSWORD_BYTES)
        self.login_config: Path | None = None
        self.login_mode: str | None = None
        self.socket_owner: int | None = None
        self._previous_sigterm = None

    def __enter__(self) -> MoneroWalletRpcEngine:
        """Hand back the engine client, ready to use."""

        return self.start()

    def __exit__(self, *exc_info) -> None:
        self.stop()

    def start(self) -> MoneroWalletRpcEngine:
        _owner_only_dir(self.spec.wallet_dir)
        log_dir = Path(self.spec.log_dir) if self.spec.log_dir else self.spec.wallet_dir
        _owner_only_dir(log_dir)
        self.login_config = self._write_login_config(log_dir)
        command = build_command(self.spec, self.port, self.login_config)
        self.console_log = log_dir / "monero-wallet-rpc.console.log"
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=_owner_only_log(self.console_log),
            stderr=subprocess.STDOUT,
            preexec_fn=die_with_parent,
        )
        engine = MoneroWalletRpcEngine(
            port=self.port,
            wallet_dir=self.spec.wallet_dir,
            rpc_user=RPC_USER,
            rpc_password=self.rpc_password,
        )
        # The engine lives exactly as long as this command: a normal exit, a
        # failed command and a kill all take it down, and it never outlives the
        # process that started it.
        atexit.register(self.stop)
        if self._previous_sigterm is None:
            self._previous_sigterm = signal.signal(signal.SIGTERM, self._on_sigterm)
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise WalletDaemonError(
                    f"monero-wallet-rpc exited with {self.process.returncode}; see {self.console_log}"
                )
            usable, reason = engine.available()
            if usable:
                self._require_our_own_engine()
                self.engine = engine
                # The engine holds the credential in memory now, so nothing on
                # disk needs to hold it for the rest of the run: a kill after
                # this point leaves no credential behind.
                self.login_mode = oct(os.stat(self.login_config).st_mode)[-3:]
                self._remove_login_config()
                return engine
            time.sleep(0.4)
        self.stop()
        raise WalletDaemonError(f"monero-wallet-rpc did not answer on port {self.port} in {self.timeout:.0f}s")

    def _require_our_own_engine(self) -> None:
        """Refuse an endpoint that is not the engine this command started.

        The port is picked by binding it and letting it go, and monero-wallet-rpc
        then binds it itself; it cannot be handed a socket that is already
        bound. So the port can be taken between the two steps and something else
        can answer on it. This checks the socket that is actually listening,
        before this process has sent anything but a request that carries no
        credential and no body.
        """

        owner = listening_socket_owner(self.port)
        self.socket_owner = owner
        if owner is OWNER_UNKNOWN:
            # On Linux the port can still be taken: taking it now yields nothing,
            # because the only request that reaches it is an empty POST and the
            # command exits with an error instead of using it. On macOS and
            # Windows there is no /proc to trace the socket, so the ownership
            # check is skipped there and the residual exposure there is
            # unchanged: the challenge rule alone is what stands between an
            # impostor and the request that follows it.
            return
        if owner == self.process.pid:
            return
        holder = "no process this user can see" if owner is None else f"pid {owner}"
        engine_pid = self.process.pid if self.process is not None else None
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
        self.stop()
        raise WalletDaemonError(
            f"something answered on 127.0.0.1:{self.port}, but the socket there is held by "
            f"{holder} and not by the engine this command started (pid {engine_pid}); "
            "nothing was sent to it"
        )

    def _write_login_config(self, directory: Path) -> Path:
        """Write the RPC credential where only this user can read it."""

        target = directory / LOGIN_CONFIG_NAME
        # A file left by a run that was killed is useless and still readable;
        # clear it before this run writes its own.
        try:
            target.unlink()
        except FileNotFoundError:
            pass
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
        handle = os.open(target, flags, 0o600)
        try:
            os.write(handle, f"rpc-login = {RPC_USER}:{self.rpc_password}\n".encode("utf-8"))
            os.fsync(handle)
        finally:
            os.close(handle)
        os.chmod(target, 0o600)
        self.login_config = target
        return target

    def _on_sigterm(self, signum, frame) -> None:
        self.stop()
        if self._previous_sigterm is not None:
            signal.signal(signal.SIGTERM, self._previous_sigterm)
        os.kill(os.getpid(), signal.SIGTERM)

    def stop(self) -> None:
        if self.process is None:
            self._remove_login_config()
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
        self._remove_login_config()

    def _remove_login_config(self) -> None:
        if self.login_config is not None:
            try:
                self.login_config.unlink()
            except OSError:
                pass
            self.login_config = None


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
