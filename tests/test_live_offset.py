# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Opt-in live check: the CLI's seed offset derives what the engine derives.

Skipped unless ``XZPRV_MONERO_BIN`` points at a directory holding the official
``monerod`` and ``monero-wallet-rpc`` binaries. The check starts its own
peerless stagenet chain, makes a wallet, and then restores the same seed three
ways: through the adapter with an offset, through the CLI with the same offset,
and through the adapter without one.

The point is the first pair: the command line must reach the same wallet the
engine does. The third is the contrast, and it must be a different wallet, or
the offset would not matter.
"""

import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from xzprv import seed
from xzprv.engines.xmr_rpc import MoneroWalletRpcEngine
from xzprv.live.xmr_testnet import LocalMoneroChain, _rpc
from xzprv.networks import Network

MONERO_BIN = os.environ.get("XZPRV_MONERO_BIN", "")
OFFSET = "live offset passphrase"
PASS = "a long enough password"


@unittest.skipUnless(MONERO_BIN, "set XZPRV_MONERO_BIN to run the live seed offset check")
class LiveSeedOffsetTests(unittest.TestCase):
    report = None

    @classmethod
    def setUpClass(cls):
        cls.report = cls.run_check()

    @classmethod
    def run_check(cls) -> dict:
        with LocalMoneroChain(MONERO_BIN, network="stagenet") as chain:
            chain.create_wallet("source")
            mnemonic = str(_rpc(chain.wallet_port, "query_key", {"key_type": "mnemonic"})["key"])
            _rpc(chain.wallet_port, "close_wallet", {})
            engine = MoneroWalletRpcEngine(port=chain.wallet_port)
            with_offset = seed.restore_wallet(
                engine,
                wallet_name="with-offset",
                seed=mnemonic,
                restore_height=1,
                password=PASS,
                network=Network.STAGENET,
                seed_offset=OFFSET,
            )
            _rpc(chain.wallet_port, "close_wallet", {})
            without = seed.restore_wallet(
                engine,
                wallet_name="without-offset",
                seed=mnemonic,
                restore_height=1,
                password=PASS,
                network=Network.STAGENET,
            )
            _rpc(chain.wallet_port, "close_wallet", {})
            engine.close()

            with TemporaryDirectory() as folder:
                proc = subprocess.run(
                    [
                        sys.executable, "-m", "xzprv", "restore",
                        "--network", "stagenet",
                        "--monero-bin", MONERO_BIN,
                        "--wallet-dir", folder,
                        "--wallet", "cli-with-offset",
                        "--daemon-address", f"127.0.0.1:{chain.daemon_port}",
                        "--seed-stdin",
                        "--height", "1",
                        "--no-password",
                        "--seed-offset", OFFSET,
                    ],
                    input=mnemonic,
                    capture_output=True,
                    text=True,
                    timeout=300,
                )
                match = re.search(r"^\s*address (\S+)$", proc.stdout, re.M)
                cli_address = match.group(1) if match else None
            return {
                "adapter_with_offset": with_offset["address"],
                "adapter_without_offset": without["address"],
                "cli_with_offset": cli_address,
                "cli_exit": proc.returncode,
                "cli_output": proc.stdout,
            }

    def test_the_cli_with_the_offset_reaches_the_engine_wallet(self):
        self.assertIsNotNone(self.report["cli_with_offset"], self.report["cli_output"])
        self.assertEqual(self.report["cli_with_offset"], self.report["adapter_with_offset"])

    def test_the_offset_changes_the_wallet(self):
        self.assertNotEqual(self.report["adapter_with_offset"], self.report["adapter_without_offset"])

    def test_the_cli_restore_succeeded(self):
        self.assertEqual(self.report["cli_exit"], 0, self.report["cli_output"][-400:])

    def test_the_cli_said_an_offset_was_applied(self):
        self.assertIn("a seed offset was applied", self.report["cli_output"])

    def test_the_cli_output_does_not_carry_the_offset(self):
        self.assertNotIn(OFFSET, self.report["cli_output"])


if __name__ == "__main__":
    unittest.main()
