# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Opt-in live check: the engine exists only while a command is running.

Skipped unless ``XZPRV_MONERO_BIN`` points at a directory holding the official
``monero-wallet-rpc``. It starts the engine the way a command does, records what
the port looked like before, during and after, and stops it the way a command
does.

No node is needed: the engine answers its own RPC without one, and the daemon
address here points at a port nothing listens on.
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from xzprv.errors import XzprvError
from xzprv.networks import Network
from xzprv.walletd import WalletDaemon, WalletSpec, free_port

MONERO_BIN = os.environ.get("XZPRV_MONERO_BIN", "")


def _pythonpath() -> str:
    """The checkout first, then whatever the runner already had.

    Assigning outright dropped the runner's own PYTHONPATH, so a CI that puts a
    dependency there broke these two tests and nothing else.
    """

    checkout = str(Path(__file__).resolve().parents[1])
    existing = os.environ.get("PYTHONPATH", "")
    return checkout + (os.pathsep + existing if existing else "")


def connectable(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1.0):
            return True
    except OSError:
        return False


def _alive(pid: int) -> bool:
    """Whether a process still exists and can still do anything, without signalling it.

    ``os.kill(pid, 0)`` succeeds on a zombie, and a zombie is dead: the kernel
    keeps the entry only until whoever inherited the process reaps it. Under an
    init that never reaps - a container whose PID 1 is not an init, which is
    what this test met the first time it ever ran - the entry stays for as long
    as the container does, so the engine was reported alive minutes after the
    SIGKILL had taken it. The state is read rather than guessed; on a system
    with no /proc the old conservative answer stands.
    """

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except (OSError, IndexError):
        return True
    return not fields or fields[0] != "Z"


def unauthenticated_status(port: int) -> int:
    body = json.dumps({"jsonrpc": "2.0", "id": "0", "method": "get_version"}).encode()
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/json_rpc",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return int(response.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)
    except OSError:
        return 0


@unittest.skipUnless(MONERO_BIN, "set XZPRV_MONERO_BIN to run the live engine lifetime check")
class EngineLifetimeTests(unittest.TestCase):
    state = {}

    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        workdir = Path(cls._tmp.name)
        spec = WalletSpec(
            network=Network.STAGENET,
            wallet_dir=workdir,
            monero_bin=MONERO_BIN,
            daemon_address="127.0.0.1:1",
            rpc_port=free_port(),
            log_dir=workdir,
        )
        port = spec.rpc_port
        cls.state["before"] = connectable(port)
        daemon = WalletDaemon(spec, timeout=60)
        engine = daemon.start()
        try:
            cls.state["during_unauth"] = unauthenticated_status(port)
            usable, reason = engine.available()
            cls.state["authenticated"] = usable
            cls.state["reason"] = reason
            cls.state["login_mode"] = daemon.login_mode
            cls.state["login_gone_during"] = not (workdir / "rpc-login.conf").exists()
            cls.state["password_present"] = bool(daemon.rpc_password)
            # Compared against each argument, not searched for inside the joined
            # command line: "" is a substring of everything, and a password that
            # happens to sit inside a path would have passed either way.
            cls.state["password_in_argv"] = any(
                arg == daemon.rpc_password for arg in daemon.process.args
            )
        finally:
            daemon.stop()
        cls.state["after"] = connectable(port)
        cls.state["login_removed"] = daemon.login_config is None

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_the_engine_is_not_listening_before_the_command(self):
        self.assertFalse(self.state["before"])

    def test_an_unauthenticated_request_during_the_window_is_refused(self):
        self.assertEqual(self.state["during_unauth"], 401)

    def test_the_authenticated_client_works_during_the_window(self):
        self.assertTrue(self.state["authenticated"], self.state.get("reason"))

    def test_the_credential_is_not_in_argv(self):
        self.assertTrue(self.state["password_present"], "the engine started with no password at all")
        self.assertFalse(self.state["password_in_argv"])

    def test_the_credential_file_is_private_and_removed_afterwards(self):
        self.assertEqual(self.state["login_mode"], "600")
        self.assertTrue(self.state["login_gone_during"])
        self.assertTrue(self.state["login_removed"])

    def test_a_sigkilled_parent_leaves_no_engine_and_no_credential(self):
        """Kill the process that started the engine, the way a crash would.

        Nothing gets to run on the way out: the kernel has to take the engine
        down. The port must stop answering, and no credential file may be left
        in the directory the command used.
        """

        workdir = Path(self._tmp.name) / "sigkill"
        # 0700, not the default. WalletDaemon.start() refuses a wallet directory
        # other local users can enter when it is outside ~/.xzprv, and a plain
        # mkdir under the usual 022 umask is 0755 - so the child died on that
        # guard and this test never reached the SIGKILL it exists to check. The
        # guard is deliberate and tested elsewhere; the directory here has to be
        # owner-only for the engine to start at all.
        workdir.mkdir(mode=0o700, exist_ok=True)
        marker = workdir / "started.json"
        script = (
            "import json, os, sys, time\n"
            "from pathlib import Path\n"
            "from xzprv.networks import Network\n"
            "from xzprv.walletd import WalletDaemon, WalletSpec, free_port\n"
            "workdir = Path(sys.argv[1])\n"
            "spec = WalletSpec(network=Network.STAGENET, wallet_dir=workdir,\n"
            "                  monero_bin=os.environ['XZPRV_MONERO_BIN'],\n"
            "                  daemon_address='127.0.0.1:1',\n"
            "                  rpc_port=free_port(), log_dir=workdir)\n"
            "daemon = WalletDaemon(spec, timeout=60)\n"
            "daemon.start()\n"
            "Path(sys.argv[2]).write_text(json.dumps({'port': daemon.port, 'pid': daemon.process.pid}))\n"
            "time.sleep(300)\n"
        )
        env = dict(os.environ)
        env["PYTHONPATH"] = _pythonpath()
        child = subprocess.Popen(
            [sys.executable, "-c", script, str(workdir), str(marker)],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline and not marker.exists():
                if child.poll() is not None:
                    self.fail(f"the child starting the engine exited with {child.returncode}")
                time.sleep(0.2)
            self.assertTrue(marker.exists(), "the engine never started")
            started = json.loads(marker.read_text())
            port = started["port"]
            engine_pid = started["pid"]
            self.assertTrue(connectable(port), "the engine was not up before the kill")
            child.kill()  # SIGKILL: no atexit, no signal handler, nothing tidy
            child.wait(timeout=30)
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and connectable(port):
                time.sleep(0.2)
            self.assertFalse(connectable(port), "the engine outlived the process that started it")
            # The port going quiet is not the same as the process being gone: an
            # engine whose listener died still holds its wallet files and is the
            # leak that makes a green run exit non-zero. Ask the kernel.
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and _alive(engine_pid):
                time.sleep(0.2)
            self.assertFalse(_alive(engine_pid), f"engine process {engine_pid} survived the SIGKILL")
            self.assertFalse(
                (workdir / "rpc-login.conf").exists(),
                "a credential file was left behind",
            )
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=30)

    def test_the_engine_is_not_listening_after_the_command(self):
        self.assertFalse(self.state["after"])


