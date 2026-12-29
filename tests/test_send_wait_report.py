# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""What `send --wait` says after the transfer call returned.

`send` relays first and waits afterwards. When the wait ran out, `SendTimeout`
reached the command's error handler, which printed "nothing was sent" for every
`XzprvError` a send raised, and the wait happened before the result was printed,
so the id of a payment that was already on the network was never shown. Both are
false in the one direction that costs money: a person who reads them sends the
same payment again.
"""

import contextlib
import io
import unittest
from pathlib import Path
from unittest import mock

from xzprv import cli, send, walletcli, walletd
from xzprv.networks import Network

STAGENET_ADDRESS = "5" + "A" * 94
TXID = "ab" * 32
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


def a_relayed_send():
    return send.SendResult(
        destination=STAGENET_ADDRESS,
        amount=1,
        fee=1,
        network=Network.STAGENET,
        txid=TXID,
        relayed=True,
    )


class SendWaitReportTests(unittest.TestCase):
    """The three things `send --wait` can end in, and what each one says."""

    def command(self, *, result, confirm, argv_extra=()):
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
        with mock.patch.object(walletcli, "_session", session), mock.patch.object(
            send, "preflight", lambda engine, request: summary
        ), mock.patch.object(send, "send", lambda engine, request: result), mock.patch.object(
            send, "confirm", confirm
        ):
            return run_cli(
                [
                    "send",
                    "--to",
                    STAGENET_ADDRESS,
                    "--amount",
                    ONE_PICONERO,
                    "--yes",
                    # A relay needs the destination typed again; these tests are
                    # about what happens after the transfer call, not before it.
                    "--confirm-address",
                    STAGENET_ADDRESS,
                    *argv_extra,
                ]
            )

    def test_a_relayed_transfer_that_never_confirms_never_says_nothing_was_sent(self):
        timeout = send.SendTimeout(
            f"{TXID} did not reach 1 confirmation(s) within 600s (0 confirmation(s))"
        )
        code, out = self.command(
            result=a_relayed_send(), confirm=mock.Mock(side_effect=timeout), argv_extra=("--wait", "1")
        )
        self.assertEqual(code, 2)
        self.assertNotIn("nothing was sent", out)
        self.assertIn(TXID, out)
        self.assertIn("relayed", out)
        self.assertIn("Check the wallet's history before sending again", out)

    def test_the_transaction_is_named_before_the_wait_begins(self):
        seen = []

        def confirm(_engine, txid, **_kwargs):
            seen.append(txid)
            raise send.SendTimeout(f"{txid} did not reach 1 confirmation(s)")

        _code, out = self.command(result=a_relayed_send(), confirm=confirm, argv_extra=("--wait", "1"))
        # The result block, which names the transaction, is on screen before the
        # wait is entered, so a wait that fails cannot be the reason the person
        # does not have the id.
        self.assertEqual(seen, [TXID])
        self.assertIn(f"transaction {TXID}", out)
        self.assertLess(out.index(f"transaction {TXID}"), out.index("did not reach 1 confirmation"))

    def test_a_wait_that_succeeds_reports_the_confirmations(self):
        confirm = mock.Mock(return_value={"confirmations": 3, "txid": TXID})
        code, out = self.command(result=a_relayed_send(), confirm=confirm, argv_extra=("--wait", "1"))
        self.assertEqual(code, 0)
        self.assertIn(TXID, out)
        self.assertIn("3 confirmation(s)", out)

    def test_no_wait_still_reports_the_relayed_transaction(self):
        code, out = self.command(result=a_relayed_send(), confirm=mock.Mock())
        self.assertEqual(code, 0)
        self.assertIn(TXID, out)
        self.assertIn("relayed", out)


class RefusalBeforeTheTransferTests(unittest.TestCase):
    """A refusal that never reached the engine may still say nothing was sent."""

    def test_a_preflight_refusal_still_says_nothing_was_sent(self):
        spec = walletd.WalletSpec(network=Network.STAGENET, wallet_dir=Path("/nonexistent"))

        @contextlib.contextmanager
        def session(_args):
            yield object(), spec, STAGENET_ADDRESS

        with mock.patch.object(walletcli, "_session", session), mock.patch.object(
            send, "preflight", mock.Mock(side_effect=send.SendRefused("not enough money"))
        ):
            code, out = run_cli(["send", "--to", STAGENET_ADDRESS, "--amount", ONE_PICONERO, "--yes"])
        self.assertEqual(code, 2)
        self.assertIn("nothing was sent", out)
