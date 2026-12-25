# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The flag that puts each harness on its own chain, pinned per harness.

The two local-chain harnesses differ in which network flag the daemon gets and
whether the wallet gets one at all: ``xmr_testnet`` passes ``--{network}`` to
both, ``xmr_ringct`` passes ``--regtest`` to the daemon and nothing to the
wallet, which reads the chain from the daemon instead.

Sharing the process mechanics turned that difference into a hook, so an edit
could move a flag from one process to the other and every offline test would
still pass: the damage would only appear in a live run, or never. These tests
hold the hook itself.
"""

import tempfile
import unittest
from pathlib import Path

from xzprv.live.xmr_ringct import RingCtChain
from xzprv.live.xmr_testnet import LocalMoneroChain


class TestnetNetworkArgsTests(unittest.TestCase):
    """Both processes are told which network they are on, by name."""

    def _chain(self, workdir: str, network: str) -> LocalMoneroChain:
        return LocalMoneroChain(Path(workdir) / "bin", workdir=Path(workdir) / "run", network=network)

    def test_the_daemon_and_the_wallet_both_get_the_testnet_flag(self):
        with tempfile.TemporaryDirectory() as workdir:
            chain = self._chain(workdir, "testnet")
            self.assertEqual(chain.daemon_network_args(), ["--testnet"])
            self.assertEqual(chain.wallet_network_args(), ["--testnet"])

    def test_another_network_is_named_the_same_way_on_both(self):
        with tempfile.TemporaryDirectory() as workdir:
            chain = self._chain(workdir, "stagenet")
            self.assertEqual(chain.daemon_network_args(), ["--stagenet"])
            self.assertEqual(chain.wallet_network_args(), ["--stagenet"])


class RingCtNetworkArgsTests(unittest.TestCase):
    """Regtest is a daemon flag only; the wallet has none to pass."""

    def test_the_daemon_gets_regtest_and_the_wallet_gets_nothing(self):
        with tempfile.TemporaryDirectory() as workdir:
            chain = RingCtChain(Path(workdir) / "bin", workdir=Path(workdir) / "run")
            self.assertEqual(chain.daemon_network_args(), ["--regtest"])
            self.assertEqual(chain.wallet_network_args(), [])


if __name__ == "__main__":
    unittest.main()
