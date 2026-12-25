# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The restore claim: an authenticated statement sealed around a backup's bytes."""

import json
import unittest

from xzprv.backup import claim as claim_module
from xzprv.backup.errors import BackupError

TX1 = "1" * 64
TX2 = "2" * 64
HASH = "a" * 64


def an_output(txid=TX1, index=0, height=60, amount=500, source=claim_module.AMOUNT_WALLET):
    return {
        "txid": txid,
        "index": index,
        "height": height,
        "amount_piconero": amount,
        "amount_source": source,
    }


def a_claim(**overrides):
    data = {
        "schema": claim_module.SCHEMA,
        "network": "stagenet",
        "software": "xzprv 0.4.3 (test)",
        "anchor": {"height": 75, "hash": HASH},
        "sealed_at": "2026-12-24T21:00:00Z",
        "addresses": [
            {"index": 0, "address": "A0", "outputs": [an_output()]},
            {"index": 1, "address": "A1", "outputs": [an_output(txid=TX2, height=70, amount=300)]},
        ],
    }
    data.update(overrides)
    return data


class ClaimParsingTests(unittest.TestCase):
    def test_a_well_formed_claim_round_trips_through_json(self):
        claim = claim_module.Claim.from_dict(a_claim())
        again = claim_module.Claim.from_dict(json.loads(json.dumps(claim.as_dict())))
        self.assertEqual(claim.as_dict(), again.as_dict())

    def test_the_totals_are_the_sums_of_the_receipts(self):
        claim = claim_module.Claim.from_dict(a_claim())
        self.assertEqual(claim.total_piconero, 800)
        self.assertEqual(claim.addresses[0].total_piconero, 500)
        self.assertEqual(claim.address_set(), ("A0", "A1"))

    def test_a_stated_total_that_disagrees_with_the_receipts_is_refused(self):
        """A claim that contradicts itself is a claim with a typo in it.

        `as_dict()` writes `total_piconero`, so a hand-written or generated
        claim file carries one; it used to be ignored on the way back in, and a
        document stating 999999999999 piconero over 800 piconero of receipts was
        accepted with the total quietly recomputed.
        """

        with self.assertRaises(BackupError) as caught:
            claim_module.Claim.from_dict(a_claim(total_piconero=999999999999))
        self.assertIn("add up to 800", str(caught.exception))

    def test_a_stated_total_that_agrees_is_accepted(self):
        claim = claim_module.Claim.from_dict(a_claim(total_piconero=800))
        self.assertEqual(claim.total_piconero, 800)

    def test_a_stated_total_that_is_not_a_whole_number_is_refused(self):
        for value in ("800", 800.0, True, -1):
            with self.subTest(value=value), self.assertRaises(BackupError):
                claim_module.Claim.from_dict(a_claim(total_piconero=value))

    def test_the_encoding_is_canonical_and_stable(self):
        claim = claim_module.Claim.from_dict(a_claim())
        first = claim_module.encode_claim(claim)
        second = claim_module.encode_claim(claim_module.Claim.from_dict(json.loads(first.decode())))
        self.assertEqual(first, second)
        self.assertNotIn(b'": ', first)
        self.assertNotIn(b', "', first)
        self.assertTrue(first.startswith(b'{"addresses"'))

    def test_an_unknown_schema_is_refused(self):
        with self.assertRaises(BackupError):
            claim_module.Claim.from_dict(a_claim(schema="xzprv-restore-claim-v2"))

    def test_an_unknown_network_is_refused(self):
        with self.assertRaises(BackupError):
            claim_module.Claim.from_dict(a_claim(network="moonnet"))

    def test_a_short_anchor_hash_is_refused(self):
        with self.assertRaises(BackupError):
            claim_module.Claim.from_dict(a_claim(anchor={"height": 75, "hash": "abc"}))

    def test_an_upper_case_anchor_hash_is_refused(self):
        with self.assertRaises(BackupError):
            claim_module.Claim.from_dict(a_claim(anchor={"height": 75, "hash": "A" * 64}))

    def test_a_negative_height_is_refused(self):
        with self.assertRaises(BackupError):
            claim_module.Claim.from_dict(a_claim(anchor={"height": -1, "hash": HASH}))

    def test_a_negative_amount_is_refused(self):
        broken = a_claim()
        broken["addresses"][0]["outputs"][0]["amount_piconero"] = -1
        with self.assertRaises(BackupError):
            claim_module.Claim.from_dict(broken)

    def test_an_unknown_amount_source_is_refused(self):
        broken = a_claim()
        broken["addresses"][0]["outputs"][0]["amount_source"] = "vibes"
        with self.assertRaises(BackupError):
            claim_module.Claim.from_dict(broken)

    def test_the_same_address_twice_is_refused(self):
        broken = a_claim()
        broken["addresses"][1]["address"] = "A0"
        with self.assertRaises(BackupError):
            claim_module.Claim.from_dict(broken)

    def test_the_same_index_twice_is_refused(self):
        broken = a_claim()
        broken["addresses"][1]["index"] = 0
        with self.assertRaises(BackupError):
            claim_module.Claim.from_dict(broken)

    def test_the_same_output_twice_is_refused(self):
        broken = a_claim()
        broken["addresses"][1]["outputs"] = [an_output()]
        with self.assertRaises(BackupError):
            claim_module.Claim.from_dict(broken)

    def test_a_receipt_newer_than_the_anchor_is_refused(self):
        broken = a_claim()
        broken["addresses"][0]["outputs"][0]["height"] = 76
        with self.assertRaises(BackupError):
            claim_module.Claim.from_dict(broken)

    def test_an_oversized_claim_is_refused_before_it_is_written(self):
        entries = [
            {"index": index, "address": f"address-{index}-" + "x" * 40, "outputs": [an_output(txid=f"{index:064x}")]}
            for index in range(1200)
        ]
        claim = claim_module.Claim.from_dict(a_claim(addresses=entries))
        with self.assertRaises(BackupError):
            claim_module.encode_claim(claim)

    def test_a_claim_reads_from_a_json_document(self):
        claim = claim_module.claim_from_json(json.dumps(a_claim()))
        self.assertEqual(claim.network, "stagenet")

    def test_a_json_document_that_is_not_json_is_refused(self):
        with self.assertRaises(BackupError):
            claim_module.claim_from_json("{not json")