@unittest.skipUnless(MONERO_BIN, "set XZPRV_MONERO_BIN to run the live set-password check")
class SetPasswordTests(unittest.TestCase):
    """Setting a password, changing it, and the export that depends on it."""

    FIRST = "first-test-passphrase"
    SECOND = "second-test-passphrase"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.workdir = Path(self._tmp.name)
        self.spec = WalletSpec(
            network=Network.STAGENET,
            wallet_dir=self.workdir,
            monero_bin=MONERO_BIN,
            daemon_address="127.0.0.1:1",
            rpc_port=free_port(),
            log_dir=self.workdir,
        )

    def tearDown(self):
        self._tmp.cleanup()

    def _cli(self, *argv, env_password=None, stdin=""):
        env = dict(os.environ)
        env["PYTHONPATH"] = _pythonpath()
        env.pop("XZPRV_WALLET_PASSWORD", None)
        if env_password is not None:
            env["XZPRV_WALLET_PASSWORD"] = env_password
        command = [
            sys.executable, "-m", "xzprv", *argv,
            "--wallet-dir", str(self.workdir),
            "--wallet", self.spec.wallet_name,
            "--monero-bin", MONERO_BIN,
            "--daemon-address", "127.0.0.1:1",
        ]
        return subprocess.run(command, input=stdin, text=True, capture_output=True, env=env, timeout=180)

    def _open_and_reveal(self, password):
        """The seed behind the wallet file for this password, or None if it will not open."""

        daemon = WalletDaemon(self.spec, timeout=60)
        engine = daemon.start()
        try:
            engine.open_wallet(self.spec.wallet_name, password)
            return engine.reveal_seed()
        except XzprvError:
            return None
        finally:
            daemon.stop()

    def test_setting_and_changing_the_password_is_what_opens_the_wallet(self):
        daemon = WalletDaemon(self.spec, timeout=60)
        engine = daemon.start()
        try:
            engine.create_wallet(self.spec.wallet_name, "")
            engine.open_wallet(self.spec.wallet_name, "")
            seed_words = engine.reveal_seed()
        finally:
            daemon.stop()
        self.assertTrue(seed_words)

        # A wallet with no password: setting one asks only for the new password.
        done = self._cli("set-password", stdin=f"{self.FIRST}\n{self.FIRST}\n")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIsNone(self._open_and_reveal(""), "the empty password still opens the wallet")
        self.assertEqual(self._open_and_reveal(self.FIRST), seed_words)

        # Changing it: the current password comes from the environment, the new
        # one is asked for, so the two are never the same value by accident.
        done = self._cli(
            "set-password", env_password=self.FIRST, stdin=f"{self.SECOND}\n{self.SECOND}\n"
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIsNone(self._open_and_reveal(self.FIRST), "the old password still opens the wallet")
        self.assertEqual(self._open_and_reveal(self.SECOND), seed_words)

        # export-seed follows the password the wallet has now.
        refused = self._cli("export-seed", env_password=self.FIRST)
        self.assertNotEqual(refused.returncode, 0, "export-seed opened the wallet with the old password")
        done = self._cli("export-seed", env_password=self.SECOND)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        missing = [word for word in seed_words.split() if word not in done.stdout]
        self.assertEqual(missing, [], "export-seed printed a different seed")


if __name__ == "__main__":
    unittest.main()
