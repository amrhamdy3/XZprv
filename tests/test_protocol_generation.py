# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Which protocol generation a receipt belongs to, and the refusal across them.

A RingCT receipt and an FCMP++ receipt are not the same object: the second carries
a proof the first does not. So a claim now says, per receipt, which generation it
came from, and the check that compares claim to restore refuses to compare across
generations instead of comparing two different things and calling the answer a
pass or a fail.

What these tests hold:

* a version 2 claim carries a generation per receipt, and an unknown one is
  refused at parse;
* a version 1 claim still parses and still encodes to the same bytes, because
  containers and attestations sealed before this field existed have to keep
  opening and keep verifying;
* a version 1 claim that carries a generation is refused rather than read as a
  version 2 claim with a version 1 name;
* the check passes inside one generation, refuses across two, and says in its
  detail when the restore report does not state one.
"""

from __future__ import annotations

import unittest

from xzprv import restorecheck
from xzprv.backup import claim as claim_module
from xzprv.backup import container as container_module, kems
from xzprv.backup.errors import BackupError, BackupUnavailable

try:
    kems.keygen(kems.SUITE_X25519_ML_KEM_768)
    HAVE_LIBRARIES = True
except BackupUnavailable:  # pragma: no cover - a checkout without the backup extra
    HAVE_LIBRARIES = False

NEEDS_EXTRA = "needs the backup extra: python3 -m pip install 'xzprv[backup]'"

TX1 = "1" * 64
ANCHOR_HASH = "a" * 64


def claim_dict(protocol: str | None = None, schema: str | None = None) -> dict:
    output = {
        "txid": TX1,
        "index": 0,
        "height": 60,
        "amount_piconero": 500,
        "amount_source": claim_module.AMOUNT_VISIBLE,
    }
    if protocol is not None:
        output["protocol"] = protocol
    return {
        "schema": schema or (claim_module.SCHEMA_2 if protocol else claim_module.SCHEMA),
        "network": "testnet",
        "software": "xzprv protocol test",
        "anchor": {"height": 75, "hash": ANCHOR_HASH},
        "sealed_at": "2026-12-26T12:00:00Z",
        "addresses": [{"index": 0, "address": "SYNTH-PRIMARY-0001", "outputs": [output]}],
    }


def restored_dict(protocol: str | None = None) -> dict:
    data = {
        "network": "testnet",
        "scanned_height": 80,
        "addresses": [
            {
                "index": 0,
                "address": "SYNTH-PRIMARY-0001",
                "balance_piconero": 500,
                "outputs": [
                    {
                        "txid": TX1,
                        "index": 0,
                        "height": 60,
                        "amount_piconero": 500,
                        "amount_source": claim_module.AMOUNT_VISIBLE,
                    }
                ],
            }
        ],
    }
    if protocol is not None:
        data["protocol"] = protocol
    return data


def a_chain() -> restorecheck.RecordedChain:
    return restorecheck.RecordedChain.from_dict(
        {"network": "testnet", "blocks": {"60": {"hash": "b" * 64, "txids": [TX1]},
                                          "75": {"hash": ANCHOR_HASH, "txids": []}}}
    )


class ClaimSchemaTests(unittest.TestCase):
    def test_a_version_2_claim_carries_a_generation_per_receipt(self):
        claim = claim_module.Claim.from_dict(claim_dict(claim_module.PROTOCOL_RINGCT))
        self.assertEqual(claim.schema, claim_module.SCHEMA_2)
        self.assertEqual(claim.outputs[0].protocol, claim_module.PROTOCOL_RINGCT)
        encoded = claim_module.encode_claim(claim)
        self.assertIn(b'"protocol":"ringct"', encoded)

    def test_an_unknown_generation_is_refused(self):
        with self.assertRaises(BackupError) as caught:
            claim_module.Claim.from_dict(claim_dict("post-quantum-lattice-v9"))
        self.assertIn("protocol generation", str(caught.exception))

    def test_a_version_1_claim_still_parses_and_encodes_the_same_bytes(self):
        claim = claim_module.Claim.from_dict(claim_dict())
        self.assertEqual(claim.schema, claim_module.SCHEMA)
        self.assertIsNone(claim.outputs[0].protocol)
        encoded = claim_module.encode_claim(claim)
        self.assertNotIn(b'"protocol"', encoded)
        # The digest of a version 1 claim is what an attestation signed before this
        # field existed, so the bytes have to be the same bytes.
        self.assertEqual(encoded, claim_module.encode_claim(claim_module.Claim.from_dict(claim_dict())))

    def test_a_version_1_claim_that_carries_a_generation_is_refused(self):
        data = claim_dict(claim_module.PROTOCOL_RINGCT)
        data["schema"] = claim_module.SCHEMA
        with self.assertRaises(BackupError) as caught:
            claim_module.Claim.from_dict(data)
        self.assertIn("version 1 claim has no protocol field", str(caught.exception))

    def test_every_generation_this_build_names_is_accepted(self):
        for protocol in claim_module.PROTOCOLS:
            with self.subTest(protocol=protocol):
                claim = claim_module.Claim.from_dict(claim_dict(protocol))
                self.assertEqual(claim.outputs[0].protocol, protocol)


@unittest.skipUnless(HAVE_LIBRARIES, NEEDS_EXTRA)
class GenerationCheckTests(unittest.TestCase):
    def run_check(self, claim_protocol: str | None, restored_protocol: str | None):
        claim = claim_module.Claim.from_dict(claim_dict(claim_protocol))
        restored = restorecheck.RestoredWallet.from_dict(restored_dict(restored_protocol))
        public_key, secret_key = kems.keygen(kems.SUITE_X25519_ML_KEM_768)
        container = container_module.seal(
            claim_module.wrap(b"wallet bytes", claim), public_key, container_module.KIND_BACKUP
        )
        report = restorecheck.check_container(container, secret_key, restored, a_chain())
        by_name = {check.name: check for check in report.checks}
        return report, by_name["outputs_recovered"]

    def test_the_same_generation_passes_and_says_which_one(self):
        report, check = self.run_check(claim_module.PROTOCOL_RINGCT, claim_module.PROTOCOL_RINGCT)
        self.assertEqual(report.status, restorecheck.PASS)
        self.assertTrue(check.ok)
        self.assertIn("inside the ringct generation", check.detail)

    def test_two_different_generations_are_refused_rather_than_compared(self):
        report, check = self.run_check(claim_module.PROTOCOL_FCMP, claim_module.PROTOCOL_RINGCT)
        self.assertEqual(report.status, restorecheck.FAIL)
        self.assertFalse(check.ok)
        self.assertIn("nothing was compared across protocol generations", check.detail)
        self.assertIn("claim fcmp++, restore ringct", check.detail)

    def test_a_restore_report_that_states_no_generation_is_not_a_pass_on_that_point(self):
        report, check = self.run_check(claim_module.PROTOCOL_RINGCT, None)
        self.assertEqual(report.status, restorecheck.PASS)
        self.assertTrue(check.ok)
        self.assertIn("does not say which protocol generation", check.detail)

    def test_a_version_1_claim_and_a_report_without_a_generation_compare_as_before(self):
        report, check = self.run_check(None, None)
        self.assertEqual(report.status, restorecheck.PASS)
        self.assertTrue(check.ok)
        self.assertNotIn("generation", check.detail)

    def test_a_restored_report_with_an_unknown_generation_is_refused(self):
        with self.assertRaises(BackupError):
            restorecheck.RestoredWallet.from_dict(restored_dict("monero-classic"))


if __name__ == "__main__":
    unittest.main()
