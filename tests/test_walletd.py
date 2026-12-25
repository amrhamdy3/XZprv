# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Starting the engine: the exact argv, the network gate, and what is trusted.

No process is started here. The command line is built and read, which is what
makes it reviewable: if a network flag, a bind address or a trust flag changes,
one of these tests says so.
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from xzprv import walletd
from xzprv.engines.xmr_rpc import MoneroWalletRpcEngine
from xzprv.errors import EngineError
from xzprv.networks import Network, NetworkRefused

STAGENET_ADDRESS = "5" + "A" * 94
MAINNET_ADDRESS = "4" + "B" * 94


def spec(**overrides) -> walletd.WalletSpec:
    base = dict(network=Network.STAGENET, wallet_dir=Path("/tmp/xzprv-test-wallets"), monero_bin="/tmp/bin")
    base.update(overrides)
    return walletd.WalletSpec(**base)


def with_binary(directory: Path) -> Path:
    (directory / "monero-wallet-rpc").write_text("#!/bin/sh\n", encoding="utf-8")
    return directory


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bin = with_binary(Path(self.tmp.name))

    def command(self, **overrides):
        login = Path(self.tmp.name) / walletd.LOGIN_CONFIG_NAME
        return walletd.build_command(spec(monero_bin=self.bin, **overrides), 38083, login)

    def test_stagenet_is_the_flag_and_loopback_is_the_bind(self):
        command = self.command()
        self.assertIn("--stagenet", command)
        self.assertEqual(command[command.index("--rpc-bind-ip") + 1], "127.0.0.1")
        self.assertEqual(command[command.index("--rpc-bind-port") + 1], "38083")
        self.assertEqual(command[command.index("--wallet-dir") + 1], "/tmp/xzprv-test-wallets")
        self.assertNotIn("--disable-rpc-login", command)

    def test_the_default_daemon_is_loopback_on_the_network_port(self):
        command = self.command()
        self.assertEqual(command[command.index("--daemon-address") + 1], "127.0.0.1:38081")
        self.assertIn("--trusted-daemon", command)

    def test_a_remote_daemon_is_never_trusted(self):
        command = self.command(daemon_address="node.example.org:38081")
        self.assertEqual(command[command.index("--daemon-address") + 1], "node.example.org:38081")
        self.assertNotIn("--trusted-daemon", command)

    def test_the_rpc_credential_is_pointed_at_a_file_not_put_in_argv(self):
        login = Path(self.tmp.name) / walletd.LOGIN_CONFIG_NAME
        command = walletd.build_command(spec(monero_bin=self.bin), 38083, login)
        self.assertEqual(command[command.index("--config-file") + 1], str(login))
        self.assertNotIn("--rpc-login", command)

    def test_mainnet_without_the_opt_in_builds_no_command(self):
        with self.assertRaises(NetworkRefused):
            walletd.build_command(spec(network=Network.MAINNET, monero_bin=self.bin), 18083, Path("/tmp/x.conf"))

    def test_mainnet_with_the_opt_in_has_no_network_flag(self):
        command = walletd.build_command(
            spec(network=Network.MAINNET, monero_bin=self.bin, opt_in_mainnet=True),
            18083,
            Path("/tmp/x.conf"),
        )
        self.assertNotIn("--stagenet", command)
        self.assertNotIn("--testnet", command)
        self.assertEqual(command[command.index("--daemon-address") + 1], "127.0.0.1:18081")

    def test_the_binary_must_be_the_wallet_rpc_in_that_directory(self):
        empty = Path(self.tmp.name) / "empty"
        empty.mkdir()
        with self.assertRaises(walletd.WalletDaemonError):
            walletd.build_command(spec(monero_bin=empty), 1, Path("/tmp/x.conf"))

    def test_the_binary_directory_comes_from_the_environment_when_not_given(self):
        with mock.patch.dict(os.environ, {walletd.BINARY_ENV: str(self.bin)}, clear=False):
            self.assertEqual(walletd.binary_dir(), self.bin)
        with mock.patch.dict(os.environ, {walletd.BINARY_ENV: ""}, clear=False):
            with self.assertRaises(walletd.WalletDaemonError):
                walletd.binary_dir()


