# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The node the restore check asks: what it answers, and what it refuses.

Two things are tested here, and they are different claims:

* the adapter asks a node the two questions the checks need and turns every other
  answer into a refusal rather than into an empty one - a block that is not there
  is not a block with no transactions, and a node that reports another network is
  not quietly accepted;
* the twelve checks run unchanged over this adapter, so the live path is the same
  code as the recorded path and not a second implementation of it.

The node here is a fake: an HTTP server on loopback answering recorded JSON-RPC
shapes. Nothing in this file contacts a real daemon, and nothing here is evidence
that a live run happened. ``scripts/restore_claim_live.py`` is that run.
"""

import json
import socket
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from xzprv import backup, restorecheck
from xzprv.backup import claim as claim_module
from xzprv.backup import container as container_module
from xzprv.backup import hybrid
from xzprv.chainfacts import DaemonChain, NodeRefused

try:
    hybrid.libraries()
    _KEY_AGREEMENT_AVAILABLE = True
except backup.BackupUnavailable:  # pragma: no cover - a checkout without the extra
    _KEY_AGREEMENT_AVAILABLE = False

HAVE_LIBRARIES = _KEY_AGREEMENT_AVAILABLE
NEEDS_EXTRA = "needs the backup extra: python3 -m pip install 'xzprv[backup]'"

TX1 = "1" * 64
TX2 = "2" * 64
TX3 = "3" * 64
ANCHOR_HASH = "a" * 64
BLOCK60 = "b" * 64
BLOCK70 = "c" * 64
LIE = "d" * 64

WALLET_BYTES = b'{"format":"xzprv-wallet-export","version":1,"address":"SYNTH-WALLET-0001"}'


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


class Node:
    """A fake monerod: recorded answers, and a count of what was asked."""

    def __init__(self, *, nettype="testnet", blocks=None, header_height_offset=0, break_json=False):
        self.nettype = nettype
        self.blocks = blocks if blocks is not None else {
            60: {"hash": BLOCK60, "txids": [TX1]},
            70: {"hash": BLOCK70, "txids": [TX2]},
            75: {"hash": ANCHOR_HASH, "txids": [TX3]},
        }
        self.header_height_offset = header_height_offset
        self.break_json = break_json
        self.body: str | None = None
        self.seen: list[str] = []

    def answer(self, method: str, params: dict) -> dict:
        if method == "get_info":
            return {"result": {"nettype": self.nettype, "height": max(self.blocks) + 1,
                               "version": "0.18.5.5-release", "synchronized": True}}
        if method == "get_block_header_by_height":
            height = int(params.get("height", -1))
            if height not in self.blocks:
                return {"error": {"code": -2, "message": "Requested block height is bigger than the chain height."}}
            return {"result": {"block_header": {
                "hash": self.blocks[height]["hash"],
                "height": height + self.header_height_offset,
            }}}
        if method == "get_block":
            height = int(params.get("height", -1))
            if height not in self.blocks:
                return {"error": {"code": -2, "message": "Requested block height is bigger than the chain height."}}
            block = self.blocks[height]
            body = {"tx_hashes": [txid for txid in block["txids"] if txid != block.get("coinbase")]}
            if self.body is not None:
                text = self.body
            elif self.break_json:
                text = "not json at all"
            else:
                text = json.dumps(body)
            result = {"json": text}
            if block.get("coinbase"):
                result["miner_tx_hash"] = block["coinbase"]
            return {"result": result}
        return {"error": {"code": -32601, "message": f"Method not found: {method}"}}


class Handler(BaseHTTPRequestHandler):
    node: Node = None  # set by the test before the server starts

    def do_POST(self):  # noqa: N802 - the name is the framework's
        length = int(self.headers.get("Content-Length", 0) or 0)
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        node = type(self).node
        node.seen.append(str(body.get("method")))
        payload = json.dumps({"jsonrpc": "2.0", "id": "0", **node.answer(str(body.get("method")), body.get("params") or {})})
        encoded = payload.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, *args):  # keep the test output clean
        return


class FakeNode:
    def __init__(self, node: Node):
        self.node = node
        self.port = free_port()
        handler = type("BoundHandler", (Handler,), {"node": node})
        self.server = HTTPServer(("127.0.0.1", self.port), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> str:
        self.thread.start()
        return f"127.0.0.1:{self.port}"

    def __exit__(self, *exc_info) -> None:
        self.server.shutdown()
        self.server.server_close()


class DaemonChainTests(unittest.TestCase):
    def test_the_network_is_the_one_the_node_reports(self):
        with FakeNode(Node()) as address:
            chain = DaemonChain(address)
            self.assertEqual(chain.network, "testnet")

    def test_a_network_this_build_does_not_know_is_refused_with_its_name(self):
        with FakeNode(Node(nettype="moonnet")) as address:
            with self.assertRaises(restorecheck.ChainUnavailable) as raised:
                DaemonChain(address).network
            self.assertIn("moonnet", str(raised.exception))

    def test_a_block_hash_comes_back_for_a_height_the_node_has(self):
        with FakeNode(Node()) as address:
            self.assertEqual(DaemonChain(address).block_hash(75), ANCHOR_HASH)

    def test_a_height_past_the_tip_is_no_block_and_not_a_refusal(self):
        with FakeNode(Node()) as address:
            self.assertIsNone(DaemonChain(address).block_hash(999))

    def test_a_header_for_another_height_is_refused(self):
        with FakeNode(Node(header_height_offset=5)) as address:
            with self.assertRaises(restorecheck.ChainUnavailable) as raised:
                DaemonChain(address).block_hash(75)
            self.assertIn("when asked for 75", str(raised.exception))

    def test_a_block_that_is_not_there_has_no_transactions(self):
        with FakeNode(Node()) as address:
            self.assertEqual(tuple(DaemonChain(address).block_txids(999)), ())

    def test_the_transactions_in_a_block_come_back(self):
        with FakeNode(Node()) as address:
            self.assertEqual(tuple(DaemonChain(address).block_txids(70)), (TX2,))

    def test_a_blocks_coinbase_is_one_of_its_transactions(self):
        # monerod answers the coinbase apart from the other transactions, and a
        # mined receipt is a coinbase output.
        blocks = {70: {"hash": BLOCK70, "txids": [TX2, TX3], "coinbase": TX1}}
        with FakeNode(Node(blocks=blocks)) as address:
            self.assertEqual(tuple(DaemonChain(address).block_txids(70)), (TX1, TX2, TX3))

    def test_a_block_body_that_is_not_json_is_a_refusal(self):
        with FakeNode(Node(break_json=True)) as address:
            with self.assertRaises(restorecheck.ChainUnavailable):
                DaemonChain(address).block_txids(70)

    def test_a_method_the_node_does_not_have_is_a_refusal_not_an_absence(self):
        with FakeNode(Node()) as address:
            with self.assertRaises(restorecheck.ChainUnavailable):
                DaemonChain(address)._call("get_something_else", {})

    def test_a_height_past_the_tip_is_not_cached_as_missing(self):
        # The tip moves: a height with no block now has one later, and an object
        # that remembered the absence would keep saying so.
        node = Node()
        with FakeNode(node) as address:
            chain = DaemonChain(address)
            self.assertIsNone(chain.block_hash(999))
            self.assertEqual(tuple(chain.block_txids(999)), ())
            node.blocks[999] = {"hash": "e" * 64, "txids": [TX3]}
            self.assertEqual(chain.block_hash(999), "e" * 64)
            self.assertEqual(tuple(chain.block_txids(999)), (TX3,))

    def test_a_block_body_that_parses_but_is_not_an_object_is_a_refusal(self):
        node = Node()
        node.body = "null"
        with FakeNode(node) as address:
            with self.assertRaises(restorecheck.ChainUnavailable):
                DaemonChain(address).block_txids(70)

    def test_chain_unavailable_is_still_a_runtime_error(self):
        # It was one before it became an XzprvError, and a caller written against
        # that catches it either way.
        self.assertTrue(issubclass(restorecheck.ChainUnavailable, RuntimeError))

    def test_a_height_is_asked_once(self):
        node = Node()
        with FakeNode(node) as address:
            chain = DaemonChain(address)
            chain.block_hash(75)
            chain.block_hash(75)
            chain.block_txids(75)
            chain.block_txids(75)
            self.assertEqual(node.seen.count("get_block_header_by_height"), 1)
            self.assertEqual(node.seen.count("get_block"), 1)

    def test_a_negative_height_is_refused_before_it_is_asked(self):
        with FakeNode(Node()) as address:
            with self.assertRaises(restorecheck.ChainUnavailable):
                DaemonChain(address).block_hash(-1)

    def test_no_node_answering_is_a_refusal(self):
        address = f"127.0.0.1:{free_port()}"
        with self.assertRaises(restorecheck.ChainUnavailable) as raised:
            DaemonChain(address, timeout=1.0).network
        self.assertIn("no node answered", str(raised.exception))

    def test_a_node_that_is_not_on_this_machine_is_refused_unless_asked_for(self):
        with self.assertRaises(NodeRefused) as raised:
            DaemonChain("10.1.2.3:38081")
        self.assertIn("not a loopback address", str(raised.exception))
        # The opt-in is the caller saying they trust that machine; it does not
        # reach the network here, because nothing is called until a fact is asked.
        self.assertEqual(DaemonChain("10.1.2.3:38081", allow_remote=True).address, "10.1.2.3:38081")

    def test_an_empty_address_is_refused(self):
        with self.assertRaises(NodeRefused):
            DaemonChain("  ")


def a_claim(**overrides) -> claim_module.Claim:
    data = {
        "schema": claim_module.SCHEMA,
        "network": "testnet",
        "software": "xzprv (test)",
        "anchor": {"height": 75, "hash": ANCHOR_HASH},
        "sealed_at": "2026-12-25T18:00:00Z",
        "addresses": [
            {
                "index": 0,
                "address": "A0",
                "outputs": [
                    {"txid": TX1, "index": 0, "height": 60, "amount_piconero": 500,
                     "amount_source": claim_module.AMOUNT_VISIBLE}
                ],
            },
            {
                "index": 1,
                "address": "A1",
                "outputs": [
                    {"txid": TX2, "index": 0, "height": 70, "amount_piconero": 300,
                     "amount_source": claim_module.AMOUNT_WALLET}
                ],
            },
        ],
    }
    data.update(overrides)
    return claim_module.Claim.from_dict(data)


def a_restored(**overrides) -> restorecheck.RestoredWallet:
    data = {
        "network": "testnet",
        "scanned_height": 75,
        "addresses": [
            {"index": 0, "address": "A0", "balance_piconero": 500,
             "outputs": [{"txid": TX1, "index": 0, "height": 60, "amount_piconero": 500}]},
            {"index": 1, "address": "A1", "balance_piconero": 300,
             "outputs": [{"txid": TX2, "index": 0, "height": 70, "amount_piconero": 300}]},
        ],
    }
    data.update(overrides)
    return restorecheck.RestoredWallet.from_dict(data)


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class ChecksOverANodeTests(unittest.TestCase):
    """The twelve checks, unchanged, with a node instead of a record."""

    def setUp(self) -> None:
        self.public_key, self.secret_key = hybrid.kem_generate()

    def sealed(self, claim: claim_module.Claim) -> bytes:
        return container_module.seal(
            claim_module.wrap(WALLET_BYTES, claim), self.public_key, container_module.KIND_BACKUP
        )

    def test_the_twelve_checks_pass_against_a_node_that_agrees(self):
        with FakeNode(Node()) as address:
            report = restorecheck.check_container(
                self.sealed(a_claim()), self.secret_key, a_restored(), DaemonChain(address)
            )
        self.assertEqual(report.status, restorecheck.PASS, report.as_dict())
        self.assertEqual(len(report.checks), len(restorecheck.CHECK_MEANINGS))

    def test_a_node_that_shows_another_hash_at_the_anchor_fails_the_anchor_check(self):
        blocks = {
            60: {"hash": BLOCK60, "txids": [TX1]},
            70: {"hash": BLOCK70, "txids": [TX2]},
            75: {"hash": LIE, "txids": [TX3]},
        }
        with FakeNode(Node(blocks=blocks)) as address:
            report = restorecheck.check_container(
                self.sealed(a_claim()), self.secret_key, a_restored(), DaemonChain(address)
            )
        self.assertEqual(report.status, restorecheck.FAIL)
        self.assertIn("anchor_hash_matches", report.failed)

    def test_a_node_on_another_network_fails_the_network_check(self):
        with FakeNode(Node(nettype="stagenet")) as address:
            report = restorecheck.check_container(
                self.sealed(a_claim()), self.secret_key, a_restored(), DaemonChain(address)
            )
        self.assertEqual(report.status, restorecheck.FAIL)
        self.assertIn("network_agrees", report.failed)

    def test_a_node_that_does_not_have_the_anchor_height_fails_that_check(self):
        blocks = {60: {"hash": BLOCK60, "txids": [TX1]}, 70: {"hash": BLOCK70, "txids": [TX2]}}
        with FakeNode(Node(blocks=blocks)) as address:
            report = restorecheck.check_container(
                self.sealed(a_claim()), self.secret_key, a_restored(), DaemonChain(address)
            )
        self.assertEqual(report.status, restorecheck.FAIL)
        self.assertIn("anchor_block_is_on_chain", report.failed)


if __name__ == "__main__":
    unittest.main()
