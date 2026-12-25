# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""A birth height must come from a node, and the tool must say so.

The defect these tests hold shut: the wallet RPC answers a height question with
no node behind it, from its hard-fork table. On mainnet that number looks like
the tip, so a wallet would be recorded at a height nothing on the chain supports,
and a later restore would scan from the wrong place.

No Monero binaries are needed here: the refusal happens before the engine is
started, which is the point of doing it first.
"""

import io
import json
import socket
import threading
import unittest
from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.test_seed import FakeSeedEngine
from xzprv import chainstate, cli, seed, walletcli
from xzprv.networks import Network, profile

PASS = "a long enough password"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class FakeNode:
    """A node that answers get_info with whatever it was told to say."""

    def __init__(self, payload: dict):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 - the name is the HTTP verb
                length = int(self.headers.get("Content-Length", "0"))
                self.rfile.read(length)
                body = json.dumps({"jsonrpc": "2.0", "id": "0", "result": outer.payload}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                pass

        self.payload = payload
        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"127.0.0.1:{self.server.server_address[1]}"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_exc):
        self.server.shutdown()
        self.server.server_close()


class ProbeTests(unittest.TestCase):
    def test_a_node_that_answers_gives_a_chain_height(self):
        with FakeNode({"height": 42, "nettype": "mainnet", "synchronized": True}) as node:
            chain = chainstate.probe_chain(node.address, Network.MAINNET)
        self.assertEqual(chain.height, 42)
        self.assertEqual(chain.nettype, "mainnet")
        self.assertIn("read from the node at", chain.source)
        self.assertIn("synchronised", chain.source)

    def test_a_node_still_syncing_says_so(self):
        with FakeNode({"height": 7, "nettype": "mainnet", "synchronized": False}) as node:
            chain = chainstate.probe_chain(node.address, Network.MAINNET)
        self.assertIn("still syncing", chain.source)

    def test_a_node_on_another_network_is_refused(self):
        with FakeNode({"height": 42, "nettype": "stagenet", "synchronized": True}) as node:
            with self.assertRaises(chainstate.NoReachableNode) as caught:
                chainstate.probe_chain(node.address, Network.MAINNET)
        self.assertIn("stagenet", str(caught.exception))

    def test_no_node_at_all_is_refused_with_what_to_do(self):
        address = f"127.0.0.1:{free_port()}"
        with self.assertRaises(chainstate.NoReachableNode) as caught:
            chainstate.probe_chain(address, Network.MAINNET)
        message = str(caught.exception)
        self.assertIn(address, message)
        self.assertIn("no node answered", message)
        self.assertIn("--daemon-address", message)

    def test_a_node_without_a_usable_height_is_refused(self):
        with FakeNode({"nettype": "mainnet"}) as node:
            with self.assertRaises(chainstate.NoReachableNode):
                chainstate.probe_chain(node.address, Network.MAINNET)


class HostileNodeTests(unittest.TestCase):
    """A node is not trusted to answer with the shape a node answers with."""

    def test_a_node_whose_result_is_not_an_object_is_a_refusal(self):
        # A list or a bare string where the result belongs raised AttributeError
        # out of probe_chain, which no caller catches: a traceback instead of a
        # refusal, on the one path that decides a birth height.
        for payload in ([1, 2, 3], "not an object", None):
            with self.subTest(payload=payload), FakeNode(payload) as node:
                with self.assertRaises(chainstate.NoReachableNode) as caught:
                    chainstate.probe_chain(node.address, Network.MAINNET)
                self.assertIn("result object", str(caught.exception))

    def test_a_node_that_does_not_say_which_network_it_is_on_is_refused(self):
        # Without a nettype the height was accepted for whatever network the
        # wallet asked about, which is the confusion this module exists to stop.
        with FakeNode({"height": 42}) as node:
            with self.assertRaises(chainstate.NoReachableNode) as caught:
                chainstate.probe_chain(node.address, Network.MAINNET)
        self.assertIn("did not say which network", str(caught.exception))


class CreationTests(unittest.TestCase):
    def run_new(self, **kwargs):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            result = seed.new_wallet(
                FakeSeedEngine(),
                wallet_name="w",
                network=Network.MAINNET,
                password=PASS,
                confirm=None,
                **kwargs,
            )
        return result, buffer.getvalue()

    def test_a_creation_with_no_node_records_no_birth_height(self):
        result, out = self.run_new(
            birth_height=None,
            birth_height_source="no node answered at 127.0.0.1:18081, so no height was recorded",
        )
        self.assertIsNone(result["birth_height"])
        self.assertIn("no node answered", result["birth_height_source"])
        self.assertIn("birth height: not recorded", out)
        self.assertNotIn("birth height 0", out)

    def test_a_creation_with_a_node_records_the_height_and_its_source(self):
        result, out = self.run_new(
            birth_height=42, birth_height_source="read from the node at 127.0.0.1:18081"
        )
        self.assertEqual(result["birth_height"], 42)
        self.assertIn("read from the node", result["birth_height_source"])
        self.assertIn("birth height 42", out)
        self.assertIn("read from the node at 127.0.0.1:18081", out)

    def test_a_nonsense_birth_height_is_refused_before_the_wallet_is_created(self):
        engine = FakeSeedEngine()
        with self.assertRaises(seed.SeedError):
            seed.new_wallet(
                engine,
                wallet_name="w",
                network=Network.MAINNET,
                password=PASS,
                confirm=None,
                birth_height=-1,
            )
        self.assertEqual(engine.created, [])

    def test_mainnet_creation_with_no_node_stops_before_the_engine(self):
        with TemporaryDirectory() as folder:
            address = f"127.0.0.1:{free_port()}"
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                with self.assertRaises(SystemExit) as caught:
                    cli.main(
                        [
                            "new",
                            "--network", "mainnet",
                            "--accept-mainnet-risk",
                            "--daemon-address", address,
                            "--wallet-dir", folder,
                            "--wallet", "w",
                            "--no-confirm",
                            "--no-password",
                        ]
                    )
            out = buffer.getvalue()
            self.assertEqual(caught.exception.code, 2)
            self.assertIn("refused:", out)
            self.assertIn(address, out)
            self.assertIn("--daemon-address", out)
            self.assertFalse(
                [path for path in Path(folder).iterdir() if path.is_file()],
                "a refusal must leave no wallet file behind",
            )

    def test_stagenet_with_no_node_carries_on_and_records_nothing(self):
        args = type(
            "Args",
            (),
            {
                "wallet_dir": "/tmp",
                "wallet": "w",
                "daemon_address": f"127.0.0.1:{free_port()}",
                "monero_bin": None,
                "accept_mainnet_risk": False,
            },
        )()
        spec = walletcli._spec(args, profile(Network.STAGENET))
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            chain = walletcli._birth_height(spec, profile(Network.STAGENET))
        self.assertIsNone(chain)
        self.assertIn("note:", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
