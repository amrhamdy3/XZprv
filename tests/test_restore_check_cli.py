# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The command line for the restore check, over a record and over a node.

Two paths, one command: ``--chain`` reads a written-down record, ``--chain-daemon``
asks a node. The tests here hold that both reach the same twelve checks, that a
node on another machine is refused unless the caller asks for it, and that a
failing check comes back as a non-zero exit rather than as a printed report
nobody notices.
"""

import json
import socket
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from xzprv import backup
from xzprv.backup import claim as claim_module
from xzprv.backup import cli as backup_cli
from xzprv.backup import container as container_module
from xzprv.backup import hybrid
from xzprv.backup import keys as key_file

from tests.test_chainfacts import FakeNode, Node, WALLET_BYTES, a_claim

try:
    hybrid.libraries()
    _KEY_AGREEMENT_AVAILABLE = True
except backup.BackupUnavailable:  # pragma: no cover - a checkout without the extra
    _KEY_AGREEMENT_AVAILABLE = False

HAVE_LIBRARIES = _KEY_AGREEMENT_AVAILABLE
NEEDS_EXTRA = "needs the backup extra: python3 -m pip install 'xzprv[backup]'"

RESTORED = {
    "network": "testnet",
    "scanned_height": 75,
    "addresses": [
        {"index": 0, "address": "A0", "balance_piconero": 500,
         "outputs": [{"txid": "1" * 64, "index": 0, "height": 60, "amount_piconero": 500}]},
        {"index": 1, "address": "A1", "balance_piconero": 300,
         "outputs": [{"txid": "2" * 64, "index": 0, "height": 70, "amount_piconero": 300}]},
    ],
}

RECORD = {
    "network": "testnet",
    "blocks": {
        "60": {"hash": "b" * 64, "txids": ["1" * 64]},
        "70": {"hash": "c" * 64, "txids": ["2" * 64]},
        "75": {"hash": "a" * 64, "txids": ["3" * 64]},
    },
}


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class RestoreCheckCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        public_key, secret_key = hybrid.kem_generate()
        key_file_path = self.root / "backup.key"
        key_file_path.write_bytes(key_file.encode_secret_key(secret_key))
        self.key = key_file_path
        self.container = self.root / "wallet.xzprv"
        self.container.write_bytes(
            container_module.seal(
                claim_module.wrap(WALLET_BYTES, a_claim()), public_key, container_module.KIND_BACKUP
            )
        )
        self.restored = self.root / "restored.json"
        self.restored.write_text(json.dumps(RESTORED), encoding="utf-8")
        self.record = self.root / "chain.json"
        self.record.write_text(json.dumps(RECORD), encoding="utf-8")

    def tearDown(self) -> None:
        self.directory.cleanup()

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = backup_cli.main(list(args))
            except SystemExit as exc:  # argparse refuses on its own terms
                code = int(exc.code or 0)
        return code, out.getvalue(), err.getvalue()

    def base_args(self) -> list[str]:
        return [
            "restore-check",
            "--container", str(self.container),
            "--key", str(self.key),
            "--restored", str(self.restored),
        ]

    def test_a_record_that_agrees_passes_and_exits_zero(self):
        code, out, _ = self.run_cli(*self.base_args(), "--chain", str(self.record))
        self.assertEqual(code, 0)
        self.assertIn("restore check: pass", out)
        self.assertIn("anchor_hash_matches", out)

    def test_a_node_that_agrees_passes_and_exits_zero(self):
        with FakeNode(Node()) as address:
            code, out, _ = self.run_cli(*self.base_args(), "--chain-daemon", address)
        self.assertEqual(code, 0)
        self.assertIn("restore check: pass", out)
        self.assertIn(f"chain: {address}", out)

    def test_a_node_that_disagrees_exits_non_zero(self):
        blocks = {
            60: {"hash": "b" * 64, "txids": ["1" * 64]},
            70: {"hash": "c" * 64, "txids": ["2" * 64]},
            75: {"hash": "d" * 64, "txids": ["3" * 64]},
        }
        with FakeNode(Node(blocks=blocks)) as address:
            code, out, _ = self.run_cli(*self.base_args(), "--chain-daemon", address)
        self.assertEqual(code, 1)
        self.assertIn("restore check: fail", out)
        self.assertIn("anchor_hash_matches", out)

    def test_a_node_on_another_machine_is_refused_without_the_opt_in(self):
        code, _, err = self.run_cli(*self.base_args(), "--chain-daemon", "10.1.2.3:38081")
        self.assertEqual(code, 1)
        self.assertIn("not a loopback address", err)

    def test_a_node_that_does_not_answer_is_a_refusal_not_a_traceback(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            dead = probe.getsockname()[1]
        code, _, err = self.run_cli(*self.base_args(), "--chain-daemon", f"127.0.0.1:{dead}")
        self.assertEqual(code, 1)
        self.assertIn("refused:", err)
        self.assertIn("no node answered", err)

    def test_one_chain_or_the_other_is_required(self):
        code, _, err = self.run_cli(*self.base_args())
        self.assertEqual(code, 2)
        self.assertIn("--chain", err)

    def test_both_chains_at_once_are_refused(self):
        code, _, err = self.run_cli(
            *self.base_args(), "--chain", str(self.record), "--chain-daemon", "127.0.0.1:38081"
        )
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
