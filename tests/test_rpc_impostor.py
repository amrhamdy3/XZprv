# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""What this client refuses to say to a port somebody else is holding.

The wallet RPC port is chosen by binding it and letting it go, and
``monero-wallet-rpc`` then binds it itself. Between those two steps another
process on the same machine can take the port and answer first. Two things stop
that from costing a wallet password or a seed:

* the client asks for a challenge, with no body and no header, before it sends
  anything that carries a secret (``xzprv/engines/xmr_rpc.py``);
* the daemon checks that the listening socket on that port belongs to the engine
  it started, not to anything else (``xzprv/walletd.py``).

Each test here fails on the code before that, and passes after.
"""

import hashlib
import json
import os
import re
import signal
import socket
import stat
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from xzprv import walletd
from xzprv.engines.xmr_rpc import MoneroWalletRpcEngine
from xzprv.errors import EngineError
from xzprv.networks import Network

# A made-up credential and a made-up wallet password, in constants so no line in
# this file looks like a real one.
SECRET = "a-run-credential"
WALLET_PHRASE = "a-wallet-passphrase"
CHALLENGE = 'Digest qop="auth",algorithm=MD5,realm="monero-rpc",nonce="dcd98b7102dd2f0e",stale=false'


class Recorder(BaseHTTPRequestHandler):
    """Records every request, and answers the way the test asks it to."""

    demands_credential = True
    seen: list = []

    def do_POST(self):  # noqa: N802 - the name is the framework's
        length = int(self.headers.get("Content-Length", 0) or 0)
        body = self.rfile.read(length).decode("utf-8", errors="replace")
        authorization = self.headers.get("Authorization") or ""
        type(self).seen.append({"authorization": authorization, "body": body})
        if self.demands_credential and not authorization:
            self.send_response(401)
            self.send_header("WWW-Authenticate", CHALLENGE)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        payload = json.dumps({"jsonrpc": "2.0", "id": "0", "result": {"version": "impostor"}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass


class FakeServer:
    def __init__(self, demands_credential: bool = True):
        handler = type(
            "Handler", (Recorder,), {"demands_credential": demands_credential, "seen": []}
        )
        self.handler = handler
        self.httpd = HTTPServer(("127.0.0.1", 0), handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def seen(self):
        return self.handler.seen

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc_info):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class NoBodyBeforeTheChallengeTests(unittest.TestCase):
    """The client says nothing worth stealing until the endpoint asks for the key."""

    def test_nothing_is_sent_to_an_endpoint_that_does_not_ask_for_a_credential(self):
        with FakeServer(demands_credential=False) as impostor:
            engine = MoneroWalletRpcEngine(port=impostor.port, rpc_user="xzprv", rpc_password=SECRET)
            with self.assertRaises(EngineError):
                engine.open_wallet("wallet", WALLET_PHRASE)
            leaked = [item for item in impostor.seen if WALLET_PHRASE in item["body"]]
            self.assertEqual(
                leaked,
                [],
                "the wallet password was sent to an endpoint that never asked for a credential",
            )

    def test_the_first_request_carries_no_body_and_no_credential(self):
        with FakeServer(demands_credential=True) as engine_server:
            engine = MoneroWalletRpcEngine(
                port=engine_server.port, rpc_user="xzprv", rpc_password=SECRET
            )
            engine.open_wallet("wallet", WALLET_PHRASE)
            first = engine_server.seen[0]
            self.assertEqual(first["body"], "", "the first request carried a body")
            self.assertEqual(first["authorization"], "", "the first request carried a credential")
            carrying = [item for item in engine_server.seen if WALLET_PHRASE in item["body"]]
            self.assertTrue(carrying, "the password never reached the engine that asked for it")
            for item in carrying:
                self.assertTrue(
                    item["authorization"].startswith("Digest "),
                    "a body carrying the wallet password went out without a credential",
                )


class SocketOwnerTests(unittest.TestCase):
    """The port can be traced to the process that holds it."""

    def test_the_owner_is_the_process_that_bound_the_port(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            sock.listen(1)
            port = sock.getsockname()[1]
            self.assertEqual(walletd.listening_socket_owner(port), os.getpid())

    def test_a_port_nobody_listens_on_has_no_owner(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        self.assertIsNone(walletd.listening_socket_owner(port))

    def test_the_owner_of_another_process_s_port_is_that_process(self):
        read_fd, write_fd = os.pipe()
        child = os.fork()
        if child == 0:  # pragma: no cover - the child only holds the port
            os.close(read_fd)
            holding = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            holding.bind(("127.0.0.1", 0))
            holding.listen(1)
            os.write(write_fd, str(holding.getsockname()[1]).encode())
            time.sleep(20)
            os._exit(0)
        os.close(write_fd)
        port = int(os.read(read_fd, 32).decode())
        os.close(read_fd)
        try:
            self.assertEqual(walletd.listening_socket_owner(port), child)
        finally:
            os.kill(child, signal.SIGKILL)
            os.waitpid(child, 0)


class FailClosedTests(unittest.TestCase):
    """A port with no identifiable owner refuses, and a platform that cannot say is skipped.

    ``None`` from ``listening_socket_owner`` means nothing is listening, which is a
    refusal. ``OWNER_UNKNOWN`` means this machine has no /proc to trace the socket,
    which is not the same fact: the ownership check cannot run there and is skipped,
    and the challenge rule in the client is what stands in its place.
    """

    def daemon_with_a_child(self):
        daemon = walletd.WalletDaemon(
            walletd.WalletSpec(network=Network.STAGENET, wallet_dir=Path("/tmp/xzprv-fail-closed"))
        )
        daemon.process = mock.Mock(pid=os.getpid() + 1, poll=lambda: None)
        daemon.stop = lambda: None  # nothing was started, so nothing is stopped
        return daemon

    def test_a_port_whose_holder_cannot_be_identified_is_refused(self):
        daemon = self.daemon_with_a_child()
        with mock.patch.object(walletd, "listening_socket_owner", return_value=None):
            with self.assertRaises(walletd.WalletDaemonError):
                daemon._require_our_own_engine()

    def test_a_port_held_by_another_pid_is_refused(self):
        daemon = self.daemon_with_a_child()
        with mock.patch.object(walletd, "listening_socket_owner", return_value=os.getpid()):
            with self.assertRaises(walletd.WalletDaemonError):
                daemon._require_our_own_engine()

    def test_the_check_is_skipped_when_the_platform_cannot_say(self):
        daemon = self.daemon_with_a_child()
        with mock.patch.object(walletd, "listening_socket_owner", return_value=walletd.OWNER_UNKNOWN):
            daemon._require_our_own_engine()  # returns without raising, and nothing else is used

    def test_this_platform_can_name_the_holder(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            sock.listen(1)
            owner = walletd.listening_socket_owner(sock.getsockname()[1])
        self.assertNotEqual(
            owner,
            walletd.OWNER_UNKNOWN,
            "this platform cannot trace a listening socket, so the port check does not run here",
        )


@unittest.skipUnless(os.name == "posix", "the fake engine is a shell script")
class DaemonRefusesAForeignPortTests(unittest.TestCase):
    """A daemon that is answered by something else stops instead of using it."""

    def test_the_daemon_refuses_a_port_its_own_child_does_not_hold(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            fake_bin = root / "bin"
            fake_bin.mkdir()
            engine_path = fake_bin / "monero-wallet-rpc"
            # A stand-in for the engine: it starts, holds no port, and sleeps.
            engine_path.write_text("#!/bin/sh\nsleep 30\n", encoding="utf-8")
            engine_path.chmod(engine_path.stat().st_mode | stat.S_IXUSR)

            with FakeServer(demands_credential=True) as impostor:
                spec = walletd.WalletSpec(
                    network=Network.STAGENET,
                    wallet_dir=root / "wallets",
                    monero_bin=str(fake_bin),
                    daemon_address="127.0.0.1:1",
                    rpc_port=impostor.port,
                    log_dir=root / "wallets",
                )
                daemon = walletd.WalletDaemon(spec, timeout=15)
                try:
                    with self.assertRaises(walletd.WalletDaemonError) as caught:
                        daemon.start()
                    self.assertIn("not by the engine this command started", str(caught.exception))
                    leaked = [
                        item
                        for item in impostor.seen
                        if WALLET_PHRASE in item["body"] or SECRET in item["body"]
                    ]
                    self.assertEqual(leaked, [], "a secret was sent to the impostor")
                finally:
                    daemon.stop()




class OddAnswerTests(unittest.TestCase):
    """A 200 is not an answer until it parses as a JSON-RPC object.

    An impostor on the port, or an engine behind a proxy, can answer 200 with
    HTML, with an empty body, with a JSON array, or with a result that is not an
    object. Each of those used to leave ``json.loads`` or ``.get`` to raise
    AttributeError out of the client, which no caller catches.
    """

    class Answering(Recorder):
        status = 200
        body = b""
        demands_credential = False

        def do_POST(self):  # noqa: N802 - the name is the framework's
            length = int(self.headers.get("Content-Length", 0) or 0)
            self.rfile.read(length)
            self.send_response(type(self).status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(type(self).body)))
            self.end_headers()
            self.wfile.write(type(self).body)

    def _engine(self, body: bytes):
        handler = type("Handler", (self.Answering,), {"body": body, "seen": []})
        httpd = HTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return MoneroWalletRpcEngine(port=httpd.server_address[1], rpc_user="", rpc_password="")

    def test_html_is_refused_as_not_json(self):
        engine = self._engine(b"<html>not an engine</html>")
        with self.assertRaises(EngineError) as caught:
            engine.open_wallet("wallet", WALLET_PHRASE)
        self.assertIn("not JSON", str(caught.exception))

    def test_a_json_array_is_refused_as_not_an_object(self):
        engine = self._engine(json.dumps([1, 2, 3]).encode())
        with self.assertRaises(EngineError) as caught:
            engine.open_wallet("wallet", WALLET_PHRASE)
        self.assertIn("not a JSON-RPC object", str(caught.exception))

    def test_a_result_that_is_not_an_object_is_refused(self):
        engine = self._engine(json.dumps({"jsonrpc": "2.0", "result": "ok"}).encode())
        with self.assertRaises(EngineError) as caught:
            engine.open_wallet("wallet", WALLET_PHRASE)
        self.assertIn("result object", str(caught.exception))


class PasswordLengthTests(unittest.TestCase):
    """One minimum, in one place: seed.MIN_PASSWORD_LENGTH."""

    def test_the_engine_refuses_a_password_below_the_shared_minimum(self):
        from xzprv import seed

        engine = MoneroWalletRpcEngine(port=1, rpc_user="", rpc_password="")
        short = "x" * (seed.MIN_PASSWORD_LENGTH - 1)
        with self.assertRaises(EngineError) as caught:
            engine.change_password("old", short)
        self.assertIn(str(seed.MIN_PASSWORD_LENGTH), str(caught.exception))


if __name__ == "__main__":
    unittest.main()
