# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The run refuses to start against a chain that is not what it claims."""

import unittest

from xzprv.live.xmr_ringct import check_chain
from xzprv.errors import XzprvError


def info(nettype="fakechain", height=10):
    return {"nettype": nettype, "height": height, "version": "0.18.1.0-release"}


def fork(version=16, enabled=True):
    return {"version": version, "enabled": enabled, "earliest_height": 1}


class CheckChainTests(unittest.TestCase):
    def test_the_expected_chain_passes(self) -> None:
        check_chain(info(), fork())

    def test_mainnet_is_refused(self) -> None:
        with self.assertRaises(XzprvError):
            check_chain(info(nettype="mainnet"), fork())

    def test_testnet_is_refused(self) -> None:
        with self.assertRaises(XzprvError):
            check_chain(info(nettype="testnet"), fork())

    def test_a_chain_below_the_ringct_fork_is_refused(self) -> None:
        with self.assertRaises(XzprvError):
            check_chain(info(), fork(version=3))

    def test_a_disabled_fork_table_is_refused(self) -> None:
        with self.assertRaises(XzprvError):
            check_chain(info(), fork(enabled=False))

    def test_a_daemon_with_no_blocks_is_refused(self) -> None:
        with self.assertRaises(XzprvError):
            check_chain(info(height=0), fork())

    def test_a_missing_nettype_is_refused(self) -> None:
        with self.assertRaises(XzprvError):
            check_chain({}, fork())

    def test_a_missing_fork_version_is_refused(self) -> None:
        with self.assertRaises(XzprvError):
            check_chain(info(), {})


if __name__ == "__main__":
    unittest.main()