class EnvelopeTests(unittest.TestCase):
    def test_the_envelope_round_trips_and_keeps_the_payload_byte_for_byte(self):
        claim = claim_module.Claim.from_dict(a_claim())
        payload = b"\x00\x01wallet bytes\xff"
        envelope = claim_module.wrap(payload, claim)
        read_claim, read_payload = claim_module.unwrap(envelope)
        self.assertEqual(read_payload, payload)
        self.assertIsNotNone(read_claim)
        self.assertEqual(read_claim.as_dict(), claim.as_dict())

    def test_the_envelope_starts_with_its_magic_and_version(self):
        claim = claim_module.Claim.from_dict(a_claim())
        envelope = claim_module.wrap(b"x", claim)
        self.assertTrue(envelope.startswith(claim_module.MAGIC))
        self.assertEqual(envelope[len(claim_module.MAGIC)], claim_module.ENVELOPE_VERSION)

    def test_bytes_with_no_claim_come_back_unchanged(self):
        payload = b'{"wallet": "a container written before claims existed"}'
        claim, read_payload = claim_module.unwrap(payload)
        self.assertIsNone(claim)
        self.assertEqual(read_payload, payload)

    def test_an_empty_payload_with_no_claim_is_returned_empty(self):
        claim, read_payload = claim_module.unwrap(b"")
        self.assertIsNone(claim)
        self.assertEqual(read_payload, b"")

    def test_an_unknown_envelope_version_is_refused(self):
        claim = claim_module.Claim.from_dict(a_claim())
        envelope = bytearray(claim_module.wrap(b"x", claim))
        envelope[len(claim_module.MAGIC)] = 9
        with self.assertRaises(BackupError):
            claim_module.unwrap(bytes(envelope))

    def test_a_truncated_envelope_is_refused_rather_than_read_as_a_file(self):
        claim = claim_module.Claim.from_dict(a_claim())
        envelope = claim_module.wrap(b"payload", claim)
        with self.assertRaises(BackupError):
            claim_module.unwrap(envelope[: len(claim_module.MAGIC) + 5 + 10])

    def test_a_declared_length_past_the_end_is_refused(self):
        claim = claim_module.Claim.from_dict(a_claim())
        envelope = bytearray(claim_module.wrap(b"payload", claim))
        start = len(claim_module.MAGIC) + 1
        envelope[start : start + 4] = (10_000).to_bytes(4, "big")
        with self.assertRaises(BackupError):
            claim_module.unwrap(bytes(envelope))

    def test_a_claim_that_is_not_json_is_refused(self):
        envelope = (
            claim_module.MAGIC
            + bytes([claim_module.ENVELOPE_VERSION])
            + (4).to_bytes(4, "big")
            + b"nope"
            + b"payload"
        )
        with self.assertRaises(BackupError):
            claim_module.unwrap(envelope)

    def test_describe_reports_what_the_payload_says_about_itself(self):
        claim = claim_module.Claim.from_dict(a_claim())
        described = claim_module.describe_envelope(claim_module.wrap(b"12345", claim))
        self.assertEqual(described["payload_bytes"], 5)
        self.assertEqual(described["claim"]["addresses"], 2)
        self.assertEqual(described["claim"]["outputs"], 2)
        self.assertEqual(described["claim"]["anchor_height"], 75)

    def test_describe_a_payload_with_no_claim(self):
        described = claim_module.describe_envelope(b"plain")
        self.assertIsNone(described["claim"])
        self.assertEqual(described["payload_bytes"], 5)


if __name__ == "__main__":
    unittest.main()