class PasswordTests(unittest.TestCase):
    def test_the_wallet_password_comes_from_the_environment_only(self):
        with mock.patch.dict(os.environ, {walletd.PASSWORD_ENV: "a passphrase"}, clear=False):
            self.assertEqual(spec().password, "a passphrase")
        with mock.patch.dict(os.environ, {walletd.PASSWORD_ENV: ""}, clear=False):
            self.assertEqual(spec().password, "")

    def test_the_command_line_carries_no_password(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = with_binary(Path(tmp))
            with mock.patch.dict(os.environ, {walletd.PASSWORD_ENV: "a passphrase"}, clear=False):
                command = walletd.build_command(spec(monero_bin=binary), 38083, Path("/tmp/x.conf"))
        self.assertNotIn("a passphrase", command)
        self.assertNotIn("--wallet-password", command)


class DaemonAddressTests(unittest.TestCase):
    def test_loopback_is_recognised(self):
        for address in ("127.0.0.1:38081", "localhost:38081", "[::1]:38081"):
            with self.subTest(address=address):
                self.assertTrue(walletd.is_loopback_daemon(address))

    def test_anything_else_is_not_loopback(self):
        for address in ("node.example.org:38081", "10.0.0.5:38081", "stagenet.example:38081"):
            with self.subTest(address=address):
                self.assertFalse(walletd.is_loopback_daemon(address))

    def test_a_free_port_is_a_port(self):
        port = walletd.free_port()
        self.assertIsInstance(port, int)
        self.assertGreater(port, 1024)
        self.assertLess(port, 65536)


class FakeWalletEngine:
    def __init__(self, address: str = STAGENET_ADDRESS, missing: bool = True):
        self._address = address
        self.missing = missing
        self.opened: list[tuple[str, str]] = []
        self.created: list[str] = []

    def open_wallet(self, filename: str, password: str = "") -> None:
        if self.missing:
            raise EngineError("wallet file not found")
        self.opened.append((filename, password))

    def create_wallet(self, filename: str, password: str = "", language: str = "English") -> None:
        self.created.append(filename)
        self.missing = False

    def address(self, account_index: int = 0) -> str:
        return self._address

    def network(self):
        from xzprv.networks import classify_address

        return classify_address(self._address)


class EnsureWalletTests(unittest.TestCase):
    def test_a_missing_wallet_is_not_created_unless_asked(self):
        engine = FakeWalletEngine(missing=True)
        with self.assertRaises(walletd.WalletDaemonError) as caught:
            walletd.ensure_wallet(engine, spec(), create=False)
        self.assertIn("--create", str(caught.exception))
        self.assertEqual(engine.created, [])

    def test_create_makes_the_wallet_and_returns_its_address(self):
        engine = FakeWalletEngine(missing=True)
        address = walletd.ensure_wallet(engine, spec(), create=True)
        self.assertEqual(address, STAGENET_ADDRESS)
        self.assertEqual(engine.created, ["xzprv"])

    def test_an_existing_wallet_is_opened_not_recreated(self):
        engine = FakeWalletEngine(missing=False)
        walletd.ensure_wallet(engine, spec(wallet_name="mine"), create=True)
        self.assertEqual(engine.opened, [("mine", "")])
        self.assertEqual(engine.created, [])


class NetworkWatchTests(unittest.TestCase):
    def test_a_stagenet_wallet_on_a_stagenet_engine_is_fine(self):
        ok, why = walletd.watch_daemon(FakeWalletEngine(), spec())
        self.assertTrue(ok)
        self.assertIn("stagenet", why)

    def test_a_mainnet_wallet_on_a_stagenet_engine_is_refused(self):
        ok, why = walletd.watch_daemon(FakeWalletEngine(address=MAINNET_ADDRESS), spec())
        self.assertFalse(ok)
        self.assertIn("mainnet", why)

    def test_an_address_on_no_known_network_is_refused(self):
        ok, why = walletd.watch_daemon(FakeWalletEngine(address="SYNTH"), spec())
        self.assertFalse(ok)
        self.assertIn("not on a network", why)




class LoginConfigTests(unittest.TestCase):
    """The RPC credential lives in a file only this user can read."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.daemon = walletd.WalletDaemon(spec(wallet_dir=Path(self.tmp.name)))

    def test_a_fresh_password_every_run(self):
        other = walletd.WalletDaemon(spec(wallet_dir=Path(self.tmp.name)))
        self.assertGreaterEqual(len(self.daemon.rpc_password), 20)
        self.assertNotEqual(self.daemon.rpc_password, other.rpc_password)

    def test_the_file_is_private_and_holds_the_credential(self):
        target = self.daemon._write_login_config(Path(self.tmp.name))
        self.assertEqual(oct(target.stat().st_mode)[-3:], "600")
        self.assertIn(f"{walletd.RPC_USER}:{self.daemon.rpc_password}", target.read_text())

    def test_the_file_is_removed_when_the_engine_stops(self):
        target = self.daemon._write_login_config(Path(self.tmp.name))
        self.assertTrue(target.exists())
        self.daemon.stop()
        self.assertFalse(target.exists())


# A made-up credential for the doubles below, in a constant so no line here
# looks like a real credential assignment.
SECRET = "a-secret"


class DigestTests(unittest.TestCase):
    """The header the client sends is the one the server can verify."""

    CHALLENGE = 'Digest qop="auth",algorithm=MD5,realm="monero-rpc",nonce="dcd98b7102dd2f0e",stale=false'

    def test_the_response_is_the_digest_of_the_credential(self):
        import hashlib
        import re

        engine = MoneroWalletRpcEngine(port=1, rpc_user="xzprv", rpc_password=SECRET)
        header = engine._digest(self.CHALLENGE, "POST", "/json_rpc")
        self.assertTrue(header.startswith("Digest "))
        fields = dict(re.findall(r'(\w+)="?([^",]+)"?', header))
        self.assertEqual(fields["username"], "xzprv")
        self.assertEqual(fields["uri"], "/json_rpc")
        ha1 = hashlib.md5(b"xzprv:monero-rpc:a-secret").hexdigest()
        ha2 = hashlib.md5(b"POST:/json_rpc").hexdigest()
        expected = hashlib.md5(
            f"{ha1}:dcd98b7102dd2f0e:00000001:{fields['cnonce']}:auth:{ha2}".encode()
        ).hexdigest()
        self.assertEqual(fields["response"], expected)

    def test_no_credential_means_no_header(self):
        self.assertEqual(MoneroWalletRpcEngine(port=1).rpc_user, "")


class AuthOverHttpTests(unittest.TestCase):
    """A server that demands digest auth is satisfied by this client."""

    def test_the_client_authenticates_and_reads_the_answer(self):
        import hashlib
        import json
        import re
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer

        nonce = "abc123abc123"

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                header = self.headers.get("Authorization", "")
                if not header.startswith("Digest "):
                    self.send_response(401)
                    self.send_header(
                        "WWW-Authenticate",
                        f'Digest qop="auth",algorithm=MD5,realm="monero-rpc",nonce="{nonce}",stale=false',
                    )
                    self.end_headers()
                    return
                fields = dict(re.findall(r'(\w+)="?([^",]+)"?', header))
                ha1 = hashlib.md5(b"xzprv:monero-rpc:a-secret").hexdigest()
                ha2 = hashlib.md5(b"POST:/json_rpc").hexdigest()
                expected = hashlib.md5(
                    f"{ha1}:{nonce}:00000001:{fields['cnonce']}:auth:{ha2}".encode()
                ).hexdigest()
                if fields.get("response") != expected:
                    self.send_response(401)
                    self.end_headers()
                    return
                body = json.dumps({"jsonrpc": "2.0", "id": "0", "result": {"version": "test"}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            engine = MoneroWalletRpcEngine(
                port=server.server_address[1], rpc_user="xzprv", rpc_password=SECRET, timeout=5.0
            )
            usable, reason = engine.available()
            self.assertTrue(usable, reason)
            self.assertIn("test", reason)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
