# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""What the wallet RPC client must never do, whatever is around it.

Each test here is a path an attacker on the same machine, or a hostile endpoint,
takes today. The test fails while the path is open and passes once it is shut.

1. The client talks to the endpoint it was configured with, and to nothing else.
   Python's default urlopen sends a request for 127.0.0.1 through http_proxy
   when one is set in the environment, which hands the seed and the wallet
   password to whoever set it.
2. A recovery that writes a wallet file must be able to remove that file. The
   adapter writes a throwaway wallet into the engine's wallet directory and can
   only delete it when it knows which directory that is.
"""

import json
import os
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from xzprv.engines.xmr_rpc import MoneroWalletRpcEngine
from xzprv.errors import EngineStateUnknown, EngineUnavailable
from xzprv.fixtures import fixture_from_dict



def _fixture(seed_ref: str = "env:XZPRV_RPC_HARDENING_SEED"):
    return fixture_from_dict(
        {
            "fixture_id": "rpc-hardening",
            "schema_version": 1,
            "synthetic": True,
            "asset": "XMR",
            "unit": "piconero",
            "provenance": {"kind": "synthetic"},
            "wallet": {"scenario": "probe", "seed_ref": seed_ref, "restore_height": 0},
            "expected": {
                "primary_address": "SYNTH-RPC-HARDENING",
                "addresses": ["SYNTH-RPC-HARDENING"],
                "balance": {"total": 1, "spendable": 1, "pending": 0},
                "history": [],
            },
        }
    )


class _Recorder(BaseHTTPRequestHandler):
    """An HTTP endpoint that records what it was sent and answers JSON-RPC."""

    received: list = []

    def do_POST(self):  # noqa: N802 - the name is the framework's
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length).decode("utf-8", errors="replace")
        type(self).received.append(body)
        payload = json.loads(body) if body.strip().startswith("{") else {}
        method = payload.get("method", "")
        self._answer(self._result_for(method))

    def _result_for(self, method: str) -> dict:
        if method == "get_version":
            return {"version": "0.18.5.5"}
        if method == "restore_deterministic_wallet":
            return {"address": "SYNTH-RPC-HARDENING", "info": "restored", "seed": ""}
        if method == "get_height":
            return {"height": 1}
        if method == "get_address":
            return {"address": "SYNTH-RPC-HARDENING", "addresses": []}
        if method == "get_balance":
            return {"balance": 0, "unlocked_balance": 0, "per_subaddress": []}
        if method == "get_transfers":
            return {"in": [], "out": [], "pending": [], "pool": [], "failed": []}
        return {}

    def _answer(self, result: dict) -> None:
        body = json.dumps({"jsonrpc": "2.0", "id": "0", "result": result}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # keep the test output clean
        pass


class _Server:
    def __init__(self, handler):
        self.httpd = HTTPServer(("127.0.0.1", 0), handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc_info):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class ProxyLeakTests(unittest.TestCase):
    """The RPC client must not be redirected by the environment."""

    def setUp(self):
        # urlopen caches the opener it builds, so a test that changes the proxy
        # environment must not leave that opener behind for the next one.
        urllib.request._opener = None

    def tearDown(self):
        urllib.request._opener = None

    def test_a_proxy_in_the_environment_never_sees_the_request(self):
        with _Server(_Recorder) as proxy:
            _Recorder.received = []
            environment = {
                "http_proxy": f"http://127.0.0.1:{proxy.port}",
                "HTTP_PROXY": f"http://127.0.0.1:{proxy.port}",
            }
            # Nothing listens on port 1: a client that honours the proxy answers
            # through it, and one that does not fails to connect.
            with mock.patch.dict(os.environ, environment):
                usable, _reason = MoneroWalletRpcEngine(port=1, timeout=1.0).available()
            self.assertEqual(
                _Recorder.received,
                [],
                "the wallet RPC client sent a request to the proxy named in the environment",
            )
            self.assertFalse(usable)


class ThrowawayWalletTests(unittest.TestCase):
    """A recovery must not leave the wallet it restored behind."""

    def test_recovery_refuses_when_it_cannot_delete_the_wallet_it_restores(self):
        with _Server(_Recorder) as server:
            _Recorder.received = []
            engine = MoneroWalletRpcEngine(port=server.port, timeout=2.0)
            with mock.patch.dict(os.environ, {"XZPRV_RPC_HARDENING_SEED": "probe seed"}):
                with self.assertRaises(EngineUnavailable) as caught:
                    engine.recover(_fixture())
            self.assertIn("wallet", str(caught.exception).lower())
            methods = [json.loads(body).get("method") for body in _Recorder.received]
            self.assertNotIn(
                "restore_deterministic_wallet",
                methods,
                "the adapter restored a wallet it had no way to delete",
            )

    def test_recovery_removes_the_wallet_file_it_created(self):
        class _WritingRecorder(_Recorder):
            wallet_dir: Path | None = None

            def _result_for(self, method: str) -> dict:
                return super()._result_for(method)

            def do_POST(self):  # noqa: N802 - the name is the framework's
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length).decode("utf-8", errors="replace")
                type(self).received.append(body)
                payload = json.loads(body)
                if payload.get("method") == "restore_deterministic_wallet" and self.wallet_dir:
                    # This is what monero-wallet-rpc does with the filename it is
                    # given: it writes the wallet into its own --wallet-dir.
                    name = payload["params"]["filename"]
                    (self.wallet_dir / name).write_text("keys")
                    (self.wallet_dir / (name + ".keys")).write_text("keys")
                self._answer(self._result_for(payload.get("method", "")))

        with TemporaryDirectory() as raw:
            wallet_dir = Path(raw)
            _WritingRecorder.wallet_dir = wallet_dir
            try:
                with _Server(_WritingRecorder) as server:
                    engine = MoneroWalletRpcEngine(
                        port=server.port, wallet_dir=wallet_dir, timeout=2.0
                    )
                    with mock.patch.dict(os.environ, {"XZPRV_RPC_HARDENING_SEED": "probe seed"}):
                        engine.recover(_fixture())
            finally:
                _WritingRecorder.wallet_dir = None
            left = sorted(path.name for path in wallet_dir.iterdir())
            self.assertEqual(left, [], f"a restored wallet file survived the recovery: {left}")


class _DropsTheFirstReply(_Recorder):
    """An endpoint that swallows one request of a chosen method and answers the next."""

    method_to_drop = "transfer"
    dropped = 0

    def do_POST(self):  # noqa: N802 - the name is the framework's
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length).decode("utf-8", errors="replace")
        type(self).received.append(body)
        payload = json.loads(body) if body.strip().startswith("{") else {}
        method = payload.get("method", "")
        if method == type(self).method_to_drop and type(self).dropped == 0:
            type(self).dropped = 1
            # No status line and no body: the connection closes under the client,
            # which is what a dropped reply looks like from its side.
            self.close_connection = True
            return
        self._answer(self._result_for(method))


class NonIdempotentRetryTests(unittest.TestCase):
    """A call that moves money is never repeated because its reply was lost.

    A `transfer` reaches monero-wallet-rpc, which builds, signs and relays. If the
    answer is lost on the way back, repeating the call builds and relays a second
    transaction for the same amount, and the person who asked for one payment has
    made two.
    """

    def setUp(self):
        _DropsTheFirstReply.received = []
        _DropsTheFirstReply.dropped = 0

    def test_a_transfer_that_loses_its_reply_is_not_repeated(self):
        _DropsTheFirstReply.method_to_drop = "transfer"
        with _Server(_DropsTheFirstReply) as server:
            engine = MoneroWalletRpcEngine(port=server.port, timeout=2.0)
            with self.assertRaises(EngineStateUnknown) as caught:
                engine.transfer("5" + "A" * 94, 10**12)
        self.assertIn("does not repeat", str(caught.exception))
        methods = [json.loads(body).get("method") for body in _DropsTheFirstReply.received]
        self.assertEqual(
            methods, ["transfer"], "a transfer was sent a second time after its reply was lost"
        )

    def test_a_read_that_loses_its_reply_is_retried(self):
        _DropsTheFirstReply.method_to_drop = "get_height"
        with _Server(_DropsTheFirstReply) as server:
            engine = MoneroWalletRpcEngine(port=server.port, timeout=2.0)
            self.assertEqual(engine.height(), 1)
        methods = [json.loads(body).get("method") for body in _DropsTheFirstReply.received]
        self.assertEqual(methods, ["get_height", "get_height"])




class LiveHarnessRetryTests(unittest.TestCase):
    """The throwaway-chain harness retries reads, and never a transfer.

    Same rule as the real client: a call whose answer was lost may already have
    happened, and repeating a transfer is a second payment.
    """

    class Boom(Exception):
        pass

    def _calls(self, method):
        from xzprv.live import local_chain, xmr_ringct

        attempts = []

        def fake_urlopen(request, timeout=None):
            attempts.append(1)
            raise ConnectionResetError("the connection died")

        # The sending and the retry sleep are the shared seam's; the policy that
        # decides how many attempts a method gets is this harness's own.
        with mock.patch.object(local_chain.urllib.request, "urlopen", fake_urlopen), \
                mock.patch.object(local_chain.time, "sleep", lambda _seconds: None):
            with self.assertRaises(xmr_ringct.RingCtHarnessError):
                xmr_ringct._rpc(1, method, {})
        return len(attempts)

    def test_a_read_only_call_is_retried(self):
        self.assertEqual(self._calls("get_height"), 3)

    def test_a_transfer_is_sent_once_and_reported_as_unknown(self):
        self.assertEqual(self._calls("transfer"), 1)

    def test_sweep_all_is_sent_once(self):
        self.assertEqual(self._calls("sweep_all"), 1)

    def test_a_lost_transfer_says_the_outcome_is_not_known(self):
        from xzprv.live import local_chain, xmr_ringct

        def fake_urlopen(request, timeout=None):
            raise ConnectionResetError("the connection died")

        with mock.patch.object(local_chain.urllib.request, "urlopen", fake_urlopen):
            with self.assertRaises(xmr_ringct.RingCtHarnessError) as caught:
                xmr_ringct._rpc(1, "transfer", {})
        self.assertIn("not known", str(caught.exception))
        self.assertIn("not repeated", str(caught.exception))


class LiveTestnetNoRetryTests(unittest.TestCase):
    """The other harness sends every call once, and reports the failure it got.

    Same rule as above, reached from the other side: xmr_testnet does not sort
    reads from writes at all, it never repeats a call, and it does not rewrap
    the failure either. Sharing the seam must not smooth that difference away,
    so it is pinned here: a call that fails is one call, and the failure is the
    one the socket raised.
    """

    def _calls(self, method):
        from xzprv.live import local_chain, xmr_testnet

        attempts = []

        def fake_urlopen(request, timeout=None):
            attempts.append(1)
            raise ConnectionResetError("the connection died")

        with mock.patch.object(local_chain.urllib.request, "urlopen", fake_urlopen), \
                mock.patch.object(local_chain.time, "sleep", lambda _seconds: None):
            with self.assertRaises(ConnectionResetError):
                xmr_testnet._rpc(1, method, {})
        return len(attempts)

    def test_a_read_is_sent_once(self):
        self.assertEqual(self._calls("get_height"), 1)

    def test_a_transfer_is_sent_once(self):
        self.assertEqual(self._calls("transfer"), 1)


if __name__ == "__main__":
    unittest.main()
