# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The wallet commands, up to the point where a process would start.

No engine and no node here: what is tested is the order the commands do things
in, which is what keeps a mainnet request from reaching a wallet before its
warning has been read, and a bad amount from starting anything at all.
"""

import io
import os
import unittest
from contextlib import redirect_stdout
from unittest import mock

from xzprv import cli, walletd

MAINNET_ADDRESS = "4" + "A" * 94
STAGENET_ADDRESS = "5" + "A" * 94


def run_cli(argv):
    buffer = io.StringIO()
    code = None
    with redirect_stdout(buffer):
        try:
            code = cli.main(argv)
        except SystemExit as exc:
            code = exc.code
    return code, buffer.getvalue()


class MainnetGateTests(unittest.TestCase):
    def test_a_mainnet_send_without_the_opt_in_prints_the_warning_and_stops(self):
        code, out = run_cli(
            ["send", "--network", "mainnet", "--to", MAINNET_ADDRESS, "--amount", "1", "--yes"]
        )
        self.assertEqual(code, 2)
        self.assertIn("mainnet is real money", out)
        self.assertIn("cannot be recalled", out)
        self.assertIn("--accept-mainnet-risk", out)
        self.assertIn("refused:", out)

    def test_a_mainnet_address_command_without_the_opt_in_is_refused_too(self):
        code, out = run_cli(["address", "--network", "mainnet"])
        self.assertEqual(code, 2)
        self.assertIn("refused:", out)

    def test_the_refusal_does_not_need_a_monero_binary(self):
        # Nothing was started, so the missing binary never mattered: the gate
        # runs before the engine does.
        with mock.patch.dict(os.environ, {walletd.BINARY_ENV: "/nonexistent/monero"}, clear=False):
            code, out = run_cli(["send", "--network", "mainnet", "--to", MAINNET_ADDRESS, "--amount", "1"])
        self.assertEqual(code, 2)
        self.assertNotIn("monero-wallet-rpc", out)


class AmountTests(unittest.TestCase):
    def test_a_bad_amount_is_refused_before_the_engine_starts(self):
        for amount in ("nope", "0", "-1", "0.0000000000001"):
            with self.subTest(amount=amount):
                code, out = run_cli(
                    ["send", "--to", STAGENET_ADDRESS, "--amount", amount, "--monero-bin", "/nonexistent"]
                )
                self.assertEqual(code, 2)
                self.assertNotIn("monero-wallet-rpc", out)


class EngineStartupTests(unittest.TestCase):
    def test_a_missing_binary_directory_says_which_variable_to_set(self):
        with mock.patch.dict(os.environ, {walletd.BINARY_ENV: ""}, clear=False):
            code, out = run_cli(["address", "--monero-bin", ""])
        self.assertEqual(code, 2)
        self.assertIn("XZPRV_MONERO_BIN", out)

    def test_a_binary_directory_without_the_wallet_rpc_says_so(self):
        code, out = run_cli(["address", "--monero-bin", "/nonexistent/monero"])
        self.assertEqual(code, 2)
        self.assertIn("no monero-wallet-rpc in /nonexistent/monero", out)


class ParserTests(unittest.TestCase):
    def test_the_three_wallet_commands_exist(self):
        parser = cli.build_parser()
        samples = {
            "address": [],
            "receive": [],
            "send": ["--to", STAGENET_ADDRESS, "--amount", "1"],
            "new": [],
            "export-seed": [],
            "restore": ["--seed-stdin", "--height", "1"],
            "set-password": [],
        }
        for command in walletcli_commands():
            with self.subTest(command=command):
                args = parser.parse_args([command] + samples[command])
                self.assertEqual(args.command, command)
                self.assertEqual(args.wallet_command, command)

    def test_a_send_needs_a_destination_and_an_amount(self):
        parser = cli.build_parser()
        with self.assertRaises(SystemExit):
            parser.parse_args(["send", "--to", STAGENET_ADDRESS])
        with self.assertRaises(SystemExit):
            parser.parse_args(["send", "--amount", "1"])

    def test_the_default_network_is_stagenet(self):
        parser = cli.build_parser()
        self.assertEqual(parser.parse_args(["address"]).network, "stagenet")
        self.assertEqual(parser.parse_args(["send", "--to", STAGENET_ADDRESS, "--amount", "1"]).network, "stagenet")

    def test_a_scale_below_one_is_refused_by_the_parser(self):
        with self.assertRaises(SystemExit):
            cli.build_parser().parse_args(["address", "--scale", "0"])

    def test_relaying_is_opt_in(self):
        parser = cli.build_parser()
        args = parser.parse_args(["send", "--to", STAGENET_ADDRESS, "--amount", "1"])
        self.assertFalse(args.yes)
        self.assertFalse(args.dry_run)


def walletcli_commands():
    from xzprv import walletcli

    return walletcli.COMMANDS


class UncertainSendTests(unittest.TestCase):
    """What the send command says when a transfer call was made and went wrong."""

    def test_a_transfer_that_may_have_relayed_does_not_say_nothing_was_sent(self):
        from xzprv import send, walletcli

        uncertain = send.SendUncertain(
            "the engine built 5 piconero, not the 10 that was asked for, and returned "
            f"transaction {'ab' * 32}. That call may already have relayed.",
            txid="ab" * 32,
        )
        with mock.patch.object(walletcli, "_send_command", side_effect=uncertain):
            code, out = run_cli(
                ["send", "--to", STAGENET_ADDRESS, "--amount", "1", "--yes"]
            )
        self.assertEqual(code, 2)
        self.assertNotIn("nothing was sent", out)
        self.assertIn("ab" * 32, out)
        self.assertIn("state unknown", out)

    def test_a_refusal_before_the_transfer_still_says_nothing_was_sent(self):
        from xzprv import send, walletcli

        with mock.patch.object(
            walletcli, "_send_command", side_effect=send.SendRefused("not enough money")
        ):
            code, out = run_cli(
                ["send", "--to", STAGENET_ADDRESS, "--amount", "1", "--yes"]
            )
        self.assertEqual(code, 2)
        self.assertIn("nothing was sent", out)


if __name__ == "__main__":
    unittest.main()
