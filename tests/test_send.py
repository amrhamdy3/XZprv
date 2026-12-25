# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The send path: every refusal, and then the one thing that is allowed.

The engine double records every call, which is what makes the important claim
testable: a send that must be refused makes no engine call at all, so it cannot
have built, signed or relayed anything.
"""

import unittest

from xzprv import send
from xzprv.errors import EngineStateUnknown
from xzprv.models import Balance
from xzprv.networks import Network, NetworkRefused

STAGENET = Network.STAGENET
MAINNET = Network.MAINNET
STAGENET_ADDRESS = "5" + "A" * 94
OTHER_STAGENET_ADDRESS = "5" + "C" * 94
MAINNET_ADDRESS = "4" + "B" * 94
TESTNET_ADDRESS = "9" + "D" * 94
# Well-formed integrated addresses, the same ones tests/test_networks.py builds
# and explains: 106 characters, a valid checksum, and never for funds.
STAGENET_INTEGRATED = (
    "5Et7dKUxpFPJ8QgRfFWTzmJ8QgRfFWTzmJ8QgRfFWTzmJ7suhUXwdrDJ8QgRfFWTzmJ8QgRfFWTzmJ8QgRfFWTzmJ4ZpuK5r3vN1ueAXqH"
)
MAINNET_INTEGRATED = (
    "4Eg5YUa1AeHJ8QgRfFWTzmJ8QgRfFWTzmJ8QgRfFWTzmJ7suhUXwdrDJ8QgRfFWTzmJ8QgRfFWTzmJ8QgRfFWTzmJ4ZpuK5r3vN1zwAybH"
)
TXID = "ab" * 32


class FakeEngine:
    """An engine double that records what was asked of it."""

    def __init__(
        self,
        address: str = STAGENET_ADDRESS,
        total: int = 10**13,
        spendable: int | None = None,
        fee: int = 5000,
        signed_amount: int | None = None,
        txid: str = TXID,
        statuses=None,
    ):
        self._address = address
        self.total = total
        self.spendable = total if spendable is None else spendable
        self.fee = fee
        self.signed_amount = signed_amount
        self.txid = txid
        self.statuses = list(statuses or [])
        self.calls: list[str] = []
        self.signed: list[tuple] = []

    def address(self, account_index: int = 0) -> str:
        self.calls.append("address")
        return self._address

    def balance(self) -> Balance:
        self.calls.append("balance")
        return Balance(total=self.total, spendable=self.spendable, pending=self.total - self.spendable)

    def transfer(self, destination, amount, *, priority=0, do_not_relay=False, account_index=0):
        self.calls.append("transfer")
        self.signed.append((destination, amount, do_not_relay, priority))
        return {
            "txid": self.txid,
            "fee": self.fee,
            "amount": amount if self.signed_amount is None else self.signed_amount,
            "relayed": not do_not_relay,
            "weight": 1530,
        }

    def refresh(self):
        self.calls.append("refresh")
        return 1

    def transfer_status(self, txid):
        self.calls.append("status")
        if not self.statuses:
            raise send.SendTimeout("no status")
        return self.statuses.pop(0)


def request(**overrides):
    base = dict(destination=OTHER_STAGENET_ADDRESS, amount=10**12, network=STAGENET)
    base.update(overrides)
    return send.SendRequest(**base)


class NetworkGateTests(unittest.TestCase):
    def test_mainnet_without_the_opt_in_is_refused_before_any_engine_call(self):
        engine = FakeEngine(address=MAINNET_ADDRESS)
        with self.assertRaises(NetworkRefused):
            send.send(engine, request(network=MAINNET, destination=MAINNET_ADDRESS))
        self.assertEqual(engine.calls, [])

    def test_mainnet_with_the_opt_in_reaches_the_engine(self):
        engine = FakeEngine(address=MAINNET_ADDRESS)
        result = send.send(engine, request(network=MAINNET, destination=MAINNET_ADDRESS, opt_in_mainnet=True))
        self.assertTrue(result.relayed)
        self.assertEqual(engine.calls[0], "address")

    def test_a_stagenet_send_does_not_need_the_opt_in(self):
        result = send.send(FakeEngine(), request())
        self.assertTrue(result.relayed)


class RefusalTests(unittest.TestCase):
    def test_a_destination_on_another_network_is_refused(self):
        for destination in (MAINNET_ADDRESS, TESTNET_ADDRESS):
            engine = FakeEngine()
            with self.subTest(destination=destination[:1]), self.assertRaises(send.SendRefused) as caught:
                send.send(engine, request(destination=destination))
            self.assertIn("nothing was built", str(caught.exception))
            self.assertEqual(engine.calls, [])

    def test_a_destination_that_is_not_an_address_is_refused(self):
        engine = FakeEngine()
        with self.assertRaises(send.SendRefused):
            send.send(engine, request(destination="not-an-address"))
        self.assertEqual(engine.calls, [])

    def test_an_empty_destination_is_refused(self):
        with self.assertRaises(send.SendRefused):
            send.send(FakeEngine(), request(destination="   "))

    def test_an_amount_of_zero_is_refused_at_construction(self):
        for bad in (0, -1, True, 1.5, "1000"):
            with self.subTest(bad=bad), self.assertRaises(send.SendRefused):
                request(amount=bad)

    def test_more_than_the_spendable_balance_is_refused(self):
        engine = FakeEngine(total=10**13, spendable=10**12)
        with self.assertRaises(send.SendRefused) as caught:
            send.send(engine, request(amount=2 * 10**12))
        self.assertIn("spendable balance", str(caught.exception))
        self.assertNotIn("transfer", engine.calls)

    def test_a_wallet_on_another_network_cannot_be_driven_as_stagenet(self):
        engine = FakeEngine(address=MAINNET_ADDRESS)
        with self.assertRaises(send.SendRefused) as caught:
            send.send(engine, request())
        self.assertIn("refusing to drive the wrong network", str(caught.exception))
        self.assertNotIn("transfer", engine.calls)

    def test_a_wallet_whose_address_is_not_an_address_is_refused(self):
        engine = FakeEngine(address="SYNTH-XMR")
        with self.assertRaises(send.SendRefused):
            send.send(engine, request())


class RelayTests(unittest.TestCase):
    def test_a_send_relays_and_reports_the_engine_numbers(self):
        engine = FakeEngine(fee=12345)
        result = send.send(engine, request(amount=2 * 10**12))
        self.assertTrue(result.relayed)
        self.assertEqual(result.txid, TXID)
        self.assertEqual(result.fee, 12345)
        self.assertEqual(result.amount, 2 * 10**12)
        self.assertEqual(engine.calls, ["address", "balance", "transfer"])
        # One engine call, and it is the one that relays.
        self.assertEqual(engine.signed[0], (OTHER_STAGENET_ADDRESS, 2 * 10**12, False, 0))

    def test_a_dry_run_signs_and_withholds_the_relay(self):
        engine = FakeEngine()
        result = send.send(engine, request(relay=False))
        self.assertFalse(result.relayed)
        self.assertEqual(result.txid, TXID)
        self.assertEqual(engine.signed[0], (OTHER_STAGENET_ADDRESS, 10**12, True, 0))
        self.assertIn("not relayed", result.lines()[0])

    def test_an_engine_that_builds_a_different_amount_is_refused(self):
        engine = FakeEngine(signed_amount=1)
        with self.assertRaises(send.SendRefused) as caught:
            send.send(engine, request())
        self.assertIn("may already have relayed", str(caught.exception))

    def test_a_txid_that_is_not_a_txid_is_refused(self):
        for bad in ("", "not-a-txid", "ab" * 31, "zz" * 32):
            with self.subTest(bad=bad), self.assertRaises(send.SendRefused):
                send.send(FakeEngine(txid=bad), request())

    def test_a_relayed_send_says_it_is_relayed(self):
        result = send.send(FakeEngine(), request())
        self.assertTrue(result.relayed)
        self.assertIn("relayed", result.lines()[0])

    def test_the_result_says_which_network_it_went_out_on(self):
        result = send.send(FakeEngine(), request())
        self.assertIn("stagenet", result.lines()[0])
        self.assertEqual(result.as_dict()["network"], "stagenet")


class PreflightTests(unittest.TestCase):
    def test_preflight_reports_the_numbers_it_checked(self):
        summary = send.preflight(FakeEngine(total=5 * 10**12), request(amount=10**12))
        self.assertEqual(summary["network"], "stagenet")
        self.assertEqual(summary["destination_network"], "stagenet")
        self.assertEqual(summary["amount_piconero"], 10**12)
        self.assertEqual(summary["spendable_piconero"], 5 * 10**12)
        self.assertFalse(summary["network_requires_opt_in"])

    def test_sending_to_your_own_address_is_noted(self):
        engine = FakeEngine()
        summary = send.preflight(engine, request(destination=STAGENET_ADDRESS))
        self.assertTrue(any("own address" in note for note in summary["notes"]))

    def test_spending_the_whole_balance_is_noted(self):
        engine = FakeEngine(total=10**12, spendable=10**12)
        summary = send.preflight(engine, request(amount=10**12))
        self.assertTrue(any("whole spendable balance" in note for note in summary["notes"]))
        # The fee is on top of the amount, so spending the whole balance is
        # refused by the engine rather than paid out of change. The note used to
        # say the opposite.
        note = next(item for item in summary["notes"] if "whole spendable balance" in item)
        self.assertIn("reduced by the fee", note)
        self.assertNotIn("out of the change", note)

    def test_a_network_named_as_text_is_still_understood(self):
        # require_allowed accepts a name, so the comparison below it has to as
        # well: identity on an enum refused every send whose network came in as
        # the string "stagenet".
        summary = send.preflight(FakeEngine(), request(network="stagenet"))
        self.assertEqual(summary["destination_network"], "stagenet")

    def test_an_integrated_destination_is_accepted_and_named(self):
        summary = send.preflight(FakeEngine(), request(destination=STAGENET_INTEGRATED))
        self.assertEqual(summary["destination_network"], "stagenet")

    def test_a_send_to_an_integrated_address_relays_it(self):
        engine = FakeEngine()
        result = send.send(engine, request(destination=STAGENET_INTEGRATED))
        self.assertTrue(result.relayed)
        self.assertEqual(engine.signed[0][0], STAGENET_INTEGRATED)

    def test_a_mainnet_integrated_destination_is_a_network_mismatch_not_a_bad_address(self):
        with self.assertRaises(send.SendRefused) as caught:
            send.preflight(FakeEngine(), request(destination=MAINNET_INTEGRATED))
        self.assertIn("mainnet address", str(caught.exception))
        self.assertNotIn("not an address", str(caught.exception))

    def test_a_destination_of_neither_length_is_refused_with_both_lengths_named(self):
        with self.assertRaises(send.SendRefused) as caught:
            send.preflight(FakeEngine(), request(destination="5" + "A" * 99))
        message = str(caught.exception)
        self.assertIn("95", message)
        self.assertIn("106", message)
        self.assertIn("100", message)


class ConfirmTests(unittest.TestCase):
    def test_confirm_returns_the_status_once_the_confirmations_arrive(self):
        engine = FakeEngine(
            statuses=[
                {"txid": TXID, "confirmations": 0, "height": None, "in_pool": True, "amount": 1, "fee": 1, "type": "out"},
                {"txid": TXID, "confirmations": 2, "height": 9, "in_pool": False, "amount": 1, "fee": 1, "type": "out"},
            ]
        )
        status = send.confirm(engine, TXID, want=1, timeout=5, sleep=lambda _s: None)
        self.assertEqual(status["confirmations"], 2)

    def test_confirm_times_out_with_a_message_naming_the_txid(self):
        engine = FakeEngine(
            statuses=[{"txid": TXID, "confirmations": 0, "height": None, "in_pool": True, "amount": 1, "fee": 1, "type": "out"}]
        )
        with self.assertRaises(send.SendTimeout) as caught:
            send.confirm(engine, TXID, want=3, timeout=0.01, sleep=lambda _s: None)
        self.assertIn(TXID, str(caught.exception))

    def test_an_engine_that_does_not_know_the_txid_yet_is_retried_not_fatal(self):
        class SlowEngine(FakeEngine):
            def __init__(self):
                super().__init__()
                self.attempts = 0

            def transfer_status(self, txid):
                self.attempts += 1
                if self.attempts < 2:
                    raise send.SendTimeout("the wallet knows no transfer with that txid")
                return {"txid": txid, "confirmations": 1, "height": 3, "in_pool": False, "amount": 1, "fee": 1, "type": "out"}

        status = send.confirm(SlowEngine(), TXID, want=1, timeout=5, sleep=lambda _s: None)
        self.assertEqual(status["confirmations"], 1)

    def test_wanting_zero_confirmations_is_a_mistake(self):
        with self.assertRaises(send.SendRefused):
            send.confirm(FakeEngine(), TXID, want=0)


class UncertainSendTests(unittest.TestCase):
    """A refusal after the engine call must not read like a send that never happened.

    The transfer call builds, signs and relays inside the engine. Anything the
    caller says after it returns has to allow for the transaction existing, and
    has to name it when the engine named it.
    """

    def test_a_different_amount_after_the_call_does_not_claim_nothing_was_sent(self):
        engine = FakeEngine(signed_amount=1)
        with self.assertRaises(send.SendUncertain) as caught:
            send.send(engine, request())
        message = str(caught.exception)
        self.assertNotIn("nothing was sent", message)
        self.assertIn("may already have relayed", message)
        self.assertEqual(caught.exception.txid, TXID)
        self.assertIn(TXID, message)
        self.assertEqual(engine.calls.count("transfer"), 1)

    def test_a_txid_that_is_not_a_txid_is_uncertain_not_a_clean_refusal(self):
        engine = FakeEngine(txid="not-a-txid")
        with self.assertRaises(send.SendUncertain) as caught:
            send.send(engine, request())
        self.assertEqual(caught.exception.txid, "")
        self.assertIn("may already have relayed", str(caught.exception))
        self.assertNotIn("nothing was sent", str(caught.exception))

    def test_a_transfer_whose_reply_never_came_back_is_uncertain(self):
        class Dropped(FakeEngine):
            def transfer(self, *args, **kwargs):
                self.calls.append("transfer")
                raise EngineStateUnknown("transfer did not complete (RemoteDisconnected)")

        engine = Dropped()
        with self.assertRaises(send.SendUncertain) as caught:
            send.send(engine, request())
        self.assertIn("did not complete", str(caught.exception))
        self.assertEqual(caught.exception.txid, "")

    def test_a_refusal_before_the_call_is_still_a_clean_refusal(self):
        # "nothing was sent" stays true for everything refused before the engine
        # is asked for anything, and the wallet still prints it for those.
        engine = FakeEngine(total=10**12, spendable=10**12)
        with self.assertRaises(send.SendRefused) as caught:
            send.send(engine, request(amount=2 * 10**12))
        self.assertNotIsInstance(caught.exception, send.SendUncertain)
        self.assertNotIn("transfer", engine.calls)


if __name__ == "__main__":
    unittest.main()
