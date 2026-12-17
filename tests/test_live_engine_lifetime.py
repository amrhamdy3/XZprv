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
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from xzprv.networks import Network
from xzprv.walletd import WalletDaemon, WalletSpec, free_port

MONERO_BIN = os.environ.get("XZPRV_MONERO_BIN", "")


def connectable(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1.0):
            return True
    except OSError:
        return False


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
            login = daemon.login_config
            cls.state["login_mode"] = oct(login.stat().st_mode)[-3:] if login else None
            cls.state["password_in_argv"] = daemon.rpc_password in " ".join(daemon.process.args)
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
        self.assertFalse(self.state["password_in_argv"])

    def test_the_credential_file_is_private_and_removed_afterwards(self):
        self.assertEqual(self.state["login_mode"], "600")
        self.assertTrue(self.state["login_removed"])

    def test_the_engine_is_not_listening_after_the_command(self):
        self.assertFalse(self.state["after"])


if __name__ == "__main__":
    unittest.main()
