# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The receive path: an address, and a payment that shows up against it.

No wallet and no node: the engine double here answers the two calls the receive
path makes, so the logic that decides "this is a new payment" can be tested on
its own, including the cases where it must not report one.
"""

import unittest

from xzprv import receive
from xzprv.models import Balance
from xzprv.networks import Network

STAGENET = Network.STAGENET
ADDRESS = "5" + "A" * 94
MAINNET_ADDRESS = "4" + "B" * 94
TXID = "ab" * 32


def row(**overrides):
    base = {
        "txid": TXID,
        "amount": 10**12,
        "confirmations": 1,
        "height": 12,
        "bucket": "in",
        "address": ADDRESS,
        "subaddr_index": {"major": 0, "minor": 0},
    }
    base.update(overrides)
    return base


class FakeEngine:
    """Answers refresh and incoming; records what was asked."""

    def __init__(self, batches=None, address=ADDRESS, total=0):
        self.batches = [list(batch) for batch in (batches or [[]])]
        self._address = address
        self._balance = Balance(total=total, spendable=total, pending=0)
        self.calls = []

    def address(self, account_index: int = 0) -> str:
        self.calls.append("address")
        return self._address

    def balance(self) -> Balance:
        self.calls.append("balance")
        return self._balance

    def refresh(self) -> int:
        self.calls.append("refresh")
        return 1

    def incoming(self):
        self.calls.append("incoming")
        if len(self.batches) > 1:
            return self.batches.pop(0)
        return list(self.batches[0])


class ReceiptTests(unittest.TestCase):
    def test_a_receipt_needs_a_positive_amount_and_a_txid(self):
        for bad in (
            {"txid": "", "amount": 1},
            {"txid": TXID, "amount": 0},
            {"txid": TXID, "amount": -5},
            {"txid": TXID, "amount": True},
        ):
            with self.subTest(bad=bad), self.assertRaises(receive.ReceiveError):
                receive.Receipt(
                    address=ADDRESS,
                    network=STAGENET,
                    confirmations=1,
                    height=1,
                    in_pool=False,
                    **bad,
                )

    def test_a_pool_row_is_not_settled_money(self):
        pooled = receive.Receipt(
            address=ADDRESS, network=STAGENET, txid=TXID, amount=1, confirmations=0,
            height=None, in_pool=True,
        )
        self.assertFalse(pooled.settled)
        self.assertIn("mempool", pooled.lines()[3])

    def test_a_confirmed_row_says_its_block(self):
        settled = receive.Receipt(
            address=ADDRESS, network=STAGENET, txid=TXID, amount=10**12, confirmations=3,
            height=42, in_pool=False,
        )
        self.assertTrue(settled.settled)
        self.assertIn("block 42", settled.lines()[3])
        self.assertIn("1 XMR", settled.lines()[0])


class TransferRowTests(unittest.TestCase):
    def test_rows_become_receipts_with_their_bucket(self):
        rows = [
            row(bucket="in"),
            row(txid="cd" * 32, bucket="pool", height=None, confirmations=0, amount=2 * 10**12),
        ]
        receipts = receive.receipts_from_transfers(rows, address=ADDRESS, network=STAGENET)
        self.assertEqual(len(receipts), 2)
        by_txid = {item.txid: item for item in receipts}
        self.assertFalse(by_txid[TXID].in_pool)
        self.assertTrue(by_txid["cd" * 32].in_pool)
        self.assertEqual(by_txid["cd" * 32].amount, 2 * 10**12)

    def test_a_malformed_row_is_not_a_payment(self):
        rows = [
            row(txid=""),
            row(amount=0),
            row(amount=-1),
            row(amount="1000"),
            "not a row",
            None,
        ]
        self.assertEqual(receive.receipts_from_transfers(rows, address=ADDRESS, network=STAGENET), [])

    def test_the_subaddress_index_is_kept(self):
        receipts = receive.receipts_from_transfers(
            [row(subaddr_index={"major": 0, "minor": 3})], address=ADDRESS, network=STAGENET
        )
        self.assertEqual(receipts[0].address_index, 3)
        self.assertEqual(receipts[0].key(), (TXID, 3))

    def test_a_row_without_an_address_falls_back_to_the_one_we_asked_about(self):
        receipts = receive.receipts_from_transfers(
            [row(address="")], address=ADDRESS, network=STAGENET
        )
        self.assertEqual(receipts[0].address, ADDRESS)

    def test_receipts_are_ordered_oldest_first_with_pool_last(self):
        rows = [
            row(txid="ee" * 32, bucket="pool", height=None, confirmations=0),
            row(txid="dd" * 32, height=9),
            row(txid="cc" * 32, height=3),
        ]
        receipts = receive.receipts_from_transfers(rows, address=ADDRESS, network=STAGENET)
        self.assertEqual([item.txid for item in receipts], ["cc" * 32, "dd" * 32, "ee" * 32])


class UnseenTests(unittest.TestCase):
    def test_a_payment_seen_before_is_not_new(self):
        receipts = receive.receipts_from_transfers([row()], address=ADDRESS, network=STAGENET)
        self.assertEqual(receive.unseen([receipts[0].key()], receipts), [])
        self.assertEqual(len(receive.unseen([], receipts)), 1)

    def test_the_same_txid_on_another_subaddress_is_a_different_payment(self):
        one = receive.receipts_from_transfers([row()], address=ADDRESS, network=STAGENET)[0]
        two = receive.receipts_from_transfers(
            [row(subaddr_index={"major": 0, "minor": 1})], address=ADDRESS, network=STAGENET
        )[0]
        self.assertEqual(len(receive.unseen([one.key()], [two])), 1)


class WatchTests(unittest.TestCase):
    def test_a_payment_is_reported_when_it_appears(self):
        engine = FakeEngine(batches=[[], [], [row()]])
        receipts = receive.watch(
            engine, address=ADDRESS, network=STAGENET, timeout=10, sleep=lambda _s: None
        )
        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0].txid, TXID)
        self.assertEqual(receipts[0].amount, 10**12)
        # It refreshed before every look, so a payment cannot be missed because
        # the wallet was never told to scan.
        self.assertEqual(engine.calls.count("refresh"), 3)
        self.assertEqual(engine.calls.count("incoming"), 3)

    def test_a_payment_seen_before_is_not_reported_again(self):
        engine = FakeEngine(batches=[[row()]])
        with self.assertRaises(receive.ReceiveTimeout) as caught:
            receive.watch(
                engine,
                address=ADDRESS,
                network=STAGENET,
                seen=[(TXID, 0)],
                timeout=0.01,
                sleep=lambda _s: None,
            )
        self.assertEqual(caught.exception.receipts, ())

    def test_a_wrong_amount_times_out_and_says_what_arrived(self):
        engine = FakeEngine(batches=[[row(amount=5 * 10**12)]])
        with self.assertRaises(receive.ReceiveTimeout) as caught:
            receive.watch(
                engine,
                address=ADDRESS,
                network=STAGENET,
                expect=10**12,
                timeout=0.01,
                sleep=lambda _s: None,
            )
        self.assertEqual(len(caught.exception.receipts), 1)
        self.assertEqual(caught.exception.receipts[0].amount, 5 * 10**12)

    def test_a_pool_payment_is_not_reported_when_confirmations_were_asked_for(self):
        engine = FakeEngine(
            batches=[
                [row(bucket="pool", height=None, confirmations=0)],
                [row(confirmations=2, height=40)],
            ]
        )
        receipts = receive.watch(
            engine,
            address=ADDRESS,
            network=STAGENET,
            min_confirmations=1,
            timeout=10,
            sleep=lambda _s: None,
        )
        self.assertEqual(receipts[0].confirmations, 2)
        self.assertFalse(receipts[0].in_pool)

    def test_a_watch_needs_a_positive_timeout(self):
        with self.assertRaises(receive.ReceiveError):
            receive.watch(FakeEngine(), address=ADDRESS, network=STAGENET, timeout=0)

    def test_the_engine_is_not_asked_for_anything_before_the_first_poll(self):
        engine = FakeEngine(batches=[[row()]])
        receive.watch(engine, address=ADDRESS, network=STAGENET, timeout=5, sleep=lambda _s: None)
        self.assertEqual(engine.calls, ["refresh", "incoming"])


class AddressCardTests(unittest.TestCase):
    def test_an_address_on_the_asked_for_network_matches(self):
        card = receive.address_card(FakeEngine(address=ADDRESS), STAGENET)
        self.assertTrue(card.matches_network)
        self.assertIs(card.network, STAGENET)
        self.assertEqual(card.address, ADDRESS)

    def test_an_address_on_another_network_is_flagged_in_the_lines(self):
        card = receive.address_card(FakeEngine(address=MAINNET_ADDRESS), STAGENET)
        self.assertFalse(card.matches_network)
        self.assertTrue(any("do not use it" in line for line in card.lines()))

    def test_a_reused_address_is_warned_about(self):
        card = receive.address_card(FakeEngine(address=ADDRESS), STAGENET, previous_receipts=[ADDRESS])
        kinds = {item.kind for item in card.disclosures}
        self.assertIn("address_reuse", kinds)


class AmountTests(unittest.TestCase):
    def test_xmr_parses_to_exact_piconero(self):
        self.assertEqual(receive.parse_xmr("1"), 10**12)
        self.assertEqual(receive.parse_xmr("0.000000000001"), 1)
        self.assertEqual(receive.parse_xmr("3.5"), 3_500_000_000_000)
        self.assertEqual(receive.parse_xmr("1_000"), 1000 * 10**12)

    def test_an_amount_more_precise_than_a_piconero_is_refused(self):
        with self.assertRaises(receive.ReceiveError):
            receive.parse_xmr("0.0000000000001")

    def test_a_zero_or_negative_or_junk_amount_is_refused(self):
        for bad in ("0", "-1", "", "  ", "abc", "1.2.3"):
            with self.subTest(bad=bad), self.assertRaises(receive.ReceiveError):
                receive.parse_xmr(bad)

    def test_formatting_round_trips(self):
        for text in ("1", "0.000000000001", "3.5", "1234.567890123456"):
            self.assertEqual(receive.format_xmr(receive.parse_xmr(text)), text)


class NonFiniteAmountTests(unittest.TestCase):
    """Decimal accepts Infinity and NaN; an amount is neither."""

    def test_an_infinite_amount_is_refused_not_a_crash(self):
        for text in ("Infinity", "-Infinity", "inf", "NaN", "nan", "-nan"):
            with self.subTest(text=text), self.assertRaises(receive.ReceiveError) as caught:
                receive.parse_xmr(text)
            self.assertIn("finite", str(caught.exception))

    def test_a_finite_amount_still_parses(self):
        self.assertEqual(receive.parse_xmr("1.5"), 1_500_000_000_000)


class UnusableRowTests(unittest.TestCase):
    """A row the receive path cannot key is dropped, as its docstring promises."""

    def test_a_row_with_a_non_numeric_confirmations_count_is_dropped(self):
        rows = [row(confirmations="many"), row(txid="cd" * 32)]
        receipts = receive.receipts_from_transfers(rows, address=ADDRESS, network=STAGENET)
        self.assertEqual([item.txid for item in receipts], ["cd" * 32])

    def test_a_row_with_a_non_numeric_height_is_dropped(self):
        rows = [row(height="abc")]
        self.assertEqual(receive.receipts_from_transfers(rows, address=ADDRESS, network=STAGENET), [])

    def test_a_row_with_a_non_numeric_subaddress_index_is_dropped(self):
        rows = [row(subaddr_index={"major": 0, "minor": "one"})]
        self.assertEqual(receive.receipts_from_transfers(rows, address=ADDRESS, network=STAGENET), [])

    def test_a_negative_height_is_dropped(self):
        rows = [row(height=-1)]
        self.assertEqual(receive.receipts_from_transfers(rows, address=ADDRESS, network=STAGENET), [])


if __name__ == "__main__":
    unittest.main()
