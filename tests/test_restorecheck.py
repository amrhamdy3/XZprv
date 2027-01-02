# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The restore check: a sealed claim against a restore and a chain.

The property this file holds, in one line: a check passes only when the restored
wallet, the claim and the chain agree, and each way they can disagree fails the
check named for it. Every negative control here changes one thing and asserts
that the check which exists for that thing is the one that fails.

The chain in these tests is a record, not a node. It is the shape a node's
answers are written down in, and it is what a run can be replayed from; nothing
here claims a live node was exercised.
"""

import json
import unittest
from pathlib import Path

from xzprv import backup, restorecheck
from xzprv.backup import claim as claim_module
from xzprv.backup import container as container_module
from xzprv.backup import hybrid

try:
    hybrid.libraries()
    _KEY_AGREEMENT_AVAILABLE = True
except backup.BackupUnavailable:  # pragma: no cover - a checkout without the extra
    _KEY_AGREEMENT_AVAILABLE = False

HAVE_LIBRARIES = _KEY_AGREEMENT_AVAILABLE
NEEDS_EXTRA = "needs the backup extra: python3 -m pip install 'xzprv[backup]'"

TX1 = "1" * 64
TX2 = "2" * 64
TX3 = "3" * 64
ANCHOR_HASH = "a" * 64
BLOCK60 = "b" * 64
BLOCK70 = "c" * 64

WALLET_BYTES = b'{"format":"xzprv-wallet-export","version":1,"address":"SYNTH-WALLET-0001"}'


def a_claim(**overrides) -> claim_module.Claim:
    data = {
        "schema": claim_module.SCHEMA,
        "network": "stagenet",
        "software": "xzprv 0.4.3 (test)",
        "anchor": {"height": 75, "hash": ANCHOR_HASH},
        "sealed_at": "2026-12-24T21:00:00Z",
        "addresses": [
            {
                "index": 0,
                "address": "A0",
                "outputs": [
                    {"txid": TX1, "index": 0, "height": 60, "amount_piconero": 500,
                     "amount_source": claim_module.AMOUNT_VISIBLE}
                ],
            },
            {
                "index": 1,
                "address": "A1",
                "outputs": [
                    {"txid": TX2, "index": 0, "height": 70, "amount_piconero": 300,
                     "amount_source": claim_module.AMOUNT_WALLET}
                ],
            },
        ],
    }
    data.update(overrides)
    return claim_module.Claim.from_dict(data)


def a_chain(**overrides) -> restorecheck.RecordedChain:
    data = {
        "network": "stagenet",
        "blocks": {
            "60": {"hash": BLOCK60, "txids": [TX1]},
            "70": {"hash": BLOCK70, "txids": [TX2]},
            "75": {"hash": ANCHOR_HASH, "txids": [TX3]},
        },
    }
    data.update(overrides)
    return restorecheck.RecordedChain.from_dict(data)


def a_restored(**overrides) -> restorecheck.RestoredWallet:
    data = {
        "network": "stagenet",
        "scanned_height": 75,
        "addresses": [
            {
                "index": 0,
                "address": "A0",
                "balance_piconero": 500,
                "outputs": [{"txid": TX1, "index": 0, "height": 60, "amount_piconero": 500}],
            },
            {
                "index": 1,
                "address": "A1",
                "balance_piconero": 300,
                "outputs": [{"txid": TX2, "index": 0, "height": 70, "amount_piconero": 300}],
            },
        ],
    }
    data.update(overrides)
    return restorecheck.RestoredWallet.from_dict(data)


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class RestoreCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        self.public_key, self.secret_key = hybrid.kem_generate()
        self.other_public, self.other_secret = hybrid.kem_generate()

    def sealed(self, claim=None, payload=WALLET_BYTES, key=None) -> bytes:
        body = claim_module.wrap(payload, claim) if claim is not None else payload
        return container_module.seal(body, key or self.public_key, container_module.KIND_BACKUP)

    def run_check(self, container=None, restored=None, chain=None, key=None) -> restorecheck.Report:
        return restorecheck.check_container(
            container if container is not None else self.sealed(a_claim()),
            key or self.secret_key,
            restored if restored is not None else a_restored(),
            chain if chain is not None else a_chain(),
        )

    def assert_fails(self, report: restorecheck.Report, name: str) -> None:
        self.assertEqual(report.status, restorecheck.FAIL, report.as_dict())
        self.assertIn(name, report.failed, report.as_dict())

    # -- the case that must pass ------------------------------------------------

    def test_a_claim_a_restore_and_a_chain_that_agree_pass_every_check(self):
        report = self.run_check()
        self.assertEqual(report.status, restorecheck.PASS, report.as_dict())
        self.assertEqual(report.failed, [])
        self.assertEqual(len(report.checks), len(restorecheck.CHECK_MEANINGS))

    def test_every_check_that_runs_has_a_stated_meaning_and_every_meaning_a_check(self):
        report = self.run_check()
        ran = {check.name for check in report.checks}
        self.assertEqual(ran, set(restorecheck.CHECK_MEANINGS))
        for name, meaning in restorecheck.CHECK_MEANINGS.items():
            self.assertGreater(len(meaning), 20, f"{name} has no sentence saying what it proves")

    def test_the_report_says_where_each_amount_came_from(self):
        report = self.run_check()
        note = " ".join(report.notes)
        self.assertIn("1 carry an amount the chain shows", note)
        self.assertIn("1 carry an amount the wallet decrypted", note)
        self.assertIn("does not confirm a decrypted amount", note)
        # The index is the wallet's attribution, not a position the chain
        # confirms, and the note says so rather than letting a reader assume the
        # chain placed the receipt at that output.
        self.assertIn("the wallet's attribution", note)

    def test_the_report_carries_the_claim_it_checked(self):
        report = self.run_check()
        self.assertIsNotNone(report.claim)
        self.assertEqual(report.as_dict()["claim"]["total_piconero"], 800)

    # -- negative controls, one per check --------------------------------------

    def test_a_tampered_container_stops_before_anything_else(self):
        container = bytearray(self.sealed(a_claim()))
        container[-1] ^= 0x01
        report = self.run_check(container=bytes(container))
        self.assert_fails(report, "container_authenticates")
        self.assertEqual([check.name for check in report.checks], ["container_authenticates"])
        self.assertIsNone(report.claim)

    def test_a_container_sealed_to_another_key_does_not_open(self):
        report = self.run_check(key=self.other_secret)
        self.assert_fails(report, "container_authenticates")

    def test_a_container_with_no_claim_is_reported_rather_than_treated_as_empty(self):
        report = self.run_check(container=self.sealed(None))
        self.assert_fails(report, "claim_present")
        self.assertIsNone(report.claim)

    def test_a_claim_that_does_not_parse_is_a_refusal_not_a_pass(self):
        broken = claim_module.MAGIC + bytes([1]) + (4).to_bytes(4, "big") + b"nope" + b"payload"
        report = self.run_check(container=self.sealed(None, payload=broken))
        self.assert_fails(report, "claim_well_formed")

    def test_a_network_that_disagrees_fails(self):
        report = self.run_check(restored=a_restored(network="testnet"))
        self.assert_fails(report, "network_agrees")

    def test_an_anchor_height_the_chain_does_not_show_fails(self):
        chain = a_chain(blocks={"60": {"hash": BLOCK60, "txids": [TX1]}, "70": {"hash": BLOCK70, "txids": [TX2]}})
        report = self.run_check(chain=chain)
        self.assert_fails(report, "anchor_block_is_on_chain")

    def test_a_chain_that_shows_another_hash_at_the_anchor_fails(self):
        chain = a_chain(
            blocks={
                "60": {"hash": BLOCK60, "txids": [TX1]},
                "70": {"hash": BLOCK70, "txids": [TX2]},
                "75": {"hash": "d" * 64, "txids": [TX3]},
            }
        )
        report = self.run_check(chain=chain)
        self.assert_fails(report, "anchor_hash_matches")

    def test_a_wrong_seed_offset_restores_another_wallet_and_fails(self):
        # The case the restore matrix calls the one that goes wrong quietly: the
        # right words with the wrong offset derive a different wallet, which is
        # valid, empty, and not the one the backup describes.
        report = self.run_check(
            restored=a_restored(
                addresses=[{"index": 0, "address": "B0", "balance_piconero": 0},
                           {"index": 1, "address": "B1", "balance_piconero": 0}]
            )
        )
        self.assert_fails(report, "addresses_recovered")

    def test_a_restore_that_returns_none_of_the_claimed_addresses_does_not_pass_the_balance_check_vacuously(self):
        report = self.run_check(
            restored=a_restored(addresses=[{"index": 0, "address": "B0", "balance_piconero": 0}])
        )
        self.assert_fails(report, "restored_balances_match_claim")
        detail = {check.name: check.detail for check in report.checks}["restored_balances_match_claim"]
        self.assertIn("compared 0 of 2", detail)

    def test_an_address_at_another_index_fails(self):
        report = self.run_check(
            restored=a_restored(
                addresses=[
                    {"index": 0, "address": "A0", "balance_piconero": 500,
                     "outputs": [{"txid": TX1, "index": 0, "height": 60, "amount_piconero": 500}]},
                    {"index": 7, "address": "A1", "balance_piconero": 300,
                     "outputs": [{"txid": TX2, "index": 0, "height": 70, "amount_piconero": 300}]},
                ]
            )
        )
        self.assert_fails(report, "addresses_recovered")

    def test_a_receipt_the_restore_reports_differently_fails(self):
        report = self.run_check(
            restored=a_restored(
                addresses=[
                    {"index": 0, "address": "A0", "balance_piconero": 500,
                     "outputs": [{"txid": TX1, "index": 0, "height": 60, "amount_piconero": 499}]},
                    {"index": 1, "address": "A1", "balance_piconero": 300,
                     "outputs": [{"txid": TX2, "index": 0, "height": 70, "amount_piconero": 300}]},
                ]
            )
        )
        self.assert_fails(report, "outputs_recovered")

    def test_a_claim_whose_receipt_is_not_in_the_block_at_its_height_fails(self):
        chain = a_chain(
            blocks={
                "60": {"hash": BLOCK60, "txids": [TX1]},
                "70": {"hash": BLOCK70, "txids": [TX3]},
                "75": {"hash": ANCHOR_HASH, "txids": [TX3]},
            }
        )
        report = self.run_check(chain=chain)
        self.assert_fails(report, "receipts_are_anchored")

    def test_a_restored_balance_that_differs_from_the_claim_fails(self):
        report = self.run_check(
            restored=a_restored(
                addresses=[
                    {"index": 0, "address": "A0", "balance_piconero": 900,
                     "outputs": [{"txid": TX1, "index": 0, "height": 60, "amount_piconero": 500}]},
                    {"index": 1, "address": "A1", "balance_piconero": 300,
                     "outputs": [{"txid": TX2, "index": 0, "height": 70, "amount_piconero": 300}]},
                ]
            )
        )
        self.assert_fails(report, "restored_balances_match_claim")

    def test_balance_outside_the_claim_fails_so_a_claim_cannot_hide_a_funded_address(self):
        report = self.run_check(
            restored=a_restored(
                addresses=[
                    {"index": 0, "address": "A0", "balance_piconero": 500,
                     "outputs": [{"txid": TX1, "index": 0, "height": 60, "amount_piconero": 500}]},
                    {"index": 1, "address": "A1", "balance_piconero": 300,
                     "outputs": [{"txid": TX2, "index": 0, "height": 70, "amount_piconero": 300}]},
                    {"index": 2, "address": "A2", "balance_piconero": 7_000},
                ]
            )
        )
        self.assert_fails(report, "no_unclaimed_balance")

    def test_a_restore_that_scanned_short_of_the_anchor_fails(self):
        report = self.run_check(restored=a_restored(scanned_height=70))
        self.assert_fails(report, "scan_reaches_anchor")

    # -- the guards the container layer added, on this path too ----------------

    def test_an_oversized_container_file_is_refused_before_it_is_read(self):
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "huge.xzprv"
            path.write_bytes(b"x")
            # A sparse file: the size is real to stat and costs no disk.
            os.truncate(path, container_module.MAX_CONTAINER_SIZE + 1)
            with self.assertRaises(backup.BackupError) as raised:
                restorecheck.check_files(path, self.secret_key, a_restored(), a_chain())
            self.assertIn("MiB of payload", str(raised.exception))

    def test_a_key_file_whose_stored_public_half_is_wrong_is_refused_by_the_key(self):
        # The hybrid layer now refuses a stored ML-KEM public half that is not the
        # one inside the secret key, so a damaged key file cannot derive a secret
        # that quietly fails to match and blame the container.
        public_key, secret_key = hybrid.kem_generate()
        with self.assertRaises(ValueError):
            hybrid.KemSecretKey(
                classical=secret_key.classical,
                post_quantum=secret_key.post_quantum,
                post_quantum_public=bytes(hybrid.ML_KEM_768_PUBLIC_LENGTH),
            )
        # A key file goes through the same refusal, as the package's own error.
        from xzprv.backup import keys as key_file

        data = bytearray(key_file.encode_secret_key(secret_key))
        data[-1] ^= 0xFF
        with self.assertRaises(backup.BackupError):
            key_file.decode_secret_key(bytes(data))

    # -- a claim is not proof of when it was written ---------------------------

    def test_a_claim_about_an_older_block_than_the_tip_still_passes(self):
        # Deliberate, and documented: the anchor proves which block the claim is
        # about, not when the claim was written. A sealer can write a claim about
        # block 75 tomorrow. What is refused is a claim that is internally
        # inconsistent or that the chain does not confirm.
        report = self.run_check()
        self.assertEqual(report.status, restorecheck.PASS)


class RecordedChainRefusalTests(unittest.TestCase):
    """A chain record is a file someone edits, so a bad one is refused, not a crash."""

    def test_a_height_that_is_not_a_number_is_refused(self):
        with self.assertRaises(backup.BackupError) as caught:
            a_chain(blocks={"abc": {"hash": BLOCK60}})
        self.assertIn("abc", str(caught.exception))

    def test_a_block_that_is_not_an_object_is_refused(self):
        with self.assertRaises(backup.BackupError) as caught:
            a_chain(blocks={"60": "not a block"})
        self.assertIn("60", str(caught.exception))

    def test_a_negative_height_is_refused(self):
        with self.assertRaises(backup.BackupError):
            a_chain(blocks={"-1": {"hash": BLOCK60}})


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class ChainReadCountTests(unittest.TestCase):
    """Each height is read once, however many receipts sit at it."""

    class CountingChain:
        network = "stagenet"

        def __init__(self, blocks):
            self.blocks = blocks
            self.calls = []

        def block_hash(self, height):
            return self.blocks.get(height, {}).get("hash")

        def block_txids(self, height):
            self.calls.append(height)
            return tuple(self.blocks.get(height, {}).get("txids", ()))

    def test_receipts_at_the_same_height_cost_one_read(self):
        chain = self.CountingChain(
            {
                60: {"hash": BLOCK60, "txids": [TX1, TX2, TX3]},
                75: {"hash": ANCHOR_HASH, "txids": []},
            }
        )
        claim = a_claim(
            addresses=[
                {
                    "index": 0,
                    "address": "A0",
                    "outputs": [
                        {"txid": TX1, "index": 0, "height": 60, "amount_piconero": 1},
                        {"txid": TX2, "index": 0, "height": 60, "amount_piconero": 2},
                        {"txid": TX3, "index": 0, "height": 60, "amount_piconero": 3},
                    ],
                }
            ]
        )
        public_key, secret_key = hybrid.kem_generate()
        sealed = container_module.seal(
            claim_module.wrap(WALLET_BYTES, claim), public_key, container_module.KIND_BACKUP
        )
        restored = a_restored(
            addresses=[
                {
                    "index": 0,
                    "address": "A0",
                    "balance_piconero": 6,
                    "outputs": [
                        {"txid": TX1, "index": 0, "height": 60, "amount_piconero": 1},
                        {"txid": TX2, "index": 0, "height": 60, "amount_piconero": 2},
                        {"txid": TX3, "index": 0, "height": 60, "amount_piconero": 3},
                    ],
                }
            ]
        )
        report = restorecheck.check_container(sealed, secret_key, restored, chain)
        self.assertEqual(chain.calls, [60])
        checks = {check.name: check for check in report.checks}
        self.assertTrue(checks["receipts_are_anchored"].ok, checks["receipts_are_anchored"].detail)


class RecordedChainTests(unittest.TestCase):
    def test_a_height_the_record_does_not_hold_reads_as_no_block(self):
        chain = a_chain()
        self.assertIsNone(chain.block_hash(999))
        self.assertEqual(tuple(chain.block_txids(999)), ())

    def test_the_recorded_chain_reports_its_heights(self):
        self.assertEqual(a_chain().heights(), (60, 70, 75))

    def test_a_recorded_chain_needs_a_known_network(self):
        with self.assertRaises(backup.BackupError):
            restorecheck.RecordedChain.from_dict({"network": "moonnet", "blocks": {}})

    def test_a_restored_report_with_a_bad_balance_is_refused(self):
        with self.assertRaises(backup.BackupError):
            restorecheck.RestoredWallet.from_dict(
                {"network": "stagenet", "scanned_height": 1,
                 "addresses": [{"index": 0, "address": "A0", "balance_piconero": -1}]}
            )

    # The rest of this class reads a recorded chain and needs no library; this one
    # seals a real container, so it needs the extra and skips without it.
    @unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
    def test_the_check_round_trips_through_json(self):
        public_key, secret_key = hybrid.kem_generate()
        report = restorecheck.check_container(
            container_module.seal(claim_module.wrap(WALLET_BYTES, a_claim()), public_key),
            secret_key,
            a_restored(),
            a_chain(),
        )
        self.assertEqual(report.status, restorecheck.PASS)
        self.assertEqual(json.loads(json.dumps(report.as_dict()))["status"], restorecheck.PASS)


if __name__ == "__main__":
    unittest.main()
