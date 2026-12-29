# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""A relay has to be told the destination twice.

Every check on the send path compares the destination with itself: its network,
its length, whether the balance covers the amount. An address substituted in a
clipboard, a chat window or a paste is the right shape and the right network, so
none of them see it. Retyping it is the only check that compares the address
with what the person meant.
"""

import contextlib
import io
import unittest
from pathlib import Path
from unittest import mock

from xzprv import cli, send, walletcli, walletd
from xzprv.networks import Network

STAGENET_ADDRESS = "5" + "A" * 94
SUBSTITUTED_ADDRESS = "5" + "B" * 94
ONE_PICONERO = "0.000000000001"


def run_cli(argv):
    buffer = io.StringIO()
    code = None
    with contextlib.redirect_stdout(buffer):
        try:
            code = cli.main(argv)
        except SystemExit as exc:
            code = exc.code
    return code, buffer.getvalue()


def a_relayed_send(destination=STAGENET_ADDRESS):
    return send.SendResult(
        destination=destination,
        amount=1,
        fee=1,
        network=Network.STAGENET,
        txid="ab" * 32,
        relayed=True,
    )


class DestinationConfirmationTests(unittest.TestCase):
    """What a relay does with the address typed again, and without it."""

    def command(self, argv_extra, *, destination=STAGENET_ADDRESS, stdin_isatty=False):
        spec = walletd.WalletSpec(network=Network.STAGENET, wallet_dir=Path("/nonexistent"))
        started = []

        @contextlib.contextmanager
        def session(_args):
            started.append(True)
            yield object(), spec, STAGENET_ADDRESS

        summary = {
            "network": "stagenet",
            "own_address": STAGENET_ADDRESS,
            "destination": destination,
            "destination_network": "stagenet",
            "spendable_piconero": 100,
            "notes": [],
        }
        transfer = mock.Mock(return_value=a_relayed_send(destination))
        with mock.patch.object(walletcli, "_session", session), mock.patch.object(
            send, "preflight", lambda engine, request: summary
        ), mock.patch.object(send, "send", transfer), mock.patch.object(
            sys_stdin(), "isatty", lambda: stdin_isatty, create=True
        ):
            code, out = run_cli(
                ["send", "--to", destination, "--amount", ONE_PICONERO, "--yes", *argv_extra]
            )
        return code, out, started, transfer


def sys_stdin():
    import sys

    return sys.stdin


class TheThreeRoutesTests(unittest.TestCase):
    def test_an_address_typed_again_and_different_is_refused_before_the_engine(self):
        code, out, started, transfer = DestinationConfirmationTests().command(
            ["--confirm-address", SUBSTITUTED_ADDRESS]
        )
        self.assertEqual(code, 2)
        self.assertEqual(started, [])
        self.assertFalse(transfer.called)
        self.assertIn("not the one this send would pay", out)
        self.assertIn("nothing was sent", out)

    def test_a_relay_with_no_address_typed_again_is_refused_off_a_terminal(self):
        code, out, started, transfer = DestinationConfirmationTests().command([])
        self.assertEqual(code, 2)
        self.assertEqual(started, [])
        self.assertFalse(transfer.called)
        self.assertIn("--confirm-address", out)
        self.assertIn("nothing was sent", out)

    def test_the_same_address_typed_again_relays(self):
        code, out, started, transfer = DestinationConfirmationTests().command(
            ["--confirm-address", STAGENET_ADDRESS]
        )
        self.assertEqual(code, 0, out)
        self.assertEqual(started, [True])
        self.assertTrue(transfer.called)
        self.assertIn("ab" * 32, out)

    def test_a_dry_run_is_not_asked_for_the_address_again(self):
        code, out, started, transfer = DestinationConfirmationTests().command([])
        # A dry run does not relay, so it does not need the second telling; the
        # command above relays, which is why it is refused. This one is the same
        # tree without --yes.
        spec = walletd.WalletSpec(network=Network.STAGENET, wallet_dir=Path("/nonexistent"))

        @contextlib.contextmanager
        def session(_args):
            yield object(), spec, STAGENET_ADDRESS

        summary = {
            "network": "stagenet",
            "own_address": STAGENET_ADDRESS,
            "destination": STAGENET_ADDRESS,
            "destination_network": "stagenet",
            "spendable_piconero": 100,
            "notes": [],
        }
        signed = send.SendResult(
            destination=STAGENET_ADDRESS, amount=1, fee=1, network=Network.STAGENET,
            txid="ab" * 32, relayed=False,
        )
        with mock.patch.object(walletcli, "_session", session), mock.patch.object(
            send, "preflight", lambda engine, request: summary
        ), mock.patch.object(send, "send", mock.Mock(return_value=signed)):
            code, out = run_cli(
                ["send", "--to", STAGENET_ADDRESS, "--amount", ONE_PICONERO]
            )
        self.assertEqual(code, 0, out)
        self.assertIn("nothing was broadcast", out)


if __name__ == "__main__":
    unittest.main()
