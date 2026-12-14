# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The headless ZEC surface: it must refuse, not invent.

A user on a server has no console, so `xzprv zec balance` is the only way to
check sync there. These tests pin the behaviour that matters: no indexer means
no number, no seed means no number, a missing engine says which binary is
missing, and a real read prints the block it was given.
"""

from __future__ import annotations

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from xzprv import cli
from xzprv.engines.zec_process import LiveRead
from xzprv.models import Balance, Direction, HistoryEntry


class ZecCliTests(unittest.TestCase):
    def run_cli(self, argv, env=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict("os.environ", env or {}, clear=False):
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_no_indexer_refuses_and_says_why(self):
        code, out, err = self.run_cli(["zec", "balance"], env={"XZPRV_ZEC_INDEXER": ""})
        self.assertEqual(code, 2)
        self.assertIn("no indexer configured", err)
        self.assertEqual(out.strip(), "")

    def test_no_seed_refuses(self):
        code, out, err = self.run_cli(
            ["zec", "balance", "--server", "https://example.invalid:443"],
            env={"XZPRV_ZEC_TEST_SEED": ""},
        )
        self.assertEqual(code, 5)
        self.assertIn("no seed", err)

    def test_missing_engine_names_the_binary(self):
        code, out, err = self.run_cli(
            ["zec", "balance", "--server", "https://example.invalid:443", "--zingo-bin", "/nonexistent/zingo-cli"],
            env={"XZPRV_ZEC_TEST_SEED": "abandon about"},
        )
        self.assertEqual(code, 3)
        self.assertIn("zingo-cli", err)

    def test_a_read_prints_the_block_it_was_given(self):
        block = (
            "Orchard\n"
            "  confirmed: 0 zatoshi\n"
            "  unconfirmed: 0 zatoshi\n"
            "  total: 0 zatoshi\n"
        )
        read = LiveRead(
            balance=Balance(total=0, spendable=0, pending=0),
            balance_text=block,
            history=(
                HistoryEntry(txid="ab" * 32, direction=Direction.IN, amount=10,
                             confirmations=3, height=4000000, is_change=False),
            ),
            history_state="read",
            transactions_text="",
            server="https://example.invalid:443",
            chain="test",
            data_dir="/tmp/x",
        )
        with mock.patch("xzprv.engines.zec_process.ZecProcessEngine.live_read", return_value=read):
            code, out, err = self.run_cli(
                ["zec", "history", "--server", "https://example.invalid:443"],
                env={"XZPRV_ZEC_TEST_SEED": "abandon about"},
            )
        self.assertEqual(code, 0, err)
        self.assertIn("server: https://example.invalid:443", out)
        self.assertIn("Orchard", out)
        self.assertIn("history: 1 row(s)", out)

    def test_an_unreadable_history_states_the_limitation(self):
        read = LiveRead(
            balance=Balance(total=0, spendable=0, pending=0),
            balance_text="Orchard\n  total: 0 zatoshi\n",
            history=(),
            history_state="history format not supported by this build",
            transactions_text="txid abc amount 1",
            server="https://example.invalid:443",
            chain="test",
            data_dir="/tmp/x",
        )
        with mock.patch("xzprv.engines.zec_process.ZecProcessEngine.live_read", return_value=read):
            code, out, err = self.run_cli(
                ["zec", "history", "--server", "https://example.invalid:443"],
                env={"XZPRV_ZEC_TEST_SEED": "abandon about"},
            )
        self.assertEqual(code, 0, err)
        self.assertIn("history format not supported by this build", out)

    def test_zec_without_a_subcommand_is_an_error(self):
        with self.assertRaises(SystemExit) as caught:
            self.run_cli(["zec"])
        self.assertNotEqual(caught.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
